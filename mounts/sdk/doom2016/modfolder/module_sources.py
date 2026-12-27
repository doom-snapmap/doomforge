"""Read stock reconstruction recipes in source folders and format-2 releases."""

from hashlib import sha256
import json
from pathlib import Path
import re

from mounts.sdk.core import paths
from . import modjson


def has_sources(folder: Path) -> bool:
    return ("module_sources" in (modjson.read_existing(folder) or {}) or
            any((folder / "map-modules").glob("*.source.json")))


def read_sources(folder: Path) -> dict:
    """Even a world pack made entirely of local assets has a (possibly empty) inventory."""
    meta = modjson.read_sources(Path(folder))
    meta.setdefault("module_sources", {"format": 1, "modules": {}})
    return meta


def _modules(manifest):
    if (not isinstance(manifest, dict) or type(manifest.get("format")) is not int or manifest["format"] != 1 or
            not isinstance(manifest.get("modules"), dict)):
        raise ValueError("Use format 1 and a modules object in mod.json module_sources")
    return manifest["modules"]


def _validate(directory, key, row):
    label = f"map-modules/{key}.source.json"
    if not re.fullmatch("[a-z0-9_-]+", key) or Path(key + ".decl").is_reserved():
        raise ValueError(f"Invalid module recipe path {label}")
    decl = directory / f"{key}.decl"
    if not decl.is_file() or decl.is_symlink():
        raise ValueError(f"Add map-modules/{key}.decl beside {label}")
    if (not isinstance(row, dict) or not isinstance(row.get("source"), str) or not row["source"] or
            not isinstance(row.get("recipe"), dict) or not row["recipe"] or
            not isinstance(row.get("resources"), list) or
            not isinstance(row.get("files"), dict) or not row["files"]):
        raise ValueError(f"Give {label} a source name, recipe object, resources list and files with their digests")


def write_modules(folder: Path, manifest: dict) -> None:
    directory = folder / "map-modules"
    for key, row in _modules(manifest).items():
        _validate(directory, key, row)
        path = directory / f"{key}.source.json"
        path.write_text(json.dumps(row, indent=2, allow_nan=False) + "\n", encoding="utf-8", newline="\n")


def add_modules(folder: Path, meta: dict) -> None:
    directory = folder / "map-modules"
    if directory.is_symlink() or directory.is_junction():
        raise ValueError("Use a regular map-modules folder")
    files = sorted(directory.glob("*.source.json"))
    if not files and "module_sources" not in meta:
        return
    manifest = meta.setdefault("module_sources", {"format": 1, "modules": {}})
    rows = _modules(manifest)
    seen = {key.lower() for key in rows}
    for path in files:
        key = path.name[:-len(".source.json")]
        label = f"map-modules/{path.name}"
        if path.is_symlink() or not path.is_file():
            raise ValueError(f"Invalid module recipe path {label}")
        if key in seen:
            raise ValueError(f"Keep the recipe for {key} in either mod.json module_sources or {label}, since both define it")
        row = json.loads(path.read_text(encoding="utf-8-sig"))
        _validate(directory, key, row)
        rows[key] = row
        seen.add(key)


def materialized(folder: Path, key: str, record: dict) -> bool:
    """A local install contains the exact compiled body instead of the public source stub."""
    from mounts.sdk.doom2016.world.pack import module_source

    if not re.fullmatch("[a-z][a-z0-9_]*", key):
        raise ValueError("Invalid stock module name")
    path = f"map-modules/{key}.decl"
    row = record["files"][path]
    body = (folder / path).read_bytes()
    if row["mode"] == "derived" and len(body) == row["size"] and sha256(body).hexdigest() == row["sha256"]:
        return True
    if body != module_source(record["recipe"], key):
        raise ValueError(f"Wrong stock module source for {key}")
    return False


def read_plan(folder: Path, meta: dict) -> dict:
    """Installed copies leave the build report beside the original Doomforge output."""
    report = folder.with_name(folder.name + ".emit.json")
    if not report.exists():
        report = paths.mods(folder.name).with_name(report.name)
    plan = json.loads(report.read_text(encoding="utf8"))
    if (plan["format"] != 1 or plan["salt"] != meta["snapmap-plus"]["salt"] or not plan["modules"]):
        raise ValueError(f"Missing modules or wrong identity in {report.name}")
    local = {key: {k: v for k, v in row.items() if k != "stats"} for key, row in plan["modules"].items()
             if row["source"] == "doom2016-stock"}
    if meta["module_sources"] != {"format": 1, "modules": local}:
        raise ValueError("Incorrect stock recipe or provider inventory")
    return plan
