"""mounts.doom_eternal.eternal.rules.gore.ragdoll: an Eternal figure's ``doOverrideJointMods`` / ``overrideJointMod`` written as
DOOM 2016's per-body ``mod`` (R-FX9; R-AR4 Q5)."""
from __future__ import annotations

import pytest

from mounts.doom_eternal.eternal.read.gore import Ragdoll, RagdollBody, RagdollConstraint, Skeleton
from mounts.doom_eternal.eternal.rules.gore import ragdoll as R

SETTINGS_TEXT = """{
	settings {
		model "md6def/x.md6"
		skin ""
		doOverrideJointMods 1
	    overrideJointMod both
		defaultLinearFriction 0.5
		noMoveTranslation 10
		contents corpse
		clipMask solid, corpse
	}
}
"""


def _figure():
    skel = Skeleton(names=("hips", "spine", "head"), parents=(-1, 0, 1),
                    positions=((0.0, 0.0, 40.0), (0.0, 0.0, 60.0), (0.0, 0.0, 80.0)))
    bodies = tuple(RagdollBody(j, j, (0.0, 0.0, z / 52.4934), 0.1) for j, z in (("hips", 40.0), ("spine", 60.0),
                                                                                  ("head", 80.0)))
    cons = (RagdollConstraint("spine", "hips", "ballAndSocket", 0.5, 30.0, (0.0, 0.0, 1.0), None, None),
            RagdollConstraint("head", "spine", "ballAndSocket", 0.5, 30.0, (0.0, 0.0, 1.0), None, None))
    return Ragdoll("x", bodies, cons), skel


def _mods(text: str) -> list[str]:
    return [line.split()[1] for line in text.splitlines() if line.strip().startswith("mod ")]


def test_eternals_figure_wide_joint_mod_is_written_on_every_body():
    settings = R.parse_settings(SETTINGS_TEXT)
    assert R.override_joint_mod(settings) == "both"
    rd, skel = _figure()
    text, rep = R.build_af(rd, skel, "mods/x/x.md6", settings)
    assert _mods(text) == ["both", "both", "both"] and rep["joint_mod"] == "both"
    # the keys themselves are not 2016's: its settings parser refuses them
    assert "doOverrideJointMods" not in text and "overrideJointMod" not in text
    for kind, toks in R.af_tokens(text).items():
        assert toks <= R.AF_TOKENS[kind]


def test_without_the_override_the_root_drives_both_and_the_rest_their_orientation():
    settings = R.parse_settings(SETTINGS_TEXT.replace("doOverrideJointMods 1", "doOverrideJointMods 0"))
    assert R.override_joint_mod(settings) is None
    rd, skel = _figure()
    text, _ = R.build_af(rd, skel, "mods/x/x.md6", settings)
    assert _mods(text) == ["both", "orientation", "orientation"]


def test_eternals_mod_words_are_2016s_body_words():
    assert R.override_joint_mod({"doOverrideJointMods": "1", "overrideJointMod": "origin"}) == "position"
    assert R.override_joint_mod({"doOverrideJointMods": "1", "overrideJointMod": "orientation"}) == "orientation"
    with pytest.raises(ValueError):
        R.override_joint_mod({"doOverrideJointMods": "1", "overrideJointMod": "sideways"})


def _setting(text: str, key: str) -> str:
    return next(line.split(None, 1)[1] for line in text.splitlines() if line.strip().startswith(key + " "))


def test_a_figure_takes_2016s_own_settings():
    """R-ST1: Eternal's figure load hands its settings to no physics (its ragdolls are havok's) and its havok record gives
    no body friction or bounce, so its numbers (idTech 6's 10 left unconverted on its cut figures, all zeros and
    frictions 1 on another) are inert; every port writes what 2016's own demon figures write (48 of 54 alike)."""
    rd, skel = _figure()
    zeros = SETTINGS_TEXT.replace("noMoveTranslation 10", "noMoveTranslation 0\n\t\tnoMoveRotation 0\n"
                                  "\t\tsuspendSpeed 0, 0, 0, 0\n\t\tdefaultAngularFriction 1\n\t\tdefaultBouncyness 0.3")
    for eternal in (SETTINGS_TEXT, zeros.replace("defaultLinearFriction 0.5", "defaultLinearFriction 1")):
        text, _ = R.build_af(rd, skel, "mods/x/x.md6", R.parse_settings(eternal))
        assert [_setting(text, k) for k in ("noMoveTranslation", "noMoveRotation", "noMoveTime", "suspendSpeed",
                                            "minMoveTime", "maxMoveTime", "defaultLinearFriction",
                                            "defaultAngularFriction", "defaultContactFriction",
                                            "defaultConstraintFriction", "defaultBouncyness")] == \
            ["10", "10", "1", "20, 30, 40, 60", "-1", "15", "0.5", "0.5", "0.5", "0.1", "0"]
        bodies = [line.split()[1] for line in text.splitlines()
                  if line.strip().split(" ")[0] in ("linearFriction", "angularFriction", "contactFriction", "bouncyness")]
        assert set(bodies[0::4]) == set(bodies[2::4]) == {"0.5"} and set(bodies[3::4]) == {"0"}
