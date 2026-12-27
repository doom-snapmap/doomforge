"""An automatic pose is selected by a behavior and a set of animation web nodes."""
from types import SimpleNamespace

import pytest

from mounts.sdk.core.decl.decltext import parse
from mounts.sdk.doom2016.anim.anim_tracks import rebuild, sample
from mounts.sdk.doom2016.model.rig2016 import qmul
from mounts.doom_eternal.eternal.rules.animation.automatic_pose import _apply, _constant, bake
from mounts.doom_eternal.eternal.rules.animation.tests.legrig_fixtures import empty_clip, quat


def test_layer_left_multiplies_local_rotations_and_keeps_root_motion():
    n = 18
    clip = rebuild(empty_clip(n, (9,)), {4: [quat((0, 1, 0), 3 * i) for i in range(n)]},
                   {0: [(i, 0, 0) for i in range(n)], 4: [(0, 1, 2)] * n})
    turn = quat((1, 0, 0), 16)
    cooked = _apply(clip, ({4: turn}, {4: (0.4, 0, -1)}))
    for (r, t), (base_r, base_t) in zip(sample(cooked), sample(clip), strict=True):
        assert r[4] == pytest.approx(qmul(turn, base_r[4]), abs=1e-4)
        assert t[0] == base_t[0]
        assert t[4] == pytest.approx((0.4, 1, 1))
    with pytest.raises(ValueError, match="affected channels"):
        _apply(clip, ({5: turn}, {}))
    with pytest.raises(ValueError, match="constant additive"):
        _constant(clip)


def test_a_shared_clip_must_not_affect_an_unselected_node():
    class Table(dict):
        need = dict.__getitem__

    behavior = parse('''{ edit = { additiveAnimInfos = { item[0] = {
        anim = "overlay"; key = "lower"; loopForever = true; wrapMode = "WRAP_REPEAT"; } }
        animation = { automaticAdditiveAnimations = { item[0] = { additiveAnimKey = "lower";
        nodes = { item[0] = { webPath = "web/combat/run"; } } } } } } }''')
    node = """node "run" {
      props {
        customFlags AW_CF_AUTO_ADDITIVE_ANIMS
      }
      blendTrees {
        tree {
          anims {
            alias {
              name "gait"
            }
          }
        }
      }
    }
"""
    docs = {"md6def": '{\naliases {\nalias {\nname "overlay"\nanim "layer"\n}\n}\n}',
            "animweb": '{\nsubWebs {\nsubWeb "combat" {\n' + node + '}\n}\n}'}
    src = SimpleNamespace(tree=lambda *_: behavior, text=lambda k, _: docs[k])
    table = Table(automatic_pose={"behavior": "b", "key": "lower"}, primary_md6def="model", animweb="web")
    files = {"gait": SimpleNamespace(body=empty_clip(12)), "layer": SimpleNamespace(body=empty_clip(3, additive=True))}
    assert bake(src, table, files.__getitem__)["clips"] == ["gait"]
    docs["animweb"] = docs["animweb"].replace(node, node + node.replace('"run"', '"walk"'))
    with pytest.raises(ValueError, match="dedicated clips"):
        bake(src, table, files.__getitem__)
