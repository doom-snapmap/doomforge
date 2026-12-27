-- enemy_brain.lua: the Enemy SDK's brain for a DOOM Eternal demon on the Snapmap+ script API.
-- One machine per demon (the evaluator fsm.lua running the demon's converted combat graph with
-- eternal_classes.lua), every engine call through adapter_product.lua. A demon is a spec (see
-- doomforge/demons/<demon>/lua/): the names of its converted modules and the few facts that differ per demon.
-- enemy.lua binds the handlers below to the demon's entityDef; everything here is ordinary
-- library code (scripts/lib/).
--
--   spec.name          the demon's name in log lines
--   spec.graph         the converted combat FSM module (the demon's <x>combat)
--   spec.classes       { attackgraph =, positioning =, targeting =, waveblast = } module names
--                      (each optional: a demon without one leaves it out)
--   spec.attacks       the demon's attack mechanics module, or nil ("eternal_attacks")
--   spec.adapter       the demon's facts for the adapter (adapter_product.lua DEFAULT): web_prefix,
--                      explosion_fx, inventory, ...
--   spec.class_config  the demon's facts for the class library (eternal_classes.lua DEFAULT_CFG)
--   spec.tables        { [control table name] = module } the brain's splines name
--   spec.tokens        the attack-token table module ("ai_tokens")
--   spec.damagestates  the converted damage-state graph module (aidamagestategraph): the brain reads its pain
--                      nodes' TimeSincePain gates (B.pain_gates), which the engine's threat table cannot hold
--   spec.tags, spec.fk the md6 tag and fkGraph effector modules (optional)
--   spec.web           the animWeb node flag module: { flags = { [node] = "AW_CF_..." } } (optional)
--   spec.behavior      the keys of the Eternal aiBehavior the brain reads: the recoil alias and its
--                      remappings by web node (optional)
--   spec.blend_frames  the animWeb's default blend in frames (its defaultBlendDuration), or nil
--   spec.walk_speed    the demon's walk speed in units per second (the hangout's maxTravelTime), or nil
--
-- What arrives, and where it goes:
--   spawn       a machine for the demon (tokens are shared by every demon of the map: fsm.tokens);
--               what the map's author set on it in the editor is read, and SnapMap's orders followed (enemy_snapmap.lua)
--   think       the frame's pain reactions enter the pain history with the damage the frame dealt,
--               then classes.tick, then one FSM update (B.step) unless the engine plays a pain that
--               takes the body: Eternal's combat FSM is a child of the alert cycle, which is in its
--               pain state then (whether it resumes or restarts after the pain is not read; it resumes)
--   damage      weak-point bookkeeping (hit.location, hit.amount) and the frame's damage sum
--   pain        the engine's reaction (its threat table and pain graph chose it)
--   death       every state exits (lasers off, tokens back) and the machine stops
--   projectile  a projectile the weapon launched: its helix (or its spline) is attached
--   frame       the ae_notify rows of the animation layer (the TY5 scheme):
--                 fsm_interrupt_window:<fsm>:<s>   blackboard:<k>=<v>   blackboard_remove:<k>
--                 end_spline:<name>   blend_window:<frame>   laser_autostop:<tag>:<s>
--                 eternal:waveBlastTelegraph:<wave>:<delay>:<tag>

local B = {}

B.PATH_CAP = 128
-- the gaits Eternal's actor has a rear footstep table for (actorConstants: footstepEffectTable<gait>
-- and rearFootstepEffectTable<gait>)
local footstep_tables = {
  { "footstepEffectTable", "rearFootstepEffectTable" },
  { "footstepEffectTable_Sprint", "rearFootstepEffectTable_Sprint" },
  { "footstepEffectTable_SlowWalk", "rearFootstepEffectTable_SlowWalk" },
}

--- The entrance node ("subweb/node") an Eternal entityDef's spawnSettings.entranceAnimPath names, or nil. Eternal's
--- first ported demon borrows another demon's path; the node is named the same in every web that has one.
function B.entrance_node(entity)
  local ss = type(entity) == "table" and ((entity.edit or {}).aiEditable or {}).spawnSettings or nil
  local p = ss and ss.entranceAnimPath
  if type(p) ~= "string" then return nil end
  local sub, node = p:match("([^/]+)/([^/]+)$")
  return sub and (sub .. "/" .. node) or nil
end

--- Whether a web path ends in the node "subweb/node" (either may carry the web's prefix).
function B.same_node(path, node)
  if type(path) ~= "string" or type(node) ~= "string" then return false end
  local a, b = path:lower(), node:lower()
  return a == b or a:sub(-(#b + 1)) == "/" .. b
end

--- The pain gates of an Eternal damage-state graph (the demon's converted aidamagestategraph module):
--- { [pain that happened] = { [reaction it blocks] = seconds } }, "*" for a gate on a pain of any type.
--- Eternal enters a pain node only when its TimeSincePain conditions pass: idAIDamageState_LinkCondition_TimeSincePain
--- (FUN_140ac8dd0, build 25216728, read) passes when the game time is at least the time of the last pain of its
--- painType (of any type when it names none) plus timeInSeconds. So a pain P blocks the reaction R of every enabled
--- node gated on P for its seconds; a reaction two gated nodes give is blocked for the shorter gate, since either node
--- then admits it. DOOM 2016's threat table re-arms each reaction on its own timer only (the node's
--- minReEnterSeconds, carried by the converter), so the brain applies the gates through the product's block_pain.
--- Not carried: the condition's own exception for one AI flag and falter or pushback (FUN_140ac8dd0's second test),
--- and the node a reaction came from (block_pain blocks the reaction whichever node gives it).
function B.pain_gates(graph)
  local gates = {}
  local edit = type(graph) == "table" and graph.edit or nil
  for _, sg in ipairs(edit and edit.subGraphs or {}) do
    for _, nd in ipairs((sg.params or {}).nodes or {}) do
      local n = nd.params or {}
      if n.enabled ~= false then
        local reactions, conds = {}, {}
        for _, a in ipairs(n.actions or {}) do
          if a.class == "idAIDamageState_StateAction_Pain" and a.params and a.params.reaction then
            reactions[#reactions + 1] = a.params.reaction
          end
        end
        for _, cnd in ipairs(n.conditions or {}) do
          local p = cnd.params or {}
          if cnd.class == "idAIDamageState_LinkCondition_TimeSincePain" and tonumber(p.timeInSeconds) then
            conds[#conds + 1] = { pain = p.painType or "*", seconds = tonumber(p.timeInSeconds) }
          end
        end
        for _, r in ipairs(reactions) do
          for _, cnd in ipairs(conds) do
            local g = gates[cnd.pain] or {}
            gates[cnd.pain] = g
            if not g[r] or cnd.seconds < g[r] then g[r] = cnd.seconds end
          end
        end
      end
    end
  end
  return gates
end

-- The class library's configuration for a demon's spec (eternal_classes.lua build): its converted attack graph,
-- positioning parms, targeting, AI component and hangout parms, the animWeb's node flags and the spec's own
-- class_config. The brain builds its classes from it, and so does the offline brain checker
-- (doomforge.eternal.brain_check), so the checker runs the classes the game runs.
function B.class_config(spec, opts)
  opts = opts or {}
  local attacks = spec.attacks and require(spec.attacks) or nil
  local c = spec.classes or {}
  local tables = B.tables(attacks, spec.tables)
  -- the animWeb's node custom flags (written by the emitter from Eternal's animWeb decl)
  local okw, web = false, nil
  if spec.web then okw, web = pcall(require, spec.web) end
  local ccfg = {
    attackgraph = c.attackgraph and require(c.attackgraph) or nil,
    positioning = c.positioning and require(c.positioning).edit.data or nil,
    -- Eternal's aiMonsterType_t (written by the brain pack): a monsterTypes list read as Eternal reads it
    monster_types = (function() local ok, t = pcall(require, "ai_monster_types"); return ok and t or nil end)(),
    targeting = c.targeting and require(c.targeting) or nil,
    waveblast = c.waveblast and require(c.waveblast) or nil,
    attacks = attacks,
    tables = tables,
    node_flags = okw and type(web) == "table" and web.flags or nil,   -- animWeb node -> custom flags (AW_CF_*)
    node_index = okw and type(web) == "table" and web.index_scalar or nil,   -- animWeb node -> the variable its blend picks its clip by
    force_entry = okw and type(web) == "table" and web.force_entry or nil,
    walk_speed = spec.walk_speed,       -- the demon's walk speed, units/s: the library applies maxTravelTime with it
    locomotion = opts.locomotion,       -- an enemy_locomotion object with the perch mode (a hanging demon's), or nil
  }
  -- the demon's Eternal AI component (a raw module of its aicomponent decl) and its hangout positioning parms: the
  -- class library's grenade launcher, beam shot range and hangout search read them (a demon without them has none)
  local comp = c.component and require(c.component).edit or nil
  if comp then
    local gl = comp.grenadeLauncherInfo
    if gl then
      local w = gl.enemyMoveIntervalToTrigger
      ccfg.grenade_launcher = { enemyMoveIntervalToTrigger = type(w) == "table" and w.value or w,
                                speedRange = gl.speedRange, distRange = gl.distRange, defaultSpeed = gl.defaultSpeed }
    end
    ccfg.beam_shot_range = comp.beamShotRange
  end
  if c.hangout then
    local hangout = require(c.hangout).edit
    local hp = {}
    for k, v in pairs(hangout.data or {}) do
      if type(v) == "table" and v.value ~= nil then v = v.value end   -- a { value = } field of the decl
      if type(v) ~= "table" then hp[k] = v end
    end
    ccfg.hangout_parms = hp
    ccfg.hangout_cooldown = hangout.hangoutCooldownInSeconds
  end
  -- the demon's own data modules the library reads by its spec's names, never by a name every demon writes: one Lua
  -- state serves every demon of a pack (R-SK1): the positioning decls its graph names (spec.positionings) and its
  -- aiBehavior's keys (spec.behavior: minThrowDot)
  if spec.positionings then
    local okp, mod = pcall(require, spec.positionings)
    ccfg.positionings = okp and type(mod) == "table" and mod or nil
  end
  if spec.behavior then
    local okb, mod = pcall(require, spec.behavior)
    ccfg.behavior = okb and type(mod) == "table" and mod.edit or nil
  end
  -- the demon's position-awareness component (aicomponent/positionawareness: the pose sets Shared_Reposition chooses from)
  if c.position_awareness then
    local okp, pa = pcall(require, c.position_awareness)
    ccfg.position_awareness = okp and type(pa) == "table" and pa.edit or nil
  end
  for k, v in pairs(spec.class_config or {}) do ccfg[k] = v end
  if spec.combat_library then
    ccfg.combat_library = require(spec.combat_library)
    ccfg.combat_library.configure(ccfg, spec, comp)
  end
  return ccfg, attacks, tables
end

local function with_setting(settings, key, value)
  local copy = {}
  for k, v in pairs(settings or {}) do copy[k] = v end
  copy[key] = value
  return copy
end

-- A child can have its own SDK controller or another Eternal brain. Do not
-- change the caller's spec (it can also back a standalone encounter).
function B.bind_helper(def, spec)
  local class = require("enemy").class(spec):extend({ helper = true })
  return class:bind(def)
end

function B.new(spec, opts)
  opts = opts or {}
  local name = spec.name or "Demon"
  local fsm = require("fsm")
  local classes_mod = require("eternal_classes")
  local snapmap = require("enemy_snapmap")
  local attacks = spec.attacks and require(spec.attacks) or nil
  local adapter = require("adapter_product")
  local graph = require(spec.graph)
  local c = spec.classes or {}
  local ccfg, _, tables = B.class_config(spec, opts)
  -- the animWeb's node flags and entrance exits (written by the emitter from Eternal's animWeb decl)
  local okw, web = false, nil
  if spec.web then okw, web = pcall(require, spec.web) end
  local pain_gates = B.pain_gates(spec.damagestates and require(spec.damagestates) or nil)
  local cls = classes_mod.build(ccfg)
  local behavior_keys = B.behavior_keys(graph, ccfg.attackgraph, spec.entity)
  local tokens = require(spec.tokens or "ai_tokens")
  -- md6 tags resolve to their parent joint (the product's e:tag reads joints)
  local okt, tags = false, nil
  if spec.tags then okt, tags = pcall(require, spec.tags) end
  -- Eternal fkGraph effectors -> the md6 tag each tracks (an overrideFocusTag names an effector)
  local okf, fk = false, nil
  if spec.fk then okf, fk = pcall(require, spec.fk) end
  local targeting = c.targeting and require(c.targeting) or nil
  -- the demon's Eternal entityDef (its actorConstants name the rear footstep tables)
  local oke, entity = false, nil
  if spec.entity then oke, entity = pcall(require, spec.entity) end
  -- the demon's Eternal aiBehavior: the recoil alias and animation.aliasRemappings (adapter_product, "recoil")
  local okb, behavior = false, nil
  if spec.behavior then okb, behavior = pcall(require, spec.behavior) end
  local bedit = okb and type(behavior) == "table" and behavior.edit or {}
  -- the meshes each gore wound hides (written by the emitter from Eternal's baked wound masks)
  local okg, gore = false, nil
  if spec.gore then okg, gore = pcall(require, spec.gore) end
  local said_gore = false
  local said_wounds = false
  -- the breakables the gore spawns and what their Eternal destructible decls say (written by the emitter)
  local okd, destructibles = false, nil
  if spec.destructibles then okd, destructibles = pcall(require, spec.destructibles) end
  -- the pain each wound requests when it opens (written by the emitter from Eternal's requestedPainType)
  local okp, wound_pains = false, nil
  if spec.wound_pains then okp, wound_pains = pcall(require, spec.wound_pains) end
  local acfg = { force_blend_frames = spec.blend_frames,
                 tables = tables, joints = okt and tags or {},
                 effectors = okf and fk or {},
                 lasers = targeting and targeting.edit and targeting.edit.laserCollections or nil,
                 recoil_alias = bedit.weaponUseBehaviors and bedit.weaponUseBehaviors.recoilAnimAlias or nil,
                 alias_remaps = bedit.animation and bedit.animation.aliasRemappings or nil,
                 attacks = spec.attacks }
  for k, v in pairs(spec.adapter or {}) do acfg[k] = v end
  local A = opts.adapter or adapter.new(acfg)
  if opts.trace then B.trace_adapter(A) end
  -- a demon that hangs on walls and ceilings (spec.locomotion: Snapmap+'s enemy_locomotion modes and its perch
  -- settings) gets its locomotion object on this adapter; the class library ticks it
  if spec.locomotion and not cls.cfg.locomotion then
    local settings = spec.locomotion
    if ccfg.hangout_cooldown ~= nil and (not settings.perch or settings.perch.cooldown_seconds == nil) then
      settings = with_setting(settings, "perch", with_setting(settings.perch, "cooldown_seconds", ccfg.hangout_cooldown))
    end
    cls.cfg.locomotion = require("enemy_locomotion").new(A, settings)
  end
  local brains = {}                  -- entity -> { m, pains, dmg, autostop }
  local said = false
  local brain = { A = A, adapter = A, classes = cls, brains = brains, native_search = true,
                  helper = spec.helper, phases = spec.phases, on_phase = spec.on_phase }
  -- the entrance node of a teleport or entrance spawn (spawnSettings.entranceAnimPath: "<web>/<subweb>/<node>")
  local entrance = B.entrance_node(oke and entity or nil)

  -- Before any demon of the entityDef spawns (enemy.bind). A teleport spawn keeps SnapMap's own timing, as every
  -- SnapMap demon (owner, 2026-11-19: the teleport-in is borrowed from DOOM 2016, its timing with it).
  function brain.bind(def)
    if cls.bind_guard then cls.bind_guard(def, brains) end
    -- A hide on a sync clip can stop the gore graph separately from the
    -- entity FX. Combat frame callbacks are suspended during that very clip.
    on.frame_event(def, "gore_fx_stop", function(e)
      if not e:stop_gore_fx() then warn(name .. ": could not stop wound effects at hide") end
    end)
    -- Enemy.think is gated by body ownership and ends at death. A projectile
    -- already in flight still needs one update per frame until removal.
    on.tick("eternal.aftermath." .. def, function(dt)
      for e, b in pairs(brains) do
        if not b.stepped and b.m.attack_rt and e:spawn_id() == b.id then
          cls.aftermath(b.m, e, dt)
        end
        b.stepped = false
      end
    end)
    local ok, why = adapter.fx_hard_stops()
    if not ok then warn(name .. " brain: the effects keep the game's own stop (" .. tostring(why or "fx_hard_stops answered false") .. "): a stopped model fades instead of ending") end
    -- Eternal sets each gore piece's velocity from its destructible decl (the preset and the force, the hit's force
    -- left out for DESTRUCT_FLAG_IGNORE_EXTERNAL_FORCE: FUN_140AF8020, FUN_140AF3F10); 2016's break throws the pieces by
    -- explosion records, the hit's among them. Every breakable of the demon is named to the engine with its decl.
    if okd and type(destructibles) == "table" then
      local said_dd = false
      for bdef, dspec in pairs(destructibles) do
        local ok, why = adapter.destructible(bdef, dspec)
        if not ok and not said_dd then
          said_dd = true
          warn(name .. " brain: the breakable " .. tostring(bdef) .. " keeps the game's throw (" .. tostring(why) .. ")")
        end
      end
    end
  end

  local function read_difficulty() return B.difficulty() end

  function brain.spawn(self)
    if brains[self] then brain.remove(self) end
    if not said then
      said = true
      if read_difficulty() == nil then
        warn(name .. " brain: game.difficulty() gave no level; the attack-token table's medium row is used")
      end
    end
    local m = fsm.new(graph, cls.conditions, cls.actions, {
      adapter = A, now = A.now, random = A.random, tokens = tokens, difficulty = read_difficulty() or 1,
      path_cap = opts.path_cap or B.PATH_CAP,
      behavior_keys = behavior_keys,                         -- the AI's behaviour-key list (B.behavior_keys)
      on_stop = function(mm, e, reason) cls.shutdown(mm, e, reason) end,
      on_pipe = cls.on_pipe,                                 -- what a link's condition found, to the state it enters
      -- opts.trace: one script-log line per transition (live sessions read the brain's path)
      on_transition = opts.trace and function(r)
        print(string.format("brain %.2f %s %s %s -> %s%s", r.t or 0, r.kind or "", r.fsm or "",
          tostring(r.from), tostring(r.to), r.link and (" via " .. r.link) or ""))
      end or nil,
    })
    brains[self] = { m = m, id = self.spawn_id and self:spawn_id(), pains = {}, dmg = 0,
                     autostop = {}, placement = snapmap.of(self) }
    -- Follow orders can change the SnapMap defense point after spawn.
    local placement = brains[self].placement
    m.spawn_position = placement and placement.home
    -- Eternal opens a wound on the damage that landed inside that wound's own hit spheres (its per-wound counter,
    -- FUN_140C47480); 2016 counts the whole damage group's lost health. The product counts per wound for a demon
    -- that asks (R-SP1); when the call answers false the demon keeps 2016's rule, which opens a wound sooner.
    if not brain.helper then
      local okw, why = self:wound_damage_counts(true)
      if not okw and not said_wounds then
        said_wounds = true
        warn(name .. " brain: wounds open on the damage group's lost health, the game's rule (" .. tostring(why) .. ")")
      end
    end
    -- Eternal removes a wounded zone's skin by a baked mask; the converted model carries that skin as surfaces of
    -- its own and the engine hides them when it shows the wound (the generated <brain>_gore table, named by the brain)
    if okg and type(gore) == "table" then
      for wound, meshes in pairs(gore) do
        local ok, why = A.wound_hides(self, wound, meshes)
        if not ok and not said_gore then
          said_gore = true
          warn(name .. " brain: the wound " .. tostring(wound) .. " cannot hide its meshes (" .. tostring(why) .. ")")
        end
      end
    end
    -- Eternal plays rearFootstepEffectTable for the rear feet (ae_leftRearFoot, ae_rightRearFoot:
    -- FUN_140b2e410); 2016 picks the table by gait only, so each gait's pair is named to the engine
    if oke and type(entity) == "table" then
      local ac = (entity.edit or {}).actorConstants or {}
      for _, keys in ipairs(footstep_tables) do
        local front, rear = ac[keys[1]], ac[keys[2]]
        if front and rear and front ~= rear then A.rear_footsteps(self, front, rear) end
      end
    end
    -- Eternal's clips rotate the leg joints and its rig IK moves the result by the ground after every layer
    -- (idRigIKComponentInstance, update 0x1419EFB70); 2016's leg rig is told to take its targets from that pose.
    -- A model emitted without the rig's joints answers "no leg rig" and keeps its forward legs.
    A.posed_legs(self)
    -- Eternal takes an fk effector's reference pose from the poseReferenceAnim its fkGraph names (FUN_140746e70);
    -- 2016 from the anim web's current leaf (FUN_140418bf0), so the aim and look goals jump at a blend's
    -- heavier-leaf switch. The engine is told to take Eternal's order.
    if spec.fk then A.fk_reference_pose(self) end
    -- Eternal's animation commands nest a change or a forced via over a running blend (intrBlend MULTI,
    -- FUN_1408f2d40 / FUN_1408f0ee0); 2016's script orders wait (a change) or end the blend at once (a forced via).
    -- The engine is told to give this demon's orders Eternal's mode.
    A.eternal_interrupts(self)
    return m
  end

  function brain.think(self, dt, state)
    local b = brains[self]
    if not b then return end
    if b.m.stopped then return end
    -- A pain enters the history with the damage of the hit that caused it (Eternal's PainTaken counts a pain only
    -- with frame damage above its threshold, FUN_1407c9240). The engine reports the reaction one think after the
    -- damage, so the damage of the think before counts with this one's: with this think's alone a pushback that
    -- landed in the choice state entered the history with 0 damage and never started the evade (measured: rocket
    -- 480 at -5 ms, PAIN_PUSHBACK at 0, PainTaken refused in every evaluation after it).
    local dmg = b.dmg + (b.dmg_prev or 0)
    for i, p in ipairs(b.pains) do
      b.m:remember("pain", { reaction = p.reaction, damage = dmg, attacker = p.attacker, decl = p.decl })
      if cls.pain_event then cls.pain_event(b.m, p.reaction) end   -- the FSM event a pain raises (light falter)
      b.pains[i] = nil
    end
    b.dmg_prev, b.dmg = b.dmg, 0
    B.notes_tick(A, b, self)
    B.autostop_tick(cls, A, b.m, self, b.autostop)
    if not A.alive(self) then b.m:stop(self, "death"); b.autostop = {}; return end
    if state and state.changed_target then
      if cls.cfg.locomotion then cls.cfg.locomotion:target_changed(self) end
      b.m.mem.__action_target = state.target
      b.m.mem.__pending_target, b.m.mem.__potential_targets = nil, nil
    end
    if state and not state.target then return end
    if okp then B.wound_pain_tick(A, b, self, wound_pains) end   -- a wound the engine opened asks its pain
    if A.pain_tick then A.pain_tick(self) end      -- the engine's pain holds the body (adapter_product)
    -- Eternal's AI goes active on its first think after the show with its entrance state pushed on the FSM stack
    -- (FUN_1406f1a70 -> FUN_14076cb10 -> FUN_1406f2070): its combat FSM decides nothing while the entrance node
    -- plays. Without this hold the rain's condition ran in the entrance and set its markers 1.3 s before the rain.
    if entrance and A.current_animation and B.same_node(A.current_animation(self), entrance) then
      B.entrance_exit(A, b, self, okw and type(web) == "table" and web.exits or nil)
      return
    end
    b.stepped = true
    B.step(cls, A, b.m, self, dt)
  end

  local window = classes_mod.hit_window(graph) or (ccfg.throw_runtime and 0)
  if window then
    function brain.hit(self, victim, hit)
      local b = brains[self]
      if b and b.id == self:spawn_id() and not b.m.stopped then classes_mod.record_hit(b.m, victim, hit, window) end
    end
  end

  function brain.damage(self, hit)
    local b = brains[self]
    if not b then return end
    if cls.damage then cls.damage(b.m, self, hit) end
    b.dmg = b.dmg + (hit.amount or 0)
    if (hit.amount or 0) > 0 then b.m.mem.__last_damage = A.now() end   -- Eternal's TIMER_LAST_DAMAGE: the strategy chooser
    if hit.attacker then b.attacker = hit.attacker end
  end

  function brain.pain(self, reaction, decl, attacker)
    local b = brains[self]
    if not b or b.m.stopped then return end
    if cls.guard_interrupt then cls.guard_interrupt(b.m, reaction) end
    b.pains[#b.pains + 1] = { reaction = reaction, decl = decl, attacker = attacker }
    for _, from in ipairs({ reaction, "*" }) do
      local blocks = pain_gates[from]
      if blocks then
        local names = {}
        for r in pairs(blocks) do names[#names + 1] = r end
        table.sort(names)
        for _, r in ipairs(names) do A.block_pain(self, r, blocks[r]) end
      end
    end
  end

  function brain.death(self)
    local b = brains[self]
    if b and not b.m.stopped then b.m:stop(self, "death") end
    if b then b.autostop = {} end
    if A.forget then A.forget(self) end
  end

  function brain.remove(self)
    local b = brains[self]
    if b and not b.m.stopped then b.m:stop(self, "removed") end
    if b and cls.release then cls.release(b.m, self) end     -- no think follows: its waves' emitters go now
    if b and A.forget then A.forget(self) end
    brains[self] = nil
  end

  function brain.projectile(self, p, decl, origin, dir)
    local b = brains[self]
    if opts.trace then
      print(string.format("proj %.2f %s origin %s dir %s", A.now(), tostring(decl), tostring(origin ~= nil),
        tostring(dir ~= nil)))
    end
    if not b or b.m.stopped or not origin or not dir then return end
    local def = (p and A.definition and A.definition(p)) or decl or ""
    cls.rocket(b.m, self, p, def, origin, dir)
  end

  function brain.suspend(self, reason)
    local b = brains[self]
    if not b or b.m.stopped then return end
    b.m:leave(self)
    b.m.mem.__action_target, b.m.mem.__pending_target, b.m.mem.__potential_targets = nil, nil, nil
    b.autostop = {}
    cls.interrupt(b.m, self)
    if A.interrupt then A.interrupt(self) end
    if cls.cfg.locomotion then cls.cfg.locomotion:suspend(self, reason) end
  end

  function brain.leave_combat(self)
    brain.suspend(self, "search")
  end

  function brain.frame(self, command, args)
    local b = brains[self]
    if not b or b.m.stopped then return end
    if opts.trace then
      local t = {}; for i, v in ipairs(args or {}) do t[i] = tostring(v) end
      print(string.format("frame %.2f %s %s", A.now(), command, table.concat(t, ":")))
    end
    B.route_frame(cls, A, b.m, self, command, args, b.autostop)
  end

  return brain
end

--- Once, in the first think of the entrance node: the web's way out of the entrance is Eternal's. Eternal's entrance
-- state (idAlertCycle_EntranceAnim, enter FUN_140a148d0) orders the entrance node alone, with no node after it; the web
-- leaves it only for the combat FSM's first order, which comes after the state has finished (Shared_ChildFinished ->
-- ac_default -> behaviors). 2016's own spawn forces the entrance with ForceAndChangeState (VK 0x141703C40, from
-- 0x14052091B) to the relaxed idle, so the web went to rocket_relaxed/idle by itself at the entrance's exit edge, one
-- frame before the brain's first order; that order and the attack forced after it were then the second and third
-- transitions, and the third dropped the entrance leaf at weight 0.9 in one tick (the "idle frame" after the
-- teleport, R-R1 section 1). The destination of the entrance node's first edge in Eternal's web (`exits`, written by
-- the pack: the combat idle) replaces the engine's; a plain change given while the forced node plays waits for the
-- node's exit edge (measured), so the clip plays out as before. exits: the web module's node -> first edge table.
function B.entrance_exit(A, b, self, exits)
  if b.entrance_routed then return end
  b.entrance_routed = true
  local cur = A.current_animation(self)
  local to = exits and cur and exits[cur] or nil
  if not to and exits and cur then
    for node, dest in pairs(exits) do
      if B.same_node(cur, node) or B.same_node(node, cur) then to = dest; break end
    end
  end
  if to and A.animation_state then A.animation_state(self, to) end
  return to
end

--- One think of the demon's machine after its bookkeeping: the components (beams, rockets and waves in flight,
-- the perch), then one FSM update and the fire upkeep. While the engine plays a pain that takes the body the FSM
-- is not updated. Eternal runs the combat FSM as the child of the alert cycle's behaviour state
-- (aifsmmanager/states/alertcycle: state "behaviors", idShared_ExecuteChildFSM, childFSMName "fsm_behaviors"); a
-- pain moves the alert cycle to "ac_pain" (idAlertCycle_Pain, no child FSM; entered by the check FUN_140a12be0),
-- and Eternal's FSM update steps only the child of the current state (FUN_140a3f740). So nothing the brain would
-- order can cut a pain: measured before, the evade after a pain (tep_idle -> p_got_damaged, M15) ordered a stop
-- within 10 ms of every falter and pushback the first ported demon took standing, the engine ended the pain and the evade clip
-- replaced it (R-G5). The pain still enters the history (think, above). Leaving "behaviors" exits its child
-- FSM, and entering it again after the pain (ac_pain -> ac_default -> behaviors) starts the combat FSM at its
-- default state: so the machine is left when the pain takes the body and starts again when it ends, and the first
-- tep_idle after a falter or pushback sees it (PainTaken's 4 s) and starts the evade, whatever state the pain cut.
-- True when the machine was updated.
function B.step(cls, A, m, self, dt)
  cls.tick(m, self, dt)
  -- what the other demons' position queries read of this one (FiringIntentCollisions): its intent and radius
  if A.publish_intent and cls.intent then A.publish_intent(self, cls.intent(m, self)) end
  if A.engine_pain and A.engine_pain(self) then
    if m.root then m:leave(self) end
    if A.fire_tick then A.fire_tick(self) end
    return false
  end
  m:update(self)
  if A.fire_tick then A.fire_tick(self) end
  return true
end

--- The AI's behaviour-key list (fsm.lua Machine:behavior_keys; DOOMEternalx64vk.25216728, R-AR6): when the entityDef's
-- aiEditable.behaviorKeys_allowed or _disabled is set (in the demon's own entityDef keys module, the spec's entity),
-- every key the graph's states and FSMs and the attack graph name (FUN_140a387a0, FUN_140abc100), kept when allowed (an empty allowed list keeps
-- all) and dropped when disabled (FUN_140762a20); otherwise the empty list, which leaves every keyed state and attack
-- valid and HasBehaviorKey false. The aiBehavior's behaviour sets and the game's key override (FUN_1407c6050,
-- FUN_140762c50) change it at run time; no demon the platform ports writes one [not carried].
function B.behavior_keys(graph, attackgraph, entity_module)
  local ok, ed = false, nil
  if entity_module then ok, ed = pcall(require, entity_module) end
  local ae = ok and type(ed) == "table" and ((ed.edit or {}).aiEditable or {}) or {}
  local allowed, disabled = ae.behaviorKeys_allowed or {}, ae.behaviorKeys_disabled or {}
  if #allowed == 0 and #disabled == 0 then return {} end
  local all, seen = {}, {}
  local function add(keys) for _, k in ipairs(keys or {}) do if not seen[k] then seen[k] = true; all[#all + 1] = k end end end
  for _, fname in ipairs(graph.fsm_order or {}) do
    local f = graph.fsms[fname]
    add((f.params or {}).behaviorKeys)
    for _, sname in ipairs(f.state_order or {}) do add(((f.states[sname] or {}).params or {}).behaviorKeys) end
  end
  local function crit(vc) if type(vc) == "table" then add(vc.behaviorKeys) end end
  for _, sg in ipairs(((attackgraph or {}).edit or {}).subGraphs or {}) do
    crit(sg.params.validationCriteria)
    for _, nd in ipairs(sg.params.nodes or {}) do
      crit(nd.params.validationCriteria)
      for _, at in ipairs(nd.params.attackList or {}) do crit(at.validationCriteria) end
    end
  end
  local function in_list(k, l) for _, x in ipairs(l) do if x == k then return true end end return false end
  local out = {}
  for _, k in ipairs(all) do
    if (#allowed == 0 or in_list(k, allowed)) and not in_list(k, disabled) then out[#out + 1] = k end
  end
  return out
end

--- One ae_notify row of the TY5 scheme into the machine (command lower case, args as the runtime
-- splits them). autostop: tag -> time, for laser_autostop.
function B.route_frame(cls, A, m, self, command, args, autostop)
  args = args or {}
  if command == "fsm_interrupt_window" then
    cls.frame_event(m, self, "ae_fSM_SetInterruptWindow", { args[1] or "", args[2] })
  elseif command == "blackboard" then
    local k, v = tostring(args[1] or ""):match("^([^=]+)=(.*)$")
    if k then
      cls.frame_event(m, self, "ae_setBlackboardStringValue", { k, v })
      if k == "painString" then A.pain_string(self, v) end
    end
  elseif command == "blackboard_remove" then
    local k = tostring(args[1] or "")
    cls.frame_event(m, self, "ae_removeBlackboardEntry", { k })
    if k == "painString" then A.pain_string(self, nil) end
  elseif command == "pull_trigger" or command == "equip" then
    -- A draw-and-holster clip can end before the weapon spins up.
    -- The converter aligns this immediate shot with the draw's FK pose.
    if command == "pull_trigger" and cls.hand_shot then cls.hand_shot(m, self, args[1]) end
  elseif command == "end_spline" then
    cls.frame_event(m, self, "ae_endSplineTargetingSequence", { args[1] })
  elseif command == "laser_state" then
    -- laser_state:<name>:<0|1>, a clip's ae_setLaserState row. The name is a laser collection of
    -- the demon's targeting decl or a tag; 2016's own row switches a laser by its tag only and
    -- knows no start delay, so the row comes here: the adapter switches each laser of the name on
    -- the engine's laser targeter, and the class layer's beam damages only while the state is on
    local tag, on = args[1], tonumber(args[2]) == 1
    if tag then
      A.laser_state(self, tag, on)
      cls.frame_event(m, self, "ae_setLaserState", { on, tag })
    end
  elseif command == "laser_autostop" then
    -- Eternal ae_setLaserStateWithAutoStop: the laser on, switched off by the engine when the clip
    -- that set it stops playing (as every WithAutoStop command); the number is not a duration
    -- (combobeam_fire_forward: on at f0.99 with 0.0005, off by its own row at f10.04)
    local tag = args[1]
    if tag and autostop then
      A.laser_state(self, tag, true)
      cls.frame_event(m, self, "ae_setLaserState", { true, tag })
      autostop[tag] = { node = A.current_animation(self) }
    end
  elseif command == "eternal" then
    -- Single-weapon clips routed through script_commands share the same
    -- pending muzzle gate and release cancellation as a state-driven burst.
    if args[1] == "aIPullTrigger" or args[1] == "aIReleaseTrigger" then
      A.trigger(self, args[1] == "aIPullTrigger")
    elseif args[1] == "waveBlastTelegraph" then
      cls.frame_event(m, self, "ae_waveBlastTelegraph", { args[2], args[3], args[4] })
    elseif args[1] == "makeAttackCheck" or args[1] == "clearAttackCheck" then
      -- beside each ae_makeAttackCheck / ae_clearAttackCheck row of a clip: the pending attack check
      cls.frame_event(m, self, "ae_" .. args[1], {})
    elseif args[1] == "setOptionalPainString" or args[1] == "clearOptionalPainString" then
      -- Eternal's clip sets the optional pain string the pain graph picks its clip by (a hanging demon's wall and
      -- ceiling pains): the engine's pain selection is told, as the blackboard's painString is
      local v = args[1] == "setOptionalPainString" and args[2] or nil
      cls.frame_event(m, self, "ae_setBlackboardStringValue", { "painString", v })
      A.pain_string(self, v)
    elseif args[1] then
      -- any other Eternal-only row (ae_setHangoutIndex, ...): the behaviour library's, when it knows the event
      local rest = {}
      for i = 2, #args do rest[#rest + 1] = args[i] end
      cls.frame_event(m, self, "ae_" .. args[1], rest)
    end
  end
  -- blend_window: Eternal's runtime handler does nothing (TY4b section 8)
end

--- Each think: an auto-stopped laser goes off once the clip that switched it on has stopped.
function B.autostop_tick(cls, A, m, self, autostop)
  if not autostop or next(autostop) == nil then return end
  local cur = A.current_animation(self)
  for tag, rec in pairs(autostop) do
    if cur ~= rec.node then
      autostop[tag] = nil
      A.laser_state(self, tag, false)
      cls.frame_event(m, self, "ae_setLaserState", { false, tag })
    end
  end
end

--- The control tables the brain's splines name: { [name] = module }.
function B.tables(attacks, names)
  local out = {}
  if attacks and attacks.table_knots then
    for key, module in pairs(names or {}) do out[key] = attacks.table_knots(require(module)) end
  end
  return out
end

--- difficulty() of the product (0 I'm too young to die .. 4 ultra-nightmare, the 2016 order) as the
-- token table's row (Eternal gameDifficulty_t 0 easy, 1 medium, 2 hard, 3 nightmare, 4 ultra
-- nightmare: the same order); nil when the product gave no whole number.
-- opts.trace: the adapter calls that act on the game, one script-log line each (live sessions).
B.TRACED = { "animation_state", "force_animation", "move_to", "move_to_entity", "stop", "face", "focus",
             "aim_point", "set_enemy", "focus_tag", "trigger", "equip", "recoil", "laser",
             "laser_state", "damage", "explode", "play_effect", "stop_effect", "pain_string", "block_pain",
             "steer_projectile" }
--- Eternal's wound pain (doomforge.eternal.rules.gore.pains): a wound that opens on the living demon raises the pain
--- its gorewounds decl requests, the strongest of the wounds that open together (FUN_140c56c70 keeps the strongest
--- of a tick; FUN_1407327d0 raises the hit's pain to it). The engine opens the wound (e:wounds_open, through
--- A.wound_active); the brain asks the engine for the pain once per opening (A.wound_pain: ai:request_pain, the
--- engine's own pain start, which keeps a stronger pain the demon already plays and a blocked reaction).
function B.wound_pain_tick(A, b, self, pains)
  if type(pains) ~= "table" or not A.wound_active or not A.wound_pain then return end
  b.wounds_seen = b.wounds_seen or {}
  local best, best_wound
  for wound, p in pairs(pains) do
    local open = A.wound_active(self, wound) == true
    if open and not b.wounds_seen[wound] and (not best or (p.rank or 0) > (best.rank or 0)) then best, best_wound = p, wound end
    b.wounds_seen[wound] = open or nil
  end
  if not best then return end
  local ok, why = A.wound_pain(self, best.pain, best.damage, best.joint)
  -- W for a listener (the entity inspector's brain section): the wound, the pain, taken or the engine's reason
  if b.m and b.m.notes then
    b.m:note("W", string.format("%s\t%s\t%s", best_wound, best.pain, ok and "taken" or tostring(why)))
  end
end

--- The brain's notes for a listener (the daemon's entity inspector, section brain; see fsm.lua "notes"). The
-- product says whether anything listens (noting()); while it does, the machine's notes go to note() and the
-- brain adds I, the inputs every attack choice reads, four times a second:
--   I  range range2d angle visible node held trigger timers("name=seconds since;...") tokens("name=holders;...")
-- A release build never listens (noting() answers false) and nothing is built.
B.INPUT_GAP = 0.25
function B.notes_tick(A, b, self)
  local m = b.m
  m:listen(self, physics.noting() and physics.note or nil)
  if not m.notes then return end
  local now = A.now()
  if b.inputs_at and now - b.inputs_at < B.INPUT_GAP then return end
  b.inputs_at = now
  local t = A.enemy and A.enemy(self) or nil
  local function num(f, ...) local ok, v = pcall(f, ...); return ok and type(v) == "number" and string.format("%.1f", v) or "" end
  local function flag(f, ...) local ok, v = pcall(f, ...); if not ok then return "" end return v and "1" or "0" end
  local function text(f, ...) local ok, v = pcall(f, ...); return ok and v ~= nil and tostring(v) or "" end
  local timers, tokens = {}, {}
  for name, tm in pairs(m.timers) do timers[#timers + 1] = name .. "=" .. string.format("%.2f", now - tm.t) end
  table.sort(timers)
  local fsm = require("fsm")
  local seen = {}
  for _, r in ipairs(fsm.tokens.records) do
    if not seen[r.token] then seen[r.token] = true; tokens[#tokens + 1] = r.token .. "=" .. (r.holder == m and "held" or r.holder and "other" or "cooling") end
  end
  physics.note(table.concat({ "I", m.note_name, string.format("%.3f", now),
    t and num(A.distance, self, t) or "", t and num(A.flat_distance, self, t) or "", t and num(A.angle_to, self, t) or "",
    t and flag(A.can_see, self, t) or "", text(A.current_animation, self), text(function() return self:held() end),
    flag(A.trigger_pulled, self), table.concat(timers, ";"), table.concat(tokens, ";") }, "\t"))
end

function B.trace_adapter(A)
  local function show(v)
    if type(v) == "table" then
      if v.x then return string.format("(%.0f %.0f %.0f)", v.x, v.y, v.z or 0) end
      return "{}"
    end
    if type(v) == "number" then return string.format("%.3g", v) end
    if type(v) == "string" then return v end
    return type(v) == "userdata" and "ent" or tostring(v)
  end
  local quiet = { steer_projectile = 0 }
  for _, name in ipairs(B.TRACED) do
    local f = A[name]
    if f then
      A[name] = function(e, ...)
        local n = quiet[name]
        if n == nil or n < 3 then
          if n then quiet[name] = n + 1 end
          local parts = {}
          for i = 1, select("#", ...) do parts[#parts + 1] = show((select(i, ...))) end
          print(string.format("call %.2f %s(%s)", A.now and A.now() or 0, name, table.concat(parts, ", ")))
        end
        return f(e, ...)
      end
    end
  end
end

function B.difficulty()
  local d = math.tointeger(game.difficulty())
  if d == nil then return nil end
  return math.max(0, math.min(4, d))
end

return B
