import pytest

from mounts.sdk.core.decl.decltext import parse
from mounts.doom_eternal.eternal.rules.brain.pack import BrainError, link_subgraphs

PARENT = """{ edit = { subGraphs = { num = 1; item[0] = { object = { name = "main"; } } }
    links = { num = 0; } } }"""
CHILD = """{ edit = {
    subGraphs = { num = 1; item[0] = { object = { name = "side";
        nodes = { num = 1; item[0] = { object = { name = "visit"; } } }
    } } }
    links = { num = 2;
        item[0] = { object = { startNode = "other"; endNode = "other"; } }
        item[1] = { object = { startNode = "visit"; endNode = "visit"; } }
    }
} }"""
IMPORTS = [{"source": "aux.decl", "name": "side"}]


def test_links_follow_the_imported_child_only(tmp_path):
    (tmp_path / "aux.decl").write_text(CHILD)
    text = link_subgraphs(PARENT, IMPORTS, [tmp_path])
    edit = parse(text).get("edit")
    assert edit.scalar("subGraphs", "num") == "2"
    assert edit.scalar("subGraphs", "item[1]", "object", "name") == '"side"'
    assert edit.scalar("links", "num") == "1"
    assert edit.scalar("links", "item[0]", "object", "startNode") == '"visit"'
    with pytest.raises(BrainError, match="duplicate"):
        link_subgraphs(text, IMPORTS, [tmp_path])


def test_no_broken_links_or_absent_dependencies(tmp_path):
    with pytest.raises(BrainError, match="no aux.decl"):
        link_subgraphs(PARENT, IMPORTS, [tmp_path])
    (tmp_path / "aux.decl").write_text(CHILD.replace('endNode = "visit"', 'endNode = "other"'))
    with pytest.raises(BrainError, match="outside"):
        link_subgraphs(PARENT, IMPORTS, [tmp_path])
