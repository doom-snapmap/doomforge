"""Convert mounted Havok body shapes and mass properties to native AF primitives."""

from dataclasses import dataclass
from itertools import combinations
import math
import struct

import numpy as np

from mounts.sdk.doom2016.model import capsule
from mounts.sdk.doom2016.model.fragments import quat_matrix
from mounts.sdk.doom2016.units import UNITS_PER_METRE


def vec(values):
    return "( " + ", ".join(f"{x:.9g}" for x in values) + " )"


def _unit(v):
    return v / np.linalg.norm(v)


def _box_axes(points):
    for edges in combinations(points[1:] - points[0], 3):
        basis = np.column_stack([_unit(v) for v in edges])
        if np.allclose(basis.T @ basis, np.eye(3), atol=1e-4):
            if np.linalg.det(basis) < 0:
                basis[:, 0] *= -1
            return basis
    raise ValueError("Box vertices have no orthogonal edge frame")


def _capsule_axes(points):
    line = points[1] - points[0]
    if np.linalg.norm(line) < 1e-8:
        return np.eye(3)
    z = _unit(line)
    x = _unit(np.cross(np.eye(3)[np.argmin(abs(z))], z))
    return np.column_stack([x, np.cross(z, x), z])


def _packed(tag, obj, field):
    x, y, z, exponent = tag.read(obj, "3hH", "compressedMassProperties", field)
    multiplier, = struct.unpack("<f", struct.pack("<I", exponent << 16))
    return np.array([x, y, z]) * (65536 * multiplier)


@dataclass
class NativeBody:
    source_shape: str
    shape: str
    centre: np.ndarray
    basis: np.ndarray
    half: np.ndarray
    mass: float
    volume: float
    inertia_scale: np.ndarray
    support_error: float
    collision: bytes | None

    def lines(self, asset):
        b = self.basis
        angles = np.degrees([math.atan2(-b[2, 0], math.hypot(*b[:2, 0])),
                             math.atan2(b[1, 0], b[0, 0]), math.atan2(b[2, 1], b[2, 2])])
        if self.collision:
            model = f'custom( "{asset}.lwo", ( 0, 0, 0 ), ( 0, 0, 0 ) )'
        else:
            model = f"box( {vec(-self.half)}, {vec(self.half)} )"
        inertia = " ".join(f"{v:.9g}" for v in self.inertia_scale.flat)
        return [f"\tmodel {model}",
                f"\torigin {vec(self.centre)}", f"\tangles {vec(angles)}",
                f"\tdensity {self.mass/self.volume:.10g}", f"\tinertiaScale ( {inertia} )"]

    def receipt(self):
        return {"source_shape": self.source_shape, "target_shape": self.shape, "mass_kg": self.mass,
                "contact_error_bound_m": self.support_error / UNITS_PER_METRE}


def _shape_transform(tag, inst, world):
    return world[:3, :3] @ quat_matrix(tag.read(inst, "4f", "rotation")) @ np.diag(tag.read(inst, "3f", "scale"))


def mass_properties(tag, world):
    """Return the mounted body's mass in kg and centre in model-space metres."""
    inst, = tag.objects("hknpShapeInstance")
    mass_tag, = tag.objects("hknpShapeMassProperties")
    mass, = tag.read(mass_tag, "f", "compressedMassProperties", "mass")
    if mass <= 0 or not math.isfinite(mass):
        raise ValueError("Ragdoll body mass must be positive and finite")
    shift = world @ (*tag.read(inst, "3f", "translation"), 1)
    return mass, _shape_transform(tag, inst, world) @ _packed(tag, mass_tag, "centerOfMass") + shift[:3]


def from_tag(tag, world, *, model_scale=1.0):
    instances = list(tag.objects("hknpShapeInstance"))
    shapes = [(kind, obj) for kind in ("hknpCapsuleShape", "hknpBoxShape") for obj in tag.objects(kind)]
    if len(instances) != 1 or len(shapes) != 1:
        raise ValueError("Articulated bodies require one supported collision shape")
    inst, (source_shape, shape) = instances[0], shapes[0]
    radius, = tag.read(shape, "f", "convexRadius")
    points = np.array([tag.read(p, "3f") for p in tag.objects("hkFloat3")])
    axes = _capsule_axes(points) if source_shape == "hknpCapsuleShape" else _box_axes(points)
    transform = _shape_transform(tag, inst, world)
    scale = np.linalg.norm(transform[:, 0])
    if not np.allclose(transform.T @ transform, np.eye(3)*scale**2, rtol=1e-4, atol=1e-5):
        raise ValueError("Nonuniform ragdoll scale requires an affine collision shape")
    basis = transform @ axes / scale
    mass_tag, = tag.objects("hknpShapeMassProperties")
    mass, centre = mass_properties(tag, world)
    centre = centre * (UNITS_PER_METRE * model_scale)
    units = scale * UNITS_PER_METRE * model_scale
    half = (np.ptp(points @ axes, axis=0)/2 + radius) * units
    collision = None
    if source_shape == "hknpCapsuleShape":
        contact = capsule.build(radius*units, np.linalg.norm(points[1]-points[0])*units/2)
        native, error = "custom", contact.error_bound
        volume, covariance, collision = contact.volume, contact.covariance, contact.bcm
    else:
        native, error = "box", (math.sqrt(3) - 1)*radius*units
        volume, covariance = 8*np.prod(half), np.diag(half**2 / 3)
    native_inertia = mass * (np.eye(3)*np.trace(covariance) - covariance)
    principal = _packed(tag, mass_tag, "inertia") * units**2
    packed_quat = tag.read(mass_tag, "4H", "compressedMassProperties", "majorAxisSpace")
    major_axes = axes.T @ quat_matrix((np.asarray(packed_quat, dtype=float) - 32768) / 30000)
    inertia = major_axes @ np.diag(principal) @ major_axes.T
    if min(principal) <= 0 or mass <= 0:
        raise ValueError("Ragdoll body mass and principal moments must be positive")
    return NativeBody(source_shape, native, centre, basis, half, mass, volume,
                      np.linalg.solve(native_inertia, inertia), float(error), collision)
