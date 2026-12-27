import numpy as np
import pytest

from mounts.cod_waw.codwaw import fire_cycle
from mounts.cod_waw.codwaw.read.xanim import Track, XAnim
from mounts.cod_waw.codwaw.weapon_models import _edge
from mounts.sdk.doom2016.weapon import hands


@pytest.mark.parametrize("interval", [.048, .038])
def test_cycle_poses_notes_and_native_interval(interval):
    pos = np.array([(0,0,0), (3,1,1), (6,2,2), (9,3,3), (0,0,0)])
    track = Track(tuple(range(5)), pos)
    pose = XAnim(5, 30, False, 1, {}, {"tag": track}, (("fire", 1),), None)
    cycle, events, rate = fire_cycle.repeat_action(pose, interval, 6)
    assert cycle.frame_count == 24 and cycle.fps == 30 and cycle.loop
    assert events == (2, 6, 10, 14, 18, 22)
    assert cycle.notes == tuple(("fire", 1 + 4*i) for i in range(6))
    assert 4 / (rate * cycle.fps) == pytest.approx(interval)
    assert cycle.frame_count / (rate * cycle.fps) == pytest.approx(6 * interval)
    assert np.allclose(cycle.translations["tag"].values, np.tile(pos[:-1], (6, 1)))


def test_held_graph_uses_right_weapon_and_interrupts():
    carrier = hands.HandsTreeSpec(0, "anim0", (hands.HandsAliasSpec("idle_hands", "WRAP_REPEAT"),))
    idle = hands.HandsNodeSpec("idle", (carrier,), (_edge("shoot"),))
    aliases = [hands.HandsAliasSpec(name, "WRAP_REPEAT", 2.75) for name in ("hip", "ads")]
    base_nodes = [idle, hands.HandsNodeSpec("shootstate"), hands.HandsNodeSpec("shootstate_into")]
    grips = [hands.HandsAliasSpec(name, "WRAP_REPEAT", 2.75) for name in ("hands", "hands_ads")]
    nodes = fire_cycle.append_states(base_nodes, aliases, grips, _edge)
    graph = {n.name: n for n in nodes}
    assert len(nodes) == len(graph)
    assert graph["idle"].edges[-1].to_state == "shootstate_into"
    assert graph["shootstate_into"].edges[0].blend_parms["sourceDuration"] == 32767
    for name in ("shootstate", "shootstate_into"):
        hand, gun = graph[name].trees
        assert hand.blend_eq == gun.blend_eq and hand.anims == tuple(grips) and gun.model_index == 1
        assert gun.blend_eq == "Lerp(anim0,anim1,zoomPCT)"
        assert gun.anims == tuple(aliases)
        assert {"reloadfromempty", "shootstate_recovery", "bringdown", "melee_into"} <= {e.to_state for e in graph[name].edges}
