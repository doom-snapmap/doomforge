"""Group events a published actor or the shared player clips use into independently loadable banks."""

from __future__ import annotations

from collections import defaultdict


def event_groups(closure, members: dict[str, set[str]], player: set[str]) -> dict[tuple[str, ...], list[str]]:
    """Group by consumers, keeping actions on the same voices and shared voice limits in one Wwise namespace."""
    leader = {name: name for name in closure.events}
    first = {}

    def root(name):
        while name != leader[name]:
            leader[name] = leader[leader[name]]
            name = leader[name]
        return name

    for name, event_id in closure.events.items():
        nodes = set()
        for aid in closure.objects[event_id]["actions"]:
            act = closure.objects[aid]
            if not act["is_bus"] and act["target"]:
                nodes.add(act["target"])
            nodes.update(i for i, _ in act.get("except", ()))
        todo = list(nodes)
        while todo:
            obj = closure.objects.get(todo.pop(), {})
            for child in obj.get("children", ()):
                if child not in nodes:
                    nodes.add(child)
                    todo.append(child)
        shared = nodes.copy()
        for node in nodes:
            parent = closure.objects.get(node, {}).get("node", {}).get("parent")
            while parent in closure.objects:
                obj = closure.objects[parent]
                props = obj["node"]
                if obj["kind"] != "actor_mixer" or props["adv"]["max_instances"] or props["ranged"]:
                    shared.add(parent)
                parent = props["parent"]
        for node in shared:
            other = first.setdefault(node, name)
            leader[root(other)] = root(name)

    components = defaultdict(set)
    for name in leader:
        components[root(name)].add(name)
    groups = defaultdict(list)
    for events in components.values():
        consumers = () if events & player else tuple(sorted(m for m, needs in members.items() if needs & events))
        groups[consumers].extend(events)
    return {consumers: sorted(names) for consumers, names in sorted(groups.items())}
