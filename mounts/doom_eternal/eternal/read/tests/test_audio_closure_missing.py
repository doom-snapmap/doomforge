"""An object the install's sfx.pck lacks is a missing input, never a refusal (R-GT1: a demon's sound graph named object
1038390100, absent from sfx.pck, and the reader raised): the closure lists it, leaves it out where it was named, and
keeps the rest of the event."""

from __future__ import annotations

import json
from types import SimpleNamespace

from mounts.sdk.doom2016.sound.fnv import fnv1_32
from mounts.doom_eternal.eternal.read.audio import closure as CL


def _banks(objects):
    rows = [SimpleNamespace(object_id=i, object_type=t, body=json.dumps(o).encode()) for i, (t, o) in objects.items()]
    return SimpleNamespace(banks=[SimpleNamespace(objects=rows)])


def test_a_missing_child_target_and_parent_are_left_out_and_listed(monkeypatch):
    ev = fnv1_32("play_thing")
    objects = {
        ev: (4, {"actions": [10, 11, 12]}),
        10: (3, {"target": 20, "is_bus": False}),           # plays a container
        11: (3, {"target": 999, "is_bus": False}),          # targets an object no bank holds
        12: (3, {"target": 30, "is_bus": False}),           # a sound whose parent no bank holds
        20: (5, {"node": {"parent": 0}, "children": [21, 888]}),
        21: (2, {"node": {"parent": 20}}),
        30: (2, {"node": {"parent": 777}}),
    }
    monkeypatch.setattr(CL.G, "parse_embedded_hirc_v135", lambda pck: _banks(objects))
    monkeypatch.setattr(CL.H, "parse", lambda t, body: json.loads(body))
    c = CL.build_closure(b"", ["play_thing"])
    assert c.events == {"play_thing": ev}
    assert c.objects[ev]["actions"] == [10, 12]                    # the action on a missing target is left out
    assert c.objects[20]["children"] == [21]                       # the missing child is left out
    assert c.objects[30]["node"]["parent"] == 0 and 30 in c.roots  # an orphan is a root
    assert {(i, how) for i, _by, how in c.missing_objects} == {(999, "target"), (888, "child"), (777, "parent")}
