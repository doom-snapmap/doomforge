"""Read Doom 3 MD5 v10 mesh weights and sparse animation channels.

Source rules read in id-Software/DOOM-3, neo/renderer/Model_md5.cpp,
neo/game/anim/Anim.cpp and neo/idlib/math/{Quat,Matrix}.h. Checked against
the base game's 23 weapon meshes and 101 animation files.
"""

from dataclasses import dataclass
import re

import numpy as np


class _Reader:
    def __init__(self, text):
        tokens = re.findall(r'//[^\n\r]*|"[^"]*"|[{}()]|[^\s{}()"]+', text)
        self.tokens = (token.strip('"') for token in tokens if not token.startswith("//"))
        self.expect("MD5Version")
        self.expect("10")
        self.expect("commandline")
        self.pop()

    def pop(self):
        value = next(self.tokens, None)
        if value is None:
            raise ValueError("Unexpected end of MD5 file")
        return value

    def expect(self, word):
        value = self.pop()
        if value != word:
            raise ValueError(f"Expected MD5 {word!r}, got {value!r}")

    def count(self, word):
        self.expect(word)
        count = int(self.pop())
        if count < 0:
            raise ValueError(f"Negative MD5 {word}")
        return count

    def vector(self, size=3):
        self.expect("(")
        result = tuple(float(self.pop()) for _ in range(size))
        self.expect(")")
        return result

    def joint(self, index):
        name, parent = self.pop(), int(self.pop())
        if not ((index == 0 and parent == -1) or 0 <= parent < index):
            raise ValueError(f"Invalid MD5 parent {parent} for joint {name}")
        return name, parent


def _quat(xyz):
    # idQuat::CalcW chooses the positive root. idJointMat::SetRotation
    # transposes the idMat3 rows into the column-vector convention of MD6.
    w = np.sqrt(np.abs(1 - np.sum(xyz * xyz, axis=-1, keepdims=True)))
    q = np.concatenate((-xyz, w), axis=-1)
    return q / np.linalg.norm(q, axis=-1, keepdims=True)


@dataclass
class Surface:
    material: str
    uvs: np.ndarray
    indices: np.ndarray
    joints: np.ndarray
    weights: np.ndarray
    offsets: np.ndarray


@dataclass
class Mesh:
    joints: list[str]
    parents: list[int]
    rotations: np.ndarray
    positions: np.ndarray
    surfaces: list[Surface]

    @property
    def materials(self):
        return [s.material for s in self.surfaces]


def _surface(r, joints):
    r.expect("mesh")
    r.expect("{")
    r.expect("shader")
    material = r.pop()
    vertices = r.count("numverts")
    uv, starts, counts = [], [], []
    for i in range(vertices):
        r.expect("vert")
        r.expect(str(i))
        uv.append(r.vector(2))
        starts.append(int(r.pop()))
        counts.append(int(r.pop()))
    faces = []
    for i in range(r.count("numtris")):
        r.expect("tri")
        r.expect(str(i))
        faces.append([int(r.pop()) for _ in range(3)])
    ids, bias, offsets = [], [], []
    for i in range(r.count("numweights")):
        r.expect("weight")
        r.expect(str(i))
        ids.append(int(r.pop()))
        bias.append(float(r.pop()))
        offsets.append(r.vector())
    r.expect("}")
    if not vertices or not faces or np.min(faces) < 0 or np.max(faces) >= vertices:
        raise ValueError(f"Invalid MD5 faces in {material}")
    if not ids or min(ids) < 0 or max(ids) >= joints or min(bias) < 0:
        raise ValueError(f"Invalid MD5 weight in {material}")
    if min(starts) < 0 or min(counts) < 1 or max(np.add(starts, counts)) > len(ids):
        raise ValueError(f"Invalid MD5 vertex weight range in {material}")
    # Several UV corners can reuse a range in the weight table.
    slot = np.arange(max(counts))
    active = slot < np.array(counts)[:, None]
    rows = np.array(starts)[:, None] + np.where(active, slot, 0)
    weights = np.array(bias)[rows] * active
    if not np.allclose(weights.sum(axis=1), 1):
        raise ValueError(f"MD5 weights in {material} must sum to one")
    return Surface(material, np.array(uv), np.array(faces), np.array(ids)[rows], weights, np.array(offsets)[rows])


def read_mesh(text: str) -> Mesh:
    """MD5 meshes specify each joint in absolute model space."""
    r = _Reader(text)
    count, surfaces = r.count("numJoints"), r.count("numMeshes")
    if not 1 <= count <= 248 or not surfaces:
        raise ValueError("A weapon rig needs 1 to 248 joints and at least one mesh")
    r.expect("joints")
    r.expect("{")
    names, parents, positions, xyz = [], [], [], []
    for i in range(count):
        name, parent = r.joint(i)
        names.append(name)
        parents.append(parent)
        positions.append(r.vector())
        xyz.append(r.vector())
    r.expect("}")
    if len({n.casefold() for n in names}) != count:
        raise ValueError("Duplicate MD5 joint name")
    return Mesh(names, parents, _quat(np.array(xyz)), np.array(positions),
                [_surface(r, count) for _ in range(surfaces)])


@dataclass
class Motion:
    joints: list[str]
    parents: list[int]
    rotations: np.ndarray
    positions: np.ndarray
    bounds: np.ndarray
    fps: int


def read_anim(text: str) -> Motion:
    """Apply the six-bit component masks to the parent-relative base frame."""
    r = _Reader(text)
    frames, count = r.count("numFrames"), r.count("numJoints")
    fps, components = r.count("frameRate"), r.count("numAnimatedComponents")
    if not frames or not count or not fps or components > 6 * count:
        raise ValueError("Invalid MD5 animation header")
    r.expect("hierarchy")
    r.expect("{")
    names, parents, channels = [], [], []
    for i in range(count):
        name, parent = r.joint(i)
        names.append(name)
        parents.append(parent)
        flags, start = int(r.pop()), int(r.pop())
        if not 0 <= flags < 64 or not 0 <= start <= components - flags.bit_count():
            raise ValueError(f"Invalid MD5 animation channels for {name}")
        for axis in range(6):
            if flags & (1 << axis):
                channels.append((i, axis, start))
                start += 1
    r.expect("}")
    if sorted(c[2] for c in channels) != list(range(components)):
        raise ValueError("Missing or overlapping MD5 animation channels")
    r.expect("bounds")
    r.expect("{")
    bounds = np.array([(r.vector(), r.vector()) for _ in range(frames)])
    r.expect("}")
    r.expect("baseframe")
    r.expect("{")
    base = np.array([r.vector() + r.vector() for _ in range(count)])
    r.expect("}")
    data = np.empty((frames, components))
    for i in range(frames):
        r.expect("frame")
        r.expect(str(i))
        r.expect("{")
        data[i] = [float(r.pop()) for _ in range(components)]
        r.expect("}")
    pose = np.repeat(base[None], frames, axis=0)
    for joint, axis, channel in channels:
        pose[:, joint, axis] = data[:, channel]
    return Motion(names, parents, _quat(pose[:, :, 3:]), pose[:, :, :3], bounds, fps)
