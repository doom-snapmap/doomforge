"""Read compiled T4 XAnim v17 exported from a retail zone.

The v17 stream uses separate key indices and quantized rotation/translation
values. Notetrack frame numbers are integers on the same source timeline.
"""
from dataclasses import dataclass
import struct

import numpy as np


@dataclass(frozen=True)
class Track:
    frames: tuple
    values: np.ndarray

    def sample(self, count, *, quaternion=False):
        """Sample the native linear keys, with normalized quaternion lerp."""
        rows = np.array([np.interp(np.arange(count), self.frames, v) for v in self.values.T]).T
        if quaternion:
            rows /= np.linalg.norm(rows, axis=1, keepdims=True)
        return rows


@dataclass(frozen=True)
class XAnim:
    frame_count: int
    fps: int
    loop: bool
    asset_type: int
    rotations: dict
    translations: dict
    notes: tuple
    delta: tuple | None
    empty_rotations: frozenset = frozenset()


class _Reader:
    def __init__(self, data):
        self.data = data
        self.pos = 0

    def take(self, fmt):
        fmt = "<" + fmt
        n = struct.calcsize(fmt)
        if self.pos + n > len(self.data):
            raise ValueError(f"truncated XAnim at byte {self.pos}")
        row = struct.unpack_from(fmt, self.data, self.pos)
        self.pos += n
        return row

    def string(self):
        end = self.data.find(b"\0", self.pos)
        if end < self.pos:
            raise ValueError("unterminated XAnim name")
        value = self.data[self.pos:end].decode("ascii")
        self.pos = end + 1
        return value


def _indices(reader, keys, count):
    if keys <= 1:
        return (0,) if keys else ()
    if keys == count:
        return tuple(range(count))
    if keys > count:
        raise ValueError("XAnim track has more keys than samples")
    frames = reader.take(str(keys) + ("B" if count <= 256 else "H"))
    if frames[-1] >= count or any(b <= a for a, b in zip(frames, frames[1:])):
        raise ValueError("invalid XAnim sparse key indices")
    return frames


def _rotation(reader, count, half, flip):
    keys, = reader.take("H")
    frames = _indices(reader, keys, count)
    if not frames:
        return None
    components = 1 if half else 3
    encoded = np.asarray(reader.take(f"{keys * components}h"), dtype=float).reshape(keys, components)
    values = np.zeros((keys, 4))
    values[:, 3-components:3] = encoded
    values[:, 3] = np.floor(np.sqrt(np.maximum(0, 32767**2 - (encoded**2).sum(axis=1))) + .5)
    values /= np.linalg.norm(values, axis=1, keepdims=True)
    if flip:
        values[0] *= -1
    for i in range(1, keys):
        if np.dot(values[i-1], values[i]) < 0:
            values[i] *= -1
    return Track(frames, values)


def _translation(reader, count):
    keys, = reader.take("H")
    frames = _indices(reader, keys, count)
    if not frames:
        return None
    if keys == 1:
        values = np.asarray([reader.take("3f")])
    else:
        small, = reader.take("B")
        if small not in (0, 1):
            raise ValueError("invalid XAnim translation precision")
        base = np.array(reader.take("3f"))
        span = np.array(reader.take("3f")) / (255 if small else 65535)
        encoded = reader.take(str(3 * keys) + ("B" if small else "H"))
        values = base + np.array(encoded).reshape(keys, 3) * span
    if not np.isfinite(values).all():
        raise ValueError("non-finite XAnim translation")
    return Track(frames, values)


def read_xanim(data: bytes) -> XAnim:
    reader = _Reader(data)
    version, frames, bones, flags, asset_type, fps = reader.take("3H2BH")
    if version != 17 or flags & ~3 or not frames or not fps:
        raise ValueError("invalid compiled T4 XAnim v17 header")
    loop = bool(flags & 1)
    count = frames + int(loop)
    delta = None
    if flags & 2:
        delta = (_rotation(reader, count, True, False), _translation(reader, count))
    mask_size = (bones + 7) // 8
    flip = reader.take(f"{mask_size}B")
    half = reader.take(f"{mask_size}B")
    names = [reader.string() for _ in range(bones)]
    if len(set(names)) != bones or "" in names:
        raise ValueError("invalid XAnim joint names")
    rotations, translations, empty_rotations = {}, {}, set()
    for i, name in enumerate(names):
        bit = 1 << (i % 8)
        q = _rotation(reader, count, half[i // 8] & bit, flip[i // 8] & bit)
        t = _translation(reader, count)
        # A listed joint's empty channel encodes identity/zero (or bind pose for relative bones).
        if q is None:
            empty_rotations.add(name)
        rotations[name] = q or Track((0,), np.array([[0., 0., 0., 1.]]))
        translations[name] = t or Track((0,), np.zeros((1, 3)))
    n_notes, = reader.take("B")
    notes = tuple((reader.string(), reader.take("H")[0]) for _ in range(n_notes))
    if any(frame >= count for _, frame in notes) or reader.pos != len(data):
        raise ValueError("invalid XAnim notetrack or trailing bytes")
    return XAnim(count, fps, loop, asset_type, rotations, translations, notes, delta, frozenset(empty_rotations))
