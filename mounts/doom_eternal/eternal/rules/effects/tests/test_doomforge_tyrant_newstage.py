"""The rebuild of an Eternal NEW-system particle stage as a legacy (2016) stage: what is carried exactly, what by a
stated approximation, what is listed as not carried. Made-up decl text; no game data."""
from __future__ import annotations

import pytest

from mounts.doom_eternal.eternal.rules.effects import fxbuild as F
import mounts.doom_eternal.eternal.rules.effects.motion as MO
import mounts.sdk.doom2016.effects.particle_motion as PM
from mounts.sdk.core.decl.decltext import parse
from mounts.sdk.doom2016.units import UNITS_PER_METRE

M = UNITS_PER_METRE
TABLE = """{
	edit = {
		table = {
			values = {
				times = {
					times[1] = 0.25;
					times[2] = 1;
				}
				values = {
					values[1] = 1;
				}
				numKnots = 3;
			}
		}
	}
}"""
STAGE = """{
	item[0] = {
		newSystem = true;
		stageName = "dust";
		systemPropertiesNEW = {
			material = "effect/smoke/smo_thin_m";
			lifeTime = {
				baseValue = 2;
				modifiers = {
					num = 1;
					item[0] = {
						className = "idParticleScalarModifierVariance";
						object = {
							variance = 0.5;
						}
					}
				}
			}
			cpuSpawnRate = {
				baseValue = 6;
			}
			spawnMode = "PSPAWN_MODE_INSTANT";
		}
		texAnimationNEW = {
			type = "PANIM_TYPE_CYLE_RATE";
			numColumns = 8;
			numRows = 4;
			rate = {
				baseValue = 18;
				modifiers = {
					num = 1;
					item[0] = {
						className = "idParticleScalarModifierRandom";
						object = {
							min = 8;
							max = 24;
						}
					}
				}
			}
			startFrame = -1;
		}
		textureTransformNEW = {
			textureFlipS = "PTEXTURE_FLIP_RANDOM";
			textureRotate = "PTEXTURE_ROTATE_90_CCW";
		}
		sizeNEW = {
			size = {
				baseValue = 2;
				modifiers = {
					num = 2;
					item[0] = {
						className = "idParticleScalarModifierVariance";
						object = {
							variance = 0.25;
						}
					}
					item[1] = {
						className = "idParticleScalarModifierLinearRamp";
						object = {
							initialValue = 0.5;
							finalValue = 3;
						}
					}
				}
			}
		}
		colorNEW = {
			color = {
				gradient = {
					num = 3;
					item[0] = {
						color = {
							r = 1;
							g = 0.5;
							b = 0.25;
						}
					}
					item[1] = {
						color = {
							r = 0.5;
						}
						time = 0.5;
					}
					item[2] = {
						color = {
							r = 0.1;
							g = 0.2;
							b = 0.3;
						}
						time = 1;
					}
				}
			}
			opacity = {
				baseValue = 0.4;
				modifiers = {
					num = 1;
					item[0] = {
						className = "idParticleScalarModifierCurve";
						object = {
							curve = "effect/in_out/peak_quarter";
						}
					}
				}
			}
		}
		renderingNEW = {
			softParticleAlphaScale = 0.3;
			mode = "PRENDER_MODE_UNLIT";
		}
		rotationNEW = {
			type = "PROT_TYPE_AXISANGLE";
			angle = {
				baseValue = 1;
				modifiers = {
					num = 1;
					item[0] = {
						className = "idParticleScalarModifierRandom";
						object = {
							min = -360;
							max = 360;
						}
					}
				}
			}
			rotationSpeed = 15;
		}
		gravityNEW = {
			gravity = -20;
		}
		spawnDistributionNEW = {
			type = "PDIST_GPU_CYLINDER_SURFACE";
			size = {
				size[0] = {
					baseValue = 0.5;
				}
				size[2] = {
					baseValue = 1;
				}
			}
		}
		velocityConeNEW = {
			pitchAngle = {
				baseValue = 30;
			}
			jawAngle = {
				baseValue = 60;
			}
			speed = {
				baseValue = 3;
			}
		}
		collisionNEW = {
			collisionMode = "PCOLLISION_MODE_HARD_COLLISION";
		}
		vortexGridNEW = {
			scale = 1;
		}
	}
}"""


class _Src:
    def has(self, kind, name):
        return (kind, name) == ("table", "effect/in_out/peak_quarter")

    def text(self, kind, name):
        return TABLE


class _Ctx:
    def __init__(self):
        self.src, self.dropped, self.notes = _Src(), [], []

    def drop(self, decl, t16, key, value, src, reason):
        self.dropped.append((key, value, reason))

    def note(self, subject, eternal, built):
        self.notes.append((subject, eternal, built))


def _scalar(node, *path):
    return node.scalar(*path)


def test_curve_knots_read_times_and_values_and_fill_the_indices_left_out():
    assert F.curve_knots(TABLE) == [(0.0, 0.0), (0.25, 1.0), (1.0, 0.0)]


def test_fade_fractions_are_the_rise_to_the_peak_and_the_fall_from_it():
    assert F.fade_fractions([(0, 0), (0.25, 1), (1, 0)]) == (0.25, 0.75)
    assert F.fade_fractions([(0, 1), (1, 0)]) == (0.0, 1.0)             # a ramp down: fades over its whole life
    assert F.fade_fractions([(0, 0), (1, 1)]) == (1.0, 0.0)
    assert F.fade_fractions([(0, 1), (1, 1)]) == (0.0, 0.0)             # constant: no fade
    assert F.fade_fractions([(0, 0.8), (0.5, 1), (1, 0.6)]) == (0.0, 0.0)   # never below half the peak
    assert F.fade_fractions([]) == (0.0, 0.0)


def test_a_new_stage_is_rebuilt_block_by_block():
    ctx = _Ctx()
    stage = parse(STAGE).get("item[0]")
    out = F._rebuild_new(ctx, stage, "character/x/dust", "particle/character/x/dust")
    sp = out.get("systemProperties")
    assert sp.scalar("material") == '"effect/smoke/smo_thin_m"' and sp.scalar("totalParticles") == "6"
    # a variance runs both ways: 2 x (1 - 0.5) .. 2 x (1 + 0.5)
    assert sp.scalar("particleLife", "val0") == "1" and sp.scalar("particleLife", "val1") == "3"
    assert sp.scalar("textureFlipS") == '"PTEXTURE_FLIP_RANDOM"' and sp.get("textureFlipT") is None
    # the flipbook, field for field, with the rate's random range
    ta = out.get("texAnimation")
    assert ta.scalar("type") == '"PANIM_TYPE_CYLE_RATE"' and ta.scalar("numColumns") == "8" and ta.scalar("numRows") == "4"
    # a random modifier is a factor on the base: 18 x 8 .. 18 x 24
    assert ta.scalar("rate", "val0") == "144" and ta.scalar("rate", "val1") == "432" and ta.scalar("startFrame") == "-1"
    # size over life: the ramp's ends times the base, in units, with the variance
    s0 = out.find("size", "size", "size[0]")
    assert float(s0.scalar("val0")) == pytest.approx(2 * 0.5 * M, rel=1e-5)
    assert float(s0.scalar("val1")) == pytest.approx(2 * 3 * M, rel=1e-5)
    assert float(s0.scalar("variance")) == pytest.approx(0.25) and s0.scalar("calcType") == '"PARTICLE_CALC_PARAMETRIC_EVAL"'
    # colour: the gradient's first and last stop, the soft scale; the opacity's curve is the alpha parm's own table
    ca = out.get("colorAttributes")
    assert [ca.scalar("baseColor", f"baseColor[{i}]", "val0") for i in range(4)] == ["1", "0.5", "0.25", "0.4"]
    assert [ca.scalar("fadeColor", k) for k in "xyz"] == ["0.1", "0.2", "0.3"]
    a = ca.find("baseColor", "baseColor[3]")
    assert a.scalar("val1") == "0" and a.scalar("tableIdx") == "0" and a.scalar("calcType") == '"PARTICLE_CALC_CURVE_GENERIC"'
    # the gradient runs over the whole life: no fade in, the fade out its span (2016's silent 0.1 / 0.25 would draw
    # the last colour at the particle's birth)
    assert ca.scalar("fadeInFraction") == "0" and ca.scalar("fadeOutFraction") == "1"
    assert ca.scalar("fadeColor", "w") is None             # the alpha parm computes the opacity: w stays 2016's 0
    td = out.get("tableDecls")
    assert td.scalar("num") == "1" and td.scalar("item[0]") == '"effect/in_out/peak_quarter"'
    assert ca.scalar("softParticleAlphaScale") == "0.3"
    # rotation range, gravity alone as 2016's own key at half Eternal's value (2016 adds gravity x age^2), the CPU
    # shape of the GPU distribution, 2016's cone with the mean polar angle of Eternal's, and the speed
    # (Eternal's -360 .. 360 is two whole turns: every direction alike, written as one turn, R-FX9b)
    assert out.scalar("initialRotation", "initialAngle", "initialAngle[0]", "val0") == "0"
    assert out.scalar("initialRotation", "initialAngle", "initialAngle[0]", "val1") == "360"
    # the stage collides, so its flight is simulated: gravity is the simulation's whole acceleration, not 2016's key
    assert out.get("gravity") is None
    d = out.get("distribution")
    assert d.scalar("type") == '"PDIST_CYLINDER_SURFACE"'
    assert float(d.scalar("size", "size[0]", "val0")) == pytest.approx(0.5 * M, rel=1e-5)
    assert float(d.scalar("size", "size[2]", "val1")) == pytest.approx(1 * M, rel=1e-5)
    assert float(out.scalar("direction", "parms", "parms[0]")) == pytest.approx(MO.cone_angle((30, 30), (60, 60)), abs=1e-3)
    assert 60 < float(out.scalar("direction", "parms", "parms[0]")) < 70       # twice the mean polar angle, 33 degrees
    assert float(out.scalar("speed", "speed", "speed[0]", "val0")) == pytest.approx(3 * M, rel=1e-5)
    # what is not carried is named, and each approximation is said; a vortex grid without drag emits no command in
    # Eternal either. The hard collision is carried at Eternal's defaults (thickness 2 m, elasticity and restitution
    # 0.5, killed at rest under 0.02 m and 0.1407 m/s), in world axes
    m = PM.read(out)
    assert ctx.dropped == [] and m is not None and m.collides()
    assert m.accel[2] == pytest.approx(20 * M, rel=1e-5)        # Eternal's gravity is (0, 0, -gravity) and not (m.vortex_drag or m.noise_drag or m.wind_drag)
    assert m.collide_thickness == pytest.approx(2 * M, rel=1e-5) and m.collide_elasticity == 0.5 and m.collide_restitution == 0.5
    assert m.collide_penetration == pytest.approx(0.02 * M, rel=1e-4) and m.collide_speed == pytest.approx(0.1407 * M, rel=1e-4)
    assert out.get("isTransparencySorted") is None
    assert [n[2] for n in ctx.notes if n[1].endswith("not carried")] == [
        "collision with the scene's depth (drawn against the surfaces under and behind the emitter)"]
    said = next(n[2] for n in ctx.notes if n[1].endswith("Eternal's NEW-system values"))
    assert "colour gradient of 3 stops as its first and last colour" in said and "rotation speed not carried" in said
    assert "size" not in said                                    # the ramp is carried exactly
    # the opacity's curve is the alpha parm's own; under a gradient that keeps its alpha, 2016 draws it times the fade
    assert "opacity over life drawn times the colour gradient's fade" in said


def _stage(opacity_modifier: str, size_modifier: str = "", over: str = "") -> str:
    return """{
	item[0] = {
		newSystem = true;
		systemPropertiesNEW = {
			material = "m";
			lifeTime = {
				baseValue = 1;
			}
		}
		sizeNEW = {
			size = {
				baseValue = 2;
%s
			}
		}
		colorNEW = {
			opacity = {
				baseValue = 0.5;
%s
			}
%s
		}
	}
}""" % (size_modifier, opacity_modifier, over)


def _mod(cls: str, body: str) -> str:
    return """				modifiers = {
					num = 1;
					item[0] = {
						className = "%s";
						object = {
%s
						}
					}
				}""" % (cls, body)


def test_a_curve_over_life_is_the_parm_times_its_table_plus_the_offset():
    ctx = _Ctx()
    text = _stage(_mod("idParticleScalarModifierLinearRamp", "initialValue = 1;\nfinalValue = 0;"),
                  _mod("idParticleScalarModifierCurve", 'curve = "effect/in_out/peak_quarter";\noffset = 0.5;'),
                  """			overbright = {
				baseValue = 3;
""" + _mod("idParticleScalarModifierLinearRamp", "initialValue = 2;\nfinalValue = 0.5;") + """
			}""")
    out = F._rebuild_new(ctx, parse(text).get("item[0]"), "x", "particle/x")
    s0 = out.find("size", "size", "size[0]")
    # Eternal: size = base x (table(t) + offset); 2016: val0 x table(t) + val1
    assert float(s0.scalar("val0")) == pytest.approx(2 * M, rel=1e-5) and float(s0.scalar("val1")) == pytest.approx(2 * 0.5 * M, rel=1e-5)
    assert s0.scalar("tableIdx") == "0" and s0.scalar("calcType") == '"PARTICLE_CALC_CURVE_GENERIC"'
    a = out.find("colorAttributes", "baseColor", "baseColor[3]")
    assert a.scalar("val0") == "0.5" and a.scalar("val1") == "0" and a.scalar("calcType") == '"PARTICLE_CALC_PARAMETRIC_EVAL"'
    b = out.find("colorAttributes", "brightness")
    assert b.scalar("val0") == "6" and b.scalar("val1") == "1.5" and b.scalar("calcType") == '"PARTICLE_CALC_PARAMETRIC_EVAL"'
    assert out.find("colorAttributes").scalar("fadeOutFraction") is None
    assert out.get("tableDecls").scalar("item[0]") == '"effect/in_out/peak_quarter"'
    assert [n for n in ctx.notes if n[0] != "particle simulated motion"] == []


def test_a_curve_2016_cannot_compute_keeps_the_stated_approximation():
    # a curve over the cycle's age, and a curve whose table is not in the source
    ctx = _Ctx()
    text = _stage(_mod("idParticleScalarModifierCurve", 'curve = "effect/in_out/peak_quarter";\nfunctionOf = "FUNCTION_OF_CYCLE_AGE";'),
                  _mod("idParticleScalarModifierCurve", 'curve = "effect/not_there";'))
    out = F._rebuild_new(ctx, parse(text).get("item[0]"), "x", "particle/x")
    ca = out.find("colorAttributes")
    assert ca.find("baseColor", "baseColor[3]").scalar("calcType") is None and out.get("tableDecls") is None
    assert ca.scalar("fadeInFraction") == "0.25" and ca.scalar("fadeOutFraction") == "0.75"
    assert "opacity curve effect/in_out/peak_quarter as fade in 0.25 and fade out 0.75" in [n for n in ctx.notes if n[0] != "particle simulated motion"][0][2]
    s0 = out.find("size", "size", "size[0]")
    assert s0.scalar("calcType") is None and s0.scalar("tableIdx") is None


def test_a_stage_with_only_core_values_is_rebuilt_as_before():
    ctx = _Ctx()
    text = """{
	item[0] = {
		newSystem = true;
		systemPropertiesNEW = {
			material = "effect/spark/spark_dot_gpu";
			lifeTime = {
				baseValue = 1;
			}
			cpuSpawnRate = {
				baseValue = 10;
			}
			emissionTime = 0.5;
		}
		sizeNEW = {
			size = {
				baseValue = 0.1;
				modifiers = {
					num = 1;
					item[0] = {
						className = "idParticleScalarModifierVariance";
						object = {
							variance = 0.5;
						}
					}
				}
			}
		}
		velocitySphereNEW = {
			radius = {
				baseValue = 2;
			}
		}
	}
}"""
    out = F._rebuild_new(ctx, parse(text).get("item[0]"), "x", "particle/x")
    # RATE 10 a second over a 0.5 s cycle, endless, with 1 s lives: Eternal keeps 10 alive; 2016's cycle is the
    # life, so it spawns 10 a cycle spread over all of it
    assert out.scalar("systemProperties", "totalParticles") == "10"
    assert out.scalar("systemProperties", "spawnBunching") == "1"
    s0 = out.find("size", "size", "size[0]")
    # a size range per particle (2016's size parm would ramp val0 -> val1 over the life without the calc type)
    assert float(s0.scalar("val0")) == pytest.approx(0.05 * M, rel=1e-5) and float(s0.scalar("val1")) == pytest.approx(0.15 * M, rel=1e-5)
    assert s0.scalar("calcType") == '"PARTICLE_CALC_GENERIC"'
    # a velocity inside a sphere is Snapmap+'s launch ball (a random direction, radius x sqrt(u), as Eternal's)
    assert out.get("direction") is None and out.get("speed") is None
    assert PM.read(out).launch == pytest.approx(2 * M, rel=1e-5)
    assert out.get("texAnimation") is None and out.get("colorAttributes") is None
    assert ctx.dropped == [] and [n for n in ctx.notes if n[0] != "particle simulated motion"] == []


def _spawn(sp_text):
    text = "{ item[0] = { newSystem = true; systemPropertiesNEW = { material = \"effect/x\"; %s } } }" % sp_text
    return F._rebuild_new(_Ctx(), parse(text).get("item[0]"), "x", "particle/x").get("systemProperties")


def test_a_new_stage_spawns_at_eternals_rate_in_2016s_cycle():
    # AMOUNT: 1,600 over 0.1 s, lives 0.4 x (1 +- 2) = -0.4 to 1.2 s: the quarter whose life is not above zero is
    # not spawned (Eternal ends it after one frame); the window is a share of the longest life (2016's bunch time)
    sp = _spawn('spawnMode = "PSPAWN_MODE_AMOUNT"; cpuSpawnRate = { baseValue = 1600; } emissionTime = 0.1; '
                'lifeTime = { baseValue = 0.4; modifiers = { num = 1; item[0] = { className = '
                '"idParticleScalarModifierVariance"; object = { variance = 2; } } } } cycles = 1;')
    assert sp.scalar("totalParticles") == "1200" and float(sp.scalar("spawnBunching")) == pytest.approx(0.1 / 1.2, abs=1e-5)
    assert sp.scalar("particleLife", "val0") == "0" and float(sp.scalar("particleLife", "val1")) == pytest.approx(1.2)
    # RATE 50 a second, endless, lives up to 2.21 s: 110 a 2016 cycle, spread over it
    sp = _spawn('cpuSpawnRate = { baseValue = 50; } lifeTime = { baseValue = 1.7; modifiers = { num = 1; item[0] = '
                '{ className = "idParticleScalarModifierVariance"; object = { variance = 0.3; } } } }')
    assert sp.scalar("totalParticles") == "110" and sp.scalar("spawnBunching") == "1" and sp.get("deadTime") is None
    # RATE with a cycle longer than the life: one Eternal cycle a 2016 cycle, the rest of it dead time
    sp = _spawn('cpuSpawnRate = { baseValue = 20; } emissionTime = 0.5; deadTime = { baseValue = 1.5; } '
                'lifeTime = { baseValue = 0.5; }')
    assert sp.scalar("totalParticles") == "10" and float(sp.scalar("spawnBunching")) == pytest.approx(1.0)
    assert float(sp.scalar("deadTime", "val0")) == pytest.approx(1.5)


EMBERS = """{
	item[0] = {
		newSystem = true;
		systemPropertiesNEW = {
			material = "effect/debris/ash_clump";
			lifeTime = {
				baseValue = 0.4;
			}
			cycles = 1;
			spawnMode = "PSPAWN_MODE_AMOUNT";
			cpuSpawnRate = {
				baseValue = 100;
			}
			emissionTime = 0.1;
			alignment = "PALIGN_TYPE_VELOCITY_STRETCH";
			emissive = 5;
		}
		renderingNEW = {
			mode = "PRENDER_MODE_UNLIT";
		}
		velocityConeNEW = {
			pitchAngle = {
				baseValue = 40;
			}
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
					num = 2;
					item[0] = {
						color = {
							g = 0.25;
							b = 0.125;
						}
					}
					item[1] = {
						color = {
							g = 0.5;
							b = 0.125;
							a = 0;
						}
						time = 1;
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
				modifiers = {
					num = 1;
					item[0] = {
						className = "idParticleScalarModifierLinearRamp";
						object = {
							initialValue = 1;
							finalValue = 0;
						}
					}
				}
			}
			stretch = {
				baseValue = 0.01;
			}
		}
	}
}"""


def test_an_idcolor_is_srgb_in_eternals_text_and_linear_in_the_game():
    # Eternal's idColor reader: the exact sRGB decode, clamped to 0..1; alpha and other types untouched
    assert F.idcolor_linear(0.352941006) == pytest.approx(0.10224, abs=1e-5)
    assert F.idcolor_linear(0.04) == pytest.approx(0.04 / 12.92) and F.idcolor_linear(1.5) == 1.0 and F.idcolor_linear(-1) == 0.0
    st = parse("{ colorAttributes = { color = { initialColor = { g = 0.352941006; b = 0.254902005; a = 0.5; } } "
               "fadeColor = { r = 1; g = 0.349020004; } } rendering = { explosionGradient2 = { r = 1; g = 0.349; } } "
               "colorNEW = { initialColor = { x = 0.5; } color = { gradient = { num = 1; item[0] = { color = { g = 0.5; } } } } } }")
    assert F.linear_idcolors(st) == 4                    # initialColor, fadeColor, explosionGradient2, the stop
    init = st.find("colorAttributes", "color", "initialColor")
    assert float(init.scalar("g")) == pytest.approx(0.102242, abs=1e-6) and init.scalar("a") == "0.5"
    assert float(st.scalar("rendering", "explosionGradient2", "g")) == pytest.approx(0.099887, abs=1e-6)
    assert st.scalar("colorNEW", "initialColor", "x") == "0.5"          # an idVec4 (the old initial colour): as written
    assert float(st.find("colorNEW", "color", "gradient", "item[0]", "color").scalar("g")) == pytest.approx(0.214041, abs=1e-6)


def test_a_velocity_stretched_stage_has_a_length_and_keeps_its_overbright_as_a_number():
    st = parse(EMBERS).get("item[0]")
    ctx, carry = _Ctx(), {}
    out = F._rebuild_new(ctx, st, "embers", "particle/embers", carry)
    # an aimed quad as long as size x stretch x the mean spawn speed x 50 (Eternal's velocity command), in units:
    # 2016's segmentLength is 0 unless written, and an aimed quad without it has no area
    o = out.get("orientation")
    assert o.scalar("type") == '"POR_AIMED"'
    # the speed runs 4 x (1 +- 2) = -4 .. 12 m/s: its mean size is (16 + 144) / 32 = 5 m/s
    assert float(o.scalar("segmentLength")) == pytest.approx(0.02 * 0.01 * 5 * 50 * M, rel=1e-5)
    # 2016 multiplies the direction's x, y and z by speed[0], [1] and [2]: the mean size on all three, and the
    # speed per particle as Snapmap+'s launch speed factor, -4 / 5 .. 12 / 5
    for i in range(3):
        sp = out.find("speed", "speed", "speed[%d]" % i)
        assert float(sp.scalar("val0")) == float(sp.scalar("val1")) == pytest.approx(5 * M, rel=1e-5) and sp.scalar("calcType") is None
    # each particle's length follows its own speed: the stretch as 1 / the mean speed
    mo = PM.read(out)
    assert (mo.launch_lo, mo.launch_hi) == pytest.approx((-0.8, 2.4)) and mo.stretch == pytest.approx(1 / (5 * M), rel=1e-4)
    asp = out.find("size", "aspectRatio")                 # the length follows the size's ramp over life
    assert asp.scalar("val0") == "1" and asp.scalar("val1") == "0" and asp.scalar("calcType") == '"PARTICLE_CALC_PARAMETRIC_EVAL"'
    # overbright comes back as a number for the program's multiplier; 2016's brightness (clamped into a byte) is not written
    ca = out.get("colorAttributes")
    assert carry == {"overbright": 5.0} and ca.get("brightness") is None
    shading = {"mode": 0, "emissive_mult": 1.0, "lit_scale": 1.0, "notes": []}
    F._overbright(shading, carry["overbright"])
    assert shading["emissive_mult"] == 5.0
    # the last stop with idColor's defaults (red 1 where the text leaves it out), its alpha as w; the gradient's span
    # as the fade out, no fade in
    assert [ca.scalar("fadeColor", k) for k in "xyzw"] == ["1", "0.5", "0.125", "0"]
    assert ca.scalar("fadeInFraction") == "0" and ca.scalar("fadeOutFraction") == "1"
    # 2016's own program (no carry): the brightness parm as before
    out2 = F._rebuild_new(_Ctx(), parse(EMBERS).get("item[0]"), "embers", "particle/embers")
    assert out2.scalar("colorAttributes", "brightness", "val0") == "5"


def test_an_overbright_ramp_past_one_keeps_its_shape_and_gives_its_peak_to_the_program():
    text = EMBERS.replace("""			overbright = {
				baseValue = 5;
			}""", """			overbright = {
				baseValue = 5;
				modifiers = {
					num = 1;
					item[0] = {
						className = "idParticleScalarModifierLinearRamp";
						object = {
							initialValue = 2;
							finalValue = 0;
						}
					}
				}
			}""")
    assert text != EMBERS
    carry = {}
    out = F._rebuild_new(_Ctx(), parse(text).get("item[0]"), "embers", "particle/embers", carry)
    b = out.find("colorAttributes", "brightness")
    assert carry == {"overbright": 10.0}                  # 5 x the ramp's peak 2
    assert b.scalar("val0") == "1" and b.scalar("val1") == "0" and b.scalar("calcType") == '"PARTICLE_CALC_PARAMETRIC_EVAL"'
