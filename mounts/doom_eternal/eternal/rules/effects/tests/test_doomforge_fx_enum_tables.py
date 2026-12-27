"""Enum-pin regression: the 2016 fx enum tables equal a fresh reference parse.

``doomforge/eternal/rules/effects/fx_enums.py`` pins the DOOM 2016 ``fxActionType_t``
and ``fxCondition_t`` name<->value tables generated from
``reference/snaphak_info/enumvals.hpp`` (the project source of record for
enum values).  This module re-derives both tables from the reference file
and fails if reference/ and the pinned module drift, and pins the
portability-matrix facts the FX synthesis domain relies on
(fx-domain-design design.md sections 0 and 1.2, test module 10).
"""

from __future__ import annotations

import io
import os

import pytest

from mounts.doom_eternal.eternal.rules.effects import fx_enums

REPO = os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))))
ENUMVALS = os.path.join(REPO, "reference", "snaphak_info", "enumvals.hpp")


def _reference_text():
    with io.open(ENUMVALS, encoding="utf-8", errors="ignore") as source:
        return source.read()


def test_tables_rederive_from_reference_source_of_record():
    actions, conditions = fx_enums.derive_fx_enum_tables(_reference_text())
    assert actions == fx_enums.FX_ACTION_TYPES
    assert conditions == fx_enums.FX_CONDITIONS


def test_action_type_table_shape():
    assert len(fx_enums.FX_ACTION_TYPES) == fx_enums.FX_ACTION_TYPE_COUNT == 21
    values = fx_enums.FX_ACTION_TYPE_VALUES
    assert values["FX_LIGHT"] == 0
    assert values["FX_PARTICLE"] == 1
    assert values["FX_MODEL"] == 4
    assert values["FX_SOUND"] == 5
    assert values["FX_RIBBON"] == 16
    assert values["FX_FADE_PARENT"] == 17
    assert values["FX_SCREEN_OVERLAY"] == 20


def test_condition_table_shape():
    assert len(fx_enums.FX_CONDITIONS) == fx_enums.FX_CONDITION_COUNT == 576
    values = fx_enums.FX_CONDITION_VALUES
    assert values["FX_NONE"] == 0
    assert values["FX_EXPLOSIVE_ARMED"] == 1
    assert values["FX_WEAPON_START_FIRE"] == 29
    assert values["FX_START_DEATH_1"] == 204
    assert values["FX_START_DEATH_4"] == 207
    assert values["FX_PLASMA_STUN"] == 266
    assert values["FX_BFG_STUN"] == 267
    assert values["FX_PAIN_FALTER_STARTED"] == 273
    assert values["FX_SPAWN_START"] == 393
    assert values["FX_DESPAWN_START"] == 395
    assert values["FX_DESPAWN_STOP"] == 396


def test_eternal_only_tokens_are_absent_from_2016():
    # The portability matrix core: these Eternal fx tokens have no 2016
    # value, which is what drives the fail-closed per-item dispositions.
    assert "FX_RIBBON_2" not in fx_enums.FX_ACTION_TYPE_NAMES
    assert "FX_DESTRUCTIBLE" not in fx_enums.FX_ACTION_TYPE_NAMES
    for eternal_only in (
        "FX_MAN_ON_FIRE",
        "FX_MAN_ON_FIRE_UPGRADED_START",
        "FX_ICE_BOMB_STUN",
        "FX_BUFF_GENERIC",
        "FX_EQUIPMENT_PULL_STUN",
        "FX_SUMMON_START",
        "FX_SUMMON_STOP",
        "FX_START_DEATH_SIGNATURE",
    ):
        assert eternal_only not in fx_enums.FX_CONDITION_NAMES


def test_value_maps_are_bijective_with_the_tuples():
    assert len(fx_enums.FX_ACTION_TYPE_VALUES) == len(fx_enums.FX_ACTION_TYPES)
    assert len(fx_enums.FX_CONDITION_VALUES) == len(fx_enums.FX_CONDITIONS)
    for name, value in fx_enums.FX_ACTION_TYPE_VALUES.items():
        assert fx_enums.FX_ACTION_TYPES[value] == name
    for name, value in fx_enums.FX_CONDITION_VALUES.items():
        assert fx_enums.FX_CONDITIONS[value] == name
    # the sentinels are counts, never table rows
    assert "FX_MAX" not in fx_enums.FX_ACTION_TYPE_NAMES
    assert "FX_MAX_CONDITIONS" not in fx_enums.FX_CONDITION_NAMES


def test_derivation_fails_closed_on_malformed_reference():
    with pytest.raises(fx_enums.FxEnumTableError) as caught:
        fx_enums.derive_fx_enum_tables("static const int FX_LIGHT = 0;\n")
    assert caught.value.code == "fx_enum_sentinel_ambiguous"

    gap = (
        "static const int FX_LIGHT = 0;\n"
        "static const int FX_PARTICLE = 2;\n"
        "static const int FX_MAX = 2;\n"
        "static const int FX_NONE = 0;\n"
        "static const int FX_MAX_CONDITIONS = 1;\n"
    )
    with pytest.raises(fx_enums.FxEnumTableError) as caught:
        fx_enums.derive_fx_enum_tables(gap)
    assert caught.value.code == "fx_enum_block_malformed"
