"""Shared 2016 camera-space weapon models, animation commands and hands state graph."""
from dataclasses import replace
from functools import lru_cache
from pathlib import Path

from mounts.sdk.doom2016.anim.editor import md6def_tail
from mounts.sdk.doom2016.modfolder.stock2016 import StockIndex
from mounts.sdk.doom2016.weapon import hands as wh
from mounts.sdk.doom2016.weapon.carrier import CameraSpaceCarrier

STOCK_HANDS = "md6/player/human/base/assets/mesh/marine.md6skl"


@lru_cache(maxsize=1)
def stock_hands(install, *, custom_hands_only=False):
    stock = StockIndex(Path(install))
    web = stock.read("generated/decls/animweb/player/fp_hands_mp.decl").decode("latin-1")
    host = wh.read_host_subweb(web, "assault_rifle_heavy_ar")
    idle = next(node for node in host.nodes if node.name == "idle")
    hands = next(tree for tree in idle.trees if tree.model_index == 0)
    carrier = CameraSpaceCarrier.from_idle(stock.read(STOCK_HANDS), STOCK_HANDS, stock.read(hands.anims[0].clip),
                                           custom_hands_only=custom_hands_only)
    return stock, carrier, host


def event_block(clip, events):
    if not events:
        return ""
    out = [f'\t\tanim "{clip}" {{']
    for row, (frame, event, operand) in enumerate(events):
        out.extend((f'\t\t\tevent "{event}" {{', f'\t\t\t\tframe {frame}', f'\t\t\t\trow {row}', '\t\t\t\tlocked 0'))
        if isinstance(operand, bool):
            out.append(f'\t\t\t\tbool {int(operand)}')
        elif isinstance(operand, tuple):
            out.extend(f'\t\t\t\tstring "{s}"' for s in operand)
        elif isinstance(operand, int):
            out.append(f'\t\t\t\tint {operand}')
        elif operand:
            out.append(f'\t\t\t\tsound "{operand}"')
        out.append('\t\t\t}')
    return "\n".join(out + ['\t\t}']) + "\n"


def md6(mesh_ref, events="", aliases=(), *, fx_joints=(), contact=None, tags=None, tag_rotations=None):
    named = "".join(f'\t\talias {{\n\t\t\tname "{name}"\n\t\t\tanim "{clip}"\n\t\t}}\n'
                    for name, clip in aliases)
    # idFXManager resolves _info tags on the view's weapon md6Def.
    mount = {joint: joint for joint in fx_joints}
    if "tag_flash" in mount:
        mount.update(muzzle="tag_flash", muzzle_right="tag_flash")
    if "tag_brass" in mount:
        mount.update(shell_eject="tag_brass", shell_eject_right="tag_brass")
    mount.update(tags or {})
    points = [(tag, joint, 0.0) for tag, joint in mount.items()]
    if contact:
        # Stock forward melee uses an _info tag offset from model origin.
        # Its start event sweeps from the owner to this gameplay point.
        joint, reach = contact
        points.append(("melee_trace", joint, reach))
    def rotation(tag):
        q = (tag_rotations or {}).get(tag, (0, 0, 0, 1))
        return " ".join(f"{v:.9g}" for v in q)

    tags = "".join(f'\t\t\ttag "{tag}" {{\n\t\t\t\ttrans ( {forward:g} 0 0 )\n'
                   f'\t\t\t\trot ( {rotation(tag)} )\n\t\t\t\tparent "{joint}"\n\t\t\t}}\n'
                   for tag, joint, forward in points)
    props = '\t\tprop "_info" {\n' + tags + '\t\t}\n' if tags else ""
    return ('{\n\tinit {\n\t\tmesh "' + mesh_ref + '"\n\t\toffset ( 0 0 0 )\n\t\tcalcRefBoundsFromJoints 0\n\t}\n'
            '\tuserProps {\n\t}\n\tjointGroups {\n\t}\n\tevents {\n' + events + '\t}\n\taliases {\n' + named + '\t}\n' +
            md6def_tail(props) + '}\n')


def write(folder, rel, data):
    path = Path(folder) / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data.encode("ascii") if isinstance(data, str) else data)


def edge(target, *, end=False, blend=0):
    parms = {"sourceStartFrame": blend if (end and blend > 0) else 0,
             "sourceDuration": blend if (end and blend > 0) else (0 if end else 32767),
             "destStartFrame": 0,
             "destDuration": blend}
    if end:
        parms["sourceEndRelative"] = True
    return wh.HandsEdgeSpec(target, blend_parms=parms)


def merged_edges(node, additions):
    edges = []
    for edge in node.edges:
        # Stock filters are paths to clips the custom node never plays.
        params = {key: val for key, val in edge.blend_parms.items() if key not in wh.CLIP_FILTERS}
        mapped = replace(edge, blend_parms=params)
        if mapped not in edges:
            edges.append(mapped)
    for edge in additions:
        if not any(e.to_subweb is None and e.to_state == edge.to_state for e in edges):
            edges.append(edge)
    return tuple(edges)


def trees(clip_names, carrier_rate, loop, *, allow_zoom=False, visual_rate=1.0, hands_ads=None):
    wrap = "WRAP_REPEAT" if loop else "WRAP_CLAMP"
    carrier, hip, ads = clip_names
    def tree(index, base, sighted, rate):
        names = (base, sighted) if sighted else (base,)
        eq = "Lerp(anim0,anim1,zoomPCT)" if sighted else "anim0"
        return wh.HandsTreeSpec(index, eq, tuple(wh.HandsAliasSpec(name, wrap, rate) for name in names))
    return tree(0, carrier, hands_ads, carrier_rate), tree(1, hip, ads if allow_zoom else None, visual_rate)


def empty_variant(full, empty, *, blend_hands=False):
    def blend(a, b):
        if len(a.anims) == 2 and len(b.anims) == 2:
            eq = "Lerp(Lerp(anim0,anim2,weaponLoadedBlend),Lerp(anim1,anim3,weaponLoadedBlend),zoomPCT)"
        else:
            eq = "Lerp(anim0,anim1,weaponLoadedBlend)"
        return replace(a, blend_eq=eq, anims=(*a.anims, *b.anims))
    return blend(full[0], empty[0]) if blend_hands else full[0], blend(full[1], empty[1])


def clamp_edge_frames(nodes, clip_frames):
    """Clamp every animWeb edge's frame parameters against actual clip lengths.

    Prevents runtime 'blend from X to Y is out of range' console spam across all
    weapons and states (including short idle/dryfire/bringup/unmapped host states).
    """
    node_min = {}
    for node in nodes:
        counts = [clip_frames[a.clip] for t in node.trees for a in t.anims if a.clip in clip_frames]
        node_min[node.name] = min(counts) if counts else 2
    clamped = []
    for node in nodes:
        src_len = max(2, node_min.get(node.name, 2))
        src_max = src_len - 1
        new_edges = []
        for edge in node.edges:
            if edge.to_subweb is not None:
                new_edges.append(edge)
                continue
            dst_len = max(2, node_min.get(edge.to_state, 2))
            dst_max = dst_len - 1
            bp = dict(edge.blend_parms)
            end_rel = bool(bp.get("sourceEndRelative"))
            s_start = int(bp.get("sourceStartFrame", 0))
            s_dur = int(bp.get("sourceDuration", 32767))
            d_start = int(bp.get("destStartFrame", 0))
            d_dur = int(bp.get("destDuration", 0))
            if end_rel:
                if src_max <= 1:
                    # idAnimWeb flags sourceEndRelative with 0/0 as out of range; convert to open window.
                    bp.pop("sourceEndRelative", None)
                    s_start = 0
                    s_dur = 32767
                else:
                    s_start = max(1, min(s_start, src_max - 1))
                    if s_dur != 32767:
                        s_dur = max(1, min(s_dur, s_start))
            else:
                s_start = max(0, min(s_start, max(0, src_max - 1)))
                if s_dur != 32767:
                    s_dur = max(0, min(s_dur, max(0, src_max - s_start)))
            d_start = max(0, min(d_start, max(0, dst_max - 1)))
            d_dur = max(0, min(d_dur, max(0, dst_max - 1)))
            bp["sourceStartFrame"] = s_start
            bp["sourceDuration"] = s_dur
            bp["destStartFrame"] = d_start
            bp["destDuration"] = d_dur
            new_edges.append(replace(edge, blend_parms=bp))
        clamped.append(replace(node, edges=tuple(new_edges)))
    return clamped


def web_nodes(host, actions, air_trees=None, *, segmented=False, include_intro=True, blend_idle_hands=False, blend_hands=False):
    roles = {"shoot_grenade": "shoot", "generic_hide": "bringdown",
             "generic_unhide": "bringup", "throw_bringup": "bringup",
             "melee_miss": "melee"}
    out = []
    empty = {"idle": "idle_empty", "shoot": "lastshot", "shoot_again": "lastshot",
             "bringup": "bringup_empty", "bringdown": "bringdown_empty"}
    for node in host.nodes:
        role = roles.get(node.name, node.name if node.name in actions else "idle")
        extra = []
        if node.name in ("idle", "reload", "reloadfromempty", "shoot", "shoot_again", "dryfire"):
            extra.extend((edge("melee_into"), edge("sprint_in"), edge("bringdown")))
        if node.name == "bringdown" and include_intro:
            extra.append(edge("bringup_intro", end=True))
        if segmented and node.name == "reload":
            # Repeating segmented reload MUST have a non-zero end-relative exit window
            # (matching stock shotgun: sourceStartFrame=3, sourceDuration=3, destDuration=3)
            # so WRAP_REPEAT crosses cleanly into reloadout instead of looping infinitely,
            # plus an immediate shoot edge so firing interrupts shell insertion.
            edges = [edge("reloadout", end=True, blend=3), edge("reloadoutfromempty", end=True, blend=3),
                     edge("shoot", blend=3), edge("bringdown", blend=3), edge("melee_into"), edge("sprint_in")]
        elif node.name in ("reload", "reloadfromempty"):
            # An ordinary reload finishes on blend=0 so ejected stripper clips / magazines
            # snap instantaneously to idle bind pose instead of flying sideways across view.
            edges = [edge("idle", end=True, blend=0), edge("bringdown", blend=3), edge("melee_into"), edge("sprint_in")]
        elif node.name == "dryfire":
            edges = [edge("idle", end=True, blend=0), edge("bringdown"), edge("melee_into"), edge("sprint_in")]
            if segmented:
                edges.append(edge("reloadinto"))
            else:
                edges.extend((edge("reload"), edge("reloadfromempty")))
        else:
            edges = list(merged_edges(node, extra))
            if segmented:
                # Native pathfinder routes idle -> reloadinto -> reload when no direct -> reload edge exists.
                edges = [e for e in edges if not (e.to_subweb is None and e.to_state in ("reload", "reloadfromempty"))]
                if node.name in ("idle", "shoot", "shoot_again"):
                    edges.append(edge("reloadinto"))
        trees = actions[role]
        if role in empty and empty[role] in actions:
            trees = empty_variant(trees, actions[empty[role]],
                                  blend_hands=blend_hands or (blend_idle_hands and role == "idle"))
        if air_trees and node.name in air_trees:
            trees = (air_trees[node.name], trees[1])
        if role in ("shoot", "shoot_again"):
            # idHands publishes the active weapon's clip interval as a playback
            # rate. Apply it to both the event carrier and the complete
            # visual blend, including ADS and last-shot clips.
            trees = tuple(replace(t, blend_eq=t.blend_eq + "*shootAnimRate") for t in trees)
        out.append(replace(node, trees=trees, edges=tuple(edges)))
    if segmented:
        out.append(wh.HandsNodeSpec("reloadinto", actions["reloadinto"],
                                    (edge("reload", end=True, blend=3), edge("shoot", blend=3),
                                     edge("bringdown", blend=3), edge("melee_into"), edge("sprint_in"))))
        out.append(wh.HandsNodeSpec("reloadout", actions["reloadout"],
                                    (edge("idle", end=True, blend=0), edge("shoot"),
                                     edge("bringdown", blend=3), edge("melee_into"), edge("sprint_in"))))
        out.append(wh.HandsNodeSpec("reloadoutfromempty", actions["reloadout"],
                                    (edge("idle", end=True, blend=0), edge("shoot"),
                                     edge("bringdown", blend=3), edge("melee_into"), edge("sprint_in"))))
    if include_intro:
        out.append(wh.HandsNodeSpec("bringup_intro", actions["bringup_intro"], (edge("idle", end=True), edge("bringdown"))))
    out.append(wh.HandsNodeSpec("sprint_in", actions["sprint_in"], (edge("sprint", end=True), edge("sprint_out"), edge("bringdown"))))
    out.append(wh.HandsNodeSpec("sprint", actions["sprint"], (edge("sprint_out"), edge("bringdown"))))
    out.append(wh.HandsNodeSpec("sprint_out", actions["sprint_out"], (edge("idle", end=True), edge("bringdown"), edge("shoot"))))
    return out
