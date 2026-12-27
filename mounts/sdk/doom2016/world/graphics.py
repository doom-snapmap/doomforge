"""World draws, private tiled VT squares, and the visible sky."""
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from hashlib import sha256

import numpy as np
from PIL import Image

from mounts.sdk.core import cachefs, paths
from mounts.sdk.doom2016.effects.materials import TAIL
from mounts.sdk.doom2016.image import bimage
from mounts.sdk.doom2016.model import bmodel
from mounts.sdk.doom2016.vt import mega2, board, page, material
from . import lighting


def _unit(v):
    return v / np.maximum(1.e-10, np.linalg.norm(v, axis=1, keepdims=True))


def _encode_irradiance(linear_rgb):
    """Pack linear RGB irradiance [0..4] as squared sRGB + squared range scale in RGBA8."""
    s = np.sqrt(np.clip(np.asarray(linear_rgb, dtype=np.float32), 0.0, 4.0))
    a_byte = np.maximum(1, np.ceil(s.max(axis=1) * 127.5).astype(np.int32)).clip(1, 255)
    scale = (a_byte.astype(np.float32) / 255.0) * 2.0
    out = np.empty((len(s), 4), dtype=np.uint8)
    out[:, :3] = np.rint((s / scale[:, None]) * 255.0).clip(0, 255).astype(np.uint8)
    out[:, 3] = a_byte.astype(np.uint8)
    return out


def _subdivide_coarse(s, max_edge=192.0, passes=3):
    """Bisect coarse non-lightmapped triangles so vertex SH irradiance interpolates smoothly."""
    p, uv, faces = s.positions, s.uv, s.faces
    nrm, tan, col, sgn = s.normals, s.tangents, s.colors, s.tangent_signs
    for _ in range(passes):
        if not len(faces) or len(p) > 40000:
            break
        tri = p[faces]
        e01 = np.linalg.norm(tri[:, 1] - tri[:, 0], axis=1)
        e12 = np.linalg.norm(tri[:, 2] - tri[:, 1], axis=1)
        e20 = np.linalg.norm(tri[:, 0] - tri[:, 2], axis=1)
        edges = np.column_stack((e01, e12, e20))
        which = edges.argmax(axis=1)
        mask = edges[np.arange(len(faces)), which] > max_edge
        if not mask.any():
            break
        keep = faces[~mask]
        split = faces[mask]
        w = which[mask]
        ia = split[np.arange(len(split)), w]
        ib = split[np.arange(len(split)), (w + 1) % 3]
        ic = split[np.arange(len(split)), (w + 2) % 3]
        base = len(p)
        im = np.arange(base, base + len(split), dtype=faces.dtype)
        p = np.vstack((p, 0.5 * (p[ia] + p[ib])))
        uv = np.vstack((uv, 0.5 * (uv[ia] + uv[ib])))
        if nrm is not None:
            nrm = np.vstack((nrm, _unit(0.5 * (nrm[ia] + nrm[ib]))))
        if tan is not None:
            tan = np.vstack((tan, _unit(0.5 * (tan[ia] + tan[ib]))))
        if col is not None:
            col = np.vstack((col, np.rint(0.5 * (col[ia].astype(np.float32) + col[ib].astype(np.float32))).astype("u1")))
        if sgn is not None:
            sgn = np.concatenate((sgn, sgn[ia]))
        t1 = np.column_stack((ia, im, ic))
        t2 = np.column_stack((im, ib, ic))
        faces = np.vstack((keep, t1, t2)) if len(keep) else np.vstack((t1, t2))
    if len(faces) == len(s.faces):
        return s
    return replace(s, positions=p, uv=uv, faces=faces, normals=nrm, tangents=tan, colors=col, tangent_signs=sgn)


def _draws(s, names, look=None, scene=None, origin=(0., 0., 0.)):
    """Preserve per-corner patch streams and the sign at mirrored UV seams."""
    key = names.get(s.material, s.material).encode("ascii")
    blend = look.blend if look is not None else "opaque"
    if scene is not None and blend == "opaque" and s.auxiliary is None and s.irradiance is None and not s.patches:
        s = _subdivide_coarse(s)
    p, uv = s.positions, s.uv
    if look is not None and look.cutout and len(uv):
        h_tex, w_tex = look.diffuse.shape[:2]
        uv_adj = None
        for axis_i, clamped, dim in ((0, look.clamp_u, w_tex), (1, look.clamp_v, h_tex)):
            if dim > 4 and (clamped or (float(uv[:, axis_i].min()) >= -0.02 and float(uv[:, axis_i].max()) <= 1.02)):
                if uv_adj is None:
                    uv_adj = uv.astype(np.float32, copy=True)
                margin = 2.0 / float(dim)
                uv_adj[:, axis_i] = np.clip(uv_adj[:, axis_i], margin, 1.0 - margin)
        if uv_adj is not None:
            uv = uv_adj
    offset = np.asarray(origin, dtype=np.float32)
    smooth_t = smooth_hand = None
    if s.auxiliary is None and s.tangents is None and len(s.faces):
        fa, fb, fc = s.faces.T
        fab, fac = p[fb] - p[fa], p[fc] - p[fa]
        fu, fv = uv[fb] - uv[fa], uv[fc] - uv[fa]
        fhand = np.where(fu[:, 0] * fv[:, 1] < fu[:, 1] * fv[:, 0], -1.0, 1.0)
        ftan = (fab * fv[:, 1:] - fac * fu[:, 1:]) * fhand[:, None]
        # Accumulate smooth tangents across vertices sharing (position, uv, handedness) so indexed meshes deduplicate.
        v_tan = np.zeros((len(p), 3), dtype=np.float64)
        v_hpos = np.zeros(len(p), dtype=np.int32)
        v_hneg = np.zeros(len(p), dtype=np.int32)
        for corner in (fa, fb, fc):
            np.add.at(v_tan, corner, ftan)
            np.add.at(v_hpos, corner, (fhand > 0).astype(np.int32))
            np.add.at(v_hneg, corner, (fhand < 0).astype(np.int32))
        smooth_t = v_tan.astype(np.float32)
        smooth_hand = np.where(v_hneg > v_hpos, -1.0, 1.0)
    # Opaque and 1-bit cutout VT programs cull backfaces; duplicate two-sided cards with flipped normals.
    passes = (False, True) if (look is not None and look.twosided and blend == "opaque" and s.auxiliary is None) else (False,)
    all_faces = s.faces
    if len(passes) == 2:
        front_faces = all_faces
        back_faces = all_faces[:, ::-1]
    for start in range(0, len(all_faces) * len(passes), bmodel.MAX_SURFACE_VERTICES//3):
        if len(passes) == 2:
            combined = np.vstack((front_faces, back_faces))
            back_mask = np.repeat(np.arange(len(combined)) >= len(front_faces), 3)
            chunk_idx = slice(start, start + bmodel.MAX_SURFACE_VERTICES//3)
            faces = combined[chunk_idx]
            flip_sign = np.where(back_mask[start*3:(start + len(faces))*3], -1.0, 1.0)[:, None]
        else:
            faces = all_faces[start:start+bmodel.MAX_SURFACE_VERTICES//3]
            flip_sign = 1.0
        src = faces.ravel()
        raw = np.zeros((len(src), 48), "u1")
        raw[:, :20] = np.column_stack((p[src], uv[src])).astype(">f4").view("u1")
        if s.auxiliary is not None:
            raw[:,20:28] = np.column_stack((s.normals[src], s.tangents[src]))
            raw[:,32:] = s.auxiliary[src]
            n = None
        else:
            a,b,c = faces.T
            ab,ac = p[b]-p[a], p[c]-p[a]
            u,v = uv[b]-uv[a], uv[c]-uv[a]
            hand = np.where(u[:,0]*v[:,1] < u[:,1]*v[:,0], -1, 1)[:,None]
            n = np.repeat(_unit(np.cross(ac, ab)), 3, axis=0)
            if s.normals is not None:
                n = np.where((np.linalg.norm(s.normals[src], axis=1) > .01)[:,None],
                             _unit(s.normals[src]) * flip_sign, n)
            if s.tangents is not None:
                t = s.tangents[src].astype(float)
            elif smooth_t is not None:
                t = smooth_t[src].astype(float)
            else:
                t = np.repeat((ab*v[:,1:]-ac*u[:,1:])*hand, 3, axis=0)
            t -= n*(n*t).sum(1)[:,None]
            flat = np.linalg.norm(t, axis=1) < 1.e-8
            t[flat] = np.cross(n[flat], np.eye(3)[np.abs(n[flat]).argmin(1)])
            raw[:,20:23] = np.rint(128+127*n)
            raw[:,24:27] = np.rint(128+127*_unit(t))
            if s.tangent_signs is not None:
                signed = s.tangent_signs[src] * (flip_sign.ravel() if isinstance(flip_sign, np.ndarray) else 1.0)
                raw[:,27] = (signed > 0)*255
            elif smooth_hand is not None:
                raw[:,27] = (smooth_hand[src] < 0)*255
            else:
                raw[:,27] = np.repeat((hand.ravel() < 0)*255, 3)
            raw[:,32:] = np.frombuffer(bmodel.DEFAULT_VERTEX_TAIL, "u1")
        if blend in ("alpha", "add"):
            raw[:,28:32] = 255 if s.colors is None else s.colors[src]
            # basicblend interprets vertex.color.w < 1.0 as a 16x overbright multiplier; keep alpha in transmap.
            raw[:, 31] = 255
            if blend == "alpha" and look is not None and look.glow is None and n is not None:
                if s.irradiance is not None:
                    gain = np.clip(np.sqrt(np.maximum(0.0, s.irradiance[src])) * 1.15, 0.08, 1.0)
                    raw[:, 28:31] = np.rint(raw[:, 28:31].astype(np.float32) * gain).clip(0, 255).astype("u1")
                elif scene is not None:
                    irrad = lighting.surface_irradiance(scene, p[src] + offset, n)
                    gain = np.clip(irrad * 1.35, 0.05, 1.0)
                    raw[:, 28:31] = np.rint(raw[:, 28:31].astype(np.float32) * gain).clip(0, 255).astype("u1")
        elif s.irradiance is not None:
            irrad = s.irradiance[src]
            if s.colors is not None:
                irrad = irrad * ((s.colors[src, :3].astype(np.float32) / 255.0) ** 2)
            raw[:, 28:32] = _encode_irradiance(irrad)
        elif scene is not None and n is not None:
            irrad = lighting.indirect_irradiance(scene, p[src] + offset, n)
            if s.colors is not None:
                irrad = irrad * ((s.colors[src, :3].astype(np.float32) / 255.0) ** 2)
            raw[:, 28:32] = _encode_irradiance(irrad)
        else:
            raw[:,28:32] = 255 if s.colors is None else s.colors[src]
        vertices, indices = np.unique(raw.view("V48").ravel(), return_inverse=True)
        yield bmodel.DrawSurface(key, vertices.tolist(), indices.ravel().tolist(),
                                 tuple(p[src].min(0)), tuple(p[src].max(0)),
                                 patches=tuple(x.encode("ascii") for x in s.patches))


def model(surfaces, names, looks=(), scene=None, origin=(0., 0., 0.)):
    by_name = {lk.name: lk for lk in looks}
    draws = [x for s in surfaces for x in _draws(s, names, by_name.get(s.material), scene, origin)]
    return bmodel.emit_surfaces(bmodel.EDITOR_HEADER, draws)


def _planes(look):
    h, w = look.diffuse.shape[:2]
    def fit(values):
        return np.asarray(Image.fromarray(values).resize((w,h), Image.Resampling.BILINEAR))
    mask = np.zeros((3,h,w,4), np.uint8)
    mask[0,:,:,:3] = look.diffuse[:,:,:3]
    normal = fit(look.normal)
    mask[0,:,:,3], mask[1,:,:,3] = normal[:,:,0], normal[:,:,1]
    spec = fit(look.specular)[:,:,:3]
    mask[1,:,:,:3] = spec
    mask[2,:,:,1] = 255
    if look.cutout:
        alpha = look.diffuse[:,:,3].copy()
        if look.clamp_u and w > 4:
            alpha[:, :2] = 0
            alpha[:, -2:] = 0
        if look.clamp_v and h > 4:
            alpha[:2, :] = 0
            alpha[-2:, :] = 0
        mask[2,:,:,2] = alpha
    else:
        mask[2,:,:,2] = 255
    mask[2,:,:,3] = np.clip(255*look.gloss+(spec @ [.2126,.7152,.0722])*.25,0,255)
    color = np.ones(3)
    if look.glow is not None:
        color = look.glow.max(axis=(0,1))
        mask[2,:,:,0] = np.rint(255*np.sqrt(look.glow.max(axis=2)/max(color.max(),1.e-8)))
    return mask, color


def _encode(pixels):
    for quality in range(30,255,2):
        try:
            return page.with_cover(page.planes_to_page(pixels, q=quality), pixels[2,:,:,2] >= 128)
        except ValueError:
            if quality == 254:
                raise


def _square(ctx, square, tiles):
    axis = np.arange(mega2.FULL)-mega2.BORDER
    cells = {}
    def frames():
        for x,y,cols,rows,ox,oy,planes,clamp_u,clamp_v in tiles:
            h,w = planes.shape[1:3]
            for j in range(rows):
                iy = np.clip(axis+j*mega2.PAGE-oy, 0, h-1) if clamp_v else (axis+j*mega2.PAGE-oy)%h
                for i in range(cols):
                    ix = np.clip(axis+i*mega2.PAGE-ox, 0, w-1) if clamp_u else (axis+i*mega2.PAGE-ox)%w
                    yield planes[:, iy[:,None], ix[None,:]]
    digest = sha256(f"room-vt-2/{square}".encode())
    for x,y,cols,rows,ox,oy,planes,clamp_u,clamp_v in tiles:
        digest.update(str((x,y,planes.shape,clamp_u,clamp_v)).encode())
        digest.update(planes)
        for j in range(rows):
            for i in range(cols):
                cells[0,x+i,y+j] = len(cells)
    occupied = {(x,y) for _,x,y in cells}
    for level in range(1, mega2.LEVELS):
        occupied = {(x//2,y//2) for x,y in occupied}
        for x,y in sorted(occupied):
            cells[level,x,y] = len(cells)
    path = paths.shared_cache()/"world-vt"/(digest.hexdigest()+".mega2")
    path.parent.mkdir(parents=True, exist_ok=True)
    with cachefs.entry_lock(path):
        if not path.exists():
            with ThreadPoolExecutor(max_workers=8) as pool:
                mega2.bake_member_stream(path, square, cells, board._ordered(pool, _encode, frames(), window=16))
    ctx.write(f"virtual-textures/{ctx.family}_sq{square}.mega2", path.read_bytes())
    return len(cells)


def _image(ctx, name, pixels):
    rgba = Image.fromarray(pixels).convert("RGBA")
    chain = bimage.Bimage(width=rgba.width, height=rgba.height)
    chain.fmt_block = bytes([bimage.FMT_BC3])+chain.fmt_block[1:]
    while True:
        # BC3 uses four-pixel blocks, even for the small tail of a thin image.
        padded = np.pad(np.asarray(rgba),((0,-rgba.height%4),(0,-rgba.width%4),(0,0)),mode="edge")
        body = Image.fromarray(padded).tobytes("bcn",3)
        chain.mips.append(bimage.BimageMip(len(chain.mips),0,*rgba.size,body))
        if max(rgba.size) <= 4:
            break
        rgba = rgba.resize(tuple(max(1,n//2) for n in rgba.size),Image.Resampling.BOX)
    ctx.write("images/"+name+".bimage", bimage.serialize(chain))
    return "images/"+name+".tga"


def _prepare_unlit_alpha(pixels):
    """Un-premultiply premultiplied unlit translucent decals so basicblend does not double-attenuate sRGB."""
    arr = np.asarray(pixels, dtype=np.float32)
    if arr.ndim != 3 or arr.shape[2] < 4:
        return pixels
    a = arr[:, :, 3]
    vis = a > 8.0
    if not vis.any():
        return pixels
    rgb_max = arr[:, :, :3].max(axis=2)
    out = arr.copy()
    if float(np.percentile(rgb_max[vis] - a[vis], 95)) <= 14.0 and float(np.median(a[vis])) < 220.0:
        denom = np.maximum(a[:, :, None] / 255.0, 0.12)
        out[:, :, :3] = np.clip(arr[:, :, :3] / denom, 0.0, 255.0)
        out[:, :, :3] = np.where(a[:, :, None] > 2.0, out[:, :, :3], 0.0)
    out[:, :, 3] = np.clip(a * 1.45, 0.0, 255.0)
    return np.rint(out).astype(np.uint8)


def materials(ctx, world, square):
    names = {}
    tiles, rows = [], []
    col, row = mega2.square_origin(square)
    x, y = col*mega2.SQ_PAGES, row*mega2.SQ_PAGES
    bottom = y
    for i, look in enumerate(world.looks):
        name = f"{ctx.key}/surface_{i:03d}"
        names[look.name] = f"mods/{ctx.salt}/{name}"
        if look.blend in ("alpha", "add"):
            diffuse = (_prepare_unlit_alpha(look.diffuse)
                       if look.blend == "alpha" and look.glow is not None else look.diffuse)
            trans = _image(ctx, name, diffuse)
            if look.blend == "add":
                prog = "basicaddtwoside" if look.twosided else "basicadd"
            else:
                prog = "basicblendtwoside" if look.twosided else "basicblend"
            ctx.write("materials/"+name+".decl", f'{{\nstageprogram\t{prog}\ntransmap\t"{trans}"\n{TAIL}}}\n')
            continue
        planes, color = _planes(look)
        h,w = planes.shape[1:3]
        cols, height = [(n+2*mega2.BORDER+mega2.PAGE-1)//mega2.PAGE for n in (w,h)]
        if x+cols > (col+1)*mega2.SQ_PAGES:
            x,y = col*mega2.SQ_PAGES,bottom
        if y+height > (row+1)*mega2.SQ_PAGES:
            raise ValueError(f"Split the board for {ctx.key} before allocating another room's pages")
        ox,oy = (cols*mega2.PAGE-w)//2, (height*mega2.PAGE-h)//2
        rect = (w,h,x*mega2.PAGE+ox,y*mega2.PAGE+oy)
        vm = [v/mega2.TEXELS for v in rect]
        tiles.append((x,y,cols,height,ox,oy,planes,look.clamp_u,look.clamp_v))
        x += cols
        bottom = max(bottom,y+height)
        maps = {key:_image(ctx,name+suffix,values) for key,suffix,values in (
            ("diffusemap","",look.diffuse), ("bumpmap","_n",look.normal),
            ("specularmap","_s",look.specular), ("powermap","_g",planes[2,:,:,3]))}
        if look.glow is not None:
            maps["bloommask"] = _image(ctx,name+"_e",planes[2,:,:,0])
        if look.cutout:
            lines = [f'{key}\t"{value}"' for key,value in maps.items() if key != "bloommask"]
            lines.extend(['ambientprogram\t"snapmapplus/world/outsidetrans"',
                          "zprepassprogram\tprezdrawalpha",
                          "shadowprogram\tshadowvmtrtrans",
                          f'covermap\t"{maps["diffusemap"]}"'])
            lines.extend(f"{k}\t{v}" for k, v in material.NO_PULSE)
            if look.glow is not None:
                lines.extend([f'bloommask\t"{maps["bloommask"]}"',
                              "bloomcolor\t" + material.vec4(material.srgb(color[:3])),
                              "bloommaskscale\t1.000000"])
            else:
                lines.append("bloommaskscale\t0.000000")
            lines.extend(f"{k}\t0.000000" for k in material.ATLAS)
            lines.extend([f'landpagefile\t"virtual-textures/{ctx.family}"', "usevirtualmapping\t1",
                          "virtualmapping\t"+material.mapping_text(vm),
                          "virtualtexturefeedbackfloat\t{ 1, 2048, 245760, 16 }"])
            ctx.write("materials/"+name+".decl", "{\n"+"\n".join(lines)+"\n}\n")
            rows.append(dict(source=look.name, material=name, kind="cutout", rectangle=rect, maps=maps))
        else:
            lines = [f'{key}\t"{value}"' for key,value in maps.items() if key != "bloommask"]
            lines.extend(['ambientprogram\t"snapmapplus/world/outside"',
                          "zprepassprogram\tprezdrawstatic",
                          "shadowprogram\tshadowvmtrstatic"])
            lines.extend(f"{k}\t{v}" for k, v in material.NO_PULSE)
            if look.glow is not None:
                lines.extend([f'bloommask\t"{maps["bloommask"]}"',
                              "bloomcolor\t" + material.vec4(material.srgb(color[:3])),
                              "bloommaskscale\t1.000000"])
            else:
                lines.append("bloommaskscale\t0.000000")
            lines.extend(f"{k}\t0.000000" for k in material.ATLAS)
            lines.extend([f'landpagefile\t"virtual-textures/{ctx.family}"', "usevirtualmapping\t1",
                          "virtualmapping\t"+material.mapping_text(vm),
                          "virtualtexturefeedbackfloat\t{ 1, 2048, 245760, 16 }"])
            ctx.write("materials/"+name+".decl", "{\n"+"\n".join(lines)+"\n}\n")
            rows.append(dict(source=look.name, material=name, kind="world", rectangle=rect, maps=maps))
    if tiles:
        pages = _square(ctx,square,tiles)
        ctx.stats["vt"] = dict(square=square,pages=pages,rows=rows)
    if world.sky:
        name = ctx.key+"/sky"
        side = int(next(iter(world.sky.faces.values())).shape[0])
        if side < 4 or side & (side - 1) or set(world.sky.faces) != set(bimage.CUBE_FACES):
            raise bimage.BimageError("sky cubemap requires power-of-two px, nx, py, ny, pz, nz faces")
        face_imgs = [Image.fromarray(world.sky.faces[face]).convert("RGBA") for face in bimage.CUBE_FACES]
        # Uncompressed RGBA8 linear-sampled cubemap matching snapskyboxportal's manual DeGamma(skyCol.xyz).
        cube = bimage.Bimage(texture_type=bimage.TEXTURE_TYPE_CUBIC, width=side, height=side,
                             fmt_block=bytes([bimage.FMT_RGBA8, 0, 0, 0, 5, 0, 0, 0, 0, 0]))
        level, cur = 0, side
        while True:
            for face_idx, rgba in enumerate(face_imgs):
                cube.mips.append(bimage.BimageMip(level, face_idx, cur, cur,
                                                  np.asarray(rgba, dtype=np.uint8).tobytes()))
            if cur <= 1:
                break
            cur = max(1, cur // 2)
            face_imgs = [rgba.resize((cur, cur), Image.Resampling.BOX) for rgba in face_imgs]
            level += 1
        ctx.write("images/"+name+".bimage", bimage.serialize(cube))
        ctx.write("materials/"+name+".decl", '{\ntype sky\nimage "images/'+name+'.tga"\n}\n')
        names[world.sky.name] = f"mods/{ctx.salt}/{name}"
    return names
