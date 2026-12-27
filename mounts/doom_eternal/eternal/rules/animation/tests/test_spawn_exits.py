"""A spawn can enter an authored transition without the normal web path search."""

import pytest

from mounts.sdk.doom2016.anim.decltree import parse_text, write
from mounts.doom_eternal.eternal.rules.animation.animweb import direct_spawn_exits, normalize_linear_blend, restore_light_exits
from mounts.doom_eternal.eternal.rules.brain.pack import web_flags_lua


WEB = """{
    subWebs {
        subWeb "spawn" {
            node "teleport_entrance" {
                blendTrees { tree {
                    modelIndex 0
                    anims { alias { name "enter" } }
                } }
                edges {
                    edge {
                        toState "exit"
                        blendParms {
                            srcAnim "entrance"
                            sourceStartFrame 5
                            sourceEndRelative
                        }
                    }
                }
            }
            node "exit" {
                props {
                    customFlags AW_CF_PASSTHROUGH
                }
                blendTrees { }
                edges {
                    edge {
                        toState "idle"
                        toSubWeb "combat"
                    }
                    edge {
                        toState "idle"
                        toSubWeb "relaxed"
                    }
                }
            }
        }
        subWeb "combat" { node "idle" { blendTrees { tree { anims { alias { name "stand" } } } } } }
        subWeb "relaxed" { node "idle" { blendTrees { tree { anims { alias { name "rest" } } } } } }
    }
}"""


def test_spawn_returns_to_real_trees_with_the_incoming_blend_and_exit_order():
    module, _ = web_flags_lua(WEB, "web")
    assert '["web/spawn/teleport_entrance"] = "web/combat/idle"' in module
    assert '["web/spawn/exit"] = true' not in module
    doc = parse_text(WEB)
    spawn = doc.find("subWebs").find("subWeb", "spawn")
    edges = spawn.find("node", "teleport_entrance").find("edges")
    timing = write(edges.find("edge").find("blendParms"))
    assert direct_spawn_exits(doc) == 2
    assert [e.find("toSubWeb").name for e in edges.children] == ["combat", "relaxed"]
    assert all(e.find("toState").name == "idle" and write(e.find("blendParms")) == timing for e in edges.children)
    assert direct_spawn_exits(doc) == 0


def test_spawn_router_cannot_loop_or_land_on_a_tree_for_another_model():
    cycle = WEB.replace('toState "idle"\n                        toSubWeb "combat"', 'toState "exit"')
    with pytest.raises(ValueError, match="cyclic"):
        direct_spawn_exits(parse_text(cycle))
    with pytest.raises(ValueError, match="playable exit"):
        web_flags_lua(cycle, "web")
    with pytest.raises(ValueError, match="model tree"):
        direct_spawn_exits(parse_text(WEB.replace("modelIndex 0", "modelIndex 1", 1)))
    with pytest.raises(ValueError, match="no blend tree"):
        direct_spawn_exits(parse_text(WEB.replace('alias { name "rest" }', "")))


def test_light_reaction_reuses_only_the_sibling_idle_exit_and_its_timing():
    doc = parse_text('''{ subWebs {
        subWeb "combat" { node "idle" { blendTrees { tree { anims { alias { name "stand" } } } } } }
        subWeb "reaction" { node "recover" { edges {
            edge {
                toState "idle"
                toSubWeb "combat"
                blendParms { destDuration 5 }
            }
            edge {
                toState "attack"
                toSubWeb "melee"
            }
        } } }
        subWeb "reaction_light" { node "recover" {
            props { customFlags AW_CF_PASSTHROUGH }
            blendTrees { }
            edges { }
        } }
    } }''')
    assert restore_light_exits(doc) == 1
    assert restore_light_exits(doc) == 0
    full, light = [doc.find("subWebs").find("subWeb", key).find("node").find("edges").all("edge")
                   for key in ("reaction", "reaction_light")]
    assert len(full) == 2 and len(light) == 1
    assert write(light[0]) == write(full[0])


def test_linear_blend_keeps_the_clip_range_and_closes_the_quote():
    tree = parse_text(r'''{
        blendEq "blendy( direction, anim[ 0, 1 ] )\"
        anims {
            alias { coordinate ( -90 ) }
            alias { coordinate ( 90 ) }
        }
    }''')
    assert normalize_linear_blend(tree)
    assert tree.value("blendEq") == '"blendy1( direction, anim[ 0, 1 ] )"'
    assert not normalize_linear_blend(tree)
    tree.find("blendEq").head[1] = '"blendy( direction, anim[ 0, 2 ] )"'
    with pytest.raises(ValueError, match="one coordinate"):
        normalize_linear_blend(tree)
