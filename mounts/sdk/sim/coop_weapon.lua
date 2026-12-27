-- Native calls supply the per-player input, magazine, hands and HUD samples.
-- The installed Lua owns command translation, effects, publication and paint.
local M={}
-- The host compares before debiting. Equality is invalid at the negative
-- ammo boundary, while equality is ready at a throwable's cooldown boundary.
-- See caliban-beta8-fixes, R-002 (fire, equip, PlayerThrow).
function M.check_fire(loaded,maximum,scale,finite)
  if finite then
    assert(loaded>-math.max(1,math.floor(maximum*scale)),"ammo cheat reaction")
  end
end
function M.check_throw(now_ms,ready_ms)
  assert(now_ms>=ready_ms,"throw before server cooldown")
end

-- weapon_sync.h: authenticate the sender and generation separately, compare
-- the item and both counts, then let the host rule decide the transfer.
function M.transfer(host,before,owner,sender)
  assert(owner==sender and host._sid==before._sid,"wrong magazine owner")
  assert(host._weapon==before._weapon and host._ammo==before._ammo and host._mode==before._mode
         and host._reserve==before._reserve and host._clip==before._clip,"stale reload preconditions")
  if host._clip<0 or host._clip>=host._cap or host._reserve<=0 then return 0 end
  return math.min(host._rate<0 and host._cap or host._rate,host._cap-host._clip,host._reserve)
end

function M.result(before,n,current,clip,reserve)
  assert(current._reserve==before._reserve-n,"stale reserve")
  local spent=before._clip+n-current._clip
  assert(spent>=0 and clip>=0 and reserve>=0 and clip<=before._cap,"invalid reload result")
  return math.max(0,clip-spent),reserve
end

function M.player(w,p)
  local function check_local()
    if p._slot~=w.local_slot then
      w.violation="remote first-person or HUD write"
      error(w.violation)
    end
  end
  local function view()
    if w.painting then check_local() end
  end
  function p:active_weapon() view(); return self._weapon end
  function p:weapon_ammo() view(); return self._clip end
  function p:weapon_magazine() view(); return self._clip,self._cap,self._reserve end
  function p:weapon_state()
    view()
    return {weapon=self._weapon,charge=0,heat=0,zoomed=false,zoom_fraction=0,spin_dps=0,spin_degs=0,
            shot_count=self._shots or 0,fire_mode=self._mode or 0}
  end
  function p:hands_state() return {weapon=self._weapon,node="idle",state="idle"} end
  function p:hands_play_action(name) self._action=name; return true end
  function p:weapon_muzzle_pos() return self:eye_position() end
  function p:weapon_set_submesh(mesh,visible)
    check_local()
    self._visible[mesh]=visible
    return true
  end
  function p:weapon_set_render_parm() check_local(); return true end
  function p:set_fp_hands(key) check_local(); self._hands=key; return true end
  function p:fp_hands() check_local(); return self._hands end
  function p:weapon_prop() return nil end
  function p:retime_weapon_zoom() return true end
  function p:weapon_spin_impulse() return true end
  function p:has_weapon(name) return self._weapon==name end
  function p:swap_weapon_variant(name) self._weapon=name; return true end
  function p:item() return {owner=function() return self end} end
  function p:set_weapon_ammo(n)
    assert(n>=0,"negative equip count")
    self._clip=n
    return true
  end
  function p:set_view_kick() return true end
  function p:is_crouching() return false end
  function p:is_pushable() return false end
  p._visible={}
end

function M.install(w,plan)
  local g=w.env
  g.hud.quad=g.hud.rect
  g.hud.salt=w.salt
  function g.ui.hud_state()
    local p=g.player.local_player()
    return {frame=w.frame,time_ms=math.floor(w.t*1000),
      active_hud={theme=w.theme or "default",theme_salt=w.salt,crosshair="default"},
      vitals={health=p._hp,alive=p._alive,armor=12+p._slot,stamina=1,keys={},hit_confirm=w.hit},
      stock_weapon={decl=p._weapon,count=p._clip or 0,max=p._cap or 0,slots={},wheel={wedges={}}},
      match={},objectives={},pois={},comms={}}
  end
  -- Observe presentation declarations at the public SDK entry point.
  local kit=g.require("hud")
  local publish=kit.publish_weapon
  w.publishers={}
  function kit.publish_weapon(entries,spec)
    w.publishers[#w.publishers+1]=entries
    return publish(entries,spec)
  end
end

local function cards(w)
  local p=w.env.player.local_player()
  for _,rows in ipairs(w.publishers) do
    if type(rows)=="table" and type(rows[p._weapon])=="table" and rows[p._weapon].cards then
      return rows[p._weapon].cards
    end
  end
  return {}
end

local function paint(w,report)
  local h=w.env.hud
  h.layers={}
  w.painting=true
  w:dispatch("hud_collect",nil,nil,w.salt,function(row)
    if row.weapon then
      local p=w.env.player.local_player()
      assert(row.weapon.weapon==p._weapon,"remote weapon in local HUD")
      if row.weapon.mode=="magazine" then
        assert(row.weapon.clip==p._clip and row.weapon.reserve==p._reserve,
               ("wrong local magazine %s at %.3f: %d/%d expected %d/%d"):format(
                p._weapon,w.t,row.weapon.clip,row.weapon.reserve,p._clip,p._reserve))
        report.magazines=(report.magazines or 0)+1
      end
    end
    row.salt=w.salt
    table.insert(h.layers,row)
  end)
  w:dispatch("hud_paint",nil,nil,h)
  w.painting=false
  report.hud_frames=report.hud_frames+1
end

function M.probe(host,client,wire,report)
  local gun="weapon/player/probe"
  for _,w in ipairs({host,client}) do
    local kit=w.env.require("hud")
    for slot=0,1 do
      local p=w.players[slot]
      p._weapon,p._clip,p._cap,p._reserve=gun,4-slot,8,90-slot
    end
    w.theme,w.lines,w.draws="probe",0,0
    w.env.hud.line=function() w.lines=w.lines+1 end
    w.env.ui.set_native_weapon_hud=function(spec)
      w.visor=spec
      return true
    end
    kit.register_theme(w.theme,{slots={crosshair=function() end,weapon=function(_,s)
      local p=w.env.player.local_player()
      assert(s.weapon.clip==p._clip and s.weapon.reserve==p._reserve,"stale peer HUD")
      w.draws=w.draws+1
    end}})
    kit.publish_weapon({[gun]={}},{channel="probe",cursor=function() end,state=function(p)
      assert(not w.client,"client invoked simulation state")
      return {mode="magazine",clip=p._clip,clip_size=p._cap,reserve=p._reserve}
    end})
  end
  local function tick()
    host.t=host.t+.016
    host:dispatch("tick",nil,nil,.016,host.t)
  end
  tick()
  assert(#host.queue==1,"missing initial peer state")
  wire.flush(host,client)
  for i=1,180 do tick() end
  assert(#host.queue==0,"unchanged weapon sent idle messages")
  report.idle_packets=#host.queue
  for i=1,3 do
    for _,w in ipairs({host,client}) do
      for slot=0,1 do w.players[slot]._clip=w.players[slot]._clip-1 end
      -- Paint before the authoritative message arrives, including zero.
      w.hit={active=true,alpha=.8,critical=i==2}
      paint(w,report)
      assert(w.draws==i and w.lines==4*i,"theme or hit confirmation missing")
      local p=w.env.player.local_player()
      w.theme,w.hit,w.visor="default",nil,nil
      paint(w,report)
      assert(w.visor and w.visor.primary_text==tostring(p._clip) and
             w.visor.title:find("/ "..p._reserve.."  ",1,true)==1,"wrong native visor magazine")
      assert(w.lines==4*i,"stale hit confirmation")
      report.native_visor=(report.native_visor or 0)+1
      w.theme="probe"
    end
    tick()
    assert(#host.queue==1,"missing shot edge")
    wire.flush(host,client)
  end
  report.hit_markers=host.draws+client.draws
  local received=0
  client.env.net.on("burst",function(_,n) received=received+1; assert(n==received) end)
  for i=1,256 do assert(host.env.net.send("remote","burst",i)) end
  wire.flush(host,client)
  assert(received==256 and host.batches>0 and host.peak_packets<=15,"invalid reliable burst")
  report.burst_packets,report.burst_peak=host.packets-4,host.peak_packets
end

local function input(w,slot,buttons,released)
  local cmd=w.env.usercmd({buttons=buttons,pressed_buttons=buttons,released_buttons=released or 0,
                          forward=0,right=0,inhibited=false})
  w:dispatch("before_player_input",nil,nil,w.players[slot],cmd)
  return cmd.buttons
end

-- Sample one live projectile per trigger for multi-pellet weapons. This
-- exercises the launch hook, the owner pointer and removal across a snapshot.
local function launch(host,p,report)
  local spec=p._spec
  if not spec.round then return end
  local pos,dir=p:weapon_muzzle_pos(),p:axis().forward
  if spec.hitscan=="true" then
    host:dispatch("hitscan_shot",nil,nil,p,p._weapon,spec.round,
                  {origin=pos,direction=dir,range=2048,scale=1,spread=0,count=spec.pellets or 1})
    report.hitscans=(report.hitscans or 0)+1
  elseif spec.hitscan=="false" then
    local q=p:launch(spec.entity~="" and spec.entity or spec.round,pos,dir*(spec.speed or 100))
    host:dispatch("weapon_projectile",nil,nil,p,q,spec.round)
    report.launches=(report.launches or 0)+1
    return q
  end
end

function M.exercise(host,client,plan,report,step)
  for name,delay in pairs(plan.throws) do
    local now_ms=math.floor(host.t*1000)
    M.check_throw(now_ms,0)
    local next_time=now_ms+delay
    if delay>0 then assert(not pcall(M.check_throw,next_time-1,next_time)) end
    M.check_throw(next_time,next_time)
    host:dispatch("player_equipment",nil,nil,host.players[1],name,"use")
    report.cooldowns=(report.cooldowns or 0)+1
  end
  local function frame(dt)
    step(dt)
    paint(host,report)
    paint(client,report)
  end
  for _,theme in ipairs(plan.themes) do
    for _,w in ipairs({host,client}) do
      w.theme=theme
      w:dispatch("hud_event",nil,nil,{kind="damage_taken",time_ms=w.t*1000,hp_loss=w.local_slot+1})
    end
    frame(.04)
  end
  frame(.04)
  for i,record in ipairs(plan.weapons) do
    -- First round: different weapons. Second: same weapon, distinct counts.
    local second=report.rounds==0 and plan.weapons[i%#plan.weapons+1] or record
    for slot=0,1 do
      local p=host.players[slot]
      local spec=slot==0 and record or second
      if p._weapon then host:dispatch("before_weapon_holster",nil,nil,p,p._weapon,spec.name) end
      p._weapon,p._spec=spec.name,spec
      p._ammo,p._mode=spec.ammo or spec.name,0
      p._cap=spec.cap>0 and spec.cap or 8
      p._maximum=spec.maximum and spec.maximum>0 and spec.maximum or p._cap
      p._clip,p._reserve=p._cap,math.max(1,p._maximum-slot)
      p._rate=spec.cap>0 and ((not spec.rate or spec.rate<0) and p._cap or spec.rate) or 0
      host:dispatch("weapon_deploy",nil,nil,p,p._weapon)
    end
    frame(.03)
    for _,w in ipairs({host,client}) do
      local p=w.env.player.local_player()
      for key,seconds in pairs(cards(w)) do
        if seconds>0 then assert(not p._visible[key],"muzzle visible on equip "..p._weapon) end
      end
    end
    input(host,0,1)
    input(host,1,input(client,1,1))
    -- Let the last HUD sample age beyond the gauge coalescing interval.
    frame(.105)
    input(host,0,0,1)
    input(host,1,input(client,1,0,1),1)
    local live={}
    for slot=0,1 do
      local p=host.players[slot]
      M.check_fire(p._clip,p._maximum,1,true)
      local veto=host:dispatch("weapon_fire",nil,nil,p,p._weapon,{mode=0})
      if veto~=false then
        assert(p._clip>0,"empty clip debit")
        p._clip=p._clip-1
        p._shots=(p._shots or 0)+1
        report.shots=report.shots+1
        live[slot]=launch(host,p,report)
      end
      p._fired=veto~=false
    end
    frame(.015)
    for slot=0,1 do
      local q=live[slot]
      if q and q:exists() then q:explode() end
    end
    local delay=.25
    for _,w in ipairs({host,client}) do
      local p=w.env.player.local_player()
      for key,seconds in pairs(cards(w)) do
        if seconds>0 and host.players[w.local_slot]._fired then
          assert(p._visible[key],"muzzle missing on shot "..p._weapon.." "..key)
          report.flashes=report.flashes+1
          delay=math.max(delay,seconds+.05)
        end
      end
    end
    for _,w in ipairs({host,client}) do
      local p=w.env.player.local_player()
      for _,entries in ipairs(w.publishers) do
        local recipe=type(entries)=="table" and entries[p._weapon]
        if type(recipe)=="table" and recipe.digits then
          for k=0,19 do p._visible["surface_"..(recipe.digits+k)]=true end
          paint(w,report)
          for k=0,19 do
            local digit=k<10 and math.floor(p._clip/10)%10 or p._clip%10
            assert(p._visible["surface_"..(recipe.digits+k)]==(k%10==digit),"stale viewmodel digit")
          end
          report.digit_masks=(report.digit_masks or 0)+1
        end
      end
    end
    frame(delay)
    for _,w in ipairs({host,client}) do
      local p=w.env.player.local_player()
      for key,seconds in pairs(cards(w)) do
        if seconds>0 then assert(not p._visible[key],"stuck muzzle "..p._weapon.." "..key) end
      end
    end
    local proposal=input(client,1,128)
    input(host,0,128)
    input(host,1,proposal)
    for slot=0,1 do
      local p=host.players[slot]
      if p._clip<p._cap and p._rate>0 and (slot==0 or proposal&128~=0) then
        local source=slot==1 and client or host
        local before=source.players[slot]
        local n=M.transfer(p,before,host.env.net.player_peer(p),source.env.net.local_peer())
        local total=p._reserve+p._clip
        p._clip,p._reserve=p._clip+n,p._reserve-n
        assert(p._clip+p._reserve==total and p._clip<=p._cap and p._reserve>=0,"invalid reload credit")
        if slot==1 then
          local prediction={_clip=before._clip+n,_reserve=before._reserve-n}
          local clip,reserve=M.result(before,n,prediction,p._clip,p._reserve)
          assert(clip==p._clip and reserve==p._reserve,"divergent reload")
        end
        host:dispatch("weapon_reload",nil,nil,p,p._weapon,0,"complete")
        report.reloads=report.reloads+1
      end
    end
    frame(.11)
  end
end
return M
