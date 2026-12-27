-- Exercise callbacks registered by each real entry point, including a second
-- instance with no placement. Errors identify the first broken transition.
return function(W, sdk, def, spec, checks)
  local sm, status, combat = require("enemy_snapmap"), require("enemy_status"), require("combat")
  local function check(name, ok)
    assert(ok, def .. ": " .. name)
    checks[#checks+1] = name
  end
  local function actor(class, team, x)
    return W:new_entity({class=class, is_player=class=="idPlayer", team=team, pos={x=x,y=0,z=0}})
  end
  local function row(x, d)
    return {entity=x, respect="peer", emotion="hate", awareness="confirmed", distance=d}
  end
  local p, q = actor("idPlayer","TEAM_ONE",500), actor("idPlayer","TEAM_ONE",750)
  local bot = actor("idAI2","TEAM_THREE",100)
  local holo = actor("idHologram","TEAM_FOUR",50)
  local function spawn(placed)
    local e = W:new_entity({def=def, hp=1500, max_hp=1500})
    local node = actor(placed and "idPlaceableSnapAIEncounter" or "idSnapMapGameEntity_Encounter","TEAM_NONE",0)
    local prefix = placed and "encounterMods." or "encounterAIModifiers."
    if placed then node:set("entity",e) else node:set("spawnedAI",{e}) end
    node._props = {style="fast", enabled=false}
    node:set("spawnBehavior", "SNAP_AI_SPAWN_BEHAVIOR_DEFEND")
    node:set(prefix .. "healthMod",1.5)
    node:set(prefix .. "damageMod",2)
    node:set("onlyDieFromGK",true)
    node:set("staggerEnabled",false)
    e._relations = {row(p,500),row(q,750)}
    e._direct, e._global, e._forced, e._fraction, e._stagger = 0.75, 2, true, 0.35, false
    W:dispatch("entity_created",nil,nil,node)
    W:call("spawn",e)
    local record = sm.of(e)
    check(placed and "placed" or "conductor", sdk.state(e) and record.behavior=="defend"
      and record.health_mod==1.5 and record.max_health==1500 and record.damage_mod==2
      and record.glory_kill_only and record.stagger==false and record.stagger_at==0.35
      and ((placed and record.placeable==node and record.props.style=="fast" and record.props.enabled==false)
        or (not placed and not record.placeable)))
    return e,node
  end
  local e, node = spawn(true)
  local state = sdk.state(e)
  local kind = state.fighter and spec.archetype and spec.archetype.kind
  local fixed = kind == "stationary"
  local function think() W:call("think",e,0.05) end
  local function frame()
    W:call("frame_event",e,"blackboard",{})
    for _,name in ipairs(spec.frame_events or {}) do W:call("frame_event",e,name,{}) end
  end
  local function count() return #W.moves+#W.projectiles+#W.anim_changes+(e._frames or 0)+(e._turns or 0) end
  local function held(name)
    local before = count()
    if not name:find("order frame") then think() end
    frame()
    if not name:find("order frame") then think() end
    check(name, sdk.suspended(e) and count()==before)
  end
  local function recover(name)
    think()
    check(name, not sdk.suspended(e))
  end
  e._hidden = true
  held("hide")
  e._hidden = false
  recover("show")
  e:set("aiVolatile.isTeleportingIn",1)
  held("entrance")
  e:set("aiVolatile.isTeleportingIn",2)
  recover("visible")
  check("coop",state.target==p)
  -- Drive the bound helper through the registered frame channel, including
  -- the real SDK ownership and recursive retirement path. This only tests
  -- handling the cue. Whether the graph reaches it is a separate property.
  local cls = spec.classes
  local cfg = cls and cls.cfg
  if spec.helper and cfg and cfg.sound_hooks and cfg.sound_hooks.explode and cls.combat_frame then
    local explosive = spawn(false)
    explosive:set_enemy(p)
    W:call("think",explosive,0.05)
    W:call("frame_event",explosive,"eternal",{"detonateSelf"})
    check("detonation reaches the host once",explosive._detonations==1)
    W:call("remove",explosive)
  end
  if cfg and cfg.summon and cls.combat_frame then
    local owner = spawn(false)
    owner._tags[cfg.summon.tag] = owner:position()
    owner:set_enemy(p)
    W:call("think",owner,0.05)
    local brain = spec.brains[owner]
    local ctx = {m=brain.m,e=owner,A=spec.A}
    local snippets = cls.actions.snippets
    if cfg.shields then
      owner:set_yaw(0)
      for name,shield in pairs(cfg.shields) do
        owner._tags[shield.tag] = physics.vec3(90,0,80)
        snippets.idAISnippet_Shared_EnableShield(ctx,{shieldName=name})
        local hit = {attacker=p,dir=physics.vec3(-1,0,0),amount=10}
        check("shield intercept "..name,not owner:damage_hit(hit))
        check("shield clock "..name,cls.conditions.idAICondition_Shared_ShieldDamaged(ctx,{shieldName=name}))
        hit.dir=physics.vec3(1,0,0)
        check("rear damage "..name,owner:damage_hit(hit))
        if shield.attachment then
          W:call("frame_event",owner,"eternal",{"showShieldAttachment","1",name})
          local prop = brain.m.mem.__shield.prop
          check("shield model attached",prop and prop.entity._parent==owner)
          W:call("frame_event",owner,"eternal",{"hideShieldAttachment",name})
          check("shield model removed",prop.entity._removed)
        end
        W:call("frame_event",owner,"eternal",{"featureCategory","DEFLECT","SUPPRESS","counter"})
        hit.dir=physics.vec3(-1,0,0)
        check("counter damage "..name,owner:damage_hit(hit))
        local decl,bucket=next(cfg.counters)
        if decl then
          local n=#W.pain_requests
          W:call("damage",owner,{damage=decl,attacker=p,amount=bucket.totalDamageNeeded})
          check("counter reaction "..name,#W.pain_requests==n+1 and W.pain_requests[n+1].kind==bucket.bucketType)
        end
        W:call("frame_event",owner,"eternal",{"featureCategory","DEFLECT","UNSUPPRESS","counter"})
        snippets.idAISnippet_Shared_DisableShield(ctx,{shieldName=name})
      end
    end
    for decl in pairs(cfg.projectiles or {}) do
      local n=#W.projectiles
      W:call("frame_event",owner,"eternal",{"throwProjectile",cfg.summon.tag,decl})
      check("aimed throw",#W.projectiles==n+1 and W.projectiles[n+1].decl==decl)
    end
    W:call("frame_event",owner,"eternal",{"spawnSomething"})
    local child = owner._child
    check("summon registered",child and sdk.state(child) and child:definition()==cfg.summon.definition)
    check("summon owner",#sdk.helper_ids(owner)==1 and sdk.helper_ids(owner)[1]==child:spawn_id())
    check("summon team and target",child:team()==owner:team() and child:enemy()==p)
    W:call("frame_event",owner,"eternal",{"spawnSomething"})
    check("one live summon",child==owner._child and #sdk.helper_ids(owner)==1)
    -- Death arrives before native corpse removal. An old generation's
    -- later removal must leave a newly summoned actor alone.
    local dead = child
    dead._alive = false
    W:call("death",dead,{attacker=p,amount=150})
    check("dead summon unregistered",not sdk.state(dead) and #sdk.helper_ids(owner)==0)
    W:call("frame_event",owner,"eternal",{"spawnSomething"})
    child = owner._child
    check("new summon after death",child~=dead and child:alive() and child:enemy()==p)
    dead:remove()
    check("old corpse cleanup isolates replacement",sdk.helper_ids(owner)[1]==child:spawn_id())
    owner._alive = false
    W:call("death",owner)
    check("summon death timeout armed",not child._removed and #sdk.helper_ids(owner)==0)
    W:step(0.99,{})
    check("summon retained before timeout",not child._removed)
    local before_timeout = #W.sound_calls
    W:step(0.02,{})
    check("summon retired",child._removed and #sdk.helper_ids(owner)==0)
    check("summon despawn cue",#W.sound_calls==before_timeout+1)
    W:call("remove",owner)
    local reset = spawn(false)
    reset._tags[cfg.summon.tag] = reset:position()
    reset:set_enemy(p)
    W:call("think",reset,0.05)
    W:call("frame_event",reset,"eternal",{"spawnSomething"})
    local helper = reset._child
    local before_reset = #W.sound_calls
    W:call("remove",reset)
    check("summon removed immediately on reset",helper and helper._removed and #sdk.helper_ids(reset)==0)
    check("silent reset",#W.sound_calls==before_reset)
  end
  q:set_position(physics.vec3(100,0,0))
  e._relations = {row(q,100),row(p,500)}
  think()
  check("switch",state.target==q)
  e._relations = {row(holo,50)}
  think()
  check("hologram",state.target==holo)
  holo:set_team(e:team())
  e._relations[2]=row(bot,100)
  think()
  check("hostile AI",state.target==bot)
  bot:set_team(e:team())
  e._relations[3]=row(p,500)
  think()
  check("team change",state.target==p)
  local A = spec.adapter or sm.default_adapter()
  if fixed then
    e:place({x=0,y=0,z=.875})
    local writes = e._position_writes
    for _=1,20 do think() end
    check("defend anchor",e:position().z==.875 and e._position_writes==writes and not e._move_goal)
  elseif kind == "flight" then
    local goal = require("enemy_locomotion").flight_goal(A,e,physics.vec3(600,0,800))
    check("defend altitude",sm.of(e).flies and goal and math.abs(goal.z-409.6)<0.01)
    A.move_to(e,goal)
    check("defend flight",e._move_goal and math.abs(e._move_goal:length()-512)<0.01)
  else
    A.move_to(e,physics.vec3(1024,0,0))
    check("defend",e._move_goal and math.abs(e._move_goal.x-512)<0.01)
    -- A body without a matching turn clip must still return to the leash.
    local face = e.face
    e.face = function() return false end
    e:set_yaw(0)
    for _,x in ipairs({200,400,520}) do
      e:set_position(physics.vec3(x,0,0))
      sm.observe_position(e,e:position())
    end
    think()
    check("defend root motion",math.abs(e:position().x-512)<0.01 and not sdk.suspended(e))
    e:set_position(physics.vec3(520,0,0))
    W.los_blocked = true
    for _=1,25 do think() end
    W.los_blocked = false
    check("defend failed turn",e._move_goal and math.abs(e._move_goal.x-384)<0.01)
    e.face = face
    for _,x in ipairs({400,200,0}) do
      e:set_position(physics.vec3(x,0,0))
      sm.observe_position(e,e:position())
    end
    e:set_yaw(0)
    recover("defend reentry")
  end
  for _, role in ipairs({"default","hunt","ambush"}) do
    node:set("spawnBehavior","SNAP_AI_SPAWN_BEHAVIOR_"..role:upper())
    check(role,sm.of(e).behavior==role)
  end
  e._path = true
  held("native path")
  e._path = false
  recover("path finish")
  for _,order in ipairs({{kind="entity",target=q},{kind="position",pos=physics.vec3(900,0,0)}}) do
    e._order = order
    think()
    local goal = sm.order_goal(A,e)
    if fixed then
      check(order.kind.." order stays fixed",goal and not e._move_goal and e:position().x==sm.of(e).home.x)
    else
      check(order.kind.." order",goal and goal.x==(order.pos or q:position()).x
        and (spec.manual_orders or (e._move_goal and goal.x==e._move_goal.x and sdk.suspended(e))))
      if not spec.manual_orders then held("order frame gate "..order.kind) end
    end
    e:set_position(physics.vec3(e:position().x+320,0,0))
    think()
    check("teleport "..order.kind, not sm.order_goal(A,e) and sm.of(e).home.x==e:position().x)
  end
  check("damage factor",sdk.scale_damage(e,8)==12)
  e._global, e._max_hp, e._stagger, e._forced = 3,2000,true,false
  local hp = p:health()
  combat.damage_hit(p,{amount=8, attacker=e})
  check("apply buff",hp-p:health()==18 and sdk.scale_damage(e,8)==18 and sm.of(e).max_health==2000)
  e._global = 0
  check("zero damage",sdk.scale_damage(e,8)==0)
  check("terminal",status.policy(e,p).stagger_enabled and not status.policy(e,bot).nonlethal
    and status.policy(e,bot).terminal_attacker and status.policy(e,nil).terminal_attacker)
  local pain = "actorVolatile.pain.painParms.mNextPainReaction"
  W:call("pain",e,"PAIN_TWITCH",1,p)
  check("twitch",not sdk.suspended(e))
  for _,r in ipairs({"PAIN_FALTER","PAIN_STUN_LOOP","PAIN_STAGGER_VULNERABLE"}) do
    e:set(pain,r)
    W:call("pain",e,r,1,p)
    held(r)
    e:set(pain,nil)
    W.t = W.t+1
    recover("resume "..r)
  end
  for _,name in ipairs({"damage/zion/firearm/sp/bfg_charge_sphere_arc","damage/player/mp/power/bfg_tendril",
                         "damage/player/coop/loadout/bfg_mp_base_tendril"}) do
    check(name,combat.is_bfg_tendril({damage=name}))
    W:call("damage",e,{damage=name,amount=1,attacker=p})
  end
  check("tendril enters EMP", e._stun and sdk.suspended(e))
  W.t = W.t+0.4
  think()
  check("tendril exits EMP",not e._stun)
  for _,kind in ipairs({"bfg_tendril","freeze","electricity","daze","stun"}) do
    status.apply(e,kind,0.25,W.t)
    held(kind)
    W.t = W.t+0.3
    recover("resume "..kind)
  end
  local sync = actor("idSyncEntity","TEAM_NONE",0)
  W:dispatch("sync_start",nil,nil,p,e,sync)
  held("sync")
  p:set("inInteractionView",true)
  W:dispatch("sync_end",nil,nil,p,e,false,false,sync)
  held("view lock")
  p:set("inInteractionView",false)
  recover("sync released")
  e._relations = {}
  think()
  if fixed then
    check("fixed lost target",not state.target and not e._search and not e._move_goal)
  else
    check("lost target", not state.target and ((spec.think and not spec.native_search) or e._search))
  end
  local function teardown(actor, event)
    local a,b,c = W:new_entity(),W:new_entity(),W:new_entity()
    assert(sdk.own(actor,a) and sdk.own(a,b) and sdk.own(actor,c))
    c._sync_partner = p
    W:call(event,actor,{})
    check(event,not sdk.state(actor) and not a:exists() and not b:exists() and c:exists())
    c._sync_partner = nil
    W:dispatch("tick",nil,nil,0.05)
    check(event.." deferred",not c:exists())
  end
  teardown(e,"death")
  W:call("remove",e)
  local other = spawn(false)
  other._id = other._id+10000
  check("stale generation",not sdk.state(other))
  other._id = other._id-10000
  teardown(other,"remove")
end
