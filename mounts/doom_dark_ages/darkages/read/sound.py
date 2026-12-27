"""Read the mounted Wwise 145 event banks and v6 streamed media indexes."""

from dataclasses import dataclass
from functools import cached_property
from pathlib import Path
import struct

from mounts.sdk.doom2016.sound.fnv import fnv1_32

SILENCE_PLUGIN = 0x650002
SINE_PLUGIN = 0x640002
GENERATOR_PARAMETERS = {SILENCE_PLUGIN: 12, SINE_PLUGIN: 16}


class UnavailableSound(ValueError):
    """The source event or its behavior cannot be represented by this converter."""


class Cursor:
    def __init__(self, data):
        self.data, self.offset = data, 0

    def take(self, n):
        if self.offset + n > len(self.data):
            raise ValueError("Truncated Wwise record")
        start = self.offset
        self.offset += n
        return self.data[start:self.offset]

    def read(self, fmt):
        return struct.unpack("<" + fmt, self.take(struct.calcsize("<" + fmt)))

    def u8(self):
        return self.read("B")[0]

    def u32(self):
        return self.read("I")[0]

    def var(self):
        val = 0
        for _ in range(5):
            byte = self.u8()
            val = val << 7 | (byte & 127)
            if byte < 128:
                return val
        raise ValueError("Wwise integer is too long")

    def end(self):
        if self.offset != len(self.data):
            raise ValueError("Trailing bytes in Wwise record")


def _props(c, count):
    kinds = list(c.take(c.u8()))
    return {k: c.read("I" * count) for k in kinds}


def _node(c):
    override, effects = c.read("BB")
    if effects:
        c.take(1 + 7 * effects)
    meta_override, metadata = c.read("BB")
    c.take(metadata * 6)
    attachment, bus, parent, priority = c.read("BIIB")
    props, ranges = _props(c, 1), _props(c, 2)
    pos = c.u8()
    spatial = c.u8() if pos & 3 == 3 else 0
    if pos & 3 == 3 and pos >> 5 & 3:
        c.take(5)
        c.take(16 * c.u32())
        c.take(20 * c.u32())
    aux = c.u8()
    if aux & 8:
        c.take(16)
    reflection = c.u32()
    advanced = c.read("BBHBB")
    nprops = c.var()
    for _ in range(nprops):
        c.var()
        c.take(2)
    states = c.var()
    for _ in range(states):
        c.take(5)
        c.take(8 * c.var())
    curves, = c.read("H")
    for _ in range(curves):
        c.take(6)
        c.var()
        c.take(5)
        c.take(12 * c.read("H")[0])
    return {"parent": parent, "bus": bus, "props": props, "ranges": ranges, "effects": effects,
            "metadata": metadata, "positioning": [pos, spatial], "aux": aux, "reflections": reflection,
            "advanced": advanced, "states": states, "curves": curves, "priority": priority}


def object_data(kind, data):
    c = Cursor(data)
    if kind == 4:
        result = {"kind": "event", "actions": [c.u32() for _ in range(c.var())]}
    elif kind == 3:
        typ, target, bus = c.read("HIB")
        props, ranges = _props(c, 1), _props(c, 2)
        if typ not in (0x102, 0x103, 0x403, 0x1E03) or bus:
            raise UnavailableSound(f"Unsupported Wwise action 0x{typ:04x} (bus {bus})")
        result = {"action_type": typ, "target": target, "props": props, "ranges": ranges}
        if typ == 0x403:
            result.update(kind="play", fade=c.u8())
            result["bank"], result["bank_type"] = c.read("II")
        elif typ == 0x1E03:
            result.update(kind="seek", relative=c.u8(), position=c.read("III"), snap=c.u8())
            if c.var():
                raise UnavailableSound("Seek exceptions need a target object mapping")
        else:
            result.update(kind="stop", fade=c.u8())
            result["stop_flags"] = c.u8()
            if c.var():
                raise UnavailableSound("Stop exceptions need a target object mapping")
    elif kind == 2:
        plugin, stream, media, prefetch, bits = c.read("IBIIB")
        if plugin in GENERATOR_PARAMETERS:
            if c.u32() or prefetch or stream:
                raise UnavailableSound("Generator uses additional source data")
        elif plugin & 15 != 1:
            raise UnavailableSound(f"Unsupported source plug-in 0x{plugin:x}")
        result = {"kind": "sound", "plugin": plugin, "stream": stream, "media": media,
                  "prefetch": prefetch, "bits": bits, "node": _node(c)}
    elif kind == 5:
        node = _node(c)
        loops = c.read("Hhh")
        transition = c.read("fff")
        settings = c.read("HBBBB")
        children = [c.u32() for _ in range(c.u32())]
        playlist = [c.read("Ii") for _ in range(c.read("H")[0])]
        if not children or {i for i, _ in playlist} != set(children):
            raise UnavailableSound("Incomplete random/sequence container playlist")
        result = {"kind": "container", "node": node, "loops": loops, "transition": transition,
                  "settings": settings, "children": children, "playlist": playlist}
    elif kind == 6:
        node = _node(c)
        group_type, group_id, default_switch, continuous = c.read("BIIB")
        children = [c.u32() for _ in range(c.u32())]
        groups = [(c.u32(), [c.u32() for _ in range(c.u32())]) for _ in range(c.u32())]
        params = [c.read("IBBII") for _ in range(c.u32())]
        if any(child not in children for _, group in groups for child in group) or any(p[0] not in children for p in params):
            raise UnavailableSound("Switch references a child outside its container")
        result = {"kind": "switch", "node": node, "group_type": group_type, "group_id": group_id,
                  "default_switch": default_switch, "continuous": continuous, "children": children,
                  "groups": groups, "params": params}
    elif kind == 7:
        result = {"kind": "mixer", "node": _node(c), "members": [c.u32() for _ in range(c.u32())]}
    elif kind == 17:
        plugin = c.u32()
        params = bytes(c.take(c.u32()))
        if GENERATOR_PARAMETERS.get(plugin) != len(params) or c.u8():
            raise UnavailableSound(f"Unsupported Wwise generator settings for 0x{plugin:x}")
        curves = []
        for _ in range(c.read("H")[0]):
            control, control_type, accumulation = c.read("IBB")
            parameter = c.var()
            curve, scaling, count = c.read("IBH")
            if control_type != 4 or not 1 <= accumulation <= 3 or parameter > 255:
                raise UnavailableSound("Generator requires an unsupported control input")
            curves.append((control, accumulation, parameter, curve, scaling, [c.read("III") for _ in range(count)]))
        if c.u32():
            raise UnavailableSound("Generator supplies initial state overrides")
        result = {"kind": "fx_custom", "plugin": plugin, "parameters": params, "curves": curves}
    elif kind == 20:
        props, ranges = _props(c, 1), _props(c, 2)
        if c.read("H")[0] or any(prop > 16 for prop in (*props, *ranges)):
            raise UnavailableSound("Envelope has unsupported controls or properties")
        result = {"kind": "envelope", "props": props, "ranges": ranges}
    elif kind == 14:
        height, cone = c.read("BB")
        angles = c.read("5I") if cone & 1 else None
        selectors = c.read("19b")
        curves = []
        for _ in range(c.u8()):
            scaling, count = c.read("BH")
            curves.append((scaling, [c.read("ffI") for _ in range(count)]))
        if c.read("H")[0]:
            raise UnavailableSound("Attenuation has RTPC curves")
        result = {"kind": "attenuation", "height": height, "cone": angles, "selectors": selectors, "curves": curves}
    else:
        raise UnavailableSound(f"Unsupported Wwise hierarchy type {kind}")
    c.end()
    return result


@dataclass(frozen=True)
class Media:
    path: Path
    offset: int
    size: int

    def read(self):
        with self.path.open("rb") as src:
            src.seek(self.offset)
            data = src.read(self.size)
        if len(data) < 12 or data[:4] != b"RIFF" or data[8:12] != b"WAVE" or int.from_bytes(data[4:8], "little") + 8 != len(data):
            raise ValueError(f"Invalid WEM in {self.path.name} at {self.offset}")
        return data


def media_index(path):
    length = path.stat().st_size
    with path.open("rb") as src:
        version, end, start = struct.unpack("<3I", src.read(12))
        if version != 6 or not 12 <= start <= end < length:
            raise ValueError(f"Invalid v6 SND header in {path.name}")
        src.seek(start + 8)
        count, = struct.unpack("<I", src.read(4))
        if start + 12 + 32 * count != end + 8:
            raise ValueError(f"Invalid media table size in {path.name}")
        rows = {}
        for _, media, size, offset, _, _, _ in struct.iter_unpack("<Q6I", src.read(32 * count)):
            if not size or offset + size > length:
                raise ValueError(f"Invalid media bounds for {media} in {path.name}")
            row = Media(path, offset, size)
            if media in rows and rows[media] != row:
                raise ValueError(f"Conflicting media records for {media} in {path.name}")
            rows[media] = row
        return rows


class SoundBanks:
    def __init__(self, directory):
        directory = Path(directory)
        data = (directory / "Titan.pck").read_bytes()
        p = Cursor(data)
        tag, header_len, version, languages, files, streams, external = p.read("4s6I")
        if tag != b"AKPK" or version != 1 or 20 + sum((languages, files, streams, external)) != header_len:
            raise ValueError("Invalid Wwise AKPK directory")
        language_data = p.take(languages)
        self.languages = {}
        for offset, language in struct.iter_unpack("<II", language_data[4:4 + 8 * int.from_bytes(language_data[:4], "little")]):
            self.languages[language] = language_data[offset:].decode("utf-16-le").split("\0", 1)[0]
        count = p.u32()
        if count * 20 + 4 != files:
            raise ValueError("Invalid Wwise bank count")
        self.banks = {}
        self.by_language = {}
        for bank, block, size, offset, lang in (p.read("5I") for _ in range(count)):
            start = block * offset
            if start < header_len + 8 or start + size > len(data):
                raise ValueError(f"Invalid bank bounds for {bank}")
            body = memoryview(data)[start:start + size]
            self.by_language[bank, lang] = body
            if not lang:
                self.banks[bank] = body
        self.event_locations = None
        self.media = {}
        patches = sorted(directory.glob("SFX_patch_*.snd"), key=lambda q: int(q.stem.rsplit("_", 1)[1]))
        for path in (directory / "SFX.snd", *patches):
            self.media.update(media_index(path))

    @staticmethod
    def _objects(bank, bank_id):
        c = Cursor(bank)
        objects = {}
        while c.offset < len(bank):
            tag, n = c.read("4sI")
            section = Cursor(c.take(n))
            if tag == b"BKHD":
                if section.read("II") != (145, bank_id):
                    raise ValueError("Invalid Dark Ages bank identity or version")
            if tag == b"HIRC":
                for _ in range(section.u32()):
                    kind, n, obj = section.read("BII")
                    if n < 4:
                        raise ValueError("Invalid HIRC object table")
                    record = kind, section.take(n - 4)
                    objects[obj] = record if objects.get(obj, record) == record else None
                section.end()
        return objects

    def objects(self, event_id):
        bank = self.banks.get(event_id)
        if bank is not None:
            return self._objects(bank, event_id)
        if self.event_locations is None:
            self.event_locations = {}
            for (key, language), raw in self.by_language.items():
                for event, obj in self._objects(raw, key).items():
                    if obj and obj[0] == 4:
                        self.event_locations.setdefault(event, []).append((key, language))
        locations = self.event_locations.get(event_id, ())
        neutral = [key for key, language in locations if language == 0]
        if len(neutral) == 1:
            return self._objects(self.banks[neutral[0]], neutral[0])
        if locations:
            langs = sorted({self.languages[lang] for _, lang in locations})
            raise UnavailableSound("Event has variant banks for " + ", ".join(langs))
        raise UnavailableSound("No Event object in any mounted Wwise bank or language")

    @cached_property
    def output_buses(self):
        buses = {}
        for ident, record in self.objects(fnv1_32("Init")).items():
            if not record or record[0] != 8:
                continue
            c = Cursor(record[1])
            parent = c.u32()
            if not parent:
                c.u32()  # Master audio device.
            props = _props(c, 1)
            gain = sum(struct.unpack("<f", struct.pack("<I", props[key][0]))[0]
                       for key in (0, 5) if key in props)
            buses[ident] = parent, gain
        return buses

    @cached_property
    def shared_objects(self):
        shared = {}
        for key, bank in self.banks.items():
            for ident, record in self._objects(bank, key).items():
                previous = shared.setdefault(ident, record)
                if previous == record:
                    continue
                if previous and record and previous[0] == record[0] == 7:
                    # Event banks store the same actor mixer with different subsets of its children.
                    try:
                        if object_data(*previous)["node"] == object_data(*record)["node"]:
                            continue
                    except ValueError:
                        pass
                shared[ident] = None
        return shared

    def graph(self, event, missing=None):
        event_id = fnv1_32(event)
        objects = self.objects(event_id)
        def walk(i, visited):
            if i in visited:
                return
            if objects.get(i) is None:
                if self.shared_objects.get(i) is None:
                    reason = "Conflicting records" if i in self.shared_objects else "No record"
                    raise UnavailableSound(f"{reason} for 0x{i:08x} in mounted language-neutral banks")
                objects[i] = self.shared_objects[i]
            try:
                obj = object_data(*objects[i])
            except ValueError as exc:
                raise UnavailableSound(f"Object 0x{i:08x}: {exc}") from exc
            visited[i] = obj
            for child in obj.get("children", ()):
                walk(child, visited)
            if obj["kind"] in ("play", "stop", "seek"):
                walk(obj["target"], visited)
            if obj["kind"] == "fx_custom":
                for control, *_ in obj["curves"]:
                    walk(control, visited)
                    if visited[control]["kind"] != "envelope":
                        raise UnavailableSound("Generator modulation requires a different modulator")
            if obj["kind"] == "sound":
                if obj["plugin"] in GENERATOR_PARAMETERS:
                    walk(obj["media"], visited)
                    if visited[obj["media"]].get("plugin") != obj["plugin"] or visited[obj["media"]]["kind"] != "fx_custom":
                        raise UnavailableSound("Sound source references a different generator")
                elif obj["media"] not in self.media:
                    raise UnavailableSound(f"Stream {obj['media']} missing from SFX containers")
            node = obj.get("node")
            if node:
                parent = node["parent"]
                parent_record = objects.get(parent) or (self.shared_objects.get(parent) if parent else None)
                if parent_record and parent_record[0] == 7:
                    walk(parent, visited)
                if attenuation := node["props"].get(0x46):
                    walk(attenuation[0], visited)
        visited = {}
        walk(event_id, visited)
        retained = []
        for action in visited[event_id]["actions"]:
            branch = {}
            try:
                walk(action, branch)
            except UnavailableSound as exc:
                if missing is None:
                    raise
                missing.append({"action": action, "reason": str(exc)})
            else:
                retained.append(action)
                visited.update(branch)
        if not retained:
            raise UnavailableSound("No complete authored action")
        visited[event_id]["actions"] = retained
        return visited
