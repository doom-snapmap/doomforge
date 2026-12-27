"""Read a character's instance switch and translate it to material frame commands.

The character passes read a scalar. A missing vec4 writes ones and a
zero x reveals the ordinary body. The host's refractive pass samples the
previous frame unconditionally, so change the material on that actor at
the authored frame. No extra surfaces, visibility bits or shader files.
"""

from collections import Counter

from mounts.sdk.core.decl.decltext import unquote
from mounts.sdk.core.decl.inherit import effective_items, resolved
from mounts.sdk.doom2016.anim import decltree as md
from mounts.doom_eternal.eternal.read.decls import EternalDecls
from mounts.doom_eternal.eternal.rules.chassis.names import read
from mounts.doom_eternal.eternal.rules.effects.fxbuild import eternal_parm_value


INSTANCE = "instancespectre"


def switches(fx):
    """Return the active start conditions that write the instance scalar."""
    events = fx.find("edit", "editEvents")
    starts = {}
    for row in events.children if events else ():
        if not row.key.startswith("item[") or unquote(row.scalar("enabled") or "") == "false":
            continue
        rp = row.get("renderParmParms")
        if (not rp or unquote(row.scalar("type") or "") != "FX_RENDERPARM"
                or unquote(rp.scalar("declRenderParm") or "").lower() != INSTANCE):
            continue
        value = eternal_parm_value(rp)
        if value is None or value[0] not in (0, 1):
            raise ValueError(f"unsupported cloak value at {row.key}: {value}")
        state = bool(value[0])
        conditions = row.get("startCondition")
        for c in conditions.children if conditions else ():
            if c.key.startswith("item["):
                token = unquote(c.value)
                if token == "FX_NONE":
                    continue
                if starts.setdefault(token, state) != state:
                    raise ValueError(f"ambiguous cloak condition {token}")
    return starts


def selection(emitter):
    """Only the selected behavior and its own effect may enable cloaking."""
    if f"generated/decls/renderparm/{INSTANCE}.decl" not in emitter.by_name:
        return None
    src = EternalDecls(emitter.inventory_path)

    def tree(kind, name):
        return src.tree(kind, name) if src.has(kind, name) else None

    actor = read(emitter.recipe["demon"], emitter.recipe, tree)
    behavior = resolved(tree, "aibehavior", actor.behavior)
    if not behavior or behavior.scalar("edit", "isSpectre") != "true":
        return None
    starts = switches(src.tree("fx", actor.fx))
    if set(starts.values()) != {False, True}:
        raise ValueError(f"{actor.fx} lacks a complete cloak and reveal pair")
    web = md.parse_text(src.text("animweb", "animweb/" + actor.animweb))
    graphs = (src.tree("aifsmmanager", name) for name in src.names("aifsmmanager"))
    entries = entry_commands(web, graphs, starts)
    return starts, src.text("md6def", "md6def/" + actor.md6), entries


def entry_commands(web, graphs, starts):
    """Mirror non-frame triggers at entry to the corresponding native clips.

    Surface overrides are local to each peer. Both peers can run commands
    in the death node and the graph's return to combat idle.
    Do not apply the idle fallback to graphs without that transition.
    """
    targets = {}
    if "FX_START_DEATH_1" in starts:
        targets["death", "death"] = "FX_START_DEATH_1"
    for graph in graphs:
        for link in effective_items(graph.find("edit", "links")):
            obj = link.get("object")
            if not obj or unquote(obj.scalar("endNode") or "") != "idle":
                continue
            trans = obj.get("transitionType")
            if not trans or unquote(trans.scalar("className") or "") != "OC_AttackIdle":
                continue
            for snippet in effective_items(trans.find("object", "onTakenSnippets")):
                if unquote(snippet.scalar("className") or "") != "idAISnippet_Shared_FXConditions":
                    continue
                for item in effective_items(snippet.find("object", "startConditions")):
                    key = unquote(item.value)
                    if key in starts:
                        targets["hands_combat", "idle"] = key
    entries = {}
    for (subweb, node), condition in targets.items():
        group = web.find("subWebs").find("subWeb", subweb)
        action = group.find("node", node) if group else None
        trees = action.find("blendTrees") if action else None
        for tree in trees.all("tree") if trees else ():
            anims = tree.find("anims")
            for alias in anims.all("alias") if anims else ():
                clip = alias.find("name").name
                if entries.setdefault(clip, condition) != condition:
                    raise ValueError(f"ambiguous cloak entry on {clip}")
    return entries


def _pain_commands(source, starts, names):
    """The host uses dedicated vulnerable stagger clips for this pain branch.

    The newer conditional event has no direct host equivalent. The older,
    disabled unconditional rows on the same clips must stay disabled.
    """
    events = md.parse_text(source).find("events")
    for clip in events.all("anim") if events else ():
        for event in clip.all("event"):
            if event.name != "ae_startFX_CheckPainReaction" or event.value("disabled") == "1":
                continue
            condition = event.value("fxCondition_t")
            if condition not in starts or "ANIM_EVENT_FLAG_DISABLED" in (event.value("flags") or ""):
                continue
            if event.value("painType_t") != "PAIN_STAGGER_VULNERABLE" or "/stagger/" not in clip.name:
                raise ValueError(f"unknown conditional cloak event in {clip.name}")
            yield names.salted(clip.name), int(float(event.value("frame")) + .5), condition


def bind_events(model, source, names, starts, surfaces, entries=None):
    """Write the stock ae_setMaterial signature, one command per mesh name."""
    events = model.find("events")
    if events is None:
        raise ValueError("the cloaked actor has no animation events")
    schedule = {}
    for clip in events.all("anim"):
        for event in clip.all("event"):
            key = event.value("fxCondition_t")
            if (event.name in ("ae_startFX", "ae_startFXWithAutoStop") and key in starts
                    and event.value("disabled") != "1"
                    and "ANIM_EVENT_FLAG_DISABLED" not in (event.value("flags") or "")):
                schedule[clip.name, int(event.value("frame")), key] = clip
    commands = list(_pain_commands(source, starts, names))
    commands.extend((names.salted(path), 1, key) for path, key in (entries or {}).items())
    for path, frame, key in commands:
        clip = events.find("anim", path)
        if clip is None:
            clip = md.block("anim", md.q(path))
            events.children.append(clip)
        schedule[path, frame, key] = clip
    counts = Counter()
    for (path, frame, key), clip in schedule.items():
        row = 1 + max((int(c.value("row", "0")) for c in clip.all("event")), default=0)
        for surface, pair in surfaces.items():
            clip.children.append(md.block("event", '"ae_setMaterial"', children=[
                md.leaf("frame", frame), md.leaf("row", row), md.leaf("locked", 0),
                md.leaf("string", md.q(surface)), md.leaf("material", md.q(pair[starts[key]]))]))
            row += 1
        counts[key] += 1
    if {starts[key] for key in counts} != {True, False}:
        raise ValueError("no animation path to both cloak states")
    return dict(counts)
