"""The additive clip a weapon's ``animatedSpinnyThing`` spins (a barrel, a cylinder, a turbine).

DOOM 2016 does not turn a joint for the spin: it holds the clip the weapon's md6Def aliases as
``animatedSpinnyThing.additiveAnim`` paused at the frame the spin's angle selects,
``idWeapon::SetAdditivePausedAnim2NormalizedFrame( degrees / 360 )`` (VK 13954591, the weapon's animation update
FUN_140f2afc0 and its init FUN_140f2ad20; an alias the md6Def lacks leaves the spin with nothing to show). So the
clip is one whole turn of its joint over its length, as the stock ones are (the Gauss rifle's ``turbine_spin``, the
grenade launcher's ``cylinder_1to5``): a clip that turns a third of the way would show a third of the spin.
"""

from __future__ import annotations

import math

from mounts.sdk.doom2016.anim import anim_tracks

FULL_TURN = 360.0


def _step(q0, q1) -> float:
    dot = abs(sum(a * b for a, b in zip(q0, q1)))
    return math.degrees(2.0 * math.acos(max(-1.0, min(1.0, dot))))


def turn_degrees(clip: bytes) -> float:
    """The furthest any joint of a 2016 clip turns over its length: the sum of its frame-to-frame rotations."""
    frames = anim_tracks.sample(clip)
    if len(frames) < 2:
        return 0.0
    best = 0.0
    for joint in frames[0][0]:
        total = sum(_step(frames[i][0][joint], frames[i + 1][0][joint])
                    for i in range(len(frames) - 1) if joint in frames[i][0] and joint in frames[i + 1][0])
        best = max(best, total)
    return best


def is_full_turn(clip: bytes, tolerance: float = 1.0) -> bool:
    return abs(turn_degrees(clip) - FULL_TURN) <= tolerance


__all__ = ["FULL_TURN", "is_full_turn", "turn_degrees"]
