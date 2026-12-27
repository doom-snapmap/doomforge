"""Map standing T4 ground movement to the DOOM weapon speed multipliers."""


def movement_fields(weapon):
    hip = weapon.number("moveSpeedScale")
    ads = weapon.number("adsMoveSpeedScale")
    # T4 skips nonpositive multipliers. The hip selection falls through to ADS.
    effective_ads = ads if ads > 0 else 1.0
    effective_hip = hip if hip > 0 else effective_ads
    # SP ground movement applies the 0.4 aim/walk factor before the weapon scale.
    return {
        "movementSpeedScale": effective_hip,
        "movementSpeedScaleZoomed": 0.4 * effective_ads / effective_hip,
    }
