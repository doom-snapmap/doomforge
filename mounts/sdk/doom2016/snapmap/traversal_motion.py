"""Match a traversal's landing to the run-out assumed by a DOOM 2016 AAS link."""

from dataclasses import dataclass
import struct

from mounts.sdk.doom2016.anim.anim_frames import AnimBlob, channel_keys, decode_frame
from mounts.sdk.doom2016.anim.anim_r1 import parse_container, serialize_2016


class NoLandingKey(ValueError):
    """The clip needs a new landing path but has no movable key beyond landing."""


@dataclass(frozen=True)
class Motion:
    span: complex
    height: float
    tail: complex

    def forward(self, displacement):
        return (displacement * self.span.conjugate()).real / abs(self.span) if self.span else 0.


def _position(anim, frame):
    _, joints = decode_frame(anim, frame, "msb_stored", "contiguous")
    return complex(*joints.get(0, (0, 0))[:2])


def measure(body, window):
    blob = parse_container(body)["blob"]
    anim = AnimBlob(blob, ">")
    last = anim.h["numFrames"] - 1
    start, end = (_position(anim, min(f, last)) for f in window)
    z0, z1 = (struct.unpack_from(">f", blob, offset)[0] for offset in (0x50, 0x80))
    return Motion(end - start, z1 - z0, _position(anim, last) - end)


def match_runout(body, window, source, stock):
    # The engine corrects toward the clip's final root. A long run after landing
    # can put the corrected landing behind takeoff on a shorter native link.
    available = stock.forward(stock.span + stock.tail)
    if available <= 0 or source.forward(source.tail) <= available:
        return None
    container = parse_container(body)
    anim = AnimBlob(container["blob"], ">")
    ordinal = anim.maps["animT"].index(0)
    keys = []
    for fs in anim.fs:
        positions, entries, _ = channel_keys(fs, "T", "msb_stored", "contiguous", len(anim.maps["animT"]))
        keys.append((fs["frameStart"], fs["base"] + fs["firstT"] + 12 * ordinal))
        keys.extend((fs["frameStart"] + f, fs["base"] + fs["rangeT"] + 12 * i)
                    for f, i in zip(positions[ordinal], entries[ordinal], strict=True))
    end = min(window[1], anim.h["numFrames"] - 1)
    # Keep the first key at or after landing, so interpolation before landing is identical.
    anchor_frame = min((f for f, _ in keys if f >= end), default=end)
    anchor = _position(anim, anchor_frame)
    travel = _position(anim, anim.h["numFrames"] - 1) - anchor
    if abs(travel) < 1e-5:
        raise NoLandingKey("no root keys after landing can fit the native link's run-out")
    final = _position(anim, end) + stock.tail
    scale = (final - anchor) / travel
    out = bytearray(container["blob"])
    for f, offset in keys:
        if f > anchor_frame:
            pos = complex(*struct.unpack_from(">2f", out, offset))
            point = anchor + (pos - anchor) * scale
            struct.pack_into(">2f", out, offset, point.real, point.imag)
    struct.pack_into(">2f", out, 0x78, final.real, final.imag)
    return serialize_2016(container["ts_anim"], container["ts_skel"], container["skel"],
                          container["tb"], container["nb"], bytes(out), container["trailing"])
