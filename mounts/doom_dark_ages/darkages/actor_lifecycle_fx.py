"""Resolve source FX graph entry points reached outside model animation."""

from collections import defaultdict

from mounts.doom_dark_ages.darkages.read import fxdispatch, fxflow, logicfx
from mounts.doom_dark_ages.darkages.read.presentation import edit
from mounts.sdk.doom2016.units import metres_to_units


DEATH = ("code/game", fxdispatch._identity("logicLibrary:code/game:AI/Host/OnDeath"))


def schedules(catalog, presentation, routes):
    def duration(particle):
        value = float(edit(catalog, "particle", particle).scalar("maxSystemDuration", default="0"))
        return value/1000 if value > 0 else None

    result = defaultdict(list)
    for source in presentation.effects:
        if not source["enabled"]:
            continue
        name = source["name"]
        graph = fxdispatch.Graph.read(catalog, name)
        entries = {"spawn": [(n, 0) for n in graph.nodes if graph.kind(n) == fxdispatch._class("Begin")]}
        entries["death"] = [(n, 5) for n in graph.receivers(*DEATH)]
        for mode, route in routes.items():
            entries[mode] = [(n, 5) for lib, ident in route.get("entry_events", ()) for n in graph.receivers(lib, ident)]
        variables = logicfx._rows(logicfx._edit(catalog, catalog.find("logicFX", name)), "variables")
        flow = fxflow.Flow(graph, variables, source["settings"].get(name.replace("/", "_"), {}), duration)
        for key, receivers in entries.items():
            for node, pin in receivers:
                selected = flow.resolve(node, {}, presentation.wounds, output=pin, audio=True)
                if any(selected.get(kind) for kind in ("start", "stop", "world", "models", "sounds", "omitted")):
                    result[key].append(dict(selected, graph=name))
    return dict(result)


def sound_actions(folder, flows, references):
    from mounts.sdk.core.decl.decltext import Node, quote, write
    from mounts.doom_dark_ages.darkages.particles import _store
    from hashlib import sha256
    actions = []
    for flow in flows:
        for action in flow.get("sounds", ()):
            ref = references.get(action["source"])
            location = f"Sound {action['source']} in logicFX {flow['graph']}"
            if not ref:
                raise ValueError(f"{location} has no converted sound declaration")
            if action["guard"] or action["delay"]:
                raise ValueError(f"{location} requires unsupported sound timing or conditions "
                                 f"(delay={action['delay']}, guard={action['guard']})")
            if action["world"]:
                speaker = Node("",children=[])
                speaker.set("class",quote("idSpeaker"))
                ed = speaker.ensure("edit")
                ed.set("soundShader",quote(ref))
                ongoing = ed.ensure("dontStopSounds")
                ongoing.set("num", "1")
                ongoing.set("item[0]", quote(ref))
                ed.set("waitForTrigger","true")
                ed.set("wait","0")
                text = write(speaker)
                emitter = "entities/presentation/speaker_" + sha256(text.encode()).hexdigest()[:16]
                _store(folder,emitter+".decl",text)
                actions.append({"op":"world_sound","effect":emitter,"guard":[]})
            else:
                actions.append({"op":"sound","sound":ref,"guard":[]})
    return actions


def death_effect(catalog, folder, flows):
    from mounts.doom_dark_ages.darkages import particles
    from mounts.doom_dark_ages.darkages.impact_fx import write_emitter

    schedule, receipt = [], []
    for flow in flows:
        for action in flow["start"]:
            if action["guard"] or action["tags"] or action["delay"] or len(set(action["scale"])) != 1:
                receipt.append({"graph": flow["graph"], **action, "reason": "death effect requires an actor-bound or delayed start"})
                continue
            rows = []
            stages = particles._particle(catalog, folder, action["particle"], False, action["scale"][0], rows,
                                         model_effects=True, instance_color=action["color"])
            record = {"graph": flow["graph"], **action, "stages": stages}
            receipt.append(record)
            if not rows:
                continue
            for row in rows:
                delay = float(row.scalar("delay","x",default="0"))
                end = action["duration"] + action["fade_out"] - delay
                duration = min(end,float(row.scalar("duration",default=str(end))))
                row.set("duration",str(max(0.,duration)))
                row.set("fadeInTime", str(action["fade_in"]))
                row.set("fadeOutTime", str(max(0.,duration - (action["duration"]-delay))))
            _, record["effect"], entity = write_emitter(folder, rows, "death")
            record["emitter"] = entity
            schedule.append({"op": "world", "effect": entity, "guard": [],
                "position": [{"axis": c, "offset": metres_to_units(v)} for c, v in zip("xyz", action["offset"], strict=True)],
                "lifetime": action["duration"] + action["fade_out"]})
        for operation in ("world", "models", "stop"):
            for action in flow.get(operation, ()):
                receipt.append({"graph": flow["graph"], "operation": operation, "action": action,
                                "reason": "no independent death dispatch for this operation"})
        if flow["omitted"]:
            receipt.append({"graph": flow["graph"], "omitted": flow["omitted"]})
    return schedule, receipt
