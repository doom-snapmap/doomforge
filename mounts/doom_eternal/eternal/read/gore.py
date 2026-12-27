"""A demon's Eternal gore sources, read from its full inventory.

Everything here is a pure reader over the inventory's object store: the gore
containers and wound decls (text), the havok ragdolls (``.hkt``, typed
where the fields are established), the skeletons the ragdolls bind to
(joint names, parents and bind-pose model positions, in units) and the
primary mesh (for the clipping spheres that hide a destructible surface).
Which skeletons, ragdolls and figures belong to the demon is the inventory's
own record: the extracted skeleton and ragdoll assets (keyed by their file
stem), the owner's articulatedFigure decls (model and havokragdoll) and the
md6Def the extraction was made for.
"""

from __future__ import annotations

import dataclasses
import hashlib
import json
import math
import re
import struct
from functools import cached_property
from pathlib import Path

from mounts.doom_eternal.eternal.read.ragdoll import parse as parse_hkt
from mounts.sdk.core.decl.decltext import Node, parse, unquote
from mounts.sdk.core.ledger import untracked

REPO = Path(__file__).resolve().parents[4]
from mounts.sdk.core import paths as P
from mounts.sdk.doom2016.units import UNITS_PER_METRE

def stem(path: str) -> str:
    """A skeleton's or ragdoll's key: its file name without the extension."""
    return path.rsplit("/", 1)[-1].rsplit(".", 1)[0]


class GoreSourceError(ValueError):
    pass


@dataclasses.dataclass(frozen=True)
class Skeleton:
    names: tuple[str, ...]
    parents: tuple[int, ...]
    positions: tuple[tuple[float, float, float], ...]   # bind pose, model space, units
    # each joint's own x, y, z axes in the bind pose, in model space (unit vectors); empty when not read
    axes: tuple[tuple[tuple[float, float, float], ...], ...] = ()

    def index(self, name: str) -> int:
        low = name.lower()
        for i, n in enumerate(self.names):
            if n.lower() == low:
                return i
        raise GoreSourceError(f"joint {name!r} is not in the skeleton")

    def has(self, name: str) -> bool:
        return any(n.lower() == name.lower() for n in self.names)

    def exact(self, name: str) -> str:
        return self.names[self.index(name)]

    def pos(self, name: str) -> tuple[float, float, float]:
        return self.positions[self.index(name)]

    def descendants(self, name: str) -> list[int]:
        root = self.index(name)
        out = []
        for i in range(len(self.names)):
            j = i
            while j > root:
                j = self.parents[j]
            if j == root and i != root:
                out.append(i)
        return out


def read_skeleton(body: bytes) -> Skeleton:
    """Eternal little-endian md6skl: joint names, parents and the bind pose
    from the inverse base-pose matrices (model position = -R^T t), in units, and each joint's axes in model space
    (the rows of R, which takes model space into the joint's)."""

    (size,) = struct.unpack_from("<I", body, 0)
    blob, tail = body[4:4 + size], body[4 + size:]
    fields = struct.unpack_from("<10H", blob, 0)
    nj, nc, inverse_base, parent_tbl = fields[1], fields[2], fields[5], fields[6]
    pj, pc = (nj + 7) & ~7, (nc + 7) & ~7
    names, off = [], 0
    for _ in range(pj + pc):
        (n,) = struct.unpack_from("<I", tail, off)
        names.append(tail[off + 4:off + 4 + n].decode("ascii"))
        off += 4 + n
    parents = struct.unpack_from("<%dh" % pj, blob, parent_tbl)[:nj]
    pos, axes = [], []
    for j in range(nj):
        m = struct.unpack_from("<12f", blob, inverse_base + j * 48)
        r = ((m[0], m[1], m[2]), (m[4], m[5], m[6]), (m[8], m[9], m[10]))
        t = (m[3], m[7], m[11])
        pos.append(tuple(-(r[0][k] * t[0] + r[1][k] * t[1] + r[2][k] * t[2]) * UNITS_PER_METRE for k in range(3)))
        axes.append(tuple(tuple(c / (math.sqrt(sum(x * x for x in row)) or 1.0) for c in row) for row in r))
    return Skeleton(tuple(names[:nj]), tuple(parents), tuple(pos), tuple(axes))


@dataclasses.dataclass(frozen=True)
class RagdollBody:
    joint: str                 # Eternal spelling
    contained: str             # Eternal contained-joint list ("*" = joint and its children)
    position_m: tuple[float, float, float]
    radius_m: float


@dataclasses.dataclass(frozen=True)
class RagdollConstraint:
    child: str                 # joint of the child body (Eternal spelling)
    parent: str
    kind: str                  # "ballAndSocket" | "hinge"
    friction: float
    cone_deg: float | None     # ball and socket
    twist_axis: tuple[float, float, float] | None
    low_deg: float | None      # hinge
    high_deg: float | None


@dataclasses.dataclass(frozen=True)
class Ragdoll:
    name: str
    bodies: tuple[RagdollBody, ...]
    constraints: tuple[RagdollConstraint, ...]
    # bodies whose record gives no capsule radius (0.0 at +96), drawn at the figure's median typed radius (a degrade)
    untyped_radius: tuple[str, ...] = ()


def _f(data: bytes, off: int) -> float:
    return struct.unpack_from("<f", data, off)[0]


def type_ragdoll(name: str, data: bytes) -> Ragdoll:
    """The fields of the id flat ragdoll record this lane types (TY12).

    Body, from the start of the run before the rigid-body name (104 bytes):
    +84 position x, y, z (metres, model space: equals the bound joint's bind
    pose on all 14 bodies of the first ported demon), +96 shape radius (metres).  Constraint,
    from the run before the constraint name (139 bytes): +0 friction (0.8 on
    every constraint of the first ported demon), +8 first limit, +12 second limit, +32 twist axis
    x, y, z (model space); the constraint kind is the byte at +43 of the run
    after the name (2 ball and socket with a cone limit of +8 degrees; 4 hinge
    with limits +8 .. +12 degrees, 666 meaning unset)."""

    rd = parse_hkt(data)
    by_name = {}
    bodies = []
    typed = []
    for b in rd.bodies:
        s, _e = b.span_before_name
        rad = _f(data, s + 96)
        if rad != 0.0 and not (0.01 < rad < 5.0):
            raise GoreSourceError(f"{name}: body {b.joint} radius {rad} out of range")
        if rad:
            typed.append(rad)
    # a body whose record holds 0.0 where a capsule's radius is (the second ported demon's cut kill body: one waist
    # body of 19, mass 5) has a shape this reader does not type; it takes the median of the figure's typed radii
    median = sorted(typed)[len(typed) // 2] if typed else 0.1
    untyped = []
    for b in rd.bodies:
        s, _e = b.span_before_name
        pos = (_f(data, s + 84), _f(data, s + 88), _f(data, s + 92))
        rad = _f(data, s + 96)
        if not rad:
            untyped.append(b.joint)
            rad = median
        body = RagdollBody(b.joint, b.contained_joints, pos, rad)
        bodies.append(body)
        by_name[b.name or ("ragdoll_" + b.joint)] = body
    cons = []
    for c in rd.constraints:
        s, _e = c.span_before_name
        a, _ = c.span_after_name
        kind_byte = data[a + 43]
        kind = {2: "ballAndSocket", 4: "hinge"}.get(kind_byte)
        if kind is None:
            raise GoreSourceError(f"{name}: constraint {c.name} kind byte {kind_byte}")
        fr = _f(data, s)
        l1, l2 = _f(data, s + 8), _f(data, s + 12)
        axis = (_f(data, s + 32), _f(data, s + 36), _f(data, s + 40))
        child, parent = by_name[c.child], by_name[c.parent]
        if kind == "ballAndSocket":
            n = math.sqrt(sum(x * x for x in axis))
            if not 0.9 < n < 1.1 or not 0 < l1 <= 180:
                raise GoreSourceError(f"{name}: constraint {c.name} cone {l1} axis {axis}")
            cons.append(RagdollConstraint(child.joint, parent.joint, kind, fr, l1, tuple(x / n for x in axis),
                                          None, None))
        else:
            lo = l1 if abs(l1) <= 360 else 0.0
            hi = l2 if abs(l2) <= 360 else 0.0
            cons.append(RagdollConstraint(child.joint, parent.joint, kind, fr, None, None, lo, hi))
    return Ragdoll(name, tuple(bodies), tuple(cons), tuple(untyped))


class EternalGore:
    """A demon's Eternal gore closure (its full inventory and object store)."""

    def __init__(self, inventory: Path):
        self.inventory = Path(inventory)
        inv = json.loads(self.inventory.read_text(encoding="utf-8"))
        self.assets = {a["name"]: a for a in inv["assets"]}
        # the md6Def the extraction was made for (the owner's own model)
        self.main_md6def = (inv.get("md6def_animation_census") or {}).get("md6def", "")
        self.skeleton_paths = {stem(a["name"]): a["name"] for a in inv["assets"]
                               if a.get("asset_type") == "skeleton" and a.get("status") == "extracted"}
        self.ragdoll_paths = {stem(a["name"]): a["name"] for a in inv["assets"]
                              if a.get("asset_type") == "havokragdoll" and a.get("status") == "extracted"}

    def body(self, name: str) -> bytes:
        row = self.assets.get(name)
        if row is None or row.get("status") != "extracted":
            raise GoreSourceError(f"{name} is not extracted in {self.inventory}")
        data = P.object_file(row["body"]["object"]).read_bytes()
        if hashlib.sha256(data).hexdigest() != row["body"]["sha256"]:
            raise GoreSourceError(f"object store body differs from the inventory: {name}")
        return data

    def decl(self, type_folder: str, name: str) -> Node:
        """The decl's tree; during a conversion every value a rule reads from it is observed by the coverage ledger
        (doomforge.core.ledger.track), as every other Eternal decl read is (read.decls.EternalDecls.tree)."""
        from mounts.sdk.core.ledger import track

        text = self.body(f"generated/decls/{type_folder}/{name}.decl").decode("utf-8", "replace")
        return track(parse(text), f"{type_folder.lower()}/{name}")

    def has_decl(self, type_folder: str, name: str) -> bool:
        return f"generated/decls/{type_folder}/{name}.decl" in self.assets

    @untracked()
    def model_container(self, name: str) -> Node:
        """Resolve the container's model, effects and indexed wounds. An override can replace just one inherited wound."""
        tree = self.decl("gorecontainer", name)
        current = tree
        seen = {name}
        edit = tree.ensure("edit")
        inherited_fields = {key for key in ("model", "fxDecl") if edit.get(key) is None}
        wounds = edit.get("wounds")
        count = wounds.get("num") if wounds is not None else None
        slots = {n.key: n for n in items(wounds)}
        while inherited_fields or count is None or any(f"item[{i}]" not in slots for i in range(int(count.value))):
            parent = unquote(current.scalar("inherit") or "")
            if not parent or not self.has_decl("gorecontainer", parent):
                break
            if parent in seen:
                raise GoreSourceError(f"gore container inheritance cycle at {parent}")
            seen.add(parent)
            current = self.decl("gorecontainer", parent)
            for key in sorted(inherited_fields):
                value = current.find("edit", key)
                if value is not None:
                    edit.children.append(value.copy())
                    inherited_fields.remove(key)
            inherited = current.find("edit", "wounds")
            if inherited is None:
                continue
            count = count or inherited.get("num")
            for item in items(inherited):
                slots.setdefault(item.key, item)
            if count is not None:
                # The child's count also truncates a parent's longer list.
                size = int(count.value)
                keys = (f"item[{i}]" for i in range(size))
                edit.ensure("wounds").children = [count] + [slots[k] for k in keys if k in slots]
        return tree

    def names(self, type_folder: str, prefix: str = "") -> list[str]:
        head = f"generated/decls/{type_folder}/{prefix}"
        return sorted(n[len(f"generated/decls/{type_folder}/"):-5] for n in self.assets
                      if n.startswith(head) and n.endswith(".decl"))

    @cached_property
    def skeletons(self) -> "_Lazy":
        """skeleton key -> Skeleton, read when first asked for."""
        return _Lazy(lambda k: read_skeleton(self.body(self.skeleton_paths[k])))

    @cached_property
    def ragdolls(self) -> "_Lazy":
        """ragdoll key -> Ragdoll, read when first asked for."""
        return _Lazy(lambda k: type_ragdoll(k, self.body(self.ragdoll_paths[k])))

    def md6def_decl(self, md6def: str) -> str:
        """The inventory name of an md6Def's decl (``md6def/<path>.md6``)."""
        return f"generated/decls/md6def/{md6def}.decl"

    def md6def_chain(self, md6def: str) -> list[tuple[str, str]]:
        from mounts.doom_eternal.eternal.read.md6def import md6_chain

        def model(name):
            path = self.md6def_decl(name)
            return self.body(path).decode("utf-8", "replace") if path in self.assets else None

        return md6_chain(model, md6def)

    def model_text(self, md6def: str) -> str:
        """Read inherited model groups and frame events in parent-to-child order."""
        name = md6def if md6def.startswith("md6def/") else "md6def/" + md6def
        return "\n".join(text for _, text in reversed(self.md6def_chain(name)))

    def md6def_mesh(self, md6def: str) -> str:
        """The model's mesh after applying its init directives and parents."""
        from mounts.doom_eternal.eternal.read.md6def import mesh_of

        mesh = mesh_of(self.md6def_chain(md6def))
        if mesh is None:
            raise GoreSourceError(f"{md6def} and its parents name no mesh")
        return mesh

    def md6def_skeleton(self, md6def: str) -> str:
        """The skeleton key (file stem) of an md6Def's mesh, as the inventory's mesh row records it."""
        row = self.assets.get(self.md6def_mesh(md6def)) or {}
        skeleton = (row.get("mesh") or {}).get("skeleton")
        if not skeleton:
            raise GoreSourceError(f"the mesh of {md6def} records no skeleton in {self.inventory}")
        return stem(skeleton)

    @cached_property
    def figures(self) -> dict[str, dict]:
        """The demon's own Eternal articulatedFigure decls: name -> {"model": md6Def, "ragdoll": ragdoll key}. A
        figure is the demon's when the closure scopes it to the owner or its model is the demon's own md6Def (the
        closure scopes by the owner's name, and Eternal names one demon's main figure ``arachnatron``)."""
        out = {}
        inherited = {name.lower() for name, _ in self.md6def_chain(self.main_md6def)[1:]}
        for name in self.names("articulatedfigure"):
            row = self.assets[f"generated/decls/articulatedfigure/{name}.decl"]
            if row.get("status") != "extracted":
                continue
            text = self.body(f"generated/decls/articulatedfigure/{name}.decl").decode("utf-8", "replace")
            model = re.search(r'\bmodel\s+"([^"]+)"', text)
            ragdoll = re.search(r'\bhavokragdoll\s+"([^"]+)"', text)
            if not (model and ragdoll):
                continue
            if row.get("scope") == "owner" or model.group(1).lower() == self.main_md6def.lower():
                out[name] = {"model": model.group(1), "ragdoll": stem(ragdoll.group(1))}
            elif model.group(1).lower() in inherited:
                # A variant can equip its parent's shared articulated figure.
                # Only the exact figure selected by the entity will be rebound.
                out[name] = {"model": model.group(1), "ragdoll": stem(ragdoll.group(1)), "inherited": True}
        return out

    def mesh_parts(self, mesh: str | None = None) -> tuple[bytes, bytes]:
        """(lod0 geometry, mesh stub) of a mesh of the closure, by default the primary mesh (the main md6Def's)."""
        primary = mesh or self.md6def_mesh(self.main_md6def)
        row = self.assets[primary]
        lod0 = next(s for s in row.get("streams", []) if s["lod"] == 0 and s.get("status") == "extracted")
        geo = P.object_file(lod0["decoded"]["object"]).read_bytes()
        return geo, self.body(primary)


class _Lazy(dict):
    """A dict that reads a missing key with ``load`` (and keeps it)."""

    def __init__(self, load):
        super().__init__()
        self._load = load

    def __missing__(self, key):
        value = self[key] = self._load(key)
        return value


def items(node: Node | None) -> list[Node]:
    """A list's items. Reading them reads the list's ``num`` too (its count is the list's own), which the coverage
    ledger credits to the rule that asked for the list (this module is the ledger's infrastructure)."""
    if node is not None:
        node.scalar("num")
    return [c for c in (node.children if node is not None else []) if c.key.startswith("item[")]


def strings(node: Node | None) -> list[str]:
    return [unquote(c.value) for c in items(node) if not c.is_block]


__all__ = ["EternalGore", "Skeleton", "Ragdoll", "RagdollBody", "RagdollConstraint", "GoreSourceError",
           "read_skeleton", "type_ragdoll", "items", "strings"]
