"""Bake a source additive's local scales into its owning animation.

A constant scale with a paired start and stop fits inside the host's existing
clip. Interrupting the clip also releases the scale, including on remote peers.
Only explicitly named scale channels are transferred. The source alias can
carry unrelated joints on other parts of the skeleton.
"""
from __future__ import annotations

import struct

from mounts.sdk.core.decl.decltext import parse, unquote
from mounts.sdk.doom2016.anim.anim_frames import AnimBlob, frame_scales
from mounts.sdk.doom2016.anim.anim_r1 import parse_container
from mounts.sdk.doom2016.anim.anim_tracks import rebuild, retarget
from mounts.doom_eternal.eternal.audit.events import parse_events
from mounts.doom_eternal.eternal.rules.animation.decltree import parse_text, unq


def _blob(clip):
    return AnimBlob(parse_container(clip)["blob"], ">")


def _constants(clip):
    data = _blob(clip)
    if data.maps["animS"] or not data.maps["constS"] or not data.h["flags"] & 1:
        raise ValueError("expected a constant scale on an additive animation")
    return {j: struct.unpack_from(">3f", data.b, data.h["constSOffset"] + 12 * i)
            for i, j in enumerate(data.maps["constS"])}


def _tracks(frames, windows):
    """The source has no timed fade. The host interpolates the two samples
    either side of each switch, as for any other animated scale."""
    tracks = {}
    for key, start, end, scales in windows:
        if not 0 <= start < end <= frames - 1:
            raise ValueError(f"{key}: scale window outside clip or empty")
        for j, scale in scales.items():
            track = tracks.setdefault(j, [(1., 1., 1.)] * frames)
            if any(v != (1., 1., 1.) for v in track[start:end]):
                raise ValueError(f"{key}: overlapping scales on joint {j}")
            track[start:end] = [scale] * (end - start)
    return tracks


def _apply(body, windows):
    base = _blob(body)
    frames = base.h["numFrames"]
    scales = _tracks(frames, windows)
    if base.maps["constS"]:
        # A source clip can already hold a non-unit scale on the same joint.
        # Promote those constants to the new tracks and keep their base pose.
        if base.maps["animS"] or not set(base.maps["constS"]).issubset(scales):
            raise ValueError("cannot replace independent scale tracks")
        for i, j in enumerate(base.maps["constS"]):
            original = struct.unpack_from(">3f", base.b, base.h["constSOffset"] + 12 * i)
            scales[j] = [tuple(a * b for a, b in zip(original, factor)) for factor in scales[j]]
        body = retarget(body, {j: j for m in base.maps.values() for j in m}, channels="RTU")
    cooked = rebuild(body, scales=scales)
    trial = _blob(cooked)
    for i in range(frames):
        actual = frame_scales(trial, i)
        for joint, values in scales.items():
            if joint not in actual or max(abs(a - b) for a, b in zip(actual[joint], values[i])) > 1e-5:
                raise ValueError(f"scale verification failed on joint {joint} at frame {i}")
    return cooked


def bake(md6def, behavior, keys, carried):
    """Use the declarations for alias binding and event timing, before retiming."""
    aliases = {unq(a.value("name")): unq(a.value("anim"))
               for a in parse_text(md6def).find("aliases").all("alias") if a.value("anim")}
    bindings = {}
    for item in parse(behavior).find("edit", "additiveAnimInfos").children:
        if not item.key.startswith("item["):
            continue
        key = unquote(item.scalar("key"))
        if key not in keys:
            continue
        if any(float(item.scalar(field, "value") or "0") > 0 for field in ("blendIn", "blendOut")):
            raise ValueError(f"{key}: timed additive blends require a fade curve")
        name = aliases[unquote(item.scalar("anim"))]
        bindings[key] = _constants(carried(name).body)
    if set(bindings) != set(keys):
        raise ValueError("missing an additive scale binding")
    report = {}
    for clip, rows in parse_events(md6def).items():
        starts, windows = {}, []
        for row in sorted(rows, key=lambda r: r["frame"]):
            if row["disabled"] or row["name"] not in ("ae_playAdditiveAnim", "ae_stopAdditiveAnim"):
                continue
            key = row["args"][0][1]
            if key not in bindings:
                continue
            frame = int(row["frame"] + .5)
            if row["name"] == "ae_playAdditiveAnim":
                if key in starts:
                    raise ValueError(f"{clip}: duplicate start of {key}")
                starts[key] = frame
            elif key in starts:
                windows.append((key, starts.pop(key), frame, bindings[key]))
        if starts:
            raise ValueError(f"{clip}: additive scale crosses a clip boundary")
        if windows:
            asset = carried(clip)
            asset.body = _apply(asset.body, windows)
            report[clip] = windows
    if not report:
        raise ValueError("no additive scale windows matched")
    return report
