"""Actor qualification plus a two-triangle, moving-root attachment fixture."""
from collections import Counter
from dataclasses import replace
import json
import os
from pathlib import Path

import numpy as np
import pytest

from mounts.sdk.core.sources import SourceError
from mounts.doom3.doom3 import actor_rig, enemies, md5, read
from mounts.doom3.doom3.md5_read import Motion
from mounts.doom3.doom3.source import SOURCE
from mounts.sdk.doom2016.anim import anim_tracks, player_clip
from mounts.sdk.doom2016.model import skeleton_edit
from tools.mods.campaign_tile_descriptions import check


def test_quoted_continuation_inherited_model_and_frame_commands():
    data = read.entities('entityDef base { "notes" "first " \\\n "line" "health" "90" }\n'
                         'entityDef unit { "inherit" "BASE" "model" "armed" }')
    assert data["unit"]["notes"] == "first line" and data["unit"]["health"] == "90"
    base = read.model("mesh Unit.md5mesh\nskin Unit\nanim run1 run.md5anim\nanim idle rest.md5anim")
    derived = read.model('inherit base\nremove run\nanim fire Fire.md5anim{\n'
                         ' frame 2 enable\n frame 3 melee "tap"\n}', base)
    assert derived.mesh == "unit.md5mesh" and derived.skin == "unit"
    assert set(derived.anims) == {"idle", "fire"} and "run1" in base.anims
    assert derived.anims["fire"].commands == ((2, "enable", ""), (3, "melee", "tap"))
    assert derived.anims["fire"].path == "fire.md5anim"
    with pytest.raises(ValueError, match="Cyclic"):
        read.entities('entityDef cycle { "inherit" "cycle" }')


def test_inheritance_cycle_and_skin_precedence():
    class Empty:
        names = ()
    catalog = enemies.Catalog(Empty())
    catalog.models = {"a": "inherit b", "b": "inherit a"}
    with pytest.raises(ValueError, match="Cyclic"):
        catalog.model("a")
    assert enemies.visible(["a", "B", "textures/common/shadow"], {"*": "textures/common/nodraw", "b": "paint"}) == ["paint"]


def test_dimensions_and_balance():
    assert md5.SCALE == pytest.approx(4/3)
    lo, hi = enemies.clip_bounds({"size": "12 24 30"})
    assert lo == pytest.approx((-8, -16, 0)) and hi == pytest.approx((8, 16, 40))
    assert enemies.clip_bounds({"mins": "-6 -12 0", "maxs": "6 12 30"}) == (lo, hi)
    values = [enemies.health(n) for n in range(1, 1201)]
    assert values == sorted(values)
    assert [enemies.health(n) for n in (20, 80, 130, 900, 1000)] == [75, 150, 251, 1800, 2500]
    assert [enemies.health(n, True) for n in (800, 4000)] == [6000, 15000]
    assert enemies.damage(10, 100, 150) == 15
    for value in (-1, float("inf"), float("nan")):
        with pytest.raises(ValueError):
            enemies.damage(value, 100)
        with pytest.raises(ValueError):
            enemies.health(value)
    with pytest.raises(ValueError):
        enemies.clip_bounds({"size": "12 0 8"})


def test_actor_entry_names_the_entity_and_uses_its_body_effect():
    from mounts.doom3.doom3.enemy_emit import _entry_script

    plan = dict(owned_decls=[], used_refs=[], spec={})
    entry = _entry_script("actor", "ground", plan, None)
    assert entry.startswith('api = 1\nowns("entities/actor")\n')
    assert 'owns("actor_body")' not in entry
    assert 'uses("effects/actor_body")' in entry
    assert ':bind("actor")' in entry


def test_roster_and_descriptions():
    entries = json.loads(enemies.ROSTER.read_text(encoding="ascii"))
    assert len({name for name, _, _ in entries.values()}) == len(entries) == 49
    assert Counter(kind for _, kind, _ in entries.values()) == dict(ground=33, flight=5, stationary=2, boss=9)
    for slug, (_, _, text) in entries.items():
        assert not check(text), (slug, check(text))


_TRIANGLE = """MD5Version 10
commandline ""
numJoints 2
numMeshes 1
joints {
    "origin" -1 ( 0 0 0 ) ( 0 0 0 )
    "socket" 0 ( 3 0 0 ) ( 0 0 0 )
}
mesh {
    shader "triangle"
    numverts 3
    vert 0 ( 0 0 ) 0 1
    vert 1 ( 1 0 ) 1 1
    vert 2 ( 0 1 ) 2 1
    numtris 1
    tri 0 0 1 2
    numweights 3
    weight 0 1 1 ( 0 0 0 )
    weight 1 1 1 ( 1 0 0 )
    weight 2 1 1 ( 0 1 0 )
}
"""


def _actor():
    rig = md5.read_mesh(_TRIANGLE)
    rotations = np.stack((rig.rotations, rig.rotations))
    positions = np.stack((rig.positions, rig.positions))
    positions[1, 0, 0] = 9
    bounds = np.array([[[0, 0, 0], [4, 1, 1]], [[9, 0, 0], [13, 1, 1]]], dtype=float)
    return rig, Motion(rig.joints, rig.parents, rotations, positions, bounds, 24)


def test_actor_sequences_rebase_motion_bounds_and_second_take_commands():
    from mounts.doom3.doom3.enemy_emit import _actor_motions

    _, movement = _actor()
    class Mount:
        def motion(self, path):
            assert path in {"l.md5anim", "r.md5anim"}
            return movement

    catalog = object.__new__(enemies.Catalog)
    catalog.models = {"unit": (
        'mesh Unit.md5mesh\nanim walk_left l.md5anim { frame 2 sound foot }\n'
        'anim walk_right r.md5anim { frame 2 object_call land }\n'
        'anim aim "l.md5anim", "r.md5anim" { frame 3 launch_missile Gun }')}
    model, motions = _actor_motions(Mount(), catalog.model("unit"))
    pair = model.anims["walk"]
    assert pair.path == model.anims["aim"].path == "l.md5anim,r.md5anim"
    assert pair.commands == ((2, "sound", "foot"), (3, "object_call", "land"))
    assert model.anims["aim"].commands == ((3, "launch_missile", "Gun"),)
    assert motions[pair.path].positions[:, 0, 0].tolist() == [0, 9, 18]
    assert motions[pair.path].bounds[:, 1, 0].tolist() == [4, 13, 22]
    with pytest.raises(ValueError, match="sample rate"):
        actor_rig.concatenate([movement, replace(movement, fps=30)])


def test_only_any_frame_combat_interrupts_pass():
    from mounts.sdk.audit.enemy import _interrupt_failures
    from mounts.doom3.doom3.enemy_emit import _animweb_edge

    destinations = [("death", "death"), ("death", "death_flying"), ("death", "falling_loop"),
                    ("falter", "pain"), ("electrocute", "idle")]
    edges = "".join(_animweb_edge(state, to_subweb=web, blend=2) for web, state in destinations)
    web = 'subWeb "hands_combat" { node "attack" { ' + _animweb_edge("idle", from_end=True) + edges + "} }"
    assert not list(_interrupt_failures(web))
    for before, after in (("sourceDuration 32767", "sourceDuration 0"),
                          ("destDuration 2", "destDuration 24"),
                          ("sourceDuration 32767", "sourceDuration 32767\nsourceEndRelative")):
        assert len(list(_interrupt_failures(web.replace(before, after, 1)))) == 1


def test_chest_cannot_intercept_the_frontal_head_ray(tmp_path, monkeypatch):
    from mounts.sdk.audit.enemy import _head_sightlines

    base = tmp_path / "meshes" / "unit"
    base.mkdir(parents=True)
    (base / "body.bmd6skl").touch()
    (tmp_path / "animations").mkdir()
    (tmp_path / "animations/idle.bmd6anim").touch()
    monkeypatch.setattr(skeleton_edit, "joint_table", lambda raw: [("body", -1), ("face", 0)])
    monkeypatch.setattr(anim_tracks, "sample", lambda raw: [([(0, 0, 0, 1)]*2, [(0, 0, 50), (4, 0, 18)])])
    web = 'node "idle" { name "animations/idle.md6anim" }'
    groups = ('hitTestGroup "head" { face { offset ( 0 0 0 ) radius 10 } }\n'
              'hitTestGroup "chest" { body { offset ( 0 0 0 ) radius 18 } }')
    assert _head_sightlines(base, groups, web)
    assert not _head_sightlines(base, groups.replace("radius 18", "radius 24"), web)


def test_weld_preserves_root_travel_and_expands_bounds():
    body, movement = _actor()
    rig, motion = actor_rig.attach(body, movement, body, "Socket")
    assert rig.parents == [-1, 0, 1, 2]
    assert np.all(rig.surfaces[1].joints == 3)
    assert motion.bounds[:, 1, 0].tolist() == [7, 16]
    assert movement.bounds[:, 1, 0].tolist() == [4, 13]
    path = "md6/mods/test/moving.md6skl"
    output = md5.cook(rig, path, {"triangle": "mods/test/m"}, view=True)
    assert skeleton_edit.joint_table(output.skeleton)[-2:] == [("part_origin", 1), ("part_socket", 2)]
    raw, frames, rate = actor_rig.clip(rig, motion, path, offset=(0, 0, 3))
    assert (frames, rate) == (2, 24)
    profile = player_clip.profile_from_bmd6skl(output.skeleton, path.encode())
    player_clip.verify_player_clip(raw, profile)
    first, last = anim_tracks.sample(raw)
    np.testing.assert_allclose(first[1][0], [0, 0, 4], atol=0.001)
    np.testing.assert_allclose(last[1][0], [12, 0, 4], atol=0.001)
    np.testing.assert_allclose(last[1][3], [4, 0, 0], atol=0.001)
    assert not movement.positions[0, 0].any()


def test_socket_rotation_copied_control_and_bad_references():
    body, movement = _actor()
    child = md5.read_mesh(_TRIANGLE)
    body.rotations[1] = movement.rotations[0, 1] = np.array([0, 0, 1, 1]) / np.sqrt(2)
    movement.positions[1, 1, 0] = 4
    rig, motion = actor_rig.attach(body, movement, child, "socket", controls={"socket": "socket"})
    np.testing.assert_allclose(rig.positions[3], [3, 3, 0], atol=1e-8)
    np.testing.assert_allclose(motion.positions[:, 3], motion.positions[:, 1])
    np.testing.assert_allclose(motion.rotations[:, 3], motion.rotations[:, 1])
    with pytest.raises(ValueError, match="Unknown"):
        actor_rig.attach(body, movement, child, "missing")
    with pytest.raises(ValueError, match="Duplicate"):
        actor_rig.attach(body, movement, child, "socket", prefix="")
    with pytest.raises(ValueError, match="hierarchies"):
        actor_rig.clip(body, motion, "unused")


def test_palette_prunes_only_unused_unprotected_joints():
    body, movement = _actor()
    child = replace(body, joints=body.joints + [f"spare{i}" for i in range(246)],
                    parents=body.parents + [1]*246,
                    rotations=np.tile(body.rotations, (124, 1)), positions=np.tile(body.positions, (124, 1)))
    rig, motion = actor_rig.attach(body, movement, child, "socket", required=["part_spare4"])
    assert rig.joints == motion.joints == ["origin", "socket", "part_origin", "part_socket", "part_spare4"]
    assert rig.parents == [-1, 0, 1, 2, 3] and np.all(rig.surfaces[-1].joints == 3)
    with pytest.raises(ValueError, match="248"):
        actor_rig.attach(body, movement, child, "socket", required=["part_" + s for s in child.joints])


def test_base_campaign_source_qualification():
    try:
        path = SOURCE.locate()
    except SourceError as exc:
        pytest.skip(str(exc))
    with read.Mount(path) as mount:
        report = enemies.qualify(mount)
    rows = report["members"]
    assert len(rows) == 31 and max(r["total_joints"] for r in rows.values()) <= 248
    assert report["issues"] == []
    assert {k for k, r in rows.items() if r["head"]} == {
        "zombie_uac", "zsec_pistol", "zsec_machinegun", "zsec_shield", "zsec_shotgun"}
    assert all(r["head"]["socket"].lower() == "shoulders" for r in rows.values() if r["head"])
    pistol, shield = (rows[k]["body"] for k in ("zsec_pistol", "zsec_shield"))
    assert pistol["mesh"] == shield["mesh"] and pistol["draws"] < shield["draws"]
    assert "melee_zombie_chainsaw" in rows["zombie_sawyer"]["damage"]
    assert "damage_tick_explode" in rows["tick"]["damage"]
    assert "damage_archvileincinerate" in rows["archvile"]["damage"]
    assert "damage_archvilefirewall" in rows["archvile"]["damage"]
    assert "damage_vagaryobject" in rows["vagary"]["damage"]
    assert rows["sentry"]["definition"] == "char_sentry"
    assert rows["sentry"]["hostile_definition"] == "monster_demon_sentry"
    assert rows["sentry"]["emitted_team"] == "hostile"
    assert rows["sentry"]["health"] == 185 and rows["sentry"]["target_health"] == 361
    assert rows["sentry"]["friendly_health"] == 300
    assert rows["sentry"]["script"] == "script/ai_character_sentry.script"
    assert rows["sentry"]["body"]["missing"] == []
    assert rows["sentry"]["placements"] == 5
    assert rows["guardian_seeker"]["fallback_damage"] == {
        "melee_seeker_contact": 6.0,
        "melee_seeker_dive": 10.0,
    }
    assert rows["guardian_seeker"]["damage"] == rows["guardian_seeker"]["fallback_damage"]


def test_monster_material_and_inline_def_sound_extensions(tmp_path):
    try:
        path = SOURCE.locate()
    except SourceError as exc:
        pytest.skip(str(exc))
    from mounts.sdk.audit.materials import audit_materials
    from mounts.doom3.doom3 import material, sound

    shaders = {
        "models/monsters/cherub/teeth",
        "models/monsters/trite/strand",
        "models/monsters/zsecurity/zsheild_glass",
        "models/monsters/hellknight/gob",
        "models/monsters/zombie/bernie/berniefx",
    }
    with read.Mount(path) as mount:
        refs, _ = material.write_materials(mount, shaders, tmp_path, "d3unit00", world=True)
        assert set(refs) == shaders
        audit = audit_materials(tmp_path)
        assert audit["ok"] and not audit["findings"]
        srefs, srep = sound.write_sounds(
            mount, {"char_sentry_sight_enemy", "pinky_gears"}, tmp_path, "d3unit00", bank_stem="enemy"
        )
        assert set(srefs) == {"char_sentry_sight_enemy", "pinky_gears"}
        assert not sound.verify_sounds(tmp_path, srep, "d3unit00", bank_stem="enemy")


def test_doom3_demons_manifests_and_emitted_pack_contract():
    from mounts.sdk.core import kinds, package, paths

    spec = package.load_mod("doom3-demons")
    assert spec.id == "doom3-demons" and len(spec.packages) == 49
    for slot, pkg in enumerate(spec.packages):
        chk = kinds.KINDS["enemy"].check(pkg, read_source=False)
        assert chk["problems"] == [], (pkg.id, chk["problems"])
        assert pkg.target["slot"] == slot

    folder = Path(os.environ.get("DOOMFORGE_TEST_D3_ENEMIES", paths.mods("doom3-demons")))
    emit_json = folder.with_name(folder.name + ".emit.json")
    if not (folder / "mod.json").is_file() or not emit_json.is_file():
        return
    receipt = json.loads(emit_json.read_text(encoding="ascii"))
    assert len(receipt["members"]) == 49
    assert {pkg.id for pkg in spec.packages} <= receipt["members"].keys()
    assert receipt["members"]["doom3-sentry"]["hostile_definition"] == "monster_demon_sentry"
    assert receipt["members"]["doom3-sentry"]["target_health"] == 361
    assert receipt["members"]["doom3-sentry"]["emitted_team"] == "hostile"
    assert receipt["members"]["doom3-zsec-shield"]["shield"] is True
    assert receipt["members"]["doom3-zsec-pistol"]["shield"] is False
    assert receipt["members"]["doom3-tick"]["death_damage"] == "decls/damage/tick_explode"
    assert receipt["members"]["doom3-archvile"]["helper"] == "entities/archvile_summon"
    assert receipt["members"]["doom3-guardian"]["helper"] == "entities/guardian_summon"
    assert "melee_seeker_contact" in receipt["members"]["doom3-guardian-seeker"]["fallback_damage"]
    sentry_ent = (folder / "entities/sentry.decl").read_text(encoding="ascii")
    assert 'factionName = "' in sentry_ent and "team_0" not in sentry_ent.lower()
    turret_ent = (folder / "entities/turret.decl").read_text(encoding="ascii")
    assert "CLIPMODEL_BOX" in turret_ent and "-" not in turret_ent.split("clipModelInfo")[1].split("aiHealth")[0]
    caco_fl = (folder / "decls/aicomponent_flight/cacodemon.decl").read_text(encoding="ascii")
    assert "delayToHideAfterDeath" in caco_fl and "value = -1;" in caco_fl
    imp_mat = (folder / "materials/surfaces/models_monsters_imp_imp.decl").read_text(encoding="ascii")
    if "bindings" in receipt["members"]["doom3-imp"]:
        assert "ambientprogram\tskinvmtr" in imp_mat and "pulsefreq" in imp_mat
        assert "outsidenonvmtr" not in imp_mat
        for row in receipt["members"].values():
            if row["archetype"] == "stationary":
                assert row["head_scale"] is None
            else:
                assert row["head_scale"] >= 1
            for action in row["actions"]:
                if action["kind"] == "melee":
                    assert action["hull"] and action["priority"] > 0
        for slug in ("guardian", "guardian-lost-mission"):
            bindings = receipt["members"]["doom3-"+slug]["bindings"]
            for role in ("walk", "run"):
                left, right = (bindings[role+suffix] for suffix in ("_left", "_right"))
                assert bindings[role]["paths"] == left["paths"] + right["paths"]
                assert bindings[role]["frames"] == left["frames"] + right["frames"] - 1
    else:
        # Older local exports predate the per-binding receipt.
        assert "basicemissive" not in imp_mat and "zprepassprogram\tprezdraw" in imp_mat
    reye_mat = (folder / "materials/surfaces/models_monsters_revenant_reye.decl").read_text(encoding="ascii")
    assert "basicemissive" in reye_mat


def test_audit_rejects_scripted_flyer_positive_delay_to_hide(tmp_path):
    from mounts.sdk.audit.enemy import audit_enemies

    (tmp_path / "scripts").mkdir()
    (tmp_path / "scripts/enemy.lua").write_text("return {}", encoding="ascii")
    fl = tmp_path / "decls/aicomponent_flight/flyer.decl"
    fl.parent.mkdir(parents=True)
    fl.write_text(
        '{\n\tinherit = "aicomponent/flight/cacodemon_coop";\n\tedit = {\n'
        '\t\tdeathFallingLoop = "decls/animweb/flyer/death/falling_loop";\n'
        '\t\tdeathGroundHit = "decls/animweb/flyer/death/ground_hit";\n'
        '\t\tdelayToHideAfterDeath = { value = 4.5; }\n\t}\n}\n',
        encoding="ascii",
    )
    res = audit_enemies(tmp_path)
    assert not res["ok"]
    assert any(f["kind"] == "enemy.flight_early_death_hide" for f in res["findings"])


def test_movement_graph_is_strict_dag_and_audit_rejects_cycles(tmp_path):
    from mounts.sdk.audit.enemy import _movement_graph_cycle, audit_enemies
    from mounts.sdk.core.decl.decltext import parse
    from mounts.doom3.doom3.enemy_emit import _movement_graph

    for archetype in ("ground", "flight", "stationary", "boss"):
        assert _movement_graph_cycle(_movement_graph(archetype)) is None

    mg = tmp_path / "decls/aimovementgraph/cyclic.decl"
    mg.parent.mkdir(parents=True)
    mg.write_text(
        '{\n\tedit = {\n\t\tsubGraphs = {\n\t\t\tsubGraph = {\n\t\t\t\tlinks = {\n'
        '\t\t\t\t\twalk = {\n\t\t\t\t\t\tlink = { startNode = "walk"; endNode = "run"; }\n\t\t\t\t\t}\n'
        '\t\t\t\t\trun = {\n\t\t\t\t\t\tlink = { startNode = "run"; endNode = "walk"; }\n\t\t\t\t\t}\n'
        '\t\t\t\t}\n\t\t\t}\n\t\t}\n\t}\n}\n',
        encoding="ascii",
    )
    res = audit_enemies(tmp_path)
    assert not res["ok"]
    assert any(f["kind"] == "enemy.movement_graph_cycle" for f in res["findings"])
    assert _movement_graph_cycle(parse(mg.read_text(encoding="ascii"))) == ["run", "walk", "run"]


def test_upright_preserves_posed_vertices_under_root_delta_consumption():
    from mounts.doom3.doom3.md5_read import Mesh, Surface
    from mounts.sdk.doom2016.model.fragments import quat_matrix

    q_maya = np.array([0.5, 0.5, 0.5, 0.5])
    q_id = np.array([0.0, 0.0, 0.0, 1.0])
    surf = Surface(
        material="skin",
        uvs=np.array([[0.0, 0.0], [1.0, 0.0], [0.0, 1.0]]),
        indices=np.array([[0, 1, 2]]),
        joints=np.array([[0], [1], [1]]),
        weights=np.array([[1.0], [1.0], [1.0]]),
        offsets=np.array([[[1.0, 2.0, 3.0]], [[0.0, 0.0, 4.0]], [[2.0, 0.0, 8.0]]]),
    )
    mesh = Mesh(
        joints=["origin", "body"],
        parents=[-1, 0],
        rotations=np.vstack([q_maya, q_id]),
        positions=np.array([[0.0, 0.0, 0.0], [0.0, 0.0, 40.0]]),
        surfaces=[surf],
    )
    # In local space under q_maya, (0, 40, 0) maps to (0, 0, 40) in Z-up model space
    mot = Motion(
        joints=["origin", "body"],
        parents=[-1, 0],
        rotations=np.array([[q_maya, [-0.5, -0.5, -0.5, 0.5]], [q_maya, [-0.5, -0.5, -0.5, 0.5]]]),
        positions=np.array([[[0.0, 0.0, 0.0], [0.0, 40.0, 0.0]], [[12.0, 0.0, 0.0], [0.0, 40.0, 0.0]]]),
        bounds=np.array([[[-10.0, -10.0, 0.0], [10.0, 10.0, 50.0]], [[-10.0, -10.0, 0.0], [22.0, 10.0, 50.0]]]),
        fps=24,
    )
    off = (0.0, 0.0, 10.0)
    up_mesh, up_mots = actor_rig.upright(mesh, {"walk": mot}, offset=off)
    up_mot = up_mots["walk"]
    assert np.allclose(up_mesh.rotations[0], q_id)
    assert np.allclose(up_mot.rotations[:, 0], [q_id, q_id])
    assert np.allclose(up_mot.positions[0, 0], [0.0, 0.0, 0.0])
    assert np.allclose(up_mot.positions[1, 0], [12.0, 0.0, 0.0])

    # Frame 0 with joint 0 stripped to identity (as DELTA_FULL_GRAVITY does) must match original posed vertices + off
    orig_p0 = mot.positions[0].copy()
    orig_p0[0] += off
    or_r, or_t = md5._model_pose(mesh.parents, mot.rotations[0], orig_p0)
    om = np.array([quat_matrix(q) for q in or_r])
    pts_orig = ((np.einsum("...ij,...j->...i", om[surf.joints], surf.offsets) + or_t[surf.joints]) * surf.weights[:, :, None]).sum(axis=1)

    up_r, up_t = md5._model_pose(up_mesh.parents, up_mot.rotations[0], up_mot.positions[0])
    um = np.array([quat_matrix(q) for q in up_r])
    s_up = up_mesh.surfaces[0]
    pts_up = ((np.einsum("...ij,...j->...i", um[s_up.joints], s_up.offsets) + up_t[s_up.joints]) * s_up.weights[:, :, None]).sum(axis=1)
    assert np.allclose(pts_orig, pts_up, atol=1e-6)


def test_entity_space_head_attachment_avoids_double_basis_rotation():
    q_maya = np.array([0.5, 0.5, 0.5, 0.5])
    body, movement = _actor()
    body = replace(body, rotations=np.vstack([q_maya, q_maya]), positions=np.array([[0.0, 0.0, 0.0], [-1.5, 0.0, 61.0]]))
    lr, lt = md5._local_pose(body)
    movement = replace(movement, rotations=np.stack([lr] * 2), positions=np.stack([lt] * 2))
    child = replace(body, joints=["origin", "Head"], positions=np.array([[0.0, 0.0, 0.0], [2.0, 0.0, 9.0]]))
    welded, wmot = actor_rig.attach(body, movement, child, "socket", prefix="head_", entity_space=True)
    wr, wt = md5._model_pose(welded.parents, wmot.rotations[0], wmot.positions[0])
    np.testing.assert_allclose(wt[welded.joints.index("head_Head")], [0.5, 0.0, 70.0], atol=1e-6)
    np.testing.assert_allclose(wr[welded.joints.index("head_origin")], q_maya, atol=1e-6)


def test_ragdoll_af_conversion_and_level4_console_verdict_rules():
    from mounts.doom3.doom3 import af
    from tools.daemon import console_verdict

    try:
        path = SOURCE.locate()
    except SourceError as exc:
        pytest.skip(str(exc))

    with read.Mount(path) as mount:
        cat = enemies.Catalog(mount)
        fields = cat.defs["monster_zsec_shield"]
        mdef = cat.model(fields["model"])
        body_mesh = md5.read_mesh(mount.text(mdef.mesh))
        head_ref = fields["def_head"].lower()
        cdef = cat.model(head_ref if head_ref in cat.models else cat.defs[head_ref]["model"])
        child_mesh = md5.read_mesh(mount.text(cdef.mesh))
        idle_mot = md5.read_anim(mount.text(next(iter(mdef.anims.values())).path.split(",")[0]))
        welded, _ = actor_rig.attach(
            body_mesh, idle_mot, child_mesh, fields["head_joint"], prefix="head_", entity_space=True
        )
        af_path = af.resolve_af_path(mount, "monster_zsec_shield", fields)
        assert af_path == "af/monster_zombie_security_pistol.af"
        af_decl, af_rep = af.convert_af(mount.text(af_path), welded, model_ref="meshes/zsec_shield/body.md6")
        assert af_rep["bodies"] == 11 and af_rep["constraints"] == 10
        assert af_rep["joints_covered"] == len(welded.joints) - 1
        assert 'joint "origin"' not in af_decl
        assert "head_Head" in af_decl and "\tmod both\n" in af_decl

        g_fields = cat.defs["monster_boss_guardian"]
        assert af.resolve_af_path(mount, "monster_boss_guardian", g_fields) == "af/monster_boss_guardian.af"

    sample_warnings = [
        "WARNING: eyereferenceleft tag has invalid joint on model mods/goo9bdzf/imp/body.md6",
        "WARNING: Entrance Anim for mods/goo9bdzf/hellknight missing animation specification",
        "WARNING: missing state hands_front in subweb falter of mods/goo9bdzf/imp",
        "WARNING: idAnimator_AF for articulated figure 'mods/goo9bdzf/pinky' modifies unknown joint 'Spine1'",
    ]
    parsed = console_verdict.parse(sample_warnings)
    assert [row["category"] for row in parsed] == [
        "invalid_tag_joint",
        "missing_entrance_anim",
        "missing_animweb_state",
        "af_unknown_joint",
    ]
    assert all(row["severity"] == "error" for row in parsed)
    stock_pinky = console_verdict.classify(
        "WARNING: idAnimator_AF for articulated figure 'zion/characters/monsters/pinky_auto' modifies unknown joint 'LeftArm'"
    )
    assert stock_pinky is not None and stock_pinky["category"] == "stock_af_unknown_joint" and stock_pinky["severity"] == "benign"


def test_pad_r1_joints_aligns_low_joint_rigs_to_simd_boundary():
    body, movement = _actor()
    # 4-joint (<=8) rig stays untouched
    rig4 = replace(
        body,
        joints=["origin", "j1", "j2", "j3"],
        parents=[-1, 0, 1, 2],
        rotations=np.tile(np.array([[0.0, 0.0, 0.0, 1.0]]), (4, 1)),
        positions=np.zeros((4, 3)),
    )
    mot4 = replace(
        movement,
        joints=rig4.joints,
        parents=rig4.parents,
        rotations=np.tile(rig4.rotations[None], (2, 1, 1)),
        positions=np.tile(rig4.positions[None], (2, 1, 1)),
    )
    p4, pm4 = actor_rig.pad_r1_joints(rig4, {"idle": mot4})
    assert len(p4.joints) == 4 and len(pm4["idle"].joints) == 4

    # 9-joint rig (turret_ancient class) pads to 16 joints without altering existing tracks
    rig9 = replace(
        body,
        joints=["origin"] + [f"j{i}" for i in range(1, 9)],
        parents=[-1] + [0] * 8,
        rotations=np.tile(np.array([[0.0, 0.0, 0.0, 1.0]]), (9, 1)),
        positions=np.arange(27, dtype=float).reshape(9, 3),
    )
    mot9 = replace(
        movement,
        joints=rig9.joints,
        parents=rig9.parents,
        rotations=np.tile(rig9.rotations[None], (2, 1, 1)),
        positions=np.tile(rig9.positions[None], (2, 1, 1)),
    )
    p16, pm16 = actor_rig.pad_r1_joints(rig9, {"idle": mot9})
    assert len(p16.joints) == 16 and len(pm16["idle"].joints) == 16
    assert p16.parents[9:] == [0] * 7
    np.testing.assert_allclose(p16.positions[:9], rig9.positions)
    np.testing.assert_allclose(pm16["idle"].positions[:, :9], mot9.positions)
    np.testing.assert_allclose(pm16["idle"].positions[:, 9:], 0.0)

