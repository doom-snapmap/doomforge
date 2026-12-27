import pytest

from mounts.cod_waw.codwaw.pickup import reserve_ammo_fields, reserve_pickup_fields
from mounts.cod_waw.codwaw.read.weapon import WeaponDef


@pytest.mark.parametrize("clip,first,maximum", [(71, 355, 355), (115, 700, 700), (8, 5, 40), (4, 0, 20)])
def test_grant_exact_ammo_for_first_and_repeat_pickups(clip, first, maximum):
    weapon = WeaponDef("example", {"clipSize": str(clip), "startAmmo": str(first), "maxAmmo": str(maximum)})
    ammo, gun = "decls/ammo/example", "decls/weapon/example"
    inventory = reserve_ammo_fields(weapon)
    assert inventory == {"count": first or clip, "maxCount": maximum, "sharedAmmoPoolDecl": None,
                         "stackable": True, "singular": False}
    prop = reserve_pickup_fields(weapon, gun, ammo)
    assert prop["inventoryDecl"] == gun
    if first:
        assert prop["additionalInventoryDecl"] == {"num": 1, "item[0]": {"decl": ammo, "count": first, "forceCount": True}}
    else:
        assert "additionalInventoryDecl" not in prop
    assert prop["alternateInventoryDecl"] == {"num": 1, "item[0]": {"decl": ammo, "count": maximum, "forceCount": True}}


def test_invalid_or_empty_reserve():
    # Retail quirk: startAmmo > maxAmmo (e.g. upgraded rocket launcher 40 > 30) widens maxCount.
    clamped = reserve_ammo_fields(WeaponDef("wide", {"clipSize": "3", "startAmmo": "40", "maxAmmo": "30"}))
    assert clamped["maxCount"] == 40 and clamped["count"] == 40
    with pytest.raises(ValueError, match="capacity"):
        reserve_ammo_fields(WeaponDef("bad", {"clipSize": "0", "startAmmo": "10", "maxAmmo": "40"}))
    weapon = WeaponDef("infinite", {"clipSize": "1", "startAmmo": "0", "maxAmmo": "0"})
    assert reserve_pickup_fields(weapon, "gun", "ammo") == {"inventoryDecl": "gun"}
