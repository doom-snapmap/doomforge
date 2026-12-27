"""Integer poses inserted when converting an animation to native R1 windows."""

from mounts.sdk.doom2016.anim.anim_frames import dequant3
from mounts.sdk.doom2016.anim.anim_tracks import quant3
from mounts.sdk.doom2016.units import UNITS_PER_METRE
from mounts.doom_eternal.eternal.rules.model.convert import _dist, _scaled_keys, _qangle, _rotation_residual


def test_only_exact_float32_keys_get_rounding_credit():
    expected = (34830.037114501305, 0, -20157.480314960627)
    actual = (34830.0390625, 0, -20157.48046875)
    error = _dist(expected, actual)
    assert error > 1e-3
    encoded = _scaled_keys([x / UNITS_PER_METRE for x in expected])
    assert encoded == actual
    wrong = (34830.03515625, *actual[1:])
    assert _dist(encoded, wrong) > 1e-3


def test_split_accepts_only_the_expected_quantized_orientation():
    source = (0.1342, 0.249, 0.012, 0.956)
    words = quant3(source)
    actual = dequant3(*words)[0]
    error = _qangle(source, actual)
    assert error > 1e-3
    assert _rotation_residual(source, actual, error, False) == error
    assert _rotation_residual(source, actual, error, True) < 1e-3
    wrong = dequant3(words[0] + 2, *words[1:])[0]
    assert _rotation_residual(source, wrong, _qangle(source, wrong), True) > 1e-3


def test_legacy_unit_clip_requires_agreement_on_a_majority_of_the_bind():
    from mounts.doom_eternal.eternal.rules.model.convert import _legacy_bind, UNITS_PER_METRE

    bind = [(0., float(j), -2.) for j in range(32)]
    anchors = {j: bind[j] for j in range(1, 17)}
    assert _legacy_bind(anchors, bind)
    assert _legacy_bind({**anchors, 17: (0.000246, 17., -2.)}, bind)
    assert not _legacy_bind({**anchors, 16: (0.000246, 16., -2.)}, bind)
    assert not _legacy_bind({**anchors, 17: (0.001, 17., -2.)}, bind)
    assert not _legacy_bind({j: tuple(x / UNITS_PER_METRE for x in v) for j, v in anchors.items()}, bind)
    assert not _legacy_bind({**anchors, 17: (1., 0., 0.)}, bind)
    assert not _legacy_bind(anchors, bind + [(0., 0., 0.)])
    assert not _legacy_bind({0: bind[0], 32: bind[0], **{j: bind[j] for j in range(1, 16)}}, bind)
