"""Local scale tracks keep the attack's existing pose and frame boundaries."""
import pytest

from mounts.sdk.doom2016.anim.anim_frames import frame_scales
from mounts.sdk.doom2016.anim.anim_tracks import rebuild, sample
from mounts.doom_eternal.eternal.rules.animation.additive_scale import _apply, _blob, _tracks
from mounts.doom_eternal.eternal.rules.animation.tests.legrig_fixtures import empty_clip, quat


def test_scale_window_survives_multiple_frame_sets_and_later_ik_tracks():
    n = 46
    clip = rebuild(empty_clip(n, (7, 18, 31)), {9: [quat((0, 1, 0), 2 * i) for i in range(n)]},
                   {5: [(0., -1., i * 0.25) for i in range(n)]})
    scale = (1.75, 1., 2.85)
    result = _apply(clip, [("test", 6, 24, {3: scale, 8: scale})])
    assert sample(result) == sample(clip)
    with_ik = rebuild(result, translations={13: [(0., 1., 0.)] * n})
    for data in (result, with_ik):
        anim = _blob(data)
        assert anim.maps["animS"] == [3, 8]
        for i in range(n):
            for joint in (3, 8):
                assert frame_scales(anim, i)[joint] == pytest.approx(scale if 6 <= i < 24 else (1., 1., 1.))


def test_missing_end_and_duplicate_scales_are_rejected():
    with pytest.raises(ValueError, match="outside clip"):
        _tracks(12, [("test", 2, 14, {3: (2., 1., 1.)})])
    with pytest.raises(ValueError, match="overlapping"):
        _tracks(12, [("test", 2, 8, {3: (2., 1., 1.)}), ("other", 3, 6, {3: (2., 1., 1.)})])
