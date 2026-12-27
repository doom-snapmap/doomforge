"""PC mapProcFile003 and CM 1.00 in local units. Read on the base multiplayer set."""
from collections import Counter
from dataclasses import replace
from hashlib import sha256
from itertools import islice
import math
import re

import numpy as np
from PIL import Image

from mounts.sdk.core.world import (Acoustics, Anchor, Behavior, Collision, Frame, Light,
                                  Look, Model, Probe, Sky, Speaker, Surface, World)
from . import material, read, sound, static_mesh


def floats(text):
    return tuple(map(float, text.split()))


def parse_proc(text):
    """Proc triangles are already clockwise. Internal child zero denotes solid."""
    tokens = iter(re.findall(r'"[^"]*"|[^\s(){}]+|[{}]', read.uncomment(text)))

    def expect(word):
        if next(tokens) != word:
            raise ValueError(f"Expected {word} in proc model")

    def values(n):
        return tuple(map(float, islice(tokens, n)))

    expect("mapProcFile003")
    models = {}
    while (section := next(tokens)) == "model":
        expect("{")
        name = next(tokens).strip('"')
        if name in models:
            raise ValueError(f"Duplicate proc model {name}")
        draws = []
        for _ in range(int(next(tokens))):
            expect("{")
            shader = next(tokens).strip('"').lower()
            n, count = int(next(tokens)), int(next(tokens))
            vertices = np.fromiter(islice(tokens, 8*n), float, count=8*n).reshape(n, 8)
            faces = np.fromiter(islice(tokens, count), int, count=count).reshape(-1, 3)
            draws.append(Surface(shader, vertices[:, :3], vertices[:, 3:5], faces, vertices[:, 5:]))
            expect("}")
        expect("}")
        models[name] = tuple(draws)

    if section != "interAreaPortals":
        raise ValueError("Proc is missing its area graph")
    expect("{")
    areas = int(next(tokens))
    portals = []
    for _ in range(int(next(tokens))):
        n, a, b = (int(next(tokens)) for _ in range(3))
        portals.append((a+1, b+1, tuple(values(3) for _ in range(n))))
    expect("}")
    expect("nodes")
    expect("{")
    nodes = []
    for _ in range(int(next(tokens))):
        plane = values(4)
        children = [int(next(tokens)), int(next(tokens))]
        nodes.append((plane, *(c+1 if c > 0 else c for c in children)))
    expect("}")
    return models, Acoustics(tuple(nodes), tuple(portals), (1,)*areas)


def parse_cm(text):
    """Keep the trace polygons and their actual plane normals, including invisible clips."""
    if not text.startswith('CM "1.00"'):
        raise ValueError("Expected CM 1.00")
    out = {}
    for name, body in re.findall(r'collisionModel "([^"]+)" \{(.*?)(?=\ncollisionModel |\Z)',
                                 read.uncomment(text), re.S):
        def table(key):
            part = body.split(key, 1)[1].split("{", 1)[1].split("}", 1)[0]
            return [row.split() for row in re.findall(r'\(([^()]*)\)', part)]
        points = np.asarray(table("vertices"), float)
        edges = np.asarray(table("edges"), int)
        faces, normals = [], []
        for ring, normal, shader in re.findall(r'\d+\s*\(([^)]+)\)\s*\(([^)]+)\)[^"\n]+"([^"]+)"',
                                                body.partition("polygons")[2].partition("brushes")[0]):
            if shader.endswith(("/trigger", "/visportal", "/areaportal", "/nonsolid")):
                continue
            ids = [edges[abs(i), int(i < 0)] for i in map(int, ring.split())]
            for j in range(1, len(ids)-1):
                faces.append([ids[0], ids[j], ids[j+1]])
                normals.append(floats(normal))
        if faces:
            tri = points[faces]
            n = np.cross(tri[:, 1]-tri[:, 0], tri[:, 2]-tri[:, 0])
            flip = np.sum(n*np.asarray(normals), axis=1) < 0
            tri[flip] = tri[flip, ::-1]
        else:
            tri = None
        out[name] = points, tri
    return out


def _basis(entity):
    if "rotation" in entity:
        return np.array(floats(entity["rotation"])).reshape(3, 3)
    yaw = math.radians(float(entity.get("angle", 0)))
    c, s = math.cos(yaw), math.sin(yaw)
    return np.array([[c, s, 0], [-s, c, 0], [0, 0, 1]])


def _origin(entity):
    return floats(entity.get("origin", "0 0 0"))


def _screen(mount, gui):
    """Use the first mounted background layer as the static GUI surface."""
    if gui in mount.members:
        for path in re.findall(r'(?i)background\s+"([^"]+)"',read.uncomment(mount.text(gui))):
            key = path.lower().removesuffix(".tga")+".tga"
            if key in mount.members:
                return key
    return None


def _sky(mount, catalog, names):
    for name in sorted(names):
        body = catalog.get(name,"")
        camera = re.search(r"\bcameracubemap\s+([\w/]+)",body)
        if camera and "skybox" in body:
            suffix = ("forward","back","left","right","up","down")
            faces = {axis:np.array(material._tga(mount,camera[1]+"_"+side).convert("RGBA"))
                     for axis,side in zip(("px","nx","py","ny","pz","nz"),suffix,strict=True)}
            return Sky(name,faces)


def _looks(mount, catalog, names, notes):
    for name in sorted(names):
        body = catalog.get(name, catalog.get(name.removesuffix(".tga"),""))
        maps = material._maps(body)
        images = {}
        for key, path in maps.items():
            if key not in ("diffusemap", "bumpmap", "specularmap", "add", "blend", "filter"):
                continue
            if path.startswith("_"):
                continue
            try:
                images[key] = (material._bump(mount, path) if key == "bumpmap"
                               else material._tga(mount, path))
            except (ValueError, FileNotFoundError, KeyError) as error:
                notes.append(f"{name} {key}: {error}")
        base = images.get("diffusemap") or images.get("blend") or images.get("filter")
        if not base:
            for path in [name, *re.findall(r'\bmap\s+([\w./]+)', body)]:
                if path.removesuffix(".tga")+".tga" in mount.members:
                    base = material._tga(mount, path)
                    break
        alpha_map = re.search(r"\bmakealpha\(\s*([\w./]+)",body)
        flare = "deform flare" in body and "_quadratic" in body
        particle = "deform particle" in body
        if not base and alpha_map:
            src = material._tga(mount,alpha_map[1]).convert("L")
            base = Image.merge("RGBA",(src,src,src,src))
        if not base and flare:
            y,x = np.mgrid[-1:1:64j,-1:1:64j]
            intensity = np.rint(255*np.maximum(0,1-x*x-y*y)**2).astype("u1")
            base = Image.fromarray(np.repeat(intensity[:,:,None],4,axis=2))
        if not base and particle:
            # A particle emitter's source polygon is invisible in the render pass.
            base = Image.new("RGBA",(8,8),(0,0,0,0))
        if not base and "specularmap" in images:
            base = Image.new("RGBA",images["specularmap"].size,(0,0,0,255))
        if not base:
            notes.append(f"{name}: procedural or unavailable base, using neutral reflectance")
            base = Image.new("RGBA", (8, 8), (32, 32, 32, 255))
        normal = images.get("bumpmap") or Image.new("RGB", (1, 1), (128, 128, 255))
        spec = images.get("specularmap") or Image.new("RGB", (1, 1))
        glow = (np.asarray(base.convert("RGB"),float)/255)**2 if flare or name.startswith("guis/") else None
        for stage in material._stages(body, "add"):
            path = material._maps("{"+stage+"}")["add"]
            if path.removesuffix(".tga")+".tga" in mount.members:
                image = material._tga(mount, path).resize(base.size)
                rgb = (material._tinted(image, stage)/255)**2
                glow = rgb if glow is None else glow+rgb
        yield Look(name, np.array(base.convert("RGBA")), np.array(normal.convert("RGB")),
                   np.array(spec.convert("RGB")), glow, material._smoothness(),
                   bool(flare or particle or alpha_map or "alphatest" in body or "decal" in body))


def _speakers(mount, rows, context):
    """Bind both bare WAV names and sound shaders, preserving sample variants."""
    names = {e["s_shader"].lower() for e in rows}
    shaders = sound._shaders(mount, names)
    bank = sound._Bank(context.salt, context.key)
    events, speakers = {}, []
    for e in rows:
        name = e["s_shader"].lower()
        settings = shaders.get(name) or sound._Shader.parse(name)
        shader = replace(settings, near=float(e.get("s_mindistance", settings.near)),
                         far=float(e.get("s_maxdistance", settings.far)),
                         volume=float(e.get("s_volume", settings.volume)),
                         looping=e.get("s_looping", str(int(settings.looping))) == "1")
        if shader not in events:
            files = [sound.sample_path(mount, path) for path in shader.files]
            if not files:
                raise ValueError(f"No samples for {name}")
            event = f"{context.key}_{len(events):03}"
            bank.event(event, shader, [bank.sample(mount, path) for path in files])
            events[shader] = "sounds/" + event
            context.write(events[shader]+".decl", '{ inherit = "default"; edit = {} }\n')
        speakers.append(Speaker(e["name"], _origin(e), events[shader], 0.,
                                40*shader.near, 40*shader.far, e.get("s_waitfortrigger") == "1"))
    context.write(f"sounds/{context.key}.bnk", bank.serialize())
    return tuple(speakers), len(bank.samples)


def _motion(e, clip, script, sequence, targets):
    name, kind, point = e["name"], e["classname"], _origin(e)
    ext = np.ptp(clip.reshape(-1, 3), axis=0)
    spec = dict(entity=name)
    if kind == "func_door":
        direction = float(e.get("movedir", e.get("angle", 0)))
        theta = math.radians(direction)
        axis = np.array((0, 0, 1 if direction == -1 else -1) if direction < 0
                        else (math.cos(theta), math.sin(theta), 0))
        distance = np.dot(abs(axis), ext)-float(e.get("lip", 8))
        return Behavior("door", name, dict(**spec, closed=point, open_offset=tuple(axis*distance),
                        duration=float(e.get("time", abs(distance)/float(e.get("speed", 400)))),
                        hold_time=float(e.get("wait", 3)) if float(e.get("wait", 3)) >= 0 else False,
                        auto_open_radius=0 if e.get("no_touch") == "1" else float(e.get("triggersize", 120))))
    if kind == "func_plat":
        dz = float(e.get("height", ext[2]-8))
        bottom = (*point[:2], point[2]-dz)
        return Behavior("elevator", name, dict(**spec, stops=[point, bottom], speed=float(e.get("speed", 100))))
    spin = re.search(r'\$'+re.escape(name)+r"\.rotate\s*\(\s*'([^']+)", script)
    if spin or kind == "func_rotating":
        rate = floats(spin[1]) if spin else (float(e.get("speed", 100)),)
        speed = max(rate, key=abs)
        axis = (0, 1, 0) if "y_axis" in e else (1, 0, 0) if "x_axis" in e else (0, 0, 1)
        return Behavior("rotator", name, dict(**spec, axis=axis, deg_per_sec=speed))
    actor = r'\$'+re.escape(name)
    shell = re.search(actor+r"\.rotateOnce\s*\(\s*'([^']+)", sequence)
    angle = shell or re.search(actor+r"\.rotateOnce\s*\(\s*'([^']+)", script)
    timers = re.findall(actor+r"\.time\s*\(\s*([\d.]+)", script)
    duration = float(timers[-1] if timers else e.get("time", 1))
    start, end = point, targets.get(name, point)
    move = re.search(actor+r"\.move\s*\(\s*(\w+),\s*([\d.]+)", script)
    if move:
        delta = dict(UP=(0,0,1), DOWN=(0,0,-1), FORWARD=_basis(e)[0])[move[1]]
        end = tuple(point + np.array(delta)*float(move[2]))
    # Expand the two non-rendering pivot chains into room-local stop poses.
    parent = re.match(r"(snl2_pl\d)_(spin|wire)",name)
    if parent:
        up = re.search(r'\$'+parent[1]+r"_spin_anc.move\s*\(\s*UP,\s*([\d.]+)", script)
        end = (*point[:2],point[2]+float(up[1]))
    if angle:
        start = dict(position=point,angles=(0,0,0))
        end = dict(position=end,angles=floats(angle[1]))
    if shell:
        spec["cycle"] = (5.,5.5,0.,3.75)
    elif name.startswith("snl2_pl"):
        spec["cycle"] = (5.,5.5,.75,2.75)
        if move and move[1] == "DOWN":
            spec["auto_start"] = True
            spec["cycle"] = (5.,5.5,2.75,.75)
    elif name.startswith("laser_"):
        spec["cycle"] = (5.,30.5,8.,20.5)
    elif name.startswith("spec_mover"):
        spec["cycle"] = (5.,30.5,12.5,18.5)
    elif angle:
        spec["ping_pong"] = True
    return Behavior("mover", name, dict(**spec, stops=[start, end], duration=duration))


def read_world(mount, package, context):
    stem = package["map"]
    raw = {ext: mount.text(stem+"."+ext) for ext in ("proc", "cm", "map", "script")}
    models, graph = parse_proc(raw["proc"])
    cm = parse_cm(raw["cm"])
    entities = [dict(re.findall(r'"([^"]+)"\s+"([^"]*)"', row)) for row in
                re.split(r"(?m)^// entity \d+", raw["map"])[1:]]
    by_name = {e["name"]: e for e in entities if "name" in e}
    counts = Counter(e["classname"] for e in entities)
    counts.update(areas=len(graph.slots), portals=len(graph.portals), surfaces=sum(map(len, models.values())))
    for name, expected in package["expected"].items():
        if counts[name] != expected:
            raise ValueError(f"{stem}: expected {expected} {name}, got {counts[name]}")
    surfaces = [s for i in range(len(graph.slots)) for s in models["_area"+str(i)]]
    anchors, motions, behaviors, lights, notes = [], [], [], [], []
    solids = [cm["worldMap"][1]]
    cache = {}
    script = read.uncomment(raw["script"])
    sequence = script.split("void "+package["sequence"]+"()", 1)[1].split("}", 1)[0]
    targets = {actor: _origin(by_name[target]) for actor, target in
               re.findall(r'\$(\w+)\.moveTo\s*\(\$(\w+)', script) if target in by_name}
    for e in entities:
        kind, name, point = e["classname"], e.get("name"), _origin(e)
        basis = _basis(e)
        if kind == "light":
            lights.append(Light(name, point, floats(e["light_radius"]), floats(e.get("_color", "1 1 1")),
                                floats(e.get("light_center", "0 0 0")), tuple(map(tuple, basis)),
                                e.get("noshadows") != "1"))
        elif kind in ("info_player_deathmatch", "info_player_start", "info_player_teleport"):
            anchors.append(Anchor(name, point, float(e.get("angle", 0))))
        elif kind in ("trigger_hurt", "trigger_multiple"):
            verts = cm[name][0] @ basis + point
            spec = dict(mins=tuple(verts.min(0)), maxs=tuple(verts.max(0)))
            if kind == "trigger_hurt":
                spec.update(damage=int(e["def_damage"].split("_")[-1]), interval=1, enabled=e.get("on") != "0")
                if not spec["enabled"]:
                    spec["cycle"] = (5.,30.5,11.,18.5)
                behaviors.append(Behavior("hazard_volume", name, spec))
            else:
                target = by_name[e["target"]]
                spec.update(destination=dict(anchor=_origin(target), yaw=float(target.get("angle", 0))))
                behaviors.append(Behavior("teleporter", name, spec))
        elif kind in ("func_static", "func_fracture", "func_mover", "func_rotating", "func_door", "func_plat"):
            key = e["model"].lower()
            if key.endswith((".ase", ".lwo")) and key not in cache:
                data = static_mesh.ase(mount.text(key)) if key.endswith(".ase") else static_mesh.lwo(mount.read(key))
                cache[key] = tuple(Surface(s.material.lower(), s.positions, s.uvs, s.indices) for s in data)
            source = cache[key] if key in cache else models[e["model"]]
            if not source and cm.get(name, (None, None))[1] is None:
                anchors.append(Anchor(name, point))
                continue
            local = tuple(replace(s, positions=s.positions @ basis,
                                  normals=None if s.normals is None else s.normals @ basis) for s in source)
            if e.get("gui") and (screen := _screen(mount,e["gui"].lower())):
                local = tuple(replace(s,material=screen) if s.material=="textures/common/entitygui" else s
                              for s in local)
            tri = cm.get(name, (None, None))[1]
            if tri is not None:
                tri = tri @ basis
            elif local:
                tri = np.concatenate([s.positions[s.faces[:, ::-1]] for s in local])
            if kind in ("func_static", "func_fracture"):
                surfaces.extend(replace(s, positions=s.positions + point) for s in local)
                if tri is not None and e.get("solid") != "0" and e.get("noclipmodel") != "1":
                    solids.append(tri + point)
            else:
                motions.append(Model(name, point, local, tri))
                behaviors.append(_motion(e, tri, script, sequence, targets))
    switch = by_name[package["switch"]]
    behaviors.append(Behavior("interactable", switch["name"],
                              dict(at=_origin(switch), reach=96, toggle=package["switch_doors"],
                                   motion=package["switch_motion"][0], sounds=package["switch_sound"])))
    speakers, sample_count = _speakers(mount, [e for e in entities if e["classname"] == "speaker"], context)
    names = {s.material for s in surfaces} | {s.material for m in motions for s in m.surfaces}
    catalog, _, _ = material._catalog(mount)
    sky = _sky(mount,catalog,names)
    if sky:
        names.remove(sky.name)
    looks = tuple(_looks(mount,catalog,names,notes))
    positions = np.concatenate([*(s.positions for s in surfaces), *(t.reshape(-1,3) for t in solids),
                                *(m.clip.reshape(-1,3)+m.origin for m in motions),
                                [x.origin for x in (*lights,*speakers,*anchors)]])
    frame = Frame(tuple(np.r_[positions.min(0)-32, positions.max(0)+32]))
    anchors.sort(key=lambda a: not by_name[a.name]["classname"].startswith("info_player"))
    probes = tuple(Probe(f"probe_{i}", a.origin, (600., 600., 400.)) for i, a in enumerate(anchors[:12]))
    return World(frame, tuple(surfaces), Collision.classify(np.concatenate(solids)),
                 looks, sky=sky, acoustics=replace(graph, environments=((anchors[0].origin, "sp_foundry_mainroom", "int_large"),)),
                 lights=tuple(lights), probes=probes, speakers=speakers, models=tuple(motions),
                 anchors=tuple(anchors), behaviors=tuple(behaviors),
                 evidence=dict(counts=dict(counts), external_models=len(cache), samples=sample_count,
                               notes=notes, inputs={k:sha256(v.encode()).hexdigest() for k,v in raw.items()}))
