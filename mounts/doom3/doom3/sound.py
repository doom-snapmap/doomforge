"""Doom 3 weapon sound shaders to embedded DOOM 2016 events.

Read against the base game's weapon definitions and id-Software/DOOM-3
neo/sound/{snd_shader,snd_emitter,snd_world,snd_system}.cpp. The mapping to
the host's locality switch and sampled falloff curve is an offline inference.
"""

from dataclasses import dataclass
from hashlib import sha256
from io import BytesIO
import math
from pathlib import Path
import re
import struct

import soundfile

from mounts.doom3.doom3.read import uncomment
from mounts.sdk.doom2016.modfolder.authoring import engine_request
from mounts.sdk.doom2016.sound import bank_check
from mounts.sdk.doom2016.sound import hirc_v113 as h
from mounts.sdk.doom2016.sound import wwise_ima_multi as ima
from mounts.sdk.doom2016.sound.ids import canonical_id
from mounts.sdk.doom2016.units import metres_to_units


@dataclass(frozen=True)
class _Shader:
    files: tuple[str, ...]
    near: float
    far: float
    volume: float
    unclamped: bool
    private: bool
    looping: bool
    no_dups: bool
    shakes: float

    @classmethod
    def parse(cls, body):
        # idSoundShader::ParseShader defaults apply even to a bare sample list.
        tokens = re.findall(r'"[^"]*"|\S+', body.lower().replace("\\", "/"))

        def number(key, default):
            return float(tokens[tokens.index(key) + 1]) if key in tokens else default

        files = tuple(t.strip('"') for t in tokens if t.strip('"').endswith((".wav", ".ogg")))
        return cls(files, number("mindistance", 1), number("maxdistance", 10), number("volume", 1),
                   "unclamped" in tokens, "private" in tokens, "looping" in tokens, "no_dups" in tokens,
                   number("shakes", 0))

    def gain(self, owner, fraction=1.0):
        # Default software mix. dB2Scale doubles every six dB. Listener-owned
        # sounds have s_globalFraction gain and bypass distance attenuation.
        level = (0.8 if owner else fraction**2) * 2 ** (self.volume / 6)
        return level if self.unclamped else min(1.0, level)


def _shaders(mount, names):
    shaders = {}
    for path in mount.names:
        is_snd = path.endswith(".sndshd")
        is_def = path.startswith("def/") and path.endswith(".def")
        if not is_snd and not is_def:
            continue
        text = uncomment(mount.text(path))
        pattern = r"([\w.-]+)\s*\{([^{}]*)\}" if is_snd else r"(?m)^\s*sound\s+([\w.-]+)\s*\{([^{}]*)\}"
        for name, body in re.findall(pattern, text):
            if name.lower() in names:
                shaders[name.lower()] = _Shader.parse(body)
    return shaders


def _attenuation(ident, shader):
    """Approximate Doom 3's quadratic world fade in v113's normalized gain curve."""
    if not 0 <= shader.near < shader.far:
        raise ValueError("Doom 3 sound maxDistance must be greater than minDistance.")

    def bits(v):
        return struct.unpack("<I", struct.pack("<f", v))[0]

    points = [h.AttenuationPoint(0, 0, 4)] if shader.near else []
    for step in range(33):
        u = step / 32
        distance = shader.near + u * (shader.far - shader.near)
        level = shader.gain(False, 1 - u) / shader.gain(False)
        points.append(h.AttenuationPoint(bits(metres_to_units(distance)), bits(level - 1), 4))
    curve = h.AttenuationCurve(2, tuple(points))
    return h.Attenuation(ident, None, (0, 0, 0, 255, 255, 255, 255), (curve,))


class _Bank:
    def __init__(self, salt, bank_stem="weapon"):
        self.stem = f"{salt}_{bank_stem}"
        self.bank_id = h.fnv1_32(self.stem)
        self.media = {}
        self.objects = {}
        self.samples = {}

    def put(self, kind, item):
        if item.object_id in self.objects:
            raise ValueError(f"Duplicate Wwise object {item.object_id} in {self.stem}")
        if kind == h.T_SWITCH_CONTAINER:
            body = h.serialize_switch_container(item)
        else:
            body = h.serialize_typed(kind, item)
        self.objects[item.object_id] = h.hirc_object(kind, body)
        return item.object_id

    def sample(self, mount, path):
        if path not in self.samples:
            data = mount.read(path)
            pcm, rate = soundfile.read(BytesIO(data), dtype="int16", always_2d=True)
            if not len(pcm):
                raise ValueError(f"Empty Doom 3 weapon sample {path}")
            wid = canonical_id("wem", self.stem, path)
            if wid in self.media:
                raise ValueError(f"Duplicate Wwise media id for {path}")
            self.media[wid] = ima.build_wem(pcm, rate)
            self.samples[path] = dict(id=wid, rate=rate, frames=len(pcm), channels=pcm.shape[1],
                                      wem_sha256=sha256(self.media[wid]).hexdigest())
        return self.samples[path]["id"]

    def branch(self, name, shader, wems, switch, owner):
        key = name + ("/owner" if owner else "/world")
        bus = h.fnv1_32("Player_Weapon" if owner else "SFX_NPC_Weapon")
        atten = None
        if not owner:
            ident = canonical_id("attenuation", self.stem, key)
            atten = self.put(h.T_ATTENUATION, _attenuation(ident, shader))
        parent = canonical_id("container", self.stem, key) if len(wems) > 1 else switch
        children = []
        for i, wid in enumerate(wems):
            sid = canonical_id("sound", self.stem, f"{key}/{i}")
            node = h.authored_node(bus, atten, parent_id=parent, gain_db=20 * math.log10(shader.gain(owner)),
                                   loop_count=0 if shader.looping else None)
            sound = h.Sound(sid, 0x20001, 0, wid, len(self.media[wid]), 0, node)
            children.append(self.put(h.T_SOUND, sound))
        if len(children) == 1:
            return children[0]
        # Pick one variant per trigger. A looping shader sustains that voice.
        # Wwise's one-item history approximates Doom 3's active-channel no_dups.
        container = h.RandomSequenceContainer(
            parent, h.authored_node(bus, parent_id=switch), 1, 0, 0, 0, 0, 0,
            int(shader.no_dups), 0, 0, 0, 0x12, tuple(children),
            tuple(h.PlaylistItem(child, 50000) for child in children))
        return self.put(h.T_RANDOM_SEQUENCE_CONTAINER, container)

    def event(self, name, shader, wems):
        switch = canonical_id("container", self.stem, name)
        local = (self.branch(name, shader, wems, switch, True),)
        world = () if shader.private else (self.branch(name, shader, wems, switch, False),)
        children = local + world
        third = h.fnv1_32("third_person")
        locality = h.SwitchContainer(
            switch, h.authored_node(h.fnv1_32("Player_Weapon")), 0, h.fnv1_32("locality"), third, 0,
            children, ((h.fnv1_32("first_person"), local), (third, world)),
            tuple(h.SwitchParam(child, 0, 1, 0, 0) for child in children))
        self.put(h.T_SWITCH_CONTAINER, locality)
        action = canonical_id("action", self.stem, name)
        self.put(h.T_ACTION, h.Action(action, h.ACTION_PLAY, switch, 0, 0, 0, 4, self.bank_id))
        # The product applies the salt to both event and decl at serve time.
        self.put(h.T_EVENT, h.Event(h.fnv1_32("play_" + name), (action,)))

    def serialize(self):
        index, data = bytearray(), bytearray()
        for wid, wem in sorted(self.media.items()):
            data.extend(bytes(-len(data) % 16))
            index.extend(struct.pack("<III", wid, len(data), len(wem)))
            data.extend(wem)
        # A v113 container needs its children already loaded. Keep insertion order.
        graph = struct.pack("<I", len(self.objects)) + b"".join(self.objects.values())
        return b"".join((h.chunk(b"BKHD", struct.pack("<8I", 113, self.bank_id, 0, 0, 705, 0, 0, 0)),
                         h.chunk(b"DIDX", index), h.chunk(b"DATA", data), h.chunk(b"HIRC", graph)))


def sample_path(mount, path):
    """Doom 3 often names a packaged Ogg file by its WAV source."""
    if path in mount.members:
        return path
    if path.endswith(".wav") and (ogg := path[:-4] + ".ogg") in mount.members:
        return ogg
    raise FileNotFoundError(f"No mounted Doom 3 recording for {path}")


def write_sounds(mount, shaders: set[str], folder: Path, salt: str, *, bank_stem: str = "weapon") -> tuple[dict[str, str], dict]:
    """Return author references keyed by exact caller spelling and a conversion receipt."""
    names = {s.lower() for s in shaders if s}
    definitions = _shaders(mount, names)
    bank = _Bank(salt, bank_stem)
    events, residuals, silent = {}, [], []
    for key in sorted(names):
        if key not in definitions or not re.fullmatch(r"[a-z0-9_-]+", key):
            residuals.append(f"Unresolved Doom 3 sound shader {key}.")
            continue
        shader = definitions[key]
        if not shader.files:
            silent.append(key)
            continue
        files = []
        for path in shader.files:
            try:
                files.append(sample_path(mount, path))
            except FileNotFoundError:
                residuals.append(f"{key} is missing sample {path}.")
        if not files:
            residuals.append(f"{key} has no playable samples.")
            continue
        name = "d3_" + key
        bank.event(name, shader, [bank.sample(mount, path) for path in files])
        events[key] = dict(ref="sounds/" + name, samples=files, looping=shader.looping, private=shader.private,
                           avoid_repeat=shader.no_dups, distance_m=[shader.near, shader.far],
                           volume=shader.volume, unclamped=shader.unclamped, source_shakes=shader.shakes)
    raw = bank.serialize() if events else b""
    bank_rel = f"sounds/{bank_stem}.bnk"
    if events:
        out = folder / "sounds"
        out.mkdir(parents=True, exist_ok=True)
        (out / f"{bank_stem}.bnk").write_bytes(raw)
        for event in events.values():
            (folder / (event["ref"] + ".decl")).write_text(
                '{\n\tinherit = "default";\n\tedit = {\n\t}\n}\n', encoding="ascii", newline="\n")
    refs = {s: events[s.lower()]["ref"] for s in sorted(shaders) if s.lower() in events}
    return refs, dict(bank=bank_rel if events else None, bytes=len(raw),
                      samples=bank.samples, events=events, residuals=residuals, silent=silent)


def verify_sounds(folder: Path, report: dict, salt: str, *, bank_stem: str = "weapon",
                  allow_residuals: bool = False) -> list[str]:
    """Re-read author events with the independent bank checker before serving."""
    issues = [] if allow_residuals else list(report["residuals"])
    if not report["events"]:
        return issues or [f"No {bank_stem} sounds were recorded."]
    try:
        path = f"sounds/{bank_stem}.bnk"
        bank = bank_check.parse_bank((folder / path).read_bytes())
        bank_id = bank_check.fnv1(Path(engine_request(salt, path)).stem)
        if bank["bkhd"][:2] != (113, bank_id):
            issues.append(f"The {bank_stem} bank version or mod salt does not match.")
        graph, media = bank["objs"], bank["media"]
        seen = set()
        for ident, item in graph.items():
            for child in item.get("children", ()):
                if child not in seen or graph[child]["parent"] != ident:
                    issues.append(f"Sound container {ident} cannot load child {child}.")
            seen.add(ident)

        reached = set()
        for shader, event in report["events"].items():
            name = "d3_" + shader
            if event["ref"] != "sounds/" + name or not (folder / "sounds" / (name + ".decl")).is_file():
                issues.append(f"Missing sound declaration for {shader}.")
            action_id, = graph[bank_check.fnv1("play_" + name)]["actions"]
            action = graph[action_id]
            switch = graph[action["target"]]
            if action["bank"] != bank_id or switch["group"] != bank_check.fnv1("locality"):
                issues.append(f"Wrong bank or listener switch for {shader}.")
            expected = [report["samples"][p]["id"] for p in event["samples"]]
            for perspective in ("first_person", "third_person"):
                children = switch["switch"][bank_check.fnv1(perspective)]
                local = perspective == "first_person"
                if not local and event["private"]:
                    if children:
                        issues.append(f"Private sound {shader} has a world voice.")
                    continue
                child, = children
                leaves = graph[child].get("playlist", [child])
                sources = [graph[leaf]["source"] for leaf in leaves]
                if sources != expected:
                    issues.append(f"Wrong sample list for {perspective} {shader}.")
                reached.update(sources)
                for leaf in leaves:
                    voice = graph[leaf]
                    bus = bank_check.fnv1("Player_Weapon" if local else "SFX_NPC_Weapon")
                    if voice["bus"] != bus or (not local and graph[voice["att"]]["type"] != 14):
                        issues.append(f"Wrong bus or attenuation for {perspective} {shader}.")
                    if voice["size"] != len(media[voice["source"]]):
                        issues.append(f"Wrong embedded media length for {shader}.")
        if reached != media.keys():
            issues.append("The weapon sound bank contains unreachable or missing media.")
        for path, sample in report["samples"].items():
            wem = media[sample["id"]]
            info = bank_check.wem_info(wem)
            if (info["codec"] != 2 or info["align"] != 36 * sample["channels"] or
                    info["channels"] != sample["channels"] or info["rate"] != sample["rate"] or
                    info["data"] != ((sample["frames"] + 63) // 64) * info["align"] or
                    sha256(wem).hexdigest() != sample["wem_sha256"]):
                issues.append(f"The embedded sound differs from the conversion of {path}.")
    except (KeyError, OSError, ValueError, struct.error) as exc:
        issues.append(f"Cannot resolve the weapon sound bank or one of its references ({exc}).")
    return issues
