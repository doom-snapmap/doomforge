"""Ordered native predicates and damage mappings shared by enemy writers and gates."""

from mounts.sdk.core.decl.decltext import parse, quote, unquote, write
from mounts.sdk.doom2016.decls.build import block, kv

WOUNDS = {"SYNC_OPERATOR_GORED", "SYNC_OPERATOR_NOT_GORED"}
BLACKBOARD = "SYNC_OPERATOR_HAS_BLACKBOARD_ENTRY"
TENDRILS = (
    "damage/zion/firearm/sp/bfg_charge_sphere_arc",
    "damage/player/mp/power/bfg_tendril",
    "damage/player/coop/loadout/bfg_mp_base_tendril",
    "damage/zion/firearm/sp/bfg_charge_sphere_arc_zapping",
)
PLASMA = tuple("damage/zion/firearm/sp/plasma_rifle_secondary_stun" + tail
               for tail in ("", "_splash", "_mastery", "_splash_mastery"))


def _items(node):
    return [c for c in node.children if c.key.startswith("item[")] if node else []


def order_wounds(tree):
    """Move only misplaced wound tests, preserving the order of all other checks."""
    req = tree.find("edit", "aiRequirements", "requirements")
    rows = _items(req)
    ops = [unquote(r.scalar("operatorType")) for r in rows]
    if BLACKBOARD not in ops:
        return False
    first = ops.index(BLACKBOARD)
    late = [i for i in range(first + 1, len(rows)) if ops[i] in WOUNDS]
    if not late:
        return False
    fixed = rows[:first] + [rows[i] for i in late] + [rows[i] for i in range(first, len(rows)) if i not in late]
    req.children = [c for c in req.children if not c.key.startswith("item[")]
    for i, row in enumerate(fixed):
        row.key = f"item[{i}]"
        req.children.append(row)
    return True


def order_sync_files(folder):
    for path in (folder / "decls/syncinteractions").rglob("*.decl"):
        data = path.read_text(encoding="utf-8")
        if "HAS_BLACKBOARD_ENTRY" in data:
            tree = parse(data)
            if order_wounds(tree):
                path.write_text(write(tree), encoding="utf-8", newline="\n")


def add_stun_mappings(tree, supported):
    """Use the native pain graph, preserving donor mappings and stagger priority."""
    mappings = tree.find("edit", "mappings")
    if mappings is None or not ({"PAIN_STUN", "PAIN_STUN_LOOP"} & supported):
        return False
    rows = _items(mappings)
    existing = {unquote(row.scalar("damageDecl")) for row in rows}
    stagger = [r for r in _items(tree.find("edit", "defaultMapping", "table", "reactions"))
               if unquote(r.scalar("reaction")) in ("PAIN_STAGGER", "PAIN_STAGGER_VULNERABLE")]
    index = len(rows)
    for name in TENDRILS + PLASMA:
        if name in existing:
            continue
        reaction = "PAIN_STUN_LOOP" if name in TENDRILS or "PAIN_STUN" not in supported else "PAIN_STUN"
        if reaction not in supported:
            reaction = "PAIN_STUN"
        reactions = block("reactions", kv("num", 1 + len(stagger)),
                          block("item[0]", kv("totalDamageNeeded", 0), kv("reaction", quote(reaction))))
        for i, row in enumerate(stagger, 1):
            copied = row.copy()
            copied.key = f"item[{i}]"
            reactions.children.append(copied)
        mappings.children.append(block(f"item[{index}]", kv("damageDecl", quote(name)), block("table", reactions)))
        index += 1
    mappings.set("num", str(index))
    return index != len(rows)
