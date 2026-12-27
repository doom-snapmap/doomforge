"""mounts.doom_eternal.eternal.rules.sync and the player-clip carry: the glory-kill and stagger rules on synthetic Eternal data,
and (where the installed game and a demon's extracted sources are present) the carried player clips checked
numerically against Eternal's."""
from __future__ import annotations

import json
import math

import pytest

from mounts.sdk.core.decl.decltext import Node, parse, write
from mounts.doom_eternal.eternal.rules.sync import entity as SE
from mounts.doom_eternal.eternal.rules.sync import interactions as SI
from mounts.doom_eternal.eternal.rules.sync import plan as SP
from mounts.doom_eternal.eternal.rules.sync import stagger as SS
from mounts.doom_eternal.eternal.rules.sync import web as SW
from mounts.sdk.doom2016.units import UNITS_PER_METRE

GRAPH = """{
	edit = {
		subGraphs = { num = 1; item[0] = { className = "idDeclAIDamageStateSubGraph"; object = { name = "default";
			nodes = { num = 2;
				item[0] = { className = "idDeclAIDamageStateNode"; object = { name = "falter";
					actions = { num = 1; item[0] = { className = "idAIDamageState_StateAction_Pain";
						object = { reaction = "PAIN_FALTER"; } } } } }
				item[1] = { className = "idDeclAIDamageStateNode"; object = { name = "stagger_vuln";
					actions = { num = 2;
						item[0] = { className = "idAIDamageState_StateAction_Pain";
							object = { reaction = "PAIN_STAGGER_VULNERABLE"; onRecovery_healthFraction = 0.5; } }
						item[1] = { className = "idAIDamageState_StateAction_Buckets";
							object = { executeOnExit = true; painType = "PAIN_STAGGER_VULNERABLE"; clearThisBucket = true;
								clearAllBuckets = true; } } }
					minReEnterSeconds = { value = 10; } } } } } } }
		links = { num = 1; item[0] = { className = "idDeclAIDamageStateLink"; object = {
			name = "pass_To_stagger_vuln"; startNode = "pass"; endNode = "stagger_vuln";
			conditions = { num = 1; item[0] = { className = "idAIDamageState_LinkCondition_SDPS"; object = {
				entries = { num = 2;
					item[0] = { bucketType = "PAIN_STAGGER_VULNERABLE"; prerequisiteHealthFraction = 0.0500000007; }
					item[1] = { damageCollections = { num = 1; item[0] = "cheat_stagger"; }
						bucketType = "PAIN_STAGGER_VULNERABLE"; } } } } } } } }
	}
}"""


def test_weapon_only_stagger_is_not_a_default_health_threshold():
    filtered = GRAPH.replace("prerequisiteHealthFraction", 'damageDecls = { num = 1; item[0] = "only"; } '
                             'prerequisiteHealthFraction')
    assert "prerequisiteHealthFraction" not in SS.rule(parse(filtered))
    empty = filtered.replace('num = 1; item[0] = "only";', 'num = 0;')
    assert SS.rule(parse(empty))["prerequisiteHealthFraction"] == SS.rule(parse(GRAPH))["prerequisiteHealthFraction"]


def test_stagger_row_from_the_damage_state_graph():
    r = SS.rule(parse(GRAPH))
    assert r["reaction"] == "PAIN_STAGGER_VULNERABLE" and r["node"] == "stagger_vuln"
    assert float(r["prerequisiteHealthFraction"]) == pytest.approx(0.05)
    assert r["minRetriggerTime_ms"] == 10000 and r["onRecovery_healthFraction"] == "0.5"
    assert r["clearThisBucket"] and r["clearAllBuckets"] and r["link"] == "pass_To_stagger_vuln"
    row = write(Node("", children=[SS.threat_row(r)]))
    for line in ("prerequisiteHealthFraction = 0.05;", "value = 10000;", 'reaction = "PAIN_STAGGER_VULNERABLE";',
                 "onRecovery_healthFraction = 0.5;", "clearThisBucket = true;", "clearAllBuckets = true;"):
        assert line in row
    assert SS.rule(parse("{ edit = { subGraphs = { num = 0; } } }")) is None


DECLS = {
    ("syncinteractions", "syncdeath/base_kill"): """{ edit = {
        syncInputs = { ptr = { ptr[0] = "INPUT_ATTACK2"; } }
        syncFilter = "SYNCFILTER_STAGGER_STATE_1 SYNCFILTER_DEATH_FROM_ABOVE";
        syncStats = { num = 2; item[0] = "STAT_GLORY_KILL_DFA"; item[1] = "STAT_NOT_IN_2016_X"; }
        animations = { anims = { num = 1; item[0] = { subwebName = "killedByPlayer"; stateName = "kill_a"; } } }
        validation = { maxRadiusXY = 5; minRadiusZ = 0.5; yawDeltaMax = 45; totalDistanceError = 2; }
        playerRequirements = { damageGroupNames = { num = 2; item[0] = "chest"; item[1] = "neck"; }
            requiredNonEquipt = { num = 2; item[0] = "weapon/player/chainsaw"; item[1] = "weapon/player/coop/loadout/chainsaw_mp_base"; }
            requiredNotInUse = { num = 1; item[0] = "berzerkattack/base"; } } } }""",
    ("syncinteractions", "syncdeath/demon/kill_a"): """{ inherit = "syncdeath/base_kill"; edit = {
        validation = { maxRadiusXY = 6; }
        playerRequirements = { damageGroupNames = { num = 0; } } } }""",
    ("syncinteractions", "syncdeath/demon/berserk_a"): """{ inherit = "syncdeath/base_kill"; edit = {
        syncInputs = { ptr = { ptr[1] = "INPUT_ATTACK1"; } }
        syncFilter = "SYNCFILTER_DEATH_FROM_ABOVE";
        requiresAmmo = { ammoType = "ammo/player/fists_berserk"; }
        playerRequirements = { requiredBerserk = true; } } }""",
    ("syncinteractions", "syncdeath/demon/crucible_a"): """{ inherit = "syncdeath/base_kill"; edit = {
        playerRequirements = { requiredCrucible = true; } } }""",
    ("syncinteractions", "syncdeath/demon/cut_a"): """{ edit = {
        syncInputs = { ptr = { ptr[0] = "INPUT_ATTACK1"; ptr[1] = "INPUT_QUICK_CHAINSAW"; } }
        syncFilter = "SYNCFILTER_STAGGER_STATE_1";
        animations = { anims = { num = 1; item[0] = { subwebName = "killedByPlayer_chainsaw"; stateName = "cut_a"; } } }
        playerRequirements = { requiredEquipt = "weapon/player/chainsaw"; } } }""",
}
STOCK = {"weapon/zion/player/sp/chainsaw", "weapon/player/coop/loadout/chainsaw_mp_base", "berzerkattack/base",
         "ammo/zion/player/sp/fists_berserk", "weapon/zion/player/sp/fists"}
CONSTANTS = {"INPUT_ATTACK1", "INPUT_ATTACK2", "STAT_GLORY_KILL_DFA"}
LENGTHS = {"validation.maxRadiusXY", "validation.minRadiusZ", "validation.totalDistanceError"}


def _rules(reaction="PAIN_STAGGER_VULNERABLE"):
    return SI.Rules(stagger_reaction=reaction, is_length=lambda p: p in LENGTHS, has_2016=lambda n: n in STOCK,
                    corpus_has=lambda p: not p.endswith("requiredCrucible"), constant=lambda n: n in CONSTANTS)


def _resolved(name):
    return SP.resolved(lambda t, n: DECLS.get((t, n)), "syncinteractions", name)


def test_inheritance_resolves_and_a_sized_list_ends():
    tree = _resolved("syncdeath/demon/kill_a")
    assert tree.get("inherit") is None
    assert tree.scalar("edit", "validation", "maxRadiusXY") == "6"
    assert tree.scalar("edit", "validation", "yawDeltaMax") == "45"
    assert tree.find("edit", "playerRequirements", "damageGroupNames").get("item[0]") is None


def test_interaction_units_filter_requirements_and_stats():
    [w], why = SI.translate(_resolved("syncdeath/demon/kill_a"), _rules())
    assert why is None
    e = w.root.get("edit")
    assert float(e.scalar("validation", "maxRadiusXY")) == pytest.approx(6 * UNITS_PER_METRE)
    assert float(e.scalar("validation", "minRadiusZ")) == pytest.approx(0.5 * UNITS_PER_METRE)
    assert float(e.scalar("validation", "totalDistanceError")) == pytest.approx(2 * UNITS_PER_METRE)
    assert e.scalar("validation", "yawDeltaMax") == "45"                     # an angle carries
    assert e.scalar("syncFilter") == '"SYNCFILTER_STAGGER_STATE_1 SYNCFILTER_STAGGER_STATE_2 SYNCFILTER_DEATH_FROM_ABOVE"'
    non = [c.value for c in SP.items(e.find("playerRequirements", "requiredNonEquipt"))]
    assert non == ['"weapon/zion/player/sp/chainsaw"', '"weapon/player/coop/loadout/chainsaw_mp_base"']
    assert [c.value for c in SP.items(e.find("playerRequirements", "requiredNotInUse"))] == ['"berzerkattack/base"']
    assert [c.value for c in SP.items(e.get("syncStats"))] == ['"STAT_GLORY_KILL_DFA"']
    # a demon whose own stagger is PAIN_STAGGER gets STATE_1
    [w1], _ = SI.translate(_resolved("syncdeath/demon/kill_a"), _rules("PAIN_STAGGER"))
    assert "SYNCFILTER_STAGGER_STATE_1" in w1.root.scalar("edit", "syncFilter")


def test_berserk_takes_the_stock_fists_and_ammo():
    [w], why = SI.translate(_resolved("syncdeath/demon/berserk_a"), _rules())
    e = w.root.get("edit")
    assert e.scalar("playerRequirements", "requiredEquipt") == '"weapon/zion/player/sp/fists"'
    assert e.scalar("requiresAmmo", "ammoType") == '"ammo/zion/player/sp/fists_berserk"'
    assert [c.value for c in e.find("syncInputs", "ptr").children] == ['"INPUT_ATTACK2"', '"INPUT_ATTACK1"']
    assert e.scalar("syncFilter") == '"SYNCFILTER_DEATH_FROM_ABOVE"'


def test_crucible_requirement_is_not_expressible():
    written, why = SI.translate(_resolved("syncdeath/demon/crucible_a"), _rules())
    assert written == [] and "requiredCrucible" in why


def test_chainsaw_kill_is_written_twice_without_stagger_taking_2016s_chainsaw_inputs():
    written, why = SI.translate(_resolved("syncdeath/demon/cut_a"), _rules())
    assert why is None and [w.suffix for w in written] == ["", "_coop"]
    a, b = (w.root.get("edit") for w in written)
    assert a.scalar("playerRequirements", "requiredEquipt") == '"weapon/zion/player/sp/chainsaw"'
    assert b.scalar("playerRequirements", "requiredEquipt") == '"weapon/player/coop/loadout/chainsaw_mp_base"'
    assert a.scalar("syncFilter") == '""' and b.scalar("syncFilter") == '""'
    assert a.scalar("defaultSyncPriority") is None and b.scalar("defaultSyncPriority") == "1"
    # Eternal's quick-chainsaw button is 2016's melee input: every stock chainsaw kill takes ATTACK1 and ATTACK2
    for e in (a, b):
        assert [c.value for c in e.find("syncInputs", "ptr").children] == ['"INPUT_ATTACK1"', '"INPUT_ATTACK2"']
    assert ("edit.syncInputs.ptr.ptr[1]", '"INPUT_ATTACK2"', '"INPUT_QUICK_CHAINSAW"', "input -> 2016's") \
        in written[0].rows


def test_an_input_2016_lacks_is_mapped_once_or_dropped():
    tree = parse("""{ edit = { syncInputs = { ptr = { ptr[0] = "INPUT_ATTACK2"; ptr[1] = "INPUT_QUICK_CHAINSAW";
        ptr[2] = "INPUT_NOT_IN_2016"; } } } }""")
    [w], why = SI.translate(tree, _rules())
    assert why is None
    assert [c.value for c in w.root.find("edit", "syncInputs", "ptr").children] == ['"INPUT_ATTACK2"']
    assert [r[3] for r in w.rows if r[0].startswith("edit.syncInputs")] == ["dropped: no DOOM 2016 input of this name"]


WEB = """{
	props {
		modelInfos {
			"md6def/objects/sync/sync.md6" ""
			"md6def/player/human/base/tp_body.md6" ""
			"md6def/demon/demon.md6" ""
			"md6def/objects/kit/kit.md6" ""
			"md6def/demon/precut.md6" ""
		}
	}
	layers {
	}
	states {
		state "kill_a"
		state "kill_b"
		state "null"
	}
	scalars {
		scaledAnimRate 1
	}
	subWebs {
		subWeb "killedByPlayer" {
			props {
				color ( 1 1 1 1 )
			}
			node "kill_a" {
				props {
					delta DELTA_DEFAULT
				}
				blendTrees {
					tree {
						modelIndex 0
						blendEq "anim0 * scaledAnimRate"
						anims {
							alias {
								name "md6/k/kill_a_sync.md6anim"
								wrap WRAP_CLAMP
							}
						}
					}
					tree {
						modelIndex 3
						blendEq "anim0 * scaledAnimRate"
						anims {
							alias {
								name "md6/k/kill_a_kit.md6anim"
								wrap WRAP_CLAMP
							}
						}
					}
					tree {
						modelIndex 1
						blendEq "anim0 * scaledAnimRate"
						anims {
							alias {
								name "md6/k/kill_a_player.md6anim"
								wrap WRAP_CLAMP
							}
						}
					}
					tree {
						modelIndex 2
						blendEq "anim0 * scaledAnimRate"
						anims {
							alias {
								name "md6/k/kill_a_demon.md6anim"
								wrap WRAP_CLAMP
							}
						}
					}
				}
				edges {
				}
			}
			node "kill_b" {
				props {
					delta DELTA_DEFAULT
				}
				blendTrees {
					tree {
						modelIndex 0
						blendEq "anim0 * scaledAnimRate"
						anims {
							alias {
								name "md6/k/kill_b_sync.md6anim"
								wrap WRAP_CLAMP
							}
						}
					}
					tree {
						modelIndex 1
						blendEq "anim0 * scaledAnimRate"
						anims {
							alias {
								name "md6/k/kill_b_player.md6anim"
								wrap WRAP_CLAMP
							}
						}
					}
					tree {
						modelIndex 4
						blendEq "anim0 * scaledAnimRate"
						anims {
							alias {
								name "md6/k/kill_b_demon.md6anim"
								wrap WRAP_CLAMP
							}
						}
					}
				}
				edges {
				}
			}
		}
		subWeb "null" {
			props {
				color ( 1 1 1 1 )
			}
			node "null" {
				props {
					delta DELTA_DEFAULT
				}
				blendTrees {
					tree {
						modelIndex 0
						blendEq "anim0 * scaledAnimRate"
						anims {
							alias {
								name "_default.md6anim"
								wrap WRAP_REPEAT
							}
						}
					}
				}
				edges {
				}
			}
		}
	}
}
"""
ENTITY = """{ edit = { renderModelInfo = { model = "md6def/demon/demon.md6"; }
    aiConstants = { syncMelee = { syncMeleeEntityDefs = { num = 1; item[0] = "syncmelee/demon"; }
        syncGroups = { num = 1; item[0] = { syncGroupName = ""; syncInteractions = { num = 1; item[0] = "syncdeath/demon/kill_a"; } } } } } } }"""
SYNC = """{ class = "idSyncEntity"; edit = { renderModelInfo = { model = "md6def/objects/sync/sync.md6"; }
    syncAnim = "animweb/syncmelee/demon/null/null"; animWeb = "animweb/syncmelee/demon";
    participants = { num = 4;
        item[0] = { entityDef = "player"; attachJointName = "attach00"; spawnAction = "SPAWN_NEVER"; }
        item[1] = { entityDef = "ai/demon"; attachJointName = "attach01"; spawnAction = "SPAWN_IF_HAS_ANIMATION";
            attachAction = "ATTACH_SIMULATE_BIND"; finishAction = "FINISHACTION_UNBIND"; type = "TARGET"; }
        item[2] = { entityDef = "objects/kit"; attachJointName = "attach02"; type = "HELPER"; }
        item[3] = { entityDef = "demon/precut"; attachJointName = "attach01"; type = "HELPER";
            finishAction = "FINISH_ACTION_DELETE_AFTER_TIME"; } } } }"""
WORLD = {("entitydef", "ai/demon"): ENTITY, ("entitydef", "syncmelee/demon"): SYNC,
         ("animweb", "animweb/syncmelee/demon"): WEB, ("md6def", "md6def/objects/sync/sync.md6"): "{ }",
         **DECLS}
SKELETONS = {"md6/k/kill_a_sync.md6anim": "sync.md6skl", "md6/k/kill_a_kit.md6anim": "kit.md6skl",
             "md6/k/kill_a_player.md6anim": "marine.md6skl", "md6/k/kill_a_demon.md6anim": "demon.md6skl",
             "md6/k/kill_b_sync.md6anim": "sync.md6skl", "md6/k/kill_b_player.md6anim": "marine.md6skl",
             "md6/k/kill_b_demon.md6anim": "precut.md6skl"}


def _plan():
    text_of = lambda t, n: WORLD.get((t, n))
    plan = SP.read(text_of, "ai/demon")
    avail = SP.availability(plan, text_of, ["md6def/demon/demon.md6", "md6def/demon/precut.md6"], SKELETONS.get,
                            ["sync.md6skl", "demon.md6skl", "precut.md6skl"], lambda s: s == "marine.md6skl")
    return plan, avail


def test_plan_reads_the_sync_entity_and_decides_what_plays():
    plan, avail = _plan()
    assert plan.entity == "syncmelee/demon" and plan.target_model == "md6def/demon/demon.md6"
    assert [n for n, _t in plan.interactions] == ["syncdeath/demon/kill_a"]
    assert SP.game_model_clips(plan) == {"md6/k/kill_a_player.md6anim", "md6/k/kill_b_player.md6anim"}
    st = SW.statuses(plan, avail)
    a, b = st["killedByPlayer/kill_a"], st["killedByPlayer/kill_b"]
    assert a["playable"] and [t.clip for t, _why in a["dropped"]] == ["md6/k/kill_a_kit.md6anim"]
    assert not b["playable"] and "target plays no clip of its own" in b["reason"]


def test_sync_web_matches_role_suffixes_to_archive_keys(monkeypatch):
    for key, source in WORLD.items():
        if key[0] == "animweb":
            monkeypatch.setitem(WORLD, key, source.replace("_sync.md6anim", "_SYNC.md6anim"))
    plan, avail = _plan()
    st = SW.statuses(plan, avail)
    assert st["killedByPlayer/kill_a"]["playable"]
    text, _ = SW.sync_web(plan, st, set(SKELETONS), lambda n: n == "_default.md6anim")
    assert "md6/k/kill_a_sync.md6anim" in text and "_SYNC.md6anim" not in text


def test_sync_web_keeps_the_playable_kill_and_renumbers_models():
    plan, avail = _plan()
    st = SW.statuses(plan, avail)
    converted = set(SKELETONS)
    text, rep = SW.sync_web(plan, st, converted, lambda n: n == "_default.md6anim")
    from mounts.doom_eternal.eternal.rules.animation.decltree import parse_text

    r = parse_text(text)
    infos = [c.head[0] for c in r.find("props").find("modelInfos").children]
    assert infos == ['"mods/{{salt}}/syncmelee/demon/sync.md6"', '"player/tp_body.md6"', '"mods/{{salt}}/demon/demon.md6"']
    nodes = {f"{sw.name}/{n.name}" for sw in r.find("subWebs").all("subWeb") for n in sw.all("node")}
    assert nodes == {"killedByPlayer/kill_a", "null/null"}
    kill = r.find("subWebs").find("subWeb", "killedByPlayer").find("node", "kill_a")
    trees = [(t.value("modelIndex"), t.find("anims").all("alias")[0].value("name")) for t in kill.find("blendTrees").all("tree")]
    assert trees == [("0", '"mods/{{salt}}/md6/k/kill_a_sync.md6anim"'), ("1", '"mods/{{salt}}/md6/k/kill_a_player.md6anim"'),
                     ("2", '"mods/{{salt}}/md6/k/kill_a_demon.md6anim"')]
    null = r.find("subWebs").find("subWeb", "null").find("node", "null")
    assert null.find("blendTrees").all("tree")[0].find("anims").all("alias")[0].value("name") == '"_default.md6anim"'
    states = {c.head[1] for c in r.find("states").children}
    assert states == {'"kill_a"', '"null"'}


def _web_trees(web_text):
    """The blendEq of every tree sync_web keeps, for a WORLD whose sync web is ``web_text``."""
    from mounts.doom_eternal.eternal.rules.animation.decltree import parse_text

    world = {**WORLD, ("animweb", "animweb/syncmelee/demon"): web_text}
    text_of = lambda t, n: world.get((t, n))
    plan = SP.read(text_of, "ai/demon")
    avail = SP.availability(plan, text_of, ["md6def/demon/demon.md6", "md6def/demon/precut.md6"], SKELETONS.get,
                            ["sync.md6skl", "demon.md6skl", "precut.md6skl"], lambda s: s == "marine.md6skl")
    text, _rep = SW.sync_web(plan, SW.statuses(plan, avail), set(SKELETONS), lambda n: n == "_default.md6anim")
    kill = parse_text(text).find("subWebs").find("subWeb", "killedByPlayer").find("node", "kill_a")
    return [t.value("blendEq") for t in kill.find("blendTrees").all("tree")]


def test_sync_web_writes_each_tree_at_the_sync_rate_when_the_web_declares_it():
    # Eternal's webs declare scaledAnimRate and write "anim0"; 2016's stock sync webs write every tree at the
    # sync's rate. A web that declares no such scalar is left as it is.
    eternal = WEB.replace('"anim0 * scaledAnimRate"', '"anim0"')
    assert _web_trees(eternal) == ['"anim0 * scaledAnimRate"'] * 3
    undeclared = eternal.replace("scaledAnimRate 1", "otherScalar 1")
    assert _web_trees(undeclared) == ['"anim0"'] * 3


def test_sync_entity_writes_player_and_target_in_the_stock_form():
    plan, _avail = _plan()
    root, rows = SE.sync_entity(plan, "mods/{{salt}}/", "mods/{{salt}}/ai/demon/x", "idSyncEntity")
    text = write(root)
    assert 'model = "mods/{{salt}}/syncmelee/demon/sync.md6";' in text
    assert 'animWeb = "mods/{{salt}}/syncmelee/demon";' in text
    assert 'syncAnim = "mods/{{salt}}/syncmelee/demon/null/null";' in text
    p = root.find("edit", "participants")
    assert p.scalar("num") == "2"
    assert p.scalar("item[0]", "entityDef") == '"player"' and p.scalar("item[0]", "spawnAction") == '"SPAWN_NEVER"'
    t = p.get("item[1]")
    assert [t.scalar(k) for k in ("entityDef", "attachJointName", "spawnAction", "showAction", "attachAction",
                                  "finishAction", "clearWhenFinished", "type")] == [
        '"mods/{{salt}}/ai/demon/x"', '"attach01"', '"SPAWN_NEVER"', '"SHOW_WITH_ANIM"', '"ATTACH_NO_BIND"',
        '"FINISHACTION_UNBIND"', "true", '"TARGET"']
    block = write(Node("", children=[SE.sync_block("mods/{{salt}}/syncmelee/demon", ["mods/{{salt}}/k1", "mods/{{salt}}/k2"])]))
    assert 'item[0] = "mods/{{salt}}/syncmelee/demon";' in block and "num = 2;" in block


SYNC_MD6 = """{
	init {
		mesh "md6/objects/sync/sync.md6mesh"
	}
	events {
		anim "md6/k/kill_a_sync.md6anim" {
			event "ae_hideParticipant_ByIndex" {
				frame 1.0000
				row 0
				int 1
			}
			event "ae_gloryKillDamage" {
				frame 87.8300
				row 1
				damage "damage/melee/sync_kill"
			}
			event "ae_dropFatLoot" {
				frame 86.8300
				row 2
				lootDropRestriction_t LOOT_DROP_RESTRICTION_GLORY_KILL
				bool 1
			}
			event "ae_syncEnd" {
				frame 160.9900
				row 3
				syncDelayType_t SYNC_DELAY_NONE
				float 0.000000
			}
		}
	}
	aliases {
	}
}
"""


def test_participant_events_move_to_the_target_clip_or_drop():
    plan, avail = _plan()
    st = SW.statuses(plan, avail)
    text, removed = SW.split_participant_events(SYNC_MD6, {"md6/k/kill_a_sync.md6anim"})
    assert "ae_hideParticipant_ByIndex" not in text and "ae_syncEnd" in text
    assert sorted(r["command"] for r in removed) == ["ae_dropFatLoot", "ae_gloryKillDamage", "ae_hideParticipant_ByIndex"]
    namer = lambda kind, value: "mods/{{salt}}/" + value
    adds, notes = SW.moves(plan, st, removed, [], namer)
    assert [r["command"] for r in adds["md6/k/kill_a_demon.md6anim"]] == ["ae_hideRenderModel", "ae_kill"]
    assert {n["command"]: n["result"].split(":")[0] for n in notes} == {
        "ae_hideParticipant_ByIndex": "moved", "ae_gloryKillDamage": "moved", "ae_dropFatLoot": "dropped"}
    # the target's own clip already kills: the sync clip's kill is dropped
    adds2, notes2 = SW.moves(plan, st, removed, [{"clip": "md6/k/kill_a_demon.md6anim", "command_2016": "ae_kill"}],
                             namer)
    assert [r["command"] for r in adds2["md6/k/kill_a_demon.md6anim"]] == ["ae_hideRenderModel"]
    target_md6 = '{\n\tinit {\n\t}\n\tevents {\n\t}\n}\n'
    out = SW.add_events(target_md6, adds, {"md6/k/kill_a_demon.md6anim": 100})
    assert 'anim "mods/{{salt}}/md6/k/kill_a_demon.md6anim"' in out and 'event "ae_kill"' in out
    assert 'damage "mods/{{salt}}/damage/melee/sync_kill"' in out and "frame 88" in out


TP_BODY = """{
	init {
		mesh "md6/player/marine.md6mesh"
	}
	jointGroups {
	}
	events {
		anim "md6/k/kill_a_player.md6anim" {
			event "ae_attachCamera" {
				frame 0.0000
				row 0
				string "camera"
				duration_t DURATION_ANIM
				lookMode_t LOOK_ADD_HEADING_AUTOCENTER
				blendMode_t BLEND_SNAP
			}
			event "ae_releasePlayerFromSync" {
				frame 95.0000
				row 1
			}
		}
		anim "md6/other/not_ours.md6anim" {
			event "ae_detachCamera" {
				frame 3.0000
				row 0
			}
		}
	}
	aliases {
	}
}
"""


def test_carrier_md6def_inherits_the_player_body_and_lists_our_clips():
    from mounts.doom_eternal.eternal.rules.animation.md6def import DeclNamer

    text, rows, rep = SW.carrier(TP_BODY, {"md6/k/kill_a_player.md6anim"}, {"md6/k/kill_a_player.md6anim": 100},
                                 DeclNamer({}))
    assert 'inherit "player/mp/tp_body_mp.md6"' in text
    assert 'anim "mods/{{salt}}/md6/k/kill_a_player.md6anim"' in text and "not_ours" not in text
    assert "blendMode_t BLEND_SNAP" in text and 'event "ae_releasePlayerFromSync"' in text
    assert rep["problems"] == []
    assert {r["command_2016"] for r in rows} == {"ae_attachCamera", "ae_releasePlayerFromSync"}


def test_clip_events_author_key(tmp_path):
    from mounts.sdk.doom2016.modfolder.names import NameMap
    from mounts.doom_eternal.eternal.emit.base import Carried
    from mounts.doom_eternal.eternal.emit.stages.animation import AnimationStage
    from mounts.doom_eternal.eternal.emit.stages.folder import FolderStage

    class Stub(AnimationStage, FolderStage):
        pass

    s = Stub()
    s.names = NameMap("abcdefgh")
    s.salt = "abcdefgh"
    s.sync_layer = {"carrier": "mods/{{salt}}/player/human/base/tp_body.md6"}
    path = s.names.decl_path("md6def", "mods/abcdefgh/player/human/base/tp_body.md6")
    s.files = {path.lower(): Carried(path, b"{}", "decl", "animlayer")}
    s.existing, s.strings, s.out = None, {}, tmp_path / "m"
    s.recipe = {"name": "N", "description": "D"}
    assert s._clip_events() == ["mods/abcdefgh/player/human/base/tp_body.md6"]
    s._write()
    doc = json.loads((tmp_path / "m" / "mod.json").read_text(encoding="utf-8"))
    # the author layout's key (animation_events), and the md6Def written where an author puts it
    events = tmp_path / "m" / "gameplay" / "carriers.json"
    assert json.loads(events.read_text()) == {"animation_events": ["meshes/player/human/base/tp_body.md6"]}
    assert "animation_events" not in doc and "clip_events" not in doc
    assert (tmp_path / "m" / "meshes" / "player" / "human" / "base" / "tp_body.md6.decl").is_file()
    assert not (tmp_path / "m" / "assets").exists()
    s.sync_layer = None
    s._write()
    gone = json.loads((tmp_path / "m" / "mod.json").read_text(encoding="utf-8"))
    assert not events.exists() and "clip_events" not in gone and "animation_events" not in gone


# ------------------------------------------------------------------ the clip carry (installed game and sources)
def _inputs():
    from mounts.sdk.core import paths as P

    inv_path = P.sources("tyrant") / "inventory.json"
    if not inv_path.is_file():
        pytest.skip("needs a demon's extracted sources ($DOOMFORGE_HOME/sources/<demon>/inventory.json)")
    try:
        from mounts.sdk.local_paths import resolve_local_path
        from mounts.sdk.doom2016.modfolder.stock2016 import StockIndex

        stock = StockIndex(resolve_local_path("DOOM_INSTALL"))
    except Exception:
        pytest.skip("needs the installed DOOM 2016 ($DOOM_INSTALL)")
    inv = json.loads(inv_path.read_text(encoding="utf-8"))
    return {a["name"]: a for a in inv["assets"]}, stock


def test_retarget_identity_is_byte_identical_on_a_stock_clip():
    _by, stock = _inputs()
    from mounts.sdk.doom2016.anim import anim_tracks as AT
    from mounts.sdk.doom2016.anim.anim_frames import AnimBlob
    from mounts.sdk.doom2016.anim.anim_r1 import parse_container

    body = stock.read("md6/player/human/base/motion/mechanics/syncmelee/kill/baron/kill_above_front.md6anim")
    blob = AnimBlob(parse_container(body)["blob"], ">")
    joints = set().union(*map(set, blob.maps.values()))
    assert AT.retarget(body, {j: j for j in joints}) == body


def test_player_clips_carry_onto_the_game_skeleton_by_name():
    by, stock = _inputs()
    from mounts.sdk.core import paths as P
    from mounts.sdk.doom2016.anim import anim_tracks as AT
    from mounts.sdk.doom2016.anim.anim_frames import AnimBlob
    from mounts.sdk.doom2016.anim.anim_r1 import parse_container
    from mounts.doom_eternal.eternal.rules.model import retarget as RT
    from mounts.doom_eternal.eternal.rules.model.animation import convert_clip_bytes
    from mounts.doom_eternal.eternal.rules.model.convert import convert_skeleton

    skeleton = "md6/player/human/base/assets/mesh/marine.md6skl"
    clips = sorted(n for n in by if n.endswith("_player.md6anim") and "/syncmelee/" in n)
    if skeleton not in by or not clips or not stock.has_name(skeleton, "skeleton"):
        pytest.skip("the sources hold no player sync clips")
    eternal = convert_skeleton(P.object_file(by[skeleton]["body"]["object"]).read_bytes())[0]
    game = stock.read(skeleton)
    for name in clips:
        source = convert_clip_bytes(P.object_file(by[name]["body"]["object"]).read_bytes(), skeleton.encode())
        carried, rep = RT.carry(source, eternal, game, skeleton)
        c = parse_container(carried)
        assert c["skel"] == skeleton.encode()
        assert int.from_bytes(c["blob"][0x92:0x94], "big") == rep["check_word"] == 8090
        frames = AnimBlob(c["blob"], ">").h["numFrames"]
        assert frames == AnimBlob(parse_container(source)["blob"], ">").h["numFrames"]
        picks = sorted({0, frames // 3, (2 * frames) // 3, frames - 1})
        worst = RT.compare(source, eternal, carried, game, ["camera", "RightHand", "LeftHand", "origin"], picks)
        assert worst < 0.01, (name, worst)
        assert len(AT.sample(carried)) == frames
        # the game skeleton's limb rigs get the tracks that reproduce the clip's own arms and legs (2016 solves the
        # arms and legs from them and drops the clip's own arm joints)
        assert c["ts_skel"] == int.from_bytes(game[4:8], "big")
        animated = set().union(*map(set, AnimBlob(c["blob"], ">").maps.values()))
        names = [n for n, _p in __import__("mounts.sdk.doom2016.model.skeleton_edit", fromlist=["x"]).joint_table(game)]
        for rig in ("rig_arm_left_target", "rig_arm_left_root", "rig_arm_left_pole", "rig_arm_right_target",
                    "rig_arm_right_root", "rig_arm_right_pole", "rig_leg_left_target", "rig_leg_left_pole",
                    "rig_leg_right_target", "rig_leg_right_pole"):
            assert names.index(rig) in animated, (name, rig)
        for limb, w in rep["rig"]["limbs"].items():
            assert w["end"] < 0.01 and w["middle"] < 0.1 and w["upper_deg"] < 0.5, (name, limb, w)


def test_rig_tracks_leave_a_stock_clip_alone():
    """A stock clip already animates its rig joints: nothing is written."""
    _by, stock = _inputs()
    from mounts.doom_eternal.eternal.rules.model import retarget as RT

    skeleton = stock.read("md6/player/human/base/assets/mesh/marine.md6skl")
    body = stock.read("md6/player/human/base/motion/mechanics/syncmelee/kill/baron/kill_above_front.md6anim")
    out, rep = RT.rig_tracks(body, skeleton)
    assert out == body and "skipped" in rep


def test_inspector_kill_rows_name_each_kill_by_state_and_interaction():
    from mounts.doom_eternal.eternal.rules.sync.expected import inspector_kills

    rows = [{"name": "mods/abcdefgh/syncdeath/demon/above_front", "kills": [
        {"node": "killedByPlayer/kill_above_front", "playable": True, "kill_frame": 150, "ragdoll_frames": [176],
         "player_release_frame": 175, "wounds": [{"wound": "gk_head_stab", "frame": 45}],
         "participants": [{"role": "player", "events": [{"event": "ae_attachCamera", "frame": 0, "ms": 0},
                                                        {"event": "ae_releasePlayerFromSync", "frame": 175, "ms": 5833}]},
                          {"role": "target", "events": [{"event": "ae_kill", "frame": 150, "ms": 5000}]}]},
        {"node": "killedByPlayer/kill_x", "playable": False, "participants": []}]}]
    kills = inspector_kills(rows)
    assert [k["name"] for k in kills] == ["kill_above_front", "above_front"]
    k = kills[0]
    assert k["interaction"] == "mods/abcdefgh/syncdeath/demon/above_front" and k["participants"] == []
    assert [(e["event"], e["frame"]) for e in k["events"]] == [("ae_attachCamera", 0), ("ae_kill", 150),
                                                                ("ae_releasePlayerFromSync", 175)]
    assert k["wounds"] == ["gk_head_stab"] and kills[1]["alias_of"] == "kill_above_front"


def test_a_web_state_two_interactions_play_is_named_for_the_one_2016_selects():
    """The chainsaw kill and its co-op double play one state: the state's name goes to the higher priority (the co-op
    row SnapMap's chainsaw can start), the other keeps a name of its own, and no name is given twice (R-SO1 s5)."""
    from mounts.doom_eternal.eternal.rules.sync.expected import inspector_kills, kill_names

    base = "mods/abcdefgh/syncdeath/playervsai/demon/chainsaw/"
    node = {"node": "killedByPlayer_chainsaw/cut_back", "playable": True, "participants": []}
    rows = [{"name": base + "cut_back", "priority": 0, "kills": [dict(node)]},
            {"name": base + "cut_back_coop", "priority": 1, "kills": [dict(node)]},
            {"name": base + "cut_front", "kills": [dict(node, node="killedByPlayer_chainsaw/cut_front")]}]
    kills = inspector_kills(rows)
    named = {k["name"]: k["interaction"] for k in kills}
    assert len(named) == len(kills)
    assert named["cut_back"] == base + "cut_back_coop" and named["cut_back_coop"] == base + "cut_back_coop"
    assert named["chainsaw/cut_back"] == base + "cut_back"
    assert named["cut_front"] == base + "cut_front" and all(k["state"] for k in kills)
    # ties keep table order; a short name another row already has is lengthened, never repeated
    assert kill_names([("a/x/s", "s", 0), ("a/y/s", "s", 0)]) == [("s", ""), ("y/s", "")]
    assert kill_names([("a/t", "s", 0), ("b/s", "t", 0)]) == [("s", ""), ("t", "")]
    assert kill_names([("d/a/x", "s", 0), ("d/b/x", "s", 2), ("d/c/x", "s", 1)]) == [("x", ""), ("s", ""), ("c/x", "")]
