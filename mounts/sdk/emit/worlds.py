"""World pack dispatch. The registry owns source selection, never the 2016 writer."""
from dataclasses import asdict
from hashlib import sha256
import json
from pathlib import Path
import re

from mounts.sdk.core import cachefs, paths, sources
from mounts.sdk.doom2016.modfolder import modjson
from mounts.sdk.doom2016.modfolder.module_sources import materialized, read_sources
from mounts.sdk.doom2016.world import pack, scripts
from . import room

ROOT = Path(__file__).resolve().parents[2]/"doom2016"/"packages"/"worlds"


def _json(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value,indent=2,allow_nan=False)+"\n",encoding="utf8")


def checked_recipe(key, record):
    """Only reviewed, bundled stock recipes can initiate a local conversion."""
    if not re.fullmatch("[a-z][a-z0-9_]*",key) or record["source"] != "doom2016-stock":
        raise ValueError("Invalid stock module recipe")
    package = json.loads((ROOT/key/"package.json").read_text(encoding="utf8"))
    if package != record["recipe"] or not package.get("map","").startswith("maps/game/"):
        raise ValueError(f"Unrecognized local recipe for {key}")
    return package


def restore_local(meta, key):
    """Rebuild from a source folder or a published descriptor and this machine's install.

    No compiled entity list, author folder, cached geometry or report is an
    input. Return the request table only after checking all output digests.
    """
    if isinstance(meta, (str, Path)):
        meta = read_sources(Path(meta))
    manifest = meta["module_sources"]
    salt = modjson.folder_salt(meta)
    if not salt or manifest["format"] != 1:
        raise ValueError("Unsupported module manifest")
    record = manifest["modules"][key]
    recipe = checked_recipe(key,record)
    with paths.work_directory() as tmp:
        unit = pack.Unit(tmp,key,salt,"",True)
        scene = sources.source(record["source"]).read_world(recipe,unit)
        if [asdict(ref) for ref in scene.resources] != record["resources"]:
            raise ValueError(f"Installed source mismatch for {key}")
        unit.compile(scene,1)
        outputs = {p:r for p,r in record["files"].items() if p != f"scripts/{key}.lua"}
        if outputs != unit.files:
            raise ValueError(f"Derivative mismatch for {key}")
    return unit.files


def resolve_local_copy(folder):
    """Resolve a private, disposable copy for local offline compilation only.

    Keep the source folder untouched. A product compiler consumes raw declarations
    and looks up its own stock pointers. Never put loose land pages in the copy.
    """
    folder = folder.resolve()
    if not folder.is_relative_to(paths.scratch().resolve()):
        raise ValueError("World preview needs a disposable Doomforge work directory")
    meta = read_sources(folder)
    manifest = meta["module_sources"]
    salt = modjson.folder_salt(meta)
    if not salt or manifest["format"] != 1:
        raise ValueError("Unsupported module manifest")
    archive = sources.source("doom2016-stock").archive()
    for key,record in manifest["modules"].items():
        checked_recipe(key,record)
        resolved = materialized(folder, key, record)
        refs = {}
        for ref in record["resources"]:
            source = archive.reference(ref["source"],ref["role"])
            if asdict(source)!=ref:
                raise ValueError(f"Installed backing differs for {source.source}")
            refs[source.source] = source
        for path,row in record["files"].items():
            target = (folder/path).resolve()
            if (not target.is_relative_to(folder) or ".." in path or "\\" in path or
                    not re.fullmatch(r"[\w./-]+",path) or not path.startswith((
                        "map-modules/"+key+"/",f"map-modules/palettes/mega_blessed/{key}.bmodel"))
                    and path not in (f"map-modules/{key}.decl",f"decls/snapmoduleinfo/{key}.decl",f"scripts/{key}.lua")):
                raise ValueError(f"Unsafe module output {path}")
            if row["mode"]=="owned":
                continue
            if row["mode"]=="stock":
                data = archive.data(refs[row["source"]].source)
            elif row["mode"]=="derived":
                file = pack.derivative(row["sha256"])
                if not file.is_file():
                    restore_local(meta,key)
                data = file.read_bytes()
            else:
                raise ValueError(f"Unknown source for {path}")
            if sha256(data).hexdigest()!=row["sha256"] or len(data)!=row["size"]:
                raise ValueError(f"Drift in local module asset {path}")
            if resolved:
                if target.read_bytes() != data:
                    raise ValueError(f"Installed module differs at {path}")
            else:
                target.parent.mkdir(parents=True,exist_ok=True)
                target.write_bytes(data)


def emit(path, destination):
    spec = json.loads(path.read_text(encoding="utf8"))
    if spec["format"] != 1 or spec["family"] != "worlds" or not re.fullmatch("[a-z0-9_-]+",spec["id"]):
        raise ValueError("Invalid world pack header")
    with cachefs.build_directory(destination,"mod.json",sidecars=(".emit.json",)) as folder:
        old = modjson.read_existing(destination)
        salt = modjson.folder_salt(old) or modjson.new_salt(modjson.store_salts())
        records, units, tiles, strings, links = {}, {}, {}, {}, {}
        square = 1
        for member in spec["modules"]:
            key, game = member["id"], member["source"]
            if not re.fullmatch("[a-z][a-z0-9_]*",key) or key in records:
                raise ValueError(f"Invalid or duplicate room ID {key}")
            package = json.loads((path.parent/key/"package.json").read_text(encoding="utf8"))
            unit = pack.Unit(folder,key,salt,spec["id"],game=="doom2016-stock")
            print(f"Reading {key} ({game})",flush=True)
            reader = room.build if game=="room" else sources.source(game).read_world
            if reader is None:
                raise ValueError(f"{game} has no scene reader")
            scene = reader(package) if game=="room" else reader(package,unit)
            print(f"Compiling {key} ({len(scene.collision.floors)} upward supports)",flush=True)
            unit.compile(scene,square)
            square += bool(scene.looks)
            records[key] = dict(source=game,recipe=package,resources=[asdict(r) for r in scene.resources],
                                files=unit.files,stats=unit.stats)
            units[key] = unit
            links[key] = (scene.behaviors,scene.anchors[0],package["destination"])
            if unit.local:
                target = folder / "map-modules" / (key+".decl")
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_bytes(pack.module_source(package,key))
            tiles["map-modules/"+key] = dict(title=package["title"],description=package["description"],
                                              tab=spec["title"],order=len(tiles))
            strings["room_"+key] = package["title"]
            strings["about_"+key] = package["description"]
            del scene
        for key,(features,entry,dest) in links.items():
            units[key].write(f"scripts/{key}.lua",scripts.entry(key,features,entry.origin,dest,links[dest][1]))
        _json(folder/"editor/toybox.json",dict(modules=tiles))
        _json(folder/"editor/strings.json",strings)
        plan = dict(format=1,family=spec["id"],modules=records,salt=salt)
        # Only identities, typed requests, parameters and digests cross the stock boundary.
        local = {key:{k:v for k,v in rec.items() if k != "stats"} for key,rec in records.items()
                 if units[key].local}
        meta = dict(name=spec["title"], description="Connected rooms and standalone worlds for SnapMap.",
                    module_sources=dict(format=1, modules=local))
        modjson.write_sources(folder, meta, salt)
        _json(folder.with_name(folder.name+".emit.json"),plan)
    return salt
