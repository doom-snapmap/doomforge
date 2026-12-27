"""DOOM 2016's teleport-in size and its redrawn-ribbon duration (doom2016.effects.teleport, .ribbons), checked against
the stock decls the repository keeps (``reference/snaphak_info/alldecls``; skipped without them)."""
from __future__ import annotations

import re
from pathlib import Path

import pytest

from mounts.sdk.doom2016.effects import ribbons as R
from mounts.sdk.doom2016.effects import teleport as TP

ALLDECLS = Path(__file__).resolve().parents[5] / "reference" / "snaphak_info" / "alldecls"


def test_the_size_is_the_height_over_the_mancubus():
    assert TP.teleport_size(144.0) == 1.0
    assert TP.teleport_size(96.0) == pytest.approx(2 / 3)
    assert TP.teleport_size(209.973753) == pytest.approx(1.45815, abs=1e-5)
    with pytest.raises(ValueError):
        TP.teleport_size(0.0)


def _read(*parts: str) -> str:
    path = ALLDECLS.joinpath(*parts)
    if not path.is_file():
        pytest.skip("needs reference/snaphak_info/alldecls")
    return path.read_text(encoding="latin-1")


def test_the_reference_is_2016s_own_data():
    spawn = _read("entitydef", *TP.TELEPORT_ENTITYDEF.split("/")[:-1], TP.TELEPORT_ENTITYDEF.split("/")[-1] + ".decl")
    assert 'fxEffect = "fx/creatures/rez/teleport_spawn_mancubus"' in spawn
    mancubus = _read("entitydef", "ai", "demon", "mancubus_base.decl")
    assert 'spawnFXEntityDef = "' + TP.TELEPORT_ENTITYDEF + '"' in mancubus
    z = re.search(r"clipModelInfo = \{\s*size = \{[^}]*z = ([\d.]+);", mancubus)
    assert float(z.group(1)) == TP.TELEPORT_REFERENCE_HEIGHT


def test_2016s_laser_ribbon_lives_1_ms():
    laser = _read("ribbon", "revenant", "laser1.decl")
    assert re.search(r"duration = (\d+);", laser).group(1) == str(R.REDRAWN_RIBBON_DURATION_MS)
