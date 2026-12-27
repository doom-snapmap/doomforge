from __future__ import annotations

import ctypes
import hashlib

import pytest

from mounts.doom_eternal.eternal.read.oodle import OodleError, OodleKrakenDecoder


class _Function:
    def __init__(self, output: bytes, returned_size: int | None = None):
        self.output = output
        self.returned_size = returned_size
        self.calls = []
        self.restype = None
        self.argtypes = None

    def __call__(self, source, source_size, destination, expected_size, *_args):
        self.calls.append((source_size, expected_size))
        ctypes.memmove(destination, self.output, len(self.output))
        return (
            len(self.output)
            if self.returned_size is None
            else self.returned_size
        )


class _Library:
    def __init__(self, function):
        self.OodleLZ_Decompress = function


class _MutatingLibrary:
    def __init__(self, path, function):
        self.path = path
        self.function = function

    @property
    def OodleLZ_Decompress(self):
        self.path.write_bytes(b"swapped decoder payload")
        return self.function


def test_explicit_decoder_identity_and_exact_callback(tmp_path):
    dll = (tmp_path / "oo2core_8_win64.dll").resolve()
    dll.write_bytes(b"synthetic independently redistributable fixture")
    function = _Function(b"decoded")
    decoder = OodleKrakenDecoder(dll, _library=_Library(function))

    assert decoder(b"stored", 7, 2) == b"decoded"
    assert function.calls == [(6, 7)]
    assert decoder.identity.receipt() == {
        "filename": "oo2core_8_win64.dll",
        "bytes": dll.stat().st_size,
        "sha256": hashlib.sha256(dll.read_bytes()).hexdigest(),
    }
    assert decoder.read_library_body() == dll.read_bytes()
    decoder.close()
    decoder.close()
    with pytest.raises(OodleError, match="oodle_decoder_closed"):
        decoder(b"stored", 7, 2)
    with pytest.raises(OodleError, match="oodle_decoder_closed"):
        decoder.read_library_body()


def test_decoder_rejects_bad_mode_size_and_library_path(tmp_path):
    dll = (tmp_path / "oo2core_8_win64.dll").resolve()
    dll.write_bytes(b"fixture")
    decoder = OodleKrakenDecoder(
        dll,
        _library=_Library(_Function(b"x")),
    )

    with pytest.raises(OodleError, match="oodle_compression_unsupported"):
        decoder(b"stored", 1, 3)
    with pytest.raises(OodleError, match="oodle_output_size_invalid"):
        decoder(b"stored", 0, 2)
    with pytest.raises(OodleError, match="oodle_library_path_invalid"):
        OodleKrakenDecoder("relative.dll", _library=_Library(_Function(b"x")))


def test_decoder_rejects_short_result_and_missing_symbol(tmp_path):
    dll = (tmp_path / "oo2core_8_win64.dll").resolve()
    dll.write_bytes(b"fixture")
    short = OodleKrakenDecoder(
        dll,
        _library=_Library(_Function(b"x", returned_size=0)),
    )
    with pytest.raises(OodleError, match="oodle_decode_size_mismatch"):
        short(b"stored", 1, 2)

    with pytest.raises(OodleError, match="oodle_symbol_unavailable"):
        OodleKrakenDecoder(dll, _library=object())


def test_decoder_rejects_library_mutated_during_symbol_loading(tmp_path):
    dll = (tmp_path / "oo2core_8_win64.dll").resolve()
    dll.write_bytes(b"verified decoder payload")

    with pytest.raises(OodleError, match="oodle_library_changed"):
        OodleKrakenDecoder(
            dll,
            _library=_MutatingLibrary(dll, _Function(b"x")),
        )
