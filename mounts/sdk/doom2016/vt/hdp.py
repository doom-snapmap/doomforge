"""The DOOM 2016 (build 13954591) virtual-texture page plane codec, through hdp.dll (built by hdp/build.ps1).

A page plane is a JPEG XR codestream with the 8-byte "WMPHOTO" signature and the 8-byte image
header removed (the engine's decoder supplies those fields), coded in id's variant of the HD
Photo bitstream. hdp.dll is jxrlib (tools/vt/third_party/jxrlib, unmodified reference copy)
rebuilt from tools/vt/hdp/idjxr with the variant changes, each marked "id variant":

- one adaptive model per channel for DC, LP and AC (jxrlib shares one chroma model), each
  channel's Laplacian count weighted like luma (240, 12, 1) (engine 0x141b21840);
- one CBP prediction model per channel (engine 0x141b2b990);
- no profile/level block after the plane headers (the escape byte 0xFF), as stock pages;
- flexbits in block storage order (only used with SB_ALL, never written);
- encoder: input pre-gain 1.10 and macroblock-DC pre-gain 1.0973 (1.207 in all), which make the
  engine's reconstruction match the source (its inverse transform reconstructs the macroblock DC
  with a gain of about 2*(sqrt(2)-1) relative to jxrlib; measured, see the TY3 report).

Image header the engine assumes: version 1, spatial, no tiling, no index table, overlap 1,
short header, interleaved alpha, source CF_RGB 8-bit, 128 x 128. Planes are SB_NO_FLEXBITS,
internal YUV444, QP index 30 for Y (and alpha), 48 for chroma, exactly as stock pages.

decode() is this repository's own decoder: it parses the engine's bitstream exactly (stock pages
and pages this encoder writes) but its reconstruction is not bit-exact with the engine (the
engine's 16-bit SIMD overlap/stage-1 transform differs; see the report). Bit-exact decoding is
available offline through doomforge/doom2016/vt/oracle.py, which runs the game's own decoder.
"""
import ctypes
import os
import threading

_HERE = os.path.dirname(os.path.abspath(__file__))


def _native(name: str) -> str:
    """A built helper: ``.local/doomforge/tools/vt/<name>`` (where hdp/build.ps1 and oracle/build.ps1 write it), else
    the older place beside its source."""
    from mounts.sdk.core import paths as P

    built = P.tools() / "vt" / name
    if built.is_file():
        return str(built)
    return os.path.join(_HERE, "hdp" if name.endswith(".dll") else "oracle", name)
_dll = None


class Hdr(ctypes.Structure):
    _fields_ = [("subversion", ctypes.c_int), ("overlap", ctypes.c_int), ("rbswap", ctypes.c_int),
                ("alpha", ctypes.c_int), ("cf", ctypes.c_int), ("bd", ctypes.c_int), ("trimflex", ctypes.c_int)]


class Enc(ctypes.Structure):
    _fields_ = [("qp_y", ctypes.c_int), ("qp_uv", ctypes.c_int), ("qp_a", ctypes.c_int),
                ("subband", ctypes.c_int), ("cf_internal", ctypes.c_int)]


# Image-header fields for the encoder (jxrlib always writes subversion 1; the 16 bytes are
# stripped, so only overlap/alpha/format matter to the engine) and for this decoder.
ENGINE = dict(subversion=1, overlap=1, rbswap=0, alpha=1, cf=7, bd=1, trimflex=0)
DECODE = dict(subversion=0, overlap=1, rbswap=0, alpha=1, cf=7, bd=1, trimflex=0)
BRGB = 1            # byte order R, G, B, A in memory = the engine's output order
QUALITY = 0x1E      # stock page quality byte (QP index 30, chroma 48)
SIZE = 128


def dll():
    global _dll
    if _dll is None:
        _dll = ctypes.CDLL(_native("hdp.dll"))
        _dll.hdp_decode.restype = ctypes.c_int
        _dll.hdp_encode.restype = ctypes.c_int
    return _dll


def decode(stream, hdr=None, w=SIZE, h=SIZE, brgb=BRGB):
    """Plane stream -> w*h*4 bytes (approximate reconstruction; see the module docstring)."""
    p = Hdr(**(hdr or DECODE))
    out = ctypes.create_string_buffer(w * h * 4)
    rc = dll().hdp_decode(bytes(stream), len(stream), ctypes.byref(p), w, h, brgb, out)
    if rc:
        raise ValueError("hdp_decode failed (%d)" % rc)
    return out.raw


def qp_uv(q):
    """Chroma quantiser the engine derives from a page quality byte (0x141ae5a40)."""
    if q < 16:
        return 2 * q
    if q <= 48:
        return min(q + 18, 255)
    return min(q + 20, 255)


_local = threading.local()


def encode(rgba, q=QUALITY, qa=None, w=SIZE, h=SIZE, hdr=None, brgb=BRGB, subband=1, cap=1 << 20):
    """w*h*4 bytes (R, G, B, A) -> plane stream for the engine (no signature, no image header). The output buffer
    is one per thread and only the stream is copied out, so encoder threads do not serialise on the interpreter
    (a large board encodes hundreds of thousands of pages)."""
    p = Hdr(**(hdr or ENGINE))
    e = Enc(q, qp_uv(q), q if qa is None else qa, subband, 3)
    out = getattr(_local, "buf", None)
    if out is None or len(out) < cap:
        out = _local.buf = ctypes.create_string_buffer(cap)
    rc = dll().hdp_encode(bytes(rgba), ctypes.byref(p), ctypes.byref(e), w, h, brgb, out, cap)
    if rc < 0:
        raise ValueError("hdp_encode failed (%d)" % rc)
    return ctypes.string_at(out, rc)
