"""Headless, half-float BC6H decoding with the Windows software rasterizer."""
import ctypes
from functools import lru_cache
from hashlib import sha256
import os
from pathlib import Path
import subprocess
import tempfile

import numpy as np

from mounts.sdk.core import paths
from mounts.sdk.local_paths import resolve_local_path


@lru_cache(maxsize=1)
def _decoder():
    if os.name != "nt":
        raise RuntimeError("Install imagecodecs for BC6H HDR decoding on this platform")
    source = Path(__file__).parent
    build = source / "build.ps1"
    helpers = Path(resolve_local_path("SNAPHAK_PRODUCT_ROOT")) / "tools/cbuild.ps1"
    revision = sha256((source/"decode.cpp").read_bytes() + build.read_bytes() + helpers.read_bytes()).hexdigest()[:20]
    folder = paths.tools() / "image"
    dll = folder / f"bc6h-warp-{revision}.dll"
    if not dll.exists():
        folder.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(dir=folder) as tmp:
            output = Path(tmp) / "decoder.dll"
            subprocess.run(["powershell.exe", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(build),
                            "-MsvcHelpers", str(helpers), "-Out", str(output)], check=True)
            try:
                output.rename(dll)
            except FileExistsError:
                pass  # Another process completed this source revision.
    fn = ctypes.CDLL(str(dll)).decode_bc6hu
    fn.argtypes = [ctypes.c_char_p, ctypes.c_uint, ctypes.c_uint, ctypes.c_void_p, ctypes.POINTER(ctypes.c_char_p)]
    fn.restype = ctypes.c_int32
    return fn


def decode(blocks, width, height):
    if not (0 < width <= 16384 and 0 < height <= 16384):
        raise ValueError(f"Invalid D3D11 BC6H dimensions {width}x{height}")
    expected = ((width+3)//4) * ((height+3)//4) * 16
    if len(blocks) != expected:
        raise ValueError(f"BC6H requires {expected} bytes for {width}x{height}, received {len(blocks)}")
    output = np.empty((height, width, 3), dtype=np.float16)
    failure = ctypes.c_char_p()
    hr = _decoder()(bytes(blocks), width, height, output.ctypes.data, ctypes.byref(failure))
    if hr < 0:
        raise RuntimeError(f"D3D11 BC6H decoder failed at {failure.value.decode()} (HRESULT 0x{hr & 0xffffffff:08x})")
    return output
