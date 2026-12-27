"""The chassis: entityDef, behaviour, threat table, entity damage, movement
graph, wave-blast and laser-targeter components, positioning and targeting,
and the Toybox chain (placeable, Toybox row, encounter, score, strings).

A scripted demon uses DOOM 2016's shared idle and search behavior.
During combat the source graph drives the actor through the script API.
"""

from __future__ import annotations

from mounts.sdk.doom2016.decls.movement import movement_graph
from mounts.sdk.doom2016.snapmap import contract as SM_CONTRACT, stock as SM_STOCK
from mounts.doom_eternal.eternal.rules.chassis.build import resolver
from mounts.doom_eternal.eternal.rules.chassis.core import KEEP, LEN, LENGTH_RULE, PREFIX, Ctx, OutDecl, block, drop_rule, fix_lists, kv, length, q, transform, validate
from mounts.sdk.core.decl.decltext import Node, fmt, num, unquote
from mounts.sdk.doom2016.effects.teleport import TELEPORT_ENTITYDEF, teleport_size

#: fallback monsterType when no stand-in is available
MONSTER_TYPE = "AI_MONSTER_GENERIC"


def _standin_info(ctx: Ctx):
    """Resolve and cache the demon's stock SnapMap stand-in, stock text reader, and stock demon table."""
    cached = getattr(ctx, "_standin_info", None)
    if cached is not None:
        return cached
    from mounts.doom_eternal.eternal.rules.snapmap import contract as snapmap
    st = SM_STOCK.StockText(ctx.stock)
    demons = SM_STOCK.read(ctx.stock)
    tree_of = lambda t, n: ctx.src.tree(t, n) if n and ctx.src.has(t, n) else None
    chosen = snapmap.standin(tree_of, ctx.names.eternal_entity, ctx.recipe, demons)
    cached = (chosen, st, demons)
    ctx._standin_info = cached
    return cached

def _weapon_use(ctx: Ctx, eternal: Node | None) -> Node:
    """The 2016 ``weaponUseBehaviors`` struct from Eternal's: trigger-hold ranges (seconds both; stock
    hellified_marine_rifle writes 0.5 for the far minimum) and the recoil additive."""
    parts: list[Node] = []
    for key in ("minTriggerHoldDurationClose", "minTriggerHoldDurationFar"):
        b = eternal.get(key) if eternal is not None else None
        if b is None:
            continue
        kids = [kv(k, b.scalar(k)) for k in ("minRange", "maxRange") if b.scalar(k) is not None]
        parts.append(block(key, *kids))
        for k in ("minRange", "maxRange"):
            if b.scalar(k) is not None:
                ctx.row(ctx.names.host_behavior, "aiBehavior", f"edit.weaponUseBehaviors.{key}.{k}", b.scalar(k),
                        "aibehavior/" + ctx.names.behavior, f"edit.weaponUseBehaviors.{key}.{k}", b.scalar(k),
                        "copied (seconds both)")
    if eternal is not None and eternal.scalar("recoilAnimAlias") is not None:
        parts.append(kv("recoilAnimAlias", eternal.scalar("recoilAnimAlias")))
    alphas = eternal.get("recoilAnimAlphas") if eternal is not None else None
    if alphas is not None:
        parts.append(block("recoilAnimAlphas", *[kv(k, alphas.scalar(k)) for k in ("minRange", "maxRange")
                                                  if alphas.scalar(k) is not None]))
    return block("weaponUseBehaviors", *parts)


# The name of the weapon-use entry that stands for one replacement of the recoil alias: this prefix and the
# replacement alias (nothing after the prefix when the mapping has no replacement).  The brain's adapter builds
# the same name from the same rows (doomforge/eternal/lua/adapter_product.lua, RECOIL_ENTRY).
RECOIL_ENTRY = "recoil:"


def _alias_remap_entries(ctx: Ctx, edit: Node | None, wub: Node) -> list[tuple[str, Node]]:
    """Eternal's alias remapping of the recoil clip, as weapon-use entries DOOM 2016 can select by name.

    Eternal data: ``idDeclAIBehavior`` ``edit.animation.aliasRemappings`` (a list of ``sourceAlias``,
    ``webNodes``, ``replacementAlias``; reflected "allows remapping of one alias to another when animweb nodes
    are playing").  Every additive alias an AI plays on its channels is passed through it (0x140716C20, nine call
    sites); the recoil play (0x140717740) asks it at each shot for ``weaponUseBehaviors.recoilAnimAlias``: while
    the web plays one of a row's nodes the row's replacement plays, and a row without a replacement gives the
    invalid alias, for which the channel play finds no animation (0x14049B890): no recoil at all.  The first
    row whose source and node match decides.

    DOOM 2016 has no remapping; its recoil play (VK 0x1403D9300) takes the alias of the weapon-use entry the AI
    has selected (``weaponUseBehaviorList``, index at the AI, set by name: VK 0x1404395E0), and plays nothing
    when that entry has no alias.  So each distinct replacement becomes one more entry: the default entry's data
    with the recoil alias replaced (or left out), named ``recoil:<replacement alias>``; the brain selects the
    entry for the node now playing (the product's ``ai:weapon_use``).  A row whose source is another alias has
    no 2016 form here and is reported as dropped.

    Checked on 2 demons (the first carries three rows, all of the recoil alias; the second has no list).
    Grade: read (both executables and the decl); the play in the game waits for live proof (R-MV2)."""
    rows = edit.find("animation", "aliasRemappings") if edit is not None else None
    if rows is None:
        return []
    src = "aibehavior/" + ctx.names.behavior
    recoil = unquote(wub.scalar("recoilAnimAlias"))
    entries: dict[str, Node] = {}
    for item in rows.children:
        if not item.key.startswith("item[") or not item.is_block:
            continue
        source = unquote(item.scalar("sourceAlias"))
        replacement = unquote(item.scalar("replacementAlias")) or ""
        key = f"edit.animation.aliasRemappings.{item.key}"
        if recoil is None or source != recoil:
            ctx.drop(ctx.names.host_behavior, "aiBehavior", key, source, src,
                     "an alias remapping of an alias other than the weapon's recoil: 2016 has no alias remapping "
                     "and only the recoil has a weapon-use entry to carry it")
            continue
        name = RECOIL_ENTRY + replacement
        if name not in entries:
            data = wub.copy()
            data.key = "data"
            data.remove("recoilAnimAlias")
            if replacement:
                data.children.append(kv("recoilAnimAlias", q(replacement)))
            entries[name] = data
        ctx.row(ctx.names.host_behavior, "aiBehavior", f"edit.weaponUseBehaviorList[{name}]", q(replacement), src, key,
                q(replacement), "Eternal's alias remapping of the recoil clip: one weapon-use entry per replacement "
                "(none: the entry has no recoil alias and 2016 plays no recoil); the brain selects it by web node")
    return list(entries.items())


def _firing_additives(ctx, edit: Node, wub: Node) -> list[tuple[str, Node]]:
    """Select a firing additive on the native recoil channel during its FSM window.

    The host plays the additive on each shot, including on remote peers. There
    is no persistent body layer or extra replicated animator to clean up.
    """
    entries = []
    for key in ctx.recipe.get("firing_additives", ()):
        infos = edit.get("additiveAnimInfos")
        rows = [row for row in infos.children if row.is_block and unquote(row.scalar("key")) == key] if infos else []
        if len(rows) != 1 or not rows[0].scalar("anim"):
            raise ValueError(f"missing or ambiguous firing additive {key}")
        row = rows[0]
        alias = unquote(row.scalar("anim"))
        if not alias or row.scalar("loopForever") != "true" or unquote(row.scalar("wrapMode")) != "WRAP_REPEAT":
            raise ValueError(f"firing additive {key} does not loop")
        data = wub.copy()
        data.key = "data"
        data.remove("recoilAnimAlias")
        data.remove("recoilAnimAlphas")
        data.children.extend([kv("recoilAnimAlias", q(alias)),
                              block("recoilAnimAlphas", kv("minRange", 1), kv("maxRange", 1))])
        name = RECOIL_ENTRY + alias
        ctx.row(ctx.names.host_behavior, "aiBehavior", f"edit.weaponUseBehaviorList[{name}]", q(alias),
                "aibehavior/" + ctx.names.behavior, f"edit.additiveAnimInfos.{row.key}.anim", q(alias),
                "the looping fire additive on the weapon's shot channels while the firing state owns it")
        entries.append((name, data))
    return entries


def _r(ctx: Ctx, decl: str, t16: str, key: str, value, src: str, skey: str, svalue, rule: str):
    ctx.row(decl, t16, key, str(value), src, skey, None if svalue is None else str(svalue), rule)


def _resolved(ctx: Ctx, t: str, name: str, *, origins=None) -> Node:
    """The demon's own entityDef or behaviour as its ``inherit`` chain gives it (doomforge.core.decl.inherit): the 2016
    decl is written whole, and an Eternal entityDef may leave its clip size, pain info or monster type to its base (the
    third ported demon's base entityDef and behaviour hold them). Leaves stay the source's nodes, so each keeps its
    ledger credit."""
    from mounts.sdk.core.decl.inherit import resolved

    def read(kind, ref):
        if not ref or not ctx.src.has(kind, ref):
            return None
        raw = ctx.src.tree(kind, ref)
        if origins is not None:
            from mounts.doom_eternal.eternal.rules.chassis.core import source_fields
            origins.update(source_fields(raw, f"{kind}/{ref}"))
        return raw

    tree = resolved(read, t, name)
    if tree is None:
        raise ValueError(f"{t} {name} is not in the demon's closure")
    return tree


# ------------------------------------------------------------------ behaviour
def _trace_alias(edit: Node, alias: dict) -> None:
    """Expose a sprint-only contact trace on the SDK's run gait.

    The two nodes must already have a matching push trace. Copy the
    authored damage and trace group, keeping the sprint node intact.
    """
    src, dst, group = (alias[k] for k in ("from", "to", "group"))
    traces = edit.get("autoSphereModelTraces")
    if traces is None or src.rpartition("/")[0] != dst.rpartition("/")[0]:
        raise ValueError("contact trace alias requires two nodes in one subweb")
    rows = [r for r in traces.children if r.key.startswith("item[")]
    def at(node):
        return {(unquote(r.scalar("traceGroup")), unquote(r.scalar("damageDecl"))): r
                for r in rows if unquote(r.scalar("webNode")) == node}

    source, target = at(src), at(dst)
    matches = [r for (name, _), r in source.items() if name == group]
    if (len(matches) != 1 or any(name == group for name, _ in target)
            or not source.keys() & target.keys() or len(rows) != int(traces.scalar("num"))):
        raise ValueError("missing, incompatible or ambiguous contact trace alias")
    extra = matches[0].copy()
    extra.key = f"item[{len(rows)}]"
    extra.set("webNode", q(dst))
    traces.children.append(extra)
    traces.set("num", str(len(rows) + 1))


def build_behavior(ctx: Ctx) -> Node:
    src = "aibehavior/" + ctx.names.behavior
    # the behaviour's own decl, written over 2016's default behaviour (below): what Eternal's bases hold beside it names
    # their own content (another demon's melee damage, a shared impact table), which the closure does not carry
    tree = ctx.src.tree("aibehavior", ctx.names.behavior)
    base = (getattr(ctx, "recipe", None) or {}).get("combat_behavior_base")
    if base:
        # The child changes a few combat fields. Recover its parent's
        # attack traces and movement, stopping above the common AI defaults.
        from mounts.sdk.core.decl.inherit import overlay

        if unquote(tree.scalar("inherit") or "") != base:
            raise ValueError(f"{src} does not inherit requested combat base {base}")
        tree = overlay([tree, ctx.src.tree("aibehavior", base)])
    e = tree.get("edit")
    if alias := (getattr(ctx, "recipe", None) or {}).get("contact_trace_alias"):
        _trace_alias(e, alias)
        ctx.note("contact trace", alias["from"], alias["to"])
    eternal_monster_type = e.scalar("monsterType")
    from mounts.sdk.doom2016.snapmap import traversal
    eternal_traversal_type = _resolved(ctx, "aibehavior", ctx.names.behavior).scalar(
        "edit", "traversalBehaviors", "traversalMonsterType")
    size = _resolved(ctx, "entitydef", ctx.names.eternal_entity).find("edit", "clipModelInfo", "size")
    ctx.traversal = traversal.profile(ctx.stock, tuple(float(length(size.scalar(k))) for k in "xyz"),
                                      unquote(eternal_traversal_type))
    dmg = e.get("damageBehaviors")
    if dmg is not None:
        dmg.remove("damageStateGraph")
        pg = dmg.get("painGraph")
        if pg is not None and ctx.names.paingraph:
            pg.value = q(PREFIX + ctx.names.paingraph)
    # The SnapMap contract selects the native idle and search layer for scripted actors.
    cfg = e.get("aiFSMManagerDeclLayersConfig")
    if cfg is not None:
        e.children.remove(cfg)
        ctx.drop(ctx.names.host_behavior, "aiBehavior", "edit.aiFSMManagerDeclLayersConfig", cfg.value, src,
                 "Eternal's combat graph runs in Lua; a marked actor uses native idle and search")
    mg = e.find("movementBehaviors", "movementGraph")
    if mg is not None and ctx.names.movement:
        mg.value = q(PREFIX + ctx.names.movement)
    dim = e.get("damageImpactMappings")
    if dim is not None:
        # the mappings that name an impact effect, each with its damage decl (both carried)
        drawn = [(unquote(c.scalar("damageDecl")), unquote(c.scalar("impactEffect"))) for c in dim.children
                 if c.key.startswith("item[") and c.scalar("damageDecl") and c.scalar("impactEffect")]
        e.children.remove(dim)
        e.children.append(block("damageImpactMappings", kv("num", len(drawn)), *[block(
            f"item[{i}]", kv("damageDecl", q(PREFIX + decl)), kv("impactEffect", q(PREFIX + fx)))
            for i, (decl, fx) in enumerate(drawn)]))
    rules = [
        ("edit.damageBehaviors.movingPainSpeed", LEN), ("edit.damageBehaviors.movingDeathSpeed", LEN),
        ("edit.damageBehaviors.slowMovingDeathSpeed", LEN), ("edit.aimOffset", LEN), ("edit.aimOffset_ai", LEN),
        ("edit.movementBehaviors.walkStateTurnRateConfigs.item[].config.baseNormalizationSpeed", LEN),
        ("edit.movementBehaviors.cornerCircleRadius", LEN), ("edit.movementBehaviors.pathBounds*", LEN),
        ("edit.movementBehaviors.curvature_lookAheadDist", LEN), ("edit.movementBehaviors.maintain_*", LEN),
        ("edit.movementBehaviors.inertia_*", LEN), ("edit.movementBehaviors.navMeshPushDist", LEN),
        ("edit.damageBehaviors.painGraph", KEEP), ("edit.movementBehaviors.movementGraph", KEEP),
        ("edit.weaponUseBehaviors.recoilAnimAlias", KEEP),
        ("edit.physics*", drop_rule("2016 holds physics on the entityDef (aiConstants.physics); moved there")),
        ("edit.movement.*", drop_rule("2016 holds movement on the entityDef (aiConstants.movement); moved there")),
        ("edit.animation*", drop_rule("2016 holds animation on the entityDef (aiConstants.animation); moved there")),
        ("edit.voiceOver*", drop_rule("Eternal voice-over decl; the voice lines play from frame events (TY7 bank)")),
        ("edit.gameplayPriorityInfo*", drop_rule("no 2016 key")),
        ("edit.soundInfo.impactSound_possessedWeakpoint", drop_rule(
            "this cue is for a Spirit-possessed weak point; SnapMap has no Spirit possession")),
        ("edit.combat*", drop_rule("no 2016 key (effective range 100 m lives in the weapon's maxRange)")),
    ]
    root = transform(ctx, tree, "aiBehavior", ctx.names.host_behavior, src, rules, resolver(ctx))
    inh = root.get("inherit")
    if inh is not None:
        root.children.remove(inh)
    root.children.insert(0, kv("inherit", q(ctx.stock_ref("aiBehavior", "behaviors/zion/default"))))
    # Monster type (TY10): keep AI_MONSTER_GENERIC so no stock demon's hard-coded
    # C++ component tests (e.g. FUN_1404b7aa0 VK 0x4b7de4 testing 0x10200 and
    # dereferencing idAI2+0x2cd18) reach an actor that lacks that stock subclass.
    monster_type = MONSTER_TYPE
    ctx.monster_type = monster_type
    redit = root.ensure("edit")
    _bind_inherited_graphs(ctx, redit)
    if redit.get("defaultWeaponPrefix") is None:
        origin, prefix = _inherited_field(ctx, "aibehavior", ctx.names.behavior, "defaultWeaponPrefix")
        if prefix is not None:
            redit.set("defaultWeaponPrefix", prefix)
            ctx.row(ctx.names.host_behavior, "aiBehavior", "edit.defaultWeaponPrefix", prefix, "aibehavior/" + origin,
                    "edit.defaultWeaponPrefix", prefix, "the inherited prefix selects the initial relaxed animation")
    for key, value in (("monsterType", monster_type),):
        old = redit.get(key)
        if old is not None:
            redit.children.remove(old)
        redit.children.append(kv(key, q(value)))
    # one "default" weapon-use behaviour, as the stock Revenant's behaviour writes it (an empty list logs
    # "empty weapon use behavior list" at spawn: TB2's live run)
    old = redit.get("weaponUseBehaviorList")
    if old is not None:
        redit.children.remove(old)
    wub = _weapon_use(ctx, e.get("weaponUseBehaviors"))
    data = wub.copy()
    data.key = "data"
    items = [block("item[0]", kv("name", q("default")), data)]
    for name, entry in _alias_remap_entries(ctx, e, wub) + _firing_additives(ctx, e, wub):
        items.append(block(f"item[{len(items)}]", kv("name", q(name)), entry))
    redit.children.append(block("weaponUseBehaviorList", kv("num", len(items)), *items))
    ctx.row(ctx.names.host_behavior, "aiBehavior", "edit.weaponUseBehaviorList.item[0].name", '"default"', "", "", None,
            "the stock form (behaviors of ai/revenant): one default weapon-use behaviour (TB2); the entry's data "
            "carries Eternal's trigger-hold values (the engine reads them, R-M5-fire-aim-turn 1.3 item 5)")
    old = redit.get("weaponUseBehaviors")
    if old is not None:
        redit.children.remove(old)
    redit.children.append(wub)
    # The engine's tracker reads the behaviour's focusTrackBehavior and its turnParms list (stock
    # hellknight: three entries, allowTurns / turnToFocus). Tracking stays on while the demon traverses
    # (stock revenant: allowTrackingInTraversals). useMuzzleReferenceTag is NOT set: that mode aims the
    # model's muzzlereference tag axis itself (stock hellified soldier), and with the first ported demon's Eternal
    # muzzle tag the engine's solve does not settle: measured live, the spine moved 12 to 35 units and the
    # gun arm 50 to 160 units per think while the demon stood idle (M6, 2026-11-11; with the mode off,
    # 0.0 to 0.4). Without it the aim tracker uses the tracking parms' focus effector (stock hellknight).
    old = redit.get("focusTrackBehavior")
    if old is not None:
        redit.children.remove(old)
    redit.children.append(block("focusTrackBehavior", kv("allowTrackingInTraversals", "true")))
    ctx.row(ctx.names.host_behavior, "aiBehavior", "edit.focusTrackBehavior.allowTrackingInTraversals", "true", "", "", None,
            "no Eternal value (Eternal's tracker has no such switch): stock-modelled; tracking must not be "
            "suppressed while the demon traverses")
    old = redit.get("turnParms")
    if old is not None:
        redit.children.remove(old)
    redit.children.append(block("turnParms", kv("item[0]", q(PREFIX + ctx.names.turn_prefix + "relaxed_idle")),
                                kv("item[1]", q(PREFIX + ctx.names.turn_prefix + "combat_idle")),
                                kv("item[2]", q(PREFIX + ctx.names.turn_prefix + "combat_idle"))))
    ctx.row(ctx.names.host_behavior, "aiBehavior", "edit.turnParms", "relaxed_idle, combat_idle, combat_idle", "", "", None,
            "the idle body turn reads allowTurns and turnToFocus of the entry the idle turn type picks "
            "(R-M5-fire-aim-turn 3.1); modelled on stock hellknight (relaxed_idle thrice), combat entries with turnDelay 0")
    # The weapon hand the AI think fires from (SCF2, Vulkan 13954591: the think runs the fire-control
    # update 0x1404456E0 only while the hand idDeclAIBehavior.weaponSlot names holds a weapon; the
    # decl constructor 0x1406D1E17 defaults it to the right hand). A demon whose weapons equip to the
    # left hand (the first ported demon's: equipSlot EQUIP_LEFT_HAND) never fired without this (TL3).
    # The slot is the equipped weapon's own equipSlot; a weapon that names none keeps the default.
    slot = ctx.names.weapon_slot
    if slot:
        old = redit.get("weaponSlot")
        if old is not None:
            redit.children.remove(old)
        redit.children.append(kv("weaponSlot", q(slot)))
        ctx.row(ctx.names.host_behavior, "aiBehavior", "edit.weaponSlot", q(slot), "", "", None,
                f"the hand the demon's weapons equip to (equipSlot {slot}); the AI fires only from "
                "the weaponSlot hand (SCF2: think 0x1403E0D40, default right hand 0x1406D1E17)")
    trav = redit.find("traversalBehaviors")
    if trav is None:
        trav = redit.ensure("traversalBehaviors")
    old = trav.get("traversalMonsterType")
    if old is not None:
        trav.children.remove(old)
    trav.set("traversalMonsterType", q(ctx.traversal.monster))
    if ctx.traversal.monster != traversal.NONE:
        trav.set("traversalSubwebName", q(traversal.SUBWEB))
    ctx.table[:] = [r for r in ctx.table if not (r["decl"] == ctx.names.host_behavior and r["key"] in (
        "edit.monsterType", "edit.traversalBehaviors.traversalMonsterType"))]
    ctx.row(ctx.names.host_behavior, "aiBehavior", "edit.monsterType", q(monster_type), src, "edit.monsterType",
            eternal_monster_type, "a demon 2016's enum does not have: AI_MONSTER_GENERIC (1), the value no "
            "hard-coded type test matches and idAI2's own default (TY10)")
    ctx.row(ctx.names.host_behavior, "aiBehavior", "edit.traversalBehaviors.traversalMonsterType", q(ctx.traversal.monster), src,
            "edit.traversalBehaviors.traversalMonsterType", eternal_traversal_type,
            "stock traversal routes with this actor's own animation web")
    ctx.add(OutDecl("aiBehavior", ctx.names.host_behavior, root, [src], "behaviour, pain graph and turn rates"))
    return tree


# ------------------------------------------------------------------ entity
AIM_POINT_TYPES = ("AIMPOINT_CENTER", "AIMPOINT_TORSO", "AIMPOINT_HEAD")


def _aim_points(ctx: Ctx, ent: Node) -> list[tuple[str, str]]:
    """2016's ``actorConstants.aimPointJoints`` (where other actors aim at the demon: stock baron_base spine3, spine3,
    head). Eternal has no such list, so the joints are the demon's own choice: the recipe's ``entity.aim_points``
    (type -> joint), else every type on the Eternal entityDef's ``aiConstants.defaultHitJoint``."""
    chosen = (ctx.recipe.get("entity") or {}).get("aim_points") or {}
    default = unquote(ent.scalar("aiConstants", "defaultHitJoint") or "")
    out = [(t, chosen.get(t) or default) for t in AIM_POINT_TYPES]
    return [(t, j) for t, j in out if j]


def _tracking_parms_list(ctx: Ctx) -> Node:
    """``aiEditable.behaviors.trackingParmsList`` (stock hellknight_base: item[0] {aimTrackingParms, lookTrackingParms});
    one entry per Eternal tracking-parms entry, named as Eternal's ``ae_setOverrideTrackingParms`` names it."""
    entries = ctx.aim["tracking_entries"]
    aim = [e for e in entries if "aim" in e]
    look = next(e for e in entries if "look" in e)
    if aim and not any(e["name"] == "default" for e in aim):
        # 2016's tracker takes an entry by the name asked, else the entry named "default" (VK 0x14043DB10, read); with
        # neither it says "some AI doesn't have any entries in its tracking parms array" and the spawn faults (R-LV6:
        # the second demon's graph names its one entry "aim"). Its first entry is also written as the default.
        aim = aim + [{**aim[0], "name": "default"}]
        ctx.row(ctx.names.entity, "entityDef", f"edit.aiEditable.behaviors.trackingParmsList.item[{len(aim) - 1}]",
                f"default -> {aim[0]['aim']}", "fkgraph/" + ctx.names.fkgraph, "aim.trackingParms", None,
                "2016 form: the entry its tracker falls back to; Eternal's graph names none default, so its first "
                "entry stands for it")
    n = len(aim)
    out = block("trackingParmsList", kv("num", n))
    for i, e in enumerate(aim):
        out.children.append(block(f"item[{i}]", kv("name", q(e["name"])), kv("aimTrackingParms", q(PREFIX + e["aim"])),
                                  kv("lookTrackingParms", q(PREFIX + look["look"]))))
        ctx.row(ctx.names.entity, "entityDef", f"edit.aiEditable.behaviors.trackingParmsList.item[{i}]",
                f"{e['name']} -> {e['aim']}", "fkgraph/" + ctx.names.fkgraph, f"aim.trackingParms {e['name']}",
                e["name"],
                "Eternal's tracking-parms entry as a 2016 trackingparms decl; the name is the one the clips' "
                "ae_setOverrideTrackingParms uses")
    return out


def _eternal_decl(ctx: Ctx, t: str, name: str) -> Node | None:
    """An Eternal decl from the demon's closure, else from the install (the closure keeps what the converter
    reads; a parent decl's table it never carried is read where it is)."""
    if ctx.src.has(t, name):
        return ctx.src.tree(t, name)
    text = ctx.effects.assets.decl_text(t, name) if getattr(ctx, "effects", None) is not None else None
    if text is None:
        return None
    from mounts.sdk.core.decl.decltext import parse

    return parse(text)


def _inherited(ctx: Ctx, t: str, name: str, *path: str, raw: bool = False) -> str | None:
    """A scalar of an Eternal decl, walking its inherit chain; unquoted, or as written with ``raw``."""
    _origin, value = _inherited_field(ctx, t, name, *path)
    return value if raw or value is None else unquote(value)


def _inherited_field(ctx: Ctx, t: str, name: str, *path: str) -> tuple[str, str | None]:
    seen = set()
    while name and name not in seen:
        seen.add(name)
        tree = _eternal_decl(ctx, t, name)
        if tree is None:
            break
        v = tree.scalar("edit", *path)
        if v is not None:
            return name, v
        name = unquote(tree.scalar("inherit") or "")
    return "", None


def _bind_inherited_graphs(ctx: Ctx, edit: Node) -> None:
    # Generated behaviors inherit a stock base. Keep the graph bindings the source actor inherited from its own base.
    for section, field in (("movementBehaviors", "movementGraph"), ("damageBehaviors", "painGraph")):
        if edit.find(section, field) is not None:
            continue
        origin, source = _inherited_field(ctx, "aibehavior", ctx.names.behavior, section, field)
        ref = unquote(source)
        if ref:
            if field == "painGraph" and getattr(ctx.names, "paingraph", None):
                ref = ctx.names.paingraph
            value = q(PREFIX + ref)
            edit.ensure(section).set(field, value)
            path = f"edit.{section}.{field}"
            ctx.row(ctx.names.host_behavior, "aiBehavior", path, value, "aibehavior/" + origin, path, source,
                    "bind the generated graph selected by the source behavior's ancestor")


def ragdoll_impact_sounds(stock: str, ref: str, eternal_interval: int | None) -> tuple[str, int | None, str]:
    """The 2016 ``impactSounds`` text of a ragdoll's bounce: the stock table ``stock`` with ``ref`` on every
    surface slot (``<surface>Sound``) and every other key it writes kept, so its ``soundInterval``.

    ``soundInterval`` is the minimum time in ms between two bounce sounds of one ragdoll (2016 and Eternal
    typeinfo comment "minimum interval between sounds (ms)").  2016 keeps one ``nextSoundTime`` per
    ``idAnimator_AF`` (idlib.h, offset 1880), not per body, so the interval bounds the whole figure.  A table
    that omits it gets the 2016 constructor's 100 ms (``idDeclImpactSound`` ctor 0x1419eadf0 writes 100 at
    +0x1a8, the field's offset; read); stock ``ragdoll/humanoid``, the table every stock 2016 demon ragdoll
    inherits from ``ai/default``, writes 300 (read).  Written with the slots only (the converter before R-GK3),
    a super heavy ragdoll posted ``Play_body_fall_heavy`` about 18 times in 4 seconds while it settled.

    Eternal's interval is the impact effect's ``soundInterval`` (effect +0xb8; the getter 0x1404b7d60 returns
    it as game time unless ``g_impactSoundInterval``, default "0", overrides it; read).  Its constructor
    0x1404ef1f0 leaves it 0, and ``ragdoll_super_heavy`` / ``ragdoll_heavy`` / ``ragdoll_fodder`` do not set
    it on ``defaultEffect`` (read): Eternal limits those ragdolls by contact speed and its Havok settle, not
    time (inferred).  So a nonzero Eternal interval is carried; 0 or none keeps the stock table's, a degrade:
    2016's AF settles with more small contacts than Havok, and 2016's own heavy demons bound it so.
    Returns (text, interval written, rule)."""
    import re

    out = re.sub(r'^(\s*\w+Sound\s*=\s*)"[^"]*";', lambda m: f'{m.group(1)}"{ref}";', stock, flags=re.M)
    m = re.search(r"^\s*soundInterval\s*=\s*(-?\d+)\s*;", out, re.M)
    kept = int(m.group(1)) if m else None
    if eternal_interval and eternal_interval > 0:
        n = int(eternal_interval)
        if m:
            out = re.sub(r"^(\s*soundInterval\s*=\s*)-?\d+", lambda g: f"{g.group(1)}{n}", out, count=1, flags=re.M)
        else:
            close = out.rindex("}", 0, out.rindex("}"))          # the edit block's brace
            line_start = out.rindex("\n", 0, close) + 1
            out = out[:line_start] + f"\t\tsoundInterval = {n};\n" + out[line_start:]
        return out, n, "Eternal's defaultEffect soundInterval"
    return out, kept, ("Eternal sets no interval (0): the stock 2016 table's, a degrade" if kept is not None
                       else "Eternal sets no interval and the stock table none: 2016's 100 ms default")


def _af_properties(ctx: Ctx, src: str) -> Node:
    """afProperties: the ragdoll and the sound its bodies make when they hit something.

    Eternal names the ragdoll's impact sound in the entity's ``afProperties.impactEffectTable``
    (superheavy demons inherit ``impacteffect/ragdoll/ragdoll_super_heavy``: ``sndImpact
    Play_body_fall_heavy`` on every surface).  2016 names it in ``afProperties.sndBounceTable``, an
    ``impactSounds`` decl with one sound per surface; ``ai/default`` gives ``ragdoll/humanoid``
    (``Play_body_fall_med``), which a port would otherwise inherit.  The decl is the stock table with the
    sound replaced, so it keeps the stock ``soundInterval`` (``ragdoll_impact_sounds``)."""
    af = block("afProperties", kv("articulatedFigure", q(PREFIX + getattr(ctx, "main_figure", ctx.names.figure))))
    table = _inherited(ctx, "entitydef", src.split("/", 1)[1], "afProperties", "impactEffectTable")
    tree = _eternal_decl(ctx, "impacteffect", table) if table else None
    snd = unquote(tree.scalar("edit", "defaultEffect", "sndImpact") or "") if tree is not None else ""
    ref = ctx.sound(snd.lower()) if snd else None
    if ref is None:
        ctx.note("ragdoll impact sound", f"afProperties.impactEffectTable {table} sndImpact {snd or '(none)'}",
                 "not carried: the ragdoll keeps 2016's ragdoll/humanoid")
        return af
    stock = ctx.stock.read(ctx.stock_ref("impactSounds", "ragdoll/humanoid")).decode("utf-8", "replace")
    import re

    keys = re.findall(r"^\s*(\w+Sound)\s*=", stock, re.M)
    iv = tree.scalar("edit", "defaultEffect", "soundInterval")
    try:
        eternal_interval = int(float(unquote(iv))) if iv is not None else None
    except ValueError:
        eternal_interval = None
    text, interval, why = ragdoll_impact_sounds(stock, ref, eternal_interval)
    # written raw, in the shipped decl's own text form: the key corpus of the generator has no impactSounds rows
    raw = getattr(ctx, "raw_decls", None)
    if raw is None:
        raw = ctx.raw_decls = {}
    raw[("impactSounds", ctx.names.ragdoll_sounds)] = text
    ctx.note("ragdoll impact sound", f"afProperties.impactEffectTable {table} sndImpact {snd}",
             f"afProperties.sndBounceTable {PREFIX + ctx.names.ragdoll_sounds}: {ref} on all {len(keys)} surfaces")
    ctx.note("ragdoll impact sound interval",
             f"{table} defaultEffect.soundInterval {eternal_interval if eternal_interval is not None else '(unset: 0)'}",
             f"soundInterval {interval} ms, one timer per ragdoll: {why}")
    af.children.append(kv("sndBounceTable", q(PREFIX + ctx.names.ragdoll_sounds)))
    return af


COVER_KEYS = ("coverRadius", "maxEnemyCoverDistance")


def actor_render(actor, model):
    """Keep initial visibility separate from the model's later animation commands."""
    render = block("renderModelInfo", kv("model", q(PREFIX + model)))
    initial = actor.find("renderModelInfo", "showHideMeshInfo")
    if initial:
        lists = [item.copy() for item in initial.children if item.key in ("meshesToShow", "meshesToHide")]
        if lists:
            render.children.append(block("showHideMeshInfo", *lists))
    return render


def build_entity(ctx: Ctx) -> None:
    N = ctx.names
    src = "entitydef/" + N.eternal_entity
    ent = _resolved(ctx, "entitydef", N.eternal_entity).get("edit")
    beh = _resolved(ctx, "aibehavior", N.behavior).get("edit")
    bsrc = "aibehavior/" + N.behavior
    D = ctx.names.entity
    rows = []

    def row(key, value, s, skey, sval, rule):
        rows.append((key, value, s, skey, sval, rule))

    size = ent.find("clipModelInfo", "size")
    sx, sy, sz = (size.scalar(k) for k in "xyz")
    clip = block("clipModelInfo", block("size", kv("x", length(sx)), kv("y", length(sy)), kv("z", length(sz))))
    for k, v in zip("xyz", (sx, sy, sz)):
        row(f"edit.clipModelInfo.size.{k}", length(v), src, f"edit.clipModelInfo.size.{k}", v, LENGTH_RULE)

    pain = ent.find("actorConstants", "painInfo")
    aim_points = _aim_points(ctx, ent)
    foot = {}
    for key in ("footstepEffectTable", "footstepEffectTable_Sprint", "footstepEffectTable_SlowWalk",
                "footstepEffectTable_CrouchWalk", "footstepEffectTable_Landing", "footstepEffectTable_HeavyLanding"):
        v = unquote(ent.scalar("actorConstants", key))
        hit = ctx.carried_ref(("impacteffect",), v) if v else None
        if hit:
            foot[key] = hit
            row(f"edit.actorConstants.{key}", q(hit), src, f"edit.actorConstants.{key}", q(v), "reference renamed")
    pain_keys = []
    for field, unit in (("bucketMaxValue", "Eternal damage units"), ("decayRate", "per second, Eternal damage units")):
        value = pain.scalar(field) if pain else None
        if value is not None:
            pain_keys.append(kv(field, value))
            path = f"edit.actorConstants.painInfo.{field}"
            row(path, value, src, path, value, f"copied ({unit})")
    actor = block("actorConstants",
                  *[kv(k, q(v)) for k, v in foot.items()],
                  *([block("painInfo", *pain_keys)] if pain_keys else []),
                  block("aimPointJoints", kv("num", len(aim_points)),
                        *[block(f"item[{i}]", kv("type", q(t)), kv("name", q(j)))
                          for i, (t, j) in enumerate(aim_points)]))
    for i, (_t, j) in enumerate(aim_points):
        row(f"edit.actorConstants.aimPointJoints.item[{i}].name", q(j), src, "edit.actorEditable.radiusDamageJoints",
            "", "2016 form: aim points on the demon's own joints (Eternal lists them as radius-damage joints)")

    joints = ent.find("actorEditable", "radiusDamageJoints")
    rdj = block("radiusDamageJoints", *[c.copy() for c in joints.children])
    actor_ed = block("actorEditable",
                     block("entityDamageComponent", kv("entityDamage", q(PREFIX + ctx.names.entity_damage))), rdj)
    row("edit.actorEditable.entityDamageComponent.entityDamage", q(PREFIX + ctx.names.entity_damage), src,
        "edit.actorEditable.entityDamageComponent.entityDamage", q(N.entity_damage), "reference renamed")

    # The resolved entity can rely solely on joint strikes and throws.
    # Write an explicit zero count to keep the host chassis inventory empty.
    starting = ent.find("startingInventory")
    inventory = [c for c in (starting.children if starting else ()) if c.key.startswith("item[")]
    inv = block("startingInventory", kv("num", len(inventory)))
    for i, item in enumerate(inventory):
        decl = unquote(item.scalar("inventoryDecl"))
        it = block(f"item[{i}]")
        if item.scalar("startSlot"):
            it.children.append(kv("startSlot", item.scalar("startSlot")))
        it.children.append(kv("inventoryDecl", q(PREFIX + decl)))
        inv.children.append(it)
        row(f"edit.startingInventory.item[{i}].inventoryDecl", q(PREFIX + decl), src,
            f"edit.startingInventory.item[{i}].inventoryDecl", q(decl),
            "reference renamed; index kept (the brain equips by index)")

    phys = beh.get("physics")
    physics = block("physics")
    for k in ("playerRepulsorRadius", "aiRepulsorRadius", "enemyRepulsorRadius"):
        radius = phys.scalar(k) if phys else None
        if radius is None:
            continue  # neither the behaviour nor its parents override the class default
        physics.children.append(kv(k, length(radius)))
        row(f"edit.aiConstants.physics.{k}", length(radius), bsrc, f"edit.physics.{k}", radius,
            LENGTH_RULE + "; moved from the behaviour")

    def stated(t, name, s, prefix, keys, rule=None):
        """Each key's value as Eternal's decl states it, walking the decl's inherit chain (R-LV6: the second demon's
        behaviour inherits ``behaviors/default`` and states none of these, so they were written as ``None``, which
        2016's parse refuses at Play). A key no decl of the chain states is left out: the class default applies, as
        in Eternal. Read on two demons' decls (the first states every one; the second none)."""
        out = {}
        for k in keys:
            v = _inherited(ctx, t, name, *(prefix + k).split("."), raw=True)
            out[k] = v
            if v is not None and rule:
                row(f"edit.aiConstants.{prefix}{k}", v, s, f"edit.{prefix}{k}", v, rule)
            elif v is None:
                row(f"edit.aiConstants.{prefix}{k}", None, s, f"edit.{prefix}{k}", None,
                    "not stated by Eternal's decl or its parents: left out (the class default, as in Eternal)")
        return out

    def present(*nodes):
        return [n for n in nodes if n is not None]

    def opt(key, value):
        return kv(key, value) if value is not None else None

    mv = beh.get("movement")
    row("edit.aiConstants.movement.aasName", q(ctx.traversal.aas), "", "", None,
        f"stock routing profile of {ctx.traversal.entity}")
    mvs = stated("aibehavior", N.behavior, bsrc, "movement.",
                 ("moveTurnRate.minRange", "moveTurnRate.maxRange", "bodyTurnAccel", "allowStrafing"),
                 "copied (degrees/s both); moved from the behaviour")
    turn = present(opt("minRange", mvs["moveTurnRate.minRange"]), opt("maxRange", mvs["moveTurnRate.maxRange"]))
    movement = block("movement", kv("aasName", q(ctx.traversal.aas)),
                     *present(block("moveTurnRate", *turn) if turn else None, opt("bodyTurnAccel", mvs["bodyTurnAccel"]),
                              opt("allowStrafing", mvs["allowStrafing"])))
    bz = mv.find("webNodeBadZoneInfoMappings") if mv is not None else None
    if bz is not None:
        bz = bz.copy()
        for item in bz.children:
            nodes = item.get("webNodes") if item.is_block else None
            for n in (nodes.children if nodes else []):
                if n.key.startswith("item["):
                    old = unquote(n.value)
                    n.value = q(PREFIX + old[len("animweb/"):])
                    row(f"edit.aiConstants.movement.webNodeBadZoneInfoMappings.{item.key}.webNodes.{n.key}", n.value,
                        bsrc, f"edit.movement.webNodeBadZoneInfoMappings.{item.key}.webNodes.{n.key}", q(old),
                        "reference renamed (the demon's animWeb)")
        movement.children.append(bz)

    face = stated("aibehavior", N.behavior, bsrc, "animation.",
                  ("useMoods", "useLipsync", "useGestures", "useEyeTracking", "useBlinking", "useLidDeformation"))
    animation = block("animation", block("animWebs", kv("animWebs[0]", q(PREFIX + ctx.names.animweb))),
                      kv("fkGraph", q(PREFIX + ctx.names.fkgraph)), *present(*(opt(k, v) for k, v in face.items())))
    row("edit.aiConstants.animation.fkGraph", q(PREFIX + N.fkgraph), "fkgraph/" + N.fkgraph, "", None,
        f"the aim graph converted from Eternal's fkgraph/{N.fkgraph} (stock form: hellknight_base "
        "`fkGraph = \"hellknight\"`)")
    row("edit.aiConstants.animation.animWebs.animWebs[0]", q(PREFIX + ctx.names.animweb), bsrc,
        "edit.animation.animWebs.animWebs[0]", q("animweb/" + N.animweb), "reference renamed (TY5 animWeb)")

    # the components the mod carries (the wave blast and the laser targeter: build_waveblast, build_lasers), each at its
    # Eternal slot: both games number the AI component slots alike (wave blast 15, laser targeter 21)
    carried = {ctx.names.waveblast: "wave blast", ctx.names.lasers: "laser targeter"}
    ptr = block("ptr")
    for slot in (c for c in (ent.find("aiConstants", "components", "ptr").children
                             if ent.find("aiConstants", "components", "ptr") is not None else ()) if c.is_block):
        decl = unquote(slot.scalar("componentDecl") or "")
        if decl and decl in carried:
            ptr.children.append(block(slot.key, kv("componentDecl", q(PREFIX + decl))))
            row(f"edit.aiConstants.components.ptr.{slot.key}.componentDecl", q(PREFIX + decl), src,
                f"edit.aiConstants.components.ptr.{slot.key}.componentDecl", q(decl),
                f"reference renamed (slot {slot.key[4:-1]} = {carried[decl]})")
    components = block("components", ptr)

    # the kill stat, the codex entry, the co-op outline and drops are SnapMap's (doomforge.eternal.rules.snapmap)
    aic = block("aiConstants", physics, movement, animation, components,
                block("threatManagementDecls", kv("num", 1),
                      block("item[0]", kv("decl", q(PREFIX + ctx.names.threat)), kv("name", q("default")))),
                block("positioningParms", kv("num", int(bool(N.positioning)))))
    standin, st, _demons = _standin_info(ctx)
    if cs := SM_CONTRACT.stock_chainsaw_overheat(st, standin.entitydef):
        aic.ensure("combat").set("chainsawMSToOverheat", cs)
        row("edit.aiConstants.combat.chainsawMSToOverheat", cs, "", "", None,
            f"copied from stand-in {standin.entitydef} for DOOM 2016 Chainsaw overheat timing")
    origin, hit_joint = _inherited_field(ctx, "entitydef", N.eternal_entity, "aiConstants", "defaultHitJoint")
    if hit_joint is not None:
        aic.set("defaultHitJoint", hit_joint)
        row("edit.aiConstants.defaultHitJoint", hit_joint, "entitydef/" + origin, "edit.aiConstants.defaultHitJoint",
            hit_joint, "the source actor's default hit joint")
    else:
        # Both games default to "spine". Some rigs use a segmented spine and name its torso aim joint explicitly.
        joints = getattr(ctx, "rig_joints", set())
        torso = dict(aim_points).get("AIMPOINT_TORSO", "")
        if "spine" not in joints and torso.casefold() in joints:
            aic.set("defaultHitJoint", q(torso))
            row("edit.aiConstants.defaultHitJoint", q(torso), src, "edit.aiConstants.defaultHitJoint", None,
                "the constructor's spine is absent on this skeleton; its mapped torso aim joint receives unlocated hits")
    row("edit.aiConstants.threatManagementDecls.item[0].decl", q(PREFIX + ctx.names.threat), "aidamagestategraph/" + N.damage_state_graph,
        "", None, "2016 form: Eternal's damage-state graph converted to a 2016 threat table")
    if N.positioning:
        aic.get("positioningParms").children.append(kv("item[0]", q(PREFIX + N.positioning)))
        row("edit.aiConstants.positioningParms.item[0]", q(PREFIX + N.positioning), src,
            "edit.aiConstants.positioningParms.item[0]", q(N.positioning), "reference renamed")
    sync = getattr(ctx, "sync", None) or {}
    if sync.get("refs") and sync.get("entity"):
        # the glory kills (doomforge.eternal.rules.sync): the mod's sync entity and its playable interactions
        from mounts.doom_eternal.eternal.rules.sync.entity import sync_block

        aic.children.insert(aic.children.index(aic.get("positioningParms")), sync_block(sync["entity"], sync["refs"]))
        row("edit.aiConstants.syncMelee.syncMeleeEntityDefs.item[0]", q(sync["entity"]), src,
            "edit.aiConstants.syncMelee.syncMeleeEntityDefs", ent.scalar("aiConstants", "syncMelee",
                                                                         "syncMeleeEntityDefs", "item[0]"),
            "the mod's sync entity (first-person; Eternal's third-person one has no 2016 participant form here)")
        row("edit.aiConstants.syncMelee.syncGroups.item[0].syncInteractions", ", ".join(sync["refs"]), src,
            "edit.aiConstants.syncMelee.syncGroups.item[0].syncInteractions", None,
            "the mod's interactions whose kill the mod can play (sync-expected.json lists the others)")

    spawn = ent.find("aiEditable", "spawnSettings")
    cover = ent.find("aiEditable", "cover")
    aie = block("aiEditable",
                block("death", kv("declTwitchPain", q(PREFIX + ctx.names.twitch))),
                # only what Eternal's inherit chain sets; a key it leaves to its constructor keeps 2016's ai/default
                block("cover", *[kv(k, length(cover.scalar(k))) for k in COVER_KEYS
                                 if cover is not None and cover.scalar(k) is not None]),
                block("spawnSettings",
                      kv("entranceAnimPath", q(PREFIX + ctx.names.animweb + "/spawn/teleport_entrance")),
                      kv("spawnFXEntityDef", q(PREFIX + _spawn_name(N)))),
                block("behaviors", kv("decl", q(PREFIX + ctx.names.host_behavior)), _tracking_parms_list(ctx)))
    row("edit.aiEditable.death.declTwitchPain", q(PREFIX + ctx.names.twitch), src, "edit.aiEditable.death.declTwitchPain",
        q("twitchpain/" + N.extra.get("source_twitch", N.twitch)), "reference renamed (TY5 twitchPain)")
    for k in COVER_KEYS:
        # Eternal writes metres here: its imp and revenant write 39.0140038, 2016's write 2048 (M17)
        v = cover.scalar(k) if cover is not None else None
        if v is None:
            row(f"edit.aiEditable.cover.{k}", None, src, f"edit.aiEditable.cover.{k}", None,
                "not written: no decl of Eternal's inherit chain sets it (its constructor's default, not read); "
                "2016's ai/default value applies")
        else:
            row(f"edit.aiEditable.cover.{k}", length(v), src, f"edit.aiEditable.cover.{k}", v, LENGTH_RULE)
    row("edit.aiEditable.spawnSettings.entranceAnimPath", q(PREFIX + ctx.names.animweb + "/spawn/teleport_entrance"), src,
        "edit.aiEditable.spawnSettings.entranceAnimPath", q(unquote(spawn.scalar("entranceAnimPath"))),
        "the demon's own spawn/teleport_entrance node (Eternal may name another demon's path)")
    row("edit.aiEditable.spawnSettings.spawnFXEntityDef", q(PREFIX + _spawn_name(N)), src,
        "edit.aiEditable.spawnSettings.spawnFXEntityDef", q(N.spawn_fx), "reference renamed")
    # the teleport-in's timing is DOOM 2016's (owner, 2026-11-19; R-TY6): SnapMap's spawn writes 1200 ms into every
    # teleport-spawned demon's delay (VK 0x140724270's six category writers, read), over whatever the entityDef says
    row("edit.aiEditable.spawnSettings.teleportDelayMS", None, src, "edit.aiEditable.spawnSettings.teleportDelayMS",
        spawn.scalar("teleportDelayMS"), "not carried: the teleport spawn's timing is SnapMap's (1200 ms, as every demon)")
    row("edit.aiEditable.behaviors.decl", q(PREFIX + ctx.names.host_behavior), src, "edit.aiEditable.behaviors.decl",
        q(N.behavior), "reference renamed")

    hp = ent.find("aiHealth", "components", "components[0]")
    health = block("aiHealth", block("components", block("components[0]", kv("max", hp.scalar("max")),
                                                        kv("starting", hp.scalar("starting")))))
    row("edit.aiHealth.components.components[0].max", hp.scalar("max"), src, "edit.aiHealth.components.components[0].max",
        hp.scalar("max"), "copied (Eternal health; see the damage equivalence)")
    row("edit.aiHealth.components.components[0].starting", hp.scalar("starting"), src,
        "edit.aiHealth.components.components[0].starting", hp.scalar("starting"), "copied")

    target = PREFIX + _targeting_name(ctx)
    edit = block("edit",
                 actor_render(ent, ctx.names.md6),
                 clip,
                 kv("targetingDecl", q(target)),
                 # the stagger highlight (the co-op outline every stock SnapMap demon names) is one of the SnapMap
                 # contract's co-op deltas (doomforge.eternal.rules.snapmap), written after this
                 kv("fxDecl", q(PREFIX + N.fx)),
                 actor, actor_ed,
                 kv("npcName", q(N.name_tag)),
                 inv, aic, aie, health,
                 _af_properties(ctx, src),
                 block("goreComponent", kv("goreGraph", q(PREFIX + N.gore_graph))))
    row("edit.renderModelInfo.model", q(PREFIX + ctx.names.md6), src, "edit.renderModelInfo.model",
        q("md6def/" + N.md6), "reference renamed (TY5 md6Def)")
    row("edit.targetingDecl", q(target), src, "edit.targetingDecl", q(N.targeting),
        "host aim and sync points from actor tags" if N.targeting == "default" else "reference renamed")
    row("edit.fxDecl", q(PREFIX + N.fx), src, "edit.fxDecl", q(N.fx), "reference renamed")
    row("edit.npcName", q(N.name_tag), "", "", None, "the mod's string (the emitter salts the key)")
    root = Node("", children=[kv("inherit", q(ctx.stock_ref("entityDef", "ai/default"))),
                              block("editorVars", kv("placeable", "false"), eq=False), edit])
    row("inherit", '"ai/default"', src, "inherit", '"ai/default_superheavy"',
        "2016's generic idAI2 chassis (the recipe's chassis base); Eternal's superheavy base holds only loot drops")
    for r in rows:
        _r(ctx, D, "entityDef", *r)
    validate(ctx, root, "entityDef", D, src)
    fix_lists(root)
    ctx.add(OutDecl("entityDef", D, root, [src, bsrc], "the idAI2 chassis"))
    for subject, eternal, built in (
            ("ragdoll", f"articulatedFigure {N.figure} (its havok ragdoll)",
             "the demon's own figure converted from the havok ragdoll (doomforge.eternal.rules.gore.ragdoll)"),
            ("gore", f"goreContainer {N.gore_container}",
             f"goreGraph {N.gore_graph} from the container and its wounds (doomforge.eternal.rules.gore)"),
            ("walk IK", "walkIKDecl walkik/hellknight (another demon's)", "not set; ai/default has none"),
            ("components", "slots 6, 9, 10, 11, 12, 14 name Eternal baron/hellknight tuning",
             "ai/default's pathmanager/base and attack/base apply; the brain owns attack choice and positioning"),
            ("attack graph", f"aiEditable.behaviors.attackGraph {N.attack_graph}",
             "not set: attack choice is the brain's (TYG converted it to Lua)"),
            ("loot", "the chassis base's Eternal loot drops", "the co-op drops every stock SnapMap demon names "
                                                                "(the SnapMap contract)"),
            ("footstep sounds", "actorSounds.sndRagdollStart (the death sound)",
             "no 2016 key; the death sound plays from the death clips' frame events")):
        ctx.note(subject, eternal, built)


# ------------------------------------------------------------------ the teleport-in
def _spawn_name(names):
    """A shared source tier yields a distinct height-scaled entity for each placement."""
    return f"{names.spawn_fx}/{names.entity}" if names.spawn_fx else ""


def build_spawn_fx(ctx: Ctx) -> None:
    """The demon's teleport-in is DOOM 2016's own (borrowed, owner 2026-11-19): the entity its
    ``spawnSettings.spawnFXEntityDef`` names inherits 2016's spawn entity for
    its largest demons and scales it to the demon's clip height (``doomforge.doom2016.effects.teleport``). Eternal's
    teleport effect is not carried."""
    N = ctx.names
    if not N.spawn_fx:
        return
    src = "entitydef/" + N.eternal_entity
    z = _resolved(ctx, "entitydef", N.eternal_entity).get("edit").scalar("clipModelInfo", "size", "z")
    height = num(length(z))
    scalar = fmt(teleport_size(height))
    base = ctx.stock_ref("entityDef", TELEPORT_ENTITYDEF)
    # the stock spawn entity is func/fx, not placeable: the inherit carries both
    root = Node("", children=[kv("inherit", q(base)), block("edit", kv("fxSizeScalar", scalar))])
    name = _spawn_name(N)
    ctx.row(name, "entityDef", "inherit", q(base), src, "edit.aiEditable.spawnSettings.spawnFXEntityDef",
            q(N.spawn_fx), "DOOM 2016's teleport-in for its largest demons, borrowed (owner, 2026-11-19)")
    ctx.row(name, "entityDef", "edit.fxSizeScalar", scalar, src, "edit.clipModelInfo.size.z", z,
            "the demon's clip height in units over the Mancubus's 144 (idFXManager::SetSizeScalar scales every item)")
    ctx.note("teleport-in", f"{N.spawn_fx} (Eternal's own teleport effect)",
             f"DOOM 2016's {base} at fxSizeScalar {scalar}: Eternal's teleport effect is not carried")
    validate(ctx, root, "entityDef", name, src)
    ctx.add(OutDecl("entityDef", name, root, [src], "the teleport-in"))


# ------------------------------------------------------------------ threat
def build_threat(ctx: Ctx) -> None:
    """The demon's Eternal ``aidamagestategraph`` -> a 2016 aiThreatManagement table (2016 has no damage-state
    graph): the rows from the graph's SDPS entries, the mapping keys from the counterpart table, the stimulus scale
    from both games' weapon decls (doomforge.eternal.rules.chassis.threat, its docstring for the rule and grade)."""

    from mounts.doom_eternal.eternal.rules.chassis import threat as TH

    src = "aidamagestategraph/" + ctx.names.damage_state_graph
    D = ctx.names.threat
    graph = ctx.src.tree("aidamagestategraph", ctx.names.damage_state_graph)
    C = TH.Collections(lambda n: ctx.src.tree("aidamagedeclcollection", n)
                       if ctx.src.has("aidamagedeclcollection", n) else None)
    counterparts = TH.load_counterparts()

    # the receiver's Eternal monster type (its mitigation rows) and both games' bucket decay delay
    eternal_type = unquote(_resolved(ctx, "aibehavior", ctx.names.behavior).scalar("edit", "monsterType") or "") or ""
    entity_text = lambda n: ctx.src.text("entitydef", n) if ctx.src.has("entitydef", n) else None
    assets = ctx.effects.assets

    def eternal_text(t: str, n: str) -> str | None:
        return assets.decl_text(t, n)

    def doom_text(t: str, n: str) -> str | None:
        path = f"generated/decls/{t.lower()}/{n}.decl"
        return ctx.stock.read(path).decode("utf-8", "replace") if ctx.stock.has_path(path) else None

    decay = (TH.paininfo_decay_delay(TH.resolved(entity_text, ctx.names.eternal_entity)),
             TH.paininfo_decay_delay(TH.resolved(lambda n: doom_text("entityDef", n), "ai/default")))

    def scale_of(row: dict) -> dict:
        return TH.stimulus_scale(row["scale"], eternal_text, doom_text, eternal_type, decay)

    T = TH.table(graph, C, counterparts, scale_of)

    stagger = (getattr(ctx, "sync", None) or {}).get("stagger")
    stagger_row = None
    if stagger is not None and stagger.get("prerequisiteHealthFraction") is not None:
        # threat/default's row-0 form, in the default table and every mapping table (a damage decl's own mapping
        # table is the table for that damage: threat/baron's chainsaw table writes its own stagger row); Eternal's
        # stagger link has no damage condition (inferred for 2016's table choice; to see live)
        from mounts.doom_eternal.eternal.rules.sync.stagger import threat_row

        stagger_row = threat_row(stagger)

    def reactions(rows: list[Node]) -> Node:
        return block("reactions", kv("num", len(rows)), *rows)

    default = reactions(TH.rows(T.default, stagger_row, None, mapped=False))
    mappings = block("mappings", kv("num", len(T.mappings)))
    scales = {}
    for i, m in enumerate(T.mappings):
        decl = m["decl"]
        ctx.stock_ref("damage", decl)
        sc = m["scale"]
        s = sc["S"] if sc is not None else None
        mappings.children.append(block(f"item[{i}]", kv("damageDecl", q(decl)),
                                       block("table", reactions(TH.rows(m["entries"], stagger_row, s)))))
        cp = m["row"].get("counterpart") or {}
        names = cp.get("collection") or cp.get("decl") or "-"
        got = "; ".join(f"{e.reaction} at {fmt(e.need or 0)}" + (f", {fmt(e.reenter_s)} s" if e.reenter_s else "")
                        for e in m["entries"]) or "no reaction (the counterpart is excluded from every entry)"
        ctx.row(D, "aiThreatManagement", f"edit.mappings.item[{i}]", f"{decl}: {got}", src,
                "; ".join(sorted({e.link for e in m["entries"]})) or "excluded",
                f"counterpart {names} ({m['row'].get('basis')})",
                "SDPS entries that reach the Eternal counterpart (threat_counterparts.json)")
        if s is not None:
            scales[decl] = sc
            if TH.SCALE_ROW:
                ctx.row(D, "aiThreatManagement", f"edit.mappings.item[{i}].table.reactions.item[0].stimulusScale",
                        fmt(s), "", "", sc["form"],
                        "S = Eternal fill / 2016 fill (R-GAPS-B rule 4): " + "; ".join(
                            f"{side} {p['decl']}: {p['pellets']} x {p['figure_from']}"
                            + (f" x {fmt(p['mitigation']['damageScalar'])} ({p['mitigation']['monsterType']})"
                               + (f" cap {fmt(p['mitigation']['maxDamage'])}" if p['mitigation']['maxDamage'] else "")
                               if p["mitigation"] else "") + f" = {fmt(p['fill'])}"
                            for side in ("eternal", "doom2016") for p in sc[side]["parts"]))
    for i, e in enumerate(T.default):
        ctx.row(D, "aiThreatManagement", "edit.defaultMapping.table.reactions",
                f"{e.reaction} at {fmt(e.need or 0)}", src, "links " + e.link,
                f"bucketType {e.bucket}, totalDamageNeeded {fmt(e.need or 0)}",
                "an SDPS entry that lists no damage reaches every decl: the default mapping")
    root = Node("", children=[block("edit", block("defaultMapping", block("table", default)), mappings,
                                    kv("useFullSearch", "true" if TH.FULL_SEARCH else "false"))])
    ctx.threat_scales = scales
    ctx.note("pain thresholds", "damage-state graph: SDPS entries per damage collection (needs, re-entry); falter and "
             "pushback block each other (node TimeSincePain conditions); a decl outside every list reaches only the "
             "entries that list nothing",
             "2016 threat table from the graph's entries: a mapping per 2016 campaign decl whose Eternal counterpart "
             "an entry lists or excludes, each with its stimulus scale row; the default mapping only the entries that "
             "list nothing; useFullSearch " + ("true" if TH.FULL_SEARCH else "false") + "; "
             + ("the stagger row in every table (the graph's own health fraction, retrigger and recovery)"
                if stagger_row is not None else "no stagger row (the graph has no stagger node with a health fraction)")
             + "; the cross-blocking is the brain's (block_pain); no freeze (2016 has no ice bomb)")
    validate(ctx, root, "aiThreatManagement", D, src)
    ctx.add(OutDecl("aiThreatManagement", D, root, [src], "pain thresholds"))


def _item(b: Node, i: int) -> Node:
    b.key = f"item[{i}]"
    return b



# ------------------------------------------------------------------ entity damage
def _soft_targets(ctx: Ctx, tree: Node, src: str) -> dict[str, str]:
    """A static 2016 soft target records the incoming damage in the same location-damage field as Eternal."""
    name = src.removeprefix("entitydamage/")
    groups = tree.find("edit", "damageGroups")
    marked = [group for group in (groups.children if groups else ()) if group.get("weakPoint") is not None]
    if not marked:
        return {}
    disabled = set()
    for (kind, _), wound in ctx.out.items():
        if kind == "gorewounds":
            for source in wound.eternal:
                t, _, wound_name = source.partition("/")
                if t == "gorewounds":
                    group_name = _inherited(ctx, t, wound_name, "damageGroupWeakpointToDisable")
                    if group_name:
                        disabled.add(group_name.casefold())
    targets = {}
    for group in marked:
        value = group.scalar("weakPoint")
        group.remove("weakPoint")
        path = f"edit.damageGroups.{group.key}"
        reason = None
        if value == "true":
            field = ("damageGroups", group.key)
            group_name = _inherited(ctx, "entitydamage", name, *field, "groupName") or ""
            excluded = _inherited(ctx, "entitydamage", name, *field, "ignoreWeakPointDamages", "num")
            if group_name.casefold() in disabled:
                reason = "a wound disables this weak point for the affected actor; 2016's softTarget stays active"
            elif excluded and int(excluded) > 0:
                reason = "this weak point excludes specific damage declarations; 2016's softTarget accepts them all"
        if reason:
            ctx.drop(name, "entityDamage", path + ".weakPoint", value, src, reason)
        else:
            targets[group.key] = value
            ctx.row(name, "entityDamage", path + ".softTarget", value, src, path + ".weakPoint", value,
                    "the location-damage result records the incoming damage as softTargetDamage in both games")
    return targets


def _inherit_headshot_scalars(ctx: Ctx, tree: Node, src: str) -> None:
    """A list of unavailable weapon exceptions must not replace the host's headshot table."""
    group = tree.find("edit", "damageGroups", "item[0]")
    scalars = group.get("damageGroupScalarInfo") if group else None
    if not scalars:
        return
    name = src.removeprefix("entitydamage/")
    if _inherited(ctx, "entitydamage", name, "damageGroups", "item[0]", "groupName") != "head":
        return
    refs = [unquote(item.scalar("damageDecl") or "") for item in scalars.children if item.key.startswith("item[")]
    if not refs or not all(refs) or any(ctx.carried_ref(("damage",), ref) for ref in refs):
        return
    group.remove("damageGroupScalarInfo")
    ctx.drop(name, "entityDamage", "edit.damageGroups.item[0].damageGroupScalarInfo", None, src,
             "headshot scalar table borrowed from DOOM 2016 because all source overrides name unavailable weapons")


def _headshot_tables(root: Node, host: Node) -> list[str]:
    """Use a complete 2016 weapon table for a head group that overrides its scalars.

    A partial overlay matches rows by index. A later row without a damageDecl
    can then replace the default scale, or a face can inherit a limb's scale.
    Keep the actor's own group name, armor, wounds and soft-target policy.
    """
    groups = root.find("edit", "damageGroups")
    native = host.find("edit", "damageGroups")
    if not groups or not native:
        return []
    head = next((g for g in native.children if unquote(g.scalar("groupName") or "") == "head"), None)
    table = head.get("damageGroupScalarInfo") if head else None
    if not table:
        return []
    changed = []
    for group in groups.children:
        scalars = group.get("damageGroupScalarInfo")
        if not scalars:
            continue
        inherited = native.get(group.key)
        name = group.scalar("groupName") or (inherited and inherited.scalar("groupName"))
        if unquote(name or "") != "head" and not any(
                r.scalar("damageFlags", "headShot") == "true" for r in scalars.children):
            continue
        group.children[group.children.index(scalars)] = table.copy()
        changed.append(group.key)
    return changed


def _weapon_peaks(ctx, aliases):
    """A timed vulnerability peaks in the damage declaration. The SDK reduces hits outside its window."""
    from mounts.sdk.core.decl.inherit import effective_items

    peaks = {}
    behavior = _resolved(ctx, "aibehavior", ctx.names.behavior)
    for row in effective_items(behavior.find("edit", "damageBehaviors", "damageMitigationInfo")):
        factor = num(row.scalar("damageScale"))
        collection = unquote(row.scalar("damageCollection") or "")
        if not collection or not factor or factor <= 1:
            continue
        table = _resolved(ctx, "aidamagedeclcollection", collection)
        for item in effective_items(table.find("edit", "damageDecls")):
            ref = unquote(item.value)
            if not aliases.get(ref) or ref in peaks:
                raise ValueError(f"{collection}: expected distinct mapped weapon damage for {ref}")
            peaks[ref] = factor
    return peaks


def _weapon_scalars(ctx, name, source, aliases, peaks=None):
    """Build complete, name-bound damage tables before inheriting any host arrays by index."""
    groups = source.find("edit", "damageGroups")
    output = block("damageGroups", kv("num", 0))
    seen = set()
    for group in groups.children:
        if not group.key.startswith("item["):
            continue
        source_table = group.get("damageGroupScalarInfo")
        if not source_table or not group.scalar("groupName"):
            raise ValueError(f"{name}: incomplete weapon scalar group {group.key}")
        table = block("damageGroupScalarInfo", kv("num", 0))
        destinations = set()
        if source_table.scalar("num") == "0":
            # Explicitly cleared on an unarmored variant. Keep num=0 so
            # 2016 does not inherit its own weapon-specific headshot rows.
            output.children.append(block(group.key, kv("groupName", group.scalar("groupName")), table))
            continue
        for row in source_table.children:
            if not row.key.startswith("item["):
                continue
            ref = unquote(row.scalar("damageDecl") or "")
            path = f"edit.damageGroups.{group.key}.damageGroupScalarInfo.{row.key}"
            targets = [""] if not ref else aliases.get(ref)
            if targets is None:
                raise ValueError(f"{name}: unreviewed weapon scalar {ref}")
            if ref:
                seen.add(ref)
            if not targets:
                ctx.drop(name, "entityDamage", path, ref, "entitydamage/" + name,
                         "weapon has no host equivalent in the package's damage table")
            for target in targets:
                if target in destinations:
                    raise ValueError(f"{name}: duplicate weapon scalar {target} in group {group.key}")
                destinations.add(target)
                ix = len(table.children) - 1
                scale = row.scalar("damageScale") or "1"
                if peaks and ref in peaks:
                    scale = fmt(float(scale) * peaks[ref])
                item = block(f"item[{ix}]", kv("damageScale", scale))
                for key in ("armoredDamageScale", "armorDamageScale"):
                    if row.scalar(key) is not None:
                        item.children.append(kv(key, row.scalar(key)))
                flags = row.get("damageFlags")
                if flags:
                    host_flags = flags.copy()
                    # Some source tables replicate the head group on every limb. 2016
                    # uses the flag to report head kills, so only a head may carry it.
                    if unquote(group.scalar("groupName")).lower() != "head":
                        host_flags.remove("headShot")
                    if host_flags.children or not host_flags.is_block:
                        item.children.append(host_flags)
                if target:
                    ctx.stock_ref("damage", target)
                    item.children.append(kv("damageDecl", q(target)))
                table.children.append(item)
                ctx.row(name, "entityDamage", f"edit.damageGroups.{group.key}.damageGroupScalarInfo.{item.key}",
                        target or "group default", "entitydamage/" + name, path, ref or "group default",
                        "source damage scale and hit flags for the corresponding 2016 damage declaration")
        if "" not in destinations:
            raise ValueError(f"{name}: missing group default for {group.key}")
        table.get("num").value = str(len(table.children) - 1)
        output.children.append(block(group.key, kv("groupName", group.scalar("groupName")), table))
    output.get("num").value = str(len(output.children) - 1)
    if set(aliases) - seen:
        raise ValueError(f"{name}: unused damage aliases {sorted(set(aliases) - seen)}")
    return output


def build_entity_damage(ctx: Ctx, name: str | None = None) -> None:
    summoned = name is not None
    name = name or ctx.names.entity_damage
    src = "entitydamage/" + name
    rules = [("edit.hitTestGroupMappings*", drop_rule("no 2016 key; 2016 maps hit groups to damage groups by name")),
             ("edit.damageGroups.item[].tagName", KEEP)]
    recipe = (getattr(ctx, "recipe", None) or {}) if not summoned else {}
    aliases = recipe.get("weapon_damage_aliases")
    locations = recipe.get("location_damage_groups")
    if locations and not aliases:
        raise ValueError(f"{name}: location damage needs explicit weapon mappings")
    tree = _resolved(ctx, "entitydamage", name) if locations else ctx.src.tree("entitydamage", name)
    targets = _soft_targets(ctx, tree, src)
    if aliases:
        peaks = _weapon_peaks(ctx, aliases)
        mapped = _weapon_scalars(ctx, name, _resolved(ctx, "entitydamage", name), aliases, peaks)
        if locations:
            for group in tree.find("edit", "damageGroups").children:
                if group.key.startswith("item["):
                    group.remove("damageGroupScalarInfo")
        else:
            tree.get("edit").remove("damageGroups")
    else:
        _inherit_headshot_scalars(ctx, tree, src)
    root = transform(ctx, tree, "entityDamage", name, src, rules, resolver(ctx), validate_keys=False)
    if locations:
        for group in mapped.children:
            if group.key.startswith("item["):
                dest = root.find("edit", "damageGroups", group.key)
                if not dest or dest.scalar("groupName") != group.scalar("groupName"):
                    raise ValueError(f"{name}: missing location {group.key}")
                dest.children.append(group.get("damageGroupScalarInfo"))
    elif aliases:
        root.get("edit").children.append(mapped)
    for group, value in targets.items():
        root.find("edit", "damageGroups", group).children.append(kv("softTarget", value))
    stock_damage = SM_STOCK.StockText(ctx.stock).merged("entitydamage/zion/ai/default")
    for group in ([] if aliases else _headshot_tables(root, stock_damage)):
        ctx.row(name, "entityDamage", f"edit.damageGroups.{group}.damageGroupScalarInfo",
                "zion/ai/default head", src, rule="use the 2016 head scales and their matching weapon declarations")
    validate(ctx, root, "entityDamage", name, src)
    fix_lists(root)
    inh = root.get("inherit")
    if inh is not None:
        root.children.remove(inh)
    root.children.insert(0, kv("inherit", q(ctx.stock_ref("entityDamage", "zion/ai/default"))))
    ctx.row(name, "entityDamage", "inherit", '"zion/ai/default"', src, "inherit", '"entitydamage/ai/default"',
            "2016's generic AI damage groups (Eternal's headshot table names Eternal weapons)")
    if not summoned:
        _survived_limb_loss(ctx, root, src)
    ctx.add(OutDecl("entityDamage", name, root, [src], "damage groups"))


def _survived_limb_loss(ctx: Ctx, root: Node, src: str) -> None:
    """Each damage group of a limb-loss wound the demon lives through gets a DISMEMBERED gore level that does not kill
    (doomforge.eternal.rules.gore.injury: evidence and grade there). Reads the gore stage's converted wounds."""
    from mounts.doom_eternal.eternal.rules.gore import injury

    groups = injury.survived_groups([d.root for (t16, _), d in sorted(ctx.out.items()) if t16 == "gorewounds"])
    listed = root.find("edit", "damageGroups")
    for item in (listed.children if listed is not None else []):
        name = unquote(item.scalar("groupName") or "") if item.is_block else ""
        if name not in groups or item.get("goreLevelInfo") is not None:
            continue
        item.children.append(block("goreLevelInfo", kv("num", "1"),
                                   block("item[0]", kv("goreLevel", q(injury.DISMEMBERED)), kv("causesDeath", "false"))))
        ctx.row(ctx.names.entity_damage, "entityDamage", f"edit.damageGroups.{item.key}.goreLevelInfo",
                f"{injury.DISMEMBERED}, causesDeath false", src, f"edit.damageGroups.{item.key}.groupName", q(name),
                "a limb-loss wound Eternal opens on the living demon must not bleed it out in 2016's injury system")


# ------------------------------------------------------------------ movement graph
def _running_state(root, gait: str):
    # move_to has a walking and a running order. Some graphs use only a
    # sprint override. Bind that gait's actual state to the fast order.
    def state(walk):
        groups = [sub for sub in root.find("edit", "subGraphs").children
                  if sub.scalar("object", "object", "walkState") == q(walk)]
        if len(groups) != 1 or len(groups[0].get("nodes").children) != 1:
            raise ValueError(f"fast order requires a unique {walk} movement node")
        item = groups[0].get("nodes").children[0].find("object", "object", "stateName")
        if item is None or not unquote(item.value):
            raise ValueError(f"no stateName on {walk} movement node")
        return item

    if gait != "WALKSTATE_SPRINTING":
        raise ValueError(f"unsupported running order gait {gait!r}")
    node = state(gait)
    state("WALKSTATE_RUNNING").value = node.value
    return node.value


def build_movement(ctx: Ctx) -> None:
    src = "aimovementgraph/" + ctx.names.movement
    e = ctx.src.tree("aimovementgraph", ctx.names.movement).get("edit")
    root = movement_graph(e)
    gait = ctx.recipe.get("running_order_gait")
    if gait:
        state = _running_state(root, gait)
        ctx.note("fast movement order", gait, f"SDK run requests state {state}")
    for item in e.get("subGraphs").children:
        dist = item.scalar("object", "maxWalkStateDist")
        if dist:
            name = unquote(item.scalar("object", "name"))
            ctx.row(ctx.names.movement, "aiMovementGraph", f"subGraph {name}.maxWalkStateDist", length(dist), src,
                    f"edit.subGraphs.{item.key}.object.maxWalkStateDist", dist, LENGTH_RULE)
    validate(ctx, root, "aiMovementGraph", ctx.names.movement, src)
    ctx.note("movement graph", "Eternal list form (subGraphs num/item, one global link list)",
             "2016 graph form (subGraph/nodes/links keyed by start node), distances in game units")
    ctx.add(OutDecl("aiMovementGraph", ctx.names.movement, root, [src], "walk, run, sprint"))


# ------------------------------------------------------------------ components
# A wave's emitter sound is an entity in DOOM 2016: ``waveEmitterData_t.emitterSound`` is ``idDeclEntityDef*`` (the type
# info's field record VK 0x1431995F8, R-LB1 section 12), where Eternal names a sound event (``emitterData.
# emitterSoundEvent``). 2016's own waves write a speaker entityDef there: the only stock wave blast that sets it (the
# Cyberdemon's pound_cracks, both its telegraph and main emitter data) names an heir of ``speaker_beam``
# (idSpeaker_Beam, the speaker along the wave's beam) whose ``edit.soundShader`` is the sound, with ``editorVars
# placeable = false``; and the running wave (idAI2Component_WaveBlast::wave_t in the same type info) holds the
# entities it spawns from them as ``telegraphSoundBeamEnt`` and ``trailSoundBeamEnt``, both
# ``idManagedClassPtr < idSpeaker_Beam >``. ``speaker_beam`` ships in SnapMap's own container. So the event's sound decl
# is carried in such an heir, named after the wave component. Keyed on Eternal's emitterSoundEvent; one ported demon
# has a wave; grade: read (the field's type, the running wave's sound entities, 2016's own waves). Every recipe ships
# the brain's seeker (``--seeker script``: the native wave is renamed and never launched, and the brain plays the event
# on its lead), so this corrects what the engine resolves at load, not what is heard.
WAVE_SPEAKER = "speaker_beam"


def wave_speaker(ctx: Ctx, sound_ref: str, src: str, eternal_value: str | None) -> str:
    """The entityDef that plays a wave's sound (``sound_ref``, the event's sound decl) the 2016 way; returns its name."""
    name = f"{ctx.names.waveblast}_speaker"
    base = ctx.stock_ref("entityDef", WAVE_SPEAKER)
    root = Node("", children=[kv("inherit", q(base)), block("editorVars", kv("placeable", "false"), eq=False),
                              block("edit", kv("soundShader", q(sound_ref)))])
    key = "edit.waveAttacks_new.item[0].emitterData.emitterSoundEvent"
    ctx.row(name, "entityDef", "inherit", q(base), src, key, eternal_value,
            "2016's wave emitter sound is an entity: the stock wave's speaker form (idSpeaker_Beam)")
    ctx.row(name, "entityDef", "edit.soundShader", q(sound_ref), src, key, eternal_value, "reference renamed (TY7 bank)")
    validate(ctx, root, "entityDef", name, src)
    ctx.add(OutDecl("entityDef", name, root, [src], "the seeker wave's sound"))
    return name


def _sphere_list(ctx: Ctx, source: Node, src: str) -> Node | None:
    """Carry named radial ground attacks on the native slot 15 component.

    Read on two Eternal ground-pound actors and both stock sphereList
    declarations. The stock 1100 speed and 512 radius correspond to 20.955
    and 9.754 metres. Density and the energy multiplier are scalars.
    """
    spheres = source.find("edit", "sphereList")
    if spheres is None:
        return None
    fields = ("speed", "radius", "startOffset", "frontEffectHeight", "leadOffset",
              "radiusHeight", "radiusWidth", "wavefrontWidth", "wavefrontHeight")
    root = Node("", children=[block("edit", spheres)])
    result = transform(ctx, root, "aiComponent_WaveBlast", ctx.names.waveblast, src,
                       [(f"edit.sphereList.*.sphereData.{key}", LEN) for key in fields],
                       resolver(ctx), validate_keys=False)
    return result.find("edit", "sphereList")


def build_waveblast(ctx: Ctx, native_seeker: bool = True) -> None:
    if not ctx.names.waveblast:
        return
    src = f"aicomponent_waveblast/{ctx.names.waveblast}"
    source = ctx.src.tree("aicomponent_waveblast", ctx.names.waveblast)
    spheres = _sphere_list(ctx, source, src)
    w = source.find("edit", "waveAttacks_new", "item[0]")
    if w is None:
        if spheres is None:
            raise ValueError(f"{src} has no sphereList or waveAttacks_new entry")
        root = Node("", children=[block("edit", spheres)])
        validate(ctx, root, "aiComponent_WaveBlast", ctx.names.waveblast, src)
        ctx.add(OutDecl("aiComponent_WaveBlast", ctx.names.waveblast, root, [src], "radial ground blasts"))
        return
    em = w.get("emitterData")
    wave_name = unquote(w.scalar("name") or '"seeker"')
    name = wave_name if native_seeker else wave_name + "_native"
    item = block("item[0]", kv("name", q(name)),
                 kv("leadEmitter", q(PREFIX + unquote(em.scalar("leadEmitter")))),
                 # 2016 leaves its postEmitter along the path as the front passes (the Archvile's primary
                 # blast: preEmitter the telegraph rift, postEmitter the impact bursts, leadEmitter the front).
                 # That is Eternal's emitterData.emitter, the wave's body (ground fire, scorch decal).  Eternal's
                 # explodeEmitter is the single burst where the wave ends and has no 2016 wave key: written
                 # here it burst all along the path while the lead crossed at 30 m/s ("a quick zip", owner, M6).
                 kv("postEmitter", q(PREFIX + unquote(em.scalar("emitter")))),
                 kv("speed", length(w.scalar("speed"))), kv("radius", length(w.scalar("radius"))),
                 kv("radiusHeight", length(w.scalar("radiusHeight"))), kv("radiusWidth", length(w.scalar("radiusWidth"))),
                 kv("emitterDensity", em.scalar("density")), kv("allowRandomOffsets", w.scalar("allowRandomOffsets")),
                 kv("tracesPerFrame", w.scalar("maxTracesPerFrame")),
                 kv("lifetime", w.scalar("lifetime")), kv("telegraphTime", "0"),
                 kv("wavefrontDamage", q(PREFIX + unquote(w.scalar("wavefrontDamage")))),
                 kv("wavefrontWidth", length(w.scalar("wavefrontWidth"))),
                 kv("wavefrontHeight", length(w.scalar("wavefrontHeight"))),
                 block("mainEmitterData", kv("density", em.scalar("density"))))
    if (samples := w.scalar("useRandomTraceSamples")) is not None:
        item.children.append(kv("useRandomTraceSamples", samples))
    snd = ctx.sound(unquote(em.scalar("emitterSoundEvent")))
    for k, v, sk in (("speed", w.scalar("speed"), "speed"), ("radius", w.scalar("radius"), "radius"),
                     ("radiusHeight", w.scalar("radiusHeight"), "radiusHeight"),
                     ("radiusWidth", w.scalar("radiusWidth"), "radiusWidth"),
                     ("wavefrontWidth", w.scalar("wavefrontWidth"), "wavefrontWidth"),
                     ("wavefrontHeight", w.scalar("wavefrontHeight"), "wavefrontHeight")):
        ctx.row(ctx.names.waveblast, "aiComponent_WaveBlast", f"edit.waveAttacks.item[0].{k}", length(v), src,
                f"edit.waveAttacks_new.item[0].{sk}", v, LENGTH_RULE)
    for k, sk in (("lifetime", "lifetime"), ("tracesPerFrame", "maxTracesPerFrame"), ("emitterDensity", "emitterData.density")):
        ctx.row(ctx.names.waveblast, "aiComponent_WaveBlast", f"edit.waveAttacks.item[0].{k}", item.scalar(k), src,
                f"edit.waveAttacks_new.item[0].{sk}", item.scalar(k), "copied")
    ctx.row(ctx.names.waveblast, "aiComponent_WaveBlast", "edit.waveAttacks.item[0].telegraphTime", "0", src, "", None,
            "2016 form: the wave leaves at the ae_waveBlastTelegraph frame itself (TY4b 4)")
    for k, sk in (("leadEmitter", "emitterData.leadEmitter"), ("postEmitter", "emitterData.emitter"),
                  ("wavefrontDamage", "wavefrontDamage")):
        ctx.row(ctx.names.waveblast, "aiComponent_WaveBlast", f"edit.waveAttacks.item[0].{k}", item.scalar(k), src,
                f"edit.waveAttacks_new.item[0].{sk}", None, "reference renamed")
    if snd:
        speaker = wave_speaker(ctx, snd, src, em.scalar("emitterSoundEvent"))
        item.get("mainEmitterData").children.append(kv("emitterSound", q(PREFIX + speaker)))
        ctx.row(ctx.names.waveblast, "aiComponent_WaveBlast", "edit.waveAttacks.item[0].mainEmitterData.emitterSound",
                q(PREFIX + speaker), src, "edit.waveAttacks_new.item[0].emitterData.emitterSoundEvent",
                em.scalar("emitterSoundEvent"),
                f"the event as 2016's emitter sound: an {WAVE_SPEAKER} heir playing its sound decl (TY7 bank)")
    root = Node("", children=[block("edit", block("waveAttacks", kv("num", 1), item))])
    if spheres is not None:
        root.get("edit").children.append(spheres)
    validate(ctx, root, "aiComponent_WaveBlast", ctx.names.waveblast, src)
    ctx.note(f"{wave_name} wave", f"{w.scalar('speed')} m/s with a {w.scalar('lifetime')} s trail and "
             f"{unquote(w.scalar('wavefrontDamage'))} at the front",
             (f"2016 attack {name} uses the native wave path and impact emitter without steering")
             if native_seeker else
             (f"Native attack renamed {name}. Clip notifications drive the scripted path, moving lead, "
              "trail emitters, damage and impact."))
    ctx.add(OutDecl("aiComponent_WaveBlast", ctx.names.waveblast, root, [src], f"{wave_name} wave"))


def build_lasers(ctx: Ctx, native_helix: bool = False) -> None:
    if not ctx.names.lasers:
        return
    src = f"aicomponent_lasertargeter/{ctx.names.lasers}"
    e = ctx.src.tree("aicomponent_lasertargeter", ctx.names.lasers).get("edit")
    # 2016's laser targeter draws every laser of its list with the ribbon its decl names in
    # laserPinpoint_ribbonDecl (VK FUN_140551940 reads decl +0x108 as it adds a laser); Eternal's field of the
    # same name is the ribbon of every laser that names none of its own (FUN_1409671c0).  A laser with a ribbon
    # of its own (a collection entry's ribbonDecl) is added by the script layer with that ribbon (ai:laser_add).
    pin = e.scalar("laserPinpoint_ribbonDecl", default=None)
    edit = block("edit")
    name = unquote(pin) if pin else ""
    ribbon = ctx.carried_ref(("ribbon2",), name) if name else None
    rule = "reference renamed"
    if ribbon is None and name and ctx.stock.has_name(name, "ribbon") and not ctx.src.has("ribbon2", name):
        install = ctx.effects.assets.install
        ident = install.decl_key("ribbon2", name)
        if ident is None or install.best(ident) is None:
            ribbon = ctx.stock_ref("ribbon", name)
            rule = "Eternal has no such ribbon2; 2016 provides the named ribbon for the same field"
    if ribbon is not None:
        edit.children.append(kv("laserPinpoint_ribbonDecl", q(ribbon)))
        ctx.row(ctx.names.lasers, "aiComponent_LaserTargeter", "edit.laserPinpoint_ribbonDecl", q(ribbon), src,
                "edit.laserPinpoint_ribbonDecl", pin, rule)
    elif pin is not None:
        ctx.drop(ctx.names.lasers, "aiComponent_LaserTargeter", "edit.laserPinpoint_ribbonDecl", pin, src,
                 "no carried ribbon or matching stock replacement; the targeter keeps its default")
    # the helix laws, in units, for the brain (and for 2016's own helix when chosen); a targeter without rocket
    # helices writes none
    helixes = block("rocketHelixes", kv("num", 0))
    for item in (c for c in (e.find("rocketHelixes").children if e.find("rocketHelixes") is not None else ())
                 if c.key.startswith("item[")):
        name = unquote(item.scalar("name"))
        f0, f1 = item.scalar("chaseTargetDistance_forward", "minRange", default="0"), item.scalar("chaseTargetDistance_forward", "maxRange", default="0")
        r0, r1 = item.scalar("chaseTargetDistance_radial", "minRange", default="0"), item.scalar("chaseTargetDistance_radial", "maxRange", default="0")
        w0, w1 = item.scalar("chaseTargetRotationRate", "minRange", default="0"), item.scalar("chaseTargetRotationRate", "maxRange", default="0")
        ent = unquote(item.scalar("projectileEntityDefs", "item[0]"))
        for key, lo, hi, conv in (("chaseTargetDistance_forward", f0, f1, True), ("chaseTargetDistance_radial", r0, r1, True),
                                  ("chaseTargetRotationRate", w0, w1, False)):
            ctx.row(ctx.names.lasers, "aiComponent_LaserTargeter", f"rocketHelixes {name}.{key}",
                    f"{length(lo)}..{length(hi)}" if conv else f"{lo}..{hi}", src,
                    f"edit.rocketHelixes.{item.key}.{key}", f"{lo}..{hi}",
                    LENGTH_RULE if conv else "copied (degrees/s)")
        if native_helix and name != "rain":
            i = int(helixes.scalar("num"))
            helixes.children.append(block(f"item[{i}]", kv("name", q(name)),
                                          block("chaseTargetDistance_forward", kv("minRange", length(f0)), kv("maxRange", length(f1))),
                                          block("chaseTargetDistance_radial", kv("minRange", length(r0)), kv("maxRange", length(r1))),
                                          block("chaseTargetRotationRate", kv("minRange", w0), kv("maxRange", w1)),
                                          block("projectileEntityDefs", kv("num", 1), kv("item[0]", q(PREFIX + ent)))))
            helixes.get("num").value = str(i + 1)
    if native_helix and e.find("rocketHelixes") is not None:
        edit.children.append(helixes)
        edit.children.append(kv("rocketChaseTargetDef", q(ctx.stock_ref("entityDef", "ai/misc/nodraw_dynamic"))))
    root = Node("", children=[edit])
    validate(ctx, root, "aiComponent_LaserTargeter", ctx.names.lasers, src)
    sp = e.find("splineTargetingDefinitions", "item[0]")
    if e.find("laserCollections") is None:
        ctx.note("lasers", f"pinpoint laser at {unquote(e.scalar('laserPinpoint_bindTagName') or '')} (no laser "
                 "collections, no rocket helices, no spline targeting)",
                 "2016's laser targeter with its resolved pinpoint ribbon; the script layer turns it on "
                 "and off at the clips' rows")
        ctx.add(OutDecl("aiComponent_LaserTargeter", ctx.names.lasers, root, [src], "the pinpoint laser's ribbon"))
        return
    ctx.note("lasers", "two laser collections: laser_sources (4 lock-on ribbons, start delays 0/0.1/0.2/0.3 s) and "
             "main_beam (muzzlereference, ribbon main_beam, impact fx beam_impact, damage big_beam per frame)",
             "2016's laser targeter draws each laser of its list as a ribbon from its tag to the trace hit, with the "
             "decl's laserPinpoint_ribbonDecl (lock_on); it makes entries only in two stock states, so the script "
             "layer makes the demon's (ai:laser_add: the four laser_source tags, and muzzlereference with the "
             "main_beam ribbon), keeps the collections and start delays, and switches them at the clips' rows; the "
             "main beam's impact fx entity and big_beam radius damage at the hit are the script layer's")
    ctx.note("spline targeting", "rain splineTargetingDefinitions (2 splines, 9 offsets, scale 1/1.5, fxEnt rain_target)",
             "no 2016 key; values in the conversion table, the brain flies each rain rocket on its spline and spawns "
             "the rain_target fx entity at each point")
    for item in (c for c in sp.find("offsets").children if c.key.startswith("item[")):
        x, y = item.scalar("x", default="0"), item.scalar("y", default="0")
        ctx.row(ctx.names.lasers, "aiComponent_LaserTargeter", f"rain offsets.{item.key}", f"({length(x)}, {length(y)})", src,
                f"edit.splineTargetingDefinitions.item[0].offsets.{item.key}", f"({x}, {y})",
                LENGTH_RULE + "; brain data")
    for k in ("offsetScaleX.maxRange", "offsetScaleY.maxRange", "leadTargetMultiplier_1"):
        v = sp.scalar(*k.split("."))
        ctx.row(ctx.names.lasers, "aiComponent_LaserTargeter", f"rain {k}", v, src,
                f"edit.splineTargetingDefinitions.item[0].{k}", v, "copied; brain data")
    for item in (c for c in sp.find("splines").children if c.key.startswith("item[")):
        ctx.row(ctx.names.lasers, "aiComponent_LaserTargeter", f"rain spline {unquote(item.scalar('name'))}.maxHeight",
                length(item.scalar("maxHeight")), src, f"edit.splineTargetingDefinitions.item[0].splines.{item.key}.maxHeight",
                item.scalar("maxHeight"), LENGTH_RULE + "; brain data (table " +
                unquote(item.scalar("controlPointTable")) + ")")
    ctx.add(OutDecl("aiComponent_LaserTargeter", ctx.names.lasers, root, [src], "the lasers' ribbon, rocket helices"))


def build_positioning(ctx: Ctx) -> None:
    if not ctx.names.positioning:
        return
    src = f"aipositioningparms/{ctx.names.positioning}"
    rules = [("edit.data.*DistanceFromEnemy", LEN), ("edit.data.minEnemyPathDistance", LEN),
             ("edit.data.desiredFiringSolutionOffset", LEN), ("edit.data.desiredFiringSolutionRadius", LEN),
             ("inherit", ("ref", lambda t, p: ctx.stock_ref("aiPositioningParms", "default")))]
    root = transform(ctx, ctx.src.tree("aipositioningparms", ctx.names.positioning), "aiPositioningParms", ctx.names.positioning, src, rules)
    ctx.add(OutDecl("aiPositioningParms", ctx.names.positioning, root, [src], "positioning"))


def _targeting_name(ctx: Ctx) -> str:
    if ctx.names.targeting == "default":
        return "characters/" + ctx.demon
    return ctx.names.targeting


def _actor_target_points(ctx: Ctx) -> Node:
    from mounts.doom_eternal.eternal.rules.animation.table import load_table

    table = load_table(ctx.recipe["animlayer_table"], ctx.demon)
    tags = {name for name, _ in table.need("engine_tags")}
    points = [name for name in ("aimassist_body", "aimassist_head") if name in tags] or ["origin"]
    rows = block("targetPoints", kv("num", len(points)))
    for i, tag in enumerate(points):
        point = block(f"item[{i}]", kv("targetType", q("AIM_TARGET_TYPE_AIM_ASSIST AIM_TARGET_TYPE_SYNC_MELEE")),
                      kv("tagName", q(tag)))
        if i:
            point.set("trace", "true")
        rows.children.append(point)
    return rows


def build_targeting(ctx: Ctx) -> None:
    if ctx.names.targeting == "default":
        # The stock fallback targets the origin only for aim assist. The
        # player's sync query requires a point tagged for melee as well.
        rows = _actor_target_points(ctx)
        root = Node("", children=[kv("inherit", q(ctx.stock_ref("targeting", "default/ai"))), block("edit", rows)])
        name = _targeting_name(ctx)
        validate(ctx, root, "targeting", name, "entitydef/" + ctx.names.eternal_entity)
        ctx.add(OutDecl("targeting", name, root, ["entitydef/" + ctx.names.eternal_entity],
                        "host aim-assist and melee target points"))
        return
    src = f"targeting/{ctx.names.targeting}"
    rules = [("edit.targetPoints.item[].*", KEEP),
             ("inherit", ("ref", lambda t, p: ctx.stock_ref("targeting", "default/ai")))]
    # A variant can change only lockability while retaining its parent's
    # aim and melee points. Read them before substituting the stock base.
    from mounts.sdk.core.ledger import untracked

    origins = {}
    # Walking through an ancestor's inherit key only discovers a file.
    # transform records the effective fields against their source nodes.
    with untracked():
        tree = _resolved(ctx, "targeting", ctx.names.targeting, origins=origins)
    root = transform(ctx, tree, "targeting", ctx.names.targeting, src, rules, origins=origins)
    if ctx.recipe.get("actor_tag_targeting"):
        # A lockability override of the origin-only default still needs
        # the host's sync sockets. Never overwrite authored combat tags.
        source = ctx.src.tree("targeting", ctx.names.targeting)
        if unquote(source.scalar("inherit") or "") != "default" or source.find("edit", "targetPoints"):
            raise ValueError(f"{src} is not an override of the default targeting points")
        edit = root.get("edit")
        edit.children[:] = [n for n in edit.children if n.key != "targetPoints"]
        edit.children.append(_actor_target_points(ctx))
        validate(ctx, root, "targeting", ctx.names.targeting, src)
    ctx.add(OutDecl("targeting", ctx.names.targeting, root, [src], "aim-assist and melee target points"))


# ------------------------------------------------------------------ the Toybox chain
# The editor's placement box (renderInfo.size), not the demon's size: the held
# demon starts centred on the camera height (87.25), so a box taller than the
# tallest stock one (192, the Baron's 72 x 72 x 192) starts below the floor and
# the floor snap cannot recover it (TL2 D6: 185 x 185 x 256 refused, 96 x 96 x
# 192 placed).  The footprint is the demon's own, capped at 128: the widest
# nav-mesh class (NAVMESH_TYPE_128) a demon walks on.  The entityDef's
# collision stays Eternal's.
TOYBOX_MAX_Z = SM_CONTRACT.TOYBOX_MAX_Z
TOYBOX_MAX_XY = SM_CONTRACT.TOYBOX_MAX_XY
# the editor's model and animWeb: ctx.names.editor_md6 and editor_web (doomforge.doom2016.anim.editor; same names)


def toybox_size(size) -> tuple[int, int, int]:
    return SM_CONTRACT.cap_toybox_size(size)


def build_toybox(ctx: Ctx, recipe: dict, number: int) -> dict:
    """The demon's SnapMap decls and entityDef deltas (the SnapMap contract, doomforge.eternal.rules.snapmap) and the
    decl contribution's string table: the demon's Toybox and codex text from its Eternal codex entry, per language
    (``doomforge.eternal.rules.snapmap.contract.strings``)."""
    from mounts.doom_eternal.eternal.rules.snapmap import contract as snapmap

    ctx.snapmap = snapmap.build(ctx, recipe, number)
    tree_of = lambda t, n: ctx.src.tree(t, n) if n and ctx.src.has(t, n) else None
    return snapmap.strings(tree_of, ctx.names.eternal_entity, recipe)
