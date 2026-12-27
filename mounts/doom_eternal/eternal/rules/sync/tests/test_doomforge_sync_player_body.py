"""mounts.doom_eternal.eternal.rules.sync.body: the player's kill-clip events from the md6Def chain of the body the host
wears (the child's sound rows merged over the web model's block), the carrier converting them with its camera rows
unchanged, and the expected table listing them; on synthetic decls (no game needed)."""
from __future__ import annotations

from mounts.sdk.core.decl.decltext import parse
from mounts.sdk.doom2016.anim import naming
from mounts.doom_eternal.eternal.rules.sync import body as PB
from mounts.doom_eternal.eternal.rules.sync import sounds as SN
from mounts.doom_eternal.eternal.rules.sync import web as SW
from mounts.doom_eternal.eternal.rules.sync.expected import inspector_kills
from mounts.doom_eternal.eternal.rules.sync.plan import GAME_MODELS, Plan, SyncNode, Tree

CLIP = "p/kill_x_player.md6anim"
OTHER = "p/kill_y_player.md6anim"

HOST = '{ edit = { thirdPersonBodyDefault = "body_child"; } }'
BODY = '{ inherit = "body_base"; edit = { renderModelInfo = { model = "md6def/child.md6"; } } }'

PARENT = """{
	init {
		mesh "m/body.md6mesh"
	}
	events {
		anim "%s" {
			event "ae_attachCamera" {
				frame 0.0000
				row 0
				string "camera"
				duration_t DURATION_ANIM
				lookMode_t LOOK_ADD_HEADING_AUTOCENTER
				blendMode_t BLEND_SNAP
			}
			event "ae_detachCamera" {
				frame 95.0000
				row 2
			}
			event "ae_releasePlayerFromSync" {
				frame 95.0000
				row 3
			}
		}
	}
}
""" % CLIP

CHILD = """{
	init {
		inherit "@WEB@"
	}
	events {
		anim "%s" {
			event "ae_startFXCustomization" {
				frame 0.0000
				row 1
				fxCondition_t FX_CINEMATIC_8
			}
			event "ae_sound" {
				frame 86.1939
				row 7
				soundevent "play_slice"
			}
			event "ae_sound" {
				frame 4.3140
				row 2
				soundevent "play_extend"
			}
			event "ae_sound" {
				frame 10.6
				row 5
				soundevent "play_nothing"
			}
		}
		anim "%s" {
			event "ae_sound" {
				frame 3.0
				row 2
				soundevent "play_extend"
			}
		}
	}
}
""" % (CLIP, OTHER)

WEB = next(iter(GAME_MODELS))      # the web's player model: the parent of the chain
CHILD = CHILD.replace("@WEB@", WEB)
MD6 = {"md6def/child.md6": CHILD, WEB: PARENT}
KNOWN = {"play_slice", "play_extend"}.__contains__


def _chain():
    return PB.md6_chain(MD6.get, "md6def/child.md6")


def test_body_model_follows_the_host_to_its_bodys_md6def():
    model, notes = PB.body_model(parse(HOST), lambda n: parse(BODY) if n == "body_child" else None)
    assert model == "md6def/child.md6" and notes[0]["body"] == "body_child"
    none, why = PB.body_model(parse("{ edit = { } }"), lambda n: None)
    assert none is None and "names no thirdPersonBodyDefault" in why[0]["result"]
    none, why = PB.body_model(parse(HOST), lambda n: None)
    assert none is None and "not readable" in why[0]["result"]


def test_md6_chain_walks_init_inherit_child_first_and_stops_at_a_missing_parent():
    assert [n for n, _t in _chain()] == ["md6def/child.md6", WEB]
    assert [n for n, _t in PB.md6_chain({"md6def/child.md6": CHILD}.get, "md6def/child.md6")] == ["md6def/child.md6"]
    loop = {"a": '{ init { inherit "b" } }', "b": '{ init { inherit "a" } }'}
    assert [n for n, _t in PB.md6_chain(loop.get, "a")] == ["a", "b"]


def test_chain_sound_rows_take_the_childs_known_sounds_only():
    adds, notes, requests = PB.chain_sound_rows(_chain(), WEB, {CLIP}, KNOWN, SN.SOUND_EVENTS)
    assert [(r["frame"], r["eternal"]) for r in adds[CLIP]] == [(4.314, "play_extend"), (86.1939, "play_slice")]
    assert requests == ["play_slice", "play_extend"]
    left = {n["command"] + ":" + (n.get("eternal") or ""): n["result"] for n in notes if not n["result"].startswith("carried")}
    assert left["ae_startFXCustomization:"].startswith("not carried: ae_startFXCustomization")
    assert "catalogue has no event play_nothing" in left["ae_sound:play_nothing"]
    # a chain that does not reach the web's model: nothing, and why
    adds, notes, _ = PB.chain_sound_rows(_chain(), "md6def/other.md6", {CLIP}, KNOWN, SN.SOUND_EVENTS)
    assert adds == {} and "does not reach" in notes[0]["result"]
    # no catalogue: nothing carried
    adds, notes, _ = PB.chain_sound_rows(_chain(), WEB, {CLIP}, None, SN.SOUND_EVENTS)
    assert adds == {} and any("no sound catalogue" in n["result"] for n in notes)


def _namer(kind, name):
    return "mods/{{salt}}/{{salt}}_" + name if kind == "sound" else name


def test_merged_carrier_keeps_the_camera_rows_and_adds_the_sounds_in_frame_order():
    adds, _notes, _req = PB.chain_sound_rows(_chain(), WEB, {CLIP}, KNOWN, SN.SOUND_EVENTS)
    merged = PB.merged_text(PARENT, adds)
    frames = {CLIP: 163}
    before, rows0, _ = SW.carrier(PARENT, {CLIP}, frames, _namer)
    after, rows1, _ = SW.carrier(merged, {CLIP}, frames, _namer)
    # every row the parent alone converts is in the merged output, byte for byte
    def blocks(text):
        out, i = [], 0
        while True:
            i = text.find('event "', i)
            if i < 0:
                return out
            j = text.find("}", i)
            out.append(text[i:j + 1])
            i = j
    old = blocks(before)
    new = blocks(after)
    assert all(b in new for b in old)
    order = [b.split('"')[1] for b in new]
    assert order == ["ae_attachCamera", "ae_sound", "ae_sound", "ae_detachCamera", "ae_releasePlayerFromSync"]
    assert 'sound "mods/{{salt}}/{{salt}}_play_extend"' in after and "frame 4\n" in after and "frame 86\n" in after
    sounds = [r for r in rows1 if r["command"] == "ae_sound"]
    assert [(r["frame_2016"], r["frame_eternal"]) for r in sounds] == [(4, 4.314), (86, 86.1939)]
    assert len(rows1) == len(rows0) + 2


def test_the_expected_table_lists_the_players_body_sounds():
    adds, _notes, _req = PB.chain_sound_rows(_chain(), WEB, {CLIP}, KNOWN, SN.SOUND_EVENTS)
    _text, rows, _ = SW.carrier(PB.merged_text(PARENT, adds), {CLIP}, {CLIP: 163}, _namer)
    rows = PB.annotate(rows, adds, WEB)
    plan = Plan(eternal_entity="d", entity="e", edit=parse("{ }"), participants=[], model="m/sync",
                target_model="m/body", web="w", web_text="", models=["m/sync", WEB], nodes={},
                interactions=[], groups=[], sync_entities=["e"])
    tree = Tree(1, WEB, CLIP, "WRAP_CLAMP")
    plan.nodes = {"s/kill_x": SyncNode("s", "kill_x", [tree])}
    status = {"s/kill_x": {"playable": True, "reason": "", "kept": [(tree, "player/tp_body.md6")], "dropped": []}}
    kills = SW.kill_rows(plan, status, rows, {})
    table = inspector_kills([{"name": "i/kill_x", "kills": [dict(kills["s/kill_x"], node="s/kill_x")]}])
    sounds = [(s["on"], s["frame"], s.get("eternal"), s["decls"]) for s in table[0]["sounds"]]
    assert sounds == [("player", 4, "play_extend", ["mods/{{salt}}/{{salt}}_play_extend"]),
                      ("player", 86, "play_slice", ["mods/{{salt}}/{{salt}}_play_slice"])]
