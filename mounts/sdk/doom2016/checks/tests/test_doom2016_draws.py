"""The draw check (doomforge.doom2016.checks.draws, R-HD1): what it reads from the product's parity run, and what it
refuses without one. The run itself needs a built product checkout and the installed game; the gate runs it."""

import os
from pathlib import Path
import subprocess

import pytest

from mounts.sdk.doom2016.checks import draws as DR

TODAY = """parity: mods/wuahwfly/ai/demon/tyrant
  pin: row wuahwfly: proved, 1 unit(s), 214799565 bytes
  DRAWS BLACK: editor: generated/decls/material/mods/wuahwfly/models/monsters/tyrant/tyrant_head.decl -> snapmapplus/look/1dce74e81c3bcd7e.tga, which nothing serves
  DIVERGES: generated/image/mods/wuahwfly/x.bimage: editor 0123, launch (nothing)
  945 file(s) reached; 1 divergence(s), 2 not known; 0 of own play's whole build (Q6)
parity: work folder C:\\x\\smp_parity_real_1_2 (remove it when done)
"""


def test_parse_reads_black_surfaces_and_divergences():
    out = DR.parse(TODAY)
    assert out["black"] == ["editor: generated/decls/material/mods/wuahwfly/models/monsters/tyrant/tyrant_head.decl -> "
                            "snapmapplus/look/1dce74e81c3bcd7e.tga, which nothing serves"]
    assert out["diverges"] == ["generated/image/mods/wuahwfly/x.bimage: editor 0123, launch (nothing)"]
    assert out["summary"].startswith("945 file(s) reached")


def test_parse_of_a_clean_run_is_empty():
    out = DR.parse("parity: p\n  945 file(s) reached; 0 divergence(s), 0 not known; 0 of own play's whole build (Q6)\n")
    assert out["black"] == [] and out["diverges"] == []


def test_without_a_built_product_with_the_check_it_cannot_run(tmp_path: Path):
    out = DR.run(tmp_path, "tyrant", "wuahwfly", tmp_path, tmp_path)
    assert "error" in out and "no draw check" in out["error"]           # an earlier product would pass a black head
    assert DR.text(out).startswith("draws: could not run")
    (tmp_path / "tests").mkdir()
    (tmp_path / "tests" / "parity_test.c").write_text('say("DRAWS BLACK: ...");\n', encoding="utf-8")
    out = DR.run(tmp_path, "tyrant", "wuahwfly", tmp_path, tmp_path)
    assert "no parity_test.exe built in" in out["error"]
    (tmp_path / "tests" / "obj").mkdir()
    exe = tmp_path / "tests" / "obj" / "parity_test.exe"
    exe.write_bytes(b"MZ")
    assert "names no parity_test sources" in DR.parity_exe(tmp_path)[1]   # no manifest: whether it is current is unknown
    (tmp_path / "tests" / "run-tests.ps1").write_text(
        '$tests = @(\n    @{ name = "parity_test"; serial = $true; src = \'parity_test.c\'; arg = "" }\n)\n',
        encoding="utf-8")
    os.utime(exe, (1, 1))                                                  # older than its source: a stale build
    assert DR.parity_exe(tmp_path)[0] is None
    os.utime(exe, None)
    assert DR.parity_exe(tmp_path)[0] == exe
    assert DR.parity_exe(None)[0] is None


MANIFEST = """$tests = @(
    @{ name = "other_test"; src = 'other_test.c ..\\src\\backend\\other.c'; defs = ''; arg = "" }
    @{ name = "parity_test"; serial = $true; src = '..\\src\\backend\\script\\modunit.c parity_test.c'; defs = '/DX'; arg = "" }
)
$incDirs = @("src\\backend", "src\\common") | ForEach-Object { Join-Path $repo $_ }
"""


def _product(root: Path) -> dict:
    """A checkout whose parity_test is compiled from modunit.c (which includes modunit.h, which includes common.h
    from an include directory) and parity_test.c, beside another test and a backend file only that test compiles."""
    files = {"tests/run-tests.ps1": MANIFEST, "tests/parity_test.c": 'say("DRAWS BLACK: ...");\n',
             "src/backend/script/modunit.c": '#include "../modunit.h"\nint x;\n',
             "src/backend/modunit.h": '#include "common.h"\n', "src/common/common.h": "int c;\n",
             "tests/other_test.c": "int o;\n", "src/backend/other.c": "int b;\n", "src/ui/page.c": "int y;\n"}
    out = {}
    for rel, text in files.items():
        f = root / rel
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_text(text, encoding="utf-8")
        os.utime(f, (1000, 1000))
        out[rel] = f
    (root / "tests" / "obj").mkdir()
    out["exe"] = root / "tests" / "obj" / "parity_test.exe"
    out["exe"].write_bytes(b"MZ")
    os.utime(out["exe"], (2000, 2000))
    return out


def test_parity_sources_are_the_manifests_row_and_the_includes_it_reaches(tmp_path: Path):
    _product(tmp_path)
    got = sorted(f.relative_to(tmp_path.resolve()).as_posix() for f in DR.parity_sources(tmp_path))
    assert got == ["src/backend/modunit.h", "src/backend/script/modunit.c", "src/common/common.h", "tests/parity_test.c"]


def test_a_change_to_a_source_parity_test_is_not_built_from_never_marks_it_stale(tmp_path: Path):
    """R-UC1: the lane's parity_test was refused because another test's source changed after it was built
    (tests/script_api_ai_test.c); only the files the manifest compiles parity_test from, and what they include, count."""
    f = _product(tmp_path)
    for rel in ("tests/other_test.c", "src/backend/other.c", "src/ui/page.c"):
        os.utime(f[rel], (3000, 3000))
    assert DR.parity_exe(tmp_path)[0] == f["exe"]


def test_a_binary_older_than_any_source_it_is_compiled_from_refuses_with_the_rebuild(tmp_path: Path):
    """R-UC1: a lane checkout's parity_test.exe built at an older commit than its sources showed fixed divergences as
    live. A source the manifest compiles parity_test from, or a header it includes, newer than the binary refuses the
    run with one plain line naming the file, the checkout's commit and the command that rebuilds it."""
    f = _product(tmp_path)
    assert DR.parity_exe(tmp_path)[0] == f["exe"]
    os.utime(f["src/common/common.h"], (3000, 3000))                       # a header reached through an include dir
    got, why = DR.parity_exe(tmp_path)
    assert got is None and "src/common/common.h changed after it was built" in why
    os.utime(f["src/common/common.h"], (1000, 1000))
    os.utime(f["src/backend/script/modunit.c"], (3000, 3000))              # a fast-forward rewrote a listed source
    got, why = DR.parity_exe(tmp_path)
    assert got is None
    assert "older than its checkout's sources (src/backend/script/modunit.c changed after it was built" in why
    assert "an unknown commit (not a git checkout)" in why and DR.REBUILD in why
    out = DR.run(tmp_path, "tyrant", "wuahwfly", tmp_path, tmp_path)
    assert DR.text(out).startswith("draws: could not run (the product's parity_test.exe is older")


def test_an_unversioned_product_inside_a_git_checkout_cannot_claim_the_parent_revision(tmp_path, monkeypatch):
    product = tmp_path / "unversioned-product"
    product.mkdir()
    def status(args, **kwargs):
        assert "--show-toplevel" in args
        return subprocess.CompletedProcess(args, 0, stdout=f"{tmp_path}\n0123456789\n")
    monkeypatch.setattr(subprocess, "run", status)
    assert DR.built_from(product) == "an unknown commit (not a git checkout)"
    assert DR.built_from(tmp_path) == "0123456789"


def test_placed_name_is_the_demons_entitydef(tmp_path: Path):
    assert DR.placed_name(tmp_path, "tyrant", "wuahwfly") is None
    (tmp_path / "entities" / "ai" / "demon").mkdir(parents=True)
    (tmp_path / "entities" / "ai" / "demon" / "tyrant.decl").write_text("{}", encoding="utf-8")
    assert DR.placed_name(tmp_path, "tyrant", "wuahwfly") == "mods/wuahwfly/ai/demon/tyrant"


def test_native_check_keeps_its_scratch_inside_doomforge(tmp_path, monkeypatch):
    from mounts.sdk.core import paths

    if os.name != "nt":
        pytest.skip("the parity tool and its test junction are Windows-only")
    monkeypatch.setattr(paths, "primary_home", lambda: tmp_path / "home")
    monkeypatch.setattr(DR, "parity_exe", lambda product: (tmp_path / "parity.exe", None))
    monkeypatch.setattr(DR, "built_from", lambda product: "fixture")
    monkeypatch.setattr(DR, "placed_name", lambda *args: "fixture")
    mod = tmp_path / "read-only-input"
    mod.mkdir()
    (mod / "asset").touch()
    seen = []

    def native(args, **kwargs):
        work = Path(kwargs["env"]["TEMP"])
        seen.append(work)
        assert work.is_relative_to(paths.scratch()) and kwargs["env"]["TMP"] == str(work)
        (work / "smp_parity_real_123").mkdir()
        return subprocess.CompletedProcess(args, 0, stdout="", stderr="")

    monkeypatch.setattr(subprocess, "run", native)
    assert DR.run(mod, "fixture", "abcdefgh", tmp_path, tmp_path)["exit"] == 0
    assert (mod / "asset").exists() and not seen[0].exists()
