-- Exercise the installed World SDK. Only the native primitives are doubles.
return function(World,cfg,vec)
  local W = World.new()
  W:install_globals()
  local placements,by_index,registrations = {},{},{}
  local axes = {{1,0,0,1},{0,1,-1,0},{-1,0,0,-1},{0,-1,1,0},
                {-1,0,0,1},{0,1,1,0},{1,0,0,-1},{0,-1,-1,0}}
  local function at(r,p)
    return r.origin+r.basis[1]*p.x+r.basis[2]*p.y+r.basis[3]*p.z
  end
  local function close(a,b)
    return math.abs(a.x-b.x)+math.abs(a.y-b.y)+math.abs(a.z-b.z)<0.001
  end
  for _,spec in ipairs(cfg.rooms) do
    local b,ents={},{}
    for n in spec.bounds:gmatch("[^,]+") do b[#b+1]=assert(tonumber(n)) end
    assert(#b==6)
    local file=assert(io.open(spec.path,"rb"))
    local body=file:read("a")
    file:close()
    for name,line in body:gmatch('name = "([^"]+)";%s+text = "([^\r\n]+)";') do
      local mover=line:find("func/mover",1,true)
      if mover or line:find("speaker",1,true) then
        local x,y,z=line:match("spawnPosition.-x = ([^;]+);.-y = ([^;]+);.-z = ([^;]+);")
        ents[name]={position=vec(tonumber(x),tonumber(y),tonumber(z)),mover=mover,
          clip=line:find("CLIPMODEL_CUSTOM",1,true)~=nil,sync=line:find("synchronized = true",1,true)~=nil}
      end
    end
    for i,v in ipairs(axes) do
      for copy=1,2 do
        local idx=#placements
        local r={index=idx,instance_id="room-"..idx,generation=71,rotation=i-1,
          name="map-modules/"..spec.key,origin=vec((idx%8)*60000,(idx//8)*60000,100),
          local_min=vec(b[1],b[2],b[3]),local_max=vec(b[4],b[5],b[6]),
          basis={vec(v[1],v[2],0),vec(v[3],v[4],0),vec(0,0,1)},
          yaw=math.deg(math.atan(v[2],v[1]))%360,mirrored=i>4}
        placements[idx+1]=r
        by_index[idx]={r=r,specs=ents,instances={}}
      end
    end
  end

  function snapmap.modules(name)
    local out={}
    for _,r in ipairs(placements) do
      if not name or name==r.name or "map-modules/"..name==r.name then
        local copy={}
        for k,v in pairs(r) do copy[k]=v end
        out[#out+1]=copy
      end
    end
    return out
  end
  function snapmap.module_entities(index,filter)
    local item=by_index[index]
    if not item or filter.generation~=item.r.generation then return nil,"stale_room" end
    local list={}
    for name,d in pairs(item.specs) do
      if not filter.name or name==filter.name then
        local e=item.instances[name]
        if not e then
          e=W:new_entity({def=name,class=d.mover and "idMover" or "idSpeaker",
                          pos=at(item.r,d.position),yaw=item.r.yaw})
          item.instances[name]=e
          e.model=d
          function e:run_event(event,p)
            if event=="moveToPosOverTime" or event=="moveToPos" then self:place(p) end
            if event=="rotateToShortest" then self.rotation=p end
            if not self.model.mover and (event=="activate" or event=="stopSound") then
              self.playing=event=="activate"
            end
            return true
          end
        end
        if not filter.id or filter.id==e._id then list[#list+1]=e end
      end
    end
    return list
  end
  function physics.mover_info(e)
    if not e or not e.model or not e.model.mover then return nil end
    return {has_clip=e.model.clip,no_push=false,synchronized=e.model.sync,
            position=e:position(),angles=e.rotation or e:angles(),moving=false}
  end
  local blocked=true
  function physics.try_travel(e,to,opts)
    if blocked then return false,"blocked" end
    if opts.velocity then e:set_velocity(opts.velocity) end
    return e:place(to,opts.angles or {yaw=opts.yaw})
  end
  function physics.trace_box() return {fraction=1} end
  function audio.sound_area(p) return p and 0 or -1 end
  local world=require("world")
  local register=assert(world.register_module,"SNAPMAP_SDK_LUA must point to the module-capable World SDK")
  local owner
  function _G.owns(name)
    assert(not owner and name:match("^map%-modules/[%w_]+$"),"invalid owner")
    owner=name
  end
  function world.register_module(name,s)
    assert(owner==name and not registrations[name],"missing or duplicate module owner")
    local reg=register(name,s)
    registrations[name]=reg
    return reg
  end
  assert(#cfg.rooms>0 and #cfg.entries==#cfg.rooms,"incomplete set of world entries")
  for _,path in ipairs(cfg.entries) do
    owner=nil
    assert(loadfile(path,"t"))()
    assert(owner and registrations[owner],"unregistered entry "..path)
  end
  local function dispatch(event,...)
    W:dispatch(event,nil,nil,...)
    if #W.errors>0 then error(event.." "..W.errors[1].err) end
  end
  dispatch("modules_ready")
  local actor=W:new_entity({class="idPlayer",is_player=true,def="traveller"})
  function actor:move_type() return "normal" end
  actor:set_gravity(vec(0,0,-1066))
  local results={}
  for _,spec in ipairs(cfg.rooms) do
    local reg=assert(registrations["map-modules/"..spec.key])
    assert(#reg.order==16,"missing or duplicate placement")
    local matrix,feature_count={},0
    for i,r in ipairs(reg.order) do
      local sibling=reg.order[(i-1 ~ 1)+1]
      local p=(r.local_min+r.local_max)*.5
      local q=vec(31,-13,7)
      assert(close(r:point(q),at(r,q)) and close(r:local_point(at(r,q)),q))
      assert(r:contains(at(r,p)) and not r:contains(at(r,r.local_max)))
      local ang,mirror=r:angles({yaw=37,roll=6})
      assert(mirror==r.mirrored and ang.yaw==(r.yaw+(mirror and -37 or 37))%360)
      local handles=assert(r.state.controllers)
      assert(handles.travel and sibling.state.controllers~=handles)
      local n=0
      for id,f in pairs(handles) do
        n=n+1
        assert(f.room==r and f~=sibling.state.controllers[id])
        if f.spec.entity then
          local e=assert(r:entity(f.spec.entity))
          assert(e~=sibling:entity(f.spec.entity) and physics.mover_info(e).has_clip)
        end
      end
      if i==1 then feature_count=n else assert(feature_count==n) end
      local dest=handles.travel.spec.destination(r)
      local target=assert(snapmap.modules(dest.module)[i])
      assert(dest.instance==target.index,"wrong repeated travel destination")
      actor:place(at(r,p))
      local before=actor:position()
      blocked=true
      assert(not handles.travel:enter(actor,before) and close(before,actor:position()))
      blocked=false
      assert(handles.travel:enter(actor,before))
      assert(close(actor:position(),at(target,vec(table.unpack(dest.anchor)))))

      matrix[i]={rotation=r.rotation,index=r.index}
    end
    results[#results+1]={def=spec.key,ok=true,matrix=matrix,features=feature_count}
  end
  for _,reg in pairs(registrations) do
    local r=reg.order[1]
    local handles=r.state.controllers
    for _,f in pairs(handles) do
      if f.kind=="interactable" then
        actor:place(f:state().at)
        local function use()
          dispatch("before_player_input",actor,{held=function(_,key) return key=="USE" end})
          dispatch("tick",.05)
          dispatch("before_player_input",actor,{held=function() return false end})
          dispatch("tick",.05)
        end
        use()
        if f.spec.open_door then
          local door=assert(handles[f.spec.open_door]).spec
          local target=vec(table.unpack(door.closed))+vec(table.unpack(door.open_offset))
          assert(close(r:entity(door.entity):position(),at(r,target)),"door did not open")
          local other=reg.order[2]
          assert(close(other:entity(door.entity):position(),at(other,vec(table.unpack(door.closed)))),
                 "door moved in another room")
        elseif f.spec.playlist then
          for _,track in ipairs(f.spec.playlist) do
            local speaker=assert(r:entity(track))
            assert(speaker.playing and not reg.order[2]:entity(track).playing,"playlist activation")
            use()
            assert(speaker.playing==false,"previous track still playing")
          end
          assert(r.state[f.spec.id]==0,"playlist did not return to silence")
        elseif f.spec.radio_tracks then
          local snd_key=f.spec.id.."_snd"
          for _ in ipairs(f.spec.radio_tracks) do
            local prev=r.state[snd_key]
            assert(prev and prev.playing and not reg.order[2].state[snd_key],"radio activation")
            use()
            assert(prev.playing==false,"previous radio track still playing")
          end
          assert(r.state[f.spec.id]==0 and r.state[snd_key]==nil,"radio did not return to silence")
        end
        if handles.lift then
          local lift=handles.lift.spec
          local stop=r:point(lift.stops[2])
          assert(close(r:entity(lift.entity):position(),stop),"lift did not move")
          assert(not reg.order[2].state.controllers.lift:state().moving,"shared lift state")
        end
      elseif f.kind=="jump_pad" then
        local p=r:point(f.spec.center)
        actor:place(p)
        assert(f:enter(actor,p) and actor:velocity().z>0,"launch failed")
      end
    end
    assert(r:lockdown(true) and not reg.order[2].locked and r:lockdown(false))
  end
  dispatch("tick",5)
  dispatch("tick",1)
  dispatch("modules_end")
  for _,reg in pairs(registrations) do
    for _,r in ipairs(reg.order) do
      local _,why=r:point(vec(0,0,0))
      assert(why=="stale_room" and not r.state.controllers,"room leaked on unload")
    end
  end
  return {ok=true,suite="world_contract",results=results}
end
