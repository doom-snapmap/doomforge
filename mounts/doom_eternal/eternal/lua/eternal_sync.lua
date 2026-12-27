-- eternal_sync.lua: what DOOM Eternal's sync kills do to a body of the demon that DOOM 2016's data cannot say, on
-- the Snapmap+ script API. Generic: it names no demon; the demon's generated table (lib/<brain>_sync.lua, named by its brain, written by
-- doomforge.eternal.emit from the gore pass) names the helper bodies and their gore nodes.
--
-- Eternal (read, work/GK/eternal-kill-inventory.md section 1): the sync entity's pre-cut kill model is a HELPER
-- participant with `copyTargetGore = true` (the model shows the wounds the demon already had), and its clips break
-- the model's ragdoll joints (`ae_breakConstraint "<constraint>" vec3`, `ae_breakPoseConstraint "<joint>"`), which the
-- converter carries as `ae_notify "eternal:breakConstraint:<constraint>:<vec3>"` and
-- `ae_notify "eternal:breakPoseConstraint:<joint>"` rows (doomforge.eternal.rules.animation.md6def).
--
-- The product calls used (the mod and the product ship together, so each is called directly):
--   * e:sync_partner() -> target, instigator, sync: the participants of the sync the helper is bound in (the
--     sync entity's active participants, idSyncEntity.activeParticipants: instance and idSyncParticipant type);
--     nil and why while the entity is in no sync;
--   * e:wounds_open() -> { node, ... }: the gore nodes open (or about to open) on the target (the entity's
--     idGoreComponent activeWounds and pendingWounds, as gore node names);
--   * e:run_event("ae_goreEnableByName", node): the engine's own wound-by-name event, on the helper;
--   * e:break_constraint(name): the game's own removal of one constraint of the helper's figure
--     (idPhysics_AF::DeleteConstraint on the figure's constraint of that name);
--   * e:wound_hides(wound, meshes): the skin a wound of the helper removes (when the table carries `hides`; the
--     meshes hidden when the game shows a gore wound, for a demon or an entity with a gore component).
--
-- Eternal's handlers (DOOMEternalx64vk.25216728, read):
--   * ae_breakConstraint: idAnimator_AF::BreakConstraint (0x14047D8E0) finds the constraint by name in the figure's
--     physics, deletes it (0x14053ED20) and applies the vec3 as an impulse at the centre of the constraint's first
--     body (physics vtable +0x100). The product removes the constraint; it does not apply the impulse (2016's
--     figure impulse slot is not located; Eternal's rows carry "( 1 1 0 )", one unit, read in the emitted rows).
--   * ae_breakPoseConstraint: releases one joint of the rig's idRigPoseConstraintComponent postPoseConstraints (the
--     pre-cut rig pins 25 child joints to parent joints, read in its md6Def). DOOM 2016's rig has no pose constraint
--     and the converter writes none, so in the port every joint is already free of one: the break has nothing to
--     act on and is done by construction.
--
-- The figure's constraint names: Eternal names a ragdoll constraint "<parent body>_to_<child body>" with bodies
-- "ragdoll_<joint>" (doomforge.eternal.read.gore type_ragdoll); the converter names each 2016 constraint by its
-- child body's joint (doomforge.eternal.rules.gore.ragdoll build_af). Read on the first ported demon's pre-cut figure.

local M = {}
local wounds = require("sync_wounds")

--- Eternal's copyTargetGore: every node open on the target that the helper's graph has is opened on the helper.
-- nodes: { [node name] = true } of the helper's graph. Returns the nodes opened, or nil and why.
M.copy_target_gore = wounds.copy

--- The 2016 figure's names for Eternal's constraint "<parent>_to_<child>": the child body's joint first, then the
-- name as Eternal spells it.
function M.figure_names(constraint)
  if type(constraint) ~= "string" then return {} end
  local child = constraint:match("_to_(.+)$")
  local out = {}
  if child then out[#out + 1] = (child:gsub("^ragdoll_", "")):lower() end
  out[#out + 1] = constraint
  return out
end

--- One `eternal:` notify of the helper's clip (args as the runtime splits "eternal:<command>:<a>:<b>"). Returns true
-- when it was the helper's and it is done, false and why otherwise.
function M.route(helper, args)
  local command = args and args[1]
  if command == "stopAllGoreFXForStuntDouble" then
    -- The original participant can still be spraying through the cut.
    -- Leave the replacement body's new wounds and both death fades alone.
    local target = helper:sync_partner()
    if not target or target:stop_gore_fx() then return true end
    return false, "could not stop the target's wound effects"
  elseif command == "breakConstraint" then
    local ok, why = false, "no constraint name"
    for _, name in ipairs(M.figure_names(args[2])) do
      ok, why = helper:break_constraint(name)
      if ok then return true end
    end
    return false, why
  elseif command == "breakPoseConstraint" then
    -- DOOM 2016's rig has no pose constraint and the port carries none, so the joint is already free: the break is
    -- done by construction. No product call is asked for: an entity asked for a name the product does not register
    -- stops the mod's script (R-AR7's guard).
    return true
  end
  return false, "not a helper body's notify"
end

--- Bind every helper body of a demon's table ({ [helper entityDef] = { nodes = { node, ... },
-- hides = { [wound] = { mesh, ... } } } }) on the product's registration table `reg` (the global `on` in a mod; a
-- test passes its own). `say` writes one line (warn). `later(s, fn)` runs fn after s seconds (the global `after`):
-- the helper is spawned before the engine binds it, so its sync is asked again for a few frames.
M.PARTNER_TRIES, M.PARTNER_WAIT = wounds.tries, wounds.wait

function M.bind(table_, reg, say, later)
  if reg == nil and type(net) == "table" and type(net.is_client) == "function" and net.is_client() == true then
    return
  end
  reg = reg or on
  say = say or warn or print
  later = later or after
  local said = {}
  local function once(key, line)
    if said[key] then return end
    said[key] = true
    say(line)
  end
  for def, spec in pairs(table_ or {}) do
    wounds.bind(def, spec, reg, say, later)
    reg.frame_event(def, "eternal", function(self, args)
      local ok, why = M.route(self, args)
      if not ok then once("route:" .. tostring(args and args[1]), "eternal_sync: " .. def .. ": " .. tostring(why)) end
    end)
  end
end

return M
