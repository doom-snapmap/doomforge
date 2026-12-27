"""Repartitioning may add a packed key. An altered key must still fail."""

from types import SimpleNamespace

from mounts.sdk.doom2016.anim.anim_tracks import quant3
from mounts.doom_eternal.eternal.rules.model import convert


def test_only_new_keys_get_one_packing_step(monkeypatch):
    source = (0.1, 0.2, 0.3, 0.86 ** 0.5)
    packed = convert.dequant3(*quant3(source))[0]
    maps = dict(constR=[], constT=[], animR=[1], animT=[], constS=[], animS=[])
    header = dict(numFrames=1, frameRate=30, numFrameSets=1)
    src = SimpleNamespace(maps=maps, h=header, keys=set(), value=source)
    dst = SimpleNamespace(maps=maps, h=header, keys={(0, 1)}, value=packed)
    blob = bytes(160)
    monkeypatch.setattr(convert, "_parse_eternal_normalized_bytes", lambda _: {"blob": blob})
    monkeypatch.setattr(convert.R1, "parse_container", lambda _: {"blob": blob})
    monkeypatch.setattr(convert.R1, "decompose_blob", lambda data, _: data)
    monkeypatch.setattr(convert.R1, "recompose_blob", lambda data, _: data)
    monkeypatch.setattr(convert, "_blob_view", lambda data, endian: src if endian == "<" else dst)
    monkeypatch.setattr(convert, "_rotation_keys", lambda anim: anim.keys)
    monkeypatch.setattr(convert, "decode_frame", lambda anim, *_: ({1: anim.value}, {}))

    def verify():
        return convert.verify_clip(b"", b"", None, True)

    first = verify()
    assert first["max_rotation_error_deg"] > 0.001
    assert first["max_rotation_residual_deg"] < 0.001
    src.keys.add((0, 1))
    assert verify()["max_rotation_residual_deg"] == first["max_rotation_error_deg"]
    src.keys.clear()
    dst.value = (0, 0, 0, 1)
    assert verify()["max_rotation_residual_deg"] > 1
