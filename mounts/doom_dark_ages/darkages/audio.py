"""Cook the actor's audible source Wwise paths into a SnapMap authoring bank."""

from dataclasses import dataclass, replace
from graphlib import TopologicalSorter
import json
from pathlib import Path
import re
import struct
import subprocess
import wave
from functools import cache

import numpy as np

from mounts.sdk.core import paths
from mounts.sdk.core.decl.decltext import parse, unquote
from mounts.doom_dark_ages.darkages.member import ROOT
from mounts.doom_dark_ages.darkages.read.presentation import edit
from mounts.doom_dark_ages.darkages.read.sound import GENERATOR_PARAMETERS, SILENCE_PLUGIN, SoundBanks, UnavailableSound, object_data
from mounts.doom_dark_ages.darkages.read.voice import categories
from mounts.doom_dark_ages.darkages.source import SOURCE
from mounts.sdk.doom2016.anim.vocab import formats
from mounts.sdk.doom2016.decls.sync import KILL_DAMAGE
from mounts.sdk.doom2016.sound import hirc_v113 as h, wwise_ima_multi as ima
from mounts.sdk.doom2016.sound.ids import canonical_id
from mounts.sdk.doom2016.units import metres_to_units
from mounts.sdk.doom2016.sound.export_helper import find_vgmstream


DECODER_MISSING = ("Dark Ages Wwise sound conversion requires vgmstream-cli "
                   "(the machine-local tools/sound/bin/vgmstream-cli.exe, or $VGMSTREAM)")


def decoder_available() -> bool:
    """Whether the Wwise decoder the conversion needs is on this machine."""
    decoder = find_vgmstream()
    return bool(decoder) and Path(decoder).is_file()


def _wem(source, work):
    decoder = find_vgmstream()
    if not decoder_available():
        raise FileNotFoundError(DECODER_MISSING)
    original = work / "source.wem"
    original.write_bytes(source)
    target = work / "decoded.wav"
    target.unlink(missing_ok=True)
    proc = subprocess.run([str(decoder), "-i", "-w", "-o", str(target), str(original)], capture_output=True)
    if proc.returncode or not target.is_file():
        raise ValueError(f"Could not decode Dark Ages WEM: {proc.stderr.decode(errors='replace')}")
    with wave.open(str(target), "rb") as wav:
        channels, rate = wav.getnchannels(), wav.getframerate()
        if wav.getsampwidth() != 2 or channels not in ima.CHANNEL_MASKS:
            raise ValueError("Unsupported PCM stream from Wwise decoder")
        pcm = np.frombuffer(wav.readframes(wav.getnframes()), dtype="<i2").reshape(-1, channels)
    return ima.build_wem(pcm, rate)


def _property(i):
    if i <= 5 or 0x22 <= i <= 0x3b:
        return i
    if i == 6:
        return 0x21
    if 7 <= i <= 0x21:
        return i - 1
    return None


def _float_bits(n):
    return struct.unpack("<I", struct.pack("<f", n))[0]


def _voice_outputs(banks, nodes):
    # The mounted execution bus carries the player, gore and victim cues of a glory kill.
    glory_bus = 0x6FFB49AC
    actor_bus = h.fnv1_32("SFX_NPC_Weapon")

    @cache
    def output(key):
        visited = set()
        while key:
            if key in visited:
                raise ValueError(f"Cyclic Wwise actor hierarchy at {key}")
            visited.add(key)
            obj = nodes.get(key)
            if not obj:
                record = banks.shared_objects.get(key)
                if not record:
                    return None, None, actor_bus, key
                try:
                    obj = object_data(*record)
                except UnavailableSound:
                    return None, None, actor_bus, key
                if "node" not in obj:
                    raise ValueError(f"Invalid parent of a Wwise voice: {key}")
            node = obj["node"]
            if bus := node["bus"]:
                break
            key = node["parent"]
        else:
            bus = h.fnv1_32("Master Audio Bus")
        source_bus, gain, target = bus, 0.0, actor_bus
        visited.clear()
        while bus:
            if bus in visited:
                raise ValueError(f"Cyclic source Wwise bus hierarchy at {bus}")
            if bus not in banks.output_buses:
                return source_bus, None, target, bus
            visited.add(bus)
            if bus == glory_bus:
                target = h.fnv1_32("SFX_Player_Glorykill")
            parent, db = banks.output_buses[bus]
            if parent:  # The target master controls the whole game's listening level.
                gain += db
            bus = parent
        return source_bus, gain, target, None
    return output


def _bank(banks, graphs, folder, salt, member=ROOT):
    stem = salt + "_" + member.flat("actor")
    bank_id = h.fnv1_32(stem)
    ids = {}
    def register(kind, key):
        ident = canonical_id(kind, stem, str(key))
        if ids.setdefault(ident, (kind, key)) != (kind, key):
            raise ValueError(f"Colliding Wwise identity in {stem}")
        return ident

    objects, wems, events, mix = {}, {}, [], {}
    dependencies = {}
    all_members = {}
    nodes = {}
    for graph in graphs.values():
        for key, obj in graph.items():
            if src := obj.get("node"):
                all_members.setdefault(src["parent"], set()).add((obj["kind"], key))
                nodes[key] = obj
    voice_output = _voice_outputs(banks, nodes)
    def internal_id(kind, key):
        return register("container" if kind in ("mixer", "switch") else kind, key)
    with paths.work_directory() as work:
        for name, graph in sorted(graphs.items()):
            event_id = h.fnv1_32(name)
            event = graph[event_id]
            def node_id(key):
                return internal_id(graph[key]["kind"], key)

            for key, obj in graph.items():
                kind = obj["kind"]
                if kind == "event":
                    continue
                if kind in ("play", "stop", "seek"):
                    oid = register("action", key)
                    mix[f"action:{key}"] = {"properties": obj["props"], "ranges": obj["ranges"],
                                             "stop_flags": obj.get("stop_flags")}
                    props = tuple(h.Property(t, v[0]) for k, v in obj["props"].items() if (t := _property(k)) is not None)
                    ranges = tuple(h.RangedProperty(t, *v) for k, v in obj["ranges"].items() if (t := _property(k)) is not None)
                    action = h.ActionFull(oid, obj["action_type"], node_id(obj["target"]), 0, props, ranges,
                                          fade_curve=obj.get("fade"), bank_id=bank_id, seek_relative=obj.get("relative"),
                                          seek_raw=obj.get("position"), seek_snap=obj.get("snap"))
                    dependencies[oid] = (action.target_id,)
                    objects[oid] = (3, h.serialize_action_full(action))
                    continue
                oid = node_id(key)
                if kind == "envelope":
                    props = tuple(h.Property(k, v[0]) for k, v in obj["props"].items())
                    ranges = tuple(h.RangedProperty(k, *v) for k, v in obj["ranges"].items())
                    objects[oid] = (h.T_ENVELOPE, h.serialize_envelope(h.Envelope(oid, props, ranges)))
                    continue
                if kind == "fx_custom":
                    # Wwise 113 names a modulator with type 2 and starts accumulation modes at zero.
                    curves = tuple(h.Rtpc(node_id(control), 2, accumulation - 1, parameter, curve, scaling,
                                          tuple(h.GraphPoint(*point) for point in points))
                                   for control, accumulation, parameter, curve, scaling, points in obj["curves"])
                    dependencies[oid] = tuple(curve.rtpc_id for curve in curves)
                    custom = h.FxCustom(oid, obj["plugin"], obj["parameters"], curves)
                    objects[oid] = (h.T_FX_CUSTOM, h.serialize_fx_custom(custom))
                    continue
                if kind == "attenuation":
                    curves = tuple(h.AttenuationCurve(s, tuple(h.AttenuationPoint(
                        _float_bits(metres_to_units(x)), _float_bits(y), interp) for x, y, interp in pts))
                        for s, pts in obj["curves"])
                    selectors = tuple(s if s >= 0 else 255 for s in obj["selectors"][:7])
                    objects[oid] = (14, h.serialize_attenuation(h.Attenuation(oid, obj["cone"], selectors, curves)))
                    mix[f"attenuation:{key}"] = {"height_spread": obj["height"],
                                                 "source_only_curves": obj["selectors"][7:]}
                    continue
                src = obj["node"]
                parent_key = src["parent"]
                parent = internal_id(nodes[parent_key]["kind"], parent_key) if parent_key in nodes else 0
                atten = src["props"].get(0x46)
                bus = 0 if parent else h.fnv1_32("SFX_NPC_Weapon")
                values = {t: v[0] for k, v in src["props"].items() if (t := _property(k)) is not None}
                if kind == "sound":
                    source_bus, gain, bus, missing = voice_output(key)
                    if gain:
                        voice_db, = struct.unpack("<f", struct.pack("<I", values.get(0, 0)))
                        values[0] = _float_bits(voice_db + gain)
                base = h.authored_node(bus, node_id(atten[0]) if atten else None, parent_id=parent)
                props = tuple(h.Property(t, raw) for t, raw in values.items())
                ranges = tuple(h.RangedProperty(t, *v) for k, v in src["ranges"].items() if (t := _property(k)) is not None)
                base = replace(base, properties=props, ranged_properties=ranges, priority_bits=src["priority"],
                               advanced=h.Advanced(*src["advanced"]))
                mix[f"node:{key}"] = {"source_parent": src["parent"], "source_bus": src["bus"],
                                       "target_root_bus": base.output_bus_id,
                                       "positioning": src["positioning"], "aux": src["aux"], "curves": src["curves"],
                                       "effects": src["effects"], "states": src["states"], "metadata": src["metadata"],
                                       "source_only_properties": [k for k in (*src["props"], *src["ranges"]) if _property(k) is None]}
                if kind == "sound":
                    mix[f"node:{key}"].update(effective_source_bus=source_bus, source_bus_gain_db=gain)
                    if missing:
                        mix[f"node:{key}"]["unresolved_source_route"] = missing
                    media = obj["media"]
                    if obj["plugin"] in GENERATOR_PARAMETERS:
                        generator = node_id(media)
                        dependencies[oid] = (generator,)
                        sound = h.Sound(oid, obj["plugin"], 0, generator, 0, obj["bits"], base)
                    else:
                        wid = register("wem", media)
                        if wid not in wems:
                            wems[wid] = _wem(banks.media[media].read(), work)
                        sound = h.Sound(oid, 0x20001, 0, wid, len(wems[wid]), 0, base)
                    objects[oid] = (2, h.serialize_sound(sound))
                elif kind == "mixer":
                    members = tuple(sorted(internal_id(k, i) for k, i in all_members.get(key, ())))
                    dependencies[oid] = members
                    objects[oid] = (7, h.serialize_actor_mixer(h.ActorMixer(oid, base, members)))
                elif kind == "switch":
                    children = tuple(map(node_id, obj["children"]))
                    groups = tuple((switch, tuple(map(node_id, nodes))) for switch, nodes in obj["groups"])
                    params = tuple(h.SwitchParam(node_id(child), *settings) for child, *settings in obj["params"])
                    container = h.SwitchContainer(oid, base, obj["group_type"], obj["group_id"], obj["default_switch"],
                                                  obj["continuous"], children, groups, params)
                    dependencies[oid] = children
                    objects[oid] = (h.T_SWITCH_CONTAINER, h.serialize_switch_container(container))
                else:
                    container = h.RandomSequenceContainer(oid, base, *obj["loops"], *map(_float_bits, obj["transition"]),
                        *obj["settings"], tuple(map(node_id, obj["children"])),
                        tuple(h.PlaylistItem(node_id(k), weight) for k, weight in obj["playlist"]))
                    dependencies[oid] = container.children
                    objects[oid] = (5, h.serialize_random_sequence_container(container))
                if atten:
                    dependencies[oid] = (*dependencies.get(oid, ()), node_id(atten[0]))
            eid = h.fnv1_32("play_" + member.flat(name))
            if eid in ids or eid in events:
                raise ValueError(f"Colliding author sound event {name}")
            events.append(eid)
            actions = tuple(register("action", k) for k in event["actions"])
            dependencies[eid] = actions
            objects[eid] = (4, h.serialize_event(h.Event(eid, actions)))
    didx, data = bytearray(), bytearray()
    for wid, wem in sorted(wems.items()):
        data.extend(bytes((-len(data)) % 16))
        didx.extend(struct.pack("<III", wid, len(data), len(wem)))
        data.extend(wem)
    # Wwise resolves a container's explicit children while reading that HIRC record.
    order = TopologicalSorter({key: dependencies.get(key, ()) for key in sorted(objects)})
    body = struct.pack("<I", len(objects)) + b"".join(h.hirc_object(*objects[key]) for key in order.static_order())
    raw = b"".join((h.chunk(b"BKHD", struct.pack("<8I", 113, bank_id, 0, 0, 705, 0, 0, 0)),
                    h.chunk(b"DIDX", didx), h.chunk(b"DATA", data), h.chunk(b"HIRC", body)))
    out = folder / "sounds"
    out.mkdir(parents=True, exist_ok=True)
    (out / "actor.bnk").write_bytes(raw)
    for name in graphs:
        (out / (name + ".decl")).write_text('{\n\tinherit = "default";\n\tedit = {\n\t}\n}\n', encoding="utf-8")
    return {"bank": "sounds/actor.bnk", "bytes": len(raw), "media": len(wems), "events": sorted(graphs), "mix": mix}


@dataclass
class Audio:
    commands: dict
    editor: dict
    actor_fields: dict
    receipt: dict
    sound_refs: dict
    death_sounds: list


def _preview_one_shot(graph):
    """Follow play actions so stopped sounds and silence generators cannot supply the preview."""
    pending = [obj["target"] for obj in graph.values() if obj["kind"] == "play"]
    seen, audible = set(), False
    while pending:
        key = pending.pop()
        if key in seen:
            continue
        seen.add(key)
        obj = graph[key]
        if obj.get("loops", (1, 0, 0)) != (1, 0, 0):
            return False
        node = obj.get("node", {})
        if node.get("props", {}).get(h.PROP_LOOP_COUNT, (1,))[0] != 1 or h.PROP_LOOP_COUNT in node.get("ranges", {}):
            return False
        if obj["kind"] == "sound" and obj["plugin"] != SILENCE_PLUGIN:
            audible = True
        pending.extend(obj.get("children", ()))
    return audible


def _animation_preview(catalog, presentation, references, graphs):
    aliases = edit(catalog, "modelSkinned", presentation.model).get("aliasMap")
    if aliases is None:
        return None
    for alias in ("combat/spawn", "combat/roar", "combat/taunt"):
        clip = unquote(aliases.scalar(json.dumps(alias), default=""))
        cues = {references[clip, row["id"]][0] for row in presentation.events.get(clip, ())
                if (clip, row["id"]) in references}
        cues = {cue for cue in cues if cue in graphs and _preview_one_shot(graphs[cue])}
        if len(cues) == 1:
            return "sounds/" + cues.pop()
    return None


def write_audio(catalog, presentation, folder, salt, *, member=ROOT, sync_events=(), projectile_events=(), logic_events=(), damage_refs=None):
    banks = SoundBanks(SOURCE.locate() / "base/sound/soundbanks/pc")
    references = {}
    voices, missing_tables = {}, set()
    actor_cues = {k: v for k, v in presentation.actor_sounds.items()
                  if not (k == "actorConstants/actorSounds/sndFootsteps" and v == "play_md6_editor_footstep")}
    desired = set(actor_cues.values())
    sync_cues = {row["source"] for row in sync_events}
    desired.update(sync_cues)
    desired.update(projectile_events)
    desired.update(logic_events)
    desired.update(w["effects"]["soundEvent"] for w in presentation.wounds.values()
                   if w.get("effects", {}).get("soundEvent"))
    desired.update(unquote(cue) for model in presentation.fragments.values()
                   if (cue := model.settings.scalar("soundOnActivate")))
    for clip, rows in presentation.events.items():
        for row in rows:
            if not row["enabled"]:
                continue
            handle, args = row["handle"], row["arguments"]
            cue = None
            if handle.startswith("ae_sound") and formats().get(handle) == "4d" and args:
                cue = args[0].get("decl", {}).get("soundevent")
                if any(a.get("str") != "" for a in args[1:]):
                    continue
            elif handle == "ae_playAIVO" and len(args) == 2:
                name = args[1].get("decl", {}).get("aiVoiceOver")
                if name and name != "_emptyname" and name not in voices:
                    if catalog.find("aiVoiceOver", name):
                        voices[name] = categories(catalog, name)
                    else:
                        voices[name] = {}
                        missing_tables.add(name)
                cue = voices.get(name, {}).get(args[0].get("aiVoiceOverCategory_t"))
                handle = "ae_soundVoice"
            if cue:
                desired.add(cue)
                references[clip, row["id"]] = (cue, handle)
    for voice in voices.values():
        desired.update(voice.values())
    graphs, incomplete, absent = {}, {}, {}
    for cue in sorted(desired):
        if not re.fullmatch(r"(?:play|stop)_[a-z0-9_]+", cue):
            raise ValueError(f"Invalid source audio cue {cue!r}")
        missing = []
        try:
            graphs[cue] = banks.graph(cue, missing)
        except UnavailableSound as exc:
            absent[cue] = str(exc)
            if "any mounted Wwise bank" in str(exc):
                decl = catalog.find("soundevent", cue)
                if decl and not parse(catalog.body(decl).decode("utf-8-sig")).get("edit").children:
                    absent[cue] += "; mounted soundevent declaration has no fields"
        if missing:
            incomplete[cue] = missing
    report = _bank(banks, graphs, folder, salt, member) if graphs else {"bank": None, "events": [], "media": 0}
    commands = {key: (handle, [("sound", json.dumps("sounds/" + cue))]) for key, (cue, handle) in references.items()
                if cue in graphs}
    def preview(preference, different=None):
        for category in preference:
            found = {v[category] for v in voices.values() if v.get(category) in graphs}
            if len(found) == 1:
                cue = "sounds/" + found.pop()
                if cue != different:
                    return cue
        return None
    selected = preview(("SPAWN_IN", "MELEE", "ATTACK", "ROAR", "DEATH_LONG", "DEATH"))
    placed = preview(("ROAR", "ROAR_LONG", "MELEE", "ATTACK", "DEATH_LONG", "DEATH"), selected)
    if not (selected and placed):
        direct = _animation_preview(catalog, presentation, references, graphs)
        selected = selected or direct or placed
        placed = placed or direct or selected
    editor = {k: v for k, v in (("selectedEvent", selected), ("placedEvent", placed)) if v}
    actor_fields = {key: "sounds/" + cue for key, cue in actor_cues.items() if cue in graphs}
    sound_refs = {cue: "sounds/" + cue for cue in graphs}
    damage = {**(damage_refs or {}), "damage/melee/sync_kill": KILL_DAMAGE}
    deaths, skipped_deaths = [], []
    for row in presentation.death_sounds:
        cue = sound_refs.get(row.get("soundShader"))
        damage_type = row.get("damageType")
        if not cue or (damage_type and damage_type not in damage) or row.keys() - {"soundShader", "damageType"}:
            skipped_deaths.append(row)
            continue
        fields = {"soundShader": cue}
        if damage_type:
            fields["damageType"] = damage[damage_type]
        deaths.append(fields)
    report.update(mounted_banks=len(banks.by_language), mounted_languages=banks.languages, incomplete=incomplete,
                  unavailable=absent, unavailable_voice_tables=sorted(missing_tables),
                  frame_commands=len(commands), editor=editor, actor_fields=actor_fields, death_sounds=deaths,
                  unavailable_death_sounds=skipped_deaths,
                  execution_sounds={cue: sound_refs.get(cue) for cue in sorted(sync_cues)})
    return Audio(commands, editor, actor_fields, report, sound_refs, deaths)
