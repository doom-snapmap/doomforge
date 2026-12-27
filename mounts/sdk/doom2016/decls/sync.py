"""Native DOOM 2016 synchronized interaction participants and actor registration."""

from mounts.sdk.core.decl.decltext import Node
from mounts.sdk.doom2016.decls.build import block, kv, q

FINISH_2016 = {"FINISH_ACTION_DELETE_AFTER_TIME": "FINISHACTION_UNBIND"}
KILL_DAMAGE = "damage/zion/melee/sync_kill"


def player(attach: str) -> Node:
    return block("item[0]", kv("entityDef", q("player")), kv("attachJointName", q(attach)),
                 kv("spawnAction", q("SPAWN_NEVER")), kv("showAction", q("SHOW_WITH_ANIM")),
                 kv("clearWhenFinished", "true"))


def target(entity: str, attach: str) -> Node:
    return block("item[1]", kv("entityDef", q(entity)), kv("attachJointName", q(attach)),
                 kv("spawnAction", q("SPAWN_NEVER")), kv("showAction", q("SHOW_WITH_ANIM")),
                 kv("attachAction", q("ATTACH_NO_BIND")), kv("finishAction", q("FINISHACTION_UNBIND")),
                 kv("clearWhenFinished", "true"), kv("type", q("TARGET")))


def helper(key: str, entity: str, p: dict) -> Node:
    """A helper spawned only in states that animate its model."""
    finish = p.get("finishAction") or "FINISHACTION_UNBIND"
    return block(key, kv("entityDef", q(entity)), kv("attachJointName", q(p.get("attachJointName") or "attach01")),
                 kv("spawnAction", q("SPAWN_IF_HAS_ANIMATION")), kv("attachAction", q("ATTACH_SIMULATE_BIND")),
                 kv("finishAction", q(FINISH_2016.get(finish, finish))), kv("clearWhenFinished", "true"),
                 kv("type", q("HELPER")))


def sync_block(entity_ref: str | list[str], interaction_refs: list[str], group: str = "") -> Node:
    """``aiConstants.syncMelee`` of the demon's entityDef (stock form, entitydef/ai/demon/baron_base)."""
    entities = [entity_ref] if isinstance(entity_ref, str) else entity_ref
    return block("syncMelee",
                 block("syncMeleeEntityDefs", kv("num", len(entities)),
                       *[kv(f"item[{i}]", q(name)) for i, name in enumerate(entities)]),
                 block("syncGroups", kv("num", 1),
                       block("item[0]", kv("syncGroupName", q(group)),
                             block("syncInteractions", kv("num", len(interaction_refs)),
                                   *[kv(f"item[{i}]", q(n)) for i, n in enumerate(interaction_refs)]))))
