"""Where a clip's row goes in DOOM 2016 and who hears it (R-AR4; synthetic, no game data).

* No row on a clip's last frame (md6def.last_row_frame): there it misfires, never dispatched when the clip is stopped at
  its end (R-GK3/GK4) or dispatched on every think while the clip holds it (R-LV7: the second ported demon's front kill
  target clip, rows Eternal placed at 86 and 160 of 78 frames, fired 164 times in 5.35 s).
* ``ae_updateTrajectories`` is the brain's alone (md6def.BRAIN_ROWS): 2016's handler queries the native throw's node and
  anim index, which a port never sets ("anim query contains anim index larger than node has anims", R-LV7).
* The engine's aim rows stay and the brain hears them too (md6def.BRAIN_HEARS): a throw is re-aimed between launches.
* A sync model is no AI: its ragdoll rows are written as a body's (``actor`` False, animation/build.py).
"""
from __future__ import annotations

from mounts.doom_eternal.eternal.rules.animation.decltree import parse_text, unq, write
from mounts.doom_eternal.eternal.rules.animation.md6def import (BRAIN_HEARS, BRAIN_ROWS, DeclNamer, convert_events,
                                                      last_row_frame)

CLIP = "md6/player/human/base/motion/mechanics/syncmelee/kill/x/kill_front_lower_x.md6anim"
THROW = "md6/characters/monsters/x/base/motion/combat/grenade_cycle.md6anim"


def test_companion_damage_regions_come_from_the_collision_spheres():
    from mounts.doom_eternal.eternal.rules.animation.md6def import damage_from_hit_groups, add_root_to_damage_group

    groups = parse_text("""{
jointGroups {
    hitTestGroup "head" {
        args {
            surfType Fire
        }
        neck {
            radius 2
        }
    }
    hitTestGroup "chest" {
        spine {
            radius 4
        }
    }
}
}""").find("jointGroups")
    damage_from_hit_groups(groups)
    damage_from_hit_groups(groups)
    assert add_root_to_damage_group(groups) == "chest"
    assert [(g.name, [j.key for j in g.children]) for g in groups.all("damageGroup")] == [
        ("head", ["neck"]), ("chest", ["spine", "origin"])]


def _event(name: str, frame: float, row: int, *args: str) -> str:
    return (f'  event "{name}" {{\n    frame {frame}\n    row {row}\n    locked 0\n'
            + "".join(f"    {a}\n" for a in args) + "  }\n")


def _convert(blocks: dict[str, str], frames: dict[str, int], actor: bool = True):
    text = "".join(f'anim "{c}" {{\n{b}}}\n' for c, b in blocks.items())
    ev = parse_text("{\nevents {\n" + text + "\n}\n}").find("events")
    out, rep, rows = convert_events(ev, set(blocks), frames, DeclNamer({}), actor=actor)
    return parse_text("{\n" + write(out) + "}\n"), rep, rows


def test_sync_carrier_omits_only_the_silent_event_sentinel():
    source = _event("ae_sound", 1, 0, 'soundevent "_emptyname"')
    source += _event("ae_sound", 2, 1, 'soundevent "play_actual"')
    _, report, rows = _convert({CLIP: source}, {CLIP: 50}, actor=False)
    assert report["stats"]["dropped_empty_sound"] == 1
    assert len(rows) == 1 and "play_actual" in str(rows[0])


def _rows(root, clip_word: str) -> list[tuple[str, int, list[str]]]:
    anim = next(a for a in root.find("events").all("anim") if clip_word in unq(a.head[1]))
    return [(unq(e.head[1]), int(float(e.value("frame"))), [" ".join(c.head) for c in e.children[3:]])
            for e in anim.children if e.key == "event"]


def test_scripted_attachment_metadata_does_not_become_an_operand():
    command = "ae_showShieldAttachment"
    disabled = _event(command, 1, 0, "flags ANIM_EVENT_FLAG_DISABLED", "bool 0", 'string "guard"')
    enabled = _event(command, 3, 1, "flags ANIM_EVENT_FLAG_DEBUG", "bool 1", 'string "guard"')
    text = f'anim "{THROW}" {{\n{disabled}{enabled}}}\n'
    ev = parse_text("{\nevents {\n" + text + "\n}\n}").find("events")
    _, _, rows = convert_events(ev, {THROW}, {THROW: 10}, DeclNamer({}), script_commands=frozenset({command}))
    assert [r["args"] for r in rows] == [["eternal:showShieldAttachment:1:guard"]]


def test_the_last_frame_a_row_may_sit_on_is_the_one_before_the_last():
    assert last_row_frame(78) == 76 and last_row_frame(3) == 1
    assert last_row_frame(2) == 1 and last_row_frame(1) == 0 and last_row_frame(None) is None


def test_rows_on_or_past_a_clips_last_frame_go_to_the_frame_before_it():
    # the front kill target clip: 78 frames, Eternal rows at 35.5, 70, 77 (its last), 86 and 160
    rows = (_event("ae_goreEnableByName", 35.4982, 0, 'string "gk_eye_stab"')
            + _event("ae_kill", 70, 1)
            + _event("ae_sound", 77, 2, 'soundevent "x_last"')
            + _event("ae_goreEnableByName", 86, 0, 'string "signature_chunk"')
            + _event("ae_hideRenderModel", 160, 3))
    root, rep, recs = _convert({CLIP: rows}, {CLIP: 78})
    got = {(n, a[0] if a else None): f for n, f, a in _rows(root, "kill_front_lower")}
    assert got[("ae_goreEnableByName", 'string "gk_eye_stab"')] == 35
    assert got[("ae_kill", None)] == 70
    assert got[("ae_goreEnableByName", 'string "signature_chunk"')] == 76
    assert got[("ae_hideRenderModel", None)] == 76
    assert max(f for _n, f, _a in _rows(root, "kill_front_lower")) == 76
    assert rep["stats"]["frames_moved_before_last"] == 3
    assert sorted(r["frame_eternal"] for r in recs if r["clamped"]) == [77, 86, 160]


def test_trace_needs_a_damage_decl_even_with_a_lifetime():
    command = "ae_startSphereModelTraceWithLifetime"
    rows = (_event(command, 1, 0, 'string "push_back"', 'damage ""', "bool 1", "int 2000")
            + _event(command, 2, 1, 'string "hand"', 'damage "ai/strike"', "bool 0", "int 90"))
    root, rep, _ = _convert({THROW: rows}, {THROW: 35})
    assert rep["stats"]["dropped_empty_trace_damage"] == 1
    assert [(n, f) for n, f, _ in _rows(root, "grenade_cycle")] == [(command, 2)]


def test_a_clip_of_unknown_length_keeps_its_rows():
    root, rep, _ = _convert({CLIP: _event("ae_kill", 160, 1)}, {})
    assert _rows(root, "kill_front_lower") == [("ae_kill", 160, [])]
    assert "frames_moved_before_last" not in rep["stats"]


def test_update_trajectories_is_the_brains_alone():
    assert "ae_updateTrajectories" in BRAIN_ROWS
    root, rep, recs = _convert({THROW: _event("ae_updateTrajectories", 3, 5)}, {THROW: 40})
    assert _rows(root, "grenade_cycle") == [("ae_notify", 3, ['string "eternal:updateTrajectories"'])]
    rec = next(r for r in recs if r["command"] == "ae_updateTrajectories")
    assert (rec["command_2016"], rec["args"], rec["replaces"]) == ("ae_notify", ["eternal:updateTrajectories"],
                                                                   "ae_updateTrajectories")
    assert rep["problems"] == []


def test_the_engines_aim_rows_stay_and_the_brain_hears_them():
    assert {"ae_selectAimFocusPoint", "ae_setAimFocusToEnemy", "ae_makeAttackCheck"} <= set(BRAIN_HEARS)
    rows = _event("ae_setAimFocusToEnemy", 10, 3) + _event("ae_selectAimFocusPoint", 22, 4, "float 0.100000")
    root, rep, _ = _convert({THROW: rows}, {THROW: 40})
    got = _rows(root, "grenade_cycle")
    assert ("ae_setAimFocusToEnemy", 10, []) in got and ("ae_selectAimFocusPoint", 22, ["float 0.100000"]) in got
    assert ("ae_notify", 10, ['string "eternal:setAimFocusToEnemy"']) in got
    assert ("ae_notify", 22, ['string "eternal:selectAimFocusPoint:0.1"']) in got
    assert rep["problems"] == []


def test_the_attack_check_message_is_unchanged():
    root, _rep, _ = _convert({THROW: _event("ae_makeAttackCheck", 12, 1)}, {THROW: 40})
    assert ("ae_notify", 12, ['string "eternal:makeAttackCheck"']) in _rows(root, "grenade_cycle")


BODY = "md6/player/human/base/motion/mechanics/syncmelee/berserk/x/berserk_front_upper_x.md6anim"


def test_a_bodys_ragdoll_start_is_its_clips_last_row():
    """R-LV8 (watched): 2016 stops a gore body's clip at its ragdoll start; every stock gore clip puts it last. The rows
    Eternal places later are not carried (the body's end is its entity's timer, doomforge.doom2016.effects.gorebody),
    the start goes after the other rows of its frame; the demon's own clips and a non-body model keep theirs."""
    rows = (_event("ae_aFBeginSync", 40, 1) + _event("ae_startRagdoll", 43, 2, "int 0", "int 0", "int 0")
            + _event("ae_sound", 43, 3, 'soundevent "x_thud"') + _event("ae_startFX", 69, 4, "fxCondition_t FX_START_DEATH_2")
            + _event("ae_removeTime", 69, 5, "float 1.500000"))
    root, rep, recs = _convert({BODY: rows}, {BODY: 71}, actor=False)
    got = _rows(root, "berserk_front_upper")
    assert [(n, f) for n, f, _a in got] == [("ae_aFBeginSync", 40), ("ae_sound", 43), ("ae_aFStart", 43)]
    assert rep["dropped_after_ragdoll_start"] == {BODY: ["69 ae_startFX", "69 ae_removeTime"]}
    assert rep["stats"]["dropped_after_ragdoll_start"] == 2
    assert all(r["frame_2016"] <= 43 for r in recs)
    # the demon's own clip: its ragdoll row is the AI's and the clip runs on
    root, rep, _ = _convert({BODY: rows}, {BODY: 71}, actor=True)
    assert len(_rows(root, "berserk_front_upper")) == 5 and not rep["dropped_after_ragdoll_start"]
    # a non-AI model with no figure (the sync model): the row is written for its class, the clip runs on
    from mounts.doom_eternal.eternal.rules.animation.decltree import parse_text as _pt
    ev = _pt("{\nevents {\n" + f'anim "{BODY}" {{\n{rows}}}\n' + "\n}\n}").find("events")
    out, rep, _ = convert_events(ev, {BODY}, {BODY: 71}, DeclNamer({}), actor=False, body=False)
    assert not rep["dropped_after_ragdoll_start"] and 'event "ae_aFStart"' in write(out)


PERCH = "md6/characters/monsters/x/base/motion/hangout/floor_to_ceiling_180.md6anim"


def test_a_row_whose_enum_names_only_values_2016_lacks_is_not_written():
    """R-RF1: Eternal's AICONTEXT_HANGOUT and DC_GROUND_TRACE_FROM_ORIGIN are no member of 2016's aiContextFlags_t
    and aiAnimDCFlags_t (2016 reads them as none and warns); a flag set 2016 partly has keeps the flags it has."""
    from mounts.doom_eternal.eternal.rules.animation.md6def import enum_unknown

    assert enum_unknown("aiContextFlags_t", "AICONTEXT_HANGOUT")
    assert not enum_unknown("aiContextFlags_t", "AICONTEXT_FLYING") and not enum_unknown("int", "3")
    assert not enum_unknown("string", '"AICONTEXT_HANGOUT"')
    rows = (_event("ae_setContextFlags", 2, 1, "aiContextFlags_t AICONTEXT_HANGOUT")
            + _event("ae_animDeltaCorrectionSetFlags", 3, 2, "aiAnimDCFlags_t DC_GROUND_TRACE_FROM_ORIGIN")
            + _event("ae_animDeltaCorrectionSetFlags", 4, 3,
                     "aiAnimDCFlags_t DC_NO_REVERSE_ROTATION DC_GROUND_TRACE_FROM_ORIGIN"))
    root, rep, _ = _convert({PERCH: rows}, {PERCH: 40})
    assert _rows(root, "floor_to_ceiling") == [("ae_animDeltaCorrectionSetFlags", 4,
                                                 ["aiAnimDCFlags_t DC_NO_REVERSE_ROTATION"])]
    assert rep["stats"]["dropped_enum_unknown_to_2016"] == 2


SHOOT = "md6/objects/weapons/alpha/motion/core/shoot.md6anim"


def test_non_sentinel_past_eof_events_are_dropped_while_sentinels_and_last_frame_clamp():
    """Past-EOF non-sentinel events (e.g. a dead ae_ejectShell at frame 17 of a 6-frame shoot clip)
    are unreachable in Eternal and must be dropped rather than clamped onto an active frame.
    Explicit end-of-clip sentinels (sync/kill/gore/hide/release) and in-range last-frame rows
    still clamp to last_row_frame(nframes)."""
    shoot_rows = (
        _event("ae_ejectShell", 17.0, 0)
        + _event("ae_leftFoot", 6.0, 1)
    )
    sync_rows = (
        _event("ae_releasePlayerFromSync", 62.0, 0)
        + _event("ae_syncEnd", 62.0, 1)
        + _event("ae_sound", 59.6, 2, 'soundevent "x_end"')
    )
    root, rep, _ = _convert({SHOOT: shoot_rows, CLIP: sync_rows}, {SHOOT: 6, CLIP: 60})
    anim_names = [unq(a.head[1]) for a in root.find("events").all("anim")]
    assert not any("shoot.md6anim" in n for n in anim_names)
    assert rep["stats"]["dropped_past_eof"] == 2
    assert rep["dropped_past_eof"] == {"ae_ejectShell": 1, "ae_leftFoot": 1}
    sync_got = {(n, f) for n, f, _a in _rows(root, "kill_front_lower")}
    assert ("ae_releasePlayerFromSync", 58) in sync_got
    assert ("ae_syncEnd", 58) in sync_got
    assert ("ae_sound", 58) in sync_got
