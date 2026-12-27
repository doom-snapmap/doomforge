"""The effect on this AI port when a named source field has no usable target."""

from __future__ import annotations

import re


_WEAPON = {
    "declAimAssist": "player aim assist has no consumer on an AI wielding this weapon",
    "desiredBringdownDurationMS": "the player-only holster duration does not drive the AI's clips",
    "desiredBringupDurationMS": "the player-only draw duration does not drive the AI's clips",
    "icon": "an AI's weapon is never drawn in the player's weapon HUD",
    "iconDetails": "an AI's weapon is never drawn in the player's weapon HUD",
    "quickIcon": "an AI's weapon is never drawn in the player's quick switch HUD",
    "reticle": "the player reticle is not drawn for an AI",
    "handsModelMD6": "the AI draws the third-person model; the player hands are not instantiated",
    "handsAdditiveJumpFallLandAnims": "the AI draws the third-person model; the player hands are not instantiated",
    "useWeaponFOVScale": "the player viewmodel's FOV has no effect on a world-space AI model",
    "additiveOffsetZoomAnim": "a player viewmodel zoom animation does not animate the third-person AI",
    "zoomInSound": "the player's zoom-in cue is never triggered by the AI",
    "zoomOutSound": "the player's zoom-out cue is never triggered by the AI",
    "weaponHaptics": "an AI has no controller trigger on which to play player weapon haptics",
    "retainHistory": "Eternal records how the player acquired this item for cheats; the AI spawns equipped",
    "ammoPercentRTPCparam": "2016's AI weapons carry infinite ammo and do not set the player's ammo RTPC",
    "animatedSpinnyThing.spinRPM_RTPCparam": "the player weapon's spinning part has no RTPC binding on the AI weapon",
    "chargeInfo.chargePercentRTPCparam": "the AI weapon exposes no continuous charge-percentage RTPC",
    "entityDef": "this player's dropped ammo pickup is not spawned by the equipped AI weapon",
}

_BEHAVIOR = {
    "afNoSyncCollideBodies": "Eternal sets noSyncCollide on individual Havok bodies; 2016 uses its articulated figure during a sync",
    "damageBehaviors.allowSimplifiedDamageJoints": "2016 uses its target hit groups; the source switch for simplified damage joints has no host representation",
    "gameplayPriorityInfo": "the host schedules AI work; its focus tracking does not expose Eternal's per-distance update intervals",
    "movementBehaviors.navMeshPushDist": "the host's navigation agent keeps its own mesh separation distance",
    "movementBehaviors.visualOffset_dist": "2016 draws the rig on its actor; it has no separate visual displacement around the source joint",
    "movementBehaviors.visualOffset_joint": "2016 draws the rig on its actor; it has no separate visual displacement around the source joint",
    "movementBehaviors.mandatoryStrafCoverDist": "2016 chooses cover with its own path queries; it has no mandatory strafe-cover radius",
    "soundInfo.impactSound_possessedWeakpoint": "this sound belongs to a Spirit-possessed weak point; SnapMap has no Spirit possession",
    "positioning.positioningParms_hangout": "the port selects the hangout positioning module through its scripted perch state and leaves the native AI's list empty",
}


def mechanical_drop(t16: str, key: str, value: str | None, reason: str) -> str:
    """Explain only fields the existing conversion actually refused; a usable field remains carried."""
    if not (reason.startswith(("no 2016 ", "names Eternal content this mod does not carry",
                               "2016 writes no such value at this key")) and key.startswith("edit.")):
        return reason
    field = key[5:]
    if t16 == "fx" and re.fullmatch(r"editEvents\.item\[\d+\]\.soundParms\.allowStopFade", field):
        if value == "true":
            return "Eternal can keep the sound action active for its stop fade; the 2016 action exposes only sound and stopSound"
        if value == "false":
            return "the source disables the sound action's stop-fade extension; the 2016 action has no such extension"
    rules = _WEAPON if t16 == "weapon" else _BEHAVIOR if t16 == "aiBehavior" else {}
    for path, why in rules.items():
        if field == path or field.startswith(path + "."):
            return why
    if t16 == "weapon" and field.startswith("melee") and value and '"projectile/player/' in value:
        return "the player punch is part of the shared rifle template; the AI's melee damage comes from its clip events"
    if t16 == "projectile" and field in ("aiEventDecl", "playerAIEventDecl", "notHitscanInfo.bounceAIEventDecl"):
        return "the source closure has no AI perception event with this name; the projectile posts none"
    if t16 == "weapon" and field in ("beamInfo.beamSound_looping", "chargeInfo.readySound"):
        return "this weapon cue has no playable Eternal bank event in the source; it stays silent"
    if t16 == "projectile" and field == "tracerInfo.sndTracer":
        return "this tracer cue has no playable Eternal bank event in the source; the tracer plays no pass-by cue"
    if t16 == "aiBehavior" and field.startswith("rolePreferenceOrder.item[") and value in ('"ROLE_TURRET"', '"ROLE_DEFEND_ZONE"'):
        return "the host assigns neither of these Eternal encounter roles in SnapMap"
    if t16 == "entityDef" and field == "enableSoftContacts":
        return "2016 simulates the projectile's contacts with its own physics; there is no soft-contact switch"
    if t16 == "entityDef" and field == "hideClientStuckProjectiles":
        return "2016 owns client projectile replication and does not offer a separate stuck-projectile visibility flag"
    return reason
