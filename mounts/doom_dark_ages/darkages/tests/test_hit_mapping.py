import numpy as np
import pytest
from types import SimpleNamespace

from mounts.sdk.core.decl.decltext import parse, unquote
from mounts.sdk.core.package import load
from mounts.sdk.core.sources import SourceError
from mounts.doom_dark_ages.darkages import animation, chassis, effects, reactions, render_parts, render_preview, rig
from mounts.doom_dark_ages.darkages.extract import actor_inheritance, model_binding
from mounts.doom_dark_ages.darkages.projectiles import inherited
from mounts.doom_dark_ages.darkages.read.mesh import default_surfaces, load_rigged_lod0
from mounts.doom_dark_ages.darkages.source import SOURCE
from mounts.sdk.doom2016.anim.decltree import parse_text
from mounts.sdk.doom2016.units import metres_to_units

pytestmark = pytest.mark.mounted


def test_elemental_wound_gate_accepts_the_remapped_anatomy(tmp_path):
    from mounts.doom_dark_ages.darkages.fragments import WoundFragments
    from mounts.doom_dark_ages.darkages.gore import write_wounds
    from mounts.doom_dark_ages.darkages.read.presentation import items

    try:
        mount = SOURCE.open_package(load("cosmic-elemental"))
    except SourceError as exc:
        pytest.skip(str(exc))
    with mount as catalog:
        chain, model_name, *_ = actor_inheritance(catalog, "ai/superheavy/painelemental")
        actor = chassis.read_actor(catalog, chain)
        p = effects.read_presentation(catalog, chain[0])
        decl, mesh = model_binding(catalog, model_name)
        model = parse(decl.decode("utf-8-sig"))
        source, draws = load_rigged_lod0(catalog, catalog.find("baseModel", mesh))
        damage = inherited(catalog, "entityDamage", actor.entity_damage)
        bindings = reactions.joint_groups(model, damage)
        tags = effects.tags(model)
        sk = rig.actor_skeleton(source, tags, animation.event_anchors(model, source, tags), bindings.hit_anchors)
        surfaces = effects.gore_surfaces(p, draws, default_surfaces(draws, decl.decode("utf-8-sig")), catalog=catalog)
        gibs, _ = effects.write_figures(catalog, p, tmp_path, "test", effects.body_materials(surfaces.tiles, "test"), model, sk)
        fragments = WoundFragments(p.fragments, tmp_path, "test", tags, sk, surfaces.tiles, [])
        _, wounds = write_wounds(catalog, p, tmp_path, model, sk, surfaces, SimpleNamespace(receipt={"events": []}),
                                 gibs, fragments, bindings.wound_damage)
        supported = [r for r in wounds.values() if r["status"] == "wound-geometry"]
        assert supported
        for row in supported:
            wound = parse((tmp_path / (row["target"] + ".decl")).read_text()).get("edit")
            groups = {unquote(v.value) for v in items(wound.find("damageRequirements", "damageGroups"))}
            for original in groups:
                assert bindings.wound_damage.get(original, set()) <= groups
            assert wound.find("visuals", "clippingSpheres").scalar("num") != "0"
        assert any("left_arm" in r["damage_groups"] for r in supported)
        toggles = {k: {"hitTestGroupsToDisable": r["disable_hit_groups"]} for k, r in wounds.items()
                   if "disable_hit_groups" in r}
        assert all("unsupported_hit_volume_changes" not in wounds[k] for k in toggles)
        source_toggles = {}
        for name, wound in p.wounds.items():
            for field, data in wound.items():
                if field.startswith("hitTestGroupsTo"):
                    groups = [data[f"item[{i}]"] for i in range(int(data["num"]))]
                    source_toggles.setdefault(name.rsplit("/", 1)[-1], {})[field] = groups
        assert toggles == source_toggles
        groups_off = {group for ops in toggles.values() for group in ops["hitTestGroupsToDisable"]}
        assert len(toggles) == 10 and len(groups_off) == 8
        assert toggles["gore_rt_arm_upper_d_severed_base"]["hitTestGroupsToDisable"] == ["left_middle_mandible"]
        assert toggles["gore_rt_arm_upper_severed_base"]["hitTestGroupsToDisable"] == ["left_upper_arm"]


@pytest.mark.parametrize("actor_name", [
    "ai/superheavy/painelemental", "ai/superheavy/baron",
    "ai/fodder/lostsoul_pain", "ai/fodder/lostsoul_pain_spit",
])
def test_mounted_hit_volumes_keep_location_and_all_four_responses(actor_name):
    try:
        mount = SOURCE.open_package(load("cosmic-elemental"))
    except SourceError as exc:
        pytest.skip(str(exc))
    with mount as catalog:
        chain, model, *_ = actor_inheritance(catalog, actor_name)
        actor = chassis.read_actor(catalog, chain, require_attack_graph=False)
        decl, mesh = model_binding(catalog, model)
        model = parse(decl.decode("utf-8-sig"))
        source, draws = load_rigged_lod0(catalog, catalog.find("baseModel", mesh))
        damage = inherited(catalog, "entityDamage", actor.entity_damage)
        bindings = reactions.joint_groups(model, damage)
        tags = effects.tags(model)
        frames = animation.event_anchors(model, source, tags)
        sk = rig.actor_skeleton(source, tags, frames, bindings.hit_anchors)
        groups = parse_text("{\n" + bindings.text + "}\n")
        volumes = {}
        for column in model.find("edit", "jointGroupCollection", "jointGroupsByType", "ptr").children:
            for item in reactions.array(column):
                if item.scalar("type") == '"JOINTGROUP_HITTEST"':
                    volumes[unquote(item.scalar("groupName"))] = item
        checked = 0
        for row in reactions.array(damage.get("hitTestGroupMappings")):
            name = unquote(row.scalar("hitTestGroupName"))
            target = groups.find("hitTestGroup", name)
            if row.scalar("enableOnSpawn") == "false":
                assert target is None
                continue
            original = volumes[name]
            pain = unquote(row.scalar("painGroupName")) or name
            expected = (unquote(row.scalar("damageGroupName")) or pain, pain,
                        unquote(row.scalar("twitchGroupName")) or name, unquote(row.scalar("deathGroupName")) or name)
            for i, (j, sphere) in enumerate(zip(reactions.array(original.get("joints")), target.children, strict=True)):
                parent = unquote(j.value)
                assert bindings.hit_anchors.get(sphere.key, sphere.key) == parent
                coords = [float(original.scalar("jointOffsets", f"item[{i}]", a, default="0")) for a in "xyz"]
                radius = float(original.scalar("jointScalars", f"item[{i}]"))
                np.testing.assert_allclose([float(x) for x in sphere.value("offset").strip("() ").split()],
                                           [metres_to_units(v) for v in coords], atol=1e-6)
                assert float(sphere.value("radius")) == pytest.approx(metres_to_units(radius))
                for k, wanted in zip(("damageGroup", "painGroup", "twitchGroup", "deathGroup"), expected, strict=True):
                    assert [g.name for g in groups.all(k) if g.find(sphere.key)] == [wanted]
                checked += 1
        for name, parent in bindings.hit_anchors.items():
            idx = sk.joint_names.index(name)
            p = sk.joint_names.index(parent)
            assert sk.parents[idx] == p
            assert sk.translations[idx] == (0, 0, 0) and sk.scales[idx] == (1, 1, 1)
            assert sk.rotations[idx] == (0, 0, 0, 1) and sk.inverse_bind[idx] == sk.inverse_bind[p]
            assert idx >= len(source.joint_names)
        assert "CONFLICTING_HIT_MAPPING" not in bindings.unsupported
        if actor_name != "ai/superheavy/painelemental":
            return
        assert checked == 83 and len(bindings.hit_anchors) == 51
        assert bindings.damaged_volumes == {"headdress": "head"}
        assert bindings.wound_damage["left_lower_arm"] == {"left_arm"}
        assert bindings.wound_damage["back"] == {"spine"}
        jaw = groups.find("hitTestGroup", "jaw")
        assert jaw.find("jaw_part02_bd") and groups.find("damageGroup", "jaw").find("jaw_part02_bd")
        back = groups.find("hitTestGroup", "back")
        alias = next(j.key for j in back.children if bindings.hit_anchors.get(j.key) == "jaw_part02_bd")
        assert groups.find("damageGroup", "spine").find(alias)
        assert groups.find("painGroup", "spine").find(alias) and groups.find("twitchGroup", "back").find(alias)
        used = {int(j) for d in draws for j in np.unique(d.joints[d.weights > 0])}
        indices = {sk.joint_names.index(name) for name in bindings.hit_anchors}
        assert not used.intersection(indices)
        required = render_parts.actor_joints(catalog, model, sk, tags, frames, bindings.hit_anchors)
        assert indices <= required
        parts = render_parts.partition(sk, default_surfaces(draws, decl.decode("utf-8-sig")),
                                       render_parts.MAX_PLAYBACK_JOINTS, actor_joints=required)
        assert indices <= parts[0].joint_map.keys()
        source_path = next(unquote(r.value) for r in model.find("edit", "aliasMap").children
                           if unquote(r.value).endswith("/attack_barrage.md6anim"))
        clip, _ = animation._source_motion(catalog, source_path, None, None, None)
        pose = render_preview._pose(sk, *render_preview._first_controls(sk, clip))
        for j in indices:
            np.testing.assert_array_equal(pose[j], pose[sk.parents[j]])
