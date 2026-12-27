from __future__ import annotations

import struct
from copy import deepcopy
from pathlib import Path

import pytest

from mounts.sdk.doom2016.sound.event_catalog import CatalogError, encode_catalog, encode_event, merge_fragments, parse_catalog, serialize_catalog
from mounts.sdk.doom2016.sound.fnv import fnv1_32
from mounts.sdk.local_paths import resolve_local_path


def _event(name: str, *, bus="SFX_NPC_Foley", attenuation="monster_default"):
    def f32(value):
        return {"bits_hex": struct.pack(">f", value).hex(), "value": float(value)}

    return {
        "event_id": fnv1_32(name),
        "name": name,
        "group": "Doomforge",
        "bus": bus,
        "attenuation": attenuation,
        "flags": [0, 1, 0, 0, 0],
        "duration_min": f32(0.1),
        "duration_max": f32(0.1),
        "max_attenuation": f32(1600.0),
        "priority": 50,
        "limit": 0,
    }


def _catalog():
    return {
        "events": [_event("play_base_one"), _event("play_base_two")],
        "buses": [
            {"name": "Master Audio Bus", "parent": ""},
            {"name": "SFX_NPC_Foley", "parent": "Master Audio Bus"},
        ],
        "states": [{"name": "game_mode", "values": ["sp", "mp"]}],
        "switches": [{"name": "surface", "values": ["stone", "metal"]}],
    }


def _fragment(owner: str, event_name: str):
    stem = f"doom_{owner}"
    return {
        "schema": "doomforge.sound-event-fragment.v1",
        "owner": owner,
        "bank": {
            "stem": stem,
            "virtual_path": f"sound/soundbanks/pc/{stem}.bnk",
            "bank_id": fnv1_32(stem),
        },
        "events": [
            {
                "name": event_name,
                "event_id": fnv1_32(event_name),
                "group": "Doomforge",
                "bus": "SFX_NPC_Foley",
                "attenuation": f"doomforge_{owner}_1600",
                "flags": {
                    "looping": False,
                    "is_sfx": True,
                    "ignore_dry_level": False,
                    "is_2d": False,
                    "is_streaming": False,
                },
                "duration_min": 0.1,
                "duration_max": 0.1,
                "max_attenuation": 1600.0,
                "priority": 50,
                "limit": 0,
            }
        ],
    }


def test_catalog_mixed_endian_round_trip_is_byte_identical():
    raw = encode_catalog(_catalog())
    parsed = parse_catalog(raw)

    assert encode_catalog(parsed) == raw
    assert serialize_catalog(parsed) == raw
    assert raw[:4] == struct.pack(">I", 2)
    assert raw[8:12] == struct.pack("<I", len("play_base_one"))
    assert parsed["offsets"]["eof"] == len(raw)


def test_catalog_rejects_trailing_or_truncated_bytes():
    raw = encode_catalog(_catalog())

    with pytest.raises(CatalogError):
        parse_catalog(raw + b"\x00")
    with pytest.raises(CatalogError):
        parse_catalog(raw[:-1])


def test_merge_is_deterministic_and_preserves_base_records_and_global_tail():
    base = parse_catalog(encode_catalog(_catalog()))
    alpha = _fragment("alpha", "play_alpha_probe")
    beta = _fragment("beta", "play_beta_probe")

    first = merge_fragments(base, [beta, alpha])
    second = merge_fragments(base, [alpha, beta])

    assert encode_catalog(first) == encode_catalog(second)
    assert [event["name"] for event in first["events"]] == [
        "play_base_one",
        "play_base_two",
        "play_alpha_probe",
        "play_beta_probe",
    ]
    assert [encode_event(event) for event in first["events"][:2]] == [
        encode_event(event) for event in base["events"]
    ]
    assert first["global_tail"] == base["global_tail"]
    assert encode_catalog(first)[first["offsets"]["bus_table_start"] :] == base["global_tail"]


def test_removing_one_owner_does_not_change_the_other_event_bytes():
    base = parse_catalog(encode_catalog(_catalog()))
    alpha = _fragment("alpha", "play_alpha_probe")
    beta = _fragment("beta", "play_beta_probe")
    both = merge_fragments(base, [alpha, beta])
    beta_only = merge_fragments(base, [beta])

    both_beta = next(event for event in both["events"] if event["name"] == "play_beta_probe")
    one_beta = next(event for event in beta_only["events"] if event["name"] == "play_beta_probe")
    assert encode_event(both_beta) == encode_event(one_beta)


def test_fragment_accepts_safe_bank_stem_independent_of_owner_prefix():
    fragment = _fragment("spider", "play_spider_attack")
    fragment["bank"] = {
        "stem": "doomspider",
        "virtual_path": "sound/soundbanks/pc/doomspider.bnk",
        "bank_id": fnv1_32("doomspider"),
    }

    merged = merge_fragments(
        parse_catalog(encode_catalog(_catalog())),
        [fragment],
    )

    assert merged["events"][-1]["name"] == "play_spider_attack"


def test_merge_rejects_base_name_and_id_collisions():
    base = parse_catalog(encode_catalog(_catalog()))
    duplicate = _fragment("alpha", "play_base_one")

    with pytest.raises(CatalogError, match="event name collision"):
        merge_fragments(base, [duplicate])

    id_collision_catalog = deepcopy(_catalog())
    id_collision_catalog["events"][0]["event_id"] = fnv1_32("play_alpha_probe")
    id_collision_base = parse_catalog(encode_catalog(id_collision_catalog))
    collision = _fragment("alpha", "play_alpha_probe")
    with pytest.raises(CatalogError, match="event id"):
        merge_fragments(id_collision_base, [collision])


@pytest.mark.mounted
def test_installed_catalog_round_trip_when_available():
    try:
        doom_install = resolve_local_path("DOOM_INSTALL")
    except RuntimeError:
        pytest.skip("local DOOM install unavailable")
    path = Path(doom_install) / "base/sound/soundbanks/pc/soundbanksinfo.events"
    if not path.exists():
        pytest.skip("installed DOOM event catalog unavailable")

    raw = path.read_bytes()
    parsed = parse_catalog(raw)
    assert len(raw) == 954682
    assert len(parsed["events"]) == 7649
    assert len(parsed["buses"]) == 59
    assert len(parsed["states"]) == 57
    assert len(parsed["switches"]) == 6
    assert encode_catalog(parsed) == raw
