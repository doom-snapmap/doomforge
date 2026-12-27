"""The sounds of a glory kill: the host's kill sounds carried onto the player's clip, and every sound a kill is
expected to post (the test bench's table).

Where a kill's sounds are, in both games (R-GK2, read):

* **The participants' clips** carry ``ae_sound`` / ``ae_playAIVO`` rows on their own md6Defs (Eternal: the demon's
  part, the pre-cut body; DOOM 2016 the same, plus the impacts and gore on the PLAYER's clip of every stock kill:
  the Baron's ``kill_right_upper`` on ``player/tp_body.md6`` has seven ``ae_sound`` rows).  These convert with every
  other event row (doomforge.eternal.rules.animation.md6def.convert_events) and need no rule here.
* **The host's kill sounds.** Eternal's player entityDef (``entitydef/player``, the sync entity's ``player``
  participant) has ``syncMelee.soundParms``: ``startSound`` / ``endSound``, with ``startSoundBerserk`` /
  ``endSoundBerserk`` and ``startSoundCrucible`` / ``endSoundCrucible``.  Eternal's values: ``play_glory_kill_duck``
  (three play actions, eleven sounds, the catalogue's duration 4821 ms), ``play_glory_kill_off`` (no such event in
  Eternal's catalogue: it plays nothing), ``play_berserk_kill_duck`` (the same sounds).  DOOM 2016 has the same block on
  its player, but SnapMap's player (``player/coop`` over ``player/mp``) writes ``startSound = NULL; endSound = NULL``,
  and a mod changing the player's decl would change every stock kill too.  So the rule: **for each playable kill, the
  host's start sound of the kill's kind becomes an ``ae_sound`` row at frame 0 of the player's clip** (the carrier
  md6Def, doomforge.eternal.rules.sync.web.carrier: the clip events capability answers the clip's whole event table,
  and 2016 plays ``ae_sound`` rows of the player's clip on every stock kill), **and its end sound one at the player's
  release frame** (``ae_releasePlayerFromSync``; Eternal posts the end sound when the player leaves the sync:
  inferred).  The kind is the interaction's ``playerRequirements.requiredBerserk`` / ``requiredCrucible`` (berserk,
  crucible), else the plain kill; a kind whose key the host leaves out takes the plain key (inferred).  A sound is
  carried only when Eternal's sound catalogue has the event (``known``); the bank takes the event through the sync
  layer's ``sound_requests``.  Not carried: the sync entity's ``animationLengthRTPC`` (``glory_kill_length``,
  ``animationRTPCScale``): no stock DOOM 2016 decl writes the key (``reference/snaphak_info/alldecls`` searched).

Keyed on: the sync entity's participants, the player entityDef's ``syncMelee.soundParms``, each interaction's
``playerRequirements``, the sound catalogue.  Checked on one demon's five kills (all Eternal kills share the one host).
Grade: read (data, both games); inferred (when Eternal posts the end sound; that the carrier's ``ae_sound`` row plays
on the player's body, as stock player-clip rows do, is to be watched).
"""

from __future__ import annotations

import re

from mounts.sdk.core.decl.decltext import Node, unquote

#: soundParms keys per kill kind: (start, end)
KIND_KEYS = {"kill": ("startSound", "endSound"), "berserk": ("startSoundBerserk", "endSoundBerserk"),
             "crucible": ("startSoundCrucible", "endSoundCrucible")}
#: the event rows that post a sound (2016's catalog names; ``ae_playAIVO`` posts the voice decl of its category)
SOUND_EVENTS = ("ae_sound", "ae_soundBody", "ae_soundBody2", "ae_soundWeapon", "ae_soundVoice", "ae_soundNoSkip",
                "ae_soundBodyLoopUntilAnimEnd", "ae_soundBodyLoop")
VOICE_EVENTS = ("ae_playAIVO",)
RELEASE_EVENT = "ae_releasePlayerFromSync"


def host_sound_parms(player: Node | None) -> dict[str, str]:
    """``syncMelee.soundParms`` of the host's (the player's) entityDef tree: {key: event}, NULL and empty left out."""
    if player is None:
        return {}
    parms = player.find("edit", "syncMelee", "soundParms") or player.find("syncMelee", "soundParms")
    out = {}
    for c in (parms.children if parms is not None else []) or []:
        v = unquote(c.value or "") if not c.is_block else ""
        if v and v.upper() != "NULL" and c.key in {k for pair in KIND_KEYS.values() for k in pair}:
            out[c.key] = v
    return out


def kill_kind(interaction: Node) -> str:
    """berserk / crucible / kill, from the interaction's ``playerRequirements``."""
    def flag(key):
        return unquote(interaction.scalar("edit", "playerRequirements", key) or "") == "true"
    return "berserk" if flag("requiredBerserk") else "crucible" if flag("requiredCrucible") else "kill"


def node_kinds(interactions) -> dict[str, str]:
    """{web node: kind} for the interactions (Eternal name, resolved tree); the first interaction of a node decides."""
    from mounts.doom_eternal.eternal.rules.sync.plan import anim_nodes

    out: dict[str, str] = {}
    for _name, tree in interactions:
        for node in anim_nodes(tree):
            out.setdefault(node, kill_kind(tree))
    return out


def host_rows(nodes: dict[str, dict], kinds: dict[str, str], parms: dict[str, str], known,
              release_frames: dict[str, int | None]) -> tuple[dict, list[dict], list[str]]:
    """The host's kill sounds as player-clip rows.

    ``nodes``: {web node: {"player_clip": Eternal clip or None}} for the playable kills; ``kinds``: node_kinds;
    ``parms``: host_sound_parms; ``known(event) -> bool``: Eternal's catalogue has the event; ``release_frames``:
    {player clip: the frame of its ae_releasePlayerFromSync (Eternal frame) or None}.
    Returns ({player clip: [rows in web.add_events' form]}, notes, the events to request for the bank)."""
    adds: dict[str, list[dict]] = {}
    notes: list[dict] = []
    requests: list[str] = []
    for node in sorted(nodes):
        clip = nodes[node].get("player_clip")
        kind = kinds.get(node, "kill")
        for i, edge in enumerate(("start", "end")):
            key = KIND_KEYS[kind][i]
            event = parms.get(key)
            if event is None and kind != "kill":
                key = KIND_KEYS["kill"][i]
                event = parms.get(key)
            note = {"kill": node, "edge": edge, "kind": kind, "key": key, "eternal": event}
            if event is None:
                note["result"] = "none: the host's soundParms names no %s sound" % edge
            elif clip is None:
                note["result"] = "not carried: the kill plays no player clip the mod carries"
            elif not known(event):
                note["result"] = "not carried: Eternal's sound catalogue has no event %s (it plays nothing)" % event
            else:
                frame = 0.0 if edge == "start" else release_frames.get(clip)
                if frame is None:
                    note["result"] = "not carried: the player's clip has no %s row to time the end by" % RELEASE_EVENT
                else:
                    adds.setdefault(clip, []).append({"command": "ae_sound", "frame_eternal": float(frame),
                                                      "eternal": event})
                    note.update(result="carried: ae_sound on the player's clip", clip=clip, frame_eternal=frame)
                    if event not in requests:
                        requests.append(event)
            notes.append(note)
    return adds, notes, requests


def named_rows(adds: dict, namer) -> dict:
    """``host_rows``' rows with their 2016 sound decl argument (``namer``: the md6Def converter's DeclNamer)."""
    return {clip: [{**r, "args": ['sound "%s"' % namer("sound", r["eternal"])]} for r in rows]
            for clip, rows in adds.items()}


def release_frames(tp_body_text: str | None, clips) -> dict[str, float | None]:
    """{player clip: the Eternal frame of its ae_releasePlayerFromSync row on the host body's md6Def, or None}."""
    out: dict[str, float | None] = {c: None for c in clips}
    if not tp_body_text:
        return out
    for clip in clips:
        m = re.search(r'anim\s+"%s"\s*\{' % re.escape(clip), tp_body_text)
        if not m:
            continue
        depth, i = 1, m.end()
        while depth and i < len(tp_body_text):
            depth += {"{": 1, "}": -1}.get(tp_body_text[i], 0)
            i += 1
        body = tp_body_text[m.end():i]
        for ev in re.finditer(r'event\s+"%s"\s*\{([^}]*)\}' % RELEASE_EVENT, body):
            f = re.search(r"\bframe\s+([-\d.]+)", ev.group(1))
            if f:
                out[clip] = float(f.group(1))
                break
    return out


def catalogue(sfx_pck: bytes):
    """``known(event name) -> bool``: Eternal's sound banks (``sfx.pck``, the closure's copy) hold an event object of
    that name (Wwise ids are FNV-1 32 of the lower-case name, as the bank port resolves them)."""
    from mounts.sdk.doom2016.sound.fnv import fnv1_32
    from mounts.doom_eternal.eternal.read.audio import graph as G

    ids = {o.object_id for b in G.parse_embedded_hirc_v135(sfx_pck).banks for o in b.objects if o.object_type == 4}
    return lambda name: fnv1_32(name.lower()) in ids


# ------------------------------------------------------------------ the expected sounds (the test bench's table)
def voice_decls(voiceover_text: str | None) -> dict[str, list[str]]:
    """{category: [2016 sound decl]} of a 2016 aiVoiceOver decl's text (``soundShader`` + ``categoryType`` pairs)."""
    out: dict[str, list[str]] = {}
    if not voiceover_text:
        return out
    for m in re.finditer(r"\{([^{}]*)\}", voiceover_text):
        body = m.group(1)
        s = re.search(r'soundShader\s*=\s*"([^"]*)"', body)
        c = re.search(r'categoryType\s*=\s*"([^"]*)"', body)
        if s and c and s.group(1):
            out.setdefault(c.group(1), []).append(s.group(1))
    return out


def _arg_value(args, token: str | None = None) -> str:
    for a in args or []:
        a = a.strip()
        head, _, rest = a.partition(" ")
        if token is None or head == token:
            return (rest or head).strip().strip('"')
    return ""


def expected_sounds(events: list[dict], voice: dict[str, list[str]] | None = None,
                    wound_sounds: dict[str, str] | None = None) -> list[dict]:
    """Every sound a kill's rows post, in time order: {on, event, frame, ms, decls, eternal?, category?, host?};
    a wound the rows open whose 2016 decl plays a sound (``wound_sounds``: {wound: sound decl}) is a row too
    (event ``wound``).
    ``events``: the kill's events with ``on`` and ``args`` (the sync-expected participants' rows); a voice row's
    decls are its category's (``voice``: voice_decls of the demon's voice-over decl; empty when unknown)."""
    out = []
    for e in events:
        name = e.get("event")
        args = e.get("args") or []
        if name in SOUND_EVENTS:
            decl = _arg_value(args, "sound") or _arg_value(args)
            out.append({"on": e.get("on"), "event": name, "frame": e.get("frame"), "ms": e.get("ms"),
                        "decls": [decl] if decl else [], **({"eternal": e["eternal"]} if e.get("eternal") else {}),
                        **({"host": True} if e.get("host") else {})})
        elif name in VOICE_EVENTS:
            cat = ""
            for a in args:
                head, _, rest = a.strip().partition(" ")
                if head.endswith("aiVoiceOverCategory_t"):
                    cat = rest.strip()
            if not cat and args:
                cat = args[0].strip().split(" ")[-1]
            out.append({"on": e.get("on"), "event": name, "frame": e.get("frame"), "ms": e.get("ms"),
                        "category": cat, "decls": list((voice or {}).get(cat, []))})
        elif name == "ae_goreEnableByName" and wound_sounds:
            wound = _arg_value(args)
            decl = wound_sounds.get(wound)
            if decl:
                out.append({"on": e.get("on"), "event": "wound", "wound": wound, "frame": e.get("frame"),
                            "ms": e.get("ms"), "decls": [decl]})
    return sorted(out, key=lambda s: (s.get("frame") or 0, s["event"]))


def wound_sound(gorewound_text: str | None) -> str | None:
    """The sound decl a 2016 gore wound decl plays when it opens (``soundToPlay``), or None."""
    m = re.search(r'soundToPlay\s*=\s*"([^"]+)"', gorewound_text or "")
    return m.group(1) if m else None


__all__ = ["KIND_KEYS", "SOUND_EVENTS", "VOICE_EVENTS", "expected_sounds", "host_rows", "host_sound_parms",
           "kill_kind", "named_rows", "node_kinds", "release_frames", "voice_decls", "wound_sound"]
