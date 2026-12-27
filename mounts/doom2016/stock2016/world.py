"""Read stock map companions and translate selected entities in one common frame.

R3, base 13954591. Intact geometry stays in its original coordinate frame.
Only cut geometry is recentered, including light, probe and actor origins.
"""
from dataclasses import replace
import re
import struct

import numpy as np

from mounts.sdk.core.decl.iddecl_text import parse
from mounts.sdk.core.world import (Acoustics, Anchor, Collision, Frame, IDENTITY, Light,
                                  Model, Probe, Speaker, Surface, World, ZERO)
from mounts.sdk.core.world_geometry import box_surfaces, clip, traces
from mounts.sdk.doom2016.model.bmodel import draw_geometry_spans
from mounts.sdk.doom2016.world.collision import triangles


def _draws(data):
    previous = 12
    for name, start, nv, ni in draw_geometry_spans(data):
        pos = previous + 4 + len(name) + (16 if data[0] == 27 else 12)
        patches = []
        while pos < start-52:
            count, = struct.unpack_from("<I", data, pos)
            patches.append(data[pos+4:pos+4+count].decode().lower())
            pos += 4+count
        if pos != start-52 or ni % 3:
            raise ValueError("Invalid combined draw header")
        previous = start + 48*nv + 2*ni + 32
        yield name.decode().lower(), tuple(patches), start, nv, ni


def _crop(data, bounds, origin, transform=None):
    """Clip only intersecting draws. The last two tail words are discrete patch data."""
    for name, patches, offset, nv, ni in _draws(data):
        vertices = np.ndarray((nv, 12), ">f4", data, offset, strides=(48, 4))
        xyz = vertices[:, :3].astype(float)
        if transform is not None:
            point, linear = transform
            xyz = xyz @ linear + point
        if np.any(xyz.min(0) > bounds[3:]) or np.any(xyz.max(0) < bounds[:3]):
            continue
        indices = np.frombuffer(data, ">u2", ni, offset+48*nv).reshape(-1, 3)
        p = xyz[indices]
        indices = indices[((p.max(1) >= bounds[:3]) & (p.min(1) <= bounds[3:])).all(1)]
        if not len(indices):
            continue
        bytes_ = np.ndarray((nv, 48), "u1", data, offset)
        directions = bytes_[:, 20:28].astype(float)
        if transform is not None:
            for start, matrix in ((0, np.linalg.inv(linear).T), (4, linear)):
                d = (directions[:, start:start+3]-128) @ matrix
                directions[:, start:start+3] = 128+127*d/np.maximum(1e-9, np.linalg.norm(d, axis=1, keepdims=True))
        secondary = vertices[:, 8:10].astype(float)
        streams = np.column_stack((xyz, vertices[:, 3:5], directions, bytes_[:, 28:32],
                                   secondary, bytes_[:, 40:48]))
        data_out = clip(streams[indices], bounds, discrete=slice(19,None)).reshape(-1, streams.shape[1])
        if not len(data_out):
            continue
        packed = np.clip(np.rint(data_out), 0, 255).astype("u1")
        tail = np.column_stack((data_out[:, 17:19].astype(">f4").view("u1"), packed[:, 19:]))
        yield Surface(name, data_out[:, :3]-origin, data_out[:, 3:5],
                      np.arange(len(data_out)).reshape(-1, 3), packed[:, 5:9],
                      packed[:, 9:13], packed[:, 13:17], tail, patches)


def _fields(tree):
    return {x.key: _fields(x.children) if x.children is not None else x.value.strip('"') for x in tree}


def _vec(values, default=ZERO, keys="xyz"):
    return tuple(float(values.get(key, d)) for key, d in zip(keys, default, strict=True))


def _entities(text):
    for block in text.split("\nentity {")[1:]:
        match = re.search(r'entityDef\s+(\S+)\s*\{', block)
        if not match:
            continue
        kind = re.search(r'class = "([^"]+)"', block)
        if kind and kind[1] in {"idWorldspawn", "idStaticEntity", "idDynamicEntity", "idLight", "idSpeaker",
                              "idPlayerStart", "idSoundEnvironment", "idEnvArea"}:
            yield kind[1], match[1].lower(), _fields(parse("{\n"+block[match.end():])).get("edit", {})


def read_world(archive, package):
    stem = package["map"]
    if not re.fullmatch(r"maps/game/(?:mp|sp)/[\w/]+", stem):
        raise ValueError("Choose an installed map stem")
    leaf = stem.split("/")[-1]
    crop = package.get("crop")
    data = archive.data(stem+"/_combo/world.bcm")
    bounds = np.array(crop or struct.unpack_from(">6f", data, 25))
    origin = np.round((bounds[:3]+bounds[3:])/2) if crop else np.zeros(3)
    local = tuple(bounds-np.tile(origin, 2))
    frame = Frame(local, tuple(origin))
    refs, notes = {}, []
    materials = set()

    def ref(path, role="dependency"):
        refs[path, role] = archive.reference(path, role)

    def typed(kind, key):
        entry = archive.logical.get((kind, key.lower()))
        if entry:
            ref(entry[2])
            return True
        return False

    for key in ("mega.decl", "megatrans.decl"):
        path = stem+"/"+key
        if path in archive.physical:
            if b'landPageFile "'+stem.encode()+b'"' not in archive.data(path):
                raise ValueError(f"Unexpected land backing for {path}")
            ref(path)
    ref("virtualtextures/"+stem+".pages", "external")
    ref(stem+".entities", "input")
    raw = archive.data(stem+"/_combo/_world.bmodel")
    solids = triangles(data, contents=0x19 if crop else 9)
    if crop:
        ref(stem+"/_combo/_world.bmodel", "input")
        ref(stem+"/_combo/world.bcm", "input")
        surfaces = list(_crop(raw, bounds, origin))
        walls = tuple(box_surfaces(package["cut_material"], local, inside=True))
        surfaces.extend(walls)
        clipped = clip(solids, bounds)-origin
        # Keep the enclosing cut planes out of the playable supports.
        solids = np.concatenate((clipped, traces(walls)))
    else:
        surfaces = []
        for name, patches, *_ in _draws(raw):
            materials.update((name, *patches))
        ref(stem+"/_combo/_world.bmodel", "palette")
        ref(stem+"/_combo/world.bcm", "_combo/world.bcm")
        ref(stem+"/_combo/_world.tome", "_combo/_world.tome")
        for ext in ("sbsp", "ambientsh", "baas_monster48", "baas_monster96", "baas_monster128"):
            ref(("generated/" if ext.startswith("baas") else "")+stem+"/"+leaf+"."+ext, "leaf."+ext)
    lights, probes, speakers, models, anchors, envs, zones = [], [], [], [], [], [], []
    props = 0
    for kind, name, edit in _entities(archive.data(stem+".entities").decode("utf8", "replace")):
        if kind == "idWorldspawn":
            environment = edit["envSettings"]
            if not typed("env", environment):
                raise ValueError(f"Missing environment {environment}")
            continue
        position = np.array(_vec(edit.get("spawnPosition", {})))
        if crop and (np.any(position < bounds[:3]) or np.any(position > bounds[3:])):
            continue
        point = tuple(position-origin)
        matrix = edit.get("spawnOrientation", {}).get("mat", {})
        basis = tuple(_vec(matrix.get(f"mat[{i}]", {}), row) for i,row in enumerate(IDENTITY))
        if kind == "idLight":
            radius = _vec(edit.get("lightRadius", {}), (300, 300, 300))
            center = _vec(edit.get("lightCenter", {}))
            if edit.get("lightType") == "LIGHT_PROBE":
                key = "lightprobes/"+name+"_compressed.bimage"
                ref(stem+"/"+key, key)
                probes.append(Probe(name, point, radius, center))
            else:
                color = _vec(edit.get("lightColor", {}), (1,1,1), "rgb")
                spot_block = edit.get("spotLight", edit)
                projection = tuple(_vec(spot_block.get(k, {})) for k in ("lightTarget", "lightRight", "lightUp"))
                cast = edit.get("castShadows")
                shadows = (cast == "true") if cast is not None else (edit.get("noShadows") != "true")
                lights.append(Light(name, point, radius, color, center, basis, shadows,
                                    projection if edit.get("lightType") == "LIGHT_SPOT" else ()))
        elif kind == "idPlayerStart":
            anchors.append(Anchor(name, point, float(np.degrees(np.arctan2(*basis[0][1::-1])))))
        elif kind == "idSoundEnvironment" and edit.get("environment"):
            envs.append((point, edit["environment"], edit.get("gunEnvironment", "int_large")))
        elif kind == "idEnvArea" and "envEffectsDecl" in edit:
            if typed("env", edit["envEffectsDecl"]):
                zones.append((point, edit["envEffectsDecl"]))
        elif kind == "idSpeaker" and edit.get("soundShader"):
            shader = edit["soundShader"].lower()
            key = package.get("speaker_events",{}).get(shader,shader)
            parms = edit.get("parms", {})
            banks = archive.banks.get(key)
            if banks and typed("sound", key):
                ref(banks[0], "external")
                speakers.append(Speaker(name, point, key, float(parms.get("volume", {}).get("min", 0)),
                                        float(parms.get("minDistance", 40)), float(parms.get("maxDistance", 600)),
                                        edit.get("waitForTrigger")=="true"))
            else:
                notes.append(f"{name}: no verified SFX bank and shader for {key}")
        elif kind in ("idStaticEntity", "idDynamicEntity"):
            info = edit.get("renderModelInfo", {})
            model = info.get("model", "").lower()
            if not model or kind == "idDynamicEntity" and "/skies/" not in model:
                continue
            entry = archive.logical.get(("model", model))
            if not entry:
                notes.append(f"{name}: no independent model for {model}")
                continue
            ref(entry[2])
            scale = _vec(info.get("scale", {}), (1,1,1))
            source = archive.data(entry[2])
            if crop:
                surfaces.extend(_crop(source, bounds, origin, (position, np.diag(scale) @ basis)))
            else:
                for mat, patches, *_ in _draws(source):
                    materials.update((mat, *patches))
                models.append(Model(name, point, reference=model, basis=basis, scale=scale))
            props += 1
    for draw in surfaces:
        materials.update((draw.material, *draw.patches))
    for key in sorted(materials):
        if not typed("material", key):
            raise ValueError(f"Missing installed material {key}")
    if not anchors or not probes:
        raise ValueError("Choose a playable region with travel anchors and reflections")
    collision = Collision(solids, Collision.classify(clipped).floors) if crop else Collision.classify(solids)
    return World(frame, tuple(surfaces), collision,
                 acoustics=Acoustics(environments=tuple(envs[:1] if crop else envs)),
                 lights=tuple(lights), speakers=tuple(speakers), probes=tuple(probes), models=tuple(models),
                 anchors=tuple(anchors), environment=environment, resources=tuple(refs.values()),
                 evidence=dict(props=props, materials=len(materials), zones=zones, notes=notes))
