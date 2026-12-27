"""Immutable local-space interchange. Render faces are clockwise, trace faces CCW.

Arrays are indexed by vertex unless stated otherwise. Positions, radii and
distances share the frame's units. Do not apply the source transform twice.
"""
from dataclasses import dataclass, field
from typing import Any
import numpy as np

Point = tuple[float, float, float]
Bounds = tuple[float, float, float, float, float, float]
ZERO = (0., 0., 0.)
IDENTITY = ((1., 0., 0.), (0., 1., 0.), (0., 0., 1.))


@dataclass(frozen=True)
class Frame:
    bounds: Bounds
    source_origin: Point = ZERO
    scale: float = 1.

    def __post_init__(self):
        lo, hi = np.array(self.bounds).reshape(2, 3)
        if not np.isfinite([*lo, *hi, *self.source_origin, self.scale]).all() or (
                lo >= hi).any() or self.scale <= 0:
            raise ValueError("Provide finite increasing room bounds and a positive scale")


@dataclass(frozen=True)
class Surface:
    material: str
    positions: np.ndarray
    uv: np.ndarray
    faces: np.ndarray
    normals: np.ndarray | None = None
    tangents: np.ndarray | None = None
    colors: np.ndarray | None = None
    auxiliary: np.ndarray | None = None
    patches: tuple[str, ...] = ()
    tangent_signs: np.ndarray | None = None
    irradiance: np.ndarray | None = None

    def __post_init__(self):
        n = len(self.positions)
        if (not self.material or self.positions.shape != (n, 3) or self.uv.shape != (n, 2)
                or self.faces.ndim != 2 or self.faces.shape[1] != 3 or not self.faces.size
                or self.faces.dtype.kind not in 'iu' or self.faces.min() < 0 or self.faces.max() >= n):
            raise ValueError(f"Invalid surface topology for {self.material}")
        for arr in (self.positions, self.uv, self.normals, self.tangents, self.colors, self.auxiliary,
                    self.tangent_signs, self.irradiance):
            if arr is not None and (len(arr) != n or not np.isfinite(arr).all()):
                raise ValueError(f"Invalid vertex stream for {self.material}")
        if self.irradiance is not None and (self.irradiance.shape != (n, 3) or (self.irradiance < 0).any()):
            raise ValueError(f"Invalid irradiance stream for {self.material}")


@dataclass(frozen=True)
class Look:
    name: str
    diffuse: np.ndarray
    normal: np.ndarray
    specular: np.ndarray
    glow: np.ndarray | None = None
    gloss: float = .5
    cutout: bool = False
    blend: str = "opaque"
    twosided: bool = False
    clamp_u: bool = False
    clamp_v: bool = False


@dataclass(frozen=True)
class Sky:
    name: str
    faces: dict[str, np.ndarray]


@dataclass(frozen=True)
class Fog:
    color: Point
    start: float
    end: float = 1800.
    scale: float = .0008
    height_start: float = 0.
    height_falloff: float = 0.
    density: float = 0.
    max_opacity: float = 0.

    def __post_init__(self):
        if (not np.isfinite([*self.color, self.start, self.end, self.scale,
                             self.height_start, self.height_falloff, self.density, self.max_opacity]).all()
                or min(self.color) < 0 or self.start < 0 or self.end <= 0 or self.scale < 0
                or self.height_falloff < 0 or self.density < 0 or not 0. <= self.max_opacity <= 1.):
            raise ValueError("Provide finite non-negative fog parameters")


@dataclass(frozen=True)
class Portal:
    bounds: Bounds
    normal: Point


@dataclass(frozen=True)
class Collision:
    solids: np.ndarray
    floors: np.ndarray
    flight: tuple[Bounds, ...] = ()
    actor_clips: np.ndarray = field(default_factory=lambda: np.empty((0, 3, 3), np.float32))
    nav_clips: np.ndarray = field(default_factory=lambda: np.empty((0, 3, 3), np.float32))

    @property
    def nav_blockers(self) -> np.ndarray:
        parts = [a for a in (self.solids, self.actor_clips, self.nav_clips) if len(a)]
        return np.concatenate(parts).astype(np.float32) if len(parts) > 1 else self.solids

    @property
    def nav_floors(self) -> np.ndarray:
        if not len(self.nav_clips):
            return self.floors
        nrm = np.cross(self.nav_clips[:, 1] - self.nav_clips[:, 0], self.nav_clips[:, 2] - self.nav_clips[:, 0])
        area = np.linalg.norm(nrm, axis=1)
        up = (area > 1e-5) & (nrm[:, 2] >= .7 * area)
        return np.concatenate((self.floors, self.nav_clips[up])).astype(np.float32) if up.any() else self.floors

    @classmethod
    def classify(cls, triangles, flight=(), *, actor_clips=(), nav_clips=()):
        tri = np.asarray(triangles, dtype=np.float32).reshape(-1, 3, 3)
        ac = (np.asarray(actor_clips, dtype=np.float32).reshape(-1, 3, 3)
              if len(actor_clips) else np.empty((0, 3, 3), np.float32))
        nc = (np.asarray(nav_clips, dtype=np.float32).reshape(-1, 3, 3)
              if len(nav_clips) else np.empty((0, 3, 3), np.float32))
        normal = np.cross(tri[:, 1]-tri[:, 0], tri[:, 2]-tri[:, 0])
        area = np.linalg.norm(normal, axis=1)
        supports = np.concatenate((tri, ac)) if len(ac) else tri
        sup_n = np.cross(supports[:, 1]-supports[:, 0], supports[:, 2]-supports[:, 0])
        sup_a = np.linalg.norm(sup_n, axis=1)
        up = (sup_a > 1e-5) & (sup_n[:, 2] >= .7 * sup_a)
        if not up.any():
            raise ValueError("Room collision has no upward supports")
        ac_valid = ac[np.linalg.norm(np.cross(ac[:, 1]-ac[:, 0], ac[:, 2]-ac[:, 0]), axis=1) > 1e-5] if len(ac) else ac
        nc_valid = nc[np.linalg.norm(np.cross(nc[:, 1]-nc[:, 0], nc[:, 2]-nc[:, 0]), axis=1) > 1e-5] if len(nc) else nc
        return cls(tri[area > 1e-5], supports[up], tuple(flight), ac_valid, nc_valid)


@dataclass(frozen=True)
class Acoustics:
    # 1-based split nodes, 0 void, negative cells. Portals use positive cell IDs.
    nodes: tuple = ()
    portals: tuple = ()
    slots: tuple[int, ...] = (1,)
    environments: tuple[tuple[Point, str, str], ...] = ()


@dataclass(frozen=True)
class Light:
    name: str
    origin: Point
    radius: Point
    color: Point
    center: Point = ZERO
    basis: tuple = IDENTITY
    shadows: bool = True
    projection: tuple = ()
    intensity: float = 1.
    material: str = ""


@dataclass(frozen=True)
class Ambient:
    spacing: int = 128
    reflectance: float = .24
    minimum: Point = (.018, .021, .025)
    # Distant sources as (direction toward the source, incident RGB).
    directional: tuple[tuple[Point, Point], ...] = ()


@dataclass(frozen=True)
class Probe:
    name: str
    origin: Point
    radius: Point
    center: Point = ZERO


@dataclass(frozen=True)
class Speaker:
    name: str
    origin: Point
    shader: str
    volume: float = 0.
    near: float = 40.
    far: float = 600.
    triggered: bool = False


@dataclass(frozen=True)
class Emitter:
    name: str
    origin: Point
    particle: str
    basis: tuple = IDENTITY


@dataclass(frozen=True)
class Model:
    name: str
    origin: Point
    surfaces: tuple[Surface, ...] = ()
    clip: np.ndarray | None = None
    reference: str = ""
    basis: tuple = IDENTITY
    scale: Point = (1., 1., 1.)


@dataclass(frozen=True)
class Anchor:
    name: str
    origin: Point
    yaw: float = 0.


@dataclass(frozen=True)
class Behavior:
    kind: str
    name: str
    settings: dict[str, Any]


@dataclass(frozen=True)
class Resource:
    role: str
    source: str
    size: int
    digest: str
    store: str
    logical: str


@dataclass(frozen=True)
class World:
    frame: Frame
    surfaces: tuple[Surface, ...]
    collision: Collision
    looks: tuple[Look, ...] = ()
    portals: tuple[Portal, ...] = ()
    sky: Sky | None = None
    acoustics: Acoustics = Acoustics()
    ambient: Ambient = Ambient()
    lights: tuple[Light, ...] = ()
    probes: tuple[Probe, ...] = ()
    speakers: tuple[Speaker, ...] = ()
    emitters: tuple[Emitter, ...] = ()
    models: tuple[Model, ...] = ()
    anchors: tuple[Anchor, ...] = ()
    behaviors: tuple[Behavior, ...] = ()
    environment: str = ""
    resources: tuple[Resource, ...] = ()
    evidence: dict = field(default_factory=dict)
    fog: Fog | None = None
