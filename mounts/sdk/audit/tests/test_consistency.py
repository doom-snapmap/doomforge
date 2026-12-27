"""Regression tests for doomforge.audit.consistency (gore-wound validation & actor animWeb discovery)."""

from __future__ import annotations

import json
from pathlib import Path

from mounts.sdk.audit.consistency import audit_consistency


def test_editor_self_parent_and_tree_less_spawn_exit_are_findings(tmp_path, monkeypatch):
    monkeypatch.setattr("mounts.sdk.audit.consistency._stock_editor_names", lambda: {"units/test"})
    row = tmp_path / "editor/templates/units/test.decl"
    row.parent.mkdir(parents=True)
    row.write_text('{ inherit = "decls/snapeditorentitydef/units/test"; }')
    web = tmp_path / "decls/animweb/characters/test.decl"
    web.parent.mkdir(parents=True)
    web.write_text("""{
        subWebs {
            subWeb "editor" { }
            subWeb "spawn" {
                node "enter" {
                    blendTrees { tree { anims { alias { name "enter" } } } }
                    edges { edge { toState "exit" } }
                }
                node "exit" { blendTrees { } }
            }
        }
    }""")
    assert {f["kind"] for f in audit_consistency(tmp_path)["findings"]} == {
        "animweb.spawn_blend", "animweb.empty_blend", "editor.self_inheritance",
    }
    row.write_text('{ inherit = "units/test"; }')
    web.write_text(web.read_text().replace('blendTrees { }', 'blendTrees { tree { anims { alias { name "idle" } } } }'))
    assert audit_consistency(tmp_path)["ok"]


def test_parent_uses_tile_id_and_relocated_base_even_when_template_has_a_different_name(tmp_path, monkeypatch):
    monkeypatch.setattr("mounts.sdk.audit.consistency._stock_editor_names", lambda: {"units/test", "units/stock _enc"})
    (tmp_path / "mod.json").write_text('{"snapmap-plus":{"salt":"test0001"}}')
    template = tmp_path / "editor/templates/shared.decl"
    template.parent.mkdir(parents=True)
    template.write_text('{ inherit = "units/test"; edit = { } }')
    tile = {"entity": "entities/unit", "template": "editor/templates/shared.decl"}
    tiles = {"units/test": tile, "other": {"entity": "entities/other", "base": "units/stock _enc"}}

    def findings(parent):
        tile["base"] = parent
        (tmp_path / "editor/toybox.json").write_text(json.dumps({"tiles": tiles}))
        return [f["kind"] for f in audit_consistency(tmp_path)["findings"]]

    assert findings("units/test") == []
    assert findings("decls/snapeditorentitydef/other") == []
    assert findings("decls/snapeditorentitydef/units/test") == ["editor.self_inheritance"]
    assert findings("mods/test0001/units/test") == ["editor.self_inheritance"]
    assert findings("decls/snapeditorentitydef/missing") == ["editor.missing_parent"]
    assert findings("units/stock_enc") == ["editor.missing_parent"]
    assert findings("units/te st") == ["editor.missing_parent"]


def test_native_routes_must_reach_a_pose_and_spawn_must_request_it_directly(tmp_path):
    path = tmp_path / "decls/animweb/actor.decl"
    path.parent.mkdir(parents=True)
    text = '''{ subWebs {
        subWeb "editor" { }
        subWeb "combat" {
            node "entry" {
                blendTrees { tree { anims { alias { name "enter" } } } }
                edges { edge { toState "route" } }
            }
            node "route" {
                props { customFlags AW_CF_PASSTHROUGH }
                blendTrees { }
                edges { edge { toState "idle" } }
            }
            node "idle" { blendTrees { tree { anims { alias { name "idle" } } } } }
        }
    } }'''

    def findings(body):
        path.write_text(body)
        return {f["kind"] for f in audit_consistency(tmp_path)["findings"]}

    assert not findings(text)
    assert findings(text.replace('"combat"', '"spawn"')) == {"animweb.spawn_blend"}
    direct = text.replace('"combat"', '"spawn"').replace('toState "route"', 'toState "idle"')
    assert not findings(direct)
    assert findings(direct.replace('tree { anims', 'tree { modelIndex 1\nanims', 1)) == {"animweb.spawn_blend"}
    assert findings(text.replace('alias { name "enter" }', '')) == {"animweb.empty_blend"}
    assert findings(text.replace('toState "idle"', 'toState "route"')) == {"animweb.empty_blend"}
    assert findings(text.replace('toState "idle"', '')) == {"animweb.empty_blend"}
    assert findings(text.replace('alias { name "idle" }', '')) == {"animweb.empty_blend"}
    assert findings(text.replace('tree { anims', 'tree { blendEq "bad\\"\nanims')) == {"animweb.blend_equation"}


def test_gore_wound_validates_md6_gore_blocks_and_plural_gorewounds_dir(tmp_path: Path):
    (tmp_path / "meshes").mkdir(parents=True)
    (tmp_path / "meshes/demon.md6.decl").write_text(
        'meshKits {\n\tGore 2 {\n\t\t"chest_cap" = "chest_cap_mesh"\n\t\t"head_cap" = "head_cap_mesh"\n\t}\n}\n',
        encoding="utf-8",
    )
    (tmp_path / "decls/gorewounds").mkdir(parents=True)
    # Valid wound referencing an existing Gore kit
    (tmp_path / "decls/gorewounds/chest.decl").write_text(
        '{ edit = { visuals = { meshKits = { num = 1; item[0] = "chest_cap"; } } } }\n',
        encoding="utf-8",
    )
    # Wound referencing a missing kit -> gore.unverified_meshkit
    (tmp_path / "decls/gorewounds/bad_kit.decl").write_text(
        '{ edit = { visuals = { meshKits = { num = 1; item[0] = "nonexistent_kit"; } } } }\n',
        encoding="utf-8",
    )
    # Wound hiding a mesh with an unrelated num = 0 elsewhere in the decl -> MUST still catch mesh hole
    (tmp_path / "decls/gorewounds/scoped_hole.decl").write_text(
        '{\n\tedit = {\n'
        '\t\totherList = { num = 0; }\n'
        '\t\tmeshesToHide = { num = 1; item[0] = "torso_outer"; }\n'
        '\t}\n}\n',
        encoding="utf-8",
    )
    # Wound with meshesToHide.num = 0 -> NOT a mesh hole
    (tmp_path / "decls/gorewounds/no_hide.decl").write_text(
        '{ edit = { meshesToHide = { num = 0; } } }\n',
        encoding="utf-8",
    )

    rep = audit_consistency(tmp_path)
    assert rep["gore_wounds_checked"] == 4
    assert rep["md6_gore_kits_found"] == 2
    by_file = {(w["file"], w["kind"]) for w in rep["warnings"]}
    assert ("decls/gorewounds/bad_kit.decl", "gore.unverified_meshkit") in by_file
    assert ("decls/gorewounds/scoped_hole.decl", "gore.unpatched_mesh_hole") in by_file
    assert all(w["file"] != "decls/gorewounds/chest.decl" for w in rep["warnings"])
    assert all(w["file"] != "decls/gorewounds/no_hide.decl" for w in rep["warnings"])


def test_eternal_style_actor_animweb_discovered_and_checked(tmp_path: Path):
    # Actor entityDef pointing to characters/monsters/imp.decl (no body.decl)
    (tmp_path / "entities/ai/demon").mkdir(parents=True)
    (tmp_path / "entities/ai/demon/imp.decl").write_text(
        '{ edit = { animWebs = { animWebs[0] = "decls/animweb/characters/monsters/imp"; } } }\n',
        encoding="utf-8",
    )
    (tmp_path / "decls/animweb/characters/monsters").mkdir(parents=True)
    (tmp_path / "decls/animweb/characters/monsters/imp.decl").write_text(
        'subWebs { subWeb "combat" { } }\n',
        encoding="utf-8",
    )
    # Sync, hands, and prop animWebs must NOT trigger missing_editor_idle
    for rel in (
        "decls/animweb/syncmelee/imp.decl",
        "decls/animweb/sync/cast0.decl",
        "decls/animweb/hands/rifle.decl",
        "decls/animweb/props/crate_play.decl",
    ):
        p = tmp_path / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text('subWebs { subWeb "ambient" { } }\n', encoding="utf-8")

    rep = audit_consistency(tmp_path)
    assert rep["actor_webs_checked"] == 1
    assert not rep["ok"]
    assert [(f["kind"], f["file"]) for f in rep["findings"]] == [
        ("editor.missing_editor_idle", "decls/animweb/characters/monsters/imp.decl")
    ]

    # Adding a dedicated Eternal-style *_snapeditor.decl with subWeb "editor" satisfies Check #1
    (tmp_path / "decls/animweb/snapmap/demons").mkdir(parents=True)
    (tmp_path / "decls/animweb/snapmap/demons/imp_snapeditor.decl").write_text(
        'subWebs { subWeb "editor" { } }\n',
        encoding="utf-8",
    )
    rep_ok = audit_consistency(tmp_path)
    assert rep_ok["ok"]
    assert rep_ok["actor_webs_checked"] == 1
    assert rep_ok["findings"] == []

    # If the *_snapeditor.decl itself lacks subWeb "editor", it is still caught
    (tmp_path / "decls/animweb/snapmap/demons/imp_snapeditor.decl").write_text(
        'subWebs { subWeb "idle" { } }\n',
        encoding="utf-8",
    )
    rep_bad_preview = audit_consistency(tmp_path)
    assert not rep_bad_preview["ok"]
    assert [(f["kind"], f["file"]) for f in rep_bad_preview["findings"]] == [
        ("editor.missing_editor_idle", "decls/animweb/snapmap/demons/imp_snapeditor.decl")
    ]
