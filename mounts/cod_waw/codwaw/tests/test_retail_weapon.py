import struct
import zlib
from types import SimpleNamespace

import pytest

from mounts.cod_waw.codwaw.read.fastfile import parse_fastfile, read_fastfile, unlinker
from mounts.cod_waw.codwaw.read.weapon import parse_weaponfile
from mounts.cod_waw.codwaw.source import SOURCE
from mounts.sdk.core.sources import SourceError, source


def make_zone(strings, assets, payload=b"XYZ"):
    pointers = b"".join(struct.pack("<I", 0 if s is None else 0xFFFFFFFF) for s in strings)
    names = b"".join(s.encode() + b"\0" for s in strings if s is not None)
    rows = b"".join(struct.pack("<II", *a) for a in assets)
    directory = struct.pack("<4I", len(strings), 0xFFFFFFFF if strings else 0,
                            len(assets), 0xFFFFFFFF if assets else 0)
    body = directory + pointers + names + rows + payload
    header = struct.pack("<9I", len(body), 150, 0, 1, 2, 3, 4, 5, 6)
    return b"IWffu100" + struct.pack("<I", 387) + zlib.compress(header + body)


def test_zone_reads_inline_and_null_script_strings_and_ordered_table():
    data = make_zone([None, "long_name", "x"], [(24, 0xFFFFFFFF), (4, 0xFFFFFFFF)])
    ff = parse_fastfile(data + bytes(11))
    assert ff.block_sizes == tuple(range(7))
    assert ff.external_size == 150
    assert ff.script_strings == (None, "long_name", "x")
    assert ff.assets == ((24, 0xFFFFFFFF), (4, 0xFFFFFFFF))
    assert ff.payload[ff.asset_data_offset:] == b"XYZ"


def test_zone_rejects_bad_version_length_or_stream():
    valid = make_zone([], [])
    for blob in (valid[:6], valid[:8] + bytes(4) + valid[12:], valid[:-2], valid + b"bad"):
        with pytest.raises(ValueError):
            parse_fastfile(blob)
    body = bytearray(zlib.decompress(valid[12:]))
    struct.pack_into("<I", body, 0, 34)
    with pytest.raises(ValueError, match="declares"):
        parse_fastfile(valid[:12] + zlib.compress(body))


def test_zone_handles_count_overrun_and_missing_string():
    data = make_zone(["foo"], [(4, 0xFFFFFFFF)])
    body = bytearray(zlib.decompress(data[12:]))
    struct.pack_into("<I", body, 36, 0xFFFFFFFF)
    with pytest.raises(ValueError, match="arrays"):
        parse_fastfile(data[:12] + zlib.compress(body))
    data = make_zone(["foo"], [])
    body = zlib.decompress(data[12:]).replace(b"foo\0", b"foox")
    with pytest.raises(ValueError, match="Unterminated"):
        parse_fastfile(data[:12] + zlib.compress(body))


def test_weaponfile_preserves_blank_fields_and_multiline_aliases():
    raw = b"WEAPONFILE\\fireTime\\0.048\\clipSize\\71\\notetrackSoundMap\\out eject\nin insert\\empty\\"
    weapon = parse_weaponfile("example", raw)
    assert weapon.text().encode() == raw and weapon.fields["empty"] == ""
    assert weapon.milliseconds("fireTime") == 48 and weapon.integer("clipSize") == 71
    assert weapon.number("fireTime") == 0.048
    assert weapon.notetrack_sounds() == {"out": "eject", "in": "insert"}


@pytest.mark.parametrize("raw", [b"", b"WEAPONFILE\\bad", b"WEAPONFILE\\x\\a\\x\\b",
                                 b"OTHER\\a\\b", b"WEAPONFILE\\\\b"])
def test_weaponfile_rejects_malformed_pairs(raw):
    with pytest.raises(ValueError):
        parse_weaponfile("example", raw)


def test_weapon_conversion_rejects_sub_millisecond_and_conflicting_note():
    weapon = parse_weaponfile("example", b"WEAPONFILE\\t\\.0001\\notetrackSoundMap\\a b\na c")
    with pytest.raises(ValueError, match="milliseconds"):
        weapon.milliseconds("t")
    with pytest.raises(ValueError, match="notetrackSoundMap"):
        weapon.notetrack_sounds()


@pytest.mark.parametrize("override, expected", [(b"0", 1900), (b"2.45", 2450)])
def test_empty_reload_add_uses_authored_override_or_normal_transfer(override, expected):
    weapon = parse_weaponfile("example", b"WEAPONFILE\\reloadAddTime\\1.9\\reloadEmptyAddTime\\" + override)
    assert weapon.reload_add_ms(empty=False) == 1900
    assert weapon.reload_add_ms(empty=True) == expected


def test_mounted_weapon_definition_uses_last_zone_with_a_body(tmp_path, monkeypatch):
    from mounts.cod_waw.codwaw import source as module
    install = tmp_path / "game"
    zones = install / "zone/english"
    zones.mkdir(parents=True)
    (install / "main").mkdir()
    for name in ("common", "example", "example_patch"):
        (zones / (name + ".ff")).touch()
    monkeypatch.setenv("COD_WAW_INSTALL", str(install))
    pkg = SimpleNamespace(name="Example", source={"zone": "example", "weapon": "sample", "variants": ["other"],
                                                 "load": ["common"], "patches": ["example_patch"]})
    def decode(_install, mount, _identities):
        entries = {"common": {"sample": b"1", "other": b"2"}, "example": {"sample": b"3"},
                   "example_patch": {"other": b"4"}}
        return {n: b"WEAPONFILE\\clipSize\\" + v for n, v in entries[mount[-1].stem].items()}
    monkeypatch.setattr(module, "_zone_weapons", decode)
    assert {n: w.integer("clipSize") for n, w in SOURCE.weapons(pkg).items()} == {"sample": 3, "other": 4}
    pkg.source["variants"] = ["missing"]
    with pytest.raises(SourceError, match="missing"):
        SOURCE.weapons(pkg)
    pkg.source["zone"] = "../elsewhere"
    with pytest.raises(SourceError):
        SOURCE.zones(pkg)


def test_retail_der_riese_archive_and_definitions():
    try:
        install = SOURCE.locate()
        unlinker()
    except SourceError as exc:
        pytest.skip(str(exc))
    folder = install / "zone/english"
    if not (folder / "nazi_zombie_factory.ff").is_file():
        pytest.skip("Retail Der Riese FastFile is not installed")
    assert source("codwaw") is SOURCE
    for name, counts in {"common": (369, 7011), "nazi_zombie_factory": (736, 3277),
                         "nazi_zombie_factory_patch": (1, 60)}.items():
        zone = read_fastfile(folder / (name + ".ff"))
        assert (len(zone.script_strings), len(zone.assets)) == counts
    pkg = SimpleNamespace(name="Der Riese", source={"zone": "nazi_zombie_factory", "load": ["common"],
                         "patches": ["nazi_zombie_factory_patch"], "weapon": "zombie_ppsh",
                         "variants": ["zombie_ppsh_upgraded"]})
    weapons = SOURCE.weapons(pkg)
    for (name, weapon), clip, reserve, damage, interval in zip(weapons.items(), [71, 115], [355, 700],
                                                                [100, 150], [48, 38]):
        assert len(weapon.fields) == 562
        assert (weapon.integer("clipSize"), weapon.integer("maxAmmo"), weapon.integer("startAmmo"),
                weapon.integer("damage")) == (clip, reserve, reserve, damage)
        assert weapon.milliseconds("fireTime") == interval
        assert weapon.milliseconds("reloadTime") == 2100 and weapon.milliseconds("reloadEmptyTime") == 2800
        assert weapon.milliseconds("reloadAddTime") == 1900
        assert weapon.reload_add_ms(empty=True) == 1900
        assert weapon.integer("adsZoomFov") == 55 and weapon.notetrack_sounds()["gr_ppsh_mag_in_plr"]
        assert SOURCE.read_decl("nazi_zombie_factory/weapon/" + name) == weapon.text()
