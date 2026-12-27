"""Translate only the chosen idle's visual cues into SnapMap's native editor FX events."""

import math
from dataclasses import dataclass, field

from mounts.sdk.core.decl.decltext import Node, parse, quote, unquote, write
from mounts.doom_dark_ages.darkages import legacy_fx
from mounts.doom_dark_ages.darkages.read.presentation import items
from mounts.sdk.doom2016.anim.decltree import block, leaf, q


@dataclass
class Preview:
    rows: list = field(default_factory=list)
    calls: list = field(default_factory=list)
    limits: list = field(default_factory=list)

    def tags(self):
        return {unquote(n.value) for row in self.rows for n in items(row.get("tagNames"))}

    def write(self, folder, tile, clip, available):
        tree, commands = Node("", children=[]), block("events")
        rows, active, stops = [], set(), set()
        for row in self.rows:
            missing = {unquote(n.value) for n in items(row.get("tagNames"))} - available
            if missing:
                name = unquote(row.scalar("name", default='""'))
                raise ValueError(f"Editor preview effect {name!r} in {clip} needs missing model tags: {', '.join(sorted(missing))}")
            rows.append(row)
            active.update(legacy_fx.conditions(row, "startCondition"))
            stops.update(legacy_fx.conditions(row, "stopCondition"))
        if not rows:
            return commands, {"rows": 0, "limits": self.limits}
        table = tree.ensure("edit").ensure("editEvents")
        table.set("num", str(len(rows)))
        for i, row in enumerate(rows):
            row.key = f"item[{i}]"
            table.children.append(row)
        fx = "effects/presentation/editor_idle"
        path = folder / (fx + ".decl")
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(write(tree), encoding="utf-8")
        info = tile.get("edit").ensure("fxInfo")
        info.set("fxDecl", quote(fx))
        info.set("startCondition", '"FX_NONE"')
        info.set("playOnEntityModel", "true")
        anim = block("anim", q(clip))
        for frame, op, slot in sorted(self.calls, key=lambda x: x[0]):
            if slot not in (active if op == "start" else stops):
                continue
            anim.children.append(block("event", q("ae_startFX" if op == "start" else "ae_stopFX"), children=[
                leaf("frame", frame), leaf("row", len(anim.children)), leaf("locked", 0), leaf("fxCondition_t", slot)]))
        if anim.children:
            commands.children.append(anim)
        return commands, {"fx_decl": fx, "rows": len(rows), "frame_commands": len(anim.children),
                          "tags": sorted(self.tags() & available), "limits": self.limits}


def resolve(catalog, folder, model, clip, frames, rate, source, converted):
    plan = Preview()
    _, original = legacy_fx.actor_rows(catalog, source.actor)
    native_conditions, cooked_conditions = {"FX_NONE"}, set()
    if converted.actor_fx:
        cooked = parse((folder / (converted.actor_fx + ".decl")).read_text(encoding="utf-8"))
        gameplay = items(cooked.find("edit", "editEvents"))
    else:
        gameplay = ()
    source_rows = model.find("edit", "animEvents", "animEventMap", quote(clip), "eventMap")
    candidates = source.events.get(clip, ())
    for evt in sorted(candidates, key=lambda e: (e["frame"], e["row"])):
        entry = source_rows.get(quote(evt["id"])) if source_rows else None
        entry = entry or (source_rows.get(evt["id"]) if source_rows else None)
        if not evt["enabled"] or entry and items(entry.find("details", "requiredConditions")):
            continue
        frame = min(max(0, frames - 2), max(0, math.floor(evt["frame"] + .5)))
        op = {"ae_startFX": "start", "ae_stopFX": "stop", "ae_startFXWithAutoStop": "start"}.get(evt["handle"])
        direct = None
        if op and evt["arguments"] and (slot := evt["arguments"][0].get("fxCondition_t")):
            if evt["handle"] == "ae_startFXWithAutoStop" and len(evt["arguments"]) > 1 and any(evt["arguments"][1].values()):
                plan.limits.append({"frame": frame, "source_joint_override": evt["arguments"][1]})
                continue
            direct = (frame, op, slot)
            native_conditions.add(slot)
            plan.calls.append(direct)
            if evt["handle"] == "ae_startFXWithAutoStop":
                # The editor handles only the condition. A wrap returns to frame zero.
                plan.calls.insert(0, (0, "stop", slot))
        command = converted.commands.get((clip, evt["id"]))
        if not command:
            continue
        symbol, args = command
        if symbol in ("ae_startFX", "ae_stopFX"):
            slot = unquote(args[0][1])
            cooked_conditions.add(slot)
            call = (frame, "start" if symbol == "ae_startFX" else "stop", slot)
            if call != direct:
                plan.calls.append(call)
        if symbol != "ae_notify" or not (cue := unquote(args[0][1])).startswith("darkages:effect:"):
            continue
        for action in converted.effect_cues[cue.removeprefix("darkages:effect:")]:
            slot = action.get("slot", "")
            if action.get("guard") or action["op"] not in ("start", "stop"):
                plan.limits.append({"frame": frame, "host_operation": action["op"], "guard": action.get("guard")})
                continue
            if action.get("paths"):
                plan.limits.append({"frame": frame, "host_driven_paths": sorted({p["kind"] for p in action["paths"]})})
            if not slot.startswith("FX_"):
                plan.limits.append({"frame": frame, "host_driven_slot": slot})
                continue
            cooked_conditions.add(slot)
            at = (frame + round(action.get("delay", 0) * rate)) % max(1, frames - 1)
            call = (at, action["op"], slot)
            if call != direct:
                plan.calls.append(call)
    for row in original:
        if row.scalar("enabled") == "false" or native_conditions.isdisjoint(legacy_fx.conditions(row, "startCondition")):
            continue
        rows, audit = legacy_fx.convert(catalog, folder, row)
        plan.rows.extend(rows)
        plan.limits.extend(s for s in audit if s.get("source_only_light_fields") or s.get("status") == "source-only")
    legacy_bodies = {write(row) for row in plan.rows}
    for row in gameplay:
        if not cooked_conditions.isdisjoint(legacy_fx.conditions(row, "startCondition")) and write(row) not in legacy_bodies:
            plan.rows.append(row.copy())
    return plan
