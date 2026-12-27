"""Bake a T4 melee action into the finite entry, strike and recovery states of idHands."""
from dataclasses import replace
import math

import numpy as np

from mounts.cod_waw.codwaw.read.xanim import Track
from mounts.sdk.core.decl import decltext, inherit
from mounts.sdk.doom2016.weapon import hands

# The stock MP rifle's contact node spans four frames at 30 fps.
CONTACT_SECONDS = 3 / 30


COOP_RIFLE = "weapon/player/coop/loadout/heavy_assault_rifle_mp_base"


def native_reach(stock, weapon):
    """The active host's native melee projectile supplies its forward reach."""
    def tree(kind, name):
        name = name.replace("\\", "/")
        path = f"generated/decls/{kind}/{name}.decl"
        return decltext.parse(stock.read(path).decode("latin-1")) if stock.has_path(path) else None

    base = inherit.resolved(tree, "weapon", weapon)
    projectile = decltext.unquote(base.scalar("edit", "meleeProjectile")) if base else None
    trace = inherit.resolved(tree, "projectile", projectile) if projectile else None
    reach = float(trace.scalar("edit", "maxRange") or 0) if trace else 0
    if not math.isfinite(reach) or reach <= 0:
        raise ValueError(f"{weapon}: missing positive native melee projectile maxRange")
    return reach


def phases(action, delay, duration):
    if duration <= 0 or delay <= 0 or delay > duration or action.frame_count < 2:
        raise ValueError("A melee action needs a strike delay inside its duration")
    # Retail flamethrower authors meleeDelay == meleeTime (0.5 == 0.5).
    if delay == duration:
        delay = duration * 0.4
    # 60 Hz represents the source 50/150 ms delays and the stock 100 ms contact window exactly.
    fps = 60
    end = round(duration * fps)
    contact = min(end - 2, max(1, round(delay * fps)))
    release = min(end - 1, max(contact + 1, contact + round(CONTACT_SECONDS * fps)))
    if not 0 < contact < release < end:
        raise ValueError("The melee action has no finite approach, contact or recovery window")
    source_frames = np.linspace(0, action.frame_count - 1, end + 1)
    notes = [(name, round(frame * end / (action.frame_count - 1))) for name, frame in action.notes]

    def tracks(channels, sample_at, rotation):
        result = {}
        for name, track in channels.items():
            if len(track.frames) == 1:
                result[name] = Track((0,), track.values)
                continue
            values = np.array([np.interp(sample_at, track.frames, v) for v in track.values.T]).T
            if rotation:
                values /= np.linalg.norm(values, axis=1, keepdims=True)
            result[name] = Track(tuple(range(len(sample_at))), values)
        return result

    for role, start, stop in (("melee_into", 0, contact), ("melee", contact, release),
                              ("melee_out", release, end)):
        samples = source_frames[start:stop + 1]
        local_notes = tuple((name, frame - start) for name, frame in notes
                            if start <= frame < stop or (frame == stop == end))
        yield role, replace(action, frame_count=len(samples), fps=fps, loop=False,
                            rotations=tracks(action.rotations, samples, True),
                            translations=tracks(action.translations, samples, False), notes=local_notes)


def hands_events(role, *, weapon_endpoint=False, interrupt_frame=0):
    if role == "melee_into":
        return [(0, "ae_zoomInhibitOn", ""), (0, "ae_handsSuppressAllAdditiveAnims", True),
                (0, "ae_weaponGUIShow", False)]
    if role == "melee":
        # An attached blade moves on the weapon animator. Without an attached
        # endpoint the native joint event retains its stock hands receiver.
        if weapon_endpoint:
            return [(0, "ae_handsStartMeleeTraceTag", ("right_hand", "melee_trace"))]
        return [(0, "ae_handsStartJointMeleeTrace", ("right_hand", "melee_impact"))]
    if role != "melee_out":
        raise ValueError(f"Unknown melee phase {role}")
    return [(0, "ae_handsEndMeleeTrace", ""), (0, "ae_stopMeleeLunge", ""),
            (0, "ae_handsSuppressAllAdditiveAnims", False), (0, "ae_resetHandsFOVScale", ""),
            (0, "ae_weaponGUIShow", True), (0, "ae_zoomInhibitOff", ""),
            (interrupt_frame, "ae_interruptTransitionForMelee", ""),
            (interrupt_frame, "ae_setInterruptible", 1)]


def selected_trees(ordinary, charge):
    # Stock meleeSelect uses its second branch for sprint, with the normal strike on 0 and 2.
    return tuple(hands.HandsTreeSpec(i, "anim[meleeSelect]",
                                     tuple(hands.HandsAliasSpec(clip) for clip in (normal, sprint, normal)))
                 for i, (normal, sprint) in enumerate(zip(ordinary, charge)))
