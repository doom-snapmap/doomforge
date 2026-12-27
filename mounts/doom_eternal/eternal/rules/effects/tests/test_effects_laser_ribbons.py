"""A ribbon Eternal's laser targeter draws is redrawn every think; DOOM 2016 releases the drawn instance each think and
keeps its nodes for the decl's duration, so the converter writes 2016's redrawn-beam duration for it
(fxbuild.laser_ribbons, doomforge.doom2016.effects.ribbons)."""

from __future__ import annotations

from mounts.sdk.core.decl.decltext import parse
from mounts.sdk.doom2016.effects.ribbons import REDRAWN_RIBBON_DURATION_MS
from mounts.doom_eternal.eternal.rules.effects import fxbuild as F

# The shape of an Eternal laser targeter decl (aicomponent_lasertargeter), trimmed to the fields the rule reads.
TARGETER = """
{
	edit = {
		laserPinpoint_ribbonDecl = "ai/demo/pinpoint";
		laserCollections = {
			num = 2;
			item[0] = {
				collectionName = "aiming";
				lasers = {
					num = 2;
					item[0] = { tagName = "laser_a"; }
					item[1] = { tagName = "laser_b"; startDelay = { value = 0.1; } }
				}
			}
			item[1] = {
				collectionName = "beam";
				lasers = {
					num = 1;
					item[0] = { tagName = "muzzle"; ribbonDecl = "ai/demo/beam"; fxEmitter = "ai/demo/impact"; }
				}
			}
		}
	}
}
"""


def test_the_pinpoint_ribbon_and_each_lasers_own_ribbon_are_drawn_by_the_targeter():
    edit = parse(TARGETER).get("edit")
    assert F.laser_ribbons(edit) == {"ai/demo/pinpoint", "ai/demo/beam"}


def test_no_targeter_draws_no_ribbon():
    assert F.laser_ribbons(None) == set()
    assert F.laser_ribbons(parse("{ edit = { } }").get("edit")) == set()


def test_a_redrawn_ribbon_lives_as_2016s_own_laser_ribbon():
    # ribbon/revenant/laser1, the stock laser targeter's ribbon, is written duration = 1
    assert REDRAWN_RIBBON_DURATION_MS == 1
