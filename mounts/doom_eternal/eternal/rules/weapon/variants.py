"""Resolve Eternal ``perkgroups`` / ``perk`` / ``upgrade`` chains into flat DOOM 2016 weapon variants.

Rule (keyed on Eternal's ``weapon.perkGroups``, ``perkgroups.perkFamilies``, ``perk.upgrades``,
and ``upgrade.modifiersWeapon``):
- Eternal represents each weapon mod as a perk family pointing to a base perk, optional upgrade
  perks, and a mastery perk; each perk lists ``upgrade`` decls whose ``modifiersWeapon`` items
  swap in secondary weapon/ammo/FX/reticle decls and numeric overrides.
- DOOM 2016 represents each weapon mod as one flat weapon decl carrying a single
  ``secondaryFireDecl``.
- This module reads the Eternal chain through inheritance (``core.decl.inherit``) and produces
  concrete :class:`WeaponVariantSpec` objects (one base variant plus one per perk family,
  optionally with upgrades/mastery applied). Any Eternal-only modifier (e.g. weak-point scalars
  or mastery flags) is recorded in ``unhandled_modifiers`` with its reason for the coverage ledger.

Evidence: read from DOOM Eternal ``weapon``, ``perkgroups``, ``perk``, ``upgrade``, and
``weaponreticle`` decls. Grade: read.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Callable

from mounts.sdk.core.decl.decltext import Node, parse, unquote
from mounts.sdk.core.decl.inherit import resolved

# Eternal WMT_* modifier type -> target field path on a DOOM 2016 weapon/damage decl
NUMERIC_MODIFIER_FIELDS: dict[str, tuple[str, str]] = {
    "WMT_WEAPON_CHARGE_TIME": ("weapon", "edit.chargeInfo.chargeTimeMS"),
    "WMT_WEAPON_ZOOM_TIME": ("weapon", "edit.zoomInfo.zoomTime"),
    "WMT_WEAPON_OVERHEAT_DELAY": ("weapon", "edit.heatInfo.overheatDelayMS"),
    "WMT_WEAPON_HEAT_INCREMENT": ("weapon", "edit.heatInfo.heatIncrement"),
    "WMT_WEAPON_HEAT_DECREMENT_RATE": ("weapon", "edit.heatInfo.heatDecrementRate"),
    "WMT_WEAPON_OVERHEAT_EPSILON": ("weapon", "edit.heatInfo.overheatEpsilon"),
    "WMT_WEAPON_MOVEMENT_SPEED_SCALE_ZOOMED": ("weapon", "edit.movementSpeedScaleZoomed"),
    "WMT_WEAPON_OTHER_FIRE_MODE_FIRING_INTERVAL": ("weapon", "edit.otherFireModeFiringInterval"),
    "WMT_WEAPON_DAMAGE_RADIUS_OUTER": ("damage", "edit.damageParms.radius"),
    "WMT_WEAPON_ANIMATED_SPINNY_THING_PER_SHOT_DEGS": ("weapon", "edit.animatedSpinnyThing.perShotDegs"),
    "WMT_WEAPON_ANIMATED_SPINNY_THING_PER_SHOT_DEGS_PER_SECOND": (
        "weapon",
        "edit.animatedSpinnyThing.perShotDegsPerSecond",
    ),
    "WMT_WEAPON_AMMO_UPGRADE_LEVEL": ("ammo", "edit.maxCount"),
}

# Eternal-only weapon modifiers with no DOOM 2016 decl equivalent (recorded in ledger)
ETERNAL_ONLY_MODIFIERS: dict[str, str] = {
    "WMT_WEAPON_ANIMATED_SPINNY_THING_FIRE_MODE_CHANGE_DEGS": (
        "DOOM 2016 has no fireModeChangeDegs on animatedSpinnyThing; bake transform spin into clip"
    ),
    "WMT_WEAPON_ANIMATED_SPINNY_THING_FIRE_MODE_CHANGE_DEGS_PER_SECOND": (
        "DOOM 2016 has no fireModeChangeDegsPerSecond on animatedSpinnyThing"
    ),
    "WMT_WEAPON_MOD_MASTERY": (
        "Eternal mastery flag has no native DOOM 2016 perk-mastery engine consumer"
    ),
    "WMT_WEAPON_DAMAGE_PROJECTILE_WEAK_POINT_IMPACT_EFFECT": (
        "DOOM 2016 demons have no weak-point hit system"
    ),
    "WMT_WEAPON_DAMAGE_PROJECTILE_WEAK_POINT_DAMAGE_SCALAR": (
        "DOOM 2016 demons have no weak-point hit system"
    ),
    "WMT_WEAPON_DAMAGE_PROJECTILE_WEAK_POINT_SELF_DAMAGE_SCALAR": (
        "DOOM 2016 demons have no weak-point hit system"
    ),
    "WMT_WEAPON_DAMAGE_PROJECTILE_WEAK_POINT_PLAYER_DAMAGE_SCALAR": (
        "DOOM 2016 demons have no weak-point hit system"
    ),
    "WMT_WEAPON_DAMAGE_PROJECTILE_WEAK_POINT_DEMON_PLAYER_DAMAGE_SCALAR": (
        "DOOM 2016 demons have no weak-point hit system"
    ),
    "WMT_WEAPON_DAMAGE_PROJECTILE_WEAK_POINT_BOUNCE_SOUND": (
        "DOOM 2016 demons have no weak-point hit system"
    ),
}

SOUND_MODIFIER_FIELDS: dict[str, str] = {
    "WMT_WEAPON_FIRE_SOUND": "fireSound",
    "WMT_WEAPON_ZOOM_IN_SOUND": "zoomInSound",
    "WMT_WEAPON_ZOOM_OUT_SOUND": "zoomOutSound",
    "WMT_WEAPON_PROJECTILE_EXPLODE_SOUND": "explodeSound",
}

_MOD_SELECT_RE = re.compile(r"WEAPON_MOD_SELECT_(\d+)$")

DeclReader = Callable[[str, str], str | Node | None]


@dataclass(frozen=True)
class NumericOverride:
    """One resolved numeric override from an Eternal ``upgrade.modifiersWeapon`` item."""
    modifier_type: str
    target_kind: str        # "weapon", "ammo", "damage"
    field_path: str
    value: float
    operator: str = "MOD_OPERATOR_SET"
    fire_mode: str = "WEAPONFIREMODE_SECONDARY"
    source_upgrade: str = ""


@dataclass(frozen=True)
class ReticleSpec:
    """Parsed Eternal ``weaponreticle`` decl summary."""
    name: str
    style: str
    show_while_zoomed: bool = False
    show_heat: bool = False
    show_charge: bool = False
    show_hostile_target: bool = False
    show_weak_point: bool = False
    pip_count: int = 0
    spin_only_on_zoom: bool = False


@dataclass
class WeaponVariantSpec:
    """Concrete flat DOOM 2016 variant resolved from a base weapon + optional perk family."""
    variant_id: str
    base_weapon: str
    secondary_weapon: str | None = None
    mod_select_index: int = 0
    primary_ammo: str | None = None
    secondary_ammo: str | None = None
    primary_fx: str | None = None
    secondary_fx: str | None = None
    third_person_fx: str | None = None
    projectile_fx: str | None = None
    damage_decl: str | None = None
    reticle_primary: str | None = None
    reticle_secondary: str | None = None
    icon_material: str | None = None
    numeric_overrides: list[NumericOverride] = field(default_factory=list)
    sound_overrides: dict[str, str] = field(default_factory=dict)
    show_hide_1p: Node | None = None
    show_hide_3p: Node | None = None
    applied_upgrades: list[str] = field(default_factory=list)
    unhandled_modifiers: list[dict[str, str]] = field(default_factory=list)


def _as_tree_reader(read_decl: DeclReader) -> Callable[[str, str], Node | None]:
    def _read(kind: str, name: str) -> Node | None:
        if not name:
            return None
        raw = read_decl(kind, name)
        if raw is None:
            return None
        if isinstance(raw, Node):
            return raw
        return parse(raw)
    return _read


def _list_scalars(node: Node | None) -> list[str]:
    if node is None or not node.is_block:
        return []
    out: list[str] = []
    for child in node.children:
        if not child.is_block and child.key.startswith("item["):
            val = unquote(child.value)
            if val:
                out.append(val)
    return out


def _list_blocks(node: Node | None) -> list[Node]:
    if node is None or not node.is_block:
        return []
    return [c for c in node.children if c.is_block and c.key.startswith("item[")]


def parse_mod_select_index(enum_name: str | None) -> int:
    """Convert Eternal ``WEAPON_MOD_SELECT_N`` enum token to integer index ``N`` (default 0)."""
    if not enum_name:
        return 0
    m = _MOD_SELECT_RE.search(enum_name.strip())
    return int(m.group(1)) if m else 0


def _strip_type_prefix(decl_type: str, value: str) -> str:
    prefix = decl_type.lower() + "/"
    return value[len(prefix):] if value.lower().startswith(prefix) else value


def read_reticle(read_decl: DeclReader, reticle_name: str) -> ReticleSpec | None:
    """Read and parse an Eternal ``weaponreticle`` decl through its inherit chain."""
    tree_of = _as_tree_reader(read_decl)
    tree = resolved(tree_of, "weaponreticle", reticle_name)
    if tree is None:
        tree = resolved(tree_of, "weaponreticle", _strip_type_prefix("weaponreticle", reticle_name))
    if tree is None:
        return None
    edit = tree.find("edit") or tree

    def _flag(key: str) -> bool:
        return (unquote(edit.scalar(key)) or "").lower() == "true"

    pip_list = edit.find("heatCustomPipInfo", "pipList")
    pip_count = len(_list_blocks(pip_list))
    if not pip_count and pip_list is not None:
        num_s = unquote(pip_list.scalar("num"))
        if num_s and num_s.isdigit():
            pip_count = int(num_s)

    return ReticleSpec(
        name=reticle_name,
        style=unquote(edit.scalar("style")) or "",
        show_while_zoomed=_flag("showReticleWhileZoomed"),
        show_heat=_flag("showHeat"),
        show_charge=_flag("showCharge"),
        show_hostile_target=_flag("showHostileTarget"),
        show_weak_point=_flag("showHostileTargetWeakPoint"),
        pip_count=pip_count,
        spin_only_on_zoom=_flag("spinOnlyOnZoom"),
    )


def _extract_numeric(data: Node | None) -> float | None:
    if data is None:
        return None
    for key in ("valueFloat", "valueInt", "value"):
        raw = unquote(data.scalar(key))
        if raw is not None:
            try:
                return float(raw)
            except ValueError:
                pass
    return None


def _apply_upgrade(variant: WeaponVariantSpec, upgrade_name: str, tree: Node) -> None:
    edit = tree.find("edit") or tree
    default_fire_mode = unquote(edit.scalar("fireMode")) or "WEAPONFIREMODE_SECONDARY"
    variant.applied_upgrades.append(upgrade_name)

    sh1 = edit.find("showHideMeshInfo")
    if sh1 is not None:
        variant.show_hide_1p = sh1
    sh3 = edit.find("showHideMeshInfo3rd")
    if sh3 is not None:
        variant.show_hide_3p = sh3

    for item in _list_blocks(edit.find("modifiersWeapon")):
        mtype = unquote(item.scalar("type")) or ""
        if not mtype:
            continue
        fmode = unquote(item.scalar("fireMode")) or default_fire_mode
        op = unquote(item.scalar("operator")) or "MOD_OPERATOR_SET"
        data = item.find("data")
        val_decl = unquote(data.scalar("valueDecl")) if data is not None else None
        val_fx = unquote(data.scalar("valueDeclFX")) if data is not None else None

        if mtype == "WMT_WEAPON_DECL_WEAPON":
            if val_decl:
                variant.secondary_weapon = val_decl
        elif mtype == "WMT_WEAPON_DECL_AMMO":
            if val_decl:
                if fmode == "WEAPONFIREMODE_PRIMARY":
                    variant.primary_ammo = val_decl
                else:
                    variant.secondary_ammo = val_decl
        elif mtype == "WMT_WEAPON_FX_DECL":
            fx = val_fx or val_decl
            if fx:
                if fmode == "WEAPONFIREMODE_PRIMARY":
                    variant.primary_fx = fx
                else:
                    variant.secondary_fx = fx
        elif mtype == "WMT_WEAPON_FX_DECL_TP":
            fx = val_fx or val_decl
            if fx:
                variant.third_person_fx = fx
        elif mtype == "WMT_WEAPON_RETICLE_DECL":
            if val_decl:
                if fmode == "WEAPONFIREMODE_PRIMARY":
                    variant.reticle_primary = val_decl
                else:
                    variant.reticle_secondary = val_decl
        elif mtype == "WMT_WEAPON_PROJECTILE_FX_DECL":
            fx = val_fx or val_decl
            if fx:
                variant.projectile_fx = fx
        elif mtype == "WMT_WEAPON_DECL_DAMAGE":
            if val_decl:
                variant.damage_decl = val_decl
        elif mtype in SOUND_MODIFIER_FIELDS:
            snd = (
                (unquote(data.scalar("valueSound")) or unquote(data.scalar("valueDecl")))
                if data is not None
                else None
            )
            if snd:
                variant.sound_overrides[SOUND_MODIFIER_FIELDS[mtype]] = snd
        elif mtype in NUMERIC_MODIFIER_FIELDS:
            num_val = _extract_numeric(data)
            if num_val is not None:
                target_kind, field_path = NUMERIC_MODIFIER_FIELDS[mtype]
                variant.numeric_overrides.append(
                    NumericOverride(
                        modifier_type=mtype,
                        target_kind=target_kind,
                        field_path=field_path,
                        value=num_val,
                        operator=op,
                        fire_mode=fmode,
                        source_upgrade=upgrade_name,
                    )
                )
        elif mtype in ETERNAL_ONLY_MODIFIERS:
            variant.unhandled_modifiers.append({
                "upgrade": upgrade_name,
                "type": mtype,
                "reason": ETERNAL_ONLY_MODIFIERS[mtype],
            })
        else:
            variant.unhandled_modifiers.append({
                "upgrade": upgrade_name,
                "type": mtype,
                "reason": "unrecognized Eternal weapon modifier type",
            })


def _read_decl_flexible(tree_of: Callable[[str, str], Node | None], decl_type: str, name: str) -> Node | None:
    tree = resolved(tree_of, decl_type, name)
    if tree is not None:
        return tree
    stripped = _strip_type_prefix(decl_type, name)
    if stripped != name:
        return resolved(tree_of, decl_type, stripped)
    return None


def resolve_variants(
    read_decl: DeclReader,
    base_weapon_name: str,
    *,
    include_base: bool = True,
    include_upgrades: bool = False,
    include_mastery: bool = False,
    include_mastery_variants: bool = False,
) -> list[WeaponVariantSpec]:
    """Resolve an Eternal base weapon decl and its ``perkGroups`` into concrete flat variants.

    Returns a list containing the base variant (when ``include_base=True``) followed by one
    :class:`WeaponVariantSpec` per perk family declared across the weapon's ``perkGroups``
    (plus an additional ``<mod>_mastered`` variant per family carrying its upgrades and mastery
    when ``include_mastery_variants=True``).
    """
    tree_of = _as_tree_reader(read_decl)
    base_tree = _read_decl_flexible(tree_of, "weapon", base_weapon_name)
    if base_tree is None:
        raise ValueError(f"base weapon decl not found: {base_weapon_name}")
    edit = base_tree.find("edit") or base_tree

    base_ammo = unquote(edit.scalar("initialAmmoDecl"))
    base_fx = unquote(edit.scalar("weaponFX"))
    base_fx_tp = unquote(edit.scalar("thirdPersonWeaponFX"))
    base_reticle = unquote(edit.scalar("reticle"))
    base_sh1 = edit.find("showHideMeshInfo")
    base_sh3 = edit.find("showHideMeshInfo3rd")

    def _build_family_variant(variant_id: str, mod_idx: int, perk_names: list[str]) -> WeaponVariantSpec:
        variant = WeaponVariantSpec(
            variant_id=variant_id,
            base_weapon=base_weapon_name,
            mod_select_index=mod_idx,
            primary_ammo=base_ammo,
            primary_fx=base_fx,
            third_person_fx=base_fx_tp,
            reticle_primary=base_reticle,
            show_hide_1p=base_sh1,
            show_hide_3p=base_sh3,
        )
        for perk_name in perk_names:
            perk_tree = (
                _read_decl_flexible(tree_of, "perks", perk_name)
                or _read_decl_flexible(tree_of, "perk", perk_name)
            )
            if perk_tree is None:
                continue
            perk_edit = perk_tree.find("edit") or perk_tree
            if variant.icon_material is None:
                variant.icon_material = unquote(perk_edit.scalar("iconMaterial"))
            for upg_name in _list_scalars(perk_edit.find("upgrades")):
                upg_tree = _read_decl_flexible(tree_of, "upgrade", upg_name)
                if upg_tree is None:
                    continue
                _apply_upgrade(variant, upg_name, upg_tree)
        return variant

    variants: list[WeaponVariantSpec] = []
    if include_base:
        variants.append(
            WeaponVariantSpec(
                variant_id="base",
                base_weapon=base_weapon_name,
                mod_select_index=0,
                primary_ammo=base_ammo,
                primary_fx=base_fx,
                third_person_fx=base_fx_tp,
                reticle_primary=base_reticle,
                show_hide_1p=base_sh1,
                show_hide_3p=base_sh3,
            )
        )

    perk_group_names = _list_scalars(edit.find("perkGroups"))
    for pg_name in perk_group_names:
        pg_tree = _read_decl_flexible(tree_of, "perkgroups", pg_name)
        if pg_tree is None:
            continue
        pg_edit = pg_tree.find("edit") or pg_tree
        for fam in _list_blocks(pg_edit.find("perkFamilies")):
            base_perk_name = unquote(fam.scalar("base"))
            if not base_perk_name:
                continue
            mod_idx = parse_mod_select_index(unquote(fam.scalar("weaponModSelect")))
            variant_leaf = base_perk_name.rsplit("/", 1)[-1]
            upgrade_perks = _list_scalars(fam.find("upgrades"))
            mastery_perk = unquote(fam.scalar("mastery"))

            perk_names = [base_perk_name]
            if include_upgrades:
                perk_names.extend(upgrade_perks)
            if include_mastery and mastery_perk:
                perk_names.append(mastery_perk)
            variants.append(_build_family_variant(variant_leaf, mod_idx, perk_names))

            if include_mastery_variants and (upgrade_perks or mastery_perk):
                mastered_perks = [base_perk_name, *upgrade_perks]
                if mastery_perk:
                    mastered_perks.append(mastery_perk)
                variants.append(_build_family_variant(f"{variant_leaf}_mastered", mod_idx, mastered_perks))

    return variants


__all__ = [
    "ETERNAL_ONLY_MODIFIERS",
    "NUMERIC_MODIFIER_FIELDS",
    "SOUND_MODIFIER_FIELDS",
    "NumericOverride",
    "ReticleSpec",
    "WeaponVariantSpec",
    "parse_mod_select_index",
    "read_reticle",
    "resolve_variants",
]
