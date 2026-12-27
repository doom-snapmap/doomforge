import numpy as np
import pytest

from mounts.sdk.core.decl.decltext import parse, unquote
from mounts.sdk.core.package import load
from mounts.sdk.core.sources import SourceError
from mounts.doom_dark_ages.darkages import particle_stage, particles
from mounts.doom_dark_ages.darkages.read.image import raw_mips
from mounts.doom_dark_ages.darkages.read.presentation import edit, items
from mounts.doom_dark_ages.darkages.source import SOURCE
from mounts.sdk.doom2016.image import bimage
from mounts.sdk.doom2016.units import metres_to_units


def test_authored_ramp_easing_changes_sampled_opacity():
    ramp = parse('{modifiers={num=1;item[0]={className="idParticleScalarModifierLinearRamp";'
                 'object={initialValue=1;finalValue=0;easing="EASE_IN_CUBIC";}}}}')
    phases = np.array([0., .25, .5, .75, 1.])
    limits = {}
    samples = particle_stage._scalar(ramp, phases, 1., {}, limits, "opacity", {})
    np.testing.assert_allclose(samples, 1 - phases**3)
    assert not limits


@pytest.mark.mounted
def test_mounted_mouth_distortion_preserves_strength_size_and_original_mips(tmp_path):
    try:
        SOURCE.locate()
    except SourceError as exc:
        pytest.skip(str(exc))
    with SOURCE.open_package(load("cosmic-elemental")) as catalog:
        for particle, count, size in (("idle_roar_flames", 4, 5), ("idle_steam_spawn", 2, 4),
                                      ("spit_soul_flaming_mouth", 2, 3), ("barrage_flaming_mouth", 4, 3)):
            decl = edit(catalog, "particle", "character/pain_elemental/" + particle)
            stage, = [st for st in items(decl.get("stages"))
                      if st.scalar("systemProperties", "material") == '"effect/misc/distortion"']
            stage_out, _ = particles._stage(catalog, stage, "distortion", tmp_path, [], {})
            ref = unquote(stage_out.scalar("systemProperties", "material"))
            lines = dict(line.split("\t", 1) for line in (tmp_path / (ref + ".decl")).read_text().splitlines() if "\t" in line)
            assert lines["type"] == "distortion"
            assert float(lines["strength"]) == float(stage.scalar("rendering", "intensity")) == .25
            assert float(stage_out.scalar("size", "size", "size[0]", "val1")) == pytest.approx(metres_to_units(size))
            initial = size/2 if particle == "barrage_flaming_mouth" else size
            assert float(stage_out.scalar("size", "size", "size[0]", "val0")) == pytest.approx(metres_to_units(initial))
            assert int(stage_out.scalar("systemProperties", "totalParticles")) == count
        image = particles._source_image(catalog, "effect/texture/misc/distortion.tga", "bc3")
        emitted = bimage.parse((tmp_path / lines["transmap"]).with_suffix(".bimage").read_bytes())
        source = [data for _, dims, data in raw_mips(catalog, image, 128) if max(dims) >= 4]
        assert emitted.fmt_block[0] == 11
        assert [m.data for m in emitted.mips] == source
