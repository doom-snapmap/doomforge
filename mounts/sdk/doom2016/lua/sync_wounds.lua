local M = { tries = 8, wait = 0.05 }

function M.copy(helper, target, nodes)
  local open, why = target:wounds_open()
  if open == nil then return nil, "the target's wounds could not be read (" .. tostring(why) .. ")" end
  local opened = {}
  for _, node in ipairs(open) do
    if nodes[node] then
      helper:run_event("ae_goreEnableByName", node)
      opened[#opened + 1] = node
    end
  end
  return opened
end

function M.bind_breaks(def, reg, say)
  reg, say = reg or on, say or warn or print
  reg.frame_event(def, "afbreak", function(helper, args)
    local ok, why = helper:break_constraint(args[1])
    if not ok then say(def .. ": cannot release " .. args[1] .. ": " .. tostring(why)) end
  end)
end

function M.bind(def, spec, reg, say, later)
  reg, say, later = reg or on, say or warn or print, later or after
  local nodes, said = {}, {}
  local first = #(spec.wound_root or "") + 1
  for _, n in ipairs(spec.nodes) do nodes[n:sub(first)] = true end
  local function report(key, problem)
    if said[key] then return end
    said[key] = true
    say(def .. ": " .. problem)
  end
  reg.spawn(def, function(helper)
    for decl, names in pairs(spec.hides or {}) do
      local ok, why = helper:wound_hides(decl, names)
      if not ok then report("hides:" .. decl, "cannot hide wound meshes for " .. decl .. ": " .. tostring(why)) end
    end
    local tries = 0
    local function copy()
      tries = tries + 1
      local target = helper:sync_partner()
      if not target then
        if later and tries < M.tries then later(M.wait, copy) end
        return
      end
      local ok, why = M.copy(helper, target, nodes)
      if not ok then report("copy", why) end
    end
    copy()
  end)
end

return M
