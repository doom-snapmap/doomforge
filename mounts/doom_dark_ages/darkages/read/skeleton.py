"""Read the version 29 skeleton payload used by The Dark Ages."""

from __future__ import annotations

from dataclasses import dataclass
from math import isfinite
from struct import Struct


_HEADER = Struct("<6I10Hf")
_U32 = Struct("<I")
_PAIR = Struct("<2H")
_PARENT = Struct("<h")
_QUAT = Struct("<4f")
_VECTOR = Struct("<3f")
_MATRIX = Struct("<12f")


@dataclass(frozen=True, slots=True)
class Skeleton:
    joint_names: tuple[str, ...]
    parents: tuple[int, ...]
    rotations: tuple[tuple[float, ...], ...]
    scales: tuple[tuple[float, ...], ...]
    translations: tuple[tuple[float, ...], ...]
    inverse_bind: tuple[tuple[float, ...], ...]
    channel_names: tuple[str, ...]
    group_names: tuple[str, ...]
    model_names: tuple[str, ...]
    group_weights: tuple[bytes, ...]
    channel_defaults: tuple[float, ...]
    channel_values: tuple[int, ...]

    def max_inverse_bind_error(self) -> float:
        """Largest absolute error when each world bind is composed with its stored inverse."""
        import numpy as np

        identity = np.eye(4)
        world = []
        error = 0.0
        for i, parent in enumerate(self.parents):
            x, y, z, w = self.rotations[i]
            rotation = np.array((
                (1 - 2 * (y*y + z*z), 2 * (x*y - z*w), 2 * (x*z + y*w)),
                (2 * (x*y + z*w), 1 - 2 * (x*x + z*z), 2 * (y*z - x*w)),
                (2 * (x*z - y*w), 2 * (y*z + x*w), 1 - 2 * (x*x + y*y)),
            ))
            local = identity.copy()
            local[:3, :3] = rotation * self.scales[i]
            local[:3, 3] = self.translations[i]
            model = world[parent] @ local if parent >= 0 else local
            world.append(model)
            inverse = identity.copy()
            inverse[:3] = np.asarray(self.inverse_bind[i]).reshape(3, 4)
            error = max(error, float(np.abs(model @ inverse - identity).max()))
        return error


def _read_names(tail: memoryview, at: int, count: int) -> tuple[tuple[str, ...], int]:
    names = []
    for _ in range(count):
        if at + 4 > len(tail):
            raise ValueError("truncated skeleton name length")
        (size,) = _U32.unpack_from(tail, at)
        at += 4
        if at + size > len(tail):
            raise ValueError("truncated skeleton name")
        names.append(bytes(tail[at:at + size]).decode("utf-8"))
        at += size
    return tuple(names), at


def _poses(data: memoryview, at: int, count: int, row: Struct) -> tuple[tuple[float, ...], ...]:
    values = tuple(row.iter_unpack(data[at:at + count * row.size]))
    if not all(isfinite(value) for pose in values for value in pose):
        raise ValueError("nonfinite skeleton bind pose")
    return values


def parse_skeleton(body: bytes) -> Skeleton:
    if len(body) < 4 + _HEADER.size:
        raise ValueError("truncated skeleton header")
    (size,) = _U32.unpack_from(body)
    if not _HEADER.size <= size <= len(body) - 4:
        raise ValueError("invalid skeleton block size")
    data = memoryview(body)[4:4 + size]
    tail = memoryview(body)[4 + size:]
    (
        inner_size, groups, pose, inverse, _, _, joints, padded, parent, child,
        table_a, table_b, channels, channel_table, _, map_offset, _,
    ) = _HEADER.unpack_from(data)
    padded_channels = (channels + 7) & ~7
    if not (
        size == inner_size
        and joints > 0 and padded == (joints + 7) & ~7
        and parent == _HEADER.size
        and (child, table_a, table_b, channel_table) == tuple(parent + padded * 2 * i for i in range(1, 5))
        and pose == channel_table + padded_channels * 2
        and inverse == pose + padded * 40 + padded_channels * 4
        and groups == inverse + (padded + 1) * _MATRIX.size
        and groups + _PAIR.size <= len(data)
    ):
        raise ValueError("unsupported skeleton table layout")
    (group_count, model_count) = _PAIR.unpack_from(data, groups)
    group_data = groups + 4 + 2 * (group_count + model_count)
    mask_start = group_data + group_count * model_count
    mask_end = mask_start + 2 * group_count * padded
    if ((mask_end + 1) & ~1 != groups + map_offset
            or groups + map_offset > len(data)):
        raise ValueError("unsupported skeleton joint group layout")
    masks = tuple(bytes(data[mask_start + i * padded:mask_start + i * padded + joints])
                  for i in range(group_count))
    parents = tuple(p for (p,) in _PARENT.iter_unpack(data[parent:parent + joints * 2]))
    if parents[0] != -1 or any(not 0 <= p < i for i, p in enumerate(parents[1:], 1)):
        raise ValueError("invalid skeleton parent hierarchy")

    names, at = _read_names(tail, 0, padded)
    channel_names, at = _read_names(tail, at, padded_channels)
    if at + 4 * padded_channels > len(tail):
        raise ValueError("truncated skeleton channel values")
    channel_values = tuple(v for (v,) in _U32.iter_unpack(tail[at:at + channels * 4]))
    # Channel values sit between the padded name tables and the group and model names.
    group_names, at = _read_names(tail, at + padded_channels * 4, group_count)
    model_names, at = _read_names(tail, at, model_count)
    if (at != len(tail) or not all(names[:joints]) or any(names[joints:])
            or not all(channel_names[:channels]) or any(channel_names[channels:])):
        raise ValueError("invalid skeleton name tables")
    return Skeleton(
        names[:joints], parents,
        _poses(data, pose, joints, _QUAT),
        _poses(data, pose + padded * 16, joints, _VECTOR),
        _poses(data, pose + padded * 28, joints, _VECTOR),
        _poses(data, inverse, joints, _MATRIX),
        channel_names[:channels], group_names, model_names, masks,
        tuple(v for (v,) in Struct("<f").iter_unpack(data[pose + padded * 40:pose + padded * 40 + channels * 4])),
        channel_values,
    )
