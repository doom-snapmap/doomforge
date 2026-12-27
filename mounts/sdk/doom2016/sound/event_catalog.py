"""DOOM 2016 sound event-catalog codec and per-demon fragment validator."""

from __future__ import annotations

import hashlib
import json
import math
import re
import struct
from collections.abc import Iterable
from pathlib import Path

from mounts.sdk.doom2016.sound.bank_identity import validate_bank_stem
from mounts.sdk.doom2016.sound.fnv import fnv1_32


FLAG_NAMES = ("looping", "is_sfx", "ignore_dry_level", "is_2d", "is_streaming")
FRAGMENT_SCHEMA = "doomforge.sound-event-fragment.v1"
_OWNER_RE = re.compile(r"^[a-z0-9][a-z0-9_]*$")
_EVENT_RE = re.compile(r"^(play|stop)_[a-z0-9_]+$")


class CatalogError(ValueError):
    pass


class _Reader:
    def __init__(self, data: bytes):
        self.data = data
        self.offset = 0

    def take(self, size: int) -> bytes:
        if size < 0 or self.offset + size > len(self.data):
            raise CatalogError(
                f"read past EOF: offset={self.offset} size={size} length={len(self.data)}"
            )
        value = self.data[self.offset : self.offset + size]
        self.offset += size
        return value

    def u32be(self) -> int:
        return struct.unpack(">I", self.take(4))[0]

    def u32le(self) -> int:
        return struct.unpack("<I", self.take(4))[0]

    def i32be(self) -> int:
        return struct.unpack(">i", self.take(4))[0]

    def string(self) -> str:
        size = self.u32le()
        try:
            return self.take(size).decode("utf-8", errors="strict")
        except UnicodeDecodeError as exc:
            raise CatalogError(f"invalid UTF-8 string at offset {self.offset - size}") from exc


def _float_bits(raw: bytes) -> dict:
    return {"bits_hex": raw.hex(), "value": struct.unpack(">f", raw)[0]}


def _pack_string(value: str) -> bytes:
    if not isinstance(value, str):
        raise CatalogError("catalog string field is not a string")
    raw = value.encode("utf-8")
    return struct.pack("<I", len(raw)) + raw


def _parse_event(reader: _Reader) -> dict:
    start = reader.offset
    event_id = reader.u32be()
    strings = [reader.string() for _ in range(4)]
    flags = list(reader.take(5))
    floats = [_float_bits(reader.take(4)) for _ in range(3)]
    priority = reader.i32be()
    limit = reader.i32be()
    end = reader.offset
    return {
        "event_id": event_id,
        "name": strings[0],
        "group": strings[1],
        "bus": strings[2],
        "attenuation": strings[3],
        "flags": flags,
        "duration_min": floats[0],
        "duration_max": floats[1],
        "max_attenuation": floats[2],
        "priority": priority,
        "limit": limit,
        "record_start": start,
        "record_end": end,
        "record_sha256": hashlib.sha256(reader.data[start:end]).hexdigest(),
    }


def encode_event(event: dict) -> bytes:
    try:
        out = bytearray(struct.pack(">I", event["event_id"]))
        for field in ("name", "group", "bus", "attenuation"):
            out += _pack_string(event[field])
        flags = bytes(event["flags"])
        if len(flags) != 5:
            raise CatalogError("event flags must contain exactly five bytes")
        if any(flag not in (0, 1) for flag in flags):
            raise CatalogError("event flags must be boolean bytes")
        out += flags
        for field in ("duration_min", "duration_max", "max_attenuation"):
            bits = bytes.fromhex(event[field]["bits_hex"])
            if len(bits) != 4:
                raise CatalogError(f"{field} must contain four f32 bytes")
            out += bits
        out += struct.pack(">ii", event["priority"], event["limit"])
        return bytes(out)
    except (KeyError, TypeError, ValueError, struct.error) as exc:
        if isinstance(exc, CatalogError):
            raise
        raise CatalogError(f"invalid event record: {exc}") from exc


def _parse_pair_table(reader: _Reader) -> list[dict]:
    return [
        {"name": reader.string(), "parent": reader.string()}
        for _ in range(reader.u32be())
    ]


def _encode_pair_table(rows: list[dict]) -> bytes:
    out = bytearray(struct.pack(">I", len(rows)))
    for row in rows:
        out += _pack_string(row["name"])
        out += _pack_string(row["parent"])
    return bytes(out)


def _parse_group_table(reader: _Reader) -> list[dict]:
    rows = []
    for _ in range(reader.u32be()):
        name = reader.string()
        values = [reader.string() for _ in range(reader.u32be())]
        rows.append({"name": name, "values": values})
    return rows


def _encode_group_table(rows: list[dict]) -> bytes:
    out = bytearray(struct.pack(">I", len(rows)))
    for row in rows:
        out += _pack_string(row["name"])
        out += struct.pack(">I", len(row["values"]))
        for value in row["values"]:
            out += _pack_string(value)
    return bytes(out)


def parse_catalog(data: bytes) -> dict:
    reader = _Reader(bytes(data))
    try:
        event_count_offset = reader.offset
        event_count = reader.u32be()
        event_table_start = reader.offset
        events = [_parse_event(reader) for _ in range(event_count)]
        event_table_end = reader.offset
        bus_table_start = reader.offset
        buses = _parse_pair_table(reader)
        state_table_start = reader.offset
        states = _parse_group_table(reader)
        switch_table_start = reader.offset
        switches = _parse_group_table(reader)
    except (UnicodeDecodeError, struct.error) as exc:
        raise CatalogError(f"invalid event catalog: {exc}") from exc
    if reader.offset != len(data):
        raise CatalogError(f"catalog has {len(data) - reader.offset} unparsed trailing bytes")
    return {
        "events": events,
        "buses": buses,
        "states": states,
        "switches": switches,
        "global_tail": bytes(data[bus_table_start:]),
        "offsets": {
            "event_count": event_count_offset,
            "event_table_start": event_table_start,
            "event_table_end": event_table_end,
            "bus_table_start": bus_table_start,
            "state_table_start": state_table_start,
            "switch_table_start": switch_table_start,
            "eof": reader.offset,
        },
    }


def encode_catalog(catalog: dict) -> bytes:
    try:
        out = bytearray(struct.pack(">I", len(catalog["events"])))
        for event in catalog["events"]:
            out += encode_event(event)
        out += _encode_pair_table(catalog["buses"])
        out += _encode_group_table(catalog["states"])
        out += _encode_group_table(catalog["switches"])
        return bytes(out)
    except (KeyError, TypeError, ValueError, struct.error) as exc:
        if isinstance(exc, CatalogError):
            raise
        raise CatalogError(f"invalid catalog: {exc}") from exc


def serialize_catalog(catalog: dict) -> bytes:
    """Serialize a parsed catalog; named explicitly for authoring callers."""
    return encode_catalog(catalog)


def _exact_keys(value: dict, expected: set[str], label: str) -> None:
    if not isinstance(value, dict):
        raise CatalogError(f"{label} must be an object")
    actual = set(value)
    if actual != expected:
        missing = sorted(expected - actual)
        extra = sorted(actual - expected)
        raise CatalogError(f"{label} keys mismatch: missing={missing} extra={extra}")


def _u32(value, label: str) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or not 0 < value <= 0xFFFFFFFF:
        raise CatalogError(f"{label} must be a nonzero uint32")
    return value


def _i32(value, label: str) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or not -(2**31) <= value < 2**31:
        raise CatalogError(f"{label} must be an int32")
    return value


def _f32(value, label: str, *, nonnegative: bool = True) -> dict:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise CatalogError(f"{label} must be numeric")
    numeric = float(value)
    if not math.isfinite(numeric):
        raise CatalogError(f"{label} must be finite")
    if nonnegative and numeric < 0:
        raise CatalogError(f"{label} must be nonnegative")
    try:
        raw = struct.pack(">f", numeric)
    except (OverflowError, struct.error) as exc:
        raise CatalogError(f"{label} is not finite f32-representable") from exc
    stored = struct.unpack(">f", raw)[0]
    if not math.isfinite(stored):
        raise CatalogError(f"{label} is not finite f32-representable")
    return {"bits_hex": raw.hex(), "value": stored}


def validate_fragment(
    fragment: dict,
    *,
    installed_buses: set[str] | None = None,
    bank_event_ids: set[int] | None = None,
) -> dict:
    _exact_keys(fragment, {"schema", "owner", "bank", "events"}, "fragment")
    if fragment["schema"] != FRAGMENT_SCHEMA:
        raise CatalogError(f"unknown fragment schema {fragment['schema']!r}")

    owner = fragment["owner"]
    if not isinstance(owner, str) or not _OWNER_RE.fullmatch(owner):
        raise CatalogError("owner must match [a-z0-9][a-z0-9_]*")

    bank = fragment["bank"]
    _exact_keys(bank, {"stem", "virtual_path", "bank_id"}, "bank")
    try:
        stem = validate_bank_stem(bank["stem"])
    except ValueError as exc:
        raise CatalogError(f"bank stem: {exc}") from exc
    expected_path = f"sound/soundbanks/pc/{stem}.bnk"
    if bank["virtual_path"] != expected_path:
        raise CatalogError(f"bank virtual_path must be {expected_path!r}")
    bank_id = _u32(bank["bank_id"], "bank_id")
    if bank_id != fnv1_32(stem):
        raise CatalogError("bank_id is not FNV-1(lowercase bank stem)")

    events = fragment["events"]
    if not isinstance(events, list) or not events:
        raise CatalogError("events must be a nonempty array")
    normalized_events = []
    names = set()
    ids = set()
    event_keys = {
        "name",
        "event_id",
        "group",
        "bus",
        "attenuation",
        "flags",
        "duration_min",
        "duration_max",
        "max_attenuation",
        "priority",
        "limit",
    }
    for index, event in enumerate(events):
        _exact_keys(event, event_keys, f"event[{index}]")
        name = event["name"]
        if not isinstance(name, str) or not _EVENT_RE.fullmatch(name):
            raise CatalogError(f"event name {name!r} is not lowercase play_/stop_ identity")
        event_id = _u32(event["event_id"], "event_id")
        if event_id != fnv1_32(name):
            raise CatalogError(f"event_id for {name!r} is not FNV-1(lowercase name)")
        canonical = name.lower()
        if canonical in names or event_id in ids:
            raise CatalogError(f"duplicate event name or id: {name}")
        names.add(canonical)
        ids.add(event_id)
        if bank_event_ids is not None and event_id not in bank_event_ids:
            raise CatalogError(f"event {name!r} is absent from bank HIRC")

        for field in ("group", "bus", "attenuation"):
            if not isinstance(event[field], str):
                raise CatalogError(f"event {name!r} {field} must be a string")
        if installed_buses is not None and event["bus"] not in installed_buses:
            raise CatalogError(f"event {name!r} bus {event['bus']!r} is not installed")

        flags = event["flags"]
        _exact_keys(flags, set(FLAG_NAMES), f"event[{index}] flag keys")
        if any(type(flags[flag]) is not bool for flag in FLAG_NAMES):
            raise CatalogError(f"event {name!r} flags must be booleans")

        duration_min = _f32(event["duration_min"], "duration_min")
        duration_max = _f32(event["duration_max"], "duration_max")
        if duration_min["value"] > duration_max["value"]:
            raise CatalogError(f"event {name!r} duration_min exceeds duration_max")

        normalized_events.append(
            {
                "event_id": event_id,
                "name": name,
                "group": event["group"],
                "bus": event["bus"],
                "attenuation": event["attenuation"],
                "flags": [int(flags[flag]) for flag in FLAG_NAMES],
                "duration_min": duration_min,
                "duration_max": duration_max,
                "max_attenuation": _f32(event["max_attenuation"], "max_attenuation"),
                "priority": _i32(event["priority"], "priority"),
                "limit": _i32(event["limit"], "limit"),
            }
        )

    return {
        "schema": FRAGMENT_SCHEMA,
        "owner": owner,
        "bank": {
            "stem": stem,
            "virtual_path": expected_path,
            "bank_id": bank_id,
        },
        "events": normalized_events,
    }


def _unique_json_object(pairs):
    value = {}
    for key, item in pairs:
        if key in value:
            raise CatalogError(f"duplicate JSON key {key!r}")
        value[key] = item
    return value


def load_fragment(
    path,
    *,
    installed_buses: set[str] | None = None,
    bank_event_ids: set[int] | None = None,
) -> dict:
    """Read one strict UTF-8 fragment and return its normalized catalog form."""
    source = Path(path)
    try:
        raw = source.read_text(encoding="utf-8")
        fragment = json.loads(raw, object_pairs_hook=_unique_json_object)
    except CatalogError:
        raise
    except (OSError, UnicodeError, json.JSONDecodeError) as exc:
        raise CatalogError(f"cannot load event fragment {source}: {exc}") from exc
    return validate_fragment(
        fragment,
        installed_buses=installed_buses,
        bank_event_ids=bank_event_ids,
    )


def merge_fragments(base: dict, fragments: Iterable[dict]) -> dict:
    used_names = {event["name"].lower(): "base" for event in base["events"]}
    used_ids = {
        event["event_id"]: (event["name"].lower(), "base") for event in base["events"]
    }
    installed_buses = {row["name"] for row in base["buses"]}
    normalized = []
    for fragment in fragments:
        candidate_ids = {
            event.get("event_id")
            for event in fragment.get("events", [])
            if isinstance(event, dict)
        }
        normalized.append(
            validate_fragment(
                fragment,
                installed_buses=installed_buses,
                bank_event_ids=candidate_ids,
            )
        )

    custom = []
    used_owners = set()
    used_stems = set()
    used_bank_ids = set()
    used_paths = set()
    for fragment in sorted(normalized, key=lambda item: item["owner"]):
        owner = fragment["owner"].lower()
        bank = fragment["bank"]
        stem = bank["stem"].lower()
        path = bank["virtual_path"].lower()
        if owner in used_owners:
            raise CatalogError(f"owner collision: {owner}")
        if stem in used_stems:
            raise CatalogError(f"bank stem collision: {stem}")
        if path in used_paths:
            raise CatalogError(f"bank path collision: {path}")
        if bank["bank_id"] in used_bank_ids:
            raise CatalogError(f"bank id collision: {bank['bank_id']}")
        used_owners.add(owner)
        used_stems.add(stem)
        used_paths.add(path)
        used_bank_ids.add(bank["bank_id"])

        for event in fragment["events"]:
            name = event["name"].lower()
            if name in used_names:
                raise CatalogError(
                    f"event name collision: {event['name']}: {used_names[name]} vs {owner}"
                )
            if event["event_id"] in used_ids:
                prior_name, prior_owner = used_ids[event["event_id"]]
                raise CatalogError(
                    f"event id collision: {event['event_id']}: "
                    f"{prior_name}/{prior_owner} vs {name}/{owner}"
                )
            used_names[name] = owner
            used_ids[event["event_id"]] = (name, owner)
            custom.append(event)

    merged = {
        "events": list(base["events"])
        + sorted(custom, key=lambda event: event["name"].lower()),
        "buses": base["buses"],
        "states": base["states"],
        "switches": base["switches"],
    }
    return parse_catalog(encode_catalog(merged))
