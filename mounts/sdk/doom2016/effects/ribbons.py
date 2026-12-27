"""DOOM 2016's ribbons: how long a ribbon that the game redraws every think may live.

DOOM 2016's laser targeter draws each laser as a fresh two-point ribbon every think (VK 0x140556190, read): it
releases the instance it drew last think (0x141717C30 sets the instance's state to 1), takes the next instance from
the ribbon model manager's pool and starts it at the tag (0x141717BD0 -> 0x1417177B0, 0x141815850), adds the tag and
the trace hit (0x141717C70 twice) and builds it (0x141717C40 -> the builder 0x141815930). A released instance is not
cleared: the node update (0x1418156A0, read) keeps each node until its spawn time plus the decl's ``duration``
(idDeclRibbon +0x70, integer milliseconds) has passed, or, with a duration under 1, drops one node per update. So
with a long duration every think's line stays drawn for that long, and a moving tag leaves a fan of straight lines
behind it (watched: the port's lasers with 500 ms, R-FX1 and LK1 frames, against straight lines with 0 ms).

DOOM 2016's own redrawn beams live 1 ms: ``ribbon/revenant/laser1`` (the laser targeter's ribbon of the Revenant and
the laser soldier), ``ribbon/demon_harvester_pri_beam_hit`` and ``ribbon/ca_mp_gauss_rifle_ribbon/
ca_mp_gauss_rifle_main_quad``, the only three stock ribbons of 129 with a duration of 1 (read,
``reference/snaphak_info/alldecls/ribbon``).
"""

from __future__ import annotations

from mounts.sdk.core.decl.decltext import Node, fmt
from mounts.sdk.doom2016.decls.build import block, kv


def node_turbulence(magnitude: tuple[float, ...], frequency: float, speed: float,
                    phase_rate: float, displace_at_birth: bool) -> Node:
    """Encode sampled velocity for the product's ribbon node builder."""
    return block("turbulence", kv("frequency", fmt(frequency)),
                 kv("magnitude", -84002 if displace_at_birth else -84001), kv("velocity", fmt(speed)),
                 block("magic", *(kv(k, fmt(v)) for k, v in zip("xyzw", (*magnitude, phase_rate)))))


def width_envelope(start_ms, end_ms, start_scale, end_scale):
    """Scale every visible knot by the emitter's age at draw time."""
    return block("turbulence", kv("magnitude", -84003),
                 block("magic", *(kv(k, fmt(v)) for k, v in zip("xyzw", (start_ms, end_ms, start_scale, end_scale)))))

# The duration of a ribbon the game redraws every think, in the decl's integer milliseconds (as 2016's own).
REDRAWN_RIBBON_DURATION_MS = 1


def trail_sampling(kind, period, first, second, owner_window=None, easing=None):
    """Encode the native ribbon adapter's time or distance rule without occupying its motion channel."""
    helix = block("helix", kv("radius", {"reveal": -84004, "distance": -84005}[kind]),
                  block("distortion0", kv("x", fmt(period)), kv("y", fmt(first))),
                  block("distortion1", kv("x", fmt(second))))
    if owner_window:
        fade_start, deadline = owner_window
        helix.get("distortion1").set("y", fmt(fade_start))
        helix.set("waveOffset", fmt(-deadline))
        if easing == "EASE_OUT_QUAD":
            helix.set("velocity", "11")
    return [kv("minNodeDistance", 0), kv("nodeSubdivision", 0), helix]
