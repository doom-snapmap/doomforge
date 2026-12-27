"""The kill rows of ``<demon>.sync-expected.json`` in the entity inspector's schema (daemon.inspector.sections.sync,
.re-discipline/docs/ops/entity-inspector.md, "The sync trace": ``{"schema": 1, "demon", "salt", "kills": [{"name",
"interaction", "sync"?, "participants" [roles], "events" [{"event", "frame"}], "wounds" [...]}]}``)."""

from __future__ import annotations

#: the command prefix of 2016's animated-attachment events (the arm blade's rows)
BLADE_EVENT = "ae_animatedAttachment_"


def inspector_kills(rows: list[dict], voice: dict | None = None, wound_sounds: dict | None = None) -> list[dict]:
    """One row per playable kill, named by its web state (the name the drive is given); the schema has no aliases,
    so a second row carries the interaction's short name when it differs (``alias_of`` names the first).
    Participant roles are left empty: the role a bind reports is a string of the engine's participant info not yet
    read live (``participant_roles`` keeps the converter's roles).  ``rows``: the table's interactions with their
    kills (doomforge.eternal.emit.stages.animation._sync_expected). Every written kill has a row, those whose
    target is a helper body (the pre-cut kill model) too: their events and wounds carry the participant (``on``,
    ``wounds_by_participant``) that plays them. ``sounds``: every sound the kill's rows post (participant, event,
    frame, ms, the 2016 sound decls; a voice row's decls are its category's in ``voice``, the demon's voice-over decl
    read by doomforge.eternal.rules.sync.sounds.voice_decls; a wound's sound from ``wound_sounds``, {wound: decl}; the
    host's sounds carry ``host``)."""
    from mounts.doom_eternal.eternal.rules.sync.sounds import expected_sounds

    played = [(it, node, node["node"].rsplit("/", 1)[-1]) for it in rows for node in it["kills"]
              if node.get("playable")]
    names = kill_names([(it["name"], state, it.get("priority") or 0) for it, _node, state in played])
    kill_rows = []
    for (it, node, state), (name, short) in zip(played, names):
        events = sorted(({"event": e["event"], "frame": e["frame"], "ms": e["ms"], "on": p["role"]}
                         for p in node.get("participants", []) for e in p.get("events", [])),
                        key=lambda e: (e["frame"], e["event"]))
        row = {"name": name, "state": state, "interaction": it["name"], "node": node["node"], "events": events,
               "wounds": [w["wound"] for w in node.get("wounds", [])],
               # each wound against the participant whose clip opens it (the pre-cut body's: "helper")
               "wounds_by_participant": _by_role(node.get("wounds", [])), "participants": [],
               "participant_roles": [p["role"] for p in node.get("participants", [])],
               "kill_frame": node.get("kill_frame"), "ragdoll_frames": node.get("ragdoll_frames"),
               "player_release_frame": node.get("player_release_frame"),
               "helper_removal_ms": node.get("helper_removal_ms"),
               # the arm blade's attachment rows on the player's clip (doomforge.eternal.rules.sync.blade):
               # attach, show (the blade goes out), hide, detach; player-clip frames, judged at its rate
               "blade": [{"event": e["event"], "frame": e["frame"], "ms": e["ms"]} for e in events
                         if e["on"] == "player" and e["event"].startswith(BLADE_EVENT)],
               "sounds": expected_sounds([dict(e, on=p["role"]) for p in node.get("participants", [])
                                          for e in p.get("events", [])], voice, wound_sounds)}
        kill_rows.append(row)
        if short:
            kill_rows.append(dict(row, name=short, alias_of=name))
    return kill_rows


def kill_names(played: list[tuple[str, str, int]]) -> list[tuple[str, str]]:
    """Each played kill's row name and its alias (or ""), so that every name in the table identifies one interaction.

    ``played``: (interaction decl name, web state, defaultSyncPriority) per playable kill, in table order.  The bench
    drives a kill by name and pins that one interaction (``syncdrive --only`` sets ``sync_onlyAllowedInteractionName``,
    which admits no other interaction to the candidate list: DOOM 2016 13954591 candidate builder VK 0x140EA6AC0 /
    GL 0x140EA60D0, cvar object VK 0x145BD8D60 / GL 0x1444DE3E0; read on both).  Several interactions can play one
    web state (a chainsaw kill and its co-op double, doomforge.eternal.rules.sync.interactions).  The state's name
    goes to the one 2016's own selection takes when they are all valid: the highest defaultSyncPriority, the earlier
    on a tie (the player's selection VK 0x140EA61E0 / GL 0x140EA57F0 keeps the highest priority and only replaces an
    equal one by a nearer one; read).  For a chainsaw kill
    that is the co-op double (priority + 1), the row SnapMap's co-op chainsaw can start; the single-player row's
    ``cut_back`` name had pinned the bench on an interaction whose requiredEquipt the co-op chainsaw does not meet
    (R-SO1 section 5, R-LV8's "the pain gates passed and no sync started": watched; the cause inferred from the read
    selection and the archived traces, where only the pinned interaction was ever tested).  Every other interaction
    is named by its decl's short name, lengthened by its parent folders until no other row has it; an alias (the
    short name of the state's own interaction) is kept only when no row is already named so."""
    best: dict[str, int] = {}
    for i, (_name, state, priority) in enumerate(played):
        j = best.get(state)
        if j is None or priority > played[j][2]:
            best[state] = i
    taken = {played[i][1] for i in best.values()}
    out: list[tuple[str, str]] = []
    for i, (name, state, _priority) in enumerate(played):
        parts = name.split("/")
        if best[state] == i:
            short = parts[-1]
            alias = short if short != state and short not in taken else ""
            if alias:
                taken.add(alias)
            out.append((state, alias))
            continue
        own = next(("/".join(parts[-n:]) for n in range(1, len(parts) + 1) if "/".join(parts[-n:]) not in taken),
                   name)
        taken.add(own)
        out.append((own, ""))
    return out


def _by_role(wounds: list[dict]) -> dict[str, list[dict]]:
    out: dict[str, list[dict]] = {}
    for w in wounds:
        out.setdefault(w.get("on") or "", []).append({"wound": w["wound"], "frame": w.get("frame"), "ms": w.get("ms")})
    return out


__all__ = ["inspector_kills", "kill_names"]
