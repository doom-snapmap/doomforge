"""Eternal aiVoiceOver -> DOOM 2016 aiVoiceOver for the owner's own voice.

The md6Def's ``ae_playAIVO <category> "mods/{{salt}}/<demon>"`` rows name this
decl (TL1 run log: "frame command 'ae_playAIVO' references unknown decl
'mods/<salt>/<demon>', type 'aiVoiceOver'").

Both games write ``categories { ptr { ptr[i] = { ... } } }`` where ``i`` is the
``aiVoiceOverCategory_t`` value.  2016 (build 13954591, every shipped decl,
``aivoiceover/base``) has 25 categories, DEATH = 0 .. SWING = 24, and each
entry names its category (``categoryType``) and its sound decl
(``soundShader``).  Eternal inserts ROAR_LONG after ROAR (its enum strings in
DOOMEternalx64vk.25216728.exe run ROAR, ROAR_LONG, ANGER, RAGE,
PAIN_GLORY_KILL, DEATH_GLORY_KILL, ALERT, ALERT_CIN, SWING), so Eternal
indices 0..16 equal 2016's and Eternal 17.. is 2016 index + 1; Eternal's
``soundEvent`` (a Wwise event) becomes 2016's ``soundShader``: the bank
lane's sound decl for that event (``naming.sound_decl``).
"""
from __future__ import annotations

import re

from mounts.sdk.doom2016.anim import naming

CATEGORIES_2016 = (
    "DEATH", "DEATH_LONG", "PAIN", "MELEE", "CALL_FOR_REINFORCEMENTS", "SPAWN_IN", "THROW_ATTACK",
    "THROW_ATTACK_SPECIAL", "CHARGE", "CHATTER", "ENEMY_LOST", "JUMP", "JUMP_LAND", "LUNGE", "RESPOND",
    "TRILL_NOTARGET", "ROAR", "ATTACK", "ANGER", "RAGE", "PAIN_GLORY_KILL", "DEATH_GLORY_KILL", "ALERT",
    "ALERT_CIN", "SWING",
)
ETERNAL_ROAR_LONG = 17


def eternal_to_2016(index: int) -> int | None:
    """Eternal category index -> 2016 index (None for ROAR_LONG, which 2016 lacks)."""
    if index < ETERNAL_ROAR_LONG:
        return index
    if index == ETERNAL_ROAR_LONG:
        return None
    return index - 1


_ENTRY = re.compile(r"ptr\[(\d+)\]\s*=\s*\{(.*?)\}", re.S)


def convert_voiceover(text: str) -> tuple[str, dict]:
    entries: dict[int, dict] = {}
    dropped = []
    for m in _ENTRY.finditer(text):
        idx = int(m.group(1))
        body = m.group(2)
        ev = re.search(r'soundEvent\s*=\s*"([^"]*)"', body)
        ess = re.search(r"essential\s*=\s*(\w+)", body)
        new = eternal_to_2016(idx)
        if new is None or new >= len(CATEGORIES_2016):
            dropped.append(idx)
            continue
        entries[new] = {"event": ev.group(1) if ev else None,
                        "essential": bool(ess and ess.group(1) == "true"), "eternal_index": idx}
    lines = ["{", "\tedit = {", "\t\tcategories = {", "\t\t\tptr = {"]
    for i, cat in enumerate(CATEGORIES_2016):
        lines.append(f"\t\t\t\tptr[{i}] = {{")
        e = entries.get(i)
        if e and e["event"]:
            lines.append(f'\t\t\t\t\tsoundShader = "{naming.sound_decl(e["event"])}";')
        lines.append(f'\t\t\t\t\tcategoryType = "{cat}";')
        if e and e["essential"]:
            lines.append("\t\t\t\t\tessential = true;")
        lines.append("\t\t\t\t}")
    lines += ["\t\t\t}", "\t\t}", "\t}", "}", ""]
    report = {
        "categories": {CATEGORIES_2016[i]: {"eternal_index": e["eternal_index"], "event": e["event"],
                                            "essential": e["essential"]} for i, e in sorted(entries.items())},
        "dropped_eternal_indices": dropped,
        "sound_events": sorted({e["event"] for e in entries.values() if e["event"]}),
    }
    return "\n".join(lines), report
