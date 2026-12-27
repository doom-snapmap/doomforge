"""Validate the weapon bank as a consumer of author files and embedded HIRC objects."""

from io import BytesIO
from pathlib import Path
import struct
from zipfile import ZipFile

import numpy as np
import pytest
import soundfile

from mounts.sdk.core.sources import SourceError
from mounts.doom3.doom3.read import Mount, weapon
from mounts.doom3.doom3.sound import verify_sounds, write_sounds
from mounts.sdk.doom2016.modfolder.authoring import engine_name, engine_request
from mounts.sdk.doom2016.sound import bank_check, hirc_v113 as h, wwise_ima_multi as ima
from mounts.sdk.doom2016.units import metres_to_units


def _sample(channels=1, fmt="WAV"):
    data = BytesIO()
    click = np.zeros((128, channels), dtype=np.int16)
    click[0] = 1024
    soundfile.write(data, click, 22050, format=fmt)
    return data.getvalue()


def _float(bits):
    return struct.unpack("<f", struct.pack("<I", bits))[0]


def test_shader_to_locality_branches_and_media(tmp_path):
    (tmp_path / "base").mkdir()
    with ZipFile(tmp_path / "base/pak000.pk4", "w") as pak:
        pak.writestr("sound/test.sndshd", """
        // click { sound/missing.wav }
        Click {
            minDistance 5 maxDistance 25 volume -6 no_dups
            sound/TAP.wav
            sound/echo.wav
            /* sound/gone.wav */
        }
        motor { private looping sound/tap.wav }
        """)
        pak.writestr("sound/tap.wav", _sample())
        pak.writestr("sound/echo.ogg", _sample(2, "OGG"))
    with Mount(tmp_path) as mount:
        refs, receipt = write_sounds(mount, {"click", "CLICK", "motor"}, tmp_path, "test1234")
        assert receipt["residuals"] == []
        assert refs["click"] == refs["CLICK"] == "sounds/d3_click"
        raw = (tmp_path / receipt["bank"]).read_bytes()
        write_sounds(mount, {"click", "motor"}, tmp_path, "test1234")
        assert (tmp_path / receipt["bank"]).read_bytes() == raw

    assert verify_sounds(tmp_path, receipt, "test1234") == []
    assert verify_sounds(tmp_path, receipt, "othersalt")
    bank = bank_check.parse_bank(raw)
    stem = Path(engine_request("test1234", receipt["bank"])).stem
    assert bank["bkhd"][:2] == (113, h.fnv1_32(stem))
    assert len(bank["media"]) == 2
    assert {bank_check.wem_info(b)["channels"] for b in bank["media"].values()} == {1, 2}
    assert engine_name("test1234", refs["CLICK"]) == "mods/test1234/d3_click_test1234"
    graph = bank["objs"]
    typed = {o.object_id: o for kind, o, _ in h.parse_hirc(dict(h.walk_bank(raw))[b"HIRC"])
             if kind != h.T_SWITCH_CONTAINER}

    def branches(name):
        eid = h.fnv1_32("play_d3_" + name)
        action, = graph[eid]["actions"]
        assert graph[action]["bank"] == bank["bkhd"][1]
        switch = graph[graph[action]["target"]]
        assert switch["group"] == h.fnv1_32("locality")
        return (switch["switch"][h.fnv1_32(kind)] for kind in ("first_person", "third_person"))

    (local,), (world,) = branches("click")
    assert typed[local].avoid_repeat_count == 1
    assert len(graph[local]["playlist"]) == len(graph[world]["playlist"]) == 2
    own, other = (graph[node]["children"][0] for node in (local, world))
    assert graph[own]["source"] == graph[other]["source"]
    assert not graph[own]["att"]
    assert _float(typed[own].node.properties[0].raw_value) == pytest.approx(20 * np.log10(0.4))
    points = typed[graph[other]["att"]].curves[0].points
    assert _float(points[1].raw_from) == pytest.approx(metres_to_units(5))
    assert _float(points[1].raw_to) == 0
    assert _float(points[-1].raw_from) == pytest.approx(metres_to_units(25))
    assert _float(points[-1].raw_to) == -1
    (motor,), remote = branches("motor")
    assert remote == []
    assert h.Property(h.PROP_LOOP_COUNT, 0) in typed[motor].node.properties
    altered = bytearray(raw)
    altered[raw.index(b"RIFF") + 78] ^= 1
    (tmp_path / receipt["bank"]).write_bytes(altered)
    assert any("differs" in line for line in verify_sounds(tmp_path, receipt, "test1234"))
    (tmp_path / "sounds/d3_motor.decl").unlink()
    assert any("motor" in line for line in verify_sounds(tmp_path, receipt, "test1234"))


def test_unresolved_cues_have_no_dangling_decls(tmp_path):
    (tmp_path / "base").mkdir()
    with ZipFile(tmp_path / "base/pak000.pk4", "w") as pak:
        pak.writestr("sound/empty.sndshd", "missing { sound/nothing.wav }")
    with Mount(tmp_path) as mount:
        refs, receipt = write_sounds(mount, {"missing", "other"}, tmp_path, "test1234")
    assert refs == {}
    assert not (tmp_path / "sounds").exists()
    assert any("nothing.wav" in s for s in receipt["residuals"])
    assert any("other" in s for s in receipt["residuals"])


@pytest.mark.mounted
@pytest.mark.slow
def test_mounted_weapon_events_reach_their_recordings(tmp_path):
    from mounts.doom3.doom3.source import SOURCE

    try:
        install = SOURCE.locate()
    except SourceError as exc:
        pytest.skip(str(exc))
    with Mount(install) as mount:
        weapons = [weapon(mount, Path(path).stem) for path in mount.names
                   if path.startswith("def/weapon_") and path.endswith(".def") and path != "def/weapon_pda.def"]
        assert len(weapons) == 12
        requested = set().union(*(w.sound_names() for w in weapons))
        refs, report = write_sounds(mount, requested, tmp_path, "test1234")
    assert refs.keys() == requested and not report["residuals"]
    assert len(report["events"]["player_pistol_fire"]["samples"]) == 4
    assert len(report["events"]["player_machinegun_fire"]["samples"]) == 5
    assert report["events"]["player_chainsaw_attack"]["looping"]
    bank = bank_check.parse_bank((tmp_path / report["bank"]).read_bytes())
    assert verify_sounds(tmp_path, report, "test1234") == []
    for sample in report["samples"].values():
        media = ima.parse_wem(bank["media"][sample["id"]])
        decoded = ima.decode(media["data"], media["channels"], sample["frames"])
        assert decoded.shape == (sample["frames"], sample["channels"])
        assert decoded.any()
