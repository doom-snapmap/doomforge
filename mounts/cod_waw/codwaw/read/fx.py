"""Recover typed T4 FX graphs from the installed zones.

The release Unlinker has no T4 FX dumper. Its companion Linker can resolve a
selected FX and its dependencies. Re-link the root with explicit named external
references to recover its cross-zone material and XModel bindings along with
the original native stage data. Temporary zones never reach the game.
"""

from __future__ import annotations

import functools
import re
import struct
import subprocess
from dataclasses import dataclass
from pathlib import Path

from mounts.cod_waw.codwaw.read.fastfile import FastFile, read_fastfile, unlinker
from mounts.sdk.core import paths
from mounts.sdk.core.sources import SourceError


_KINDS = {"material": 6, "xmodel": 5, "fx": 26}
_INLINE = 0xFFFFFFFF
_TYPES = ("billboard", "oriented", "tail", "line", "trail", "cloud", "model", "light",
          "spotlight", "sound", "decal", "runner")


@dataclass(frozen=True)
class FxStage:
    kind: str
    flags: int
    spawn: tuple
    delay: tuple
    life: tuple
    origin: tuple
    angles: tuple
    angular_velocity: tuple
    rotation: tuple
    gravity: tuple
    atlas: tuple
    velocity: tuple
    visual: tuple
    assets: tuple[str, ...]
    impact: str | None
    death: str | None
    emitted: str | None
    group: str = "one-shot"
    spawn_range: tuple = (0., 0.)

    @property
    def asset(self):
        return self.assets[0] if self.assets else None


@dataclass(frozen=True)
class Effect:
    name: str
    stages: tuple[FxStage, ...]


def _name(name: str):
    clean = name.lstrip(",")
    if not re.fullmatch(r"[\w./-]+", clean, re.ASCII) or ".." in clean.split("/") or clean.startswith("/"):
        raise ValueError(f"Invalid T4 FX asset name {name!r}")
    return clean


def _project(directory, key, entries):
    source = directory / "zone_source"
    source.mkdir(exist_ok=True)
    (source / (key + ".zone")).write_text(">game,T4\n" + "\n".join(entries) + "\n", encoding="ascii")


def _build(tool, zones, directory, keys):
    args = [tool, "--no-color", "-b", directory]
    # Linker selects an asset from the first loaded zone that defines its name.
    for z in reversed(zones):
        args.extend(("--load", z))
    r = subprocess.run([*args, *keys], stdout=subprocess.PIPE, stderr=subprocess.STDOUT, encoding="utf-8", errors="replace")
    summaries = re.findall(r"Finished with (\d+) warnings?, (\d+) errors?", r.stdout)
    if r.returncode or not summaries or any(pair != ("0", "0") for pair in summaries):
        issues = [x for x in r.stdout.splitlines() if re.search(r"warn|error|failed", x, re.I)]
        raise SourceError(f"T4 FX linking failed: {', '.join((issues or r.stdout.splitlines())[-8:])}")
    return r.stdout


def _link(tool, zones, directory, key, entries):
    _project(directory, key, entries)
    return _build(tool, zones, directory, [key])


def _cstring(body, pos):
    end = body.find(b"\0", pos)
    if end < 0:
        raise ValueError("Unterminated T4 FX asset name")
    return body[pos:end].decode("ascii"), end + 1


def _slots(zone: FastFile, name, stubs, root_type):
    rows = [(_KINDS[kind], _INLINE - 1) for kind, _ in stubs] + [(root_type, _INLINE - 1)]
    if list(zone.assets) != rows:
        raise ValueError(f"{name}: compact FX has an unexpected XAsset table")
    body, pos = zone.payload, zone.asset_data_offset
    # The T4 writer uses block 4 for XAsset slots, pointer-insertion cells and names.
    # Block 0 contains each typed header. The block-4 offsets are independent of it.
    virt = 4 * len(zone.script_strings) + sum(len(s) + 1 for s in zone.script_strings if s is not None)
    virt = ((virt + 3) & ~3) + 8 * len(rows)
    refs = {}
    for kind, stub in stubs:
        virt = (virt + 3) & ~3
        refs[0x80000000 + virt + 1] = (kind, stub)
        marker = ("," + stub).encode("ascii") + b"\0"
        if body[pos:pos + 4] != b"\xff" * 4:
            raise ValueError(f"{name}: no inline reference header for {stub}")
        end = body.find(marker, pos + 4, pos + 2048 + len(marker))
        if end < 0 or any(body[pos + 4:end]):
            raise ValueError(f"{name}: invalid {kind} reference body for {stub}")
        pos = end + len(marker)
        virt += 4 + len(marker)
    return pos, refs, virt


def compact_effect(zone: FastFile, name: str, stubs) -> Effect:
    """Read the single typed FX root and resolve the named reference slots."""
    pos, refs, virt = _slots(zone, name, stubs, 26)
    body = zone.payload
    if pos + 36 > len(body):
        raise ValueError(f"{name}: truncated FxEffectDef")
    name_ptr, _, _, _, loops, shots, emissions, _, elems = struct.unpack_from("<9I", body, pos)
    actual, start = _cstring(body, pos + 36)
    if actual != name or name_ptr != _INLINE or elems != _INLINE:
        raise ValueError(f"{name}: invalid FxEffectDef root")
    total = loops + shots + emissions
    cursor = start + 256 * total
    virt = ((virt + 3) & ~3) + 4
    strings = {0x80000001 + virt: name}
    virt = ((virt + len(name) + 1 + 3) & ~3) + 256 * total
    if cursor > len(body):
        raise ValueError(f"{name}: truncated FxElemDef array")

    def samples(ptr, count, fmt):
        nonlocal cursor, virt
        if not ptr:
            return ()
        if ptr != _INLINE:
            raise ValueError(f"{name}: unrecognized T4 sample reference")
        layout = struct.Struct(fmt)
        end = cursor + (count + 1) * layout.size
        if end > len(body):
            raise ValueError(f"{name}: truncated T4 sample array")
        values = tuple(layout.iter_unpack(memoryview(body)[cursor:end]))
        virt = ((virt + 3) & ~3) + end - cursor
        cursor = end
        return values

    def string(ptr):
        nonlocal cursor, virt
        if not ptr:
            return None
        if ptr != _INLINE:
            if ptr in strings:
                return strings[ptr]
            raise ValueError(f"{name}: unknown FX string reference {ptr:#x}")
        value, cursor = _cstring(body, cursor)
        strings[0x80000001 + virt] = value
        virt += len(value) + 1
        return value

    stages = []
    for i in range(total):
        off = start + i * 256
        def vals(fmt, field):
            return struct.unpack_from("<" + fmt, body, off + field)
        typ, count, vc, sc, pv, ps, entry = vals("4BIII", 180)
        if typ >= len(_TYPES):
            raise ValueError(f"{name}: unsupported FX type {typ} with {count} visuals")
        kind = _TYPES[typ]
        velocity = samples(pv, vc, "<24f")
        visual = samples(ps, sc, "<4B5f4B5f")
        if kind in ("runner", "sound"):
            if count != 1:
                raise ValueError(f"{name}: unexpected {kind} count {count}")
            value = string(entry)
            assets = (value,) if value else ()
        elif entry:
            want = "xmodel" if kind == "model" else "material"
            if kind == "decal" or count > 1:
                if entry != _INLINE:
                    raise ValueError(f"{name}: unsupported {kind} array reference")
                n = count * (2 if kind == "decal" else 1)
                entries = struct.unpack_from(f"<{n}I", body, cursor)
                cursor += n * 4
                virt = ((virt + 3) & ~3) + n * 4
            else:
                entries = (entry,)
            assets = []
            for ptr in entries:
                if ptr:
                    if ptr not in refs or refs[ptr][0] != want:
                        raise ValueError(f"{name}: unknown {want} slot {ptr:#x}")
                    assets.append(refs[ptr][1])
        else:
            assets = ()
        impact, death, emitted = [string(v) for v in vals("3I", 220)]
        trail_ptr = vals("I", 248)[0]
        if trail_ptr:
            if trail_ptr != _INLINE:
                raise ValueError(f"{name}: unrecognized T4 trail reference {trail_ptr:#x}")
            if cursor + 28 > len(body):
                raise ValueError(f"{name}: truncated T4 FxTrailDef header")
            _scroll, _repeat, _split, vcnt, vptr, icnt, iptr = struct.unpack_from("<7I", body, cursor)
            cursor += 28
            virt = ((virt + 3) & ~3) + 28
            if vptr == _INLINE:
                vbytes = vcnt * 20
                if cursor + vbytes > len(body):
                    raise ValueError(f"{name}: truncated T4 FxTrailVertex array")
                cursor += vbytes
                virt = ((virt + 3) & ~3) + vbytes
            if iptr == _INLINE:
                ibytes = icnt * 2
                if cursor + ibytes > len(body):
                    raise ValueError(f"{name}: truncated T4 FxTrailDef indices")
                cursor += ibytes
                virt = ((virt + 1) & ~1) + ibytes
        stages.append(FxStage(kind, vals("I", 0)[0], vals("2i", 4), vals("2i", 40), vals("2i", 48),
                              vals("6f", 56), vals("6f", 96), vals("6f", 120), vals("2f", 144),
                              vals("2f", 152), vals("6BH", 168), velocity, visual, tuple(assets), impact, death, emitted,
                              "loop" if i < loops else ("one-shot" if i < loops + shots else "emission"),
                              vals("2f", 12)))
    if cursor != len(body):
        raise ValueError(f"{name}: {len(body) - cursor} unconsumed FX bytes")
    return Effect(name, tuple(stages))


def weapon_effects(zones, effect_names) -> dict[str, Effect]:
    zones = tuple(Path(x).resolve() for x in zones)
    names = tuple(sorted({_name(n) for n in effect_names if n}))
    if not names:
        return {}
    return _effects(zones, tuple((p.stat().st_size, p.stat().st_mtime_ns) for p in zones), names)


# Keep the pack's compact graphs through both collection and writing.
# Evicting after eight forced another pair of zone links for most weapons.
@functools.lru_cache(maxsize=128)
def _effects(zones, identities, names):
    tool = unlinker()
    linker = tool.with_name("Linker" + tool.suffix)
    if not linker.is_file():
        raise SourceError(f"Install the OpenAssetTools v0.34.1 Linker beside {tool}")
    with paths.work_directory() as root:
        output = _link(linker, zones, root, "closure", ["fx," + name for name in names])
        assets = re.findall(r'^Loaded (material|xmodel|fx) "([^"]+)" \(src:', output, re.M)
        assets = list(dict.fromkeys((k, _name(n)) for k, n in assets))
        if any(("fx", n) not in assets for n in names):
            raise ValueError("The mounted zones did not supply every requested FX")
        projects = {}
        for i, (kind, name) in enumerate(assets):
            if kind != "fx":
                continue
            stubs = [a for a in assets if a != (kind, name)]
            key = f"effect{i}"
            _project(root, key, [*(f"{k},,{n}" for k, n in stubs), "fx," + name])
            projects[key] = (name, stubs)
        _build(linker, zones, root, projects)
        result = {}
        for key, (name, stubs) in projects.items():
            zone = read_fastfile(root / "zone_out" / key / (key + ".ff"))
            result[name] = compact_effect(zone, name, stubs)
        return result
