import json

from mounts.sdk.audit.materials import audit_materials


def test_member_and_standalone_material_lists_keep_detail_warnings(tmp_path):
    root = tmp_path / "mod"
    (root / "materials").mkdir(parents=True)
    names = {"materials": ["models/item"]}
    detail = {"baked_detail_layers": {"models/prop": {"source_only": ["trim"]}}}
    (tmp_path / "mod.emit.json").write_text(json.dumps(names))
    (root / "pack.emit.json").write_text(json.dumps({"members": {
        "body": names, "prop": {"materials": detail},
    }}))
    report = audit_materials(root)
    assert report["ok"]
    assert [w["layers"] for w in report["warnings"]] == [["trim"]]
