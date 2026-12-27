"""The length scale measured on data both games ship: DOOM 2016 units per DOOM Eternal metre (M17).

Read only.  ``rig_ratios`` compares the model-space height of joints the two games' skeletons share by name
(marine, imp, hellknight, revenant: hips, neck, head), 2016 units against Eternal metres.  ``clip_ratios`` compares
the origin joint's travel over clips both games ship under one name (the hellknight's walk cycle and two of its
transitions), each decoded at scale 1.  ``port_ratio`` reads a converted skeleton (the emitted mod's) against
Eternal's.  Every ratio is what :data:`doomforge.doom2016.units.UNITS_PER_METRE` must equal; the test
``tests/test_doomforge_units.py`` pins it when both installs are present.

    python -m doomforge.eternal.audit.scale [--mod <emitted mod folder>]
"""

from __future__ import annotations

import argparse
import json
import struct
from pathlib import Path

from mounts.sdk.doom2016.units import UNITS_PER_METRE

RIGS = (
    ("marine", "generated/skeleton/md6/player/human/base/assets/mesh/marine.bmd6skl",
     "md6/player/human/base/assets/mesh/marine.md6skl"),
    ("imp", "generated/skeleton/md6/characters/monsters/imp/base/assets/mesh/imp.bmd6skl",
     "md6/characters/monsters/imp/base/assets/mesh/imp.md6skl"),
    ("hellknight", "generated/skeleton/md6/characters/monsters/hellknight/base/assets/mesh/hellknight.bmd6skl",
     "md6/characters/monsters/hellknight/base/assets/mesh/hellknight.md6skl"),
    ("revenant", "generated/skeleton/md6/characters/monsters/revenant/base/assets/mesh/revenant.bmd6skl",
     "md6/characters/monsters/revenant/base/assets/mesh/revenant.md6skl"),
)
JOINTS = ("hips", "neck", "head")
_HK = "md6/characters/monsters/hellknight/base/motion/combat/"
CLIPS = tuple(("cooked/anim/" + _HK + c + ".bmd6anim", _HK + c + ".md6anim")
              for c in ("walkforward", "transitions/idle_to_walkforward",
                        "transitions/walkforward_to_turn90left_to_walkforward"))


def _world(cooked: bytes) -> dict:
    """Model-space position of every joint of a cooked 2016-format skeleton (from its inverse base pose)."""
    from mounts.sdk.doom2016.model import skeleton_edit as SE
    from mounts.sdk.doom2016.model import md6_codec as M
    s = SE._parse(cooked[cooked.find(M.MD6SKL_MAGIC):])
    out = {}
    for i in range(s["nj"]):
        m = struct.unpack(">12f", s["inverse"][i])
        r, t = (m[0:3], m[4:7], m[8:11]), (m[3], m[7], m[11])
        out[s["names"][i].decode().lower()] = tuple(-(r[0][k] * t[0] + r[1][k] * t[1] + r[2][k] * t[2])
                                                    for k in range(3))
    return out


class Installs:
    """Both games' installs, from ``.re-discipline/local-paths.md``."""

    def __init__(self):
        from mounts.sdk.doom2016.modfolder.stock2016 import StockIndex
        from mounts.doom_eternal.eternal.read.archives import EternalInstall
        from mounts.sdk.local_paths import resolve_local_path
        self.index = StockIndex(Path(resolve_local_path("DOOM_INSTALL")))
        self.rows = {r.path.lower(): r for r in self.index.rows}
        self.eternal = EternalInstall(resolve_local_path("ETERNAL_INSTALL"))

    def read16(self, path: str) -> bytes:
        from mounts.sdk.doom2016.decls.keys2016 import _read
        return _read(self.index, self.rows[path])

    def read_eternal(self, name: str) -> bytes:
        v = self.eternal.by_name[name]
        copy = v[0] if isinstance(v, (list, tuple)) else v
        if not hasattr(copy, "archive"):
            copy = self.eternal.best(copy)
        return self.eternal.read(copy)

    def eternal_metres(self, name: str) -> dict:
        """Joint positions of an Eternal skeleton in metres (byte-swapped by the codec, then divided back)."""
        from mounts.doom_eternal.eternal.rules.model import skeleton as SK
        out = SK.convert(self.read_eternal(name))
        cooked = bytes(out[0] if isinstance(out, (tuple, list)) else out)
        return {k: tuple(c / UNITS_PER_METRE for c in v) for k, v in _world(cooked).items()}


def rig_ratios(inst: Installs) -> list[tuple[str, str, float, float]]:
    """(rig, joint, 2016 units, Eternal metres) for every shared joint above 0.1 m."""
    rows = []
    for tag, p16, pet in RIGS:
        w16, wet = _world(inst.read16(p16)), inst.eternal_metres(pet)
        for j in JOINTS:
            if j in w16 and j in wet and wet[j][2] > 0.1:
                rows.append((tag, j, w16[j][2], wet[j][2]))
    return rows


def clip_ratios(inst: Installs) -> list[tuple[str, float, float]]:
    """(clip, 2016 planar travel in units, Eternal planar travel in metres) of the origin joint, start to end."""
    from mounts.doom_eternal.eternal.rules.animation.rootmotion import _measure, _origin_track
    from mounts.sdk.doom2016.anim.anim_frames import AnimBlob
    from mounts.sdk.doom2016.anim.anim_r1 import parse_container
    from mounts.doom_eternal.eternal.rules.model.animation import _parse_eternal_normalized_bytes
    rows = []
    for p16, pet in CLIPS:
        a16 = AnimBlob(parse_container(inst.read16(p16))["blob"], ">")
        aet = AnimBlob(_parse_eternal_normalized_bytes(inst.read_eternal(pet))["blob"], "<")
        m16 = _measure(*_origin_track(a16, 1.0), a16.h["frameRate"])
        met = _measure(*_origin_track(aet, 1.0), aet.h["frameRate"])
        rows.append((pet.rsplit("/", 1)[1], m16["planar"], met["planar"]))
    return rows


def port_ratio(inst: Installs, mod: Path, skeleton: str, eternal: str):
    """(joint, port units, Eternal metres) of the emitted skeleton's highest joint."""
    found = list(Path(mod).rglob(skeleton))
    if not found:
        return None
    wp = _world(found[0].read_bytes())
    wet = inst.eternal_metres(eternal)
    joint, pos = max(wp.items(), key=lambda kv: kv[1][2])
    return joint, pos[2], wet[joint][2]


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="python -m doomforge.eternal.audit.scale", description=__doc__.split("\n")[0])
    ap.add_argument("--demon", help="the demon whose emitted skeleton to measure (doomforge/demons/<demon>)")
    ap.add_argument("--mod", default=None, help="emitted mod folder to read the port from (default .local/doomforge/mods/<demon>)")
    a = ap.parse_args(argv)
    inst = Installs()
    print("%-11s %-8s %10s %10s %8s" % ("rig", "joint", "2016 units", "Eternal m", "units/m"))
    for tag, j, u, m in rig_ratios(inst):
        print("%-11s %-8s %10.1f %10.3f %8.2f" % (tag, j, u, m, u / m))
    print("\n%-52s %10s %10s %8s" % ("clip (hellknight, origin travel)", "2016 units", "Eternal m", "units/m"))
    for name, u, m in clip_ratios(inst):
        print("%-52s %10.2f %10.4f %8.2f" % (name, u, m, u / m))
    print("\ndoomforge.units.UNITS_PER_METRE = %.4f" % UNITS_PER_METRE)
    if not a.demon:
        return 0
    from mounts.sdk.core import paths as P

    if a.mod is None:
        a.mod = str(P.mods(a.demon))
    recipe = json.loads((P.REPO / "doomforge" / "demons" / a.demon / "emit.json").read_text(encoding="utf-8"))
    from mounts.doom_eternal.eternal.rules.model.inputs import model_inputs

    recipe = model_inputs(recipe, P.resolve(recipe["inventory"], a.demon))
    eternal = recipe["skeletons"][0]              # the recipe's first skeleton is the demon's own
    p = port_ratio(inst, Path(a.mod), eternal.rsplit("/", 1)[-1].replace(".md6skl", ".bmd6skl"), eternal)
    if p:
        print("port %s: highest joint %s at %.1f units, Eternal %.3f m: %.2f units per metre"
              % (a.mod, p[0], p[1], p[2], p[1] / p[2]))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
