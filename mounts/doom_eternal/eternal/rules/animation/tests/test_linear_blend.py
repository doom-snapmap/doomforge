"""The actor web must carry a stock blend function and a real closing quote."""

import pytest

from mounts.doom_eternal.eternal.rules.animation.animweb import convert_animweb, normalize_linear_blend
from mounts.doom_eternal.eternal.rules.animation.decltree import parse_text


def _tree(expression, coordinates):
    aliases = "".join(
        f'alias {{\nname "motion/stride{i}.md6anim"\ncoordinate ( {value} )\n}}\n'
        for i, value in enumerate(coordinates)
    )
    return f'tree {{\nmodelIndex 0\nblendEq "{expression}"\nanims {{\n{aliases}}}\n}}'


@pytest.mark.parametrize("end", ["\\", ""])
def test_convert_one_axis_call_and_preserve_the_four_directions(end):
    tree = _tree("blendy( bodyMoveAngle, anim[ 0, 3 ] )" + end, [180, 0, 90, -90])
    source = """{
props { gridSize 32 }
states { state "move" }
subWebs {
    subWeb "mobile" {
        node "move" {
            props { }
            blendTrees {
                %s
            }
        }
    }
}
}""" % tree
    out, report = convert_animweb(source, {f"motion/stride{i}.md6anim" for i in range(4)})
    assert report["counts"]["linear_blends_normalized"] == 1
    assert 'blendEq "blendy1( bodyMoveAngle, anim[ 0, 3 ] )"\n' in out
    assert [s.strip() for s in out.splitlines() if "coordinate" in s] == [
        "coordinate ( 180 )", "coordinate ( 0 )", "coordinate ( 90 )", "coordinate ( -90 )",
    ]


def test_blend_requires_one_dimension_and_an_existing_clip_range():
    for coords in ([0, "1 2"], [0]):
        tree = parse_text(_tree("blendy(turn, anim[0,1])", coords)).find("tree")
        with pytest.raises(ValueError, match="one coordinate"):
            normalize_linear_blend(tree)
    for expr in ("blendy1(turn, anim[0,1])", "blendy2(x, y)", "anim0"):
        tree = parse_text(_tree(expr, [0, 1])).find("tree")
        assert not normalize_linear_blend(tree)
        assert tree.value("blendEq") == f'"{expr}"'
