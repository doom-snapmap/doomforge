from types import SimpleNamespace

import pytest

from mounts.doom_eternal.eternal.rules.gore.breakables import _piece_motions
from mounts.doom_eternal.eternal.rules.gore.build import figures


def test_foreign_parent_figure_binds_only_the_selected_child():
    src = SimpleNamespace(
        figures={
            "auto": {"inherited": True, "ragdoll": "body", "model": "md6def/base.md6"},
            "unused": {"inherited": True, "ragdoll": "omitted", "model": "md6def/base.md6"},
        },
        main_md6def="md6def/variant.md6",
        md6def_skeleton=lambda _: "base",
    )
    assert figures(src, "auto", "") == {"variant_auto": ("body", "base", "variant.md6", "auto")}
    src.md6def_skeleton = lambda name: name
    with pytest.raises(ValueError, match="different skeleton"):
        figures(src, "auto", "")


def test_split_fragments_use_the_confirmed_global_piece_indices():
    names = {"mesh_7", "mesh_8", "mesh_9"}
    actual = {"mesh_1": "mesh_7", "mesh_2": "mesh_8", "mesh_3": "mesh_9"}
    assert _piece_motions(names, {"mesh_2": "force"}, "source", "split", [], actual) == {"mesh_8": "force"}
    for broken in (dict(actual, mesh_2="mesh_7"), {"mesh_1": "mesh_9"}, dict(actual, mesh_4="mesh_7")):
        with pytest.raises(ValueError, match="piece map"):
            _piece_motions(names, {"mesh_2": "force"}, "source", "split", [], broken)
    assert _piece_motions(names, {"geo_8": "hit"}, "source", "whole", []) == {"mesh_8": "hit"}
    with pytest.raises(ValueError, match="not in whole"):
        _piece_motions(names, {"geo_4": "hit"}, "source", "whole", [])
