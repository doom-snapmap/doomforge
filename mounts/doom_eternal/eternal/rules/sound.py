"""Port a demon's complete DOOM Eternal sound into one DOOM 2016 (Wwise v113) bank.

Input: the Eternal v135 object closure of the demon's events (``sfx.pck``,
:mod:`doomforge.eternal.read.audio.closure`) and its streamed Ogg Opus or Wwise media
(``sfx.snd`` plus ``sfx_patch_N.snd``, newest copy first).  Output, for one
Snapmap+ mod salt:

* ``sound/soundbanks/pc/<salt>_<owner>.bnk``: every event rebuilt object for
  object: Play, Stop and Seek actions with their delay, fade and probability
  properties; Sound, RanSeq (random and sequence), Switch and ActorMixer nodes
  with their volume, pitch, filter, priority, loop, initial-delay properties and
  randomisation ranges; 3D positioning and attenuation curves (metres to
  units); routing onto DOOM 2016 buses; source media decoded and re-encoded
  as Wwise IMA ADPCM (the codec every shipped DOOM 2016 sound uses) at its own
  rate and channel count.  The sound decl of Eternal event ``e`` is
  ``mods/<salt>/e_<salt>`` and the engine resolves it to the bank event
  ``play_e_<salt>`` (``play_play_x_<salt>``; ``stop_x`` becomes
  ``play_stop_x_<salt>`` carrying its Stop actions, because a decl name always
  resolves to a ``play_`` event).
* ``generated/decls/sound/mods/<salt>/<event>_<salt>.decl``: one sound decl per
  event, the shipped shape (``inherit = "default"``).
* ``sound_events.json``: the event name table (Eternal name -> decl, event, id).
* ``sound_port.json``: the manifest: ids, media, every fidelity residual (what
  the 2016 engine cannot express and the construction used), the calibration.

Everything Eternal-only is listed in the residual ledger, never dropped
silently.  Text outputs can also be written with the ``{{salt}}`` token for the
one-shape emitter, but the bank binary hashes its names and must be built with
the real salt.
"""

from __future__ import annotations

import argparse
import hashlib
import io
import json
import math
import pathlib
import re
import struct
import subprocess
import tempfile
from collections import Counter
from functools import cached_property

import numpy as np
import soundfile as sf

from mounts.sdk.core.paths import scratch
from mounts.doom_eternal.eternal.read.audio import graph as G
from mounts.doom_eternal.eternal.read.audio.closure import build_closure
from mounts.sdk.doom2016.sound import hirc_v113 as h
from mounts.sdk.doom2016.sound import wwise_ima_multi as ima
from mounts.sdk.doom2016.sound.fnv import fnv1_32

SALT_TOKEN = "{{salt}}"
SALT_RE = re.compile(r"^[a-z][a-z0-9]{7}$")
from mounts.sdk.doom2016.units import UNITS_PER_METRE
PEAK_CEILING = 0.999
PROJECT_ID = 705

# --------------------------------------------------------------- mappings

# Eternal bus (v135 id, name where its FNV-1 is known) -> DOOM 2016 bus id (Init.bnk).
EFFECTS_BUS = 1942696649       # Eternal's "effects" bus: where a bus without a row or a mapped ancestor goes
BUS_MAP = {
    2609808943: (2609808943, "world", "World"),
    1942696649: (4114401283, "effects", "SFX_FX"),
    1316910230: (1698602390, "impacts", "SFX_Impacts"),
    886741936: (1698602390, "gore", "SFX_Impacts"),
    1192527086: (4114401283, "(under 512553198)", "SFX_FX"),
    3443334954: (4114401283, "(under 512553198)", "SFX_FX"),
    # demon roles follow DOOM 2016's own Baron (AI branch of its player/AI switch): vocals and melee
    # whoosh -> SFX_NPC_Weapon, footsteps -> SFX_Ambient (459670435)
    3858746980: (1567497457, "monsters", "SFX_NPC_Weapon"),
    1213002874: (1567497457, "(monsters child: vocals)", "SFX_NPC_Weapon"),
    3414193464: (459670435, "monster movement", "SFX_Ambient"),
    1812909925: (1567497457, "monster_projectile", "SFX_NPC_Weapon"),
    13776098: (992806370, "explosion", "SFX_Explosion"),
    3143486128: (992806370, "explosion_dynamic", "SFX_Explosion"),
    1373495318: (992806370, "ai_explosions", "SFX_Explosion"),
    1467963052: (1625387345, "weapons", "Player_Weapon"),
    3208241451: (1625387345, "melee", "Player_Weapon"),
    2925202918: (1069431850, "player_suit", "Player"),
    2989821603: (1541552356, "glory_kill", "SFX_Player_Glorykill"),
    1786804762: (3343915187, "damage", "SFX_player_impact"),
    2567819017: (1551306167, "(special_comms_player child)", "UI"),
    1551306167: (1551306167, "ui", "UI"),
}

# Eternal buses whose emitters are the local 1P player (weapon, suit, UI). In Eternal these nodes carry a
# distance -> PositioningTypeBlend RTPC that stays 0% (2D stereo) at 0..5-10 m for the local player and only
# blends to 3D for distant Battlemode listeners. DOOM 2016 Wwise v113 has no 2D/3D blend, and stock DOOM 2016
# 1P weapon sounds (doom_weapon_sp.bnk) use 2D positioning (0xC3) with no attenuation.
PLAYER_LOCAL_BUSES = frozenset({
    1467963052,  # weapons -> Player_Weapon
    2925202918,  # player_suit -> Player
    1551306167,  # ui -> UI
})


def node_prop_v113(pid: int) -> int | None:
    """v135 AkPropID -> v113 AkPropID (wwiser AkPropID_128 / AkPropID_113)."""
    if pid <= 5:
        return pid
    if pid == 6:
        return 0x21          # MakeUpGain
    if pid in (7, 8, 9, 10):
        return pid - 1       # Priority, PriorityDistanceOffset, Feedback*
    if 0x0B <= pid <= 0x21:
        return pid - 1       # MuteRatio .. HDRActiveRange
    if 0x22 <= pid <= 0x3B:
        return pid           # LoopStart .. InitialDelay (Loop 0x3A)
    return None              # aux LPF/HPF, AttenuationID, PositioningTypeBlend, ReflectionBusVolume


PROP_NAMES_V135 = {0: "Volume", 2: "Pitch", 3: "LPF", 4: "HPF", 6: "MakeUpGain", 7: "Priority",
                   8: "PriorityDistanceOffset", 0x0E: "CenterPCT", 0x0F: "DelayTime", 0x10: "TransitionTime",
                   0x11: "Probability", 0x17: "GameAuxSendVolume", 0x3A: "Loop", 0x3B: "InitialDelay",
                   0x46: "AttenuationID", 0x47: "PositioningTypeBlend"}


def f32(raw: bytes) -> float:
    return struct.unpack("<f", raw)[0]


def word(raw: bytes) -> int:
    return struct.unpack("<I", raw)[0]


def fword(value: float) -> int:
    return struct.unpack("<I", struct.pack("<f", value))[0]


# --------------------------------------------------------------- naming

def event_rest(name: str) -> str:
    """The salted name keeps the whole Eternal event name: play_x_<salt>, stop_x_<salt> (the one-shape
    token convention, sound events `<event>_{{salt}}`)."""
    return name.lower()


def salted_event(name: str, salt: str) -> str:
    return f"play_{event_rest(name)}_{salt}"


def decl_name(name: str, salt: str) -> str:
    return f"mods/{salt}/{event_rest(name)}_{salt}"


def engine_event_for_decl(decl: str) -> str:
    """The 13954591 decl-name -> event-name converter (lane P6, 0x141687210)."""
    n = decl
    if (n.startswith("play_") or n.startswith("stop_")) and "/" not in n:
        return n
    n = n.lower().replace("\\", "/").rsplit("/", 1)[-1]
    if "." in n:
        n = n.rsplit(".", 1)[0]
    return "play_" + n


def bank_stem(salt: str, owner: str) -> str:
    stem = f"{salt}_{owner}"
    low = stem.lower()
    if any(t in low for t in ("_sp", "_snapmaps", "initial")) or low == "init" or not re.fullmatch(r"[a-z0-9_]+", low):
        raise ValueError(f"bank stem {stem!r} breaks the product's bank rule")
    return stem


SOUND_DECL = '{\n\tinherit = "default";\n\tedit = {\n\t}\n}\n'


def decl_path(event: str, salt: str) -> str:
    return f"generated/decls/sound/{decl_name(event, salt)}.decl"


# --------------------------------------------------------------- media

def _container_fingerprint(containers):
    signature = hashlib.sha256()
    for name, data in containers:
        signature.update(name.encode("utf-8") + b"\0" + hashlib.sha256(data).digest())
    return signature.hexdigest()


class _SoundContainers(tuple):
    @cached_property
    def fingerprint(self):
        return _container_fingerprint(self)


def snd_containers(pc: pathlib.Path, stem: str = "sfx") -> tuple[tuple[str, bytes], ...]:
    if not re.fullmatch(r"[\w()-]+", stem):
        raise ValueError(f"invalid media stem {stem!r}")
    patches = sorted((int(m.group(1)), p) for p in pc.glob(f"{stem}_patch_*.snd")
                     if (m := re.fullmatch(re.escape(stem) + r"_patch_(\d+)\.snd", p.name)))
    order = [p for _n, p in sorted(patches, reverse=True)] + [pc / f"{stem}.snd"]
    return _SoundContainers((p.name, p.read_bytes()) for p in order)


def resolve_media(containers, source_id: int, index: dict | None = None, *, framing="ogg_opus") -> tuple[str, bytes, int]:
    """Resolve in patch order. A cached record is valid for one ordered set of source containers."""
    fingerprint = None
    if index is not None:
        fingerprint = (containers.fingerprint if isinstance(containers, _SoundContainers)
                       else _container_fingerprint(containers))
        cached = index.get(str(source_id))
        if isinstance(cached, list) and len(cached) == 6 and cached[5] == fingerprint:
            name, off, length, pcm, record, _ = cached
            data = dict(containers).get(name, b"")
            if 0 <= record <= len(data) - 32 and 0 < off <= len(data) - length and length > 0:
                identity = struct.unpack_from("<4I", data, record + 16)
                if identity == (source_id, length, off, pcm):
                    payload = data[off:off + length]
                    if G._payload_matches_framing(payload, framing):
                        return name, payload, pcm
    for name, data in containers:
        try:
            media = G.resolve_snd_media(data, source_id, codec_framing=framing)
        except G.EternalAudioError:
            continue
        if index is not None:
            index[str(source_id)] = [name, media.payload_offset, media.payload_length, media.pcm_size,
                                     media.record_offset, fingerprint]
        return name, data[media.payload_offset:media.payload_offset + media.payload_length], media.pcm_size
    raise LookupError(f"source {source_id} is in no selected media container")


def decode_opus(payload: bytes) -> tuple[np.ndarray, int]:
    x, sr = sf.read(io.BytesIO(payload), dtype="float32", always_2d=True)
    return x, sr


def decode_wem(payload: bytes) -> tuple[np.ndarray, int]:
    """Decode one original Wwise stream, preserving the unclipped samples and original length."""
    from mounts.sdk.core.checkout import local_input
    from mounts.sdk.doom2016.sound.export_helper import find_vgmstream

    decoder = find_vgmstream() or local_input("tools/sound/bin/vgmstream-cli.exe")
    if not pathlib.Path(decoder).is_file():
        raise FileNotFoundError("Wwise source media requires vgmstream-cli in tools/sound/bin or VGMSTREAM")
    with tempfile.TemporaryDirectory(dir=scratch()) as tmp:
        source = pathlib.Path(tmp) / "source.wem"
        wave = source.with_suffix(".wav")
        source.write_bytes(payload)
        result = subprocess.run([str(decoder), "-i", "-w", "-o", str(wave), str(source)], capture_output=True)
        if result.returncode or not wave.is_file():
            raise ValueError("vgmstream could not decode the Wwise source: " +
                             (result.stderr or result.stdout).decode(errors="replace").strip())
        return sf.read(wave, dtype="float32", always_2d=True)


def rms_dbfs(x: np.ndarray) -> float:
    p = float(np.mean(np.asarray(x, dtype=np.float64) ** 2))
    return 10 * math.log10(p) if p > 0 else -200.0


def to_pcm16(x: np.ndarray) -> tuple[np.ndarray, float]:
    """Float media -> int16 under the peak ceiling; returns the dB the scale removed."""
    peak = float(np.max(np.abs(x))) if x.size else 0.0
    scale = 1.0
    if peak > PEAK_CEILING:
        scale = PEAK_CEILING / peak
    pcm = np.clip(np.round(x * scale * 32767.0), -32768, 32767).astype(np.int16)
    return pcm, (-20 * math.log10(scale) if scale != 1.0 else 0.0)


def build_pcm_wem(pcm: np.ndarray, sample_rate: int) -> bytes:
    """16-bit PCM wem (WAVE_FORMAT_EXTENSIBLE, Wwise codec id 1).  The 13954591 source
    factory hard-wires codec 1 to its PCM sources, but no shipped DOOM 2016 sound uses
    it, so this route is unproven in the engine (live check listed in the TY7 report)."""
    ch = pcm.shape[1]
    align = 2 * ch
    fmt = struct.pack("<HHIIHHH", 0xFFFE, ch, sample_rate, sample_rate * align, align, 16, 6)
    fmt += struct.pack("<HI", 16, ima.CHANNEL_MASKS[ch])
    payload = pcm.astype("<i2").tobytes()
    body = (b"WAVE" + b"fmt " + struct.pack("<I", len(fmt)) + fmt
            + b"data" + struct.pack("<I", len(payload)) + payload)
    return b"RIFF" + struct.pack("<I", len(body)) + body


# --------------------------------------------------------------- switch flattening (G7)

# Preferred switch value names when a Switch container has no explicit override and no default branch.
PREFERRED_SWITCH_NAMES = ("none", "default", "player", "first_person", "1p", "modern")
PREFERRED_SWITCH_IDS = tuple(fnv1_32(n) for n in PREFERRED_SWITCH_NAMES)


def select_switch_branch(
    obj: dict,
    kept_fn,
    switch_choices: dict[int, int] | None = None,
) -> tuple[int | None, list[int], list[dict], str]:
    """Deterministically select one player/default branch of a Wwise Switch container.

    Rule (keyed on Wwise Switch ``group_id``, ``default_switch``, and ``switch_groups``):
    1. Explicit ``switch_choices[group_id]`` when present with at least one kept child.
    2. The container's authored ``default_switch`` when present with at least one kept child.
    3. First match in :data:`PREFERRED_SWITCH_IDS` (``none``, ``default``, ``player``,
       ``first_person``, ``1p``, ``modern``) with at least one kept child.
    4. First branch in ``switch_groups`` with at least one kept child.
    5. Direct ``children`` fallback when ``switch_groups`` is empty.

    Returns ``(selected_switch_id, selected_children, skipped_branches, reason)``.
    """
    groups = [(int(sw), [int(c) for c in nodes if kept_fn(c)]) for sw, nodes in obj.get("switch_groups", ())]
    gid = int(obj.get("group_id", 0))
    chosen_sw: int | None = None
    chosen_children: list[int] = []
    reason = ""

    if switch_choices and gid in switch_choices:
        want = int(switch_choices[gid])
        for sw, nodes in groups:
            if sw == want and nodes:
                chosen_sw, chosen_children, reason = sw, nodes, "explicit switch choice"
                break

    if chosen_sw is None:
        default_sw = int(obj.get("default_switch", 0))
        for sw, nodes in groups:
            if sw == default_sw and nodes:
                chosen_sw, chosen_children, reason = sw, nodes, "default switch branch"
                break

    if chosen_sw is None:
        for pref in PREFERRED_SWITCH_IDS:
            for sw, nodes in groups:
                if sw == pref and nodes:
                    chosen_sw, chosen_children, reason = sw, nodes, "preferred player/default switch branch"
                    break
            if chosen_sw is not None:
                break

    if chosen_sw is None:
        for sw, nodes in groups:
            if nodes:
                chosen_sw, chosen_children, reason = sw, nodes, "first non-empty switch branch"
                break

    if chosen_sw is None:
        chosen_children = [int(c) for c in obj.get("children", ()) if kept_fn(c)]
        reason = "direct children fallback (no switch groups)"

    selected_set = set(chosen_children)
    skipped = []
    for sw, nodes in groups:
        if sw == chosen_sw:
            continue
        unique_skipped = [c for c in nodes if c not in selected_set]
        skipped.append({"switch_id": sw, "children": nodes, "pruned_children": unique_skipped})
    return chosen_sw, chosen_children, skipped, reason


def flatten_closure_switches(
    closure,
    switch_choices: dict[int, int] | None = None,
) -> tuple[list[dict], set[int]]:
    """Flatten every Wwise Switch container in ``closure`` to its selected player/default branch.

    Mutates switch objects in place (setting ``_flattened_switch = True`` and restricting
    ``children`` to the selected branch) and returns ``(records, pruned_ids)`` where ``pruned_ids``
    are descendant nodes only reachable through skipped switch branches."""
    objs = closure.objects
    records: list[dict] = []
    choices = {int(k): int(v) for k, v in (switch_choices or {}).items()}
    for oid in sorted(objs):
        o = objs[oid]
        if o.get("kind") != "switch":
            continue
        chosen_sw, chosen_children, skipped, reason = select_switch_branch(
            o, lambda cid: cid in objs, choices
        )
        o["children"] = list(chosen_children)
        o["_flattened_switch"] = True
        o["_selected_switch"] = chosen_sw
        records.append({
            "switch_id": oid,
            "group_type": o.get("group_type", 0),
            "group_id": o.get("group_id", 0),
            "default_switch": o.get("default_switch", 0),
            "selected_switch": chosen_sw,
            "selected_children": list(chosen_children),
            "skipped_branches": skipped,
            "reason": reason,
        })

    if not records:
        return [], set()

    # Recompute reachability from all events after flattening so nodes exclusive to skipped
    # switch branches are pruned cleanly (never pulling unused branch media into the bank).
    reachable: set[int] = set()
    stack: list[int] = []
    for eid in closure.events.values():
        ev = objs.get(eid)
        if not ev:
            continue
        for aid in ev.get("actions", ()):
            act = objs.get(aid)
            if act and act.get("target") and not act.get("is_bus"):
                stack.append(act["target"])
    while stack:
        nid = stack.pop()
        if nid in reachable or nid not in objs:
            continue
        reachable.add(nid)
        o = objs[nid]
        parent = o.get("node", {}).get("parent", 0)
        if parent and parent in objs and parent not in reachable:
            stack.append(parent)
        for ch in o.get("children", ()):
            if ch in objs and ch not in reachable:
                stack.append(ch)
    pruned = {
        oid for oid, o in objs.items()
        if o.get("kind") in Port.NODE_KINDS and oid not in reachable
    }
    return records, pruned


# --------------------------------------------------------------- translation

class Port:
    def __init__(self, salt: str, owner: str, closure, stock_ids: set[int], stock_events: set[int],
                 trims: dict | None = None):
        if not SALT_RE.fullmatch(salt):
            raise ValueError("salt must match [a-z][a-z0-9]{7}")
        self.salt, self.owner, self.c = salt, owner, closure
        self.stem = bank_stem(salt, owner)
        self.bank_id = fnv1_32(self.stem)
        self.stock_ids = stock_ids
        self.stock_events = stock_events
        self.ids: dict[tuple[str, int], int] = {}
        self.used: dict[int, str] = {}
        self.residuals: list[dict] = []
        self.media_jobs: dict[int, int] = {}    # eternal source id -> wem id
        self.sines: dict[int, int] = {}         # eternal sine source id -> new source id
        self.attenuations: dict[int, int] = {}  # eternal attenuation id -> new id
        self.declip: dict[int, float] = {}      # eternal source id -> dB restored on its Sound
        self.trims = trims or {}                # eternal bus id (str) or "default" -> dB
        self.trim_applied: dict[int, float] = {}
        self.dropped: set[int] = set()          # eternal node ids not ported (an unported kind and its subtree)

    NODE_KINDS = frozenset({"sound", "ranseq", "switch", "actor_mixer", "layer"})

    def kept(self, eternal_id: int) -> bool:
        """A node the bank carries: in the closure and not dropped."""
        return eternal_id in self.c.objects and eternal_id not in self.dropped

    def drop(self, eternal_id: int, why: str) -> None:
        """Leave a node of a kind the port does not write out of the bank, with everything below it: the actions
        that target it are dropped with it and its parent plays without it. Never a refusal."""
        stack = [eternal_id]
        while stack:
            i = stack.pop()
            if i in self.dropped or i not in self.c.objects:
                continue
            self.dropped.add(i)
            stack.extend(self.c.objects[i].get("children", []))
        self.residual(f"node {eternal_id}", why, "dropped with the nodes below it; the actions that target them are "
                      "dropped, and the sound plays without them")

    def trim_for_bus(self, bus: int) -> float:
        return float(self.trims.get(str(bus), self.trims.get("default", 0.0)))

    def inherited_trim(self, parent: int) -> float:
        while parent and parent in self.c.objects:
            n = self.c.objects[parent]["node"]
            if n["bus"]:
                return self.trim_for_bus(n["bus"])
            parent = n["parent"]
        return 0.0

    # ids
    def new_id(self, kind: str, eternal_id: int) -> int:
        key = (kind, eternal_id)
        if key in self.ids:
            return self.ids[key]
        salt_n = 0
        while True:
            label = f"{self.salt}:{self.owner}:{kind}:{eternal_id}" + (f":{salt_n}" if salt_n else "")
            nid = fnv1_32(label)
            if nid and nid not in self.used and nid not in self.stock_ids:
                break
            salt_n += 1
        self.used[nid] = label
        self.ids[key] = nid
        return nid

    def event_id(self, name: str) -> int:
        en = salted_event(name, self.salt)
        eid = fnv1_32(en)
        if eid in self.used or eid in self.stock_ids or eid in self.stock_events:
            raise ValueError(f"event {en} collides with id {eid}")
        self.used[eid] = en
        return eid

    def bus_2016(self, bus: int, where: str) -> int:
        """The DOOM 2016 bus of an Eternal bus: its own row of BUS_MAP, else the row of its nearest ancestor in
        Eternal's bus tree (a child bus routes into its parent, so the parent's 2016 bus is where its sound
        belongs), else the effects bus. A bus without a row is never a refusal; the residuals say which row it
        took. Keyed on the banks' own bus objects; checked on two demons (one has three buses without a row)."""
        if bus in BUS_MAP:
            return BUS_MAP[bus][0]
        seen, up = set(), self.c.bus_parents.get(bus, 0)
        while up and up not in seen:
            seen.add(up)
            if up in BUS_MAP:
                self.residual(where, f"Eternal bus {bus} has no DOOM 2016 row",
                              f"routed as its ancestor bus {up} ({BUS_MAP[up][1]}): {BUS_MAP[up][2]}")
                return BUS_MAP[up][0]
            up = self.c.bus_parents.get(up, 0)
        self.residual(where, f"Eternal bus {bus} has no DOOM 2016 row and no ancestor with one",
                      f"routed to the effects bus ({BUS_MAP[EFFECTS_BUS][2]})")
        return BUS_MAP[EFFECTS_BUS][0]

    def residual(self, where: str, what: str, construction: str, **extra) -> None:
        self.residuals.append(dict(where=where, what=what, construction=construction, **extra))

    # node pieces
    def attenuation_of(self, oid: int) -> int:
        """Effective AttenuationID: the node's own property, else the nearest ancestor's."""
        o = self.c.objects.get(oid)
        while o is not None:
            p = o["node"]["props"].get(0x46)
            if p is not None:
                return word(p)
            parent = o["node"]["parent"]
            o = self.c.objects.get(parent) if parent else None
        return 0

    def node(self, o: dict) -> h.NodeBase:
        n = o["node"]
        where = f"{o['kind']} {o['id']}"
        fx = n["fx"]
        for slot in fx["slots"]:
            if slot["rendered"]:
                self.residual(where, "rendered FX slot", "dropped: a rendered effect is already baked into the media")
            else:
                self.residual(where, f"FX share set {slot['fx_id']} (Wwise Meter, plug-in 0x00810003)",
                              "dropped: the Meter only measures the signal to drive a game parameter; it "
                              "changes nothing audible on this node")
        initial_fx = h.InitialFx(0, None, ())
        bus = 0
        if n["bus"]:
            bus = self.bus_2016(n["bus"], where)
        parent = self.new_id("node", n["parent"]) if n["parent"] in self.c.objects else 0
        props, ranged = [], []
        for pid, raw in sorted(n["props"].items()):
            q = node_prop_v113(pid)
            if pid == 0x46:
                continue
            if q is None:
                self.residual(where, f"property {PROP_NAMES_V135.get(pid, hex(pid))} = {f32(raw)}",
                              "no v113 property: kept 3D spatialization (the 2015 runtime has no "
                              "speaker-panning/3D blend)" if pid == 0x47 else "no v113 property: dropped")
                continue
            props.append(h.Property(q, word(raw)))
        for pid, (lo, hi) in sorted(n["ranged"].items()):
            q = node_prop_v113(pid)
            if q is None:
                self.residual(where, f"ranged property {pid:#x}", "no v113 property: dropped")
                continue
            ranged.append(h.RangedProperty(q, word(lo), word(hi)))
        if o["kind"] == "sound" and o["source"]["source_id"] in self.declip:
            restore = self.declip[o["source"]["source_id"]]
            if restore:
                vol = next((p for p in props if p.property_id == 0), None)
                base = struct.unpack("<f", struct.pack("<I", vol.raw_value))[0] if vol else 0.0
                props = [p for p in props if p.property_id != 0] + [h.Property(0, fword(base + restore))]
                props.sort(key=lambda p: p.property_id)
        if n["bus"] and self.trims:
            delta = self.trim_for_bus(n["bus"]) - self.inherited_trim(n["parent"])
            if delta:
                self.trim_applied[o["id"]] = delta
                vol = next((p for p in props if p.property_id == 0), None)
                base = struct.unpack("<f", struct.pack("<I", vol.raw_value))[0] if vol else 0.0
                props = sorted([p for p in props if p.property_id != 0] + [h.Property(0, fword(base + delta))],
                               key=lambda p: p.property_id)
        pos = self.positioning(o, where)
        aux = n["aux"]
        if aux["aux"] or aux["reflections_bus"]:
            self.residual(where, "user aux sends / reflections bus", "dropped: Eternal reverb buses do not exist in 2016")
        aux_v = h.Aux(aux["bits"] & 0x07, ())
        a = n["adv"]
        adv = h.Advanced(a["bits"], a["virtual_queue"], a["max_instances"], a["below_threshold"], a["bits2"])
        st = n["states"]
        if st["groups"] or st["props"]:
            self.residual(where, f"state groups {[g['group_id'] for g in st['groups']]} (cinematic 1838596016, "
                          "player_death 3083087645)",
                          "dropped: DOOM 2016 has no such state group; their default state (None) applies no "
                          "change, which is what the dropped data does in a level that never sets them")
        for r in n["rtpcs"]:
            name = {3483224438: "ambience_pitch", 2901143258: "ambience_volume", 1240670792: "distance"}.get(r["rtpc_id"], str(r["rtpc_id"]))
            if r["rtpc_id"] == 1240670792:
                kept_2d = self._is_near_field_2d(o)
                self.residual(where, f"RTPC {name} -> PositioningTypeBlend",
                              "dropped: the 2015 runtime has no 2D/3D blend; emitted 2D stereo (Eternal's near-field "
                              "1P value)" if kept_2d else
                              "dropped: the 2015 runtime has no 2D/3D blend; the node stays fully 3D-spatialized "
                              "(Eternal's far-field value)",
                              points=r["points"])
            else:
                self.residual(where, f"RTPC {name} (param {r['param_id']})",
                              "dropped: identity curve at the game parameter's Eternal default 0 (STMG) "
                              "gives 0; DOOM 2016 never sets this parameter")
        return h.NodeBase(initial_fx, n["override_attachment"], bus, parent, n["priority_bits"], tuple(props),
                          tuple(ranged), pos, aux_v, adv, (), ())

    def _effective_bus(self, oid: int) -> int:
        o = self.c.objects.get(oid)
        seen: set[int] = set()
        while o is not None and o["id"] not in seen:
            seen.add(o["id"])
            n = o.get("node")
            if not n:
                break
            if n["bus"]:
                return n["bus"]
            parent = n["parent"]
            o = self.c.objects.get(parent) if parent else None
        return 0

    def _bus_is_player_local(self, oid: int) -> bool:
        b = self._effective_bus(oid)
        seen: set[int] = set()
        while b and b not in seen:
            if b in PLAYER_LOCAL_BUSES:
                return True
            seen.add(b)
            b = self.c.bus_parents.get(b, 0)
        return False

    def _is_near_field_2d(self, o: dict) -> bool:
        """True when an Eternal v135 3D-flagged node plays 2D (speaker-panned stereo, no 3D attenuation)
        for the local listener: either statically 2D (PositioningTypeBlend <= 0 with no distance RTPC),
        or routed onto a 1P local-player bus (weapons / player_suit / ui) with near-field PositioningTypeBlend == 0."""
        n = o["node"]
        ptb_raw = n["props"].get(0x47)
        ptb = f32(ptb_raw) if ptb_raw is not None else None
        dist_rtpcs = [r for r in n["rtpcs"] if r["rtpc_id"] == 1240670792 and r["param_id"] == 23]
        if ptb is not None and ptb <= 0.0 and not dist_rtpcs:
            return True
        if not self._bus_is_player_local(o["id"]):
            return False
        if ptb is not None and ptb <= 0.0:
            return True
        for r in dist_rtpcs:
            pts = r.get("points") or ()
            if pts and pts[0][0] <= 0.0 and pts[0][1] <= 0.0:
                return True
        return False

    def positioning(self, o: dict, where: str) -> h.Positioning:
        p = o["node"]["positioning"]
        bits = p["bits"]
        if not bits & 0x01:
            return h.Positioning(0xC0)
        if bits & 0x02:
            if self._is_near_field_2d(o):
                return h.Positioning(0xC3)
            b3 = p["bits_3d"]
            if b3 & 0x30:
                self.residual(where, f"3D hold-emitter/listener bits {b3:#x}", "dropped: not in the v113 3D block")
            if (bits >> 5) & 3:
                self.residual(where, "3D automation (an authored path the sound moves along)",
                              "dropped: the sound plays from its emitter, as a 3D sound without a path")
            spatial = b3 & 0x03
            v_bits = 0xC9 | (0x10 if spatial else 0)
            att = 0
            if b3 & 0x08:
                e_att = self.attenuation_of(o["id"])
                if e_att:
                    att = self.new_id("attenuation", e_att)
                    self.attenuations[e_att] = att
            return h.Positioning(v_bits, 0x01, att)
        panner = (bits >> 2) & 0x03
        return h.Positioning(0xC7 if panner else 0xC3)

    def children(self, o: dict) -> tuple[int, ...]:
        return tuple(self.new_id("node", ch) for ch in o.get("children", []) if self.kept(ch))

    def translate(self, o: dict):
        k = o["kind"]
        oid = self.new_id("node", o["id"])
        if k == "sound":
            s = o["source"]
            if s["plugin_id"] == 0x00640002:
                sid = self.new_id("sine", s["source_id"])
                self.sines[s["source_id"]] = sid
                return 2, h.Sound(oid, 0x00640002, 0, sid, 0, 0, self.node(o), b"")
            wem = self.new_id("media", s["source_id"])
            self.media_jobs[s["source_id"]] = wem
            return 2, ("media_sound", oid, wem, o)
        if k == "ranseq":
            pl = tuple(h.PlaylistItem(self.new_id("node", pid), w & 0xFFFFFFFF) for pid, w in o["playlist"]
                       if self.kept(pid))
            return 5, h.RandomSequenceContainer(
                oid, self.node(o), o["loop_count"], o["loop_mod_min"], o["loop_mod_max"],
                fword(o["transition_time"]), fword(o["transition_mod_min"]), fword(o["transition_mod_max"]),
                o["avoid_repeat"], o["transition_mode"], o["random_mode"], o["mode"], o["bits"],
                self.children(o), pl)
        if k == "switch":
            if o.get("_flattened_switch"):
                # Wwise v113 CAkActorMixer (type 7) is a non-playable grouping node: a Play action
                # targeting an ActorMixer plays nothing. Emit a playable container that preserves
                # NodeBaseParams (bus, parent, volume, attenuation, RTPCs) and plays the selected
                # branch unconditionally without runtime switch/state setup.
                ch = self.children(o)
                if len(ch) == 1:
                    return 5, h.RandomSequenceContainer(
                        oid, self.node(o), 1, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0x12,
                        ch, (h.PlaylistItem(ch[0], 50000),))
                sel_sw = o.get("_selected_switch")
                default_sw = int(o["default_switch"]) if sel_sw is None else int(sel_sw)
                params = tuple(h.SwitchParam(self.new_id("node", p["node"]), p["bits1"], p["bits2"],
                                             p["fade_out"] & 0xFFFFFFFF, p["fade_in"] & 0xFFFFFFFF)
                               for p in o.get("switch_params", ()) if self.kept(p["node"]))
                return 6, h.SwitchContainer(oid, self.node(o), o["group_type"], o["group_id"], default_sw,
                                            0, ch, ((default_sw, ch),), params)
            groups = tuple((sw, tuple(self.new_id("node", n) for n in nodes if self.kept(n)))
                           for sw, nodes in o["switch_groups"])
            params = tuple(h.SwitchParam(self.new_id("node", p["node"]), p["bits1"], p["bits2"],
                                         p["fade_out"] & 0xFFFFFFFF, p["fade_in"] & 0xFFFFFFFF)
                           for p in o["switch_params"] if self.kept(p["node"]))
            self.residual(f"switch {o['id']}", f"state group weapon_audio ({o['group_id']}) drives it",
                          "kept as a state switch with the same group id; DOOM 2016 never sets that group, so it "
                          "plays its default switch, as Eternal does while the state is unset")
            return 6, h.SwitchContainer(oid, self.node(o), o["group_type"], o["group_id"], o["default_switch"],
                                        o["continuous_validation"], self.children(o), groups, params)
        if k == "actor_mixer":
            return 7, h.ActorMixer(oid, self.node(o), self.children(o))
        if k == "layer":
            if o["layers"] or o["continuous_validation"]:
                raise ValueError(f"layer {o['id']}: unsupported crossfade, RTPC or continuous validation")
            return 9, h.PlainLayer(oid, self.node(o), self.children(o))
        # Callers drop an unported kind before translating (Port.drop); reaching here is a caller's bug.
        raise ValueError(f"unported kind {k} was not dropped before translation")

    def action(self, a: dict) -> h.ActionFull | None:
        """The action ported, or None when it cannot be (its event keeps the others; an event left with none plays
        nothing). Never a refusal of the bank."""
        if a["action_type"] == G.ACTION_SET_STATE:
            self.residual(f"action {a['id']}", f"SetState {a['group_id']} to {a['target_value']}",
                          "the host has no corresponding global mix group. Keep the event's playback actions")
            return None
        if a["target"] and not self.kept(a["target"]):
            why = ("a node the port dropped" if a["target"] in self.dropped
                   else "an object outside the sounds the demon uses")
            self.residual(f"action {a['id']}", f"targets {a['target']}, {why}", "dropped: its event runs its other "
                          "actions")
            return None
        fam = a["action_type"] & 0xFF00
        if fam not in (0x0400, 0x0100, 0x1E00):
            self.residual(f"action {a['id']}", f"action type {a['action_type']:#x} has no v113 form the port writes",
                          "dropped: its event runs its other actions")
            return None
        aid = self.new_id("action", a["id"])
        target = self.new_id("node", a["target"]) if a["target"] else 0
        amap = {0x0F: 0x0E, 0x10: 0x0F, 0x11: 0x10}
        props = tuple(h.Property(amap[p], word(v)) for p, v in sorted(a["props"].items()))
        ranged = tuple(h.RangedProperty(amap[p], word(lo), word(hi)) for p, (lo, hi) in sorted(a["ranged"].items()))
        fam = a["action_type"] & 0xFF00
        if fam == 0x0400:
            return h.ActionFull(aid, a["action_type"], target, 0, props, ranged, fade_curve=a["fade_curve"],
                                bank_id=self.bank_id)
        if fam == 0x0100:
            if a.get("specific_bits"):
                self.residual(f"action {a['id']}", f"Stop flags {a['specific_bits']:#x} (apply to state transitions "
                              "and dynamic sequences)", "dropped: the v113 Stop action has no such field")
            exc = tuple((self.new_id("node", i), b) for i, b in a["except"] if self.kept(i))
            return h.ActionFull(aid, a["action_type"], target, 0, props, ranged, fade_curve=a["fade_curve"],
                                exceptions=exc)
        if fam == 0x1E00:
            t = a["unparsed_tail"]
            rel = t[0]
            val, lo, hi = struct.unpack_from("<III", t, 1)
            snap = t[13]
            if t[14:] != b"\x00":
                self.residual(f"action {a['id']}", "Seek exceptions (children the seek leaves alone)",
                              "dropped: the seek applies to every child of its target")
            return h.ActionFull(aid, a["action_type"], target, 0, props, ranged, seek_relative=rel,
                                seek_raw=(val, lo, hi), seek_snap=snap, exceptions=())
        raise AssertionError("unreachable: the families are checked above")

    def attenuation(self, eternal_id: int, body: dict) -> h.Attenuation:
        cone = None
        if body["cone"] is not None:
            cb = body["cone"]
            cone = tuple(fword(cb[k]) for k in ("inside", "outside", "outside_volume", "lpf", "hpf"))
        curves = tuple(h.AttenuationCurve(c["scaling"], tuple(
            h.AttenuationPoint(fword(x * UNITS_PER_METRE), fword(y), interp) for x, y, interp in c["points"]))
            for c in body["curves"])
        if body["rtpcs"]:
            self.residual(f"attenuation {eternal_id}", "attenuation RTPCs", "dropped")
        sel = tuple(255 if v < 0 else v for v in body["curve_to_use"])
        return h.Attenuation(self.attenuations[eternal_id], cone, sel, curves)


# --------------------------------------------------------------- stock identity

def stock_identity(doom_pc: pathlib.Path) -> tuple[set[int], set[int]]:
    """Every HIRC id, media id and bank id in DOOM 2016's banks, and every stock event id."""
    ids: set[int] = set()
    events: set[int] = set()
    for p in sorted(doom_pc.glob("*.bnk")):
        raw = p.read_bytes()
        ids.add(fnv1_32(p.stem))
        for tag, payload in h.walk_bank(raw):
            if tag == b"DIDX":
                for i in range(len(payload) // 12):
                    ids.add(struct.unpack_from("<I", payload, 12 * i)[0])
            if tag == b"HIRC":
                cur = h.Cursor(payload)
                for _ in range(cur.u32()):
                    t = cur.u8()
                    body = cur.take(cur.u32())
                    oid = struct.unpack_from("<I", body, 0)[0]
                    ids.add(oid)
                    if t == 4:
                        events.add(oid)
                    if t == 2:
                        ids.add(struct.unpack_from("<I", body, 9)[0])
    return ids, events


# --------------------------------------------------------------- build

def build(*, salt: str, owner: str, event_names, sfx_pck: bytes, eternal_pc: pathlib.Path,
          doom_pc: pathlib.Path, out: pathlib.Path, trims: dict | None = None, codec: str = "adpcm",
          media_cache: pathlib.Path | None = None, progress=print, flatten_switches: bool = False,
          switch_choices: dict[int, int] | None = None, media_stem: str = "sfx") -> dict:
    """Build the bank, decls and tables for one salt.  Encoded media do not depend on the salt
    (only their ids do), so with ``media_cache`` a rebuild for a new salt re-encodes nothing."""
    closure = build_closure(sfx_pck, event_names)
    stock_ids, stock_events = stock_identity(doom_pc)
    port = Port(salt, owner, closure, stock_ids, stock_events, trims)
    objs = closure.objects
    for oid, named_by, how in closure.missing_objects:
        # an object the install's sfx.pck lacks: left out where it was named (read.audio.closure), never a refusal
        port.residual(f"object {oid}", f"the {how} {named_by} names it and no bank of sfx.pck holds it",
                      "left out (the event plays the rest)")

    flattened_switches: list[dict] = []
    if flatten_switches:
        flattened_switches, pruned_ids = flatten_closure_switches(closure, switch_choices)
        for pid in sorted(pruned_ids):
            port.dropped.add(pid)
        for rec in flattened_switches:
            port.residual(
                f"switch {rec['switch_id']}",
                f"Wwise switch group {rec['group_id']} (type {rec['group_type']}) flattened",
                f"selected branch {rec['selected_switch']} ({rec['reason']}); "
                f"skipped {len(rec['skipped_branches'])} branch(es)",
            )

    # Drop non-media Silence plugin sounds cleanly so no media lookup is attempted for them.
    for oid in sorted(objs):
        obj = objs[oid]
        if oid in port.dropped:
            continue
        if obj.get("kind") == "sound" and obj["source"]["plugin_id"] == G.SILENCE_SOURCE_PLUGIN:
            port.drop(oid, "Wwise Silence source plug-in (0x00650002) carries no audio media")

    # event ids first (names are fixed by the salt)
    event_ids = {name: port.event_id(name) for name in closure.events}

    # media: decode, measure, de-clip, encode
    containers = snd_containers(eternal_pc, media_stem) if media_stem != "sfx" else snd_containers(eternal_pc)
    sound_sources = {}
    for oid, obj in objs.items():
        if oid in port.dropped:
            continue
        if obj["kind"] != "sound" or obj["source"]["plugin_id"] in G.NON_MEDIA_SOURCE_PLUGINS:
            continue
        sid = obj["source"]["source_id"]
        framing = "riff_wem" if obj["source"]["plugin_id"] == G.STREAMED_WEM_PLUGIN else "ogg_opus"
        if sound_sources.setdefault(sid, framing) != framing:
            raise ValueError(f"media {sid} is requested with conflicting source formats")
    media_rows = {}
    wems = {}
    rindex_path = media_cache / "resolve-index.json" if media_cache is not None else None
    from mounts.sdk.core import cachefs

    # the media cache is the demon's for every emit running at once: its files are written whole (cachefs) and an
    # index another run is rewriting reads as none (rebuilt), never as half a file (R-RF1)
    rindex = (cachefs.read_json(rindex_path) or {}) if rindex_path is not None else {}
    for n, sid in enumerate(sorted(sound_sources)):
        framing = sound_sources[sid]
        try:
            cont, payload, pcm_size = resolve_media(containers, sid, rindex, framing=framing)
        except LookupError:
            # a sound whose media no container of the install holds plays as a short silence: the event and
            # everything else in it stay, and the residuals name the source (never a refusal)
            sr = 48000
            pcm = np.zeros((sr // 20, 1), np.int16)
            wem = ima.build_wem(pcm, sr) if codec == "adpcm" else build_pcm_wem(pcm, sr)
            port.declip[sid] = 0.0
            media_rows[sid] = dict(source_id=sid, container=None, missing=True, rate=sr, channels=1,
                                   samples=int(len(pcm)), seconds=round(len(pcm) / sr, 4), declip_db=0.0,
                                   declip_db_exact=0.0, wem_bytes=len(wem))
            wems[sid] = wem
            port.residual(f"media {sid}", "the source is in no sound container of the install",
                          "a 50 ms silence in its place")
            continue
        osha = hashlib.sha256(payload).hexdigest()
        cached = None
        if media_cache is not None:
            cfile = media_cache / f"{osha}.{codec}.json"
            if cfile.exists() and (media_cache / f"{osha}.{codec}.wem").exists():
                cached = cachefs.read_json(cfile)
        if cached:
            wem = (media_cache / f"{osha}.{codec}.wem").read_bytes()
            port.declip[sid] = cached["declip_db_exact"]
            media_rows[sid] = dict(cached, source_id=sid, container=cont)
            wems[sid] = wem
            continue
        x, sr = decode_wem(payload) if framing == "riff_wem" else decode_opus(payload)
        pcm, restore = to_pcm16(x)
        wem = ima.build_wem(pcm, sr) if codec == "adpcm" else build_pcm_wem(pcm, sr)
        port.declip[sid] = restore
        if codec == "adpcm":
            dec = ima.decode(ima.parse_wem(wem)["data"], pcm.shape[1], len(pcm)).astype(np.float64) / 32767.0
        else:
            dec = pcm.astype(np.float64) / 32767.0
        ref = x.astype(np.float64) * (10 ** (-restore / 20))
        err = dec - ref
        snr = 10 * math.log10(np.mean(ref ** 2) / max(np.mean(err ** 2), 1e-30)) if np.mean(ref ** 2) > 0 else None
        source_fields = ({"wem_source_bytes": len(payload), "wem_source_sha256": osha} if framing == "riff_wem"
                         else {"opus_bytes": len(payload), "opus_sha256": osha})
        media_rows[sid] = dict(source_id=sid, container=cont, **source_fields, rate=sr, channels=int(pcm.shape[1]),
                               samples=int(len(pcm)), seconds=round(len(pcm) / sr, 4),
                               eternal_rms_dbfs=round(rms_dbfs(x), 4), eternal_peak=round(float(np.max(np.abs(x))), 5),
                               declip_db=round(restore, 4), declip_db_exact=restore, wem_bytes=len(wem),
                               adpcm_snr_db=round(snr, 2) if snr is not None else None,
                               adpcm_rms_delta_db=round(rms_dbfs(dec) - rms_dbfs(ref), 4))
        if media_cache is not None:
            # the wem first, its record last: a reader takes the media only when the record is there
            cachefs.atomic_write_bytes(media_cache / f"{osha}.{codec}.wem", wem)
            cachefs.atomic_write_text(media_cache / f"{osha}.{codec}.json", json.dumps(media_rows[sid]))
        wems[sid] = wem
        if n % 50 == 0:
            progress(f"media {n}/{len(sound_sources)}")

    if rindex_path is not None:
        with cachefs.entry_lock(rindex_path):      # merged with what another run wrote meanwhile, then written whole
            cachefs.atomic_write_text(rindex_path, json.dumps({**(cachefs.read_json(rindex_path) or {}), **rindex}))

    # objects: post-order from the roots so children precede parents (the shipped order)
    order: list[int] = []
    seen: set[int] = set()

    node_kinds = Port.NODE_KINDS

    def post(i: int) -> None:
        if i in seen or i not in objs or i in port.dropped:
            return
        seen.add(i)
        if objs[i]["kind"] not in node_kinds:
            port.drop(i, f"a {objs[i]['kind']} node, a kind the port does not write")
            return
        for ch in objs[i].get("children", []):
            post(ch)
        order.append(i)

    roots = sorted(i for i, o in objs.items() if o["kind"] in node_kinds and not o["node"]["parent"])
    for r in roots:
        post(r)
    for i in sorted(objs):
        if objs[i]["kind"] in node_kinds:
            post(i)
    order = [i for i in order if i not in port.dropped]

    hirc_objs: list[tuple[int, bytes]] = []
    fx_customs: dict[int, bytes] = {}
    translated = {}
    for i in order:
        t, v = port.translate(objs[i])
        translated[i] = (t, v)
        sine_params = {}
    for b in G.parse_embedded_hirc_v135(sfx_pck).banks:
        for ob in b.objects:
            if ob.object_type == 17 and ob.object_id in port.sines and ob.object_id not in sine_params:
                body = ob.body
                plugin, n = struct.unpack_from("<II", body, 0)
                sine_params[ob.object_id] = (plugin, body[8:8 + n], body[8 + n:])
    for i in order:
        t, v = translated[i]
        o = objs[i]
        if t == 2 and isinstance(v, tuple):
            _tag, oid, wem, src = v
            node = port.node(src)
            data = ima.parse_wem(wems[src["source"]["source_id"]])
            v = h.Sound(oid, 0x00020001 if codec == "adpcm" else 0x00010001, 0, wem, len(wems[src["source"]["source_id"]]), 0, node, b"")
        if t == 2 and v.plugin_id == 0x00640002:
            esid = next(k for k, s in port.sines.items() if s == v.source_id)
            plugin, params, tail = sine_params[esid]
            if tail != b"\x00" * len(tail) and len(tail) > 5:
                port.residual(f"sine {esid}", "Sine source driven by a Time Modulator RTPC (1 s, gain stage)",
                              "dropped: v113 FxCustom carries no RTPC; static Sine gain kept (at most +1.0 dB "
                              "louder at that stage, per doomforge-unified R-21)")
            fx_customs[v.source_id] = h.serialize_fx_custom(h.FxCustom(v.source_id, plugin, params))
            hirc_objs.append((19, fx_customs[v.source_id]))
        ser = {2: h.serialize_sound, 5: h.serialize_random_sequence_container, 6: h.serialize_switch_container,
               7: h.serialize_actor_mixer, 9: h.serialize_plain_layer}[t]
        hirc_objs.append((t, ser(v)))

    # attenuations (collected while translating positioning)
    att_bodies = {}
    for b in G.parse_embedded_hirc_v135(sfx_pck).banks:
        for ob in b.objects:
            if ob.object_type == 14 and ob.object_id in port.attenuations and ob.object_id not in att_bodies:
                from mounts.doom_eternal.eternal.read.audio import hirc_v135 as H
                att_bodies[ob.object_id] = H.parse(14, ob.body)
    att_objs = [(14, h.serialize_attenuation(port.attenuation(eid, att_bodies[eid])))
                for eid in sorted(port.attenuations)]

    # actions and events
    actions, ev_objs, table = {}, [], []
    for name, eid in sorted(closure.events.items()):
        ev = objs[eid]
        new_actions = []
        for a_id in ev["actions"]:
            a = port.action(dict(objs[a_id], id=a_id))
            if a is None:
                continue
            actions[a.object_id] = h.serialize_action_full(a)
            new_actions.append(a.object_id)
        if ev["actions"] and not new_actions:
            port.residual(f"event {name}", "none of its actions could be ported", "kept with no action: it plays "
                          "nothing, and every decl naming it still resolves")
        ev_objs.append((4, h.serialize_event(h.Event(event_ids[name], tuple(new_actions)))))
        kinds = Counter(hex(objs[x]["action_type"]) for x in ev["actions"])
        table.append(dict(eternal=name, decl=decl_name(name, salt), event=salted_event(name, salt),
                          event_id=event_ids[name], actions={"play": kinds.get("0x403", 0), "stop": kinds.get("0x103", 0),
                                                             "seek": kinds.get("0x1e03", 0)},
                          stop_event=name.lower().startswith("stop_")))

    # bank bytes
    didx, data = bytearray(), bytearray()
    for sid in sorted(wems, key=lambda s: port.media_jobs[s]):
        while len(data) % 16:
            data.append(0)
        didx += struct.pack("<III", port.media_jobs[sid], len(data), len(wems[sid]))
        data += wems[sid]
    all_objs = att_objs + hirc_objs + [(3, body) for body in actions.values()] + ev_objs
    hirc = struct.pack("<I", len(all_objs)) + b"".join(h.hirc_object(t, b) for t, b in all_objs)
    bkhd = struct.pack("<8I", 113, port.bank_id, 0, 0, PROJECT_ID, 0, 0, 0)
    raw = h.chunk(b"BKHD", bkhd) + h.chunk(b"DIDX", bytes(didx)) + h.chunk(b"DATA", bytes(data)) + h.chunk(b"HIRC", hirc)

    out.mkdir(parents=True, exist_ok=True)
    bank_rel = f"sound/soundbanks/pc/{port.stem}.bnk"
    (out / bank_rel).parent.mkdir(parents=True, exist_ok=True)
    (out / bank_rel).write_bytes(raw)
    decl_files = []
    for row in table:
        rel = decl_path(row["eternal"], salt)
        (out / rel).parent.mkdir(parents=True, exist_ok=True)
        (out / rel).write_text(SOUND_DECL, newline="\n")
        decl_files.append(rel)
        if engine_event_for_decl(row["decl"]) != row["event"]:
            raise AssertionError(f"decl {row['decl']} would resolve to {engine_event_for_decl(row['decl'])}")
    tpl = [dict(r, decl=r["decl"].replace(salt, SALT_TOKEN), event=r["event"].replace(salt, SALT_TOKEN),
                event_id=None) for r in table]
    (out / "sound_events.json").write_text(json.dumps(dict(
        schema="doomforge.sound-event-table.v1", owner=owner, salt=salt, bank=bank_rel, bank_stem=port.stem,
        bank_id=port.bank_id, token=SALT_TOKEN, events=table, template=tpl), indent=1))
    manifest = dict(
        schema="doomforge.eternal-sound-port.v1", owner=owner, salt=salt, bank=dict(
            path=bank_rel, stem=port.stem, id=port.bank_id, bytes=len(raw), sha256=hashlib.sha256(raw).hexdigest(),
            served_as=f"sound/soundbanks/pc/{port.stem}.{hashlib.sha256(raw).hexdigest()[:16]}.bnk"),
        counts=dict(events=len(table), actions=len(actions), sounds=sum(1 for t, _ in hirc_objs if t == 2),
                    ranseq=sum(1 for t, _ in hirc_objs if t == 5), switch=sum(1 for t, _ in hirc_objs if t == 6),
                    actor_mixer=sum(1 for t, _ in hirc_objs if t == 7), fx_custom=len(fx_customs),
                    plain_layer=sum(1 for t, _ in hirc_objs if t == 9),
                    attenuations=len(att_objs), media=len(wems), hirc_objects=len(all_objs),
                    media_bytes=len(data)),
        missing_events=closure.missing_events, codec=codec, trims=trims or {},
        trims_applied={str(k): round(v, 3) for k, v in sorted(port.trim_applied.items())}, bus_map={str(k): v for k, v in BUS_MAP.items()},
        decls=decl_files, media=[media_rows[s] for s in sorted(media_rows)],
        ids={str(k): v for k, v in sorted(port.used.items())}, residuals=port.residuals,
        id_map={f"{k[0]}:{k[1]}": v for k, v in sorted(port.ids.items())},
        **({"flattened_switches": flattened_switches} if flattened_switches else {}))
    (out / "sound_port.json").write_text(json.dumps(manifest, indent=1))
    return manifest


def main(argv=None) -> int:
    from mounts.sdk.core.paths import output_arg

    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--salt", required=True)
    ap.add_argument("--owner", required=True, help="the demon")
    ap.add_argument("--inventory", required=True, help="TY1 inventory.json (events and the sfx.pck object)")
    ap.add_argument("--repo", default=str(pathlib.Path(__file__).resolve().parents[4]))
    ap.add_argument("--eternal-pc", required=True, help="DOOMEternal base/sound/soundbanks/pc")
    ap.add_argument("--doom-pc", required=True, help="DOOM base/sound/soundbanks/pc")
    ap.add_argument("--out", type=output_arg, required=True)
    ap.add_argument("--trims", help="JSON file: {eternal bus id or 'default': dB} (from the calibration)")
    ap.add_argument("--codec", choices=("adpcm", "pcm"), default="adpcm")
    ap.add_argument("--media-cache", type=output_arg, help="folder for salt-independent encoded media (gitignored)")
    ap.add_argument("--events", nargs="*", default=None, help="extra event names beyond the inventory's")
    a = ap.parse_args(argv)
    inv = json.loads(pathlib.Path(a.inventory).read_text())
    audio = inv["audio"]
    names = list(audio["events_recovered"]) + [n for n in audio["events_failed"] if n != "null"] + (a.events or [])
    from mounts.sdk.core import paths as P

    pck = P.object_file(audio["sfx_pck"]["object"]).read_bytes()
    m = build(salt=a.salt, owner=a.owner, event_names=names, sfx_pck=pck, eternal_pc=pathlib.Path(a.eternal_pc),
              doom_pc=pathlib.Path(a.doom_pc), out=pathlib.Path(a.out),
              trims=json.loads(pathlib.Path(a.trims).read_text())["trims"] if a.trims else None, codec=a.codec,
              media_cache=pathlib.Path(a.media_cache) if a.media_cache else None)
    print(json.dumps(dict(bank=m["bank"], counts=m["counts"], missing=m["missing_events"],
                          residuals=len(m["residuals"])), indent=1))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
