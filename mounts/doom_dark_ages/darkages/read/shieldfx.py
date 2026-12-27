"""Select the source shield's ordinary feedback for a confirmed player parry."""

from mounts.doom_dark_ages.darkages.read import logicfx
from mounts.doom_dark_ages.darkages.read.fxdispatch import Graph, _class, _number, _pin, color_pin
from mounts.doom_dark_ages.darkages.read.fxflow import _float, _integer, _vec


# The built-in code/game parameter table uses the ID's upper 29 bits for the output pin.
FIRST_PARRY = 0xf58e85d8 & ~7
PLAY_CIRCLE = 0x755af9c4 & ~7
EQUIPPED_WEAPON = 0xf85ee5db & ~7


def baseline(catalog, name, ident):
    g = Graph.read(catalog, name)
    receivers = [n for n, r in g.nodes.items() if g.kind(n) == _class("CustomEventReceive_v3")
                 and g.refs.get(logicfx._field(r, "model", "object", "event", "decl", "value")) == ("logicLibrary", "code/game")
                 and _number(r, "model", "object", "event", "id") == ident]
    if len(receivers) != 1:
        raise ValueError(f"Expected one equipment success receiver in {name}, found {len(receivers)}")
    receiver, = receivers
    result, flags, written = {}, {}, {}
    def link(n, pin):
        edges = g.incoming(n, pin)
        if len(edges) != 1:
            raise ValueError(f"Unresolved shield success input {name} {n}:{pin}")
        return edges[0]

    def visit(n, pin, elapsed, path):
        if n in path:
            raise ValueError(f"Cyclic shield success path in {name}")
        k, row = g.kind(n), g.nodes[n]
        obj = logicfx._field(row, "model", "object")
        if k == _class("Sequence_v2") and pin == 0:
            ports = [_number(v, "id") for v in logicfx._rows(obj, "outputs")]
        elif k == _class("Branch") and pin == 0:
            src, out = link(n, 1)
            if src == receiver and out in (FIRST_PARRY, PLAY_CIRCLE):
                yes = True
            elif g.kind(src) == _class("PlayerGetPerkActive"):
                yes = False
            elif g.kind(src) == _class("VariableInline"):
                yes = flags.get(src, bool(_integer(_pin(g.nodes[src], 0))))
            else:
                raise ValueError(f"Unresolved shield success condition {name} {src}:{out}")
            ports = [2 if yes else 3]
        elif k == _class("Switch") and pin == 1 and link(n, 2) == (receiver, EQUIPPED_WEAPON):
            ports = [0]  # No optional upgraded source weapon on the 2016 player.
        elif k == _class("SpawnParticle_v2") and pin == 64:
            _, particle = g.refs[_pin(row, 66)]
            tag, = g.tags(*link(n, 6))
            if "particle" in result:
                raise ValueError(f"Multiple particles on shield success in {name}")
            result.update(particle=particle, tag=tag, source_node=str(n))
            ports = [65]
        elif k == _class("ParticleSetSpawnSurface") and pin == 0:
            render, _ = link(n, 3)
            if (g.kind(render) != _class("EntityGetRenderModel") or g.kind(link(render, 0)[0]) != _class("EntityGetHost")
                    or link(n, 2) != (int(result["source_node"]), 67)):
                raise ValueError(f"Unresolved shield particle spawn surface in {name}")
            result["surface"] = "defender equipment"
            ports = [1]
        elif k == _class("VariableSetReference") and pin == 0:
            src, _ = link(n, 2)
            if g.kind(src) != _class("VariableInline"):
                raise ValueError(f"Unresolved shield cooldown in {name}")
            flags[src] = bool(_integer(_pin(row, 3)))
            if flags[src]:
                written[src] = elapsed
            elif src in written:
                result["cooldown"] = elapsed - written.pop(src)
            ports = [1]
        elif k == _class("SpawnLight_v2") and pin == 64:
            if g.tags(*link(n, 6)) != [result["tag"]]:
                raise ValueError(f"Parry light and particle use different anchors in {name}")
            result["light"] = {"source_node": str(n), "duration": _integer(_pin(row, 66)) / 1000.,
                               "fade_out": _number(_pin(row, 67), "fadeOutDuration") / 1000.,
                               "offset": _vec(_pin(row, 3), "xyz", 0.), "color": color_pin(row, 68),
                               "intensity": _float(_pin(row, 69)), "radius": _vec(_pin(row, 70), "xyz", 0.),
                               "falloff": _float(_pin(row, 71)), "material": g.refs[_pin(row, 78)][1]}
            ports = [65]
        elif k == _class("Delay") and pin == 0:
            elapsed += _integer(_pin(row, 1)) / 1000.
            ports = [2]
        elif k == _class("Log_v2") and pin == 0:
            ports = [1]
        elif k == _class("SlowMotion") and pin == 0:
            return  # The source's global time control is independent of its visual feedback.
        else:
            raise ValueError(f"Unresolved shield success node {name} {n} kind {k:08x} input {pin}")
        for port in ports:
            for to, inp in g.outgoing(n, port):
                visit(to, inp, elapsed, path | {n})

    for node, pin in g.outgoing(receiver, 5):
        visit(node, pin, 0., {receiver})
    if written or not {"particle", "surface", "light", "cooldown"} <= result.keys():
        raise ValueError(f"Incomplete shield feedback branch in {name}")
    return result
