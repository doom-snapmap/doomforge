import struct

import numpy as np
import pytest

from mounts.doom_eternal.eternal.rules import sound
from mounts.sdk.core.checkout import local_input
from mounts.sdk.doom2016.sound.export_helper import find_vgmstream


def snd_record(source, data):
    return bytes(16) + struct.pack("<IIII", source, len(data), 32, len(data)) + data


def test_voice_uses_its_own_patch_series(tmp_path):
    for name in ("sfx", "vo_Test(US)", "vo_Test(US)_patch_2", "vo_Test(US)_patch_11", "vo_Test(FR)_patch_12"):
        (tmp_path / (name + ".snd")).write_bytes(name.encode())
    assert [v for _, v in sound.snd_containers(tmp_path, "vo_Test(US)")] == [
        b"vo_Test(US)_patch_11", b"vo_Test(US)_patch_2", b"vo_Test(US)"]
    assert [v for _, v in sound.snd_containers(tmp_path)] == [b"sfx"]
    with pytest.raises(ValueError, match="media stem"):
        sound.snd_containers(tmp_path, "../vo_Test(US)")


def test_source_plugin_selects_its_framing_in_patch_order_with_a_warm_index():
    wem = sound.ima.build_wem(np.arange(256, dtype=np.int16).reshape(-1, 1))
    old = sound.ima.build_wem(np.zeros((256, 1), dtype=np.int16))
    containers = [("patch", snd_record(47, wem)), ("base", snd_record(47, old))]
    index = {}
    assert sound.resolve_media(containers, 47, index, framing="riff_wem")[:2] == ("patch", wem)
    assert sound.resolve_media(containers, 47, index, framing="riff_wem")[:2] == ("patch", wem)
    with pytest.raises(LookupError):
        sound.resolve_media(containers, 47, index, framing="ogg_opus")
    ogg = b"OggS" + bytes(16)
    assert sound.resolve_media([("opus", snd_record(47, ogg))], 47, index)[:2] == ("opus", ogg)


def test_wem_decoder_preserves_sample_rate_stereo_and_duration():
    if not (find_vgmstream() or local_input("tools/sound/bin/vgmstream-cli.exe").is_file()):
        pytest.skip("vgmstream-cli is required for the Wwise source decoder")
    pcm = np.zeros((1024, 2), dtype=np.int16)
    pcm[256:768, 1] = 12000
    decoded, rate = sound.decode_wem(sound.ima.build_wem(pcm, 32000))
    assert rate == 32000 and decoded.shape == pcm.shape
    assert not np.any(decoded[:, 0]) and np.max(decoded[:, 1]) > 0.3


def test_warm_base_entry_follows_a_new_patch_and_a_moved_record():
    old, new = b"OggSold!", b"OggSnew!"
    base = ("base", snd_record(47,old))
    index = {}
    assert sound.resolve_media([base],47,index)[:2] == ("base",old)
    patched = [("patch",snd_record(47,new)),base]
    assert sound.resolve_media(patched,47,index) == sound.resolve_media(patched,47) == ("patch",new,len(new))
    # ID 48 takes ID 47's old offset. Both bodies have valid Ogg framing.
    moved = bytes(16) + struct.pack("<4I",48,len(old),64,len(old))
    moved += bytes(16) + struct.pack("<4I",47,len(new),64+len(old),len(new)) + old + new
    changed = [("patch",moved),base]
    assert sound.resolve_media(changed,47,index) == sound.resolve_media(changed,47)
    index["47"][:5] = ["patch",64,len(old),len(old),0]
    assert sound.resolve_media(changed,47,index)[:2] == ("patch",new)
