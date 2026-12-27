"""id Tech's encrypted binaryFile container (doomforge.core.idcrypt): its key derivation, its HMAC and its padding.
The two games' own string tables are proved in the readers' tests (doomforge.eternal.read.tests)."""

from __future__ import annotations

import hashlib
import hmac

import pytest

from mounts.sdk.core import idcrypt

SALT, IV = bytes(range(12)), bytes(range(16, 32))


def test_a_file_round_trips_under_its_own_name():
    for plain in (b"", b"x", b"#str_a\x00text" * 50, bytes(16)):
        data = idcrypt.encrypt(plain, "strings/english.blang", SALT, IV)
        assert len(data) == 12 + 16 + 32 + (len(plain) // 16 + 1) * 16
        assert idcrypt.decrypt(data, "strings/english.blang") == plain


def test_the_key_takes_the_constant_with_its_terminating_zero():
    data = idcrypt.encrypt(b"table", "strings/x.lang", SALT, IV)
    key = hashlib.sha256(SALT + b"swapTeam\n\0" + b"strings/x.lang").digest()
    assert hmac.new(key, data[:-32], hashlib.sha256).digest() == data[-32:]
    assert idcrypt.KEY_DERIVATION == b"swapTeam\n\0" and len(idcrypt.KEY_DERIVATION) == 10


def test_another_name_or_a_changed_byte_is_refused():
    data = idcrypt.encrypt(b"table", "strings/english.blang", SALT, IV)
    with pytest.raises(idcrypt.IdCryptError):
        idcrypt.decrypt(data, "strings/french.blang")
    with pytest.raises(idcrypt.IdCryptError):
        idcrypt.decrypt(data[:40] + bytes([data[40] ^ 1]) + data[41:], "strings/english.blang")
    with pytest.raises(idcrypt.IdCryptError):
        idcrypt.decrypt(b"short", "strings/english.blang")
