from types import SimpleNamespace

from mounts.doom_eternal.eternal.read.audio.bank_groups import event_groups


def test_shared_routing_does_not_join_independent_events_but_voice_limits_do():
    objects = {
        1: {"kind": "actor_mixer", "node": {"parent": 0, "adv": {"max_instances": 0}, "ranged": {}}},
        2: {"node": {"parent": 1}}, 3: {"node": {"parent": 1}},
        4: {"actions": [6]}, 5: {"actions": [7]},
        6: {"target": 2, "is_bus": False}, 7: {"target": 3, "is_bus": False},
    }
    closure = SimpleNamespace(objects=objects, events={"actor": 4, "player": 5})
    members = {"a": {"actor", "player"}, "b": {"actor"}}
    assert event_groups(closure, members, {"player"}) == {("a", "b"): ["actor"], (): ["player"]}
    objects[1]["node"]["adv"]["max_instances"] = 2
    assert event_groups(closure, members, {"player"}) == {(): ["actor", "player"]}


def test_controls_on_a_container_or_an_exception_stay_with_its_playing_event():
    objects = {1: {"children": [2]}, 2: {}, 3: {"actions": [5]}, 4: {"actions": [6]},
               5: {"target": 2, "is_bus": False}, 6: {"target": 1, "is_bus": False}}
    closure = SimpleNamespace(objects=objects, events={"play": 3, "stop": 4})
    members = {"a": {"play"}, "b": {"stop"}}
    assert event_groups(closure, members, set()) == {("a", "b"): ["play", "stop"]}
    objects[6] = {"target": 0, "is_bus": False, "except": [(2, 0)]}
    assert event_groups(closure, members, set()) == {("a", "b"): ["play", "stop"]}
