from __future__ import annotations

import hashlib
import json
import struct
from dataclasses import replace
from pathlib import Path

import pytest

from mounts.sdk.doom2016.sound import hirc_v113 as v
from mounts.sdk.local_paths import resolve_local_path


FIXTURE_ROOT = Path(__file__).resolve().parents[5] / "tests" / "fixtures" / "sound" / "v113_donor_free"


def _f32_word(value):
    return struct.unpack("<I", struct.pack("<f", value))[0]


def _random_sequence_container():
    object_id = 0x10203040
    node = replace(
        v.authored_node(v.fnv1_32("sfx_npc_foley"), 0x50607080),
        direct_parent_id=0x90A0B0C0,
    )
    return v.RandomSequenceContainer(
        object_id,
        node,
        -1,
        -2,
        3,
        _f32_word(1000.0),
        _f32_word(-250.0),
        _f32_word(500.0),
        1,
        2,
        1,
        0,
        0x13,
        (0x11111111, 0x22222222),
        (
            v.PlaylistItem(0x22222222, 30000),
            v.PlaylistItem(0x11111111, 20000),
        ),
    )


def test_bus_ids_match_installed_init_bus_correlation():
    assert v.fnv1_32("ui") == 0x5C770DB7
    assert v.fnv1_32("sfx_npc_foley") == 0xD47036EA
    assert v.fnv1_32("sfx_npc_weapon") == 0x5D6E1CF1
    assert v.fnv1_32("sfx_fx") == 0xF53CC803


def test_authored_type14_round_trips():
    original = v.authored_attenuation(0x12345678, 1600.0)
    body = v.serialize_attenuation(original)

    assert len(body) == 42
    assert v.serialize_attenuation(v.parse_attenuation(body)) == body


def test_authored_3d_embedded_sound_round_trips():
    node = v.authored_node(v.fnv1_32("sfx_npc_foley"), 0x10203040)
    sound = v.Sound(1, 0x00020001, 0, 2, 300, 0, node)
    body = v.serialize_sound(sound)

    parsed = v.parse_sound(body)
    assert v.serialize_sound(parsed) == body
    assert parsed.node.positioning == v.Positioning(0xD9, 1, 0x10203040)


def test_source_plugin_sound_extension_round_trips_before_node_base():
    node = v.authored_node(
        0,
        None,
        parent_id=0x10203040,
        gain_db=-12.0,
        pitch_range_cents=(-5.0, 5.0),
    )
    sound = v.Sound(
        0x11111111,
        v.WWISE_SINE_PLUGIN_ID,
        0,
        0x22222222,
        0,
        0,
        node,
        b"",
    )

    body = v.serialize_sound(sound)

    assert body[:18] == struct.pack(
        "<IIBIIB",
        sound.object_id,
        sound.plugin_id,
        sound.stream_type,
        sound.source_id,
        0,
        0,
    )
    assert body[18:22] == struct.pack("<I", 0)
    assert body[22:] == v.serialize_node(node)
    assert v.parse_sound(body) == sound
    assert v.serialize_sound(v.parse_sound(body)) == body


def test_source_plugin_sound_extension_bytes_are_length_prefixed_and_strict():
    node = v.authored_node(v.fnv1_32("sfx_fx"))
    sound = v.Sound(
        1,
        v.WWISE_SINE_PLUGIN_ID,
        0,
        2,
        0,
        0,
        node,
        b"\x10\x20\x30\x40",
    )

    body = v.serialize_sound(sound)

    assert body[18:26] == struct.pack("<I", 4) + b"\x10\x20\x30\x40"
    assert v.parse_sound(body) == sound
    with pytest.raises(v.ParseError, match="truncated"):
        v.parse_sound(body[:22] + b"\x00" + body[26:])


def test_media_sound_rejects_source_plugin_extension():
    sound = v.Sound(
        1,
        0x00020001,
        0,
        2,
        3,
        0,
        v.authored_node(v.fnv1_32("sfx_fx")),
        b"\x00",
    )

    with pytest.raises(ValueError, match="source plug-in extension"):
        v.serialize_sound(sound)


def test_static_v113_sine_fxcustom_round_trips_exact_fixture():
    fx = v.authored_sine_fx(
        134064682,
        frequency_hz=40.0,
        gain_dbfs=-12.0,
        duration_seconds=1.0,
        channel_mask=8,
    )
    body = v.serialize_fx_custom(fx)

    assert body.hex() == (
        "2aaafd07020064001000000000002042000040c10000803f"
        "080000000000000000"
    )
    assert len(body) == 33
    assert v.parse_fx_custom(body) == fx
    assert v.serialize_typed(v.T_FX_CUSTOM, fx) == body
    payload = struct.pack("<I", 1) + v.hirc_object(v.T_FX_CUSTOM, body)
    assert v.parse_hirc(payload) == ((v.T_FX_CUSTOM, fx, body),)


def test_static_v113_fxcustom_rejects_nonzero_tail_and_trailing_bytes():
    body = bytearray(v.serialize_fx_custom(v.authored_sine_fx(1)))

    body[-5] = 1
    with pytest.raises(v.UnsupportedShape, match="plug-in media"):
        v.parse_fx_custom(bytes(body))

    clean = v.serialize_fx_custom(v.authored_sine_fx(1))
    with pytest.raises(v.ParseError, match="trailing bytes"):
        v.parse_fx_custom(clean + b"\x00")


@pytest.mark.parametrize(
    ("kwargs", "message"),
    [
        ({"frequency_hz": 0.0}, "frequency"),
        ({"gain_dbfs": float("nan")}, "gain"),
        ({"duration_seconds": 0.0}, "duration"),
        ({"channel_mask": 0}, "channel mask"),
    ],
)
def test_authored_sine_fx_rejects_invalid_parameters(kwargs, message):
    with pytest.raises(ValueError, match=message):
        v.authored_sine_fx(1, **kwargs)


def test_authored_node_supports_parent_gain_pitch_range_and_non_spatial_output():
    node = v.authored_node(
        v.fnv1_32("sfx_npc_foley"),
        None,
        parent_id=0x10203040,
        gain_db=-6.0,
        gain_range_db=(-2.0, 3.0),
        pitch_cents=-300.0,
        pitch_range_cents=(-100.0, 50.0),
    )

    assert node.direct_parent_id == 0x10203040
    assert node.properties == (
        v.Property(0, _f32_word(-6.0)),
        v.Property(2, _f32_word(-300.0)),
    )
    assert node.ranged_properties == (
        v.RangedProperty(0, _f32_word(-2.0), _f32_word(3.0)),
        v.RangedProperty(2, _f32_word(-100.0), _f32_word(50.0)),
    )
    assert node.positioning == v.Positioning(0xC0)

    body = v.serialize_node(node)
    cur = v.Cursor(body)
    assert v.parse_node(cur) == node
    cur.exact()


def test_authored_node_supports_infinite_sound_loop_property():
    node = v.authored_node(
        v.fnv1_32("sfx_npc_weapon"),
        0x10203040,
        loop_count=0,
    )

    assert node.properties == (v.Property(v.PROP_LOOP_COUNT, 0),)
    body = v.serialize_node(node)
    cur = v.Cursor(body)
    assert v.parse_node(cur) == node
    cur.exact()


@pytest.mark.parametrize("loop_count", [-1, 32768, True])
def test_authored_node_rejects_invalid_sound_loop_count(loop_count):
    with pytest.raises(ValueError, match="loop count"):
        v.authored_node(
            v.fnv1_32("sfx_npc_weapon"),
            0x10203040,
            loop_count=loop_count,
        )


def test_random_sequence_container_round_trips_every_named_field():
    original = _random_sequence_container()
    body = v.serialize_random_sequence_container(original)

    fixed_offset = 4 + len(v.serialize_node(original.node))
    expected_tail = (
        struct.pack(
            "<hhhIIIHBBBB",
            -1,
            -2,
            3,
            _f32_word(1000.0),
            _f32_word(-250.0),
            _f32_word(500.0),
            1,
            2,
            1,
            0,
            0x13,
        )
        + struct.pack("<III", 2, 0x11111111, 0x22222222)
        + struct.pack(
            "<HIIII",
            2,
            0x22222222,
            30000,
            0x11111111,
            20000,
        )
    )
    assert body[fixed_offset:] == expected_tail

    parsed = v.parse_random_sequence_container(body)
    assert parsed == original
    assert v.serialize_random_sequence_container(parsed) == body
    assert v.serialize_typed(v.T_RANDOM_SEQUENCE_CONTAINER, parsed) == body


def test_random_sequence_container_is_typed_in_hirc_and_rejects_trailing_bytes():
    original = _random_sequence_container()
    body = v.serialize_random_sequence_container(original)
    payload = struct.pack("<I", 1) + v.hirc_object(
        v.T_RANDOM_SEQUENCE_CONTAINER, body
    )

    assert v.parse_hirc(payload) == (
        (v.T_RANDOM_SEQUENCE_CONTAINER, original, body),
    )
    with pytest.raises(v.ParseError, match="trailing bytes"):
        v.parse_random_sequence_container(body + b"\x00")


@pytest.mark.parametrize(
    ("action_type", "bank_id"),
    [(v.ACTION_PLAY, 3), (v.ACTION_STOP, 0)],
)
def test_minimal_play_and_stop_actions_round_trip(action_type, bank_id):
    action = v.Action(1, action_type, 2, 0, 0, 0, 4, bank_id)
    body = v.serialize_action(action)

    assert len(body) == 18
    assert v.serialize_action(v.parse_action(body)) == body


def test_multi_action_event_round_trips():
    event = v.Event(1, (2, 3))
    body = v.serialize_event(event)

    assert v.serialize_event(v.parse_event(body)) == body


def test_supported_parsers_reject_trailing_bytes():
    attenuation = v.serialize_attenuation(v.authored_attenuation(1, 1600.0))
    event = v.serialize_event(v.Event(1, (2,)))

    with pytest.raises(v.ParseError, match="trailing bytes"):
        v.parse_attenuation(attenuation + b"\x00")
    with pytest.raises(v.ParseError, match="trailing bytes"):
        v.parse_event(event + b"\x00")


def test_unsupported_shapes_fail_closed():
    action = bytearray(v.serialize_action(v.Action(1, v.ACTION_PLAY, 2, 0, 0, 0, 4, 3)))
    struct.pack_into("<H", action, 4, 0x9999)

    with pytest.raises(v.UnsupportedShape, match="Play/Stop"):
        v.parse_action(bytes(action))


def test_donor_free_fixture_hash_and_supported_graph_readback():
    ledger = json.loads((FIXTURE_ROOT / "ledger.json").read_text(encoding="utf-8"))
    raw = (FIXTURE_ROOT / ledger["file"]).read_bytes()

    assert len(raw) == 2987
    assert hashlib.sha256(raw).hexdigest() == (
        "05341f8139675d97ab848d7555df2ceea768a1a0224090e43caff5f6e085a25f"
    )
    assert ledger["hirc_source"] == "field-authored; no shipped HIRC body copied"

    chunks = v.walk_bank(raw)
    assert [tag for tag, _ in chunks] == [b"BKHD", b"DIDX", b"DATA", b"HIRC"]
    objects = v.parse_hirc(dict(chunks)[b"HIRC"])
    assert [item[0] for item in objects] == [v.T_SOUND, v.T_ATTENUATION, v.T_ACTION, v.T_EVENT]
    assert all(v.serialize_typed(kind, value) == body for kind, value, body in objects)

    by_id = {value.object_id: (kind, value) for kind, value, _ in objects}
    event = by_id[int(ledger["ids"]["event"], 16)][1]
    action = by_id[event.action_ids[0]][1]
    sound = by_id[action.target_id][1]

    assert sound.source_id == int(ledger["ids"]["wem"], 16)
    assert sound.node.positioning.attenuation_id == int(ledger["ids"]["attenuation"], 16)


def test_independent_reader_follows_an_envelope_driving_a_generator():
    from mounts.sdk.doom2016.sound.bank_check import parse_bank

    envelope = v.Envelope(8, (v.Property(9, 1),), (v.RangedProperty(10, 2, 4),))
    curve = v.Rtpc(8, 2, 0, 1, 99, 0, (v.GraphPoint(0, 0, 4),))
    plugin = v.FxCustom(5, 0x640002, b"x", (curve,))
    objects = v.hirc_object(22, v.serialize_envelope(envelope)) + v.hirc_object(19, v.serialize_fx_custom(plugin))
    payload = struct.pack("<I", 2) + objects
    raw = b"BKHD" + struct.pack("<I8I", 32, 113, 0, 0, 0, 0, 0, 0, 0)
    bank = parse_bank(raw + b"HIRC" + struct.pack("<I", len(payload)) + payload)
    assert bank["objs"][5]["modulators"] == [8]
    assert bank["objs"][8]["type"] == 22


@pytest.mark.mounted
def test_selected_local_cacodemon_sound_round_trips_when_corpus_is_available():
    try:
        doom_install = resolve_local_path("DOOM_INSTALL")
    except RuntimeError:
        pytest.skip("local DOOM install unavailable")
    bank_path = Path(doom_install) / "base/sound/soundbanks/pc/doom_monsters.bnk"
    if not bank_path.exists():
        pytest.skip("local DOOM bank unavailable")

    hirc = dict(v.walk_bank(bank_path.read_bytes()))[b"HIRC"]
    cur = v.Cursor(hirc)
    bodies = {}
    for _ in range(cur.u32()):
        object_type = cur.u8()
        body = cur.take(cur.u32())
        bodies[(object_type, struct.unpack_from("<I", body)[0])] = body
    cur.exact()

    event_id = v.fnv1_32("Play_caco_Idle")
    event = v.parse_event(bodies[(v.T_EVENT, event_id)])
    action = v.parse_action(bodies[(v.T_ACTION, event.action_ids[0])])
    sound_body = bodies[(v.T_SOUND, action.target_id)]
    sound = v.parse_sound(sound_body)

    assert v.serialize_sound(sound) == sound_body
    assert sound.node.output_bus_id == v.fnv1_32("sfx_npc_foley")
    assert sound.node.positioning.bits == 0xD9
    assert sound.node.positioning.bits_3d == 1
    assert sound.node.positioning.attenuation_id == 0x06AD7BCB

    envelope_body = next(body for (kind, _), body in bodies.items() if kind == v.T_ENVELOPE)
    envelope = v.parse_envelope(envelope_body)
    assert {p.property_id for p in envelope.properties} == {0, 9, 10, 11, 12, 14}
    assert v.serialize_envelope(envelope) == envelope_body
