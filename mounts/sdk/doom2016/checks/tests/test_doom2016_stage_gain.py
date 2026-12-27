"""The stock check's stage brightness is each program's own gain (R-FX9b): an explosion look's fire multiplier is its
glow (gp0 is not read there), and a stock stage's is 2016's uberParticles gain with gp0 in its byte."""
from __future__ import annotations

import pytest

from mounts.sdk.core.decl.decltext import parse
from mounts.sdk.doom2016.checks import stock_population as SP


def _stage(gp0: float):
    return parse("{ i = { genericParm = { genericParm = { genericParm[0] = { val0 = %g; } } } } }" % gp0).get("i")


def test_a_look_is_drawn_by_its_lighting():
    st = _stage(1.0)
    assert SP.stage_metrics(st, 1, 1, "{\n\ttype\tparticle\n\tglow\t30\n}")[0] == pytest.approx(30 * 201)
    # an explosion look: its fire is the gradient times glow, gp0 unread (the grenade's exp_m stages, 30 not 6,030)
    assert SP.stage_metrics(st, 1, 1, "{\n\ttype\tparticle\n\tlighting\texplosion\n\tglow\t30\n}")[0] == 30
    assert SP.stage_metrics(st, 1, 1, "{\n\ttype\tparticle\n\tlighting\tlit\n\tlitscale\t2\n}")[0] == pytest.approx(402)


def test_a_stock_stage_is_drawn_by_2016s_gain_with_its_byte():
    emissive = "stageprogram\ttranssortblend\nemissive\t1\nemissivemult\t5\n"
    assert SP.stage_metrics(_stage(150.0), 1, 1, emissive)[0] == pytest.approx(55.0)     # not 1 + 10 x 150
    assert SP.stage_metrics(_stage(1.0), 1, 1, "stageprogram\ttranssortblend\n", 0.15)[0] == pytest.approx(1.65)
    assert SP.stage_metrics(_stage(1.0), 1, 1, "stageprogram\texplosionHighQ\n") == (None, None)
