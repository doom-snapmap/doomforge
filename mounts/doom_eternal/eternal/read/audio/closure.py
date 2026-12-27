"""The complete Eternal (v135) object closure of a set of sound events.

For each event: its actions, every object an action targets with all descendants
(container children, switch nodes), and every ancestor of those objects up to the
root actor-mixer (DirectParentID chain), because inherited properties, routing,
positioning and RTPCs live there.  Objects are taken from the three banks of
``sfx.pck``; an id present in more than one bank with differing bodies is
recorded, and the copy of the first bank that holds it is used (Wwise keeps the
first registration of an id).

An object the banks do not hold (a child, an action's target or a parent the install's ``sfx.pck`` lacks) is a
missing input, never a refusal (ARCHITECTURE, R-PK1; R-GT1 found one in a demon's sound graph): it is listed in
``missing_objects`` with what named it, a child is left out of its container, an action that targets it is left out
of its event (Eternal plays nothing there either), and an object whose parent is missing is a root.
"""

from __future__ import annotations

import dataclasses

from mounts.doom_eternal.eternal.read.audio import graph as G
from mounts.doom_eternal.eternal.read.audio import hirc_v135 as H
from mounts.sdk.doom2016.sound.fnv import fnv1_32


@dataclasses.dataclass
class Closure:
    objects: dict          # eternal id -> parsed dict (with 'type')
    events: dict           # event name -> eternal event id
    missing_events: list   # names with no event object
    divergent_duplicates: list  # ids in the closure whose copies differ between banks
    roots: set             # ids with parent 0 reached as ancestors
    bus_parents: dict = dataclasses.field(default_factory=dict)   # every bus of the banks -> its parent bus (0 at the top)
    missing_objects: list = dataclasses.field(default_factory=list)   # (absent id, the id or event that named it, how)


def build_closure(sfx_pck: bytes, event_names) -> Closure:
    embedded = G.parse_embedded_hirc_v135(sfx_pck)
    banks = embedded.banks
    first: dict[int, tuple[int, bytes]] = {}
    divergent: set[int] = set()
    for bank in banks:
        for obj in bank.objects:
            have = first.get(obj.object_id)
            if have is None:
                first[obj.object_id] = (obj.object_type, obj.body)
            elif have[0] == obj.object_type and have[1] != obj.body:
                divergent.add(obj.object_id)
    parsed: dict[int, dict] = {}
    bus_parents: dict[int, int] = {}
    for i, (t, body) in first.items():
        if t == G.HIRC_BUS:
            try:
                bus_parents[i] = int(H.parse(t, body).get("parent") or 0)
            except Exception:       # noqa: BLE001 - a bus the reader does not parse has no known parent
                bus_parents[i] = 0

    def get(i: int) -> dict:
        if i not in parsed:
            t, body = first[i]
            o = H.parse(t, body)
            o["type"] = t
            o["id"] = i
            parsed[i] = o
        return parsed[i]

    roots: set[int] = set()
    absent: list[tuple[int, object, str]] = []

    def ancestors(o: dict) -> None:
        p = o.get("node", {}).get("parent", 0)
        while p:
            if p not in first:
                absent.append((p, o["id"], "parent"))
                o["node"]["parent"] = 0
                roots.add(o["id"])
                return
            already = p in parsed
            po = get(p)
            if already:
                return
            o = po
            p = po.get("node", {}).get("parent", 0)
            if not p:
                roots.add(po["id"])

    def down(i: int) -> None:
        if i in parsed and parsed[i].get("_walked"):
            return
        o = get(i)
        o["_walked"] = True
        ancestors(o)
        kept = []
        for ch in o.get("children", []):
            if ch in first:
                kept.append(ch)
                down(ch)
            else:
                absent.append((ch, i, "child"))
        if "children" in o:
            o["children"] = kept

    events, missing = {}, []
    for name in event_names:
        eid = fnv1_32(name)
        if eid not in first or first[eid][0] != 4:
            missing.append(name)
            continue
        events[name] = eid
        ev = get(eid)
        actions = []
        for aid in ev["actions"]:
            if aid not in first:
                absent.append((aid, name, "action"))
                continue
            act = get(aid)
            if act.get("action_type") == G.ACTION_SET_STATE:
                G.state_target(act, embedded.state_groups)
            elif act["target"] and not act["is_bus"]:
                if act["target"] not in first:
                    absent.append((act["target"], name, "target"))
                    continue
                down(act["target"])
            actions.append(aid)
        ev["actions"] = actions
    for o in parsed.values():
        o.pop("_walked", None)
    return Closure(parsed, events, missing, sorted(divergent & set(parsed)), roots, bus_parents=bus_parents,
                   missing_objects=sorted(set(absent), key=str))
