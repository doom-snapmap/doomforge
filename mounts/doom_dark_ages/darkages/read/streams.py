"""Look up Dark Ages stream chunks in the installed package manifest."""

from functools import lru_cache
import json
from pathlib import Path
from struct import Struct

import numpy as np

_HEADER = Struct("<Q6I")
_ROW = np.dtype([("id", "<u8"), ("offset", "<u4"), ("size", "<u4")])
_MASK = (1 << 64) - 1


def _mix(value):
    value = ((value ^ (value >> 33)) * 0xFF51AFD7ED558CCD) & _MASK
    value = ((value ^ (value >> 33)) * 0xC4CEB9FE1A85EC53) & _MASK
    return value ^ (value >> 33)


def stream_id(default_hash: int, ordinal: int, variation: int = 0) -> int:
    """Images and meshes select an ordinal. Animation banks select a variation of ordinal zero."""
    value = _mix(ordinal)
    golden = 0x9E3779B9
    inner = value ^ ((value >> 2) + (value << 6) + golden + _mix(variation))
    return (default_hash ^ ((default_hash >> 2) + (default_hash << 6) + inner + golden)) & _MASK


@lru_cache(maxsize=128)
def _index(path: Path, size: int, modified_ns: int):
    with path.open("rb") as file:
        header = file.read(_HEADER.size)
        if len(header) != _HEADER.size:
            raise ValueError(f"truncated stream database {path.name}")
        magic, data, pad0, pad1, pad2, count, flags = _HEADER.unpack(header)
        end = _HEADER.size + count * _ROW.itemsize
        if magic != 0x61C7F32E29C2A550 or flags != 3 or any((pad0, pad1, pad2)) or not end <= data <= size:
            raise ValueError(f"invalid stream database header in {path.name}")
        raw = file.read(end - _HEADER.size)
    if len(raw) != end - _HEADER.size:
        raise ValueError(f"truncated stream table in {path.name}")
    rows = np.frombuffer(raw, _ROW)
    if np.any(rows["id"][:-1] >= rows["id"][1:]):
        raise ValueError(f"unordered or duplicate stream IDs in {path.name}")
    return data, rows


@lru_cache(maxsize=8)
def _manifest_streamdbs(base: Path, manifest_mtime_ns: int) -> tuple[tuple[Path, int, int], ...]:
    manifest = base / "packagemapspec.json"
    files = json.loads(manifest.read_bytes())["files"]
    out = []
    for entry in files:
        name = entry["name"]
        if not name.endswith(".streamdb"):
            continue
        path = (base / name).resolve()
        if not path.is_relative_to(base):
            raise ValueError(f"stream database outside installation: {name}")
        if not path.is_file():
            continue
        stat = path.stat()
        out.append((path, stat.st_size, stat.st_mtime_ns))
    return tuple(out)


@lru_cache(maxsize=32)
def _manifest_base(base: Path) -> Path:
    resolved = Path(base).resolve()
    for directory in (resolved, *resolved.parents):
        if (directory / "packagemapspec.json").is_file():
            return directory
    raise ValueError(f"No package manifest for streamed resources at {resolved}")


def chunk_location(base: Path, file_id: int, stored_size: int):
    """Find the exact stored extent, or None when the installed manifests omit this chunk."""
    root = _manifest_base(Path(base))
    manifest_mtime_ns = (root / "packagemapspec.json").stat().st_mtime_ns
    for path, file_size, mtime_ns in _manifest_streamdbs(root, manifest_mtime_ns):
        data, rows = _index(path, file_size, mtime_ns)
        pos = rows["id"].searchsorted(np.uint64(file_id))
        if pos == len(rows) or int(rows[pos]["id"]) != file_id:
            continue
        offset, size = int(rows[pos]["offset"]) * 16, int(rows[pos]["size"])
        if size != stored_size or offset < data or offset + size > file_size:
            raise ValueError(f"invalid extent for stream {file_id:016x} in {path.name}")
        return path, offset, mtime_ns
    return None


def read_chunk(base: Path, file_id: int, stored_size: int) -> bytes:
    location = chunk_location(base, file_id, stored_size)
    if location is None:
        raise ValueError(f"source stream {file_id:016x} is missing")
    path, offset, mtime = location
    with path.open("rb") as file:
        file.seek(offset)
        body = file.read(stored_size)
    if len(body) != stored_size or path.stat().st_mtime_ns != mtime:
        raise ValueError(f"stream database changed while reading {path.name}")
    return body
