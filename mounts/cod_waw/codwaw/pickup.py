"""Map T4 ammunition counts to DOOM's native pickup and inventory records."""


def reserve_ammo_fields(weapon):
    """Use one stackable inventory item for the reserve of this unshared ammo."""
    raw_max, capacity = weapon.integer("maxAmmo"), weapon.integer("clipSize")
    start = weapon.integer("startAmmo")
    if capacity <= 0 or raw_max < 0 or start < 0:
        raise ValueError(f"{weapon.name}: invalid magazine or reserve capacity")
    # Retail data quirk: panzerschrek_zombie_upgraded authors startAmmo=40 with maxAmmo=30.
    maximum = max(raw_max, start)
    return {
        "count": start if start > 0 else capacity,
        "maxCount": maximum,
        "sharedAmmoPoolDecl": None,
        "stackable": True,
        "singular": False,
    }


def reserve_pickup_fields(weapon, inventory, ammo):
    """Grant the weapon and its reserve, with an ammo refill on repeat pickup."""
    reserve = reserve_ammo_fields(weapon)
    if not inventory or not ammo:
        raise ValueError("weapon and ammo declaration references are required")
    fields = {"inventoryDecl": inventory}
    start = weapon.integer("startAmmo")
    if start:
        fields["additionalInventoryDecl"] = {
            "num": 1, "item[0]": {"decl": ammo, "count": start, "forceCount": True},
        }
    if reserve["maxCount"]:
        fields["alternateInventoryDecl"] = {
            "num": 1, "item[0]": {"decl": ammo, "count": reserve["maxCount"], "forceCount": True},
        }
    return fields
