"""Doomforge's one Wwise IMA coder (``wwise_ima_multi``) and its mono
interface (``wwise_ima``): the block layout DOOM 2016's decoder reads (the
header predictor is the block's first sample, then 63 nibbles), so no block
plays a sample late."""

from __future__ import annotations

import math
import struct

import numpy as np

from mounts.sdk.doom2016.sound import wwise_ima as mono
from mounts.sdk.doom2016.sound import wwise_ima_multi as ima


def _sine(n: int, rate: int = 48000, freq: float = 440.0, amp: float = 0.5) -> list[int]:
    return [int(amp * 32767 * math.sin(2 * math.pi * freq * i / rate)) for i in range(n)]


def test_the_mono_interface_is_the_one_coder():
    pcm = _sine(1000)
    assert mono.encode_ima_mono(pcm) == ima.encode(np.array(pcm, dtype=np.int16).reshape(-1, 1))
    assert mono.build_wem_mono(pcm, 48000) == ima.build_wem(np.array(pcm, dtype=np.int16).reshape(-1, 1), 48000)
    assert mono.STEP_TABLE is ima.STEP_TABLE and mono.INDEX_TABLE is ima.INDEX_TABLE
    assert (mono.MONO_BLOCK_ALIGN, mono.SAMPLES_PER_FRAME) == (0x24, 64)


def test_every_block_starts_on_its_own_first_sample():
    pcm = _sine(64 * 5)
    adpcm = mono.encode_ima_mono(pcm)
    assert len(adpcm) == 5 * 36
    for block in range(5):
        predictor = struct.unpack_from("<h", adpcm, block * 36)[0]
        assert predictor == pcm[block * 64]
        assert adpcm[block * 36 + 3] == 0
    decoded = mono.decode_ima_mono(adpcm)
    assert len(decoded) == len(pcm)
    assert all(decoded[64 * b] == pcm[64 * b] for b in range(5))


def test_the_decoded_signal_is_aligned_not_one_sample_late():
    pcm = _sine(64 * 40, freq=3000.0)
    decoded = mono.decode_ima_mono(mono.encode_ima_mono(pcm))

    def err(lag: int) -> float:
        return sum((decoded[i + lag] - pcm[i]) ** 2 for i in range(len(pcm) - 2))

    assert err(0) * 20 < err(1)


def test_round_trip_quality_and_the_shipped_mono_container():
    pcm = _sine(48000)
    wem = mono.build_wem_mono(pcm, 48000)
    info = ima.parse_wem(wem)
    assert (info["codec"], info["channels"], info["rate"], info["align"], info["bits"]) == (2, 1, 48000, 0x24, 4)
    assert info["avg"] == 48000 * 36 // 64
    assert info["fmt"][16:] == bytes.fromhex("0600" "000004000000")   # extension size 6, front centre
    assert wem.index(b"data") % 16 == 8      # the data payload is 16-aligned
    decoded = mono.decode_ima_mono(info["data"])
    n = len(pcm)
    err = sum((pcm[i] - decoded[i]) ** 2 for i in range(n)) / n
    sig = sum(v * v for v in pcm) / n
    assert 10 * math.log10(sig / err) > 30


def test_channels_are_whole_blocks_in_turn():
    rate = 48000
    left = np.array(_sine(200, rate, 440.0), dtype=np.int16)
    right = np.array(_sine(200, rate, 660.0, 0.3), dtype=np.int16)
    pcm = np.stack([left, right], axis=1)
    payload = ima.encode(pcm)
    assert len(payload) == 4 * 2 * 36           # 4 blocks per channel, interleaved by block
    assert struct.unpack_from("<h", payload, 0)[0] == left[0]
    assert struct.unpack_from("<h", payload, 36)[0] == right[0]
    back = ima.decode(payload, 2, 200)
    assert back.shape == (200, 2)
    assert back[0, 0] == left[0] and back[0, 1] == right[0]
    wem = ima.build_wem(pcm, rate)
    assert ima.parse_wem(wem)["align"] == 72


def test_out_of_range_input_is_clamped_not_wrapped():
    adpcm = mono.encode_ima_mono([40000, -40000] * 32)
    assert struct.unpack_from("<h", adpcm, 0)[0] == 32767
