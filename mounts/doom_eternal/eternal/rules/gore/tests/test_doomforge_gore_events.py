"""mounts.doom_eternal.eternal.rules.gore: the wounds a clip opens by name (event wounds) and the graph of a body a kill plays in
the demon's place, on synthetic Eternal data; and, where the installed game and the first demon's sources are
present, the generator's output for them."""
from __future__ import annotations

import pytest

from mounts.sdk.core.decl import decltext as T
from mounts.sdk.core.decl.decltext import write
from mounts.doom_eternal.eternal.rules.gore import expected as X
from mounts.doom_eternal.eternal.rules.gore import graph as G

MD6 = """{
	events {
		anim "md6/k/kill_a_demon.md6anim" {
			event "ae_startFX" {
				frame 44.0
				row 0
				fxCondition_t FX_CINEMATIC_MP_7
			}
			event "ae_goreEnableByName" {
				frame 45.2194
				row 2
				locked 0
				string "stab"
			}
		}
		anim "md6/k/kill_b_demon.md6anim" {
			event "ae_goreEnableByName" {
				frame 10.25
				row 1
				string "chop"
			}
			event "ae_goreEnableByName" {
				frame 20.0
				row 2
				string "arm_chunk"
			}
		}
	}
}
"""
NON_DAMAGE = '{ edit = { woundFlags = "WOUND_FLAGS_ENABLE WOUND_FLAGS_NON_DAMAGE_TRIGGERED"; } }'
NO_FLAGS = """{ edit = { visuals = { goreSpray = { sprayFX = "FX_GORE_SPRAY_1"; tagJoint = "fx_head"; }
    bloodPool = { tagJoint = "fx_head"; } } } }"""
DAMAGE = """{ edit = { woundFlags = "WOUND_FLAGS_ALLOW_WHEN_ALIVE"; damageRequirements = { woundHitGroup = "arm";
    damageRange = { minRange = 690; } } } }"""
SPRAY_ONLY = '{ edit = { woundFlags = "WOUND_FLAGS_NON_DAMAGE_TRIGGERED WOUND_FLAGS_FORCE_DEATH"; } }'
BY_DEFAULT = '{ edit = { woundFlags = "WOUND_FLAGS_ENABLED_BY_DEFAULT WOUND_FLAGS_NON_DAMAGE_TRIGGERED"; } }'


def _trees():
    return {"stab": T.parse(NON_DAMAGE), "chop": T.parse(NO_FLAGS), "arm_chunk": T.parse(DAMAGE),
            "blade_spray": T.parse(SPRAY_ONLY), "bogus": T.parse(BY_DEFAULT)}


def test_event_names_are_read_per_clip_with_their_frames():
    named = G.event_names(MD6)
    assert named == {"stab": [{"clip": "md6/k/kill_a_demon.md6anim", "frame": 45.2194}],
                     "chop": [{"clip": "md6/k/kill_b_demon.md6anim", "frame": 10.25}],
                     "arm_chunk": [{"clip": "md6/k/kill_b_demon.md6anim", "frame": 20.0}]}


def test_a_wound_with_no_damage_route_that_an_event_names_is_an_event_wound():
    trees = _trees()
    assert G.is_event_wound(trees["stab"]) and G.is_event_wound(trees["chop"])
    assert not G.is_event_wound(trees["arm_chunk"]) and not G.is_event_wound(trees["bogus"])
    named = G.event_names(MD6)
    # a damage wound an event also opens stays a damage wound; a non-damage wound no event names stays unreachable
    assert G.event_wounds(["stab", "chop", "arm_chunk", "blade_spray", "bogus"], trees, named) == ["stab", "chop"]


def test_an_event_wound_has_no_damage_route_and_keeps_the_spray_rule():
    rows = []
    root = G.convert_event_wound("chop", _trees()["chop"], conditions={"FX_GORE_SPRAY_1"}, rows=rows)
    text = write(root)
    assert 'woundFlags = "WOUND_FLAGS_NON_DAMAGE_TRIGGERED";' in text
    assert 'sprayFX = "FX_GORE_SPRAY_1";' in text and 'tagJoint = "fx_head";' in text
    assert "damageGroups" not in text and "clippingSpheres" not in text and "hitTestGroup" not in text
    assert [r["dropped"] for r in rows] == ["visuals.bloodPool"]
    alive = G.convert_event_wound("x", T.parse('{ edit = { woundFlags = "WOUND_FLAGS_ALLOW_WHEN_ALIVE '
                                                'WOUND_FLAGS_NON_DAMAGE_TRIGGERED"; } }'), conditions=set(), rows=[])
    assert 'woundFlags = "WOUND_FLAGS_ALLOW_WHEN_ALIVE WOUND_FLAGS_NON_DAMAGE_TRIGGERED";' in write(alive)


def test_event_nodes_are_named_as_the_events_name_them_in_their_own_subgraph():
    trees = _trees()
    region, event_sub = G.region_subgraphs([], trees, lambda l: "mods/x/wounds/d/" + l, ["stab", "chop"])
    assert region == [] and len(event_sub) == 1
    text = write(T.Node("", children=event_sub))
    assert 'name = "event_group";' in text
    assert 'name = "chop";' in text and 'areaWoundDecl = "mods/x/wounds/d/chop";' in text
    assert 'name = "stab";' in text and 'areaWoundDecl = "mods/x/wounds/d/stab";' in text


def test_the_expected_table_says_an_event_wound_opens_by_event():
    rows = X.event_rows("ai/demon", ["stab"], G.event_names(MD6), "wounds/demon/")
    assert rows == [{"wound": "stab", "graph": "ai/demon", "decl": "wounds/demon/stab", "opened_by": "event",
                     "events": [{"clip": "md6/k/kill_a_demon.md6anim", "frame": 45.2194}]}]


# ---------------------------------------------------------------- the generator output (the first demon)
from mounts.doom_eternal.eternal.rules.gore.tests.test_doomforge_gore import generated  # noqa: E402,F401  (module fixture)


def test_the_kill_wounds_are_nodes_of_the_demons_graph_and_of_the_bodys_graph(generated):
    decls, report = generated
    gore = report["gore"]
    main = (decls / "goregraph/ai/tyrant.decl").read_text()
    for leaf in ("gk_head_stab", "gk_eye_stab", "bsk_face_punch"):
        assert f'name = "{leaf}";' in main
        w = (decls / f"gorewounds/wounds/tyrant/{leaf}.decl").read_text()
        assert "WOUND_FLAGS_NON_DAMAGE_TRIGGERED" in w and "damageGroups" not in w and "clippingSpheres" not in w
    body = (decls / "goregraph/ai/tyrant_cs_horizontal.decl").read_text()
    for leaf in ("gk_flesh_leg_chop", "gk_front_head", "cr_front_head", "bsk_final_punch", "leg_upper_chunk_left",
                 "upper_leg_armor_right", "head_severed"):
        assert f'name = "{leaf}";' in body
    assert "genericFullBodyGibNames" not in body and "gk_head_stab" not in body
    ent = (decls / "entitydef/characters/monsters/tyrant/gore/chainsaw/tyrant_cstorsohorizontal.decl").read_text()
    assert 'class = "idGoreEntity";' in ent and 'goreGraph = "mods/{{salt}}/ai/tyrant_cs_horizontal";' in ent
    assert 'articulatedFigure = "mods/{{salt}}/characters/monsters/tyrant_cstorsohorizontal";' in ent
    sync = (decls / "entitydef/syncmelee/tyrant.decl").read_text()
    assert 'entityDef = "mods/{{salt}}/characters/monsters/tyrant/gore/chainsaw/tyrant_cstorsohorizontal";' in sync
    assert len(gore["helpers"]) == 1 and sorted(gore["event_wounds"]) == sorted(
        ["bsk_face_punch", "bsk_final_punch", "cr_front", "cr_front_head", "cr_front_torso", "gk_eye_stab",
         "gk_flesh_leg_chop", "gk_front_head", "gk_head_stab"])
    assert {r["wound"] for r in gore["expected"]["event_wounds"]} >= {"gk_head_stab", "gk_flesh_leg_chop"}


def test_a_disabled_kit_hides_a_mesh_only_where_the_md6def_has_a_gore_kit_of_its_name():
    """R-GV1: Eternal hides a disableMeskKits name through the model's Gore kit of that name; a name the md6Def's Gore
    block lacks hides nothing on that model."""
    from mounts.sdk.core.decl.decltext import parse
    from mounts.doom_eternal.eternal.rules.gore import graph as GG

    tree = parse('{ edit = { visuals = { disableMeskKits = { num = 2; item[0] = "plate"; item[1] = "cables"; } } } }')
    md6 = 'meshKits {\n\tGore 1 {\n\t\t"plate" = "plate$0 plate$1"\n\t}\n}'
    assert GG.disabled_kits(tree, md6) == ["plate"]
    assert GG.disabled_kits(tree, "") == []
    assert GG.disabled_kits(tree, md6 + "\nmeshKits {\n}") == []


def test_container_wounds_resolve_bare_and_cross_folder_declarations():
    class Sources:
        def names(self, kind, folder):
            assert kind == "gorewounds" and folder == "carcass/"
            return ["carcass/chest", "carcass/armor", "carcass/face"]

    container = T.parse('{ edit = { wounds = { num = 3; item[0] = "carcass/chest"; '
                      'item[1] = "gk_neck_stab"; item[2] = "variant/armor"; } } }')
    assert G.wound_sources(Sources(), container) == {
        "chest": "carcass/chest", "gk_neck_stab": "gk_neck_stab", "armor": "variant/armor",
        "carcass/armor": "carcass/armor", "face": "carcass/face",
    }
    bare = T.parse('{ edit = { wounds = { num = 1; item[0] = "shoulder_armor"; } } }')
    assert G.wound_sources(Sources(), bare) == {"shoulder_armor": "shoulder_armor"}


def test_a_model_variant_inherits_its_mesh_and_untouched_wound_indices():
    from mounts.doom_eternal.eternal.read.gore import EternalGore, strings

    class Sources(EternalGore):
        def __init__(self, decls):
            self.decls = decls

        def decl(self, kind, name):
            return T.parse(self.decls[name])

        def has_decl(self, kind, name):
            return name in self.decls

    base = '{ edit = { model = "base.md6"; wounds = { num = 4; item[0] = "a"; item[1] = "b"; item[2] = "c"; item[3] = "d"; } } }'
    partial = '{ inherit = "base"; edit = { wounds = { item[0] = "red_a"; item[1] = "red_b"; } } }'
    child = '{ inherit = "partial"; edit = { wounds = { num = 2; item[1] = "new_b"; } } }'
    g = Sources({"base": base, "partial": partial, "child": child})
    red = g.model_container("partial")
    assert red.scalar("edit", "model") == '"base.md6"'
    assert strings(red.find("edit", "wounds")) == ["red_a", "red_b", "c", "d"]
    assert strings(g.model_container("child").find("edit", "wounds")) == ["red_a", "new_b"]
