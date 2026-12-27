import numpy as np
import pytest
from PIL import Image

from mounts.sdk.core.decl.decltext import parse
from mounts.doom_eternal.eternal.audit import picture as P, picture_frames as F
from mounts.doom_eternal.eternal.audit import census


def test_bloom_uses_pretonemap_scene_and_blur_with_the_two_native_weights():
    red = (0.4, 0, 0)
    blue = (0, 0, 0.4)
    for game, env, scale in (("2016", P.ENV_2016, 1), ("eternal", P.ENV_ETERNAL, 5)):
        assert P.bloom_display(red, blue, game, ratio=0) == P.display(red, env=env)
        assert P.bloom_display(red, blue, game, ratio=1, exposure=0.25) == pytest.approx(
            P.display([0.2, 0, 0.2 * scale], exposure=0.25, env=env))
    assert P.bright_pass((2, 0, 0), "eternal") == (0, 0, 0)
    assert P.bright_pass((2.5, 0, 0), "eternal") == (1.25, 0, 0)
    assert 0 < P.bright_pass((2, 0, 0), "2016")[0] < 2


def test_colour_pass_keeps_frame_time_zero_split_and_ambiguous_measurements(tmp_path):
    (tmp_path / "clock.json").write_text('{"clock":[[0,0],[1000,1000]]}')
    a = np.zeros((18, 32, 3), dtype="uint8")
    Image.fromarray(a).save(tmp_path / "w100.jpg", quality=100, subsampling=0)
    a[3:9, 5:20, 0] = 255
    for t in (300, 330):
        Image.fromarray(a).save(tmp_path / f"w{t}.jpg", quality=100, subsampling=0)
    event = lambda t, p: {"t":t, "kind":"fx.stages", "prt":p, "stages":[[0, 1]]}
    events = [event(300,"a"), event(330,"a"), event(330,"b")]
    rows = F.stage_frames(tmp_path, events, {"a":{"0":0, "4":0, "1":1}, "b":{"2":0}})["rows"]
    red, green = rows[:2]
    assert red["stages"] == [0,4] and red["pixels"] == 90 and red["box"] == [5,3,19,8]
    assert green["pixels"] == 0 and green["game_ms"] == 300
    assert rows[2]["status"] == "ambiguous" and "pixels" not in rows[2]
    assert rows[3]["status"] == "measured" and rows[4]["status"] == "ambiguous"
    with pytest.raises(ValueError, match="isolated"):
        F.stage_frames(tmp_path, events, {"a":{"0":5}})


def test_scorch_delta_and_ribbon_age_direction_are_measured_in_a_registered_roi(tmp_path):
    before = np.full((5, 8, 3), 20, dtype=np.uint8)
    after = before.copy()
    after[2, 1:3] = [210, 30, 20]
    after[2, 4:6] = [20, 40, 160]
    after[0, 0] = 255
    for name, image in (("a",before),("b",after)):
        Image.fromarray(image).save(tmp_path / (name+".png"))
    obs = dict(name="colour", roi=[1,1,6,4], rise=40, before="a.png", frames=[
        {"file":"b.png","phase":"full"},{"file":"a.png","phase":"expired"}])
    scorch, ribbon = F.run({"observations":[dict(obs, kind="scorch", control="emissive-off"),
                                            dict(obs, kind="ribbon", axis="-x", bins=2)]}, tmp_path)
    assert scorch["rows"][0]["rise_sum_rgb"] == [380,60,280]
    assert scorch["rows"][0]["box"] == [1,2,5,2]
    assert ribbon["rows"][0]["bands"] == [{"pixels":2,"rgb":[20,40,160]}, {"pixels":2,"rgb":[210,30,20]}]
    assert ribbon["rows"][1]["box"] is None and ribbon["rows"][1]["pixels"] == 0


def test_native_gpu_retains_bounds_and_all_nested_fields():
    tree = parse('{ edit = { bounds = { count = 2; } stages = { num = 2; item[0] = { stageName = "cpu"; }'
                 'item[1] = { gpuStage = true; futureGPU = { newField = { x = 0.75; } } } } } }')
    r, = P.native_gpu_rows("p", tree)
    implicit = r.pop("implicit_parameters")
    assert "particleLife" in implicit["systemPropertiesGPU"] and "strength" in implicit["vectorFieldGPU"]
    assert r == {"particle":"p", "stage":1, "particle_bounds":{"count":2},
                 "fields":{"gpuStage":True,"futureGPU":{"newField":{"x":0.75}}}}


def test_spatial_bloom_spreads_energy_outside_the_source_and_preserves_kernel_gain():
    scene = np.zeros((8, 8, 3))
    scene[4, 4] = [8, 2, 0]
    kernel = np.ones((3, 3)) / 9
    rows = F.spatial_bloom(scene, kernel, "2016", [(2,4),(0,0)], 1)
    assert rows[0]["scene_hdr"] == [0,0,0] and rows[0]["display_srgb"][0] > 0
    assert rows[1]["display_srgb"] == (0,0,0)
    sample, = F.spatial_bloom(np.full((8,8,3), 3.), kernel*2, "eternal", [(2,4)], 2)
    assert sample["blurred_hdr"] == pytest.approx([6,6,6])


def test_native_marker_writes_gpu_fields_only_and_never_changes_a_neighbour():
    text = ('{ edit = { stages = { item[0] = { gpuStage = true; bounds = { x = 7; } '
            'colorGPU = { fadeInFraction = 0.25; } vectorFieldGPU = { strength = 6; } } '
            'item[1] = { systemProperties = { material = "unchanged"; } } } } }')
    _, at = census.stage_blocks(text)[0]
    result = parse(census.census_stage(text, at, "materials/census/gpu", (0,4,0), 0))
    g = result.find("edit","stages","item[0]")
    assert g.scalar("bounds","x") == "7" and g.scalar("vectorFieldGPU","strength") == "6"
    assert g.scalar("colorGPU", "fadeInFraction") == "0.25"
    assert g.scalar("colorGPU","finalColor","y") == "1" and g.scalar("colorGPU","initialColor","w") == "0"
    assert g.scalar("systemPropertiesGPU","material") == '"materials/census/gpu"' and g.get("colorAttributes") is None
    assert result.scalar("edit","stages","item[1]","systemProperties","material") == '"unchanged"'


def test_scorch_blends_source_with_opacity_and_adds_port_with_decal_albedo():
    a = parse("{ r = 1; g = 0.15; }")
    b = parse("{ x = 1; y = 0.019607; }")
    r = F.scorch_reference(a, b, {"opacity":0.5, "angle_weight":1, "time_weight":1,
                                   "under_hdr":[0.25,0.25,0.25], "decal_albedo":[0.5,1,0]})
    assert r["eternal"]["packed_rgba"] == r["2016"]["packed_rgba"] == [255,4,0,15]
    assert r["eternal"]["emissive_hdr"][0] == pytest.approx(.125+.25*16*15/255)
    assert r["2016"]["emissive_hdr"][0] == pytest.approx(.25+.25*16*15/255)
    assert r["2016"]["emissive_hdr"][2] == .25 and r["eternal"]["emissive_hdr"][2] == .125


def test_cpu_marker_creates_missing_stage_properties_without_recolouring_the_next_stage():
    text = ('{ edit = { stages = { item[0] = { stageName = "first"; } '
            'item[1] = { systemProperties = { material = "second"; } } } } }')
    _, at = census.stage_blocks(text)[0]
    result = parse(census.census_stage(text, at, "materials/census/s0", (4,0,0)))
    assert result.scalar("edit","stages","item[0]","systemProperties","material") == '"materials/census/s0"'
    assert result.scalar("edit","stages","item[1]","systemProperties","material") == '"second"'
