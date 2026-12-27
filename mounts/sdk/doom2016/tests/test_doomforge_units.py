"""The one length scale (doomforge.doom2016.units): its value, its single definition, the script layer's copy of it,
and the measurement it rests on (rigs and clips both games ship).  M17."""

import re
from pathlib import Path

import pytest

from mounts.sdk.doom2016 import units
from mounts.sdk.doom2016.units import UNITS_PER_METRE

DOOMFORGE = Path(__file__).resolve().parents[3]
LUA = DOOMFORGE / "eternal" / "lua"


def test_one_unit_is_1905_centimetres():
    assert UNITS_PER_METRE == pytest.approx(52.4934383, abs=1e-6)
    assert UNITS_PER_METRE == pytest.approx(39.3700787 * 4 / 3, rel=1e-8)   # three quarters of an inch
    assert units.metres_to_units(5.505) == pytest.approx(289.0, abs=0.05)     # the Tyrant's brow
    assert units.units_to_metres(units.metres_to_units(2.5)) == pytest.approx(2.5)


def test_script_layer_reads_the_same_number():
    assert (LUA / "units.lua").read_text(encoding="utf-8") == units.lua_text()
    assert re.search(r"UNITS_PER_METRE = ([0-9.]+)", units.lua_text()).group(1) == repr(UNITS_PER_METRE)


def _sources():
    for p in DOOMFORGE.rglob("*"):
        rel = p.relative_to(DOOMFORGE).as_posix()
        if p.suffix not in (".py", ".lua") or rel.startswith(("mods/", "sources/", "tests/")) or "/tests/" in rel:
            continue
        if rel in ("doom2016/units.py", "eternal/lua/units.lua"):
            continue
        yield rel, p.read_text(encoding="utf-8", errors="replace")


def test_no_module_keeps_its_own_factor():
    # the old inch factor in any spelling (code, comment or docstring), the new one written out, or a
    # metre-to-unit factor kept under another name
    bad = re.compile(r"39\.37|52\.49|\b(M2I|M_TO_IN|INCHES_PER_MET\w*)\s*=")
    found = [f"{rel}:{i}: {line.strip()}" for rel, text in _sources()
             for i, line in enumerate(text.splitlines(), 1)
             if bad.search(line)]
    assert not found, "\n".join(found)


def _installs():
    try:
        from mounts.doom_eternal.eternal.audit.scale import Installs
        return Installs()
    except Exception as exc:                                    # an install or local-paths entry missing
        pytest.skip(f"DOOM 2016 and DOOM Eternal installs not readable: {exc}")


def test_factor_is_the_shared_rigs_and_clips_measurement():
    from mounts.doom_eternal.eternal.audit.scale import clip_ratios, rig_ratios
    inst = _installs()
    rigs = rig_ratios(inst)
    assert len(rigs) >= 11
    for rig, joint, u, m in rigs:
        assert u / m == pytest.approx(UNITS_PER_METRE, rel=2e-3), (rig, joint, u, m)
    clips = clip_ratios(inst)
    assert len(clips) == 3
    for name, u, m in clips:
        assert u / m == pytest.approx(UNITS_PER_METRE, rel=2e-3), (name, u, m)
