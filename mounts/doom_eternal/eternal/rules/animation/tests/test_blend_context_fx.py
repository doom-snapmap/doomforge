"""A blend guard absent in 2016 must not silence the guarded clip effect."""

from mounts.doom_eternal.eternal.rules.animation.tests.test_draw_and_falter import _convert


def test_blend_suppression_starts_the_supported_effect_and_retains_its_stop():
    start = (0, "ae_startFX_CheckContext", ("fxCondition_t", "FX_CINEMATIC_1"),
             ("aiFXContext_t", "AIFX_SUPPRESS_ANIM_BLEND_OUT"), ("bool", "0"))
    stop = (20, "ae_stopFX", ("fxCondition_t", "FX_NONE"))
    assert _convert([start, stop]) == [("ae_startFX", 0), ("ae_stopFX", 20)]
    assert _convert([(*start[:-1], ("bool", "1"))]) == []
    assert _convert([(*start[:2], ("fxCondition_t", "FX_UNSUPPORTED"), *start[3:])]) == []
    assert _convert([(*start[:3], ("aiFXContext_t", "AIFX_UNKNOWN"), start[4])]) == []


def test_traversal_phase_starts_only_the_supported_non_inverted_condition():
    start = (4, "ae_startFX_CheckContext", ("fxCondition_t", "FX_CINEMATIC_3"),
             ("aiFXContext_t", "AIFX_PHASE_SHIFT_TRAVERSAL_CHECK"), ("bool", "0"))
    assert _convert([start]) == [("ae_startFX", 4)]
    assert _convert([(*start[:-1], ("bool", "1"))]) == []
