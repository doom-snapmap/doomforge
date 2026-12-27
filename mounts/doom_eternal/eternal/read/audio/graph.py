"""Fail-closed recovery of evidenced DOOM Eternal audio graph formats.

The supported source boundary is deliberately narrow:

* ``soundmetadata.bin`` version 23 event records;
* embedded Wwise bank version 135 HIRC object framing;
* the evidenced 32-byte ``sfx.snd`` streamed-media index record.

The parser records source bytes by offset, length, type, and SHA-256.  Receipt
projections never include source payload bytes.  Unknown HIRC object types are
retained as typed inert inventory records.  A reachable unknown object or
Action subtype must be explicitly classified inert by the caller; otherwise
resolution fails rather than silently dropping a graph edge.
"""

from __future__ import annotations

import hashlib
import math
import re
import struct
from collections import Counter
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Callable, Iterable

from mounts.doom_eternal.eternal.read.audio.identity import canonical_event_identity
from mounts.doom_eternal.eternal.read.audio import hirc_v135
from mounts.sdk.doom2016.sound.fnv import fnv1_32


METADATA_VERSION = 23
WWISE_BANK_VERSION = 135

HIRC_SOUND = 0x02
HIRC_ACTION = 0x03
HIRC_EVENT = 0x04
HIRC_RANDOM_SEQUENCE = 0x05
HIRC_SWITCH = 0x06
HIRC_ACTOR_MIXER = 0x07
HIRC_BUS = 0x08
HIRC_ATTENUATION = 0x0E
HIRC_PLUGIN_OBJECT = 0x11

ACTION_STOP_GAME_OBJECT = 0x0102
ACTION_STOP = 0x0103
ACTION_PLAY = 0x0403
ACTION_SET_STATE = 0x1204
STOP_ACTIONS = frozenset({ACTION_STOP, ACTION_STOP_GAME_OBJECT})

STREAMED_OPUS_PLUGIN = 0x00010001
STREAMED_WEM_PLUGIN = 0x00040001
SINE_SOURCE_PLUGIN = 0x00640002
SILENCE_SOURCE_PLUGIN = 0x00650002
NON_MEDIA_SOURCE_PLUGINS = frozenset({SINE_SOURCE_PLUGIN, SILENCE_SOURCE_PLUGIN})

_CONTAINER_TYPES = {
    HIRC_RANDOM_SEQUENCE,
    HIRC_SWITCH,
    HIRC_ACTOR_MIXER,
}
_KNOWN_TYPE_NAMES = {
    HIRC_SOUND: "sound",
    HIRC_ACTION: "action",
    HIRC_EVENT: "event",
    HIRC_RANDOM_SEQUENCE: "random_sequence",
    HIRC_SWITCH: "switch",
    HIRC_ACTOR_MIXER: "actor_mixer",
    HIRC_BUS: "bus",
    HIRC_ATTENUATION: "attenuation",
    HIRC_PLUGIN_OBJECT: "plugin_object",
}
_PARSED_OBJECT_TYPES = {
    HIRC_SOUND,
    HIRC_ACTION,
    HIRC_EVENT,
    HIRC_RANDOM_SEQUENCE,
    HIRC_SWITCH,
    HIRC_ACTOR_MIXER,
}
_EVENT_PATTERN = re.compile(
    rb"(?<![A-Za-z0-9_/])"
    rb"(?=[A-Za-z0-9_/]{1,256}(?![A-Za-z0-9_/]))"
    rb"(?:play_[A-Za-z0-9_]*|stop_[A-Za-z0-9_]*|"
    rb"[A-Za-z0-9_]+(?:/[A-Za-z0-9_]+)+)"
    rb"(?![A-Za-z0-9_/])",
    re.IGNORECASE,
)
_CHUNK_TAG = re.compile(rb"^[A-Z0-9_]{4}$")
_MAX_VECTOR_COUNT = 4096
_MAX_HIRC_OBJECTS = 1_000_000
_MAX_BANK_CHUNKS = 128


class EternalAudioError(ValueError):
    """Stable fail-closed diagnostic for Eternal audio source input."""

    def __init__(
        self,
        code: str,
        message: str,
        *,
        offset: int | None = None,
        identity: str | int | None = None,
    ) -> None:
        self.code = code
        self.message = message
        self.offset = offset
        self.identity = identity
        suffix = []
        if offset is not None:
            suffix.append(f"offset={offset}")
        if identity is not None:
            suffix.append(f"identity={identity!r}")
        rendered = message if not suffix else f"{message} [{', '.join(suffix)}]"
        super().__init__(rendered)

    def as_dict(self) -> dict:
        return {
            "code": self.code,
            "message": self.message,
            "offset": self.offset,
            "identity": self.identity,
        }


def _sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _require_bytes(data: object, label: str) -> bytes:
    if type(data) is not bytes:
        raise EternalAudioError(
            "input_not_bytes",
            f"{label} must be exact immutable bytes",
            identity=label,
        )
    return data


def _u16(data: bytes, offset: int, *, code: str, identity=None) -> int:
    if offset < 0 or offset + 2 > len(data):
        raise EternalAudioError(
            code,
            "uint16 read exceeds input",
            offset=offset,
            identity=identity,
        )
    return struct.unpack_from("<H", data, offset)[0]


def _u32(data: bytes, offset: int, *, code: str, identity=None) -> int:
    if offset < 0 or offset + 4 > len(data):
        raise EternalAudioError(
            code,
            "uint32 read exceeds input",
            offset=offset,
            identity=identity,
        )
    return struct.unpack_from("<I", data, offset)[0]


def _checked_vector(
    data: bytes,
    count_offset: int,
    *,
    label: str,
    identity: str,
) -> tuple[tuple[int, ...], int]:
    count = _u32(
        data,
        count_offset,
        code="metadata_truncated",
        identity=identity,
    )
    if count > _MAX_VECTOR_COUNT:
        raise EternalAudioError(
            "metadata_count_out_of_range",
            f"{label} count {count} exceeds {_MAX_VECTOR_COUNT}",
            offset=count_offset,
            identity=identity,
        )
    start = count_offset + 4
    end = start + count * 4
    if end > len(data):
        raise EternalAudioError(
            "metadata_truncated",
            f"{label} vector exceeds soundmetadata input",
            offset=count_offset,
            identity=identity,
        )
    return (
        tuple(struct.unpack_from(f"<{count}I", data, start)) if count else (),
        end,
    )


@dataclass(frozen=True)
class MetadataEvent:
    name: str
    event_id: int
    record_offset: int
    record_length: int
    record_sha256: str
    max_distance: float
    flags_u16: int
    duration_or_zero_u32: int
    related_event_id_u32: int
    media_ids: tuple[int, ...]
    tail_a_u32: tuple[int, ...]
    tail_b_u32: tuple[int, ...]

    @property
    def canonical_name(self) -> str:
        return self.name.lower()

    def receipt(self) -> dict:
        return {
            "name": self.name,
            "canonical_name": self.canonical_name,
            "event_id": self.event_id,
            "record_offset": self.record_offset,
            "record_length": self.record_length,
            "record_sha256": self.record_sha256,
            "max_distance": self.max_distance,
            "flags_u16": self.flags_u16,
            "duration_or_zero_u32": self.duration_or_zero_u32,
            "related_event_id_u32": self.related_event_id_u32,
            "media_ids": list(self.media_ids),
            "unique_media_ids": sorted(set(self.media_ids)),
            "duplicate_media_reference_count": (
                len(self.media_ids) - len(set(self.media_ids))
            ),
            "tail_a_u32": list(self.tail_a_u32),
            "tail_b_u32": list(self.tail_b_u32),
            "tail_b_disposition": "opaque_v23_values_preserved",
        }


@dataclass(frozen=True)
class SoundMetadata:
    byte_length: int
    sha256: str
    version: int
    events: tuple[MetadataEvent, ...]

    def by_name(self) -> dict[str, MetadataEvent]:
        return {event.canonical_name: event for event in self.events}

    def receipt(self, *, include_events: bool = True) -> dict:
        result = {
            "byte_length": self.byte_length,
            "sha256": self.sha256,
            "version": self.version,
            "event_count": len(self.events),
        }
        if include_events:
            result["events"] = [event.receipt() for event in self.events]
        return result


def parse_soundmetadata_v23(data: bytes) -> SoundMetadata:
    """Parse every structurally identified canonical v23 event record."""

    data = _require_bytes(data, "soundmetadata")
    version = _u32(data, 0, code="metadata_truncated", identity="version")
    if version != METADATA_VERSION:
        raise EternalAudioError(
            "unsupported_metadata_version",
            f"soundmetadata version {version} is unsupported",
            offset=0,
            identity=version,
        )

    events = []
    names: dict[str, int] = {}
    identities: dict[int, str] = {}
    for match in _EVENT_PATTERN.finditer(data):
        name_offset = match.start()
        if name_offset < 8:
            continue
        name_bytes = match.group(0)
        name_length = _u32(
            data,
            name_offset - 4,
            code="metadata_truncated",
            identity="name_length",
        )
        if name_length != len(name_bytes):
            continue

        try:
            name = name_bytes.decode("ascii")
        except UnicodeDecodeError as exc:
            raise EternalAudioError(
                "metadata_name_encoding",
                "event name is not ASCII",
                offset=name_offset,
            ) from exc
        if canonical_event_identity(name) is None:
            raise EternalAudioError(
                "metadata_event_identity",
                "event name is outside the canonical identity grammar",
                offset=name_offset,
                identity=name,
            )
        event_id = _u32(
            data,
            name_offset - 8,
            code="metadata_truncated",
            identity=name,
        )
        if event_id != fnv1_32(name):
            # The canonical grammar is intentionally broader than the old
            # Play_/Stop_ prefix heuristic. Arbitrary metadata text can look
            # like an event token, so only the preceding FNV identity proves
            # that this is an event-record anchor.
            continue

        record_offset = name_offset - 8
        cursor = match.end()
        if cursor + 18 > len(data):
            raise EternalAudioError(
                "metadata_truncated",
                "event fixed fields exceed soundmetadata input",
                offset=cursor,
                identity=name,
            )
        max_distance = struct.unpack_from("<f", data, cursor)[0]
        if not math.isfinite(max_distance) or max_distance < 0:
            raise EternalAudioError(
                "metadata_distance",
                "event max distance must be finite and nonnegative",
                offset=cursor,
                identity=name,
            )
        flags = _u16(
            data,
            cursor + 4,
            code="metadata_truncated",
            identity=name,
        )
        duration = _u32(
            data,
            cursor + 6,
            code="metadata_truncated",
            identity=name,
        )
        related = _u32(
            data,
            cursor + 10,
            code="metadata_truncated",
            identity=name,
        )
        media_ids, cursor = _checked_vector(
            data,
            cursor + 14,
            label="media",
            identity=name,
        )
        tail_a, cursor = _checked_vector(
            data,
            cursor,
            label="tail_a",
            identity=name,
        )
        tail_b, cursor = _checked_vector(
            data,
            cursor,
            label="tail_b",
            identity=name,
        )
        if any(media_id == 0 for media_id in media_ids):
            raise EternalAudioError(
                "metadata_media_identity",
                "event media identities must be nonzero",
                offset=record_offset,
                identity=name,
            )

        canonical = name.lower()
        if canonical in names:
            raise EternalAudioError(
                "duplicate_metadata_event",
                "duplicate case-insensitive event name",
                offset=record_offset,
                identity=name,
            )
        if event_id in identities:
            raise EternalAudioError(
                "duplicate_metadata_event",
                "duplicate event id",
                offset=record_offset,
                identity=event_id,
            )
        names[canonical] = record_offset
        identities[event_id] = name
        raw = data[record_offset:cursor]
        events.append(
            MetadataEvent(
                name=name,
                event_id=event_id,
                record_offset=record_offset,
                record_length=len(raw),
                record_sha256=_sha256(raw),
                max_distance=max_distance,
                flags_u16=flags,
                duration_or_zero_u32=duration,
                related_event_id_u32=related,
                media_ids=media_ids,
                tail_a_u32=tail_a,
                tail_b_u32=tail_b,
            )
        )

    if not events:
        raise EternalAudioError(
            "metadata_no_events",
            "no structurally valid Play/Stop event records were found",
        )

    by_offset = sorted(events, key=lambda event: event.record_offset)
    for previous, current in zip(by_offset, by_offset[1:]):
        previous_end = previous.record_offset + previous.record_length
        if previous_end > current.record_offset:
            raise EternalAudioError(
                "metadata_record_overlap",
                "event records overlap",
                offset=current.record_offset,
                identity=current.name,
            )
    return SoundMetadata(
        byte_length=len(data),
        sha256=_sha256(data),
        version=version,
        events=tuple(sorted(events, key=lambda event: event.canonical_name)),
    )


@dataclass(frozen=True)
class ChunkRecord:
    tag: str
    offset: int
    length: int
    payload_offset: int
    payload_length: int
    record_sha256: str

    def receipt(self) -> dict:
        return {
            "tag": self.tag,
            "offset": self.offset,
            "length": self.length,
            "payload_offset": self.payload_offset,
            "payload_length": self.payload_length,
            "record_sha256": self.record_sha256,
        }


@dataclass(frozen=True)
class HircObject:
    occurrence_index: int
    object_id: int
    object_type: int
    record_offset: int
    record_length: int
    payload_offset: int
    payload_length: int
    body_offset: int
    body_length: int
    record_sha256: str
    body: bytes

    @property
    def type_name(self) -> str:
        return _KNOWN_TYPE_NAMES.get(self.object_type, "unknown")

    def receipt(self) -> dict:
        return {
            "occurrence_index": self.occurrence_index,
            "object_id": self.object_id,
            "object_type": self.object_type,
            "type_name": self.type_name,
            "disposition": (
                "parsed_shape"
                if self.object_type in _PARSED_OBJECT_TYPES
                else "typed_inert"
            ),
            "record_offset": self.record_offset,
            "record_length": self.record_length,
            "payload_offset": self.payload_offset,
            "payload_length": self.payload_length,
            "body_offset": self.body_offset,
            "body_length": self.body_length,
            "record_sha256": self.record_sha256,
        }


@dataclass(frozen=True)
class EmbeddedBank:
    index: int
    bank_id: int
    version: int
    bkhd_offset: int
    hirc_offset: int
    chunks: tuple[ChunkRecord, ...]
    objects: tuple[HircObject, ...]

    def by_id(self) -> dict[int, tuple[HircObject, ...]]:
        grouped: dict[int, list[HircObject]] = {}
        for obj in self.objects:
            grouped.setdefault(obj.object_id, []).append(obj)
        return {
            object_id: tuple(records)
            for object_id, records in grouped.items()
        }

    def id_collisions(self) -> list[dict]:
        collisions = []
        for object_id, records in sorted(self.by_id().items()):
            if len(records) < 2:
                continue
            type_counts = Counter(obj.object_type for obj in records)
            collisions.append(
                {
                    "object_id": object_id,
                    "occurrence_count": len(records),
                    "object_types": sorted(type_counts),
                    "typed_identity_ambiguous": any(
                        count > 1 for count in type_counts.values()
                    ),
                    "occurrences": [
                        {
                            "occurrence_index": obj.occurrence_index,
                            "object_type": obj.object_type,
                            "record_offset": obj.record_offset,
                            "record_length": obj.record_length,
                            "record_sha256": obj.record_sha256,
                        }
                        for obj in records
                    ],
                }
            )
        return collisions

    def receipt(self, *, include_objects: bool = True) -> dict:
        collisions = self.id_collisions()
        result = {
            "index": self.index,
            "bank_id": self.bank_id,
            "version": self.version,
            "bkhd_offset": self.bkhd_offset,
            "hirc_offset": self.hirc_offset,
            "chunks": [chunk.receipt() for chunk in self.chunks],
            "object_count": len(self.objects),
            "numeric_id_collision_count": len(collisions),
            "typed_identity_collision_count": sum(
                row["typed_identity_ambiguous"] for row in collisions
            ),
            "object_id_collisions": collisions,
        }
        if include_objects:
            result["objects"] = [obj.receipt() for obj in self.objects]
        return result


@dataclass(frozen=True)
class EmbeddedBanks:
    byte_length: int
    sha256: str
    banks: tuple[EmbeddedBank, ...]
    state_groups: tuple[int, ...] = ()

    def receipt(self, *, include_objects: bool = True) -> dict:
        return {
            "byte_length": self.byte_length,
            "sha256": self.sha256,
            "bank_count": len(self.banks),
            "banks": [
                bank.receipt(include_objects=include_objects)
                for bank in self.banks
            ],
        }


def _parse_hirc_objects(
    payload: bytes,
    *,
    payload_offset: int,
) -> tuple[HircObject, ...]:
    count = _u32(
        payload,
        0,
        code="hirc_truncated",
        identity="object_count",
    )
    if count > _MAX_HIRC_OBJECTS:
        raise EternalAudioError(
            "hirc_count_out_of_range",
            f"HIRC object count {count} exceeds {_MAX_HIRC_OBJECTS}",
            offset=payload_offset,
        )
    cursor = 4
    objects = []
    for index in range(count):
        record_offset = cursor
        if cursor + 5 > len(payload):
            raise EternalAudioError(
                "hirc_truncated",
                "HIRC object header exceeds chunk",
                offset=payload_offset + cursor,
                identity=index,
            )
        object_type = payload[cursor]
        size = _u32(
            payload,
            cursor + 1,
            code="hirc_truncated",
            identity=index,
        )
        if size < 4:
            raise EternalAudioError(
                "hirc_object_size",
                "HIRC object payload is smaller than its uint32 identity",
                offset=payload_offset + cursor,
                identity=index,
            )
        end = cursor + 5 + size
        if end > len(payload):
            raise EternalAudioError(
                "hirc_truncated",
                "HIRC object payload exceeds chunk",
                offset=payload_offset + cursor,
                identity=index,
            )
        object_id = _u32(
            payload,
            cursor + 5,
            code="hirc_truncated",
            identity=index,
        )
        if object_id == 0:
            raise EternalAudioError(
                "hirc_object_identity",
                "HIRC object id must be nonzero",
                offset=payload_offset + cursor + 5,
                identity=index,
            )
        record = payload[cursor:end]
        body = payload[cursor + 9 : end]
        objects.append(
            HircObject(
                occurrence_index=index,
                object_id=object_id,
                object_type=object_type,
                record_offset=payload_offset + record_offset,
                record_length=len(record),
                payload_offset=payload_offset + cursor + 5,
                payload_length=size,
                body_offset=payload_offset + cursor + 9,
                body_length=len(body),
                record_sha256=_sha256(record),
                body=body,
            )
        )
        cursor = end
    if cursor != len(payload):
        raise EternalAudioError(
            "hirc_trailing_bytes",
            "HIRC object walk does not end at the chunk boundary",
            offset=payload_offset + cursor,
        )
    return tuple(objects)


def _chunk_at(data: bytes, offset: int) -> tuple[ChunkRecord, bytes]:
    if offset < 0 or offset + 8 > len(data):
        raise EternalAudioError(
            "pck_chunk_truncated",
            "chunk header exceeds sfx.pck input",
            offset=offset,
        )
    tag_bytes = data[offset : offset + 4]
    if not _CHUNK_TAG.fullmatch(tag_bytes):
        raise EternalAudioError(
            "pck_chunk_tag",
            "embedded bank chunk tag is not a four-byte uppercase identity",
            offset=offset,
        )
    size = _u32(data, offset + 4, code="pck_chunk_truncated")
    end = offset + 8 + size
    if end > len(data):
        raise EternalAudioError(
            "pck_chunk_truncated",
            "embedded bank chunk payload exceeds sfx.pck input",
            offset=offset,
            identity=tag_bytes.decode("ascii"),
        )
    raw = data[offset:end]
    chunk = ChunkRecord(
        tag=tag_bytes.decode("ascii"),
        offset=offset,
        length=len(raw),
        payload_offset=offset + 8,
        payload_length=size,
        record_sha256=_sha256(raw),
    )
    return chunk, data[offset + 8 : end]


def _bkhd_candidates(data: bytes) -> list[int]:
    candidates = []
    cursor = 0
    while True:
        offset = data.find(b"BKHD", cursor)
        if offset < 0:
            break
        cursor = offset + 1
        if offset + 16 > len(data):
            continue
        size = struct.unpack_from("<I", data, offset + 4)[0]
        if 8 <= size <= 256 and offset + 8 + size <= len(data):
            candidates.append(offset)
    return candidates


def parse_embedded_hirc_v135(data: bytes) -> EmbeddedBanks:
    """Walk every structurally valid embedded v135 BKHD-to-HIRC bank."""

    data = _require_bytes(data, "sfx_pck")
    candidates = _bkhd_candidates(data)
    if not candidates:
        raise EternalAudioError(
            "pck_no_banks",
            "no structurally valid embedded BKHD chunk was found",
        )

    banks = []
    covered_until = -1
    bank_ids = set()
    for candidate in candidates:
        if candidate < covered_until:
            continue
        chunks = []
        cursor = candidate
        hirc_payload = None
        hirc_chunk = None
        chunk_tags = set()
        for chunk_index in range(_MAX_BANK_CHUNKS):
            chunk, payload = _chunk_at(data, cursor)
            if chunk_index == 0 and chunk.tag != "BKHD":
                raise EternalAudioError(
                    "pck_bank_framing",
                    "embedded bank does not start with BKHD",
                    offset=candidate,
                )
            if chunk_index > 0 and chunk.tag == "BKHD":
                raise EternalAudioError(
                    "pck_missing_hirc",
                    "a second BKHD was reached before HIRC",
                    offset=cursor,
                )
            if chunk.tag in chunk_tags:
                raise EternalAudioError(
                    "duplicate_bank_chunk",
                    "embedded bank contains a duplicate chunk identity",
                    offset=cursor,
                    identity=chunk.tag,
                )
            chunk_tags.add(chunk.tag)
            chunks.append(chunk)
            cursor += chunk.length
            if chunk.tag == "HIRC":
                hirc_chunk = chunk
                hirc_payload = payload
                break
        else:
            raise EternalAudioError(
                "pck_chunk_count",
                f"embedded bank exceeds {_MAX_BANK_CHUNKS} chunks",
                offset=candidate,
            )
        if hirc_payload is None or hirc_chunk is None:
            raise EternalAudioError(
                "pck_missing_hirc",
                "embedded bank has no HIRC chunk",
                offset=candidate,
            )

        bkhd_payload = data[
            chunks[0].payload_offset :
            chunks[0].payload_offset + chunks[0].payload_length
        ]
        version = _u32(
            bkhd_payload,
            0,
            code="bkhd_truncated",
            identity="version",
        )
        bank_id = _u32(
            bkhd_payload,
            4,
            code="bkhd_truncated",
            identity="bank_id",
        )
        if version != WWISE_BANK_VERSION:
            raise EternalAudioError(
                "unsupported_bank_version",
                f"embedded Wwise bank version {version} is unsupported",
                offset=chunks[0].payload_offset,
                identity=bank_id,
            )
        if bank_id == 0:
            raise EternalAudioError(
                "bank_identity",
                "embedded bank id must be nonzero",
                offset=chunks[0].payload_offset + 4,
            )
        if bank_id in bank_ids:
            raise EternalAudioError(
                "duplicate_bank_identity",
                "duplicate embedded bank id",
                offset=candidate,
                identity=bank_id,
            )
        bank_ids.add(bank_id)
        objects = _parse_hirc_objects(
            hirc_payload,
            payload_offset=hirc_chunk.payload_offset,
        )
        banks.append(
            EmbeddedBank(
                index=len(banks),
                bank_id=bank_id,
                version=version,
                bkhd_offset=candidate,
                hirc_offset=hirc_chunk.offset,
                chunks=tuple(chunks),
                objects=objects,
            )
        )
        covered_until = cursor

    if not banks:
        raise EternalAudioError(
            "pck_no_banks",
            "no supported embedded Wwise banks were found",
        )
    state_groups = set()
    for bank in banks:
        for chunk in bank.chunks:
            if chunk.tag != "STMG":
                continue
            try:
                settings = hirc_v135.parse_stmg(data[chunk.payload_offset:chunk.payload_offset + chunk.payload_length])
            except hirc_v135.V135Error as exc:
                raise EternalAudioError("stmg_shape", str(exc), offset=chunk.payload_offset) from exc
            state_groups.update(row["group_id"] for row in settings["state_groups"])
    return EmbeddedBanks(
        byte_length=len(data),
        sha256=_sha256(data),
        banks=tuple(banks),
        state_groups=tuple(sorted(state_groups)),
    )


@dataclass(frozen=True)
class SndRecordOccurrence:
    record_offset: int
    record_length: int
    record_sha256: str
    payload_offset: int
    payload_length: int
    payload_sha256: str
    pcm_size: int

    def receipt(self) -> dict:
        return {
            "record_offset": self.record_offset,
            "record_length": self.record_length,
            "record_sha256": self.record_sha256,
            "payload_offset": self.payload_offset,
            "payload_length": self.payload_length,
            "payload_sha256": self.payload_sha256,
            "pcm_size": self.pcm_size,
        }


@dataclass(frozen=True)
class SndMedia:
    source_id: int
    occurrences: tuple[SndRecordOccurrence, ...]
    codec_framing: str = "ogg_opus"

    @property
    def canonical(self) -> SndRecordOccurrence:
        return self.occurrences[0]

    @property
    def record_offset(self) -> int:
        return self.canonical.record_offset

    @property
    def record_length(self) -> int:
        return self.canonical.record_length

    @property
    def record_sha256(self) -> str:
        return self.canonical.record_sha256

    @property
    def payload_offset(self) -> int:
        return self.canonical.payload_offset

    @property
    def payload_length(self) -> int:
        return self.canonical.payload_length

    @property
    def payload_sha256(self) -> str:
        return self.canonical.payload_sha256

    @property
    def pcm_size(self) -> int:
        return self.canonical.pcm_size

    def receipt(self) -> dict:
        return {
            "source_id": self.source_id,
            **self.canonical.receipt(),
            "occurrence_count": len(self.occurrences),
            "record_occurrences": [
                occurrence.receipt() for occurrence in self.occurrences
            ],
            "container": "sfx.snd",
            "codec_framing": self.codec_framing,
        }


def _payload_matches_framing(
    payload: bytes,
    codec_framing: str,
) -> bool:
    if codec_framing == "ogg_opus":
        return payload.startswith(b"OggS")
    if codec_framing == "riff_wem":
        return (
            len(payload) >= 12
            and payload[:4] == b"RIFF"
            and payload[8:12] == b"WAVE"
            and struct.unpack_from("<I", payload, 4)[0] + 8
            == len(payload)
        )
    return False


def resolve_snd_media(
    data: bytes,
    source_id: int,
    *,
    codec_framing: str = "ogg_opus",
) -> SndMedia:
    """Resolve one source id to one exact media body and all record aliases."""

    data = _require_bytes(data, "sfx_snd")
    if codec_framing not in {"ogg_opus", "riff_wem"}:
        raise EternalAudioError(
            "snd_codec_framing",
            "SND media framing must be an evidenced exact codec",
            identity=codec_framing,
        )
    if (
        isinstance(source_id, bool)
        or not isinstance(source_id, int)
        or not 0 < source_id <= 0xFFFFFFFF
    ):
        raise EternalAudioError(
            "snd_source_identity",
            "source id must be a nonzero uint32",
            identity=source_id,
        )
    needle = struct.pack("<I", source_id)
    candidates = []
    cursor = 0
    while True:
        identity_offset = data.find(needle, cursor)
        if identity_offset < 0:
            break
        cursor = identity_offset + 1
        record_offset = identity_offset - 16
        if record_offset < 0 or record_offset + 32 > len(data):
            continue
        payload_length = struct.unpack_from("<I", data, identity_offset + 4)[0]
        payload_offset = struct.unpack_from("<I", data, identity_offset + 8)[0]
        pcm_size = struct.unpack_from("<I", data, identity_offset + 12)[0]
        payload_end = payload_offset + payload_length
        if (
            payload_length == 0
            or payload_offset == 0
            or payload_end > len(data)
            or not _payload_matches_framing(
                data[payload_offset:payload_end],
                codec_framing,
            )
        ):
            continue
        record = data[record_offset : record_offset + 32]
        payload = data[payload_offset:payload_end]
        candidates.append(
            SndRecordOccurrence(
                record_offset=record_offset,
                record_length=32,
                record_sha256=_sha256(record),
                payload_offset=payload_offset,
                payload_length=payload_length,
                payload_sha256=_sha256(payload),
                pcm_size=pcm_size,
            )
        )
    if not candidates:
        raise EternalAudioError(
            "snd_media_missing",
            "source id has no structurally valid sfx.snd record",
            identity=source_id,
        )
    unique = {
        (
            item.record_offset,
            item.record_length,
            item.record_sha256,
            item.payload_offset,
            item.payload_length,
            item.payload_sha256,
            item.pcm_size,
        ): item
        for item in candidates
    }
    occurrences = tuple(
        sorted(
            unique.values(),
            key=lambda item: (
                item.record_offset,
                item.payload_offset,
                item.record_sha256,
            ),
        )
    )
    media_identities = {
        (
            item.payload_length,
            item.payload_sha256,
            item.pcm_size,
        )
        for item in occurrences
    }
    if len(media_identities) != 1:
        raise EternalAudioError(
            "snd_media_ambiguous",
            "source id records disagree on payload hash, length, or PCM size",
            identity=source_id,
        )
    return SndMedia(
        source_id=source_id,
        occurrences=occurrences,
        codec_framing=codec_framing,
    )


def _normalize_sfx_snd_identity(
    value: Mapping[str, object],
) -> dict[str, object]:
    if (
        not isinstance(value, Mapping)
        or set(value) != {"byte_length", "sha256"}
        or type(value["byte_length"]) is not int
        or value["byte_length"] <= 0
        or not isinstance(value["sha256"], str)
        or re.fullmatch(r"[0-9a-f]{64}", value["sha256"]) is None
    ):
        raise EternalAudioError(
            "snd_identity",
            "sfx.snd identity must be an exact byte-length and lowercase SHA-256",
            identity="sfx_snd",
        )
    return {
        "byte_length": value["byte_length"],
        "sha256": value["sha256"],
    }


def _normalize_snd_media_authorities(
    media_authorities: Mapping[int, SndMedia] | Iterable[SndMedia],
    *,
    sfx_snd_byte_length: int,
) -> dict[int, SndMedia]:
    if isinstance(media_authorities, Mapping):
        raw_rows = []
        for source_id, media in media_authorities.items():
            if type(source_id) is not int or (
                type(media) is SndMedia and source_id != media.source_id
            ):
                raise EternalAudioError(
                    "snd_media_authority",
                    "SND media mapping keys must exactly match uint32 source ids",
                    identity=source_id,
                )
            raw_rows.append(media)
    else:
        if isinstance(media_authorities, (str, bytes, bytearray)):
            raise EternalAudioError(
                "snd_media_authority",
                "SND media authorities must be an exact iterable or mapping",
                identity="media_authorities",
            )
        try:
            raw_rows = list(media_authorities)
        except TypeError as exc:
            raise EternalAudioError(
                "snd_media_authority",
                "SND media authorities must be an exact iterable or mapping",
                identity="media_authorities",
            ) from exc

    normalized: dict[int, SndMedia] = {}
    for media in raw_rows:
        if (
            type(media) is not SndMedia
            or type(media.source_id) is not int
            or not 0 < media.source_id <= 0xFFFFFFFF
            or media.codec_framing not in {"ogg_opus", "riff_wem"}
            or type(media.occurrences) is not tuple
            or not media.occurrences
        ):
            raise EternalAudioError(
                "snd_media_authority",
                "SND media authority has an invalid identity, codec, or inventory",
                identity=getattr(media, "source_id", None),
            )
        if media.source_id in normalized:
            raise EternalAudioError(
                "snd_media_authority_duplicate",
                "SND media authority source id is duplicated",
                identity=media.source_id,
            )

        occurrence_identities = []
        occurrence_order = []
        media_identities = set()
        record_offsets = set()
        for occurrence in media.occurrences:
            if (
                type(occurrence) is not SndRecordOccurrence
                or type(occurrence.record_offset) is not int
                or occurrence.record_offset < 0
                or occurrence.record_length != 32
                or occurrence.record_offset + occurrence.record_length
                > sfx_snd_byte_length
                or not isinstance(occurrence.record_sha256, str)
                or re.fullmatch(
                    r"[0-9a-f]{64}",
                    occurrence.record_sha256,
                )
                is None
                or type(occurrence.payload_offset) is not int
                or not 0 < occurrence.payload_offset <= 0xFFFFFFFF
                or type(occurrence.payload_length) is not int
                or not 0 < occurrence.payload_length <= 0xFFFFFFFF
                or occurrence.payload_offset + occurrence.payload_length
                > sfx_snd_byte_length
                or not isinstance(occurrence.payload_sha256, str)
                or re.fullmatch(
                    r"[0-9a-f]{64}",
                    occurrence.payload_sha256,
                )
                is None
                or type(occurrence.pcm_size) is not int
                or not 0 <= occurrence.pcm_size <= 0xFFFFFFFF
            ):
                raise EternalAudioError(
                    "snd_media_authority",
                    "SND media occurrence is malformed or outside its source",
                    identity=media.source_id,
                )
            identity = (
                occurrence.record_offset,
                occurrence.record_length,
                occurrence.record_sha256,
                occurrence.payload_offset,
                occurrence.payload_length,
                occurrence.payload_sha256,
                occurrence.pcm_size,
            )
            occurrence_identities.append(identity)
            occurrence_order.append(
                (
                    occurrence.record_offset,
                    occurrence.payload_offset,
                    occurrence.record_sha256,
                )
            )
            media_identities.add(
                (
                    occurrence.payload_length,
                    occurrence.payload_sha256,
                    occurrence.pcm_size,
                )
            )
            record_offsets.add(occurrence.record_offset)
        if (
            len(set(occurrence_identities)) != len(occurrence_identities)
            or len(record_offsets) != len(media.occurrences)
            or occurrence_order != sorted(occurrence_order)
            or len(media_identities) != 1
        ):
            raise EternalAudioError(
                "snd_media_authority",
                "SND media occurrences are duplicated, unordered, or conflicting",
                identity=media.source_id,
            )
        normalized[media.source_id] = media
    return normalized


def _parse_event_actions(obj: HircObject) -> tuple[int, ...]:
    body = obj.body
    if not body:
        raise EternalAudioError(
            "event_shape",
            "v135 Event body is empty",
            offset=obj.body_offset,
            identity=obj.object_id,
        )
    count = body[0]
    expected = 1 + count * 4
    if len(body) != expected:
        raise EternalAudioError(
            "event_shape",
            "v135 Event body is not the evidenced u8-count action vector",
            offset=obj.body_offset,
            identity=obj.object_id,
        )
    action_ids = (
        tuple(struct.unpack_from(f"<{count}I", body, 1)) if count else ()
    )
    if len(set(action_ids)) != len(action_ids):
        raise EternalAudioError(
            "duplicate_event_action",
            "Event contains a duplicate Action identity",
            offset=obj.body_offset,
            identity=obj.object_id,
        )
    return action_ids


def _parse_action(obj: HircObject) -> tuple[int, int]:
    if len(obj.body) < 6:
        raise EternalAudioError(
            "action_shape",
            "v135 Action body is shorter than action type and target id",
            offset=obj.body_offset,
            identity=obj.object_id,
        )
    return struct.unpack_from("<HI", obj.body, 0)


def state_target(action: dict, groups: tuple[int, ...]) -> tuple[int, int]:
    """A global SetState repeats the value in the target field. It has no media edge."""
    group, value = action["group_id"], action["target_value"]
    if action["is_bus"] or group not in groups or value != action["target"]:
        raise EternalAudioError("state_target", "Invalid or unregistered STMG state target",
                                identity=(group, value, action["target"]))
    return group, value


def _parse_sound(obj: HircObject) -> dict:
    if len(obj.body) < 13:
        raise EternalAudioError(
            "sound_shape",
            "v135 Sound body is shorter than evidenced source fields",
            offset=obj.body_offset,
            identity=obj.object_id,
        )
    plugin_id = struct.unpack_from("<I", obj.body, 0)[0]
    stream_type = obj.body[4]
    source_id = struct.unpack_from("<I", obj.body, 5)[0]
    in_memory_media_size = struct.unpack_from("<I", obj.body, 9)[0]
    if source_id == 0:
        raise EternalAudioError(
            "sound_source_identity",
            "Sound source id must be nonzero",
            offset=obj.body_offset + 5,
            identity=obj.object_id,
        )
    return {
        "plugin_id": plugin_id,
        "stream_type": stream_type,
        "source_id": source_id,
        "in_memory_media_size": in_memory_media_size,
    }


def _counted_id_runs(
    body: bytes,
    *,
    object_ids: set[int],
    require_known: bool,
) -> list[tuple[int, tuple[int, ...]]]:
    candidates = []
    for offset in range(0, max(0, len(body) - 3)):
        count = struct.unpack_from("<I", body, offset)[0]
        if not 1 <= count <= _MAX_VECTOR_COUNT:
            continue
        end = offset + 4 + count * 4
        if end > len(body):
            continue
        identities = tuple(struct.unpack_from(f"<{count}I", body, offset + 4))
        if len(set(identities)) != len(identities):
            continue
        if require_known and not all(item in object_ids for item in identities):
            continue
        candidates.append((offset, identities))
    return candidates


def _parse_ranseq_layout(
    obj: HircObject,
    *,
    object_ids: set[int],
) -> dict:
    body = obj.body
    candidates = []
    for child_offset, children in _counted_id_runs(
        body,
        object_ids=object_ids,
        require_known=False,
    ):
        if child_offset < 6:
            continue
        playlist_offset = child_offset + 4 + 4 * len(children)
        if playlist_offset + 2 > len(body):
            continue
        playlist_count = struct.unpack_from("<H", body, playlist_offset)[0]
        if playlist_count != len(children):
            continue
        if playlist_offset + 2 + playlist_count * 8 != len(body):
            continue
        playlist = tuple(
            struct.unpack_from("<II", body, playlist_offset + 2 + index * 8)
            for index in range(playlist_count)
        )
        if (
            Counter(play_id for play_id, _weight in playlist)
            != Counter(children)
            or any(weight == 0 for _play_id, weight in playlist)
        ):
            continue
        candidates.append(
            {
                "children_offset": child_offset,
                "children": children,
                "playlist_offset": playlist_offset,
                "playlist": playlist,
                "avoid_repeat": struct.unpack_from(
                    "<H", body, child_offset - 6
                )[0],
                "transition_mode": body[child_offset - 4],
                "random_mode": body[child_offset - 3],
                "mode": body[child_offset - 2],
                "bit_vector": body[child_offset - 1],
            }
        )
    if not candidates:
        raise EternalAudioError(
            "container_edges_unresolved",
            "random/sequence child and playlist tail is unsupported or malformed",
            offset=obj.body_offset,
            identity=obj.object_id,
        )
    if len(candidates) != 1:
        raise EternalAudioError(
            "container_edges_ambiguous",
            "random/sequence body has multiple valid child-list interpretations",
            offset=obj.body_offset,
            identity=obj.object_id,
        )
    result = candidates[0]
    missing = [item for item in result["children"] if item not in object_ids]
    if missing:
        raise EternalAudioError(
            "dangling_container_edge",
            f"container references missing HIRC objects {missing!r}",
            offset=obj.body_offset + result["children_offset"],
            identity=obj.object_id,
        )
    return result


def _parse_generic_container_children(
    obj: HircObject,
    *,
    object_ids: set[int],
) -> tuple[int, tuple[int, ...]]:
    candidates = _counted_id_runs(
        obj.body,
        object_ids=object_ids,
        require_known=True,
    )
    if not candidates:
        raise EternalAudioError(
            "container_edges_unresolved",
            "container has no evidenced count-prefixed child vector",
            offset=obj.body_offset,
            identity=obj.object_id,
        )
    longest = max(len(children) for _offset, children in candidates)
    finalists = [
        item for item in candidates if len(item[1]) == longest
    ]
    if len(finalists) != 1:
        raise EternalAudioError(
            "container_edges_ambiguous",
            "container has multiple equally plausible child vectors",
            offset=obj.body_offset,
            identity=obj.object_id,
        )
    return finalists[0]


def _normalize_inert_identities(
    values: Iterable[int],
    *,
    label: str,
    maximum: int,
) -> frozenset[int]:
    try:
        items = tuple(values)
    except TypeError as exc:
        raise EternalAudioError(
            "inert_policy",
            f"{label} must be an iterable of integer identities",
            identity=label,
        ) from exc
    normalized = set()
    for value in items:
        if (
            isinstance(value, bool)
            or not isinstance(value, int)
            or not 0 <= value <= maximum
        ):
            raise EternalAudioError(
                "inert_policy",
                f"{label} contains an out-of-range identity",
                identity=value,
            )
        normalized.add(value)
    return frozenset(normalized)


def _requested_event_names(
    event_names: Iterable[str],
) -> tuple[str, ...]:
    try:
        names = tuple(event_names)
    except TypeError as exc:
        raise EternalAudioError(
            "event_selection",
            "event_names must be an iterable of exact event names",
        ) from exc
    if not names:
        raise EternalAudioError(
            "event_selection",
            "at least one exact event name is required",
        )
    canonical = []
    seen = set()
    for name in names:
        folded = canonical_event_identity(name)
        if folded is None:
            raise EternalAudioError(
                "event_selection",
                "selected event name is not a canonical audio-event identity",
                identity=name,
            )
        if folded in seen:
            raise EternalAudioError(
                "event_selection",
                "duplicate selected event identity",
                identity=name,
            )
        seen.add(folded)
        canonical.append(folded)
    return tuple(sorted(canonical))


def recover_audio_graph(
    soundmetadata: bytes,
    sfx_pck: bytes,
    sfx_snd: bytes,
    *,
    event_names: Iterable[str],
    inert_action_types: Iterable[int] = (),
    inert_hirc_types: Iterable[int] = (),
) -> dict:
    """Recover exact selected Event graphs and streamed media receipts.

    Selection is by complete case-insensitive event identity.  Prefixes and
    filename conventions are never interpreted as graph membership.
    """

    metadata = parse_soundmetadata_v23(soundmetadata)
    embedded = parse_embedded_hirc_v135(sfx_pck)
    sfx_snd = _require_bytes(sfx_snd, "sfx_snd")
    return _recover_audio_graph(
        metadata,
        embedded,
        sfx_snd_identity={
            "byte_length": len(sfx_snd),
            "sha256": _sha256(sfx_snd),
        },
        media_resolver=lambda source_id, codec_framing: resolve_snd_media(
            sfx_snd,
            source_id,
            codec_framing=codec_framing,
        ),
        complete_media_ids=None,
        event_names=event_names,
        inert_action_types=inert_action_types,
        inert_hirc_types=inert_hirc_types,
    )


def recover_audio_graph_from_authorities(
    soundmetadata: bytes,
    sfx_pck: bytes,
    *,
    sfx_snd_identity: Mapping[str, object],
    media_authorities: Mapping[int, SndMedia] | Iterable[SndMedia],
    event_names: Iterable[str],
    inert_action_types: Iterable[int] = (),
    inert_hirc_types: Iterable[int] = (),
) -> dict:
    """Recover a graph from complete retained SND-media authorities.

    This is the sparse-safe cold-replay seam.  It preserves the exact original
    ``sfx.snd`` identity in the receipt while resolving media semantically from
    already byte-validated :class:`SndMedia` rows.
    """

    metadata = parse_soundmetadata_v23(soundmetadata)
    embedded = parse_embedded_hirc_v135(sfx_pck)
    identity = _normalize_sfx_snd_identity(sfx_snd_identity)
    media_by_id = _normalize_snd_media_authorities(
        media_authorities,
        sfx_snd_byte_length=identity["byte_length"],
    )

    def resolve_authority(
        source_id: int,
        codec_framing: str,
    ) -> SndMedia:
        media = media_by_id.get(source_id)
        if media is None:
            raise EternalAudioError(
                "snd_media_missing",
                "source id has no retained SND media authority",
                identity=source_id,
            )
        if media.codec_framing != codec_framing:
            raise EternalAudioError(
                "snd_codec_framing_conflict",
                "retained SND media authority conflicts with HIRC framing",
                identity=source_id,
            )
        return media

    return _recover_audio_graph(
        metadata,
        embedded,
        sfx_snd_identity=identity,
        media_resolver=resolve_authority,
        complete_media_ids=frozenset(media_by_id),
        event_names=event_names,
        inert_action_types=inert_action_types,
        inert_hirc_types=inert_hirc_types,
    )


def _recover_audio_graph(
    metadata: SoundMetadata,
    embedded: EmbeddedBanks,
    *,
    sfx_snd_identity: Mapping[str, object],
    media_resolver: Callable[[int, str], SndMedia],
    complete_media_ids: frozenset[int] | None,
    event_names: Iterable[str],
    inert_action_types: Iterable[int],
    inert_hirc_types: Iterable[int],
) -> dict:
    requested = _requested_event_names(event_names)
    allowed_actions = _normalize_inert_identities(
        inert_action_types,
        label="inert_action_types",
        maximum=0xFFFF,
    )
    allowed_objects = _normalize_inert_identities(
        inert_hirc_types,
        label="inert_hirc_types",
        maximum=0xFF,
    )

    metadata_by_name = metadata.by_name()
    bank_by_id = {bank.bank_id: bank for bank in embedded.banks}
    event_locations: dict[int, list[tuple[EmbeddedBank, HircObject]]] = {}
    for bank in embedded.banks:
        for obj in bank.objects:
            if obj.object_type == HIRC_EVENT:
                event_locations.setdefault(obj.object_id, []).append((bank, obj))

    media_by_id: dict[int, SndMedia] = {}
    media_ranges: list[tuple[int, int, int]] = []
    inert_records = []
    resolved_events = []
    action_total = 0
    classified_metadata_only_media: set[int] = set()
    used_inert_action_types: set[int] = set()
    used_inert_hirc_types: set[int] = set()

    for canonical_name in requested:
        metadata_event = metadata_by_name.get(canonical_name)
        if metadata_event is None:
            raise EternalAudioError(
                "metadata_event_missing",
                "selected exact event is absent from soundmetadata",
                identity=canonical_name,
            )
        locations = event_locations.get(metadata_event.event_id, [])
        if not locations:
            raise EternalAudioError(
                "dangling_event",
                "metadata Event identity is absent from all embedded HIRC banks",
                identity=metadata_event.event_id,
            )
        if len(locations) != 1:
            raise EternalAudioError(
                "ambiguous_event",
                "metadata Event identity occurs in multiple embedded HIRC banks",
                identity=metadata_event.event_id,
            )
        bank, event_obj = locations[0]
        if not metadata_event.tail_a_u32:
            raise EternalAudioError(
                "metadata_bank_edges",
                "event has no v23 bank-reference identities",
                offset=metadata_event.record_offset,
                identity=metadata_event.name,
            )
        missing_banks = sorted(
            set(metadata_event.tail_a_u32) - set(bank_by_id)
        )
        if missing_banks:
            raise EternalAudioError(
                "dangling_bank_edge",
                f"metadata references absent embedded banks {missing_banks!r}",
                offset=metadata_event.record_offset,
                identity=metadata_event.name,
            )
        if bank.bank_id not in metadata_event.tail_a_u32:
            raise EternalAudioError(
                "event_bank_mismatch",
                "resolved Event bank is absent from metadata bank references",
                offset=event_obj.record_offset,
                identity=metadata_event.name,
            )

        objects = bank.by_id()
        object_ids = set(objects)
        streamed_sources = set()
        non_media_sources = set()

        def typed_candidates(
            object_id: int,
            allowed_types: set[int] | frozenset[int],
        ) -> tuple[HircObject, ...]:
            return tuple(
                obj
                for obj in objects.get(object_id, ())
                if obj.object_type in allowed_types
            )

        def one_typed_candidate(
            object_id: int,
            allowed_types: set[int] | frozenset[int],
            *,
            missing_code: str,
            mismatch_code: str,
            ambiguous_code: str,
            edge_name: str,
        ) -> HircObject:
            records = objects.get(object_id, ())
            if not records:
                raise EternalAudioError(
                    missing_code,
                    f"{edge_name} targets a missing HIRC object",
                    identity=object_id,
                )
            candidates = typed_candidates(object_id, allowed_types)
            if not candidates:
                raise EternalAudioError(
                    mismatch_code,
                    f"{edge_name} resolves only to unsupported object types "
                    f"{sorted({obj.object_type for obj in records})!r}",
                    offset=records[0].record_offset,
                    identity=object_id,
                )
            if len(candidates) != 1:
                raise EternalAudioError(
                    ambiguous_code,
                    f"{edge_name} resolves to multiple eligible HIRC records",
                    offset=candidates[1].record_offset,
                    identity=object_id,
                )
            return candidates[0]

        def media_for(
            source_id: int,
            *,
            codec_framing: str,
        ) -> SndMedia:
            existing = media_by_id.get(source_id)
            if existing is not None:
                if existing.codec_framing != codec_framing:
                    raise EternalAudioError(
                        "snd_codec_framing_conflict",
                        "one source id is reached through multiple codecs",
                        identity=source_id,
                    )
                return existing
            resolved = media_resolver(source_id, codec_framing)
            if (
                type(resolved) is not SndMedia
                or resolved.source_id != source_id
                or resolved.codec_framing != codec_framing
            ):
                raise EternalAudioError(
                    "snd_media_authority",
                    "SND media resolver returned a foreign authority",
                    identity=source_id,
                )
            occurrence_ranges = sorted(
                {
                    (
                        occurrence.payload_offset,
                        occurrence.payload_offset
                        + occurrence.payload_length,
                    )
                    for occurrence in resolved.occurrences
                }
            )
            for start, end in occurrence_ranges:
                for prior_start, prior_end, prior_id in media_ranges:
                    if start < prior_end and end > prior_start:
                        raise EternalAudioError(
                            "snd_media_overlap",
                            f"media payload overlaps source id {prior_id}",
                            offset=start,
                            identity=source_id,
                        )
                media_ranges.append((start, end, source_id))
            media_by_id[source_id] = resolved
            return resolved

        def resolve_node(object_id: int, path: tuple[int, ...]) -> dict:
            if object_id in path:
                cycle = " -> ".join(str(value) for value in (*path, object_id))
                raise EternalAudioError(
                    "hirc_cycle",
                    f"reachable container graph contains a cycle: {cycle}",
                    identity=object_id,
                )
            records = objects.get(object_id, ())
            if not records:
                raise EternalAudioError(
                    "dangling_hirc_edge",
                    "reachable HIRC edge targets a missing object",
                    identity=object_id,
                )
            eligible_types = set(_CONTAINER_TYPES) | {HIRC_SOUND} | set(
                allowed_objects
            )
            eligible = tuple(
                obj
                for obj in records
                if obj.object_type in eligible_types
            )
            if not eligible:
                raise EternalAudioError(
                    "unclassified_hirc_residual",
                    "reachable HIRC identity resolves only to object types "
                    f"without a parser or inert classification "
                    f"{sorted({obj.object_type for obj in records})!r}",
                    offset=records[0].record_offset,
                    identity=object_id,
                )
            if len(eligible) != 1:
                raise EternalAudioError(
                    "ambiguous_hirc_edge",
                    "reachable HIRC identity resolves to multiple eligible records",
                    offset=eligible[1].record_offset,
                    identity=object_id,
                )
            obj = eligible[0]
            base = {"object": obj.receipt()}
            if obj.object_type == HIRC_SOUND:
                source = _parse_sound(obj)
                if source["plugin_id"] in {
                    STREAMED_OPUS_PLUGIN,
                    STREAMED_WEM_PLUGIN,
                }:
                    if (
                        source["stream_type"] != 2
                        or source["in_memory_media_size"] == 0
                    ):
                        raise EternalAudioError(
                            "streamed_sound_shape",
                            "streamed Sound has unsupported source framing",
                            offset=obj.body_offset,
                            identity=obj.object_id,
                        )
                    codec_framing = (
                        "ogg_opus"
                        if source["plugin_id"] == STREAMED_OPUS_PLUGIN
                        else "riff_wem"
                    )
                    media = media_for(
                        source["source_id"],
                        codec_framing=codec_framing,
                    )
                    streamed_sources.add(source["source_id"])
                    return {
                        **base,
                        "kind": "sound",
                        "source": {
                            **source,
                            "disposition": "resolved_sfx_snd_media",
                            "media": media.receipt(),
                        },
                    }
                if source["plugin_id"] in NON_MEDIA_SOURCE_PLUGINS:
                    if (
                        source["stream_type"] != 0
                        or source["in_memory_media_size"] != 0
                    ):
                        raise EternalAudioError(
                            "non_media_sound_shape",
                            "evidenced non-media source has unsupported framing",
                            offset=obj.body_offset,
                            identity=obj.object_id,
                        )
                    has_companion = (
                        source["plugin_id"] == SINE_SOURCE_PLUGIN
                        or source["source_id"] in objects
                    )
                    companion = (
                        one_typed_candidate(
                            source["source_id"],
                            {HIRC_PLUGIN_OBJECT},
                            missing_code="dangling_non_media_source",
                            mismatch_code="dangling_non_media_source",
                            ambiguous_code="ambiguous_non_media_source",
                            edge_name="non-media Sound source",
                        )
                        if has_companion
                        else None
                    )
                    non_media_sources.add(source["source_id"])
                    if companion is not None:
                        inert_records.append(
                            {
                                "scope": metadata_event.canonical_name,
                                "reason": "evidenced_non_media_plugin_companion",
                                "object": companion.receipt(),
                            }
                        )
                    src_receipt = {
                        **source,
                        "disposition": "non_media_plugin",
                    }
                    if companion is not None:
                        src_receipt["plugin_object"] = companion.receipt()
                    return {
                        **base,
                        "kind": "sound",
                        "source": src_receipt,
                    }
                raise EternalAudioError(
                    "unclassified_sound_plugin",
                    "reachable Sound uses an unsupported source plug-in",
                    offset=obj.body_offset,
                    identity=source["plugin_id"],
                )

            if obj.object_type in _CONTAINER_TYPES:
                if obj.object_type == HIRC_RANDOM_SEQUENCE:
                    layout = _parse_ranseq_layout(
                        obj,
                        object_ids=object_ids,
                    )
                    children = layout["children"]
                    detail = {
                        "children_offset": obj.body_offset
                        + layout["children_offset"],
                        "playlist_offset": obj.body_offset
                        + layout["playlist_offset"],
                        "playlist": [
                            {"play_id": play_id, "weight": weight}
                            for play_id, weight in layout["playlist"]
                        ],
                        "avoid_repeat": layout["avoid_repeat"],
                        "transition_mode": layout["transition_mode"],
                        "random_mode": layout["random_mode"],
                        "mode": layout["mode"],
                        "bit_vector": layout["bit_vector"],
                    }
                else:
                    parsed_exact = None
                    try:
                        from mounts.doom_eternal.eternal.read.audio import hirc_v135 as _hirc

                        if obj.object_type == HIRC_SWITCH:
                            parsed_exact = _hirc.parse_switch(obj.body)
                        elif obj.object_type == HIRC_ACTOR_MIXER:
                            parsed_exact = _hirc.parse_actor_mixer(obj.body)
                    except _hirc.V135Error:
                        parsed_exact = None
                    if parsed_exact is not None:
                        children = tuple(parsed_exact["children"])
                        missing = [item for item in children if item not in object_ids]
                        if missing:
                            raise EternalAudioError(
                                "dangling_container_edge",
                                f"container references missing HIRC objects {missing!r}",
                                offset=obj.body_offset,
                                identity=obj.object_id,
                            )
                        detail = {}
                        if obj.object_type == HIRC_SWITCH:
                            detail.update(
                                {
                                    "group_type": parsed_exact["group_type"],
                                    "group_id": parsed_exact["group_id"],
                                    "default_switch": parsed_exact["default_switch"],
                                    "switch_groups": [
                                        {
                                            "switch_id": sid,
                                            "child_ids": list(cids),
                                        }
                                        for sid, cids in parsed_exact["switch_groups"]
                                    ],
                                }
                            )
                    else:
                        child_offset, children = _parse_generic_container_children(
                            obj,
                            object_ids=object_ids,
                        )
                        detail = {
                            "children_offset": obj.body_offset + child_offset,
                        }
                return {
                    **base,
                    "kind": obj.type_name,
                    **detail,
                    "child_ids": list(children),
                    "children": [
                        resolve_node(child, (*path, object_id))
                        for child in children
                    ],
                }

            if obj.object_type in allowed_objects:
                used_inert_hirc_types.add(obj.object_type)
                inert = {
                    "scope": metadata_event.canonical_name,
                    "reason": "caller_classified_reachable_hirc_type_inert",
                    "object": obj.receipt(),
                }
                inert_records.append(inert)
                return {
                    **base,
                    "kind": "inert",
                    "classification": inert["reason"],
                }
            raise EternalAudioError(
                "unclassified_hirc_residual",
                "reachable HIRC object type has no parser or inert classification",
                offset=obj.record_offset,
                identity=obj.object_type,
            )

        action_rows = []
        action_ids = _parse_event_actions(event_obj)
        if not action_ids:
            raise EternalAudioError(
                "event_without_actions",
                "selected Event has no Actions",
                offset=event_obj.body_offset,
                identity=event_obj.object_id,
            )
        for action_id in action_ids:
            action_obj = one_typed_candidate(
                action_id,
                {HIRC_ACTION},
                missing_code="dangling_action_edge",
                mismatch_code="action_type_mismatch",
                ambiguous_code="ambiguous_action_edge",
                edge_name="Event Action edge",
            )
            action_type, target_id = _parse_action(action_obj)
            action_total += 1
            if action_type == ACTION_SET_STATE:
                try:
                    state = hirc_v135.parse_action(action_obj.body)
                except hirc_v135.V135Error as exc:
                    raise EternalAudioError("action_shape", str(exc), offset=action_obj.body_offset,
                                            identity=action_obj.object_id) from exc
                group, value = state_target(state, embedded.state_groups)
                action_rows.append({
                    "object": action_obj.receipt(),
                    "action_type": action_type,
                    "action_name": "set_state",
                    "target_id": value,
                    "group_id": group,
                    "disposition": "resolved_state_value",
                })
                continue
            if action_type not in ({ACTION_PLAY} | STOP_ACTIONS):
                if action_type not in allowed_actions:
                    raise EternalAudioError(
                        "unclassified_action",
                        "reachable Action subtype has no resolver or inert classification",
                        offset=action_obj.body_offset,
                        identity=action_type,
                    )
                used_inert_action_types.add(action_type)
                targets = objects.get(target_id, ())
                if not targets:
                    raise EternalAudioError(
                        "dangling_action_target",
                        "inert Action references a missing target object",
                        offset=action_obj.body_offset + 2,
                        identity=target_id,
                    )
                if len(targets) != 1:
                    raise EternalAudioError(
                        "ambiguous_action_target",
                        "inert Action target resolves to multiple HIRC records",
                        offset=targets[1].record_offset,
                        identity=target_id,
                    )
                target = targets[0]
                traversable_types = set(_CONTAINER_TYPES) | {
                    HIRC_SOUND
                } | set(allowed_objects)
                if target.object_type not in traversable_types:
                    raise EternalAudioError(
                        "unclassified_hirc_residual",
                        "inert Action target has no graph parser or explicit "
                        "inert HIRC classification",
                        offset=target.record_offset,
                        identity=target.object_type,
                    )
                target_graph = resolve_node(target_id, ())
                inert = {
                    "scope": metadata_event.canonical_name,
                    "reason": "caller_classified_action_type_inert",
                    "action_type": action_type,
                    "object": action_obj.receipt(),
                    "target": target.receipt(),
                }
                inert_records.append(inert)
                action_rows.append(
                    {
                        "object": action_obj.receipt(),
                        "action_type": action_type,
                        "target_id": target_id,
                        "disposition": "inert",
                        "target": target.receipt(),
                        "target_graph": {
                            "disposition": (
                                "resolved_for_source_closure_without_"
                                "action_semantics"
                            ),
                            "graph": target_graph,
                        },
                    }
                )
                continue
            if target_id not in objects:
                raise EternalAudioError(
                    "dangling_action_target",
                    "Action references a missing target object",
                    offset=action_obj.body_offset + 2,
                    identity=target_id,
                )
            if action_type in STOP_ACTIONS:
                one_typed_candidate(
                    target_id,
                    {HIRC_SOUND} | _CONTAINER_TYPES,
                    missing_code="dangling_action_target",
                    mismatch_code="stop_target_shape",
                    ambiguous_code="ambiguous_hirc_edge",
                    edge_name="Stop Action target",
                )
            action_rows.append(
                {
                    "object": action_obj.receipt(),
                    "action_type": action_type,
                    "action_name": (
                        "play" if action_type == ACTION_PLAY else "stop"
                    ),
                    "target_id": target_id,
                    "disposition": (
                        "resolved_play_target"
                        if action_type == ACTION_PLAY
                        else "resolved_stop_target"
                    ),
                    "graph": resolve_node(target_id, ()),
                }
            )

        metadata_media = set(metadata_event.media_ids)
        graph_only_media = streamed_sources - metadata_media
        if graph_only_media:
            raise EternalAudioError(
                "media_set_mismatch",
                "reachable streamed Sound sources are absent from metadata",
                offset=metadata_event.record_offset,
                identity=metadata_event.name,
            )
        metadata_only_media = metadata_media - streamed_sources
        classified_metadata_only_media.update(metadata_only_media)
        resolved_events.append(
            {
                "metadata": metadata_event.receipt(),
                "bank_index": bank.index,
                "bank_id": bank.bank_id,
                "event_object": event_obj.receipt(),
                "actions": action_rows,
                "resolution": {
                    "metadata_media_ids": sorted(metadata_media),
                    "metadata_media_reference_count": len(
                        metadata_event.media_ids
                    ),
                    "metadata_duplicate_media_reference_count": (
                        len(metadata_event.media_ids) - len(metadata_media)
                    ),
                    "graph_media_ids": sorted(streamed_sources),
                    "metadata_only_media_ids": sorted(metadata_only_media),
                    "metadata_only_media_count": len(metadata_only_media),
                    "metadata_only_media_disposition": (
                        "metadata-only-direct-reference"
                    ),
                    "non_media_source_ids": sorted(non_media_sources),
                    "referenced_bank_ids": list(metadata_event.tail_a_u32),
                    "unclassified_residual_count": 0,
                },
            }
        )

    stale_action_types = sorted(allowed_actions - used_inert_action_types)
    if stale_action_types:
        raise EternalAudioError(
            "audio_inert_action_policy_stale",
            "inert Action policy contains types absent from the selected "
            "reachable event graph",
            identity=stale_action_types,
        )
    stale_hirc_types = sorted(allowed_objects - used_inert_hirc_types)
    if stale_hirc_types:
        raise EternalAudioError(
            "audio_inert_hirc_policy_stale",
            "inert HIRC policy contains types absent from the selected "
            "reachable event graph",
            identity=stale_hirc_types,
        )

    if (
        complete_media_ids is not None
        and complete_media_ids != frozenset(media_by_id)
    ):
        extra = sorted(complete_media_ids - set(media_by_id))
        missing = sorted(set(media_by_id) - complete_media_ids)
        raise EternalAudioError(
            "snd_media_authority_extra",
            "retained SND media inventory differs from the reachable graph "
            f"(extra={extra!r}, missing={missing!r})",
            identity=extra[0] if extra else missing[0],
        )

    all_inert_objects = [
        obj
        for bank in embedded.banks
        for obj in bank.objects
        if obj.object_type not in _PARSED_OBJECT_TYPES
    ]
    result = {
        "schema": "doomforge.eternal-audio-graph.v1",
        "format_boundaries": {
            "soundmetadata_version": METADATA_VERSION,
            "wwise_bank_version": WWISE_BANK_VERSION,
            "snd_record_length": 32,
        },
        "inputs": {
            "soundmetadata": metadata.receipt(include_events=False),
            "sfx_pck": embedded.receipt(include_objects=False),
            "sfx_snd": dict(sfx_snd_identity),
        },
        "banks": [
            bank.receipt(include_objects=True) for bank in embedded.banks
        ],
        "events": resolved_events,
        "media": [
            media_by_id[source_id].receipt()
            for source_id in sorted(media_by_id)
        ],
        "inert_records": sorted(
            inert_records,
            key=lambda row: (
                row["scope"],
                row["reason"],
                row["object"]["object_id"],
            ),
        ),
        "diagnostics": {
            "selected_event_count": len(resolved_events),
            "resolved_action_count": action_total,
            "resolved_media_count": len(media_by_id),
            "classified_metadata_only_media_count": len(
                classified_metadata_only_media
            ),
            "inventory_typed_inert_object_count": len(all_inert_objects),
            "reachable_inert_record_count": len(inert_records),
            "unclassified_residual_count": 0,
        },
    }
    return result
