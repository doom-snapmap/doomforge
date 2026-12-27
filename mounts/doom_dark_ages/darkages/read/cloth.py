"""Read a cooked Havok 2024 cloth resource, retaining the authored operator graph and solver data."""
import struct

import numpy as np

from .ragdoll import TagFile


_SCALARS = {"char": "b", "unsigned char": "B", "signed char": "b", "short": "h", "unsigned short": "H",
            "int": "i", "unsigned int": "I", "unsigned long long": "Q", "float": "f",
            "bool": "?", "hkBool": "?", "hkVector4f": "4f", "hkMatrix4Impl": "16f"}


class _ClothTag(TagFile):
    def __init__(self, blob):
        super().__init__(blob)
        self.sizes = [self._size(i) for i in range(len(self.types))]
        self.decoded = {}

    def _size(self, index):
        while index and not self.types[index].size:
            index = self.types[index].parent
        return self.types[index].size

    def _unpack(self, fmt, pos):
        values = struct.unpack_from("<" + fmt, self.data, pos)
        return values if len(values) != 1 else values[0]

    def item(self, index):
        if not 0 < index < len(self.items):
            raise ValueError(f"Invalid Havok cloth item reference {index}")
        if index not in self.decoded:
            kind, pos, count = self.items[index]
            size = self.sizes[kind]
            if not size or pos + size * count > len(self.data):
                raise ValueError(f"Invalid extent of Havok cloth item {index}")
            self.decoded[index] = None
            self.decoded[index] = [self.value(kind, pos + n * size) for n in range(count)]
        if self.decoded[index] is None:
            raise ValueError(f"Cyclic Havok cloth item reference {index}")
        return self.decoded[index]

    def value(self, index, pos):
        typ = self.types[index]
        name = typ.name
        if name in _SCALARS:
            return self._unpack(_SCALARS[name], pos)
        if name in ("hkArray", "T*", "hkRefPtr", "hkStringPtr"):
            ref = self._unpack("Q", pos)
            if name == "hkArray":
                return self.item(ref) if ref else []
            if ref and ref >= len(self.items):
                raise ValueError(f"Invalid Havok cloth item reference {ref}")
            if name == "hkStringPtr" and ref:
                kind, at, count = self.items[ref]
                raw = self.data[at:at + count]
                if self.types[kind].name != "char" or len(raw) != count or not raw.endswith(b"\0"):
                    raise ValueError("Invalid Havok cloth string")
                return raw[:-1].decode()
            if not ref:
                return None
            obj, = self.item(ref)
            return obj
        if name == "T[N]":
            child = typ.parameters["tT"]
            return [self.value(child, pos + n*self.sizes[child]) for n in range(typ.parameters["vN"])]
        if name == "hkEnum":
            return self.value(typ.parameters["tSTORAGE"], pos)
        if not typ.fields and typ.parent and not name.startswith("hcl"):
            return self.value(typ.parent, pos)
        fields = self.members(index)
        if not fields:
            raise ValueError(f"Unrecognized Havok cloth value {name}")
        return {"$type": name, **{key: self.value(child, pos + offset) for key, (offset, child) in fields.items()
                                  if key not in ("sizeAndFlags", "refCount")}}


def read_resource(raw):
    """Return the reflected container with its arrays, pointers, SIMD lanes and operation order resolved."""
    if len(raw) < 28 or struct.unpack_from("<I", raw)[0] != len(raw) - 4 or raw[8:12] != b"TAG0":
        raise ValueError("Invalid Havok cloth resource length or tag")
    if raw[16:28] != b"SDKV20240100":
        raise ValueError("Unsupported Havok cloth SDK revision")
    tag = _ClothTag(raw[4:])
    containers = list(tag.objects("hclClothContainer"))
    if len(containers) != 1:
        raise ValueError(f"Expected one Havok cloth container; found {len(containers)}")
    return tag.value(*containers[0])


def bone_outputs(cloth, operator):
    """Resolve each six-byte geometry triangle and 64-byte bone matrix in deformation order."""
    buffer = cloth["bufferDefinitions"][operator["inputBufferIdx"]]
    rig = cloth["transformSetDefinitions"][operator["outputTransformSetIdx"]]
    if buffer["type"] != 1:
        raise ValueError("The bone deformation operator does not reference a simulation buffer")
    cloth_data = cloth["simClothDatas"][buffer["subType"]]
    triangles = cloth_data["triangleIndices"]
    rest = operator["localBoneTransforms"]
    result = []
    for pair, matrix in zip(operator["triangleBonePairs"], rest, strict=True):
        bone, br = divmod(pair["boneOffset"], 64)
        triangle, tr = divmod(pair["triangleOffset"], 6)
        if br or tr or bone >= rig["numTransforms"] or triangle >= buffer["numTriangles"]:
            raise ValueError("Cloth triangle-to-bone output falls outside its buffer")
        indices = tuple(triangles[3 * triangle:3 * triangle + 3])
        if len(indices) != 3 or max(indices) >= len(cloth_data["particleDatas"]):
            raise ValueError("Cloth deformation triangle addresses a missing particle")
        result.append((bone, triangle, indices, matrix))
    return result


def bind_frames(cloth, operator, rest_pose):
    """Reconstruct the source bone matrices from the authored cloth pose and rest offsets."""
    positions = np.asarray(rest_pose["positions"])[:, :3]
    result = {}
    for bone, _, triangle, local in bone_outputs(cloth, operator):
        vertices = positions[list(triangle)]
        center = vertices.mean(axis=0)
        a, b = vertices[:2] - center
        basis = np.eye(4)
        basis[:3] = np.column_stack((a, b, np.cross(a, b), center))
        if bone in result or np.linalg.det(basis) <= 0:
            raise ValueError("Cloth bind frame references a repeated bone or a degenerate rest triangle")
        result[bone] = basis @ np.asarray(local).reshape(4, 4).T
    return result
