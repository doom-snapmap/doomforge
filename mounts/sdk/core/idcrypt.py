"""id Tech's encrypted ``binaryFile`` container, as DOOM 2016 and DOOM Eternal ship their string tables.

A file is ``salt (12 bytes) | iv (16) | AES-128-CBC ciphertext (PKCS#7 padded) | HMAC-SHA256 (32)``. Its key is
``SHA-256(salt + b"swapTeam\\n\\0" + the file's resource name)``: the first 16 bytes are the AES key, all 32 the HMAC
key, and the HMAC covers ``salt | iv | ciphertext``. The constant is ten bytes, its terminating zero included.

Read in DOOM Eternal (``DOOMEternalx64vk.25216728``, shared Ghidra job a87be3f7d2f64a2da37a93c08458972a:
``FUN_141d63660`` hashes three spans, the salt, the literal ``"swapTeam\\n"`` with length 10, and the name) and
proved on the data: every ``strings/*.blang`` copy of the Eternal install and every ``strings/*.lang`` of DOOM 2016
build 13954591 passes the HMAC and decrypts to its table (R-SM3). Grade: read.
"""

from __future__ import annotations

import hashlib
import hmac

SALT, IV, MAC = 12, 16, 32
KEY_DERIVATION = b"swapTeam\n\0"


class IdCryptError(ValueError):
    """The bytes are not an id Tech encrypted file of that name (too short, or the HMAC differs)."""


def _key(salt: bytes, name: str) -> bytes:
    return hashlib.sha256(salt + KEY_DERIVATION + name.encode("utf-8")).digest()


def decrypt(data: bytes, name: str) -> bytes:
    """The plain bytes of the encrypted file `data` stored under the resource name `name` (``strings/english.blang``),
    its padding removed."""
    from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes

    if len(data) < SALT + IV + MAC + 16 or (len(data) - SALT - IV - MAC) % 16:
        raise IdCryptError(f"{name}: {len(data)} bytes is no encrypted id Tech file")
    salt, iv, body, mac = data[:SALT], data[SALT:SALT + IV], data[SALT + IV:-MAC], data[-MAC:]
    key = _key(salt, name)
    if not hmac.compare_digest(hmac.new(key, salt + iv + body, hashlib.sha256).digest(), mac):
        raise IdCryptError(f"{name}: the HMAC does not match (another name, or not an encrypted file)")
    plain = Cipher(algorithms.AES(key[:16]), modes.CBC(iv)).decryptor().update(body)
    pad = plain[-1]
    if not 1 <= pad <= 16 or plain[-pad:] != bytes([pad]) * pad:
        raise IdCryptError(f"{name}: the padding does not read")
    return plain[:-pad]


def encrypt(plain: bytes, name: str, salt: bytes, iv: bytes) -> bytes:
    """The inverse of :func:`decrypt` (for tests and for writing a file the games read)."""
    from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes

    if len(salt) != SALT or len(iv) != IV:
        raise ValueError("salt is 12 bytes and iv 16")
    key = _key(salt, name)
    pad = 16 - len(plain) % 16
    body = Cipher(algorithms.AES(key[:16]), modes.CBC(iv)).encryptor().update(plain + bytes([pad]) * pad)
    return salt + iv + body + hmac.new(key, salt + iv + body, hashlib.sha256).digest()


__all__ = ["decrypt", "encrypt", "IdCryptError", "KEY_DERIVATION"]
