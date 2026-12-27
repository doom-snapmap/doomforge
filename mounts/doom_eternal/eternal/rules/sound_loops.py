"""Which of a demon's Eternal sound events hold an endless loop, and what stops each.

Evidence (read; DOOM Eternal 25216728 and DOOM 2016 13954591, both renderers' functions paired by signature; R-SP1):

* **Eternal's bank.** A Wwise v135 Sound whose ``Loop`` property (0x3A) is 0 loops for ever (1 or absent: once; N: N
  times); a continuous random/sequence container with ``loop_count`` 0 does too.  A Play event that reaches such an
  object never ends by itself: something must stop it.  The bank's own stops are the events whose Stop action targets
  the object or one of its ancestors.
* **Eternal's fx sound item** (``FUN_1404DAFE0``, ``FUN_1404CE9C0``, ``FUN_1404D17C0``): the item's action ends at its
  ``duration`` (2,000 ms when the decl writes none), at a stop its ``stopCondition`` lists, or at a stop of everything
  when the item is ``stopSound`` or ``looping``; the end posts ``stopSoundEvent`` when the item names one and else
  stops the start event on the action's own emitter.  While the action lives a new request of the item is ignored
  (its state is not 0) unless the item is ``allowRestartBeforeEnd``, and the action's emitter is freed with it.  So an
  item that starts a loop needs no stop event in Eternal's data: its own end is the stop.
* **2016's fx sound item** (VK ``0x1416EEEF0`` case 5, ``0x1416ECC80``, ``0x1416F0240`` case 5, ``0x1416EAB70``,
  ``0x1416EF740``): the action's own end stops the sound by its handle, as Eternal's does.  But a request of the item
  while its action lives re-arms the action in place and the update then starts a second sound and keeps only the new
  handle: the first sound is never stopped (Snapmap+'s ``fx_hard_stops`` now ignores that request for a mod's decls,
  Eternal's law).  And a stop of everything and the manager's teardown stop a sound only when the item is
  ``stopSound`` or ``looping``; any other is left to play out, for ever when its event loops.

Rule (:func:`item_stops`): an fx sound item whose start event holds an endless loop, or that names a stop event, is
written ``stopSound true``, so every way 2016 ends or drops the action stops the sound.  Checked on the two demons
extracted to date (one such item, the same decl inherited by a variant); grade: read, not yet heard.
"""

from __future__ import annotations

import struct
from dataclasses import dataclass, field

LOOP_PROP = 0x3A          # AkPropID Loop in a v135 node's property bundle
PLAY, STOP = 0x0400, 0x0100
RANSEQ_CONTINUOUS = 1


@dataclass
class Loop:
    """One endless-loop object a Play event reaches."""

    object_id: int
    kind: str                       # "sound" or "ranseq"
    stop_events: list[str] = field(default_factory=list)   # events of the same bank scan whose Stop reaches it


@dataclass
class EventLoops:
    event: str
    loops: list[Loop]

    @property
    def stop_events(self) -> list[str]:
        return sorted({s for lp in self.loops for s in lp.stop_events})


def _is_endless(obj: dict) -> bool:
    kind = obj.get("kind")
    if kind == "sound":
        raw = (obj.get("node", {}).get("props") or {}).get(LOOP_PROP)
        return raw is not None and struct.unpack("<i", raw)[0] == 0
    if kind == "ranseq":
        return obj.get("loop_count") == 0 and obj.get("mode") == RANSEQ_CONTINUOUS
    return False


def _endless_under(objects: dict, root: int, seen: set[int] | None = None) -> list[int]:
    seen = set() if seen is None else seen
    if root in seen or root not in objects:
        return []
    seen.add(root)
    obj = objects[root]
    out = [root] if _is_endless(obj) else []
    for child in obj.get("children", []):
        out += _endless_under(objects, child, seen)
    return out


def scan(closure) -> dict[str, EventLoops]:
    """Every Play event of an Eternal audio closure (``doomforge.eternal.read.audio.closure.build_closure``) that
    reaches an endless loop, with the stop events of the same closure that reach each loop (a Stop action targeting
    the loop object or an ancestor of it).  Keys are the event names as the closure holds them."""

    objects = closure.objects
    stops: dict[int, list[str]] = {}
    reached: dict[str, list[int]] = {}
    for name, event_id in closure.events.items():
        for action_id in objects[event_id]["actions"]:
            action = objects[action_id]
            family = action["action_type"] & 0xFF00
            if action.get("is_bus"):
                continue
            if family == STOP:
                stops.setdefault(action["target"], []).append(name)
            elif family == PLAY:
                found = _endless_under(objects, action["target"])
                if found:
                    reached.setdefault(name, []).extend(i for i in found if i not in reached.get(name, []))
    out: dict[str, EventLoops] = {}
    for name, loop_ids in reached.items():
        loops = []
        for loop_id in loop_ids:
            chain, parent = [], loop_id
            while parent and parent not in chain:
                chain.append(parent)
                parent = objects.get(parent, {}).get("node", {}).get("parent", 0)
            by = sorted({s for o in chain for s in stops.get(o, [])})
            loops.append(Loop(loop_id, objects[loop_id]["kind"], by))
        out[name] = EventLoops(name, loops)
    return out


def self_stopping(loops: EventLoops) -> bool:
    """True when the event that starts the loops also carries the Stop that reaches every one of them (a delayed stop
    inside the same event: the loop ends without the game)."""

    return all(loops.event in lp.stop_events for lp in loops.loops)


def scan_inventory(inventory: dict, extra_events=()) -> dict[str, EventLoops]:
    """:func:`scan` over the events a demon's extraction recovered (the inventory's ``audio`` section) and
    ``extra_events``; empty when the inventory carries no audio."""

    from mounts.sdk.core import paths as P
    from mounts.doom_eternal.eternal.read.audio.closure import build_closure

    audio = inventory.get("audio") or {}
    if not audio.get("sfx_pck"):
        return {}
    names = list(audio.get("events_recovered", [])) + [n for n in audio.get("events_failed", {}) if n != "null"]
    names += [n for n in extra_events if n not in names]
    pck = P.object_file(audio["sfx_pck"]["object"]).read_bytes()
    return {name.casefold(): loops for name, loops in scan(build_closure(pck, names)).items()}


def item_stops(loop_events, start_event: str | None, stop_event: str | None) -> tuple[bool, str]:
    """Whether an fx sound item must be written ``stopSound true``, and why (the conversion table's rule text).
    ``loop_events``: the casefolded names of the events that hold an endless loop the event itself does not stop."""

    if stop_event:
        return True, ("Eternal posts stopSoundEvent at the item's end; 2016's item has no stop event, only the stop of "
                      "its sound's handle: stopSound true so every end of the action stops the sound")
    if start_event and start_event.casefold() in loop_events:
        return True, ("the start event holds an endless loop that only the item's end stops: stopSound true, so a stop "
                      "of everything and the manager's teardown stop it too (2016 leaves any other sound to play out)")
    return False, ""
