"""Strict field parser/serializer for the supported DOOM 2016 Wwise v113 HIRC shapes.

This module intentionally fails closed on local variants whose layout has not been
recovered.  Production bank authoring uses fields only; it never preserves an opaque
shipped HIRC body as a template.
"""

from __future__ import annotations

import dataclasses
import math
import struct


T_SOUND = 2
T_ACTION = 3
T_EVENT = 4
T_RANDOM_SEQUENCE_CONTAINER = 5
T_ATTENUATION = 14
T_FX_CUSTOM = 19
T_ENVELOPE = 22

WWISE_SINE_PLUGIN_ID = 0x00640002

ACTION_STOP = 0x0103
ACTION_PLAY = 0x0403

PROP_LOOP_COUNT = 58

FNV_OFFSET = 2166136261
FNV_PRIME = 16777619


class ParseError(ValueError):
    pass


class UnsupportedShape(ParseError):
    pass


def fnv1_32(name: str) -> int:
    value = FNV_OFFSET
    for byte in name.lower().encode("utf-8"):
        value = (value * FNV_PRIME) & 0xFFFFFFFF
        value ^= byte
    return value


class Cursor:
    def __init__(self, data: bytes):
        self.data = data
        self.offset = 0

    def take(self, size: int) -> bytes:
        end = self.offset + size
        if size < 0 or end > len(self.data):
            raise ParseError(
                f"truncated at {self.offset}: need {size}, "
                f"have {len(self.data) - self.offset}"
            )
        value = self.data[self.offset:end]
        self.offset = end
        return value

    def unpack(self, fmt: str):
        return struct.unpack(fmt, self.take(struct.calcsize(fmt)))

    def u8(self) -> int:
        return self.unpack("<B")[0]

    def u16(self) -> int:
        return self.unpack("<H")[0]

    def u32(self) -> int:
        return self.unpack("<I")[0]

    def exact(self) -> None:
        if self.offset != len(self.data):
            raise ParseError(
                f"trailing bytes at {self.offset}: {len(self.data) - self.offset}"
            )


@dataclasses.dataclass(frozen=True)
class FxSlot:
    index: int
    effect_id: int
    share_set: int
    rendered: int


@dataclasses.dataclass(frozen=True)
class InitialFx:
    override_parent: int
    bypass_bits: int | None
    slots: tuple[FxSlot, ...]


@dataclasses.dataclass(frozen=True)
class Property:
    property_id: int
    raw_value: int


@dataclasses.dataclass(frozen=True)
class RangedProperty:
    property_id: int
    raw_minimum: int
    raw_maximum: int


@dataclasses.dataclass(frozen=True)
class Positioning:
    bits: int
    bits_3d: int | None = None
    attenuation_id: int | None = None


@dataclasses.dataclass(frozen=True)
class Aux:
    bits: int
    bus_ids: tuple[int, ...] = ()


@dataclasses.dataclass(frozen=True)
class Advanced:
    behavior_bits: int
    virtual_queue_behavior: int
    maximum_instances: int
    below_threshold_behavior: int
    analysis_bits: int


@dataclasses.dataclass(frozen=True)
class StateGroup:
    group_id: int
    sync_type: int
    states: tuple[tuple[int, int], ...]


@dataclasses.dataclass(frozen=True)
class GraphPoint:
    raw_from: int
    raw_to: int
    interpolation: int


@dataclasses.dataclass(frozen=True)
class Rtpc:
    rtpc_id: int
    rtpc_type: int
    accumulation: int
    parameter_id: int
    curve_id: int
    scaling: int
    points: tuple[GraphPoint, ...]


@dataclasses.dataclass(frozen=True)
class NodeBase:
    initial_fx: InitialFx
    override_attachment: int
    output_bus_id: int
    direct_parent_id: int
    priority_bits: int
    properties: tuple[Property, ...]
    ranged_properties: tuple[RangedProperty, ...]
    positioning: Positioning
    aux: Aux
    advanced: Advanced
    state_groups: tuple[StateGroup, ...]
    rtpcs: tuple[Rtpc, ...]


@dataclasses.dataclass(frozen=True)
class Sound:
    object_id: int
    plugin_id: int
    stream_type: int
    source_id: int
    in_memory_media_size: int
    source_bits: int
    node: NodeBase
    source_plugin_extension: bytes = b""


@dataclasses.dataclass(frozen=True)
class FxCustom:
    object_id: int
    plugin_id: int
    parameters: bytes
    rtpcs: tuple[Rtpc, ...] = ()


@dataclasses.dataclass(frozen=True)
class Envelope:
    object_id: int
    properties: tuple[Property, ...]
    ranged: tuple[RangedProperty, ...]


@dataclasses.dataclass(frozen=True)
class Action:
    object_id: int
    action_type: int
    target_id: int
    id_extension: int
    property_count: int
    ranged_property_count: int
    fade_bits: int
    bank_id: int


@dataclasses.dataclass(frozen=True)
class Event:
    object_id: int
    action_ids: tuple[int, ...]


@dataclasses.dataclass(frozen=True)
class PlaylistItem:
    play_id: int
    weight: int


@dataclasses.dataclass(frozen=True)
class RandomSequenceContainer:
    object_id: int
    node: NodeBase
    loop_count: int
    loop_mod_min: int
    loop_mod_max: int
    transition_time_raw: int
    transition_time_mod_min_raw: int
    transition_time_mod_max_raw: int
    avoid_repeat_count: int
    transition_mode: int
    random_mode: int
    mode: int
    bit_vector: int
    children: tuple[int, ...]
    playlist: tuple[PlaylistItem, ...]


@dataclasses.dataclass(frozen=True)
class AttenuationPoint:
    raw_from: int
    raw_to: int
    interpolation: int


@dataclasses.dataclass(frozen=True)
class AttenuationCurve:
    scaling: int
    points: tuple[AttenuationPoint, ...]


@dataclasses.dataclass(frozen=True)
class Attenuation:
    object_id: int
    cone_raw: tuple[int, ...] | None
    curve_to_use: tuple[int, ...]
    curves: tuple[AttenuationCurve, ...]


def parse_initial_fx(cur: Cursor) -> InitialFx:
    override_parent = cur.u8()
    count = cur.u8()
    bypass = cur.u8() if count else None
    slots = tuple(
        FxSlot(cur.u8(), cur.u32(), cur.u8(), cur.u8()) for _ in range(count)
    )
    return InitialFx(override_parent, bypass, slots)


def serialize_initial_fx(value: InitialFx) -> bytes:
    parts = [struct.pack("<BB", value.override_parent, len(value.slots))]
    if value.slots:
        if value.bypass_bits is None:
            raise ValueError("FX bypass byte required when slots are present")
        parts.append(struct.pack("<B", value.bypass_bits))
    elif value.bypass_bits is not None:
        raise ValueError("FX bypass byte forbidden when no slots are present")
    for slot in value.slots:
        parts.append(
            struct.pack(
                "<BIBB",
                slot.index,
                slot.effect_id,
                slot.share_set,
                slot.rendered,
            )
        )
    return b"".join(parts)


def _parse_properties(
    cur: Cursor,
) -> tuple[tuple[Property, ...], tuple[RangedProperty, ...]]:
    count = cur.u8()
    ids = tuple(cur.u8() for _ in range(count))
    properties = tuple(Property(prop_id, cur.u32()) for prop_id in ids)
    ranged_count = cur.u8()
    ranged_ids = tuple(cur.u8() for _ in range(ranged_count))
    ranged = tuple(
        RangedProperty(prop_id, cur.u32(), cur.u32()) for prop_id in ranged_ids
    )
    return properties, ranged


def _serialize_properties(
    properties: tuple[Property, ...],
    ranged: tuple[RangedProperty, ...],
) -> bytes:
    if len(properties) > 0xFF or len(ranged) > 0xFF:
        raise ValueError("too many properties")
    parts = [struct.pack("<B", len(properties)), bytes(p.property_id for p in properties)]
    parts.extend(struct.pack("<I", prop.raw_value) for prop in properties)
    parts.extend((struct.pack("<B", len(ranged)), bytes(p.property_id for p in ranged)))
    parts.extend(
        struct.pack("<II", prop.raw_minimum, prop.raw_maximum) for prop in ranged
    )
    return b"".join(parts)


def parse_positioning(cur: Cursor) -> Positioning:
    bits = cur.u8()
    if not (bits & 0x01) or not (bits & 0x08):
        return Positioning(bits)
    bits_3d = cur.u8()
    attenuation_id = cur.u32()
    if (bits_3d & 0x03) != 1:
        raise UnsupportedShape(
            f"v113 3D automation tail is not modeled (uBits3d=0x{bits_3d:02x})"
        )
    return Positioning(bits, bits_3d, attenuation_id)


def serialize_positioning(value: Positioning) -> bytes:
    parts = [struct.pack("<B", value.bits)]
    has_3d = bool(value.bits & 0x01 and value.bits & 0x08)
    if has_3d:
        if value.bits_3d is None or value.attenuation_id is None:
            raise ValueError("3D positioning requires bits_3d and attenuation_id")
        if (value.bits_3d & 0x03) != 1:
            raise UnsupportedShape("3D automation serialization is not modeled")
        parts.append(struct.pack("<BI", value.bits_3d, value.attenuation_id))
    elif value.bits_3d is not None or value.attenuation_id is not None:
        raise ValueError("non-3D positioning cannot carry 3D fields")
    return b"".join(parts)


def _parse_rtpcs(cur: Cursor) -> tuple[Rtpc, ...]:
    rtpcs = []
    for _ in range(cur.u16()):
        rtpc_id = cur.u32()
        rtpc_type = cur.u8()
        accumulation = cur.u8()
        parameter_id = cur.u8()
        curve_id = cur.u32()
        scaling = cur.u8()
        points = tuple(
            GraphPoint(cur.u32(), cur.u32(), cur.u32())
            for _ in range(cur.u16())
        )
        rtpcs.append(
            Rtpc(
                rtpc_id,
                rtpc_type,
                accumulation,
                parameter_id,
                curve_id,
                scaling,
                points,
            )
        )
    return tuple(rtpcs)


def _serialize_rtpcs(rtpcs: tuple[Rtpc, ...]) -> bytes:
    parts = [struct.pack("<H", len(rtpcs))]
    for rtpc in rtpcs:
        parts.append(
            struct.pack(
                "<IBBBIBH",
                rtpc.rtpc_id,
                rtpc.rtpc_type,
                rtpc.accumulation,
                rtpc.parameter_id,
                rtpc.curve_id,
                rtpc.scaling,
                len(rtpc.points),
            )
        )
        parts.extend(
            struct.pack("<III", point.raw_from, point.raw_to, point.interpolation)
            for point in rtpc.points
        )
    return b"".join(parts)


def parse_node(cur: Cursor) -> NodeBase:
    initial_fx = parse_initial_fx(cur)
    override_attachment = cur.u8()
    output_bus_id = cur.u32()
    direct_parent_id = cur.u32()
    priority_bits = cur.u8()
    properties, ranged = _parse_properties(cur)
    positioning = parse_positioning(cur)
    aux_bits = cur.u8()
    aux_ids = tuple(cur.u32() for _ in range(4)) if aux_bits & 0x08 else ()
    advanced = Advanced(cur.u8(), cur.u8(), cur.u16(), cur.u8(), cur.u8())

    groups = []
    for _ in range(cur.u32()):
        group_id = cur.u32()
        sync_type = cur.u8()
        states = tuple((cur.u32(), cur.u32()) for _ in range(cur.u16()))
        groups.append(StateGroup(group_id, sync_type, states))

    rtpcs = _parse_rtpcs(cur)

    return NodeBase(
        initial_fx,
        override_attachment,
        output_bus_id,
        direct_parent_id,
        priority_bits,
        properties,
        ranged,
        positioning,
        Aux(aux_bits, aux_ids),
        advanced,
        tuple(groups),
        tuple(rtpcs),
    )


def serialize_node(value: NodeBase) -> bytes:
    parts = [serialize_initial_fx(value.initial_fx)]
    parts.append(
        struct.pack(
            "<BII",
            value.override_attachment,
            value.output_bus_id,
            value.direct_parent_id,
        )
    )
    parts.append(struct.pack("<B", value.priority_bits))
    parts.append(_serialize_properties(value.properties, value.ranged_properties))
    parts.append(serialize_positioning(value.positioning))
    if bool(value.aux.bits & 0x08) != bool(value.aux.bus_ids):
        raise ValueError("aux has-bus bit and bus_ids disagree")
    if value.aux.bus_ids and len(value.aux.bus_ids) != 4:
        raise ValueError("v113 aux block has exactly four bus IDs")
    parts.append(struct.pack("<B", value.aux.bits))
    parts.extend(struct.pack("<I", bus_id) for bus_id in value.aux.bus_ids)

    advanced = value.advanced
    parts.append(
        struct.pack(
            "<BBHBB",
            advanced.behavior_bits,
            advanced.virtual_queue_behavior,
            advanced.maximum_instances,
            advanced.below_threshold_behavior,
            advanced.analysis_bits,
        )
    )
    parts.append(struct.pack("<I", len(value.state_groups)))
    for group in value.state_groups:
        parts.append(
            struct.pack("<IBH", group.group_id, group.sync_type, len(group.states))
        )
        parts.extend(struct.pack("<II", *state) for state in group.states)

    parts.append(_serialize_rtpcs(value.rtpcs))
    return b"".join(parts)


def parse_sound(body: bytes) -> Sound:
    cur = Cursor(body)
    object_id = cur.u32()
    plugin_id = cur.u32()
    stream_type = cur.u8()
    source_id = cur.u32()
    media_size = cur.u32()
    source_bits = cur.u8()
    source_plugin_extension = b""
    if plugin_id & 0x0F in (2, 5):
        source_plugin_extension = cur.take(cur.u32())
    node = parse_node(cur)
    cur.exact()
    return Sound(
        object_id,
        plugin_id,
        stream_type,
        source_id,
        media_size,
        source_bits,
        node,
        source_plugin_extension,
    )


def serialize_sound(value: Sound) -> bytes:
    extension = bytes(value.source_plugin_extension)
    is_source_plugin = value.plugin_id & 0x0F in (2, 5)
    if extension and not is_source_plugin:
        raise ValueError("source plug-in extension is forbidden for media Sounds")
    parts = [struct.pack(
        "<IIBIIB",
        value.object_id,
        value.plugin_id,
        value.stream_type,
        value.source_id,
        value.in_memory_media_size,
        value.source_bits,
    )]
    if is_source_plugin:
        parts.extend((struct.pack("<I", len(extension)), extension))
    parts.append(serialize_node(value.node))
    return b"".join(parts)


def parse_fx_custom(body: bytes) -> FxCustom:
    cur = Cursor(body)
    object_id = cur.u32()
    plugin_id = cur.u32()
    parameters = cur.take(cur.u32())
    media_count = cur.u8()
    if media_count:
        raise UnsupportedShape(
            f"FxCustom plug-in media records are not modeled (count={media_count})"
        )
    rtpcs = _parse_rtpcs(cur)
    initial_value_count = cur.u16()
    if initial_value_count:
        raise UnsupportedShape(
            "FxCustom initial property values are not modeled "
            f"(count={initial_value_count})"
        )
    cur.exact()
    return FxCustom(object_id, plugin_id, parameters, rtpcs)


def serialize_fx_custom(value: FxCustom) -> bytes:
    parameters = bytes(value.parameters)
    return (
        struct.pack(
            "<III",
            value.object_id,
            value.plugin_id,
            len(parameters),
        )
        + parameters
        + b"\x00" + _serialize_rtpcs(value.rtpcs) + b"\x00\x00"
    )


def parse_envelope(body: bytes) -> Envelope:
    cur = Cursor(body)
    object_id = cur.u32()
    properties, ranged = _parse_properties(cur)
    if cur.u16():
        raise UnsupportedShape("Envelope control inputs are not modeled")
    cur.exact()
    return Envelope(object_id, properties, ranged)


def serialize_envelope(value: Envelope) -> bytes:
    return struct.pack("<I", value.object_id) + _serialize_properties(value.properties, value.ranged) + b"\x00\x00"


def authored_sine_fx(
    object_id: int,
    *,
    frequency_hz: float = 40.0,
    gain_dbfs: float = -12.0,
    duration_seconds: float = 1.0,
    channel_mask: int = 8,
) -> FxCustom:
    if (
        isinstance(object_id, bool)
        or not isinstance(object_id, int)
        or not 0 < object_id <= 0xFFFFFFFF
    ):
        raise ValueError("Sine object ID must be a nonzero uint32")
    if not isinstance(frequency_hz, (int, float)) or not math.isfinite(
        float(frequency_hz)
    ) or float(frequency_hz) <= 0:
        raise ValueError("Sine frequency must be positive and finite")
    if not isinstance(gain_dbfs, (int, float)) or not math.isfinite(
        float(gain_dbfs)
    ):
        raise ValueError("Sine gain must be finite")
    if not isinstance(duration_seconds, (int, float)) or not math.isfinite(
        float(duration_seconds)
    ) or float(duration_seconds) <= 0:
        raise ValueError("Sine duration must be positive and finite")
    if (
        isinstance(channel_mask, bool)
        or not isinstance(channel_mask, int)
        or not 0 < channel_mask <= 0xFFFFFFFF
    ):
        raise ValueError("Sine channel mask must be a nonzero uint32")
    return FxCustom(
        object_id,
        WWISE_SINE_PLUGIN_ID,
        struct.pack(
            "<fffI",
            float(frequency_hz),
            float(gain_dbfs),
            float(duration_seconds),
            channel_mask,
        ),
    )


def sine_parameters(value: FxCustom) -> tuple[float, float, float, int]:
    if value.plugin_id != WWISE_SINE_PLUGIN_ID:
        raise UnsupportedShape(
            f"FxCustom is not Wwise Sine: 0x{value.plugin_id:08x}"
        )
    if len(value.parameters) != 16:
        raise UnsupportedShape(
            f"Wwise Sine parameter block must be 16 bytes (got {len(value.parameters)})"
        )
    frequency_hz, gain_dbfs, duration_seconds, channel_mask = struct.unpack(
        "<fffI", value.parameters
    )
    authored_sine_fx(
        value.object_id,
        frequency_hz=frequency_hz,
        gain_dbfs=gain_dbfs,
        duration_seconds=duration_seconds,
        channel_mask=channel_mask,
    )
    return frequency_hz, gain_dbfs, duration_seconds, channel_mask


def parse_action(body: bytes) -> Action:
    if len(body) != 18:
        raise UnsupportedShape(f"only minimal 18-byte actions are modeled (got {len(body)})")
    action = Action(*struct.unpack("<IHI4BI", body))
    if action.action_type not in (ACTION_PLAY, ACTION_STOP):
        raise UnsupportedShape(
            f"only Play/Stop are modeled (type=0x{action.action_type:04x})"
        )
    return action


def serialize_action(value: Action) -> bytes:
    if value.action_type not in (ACTION_PLAY, ACTION_STOP):
        raise UnsupportedShape("only Play/Stop are modeled")
    return struct.pack("<IHI4BI", *dataclasses.astuple(value))


def parse_event(body: bytes) -> Event:
    cur = Cursor(body)
    object_id = cur.u32()
    action_ids = tuple(cur.u32() for _ in range(cur.u32()))
    cur.exact()
    return Event(object_id, action_ids)


def serialize_event(value: Event) -> bytes:
    return struct.pack("<II", value.object_id, len(value.action_ids)) + b"".join(
        struct.pack("<I", action_id) for action_id in value.action_ids
    )


def parse_random_sequence_container(body: bytes) -> RandomSequenceContainer:
    cur = Cursor(body)
    object_id = cur.u32()
    node = parse_node(cur)
    (
        loop_count,
        loop_mod_min,
        loop_mod_max,
        transition_time_raw,
        transition_time_mod_min_raw,
        transition_time_mod_max_raw,
        avoid_repeat_count,
        transition_mode,
        random_mode,
        mode,
        bit_vector,
    ) = cur.unpack("<hhhIIIHBBBB")
    children = tuple(cur.u32() for _ in range(cur.u32()))
    playlist = tuple(
        PlaylistItem(*cur.unpack("<II")) for _ in range(cur.u16())
    )
    cur.exact()
    return RandomSequenceContainer(
        object_id,
        node,
        loop_count,
        loop_mod_min,
        loop_mod_max,
        transition_time_raw,
        transition_time_mod_min_raw,
        transition_time_mod_max_raw,
        avoid_repeat_count,
        transition_mode,
        random_mode,
        mode,
        bit_vector,
        children,
        playlist,
    )


def serialize_random_sequence_container(value: RandomSequenceContainer) -> bytes:
    if len(value.playlist) > 0xFFFF:
        raise ValueError("v113 playlist count exceeds uint16")
    parts = [
        struct.pack("<I", value.object_id),
        serialize_node(value.node),
        struct.pack(
            "<hhhIIIHBBBB",
            value.loop_count,
            value.loop_mod_min,
            value.loop_mod_max,
            value.transition_time_raw,
            value.transition_time_mod_min_raw,
            value.transition_time_mod_max_raw,
            value.avoid_repeat_count,
            value.transition_mode,
            value.random_mode,
            value.mode,
            value.bit_vector,
        ),
        struct.pack("<I", len(value.children)),
    ]
    parts.extend(struct.pack("<I", child_id) for child_id in value.children)
    parts.append(struct.pack("<H", len(value.playlist)))
    parts.extend(
        struct.pack("<II", item.play_id, item.weight) for item in value.playlist
    )
    return b"".join(parts)


def parse_attenuation(body: bytes) -> Attenuation:
    cur = Cursor(body)
    object_id = cur.u32()
    cone_enabled = cur.u8()
    if cone_enabled not in (0, 1):
        raise ParseError(f"invalid cone flag {cone_enabled}")
    cone = tuple(cur.u32() for _ in range(5)) if cone_enabled else None
    selectors = tuple(cur.u8() for _ in range(7))
    curves = []
    for _ in range(cur.u8()):
        scaling = cur.u8()
        points = tuple(
            AttenuationPoint(cur.u32(), cur.u32(), cur.u32())
            for _ in range(cur.u16())
        )
        curves.append(AttenuationCurve(scaling, points))
    rtpc_count = cur.u16()
    if rtpc_count:
        raise UnsupportedShape(
            f"attenuation RTPC records are not locally attested (count={rtpc_count})"
        )
    cur.exact()
    return Attenuation(object_id, cone, selectors, tuple(curves))


def serialize_attenuation(value: Attenuation) -> bytes:
    if len(value.curve_to_use) != 7:
        raise ValueError("attenuation requires seven selectors")
    parts = [struct.pack("<IB", value.object_id, int(value.cone_raw is not None))]
    if value.cone_raw is not None:
        if len(value.cone_raw) != 5:
            raise ValueError("cone requires five raw float words")
        parts.extend(struct.pack("<I", word) for word in value.cone_raw)
    parts.extend((bytes(value.curve_to_use), struct.pack("<B", len(value.curves))))
    for curve in value.curves:
        parts.append(struct.pack("<BH", curve.scaling, len(curve.points)))
        parts.extend(
            struct.pack("<III", point.raw_from, point.raw_to, point.interpolation)
            for point in curve.points
        )
    parts.append(struct.pack("<H", 0))
    return b"".join(parts)


def _f32_word(value: float) -> int:
    return struct.unpack("<I", struct.pack("<f", value))[0]


def authored_attenuation(
    object_id: int,
    terminal_distance: float = 1600.0,
) -> Attenuation:
    if not math.isfinite(terminal_distance) or terminal_distance <= 0:
        raise ValueError("terminal distance must be positive and finite")
    curve = AttenuationCurve(
        2,
        (
            AttenuationPoint(_f32_word(0.0), _f32_word(0.0), 5),
            AttenuationPoint(
                _f32_word(terminal_distance),
                _f32_word(-1.0),
                4,
            ),
        ),
    )
    return Attenuation(
        object_id,
        None,
        (0, 0, 0, 255, 255, 255, 255),
        (curve,),
    )


def authored_node(
    output_bus_id: int,
    attenuation_id: int | None = None,
    *,
    parent_id: int = 0,
    gain_db: float | None = None,
    gain_range_db: tuple[float, float] | None = None,
    pitch_cents: float | None = None,
    pitch_range_cents: tuple[float, float] | None = None,
    loop_count: int | None = None,
) -> NodeBase:
    if (
        loop_count is not None
        and (
            isinstance(loop_count, bool)
            or not isinstance(loop_count, int)
            or not 0 <= loop_count <= 32767
        )
    ):
        raise ValueError("loop count must be an integer in [0, 32767]")

    properties = []
    if gain_db is not None:
        properties.append(Property(0, _f32_word(gain_db)))
    if pitch_cents is not None:
        properties.append(Property(2, _f32_word(pitch_cents)))
    if loop_count is not None:
        properties.append(Property(PROP_LOOP_COUNT, loop_count))

    ranged_properties = []
    if gain_range_db is not None:
        gain_minimum, gain_maximum = gain_range_db
        ranged_properties.append(
            RangedProperty(
                0,
                _f32_word(gain_minimum),
                _f32_word(gain_maximum),
            )
        )
    if pitch_range_cents is not None:
        pitch_minimum, pitch_maximum = pitch_range_cents
        ranged_properties.append(
            RangedProperty(
                2,
                _f32_word(pitch_minimum),
                _f32_word(pitch_maximum),
            )
        )

    return NodeBase(
        InitialFx(0, None, ()),
        0,
        output_bus_id,
        parent_id,
        0,
        tuple(properties),
        tuple(ranged_properties),
        (
            Positioning(0xD9, 0x01, attenuation_id)
            if attenuation_id is not None
            else Positioning(0xC0)
        ),
        Aux(0, ()),
        Advanced(0, 0, 0, 0, 0),
        (),
        (),
    )


def chunk(tag: bytes, payload: bytes) -> bytes:
    if len(tag) != 4:
        raise ValueError("bank chunk tag must be four bytes")
    return tag + struct.pack("<I", len(payload)) + payload


def hirc_object(object_type: int, body: bytes) -> bytes:
    return struct.pack("<BI", object_type, len(body)) + body


def walk_bank(raw: bytes) -> tuple[tuple[bytes, bytes], ...]:
    cur = Cursor(raw)
    chunks = []
    while cur.offset < len(raw):
        tag = cur.take(4)
        payload = cur.take(cur.u32())
        chunks.append((tag, payload))
    cur.exact()
    return tuple(chunks)


def parse_hirc(payload: bytes):
    cur = Cursor(payload)
    objects = []
    parsers = {
        T_SOUND: parse_sound,
        T_ACTION: parse_action,
        T_EVENT: parse_event,
        T_RANDOM_SEQUENCE_CONTAINER: parse_random_sequence_container,
        T_ATTENUATION: parse_attenuation,
        T_FX_CUSTOM: parse_fx_custom,
        T_ENVELOPE: parse_envelope,
    }
    for _ in range(cur.u32()):
        object_type = cur.u8()
        body = cur.take(cur.u32())
        parser = parsers.get(object_type)
        objects.append((object_type, parser(body) if parser else body, body))
    cur.exact()
    return tuple(objects)


def serialize_typed(object_type: int, value) -> bytes:
    serializers = {
        T_SOUND: serialize_sound,
        T_ACTION: serialize_action,
        T_EVENT: serialize_event,
        T_RANDOM_SEQUENCE_CONTAINER: serialize_random_sequence_container,
        T_ATTENUATION: serialize_attenuation,
        T_FX_CUSTOM: serialize_fx_custom,
        T_ENVELOPE: serialize_envelope,
    }
    try:
        serializer = serializers[object_type]
    except KeyError as exc:
        raise UnsupportedShape(f"unsupported HIRC type {object_type}") from exc
    return serializer(value)


# --------------------------------------------------------------------------
# Switch containers (6) and actor-mixers (7), added for the Eternal port.
# Layout proof: byte-exact round trip of every shipped v113 object of these
# kinds (.re-discipline/archive/snapmap-plus-1-0-v1/work/TY7/scripts/v113_corpus.py).

T_SWITCH_CONTAINER = 6
T_ACTOR_MIXER = 7


@dataclasses.dataclass(frozen=True)
class SwitchParam:
    node_id: int
    bits1: int
    bits2: int
    fade_out_raw: int
    fade_in_raw: int


@dataclasses.dataclass(frozen=True)
class SwitchContainer:
    object_id: int
    node: NodeBase
    group_type: int
    group_id: int
    default_switch: int
    continuous_validation: int
    children: tuple[int, ...]
    switch_groups: tuple[tuple[int, tuple[int, ...]], ...]
    switch_params: tuple[SwitchParam, ...]


@dataclasses.dataclass(frozen=True)
class ActorMixer:
    object_id: int
    node: NodeBase
    children: tuple[int, ...]


@dataclasses.dataclass(frozen=True)
class PlainLayer:
    """Playable type 9 container without layer curves or RTPC assignments."""
    object_id: int
    node: NodeBase
    children: tuple[int, ...]


def serialize_plain_layer(value: PlainLayer) -> bytes:
    # 958 shipped v113 objects carry just this child list and zero layer count.
    # The source v135 continuous-validation byte is absent on the target.
    return (struct.pack("<I", value.object_id) + serialize_node(value.node)
            + struct.pack("<I", len(value.children))
            + b"".join(struct.pack("<I", child) for child in value.children)
            + struct.pack("<I", 0))


def parse_switch_container(body: bytes) -> SwitchContainer:
    cur = Cursor(body)
    object_id = cur.u32()
    node = parse_node(cur)
    group_type = cur.u8()
    group_id = cur.u32()
    default_switch = cur.u32()
    continuous = cur.u8()
    children = tuple(cur.u32() for _ in range(cur.u32()))
    groups = tuple(
        (cur.u32(), tuple(cur.u32() for _ in range(cur.u32())))
        for _ in range(cur.u32())
    )
    params = tuple(
        SwitchParam(cur.u32(), cur.u8(), cur.u8(), cur.u32(), cur.u32())
        for _ in range(cur.u32())
    )
    cur.exact()
    return SwitchContainer(object_id, node, group_type, group_id, default_switch, continuous,
                           children, groups, params)


def serialize_switch_container(value: SwitchContainer) -> bytes:
    parts = [struct.pack("<I", value.object_id), serialize_node(value.node),
             struct.pack("<BIIB", value.group_type, value.group_id, value.default_switch,
                         value.continuous_validation),
             struct.pack("<I", len(value.children))]
    parts.extend(struct.pack("<I", c) for c in value.children)
    parts.append(struct.pack("<I", len(value.switch_groups)))
    for switch_id, nodes in value.switch_groups:
        parts.append(struct.pack("<II", switch_id, len(nodes)))
        parts.extend(struct.pack("<I", n) for n in nodes)
    parts.append(struct.pack("<I", len(value.switch_params)))
    parts.extend(struct.pack("<IBBII", p.node_id, p.bits1, p.bits2, p.fade_out_raw, p.fade_in_raw)
                 for p in value.switch_params)
    return b"".join(parts)


def parse_actor_mixer(body: bytes) -> ActorMixer:
    cur = Cursor(body)
    object_id = cur.u32()
    node = parse_node(cur)
    children = tuple(cur.u32() for _ in range(cur.u32()))
    cur.exact()
    return ActorMixer(object_id, node, children)


def serialize_actor_mixer(value: ActorMixer) -> bytes:
    return (struct.pack("<I", value.object_id) + serialize_node(value.node)
            + struct.pack("<I", len(value.children))
            + b"".join(struct.pack("<I", c) for c in value.children))


# --------------------------------------------------------------------------
# Full v113 Actions: Play (0x04xx), Stop (0x01xx) and Seek (0x1Exx) with
# any property bundle.  Layout proof: byte-exact
# round trip over every shipped Action of these families (TY7 v113_corpus.py).

@dataclasses.dataclass(frozen=True)
class ActionFull:
    object_id: int
    action_type: int
    target_id: int
    is_bus: int
    properties: tuple[Property, ...]
    ranged_properties: tuple[RangedProperty, ...]
    fade_curve: int | None = None          # Play, Stop
    bank_id: int | None = None             # Play
    seek_relative: int | None = None       # Seek
    seek_raw: tuple[int, int, int] | None = None   # value, min, max (f32 words)
    seek_snap: int | None = None
    exceptions: tuple[tuple[int, int], ...] = ()   # Stop, Seek


_FULL_FAMILIES = (0x0100, 0x0400, 0x1E00)


def parse_action_full(body: bytes) -> ActionFull:
    cur = Cursor(body)
    object_id = cur.u32()
    action_type = cur.u16()
    target = cur.u32()
    is_bus = cur.u8()
    props, ranged = _parse_properties(cur)
    family = action_type & 0xFF00
    if family not in _FULL_FAMILIES:
        raise UnsupportedShape(f"action family 0x{family:04x} is not modeled")
    fields: dict = {}
    if family == 0x0400:
        fields["fade_curve"] = cur.u8()
        fields["bank_id"] = cur.u32()
    elif family == 0x1E00:
        fields["seek_relative"] = cur.u8()
        fields["seek_raw"] = (cur.u32(), cur.u32(), cur.u32())
        fields["seek_snap"] = cur.u8()
        fields["exceptions"] = tuple((cur.u32(), cur.u8()) for _ in range(cur.u32()))
    else:
        fields["fade_curve"] = cur.u8()
        fields["exceptions"] = tuple((cur.u32(), cur.u8()) for _ in range(cur.u32()))
    cur.exact()
    return ActionFull(object_id, action_type, target, is_bus, props, ranged, **fields)


def serialize_action_full(value: ActionFull) -> bytes:
    family = value.action_type & 0xFF00
    if family not in _FULL_FAMILIES:
        raise UnsupportedShape(f"action family 0x{family:04x} is not modeled")
    parts = [struct.pack("<IHIB", value.object_id, value.action_type, value.target_id, value.is_bus),
             _serialize_properties(value.properties, value.ranged_properties)]
    if family == 0x0400:
        parts.append(struct.pack("<BI", value.fade_curve, value.bank_id))
    elif family == 0x1E00:
        parts.append(struct.pack("<BIIIB", value.seek_relative, *value.seek_raw, value.seek_snap))
        parts.append(struct.pack("<I", len(value.exceptions)))
        parts.extend(struct.pack("<IB", *e) for e in value.exceptions)
    else:
        parts.append(struct.pack("<BI", value.fade_curve, len(value.exceptions)))
        parts.extend(struct.pack("<IB", *e) for e in value.exceptions)
    return b"".join(parts)
