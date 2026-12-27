"""The behavior selects an actor-specific subset of a shared FSM graph."""

import pytest

from mounts.doom_eternal.eternal.rules.brain import fsm_lua, pack


GRAPH = """
{
  edit = {
    layersConfigs = {
      num = 1;
      item[0] = {
        name = "ranged";
        layersMask = "common ranged";
      }
    }
    subGraphs = {
      num = 2;
      item[0] = {
        object = {
          name = "main";
          layersMask = "common";
          nodes = {
            num = 3;
            item[0] = {
              object = {
                name = "gate";
                isDefault = true;
              }
            }
            item[1] = {
              object = {
                name = "swipe";
                layersMask = "melee";
              }
            }
            item[2] = {
              object = {
                name = "shoot";
                layersMask = "ranged";
              }
            }
          }
        }
      }
      item[1] = {
        object = {
          name = "other";
          layersMask = "melee";
        }
      }
    }
    links = {
      num = 3;
      item[0] = {
        object = {
          name = "a";
          startNode = "gate";
          endNode = "swipe";
        }
      }
      item[1] = {
        object = {
          name = "b";
          startNode = "gate";
          endNode = "shoot";
          layersMask = "melee";
        }
      }
      item[2] = {
        object = {
          name = "c";
          startNode = "gate";
          endNode = "shoot";
          layersMask = "common melee";
        }
      }
    }
  }
}
"""


def test_actor_preset_keeps_source_indices_and_compacts_outgoing_links():
    _, full = fsm_lua.convert(GRAPH)
    assert (full["fsms"], full["states"], full["links"]) == (2, 3, 3)
    lua, report = fsm_lua.convert(GRAPH, runtime=True, layer_config="ranged")
    assert report["excluded_fsms"] == ["other"]
    assert report["excluded_states"] == ["swipe"]
    assert report["excluded_links"] == [0, 1]
    assert "swipe" not in lua and "links = { 1 }" in lua
    assert 'index = 2, name = "shoot"' in lua and 'index = 2, decl_class' in lua


def test_link_without_condition_keeps_its_slot_without_dispatching_nil():
    source = GRAPH.replace('item[2] = {\n        object = {',
                           'item[2] = {\n        className = "idAIFSMGraphTransition";\n        object = {')
    lua, report = fsm_lua.convert(source, runtime=True, layer_config="ranged")
    assert report["links"] == 1
    assert 'unbound = true' in lua and 'disabled = true' in lua
    bound = source.replace('endNode = "shoot";', 'endNode = "shoot";\n        transitionType = {\n'
                           '          className = "Shared_DefaultUse";\n        }')
    lua, _ = fsm_lua.convert(bound, runtime=True, layer_config="ranged")
    assert 'unbound = true' not in lua


def test_bad_preset_and_missing_active_endpoint_still_fail():
    with pytest.raises(fsm_lua.FsmSetError, match="preset"):
        fsm_lua.convert(GRAPH, layer_config="unknown")
    with pytest.raises(fsm_lua.FsmSetError, match="unknown state"):
        fsm_lua.convert(GRAPH.replace('endNode = "shoot"', 'endNode = "missing"'), layer_config="ranged")


def test_preset_read_from_inherited_behavior(tmp_path):
    from mounts.doom_eternal.eternal.source import actor_preset

    base = tmp_path / "aibehavior"
    base.mkdir()
    (base / "base.decl").write_text('{ edit = { aiFSMManagerDeclLayersConfig = "ranged"; } }')
    (base / "child.decl").write_text('{ inherit = "base"; edit = {} }')
    brain = {"sources": [{"output": "combat", "behavior": "actor"},
                         {"output": "actor", "candidates": ["aibehavior/child.decl"]}]}
    assert pack._layer_config([tmp_path], brain, "combat") == "ranged"
    assert actor_preset(brain, brain["sources"][0], lambda t, n: (tmp_path / t / (n + ".decl")).read_text()) == "ranged"
