"""Keep automatic fire on a continuously sampled right-hand animation timeline."""
from dataclasses import replace

import numpy as np

from mounts.cod_waw.codwaw.read.xanim import Track
from mounts.sdk.doom2016.weapon import hands


def repeat_action(action, interval, shots):
    """Tile source poses and notes with one interior native fire frame per round."""
    if action.frame_count < 2 or action.fps <= 0 or interval <= 0 or shots < 1:
        raise ValueError("A repeating fire action needs a positive interval and multiple frames")
    # The wrap update can traverse both frame zero and frame one before the
    # clock restarts. A command at either frame can be delivered twice.
    period = max(3, action.frame_count - 1)
    # WRAP_REPEAT plays the final stored frame before wrapping to frame zero.
    # Storing the first pose again would add an extra frame every cycle.
    count = shots * period
    sample = np.linspace(0, action.frame_count - 1, period + 1)
    phase = np.tile(sample[:-1], shots)
    def repeat(tracks, rotation):
        output = {}
        for name, track in tracks.items():
            if len(track.frames) == 1:
                output[name] = track
                continue
            values = np.array([np.interp(phase, track.frames, component) for component in track.values.T]).T
            if rotation:
                values /= np.linalg.norm(values, axis=1, keepdims=True)
            output[name] = Track(tuple(range(count)), values)
        return output
    notes = tuple((name, (period*i + round(frame*period/(action.frame_count-1))) % count)
                  for i in range(shots) for name, frame in action.notes)
    cycle = replace(action, frame_count=count, loop=True, rotations=repeat(action.rotations, True),
                    translations=repeat(action.translations, False), notes=notes)
    return cycle, tuple(2 + period*i for i in range(shots)), period / (action.fps * interval)


def append_states(nodes, clip_aliases, hands_aliases, edge):
    """Use one continuous held state and allow normal release, reload and action interruption."""
    by_name = {node.name: node for node in nodes}
    idle = by_name["idle"]
    trees = tuple(hands.HandsTreeSpec(i, "Lerp(anim0,anim1,zoomPCT)", tuple(aliases))
                  for i, aliases in enumerate((hands_aliases, clip_aliases)))
    interrupts = tuple(edge(s) for s in ("reload", "reloadfromempty", "bringdown", "melee_into", "sprint_in", "dryfire"))
    routed = []
    replaced = {"shootstate_into", "shootstate", "shootstate_recovery"}
    for node in nodes:
        if node.name in replaced:
            continue
        if any(e.to_state in ("shoot", "shoot_again") and e.to_subweb is None for e in node.edges):
            exits = tuple(e for e in node.edges if e.to_state != "shootstate_into" or e.to_subweb is not None)
            node = replace(node, edges=exits + (edge("shootstate_into"),))
        routed.append(node)
    return [*routed,
            hands.HandsNodeSpec("shootstate_into", trees, (edge("shootstate"), edge("shootstate_recovery"), *interrupts)),
            hands.HandsNodeSpec("shootstate", trees, (edge("shootstate_recovery"), *interrupts)),
            replace(idle, name="shootstate_recovery", edges=(edge("idle"), edge("shootstate_into"), *interrupts))]
