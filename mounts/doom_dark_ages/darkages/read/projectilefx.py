"""Read launch and impact actions by following a projectile's mounted logic graph."""

from farmhash import Fingerprint64

from . import logicfx
from .fxdispatch import Graph, _class, _number, _pin, _string, color_pin
from .fxflow import _float, _integer, _vec
from .presentation import edit, items, leaves, value

# Built-in code/game events on Dark Ages 26773411, with the useAltExplosion output pin.
DID_EXPLODE, ON_STICK, ALT = 0xdf2c7cbb, 0x599d1372, 0xa2ceae93 & ~7


_OPERATIONS = { _class(k): k for k in ("MaterialRemap", "UpdateFX", "EasingAnimate", "RenderModelSetRenderParm",
                                        "RenderModelParticleSetProperties", "PlayerAdvancedScreenShake") }


def sticks_on_contact(actor):
    return any(actor.scalar(key, default="false") == "true" for key in ("stickOnImpact", "stickToEverything"))


def actions(catalog, graph_name, entry, *, actor=None):
    graph = Graph.read(catalog, graph_name)
    source = logicfx._edit(catalog, catalog.find("logicFX", graph_name))
    settings = value(entry.get(graph_name.replace("/", "_"))) if entry.get(graph_name.replace("/", "_")) else {}
    variables = {_number(r, "id"): (_string(logicfx._field(r, "name")).replace(" ", "_"),
                                    logicfx._field(r, "model", "object", "value")) for r in logicfx._rows(source, "variables")}
    result, omitted, seen, updates = [], [], set(), []

    def variable(node, port):
        edges = graph.incoming(node, port)
        if len(edges) == 1:
            src, out = edges[0]
            if graph.kind(src) == _class("VariableReference") and out == 3:
                return variables[_number(graph.nodes[src], "model", "object", "variable", "id")]
        return None, _pin(graph.nodes[node], port)

    def decoded(node, port, mode):
        name, raw = variable(node, port)
        val = settings.get(name)
        edges = graph.incoming(node, port)
        if not name and edges and mode == "scale":
            vector, out = edges[0]
            if graph.kind(vector) == _class("CreateVector3") and out == 3:
                return [decoded(vector, i, "float") for i in range(3)]
        if mode in ("particle", "material"):
            pair = graph.refs.get(raw)
            return val if val is not None else pair[1] if pair else None
        if mode == "bool":
            return val == "true" if val is not None else bool(int.from_bytes(raw, "little"))
        if mode == "ms":
            return int(val) if val is not None else _integer(raw)
        if mode == "float":
            return float(val) if val is not None else _float(raw)
        axes = {"scale":"xyz", "offset":"xyz", "angles":("pitch","yaw","roll"), "color":"rgba"}[mode]
        default = float(mode == "scale")
        if isinstance(val, dict):
            return [float(val.get(k, 1 if mode == "color" and k == "a" else default)) for k in axes]
        if val is not None:
            return [float(val)] * len(axes)
        if mode == "color" and not name:
            return color_pin(graph.nodes[node], port)
        if mode == "color":
            return [_float(logicfx._field(raw, k), float(k == "a")) for k in axes]
        return _vec(raw, axes, default)

    def linked(node, port, kind, output):
        edges = graph.incoming(node, port)
        if len(edges) == 1 and edges[0][1] == output and graph.kind(edges[0][0]) == _class(kind):
            return edges[0][0]

    def ramp(node, port, clock, output):
        remap = linked(node, port, "RemapFloat", 5)
        if remap is None or graph.incoming(remap, 0) != [(clock, output)]:
            return None
        if any(graph.incoming(remap, p) and not variable(remap, p)[0] for p in range(1, 5)):
            return None
        low, high, start, end = (decoded(remap, p, "float") for p in range(1, 5))
        if high <= low:
            return None
        return {"input": [low, high], "output": [start, end]}

    def visit(node, pin, phase):
        if (node, pin, phase) in seen:
            return
        seen.add((node, pin, phase))
        row = graph.nodes[node]
        kind = graph.kind(node)
        ports = []
        if kind == _class("Sequence_v2") and pin == 0:
            ports = [_number(o, "id") for o in logicfx._rows(logicfx._field(row, "model", "object"), "outputs")]
        elif kind == _class("StopFX") and pin == 0:
            ports = [1]
        elif kind == _class("UpdateFX") and pin == 0:
            ports = [2]
            if not graph.outgoing(node, 2):
                owner = linked(node, 1, "SpawnParticle_v2", 67)
                updates.append((owner, {"node": node, "status": "no update callback connected"}))
        elif kind == _class("EasingAnimate") and pin == 5:
            ports = [2]
            if graph.outgoing(node, 4):
                omitted.append({"node": node, "phase": phase, "reason": "end-of-easing callback"})
        elif kind == _class("Log_v2") and pin == 0:
            ports = [1]
        elif kind == _class("RenderModelParticleSetScalar_v2") and pin == 0:
            clock = linked(node, 2, "UpdateFX", 3)
            owner = linked(clock, 1, "SpawnParticle_v2", 67) if clock is not None else None
            obj = logicfx._field(row, "model", "object")
            for index, label in enumerate(logicfx._rows(obj, "scalars"), 3):
                curve = ramp(node, index, clock, 4)
                if owner is not None and curve:
                    updates.append((owner, {"node": node, "scalar": _string(label), "clock": "emitter_ms", **curve}))
                else:
                    omitted.append({"node": node, "phase": phase, "reason": "unresolved emitter scalar update"})
            ports = [1]
        elif kind == _class("RenderModelParticleSetProperties") and pin == 0:
            clock = linked(node, 0, "EasingAnimate", 2)
            owner = linked(node, 2, "SpawnParticle_v2", 67)
            obj = logicfx._field(row, "model", "object")
            for index, prop in enumerate(logicfx._rows(obj, "properties"), 3):
                curve = ramp(node, index, clock, 3)
                ease = logicfx._field(graph.nodes[clock], "model", "object", "easing") if clock is not None else None
                if (owner is not None and clock is not None and curve and int.from_bytes(prop, "little") == Fingerprint64(b"SCALE")
                        and (not ease or int.from_bytes(ease, "little") == Fingerprint64(b"EASE_NONE"))
                        and graph.incoming(clock, 5) == [(owner, 65)]):
                    ms = decoded(clock, 1, "ms") if graph.incoming(clock, 1) or _pin(graph.nodes[clock], 1) else 1000
                    updates.append((owner, {"node": node, "property": "SCALE", "clock": "emitter_fraction",
                                            "duration_ms": ms, **curve}))
                else:
                    omitted.append({"node": node, "phase": phase, "reason": "unresolved particle property update"})
            ports = [1]
        elif kind == _class("PlayerAdvancedScreenShake") and pin == 6:
            obj = logicfx._field(row, "model", "object")
            profile = graph.refs.get(logicfx._field(obj, "advancedScreenShakeDecl"))
            get_player = linked(node, 3, "NativeFunction", 2)
            function = (logicfx._field(graph.nodes[get_player], "model", "object", "function")
                        if get_player is not None else b"")
            local = (function and _string(function) == "Entity/Get Player"
                     and not any(b == get_player for _, _, b, _ in graph.links)
                     and not logicfx._rows(graph.nodes[get_player], "pins"))
            strength = decoded(node, 5, "float") if graph.incoming(node, 5) or _pin(row, 5) else 1.
            action = {"node": node, "phase": phase, "profile": profile[1] if profile else None,
                      "strength": strength, "causer": "local player" if local else "unresolved"}
            supported = (profile and profile[0] == "advancedScreenViewShake" and local and strength == 1
                         and not any(graph.incoming(node, p) or _pin(row, p) for p in (4, 10))
                         and all(k == Fingerprint64(b"advancedScreenShakeDecl") for _, k, _ in logicfx._members(obj))
                         and (not graph.incoming(node, 5) or variable(node, 5)[0]))
            if supported:
                result.append({"node": node, "phase": phase, "shake": action})
            else:
                omitted.append({**action, "kind": "PlayerAdvancedScreenShake",
                                "reason": "shake requires a different recipient, origin, strength or time policy"})
            if graph.outgoing(node, 2):
                omitted.append({"node": node, "phase": phase, "reason": "end-of-shake callback"})
            ports = [7]
        elif kind == _class("Branch") and pin == 0:
            cond = graph.incoming(node, 1)
            if variable(node, 1)[0]:
                ports = [2 if decoded(node, 1, "bool") else 3]
            elif len(cond) == 1 and cond[0][1] == ALT and phase == "impact":
                ports = [3]
                for dest, dp in graph.outgoing(node, 2):
                    visit(dest, dp, "alternate impact")
            else:
                reason = ("stick reads the alternate flag from a different explosion event" if phase == "stick"
                          and len(cond) == 1 and cond[0][1] == ALT else "unresolved condition")
                omitted.append({"node": node, "phase": phase, "reason": reason})
        elif kind == _class("SpawnParticle_v2") and pin == 64:
            particle = decoded(node, 66, "particle")
            if particle and particle != "NULL":
                action = {"node":node, "phase":phase, "variable":variable(node, 66)[0], "particle": particle,
                          "color":decoded(node,69,"color"), "scale":decoded(node,70,"scale"),
                          "offset":decoded(node,3,"offset"), "rotation":decoded(node,4,"angles")}
                fade = graph.incoming(node, 68)
                if len(fade) == 1 and graph.kind(fade[0][0]) == _class("CreateFadeOptions"):
                    action["fade_in"] = decoded(fade[0][0], 1, "ms") / 1000
                    action["fade_out"] = decoded(fade[0][0], 3, "ms") / 1000
                result.append(action)
            ports = [65]
        elif kind == _class("SpawnLight_v2") and pin == 64:
            # The model transform node converts the supplied local offset into this host's frame.
            offs = graph.incoming(node, 3)
            offsets = [decoded(offs[0][0], p, "offset") for a, _, b, p in graph.links if offs and b == offs[0][0]
                       and variable(b, p)[0]]
            result.append({"node":node, "phase":phase, "light":{"material":decoded(node,78,"material"),
                           "color":decoded(node,68,"color"), "intensity":decoded(node,69,"float"),
                           "radius":decoded(node,70,"scale"), "falloff":decoded(node,71,"float"),
                           "offset":offsets[0] if len(offsets)==1 else decoded(node,3,"offset")}})
            ports = [65]
        elif kind == _class("MaterialRemap") and pin == 0:
            obj = logicfx._field(row, "model", "object")
            targets = [graph.refs.get(raw) for raw in logicfx._rows(obj, "remapSources")]
            material = graph.refs.get(_pin(row, 3))
            if material and material[0] == "material2" and all(t and t[0] == "material2" for t in targets):
                result.append({"node":node, "phase":phase, "remap":{t[1]:material[1] for t in targets}})
            ports = [1]
        elif kind == _class("RenderModelSetRenderParm") and pin == 0:
            parms = {}
            for i, field in enumerate(logicfx._rows(logicfx._field(row, "model", "object"), "renderParms"), 3):
                ref = graph.refs.get(logicfx._field(field, "decl"))
                if not ref or ref[0] != "renderParm" or graph.incoming(node, i):
                    continue
                raw = _pin(row, i)
                if len(raw) == 1:
                    parms[ref[1]] = bool(raw[0])
                elif len(raw) == 4:
                    parms[ref[1]] = _float(raw)
                elif not logicfx._field(field, "type"):
                    parms[ref[1]] = color_pin(row, i)
            result.append({"node":node, "phase":phase, "render_parms":parms})
            ports = [1]
        else:
            omitted.append({"node":node, "phase":phase, "kind":_OPERATIONS.get(kind, f"{kind:08x}"), "pin":pin,
                            "reason":"source operation beyond launch and impact placement"})
        for port in ports:
            for target, dest in graph.outgoing(node, port):
                visit(target, dest, phase)

    for n, row in graph.nodes.items():
        if graph.kind(n) == _class("Begin"):
            phase, pin = "travel", 0
        elif graph.kind(n) == _class("CustomEventReceive_v3"):
            event = logicfx._field(row, "model", "object", "event")
            if graph.refs.get(logicfx._field(event, "decl", "value")) != ("logicLibrary", "code/game"):
                continue
            phase = {DID_EXPLODE:"impact", ON_STICK:"stick"}.get(_number(event, "id"))
            if not phase:
                continue
            if phase == "stick" and actor is not None and not sticks_on_contact(actor) and graph.outgoing(n, 5):
                result.append({"node": n, "phase": phase, "inactive": "source projectile does not stick on contact"})
                continue
            pin = 5
        else:
            continue
        for dest, dp in graph.outgoing(n, pin):
            visit(dest, dp, phase)
    for action in result:
        if "particle" not in action:
            continue
        for owner, change in updates:
            if action["node"] != owner:
                continue
            if "scalar" in change:
                particle = edit(catalog, "particle", action["particle"])
                consumers = [".".join(path[:-1]) for path, val in leaves(particle)
                             if path[-1] == "scalarName" and val == change["scalar"]]
                change = {**change, "consumers": consumers}
                if consumers:
                    omitted.append({"node": change["node"], "phase": action["phase"], "consumers": consumers,
                                    "reason": "named source scalar requires an absolute emitter-time stage modifier"})
                elif any(inst.scalar("type") != '"PARTICLE_STAGE_EMBEDDED"' for inst in items(particle.get("instances"))):
                    omitted.append({"node": change["node"], "phase": action["phase"],
                                    "reason": "cannot resolve named scalar readers inside external particle stages"})
                else:
                    change["status"] = "no source stages consume this scalar"
            action.setdefault("updates", []).append(change)
    return result, omitted
