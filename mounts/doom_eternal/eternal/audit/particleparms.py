"""A particle material's shading numbers for the audits, whichever way the material says them.

An emitted stage material is a ``look particle`` (doomforge.doom2016.graphics); an older emit (and the census
instrument's material) wrote the shading as four vectors. The audits read the four vectors' components, so a look is
turned into them here: ``eternalparticle`` (mode, glow, glow mask strength, depth offset), ``eternalparticlefade``
(near begin, near end, soft distance, 1 with a glow mask), ``eternalparticlecolor`` (the glow mask colour, or the
explosion's first gradient colour) and ``eternalparticlecolor2`` (the explosion's second colour, the lit scale).
"""

from __future__ import annotations

import re

MODES = {"unlit": 0.0, "lit": 1.0, "explosion": 4.0}
KEYS = ("eternalparticle", "eternalparticlefade", "eternalparticlecolor", "eternalparticlecolor2")


def _vectors(text: str) -> dict[str, list[float]] | None:
    from mounts.sdk.doom2016.graphics import parse_particle_look

    look = parse_particle_look(text)
    if look is None:
        return None
    begin, end = look.nearfade or (0.0, 0.0)
    explosion = look.lighting == "explosion"
    colour = look.gradient[:3] if explosion else look.glowmaskcolour
    return {"eternalparticle": [MODES[look.lighting], look.glow, look.glowmaskstrength, look.depthoffset],
            "eternalparticlefade": [begin, end, look.softdistance or 0.0, 1.0 if look.glowmask else 0.0],
            "eternalparticlecolor": list(colour) + [1.0],
            "eternalparticlecolor2": list(look.gradient[3:6] if explosion else look.glowmaskcolour2 or (0, 0, 0)) + [look.litscale]}


def particle_parm(text: str, key: str) -> list[float] | None:
    """The vector ``key`` of a particle material text (a look or the four vectors), or None when it has none."""
    if key in KEYS:
        found = _vectors(text)
        if found is not None:
            return found[key]
    m = re.search(r"^%s\t\{([^}]*)\}" % re.escape(key), text, re.M)
    return [float(v) for v in m.group(1).split(",")] if m else None
