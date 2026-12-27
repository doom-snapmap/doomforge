"""Emit source graph events that place one-shot effects in world space."""

from hashlib import sha256
import json

from mounts.sdk.doom2016.units import metres_to_units


def write_world_events(catalog, folder, presentation, tags, commands, cues, receipt):
    from mounts.doom_dark_ages.darkages.impact_fx import write_world_effect

    definitions = {}
    for clip, events in presentation.events.items():
        for row in events:
            actions = []
            for action in row.get("particles", ()):
                if not row["enabled"] or "position" not in action:
                    continue
                key = json.dumps(action, sort_keys=True)
                if key not in definitions:
                    record = {**action, "events": []}
                    receipt.append(record)
                    absent = {v["tag"] for v in action["position"] if "tag" in v} - tags.keys()
                    if absent:
                        record["reason"] = "missing source position tag: " + ", ".join(sorted(absent))
                        definitions[key] = None, record
                    else:
                        ref, audit = write_world_effect(catalog, folder, action)
                        record.update(audit)
                        definitions[key] = ref, record
                ref, record = definitions[key]
                record["events"].append([clip, row["id"]])
                if ref:
                    axes = [{**a, "offset": metres_to_units(a["offset"])} for a in action["position"]]
                    actions.append({"op": "world", "effect": record["emitter"], "position": axes, "guard": [],
                                    "lifetime": record["lifetime"]})
            if actions:
                idx = clip, row["id"]
                if prior := commands.get(idx):
                    handle, params = prior
                    if handle == "ae_notify":
                        actions = [*cues[json.loads(params[0][1]).removeprefix("darkages:effect:")], *actions]
                    elif handle == "ae_startFX":
                        actions.insert(0, {"op": "start", "slot": params[0][1], "guard": [], "delay": 0, "lifetime": 0})
                    else:
                        raise ValueError(f"Unsupported concurrent world FX command {handle} on {clip}")
                key = sha256(json.dumps(actions, sort_keys=True).encode()).hexdigest()[:16]
                cues[key] = actions
                commands[idx] = ("ae_notify", [("string", json.dumps("darkages:effect:" + key))])
