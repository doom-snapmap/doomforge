"""Decode source world-position assignments used by logic FX spawns."""

from struct import unpack

from mounts.doom_dark_ages.darkages.read import logicfx
from mounts.doom_dark_ages.darkages.read.fxdispatch import _class, _number, _pin, _string, color_pin


def _float(raw):
    return unpack("<f", raw)[0]


def _vec(raw, axes, default):
    return [_float(v) if (v := logicfx._field(raw, k)) else default for k in axes]


def _one(graph, node, pin):
    links = graph.incoming(node, pin)
    return links[0] if len(links) == 1 else (None, None)


def _variable(graph, node):
    return _number(graph.nodes[node], "model", "object", "variable", "id")


def _coordinate(graph, node, out):
    offset = 0.
    if node is not None and graph.kind(node) == _class("SubtractFloat") and out == 2:
        amount = _pin(graph.nodes[node], 1)
        if graph.incoming(node, 1) or len(amount) != 4:
            return
        offset = -_float(amount)
        node, out = _one(graph, node, 0)
    if node is None or graph.kind(node) != _class("NativeFunction") or out not in (3, 4, 5):
        return
    fn = logicfx._field(graph.nodes[node], "model", "object", "function")
    if _string(fn) != "Type/Expand/Vector3":
        return
    axis = "xyz"[out - 3]
    parent, pin = _one(graph, node, 6)
    if parent is None:
        return
    if graph.kind(parent) == _class("GetTagData"):
        tags = graph.tags(parent, pin)
        if len(tags) == 1:
            return {"tag": tags[0], "axis": axis, "offset": offset}
    elif graph.kind(parent) == _class("EntityGetPosition") and pin == 1:
        host, output = _one(graph, parent, 0)
        if host is not None and graph.kind(host) == _class("EntityGetHost") and output == 0:
            return {"axis": axis, "offset": offset}


def _decal(graph, node):
    if any(graph.incoming(node, pin) for pin in range(3, 19)):
        return
    row = graph.nodes[node]
    material = graph.refs.get(_pin(row, 9))
    if not material or material[0] != "material2":
        return
    result = {"material": material[1]}
    for pin, name, axes in ((3, "normal", "xyz"), (8, "size", "xy")):
        if raw := _pin(row, pin):
            result[name] = _vec(raw, axes, 0)
    for pin, name in ((4, "diffuse"), (5, "emissive"), (6, "specular")):
        if raw := _pin(row, pin):
            result[name] = dict(zip("rgba", color_pin(row, pin), strict=True))
    for pin, name in ((10, "angle"), (11, "opacity"), (12, "fade_distance"), (18, "clip_depth")):
        if raw := _pin(row, pin):
            result[name] = _float(raw)
    for pin, name in ((13, "lifetime_ms"), (14, "fade_out_ms"), (15, "fade_in_ms"), (16, "emissive_ms")):
        if raw := _pin(row, pin):
            result[name] = int.from_bytes(raw, "little", signed=True)
    return result


def tag_decal(graph, node):
    owner, port = _one(graph, node, 2)
    if owner is None or graph.kind(owner) != _class("GetTagData") or port < 3:
        return
    tags = graph.tags(owner, port)
    decal = _decal(graph, node)
    required = {"material", "normal", "size", "lifetime_ms", "clip_depth"}
    supported = required | {"fade_out_ms", "fade_in_ms", "emissive", "emissive_ms"}
    if len(tags) != 1 or not decal or not required <= decal.keys() <= supported or decal["size"][0] != decal["size"][1]:
        return
    return {"source_node": str(node), "decal": decal,
            "position": [{"tag": tags[0], "axis": axis, "offset": 0.0} for axis in "xyz"]}


def assigned_spawns(graph, assignment, trigger):
    """Follow a selected variable write and its ordered world spawns from this event only."""
    if graph.kind(assignment) != _class("VariableReference") or trigger != 0:
        return []
    vector, output = _one(graph, assignment, 2)
    if vector is None or graph.kind(vector) != _class("CreateVector3") or output != 3:
        return []
    position = [_coordinate(graph, *_one(graph, vector, i)) for i in range(3)]
    if not all(position):
        return []
    variable = _variable(graph, assignment)
    actions = []
    for seq, pin in graph.outgoing(assignment, 1):
        if graph.kind(seq) != _class("Sequence_v2") or pin != 0:
            continue
        for row in logicfx._rows(logicfx._field(graph.nodes[seq], "model", "object"), "outputs"):
            for node, port in graph.outgoing(seq, _number(row, "id")):
                if graph.kind(node) != _class("SpawnParticle_v2") or port != 64:
                    continue
                read, vpin = _one(graph, node, 0)
                if read is None or vpin != 3 or graph.kind(read) != _class("VariableReference") or _variable(graph, read) != variable:
                    continue
                source = graph.nodes[node]
                particle = graph.refs.get(_pin(source, 66))
                if not particle or particle[0] != "particle":
                    continue
                # These graph nodes spawn once in world space at the assigned position.
                if any(graph.incoming(node, p) for p in (2, 3, 4, 6, 7, 66, 68, 69, 70)):
                    continue
                fade = _pin(source, 68)
                action = {"source_node": str(node), "position": position, "particle": particle[1],
                          "color": color_pin(source, 69), "scale": _vec(_pin(source, 70), "xyz", 1.),
                          "fade_in": _number(fade, "fadeInDuration") / 1000.,
                          "fade_out": _number(fade, "fadeOutDuration") / 1000.}
                if velocity := _pin(source, 2):
                    action["velocity"] = _vec(velocity, "xyz", 0.)
                for end, inp in graph.outgoing(node, 65):
                    if inp == 0 and graph.kind(end) == _class("SpawnDecal"):
                        read, port = _one(graph, end, 2)
                        if (read is not None and port == 3 and graph.kind(read) == _class("VariableReference")
                                and _variable(graph, read) == variable and (decal := _decal(graph, end))):
                            action["decal"] = decal
                actions.append(action)
    return actions
