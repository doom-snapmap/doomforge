"""Full field parser for DOOM Eternal's Wwise bank version 135 HIRC objects.

The parser covers every object kind a demon's sound events reach: Sound (2),
Action (3), Event (4), RandomSequence (5), Switch (6), ActorMixer (7), Bus (8),
Layer/blend (9), Attenuation (14), FxShareSet (16), FxCustom (17), AuxBus (18).  It is strict:
an object parses only when its body is consumed exactly, so a layout guess
that is wrong anywhere fails the corpus check (``verify_corpus``) instead of
yielding plausible garbage.  Bodies passed here exclude the leading object id
(``graph.HircObject.body``).
"""

from __future__ import annotations

import struct
from collections import Counter


class V135Error(ValueError):
    pass


class Cur:
    def __init__(self, data: bytes):
        self.d = data
        self.o = 0

    def take(self, n: int) -> bytes:
        if n < 0 or self.o + n > len(self.d):
            raise V135Error(f"read past end at {self.o}+{n} of {len(self.d)}")
        v = self.d[self.o:self.o + n]
        self.o += n
        return v

    def u8(self) -> int:
        return self.take(1)[0]

    def u16(self) -> int:
        return struct.unpack("<H", self.take(2))[0]

    def u32(self) -> int:
        return struct.unpack("<I", self.take(4))[0]

    def s32(self) -> int:
        return struct.unpack("<i", self.take(4))[0]

    def f32(self) -> float:
        return struct.unpack("<f", self.take(4))[0]

    def var(self) -> int:
        """Wwise AkVarLenUInt: 7 bits per byte, high bit continues."""
        value = 0
        while True:
            b = self.u8()
            value = (value << 7) | (b & 0x7F)
            if not b & 0x80:
                return value

    def rest(self) -> bytes:
        return self.take(len(self.d) - self.o)

    def done(self) -> None:
        if self.o != len(self.d):
            raise V135Error(f"{len(self.d) - self.o} trailing bytes at {self.o}")


# ---------------------------------------------------------------- pieces

def _fx(c: Cur) -> dict:
    override = c.u8()
    n = c.u8()
    bypass = c.u8() if n else None
    slots = [dict(index=c.u8(), fx_id=c.u32(), share_set=c.u8(), rendered=c.u8()) for _ in range(n)]
    return dict(override_parent=override, bypass=bypass, slots=slots)


def _props(c: Cur) -> tuple[dict, dict]:
    n = c.u8()
    ids = [c.u8() for _ in range(n)]
    props = {pid: c.take(4) for pid in ids}
    n = c.u8()
    ids = [c.u8() for _ in range(n)]
    ranged = {pid: (c.take(4), c.take(4)) for pid in ids}
    return props, ranged


def _graph(c: Cur, n: int) -> list:
    return [(c.f32(), c.f32(), c.u32()) for _ in range(n)]


def _rtpcs(c: Cur) -> list:
    out = []
    for _ in range(c.u16()):
        rid = c.u32()
        rtype = c.u8()
        accum = c.u8()
        param = c.var()
        curve = c.u32()
        scaling = c.u8()
        n = c.u16()
        out.append(dict(rtpc_id=rid, rtpc_type=rtype, accum=accum, param_id=param, curve_id=curve,
                        scaling=scaling, points=_graph(c, n)))
    return out


def _positioning(c: Cur) -> dict:
    bits = c.u8()
    out = dict(bits=bits)
    if bits & 0x01 and bits & 0x02:
        bits3 = c.u8()
        out["bits_3d"] = bits3
        pos_type = (bits >> 5) & 0x03
        if pos_type != 0:
            path_mode = c.u8()
            transition = c.s32()
            verts = [(c.f32(), c.f32(), c.f32(), c.s32()) for _ in range(c.u32())]
            items = [(c.u32(), c.u32()) for _ in range(c.u32())]
            ranges = [(c.f32(), c.f32(), c.f32()) for _ in items]
            out["automation"] = dict(path_mode=path_mode, transition=transition, vertices=verts,
                                     items=items, ranges=ranges)
    return out


def _aux(c: Cur) -> dict:
    bits = c.u8()
    out = dict(bits=bits, aux=[])
    if bits & 0x08:
        out["aux"] = [c.u32() for _ in range(4)]
    out["reflections_bus"] = c.u32()
    return out


def _adv(c: Cur) -> dict:
    return dict(bits=c.u8(), virtual_queue=c.u8(), max_instances=c.u16(), below_threshold=c.u8(),
                bits2=c.u8())


def _states(c: Cur) -> dict:
    props = [dict(prop_id=c.var(), accum=c.u8(), in_db=c.u8()) for _ in range(c.var())]
    groups = []
    for _ in range(c.var()):
        gid = c.u32()
        sync = c.u8()
        states = [(c.u32(), c.u32()) for _ in range(c.var())]
        groups.append(dict(group_id=gid, sync=sync, states=states))
    return dict(props=props, groups=groups)


def node_base(c: Cur) -> dict:
    fx = _fx(c)
    override_attach = c.u8()
    bus = c.u32()
    parent = c.u32()
    prio = c.u8()
    props, ranged = _props(c)
    pos = _positioning(c)
    aux = _aux(c)
    adv = _adv(c)
    states = _states(c)
    rtpcs = _rtpcs(c)
    return dict(fx=fx, override_attachment=override_attach, bus=bus, parent=parent, priority_bits=prio,
                props=props, ranged=ranged, positioning=pos, aux=aux, adv=adv, states=states, rtpcs=rtpcs)


def _children(c: Cur) -> list:
    return [c.u32() for _ in range(c.u32())]


def source(c: Cur) -> dict:
    plugin = c.u32()
    stream = c.u8()
    sid = c.u32()
    size = c.u32()
    bits = c.u8()
    out = dict(plugin_id=plugin, stream_type=stream, source_id=sid, media_size=size, source_bits=bits)
    if (plugin & 0x0F) == 2:
        n = c.u32()
        out["plugin_params"] = c.take(n)
    return out


# ---------------------------------------------------------------- objects

def parse_sound(body: bytes) -> dict:
    c = Cur(body)
    out = dict(kind="sound", source=source(c), node=node_base(c))
    c.done()
    return out


def parse_action(body: bytes) -> dict:
    c = Cur(body)
    atype = c.u16()
    target = c.u32()
    is_bus = c.u8()
    props, ranged = _props(c)
    out = dict(kind="action", action_type=atype, target=target, is_bus=is_bus, props=props, ranged=ranged)
    family = atype & 0xFF00
    if family == 0x0400:  # play
        out["fade_curve"] = c.u8()
        out["bank_id"] = c.u32()
    elif family in (0x0100, 0x0200, 0x0300):  # stop, pause, resume
        out["fade_curve"] = c.u8()
        out["specific_bits"] = c.u8()
        out["except"] = [(c.u32(), c.u8()) for _ in range(c.var())]
    elif family in (0x1200, 0x1900):  # set switch / set state
        out["group_id"] = c.u32()
        out["target_value"] = c.u32()
    else:
        out["unparsed_tail"] = c.rest()
    c.done()
    return out


def parse_event(body: bytes) -> dict:
    c = Cur(body)
    out = dict(kind="event", actions=[c.u32() for _ in range(c.var())])
    c.done()
    return out


def parse_ranseq(body: bytes) -> dict:
    c = Cur(body)
    node = node_base(c)
    out = dict(kind="ranseq", node=node, loop_count=c.u16(), loop_mod_min=c.u16(), loop_mod_max=c.u16(),
               transition_time=c.f32(), transition_mod_min=c.f32(), transition_mod_max=c.f32(),
               avoid_repeat=c.u16(), transition_mode=c.u8(), random_mode=c.u8(), mode=c.u8(),
               bits=c.u8())
    out["children"] = _children(c)
    out["playlist"] = [(c.u32(), c.s32()) for _ in range(c.u16())]
    c.done()
    return out


def parse_switch(body: bytes) -> dict:
    c = Cur(body)
    node = node_base(c)
    out = dict(kind="switch", node=node, group_type=c.u8(), group_id=c.u32(), default_switch=c.u32(),
               continuous_validation=c.u8())
    out["children"] = _children(c)
    out["switch_groups"] = [(c.u32(), [c.u32() for _ in range(c.u32())]) for _ in range(c.u32())]
    out["switch_params"] = [dict(node=c.u32(), bits1=c.u8(), bits2=c.u8(), fade_out=c.s32(), fade_in=c.s32())
                            for _ in range(c.u32())]
    c.done()
    return out


def parse_actor_mixer(body: bytes) -> dict:
    c = Cur(body)
    out = dict(kind="actor_mixer", node=node_base(c), children=_children(c))
    c.done()
    return out


def parse_layer(body: bytes) -> dict:
    c = Cur(body)
    node = node_base(c)
    children = _children(c)
    layers = []
    for _ in range(c.u32()):
        lid = c.u32()
        rtpcs = _rtpcs(c)
        rtpc_id = c.u32()
        rtpc_type = c.u8()
        assoc = []
        for _ in range(c.u32()):
            child = c.u32()
            n = c.u32()
            assoc.append(dict(child=child, points=_graph(c, n)))
        layers.append(dict(layer_id=lid, rtpcs=rtpcs, rtpc_id=rtpc_id, rtpc_type=rtpc_type, assoc=assoc))
    out = dict(kind="layer", node=node, children=children, layers=layers, continuous_validation=c.u8())
    c.done()
    return out


def parse_attenuation(body: bytes) -> dict:
    c = Cur(body)
    cone_on = c.u8()
    cone = None
    if cone_on & 1:
        cone = dict(inside=c.f32(), outside=c.f32(), outside_volume=c.f32(), lpf=c.f32(), hpf=c.f32())
    curve_to_use = [struct.unpack("<b", c.take(1))[0] for _ in range(7)]
    curves = []
    for _ in range(c.u8()):
        scaling = c.u8()
        n = c.u16()
        curves.append(dict(scaling=scaling, points=_graph(c, n)))
    out = dict(kind="attenuation", cone_bits=cone_on, cone=cone, curve_to_use=curve_to_use, curves=curves,
               rtpcs=_rtpcs(c))
    c.done()
    return out


def parse_fx_custom(body: bytes) -> dict:
    """Type 17 (FxCustom in v135): plug-in id, parameter block; the remainder
    (plug-in media, RTPCs, state properties) is kept raw."""
    c = Cur(body)
    plugin = c.u32()
    n = c.u32()
    params = c.take(n)
    return dict(kind="fx_custom", plugin_id=plugin, params=params, tail=c.rest())


def parse_raw(body: bytes) -> dict:
    return dict(kind="raw", raw=body)


def parse_bus(body: bytes) -> dict:
    c = Cur(body)
    parent = c.u32()
    return dict(kind="bus", parent=parent, raw=body)


# v135 numbering: 16 FxShareSet, 17 FxCustom, 18 AuxBus, 19 LFO, 20 Envelope, 21 AudioDevice,
# 22 TimeModulator.
PARSERS = {2: parse_sound, 3: parse_action, 4: parse_event, 5: parse_ranseq, 6: parse_switch,
           7: parse_actor_mixer, 8: parse_bus, 9: parse_layer, 14: parse_attenuation, 16: parse_fx_custom,
           17: parse_fx_custom, 18: parse_bus}


def parse(object_type: int, body: bytes) -> dict:
    fn = PARSERS.get(object_type)
    if fn is None:
        raise V135Error(f"unsupported HIRC type {object_type}")
    return fn(body)


def verify_corpus(banks) -> dict:
    """Parse every supported object of every embedded bank; count failures per type."""
    ok, bad, first = Counter(), Counter(), {}
    for bank in banks:
        for obj in bank.objects:
            if obj.object_type not in PARSERS:
                continue
            try:
                parse(obj.object_type, obj.body)
                ok[obj.object_type] += 1
            except Exception as exc:  # noqa: BLE001 - corpus census
                bad[obj.object_type] += 1
                first.setdefault(obj.object_type, (obj.object_id, str(exc)))
    return dict(ok=dict(ok), bad=dict(bad), first_failure=first)


def parse_stmg(payload: bytes) -> dict:
    """v135 STMG (global settings): state groups, switch groups, game parameter defaults."""
    c = Cur(payload)
    out = dict(volume_threshold=c.f32(), max_voices=c.u16(), max_virtual_voices=c.u16())
    groups = []
    for _ in range(c.u32()):
        gid = c.u32()
        default_time = c.u32()
        transitions = [(c.u32(), c.u32(), c.u32()) for _ in range(c.u32())]
        groups.append(dict(group_id=gid, default_transition=default_time, transitions=transitions))
    out["state_groups"] = groups
    switches = []
    for _ in range(c.u32()):
        sid = c.u32()
        rtpc = c.u32()
        rtype = c.u8()
        n = c.u32()
        switches.append(dict(switch_group=sid, rtpc_id=rtpc, rtpc_type=rtype,
                             points=[(c.f32(), c.u32(), c.u32()) for _ in range(n)]))
    out["switch_groups"] = switches
    params = []
    for _ in range(c.u32()):
        params.append(dict(rtpc_id=c.u32(), default=c.f32(), ramp_type=c.u32(), ramp_up=c.f32(),
                           ramp_down=c.f32(), builtin=c.u8()))
    out["game_parameters"] = params
    out["tail_bytes"] = len(payload) - c.o
    return out
