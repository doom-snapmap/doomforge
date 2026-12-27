"""An actor's shared animation web and twitch table have typed targets."""

import json

import pytest

from mounts.sdk.core.decl.decltext import parse
from mounts.doom_eternal.eternal.rules.animation.animweb import actor_web
from mounts.doom_eternal.eternal.rules.chassis.names import read


WEB = """{
    props {
        modelInfos {
            "md6def/other.md6" ""
        }
    }
    subWebs {
        subWeb "other" {
            node "sibling_only" {
            }
        }
        subWeb "combat" {
            node "idle" {
                edges {
                    edge {
                        toSubWeb "combat"
                    }
                }
            }
        }
    }
}
"""
SCOPE = {"source_model": "md6def/other.md6", "exclude_subwebs": ["other"]}


def test_select_only_isolated_sibling():
    result = actor_web(WEB, "md6def/actor.md6", SCOPE)
    assert '"md6def/actor.md6" ""' in result and 'subWeb "combat"' in result
    assert "other" not in result and "sibling_only" not in result
    with pytest.raises(ValueError, match="would break"):
        actor_web(WEB.replace('toSubWeb "combat"', 'toSubWeb "other"'), "md6def/actor.md6", SCOPE)
    with pytest.raises(ValueError, match="exact single"):
        actor_web(WEB.replace("other.md6", "unknown.md6"), "md6def/actor.md6", SCOPE)


def test_twitch_target_uses_animation_output_stem(tmp_path):
    layer = tmp_path / "animation.json"
    layer.write_text(json.dumps({"decl_stem": "target", "twitch_pain": "twitchpain/twitchpain/source"}))
    recipe = {"entity": {"entitydef": "ai/actor"}, "animlayer_table": str(layer)}
    trees = {"entitydef": parse('{ edit = { aiEditable = { behaviors = { decl = "behavior"; } '
                               'death = { declTwitchPain = "twitchpain/source"; } } } }'),
             "aibehavior": parse("{ edit = {} }")}
    names = read("actor", recipe, lambda kind, name: trees.get(kind), "ai/example")
    assert names.twitch == "target"
    assert names.extra["source_twitch"] == "source"
