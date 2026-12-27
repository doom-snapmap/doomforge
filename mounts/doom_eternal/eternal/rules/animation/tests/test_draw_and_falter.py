"""Source cues that disambiguate otherwise shared engine commands."""

from types import SimpleNamespace

import pytest

from mounts.sdk.core.decl.decltext import parse
from mounts.sdk.core.ledger import BORROW, Ledger
from mounts.sdk.doom2016.anim import decltree as md
from mounts.doom_eternal.eternal.ledger.collect import EternalLedger
from mounts.doom_eternal.eternal.rules.animation import md6def
from mounts.doom_eternal.eternal.rules.animation.preview import weapon_muzzle
from mounts.doom_eternal.eternal.rules.effects.status import DAZE_REASON, daze_particle


def _convert(commands, tracking=None):
    path = "motion/action.md6anim"
    anim = md.block("anim", md.q(path))
    for index, (frame, name, *args) in enumerate(commands):
        anim.children.append(md.block("event", md.q(name), children=[
            md.leaf("frame", frame), md.leaf("row", index), *(md.leaf(*pair) for pair in args)]))
    out, report, rows = md6def.convert_events(
        md.block("events", children=[anim]), {path}, {path: 52}, md6def.DeclNamer({}),
        slots={0: ("left_hand", "holster_hip_left")}, tracking=tracking)
    assert not report["problems"]
    return [(event.name, int(event.value("frame"))) for event in out.children[0].all("event")] if rows else []


def test_draw_aligns_both_trigger_paths_with_pose_before_holstering():
    equip = (13.9, "ae_equipInventoryItem", ("int", "0"))
    pull = (14, "ae_aIPullTrigger", ("string", '"left_hand"'), ("bool", "0"))
    pose = (15.8448, "ae_fKPoseFrame")
    stow = (34, "ae_holsterInventoryItem", ("int", "0"))
    assert _convert([pull, pose, stow, equip]) == [
        ("ae_equipInventoryItem", 14), ("ae_notify", 14), ("ae_aIPullTrigger", 16),
        ("ae_notify", 16), ("ae_fKPoseFrame", 16), ("ae_holsterItem", 34)]
    assert _convert([equip, pull, stow])[:4] == [
        ("ae_equipInventoryItem", 11), ("ae_notify", 11), ("ae_aIPullTrigger", 14), ("ae_notify", 14)]
    assert ("ae_aIPullTrigger", 14) in _convert([equip, pull, pose, (15, *stow[1:])])
    assert ("ae_aIPullTrigger", 14) in _convert([pull, pose])


def test_draw_binds_the_named_tracker_for_only_the_focus_window():
    aim = ("aiFoci_t", "AIFOCI_AIM")
    events = [(0, "ae_setOverrideFocusTagName", aim, ("string", '"aim_hand"')),
              (5, "ae_equipInventoryItem", ("int", "0")),
              (5, "ae_aIPullTrigger", ("string", '"left_hand"'), ("bool", "0")),
              (7, "ae_fKPoseFrame"), (12, "ae_clearOverrideFocusTag", aim),
              (20, "ae_holsterInventoryItem", ("int", "0"))]
    def selectors(mapping):
        return [(k, f) for k, f in _convert(events, mapping) if "TrackingParms" in k]
    assert not selectors({"other": "fast"})
    assert selectors({"aim_hand": "fast"}) == [
        ("ae_setOverrideTrackingParms", 0), ("ae_clearOverrideTrackingParms", 12)]
    events.append((2, "ae_setOverrideTrackingParms", aim, ("string", '"explicit"')))
    assert selectors({"aim_hand": "fast"}) == [("ae_setOverrideTrackingParms", 2)]


def test_paired_daze_only_and_no_disabled_sound_match():
    stars = (2.5448, "ae_startFXWithAutoStop", ("fxCondition_t", "FX_VEH_START_BOOST3"), ("string", '""'))
    chirp = (5.7757, "ae_sound", ("soundevent", '"play_tweety_bird_digital"'))
    foot = (7, "ae_leftFoot")
    assert _convert([chirp, stars, foot]) == [("ae_leftFoot", 7)]
    assert _convert([stars, (*chirp, ("disabled", "1"))]) == [("ae_startFXWithAutoStop", 3)]
    assert _convert([chirp]) == [("ae_sound", 6)]
    action = parse('{ group = "hammer_time"; particleParms = { declPrt = "fx/stars_white"; } }')
    assert daze_particle(action, ["FX_VEH_START_BOOST3"]) == "fx/stars_white"
    assert not daze_particle(action, ["FX_PAIN_STAGGER"])
    action.get("group").value = '"other"'
    assert not daze_particle(action, ["FX_VEH_START_BOOST3"])


@pytest.mark.parametrize("shared", [True, False])
def test_only_exclusive_indicator_particle_is_accounted_for(shared):
    ledger = Ledger()
    ledger.item("decl.field", "particle/fx/stars_white", "edit.duration")
    ledger.item("decl.field", "particle/fx/other", "edit.duration")
    action = {"type": "fx", "eternal_decl": "fx/actions", "key": "edit.editEvents.item[1]",
              "value": "fx/stars_white", "reason": DAZE_REASON}
    EternalLedger._generator(SimpleNamespace(ledger=ledger), {"drops": [action]},
                             {("particle", "fx/stars_white"): "{}"} if shared else {})
    assert len(ledger.unhandled()) == (2 if shared else 1)
    if not shared:
        assert ledger.rows()[1]["category"] == BORROW


def test_muzzle_uses_actual_socket_and_rotated_weapon_bind():
    def tag(name, joint):
        return md.block("tag", md.q(name), children=[
            md.leaf("parent", md.q(joint)), md.leaf("trans", "( 2 1 0 )")])

    primary = tag("muzzle", "absent")
    right = tag("muzzle_right", "other")
    info = md.block("prop", '"_info"', children=[primary, tag("muzzle_left", "barrel"), right])
    hand = tag("left_hand", "wrist")
    args = (info, hand, ("barrel",), [(1, 1, 2)], [(0, 0, 1, 0)])
    assert weapon_muzzle(*args) is None
    right.find("parent").head[1] = '"barrel"'
    result = weapon_muzzle(*args)
    assert result.name == "left_hand_muzzle" and result.find("parent").name == "wrist"
    assert result.value("trans") == "( 1 1 2 )"
    assert result.value("rot") == "( 0 0 1 0 )"
    assert primary.find("parent").name == "barrel"
