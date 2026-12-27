"""Read the inline binary entityDef format used by The Dark Ages."""

from __future__ import annotations

from dataclasses import dataclass
from struct import Struct

from farmhash import Fingerprint64


_SIZE = Struct("<I")
_HASH = Struct("<Q")
_FIELD = Struct("<BQBI")
_INDEXED_FIELD = Struct("<BHBI")
_FLOAT = Struct("<f")
_EDIT = Fingerprint64(b"edit")
_MASK = (1 << 64) - 1


class EntityDefError(ValueError):
    """An entityDef record or requested field has an unexpected encoding."""


def decl_hash(asset_type: str, name: str) -> int:
    """Hash the exact, case-sensitive type and name used by a decl pointer."""
    high = Fingerprint64(name.encode("utf-8"))
    low = Fingerprint64(asset_type.encode("utf-8"))
    multiplier = 0x9DDFEA08EB382D69
    value = ((low ^ high) * multiplier) & _MASK
    value ^= value >> 47
    value = ((high ^ value) * multiplier) & _MASK
    value ^= value >> 44
    value = (value * multiplier) & _MASK
    value ^= value >> 41
    return (value * multiplier) & _MASK


class _Reader:
    def __init__(self, data: memoryview):
        self.data = data
        self.pos = 0

    def take(self, count: int) -> memoryview:
        end = self.pos + count
        if end > len(self.data):
            raise EntityDefError("truncated entityDef block")
        value = self.data[self.pos:end]
        self.pos = end
        return value

    def expect(self, tag: bytes) -> None:
        if self.take(len(tag)) != tag:
            raise EntityDefError("unexpected entityDef block marker")

    def sized(self) -> memoryview:
        size, = _SIZE.unpack(self.take(_SIZE.size))
        return self.take(size)

    def finish(self) -> None:
        if self.pos != len(self.data):
            raise EntityDefError("trailing bytes in entityDef block")


def _read_field(reader: _Reader) -> tuple[int, int, memoryview]:
    marker, field_hash, leaf, size = _FIELD.unpack(reader.take(_FIELD.size))
    if marker != 0 or leaf not in (0, 1):
        raise EntityDefError("invalid reflected struct member")
    return field_hash, leaf, reader.take(size)


def _edit_wrapper(reader: _Reader) -> memoryview:
    reader.expect(b"\x01\0\0\0\0")
    wrapper = _Reader(reader.sized())
    if not wrapper.data:
        return wrapper.data
    field_hash, leaf, contents = _read_field(wrapper)
    if field_hash != _EDIT or leaf:
        raise EntityDefError("expected an edit struct")
    wrapper.finish()
    return contents


def _members(reader):
    while reader.pos < len(reader.data):
        marker = reader.data[reader.pos]
        if marker == 0:
            key, leaf, value = _read_field(reader)
        elif marker == 1:
            _, key, leaf, size = _INDEXED_FIELD.unpack(reader.take(_INDEXED_FIELD.size))
            if leaf not in (0, 1):
                raise EntityDefError("invalid reflected array element")
            value = reader.take(size)
        else:
            raise EntityDefError("invalid reflected member tag")
        yield marker, key, leaf, value


def _field_at(contents, path, *, terminal_leaf=True):
    if not path:
        raise ValueError("a reflected field path is required")
    for depth, name in enumerate(path):
        indexed = isinstance(name, int)
        target = name if indexed else Fingerprint64(name.encode("utf-8"))
        reader = _Reader(contents)
        match = None
        for marker, field_hash, leaf, value in _members(reader):
            if marker == indexed and field_hash == target:
                if match is not None:
                    raise EntityDefError(f"duplicate reflected field {name!r}")
                match = leaf, value
        if match is None:
            return None
        leaf, contents = match
        if bool(leaf) != (depth == len(path) - 1 and terminal_leaf):
            raise EntityDefError(f"unexpected reflected field shape at {name!r}")
    return contents


def _scalar_at(contents: memoryview, path: tuple[str | int, ...], layout: Struct):
    value = _field_at(contents, path)
    if value is None:
        return None
    if len(value) != layout.size:
        raise EntityDefError(f"expected a {layout.size}-byte reflected scalar")
    return layout.unpack(value)[0]


def _string(value):
    reader = _Reader(value)
    string = reader.sized()
    if string:
        reader.expect(b"\0")
    reader.finish()
    return bytes(string).decode("utf-8")


@dataclass(frozen=True, slots=True)
class EntityDef:
    parent_hash: int
    original_edit_bytes: bytes
    _system: memoryview
    _edit: memoryview

    @property
    def original_edit(self) -> str:
        """The optional authoring copy exactly as stored alongside the runtime edit."""
        return self.original_edit_bytes.decode("utf-8")

    @property
    def entity_type_hash(self) -> int | None:
        """Explicit class identifier, absent when supplied by an ancestor."""
        return _scalar_at(self._system, ("entityType",), _SIZE)

    def runtime_reference_hash(self, *path: str) -> int | None:
        """Read a known decl-pointer field by struct path. Zero is an explicit clear."""
        return _scalar_at(self._edit, path, _HASH)

    def runtime_float(self, *path: str | int) -> float | None:
        """Read a reflected float, optionally within an indexed struct."""
        return _scalar_at(self._edit, path, _FLOAT)

    def runtime_string(self, *path: str) -> str | None:
        """Read a known idStr field by struct path. An absent member returns None."""
        value = _field_at(self._edit, path)
        if value is None:
            return None
        return _string(value)

    def runtime_string_list(self, *path):
        """Return the declared length and the explicitly overridden string slots."""
        contents = _field_at(self._edit, path, terminal_leaf=False)
        if contents is None:
            return None
        count, items = None, {}
        for marker, key, leaf, value in _members(_Reader(contents)):
            if not leaf:
                raise EntityDefError("expected a reflected string list")
            if marker == 0 and key == Fingerprint64(b"num") and len(value) == 2 and count is None:
                count = int.from_bytes(value, "little")
            elif marker == 1 and key not in items:
                items[key] = _string(value)
            else:
                raise EntityDefError("invalid reflected string-list member")
        return count, items


def decode_entity_def(payload: bytes) -> EntityDef:
    """Read one decompressed entityDef, keeping compiled and authored data distinct."""
    stream = _Reader(memoryview(payload))
    stream.expect(b"\0")
    body = _Reader(stream.sized())
    stream.finish()
    parent, = _HASH.unpack(body.take(_HASH.size))
    body.expect(b"\x01")
    _edit_wrapper(body)  # editorVars
    system = _edit_wrapper(body)
    body.expect(b"\0")
    wrapped = _Reader(body.sized())
    edit = _edit_wrapper(wrapped)
    wrapped.finish()
    body.expect(b"\0")
    original = bytes(body.sized())
    body.finish()
    return EntityDef(parent, original, system, edit)
