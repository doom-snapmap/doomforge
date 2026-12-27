from pathlib import Path

import numpy as np
import pytest

from mounts.sdk.core.decl.decltext import Node, parse
from mounts.sdk.core.sources import SourceError
from mounts.doom_dark_ages.darkages import particle_stage, particles
from mounts.doom_dark_ages.darkages.source import SOURCE


def test_dense_particle_curve_keeps_endpoints_and_peak(tmp_path):
    ages = np.linspace(0., 1., 161)
    curve = np.sin(ages * np.pi) ** 2
    target = Node("", children=[])
    tables = []
    particle_stage._parameter(target, ages, curve, tables, tmp_path)
    text = (tmp_path / (tables[0] + ".decl")).read_text()
    pairs = text.split("{")[-1].partition("}")[0].split(",")
    knots = np.array([[float(v) for v in pair.split(":")] for pair in pairs])
    assert 2 <= len(knots) <= 64
    assert knots[[0, -1], 0].tolist() == [0., 1.]
    assert knots[:, 1].max() == pytest.approx(1.)
    assert np.abs(curve - np.interp(ages, *knots.T)).max() < .001


@pytest.mark.mounted
def test_moving_ambient_wisp_uses_particle_trail_history(tmp_path):
    try:
        SOURCE.locate()
    except SourceError as exc:
        pytest.skip(str(exc))
    group = "game/horde/rip_arena_cosmic/rip_arena_cosmic"
    name = "env_ambient/cosmic_env_wisps_4"
    with SOURCE.open(group) as catalog:
        result = particles.ambient(catalog, tmp_path, "wisps", [name], 1.)
    stage, = result[0]["stages"]
    assert stage["status"] == "native-particle"
    cooked = parse((Path(tmp_path) / (stage["target_particle"] + ".decl")).read_text())
    orientation = cooked.find("edit", "stages", "item[0]", "orientation")
    assert orientation.scalar("type") == '"POR_TRAIL"'
    assert int(orientation.scalar("numTrails")) == 5
    assert float(orientation.scalar("segmentLength")) == pytest.approx(.5 / 6)
