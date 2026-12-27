-- fsm.lua: the reference FSM evaluator for script-driven AI (SC1 design, decision 4 and 3.5.2;
-- API version 1, `fsm.new(graph, conditions, actions)` and `machine:update(e)`).
--
-- It runs a graph module written by doomforge.scripting.fsm_lua (an Eternal aifsmmanager decl as
-- data) with the semantics read from DOOM Eternal's executable (Steam build 25216728, program
-- /DOOMEternalx64vk.25216728.exe in the shared Ghidra project; lanes TY4b and TYG2, addresses
-- below are that program's):
--   * one FSM update per AI think: idAIFSM::GetUpdateInterval returns one tick (vtable 0x142b00610
--     [5] = FUN_140a1c8b0) and idAI's think runs the FSM manager with a full update every think
--     (FUN_1406fe5f0 -> FUN_140a123d0 -> FUN_140a3ff30);
--   * inside one FSM update (FUN_140a3f740) the current state's child FSM is updated first, then
--     the state's work, then the FSM's own links, so a parent sees ChildFinished in the same
--     update; after a transition the FSM evaluates again in the same update only when the new
--     state has FLAG_UPDATE_IMMEDIATELY (FUN_140a10690), at most 5 evaluations;
--   * links in orderIndex order (Fisher-Yates shuffled for randomizeTransitionOrder); a link holds
--     when its common gates pass and its class's code matches: a link with no transCode accepts
--     any non-zero code, otherwise code == transCode, or code ~= transCode with invertTranscode;
--     code 0 (false/nil here) never matches; a DEFERRED answer (a condition's, a passthrough's or a
--     CanUse probe's) defers the evaluation: the later links are still evaluated (their queries start)
--     and none of them is taken (FUN_140a41510, the flag at local_364);
--   * a passthrough (idShared_Passthrough_Immediate) target is resolved in the same evaluation: the
--     link holds only when one of the passthrough's own links holds (recursively);
--   * an FSM updates at most once per game time: an update that ends without an immediate continuation
--     moves its next update time past now (FUN_140a3f740, ai+0x50 of the FSM's runtime), so a child
--     started inside its parent's state enter (which runs its first update there, FUN_140a42840 ->
--     FUN_140a3e620) is not updated again by the parent's next pass in the same update;
--   * Shared_CanUse's evaluate answers CAN_USE at once (0x140a007a0); the work is the destination's
--     can-use probe (state vtable +0x50 -> +0x88, idShared_ExecuteChildFSM 0x1409f58a0 -> the FSM's
--     0x140a37190): a child whose default is immediate is evaluated there; a deferred probe answers
--     DEFERRED, a found chain is kept on the child FSM (+0x700) and the child's next start takes it
--     instead of evaluating its default again (0x140a3e620);
--   * the enter gate (FUN_140a0e690): noReEntry / FLAG_NO_REENTRY refuses the current state;
--     requiredConditions: CF_DISABLED skipped, invertLogic / CF_INVERT_LOGIC negate, AND across
--     the list unless the state has FLAG_OR_CONDITIONS; tokens; minReEnterSeconds, whose timer the
--     exit stores at now + the value and the gate asks the value past it, so re-entry waits twice
--     minReEnterSeconds after the exit;
--   * state enter (FUN_140a0f950): tokens taken, onEnterSnippets, the class's own enter (a child
--     FSM starts there), timers_setOnEnter; state exit (FUN_140a0fb80): the class's exit (the child
--     FSM leaves first), tokens released, timers_setOnExit, the minReEnterSeconds mark,
--     onExitSnippets;
--   * timers (FUN_140886a90 / FUN_1408860e0 / FUN_1408863f0): a timer set with a range is set
--     uniform(min, max) seconds in the future (plain "now" when max is 0); timers_required tests
--     only the range minimum against the time since the stored point; a timer never set counts
--     from game time -1 tick;
--   * attack tokens are per map (aiglobalsettings tokenData, FUN_140811580 / FUN_140815870 /
--     FUN_140821670 / FUN_1408148a0 / FUN_140820e00): a record per holder; a token is available
--     while the records held by others plus the released ones still cooling down number fewer than
--     maxSimultaneousUsers; a released record cools down secondsBetweenUses and then disappears;
--   * interrupt windows are per FSM: duration > 0 opens until now + duration, 0 closes, < 0 opens
--     without limit (FUN_140a3eee0 / FUN_140a3ef90); the condition reads the child FSM of the
--     evaluating FSM's current state (FUN_1407d7270 -> FUN_140a388f0, FUN_140a3cb70);
--   * pain does not suspend or restart the FSM (the pain request FUN_14071c8b0 and the damage-state
--     update FUN_140721970 / FUN_1407327d0 make no FSM call; the think runs the FSM every think);
--   * a state's action (a move, a turn, an animation: Eternal runs each as a child FSM in the state's
--     record, the move started by FUN_1406fbba0 -> FUN_140a42840) is what Shared_ChildFinished asks
--     about (0x140a00ae0 -> FUN_140a42550: no child in the record answers "child fsm finished"). Each
--     state class sets flags on its state data (vtable [9]): 0x20, a state of the class with no child
--     FSM of its own takes the child of the state it was entered from (FUN_140a3f0c0), and 0x40, its
--     child is not ended when it exits (FUN_140a421f0). See OPTIONS.carries_action / keeps_action.

-- The two state-data flags of every class the converted graphs name (Eternal 25216728, each class's
-- vtable [9]: `or dword ptr [state_data + 0x68], flags`; .local/shared-ghidra/ar3, work/AR3/state_flags.txt).
-- Read on all 20 state classes of both graphs; a class not listed has neither flag.
local CARRIES_ACTION = {             -- 0x20
  idShared_IdleStage = true, idShared_MoveStage = true, idShared_Passthrough = true, idShared_LightFalter = true,
}
local KEEPS_ACTION = {               -- 0x40
  idShared_IdleStage = true, idShared_MoveStage = true, idShared_Passthrough = true,
  idShared_Reposition = true, idShared_RepositionMajor = true, idShared_MoveTowardEnemy = true,
}
--
-- Pure Lua 5.4. It calls no engine function: time and randomness come from opts, engine reads go
-- through the adapter table (opts.adapter). The class implementations (conditions, states,
-- snippets) are supplied by the caller (eternal_classes.lua).

local fsm = { VERSION = 2 }

-- Data and wiring, not open facts.
local OPTIONS = {
  max_chain = 16,                  -- Eternal bounds a passthrough chain by its transition stack
  max_evaluations = 5,             -- evaluations per FSM update (FUN_140a3f740 / FUN_140a3fdf0)
  tick = 1 / 60,                   -- one game tick in seconds (the "-1 tick" of an unset timer)
  difficulty = 1,                  -- 0 easy, 1 medium (2016 Hurt Me Plenty), 2 hard, 3 nightmare, 4 UN
  tokens = nil,                    -- generated ai_tokens module (aiglobalsettings tokenData); nil = all available
  immediate_classes = { idShared_Passthrough_Immediate = true },
  -- Both terminal classes end a child and disqualify its immediate probe.
  -- The error state also records failure on entry (25216728 FUN_1409f2100).
  done_classes = { idAIStateDone = true, idAIStateError = true },
  carries_action = CARRIES_ACTION,
  keeps_action = KEEPS_ACTION,
}
fsm.OPTIONS = OPTIONS

-- ---------------------------------------------------------------- per-map attack tokens --------
-- records: { holder = machine or nil (released), token = name, use = time released or nil }
local tokens = { records = {}, last_purge = nil }
fsm.tokens = tokens

function fsm.reset_tokens()
  tokens.records = {}
  tokens.last_purge = nil
end

local function token_row(m, tok)
  local t = m.opts.tokens
  if not t then return nil end
  local ladder = t[tok]
  if not ladder then return nil end            -- no data: always available (FUN_140811580)
  local row
  for _, r in ipairs(ladder) do if r.difficulty <= m.opts.difficulty then row = r end end
  return row
end

local function token_count_others(m, tok)
  local n = 0
  for _, r in ipairs(tokens.records) do
    if r.token == tok and r.holder ~= m then n = n + 1 end
  end
  return n
end

local function token_available(m, tok)
  local row = token_row(m, tok)
  if not row then return true end
  return token_count_others(m, tok) < row.max
end

-- FUN_140815870: reuse an own record, refuse when full, else add one. The state enters whatever
-- the answer (FUN_140a0f950 ignores it).
local function token_take(m, tok)
  local row = token_row(m, tok)
  if not row then return true end
  for _, r in ipairs(tokens.records) do
    if r.token == tok and r.holder == m then r.use = nil; return true end
  end
  if token_count_others(m, tok) >= row.max then return false end
  tokens.records[#tokens.records + 1] = { holder = m, token = tok }
  return true
end

-- A record taken outside a state's token list (the snippets ReserveAndUseTokens / ReleaseTokens):
-- `force` adds the record even when the token is full.
function fsm.token_reserve(m, tok, force)
  if token_take(m, tok) then return true end
  if force then tokens.records[#tokens.records + 1] = { holder = m, token = tok }; return true end
  return false
end

-- FUN_140821670 + FUN_1408148a0: the own record is released (use time now, no holder) and cools down.
local function token_give(m, tok)
  for _, r in ipairs(tokens.records) do
    if r.token == tok and r.holder == m then r.holder = nil; r.use = m.now() end
  end
  fsm.purge_tokens(m)
end

-- FUN_140820e00 (AI manager, every frame): drop released records older than secondsBetweenUses.
function fsm.purge_tokens(m)
  local now = m.now()
  local keep = {}
  for _, r in ipairs(tokens.records) do
    local drop = false
    if r.holder == nil then
      local row = token_row(m, r.token)
      drop = (row == nil) or (r.use ~= nil and r.use < now - row.cooldown)
    end
    if not drop then keep[#keep + 1] = r end
  end
  tokens.records = keep
  tokens.last_purge = now
end

fsm.token_available_for = token_available

function fsm.token_release(m, tok) token_give(m, tok) end

--- Number of machines holding a live record of a token (released records not counted).
function fsm.token_holders(tok)
  local n = 0
  for _, r in ipairs(tokens.records) do if r.token == tok and r.holder ~= nil then n = n + 1 end end
  return n
end

--- Number of released records of a token still cooling down.
function fsm.token_cooling(tok)
  local n = 0
  for _, r in ipairs(tokens.records) do if r.token == tok and r.holder == nil then n = n + 1 end end
  return n
end

-- ---------------------------------------------------------------- helpers -----------------------
local function has_flag(s, flag)
  if type(s) ~= "string" then return false end
  for w in s:gmatch("%S+") do if w == flag then return true end end
  return false
end
fsm.has_flag = has_flag

local function val(x, default)          -- Eternal `{ value = n }` wrappers and plain numbers
  if type(x) == "table" then x = x.value end
  if x == nil then return default end
  return x
end
fsm.val = val

local Machine = {}
Machine.__index = Machine

-- The classes a graph names that the caller did not supply, as { role, class } pairs and as the
-- strings "state X" / "transition X" / "condition X" / "snippet X".
local function missing_pairs(graph, conditions, actions)
  local miss = {}
  local v = graph.vocabulary or {}
  for _, c in ipairs(v.states or {}) do
    if not (actions.states and actions.states[c]) then miss[#miss + 1] = { "state", c } end
  end
  for _, c in ipairs(v.transitions or {}) do
    if not conditions[c] then miss[#miss + 1] = { "transition", c } end
  end
  for _, c in ipairs(v.conditions or {}) do
    if not conditions[c] then miss[#miss + 1] = { "condition", c } end
  end
  for _, c in ipairs(v.snippets or {}) do
    if not (actions.snippets and actions.snippets[c]) then miss[#miss + 1] = { "snippet", c } end
  end
  return miss
end

local function missing_classes(graph, conditions, actions)
  local out = {}
  for _, pr in ipairs(missing_pairs(graph, conditions, actions)) do out[#out + 1] = pr[1] .. " " .. pr[2] end
  return out
end
fsm.missing_classes = missing_classes

-- ---------------------------------------------------------------- stub registry -----------------
-- A class the script layer has not written is a stub, never a guess: a state stub completes at
-- once, a condition or transition stub answers "no" (false: code 0, the link never holds and a
-- condition gate fails unless it is inverted), a snippet stub does nothing. The first run of each
-- stub, in the process, warns once naming the class (and what is unknown, when the caller says).
-- fsm.new installs one for every class a graph names that nothing supplied, unless opts.strict.
local warned = {}
fsm.warned = warned

function fsm.reset_warnings() for k in pairs(warned) do warned[k] = nil end end

local function warn_stub(ctx, role, class, note)
  local key = role .. " " .. class
  local m = ctx and ctx.m
  if m then
    m.stub_runs = m.stub_runs or {}
    m.stub_runs[key] = (m.stub_runs[key] or 0) + 1
  end
  if warned[key] then return end
  warned[key] = true
  local w = (m and m.opts.warn) or rawget(_G, "warn") or print
  w("fsm: " .. role .. " " .. class .. " is a stub (no script function written)" .. (note and (": " .. note) or ""))
end

--- fsm.stub(role, class, [note]) -> the stub for a role: "state" (a table), "transition" and
-- "condition" (a function answering false), "snippet" (a function doing nothing).
function fsm.stub(role, class, note)
  if role == "state" then
    return {
      stub = true,
      enter = function(ctx) warn_stub(ctx, role, class, note) end,
      finished = function() return true end,
    }
  elseif role == "snippet" then
    return function(ctx) warn_stub(ctx, role, class, note) end
  end
  return function(ctx) warn_stub(ctx, role, class, note); return false end
end

--- fsm.new(graph, conditions, actions, [opts]) -> machine
-- graph: the generated module. conditions: class name -> function(ctx, params, link) returning
-- true/false or a TRANSCODE_* string. actions: { states = { class -> { enter, update, exit,
-- finished, can_enter } }, snippets = { class -> function(ctx, params) } }.
-- opts: { now = function() -> seconds, random = function(n) -> 1..n, adapter = table, tokens =
-- generated ai_tokens module, difficulty, on_transition = function(record), and any OPTIONS key;
-- strict = true raises when the graph names a class nothing supplies (the default installs a
-- stub for it, see fsm.stub, with one warning per class through opts.warn or the host's warn);
-- allow_missing = true leaves it missing (it raises only when the machine reaches it) }.
function fsm.new(graph, conditions, actions, opts)
  assert(type(graph) == "table" and graph.fsms and graph.links, "fsm.new needs a generated graph module")
  opts = opts or {}
  local o = {}
  for k, v in pairs(OPTIONS) do o[k] = v end
  for k, v in pairs(opts) do o[k] = v end
  local pairs_missing = missing_pairs(graph, conditions, actions)
  local stubbed = {}
  if #pairs_missing > 0 and o.strict then
    error("fsm.new: no script function for " .. table.concat(missing_classes(graph, conditions, actions), ", "), 2)
  elseif #pairs_missing > 0 and not o.allow_missing then
    -- the caller's tables are not changed: the machine reads copies with the stubs added
    local c2, st2, sn2 = {}, {}, {}
    for k, v in pairs(conditions) do c2[k] = v end
    for k, v in pairs(actions.states or {}) do st2[k] = v end
    for k, v in pairs(actions.snippets or {}) do sn2[k] = v end
    for _, pr in ipairs(pairs_missing) do
      local role, class = pr[1], pr[2]
      if role == "state" then st2[class] = fsm.stub(role, class)
      elseif role == "snippet" then sn2[class] = fsm.stub(role, class)
      else c2[class] = fsm.stub(role, class) end
      stubbed[#stubbed + 1] = role .. " " .. class
    end
    conditions, actions = c2, { states = st2, snippets = sn2 }
  end
  local m = setmetatable({
    graph = graph, cond = conditions, act = actions, opts = o,
    now = o.now or rawget(_G, "now") or error("fsm.new: no clock (API v1 now() or opts.now)", 2),
    random = o.random or math.random,
    adapter = o.adapter or {},
    root = nil, mem = {}, timers = {}, last_exit = {}, windows = {}, blackboard = {}, features = {},
    pipes = {},              -- link -> what its condition found, until the link is taken or evaluated again
    probe_pipes = {},        -- the same, found by a CanUse probe (kept with the probe's chain)
    use_chain = {},          -- child FSM name -> { chain, pipes }: the chain its last CanUse probe found
    step_id = 0,             -- the update now running (an FSM instance updates once per update)
    path = {}, last_step = nil, stopped = false, events = {}, pain_history = {},
    notes = nil, note_name = nil, note_last = {}, why_text = nil, link_code = {},   -- see "notes"
    stubbed = stubbed,       -- the classes fsm.new stubbed ("state X", ...), none when strict
  }, Machine)
  return m
end

-- ---------------------------------------------------------------- notes -------------------------
-- A listener (the daemon's entity inspector, section brain) reads what the machine does and why. While
-- m.notes is a function(line) the machine hands it one line per fact, tab separated: the kind, the demon's
-- name (m.note_name), the script clock, then the kind's fields:
--   T  depth fsm from to link class code seconds_in_from     a link taken
--   N  depth fsm state                                       an FSM started in its default state
--   X  depth fsm state seconds                               a state left because its FSM ended
--   S  depth fsm state taken "to=why;to=why;..."             one evaluation of a state's links: why each
--                                                            link before the taken one was refused
-- (the classes add A, an attack graph selection, and L, a throw: tag, from, to, velocity, gravity; the brain adds I,
-- its inputs; the inspector records a kind it does not parse as brain.note with the whole line). A fact that repeats (S, A)
-- is sent when its text changed and NOTE_GAP seconds passed since the last one of its key, or when a link
-- was taken. Nothing is built while m.notes is nil.
fsm.NOTE_GAP = 0.25

function Machine:note(kind, text, key, force)
  local sink = self.notes
  if not sink then return end
  local now = self.now()
  if key then
    local last = self.note_last[key]
    if last and not force and (last.text == text or now - last.t < fsm.NOTE_GAP) then return end
    self.note_last[key] = { text = text, t = now }
  end
  sink(kind .. "\t" .. (self.note_name or "?") .. "\t" .. string.format("%.3f", now) .. "\t" .. text)
end

--- A class says why its last answer was no (read by the S note of the link or condition being evaluated).
function Machine:why(text)
  if self.notes then self.why_text = text end
end

-- Connect a diagnostic listener on demand and identify the currently active state chain.
function Machine:listen(e,sink)
  if self.notes==sink then return end
  self.notes=sink
  if not sink then return end
  if not self.note_name then
    local ok,name=pcall(function() return e:get("name") end)
    self.note_name=ok and type(name)=="string" and name~="" and name or tostring(e)
  end
  self.note_last={}
  local inst=self.root
  while inst do
    self:note("N",string.format("%d\t%s\t%s",inst.depth,inst.def.name,tostring(inst.state and inst.state.name)))
    inst=inst.child
  end
end

local function take_why(m)
  local w = m.why_text
  m.why_text = nil
  return w
end

-- ---------------------------------------------------------------- machine state -----------------
function Machine:record(kind, inst, from, to, link)
  local r = { t = self.now(), kind = kind, fsm = inst and inst.def.name or nil, from = from, to = to,
              link = link and link.name or nil, depth = inst and inst.depth or 0 }
  -- Keep source scheduling hints in the transition trace. We evaluate every
  -- think, without a time budget that could postpone background work.
  local owner = kind == "link" and link or inst and inst.state
  local params = owner and owner.params
  if params then
    r.priority, r.updateFrequency = params.priority, params.updateFrequency
  end
  local path = self.path
  path[#path + 1] = r
  local cap = self.opts.path_cap      -- a long-running brain keeps only its recent records
  if cap and #path > 2 * cap then
    table.move(path, #path - cap + 1, #path, 1)
    for i = #path, cap + 1, -1 do path[i] = nil end
  end
  if self.opts.on_transition then self.opts.on_transition(r) end
  if self.notes then
    if kind == "link" then
      self:note("T", string.format("%d\t%s\t%s\t%s\t%s\t%s\t%s\t%.3f", r.depth, tostring(r.fsm), tostring(from),
        tostring(to), tostring(link.name), tostring(link.class), tostring(self.link_code[link]), inst.left_after or 0))
    elseif kind == "enter" and link == nil then
      self:note("N", string.format("%d\t%s\t%s", r.depth, tostring(r.fsm), tostring(to)))
    end
  end
end

function Machine:ctx(e, inst, sdef)
  return { m = self, e = e, inst = inst, fsm = inst.def, state = sdef, A = self.adapter }
end

function Machine:time_in_state(inst)
  return self.now() - inst.entered_at
end

--- A uniform number in [0, 1) from the machine's generator (Eternal draws 15 bits).
function Machine:uniform()
  return (self.random(32768) - 1) / 32768
end

-- FUN_140886a90: a ranged timer is set uniform(min, max) seconds in the future; max 0 = now.
function Machine:timer_set(name, range)
  local t = self.now()
  if type(range) == "table" and (range.maxRange or 0) ~= 0 then
    local lo, hi = range.minRange or 0, range.maxRange
    t = t + (hi - lo) * self:uniform() + lo
  end
  self.timers[name] = { t = t }
end

-- Seconds since the timer's stored point; a timer never set counts from game time -1 tick.
function Machine:timer_elapsed(name)
  local tm = self.timers[name]
  if not tm then return self.now() + self.opts.tick end
  return self.now() - tm.t
end

-- FUN_1408860e0: only the range minimum is tested (0 = the stored point has passed).
function Machine:timers_ok(list)
  for _, tr in ipairs(list or {}) do
    if type(tr) == "table" and tr.name then
      local min = (tr.range or {}).minRange or 0
      if self:timer_elapsed(tr.name) < min then
        return false, self.notes and string.format("%s %.2f of %.2f s", tr.name, self:timer_elapsed(tr.name), min) or tr.name
      end
    end
  end
  return true
end

-- Interrupt windows: per FSM name, end time; -1 = open without limit; nil / 0 = closed.
function Machine:set_window(fsm_name, seconds)
  seconds = tonumber(seconds) or 0
  if seconds < 0 then self.windows[fsm_name] = -1
  elseif seconds == 0 then self.windows[fsm_name] = 0
  else self.windows[fsm_name] = self.now() + seconds end
end

function Machine:window_open(fsm_name)
  local u = self.windows[fsm_name]
  if u == nil then return false end
  if u < 0 then return true end
  return self.now() < u
end

--- ae_fSM_SetInterruptWindow(fsmName, durationInSeconds) (FUN_140705970): an empty name sets the
-- window of every FSM in the active chain; a name sets that FSM's.
function Machine:anim_set_window(fsm_name, seconds)
  if fsm_name == nil or fsm_name == "" then
    local inst = self.root
    while inst do self:set_window(inst.def.name, seconds); inst = inst.child end
  else
    self:set_window(fsm_name, seconds)
  end
end

-- One condition object { class, params } (a requiredConditions entry).
function Machine:check_condition(ctx, c)
  local p = c.params or {}
  if has_flag(p.conditionFlags, "CF_DISABLED") then return true end
  local f = self.cond[c.class]
  if not f then error("fsm: no script function for condition " .. tostring(c.class)) end
  local r = f(ctx, p, nil)
  r = (r == true or r == "TRANSCODE_YES")
  if p.invertLogic or has_flag(p.conditionFlags, "CF_INVERT_LOGIC") then r = not r end
  return r
end

function Machine:check_conditions(ctx, list, any)
  local n, passed = 0, false
  for _, c in ipairs(list or {}) do
    if type(c) == "table" and c.class then
      n = n + 1
      local ok = self:check_condition(ctx, c)
      if any then
        if ok then passed = true end
      elseif not ok then
        return false, c.class
      end
    end
  end
  if any and n > 0 then return passed, "none of its conditions" end
  return true
end

local function node_in(node, list)
  for _, n in ipairs(list or {}) do if n == node then return true end end
  return false
end

-- ---------------------------------------------------------------- behaviour keys ----------------
-- The AI's behaviour-key list (idFSMUser::behaviorKeys, fsmUser+0x928; read in DOOMEternalx64vk.25216728, R-AR6):
-- empty unless the AI's aiEditable.behaviorKeys_allowed / _disabled, a behaviour set of its aiBehavior or the game's
-- key override fill it (FUN_140762a20, FUN_1407c6050, FUN_140762c50: every key the FSMs, their states and the attack
-- graph name, kept when allowed and dropped when disabled, then FUN_140a11620 adds them). "Empty implies all": a state,
-- an FSM or an attack whose keys are set is disabled only when the list is not empty and none of its keys is in it
-- (the state check FUN_140a106c0, the FSM refresh FUN_140a3fca0, the attack criteria FUN_140901660 bit
-- VALIDATE_BEHAVIOR_KEYS); HasBehaviorKey (FUN_1407d6740) is true only for a key in the list, so on an empty list it
-- is false. opts.behavior_keys is that list (nil or {} for an AI whose decls set none).
function Machine:behavior_keys()
  return self.opts.behavior_keys or {}
end

local function any_key_in(keys, list)
  for _, k in ipairs(keys or {}) do
    for _, l in ipairs(list) do if k == l then return true end end
  end
  return false
end

--- A state, FSM or attack with these keys is valid for this AI (empty list: everything is).
function Machine:keys_valid(keys, fsm_keys)
  local list = self:behavior_keys()
  if #list == 0 or not keys or #keys == 0 then return true end
  return any_key_in(keys, list) or any_key_in(fsm_keys, list)
end

--- HasBehaviorKey: the key is in the AI's list.
function Machine:has_behavior_key(key)
  for _, l in ipairs(self:behavior_keys()) do if l == key then return true end end
  return false
end

-- Common transition gates: fields of every transition object regardless of class.
function Machine:gates_ok(ctx, link, inst)
  local p = link.params or {}
  if p.minSecondsInState and self:time_in_state(inst) < val(p.minSecondsInState, 0) then
    return false, self.notes and string.format("in state %.2f of %.2f s", self:time_in_state(inst), val(p.minSecondsInState, 0))
  end
  if p.timers_required then
    local ok, name = self:timers_ok(p.timers_required)
    if not ok then return false, "timer " .. tostring(name) end
  end
  if p.webNodes_include or p.webNodes_exclude then
    local cur = self.adapter.current_animation and self.adapter.current_animation(ctx.e) or nil
    if p.webNodes_include and #p.webNodes_include > 0 and not node_in(cur, p.webNodes_include) then
      return false, "web node " .. tostring(cur) .. " not included"
    end
    if p.webNodes_exclude and node_in(cur, p.webNodes_exclude) then return false, "web node " .. tostring(cur) .. " excluded" end
  end
  if p.requiredConditions then
    local ok, class = self:check_conditions(ctx, p.requiredConditions,
                                            has_flag(p.transitionFlags, "FLAG_OR_CONDITIONS"))
    if not ok then
      local w = take_why(self)
      return false, "condition " .. tostring(class) .. (w and (" (" .. w .. ")") or "")
    end
  end
  return true
end

--- Link result -> taken? A class returns true/false/nil or a TRANSCODE_* string; false and nil are
-- code 0 (no result), true is TRANSCODE_YES. FUN_140a41510: no transCode accepts any non-zero
-- code; with a transCode the code must equal it, or differ from it under invertTranscode.
function fsm.match_code(link, res)
  if res == nil or res == false then return false end
  if res == true then res = "TRANSCODE_YES" end
  if res == "TRANSCODE_DEFERRED" then return false end
  local want = link.transCode
  if want == nil or want == "TRANSCODE_NONE" then return true end
  if link.params and link.params.invertTranscode then return res ~= want end
  return res == want
end

-- FUN_140a0e690: noReEntry (no self re-entry), requiredConditions, tokens, minReEnterSeconds.
function Machine:can_enter(e, inst, sdef)
  if sdef.disabled then return false, "state disabled" end
  local p = sdef.params or {}
  if self.adapter.off_limits then
    local current = p.disableForOffLimits_current and (self.mem.__action_target or self.adapter.enemy(e))
    local pending = p.disableForOffLimits_pending and self.mem.__pending_target
    if (current and self.adapter.off_limits(e,current)) or (pending and self.adapter.off_limits(e,pending)) then
      return false, "target off limits"
    end
  end
  local fkeys = (inst.def.params or {}).behaviorKeys or inst.def.behaviorKeys
  if not self:keys_valid(p.behaviorKeys, fkeys) then return false, "behaviour keys not set" end
  if (p.noReEntry or has_flag(p.flags, "FLAG_NO_REENTRY")) and inst.state == sdef then return false, "no re-entry" end
  local ctx = self:ctx(e, inst, sdef)
  if p.requiredConditions then
    local ok, class = self:check_conditions(ctx, p.requiredConditions, has_flag(p.flags, "FLAG_OR_CONDITIONS"))
    if not ok then
      local w = take_why(self)
      return false, "state condition " .. tostring(class) .. (w and (" (" .. w .. ")") or "")
    end
  end
  for _, tk in ipairs(p.tokens_required or {}) do
    if type(tk) == "table" and tk.token and not token_available(self, tk.token) then return false, "token " .. tk.token end
  end
  -- The exit stores the state's timer at now + minReEnterSeconds (FUN_140886860) and the gate asks
  -- for minReEnterSeconds elapsed since that point (FUN_1408860e0): re-entry waits 2 x the value.
  local mr = val(p.minReEnterSeconds, nil)
  if mr and mr > 0 then
    local le = self.last_exit[sdef.name]
    if le and self.now() - (le + mr) < mr then
      return false, self.notes and string.format("re-enter in %.2f s", 2 * mr - (self.now() - le)) or "re-enter"
    end
  end
  local cls = self.act.states[sdef.class]
  if cls and cls.can_enter and not cls.can_enter(ctx, p) then
    local w = take_why(self)
    return false, "state class " .. tostring(sdef.class) .. (w and (" (" .. w .. ")") or "")
  end
  return true
end

function Machine:is_immediate(sdef)
  return self.opts.immediate_classes[sdef.class] == true
end

function Machine:is_done(sdef)
  return self.opts.done_classes[sdef.class] == true
end

-- randomizeTransitionOrder: Fisher-Yates, the shuffled order kept per state.
function Machine:order(inst, sdef)
  local order = sdef.links or {}
  if not (sdef.params and sdef.params.randomizeTransitionOrder) then return order end
  inst.shuffled = inst.shuffled or {}
  local c = inst.shuffled[sdef.name]
  if not c then
    c = {}
    for i, v in ipairs(order) do c[i] = v end
    for i = #c, 2, -1 do
      local j = self.random(i)
      c[i], c[j] = c[j], c[i]
    end
    inst.shuffled[sdef.name] = c
  end
  return c
end

-- Find the chain of links to take from sdef (the current state of inst, or a passthrough on the
-- way). Returns an array of links, nil, or false when a DEFERRED answer stopped the evaluation.
function Machine:select(e, inst, sdef, probe, depth)
  depth = depth or 0
  if depth > self.opts.max_chain then return nil end
  local ctx = self:ctx(e, inst, sdef)
  -- the S note of this evaluation: why each link was refused, in the order tried
  local noting = self.notes and not probe
  local tried = noting and {} or nil
  local deferred = false
  local function refused(link, why)
    if tried then tried[#tried + 1] = tostring(link.to) .. "=" .. tostring(why or "no") end
  end
  local function done(chain)
    if tried then
      local taken = chain and chain[1] and chain[1].to or "-"
      self:note("S", string.format("%d\t%s\t%s\t%s\t%s", inst.depth, tostring(inst.def.name), tostring(sdef.name),
        tostring(taken), table.concat(tried, ";")), inst.def.name .. "/" .. sdef.name, chain and true or false)
    end
    return chain
  end
  for _, pos in ipairs(self:order(inst, sdef)) do
    local link = self.graph.links[pos]
    local target = inst.def.states[link.to]
    local lp = link.params or {}
    local skip = link.disabled or target == nil or target.disabled
    if skip then refused(link, "disabled") end
    if not skip and probe and has_flag(lp.transitionFlags, "FLAG_SKIP_DURING_CAN_USE") then skip = true end
    if not skip and has_flag(lp.transitionFlags, "FLAG_CHECK_DESTINATION_FIRST") then
      local ok, why = self:can_enter(e, inst, target)
      if not ok then skip = true; refused(link, why) end
    end
    if not skip then
      local ok, why = self:gates_ok(ctx, link, inst)
      if not ok then skip = true; refused(link, why) end
    end
    if not skip then
      -- timers_setOnEvaluate (transition +0xa8, "list of timers that will be applied whenever transition is
      -- evaluated", type info of 25216728): set once the link's gates passed and its class is asked, so a link that
      -- requires the same timer (idle_primary -> repos_checks) is asked at most once per drawn interval [the
      -- placement after the gates is inferred: set before them the timer would never have elapsed]
      for _, tr in ipairs(lp.timers_setOnEvaluate or {}) do
        if type(tr) == "table" and tr.name then self:timer_set(tr.name, tr.range) end
      end
      local f = self.cond[link.class]
      if not f then error("fsm: no script function for transition " .. tostring(link.class)) end
      ctx.link = link
      ctx.target = target
      ctx.probe = probe
      -- the pipe (FLAG_PIPE_IO): what the link's condition found goes to the state the link enters, and only to
      -- it (Eternal: Shared_HasSplineToTarget stores its valid splines in the transition's own data, 0x140a0258f,
      -- and the entered state's enter reads them there, 0x1409f5960)
      ctx.pipe = {}
      local res = f(ctx, lp, link)
      local pipe = ctx.pipe
      ctx.link, ctx.target, ctx.probe, ctx.pipe = nil, nil, nil, nil
      local found = next(pipe) ~= nil and pipe or nil
      if probe then self.probe_pipes[link] = found else self.pipes[link] = found end
      if noting then self.link_code[link] = res end
      if res == "TRANSCODE_DEFERRED" then
        -- FUN_140a41510: a deferral marks the evaluation deferred and the loop goes on, so the later
        -- links' conditions still run (their path searches and traces start now); none is taken
        refused(link, "deferred"); deferred = true
      elseif not fsm.match_code(link, res) then
        if noting then
          local w = take_why(self)
          refused(link, tostring(link.class) .. " answered " .. tostring(res or "no") .. (w and (" (" .. w .. ")") or ""))
        end
      else
        local ok, why_enter = self:can_enter(e, inst, target)
        -- 25216728 FUN_140a41510 checks destination flag 0x1000 independently of the link's
        -- CanUse bit. ExecuteChildFSM has that flag and probes the default state via 1409f58a0.
        -- A failed immediate child must leave the parent free to try the next link.
        if ok and target.class == "idShared_ExecuteChildFSM" and link.class ~= "Shared_CanUse" then
          local usable = self:can_use(e, inst, target)
          if usable == "deferred" then deferred = true end
          if usable ~= true then ok, why_enter = false, "child has no immediate entry" end
        end
        if not ok then
          refused(link, why_enter)
        elseif self:is_immediate(target) then
          local sub = self:select(e, inst, target, probe, depth + 1)
          if sub == false then
            refused(link, "deferred in " .. tostring(link.to)); deferred = true
          elseif sub and deferred then
            refused(link, "held: an earlier link deferred")
          elseif sub then
            table.insert(sub, 1, link)
            return done(sub)
          else
            refused(link, "none of the links of " .. tostring(link.to))
          end
        elseif deferred then
          refused(link, "held: an earlier link deferred")
        else
          return done({ link })
        end
      end
    end
  end
  done(nil)
  if deferred then return false end
  return nil
end

-- Shared_CanUse: the target state could be used now (its probe: idShared_ExecuteChildFSM 0x1409f58a0 ->
-- the child FSM's 0x140a37190). A child whose default is not immediate can be used; one whose default is
-- immediate is evaluated from its default (probe evaluation, no commitment): a deferred evaluation answers
-- "deferred" (Eternal's code 7, which defers the asking FSM's evaluation), a chain found is kept for the
-- child's next start (Eternal stores it on the child FSM, +0x700, and 0x140a3e620 takes it instead of
-- evaluating the default again), and no chain answers false.
function Machine:can_use(e, inst, target)
  if not target or target.disabled then return false end
  if not target.childFSM then return true end
  local def = self.graph.fsms[target.childFSM]
  if not def then return false end
  local d = def.states[def.default]
  if not self:is_immediate(d) then return true end
  local probe_inst = { def = def, state = d, entered_at = self.now(), depth = inst.depth + 1, probe = true }
  local chain = self:select(e, probe_inst, d, true, 0)
  if chain == false then return "deferred" end
  if not chain then return false end
  local last = def.states[chain[#chain].to]
  if self:is_done(last) then return false end
  local pipes = {}
  for _, link in ipairs(chain) do pipes[link] = self.probe_pipes[link] end
  self.use_chain[def.name] = { chain = chain, pipes = pipes }
  return true
end

-- ChildFinished for the state that is current in inst (0x140a00ae0 -> FUN_140a42550). A child FSM: its state
-- is done. A state of a class that carries its predecessor's action (OPTIONS.carries_action): that action's
-- end, or finished at once when it carries none or the action was ended (Eternal: no child in the record
-- answers "child fsm finished"; an ended child is not running). Any other state: its class's own work.
function Machine:child_done(e, inst, sdef)
  if sdef ~= inst.state then return false end
  if inst.child then return inst.child.state ~= nil and self:is_done(inst.child.state) end
  if self.opts.carries_action[sdef.class] then
    local a = inst.action
    if a == nil or a.ended then return true end
    local cls = self.act.states[a.sdef.class]
    return cls.finished(self:ctx(e, inst, a.sdef), a.sdef.params or {}) and true or false
  end
  local cls = self.act.states[sdef.class]
  if cls and cls.finished then return cls.finished(self:ctx(e, inst, sdef), sdef.params or {}) and true or false end
  return false
end

-- The action a state entered now runs (FUN_140a3f0c0): its own when its class has work that ends (a move, a turn,
-- a clip: the class's `finished`), the one of the state it was entered from when its class carries an action and
-- it starts no child FSM, else none. A child FSM state's action is the child (child_done reads inst.child).
function Machine:take_action(inst, sdef)
  local carried = inst.action
  inst.action = nil
  if sdef.childFSM and sdef.childFSM ~= "" then return end
  if self.opts.carries_action[sdef.class] then
    inst.action = carried
    return
  end
  local cls = self.act.states[sdef.class]
  if cls and cls.finished then inst.action = { sdef = sdef } end
end

-- ---------------------------------------------------------------- enter / exit ------------------
function Machine:run_snippets(ctx, list)
  for _, sn in ipairs(list or {}) do
    if type(sn) == "table" and sn.class then
      local p = sn.params or {}
      if not has_flag(p.flags, "DISABLED") then
        local f = self.act.snippets[sn.class]
        if not f then error("fsm: no script function for snippet " .. sn.class) end
        f(ctx, p)
      end
    end
  end
end

function Machine:new_instance(e, def_name, depth)
  local def = self.graph.fsms[def_name]
  if not def then error("fsm: no FSM named " .. tostring(def_name)) end
  local inst = { def = def, depth = depth or 0, state = nil, entered_at = self.now(), child = nil }
  self.windows[def.name] = 0       -- a starting FSM's interrupt window is closed (FUN_140a3e620)
  local ft = def.fsmType_new
  if type(ft) == "table" and ft.params then
    self:run_snippets({ m = self, e = e, inst = inst, fsm = def, A = self.adapter }, ft.params.onEnterSnippets)
  end
  self:enter_state(e, inst, def.default, nil)
  -- FUN_140a3e620: a chain the last CanUse probe of this FSM found is taken (and forgotten) at its start
  local kept = self.use_chain[def.name]
  if kept then
    self.use_chain[def.name] = nil
    for link, pipe in pairs(kept.pipes) do self.pipes[link] = pipe end
    self:commit(e, inst, kept.chain)
  end
  -- ... and the start runs one update at once (FUN_140a3e620 -> FUN_140a3f740): inside the parent's state enter
  -- for a child FSM, so the child's first update comes before the parent's timers_setOnEnter
  self:eval(e, inst)
  return inst
end

function Machine:exit_instance(e, inst)
  if inst.state and self.notes then
    self:note("X", string.format("%d\t%s\t%s\t%.3f", inst.depth, tostring(inst.def.name), tostring(inst.state.name),
      self:time_in_state(inst)))
  end
  if inst.state then self:exit_state(e, inst) end
  local ft = inst.def.fsmType_new
  if type(ft) == "table" and ft.params then
    self:run_snippets({ m = self, e = e, inst = inst, fsm = inst.def, A = self.adapter }, ft.params.onExitSnippets)
  end
end

-- FUN_140a0f950: tokens, onEnterSnippets, the class's enter (child FSM start), timers_setOnEnter.
function Machine:enter_state(e, inst, name, link, pipe)
  local sdef = inst.def.states[name]
  if not sdef then error("fsm: FSM " .. inst.def.name .. " has no state " .. tostring(name)) end
  local from = inst.state and inst.state.name or nil
  inst.state = sdef
  inst.enter_failed = nil
  inst.entered_at = self.now()
  inst.child = nil
  self:take_action(inst, sdef)
  self:record("enter", inst, from, name, link)
  local p = sdef.params or {}
  for _, tk in ipairs(p.tokens_required or {}) do
    if type(tk) == "table" and tk.token then token_take(self, tk.token) end
  end
  local ctx = self:ctx(e, inst, sdef)
  if pipe and self.opts.on_pipe then self.opts.on_pipe(ctx, pipe, link) end
  self:run_snippets(ctx, p.onEnterSnippets)
  local cls = self.act.states[sdef.class]
  if cls and cls.enter then cls.enter(ctx, p) end
  if sdef.childFSM and sdef.childFSM ~= "" then
    inst.child = self:new_instance(e, sdef.childFSM, inst.depth + 1)
  end
  for _, tr in ipairs(p.timers_setOnEnter or {}) do
    if type(tr) == "table" and tr.name then self:timer_set(tr.name, tr.range) end
  end
end

-- FUN_140a0fb80: the class's exit (child leaves first), tokens released, timers_setOnExit, the
-- minReEnterSeconds mark, onExitSnippets.
function Machine:exit_state(e, inst)
  local sdef = inst.state
  if inst.child then
    self:exit_instance(e, inst.child)
    inst.child = nil
  end
  local p = sdef.params or {}
  local ctx = self:ctx(e, inst, sdef)
  local cls = self.act.states[sdef.class]
  if cls and cls.exit then cls.exit(ctx, p) end
  -- FUN_140a421f0: a class without the keep flag ends the action it holds; the next state carries an ended one
  if inst.action and not self.opts.keeps_action[sdef.class] then inst.action = { ended = true } end
  for _, tk in ipairs(p.tokens_required or {}) do
    if type(tk) == "table" and tk.token then token_give(self, tk.token) end
  end
  for _, tr in ipairs(p.timers_setOnExit or {}) do
    if type(tr) == "table" and tr.name then self:timer_set(tr.name, tr.range) end
  end
  self.last_exit[sdef.name] = self.now()
  self:run_snippets(ctx, p.onExitSnippets)
  self:record("exit", inst, sdef.name, nil, nil)
  inst.state = nil
end

function Machine:commit(e, inst, chain)
  for _, link in ipairs(chain) do
    inst.left_after = self:time_in_state(inst)
    self:exit_state(e, inst)
    local ctx = self:ctx(e, inst, inst.def.states[link.from])
    -- FUN_140a3d040 (the transition take path 0x140a428ea): timers_setOnTaken, then the onTakenSnippets
    for _, tr in ipairs((link.params or {}).timers_setOnTaken or {}) do
      if type(tr) == "table" and tr.name then self:timer_set(tr.name, tr.range) end
    end
    self:run_snippets(ctx, (link.params or {}).onTakenSnippets)
    self:record("link", inst, link.from, link.to, link)
    local pipe = self.pipes[link]
    self.pipes[link] = nil
    self:enter_state(e, inst, link.to, link, pipe)
  end
end

-- ---------------------------------------------------------------- stepping ----------------------
-- One FSM update (FUN_140a3f740): child first, then the state's work, then the own links.
function Machine:eval(e, inst)
  -- once per update (FUN_140a3f740's next-update time): a child that its start already updated in this
  -- update is not updated again by its parent's next pass
  if inst.step_id == self.step_id then return end
  inst.step_id = self.step_id
  for _ = 1, self.opts.max_evaluations do
    if inst.child then self:eval(e, inst.child) end
    if self.stopped or not inst.state then return end
    local sdef = inst.state
    local p = sdef.params or {}
    local ctx = self:ctx(e, inst, sdef)
    local cls = self.act.states[sdef.class]
    if cls and cls.update then cls.update(ctx, p) end
    if p.workSnippets and not has_flag(p.flags, "FLAG_DISABLE_WORK") then self:run_snippets(ctx, p.workSnippets) end
    local chain = self:select(e, inst, sdef, false, 0)
    if not chain then return end
    -- a child FSM started by the transition took its first update inside the state's enter (new_instance)
    self:commit(e, inst, chain)
    if not has_flag((inst.state.params or {}).flags, "FLAG_UPDATE_IMMEDIATELY") then return end
  end
end

--- One FSM update now.
function Machine:step(e)
  if self.stopped then return false end
  self.last_step = self.now()
  self.step_id = self.step_id + 1
  fsm.purge_tokens(self)
  if not self.root then
    self.root = self:new_instance(e, self.opts.root or self.graph.root, 0)
  end
  self:eval(e, self.root)
  return true
end

--- Leave every running FSM (each state's exit, snippets, tokens, timers, innermost first) and forget the root:
-- the next step starts the machine at its default state again. Eternal's alert cycle does this to its combat FSM
-- when it leaves its behaviour state for a pain (ac_pain) and enters it again after (ac_default -> behaviors).
function Machine:leave(e)
  if not self.root then return false end
  self:exit_instance(e, self.root)
  self.root = nil
  return true
end

--- Call from the AI's think: one FSM update per think (Eternal updates every think).
function Machine:update(e)
  return self:step(e)
end

--- An event a condition reads (pain taken, aimed at): remember it, then update at once.
function Machine:notify(e, kind, data)
  self:remember(kind, data)
  return self:step(e)
end

--- Remember an event without updating (the game brain records the engine's pain reactions as
-- they arrive and updates once, in the think that follows, as Eternal's AI think does).
function Machine:remember(kind, data)
  self.events[kind] = { t = self.now(), data = data }
  if kind == "pain" then
    local h = self.pain_history
    h[#h + 1] = { t = self.now(), reaction = data and data.reaction, damage = data and data.damage or 0,
                  attacker = data and data.attacker, decl = data and data.decl }
    while #h > 64 do table.remove(h, 1) end
  end
end

function Machine:event_since(kind, seconds)
  local ev = self.events[kind]
  return ev ~= nil and self.now() - ev.t <= seconds, ev
end

function Machine:consume(kind)
  local ev = self.events[kind]
  self.events[kind] = nil
  return ev
end

--- Leave every state (exit snippets run: lasers off, tokens back), e.g. on death.
function Machine:stop(e, reason)
  if self.stopped then return end
  local chain, inst = {}, self.root
  while inst do chain[#chain + 1] = inst; inst = inst.child end
  for i = #chain, 1, -1 do
    local ins = chain[i]
    if ins.state then self:exit_state(e, ins) end
  end
  self.stopped = true
  self:record("stop", nil, nil, reason, nil)
  if self.opts.on_stop then self.opts.on_stop(self, e, reason) end
end

--- The active states, root first: { "<root fsm>/engage_primary", ... }.
function Machine:active()
  local out, inst = {}, self.root
  while inst do
    out[#out + 1] = inst.def.name .. "/" .. (inst.state and inst.state.name or "?")
    inst = inst.child
  end
  return out
end

function Machine:in_state(name)
  local inst = self.root
  while inst do
    if inst.state and inst.state.name == name then return true end
    inst = inst.child
  end
  return false
end

return fsm
