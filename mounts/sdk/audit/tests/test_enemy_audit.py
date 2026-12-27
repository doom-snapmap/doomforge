"""Offline Tier 1 audit tests for idAI2 spawn & Level-4 warning invariants."""

from pathlib import Path

from mounts.sdk.audit.enemy import audit_enemies


def _write_minimal_mod(root: Path, *, actor_extra: str = "", ed_groups: tuple[str, ...] = ("head", "chest"), web_subwebs: tuple[str, ...] = ("falter", "death")) -> None:
    (root / "scripts").mkdir(parents=True, exist_ok=True)
    (root / "scripts/imp.lua").write_text('api = 1\nowns("imp")\n', encoding="utf-8")
    (root / "effects").mkdir(parents=True, exist_ok=True)
    (root / "effects/imp_body.decl").write_text(
        """{
    edit = {
        editEvents = {
            num = 2;
            item[0] = {
                name = "death_fade";
                type = "FX_RENDERPARM";
                delay = { x = 0.1; y = 0.1; }
                fadeInTime = 0.95;
                startCondition = { num = 2; item[0] = "FX_START_DEATH_2"; item[1] = "FX_START_DEATH_BFG"; }
                stopCondition = { num = 1; item[0] = "FX_NONE"; }
                renderParmParms = { declRenderParm = "deathfadeopacity"; }
            }
            item[1] = {
                name = "post_idle_fade";
                type = "FX_RENDERPARM";
                delay = { x = 3.1; y = 3.1; }
                fadeInTime = 0.95;
                startCondition = { num = 1; item[0] = "FX_START_DEATH_1"; }
                stopCondition = { num = 2; item[0] = "FX_START_DEATH_2"; item[1] = "FX_START_DEATH_BFG"; }
                renderParmParms = { declRenderParm = "deathfadeopacity"; }
            }
        }
    }
}
""",
        encoding="utf-8",
    )
    (root / "decls/entitydamage").mkdir(parents=True, exist_ok=True)
    items = "\n".join(
        f'            item[{i}] = {{ groupName = "{g}"; maxHealthFraction = 1; }}'
        for i, g in enumerate(ed_groups)
    )
    (root / "decls/entitydamage/imp.decl").write_text(
        f"{{\n    edit = {{\n        damageGroups = {{\n            num = {len(ed_groups)};\n{items}\n        }}\n    }}\n}}\n",
        encoding="utf-8",
    )
    (root / "decls/animweb").mkdir(parents=True, exist_ok=True)
    sw_txt = "\n".join(
        f'    subWeb "{sw}" {{ state "s" {{ node "teleport_entrance" {{}} }} }}' if sw == "spawn" else f'    subWeb "{sw}" {{}}'
        for sw in web_subwebs
    )
    (root / "decls/animweb/imp.decl").write_text("{\n" + sw_txt + "\n}\n", encoding="utf-8")
    (root / "entities").mkdir(parents=True, exist_ok=True)
    (root / "entities/imp.decl").write_text(
        f"""{{
    inherit = "ai/default";
    class = "idAI2";
    edit = {{
        fxDecl = "effects/imp_body";
        aiConstants = {{
            animation = {{
                animWebs = {{
                    animWebs[0] = "decls/animweb/imp";
                }}
            }}
        }}
        {actor_extra}
    }}
}}
""",
        encoding="utf-8",
    )


def test_audit_catches_empty_injured_states_level6_spawn_error(tmp_path):
    _write_minimal_mod(
        tmp_path,
        actor_extra="""
        aiEditable = {
            spawnSettings = { entranceAnimPath = "decls/animweb/imp/spawn/teleport_entrance"; }
        }
        actorEditable = {
            entityDamageComponent = { entityDamage = "decls/entitydamage/imp"; }
            injuredStates = { num = 0; }
        }
        """,
    )
    res = audit_enemies(tmp_path)
    assert not res["ok"]
    assert any(f["kind"] == "enemy.empty_injured_states" for f in res["findings"])


def test_audit_catches_mismatched_injured_damage_group(tmp_path):
    _write_minimal_mod(
        tmp_path,
        actor_extra="""
        aiEditable = {
            spawnSettings = { entranceAnimPath = "decls/animweb/imp/spawn/teleport_entrance"; }
        }
        actorEditable = {
            entityDamageComponent = { entityDamage = "decls/entitydamage/imp"; }
            injuredStates = {
                num = 1;
                item[0] = {
                    name = "not_injured";
                    damageGroupMaxGoreLevels = {
                        num = 1;
                        item[0] = { damageGroupName = "nonexistent_limb"; maxGoreLevel = "GORELEVEL_LIGHT_DAMAGE"; }
                    }
                }
            }
        }
        """,
    )
    res = audit_enemies(tmp_path)
    assert not res["ok"]
    assert any(f["kind"] == "enemy.unknown_injured_damage_group" for f in res["findings"])


def test_audit_catches_missing_entrance_anim_and_missing_falter_subweb(tmp_path):
    _write_minimal_mod(
        tmp_path,
        web_subwebs=("spawn", "death"),
        actor_extra="""
        aiEditable = {
            spawnSettings = { spawnFXEntityDef = "entities/imp_spawn_fx"; }
        }
        actorEditable = {
            entityDamageComponent = { entityDamage = "decls/entitydamage/imp"; }
            injuredStates = {
                num = 1;
                item[0] = {
                    name = "not_injured";
                    damageGroupMaxGoreLevels = {
                        num = 1;
                        item[0] = { damageGroupName = "chest"; maxGoreLevel = "GORELEVEL_LIGHT_DAMAGE"; }
                    }
                }
            }
        }
        """,
    )
    res = audit_enemies(tmp_path)
    kinds = {f["kind"] for f in res["findings"]}
    assert "enemy.missing_entrance_anim" in kinds
    assert "enemy.missing_animweb_subweb" in kinds


def test_audit_passes_valid_not_injured_state_matching_entity_damage(tmp_path):
    _write_minimal_mod(
        tmp_path,
        actor_extra="""
        aiEditable = {
            spawnSettings = { entranceAnimPath = "decls/animweb/imp/spawn/teleport_entrance"; }
        }
        actorEditable = {
            entityDamageComponent = { entityDamage = "decls/entitydamage/imp"; }
            injuredStates = {
                num = 1;
                item[0] = {
                    name = "not_injured";
                    damageGroupMaxGoreLevels = {
                        num = 1;
                        item[0] = { damageGroupName = "chest"; maxGoreLevel = "GORELEVEL_LIGHT_DAMAGE"; }
                    }
                }
            }
        }
        """,
    )
    res = audit_enemies(tmp_path)
    assert res["ok"], res["findings"]


def test_audit_catches_uppercase_af_skeleton_joint(tmp_path):
    import numpy as np
    from mounts.sdk.doom2016.model import skeleton_edit
    from mounts.sdk.doom2016.model.mesh import build_2016
    from mounts.sdk.doom2016.model.md6_codec import serialize_mesh

    _write_minimal_mod(
        tmp_path,
        actor_extra="""
        renderModelInfo = { model = "meshes/imp/body.md6"; }
        afProperties = { articulatedFigure = "decls/articulatedfigure/imp"; }
        aiEditable = {
            spawnSettings = { entranceAnimPath = "decls/animweb/imp/spawn/teleport_entrance"; }
        }
        actorEditable = {
            entityDamageComponent = { entityDamage = "decls/entitydamage/imp"; }
            injuredStates = {
                num = 1;
                item[0] = {
                    name = "not_injured";
                    damageGroupMaxGoreLevels = {
                        num = 1;
                        item[0] = { damageGroupName = "chest"; maxGoreLevel = "GORELEVEL_LIGHT_DAMAGE"; }
                    }
                }
            }
        }
        """,
    )
    (tmp_path / "meshes/imp").mkdir(parents=True, exist_ok=True)
    empty_mesh, _ = build_2016([], b"meshes/imp/body.md6skl", b"", real_bindings=True, num_skl_joints=2)
    empty_mesh.bounds_a = empty_mesh.bounds_b = bytes(24)
    (tmp_path / "meshes/imp/body.bmd6model").write_bytes(serialize_mesh(empty_mesh))
    skl_bytes = skeleton_edit.build(
        ("origin", "Waist"),
        (-1, 0),
        np.array([[0.0, 0.0, 0.0, 1.0], [0.0, 0.0, 0.0, 1.0]], dtype=np.float32),
        np.ones((2, 3), dtype=np.float32),
        np.zeros((2, 3), dtype=np.float32),
        np.tile(np.array([1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1, 0], dtype=np.float32), (2, 1)),
        0x1234,
        joint_groups={2: [1, 1]},
    )
    (tmp_path / "meshes/imp/body.bmd6skl").write_bytes(skl_bytes)
    (tmp_path / "meshes/imp/body.md6.decl").write_text(
        'mesh "meshes/imp/body.md6mesh"\nhitTestGroup "body" {}\ndamageGroup "chest" {}\n',
        encoding="utf-8",
    )
    (tmp_path / "decls/articulatedfigure").mkdir(parents=True, exist_ok=True)
    (tmp_path / "decls/articulatedfigure/imp.decl").write_text(
        'articulatedFigure imp {\n    body "waist" {\n        joint "Waist"\n    }\n}\n',
        encoding="utf-8",
    )
    res = audit_enemies(tmp_path)
    kinds = {f["kind"] for f in res["findings"]}
    assert "enemy.uppercase_af_joint" in kinds


def test_audit_catches_reserved_af_body_name(tmp_path):
    import numpy as np
    from mounts.sdk.doom2016.model import skeleton_edit
    from mounts.sdk.doom2016.model.mesh import build_2016
    from mounts.sdk.doom2016.model.md6_codec import serialize_mesh

    _write_minimal_mod(
        tmp_path,
        actor_extra="""
        renderModelInfo = { model = "meshes/imp/body.md6"; }
        afProperties = { articulatedFigure = "decls/articulatedfigure/imp"; }
        aiEditable = {
            spawnSettings = { entranceAnimPath = "decls/animweb/imp/spawn/teleport_entrance"; }
        }
        actorEditable = {
            entityDamageComponent = { entityDamage = "decls/entitydamage/imp"; }
            injuredStates = {
                num = 1;
                item[0] = {
                    name = "not_injured";
                    damageGroupMaxGoreLevels = {
                        num = 1;
                        item[0] = { damageGroupName = "chest"; maxGoreLevel = "GORELEVEL_LIGHT_DAMAGE"; }
                    }
                }
            }
        }
        """,
    )
    (tmp_path / "meshes/imp").mkdir(parents=True, exist_ok=True)
    empty_mesh, _ = build_2016([], b"meshes/imp/body.md6skl", b"", real_bindings=True, num_skl_joints=2)
    empty_mesh.bounds_a = empty_mesh.bounds_b = bytes(24)
    (tmp_path / "meshes/imp/body.bmd6model").write_bytes(serialize_mesh(empty_mesh))
    skl_bytes = skeleton_edit.build(
        ("origin", "d3_lupleg"),
        (-1, 0),
        np.array([[0.0, 0.0, 0.0, 1.0], [0.0, 0.0, 0.0, 1.0]], dtype=np.float32),
        np.ones((2, 3), dtype=np.float32),
        np.zeros((2, 3), dtype=np.float32),
        np.tile(np.array([1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1, 0], dtype=np.float32), (2, 1)),
        0x1234,
        joint_groups={2: [1, 1]},
    )
    (tmp_path / "meshes/imp/body.bmd6skl").write_bytes(skl_bytes)
    (tmp_path / "meshes/imp/body.md6.decl").write_text(
        'mesh "meshes/imp/body.md6mesh"\nhitTestGroup "body" {}\ndamageGroup "chest" {}\n',
        encoding="utf-8",
    )
    (tmp_path / "decls/articulatedfigure").mkdir(parents=True, exist_ok=True)
    (tmp_path / "decls/articulatedfigure/imp.decl").write_text(
        'articulatedFigure imp {\n    body "body_LeftFoot" {\n        joint "d3_lupleg"\n    }\n    body "afbody_root" {\n        joint "origin"\n    }\n}\n',
        encoding="utf-8",
    )
    res = audit_enemies(tmp_path)
    kinds = {f["kind"] for f in res["findings"]}
    assert "enemy.reserved_af_body_name" in kinds
    assert "enemy.af_origin_body_joint" in kinds


def test_audit_catches_inherited_shield_attachment_and_spawn_fx_leak(tmp_path):
    _write_minimal_mod(
        tmp_path,
        actor_extra="""
        aiEditable = {
            spawnSettings = { entranceAnimPath = "decls/animweb/imp/spawn/teleport_entrance"; }
        }
        actorEditable = {
            entityDamageComponent = { entityDamage = "decls/entitydamage/imp"; }
            injuredStates = {
                num = 1;
                item[0] = {
                    name = "not_injured";
                    damageGroupMaxGoreLevels = {
                        num = 1;
                        item[0] = { damageGroupName = "chest"; maxGoreLevel = "GORELEVEL_LIGHT_DAMAGE"; }
                    }
                }
            }
        }
        """,
    )
    (tmp_path / "editor/templates").mkdir(parents=True, exist_ok=True)
    (tmp_path / "editor/templates/imp.decl").write_text(
        '{\n    inherit = "demons/hellified_marine_shotgunner_enc";\n    edit = { renderInfo = { renderModelName = "meshes/imp/body.md6"; } }\n}\n',
        encoding="utf-8",
    )
    (tmp_path / "editor/strings.json").write_text('{"imp_name": "Imp"}\n', encoding="utf-8")
    (tmp_path / "scripts/imp.lua").write_text(
        'api = 1\nowns("imp")\nd3.on_death(nil, "imp_spawn_fx")\n',
        encoding="utf-8",
    )
    res = audit_enemies(tmp_path)
    kinds = {f["kind"] for f in res["findings"]}
    assert "enemy.inherited_editor_attachment" in kinds
    assert "enemy.permanent_spawn_fx_leak" in kinds


def test_sparse_idle_and_zero_offset_hit_spheres(monkeypatch):
    from mounts.sdk.audit import enemy
    from mounts.sdk.doom2016.anim import anim_tracks

    q = (0, 0, 0, 1)
    monkeypatch.setattr(enemy.skeleton_edit, "joint_table", lambda _: [("base", -1), ("face", 0)])
    monkeypatch.setattr(enemy.skeleton_edit, "bind_pose", lambda _: [(q, (0, 0, 0)), (q, (0, 0, 6))])
    monkeypatch.setattr(anim_tracks, "sample", lambda _: [({}, {})])
    groups = """
        hitTestGroup "head" { face { radius 1 } }
        hitTestGroup "chest" { base { offset ( 2 0 0 ) radius 2 } }
    """
    assert enemy.head_sightlines(b"", b"", groups)
    monkeypatch.setattr(anim_tracks, "sample", lambda _: [({}, {1: (0, 0, 0)})])
    assert not enemy.head_sightlines(b"", b"", groups)
    side = groups.replace("face {", "Face {").replace("2 0 0", "0 4 0")
    assert enemy.head_sightline_angles(b"", b"", side) == {-90: True, -45: True, 0: True, 45: True, 90: False}
    assert not enemy.head_sightlines(b"", b"", side)
