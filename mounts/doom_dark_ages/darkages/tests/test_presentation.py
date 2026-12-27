import json
import struct
from types import SimpleNamespace

import numpy as np
import pytest

from mounts.sdk.core import paths
from mounts.sdk.core.decl.decltext import parse, unquote
from mounts.sdk.core.sources import SourceError
from mounts.doom_dark_ages.darkages import effects
from mounts.doom_dark_ages.darkages.read.presentation import items
from mounts.sdk.doom2016.units import UNITS_PER_METRE
from mounts.doom_dark_ages.darkages.extract import actor_inheritance, model_binding
from mounts.doom_dark_ages.darkages.gore import _wrapped, Tile
from mounts.doom_dark_ages.darkages.read.mesh import default_surfaces, load_rigged_lod0
from mounts.doom_dark_ages.darkages.read.presentation import actor_edit
from mounts.doom_dark_ages.darkages.source import SOURCE
from mounts.sdk.doom2016.image import bimage
from mounts.sdk.doom2016.sound import hirc_v113 as h
from mounts.sdk.doom2016.vt import mega2
from mounts.sdk.doom2016.model import bmodel, dmodel
from mounts.sdk.doom2016.model.fragments import support_hull

pytestmark = pytest.mark.mounted


@pytest.fixture(scope="module")
def catalog():
    try:
        SOURCE.locate()
    except SourceError as exc:
        pytest.skip(str(exc))
    with SOURCE.open() as mounted:
        yield mounted


@pytest.fixture
def decoder():
    """The cooked bank converts the source WEMs through the machine-local Wwise decoder."""
    from mounts.doom_dark_ages.darkages.audio import DECODER_MISSING, decoder_available

    if not decoder_available():
        pytest.skip(DECODER_MISSING)


def test_unlit_particle_retains_separate_palette_and_opacity(catalog, tmp_path):
    from mounts.doom_dark_ages.darkages.particles import _texture
    from mounts.doom_dark_ages.darkages.read.presentation import edit, stage_material
    from mounts.sdk.doom2016.graphics.looks import parse_particle_look

    particle = edit(catalog, "particle", "character/lostsoul/angry_state")
    stage = items(particle.get("stages"))[10]
    gradient = stage.find("color", "colorGradient")
    material = stage_material(stage)
    texture = ("images/reference.tga", (4, 8))

    def cook():
        limits = {}
        name = _texture(catalog, material, stage, tmp_path, 1.5, limits, texture)
        text = (tmp_path / (name + ".decl")).read_text()
        assert "transmap\timages/reference.tga" in text
        return parse_particle_look(text), limits

    def pixels(look):
        from pathlib import Path
        image = bimage.parse((tmp_path / Path(look.colourramp).with_suffix(".bimage")).read_bytes())
        assert (image.width, image.height, image.fmt) == (8, 8, bimage.FMT_RGBA8)
        return np.frombuffer(image.mips[0].data, dtype=np.uint8).reshape(8, 8, 4)

    look, limits = cook()
    assert not limits and look.glow == 1.5 and look.colourrampspace == "srgb"
    source = pixels(look)
    assert source[0, :, :].tolist() == [[105,35,0,255], [121,41,0,255], [138,47,0,255],
        [154,54,0,255], [171,58,0,255], [189,60,0,255], [210,68,0,255], [236,85,0,255]]
    assert (source == source[0, :, :]).all()
    gradient.set("sourceChannel", '"PGRADIENT_MAP_MODE_ALPHA"')
    assert np.array_equal(pixels(cook()[0]), source.swapaxes(0, 1))
    items(gradient.find("gradient", "points"))[0].get("color").set("a", "0.125")
    assert pixels(cook()[0])[0, 0, 3] == 32
    gradient.set("sourceChannel", '"unknown"')
    look, limits = cook()
    assert look.colourramp is None and "color.colorGradient" in limits


@pytest.mark.slow
@pytest.mark.parametrize("actor,expected", [("ai/superheavy/baron", (54, 18)), ("ai/heavy/hellknight", (61, 19))])
def test_wounds_bind_real_cut_and_cap_to_source_damage_group(catalog, actor, expected):
    p = effects.read_presentation(catalog, actor)
    definition, mesh = model_binding(catalog, p.model)
    skeleton, draws = load_rigged_lod0(catalog, catalog.find("baseModel", mesh))
    native = effects.gore_surfaces(p, draws, default_surfaces(draws, definition.decode()), catalog=catalog)
    assert len(native) <= 64
    assert len(native) == expected[0]
    required = {name for members in p.kits[2].values() for name in members} | native.source_defaults
    assert sum(len(s.indices) for s in native) == sum(len(s.indices) for s in draws
            if s.name in required or s.name.split("$", 1)[0] in required)
    with paths.work_directory() as output:
        audio = SimpleNamespace(receipt={"events": []})
        result = effects.write_presentation(catalog, p, output, "12345678", parse(definition.decode()), skeleton, native, audio)
        figure = result.receipt["actor_ragdoll"]
        assert (output / (result.figure + ".decl")).is_file()
        assert (output / "animations/body_bind.bmd6anim").is_file()
        assert figure["bodies"] == (17 if actor == "ai/superheavy/baron" else 18)
        assert len(figure["constraints"]) == figure["bodies"] - 1
        assert max(r["bind_anchor_difference_m"] for r in figure["constraints"]) < 0.002
        if actor == "ai/superheavy/baron":
            assert (output / (result.actor_fx + ".decl")).is_file()
            routes = {(r["particle"], tuple(r["tags"]), r["duration"], len(r["events"]))
                      for r in result.receipt["actor_fx"] if "tags" in r}
            assert ("character/baron/baron_attack_fireball_burst", ("fx_fire_wrist_l",), .9, 3) in routes
            flames = {r[1:] for r in routes if r[0] == "character/baron/baron_attack_fireball_flames"}
            assert flames == {(("fx_hand_right", "fx_arm_right", "fx_forearm_right"), .35, 11),
                              (("fx_fire_wrist_l", "fx_fire_wrist_r", "fx_hand_left", "fx_hand_right"), .4, 24)}
            assert len(result.receipt["gib_entities"]) == 6
            for key in result.receipt["gib_entities"]:
                text = (output / ("meshes/gibs/" + key + ".md6.decl")).read_text()
                assert 'event "ae_aFStart"' in text and 'event "ae_startRagdoll"' not in text
        assert len(p.fragments) == (12 if actor == "ai/superheavy/baron" else 42)
        full = next(row for row in result.gore_expected["wounds"] if "WOUND_FLAGS_FULLBODY_GIB" in row["flags"]
                    and row["types"] == ["GORETYPE_FULL_BODY_GIBS"])
        assert full["source_types"] == ["GORETYPE_FBG_SUPERHEAVY" if actor == "ai/superheavy/baron" else "GORETYPE_FBG_HEAVY"]
        emitted = {x["target"]: x for x in result.receipt["breakable_models"] if x.get("target")}
        assert emitted
        for entity, proof in emitted.items():
            name = entity.removeprefix("entities/")
            body = (output / ("meshes/" + name + ".dmodel")).read_bytes()
            obj = dmodel.parse(body)
            assert dmodel.emit(obj) == body
            assert len(obj.hulls) == len(proof["pieces"])
            assert len(obj.surfaces) == 1 and obj.surfaces[0].material == "mods/12345678/body/wound_caps"
            assert len(obj.surfaces[0].indices) == 3*proof["source_triangles"]
            assert (output / ("decls/breakable/" + name + ".decl")).is_file()
            entity_def = parse((output / (entity + ".decl")).read_text())
            assert unquote(entity_def.scalar("edit", "renderModelInfo", "model")) == entity + ".break"
        for wound in result.gore_expected["wounds"]:
            for sphere in wound["spheres"]:
                idx = skeleton.joint_names.index(sphere["joint"])
                bind = np.asarray(skeleton.inverse_bind[idx]).reshape(3, 4)
                np.testing.assert_allclose(bind @ [*(np.array(sphere["centre"]) / UNITS_PER_METRE), 1],
                                           sphere["offset_m"], atol=1e-6)
        converted = [r for r in result.receipt["wounds"].values() if r["status"] == "wound-geometry"]
        assert len(converted) == expected[1]
        for wound in converted:
            target = parse((output / (wound["target"] + ".decl")).read_text()).get("edit")
            assert set(wound["mesh_kits"]) <= set(native.kits)
            assert wound["skin_hides"] and set(wound["skin_hides"]) <= native.default_draws
            assert int(target.scalar("visuals", "clippingSpheres", "num")) > 0
            spawns = target.find("spawning", "spawnBreakables")
            if wound.get("breakables"):
                assert {unquote(s.scalar("entityDef")) for s in items(spawns)} == set(wound["breakables"])
                assert all(emitted[unquote(s.scalar("entityDef"))]["tag"] == unquote(s.scalar("fxTagJoint"))
                           for s in items(spawns))
            assert json.loads(target.scalar("damageRequirements", "damageGroups", "item[0]")) in wound["damage_groups"]


def test_detailed_fragment_collision_encloses_all_source_points():
    points = np.random.default_rng(52).normal(size=(3000, 3)) @ np.array([[.4, .1, .3], [.1, 1., -.2], [1., .1, .4]])
    hull, center, _ = dmodel.piece_hull(support_hull(points))
    normals = np.asarray(hull.planes)
    distances = (points - np.asarray(center)) @ normals[:, :3].T
    assert np.max(distances + normals[:, 3]) < .0001
    assert len(hull.verts) <= 32 and len(hull.edges) <= 32 and len(hull.planes) <= 12


def test_four_lod_external_gib_loads_original_lod_zero(catalog):
    name = "characters/baron/gore/gibs/baron_gibs_lf_fbg_lower_chunk_base"
    _, mesh = model_binding(catalog, name)
    skeleton, draws = load_rigged_lod0(catalog, catalog.find("baseModel", mesh))
    assert len(skeleton.joint_names) == 11
    assert len(draws) == 6 and all(len(d.indices) for d in draws)
    sample = next(d for d in draws if (d.uvs < 0).any())
    tile = Tile(0, 0, 1024, 2048, (2, 2))
    mapped = _wrapped(sample, tile)
    uv = (mapped.uvs[mapped.indices] * mega2.SQ_TEXELS - mega2.PAGE / 2) / [tile.width, tile.height]
    original = sample.uvs[sample.indices]
    delta = (uv - original).reshape(-1, 3, 2)
    np.testing.assert_allclose(delta, np.broadcast_to(delta[:, :1], delta.shape), atol=1e-6)
    np.testing.assert_allclose(delta, np.rint(delta), atol=1e-6)


def test_native_audio_event_reaches_embedded_media_and_editor(catalog, decoder):
    from mounts.doom_dark_ages.darkages.interactions import read_executions
    from mounts.doom_dark_ages.darkages.read.sound import SoundBanks, GENERATOR_PARAMETERS
    from mounts.doom_dark_ages.darkages.sync_assets import sound_events
    from mounts.sdk.doom2016.sound.ids import canonical_id

    p = effects.read_presentation(catalog, "ai/superheavy/baron")
    source = actor_edit(catalog, actor_inheritance(catalog, "ai/superheavy/baron")[0])
    selected = sound_events(catalog, read_executions(catalog, source))
    with paths.work_directory() as output:
        flight = "play_ai_cosmic_baron_throw_fly_loop"
        audio = effects.write_audio(catalog, p, output, "12345678", sync_events=selected, projectile_events=(flight,))
        cues = {e["source"] for e in selected}
        assert len(selected) == 49 and len(cues) == 18
        assert any(n.startswith("stop_") for n in cues)
        assert {n: audio.sound_refs[n] for n in cues} == audio.receipt["execution_sounds"]
        assert all((output / (audio.sound_refs[n] + ".decl")).is_file() for n in cues)
        chunks = dict(h.walk_bank((output / audio.receipt["bank"]).read_bytes()))
        c = h.Cursor(chunks[b"HIRC"])
        objects = {}
        for _ in range(c.u32()):
            kind, payload = c.u8(), c.take(c.u32())
            if kind in (5, 7):
                parse_container = h.parse_random_sequence_container if kind == 5 else h.parse_actor_mixer
                assert set(parse_container(payload).children) <= objects.keys()
            objects[int.from_bytes(payload[:4], "little")] = kind, payload
        c.exact()
        banks = SoundBanks(SOURCE.locate() / "base/sound/soundbanks/pc")
        def db(word):
            return struct.unpack("<f", struct.pack("<I", word))[0]
        for cue in sorted(c for c in cues if c.startswith("play_")):
            graph = banks.graph(cue, [])
            voices = [(k, obj) for k, obj in graph.items() if obj["kind"] == "sound"]
            assert voices
            for key, obj in voices:
                node = obj["node"]
                while not node["bus"]:
                    node = graph[node["parent"]]["node"]
                auxiliary = cue == "play_gk_gauntlet_impact" and obj["plugin"] in GENERATOR_PARAMETERS
                assert node["bus"] == (0x2cf98b33 if auxiliary else 0x6ffb49ac)
                emitted = h.parse_sound(objects[canonical_id("sound", "12345678_actor", str(key))][1]).node
                gain = next(db(p.raw_value) for p in emitted.properties if p.property_id == 0)
                assert gain == pytest.approx(db(obj["node"]["props"].get(0, (0,))[0]) + (-32 if auxiliary else -31))
                assert emitted.output_bus_id == h.fnv1_32("SFX_NPC_Weapon" if auxiliary else "SFX_Player_Glorykill")
        event = h.parse_event(objects[h.fnv1_32("play_" + flight)][1])
        actions = [h.parse_action_full(objects[key][1]) for key in event.action_ids]
        seek, = [action for action in actions if action.action_type == 0x1E03]
        assert seek.target_id in objects and seek.seek_relative == 1
        assert seek.seek_raw == (0x3F000000, 0xBE99999A, 0x3E99999A)
        assert any(action.action_type == 0x0403 for action in actions)
        silence = [h.parse_sound(data) for kind, data in objects.values() if kind == 2
                   and h.parse_sound(data).plugin_id == 0x650002]
        assert silence and "play_silence_golden" not in audio.receipt["incomplete"]
        for sound in silence:
            kind, data = objects[sound.source_id]
            assert kind == h.T_FX_CUSTOM
            generator = h.parse_fx_custom(data)
            assert generator.plugin_id == sound.plugin_id
            assert struct.unpack("<fff", generator.parameters) == pytest.approx((.1, 0, 0))
        gib = h.parse_event(objects[h.fnv1_32("play_play_gk_gore_gibs_large")][1])
        actions = [h.parse_action_full(objects[key][1]) for key in gib.action_ids]
        assert any(a.action_type == 0x102 and a.target_id in objects for a in actions)
        media = {k: chunks[b"DATA"][off:off+n] for k, off, n in struct.iter_unpack("<III", chunks[b"DIDX"])}
        def walk(key):
            kind, payload = objects[key]
            if kind == 4:
                return set().union(*(walk(k) for k in h.parse_event(payload).action_ids))
            if kind == 3:
                return walk(h.parse_action_full(payload).target_id)
            if kind == 5:
                playlist = h.parse_random_sequence_container(payload).playlist
                return set().union(*(walk(item.play_id) for item in playlist))
            assert kind == 2
            return {h.parse_sound(payload).source_id}
        actor, tile = parse('{ edit = {} }'), parse('{ edit = {} }')
        effects.apply_audio(actor, tile, audio)
        for field in ("selectedEvent", "placedEvent"):
            cue = unquote(tile.scalar("edit", "eventInfo", field, "sound"))
            assert cue.startswith("sounds/")
            ids = walk(h.fnv1_32("play_" + cue.split("/")[-1]))
            assert ids and all(media[k][:4] == b"RIFF" for k in ids)
        assert audio.editor["selectedEvent"] != audio.editor["placedEvent"]
        assert len(audio.receipt["mounted_languages"]) == 11
        assert "any mounted Wwise bank" in audio.receipt["unavailable"]["play_baron_swipe"]
        assert "play_ai_vox_cosmic_baron_pain" in audio.receipt["events"]


def test_toybox_uses_mounted_actor_sound_when_voice_table_events_are_missing(catalog, decoder):
    from mounts.doom_dark_ages.darkages.audio import _preview_one_shot
    from mounts.doom_dark_ages.darkages.read.sound import SoundBanks

    with SOURCE.open("game/dlc/m17_ice_hell/m17_ice_hell") as mounted, paths.work_directory() as output:
        actor = effects.read_presentation(mounted, "ai/superheavy/painelemental")
        audio = effects.write_audio(mounted, actor, output, "12345678")
        cue = "play_ai_pain_elemental_vox_attack_heavy"
        assert audio.editor == {"selectedEvent": "sounds/" + cue, "placedEvent": "sounds/" + cue}
        entity = parse('{ edit = {} }')
        effects.apply_audio(entity, parse('{ edit = {} }'), audio)
        death = entity.find("edit", "aiEditable", "death", "deathSounds")
        assert death.scalar("num") == "2" and not audio.receipt["unavailable_death_sounds"]
        assert unquote(death.scalar("item[0]", "soundShader")) == "sounds/play_ai_pain_elemental_vox_death"
        assert unquote(death.scalar("item[1]", "damageType")) == "damage/zion/melee/sync_kill"
        assert unquote(death.scalar("item[1]", "soundShader")) == "sounds/play_silence_golden"
        assert (output / ("sounds/" + cue + ".decl")).is_file()
        chunks = dict(h.walk_bank((output / audio.receipt["bank"]).read_bytes()))
        assert chunks[b"DATA"] and struct.pack("<I", h.fnv1_32("play_" + cue)) in chunks[b"HIRC"]
        banks = SoundBanks(SOURCE.locate() / "base/sound/soundbanks/pc")
        assert _preview_one_shot(banks.graph(cue))
        assert not _preview_one_shot(banks.graph("play_ai_tad_lost_soul_slayer_idle_lp"))
        assert not _preview_one_shot(banks.graph("play_silence_golden"))


def test_execution_impact_bank_keeps_switches_and_modulated_bass(catalog, decoder):
    from mounts.doom_dark_ages.darkages.audio import _bank
    from mounts.doom_dark_ages.darkages.read.sound import SoundBanks, SINE_PLUGIN
    from mounts.sdk.doom2016.sound.ids import canonical_id

    banks = SoundBanks(SOURCE.locate() / "base/sound/soundbanks/pc")
    missing = []
    graphs = {cue: banks.graph(cue, missing) for cue in ("play_gk_gauntlet_impact", "play_gk_mace_impact")}
    assert not missing
    with paths.work_directory() as output:
        _bank(banks, graphs, output, "12345678")
        cur = h.Cursor(dict(h.walk_bank((output / "sounds/actor.bnk").read_bytes()))[b"HIRC"])
    objects = {}
    for _ in range(cur.u32()):
        kind, payload = cur.u8(), cur.take(cur.u32())
        objects[int.from_bytes(payload[:4], "little")] = (kind, payload)
    cur.exact()
    for graph in graphs.values():
        for key, obj in graph.items():
            if obj["kind"] == "switch":
                container = h.parse_switch_container(objects[canonical_id("container", "12345678_actor", str(key))][1])
                remap = dict(zip(obj["children"], container.children, strict=True))
                assert container.group_id == obj["group_id"] and container.default_switch == obj["default_switch"]
                assert container.switch_groups == tuple((s, tuple(remap[c] for c in cs)) for s, cs in obj["groups"])
            if obj["kind"] == "fx_custom" and obj["plugin"] == SINE_PLUGIN:
                generator = h.parse_fx_custom(objects[canonical_id("fx_custom", "12345678_actor", str(key))][1])
                assert generator.parameters == obj["parameters"] and len(generator.rtpcs) == 1
                dst, = generator.rtpcs
                control, accumulation, parameter, curve, scaling, points = obj["curves"][0]
                assert (dst.rtpc_type, dst.accumulation, dst.parameter_id, dst.curve_id, dst.scaling) == (2, accumulation-1, parameter, curve, scaling)
                assert dst.points == tuple(h.GraphPoint(*p) for p in points)
                kind, raw = objects[dst.rtpc_id]
                assert kind == h.T_ENVELOPE
                env = h.parse_envelope(raw)
                assert {p.property_id: p.raw_value for p in env.properties} == {k: v[0] for k,v in graph[control]["props"].items()}
    assert sum(k == h.T_SWITCH_CONTAINER for k, _ in objects.values()) == 2


def test_projectile_stages_reference_cooked_source_images(catalog):
    name = "projectile_ent/ai/baron/ball"
    actor = actor_edit(catalog, actor_inheritance(catalog, name)[0])
    with paths.work_directory() as output:
        result = effects.projectile_presentation(catalog, output, name, actor, None)
        assert result["fx_decl"] and len(result["inputs"]) == 2
        folders = list((output / "images").rglob("*.bimage"))
        assert folders and all(bimage.parse(f.read_bytes()).mips for f in folders)
        assert not list(output.rglob("*.tga"))


def test_projectile_updates_only_affect_connected_readers(catalog):
    from mounts.doom_dark_ages.darkages.read.projectilefx import actions

    cases = [
        ("baron/ball", "ai/baron_fireball_projectile", 1000, .001),
        ("baron/cursed_fireball", "ai/baron_fireball_projectile", 1000, .001),
        ("baron/cursed_fireball_b", "ai/baron_fireball_projectile", 1000, .001),
        ("baron/king_ball", "ai/baron_fireball_projectile", 1000, .001),
        ("baron/cursed_fireball_grid_parent", "common/basic_projectile", 1500, .1),
    ]
    for entity, graph, duration, end in cases:
        actor = actor_edit(catalog, actor_inheritance(catalog, "projectile_ent/ai/" + entity)[0])
        entry = next(e for e in items(actor.get("logicFXList")) if unquote(e.scalar("decl")) == graph)
        operations, omitted = actions(catalog, graph, entry, actor=actor)
        travel = next(o for o in operations if o.get("particle") and o["phase"] == "travel")
        update, = travel["updates"]
        assert update["scalar"] == "glow" and update["consumers"] == []
        assert update["input"] == [0, duration] and update["output"] == pytest.approx([1, end])
        assert "no source stages" in update["status"]
        assert not any(o.get("updates") for o in operations if o["phase"] == "impact")
        assert not omitted
        if graph == "ai/baron_fireball_projectile":
            shake, = [o["shake"] for o in operations if "shake" in o]
            assert shake["phase"] == "impact" and shake["strength"] == 1 and shake["causer"] == "local player"
            assert shake["profile"] == "advancedscreenviewshake/characters/generic/medium_hit"
        else:
            assert [(o["phase"], o["inactive"]) for o in operations if "inactive" in o] == [
                ("stick", "source projectile does not stick on contact")]
    graph = "ai/battleknight_axe_linear"
    for entity in ("projectile_absorb", "projectile_reflected"):
        actor = actor_edit(catalog, actor_inheritance(catalog, "projectile_ent/ai/baron/" + entity)[0])
        entry = next(e for e in items(actor.get("logicFXList")) if unquote(e.scalar("decl")) == graph)
        operations, omitted = actions(catalog, graph, entry)
        assert not omitted
        assert [u["status"] for op in operations for u in op.get("updates", ())] == ["no update callback connected"]


def test_stick_policy_uses_effective_source_flags(catalog):
    from mounts.doom_dark_ages.darkages.read.projectilefx import sticks_on_contact

    for name, expected in (("ai/baron/cursed_fireball_grid_parent", False), ("ai/arachnotron/grenade_ent", True),
                           ("player/rail_spike_base", True), ("player/rail_spike_blackjack", False)):
        source = actor_edit(catalog, actor_inheritance(catalog, "projectile_ent/" + name)[0])
        assert sticks_on_contact(source) is expected


def test_advanced_shake_uses_mounted_spline_and_local_view(catalog):
    name = "projectile_ent/ai/baron/ball"
    actor = actor_edit(catalog, actor_inheritance(catalog, name)[0])
    with paths.work_directory() as output:
        result = effects.projectile_presentation(catalog, output, name, actor, None)
        receipt, = result["shakes"]
        event, = [row for row in items(parse((output / (result["fx_decl"] + ".decl")).read_text()).find("edit", "editEvents"))
                  if row.scalar("type") == '"FX_SCREEN_SHAKE"']
        assert [unquote(row.value) for row in items(event.get("startCondition"))] == ["FX_PROJECTILE_EXPLODE"]
        assert event.scalar("duration") == "0.4" and event.scalar("distance") == "-1"
        assert np.float32(event.scalar("fadeStartDistance")) == np.finfo("float32").max
        ref = unquote(event.scalar("screenShakeParms", "advancedShakeDecl"))
        profile = parse((output / (ref + ".decl")).read_text()).get("edit")
        assert receipt["target_profile"] == ref
        assert profile.scalar("shakeTimeMS") == "400" and profile.get("translationShakeParam") is None
        rotation = profile.get("rotationShakeParam")
        assert rotation.scalar("minFrequencyHz") == rotation.scalar("maxFrequencyHz") == "12"
        assert [float(rotation.scalar("scale", axis, default="0")) for axis in "xyz"] == pytest.approx([0, 1.8, 1.25])
        table = unquote(rotation.scalar("amplitudeTable"))
        assert receipt["target_tables"] == [table]
        assert (output / (table + ".decl")).read_text().strip() == (
            "{ clamp spline min -150 max 10 left 0 right 1 { 0:1, 0.270207882:0.93744415, "
            "0.680138588:0.580875754, 1:0.185880244 } }")


def test_spread_shot_uses_elapsed_flight_time_for_system_scale(catalog):
    import re

    name = "projectile_ent/ai/cacodemon/bile_spread_shot"
    actor = actor_edit(catalog, actor_inheritance(catalog, name)[0])
    with paths.work_directory() as folder:
        result = effects.projectile_presentation(catalog, folder, name, actor, None)
        assert not result["graphs"][0]["untranslated"]
        update, = result["inputs"][0]["updates"]
        assert update["property"] == "SCALE" and update["duration_ms"] == 1000
        assert update["output"] == [0, 1.5] and update["target_duration_ms"] == 7000
        assert update["target_scale_floor"] == .0001
        fx = items(parse((folder / (result["fx_decl"] + ".decl")).read_text()).find("edit","editEvents"))
        trail, = [row for row in fx if row.scalar("type") == '"FX_RIBBON"']
        native = unquote(trail.scalar("ribbonParms", "declRibbon"))
        ribbon = parse((folder / (native + ".decl")).read_text()).get("edit")
        assert float(ribbon.scalar("startWidth")) == pytest.approx(3 * UNITS_PER_METRE)
        assert ribbon.scalar("turbulence", "magnitude") == "-84003"
        assert [float(ribbon.scalar("turbulence", "magic", axis)) for axis in "xyzw"] == [0, 1000, 0, 1.5]
        assert ribbon.scalar("duration") == "350"
        flight, = [row for row in fx if row.get("sizeTable")]
        assert unquote(flight.scalar("sizeTable")) == update["target_table"]
        assert flight.scalar("duration") == "7" and not flight.get("looping")
        assert {unquote(c.value) for c in items(flight.get("stopCondition"))} == {
            "FX_PROJECTILE_EXPLODE", "FX_PROJECTILE_STOP"}
        assert {unquote(c.value) for c in items(flight.get("startCondition"))} == {"FX_PROJECTILE_LAUNCH"}
        table = (folder / (update["target_table"] + ".decl")).read_text()
        assert "clamp min 0 max 1.5" in table
        knots = np.array([[float(t), float(v)] for t, v in re.findall(r"([.\d]+):([.\d]+)", table)])
        seconds = np.array([0, .25, .5, 1, 2.5, 7])
        assert 1.5*np.interp(seconds/7, knots[:,0], knots[:,1]) == pytest.approx([0, .375, .75, 1.5, 1.5, 1.5])


def test_king_projectile_preserves_native_mesh_particles_and_distortion(catalog):
    name = "projectile_ent/ai/baron/king_ball"
    actor = actor_edit(catalog, actor_inheritance(catalog, name)[0])
    with paths.work_directory() as output:
        result = effects.projectile_presentation(catalog, output, name, actor, None)
        assert all(row["status"].startswith("native-") for item in result["inputs"] for row in item["stages"])
        flight, impact = result["inputs"]
        models = {r["stage"]: r for r in flight["stages"] if r["status"] == "native-model"}
        assert set(models) == {"fireblade_glow", "fireblade_glow1", "fireblade_horizontal", "fireblade_horizontal1"}
        assert {r["status"] for r in impact["stages"]} == {"native-light", "native-particle"}
        fx = items(parse((output / (result["fx_decl"] + ".decl")).read_text()).find("edit", "editEvents"))
        model_rows = {unquote(r.scalar("group")): r for r in fx if r.scalar("type") == '"FX_MODEL"'}
        assert set(model_rows) == set(models)
        for stage, record in models.items():
            row = model_rows[stage]
            assert record["target_instances"] == 1
            assert unquote(row.scalar("modelParms", "modelName")) == record["target_model_ref"]
            assert unquote(row.scalar("modelParms", "customMaterial")) == record["target_material"]
            assert [unquote(c.value) for c in items(row.get("startCondition"))] == ["FX_PROJECTILE_LAUNCH"]
            assert {unquote(c.value) for c in items(row.get("stopCondition"))} == {"FX_PROJECTILE_EXPLODE", "FX_PROJECTILE_STOP"}
            assert row.scalar("looping") == "true" and row.scalar("localOffset") is None
            assert row.scalar("originType") == '"FX_ORG_TRACK_POS"'
            assert row.scalar("rotationType") == '"FX_ROT_TRACK_AXIS"'
            # The stage's PALIGN_TYPE_EMITTER rotation is baked into the mesh; the action carries the projectile graph rotation.
            assert flight["rotation"] == [180.,0.,0.]
            assert float(row.scalar("rotOffsetAngles", "pitch")) == pytest.approx(180, abs=1e-7)
            assert float(row.scalar("rotOffsetAngles", "yaw")) == pytest.approx(0, abs=1e-7)
            assert float(row.scalar("rotOffsetAngles", "roll")) == pytest.approx(0, abs=1e-7)
            assert float(row.scalar("duration")) == 2
            high = "horizontal" in stage
            mesh = bmodel.parse((output / record["target_model"]).read_bytes())
            assert mesh["nv"] == (328 if high else 216)
            assert mesh["ni"] == 3 * (144 if high else 96)
            assert float(row.scalar("color", "w")) == pytest.approx(.8 if high else .2)
            # The source's three-axis mesh size is baked into its vertices. The action carries the graph scale.
            assert float(row.scalar("size")) == pytest.approx(flight["scale"][0])
            assert float(row.scalar("offset", "x")) == pytest.approx(-(2.5 if high else 3) * UNITS_PER_METRE * flight["scale"][0])
            if high:
                image = bimage.parse((output / record["target_image"]).read_bytes())
                assert (image.width, image.height) == (2048, 2048)
                material = (output / (record["target_material"] + ".decl")).read_text()
                assert len(record["target_tables"]) == 2
                for ref in record["target_tables"]:
                    assert ref + "[temp2]" in material
                    assert (output / (ref + ".decl")).read_text().count(":") == 64
        assert any("type\tdistortion" in p.read_text() for p in (output / "materials").rglob("*.decl"))
