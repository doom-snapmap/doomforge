"""Player-side DOOM Eternal -> DOOM 2016 weapon, ammo, projectile, and damage decl builders.

Unlike ``eternal/rules/chassis/build.py`` (which converts weapons for AI actors and drops HUD,
shared ammo pool, and player-only fields), these builders preserve the full player weapon
vocabulary that exists in DOOM 2016 build 13954591 and strip Eternal-only fields with explicit
coverage-ledger reasons:

Preserved player-side fields:
- ``sharedAmmoPoolDecl``, ``icon``, ``iconDetails``, ``quickIcon``, ``emptyIcon``, ``selectedIcon``
- ``heatInfo`` (enforcing ``maxHeatPercent = 1`` whenever overheat fields are active)
- ``movementSpeedScaleZoomed``, ``animatedSpinnyThing``, ``triggerMode``, ``usePrimaryFireButton``,
  ``burstInfo``, ``chargeInfo``, ``ironSightZoom``, ``zoomInfo``/``zoomTime``/``zoomedFOV``/
  ``zoomedHandsFOV``/``zoomMode``, ``weaponFX``, ``thirdPersonWeaponFX``, ``shellEmitter``,
  ``showHideMeshInfo``, ``showHideMeshInfo3rd``, ``weaponSelectionGroup``, ``snapWeaponFamily``

Stripped Eternal-only fields (each recorded in ``dropped`` with its reason):
- ``showHideBulletData``, ``fireModeChangeDegs*``, ``suspendDuringModChange``,
  ``stickToImpactPoint``, ``swallowInfo``, ``useAltDeclsOnDirectHit``,
  ``dischargeOverheatedAdditiveAnim``, ``forbidZoomIfOverheated``, ``weaponModSelect``,
  ``FX_PROJECTILE_STUCK_WEAK_POINT``, ``FX_PROJECTILE_EXPLODE_WEAK_POINT``, ``FX_PLAYER_STATUS*``.

Translated, not stripped:
- ``hasAltShoot`` (the fire mode shoots through Eternal's ``alt_shoot`` hands state): DOOM 2016 has no such
  flag and names a fire mode's shoot state itself, so the decl takes ``overrideShootState = "alt_shoot"``
  (``ALT_SHOOT_STATE``; nine stock decls name a state there). Left stripped, the mod's shots played the
  primary's ``shoot`` state.
- ``ammoType`` of an ammo drawn from a DOOM 2016 shared pool is the pool's: Eternal's own is not written.

A key is stripped here only for a reason of its own; a key DOOM 2016 lacks needs no row (the key corpus
drops it, ``_prune_unknown_2016_keys``). A row may not say 2016 lacks a key the corpus holds: a test
holds every such sentence to the corpus (``ABSENCE_CLAIM``).

Evidence: DOOM 2016 reflection dump (``idDeclWeapon``, ``idDeclAmmo``, ``idDeclProjectile``,
``idDamageParms``) compared against DOOM Eternal player weapon decls. Grade: read.
"""

from __future__ import annotations

import copy
from dataclasses import dataclass, field
from typing import Callable, Iterable, Mapping, Sequence

from mounts.sdk.core.decl.decltext import Node, fmt, num, quote, unquote, write
from mounts.sdk.doom2016.decls.build import fix_lists
from mounts.sdk.doom2016.units import UNITS_PER_METRE
from mounts.doom_eternal.eternal.rules.weapon.variants import NumericOverride

ETERNAL_ONLY_WEAPON_FIELDS: dict[str, str] = {
    "edit.showHideBulletData": "DOOM 2016 weapon decl has no showHideBulletData (per-round submesh hiding)",
    "edit.animatedSpinnyThing.fireModeChangeDegs": (
        "DOOM 2016 animatedSpinnyThing has no fireModeChangeDegs field"
    ),
    "edit.animatedSpinnyThing.fireModeChangeDegsPerSecond": (
        "DOOM 2016 animatedSpinnyThing has no fireModeChangeDegsPerSecond field"
    ),
    "edit.animatedSpinnyThing.forceFireModeChangeStartDegs": (
        "DOOM 2016 animatedSpinnyThing has no forceFireModeChangeStartDegs field"
    ),
    "edit.animatedSpinnyThing.fireModeChangeStartDegs": (
        "DOOM 2016 animatedSpinnyThing has no fireModeChangeStartDegs field"
    ),
    "edit.animatedSpinnyThing.suspendDuringModChange": (
        "DOOM 2016 animatedSpinnyThing has no suspendDuringModChange field"
    ),
    "edit.chargeInfo.dischargeOverheatedAdditiveAnim": (
        "DOOM 2016 chargeInfo has no dischargeOverheatedAdditiveAnim field"
    ),
    "edit.chargeInfo.dischargeAdditiveAnimsReversed": (
        "DOOM 2016 chargeInfo has no dischargeAdditiveAnimsReversed field"
    ),
    "edit.chargeInfo.suppressDischargeAdditiveAnimsWhenEmpty": (
        "DOOM 2016 chargeInfo has no suppressDischargeAdditiveAnimsWhenEmpty field"
    ),
    "edit.chargeInfo.dischargeAdditiveAnimFiredSlaveToOverheatDelayDuration": (
        "DOOM 2016 chargeInfo has no dischargeAdditiveAnimFiredSlaveToOverheatDelayDuration field"
    ),
    "edit.chargeInfo.dischargeAdditiveAnimFiredSlaveToOverheatDelayPct": (
        "DOOM 2016 chargeInfo has no dischargeAdditiveAnimFiredSlaveToOverheatDelayPct field"
    ),
    "edit.forbidZoomIfOverheated": "DOOM 2016 weapon decl has no forbidZoomIfOverheated flag",
    "edit.weaponModSelect": "DOOM 2016 flat weapon variants do not use Eternal's weaponModSelect field",
    "edit.perkGroups": "Eternal perkGroups are flattened into concrete DOOM 2016 variant decls",
    "edit.perkCombos": "Eternal perkCombos are flattened into concrete DOOM 2016 variant decls",
    "edit.modUpgradeCost": "Eternal upgrade economy is absent from SnapMap",
    "edit.mastered": "Eternal campaign mastery milestone has no DOOM 2016 weapon field",
    "edit.materialRemapRT": "DOOM 2016 has no ray-tracing material remap table",
    "edit.weaponHaptics": "DOOM 2016 weapon decl has no controller haptics block",
    "edit.heatInfo.heatDecrementInterval": "DOOM 2016 heatInfo cools continuously via heatDecrement without discrete intervals",
    "edit.heatInfo.heatDecrementIntervalSound": "DOOM 2016 heatInfo has no heatDecrementIntervalSound key",
    "edit.heatInfo.overheatEpsilon": "DOOM 2016 heatInfo has no overheatEpsilon key",
    "edit.heatInfo.overheatFireMode": "DOOM 2016 heatInfo applies to the active fire mode without overheatFireMode",
    "edit.animatedSpinnyThing.perShotDelayMS": "DOOM 2016 animatedSpinnyThing has no perShotDelayMS key",
    "edit.animatedSpinnyThing.zeroOnFire": "DOOM 2016 animatedSpinnyThing has no zeroOnFire key",
    "edit.animatedSpinnyThing.inhibitFireAndModeChangeWhileActive": (
        "DOOM 2016 animatedSpinnyThing has no inhibitFireAndModeChangeWhileActive key"
    ),
    "edit.animatedSpinnyThing.spinRPM_RTPCparam": "DOOM 2016 animatedSpinnyThing uses sound_RTPC_spin_rpm instead of spinRPM_RTPCparam",
    "edit.ammoPercentRTPCparam": "DOOM 2016 weapon decl has no ammoPercentRTPCparam key",
    "edit.chargeInfo.chargePercentRTPCparam": "DOOM 2016 chargeInfo has no chargePercentRTPCparam key",
    "edit.showHideMeshHands": "DOOM 2016 weapon decl has no showHideMeshHands block",
    "edit.weaponEntityDef": "DOOM 2016 SnapMap weapons use stock coop weapon entity defaults",
    "edit.uiEntityDefRef": "DOOM 2016 weapon decl has no uiEntityDefRef key",
    "edit.allowZoomWhileFiring": "DOOM 2016 weapon decl has no allowZoomWhileFiring flag",
    "edit.overrideShootLastState": "DOOM 2016 weapon decl has no overrideShootLastState key",
    "edit.desiredBringupDurationMS": "DOOM 2016 uses desiredBringupDurationSecs instead of MS",
    "edit.desiredBringdownDurationMS": "DOOM 2016 uses desiredBringdownDurationSecs instead of MS",
    "edit.chargeProjectile": "DOOM 2016 weapon decl has no chargeProjectile override block",
    "edit.meleeProjectile": "Eternal melee projectile decl absent from DOOM 2016; delegated to stock inherit",
    "edit.meleeSprintProjectile": "Eternal sprint-melee projectile decl absent from DOOM 2016; delegated to stock inherit",
    "edit.declAimAssist": "Eternal aimAssist decl absent from DOOM 2016; delegated to stock inherit",
    "edit.dossierImage": "Eternal dossierImage material absent from DOOM 2016; delegated to stock inherit",
    "edit.shellEmitter": "Eternal breakable shell emitter delegated to stock DOOM 2016 weapon inherit",
}

# Verified additiveOffsetZoomAnim aliases shipped in stock DOOM 2016 player/fp_hands.md6.
STOCK_2016_HANDS_ZOOM_ALIASES: frozenset[str] = frozenset({
    "plasma_rifle_generic/additive_reposition_zoomed",
    "assaultrifles/assaultrifle/additive_reposition_zoomed",
    "assaultrifles/heavy_ar/additive_reposition_zoomed",
    "shotguns/double_barrel/additive_reposition_zoomed",
    "shotguns/shotgun/additive_reposition_zoomed",
    "shotguns/shotgun/additive_reposition_poprockets",
    "shotguns/shotgun/additive_triple_burst_pose",
    "sniperrifles/sniperrifle/additive_reposition_zoomed",
})

# animatedSpinnyThing keys that belong strictly to the secondary (zoomed/charged) fire mode
# so mirroring onto primary never causes idle barrel rotation while hip-firing.
_SECONDARY_ONLY_SPINNY_KEYS: frozenset[str] = frozenset({
    "minDegsPerSecond",
})

ETERNAL_ONLY_PROJECTILE_FIELDS: dict[str, str] = {
    "edit.impactEffectTable": "Eternal impactEffect decl absent from DOOM 2016; delegated to stock inherit",
    "edit.stickToImpactPoint": "DOOM 2016 uses stickOnImpact/stickToActors/stickToEverything without stickToImpactPoint",
    "edit.notHitscanInfo.stickToImpactPoint": "DOOM 2016 uses stickOnImpact/stickToActors/stickToEverything without stickToImpactPoint",
    "edit.swallowInfo": "DOOM 2016 has no Eternal demon swallowInfo mechanic",
    "edit.notHitscanInfo.swallowInfo": "DOOM 2016 has no Eternal demon swallowInfo mechanic",
    "edit.useAltDeclsOnDirectHit": "DOOM 2016 projectile decl has no useAltDeclsOnDirectHit switch",
    "edit.altDamageDecl": (
        "DOOM 2016 reads altDamageDecl for an upgraded or detonated projectile, never for Eternal's direct hit"
    ),
    "edit.altSplashDamageDecl": (
        "DOOM 2016 reads altSplashDamageDecl for a detonated projectile, never for Eternal's direct hit"
    ),
    "edit.explosionTailSounds": "Eternal-only explosion tail table",
    "edit.notHitscanInfo.physicsProperties.massProperties": "no DOOM 2016 projectile massProperties key",
    "edit.notHitscanInfo.physicsProperties.motionProperties": "no DOOM 2016 projectile motionProperties key",
    "edit.notHitscanInfo.launchMuzzleHoldFrames": "DOOM 2016 launches projectiles immediately",
    "edit.notHitscanInfo.removeAtMaxRange": "DOOM 2016 uses maxRange for projectile flight limit",
    "edit.notHitscanInfo.clientStuckTimeoutMS": "DOOM 2016 owns projectile replication without clientStuckTimeoutMS",
    "edit.notHitscanInfo.launchAnim": (
        "Eternal projectile launchAnim alias is absent from DOOM 2016 projectile MD6 models; "
        "FUN_140f5ea80 dereferences NULL+0x10 on missing alias lookup"
    ),
}

ETERNAL_ONLY_DAMAGE_FIELDS: dict[str, str] = {
    "edit.damageParms.ragdollImpulseMag": "Eternal ragdoll impulse scale differs from DOOM 2016; 2016 default kept",
    "edit.damageParms.damageSoundWhenLocalPlayerIsHit_Armor": "DOOM 2016 has no separate armor local-hit sound",
    "edit.damageParms.drainCrucibleMeter": "DOOM 2016 has no special-meter drain on damage",
    "edit.damageParms.damageDirAttackerToTarget": "DOOM 2016 computes damage direction from hit",
    "edit.damageParms.declGoreBehavior": "Eternal goreBehavior decl is not carried; the DOOM 2016 inherit's applies",
    "edit.damageParms.igniteVictimWithPlayerUpgrade": "Eternal player-upgrade ignition flag has no DOOM 2016 key",
}

# The words by which a row's reason says DOOM 2016 lacks the key.
ABSENCE_CLAIM = ("has no", "no DOOM 2016", "without")

# Eternal-only FX condition tokens (exact or prefix match)
ETERNAL_ONLY_FX_CONDITIONS: tuple[str, ...] = (
    "FX_PROJECTILE_STUCK_WEAK_POINT",
    "FX_PROJECTILE_EXPLODE_WEAK_POINT",
)
ETERNAL_ONLY_FX_CONDITION_PREFIXES: tuple[str, ...] = (
    "FX_PLAYER_STATUS",
)

# Metres -> DOOM 2016 units field paths on projectile and damage decls
PROJECTILE_LENGTH_PATHS: frozenset[str] = frozenset({
    "edit.maxRange",
    "edit.optimalRange",
    "edit.tracerInfo.tracerLength",
    "edit.tracerInfo.tracerSpeed",
    "edit.tracerInfo.tracerHeight",
    "edit.notHitscanInfo.speed",
    "edit.notHitscanInfo.minSpeed",
    "edit.notHitscanInfo.maxSpeed",
    "edit.notHitscanInfo.whizByDist",
    "edit.notHitscanInfo.actorClipRadius",
    "edit.notHitscanInfo.grenadeInfo.minSpeed",
    "edit.notHitscanInfo.grenadeInfo.maxSpeed",
})

DAMAGE_LENGTH_PATHS: frozenset[str] = frozenset({
    "edit.damageParms.radius",
    "edit.damageParms.radiusInner",
    "edit.damageParms.startFalloffDistance",
    "edit.damageParms.endFalloffDistance",
    "edit.damageParms.startPBFalloffDistance",
    "edit.damageParms.endPBFalloffDistance",
    "edit.damageParms.knockBack",
    "edit.damageParms.knockUp",
    "edit.damageParms.traceExpansionRadius",
})

_OVERHEAT_TRIGGER_KEYS = ("heatIncrement", "overheatDelayMS", "showHeatBar")

# The hands state an Eternal fire mode with ``hasAltShoot`` shoots through (Eternal's fp_hands subWebs name it).
ALT_SHOOT_STATE = "alt_shoot"

# Secondary trigger mode where holding RMB zooms and LMB fires (e.g. Sticky Bombs, Full Auto).
SECONDARY_HOLD_TRIGGER_MODE = "WEAPONTRIGGERMODE_SECONDARY_HOLD_PRIMARY_PRESS"

_BURST_MODE_INDEX: dict[str, int] = {
    "BURSTMODE_SEMI": 0,
    "BURSTMODE_BURST": 1,
    "BURSTMODE_FULLAUTO": 2,
    "BURSTMODE_SELECTFIRE": 3,
}

RefResolver = Callable[[str, str], str | None]


@dataclass
class BuiltDecl:
    """Result of building one DOOM 2016 player-weapon decl."""
    t16: str
    name: str
    root: Node
    dropped: list[dict[str, str | None]] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)

    @property
    def text(self) -> str:
        return write(self.root)


def _strip_fields(
    node: Node,
    drop_map: dict[str, str],
    decl_name: str,
    t16: str,
    src_decl: str,
    dropped: list[dict[str, str | None]],
    prefix: tuple[str, ...] = (),
) -> None:
    keep: list[Node] = []
    for child in node.children:
        path_parts = (*prefix, child.key)
        path = ".".join(path_parts)
        reason = drop_map.get(path)
        if reason is not None:
            dropped.append({
                "decl": decl_name,
                "type": t16,
                "key": path,
                "value": None if child.is_block else child.value,
                "eternal_decl": src_decl,
                "reason": reason,
            })
            continue
        if child.is_block:
            _strip_fields(child, drop_map, decl_name, t16, src_decl, dropped, path_parts)
        keep.append(child)
    node.children = keep


def _scale_lengths(node: Node, length_paths: frozenset[str], prefix: tuple[str, ...] = ()) -> None:
    for child in node.children:
        path_parts = (*prefix, child.key)
        path = ".".join(path_parts)
        if child.is_block:
            _scale_lengths(child, length_paths, path_parts)
        elif path in length_paths and child.value is not None:
            val = num(child.value)
            if val is not None:
                child.value = fmt(val * UNITS_PER_METRE)


def _resolve_refs(node: Node, resolve: RefResolver | None, prefix: tuple[str, ...] = ()) -> None:
    if resolve is None:
        return
    for child in node.children:
        path_parts = (*prefix, child.key)
        path = ".".join(path_parts)
        if child.is_block:
            _resolve_refs(child, resolve, path_parts)
        elif child.value and child.value.startswith('"'):
            raw = unquote(child.value)
            if raw:
                mapped = resolve(raw, path)
                if mapped is not None and mapped != raw:
                    child.value = quote(mapped) if mapped else "NULL"


def _apply_numeric_overrides(
    root: Node,
    overrides: Sequence[NumericOverride],
    target_kind: str,
    *,
    length_paths: frozenset[str] = frozenset(),
) -> None:
    for ov in overrides:
        if ov.target_kind != target_kind:
            continue
        parts = ov.field_path.split(".")
        if not parts:
            continue
        cur = root
        for part in parts[:-1]:
            cur = cur.ensure(part)
        leaf = parts[-1]
        val = ov.value * UNITS_PER_METRE if ov.field_path in length_paths else ov.value
        existing = cur.scalar(leaf)
        existing_num = num(existing) if existing is not None else None
        if ov.operator == "MOD_OPERATOR_ADD" and existing_num is not None:
            val = existing_num + val
        elif ov.operator == "MOD_OPERATOR_MULTIPLY" and existing_num is not None:
            val = existing_num * val
        cur.set(leaf, fmt(val))


def _ensure_heat_max_percent(edit: Node, notes: list[str]) -> None:
    """Conform Eternal ``heatInfo`` to DOOM 2016 ``idDeclWeapon_heatInfo_t``.

    Renames Eternal ``heatDecrementRate`` to DOOM 2016 ``heatDecrement`` and sets
    ``maxHeatPercent = 1`` whenever overheat fields are active so ``CanOverheat()`` succeeds.
    """
    heat = edit.find("heatInfo")
    if heat is None or not heat.is_block:
        return
    rate_node = heat.get("heatDecrementRate")
    if rate_node is not None:
        if heat.get("heatDecrement") is None:
            rate_node.key = "heatDecrement"
        else:
            heat.children.remove(rate_node)
    has_overheat = any(heat.get(k) is not None for k in _OVERHEAT_TRIGGER_KEYS)
    if has_overheat and heat.get("maxHeatPercent") is None:
        heat.set("maxHeatPercent", "1")
        notes.append("heatInfo.maxHeatPercent set to 1 so DOOM 2016 overheat threshold activates")

    # When an Eternal secondary mode gates multi-shot bursts with heatInfo (e.g. Sticky Bombs)
    # and only uses chargeInfo as a quick zoom/ready gate (no dischargeTimeoutMS), DOOM 2016's
    # idWeapon::DischargeCharge defaults dischargePercentPerShot to 1.0 and discharges on the
    # first shot. Pin dischargePercentPerShot = 0 so heatInfo governs the shot cap without
    # dropping charge or kicking the player out of zoom after shot #1.
    charge = edit.find("chargeInfo")
    if has_overheat and charge is not None and charge.is_block:
        if charge.get("dischargePercentPerShot") is None and charge.get("dischargeTimeoutMS") is None:
            charge.set("dischargePercentPerShot", "0")
            charge.set("dischargeTimeoutMS", "0")
            notes.append(
                "chargeInfo.dischargePercentPerShot/dischargeTimeoutMS set to 0 because heatInfo "
                "governs the multi-shot cap"
            )


def _ensure_secondary_hold_burst_interrupt(
    edit: Node,
    notes: list[str],
    *,
    key_corpus=None,
    explicit_burst_info: object = None,
) -> None:
    """Allow releasing RMB to exit zoom cleanly on ``WEAPONTRIGGERMODE_SECONDARY_HOLD_PRIMARY_PRESS`` modes.

    In DOOM 2016 ``idPlayer::SetZoom`` (VK ``0x140e44fe0``), releasing RMB while a burst/shot is active
    checks ``burstInfo[i].canInterruptBurst`` and early-returns without exiting zoom when ``false``.
    Ensure every active ``burstInfo[i]`` slot sets ``canInterruptBurst = true`` unless the recipe
    explicitly pinned ``canInterruptBurst = false`` on that slot.
    """
    if unquote(edit.scalar("triggerMode")) != SECONDARY_HOLD_TRIGGER_MODE:
        return
    if key_corpus is not None and not key_corpus.has("weapon", "edit.burstInfo.burstInfo[].canInterruptBurst", block=False):
        return
    burst_blk = edit.ensure("burstInfo")
    slot_keys: list[str] = [
        c.key for c in burst_blk.children if c.is_block and c.key.startswith("burstInfo[") and c.key.endswith("]")
    ]
    if "burstInfo[0]" not in slot_keys:
        slot_keys.insert(0, "burstInfo[0]")
    burst_mode = unquote(edit.scalar("initialBurstMode")) or ""
    mode_idx = _BURST_MODE_INDEX.get(burst_mode)
    if mode_idx is not None:
        mode_key = f"burstInfo[{mode_idx}]"
        if mode_key not in slot_keys:
            slot_keys.append(mode_key)
    explicit_map = explicit_burst_info if isinstance(explicit_burst_info, Mapping) else {}
    for key in slot_keys:
        slot_explicit = explicit_map.get(key)
        if isinstance(slot_explicit, Mapping) and slot_explicit.get("canInterruptBurst") is False:
            continue
        slot = burst_blk.ensure(key)
        if slot.scalar("canInterruptBurst") != "true":
            slot.set("canInterruptBurst", "true")
            notes.append(f"burstInfo.{key}.canInterruptBurst set to true so releasing RMB exits zoom cleanly")


def mirror_secondary_spinny_thing(
    primary_edit: Node,
    secondary_spinny: Node | None,
    notes: list[str],
    *,
    explicit_spinny: object = None,
) -> bool:
    """Mirror a variant's secondary ``animatedSpinnyThing`` onto its primary weapon decl.

    In DOOM 2016 ``idWeapon::FireWeapon`` (VK ``0x140f0e110``), ``spin_dps`` and ``target_spin_degs``
    are incremented exclusively from the **primary** ``idDeclWeapon``'s ``animatedSpinnyThing``
    (``weapon->decl + 0x30``), while ``idWeapon::UpdateAnimatedSpinnyThing`` (VK ``0x140f24fa0``)
    advances the active fire mode's spin state. Copying the secondary fire mode's
    ``animatedSpinnyThing`` onto the primary decl guarantees barrel rotation and reticle spin work
    for any weapon whose rotary/spinny mechanism lives on its secondary decl.
    """
    if secondary_spinny is None or not secondary_spinny.is_block or not secondary_spinny.children:
        return False
    explicit_keys = set(explicit_spinny.keys()) if isinstance(explicit_spinny, Mapping) else set()
    existing = primary_edit.find("animatedSpinnyThing")
    if existing is None or not existing.is_block:
        cloned = Node(
            "animatedSpinnyThing",
            children=[
                copy.deepcopy(c)
                for c in secondary_spinny.children
                if c.key not in _SECONDARY_ONLY_SPINNY_KEYS
            ],
        )
        if not cloned.children:
            return False
        primary_edit.children.append(cloned)
        notes.append("animatedSpinnyThing mirrored from secondary weapon decl onto primary decl")
        return True
    changed = False
    for child in secondary_spinny.children:
        if child.is_block or child.key in explicit_keys or child.key in _SECONDARY_ONLY_SPINNY_KEYS:
            continue
        if child.value is not None and existing.scalar(child.key) != child.value:
            existing.set(child.key, child.value)
            changed = True
    if changed:
        notes.append("animatedSpinnyThing fields synchronized from secondary weapon decl onto primary decl")
    return changed


def _lookup_ammo_map(mapping: Mapping[str, int] | None, ammo_ref: str) -> int | None:
    if not mapping:
        return None
    if ammo_ref in mapping:
        return int(mapping[ammo_ref])
    low = ammo_ref.lower()
    if low in mapping:
        return int(mapping[low])
    for k, v in mapping.items():
        kl = k.lower()
        if kl == low or low.endswith("/" + kl) or kl.endswith("/" + low):
            return int(v)
    return None


def _set_inherit_first(root: Node, inherit: str | None) -> None:
    """Place ``inherit = "...";`` as the first child of ``root`` before ``edit``."""
    if inherit is None:
        return
    root.remove("inherit")
    if root.children is None:
        root.children = []
    root.children.insert(0, Node("inherit", value=quote(inherit)))


def _member_of_the_fields_enum(key_corpus, decl_type: str, path: str, value: str) -> bool:
    """Is every word of ``value`` a member of the enum the stock values of this field belong to? The corpus knows the
    words stock decls happen to write at a key; the enum has members none writes (``WEAPON_FAMILY_POWER_WEAPONS``: no
    stock weapon carries it), and 2016 reads those as it reads the others. The enum is the game's own enum the
    written words are members of (``typeinfo.enum_with``)."""
    from mounts.sdk.doom2016.decls import typeinfo as TI

    members: set[str] = set()
    for word in key_corpus._leaf_enum(decl_type, path):
        members |= TI.enum_with(word)
    return bool(members) and all(word in members for word in value.strip('"').split())


def _prune_unknown_2016_keys(
    root: Node,
    decl_type: str,
    decl_name: str,
    src_decl: str,
    dropped: list[dict[str, str | None]],
    key_corpus,
) -> None:
    """Drop any leaf or block whose normalised path is absent from DOOM 2016's key corpus."""
    if key_corpus is None:
        return
    known_paths = key_corpus._paths(decl_type)
    if not known_paths:
        return
    known = set(known_paths.keys())

    def _norm(parts: tuple[str, ...]) -> str:
        import re
        return ".".join(re.sub(r"\[\d+\]", "[]", p) for p in parts)

    def _walk(node: Node, prefix: tuple[str, ...]) -> None:
        keep: list[Node] = []
        for child in node.children:
            parts = (*prefix, child.key)
            npath = _norm(parts)
            if npath == "inherit" or npath == "edit":
                if child.is_block:
                    _walk(child, parts)
                keep.append(child)
                continue
            if child.is_block:
                if key_corpus.has(decl_type, npath, block=True) or any(k.startswith(npath + ".") for k in known):
                    _walk(child, parts)
                    if child.children:
                        keep.append(child)
                else:
                    dropped.append({
                        "decl": decl_name,
                        "type": decl_type,
                        "key": ".".join(parts),
                        "value": None,
                        "eternal_decl": src_decl,
                        "reason": f"no 2016 {decl_type} decl writes this key",
                    })
            else:
                if not key_corpus.has(decl_type, npath, block=False):
                    dropped.append({
                        "decl": decl_name,
                        "type": decl_type,
                        "key": ".".join(parts),
                        "value": child.value,
                        "eternal_decl": src_decl,
                        "reason": f"no 2016 {decl_type} decl writes this key",
                    })
                elif (key_corpus.is_enum_value(child.value) and not key_corpus.enum_ok(decl_type, npath, child.value)
                      and not _member_of_the_fields_enum(key_corpus, decl_type, npath, child.value)):
                    dropped.append({
                        "decl": decl_name,
                        "type": decl_type,
                        "key": ".".join(parts),
                        "value": child.value,
                        "eternal_decl": src_decl,
                        "reason": f"enum value {child.value} absent from 2016 {decl_type} corpus",
                    })
                else:
                    keep.append(child)
        node.children = keep

    _walk(root, ())


def _apply_extra_fields(edit: Node, extra: dict[str, object] | None) -> None:
    if not extra:
        return

    def _set_nested(parent: Node, mapping: dict[str, object]) -> None:
        for k, v in mapping.items():
            if isinstance(v, dict):
                blk = parent.ensure(k)
                _set_nested(blk, v)
            elif isinstance(v, list):
                # A recipe list replaces the source list, including indexed children.
                parent.remove(k)
                children = {f"item[{i}]": item for i, item in enumerate(v)}
                _set_nested(parent.ensure(k), {"num": len(v), **children})
            elif isinstance(v, bool):
                parent.set(k, "true" if v else "false")
            elif isinstance(v, (int, float)):
                parent.set(k, str(v) if isinstance(v, int) else fmt(v))
            elif v is None:
                parent.set(k, "NULL")
            else:
                s = str(v)
                parent.set(k, s if (s.startswith('"') or s == "NULL") else quote(s))

    _set_nested(edit, extra)


def shot_damage_table(source: Node) -> str:
    """A DOOM 2016 snap table for an Eternal primary-charge secondary damage curve."""
    items = source.find("edit", "chargeInfo", "chargeItems")
    prop = next((n for n in items.children if n.is_block and
                 unquote(n.scalar("chargeProperty")) == "CHARGE_PROPERTY_PRIMARY_CHARGE_SECONDARY_DAMAGE_SCALE"),
                None) if items else None
    values = prop.get("valuesAtShotCount") if prop else None
    if values is None:
        raise ValueError("No secondary damage scale valuesAtShotCount in source weapon")
    points = [(int(n.scalar("shotCount")), float(n.scalar("valueFloat")))
              for n in values.children if n.is_block and n.key.startswith("item[")]
    if not points or any(x <= 0 or y < 0 for x, y in points) or sorted(set(x for x, _ in points)) != [x for x, _ in points]:
        raise ValueError("Charge damage thresholds must be positive and strictly increasing")
    maximum = max(v for _, v in points)
    if maximum <= 0:
        raise ValueError("Charge damage is zero at every threshold")
    # Place changes halfway between integral shot counts. A rounded native charge
    # sample exactly on a snap knot can still return the preceding plateau.
    capacity = points[-1][0]
    knots = ["0:0", *(f"{(shots - 0.5) / capacity:.9g}:{value / maximum:.9g}" for shots, value in points)]
    knots.append(f"1:{points[-1][1] / maximum:.9g}")
    return "{ snap clamp min 0 max " + f"{maximum:g}" + " left 0 right 100 {" + ", ".join(knots) + "} }\n"


def _record_drops_in_ctx(ctx, dropped: Sequence[dict[str, str | None]]) -> None:
    if ctx is None:
        return
    for row in dropped:
        ctx.drop(row["decl"], row["type"], row["key"], row["value"], row["eternal_decl"], row["reason"])


def build_player_weapon(
    tree: Node,
    out_name: str,
    *,
    src_decl: str = "",
    inherit: str | None = None,
    secondary_fire_decl: str | None = None,
    initial_ammo_decl: str | None = None,
    valid_ammo_decls: Sequence[str] | None = None,
    ammo_clip_sizes: Mapping[str, int] | None = None,
    ammo_per_shot: Mapping[str, int] | None = None,
    hands_model_md6: str | None = None,
    subweb_normal: str | None = None,
    third_person_md6: str | None = None,
    weapon_fx: str | None = None,
    third_person_fx: str | None = None,
    reticle_decl: str | None = None,
    hud_icon: str | None = None,
    selection_group: int | str | None = None,
    snap_weapon_family: str | None = None,
    show_hide_1p: Node | None = None,
    show_hide_3p: Node | None = None,
    secondary_spinny: Node | None = None,
    is_secondary: bool = False,
    overrides: Sequence[NumericOverride] = (),
    extra_fields: dict[str, object] | None = None,
    resolve: RefResolver | None = None,
    key_corpus=None,
    ctx=None,
) -> BuiltDecl:
    """Build one flat DOOM 2016 player ``weapon`` decl preserving player-only fields."""
    root = copy.deepcopy(tree)
    dropped: list[dict[str, str | None]] = []
    notes: list[str] = []
    src = src_decl or f"weapon/{out_name}"

    _set_inherit_first(root, inherit)

    _strip_fields(root, ETERNAL_ONLY_WEAPON_FIELDS, out_name, "weapon", src, dropped)
    edit = root.ensure("edit")
    alt_shoot = edit.get("hasAltShoot")
    if alt_shoot is not None:
        if alt_shoot.value == "true" and edit.get("overrideShootState") is None:
            edit.set("overrideShootState", quote(ALT_SHOOT_STATE))
            notes.append(f"hasAltShoot written as overrideShootState = \"{ALT_SHOOT_STATE}\"")
        edit.children.remove(alt_shoot)

    # Keep additiveOffsetZoomAnim only when its alias exists in stock DOOM 2016 player/fp_hands.md6.
    zoom_anim = edit.get("additiveOffsetZoomAnim")
    if zoom_anim is not None:
        alias = (unquote(zoom_anim.value) or "").lower()
        if alias not in STOCK_2016_HANDS_ZOOM_ALIASES:
            edit.children.remove(zoom_anim)
            dropped.append({
                "decl": out_name,
                "type": "weapon",
                "key": "edit.additiveOffsetZoomAnim",
                "value": zoom_anim.value,
                "eternal_decl": src,
                "reason": "Eternal fp_hands additive zoom alias absent from stock DOOM 2016 fp_hands.md6",
            })

    # Apply numeric overrides from upgrades (e.g. chargeTimeMS, overheatDelayMS, heatIncrement)
    _apply_numeric_overrides(root, overrides, "weapon")
    if secondary_spinny is not None:
        clean_spinny = copy.deepcopy(secondary_spinny)
        _strip_fields(clean_spinny, ETERNAL_ONLY_WEAPON_FIELDS, out_name, "weapon", src, [], ("edit", "animatedSpinnyThing"))
        mirror_secondary_spinny_thing(
            edit,
            clean_spinny,
            notes,
            explicit_spinny=(extra_fields or {}).get("animatedSpinnyThing"),
        )
    _apply_extra_fields(edit, extra_fields)

    # SnapMap MP weapons disable SP first-pickup intro animations by default; in DOOM 2016
    # idPlayer::InventoryAdded (VK 0x140e28e50) only arms player+0xcdf6 when picking up a weapon
    # auto-switches slots (empty slot 1 or replacing held weapon at slot cap), causing inconsistent
    # intro playback across weapon variants whenever Eternal's SP hasIntroBringup=true is kept.
    if not is_secondary:
        explicit_map = extra_fields if isinstance(extra_fields, Mapping) else {}
        for intro_key in ("hasIntroBringup", "hasIntroAccentBringup"):
            if intro_key in explicit_map:
                continue
            if edit.scalar(intro_key) == "true":
                edit.set(intro_key, "false")
            elif (key_corpus is None or key_corpus.has("weapon", f"edit.{intro_key}", block=False)) and (
                inherit is not None or edit.get(intro_key) is not None
            ):
                edit.set(intro_key, "false")

    # DOOM 2016 idWeapon::LoadAmmoForFireMode skips initial clip fill when primaryWeaponDecl->canStartEmpty
    # is true (inherited from Eternal SP base weapon decls). Default SnapMap weapons to canStartEmpty = false
    # unless explicitly overridden by extra_fields.
    explicit_start_empty = isinstance(extra_fields, Mapping) and "canStartEmpty" in extra_fields
    if not explicit_start_empty:
        if edit.scalar("canStartEmpty") == "true":
            edit.set("canStartEmpty", "false")
            notes.append("canStartEmpty set to false so DOOM 2016 fills initial weapon clip on spawn/pickup")
        elif not is_secondary and (key_corpus is None or key_corpus.has("weapon", "edit.canStartEmpty", block=False)):
            if inherit is not None or edit.get("canStartEmpty") is not None:
                edit.set("canStartEmpty", "false")

    # Ensure heatInfo.heatDecrement + heatInfo.maxHeatPercent = 1 whenever overheat is active
    _ensure_heat_max_percent(edit, notes)
    # Ensure secondary-hold fire modes allow releasing RMB to exit zoom cleanly mid-shot
    _ensure_secondary_hold_burst_interrupt(
        edit,
        notes,
        key_corpus=key_corpus,
        explicit_burst_info=(extra_fields or {}).get("burstInfo"),
    )

    # Set flat variant overrides cleanly
    if secondary_fire_decl is not None:
        edit.set("secondaryFireDecl", quote(secondary_fire_decl) if secondary_fire_decl else "NULL")
    if initial_ammo_decl is not None:
        edit.set("initialAmmoDecl", quote(initial_ammo_decl))
    if valid_ammo_decls is not None:
        existing_clip_type = None
        existing_clip_size: int | None = None
        # A secondary can draw zero cells or several cells from the same clip type.
        # Resolve each source ammo's name before matching it to the flat variant.
        source_costs: dict[str, int | None] = {}
        existing_clips = edit.find("validAmmoClips")
        if existing_clips is not None and existing_clips.is_block:
            for child in existing_clips.children:
                if child.is_block and child.key.startswith("item["):
                    if not existing_clip_type:
                        existing_clip_type = unquote(child.scalar("clipType"))
                    if existing_clip_size is None:
                        raw_cs = num(child.scalar("clipSize"))
                        if raw_cs is not None and raw_cs > 0:
                            existing_clip_size = int(round(raw_cs))
                    name = unquote(child.scalar("validAmmoDecl"))
                    if name:
                        target = resolve(name, "edit.validAmmoClips.validAmmoDecl") if resolve else name
                        raw_cost = num(child.scalar("ammoPerShot"))
                        source_costs[(target or name).lower()] = (
                            int(round(raw_cost)) if raw_cost is not None else None
                        )
        edit.remove("validAmmoClips")
        clip_items: list[Node] = [Node("num", str(len(valid_ammo_decls)))]
        for i, ammo_ref in enumerate(valid_ammo_decls):
            clip_sz = _lookup_ammo_map(ammo_clip_sizes, ammo_ref)
            if clip_sz is None:
                clip_sz = existing_clip_size if existing_clip_size is not None else 40
            aps = _lookup_ammo_map(ammo_per_shot, ammo_ref)
            if aps is None:
                aps = source_costs.get(ammo_ref.lower())
                if len(source_costs) == 1 and len(valid_ammo_decls) == 1:
                    aps = next(iter(source_costs.values()))
            entry = [Node("validAmmoDecl", quote(ammo_ref))]
            if existing_clip_type:
                entry.append(Node("clipType", quote(existing_clip_type)))
            entry.append(Node("clipSize", str(clip_sz)))
            if aps is not None:
                entry.append(Node("ammoPerShot", str(aps)))
            entry.append(Node("ammoPerReload", str(clip_sz)))
            clip_items.append(Node(f"item[{i}]", children=entry))
        edit.children.append(Node("validAmmoClips", children=clip_items))
    if hands_model_md6 is not None:
        edit.set("handsModelMD6", quote(hands_model_md6))
    if subweb_normal is not None:
        edit.set("subweb_normal", quote(subweb_normal))
    if third_person_md6 is not None:
        edit.set("thirdPersonMD6", quote(third_person_md6))
    if weapon_fx is not None:
        edit.set("weaponFX", quote(weapon_fx))
    if third_person_fx is not None:
        edit.set("thirdPersonWeaponFX", quote(third_person_fx))
    if reticle_decl is not None:
        edit.set("reticle", quote(reticle_decl))
    if hud_icon is not None:
        edit.set("icon", quote(hud_icon))
        edit.set("iconDetails", quote(hud_icon))
        edit.set("quickIcon", quote(hud_icon))
    if selection_group is not None:
        if isinstance(selection_group, int):
            edit.set("weaponSelectionGroup", str(int(selection_group)))
        else:
            edit.set("weaponSelectionGroup", quote(str(selection_group)))
    if snap_weapon_family is not None:
        edit.set("snapWeaponFamily", quote(snap_weapon_family))
    if show_hide_1p is not None:
        edit.remove("showHideMeshInfo")
        edit.children.append(copy.deepcopy(show_hide_1p))
    if show_hide_3p is not None:
        edit.remove("showHideMeshInfo3rd")
        edit.children.append(copy.deepcopy(show_hide_3p))

    _prune_unknown_2016_keys(root, "weapon", out_name, src, dropped, key_corpus)
    _resolve_refs(root, resolve)
    fix_lists(root)
    _record_drops_in_ctx(ctx, dropped)
    return BuiltDecl("weapon", out_name, root, dropped, notes)


def build_player_ammo(
    tree: Node,
    out_name: str,
    *,
    src_decl: str = "",
    inherit: str | None = None,
    projectile_decl: str | None = None,
    shared_ammo_pool: str | None = None,
    no_ammo_cache: bool = False,
    overrides: Sequence[NumericOverride] = (),
    extra_fields: dict[str, object] | None = None,
    resolve: RefResolver | None = None,
    key_corpus=None,
    ctx=None,
) -> BuiltDecl:
    """Build a player ``ammo`` decl, preserving ``sharedAmmoPoolDecl``, ``icon``, and ``iconDetails``.

    When ``no_ammo_cache`` is True (SnapMap weapons with ``noAmmoCache = true``), DOOM 2016's
    ``idWeapon::LoadAmmoForFireMode`` (VK ``0x140f1afd0``) skips initial clip fill whenever
    ``sharedAmmoPoolDecl != NULL``; therefore ``sharedAmmoPoolDecl`` is explicitly written as
    ``NULL`` (matching stock ``ammo/player/mp/loadout/combat_shotgun.decl``).
    """
    root = copy.deepcopy(tree)
    dropped: list[dict[str, str | None]] = []
    notes: list[str] = []
    src = src_decl or f"ammo/{out_name}"
    _set_inherit_first(root, inherit)
    edit = root.ensure("edit")
    _apply_numeric_overrides(root, overrides, "ammo")
    _apply_extra_fields(edit, extra_fields)
    if projectile_decl is not None:
        edit.set("projectileDecl", quote(projectile_decl))
    if no_ammo_cache:
        prev_pool = edit.scalar("sharedAmmoPoolDecl")
        edit.set("sharedAmmoPoolDecl", "NULL")
        if (prev_pool and prev_pool != "NULL") or shared_ammo_pool:
            notes.append(
                "sharedAmmoPoolDecl set to NULL for noAmmoCache SnapMap weapon so initial clip fills"
            )
    elif shared_ammo_pool is not None:
        edit.set("sharedAmmoPoolDecl", quote(shared_ammo_pool) if shared_ammo_pool else "NULL")
        own_type = edit.get("ammoType")
        if shared_ammo_pool and own_type is not None:
            # the 2016 pool the ammo draws from has its own ammo type (its pickups and the HUD count by it)
            edit.children.remove(own_type)
            dropped.append({"decl": out_name, "type": "ammo", "key": "edit.ammoType", "value": own_type.value,
                            "eternal_decl": src, "reason": "the DOOM 2016 shared ammo pool's ammo type applies"})
    _prune_unknown_2016_keys(root, "ammo", out_name, src, dropped, key_corpus)
    _resolve_refs(root, resolve)
    fix_lists(root)
    _record_drops_in_ctx(ctx, dropped)
    return BuiltDecl("ammo", out_name, root, dropped, notes)


def build_player_projectile(
    tree: Node,
    out_name: str,
    *,
    src_decl: str = "",
    inherit: str | None = None,
    damage_decl: str | None = None,
    splash_damage_decl: str | None = None,
    fx_decl: str | None = None,
    entity_def: str | None = None,
    stick_on_impact: bool = False,
    extra_fields: dict[str, object] | None = None,
    resolve: RefResolver | None = None,
    key_corpus=None,
    ctx=None,
) -> BuiltDecl:
    """Build a player ``projectile`` decl, converting lengths to 2016 units and stripping Eternal-only fields."""
    root = copy.deepcopy(tree)
    dropped: list[dict[str, str | None]] = []
    notes: list[str] = []
    src = src_decl or f"projectile/{out_name}"
    _set_inherit_first(root, inherit)

    edit = root.ensure("edit")
    # Rename Eternal sound keys to DOOM 2016 projectile keys
    for old_key, new_key in (
        ("fireSoundStart", "fireSound"),
        ("fireSoundLoopStart", "loopingFireSound"),
        ("fireSoundStop", "stopFireSound"),
    ):
        node = edit.get(old_key)
        if node is not None:
            node.key = new_key
    ribbon_list = edit.find("tracerInfo", "ribbon2Decls")
    if ribbon_list is not None:
        ribbon_list.key = "ribbonDecls"

    _strip_fields(root, ETERNAL_ONLY_PROJECTILE_FIELDS, out_name, "projectile", src, dropped)
    _scale_lengths(root, PROJECTILE_LENGTH_PATHS)
    _apply_extra_fields(edit, extra_fields)

    # A sticking delayed-detonation projectile (stickOnImpact && !explodeOnImpact) must clear any
    # inherited explosive impactEffectTable (e.g. shotgun_poprocket's immediate explosion particle +
    # scorch decal on impact) unless explicitly overridden, matching stock timed grenades (NULL).
    if stick_on_impact and not (isinstance(extra_fields, Mapping) and "impactEffectTable" in extra_fields):
        edit.set("impactEffectTable", "NULL")
        notes.append("impactEffectTable set to NULL so sticking projectile does not explode visually on impact")

    if damage_decl is not None:
        edit.set("damageDecl", quote(damage_decl))
    if splash_damage_decl is not None:
        edit.set("splashDamageDecl", quote(splash_damage_decl))
    if fx_decl is not None:
        edit.set("fxDecl", quote(fx_decl))
    if entity_def is not None:
        nhi = edit.ensure("notHitscanInfo")
        nhi.set("entityDef", quote(entity_def))

    _prune_unknown_2016_keys(root, "projectile", out_name, src, dropped, key_corpus)
    _resolve_refs(root, resolve)
    fix_lists(root)
    _record_drops_in_ctx(ctx, dropped)
    return BuiltDecl("projectile", out_name, root, dropped, notes)


def build_player_projectile_entity(
    tree: Node,
    out_name: str,
    *,
    src_decl: str = "",
    inherit: str | None = None,
    model: str | None = None,
    projectile_decl: str | None = None,
    extra_fields: dict[str, object] | None = None,
    resolve: RefResolver | None = None,
    key_corpus=None,
    ctx=None,
) -> BuiltDecl:
    """Build a player non-hitscan projectile ``entityDef`` (e.g. sticky grenade), converting
    Eternal clip-box lengths to 2016 units and preserving sticking flags."""
    root = copy.deepcopy(tree)
    dropped: list[dict[str, str | None]] = []
    notes: list[str] = []
    src = src_decl or f"entitydef/{out_name}"
    _set_inherit_first(root, inherit)
    root.remove("class")
    edit = root.ensure("edit")
    _strip_fields(root, ETERNAL_ONLY_PROJECTILE_FIELDS, out_name, "entityDef", src, dropped)
    clip = edit.find("clipModelInfo", "size")
    if clip is not None and clip.is_block:
        for axis in ("x", "y", "z"):
            v = clip.scalar(axis)
            nv = num(v) if v is not None else None
            if nv is not None:
                clip.set(axis, fmt(nv * UNITS_PER_METRE))
    _apply_extra_fields(edit, extra_fields)
    if model is not None:
        rmi = edit.ensure("renderModelInfo")
        rmi.set("model", quote(model))
    if projectile_decl is not None:
        edit.set("projectileDecl", quote(projectile_decl))
    _prune_unknown_2016_keys(root, "entityDef", out_name, src, dropped, key_corpus)
    _resolve_refs(root, resolve)
    fix_lists(root)
    _record_drops_in_ctx(ctx, dropped)
    return BuiltDecl("entityDef", out_name, root, dropped, notes)


def build_player_damage(
    tree: Node,
    out_name: str,
    *,
    src_decl: str = "",
    inherit: str | None = None,
    overrides: Sequence[NumericOverride] = (),
    extra_fields: dict[str, object] | None = None,
    resolve: RefResolver | None = None,
    key_corpus=None,
    ctx=None,
) -> BuiltDecl:
    """Build a player ``damage`` decl, lifting ``minDamage``/``maxDamage`` into ``damageParms``
    and converting distances from metres to DOOM 2016 units."""
    root = copy.deepcopy(tree)
    dropped: list[dict[str, str | None]] = []
    notes: list[str] = []
    src = src_decl or f"damage/{out_name}"
    _set_inherit_first(root, inherit)

    edit = root.ensure("edit")
    parms = edit.ensure("damageParms")
    for key in ("minDamage", "maxDamage"):
        blk = edit.get(key)
        if blk is not None and blk.is_block and blk.scalar("defaultValue") is not None:
            edit.children.remove(blk)
            parms.set(key, blk.scalar("defaultValue"))

    _strip_fields(root, ETERNAL_ONLY_DAMAGE_FIELDS, out_name, "damage", src, dropped)
    _scale_lengths(root, DAMAGE_LENGTH_PATHS)
    _apply_numeric_overrides(root, overrides, "damage", length_paths=DAMAGE_LENGTH_PATHS)
    _apply_extra_fields(edit, extra_fields)

    _prune_unknown_2016_keys(root, "damage", out_name, src, dropped, key_corpus)

    # Preserve authored bonuses. Give direct firearm hits the victim's full
    # head multiplier without making radius damage eligible for headshots.
    source = (parms.scalar("damageSource") or "").strip('"')
    if (source in {"DAMAGESRC_BULLET", "DAMAGESRC_PLASMA"} and parms.get("radius") is None
            and float(parms.scalar("headshotAddDamageScale") or 0) < 1):
        parms.set("headshotAddDamageScale", "1")

    # Drop any aiDamageMitigation entries whose monsterType was pruned as an Eternal-only enum
    # (otherwise an orphaned entry with no monsterType matches default AI_MONSTER_NONE/0).
    mit = root.find("edit", "damageParms", "aiDamageMitigation")
    if mit is not None and mit.is_block:
        kept_mit = [
            c for c in mit.children
            if not (c.is_block and c.key.startswith("item[")) or c.get("monsterType") is not None
        ]
        mit.children = kept_mit
        _compact_list(mit)
        if not any(c.key.startswith("item[") for c in mit.children):
            dp = root.find("edit", "damageParms")
            if dp is not None:
                dp.remove("aiDamageMitigation")

    _resolve_refs(root, resolve)
    fix_lists(root)
    _record_drops_in_ctx(ctx, dropped)
    return BuiltDecl("damage", out_name, root, dropped, notes)


def sticky_explosion_fx_decl(
    *,
    explosion_particle: str = "explosions/shotgun_pop_rocket",
    explosion_size: float = 1.0,
    decal_size: float = 150.0,
    light_radius: float = 450.0,
    ribbon_decl: str = "shotgun_pop_rocket",
    blink_particle: str = "weapons/grenade_launcher/gl_blink",
    shake_decl: str = "screenviewshake/mp/loadout/adv_shotgun_pop_rocket_explosion",
) -> str:
    """Emit a DOOM 2016 delayed-detonation sticky projectile ``fx`` decl.

    Flight ribbon + armed blinking indicator run from ``FX_PROJECTILE_LAUNCH`` until
    ``FX_PROJECTILE_EXPLODE``; visual explosion particle, scorch decal, light flash, screen
    flash, and camera shake fire strictly on ``FX_PROJECTILE_EXPLODE`` (fuse expiration),
    never on impact.
    """
    return (
        "{\n"
        "\tedit = {\n"
        "\t\teditEvents = {\n"
        "\t\t\tnum = 7;\n"
        "\t\t\titem[0] = {\n"
        '\t\t\t\tname = "ribbon";\n'
        '\t\t\t\ttype = "FX_RIBBON";\n'
        "\t\t\t\tduration = 5;\n"
        '\t\t\t\tmultiTagUseType = "FX_MULTI_TAG_USE_ALL";\n'
        "\t\t\t\tstartCondition = {\n"
        "\t\t\t\t\tnum = 1;\n"
        '\t\t\t\t\titem[0] = "FX_PROJECTILE_LAUNCH";\n'
        "\t\t\t\t}\n"
        "\t\t\t\tstopCondition = {\n"
        "\t\t\t\t\tnum = 2;\n"
        '\t\t\t\t\titem[0] = "FX_PROJECTILE_STOP";\n'
        '\t\t\t\t\titem[1] = "FX_PROJECTILE_EXPLODE";\n'
        "\t\t\t\t}\n"
        '\t\t\t\toriginType = "FX_ORG_TRACK_POS";\n'
        "\t\t\t\tribbonParms = {\n"
        f'\t\t\t\t\tdeclRibbon = "{ribbon_decl}";\n'
        "\t\t\t\t}\n"
        "\t\t\t}\n"
        "\t\t\titem[1] = {\n"
        '\t\t\t\tname = "armed_blink";\n'
        '\t\t\t\ttype = "FX_PARTICLE";\n'
        "\t\t\t\tlooping = true;\n"
        "\t\t\t\tstartCondition = {\n"
        "\t\t\t\t\tnum = 1;\n"
        '\t\t\t\t\titem[0] = "FX_PROJECTILE_LAUNCH";\n'
        "\t\t\t\t}\n"
        "\t\t\t\tstopCondition = {\n"
        "\t\t\t\t\tnum = 1;\n"
        '\t\t\t\t\titem[0] = "FX_PROJECTILE_EXPLODE";\n'
        "\t\t\t\t}\n"
        '\t\t\t\toriginType = "FX_ORG_TRACK_POS";\n'
        '\t\t\t\trotationType = "FX_ROT_EXPLICIT_ANGLES";\n'
        "\t\t\t\tparticleParms = {\n"
        f'\t\t\t\t\tdeclPrt = "{blink_particle}";\n'
        "\t\t\t\t}\n"
        "\t\t\t}\n"
        "\t\t\titem[2] = {\n"
        '\t\t\t\tname = "explosion_particle";\n'
        '\t\t\t\ttype = "FX_PARTICLE";\n'
        "\t\t\t\tduration = 5;\n"
        f"\t\t\t\tsize = {fmt(explosion_size)};\n"
        "\t\t\t\tstartCondition = {\n"
        "\t\t\t\t\tnum = 2;\n"
        '\t\t\t\t\titem[0] = "FX_PROJECTILE_EXPLODE";\n'
        '\t\t\t\t\titem[1] = "FX_PROJECTILE_EXPLODE_AIR";\n'
        "\t\t\t\t}\n"
        "\t\t\t\tstopCondition = {\n"
        "\t\t\t\t\tnum = 1;\n"
        '\t\t\t\t\titem[0] = "FX_NONE";\n'
        "\t\t\t\t}\n"
        '\t\t\t\trotationType = "FX_ROT_EXPLICIT_ANGLES";\n'
        "\t\t\t\tparticleParms = {\n"
        f'\t\t\t\t\tdeclPrt = "{explosion_particle}";\n'
        "\t\t\t\t}\n"
        "\t\t\t}\n"
        "\t\t\titem[3] = {\n"
        '\t\t\t\tname = "explosion_light";\n'
        '\t\t\t\ttype = "FX_LIGHT";\n'
        "\t\t\t\tduration = 0.2;\n"
        "\t\t\t\tfadeOutTime = 0.3;\n"
        "\t\t\t\tfadeStartDistance = 300;\n"
        "\t\t\t\tcolor = {\n"
        "\t\t\t\t\tx = 1;\n"
        "\t\t\t\t\ty = 0.45;\n"
        "\t\t\t\t\tz = 0.12;\n"
        "\t\t\t\t}\n"
        "\t\t\t\tstartCondition = {\n"
        "\t\t\t\t\tnum = 2;\n"
        '\t\t\t\t\titem[0] = "FX_PROJECTILE_EXPLODE";\n'
        '\t\t\t\t\titem[1] = "FX_PROJECTILE_EXPLODE_AIR";\n'
        "\t\t\t\t}\n"
        "\t\t\t\tstopCondition = {\n"
        "\t\t\t\t\tnum = 1;\n"
        '\t\t\t\t\titem[0] = "FX_NONE";\n'
        "\t\t\t\t}\n"
        "\t\t\t\tlightParms = {\n"
        "\t\t\t\t\tradius = {\n"
        f"\t\t\t\t\t\tx = {fmt(light_radius)};\n"
        f"\t\t\t\t\t\ty = {fmt(light_radius)};\n"
        f"\t\t\t\t\t\tz = {fmt(light_radius)};\n"
        "\t\t\t\t\t}\n"
        "\t\t\t\t\tintensity = 3.5;\n"
        '\t\t\t\t\tlightMtr = "lights/gaus";\n'
        "\t\t\t\t}\n"
        "\t\t\t}\n"
        "\t\t\titem[4] = {\n"
        '\t\t\t\tname = "explosion_decal";\n'
        '\t\t\t\ttype = "FX_DECAL";\n'
        "\t\t\t\tduration = 4;\n"
        "\t\t\t\tfadeOutTime = 0.4;\n"
        f"\t\t\t\tsize = {fmt(decal_size)};\n"
        "\t\t\t\tstartCondition = {\n"
        "\t\t\t\t\tnum = 1;\n"
        '\t\t\t\t\titem[0] = "FX_PROJECTILE_EXPLODE";\n'
        "\t\t\t\t}\n"
        "\t\t\t\tstopCondition = {\n"
        "\t\t\t\t\tnum = 1;\n"
        '\t\t\t\t\titem[0] = "FX_NONE";\n'
        "\t\t\t\t}\n"
        '\t\t\t\trotationType = "FX_ROT_EXPLICIT_ANGLES";\n'
        "\t\t\t\tdecalParms = {\n"
        "\t\t\t\t\tdepth = 64;\n"
        '\t\t\t\t\tdecalMtr = "textures/effects/decals/impacts/bullethole_concrete_large";\n'
        "\t\t\t\t}\n"
        "\t\t\t}\n"
        "\t\t\titem[5] = {\n"
        '\t\t\t\tname = "screenShake";\n'
        '\t\t\t\ttype = "FX_SCREEN_SHAKE";\n'
        "\t\t\t\tduration = 0.3;\n"
        "\t\t\t\tfadeStartDistance = 100;\n"
        "\t\t\t\tdistance = 400;\n"
        '\t\t\t\tmultiTagUseType = "FX_MULTI_TAG_USE_EXPLICIT";\n'
        "\t\t\t\tstartCondition = {\n"
        "\t\t\t\t\tnum = 1;\n"
        '\t\t\t\t\titem[0] = "FX_PROJECTILE_EXPLODE";\n'
        "\t\t\t\t}\n"
        "\t\t\t\tstopCondition = {\n"
        "\t\t\t\t\tnum = 1;\n"
        '\t\t\t\t\titem[0] = "FX_NONE";\n'
        "\t\t\t\t}\n"
        "\t\t\t\tscreenShakeParms = {\n"
        f'\t\t\t\t\tadvancedShakeDecl = "{shake_decl}";\n'
        "\t\t\t\t}\n"
        "\t\t\t}\n"
        "\t\t\titem[6] = {\n"
        '\t\t\t\tname = "explosion_flash";\n'
        '\t\t\t\ttype = "FX_SCREEN_FLASH";\n'
        "\t\t\t\tduration = 0.25;\n"
        "\t\t\t\tfadeStartDistance = 80;\n"
        "\t\t\t\tdistance = 260;\n"
        "\t\t\t\tstartCondition = {\n"
        "\t\t\t\t\tnum = 1;\n"
        '\t\t\t\t\titem[0] = "FX_PROJECTILE_EXPLODE";\n'
        "\t\t\t\t}\n"
        "\t\t\t\tstopCondition = {\n"
        "\t\t\t\t\tnum = 1;\n"
        '\t\t\t\t\titem[0] = "FX_NONE";\n'
        "\t\t\t\t}\n"
        "\t\t\t}\n"
        "\t\t}\n"
        "\t}\n"
        "}\n"
    )


def _is_eternal_only_fx_condition(cond: str) -> str | None:
    if cond in ETERNAL_ONLY_FX_CONDITIONS:
        return "DOOM 2016 has no weak-point FX condition"
    for prefix in ETERNAL_ONLY_FX_CONDITION_PREFIXES:
        if cond.startswith(prefix):
            return "DOOM 2016 has no Eternal player-status powerup FX condition"
    return None


def _compact_list(blk: Node) -> None:
    """Reindex ``item[...]`` children contiguously from 0 and set ``num`` to the exact count."""
    non_items: list[Node] = []
    items: list[Node] = []
    for c in blk.children:
        if c.key.startswith("item[") and c.key.endswith("]"):
            items.append(c)
        else:
            non_items.append(c)
    for idx, item in enumerate(items):
        item.key = f"item[{idx}]"
    num_node = next((c for c in non_items if c.key == "num" and not c.is_block), None)
    if num_node is not None:
        num_node.value = str(len(items))
    else:
        non_items.insert(0, Node("num", str(len(items))))
    blk.children = non_items + items


def filter_weapon_fx_conditions(
    tree: Node,
    out_name: str,
    *,
    src_decl: str = "",
    ctx=None,
) -> BuiltDecl:
    """Strip Eternal-only weapon FX conditions (weak-point and ``FX_PLAYER_STATUS*``) into the ledger.

    Items whose ``startCondition`` list becomes empty after stripping are dropped whole with their
    reason recorded; items that retain valid 2016 conditions keep only those conditions.
    """
    root = copy.deepcopy(tree)
    dropped: list[dict[str, str | None]] = []
    notes: list[str] = []
    src = src_decl or f"fx/{out_name}"

    events = root.find("edit", "editEvents")
    if events is not None and events.is_block:
        kept_events: list[Node] = []
        for item in events.children:
            if not item.is_block or not item.key.startswith("item["):
                kept_events.append(item)
                continue
            item_name = unquote(item.scalar("name")) or item.key
            dropped_start_reason: str | None = None
            had_start = False
            start_kept = 0
            for list_key in ("startCondition", "stopCondition"):
                cond_blk = item.find(list_key)
                if cond_blk is None or not cond_blk.is_block:
                    continue
                new_conds: list[Node] = []
                for c in cond_blk.children:
                    if c.is_block or not c.key.startswith("item["):
                        new_conds.append(c)
                        continue
                    if list_key == "startCondition":
                        had_start = True
                    token = unquote(c.value) or ""
                    why = _is_eternal_only_fx_condition(token)
                    if why is not None:
                        dropped.append({
                            "decl": out_name,
                            "type": "fx",
                            "key": f"edit.editEvents.{item_name}.{list_key}.{token}",
                            "value": c.value,
                            "eternal_decl": src,
                            "reason": why,
                        })
                        if list_key == "startCondition":
                            dropped_start_reason = why
                        continue
                    if list_key == "startCondition":
                        start_kept += 1
                    new_conds.append(c)
                cond_blk.children = new_conds
                _compact_list(cond_blk)
            if had_start and start_kept == 0:
                dropped.append({
                    "decl": out_name,
                    "type": "fx",
                    "key": f"edit.editEvents.{item_name}",
                    "value": None,
                    "eternal_decl": src,
                    "reason": dropped_start_reason or "all start conditions are Eternal-only",
                })
                continue
            kept_events.append(item)
        events.children = kept_events
        _compact_list(events)

    fix_lists(root)
    _record_drops_in_ctx(ctx, dropped)
    return BuiltDecl("fx", out_name, root, dropped, notes)


__all__ = [
    "ABSENCE_CLAIM",
    "ALT_SHOOT_STATE",
    "DAMAGE_LENGTH_PATHS",
    "ETERNAL_ONLY_DAMAGE_FIELDS",
    "ETERNAL_ONLY_FX_CONDITIONS",
    "ETERNAL_ONLY_FX_CONDITION_PREFIXES",
    "ETERNAL_ONLY_PROJECTILE_FIELDS",
    "ETERNAL_ONLY_WEAPON_FIELDS",
    "PROJECTILE_LENGTH_PATHS",
    "SECONDARY_HOLD_TRIGGER_MODE",
    "STOCK_2016_HANDS_ZOOM_ALIASES",
    "BuiltDecl",
    "build_player_ammo",
    "build_player_damage",
    "build_player_projectile",
    "build_player_projectile_entity",
    "build_player_weapon",
    "filter_weapon_fx_conditions",
    "mirror_secondary_spinny_thing",
    "sticky_explosion_fx_decl",
]
