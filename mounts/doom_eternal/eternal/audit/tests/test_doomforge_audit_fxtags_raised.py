"""mounts.doom_eternal.eternal.audit.fxtags.raised: a row that stops a condition does not raise it (the fx tag gate checks an
item on an owner only where something can start it)."""
from __future__ import annotations

from mounts.doom_eternal.eternal.audit import fxtags


def test_living_gore_graph_is_bound_to_the_actor_even_in_a_pack_of_cut_models():
    from mounts.doom_eternal.eternal.audit.core import DictMod

    mod = DictMod({
        ("entitydef", "actor"): '''{ edit = {
            renderModelInfo = { model = "intact"; }
            goreComponent = { goreGraph = "living"; }
        } }''',
        ("goregraph", "living"): '{ edit = { fxDecl = "blood"; } }',
        ("fx", "blood"): "{}",
        ("md6def", "intact"): "{}",
        ("md6def", "other/gore/horizontal"): "{}",
    })
    assert fxtags.owners(mod)["blood"] == [
        {"kind": "gore", "decl": "goregraph living", "md6": "intact"}]


def test_later_weapon_prop_cannot_hide_or_supply_an_info_socket():
    tags = fxtags.info_tags('''{
        props {
            prop "_info" { tag "fire" { parent "hand" } }
            prop "held" {
                tag "fire" { parent "barrel" }
                tag "other" { parent "barrel" }
            }
        }
    }''')
    assert set(tags) == {"fire"}
    assert tags["fire"]["parent"] == "hand"


MD6 = """{
	events {
		anim "md6/k/a.md6anim" {
			event "ae_startFX" {
				frame 10
				row 0
				fxCondition_t FX_CINEMATIC_MP_1
			}
			event "ae_stopFX" {
				frame 5
				row 1
				locked 0
				fxCondition_t FX_CINEMATIC_5
			}
			event "ae_stopFX_Networked" {
				frame 6
				row 2
				fxCondition_t FX_CINEMATIC_6
			}
		}
	}
}
"""


def test_a_stop_row_raises_nothing_and_a_start_row_does():
    assert fxtags.raised(MD6) == {"FX_CINEMATIC_MP_1"}


def test_first_and_third_person_weapon_effects_use_their_own_models():
    from mounts.doom_eternal.eternal.audit.core import DictMod

    weapon = """{ edit = { handsModelMD6 = "view.md6"; thirdPersonMD6 = "world.md6";
                 weaponFX = "flash"; thirdPersonWeaponFX = "world_flash"; } }"""
    rows = fxtags.owners(DictMod({("weapon", "test"): weapon, ("fx", "flash"): "{}",
                                  ("fx", "world_flash"): "{}"}, "test"))
    assert [owner["md6"] for owner in rows["flash"]] == ["view.md6"]
    assert [owner["md6"] for owner in rows["world_flash"]] == ["world.md6"]
