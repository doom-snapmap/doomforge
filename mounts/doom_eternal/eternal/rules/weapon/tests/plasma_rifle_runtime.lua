-- Drive the actual entry script through the same public hooks used in a map.
local script = assert(arg[1])
local key = "mods/bench/weapon/player/plasma_rifle"
local clock, ply, targets, hooks, sounds, timers, fx, emitters, swaps, shots, draws
local maxima, blocked, allowed, friendly, angle, args, hidden, paint
local remote, remote_handler, net_peer = false, nil, 0
local prefix = "eternal_plasma_rifle_microwave_beam/"
function now() return clock end
function decl(_, path) return {name=function() return "mods/bench/"..path end} end
player = {local_player=function() return ply end}
physics, render, weapon, entity = {}, {}, {}, {}
function physics.entities_near() return targets end
function physics.trace(_, point, opts) assert(opts.ignore); return (blocked == true or blocked == point.x) and {fraction=.5} or nil end
function after(delay, handler) timers[#timers+1] = {clock+delay, handler} end
local function play_sound(ent, name) sounds[#sounds+1] = {ent, name} end
function render.stop_effect(ent) ent:remove() end
function weapon.radius_damage(_, name, who) assert(who == ply); fx[#fx+1] = name end
local function make_entity()
    return {
        play_sound = play_sound, live = true, alive = function(e) return e.live end,
        remove = function(e) e.live = false end,
        draw_ribbon = function(e, points, color)
            assert(e.live and #points > 1 and #color == 4)
            draws.ribbons = draws.ribbons + 1
            draws.paths[#draws.paths+1] = points
        end,
    }
end
function render.play_effect(host, condition, axis)
    if type(host) == "string" then
        if host:find("/heat_blast_") then assert(condition.z == 60 and axis.x == 1) end
        fx[#fx+1] = host
        return make_entity()
    end
    fx[#fx+1] = condition
end
function entity.spawn(name, point)
    assert(name:match("^plasma_rifle/microwave_"))
    local e = make_entity()
    emitters[#emitters+1] = e
    return e
end
function weapon.explode(_, damage, effect, who)
    assert(who == ply)
    fx[#fx+1], fx[#fx+2] = damage, effect
    return make_entity()
end
function require(name)
    if name == "plasma_rifle" then
        return assert(loadfile((script:gsub("main%.lua$", "lib/plasma_rifle.lua"))))()
    end
    assert(name == "weapon_hud")
    return {hide_reticle = function(owner, value)
    assert(owner == "plasma_rifle"); hidden = value
end} end

function owns(root) assert(type(root) == "string" and root ~= "") end

local function load()
    clock, targets, hooks, sounds, timers, fx, emitters, swaps, shots = 0, {}, {}, {}, {}, {}, {}, {}, {}
    maxima, blocked, allowed, friendly, angle = 100, false, true, false, 0
    draws = {ribbons=0, paths={}}
    ply = {
        play_sound=play_sound, weapon=key, ammo=100, charge=0, actions={}, parms={}, alive=function(p) return p.live ~= false end,
        active_weapon=function(p) return p.weapon end,
        hands_play_action=function(p, action) p.actions[#p.actions+1] = action; return true end,
        hands_state=function() return {node="idle"} end,
        weapon_prop=function(_, name) assert(name=="enable_mod_switching"); return allowed end,
        swap_weapon_variant=function(p, w, opts) assert(opts.take_old and opts.preserve_ammo and opts.instant)
            swaps[#swaps+1] = opts; p.weapon = "mods/bench/"..w; return true end,
        weapon_state=function(p) return {weapon=p.weapon, charge=p.charge, charge_state=p.charge_state} end,
        weapon_muzzle_pos=function() return {x=0,y=0,z=60}, {x=1,y=0,z=0} end,
        run_event=function(_, e) assert(e=="getViewPos"); return {x=0,y=0,z=72} end,
        view_angle_to=function(_, point, eye) assert(eye); return angle end,
        weapon_ammo=function(p, which) assert(which=="clip"); return p.ammo end,
        set_weapon_ammo=function(p, a, which) assert(which=="clip"); p.ammo=a; return true end,
        weapon_set_render_parm=function(p, name, value)
            assert(#value==4)
            p.parms[name] = value
            return true
        end,
    }
    on = setmetatable({}, {__index=function(_, hook)
        return function(k, fn)
            if hook == "map_end" then hooks[hook] = k
            else hooks[k] = fn end
        end
    end})
    net = {is_client=function() return remote end, is_multiplayer=function() return remote end,
           local_peer=function() return net_peer end, player_peer=function() return net_peer end,
           on=function(_, fn) remote_handler=fn end}
    assert(loadfile(script))()
end

local function target(hp, dist)
    local e = make_entity()
    e.hp, e.health = hp, function(v) return v.hp end
    e.max_health = function() return maxima end
    e.monster_type=function() return "AI_MONSTER_IMP" end
    e.off_limits=function() return false end
    e.position=function() return {x=dist or 400,y=0,z=0} end
    e.bounds=function() return {x=-16,y=-16,z=0}, {x=16,y=16,z=100} end
    e.relations=function(v) return (v.friendly or friendly) and {{entity=ply, emotion="friendly"}} or {} end
    e.request_pain=function(v, reaction)
        assert(reaction=="PAIN_STUN" or reaction=="PAIN_FALTER")
        v.pain = reaction
    end
    e.damage_hit=function(v, hit)
        assert(hit.attacker==ply and hit.from==ply)
        shots[#shots+1] = hit
        v.hp = math.max(0, v.hp-hit.amount)
        v.live = v.hp>0
        return true
    end
    targets[#targets+1] = e
    return e
end
local function input(t, buttons)
    clock = t
    for i=#timers,1,-1 do
        if timers[i][1] <= t+.000001 then local event = table.remove(timers,i);event[2]() end
    end
    buttons = buttons or {}
    local cmd = {forward=100, right=-100, pressed=function(_, k) return buttons[k] end, held=function(_,k) return buttons[k] end,
                 set_button=function(_,k) buttons[k]=true end,
                 clear_button=function(_,k) buttons[k]=nil end}
    hooks.eternal_pr_input(ply, cmd)
    return buttons, cmd
end
local function hud()
    paint = {}
    hooks.eternal_pr_hud({width=3840,height=2160,image_rot=function(_,_,w,h,_,name,_,uv)
        paint[name] = {w,h,uv}
    end})
    return paint
end
local function aim(t, fire)
    return input(t,{ZOOM=true,ALTFIRE=true,ATTACK1=fire})
end
local function has(list, value)
    for _, v in ipairs(list) do if v==value then return true end end
end

load()
input(0,{SPRINT=true})
assert(#swaps==0, "stock is locked")
ply.weapon=key.."_heat_blast"; allowed=false
input(.4,{SPRINT=true})
assert(#swaps==0 and #sounds==0)
allowed=true
input(.8,{SPRINT=true})
assert(ply.weapon==key.."_microwave_beam" and swaps[1].action==prefix.."generic_unhide_mod_select")
assert(#sounds==1 and sounds[1][1]==ply and sounds[1][2]=="play_plasma_mod_swap_1")
input(.9,{SPRINT=true})
assert(#sounds==1)
input(1.2,{SPRINT=true})
assert(ply.weapon==key.."_heat_blast")
assert(#sounds==2 and sounds[2][1]==ply and sounds[2][2]=="play_plasma_mod_swap_2")
ply.weapon="mods/other/weapon/player/plasma_rifle_heat_blast"
input(2,{SPRINT=true});hud()
assert(#swaps==2 and #sounds==2 and not hidden, "same basename in another mod")
ply.weapon="weapon/player/plasma_rifle";hud();assert(not hidden)

load()
ply.weapon=key.."_heat_blast_mastered"
input(0,{SPRINT=true})
assert(ply.weapon==key.."_microwave_beam_mastered" and #sounds==1 and sounds[1][2]=="play_plasma_mod_swap_1")
input(.4,{SPRINT=true})
assert(ply.weapon==key.."_heat_blast_mastered" and #sounds==2 and sounds[2][2]=="play_plasma_mod_swap_2")
ply.swap_weapon_variant=function() return false end
input(.8,{SPRINT=true})
assert(#sounds==2, "rejected action cannot play its cue")

load()
ply.weapon=key.."_heat_blast_mastered"
ply.charge=.7
input(0)
hooks.eternal_pr_surge(ply,ply.weapon,{mode="secondary"})
input(.02);assert(#swaps==0, "partial blast cannot enter surge")
assert(sounds[#sounds][2]=="play_plasma_heat_blast_fire_switch_2" and has(fx,"plasma_rifle/heat_blast_2"))
assert(#shots == 0, "tiered effects leave the blast damage native")
ply.charge=1;input(.1)
ply.charge=0 -- detector also sees charge already consumed by host
hooks.eternal_pr_surge(ply,ply.weapon,{mode="secondary"})
assert(#swaps==0,"allow native discharge to finish")
input(.11)
assert(ply.weapon==key.."_power_surge")
input(3.80);assert(#swaps==1)
input(3.87);assert(ply.weapon==key.."_heat_blast_mastered")
ply.charge=.5;local painted=hud()
assert(hidden and painted["reticle/plasma/heat_pip_border_top"])

load()
ply.weapon=key.."_heat_blast_mastered";input(0)
ply.charge=.34;input(.1);input(.11)
ply.charge=.68;input(.2);input(.21)
ply.charge=1;input(.3)
assert(#sounds==2 and sounds[1][2]=="play_plasma_heat_blast_charge_level_1"
    and sounds[2][2]=="play_plasma_heat_blast_charge_level_2")
ply.charge,ply.charge_state=0,5;input(.31)
assert(ply.weapon==key.."_power_surge", "area-only native discharge enters mastery")

load()
ply.weapon=key.."_microwave_beam"
local victim=target(150)
local engine_shots=0
local function native_shot(name, secondary)
    local mode=secondary and "secondary" or "primary"
    if hooks.eternal_pr_surge(ply,name,{mode=mode,fire_mode=secondary and 1 or 0})~=false then
        engine_shots=engine_shots+1
        victim.hp=victim.hp-50
    end
end
local function mouse(t, left, right)
    -- MOUSE2 binds both _zoom and _altfire. Feed the engine the handler's mutated buttons.
    local out=input(t,{ZOOM=right,ALTFIRE=right,ATTACK1=left})
    if out.ALTFIRE or out.ATTACK1 then native_shot(ply.weapon,out.ALTFIRE or out.ZOOM) end
    return out
end
local pressed=mouse(0,false,true)
assert(pressed.ZOOM and not pressed.ALTFIRE,"retain zoom and consume the native altfire bit")
mouse(.8,false,true)
assert(victim.hp==150 and ply.ammo==100 and #shots==0 and engine_shots==0)
mouse(.81,true,true)
assert(victim.hp==140 and ply.ammo==99 and #shots==1 and engine_shots==0)
native_shot(ply.weapon,true)
native_shot("mods/bench/weapon/player/plasma_rifle_secondary_microwave_beam",true)
assert(engine_shots==0,"a pending native beam discharge cannot double-hit the locked demon")
mouse(.82,false,false)
mouse(.9,true,false)
assert(engine_shots==1,"hip-fired primary bolts stay native")

load()
ply.weapon=key.."_microwave_beam_mastered"
target(1000)
local clips, mode = {[0]=3,[1]=150}, 0
ply.weapon_state=function() return {weapon=ply.weapon,fire_mode=mode} end
ply.weapon_ammo=function(_, which) assert(which=="clip"); return clips[mode] end
ply.set_weapon_ammo=function(_, n, which)
    assert(which=="clip"); clips[0], clips[1] = n,n; return true
end
local alternate=input(0,{ALTFIRE=true})
assert(alternate.ZOOM and not alternate.ALTFIRE and clips[1]==3)
mode=1
aim(.25,true);aim(.30,true);aim(.35,true);aim(.40,true)
assert(#shots==3 and clips[0]==0 and clips[1]==0,"the beam shares remaining cells with primary fire")

load()
ply.weapon=key.."_microwave_beam"
local imp=target(70)
local buttons,cmd=aim(0,true)
assert(buttons.ATTACK1==nil and cmd.forward==60 and cmd.right==-60)
aim(.249,true);assert(#shots==0)
aim(.749,true);assert(#shots==0)
aim(.75,true);assert(#shots==1 and imp.hp==60 and ply.ammo==99)
assert(#emitters==3 and draws.ribbons==3 and shots[1].amount==10)
assert(math.abs(hud()["reticle/plasma/microwave_pip_fill_top"][1] - 128*.6) < .001,
       "a previously injured demon's bar must use its full HP")
aim(.81,true);assert(#shots==2)
input(.82);assert(not emitters[1].live and not emitters[2].live and not emitters[3].live)
aim(1,true);angle=31;aim(2,true);assert(#shots==2,"lost field of view")
angle=0;blocked=true;buttons,cmd=aim(3,true)
assert(#shots==2 and cmd.forward==85 and cmd.right==-85,"wall blocked acquisition")
blocked=false;friendly=true;aim(4,true);assert(#shots==2,"no friendly fire")
friendly=false;ply.ammo=0;aim(5,true);aim(6,true);assert(#shots==2,"empty clip")
ply.weapon=key;input(7);hud();assert(hidden)
ply.weapon="weapon/player/pistol";input(7.01);hud();assert(not hidden)

load()
ply.weapon=key.."_microwave_beam_mastered"
local far=target(10,1500)
aim(0,true);aim(.249,true);assert(#shots==0)
aim(.25,true)
assert(#shots==1 and not far.live and shots[1].force_gib)
assert(hooks.eternal_pr_surge(ply,ply.weapon,{mode="primary"})==false,
       "an overload must not release the native trigger before the next input")
assert(has(fx,"damage/player/plasma_rifle_secondary_microwave_small") and has(fx,"plasma_rifle/overload_small"))
assert(not has(fx,"plasma_rifle/overload_small_concussive"))
local neighbor, ally, occluded, outside = target(100,1600), target(100,1700), target(100,1800), target(100,2400)
ally.friendly, blocked = true, 1800
input(.336)
assert(has(fx,"damage/player/plasma_rifle_secondary_microwave_small_concussive") and has(fx,"plasma_rifle/overload_small_concussive"))
assert(neighbor.pain=="PAIN_FALTER" and not ally.pain and not occluded.pain and not outside.pain)

load()
ply.weapon=key.."_microwave_beam";target(10,1500)
aim(0,true);aim(1,true);assert(#shots==0,"base range excludes 1500 units")
targets={};target(10);aim(1.1,true);aim(1.35,true);input(2)
assert(#shots==1 and not has(fx,"plasma_rifle/overload_small_concussive"))
hooks.map_end()
assert(not hidden)

load()
ply.weapon=key.."_microwave_beam"
target(1000)
aim(0,true);aim(.75,true);aim(.8,true)
assert(#ply.actions==1 and ply.actions[1]==prefix.."shootstate_into")
aim(1.42,true);assert(ply.actions[2]==prefix.."shootstate")
input(1.43);assert(ply.actions[3]==prefix.."shootstate_recovery")

load()
ply.weapon=key.."_microwave_beam_mastered"
local first=ply
local second=setmetatable({actions={}}, {__index=first})
local shared=target(1000)
aim(0,true)
ply=second;aim(.01,true)
ply=first;aim(.25,true)
ply=second;aim(.26,true)
ply=first;input(.27)
local function target_sounds(name)
    local count = 0
    for _, event in ipairs(sounds) do
        if event[1]==shared and event[2]==name then count = count+1 end
    end
    return count
end
assert(target_sounds("play_microwave_damage_loop")==1 and target_sounds("stop_microwave_damage_loop")==0)
ply=second;input(.28)
assert(target_sounds("stop_microwave_damage_loop")==1, "the last active channel ends the target sound")

remote=true;load()
assert(not hooks.eternal_pr_input and not hooks.eternal_pr_surge and remote_handler)
ply.weapon=key.."_microwave_beam_mastered"
remote_handler(0,{1,.25})
assert(hud()["reticle/plasma/microwave_pip_fill_top"][1]==32)
remote_handler(0,false)
assert(hud()["reticle/plasma/microwave_pip_fill_top"][1]==32)

-- Verify microwave hum/fire loop stops on holster, organic beam geometry, muzzle FX, and dynamic 1P glow.
remote=false;load()
local function ply_sound_count(name)
    local n = 0
    for _, ev in ipairs(sounds) do
        if ev[1] == ply and ev[2] == name then n = n + 1 end
    end
    return n
end
ply.weapon = key.."_microwave_beam_mastered"
local victim2 = target(1000)
aim(0, false)
assert(ply_sound_count("play_plasma_microwave_idle") == 1)
assert(ply_sound_count("stop_plasma_microwave_idle") == 0)
aim(.3, true)
assert(has(fx, "plasma_rifle/microwave_muzzle"), "channeling spawns Eternal microwave muzzle/exhaust FX")
assert(#draws.paths >= 3, "draws all 3 beam strands")
local outer_path = draws.paths[#draws.paths]
assert(outer_path[1][1] == 0 and outer_path[1][3] == 60, "beam start pinned to muzzle")
assert(outer_path[#outer_path][1] == 400 and outer_path[#outer_path][3] == 50, "beam end pinned to target center")
local max_dev = 0
for idx = 2, #outer_path - 1 do
    local dy = math.abs(outer_path[idx][2])
    if dy > max_dev then max_dev = dy end
end
assert(max_dev > 1.0, "microwave beam has organic wave/helix displacement rather than a flat straight line")
-- The 1P glow drives outsidegun's entity-level channels (gunglow, color, colorscale, highlightparms), not the
-- material decls' static bloom parameters (plasma-rifle-fidelity-fixes R-003).
local p = ply.parms
assert(p.gunglow and p.gunglow[1] == 1 and p.colorscale[1] >= 2.9, "channeling boosts 1P glow")
assert(p.color[3] > p.color[1] and p.highlightparms[4] > 0, "channeling glows cyan-blue with a highlight")

-- Holstering mid-channel must stop BOTH idle hum and fire loops and reset 1P glow.
hooks.eternal_pr_holster(ply, ply.weapon, "weapon/player/pistol")
assert(ply_sound_count("stop_plasma_microwave_idle") == 1, "holster stops persistent microwave idle hum")
assert(ply_sound_count("stop_microwave_beam_fire_loop") == 1, "holster stops microwave fire loop")
assert(ply_sound_count("stop_microwave_mechanical_wheel_spin_loop") == 1, "holster stops wheel spin loop")
local function neutral(q)
    return q.gunglow[1] == 0 and q.colorscale[1] == 1 and q.color[1] == 1 and q.color[3] == 1
        and q.highlightparms[4] == 0
end
assert(neutral(ply.parms), "holster resets 1P glow")

-- Heat Blast charge-up builds the 1P glow to fiery orange-red, Power Surge pulses red-orange.
load()
ply.weapon = key.."_heat_blast_mastered"
ply.charge = 0; input(0)
assert(neutral(ply.parms), "zero charge carries no heat glow")
ply.charge = 1; input(.1)
p = ply.parms
assert(p.gunglow[1] == 1 and p.color[1] > p.color[3] and p.color[1] > p.color[2], "full charge glows hot red-orange")
ply.charge = 0; hooks.eternal_pr_surge(ply, ply.weapon, {mode="secondary"}); input(.15)
assert(ply.weapon == key.."_power_surge")
p = ply.parms
assert(p.gunglow[1] == 1 and p.color[1] == 1 and p.color[1] > p.color[3] and p.highlightparms[4] >= .24,
    "Power Surge glows red-orange")
input(4.0)
assert(ply.weapon == key.."_heat_blast_mastered")
assert(neutral(ply.parms), "leaving Power Surge drops the surge glow")

print("plasma rifle runtime passed")
