"""Shared machinery: the name plan, references, unit rules, the generic
Eternal -> 2016 tree transform, 2016 key validation and the conversion table."""

from __future__ import annotations

import dataclasses
import fnmatch
import json
from pathlib import Path
from typing import Callable, Iterable

from mounts.sdk.core.decl.decltext import Node, fmt, norm, num, quote, unquote, write
from mounts.sdk.doom2016.decls.keys2016 import Corpus
from mounts.doom_eternal.eternal.read.decls import REPO, EternalDecls
from mounts.sdk.doom2016.units import UNITS_PER_METRE
from mounts.doom_eternal.eternal.rules.effects.fx_enums import FX_CONDITION_NAMES
from mounts.sdk.doom2016.decls.build import (  # noqa: F401 - moved to the writer (DFC); re-exported for this module's users
    EXE_ENUMS,
    EXE_KEYS,
    TYPE_FOLDER,
    block,
    fix_lists,
    kv,
    q,
)

TOKEN = "{{salt}}"
PREFIX = f"mods/{TOKEN}/"
#: the names both games read as a sound event's own (2016's decl-name-to-event converter, VK 0x141687210, keeps a
#: ``play_`` or ``stop_`` name as the event): a value so named is a reference (a sound event), resolved as its sound
#: decl. A ``stop_`` value was copied as Eternal wrote it and named an event neither the game's banks nor the mod's hold
#: (the second ported demon's beam damage, damageSoundLoopingStop; R-RF1's decl reference check), so the stop played
#: nothing (inferred: the name resolves to an event no bank holds) while its start, renamed, played the mod's loop.
SOUND_EVENT_PREFIXES = ("play_", "stop_")


@dataclasses.dataclass
class OutDecl:
    t16: str
    name: str                 # the decl name without mods/{{salt}}/
    root: Node
    eternal: list[str]        # "<eternal type folder>/<name>" sources
    purpose: str = ""


class Ctx:
    def __init__(self, src: EternalDecls, corpus: Corpus, stock, sound_events: set[str]):
        self.src = src
        self.corpus = corpus
        self.stock = stock
        self.sounds = sound_events
        # Every event Eternal's soundmetadata knows (casefolded): a sound value the demon's data names is carried
        # when Eternal can play it, not only when an earlier table listed it; ``sound_requests`` records each one
        # so the bank is built with exactly the events the converted decls name (the emitter reads it).
        self.eternal_events: set[str] = set()
        self.sound_requests: set[str] = set()
        # Events (casefolded) whose Play reaches an endless loop that the event does not stop itself
        # (doomforge.eternal.rules.sound_loops): an fx sound item that starts one is written stopSound.
        self.loop_events: set[str] = set()
        self.carried: dict[tuple[str, str], str] = {}     # (eternal type folder, eternal name) -> out name
        self.out: dict[tuple[str, str], OutDecl] = {}      # (t16, out name) -> decl
        self.table: list[dict] = []
        self.dropped: list[dict] = []
        self.notes: list[dict] = []                        # places 2016 cannot express a value
        self.stock_refs: set[tuple[str, str]] = set()      # (2016 type, name) engine-generic names used

    # ------------------------------------------------------------ names
    def carry(self, eternal_type: str, eternal_name: str, out_name: str | None = None) -> str:
        name = out_name or eternal_name
        self.carried[(eternal_type.lower(), eternal_name)] = name
        return name

    def ref(self, out_name: str) -> str:
        return PREFIX + out_name

    def carried_ref(self, eternal_types: Iterable[str], eternal_name: str) -> str | None:
        for t in eternal_types:
            name = self.carried.get((t.lower(), eternal_name))
            if name is not None:
                return self.ref(name)
        return None

    def sound(self, event: str) -> str | None:
        if not event:
            return None
        # The bank hashes names case-insensitively. Use the spelling already
        # present in the audio inventory before scheduling a separate event.
        if event not in self.sounds:
            key = event.casefold()
            event = next((s for s in self.sounds if s.casefold() == key), event)
            if event not in self.sounds:
                event = next((s for s in self.sound_requests if s.casefold() == key), event)
        if event in self.sounds or event.casefold() in self.eternal_events:
            self.sound_requests.add(event)
            return f"{PREFIX}{event}_{TOKEN}"
        return None

    def stock_ref(self, t16: str, name: str) -> str:
        if not self.stock.has_name(name, t16):
            raise ValueError(f"2016 {t16} {name!r} is not in the installed game")
        self.stock_refs.add((t16, name))
        return name

    # ------------------------------------------------------------ records
    def row(self, decl: str, t16: str, key: str, value: str | None, src: str = "", src_key: str = "",
            src_value: str | None = None, rule: str = "copied") -> None:
        self.table.append({"decl": decl, "type": t16, "key": key, "value": value, "eternal_decl": src,
                           "eternal_key": src_key, "eternal_value": src_value, "rule": rule})

    def drop(self, decl: str, t16: str, key: str, value: str | None, src: str, reason: str) -> None:
        from mounts.doom_eternal.eternal.rules.chassis.fields import mechanical_drop

        self.dropped.append({"decl": decl, "type": t16, "key": key, "value": value, "eternal_decl": src,
                             "reason": mechanical_drop(t16, key, value, reason)})

    def note(self, subject: str, eternal: str, built: str) -> None:
        row = {"subject": subject, "eternal": eternal, "built": built}
        if row not in self.notes:
            self.notes.append(row)

    def add(self, decl: OutDecl) -> OutDecl:
        key = (decl.t16, decl.name)
        if key in self.out:
            raise ValueError(f"two decls named {decl.t16} {decl.name}")
        self.out[key] = decl
        return decl


# ---------------------------------------------------------------- values
def scale(value: str, factor: float) -> str:
    x = num(value)
    if x is None:
        raise ValueError(f"not a number: {value!r}")
    return fmt(x * factor)


def length(value: str) -> str:
    """An Eternal length (metres) in DOOM 2016 units (doomforge.doom2016.units)."""
    return scale(value, UNITS_PER_METRE)


# the conversion table's label for a length
LENGTH_RULE = "metres -> units (x%.4f)" % UNITS_PER_METRE


def ms_to_s(value: str) -> str:
    return scale(value, 0.001)


# ---------------------------------------------------------------- transform
# A rule: ("len",) ("ms2s",) ("drop", reason) ("ref", fn(text, path)) ("set", value, label)
# ("scale", factor, label) ("keep",)
Rule = tuple

LEN = ("len",)
MS2S = ("ms2s",)
KEEP = ("keep",)


def drop_rule(reason: str) -> Rule:
    return ("drop", reason)


def _match(rules: list[tuple[str, Rule]], path: str) -> Rule | None:
    for pattern, rule in rules:
        if fnmatch.fnmatchcase(path, pattern):
            return rule
    return None


def _reflected_length(decl_type: str, path: str) -> bool:
    from mounts.doom_eternal.eternal.read import typeinfo

    return typeinfo.is_length(decl_type, path)


FieldOrigins = dict[Node, tuple[str, str, str | None]]


def source_fields(root: Node, src: str, prefix: str = "") -> FieldOrigins:
    """Remember source keys and values before a conversion edits or compacts lists."""
    from mounts.sdk.core.ledger import untracked

    fields = {}

    def visit(node, prefix):
        for child in node.children or ():
            path = f"{prefix}.{child.key}" if prefix else child.key
            fields[child] = (src, path, child.value)
            if child.is_block:
                visit(child, path)

    with untracked():
        if prefix:
            fields[root] = (src, prefix, root.value)
        visit(root, prefix)
    return fields


def transform(ctx: Ctx, root: Node, t16: str, out_name: str, src: str, rules: list[tuple[str, Rule]],
              resolve: Callable[[str, str], str | None] | None = None, validate_keys: bool = True,
              units: str | None = None, origins: FieldOrigins | None = None) -> Node:
    """Copy an Eternal tree into 2016 form: apply the unit and reference rules
    to every scalar and record each in the table, then drop every key path
    2016 does not ship (and every enum word 2016 does not write at that key).

    ``units`` (an Eternal decl type, e.g. ``fx``): a numeric scalar no rule names is converted metres -> units
    when Eternal's reflection gives its field a length unit (``eternal.read.typeinfo``)."""

    output_origins = {} if origins is not None else None

    def visit(node: Node, prefix: tuple[str, ...], raw: tuple[str, ...]) -> Node:
        out = Node(node.key, children=[], eq=node.eq)
        for child in node.children:
            p = prefix + (norm(child.key),)
            rp = raw + (child.key,)
            path = ".".join(p)
            rpath = ".".join(rp)
            origin, key, source_value = origins.get(child, ("", "", None)) if origins is not None else (src, rpath, child.value)
            if output_origins is not None:
                output_origins[rpath] = (origin, key, source_value)
            rule = _match(rules, path)
            if child.is_block:
                if rule is not None and rule[0] == "drop":
                    ctx.drop(out_name, t16, key or rpath, None, origin, rule[1])
                    continue
                out.children.append(visit(child, p, rp))
                continue
            value = child.value
            label = "copied" if value == source_value else "adapted to the 2016 field"
            if not origin and origins is not None:
                label = "generated 2016 field"
            if rule is not None and rule[0] == "drop":
                ctx.drop(out_name, t16, key or rpath, source_value, origin, rule[1])
                continue
            if rule is None and units and num(value) is not None and _reflected_length(units, path):
                rule = LEN
            if rule is not None and rule[0] == "len" and num(value) is not None:
                value, label = length(value), LENGTH_RULE
            elif rule is not None and rule[0] == "ms2s":
                value, label = ms_to_s(value), "milliseconds -> seconds"
            elif rule is not None and rule[0] == "scale":
                value, label = scale(value, rule[1]), rule[2]
            elif rule is not None and rule[0] == "set":
                value, label = rule[1], rule[2] if len(rule) > 2 else "2016 form"
            elif rule is not None and rule[0] == "ref":
                new = rule[1](unquote(value) or "", path)
                if new is None:
                    ctx.drop(out_name, t16, key or rpath, source_value, origin, "names Eternal content this mod does not carry")
                    continue
                if new != unquote(value):
                    value, label = quote(new), "reference renamed"
            elif rule is None or rule[0] != "keep":
                text = unquote(value)
                if value and value.startswith('"') and text and not text.startswith(PREFIX) and (
                        "/" in text or text.casefold().startswith(SOUND_EVENT_PREFIXES)):
                    new = resolve(text, path) if resolve else None
                    if new is None:
                        ctx.drop(out_name, t16, key or rpath, source_value, origin, "names Eternal content this mod does not carry")
                        continue
                    if new != text:
                        value, label = quote(new), "reference renamed"
            out.children.append(Node(child.key, value))
            ctx.row(out_name, t16, rpath, value, origin, key, source_value, label)
        return out

    result = visit(root, (), ())
    result.key = root.key
    if validate_keys:
        validate(ctx, result, t16, out_name, src, output_origins)
    fix_lists(result)
    return result


def validate(ctx: Ctx, root: Node, t16: str, out_name: str, src: str,
             origins: dict[str, tuple[str, str, str | None]] | None = None) -> None:
    """Remove every key (and enum word) the installed 2016 game does not write
    in a decl of this type; record each removal."""

    def visit(node: Node, prefix: tuple[str, ...], raw: tuple[str, ...]) -> None:
        keep = []
        for child in node.children:
            p = prefix + (norm(child.key),)
            path = ".".join(p)
            rpath = ".".join(raw + (child.key,))
            origin, key, value = origins[rpath] if origins is not None else (src, rpath, child.value)
            if not ctx.corpus.has(t16, path, block=child.is_block) and (t16, path) not in EXE_KEYS:
                ctx.drop(out_name, t16, key or rpath, value, origin,
                         f"no 2016 {t16} decl writes this key")
                _unrow(ctx, out_name, rpath)
                continue
            if not child.is_block and child.value in (None, "None"):
                # a value the generator did not find, written as Python's None: 2016's parse refuses it at Play (R-LV6)
                raise ValueError(f"{out_name}: {rpath} was written with no value; leave a key out when the source "
                                 "game's decl does not state it")
            if not child.is_block and ctx.corpus.is_enum_value(child.value) and not ctx.corpus.enum_ok(t16, path, child.value)                     and unquote(child.value) not in EXE_ENUMS.get((t16, path), ()):
                allowed = ctx.corpus._leaf_enum(t16, path)
                words = [w for w in child.value.strip('"').split() if w in allowed]
                if not words:
                    ctx.drop(out_name, t16, key or rpath, value, origin, "2016 writes no such value at this key")
                    _unrow(ctx, out_name, rpath)
                    continue
                gone = [w for w in child.value.strip('"').split() if w not in words]
                ctx.drop(out_name, t16, key or rpath, " ".join(gone), origin, "flag words 2016 does not have (the rest kept)")
                child.value = quote(" ".join(words)) if child.value.startswith('"') else " ".join(words)
            if child.is_block:
                visit(child, p, raw + (child.key,))
                if not child.children and p[-1] not in ("edit", "editorVars"):
                    # an emptied block says nothing; 2016 writes empty blocks only as defaults
                    pass
            keep.append(child)
        node.children = keep

    visit(root, (), ())


# An fx item's start and stop lists hold fxCondition_t words: any member of 2016's enum is one the FX manager matches
# (its start and stop compare the condition number), whether or not an installed decl lists it there. Eternal's spawn
# effect stops its build-up and its pop on their own start conditions (FX_SPAWN_START, FX_TELEPORT_ENTER), which no
# installed 2016 decl writes in a stop list (R-M21).
for _key in ("startCondition", "stopCondition"):
    EXE_ENUMS[("fx", f"edit.editEvents.item[].{_key}.item[]")] = set(FX_CONDITION_NAMES)

# idFXSingleAction::fxDecalParms_t (live reflection: angle, depth, emissiveLifetime, emissiveTint idVec4 at +0xC,
# decalMtr, isPersistent, priority, normalBlend; Eternal's struct is the same): the decal action reads the tint (VK
# 0x1416F1BF1) though no installed fx decl writes it
EXE_KEYS |= {("fx", "edit.editEvents.item[].decalParms.emissiveTint")}
EXE_KEYS |= {("fx", "edit.editEvents.item[].decalParms.emissiveTint." + _c) for _c in "xyzw"}
# idDeclAIBehavior::weaponUseBehaviors_t (tools/re/exe_types.py vk, size 0x44) fields no installed decl writes but the
# trigger-hold code reads (R-M5-fire-aim-turn 1.3 item 5): idRange<float> blocks {minRange, maxRange}
for _base in ("edit.weaponUseBehaviors", "edit.weaponUseBehaviorList.item[].data"):
    for _rng in ("minTriggerHoldDurationClose", "minTriggerHoldDurationFar"):
        EXE_KEYS |= {("aiBehavior", f"{_base}.{_rng}"), ("aiBehavior", f"{_base}.{_rng}.minRange"),
                     ("aiBehavior", f"{_base}.{_rng}.maxRange")}


# idDeclAITurnParms::allowTurns (bool at +164 in DOOM 2016's own type, reference/snaphak_info/idlib.h): the engine
# reads it though none of the 6 installed aiTurnParms decls writes it (they keep its default)
EXE_KEYS |= {("aiTurnParms", "edit.allowTurns")}


def check_text(ctx: Ctx, text: str, t16: str) -> list[str]:
    """The key gate over a decl written as whole text (the aim graph's fkGraph, trackingParms and aiTurnParms, the
    impact sounds): every key path and enum word 2016 does not write in a decl of this type. A type the corpus does
    not hold, or a text outside the brace grammar, gives no finding (it has no gate)."""
    if t16.lower() not in ctx.corpus.types or not ctx.corpus._paths(t16):
        return []
    from mounts.sdk.core.decl.decltext import DeclSyntaxError, parse

    try:
        root = parse(text)
    except DeclSyntaxError:
        return []
    return check_keys(ctx, root, t16)


def check_keys(ctx: Ctx, root: Node, t16: str) -> list[str]:
    """Every key path and enum word of a finished decl, checked again (the gate
    the generator runs over everything it writes, hand-built decls included)."""

    bad: list[str] = []

    def visit(node: Node, prefix: tuple[str, ...]) -> None:
        for child in node.children:
            p = prefix + (norm(child.key),)
            path = ".".join(p)
            if not ctx.corpus.has(t16, path, block=child.is_block) and (t16, path) not in EXE_KEYS:
                bad.append(f"{t16} {path}: no 2016 decl writes this key")
            elif not child.is_block and ctx.corpus.is_enum_value(child.value) and not ctx.corpus.enum_ok(t16, path, child.value)                     and unquote(child.value) not in EXE_ENUMS.get((t16, path), ()):
                bad.append(f"{t16} {path} = {child.value}: 2016 writes no such value here")
            if child.is_block:
                visit(child, p)

    visit(root, ())
    return bad


def _unrow(ctx: Ctx, decl: str, rpath: str) -> None:
    ctx.table[:] = [r for r in ctx.table
                    if not (r["decl"] == decl and (r["key"] == rpath or r["key"].startswith(rpath + ".")))]


def dump_json(path: Path, data) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, indent=1), encoding="utf-8")


__all__ = ["Ctx", "OutDecl", "LENGTH_RULE", "PREFIX", "TOKEN", "TYPE_FOLDER", "transform", "validate", "check_keys",
           "check_text",
           "fix_lists", "length", "ms_to_s", "scale", "block", "kv", "q", "write", "LEN", "MS2S", "KEEP",
           "drop_rule", "REPO"]
