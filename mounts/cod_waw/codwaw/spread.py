"""Convert T4's unit-range hip spread accumulator to DOOM's angular fields."""
import math


# T4 SP bg_aimSpreadMoveSpeedThreshold and g_speed registration defaults.
GROUND_MOVE_MIN_RATIO = 11 / 190


def hip_spread(weapon):
    get = weapon.number
    standing, crouched = get("hipSpreadStandMin"), get("hipSpreadDuckedMin")
    standing_span = get("hipSpreadMax") - standing
    crouched_span = get("hipSpreadDuckedMax") - crouched
    rate, crouched_rate = get("hipSpreadDecayRate"), get("hipSpreadDuckedDecay")
    fire_add, move_add = get("hipSpreadFireAdd"), get("hipSpreadMoveAdd")
    if not all(math.isfinite(v) and v >= 0 for v in (
        standing, crouched, standing_span, crouched_span, rate, crouched_rate, fire_add, move_add,
    )):
        raise ValueError("T4 hip spread requires finite nonnegative values and ordered stance limits")
    # PM_AdjustAimSpreadScale clears the accumulator when decayRate is zero.
    if rate and not crouched_rate:
        raise ValueError("A zero crouching decay multiplier has no finite native recovery duration")
    ticks = round(960 / rate) if rate else 0
    crouch_ticks = round(960 / (rate * crouched_rate)) if rate else 0
    return {
        "spread": standing, "spreadBaseCrouch": crouched,
        "spreadBaseZoom": get("adsSpread"), "spreadBaseZoomCrouch": get("adsSpread"),
        "spreadIncreasedByMovement": 0,  # The opted-in ground movement shares the shot accumulator.
        "spreadIncreasedByMovementZoom": 0,
        "spreadIncreasedByAiming": get("hipSpreadTurnAdd"),
        "spreadAdditionPerShot": standing_span * fire_add,
        "spreadAdditionPerShotMoving": standing_span * fire_add,
        "spreadAdditionMax": standing_span,
        "spreadAdditionMaxZoom": 0, "spreadAdditionPerShotZoom": 0, "spreadAdditionPerShotZoomMoving": 0,
        "spreadReturnDelay": 0, "spreadReturnTime": ticks,
    }, (crouched_span, crouch_ticks)
