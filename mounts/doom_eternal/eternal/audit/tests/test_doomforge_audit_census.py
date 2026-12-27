"""The colour census (doomforge.eternal.audit.census). Made-up decl text and images; no game data."""
from __future__ import annotations

import numpy as np
import pytest

from mounts.doom_eternal.eternal.audit import census as C

DECL = """{
\tedit = {
\t\tstages = {
\t\t\tnum = 2;
\t\t\titem[0] = {
\t\t\t\tsystemProperties = {
\t\t\t\t\tmaterial = "mods/abc/effect/a_ep0";
\t\t\t\t\ttotalParticles = 3;
\t\t\t\t\tparticleLife = { val0 = 1; }
\t\t\t\t}
\t\t\t\tcolorAttributes = {
\t\t\t\t\tfadeColor = { x = 1; y = 0.5; z = 0.2; }
\t\t\t\t\tfadeInFraction = 0.2;
\t\t\t\t}
\t\t\t}
\t\t\titem[1] = {
\t\t\t\tsystemProperties = { totalParticles = 1; }
\t\t\t}
\t\t}
\t}
}"""


def test_each_stage_gets_its_census_material_and_colour_and_keeps_its_fades():
    blocks = C.stage_blocks(DECL)
    assert [i for i, _ in blocks] == [0, 1]
    text = DECL
    for idx, _ in sorted(blocks, reverse=True):
        text = C.census_stage(text, dict(C.stage_blocks(text))[idx], "mods/abc/census/s%d" % idx, C.PALETTE[idx])
    assert text.count('material = "mods/abc/census/s0";') == 1 and text.count('material = "mods/abc/census/s1";') == 1
    assert "a_ep0" not in text and "fadeInFraction = 0.2;" in text and "totalParticles = 3;" in text
    assert "fadeColor = { x = 4; y = 0; z = 0; }" in text and "fadeColor = { x = 0; y = 4; z = 0; }" in text


def test_rebuild_publishes_only_the_current_census_and_preserves_it_on_failure(tmp_path, monkeypatch):
    from mounts.sdk.core import paths

    monkeypatch.setattr(paths, "primary_home", lambda: tmp_path)
    mod = tmp_path / "mods/source"
    particles = mod / "particles"
    particles.mkdir(parents=True)
    (mod / "mod.json").write_text('{"snapmap-plus": {"salt": "abc"}}')
    (particles / "fire.decl").write_text(DECL)
    out = tmp_path / "proof/census"
    args = [str(mod), str(out), "fire"]
    assert C.main(args) == 0
    previous = (out / "census.json").read_bytes()
    (out / "old.bin").touch()
    assert C.main(args) == 0
    assert not (out / "old.bin").exists()
    with pytest.raises(FileNotFoundError):
        C.main([str(mod), str(out), "missing"])
    assert (out / "census.json").read_bytes() == previous
    with pytest.raises(SystemExit):
        C.main([str(mod), str(mod.parent), "fire"])
    assert (particles / "fire.decl").read_text() == DECL


def test_frames_are_classified_by_hue_into_each_stages_box():
    img = np.zeros((100, 200, 3), np.uint8)
    img[10:30, 20:60] = (250, 10, 10)          # stage 0 (red)
    img[50:90, 100:120] = (10, 240, 10)        # stage 1 (green)
    img[0:5, 0:5] = (120, 110, 100)            # grey: no stage
    found = C.classify(img)
    assert set(found) == {0, 1}
    assert found[0]["box"] == [20, 10, 59, 29] and found[0]["pixels"] == 800
    m = C.measure(found, 200, 100, 90.0, 100.0, (100, 50))
    assert abs(m[1]["height"] - 40.0) < 1e-6 and abs(m[0]["width"] - 40.0) < 1e-6   # f = 100 px at 90 degrees


def test_the_emitter_is_projected_and_a_stage_measured_against_the_frame_before():
    # a level camera 1,000 units in front of the emitter, looking down -y (yaw -90); 90 degrees over 200 pixels
    x, y, depth = C.project((0.0, 1000.0, 100.0), -90.0, 90.0, 200, 100, (0.0, 0.0, 100.0))
    assert abs(x - 100) < 1e-6 and abs(y - 50) < 1e-6 and abs(depth - 1000) < 1e-6
    x, _, _ = C.project((0.0, 1000.0, 100.0), -90.0, 90.0, 200, 100, (-100.0, 0.0, 100.0))
    assert abs(x - 110) < 1e-6                         # the camera's right is world -x at yaw -90
    bg = np.zeros((100, 200, 3), np.uint8)
    bg[:, 150:] = (200, 140, 60)                       # an orange wall: no stage of its own
    img = bg.copy()
    img[40:60, 95:105] = (250, 10, 10)                 # stage 0, 10 x 20 px around the emitter
    m = C.measure_frames([img, img], (0.0, 1000.0, 100.0), -90.0, 90.0, (0.0, 0.0, 100.0), bg)
    assert set(m) == {0} and m[0]["frames"] == 2
    assert abs(m[0]["width"] - 100.0) < 1e-6 and abs(m[0]["height"] - 200.0) < 1e-6   # 10 units a pixel
    assert abs(m[0]["right"] + 5.0) < 1e-6 and abs(m[0]["up"] - 5.0) < 1e-6
    assert 6 not in C.measure_frames([bg], (0.0, 1000.0, 100.0), -90.0, 90.0, (0.0, 0.0, 100.0), bg)
