-- Keep registrations local to each world. Entity callbacks can have several
-- listeners per definition. Keyed hooks replace a previous registration.
local per_def = "spawn think remove damage death animation pain projectile frame_event hit wound"
local keyed = [[
  ai_enemy_changed ai_stimulus ai_state before_entity_sound tick pre_tick before_damage after_damage kill
  touch untouch start_touch activate entity_created entity_removed game_state player_state before_score score
  peer_join player_join peer_leave chat before_chat physics_update collide camera player_anim before_player_input
  player_move player_spawn before_player_use before_player_equipment player_use player_equipment player_jump
  player_land player_inventory sync_start sync_end hud_collect hud_event hud_paint player_hud_changed
  variable before_snapmap_action wire save restore modules_ready modules_end
  before_input_event projectile_impact weapon_deploy before_weapon_holster weapon_fire weapon_projectile weapon_think
  before_weapon_alt_fire before_pickup before_hitscan weapon_alt_fire pickup hitscan_shot weapon_reload
  status_effect before_loot_drop projectile_explode before_melee before_throw_item before_weapon_sound
]]
return function(W)
  W.brains, W.thinkers = {}, {}
  local on, rows, order = {}, {}, 0
  local function register(name, key, fn, opts, selector, multiple)
    if not multiple then
      for i,row in ipairs(rows) do
        if row.hook == name and row.key == key and row.selector == selector then
          if not fn then table.remove(rows,i); return true end
          table.remove(rows,i)
          break
        end
      end
    end
    if not fn then return false end
    assert(type(fn) == "function", "invalid handler for on."..name)
    opts = opts or {}
    order = order + 1
    rows[#rows+1] = {hook=name, key=key, fn=fn, selector=selector, priority=opts.priority or 0, order=order,
                     class=opts.class, def=opts.def}
    return true
  end
  for name in keyed:gmatch("%S+") do
    on[name] = function(key, fn, opts) return register(name,key,fn,opts) end
  end
  for name in per_def:gmatch("%S+") do
    on[name] = function(def, command, fn)
      W.defs[def] = true
      if name == "think" then W.thinkers[def] = (W.thinkers[def] or 0) + 1 end
      if name ~= "frame_event" then fn,command = command,nil end
      register(name,def,fn,nil,command,true)
    end
  end
  function on.enemy(def) W.brains[def] = (W.brains[def] or 0) + 1; return on,true end
  for _,name in ipairs({"map_start","map_end"}) do
    on[name] = function(fn) register(name,name,fn,nil,nil,true) end
  end
  for _,name in ipairs({"signal","input"}) do
    on[name] = function(key,fn) register(name,key,fn,nil,nil,true) end
  end
  for _,name in ipairs({"event","before_event"}) do
    on[name] = function(selector,key,fn,opts)
      return register(name,key,fn,opts,selector)
    end
  end
  function on.node_input(kind,pin,fn) register("node_input",pin,fn,nil,kind,true) end
  function on.add(name,key,fn,opts)
    assert(on[name] and keyed:find("%f[%w_]"..name.."%f[^%w_]"), "unknown keyed hook")
    return register(name,key,fn,opts)
  end
  function on.unhook(name,key,event_key)
    local removed = false
    for i=#rows,1,-1 do
      local row = rows[i]
      local match = event_key and (name == "event" and row.hook == "before_event" or name == row.hook)
                    and row.selector == key and row.key == event_key
      if match or (not event_key and row.hook == name and row.key == key) then
        table.remove(rows,i)
        removed = true
      end
    end
    return removed
  end
  function on.list()
    local out = {}
    for _,r in ipairs(rows) do
      out[#out+1] = {hook=r.hook,key=r.key,priority=r.priority,class=r.class,def=r.def}
    end
    return out
  end

  -- Take a snapshot so a callback may unregister itself during dispatch.
  function W:dispatch(name,key,selector,...)
    local subject, hit = ...
    local pending = {}
    for _,r in ipairs(rows) do
      if r.hook == name and (key == nil or r.key == key) and r.selector == selector
          and (type(r.key) ~= "table" or subject == r.key)
          and (not r.class or subject:class() == r.class)
          and (not r.def or subject:definition() == r.def) then
        pending[#pending+1] = r
      end
    end
    table.sort(pending,function(a,b)
      if a.priority == b.priority then return a.order < b.order end
      return a.priority > b.priority
    end)
    for _,r in ipairs(pending) do
      local ok,result = pcall(r.fn,...)
      if not ok then
        self.errors[#self.errors+1] = {t=self.t,event=name,def=key,err=tostring(result)}
      elseif name == "weapon_fire" and result == false then
        return false
      elseif name == "before_damage" then
        if result == false or (type(result) == "number" and result <= 0) then return false end
        if type(result) == "number" then hit.scale = (hit.scale or 1)*result end
        if type(result) == "table" then
          if result.cancel then return false end
          hit.scale, hit.target = result.scale or hit.scale, result.target or hit.target
        end
      end
    end
  end
  function W:call(name,e,...)
    if name == "frame_event" then
      local cmd,args = ...
      self:dispatch(name,e._def,cmd,e,args)
    else
      self:dispatch(name,e._def,nil,e,...)
    end
  end
  return on
end
