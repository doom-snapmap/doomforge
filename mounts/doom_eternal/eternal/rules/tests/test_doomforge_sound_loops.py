"""The endless-loop reader and the fx sound item rule (R-SP1)."""

from __future__ import annotations

import json
import struct
from types import SimpleNamespace

import pytest

from mounts.sdk.core import paths as P
from mounts.sdk.core.decl import decltext as T
from mounts.doom_eternal.eternal.rules import sound_loops as SL


def _node(parent=0, loop=None):
    props = {} if loop is None else {SL.LOOP_PROP: struct.pack("<i", loop)}
    return {"parent": parent, "props": props}


def _closure():
    """mixer 1 > sound 10 (endless), sound 11 (once), sound 12 (twice); ranseq 20 continuous endless > sound 21."""
    objects = {
        1: {"kind": "actor_mixer", "node": _node(), "children": [10, 11, 12]},
        10: {"kind": "sound", "node": _node(1, 0)},
        11: {"kind": "sound", "node": _node(1)},
        12: {"kind": "sound", "node": _node(1, 2)},
        20: {"kind": "ranseq", "node": _node(), "loop_count": 0, "mode": 1, "children": [21]},
        21: {"kind": "sound", "node": _node(20)},
        # events and their actions
        100: {"kind": "event", "actions": [200, 201]},      # play_on_with_loop: sound 11 and loop 10
        101: {"kind": "event", "actions": [202]},           # stop_loop: stops the mixer above the loop
        102: {"kind": "event", "actions": [203]},           # play_once
        103: {"kind": "event", "actions": [204, 205]},      # play_self: plays loop 20 and stops it itself
        104: {"kind": "event", "actions": [206]},           # play_twice
        200: {"kind": "action", "action_type": 0x0403, "target": 11, "is_bus": 0},
        201: {"kind": "action", "action_type": 0x0403, "target": 10, "is_bus": 0},
        202: {"kind": "action", "action_type": 0x0103, "target": 1, "is_bus": 0},
        203: {"kind": "action", "action_type": 0x0403, "target": 11, "is_bus": 0},
        204: {"kind": "action", "action_type": 0x0403, "target": 20, "is_bus": 0},
        205: {"kind": "action", "action_type": 0x0103, "target": 20, "is_bus": 0},
        206: {"kind": "action", "action_type": 0x0403, "target": 12, "is_bus": 0},
    }
    events = {"play_on_with_loop": 100, "stop_loop": 101, "play_once": 102, "play_self": 103, "play_twice": 104}
    return SimpleNamespace(objects=objects, events=events)


def test_scan_finds_endless_loops_and_the_stops_that_reach_them():
    found = SL.scan(_closure())
    assert set(found) == {"play_on_with_loop", "play_self"}        # once and a finite count are not loops
    hum = found["play_on_with_loop"]
    assert [lp.object_id for lp in hum.loops] == [10] and hum.loops[0].kind == "sound"
    assert hum.stop_events == ["stop_loop"]                       # a stop of an ancestor reaches the loop
    assert not SL.self_stopping(hum)
    own = found["play_self"]
    assert own.loops[0].kind == "ranseq" and SL.self_stopping(own)


def test_item_stops_rule():
    loops = {"play_on_with_loop"}
    assert SL.item_stops(loops, "Play_On_With_Loop", None)[0]     # event names compare without case
    assert SL.item_stops(loops, "play_once", "play_end")[0]       # a stop event has no 2016 key: the handle stop
    assert SL.item_stops(loops, "play_once", None) == (False, "")
    assert SL.item_stops(loops, None, None) == (False, "")


def _fx_item(text: str) -> T.Node:
    return T.parse("{ item[0] = { " + text + " } }").get("item[0]")


def test_fx_sound_item_is_written_in_the_host_form():
    from mounts.doom_eternal.eternal.rules.effects import fxbuild

    ctx = SimpleNamespace(loop_events={"play_hum"}, rows=[], drops=[])
    ctx.row = lambda *a, **k: ctx.rows.append(a)
    ctx.drop = lambda *a, **k: ctx.drops.append(a)
    hum = _fx_item('type = "FX_SOUND"; soundParms = { startSoundEvent = "play_hum"; }')
    fxbuild.sound_item_stop(ctx, hum, hum.get("soundParms"), "fx/x", "fx/x")
    assert hum.get("soundParms").scalar("sound") == '"play_hum"' and hum.get("soundParms").scalar("stopSound") == "true"
    one = _fx_item('type = "FX_SOUND"; soundParms = { startSoundEvent = "play_pop"; }')
    fxbuild.sound_item_stop(ctx, one, one.get("soundParms"), "fx/x", "fx/x")
    assert one.get("soundParms").scalar("stopSound") is None
    pair = _fx_item('type = "FX_SOUND"; soundParms = { startSoundEvent = "play_fire"; stopSoundEvent = "stop_fire"; }')
    fxbuild.sound_item_stop(ctx, pair, pair.get("soundParms"), "fx/x", "fx/x")
    sp = pair.get("soundParms")
    assert sp.scalar("stopSoundEvent") is None and sp.scalar("stopSound") == "true"     # never a name in the bool key
    assert len(ctx.drops) == 1 and len(ctx.rows) == 2
    kept = _fx_item('type = "FX_SOUND"; soundParms = { startSoundEvent = "play_hum"; stopSound = false; }')
    fxbuild.sound_item_stop(ctx, kept, kept.get("soundParms"), "fx/x", "fx/x")
    assert kept.get("soundParms").scalar("stopSound") == "false"                         # Eternal's own value stands


def test_the_extracted_loops_of_a_demon():
    owner = next((d.name for d in sorted(P.sources("x").parent.iterdir())
                  if (d / "inventory.json").is_file()), None) if P.sources("x").parent.is_dir() else None
    if owner is None:
        pytest.skip("needs a demon's extracted sources under $DOOMFORGE_HOME")
    inv = json.loads((P.sources(owner) / "inventory.json").read_text(encoding="utf-8"))
    if not (inv.get("audio") or {}).get("sfx_pck"):
        pytest.skip("the extraction carries no audio section")
    found = SL.scan_inventory(inv)
    # every loop found is a Play event of the bank; an event that stops its own loop is not left to the game
    for name, loops in found.items():
        assert loops.loops and all(lp.kind in ("sound", "ranseq") for lp in loops.loops)
    if "play_ai_arch_spawn_in" in found:
        assert SL.self_stopping(found["play_ai_arch_spawn_in"])   # Eternal's own delayed stop inside the event


def test_recording_judge_flags_a_restart_and_an_outliving_loop():
    from mounts.doom_eternal.eternal.audit import loops as AL

    ent = {"name": "e_1"}
    item = dict(kind="fx.item", type="FX_SOUND", ent=ent, decl="mods/s/fx", item=3, name="hum")
    start = dict(kind="sound.start", decl="mods/s/s_play_hum", **{"for": "mods/s/fx"})
    end = dict(kind="fx.end", type="FX_SOUND", ent=ent, decl="mods/s/fx", item=3, name="hum")
    old = [dict(item, t=0), dict(start, t=0, playing=1), dict(item, t=1000), dict(start, t=1000, playing=2),
           dict(end, t=3005)]
    got = AL.judge_recording(old, {"play_hum"})
    assert got["counts"] == {"orphaned_by_restart": 1, "ended_with_item": 1}
    assert got["runs"][0]["restart_after_ms"] == 1000
    new = [dict(item, t=0), dict(start, t=0, playing=1, handle="0x1"), dict(end, t=2005),
           dict(kind="sound.end", t=2006, handle="0x1", live=1),
           dict(item, t=5000), dict(start, t=5000, playing=2, handle="0x2"), dict(end, t=7005),
           dict(kind="mark", t=12000)]
    got = AL.judge_recording(new, {"play_hum"})
    assert [r["verdict"] for r in got["runs"]] == ["ended_with_item", "outlives"]
