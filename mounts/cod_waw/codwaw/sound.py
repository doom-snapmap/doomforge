"""Build native v113 events for T4 sound alias selections and their secondary layers."""
from collections import defaultdict
from functools import cache
from io import BytesIO
import math
from pathlib import Path, PurePosixPath
import struct

import av
import numpy as np
import soundfile

from mounts.cod_waw.codwaw.read.sound import SoundZone
from mounts.sdk.doom2016.sound import hirc_v113 as h
from mounts.sdk.doom2016.sound import wwise_ima_multi as ima
from mounts.sdk.doom2016.sound.ids import canonical_id
from mounts.sdk.doom2016.units import metres_to_units


def weapon_sound_pair(fields, player_field):
    return fields.get(player_field, ""), fields.get(player_field.removesuffix("Player"), "")


def _decode_av_stream(data: bytes):
    with av.open(BytesIO(data)) as stream:
        source = stream.streams.audio[0]
        rate = source.codec_context.sample_rate
        sampler = av.AudioResampler(format="s16p", layout=source.layout, rate=rate)
        frames = [f.to_ndarray().T for chunk in stream.decode(source) for f in sampler.resample(chunk)]
        frames.extend(f.to_ndarray().T for f in sampler.resample(None))
        pcm = np.concatenate(frames, axis=0) if frames else []
        return pcm, rate


def _decode_xwma(body: bytes):
    """Decode T4 XWMA audio, recovering 22.05/32 kHz streams whose OAT headers hardcode 12000 B/s."""
    try:
        return _decode_av_stream(body)
    except av.InvalidDataError:
        pass
    pos = 12
    fmt_raw = data_raw = None
    while pos + 8 <= len(body):
        tag = body[pos:pos + 4]
        size = struct.unpack_from("<I", body, pos + 4)[0]
        payload = body[pos + 8:pos + 8 + size]
        if tag == b"fmt ":
            fmt_raw = payload
        elif tag == b"data":
            data_raw = payload
        pos += 8 + size + (size & 1)
    if fmt_raw is None or data_raw is None or len(fmt_raw) < 16:
        raise ValueError("Malformed XWMA RIFF chunks")
    wtag, ch, sr, _avg, blk, bits = struct.unpack_from("<HHIIHH", fmt_raw, 0)
    # Standard Microsoft xWMA profiles: 22.05 kHz (20 kbps, flags 0x1f), 32 kHz (20 kbps, flags 0x1b),
    # and fallback 32/48 kbps profiles. Wrapping as WAVE bypasses FFmpeg xwma.c's hardcoded flags2=0x1f.
    profiles = ((2500, 0x0017), (2500, 0x001b), (2500, 0x001f), (4000, 0x001f), (6000, 0x001f), (6000, 0x001b)) if sr == 32000 else (
        (2500, 0x001f), (2500, 0x0017), (2500, 0x001b), (4000, 0x001f), (6000, 0x001f), (6000, 0x001b))
    last_err = None
    for avg, flags in profiles:
        fmt = struct.pack("<HHIIHHHIH", wtag, ch, sr, avg, blk, bits, 6, 0, flags)
        inner = b"WAVEfmt " + struct.pack("<I", len(fmt)) + fmt + b"data" + struct.pack("<I", len(data_raw)) + data_raw
        wav = b"RIFF" + struct.pack("<I", len(inner)) + inner
        try:
            pcm, rate = _decode_av_stream(wav)
            if len(pcm):
                return pcm, rate
        except av.InvalidDataError as exc:
            last_err = exc
    raise last_err or ValueError(f"Unable to decode XWMA stream ({sr} Hz, blockAlign={blk})")


def write_sounds(zones, iwd, aliases, mod_dir, salt, *, spatial_aliases=(), locality_pairs=(),
                 unit=None, distance_scale=None):
    """Return authoring references {source alias: 'sounds/alias'}.

    Each (uncompressed zone bytes or SoundZone, Unlinker output folder) pair is
    supplied in patch precedence order. The same export supplies the original
    loadedsounds; streamed aliases resolve through the active IWD mount.
    spatial_aliases identifies remote-player/world events from the weapon file.
    Locality pairs bind T4 owner/world aliases to the native listener switch.
    An empty branch is silent. A single pair can carry different layer delays.
    """
    sources = [(z if isinstance(z, SoundZone) else SoundZone.from_export(z, folder), Path(folder))
               for z, folder in zones]
    names = sorted(set(aliases))
    folder = Path(mod_dir) / "sounds"
    stem_name = unit.key if unit else "weapon"
    bank_key = salt + "_" + stem_name
    bank_id = h.fnv1_32(bank_key)
    objects, media = {}, {}
    def put(kind, body, ident):
        item = (kind, body)
        if objects.setdefault(ident, item) != item:
            raise ValueError(f"Wwise object collision at {ident}")
        return ident

    @cache
    def wem_for(filename):
        relative = PurePosixPath(filename.replace("\\", "/"))
        if relative.is_absolute() or ".." in relative.parts or ":" in filename:
            raise ValueError(f"Invalid alias media path {filename}")
        candidates = (root / "sound" / part for _, root in sources
                      for part in (relative, relative.with_suffix(".xwma"),
                                   PurePosixPath("sfx") / relative, (PurePosixPath("sfx") / relative).with_suffix(".xwma")))
        path = next((p for p in candidates if p.is_file()), None)
        if path:
            body = path.read_bytes()
        elif relative.name.lower() == "null.wav":
            pcm = np.zeros((64, 1), dtype=np.int16)
            rate = 44100
            body = None
        else:
            body = iwd.read("sound/" + relative.as_posix())
        if body is None:
            pass
        elif body[8:12] == b"XWMA":
            pcm, rate = _decode_xwma(body)
        else:
            pcm, rate = soundfile.read(BytesIO(body), dtype="int16", always_2d=True)
        if not len(pcm):
            raise ValueError(f"Empty source sound {filename}")
        ident = canonical_id("wem", bank_key, filename)
        wem = ima.build_wem(np.ascontiguousarray(pcm), rate)
        if ident in media:
            raise ValueError(f"Wwise media collision for {filename}")
        media[ident] = wem
        return ident

    @cache
    def resolved(name):
        zone = next((z for z, _ in sources if name in z), None)
        if zone is None:
            raise KeyError(f"No mounted T4 sound alias {name}")
        return zone.resolve(name)

    def has_alias(name):
        if not name:
            return False
        try:
            rows = resolved(name)
            return bool(rows)
        except (KeyError, ValueError):
            return False

    @cache
    def layer(name, spatial, switch_id=0):
        rows = resolved(name)
        valid_rows = [r for r in rows if r.probability > 0]
        if not valid_rows:
            valid_rows = list(rows)
        delays = [r.delay_ms for r in valid_rows]
        delay_ms = min(delays) if delays else 0
        sec = next((r.secondary for r in valid_rows if r.secondary and has_alias(r.secondary)), None)
        rows = tuple(valid_rows)
        key = ("world/" if spatial else "player/") + name
        if switch_id:
            key = f"{switch_id}/{key}"
        bus = h.fnv1_32("SFX_NPC_Weapon" if spatial else "Player_Weapon")
        parent = canonical_id("container", bank_key, key) if len(rows) > 1 else 0
        children = []
        weights = []
        for index, row in enumerate(rows):
            # OAT names a T4 asset shared with a previously mounted zone with a
            # leading comma. Its archive path and Wwise media identity use the name.
            wid = wem_for(row.file.removeprefix(","))
            sid = canonical_id("sound", bank_key, f"{key}/{index}")
            atten = None
            if spatial and row.distance[1] > 0:
                # The T4 attenuation distance is in inches.
                distance = (row.distance[1] * distance_scale if distance_scale is not None
                            else metres_to_units(row.distance[1] * .0254))
                atten = canonical_id("attenuation", bank_key, str(row.distance))
                obj = h.authored_attenuation(atten, distance)
                put(14, h.serialize_attenuation(obj), atten)
            lo, hi = [20 * math.log10(max(v, 1e-5)) for v in row.volume]
            pl, ph = [1200 * math.log2(max(v, 1e-4)) for v in row.pitch]
            gain, pitch = (lo + hi) / 2, (pl + ph) / 2
            is_looping = bool(row.flags & 1) and row.file.removeprefix(",").lower() != "null.wav"
            base = h.authored_node(bus, atten, parent_id=parent or switch_id, gain_db=gain,
                                   gain_range_db=(lo-gain, hi-gain) if lo != hi else None,
                                   pitch_cents=pitch, pitch_range_cents=(pl-pitch, ph-pitch) if pl != ph else None,
                                   loop_count=0 if (is_looping and not parent) else None)
            sound = h.Sound(sid, 0x20001, 0, wid, len(media[wid]), 0, base)
            children.append(put(2, h.serialize_sound(sound), sid))
            weights.append(h.PlaylistItem(sid, max(1, round(max(row.probability, 1e-4) * 50000))))
        if parent:
            container_loops = any((r.flags & 1) and r.file.removeprefix(",").lower() != "null.wav" for r in rows)
            container = h.RandomSequenceContainer(parent, h.authored_node(bus, parent_id=switch_id),
                                                  0 if container_loops else 1, 0, 0, 0, 0, 0,
                                                  0, 0, 0, 0, 0x12, tuple(children), tuple(weights))
            put(5, h.serialize_random_sequence_container(container), parent)
        return parent or children[0], delay_ms, sec

    def alias_chain(name):
        playing = set()
        target = name
        while target and has_alias(target):
            if target in playing:
                raise ValueError(f"Cyclic secondary alias in {name}")
            playing.add(target)
            yield target
            rows = resolved(target)
            target = next((r.secondary for r in rows if r.secondary and has_alias(r.secondary)), None)

    def play_action(key, target, delay):
        action_id = canonical_id("action", bank_key, key)
        props = (h.Property(0x0e, delay),) if delay else ()
        action = h.ActionFull(action_id, 0x0403, target, 0, props, (), fade_curve=4, bank_id=bank_id)
        return put(3, h.serialize_action_full(action), action_id)

    def write_event(name, actions):
        event_id = h.fnv1_32("play_" + name)
        put(4, h.serialize_event(h.Event(event_id, tuple(actions))), event_id)
        text = '{\n\tinherit = "default";\n\tedit = {\n\t}\n}\n'
        if unit:
            unit.write(f"sounds/{name}.decl", text)
        else:
            (folder / (name + ".decl")).write_text(text, encoding="ascii")

    refs = {}
    folder.mkdir(parents=True, exist_ok=True)
    for name in names:
        if not name or any(c not in "abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789_-" for c in name):
            continue
        if not has_alias(name):
            continue
        stem = (unit.key + "_" if unit else "") + name.lower()
        spatial = name in spatial_aliases
        actions = []
        for target in alias_chain(name):
            sid, delay, _ = layer(target, spatial)
            actions.append(play_action(("world/" if spatial else "player/") + target, sid, delay))
        if actions:
            write_event(stem, actions)
            refs[name] = "sounds/" + stem

    first = h.fnv1_32("first_person")
    third = h.fnv1_32("third_person")
    for owner, world in sorted(set(locality_pairs)):
        o_ok = owner if owner in refs else ""
        w_ok = world if world in refs else ""
        if not (o_ok or w_ok):
            continue
        name = f"locality_{o_ok.lower()}__{w_ok.lower()}"
        layers_by_delay = defaultdict(list)
        for spatial, alias in ((False, o_ok), (True, w_ok)):
            for target in alias_chain(alias):
                layers_by_delay[resolved(target)[0].delay_ms].append((spatial, target))
        actions = []
        for delay, entries in sorted(layers_by_delay.items()):
            key = f"{name}/{delay}"
            switch_id = canonical_id("container", bank_key, key)
            groups = {first: [], third: []}
            for spatial, target in entries:
                child, _, _ = layer(target, spatial, switch_id)
                groups[third if spatial else first].append(child)
            children = tuple(groups[first] + groups[third])
            node = h.SwitchContainer(switch_id, h.authored_node(h.fnv1_32("Player_Weapon")),
                                     0, h.fnv1_32("locality"), third, 0,
                                     children, tuple((k, tuple(v)) for k, v in groups.items()),
                                     tuple(h.SwitchParam(i, 0, 1, 0, 0) for i in children))
            put(6, h.serialize_switch_container(node), switch_id)
            actions.append(play_action(key, switch_id, delay))
        write_event(name, actions)
        refs[owner, world] = "sounds/" + name
    didx, data = bytearray(), bytearray()
    for ident, wem in sorted(media.items()):
        data.extend(bytes((-len(data)) % 16))
        didx.extend(struct.pack("<3I", ident, len(data), len(wem)))
        data.extend(wem)
    hirc = struct.pack("<I", len(objects)) + b"".join(h.hirc_object(t, b) for t, b in objects.values())
    raw = b"".join((h.chunk(b"BKHD", struct.pack("<8I", 113, bank_id, 0, 0, 705, 0, 0, 0)),
                    h.chunk(b"DIDX", didx), h.chunk(b"DATA", data), h.chunk(b"HIRC", hirc)))
    if unit:
        unit.write(f"sounds/{unit.key}.bnk", raw)
    else:
        (folder / "weapon.bnk").write_bytes(raw)
    return refs
