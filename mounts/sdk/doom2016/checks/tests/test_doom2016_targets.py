"""The target and damage check (doomforge.doom2016.checks.targets, R-TG1) on hand-written Lua: what it finds and what
it leaves alone."""

from mounts.sdk.doom2016.checks import targets as T


def rules(text):
    return [r["rule"] for r in T.check_text("x.lua", text)]


def test_a_target_chosen_by_listing_players_or_by_a_team_field_is_found():
    assert rules("for _, p in ipairs(players()) do end") == ["players"]
    assert rules('local ps = rawget(_G, "players")') == ["players"]
    assert rules("self:set_enemy()") == ["closest player"]
    assert rules('if x:get("team") == mine then end') == ["team field"]
    assert rules("e:setPlayerEnemy(0)") == ["closest player"]


def test_a_hit_without_its_attacker_is_found():
    assert rules("damage(v, 'damage/beam')") == ["no attacker"]
    assert rules("v:damage('damage/beam')") == ["no attacker"]
    assert rules("hitscan(a, b, 'damage/beam', 100)") == ["no attacker"]
    assert rules("radius_damage(p, 'damage/rock')") == ["no attacker"]
    assert rules("explode(p, 'damage/rock', fx)") == ["no attacker"]
    assert rules("A.damage(v, d)") == ["no attacker"]
    assert rules("A.explode(p, d, x)") == ["no attacker"]
    assert rules("damage(v, decl(q, r), (nil), pos)") == ["no attacker"]
    assert rules("v:damage(d, nil, pos)") == ["no attacker"]
    assert rules("hitscan(a, b, decl, 1, nil)") == ["no attacker"]
    assert rules("radius_damage(p, d, nil)") == ["no attacker"]
    assert rules("A.explode(p, d, fx, nil)") == ["no attacker"]


def test_namespaced_calls_use_the_product_attacker_positions():
    assert rules("player.all()") == ["players"]
    assert rules("local player = {}; player.all()") == []
    assert rules("weapon.explode(p, d, fx)") == ["no attacker"]
    assert rules("weapon.radius_damage(p, d, nil)") == ["no attacker"]
    assert rules("render.hitscan(nil, p, dir, d, opts)") == ["no attacker"]
    assert rules("render.hitscan(e, p, dir, d); weapon.explode(p, d, fx, e); weapon.radius_damage(p, d, e)") == []


def test_the_engines_rule_and_hits_with_their_attacker_pass():
    ok = """
      local _, pick = target.available(A, e, target.COMBAT)
      if pick ~= nil then A.set_enemy(e, pick) end
      self:set_enemy(t)
      damage(v, 'damage/beam', self, pos)
      v:damage('damage/beam', self)
      hitscan(a, b, 'damage/beam', 100, self)
      radius_damage(p, 'damage/rock', self)
      explode(p, 'damage/rock', fx, self)
      A.damage(victim, st.decl, e, used)
      p:explode()
      on.damage(def, function(self, hit) brain.damage(self, hit) end)
      A.damage = function(victim, decl, attacker, pos) damage(victim, decl, attacker, pos) end
      function brain.damage(self, hit) end
      -- players() in a comment, and "players()" in a string
      local s = "damage(v, d)"
    """
    assert rules(ok) == []
