"""doomforge.animlayer: synthetic, game-data-free checks of the conversion rules."""
from __future__ import annotations


from mounts.sdk.doom2016.anim import naming, vocab
from mounts.doom_eternal.eternal.rules.animation.animweb import convert_animweb
from mounts.doom_eternal.eternal.rules.animation.decltree import parse_text, write
from mounts.doom_eternal.eternal.rules.animation.md6def import DeclNamer, convert_events, convert_md6def
from mounts.sdk.doom2016.anim import anim_r1
from mounts.sdk.doom2016.units import UNITS_PER_METRE
from mounts.sdk.core import paths as P


CLIP = "md6/characters/monsters/tyrant/base/motion/combat/x.md6anim"
GONE = "md6/characters/monsters/tyrant/base/motion/combat/gone.md6anim"


def _events(body: str):
    return parse_text("{\nevents {\n" + body + "\n}\n}").find("events")


def test_decltree_round_trip_is_stable():
    text = '{\n\tprops {\n\t\tname "a b"\n\t\tpos ( 1 2 3 )\n\t}\n\tstate "x" {\n\t}\n}\n'
    tree = parse_text(text)
    assert write(tree) == text
    assert tree.find("props").value("pos") == "( 1 2 3 )"


def test_md6def_converts_windows_line_endings_with_the_same_props():
    source = """{
init { mesh "md6/sample.md6mesh" }
events {}
jointGroups {}
aliases {}
props {
  prop "gun" {
    visibleByDefault true
  }
}
}"""
    expected = convert_md6def(source, set(), {}, DeclNamer({}))
    assert expected[1]["props"]["visibleByDefault_removed"] == 1
    assert convert_md6def(source.replace("\n", "\r\n"), set(), {}, DeclNamer({})) == expected


def test_token_table_matches_the_parser():
    assert vocab.token_accepts("string", "2")       # joint written as string
    assert vocab.token_accepts("sound", "d")
    assert vocab.token_accepts("fxCondition_t", "i")
    assert not vocab.token_accepts("equipSlot_t", "")  # beyond the format
    assert not vocab.token_accepts("float", "i")
    assert vocab.formats()["ae_notify"] == "4s"


def test_inherited_models_keep_the_parent_decl_and_the_last_init_mesh():
    from mounts.doom_eternal.eternal.read.md6def import md6_chain, mesh_of

    parent = "md6def/characters/monsters/mancubus_fire/base/mancubus_base.md6"
    mesh = "md6/characters/monsters/mancubus_goo/base/assets/mesh/mancubus_goo.md6mesh"
    wrap = lambda init: "{\ninit {\n" + init + "\n}\nevents {}\njointGroups {}\naliases {}\nprops {}\n}"
    inherited = f'inherit "{parent}"'
    child = wrap(inherited)
    sources = {parent: wrap(f'mesh "{mesh}"'), "child": child}
    chain = md6_chain(sources.get, "child")
    assert [name for name, _ in chain] == ["child", parent]
    assert mesh_of(chain) == mesh
    text, _, _ = convert_md6def(child, set(), {}, DeclNamer({}))
    assert f'inherit "{naming.decl(parent)}"' in text
    for directives, expected in ((f'mesh "override"\n{inherited}', mesh),
                                 (f'{inherited}\nmesh "override"', "override")):
        sources["child"] = wrap(directives)
        assert mesh_of(md6_chain(sources.get, "child")) == expected


def test_events_trim_round_notify_salt_and_drop():
    ev = _events(f'''
anim "{CLIP}" {{
  event "ae_setFireMode" {{
    frame 0.4
    row 1
    locked 0
    aiFireMode_t AIFIREMODE_WEAPON
    equipSlot_t EQUIP_NONE
  }}
  event "ae_setBlackboardStringValue" {{
    frame 32.8001
    row 3
    locked 0
    string "painString"
    string "combo"
  }}
  event "ae_sound" {{
    frame 9.6
    row 2
    locked 0
    soundevent "play_tyrant_stomp"
  }}
  event "ae_kill" {{
    frame 3
    row 0
    locked 0
    disabled 1
    damage ""
  }}
  event "ae_stopFX" {{
    frame 59.6
    row 4
    locked 0
    criticalFrameOffset 999
    fxCondition_t FX_CINEMATIC_5
  }}
}}
anim "{GONE}" {{
  event "ae_leftFoot" {{
    frame 1
    row 0
    locked 0
  }}
}}''')
    out, rep, rows = convert_events(ev, {CLIP}, {CLIP: 60}, DeclNamer({}))
    text = write(parse_text("{\n" + write(out) + "}\n"))
    assert rep["stats"]["dropped_disabled_in_eternal"] == 1
    assert rep["stats"]["dropped_missing_clip_events"] == 1
    assert rep["problems"] == []
    assert "equipSlot_t" not in text and "criticalFrameOffset" not in text
    assert 'string "blackboard:painString=combo"' in text
    assert 'sound "mods/{{salt}}/play_tyrant_stomp_{{salt}}"' in text
    assert f'anim "mods/{{{{salt}}}}/{CLIP}"' in text
    frames = {r["command"]: r["frame_2016"] for r in rows}
    assert frames["ae_setBlackboardStringValue"] == 33
    assert frames["ae_stopFX"] == 58          # 59.6 rounds to 60: off the last frame of a 60-frame clip (last_row_frame)


def test_animweb_state_flags_death_and_names():
    web = f'''{{
	props {{
		graphTool "OLD_DECL_EDITOR"
		gridSize 32.00
		modelInfos {{
			"md6def/characters/monsters/tyrant/base/tyrant.md6" ""
		}}
	}}
	states {{
		state "death"
		state "idle_fire"
	}}
	scalars {{
		deathIndex 0
	}}
	subWebs {{
		subWeb "death" {{
			node "death" {{
				props {{
					delta DELTA_DEFAULT
				}}
				blendTrees {{
					tree {{
						blendEq "anim[ deathIndex ]"
						anims {{
							alias {{
								name "{CLIP}"
								wrap WRAP_CLAMP
							}}
						}}
					}}
				}}
				edges {{
				}}
			}}
			node "idle_fire" {{
				props {{
					delta DELTA_FULL_GRAVITY
					customFlags AW_CF_SYNC_INIT AW_CF_REMEMBER_PLAY_POSITION
				}}
				edges {{
				}}
			}}
		}}
	}}
}}
'''
    text, rep = convert_animweb(web, {CLIP})
    assert 'state "death" {' in text
    assert "AW_CF_REMEMBER_PLAY_POSITION" not in text and "AW_CF_SYNC_INIT" in text
    assert "Best( type" in text and "deathIndex ]" not in text
    assert '"mods/{{salt}}/characters/monsters/tyrant/base/tyrant.md6"' in text
    assert "gridSize 32\n" in text
    assert "graphTool" not in text and rep["props_dropped"] == ["graphTool"]   # 2016's parse refuses it (R-LV4)
    assert rep["aliases_naming_missing_clips"] == []
    # Keep a stock sentinel in its original slot. A real clip with the same
    # basename in a directory still needs the normal conversion and checks.
    fallback, report = convert_animweb(web.replace(CLIP, "_default.md6anim"), set())
    assert 'name "_default.md6anim"' in fallback
    assert report["counts"]["default_aliases"] == 1 and not report["aliases_naming_missing_clips"]
    normal, report = convert_animweb(web.replace(CLIP, "md6/_default.md6anim"), set())
    assert naming.resource("md6/_default.md6anim") in normal
    assert report["aliases_naming_missing_clips"] == ["death/death: md6/_default.md6anim"]


def test_naming_rules():
    assert naming.decl("animweb/characters/monsters/tyrant") == "mods/{{salt}}/characters/monsters/tyrant"
    assert naming.resource(CLIP).startswith("mods/{{salt}}/md6/")
    assert naming.sound_event("play_x") == "play_x_{{salt}}"


def test_ae_sound_operand_is_the_bank_lanes_full_decl_name():
    from mounts.doom_eternal.eternal.rules.animation.md6def import DeclNamer
    from mounts.doom_eternal.eternal.rules import sound as eternal_port

    assert naming.sound_decl("Play_Tyrant_Step") == "mods/{{salt}}/play_tyrant_step_{{salt}}"
    namer = DeclNamer({})
    operand = namer("sound", "play_tyrant_step")
    assert operand == "mods/{{salt}}/play_tyrant_step_{{salt}}"
    # with a salt, the operand is exactly the decl the bank carries, and the
    # engine resolves that decl to the bank's play event
    salt = "tyrsalt0"
    decl = operand.replace("{{salt}}", salt)
    assert decl == eternal_port.decl_name("play_tyrant_step", salt)
    assert eternal_port.engine_event_for_decl(decl) == eternal_port.salted_event("play_tyrant_step", salt)


def test_root_delta_scales_only_the_translation():
    # endDelta layout: quaternion [0..3], scale [4..6], pad [7], translation [8..10], pad [11]
    seg = [["hdr.endDelta", "f32", [0.0, 0.0, 0.7071, 0.7071, 1, 1, 1, 1, 0.131, 0.2931, 0.0, 0.0]]]
    values = seg[0][2]
    out = [v * UNITS_PER_METRE if 8 <= i <= 10 else v for i, v in enumerate(values)]
    assert out[2] == 0.7071 and abs(out[8] - 0.131 * UNITS_PER_METRE) < 1e-9
    src = open(anim_r1.__file__, encoding="utf-8").read()
    assert "8 <= index <= 10" in src


WAVE = '''
anim "{clip}" {{
  event "ae_waveBlastTelegraph" {{
    frame 42.68
    row 2
    locked 0
    string "seeker"
    float 0.000000
    string "seeker_source"
  }}
}}'''


def test_wave_telegraph_is_a_notify_for_the_script_seeker_and_native_otherwise():
    ev = _events(WAVE.format(clip=CLIP))
    out, rep, rows = convert_events(ev, {CLIP}, {CLIP: 60}, DeclNamer({}))      # default: script
    text = write(out)
    assert "ae_waveBlastTelegraph" not in text                                   # nothing launches twice
    assert 'event "ae_notify"' in text
    assert 'string "eternal:waveBlastTelegraph:seeker:0:seeker_source"' in text  # tyrant_brain.lua route_frame
    assert rows[0]["frame_2016"] == 43 and rows[0]["row"] == 2 and rows[0]["replaces"] == "ae_waveBlastTelegraph"
    assert rep["problems"] == []
    out, rep, rows = convert_events(_events(WAVE.format(clip=CLIP)), {CLIP}, {CLIP: 60}, DeclNamer({}),
                                    seeker="native")
    text = write(out)
    assert 'event "ae_waveBlastTelegraph"' in text and "ae_notify" not in text
    assert 'string "seeker"' in text


def test_voiceover_categories_follow_the_2016_enum():
    from mounts.doom_eternal.eternal.rules.animation.voiceover import CATEGORIES_2016, convert_voiceover, eternal_to_2016

    assert len(CATEGORIES_2016) == 25 and CATEGORIES_2016[17] == "ATTACK" and CATEGORIES_2016[24] == "SWING"
    assert [eternal_to_2016(i) for i in (0, 16, 17, 18, 21, 22)] == [0, 16, None, 17, 20, 21]
    text, rep = convert_voiceover('''{
	edit = {
		categories = {
			ptr = {
				ptr[2] = {
					soundEvent = "play_tyrant_pain";
					essential = true;
				}
				ptr[17] = {
					soundEvent = "play_tyrant_roar_long";
				}
				ptr[18] = {
					soundEvent = "play_tyrant_attack";
				}
			}
		}
	}
}''')
    tree = parse_text(text)
    assert 'ptr[17] = {\n\t\t\t\t\tsoundShader = "mods/{{salt}}/play_tyrant_attack_{{salt}}";\n\t\t\t\t\tcategoryType = "ATTACK";' in text
    assert 'soundShader = "mods/{{salt}}/play_tyrant_pain_{{salt}}";\n\t\t\t\t\tcategoryType = "PAIN";\n\t\t\t\t\tessential = true;' in text
    assert rep["dropped_eternal_indices"] == [17]                                 # ROAR_LONG: no 2016 category
    assert text.count("categoryType") == 25 and tree is not None


def test_engine_tag_parent_transform_uses_metres_and_a_unit_quaternion():
    import pytest
    from mounts.doom_eternal.eternal.rules.animation.md6def import add_engine_tags

    root = parse_text("{\nprops {\n}\njointGroups {\n}\n}")
    props, jg = root.find("props"), root.find("jointGroups")
    tag = {"parent": "origin", "trans": (1, -0.2, 0), "rot": (0, 1, 0, 0)}
    add_engine_tags(props, jg, [("thrust", tag)], scale=0.5)
    out = props.find("prop", "_info").find("tag", "thrust")
    coords = list(map(float, out.value("trans").strip("( )").split()))
    assert coords == pytest.approx([0.5 * UNITS_PER_METRE, -0.1 * UNITS_PER_METRE, 0])
    assert out.value("rot") == "( 0 1 0 0 )"
    with pytest.raises(ValueError, match="transform"):
        add_engine_tags(props, jg, [("bad", dict(tag, rot=(0, 0, 0, 0)))])


def test_engine_tags_are_added_on_the_owners_joints_and_never_replace():
    from mounts.doom_eternal.eternal.rules.animation.md6def import add_engine_tags

    root = parse_text('''{
	jointGroups {
		damageGroup "head" {
			head_part01_md
		}
		damageGroup "chest" {
			spine_part04_md
		}
		damageGroup "arms" {
			arm_lower_lf
		}
	}
	props {
		prop "_info" {
			tag "rocket" {
				trans ( 1 2 3 )
				rot ( 0 0 0 1 )
				parent "gunmain_part02_lf"
			}
			tag "fx_arm_left" {
				trans ( 9 9 9 )
				rot ( 0 0 0 1 )
				parent "arm_lower_lf"
			}
		}
	}
}''')
    props, jg = root.find("props"), root.find("jointGroups")
    import json
    table = json.loads((P.REPO / "doomforge" / "demons" / "tyrant" / "animation.json").read_text(encoding="utf-8"))
    rep = add_engine_tags(props, jg, [list(x) for x in table["engine_tags"]])
    tags = {t.name: t for t in props.find("prop", "_info").all("tag")}
    assert tags["aimassist_head"].value("parent") == '"head_part01_md"'
    assert tags["aimassist_body"].value("parent") == '"spine_part04_md"'
    assert tags["target_origin"].value("parent") == '"origin"'
    assert tags["fx_arm_left"].value("trans") == "( 9 9 9 )"                    # kept as it was
    assert tags["focus_aim_precise"].value("parent") == '"gunmain_part02_lf"'   # the FK effector's tag
    assert tags["focus_aim_precise"].value("trans") == "( 1 2 3 )"
    assert "fx_arm_right: no joint arm_lower_rt" in rep["skipped"]
    assert "focus_look_precise: no tag focus_look" in rep["skipped"]


def test_live_check_times_use_the_node_rate(tmp_path):
    from mounts.doom_eternal.eternal.rules.animation.build import _live_checks

    clip = "md6/characters/monsters/tyrant/base/motion/combat/stomp_forward.md6anim"
    index = {"nodes": {"stomp/stomp_forward": {"aliases": [clip], "rates": [1.5], "wraps": ["WRAP_CLAMP"]},
                       "stomp/slow": {"aliases": [clip], "rates": [1.0], "wraps": ["WRAP_CLAMP"]}}}
    rows = [{"clip": clip, "frame_2016": 45, "frame_eternal": 45.0, "row": 0, "command_2016": "ae_sound",
             "args": ['"x"']}]
    _live_checks(tmp_path, rows, {}, index, {clip: 61}, {}, {})
    text = (tmp_path / "LIVE-CHECKS.md").read_text(encoding="utf-8")
    assert "rate 1.5; 61 frames, 1.33 s" in text and "| 45 | 1000 |" in text     # 45 / (30 x 1.5)
    assert "rate 1; 61 frames, 2.00 s" in text and "| 45 | 1500 |" in text


def test_editor_model_and_web_are_the_tyrants_own_idle_in_the_stock_shape():
    from mounts.doom_eternal.eternal.rules.animation.animweb import node_index
    from mounts.sdk.doom2016.anim.editor import editor_animweb, editor_md6def

    MESH = "md6/characters/monsters/tyrant/base/assets/mesh/tyrant.md6mesh"
    IDLE_CLIP = "md6/characters/monsters/tyrant/base/motion/combat/idle_01.md6anim"
    EDITOR_MD6 = "characters/monsters/tyrant/base/tyrant_snapeditor.md6"
    md6 = parse_text(editor_md6def(MESH, IDLE_CLIP))
    assert md6.find("init").value("mesh") == f'"mods/{{{{salt}}}}/{MESH}"'
    alias = md6.find("aliases").find("alias")
    assert alias.value("name") == '"idle/idle"' and alias.find("flags").children[0].head == ["forceLoad"]
    assert alias.value("anim") == f'"mods/{{{{salt}}}}/{IDLE_CLIP}"'
    # the stock *_snapeditor section order; the parser refuses a missing props (TL3 live)
    heads = [c.head[0] for c in md6.children if c.head]
    assert heads == ["init", "userProps", "jointGroups", "events", "aliases", "props",
                     "eyeInfoCollection", "userChannelWeightGroupOverride"], heads
    web = editor_animweb(IDLE_CLIP, EDITOR_MD6)
    idx = node_index(web)
    # the four states the editor requests, in one subweb "editor", as the stock *_snapeditor webs
    assert idx["states"] == {"idle", "hovered", "selected", "placed"}
    assert set(idx["nodes"]) == {f"editor/{s}" for s in idx["states"]}
    assert all(n["aliases"] == [f"mods/{{{{salt}}}}/{IDLE_CLIP}"] for n in idx["nodes"].values())
    assert {e["to"] for e in idx["nodes"]["editor/idle"]["edges"]} == {"editor/hovered", "editor/placed", "editor/selected"}
    assert [e["to"] for e in idx["nodes"]["editor/placed"]["edges"]] == ["editor/idle"]
    assert f'"mods/{{{{salt}}}}/{EDITOR_MD6}"' in web and "randomStart" in web
    assert write(parse_text(web)) == web                     # the writer reproduces it: well formed


def test_relaxed_subweb_gets_the_combat_turn_in_place_node():
    # TL3 live: the parked Tyrant stands in rocket_relaxed/idle, which had no stepTransition
    # node, so 2016's idle turn never ran; stock relaxed webs (Baron hands_relaxed) have one.
    from mounts.doom_eternal.eternal.rules.animation.animweb import convert_animweb, node_index

    def node(name, extra="", edges=""):
        return "\n".join([f'node "{name}" {{', "props {", "delta DELTA_FULL_GRAVITY", extra, "}",
                          "blendTrees {", "}", "edges {", edges, "}", "}", ""])

    def edge(to):
        return "\n".join(["edge {", f'toState "{to}"', "blendParms {", "destDuration 5", "}", "}"])

    web = "\n".join([
        "{", "props {", "gridSize 32", "}", "layers {", "}", "states {", 'state "idle" {', "}",
        'state "turns" {', "}", "}", "scalars {", "}", "subWebs {",
        'subWeb "rocket_combat" {', "props {", "}",
        node("idle", edges=edge("turns")) + node("turns", "stepTransition", edge("idle")) + "}",
        'subWeb "rocket_relaxed" {', "props {", "}", node("idle", edges=edge("walk")) + "}",
        "}", "}", ""])
    text, rep = convert_animweb(web, set())
    idx = node_index(text)["nodes"]
    assert rep["relaxed_step_transitions"] == ["rocket_relaxed/turns"]
    assert idx["rocket_relaxed/turns"]["stepTransition"]
    assert {e["to"] for e in idx["rocket_relaxed/idle"]["edges"]} == {"rocket_relaxed/walk", "rocket_relaxed/turns"}
    assert [e["to"] for e in idx["rocket_relaxed/turns"]["edges"]] == ["rocket_relaxed/idle"]
    # a second pass adds nothing
    assert convert_animweb(text, set())[1]["relaxed_step_transitions"] == []


def test_attachment_props_take_the_carried_md6def_name():
    # TL3 live: the weapon's tag prop kept its Eternal name, AddAttachment found no tag info and
    # the Tyrant's weapons never fired.
    from mounts.doom_eternal.eternal.rules.animation.decltree import parse_text
    from mounts.doom_eternal.eternal.rules.animation.md6def import rename_attachment_props
    props = parse_text('{\nprops {\nprop "_info" {\n}\nprop "md6def/objects/weapons/ai/tyrant_rocket_base.md6" {\n'
                       'tag "rocket" {\nparent "gunmain_part02_lf"\n}\n}\n'
                       'prop "md6def/objects/weapons/ai/soldier_blaster_rifle.md6" {\n}\n}\n}\n').find("props")
    done = rename_attachment_props(props, frozenset({"objects/weapons/ai/tyrant_rocket_base.md6"}))
    assert done == ["objects/weapons/ai/tyrant_rocket_base.md6"]
    names = [p.name for p in props.all("prop")]
    assert names == ["_info", "mods/{{salt}}/objects/weapons/ai/tyrant_rocket_base.md6",
                     "md6def/objects/weapons/ai/soldier_blaster_rifle.md6"]


def test_death_node_tags_are_the_ones_2016_sets():
    # TL3 live: 1,114 "uninitialized blend variable" lines each for not_injured and src_fire; 2016's
    # death code sets "notinjured" (FUN_140400130) and has no src_fire setter (FUN_140744a40).
    # Since M15 a clip that carries src_fire leaves the tree (the burn death won every death with the tag only
    # dropped); a clip without it keeps its tags, renamed. Edits: two tag rows, one clip gone, one clip tag renamed.
    burn = CLIP.replace("/x.md6anim", "/burn.md6anim")
    text = ('{\nprops {\n}\nstates {\nstate "death"\n}\nsubWebs {\nsubWeb "death" {\nnode "death" {\nprops {\n}\n'
            'blendTrees {\ntree {\nblendEq "anim[ deathIndex ]"\n'
            'tagGroup "startingInjury" {\ntag "not_injured" 1\n}\n'
            'tagGroup "source" {\ntag "src_melee" 0\ntag "src_fire" 0\n}\n'
            f'anims {{\nalias {{\nname "{CLIP}"\ntags front chest not_injured\n}}\n'
            f'alias {{\nname "{burn}"\ntags front chest not_injured src_fire\n}}\n}}\n'
            '}\n}\n}\n}\n}\n}\n')
    out, rep = convert_animweb(text, {CLIP, burn})
    assert rep["counts"]["death_tags_converted"] == 4
    assert 'tag "notinjured" 1' in out and 'tag "src_melee" 0' in out
    assert "not_injured" not in out and "src_fire" not in out
    assert "tags front chest notinjured" in out
    assert "burn" not in out


def test_every_tag_a_tree_selects_by_is_declared_in_the_scalars():
    # TL4 live: 1,105 "uninitialized blend variable" lines each for the seven death tags; every stock
    # web declares its tags in scalars at 0 (Baron: bleedout 0, notinjured 0, src_melee 0).
    text = ('{\nprops {\n}\nstates {\nstate "death"\n}\nscalars {\ndeathIndex 0\n}\nsubWebs {\nsubWeb "death" {\n'
            'node "death" {\nprops {\n}\nblendTrees {\ntree {\nblendEq "anim[ deathIndex ]"\n'
            'tagGroup "startingInjury" {\ntag "not_injured" 1\n}\n'
            'tagGroup "source" {\ntag "src_melee" 0\n}\n'
            f'anims {{\nalias {{\nname "{CLIP}"\ntags front chest bleedout left_leg\n}}\n}}\n'
            '}\n}\n}\n}\n}\n}\n')
    out, rep = convert_animweb(text, {CLIP})
    assert rep["counts"]["tag_scalars_declared"] == 6
    sc = out[out.index("scalars"):out.index("subWebs")]
    for name in ("deathIndex 0", "notinjured 0", "src_melee 0", "front 0", "chest 0", "bleedout 0", "left_leg 0"):
        assert name in sc, name
    assert convert_animweb(out, {CLIP})[1]["counts"].get("tag_scalars_declared") is None


def test_step_turn_clips_are_the_step_transition_nodes_aliases():
    from mounts.doom_eternal.eternal.rules.animation.animweb import node_index
    from mounts.doom_eternal.eternal.rules.animation.inplace import step_turn_clips
    text = ('{\nprops {\n}\nstates {\nstate "idle"\n}\nsubWebs {\nsubWeb "rocket_combat" {\n'
            'node "turns" {\nprops {\nstepTransition\n}\nblendTrees {\ntree {\nblendEq "anim[ stepSelect ]"\n'
            f'anims {{\nalias {{\nname "{CLIP}"\n}}\n}}\n}}\n}}\n}}\n'
            f'node "walk" {{\nprops {{\n}}\nblendTrees {{\ntree {{\nblendEq "anim0"\nanims {{\nalias {{\nname "{GONE}"\n}}\n}}\n}}\n}}\n}}\n'
            '}\n}\n}\n')
    assert step_turn_clips(node_index(text)) == {CLIP}


def _tyrant_turn_clip():
    """The Tyrant's own turn_right_157 converted to 2016 (skipped without the local extraction)."""
    import json
    from pathlib import Path
    import pytest
    repo = Path(__file__).resolve().parents[6]
    recipe = json.loads((repo / "mounts/doom_eternal/packages/demons/tyrant/emit.json").read_text(encoding="utf-8"))
    inv = P.resolve(recipe["inventory"], "tyrant")
    if not inv.is_file():
        pytest.skip("no local Tyrant inventory")
    name = "md6/characters/monsters/tyrant/base/motion/combat/turn_right_157.md6anim"
    for a in json.loads(inv.read_text(encoding="utf-8"))["assets"]:
        if a["name"] == name and a.get("body"):
            src = P.object_file(a["body"]["object"]) if repo == P.REPO else repo / a["body"]["object"]
            if not src.is_file():
                pytest.skip("no local object store")
            from mounts.doom_eternal.eternal.rules.model.animation import convert_clip_bytes
            return convert_clip_bytes(src.read_bytes(), b"mods/x/tyrant.md6skl")
    pytest.skip("turn clip not in the inventory")


def test_turn_clips_lose_only_the_origins_planar_travel():
    # the engine's step-transition query rejects a turn whose root travels (AnimationOvershoot
    # against a 0.1 unit move tolerance; the avoidance sweep of the root path): stock turn clips end
    # with 0 to 9 units of travel, the Tyrant's with 13 to 56 units
    import struct
    from mounts.doom_eternal.eternal.rules.animation.inplace import _blob_offset, origin_planar_travel, remove_origin_travel
    from mounts.doom_eternal.eternal.rules.animation.rootmotion import _measure, _origin_track
    from mounts.sdk.doom2016.anim.anim_frames import AnimBlob

    body = _tyrant_turn_clip()

    def measure(b):
        off = _blob_offset(b)
        size = struct.unpack_from(">I", b, off - 4)[0]
        anim = AnimBlob(bytes(b[off:off + size]), ">")
        ts, rs = _origin_track(anim, 1.0)
        return _measure(ts, rs, anim.h["frameRate"]), anim

    before, a0 = measure(body)
    assert before["planar"] > 50 and abs(before["yaw_deg"] + 157) < 0.5
    out, rep = remove_origin_travel(body)
    after, a1 = measure(out)
    assert after["planar"] < 1e-3 and after["path"] < 1e-3
    assert abs(after["yaw_deg"] - before["yaw_deg"]) < 1e-3
    assert origin_planar_travel(out) < 1e-3 and rep["end_before"][0] < -50
    assert len(out) == len(body) and a1.h == a0.h
    # every other joint's keys are untouched
    from mounts.sdk.doom2016.anim.anim_frames import decode_frame
    for f in (0, a0.h["numFrames"] // 2, a0.h["numFrames"] - 1):
        r0, t0 = decode_frame(a0, f, "msb_stored", "contiguous")
        r1, t1 = decode_frame(a1, f, "msb_stored", "contiguous")
        assert r0 == r1
        assert {j: v for j, v in t0.items() if j != 0} == {j: v for j, v in t1.items() if j != 0}


LASER = '''anim "{clip}" {{
  event "ae_setLaserState" {{
    frame 28.1700
    row 13
    locked 0
    bool 1
    string "laser_sources"
  }}
  event "ae_setLaserState" {{
    frame 45.9200
    row 13
    locked 0
    bool 0
    string "laser_sources"
  }}
}}'''


def test_laser_state_rows_go_to_the_script_layer_only():
    """2016's ae_setLaserState switches the laser whose NAME is the row's string and knows no collection or
    start delay, so the row is a notify for the script layer and no native row is left beside it."""
    out, rep, rows = convert_events(_events(LASER.format(clip=CLIP)), {CLIP}, {CLIP: 60}, DeclNamer({}))
    text = write(out)
    assert 'event "ae_setLaserState"' not in text
    assert text.count('event "ae_notify"') == 2
    assert 'string "laser_state:laser_sources:1"' in text and 'string "laser_state:laser_sources:0"' in text
    assert [r["frame_2016"] for r in rows] == [28, 46] and all(r["replaces"] == "ae_setLaserState" for r in rows)
    assert rep["emitted_by_command"] == {"ae_notify": 2} and rep["problems"] == []


def test_rear_foot_tags_are_carried_under_the_2016_names():
    from mounts.doom_eternal.eternal.rules.animation.md6def import ENGINE_TAG_NAMES, add_engine_named_tags
    props = parse_text('''{
props {
  prop "_info" {
    tag "fx_foot_left" { parent "leg_foot_lf" trans ( 0 0 0 ) rot ( 0 0 0 1 ) }
    tag "fx_foot_right_rear" { parent "leg_foot_rt" trans ( 1 2 3 ) rot ( 0 0 0 1 ) }
  }
}
}''').find("props")
    assert ENGINE_TAG_NAMES["fx_foot_right_rear"] == "fx_right_rear_foot"
    assert add_engine_named_tags(props) == ["fx_right_rear_foot"]
    text = write(props)
    assert 'tag "fx_foot_right_rear"' in text and 'tag "fx_right_rear_foot"' in text       # both: Eternal's fx name it too
    copy = text[text.index('tag "fx_right_rear_foot"'):]
    assert 'parent "leg_foot_rt"' in copy and "( 1 2 3 )" in copy
    assert add_engine_named_tags(props) == []                                               # never twice


PAINGRAPH = """{
	edit = {
		subGraphs = {
			num = 1;
			item[0] = {
				className = "idDeclAIPainSubGraph";
				object = {
					name = "pushback";
					nodes = {
						num = 2;
						item[0] = {
							className = "idDeclAIPainNode";
							object = {
								name = "stationary_p";
								anims = {
									num = 2;
									item[0] = {
										webNode = "animweb/x/demon/pushback/front";
									}
									item[1] = {
										webNode = "animweb/x/demon/freeze/into";
										damageDir = "DAMAGEDIR_BACK";
										optionalString = "freeze";
									}
								}
							}
						}
						item[1] = {
							className = "idDeclAIPainNode";
							object = {
								name = "fallback_p";
								anims = {
									num = 2;
									item[0] = {
										webNode = "animweb/x/demon/pushback/front_fallback";
									}
									item[1] = {
										webNode = "animweb/x/demon/pushback/left_fallback";
										damageDir = "DAMAGEDIR_LEFT";
										optionalString = "combo";
									}
								}
								painFlags = "PAINFLAG_FORCE_FRONT PAINFLAG_IGNORE_OPTIONAL_STRING";
								fallbackOnly = true;
							}
						}
					}
					painType = "PAIN_PUSHBACK";
				}
			}
		}
		links = {
			num = 1;
			item[0] = {
				className = "idDeclAIPainLink";
				object = {
					name = "l0";
					startNode = "stationary_p";
					endNode = "fallback_p";
				}
			}
		}
	}
}
"""


def test_front_only_pain_nodes_keep_their_direction_on_back_hits():
    from mounts.doom_eternal.eternal.rules.animation.pain import convert_paingraph
    src = PAINGRAPH.replace('name = "stationary_p";',
                          'name = "stationary_p";\nnumDamageDirs = "DAMAGE_DIR_FRONT";')
    web = {"pushback/front", "freeze/into", "pushback/front_fallback", "pushback/left_fallback"}
    for graph, expected in ((src, False), (src.replace("DAMAGEDIR_BACK", "DAMAGEDIR_FRONT"), True)):
        text, _ = convert_paingraph(graph, "web", web, [])
        first, last = text.split('name = "fallback_p";')
        assert ("PAINFLAG_FORCE_FRONT" in first) == expected
        assert last.count("PAINFLAG_FORCE_FRONT") == 1


def test_pain_rows_under_ignore_optional_string_are_written_per_pain_string():
    """2016 takes a pain anim row only when its optionalString is the request's pain string and has no
    PAINFLAG_IGNORE_OPTIONAL_STRING, so a row under Eternal's flag is written again for each pain string the
    demon's clips can set; a node without the flag keeps its rows as written."""
    from mounts.doom_eternal.eternal.rules.animation.pain import convert_paingraph, pain_strings
    rows = [{"command": "ae_setBlackboardStringValue", "args": ["blackboard:painString=combo"]},
            {"command": "ae_setBlackboardStringValue", "args": ["blackboard:painString=mortar"]},
            {"command": "ae_setBlackboardStringValue", "args": ["blackboard:painString=combo"]},
            {"command": "ae_setBlackboardStringValue", "args": ["blackboard:other=seeker"]},
            {"command": "ae_removeBlackboardEntry", "args": ["blackboard_remove:painString"]}]
    strings = pain_strings(rows)
    assert strings == ["combo", "mortar"]
    web = {"pushback/front", "freeze/into", "pushback/front_fallback", "pushback/left_fallback"}
    text, rep = convert_paingraph(PAINGRAPH, "web", web, strings)
    plain, fallback = text.split('name = "fallback_p";')
    assert plain.count("webNode") == 2 and 'optionalString = "freeze";' in plain       # no flag: as written
    assert "combo" not in plain and "mortar" not in plain

    def opts(node):
        out, cur = [], ""
        for ln in fallback.splitlines():
            if "webNode" in ln:
                cur = ln
            elif "optionalString" in ln and node in cur:
                out.append(ln.split("=")[1].strip(' ";'))
        return out
    assert "num = 5;" in fallback
    assert opts("front_fallback") == ["", "combo", "mortar"]
    assert opts("left_fallback") == ["combo", "mortar"]                                 # its own string is not repeated
    assert 'painFlags = "PAINFLAG_FORCE_FRONT";' in fallback                            # the flag itself is not a 2016 flag
    assert rep["flags_dropped"] == {} and rep["ignore_optional_string_rows"] == {"pushback/fallback_p": 3}
    assert rep["counts"]["anims"] == 4 and rep["counts"]["anims_for_pain_strings"] == 3 and rep["webnodes_missing"] == []
    text0, rep0 = convert_paingraph(PAINGRAPH, "web", web)                              # a demon whose clips set none
    assert text0.count("webNode") == 4 and rep0["ignore_optional_string_rows"] == {}


FALTER_WEB = """{
	props {
		gridSize 32
		modelInfos {
			"md6def/characters/monsters/tyrant/base/tyrant.md6" ""
		}
	}
	states {
		state "front"
	}
	scalars {
		painIndex 0
		falterRate 1
		falterRateScale 0
		summonRate 1
		staggerTimescale 1
		mode 1
	}
	subWebs {
		subWeb "falter" {
			node "front" {
				props {
				}
				blendTrees {
					tree {
						modelIndex 0
						blendEq "anim[ painIndex ] * falterRate * falterRateScale"
						anims {
							alias {
								name "%s"
							}
						}
					}
				}
			}
			node "summon" {
				props {
				}
				blendTrees {
					tree {
						modelIndex 0
						blendEq "anim[ #ai_random ] * summonRate"
						anims {
							alias {
								name "%s"
							}
						}
					}
				}
			}
			node "stagger" {
				props {
				}
				blendTrees {
					tree {
						modelIndex 0
						blendEq "anim[ mode ] * staggerTimescale"
						anims {
							alias {
								name "%s"
							}
						}
					}
				}
			}
		}
	}
}
""" % (CLIP, CLIP, CLIP)


def test_rate_factors_2016_never_drives_leave_the_blend_equation():
    """2016 leaves falterRate (bound, never written) and a web-owned scalar declared 1 (summonRate) at 0: a node that
    multiplies by one stood on its first frame. Both are Eternal's 1, so the factor leaves the equation; a scalar
    2016 drives (staggerTimescale) stays, and a web-owned scalar read as a selector is reported, not converted."""
    text, rep = convert_animweb(FALTER_WEB, {CLIP})
    assert 'blendEq "anim[ painIndex ] * falterRateScale"' in text          # another name that only starts the same
    assert 'blendEq "anim[ #ai_random ]"' in text
    assert 'blendEq "anim[ mode ] * staggerTimescale"' in text
    assert rep["counts"]["rate_factors_2016_never_drives_removed"] == 2
    assert rep["rate_scalars_2016_never_drives"] == ["falterRate", "mode", "summonRate"]
    assert rep["equations_still_reading_them"] == ["falter/stagger: mode"]
