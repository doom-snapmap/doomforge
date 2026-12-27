"""Mono Wwise IMA ADPCM, the interface older Doomforge callers use.

There is one IMA coder in Doomforge, :mod:`doomforge.doom2016.sound.wwise_ima_multi`;
this module is its mono form (list in, list out, stdlib only) for the bank
builder, the calibration, the Inspector's packaged-audio reader and lane P6's
``make_bank.py`` (which loads this file from the codec folder as a package, so
the relative import below resolves there too).

The block layout is the one DOOM 2016's decoder reads (TY7, decompiled and
checked bit for bit against vgmstream): per 36-byte block a 4-byte header
(int16 predictor, u8 step index, u8 0) whose predictor IS the block's first
output sample, then 63 nibbles (low nibble first; the 64th is never read) with
delta ``((2m + 1) * step) >> 3``.  The encoder this module used to carry wrote
the running state into the header and coded 64 nibbles, so every block played
one sample late (candidate finding
doom-2016-wwise-ima-blocks-output-the-header-sample-then-63-nibbles-13954591).
"""

from __future__ import annotations

from mounts.sdk.doom2016.sound.wwise_ima_multi import CHANNEL_BLOCK, INDEX_TABLE, SAMPLES_PER_BLOCK, STEP_TABLE, decode_channel_block, encode_channel, wem_container

MONO_BLOCK_ALIGN = CHANNEL_BLOCK                 # 0x24: 36 bytes per block
SAMPLES_PER_FRAME = SAMPLES_PER_BLOCK            # 64 samples per block


def _int16(values) -> list[int]:
    return [-32768 if v < -32768 else 32767 if v > 32767 else int(v) for v in values]


def encode_ima_mono(pcm) -> bytes:
    """int16 samples -> the mono Wwise IMA data payload (36-byte blocks)."""
    return encode_channel(_int16(pcm))


def build_wem_mono(pcm, sample_rate: int = 48000) -> bytes:
    """int16 mono samples -> a complete .wem shaped as DOOM 2016 ships one
    (fmt extension ``00 00 04 00 00 00``: front centre)."""
    return wem_container(encode_ima_mono(pcm), 1, sample_rate)


def num_frames(n_samples: int) -> int:
    return (n_samples + SAMPLES_PER_FRAME - 1) // SAMPLES_PER_FRAME


def decode_ima_mono(adpcm: bytes) -> list[int]:
    """The mono data payload -> int16 samples, as the game decodes it (64 per
    whole block; a trailing partial block is ignored)."""
    out: list[int] = []
    for base in range(0, len(adpcm) - len(adpcm) % MONO_BLOCK_ALIGN, MONO_BLOCK_ALIGN):
        out.extend(decode_channel_block(adpcm[base:base + MONO_BLOCK_ALIGN]))
    return out


__all__ = [
    "INDEX_TABLE",
    "MONO_BLOCK_ALIGN",
    "SAMPLES_PER_FRAME",
    "STEP_TABLE",
    "build_wem_mono",
    "decode_ima_mono",
    "encode_ima_mono",
    "num_frames",
]
