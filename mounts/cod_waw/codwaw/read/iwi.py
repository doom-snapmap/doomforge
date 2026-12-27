"""World at War IWi version 6 2D and cubemap bitmap, wavelet, and BCn mip chains."""
from dataclasses import dataclass
from hashlib import sha256
import io
import os
import struct
import subprocess

from PIL import Image

from mounts.cod_waw.codwaw.read import fastfile
from mounts.sdk.core import cachefs, paths


def _decode_wavelet_dds(raw_iwi: bytes) -> bytes:
    digest = sha256(raw_iwi).hexdigest()
    cached = paths.shared_cache() / "iwi-wavelet" / (digest + ".dds")
    if cached.is_file():
        return cached.read_bytes()
    cached.parent.mkdir(parents=True, exist_ok=True)
    exe_name = "ImageConverter.exe" if os.name == "nt" else "ImageConverter"
    converter = fastfile.unlinker().with_name(exe_name)
    if not converter.is_file():
        raise ValueError(f"Missing OpenAssetTools {exe_name} beside {fastfile.unlinker()}")
    with cachefs.entry_lock(cached):
        if cached.is_file():
            return cached.read_bytes()
        with paths.work_directory() as tmp:
            src = tmp / "wavelet.iwi"
            dds = tmp / "wavelet.dds"
            src.write_bytes(raw_iwi)
            proc = subprocess.run([converter, "--no-color", "--iw3", src], capture_output=True, text=True)
            if proc.returncode or not dds.is_file():
                raise ValueError(f"ImageConverter failed on wavelet IWi: {proc.stdout or proc.stderr}")
            dds_bytes = dds.read_bytes()
        cachefs.atomic_write_bytes(cached, dds_bytes)
        return dds_bytes


@dataclass(frozen=True)
class Iwi:
    width: int
    height: int
    format: int
    flags: int
    mips: tuple[bytes, ...]

    def rgba(self, level=0):
        width, height = max(1, self.width >> level), max(1, self.height >> level)
        if self.format in (8, 9):
            base = Image.open(io.BytesIO(_decode_wavelet_dds(self.mips[0]))).convert("RGBA")
            return base if level == 0 else base.resize((width, height), Image.Resampling.BOX)
        data = self.mips[level]
        if self.format in (11, 12, 13, 14):
            codec = {11: 1, 12: 2, 13: 3, 14: 5}[self.format]
            mode = "RGB" if self.format == 14 else "RGBA"
            return Image.frombytes(mode, (width, height), data, "bcn", (codec,)).convert("RGBA")
        mode, raw = {1: ("RGBA", "BGRA"), 2: ("RGB", "BGR"), 3: ("LA", "LA"),
                     4: ("L", "L"), 5: ("L", "L")}[self.format]
        image = Image.frombytes(mode, (width, height), data, "raw", raw)
        if self.format == 5:
            alpha = Image.new("RGBA", image.size, (255, 255, 255))
            alpha.putalpha(image)
            return alpha
        return image.convert("RGBA")


def parse_iwi(data):
    return _parse(data, 1)[0]


def parse_iwi_cubemap(data):
    """IWi v6 stores all six D3D faces together at each reversed mip level."""
    return dict(zip(("px", "nx", "py", "ny", "pz", "nz"), _parse(data, 6), strict=True))


def _parse(data, faces):
    if len(data) < 28 or data[:4] != b"IWi\x06":
        raise ValueError("Expected an IWi version 6 header")
    fmt, flags, w, h, depth, *ends = struct.unpack_from("<BB3H4I", data, 4)
    if not w or not h or depth != 1 or flags & 8:
        raise ValueError("Expected a 2D IWi texture")
    if faces == 6 and (not flags & 4 or w != h):
        raise ValueError("Expected a square IWi cubemap")
    if faces == 1 and flags & 4:
        raise ValueError("Expected a 2D IWi texture")
    if fmt in (8, 9) and faces == 1:
        if ends[0] != len(data) or any(e < 28 or e > len(data) for e in ends):
            raise ValueError("Invalid wavelet IWi mip table")
        return (Iwi(w, h, fmt, flags, (bytes(data),)),)
    if fmt not in (1, 2, 3, 4, 5, 11, 12, 13, 14):
        raise ValueError(f"Unsupported IWi texture format {fmt}")
    count = 1 if flags & 2 else max(w, h).bit_length()
    mips = [[] for _ in range(faces)]
    offset = 28
    for level in reversed(range(count)):
        width, height = max(1, w >> level), max(1, h >> level)
        if fmt >= 11:
            size = ((width + 3) // 4) * ((height + 3) // 4) * (8 if fmt == 11 else 16)
        else:
            size = width * height * (4, 3, 2, 1, 1)[fmt - 1]
        end = offset + size*faces
        if end > len(data) or (level < 4 and end != ends[level]):
            raise ValueError(f"Invalid IWi extent at mip {level}")
        for i, chain in enumerate(mips):
            chain.append(data[offset+i*size:offset+(i+1)*size])
        offset = end
    if offset != len(data):
        raise ValueError("Trailing IWi texture data")
    return tuple(Iwi(w, h, fmt, flags, tuple(reversed(chain))) for chain in mips)
