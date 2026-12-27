"""Dress the stock execution attachments with the imported creature's cut meshes."""

from collections import Counter
from dataclasses import replace
from itertools import product

import numpy as np

from mounts.doom_dark_ages.darkages.host_sync_rig import Fit
from mounts.doom_dark_ages.darkages.sync_assets import helper_stem
from mounts.sdk.doom2016.anim import decltree as web
from mounts.sdk.doom2016.model import skeleton_edit
from mounts.sdk.doom2016.model.md6_codec import Md6MeshFile, pack_bounds, parse_mesh, serialize_mesh


def _xyz(geometry):
    return np.frombuffer(geometry.verts, ">f4").reshape(-1,12)[:,:3].astype(np.float64)


def _skin(mesh, geometry):
    vertices = np.frombuffer(geometry.verts, np.uint8).reshape(-1,48)
    w1 = (vertices[:,27] & 127)/254.
    w2, w3 = (vertices[:,23] >> 4)/45., (vertices[:,23] & 15)/60.
    weights = np.column_stack((1.-w1-w2-w3, w1,w2,w3))
    # The on-disk palette maps skeleton indices into the shader's packed order.
    palette = np.argsort(np.frombuffer(mesh.joint_remap,np.uint8))
    joints = palette[geometry.joint_offset+vertices[:,28:32].astype(int)]
    return joints, weights


def _nearest(a, b):
    """Compare modest rest meshes without allocating an all-pairs matrix."""
    distance, index = [], []
    for start in range(0,len(a),96):
        delta = a[start:start+96,None,:] - b[None,:,:]
        d = np.einsum("ijk,ijk->ij",delta,delta)
        nearest = d.argmin(1)
        distance.extend(np.sqrt(d[np.arange(len(d)),nearest]))
        index.extend(nearest)
    return np.asarray(distance),np.asarray(index,dtype=int)


def _coincident(reference, tolerance=.01):
    # Separate source meshes quantize the same boundary in different coordinate boxes.
    cells = {}
    for p in reference:
        cells.setdefault(tuple(np.floor(p/tolerance).astype(int)),[]).append(p)
    neighbors = tuple(product((-1,0,1),repeat=3))
    def contains(points):
        result = []
        for p,cell in zip(points,np.floor(points/tolerance).astype(int)):
            x,y,z = cell
            result.append(any(np.dot(p-q,p-q)<=tolerance*tolerance for i,j,k in neighbors
                             for q in cells.get((x+i,y+j,z+k),())))
        return np.array(result)
    return contains


def _physical(folder, name):
    base = folder / name.removesuffix(".md6")
    return parse_mesh(base.with_suffix(".bmd6model").read_bytes()), base.with_suffix(".bmd6skl").read_bytes()


def _split_head(folder, helpers, recipe):
    source, prefix = recipe["split_model"], recipe["detached_joint_prefix"]
    mesh, rig = _physical(folder,"meshes/"+helper_stem(source))
    hidden = {d for kit in helpers[source].get("event_kits",{}).values() for d in kit}
    mesh.meshes = [g for g in mesh.meshes if g.name.decode() not in hidden]
    bones = {n for n,_ in skeleton_edit.joint_table(rig)}
    duplicates = {n[len(prefix):] for n in bones if n.startswith(prefix)}
    if not duplicates or not duplicates.issubset(bones):
        raise ValueError(f"Invalid detached anatomy on {source}")
    return source,mesh,rig,prefix


def _wound(folder,presentation,leg_kit):
    rows = [(row, kit) for row in presentation["wounds"].values() for kit in row.get("mesh_kits",[])
            if kit==leg_kit and len(row.get("gib_entities",[])) == 1]
    if len(rows) != 1:
        raise ValueError("Cannot identify one source severed right-leg wound")
    row, kit = rows[0]
    gib = presentation["gib_entities"][row["gib_entities"][0]]["target"]
    model = "meshes/"+gib.removeprefix("entities/")
    mesh, sk = _physical(folder,model)
    body, body_sk = _physical(folder,"meshes/body")
    decl = web.parse_text((folder/"meshes/body.md6.decl").read_text(encoding="utf-8"))
    def walk(n):
        if web.unq(n.key) == kit and len(n.head)==3 and n.head[1]=="=":
            yield web.unq(n.head[2])
        for child in n.children:
            yield from walk(child)
    caps = set(walk(decl))
    draws = [d for d in body.meshes if d.name.decode() in caps]
    if not draws:
        raise ValueError(f"No authored body cut surface for {kit}")
    return mesh,sk,body,body_sk,draws


def _points(geometry):
    return np.frombuffer(geometry.indices,">u2").reshape(-1,3)


def _donor_chunks(mesh):
    centers, labels = [], []
    for g in mesh.meshes:
        j, w = _skin(mesh,g)
        dominant = j[np.arange(len(j)), w.argmax(1)]
        if not np.all(dominant==dominant[0]) or w.max(1).min()<.999:
            raise ValueError("The donor skull regions must be rigid to their original shard joints")
        tris = _xyz(g)[_points(g)]
        points = np.concatenate((tris.reshape(-1,3), tris.mean(1)))
        centers.extend(points)
        labels.extend([dominant[0]]*len(points))
    return np.asarray(centers),np.asarray(labels)


def _shards(source, stock):
    cloud, labels = _donor_chunks(stock)
    src = np.concatenate([positions[np.unique(faces)] for positions, faces in source])
    lo, hi = src.min(0),src.max(0)
    d_lo, d_hi = cloud.min(0),cloud.max(0)
    if np.any(hi<=lo) or np.any(d_hi<=d_lo):
        raise ValueError("Cannot register a degenerate head mesh")
    spans = d_hi-d_lo
    cloud = (cloud-d_lo)/spans
    source_faces = np.concatenate([(pos[triangles].mean(1)-lo)/(hi-lo) for pos,triangles in source])
    shifts = {}
    for joint in np.unique(labels):
        points = cloud[labels==joint]
        # Project each original region's central surface sample onto the creature. Its horn
        # and jaw proportions can differ enough that nearest-donor assignment loses a whole region.
        center = points[np.argmin(np.sum((points-points.mean(0))**2,axis=1))]
        nearest = source_faces[np.argmin(np.sum((source_faces-center)**2,axis=1))]
        delta = nearest-center
        shifts[int(joint)] = float(np.linalg.norm(delta))
        cloud[labels==joint] += delta
    regions, errors = [], []
    for pos, triangles in source:
        centers = (pos[triangles].mean(1)-lo)/(hi-lo)
        dist, i = _nearest(centers,cloud)
        regions.append(labels[i])
        errors.extend(dist)
    counts = Counter(map(int,np.concatenate(regions)))
    if set(counts)!=set(labels) or max(errors)>.4 or max(shifts.values())>.35:
        raise ValueError(f"Unbounded head shard registration: regions {sorted(counts)}/{sorted(set(labels))}, "
                         f"maximum error {max(errors):.4f}, projection {max(shifts.values()):.4f}")
    return regions, {"triangles_per_joint":dict(sorted(counts.items())), "normalized_max_error":float(max(errors)),
                     "normalized_p95_error":float(np.percentile(errors,95)),"region_projection":shifts}


def _surface(g, faces, pos, joints, joint_count, bases, weights, source_joints, *, rigid=False):
    used, indices = np.unique(faces.ravel(),return_inverse=True)
    packed = np.frombuffer(g.verts,np.uint8).reshape(-1,48)[used].copy()
    packed[:,:12] = pos[used].astype(">f4").view("u1").reshape(-1,12)
    for offset in (20,24):
        vec = np.frombuffer(g.verts,np.uint8).reshape(-1,48)[used,offset:offset+3].astype(float)/127.5-1.
        out = np.zeros(vec.shape)
        for slot in range(weights.shape[1]):
            q = bases[source_joints[used,slot]]
            cross = 2*np.cross(q[:,:3],vec)
            out += (vec+q[:,3:]*cross+np.cross(q[:,:3],cross))*weights[used,slot,None]
        out /= np.maximum(1e-12,np.linalg.norm(out,axis=1)[:,None])
        packed[:,offset:offset+3] = np.rint((out+1)*127.5).clip(0,255).astype("u1")
    if rigid:
        packed[:,23] = 0
        packed[:,27] &= 128
        packed[:,28:32] = joints
    else:
        packed[:,28:32] = joints[used]
    return replace(g,verts=packed.tobytes(),indices=indices.astype(">u2").tobytes(),joint_offset=0,
                   num_joints=joint_count,bounds=pack_bounds(pos[used].min(0),pos[used].max(0)))


def _assemble(stock, parts, joints):
    if not parts or len(parts)>64:
        raise ValueError(f"Invalid helper draw count {len(parts)}")
    bounds = np.asarray([np.frombuffer(g.bounds,">f4") for g in parts])
    bbox = pack_bounds(bounds[:,:3].min(0),bounds[:,3:].max(0))
    native = Md6MeshFile(timestamp_model=stock.timestamp_model,timestamp_skel=stock.timestamp_skel,
                         skeleton_name=stock.skeleton_name,bounds_a=bbox,bounds_b=bbox,
                         joint_remap=bytes(range((joints+7)&~7)),meshes=parts,
                         material_records=[(g.material,i,0,g.num_verts-1) for i,g in enumerate(parts)])
    return serialize_mesh(native)


def attachments(folder, helpers, presentation, donor_main, natives, recipe, shapes):
    """Return one private geometry for each active native cut attachment and a fit receipt."""
    if not natives:
        return {},{"attachments":{}}
    cut_name,cut,cut_sk,prefix = _split_head(folder,helpers,recipe)
    fit = Fit(cut_sk,donor_main,duplicate_prefix=prefix)
    names = [n for n,_ in fit.creature]
    donor_names = [n for n,_ in fit.donor]
    bases = np.asarray(fit.bases)
    needs_leg = any(shapes[n] in ("leg","body_without_head_and_leg") for n in natives)
    leg_tris = 0
    leg_parts = []
    exterior = lambda pts: np.zeros(len(pts),dtype=bool)
    # An exterior gib draw coincides with the intact skin. Its other draws close the wound.
    if needs_leg:
        leg,leg_sk,body,body_sk,caps = _wound(folder,presentation,recipe["leg_wound"])
        original_points = _coincident(np.concatenate([_xyz(g) for g in cut.meshes]))
        shell = [g for g in leg.meshes if original_points(_xyz(g)).mean()>=.98]
        if len(shell)!=1:
            raise ValueError(f"Expected one mounted leg exterior, found {len(shell)}")
        leg_tris = shell[0].num_tris
        exterior = _coincident(_xyz(shell[0]))
        leg_parts = [("leg",leg,leg_sk,leg.meshes),("leg_cap",body,body_sk,caps)]
    def extract(mesh, geometry, table):
        ji,weights = _skin(mesh,geometry)
        reindex = np.array([names.index(n) if n in names else 0 for n,_ in table])
        missing = {table[v][0] for v in np.unique(ji[weights>0]) if table[v][0] not in names}
        if missing:
            raise ValueError(f"No anatomical binding for {missing}")
        ji = reindex[ji]
        return geometry,fit.vertices(_xyz(geometry),ji,weights),ji,weights

    groups = {"body": [],"head":[],"leg":[],"leg_cap":[]}
    removed = 0
    for g in cut.meshes:
        part = extract(cut,g,fit.creature)
        j,w = part[2:]
        dup = np.array([n.startswith(prefix) for n in names])[j]
        head = (dup*w).sum(1)
        faces = _points(g)
        if np.any((head[faces].max(1)>.01)&(head[faces].min(1)<.99)):
            raise ValueError("A face mixes detached and attached head joints")
        h = head[faces].mean(1)>.5
        if h.any():
            groups["head"].append((part,faces[h]))
        if (~h).any():
            leg_face = exterior(_xyz(g))[faces].all(1)
            removed += int(leg_face.sum())
            groups["body"].append((part,faces[~h],faces[~h & ~leg_face]))
    if abs(removed-leg_tris)>2:
        raise ValueError(f"The detached leg {leg_tris} triangles did not match the body ({removed})")
    for key,mesh,sk,draws in leg_parts:
        for g in draws:
            groups[key].append((extract(mesh,g,skeleton_edit.joint_table(sk)),_points(g)))
    data, receipts = {}, {}
    for name,(stock,sk) in natives.items():
        table = skeleton_edit.joint_table(sk)
        idx = {n:i for i,(n,_) in enumerate(table)}
        shape = shapes[name]
        if shape in ("body_without_head","body_without_head_and_leg"):
            saw = shape=="body_without_head_and_leg"
            parts = [(p,cut if saw else whole) for p,whole,cut in groups["body"]]
            if saw:
                parts += groups["leg_cap"]
        elif shape in ("head","fractured_head"):
            parts = groups["head"]
        elif shape=="leg":
            parts = groups["leg"]
        else:
            raise ValueError(f"No supported native cut anatomy for {name}")
        out,report = [],{}
        shard_groups = None
        if shape=="fractured_head":
            shard_groups,report = _shards([(p[1],faces) for p,faces in parts],stock)
        draw_names = []
        for i,((g,pos,ji,w),faces) in enumerate(parts):
            if not len(faces):
                continue
            if parts is groups["head"]:
                labels = shard_groups[i] if shard_groups else np.full(len(faces),idx["head"])
                for joint in np.unique(labels):
                    geom = _surface(g,faces[labels==joint],pos,int(joint),len(table),bases,w,ji,rigid=True)
                    out.append(geom)
                    draw_names.append(g.name.decode())
            else:
                remap = np.asarray([idx.get(donor_names[j],-1) for j in fit.drivers])
                used = np.unique(faces)
                if np.any((remap[ji[used]]<0)&(w[used]>0)):
                    raise ValueError(f"Unbound source cut region in {shape}")
                out.append(_surface(g,faces,pos,np.maximum(remap[ji],0),len(table),bases,w,ji))
                draw_names.append(g.name.decode())
        if len(out)>64 and shard_groups:
            out = _batch_materials(out)
        data[name] = _assemble(stock,out,len(table))
        receipts[name] = report | {"triangles":sum(g.num_tris for g in out),"draws":len(out),"source_draws":draw_names}
    return data,{"source_cut":cut_name,"leg_exterior_triangles":leg_tris,
                 "coincident_body_triangles":removed,"attachments":receipts}


def _batch_materials(draws):
    combined = []
    for material in dict.fromkeys(g.material for g in draws):
        members = [g for g in draws if g.material==material]
        indices, n = [], 0
        for g in members:
            indices.append(_points(g).astype(np.uint32)+n)
            n += g.num_verts
        if n>65535:
            raise ValueError("Native shard material exceeds the 16-bit vertex stream")
        packed = b"".join(g.verts for g in members)
        pts = np.frombuffer(packed,">f4").reshape(-1,12)[:,:3]
        combined.append(replace(members[0],verts=packed,indices=np.concatenate(indices).astype(">u2").tobytes(),
                                bounds=pack_bounds(pts.min(0),pts.max(0))))
    return combined
