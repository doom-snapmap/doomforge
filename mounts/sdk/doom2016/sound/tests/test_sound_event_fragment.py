from __future__ import annotations

import json
from copy import deepcopy

import pytest

from mounts.sdk.doom2016.sound.event_catalog import CatalogError, load_fragment, validate_fragment
from mounts.sdk.doom2016.sound.fnv import fnv1_32


def _fragment():
    name = "play_doomforge_hirc_probe"
    stem = "doom_tyrant"
    return {
        "schema": "doomforge.sound-event-fragment.v1",
        "owner": "tyrant",
        "bank": {
            "stem": stem,
            "virtual_path": f"sound/soundbanks/pc/{stem}.bnk",
            "bank_id": fnv1_32(stem),
        },
        "events": [
            {
                "name": name,
                "event_id": fnv1_32(name),
                "group": "Doomforge",
                "bus": "SFX_NPC_Foley",
                "attenuation": "doomforge_tyrant_1600",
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


def test_valid_fragment_normalizes_to_catalog_event_shape():
    fragment = _fragment()
    normalized = validate_fragment(
        fragment,
        installed_buses={"SFX_NPC_Foley"},
        bank_event_ids={fragment["events"][0]["event_id"]},
    )

    assert normalized["owner"] == "tyrant"
    assert normalized["events"][0]["flags"] == [0, 1, 0, 0, 0]
    assert normalized["events"][0]["max_attenuation"]["value"] == 1600.0


@pytest.mark.parametrize(
    ("mutation", "message"),
    [
        (lambda value: value.update(extra=True), "keys"),
        (lambda value: value.pop("owner"), "keys"),
        (lambda value: value.update(schema="v2"), "schema"),
        (lambda value: value.update(owner="Tyrant"), "owner"),
        (lambda value: value["bank"].update(stem="doom_snapmaps"), "bank stem"),
        (lambda value: value["bank"].update(bank_id=1), "bank_id"),
        (lambda value: value["events"][0].update(name="Play_Bad"), "event name"),
        (lambda value: value["events"][0].update(event_id=1), "event_id"),
        (lambda value: value["events"][0].update(bus="UI"), "bus"),
        (lambda value: value["events"][0].update(duration_min=2.0), "duration"),
        (lambda value: value["events"][0].update(max_attenuation=float("nan")), "finite"),
        (lambda value: value["events"][0]["flags"].update(extra=False), "flag keys"),
    ],
)
def test_invalid_fragments_fail_closed(mutation, message):
    fragment = _fragment()
    mutation(fragment)

    with pytest.raises(CatalogError, match=message):
        validate_fragment(
            fragment,
            installed_buses={"SFX_NPC_Foley"},
            bank_event_ids={fnv1_32("play_doomforge_hirc_probe")},
        )


def test_event_must_exist_in_declared_bank():
    with pytest.raises(CatalogError, match="absent from bank"):
        validate_fragment(
            _fragment(), installed_buses={"SFX_NPC_Foley"}, bank_event_ids=set()
        )


def test_duplicate_event_name_or_id_is_rejected_case_insensitively():
    fragment = _fragment()
    fragment["events"].append(deepcopy(fragment["events"][0]))

    with pytest.raises(CatalogError, match="duplicate event"):
        validate_fragment(
            fragment,
            installed_buses={"SFX_NPC_Foley"},
            bank_event_ids={fragment["events"][0]["event_id"]},
        )


def test_load_fragment_reads_and_validates_utf8_json(tmp_path):
    fragment = _fragment()
    path = tmp_path / "events.fragment.json"
    path.write_text(json.dumps(fragment), encoding="utf-8")

    loaded = load_fragment(
        path,
        installed_buses={"SFX_NPC_Foley"},
        bank_event_ids={fragment["events"][0]["event_id"]},
    )

    assert loaded["owner"] == "tyrant"
    assert loaded["events"][0]["name"] == "play_doomforge_hirc_probe"


def test_load_fragment_rejects_duplicate_json_keys(tmp_path):
    path = tmp_path / "events.fragment.json"
    path.write_text('{"schema":"one","schema":"two"}', encoding="utf-8")

    with pytest.raises(CatalogError, match="duplicate JSON key"):
        load_fragment(path)
