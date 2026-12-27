"""Read back module author files, installed aliases and local-only derivatives."""
from collections import Counter
from dataclasses import asdict
from functools import lru_cache
from hashlib import sha256
import json
from pathlib import Path
import re
import struct

import numpy as np

from mounts.sdk.core import sources
from mounts.sdk.doom2016.modfolder.module_sources import materialized, read_plan, read_sources
from mounts.sdk.core.decl.iddecl_text import parse
from mounts.sdk.doom2016.image import bimage
from mounts.sdk.doom2016.model.bmodel import draw_geometry_spans
from mounts.sdk.doom2016.modfolder.authoring import engine_request
from mounts.sdk.doom2016.modfolder.stock2016 import StockIndex
from mounts.sdk.doom2016.sound import bank_check
from mounts.sdk.doom2016.vt import mega2, page
from mounts.sdk.doom2016.world.pack import derivative, module_source, select
from .world_fields import check_ambient, check_collision, check_sound
from .world_nav import check_nav


@lru_cache(maxsize=1)
def _stock_index():
    return StockIndex(sources.source("doom2016-stock").locate())


def _stock_particle_ok(prt: str) -> bool:
    if prt.startswith("particles/"):
        return False
    idx = _stock_index()
    decl_path = f"generated/decls/particle/{prt}.decl"
    if not idx.has_path(decl_path):
        return False
    ptree = _tree(parse(idx.read(decl_path).decode("utf8", "replace")))["edit"]
    for stg in _items(ptree.get("stages", {"num": 0})):
        for prop_key in ("systemProperties", "systemPropertiesGPU"):
            pmat = (stg.get(prop_key) or {}).get("material")
            if pmat and not idx.has_path(f"generated/decls/material/{pmat}.decl"):
                return False
    return True


def need(condition, message):
    if not condition:
        raise ValueError(message)


def _tree(nodes):
    return {n.key: _tree(n.children) if n.children is not None else
            None if n.value == "NULL" else json.loads(n.value) for n in nodes}


def _items(table):
    need(len(table) == table["num"]+1, "Bad counted array")
    return [table[f"item[{i}]"] for i in range(table["num"])]


def _xyz(row):
    return [row[k] for k in "xyz"]


def _probe(data, stock):
    header = (0xffffffff, 0x074d4942, 2, 128, 128, 0, 7, 0, bytes.fromhex("16000000050000000000"))
    need(struct.unpack_from(">8I10s", data) == header, "Expected BC6H UF16 probe")
    pos = 42
    seen = set()
    for _ in range(42):
        level, face, w, h, size = struct.unpack_from(">5I", data, pos)
        pos += 20
        need(level < 7 and face < 6 and w == h == 128 >> level and size == 16*max(1,w//4)**2,
             "Bad probe mip")
        seen.add((level,face))
        if not stock:
            need(all(v & 31 == 3 for v in data[pos:pos+size:16]), "Unexpected direct BC6H block mode")
        pos += size
    need(len(seen) == 42 and len(data) == pos, "Incomplete reflection cube")


def _model(data, materials, stock):
    end, triangles, names = 12, 0, []
    for name, pos, nv, ni in draw_geometry_spans(data):
        need(nv and ni and ni % 3 == 0, "Invalid static draw counts")
        p = end + 4 + len(name) + (12 if data[0] == 27 else 8)
        patches, = struct.unpack_from(">I", data, p)
        p += 4
        materials.add(name.decode("ascii").lower())
        for _ in range(patches):
            size, = struct.unpack_from("<I", data, p)
            materials.add(data[p+4:p+4+size].decode("ascii").lower())
            p += 4+size
        need(p+52 == pos, "Bad patch header")
        positions = np.ndarray((nv,5),">f4",data,pos,(48,4))
        indices = np.frombuffer(data,">u2",ni,pos+48*nv)
        need(np.isfinite(positions).all() and indices.max() < nv, "Bad draw vertices or indices")
        end = pos + nv*48 + ni*2 + 32
        triangles += ni//3
        names.append((name,nv))
    need(triangles, "Empty static model")
    if not stock:
        count, = struct.unpack_from(">I", data, end)
        need(count == len(names), "Missing model material table")
        end += 4
        for i,(name,nv) in enumerate(names):
            row = struct.pack("<I",len(name))+name+struct.pack(">3I",i,0,nv-1)
            need(data[end:end+len(row)] == row, "Wrong model material span")
            end += len(row)
        need(end == len(data), "Trailing model bytes")
    return dict(draws=len(names), triangles=triangles)


def _bank(data, shaders):
    bank = bank_check.parse_bank(data)
    need(bank["bkhd"][0] == 113, "Wrong Wwise revision")
    used = set()

    def walk(key, parents):
        need(key not in parents, "Cyclic audio dependency")
        obj = bank["objs"][key]
        kind = obj["type"]
        if kind == 2:
            media = bank["media"][obj["source"]]
            need(media.startswith(b"RIFF") and len(media) == obj["size"], "Bad Wwise sample")
            used.add(obj["source"])
            return
        children = {3:[obj.get("target")],4:obj.get("actions"),5:obj.get("children"),
                    6:obj.get("children"),7:obj.get("children")}.get(kind)
        need(children, f"No audio behind {key}")
        for child in children:
            walk(child, parents | {key})

    for shader in shaders:
        key = bank_check.fnv1("play_"+shader.split("/")[-1])
        need(bank["objs"][key]["type"] == 4, f"Missing play event {shader}")
        walk(key,set())
    need(used == set(bank["media"]), "Unreachable audio media")
    return len(used)


def _vt(root, family, vt, files, key):
    square = vt["square"]
    path = f"virtual-textures/{family}_sq{square}.mega2"
    need([p for p in files if p.endswith(".mega2")] == [path], "Incorrect unit VT member")
    member = mega2.Member(root/path)
    try:
        need(member.levels == mega2.level_table(square), "Misplaced VT member")
        cells = set()
        for level,x,y,pid in member.cells():
            need(pid not in cells and not page.check(member.page_bytes(pid)), f"Bad VT page {pid}")
            cells.add(pid)
            if level+1 < mega2.LEVELS:
                need(member.page_id(level+1,x//2,y//2) is not None, "Missing VT parent")
        need(len(cells) == member.page_count == vt["pages"], "VT page table mismatch")
        occupied = set()
        for row in vt["rows"]:
            mat = "materials/"+row["material"]+".decl"
            need(mat in files and row["material"].startswith(key+"/"), "Foreign material")
            text = (root/mat).read_text(encoding="utf8")
            fields = dict(line.split(None,1) for line in text.splitlines() if len(line.split(None,1)) == 2)
            kind = row.get("kind", "world")
            if kind == "cutout":
                need(fields.get("ambientprogram") in ('"snapmapplus/world/outsidetrans"', "outsidetrans")
                     and fields.get("covermap") == json.dumps(row["maps"]["diffusemap"])
                     and fields.get("usevirtualmapping") in ("1", "1.000000")
                     and fields.get("landpagefile") == f'"virtual-textures/{family}"',
                     "Wrong cutout material")
            elif kind == "world":
                need(fields.get("ambientprogram") in ('"snapmapplus/world/outside"', "outside")
                     and fields.get("usevirtualmapping") in ("1", "1.000000")
                     and fields.get("landpagefile") == f'"virtual-textures/{family}"',
                     "Wrong world material")
            else:
                need(fields.get("type") == "layered" and fields.get("usevirtualmapping") in ("1", "1.000000")
                     and fields.get("landpagefile") == f'"virtual-textures/{family}"', "Wrong layered material")
            values = np.array(list(map(float,fields["virtualmapping"].strip("{} ").split(","))))
            w,h,x,y = row["rectangle"]
            need(np.allclose(values*mega2.TEXELS,[w,h,x,y],atol=.001,rtol=0), "VT placement mismatch")
            for j in range(y//mega2.PAGE,(y+h-1)//mega2.PAGE+1):
                for i in range(x//mega2.PAGE,(x+w-1)//mega2.PAGE+1):
                    need(member.page_id(0,i,j) is not None and (i,j) not in occupied, "Unowned/overlapping tile")
                    occupied.add((i,j))
            for field, image in row["maps"].items():
                need(fields[field] == json.dumps(image) and image[:-4]+".bimage" in files,
                     f"Unresolved {field} for {mat}")
    finally:
        member.data.close()


def _unit(root, plan, key, room, archive, *, resolved=False):
    files, stats = room["files"], room["stats"]
    salt = plan["salt"]
    base = f"map-modules/{key}/"
    body = f"map-modules/{key}.decl"
    card = f"decls/snapmoduleinfo/{key}.decl"
    palette = f"map-modules/palettes/mega_blessed/{key}.bmodel"
    stem = base+key
    required = {body, card, palette, base+"_combo/world.bcm", stem+"_floor_collision.bcm",
                stem+".ambientsh", stem+".sbsp", f"scripts/{key}.lua", stem+"_walls_floor.bmodel",
                stem+"_single_surface_walls.bmodel", *(f"{stem}_wall_{i}.bmodel" for i in range(4))}
    required.update(stem+f".baas_monster{size}" for size in (48,96,128))
    required.update(base+f"volume_flight_{i}.bcm" for i in range(stats["flight"]))
    need(required <= files.keys(), f"Missing {sorted(required-files.keys())}")
    refs, logical = {}, set()
    for source in room["resources"]:
        ref = archive.reference(source["source"],source["role"])
        need(asdict(ref) == source, f"Installed provider differs for {ref.source}")
        refs[ref.source] = ref
        logical.add(ref.logical.lower())
    if archive:
        source = room["recipe"]["map"]
        need("virtualtextures/"+source+".pages" in refs and source+"/mega.decl" in refs,
             "Missing installed unique VT")
        if not room["recipe"].get("crop"):
            need(base+"_combo/_world.tome" in files and files[palette]["mode"]=="stock", "Incomplete intact world")
    materials, shaders, probes = set(), set(), set()
    data_by_path = {}
    report = dict(nav={}, aliases=0, derived=0, files=len(files))
    for path, row in files.items():
        mode = row["mode"]
        stock = mode == "stock"
        need(engine_request(salt,path) == row["request"], f"Wrong engine request {path}")
        if archive and path != f"scripts/{key}.lua":
            need(mode in ("stock","derived") and (resolved or path == body or not (root/path).exists()),
                 f"Redistributed {path}")
        else:
            need(mode == "owned", f"Unexpected external file {path}")
        if stock:
            ref = refs[row["source"]]
            expected = palette if ref.role=="palette" else base+ref.role.replace("leaf.",key+".",1)
            need(expected == path, f"Wrong alias {path}")
            data = archive.data(ref.source)
            report["aliases"] += 1
        elif mode == "derived":
            data = derivative(row["sha256"]).read_bytes()
            report["derived"] += 1
        else:
            data = (root/path).read_bytes()
        need(len(data) == row["size"] and sha256(data).hexdigest() == row["sha256"], f"Drift in {path}")
        if resolved and mode != "owned":
            need((root / path).read_bytes() == data, f"Installed module differs at {path}")
        if path.endswith(".bmodel"):
            counts = _model(data,materials,stock)
            if path == palette:
                report.update(counts)
        elif path.endswith(".bcm"):
            result = check_collision(data,stock=stock,floor=path==stem+"_floor_collision.bcm",
                                     flight=path.startswith(base+"volume_flight_"))
            if path.endswith("/world.bcm"):
                report["collision"] = result
            if path.endswith("_floor_collision.bcm"):
                report["floor"] = result
        elif ".baas_monster" in path:
            size = int(path.split("monster")[-1])
            report["nav"][size] = check_nav(data,size,stats["portals"],stock=stock)
        elif path.endswith(".ambientsh"):
            report["ambient"] = check_ambient(data,stock=stock)
        elif "/lightprobes/" in path:
            _probe(data,stock)
            probes.add(path)
        elif path.endswith(".bimage"):
            img = bimage.parse(data)
            need(img.mips and img.width and img.height, f"Bad image {path}")
            if path.endswith("/sky.bimage"):
                need({m.dest_z for m in img.mips if m.level==0}==set(range(6)), "Incomplete sky")
                sky = "materials/"+key+"/sky.decl"
                need(sky in files and f'type sky\nimage "images/{key}/sky.tga"' in
                     (root/sky).read_text(encoding="utf8"), "Broken sky binding")
        elif path.startswith("particles/") and path.endswith(".decl"):
            ptree = _tree(parse(data.decode("utf8")))["edit"]
            for tdecl in _items(ptree.get("tableDecls", {"num": 0})):
                need(tdecl + ".decl" in files, f"Missing particle curve table {tdecl}")
            for stg in _items(ptree["stages"]):
                pmat = stg["systemProperties"]["material"]
                if pmat.startswith("materials/"):
                    materials.add(("mods/" + salt + "/" + pmat[10:]).lower())
                else:
                    materials.add(pmat.lower())
        elif path.startswith("environments/") and path.endswith(".decl"):
            need(path == f"environments/{key}.decl", f"Foreign environment {path}")
            data_by_path[path] = data
        elif path in (body,card,stem+".sbsp",f"sounds/{key}.bnk"):
            data_by_path[path] = data
    module = _tree(parse(data_by_path[body].decode()))["edit"]["module"]
    if f"environments/{key}.decl" in data_by_path:
        env_text = data_by_path[f"environments/{key}.decl"].decode("utf8")
        need(module.get("environment") == f"environments/{key}"
             and all(tok in env_text for tok in ("renderParms", "maxViewDistance", "fogColor", "fogScale")),
             f"Broken compiled module environment {key}")
    info = _tree(parse(data_by_path[card].decode()))["edit"]
    need(module["name"]==f"modules/mods/{salt}/{key}.map" and
         _items(info["floors"])[0]["floorModel"]==f"maps/modules/mods/{salt}/{key}/{key}_walls_floor.bmodel" and
         all(f"{stem}_wall_{i}.bmodel" in files for i in range(len(_items(info["walls"])))),
         "Wrong module stem")
    def box(record):
        return sum((_xyz(record["bounds"]["b"][f"b[{i}]"]) for i in range(2)),[])
    need(np.allclose(box(module),stats["bounds"]) and
         [box(p) for p in _items(module["portals"])]==stats["portals"], "Module geometry mismatch")
    witnesses = [stats["anchors"][0]["origin"]]
    kinds, names, expected = Counter(), set(), set()
    for row in _items(module["entities"]):
        name = row["name"]
        need(name not in names, f"Duplicate entity {name}")
        names.add(name)
        ent = _tree(parse(row["text"]))
        kind, edit = ent["inherit"],ent["edit"]
        kinds[kind] += 1
        if kind == "light/probe":
            expected.add(base+"lightprobes/"+name+"_compressed.bimage")
        elif kind=="speaker":
            sound = edit["soundShader"]
            if archive:
                need(sound.lower() in logical and any(b in refs for b in archive.banks.get(sound.lower(),())),
                     f"Unverified stock SFX event {sound}")
            else:
                need(sound+".decl" in files, f"Missing speaker {sound}")
                shaders.add(sound)
            if not archive:
                witnesses.append(_xyz(edit["spawnPosition"]))
        elif kind=="func/mover":
            need(f"meshes/{key}/{name}.bmodel" in files and base+name+".bcm" in files
                 and edit["clipModelInfo"]["clipModelName"]==f"maps/modules/mods/{salt}/{key}/{name}"
                 and edit["renderModelInfo"]["model"]==f"mods/{salt}/{key}/{name}.lwo", f"Broken mover {name}")
        elif kind=="snapmaps/func/snap_emitter":
            prt = edit["particleSystem"]
            if archive:
                need(prt.lower() in logical, f"Unresolved stock particle {prt}")
            else:
                need(prt+".decl" in files or _stock_particle_ok(prt), f"Missing emitter particle {prt}")
        elif "renderModelInfo" in edit and kind!="volume/flight":
            model = edit["renderModelInfo"]["model"]
            need(model.lower() in logical, f"Unresolved prop {model}")
    need(expected == probes and len(expected)==stats["probes"]>0, "Probe inventory mismatch")
    need(kinds["worldspawn"]==1 and kinds["speaker"]==stats["speakers"] and kinds["func/mover"]==stats["movers"]
         and kinds["snapmaps/func/snap_emitter"]==stats.get("emitters",0)
         and sum(v for k,v in kinds.items() if k.startswith("snapmaps/light/"))==stats["lights"], "Entity mismatch")
    report["sound"] = check_sound(data_by_path[stem+".sbsp"], stock=files[stem+".sbsp"]["mode"]=="stock",
                                  doors=stats["portals"], witnesses=witnesses)
    script = (root/f"scripts/{key}.lua").read_text(encoding="utf8")
    if not archive:
        for snd in set(re.findall(r'"(sounds/[a-z0-9_-]+)"', script)):
            need(snd + ".decl" in files, f"Missing script sound {snd}")
            shaders.add(snd)
    if shaders:
        report["samples"] = _bank(data_by_path[f"sounds/{key}.bnk"],shaders)
    available = {"mods/"+salt+"/"+p[10:-5] for p in files if p.startswith("materials/")}
    missing = materials-available-logical-{"_default"}
    need(not missing, f"Missing materials {sorted(missing)[:4]}")
    if available:
        need(available <= materials, "Unreachable materials")
        vt_rows = stats.get("vt", {}).get("rows", ())
        vt_mats = {r["material"] for r in vt_rows}
        if "vt" in stats:
            _vt(root,plan["family"],stats["vt"],files,key)
        for p in files:
            if p.startswith(f"materials/{key}/surface_") and p[10:-5] not in vt_mats:
                text = (root/p).read_text(encoding="utf8")
                fields = dict(line.split(None,1) for line in text.splitlines() if len(line.split(None,1)) == 2)
                trans = fields.get("transmap", "").strip('"')
                need(fields.get("stageprogram") in ("basicblend", "basicblendtwoside", "basicadd", "basicaddtwoside")
                     and trans.endswith(".tga") and trans[:-4]+".bimage" in files,
                     f"Wrong translucent stage material {p}")
            elif p.startswith(f"materials/{key}/fx_"):
                text = (root/p).read_text(encoding="utf8")
                fields = dict(line.split(None,1) for line in text.splitlines() if len(line.split(None,1)) == 2)
                trans = fields.get("transmap", "").strip('"')
                need((fields.get("type") == "particle" or bool(fields.get("stageprogram")))
                     and trans.endswith(".tga") and trans[:-4]+".bimage" in files,
                     f"Wrong FX particle material {p}")
    need(re.findall(r'(?m)^owns\("([^"]+)"\)',script)==["map-modules/"+key] and
         f'world.register_module("map-modules/{key}"' in script and 'require("world")' in script,
         "Incorrect entry ownership")
    report.update(ok=True,lights=stats["lights"],probes=len(probes),speakers=kinds["speaker"],
                  movers=kinds["func/mover"],materials=len(materials),pages=stats.get("vt",{}).get("pages",0))
    return report


def _inventory(root, plan, meta, *, resolved=()):
    rooms = plan["modules"]
    local = meta["module_sources"]["modules"]
    tiles = json.loads((root/"editor/toybox.json").read_text(encoding="utf8"))["modules"]
    strings = json.loads((root/"editor/strings.json").read_text(encoding="utf8"))
    need(set(tiles)=={"map-modules/"+k for k in rooms}, "Incorrect Toybox modules")
    owners, squares = {}, set()
    owned = {"mod.json","editor/toybox.json","editor/strings.json"}
    if (root / "gameplay/requirements.json").is_file():
        owned.add("gameplay/requirements.json")
    for key,room in rooms.items():
        need(re.fullmatch("[a-z][a-z0-9_]*",key) and strings["room_"+key]==room["recipe"]["title"],
             "Invalid key or missing localization")
        recipe = room["recipe"]
        tile = tiles["map-modules/"+key]
        need(tile == dict(title=recipe["title"],description=recipe["description"],tab=meta["name"],
                          order=list(rooms).index(key)), "Incorrect module card")
        if key in local:
            from mounts.sdk.emit.worlds import checked_recipe
            checked_recipe(key,room)
            source = f"map-modules/{key}.decl"
            if key not in resolved:
                need((root/source).read_bytes()==module_source(recipe,key), "Altered public stock source")
            owned.add(source)
            sidecar = f"map-modules/{key}.source.json"
            if (root / sidecar).is_file():
                owned.add(sidecar)
        vt = room["stats"].get("vt")
        if vt:
            need(vt["square"] not in squares, "Two units own one VT square")
            squares.add(vt["square"])
        for path,row in room["files"].items():
            need(re.fullmatch(r"[A-Za-z0-9._/-]+",path) and ".." not in path and not path.startswith("/")
                 and (root/path).resolve().is_relative_to(root), f"Unsafe asset {path}")
            request = row["request"].lower()
            need(request not in owners and (path not in owned or
                 key in local and path == f"map-modules/{key}.decl" and row["mode"]=="derived"),
                 f"Duplicate asset {path}")
            owners[request] = key
            if row["mode"]=="owned" or key in resolved:
                owned.add(path)
    actual = {p.relative_to(root).as_posix() for p in root.rglob("*")
              if p.relative_to(root).parts[0] != ".build" and p.is_file()}
    need(owned==actual, f"Missing or unowned payload {sorted(owned^actual)[:4]}")
    return local


def _slices(plan):
    """Compare each standalone closure with all possible selections in a small pack."""
    keys = list(plan["modules"])
    selections = range(1<<len(keys)) if len(keys)<=8 else [1<<i for i in range(len(keys))]
    checked = 0
    for mask in selections:
        active = [k for i,k in enumerate(keys) if (mask >> i)&1]
        resolved, installed = select(plan,active+active)
        expected, sources, pages = set(), set(), set()
        for key in active:
            unit = plan["modules"][key]
            expected.update(row["request"].lower() for row in unit["files"].values())
            sources.update(r["source"] for r in unit["resources"])
            if vt := unit["stats"].get("vt"):
                pages.add(f"virtual-textures/{plan['family']}_sq{vt['square']}.mega2")
        paths = {r[1] for r in resolved.values()}
        need(set(resolved)==expected and set(installed)==sources and
             {p for p in paths if p.endswith(".mega2")}==pages and
             {p for p in paths if p.endswith(".lua")}=={f"scripts/{k}.lua" for k in active},
             f"Leaked sibling payload for {active}")
        checked += 1
    return checked


def audit_world(root):
    root = Path(root).resolve()
    findings, results, slices = [], {}, 0
    try:
        meta = read_sources(root)
        plan = read_plan(root, meta)
        # An exported source folder must never carry stock payloads. Installed copies
        # have no sibling receipt and must match *all* recorded files byte for byte.
        resolved = set()
        if not root.with_name(root.name + ".emit.json").exists():
            resolved = {key for key, row in meta["module_sources"]["modules"].items()
                        if materialized(root, key, row)}
        local = _inventory(root, plan, meta, resolved=resolved)
        slices = _slices(plan)
        archive = sources.source("doom2016-stock").archive() if local else None
        for key,room in plan["modules"].items():
            try:
                if key in local and any(r["mode"]=="derived" and not derivative(r["sha256"]).is_file()
                                        for r in room["files"].values()):
                    from mounts.sdk.emit.worlds import restore_local
                    restore_local(meta,key)
                results[key] = _unit(root, plan, key, room, archive if key in local else None, resolved=key in resolved)
            except (OSError, ValueError, KeyError, IndexError, TypeError, struct.error, bimage.BimageError) as exc:
                findings.append(dict(kind="module",file=key,message=str(exc)))
    except (OSError, ValueError, KeyError, IndexError, TypeError) as exc:
        findings.append(dict(kind="world.pack",message=str(exc)))
    return dict(ok=not findings, modules=results, slices=slices, findings=findings)
