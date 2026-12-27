"""Run DOOM 2016's own page decoder (Mega2PageDecode, build 13954591) offline on stored pages.

tools/vt/oracle/oracle.exe maps the installed DOOMx64vk.exe or DOOMx64.exe without running it
(LoadLibraryEx, DONT_RESOLVE_DLL_REFERENCES), fills the decoder's start-up SIMD constants and
calls the decoder at the RVA the product's signature resolves (snapmap-plus
src/backend/signatures.c: Vulkan 0x1A4BC80, OpenGL 0x1A64C70). Its output equals the game's
`sh_vt decode` output byte for byte (TY3 report).
"""
import os
import struct
import subprocess
import sys
import tempfile

import numpy as np

from mounts.sdk.core import paths as P

_HERE = os.path.dirname(os.path.abspath(__file__))


def _native(name: str) -> str:
    """A built helper: ``.local/doomforge/tools/vt/<name>`` (where hdp/build.ps1 and oracle/build.ps1 write it), else
    the older place beside its source."""
    built = P.tools() / "vt" / name
    if built.is_file():
        return str(built)
    return os.path.join(_HERE, "hdp" if name.endswith(".dll") else "oracle", name)


EXE = _native("oracle.exe")
RVA = {"vulkan": "1A4BC80", "opengl": "1A64C70"}
NAME = {"vulkan": "DOOMx64vk.exe", "opengl": "DOOMx64.exe"}


def doom_install():
    from mounts.sdk.local_paths import resolve_local_path

    return resolve_local_path("DOOM_INSTALL")


def decode_pages(pages, renderer="vulkan", install=None):
    """Stored pages (lengths big-endian, as on disk) -> uint8 array (n, 5, 128, 128, 4)."""
    exe = os.path.join(install or doom_install(), NAME[renderer])
    with tempfile.TemporaryDirectory(dir=P.scratch()) as d:
        src, dst = os.path.join(d, "in.bin"), os.path.join(d, "out.bin")
        with open(src, "wb") as f:
            for p in pages:
                f.write(struct.pack("<I", len(p)))
                f.write(p)
        r = subprocess.run([EXE, exe, RVA[renderer], src, dst], capture_output=True, text=True)
        if r.returncode:
            raise RuntimeError("oracle failed: %s %s" % (r.stdout, r.stderr))
        out = np.fromfile(dst, np.uint8).reshape(-1, 5, 128, 128, 4)
        if "faulted" in r.stdout and " 0 faulted" not in r.stdout:
            raise RuntimeError("oracle: %s" % r.stdout.strip())
        return out


def page_from_planes(p0=None, p1=None, p2=None, q=(0x1E, 0x1E, 0x1E), cover=None, cover_const=0):
    """Assemble a stored page from up to three plane streams (no plane 3, no extra section)."""
    absent = 0x40 | 0x10
    streams, lens = [], []
    for i, s in enumerate((p0, p1, p2)):
        if s is None:
            absent |= 1 << i
            lens.append(0)
        else:
            streams.append(s)
            lens.append(len(s))
    flags = 0x04
    tail = b""
    if cover is not None:
        flags |= 0x08
        tail = bytes(cover)
    elif cover_const is not None:
        absent |= 0x20
    h = bytes(q) + bytes([flags]) + struct.pack(">5H", lens[0], lens[1], lens[2], 0, 0) + bytes([absent, cover_const or 0])
    return h + b"".join(streams) + tail
