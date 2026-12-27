"""Bake per-clip rate changes into the host tracks and the matching event timeline.

The host's entity-wide animation time scale multiplies absolute game time.
Changing it on a frame command would also jump unrelated animation channels.
"""
from __future__ import annotations

import math

from mounts.sdk.core.decl.decltext import parse, unquote
from mounts.sdk.doom2016.anim.framesets import resample
from mounts.sdk.doom2016.anim.anim_frames import AnimBlob
from mounts.sdk.doom2016.anim.anim_r1 import parse_container

RATES = {"ae_setRateScale", "ae_setRateScaleWithLerp", "ae_setRateScaleNamed", "ae_setRateScaleWithLerpNamed"}


def named_rates(text, actor, difficulty):
    """The difficulty row of each named scale in the campaign AI globals."""
    result = {}

    for owner in parse(text).find("edit", "entityDifficultyMappings").children:
        if unquote(owner.scalar("parentEntityDef") or "") != actor:
            continue
        scales = owner.find("behaviorModifiers", "animRateScales")
        for item in scales.children if scales else ():
            rows = item.get("difficulty_RateScaleModifiers")
            for entry in rows.children if rows else ():
                if unquote(entry.scalar("difficulty") or "") == difficulty:
                    key = unquote(item.scalar("scalar"))
                    result[key] = float(entry.scalar("multiplier") or 1)
    return result


class Clock:
    """Segments in source frames. A linear rate ramp integrates to a quadratic distance."""
    def __init__(self, events, rates, fps):
        self.segments = [(0., 0., 1., 0.)]
        for e in sorted(events, key=lambda e: e["frame"]):
            if e["name"] not in RATES or e["disabled"]:
                continue
            x = e["frame"]
            args = [v for k, v in e["args"]]
            # 25216728 registrations 14029e760 and 14029e7e0 use opposite
            # orders for the numeric and named ramps, both in seconds.
            value = rates[args[-1]] if e["name"].endswith("Named") else float(args[0])
            duration = 0.
            if e["name"] == "ae_setRateScaleWithLerp":
                duration = float(args[1]) * fps
            elif e["name"] == "ae_setRateScaleWithLerpNamed":
                duration = float(args[0]) * fps
            if value <= 0 or duration < 0 or x < self.segments[-1][0]:
                raise ValueError("unsupported animation rate or overlapping ramps")
            t = self.elapsed(x)
            if duration:
                start = self.segments[-1][2]
                self.segments.append((x, t, start, (value - start) / duration))
                x += duration * (start + value) / 2
                t += duration
            self.segments.append((x, t, value, 0.))

    def elapsed(self, frame):
        x, t, v, a = next(seg for seg in reversed(self.segments) if seg[0] <= frame)
        dx = frame - x
        return t + 2 * dx / (v + math.sqrt(v * v + 2 * a * dx))

    def source(self, elapsed):
        x, t, v, a = next(seg for seg in reversed(self.segments) if seg[1] <= elapsed)
        dt = elapsed - t
        return x + dt * (v + a * dt / 2)


def bake(body, events, rates):
    """Keep host Hz and both end poses. Quantize duration and commands to the nearest frame."""
    blob = AnimBlob(parse_container(body)["blob"], ">")
    last, fps = blob.h["numFrames"] - 1, blob.h["frameRate"]
    clock = Clock(events, rates, fps)
    duration = clock.elapsed(last)
    end = round(duration)
    if not 1 <= end < 65535:
        raise ValueError("invalid baked frame count")
    if any(v != 1 or a != 0 for _, _, v, a in clock.segments):
        positions = [0.] + [clock.source(i * duration / end) for i in range(1, end)] + [last]
        body = resample(body, positions)
    check = AnimBlob(parse_container(body)["blob"], ">")
    if check.h["frameRate"] != fps or check.h["numFrames"] != end + 1:
        raise ValueError("animation clock did not survive encoding")
    frames = [min(end - 1, math.floor(clock.elapsed(e["frame"]) * end / duration + .5)) for e in events]
    return body, {"fps": fps, "frames": frames, "seconds": duration / fps,
                  "baked_seconds": end / fps, "segments": clock.segments}


def retime(source, template, rates, carried):
    """Move commands with their poses. Match before rounding so two close rows stay distinct."""
    from mounts.doom_eternal.eternal.audit.events import hook_prefix, parse_events
    from mounts.doom_eternal.eternal.rules.animation.decltree import parse_text, unq, write
    from mounts.sdk.doom2016.anim.naming import resource

    root = parse_text(template)
    targets = {unq(a.head[1]): a for a in root.find("events").all("anim")}
    report = {}
    for clip, events in parse_events(source).items():
        if not any(e["name"] in RATES and not e["disabled"] for e in events):
            continue
        target = targets.get(resource(clip))
        if target is None:
            continue
        asset = carried(clip)
        asset.body, info = bake(asset.body, events, rates)
        report[clip] = info
        keep = []
        for row in target.all("event"):
            frame, lane = row.find("frame"), int(row.find("row").head[1])
            command = unq(row.head[1])
            message = unq(row.find("string").head[1]) if command == "ae_notify" else ""
            candidates = [e for e in events if e["row"] == lane and not e["disabled"] and
                          (command == e["name"] or message.startswith(hook_prefix(e["name"])))]
            # A host-only scale limit initializes the clip. It has no
            # source pose to project and must remain ahead of the stretch.
            if (not candidates and command == "ae_aDC_TranslationMaxScale"
                    and frame.head[1] == "0" and any(e["name"] == "ae_animDeltaCorrection"
                                                    and "IDEALPOINT_X_SCALE_TO_ATTACK" in str(e["args"])
                                                    for e in events)):
                keep.append(row)
                continue
            if not candidates:
                raise ValueError(f"cannot retime {clip} row {lane} {command} {message}")
            src = min(candidates, key=lambda e: abs(e["frame"] - float(frame.head[1])))
            if src["name"] in RATES:
                continue  # baked, no inert script command
            frame.head[1] = str(info["frames"][src["i"]])
            keep.append(row)
        target.children = keep
        if not keep:
            root.find("events").children.remove(target)
    return write(root), report
