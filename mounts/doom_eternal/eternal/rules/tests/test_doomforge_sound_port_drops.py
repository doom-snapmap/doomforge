"""The sound port never refuses a bank for what it cannot write: an unported node kind is dropped with its subtree,
an action it cannot port is dropped from its event, and a Seek's exceptions are dropped from the Seek. Each says so
in the residuals."""
import struct
from types import SimpleNamespace

import pytest

from mounts.doom_eternal.eternal.rules import sound


def _port(objects):
    return sound.Port("droptest", "owner", SimpleNamespace(objects=objects, events={}), set(), set())


def test_layer_without_curves_is_a_playable_container(monkeypatch):
    port = _port({51: dict(kind="sound"), 52: dict(kind="sound")})
    monkeypatch.setattr(port, "node", lambda _: object())
    monkeypatch.setattr(sound.h, "serialize_node", lambda _: b"node")
    layer = dict(kind="layer", id=50, children=[52, 51], layers=[], continuous_validation=0)
    typ, node = port.translate(layer)
    assert typ == 9
    assert node.children == (port.new_id("node", 52), port.new_id("node", 51))
    assert sound.h.serialize_plain_layer(node) == (
        struct.pack("<I", node.object_id) + b"node" + struct.pack("<4I", 2, *node.children, 0))
    for update in (dict(layers=[{"rtpcs": [1]}]), dict(continuous_validation=1)):
        with pytest.raises(ValueError, match="unsupported crossfade"):
            port.translate({**layer, **update})


def _action(aid, target, action_type, tail=b""):
    return dict(id=aid, target=target, action_type=action_type, props={}, ranged={}, fade_curve=4, specific_bits=0,
                unparsed_tail=tail, **{"except": []})


def test_an_unported_kind_is_dropped_with_its_subtree():
    objects = {
        10: dict(kind="actor_mixer", children=[11, 12]),
        11: dict(kind="unported", children=[13]),
        12: dict(kind="sound", children=[]),
        13: dict(kind="sound", children=[]),
    }
    port = _port(objects)
    port.drop(11, "a node of a kind the port does not write")
    assert port.dropped == {11, 13}
    assert not port.kept(11) and not port.kept(13) and port.kept(12)
    kids = port.children(objects[10])
    assert kids == (port.new_id("node", 12),)
    assert any(r["where"] == "node 11" for r in port.residuals)


def test_an_action_on_a_dropped_or_absent_target_is_dropped_not_refused():
    objects = {12: dict(kind="sound", children=[]), 13: dict(kind="sound", children=[])}
    port = _port(objects)
    port.dropped.add(13)
    assert port.action(_action(100, 99, 0x0403)) is None
    assert port.action(_action(101, 13, 0x0403)) is None
    assert port.action(_action(102, 12, 0x0403)) is not None
    whats = [r["what"] for r in port.residuals]
    assert any("outside the sounds" in w for w in whats) and any("a node the port dropped" in w for w in whats)


def test_an_action_type_without_a_v113_form_is_dropped():
    port = _port({12: dict(kind="sound", children=[])})
    assert port.action(_action(100, 12, 0x0203)) is None
    assert any("0x203" in r["what"] for r in port.residuals)


def test_a_seek_with_exceptions_keeps_the_seek_and_drops_the_exceptions():
    port = _port({12: dict(kind="sound", children=[])})
    tail = bytes([0]) + struct.pack("<III", 0, 0, 0) + bytes([1]) + bytes([1]) + struct.pack("<IB", 12, 0)
    a = port.action(_action(100, 12, 0x1E03, tail))
    assert a is not None and a.exceptions == ()
    assert any("Seek exceptions" in r["what"] for r in port.residuals)
