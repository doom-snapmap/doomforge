"""Resolve statically selected event branches and source-attached particle instances."""

from dataclasses import dataclass
import struct
from farmhash import Fingerprint64

from mounts.doom_dark_ages.darkages.read import logicfx
from mounts.doom_dark_ages.darkages.read.decls import decl_hash


def _identity(name):
    value = 0
    for char in name.encode():
        value = (31 * value + char) & 0xffffffff
    return value


def _class(name):
    return _identity("idLogicNodeModel" + name)


NOTIFY = ("code/game", _identity("ae_notifyLogic"))


def _case_ports(obj, value):
    for case in logicfx._rows(obj, "cases"):
        raw = logicfx._field(case, "value", "object", "value")
        kind = _number(case, "value", "className")
        if kind == _identity("idLogicVariableModelString"):
            match = _string(raw)
        elif kind == _identity("idLogicVariableModelEnumerationValue"):
            match = _number(raw, "valueId", "value")
        else:
            continue
        if match == value:
            yield ((_number(case, "id") << 2) | 3) & 0xffffffff


def _number(raw, *path):
    return int.from_bytes(logicfx._field(raw, *path), "little")


def _string(raw):
    if len(raw) < 5 or int.from_bytes(raw[:4], "little") != len(raw)-5 or raw[-1]:
        raise ValueError("Invalid text in logic FX")
    return raw[4:-1].decode()


def _pin(node, number):
    return next((logicfx._field(p, "variableModel", "object", "value") for p in logicfx._rows(node, "pins")
                 if _number(p, "id") == number), b"")


def set_fade_out(action, pin):
    action["fade_out"] = _number(pin, "fadeOutDuration") / 1000.
    easing = logicfx._field(pin, "fadeOutEasing")
    action.pop("fade_out_easing", None)
    if not easing:
        return
    key = int.from_bytes(easing, "little")
    if key == Fingerprint64(b"EASE_OUT_QUAD"):
        action["fade_out_easing"] = "EASE_OUT_QUAD"
    elif key != Fingerprint64(b"EASE_NONE"):
        action["fade_out_easing"] = f"0x{key:016x}"


def color_pin(node, number, default=(1., 1., 1., 1.)):
    pin = next((p for p in logicfx._rows(node, "pins") if _number(p, "id") == number), None)
    if pin is None:
        return list(default)
    value = logicfx._field(pin, "variableModel", "object", "value")
    # A serialized idLogicVariableModelColor initializes to opaque black before its authored channels are read.
    return [struct.unpack("<f", channel)[0] if (channel := logicfx._field(value, k)) else float(k == "a")
            for k in "rgba"]


@dataclass
class Graph:
    nodes: dict
    links: list
    refs: dict

    @classmethod
    def read(cls, catalog, name, *, kind="logicFX"):
        asset = catalog.find(kind, name)
        if asset is None:
            raise ValueError(f"Missing {kind} graph {name}")
        raw = logicfx._field(logicfx._edit(catalog, asset), "mainGraph", "object")
        nodes = {_number(row, "id"): row for row in logicfx._rows(raw, "nodes")}
        links = [tuple(_number(row, field) for field in ("fromNodeId", "fromPinId", "toNodeId", "toPinId"))
                 for row in logicfx._rows(raw, "links")]
        refs = {decl_hash(d.asset_type, d.name).to_bytes(8, "little"): (d.asset_type, d.name)
                for d in asset.archive.dependencies_for(asset.entry)}
        return cls(nodes, links, refs)

    def incoming(self, node, pin):
        return [(a, ap) for a, ap, b, bp in self.links if b == node and bp == pin]

    def outgoing(self, node, pin):
        return [(b, bp) for a, ap, b, bp in self.links if a == node and ap == pin]

    def kind(self, node):
        return _number(self.nodes[node], "model", "className")

    def receivers(self, library, ident):
        for node, row in self.nodes.items():
            if self.kind(node) != _class("CustomEventReceive_v3"):
                continue
            event = logicfx._field(row, "model", "object", "event")
            if self.refs.get(logicfx._field(event, "decl", "value")) != ("logicLibrary", library) or _number(event, "id") != ident:
                continue
            if (library, ident) == NOTIFY:
                host = self.incoming(node, 1)
                if len(host) != 1 or host[0][1] != 0 or self.kind(host[0][0]) != _class("EntityGetHost"):
                    continue
            yield node

    def tags(self, node, output):
        obj = logicfx._field(self.nodes[node], "model", "object")
        if self.kind(node) == _class("ListCreate") and not output:
            result = []
            for i in range(1, _number(obj, "valueCount")+1):
                links = self.incoming(node, i)
                if len(links) != 1 or not (part := self.tags(*links[0])):
                    return []
                result += part
            return result
        if self.kind(node) != _class("GetTagData"):
            return []
        model = self.incoming(node, 0)
        if len(model) != 1 or self.kind(model[0][0]) != _class("EntityGetRenderModel"):
            return []
        owner = self.incoming(model[0][0], 0)
        tags = logicfx._rows(obj, "tagsToQuery")
        if len(owner) != 1 or self.kind(owner[0][0]) != _class("EntityGetHost"):
            return []
        if output == 2:
            return [_string(tag) for tag in tags]
        return [_string(tags[output-3])] if 0 <= output-3 < len(tags) else []

    def particle(self, node):
        row = self.nodes[node]
        particle = self.refs.get(_pin(row, 66))
        tag_input = self.incoming(node, 6)
        if not particle or particle[0] != "particle" or len(tag_input) != 1:
            return None
        tags = self.tags(*tag_input[0])
        if not tags or any(self.incoming(node, p) for p in (0, 2, 4, 7, 66, 68, 69, 70)):
            return None
        targets = self.outgoing(node, 65)
        if len(targets) != 1 or self.kind(targets[0][0]) != _class("StopFX") or targets[0][1] != 0:
            return None
        stop = targets[0][0]
        if self.incoming(stop, 2) != [(node, 67)] or self.incoming(stop, 6):
            return None
        delay = _pin(self.nodes[stop], 6)
        if len(delay) != 4:
            return None
        def vec(pin, axes):
            val = _pin(row, pin)
            return [struct.unpack("<f", v)[0] if (v := logicfx._field(val, k)) else 1.0 for k in axes]
        fade_in = _number(_pin(row, 68), "fadeInDuration")
        action = {"source_node": str(node), "particle": particle[1], "tags": tags, "scale": vec(70, "xyz"),
                  "color": color_pin(row, 69), "duration": struct.unpack("<i", delay)[0]/1000, "fade_in": fade_in/1000}
        fade = _pin(self.nodes[stop], 7) if _number(self.nodes[stop], "model", "object", "useCustomFadeOut") else _pin(row, 68)
        set_fade_out(action, fade)
        return action

    def resolve(self, library, ident, values):
        from mounts.doom_dark_ages.darkages.read.worldfx import assigned_spawns

        actions = []
        for nid in self.receivers(library, ident):
            for switch, target_pin in self.outgoing(nid, 5):
                if target_pin != 1 or self.kind(switch) != _class("Switch"):
                    continue
                value_link = self.incoming(switch, 2)
                if len(value_link) != 1 or value_link[0][0] != nid or value_link[0][1] not in values:
                    continue
                val = values[value_link[0][1]]
                body = logicfx._field(self.nodes[switch], "model", "object")
                for pin in _case_ports(body, val):
                    for dest, trigger in self.outgoing(switch, pin):
                        if trigger == 64 and self.kind(dest) == _class("SpawnParticle_v2") and (act := self.particle(dest)):
                            actions.append(act)
                        else:
                            actions.extend(assigned_spawns(self, dest, trigger))
        return actions


def bindings(catalog, graphs, refs, *, settings=None, wounds=(), inventory=None):
    from functools import cache
    from mounts.doom_dark_ages.darkages.read.fxflow import Flow
    from mounts.doom_dark_ages.darkages.read.fxinventory import selected_nodes
    from mounts.doom_dark_ages.darkages.read.presentation import edit

    @cache
    def duration(particle):
        ms = edit(catalog, "particle", particle).scalar("maxSystemDuration")
        return float(ms)/1000 if ms is not None and float(ms)>0 else None
    library = {}
    compiled = {name: Graph.read(catalog, name) for name in graphs}
    conditional = {}
    for name, model in compiled.items():
        if any(model.kind(node) in (_class("_AIConditions"), _class("SpawnParticle_v2")) for node in model.nodes):
            variables = logicfx._rows(logicfx._edit(catalog, catalog.find("logicFX", name)), "variables")
            conditional[name] = Flow(model, variables, (settings or {}).get(name, {}), duration)
    rows = {}
    for key, ref in refs.items():
        name, ident = ref["library"], ref["id"]
        notify = (name, ident) == NOTIFY
        if not notify and name not in library:
            lib = logicfx._edit(catalog, catalog.find("logicLibrary", name))
            library[name] = {_number(r, "id"): r for r in logicfx._rows(lib, "events")}
        values = {_identity("notification") & ~7: ref["properties"]["notification"]} if notify else {}
        for param in (() if notify else logicfx._rows(library[name][ident], "parameters")):
            if _number(param, "model", "className") != _identity("idLogicVariableModelEnumerationValue"):
                continue
            default = logicfx._field(param, "model", "object", "value", "valueId", "value")
            if not default:
                continue
            pname = _string(logicfx._field(param, "name"))
            override = ref.get("properties", {}).get(pname, {})
            v = override.get("valueId", {}).get("value", int.from_bytes(default, "little"))
            values[_number(param, "id") & ~7] = int(v)
        resolved = [dict(action, graph=graph) for graph, model in compiled.items()
                    for action in model.resolve(name, ident, values)]
        flows = []
        for graph, flow in conditional.items():
            for nid in flow.g.receivers(name, ident):
                following = [dst for dst, _ in flow.g.outgoing(nid, 5)]
                guarded = any(flow.kind(dst, "_AIConditions") for dst in following)
                if notify or guarded or any(flow.kind(dst, "Switch") for dst in following):
                    selected = flow.resolve(nid, values, wounds)
                    resolved.extend(dict(a, graph=graph) for a in selected.pop("world"))
                    known = {a["source_node"] for a in resolved if a["graph"] == graph}
                    if guarded or selected.get("models") or selected["stop"] or any(a["handle"] not in known for a in selected["start"]):
                        flows.append(dict(selected, graph=graph))
                        handles = {a["handle"] for a in selected["start"]}
                        resolved = [a for a in resolved if a["graph"] != graph or a.get("source_node") not in handles]
        if resolved or flows:
            rows[key] = (resolved, flows)
        if inventory is not None:
            inventory[key] = []
            for graph, model in compiled.items():
                for receiver in model.receivers(name, ident):
                    selected, unknown, selectors_only = selected_nodes(model, receiver, values, resolved, flows, graph)
                    inventory[key].append({"library": name, "id": ident, "name": ref["name"], "graph": graph,
                                           "receiver": str(receiver), "source_nodes": selected, "unresolved": unknown,
                                           "selectors_only": selectors_only})
    return rows
