"""DOOM 2016 effect-image encoders: BC5 planes decoded, BC1 and BC3 blocks encoded (vectorised range fit), tiled and cooked into ordinary bimages (split from the Eternal effect-image rules, DFC; moved verbatim)."""

from __future__ import annotations

import numpy as np
from mounts.sdk.doom2016.image import bimage as B


# ------------------------------------------------------------------ BC4/BC5 decode
def _bc4_decode(blocks: np.ndarray) -> np.ndarray:
    """(n, 8) uint8 BC4 blocks -> (n, 16) uint8 values."""

    a0 = blocks[:, 0].astype(np.int32)
    a1 = blocks[:, 1].astype(np.int32)
    pal = np.zeros((blocks.shape[0], 8), np.int32)
    pal[:, 0], pal[:, 1] = a0, a1
    big = a0 > a1
    for i in range(1, 7):
        pal[:, i + 1] = np.where(big, ((7 - i) * a0 + i * a1) // 7, pal[:, i + 1])
    for i in range(1, 5):
        pal[:, i + 1] = np.where(~big, ((5 - i) * a0 + i * a1) // 5, pal[:, i + 1])
    pal[:, 6] = np.where(~big, 0, pal[:, 6])
    pal[:, 7] = np.where(~big, 255, pal[:, 7])
    bits = np.zeros(blocks.shape[0], np.uint64)
    for k in range(6):
        bits |= blocks[:, 2 + k].astype(np.uint64) << np.uint64(8 * k)
    idx = np.stack([((bits >> np.uint64(3 * j)) & np.uint64(7)).astype(np.int64) for j in range(16)], axis=1)
    return np.take_along_axis(pal, idx, axis=1).astype(np.uint8)


def bc5_planes(data: bytes, w: int, h: int) -> tuple[np.ndarray, np.ndarray]:
    bw, bh = max(1, (w + 3) // 4), max(1, (h + 3) // 4)
    arr = np.frombuffer(data, np.uint8)[: bw * bh * 16].reshape(-1, 16)
    r = _bc4_decode(arr[:, :8]).reshape(bh, bw, 4, 4).transpose(0, 2, 1, 3).reshape(bh * 4, bw * 4)
    g = _bc4_decode(arr[:, 8:]).reshape(bh, bw, 4, 4).transpose(0, 2, 1, 3).reshape(bh * 4, bw * 4)
    return r[:h, :w], g[:h, :w]


# ------------------------------------------------------------------ BC1/BC3 encode
def _to_blocks(img: np.ndarray) -> np.ndarray:
    """(h, w, c) -> (n, 16, c), padding by edge repeat."""

    h, w, c = img.shape
    ph, pw = (-h) % 4, (-w) % 4
    if ph or pw:
        img = np.pad(img, ((0, ph), (0, pw), (0, 0)), mode="edge")
    H, W = img.shape[:2]
    return img.reshape(H // 4, 4, W // 4, 4, c).transpose(0, 2, 1, 3, 4).reshape(-1, 16, c)


def _bc1_encode(rgb: np.ndarray) -> np.ndarray:
    """(n, 16, 3) uint8 -> (n, 8) uint8, four-colour mode, endpoints on the
    principal axis extremes, quantised to 565."""

    x = rgb.astype(np.float32)
    mean = x.mean(axis=1, keepdims=True)
    d = x - mean
    cov = np.einsum("nki,nkj->nij", d, d)
    axis = np.ones((x.shape[0], 3), np.float32)
    for _ in range(6):
        axis = np.einsum("nij,nj->ni", cov, axis)
        norm = np.linalg.norm(axis, axis=1, keepdims=True)
        axis = np.where(norm > 1e-6, axis / np.maximum(norm, 1e-6), np.array([0.577, 0.577, 0.577], np.float32))
    t = np.einsum("nki,ni->nk", d, axis)
    lo = mean[:, 0] + axis * t.min(axis=1, keepdims=True)
    hi = mean[:, 0] + axis * t.max(axis=1, keepdims=True)

    def q565(c):
        c = np.clip(np.rint(c), 0, 255).astype(np.int32)
        return ((c[:, 0] * 31 + 127) // 255 << 11) | ((c[:, 1] * 63 + 127) // 255 << 5) | ((c[:, 2] * 31 + 127) // 255)

    def unq(v):
        r, g, b = (v >> 11) & 31, (v >> 5) & 63, v & 31
        return np.stack([(r << 3) | (r >> 2), (g << 2) | (g >> 4), (b << 3) | (b >> 2)], axis=1).astype(np.float32)

    c0, c1 = q565(hi), q565(lo)
    swap = c0 < c1
    c0, c1 = np.where(swap, c1, c0), np.where(swap, c0, c1)
    p0, p1 = unq(c0), unq(c1)
    pal = np.stack([p0, p1, (2 * p0 + p1) / 3, (p0 + 2 * p1) / 3], axis=1)        # (n, 4, 3)
    dist = ((x[:, :, None, :] - pal[:, None, :, :]) ** 2).sum(axis=3)            # (n, 16, 4)
    idx = dist.argmin(axis=2).astype(np.uint32)
    equal = c0 == c1
    idx[equal] = 0
    bits = np.zeros(x.shape[0], np.uint32)
    for j in range(16):
        bits |= idx[:, j] << np.uint32(2 * j)
    out = np.zeros((x.shape[0], 8), np.uint8)
    out[:, 0], out[:, 1] = c0 & 255, c0 >> 8
    out[:, 2], out[:, 3] = c1 & 255, c1 >> 8
    for k in range(4):
        out[:, 4 + k] = (bits >> np.uint32(8 * k)) & 255
    return out


def _bc4_encode(a: np.ndarray) -> np.ndarray:
    """(n, 16) uint8 -> (n, 8) uint8, eight-value mode (a0 > a1)."""

    v = a.astype(np.int32)
    hi, lo = v.max(axis=1), v.min(axis=1)
    flat = hi == lo
    hi = np.where(flat & (hi < 255), hi + 1, hi)
    lo = np.where(flat & (hi == lo), lo - 1, lo)
    pal = np.stack([hi, lo] + [((7 - i) * hi + i * lo) // 7 for i in range(1, 7)], axis=1)
    idx = np.abs(v[:, :, None] - pal[:, None, :]).argmin(axis=2).astype(np.uint64)
    bits = np.zeros(v.shape[0], np.uint64)
    for j in range(16):
        bits |= idx[:, j] << np.uint64(3 * j)
    out = np.zeros((v.shape[0], 8), np.uint8)
    out[:, 0], out[:, 1] = hi, lo
    for k in range(6):
        out[:, 2 + k] = ((bits >> np.uint64(8 * k)) & np.uint64(255)).astype(np.uint8)
    return out


def encode_bc4(blocks: np.ndarray) -> bytes:
    """Encode a row-major array of 4-by-4 single-channel blocks."""
    return _bc4_encode(blocks).tobytes()


def encode(img: np.ndarray, fmt: int) -> bytes:
    blocks = _to_blocks(img)
    if fmt == B.FMT_BC1:
        return _bc1_encode(blocks[:, :, :3]).tobytes()
    if fmt == B.FMT_BC3:
        return np.concatenate([_bc4_encode(blocks[:, :, 3]), _bc1_encode(blocks[:, :, :3])], axis=1).tobytes()
    raise ValueError(f"no encoder for {fmt}")


def tile(img: np.ndarray, w: int, h: int, tx: float, ty: float) -> np.ndarray:
    """`img` sampled on a w by h grid whose uv runs 0..tx by 0..ty, wrapping (nearest texel)."""

    ih, iw = img.shape[:2]
    xs = (np.floor((np.arange(w) + 0.5) / w * tx * iw).astype(np.int64)) % iw
    ys = (np.floor((np.arange(h) + 0.5) / h * ty * ih).astype(np.int64)) % ih
    return img[ys][:, xs]


def cook_rgb(img: np.ndarray) -> tuple[bytes, dict]:
    """A (h, w, 3) float image in 0..1 (power-of-two sides, at least 4) -> a BC1 bimage with its mip chain."""

    h, w = img.shape[:2]
    image = B.Bimage(source_file_time=0x11111111, width=w, height=h)
    level, cur = 0, img.astype(np.float32)
    while True:
        ch, cw = cur.shape[:2]
        u8 = np.clip(cur * 255.0 + 0.5, 0, 255).astype(np.uint8)
        image.mips.append(B.BimageMip(level=level, dest_z=0, width=cw, height=ch, data=encode(u8, B.FMT_BC1)))
        if ch <= 4 or cw <= 4:
            break
        cur = cur.reshape(ch // 2, 2, cw // 2, 2, 3).mean(axis=(1, 3))
        level += 1
    image.fmt_block = bytes([B.FMT_BC1, 0, 0, 0, 5, 0, 0, 0, 0, 0])
    blob = B.serialize(image)
    if B.serialize(B.parse(blob)) != blob:
        raise ValueError("bimage round-trip differs")
    return blob, {"eternal_format": None, "format": B.FMT_BC1, "width": w, "height": h, "mips": len(image.mips)}


def cook_rgba(img: np.ndarray) -> tuple[bytes, dict]:
    """A (h, w, 4) float image in 0..1 (power-of-two sides, at least 4) -> a BC3 bimage with its mip chain: colour
    and an opacity of its own (the colour is not multiplied by it)."""

    h, w = img.shape[:2]
    image = B.Bimage(source_file_time=0x11111111, width=w, height=h)
    level, cur = 0, img.astype(np.float32)
    while True:
        ch, cw = cur.shape[:2]
        u8 = np.clip(cur * 255.0 + 0.5, 0, 255).astype(np.uint8)
        image.mips.append(B.BimageMip(level=level, dest_z=0, width=cw, height=ch, data=encode(u8, B.FMT_BC3)))
        if ch <= 4 or cw <= 4:
            break
        cur = cur.reshape(ch // 2, 2, cw // 2, 2, 4).mean(axis=(1, 3))
        level += 1
    image.fmt_block = bytes([B.FMT_BC3, 0, 0, 0, 5, 0, 0, 0, 0, 0])
    blob = B.serialize(image)
    if B.serialize(B.parse(blob)) != blob:
        raise ValueError("bimage round-trip differs")
    return blob, {"eternal_format": None, "format": B.FMT_BC3, "width": w, "height": h, "mips": len(image.mips)}
