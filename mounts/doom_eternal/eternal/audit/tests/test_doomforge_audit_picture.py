"""The picture instrument: the post chain's curve, a stage's look by each game's rule and the verdicts that name a
pale colour and a quad with no area. Made-up decl text; no game data, no frames."""
from __future__ import annotations

import pytest

from mounts.sdk.core.decl.decltext import parse
from mounts.sdk.doom2016.units import UNITS_PER_METRE
from mounts.doom_eternal.eternal.audit import picture as P

M = UNITS_PER_METRE
MATERIAL = "eternalparticle\t{ 0, %s, 0, 0 }\neternalparticlecolor2\t{ 0, 0, 0, 1 }\n"

ETERNAL_NEW = """{
	newSystem = true;
	systemPropertiesNEW = {
		alignment = "PALIGN_TYPE_VELOCITY_STRETCH";
		emissive = 5;
	}
	renderingNEW = {
		mode = "PRENDER_MODE_UNLIT";
	}
	velocityConeNEW = {
		speed = {
			baseValue = 4;
			modifiers = {
				num = 1;
				item[0] = {
					className = "idParticleScalarModifierVariance";
					object = {
						variance = 2;
					}
				}
			}
		}
	}
	colorNEW = {
		color = {
			gradient = {
				num = 1;
				item[0] = {
					color = {
						g = 0.278431386;
						b = 0.137254894;
					}
				}
			}
		}
		overbright = {
			baseValue = 5;
		}
	}
	sizeNEW = {
		size = {
			baseValue = 0.02;
		}
		stretch = {
			baseValue = 0.01;
		}
	}
}"""

PORT = """{
	size = {
		size = {
			size[0] = {
				val0 = %s;
				val1 = 0;
			}
		}
	}
	colorAttributes = {
		baseColor = {
			baseColor[0] = { val0 = 1; val1 = 1; }
			baseColor[1] = { val0 = %s; val1 = %s; }
			baseColor[2] = { val0 = %s; val1 = %s; }
		}
		%s
	}
	orientation = {
		type = "POR_AIMED";
		%s
	}
	genericParm = {
		genericParm = {
			genericParm[0] = { val0 = 0.175; val1 = 0.175; }
		}
	}
}"""


def test_the_filmic_curve_is_white_at_the_white_point_and_keeps_a_hue_under_it():
    assert P.filmic(1.0) == pytest.approx(1.0) and P.filmic(4.0) == 1.0 and P.filmic(0.0) == 0.0
    assert P.filmic(0.5) == pytest.approx(0.594, abs=2e-3)                       # DOOM 2016's environment defaults
    assert P.filmic(0.5, **P.ENV_ETERNAL) == pytest.approx(0.591, abs=2e-3)      # Eternal's (midtones 0.5)
    rim = P.Look((1.0, 0.1, 0.05), 1.0).at(1.0)
    core = P.Look((1.0, 0.1, 0.05), 1.0).at(16.0)
    assert rim[0] == pytest.approx(1.0) and rim[1] < 0.45 and P.sat_hue(core)[0] < 0.1     # the core whites out
    back = P.undisplay(P.display((0.2, 0.05, 0.4)))
    assert back == pytest.approx((0.2, 0.05, 0.4), abs=1e-4)


def test_an_eternal_new_stage_by_eternals_rule():
    e = P.eternal_look(parse(ETERNAL_NEW), 0)
    assert e.colour == pytest.approx((1.0, 0.06301, 0.016807), abs=1e-5)          # the idColor, linear
    assert e.gain == pytest.approx((1 + 5) ** 2 * 1.0 * 5)                         # (1 + k)^2 E, times overbright
    # the speed 4 x (1 +- 2) runs -4 .. 12 m/s: its mean size is 5 m/s
    assert e.width == pytest.approx(0.02 * M) and e.length == pytest.approx(0.02 * 0.01 * 5 * 50 * M)


def test_a_port_stage_with_the_text_colour_and_no_length_is_pale_dim_and_invisible():
    e = P.eternal_look(parse(ETERNAL_NEW), 0)
    before = P.port_look(parse(PORT % ("1.05", "0.278431386", "0.278431386", "0.137254894", "0.137254894",
                                       "brightness = { val0 = 5; val1 = 5; }", "")), MATERIAL % "1")
    assert before.colour == pytest.approx((1.0, 1.0, 0.68627), abs=1e-4)           # brightness 5, clamped into the byte
    assert before.gain == pytest.approx(36.0) and before.area == 0.0
    verdict, why = P.judge(e, before)
    assert verdict == "pale" and [w.split(":")[0] for w in why] == ["pale", "hue", "dim", "invisible"]
    after = P.port_look(parse(PORT % ("1.05", "0.06301", "0.06301", "0.016807", "0.016807", "",
                                      "segmentLength = %s;" % (0.02 * 0.01 * 8 * 50 * M))), MATERIAL % "5")
    assert P.judge(e, after) == ("agree", [])


def test_a_stage_2016s_own_program_draws_is_not_judged():
    assert P.port_look(parse(PORT % ("1", "1", "1", "1", "1", "", "")), "transmap\tx.tga\n") is None


def test_the_reference_saturation_and_the_pale_index():
    room = (0.268, 0.216, 0.116)
    eternal = P.reference_saturation((1.0, 0.1022, 0.0529), room)
    text = P.reference_saturation((1.0, 0.3529, 0.2549), room)
    assert eternal[1] > 0.7 and eternal[2] > 0.7 and text[1] < 0.55 and text[2] < 0.5
    # a recording whose mid bands read the text-colour saturations is 0.7 of Eternal's
    meas = {"room": list(room), "frames": [{"t": 0, "coverage": 0.3, "white": 0.1, "bands": [None, text[1], text[2], None]}]}
    idx = P.pale_index(meas, (1.0, 0.1022, 0.0529))
    assert 0.6 < idx["pale_index"] < 0.75 and idx["coverage_peak"] == 0.3
