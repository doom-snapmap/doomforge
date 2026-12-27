"""The sync entity (an ``idSyncEntity`` entityDef of the mod) and the demon's ``syncMelee`` block.

Rules (keyed on Eternal's sync entityDef, its inheritance resolved; modelled on 2016's ``zion/syncmelee/baron``):

* class, model, animWeb and ``syncAnim`` from Eternal's entity: the model and the web are the mod's (their Eternal
  names under the mod's prefix, without the ``md6def/`` and ``animweb/`` type folders);
* the participant whose entityDef is Eternal's ``player``: DOOM 2016's own ``player`` (matched by declaration
  ancestry, so SnapMap's player takes it), written as every stock 2016 sync entity writes it (Eternal's attach joint,
  ``SPAWN_NEVER``, ``SHOW_WITH_ANIM``, ``clearWhenFinished``);
* the ``TARGET`` participant: the mod's demon, written as stock 2016 demons declare their target
  (``ATTACH_NO_BIND``, ``SPAWN_NEVER``, ``SHOW_WITH_ANIM``, ``FINISHACTION_UNBIND``, ``clearWhenFinished``): Eternal's
  ``ATTACH_SIMULATE_BIND`` / ``SPAWN_IF_HAS_ANIMATION`` for its target are not what 2016 writes for one (no stock
  2016 target does);
* a ``HELPER`` participant only when the mod writes its entityDef (a body of the demon that plays in the target's
  place, doomforge.eternal.rules.sync.plan.stand_ins: the gore pass writes its entityDef and gore graph), in the form
  DOOM 2016's own gore bodies take (``syncmelee/baron``'s ``ai/demon/baron/attachments/death1_body``: Eternal's attach
  joint, ``SPAWN_IF_HAS_ANIMATION``, ``ATTACH_SIMULATE_BIND``, the finish action, ``clearWhenFinished``, type
  ``HELPER``, no ``showAction``); a finish action 2016 lacks (``FINISH_ACTION_DELETE_AFTER_TIME``) is written
  ``FINISHACTION_UNBIND`` (DESIGN.md 1.1: the body's removal is its fade, its clip's burn-away). Eternal's
  ``copyTargetGore`` and ``spawnFatLootFromEnt`` have no 2016 participant key: the wound copy is the script layer's
  (doomforge/eternal/lua/eternal_sync.lua), the loot 2016's own.

Checked on one demon's sync entity (5 participants, 2 written); grade: read for the forms, inferred for the engine
spawning a mod's sync entity in SnapMap (the reader of ``syncMeleeEntityDefs`` tests no game mode, R-GK1 section 9).
"""

from __future__ import annotations

from mounts.sdk.core.decl.decltext import Node, unquote
from mounts.sdk.doom2016.decls.build import block, kv, q

from mounts.sdk.doom2016.decls.sync import FINISH_2016, helper, player, sync_block, target


def bare(name: str, folder: str) -> str:
    return name[len(folder):] if name.startswith(folder) else name


def sync_entity(plan, prefix: str, demon_entity: str, cls: str,
                helpers=()) -> tuple[Node, list[tuple[str, str, str, str]]]:
    """The 2016 entityDef (root Node) and its conversion rows (key, value, Eternal value, rule). ``helpers``: the
    helper participants the mod writes ({participant: Eternal row, entity: 2016 entityDef name})."""
    from mounts.doom_eternal.eternal.rules.sync.plan import player_participant, target_participant

    e = plan.edit
    rows = []
    model = prefix + plan.model_path(plan.model)
    web = prefix + bare(plan.web, "animweb/")
    anim = unquote(e.scalar("syncAnim") or "")
    sync_anim = prefix + bare(anim, "animweb/") if anim else web + "/null/null"
    p = player_participant(plan) or {}
    t = target_participant(plan) or {}
    parts = block("participants", kv("num", 2 + len(helpers)), player(p.get("attachJointName") or "attach00"),
                  target(demon_entity, t.get("attachJointName") or "attach01"))
    for i, h in enumerate(helpers):
        parts.children.append(helper(f"item[{2 + i}]", h["entity"], h["participant"]))
        rows.append((f"edit.participants.item[{2 + i}]", h["entity"], q(h["participant"].get("entityDef", "")),
                     "a body of the demon in the target's place, the stock 2016 gore-body helper form "
                     "(SPAWN_IF_HAS_ANIMATION, ATTACH_SIMULATE_BIND, " +
                     FINISH_2016.get(h["participant"].get("finishAction") or "", h["participant"].get("finishAction")
                                     or "FINISHACTION_UNBIND") + ")"))
    edit = block("edit", block("renderModelInfo", kv("model", q(model))), kv("syncAnim", q(sync_anim)),
                 kv("animWeb", q(web)), parts)
    inv = e.get("postSyncInvulnerabilityItems")
    if inv is not None:
        edit.children.append(inv.copy())
    rows += [("edit.renderModelInfo.model", q(model), e.scalar("renderModelInfo", "model") or "", "the mod's sync model"),
             ("edit.syncAnim", q(sync_anim), e.scalar("syncAnim") or "", "the mod's sync animWeb"),
             ("edit.animWeb", q(web), e.scalar("animWeb") or "", "the mod's sync animWeb"),
             ("edit.participants.item[0]", "player", q(p.get("entityDef", "")),
              "2016's player entityDef, the stock participant form"),
             ("edit.participants.item[1]", demon_entity, q(t.get("entityDef", "")),
              "the mod's demon, the stock 2016 target form (ATTACH_NO_BIND, SPAWN_NEVER, FINISHACTION_UNBIND)")]
    root = Node("", children=[kv("class", q(cls)), block("editorVars", kv("placeable", "false"), eq=False), edit])
    return root, rows


__all__ = ["FINISH_2016", "bare", "helper", "sync_block", "sync_entity"]
