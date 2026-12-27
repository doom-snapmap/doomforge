import math
import pytest

from mounts.sdk.core.decl.decltext import parse, write
from mounts.sdk.core.sources import SourceError
from mounts.doom_dark_ages.darkages import chassis, combat
from mounts.doom_dark_ages.darkages.animation import _full_commands, write_full_animation
from mounts.doom_dark_ages.darkages.extract import actor_inheritance, model_binding
from mounts.doom_dark_ages.darkages.read.animation import parse_animation
from mounts.doom_dark_ages.darkages.source import SOURCE
from mounts.sdk.doom2016.anim.anim_frames import AnimBlob, decode_frame
from mounts.sdk.doom2016.anim.anim_r1 import parse_container
from mounts.sdk.doom2016.anim.decltree import parse_text
from mounts.sdk.doom2016.checks import grammar
from mounts.sdk.doom2016.units import UNITS_PER_METRE


def test_donor_without_pain_graph_uses_actors_directional_stagger_window():
    from mounts.doom_dark_ages.darkages.sync_host import _source_stagger
    from mounts.sdk.doom2016.anim import decltree as web

    def state(next_state):
        return web.block("node", children=[web.block("edges", children=[
            web.block("edge", children=[web.leaf("toState", web.q(next_state))])])])

    directions = ("front", "back", "left", "right")
    entries = {f"stagger/stationary_{d}_into": state("loop_stagger") for d in directions}
    states = {**entries, "stagger/loop_stagger": state("out_stagger"),
              "stagger/out_stagger": state("idle"), "stagger/idle": web.block("node")}
    damage = parse("{ staggerLength = 0; staggerLength_Vulnerable = 3000; }")
    groups, loops = parse("{ }"), {}
    assert _source_stagger(groups, states, damage, loops) == entries.keys()
    assert _source_stagger(groups, states, damage, loops) == set()
    group, = groups.children
    assert group.scalar("object", "object", "painType") == '"PAIN_STAGGER_VULNERABLE"'
    for node in group.get("nodes").children:
        anims = node.find("object", "object", "anims")
        for i, direction in enumerate(directions):
            row = anims.get(f"item[{i}]")
            assert row.scalar("damageDir") == f'"DAMAGEDIR_{direction.upper()}"'
            assert row.scalar("webNode") == f'"decls/animweb/body/stagger/stationary_{direction}_into"'
            assert row.scalar("painFlags") == '"PAINFLAG_USE_LOOP_STAGGER"'
    assert {r["hold_ms"] for r in loops.values()} == {3000}
    del states["stagger/out_stagger"]
    with pytest.raises(SourceError, match="release"):
        _source_stagger(parse("{ }"), states, damage, {})


@pytest.mark.mounted
def test_mounted_twitch_damage_bands_and_inherited_overrides():
    from mounts.doom_dark_ages.darkages.read.presentation import edit
    from mounts.doom_dark_ages.darkages.reactions import _damage_response

    try:
        SOURCE.locate()
    except SourceError as exc:
        pytest.skip(str(exc))
    with SOURCE.open() as catalog:
        source = edit(catalog, "twitchPain", "twitchpain/hellknight")
        response = _damage_response(source, catalog)
        assert [r for r in response if isinstance(r[0], float)] == [[600,.25],[2500,.5],[4000,.75],[6000,1]]
        named = {k:v for k,v in response if isinstance(k,str)}
        assert len(named) == 9 and set(named.values()) == {.25}
        mapping = source.get("damageDeclMappings")
        parent = "damage/firearm/super_shotgun_secondary_dragons_breath_dot"
        mapping.get("item[0]").set("damageDecl", '"' + parent + '"')
        mapping.get("item[0]").set("alpha", ".125")
        named = {k:v for k,v in _damage_response(source, catalog) if isinstance(k,str)}
        assert named["damage/firearm/super_shotgun_combat_incendiary_dot"] == .125
        assert named["damage/spear/meat_hook_burn"] == .25


@pytest.mark.mounted
def test_asymmetric_source_motion_limit_is_reported():
    try:
        SOURCE.locate()
    except SourceError as exc:
        pytest.skip(str(exc))
    with SOURCE.open() as catalog:
        _, name, *_ = actor_inheritance(catalog, "ai/heavy/hellknight")
        model = parse(model_binding(catalog, name)[0].decode("utf-8-sig"))
        path = "md6/characters/hellknight/base/motion/combat/attack_axe_meleeforward_close.md6anim"
        frames = parse_animation(catalog.body(catalog.find("anim", path))).frames
        clip, ledger = _full_commands(model, path, path, frames, {}, None, {}, {}, {})
        limit, = (r for r in ledger if r["event"] == "ae_aDC_TranslationMinMaxCorrectionPerFrame")
        assert limit["args"] == (("vec3", "( -1 0 0 )"), ("vec3", "( 5 0 0 )"))
        assert limit["reason"] == "DOOM 2016 applies the same forward correction limit in both directions"
        assert "target" not in limit
        assert not clip.find("event", "ae_aDC_TranslationMaxCorrectionPerFrame")


@pytest.mark.mounted
def test_elemental_starts_af_sync_before_physics_on_its_death_clip():
    from mounts.sdk.core.package import load

    try:
        SOURCE.locate()
    except SourceError as exc:
        pytest.skip(str(exc))
    with SOURCE.open_package(load("cosmic-elemental")) as catalog:
        _, name, *_ = actor_inheritance(catalog, "ai/superheavy/painelemental")
        model = parse(model_binding(catalog, name)[0].decode("utf-8-sig"))
        path = "md6/characters/painelemental/base/motion/death/ragdoll/hit_back/lower_body.md6anim"
        frames = parse_animation(catalog.body(catalog.find("anim", path))).frames
        clip, _ = _full_commands(model, path, path, frames, {}, None, {}, {}, {})
        events = [event.head[1].strip('"') for event in clip.all("event")]
        assert events.index("ae_aFBeginSync") < events.index("ae_startRagdoll")


@pytest.mark.mounted
def test_elemental_arms_and_cancels_each_stationary_death_ragdoll_at_its_authored_frames():
    from mounts.sdk.core.package import load
    from mounts.sdk.core.decl.decltext import unquote

    try:
        SOURCE.locate()
    except SourceError as exc:
        pytest.skip(str(exc))
    with SOURCE.open_package(load("cosmic-elemental")) as catalog:
        _, name, *_ = actor_inheritance(catalog, "ai/superheavy/painelemental")
        model = parse(model_binding(catalog, name)[0].decode("utf-8-sig"))
        checked = []
        for track in model.find("edit", "animEvents", "animEventMap").children:
            path = unquote(track.key)
            source = track.get("eventMap")
            if not source or not any(r.scalar("eventHandle") == '"ae_startRagdollOnNextDamage"' for r in source.children):
                continue
            frames = parse_animation(catalog.body(catalog.find("anim", path))).frames
            clip, ledger = _full_commands(model, path, path, frames, {}, None, {}, {}, {})
            arm, = [r for r in ledger if r.get("ragdoll_on_next_damage")]
            start, = [r for r in ledger if r["event"] == "ae_startRagdoll"]
            cues = [(event.value("frame"), unquote(event.head[1]), event.value("string")) for event in clip.all("event")]
            arm_at, start_at = str(math.floor(arm["frame"]+.5)), str(math.floor(start["frame"]+.5))
            arm_index = cues.index((arm_at, "ae_notify", '"snapmap+:ragdoll_on_damage"'))
            start_index = cues.index((start_at, "ae_startRagdoll", None))
            assert cues[arm_index-1][:2] == (arm_at, "ae_aFBeginSync")
            assert cues[start_index-1] == (start_at, "ae_notify", '"snapmap+:cancel_ragdoll_on_damage"')
            assert arm_index < start_index
            checked.append(path)
        assert len(checked) == 10 and all("/death/stationary/" in path for path in checked)


@pytest.mark.mounted
def test_elemental_turns_keep_rotation_and_evades_keep_their_source_condition():
    from mounts.sdk.core.package import load

    try:
        SOURCE.locate()
    except SourceError as exc:
        pytest.skip(str(exc))
    with SOURCE.open_package(load("cosmic-elemental")) as catalog:
        _, name, *_ = actor_inheritance(catalog, "ai/superheavy/painelemental")
        model = parse(model_binding(catalog, name)[0].decode("utf-8-sig"))
        turns = [f"turn_{angle}_{side}" for angle in (45, 90, 157, 180) for side in ("left", "right")]
        evades = [f"evade_{direction}" for direction in ("back", "forward", "left", "right")]
        for name in [*turns, *evades]:
            path = f"md6/characters/painelemental/base/motion/combat/{name}.md6anim"
            frames = parse_animation(catalog.body(catalog.find("anim", path))).frames
            clip, ledger = _full_commands(model, path, path, frames, {}, None, {}, {}, {})
            if name in turns:
                correction, = (r for r in ledger if r["event"] == "ae_animDeltaCorrection")
                assert correction["args"][-1] == ("float", "0")
                event = clip.find("event", correction["event"])
                assert event.value("aiAnimDCIdealPoint_t") == "IDEALPOINT_NONE"
                assert event.value("aiAnimDCIdealDir_t") == "IDEALDIR_TOENEMY"
                assert event.value("animEventBool_t") == "B_FALSE"
                assert event.value("frame") == str(math.floor(correction["frame"] + 0.5))
                assert len(correction["target_args"]) == 3
            else:
                gated = [r for r in ledger if "ai_pain_elemental_evade" in r.get("conditions", [])]
                assert len(gated) == 2
                assert all(r["reason"] == "requires source event conditions" and "target" not in r for r in gated)
                toggle, goal = sorted(gated, key=lambda r: r["frame"])
                assert toggle["event"] == "ae_animDeltaCorrectionSetFlags"
                assert toggle["args"][-1][1] == '"DC_FLAGS_OP_TOGGLE"'
                assert goal["event"] == "ae_animDeltaCorrection"
                assert round(toggle["frame"]) == round(goal["frame"])
                boundary_ms = {"evade_back": 381, "evade_right": 370}.get(name)
                if boundary_ms:
                    assert toggle["frame"] < boundary_ms * 30 / 1000 < goal["frame"]


@pytest.mark.parametrize(("mask", "operation", "emits"), [
    ("DC_ALLOW_LARGE_CORRECTION", "DC_FLAGS_OP_TOGGLE", True),
    ("DC_ALLOW_LARGE_CORRECTION", "DC_FLAGS_OP_CLEAR", False),
    ("DC_TRANSLATION_IGNORES_REMAINING_FRAMES", "DC_FLAGS_OP_TOGGLE", False),
    ("DC_ROTATION_IGNORES_REMAINING_FRAMES", "DC_FLAGS_OP_TOGGLE", False),
    ("DC_ROTATION_IGNORES_REMAINING_FRAMES DC_TRANSLATION_IGNORES_REMAINING_FRAMES", "DC_FLAGS_OP_TOGGLE", True),
])
def test_dark_ages_motion_flag_operation(mask, operation, emits):
    model = parse('{ edit = { animEvents = { animEventMap = { "clip" = { eventMap = { "key" = {'
                  ' eventHandle = "ae_animDeltaCorrectionSetFlags"; args = { num = 2;'
                  f' item[0] = {{ aiAnimDCFlags_t = "{mask}"; }} item[1] = {{ aiAnimDCFlagOp_t = "{operation}"; }}'
                  ' } } } } } } } }')
    clip, ledger = _full_commands(model, "clip", "clip", 12, {}, None, {}, {}, {})
    assert bool(clip.all("event")) == emits
    assert ("target" in ledger[0]) == emits


@pytest.mark.mounted
def test_mounted_correction_flags_only_emit_source_equivalent_toggles():
    try:
        SOURCE.locate()
    except SourceError as exc:
        pytest.skip(str(exc))
    with SOURCE.open() as catalog:
        _, model_name, *_ = actor_inheritance(catalog, "ai/superheavy/baron")
        model = parse(model_binding(catalog, model_name)[0].decode("utf-8-sig"))
        events = model.find("edit", "animEvents", "animEventMap")
        emitted = []
        refused = []
        for path in events.children:
            key = path.key.strip('"')
            if not any(row.scalar("eventHandle") == '"ae_animDeltaCorrectionSetFlags"' for row in path.get("eventMap").children):
                continue
            motion = parse_animation(catalog.body(catalog.find("anim", key)))
            clip, ledger = _full_commands(model, key, key, motion.frames, {}, None, {}, {}, {})
            for row in ledger:
                if row["event"] != "ae_animDeltaCorrectionSetFlags":
                    continue
                if "target" in row:
                    assert row["args"][-1][1] == '"DC_FLAGS_OP_TOGGLE"'
                    assert row["target_args"] == [("aiAnimDCFlags_t", row["args"][0][1].strip('"'))]
                    event = next(e for e in clip.all("event") if e.head[1] == '"ae_animDeltaCorrectionSetFlags"'
                                 and e.value("frame") == str(row["target_frame"]))
                    assert event.value("aiAnimDCFlags_t") == row["target_args"][0][1]
                    emitted.append(row)
                else:
                    refused.append(row["reason"])
        assert len(emitted) == 10
        assert refused.count("disabled in source") == 1
        assert refused.count("DOOM 2016 only toggles animation correction flags") == 1
        assert refused.count("source toggles an empty flag mask") == 2
        assert refused.count("DOOM 2016 links the rotation and translation remaining-frame flags") == 2


@pytest.mark.mounted
@pytest.mark.slow
def test_mounted_full_actor_preserves_web_slots_and_reactions(tmp_path):
    try:
        SOURCE.locate()
    except SourceError as exc:
        pytest.skip(str(exc))
    with SOURCE.open() as catalog:
        chain, model, *_ = actor_inheritance(catalog, "ai/superheavy/baron")
        actor = chassis.read_actor(catalog, chain)
        plan = combat.read_combat(catalog, chain, actor)
        r = write_full_animation(catalog, model, tmp_path, "test", 0x18c4, source_web=actor.animation_web,
                                 source_behavior=actor.behavior, requested_nodes=plan.animation_nodes,
                                 entity_damage=actor.entity_damage, twitch_pain="twitchpain/baron", event_mapper=plan.event_mapper,
                                 ragdoll_pose="animations/body_bind.md6anim")
        assert len(r["model_aliases"]) == 322
        assert len(r["clips"]) == 264 and len(r["unavailable"]) == 71
        assert len(r["shared_web_only"]) == 8
        assert len(r["event_only_clips"]) == 5 and set(r["event_only_clips"]) <= r["unavailable"].keys()
        assert len(r["level_archives"]) == 1
        cinematic = next(iter(r["level_archives"]))
        assert (tmp_path / r["clips"][cinematic]).with_suffix(".bmd6anim").is_file()
        assert set(r["unavailable"].values()) == {"no enabled body in the installed resource groups"}
        assert len(r["web_clip_slots"]) == 196 and len(r["requested_nodes"]) == 38
        assert not r["web_conversion"]["missing_nodes"] and not r["web_conversion"]["removed_edges"]
        assert all(r["requested_nodes"].values())
        native = parse_text((tmp_path / "meshes/body.md6.decl").read_text())
        pose = next(a for a in native.find("aliases").all("alias") if a.find("name").name == "misc/af_pose")
        assert pose.find("anim").name == "animations/body_bind.md6anim"
        events = [event for clip in native.find("events").all("anim") for event in clip.all("event")]
        for suffix, frames in (("300_left", [0, 12]), ("450_left", [0, 7, 17])):
            source, = (p for p in r["clips"] if p.endswith("/meleeforward_" + suffix + ".md6anim"))
            clip = native.find("events").find("anim", r["clips"][source])
            starts = [event for event in clip.all("event") if event.name == "ae_animDeltaCorrection"]
            assert [int(event.find("frame").name) for event in starts] == frames
            assert starts[0].find("aiAnimDCIdealDir_t").name == "IDEALDIR_ATTACK_TARGET"
            assert starts[1].find("aiAnimDCIdealPoint_t").name == "IDEALPOINT_X_SCALE_TO_ATTACK"
            assert clip.find("event", "ae_animDeltaCorrectionGoal").find("string").name == "arm_hand_lf"
        departure, = (p for p in r["clips"] if p.endswith("/idle_turn90left_to_walkforward.md6anim"))
        turns = [event for event in native.find("events").find("anim", r["clips"][departure]).all("event")
                 if event.name == "ae_animDeltaCorrection"]
        assert any(e.find("aiAnimDCIdealDir_t").name == "IDEALDIR_DEPARTURE_PATH_DIRECTION" and e.value("frame") == "20"
                   for e in turns)
        scaled = [row for batch in r["frame_commands"].values() for row in batch
                  if row["event"] == "ae_animDeltaCorrection" and row["args"][-1] == ("float", "0")
                  and row.get("reason", "").startswith("DOOM 2016 has no translationEndScale")]
        assert scaled and all(row["args"][0][1] != '"IDEALPOINT_NONE"' and "target" not in row for row in scaled)
        limit, = (row for batch in r["frame_commands"].values() for row in batch
                  if row["event"] == "ae_aDC_TranslationMinMaxCorrectionPerFrame")
        assert limit["target"] == "ae_aDC_TranslationMaxCorrectionPerFrame"
        assert limit["target_frame"] == 0
        max_offset = [float(v) for v in limit["target_args"][0][1].strip("() ").split()]
        assert max_offset == pytest.approx([9999 * UNITS_PER_METRE, 0, 0])
        gap, = (p for p in r["clips"] if p.endswith("/attack_gap_closer_combo.md6anim"))
        gap_clip = native.find("events").find("anim", r["clips"][gap])
        assert gap_clip.find("event", "ae_animDeltaCorrectionGoal").find("string").name == "gap_closer_attack_tag"
        assert {event.find("string").name for event in events if event.name == "ae_launchLoopEnd"} == {"arm_hand_lf", "arm_hand_rt"}
        tested = [tuple(a.name for a in event.all("string")) for event in events if event.name == "ae_testBounds"]
        assert ("head_part01_md", "head_part01_md") in tested and all("head" not in pair for pair in tested)
        faults = []
        for path, checks in (("meshes/body.md6.decl", (grammar.md6_rows, grammar.md6_blocks)),
                             ("decls/animweb/body.decl", (grammar.animweb,))):
            resource = grammar.parse((tmp_path / path).read_bytes())
            for check in checks:
                check(path, resource, faults)
        assert not faults
        groups = native.find("jointGroups")
        assert groups.find("damageGroup", "head").find("head_part01_md")
        assert groups.find("hitTestGroup", "head") and groups.find("twitchGroup", "chest")
        assert not groups.find("hitTestGroup", "leader_shield")
        assert "CONFLICTING_HIT_MAPPING" not in r["unmapped_joint_groups"]
        w = parse_text((tmp_path / "decls/animweb/body.decl").read_text())
        def node(path):
            sub, state = path.split("/")
            return w.find("subWebs").find("subWeb", sub).find("node", state)
        assert node("editor/idle")
        for name, sources in r["web_clip_slots"].items():
            slots = [a.find("name").name for t in node(name).find("blendTrees").all("tree") for a in t.find("anims").all("alias")]
            assert slots == [r["clips"][s] for s in sources]
        death = node("death/death").find("blendTrees").find("tree")
        assert {g.name for g in death.all("tagGroup")} == {"type", "part", "direction", "startingInjury", "source"}
        assert "Filter( startingInjury" in death.value("blendEq") and death.find("tagGroup", "startingInjury").find("tag", "notinjured")
        # CheckPainAnim falls back to the injured state and body part when the damage has no specific clip.
        for path in ("falter/hands_front", "falter/hands_moving_front", "falter_heavy/hands_front"):
            tree = node(path).find("blendTrees").find("tree")
            assert tree.find("tagGroup", "injuredState").find("tag", "not_injured")
            groups = [set(a.find("tags").head[1:]) for a in tree.find("anims").all("alias")]
            assert any({"chest", "not_injured"} <= tags for tags in groups)
            assert any({"src_melee", "chest", "not_injured"} <= tags for tags in groups) == path.startswith("falter_heavy/")
        assert r["twitch_selection"]["native_joint_rows"] == 52 and not r["twitch_selection"]["unresolved_aliases"]
        selection = r["pain_selection"]
        assert set(selection["native"]) == {"PAIN_FALTER", "PAIN_PUSHBACK", "PAIN_STUN", "PAIN_STUN_LOOP"}
        assert len(selection["native"]["PAIN_STUN"]) == 2
        assert set(selection["reflected_hit_on_enter"]) == {"PAIN_STUN", "PAIN_STUN_LOOP", "PAIN_FALTER", "PAIN_DAZE", "PAIN_PUSHBACK"}
        assert all(rows[0]["key"] == "pain_type" and rows[0]["within_ms"] == 500
                   for rows in selection["reflected_hit_on_enter"].values())
        assert selection["cycle_hosts"]["PAIN_STUN_LOOP"] == "DOOM 2016 native stun_loop in electrocute"
        assert not selection["unsupported"]
        daze = r["pain_selection"]["cycles"]["PAIN_DAZE"]
        assert {(row["enter"], tuple(row["context_flags"])) for row in daze} == {
            ("stagger/hands_front_into", ()), ("stagger/from_leap", ("AICONTEXT_AIRBORNE",))}
        assert all(row["loop"] == "stagger/loop_stagger" and row["exit"] == "stagger/out_stagger" for row in daze)
        assert set(r["pain_selection"]["disabled_links"]) == {"root_To_stagger", "root_To_falter_light"}
        pain = parse((tmp_path / (r["pain_graph"] + ".decl")).read_text())
        subgraphs = pain.find("edit", "subGraphs").children
        assert len(subgraphs) == 4
        stun = next(sg for sg in subgraphs if sg.scalar("object", "object", "painType") == '"PAIN_STUN_LOOP"')
        assert stun.scalar("object", "object", "subwebName") == '""'
        entrances = {(n.scalar("object", "object", "motionDir"), n.scalar("object", "object", "contextFlags")):
                     n.scalar("object", "object", "anims", "item[0]", "webNode") for n in stun.get("nodes").children}
        for direction in ('""', '"front"'):
            assert entrances[direction, '""'] == '"decls/animweb/body/electrocute/into"'
            assert entrances[direction, '"AICONTEXT_AIRBORNE"'] == '"decls/animweb/body/electrocute/from_leap"'
        response = r["twitch_selection"]["damage_response"]
        assert [v[0] for v in response if isinstance(v[0], float)] == [1000, 2500, 4500, 7000, 11000]
        assert [v[1] for v in response if isinstance(v[0], float)] == pytest.approx([.2,.4,.6,.8,1])
        assert len([v for v in response if isinstance(v[0], str) and v[1] == pytest.approx(.1)]) == 9
        assert set(r["twitch_selection"]["unmapped_detail"]) == {"info.backoffAlpha", "info.maxCurrentAlpha", "info.maxPlaying"}
        from mounts.doom_dark_ages.darkages import sync_host
        from mounts.sdk.doom2016.modfolder.stock2016 import StockIndex
        from mounts.sdk.doom2016.snapmap.stock import StockText
        from mounts.sdk.local_paths import resolve_local_path
        stock = StockText(StockIndex(resolve_local_path("DOOM_INSTALL")))
        donor = stock.merged("entitydef/ai/demon/baron_coop")
        behavior = tmp_path / "decls/aibehavior/behavior.decl"
        behavior.parent.mkdir(parents=True, exist_ok=True)
        behavior.write_text("{ edit = {} }", encoding="utf-8")
        actor = donor.copy()
        window = sync_host.stagger(stock, donor, actor, tmp_path, r)
        assert r["pain_selection"]["disabled_pain_types"] == ["PAIN_FALTER_LIGHT", "PAIN_STAGGER", "PAIN_STAGGER_VULNERABLE"]
        reference, = window["threat_tables"]
        assert reference == "decls/aithreatmanagement/threat/baron"
        assert actor.scalar("edit", "aiConstants", "threatManagementDecls", "item[0]", "decl") == f'"{reference}"'
        original = stock.merged("aithreatmanagement/threat/baron").get("edit")
        effective = parse((tmp_path / (reference + ".decl")).read_text()).get("edit")
        from mounts.doom_dark_ages.darkages.read.presentation import items
        for mapping in ("defaultMapping", *(f"item[{i}]" for i in range(len(items(original.get("mappings")))))):
            path = ("mappings", mapping) if mapping != "defaultMapping" else (mapping,)
            rows = (*path, "table", "reactions")
            expected = [row for row in items(original.find(*rows))
                        if row is None or row.scalar("reaction") != '"PAIN_FALTER_LIGHT"']
            assert [write(row) if row else None for row in items(effective.find(*rows))] == [
                write(row) if row else None for row in expected]
        # The shared enemy contract appends native stun sources after the donor rows.
        from mounts.sdk.doom2016.snapmap.enemy_contract import PLASMA, TENDRILS
        donor_rows = items(original.get("mappings"))
        added = items(effective.get("mappings"))[len(donor_rows):]
        existing = {row.scalar("damageDecl") for row in donor_rows}
        assert [row.scalar("damageDecl") for row in added] == [
            f'"{name}"' for name in TENDRILS + PLASMA if f'"{name}"' not in existing]
        for row in added:
            assert row.scalar("table", "reactions", "item[0]", "reaction") in ('"PAIN_STUN"', '"PAIN_STUN_LOOP"')
        assert window["looped_poses"] == {"stagger/front": {"enter": "stagger/hands_front_into",
            "loop": "stagger/loop_stagger", "exit": "stagger/out_stagger", "hold_ms": 2500}}
        assert not window["unresolved_short_poses"]
        emitted = parse((tmp_path / (r["pain_graph"] + ".decl")).read_text())
        sub = next(g for g in emitted.find("edit", "subGraphs").children
                   if g.scalar("object", "object", "painType") == '"PAIN_STAGGER_VULNERABLE"')
        poses = {row.scalar("webNode"): row.scalar("painFlags") for row in sync_host._walk(sub) if row.get("webNode")}
        assert poses['"decls/animweb/body/stagger/hands_front_into"'] == '"PAINFLAG_USE_LOOP_STAGGER"'
        assert all("PAINFLAG_USE_LOOP_STAGGER" not in poses[f'"decls/animweb/body/stagger/{side}"']
                   for side in ("left", "right", "back"))
        all_nodes = {f"{group.name}/{n.name}": n for group in w.find("subWebs").all("subWeb") for n in group.all("node")}
        def no_pose_comparison(_):
            raise AssertionError("A direct animation edge already identifies the source loop")
        entry = "stagger/hands_moving_front_into"
        assert sync_host._held_stagger(entry, [], daze, all_nodes, no_pose_comparison)[0] == entry
        (tmp_path / (r["pain_graph"] + ".decl")).write_text(write(pain))
        no_cycle = sync_host.stagger(stock, donor, donor.copy(), tmp_path, {**r, "pain_selection": {}})
        # Stun mappings still need a local table when no stagger cycle is available.
        assert no_cycle["threat_tables"] == [reference]
        assert no_cycle["unresolved_short_poses"]["PAIN_STAGGER_VULNERABLE"]["stagger/front"]["longest_clip_ms"] == 733
        assert not no_cycle["looped_poses"]
        throw = next(s for s in r["clips"] if s.endswith("/combat/throw.md6anim"))
        release = [e for e in r["frame_commands"][throw] if e["event"].startswith("ae_throwProjectile")]
        assert any(e.get("target_frame") == 5 and e["event"].endswith("StoreInBB") for e in release)
        assert any(e.get("reason") == "disabled in source" and e["frame"] == 5 for e in release)
        conditional = [e for batch in r["frame_commands"].values() for e in batch if e.get("conditions")]
        assert conditional and all("target" not in e for e in conditional)
        for name in ("hands_combat/idle", "hands_melee/meleeforward_150_right", "falter/hands_front", "death/death"):
            source = r["web_clip_slots"][name][-1]
            clip = parse_animation(catalog.body(catalog.find("anim", source)))
            cooked = parse_container((tmp_path / r["clips"][source]).with_suffix(".bmd6anim").read_bytes())
            src, dst = AnimBlob(clip.r1_blob(0, "<"), "<"), AnimBlob(cooked["blob"], ">")
            assert (dst.h["numFrames"], dst.h["frameRate"]) == (clip.frames, clip.rate)
            for frame in (0, clip.frames // 2, clip.frames - 1):
                sr, st = decode_frame(src, frame, "msb_stored", "contiguous")
                dr, dt = decode_frame(dst, frame, "msb_stored", "contiguous")
                assert sr.keys() == dr.keys() and st.keys() == dt.keys()
                for joint, rotation in sr.items():
                    assert abs(sum(a*b for a,b in zip(rotation,dr[joint]))) >= math.cos(math.radians(.006)/2)
                for joint, origin in st.items():
                    assert dt[joint] == pytest.approx([v * UNITS_PER_METRE for v in origin], abs=.002)
