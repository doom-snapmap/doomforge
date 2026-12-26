/* vscript_graph.cpp -- Branch-and-Plug Logic Graph validator, idiomatic Lua 5.4.9
 * transpiler (.studio/logic/*.graph.json -> scripts/*.lua + .sourcemap.json + optional
 * 3-way CST-merged Custom SnapMap Logic Tile decl), and top-level df_vscript_init_doc /
 * df_vscript_compile_file / df_vscript_compile_mod entry points.
 * Pure 7-bit ASCII.
 */
#define WIN32_LEAN_AND_MEAN
#include <windows.h>

#include "vscript_internal.h"
#include "../audit/df_audit.h"
#include "../sim/df_sim.h"

#include <algorithm>
#include <cmath>
#include <cstdio>
#include <cstdlib>
#include <cstring>

namespace dfvs {

/* =====================================================================
 * Starter Logic Graph Templates (`df_vscript_init_doc`, kind == "logic")
 * ===================================================================== */

bool init_logic(const std::string &name, const std::string &tpl_raw,
                std::string &out_json, df_diag_list_t *diags)
{
    std::string tpl = lower(trim(tpl_raw.empty() ? "weapon-proc" : tpl_raw));
    std::string slug = ident(name);
    std::string out_lua = "scripts/" + slug + ".lua";

    if (tpl == "weapon-proc") {
        out_json =
            "{\n"
            "  \"format\": \"doomforge.logic/1\",\n"
            "  \"schema\": \"doomforge.vscript/1\",\n"
            "  \"kind\": \"logic\",\n"
            "  \"name\": " + json_str(slug) + ",\n"
            "  \"template\": \"weapon-proc\",\n"
            "  \"output\": " + json_str(out_lua) + ",\n"
            "  \"auto_host_guard\": true,\n"
            "  \"custom_snapmap_tile\": { \"enabled\": false, \"slug\": \"\", \"label\": \"\" },\n"
            "  \"nodes\": [\n"
            "    { \"id\": \"ev_fire\", \"type\": \"event.weapon_fire\", \"x\": 80, \"y\": 140, \"params\": {} },\n"
            "    { \"id\": \"roll_proc\", \"type\": \"flow.chance\", \"x\": 360, \"y\": 140, \"params\": { \"percent\": 35 } },\n"
            "    { \"id\": \"sync_proc\", \"type\": \"net.set_var\", \"x\": 640, \"y\": 120, \"params\": { \"key\": \"last_weapon_proc\", \"value\": true } }\n"
            "  ],\n"
            "  \"wires\": [\n"
            "    { \"id\": \"w1\", \"from\": { \"node\": \"ev_fire\", \"pin\": \"exec_out\" }, \"to\": { \"node\": \"roll_proc\", \"pin\": \"exec_in\" } },\n"
            "    { \"id\": \"w2\", \"from\": { \"node\": \"roll_proc\", \"pin\": \"true\" }, \"to\": { \"node\": \"sync_proc\", \"pin\": \"exec_in\" } }\n"
            "  ]\n"
            "}\n";
        return true;
    }
    if (tpl == "enemy-hooks") {
        out_json =
            "{\n"
            "  \"format\": \"doomforge.logic/1\",\n"
            "  \"schema\": \"doomforge.vscript/1\",\n"
            "  \"kind\": \"logic\",\n"
            "  \"name\": " + json_str(slug) + ",\n"
            "  \"template\": \"enemy-hooks\",\n"
            "  \"output\": " + json_str(out_lua) + ",\n"
            "  \"auto_host_guard\": true,\n"
            "  \"custom_snapmap_tile\": { \"enabled\": false, \"slug\": \"\", \"label\": \"\" },\n"
            "  \"nodes\": [\n"
            "    { \"id\": \"ev_dmg\", \"type\": \"event.actor_damaged\", \"x\": 80, \"y\": 120, \"params\": { \"def\": \"enemy\" } },\n"
            "    { \"id\": \"chk_alive\", \"type\": \"flow.is_alive\", \"x\": 360, \"y\": 120, \"params\": {} },\n"
            "    { \"id\": \"pulse_glow\", \"type\": \"api.entity:glow\", \"x\": 640, \"y\": 100, \"params\": { \"red\": 1.2, \"green\": 0.25, \"blue\": 0.1, \"seconds\": 0.2 } },\n"
            "    { \"id\": \"ev_kill\", \"type\": \"event.actor_killed\", \"x\": 80, \"y\": 320, \"params\": { \"def\": \"enemy\" } },\n"
            "    { \"id\": \"mark_kill\", \"type\": \"net.set_var\", \"x\": 360, \"y\": 320, \"params\": { \"key\": \"last_demon_slain\", \"value\": 1 } }\n"
            "  ],\n"
            "  \"wires\": [\n"
            "    { \"id\": \"w1\", \"from\": { \"node\": \"ev_dmg\", \"pin\": \"exec_out\" }, \"to\": { \"node\": \"chk_alive\", \"pin\": \"exec_in\" } },\n"
            "    { \"id\": \"w2\", \"from\": { \"node\": \"ev_dmg\", \"pin\": \"self\" }, \"to\": { \"node\": \"chk_alive\", \"pin\": \"target\" } },\n"
            "    { \"id\": \"w3\", \"from\": { \"node\": \"chk_alive\", \"pin\": \"true\" }, \"to\": { \"node\": \"pulse_glow\", \"pin\": \"exec_in\" } },\n"
            "    { \"id\": \"w4\", \"from\": { \"node\": \"ev_dmg\", \"pin\": \"self\" }, \"to\": { \"node\": \"pulse_glow\", \"pin\": \"self\" } },\n"
            "    { \"id\": \"w5\", \"from\": { \"node\": \"ev_kill\", \"pin\": \"exec_out\" }, \"to\": { \"node\": \"mark_kill\", \"pin\": \"exec_in\" } }\n"
            "  ]\n"
            "}\n";
        return true;
    }
    if (tpl == "custom-tile") {
        std::string label = humanize(slug);
        out_json =
            "{\n"
            "  \"format\": \"doomforge.logic/1\",\n"
            "  \"schema\": \"doomforge.vscript/1\",\n"
            "  \"kind\": \"logic\",\n"
            "  \"name\": " + json_str(slug) + ",\n"
            "  \"template\": \"custom-tile\",\n"
            "  \"output\": " + json_str(out_lua) + ",\n"
            "  \"auto_host_guard\": true,\n"
            "  \"custom_snapmap_tile\": {\n"
            "    \"enabled\": true,\n"
            "    \"slug\": " + json_str(slug) + ",\n"
            "    \"label\": " + json_str(label) + ",\n"
            "    \"description\": \"Triggers scripted logic and fires the downstream SnapMap output.\",\n"
            "    \"category\": \"Custom Logic\",\n"
            "    \"inputs\": [\"trigger\"],\n"
            "    \"outputs\": [\"on_triggered\"]\n"
            "  },\n"
            "  \"nodes\": [\n"
            "    { \"id\": \"ev_in\", \"type\": \"event.snapmap_input\", \"x\": 80, \"y\": 160, \"params\": { \"node_type\": " + json_str(slug) + ", \"pin\": \"trigger\" } },\n"
            "    { \"id\": \"fire_out\", \"type\": \"snapmap.fire_output\", \"x\": 420, \"y\": 160, \"params\": { \"output\": \"on_triggered\" } }\n"
            "  ],\n"
            "  \"wires\": [\n"
            "    { \"id\": \"w1\", \"from\": { \"node\": \"ev_in\", \"pin\": \"exec_out\" }, \"to\": { \"node\": \"fire_out\", \"pin\": \"exec_in\" } },\n"
            "    { \"id\": \"w2\", \"from\": { \"node\": \"ev_in\", \"pin\": \"node\" }, \"to\": { \"node\": \"fire_out\", \"pin\": \"node\" } },\n"
            "    { \"id\": \"w3\", \"from\": { \"node\": \"ev_in\", \"pin\": \"activator\" }, \"to\": { \"node\": \"fire_out\", \"pin\": \"activator\" } }\n"
            "  ]\n"
            "}\n";
        return true;
    }
    if (tpl == "coop-event") {
        out_json =
            "{\n"
            "  \"format\": \"doomforge.logic/1\",\n"
            "  \"schema\": \"doomforge.vscript/1\",\n"
            "  \"kind\": \"logic\",\n"
            "  \"name\": " + json_str(slug) + ",\n"
            "  \"template\": \"coop-event\",\n"
            "  \"output\": " + json_str(out_lua) + ",\n"
            "  \"auto_host_guard\": true,\n"
            "  \"custom_snapmap_tile\": { \"enabled\": false, \"slug\": \"\", \"label\": \"\" },\n"
            "  \"nodes\": [\n"
            "    { \"id\": \"ev_start\", \"type\": \"event.map_start\", \"x\": 80, \"y\": 140, \"params\": {} },\n"
            "    { \"id\": \"host_gate\", \"type\": \"flow.is_host\", \"x\": 340, \"y\": 140, \"params\": {} },\n"
            "    { \"id\": \"init_var\", \"type\": \"net.set_var\", \"x\": 620, \"y\": 120, \"params\": { \"key\": \"arena_stage\", \"value\": 1 } }\n"
            "  ],\n"
            "  \"wires\": [\n"
            "    { \"id\": \"w1\", \"from\": { \"node\": \"ev_start\", \"pin\": \"exec_out\" }, \"to\": { \"node\": \"host_gate\", \"pin\": \"exec_in\" } },\n"
            "    { \"id\": \"w2\", \"from\": { \"node\": \"host_gate\", \"pin\": \"true\" }, \"to\": { \"node\": \"init_var\", \"pin\": \"exec_in\" } }\n"
            "  ]\n"
            "}\n";
        return true;
    }
    if (tpl == "hud-reactive") {
        out_json =
            "{\n"
            "  \"format\": \"doomforge.logic/1\",\n"
            "  \"schema\": \"doomforge.vscript/1\",\n"
            "  \"kind\": \"logic\",\n"
            "  \"name\": " + json_str(slug) + ",\n"
            "  \"template\": \"hud-reactive\",\n"
            "  \"output\": " + json_str(out_lua) + ",\n"
            "  \"auto_host_guard\": true,\n"
            "  \"custom_snapmap_tile\": { \"enabled\": false, \"slug\": \"\", \"label\": \"\" },\n"
            "  \"nodes\": [\n"
            "    { \"id\": \"ev_paint\", \"type\": \"on.hud_paint\", \"x\": 80, \"y\": 140, \"params\": { \"key\": \"visor_status\" } },\n"
            "    { \"id\": \"draw_lbl\", \"type\": \"api.hud.text\", \"x\": 380, \"y\": 140, \"params\": { \"x\": 32, \"y\": 32, \"text\": \"PRAETOR LINK ACTIVE\" } }\n"
            "  ],\n"
            "  \"wires\": [\n"
            "    { \"id\": \"w1\", \"from\": { \"node\": \"ev_paint\", \"pin\": \"exec_out\" }, \"to\": { \"node\": \"draw_lbl\", \"pin\": \"exec_in\" } }\n"
            "  ]\n"
            "}\n";
        return true;
    }
    diag(diags, DF_SEV_ERROR, "VS_BAD_TEMPLATE", "", 0,
         "Unknown logic template '" + tpl_raw +
         "'; expected weapon-proc, enemy-hooks, custom-tile, coop-event, or hud-reactive.");
    return false;
}

/* =====================================================================
 * Logic Graph AST, Validation & Lua 5.4.9 Transpiler
 * ===================================================================== */

namespace {

enum RealmCtx {
    RCTX_SERVER = 0,
    RCTX_CLIENT = 1,
    RCTX_SHARED = 2
};

struct GNode {
    std::string id;
    std::string raw_type;
    const NodeDef *def = nullptr;
    const df_jval_t *params = nullptr;
    const df_jval_t *raw_obj = nullptr;
    /* Custom inline pins for lua.inline */
    std::vector<PinDef> custom_ins;
    std::vector<PinDef> custom_outs;
    std::string inline_mode;  /* "statement" or "expression" */
    std::string inline_code;
    std::string inline_realm; /* "shared", "server", "client" */
};

struct GWire {
    std::string id;
    std::string from_node;
    std::string from_pin;
    std::string to_node;
    std::string to_pin;
    bool is_exec = false;
};

static bool is_exec_in_name(const std::string &p)
{
    return p == "exec_in" || p == "exec" || p == "in";
}

static std::string normalize_exec_out_name(const NodeDef *def, const std::string &p)
{
    if (p == "exec_out" || p == "exec" || p == "out" || p == "then") {
        if (def && def->has_exec_out("exec")) return "exec";
        if (def && !def->exec_outs.empty() && p == "exec_out") return def->exec_outs[0];
    }
    return p;
}

static bool node_accepts_exec_in(const GNode &n)
{
    if (n.raw_type == "lua.inline") return n.inline_mode != "expression";
    return n.def && n.def->exec_in;
}

static bool node_has_exec_out(const GNode &n, const std::string &pin_raw, std::string &canon)
{
    if (n.raw_type == "lua.inline") {
        if (n.inline_mode == "expression") return false;
        if (pin_raw == "exec_out" || pin_raw == "exec" || pin_raw == "out") {
            canon = "exec";
            return true;
        }
        return false;
    }
    if (!n.def) return false;
    std::string c = normalize_exec_out_name(n.def, pin_raw);
    if (n.def->has_exec_out(c)) {
        canon = c;
        return true;
    }
    return false;
}

static const PinDef *node_find_data_in(const GNode &n, const std::string &pin_name)
{
    for (const auto &p : n.custom_ins) if (p.name == pin_name) return &p;
    if (!n.def) return nullptr;
    const PinDef *found = n.def->find_input(pin_name);
    if (found) return found;
    if (pin_name == "value" && n.def->inputs.size() == 1) return &n.def->inputs[0];
    return nullptr;
}

static const PinDef *node_find_data_out(const GNode &n, const std::string &pin_name)
{
    for (const auto &p : n.custom_outs) if (p.name == pin_name) return &p;
    if (!n.def) return nullptr;
    const PinDef *found = n.def->find_output(pin_name);
    if (found) return found;
    if ((pin_name == "result" || pin_name == "value" || pin_name == "out") && !n.def->outputs.empty()) {
        return &n.def->outputs[0];
    }
    return nullptr;
}

static bool node_is_server_only(const GNode &n)
{
    if (n.raw_type == "lua.inline") return n.inline_realm == "server";
    return n.def && n.def->server_only();
}

static std::string format_lua_literal(const df_jval_t *v, const std::string &pin_type)
{
    if (!v || v->type == DF_JSON_NULL) {
        if (pin_type == "number") return "0";
        if (pin_type == "boolean") return "false";
        if (pin_type == "string" || pin_type == "asset") return "\"\"";
        if (pin_type == "vec3") return "Vec3(0, 0, 0)";
        if (pin_type == "table") return "{}";
        return "nil";
    }
    if (v->type == DF_JSON_BOOL) return v->bval ? "true" : "false";
    if (v->type == DF_JSON_NUMBER) return v->is_int ? std::to_string((long long)v->ival) : fmt_num(v->nval);
    if (v->type == DF_JSON_STRING) {
        std::string s = v->sval ? std::string(v->sval, v->slen) : std::string();
        if (pin_type == "number") {
            char *e = nullptr;
            double d = strtod(s.c_str(), &e);
            if (e && *e == '\0' && e != s.c_str()) return fmt_num(d);
            return "0";
        }
        if (pin_type == "boolean") {
            return (_stricmp(s.c_str(), "true") == 0 || strcmp(s.c_str(), "1") == 0) ? "true" : "false";
        }
        return lua_quote(s);
    }
    if (v->type == DF_JSON_ARRAY) {
        if (pin_type == "vec3" && v->count >= 3) {
            return "Vec3(" + format_lua_literal(v->items[0], "number") + ", " +
                   format_lua_literal(v->items[1], "number") + ", " +
                   format_lua_literal(v->items[2], "number") + ")";
        }
        std::string o = "{ ";
        for (size_t i = 0; i < v->count; i++) {
            if (i) o += ", ";
            o += format_lua_literal(v->items[i], "any");
        }
        o += " }";
        return o;
    }
    if (v->type == DF_JSON_OBJECT) {
        if (pin_type == "vec3" || (jhas(v, "x") && jhas(v, "y") && jhas(v, "z"))) {
            return "Vec3(" + fmt_num(jnum(v, "x", 0.0)) + ", " +
                   fmt_num(jnum(v, "y", 0.0)) + ", " +
                   fmt_num(jnum(v, "z", 0.0)) + ")";
        }
        std::string o = "{ ";
        for (size_t i = 0; i < v->count; i++) {
            if (i) o += ", ";
            std::string k = v->pairs[i].key ? v->pairs[i].key : "";
            o += "[" + lua_quote(k) + "] = " + format_lua_literal(v->pairs[i].val, "any");
        }
        o += " }";
        return o;
    }
    return "nil";
}

struct GraphCtx {
    std::string doc_rel;
    bool auto_host_guard = true;
    std::vector<GNode> nodes;
    std::unordered_map<std::string, size_t> by_id;
    std::vector<GWire> wires;
    /* exec_adj[node_idx][exec_out_pin] -> list of target node_idx */
    std::vector<std::map<std::string, std::vector<size_t>>> exec_adj;
    /* data_in_wire[node_idx][in_pin] -> (src_node_idx, src_out_pin) */
    std::vector<std::map<std::string, std::pair<size_t, std::string>>> data_in;
};

struct ScopeState {
    /* bound Lua expression for (node_idx, out_pin) */
    std::map<std::pair<size_t, std::string>, std::string> values;
    RealmCtx realm = RCTX_SHARED;
};

static std::string eval_input(const GraphCtx &g, size_t nidx, const std::string &pin_name,
                              const std::string &pin_type, bool optional,
                              LuaWriter &w, ScopeState &sc, bool *out_present = nullptr);

static std::string eval_pure_node(const GraphCtx &g, size_t nidx, const std::string &out_pin,
                                  LuaWriter &w, ScopeState &sc)
{
    auto key = std::make_pair(nidx, out_pin);
    auto it = sc.values.find(key);
    if (it != sc.values.end()) return it->second;

    const GNode &n = g.nodes[nidx];
    const std::string &id = n.def ? n.def->id : n.raw_type;
    std::string vprefix = "_v_" + ident(n.id);

    auto bin_num = [&](const char *op) -> std::string {
        std::string a = eval_input(g, nidx, "a", "number", false, w, sc);
        std::string b = eval_input(g, nidx, "b", "number", false, w, sc);
        return "(" + a + " " + op + " " + b + ")";
    };

    std::string expr = "nil";
    if (id == "math.number") expr = eval_input(g, nidx, "value", "number", false, w, sc);
    else if (id == "math.boolean") expr = eval_input(g, nidx, "value", "boolean", false, w, sc);
    else if (id == "math.string") expr = eval_input(g, nidx, "value", "string", false, w, sc);
    else if (id == "math.add") expr = bin_num("+");
    else if (id == "math.sub") expr = bin_num("-");
    else if (id == "math.mul") expr = bin_num("*");
    else if (id == "math.div") {
        std::string a = eval_input(g, nidx, "a", "number", false, w, sc);
        std::string b = eval_input(g, nidx, "b", "number", false, w, sc);
        expr = "((" + b + " ~= 0) and (" + a + " / " + b + ") or 0)";
    } else if (id == "math.min") {
        expr = "math.min(" + eval_input(g, nidx, "a", "number", false, w, sc) + ", " +
               eval_input(g, nidx, "b", "number", false, w, sc) + ")";
    } else if (id == "math.max") {
        expr = "math.max(" + eval_input(g, nidx, "a", "number", false, w, sc) + ", " +
               eval_input(g, nidx, "b", "number", false, w, sc) + ")";
    } else if (id == "math.abs") {
        expr = "math.abs(" + eval_input(g, nidx, "a", "number", false, w, sc) + ")";
    } else if (id == "math.clamp") {
        std::string val = eval_input(g, nidx, "value", "number", false, w, sc);
        std::string lo = eval_input(g, nidx, "min", "number", false, w, sc);
        std::string hi = eval_input(g, nidx, "max", "number", false, w, sc);
        expr = "math.max(" + lo + ", math.min(" + hi + ", " + val + "))";
    } else if (id == "math.lerp") {
        std::string a = eval_input(g, nidx, "a", "number", false, w, sc);
        std::string b = eval_input(g, nidx, "b", "number", false, w, sc);
        std::string t = eval_input(g, nidx, "t", "number", false, w, sc);
        expr = "(" + a + " + (" + b + " - " + a + ") * " + t + ")";
    } else if (id == "math.random_range") {
        std::string lo = eval_input(g, nidx, "min", "number", false, w, sc);
        std::string hi = eval_input(g, nidx, "max", "number", false, w, sc);
        expr = "(" + lo + " + math.random() * (" + hi + " - " + lo + "))";
    } else if (id == "math.not") {
        expr = "(not " + eval_input(g, nidx, "a", "boolean", false, w, sc) + ")";
    } else if (id == "math.and") {
        expr = "(" + eval_input(g, nidx, "a", "boolean", false, w, sc) + " and " +
               eval_input(g, nidx, "b", "boolean", false, w, sc) + ")";
    } else if (id == "math.or") {
        expr = "(" + eval_input(g, nidx, "a", "boolean", false, w, sc) + " or " +
               eval_input(g, nidx, "b", "boolean", false, w, sc) + ")";
    } else if (id == "vec3.make") {
        expr = "Vec3(" + eval_input(g, nidx, "x", "number", false, w, sc) + ", " +
               eval_input(g, nidx, "y", "number", false, w, sc) + ", " +
               eval_input(g, nidx, "z", "number", false, w, sc) + ")";
    } else if (id == "vec3.add") {
        expr = "(Vec3(" + eval_input(g, nidx, "a", "vec3", false, w, sc) + ") + Vec3(" +
               eval_input(g, nidx, "b", "vec3", false, w, sc) + "))";
    } else if (id == "vec3.sub") {
        expr = "(Vec3(" + eval_input(g, nidx, "a", "vec3", false, w, sc) + ") - Vec3(" +
               eval_input(g, nidx, "b", "vec3", false, w, sc) + "))";
    } else if (id == "vec3.scale") {
        expr = "(Vec3(" + eval_input(g, nidx, "v", "vec3", false, w, sc) + ") * " +
               eval_input(g, nidx, "s", "number", false, w, sc) + ")";
    } else if (id == "vec3.length") {
        expr = "Vec3(" + eval_input(g, nidx, "v", "vec3", false, w, sc) + "):length()";
    } else if (id == "vec3.distance") {
        expr = "Vec3(" + eval_input(g, nidx, "a", "vec3", false, w, sc) + "):distance(Vec3(" +
               eval_input(g, nidx, "b", "vec3", false, w, sc) + "))";
    } else if (id == "vec3.normalize") {
        expr = "Vec3(" + eval_input(g, nidx, "v", "vec3", false, w, sc) + "):normalized()";
    } else if (id == "vec3.split") {
        size_t tok = w.begin_node(n.id);
        std::string vec = eval_input(g, nidx, "v", "vec3", false, w, sc);
        w.line("local " + vprefix + " = Vec3(" + vec + ")");
        w.end_node(tok);
        sc.values[std::make_pair(nidx, "x")] = vprefix + ".x";
        sc.values[std::make_pair(nidx, "y")] = vprefix + ".y";
        sc.values[std::make_pair(nidx, "z")] = vprefix + ".z";
        return sc.values[key];
    } else if (id == "net.get_var") {
        expr = "net.var(" + eval_input(g, nidx, "key", "string", false, w, sc) + ")";
    } else if (n.raw_type == "lua.inline" && n.inline_mode == "expression") {
        std::string code = n.inline_code.empty() ? "nil" : n.inline_code;
        for (const auto &p : n.custom_ins) {
            std::string val = eval_input(g, nidx, p.name, p.type, p.optional, w, sc);
            std::string ph = "{" + p.name + "}";
            size_t pos = 0;
            while ((pos = code.find(ph, pos)) != std::string::npos) {
                code.replace(pos, ph.size(), "(" + val + ")");
                pos += val.size() + 2;
            }
        }
        expr = "(" + code + ")";
    } else if (n.def) {
        if (n.def->form == "property") {
            expr = n.def->call;
        } else if (n.def->form == "member_property") {
            std::string self_e = eval_input(g, nidx, "self", "entity", false, w, sc);
            expr = "(" + self_e + " and " + self_e + "." + n.def->call + " or nil)";
        } else {
            /* Pure engine API field/global/method call */
            std::vector<std::string> call_args;
            for (const auto &ca : n.def->args) {
                bool present = false;
                std::string ae = eval_input(g, nidx, ca.name, ca.type, ca.optional, w, sc, &present);
                if (!ca.optional || present) call_args.push_back(ae);
            }
            std::string arg_list;
            for (size_t i = 0; i < call_args.size(); i++) {
                if (i) arg_list += ", ";
                arg_list += call_args[i];
            }
            if (n.def->form == "method") {
                std::string self_e = eval_input(g, nidx, "self", "entity", false, w, sc);
                expr = "(" + self_e + " and " + self_e + ":" + n.def->call + "(" + arg_list + ") or nil)";
            } else {
                expr = n.def->call + "(" + arg_list + ")";
            }
        }
    }

    size_t tok = w.begin_node(n.id);
    if (n.def && n.def->outputs.size() > 1) {
        std::string lhs;
        for (size_t i = 0; i < n.def->outputs.size(); i++) {
            if (i) lhs += ", ";
            std::string vn = vprefix + "_" + ident(n.def->outputs[i].name);
            lhs += vn;
            sc.values[std::make_pair(nidx, n.def->outputs[i].name)] = vn;
        }
        w.line("local " + lhs + " = " + expr);
    } else {
        std::string out_name = (n.def && !n.def->outputs.empty()) ? n.def->outputs[0].name : "out";
        w.line("local " + vprefix + " = " + expr);
        sc.values[std::make_pair(nidx, out_name)] = vprefix;
        sc.values[std::make_pair(nidx, "out")] = vprefix;
    }
    w.end_node(tok);
    auto it2 = sc.values.find(key);
    return it2 != sc.values.end() ? it2->second : vprefix;
}

static std::string eval_input(const GraphCtx &g, size_t nidx, const std::string &pin_name,
                              const std::string &pin_type, bool optional,
                              LuaWriter &w, ScopeState &sc, bool *out_present)
{
    auto wit = g.data_in[nidx].find(pin_name);
    if (wit != g.data_in[nidx].end()) {
        if (out_present) *out_present = true;
        size_t src_idx = wit->second.first;
        const std::string &src_pin = wit->second.second;
        auto bit = sc.values.find(std::make_pair(src_idx, src_pin));
        if (bit != sc.values.end()) return bit->second;
        return eval_pure_node(g, src_idx, src_pin, w, sc);
    }
    const GNode &n = g.nodes[nidx];
    const df_jval_t *pv = jget(n.params, pin_name.c_str());
    if (pv && pv->type != DF_JSON_NULL) {
        if (out_present) *out_present = true;
        return format_lua_literal(pv, pin_type);
    }
    if (out_present) *out_present = false;
    if (optional) return "nil";
    return format_lua_literal(nullptr, pin_type);
}

static void emit_exec_chain(const GraphCtx &g, const std::vector<size_t> &targets,
                            LuaWriter &w, ScopeState sc);

static void emit_exec_node(const GraphCtx &g, size_t nidx, LuaWriter &w, ScopeState &sc)
{
    const GNode &n = g.nodes[nidx];
    const std::string &id = n.def ? n.def->id : n.raw_type;
    bool needs_host_wrap = (sc.realm == RCTX_SHARED && g.auto_host_guard && node_is_server_only(n));

    auto targets_for = [&](const std::string &epin) -> std::vector<size_t> {
        auto it = g.exec_adj[nidx].find(epin);
        return it == g.exec_adj[nidx].end() ? std::vector<size_t>() : it->second;
    };

    /* Flow / Branch nodes */
    if (id == "flow.branch") {
        std::string cond = eval_input(g, nidx, "cond", "boolean", false, w, sc);
        size_t tok = w.begin_node(n.id);
        w.line("if " + cond + " then");
        w.indent();
        emit_exec_chain(g, targets_for("true"), w, sc);
        auto fb = targets_for("false");
        if (!fb.empty()) {
            w.dedent();
            w.line("else");
            w.indent();
            emit_exec_chain(g, fb, w, sc);
        }
        w.dedent();
        w.line("end");
        w.end_node(tok);
        return;
    }
    if (id == "flow.compare") {
        std::string a = eval_input(g, nidx, "a", "any", false, w, sc);
        std::string b = eval_input(g, nidx, "b", "any", false, w, sc);
        std::string op = jstr(n.params, "op", "==");
        if (op != "==" && op != "~=" && op != "<" && op != "<=" && op != ">" && op != ">=") op = "==";
        size_t tok = w.begin_node(n.id);
        w.line("if (" + a + " " + op + " " + b + ") then");
        w.indent();
        emit_exec_chain(g, targets_for("true"), w, sc);
        auto fb = targets_for("false");
        if (!fb.empty()) {
            w.dedent();
            w.line("else");
            w.indent();
            emit_exec_chain(g, fb, w, sc);
        }
        w.dedent();
        w.line("end");
        w.end_node(tok);
        return;
    }
    if (id == "flow.is_host") {
        size_t tok = w.begin_node(n.id);
        w.line("if net.is_host() then");
        w.indent();
        ScopeState host_sc = sc;
        host_sc.realm = RCTX_SERVER;
        emit_exec_chain(g, targets_for("true"), w, host_sc);
        auto fb = targets_for("false");
        if (!fb.empty()) {
            w.dedent();
            w.line("else");
            w.indent();
            ScopeState cli_sc = sc;
            cli_sc.realm = RCTX_CLIENT;
            emit_exec_chain(g, fb, w, cli_sc);
        }
        w.dedent();
        w.line("end");
        w.end_node(tok);
        return;
    }
    if (id == "flow.cooldown") {
        bool has_sec = false;
        std::string sec = eval_input(g, nidx, "seconds", "number", true, w, sc, &has_sec);
        if (!has_sec) sec = "1.0";
        std::string key = lua_quote(n.id);
        std::string tv = "_t_" + ident(n.id);
        size_t tok = w.begin_node(n.id);
        w.line("local " + tv + " = now()");
        w.line("if (not _df_cd[" + key + "]) or (" + tv + " >= _df_cd[" + key + "]) then");
        w.indent();
        w.line("_df_cd[" + key + "] = " + tv + " + " + sec);
        emit_exec_chain(g, targets_for("true"), w, sc);
        auto fb = targets_for("false");
        if (!fb.empty()) {
            w.dedent();
            w.line("else");
            w.indent();
            emit_exec_chain(g, fb, w, sc);
        }
        w.dedent();
        w.line("end");
        w.end_node(tok);
        return;
    }
    if (id == "flow.chance") {
        bool has_pct = false;
        std::string pct = eval_input(g, nidx, "percent", "number", true, w, sc, &has_pct);
        if (!has_pct) pct = "50";
        size_t tok = w.begin_node(n.id);
        w.line("if (math.random() * 100.0) < (" + pct + ") then");
        w.indent();
        emit_exec_chain(g, targets_for("true"), w, sc);
        auto fb = targets_for("false");
        if (!fb.empty()) {
            w.dedent();
            w.line("else");
            w.indent();
            emit_exec_chain(g, fb, w, sc);
        }
        w.dedent();
        w.line("end");
        w.end_node(tok);
        return;
    }
    if (id == "flow.is_alive") {
        std::string tgt = eval_input(g, nidx, "target", "entity", false, w, sc);
        size_t tok = w.begin_node(n.id);
        w.line("if (" + tgt + " ~= nil and " + tgt + ":alive()) then");
        w.indent();
        emit_exec_chain(g, targets_for("true"), w, sc);
        auto fb = targets_for("false");
        if (!fb.empty()) {
            w.dedent();
            w.line("else");
            w.indent();
            emit_exec_chain(g, fb, w, sc);
        }
        w.dedent();
        w.line("end");
        w.end_node(tok);
        return;
    }
    if (id == "flow.for_each") {
        std::string lst = eval_input(g, nidx, "list", "table", false, w, sc);
        std::string iv = "_idx_" + ident(n.id);
        std::string itv = "_item_" + ident(n.id);
        size_t tok = w.begin_node(n.id);
        w.line("for " + iv + ", " + itv + " in ipairs(" + lst + " or {}) do");
        w.indent();
        ScopeState loop_sc = sc;
        loop_sc.values[std::make_pair(nidx, "index")] = iv;
        loop_sc.values[std::make_pair(nidx, "item")] = itv;
        emit_exec_chain(g, targets_for("loop"), w, loop_sc);
        w.dedent();
        w.line("end");
        w.end_node(tok);
        emit_exec_chain(g, targets_for("done"), w, sc);
        return;
    }
    if (id == "flow.sequence") {
        size_t tok = w.begin_node(n.id);
        for (int k = 0; k < 4; k++) {
            emit_exec_chain(g, targets_for("then_" + std::to_string(k)), w, sc);
        }
        w.end_node(tok);
        return;
    }

    /* Structural Action & Inline Lua nodes */
    if (id == "net.set_var") {
        std::string k = eval_input(g, nidx, "key", "string", false, w, sc);
        std::string v = eval_input(g, nidx, "value", "any", false, w, sc);
        size_t tok = w.begin_node(n.id);
        if (needs_host_wrap) { w.line("if net.is_host() then"); w.indent(); }
        w.line("net.set_var(" + k + ", " + v + ")");
        if (needs_host_wrap) { w.dedent(); w.line("end"); }
        w.end_node(tok);
        emit_exec_chain(g, targets_for("exec"), w, sc);
        return;
    }
    if (id == "snapmap.fire_output") {
        std::string nd = eval_input(g, nidx, "node", "entity", false, w, sc);
        std::string out_pin = eval_input(g, nidx, "output", "string", false, w, sc);
        bool has_act = false;
        std::string act = eval_input(g, nidx, "activator", "entity", true, w, sc, &has_act);
        size_t tok = w.begin_node(n.id);
        if (needs_host_wrap) { w.line("if net.is_host() then"); w.indent(); }
        w.line("if " + nd + " ~= nil then");
        w.indent();
        if (has_act && act != "nil") w.line(nd + ":fire_output(" + out_pin + ", " + act + ")");
        else w.line(nd + ":fire_output(" + out_pin + ")");
        w.dedent();
        w.line("end");
        if (needs_host_wrap) { w.dedent(); w.line("end"); }
        w.end_node(tok);
        emit_exec_chain(g, targets_for("exec"), w, sc);
        return;
    }
    if (n.raw_type == "lua.inline") {
        std::string code = n.inline_code;
        for (const auto &p : n.custom_ins) {
            std::string val = eval_input(g, nidx, p.name, p.type, p.optional, w, sc);
            std::string ph = "{" + p.name + "}";
            size_t pos = 0;
            while ((pos = code.find(ph, pos)) != std::string::npos) {
                code.replace(pos, ph.size(), val);
                pos += val.size();
            }
        }
        size_t tok = w.begin_node(n.id);
        if (needs_host_wrap) { w.line("if net.is_host() then"); w.indent(); }
        for (const auto &p : n.custom_outs) {
            std::string vn = "_inl_" + ident(n.id) + "_" + ident(p.name);
            w.line("local " + vn + " = nil");
            sc.values[std::make_pair(nidx, p.name)] = vn;
        }
        for (const auto &ln : split_lines(code)) w.line(ln);
        if (needs_host_wrap) { w.dedent(); w.line("end"); }
        w.end_node(tok);
        emit_exec_chain(g, targets_for("exec"), w, sc);
        return;
    }

    /* Generic 784-API & 16-Kit action call */
    if (!n.def) return;
    std::string self_expr;
    if (n.def->form == "method") {
        self_expr = eval_input(g, nidx, "self", n.def->on == "player" ? "player" : "entity", false, w, sc);
    }
    std::vector<std::string> arg_exprs;
    for (const auto &ca : n.def->args) {
        if (ca.type == "callback") {
            auto cb_targets = targets_for(ca.name);
            std::string params_list;
            ScopeState cb_sc = sc;
            for (size_t pi = 0; pi < ca.callback_params.size(); pi++) {
                if (pi) params_list += ", ";
                std::string pvar = "_cb_" + ident(n.id) + "_" + ident(ca.callback_params[pi].name);
                params_list += pvar;
                cb_sc.values[std::make_pair(nidx, ca.name + "_" + ca.callback_params[pi].name)] = pvar;
            }
            LuaWriter sub;
            emit_exec_chain(g, cb_targets, sub, cb_sc);
            std::string fn = "function(" + params_list + ")";
            auto slines = split_lines(sub.text());
            if (slines.empty()) {
                fn += " end";
            } else {
                fn += "\n";
                for (const auto &sl : slines) fn += "    " + sl + "\n";
                fn += "end";
            }
            arg_exprs.push_back(fn);
        } else {
            bool present = false;
            std::string ae = eval_input(g, nidx, ca.name, ca.type, ca.optional, w, sc, &present);
            if (n.def->cheatkeep && ca.type == "number") {
                ae = "math.max(0, math.floor(" + ae + "))";
            }
            if (!ca.optional || present) arg_exprs.push_back(ae);
        }
    }
    /* Strip trailing literal "nil" arguments for clean idiomatic Lua */
    while (!arg_exprs.empty() && arg_exprs.back() == "nil") arg_exprs.pop_back();
    std::string args_joined;
    for (size_t i = 0; i < arg_exprs.size(); i++) {
        if (i) args_joined += ", ";
        args_joined += arg_exprs[i];
    }

    std::string call_str;
    if (n.def->form == "kit") {
        call_str = n.def->kit_local + (n.def->kit_method ? ":" : ".") + n.def->call + "(" + args_joined + ")";
    } else if (n.def->form == "method") {
        call_str = self_expr + ":" + n.def->call + "(" + args_joined + ")";
    } else {
        call_str = n.def->call + "(" + args_joined + ")";
    }

    /* Check if any downstream wire actually reads this action node's return pin(s) */
    bool outputs_used = false;
    for (const auto &w_it : g.wires) {
        if (!w_it.is_exec && w_it.from_node == n.id) {
            outputs_used = true;
            break;
        }
    }

    size_t tok = w.begin_node(n.id);
    std::vector<std::string> out_vars;
    if (outputs_used && !n.def->outputs.empty()) {
        std::string decl_vars;
        for (size_t i = 0; i < n.def->outputs.size(); i++) {
            if (i) decl_vars += ", ";
            std::string vn = "_r_" + ident(n.id) + (i == 0 ? "" : ("_" + std::to_string(i + 1)));
            out_vars.push_back(vn);
            decl_vars += vn;
            sc.values[std::make_pair(nidx, n.def->outputs[i].name)] = vn;
        }
        if (needs_host_wrap || n.def->form == "method") w.line("local " + decl_vars);
    }

    if (needs_host_wrap) { w.line("if net.is_host() then"); w.indent(); }
    if (n.def->form == "method") {
        w.line("if " + self_expr + " ~= nil then");
        w.indent();
    }
    if (!out_vars.empty()) {
        std::string lhs;
        for (size_t i = 0; i < out_vars.size(); i++) {
            if (i) lhs += ", ";
            lhs += out_vars[i];
        }
        if (!needs_host_wrap && n.def->form != "method") w.line("local " + lhs + " = " + call_str);
        else w.line(lhs + " = " + call_str);
    } else {
        for (const auto &ln : split_lines(call_str)) w.line(ln);
    }
    if (n.def->form == "method") {
        w.dedent();
        w.line("end");
    }
    if (needs_host_wrap) { w.dedent(); w.line("end"); }
    w.end_node(tok);

    emit_exec_chain(g, targets_for("exec"), w, sc);
}

static void emit_exec_chain(const GraphCtx &g, const std::vector<size_t> &targets,
                            LuaWriter &w, ScopeState sc)
{
    for (size_t tidx : targets) emit_exec_node(g, tidx, w, sc);
}

static std::string build_tile_sedef_decl(const std::string &slug, const std::string &label,
                                         const std::string &desc, const std::string &category,
                                         const std::vector<std::string> &inputs,
                                         const std::vector<std::string> &outputs)
{
    std::string o;
    o += "{\n";
    o += "\tinherit = \"logic/relay\";\n";
    o += "\tedit = {\n";
    o += "\t\tdisplayNameTag = " + json_str(label.empty() ? humanize(slug) : label) + ";\n";
    o += "\t\tdisplayDescriptionTag = " + json_str(desc.empty() ? "Custom SnapMap logic tile." : desc) + ";\n";
    o += "\t\tcategoryNameTag = " + json_str(category.empty() ? "Custom Logic" : category) + ";\n";
    o += "\t\tentityDef = \"snapmaps/logic/relay\";\n";
    o += "\t\tinputs = {\n";
    o += "\t\t\tnum = " + std::to_string(inputs.size()) + ";\n";
    for (size_t i = 0; i < inputs.size(); i++) {
        o += "\t\t\titem[" + std::to_string(i) + "] = " + json_str(inputs[i]) + ";\n";
    }
    o += "\t\t}\n";
    o += "\t\toutputs = {\n";
    o += "\t\t\tnum = " + std::to_string(outputs.size()) + ";\n";
    for (size_t i = 0; i < outputs.size(); i++) {
        o += "\t\t\titem[" + std::to_string(i) + "] = " + json_str(outputs[i]) + ";\n";
    }
    o += "\t\t}\n";
    o += "\t}\n";
    o += "}\n";
    return o;
}

} /* namespace */

bool compile_logic(df_core_ctx_t *core, const std::string &mod_dir, const std::string &doc_rel,
                   const df_jval_t *doc, df_vscript_compile_report_t *rep, df_diag_list_t *diags)
{
    GraphCtx g;
    g.doc_rel = doc_rel;
    g.auto_host_guard = jbool(doc, "auto_host_guard", true);

    std::string name = ident(jstr(doc, "name", file_stem(doc_rel)));
    std::string out_rel = to_forward(trim(jstr(doc, "output", "scripts/" + name + ".lua")));
    if (out_rel.empty()) out_rel = "scripts/" + name + ".lua";

    const df_jval_t *nodes_arr = jget(doc, "nodes");
    if (!nodes_arr || nodes_arr->type != DF_JSON_ARRAY || nodes_arr->count == 0) {
        diag(diags, DF_SEV_ERROR, "VS_EMPTY_GRAPH", doc_rel, 1, "Logic graph contains no nodes.");
        return false;
    }

    /* 1. Parse nodes & resolve catalog definitions */
    bool has_errors = false;
    for (size_t i = 0; i < nodes_arr->count; i++) {
        const df_jval_t *no = nodes_arr->items[i];
        GNode n;
        n.raw_obj = no;
        n.id = trim(jstr(no, "id"));
        n.raw_type = trim(jstr(no, "type"));
        n.params = jget(no, "params");
        if (n.id.empty()) {
            diag(diags, DF_SEV_ERROR, "VS_INVALID_NODE_ID", doc_rel, 1, "Graph node is missing an 'id' string.");
            has_errors = true;
            continue;
        }
        if (g.by_id.count(n.id)) {
            diag(diags, DF_SEV_ERROR, "VS_DUPLICATE_NODE_ID", doc_rel, 1, "Duplicate node id '" + n.id + "'.");
            has_errors = true;
            continue;
        }
        if (n.raw_type == "lua.inline") {
            n.def = find_node("lua.inline");
            n.inline_mode = lower(jstr(n.params, "mode", jstr(no, "mode", "statement")));
            if (n.inline_mode != "expression") n.inline_mode = "statement";
            n.inline_code = jstr(n.params, "code", jstr(no, "code", ""));
            n.inline_realm = lower(jstr(n.params, "realm", jstr(no, "realm", "shared")));
            const df_jval_t *cins = jget(n.params, "inputs");
            if (!cins) cins = jget(no, "inputs");
            for (size_t k = 0; k < jcount(cins); k++) {
                const df_jval_t *pi = jitem(cins, k);
                PinDef p;
                p.name = jstr(pi, "name", jstr(pi, "id", "in" + std::to_string(k + 1)));
                p.type = lower(jstr(pi, "type", "any"));
                p.optional = jbool(pi, "optional", true);
                n.custom_ins.push_back(p);
            }
            const df_jval_t *couts = jget(n.params, "outputs");
            if (!couts) couts = jget(no, "outputs");
            for (size_t k = 0; k < jcount(couts); k++) {
                const df_jval_t *po = jitem(couts, k);
                PinDef p;
                p.name = jstr(po, "name", jstr(po, "id", "out"));
                p.type = lower(jstr(po, "type", "any"));
                n.custom_outs.push_back(p);
            }
            if (n.inline_mode == "expression" && n.custom_outs.empty()) {
                PinDef p;
                p.name = "out";
                p.type = "any";
                n.custom_outs.push_back(p);
            }
            /* Validate custom Lua snippet syntax early */
            std::string check_src = (n.inline_mode == "expression")
                                        ? ("return (" + (n.inline_code.empty() ? "nil" : n.inline_code) + ")")
                                        : n.inline_code;
            for (const auto &p : n.custom_ins) {
                std::string ph = "{" + p.name + "}";
                size_t pos = 0;
                while ((pos = check_src.find(ph, pos)) != std::string::npos) {
                    check_src.replace(pos, ph.size(), "nil");
                }
            }
            std::string lerr;
            int lline = 0;
            if (!lua_syntax_ok(check_src, n.id, lerr, lline)) {
                diag(diags, DF_SEV_ERROR, "VS_LUA_SYNTAX_ERROR", doc_rel, lline,
                     "Custom Lua syntax error in node '" + n.id + "': " + lerr);
                has_errors = true;
            }
        } else {
            n.def = find_node(n.raw_type);
            if (!n.def) {
                diag(diags, DF_SEV_ERROR, "VS_UNKNOWN_NODE", doc_rel, 1,
                     "Unknown visual node type '" + n.raw_type + "' on node '" + n.id + "'.");
                has_errors = true;
                continue;
            }
        }
        g.by_id[n.id] = g.nodes.size();
        g.nodes.push_back(n);
    }
    if (has_errors) return false;

    g.exec_adj.resize(g.nodes.size());
    g.data_in.resize(g.nodes.size());

    /* 2. Parse wires (supports both nested `{from:{node,pin},to:{node,pin}}` and flat `{from,from_pin,to,to_pin}`) */
    const df_jval_t *wires_arr = jget(doc, "wires");
    if (!wires_arr) wires_arr = jget(doc, "edges");
    if (!wires_arr) wires_arr = jget(doc, "links");

    for (size_t i = 0; i < jcount(wires_arr); i++) {
        const df_jval_t *wo = jitem(wires_arr, i);
        GWire w_item;
        w_item.id = jstr(wo, "id", "w" + std::to_string(i + 1));
        const df_jval_t *fo = jget(wo, "from");
        const df_jval_t *to = jget(wo, "to");
        if (fo && fo->type == DF_JSON_OBJECT) {
            w_item.from_node = jstr(fo, "node");
            w_item.from_pin = jstr(fo, "pin", jstr(fo, "port"));
        } else {
            w_item.from_node = jstr(wo, "from", jstr(wo, "source"));
            w_item.from_pin = jstr(wo, "from_pin", jstr(wo, "fromPin", jstr(wo, "source_pin", "exec_out")));
        }
        if (to && to->type == DF_JSON_OBJECT) {
            w_item.to_node = jstr(to, "node");
            w_item.to_pin = jstr(to, "pin", jstr(to, "port"));
        } else {
            w_item.to_node = jstr(wo, "to", jstr(wo, "target"));
            w_item.to_pin = jstr(wo, "to_pin", jstr(wo, "toPin", jstr(wo, "target_pin", "exec_in")));
        }

        auto fit = g.by_id.find(w_item.from_node);
        auto tit = g.by_id.find(w_item.to_node);
        if (fit == g.by_id.end() || tit == g.by_id.end()) {
            diag(diags, DF_SEV_ERROR, "VS_WIRE_BAD_ENDPOINT", doc_rel, 1,
                 "Wire '" + w_item.id + "' references non-existent node '" +
                 (fit == g.by_id.end() ? w_item.from_node : w_item.to_node) + "'.");
            has_errors = true;
            continue;
        }
        size_t sidx = fit->second;
        size_t didx = tit->second;
        const GNode &sn = g.nodes[sidx];
        const GNode &dn = g.nodes[didx];

        std::string canon_exec_out;
        bool src_is_exec = node_has_exec_out(sn, w_item.from_pin, canon_exec_out);
        bool dst_is_exec = is_exec_in_name(w_item.to_pin) && node_accepts_exec_in(dn);
        const PinDef *src_data = src_is_exec ? nullptr : node_find_data_out(sn, w_item.from_pin);
        const PinDef *dst_data = dst_is_exec ? nullptr : node_find_data_in(dn, w_item.to_pin);

        /* Exec <-> data mismatch */
        if (src_is_exec != dst_is_exec) {
            if ((src_is_exec && dst_data) || (src_data && is_exec_in_name(w_item.to_pin))) {
                diag(diags, DF_SEV_ERROR, "VS_PORT_TYPE_MISMATCH", doc_rel, 1,
                     "Wire '" + w_item.id + "' connects exec flow and data port (" +
                     sn.id + "." + w_item.from_pin + " -> " + dn.id + "." + w_item.to_pin + ").");
                has_errors = true;
                continue;
            }
        }

        if (src_is_exec && dst_is_exec) {
            w_item.is_exec = true;
            w_item.from_pin = canon_exec_out;
            g.exec_adj[sidx][canon_exec_out].push_back(didx);
            g.wires.push_back(w_item);
            continue;
        }

        if (!src_data) {
            diag(diags, DF_SEV_ERROR, "VS_UNKNOWN_PIN", doc_rel, 1,
                 "Unknown output pin '" + w_item.from_pin + "' on node '" + sn.id + "'.");
            has_errors = true;
            continue;
        }
        if (!dst_data) {
            diag(diags, DF_SEV_ERROR, "VS_UNKNOWN_PIN", doc_rel, 1,
                 "Unknown input pin '" + w_item.to_pin + "' on node '" + dn.id + "'.");
            has_errors = true;
            continue;
        }
        if (!types_compatible(src_data->type, dst_data->type)) {
            diag(diags, DF_SEV_ERROR, "VS_PORT_TYPE_MISMATCH", doc_rel, 1,
                 "Incompatible port types on wire '" + w_item.id + "': '" + sn.id + "." + src_data->name +
                 "' (" + src_data->type + ") cannot wire into '" + dn.id + "." + dst_data->name +
                 "' (" + dst_data->type + ").");
            has_errors = true;
            continue;
        }
        w_item.is_exec = false;
        w_item.from_pin = src_data->name;
        w_item.to_pin = dst_data->name;
        g.data_in[didx][dst_data->name] = std::make_pair(sidx, src_data->name);
        g.wires.push_back(w_item);
    }
    if (has_errors) return false;

    /* 3. Cycle detection across execution graph AND data-dependency graph */
    {
        std::vector<int> color(g.nodes.size(), 0);
        auto dfs_exec = [&](auto &self, size_t u) -> bool {
            color[u] = 1;
            for (const auto &kv : g.exec_adj[u]) {
                for (size_t v : kv.second) {
                    if (color[v] == 1) return true;
                    if (color[v] == 0 && self(self, v)) return true;
                }
            }
            color[u] = 2;
            return false;
        };
        for (size_t i = 0; i < g.nodes.size(); i++) {
            if (color[i] == 0 && dfs_exec(dfs_exec, i)) {
                diag(diags, DF_SEV_ERROR, "VS_EXEC_CYCLE", doc_rel, 1,
                     "Execution wire cycle detected involving node '" + g.nodes[i].id + "'.");
                return false;
            }
        }

        std::fill(color.begin(), color.end(), 0);
        auto dfs_data = [&](auto &self, size_t u) -> bool {
            color[u] = 1;
            for (const auto &kv : g.data_in[u]) {
                size_t v = kv.second.first;
                if (color[v] == 1) return true;
                if (color[v] == 0 && self(self, v)) return true;
            }
            color[u] = 2;
            return false;
        };
        for (size_t i = 0; i < g.nodes.size(); i++) {
            if (color[i] == 0 && dfs_data(dfs_data, i)) {
                diag(diags, DF_SEV_ERROR, "VS_EXEC_CYCLE", doc_rel, 1,
                     "Cyclic data dependency detected involving node '" + g.nodes[i].id + "'.");
                return false;
            }
        }
    }

    /* 4. Co-op Realm Safety (`VS_REALM_SERVER_IN_CLIENT_HOOK`) & `cheatkeep` Weapon Ammo Safety */
    {
        auto check_data_realm = [&](auto &self, size_t u, RealmCtx rctx, const std::string &root_id) -> void {
            for (const auto &kv : g.data_in[u]) {
                size_t src = kv.second.first;
                const GNode &sn = g.nodes[src];
                if (!node_accepts_exec_in(sn) && node_is_server_only(sn) && rctx == RCTX_CLIENT) {
                    diag(diags, DF_SEV_ERROR, "VS_REALM_SERVER_IN_CLIENT_HOOK", doc_rel, 1,
                         "Server-only node '" + sn.id + "' (" + sn.raw_type +
                         ") cannot be evaluated inside client-only hook '" + root_id + "'.");
                    has_errors = true;
                }
                if (!node_accepts_exec_in(sn)) self(self, src, rctx, root_id);
            }
        };

        auto walk_realm = [&](auto &self, size_t u, RealmCtx rctx, const std::string &root_id) -> void {
            const GNode &n = g.nodes[u];
            check_data_realm(check_data_realm, u, rctx, root_id);

            if (node_is_server_only(n)) {
                if (rctx == RCTX_CLIENT) {
                    diag(diags, DF_SEV_ERROR, "VS_REALM_SERVER_IN_CLIENT_HOOK", doc_rel, 1,
                         "Server-only API '" + n.raw_type + "' (node '" + n.id +
                         "') is wired inside client-only hook '" + root_id +
                         "' without a host net.send message or server hook.");
                    has_errors = true;
                } else if (rctx == RCTX_SHARED && !g.auto_host_guard) {
                    diag(diags, DF_SEV_ERROR, "VS_REALM_SERVER_IN_CLIENT_HOOK", doc_rel, 1,
                         "Server-only API '" + n.raw_type + "' (node '" + n.id +
                         "') is wired inside shared hook '" + root_id +
                         "' with auto_host_guard disabled; gate with flow.is_host or set auto_host_guard: true.");
                    has_errors = true;
                }
            }

            const std::string &nid = n.def ? n.def->id : n.raw_type;
            if (nid == "flow.is_host") {
                RealmCtx t_ctx = (rctx == RCTX_CLIENT) ? RCTX_CLIENT : RCTX_SERVER;
                auto tit = g.exec_adj[u].find("true");
                if (tit != g.exec_adj[u].end()) {
                    for (size_t v : tit->second) self(self, v, t_ctx, root_id);
                }
                auto fit = g.exec_adj[u].find("false");
                if (fit != g.exec_adj[u].end()) {
                    for (size_t v : fit->second) self(self, v, RCTX_CLIENT, root_id);
                }
                return;
            }
            for (const auto &kv : g.exec_adj[u]) {
                for (size_t v : kv.second) self(self, v, rctx, root_id);
            }
        };

        for (size_t i = 0; i < g.nodes.size(); i++) {
            const GNode &n = g.nodes[i];
            /* Cheatkeep static weapon/ammo validation on every node in graph */
            if (n.def && n.def->cheatkeep) {
                for (const auto &ca : n.def->args) {
                    const df_jval_t *pv = jget(n.params, ca.name.c_str());
                    if (!pv) continue;
                    if (ca.type == "number" && (pv->type == DF_JSON_NUMBER || pv->type == DF_JSON_STRING)) {
                        double amt = jnum(n.params, ca.name.c_str(), 0.0);
                        if (amt < 0.0 || amt > 999.0) {
                            diag(diags, DF_SEV_ERROR, "VS_CHEATKEEP_AMMO_UNSAFE", doc_rel, 1,
                                 "Node '" + n.id + "' (" + n.def->id + ") sets '" + ca.name + "' to " +
                                 fmt_num(amt) + ", which trips DOOM 2016 host DoExecuteCheatReaction (must be 0..999).");
                            has_errors = true;
                        }
                    } else if ((ca.type == "string" || ca.type == "asset") && pv->type == DF_JSON_STRING) {
                        std::string sv = lower(jstr(n.params, ca.name.c_str()));
                        if (sv.empty() || sv.find("cheat") != std::string::npos ||
                            sv.find("invalid") != std::string::npos || sv.find("illegal") != std::string::npos) {
                            diag(diags, DF_SEV_ERROR, "VS_CHEATKEEP_AMMO_UNSAFE", doc_rel, 1,
                                 "Node '" + n.id + "' (" + n.def->id + ") supplies unsafe weapon/ammo declaration '" +
                                 sv + "' (trips cheatkeep loadout guard).");
                            has_errors = true;
                        }
                    }
                }
            }

            if (!n.def || n.def->kind != "event") continue;
            RealmCtx root_ctx = RCTX_SHARED;
            if (n.def->id == "event.coop_sync") {
                std::string dir = lower(jstr(n.params, "direction", "to_host"));
                root_ctx = (dir == "to_client" || dir == "client") ? RCTX_CLIENT
                         : (dir == "broadcast" || dir == "shared") ? RCTX_SHARED : RCTX_SERVER;
            } else if (n.def->realm == "server") {
                root_ctx = RCTX_SERVER;
            } else if (n.def->realm == "client") {
                root_ctx = RCTX_CLIENT;
            }
            for (const auto &kv : g.exec_adj[i]) {
                for (size_t v : kv.second) walk_realm(walk_realm, v, root_ctx, n.id);
            }
        }
    }
    if (has_errors) return false;

    /* 5. Guard against overwriting hand-authored Lua */
    if (!mod_dir.empty() && !output_is_ours(mod_dir, out_rel, diags)) return false;

    /* 6. Emit clean, indented, human-readable Lua 5.4.9 */
    LuaWriter w;
    w.line("api = 1");
    w.line("-- @df:generated doomforge.logic/1 " + to_forward(doc_rel));

    std::map<std::string, std::string> kits_used;
    bool uses_cooldown = false;
    for (const auto &n : g.nodes) {
        if (n.def && !n.def->kit.empty()) kits_used[n.def->kit] = n.def->kit_local;
        if (n.def && n.def->id == "flow.cooldown") uses_cooldown = true;
    }
    if (!kits_used.empty()) {
        w.blank();
        for (const auto &kv : kits_used) {
            w.line("local " + kv.second + " = require(" + lua_quote(kv.first) + ")");
        }
    }
    if (uses_cooldown) {
        w.blank();
        w.line("local _df_cd = {}");
    }

    for (size_t i = 0; i < g.nodes.size(); i++) {
        const GNode &n = g.nodes[i];
        if (!n.def || n.def->kind != "event") continue;

        w.blank();
        size_t tok = w.begin_node(n.id);

        ScopeState sc;
        if (n.def->id == "event.coop_sync") {
            std::string dir = lower(jstr(n.params, "direction", "to_host"));
            sc.realm = (dir == "to_client" || dir == "client") ? RCTX_CLIENT
                     : (dir == "broadcast" || dir == "shared") ? RCTX_SHARED : RCTX_SERVER;
        } else if (n.def->realm == "server") {
            sc.realm = RCTX_SERVER;
        } else if (n.def->realm == "client") {
            sc.realm = RCTX_CLIENT;
        } else {
            sc.realm = RCTX_SHARED;
        }

        std::string fn_params;
        for (size_t pi = 0; pi < n.def->outputs.size(); pi++) {
            if (pi) fn_params += ", ";
            std::string pvar = "_p_" + ident(n.def->outputs[pi].name);
            fn_params += pvar;
            sc.values[std::make_pair(i, n.def->outputs[pi].name)] = pvar;
        }

        const std::string &eid = n.def->id;
        std::string header;
        std::string reg_key = lua_quote(name + "_" + ident(n.id));
        if (eid == "event.map_start") {
            header = "on.map_start(" + reg_key + ", function(" + fn_params + ")";
        } else if (eid == "event.think") {
            std::string k = trim(jstr(n.params, "key"));
            header = "on.tick(" + (k.empty() ? reg_key : lua_quote(k)) + ", function(" + fn_params + ")";
        } else if (eid == "event.weapon_fire") {
            std::string wp = trim(jstr(n.params, "weapon"));
            header = wp.empty() ? ("on.weapon_fire(function(" + fn_params + ")")
                                : ("on.weapon_fire(" + lua_quote(wp) + ", function(" + fn_params + ")");
        } else if (eid == "event.weapon_reload") {
            std::string wp = trim(jstr(n.params, "weapon"));
            header = wp.empty() ? ("on.weapon_reload(function(" + fn_params + ")")
                                : ("on.weapon_reload(" + lua_quote(wp) + ", function(" + fn_params + ")");
        } else if (eid == "event.projectile_hit") {
            header = "on.projectile_impact(function(" + fn_params + ")";
        } else if (eid == "event.actor_spawn" || eid == "event.actor_damaged" || eid == "event.actor_killed") {
            std::string hname = (eid == "event.actor_spawn") ? "spawn"
                              : (eid == "event.actor_damaged") ? "damage" : "death";
            std::string def = trim(jstr(n.params, "def", "enemy"));
            if (def.empty()) def = "enemy";
            header = "on." + hname + "(" + lua_quote(def) + ", function(" + fn_params + ")";
        } else if (eid == "event.player_spawn") {
            header = "on.player_spawn(function(" + fn_params + ")";
        } else if (eid == "event.player_use") {
            header = "on.player_use(function(" + fn_params + ")";
        } else if (eid == "event.coop_sync") {
            std::string ch = trim(jstr(n.params, "channel", "sync"));
            if (ch.empty()) ch = "sync";
            header = "net.on(" + lua_quote(ch) + ", function(" + fn_params + ")";
        } else if (eid == "event.snapmap_input") {
            std::string nt = trim(jstr(n.params, "node_type", name));
            std::string ip = trim(jstr(n.params, "pin", "trigger"));
            if (nt.empty()) nt = name;
            if (ip.empty()) ip = "trigger";
            header = "on.node_input(" + lua_quote(nt) + ", " + lua_quote(ip) + ", function(" + fn_params + ")";
        } else {
            /* Engine hook `on.<hook>` */
            std::vector<std::string> rargs;
            for (const auto &ra : n.def->hook_reg_args) {
                std::string v = trim(jstr(n.params, ra.name.c_str()));
                if (!v.empty()) rargs.push_back(lua_quote(v));
            }
            if (rargs.empty()) {
                std::string k = trim(jstr(n.params, "key"));
                if (!k.empty()) rargs.push_back(lua_quote(k));
            }
            std::string prefix;
            for (const auto &ra : rargs) prefix += ra + ", ";
            header = "on." + n.def->call + "(" + prefix + "function(" + fn_params + ")";
        }

        w.line(header);
        w.indent();
        if (eid == "event.coop_sync") {
            std::string dir = lower(jstr(n.params, "direction", "to_host"));
            if (dir == "to_host" || dir.empty()) w.line("if not net.is_host() then return end");
            else if (dir == "to_client" || dir == "client") w.line("if not net.is_client() then return end");
        } else if (n.def && n.def->call == "hud_paint") {
            w.line("local _hud_cfg = (ui and type(ui.player_hud) == \"function\") and ui.player_hud() or nil");
            w.line("if type(_hud_cfg) == \"table\" and (_hud_cfg.theme == \"default\" or _hud_cfg.theme == \"hidden\") then return end");
        }
        auto it = g.exec_adj[i].find("exec");
        if (it != g.exec_adj[i].end()) emit_exec_chain(g, it->second, w, sc);
        w.dedent();
        w.line("end)");
        w.end_node(tok);
    }

    std::string lua_text = w.text();
    std::string syn_err;
    int syn_line = 0;
    if (!lua_syntax_ok(lua_text, out_rel, syn_err, syn_line)) {
        diag(diags, DF_SEV_ERROR, "VS_EMITTED_LUA_INVALID", out_rel, syn_line,
             "Internal transpiler syntax failure: " + syn_err);
        return false;
    }

    /* 7. Write Lua, sourcemap, and optional Custom SnapMap Logic Tile decl */
    std::string sm_rel = to_forward(doc_rel);
    if (ends_with_ci(sm_rel, ".graph.json")) sm_rel = sm_rel.substr(0, sm_rel.size() - 11) + ".sourcemap.json";
    else if (ends_with_ci(sm_rel, ".json")) sm_rel = sm_rel.substr(0, sm_rel.size() - 5) + ".sourcemap.json";
    else sm_rel += ".sourcemap.json";

    std::string sm_text = sourcemap_json(to_forward(doc_rel), out_rel, "logic", w.ranges());
    if (!write_tracked(mod_dir, out_rel, lua_text, "vscript-logic", diags)) return false;
    if (!write_tracked(mod_dir, sm_rel, sm_text, "vscript-logic", diags)) return false;

    std::string tile_rel;
    const df_jval_t *tile = jget(doc, "custom_snapmap_tile");
    if (tile && jbool(tile, "enabled", false)) {
        std::string tslug = ident(jstr(tile, "slug", name));
        std::string tlabel = jstr(tile, "label", humanize(tslug));
        std::string tdesc = jstr(tile, "description", "Custom SnapMap logic tile.");
        std::string tcat = jstr(tile, "category", "Custom Logic");
        std::vector<std::string> tins, touts;
        const df_jval_t *ia = jget(tile, "inputs");
        const df_jval_t *oa = jget(tile, "outputs");
        for (size_t k = 0; k < jcount(ia); k++) {
            std::string s = jscalar_text(jitem(ia, k));
            if (!s.empty()) tins.push_back(s);
        }
        for (size_t k = 0; k < jcount(oa); k++) {
            std::string s = jscalar_text(jitem(oa, k));
            if (!s.empty()) touts.push_back(s);
        }
        for (const auto &n : g.nodes) {
            if (!n.def) continue;
            if (n.def->id == "event.snapmap_input") {
                std::string p = trim(jstr(n.params, "pin", "trigger"));
                if (!p.empty() && std::find(tins.begin(), tins.end(), p) == tins.end()) tins.push_back(p);
            } else if (n.def->id == "snapmap.fire_output") {
                std::string p = trim(jstr(n.params, "output", "on_triggered"));
                if (!p.empty() && std::find(touts.begin(), touts.end(), p) == touts.end()) touts.push_back(p);
            }
        }
        if (tins.empty()) tins.push_back("trigger");
        if (touts.empty()) touts.push_back("on_triggered");

        tile_rel = "decls/snapeditorentitydef/" + tslug + ".decl";
        std::string fresh_tile = build_tile_sedef_decl(tslug, tlabel, tdesc, tcat, tins, touts);
        MergeResult mr = merge_decl(mod_dir, tile_rel,
                                    [&](const std::string &) { return fresh_tile; },
                                    "vscript-tile", diags);
        if (!mr.ok) return false;
    }

    int coop_ok = 1;
    if (file_exists(path_join(mod_dir, "mod.json"))) {
        std::string sim_err;
        coop_ok = run_coop_sim(core, mod_dir, sim_err) ? 1 : 0;
    }

    if (rep) {
        rep->ok = 1;
        copy_cstr(rep->kind, sizeof(rep->kind), "logic");
        copy_cstr(rep->out_primary_path, sizeof(rep->out_primary_path), out_rel);
        copy_cstr(rep->out_sourcemap_path, sizeof(rep->out_sourcemap_path), sm_rel);
        copy_cstr(rep->out_tile_decl_path, sizeof(rep->out_tile_decl_path), tile_rel);
        rep->node_count = (int)g.nodes.size();
        rep->wire_count = (int)g.wires.size();
        rep->generated_lines = w.line_count();
        rep->coop_sim_passed = coop_ok;
    }
    return true;
}

} /* namespace dfvs */

using namespace dfvs;

/* =====================================================================
 * Public C Entry Points (`df_vscript_init_doc`, `compile_file`, `compile_mod`)
 * ===================================================================== */

extern "C" int df_vscript_init_doc(df_core_ctx_t *core_opt,
                                   const char *mod_dir,
                                   const char *kind,
                                   const char *name,
                                   const char *template_id,
                                   const char *target_decl_rel_opt,
                                   char *out_json_path,
                                   size_t out_cap,
                                   df_diag_list_t *diags)
{
    (void)core_opt;
    if (out_json_path && out_cap > 0) out_json_path[0] = '\0';
    if (!mod_dir || !mod_dir[0] || !kind || !kind[0] || !name || !name[0]) {
        diag(diags, DF_SEV_ERROR, "VS_INIT_INVALID_ARGS", "", 0,
             "df_vscript_init_doc requires mod_dir, kind (logic|fsm|timeline), and name.");
        return 0;
    }
    std::string k = lower(trim(kind));
    std::string slug = ident(name);
    std::string tpl = template_id ? trim(template_id) : std::string();
    std::string tgt = target_decl_rel_opt ? trim(target_decl_rel_opt) : std::string();
    std::string rel;
    std::string content;

    if (k == "logic") {
        rel = ".studio/logic/" + slug + ".graph.json";
        if (!init_logic(slug, tpl, content, diags)) return 0;
    } else if (k == "fsm") {
        rel = ".studio/fsm/" + slug + ".state.json";
        if (!init_fsm(slug, tpl, content, diags)) return 0;
    } else if (k == "timeline") {
        rel = ".studio/timelines/" + slug + ".timeline.json";
        if (!init_timeline(slug, tpl, tgt, content, diags)) return 0;
    } else {
        diag(diags, DF_SEV_ERROR, "VS_INIT_BAD_KIND", kind, 0,
             "Unknown visual document kind '" + k + "'; expected logic, fsm, or timeline.");
        return 0;
    }

    if (!df_studio_ensure_layout(mod_dir, diags)) return 0;
    if (!write_tracked(mod_dir, rel, content, "vscript-init", diags)) return 0;
    std::string full = path_join(mod_dir, rel);
    if (out_json_path && out_cap > 0) copy_cstr(out_json_path, out_cap, full);
    return 1;
}

extern "C" int df_vscript_compile_file(df_core_ctx_t *core_opt,
                                       const char *mod_dir_opt,
                                       const char *doc_json_path,
                                       df_vscript_compile_report_t *out_rep,
                                       df_diag_list_t *diags)
{
    double t0 = now_ms();
    df_vscript_compile_report_t local_rep;
    memset(&local_rep, 0, sizeof(local_rep));
    if (out_rep) memset(out_rep, 0, sizeof(*out_rep));

    if (!doc_json_path || !doc_json_path[0]) {
        diag(diags, DF_SEV_ERROR, "VS_COMPILE_MISSING_PATH", "", 0,
             "df_vscript_compile_file requires doc_json_path.");
        return 0;
    }

    std::string mod_dir = (mod_dir_opt && mod_dir_opt[0]) ? std::string(mod_dir_opt) : std::string();
    std::string full_doc = doc_json_path;
    if (!mod_dir.empty() && !file_exists(full_doc)) {
        std::string cand = path_join(mod_dir, doc_json_path);
        if (file_exists(cand)) full_doc = cand;
    }
    if (mod_dir.empty()) mod_dir = mod_dir_from_doc(full_doc);
    if (mod_dir.empty()) {
        std::string p = to_backslash(full_doc);
        size_t sl = p.rfind('\\');
        mod_dir = (sl == std::string::npos) ? "." : p.substr(0, sl);
    }

    std::string doc_rel = rel_from_mod(mod_dir, full_doc);
    copy_cstr(local_rep.input_path, sizeof(local_rep.input_path), doc_rel);

    std::string text;
    if (!read_text(full_doc, text)) {
        diag(diags, DF_SEV_ERROR, "VS_DOC_UNREADABLE", doc_rel, 0,
             "Could not read visual document '" + full_doc + "'.");
        if (out_rep) *out_rep = local_rep;
        return 0;
    }

    JDoc jdoc;
    if (!jdoc.parse(text) || jdoc.root->type != DF_JSON_OBJECT) {
        diag(diags, DF_SEV_ERROR, "VS_DOC_BAD_JSON", doc_rel, 1,
             "Malformed JSON in '" + doc_rel + "': " + jdoc.error);
        if (out_rep) *out_rep = local_rep;
        return 0;
    }

    std::string kind = lower(trim(jstr(jdoc.root, "kind")));
    std::string fmt = lower(trim(jstr(jdoc.root, "format")));
    if (kind.empty()) {
        if (fmt.find("logic") != std::string::npos || ends_with_ci(doc_rel, ".graph.json")) kind = "logic";
        else if (fmt.find("fsm") != std::string::npos || ends_with_ci(doc_rel, ".state.json")) kind = "fsm";
        else if (fmt.find("timeline") != std::string::npos || ends_with_ci(doc_rel, ".timeline.json")) kind = "timeline";
        else if (jhas(jdoc.root, "nodes")) kind = "logic";
        else if (jhas(jdoc.root, "states")) kind = "fsm";
        else if (jhas(jdoc.root, "tracks")) kind = "timeline";
    }
    copy_cstr(local_rep.kind, sizeof(local_rep.kind), kind);

    bool ok = false;
    if (kind == "logic") ok = compile_logic(core_opt, mod_dir, doc_rel, jdoc.root, &local_rep, diags);
    else if (kind == "fsm") ok = compile_fsm(core_opt, mod_dir, doc_rel, jdoc.root, &local_rep, diags);
    else if (kind == "timeline") ok = compile_timeline(core_opt, mod_dir, doc_rel, jdoc.root, &local_rep, diags);
    else {
        diag(diags, DF_SEV_ERROR, "VS_UNKNOWN_DOC_KIND", doc_rel, 1,
             "Could not determine visual document kind (expected logic, fsm, or timeline).");
    }

    local_rep.ok = ok ? 1 : 0;
    local_rep.elapsed_ms = now_ms() - t0;
    if (out_rep) *out_rep = local_rep;
    return ok ? 1 : 0;
}

extern "C" int df_vscript_compile_mod(df_core_ctx_t *core_opt,
                                      const char *mod_dir,
                                      int *out_docs_compiled,
                                      df_diag_list_t *diags)
{
    if (out_docs_compiled) *out_docs_compiled = 0;
    if (!mod_dir || !mod_dir[0] || !dir_exists(mod_dir)) {
        diag(diags, DF_SEV_ERROR, "VS_MOD_DIR_NOT_FOUND", mod_dir ? mod_dir : "", 0,
             "Invalid mod_dir passed to df_vscript_compile_mod.");
        return 0;
    }

    struct FolderSpec { const char *sub; const char *ext; };
    static const FolderSpec k_folders[] = {
        { ".studio\\logic",     ".graph.json" },
        { ".studio\\fsm",       ".state.json" },
        { ".studio\\timelines", ".timeline.json" }
    };

    int compiled = 0;
    bool all_ok = true;
    for (const auto &fs : k_folders) {
        std::string dir = path_join(mod_dir, fs.sub);
        for (const auto &fn : list_files(dir, fs.ext)) {
            df_vscript_compile_report_t rep;
            if (df_vscript_compile_file(core_opt, mod_dir, path_join(dir, fn).c_str(), &rep, diags)) {
                compiled++;
            } else {
                all_ok = false;
            }
        }
    }
    if (out_docs_compiled) *out_docs_compiled = compiled;
    if (!all_ok) return 0;

    if (file_exists(path_join(mod_dir, "mod.json"))) {
        df_audit_opts_t aopts;
        df_audit_report_t arep;
        memset(&aopts, 0, sizeof(aopts));
        aopts.check_coop = 1;
        aopts.max_layer = 6;
        if (!df_audit_mod(core_opt, mod_dir, &aopts, &arep, diags) || !arep.passed) return 0;

        df_sim_opts_t sopts;
        df_sim_report_t srep;
        memset(&sopts, 0, sizeof(sopts));
        sopts.ticks = 90;
        sopts.coop_peers = 2;
        sopts.packet_loss_pct = 10;
        sopts.reorder_pct = 15;
        sopts.seed = 0xDFC00902u;
        if (!df_sim_mod(core_opt, mod_dir, &sopts, &srep, diags) || !srep.passed) return 0;
    }
    return 1;
}
