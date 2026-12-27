"""The render program of every demon material, against what stock demons use (decision 28).

Owner rule (DECISIONS 28): every lit demon surface draws with the programs the game's own demons
use, as shipped -- ``skinvmtr`` (with ``shadowvmtrclipspheres``) for the body, ``skinvmtrwounds``
for wounds; gib pieces as the stock gibs; no environment, landscape or skybox program.

Kinds and the stock evidence each is checked against (measured on the installed build 13954591):

* body: every stock demon body material (``models/monsters/<demon>/<part>``) names ``skinvmtr`` +
  ``shadowvmtrclipspheres`` (bruiser, mancubus_body, cyberdemon_torso, hellknight_body, rev_body ...);
* wound: stock wound materials name ``skinvmtrwounds`` (hellknight_wounds, cyberdemon chest_wound,
  brains, mancubus_body_gibs ...), with or without ``shadowvmtrclipspheres``;
* gib piece: the 111 stock gib ``.dmodel`` surfaces name ``*_fbg`` / ``generic_gibs`` materials, all
  ``skinvmtrwounds`` with no shadow program;
* projectile model: a virtual-texture material on a demon program (the Mancubus gland projectile
  ``gland.md6``: ``skinvmtr`` + ``shadowvmtrclipspheres``);
* decal: stock decal materials name no program (the engine's decal pass);
* effect: particle / ribbon cards (``stageprogram``), not lit surfaces; checked against the
  programs stock effect materials name.

Every lit material is on the mod's own virtual-texture board (doomforge/demons/<demon>/board.json, the kind
of each entry picks its program; the emitter writes them), so nothing is open.
"""

from __future__ import annotations

import json
import re
from pathlib import Path

from mounts.sdk.doom2016.effects.materials import PARTICLE_LOOK

REPO = Path(__file__).resolve().parents[4]
VT_DEFAULT = "(virtual-texture default)"
EFFECT_LOOKS = {PARTICLE_LOOK, "look:ribbon"}
ALLOWED = {
    "body": {("skinvmtr", "shadowvmtrclipspheres")},
    "wound": {("skinvmtrwounds", "-"), ("skinvmtrwounds", "shadowvmtrclipspheres")},
    "gib piece": {("skinvmtrwounds", "-")},
    "projectile model": {("skinvmtr", "shadowvmtrclipspheres")},
    "decal": {("(none)", "-")},
}
LAYOUT_KIND = {"body": "body", "wound": "wound", "gib": "gib piece", "projectile": "projectile model"}
# known open rows: (material, reason); none -- every lit surface is on the board
KNOWN_OPEN: dict[str, str] = {}


def programs(text: str) -> tuple[str, str]:
    g = lambda k: (re.search(r"^\s*" + k + r"\s+\"?([^\s\"]+)", text, re.M) or [None, None])[1]
    amb, stage, shadow = g("ambientprogram"), g("stageprogram"), g("shadowprogram")
    look = g("type")
    if look:       # a Graphics SDK material type names no program: the product picks one
        return "look:" + look, shadow or "-"
    if amb:
        return amb, shadow or "-"
    if stage:
        return "stage:" + stage, shadow or "-"
    if re.search(r"^\s*usevirtualmapping\s+1", text, re.M):
        return VT_DEFAULT, shadow or "-"
    return "(none)", shadow or "-"


def vt_rows(recipe: dict) -> list[dict]:
    """The lit materials the emitter writes on the demon's board (doomforge/doom2016/vt/material.py form), by the
    layout's kind."""
    from mounts.sdk.doom2016.vt import material as VM

    layout = json.loads((REPO / recipe["vt"]["layout"]).read_text(encoding="utf-8"))
    wounds = set(recipe["vt"].get("wounds", ["wounds"]))
    rows = []
    for m in layout["materials"]:
        kind = m.get("kind") or ("wound" if m["name"] in wounds else "body")
        text = VM.decl_text(m["name"], (0, 0, 0, 0), "family", "images", "p", kind=kind)
        rows.append({"material": m["material"], "kind": LAYOUT_KIND[kind], "programs": programs(text),
                     "writer": "emitter (doomforge/doom2016/vt/material.py)"})
    return rows


def table(contrib: Path, recipe: dict) -> list[dict]:
    """Every demon material with its kind and programs: the board materials, the gib pieces'
    surface materials (resolved to the board material they name) and the contribution's own."""
    from mounts.sdk.doom2016.model import dmodel as D

    rows = vt_rows(recipe)
    by_name = {r["material"].lower(): r for r in rows}
    for path in sorted((contrib / "binaries").rglob("*.dmodel")):
        m = D.parse(path.read_bytes())
        for s in m.surfaces:
            base = s.material.split("/", 2)[2]           # mods/<salt>/<name>
            page = by_name.get(base.lower())
            rows.append({"material": f"{path.stem} -> {base}", "kind": "gib piece",
                         "programs": page["programs"] if page else ("(not on the board)", "-"),
                         "writer": "mounts.doom_eternal.eternal.rules.gore.breakables (draws the board material)"})
    for path in sorted((contrib / "decls" / "material").rglob("*.decl")):
        name = path.relative_to(contrib / "decls" / "material").as_posix()[:-5]
        text = path.read_text(encoding="utf-8")
        pr = programs(text)
        if pr[0].startswith("stage:") or pr[0] in EFFECT_LOOKS:
            kind = "effect"
        elif re.search(r"^\s*decal(diffuse|bump|specular)map\s", text, re.M):
            kind = "decal"
        else:
            kind = "projectile model"
        rows.append({"material": name, "kind": kind, "programs": pr, "writer": "mounts.doom_eternal.eternal.rules.effects.effects"})
    return rows


def stock_effect_programs(stock) -> set[str]:
    import zlib

    out = set()
    for r in stock.rows:
        if r.type != "material":
            continue
        f = stock.base / f"{r.container}.{'patch' if r.selector else 'resources'}"
        with open(f, "rb") as h:
            h.seek(r.offset)
            raw = h.read(r.zsize)
        text = (raw if r.zsize == r.size else zlib.decompressobj(-15).decompress(raw, r.size)).decode("latin-1")
        m = re.search(r"^\s*stageprogram\s+\"?([^\s\"]+)", text, re.M)
        if m:
            out.add("stage:" + m.group(1))
    return out


def known_open(row: dict) -> str | None:
    return KNOWN_OPEN.get(row["material"])


def violations(rows: list[dict], effect_programs: set[str]) -> list[dict]:
    effect_programs = set(effect_programs) | EFFECT_LOOKS
    bad = []
    for r in rows:
        ok = (r["programs"][0] in effect_programs) if r["kind"] == "effect" else r["programs"] in ALLOWED[r["kind"]]
        if not ok:
            bad.append(r)
    return bad


__all__ = ["table", "violations", "stock_effect_programs", "programs", "ALLOWED", "KNOWN_OPEN", "VT_DEFAULT",
           "known_open"]
