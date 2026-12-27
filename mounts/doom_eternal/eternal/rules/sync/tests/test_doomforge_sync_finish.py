"""mounts.doom_eternal.eternal.rules.sync.finish: a helper Eternal deletes after the sync is removed from its own clip at
Eternal's moment, and 2016's fade cannot restart its burn-away first (synthetic Eternal data: the fixtures of
test_doomforge_sync_rules and test_doomforge_sync_bodies)."""
from __future__ import annotations

import math

from mounts.sdk.doom2016.anim import naming
from mounts.doom_eternal.eternal.rules.animation.decltree import parse_text
from mounts.doom_eternal.eternal.rules.sync import finish as SF
from mounts.doom_eternal.eternal.rules.sync import plan as SP
from mounts.doom_eternal.eternal.rules.sync import web as SW
from mounts.doom_eternal.eternal.rules.sync.tests import test_doomforge_sync_bodies as B
from mounts.doom_eternal.eternal.rules.sync.tests import test_doomforge_sync_rules as F

# the sync model's clip of the kill the helper plays in (kill_b), with its sync end
SYNC_B = F.SYNC_MD6.replace("kill_a_sync", "kill_b_sync")
HELPER_MD6 = """{
	events {
		anim "%s" {
			event "ae_startRagdoll" {
				frame 117.5400
				row 0
				locked 0
				int 0
			}
		}
	}
}
""" % naming.resource("md6/k/kill_b_demon.md6anim")


def _plan(finish="FINISH_ACTION_DELETE_AFTER_TIME"):
    world = dict(F.WORLD)
    world[("entitydef", "demon/precut")] = B.PRECUT
    world[("entitydef", "syncmelee/demon")] = F.SYNC.replace("FINISH_ACTION_DELETE_AFTER_TIME", finish)
    text_of = lambda t, n: world.get((t, n))
    plan = SP.read(text_of, "ai/demon")
    SF.with_models(plan, text_of)
    return plan


def test_the_delete_after_time_helper_is_removed_ten_seconds_after_the_sync_end():
    plan = _plan()
    rem = SF.removals(plan, SYNC_B)
    assert [(r["node"], r["entity"], r["model"], r["clip"], r["sync_end_frame"], r["remove_ms"]) for r in rem] == [
        ("killedByPlayer/kill_b", "demon/precut", "md6def/demon/precut.md6", "md6/k/kill_b_demon.md6anim",
         160.99, 15366)]
    rows = SF.rows(rem)
    assert rows == {"md6/k/kill_b_demon.md6anim": [
        {"command": "ae_removeTime", "frame_eternal": 0.0, "args": ["float 15.366000"]}]}
    # only the nodes the mod plays
    assert SF.rows(rem, playable={"killedByPlayer/kill_a"}) == {}


def test_other_finish_actions_and_a_sync_clip_without_an_end_give_no_removal():
    assert SF.removals(_plan("FINISHACTION_UNBIND"), SYNC_B) == []
    no_end = SYNC_B.replace('event "ae_syncEnd"', 'event "ae_somethingElse"')
    assert SF.removals(_plan(), no_end) == []


def test_the_row_lands_at_frame_zero_of_the_helpers_clip_in_the_stock_form():
    rows = SF.rows(SF.removals(_plan(), SYNC_B))
    text = SW.add_events(HELPER_MD6, {c: rs for c, rs in rows.items()}, {"md6/k/kill_b_demon.md6anim": 163},
                         in_order=True)
    events = parse_text(text).find("events")
    anim = events.all("anim")[0]
    evs = [(e.head[1], e.value("frame", "")) for e in anim.children if e.key == "event"]
    assert evs[0] == ('"ae_removeTime"', "0")
    row = anim.children[0]
    assert [" ".join(c.head) for c in row.children if c.key not in ("frame", "row", "locked")] == ["float 15.366000"]


def test_the_helpers_fade_waits_for_the_clip_removal():
    rem = SF.removals(_plan(), SYNC_B)
    # Eternal's 10000 comes before the removal at 15366: 2016's fade would restart the burn-away
    assert SF.fade_after("10000", rem, "demon/precut") == 15366 + SF.FADE_MARGIN_MS
    # a later value is kept as written; an entity without a removal is left alone
    assert SF.fade_after("20000", rem, "demon/precut") == 20000
    assert SF.fade_after("10000", rem, "objects/kit") is None
    # the latest removal of the entity over all its kills decides
    rem2 = rem + [dict(rem[0], node="killedByPlayer/kill_c", remove_ms=16667)]
    assert SF.fade_after("10000", rem2, "demon/precut") == 16667 + SF.FADE_MARGIN_MS


# the helper's fx decls: its entityDef's (a 1600 ms burn) and its gore container's (2500 ms, a looping glow beside it)
FX_ENTITY = """{ edit = { editEvents = { num = 2;
    item[0] = { name = "death_fade"; type = "FX_RENDERPARM"; duration = 1600; fadeInTime = 1600;
        startCondition = { num = 1; item[0] = "FX_START_DEATH_2"; } renderParmParms = { declRenderParm = "deathfadeopacity"; } }
    item[1] = { name = "burn_away_fire"; type = "FX_PARTICLE"; duration = 1600; fadeOutTime = 250;
        startCondition = { num = 1; item[0] = "FX_START_DEATH_2"; } } } } }"""
FX_GORE = """{ edit = { editEvents = { num = 2;
    item[0] = { name = "death_fade"; type = "FX_RENDERPARM"; duration = 2500; fadeInTime = 2500;
        startCondition = { num = 1; item[0] = "FX_START_DEATH_2"; } renderParmParms = { declRenderParm = "deathfadeopacity"; } }
    item[1] = { name = "turn_off_glow"; type = "FX_RENDERPARM"; duration = 4000; looping = true;
        startCondition = { num = 2; item[0] = "FX_START_DEATH_1"; item[1] = "FX_START_DEATH_2"; } } } } }"""
# Eternal's own md6Def of the helper (its clip under Eternal's name)
ETERNAL_HELPER_MD6 = HELPER_MD6.replace(naming.resource("md6/k/kill_b_demon.md6anim"), "md6/k/kill_b_demon.md6anim")
BURNING_MD6 = ETERNAL_HELPER_MD6.replace('event "ae_startRagdoll"', '''event "ae_startFX" {
				frame 117.2021
				row 4
				locked 0
				fxCondition_t FX_START_DEATH_2
			}
			event "ae_startRagdoll"''')


def _burning(md6=BURNING_MD6):
    world = dict(F.WORLD)
    world[("entitydef", "demon/precut")] = B.PRECUT
    world[("gorecontainer", "ai/demon_precut")] = '{ inherit = "ai_default"; edit = { fxDecl = "character/demon/demon_gore"; } }'
    world[("fx", "character/demon/demon")] = FX_ENTITY
    world[("fx", "character/demon/demon_gore")] = FX_GORE
    world[("md6def", "md6def/demon/precut.md6")] = md6
    text_of = lambda t, n: world.get((t, n))
    plan = SP.read(text_of, "ai/demon")
    SF.with_models(plan, text_of)
    return plan, text_of


def test_the_burn_away_is_read_from_every_fx_decl_the_helper_names():
    _plan_, text_of = _burning()
    # the condition that starts a deathfadeopacity item, in either decl; the looping glow's other condition is no burn
    assert SF.burn_conditions(SF.helper_fx_trees(text_of, "demon/precut")) == {"FX_START_DEATH_2"}
    assert SF.burn_conditions([]) == set()


def test_a_model_fade_is_a_burn_too():
    # Eternal fades some bodies with FX_FADE_PARENT instead of a deathfadeopacity ramp (the second ported demon's fx);
    # one rule says what fades a body (doomforge.doom2016.effects.burnaway.fades), so such a helper's removal also
    # follows its burn row (R-TY7)
    from mounts.sdk.core.decl.decltext import parse

    fade_parent = parse("""{ edit = { editEvents = { num = 1;
        item[0] = { name = "death_fade"; type = "FX_FADE_PARENT"; duration = 1600;
            startCondition = { num = 1; item[0] = "FX_START_DEATH_2"; } } } } }""")
    assert SF.burn_conditions([fade_parent]) == {"FX_START_DEATH_2"}


def test_a_burnt_helper_is_removed_2016s_time_after_its_burn_row():
    plan, text_of = _burning()
    (r,) = SF.removals(plan, SYNC_B, text_of)
    assert (r["delete_ms"], r["burn_frame"], r["frame"], r["delay_ms"]) == (15366, 117.2021, 117.2021, 1500.0)
    assert r["remove_ms"] == round(117.2021 * 1000 / 30 + 1500)
    # the row sits on the burn row, so its delay counts from the burn whatever rate the clip plays at
    assert SF.rows([r]) == {"md6/k/kill_b_demon.md6anim": [
        {"command": "ae_removeTime", "frame_eternal": 117.2021, "args": ["float 1.500000"]}]}
    # Eternal's fade (10000) is later than the removal: kept as written
    assert SF.fade_after("10000", [r], "demon/precut") == 10000


def test_eternals_delete_wins_when_it_comes_before_the_burns_removal():
    late = BURNING_MD6.replace("frame 117.2021", "frame 450.0")      # a burn 15 s in: 15000 + 1500 > 15366
    plan, text_of = _burning(late)
    (r,) = SF.removals(plan, SYNC_B, text_of)
    assert (r["burn_frame"], r["frame"], r["delay_ms"], r["remove_ms"]) == (450.0, 0.0, 15366.0, 15366)


def test_a_helper_whose_clip_burns_nothing_keeps_eternals_delete():
    plan, text_of = _burning(ETERNAL_HELPER_MD6)
    (r,) = SF.removals(plan, SYNC_B, text_of)
    assert (r["burn_frame"], r["frame"], r["remove_ms"]) == (None, 0.0, 15366)

def test_the_hidden_target_goes_with_the_helper_that_stands_in_for_it():
    plan, text_of = _burning()
    rem = SF.removals(plan, SYNC_B, text_of)
    status = {"killedByPlayer/kill_b": {"hold": {"clip": "md6/demon/kill_b_demon_hold.md6anim"}}}
    rows = SF.hidden_target_rows(rem, status, {"md6/demon/kill_b_demon_hold.md6anim": 200})
    assert rows == {"md6/demon/kill_b_demon_hold.md6anim": [
        {"command": "ae_removeTime", "frame_eternal": 117.2021, "args": ["float 1.500000"]}]}
    # a hold clip shorter than the helper's row: the frame before its last (md6def.last_row_frame), the delay made up
    short = SF.hidden_target_rows(rem, status, {"md6/demon/kill_b_demon_hold.md6anim": 101})
    (row,) = short["md6/demon/kill_b_demon_hold.md6anim"]
    assert row["frame_eternal"] == 99.0
    assert row["args"] == ["float %.6f" % ((1500 + 18.2021 * 1000 / 30) / 1000)]
    # a node whose target is not held (it plays its own clip) gives none
    assert SF.hidden_target_rows(rem, {"killedByPlayer/kill_b": {}}, {}) == {}


def test_a_helper_that_ragdolls_ends_by_2016s_gore_body_timer_not_its_clip():
    """R-LV8 (watched): a body's clip stops at its ragdoll start, so a burn or removal row after it never fired and the
    body stayed 18 to 20 s; 2016's own gore bodies end by their entity's fadeAndRemoval. A helper with a figure whose
    clip ragdolls (PRECUT names one; the clip ragdolls at 117.54) gets no clip row, and its removal is the timer's
    from its spawn, the sync's start, whenever it ragdolls (VK 0x1408E9CA0: fade at 4000, removal posted 5000 later;
    watched: the port's bodies leave after 9.1 to 9.2 s)."""
    from mounts.sdk.doom2016.effects.gorebody import BodyEnd

    # the clip's burn row (117.2) comes before its ragdoll (117.54) in BURNING_MD6: that clip keeps its own end
    plan, text_of = _burning()
    end = BodyEnd(4000, 1000, "FX_START_DEATH_2", 194, 220)
    (burns_first,) = SF.removals(plan, SYNC_B, text_of, body_end=end)
    assert burns_first["ends"] == "clip" and burns_first["frame"] == 117.2021
    # a clip that ragdolls before its burn
    plan, text_of = _burning(BURNING_MD6.replace("frame 117.2021", "frame 130.0"))
    (r,) = SF.removals(plan, SYNC_B, text_of, body_end=end)
    assert r["ends"] == "timer" and r["ragdoll_frame"] == 117.54
    assert r["remove_ms"] == 9000 and r["frame"] == 0.0
    # a later ragdoll does not move it
    plan, text_of = _burning(BURNING_MD6.replace("frame 117.2021", "frame 160.0").replace("117.54", "150.0"))
    (later,) = SF.removals(plan, SYNC_B, text_of, body_end=end)
    assert later["ends"] == "timer" and later["remove_ms"] == 9000
    assert SF.rows([r]) == {}
    assert SF.fade_after("10000", [r], "demon/precut") is None
    # without the timer (or for a helper without a figure) the clip's own removal stays
    (old,) = SF.removals(plan, SYNC_B, text_of)
    assert old["ends"] == "clip" and SF.rows([old])
    # a clip that burns nothing ends by the timer too
    plan, text_of = _burning(ETERNAL_HELPER_MD6)
    assert SF.removals(plan, SYNC_B, text_of, body_end=end)[0]["ends"] == "timer"
    # the hidden target it stands in for still goes with it
    status = {"killedByPlayer/kill_b": {"hold": {"clip": "md6/demon/kill_b_demon_hold.md6anim"}}}
    rows = SF.hidden_target_rows([r], status, {"md6/demon/kill_b_demon_hold.md6anim": 200})
    assert rows["md6/demon/kill_b_demon_hold.md6anim"][0]["args"] == ["float %.6f" % (r["remove_ms"] / 1000.0)]
