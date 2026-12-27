"""Compile actor-conditional logic FX flow and its particle stop times from mounted graphs."""

import struct

from farmhash import Fingerprint64

from mounts.doom_dark_ages.darkages.read import logicfx as l
from mounts.doom_dark_ages.darkages.read.fxdispatch import _case_ports, _class, _identity, _number, _pin, _string, color_pin, set_fade_out


class Unsupported(ValueError):
    pass


def _float(raw, default=0.):
    return struct.unpack("<f", raw)[0] if raw else default


def _integer(raw):
    return int.from_bytes(raw, "little", signed=True) if raw else 0


def _vec(raw, axes, default):
    if len(raw) == 4:
        return [_float(raw)] * len(axes)
    return [_float(l._field(raw, k), default) for k in axes]


class Flow:
    def __init__(self, graph, variables, settings, duration=None):
        self.g = graph
        self.variables = {_number(row, "id"): (_string(l._field(row, "name")),
                          l._field(row, "model", "object", "value")) for row in variables}
        self.settings = settings
        self.duration = duration
        self.wounds = self._wound_variables()

    def obj(self, node):
        return l._field(self.g.nodes[node], "model", "object")

    def kind(self, node, name):
        return self.g.kind(node) == _class(name)

    def link(self, node, pin):
        links = self.g.incoming(node, pin)
        if len(links) > 1:
            raise Unsupported("ambiguous input link")
        return next(iter(links), (None, None))

    def value(self, node, pin, mode):
        other, out = self.link(node, pin)
        default = _pin(self.g.nodes[node], pin)
        override = None
        if other is not None:
            if self.kind(other, "VariableReference") and out == 3:
                name, default = self.variables[_number(self.obj(other), "variable", "id")]
                override = self.settings.get(name)
            elif self.kind(other, "MultiplyFloat") and out == 2:
                val = self.value(other, 0, "float") * self.value(other, 1, "float")
                return [val] * 3 if mode == "scale" else val
            elif self.kind(other, "CreateVector3") and out == 3:
                return [self.value(other, i, "float") for i in range(3)]
            else:
                raise Unsupported("dynamic particle value from an unsupported node")
        if mode == "particle":
            pair = self.g.refs.get(default)
            if override:
                return override
            if not pair or pair[0] != "particle":
                raise Unsupported("missing typed particle")
            return pair[1]
        if mode in ("ms", "float"):
            if override is not None:
                return float(override)
            if other is not None:
                return _float(default)
            return _integer(default) if mode == "ms" else _float(default)
        if mode in ("offset", "scale", "color"):
            if mode == "color" and other is None:
                return color_pin(self.g.nodes[node], pin)
            axes, fallback = ("rgba", 1.) if mode == "color" else ("xyz", float(mode == "scale"))
            if override is not None:
                if not isinstance(override, dict):
                    if len(default) != 4:
                        raise Unsupported(f"expected component overrides for {mode}")
                    return [float(override)] * len(axes)
                return [float(override.get(a, fallback)) for a in axes]
            return _vec(default, axes, fallback)
        raise ValueError(mode)

    def _wound_variables(self):
        bindings = {}
        for node in self.g.nodes:
            if not self.kind(node, "Switch") or _string(l._field(self.obj(node), "typeName")) != "String":
                continue
            select, output = self.link(node, 2)
            if select is None or not self.kind(select, "ListGet") or output != 4:
                continue
            split, out = self.link(select, 2)
            slot, _ = self.link(select, 3)
            if split is None or slot is None or not self.kind(split, "NativeFunction") or out != 3:
                continue
            if _string(l._field(self.obj(split), "function")) != "Type/String/Split" or _string(_pin(self.g.nodes[split], 5)) != "/":
                continue
            event, _ = self.link(split, 4)
            if event is None or not self.kind(event, "CustomEventReceive_v3") or not self.kind(slot, "VariableInline"):
                continue
            ident = l._field(self.obj(event), "event")
            if self.g.refs.get(l._field(ident, "decl", "value")) != ("logicLibrary", "code/game") or _number(ident, "id") != 0xd7af07fe:
                continue
            part = _integer(_pin(self.g.nodes[slot], 0))
            for case in l._rows(self.obj(node), "cases"):
                pin = ((_number(case, "id") << 2) | 3) & 0xffffffff
                match = _string(l._field(case, "value", "object", "value"))
                for dest, trigger in self.g.outgoing(node, pin):
                    if trigger or not self.kind(dest, "VariableSetReference") or _pin(self.g.nodes[dest], 3) != b"\x01":
                        continue
                    ref, _ = self.link(dest, 2)
                    if ref is not None and self.kind(ref, "VariableInline"):
                        for follow, trig in self.g.outgoing(dest, 1):
                            if not trig and self.kind(follow, "StopFX"):
                                stops = self._handles(follow, 2)
                                break
                        else:
                            stops = []
                            follow = None
                        bindings.setdefault(ref, []).append({"part": part, "value": match, "stops": stops,
                            "delay": self.value(follow, 6, "ms") / 1000. if follow is not None else 0.})
        return bindings

    def _condition(self, node):
        tests = _pin(self.g.nodes[node], 2)
        entries = {i: row for idx, i, row in l._members(tests) if idx}
        if len(entries) != 1:
            raise Unsupported("unsupported AI damage condition")
        opts = l._field(entries[0], "object")
        kind = _number(entries[0], "className")
        if kind == _identity("idAICondition_Shared_IsLeaderType"):
            code = _number(opts, "leaderType")
            for name in ("LEADER_TYPE_NONE", "LEADER_TYPE_LEADER", "LEADER_TYPE_FOLLOWER"):
                if code == Fingerprint64(name.encode()):
                    return {"leader_type": name}
            raise Unsupported(f"unknown source leader type {code:016x}")
        if kind != _identity("idAIDamageStateCondition_PainTaken"):
            raise Unsupported(f"unsupported AI damage condition {kind:08x}")
        rows = l._rows(opts, "painReactionList")
        names = {Fingerprint64(k.encode()): k for k in ("PAIN_FALTER_LIGHT", "PAIN_DAZE", "PAIN_STUN_LOOP",
                "PAIN_FALTER", "PAIN_STUN", "PAIN_NONE", "PAIN_INTERRUPT", "PAIN_PUSHBACK", "PAIN_TWITCH")}
        result = {}
        for row in rows:
            code = _number(row, "painType")
            if code and code not in names:
                raise Unsupported("unknown source pain type")
            if any(l._field(row, k) for k in ("number", "damageThreshold_perPain", "totalDamage", "damageDecl")):
                raise Unsupported("pain count or damage filters require source history")
            result[names[code] if code else "PAIN_FALTER"] = _float(l._field(row, "secondsInPast"), 4.)
        # Source constructors 142a03fc0 and 1426c12d0 initialize reaction 7 and these filter flags.
        return {"pain": dict(types=result, **{key: bool(int.from_bytes(l._field(opts, key) or default, "little"))
                    for key, default in (("requireAll", b"\0"), ("acceptAnyGreaterThan", b"\1"),
                                         ("onlyFromEnemies", b"\1"), ("onlyFromTarget", b"\0"))})}

    def _handles(self, node, pin):
        other, output = self.link(node, pin)
        if other is None:
            return []
        if self.kind(other, "SpawnParticle_v2") and output in (67, 71):
            return [other]
        if self.kind(other, "VariableReference") and output == 3:
            key = _number(self.obj(other), "variable", "id")
            handles = {a for dest in self.g.nodes if self.kind(dest, "VariableReference")
                       and _number(self.obj(dest), "variable", "id") == key
                       for a, pin in self.g.incoming(dest, 2) if self.kind(a, "SpawnParticle_v2") and pin in (67, 71)}
            if len(handles) == 1:
                return list(handles)
        if self.kind(other, "ListCombine") and output == 0:
            return [handle for _, _, b, bp in self.g.links if b == other for handle in self._handles(other, bp)]
        raise Unsupported("unknown particle handle source")

    def resolve(self, receiver, values, wounds, *, output=5, audio=False):
        from mounts.doom_dark_ages.darkages.read.worldfx import tag_decal
        from mounts.doom_dark_ages.darkages.read import model_fx

        actions, stops, omitted = {}, [], []
        world = []
        model_actions = []
        sounds = []
        loops = {}
        surface_handles = set()

        def tags_from(node, pin):
            other, out = self.link(node, pin)
            if other is None:
                return []
            if self.kind(other, "ListGet") and out == 4:
                index, which = self.link(other, 3)
                rows = self.g.tags(*self.link(other, 2))
                if which != 6 or index not in loops or loops[index] > len(rows):
                    raise Unsupported("unresolved attachment list index")
                return rows[:loops[index]]
            return self.g.tags(other, out)

        def walk(node, trigger, at, guard, path):
            if node in path:
                raise Unsupported("cyclic conditional flow")
            obj = self.obj(node)
            ports = []
            try:
                if self.kind(node, "_AIConditions") and trigger == 0:
                    host, _ = self.link(node, 1)
                    if host is None or not self.kind(host, "EntityGetHost"):
                        raise Unsupported("non-owner AI condition")
                    condition = self._condition(node)
                    for port, yes in ((3, True), (4, False)):
                        for dest, inp in self.g.outgoing(node, port):
                            walk(dest, inp, at, [*guard, dict(condition, equals=yes)], path | {node})
                elif self.kind(node, "Switch") and trigger == 1:
                    parent, out = self.link(node, 2)
                    if parent != receiver or out not in values:
                        raise Unsupported("unresolved event switch")
                    ports = _case_ports(obj, values[out])
                elif self.kind(node, "Log_v2") or self.kind(node, "Anchor"):
                    ports = [1]
                elif self.kind(node, "Sequence_v2"):
                    ports = [_number(row, "id") for row in l._rows(obj, "outputs")]
                elif self.kind(node, "Branch") and trigger == 0:
                    variable, _ = self.link(node, 1)
                    if variable not in self.wounds:
                        raise Unsupported("unknown boolean input")
                    w = [n.rsplit("/", 1)[-1] for n in wounds for case in self.wounds[variable]
                         if len(n.split("/")) > case["part"] and n.split("/")[case["part"]] == case["value"]]
                    for port, yes in ((2, True), (3, False)):
                        for dest, inp in self.g.outgoing(node, port):
                            walk(dest, inp, at, [*guard, {"wounds": w, "equals": yes}], path | {node})
                elif self.kind(node, "Delay") and trigger == 0:
                    at += self.value(node, 1, "ms") / 1000.
                    ports = [2]
                elif self.kind(node, "For") and trigger == 0:
                    count = _integer(_pin(self.g.nodes[node], 2))
                    if not 0 < count <= 256 or any(self.link(node,i)[0] is not None for i in (1,2,3)) or _integer(_pin(self.g.nodes[node],1)):
                        raise Unsupported("nonconstant particle iteration")
                    loops[node] = count
                    ports = [5,4]
                elif self.kind(node, "ListGet") and trigger == 0:
                    ports = [1]
                elif self.kind(node, "VariableReference") and trigger == 0:
                    value, pin = self.link(node, 2)
                    if value is not None and not (self.kind(value, "SpawnParticle_v2") and pin in (67, 71)):
                        raise Unsupported("untranslated assignment to an FX variable")
                    ports = [1]
                elif self.kind(node, "SpawnParticle_v2") and trigger == 64:
                    tags = tags_from(node, 6)
                    owner, _ = self.link(node, 7)
                    if not tags and (owner is None or not self.kind(owner,"EntityGetHost")):
                        raise Unsupported("missing actor attachment")
                    if node in actions:
                        raise Unsupported("multiple executions of one spawn")
                    # Starting a slot already stops its previous instance at the same time.
                    stops[:] = [old for old in stops if old != {"handle": str(node), "delay": at, "guard": guard}]
                    actions[node] = {"particle": self.value(node, 66, "particle"), "tags": tags,
                            "offset": self.value(node, 3, "offset"), "scale": self.value(node, 70, "scale"),
                            "color": self.value(node, 69, "color"), "delay": at, "guard": guard,
                            "fade_in": _number(_pin(self.g.nodes[node], 68), "fadeInDuration") / 1000.,
                            "handle": str(node)}
                    set_fade_out(actions[node], _pin(self.g.nodes[node], 68))
                    ports = [65]
                elif self.kind(node, "RenderModelParticleBindTargetPos_v2") and trigger == 64:
                    handle, out = self.link(node, 66)
                    targets = tags_from(node, 6)
                    if out != 67 or handle not in actions or not targets:
                        raise Unsupported("unresolved particle target binding")
                    actions[handle]["target_tags"] = targets
                    ports = [65]
                elif self.kind(node, "ParticleSetSpawnSurface") and trigger == 0:
                    surface_handles.update(self._handles(node, 2))
                    omitted.append({"node": str(node), "reason": "particle emission from a skinned surface"})
                    ports = [1]
                elif self.kind(node, "SpawnDecal") and trigger == 0:
                    action = tag_decal(self.g, node)
                    if not action or at or guard:
                        raise Unsupported("untranslated decal placement or timing")
                    world.append(action)
                    ports = [1]
                elif self.kind(node, "NativeFunction") and trigger == 0:
                    omitted.append({"node": str(node), "reason": _string(l._field(obj,"function"))})
                    ports = [1]
                elif self.kind(node, "RenderModelSetScale") and trigger == 0:
                    model_actions.append(dict(model_fx.scale(self, node), node=str(node), delay=at, guard=guard, milliseconds=0))
                    ports = [1]
                elif (self.kind(node, "TableAnimate_v2") and trigger == 6 or self.kind(node, "EasingAnimate") and trigger == 5):
                    animation = model_fx.animation(self, node, self.kind(node, "TableAnimate_v2"))
                    model_actions.append(dict(animation, node=str(node), delay=at, guard=guard))
                    ports = []
                elif self.kind(node, "RenderModelParticleSetScalar_v2") or self.kind(node, "RenderModelParticleSetCurve_v2"):
                    for handle in self._handles(node, 2):
                        if handle not in actions:
                            raise Unsupported("setter references a different event's effect")
                        if self.kind(node, "RenderModelParticleSetScalar_v2"):
                            actions[handle]["scalars"] = {_string(row): self.value(node, 3+i, "float")
                                                         for i, row in enumerate(l._rows(obj, "scalars"))}
                        else:
                            curves = {}
                            for i, row in enumerate(l._rows(obj, "curves")):
                                tag, out = self.link(node, 3+i)
                                if tag is None or not self.kind(tag, "GetTagData") or out != 2:
                                    raise Unsupported("unresolved spline control")
                                curves[_string(l._field(row, "curveName"))] = [_string(r) for r in l._rows(self.obj(tag), "tagsToQuery")]
                            actions[handle]["curves"] = curves
                    ports = [1]
                elif audio and trigger == 0 and (self.kind(node, "PlaySound") or self.kind(node, "OneShotSound_v2")):
                    source, result = self.link(node, 2)
                    host = source is not None and self.kind(source, "EntityGetHost") and result == 0
                    point = source is not None and self.kind(source, "EntityGetPosition") and result == 1
                    if point:
                        owner, pin = self.link(source,0)
                        point = owner is not None and self.kind(owner,"EntityGetHost") and pin == 0
                    cue = self.g.refs.get(_pin(self.g.nodes[node],3))
                    if not cue or cue[0] != "soundevent" or not (host or point):
                        raise Unsupported("sound requires its source event and an owner or owner position")
                    sounds.append({"source":cue[1],"world":point,"delay":at,"guard":guard})
                    ports = [4]
                elif self.kind(node, "StopFX") and trigger == 0:
                    delay = self.value(node, 6, "ms") / 1000.
                    for handle in self._handles(node, 2):
                        if handle in actions:
                            action = actions[handle]
                            action["duration"] = delay + at - action["delay"]
                            if _number(obj, "useCustomFadeOut"):
                                set_fade_out(action, _pin(self.g.nodes[node], 7))
                        else:
                            stops.append({"handle": str(handle), "delay": delay + at, "guard": guard})
                    ports = [1]
                else:
                    raise Unsupported(f"unsupported flow class {self.g.kind(node):08x}")
                for port in ports:
                    for dest, inp in self.g.outgoing(node, port):
                        walk(dest, inp, at, guard, path | {node})
            except Unsupported as exc:
                omitted.append({"node": str(node), "reason": str(exc)})

        for dest, pin in self.g.outgoing(receiver, output):
            walk(dest, pin, 0., [], set())
        for cases in self.wounds.values():
            for case in cases:
                eligible = [w.rsplit("/", 1)[-1] for w in wounds if w.split("/")[case["part"]:case["part"]+1] == [case["value"]]]
                for handle in case["stops"]:
                    if eligible and handle in actions:
                        actions[handle].setdefault("wound_stops", []).append({"wounds": eligible, "delay": case["delay"]})
        for handle in surface_handles:
            actions.pop(handle, None)
        for key, action in actions.items():
            if "duration" not in action and self.duration:
                action["duration"] = self.duration(action["particle"])
                if action["duration"] is None:
                    action.pop("duration")
                    omitted.append({"node": str(key), "reason": "particle has no bounded source lifetime"})
        return {"start": [a for a in actions.values() if a.get("duration", 0) > 0],
                "stop": stops, "omitted": omitted, "world": world, **({"models": model_actions} if model_actions else {}),
                **({"sounds":sounds} if sounds else {})}
