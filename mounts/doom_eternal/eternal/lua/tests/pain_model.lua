-- pain_model.lua: a test stand-in for the engine's pain chassis (SC1 3.5.4: pain, stagger and
-- death stay the engine's, on the Tyrant's own damage-state graph). It reads the converted
-- aidamagestategraph (thresholds, damage collections, lockouts, re-entry times) and turns hits
-- into pain reactions. Bucket decay is the Tyrant's actorConstants.painInfo (decayRate -1500 per
-- second, max 10000). Which reached reaction wins is Eternal's rule (FUN_140721970): the halting
-- node of highest priority, a node's priority being its own priority_t + 22 (PAIN_MAX) when set,
-- else the highest painType_t value among its pain actions; ties keep the first found. The
-- falter/pushback/stun clip lengths are not in the decls: they are SIM values here (DURATION).

local P = {}
P.__index = P

-- painType_t values (Eternal enum table)
local PAIN_VALUE = { PAIN_TWITCH = 1, PAIN_TWITCH_HEAVY = 2, PAIN_FALTER_LIGHT = 3, PAIN_INTERRUPT = 4,
                     PAIN_STUN_LOOP = 6, PAIN_FALTER = 7, PAIN_PUSHBACK = 8, PAIN_STUN = 13, PAIN_STAGGER = 16,
                     PAIN_STAGGER_VULNERABLE = 17, PAIN_KNOCKDOWN = 18, PAIN_DEATH = 20 }
local NODE_PRIORITY = { PRIORITY_FROM_ACTIONS = 0, PRIORITY_1 = 1, PRIORITY_2 = 2, PRIORITY_MAX = 3 }
P.PAIN_VALUE = PAIN_VALUE

local function node_priority(node, reaction)
  local np = NODE_PRIORITY[node.priority or "PRIORITY_FROM_ACTIONS"] or 0
  if np ~= 0 then return np + 22 end
  return PAIN_VALUE[reaction] or 0
end
P.node_priority = node_priority
local DURATION = { PAIN_TWITCH_HEAVY = 0, PAIN_FALTER_LIGHT = 0.6, PAIN_FALTER = 1.0, PAIN_PUSHBACK = 1.5,
                   PAIN_STUN = 2.0, PAIN_STAGGER_VULNERABLE = 2.5 }   -- stagger: staggerLength 2500 ms

function P.new(graph, sim, opts)
  opts = opts or {}
  local self = setmetatable({ sim = sim, nodes = {}, links = {}, buckets = {}, last_pain = {},
                              last_node = {}, decay = opts.decay or 1500, max = opts.max or 10000,
                              stagger_len = opts.stagger_len or 2.5, t_last = 0 }, P)
  local edit = graph.edit
  for _, sg in ipairs(edit.subGraphs) do
    for _, nd in ipairs(sg.params.nodes or {}) do self.nodes[nd.params.name] = nd.params end
  end
  for _, ln in ipairs(edit.links or {}) do self.links[#self.links + 1] = ln.params end
  DURATION.PAIN_STAGGER_VULNERABLE = self.stagger_len
  return self
end

local function contains(list, x)
  for _, v in ipairs(list or {}) do if v == x then return true end end
  return false
end

local function entry_matches(en, coll, decl)
  if contains(en.excludeDamageCollections, coll) then return false end
  local inc = (en.damageCollections and #en.damageCollections > 0) or (en.damageDecls and #en.damageDecls > 0)
      or (en.overrideDecls and #en.overrideDecls > 0)
  if not inc then return true end
  return contains(en.damageCollections, coll) or contains(en.damageDecls, decl) or contains(en.overrideDecls, decl)
end

function P:decay_to(t)
  local dt = t - self.t_last
  self.t_last = t
  for k, v in pairs(self.buckets) do self.buckets[k] = math.max(0, v - self.decay * dt) end
end

local function reaction_of(node)
  for _, a in ipairs(node.actions or {}) do
    if a.class == "idAIDamageState_StateAction_Pain" then return a.params.reaction end
  end
end

function P:node_ok(name, node, t, override)
  if node.enabled == false then return false end
  for _, c in ipairs(node.conditions or {}) do
    local p = c.params or {}
    if c.class == "idAIDamageState_LinkCondition_TimeSincePain" then
      local lp = self.last_pain[p.painType]
      if lp and t - lp < (p.timeInSeconds or 0) then return false end
    end
  end
  local mr = override or (node.minReEnterSeconds and node.minReEnterSeconds.value)
  local ln = self.last_node[name]
  if mr and ln and t - ln < mr then return false end
  return true
end

--- One hit: amount, damage collection name (e.g. "weapon_rocketlauncher"), damage decl name.
-- Returns the reaction applied, or nil.
function P:hit(amount, coll, decl)
  local s = self.sim
  local t = s.t
  self:decay_to(t)
  local added = {}
  local best
  for _, ln in ipairs(self.links) do
    for _, c in ipairs(ln.conditions or {}) do
      if c.class == "idAIDamageState_LinkCondition_SDPS" then
        for _, en in ipairs(c.params.entries or {}) do
          if entry_matches(en, coll, decl) then
            local bt = en.bucketType
            if not added[bt] then
              added[bt] = true
              self.buckets[bt] = math.min(self.max, (self.buckets[bt] or 0) + amount)
            end
            local need = en.totalDamageNeeded or 0
            local hf = en.prerequisiteHealthFraction
            local health_ok = not hf or (s.me.health / 10000) <= hf
            local node = self.nodes[ln.endNode]
            local over = en.overrideMinReEnterSeconds and en.overrideMinReEnterSeconds.value
            if self.buckets[bt] >= need and health_ok and node and self:node_ok(ln.endNode, node, t, over) then
              local r = reaction_of(node)
              local pr = r and node_priority(node, r)
              if r and (not best or pr > best.pr) then best = { r = r, node = ln.endNode, bt = bt, pr = pr } end
            end
          end
        end
      end
    end
  end
  if not best then return nil end
  self.last_pain[best.r] = t
  self.last_node[best.node] = t
  self.buckets[best.bt] = 0
  local dur = DURATION[best.r] or 1
  if dur > 0 then s.busy_until = t + dur; s.busy_kind = best.r end
  s:note("pain", best.r, best.node)
  return best.r
end

return P
