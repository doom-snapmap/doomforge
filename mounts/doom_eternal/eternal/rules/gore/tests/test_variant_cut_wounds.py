"""Cut helpers may still name the wounds of the inherited body."""
from types import SimpleNamespace

import pytest

from mounts.sdk.core.decl.decltext import parse
from mounts.doom_eternal.eternal.rules.gore.build import _variant_wounds


def container(model, names):
    rows = " ".join(f'item[{i}] = "{name}";' for i, name in enumerate(names))
    return parse('{ edit = { model = "md6def/' + model + '"; wounds = { num = ' + str(len(names)) + '; ' + rows + ' } } }')


@pytest.mark.parametrize("model,names,match", [
    ("parent", ["base/a", "base/b"], True),
    ("parent", ["base/b", "base/a"], False),
    ("parent", ["base/a"], False),
    ("other", ["base/a", "base/b"], False),
])
def test_only_whole_matching_ancestor_table_rebinds(model, names, match):
    tables = {
        "current": container("child", ["child/a", "child/b"]),
        "original": container(model, names),
        "helper": container("parent", ["base/a", "base/b", "base/cut"]),
    }
    gore = SimpleNamespace(
        md6def_chain=lambda name: [(name, ""), ("md6def/parent", "")],
        names=lambda kind: list(tables),
        model_container=tables.__getitem__,
    )
    expected = {"base/a": "child/a", "base/b": "child/b"} if match else {}
    assert _variant_wounds(gore, "child", "current") == expected
