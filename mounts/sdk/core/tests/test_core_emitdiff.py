"""mounts.sdk.core.emitdiff: the identical-emit proof compares every file, and the reports outside timings and paths."""

import json

from mounts.sdk.core import emitdiff


def _folder(root, name, files, report=None):
    d = root / name
    for rel, body in files.items():
        p = d / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(body)
    if report is not None:
        (root / f"{name}.emit.json").write_text(json.dumps(report), encoding="utf-8")
    return d


def test_identical_folders_with_reports_that_differ_only_in_time_and_place(tmp_path):
    a = _folder(tmp_path / "a", "tyrant", {"mod.json": b"{}", "assets/x.decl": b"x"},
                {"files": 2, "seconds": 3.0, "folder": "C:\\one\\tyrant", "cache": "doomforge/mods/_cache/tyrant"})
    b = _folder(tmp_path / "b", "tyrant", {"mod.json": b"{}", "assets/x.decl": b"x"},
                {"files": 2, "seconds": 9.5, "folder": "D:\\two\\tyrant", "cache": "C:\\home\\cache\\tyrant"})
    res = emitdiff.compare(a, b)
    assert res["identical"], res
    assert emitdiff.main([str(a), str(b)]) == 0


def test_a_changed_byte_a_missing_file_or_a_changed_count_is_reported(tmp_path):
    a = _folder(tmp_path / "a", "t", {"assets/x.decl": b"x", "assets/y.decl": b"y"}, {"files": 2})
    b = _folder(tmp_path / "b", "t", {"assets/x.decl": b"X"}, {"files": 1})
    res = emitdiff.compare(a, b)
    assert not res["identical"]
    assert res["changed"] == ["assets/x.decl"] and res["only_baseline"] == ["assets/y.decl"]
    assert res["report"] and "/files" in res["report"][0]


def test_a_generator_moved_to_another_module_is_a_location_not_a_difference(tmp_path):
    a = _folder(tmp_path / "a", "t", {"x": b"1"}, {"generators": [{"module": "doomforge.tyrant.decls", "args": []}]})
    b = _folder(tmp_path / "b", "t", {"x": b"1"}, {"generators": [{"module": "mounts.doom_eternal.eternal.rules.chassis.decls", "args": []}]})
    assert emitdiff.compare(a, b)["identical"]