"""Read the T4 PC FxImpactTable and resolve its cross-zone FX slots."""

import functools
import re
import struct
from pathlib import Path

from mounts.cod_waw.codwaw.read.fastfile import read_fastfile, unlinker
from mounts.cod_waw.codwaw.read.fx import _link, _name, _slots
from mounts.sdk.core import paths


# FxImpactEntry::nonflesh[SURF_TYPE_NUM] followed by flesh[FX_FLESHTYPE_COUNT].
SURFACES = tuple(("default bark brick carpet cloth concrete dirt flesh foliage glass grass gravel ice metal mud "
                  "paper plaster rock sand snow water wood asphalt ceramic plastic rubber cushion fruit paintedmetal "
                  "player tallgrass flesh_body_nonfatal flesh_body_fatal flesh_head_nonfatal flesh_head_fatal").split())


def compact_impact_table(zone, names):
    pos, refs, _ = _slots(zone, "impactfx", [("fx", n) for n in names], 27)
    body = zone.payload
    row = struct.Struct(f"<{len(SURFACES)}I")
    if body[pos:pos + 9] != b"\xff" * 8 + b"\x00" or len(body) != pos + 9 + 16 * row.size:
        raise ValueError("Expected the unnamed T4 FxImpactTable with 16 impact rows")
    rows = []
    for pointers in row.iter_unpack(memoryview(body)[pos + 9:]):
        if any(p and p not in refs for p in pointers):
            raise ValueError("Unknown T4 impact FX reference")
        rows.append({k: refs[p][1] if p else None for k, p in zip(SURFACES, pointers)})
    return rows


@functools.lru_cache(maxsize=4)
def _rows(zones, stamps):
    tool = unlinker()
    linker = tool.with_name("Linker" + tool.suffix)
    with paths.work_directory() as root:
        log = _link(linker, zones, root, "impacts", ['impactfx,""'])
        names = list(dict.fromkeys(_name(n) for n in re.findall(r'^Loaded fx "([^"]+)" \(src:', log, re.M)))
        _link(linker, zones, root, "impacttable", [*("fx,," + n for n in names), 'impactfx,""'])
        return compact_impact_table(read_fastfile(root / "zone_out/impacttable/impacttable.ff"), names)


# Row indices in T4's 16-row FxImpactTable (verified against retail nazi_zombie_factory):
#   0/1: bullet_small (normal/exit), 3/4: bullet_large, 5/6: bullet_ap, 7/8: bullet_xtreme,
#   10: rifle_grenade/grenade_explode, 11: rocket_explode, 12: shotgun, 14: tank_shell (tesla).
_IMPACT_ROWS = {
    "bullet_small": (0, 1),
    "bullet_large": (3, 4),
    "bullet_ap": (5, 6),
    "bullet_xtreme": (7, 8),
    "grenade_bounce": (9, None),
    "grenade_explode": (10, None),
    "rifle_grenade": (10, None),
    "rocket_explode": (11, None),
    "shotgun": (12, None),
    "projectile_dud": (13, None),
    "tank_shell": (14, None),
    "mortar_shell": (15, None),
}


def bullet_impacts(zones, impact_type):
    if impact_type == "none" or not impact_type:
        empty = {s: None for s in SURFACES}
        return {"normal": empty, "exit": dict(empty)}
    binding = _IMPACT_ROWS.get(impact_type)
    if binding is None:
        raise ValueError(f"No T4 impact row binding for weapon class {impact_type!r}")
    zones = tuple(Path(p).resolve() for p in zones)
    rows = _rows(zones, tuple((p.stat().st_size, p.stat().st_mtime_ns) for p in zones))
    normal_idx, exit_idx = binding
    empty = {s: None for s in SURFACES}
    return {"normal": rows[normal_idx], "exit": rows[exit_idx] if exit_idx is not None else empty}
