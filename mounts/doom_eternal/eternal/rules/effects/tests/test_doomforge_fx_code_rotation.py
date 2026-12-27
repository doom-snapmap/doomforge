"""An fx item whose rotation Eternal's code supplies is written with the start axis 2016 takes without that code, so
2016 does not warn "FX_ROT_EXPLICIT_CODE being used without any code to update rotation." on every update (R-LV6:
about 500 a second from the second demon's projectile explode decals). fxbuild.code_rotation holds the evidence."""

from __future__ import annotations

from types import SimpleNamespace

from mounts.sdk.core.decl.decltext import parse
from mounts.doom_eternal.eternal.rules.effects import fxbuild


def _item(rotation: str):
    return parse('{ item[3] = { type = "FX_DECAL"; originType = "FX_ORG_TRACK_POS"; '
                 f'rotationType = "{rotation}"; }} }}').get("item[3]")


def test_an_item_whose_code_supplies_its_rotation_takes_the_start_axis():
    rows = []
    ctx = SimpleNamespace(row=lambda *a: rows.append(a))
    ev = _item("FX_ROT_EXPLICIT_CODE")
    fxbuild.code_rotation(ctx, ev, "fx/x", "fx/x")
    assert ev.scalar("rotationType") == '"FX_ROT_START_AXIS"'
    assert len(rows) == 1 and rows[0][2] == "edit.editEvents.item[3].rotationType"


def test_every_other_rotation_is_carried_as_written():
    rows = []
    ctx = SimpleNamespace(row=lambda *a: rows.append(a))
    for rot in ("FX_ROT_TRACK_AXIS", "FX_ROT_EXPLICIT_ANGLES", "FX_ROT_EXPLICIT_TABLES", "FX_ROT_START_AXIS_PARENT"):
        ev = _item(rot)
        fxbuild.code_rotation(ctx, ev, "fx/x", "fx/x")
        assert ev.scalar("rotationType") == f'"{rot}"'
    assert rows == []
