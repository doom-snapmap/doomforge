-- The visor uses GUI milliseconds. Material transform programs use seconds.
api = 1
uses("scripts/huds/doom3_visor_data.lua")
local hud = require("hud")
local data = require("doom3_visor_data")
local layout = data.layouts[data.active]
local win = layout.windows
local W,H = data.width,data.height
local slots = {}
local accent, primary = {.30,.80,.70,1}, {.60,.75,.75,1}
local warn, danger, bg = {.95,.70,.15,1}, {.90,.18,.08,1}, {.05,.16,.16,.45}
local white = {1,1,1,1}
local function clamp(x) return math.min(1,math.max(0,x or 0)) end
local function fade(color,a) return {color[1],color[2],color[3],(color[4] or 1)*clamp(a)} end
local function number(x) return tostring(math.floor((x or 0)+.5)) end
local function nonempty(s) return s and s ~= "" and s or nil end

local function curve(name,t)
    local values, flags = data.tables[name],data.table_flags[name] or {}
    local n = #values
    local pos = flags.clamp and clamp(t)*(n-1) or (t%1)*n
    local i = math.floor(pos)
    local a,b = values[i+1],values[(i+1)%n+1]
    return flags.snap and a or a+(b-a)*(pos-i)
end

-- Parse the small set of numeric forms in hud.gui once. No evaluation of
-- arbitrary code, string substitution into Lua, or per-frame parsing.
local expressions = {}
local function compile(expr)
    local name,rate,div = expr:match("^([%w_]+)%s*%[%s*time%s*%*%s*([%d.]+)%s*%]%s*/?%s*([%d.]*)$")
    if name then
        rate,div = tonumber(rate),tonumber(div) or 1
        return function(f) return curve(name,f.time*rate)/div end
    end
    local high,key,den = expr:match('^%((%d+) %- "gui::([%w_]+)"%) / (%d+)$')
    if high then
        high,den = tonumber(high),tonumber(den)
        return function(f) return (high-f.vars[key])/den end
    end
    local var,scale = expr:match('^%("gui::([%w_]+)" %* ([%d.]+)%)$')
    assert(var,"Unknown HUD expression "..expr)
    scale = tonumber(scale)
    return function(f) return f.vars[var]*scale end
end

local function value(f,x)
    if type(x) == "number" then return x end
    if not expressions[x] then expressions[x] = compile(x) end
    return expressions[x](f)
end

local function color(f,v)
    return {value(f,v[1]),value(f,v[2]),value(f,v[3]),clamp(value(f,v[4]))}
end

-- Resolve just the numeric tests and set commands of the retail status
-- events. This keeps thresholds, visibility and colour changes in the GUI.
local events = {}
for _,e in ipairs(win.Desktop.events) do if e.name then events[e.name] = e.commands end end
local function setters(commands)
    local ops = {}
    for _,cmd in ipairs(commands or {}) do
        if cmd.op == "if" then
            local key,op,n = cmd.condition:match('"([%w_:]+)"%s*([<>=]+)%s*(%d+)')
            key,n = key:lower():gsub("^gui::",""),tonumber(n)
            local yes,no = setters(cmd.commands),setters(cmd.otherwise)
            ops[#ops+1] = function(f)
                local x = f.vars[key] or 0
                if op=="==" and x==n or op==">" and x>n or op=="<=" and x<=n then yes(f) else no(f) end
            end
        elseif cmd.op == "set" then
            local name,field = cmd.target:match("^(.-)::(.+)$")
            local val = win.Desktop.variables[cmd.value] or cmd.value
            if win[name] and type(val)~="string" then
                ops[#ops+1] = function(f)
                    f[name] = f[name] or {}
                    f[name][field] = val
                end
            end
        end
    end
    return function(f) for _,apply in ipairs(ops) do apply(f) end end
end
local vitals_rules = setters(events.updateArmorHealthAir)
local ammo_rules = setters(events.updateAmmo)
local power_rules = setters(events.updatePowerup)

local function transition(commands,target)
    for _,cmd in ipairs(commands) do
        if cmd.op=="transition" and cmd.target==target then return cmd end
        if cmd.commands then
            local child = transition(cmd.commands,target)
            if child then return child end
        end
    end
end

local air_in = transition(events.noAir,"AirWin::rect")
local power_in = transition(events.Powerup,"PowerupWin::rect")
local radio_up = transition(events.noAir,"RadioWin::rect")
local radio_in = transition(events.radioChatterUp,"RadioWin::rect")
local pickup_moves = {}
for i=2,5 do
    pickup_moves[i] = transition(win.ItemPickup1.events[1].commands,"ItemPickup"..(7-i).."::rect")
end
local pickup_end = win.ItemPickup1.events[2]
local pickup_life = pickup_end.ms+pickup_end.commands[1].ms

-- idInterpolateAccelDecelLinear, with the GUI's acceleration/deceleration
-- fractions. Sample by elapsed time so skipped paints do not extend effects.
local function tween(cmd,age)
    local t,a,b = clamp(age/cmd.ms),cmd.accel or 0,cmd.decel or 0
    if t<a then t=t*t/(2*a)
    elseif t>1-b then t=1-(a+b)/2-(1-t)^2/(2*b)
    else t=t-a/2 end
    t=t/(1-(a+b)/2)
    local v = {}
    for i,x in ipairs(cmd.start) do v[i]=x+(cmd.end_value[i]-x)*t end
    return v
end

local function sample(name,age,windows)
    local tracks,out = (windows or win)[name].events,{}
    local last = tracks[#tracks]
    if last and last.ms>0 and last.commands[1] and last.commands[1].op=="resetTime" then
        age = age%last.ms
    end
    for _,e in ipairs(tracks) do
        if e.ms>age then break end
        for _,cmd in ipairs(e.commands) do
            if cmd.op=="transition" then out[cmd.target:lower()] = tween(cmd,age-e.ms) end
        end
    end
    return out
end

local function text(c,x,y,str,font,size,tint,align,width,shear)
    if str==nil or str=="" or tint[4]<=0 then return end
    str = tostring(str)
    local sx,sy = 0,0
    if type(shear)=="table" then
        sx = -(shear[2] or 0)
        sy = shear[1] or 0
    elseif type(shear)=="number" then
        sx = -shear
    end
    local opts = {font=font,scale=size,color=tint,align=align or "left",proportional=true}
    if sx~=0 then opts.shear_x=sx end
    if sy~=0 then opts.shear_y=sy end
    if (width or sx~=0 or sy~=0) and c.measure then
        local length,height = c:measure(str,{font=font,scale=size,proportional=true})
        if width and length>width then
            opts.scale=size*width/length
            if height then height=height*(opts.scale/size) end
            length=width
        end
        -- idWindow::SetupTransforms puts shear.x in smat[0][1] (dy/dx) and
        -- shear.y in smat[1][0] (dx/dy), pivoting about the window centre.
        if sx~=0 and height then x=x-sx*height*.5 end
        if sy~=0 then y=y-sy*length*.5 end
    end
    c:text(x,y,str,opts)
end

local function label(c,f,name,str,dx,dy,tint,width)
    local row,r = win[name],win[name].rect
    local align = row.textalign==1 and "center" or row.textalign==2 and "right" or "left"
    local x = r[1]+(dx or 0)+(row.textalign or 0)*r[3]/2+(row.textalignx or 0)
    local y = r[2]+(dy or 0)+(row.textaligny or 0)
    local override = f[name] or {}
    if override.visible==0 then return end
    text(c,x,y,str or data.strings[row.text] or row.text,data.fonts[row.font or "fonts"],row.textscale,
         tint or color(f,override.forecolor or row.forecolor),align,width,row.shear)
end

local function image(c,x,y,w,h,mat,tint,uv)
    if mat and mat~="" and w>0 and h>0 and tint[4]>0 then c:image(x,y,w,h,mat,tint,uv) end
end

-- ui.hud_state supplies plain engine decl names. SDK-normalized handles
-- (including another publisher's icon) can pass through unchanged.
local function engine_icon(mat)
    if type(mat)=="string" and mat~="" then return native(mat) end
    return mat
end

local function plate(c,f,name,dx,dy,tint,clip)
    local row,override = win[name],f[name] or {}
    if override.visible==0 then return end
    local r = row.rect
    local x,y,w,h = r[1]+(dx or 0),r[2]+(dy or 0),math.abs(r[3]),math.abs(r[4])
    local u,v = row.mirror_x and 1 or 0,row.mirror_y and 1 or 0
    local ratio = clip and clamp(clip/w) or 1
    local uv = {u,v,u+(1-2*u)*ratio,1-v}
    image(c,x,y,w*ratio,h,data.materials[row.background][1].material,
          tint or color(f,override.matcolor or row.matcolor),uv)
end

local function flash(c,f,name,when)
    if not when then return end
    local cmd = win[name].events[1].commands[1]
    local age = f.time-when
    if age>=0 and age<cmd.ms then plate(c,f,name,0,0,tween(cmd,age)) end
end

local function init(state)
    state.feed = {}
    state.previous = nil
    state.pulse = {}
end

local function on_event(ev,s,state)
    local t = ev.time_ms or s.time_ms
    if ev.kind=="damage_taken" then
        if (ev.hp_loss or 0)>0 then state.health=t end
        if (ev.armor_loss or 0)>0 then state.armor=t end
        state.hit = ev
    elseif ev.kind=="hit_confirmed" then state.confirm=t
    elseif ev.kind=="weapon_pickup" or ev.kind=="pickup" or ev.kind=="notification" or ev.kind=="kill_feed" then
        if ev.kind=="weapon_pickup" or ev.is_weapon then state.swap=t end
        table.insert(state.feed,1,{time=t,row=ev})
        state.feed[6]=nil
    end
end

local function update(dt,s,state)
    local t,v,a = s.time_ms,s.vitals,s.weapon
    local prev = state.previous
    if prev and t<prev.time then
        for k in pairs(state) do state[k]=nil end
        init(state)
        prev=nil
    end
    local key = a.decl or a.title or a.mode
    local total = a.mode=="magazine" and (a.clip or 0)+(a.reserve or 0)
        or a.mode=="charge" and a.charges or a.count or 0
    if prev then
        if v.health~=prev.health then state.health=t end
        if v.armor~=prev.armor then state.armor=t end
        if key~=prev.weapon then state.swap,state.ammo=t,nil
        elseif total>prev.total then state.ammo=t end
    end
    if not v.alive then state.dead=state.dead or t else state.dead=nil end
    local security = (v.keys or {}).security or {}
    local flags = (security.red and 1 or 0)+(security.blue and 2 or 0)+(security.yellow and 4 or 0)
    if security.show and (not prev or prev.security~=flags) then state.security=t end
    state.previous={time=t,health=v.health,armor=v.armor,weapon=key,total=total,ready=a.ready,
                    security=security.show and flags}
    local extra = a.extra or {}
    local n = extra.artifact and (a.charges or 0) or a.mode=="charge" and (extra.soulcube or a.ready) and 1 or 0
    if extra.soulcube and prev and prev.ready~=a.ready then state.pulse[1]=nil end
    for i=1,3 do
        state.pulse[i] = i<=n and (prev and prev.weapon==key and state.pulse[i] or t) or nil
    end
    local hazard = v.hazards or {}
    state.air = hazard.active and (state.air or t) or nil
    state.power = #(v.powerups or {})>0 and (state.power or t) or nil
    local objectives = s.objectives or {}
    local id = (objectives.main or {}).active and objectives.main.id
        or (objectives.items or {})[1] and objectives.items[1].id
        or (objectives.capture or {}).active
    if id~=state.objective then state.objective,state.objective_time=id,t end
    local air = 100*(1-clamp(math.max(hazard.warning or 0,hazard.damage or 0)))
    local f = {time=t,vars={player_health=v.health,player_armor=v.armor,player_stamina=100*clamp(v.stamina),
               player_air=air,player_clip_low=a.low and 1 or 0,player_clip_empty=(a.empty or a.overheated) and 1 or 0,
               player_ammo_empty=a.mode=="magazine" and a.reserve==0 and 1 or 0,weaphud=extra.grenade and 2 or 0}}
    vitals_rules(f)
    ammo_rules(f)
    local comms = s.comms or {}
    local count = #(comms.speakers or {}) + (comms.voice_comm and comms.voice_comm.active and 1 or 0)
    f.audio_offset = (#(v.powerups or {})>0 or hazard.active or security.show
        or comms.transmission and comms.transmission.active) and -35 or 0
    f.feed_offset = count>0 and (f.audio_offset-count*28) or f.audio_offset
    state.frame=f
end

local function rotated(c,x,y,w,h,angle,mat,tint,uv)
    if tint[4]<=0 then return end
    c:image_rot(x,y,w,h,angle,mat,tint,uv)
end

local function damage(c,f,hit)
    local age = hit.age_ms or f.time-hit.time_ms
    local alpha = clamp(hit.alpha or 1-age/1200)
    if alpha<=0 then return end
    local angle = hit.has_yaw and -(hit.yaw_deg or 0) or 0
    local theta = math.rad(angle)
    if hit.blocked or (hit.armor_loss or 0)>0 then
        local armor = data.materials[data.view[1]][1]
        rotated(c,0,0,W,H,angle,armor.material,
                {tonumber(armor.red),tonumber(armor.green),tonumber(armor.blue),alpha})
    end
    if (hit.hp_loss or 0)<=0 then return end
    if hit.has_yaw then
        local name = (angle>0 and "right" or "left") .. (hit.ouch and "slash" or "smack")
        local mat = data.materials[name][1]
        local flip = mat.transforms[1]
        local u,v = flip and flip[2]=="-1" and 1 or 0,flip and flip[3]=="-1" and 1 or 0
        local x,y = W/2+math.sin(theta)*198,H/2-math.cos(theta)*155
        rotated(c,x-150,y-150,300,300,angle,mat.material,fade(white,alpha),{u,v,1-u,1-v})
    end
    if hit.ouch or not hit.has_yaw then
        local t = f.time/1000
        for _,stage in ipairs(data.materials[data.view[2]]) do
            local base,gain = stage.transforms[1][2]:match("([%d.]+)%+([%d.]+)")
            local r = (tonumber(base)+tonumber(gain)*curve("sintable",t))/2
            local rate = tonumber(stage.transforms[2][2]:match("%*%s*([%d.%-]+)"))
            local a = curve("tunnelvisionsolidalpha",f.vars.player_health/100)-age/4000
            -- Rotate UVs about the texture centre, keeping the screen covered.
            local sin,cos = math.sin(t*rate*2*math.pi),math.cos(t*rate*2*math.pi)
            local u,v = r*(cos-sin),r*(sin+cos)
            if a>0 then
                c:quad({0,0,W,0,W,H,0,H},fade(white,a*alpha),{material=stage.material,
                       uv={.5-u,.5-v,.5+v,.5-u,.5+u,.5+v,.5-v,.5+u}})
            end
        end
    end
end

local function status(c,f,id,dy,title,amount,when)
    local box = tween(id=="Air" and air_in or power_in,f.time-when)
    local x,y = box[1],box[2]+dy
    for i=1,2 do plate(c,f,id.."WinBG"..i,x,y,nil,box[3]) end
    if box[3]<win[id.."Win3"].rect[1] then return end
    for _,suffix in ipairs({"","a"}) do
        label(c,f,id.."Win2"..suffix,title,x,y,nil,54)
        label(c,f,id.."Win3"..suffix,amount,x,y,nil,27)
    end
    local r = win[id.."Status"].rect
    local width = math.min(value(f,r[3]),box[3]-r[1])
    for _,suffix in ipairs({"","2"}) do
        local row = win[id.."Image"..suffix]
        local stage = data.materials[row.background][1]
        local v = -row.rect[2]/row.rect[4]
        image(c,x+r[1],y+r[2],width,r[4],stage.material,color(f,row.matcolor),
              {0,v,width/row.rect[3],v+r[4]/row.rect[4]})
    end
end

local keys = {{"red",danger},{"green",accent},{"yellow",warn},{"blue",{.24,.57,1,1}},{"gray",primary}}
local function clearance(c,f,k,start)
    local x = 6
    local security = k.security or {}
    for _,entry in ipairs(keys) do
        local name,tint = entry[1],entry[2]
        for _,kind in ipairs({"cards","skulls"}) do
            local n = (k[kind] or {})[name] or 0
            if n>0 or kind=="cards" and security[name] then
                local mark = kind=="cards" and "ID" or "SK"
                if n>1 then mark=mark..number(n) end
                c:outline(x,405,19,10,.7,tint)
                text(c,x+9.5,405,mark,"d3_micro",.17,tint,"center",18)
                x=x+21
            end
        end
    end
    if security.show and start then
        local seq = sample("SecOnly",f.time-start)
        label(c,f,"PDAName3a",nil,0,0,seq["pdaname3a::forecolor"])
        label(c,f,"PDAName3",nil,0,0,seq["pdaname3::forecolor"])
    end
end

function slots.vitals(c,s,state)
    local v,f = s.vitals,state.frame
    local hits = v.damage_indicators or {}
    for _,hit in ipairs(hits) do damage(c,f,hit) end
    if #hits==0 and state.hit then damage(c,f,state.hit) end
    for _,name in ipairs({"ScanLineL","BorderBottom","Border","Border_2","Border_1"}) do plate(c,f,name) end
    local bar = win.Stamina.rect
    plate(c,f,"StaminaImage",bar[1],bar[2],nil,value(f,bar[3]))
    for _,name in ipairs({"BgL","Lines1","Lines1_1"}) do plate(c,f,name) end
    flash(c,f,"ArmorFlash",state.armor)
    for _,name in ipairs({"Lines2","Lines2_2","Lines2_1"}) do plate(c,f,name) end
    flash(c,f,"HealthFlash",state.health)
    for _,name in ipairs({"MPHealthBlack","MPHealth","MPHealth2"}) do label(c,f,name,number(v.health)) end
    for _,name in ipairs({"MPArmorBlack","MPArmor"}) do label(c,f,name,number(v.armor)) end
    if state.dead then label(c,f,"DEAD",nil,0,0,sample("DEAD",f.time-state.dead).forecolor) end
    clearance(c,f,v.keys or {},state.security)
    local offset = 0
    if v.hazards and v.hazards.active then
        status(c,f,"Air",0,nil,number(f.vars.player_air),state.air)
        offset = offset-35
    end
    if s.comms and s.comms.transmission and s.comms.transmission.active then offset=offset-35 end
    for _,p in ipairs(v.powerups or {}) do
        f.vars.player_powerup = p.indefinite and 100 or clamp(p.fraction)*100
        power_rules(f)
        status(c,f,"Powerup",offset,p.name,p.indefinite and "---" or math.ceil((p.remaining_ms or 0)/1000),state.power)
        image(c,141,439+offset,14,14,engine_icon(p.icon),fade(white,curve("pdfullfade",f.time*.002)))
        offset=offset-35
    end
end

function slots.abilities(c,s,state)
    local items = {}
    local equipment = s.vitals.equipment
    if equipment and equipment.available then items[1]=equipment end
    for _,item in ipairs(s.abilities or {}) do items[#items+1]=item end
    for i,a in ipairs(items) do
        local x,y = 152+((i-1)%4)*83,461-math.floor((i-1)/4)*22
        local tint = a.active and warn or a.ready and accent or primary
        local icon = a.quick_icon or a.icon
        image(c,x,y,16,16,a==equipment and engine_icon(icon) or icon,tint)
        text(c,x+18,y,a.name or a.label or a.id,"d3_bank",.18,tint,"left",43)
        text(c,x+76,y,a.charges or a.bind_hint,"d3_micro",.2,tint,"right",14)
        c:bar(x+18,y+12,58,2,a.progress or (a.ready and 1 or 0),tint,bg)
    end
end

local function pulse(c,f,prefix,when,strength)
    local age = f.time-when
    local parent = prefix.."Parent"
    local seq = sample(parent,age)
    local r = seq.rect or win[parent].rect
    for i=1,3 do
        local name = prefix..i
        local tint = seq[name:lower().."::matcolor"]
        if tint and tint[4]>0 then
            local row = win[name]
            local stage = data.materials[row.background][1]
            local spin = stage.transforms[1]
            local rate = spin and tonumber(spin[2]:match("%*%s*([%d.%-]+)")) or 0
            local rect = row.rect
            rotated(c,r[1]+rect[1],r[2]+rect[2],rect[3],rect[4],-360*rate*f.time/1000,
                    stage.material,fade(tint,strength or 1))
        end
    end
    plate(c,f,prefix,0,0,fade(sample(prefix,age).matcolor,strength or 1))
end

local pills = {}
for _,name in ipairs(layout.order) do if name:match("^Weapon%d+$") then pills[#pills+1]=name end end
local function inventory(c,f,list)
    for index,slot in ipairs(list or {}) do
        if slot.owned then
            local i = (slot.slot or index)-1
            local name = pills[i%#pills+1]
            local r = win[name].rect
            local dy = -math.floor(i/#pills)*11
            local tint = slot.equipped and white or slot.empty and danger or slot.low and warn
            plate(c,f,name,0,dy,tint)
            if slot.equipped then image(c,r[1]-1,r[2]-6+dy,12,6,engine_icon(slot.icon),primary) end
        end
    end
end

local function gauge(c,value,tint)
    local r = win.StaminaImage.rect
    local stage = data.materials[win.StaminaImage.background][1]
    local x,y = W-win.Stamina.rect[1]-r[1],win.Stamina.rect[2]+r[2]
    local w = r[3]*clamp(value)
    image(c,x-r[3],y,r[3],r[4],stage.material,bg,{1,0,0,1})
    image(c,x-w,y,w,r[4],stage.material,tint,{clamp(value),0,0,1})
end

function slots.weapon(c,s,state)
    local a,f = s.weapon,state.frame
    local extra,mode = a.extra or {},a.mode
    -- The base and RoE player definitions number the same weapon differently.
    -- Use the original unflipped silhouette here. Other mods supply an icon
    -- resolved in their own namespace by the HUD kit.
    local slot = data.weapon_icons[(a.decl or ""):match("weapon/player/([^/]+)$")]
    local windows = slot and data.layouts[slot[1]].windows or win
    local name = slot and slot[2] or "WeapIcon4"
    local r = windows[name].rect
    local icon = slot and data.materials[windows[name].background][1].material or a.icon
    local grenade = extra.grenade
    plate(c,f,grenade and "ScanLineLAG" or "ScanLineLA")
    plate(c,f,"BorderLABottom")
    flash(c,f,"WeaponFlash",state.swap)
    flash(c,f,"AmmoFlash1",state.ammo)
    if grenade then plate(c,f,"BorderLAGrenades")
    else
        for _,name in ipairs({"BorderLA","BorderLA_1","BorderLA_2"}) do plate(c,f,name) end
    end
    flash(c,f,"AmmoFlash2",state.ammo)
    plate(c,f,"BgLA")
    plate(c,f,grenade and "Lines1B" or "Lines1A")
    if not grenade then plate(c,f,"Lines2A") end
    local main,second,tint
    if mode=="magazine" then
        main,second=a.clip,a.reserve
    elseif mode=="pool" then
        main=a.infinite and "---" or a.count
        if not a.aux and (a.heat or 0)>0 then gauge(c,a.heat,warn)
        elseif not a.aux and (a.charge_frac or 0)>0 then gauge(c,a.charge_frac,accent) end
    elseif mode=="heat" then
        main,second=number(clamp(a.heat)*100),a.overheated and "OVER" or "HEAT"
        tint = a.overheated and fade(danger,curve("pdfullfade",f.time*.002)) or warn
        gauge(c,a.heat,tint)
    elseif mode=="charge" then
        main,second=a.charges,a.max_charges
        if extra.artifact then
            local icon = a.active and "artifact_tablet" or "bloodorbw"
            image(c,572,404,48,32,data.materials["guis/assets/hud/icons/"..icon][1].material,
                  fade(a.active and danger or warn,curve("pdfullfade",f.time*.002)))
            for i,prefix in ipairs({"StonePulse","Stone2Pulse","Stone3Pulse"}) do
                if state.pulse[i] then pulse(c,f,prefix,state.pulse[i]) end
            end
        elseif extra.soulcube or a.ready then
            pulse(c,f,"CubePulse",state.pulse[1],a.ready and 1 or .2+.5*clamp(a.progress))
        end
    else
        image(c,564-r[3]/2,449-r[4]/2,r[3],r[4],icon,primary)
    end
    if main~=nil then
        label(c,f,"ammovalue2Black",main)
        label(c,f,"ammovalue2",main,0,0,tint)
    end
    if second~=nil then
        label(c,f,"ammovalue3Black",second)
        label(c,f,"ammovalue3",second,0,0,tint)
    end
    if a.reloading then
        label(c,f,"WeapReload")
        gauge(c,a.reload_frac,accent)
    end
    if a.aux then
        local aux = a.aux
        local col = aux.state=="danger" and danger or aux.state=="warn" and warn or accent
        if aux.value then gauge(c,aux.value,col) end
        if aux.count and aux.max and aux.max<=12 then
            for i=1,aux.max do plate(c,f,pills[i],-84,-8,i<=aux.count and col or bg) end
        elseif aux.count then text(c,497,448,aux.count,"d3_micro",.21,col,"right") end
    end
    if a.status_text and not a.reloading then text(c,509,415,a.status_text,"d3_bank",.19,tint or primary,"left",59) end
    if state.swap and mode~="none" and not extra.artifact and f.time-state.swap<win.WeapName.events[1].commands[1].ms then
        local age = f.time-state.swap
        image(c,r[1],r[2],r[3],r[4],icon,sample(name,age,windows).matcolor)
        label(c,f,"WeapName",a.title,0,0,sample("WeapName",age).forecolor,142)
    end
    inventory(c,f,a.slots)
end

function slots.crosshair(c,s,state)
    if s.weapon.exclusive_cursor or not s.vitals.alive then return end
    local hit = s.vitals.hit_confirm or {}
    local alpha = hit.active and (hit.alpha or 1) or state.confirm and clamp(1-(s.time_ms-state.confirm)/150) or 0
    local target = s.weapon.hostile_target
    for _,layer in ipairs(data.cursor) do
        local color = layer[2]
        local t = math.max(target and .35 or 0,alpha)
        local col = {color[1]+(1-color[1])*t,color[2]*(1-.65*t),color[3]*(1-.8*t),color[4]}
        image(c,W/2-16,H/2-16,32,32,layer[1],col)
    end
end

-- SnapMap can supply several simultaneous objectives. Stretch the two
-- centre panels, retaining the corner mirrors and the retail title bands.
local function frame(c,kind,x,y,width,height,tint,age)
    local tip = kind=="tipWindow"
    local track = sample(kind,age or 800)
    local names = tip and {"TipPopBg2T","TipPopBg2TR","TipPopBg2B","TipPopBg2BR"}
        or {"PopBg2T","PopBg2TL","PopBg2B","PopBg2BL"}
    local edge = math.min(height/4,math.abs(win[names[2]].rect[3]))
    local base = tint or white
    for i,name in ipairs(names) do
        local row = win[name]
        local cap = i%2==0
        local offset = cap and (tip and width-edge or 0) or (tip and 0 or edge)
        local u,v = row.mirror_x and 1 or 0,row.mirror_y and 1 or 0
        local col = track[name:lower().."::matcolor"] or row.matcolor
        image(c,x+offset,y+(i>2 and height/2 or 0),cap and edge or width-edge,height/2,
              data.materials[row.background][1].material,fade(base,col[4]),{u,v,1-u,1-v})
    end
    if tip then
        local row = win.TipPopBg1MM
        image(c,x,y+2,width-edge,height-4,data.materials[row.background][1].material,fade(base,.5))
        for yy=3,height-3,3 do c:rect(x,y+yy,width-edge,.5,fade(base,.085)) end
    else
        for i=1,2 do
            local row = win["ObjTitleBG"..i]
            c:rect(x+row.rect[1],y+(i==1 and 4 or height-10),width-10,row.rect[4],row.backcolor)
        end
    end
end

local function clock(ms)
    local secs = math.ceil(math.max(0,ms)/1000)
    return string.format("%d:%02d",secs//60,secs%60)
end

local function objective_value(row)
    if nonempty(row.formatted_value) then return row.formatted_value end
    if row.remaining_ms then return clock(row.remaining_ms) end
    if row.current then
        return row.goal and row.goal>0 and number(row.current).." / "..number(row.goal) or number(row.current)
    end
end

function slots.objectives(c,s,state)
    local o,f = s.objectives or {},state.frame
    local rows,main = {},o.main or {}
    local height = 26
    local function add(row)
        rows[#rows+1]=row
        height=height+18+(nonempty(row.sub_text) and 12 or 0)
    end
    if main.active then
        if nonempty(main.sub_text) then add({text=main.sub_text}) end
        for _,row in ipairs(o.subs or {}) do add(row) end
    end
    for _,row in ipairs(o.items or {}) do add(row) end
    if o.capture and o.capture.active then
        local cap = o.capture
        add({text=cap.contested and "CONTESTED" or "CAPTURE",color=cap.contested and warn or accent,
             formatted_value=number(100*clamp(cap.progress)).."%",has_bar=true,progress=cap.progress})
    end
    if not main.active and #rows==0 then return end
    local x,y = win.ObjPopBox.rect[1],42
    local scale = math.min(1,330/height)
    local age = f.time-(state.objective_time or 0)
    frame(c,"animNewUp",x,y,W-x,height*scale,nil,age)
    for _,name in ipairs({"Obj1Glow1","Obj1Glow2","Obj2Glow1","Obj2Glow2"}) do
        label(c,f,name,nil,x,y+4,sample(name,f.time).forecolor)
    end
    text(c,x+29,y+4,main.active and main.title or data.strings[win.ObjNew.text],
         "d3_bank",win.ObjTitle.textscale,warn,"left",146)
    y=y+21
    for _,row in ipairs(rows) do
        local col = row.completed and accent or row.color or primary
        local value = objective_value(row)
        local left = x+12
        if row.icon_material then
            image(c,left,y,13,13,engine_icon(row.icon_material),col)
            left=left+16
        end
        text(c,left,y,row.text,"d3_default",.23*scale,col,"left",W-left-(value and 79 or 10))
        text(c,W-10,y,value,"d3_micro",.21*scale,col,"right",66)
        if nonempty(row.sub_text) then
            y=y+12*scale
            text(c,left,y,row.sub_text,"d3_an",.19*scale,primary,"left",W-left-12)
        end
        if row.has_bar or row.mode=="health" or row.mode=="resource" or (row.goal or 0)>0 then
            local ratio = clamp(row.progress or (row.current or 0)/math.max(1,row.goal or 0))
            local w = W-left-12
            c:rect(left,y+11*scale,w*ratio,4*scale,fade(accent,.24))
            c:bar(left,y+12*scale,w,2*scale,ratio,accent,bg)
        end
        y=y+18*scale
    end
end

local function marker(c,p)
    if (p.visible_only and p.occluded) or p.alpha==0 then return end
    -- Canvas converts ui.world_to_screen's pixels into the centred safe
    -- frame. The snapshot already includes the point's vertical offset.
    local sx,sy,visible = c:world_to_screen({x=p.x,y=p.y,z=p.z})
    local cx,cy = W/2,H/2
    local x,y = sx or cx,sy or H
    local tint = fade(p.color or accent,p.alpha or 1)
    local off = not sx or visible==false or x<0 or x>W or y<0 or y>H
    if off then
        if not p.show_offscreen then return end
        local dx,dy = x-cx,y-cy
        if dx==0 and dy==0 then dy=1 end
        local mag = math.sqrt(dx*dx+dy*dy)
        local length = math.max(math.abs(dx)/(cx-26),math.abs(dy)/(cy-39))
        x,y = cx+dx/length,cy+dy/length
        dx,dy = dx/mag,dy/mag
        for i=-1,1,2 do
            c:line(x+16*dx,y+16*dy,x+10*dx-i*dy*5,y+10*dy+i*dx*5,1.6,tint)
        end
    end
    for i=-1,1,2 do
        for j=-1,1,2 do
            c:line(x+i*9,y+j*9,x+i*5,y+j*9,1,tint)
            c:line(x+i*9,y+j*9,x+i*9,y+j*5,1,tint)
        end
    end
    image(c,x-7,y-7,14,14,engine_icon(p.icon_material),tint)
    local caption = p.label
    if caption and caption:lower() == "poi text." then caption = nil end
    text(c,x,y-23,caption,"d3_bank",.17,tint,"center",math.min(100,x*2,W*2-x*2))
    if p.show_distance then text(c,x,y+11,number(p.distance_m).."M","d3_micro",.18,tint,"center") end
end

function slots.poi(c,s)
    for _,p in ipairs(s.pois or {}) do marker(c,p) end
end

function slots.match(c,s,state)
    local m = s.match or {}
    local corners = m.corners or {}
    for _,pos in ipairs({{"top_left",4,4},{"top_right",W-164,4},{"bottom",W/2-80,4}}) do
        local corner = corners[pos[1]]
        if corner and corner.active then
            local x,y,col = pos[2],pos[3],corner.color or accent
            frame(c,"tipWindow",x,y,160,30,col)
            text(c,x+7,y+8,nonempty(corner.label) or corner.kind_name,"d3_bank",.20,col,"left",83)
            text(c,x+149,y+6,nonempty(corner.value) or corner.numeric,"d3_micro",.27,white,"right",56)
        end
    end
    if m.countdown and m.countdown.active then
        local cy = (corners.bottom and corners.bottom.active) and 38 or 12
        frame(c,"tipWindow",270,cy,100,34,warn)
        text(c,W/2,cy+3,math.ceil(m.countdown.remaining_ms/1000),"d3_micro",.53,warn,"center")
    end
end

-- Apply gui/wav's centre scale, scroll and texture scale in stage order.
local function waveform(c,f,name,x,y)
    local row = win[name]
    local r,t = row.rect,f.time/1000
    local l,top = x+r[1],y+r[2]
    local dx = .5*r[4]*(row.shear and row.shear[2] or 0)
    local dy = .5*r[3]*(row.shear and row.shear[1] or 0)
    local points = {l-dx,top-dy,l+r[3]-dx,top+dy,l+r[3]+dx,top+r[4]+dy,l+dx,top+r[4]-dy}
    for _,stage in ipairs(data.materials[row.background]) do
        local u,v,s,b = 0,0,row.matscalex or 1,1
        for _,op in ipairs(stage.transforms) do
            if op[1]=="centerscale" then
                local key,rate = op[3]:match("(%w+)%[time %* ([%d.]+)%]")
                local scale = curve(key,t*tonumber(rate))
                v,b = .5-.5*scale,.5+.5*scale
            elseif op[1]=="scroll" then
                local scroll = t*tonumber(op[2]:match("%* ([%d.]+)"))%1
                u,s=u+scroll,s+scroll
            elseif op[1]=="scale" then
                u,s=u*tonumber(op[2]),s*tonumber(op[2])
            end
        end
        c:quad(points,row.matcolor,{material=stage.material,uv={u,v,s,b}})
    end
end

local character = utf8.charpattern
local function reveal(tx)
    local message = tx.message or ""
    if not tx.encrypted then return message end
    local fraction = clamp((tx.elapsed_ms or 0)/math.max(1,(tx.duration_ms or 0)*.75))
    if fraction>=1 then return message end
    local pattern = tx.decryption_mode=="word" and "%S+%s*"
        or tx.decryption_mode=="sentence" and "[^.!?]+[.!?]*%s*" or character
    local parts = {}
    for part in message:gmatch(pattern) do parts[#parts+1]=part end
    return table.concat(parts,"",1,math.floor(#parts*fraction)).."_"
end

local function scroll(c,x,y,str,width,time)
    if not nonempty(str) then return end
    local opts = {font="d3_default",scale=.22,proportional=true}
    local length = c:measure(str,opts)
    if length>width then
        -- The API has no scissor. Slide a UTF-8 character window instead
        -- of letting the text run across neighbouring plates.
        local chars = {}
        for ch in str:gmatch(character) do chars[#chars+1]=ch end
        local count = math.max(1,math.floor(#chars*width/length))
        local timing = win.RadioWin2Scroll1.events[1].commands[1]
        local t = (time or 0)%timing.ms/timing.ms
        local first = 1+math.floor(t*(#chars-count))
        str=table.concat(chars,"",first,first+count-1)
    end
    text(c,x,y,str,opts.font,opts.scale,white,"left",width)
end

local function broadcast(c,f,id,dy,speaker,subtitle,time,air)
    local audio = id=="AudioWin"
    local box = win[id].rect
    local x,y = box[1],box[2]+dy
    local width
    if audio then
        x=events.audioLogUp[2].value[1]
    else
        local open = tween(radio_in,time or radio_in.ms)
        width=open[3]
        if air then
            local pos=tween(radio_up,f.time-air)
            x,y=pos[1],pos[2]
        end
    end
    for i=1,2 do plate(c,f,id.."BG"..i,x,y,nil,width) end
    waveform(c,f,audio and "AudioWaveForm" or "DDWaveForm",x,y)
    local r = win[id.."2"].rect
    local name = win[id.."2Scroll1"]
    local dx = x+r[1]
    text(c,dx,y+r[2],speaker,"d3_bank",name.textscale,name.forecolor,"left",r[3],name.shear)
    scroll(c,audio and dx+50 or dx+105,y+(audio and -4 or 0),subtitle,audio and 178 or 136,time)
end

local function ticker(c,f,comms,state)
    local list = {}
    local function add(row,age)
        if age and age>=0 and age<pickup_life then list[#list+1]={row=row,age=age} end
    end
    for _,p in ipairs(comms.pickups or {}) do add(p,p.age_ms) end
    for _,k in ipairs(comms.kills or {}) do add(k,k.age_ms) end
    for i,t in ipairs(comms.ticker or {}) do
        if (t.remaining_ms or 0)>0 then add(t,math.max(200+i,pickup_life-t.remaining_ms)) end
    end
    for _,entry in ipairs(state.feed) do
        local ev = entry.row
        local duplicate = false
        for _,p in ipairs(list) do
            if (ev.text and p.row.text==ev.text or ev.victim and p.row.victim==ev.victim)
                and math.abs(p.age-(f.time-entry.time))<250 then duplicate=true end
        end
        if not duplicate then add(ev,f.time-entry.time) end
    end
    table.sort(list,function(a,b) return a.age<b.age end)
    for i=1,math.min(5,#list) do
        local row,age = list[i].row,list[i].age
        local group = "ItemPickup"..i
        local track = sample(group,age)
        local rect = i==1 and track.rect or tween(pickup_moves[i],list[i-1].age)
        local x,y = rect[1],rect[2]+f.feed_offset
        local name = "ItemText"..i
        local col = track[name:lower().."::forecolor"]
        local shadow = track[name:lower().."bg::forecolor"]
        local msg = row.text or ((row.victim or "").." +"..number(row.points or row.xp))
        local item = data.pickups[row.item_decl] or {}
        local stages = data.materials[item.icon]
        local mat = engine_icon(row.icon) or stages and stages[1].material
        image(c,x,y-4,18,14,mat,col)
        label(c,f,name.."BG",msg,x,y,shadow,120)
        label(c,f,name,msg,x,y,col,120)
    end
end

function slots.comms(c,s,state)
    local m,f = s.comms or {},state.frame
    local tx = m.transmission or {}
    local n=0
    for _,sp in ipairs(m.speakers or {}) do
        broadcast(c,f,"AudioWin",f.audio_offset-26*n,nonempty(sp.label) or sp.kind,sp.subtitle,sp.elapsed_ms)
        n=n+1
    end
    if m.voice_comm and m.voice_comm.active then
        broadcast(c,f,"AudioWin",f.audio_offset-26*n,m.voice_comm.speaker,nil,f.time)
    end
    if tx.active then
        broadcast(c,f,"RadioWin",0,nonempty(tx.speaker) or tx.face_name,reveal(tx),tx.elapsed_ms,state.air)
    end
    local top_left_on = s.match and s.match.corners and s.match.corners.top_left and s.match.corners.top_left.active
    local y = top_left_on and 40 or 8
    local function notice(title,lines,col,icon,age)
        local clean = {}
        for _,line in ipairs(lines) do if nonempty(line) then clean[#clean+1]=line end end
        local h = math.max(icon and 38 or 28, 26+13*#clean)
        frame(c,"tipWindow",4,y,256,h,col,age)
        local x = icon and 44 or 12
        image(c,10,y+4,30,30,icon,white)
        text(c,x,y+6,title,"d3_bank",.21,col or warn,"left",250-x)
        for i,line in ipairs(clean) do text(c,x,y+7+13*i,line,"d3_default",.21,primary,"left",250-x) end
        y=y+h+4
    end
    if m.popup and m.popup.active then notice(m.popup.message,{},nil,nil,m.popup.elapsed_ms) end
    local codex = m.codex_banner
    if codex and codex.active and not codex.modal_open then
        local icon = engine_icon(codex.image) or data.materials[win.NewPDAIcon.background][1].material
        notice(nonempty(codex.header) or data.strings[win.NewPDA.text],{codex.title,codex.subtitle},nil,icon)
    end
    local a = m.callout
    if a and a.active then notice(a.header,{a.subheader or "",a.text},a.color) end
    ticker(c,f,m,state)
end

hud.register_theme("doom3_visor", {
    virtual_size={W,H}, safe_frame_16_9=true,
    safe_insets={top=0,bottom=0,left=0,right=0},
    tokens={font="d3_micro",heading_font="d3_bank",accent=accent,primary=primary,warn=warn,danger=danger,bg=bg},
    init=init, update=update, on_event=on_event, slots=slots,
})
