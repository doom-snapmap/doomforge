from __future__ import annotations

from dataclasses import replace
import hashlib
import json
import struct

import pytest

from mounts.doom_eternal.eternal.read.audio import ACTION_PLAY, HIRC_ACTOR_MIXER, HIRC_ACTION, HIRC_EVENT, HIRC_RANDOM_SEQUENCE, HIRC_SOUND, HIRC_SWITCH, EternalAudioError, parse_embedded_hirc_v135, parse_soundmetadata_v23, recover_audio_graph, recover_audio_graph_from_authorities, resolve_snd_media
from mounts.sdk.doom2016.sound.fnv import fnv1_32


BANK_ID = 0x12345678
EVENT_NAME = "Play_probe_layered"
EVENT_ID = fnv1_32(EVENT_NAME)


def _chunk(tag: bytes, payload: bytes) -> bytes:
    return tag + struct.pack("<I", len(payload)) + payload


def _hirc_object(object_type: int, object_id: int, body: bytes) -> bytes:
    payload = struct.pack("<I", object_id) + body
    return bytes([object_type]) + struct.pack("<I", len(payload)) + payload


def _bank(
    objects: list[bytes],
    *,
    bank_id: int = BANK_ID,
    version: int = 135,
) -> bytes:
    hirc = struct.pack("<I", len(objects)) + b"".join(objects)
    return (
        _chunk(b"BKHD", struct.pack("<II", version, bank_id))
        + _chunk(b"STID", b"synthetic")
        + _chunk(b"HIRC", hirc)
    )


def _pck(*banks: bytes) -> bytes:
    return b"synthetic-pck-prefix" + b"".join(banks)


def _sound_body(
    source_id: int,
    *,
    plugin_id: int = 0x00010001,
    stream_type: int = 2,
    in_memory_media_size: int = 4096,
) -> bytes:
    return struct.pack(
        "<IBII",
        plugin_id,
        stream_type,
        source_id,
        in_memory_media_size,
    )


def _action_body(action_type: int, target_id: int) -> bytes:
    return struct.pack("<HI", action_type, target_id)


def _event_body(*action_ids: int) -> bytes:
    return bytes([len(action_ids)]) + struct.pack(
        f"<{len(action_ids)}I", *action_ids
    )


def _ranseq_body(*children: int) -> bytes:
    playlist = b"".join(
        struct.pack("<II", child, 50000) for child in children
    )
    return (
        struct.pack("<HBBBB", 1, 0, 0, 0, 0)
        + struct.pack("<I", len(children))
        + struct.pack(f"<{len(children)}I", *children)
        + struct.pack("<H", len(children))
        + playlist
    )


def _metadata_event(
    name: str,
    *,
    media_ids: tuple[int, ...] = (),
    bank_ids: tuple[int, ...] = (BANK_ID,),
    tail_b: tuple[int, ...] = (0, 43, 2835),
) -> bytes:
    encoded = name.encode("ascii")
    return (
        struct.pack("<II", fnv1_32(name), len(encoded))
        + encoded
        + struct.pack("<fHII", 100.0, 0x0100, 0, 0)
        + struct.pack("<I", len(media_ids))
        + struct.pack(f"<{len(media_ids)}I", *media_ids)
        + struct.pack("<I", len(bank_ids))
        + struct.pack(f"<{len(bank_ids)}I", *bank_ids)
        + struct.pack("<I", len(tail_b))
        + struct.pack(f"<{len(tail_b)}I", *tail_b)
    )


def _metadata(*records: bytes, version: int = 23) -> bytes:
    return struct.pack("<I", version) + b"\x00" * 12 + b"".join(records)


def _snd(entries: list[tuple[int, bytes]]) -> bytes:
    header = b"SND!" + b"\x00" * 28
    record_start = len(header)
    payload_start = record_start + 32 * len(entries)
    records = bytearray()
    payloads = bytearray()
    for source_id, payload in entries:
        offset = payload_start + len(payloads)
        records += struct.pack(
            "<HH7I",
            0,
            0,
            0,
            0,
            0,
            source_id,
            len(payload),
            offset,
            len(payload) * 4,
        )
        payloads += payload
    return header + bytes(records) + bytes(payloads)


def _opus(label: int) -> bytes:
    return b"OggS" + bytes([label]) * 20


def _wem(label: int) -> bytes:
    body = b"WAVEfmt " + bytes([label]) * 20
    return b"RIFF" + struct.pack("<I", len(body)) + body


def _complete_inputs(*, extra_objects: tuple[bytes, ...] = ()):
    objects = [
        _hirc_object(HIRC_SOUND, 101, _sound_body(1001)),
        _hirc_object(HIRC_SOUND, 102, _sound_body(1002)),
        _hirc_object(
            HIRC_RANDOM_SEQUENCE,
            201,
            _ranseq_body(101, 102),
        ),
        _hirc_object(
            HIRC_SOUND,
            103,
            _sound_body(
                2001,
                plugin_id=0x00640002,
                stream_type=0,
                in_memory_media_size=0,
            ),
        ),
        _hirc_object(0x11, 2001, b"opaque-plugin-parameters"),
        _hirc_object(
            HIRC_ACTION,
            301,
            _action_body(ACTION_PLAY, 201),
        ),
        _hirc_object(
            HIRC_ACTION,
            302,
            _action_body(ACTION_PLAY, 103),
        ),
        _hirc_object(
            HIRC_EVENT,
            EVENT_ID,
            _event_body(301, 302),
        ),
        _hirc_object(0x63, 9001, b"unrelated-unknown-body"),
        *extra_objects,
    ]
    metadata = _metadata(
        _metadata_event(
            EVENT_NAME,
            media_ids=(1001, 1002),
        )
    )
    pck = _pck(_bank(objects))
    snd = _snd([(1001, _opus(1)), (1002, _opus(2))])
    return metadata, pck, snd


def _single_event_inputs(
    *,
    event_body: bytes,
    extra_objects: list[bytes],
    media_ids: tuple[int, ...] = (),
    snd_entries: list[tuple[int, bytes]] | None = None,
    bank_ids: tuple[int, ...] = (BANK_ID,),
):
    objects = [
        *extra_objects,
        _hirc_object(HIRC_EVENT, EVENT_ID, event_body),
    ]
    return (
        _metadata(
            _metadata_event(
                EVENT_NAME,
                media_ids=media_ids,
                bank_ids=bank_ids,
            )
        ),
        _pck(_bank(objects)),
        _snd(snd_entries or []),
    )


def _assert_json_ready(value):
    if value is None or type(value) in {bool, int, float, str}:
        return
    if type(value) is list:
        for item in value:
            _assert_json_ready(item)
        return
    assert type(value) is dict
    assert all(type(key) is str for key in value)
    for item in value.values():
        _assert_json_ready(item)


def test_complete_event_action_container_source_media_graph_is_receipted():
    metadata, pck, snd = _complete_inputs()

    first = recover_audio_graph(
        metadata,
        pck,
        snd,
        event_names=[EVENT_NAME],
    )
    second = recover_audio_graph(
        metadata,
        pck,
        snd,
        event_names=[EVENT_NAME.lower()],
    )

    assert first == second
    assert first["schema"] == "doomforge.eternal-audio-graph.v1"
    assert first["inputs"]["soundmetadata"] == {
        "byte_length": len(metadata),
        "sha256": hashlib.sha256(metadata).hexdigest(),
        "version": 23,
        "event_count": 1,
    }
    assert first["inputs"]["sfx_pck"]["sha256"] == hashlib.sha256(
        pck
    ).hexdigest()
    assert first["inputs"]["sfx_snd"] == {
        "byte_length": len(snd),
        "sha256": hashlib.sha256(snd).hexdigest(),
    }
    event = first["events"][0]
    assert event["metadata"]["canonical_name"] == EVENT_NAME.lower()
    assert event["resolution"] == {
        "metadata_media_ids": [1001, 1002],
        "metadata_media_reference_count": 2,
        "metadata_duplicate_media_reference_count": 0,
        "graph_media_ids": [1001, 1002],
        "metadata_only_media_ids": [],
        "metadata_only_media_count": 0,
        "metadata_only_media_disposition": (
            "metadata-only-direct-reference"
        ),
        "non_media_source_ids": [2001],
        "referenced_bank_ids": [BANK_ID],
        "unclassified_residual_count": 0,
    }
    assert [action["action_type"] for action in event["actions"]] == [
        ACTION_PLAY,
        ACTION_PLAY,
    ]
    container = event["actions"][0]["graph"]
    assert container["kind"] == "random_sequence"
    assert container["child_ids"] == [101, 102]
    assert [child["source"]["source_id"] for child in container["children"]] == [
        1001,
        1002,
    ]
    assert container["playlist"] == [
        {"play_id": 101, "weight": 50000},
        {"play_id": 102, "weight": 50000},
    ]
    plugin_source = event["actions"][1]["graph"]["source"]
    assert plugin_source["disposition"] == "non_media_plugin"
    assert plugin_source["plugin_object"]["object_type"] == 0x11
    assert [row["source_id"] for row in first["media"]] == [1001, 1002]
    assert all(row["record_length"] == 32 for row in first["media"])
    assert all(row["payload_sha256"] for row in first["media"])

    unknown = next(
        row
        for row in first["banks"][0]["objects"]
        if row["object_id"] == 9001
    )
    assert unknown["object_type"] == 0x63
    assert unknown["disposition"] == "typed_inert"
    for obj in first["banks"][0]["objects"]:
        record = pck[obj["record_offset"] : obj["record_offset"] + obj["record_length"]]
        assert obj["record_sha256"] == hashlib.sha256(record).hexdigest()
        assert obj["payload_offset"] == obj["record_offset"] + 5
        assert obj["body_offset"] == obj["payload_offset"] + 4
        assert obj["record_length"] == obj["payload_length"] + 5
    assert first["diagnostics"] == {
        "selected_event_count": 1,
        "resolved_action_count": 2,
        "resolved_media_count": 2,
        "classified_metadata_only_media_count": 0,
        "inventory_typed_inert_object_count": 2,
        "reachable_inert_record_count": 1,
        "unclassified_residual_count": 0,
    }
    _assert_json_ready(first)
    assert json.loads(json.dumps(first, sort_keys=True)) == first
    assert "raw_hex" not in json.dumps(first, sort_keys=True)


def test_canonical_slash_path_event_is_parsed_selected_and_receipted():
    event_name = "projectile/bullet_passby"
    event_id = fnv1_32(event_name)
    source_id = 1001
    metadata = _metadata(
        _metadata_event(event_name, media_ids=(source_id,))
    )
    pck = _pck(
        _bank(
            [
                _hirc_object(
                    HIRC_SOUND,
                    101,
                    _sound_body(source_id),
                ),
                _hirc_object(
                    HIRC_ACTION,
                    301,
                    _action_body(ACTION_PLAY, 101),
                ),
                _hirc_object(
                    HIRC_EVENT,
                    event_id,
                    _event_body(301),
                ),
            ]
        )
    )
    snd = _snd([(source_id, _opus(1))])

    graph = recover_audio_graph(
        metadata,
        pck,
        snd,
        event_names=[event_name.upper()],
    )

    assert graph["events"][0]["metadata"]["canonical_name"] == event_name


def test_streamed_riff_wem_codec_is_resolved_from_snd_exactly():
    source_id = 404029880
    payload = _wem(7)
    metadata = _metadata(
        _metadata_event(EVENT_NAME, media_ids=(source_id,))
    )
    pck = _pck(
        _bank(
            [
                _hirc_object(
                    HIRC_SOUND,
                    101,
                    _sound_body(source_id, plugin_id=0x00040001),
                ),
                _hirc_object(
                    HIRC_ACTION,
                    301,
                    _action_body(ACTION_PLAY, 101),
                ),
                _hirc_object(
                    HIRC_EVENT,
                    EVENT_ID,
                    _event_body(301),
                ),
            ]
        )
    )

    graph = recover_audio_graph(
        metadata,
        pck,
        _snd([(source_id, payload)]),
        event_names=[EVENT_NAME],
    )

    source = graph["events"][0]["actions"][0]["graph"]["source"]
    assert source["disposition"] == "resolved_sfx_snd_media"
    assert source["plugin_id"] == 0x00040001
    assert source["media"]["codec_framing"] == "riff_wem"
    assert source["media"]["payload_length"] == len(payload)
    assert graph["media"][0]["codec_framing"] == "riff_wem"


def test_riff_wem_declared_length_must_match_exact_snd_payload():
    malformed = bytearray(_wem(8))
    struct.pack_into("<I", malformed, 4, len(malformed))

    with pytest.raises(EternalAudioError) as raised:
        resolve_snd_media(
            _snd([(404029880, bytes(malformed))]),
            404029880,
            codec_framing="riff_wem",
        )

    assert raised.value.code == "snd_media_missing"


@pytest.mark.parametrize(
    "event_name",
    [
        "projectile//bullet_passby",
        "/projectile",
        "projectile/",
        "projectile-bullet",
        " projectile/bullet_passby",
        "projectile/bullet_passby ",
        "projectile/bull?t",
        "a" * 257,
    ],
)
def test_invalid_canonical_event_identities_fail_selection(event_name):
    metadata, pck, snd = _complete_inputs()

    with pytest.raises(EternalAudioError) as raised:
        recover_audio_graph(
            metadata,
            pck,
            snd,
            event_names=[event_name],
        )

    assert raised.value.code == "event_selection"


def test_global_set_state_validates_stmg_and_never_traverses_a_media_node_by_value():
    # The state value even collides with a real HIRC id. Only the Play reaches a Sound.
    from mounts.doom_eternal.eternal.read.audio.closure import build_closure

    metadata = _metadata(_metadata_event(EVENT_NAME, media_ids=(79863806,)))
    snd = _snd([(79863806, _opus(7))])

    def bank(group, value):
        hirc = _bank([
            _hirc_object(HIRC_SOUND, 101, _sound_body(79863806) + bytes(31)),  # source flags and empty NodeBase
            _hirc_object(HIRC_SOUND, 102, _sound_body(234567)),
            _hirc_object(HIRC_ACTION, 301, struct.pack("<HIBBBII", 0x1204, 102, 0, 0, 0, group, value)),
            _hirc_object(HIRC_ACTION, 302, struct.pack("<HIBBBBI", ACTION_PLAY, 101, 0, 0, 0, 4, BANK_ID)),
            _hirc_object(HIRC_EVENT, EVENT_ID, _event_body(301, 302)),
        ])
        settings = struct.pack("<fHH6I", 0, 8, 8, 1, 51, 2000, 0, 0, 0)
        return _pck(hirc.replace(b"STID", _chunk(b"STMG", settings) + b"STID", 1))

    pck = bank(51, 102)
    graph = recover_audio_graph(metadata, pck, snd, event_names=[EVENT_NAME])
    state, play = graph["events"][0]["actions"]
    assert state["disposition"] == "resolved_state_value"
    assert state["group_id"] == 51 and state["target_id"] == 102
    assert play["disposition"] == "resolved_play_target"
    closure = build_closure(pck, [EVENT_NAME])
    assert closure.objects[EVENT_ID]["actions"] == [301, 302]
    assert not closure.missing_objects and 102 not in closure.objects
    for invalid in (bank(52, 102), bank(51, 103)):
        with pytest.raises(EternalAudioError, match="STMG state"):
            recover_audio_graph(metadata, invalid, snd, event_names=[EVENT_NAME])


def test_stop_action_preserves_exact_target_and_media_with_stop_disposition():
    stop_name = "Stop_arachnotron_laser"
    stop_event_id = fnv1_32(stop_name)
    payload = _opus(9)
    metadata = _metadata(
        _metadata_event(stop_name, media_ids=(79863806,))
    )
    pck = _pck(
        _bank(
            [
                _hirc_object(
                    HIRC_SOUND,
                    101,
                    _sound_body(79863806),
                ),
                _hirc_object(
                    HIRC_ACTION,
                    301,
                    _action_body(0x0103, 101),
                ),
                _hirc_object(
                    HIRC_EVENT,
                    stop_event_id,
                    _event_body(301),
                ),
            ]
        )
    )
    snd = _snd([(79863806, payload), (79863806, payload)])

    graph = recover_audio_graph(
        metadata,
        pck,
        snd,
        event_names=[stop_name],
    )

    event = graph["events"][0]
    action = event["actions"][0]
    assert action["action_name"] == "stop"
    assert action["disposition"] == "resolved_stop_target"
    assert action["graph"]["kind"] == "sound"
    assert action["graph"]["source"]["source_id"] == 79863806
    assert action["graph"]["source"]["media"]["occurrence_count"] == 2
    assert event["resolution"]["metadata_media_ids"] == [79863806]
    assert event["resolution"]["graph_media_ids"] == [79863806]
    assert graph["diagnostics"]["unclassified_residual_count"] == 0


def test_inert_stop_family_action_traverses_sound_for_source_closure():
    stop_name = "Stop_arachnotron_laser"
    source_id = 862900274
    sound_id = 613314148
    action_id = 999923719
    metadata = _metadata(
        _metadata_event(stop_name, media_ids=(source_id,))
    )
    pck = _pck(
        _bank(
            [
                _hirc_object(
                    HIRC_SOUND,
                    sound_id,
                    _sound_body(source_id),
                ),
                _hirc_object(
                    HIRC_ACTION,
                    action_id,
                    _action_body(7683, sound_id),
                ),
                _hirc_object(
                    HIRC_EVENT,
                    fnv1_32(stop_name),
                    _event_body(action_id),
                ),
            ]
        )
    )
    snd = _snd([(source_id, _opus(10))])

    graph = recover_audio_graph(
        metadata,
        pck,
        snd,
        event_names=[stop_name],
        inert_action_types=[7683],
    )

    event = graph["events"][0]
    action = event["actions"][0]
    assert action["action_type"] == 7683
    assert action["disposition"] == "inert"
    assert action["target"]["object_id"] == sound_id
    assert action["target_graph"]["disposition"] == (
        "resolved_for_source_closure_without_action_semantics"
    )
    assert action["target_graph"]["graph"]["source"]["source_id"] == source_id
    assert event["resolution"]["metadata_media_ids"] == [source_id]
    assert event["resolution"]["graph_media_ids"] == [source_id]
    assert graph["diagnostics"]["unclassified_residual_count"] == 0


def test_selection_is_exact_and_never_uses_a_filename_style_prefix():
    metadata, pck, snd = _complete_inputs()

    with pytest.raises(EternalAudioError) as raised:
        recover_audio_graph(
            metadata,
            pck,
            snd,
            event_names=["Play_probe"],
        )

    assert raised.value.code == "metadata_event_missing"


def test_soundmetadata_v23_records_offsets_hashes_and_opaque_tail():
    raw = _metadata(
        _metadata_event(
            "Stop_probe_loop",
            media_ids=(123,),
            tail_b=(0, 384, 2420),
        ),
        _metadata_event(EVENT_NAME, media_ids=(1001, 1002)),
    )

    parsed = parse_soundmetadata_v23(raw)
    assert parsed.version == 23
    assert parsed.sha256 == hashlib.sha256(raw).hexdigest()
    assert [event.canonical_name for event in parsed.events] == [
        EVENT_NAME.lower(),
        "stop_probe_loop",
    ]
    for event in parsed.events:
        assert event.record_offset >= 16
        assert event.record_length > len(event.name)
        assert event.record_sha256 == hashlib.sha256(
            raw[
                event.record_offset :
                event.record_offset + event.record_length
            ]
        ).hexdigest()
        assert event.receipt()["tail_b_disposition"] == (
            "opaque_v23_values_preserved"
        )


def test_hashed_non_event_metadata_name_is_not_an_event_anchor():
    false_name = "Church_Large"
    false_anchor = (
        struct.pack("<II", fnv1_32(false_name), len(false_name))
        + false_name.encode("ascii")
        + b"\x00" * 14
        + struct.pack("<I", 0x61626364)
    )
    raw = _metadata(
        false_anchor,
        _metadata_event(EVENT_NAME),
    )

    parsed = parse_soundmetadata_v23(raw)

    assert [event.name for event in parsed.events] == [EVENT_NAME]


def test_soundmetadata_rejects_version_duplicate_and_malformed_vector():
    with pytest.raises(EternalAudioError) as version:
        parse_soundmetadata_v23(
            _metadata(_metadata_event(EVENT_NAME), version=22)
        )
    assert version.value.code == "unsupported_metadata_version"

    with pytest.raises(EternalAudioError) as duplicate:
        parse_soundmetadata_v23(
            _metadata(
                _metadata_event(EVENT_NAME),
                _metadata_event(EVENT_NAME),
            )
        )
    assert duplicate.value.code == "duplicate_metadata_event"

    malformed = bytearray(
        _metadata(_metadata_event(EVENT_NAME, media_ids=(1001,)))
    )
    name_end = malformed.find(EVENT_NAME.encode("ascii")) + len(EVENT_NAME)
    struct.pack_into("<I", malformed, name_end + 14, 5000)
    with pytest.raises(EternalAudioError) as vector:
        parse_soundmetadata_v23(bytes(malformed))
    assert vector.value.code == "metadata_count_out_of_range"


def test_source_authored_duplicate_media_references_are_preserved():
    _original_metadata, pck, snd = _complete_inputs()
    duplicate_name = "Play_evil_shimmer_loop"
    metadata = _metadata(
        _metadata_event(
            duplicate_name,
            media_ids=(4242, 4242),
        ),
        _metadata_event(
            EVENT_NAME,
            media_ids=(1001, 1001, 1002),
        ),
    )

    parsed = parse_soundmetadata_v23(metadata)
    duplicate = parsed.by_name()[duplicate_name.lower()].receipt()
    assert duplicate["media_ids"] == [4242, 4242]
    assert duplicate["unique_media_ids"] == [4242]
    assert duplicate["duplicate_media_reference_count"] == 1

    result = recover_audio_graph(
        metadata,
        pck,
        snd,
        event_names=[EVENT_NAME],
    )
    selected = result["events"][0]
    assert selected["metadata"]["media_ids"] == [1001, 1001, 1002]
    assert selected["metadata"]["unique_media_ids"] == [1001, 1002]
    assert selected["metadata"]["duplicate_media_reference_count"] == 1
    assert selected["resolution"]["metadata_media_ids"] == [1001, 1002]
    assert selected["resolution"]["graph_media_ids"] == [1001, 1002]
    assert selected["resolution"]["metadata_media_reference_count"] == 3
    assert (
        selected["resolution"]["metadata_duplicate_media_reference_count"]
        == 1
    )


def test_embedded_hirc_rejects_wrong_version_and_truncation():
    with pytest.raises(EternalAudioError) as version:
        parse_embedded_hirc_v135(
            _pck(_bank([], version=134))
        )
    assert version.value.code == "unsupported_bank_version"

    malformed_hirc = struct.pack("<I", 1) + bytes([HIRC_SOUND]) + struct.pack(
        "<I", 100
    )
    malformed_bank = (
        _chunk(b"BKHD", struct.pack("<II", 135, BANK_ID))
        + _chunk(b"HIRC", malformed_hirc)
    )
    with pytest.raises(EternalAudioError) as truncated:
        parse_embedded_hirc_v135(_pck(malformed_bank))
    assert truncated.value.code == "hirc_truncated"


def test_distinct_type_numeric_hirc_collision_is_preserved_as_inventory():
    collision_id = 91873498
    collision_objects = [
        _hirc_object(18, collision_id, b"A" * 55),
        _hirc_object(16, collision_id, b"B" * 201),
    ]
    parsed = parse_embedded_hirc_v135(_pck(_bank(collision_objects)))
    bank = parsed.banks[0]

    assert [obj.object_type for obj in bank.by_id()[collision_id]] == [18, 16]
    receipt = bank.receipt()
    assert receipt["object_count"] == 2
    assert receipt["numeric_id_collision_count"] == 1
    assert receipt["typed_identity_collision_count"] == 0
    assert receipt["object_id_collisions"] == [
        {
            "object_id": collision_id,
            "occurrence_count": 2,
            "object_types": [16, 18],
            "typed_identity_ambiguous": False,
            "occurrences": [
                {
                    "occurrence_index": 0,
                    "object_type": 18,
                    "record_offset": bank.objects[0].record_offset,
                    "record_length": 64,
                    "record_sha256": bank.objects[0].record_sha256,
                },
                {
                    "occurrence_index": 1,
                    "object_type": 16,
                    "record_offset": bank.objects[1].record_offset,
                    "record_length": 210,
                    "record_sha256": bank.objects[1].record_sha256,
                },
            ],
        }
    ]

    metadata, pck, snd = _complete_inputs(
        extra_objects=tuple(collision_objects)
    )
    recovered = recover_audio_graph(
        metadata,
        pck,
        snd,
        event_names=[EVENT_NAME],
    )
    recovered_collision = recovered["banks"][0]["object_id_collisions"][0]
    assert recovered_collision["object_id"] == collision_id
    assert recovered_collision["object_types"] == [16, 18]
    assert recovered["events"][0]["metadata"]["canonical_name"] == (
        EVENT_NAME.lower()
    )


def test_selected_hirc_edge_rejects_ambiguity_after_expected_type_filter():
    type_separated = [
        _hirc_object(HIRC_SOUND, 101, _sound_body(1001)),
        _hirc_object(16, 101, b"inert-collision"),
        _hirc_object(
            HIRC_ACTION,
            301,
            _action_body(ACTION_PLAY, 101),
        ),
    ]
    metadata, pck, snd = _single_event_inputs(
        event_body=_event_body(301),
        extra_objects=type_separated,
        media_ids=(1001,),
        snd_entries=[(1001, _opus(1))],
    )
    type_filtered = recover_audio_graph(
        metadata,
        pck,
        snd,
        event_names=[EVENT_NAME],
    )
    assert (
        type_filtered["events"][0]["actions"][0]["graph"]["object"][
            "object_type"
        ]
        == HIRC_SOUND
    )

    duplicate_sounds = [
        _hirc_object(HIRC_SOUND, 101, _sound_body(1001)),
        _hirc_object(HIRC_SOUND, 101, _sound_body(1002)),
        _hirc_object(
            HIRC_ACTION,
            301,
            _action_body(ACTION_PLAY, 101),
        ),
    ]
    metadata, pck, snd = _single_event_inputs(
        event_body=_event_body(301),
        extra_objects=duplicate_sounds,
        media_ids=(1001,),
        snd_entries=[(1001, _opus(1)), (1002, _opus(2))],
    )

    parsed = parse_embedded_hirc_v135(pck)
    assert parsed.banks[0].receipt()["typed_identity_collision_count"] == 1
    with pytest.raises(EternalAudioError) as ambiguous:
        recover_audio_graph(
            metadata,
            pck,
            snd,
            event_names=[EVENT_NAME],
        )
    assert ambiguous.value.code == "ambiguous_hirc_edge"


@pytest.mark.parametrize(
    ("event_body", "objects", "expected_code"),
    [
        (_event_body(999), [], "dangling_action_edge"),
        (
            _event_body(301),
            [
                _hirc_object(
                    HIRC_ACTION,
                    301,
                    _action_body(ACTION_PLAY, 999),
                )
            ],
            "dangling_action_target",
        ),
        (
            _event_body(301),
            [
                _hirc_object(
                    HIRC_ACTION,
                    301,
                    _action_body(ACTION_PLAY, 201),
                ),
                _hirc_object(
                    HIRC_RANDOM_SEQUENCE,
                    201,
                    _ranseq_body(999),
                ),
            ],
            "dangling_container_edge",
        ),
    ],
)
def test_dangling_event_action_target_and_container_edges_fail(
    event_body,
    objects,
    expected_code,
):
    metadata, pck, snd = _single_event_inputs(
        event_body=event_body,
        extra_objects=objects,
    )

    with pytest.raises(EternalAudioError) as raised:
        recover_audio_graph(
            metadata,
            pck,
            snd,
            event_names=[EVENT_NAME],
        )

    assert raised.value.code == expected_code


def test_event_and_snd_media_ambiguity_fail_closed():
    event = _hirc_object(HIRC_EVENT, EVENT_ID, _event_body(301))
    sound = _hirc_object(HIRC_SOUND, 101, _sound_body(1001))
    action = _hirc_object(
        HIRC_ACTION,
        301,
        _action_body(ACTION_PLAY, 101),
    )
    metadata = _metadata(
        _metadata_event(
            EVENT_NAME,
            media_ids=(1001,),
            bank_ids=(BANK_ID, BANK_ID + 1),
        )
    )
    ambiguous_pck = _pck(
        _bank([sound, action, event]),
        _bank([sound, action, event], bank_id=BANK_ID + 1),
    )
    snd = _snd([(1001, _opus(1))])

    with pytest.raises(EternalAudioError) as event_error:
        recover_audio_graph(
            metadata,
            ambiguous_pck,
            snd,
            event_names=[EVENT_NAME],
        )
    assert event_error.value.code == "ambiguous_event"

    metadata, pck, _ = _single_event_inputs(
        event_body=_event_body(301),
        extra_objects=[sound, action],
        media_ids=(1001,),
    )
    ambiguous_snd = _snd([(1001, _opus(1)), (1001, _opus(2))])
    with pytest.raises(EternalAudioError) as media_error:
        recover_audio_graph(
            metadata,
            pck,
            ambiguous_snd,
            event_names=[EVENT_NAME],
        )
    assert media_error.value.code == "snd_media_ambiguous"


def test_unknown_actions_and_reachable_objects_require_explicit_inert_policy():
    unknown_target = _hirc_object(0x63, 901, b"opaque")
    unknown_action = _hirc_object(
        HIRC_ACTION,
        301,
        _action_body(0x7777, 901),
    )
    metadata, pck, snd = _single_event_inputs(
        event_body=_event_body(301),
        extra_objects=[unknown_target, unknown_action],
    )

    with pytest.raises(EternalAudioError) as action_error:
        recover_audio_graph(
            metadata,
            pck,
            snd,
            event_names=[EVENT_NAME],
        )
    assert action_error.value.code == "unclassified_action"

    with pytest.raises(EternalAudioError) as target_error:
        recover_audio_graph(
            metadata,
            pck,
            snd,
            event_names=[EVENT_NAME],
            inert_action_types=[0x7777],
        )
    assert target_error.value.code == "unclassified_hirc_residual"

    allowed_action = recover_audio_graph(
        metadata,
        pck,
        snd,
        event_names=[EVENT_NAME],
        inert_action_types=[0x7777],
        inert_hirc_types=[0x63],
    )
    assert allowed_action["events"][0]["actions"][0]["disposition"] == "inert"
    assert any(
        row.get("action_type") == 0x7777
        for row in allowed_action["inert_records"]
    )
    assert allowed_action["events"][0]["actions"][0][
        "target_graph"
    ]["graph"]["kind"] == "inert"

    play_action = _hirc_object(
        HIRC_ACTION,
        301,
        _action_body(ACTION_PLAY, 901),
    )
    metadata, pck, snd = _single_event_inputs(
        event_body=_event_body(301),
        extra_objects=[unknown_target, play_action],
    )
    with pytest.raises(EternalAudioError) as object_error:
        recover_audio_graph(
            metadata,
            pck,
            snd,
            event_names=[EVENT_NAME],
        )
    assert object_error.value.code == "unclassified_hirc_residual"

    allowed_object = recover_audio_graph(
        metadata,
        pck,
        snd,
        event_names=[EVENT_NAME],
        inert_hirc_types=[0x63],
    )
    graph = allowed_object["events"][0]["actions"][0]["graph"]
    assert graph["kind"] == "inert"
    assert graph["object"]["disposition"] == "typed_inert"

    with pytest.raises(EternalAudioError) as stale_action:
        recover_audio_graph(
            metadata,
            pck,
            snd,
            event_names=[EVENT_NAME],
            inert_action_types=[0x7777],
            inert_hirc_types=[0x63],
        )
    assert stale_action.value.code == "audio_inert_action_policy_stale"

    metadata, pck, snd = _single_event_inputs(
        event_body=_event_body(301),
        extra_objects=[unknown_target, unknown_action],
    )
    with pytest.raises(EternalAudioError) as stale_hirc:
        recover_audio_graph(
            metadata,
            pck,
            snd,
            event_names=[EVENT_NAME],
            inert_action_types=[0x7777],
            inert_hirc_types=[0x62, 0x63],
        )
    assert stale_hirc.value.code == "audio_inert_hirc_policy_stale"


def test_switch_and_actor_mixer_edges_resolve_without_name_inference():
    actor_body = b"\xAA" * 7 + struct.pack("<II", 1, 102) + b"\xBB"
    switch_body = (
        b"\xCC" * 5
        + struct.pack("<III", 2, 101, 202)
        + b"\xDD" * 3
    )
    objects = [
        _hirc_object(HIRC_SOUND, 101, _sound_body(1001)),
        _hirc_object(HIRC_SOUND, 102, _sound_body(1002)),
        _hirc_object(HIRC_ACTOR_MIXER, 202, actor_body),
        _hirc_object(HIRC_SWITCH, 201, switch_body),
        _hirc_object(
            HIRC_ACTION,
            301,
            _action_body(ACTION_PLAY, 201),
        ),
    ]
    metadata, pck, snd = _single_event_inputs(
        event_body=_event_body(301),
        extra_objects=objects,
        media_ids=(1001, 1002),
        snd_entries=[(1001, _opus(1)), (1002, _opus(2))],
    )

    result = recover_audio_graph(
        metadata,
        pck,
        snd,
        event_names=[EVENT_NAME],
    )

    switch = result["events"][0]["actions"][0]["graph"]
    assert switch["kind"] == "switch"
    assert switch["child_ids"] == [101, 202]
    assert switch["children"][1]["kind"] == "actor_mixer"
    assert switch["children"][1]["child_ids"] == [102]


def test_ambiguous_container_child_vectors_fail_closed():
    ambiguous_body = (
        struct.pack("<II", 1, 101)
        + b"\x00"
        + struct.pack("<II", 1, 101)
    )
    objects = [
        _hirc_object(HIRC_SOUND, 101, _sound_body(1001)),
        _hirc_object(HIRC_SWITCH, 201, ambiguous_body),
        _hirc_object(
            HIRC_ACTION,
            301,
            _action_body(ACTION_PLAY, 201),
        ),
    ]
    metadata, pck, snd = _single_event_inputs(
        event_body=_event_body(301),
        extra_objects=objects,
        media_ids=(1001,),
        snd_entries=[(1001, _opus(1))],
    )

    with pytest.raises(EternalAudioError) as raised:
        recover_audio_graph(
            metadata,
            pck,
            snd,
            event_names=[EVENT_NAME],
        )

    assert raised.value.code == "container_edges_ambiguous"


def test_media_mismatch_missing_media_bank_edges_and_cycles_fail_closed():
    metadata, pck, snd = _complete_inputs()
    mismatched = _metadata(
        _metadata_event(EVENT_NAME, media_ids=(1001,))
    )
    with pytest.raises(EternalAudioError) as mismatch:
        recover_audio_graph(
            mismatched,
            pck,
            snd,
            event_names=[EVENT_NAME],
        )
    assert mismatch.value.code == "media_set_mismatch"

    missing_snd = _snd([(1001, _opus(1))])
    with pytest.raises(EternalAudioError) as missing:
        recover_audio_graph(
            metadata,
            pck,
            missing_snd,
            event_names=[EVENT_NAME],
        )
    assert missing.value.code == "snd_media_missing"

    dangling_bank_metadata = _metadata(
        _metadata_event(
            EVENT_NAME,
            media_ids=(1001, 1002),
            bank_ids=(0xDEADBEEF,),
        )
    )
    with pytest.raises(EternalAudioError) as bank:
        recover_audio_graph(
            dangling_bank_metadata,
            pck,
            snd,
            event_names=[EVENT_NAME],
        )
    assert bank.value.code == "dangling_bank_edge"

    cycle_objects = [
        _hirc_object(
            HIRC_RANDOM_SEQUENCE,
            201,
            _ranseq_body(201),
        ),
        _hirc_object(
            HIRC_ACTION,
            301,
            _action_body(ACTION_PLAY, 201),
        ),
    ]
    cycle_metadata, cycle_pck, cycle_snd = _single_event_inputs(
        event_body=_event_body(301),
        extra_objects=cycle_objects,
    )
    with pytest.raises(EternalAudioError) as cycle:
        recover_audio_graph(
            cycle_metadata,
            cycle_pck,
            cycle_snd,
            event_names=[EVENT_NAME],
        )
    assert cycle.value.code == "hirc_cycle"


def test_metadata_only_direct_media_is_preserved_under_two_authority_contract():
    metadata, pck, _snd_body = _complete_inputs()
    metadata_only_id = 1003
    metadata = _metadata(
        _metadata_event(
            EVENT_NAME,
            media_ids=(1001, 1002, metadata_only_id),
        )
    )
    snd = _snd([(1001, _opus(1)), (1002, _opus(2))])

    graph = recover_audio_graph(
        metadata,
        pck,
        snd,
        event_names=[EVENT_NAME],
    )

    resolution = graph["events"][0]["resolution"]
    assert resolution["metadata_media_ids"] == [1001, 1002, 1003]
    assert resolution["graph_media_ids"] == [1001, 1002]
    assert resolution["metadata_only_media_ids"] == [1003]
    assert resolution["metadata_only_media_count"] == 1
    assert resolution["metadata_only_media_disposition"] == (
        "metadata-only-direct-reference"
    )
    assert [row["source_id"] for row in graph["media"]] == [1001, 1002]
    assert graph["diagnostics"]["resolved_media_count"] == 2
    assert graph["diagnostics"]["classified_metadata_only_media_count"] == 1
    assert graph["diagnostics"]["unclassified_residual_count"] == 0


def test_snd_resolution_records_exact_offsets_lengths_and_hashes():
    payload = _opus(7)
    snd = _snd([(777, payload)])

    media = resolve_snd_media(snd, 777)

    assert media.record_length == 32
    assert snd[media.payload_offset : media.payload_offset + media.payload_length] == (
        payload
    )
    assert media.payload_sha256 == hashlib.sha256(payload).hexdigest()
    assert media.record_sha256 == hashlib.sha256(
        snd[media.record_offset : media.record_offset + 32]
    ).hexdigest()


def test_snd_alias_records_preserve_occurrences_and_conflicts_fail_closed():
    payload = _opus(7)
    aliased = _snd([(777, payload), (777, payload)])

    media = resolve_snd_media(aliased, 777)
    receipt = media.receipt()

    assert len(media.occurrences) == 2
    assert receipt["occurrence_count"] == 2
    assert receipt["record_offset"] == min(
        row["record_offset"] for row in receipt["record_occurrences"]
    )
    assert len(
        {row["payload_offset"] for row in receipt["record_occurrences"]}
    ) == 2
    assert {
        row["payload_sha256"] for row in receipt["record_occurrences"]
    } == {hashlib.sha256(payload).hexdigest()}
    assert {
        row["payload_length"] for row in receipt["record_occurrences"]
    } == {len(payload)}
    assert {
        row["pcm_size"] for row in receipt["record_occurrences"]
    } == {len(payload) * 4}

    conflicting = _snd([(777, payload), (777, _opus(8))])
    with pytest.raises(EternalAudioError) as raised:
        resolve_snd_media(conflicting, 777)
    assert raised.value.code == "snd_media_ambiguous"


def test_sparse_snd_authority_recovery_is_exactly_equivalent():
    metadata, pck, snd = _complete_inputs()
    identity = {
        "byte_length": len(snd),
        "sha256": hashlib.sha256(snd).hexdigest(),
    }
    media = [
        resolve_snd_media(snd, source_id)
        for source_id in (1001, 1002)
    ]
    expected = recover_audio_graph(
        metadata,
        pck,
        snd,
        event_names=[EVENT_NAME],
    )

    for authorities in (
        media,
        {row.source_id: row for row in media},
    ):
        assert recover_audio_graph_from_authorities(
            metadata,
            pck,
            sfx_snd_identity=identity,
            media_authorities=authorities,
            event_names=[EVENT_NAME],
        ) == expected


def test_sparse_snd_authorities_reject_missing_duplicate_and_malformed_rows():
    metadata, pck, snd = _complete_inputs()
    identity = {
        "byte_length": len(snd),
        "sha256": hashlib.sha256(snd).hexdigest(),
    }
    first = resolve_snd_media(snd, 1001)
    second = resolve_snd_media(snd, 1002)

    cases = (
        ([first], "snd_media_missing"),
        ([first, first, second], "snd_media_authority_duplicate"),
        (
            {999: first, second.source_id: second},
            "snd_media_authority",
        ),
        (
            [
                replace(
                    first,
                    occurrences=(
                        replace(
                            first.canonical,
                            payload_offset=len(snd),
                        ),
                    ),
                ),
                second,
            ],
            "snd_media_authority",
        ),
        (
            [
                replace(first, codec_framing="riff_wem"),
                second,
            ],
            "snd_codec_framing_conflict",
        ),
    )
    for authorities, code in cases:
        with pytest.raises(EternalAudioError) as raised:
            recover_audio_graph_from_authorities(
                metadata,
                pck,
                sfx_snd_identity=identity,
                media_authorities=authorities,
                event_names=[EVENT_NAME],
            )
        assert raised.value.code == code


def test_sparse_snd_authorities_reject_unreachable_extra_media():
    metadata, pck, _snd_body = _complete_inputs()
    snd = _snd(
        [
            (1001, _opus(1)),
            (1002, _opus(2)),
            (9001, _opus(9)),
        ]
    )
    media = [
        resolve_snd_media(snd, source_id)
        for source_id in (1001, 1002, 9001)
    ]

    with pytest.raises(EternalAudioError) as raised:
        recover_audio_graph_from_authorities(
            metadata,
            pck,
            sfx_snd_identity={
                "byte_length": len(snd),
                "sha256": hashlib.sha256(snd).hexdigest(),
            },
            media_authorities=media,
            event_names=[EVENT_NAME],
        )
    assert raised.value.code == "snd_media_authority_extra"
    assert raised.value.identity == 9001


@pytest.mark.parametrize(
    "identity",
    [
        {"byte_length": 0, "sha256": "0" * 64},
        {"byte_length": 1, "sha256": "A" * 64},
        {"byte_length": 1, "sha256": "0" * 63},
        {"byte_length": 1, "sha256": "0" * 64, "filename": "sfx.snd"},
    ],
)
def test_sparse_snd_authority_identity_is_exact(identity):
    metadata, pck, snd = _complete_inputs()
    media = [
        resolve_snd_media(snd, source_id)
        for source_id in (1001, 1002)
    ]

    with pytest.raises(EternalAudioError) as raised:
        recover_audio_graph_from_authorities(
            metadata,
            pck,
            sfx_snd_identity=identity,
            media_authorities=media,
            event_names=[EVENT_NAME],
        )
    assert raised.value.code == "snd_identity"
