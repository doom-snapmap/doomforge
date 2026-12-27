"""Read the joint tree and reflected Havok objects in a v30 physicsRagdollResource."""

from dataclasses import dataclass, field
import struct


def _sections(raw):
    pos = 0
    while pos < len(raw):
        size, tag = struct.unpack_from(">I4s", raw, pos)
        size &= 0x3fffffff
        if size < 8 or pos + size > len(raw):
            raise ValueError("Invalid Havok section length")
        yield tag, raw[pos+8:pos+size]
        pos += size


def _ints(raw):
    at = 0
    while at < len(raw):
        b = raw[at]
        if b < 128:
            yield b
            at += 1
            continue
        if b < 192:
            size, mask = 2, 0x3fff
        elif b < 224:
            size, mask = 3, 0x1fffff
        elif b < 232:
            size, mask = 4, 0x7ffffff
        elif b < 240:
            size, mask = 5, 0x7ffffffff
        else:
            raise ValueError("Unsupported Havok packed integer")
        if at + size > len(raw):
            raise ValueError("Truncated Havok packed integer")
        yield int.from_bytes(raw[at:at+size], "big") & mask
        at += size


@dataclass
class Type:
    name: str
    parent: int = 0
    size: int = 0
    fields: dict = field(default_factory=dict)
    parameters: dict = field(default_factory=dict)


class TagFile:
    def __init__(self, raw):
        root = dict(_sections(raw))[b"TAG0"]
        sections = dict(_sections(root))
        if sections[b"SDKV"] != b"20240100":
            raise ValueError("Unsupported Havok SDK in Dark Ages physics resource")
        types = dict(_sections(sections[b"TYPE"]))
        names = types[b"TST1"].rstrip(b"\xff").decode().split("\0")
        fields = types[b"FST1"].rstrip(b"\xff").decode().split("\0")
        seq = _ints(types[b"TNA1"])
        self.types = [Type("")]
        for _ in range(1, next(seq)):
            name = names[next(seq)]
            self.types.append(Type(name, parameters={names[next(seq)]: next(seq) for _ in range(next(seq))}))
        seq = _ints(types[b"TBDY"])
        for index in seq:
            if not index:
                continue
            typ = self.types[index]
            typ.parent, flags = next(seq), next(seq)
            if flags & ~127:
                raise ValueError(f"Unsupported Havok reflection flags {flags:#x}")
            kind = next(seq) if flags & 1 else 0
            if flags & 2 and kind & 15 >= 6:
                next(seq)
            if flags & 4:
                next(seq)
            if flags & 8:
                typ.size = next(seq)
                next(seq)
            if flags & 16:
                next(seq)
            if flags & 32:
                for _ in range(next(seq)):
                    name, member_flags = next(seq), next(seq)
                    if member_flags & 0x80:
                        next(seq)
                    offset, child = next(seq), next(seq)
                    typ.fields[fields[name]] = offset, child
            if flags & 64:
                for _ in range(next(seq)):
                    next(seq)
                    next(seq)
        self.data = sections[b"DATA"]
        index = dict(_sections(sections[b"INDX"]))[b"ITEM"]
        self.items = [(tag & 0xffffff, pos, n) for tag, pos, n in struct.iter_unpack("<3I", index)]

    def members(self, index):
        typ = self.types[index]
        return (self.members(typ.parent) if typ.parent else {}) | typ.fields

    def field(self, idx, pos, *names):
        for name in names:
            offset, idx = self.members(idx)[name]
            pos += offset
        return idx, pos

    def objects(self, kind):
        for idx, pos, count in self.items:
            if self.types[idx].name == kind:
                for i in range(count):
                    yield idx, pos + self.types[idx].size*i

    def read(self, obj, fmt, *names):
        _, off = self.field(*obj, *names)
        return struct.unpack_from("<" + fmt, self.data, off)

    def string(self, obj, field):
        ref, = self.read(obj, "Q", field)
        if not ref:
            return ""
        kind, at, count = self.items[ref]
        value = self.data[at:at + count]
        if self.types[kind].name != "char" or len(value) != count or not value.endswith(b"\0"):
            raise ValueError(f"Invalid Havok string for {field}")
        return value[:-1].decode()


def read_resource(raw):
    """Return the body names/parents and each named body shape plus the constraint tagfile."""
    n, = struct.unpack_from("<I", raw, 8)
    files = []
    pos = 0
    while (offset := raw.find(b"TAG0", pos)) >= 0:
        start = offset - 4
        size = int.from_bytes(raw[start:offset], "big") & 0x3fffffff
        if size < 8 or start + size > len(raw) or raw[offset+8:offset+12] != b"SDKV":
            pos = offset + 4
            continue
        pos = start + size
        files.append((pos, TagFile(raw[start:pos])))
    if len(files) != n+1:
        raise ValueError(f"Expected {n} shape tagfiles and one constraint tagfile, found {len(files)}")
    at, constraints = files[-1]
    links, count = struct.unpack_from("<II", raw, at)
    if count != n or links != n-1:
        raise ValueError("Ragdoll body and constraint counts disagree")
    at += 8
    bodies = []
    for i in range(count):
        key, parent, length = struct.unpack_from("<IiI", raw, at)
        at += 12
        name = raw[at:at+length].decode()
        at += length
        if key != i or parent >= i or parent < -1 or not name.casefold().startswith("ragdoll_"):
            raise ValueError("Invalid ragdoll joint binding")
        bodies.append((name[8:].casefold(), parent, files[i][1]))
    if at != len(raw):
        raise ValueError("Trailing bytes in ragdoll body tree")
    return bodies, constraints
