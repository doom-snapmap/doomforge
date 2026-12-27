"""Module-level helpers of the Eternal emit (split from the one-file emitter, DFA step 8, moved verbatim)."""

from __future__ import annotations

import dataclasses
import hashlib
import json
import os
import re
import shutil
import tempfile
import time
from pathlib import Path
from typing import Any, Iterable, Mapping

from mounts.sdk.doom2016.modfolder.modjson import BLOCK_KEY, folder_salt, new_salt, read_existing, render, store_salts
from mounts.sdk.doom2016.modfolder.names import NameMap, clean_image_name, cooked
from mounts.sdk.doom2016.modfolder.stock2016 import StockIndex
from mounts.sdk.core import paths as P

REPO = Path(__file__).resolve().parents[4]
RECIPE_SCHEMA = "doomforge.emit-recipe.v1"
REPORT_SCHEMA = "doomforge.emit-report.v1"

# Eternal material2 RenderLayers parms -> the slots a 2016 placeholder uses.
_IMAGE_SLOTS = {
    "albedo": "sparediffusemap",
    "normal": "sparebumpmap",
    "specular": "sparespecularmap",
    "smoothness": "sparepowermap",
    "bloommaskmap": None,      # emissive: an ordinary image (DF1), carried for the material lane
}

_MATERIAL_TAIL = (
    "lightprojatlasscalebias\t0.000000\n"
    "lightfalloffatlasscalebias\t0.000000\n"
    "decalsatlasalbedoscalebias\t0.000000\n"
    "decalsatlasspecularscalebias\t0.000000\n"
    "decalsatlasnormalscalebias\t0.000000\n"
    "virtualtexturefeedbackfloat\t{ 1.000000, 2048.000000, 245760.000000, 16.000000 }\n"
    "physicalfilterparms\tphysicalvmtrfilterparms\n"
    "minlodmap\t_black\n"
    "pagetablemap\t_vmtrpagetable\n"
    "physicalmappingsmap\t_physicalvmtrmappings\n"
    "physicalpagesmaparray0\t_physicalvmtrpages0\n"
    "physicalpagesmaparray1\t_physicalvmtrpages0\n"
    "physicalpagesmap4\t_black\n"
    "physicalpagesprtmap4\t_black\n"
    "}\n"
)

# Edit copies at game paths: the pristine text is read from the installed game.
CONDUCTOR = "generated/decls/entitydef/ai/conductor/coop/snapmap_default.decl"


class EmitError(RuntimeError):
    pass


@dataclasses.dataclass
class Carried:
    path: str              # below assets/
    body: bytes
    kind: str              # skeleton, mesh, anim, image, decl, edit, script, vt, bank
    origin: str            # converted, emitter, placeholder, contrib:<dir>
    source: str = ""       # the Eternal name or the contribution file
    slot: str = ""         # the lane that replaces a placeholder


def _sha(body: bytes) -> str:
    return hashlib.sha256(body).hexdigest()


class _MappedFile:
    """A carried body kept in its file and read through a mapping when written (a large virtual-texture board's
    member is gigabytes): the bytes-like interface the writer and the report use (len, the buffer protocol)."""

    def __init__(self, path: Path) -> None:
        self.path = Path(path)
        self._size = self.path.stat().st_size

    def __len__(self) -> int:
        return self._size

    def __buffer__(self, flags: int) -> memoryview:
        import mmap

        with open(self.path, "rb") as f:
            return memoryview(mmap.mmap(f.fileno(), 0, access=mmap.ACCESS_READ))

    def sha256(self) -> str:
        h = hashlib.sha256()
        with open(self.path, "rb") as f:
            for block in iter(lambda: f.read(1 << 24), b""):
                h.update(block)
        return h.hexdigest()


def _read_object(row: Mapping[str, Any]) -> bytes:
    body = P.object_file(row["object"]).read_bytes()
    if _sha(body) != row["sha256"]:
        raise EmitError(f"object store body differs from the inventory: {row['object']}")
    return body


def fallback_bimage(body: bytes, max_dim: int) -> bytes:
    """A cooked image cut down to its mips no larger than ``max_dim``: the
    ordinary images a virtual-texture material must name (product
    docs/vt-baker.md: the engine requires them; the family's pages carry the
    detail), kept small."""

    from mounts.sdk.doom2016.image import bimage as B

    image = B.parse(body)
    kept = [m for m in image.mips if max(m.width, m.height) <= max_dim and m.dest_z == 0]
    if not kept or len(kept) == len(image.mips):
        return body
    first = kept[0].level
    image.mips = [dataclasses.replace(m, level=m.level - first) for m in kept]
    image.width, image.height = kept[0].width, kept[0].height
    out = B.serialize(image)
    if B.serialize(B.parse(out)) != out:
        raise ValueError("fallback bimage round-trip differs")
    return out


def _layout_images(layout: Mapping[str, Any]) -> set[str]:
    """Every decoded image a board layout names (maps, emissive, masks, blood)."""

    out = set()
    for m in layout["materials"]:
        for k in ("albedo", "normal", "specular", "smoothness", "sss", "emissive_mask", "blood"):
            if m.get(k):
                out.add(m[k])
        for item in m.get("emissive") or []:
            out.add(item if isinstance(item, str) else item[0])
    return out


def load_recipe(owner: str, path: Path | None = None) -> dict[str, Any]:
    if path is None:
        from mounts.sdk.core import package
        for root in package.KIND_DIRS.values():
            candidate = root / owner / "emit.json"
            if candidate.is_file():
                path = candidate
                break
        if path is None:
            path = REPO / "doomforge" / "demons" / owner / "emit.json"
    recipe = json.loads(Path(path).read_text(encoding="utf-8"))
    recipe_owner = next(
        (v for v in (recipe.get("demon"), recipe.get("id"), recipe.get("weapon")) if isinstance(v, str) and v),
        None,
    )
    if recipe.get("schema") != RECIPE_SCHEMA or recipe_owner != owner:
        raise EmitError(f"{path} is not an emit recipe for {owner}")
    if "demon" not in recipe:
        recipe = dict(recipe, demon=owner)
    return recipe


def _doom_root() -> Path:
    from mounts.sdk.local_paths import resolve_local_path

    return Path(resolve_local_path("DOOM_INSTALL"))


# --------------------------------------------------------------- edits ----

def _append_list_item(text: str, block: str, item: str, label: str) -> str:
    """Append one ``item[N] = ...`` member to the named ``num``/``item`` list,
    in the list's own indentation, and raise its ``num``."""

    match = re.search(r"\b" + re.escape(block) + r"\s*=\s*\{", text)
    if not match:
        raise EmitError(f"{label}: no {block} block")
    depth, pos = 1, match.end()
    while depth and pos < len(text):
        if text[pos] == "{":
            depth += 1
        elif text[pos] == "}":
            depth -= 1
        pos += 1
    if depth:
        raise EmitError(f"{label}: {block} block is not closed")
    open_at, close_at = match.end(), pos - 1
    body = text[open_at:close_at]
    num = re.search(r"\bnum\s*=\s*(\d+)\s*;", body)
    if not num:
        raise EmitError(f"{label}: {block} has no num")
    count = int(num.group(1))
    indices = sorted({int(i) for i in re.findall(r"^[ \t]*item\[(\d+)\]", body, re.MULTILINE)})
    if indices != list(range(count)):
        raise EmitError(f"{label}: {block} num {count} does not match its items")
    indent_match = re.search(r"^([ \t]*)item\[0\]", body, re.MULTILINE)
    indent = indent_match.group(1) if indent_match else "\t\t\t"
    line_start = text.rfind("\n", open_at, close_at) + 1
    if line_start <= open_at:
        raise EmitError(f"{label}: {block} closing brace is not on its own line")
    new_text = text[:line_start] + indent + f"item[{count}] = {item}\n" + text[line_start:]
    return new_text[: open_at + num.start()] + f"num = {count + 1};" + new_text[open_at + num.end():]


# --------------------------------------------------------------- emitter ----


# Keys no stock in-mesh wound layer writes.  Stock demons draw the layer from a second mesh surface on a
# ``skinvmtrwounds`` material named ``<demon>_wounds`` (reference/snaphak_info/alldecls/material/models/monsters/
# hellknight_2/hellknight_wounds.decl is the model): diffusemap, specularmap, bumpmap, powermap, woundbloodblend,
# ambientprogram skinvmtrwounds, zprepassprogram prezdrawwound, the sss scalars, packedspec, usewoundclip 0 and
# the virtual mapping.  None of the ten ``*_wounds`` materials (nor the 32 wound materials the fidelity audit
# read) names a shadow program, ``sssmap``, ``bloommask``, ``bloomcolor`` or ``bloommaskscale``.  The program
# ``skinvmtrwounds`` ends its shading with ``output += bloomMaskScale * lightmap.x^2 * bloomcolor`` for every
# fragment the wound pre-pass lets through, at the renderparm decls' defaults (bloommaskscale 8, bloomcolor white)
# when the material names neither: so a wound layer whose pages carry an emissive mask keeps its bloom keys
# (strip_wound_layer_keys(keep_bloom=True)) and Eternal's woundglow is never baked as one (doomforge/eternal/rules/board/bake.py, G3);
# ``prezdrawwound`` is what hides the layer until a wound opens (gore clip spheres and the wound mask).
WOUND_LAYER_KEYS = ("sssmap", "bloommask", "bloomcolor", "bloommaskscale", "shadowprogram")


def is_wound_layer(material: str, kind: str | None) -> bool:
    """The in-mesh wound layer (``<demon>_wounds``), not a gore model's wound-kind material."""

    return kind == "wound" and material.lower().rsplit("/", 1)[-1].endswith("_wounds")


def strip_wound_layer_keys(text: str, keep_bloom: bool = False) -> str:
    """The material text without the keys stock wound layers never write (:data:`WOUND_LAYER_KEYS`); with
    ``keep_bloom`` the bloom keys the material form wrote stay (its own mask's colour and scale, or bloommaskscale 0
    when it has none): left out, the decl defaults (8, white) light whatever its pages hold."""

    drop = set(WOUND_LAYER_KEYS) - ({"bloommask", "bloomcolor", "bloommaskscale"} if keep_bloom else set())
    keep = [line for line in text.split("\n") if line.split("\t", 1)[0] not in drop]
    return "\n".join(keep)


def _lua_value(v: Any) -> str:
    if isinstance(v, bool):
        return "true" if v else "false"
    if isinstance(v, (int, float)):
        return repr(round(float(v), 6)) if isinstance(v, float) else str(v)
    if isinstance(v, str):
        return json.dumps(v)
    if isinstance(v, (list, tuple)):
        return "{ " + ", ".join(_lua_value(x) for x in v) + " }"
    if isinstance(v, Mapping):
        return "{ " + ", ".join("%s = %s" % (k, _lua_value(v[k])) for k in sorted(v)) + " }"
    raise EmitError(f"no Lua form for {type(v).__name__}")


def destructibles_lua(specs: Mapping[str, Mapping[str, Any]]) -> str:
    """The brain's ``<brain>_destructibles`` module: breakable entityDef (relative to the mod) -> the spec the
    product's destructible(def, spec) takes (doomforge.eternal.rules.gore.destructibles.destructible_spec)."""
    lines = ["-- Generated by doomforge.eternal.emit from the Eternal destructible decls (doomforge.eternal.rules.gore.destructibles). Do not edit.",
             "-- breakable entityDef -> how DOOM Eternal activates its pieces: the preset at a speed in [min, max] (units/s;",
             "-- the same pair as rad/s for the spin), the force (dir in the owner's axes, speed units/s, spin rad/s), the",
             "-- hit kept away when ignore_external (DESTRUCT_FLAG_IGNORE_EXTERNAL_FORCE), Eternal's caps.",
             "return {"]
    for name in sorted(specs):
        s = specs[name]
        lines.append('  ["%s"] = { ignore_external = %s, max_speed = %s, max_spin = %s, pieces = {'
                     % (name, _lua_value(bool(s.get("ignore_external"))), _lua_value(float(s["max_speed"])),
                        _lua_value(float(s["max_spin"]))))
        for p in s["pieces"]:
            lines.append("    %s," % _lua_value(p))
        lines.append("  } },")
    lines.append("}")
    return "\n".join(lines) + "\n"


