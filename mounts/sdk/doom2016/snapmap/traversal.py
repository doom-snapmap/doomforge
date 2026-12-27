"""Bind a port's own motions to DOOM 2016's baked, per-monster traversal paths.

Retail 13954591 resolves a foreign path's state in traversalSubwebName on the
actor's own web (Vulkan 0x1404e96d0). Sizes and stock paths come from retail
declarations. Clip displacements come from the converted 2016 animation headers.
"""

from collections import defaultdict
from copy import deepcopy
from dataclasses import dataclass
from functools import lru_cache
import math
from statistics import median

from mounts.sdk.core.decl.decltext import parse, unquote
from mounts.sdk.doom2016.anim.decltree import block, leaf, parse_text, q, unq
from mounts.sdk.doom2016.snapmap import contract, stock
from mounts.sdk.doom2016.snapmap import traversal_motion as root
from mounts.sdk.doom2016.world.aas.traversal_table import MAX_STRETCH, MIN_SQUASH

SUBWEB = "snapmap_traversal"
NONE = "TRAVERSALMONSTERTYPE_NONE"


@dataclass(frozen=True)
class Profile:
    monster: str
    aas: str
    entity: str
    size: tuple


@lru_cache(maxsize=4)
def _stock(index):
    st = stock.StockText(index)
    table = st.tree("universaltraversaltable/universal_traversal_table").find("edit", "table")
    paths = {}
    for row in table.children:
        monster = "TRAVERSALMONSTERTYPE_" + unquote(row.scalar("monster")).replace(" ", "_").upper()
        slots = defaultdict(list)
        for entry in row.get("traversal").children:
            path = unquote(entry.scalar("path"))
            if path and path.rsplit("/", 1)[-1] != "_":
                slots[path].append(unquote(entry.scalar("type")))
        if slots:
            paths[monster] = slots
    profiles = []
    for demon in stock.read(index).values():
        if contract.stock_facts(demon).flying:
            continue
        entity = st.merged("entitydef/" + demon.entitydef)
        behavior = unquote(entity.scalar("edit", "aiEditable", "behaviors", "decl"))
        rule = st.merged("aibehavior/" + behavior)
        monster = unquote(rule.scalar("edit", "traversalBehaviors", "traversalMonsterType"))
        aas = unquote(entity.scalar("edit", "aiConstants", "movement", "aasName"))
        size = entity.find("edit", "clipModelInfo", "size")
        if monster in paths and aas in contract.AAS_NAV and size:
            profiles.append(Profile(monster, aas, demon.entitydef, tuple(float(size.scalar(k)) for k in "xyz")))
    return st, profiles, paths


def profile(index, size, source_type):
    _, ground, _ = _stock(index)
    exact = [p for p in ground if p.monster == source_type]
    # A known traversal identity retains its stock walk class. Otherwise compare
    # all three body dimensions to a real ground actor whose routing hull fits.
    def rank(p):
        return (int(p.aas.removeprefix("aas_monster")) < max(size[:2]),
                sum(math.log(a / b) ** 2 for a, b in zip(size, p.size)), p.entity)

    chosen = min(exact or ground, key=rank)
    if not source_type or source_type == NONE:
        return Profile(NONE, chosen.aas, chosen.entity, chosen.size)
    return chosen


def _clips(node):
    return [unq(a.value("name")) for t in node.find("blendTrees").all("tree")
            for a in t.find("anims").all("alias")]


def _endpoints(model):
    windows = {}
    events = model.find("events")
    for anim in events.all("anim") if events else ():
        starts = [int(event.value("frame")) for event in anim.all("event") if event.name == "ae_animDeltaCorrection"
                  and event.value("aiAnimDCIdealPoint_t") == "IDEALPOINT_TRAVERSAL_ENDPOINT"]
        ends = [int(event.value("frame")) for event in anim.all("event") if event.name == "ae_animDeltaCorrectionEnd"]
        for start in sorted(starts):
            if stop := min((e for e in ends if e > start), default=None):
                windows[anim.name] = (start, stop)
                break
    return windows


def _motion(node, read, windows):
    clips = _clips(node)
    if clips and all(c in windows for c in clips):
        return {clip: root.measure(read(clip), windows[clip]) for clip in clips}


def _span(motions):
    return median(abs(m.span) for m in motions.values()), median(m.height for m in motions.values())


def _private_motion(model, source, dest):
    events = model.find("events")
    event_track = deepcopy(events.find("anim", source))
    event_track.head[1] = q(dest)
    if existing := events.find("anim", dest):
        if existing != event_track:
            raise ValueError(f"Different events already exist on traversal clip {dest}")
    else:
        events.children.append(event_track)
    aliases = model.find("aliases")
    source_alias = next((n for n in aliases.all("alias") if n.value("anim") == q(source)), None)
    if source_alias:
        new = deepcopy(source_alias)
        new.find("anim").head[1] = q(dest)
        suffix = dest.removesuffix(".md6anim").removeprefix(source.removesuffix(".md6anim"))
        new.find("name").head[1] = q(unq(source_alias.value("name")) + suffix)
        previous = next((n for n in aliases.all("alias") if n.value("name") == new.value("name")), None)
        if previous and previous != new:
            raise ValueError(f"Different alias already exists on traversal clip {dest}")
        if not previous:
            aliases.children.append(new)


def _family(name):
    name = name.casefold()
    if "rail" in name:
        return "rail"
    if "ledge" in name and "forward" not in name:
        return "ledge"
    if "forward" in name and "_up_" not in name and "_down_" not in name:
        return "leap"
    return ""


def _fits(x, h, xy, z):
    flat = abs(z) < 4
    if flat != (abs(h) < 4) or (not flat and h * z <= 0):
        return False
    if flat:
        return x > 0 and 1 / MAX_STRETCH <= xy / x <= MAX_STRETCH
    height = z / h
    travel = math.hypot(xy, z) / math.hypot(x, h)
    # Shipped ledges squash more than they stretch. Keep the correction travel
    # consistent with the height change, and refuse overshooting short landings.
    return (MIN_SQUASH <= height <= MAX_STRETCH and MIN_SQUASH <= travel <= MAX_STRETCH
            and 1 / MAX_STRETCH <= travel / height <= MAX_STRETCH and xy >= x * MIN_SQUASH)


def _landing_edges(node, source_group, groups, dest):
    # Native path search cannot use a third, non-hub subweb. Keep each original
    # landing phase in this subweb until its authored exit reaches locomotion.
    for edge in node.find("edges").all("edge"):
        state = edge.find("toState")
        if state is None or edge.children[0] is not state:
            raise ValueError(f"Traversal exit on {node.name} has no destination state")
        sub = edge.find("toSubWeb")
        group = unq(sub.head[1]) if sub else source_group
        target_label = state.name
        target_group = groups.find("subWeb", group)
        target = target_group.find("node", target_label) if target_group else None
        if group == source_group and target:
            target_label = f"{group}__{target_label}"
            if not dest.find("node", target_label):
                helper = deepcopy(target)
                helper.head[1] = q(target_label)
                dest.children.append(helper)
                _landing_edges(helper, group, groups, dest)
            group = dest.name
        state.head[1] = q(target_label)
        if sub:
            sub.head[1] = q(group)
        else:
            edge.children.insert(1, leaf("toSubWeb", q(group)))


def bind(index, monster, web, read, model, emit=None):
    """Populate an actor-local subweb. Copy a complete source node and keep its original exit destinations."""
    if monster == NONE:
        return {"selectors": {}, "unsupported": {}}
    st, _, table = _stock(index)
    selectors = table[monster]
    groups = web.find("subWebs")
    sources = [s for s in groups.all("subWeb") if s.name != SUBWEB and
               s.name.casefold().split("_")[-1] in ("traversal", "traversals")]
    props = sources[0].find("props") if sources else None
    dest = block("subWeb", q(SUBWEB), children=[deepcopy(props)] if props else [])
    source_nodes = []
    windows = _endpoints(model)
    for source in sources:
        for node in source.all("node"):
            family = _family(node.name)
            if family and (motion := _motion(node, read, windows)):
                source_nodes.append((source.name, node, family, *_span(motion), motion))
    report, unsupported = {}, {}
    stock_webs = {}
    for path, slots in sorted(selectors.items()):
        owner, sub, state = path.rsplit("/", 2)
        if owner not in stock_webs:
            stock_web = parse_text(st.text("animweb/" + owner))
            models = stock_web.find("props").find("modelInfos").children
            stock_windows = {}
            for info in models:
                stock_windows.update(_endpoints(parse_text(st.text("md6def/" + unq(info.key)))))
            stock_webs[owner] = stock_web.find("subWebs"), stock_windows
        stock_subs, stock_windows = stock_webs[owner]
        stock_node = stock_subs.find("subWeb", sub).find("node", state)
        stock_motions = _motion(stock_node, index.read, stock_windows)
        motion = _span(stock_motions) if stock_motions else None
        # Some short stock jumps have no correction events. Their native table
        # still identifies the size of the level gap.
        if motion is None and all(s.startswith("LEAP_ACROSS_") for s in slots):
            motion = median(float(s.rsplit("_", 1)[-1]) for s in slots), 0.0
        if motion is None:
            unsupported[path] = "the stock motion has no measured endpoint correction window"
            continue
        xy, z = motion
        families = {slot.split("_", 1)[0].lower() for slot in slots}
        family = _family(state)
        if family in families:
            families = {family}
        flat = abs(z) < 4
        candidates = [(group, n, x, h, clips) for group, n, kind, x, h, clips in source_nodes
                      if kind in families and _fits(x, h, xy, z)]
        stock_motion = min(stock_motions.values(), key=lambda m: (abs(abs(m.span) - xy), abs(m.height - z))) if stock_motions else None
        candidates.sort(key=lambda v: (abs(v[2] - xy) if flat else abs(v[3] - z), abs(v[2] - xy), v[0], v[1].name))
        reason = "no source motion has a matching family, direction and correction span"
        for source_group, node, x, h, source_motions in candidates:
            try:
                variants = {clip: body for clip, original in source_motions.items()
                            if stock_motion and (body := root.match_runout(read(clip), windows[clip], original, stock_motion))}
            except root.NoLandingKey as exc:
                reason = str(exc)
                continue
            break
        else:
            unsupported[path] = reason
            continue
        alias = deepcopy(node)
        alias.head[1] = q(state)
        _landing_edges(alias, source_group, groups, dest)
        if dest.find("node", state):
            raise ValueError(f"Stock traversal selectors disagree on state {state}")
        dest.children.append(alias)
        report[path] = {"source": source_group + "/" + node.name, "slots": sorted(slots),
                        "stock_delta": [round(xy, 2), round(z, 2)], "source_delta": [round(x, 2), round(h, 2)]}
        if variants:
            adapted = {}
            for clip, body in variants.items():
                target = clip.removesuffix(".md6anim") + "__snapmap_" + state + ".md6anim"
                _private_motion(model, clip, target)
                if emit:
                    emit(target, body)
                adapted[clip] = target
            for tree in alias.find("blendTrees").all("tree"):
                for ref in tree.find("anims").all("alias"):
                    if target := adapted.get(unq(ref.value("name"))):
                        ref.find("name").head[1] = q(target)
            report[path]["landing_runout"] = {c.rsplit("/", 1)[-1]: t.rsplit("/", 1)[-1] for c, t in adapted.items()}
    previous = groups.find("subWeb", SUBWEB)
    if previous and previous != dest:
        raise ValueError(f"Animation web already contains a different {SUBWEB} subweb")
    if report and not previous:
        groups.children.append(dest)
        states = web.find("states")
        for node in dest.all("node"):
            if not states.find("state", node.name):
                states.children.append(block("state", q(node.name)))
    return {"selectors": report, "unsupported": unsupported}


def verify(index, folder, actor_path, tile_path, receipt):
    """Check the installed actor, Toybox, model and every selector against the recorded conversion."""
    if not isinstance(receipt, dict):
        raise ValueError("missing traversal conversion record")
    actor = parse((folder / actor_path).read_text(encoding="utf-8")).get("edit")
    tile = parse((folder / tile_path).read_text(encoding="utf-8")).get("edit")
    aas = unquote(actor.scalar("aiConstants", "movement", "aasName"))
    flying = receipt.get("mode") == "flight"
    if aas != receipt.get("aas") or contract.nav_of(aas, flying) != unquote(tile.scalar("navMeshType")):
        raise ValueError("Toybox and actor navigation classes differ")
    if flying:
        from mounts.sdk.doom2016.snapmap import flight
        mode = unquote(actor.scalar("aiConstants", "movement", "defaultMovementMode"))
        component = unquote(actor.scalar("aiConstants", "components", "ptr", flight.SLOT, "componentDecl"))
        if mode != flight.MODE or not component or not (folder / (component + ".decl")).is_file():
            raise ValueError("Flying actor lacks its native air movement mode or flight component")
        if receipt.get("profile") != NONE or receipt.get("monster") != NONE:
            raise ValueError("Flying actor declares a ground traversal class")
    def decl(*keys):
        return folder / (unquote(actor.scalar(*keys)) + ".decl")
    behavior = parse(decl("aiEditable", "behaviors", "decl").read_text(encoding="utf-8"))
    settings = behavior.find("edit", "traversalBehaviors")
    monster = unquote(settings.scalar("traversalMonsterType")) if settings else NONE
    if monster != receipt.get("monster"):
        raise ValueError("actor traversal class differs from its conversion record")
    if monster != NONE and unquote(settings.scalar("traversalSubwebName")) != SUBWEB:
        raise ValueError("actor traversal subweb is missing")
    web = parse_text(decl("aiConstants", "animation", "animWebs", "animWebs[0]").read_text(encoding="utf-8"))
    model = parse_text(decl("renderModelInfo", "model").read_text(encoding="utf-8"))
    groups = web.find("subWebs")
    actual = groups.find("subWeb", SUBWEB)
    if actual:
        states = web.find("states")
        if not states or any(not states.find("state", n.name) for n in actual.all("node")):
            raise ValueError("cooked traversal node is absent from the animation state table")
        groups.children.remove(actual)
    def read(clip):
        return (folder / clip).with_suffix(".bmd6anim").read_bytes()
    def check_clip(clip, expected):
        if read(clip) != expected:
            raise ValueError(f"cooked traversal root differs on {clip}")
    model_counts = tuple(len(model.find(k).children) for k in ("events", "aliases"))
    result = bind(index, receipt["profile"], web, read, model, check_clip)
    if model_counts != tuple(len(model.find(k).children) for k in ("events", "aliases")):
        raise ValueError("cooked model lacks traversal clip events or aliases")
    if (groups.find("subWeb", SUBWEB) != actual or bool(result["selectors"]) != (monster != NONE)
            or any(result[key] != receipt.get(key) for key in result)):
        raise ValueError("cooked traversal nodes differ from their source motions or native selectors")
    return {"supported": len(result["selectors"]), "unsupported": result["unsupported"]}
