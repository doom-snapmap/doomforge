-- Exercise the emitted status hooks, decoded entity variables and HUD in each
-- peer's own Lua state. No private status functions or controller state.
return function(host,client,plan,report,step,rejoin,check)
  local function paint(w)
    local n=#w.draws
    w.painting=true
    w:dispatch("hud_paint",nil,nil,w.env.hud)
    w.painting=false
    check(w)
    return #w.draws-n
  end

  local function exercise(name,spec,damage,slot,outcome)
    local p,other=host.players[slot],host.players[1-slot]
    local e=host:new_entity({class=plan.defs[name].class,def=name})
    e:set_enemy(p)
    host:call("spawn",e)
    step(.01)
    local baseline={[0]=paint(host),[1]=paint(client)}
    local marked={}
    local function verify(w,active)
      local recipient=w.players[slot]
      assert((recipient:net_var(spec.net_key)==true)==active,"curse state on recipient")
      assert(not w.players[1-slot]:net_var(spec.net_key),"curse leaked to another player")
      local before=#w.sound_calls
      local delta=paint(w)-baseline[w.local_slot]
      local shown=active and slot==w.local_slot
      if shown then
        assert(delta>0,"missing recipient HUD")
      else
        assert(delta==0,"unexpected curse HUD")
      end
      if spec.alert and spec.removed then
        local expected
        if shown and not marked[w] then expected=spec.alert
        elseif marked[w] and not shown then expected=spec.removed end
        for i=before+1,#w.sound_calls do
          local sound=w.sound_calls[i].sound
          if sound==spec.alert or sound==spec.removed then
            assert(sound==expected,"misdirected or repeated curse cue")
            expected=nil
          end
        end
        assert(not expected,"missing local curse cue")
        marked[w]=shown
      end
    end
    local function both(active)
      verify(host,active)
      verify(client,active)
    end
    local function advance(duration)
      local count=math.ceil(duration/.05)
      for _=1,count do step(duration/count) end
    end
    local function hit(decl,scale)
      return p:damage_hit({attacker=e,inflictor=e,damage=decl,amount=1,scale=scale})
    end
    local hp,other_hp=p:health(),other:health()
    assert(not hit(damage,0))
    hit("damage/test/unrelated",1)
    step(.01)
    both(false)
    assert(hit(damage,1),"no delivered status hit")
    local start=p:health()
    step(.01)
    both(true)
    verify(rejoin(),true)
    if outcome=="kill" then
      advance(spec.period-.03)
      assert(p:health()==start,"early curse damage")
      advance(.08)
      assert(p:health()==start-spec.dot_amount and p._last_hit.damage==spec.dot_damage,
             "wrong periodic damage")
      assert(client.players[slot]:health()==p:health(),"health snapshot divergence")
      p._hp=spec.min_hp
      advance(spec.period+.06)
      assert(p:health()==spec.min_hp,"damage at the health floor")
      p._hp=hp
      both(true)
      if spec.kill_damage then
        assert(not e:damage_hit({attacker=p,damage=assert(spec.blocked_damage),amount=e:health()}),
               "ordinary damage penetrated cursed armor")
        assert(e:damage_hit({attacker=p,damage=spec.kill_damage,amount=e:health()}) and not e:alive(),
               "recipient could not defeat the caster")
        report.curse_kills=report.curse_kills+1
      else
        e._alive,e._hp=false,0
      end
      host:dispatch("kill",nil,nil,e,{attacker=p})
      host:call("death",e)
    elseif outcome=="respawn" then
      p._alive,p._hp=false,0
      step(.05)
      p._alive,p._hp=true,hp
      host:dispatch("player_spawn",nil,nil,p,{first=false,position=p:position()})
    else
      host:call("remove",e)
      e:remove()
    end
    step(.05)
    both(false)
    verify(rejoin(),false)
    local cleared=p:health()
    advance(spec.period+.06)
    assert(p:health()==cleared and other:health()==other_hp,"residual or misdirected damage")
    both(false)
    if e:exists() then host:call("remove",e); e:remove() end
    p._hp=hp
    step(.01)
    report.curse_checks=report.curse_checks+1
  end

  report.curse_checks,report.curse_kills=0,0
  for _,module in ipairs(plan.curses) do
    local entries=host.env.require(module)
    assert(next(entries),"empty curse status module")
    for name,spec in pairs(entries) do
      assert(host.brains[name] and #spec.damage>0,"no curse attack for "..name)
      assert(spec.period>.03 and spec.min_hp>0 and spec.dot_amount>0,"invalid curse damage")
      host.damage_amounts={[spec.dot_damage]=spec.dot_amount}
      for slot=0,1 do
        for _,damage in ipairs(spec.damage) do exercise(name,spec,damage,slot,"kill") end
        exercise(name,spec,spec.damage[1],slot,"remove")
        exercise(name,spec,spec.damage[1],slot,"respawn")
      end
      host.damage_amounts=nil
    end
  end
end
