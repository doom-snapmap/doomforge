"""World at War PC FastFile header, XAssetList and typed asset extraction."""

from __future__ import annotations

import functools
import os
import re
import shutil
import struct
import subprocess
import zlib
from dataclasses import dataclass
from pathlib import Path

from mounts.sdk.core import paths
from mounts.sdk.core.sources import SourceError
from mounts.sdk.local_paths import resolve_local_path


_MAGIC = b"IWffu100"
_VERSION = 0x183
_INLINE = 0xFFFFFFFF
_HEADER = struct.Struct("<13I")  # XFile, followed by XAssetList
_ROW = struct.Struct("<II")
_VERSION_TEXT = "OpenAssetTools Unlinker v0.34.1"


@dataclass(frozen=True)
class FastFile:
    payload: bytes
    external_size: int
    block_sizes: tuple[int, ...]
    script_strings: tuple[str | None, ...]
    assets: tuple[tuple[int, int], ...]
    asset_data_offset: int


def parse_fastfile(data: bytes) -> FastFile:
    if len(data) < 12 or data[:8] != _MAGIC or struct.unpack_from("<I", data, 8)[0] != _VERSION:
        raise ValueError("Expected an IWffu100 version 387 World at War PC FastFile")

    decoder = zlib.decompressobj()
    try:
        body = decoder.decompress(memoryview(data)[12:])
    except zlib.error as exc:
        raise ValueError(f"Invalid FastFile zlib stream: {exc}") from exc
    if not decoder.eof or any(decoder.unused_data):
        raise ValueError("Truncated FastFile stream or nonzero trailing data")
    if len(body) < _HEADER.size:
        raise ValueError("Truncated XFile or XAssetList header")
    size, external_size, *rest = _HEADER.unpack_from(body)
    if size != len(body) - 36:
        raise ValueError(f"XFile declares {size} body bytes, found {len(body) - 36}")

    blocks = tuple(rest[:7])
    string_count, strings_ptr, asset_count, assets_ptr = rest[7:]
    for count, pointer in ((string_count, strings_ptr), (asset_count, assets_ptr)):
        if pointer not in (0, _INLINE) or (count and not pointer):
            raise ValueError("Invalid XAssetList array pointer")
    start = _HEADER.size
    offset = start + 4 * string_count
    if offset + _ROW.size * asset_count > len(body):
        raise ValueError("XAssetList arrays exceed the FastFile body")
    strings = []
    for (pointer,) in struct.iter_unpack("<I", memoryview(body)[start:offset]):
        if pointer == 0:
            strings.append(None)
        elif pointer == _INLINE:
            end = body.find(b"\0", offset)
            if end < 0:
                raise ValueError("Unterminated script string in FastFile")
            strings.append(body[offset:end].decode("latin-1"))
            offset = end + 1
        else:
            raise ValueError(f"Unsupported FastFile script string reference 0x{pointer:08X}")
    end = offset + _ROW.size * asset_count
    if end > len(body):
        raise ValueError("Truncated FastFile asset table")
    return FastFile(body, external_size, blocks, tuple(strings),
                    tuple(_ROW.iter_unpack(memoryview(body)[offset:end])), end)


def read_fastfile(path: Path) -> FastFile:
    return parse_fastfile(Path(path).read_bytes())


def unlinker() -> Path:
    """Locate the decoder. OPENASSETTOOLS_UNLINKER explicitly overrides auto-discovery."""
    try:
        tool = Path(resolve_local_path("OPENASSETTOOLS_UNLINKER"))
    except RuntimeError:
        executable = "Unlinker.exe" if os.name == "nt" else "Unlinker"
        local = paths.tools() / "oat-v0.34.1" / executable
        found = shutil.which(executable)
        tool = local if local.is_file() or not found else Path(found)
    if not tool.is_file():
        raise SourceError("Run python -m doomforge.codwaw.tools or set OPENASSETTOOLS_UNLINKER to the v0.34.1 executable.")
    tool = tool.resolve()
    stat = tool.stat()
    _check_version(tool, stat.st_size, stat.st_mtime_ns)
    return tool


@functools.lru_cache(maxsize=4)
def _check_version(tool: Path, size: int, mtime: int) -> None:
    result = subprocess.run([tool, "--version"], capture_output=True, text=True, errors="replace")
    if result.returncode or result.stdout.strip() != _VERSION_TEXT:
        raise SourceError(f"Expected {_VERSION_TEXT} at {tool}, got {result.stdout.strip() or result.stderr.strip()}")


def _run(install: Path, zone: Path, options: list, load: tuple[Path, ...] = ()) -> str:
    for source in (*load, zone):
        with Path(source).open("rb") as stream:
            if stream.read(12) != _MAGIC + struct.pack("<I", _VERSION):
                raise SourceError(f"{source} is not a World at War PC FastFile (IWffu100 version 387).")
    args = [unlinker(), "--no-color", "--search-path", Path(install) / "main"]
    for dep in load:
        args.extend(("--load", Path(dep)))
    result = subprocess.run([*args, *options, zone], stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                            encoding="utf-8", errors="replace")
    if result.returncode or not re.search(r"^Finished with \d+ warnings?, 0 errors?\s*$", result.stdout, re.M):
        issues = [line for line in result.stdout.splitlines() if re.search("error|failed", line, re.I)]
        detail = "\n".join((issues or result.stdout.splitlines())[-12:])
        raise SourceError(f"OpenAssetTools could not decode {Path(zone).name}: {detail}")
    return result.stdout


def unlink(install: Path, zone: Path, destination: Path, *, asset_types: tuple[str, ...],
           load: tuple[Path, ...] = (), model_format: str = "XMODEL_EXPORT", image_format: str = "IWI") -> None:
    """Decode the selected types, resolving references against previously mounted zones."""
    if not asset_types or any(not re.fullmatch("[a-z][a-z0-9_]*", part) for part in asset_types):
        raise ValueError("Expected one or more asset type names")
    destination.mkdir(parents=True, exist_ok=True)
    _run(install, zone, ["--include-assets", ",".join(asset_types), "--model-format", model_format,
                         "--image-format", image_format, "--output-folder", destination], load)


def weapon_names(install: Path, zone: Path) -> tuple[str, ...]:
    """Names with a WeaponDef in this zone. External references start with a comma."""
    output = _run(install, zone, ["--skip-obj", "--list"])
    return tuple(line.removeprefix("weapon, ") for line in output.splitlines()
                 if line.startswith("weapon, ") and not line.startswith("weapon, ,"))
