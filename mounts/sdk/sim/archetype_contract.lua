-- Exercise inherited parents through their real on.enemy registrations.
return function(W, sdk, check)
  local v, sm = physics.vec3, require("enemy_snapmap")
  local target = W:new_entity({is_player=true, class="idPlayer", pos=v(400,0,0)})
  local function actor(name, class, extra)
    class:bind(name)
    local spec = extra or {}
    spec.def = name
    local e = W:new_entity(spec)
    e._relations = {{entity=target, respect="peer", emotion="hate", awareness="confirmed"}}
    W:call("spawn",e)
    return e
  end
  local function think(e, seconds)
    W.t = W.t + (seconds or 0)
    W:call("think",e,seconds or 0.01)
  end
  local function end_actor(e)
    W:call("death",e,{})
    W:call("remove",e)
  end

  local basic = sdk.ground_class({standoff=50, attacks={
    {kind="melee", range=80, frame=4, fps=10, amount=12, impulse=32,
     animation="punch", duration=0.6, cooldown=0.3},
  }})
  local guard = basic:extend({shield={scale=0.25, half_angle=50}})
  local e = actor("test/guard",guard)
  local other = actor("test/basic",basic)
  think(e)
  check("ground pursues with standoff",e._move_goal and e._move_goal.x == 350)
  local function damage(who, x)
    local hp = who:health()
    who:damage_hit({amount=40, attacker=target, dir=v(x,0,0)})
    return hp-who:health()
  end
  check("shield scoped to subclass",damage(e,-1)==10 and damage(e,1)==40 and damage(other,-1)==40)
  e._direct, e._global = 0.75, 2
  target:set_position(v(70,0,0))
  think(e)
  local hp = target:health()
  think(e,0.29)
  check("melee commits without early hit",e:current_animation()=="punch" and not e._move_goal and target:health()==hp)
  think(e,0.02)
  think(e,0.31)
  check("melee impact scaled once",hp-target:health()==18 and target._last_hit.impulse==32)
  think(e,0.1)
  check("ground cooldown",sdk.state(e).fighter.action==nil)
  think(e,0.22)
  e._path = true
  think(e,0.4)
  check("path cancels queued contact",not sdk.state(e).fighter.action and target:health()==hp-18)
  e._path = false
  think(e,1)
  target:set_team(e:team())
  think(e,0.4)
  check("team switch cancels queued contact",target:health()==hp-18 and not sdk.state(e).target)
  target:set_team("TEAM_ONE")
  end_actor(e)
  check("shield retired",damage(e,-1)==40)
  end_actor(other)

  target:set_position(v(120,0,0))
  local runner = actor("test/runner",sdk.ground_class({attacks={
    {kind="charge",range=200,reach=40,amount=10,windup=0.4,duration=0.5}}}))
  think(runner)
  check("charge closes past standoff",runner._move_goal and runner._move_goal.x==100)
  hp = target:health()
  target:set_position(v(180,0,0))
  think(runner,0.52)
  check("charge misses beyond reach",target:health()==hp and not runner._move_goal)
  think(runner)
  W:call("pain",runner,"PAIN_FALTER",1,target)
  target:set_position(v(20,0,0))
  think(runner,0.42)
  check("interrupted charge cannot hit",target:health()==hp)
  end_actor(runner)

  target:set_position(v(90,0,0))
  local diver = actor("test/diver",sdk.flight_class({attacks={
    {kind="dive",range=220,reach=60,amount=15,windup=0.4,duration=0.6}}}),
    {pos=v(0,0,90),fields={["aiConstants.movement.defaultMovementMode"]="AIMOVEMODE_AIR"}})
  think(diver)
  check("dive targets body altitude",diver._move_goal and diver._move_goal.z==0)
  W:step(0.41,{diver})
  check("dive hits once on arrival",target:health()==hp-15)
  end_actor(diver)

  local n = #W.projectiles
  local mount = actor("test/mount",sdk.stationary_class({
    yaw_limit=50, pitch_limit=25,
    attacks={{kind="projectile", decl="test/bolt", tags={"left","right"},
      range=400, count=2, interval=0.1, windup=0.2, duration=0.5, cooldown=0.1}},
  }))
  for _,p in ipairs({v(-80,0,0),v(80,0,200),v(450,0,0)}) do
    target:set_position(p)
    think(mount,0.4)
    think(mount,0.4)
  end
  check("mount enforces yaw pitch and distance",#W.projectiles==n and not mount._focus)
  local behind = W:new_entity({is_player=true, class="idPlayer", pos=v(-10,0,0)})
  mount._relations[2] = {entity=behind, respect="peer", emotion="hate", awareness="confirmed"}
  target:set_position(v(300,0,0))
  think(mount)
  check("mount prefers a target in its field of fire",mount._focus==target)
  target:set_position(v(100,0,0))
  mount:set_position(v(0,0,.75))
  local writes = mount._position_writes
  think(mount)
  check("mount accepts floor settlement",mount:position().z==.75 and mount._position_writes==writes and not mount._move_goal)
  W:call("pain",mount,"PAIN_FALTER",1,target)
  think(mount,0.31)
  check("pain cancels both launches",#W.projectiles==n)
  think(mount,0.4)
  think(mount,0.21)
  think(mount,0.1)
  check("two launch frames after recovery",#W.projectiles==n+2 and W.projectiles[n+1].origin=="left"
    and W.projectiles[n+2].origin=="right")
  end_actor(mount)

  local fly = actor("test/flight",sdk.flight_class({standoff=80, orbit=64, fly_offset=160}),
    {fields={["aiConstants.movement.defaultMovementMode"]="AIMOVEMODE_AIR"}})
  target:set_position(v(1200,0,500))
  sm.of(fly).behavior = "defend"
  think(fly)
  local goal = fly._move_goal
  check("flight clamps orbit in 3D",goal and goal.y>0 and goal.z>0 and math.abs(goal:length()-512)<0.001)
  W:step(0.05,{fly})
  check("flight moves vertically",fly:position().z>0)
  fly._relations = {}
  for _,z in ipairs({200,400,530}) do
    fly:set_position(v(0,0,z))
    sm.observe_position(fly,fly:position())
  end
  think(fly)
  check("flight returns from vertical overshoot without a target",
    sdk.suspended(fly) and fly._move_goal and fly._move_goal.z==448)
  end_actor(fly)
  check("death releases flight",not fly:flight_enabled())

  target:set_position(v(120,0,0))
  local boss = actor("test/boss",sdk.boss_class({phases={{below=0.5}}, attacks={
    {phase=1, kind="shockwave", range=250, damage="test/wave", duration=0.2},
    {phase=2, kind="summon", range=250, decl="test/child", tag="hatch", cue="spawn_child"},
  }}), {tags={hatch=v(0,50,0)}})
  think(boss)
  local wave = W.fx_calls[#W.fx_calls]
  check("shockwave credit",wave and wave.attacker==boss and wave.damage=="test/wave")
  boss._hp = 400
  think(boss,0.21)
  think(boss)
  for _=1,2 do W:call("frame_event",boss,"spawn_child",{}) end
  local ids = sdk.helper_ids(boss)
  local child = W.ents[ids[1]]
  check("phase two single summon",sdk.phase.of(boss).index==2 and #ids==1 and child and child:team()==boss:team())
  end_actor(boss)
  check("summon cleanup",child and not child:exists() and #sdk.helper_ids(boss)==0)
end
