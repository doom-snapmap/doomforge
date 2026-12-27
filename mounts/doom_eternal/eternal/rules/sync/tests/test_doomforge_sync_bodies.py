"""mounts.doom_eternal.eternal.rules.sync: the helper body that plays in the target's place (stand_ins), the target's hold clip
(hold) and what the sync entity, the web and the participant events do with them, on synthetic Eternal data (the
fixtures of test_doomforge_sync_rules)."""
from __future__ import annotations

from mounts.sdk.core.decl.decltext import write
from mounts.doom_eternal.eternal.rules.animation.decltree import parse_text
from mounts.doom_eternal.eternal.rules.sync import entity as SE
from mounts.doom_eternal.eternal.rules.sync import hold as SH
from mounts.doom_eternal.eternal.rules.sync import plan as SP
from mounts.doom_eternal.eternal.rules.sync import web as SW
from mounts.doom_eternal.eternal.rules.sync.tests import test_doomforge_sync_rules as F

PRECUT = """{ class = "idGoreEntity"; edit = { renderModelInfo = { model = "md6def/demon/precut.md6"; }
    fxDecl = "character/demon/demon"; afProperties = { articulatedFigure = "demon_precut"; }
    goreComponent = { goreContainer = "ai/demon_precut"; } fadeAndRemoval = { fadeAfterMS = 10000; removeAfterMS = 10000; } } }"""
PAIN = """{ edit = { subGraphs = { num = 2;
    item[0] = { className = "idDeclAIPainSubGraph"; object = { name = "falter"; painType = "PAIN_FALTER";
        nodes = { num = 1; item[0] = { className = "idDeclAIPainNode"; object = { name = "f";
            anims = { num = 1; item[0] = { webNode = "animweb/demon/pain/falter_front"; } } } } } } }
    item[1] = { className = "idDeclAIPainSubGraph"; object = { name = "stagger"; painType = "PAIN_STAGGER";
        nodes = { num = 1; item[0] = { className = "idDeclAIPainNode"; object = { name = "s";
            anims = { num = 1; item[0] = { webNode = "animweb/demon/stagger/front_into"; } } } } } } } } } }"""
DEMON_WEB = """{
	subWebs {
		subWeb "stagger" {
			node "front_into" {
				blendTrees {
					tree {
						modelIndex 0
						anims {
							alias {
								name "md6/demon/stagger_into.md6anim"
								wrap WRAP_CLAMP
							}
						}
					}
				}
			}
			node "loop_stagger" {
				blendTrees {
					tree {
						modelIndex 0
						anims {
							alias {
								name "md6/demon/stagger_loop.md6anim"
								wrap WRAP_REPEAT
							}
						}
					}
				}
			}
		}
		subWeb "pain" {
			node "falter_front" {
				blendTrees {
					tree {
						modelIndex 0
						anims {
							alias {
								name "md6/demon/falter_loop.md6anim"
								wrap WRAP_REPEAT
							}
						}
					}
				}
			}
		}
	}
}
"""


def _plan(with_body: bool = True):
    world = dict(F.WORLD)
    if with_body:
        world[("entitydef", "demon/precut")] = PRECUT
    text_of = lambda t, n: world.get((t, n))
    plan = SP.read(text_of, "ai/demon")
    avail = SP.availability(plan, text_of, ["md6def/demon/demon.md6", "md6def/demon/precut.md6"], F.SKELETONS.get,
                            ["sync.md6skl", "demon.md6skl", "precut.md6skl"], lambda s: s == "marine.md6skl")
    return plan, avail


def test_a_helper_body_of_the_demon_stands_in_for_the_target():
    plan, avail = _plan()
    assert list(avail.stand_ins) == ["md6def/demon/precut.md6"]
    s = avail.stand_ins["md6def/demon/precut.md6"]
    assert (s["entity"], s["container"], s["figure"], s["cls"]) == ("demon/precut", "ai/demon_precut", "demon_precut",
                                                                    "idGoreEntity")
    st = SW.statuses(plan, avail)
    b = st["killedByPlayer/kill_b"]
    assert b["playable"] and b["stand_in"].clip == "md6/k/kill_b_demon.md6anim"
    # the prop helper (no entityDef in the closure) is no body
    _plan2, avail2 = _plan(with_body=False)
    assert not avail2.stand_ins and not SW.statuses(_plan2, avail2)["killedByPlayer/kill_b"]["playable"]


def test_the_hold_clip_is_the_demons_stagger_loop_under_its_own_name():
    assert SH.stagger_subwebs(PAIN) == ["stagger"]
    assert SH.source_clip(PAIN, DEMON_WEB) == "md6/demon/stagger_loop.md6anim"
    assert SH.hold_name("md6/k/kill_b_demon.md6anim") == "md6/k/kill_b_demon_hold.md6anim"
    plan, avail = _plan()
    st = SW.statuses(plan, avail)
    holds = SH.apply(plan, st, "md6/demon/stagger_loop.md6anim", "mods/{{salt}}/demon/demon.md6")
    assert holds == {"md6/k/kill_b_demon_hold.md6anim": "md6/demon/stagger_loop.md6anim"}
    b = st["killedByPlayer/kill_b"]
    assert b["hold"]["clip"] == "md6/k/kill_b_demon_hold.md6anim"
    tree, model = b["kept"][-1]
    assert (tree.model, tree.clip, tree.wrap, model) == ("md6def/demon/demon.md6", "md6/k/kill_b_demon_hold.md6anim",
                                                         "WRAP_CLAMP", "mods/{{salt}}/demon/demon.md6")
    # without a stagger loop the node cannot be played: nothing is guessed
    st2 = SW.statuses(plan, avail)
    assert SH.apply(plan, st2, None, "x") == {} and not st2["killedByPlayer/kill_b"]["playable"]


def test_the_participant_events_go_to_the_hold_clip_and_a_kill_decl_the_closure_lacks_takes_the_webs_own():
    plan, avail = _plan()
    st = SW.statuses(plan, avail)
    SH.apply(plan, st, "md6/demon/stagger_loop.md6anim", "mods/{{salt}}/demon/demon.md6")
    md6 = F.SYNC_MD6.replace("kill_a_sync", "kill_b_sync").replace('"damage/melee/sync_kill"',
                                                                  '"damage/melee/sync_kill_special"')
    _text, removed = SW.split_participant_events(md6, {"md6/k/kill_b_sync.md6anim"})
    namer = lambda kind, value: "mods/{{salt}}/" + value
    rows = [{"clip": "md6/k/kill_a_demon.md6anim", "command_2016": "ae_kill",
             "args": ['"mods/{{salt}}/damage/melee/sync_kill"']}]       # the converted row's operand form
    adds, notes = SW.moves(plan, st, removed, rows, namer, damage_ok=lambda d: d == "damage/melee/sync_kill")
    hold = adds["md6/k/kill_b_demon_hold.md6anim"]
    # the stand-in starts no ragdoll in these rows: the hidden target ragdolls at the kill frame (the stock form)
    assert [(r["command"], round(r["frame_eternal"], 2)) for r in hold] == [
        ("ae_hideRenderModel", 1.0), ("ae_kill", 87.83), ("ae_aFBeginSync", 87.83), ("ae_aFStart", 87.83)]
    assert hold[1]["args"] == ['damage "mods/{{salt}}/damage/melee/sync_kill"']
    kill = next(n for n in notes if n["command"] == "ae_gloryKillDamage")
    assert "the closure lacks damage/melee/sync_kill_special" in kill["result"]


def test_a_kill_decl_the_closure_carries_is_named_by_the_moved_kill_and_seeded_into_the_decl_plan():
    # Eternal's berserk kills name damage/melee/sync_kill_berserk (inherit sync_kill: damageName, DAMAGESRC_BERSERK,
    # the berserk time extension) on the sync clip; once the closure holds it (closure.json seed_decls) the moved
    # ae_kill names it and kill_damage_decls lists it for the decl generator, with no fallback note
    plan, avail = _plan()
    st = SW.statuses(plan, avail)
    SH.apply(plan, st, "md6/demon/stagger_loop.md6anim", "mods/{{salt}}/demon/demon.md6")
    md6 = F.SYNC_MD6.replace("kill_a_sync", "kill_b_sync").replace('"damage/melee/sync_kill"',
                                                                  '"damage/melee/sync_kill_berserk"')
    _text, removed = SW.split_participant_events(md6, {"md6/k/kill_b_sync.md6anim"})
    namer = lambda kind, value: "mods/{{salt}}/" + value
    rows = [{"clip": "md6/k/kill_a_demon.md6anim", "command_2016": "ae_kill",
             "args": ['"mods/{{salt}}/damage/melee/sync_kill"']}]
    carried = {"damage/melee/sync_kill", "damage/melee/sync_kill_berserk"}
    adds, notes = SW.moves(plan, st, removed, rows, namer, damage_ok=carried.__contains__)
    kill = next(r for r in adds["md6/k/kill_b_demon_hold.md6anim"] if r["command"] == "ae_kill")
    assert kill["args"] == ['damage "mods/{{salt}}/damage/melee/sync_kill_berserk"']
    note = next(n for n in notes if n["command"] == "ae_gloryKillDamage")
    assert note["result"] == "moved: ae_kill on the target's clip"
    world = dict(F.WORLD)
    world[("md6def", "md6def/objects/sync/sync.md6")] = F.SYNC_MD6.replace('"damage/melee/sync_kill"',
                                                                           '"damage/melee/sync_kill_berserk"')
    text_of = lambda t, n: world.get((t, n))
    assert SP.kill_damage_decls(SP.read(text_of, "ai/demon"), text_of) == ["damage/melee/sync_kill_berserk"]


def test_the_hidden_target_ragdolls_on_its_hold_clip_at_the_stand_ins_ragdoll_start():
    plan, avail = _plan()
    st = SW.statuses(plan, avail)
    SH.apply(plan, st, "md6/demon/stagger_loop.md6anim", "mods/{{salt}}/demon/demon.md6")
    md6 = F.SYNC_MD6.replace("kill_a_sync", "kill_b_sync")
    _text, removed = SW.split_participant_events(md6, {"md6/k/kill_b_sync.md6anim"})
    namer = lambda kind, value: "mods/{{salt}}/" + value
    body = "md6/k/kill_b_demon.md6anim"          # the clip the stand-in plays (Eternal's frames, as converted)
    rows = [{"clip": body, "command": "ae_aFBeginSync", "frame_eternal": 40.0},    # before the kill: not the target's
            {"clip": body, "command": "ae_startRagdoll", "frame_eternal": 41.0},
            {"clip": body, "command": "ae_aFBeginSync", "frame_eternal": 116.74},
            {"clip": body, "command": "ae_startRagdoll", "frame_eternal": 117.54},
            {"clip": body, "command": "ae_startRagdoll", "frame_eternal": 148.2},
            {"clip": "md6/other.md6anim", "command": "ae_startRagdoll", "frame_eternal": 90.0}]
    adds, notes = SW.moves(plan, st, removed, rows, namer)
    hold = adds["md6/k/kill_b_demon_hold.md6anim"]
    assert [(r["command"], round(r["frame_eternal"], 2)) for r in hold] == [
        ("ae_hideRenderModel", 1.0), ("ae_kill", 87.83), ("ae_aFBeginSync", 116.74), ("ae_aFStart", 117.54)]
    assert any(n["command"] == "ae_aFStart" and n["result"].startswith("added") for n in notes)
    # written on the hold clip's event block, the ragdoll after the kill and inside the clip
    out = SW.add_events('{\n\tinit {\n\t}\n\tevents {\n\t}\n}\n', adds, {"md6/k/kill_b_demon_hold.md6anim": 164})
    block = out[out.index('kill_b_demon_hold.md6anim"'):]
    assert 'event "ae_aFStart"' in block and "frame 118" in block and "frame 117" in block
    # neither a kill frame nor a stand-in ragdoll: nothing is guessed; no kill frame: the stand-in's first start
    assert SH.ragdoll([], body, None) == []
    assert SH.ragdoll(rows, body, None)[1]["frame_eternal"] == 41.0


def test_the_sync_web_gives_the_target_its_hold_tree():
    plan, avail = _plan()
    st = SW.statuses(plan, avail)
    SH.apply(plan, st, "md6/demon/stagger_loop.md6anim", "mods/{{salt}}/demon/demon.md6")
    text, _rep = SW.sync_web(plan, st, set(F.SKELETONS) | {"md6/demon/stagger_loop.md6anim"},
                             lambda n: n == "_default.md6anim")
    r = parse_text(text)
    infos = [c.head[0] for c in r.find("props").find("modelInfos").children]
    assert infos == ['"mods/{{salt}}/syncmelee/demon/sync.md6"', '"player/tp_body.md6"', '"mods/{{salt}}/demon/demon.md6"',
                     '"mods/{{salt}}/demon/precut.md6"']
    node = r.find("subWebs").find("subWeb", "killedByPlayer").find("node", "kill_b")
    trees = [(t.value("modelIndex"), t.find("anims").all("alias")[0].value("name"))
             for t in node.find("blendTrees").all("tree")]
    assert trees == [("0", '"mods/{{salt}}/md6/k/kill_b_sync.md6anim"'),
                     ("1", '"mods/{{salt}}/md6/k/kill_b_player.md6anim"'),
                     ("3", '"mods/{{salt}}/md6/k/kill_b_demon.md6anim"'),
                     ("2", '"mods/{{salt}}/md6/k/kill_b_demon_hold.md6anim"')]
    rows = SW.kill_rows(plan, st, [], {})
    assert rows["killedByPlayer/kill_b"]["target_hold"]["source"] == "md6/demon/stagger_loop.md6anim"
    assert [p["role"] for p in rows["killedByPlayer/kill_b"]["participants"]] == ["sync", "player", "helper", "target"]


def test_the_sync_entity_names_the_body_as_stock_2016_names_its_gore_bodies():
    plan, avail = _plan()
    body = avail.stand_ins["md6def/demon/precut.md6"]
    root, rows = SE.sync_entity(plan, "mods/{{salt}}/", "mods/{{salt}}/ai/demon/x", "idSyncEntity",
                                [{"participant": body["participant"], "entity": "mods/{{salt}}/demon/precut"}])
    p = root.find("edit", "participants")
    assert p.scalar("num") == "3"
    h = p.get("item[2]")
    assert [h.scalar(k) for k in ("entityDef", "attachJointName", "spawnAction", "attachAction", "finishAction",
                                  "clearWhenFinished", "type")] == [
        '"mods/{{salt}}/demon/precut"', '"attach01"', '"SPAWN_IF_HAS_ANIMATION"', '"ATTACH_SIMULATE_BIND"',
        '"FINISHACTION_UNBIND"', "true", '"HELPER"']
    assert h.get("showAction") is None and "copyTargetGore" not in write(root)
    assert any(r[0] == "edit.participants.item[2]" for r in rows)


def test_a_node_no_written_interaction_plays_is_left_out():
    from mounts.doom_eternal.eternal.rules.sync import interactions as SI

    world = dict(F.WORLD)
    world[("entitydef", "ai/demon")] = F.ENTITY.replace(
        'syncInteractions = { num = 1; item[0] = "syncdeath/demon/kill_a"; }',
        'syncInteractions = { num = 2; item[0] = "syncdeath/demon/kill_a"; item[1] = "syncdeath/demon/crucible_b"; }')
    world[("syncinteractions", "syncdeath/demon/crucible_b")] = """{ inherit = "syncdeath/base_kill"; edit = {
        animations = { anims = { num = 1; item[0] = { subwebName = "killedByPlayer"; stateName = "kill_b"; } } }
        playerRequirements = { requiredCrucible = true; } } }"""
    text_of = lambda t, n: world.get((t, n))
    plan = SP.read(text_of, "ai/demon")
    rules = SI.Rules(stagger_reaction=None, is_length=lambda p: False, has_2016=lambda n: True,
                     corpus_has=lambda p: p != "edit.playerRequirements.requiredCrucible", constant=lambda n: True)
    out = SP.unwritten_nodes(plan, rules)
    assert list(out) == ["killedByPlayer/kill_b"] and "requiredCrucible" in out["killedByPlayer/kill_b"]


def test_the_kills_damage_decls_are_read_from_the_kill_clips_only():
    world = dict(F.WORLD)
    world[("md6def", "md6def/objects/sync/sync.md6")] = F.SYNC_MD6 + F.SYNC_MD6.replace(
        "md6/k/kill_a_sync.md6anim", "md6/other/not_ours.md6anim").replace("sync_kill", "other_kill")
    text_of = lambda t, n: world.get((t, n))
    plan = SP.read(text_of, "ai/demon")
    assert SP.kill_damage_decls(plan, text_of) == ["damage/melee/sync_kill"]


def test_the_inspector_row_lists_each_wound_against_its_participant():
    from mounts.doom_eternal.eternal.rules.sync.expected import inspector_kills

    rows = [{"name": "mods/x/syncdeath/demon/kill_b", "kills": [{
        "node": "killedByPlayer/kill_b", "playable": True,
        "participants": [{"role": "helper", "events": [{"event": "ae_goreEnableByName", "frame": 10, "ms": 333}]}],
        "wounds": [{"wound": "chop", "frame": 10, "ms": 333, "on": "helper"}]}]}]
    k = inspector_kills(rows)
    assert [r["name"] for r in k] == ["kill_b"]
    assert k[0]["wounds"] == ["chop"] and k[0]["wounds_by_participant"] == {"helper": [{"wound": "chop", "frame": 10,
                                                                                        "ms": 333}]}
    assert k[0]["events"][0]["on"] == "helper"
