"""Author-folder references are resolved against the pack that will actually ship."""

from types import SimpleNamespace

import pytest

from mounts.sdk.core.decl import decltext
from mounts.sdk.doom2016.anim import decltree
from mounts.doom_eternal.eternal.emit.stages import author_references as refs
from mounts.doom_eternal.eternal.emit.stages import folder


def test_pack_uses_member_references_and_replays_without_changing_bytes(tmp_path, monkeypatch):
    class Pack(folder.FolderStage):
        existing = None
        files, strings = {}, {}
        recipe = {"name": "sample", "description": "sample"}
        salt = "sample01"
        out = tmp_path / "author"
        members = [
            SimpleNamespace(recipe={"author_references": {"non_inventory_damage": ["direct"]}}, by_name={}),
            SimpleNamespace(recipe={"author_references": {
                "wound_kits": {"folder": "parts", "models": "body", "optional_suffixes": ["_extra"]},
                "inherited_fx_tags": {"derived.md6": ["anchor"]},
            }}, by_name={"generated/decls/md6def/md6def/derived.md6.decl": {"body": b"""{
                init { inherit "md6def/body/main.md6" }
                props { prop "_info" {
                    tag "anchor" {
                        trans ( 0 0 0.01905 )
                        rot ( 0 0 0 1 )
                        parent "joint"
                    }
                } }
            }"""}}),
        ]

        def _clip_events(self):
            return []

        def _attachment_tags(self):
            return []

    translate_folder = folder.translate_folder

    def translate(engine, root, **options):
        layout = translate_folder(engine, root, **options)
        for rel, body in {
            "decls/damage/direct.decl": "{ edit = { damageParms = { minDamage = 3; } } }",
            "decls/damage/inventory.decl": "{ edit = {} }",
            "meshes/body/main.md6.decl": """{
                props { prop "_info" {} }
                meshKits {
                    Gore 2 {
                        "base" = "a"
                        "kept_extra" = "b"
                    }
                }
            }""",
            "decls/gorewounds/parts/torn.decl": """{ edit = { visuals = { meshKits = {
                num = 4; item[0] = "absent_extra"; item[1] = "base";
                item[2] = "kept_extra"; item[3] = "unknown";
            } } } }""",
        }.items():
            (root / rel).parent.mkdir(parents=True, exist_ok=True)
            (root / rel).write_text(body, encoding="utf-8")
        return layout

    monkeypatch.setattr(folder, "translate_folder", translate)
    monkeypatch.setattr(refs, "_read_object", lambda row: row)
    pack = Pack()
    pack._write()
    root = pack.out
    assert "nonInventoryDamage = true" in (root / "decls/damage/direct.decl").read_text()
    assert "nonInventoryDamage" not in (root / "decls/damage/inventory.decl").read_text()
    wound = decltext.parse((root / "decls/gorewounds/parts/torn.decl").read_text())
    kits = wound.find("edit", "visuals", "meshKits")
    assert [(c.key, c.value) for c in kits.children] == [
        ("num", "3"), ("item[0]", '"base"'), ("item[1]", '"kept_extra"'), ("item[2]", '"unknown"')]
    model = decltree.parse_text((root / "meshes/body/main.md6.decl").read_text())
    tag = model.find("props").find("prop", "_info").find("tag", "anchor")
    assert tag.value("parent") == '"joint"' and tag.value("trans") == "( 0 0 1 )"
    before = {p: p.read_bytes() for p in root.rglob("*.decl")}
    for member in pack.members:
        refs.emit_author_references(root, member.recipe["author_references"], member.by_name)
    assert all(p.read_bytes() == data for p, data in before.items())
    with pytest.raises(ValueError, match="No tag"):
        refs.emit_author_references(root, {"inherited_fx_tags": {"derived.md6": ["missing"]}}, member.by_name)
