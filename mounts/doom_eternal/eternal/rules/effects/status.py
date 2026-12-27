"""Expansion daze cues on otherwise ordinary falter animations."""

from mounts.sdk.core.decl.decltext import unquote

DAZE_REASON = ("Sentinel Hammer daze indicator. The host has no Hammer stun and the stagger "
               "highlight is borrowed from DOOM 2016.")
_SIGNAL = "FX_VEH_START_BOOST3"
_CHIRP = "play_tweety_bird_digital"


def daze_rows(commands):
    """Match the pair, never a vehicle signal or an arbitrary pain sound alone."""
    stars, sounds = set(), set()
    for i, (name, values) in enumerate(commands):
        if name == "ae_startFXWithAutoStop" and _SIGNAL in values:
            stars.add(i)
        elif name == "ae_sound" and _CHIRP in values:
            sounds.add(i)
    return stars | sounds if stars and sounds else set()


def daze_particle(action, starts):
    """Identify the expansion's reused vehicle trigger by its group and particle."""
    if starts == [_SIGNAL] and unquote(action.scalar("group") or "") == "hammer_time":
        particle = unquote(action.scalar("particleParms", "declPrt") or "")
        if particle.rsplit("/", 1)[-1] == "stars_white":
            return particle
