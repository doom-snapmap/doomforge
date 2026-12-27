from struct import pack

import pytest
from farmhash import Fingerprint64

from mounts.doom_dark_ages.darkages.read.decls import EntityDefError, decl_hash, decode_entity_def


def sized(data):
    return pack("<I", len(data)) + data


def field(name, body, *, leaf=True):
    return pack("<BQB", 0, Fingerprint64(name.encode()), leaf) + sized(body)


def wrapper(body):
    root = field("edit", body, leaf=False) if body else b""
    return b"\x01\0\0\0\0" + sized(root)


def entity(fields=b"", *, system=b"", original=b"", parent=0):
    body = (
        pack("<QB", parent, 1) + wrapper(b"") + wrapper(system)
        + b"\0" + sized(wrapper(fields)) + b"\0" + sized(original)
    )
    return b"\0" + sized(body)


def test_binary_runtime_and_original_are_independent():
    nested = field("name", sized(b"runtime") + b"\0") + field("other", pack("<Q", 17))
    compiled = field("part", nested, leaf=False)
    authored = b'edit = { part = { name = "earlier"; } }'
    decoded = decode_entity_def(entity(compiled, original=authored, parent=5,
                                       system=field("entityType", pack("<I", 42))))
    assert decoded.parent_hash == 5
    assert decoded.entity_type_hash == 42
    assert decoded.runtime_string("part", "name") == "runtime"
    assert decoded.runtime_reference_hash("part", "other") == 17
    assert decoded.original_edit == authored.decode()


def test_absent_members_and_explicit_clears():
    fields = field("label", sized(b"")) + field("target", pack("<Q", 0))
    decoded = decode_entity_def(entity(fields))
    assert decoded.parent_hash == 0
    assert decoded.entity_type_hash is None
    assert decoded.runtime_string("label") == ""
    assert decoded.runtime_string("omitted") is None
    assert decoded.runtime_reference_hash("target") == 0
    assert decoded.runtime_reference_hash("parentOnly", "target") is None


def test_name_hash_matches_the_retail_typed_pointer():
    assert decl_hash("entityDef", "ai/default_superheavy") == 0x0EE57375846BEAD7
    assert decl_hash("entitydef", "ai/default_superheavy") != 0x0EE57375846BEAD7


def test_runtime_string_list_keeps_sparse_slots_and_explicit_empty_list():
    item = pack("<BHB", 1, 3, 1) + sized(sized(b"head") + b"\0")
    length = field("num", pack("<H", 5))
    def read(body):
        return decode_entity_def(entity(field("joints", body, leaf=False))).runtime_string_list("joints")

    assert read(item + length) == (5, {3: "head"})
    assert read(item) == (None, {3: "head"})
    assert read(field("num", pack("<H", 0))) == (0, {})
    for malformed in (item + item, length + length, field("num", pack("<I", 5))):
        with pytest.raises(EntityDefError):
            read(malformed)


def test_sparse_compiled_component_uses_the_stored_index():
    def component(index, key, value):
        body = field(key, pack("<f", value))
        return pack("<BHB", 1, index, 0) + sized(body)

    rows = component(3, "starting", 75) + component(0, "max", 80)
    actor = decode_entity_def(entity(field("components", rows, leaf=False)))
    assert actor.runtime_float("components", 0, "max") == 80
    assert actor.runtime_float("components", 3, "starting") == 75
    assert actor.runtime_float("components", 0, "starting") is None
    assert actor.runtime_float("components", 1, "max") is None
    for invalid in (rows + component(0, "max", 100), rows[:-1], b"\x02" + rows[1:]):
        actor = decode_entity_def(entity(field("components", invalid, leaf=False)))
        with pytest.raises(EntityDefError):
            actor.runtime_float("components", 0, "max")


@pytest.mark.parametrize("bad", [entity()[:-1], entity() + b"\0", b"not a decl",
                                 entity().replace(b"\x01\0\0\0\0", b"\x02\0\0\0\0", 1)])
def test_rejects_invalid_container(bad):
    with pytest.raises(EntityDefError):
        decode_entity_def(bad)


def test_rejects_invalid_member_and_leaf_encodings():
    for body in (sized(b"bad") + b"x", sized(b"ok") + b"\0x", pack("<I", 10)):
        with pytest.raises(EntityDefError):
            decode_entity_def(entity(field("name", body))).runtime_string("name")
    with pytest.raises(EntityDefError):
        decode_entity_def(entity(field("name", b"x"))).runtime_reference_hash("name")
    with pytest.raises(EntityDefError):
        decode_entity_def(entity(field("x", sized(b"")) * 2)).runtime_string("x")
