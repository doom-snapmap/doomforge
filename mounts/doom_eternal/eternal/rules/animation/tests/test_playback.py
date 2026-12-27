"""Frame commands and cooked motion share the same playback clock."""

from types import SimpleNamespace

import pytest

from mounts.sdk.core.decl.decltext import parse
from mounts.sdk.doom2016.anim import anim_tracks, player_clip
from mounts.sdk.doom2016.anim.decltree import parse_text
from mounts.doom_eternal.eternal.audit.events import parse_events
from mounts.doom_eternal.eternal.rules.animation import md6def, playback


def test_named_rates_use_actor_and_difficulty():
    def group(i, actor, value):
        return f'''item[{i}] = {{ parentEntityDef = "{actor}"; behaviorModifiers = {{
            animRateScales = {{ item[0] = {{ scalar = "speed"; difficulty_RateScaleModifiers = {{
                item[0] = {{ difficulty = "normal"; multiplier = {value}; }}
                item[1] = {{ difficulty = "fast"; }}
            }} }} }}
        }} }}'''

    text = "{ edit = { entityDifficultyMappings = {" + group(0, "first", .6) + group(1, "other", .7) + "} } }"
    assert playback.named_rates(text, "first", "normal") == {"speed": .6}
    assert playback.named_rates(text, "other", "normal") == {"speed": .7}
    assert playback.named_rates(text, "first", "fast") == {"speed": 1}
    assert playback.named_rates(text, "none", "normal") == {}


def test_ramp_elapsed_time_is_invertible():
    events = [dict(name="ae_setRateScaleNamed", args=[("string", "slow")], frame=0, disabled=False),
              dict(name="ae_setRateScaleWithLerpNamed", args=[("float", ".1"), ("string", "tail")],
                   frame=4, disabled=False)]
    clock = playback.Clock(events, {"slow": .5, "tail": 1}, 30)
    assert clock.elapsed(4) == 8
    assert clock.elapsed(6.25) == 11
    for frame in (0, 2.4, 4, 4.2, 5.6, 6.25, 9):
        assert clock.source(clock.elapsed(frame)) == pytest.approx(frame)


def test_numeric_ramps_take_rate_first_then_seconds():
    events = [dict(name="ae_setRateScaleWithLerp", args=[("float", "1.5"), ("float", ".1")],
                   frame=0, disabled=False),
              dict(name="ae_setRateScaleWithLerp", args=[("float", "1"), ("float", ".2")],
                   frame=9.75, disabled=False)]
    clock = playback.Clock(events, {}, 30)
    assert clock.elapsed(3.75) == 3
    assert clock.elapsed(9.75) == 7
    assert clock.elapsed(17.25) == 13
    for frame in (0, 1, 3.75, 6, 9.75, 13, 17.25, 20):
        assert clock.source(clock.elapsed(frame)) == pytest.approx(frame)


def test_bake_moves_command_and_pose_together():
    raw = player_clip.build_omni_roll_clip(player_clip.MP_MALE_PROFILE, direction_deg=0,
                                           distance=160, duration=1, fps=30)
    source = """{
events {
 anim "md6/demo.md6anim" {
  event "ae_setRateScale" {
   frame 0
   row 0
   float 0.5
  }
  event "ae_leftFoot" {
   frame 10
   row 1
  }
 }
}
}"""
    template = source.replace("md6/", "mods/{{salt}}/md6/").replace("ae_setRateScale", "ae_notify").replace(
        "float 0.5", 'string "eternal:setRateScale:0.5"')
    asset = SimpleNamespace(body=raw)
    text, changes = playback.retime(source, template, {}, lambda _: asset)
    assert changes["md6/demo.md6anim"]["frames"] == [0, 20]
    events = next(iter(parse_events(text).values()))
    assert [(e["name"], e["frame"]) for e in events] == [("ae_leftFoot", 20)]
    before, after = anim_tracks.sample(raw), anim_tracks.sample(asset.body)
    assert len(after) == 2 * len(before) - 1
    for index, (rotations, positions) in enumerate(before):
        assert after[index * 2] == (rotations, positions)


def test_viewer_prop_commands_do_not_pull_in_display_entities():
    clip = "motion/model_viewer/idle.md6anim"
    src = parse_text("""{
events {
 anim "motion/model_viewer/idle.md6anim" {
  event "ae_spawnEntityAtTag" {
   frame 0
   row 0
   entityDef "display/example"
  }
  event "ae_detachEntity" {
   frame 10
   row 0
   string "example"
  }
 }
}
}""")
    out, report, rows = md6def.convert_events(src.find("events"), {clip}, {clip: 20}, md6def.DeclNamer({}))
    assert report["stats"]["dropped_viewer_props"] == 2
    assert not out.children and not rows


def test_inventory_index_requires_both_attachments():
    actor = parse('''{ edit = { startingInventory = { num = 2; item[1] = { inventoryDecl = "weapon/test"; } } } }''')
    weapon = parse('''{ edit = { equipSlot = "EQUIP_LEFT_HAND"; holsterSlot = "EQUIP_HOLSTER_HIP_LEFT"; } }''')
    entries = {("entitydef", "actor"): actor, ("weapon", "weapon/test"): weapon}
    slots = md6def.inventory_slots(lambda k, n: entries[k, n], "actor")
    assert slots == {1: ("left_hand", "holster_hip_left")}
    src = parse_text("""{
events {
 anim "demo" {
  event "ae_holsterInventoryItem" {
   frame 5
   row 2
   int 1
  }
  event "ae_hideInventory" {
   frame 8
   row 3
  }
 }
}
}""")
    out, report, _ = md6def.convert_events(src.find("events"), {"demo"}, {"demo": 20},
                                            md6def.DeclNamer({}), slots=slots)
    assert not report["problems"]
    commands = [(row.name, row.find("string").name) for row in out.find("anim").all("event")]
    assert commands == [("ae_holsterItem", "left_hand"), ("ae_hideAttachment", "holster_hip_left")]
