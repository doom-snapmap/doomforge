"""Keep source-selected FX operations and unsupported control flow in the build receipt."""

from mounts.doom_dark_ages.darkages.read import logicfx
from mounts.doom_dark_ages.darkages.read.fxdispatch import _case_ports, _class, _number, _pin

_SELECTORS = {_class(name) for name in ("Switch", "Sequence_v2", "_AIConditions", "Branch", "Anchor")}


def selected_nodes(graph, receiver, values, actions, flows, graph_name):
    known = {a["source_node"]: a for a in actions if a["graph"] == graph_name}
    dynamic = [f for f in flows if f["graph"] == graph_name]
    models = {a["node"]: a for f in dynamic for a in f.get("models", ())}
    for flow in dynamic:
        known.update((a["handle"], a) for a in flow["start"])
    chosen, unresolved, seen = {}, {}, set()

    def visit(node, pin):
        if (node, pin) in seen:
            return
        seen.add((node, pin))
        row = graph.nodes[node]
        obj = logicfx._field(row, "model", "object")
        kind = graph.kind(node)
        ident = str(node)
        edges = ()
        if kind == _class("Switch") and pin == 1:
            test = graph.incoming(node, 2)
            if len(test) == 1 and test[0][0] == receiver and test[0][1] in values:
                ports = _case_ports(obj, values[test[0][1]])
                edges = [edge for p in ports for edge in graph.outgoing(node, p)]
            else:
                unresolved[ident] = "switch input is not a bound event argument"
        elif kind == _class("Sequence_v2"):
            edges = [edge for out in logicfx._rows(obj, "outputs") for edge in graph.outgoing(node, _number(out, "id"))]
        elif kind == _class("SpawnParticle_v2") and pin == 64:
            static = graph.refs.get(_pin(row, 66))
            action = known.get(ident, {})
            name = action.get("particle") or (static[1] if static and static[0] == "particle" else None)
            chosen[ident] = {"node": ident, "operation": "particle", "particle": name,
                             **{k: action[k] for k in ("position", "tags", "guard", "delay") if k in action}}
            if not action:
                unresolved[ident] = "selected particle has no translated placement or lifecycle"
            edges = graph.outgoing(node, 65)
        elif kind == _class("SpawnDecal") and pin == 0:
            material = graph.refs.get(_pin(row, 9))
            chosen[ident] = {"node": ident, "operation": "decal", "material": material[1] if material else None}
            parent = graph.incoming(node, 0)
            if not known.get(ident, {}).get("decal") and not any(known.get(str(n), {}).get("decal") for n, _ in parent):
                unresolved[ident] = "selected decal has no translated placement"
            edges = graph.outgoing(node, 1)
        elif kind in (_class("_AIConditions"), _class("Branch")) and pin == 0 and dynamic:
            # Flow supplies the actual guards, including mutually exclusive alternatives.
            edges = [edge for p in ((3, 4) if kind == _class("_AIConditions") else (2, 3)) for edge in graph.outgoing(node, p)]
        elif ident in models:
            action = models[ident]
            chosen[ident] = {"operation": "model", **action}
            if "setter" not in action:
                edges = graph.outgoing(node, 1)
        elif kind in (_class("NativeFunction"), _class("RenderModelSetScale"), _class("ParticleSetSpawnSurface")) and pin == 0:
            if kind == _class("NativeFunction"):
                from mounts.doom_dark_ages.darkages.read.fxdispatch import _string
                unresolved[ident] = _string(logicfx._field(obj,"function"))
            else:
                unresolved[ident] = ("source render-model scale animation" if kind == _class("RenderModelSetScale")
                                     else "particle emission from a skinned surface")
            edges = graph.outgoing(node,1)
        elif kind == _class("TableAnimate_v2") and pin == 6:
            unresolved[ident] = "source render-parameter animation over a table"
        elif kind in (_class("Anchor"), _class("Log_v2"), _class("VariableReference"), _class("StopFX"),
                      _class("ListGet"), _class("RenderModelParticleSetScalar_v2"), _class("RenderModelParticleSetCurve_v2")) and pin == 0:
            edges = graph.outgoing(node, 1)
        elif kind == _class("RenderModelParticleBindTargetPos_v2") and pin == 64 and dynamic:
            edges = graph.outgoing(node, 65)
        elif kind == _class("For") and pin == 0 and dynamic:
            edges = [edge for port in (5,4) for edge in graph.outgoing(node,port)]
        elif kind == _class("Delay") and pin == 0:
            edges = graph.outgoing(node, 2)
        else:
            unresolved[ident] = f"untranslated source trigger {kind:08x} pin {pin}"
        for target, port in edges:
            visit(target, port)

    for dest, port in graph.outgoing(receiver, 5):
        visit(dest, port)
    for flow in dynamic:
        for omitted in flow["omitted"]:
            if any(str(n) == omitted["node"] for n, _ in seen):
                unresolved[omitted["node"]] = omitted["reason"]
    selectors_only = not unresolved and all(graph.kind(node) in _SELECTORS for node, _ in seen)
    return list(chosen.values()), [{"node": n, "reason": why} for n, why in unresolved.items()], selectors_only
