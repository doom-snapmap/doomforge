from pathlib import PurePosixPath

import numpy as np
import pytest

from mounts.sdk.core.sources import SourceError
from mounts.sdk.core import paths
from mounts.sdk.core.decl.decltext import parse, unquote
from mounts.doom_dark_ages.darkages import effects, render_parts, rig, sync_assets, sync_models, sync_prop_fx, sync_wounds
from mounts.doom_dark_ages.darkages.extract import actor_inheritance, model_binding
from mounts.doom_dark_ages.darkages.interactions import read_executions
from mounts.doom_dark_ages.darkages.read.presentation import actor_edit
from mounts.doom_dark_ages.darkages.read.mesh import default_surfaces, load_rigged_lod0
from mounts.doom_dark_ages.darkages.source import SOURCE
from mounts.doom_dark_ages.darkages import gore, materials, wound_skin
from mounts.sdk.doom2016.model.md6_codec import parse_mesh


@pytest.fixture(scope="module")
def catalog():
    try:
        SOURCE.locate()
    except SourceError as exc:
        pytest.skip(str(exc))
    with SOURCE.open() as c:
        yield c


def test_constraint_script_claims_scoped_actor_and_copy(tmp_path):
    part = {"separate_copy_entity": True, "constraint_groups": ["joint"]}
    sync_wounds.write_copy(tmp_path, "helper", "{}", part, scope="actor")
    script = (tmp_path / "scripts/helper_constraints.lua").read_text()
    assert script.startswith('api = 1\nowns("entities/actor/helper")\nowns("entities/actor/helper_copy")\n')
    assert 'wounds.bind_breaks("actor/helper")' in script
    assert 'wounds.bind_breaks("actor/helper_copy")' in script


@pytest.mark.mounted
def test_elemental_cut_releases_the_authored_figure_joint_in_both_ground_kills():
    from mounts.sdk.core.package import load
    from mounts.doom_dark_ages.darkages import gibs

    try:
        SOURCE.locate()
    except SourceError as exc:
        pytest.skip(str(exc))
    model = "characters/painelemental/gore/chainsaw/painelemental_cshorizontal"
    with SOURCE.open_package(load("cosmic-elemental")) as c:
        definition, path = model_binding(c, model)
        tree = parse(definition.decode("utf-8-sig"))
        sk, draws = load_rigged_lod0(c, c.find("baseModel", path))
        actor = actor_edit(c, actor_inheritance(c, model)[0])
        tracks = [unquote(row.key) for row in tree.find("edit", "animEvents", "animEventMap").children]
        part = sync_wounds.read_helper(c, actor, tree, tracks, draws)
        sync_wounds._bind_breaks(c, tree, gibs.read_ragdoll(c, tree), sk, part)
        assert part["constraint_groups"] == {"onDeath": ["cstorsohorizontala_body_part01_md"]}
        sequences = []
        for clip in tracks:
            events = sync_assets._source_events(tree, clip)
            rows = [e for e in events if e["event"] in
                    ("ae_enableRagdollSync", "ae_breakConstraintGroup", "ae_startRagdoll")]
            if not rows:
                continue
            target = sync_assets._event_rows(rows, clip, 200, {}, {}, part["event_commands"]).all("event")
            sequences.append([(e.name, int(e.value("frame"))) for e in target])
            assert unquote(target[1].value("string")) == "afbreak:cstorsohorizontala_body_part01_md"
        assert sequences == [[("ae_aFBeginSync", 28), ("ae_notify", 28), ("ae_aFStart", 29)]] * 2


@pytest.mark.mounted
def test_preexisting_wound_copies_only_matching_skin_and_uses_helper_geometry(catalog):
    presentation = effects.read_presentation(catalog, "ai/superheavy/baron")
    decl, mesh = model_binding(catalog, presentation.model)
    _, draws = load_rigged_lod0(catalog, catalog.find("baseModel", mesh))
    chain = actor_inheritance(catalog, "ai/superheavy/baron")[0]
    executions = read_executions(catalog, actor_edit(catalog, chain))
    caps = list(sync_wounds.transfer_caps(catalog, executions, presentation.wounds))
    assert caps
    body = gore.gore_surfaces(presentation, draws, default_surfaces(draws, decl.decode()), catalog=catalog, extra_caps=caps)
    skin = wound_skin.CopiedSkin([d for d in body if d.name in body.default_draws], body.skin_hides)
    refs = materials.MaterialRefs(materials.body_materials(body.tiles, "test0001"))
    refs.tiles, refs.cells = body.tiles, set(body.tiles.cells)
    refs[gore.CAP_MATERIAL] = "mods/test0001/body/wound_caps"
    for suffix, clip_name, copy_count, draw_count in (
            ("cshead", "above_front_execute__baron_cshead", 17, 49),
            ("csvertical", "above_front_execute_01__baron1", 13, 46)):
        entity = "characters/baron/gore/chainsaw/baron_" + suffix
        chain, model, _, _ = actor_inheritance(catalog, entity)
        decl, mesh = model_binding(catalog, model)
        tree = parse(decl.decode())
        skeleton, source = load_rigged_lod0(catalog, catalog.find("baseModel", mesh))
        defaults = default_surfaces(source, decl.decode())
        clip = next(n.key.strip('"') for n in tree.find("edit", "animEvents", "animEventMap").children
                    if n.key.endswith("/" + clip_name + '.md6anim"'))
        donor = actor_edit(catalog, chain)
        selected = set(presentation.wounds)
        part = sync_wounds.read_helper(catalog, donor, tree, [clip], source, selected)
        _, ordered = effects._wounds(catalog, donor)
        assert list(part["copied_wounds"]) == [name.rsplit("/", 1)[-1] for name in ordered if name in selected]
        with paths.work_directory() as folder:
            pieces, cap_ref = sync_wounds.copied_model(model, defaults, source, part, skin, refs)
            assert len(pieces) == draw_count
            assert cap_ref == refs[gore.CAP_MATERIAL]
            assert len(part["copied_wounds"]) == copy_count
            assert len(part["copy_hides"]["gore_lf_chest_chunk_base"]) == 3
            assert part["copied_skin_triangles"]["gore_lf_chest_chunk_base"] > 1000
            sync_wounds.write_helper(catalog, folder, "test0001", model, tree, skeleton, [clip], part)
            stem = sync_assets.helper_stem(model)
            text = (folder / ("decls/gorewounds/" + stem + "/gore_lf_chest_chunk_base.decl")).read_text()
            assert "meshKits" in text and "spawning" not in text and "goreSpray" not in text
            sync_wounds.write_copy(folder, stem, "{}", part)
            entry = (folder / ("scripts/" + stem.split("/")[-1] + "_wounds.lua")).read_text()
            assert '"'+stem+'"' in entry and '"'+stem+'/gore_lf_chest_chunk_base"' in entry
            assert '"entities/' not in entry and '"decls/' not in entry
            if suffix == "cshead":
                _check_donor_shards(folder, model, stem, pieces, skeleton, part)

def _check_donor_shards(folder, model, stem, pieces, skeleton, part):
    from mounts.sdk.core.package import load
    from mounts.doom_dark_ages.darkages import host_sync_mesh
    from mounts.sdk.doom2016.anim import decltree as web
    from mounts.sdk.doom2016.modfolder.stock2016 import StockIndex
    from mounts.sdk.doom2016.snapmap.stock import StockText
    from mounts.sdk.local_paths import resolve_local_path
    stock = StockText(StockIndex(resolve_local_path("DOOM_INSTALL")))
    recipe = load("cosmic-baron").target["execution_fit"]
    host = recipe["donor_model"]
    def stock_mesh(name):
        definition = web.parse_text(stock.text("md6def/" + name))
        return parse_mesh(stock.index.read(web.unq(definition.find("init").value("mesh"))))
    donor = stock_mesh(host)
    fractured = str(PurePosixPath(host).parent.parent) + "/" + next(
        p for p, role in recipe["cuts"].items() if role == "fractured_head")
    native = stock_mesh(fractured)
    mesh, bones = rig.build_skinned_model(pieces, skeleton, {p.material:p.material for p in pieces},
                                          "md6/mods/test0001/" + stem + ".md6skl")
    sync_assets._write(folder, "meshes/" + stem + ".bmd6model", mesh)
    sync_assets._write(folder, "meshes/" + stem + ".bmd6skl", bones)
    _, proof = host_sync_mesh.attachments(folder, {model: part}, {}, stock.index.read(donor.skeleton_name.decode()),
            {fractured: (native, stock.index.read(native.skeleton_name.decode()))}, recipe, {fractured: "fractured_head"})
    shards = proof["attachments"][fractured]
    assert len(shards["triangles_per_joint"]) == 10 and shards["normalized_max_error"] < .4



@pytest.mark.mounted
@pytest.mark.parametrize("model, source_count, visible_count, triangles", [
    ("props/gore_kit/base/gore_kit_b", 106, 106, 60547),
    ("weapons/shield/base/shield_1p", 13, 12, None),
    ("player/doomslayer_1p/base/tp_body", 49, 45, 176916),
])
def test_default_kit_keeps_source_topology_and_motion(catalog, model, source_count, visible_count, triangles):
    decl, path = model_binding(catalog, model)
    skeleton, source = load_rigged_lod0(catalog, catalog.find("baseModel", path))
    assert len(source) == source_count
    visible = default_surfaces(source, decl.decode())
    assert len(visible) == visible_count
    if triangles is not None:
        assert sum(len(d.indices)//3 for d in visible) == triangles
    if model.startswith("weapons/"):
        pull = next(d for d in visible if d.name == "pulltab")
        assert len(pull.joints) == 845 and pull.joints[0].tolist() == [3, 2, 3, 3, 3, 3, 3, 3]
        np.testing.assert_allclose(pull.weights[0], np.array([128, 127, 0, 0, 0, 0, 0, 0]) / 255)
        assert pull.indices[:6].tolist() == [52, 57, 55, 51, 52, 53]
    if model.startswith("player/"):
        arm = {d.name: d for d in visible}
        assert arm["arm_lf$6"].indices[:6].tolist() == [25, 10, 9, 9, 10, 11]
        assert arm["arm_lf$7"].indices[:6].tolist() == [40, 27, 41, 28, 27, 40]
    groups = render_parts.material_groups(visible)
    assert len(groups) <= 64
    assert sorted(n for _, names in groups for n in names) == sorted(d.name for d in visible)
    by_name = {d.name: d for d in visible}
    for grouped, names in groups:
        offset = first = 0
        for name in names:
            d = by_name[name]
            v = slice(offset, offset + len(d.positions))
            i = slice(first, first + len(d.indices))
            np.testing.assert_array_equal(grouped.indices[i] - offset, d.indices)
            np.testing.assert_array_equal(grouped.joints[v, :d.joints.shape[1]], d.joints)
            np.testing.assert_array_equal(grouped.weights[v, :d.weights.shape[1]], d.weights)
            first += len(d.indices)
            offset += len(d.positions)
    mapping = {d.material: d.material for d in visible}
    data, _ = rig.build_skinned_model([d for d, _ in groups], skeleton, mapping, "md6/mods/test/cast.md6skl")
    native = parse_mesh(data)
    assert native.skeleton_name == b"md6/mods/test/cast.md6skl"
    assert sum(len(d.indices)//6 for d in native.meshes) == sum(len(d.indices)//3 for d in visible)


@pytest.mark.mounted
@pytest.mark.parametrize("model, entity, clip, frame, extra_draws, extra_triangles, bodies", [
    ("characters/baron/base/baron_cshead", "characters/baron/gore/chainsaw/baron_cshead",
     "above_front_execute__baron_cshead", 37, 10, 10582, 17),
    ("characters/baron/gore/chainsaw/baron_csvertical", "characters/baron/gore/chainsaw/baron_csvertical",
     "above_front_execute_01__baron1", 119, 3, 13801, 26),
])
def test_execution_event_reveals_its_named_draws_and_obeys_the_helper_class(
        catalog, model, entity, clip, frame, extra_draws, extra_triangles, bodies):
    definition, path = model_binding(catalog, model)
    text = definition.decode("utf-8-sig")
    tree = parse(text)
    skeleton, draws = load_rigged_lod0(catalog, catalog.find("baseModel", path))
    clip = next(n.key.strip('"') for n in tree.find("edit", "animEvents", "animEventMap").children
                if n.key.endswith("/" + clip + '.md6anim"'))
    source = actor_edit(catalog, actor_inheritance(catalog, entity)[0])
    part = sync_wounds.read_helper(catalog, source, tree, [clip], draws)
    named = set(next(iter(part["event_kits"].values())))
    assert len(named) == extra_draws
    assert named.isdisjoint(d.name for d in default_surfaces(draws, text))
    assert sum(len(d.indices)//3 for d in draws if d.name in named) == extra_triangles
    event = next(e for e in sync_assets._source_events(tree, clip) if e["event"] == "ae_goreEnableByName")
    assert round(event["frame"]) == frame and event["event_id"] in part["event_commands"]
    with paths.work_directory() as folder:
        sync_wounds.write_helper(catalog, folder, "12345678", model, tree, skeleton, [clip], part)
        assert part["entity_class"] == "idGoreEntity"
        assert part["ragdoll"]["bodies"] == bodies
        assert part["ragdoll"]["constraints"] == bodies - 1
        assert {name for name, _ in part["event_commands"].values()} == {"ae_goreEnableByName", "ae_aFStart"}
        for section, fields in part["entity_fields"].items():
            if section == "fadeAndRemoval":
                assert fields["fxCondition"] == "FX_START_DEATH_2"
                continue
            for ref in fields.values():
                assert (folder / (ref + ".decl")).is_file()
        assert (folder / part["ragdoll_pose"].replace(".md6anim", ".bmd6anim")).is_file()


@pytest.mark.mounted
@pytest.mark.parametrize("entity", ["weapons/shield_1p/shield_1p", "func/animweb/weapons/spear/spear"])
def test_weapon_prop_effects_follow_original_cast_frames(catalog, entity):
    chain, model, _, _ = actor_inheritance(catalog, entity)
    tree = parse(model_binding(catalog,model)[0].decode())
    by_clip = effects._events(tree)
    tracks = [clip for clip in by_clip if "/sync_execute/baron/" in clip]
    with paths.work_directory() as folder:
        result = sync_prop_fx.convert(catalog,folder,actor_edit(catalog,chain),by_clip,tracks)
        assert (folder / (result["entity_values"]["fxDecl"]+".decl")).is_file()
        if "shield" in entity:
            heat = {round(r["frame"]):r["curve"] for r in result["prop_effects"] if r.get("operation")=="heat"}
            assert {f:(p["rise"],p["hold"],p["fall"]) for f,p in heat.items()} == {12:(.5,.5,.75),37:(.5,.35,1.5)}
            assert heat[37]["ease"]=="EASE_IN_SINE" and heat[12]["peak"]==1
            assert heat[12]["colours"][0] == [1,0,0,1] and heat[12]["colours"][1][1]==pytest.approx(.18541452)
            from mounts.doom_dark_ages.darkages.sync_materials import add_heat_mask
            from mounts.doom_dark_ages.darkages.read.presentation import edit
            path = folder / "materials/shield.decl"
            path.parent.mkdir(exist_ok=True)
            path.write_text("{\nambientprogram\toutsidegun\n}\n")
            assert add_heat_mask(catalog,folder,"mods/12345678/shield",edit(catalog,"material2","art/weapons/shield/shield_b")) is None
            mask = add_heat_mask(catalog,folder,"mods/12345678/shield",edit(catalog,"material2","art/weapons/shield/shield_a"))
            assert "shield_a_heatmask" in mask["image"] and "outsidegun" in path.read_text()
            emitted = folder / ("materials/"+mask["material"].split("/",2)[2]+".decl")
            assert "stageprogram\tbasicemissivetwosidescroll" in emitted.read_text()
            assert "stageprogram" not in path.read_text()
        else:
            sources=[r for r in result["prop_effects"] if "source_node" in r]
            assert len(sources)==1 and sources[0]["tags"] == ["fx_blade_base"]
            assert sources[0]["particle"].endswith("spear_head_outer_glow_3p")
            assert sources[0]["tint"] == pytest.approx([0,1,.12743777,.0784314])
            assert sources[0]["held"]
            action = parse((folder / (result["entity_values"]["fxDecl"] + ".decl")).read_text()).find(
                "edit", "editEvents", "item[0]")
            assert action.scalar("looping") == "true"
            assert action.scalar("startCondition", "item[0]") == action.scalar("stopCondition", "item[0]")
            assert len([r for r in result["prop_effects"] if r.get("operation")=="start"]) == len(tracks)


def test_unrendered_prop_reports_its_frames_without_emitting_dangling_stops(catalog, monkeypatch):
    chain, model, _, _ = actor_inheritance(catalog, "func/animweb/weapons/spear/spear")
    events = effects._events(parse(model_binding(catalog, model)[0].decode()))
    tracks = [clip for clip in events if "/sync_execute/baron/" in clip]
    stages = [{"stage":"fixture", "status":"source-only", "reason":"unsupported shader"}]
    monkeypatch.setattr(sync_prop_fx.particles, "_particle", lambda *args, instance_color: stages)
    with paths.work_directory() as folder:
        result = sync_prop_fx.convert(catalog, folder, actor_edit(catalog, chain), events, tracks)
        assert set(result) == {"prop_effects"}
        records = result["prop_effects"]
        assert next(row for row in records if "source_node" in row)["stages"] == stages
        assert {r["operation"] for r in records if "operation" in r} == {"start","stop"}
        assert all(r["condition"] is None for r in records if "operation" in r)
        assert not list(folder.rglob("*.decl"))


@pytest.mark.mounted
def test_vertical_split_draws_keep_their_source_joints_in_native_palette_windows(catalog):
    source = "characters/baron/gore/chainsaw/baron_csvertical"
    _, mesh = model_binding(catalog, source)
    bones, draws = load_rigged_lod0(catalog, catalog.find("baseModel", mesh))
    result, _ = rig.build_skinned_model(draws, bones, {d.material:d.material for d in draws}, "md6/split.md6skl")
    native = parse_mesh(result)
    palette = np.argsort(np.frombuffer(native.joint_remap, np.uint8))
    hierarchy = rig._hierarchy(bones)
    assert len(palette) == len(bones.parents) == 80
    assert any(g.joint_offset >= 32 for g in native.meshes)
    for src, dst in zip(draws, native.meshes, strict=True):
        vertices = np.frombuffer(dst.verts, np.uint8).reshape(-1, 48)
        ids = vertices[:,28:32].astype(int)
        assert dst.joint_offset % 16 == 0 and ids.min() < 16
        assert dst.num_joints == ids.max() + 1
        expected = rig.target_influences(src.joints, src.weights, src.positions, hierarchy)[0]
        np.testing.assert_array_equal(palette[dst.joint_offset + ids], expected)
