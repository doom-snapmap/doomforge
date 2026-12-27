"""The brain pack carries each decl as its inherit chain resolves it (R-UC1): the parent's whole object, then the
child's own members over it, a block member by member and a value replacing (doomforge.core.decl.inherit). Before
R-UC1 a positioning decl was carried with its own members only, so a child that wrote its edit.data as a delta of its
parent (as Eternal's decls do) lost everything it inherits."""

from __future__ import annotations

from pathlib import Path

import pytest

from mounts.sdk.core.decl import decltext as D
from mounts.doom_eternal.eternal.rules.brain import pack

ROOT = '{\n\tedit = {\n\t\tdataName = "default";\n\t\tdata = {\n\t\t\tmaxTravelTime = {\n\t\t\t\tvalue = 4;\n\t\t\t}\n' \
       '\t\t\tidealTravelTime = {\n\t\t\t\tvalue = 0;\n\t\t\t}\n\t\t\tdesiredFiringSolutionRadius = -0.0189999994;\n\t\t}\n\t}\n}'
DEFAULT = '{\n\tinherit = "default";\n\tedit = {\n\t\tdata = {\n\t\t\tminVisibility = 0.3;\n\t\t\tmaxTravelTime = {\n' \
          '\t\t\t\tvalue = 999;\n\t\t\t}\n\t\t\tmaxDistanceFromEnemy = 39.014;\n\t\t}\n\t}\n}'
MID = '{\n\tinherit = "x/default";\n\tedit = {\n\t\tdata = {\n\t\t\tmaxDistanceFromEnemy = 19.507;\n\t\t}\n\t}\n}'
LEAF = '{\n\tinherit = "x/mid";\n\tedit = {\n\t\tdataName = "object";\n\t\tdata = {\n\t\t\tmaxDistanceFromEnemy = 9.525;\n' \
       '\t\t\tidealTravelTime = {\n\t\t\t\tvalue = 0;\n\t\t\t}\n\t\t}\n\t}\n}'


def _decls(tmp_path: Path, files: dict[str, str]) -> Path:
    for rel, text in files.items():
        f = tmp_path / rel
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_bytes(text.encode("utf-8"))
    return tmp_path


def test_a_decl_is_read_as_its_inherit_chain_resolves_it(tmp_path):
    d = _decls(tmp_path, {"aipositioningparms/default.decl": ROOT, "aipositioningparms/x/default.decl": DEFAULT,
                          "aipositioningparms/x/mid.decl": MID, "aipositioningparms/x/leaf.decl": LEAF})
    src = d / "aipositioningparms" / "x" / "leaf.decl"
    tree = D.parse(pack.resolved_text([d], src, "aipositioningparms/x/leaf.decl"))
    assert tree.scalar("edit", "dataName") == '"object"'                       # the child's value replaces
    assert tree.scalar("edit", "data", "maxDistanceFromEnemy") == "9.525"
    assert tree.scalar("edit", "data", "minVisibility") == "0.3"               # the grandparent's, kept
    assert tree.scalar("edit", "data", "maxTravelTime", "value") == "999"      # the parent's over the root's
    assert tree.scalar("edit", "data", "desiredFiringSolutionRadius") == "-0.0189999994"   # the root's
    assert pack.inherit_parents([d], "aipositioningparms/x/leaf.decl") == [
        "aipositioningparms/x/mid.decl", "aipositioningparms/x/default.decl", "aipositioningparms/default.decl"]


def test_a_decl_without_inherit_is_read_as_written_and_a_missing_parent_refuses(tmp_path):
    d = _decls(tmp_path, {"aipositioningparms/default.decl": ROOT, "aipositioningparms/x/default.decl": DEFAULT,
                          "aipositioningparms/x/leaf.decl": LEAF})
    root = d / "aipositioningparms" / "default.decl"
    assert pack.resolved_text([d], root, "aipositioningparms/default.decl") == ROOT   # its bytes, untouched
    with pytest.raises(pack.InheritError, match="inherits aipositioningparms/x/mid"):
        pack.resolved_text([d], d / "aipositioningparms" / "x" / "leaf.decl", "aipositioningparms/x/leaf.decl")
    assert pack.inherit_parents([d], "aipositioningparms/x/leaf.decl") == ["aipositioningparms/x/mid.decl"]


def test_the_positionings_module_carries_each_decl_merged_down_its_chain(tmp_path):
    d = _decls(tmp_path, {"aipositioningparms/default.decl": ROOT, "aipositioningparms/x/default.decl": DEFAULT,
                          "aipositioningparms/x/mid.decl": MID, "aipositioningparms/x/leaf.decl": LEAF})
    text, rep = pack.positioning_lua([d], "x/default", ["x/default", "x/leaf"])
    assert pack.positioning_module_decls(text) == ["x/default", "x/leaf"] and rep["missing"] == []
    leaf = text[text.index('["x/leaf"]'):]
    assert "minVisibility" in leaf and "desiredFiringSolutionRadius" in leaf and "value = 999" in leaf
