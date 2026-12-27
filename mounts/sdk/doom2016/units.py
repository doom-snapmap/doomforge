"""The one length scale of every DOOM Eternal to DOOM 2016 conversion: 2016 units per Eternal metre.

DOOM Eternal authors lengths in metres; DOOM 2016 in its own units. One 2016 unit is 1.905 cm, three quarters
of an inch, so one Eternal metre is ``1 / 0.01905`` = 52.4934 units (39.3700787 x 4/3).  The factor is the
two games' own data, not an assumption about inches (M17, 2026-11-13):

* the rigs both games ship under the same joint names (marine, imp, hellknight, revenant): eleven joints, every
  one 52.49 units per metre (marine head 90.4 units against 1.722 m);
* the hellknight's walkforward, idle_to_walkforward and walkforward_to_turn90left clips: the origin joint's travel
  is 52.49 units per metre frame by frame (walkforward 422.80 units against 8.0544 m; mean of every frame past
  0.5 m 52.49343);
* Eternal's code and decls write 2016's round numbers in metres: 0.6096 m is 32 units, 1.2192 m 64, 2.4384 m 128,
  4.877 m 256, 15.24 m 800, the imp's coverRadius 39.014 m is 2016's 2048.

Before M17 the converter multiplied by 39.3700787 (a unit taken for an inch) and every ported demon was three
quarters of its size.  Every module that turns an Eternal length into a 2016 one imports this constant; the
script layer reads the same number from ``eternal/lua/units.lua``, generated from this module (``lua_text``)
and checked against it by the tests.  The pinned measurement is ``tests/test_doomforge_units.py``.
"""

from __future__ import annotations

UNITS_PER_METRE = 1.0 / 0.01905          # 52.4934383...: DOOM 2016 units per DOOM Eternal metre
METRES_PER_UNIT = 0.01905                # one DOOM 2016 unit, in metres


def metres_to_units(metres: float) -> float:
    """An Eternal length (metres) in DOOM 2016 units."""
    return float(metres) * UNITS_PER_METRE


def units_to_metres(units: float) -> float:
    """A DOOM 2016 length (units) in Eternal metres."""
    return float(units) * METRES_PER_UNIT


def lua_text() -> str:
    """The text of ``eternal/lua/units.lua``: the same factor for the script layer."""
    return ("-- DOOM 2016 units per DOOM Eternal metre (generated from mounts.sdk/doom2016/units.py; do not edit by hand:\n"
            "-- python -m doomforge.doom2016.units writes it, and the tests check it against the Python constant).\n"
            "-- One 2016 unit is 1.905 cm; measured on the rigs and clips both games ship (M17).\n"
            "return { UNITS_PER_METRE = %r }\n" % UNITS_PER_METRE)


def main() -> None:
    from pathlib import Path
    out = Path(__file__).resolve().parents[2] / "doom_eternal" / "eternal" / "lua" / "units.lua"
    out.write_text(lua_text(), encoding="utf-8", newline="\n")
    print(out)


if __name__ == "__main__":
    main()


__all__ = ["UNITS_PER_METRE", "METRES_PER_UNIT", "metres_to_units", "units_to_metres", "lua_text"]
