package.path = "scripts/lib/?.lua"
local theme,state,s = nil,{},{}
local calls = {}
local frame = {width=640,height=480,scale=2,h={width=1920,height=960}}
local function log(kind,x,y,w,h,material,tint,uv)
    assert(tint and type(tint[4])=="number" and tint[4]>=0 and tint[4]<=1)
    if material and type(material)=="string" then
        local file = assert(io.open("materials/"..material..".decl","r"))
        file:close()
    end
    local rec = {kind=kind,x=x,y=y,w=w,h=h,mat=material,tint=tint,uv=uv}
    calls[#calls+1]=rec
    return rec
end
function frame:image(...) return log("image",...) end
function frame:image_rot(x,y,w,h,angle,...)
    log("rot",x,y,w,h,...).angle=angle
end
function frame:quad(pts,col,opts)
    assert(#pts==8 and (#opts.uv==4 or #opts.uv==8))
    log("quad",pts[1],pts[2],0,0,opts.material,col,opts.uv).pts=pts
end
function frame:text(x,y,str,opts)
    assert(opts.font and opts.scale and type(str)=="string")
    local rec=log("text",x,y,0,0,nil,opts.color)
    rec.text,rec.opts=str,opts
end
function frame:rect(x,y,w,h,col) log("rect",x,y,w,h,nil,col) end
function frame:bar(x,y,w,h,ratio,col) log("bar",x,y,w,h,nil,col).ratio=ratio end
function frame:line(x,y,u,v,t,col) log("line",x,y,u,v,nil,col) end
function frame:outline(x,y,w,h,t,col) log("outline",x,y,w,h,nil,col) end
function frame:anchor(where) assert(where=="center") return 320,240 end
function frame:measure(str,opts) return #str*32*opts.scale,48*opts.scale end
local function find(key,value,which)
    for _,r in ipairs(calls) do
        if r[key]==value and (not which or which(r)) then return r end
    end
end
local function text(str,fn) return assert(find("text",str,fn),"missing text "..str) end
local function approx(a,b) assert(math.abs(a-b)<.0001,tostring(a).." vs "..tostring(b)) end
local callback
ui = {hud_state=function() return s end,
      world_to_screen=function(x,y,z) if z>0 then return x,y,x<1920 end end}
on = {hud_event=function(name,fn) callback=fn end}
function uses(path) assert(path=="scripts/huds/doom3_visor_data.lua") end
function owns(path) assert(path=="player_huds/doom3_visor") end
package.loaded.hud={register_theme=function(id,spec)
    assert(id=="doom3_visor" and spec.virtual_size[1]==640 and spec.virtual_size[2]==480 and spec.safe_frame_16_9)
    theme=spec
    spec.init(state)
    on.hud_event(id,function(ev) spec.on_event(ev,ui.hud_state(),state) end)
end}
dofile("scripts/huds/doom3_visor.lua")
local d=dofile("scripts/huds/doom3_visor_data.lua")
local w=d.layouts[d.active].windows
local function mat(name) return d.materials[w[name].background][1].material end
local function drawn(name,pred)
    return assert(find("mat",mat(name),pred),"missing window "..name)
end
local function paint(t,slot)
    calls={}
    s.time_ms=t
    theme.update(.016,ui.hud_state(),state)
    theme.slots[slot or arg[1]](frame,s,state)
end
local function slope(str,v)
    local r=text(str)
    assert(r.opts.font=="d3_micro")
    approx(r.opts.shear_x,-v)
    assert(r.opts.shear_y==nil)
end
local icon = {} -- a resolved native material is opaque to the theme
function native(name) return {name=name} end
function frame:world_to_screen(pos)
    local x,y,visible=ui.world_to_screen(pos.x,pos.y,pos.z)
    if x then return x/self.scale-160,y/self.scale,visible end
end
s.vitals={health=100,armor=80,alive=true,stamina=.5,keys={},hazards={}}
s.weapon={decl="stock",mode="pool",count=60,title="Rifle",icon=icon}
s.comms={}
local tests={}
function tests.vitals()
    local v=s.vitals
    v.keys={cards={red=1,blue=2},skulls={green=1,yellow=1,gray=3},security={show=true}}
    v.hazards={active=true,warning=.75}
    v.powerups={{name="HELLTIME",fraction=.5,remaining_ms=6000,icon=icon}}
    paint(0)
    local r=drawn("StaminaImage",function(p) return p.x==5 end)
    approx(r.w,66.5) approx(r.uv[3],.5)
    slope("100",-.33) slope("80",-.30)
    paint(100)
    drawn("AirWinBG1",function(p) return p.uv[2]==1 and p.w==64 end)
    paint(200)
    text("25") text("Oxygen-") text("HELLTIME") text("6")
    text("ID") text("ID2") text("SK3")
    paint(300)
    text(d.strings["#str_02032"])
    v.health,v.armor,v.stamina=58,2,1
    paint(400)
    local function flash(r) return r.tint[1]==1 and r.tint[2]==1 end
    for _,name in ipairs({"ArmorFlash","HealthFlash"}) do approx(drawn(name,flash).tint[4],1) end
    approx(drawn("Border_2",function(p) return p.tint[3]==0 and p.tint[1]>0 end).tint[4],.27)
    paint(600)
    approx(drawn("HealthFlash",flash).tint[4],.5)
    paint(800)
    assert(not find("mat",mat("ArmorFlash"),flash))
    v.health=22
    paint(900)
    text("22",function(p) return p.opts.color[1]==1 end)
    drawn("Border_1",function(p) return p.tint[1]==.8 end)
    v.alive=false
    paint(1000) paint(1100)
    text("BIOSIGNAL LOST",function(p) return p.opts.font=="d3_bank" end)
end
function tests.weapon()
    paint(0)
    text("60")
    s.weapon.infinite=true
    s.weapon.heat=.3
    paint(200)
    text("---")
    drawn("StaminaImage",function(p) return p.x>400 and p.uv[1]==.3 end)
    s.weapon={mode="magazine",decl="mods/test0001/weapon/player/d3_pistol",clip=8,reserve=106,icon=icon,title="Pistol",
              aux={kind="meter",value=.8,state="danger",count=3,max=4},
              slots={{owned=true,equipped=true,icon=icon},{owned=false}}}
    paint(300)
    slope("8",.33) slope("106",.40)
    text("Pistol")
    assert(drawn("WeapIcon3").w==32 and d.weapon_icons.d3_soulcube[1]=="base")
    local r=drawn("BorderLABottom",function(p) return p.tint[1]==1 end)
    assert(r.w==241 and r.uv[1]==1 and r.uv[3]==0)
    assert(drawn("BgLA").w==256 and drawn("BgLA").uv[1]==1)
    drawn("Weapon11",function(p) return p.y==471 end)
    s.weapon.reserve=110
    paint(400)
    drawn("AmmoFlash2",function(p) return p.tint[4]==.6 end)
    paint(800)
    assert(not find("mat",mat("AmmoFlash2"),function(p) return p.tint[1]==1 end))
    s.weapon={mode="pool",decl="grenade",count=3,extra={grenade=true},aux={value=.6,state="warn"}}
    paint(1000)
    drawn("ScanLineLAG") drawn("BorderLAGrenades") text("3")
    s.weapon={mode="heat",decl="m2",title="M2 Flamethrower",heat=.85,overheated=true}
    paint(1100)
    text("85") text("OVER")
    s.weapon.overheated=false
    paint(1200) text("HEAT")
    s.weapon={mode="charge",decl="cube",charges=2,max_charges=5,extra={soulcube=true},progress=.4,ready=false}
    paint(1250) paint(1450)
    local partial=drawn("CubePulse2").tint[4]
    s.weapon.charges,s.weapon.progress,s.weapon.ready=5,1,true
    paint(1500) paint(1700)
    text("5") drawn("CubePulse1") assert(drawn("CubePulse2").angle~=0)
    assert(drawn("CubePulse2").tint[4]>partial)
    s.weapon={mode="charge",decl="artifact",active=true,charges=2,max_charges=3,extra={artifact=true,active_tier=2}}
    paint(2000) paint(2150)
    text("2") text("3") drawn("Stone2Pulse1")
    assert(find("mat",d.materials["guis/assets/hud/icons/artifact_tablet"][1].material))
    s.weapon={mode="none",decl="saw",icon=icon}
    paint(2400)
    assert(find("mat",icon) and not find("text","0"))
end
function tests.abilities()
    s.vitals.equipment={available=true,name="FRAG",icon=icon,charges=2,progress=.65}
    s.abilities={{label="DASH",progress=.75,bind_hint="E"}}
    paint(100)
    text("FRAG") text("DASH") text("E") text("2")
    assert(find("ratio",.65) and find("ratio",.75) and find("mat",icon))
end
function tests.crosshair()
    paint(0)
    assert(#calls==4 and calls[1].x==304 and calls[1].y==224 and calls[1].w==32)
    local g=calls[1].tint[2]
    callback({kind="hit_confirmed",time_ms=20})
    paint(40)
    assert(calls[1].tint[2]<g)
    s.weapon.exclusive_cursor=true
    paint(100)
    assert(#calls==0)
end
function tests.objectives()
    s.objectives={main={active=true,title="LAB",sub_text="Floor 2"},
       subs={{text="Switch",current=1,goal=2,progress=.5}},
       items={{mode="plain",text="Enter",icon_material=icon},{mode="timer",text="Wait",remaining_ms=74000},
              {mode="counter",text="Kills",current=4,goal=5},{mode="health",text="Boss",progress=.7},
              {mode="resource",text="Cells",formatted_value="33%",has_bar=true,progress=.33}},
       capture={active=true,contested=true,progress=.25}}
    paint(0) paint(500)
    for _,name in ipairs({"LAB","Floor 2","Switch","Enter","1:14","4 / 5","Boss","33%","CONTESTED","25%"}) do text(name) end
    assert(find("ratio",.7) and find("ratio",.25) and find("mat",icon))
    drawn("PopBg2TL",function(r) return r.uv[1]==1 end)
end
function tests.poi()
    s.pois={{x=960,y=480,z=1,show_distance=true,distance_m=23.7,icon_material="guis/stock/point"},
            {x=2220,y=480,z=1,show_offscreen=true,label="EDGE"},
            {x=2220,y=50,z=1,label="HIDDEN"},
            {x=900,y=100,z=1,visible_only=true,occluded=true,label="BLOCKED"},
            {x=0,y=0,z=-1,show_offscreen=true,label="REAR"}}
    paint(0)
    local mark=find("kind","image")
    assert(text("24M").x==320 and mark.y==233 and mark.mat.name=="guis/stock/point")
    assert(text("EDGE").x==614 and text("REAR").y>240)
    assert(not find("text","HIDDEN") and not find("text","BLOCKED"))
    for _,r in ipairs(calls) do assert(r.x>=0 and r.x<=640 and r.y>=0 and r.y<=480) end
end
function tests.match()
    s.match={corners={top_left={active=true,label="Team",value="42",color={1,.2,.1,1}},
        top_right={active=true,label="Par",value="2:25"},bottom={active=true,label="Score",numeric=777}},
        countdown={active=true,remaining_ms=3300}}
    paint(0)
    text("Team") text("42") text("2:25") text("777") text("4")
    drawn("TipPopBg2T",function(r) return r.tint[2]==.2 end)
end
function tests.comms()
    local tx={active=true,encrypted=true,speaker="Radio",elapsed_ms=1500,duration_ms=4000,message="One. Two."}
    s.comms={speakers={{label="VEGA",subtitle="Online"}},voice_comm={active=true,speaker="FACILITY"},
        transmission=tx,popup={active=true,message="Hello"},callout={active=true,header="Sector",text="North"},
        codex_banner={active=true,title="Entry"},pickups={{text="Shells",age_ms=250,icon=icon}},
        ticker={{text="Found",remaining_ms=900}},kills={{victim="Imp",points=20,age_ms=500}}}
    for mode,msg in pairs({letter="One._",word="One. _",sentence="One. _"}) do
        tx.decryption_mode=mode
        paint(400)
        text(msg)
        assert(not find("text",tx.message))
    end
    for _,str in ipairs({"VEGA","Online","FACILITY","Radio","Hello","Sector","North","Entry","Found","Shells","Imp +20"}) do text(str) end
    drawn("RadioWinBG1") drawn("AudioWinBG2")
    local wave=d.materials["gui/wav"][2].material
    local uv=find("mat",wave).uv
    s.comms.codex_banner.modal_open=true
    tx.elapsed_ms=3500
    paint(750)
    assert(not find("text","Entry"))
    text(tx.message)
    assert(find("mat",wave).uv[1]~=uv[1] and find("mat",wave).uv[2]~=uv[2])
end
function tests.events()
    paint(0,"vitals")
    callback({kind="damage_taken",time_ms=10,hp_loss=30,armor_loss=5,ouch=true,has_yaw=true,yaw_deg=60})
    s.vitals.health=70
    paint(50,"vitals")
    assert(find("mat",d.materials.leftslash[1].material).angle==-60)
    assert(find("mat",d.materials.armorvieweffect[1].material))
    assert(find("mat",d.materials["textures/decals/tunnel"][1].material))
    s.vitals.damage_indicators={{has_yaw=true,yaw_deg=-50,alpha=.4,hp_loss=1,age_ms=50}}
    paint(80,"vitals")
    local hit=find("mat",d.materials.rightsmack[1].material)
    assert(hit.angle==50 and hit.tint[4]==.4 and hit.x>170)
    callback({kind="pickup",text="Cells",time_ms=60})
    paint(500,"comms") text("Cells")
    paint(2000,"comms") assert(not find("text","Cells"))
end
assert(tests[arg[1]])()
