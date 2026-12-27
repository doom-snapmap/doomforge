"""Check relationships across the package's native weapons, runtime effects and editor configuration."""

import json
from pathlib import Path
import re

from mounts.sdk.core.decl import decltext
from mounts.doom_eternal.eternal.rules.weapon.decls import shot_damage_table


def test_plasma_editor_and_runtime_helpers():
    recipe = json.loads((Path(__file__).resolve().parents[1] / "emit.json").read_text(encoding="utf-8"))
    weapon = recipe["weapon"]
    primaries = {entry["out"] for entry in weapon["variant_overrides"].values()}
    pickups = weapon["pickups"]
    assert len(primaries) == len(pickups) == 5
    assert primaries == {item["weapon_decl"] for item in pickups}
    visible = [item["toybox"] for item in pickups if item["placeable"]]
    assert visible == ["weapons/plasma_rifle"]
    assert set(recipe["editor"]["entity_properties"]) == set(visible)
    properties = recipe["editor"]["entity_properties"][visible[0]]
    assert properties["play_pickup_animation"]["default"] is False
    assert properties["enable_mod_switching"]["default"] is True
    assert properties["arcade_style_pickup"]["default"] is False
    assert "renderModelToUse" in properties["arcade_style_pickup"]["when_true"]
    assert "renderModelToUse" in properties["arcade_style_pickup"]["when_false"]

    effects = weapon["effects"]
    assert set(effects["ribbon_emitters"].values()) <= set(effects["ribbons"])
    for emitter in effects["fx_emitters"].values():
        source = emitter if isinstance(emitter, str) else emitter["fx"]
        assert source in effects["fx"]

    secondaries = weapon["decl_plan"]["secondary_weapons"]
    helper = next(entry for entry in secondaries if entry["out"].endswith("_power_surge"))
    assert helper["out"] not in primaries and helper["pickup_weapon"] in primaries
    tables = {e["charge_damage_table"] for e in secondaries if "charge_damage_table" in e}
    assert tables == {"weapon/plasma_rifle/heat_blast_damage", "weapon/plasma_rifle/power_surge_damage"}
    assert helper["extra_fields"]["chargeInfo"]["chargePerShot"]["maxCharge"] == 45

    assert weapon["no_ammo_cache"]
    for ammo in weapon["decl_plan"]["ammos"]:
        assert ammo["no_ammo_cache"] and ammo["extra_fields"]["ammoType"] == "AMMO_CELL"
    assert set(recipe["vt"]["renderers"]) == {"vulkan", "opengl"}
    assert all(surface["kind"] in {"gun", "pickup", "arcade_pickup"} for surface in recipe["vt"]["materials"].values())
    assert recipe["vt"]["standalone_materials"] == ["art/weapons/plasma/plasma_mod_02_glass"]


def test_native_snap_knots_separate_each_pair_of_achievable_charge_levels():
    source = decltext.parse("""{ edit = { chargeInfo = { chargeItems = { item[0] = {
        chargeProperty = "CHARGE_PROPERTY_PRIMARY_CHARGE_SECONDARY_DAMAGE_SCALE";
        valuesAtShotCount = {
            item[0] = { shotCount = 25; valueFloat = 300; }
            item[1] = { shotCount = 50; valueFloat = 500; }
            item[2] = { shotCount = 75; valueFloat = 700; }
        }
    } } } } }""")
    knots = [(float(x), float(y)) for x, y in re.findall(r"([0-9.]+):([0-9.]+)", shot_damage_table(source))]
    for capacity in (75, 60):
        for shot_count in (capacity // 3, 2 * capacity // 3, capacity):
            for shots in (shot_count - 1, shot_count):
                charge = shots / capacity
                value = next(y for x, y in reversed(knots) if x <= charge)
                assert round(value * 700) == (0, 300, 500, 700)[3 * shots // capacity]
