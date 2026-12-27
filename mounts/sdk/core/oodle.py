"""Decode resource bodies with a caller-selected local Oodle library."""

from __future__ import annotations

import ctypes
import _ctypes
from dataclasses import dataclass
import hashlib
import os
from pathlib import Path
import stat
from typing import Any


OODLE_KRAKEN_COMPRESSION = 2
_REPARSE_POINT = getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0x400)


class OodleError(RuntimeError):
    """Loading or decoding with the explicitly supplied Oodle library failed."""

    def __init__(self, code: str, message: str) -> None:
        self.code = code
        super().__init__(f"{code}: {message}")


def _fail(code: str, message: str) -> OodleError:
    return OodleError(code, message)


@dataclass(frozen=True)
class _LibraryFingerprint:
    """Process-local proof of the exact file object that was inspected."""

    bytes: int
    sha256: str
    device: int
    inode: int
    modified_ns: int


def _file_coordinates(info: os.stat_result) -> tuple[int, int, int, int]:
    return (
        info.st_size,
        info.st_dev,
        info.st_ino,
        info.st_mtime_ns,
    )


def _file_object(info: os.stat_result) -> tuple[int, int, int]:
    return (info.st_size, info.st_dev, info.st_ino)


def _library_identity(path: Path) -> _LibraryFingerprint:
    digest = hashlib.sha256()
    try:
        info = os.lstat(path)
        if (
            not stat.S_ISREG(info.st_mode)
            or stat.S_ISLNK(info.st_mode)
            or getattr(info, "st_file_attributes", 0) & _REPARSE_POINT
        ):
            raise OSError("not a regular non-reparse file")
        with path.open("rb") as handle:
            opened_before = os.fstat(handle.fileno())
            if _file_object(opened_before) != _file_object(info):
                raise _fail(
                    "oodle_library_changed",
                    "decoder library identity changed before it was hashed",
                )
            for chunk in iter(lambda: handle.read(1 << 20), b""):
                digest.update(chunk)
            opened_after = os.fstat(handle.fileno())
        final = os.lstat(path)
    except OSError as exc:
        raise _fail(
            "oodle_library_unavailable",
            "decoder library is unavailable or not a regular file",
        ) from exc
    if (
        not stat.S_ISREG(final.st_mode)
        or stat.S_ISLNK(final.st_mode)
        or getattr(final, "st_file_attributes", 0) & _REPARSE_POINT
        or _file_coordinates(opened_after)
        != _file_coordinates(opened_before)
        or _file_coordinates(final) != _file_coordinates(opened_after)
    ):
        raise _fail(
            "oodle_library_changed",
            "decoder library identity changed while it was hashed",
        )
    return _LibraryFingerprint(
        bytes=opened_after.st_size,
        sha256=digest.hexdigest(),
        device=opened_after.st_dev,
        inode=opened_after.st_ino,
        modified_ns=opened_after.st_mtime_ns,
    )


@dataclass(frozen=True)
class OodleLibraryIdentity:
    """Portable identity for the caller-selected decoder binary."""

    filename: str
    bytes: int
    sha256: str

    def receipt(self) -> dict[str, object]:
        return {
            "filename": self.filename,
            "bytes": self.bytes,
            "sha256": self.sha256,
        }


class OodleKrakenDecoder:
    """Validated callback over ``OodleLZ_Decompress``."""

    def __init__(
        self,
        library_path: str | os.PathLike[str],
        *,
        _library: Any | None = None,
    ) -> None:
        raw = os.fspath(library_path)
        if (
            not isinstance(raw, str)
            or not raw
            or "\x00" in raw
            or not Path(raw).is_absolute()
            or ".." in Path(raw).parts
        ):
            raise _fail(
                "oodle_library_path_invalid",
                "decoder library path must be absolute and traversal-free",
            )
        path = Path(os.path.abspath(raw))
        before = _library_identity(path)
        library = None
        function = None
        symbol_error: Exception | None = None
        try:
            library = (
                _library
                if _library is not None
                else ctypes.CDLL(os.fspath(path))
            )
            function = library.OodleLZ_Decompress
            function.restype = ctypes.c_int64
            function.argtypes = [
                ctypes.c_void_p,
                ctypes.c_int64,
                ctypes.c_void_p,
                ctypes.c_int64,
                *([ctypes.c_int64] * 10),
            ]
        except (AttributeError, OSError) as exc:
            symbol_error = exc

        try:
            after = _library_identity(path)
        except OodleError as exc:
            raise _fail(
                "oodle_library_changed",
                "decoder library identity changed while its symbol was loaded",
            ) from exc
        if after != before:
            raise _fail(
                "oodle_library_changed",
                "decoder library identity changed while its symbol was loaded",
            )
        if symbol_error is not None:
            raise _fail(
                "oodle_symbol_unavailable",
                "decoder library does not expose OodleLZ_Decompress",
            ) from symbol_error

        self.path = path
        self.identity = OodleLibraryIdentity(
            filename=path.name,
            bytes=before.bytes,
            sha256=before.sha256,
        )
        self._library = library
        self._decompress = function
        self._owns_library = _library is None
        self._closed = False

    def close(self) -> None:
        """Release an owned native decoder so a temporary authority can vanish."""

        if self._closed:
            return
        self._closed = True
        function = self._decompress
        library = self._library
        self._decompress = None
        self._library = None
        del function
        if not self._owns_library:
            return
        handle = getattr(library, "_handle", None)
        if not isinstance(handle, int) or handle <= 0:
            raise _fail(
                "oodle_library_unload_failed",
                "loaded decoder has no releasable native handle",
            )
        try:
            if os.name == "nt":
                _ctypes.FreeLibrary(handle)
            else:  # pragma: no cover - Doomforge's retained decoder is Windows-only.
                _ctypes.dlclose(handle)
        except (OSError, TypeError) as exc:
            raise _fail(
                "oodle_library_unload_failed",
                "loaded decoder could not be released",
            ) from exc
        try:
            library._handle = 0
        except (AttributeError, TypeError):
            pass

    def __enter__(self) -> "OodleKrakenDecoder":
        if self._closed:
            raise _fail(
                "oodle_decoder_closed",
                "closed decoder cannot be reused",
            )
        return self

    def __exit__(self, _exc_type: object, _exc: object, _traceback: object) -> None:
        self.close()

    def read_library_body(self) -> bytes:
        """Return the exact loaded-library bytes after identity revalidation."""

        if self._closed:
            raise _fail(
                "oodle_decoder_closed",
                "closed decoder cannot read its library authority",
            )
        before = _library_identity(self.path)
        if (
            before.bytes != self.identity.bytes
            or before.sha256 != self.identity.sha256
        ):
            raise _fail(
                "oodle_library_changed",
                "decoder library differs from its loaded identity",
            )
        try:
            body = self.path.read_bytes()
        except OSError as exc:
            raise _fail(
                "oodle_library_unavailable",
                "decoder library could not be retained for cold replay",
            ) from exc
        after = _library_identity(self.path)
        if (
            before != after
            or len(body) != self.identity.bytes
            or hashlib.sha256(body).hexdigest() != self.identity.sha256
        ):
            raise _fail(
                "oodle_library_changed",
                "decoder library changed while its authority was retained",
            )
        return body

    def __call__(
        self,
        stored: bytes,
        expected_size: int,
        compression: int,
    ) -> bytes:
        if self._closed:
            raise _fail(
                "oodle_decoder_closed",
                "closed decoder cannot decode",
            )
        if type(stored) is not bytes or not stored:
            raise _fail(
                "oodle_input_invalid",
                "compressed input must be nonempty exact bytes",
            )
        if (
            isinstance(expected_size, bool)
            or not isinstance(expected_size, int)
            or expected_size <= 0
        ):
            raise _fail(
                "oodle_output_size_invalid",
                "decoded size must be a positive integer",
            )
        if compression != OODLE_KRAKEN_COMPRESSION:
            raise _fail(
                "oodle_compression_unsupported",
                f"compression mode {compression} is not Oodle Kraken mode 2",
            )
        source = ctypes.create_string_buffer(stored, len(stored))
        destination = ctypes.create_string_buffer(expected_size)
        try:
            decoded_size = self._decompress(
                source,
                len(stored),
                destination,
                expected_size,
                0,
                0,
                0,
                0,
                0,
                0,
                0,
                0,
                0,
                0,
            )
        except (OSError, ValueError) as exc:
            raise _fail(
                "oodle_decode_failed",
                "OodleLZ_Decompress raised while decoding",
            ) from exc
        if decoded_size != expected_size:
            raise _fail(
                "oodle_decode_size_mismatch",
                f"decoder returned {decoded_size}, expected {expected_size}",
            )
        return destination.raw


__all__ = [
    "OODLE_KRAKEN_COMPRESSION",
    "OodleError",
    "OodleKrakenDecoder",
    "OodleLibraryIdentity",
]
