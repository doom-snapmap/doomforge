"""Resolve per-recipe references once the pack has its final author paths and model set."""

from pathlib import Path

from mounts.sdk.core.decl import decltext
from mounts.sdk.doom2016.anim import decltree
from mounts.sdk.doom2016.checks.openings import gore_pairs
from mounts.doom_eternal.eternal.emit.base import _read_object
from mounts.doom_eternal.eternal.rules.animation.md6def import _scale_props


def _wound_variants(folder: Path, spec: dict) -> None:
    """A wound can name alternative kits for several bodies. Keep all variants the port carries."""
    models = folder / "meshes" / spec["models"]
    available = {key for path in models.rglob("*.md6.decl")
                 for key in gore_pairs(path.read_text(encoding="utf-8"))}
    suffixes = tuple(spec["optional_suffixes"])
    if not available:
        raise ValueError(f"No Gore kits for {models}")
    for path in (folder / "decls/gorewounds" / spec["folder"]).glob("*.decl"):
        root = decltext.parse(path.read_text(encoding="utf-8"))
        kits = root.find("edit", "visuals", "meshKits")
        if kits is None:
            continue
        items = [row for row in kits.children if row.key.startswith("item[")]
        keep = []
        for row in items:
            key = decltext.unquote(row.value)
            if key in available or not key.endswith(suffixes):
                keep.append(row)
        if len(keep) == len(items):
            continue
        if not any(decltext.unquote(row.value) in available for row in keep):
            raise ValueError(f"No carried alternative for {path}")
        kits.children = [row for row in kits.children if not row.key.startswith("item[")]
        kits.set("num", str(len(keep)))
        for index, row in enumerate(keep):
            row.key = f"item[{index}]"
            kits.children.append(row)
        path.write_text(decltext.write(root), encoding="utf-8", newline="\n")


def _inherited_tags(folder: Path, source: str, names: list[str], assets: dict) -> None:
    """Carry selected tags from a derived source model onto the exact parent it extends."""
    asset = assets[f"generated/decls/md6def/md6def/{source}.decl"]
    child = decltree.parse_text(_read_object(asset["body"]).decode("utf-8"))
    parent = decltree.unq(child.find("init").value("inherit"))
    model = folder / "meshes" / (parent.removeprefix("md6def/") + ".decl")
    root = decltree.parse_text(model.read_text(encoding="utf-8"))
    target = root.find("props").find("prop", "_info")
    props = child.find("props")
    _scale_props(props)
    info = props.find("prop", "_info")
    for name in names:
        tag = info.find("tag", name)
        if tag is None:
            raise ValueError(f"No tag {name} in {source}")
        if target.find("tag", name) is None:
            target.children.append(tag)
    model.write_text(decltree.write(root), encoding="utf-8", newline="\n")


def emit_author_references(folder: Path, refs: dict, assets: dict) -> None:
    # Only explicitly scripted attacks qualify. An unreachable inventory projectile
    # must still fail the independent weapon contract.
    for name in refs.get("non_inventory_damage", ()):
        path = folder / "decls/damage" / (name + ".decl")
        root = decltext.parse(path.read_text(encoding="utf-8"))
        root.ensure("edit").ensure("damageParms").set("nonInventoryDamage", "true")
        path.write_text(decltext.write(root), encoding="utf-8", newline="\n")
    if spec := refs.get("wound_kits"):
        _wound_variants(folder, spec)
    for source, names in refs.get("inherited_fx_tags", {}).items():
        _inherited_tags(folder, source, names, assets)
