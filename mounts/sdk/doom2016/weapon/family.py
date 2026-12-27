"""The SnapMap weapon family a weapon that is not one of DOOM 2016's own takes.

``idDeclWeapon::snapWeaponFamily`` is a 32-bit bitmask (``snapWeaponFamily_t``). Three readers (VK 13954591, read):

- the editor's "Weapon Mod" list of a weapon tile (``idMenuPropertyWeaponDeclFromEntity``, the test at
  0x1411a9a10): every Weapons-category Toybox row whose weapon's family ANDs with the list's ``weaponFamily`` is
  offered. A weapon carrying a stock family is offered inside that stock weapon's own tile, among its mods;
- picking a weapon up or being given one (``idUseableWeaponComponent``, 0x1409b4560): a held weapon of the same
  family is removed, so a weapon carrying a stock family takes that stock weapon out of the player's hands;
- the loadout slot picker, which excludes the families the other slots hold.

A family left unset is -1 (the decl's reset value), every bit: such a weapon is offered in every stock weapon's
Weapon Mod list. Stock DOOM 2016 weapons occupy bits 0..15, so custom weapon families take a deterministic bit
in ``1 << 16 .. 1 << 30`` (``65536 .. 1073741824``), written as a decimal string on both ``snapWeaponFamily`` and
a dedicated ``snapPropertyInspector_weaponComponentFromEntity/<weapon_id>.decl`` inspector. ``snapmap-plus``
also dynamically allocates collision-free bits in ``16..30`` across simultaneously loaded weapon mods.
"""

from __future__ import annotations

import hashlib
import re
from typing import Any

from mounts.sdk.doom2016.anim import vocab

FAMILY_PREFIX = "WEAPON_FAMILY_"
UNSET = "WEAPON_FAMILY_NONE"
MOD_LIST_TYPE = "snappropertyinspector_weaponcomponentfromentity"

CUSTOM_BIT_MIN = 16
CUSTOM_BIT_MAX = 30
CUSTOM_BIT_MASK_MIN = 1 << CUSTOM_BIT_MIN
CUSTOM_BIT_MASK_MAX = 1 << CUSTOM_BIT_MAX
EXT_FAMILY_TAG = 0x40000000
EXT_FAMILY_MIN = 1
EXT_FAMILY_MAX = 16383
EXT_FAMILY_VALUE_MIN = EXT_FAMILY_TAG | (EXT_FAMILY_MIN << 16)
EXT_FAMILY_VALUE_MAX = EXT_FAMILY_TAG | (EXT_FAMILY_MAX << 16)

_ENUM = re.compile(r"static const \w+ (" + FAMILY_PREFIX + r"\w+) =")
_WEAPON_FIELD = re.compile(r'\bsnapWeaponFamily\s*=\s*"([^"]*)"')
_LIST_FIELD = re.compile(r'\bweaponFamily\s*=\s*"([^"]*)"')


def families() -> list[str]:
    """Every member of ``snapWeaponFamily_t`` but the unset value, in the enum's order."""
    text = vocab.ENUMVALS.read_text(encoding="utf-8", errors="replace")
    return [name for name in dict.fromkeys(_ENUM.findall(text)) if name != UNSET]


def custom_family_bit(family_id: str) -> int:
    """Deterministic single-bit mask in ``1 << 16 .. 1 << 30`` derived from ``family_id``."""
    key = family_id.strip().lower()
    if not key:
        raise ValueError("family_id must be non-empty")
    digest = hashlib.sha256(key.encode("utf-8")).digest()
    span = CUSTOM_BIT_MAX - CUSTOM_BIT_MIN + 1
    bit = CUSTOM_BIT_MIN + (int.from_bytes(digest[:4], "big") % span)
    return 1 << bit


def custom_family_value(family_id: str) -> str:
    """Decimal string representation of :func:`custom_family_bit` for ``snapWeaponFamily`` / ``weaponFamily``."""
    return str(custom_family_bit(family_id))


def extended_family_id(family_id: str) -> int:
    """Deterministic tagged positive int32 family ID ``0x40000000 | (id << 16)`` (16,383 slots).

    Low 16 bits are zero (no overlap with stock WEAPON_FAMILY_* bits 0..15) and every value is
    strictly below INT_MAX (2,147,483,647), parsing natively through DOOM 2016's atoi() enum
    parser with zero warnings.
    """
    key = family_id.strip().lower()
    if not key:
        raise ValueError("family_id must be non-empty")
    digest = hashlib.sha256(key.encode("utf-8")).digest()
    slot = EXT_FAMILY_MIN + (int.from_bytes(digest[:4], "big") % EXT_FAMILY_MAX)
    return EXT_FAMILY_TAG | (slot << 16)


def extended_family_value(family_id: str) -> str:
    """Decimal string representation of :func:`extended_family_id`."""
    return str(extended_family_id(family_id))


def is_custom_family_value(value: str | None) -> bool:
    """True when ``value`` is a legacy custom bitmask (1<<16..1<<30) or extended tagged family ID."""
    if not value or not value.strip().isdigit():
        return False
    n = int(value.strip())
    if CUSTOM_BIT_MASK_MIN <= n <= CUSTOM_BIT_MASK_MAX and (n & (n - 1)) == 0:
        return True
    return EXT_FAMILY_VALUE_MIN <= n <= EXT_FAMILY_VALUE_MAX and (n & 0xFFFF) == 0


def weapon_family_inspector_decl(weapon_family: str) -> str:
    """Write a ``snapPropertyInspector_weaponComponentFromEntity`` decl bound to ``weapon_family``."""
    if not weapon_family:
        raise ValueError("weapon_family must be non-empty")
    esc = weapon_family.replace("\\", "\\\\").replace('"', '\\"')
    return (
        "{\n"
        "\tedit = {\n"
        f'\t\tweaponFamily = "{esc}";\n'
        "\t}\n"
        "}\n"
    )


def stock_use(stock: Any) -> dict[str, dict[str, list[str]]]:
    """Who names each family in the installed game (a ``StockIndex``): ``{"weapons": {family: [decl, ...]},
    "mod_lists": {family: [inspector, ...]}}``."""
    weapons: dict[str, list[str]] = {}
    lists: dict[str, list[str]] = {}
    for row in stock.rows:
        kind = row.type.lower()
        if kind == "weapon":
            pattern, into = _WEAPON_FIELD, weapons
        elif kind == MOD_LIST_TYPE:
            pattern, into = _LIST_FIELD, lists
        else:
            continue
        for value in pattern.findall(stock.read(row.path or row.name).decode("utf-8", "replace")):
            for family in value.split():
                names = into.setdefault(family, [])
                if row.name not in names:
                    names.append(row.name)
    return {"weapons": weapons, "mod_lists": lists}


def free_families(stock: Any) -> list[str]:
    """The families no stock weapon decl carries and no stock Weapon Mod list names, in the enum's order."""
    use = stock_use(stock)
    return [name for name in families() if name not in use["weapons"] and name not in use["mod_lists"]]


__all__ = [
    "CUSTOM_BIT_MASK_MAX",
    "CUSTOM_BIT_MASK_MIN",
    "CUSTOM_BIT_MAX",
    "CUSTOM_BIT_MIN",
    "EXT_FAMILY_MAX",
    "EXT_FAMILY_MIN",
    "EXT_FAMILY_TAG",
    "EXT_FAMILY_VALUE_MAX",
    "EXT_FAMILY_VALUE_MIN",
    "FAMILY_PREFIX",
    "MOD_LIST_TYPE",
    "UNSET",
    "custom_family_bit",
    "custom_family_value",
    "extended_family_id",
    "extended_family_value",
    "families",
    "free_families",
    "is_custom_family_value",
    "stock_use",
    "weapon_family_inspector_decl",
]
