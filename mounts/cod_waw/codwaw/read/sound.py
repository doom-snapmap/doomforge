"""Read T4 snd_alias_list_t records, their secondary aliases and shared SoundFiles.

A retail zone stores the list and alias array contiguously with children following
the array. The zone export identifies its sound assets. Match the list's count,
hash, name pointer and each 184-byte array record before resolving inline data.
T4 virtual offsets encode a block offset plus one. The list and LoadedSound
structures use the temporary block; their names, arrays and data use virtual.
"""
from dataclasses import dataclass
import csv
from pathlib import Path
import re
import struct


_INLINE = 0xffffffff
_RECORD = 184
# Each candidate has an inline head and a positive count fitting an unsigned short.
_LIST = re.compile(rb"(?=(....\xff\xff\xff\xff..\x00\x00))", re.DOTALL)


def name_hash(name):
    value = 5381
    for char in name.lower().encode("ascii"):
        value = (value * 65599 + char) & 0xffffffff
    return value


def _aligned(ptr):
    return ((ptr + 2) & ~3) + 1


@dataclass(frozen=True)
class SoundAlias:
    file: str
    secondary: str | None
    chain: str | None
    volume: tuple[float, float]
    pitch: tuple[float, float]
    distance: tuple[float, float]
    probability: float
    delay_ms: int
    speaker_map: int
    flags: int


class SoundZone:
    def __init__(self, data, names):
        names = set(names)
        known = {name_hash(n): n for n in names}
        if len(known) != len(names):
            raise ValueError("Colliding T4 sound alias hashes")
        self._records = {}
        self._files = {}
        self._loaded_sounds = {}
        self._strings = {}
        headers = {}
        for m in _LIST.finditer(data):
            start = m.start()
            name_ptr, _, count = struct.unpack_from("<3I", data, start)
            if not count or name_ptr != _INLINE and name_ptr >> 28 != 8:
                continue
            row = start + 12
            if name_ptr == _INLINE:
                end = data.find(b"\0", row, row + 256)
                if end < 0:
                    continue
                row = end + 1
            if row + _RECORD * count > len(data):
                continue
            address, hashed = struct.unpack_from("<2I", data, row)
            name = known.get(hashed)
            if not name or address >> 28 != 8:
                continue
            if name_ptr == _INLINE and data[start + 12:row - 1] != name.encode("ascii"):
                continue
            if name_ptr != _INLINE and name_ptr != address:
                continue
            if any(struct.unpack_from("<2I", data, row + n * _RECORD) != (address, hashed)
                   for n in range(1, count)):
                continue
            if name in headers:
                raise ValueError(f"Ambiguous T4 sound alias list {name}")
            headers[name] = (start, name_ptr, address, row, count)
            self._strings[address] = name

        def word(pos):
            return struct.unpack_from("<I", data, pos)[0]

        def string_at(pos):
            end = data.index(b"\0", pos, pos + 1024)
            return data[pos:end].decode("ascii"), end + 1

        previous_end = previous_virtual = None
        for name, (start, name_ptr, address, row, count) in headers.items():
            virtual = None
            if name_ptr == _INLINE:
                virtual = _aligned(address + len(name) + 1) + count * _RECORD
            elif start == previous_end and previous_virtual:
                virtual = _aligned(previous_virtual) + count * _RECORD
            cursor = row + count * _RECORD
            records = []
            for index in range(count):
                rec = row + index * _RECORD
                strings = []
                for field in (8, 12, 16):
                    pointer = word(rec + field)
                    if pointer == _INLINE:
                        text, end = string_at(cursor)
                        if virtual:
                            self._strings[virtual] = text
                            virtual += end - cursor
                        cursor = end
                        pointer = text
                    strings.append(pointer)
                media = word(rec + 20)
                if media == _INLINE:
                    kind = data[cursor]
                    inner = word(cursor + 4)
                    sf_virtual = _aligned(virtual) if virtual else None
                    cursor += 20
                    virtual = sf_virtual + 20 if sf_virtual else None
                    if kind == 1 and inner in (_INLINE, _INLINE - 1):
                        name_ref, payload_ref, size = struct.unpack_from("<3I", data, cursor)
                        cursor += 12
                        if name_ref == _INLINE:
                            media, end = string_at(cursor)
                            if virtual:
                                self._strings[virtual] = media
                                virtual += end - cursor
                            cursor = end
                        else:
                            media = self._strings.get(name_ref)
                        if payload_ref == _INLINE:
                            cursor += size
                            if virtual:
                                virtual += size
                        if cursor > len(data):
                            raise ValueError(f"Truncated T4 LoadedSound for {name}")
                        if sf_virtual and media is not None:
                            self._loaded_sounds[sf_virtual + 4] = media
                    elif kind == 1:
                        # A loaded asset referenced by another SoundFile via its u.loadSnd pointer slot.
                        media = self._loaded_sounds.get(inner)
                    elif kind in (2, 3):
                        dirptr, leafptr, prime = struct.unpack_from("<3I", data, cursor - 12)
                        parts = []
                        for pointer in (dirptr, leafptr):
                            if pointer == _INLINE:
                                part, end = string_at(cursor)
                                if virtual:
                                    self._strings[virtual] = part
                                    virtual += end - cursor
                                cursor = end
                            else:
                                part = self._strings.get(pointer, "" if not pointer else None)
                            parts.append(part)
                        media = "/".join(p for p in parts if p) if None not in parts else None
                        if prime == _INLINE:
                            # Primed buffers lie in the large block.
                            pname, pbuffer, psize = struct.unpack_from("<3I", data, cursor)
                            cursor += 12
                            if virtual:
                                virtual = _aligned(virtual) + 12
                            if pname == _INLINE:
                                _, end = string_at(cursor)
                                if virtual:
                                    virtual += end - cursor
                                cursor = end
                            if pbuffer == _INLINE:
                                cursor += psize
                    else:
                        raise ValueError(f"Unknown sound file type {kind} in {name}")
                    if sf_virtual and media is not None:
                        self._files[sf_virtual] = media
                values = struct.unpack_from("<6f", data, rec + 28)
                records.append((media, strings[1], strings[2], values[:2], values[2:4],
                                values[4:], struct.unpack_from("<f", data, rec + 60)[0],
                                *struct.unpack_from("<3I", data, rec + 124)))
            self._records[name] = records
            previous_end, previous_virtual = cursor, virtual
        self.missing = set(names) - self._records.keys()

    @classmethod
    def from_export(cls, data, root):
        manifests = list((Path(root) / "zone_source").glob("*.zone"))
        if len(manifests) != 1:
            raise ValueError(f"Expected one T4 zone source manifest in {root}")
        with manifests[0].open(encoding="utf-8-sig", newline="") as f:
            names = {r[1] for r in csv.reader(f) if len(r) >= 2 and r[0] == "sound" and r[1]}
        return cls(data, names)

    def __contains__(self, name):
        return name in self._records or name in self.missing

    def resolve(self, name):
        if name in self.missing:
            raise ValueError(f"Missing serialized list for zone sound alias {name}")
        result = []
        for media, secondary, chain, *fields in self._records[name]:
            if isinstance(media, int):
                media = self._files.get(media)
            if not media:
                raise ValueError(f"Unresolved retail SoundFile for {name}")
            def target(ref):
                if isinstance(ref, str) or not ref:
                    return ref or None
                if ref not in self._strings:
                    raise ValueError(f"Unresolved linked sound alias in {name}")
                return self._strings[ref]
            result.append(SoundAlias(media, target(secondary), target(chain), *fields))
        return tuple(result)
