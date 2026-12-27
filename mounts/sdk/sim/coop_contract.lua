-- Two independent sets of Lua globals, loaded libraries, hooks, timers and entity
-- registries. Only encoded messages and explicit native snapshot fields cross.
return function(cfg,here)
  local wire=dofile(here.."coop_wire.lua")
  local weapons=dofile(here.."coop_weapon.lua")
  local plan={entities={},defs={},rooms={},weapons={},themes={},skins={},keys={},throws={},
              curses={},cvars={},server={method={},field={},hook={}}}
  local report={ok=true,entries=#cfg.entries,brains=0,shots=0,flashes=0,reloads=0,
                snapshots=0,skin_checks=0,hud_frames=0,map_spawns=0,rounds=0}
  local function skin(key,body,hands)
    plan.keys[#plan.keys+1]=key
    plan.skins[key]={id=key,body=body,hands=hands}
  end
  skin("default","default","default")
  skin("bare_hands","default","bare_hands")
  skin("praetor","praetor","praetor")
  local file=assert(io.open(cfg.plan,"rb"))
  for line in file:lines() do
    local r={}
    for value in (line.."\t"):gmatch("(.-)\t") do r[#r+1]=value end
    local kind,name=r[1],r[2]
    if kind=="server" then plan.server[name][r[3]]=true
    elseif kind=="cvar" then plan.cvars[name]=r[3]
    elseif kind=="salt" then plan.salt=name
    elseif kind=="curse_status" then table.insert(plan.curses,name)
    elseif kind=="entity" then
      plan.entities[#plan.entities+1]=name
      plan.defs[name]={class=r[3],serialized=r[4]=="1"}
    elseif kind=="room" then
      plan.rooms[#plan.rooms+1]={name="map-modules/"..name,rows={},bounds=r}
    elseif kind=="placed" then table.insert(plan.rooms[#plan.rooms].rows,r)
    elseif kind=="weapon" then
      plan.weapons[#plan.weapons+1]={name=name,cap=tonumber(r[3]),rate=tonumber(r[4]),
        maximum=tonumber(r[5]),round=r[6],hitscan=r[7],entity=r[8],
        speed=tonumber(r[9]),pellets=tonumber(r[10]),ammo=r[11]}
    elseif kind=="throw" then plan.throws[name]=tonumber(r[3])
    elseif kind=="skin" then skin(name,r[3],r[4])
    elseif kind=="theme" then plan.themes[#plan.themes+1]=name
    elseif kind=="navigation" then
      report.navigation=(report.navigation or 0)+1
      report.max_incoming=math.max(report.max_incoming or 0,tonumber(r[3]))
      report.max_outgoing=math.max(report.max_outgoing or 0,tonumber(r[4]))
    elseif kind=="pose" or kind=="direct" or kind=="locations" then
      report[kind]=(report[kind] or 0)+1
    else error("Unknown plan row "..kind) end
  end
  file:close()
  assert(plan.salt,"Missing co-op inputs")
  report.entities,report.rooms,report.weapons=#plan.entities,#plan.rooms,#plan.weapons

  local function map(w)
    local g=w.env
    local vec=g.Vec3
    local rooms,instances={},{}
    for i,s in ipairs(plan.rooms) do
      local b=s.bounds
      local origin=vec(i*60000,0,100)
      local room={name=s.name,index=i-1,instance_id="room-"..i,generation=1,rotation=0,
        origin=origin,basis={vec(1,0,0),vec(0,1,0),vec(0,0,1)},yaw=0,mirrored=false,
        local_min=vec(tonumber(b[3]),tonumber(b[4]),tonumber(b[5])),
        local_max=vec(tonumber(b[6]),tonumber(b[7]),tonumber(b[8]))}
      local members={}
      instances[i-1]=members
      rooms[i]=room
      for _,r in ipairs(s.rows) do
        local mover=r[4]:find("func/mover",1,true)
        local e=w:new_entity({def=r[4],class=mover and "idMover" or "idEntity",
          pos=origin+vec(tonumber(r[5]),tonumber(r[6]),tonumber(r[7]))})
        e._name,e._clip,e._sync=r[3],r[8]=="1",r[9]=="1"
        members[#members+1]=e
      end
    end
    function g.snapmap.modules(name)
      local result={}
      for _,r in ipairs(rooms) do
        if not name or name==r.name or "map-modules/"..name==r.name then
          local copy={}
          for k,v in pairs(r) do copy[k]=v end
          result[#result+1]=copy
        end
      end
      return result
    end
    function g.snapmap.module_entities(index,f)
      local result={}
      for _,e in ipairs(instances[index] or {}) do
        if (not f.name or f.name==e._name) and (not f.id or f.id==e._id) then result[#result+1]=e end
      end
      return result
    end
    function g.physics.mover_info(e)
      if e._class=="idMover" then
        return {has_clip=e._clip,synchronized=e._sync,no_push=false,moving=false,
                position=e:position(),angles=e:angles()}
      end
    end
    function g.physics.trace_box() return {fraction=1} end
    function g.audio.sound_area() return 0 end
    function g.render.set_environment(name) w.environment=name; return true end
    function g.render.clear_environment() w.environment=nil; return true end
  end

  local function guard(w,name)
    return function()
      -- pcall in a script cannot hide an authority violation from this gate.
      w.violation="client attempted server-only "..name
      error(w.violation,2)
    end
  end
  local function check(w)
    local err=w.errors[1]
    if w.violation then error(w.violation) end
    if err then error(w.env.net.realm().." "..err.event..": "..err.err) end
  end
  local function attach(w,e,spec)
    local policy=plan.defs[e._def]
    local shared=e._class~="idEntityFx" and (not policy or policy.serialized)
    if spec.forced then assert(shared,"incompatible local replica") end
    wire.register(w,e,shared,spec.forced)
    function e:spawn_id() if not self._removed then return self._sid,policy~=nil end end
    function e:is_projectile() return self._class:match("^idProjectile")~=nil end
    if e:is_projectile() then
      function e:set_solid(value) self._solid=value; return true end
      function e:steer(target,speed)
        return self:set_velocity((target-self:position()):normalized()*speed)
      end
      function e:distance(target)
        return ((target.position and target:position() or target)-self:position()):length()
      end
      function e:explode()
        if self._removed then return false end
        w:dispatch("projectile_explode",nil,nil,self,nil)
        return self:remove()
      end
    end
    function e:is_pushable() return self._class=="idMoveable" end
    local function ref(target)
      if shared and type(target)=="table" and target._sid then
        local ok,why=pcall(wire.reference,target)
        if not ok then w.violation=why; error(why) end
      end
    end
    for _,key in ipairs({"bind_to_tag","set_enemy","equip","pursue","aim_at","focus"}) do
      local original=e[key]
      e[key]=function(self,target,...) ref(target); return original(self,target,...) end
    end
    function e:bind(parent) ref(parent); self._parent=parent; return true end
    e.bind_to_joint=e.bind
    local write=e.set
    function e:set(key,value)
      if key:lower():match("spawnid$") or key:lower():match("networkserialize$") or
          key:lower():match("serializedstate$") then
        w.violation="script attempted to change replication identity "..key
        error(w.violation)
      end
      ref(value)
      return write(self,key,value)
    end
    if e._is_player then
      e._slot=spec.slot
      function e:slot() return self._slot end
      function e:move_type() return "normal" end
      function e:skin() return self._skin or "default" end
      function e:set_skin(key)
        local id=plan.skins[key] and key or "mods/"..plan.salt.."/player_skins/"..key:gsub("^player_skins/","")
        if not plan.skins[id] then return false end
        self._skin=id
        return true
      end
      function e:reset_skin() return self:set_skin("default") end
      weapons.player(w,e)
    end
    if w.client then
      for name in pairs(plan.server.method) do e[name]=guard(w,name) end
    end
  end

  local function peer(client,round,fixture)
    -- Load World itself with a different _ENV so the callbacks close over the
    -- correct script state even when dispatch on one peer enqueues a reply.
    local g=setmetatable({package={loaded={}}},{__index=_G})
    g._G=g
    local factory=assert(loadfile(arg[0],"t",g))("world_factory")
    local w=factory.new()
    w.client,w.env,w.serial,w.by_id,w.salt=client,g,1,{},plan.salt
    w.local_slot=client and 1 or 0
    w.t=client and (round==1 and 1 or 85) or 40
    w:install_globals()
    w.register=attach
    w.players={}
    local net=g.net
    function net.is_multiplayer() return true end
    function net.is_client() return client end
    function net.is_host() return not client end
    net.is_admin=net.is_host
    function net.realm() return client and "client" or "server" end
    function net.peer_count() return 2 end
    function net.local_peer() return w.local_slot-1 end
    function net.player_peer(p) return p._slot-1 end
    function net.slot_player(slot) return w.players[slot] end
    local peers={}
    for slot=0,1 do
      w.players[slot]=w:new_entity({def="player",class="idPlayer",is_player=true,slot=slot,
        pos={x=350+slot*300},hp=100-slot*31,max_hp=100})
      peers[slot-1]={_peer=slot-1,index=function() return slot-1 end,slot=function() return slot end,
        player=function() return w.players[slot] end,is_host=function() return slot==0 end}
    end
    function net.peer(id) return peers[id] end
    function net.peers() return {peers[-1],peers[0]} end
    function g.player.local_player() return w.players[w.local_slot] end
    function g.player.all(opts)
      local out={}
      for slot=0,1 do
        local p=w.players[slot]
        if p:exists() and (not opts or (not opts.local_only or slot==w.local_slot)
            and (opts.alive==nil or opts.alive==p:alive())) then table.insert(out,p) end
      end
      return out
    end
    function g.player.skins()
      local out={}
      for _,k in ipairs(plan.keys) do out[#out+1]={id=k} end
      return out
    end
    g.entity.players,g.entity.local_player=g.player.all,g.player.local_player
    wire.connect(w)
    for _,method in ipairs({"send_codex","send_transmission","activate_camera"}) do
      net[method]=function(_,e)
        local ok,why=pcall(wire.reference,e)
        if not ok then w.violation=why; error(why) end
        return true
      end
    end
    map(w)
    weapons.install(w,plan)
    local variables={}
    local write,declare=g.console.set,g.console.variable
    function g.console.variable(key,...)
      variables[key]=true
      return declare(key,...)
    end
    local function cvar(key,value,presentation)
      local realm=plan.cvars[key]
      if realm=="client" or (not presentation and not client and (realm=="server" or variables[key])) then
        return write(key,value)
      end
      w.violation="shared session refused console setting "..tostring(key)
      error(w.violation,2)
    end
    function g.console.set(k,v) return cvar(k,v,false) end
    function g.render.set_cvar(k,v) return cvar(k,v,true) end
    g.render.cvar=g.console.get
    function g.console.run()
      w.violation="shared session refused console command"
      error(w.violation,2)
    end
    if client then
      for name in pairs(plan.server.field) do
        local ns,key=name:match("^([%w_]+)%.([%w_]+)$")
        if ns then
          if not g[ns] then g[ns]={} end
          if type(g[ns])=="table" then g[ns][key]=guard(w,name) end
        end
      end
      -- The product ignores server-hook registrations from a client.
      for name in pairs(plan.server.hook) do
        if g.on[name] then g.on[name]=function() return false end end
      end
    end
    if fixture then return w end
    for _,path in ipairs(cfg.entries) do assert(loadfile(path,"t",g))() end
    w.count=w.serial-1
    w:dispatch("map_start",nil,nil)
    w:dispatch("modules_ready",nil,nil)
    for slot=0,1 do
      local p=w.players[slot]
      w:dispatch("peer_join",nil,nil,net.peer(slot-1))
      w:dispatch("player_spawn",nil,nil,p,{first=true,position=p:position()})
    end
    check(w)
    return w
  end

  local function snapshot(host,client)
    assert(host.count==client.count,"RELIABLE_VERIFY_MAPSPAWNCOUNT: different map spawn counts")
    for _,e in ipairs(host.ents) do
      if e._serialized then
        -- New modded objects carry a complete little-endian header.
        local id=wire.header(string.unpack("<I4",string.pack("<I4",e._sid)))
        local other=client.by_id[id]
        if e._removed then
          if other then other._removed=true end
        else
          if not other or other._removed then
            other=client:new_entity({class=e._class,def=e._def,forced=id})
          end
          assert(other._class==e._class and other._def==e._def,
                 "SPAWNID CONFLICT!! "..e._class.." stomping over "..other._class)
          other._alive,other._hp=e._alive,e._hp
          for _,key in ipairs({"_owner","_parent","_enemy"}) do
            local target=e[key]
            if target and not target._removed then wire.reference(target) end
          end
        end
      end
    end
    for slot=0,1 do
      local source=host.players[slot]
      local key=source:skin()
      for _,w in ipairs({host,client}) do
        local p=w.players[slot]
        p._skin,p._body=key,plan.skins[key].body
        p._hands=slot==w.local_slot and plan.skins[key].hands or nil
        if w.client then
          p._weapon,p._clip,p._cap,p._reserve=source._weapon,source._clip,source._cap,source._reserve
          p._ammo,p._mode,p._shots=source._ammo,source._mode,source._shots
        end
      end
    end
    report.snapshots=report.snapshots+1
  end

  -- Isolate SDK traffic from each pack's own map logic and timers.
  weapons.probe(peer(false,1,true),peer(true,1,true),wire,report)
  local function pair(round)
    local h,c=peer(false,round),peer(true,round)
    local function exchange()
      snapshot(h,c)
      wire.flush(h,c)
      wire.flush(c,h)
      check(h); check(c)
    end
    local function step(dt,actor)
      for _,w in ipairs({h,c}) do
        w:dispatch("pre_tick",nil,nil,dt,w.t)
        w:step(dt,actor and {w.by_id[actor._sid]} or {})
        w:dispatch("tick",nil,nil,dt,w.t)
        check(w)
      end
      exchange()
    end
    exchange()
    for _,w in ipairs({h,c}) do
      for i=0,1 do w:dispatch("player_join",nil,nil,w.players[i]) end
    end
    for i,key in ipairs(plan.keys) do
      local next_key=plan.keys[i%#plan.keys+1]
      assert(h.players[0]:set_skin(key) and h.players[1]:set_skin(next_key))
      exchange()
      for _,w in ipairs({h,c}) do
        for slot=0,1 do
          local p=w.players[slot]
          local spec=plan.skins[slot==0 and key or next_key]
          assert(p._body==spec.body and p._hands==(w.local_slot==slot and spec.hands or nil),
            "wrong body or non-local hands")
          report.skin_checks=report.skin_checks+1
        end
      end
    end
    local p=h.players[1]
    p._alive,p._hp=false,0
    step(.05)
    p._alive,p._hp=true,100
    h:dispatch("player_spawn",nil,nil,p,{first=false,position=p:position()})
    exchange()
    -- Forget the receiving cache, as on a new join. Replay durable state,
    -- never transient RPCs. Different clocks check relative presentation time.
    local function rejoin()
      local joining=peer(true,round)
      snapshot(h,joining)
      for _,frame in pairs(h.vars) do wire.read(joining,frame,-1) end
      for _,e in ipairs(h.ents) do
        if not e._removed then for _,frame in pairs(e._var_frames or {}) do wire.read(joining,frame,-1) end end
      end
      check(joining)
      return joining
    end
    if round==1 then
      c=rejoin()
      for name in pairs(h.vars) do assert(c.env.net.var(name)~=nil,"late join missing "..name) end
      assert(c.players[1]._skin==p:skin(),"late join missing skin")
    end
    if round==1 then
      for name in pairs(h.brains) do
        if not plan.defs[name] then
          plan.entities[#plan.entities+1]=name
          plan.defs[name]={class="idAI2",serialized=true}
        end
      end
      if #plan.curses>0 then
        dofile(here.."coop_status.lua")(h,c,plan,report,step,rejoin,check)
      end
      for _,name in ipairs(plan.entities) do
        local kind=plan.defs[name].class
        local e=h:new_entity({class=kind,def=name})
        if h.brains[name] then
          local target=h.players[report.brains%2]
          e._relations={{entity=target,respect="peer",emotion="hate",awareness="confirmed",distance=350}}
          e:set_enemy(target)
          report.brains=report.brains+1
        end
        h:call("spawn",e)
        exchange()
        if h.brains[name] then
          for _=1,30 do step(.05,e) end
          h:call("damage",e,{amount=80,attacker=p,inflictor=p})
          h:call("pain",e,"PAIN_STAGGER_VULNERABLE",80,p)
          h:dispatch("sync_start",nil,nil,p,e)
          h:dispatch("sync_end",nil,nil,p,e)
          e._alive=false
          h:call("death",e)
          step(.05)
        end
        h:call("remove",e)
        e:remove()
        check(h)
      end
    end
    step(.05)
    weapons.exercise(h,c,plan,report,step)
    for _,w in ipairs({h,c}) do
      w:dispatch("modules_end",nil,nil)
      w:dispatch("map_end",nil,nil)
      check(w)
      report.messages=(report.messages or 0)+w.sent
      report.max_packets=math.max(report.max_packets or 0,w.peak_packets)
      report.packets=(report.packets or 0)+w.packets
      report.batches=(report.batches or 0)+w.batches
      report.max_unacked=math.max(report.max_unacked or 0,w.peak)
    end
    if round>1 then assert(h.count==report.map_spawns,"non-deterministic round spawn count") end
    report.map_spawns,report.rounds=h.count,round
  end
  pair(1)
  pair(2)
  return report
end
