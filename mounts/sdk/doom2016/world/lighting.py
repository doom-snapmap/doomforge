"""Order-two diffuse bounce approximation and BC6H UF16 reflection fields.

R2 establishes the order and transformations, not the radiometric scale.
The low-frequency fit uses ellipsoidal falloff and a diffuse reflector.
"""
import struct
import numpy as np

from . import ambient


def directions(side):
    v,u = np.mgrid[:side,:side] * (2/side) - 1 + 1/side
    one = np.ones_like(u)
    for axes in ((one,-v,-u),(-one,-v,u),(u,one,v),(u,-one,-v),
                 (u,-v,one),(-u,-v,-one)):
        xyz = np.stack(axes, axis=-1)
        yield xyz/np.linalg.norm(xyz, axis=-1, keepdims=True)


def _energy(world, points):
    if world.lights:
        centers = np.array([np.add(light.origin, np.array(light.center) @ light.basis) for light in world.lights]).reshape(-1, 3)
        radii = np.maximum(1, [np.abs(light.basis).T @ light.radius for light in world.lights]).reshape(-1, 3)
        delta = centers[None,:,:] - points[:,None,:]
        distance = np.linalg.norm(delta, axis=2, keepdims=True)
        gain = 1 / (1 + np.sum((delta/radii)**2, axis=2, keepdims=True))**2
        rays = delta/np.maximum(1,distance)
        for j, light in enumerate(world.lights):
            if light.projection:
                target, right, up = (np.asarray(v, dtype=np.float64) for v in light.projection)
                t_len = max(1.0, float(np.linalg.norm(target)))
                axis = target / t_len
                half_tan = max(float(np.linalg.norm(right)), float(np.linalg.norm(up))) / t_len
                cos_outer = 1.0 / np.sqrt(1.0 + half_tan * half_tan)
                cos_theta = np.einsum("ik,k->i", -rays[:, j, :], axis)
                cone = np.clip((cos_theta - cos_outer) / max(0.05, 1.0 - cos_outer), 0.0, 1.0) ** 2
                gain[:, j, 0] *= 0.08 + 0.92 * cone
        energy = gain*np.array([light.color for light in world.lights]).reshape(-1, 3)
    else:
        rays = np.zeros((len(points), 0, 3))
        energy = np.zeros((len(points), 0, 3))
    if world.ambient.directional:
        dirs, colors = zip(*world.ambient.directional)
        shape = (len(points), len(colors), 3)
        rays = np.concatenate((rays, np.broadcast_to(dirs, shape)), axis=1)
        energy = np.concatenate((energy, np.broadcast_to(colors, shape)), axis=1)
    return rays, energy


def _basis(direction):
    x,y,z = np.moveaxis(direction,-1,0)
    return np.stack((np.full_like(x,.282095), -.488603*y, .488603*z, -.488603*x,
                     1.092548*x*y,1.092548*y*z,.315392*(3*z*z-1),1.092548*x*z,
                     .546274*(x*x-y*y)),axis=-1)


def surface_irradiance(world, positions, normals):
    """Evaluate direct local light and ambient hemisphere irradiance at surface vertices."""
    pts = np.asarray(positions, dtype=np.float32).reshape(-1, 3)
    nrm = np.asarray(normals, dtype=np.float32).reshape(-1, 3)
    nrm = nrm / np.maximum(1.e-8, np.linalg.norm(nrm, axis=1, keepdims=True))
    out = np.broadcast_to(np.asarray(world.ambient.minimum, dtype=np.float32), (len(pts), 3)).copy()
    for i in range(0, len(pts), 512):
        p_chunk, n_chunk = pts[i:i+512], nrm[i:i+512]
        rays, energy = _energy(world, p_chunk)
        if rays.shape[1]:
            ndotl = np.maximum(0.0, np.einsum("ik,ijk->ij", n_chunk, rays))
            # Soft wrap term approximates local bounce inside rooms so decals on indirect walls stay natural.
            weight = 0.75 * ndotl + 0.25 * world.ambient.reflectance
            out[i:i+512] += np.einsum("ij,ijc->ic", weight, energy)
    return np.clip(out, 0.04, 1.0)


def indirect_irradiance(world, positions, normals):
    """Evaluate four-band SH indirect diffuse irradiance matching .ambientsh on dynamic actors."""
    cfg = world.ambient
    pts = np.asarray(positions, dtype=np.float32).reshape(-1, 3)
    nrm = np.asarray(normals, dtype=np.float32).reshape(-1, 3)
    nrm = nrm / np.maximum(1.e-8, np.linalg.norm(nrm, axis=1, keepdims=True))
    floor_l0 = np.asarray(cfg.minimum, dtype=np.float32) * 0.282095
    out = np.empty((len(pts), 3), dtype=np.float32)
    for i in range(0, len(pts), 512):
        p_chunk, n_chunk = pts[i:i+512], nrm[i:i+512]
        direction, energy = _energy(world, p_chunk)
        sh = np.zeros((len(p_chunk), 4, 3), dtype=np.float32)
        if direction.shape[1]:
            sh[:] = np.einsum("ijk,ijc->ikc", _basis(direction)[:, :, :4], energy) * cfg.reflectance
        sh[:, 0, :] += floor_l0
        sh[:, 1:4, :] *= 2.0 / 3.0
        l0_peak = np.maximum(1.e-6, sh[:, 0, :].max(axis=1, keepdims=True))
        compressed = l0_peak / (1.0 + l0_peak / 0.11)
        sh *= (compressed / l0_peak)[:, :, None]
        l1_norm = np.linalg.norm(sh[:, 1:4, :], axis=1, keepdims=True)
        l0_lim = np.maximum(0.0, sh[:, 0:1, :])
        sh[:, 1:4, :] *= np.where(l1_norm > l0_lim, l0_lim / np.maximum(1.e-8, l1_norm), 1.0)
        nx, ny, nz = n_chunk[:, 0:1], n_chunk[:, 1:2], n_chunk[:, 2:3]
        out[i:i+512] = np.maximum(0.0, sh[:, 0, :] - ny * sh[:, 1, :] + nz * sh[:, 2, :] - nx * sh[:, 3, :])
    return out


def bake(world):
    cfg = world.ambient
    lo, hi = np.array(world.frame.bounds).reshape(2,3)
    centers = world.collision.floors.mean(axis=1)
    # Include the player eye band and overhead samples throughout the walk volume,
    # plus sparse exterior vista samples when render geometry extends beyond the playable floor.
    parts = [centers+(0,0,64), centers+(0,0,192),
             [l.origin for l in world.lights], [a.origin for a in world.anchors]]
    if world.surfaces:
        vista = np.vstack([s.positions[::max(1, len(s.positions)//32)] for s in world.surfaces])
        outer = cfg.spacing * 4
        vista = np.unique(np.floor(vista / outer + .5) * outer, axis=0)
        if len(vista) > 768:
            vista = vista[np.linspace(0, len(vista) - 1, 768, dtype=int)]
        parts.append(vista + (0, 0, 64))
    points = np.vstack(parts)
    if world.portals:
        points = np.vstack([points, np.mgrid[tuple(slice(a+64,b,cfg.spacing)
                                                    for a,b in zip(lo,hi))].reshape(3,-1).T])
    points = np.unique(np.floor(points/cfg.spacing + .5)*cfg.spacing, axis=0)
    points = points[((points>=lo)&(points<=hi)).all(1)]
    sh = np.zeros((len(points),9,3))
    for i in range(0,len(points),256):
        direction,energy = _energy(world,points[i:i+256])
        sh[i:i+256] = np.einsum("ijk,ijc->ikc",_basis(direction),energy)*cfg.reflectance
    sh[:,0,:] += np.asarray(cfg.minimum) * .282095
    sh[:,1:4,:] *= 2/3
    sh[:,4:,:] *= .25
    # Compress unoccluded multi-room light stacking proportionally across all 9 SH bands
    # so dynamic hands/weapons/AI match clustered static-world irradiance without HDR blowout.
    l0_peak = np.maximum(1.e-6, sh[:,0,:].max(axis=1, keepdims=True))
    compressed = l0_peak / (1.0 + l0_peak / 0.11)
    sh *= (compressed / l0_peak)[:, :, None]
    return ambient.encode(points,sh.reshape(-1,27))


def _block(rgb):
    # BC6H mode 11 (00011), equal direct 10-bit endpoints, index zero.
    # Unquantized half bit patterns are floor((64*q+32)*31/64).
    q = (np.clip(rgb,0,65504).astype("<f2").view("<u2").astype("<u8")//31).clip(0,1023)
    packed = q[...,0] | q[...,1]<<10 | q[...,2]<<20
    return np.stack((3 | packed<<5 | packed<<35, packed>>29),axis=-1).astype("<u8").tobytes()


def probe_image(world, probe):
    out = bytearray(struct.pack(">8I10s",0xffffffff,0x074d4942,2,128,128,0,7,0,
                                bytes.fromhex("16000000050000000000")))
    direction,energy = _energy(world,np.array([probe.origin]))
    scaled_energy = energy[0] * world.ambient.reflectance
    floor_min = np.asarray(world.ambient.minimum) * .25
    # Integrate a directional lobe over each 4x4 block. Progressively increase roughness.
    for level in range(7):
        side = 128>>level
        for face,ray in enumerate(directions(max(1,side//4))):
            lobe = np.maximum(0, ray @ direction[0].T)**(2**(6-level))
            rgb = lobe @ scaled_energy + floor_min
            rgb = rgb / (1.0 + rgb / 0.45)
            pixels = _block(rgb)
            out.extend(struct.pack(">5I",level,face,side,side,len(pixels)))
            out.extend(pixels)
    return bytes(out)
