"""mounts.doom_eternal.eternal.rules.sync.sounds: the host's kill sounds on the player's clip, each kill's expected sounds, and
the kill rows taking only the playing model's md6Def rows; on synthetic data, plus (where the demon's extracted
sources are present) the sound catalogue read from the closure's sfx.pck."""
from __future__ import annotations

import json

import pytest

from mounts.sdk.core.decl.decltext import parse
from mounts.sdk.doom2016.anim import naming
from mounts.doom_eternal.eternal.rules.sync import sounds as SN
from mounts.doom_eternal.eternal.rules.sync import web as SW
from mounts.doom_eternal.eternal.rules.sync.expected import inspector_kills
from mounts.doom_eternal.eternal.rules.sync.plan import Plan, SyncNode, Tree

PLAYER = """{
	edit = {
		syncMelee = {
			soundParms = {
				startSound = "play_glory_kill_duck";
				endSound = "play_glory_kill_off";
				startSoundBerserk = "play_berserk_kill_duck";
				endSoundBerserk = NULL;
			}
		}
	}
}"""


def interaction(node: str, berserk: bool = False, crucible: bool = False) -> tuple:
    sub, state = node.split("/")
    req = ("requiredBerserk = true; " if berserk else "") + ("requiredCrucible = true; " if crucible else "")
    return ("syncdeath/" + state, parse('{ edit = { playerRequirements = { %s} animations = { anims = { num = 1; '
                                        'item[0] = { subwebName = "%s"; stateName = "%s"; } } } } }' % (req, sub, state)))


def test_host_sound_parms_leave_out_null_and_unknown_keys():
    parms = SN.host_sound_parms(parse(PLAYER))
    assert parms == {"startSound": "play_glory_kill_duck", "endSound": "play_glory_kill_off",
                     "startSoundBerserk": "play_berserk_kill_duck"}
    assert SN.host_sound_parms(None) == {} and SN.host_sound_parms(parse("{ edit = { } }")) == {}


def test_kill_kind_is_the_interactions_requirement():
    kinds = SN.node_kinds([interaction("k/front"), interaction("b/bsk", berserk=True),
                           interaction("c/cru", crucible=True)])
    assert kinds == {"k/front": "kill", "b/bsk": "berserk", "c/cru": "crucible"}


def test_host_rows_start_at_frame_zero_end_at_release_and_skip_what_eternal_does_not_have():
    parms = SN.host_sound_parms(parse(PLAYER))
    known = {"play_glory_kill_duck", "play_berserk_kill_duck"}.__contains__
    nodes = {"k/front": {"player_clip": "p/front.md6anim"}, "b/bsk": {"player_clip": "p/bsk.md6anim"},
             "c/cru": {"player_clip": None}}
    kinds = {"k/front": "kill", "b/bsk": "berserk", "c/cru": "crucible"}
    adds, notes, requests = SN.host_rows(nodes, kinds, parms, known, {"p/front.md6anim": 95.0, "p/bsk.md6anim": 54.0})
    assert adds == {"p/front.md6anim": [{"command": "ae_sound", "frame_eternal": 0.0, "eternal": "play_glory_kill_duck"}],
                    "p/bsk.md6anim": [{"command": "ae_sound", "frame_eternal": 0.0, "eternal": "play_berserk_kill_duck"}]}
    assert requests == ["play_berserk_kill_duck", "play_glory_kill_duck"]
    by = {(n["kill"], n["edge"]): n for n in notes}
    # the end sound names an event Eternal's catalogue lacks: nothing
    assert "no event play_glory_kill_off" in by[("k/front", "end")]["result"]
    # berserk's end is NULL: the plain kill's key is taken (and also not in the catalogue)
    assert by[("b/bsk", "end")]["key"] == "endSound"
    # crucible has no key of its own: the plain kill's start, but the kill plays no player clip the mod carries
    assert by[("c/cru", "start")]["key"] == "startSound" and "no player clip" in by[("c/cru", "start")]["result"]
    named = SN.named_rows(adds, lambda kind, v: "mods/{{salt}}/{{salt}}_" + v)
    assert named["p/front.md6anim"][0]["args"] == ['sound "mods/{{salt}}/{{salt}}_play_glory_kill_duck"']


def test_an_end_sound_eternal_has_is_timed_by_the_release_row():
    parms = {"startSound": "a", "endSound": "b"}
    adds, _n, _r = SN.host_rows({"k/x": {"player_clip": "p/x"}}, {}, parms, lambda e: True, {"p/x": 95.0})
    assert [(r["eternal"], r["frame_eternal"]) for r in adds["p/x"]] == [("a", 0.0), ("b", 95.0)]
    adds, notes, _r = SN.host_rows({"k/x": {"player_clip": "p/x"}}, {}, parms, lambda e: True, {"p/x": None})
    assert [r["eternal"] for r in adds["p/x"]] == ["a"] and "to time the end by" in notes[1]["result"]


def test_release_frames_read_the_host_bodys_rows():
    text = ('{ events { anim "p/x.md6anim" { event "ae_attachCamera" { frame 0 row 0 } '
            'event "ae_releasePlayerFromSync" { frame 95 row 3 locked 0 } } '
            'anim "p/y.md6anim" { event "ae_attachCamera" { frame 0 } } } }')
    assert SN.release_frames(text, ["p/x.md6anim", "p/y.md6anim", "p/z.md6anim"]) == {
        "p/x.md6anim": 95.0, "p/y.md6anim": None, "p/z.md6anim": None}


def test_host_rows_join_the_carrier_in_frame_order():
    carrier = ('{\n\tinit {\n\t\tinherit "player/mp/tp_body_mp.md6"\n\t}\n\tevents {\n\t\tanim "%s" {\n'
               '\t\t\tevent "ae_attachCamera" {\n\t\t\t\tframe 0\n\t\t\t\trow 0\n\t\t\t\tlocked 0\n\t\t\t}\n'
               '\t\t\tevent "ae_releasePlayerFromSync" {\n\t\t\t\tframe 95\n\t\t\t\trow 3\n\t\t\t\tlocked 0\n\t\t\t}\n'
               '\t\t}\n\t}\n}\n') % naming.resource("p/x.md6anim")
    out = SW.add_events(carrier, {"p/x.md6anim": [{"command": "ae_sound", "frame_eternal": 0.0,
                                                   "args": ['sound "mods/{{salt}}/{{salt}}_duck"']}]},
                        {"p/x.md6anim": 163}, in_order=True)
    order = [line.strip() for line in out.splitlines() if line.strip().startswith("event ")]
    assert order == ['event "ae_attachCamera" {', 'event "ae_sound" {', 'event "ae_releasePlayerFromSync" {']
    assert 'sound "mods/{{salt}}/{{salt}}_duck"' in out and out.count('anim "') == 1


def test_kill_rows_take_only_the_playing_models_md6def_rows():
    plan = Plan(eternal_entity="d", entity="e", edit=parse("{ }"), participants=[], model="m/sync",
                target_model="m/body", web="w", web_text="", models=["m/sync", "m/body", "m/helper"], nodes={},
                interactions=[], groups=[], sync_entities=["e"])
    tree = Tree(2, "m/helper", "c/kill_helper.md6anim", "WRAP_CLAMP")
    plan.nodes = {"s/kill": SyncNode("s", "kill", [tree])}
    status = {"s/kill": {"playable": True, "reason": "", "kept": [(tree, "mods/{{salt}}/helper.md6")], "dropped": []}}
    rows = [{"clip": "c/kill_helper.md6anim", "command": "ae_sound", "frame_eternal": 48.0, "frame_2016": 48,
             "args": ['"stomp"'], "md6def": "m/helper"},
            # the same clip name on the demon's base md6Def: never played on the helper body
            {"clip": "c/kill_helper.md6anim", "command": "ae_sound", "frame_eternal": 58.0, "frame_2016": 58,
             "args": ['"blast"'], "md6def": "m/body"},
            # a row without its md6Def (older callers) is kept
            {"clip": "c/kill_helper.md6anim", "command": "ae_playAIVO", "frame_eternal": 35.0, "frame_2016": 35,
             "args": ["DEATH_GLORY_KILL", '"v"']}]
    out = SW.kill_rows(plan, status, rows, {})
    evs = out["s/kill"]["participants"][0]["events"]
    assert [(e["frame"], e["event"]) for e in evs] == [(35, "ae_playAIVO"), (48, "ae_sound")]


def test_expected_sounds_name_each_decl_and_the_voice_and_wound_decls():
    events = [{"event": "ae_sound", "frame": 0, "ms": 0, "on": "player", "args": ['sound "mods/s/s_duck"'], "host": True},
              {"event": "ae_playAIVO", "frame": 35, "ms": 1167, "on": "helper", "args": ["DEATH_GLORY_KILL", '"mods/s/v"']},
              {"event": "ae_sound", "frame": 48, "ms": 1600, "on": "helper", "args": ['"mods/s/s_stomp"']},
              {"event": "ae_goreEnableByName", "frame": 82, "ms": 2733, "on": "target", "args": ['"head_severed"']},
              {"event": "ae_goreEnableByName", "frame": 90, "ms": 3000, "on": "target", "args": ['"silent_wound"']},
              {"event": "ae_startFX", "frame": 10, "ms": 333, "on": "helper", "args": ["FX_X"]}]
    voice = SN.voice_decls('{ edit = { voiceOvers = { ptr[0] = { soundShader = "mods/s/s_gk"; '
                           'categoryType = "DEATH_GLORY_KILL"; } ptr[1] = { categoryType = "ALERT"; } } } }')
    assert voice == {"DEATH_GLORY_KILL": ["mods/s/s_gk"]}
    got = SN.expected_sounds(events, voice, {"head_severed": "mods/s/s_head"})
    assert [(s["on"], s["event"], s["frame"], s["decls"]) for s in got] == [
        ("player", "ae_sound", 0, ["mods/s/s_duck"]), ("helper", "ae_playAIVO", 35, ["mods/s/s_gk"]),
        ("helper", "ae_sound", 48, ["mods/s/s_stomp"]), ("target", "wound", 82, ["mods/s/s_head"])]
    assert got[0]["host"] is True and got[1]["category"] == "DEATH_GLORY_KILL" and got[3]["wound"] == "head_severed"
    assert SN.wound_sound('{ edit = { soundToPlay = "mods/s/s_head"; } }') == "mods/s/s_head"
    assert SN.wound_sound("{ }") is None


def test_inspector_kill_rows_carry_the_sounds():
    rows = [{"name": "mods/s/syncdeath/x/front_upper", "kills": [
        {"node": "killedByPlayer/kill_front_upper", "playable": True, "wounds": [],
         "participants": [{"role": "player", "events": [
             {"event": "ae_sound", "frame": 0, "ms": 0, "args": ['sound "mods/s/s_duck"'], "host": True}]},
             {"role": "helper", "events": [{"event": "ae_sound", "frame": 48, "ms": 1600, "args": ['"mods/s/s_stomp"']}]}]}]}]
    k = inspector_kills(rows)[0]
    assert [(s["on"], s["frame"], s["decls"]) for s in k["sounds"]] == [("player", 0, ["mods/s/s_duck"]),
                                                                        ("helper", 48, ["mods/s/s_stomp"])]


def test_the_catalogue_reads_the_closures_sound_banks():
    """Needs a demon's extracted sources ($DOOMFORGE_HOME/sources/<demon>/inventory.json with an audio section)."""
    from mounts.sdk.core import paths as P

    inv = None
    for demon in ("tyrant", "arachnotron"):
        path = P.resolve("sources:inventory.json", demon)
        if path.is_file():
            inv = json.loads(path.read_text(encoding="utf-8"))
            break
    if inv is None or not (inv.get("audio") or {}).get("sfx_pck"):
        pytest.skip("no demon's extracted sources with an audio section")
    known = SN.catalogue(P.object_file(inv["audio"]["sfx_pck"]["object"]).read_bytes())
    # Eternal's host start sound exists, its end sound does not (absent from soundmetadata.bin too)
    assert known("play_glory_kill_duck") and known("Play_Glory_Kill_Duck") and not known("play_glory_kill_off")
