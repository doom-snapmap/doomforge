/* vscript_fsm.cpp -- Visual AI & Boss State/Phase Machine templates and compiler
 * (.studio/fsm/<name>.state.json -> host-authoritative idAI2-backed scripts/<name>_fsm.lua
 * with `-- @df:node <state_id>` annotations and .sourcemap.json).
 * Pure 7-bit ASCII.
 */
#include "vscript_internal.h"

#include <algorithm>
#include <cstdio>
#include <cstdlib>
#include <cstring>

namespace dfvs {

/* =====================================================================
 * Starter FSM Templates (`df_vscript_init_doc`, kind == "fsm")
 * ===================================================================== */

bool init_fsm(const std::string &name, const std::string &tpl_raw,
              std::string &out_json, df_diag_list_t *diags)
{
    std::string tpl = lower(trim(tpl_raw.empty() ? "enemy-boss" : tpl_raw));
    std::string slug = ident(name);
    std::string out_lua = "scripts/" + slug + "_fsm.lua";

    if (tpl == "enemy-boss") {
        out_json =
            "{\n"
            "  \"format\": \"doomforge.fsm/1\",\n"
            "  \"schema\": \"doomforge.vscript/1\",\n"
            "  \"kind\": \"fsm\",\n"
            "  \"name\": " + json_str(slug) + ",\n"
            "  \"template\": \"enemy-boss\",\n"
            "  \"output\": " + json_str(out_lua) + ",\n"
            "  \"target_decl\": \"entities/enemy.decl\",\n"
            "  \"entity_def\": \"enemy\",\n"
            "  \"initial\": \"idle\",\n"
            "  \"states\": [\n"
            "    {\n"
            "      \"id\": \"idle\", \"name\": \"Idle\", \"x\": 80, \"y\": 160,\n"
            "      \"anim\": \"idle\", \"cooldown_ms\": 0, \"phase_hp_pct\": 100,\n"
            "      \"entry_actions\": [{ \"call\": \"stop\", \"args\": {} }],\n"
            "      \"tick_actions\": [],\n"
            "      \"exit_actions\": []\n"
            "    },\n"
            "    {\n"
            "      \"id\": \"approach\", \"name\": \"Approach\", \"x\": 340, \"y\": 160,\n"
            "      \"anim\": \"walk\", \"cooldown_ms\": 0, \"phase_hp_pct\": 100,\n"
            "      \"entry_actions\": [],\n"
            "      \"tick_actions\": [{ \"call\": \"pursue_target\", \"args\": {} }],\n"
            "      \"exit_actions\": []\n"
            "    },\n"
            "    {\n"
            "      \"id\": \"melee_attack\", \"name\": \"Melee Attack\", \"x\": 620, \"y\": 80,\n"
            "      \"anim\": \"melee_slash\", \"cooldown_ms\": 1400, \"phase_hp_pct\": 100,\n"
            "      \"entry_actions\": [{ \"call\": \"face_target\", \"args\": {} }, { \"call\": \"melee\", \"args\": { \"damage\": 25, \"range\": 220 } }],\n"
            "      \"tick_actions\": [],\n"
            "      \"exit_actions\": []\n"
            "    },\n"
            "    {\n"
            "      \"id\": \"shield_guard\", \"name\": \"Shield Guard\", \"x\": 620, \"y\": 260,\n"
            "      \"anim\": \"pain_chest\", \"cooldown_ms\": 2500, \"phase_hp_pct\": 100,\n"
            "      \"entry_actions\": [{ \"call\": \"stop\", \"args\": {} }, { \"call\": \"glow\", \"args\": { \"r\": 0.2, \"g\": 0.7, \"b\": 1.4, \"seconds\": 0.4 } }],\n"
            "      \"tick_actions\": [{ \"call\": \"face_target\", \"args\": {} }],\n"
            "      \"exit_actions\": []\n"
            "    },\n"
            "    {\n"
            "      \"id\": \"phase2_enrage\", \"name\": \"Phase 2 Enrage\", \"x\": 900, \"y\": 160,\n"
            "      \"anim\": \"taunt_roar\", \"cooldown_ms\": 60000, \"phase_hp_pct\": 50,\n"
            "      \"entry_actions\": [{ \"call\": \"set_var\", \"args\": { \"key\": \"boss_phase\", \"value\": 2 } }, { \"call\": \"glow\", \"args\": { \"r\": 2.0, \"g\": 0.25, \"b\": 0.1, \"seconds\": 0.6 } }],\n"
            "      \"tick_actions\": [],\n"
            "      \"exit_actions\": []\n"
            "    }\n"
            "  ],\n"
            "  \"transitions\": [\n"
            "    { \"id\": \"t1\", \"from\": \"idle\", \"to\": \"approach\", \"priority\": 10, \"condition\": { \"type\": \"has_los\", \"value\": true } },\n"
            "    { \"id\": \"t2\", \"from\": \"approach\", \"to\": \"phase2_enrage\", \"priority\": 100, \"condition\": { \"type\": \"hp_pct_le\", \"value\": 50 } },\n"
            "    { \"id\": \"t3\", \"from\": \"approach\", \"to\": \"shield_guard\", \"priority\": 50, \"condition\": { \"type\": \"pain_taken\", \"value\": true } },\n"
            "    { \"id\": \"t4\", \"from\": \"approach\", \"to\": \"melee_attack\", \"priority\": 30, \"condition\": { \"type\": \"distance_lt\", \"value\": 220 } },\n"
            "    { \"id\": \"t5\", \"from\": \"melee_attack\", \"to\": \"approach\", \"priority\": 10, \"condition\": { \"type\": \"timer_ms\", \"value\": 800 } },\n"
            "    { \"id\": \"t6\", \"from\": \"shield_guard\", \"to\": \"approach\", \"priority\": 10, \"condition\": { \"type\": \"timer_ms\", \"value\": 1000 } },\n"
            "    { \"id\": \"t7\", \"from\": \"phase2_enrage\", \"to\": \"approach\", \"priority\": 10, \"condition\": { \"type\": \"timer_ms\", \"value\": 1200 } }\n"
            "  ]\n"
            "}\n";
        return true;
    }
    if (tpl == "enemy-ranged") {
        out_json =
            "{\n"
            "  \"format\": \"doomforge.fsm/1\",\n"
            "  \"schema\": \"doomforge.vscript/1\",\n"
            "  \"kind\": \"fsm\",\n"
            "  \"name\": " + json_str(slug) + ",\n"
            "  \"template\": \"enemy-ranged\",\n"
            "  \"output\": " + json_str(out_lua) + ",\n"
            "  \"target_decl\": \"entities/enemy.decl\",\n"
            "  \"entity_def\": \"enemy\",\n"
            "  \"initial\": \"patrol\",\n"
            "  \"states\": [\n"
            "    { \"id\": \"patrol\", \"name\": \"Patrol\", \"x\": 80, \"y\": 160, \"anim\": \"idle\", \"cooldown_ms\": 0, \"phase_hp_pct\": 100, \"entry_actions\": [], \"tick_actions\": [], \"exit_actions\": [] },\n"
            "    { \"id\": \"volley\", \"name\": \"Ranged Volley\", \"x\": 360, \"y\": 100, \"anim\": \"attack_ranged\", \"cooldown_ms\": 1500, \"phase_hp_pct\": 100,\n"
            "      \"entry_actions\": [{ \"call\": \"face_target\", \"args\": {} }], \"tick_actions\": [{ \"call\": \"face_target\", \"args\": {} }], \"exit_actions\": [] },\n"
            "    { \"id\": \"reposition\", \"name\": \"Reposition\", \"x\": 360, \"y\": 260, \"anim\": \"run\", \"cooldown_ms\": 800, \"phase_hp_pct\": 100,\n"
            "      \"entry_actions\": [], \"tick_actions\": [{ \"call\": \"pursue_target\", \"args\": {} }], \"exit_actions\": [] }\n"
            "  ],\n"
            "  \"transitions\": [\n"
            "    { \"id\": \"t1\", \"from\": \"patrol\", \"to\": \"volley\", \"priority\": 20, \"condition\": { \"type\": \"has_los\", \"value\": true } },\n"
            "    { \"id\": \"t2\", \"from\": \"volley\", \"to\": \"reposition\", \"priority\": 30, \"condition\": { \"type\": \"distance_gt\", \"value\": 900 } },\n"
            "    { \"id\": \"t3\", \"from\": \"volley\", \"to\": \"reposition\", \"priority\": 20, \"condition\": { \"type\": \"timer_ms\", \"value\": 1100 } },\n"
            "    { \"id\": \"t4\", \"from\": \"reposition\", \"to\": \"volley\", \"priority\": 20, \"condition\": { \"type\": \"distance_lt\", \"value\": 750 } }\n"
            "  ]\n"
            "}\n";
        return true;
    }
    if (tpl == "companion") {
        out_json =
            "{\n"
            "  \"format\": \"doomforge.fsm/1\",\n"
            "  \"schema\": \"doomforge.vscript/1\",\n"
            "  \"kind\": \"fsm\",\n"
            "  \"name\": " + json_str(slug) + ",\n"
            "  \"template\": \"companion\",\n"
            "  \"output\": " + json_str(out_lua) + ",\n"
            "  \"target_decl\": \"entities/enemy.decl\",\n"
            "  \"entity_def\": \"enemy\",\n"
            "  \"initial\": \"follow\",\n"
            "  \"states\": [\n"
            "    { \"id\": \"follow\", \"name\": \"Follow Leader\", \"x\": 80, \"y\": 160, \"anim\": \"run\", \"cooldown_ms\": 0, \"phase_hp_pct\": 100,\n"
            "      \"entry_actions\": [], \"tick_actions\": [{ \"call\": \"follow_player\", \"args\": {} }], \"exit_actions\": [] },\n"
            "    { \"id\": \"assist\", \"name\": \"Engage Threat\", \"x\": 380, \"y\": 100, \"anim\": \"attack\", \"cooldown_ms\": 1000, \"phase_hp_pct\": 100,\n"
            "      \"entry_actions\": [{ \"call\": \"face_target\", \"args\": {} }], \"tick_actions\": [], \"exit_actions\": [] },\n"
            "    { \"id\": \"recover\", \"name\": \"Recover\", \"x\": 380, \"y\": 260, \"anim\": \"idle\", \"cooldown_ms\": 4000, \"phase_hp_pct\": 35,\n"
            "      \"entry_actions\": [{ \"call\": \"stop\", \"args\": {} }], \"tick_actions\": [], \"exit_actions\": [] }\n"
            "  ],\n"
            "  \"transitions\": [\n"
            "    { \"id\": \"t1\", \"from\": \"follow\", \"to\": \"recover\", \"priority\": 100, \"condition\": { \"type\": \"hp_pct_le\", \"value\": 35 } },\n"
            "    { \"id\": \"t2\", \"from\": \"follow\", \"to\": \"assist\", \"priority\": 20, \"condition\": { \"type\": \"distance_lt\", \"value\": 320 } },\n"
            "    { \"id\": \"t3\", \"from\": \"assist\", \"to\": \"follow\", \"priority\": 10, \"condition\": { \"type\": \"timer_ms\", \"value\": 900 } },\n"
            "    { \"id\": \"t4\", \"from\": \"recover\", \"to\": \"follow\", \"priority\": 10, \"condition\": { \"type\": \"timer_ms\", \"value\": 1500 } }\n"
            "  ]\n"
            "}\n";
        return true;
    }
    if (tpl == "dynamic-music") {
        out_json =
            "{\n"
            "  \"format\": \"doomforge.fsm/1\",\n"
            "  \"schema\": \"doomforge.vscript/1\",\n"
            "  \"kind\": \"fsm\",\n"
            "  \"name\": " + json_str(slug) + ",\n"
            "  \"template\": \"dynamic-music\",\n"
            "  \"output\": " + json_str(out_lua) + ",\n"
            "  \"target_decl\": \"\",\n"
            "  \"entity_def\": \"global\",\n"
            "  \"initial\": \"ambient\",\n"
            "  \"states\": [\n"
            "    { \"id\": \"ambient\", \"name\": \"Ambient\", \"x\": 80, \"y\": 160, \"anim\": \"\", \"cooldown_ms\": 0, \"phase_hp_pct\": 100,\n"
            "      \"entry_actions\": [{ \"call\": \"set_var\", \"args\": { \"key\": \"music_intensity\", \"value\": \"ambient\" } }], \"tick_actions\": [], \"exit_actions\": [] },\n"
            "    { \"id\": \"combat\", \"name\": \"Combat\", \"x\": 360, \"y\": 160, \"anim\": \"\", \"cooldown_ms\": 1500, \"phase_hp_pct\": 100,\n"
            "      \"entry_actions\": [{ \"call\": \"set_var\", \"args\": { \"key\": \"music_intensity\", \"value\": \"combat\" } }], \"tick_actions\": [], \"exit_actions\": [] },\n"
            "    { \"id\": \"victory\", \"name\": \"Victory\", \"x\": 640, \"y\": 160, \"anim\": \"\", \"cooldown_ms\": 3000, \"phase_hp_pct\": 100,\n"
            "      \"entry_actions\": [{ \"call\": \"set_var\", \"args\": { \"key\": \"music_intensity\", \"value\": \"victory\" } }], \"tick_actions\": [], \"exit_actions\": [] }\n"
            "  ],\n"
            "  \"transitions\": [\n"
            "    { \"id\": \"t1\", \"from\": \"ambient\", \"to\": \"combat\", \"priority\": 20, \"condition\": { \"type\": \"custom_lua\", \"value\": \"#entity.all('ai') > 0\" } },\n"
            "    { \"id\": \"t2\", \"from\": \"combat\", \"to\": \"victory\", \"priority\": 20, \"condition\": { \"type\": \"custom_lua\", \"value\": \"#entity.all('ai') == 0\" } },\n"
            "    { \"id\": \"t3\", \"from\": \"victory\", \"to\": \"ambient\", \"priority\": 10, \"condition\": { \"type\": \"timer_ms\", \"value\": 2000 } }\n"
            "  ]\n"
            "}\n";
        return true;
    }

    diag(diags, DF_SEV_ERROR, "VS_BAD_TEMPLATE", "", 0,
         "Unknown fsm template '" + tpl_raw +
         "'; expected enemy-boss, enemy-ranged, companion, or dynamic-music.");
    return false;
}

/* =====================================================================
 * FSM Compiler
 * ===================================================================== */

namespace {

struct FsmAction {
    std::string op;
    const df_jval_t *args = nullptr;
    std::string raw_str;
};

struct FsmTransition {
    std::string id;
    std::string from;
    std::string to;
    int priority = 0;
    std::string cond_type;
    double num_val = 0.0;
    bool bool_val = true;
    std::string str_val;
};

struct FsmState {
    std::string id;
    std::string label;
    std::string anim;
    int cooldown_ms = 0;
    double phase_hp_pct = 100.0;
    std::vector<FsmAction> entry_actions;
    std::vector<FsmAction> tick_actions;
    std::vector<FsmAction> exit_actions;
    std::vector<FsmTransition> transitions;
};

static void parse_actions(const df_jval_t *arr, std::vector<FsmAction> &out)
{
    for (size_t i = 0; i < jcount(arr); i++) {
        const df_jval_t *it = jitem(arr, i);
        FsmAction a;
        if (it && it->type == DF_JSON_STRING) {
            a.op = trim(jscalar_text(it));
            a.raw_str = a.op;
        } else if (it && it->type == DF_JSON_OBJECT) {
            a.op = lower(trim(jstr(it, "call", jstr(it, "op", jstr(it, "action")))));
            a.args = jget(it, "args") ? jget(it, "args") : it;
            a.raw_str = jstr(a.args, "code", jstr(a.args, "lua"));
        }
        if (!a.op.empty()) out.push_back(a);
    }
}

static bool parse_one_transition(const df_jval_t *tobj, const std::string &def_from,
                                 FsmTransition &t, const std::string &doc_rel, df_diag_list_t *diags)
{
    t.id = jstr(tobj, "id", "tr");
    t.from = trim(jstr(tobj, "from", def_from));
    t.to = trim(jstr(tobj, "to", jstr(tobj, "target")));
    t.priority = (int)jnum(tobj, "priority", 0.0);

    const df_jval_t *cond = jget(tobj, "condition");
    if (!cond) cond = jget(tobj, "when");

    if (cond && cond->type == DF_JSON_OBJECT) {
        std::string ct = lower(trim(jstr(cond, "type")));
        if (!ct.empty()) {
            t.cond_type = ct;
            t.num_val = jnum(cond, "value", 0.0);
            t.bool_val = jbool(cond, "value", true);
            t.str_val = jstr(cond, "value", jstr(cond, "expr", ""));
        } else {
            static const char *const k_known[] = {
                "distance_lt", "distance_gt", "hp_pct_le", "has_los", "pain_taken", "timer_ms", "custom_lua"
            };
            for (const char *k : k_known) {
                if (jhas(cond, k)) {
                    t.cond_type = k;
                    t.num_val = jnum(cond, k, 0.0);
                    t.bool_val = jbool(cond, k, true);
                    t.str_val = jstr(cond, k, "");
                    break;
                }
            }
        }
    } else if (cond && cond->type == DF_JSON_STRING) {
        t.cond_type = lower(trim(jscalar_text(cond)));
        t.num_val = jnum(tobj, "value", 0.0);
        t.bool_val = jbool(tobj, "value", true);
        t.str_val = jstr(tobj, "value", "");
    } else {
        t.cond_type = lower(trim(jstr(tobj, "condition_type", "timer_ms")));
        t.num_val = jnum(tobj, "value", 1000.0);
    }

    static const char *const k_valid[] = {
        "distance_lt", "distance_gt", "hp_pct_le", "has_los", "pain_taken", "timer_ms", "custom_lua"
    };
    bool ok = false;
    for (const char *v : k_valid) if (t.cond_type == v) ok = true;
    if (!ok) {
        diag(diags, DF_SEV_ERROR, "VS_FSM_UNKNOWN_CONDITION", doc_rel, 1,
             "Unknown FSM transition condition '" + t.cond_type + "'.");
        return false;
    }
    if (t.cond_type == "custom_lua") {
        std::string expr = trim(t.str_val).empty() ? "false" : t.str_val;
        std::string lerr;
        int lline = 0;
        if (!lua_syntax_ok("return (" + expr + ")", t.id, lerr, lline)) {
            diag(diags, DF_SEV_ERROR, "VS_LUA_SYNTAX_ERROR", doc_rel, lline,
                 "Invalid custom_lua transition condition '" + expr + "': " + lerr);
            return false;
        }
    }
    return true;
}

static void emit_fsm_action(const FsmAction &a, LuaWriter &w)
{
    const std::string &op = a.op;
    if (op == "stop" || op == "ai.stop") {
        w.line("if actor ~= nil and actor.stop then actor:stop() end");
    } else if (op == "face_target" || op == "face") {
        w.line("if actor ~= nil and target ~= nil and actor.face then actor:face(target) end");
    } else if (op == "pursue_target" || op == "move_to_target" || op == "pursue") {
        w.line("if actor ~= nil and target ~= nil and actor.pursue then actor:pursue(target) end");
    } else if (op == "follow_player") {
        w.line("local _ldr = player.all()[1]");
        w.line("if actor ~= nil and _ldr ~= nil and actor.move_to_entity then actor:move_to_entity(_ldr, 128) end");
    } else if (op == "anim" || op == "force_animation" || op == "play_anim") {
        std::string an = jstr(a.args, "anim", jstr(a.args, "node", "idle"));
        w.line("if actor ~= nil and actor.force_animation then actor:force_animation(" + lua_quote(an) + ", 0.1) end");
    } else if (op == "melee" || op == "damage_target") {
        double dmg = jnum(a.args, "damage", 20.0);
        double rng = jnum(a.args, "range", 240.0);
        w.line("if actor ~= nil and target ~= nil and actor:distance(target) and actor:distance(target) <= " +
               fmt_num(rng) + " then");
        w.indent();
        w.line("target:damage(" + lua_quote("damage/melee_" + fmt_num(dmg)) + ", actor)");
        w.dedent();
        w.line("end");
    } else if (op == "fire_projectile" || op == "fire") {
        std::string proj = jstr(a.args, "projectile", "projectile/imp_fireball");
        std::string tag = jstr(a.args, "tag", "muzzle");
        w.line("if actor ~= nil and target ~= nil and actor.fire then actor:fire(" +
               lua_quote(proj) + ", " + lua_quote(tag) + ", target) end");
    } else if (op == "glow" || op == "tint") {
        double r = jnum(a.args, "r", jnum(a.args, "red", 1.0));
        double g = jnum(a.args, "g", jnum(a.args, "green", 0.3));
        double b = jnum(a.args, "b", jnum(a.args, "blue", 0.1));
        double s = jnum(a.args, "seconds", 0.25);
        w.line("if actor ~= nil and actor.glow then actor:glow(" +
               fmt_num(r) + ", " + fmt_num(g) + ", " + fmt_num(b) + ", " + fmt_num(s) + ") end");
    } else if (op == "set_var" || op == "net.set_var") {
        std::string k = jstr(a.args, "key", "fsm_var");
        const df_jval_t *vv = jget(a.args, "value");
        std::string vlit = vv ? (vv->type == DF_JSON_STRING ? lua_quote(jstr(a.args, "value"))
                                : vv->type == DF_JSON_BOOL ? (vv->bval ? "true" : "false")
                                : fmt_num(jnum(a.args, "value", 0.0)))
                              : "true";
        w.line("net.set_var(" + lua_quote(k) + ", " + vlit + ")");
    } else if (op == "broadcast" || op == "net.send") {
        std::string ch = jstr(a.args, "channel", "fsm_event");
        std::string val = jstr(a.args, "value", "step");
        w.line("net.send(\"all\", " + lua_quote(ch) + ", " + lua_quote(val) + ")");
    } else if (op == "spawn") {
        std::string def = jstr(a.args, "def", "enemy");
        w.line("if actor ~= nil and actor:position() ~= nil then entity.spawn(" + lua_quote(def) + ", actor:position()) end");
    } else if (op == "music") {
        std::string st = jstr(a.args, "state", "combat");
        w.line("net.set_var(\"music_state\", " + lua_quote(st) + ")");
    } else if (op == "set_phase") {
        int ph = (int)jnum(a.args, "phase", 2.0);
        w.line("ctx.phase = " + std::to_string(ph));
        w.line("net.set_var(\"boss_phase\", " + std::to_string(ph) + ")");
    } else if (op == "lua" || op == "custom_lua") {
        if (!a.raw_str.empty()) {
            for (const auto &ln : split_lines(a.raw_str)) w.line(ln);
        }
    } else {
        /* Safe fallback for custom action labels from UI cards */
        w.line("ctx.last_action = " + lua_quote(op));
    }
}

static std::string cond_lua_expr(const FsmTransition &t)
{
    if (t.cond_type == "distance_lt") return "(dist ~= nil and dist < " + fmt_num(t.num_val) + ")";
    if (t.cond_type == "distance_gt") return "(dist ~= nil and dist > " + fmt_num(t.num_val) + ")";
    if (t.cond_type == "hp_pct_le") return "(hp_pct <= " + fmt_num(t.num_val) + ")";
    if (t.cond_type == "has_los") return t.bool_val ? "(has_los == true)" : "(has_los == false)";
    if (t.cond_type == "pain_taken") return t.bool_val ? "(ctx.pain_taken == true)" : "(not ctx.pain_taken)";
    if (t.cond_type == "timer_ms") return "(elapsed_ms >= " + fmt_num(t.num_val) + ")";
    if (t.cond_type == "custom_lua") {
        std::string e = trim(t.str_val);
        return "(" + (e.empty() ? "false" : e) + ")";
    }
    return "false";
}

} /* namespace */

bool compile_fsm(df_core_ctx_t *core, const std::string &mod_dir, const std::string &doc_rel,
                 const df_jval_t *doc, df_vscript_compile_report_t *rep, df_diag_list_t *diags)
{
    std::string slug = ident(jstr(doc, "name", file_stem(doc_rel)));
    std::string out_rel = to_forward(trim(jstr(doc, "output", "scripts/" + slug + "_fsm.lua")));
    if (out_rel.empty()) out_rel = "scripts/" + slug + "_fsm.lua";

    std::string entity_def = trim(jstr(doc, "entity_def"));
    if (entity_def.empty()) {
        std::string td = trim(jstr(doc, "target_decl"));
        if (!td.empty()) entity_def = file_stem(td);
    }

    const df_jval_t *sarr = jget(doc, "states");
    if (!sarr || sarr->type != DF_JSON_ARRAY || sarr->count == 0) {
        diag(diags, DF_SEV_ERROR, "VS_FSM_NO_STATES", doc_rel, 1, "FSM document contains no states.");
        return false;
    }

    std::vector<FsmState> states;
    std::unordered_map<std::string, size_t> state_by_id;
    bool has_errors = false;

    for (size_t i = 0; i < sarr->count; i++) {
        const df_jval_t *so = sarr->items[i];
        FsmState st;
        st.id = trim(jstr(so, "id"));
        st.label = jstr(so, "name", jstr(so, "label", humanize(st.id)));
        st.anim = trim(jstr(so, "anim"));
        st.cooldown_ms = (int)jnum(so, "cooldown_ms", 0.0);
        st.phase_hp_pct = jnum(so, "phase_hp_pct", 100.0);
        if (st.id.empty()) {
            diag(diags, DF_SEV_ERROR, "VS_FSM_INVALID_STATE", doc_rel, 1, "FSM state is missing an 'id'.");
            has_errors = true;
            continue;
        }
        if (state_by_id.count(st.id)) {
            diag(diags, DF_SEV_ERROR, "VS_FSM_DUPLICATE_STATE", doc_rel, 1, "Duplicate FSM state '" + st.id + "'.");
            has_errors = true;
            continue;
        }
        parse_actions(jget(so, "entry_actions"), st.entry_actions);
        parse_actions(jget(so, "tick_actions"), st.tick_actions);
        parse_actions(jget(so, "exit_actions"), st.exit_actions);

        /* Validate any inline lua actions */
        for (const auto *alist : { &st.entry_actions, &st.tick_actions, &st.exit_actions }) {
            for (const auto &act : *alist) {
                if ((act.op == "lua" || act.op == "custom_lua") && !act.raw_str.empty()) {
                    std::string lerr;
                    int lline = 0;
                    if (!lua_syntax_ok(act.raw_str, st.id, lerr, lline)) {
                        diag(diags, DF_SEV_ERROR, "VS_LUA_SYNTAX_ERROR", doc_rel, lline,
                             "Lua syntax error in state '" + st.id + "' action: " + lerr);
                        has_errors = true;
                    }
                }
            }
        }

        const df_jval_t *inline_tr = jget(so, "transitions");
        for (size_t k = 0; k < jcount(inline_tr); k++) {
            FsmTransition tr;
            if (!parse_one_transition(jitem(inline_tr, k), st.id, tr, doc_rel, diags)) has_errors = true;
            else st.transitions.push_back(tr);
        }

        state_by_id[st.id] = states.size();
        states.push_back(st);
    }

    const df_jval_t *top_tr = jget(doc, "transitions");
    for (size_t i = 0; i < jcount(top_tr); i++) {
        FsmTransition tr;
        if (!parse_one_transition(jitem(top_tr, i), "", tr, doc_rel, diags)) {
            has_errors = true;
            continue;
        }
        auto fit = state_by_id.find(tr.from);
        if (fit == state_by_id.end()) {
            diag(diags, DF_SEV_ERROR, "VS_FSM_UNKNOWN_SOURCE", doc_rel, 1,
                 "Transition '" + tr.id + "' originates from unknown state '" + tr.from + "'.");
            has_errors = true;
            continue;
        }
        states[fit->second].transitions.push_back(tr);
    }

    int total_transitions = 0;
    for (auto &st : states) {
        for (const auto &tr : st.transitions) {
            if (!state_by_id.count(tr.to)) {
                diag(diags, DF_SEV_ERROR, "VS_FSM_UNKNOWN_TARGET", doc_rel, 1,
                     "Transition from '" + st.id + "' targets unknown state '" + tr.to + "'.");
                has_errors = true;
            }
            total_transitions++;
        }
        std::stable_sort(st.transitions.begin(), st.transitions.end(),
                         [](const FsmTransition &a, const FsmTransition &b) { return a.priority > b.priority; });
    }

    std::string initial = trim(jstr(doc, "initial", states.empty() ? "" : states[0].id));
    if (!state_by_id.count(initial)) {
        diag(diags, DF_SEV_ERROR, "VS_FSM_BAD_INITIAL", doc_rel, 1,
             "Initial state '" + initial + "' does not exist in states[].");
        has_errors = true;
    }
    if (has_errors) return false;
    if (!mod_dir.empty() && !output_is_ours(mod_dir, out_rel, diags)) return false;

    bool global_mode = (entity_def.empty() || lower(entity_def) == "global" || lower(entity_def) == "music");

    /* Emit host-authoritative Lua 5.4.9 */
    LuaWriter w;
    w.line("api = 1");
    w.line("-- @df:generated doomforge.fsm/1 " + to_forward(doc_rel));
    w.blank();
    w.line("local _fsm_states = {}");
    w.line("local _fsm_instances = {}");
    w.blank();
    w.line("local function _fsm_pick_target(actor)");
    w.indent();
    w.line("if actor == nil then return nil end");
    w.line("if actor.enemy then");
    w.indent();
    w.line("local cur = actor:enemy()");
    w.line("if cur ~= nil and cur:alive() then return cur end");
    w.dedent();
    w.line("end");
    w.line("local pls = player.all()");
    w.line("if pls and pls[1] and pls[1]:alive() then return pls[1] end");
    w.line("return nil");
    w.dedent();
    w.line("end");
    w.blank();

    w.line("local function _fsm_enter(ctx, next_id, now_ms)");
    w.indent();
    w.line("local prev = _fsm_states[ctx.state]");
    w.line("local actor = ctx.actor");
    w.line("local target = _fsm_pick_target(actor)");
    w.line("if prev and prev.on_exit then");
    w.indent();
    w.line("prev.on_exit(ctx, actor, target)");
    w.line("if prev.cooldown_ms and prev.cooldown_ms > 0 then");
    w.indent();
    w.line("ctx.cooldown_until[ctx.state] = now_ms + prev.cooldown_ms");
    w.dedent();
    w.line("end");
    w.dedent();
    w.line("end");
    w.line("ctx.state = next_id");
    w.line("ctx.entered_ms = now_ms");
    w.line("ctx.pain_taken = false");
    w.line("if actor ~= nil and actor.set_net_var then actor:set_net_var(\"fsm_state\", next_id) end");
    w.line("net.set_var(" + lua_quote(slug + "_state") + ", next_id)");
    w.line("local cur = _fsm_states[next_id]");
    w.line("if cur then");
    w.indent();
    w.line("if cur.anim ~= \"\" and actor ~= nil and actor.force_animation then");
    w.indent();
    w.line("actor:force_animation(cur.anim, 0.08)");
    w.dedent();
    w.line("end");
    w.line("if cur.on_enter then cur.on_enter(ctx, actor, target) end");
    w.dedent();
    w.line("end");
    w.dedent();
    w.line("end");

    for (const auto &st : states) {
        w.blank();
        size_t tok = w.begin_node(st.id);
        w.line("_fsm_states[" + lua_quote(st.id) + "] = {");
        w.indent();
        w.line("id = " + lua_quote(st.id) + ",");
        w.line("anim = " + lua_quote(st.anim) + ",");
        w.line("cooldown_ms = " + std::to_string(st.cooldown_ms) + ",");
        w.line("phase_hp_pct = " + fmt_num(st.phase_hp_pct) + ",");
        w.line("on_enter = function(ctx, actor, target)");
        w.indent();
        for (const auto &a : st.entry_actions) emit_fsm_action(a, w);
        w.dedent();
        w.line("end,");
        w.line("on_tick = function(ctx, actor, target, dt)");
        w.indent();
        for (const auto &a : st.tick_actions) emit_fsm_action(a, w);
        w.dedent();
        w.line("end,");
        w.line("on_exit = function(ctx, actor, target)");
        w.indent();
        for (const auto &a : st.exit_actions) emit_fsm_action(a, w);
        w.dedent();
        w.line("end,");
        w.line("next_state = function(ctx, actor, target, dist, hp_pct, has_los, elapsed_ms, now_ms)");
        w.indent();
        for (const auto &tr : st.transitions) {
            const FsmState &dst = states[state_by_id[tr.to]];
            std::string guard = cond_lua_expr(tr);
            if (dst.cooldown_ms > 0) {
                guard += " and (now_ms >= (ctx.cooldown_until[" + lua_quote(tr.to) + "] or 0))";
            }
            if (dst.phase_hp_pct > 0.0 && dst.phase_hp_pct < 100.0 && tr.cond_type != "hp_pct_le") {
                guard += " and (hp_pct <= " + fmt_num(dst.phase_hp_pct) + ")";
            }
            w.line("if " + guard + " then return " + lua_quote(tr.to) + " end");
        }
        w.line("return nil");
        w.dedent();
        w.line("end,");
        w.dedent();
        w.line("}");
        w.end_node(tok);
    }

    w.blank();
    w.line("local function _fsm_step(ctx, dt)");
    w.indent();
    w.line("local actor = ctx.actor");
    if (!global_mode) {
        w.line("if actor == nil or not actor:alive() then return end");
    }
    w.line("local now_ms = now() * 1000.0");
    w.line("local elapsed_ms = now_ms - ctx.entered_ms");
    w.line("local target = _fsm_pick_target(actor)");
    w.line("local dist = (actor ~= nil and target ~= nil) and actor:distance(target) or nil");
    w.line("local hp_pct = 100.0");
    w.line("if actor ~= nil and actor.health and actor.max_health then");
    w.indent();
    w.line("local h, mh = actor:health(), actor:max_health()");
    w.line("if h and mh and mh > 0 then hp_pct = (h * 100.0) / mh end");
    w.dedent();
    w.line("end");
    w.line("local has_los = (target ~= nil) and ((not actor) or (not actor.can_see) or (actor:can_see(target) ~= false))");
    w.line("local cur = _fsm_states[ctx.state]");
    w.line("if not cur then return end");
    w.line("local nxt = cur.next_state(ctx, actor, target, dist, hp_pct, has_los, elapsed_ms, now_ms)");
    w.line("if nxt ~= nil and nxt ~= ctx.state then");
    w.indent();
    w.line("_fsm_enter(ctx, nxt, now_ms)");
    w.line("cur = _fsm_states[ctx.state]");
    w.dedent();
    w.line("end");
    w.line("if cur and cur.on_tick then cur.on_tick(ctx, actor, target, dt) end");
    w.dedent();
    w.line("end");
    w.blank();

    if (global_mode) {
        w.line("on.map_start(" + lua_quote(slug + "_init") + ", function()");
        w.indent();
        w.line("if not net.is_host() then return end");
        w.line("local ctx = { actor = nil, state = " + lua_quote(initial) +
               ", entered_ms = now() * 1000.0, pain_taken = false, phase = 1, cooldown_until = {} }");
        w.line("_fsm_instances[1] = ctx");
        w.line("_fsm_enter(ctx, " + lua_quote(initial) + ", ctx.entered_ms)");
        w.dedent();
        w.line("end)");
        w.blank();
        w.line("on.tick(" + lua_quote(slug + "_tick") + ", function(dt)");
        w.indent();
        w.line("if not net.is_host() then return end");
        w.line("if _fsm_instances[1] then _fsm_step(_fsm_instances[1], dt) end");
        w.dedent();
        w.line("end)");
    } else {
        w.line("local function _fsm_attach(actor)");
        w.indent();
        w.line("if actor == nil or _fsm_instances[actor] ~= nil then return end");
        w.line("local ctx = { actor = actor, state = " + lua_quote(initial) +
               ", entered_ms = now() * 1000.0, pain_taken = false, phase = 1, cooldown_until = {} }");
        w.line("_fsm_instances[actor] = ctx");
        w.line("_fsm_enter(ctx, " + lua_quote(initial) + ", ctx.entered_ms)");
        w.dedent();
        w.line("end");
        w.blank();
        w.line("on.spawn(" + lua_quote(entity_def) + ", function(actor)");
        w.indent();
        w.line("if not net.is_host() then return end");
        w.line("_fsm_attach(actor)");
        w.dedent();
        w.line("end)");
        w.blank();
        w.line("on.pain(" + lua_quote(entity_def) + ", function(actor)");
        w.indent();
        w.line("if not net.is_host() then return end");
        w.line("local ctx = _fsm_instances[actor]");
        w.line("if ctx then ctx.pain_taken = true end");
        w.dedent();
        w.line("end)");
        w.blank();
        w.line("on.death(" + lua_quote(entity_def) + ", function(actor)");
        w.indent();
        w.line("if not net.is_host() then return end");
        w.line("_fsm_instances[actor] = nil");
        w.dedent();
        w.line("end)");
        w.blank();
        w.line("on.tick(" + lua_quote(slug + "_tick") + ", function(dt)");
        w.indent();
        w.line("if not net.is_host() then return end");
        w.line("for actor, ctx in pairs(_fsm_instances) do");
        w.indent();
        w.line("if actor == nil or not actor:alive() then");
        w.indent();
        w.line("_fsm_instances[actor] = nil");
        w.dedent();
        w.line("else");
        w.indent();
        w.line("_fsm_step(ctx, dt)");
        w.dedent();
        w.line("end");
        w.dedent();
        w.line("end");
        w.dedent();
        w.line("end)");
    }

    std::string lua_text = w.text();
    std::string syn_err;
    int syn_line = 0;
    if (!lua_syntax_ok(lua_text, out_rel, syn_err, syn_line)) {
        diag(diags, DF_SEV_ERROR, "VS_EMITTED_LUA_INVALID", out_rel, syn_line,
             "Internal FSM transpiler syntax failure: " + syn_err);
        return false;
    }

    std::string sm_rel = to_forward(doc_rel);
    if (ends_with_ci(sm_rel, ".state.json")) sm_rel = sm_rel.substr(0, sm_rel.size() - 11) + ".sourcemap.json";
    else if (ends_with_ci(sm_rel, ".json")) sm_rel = sm_rel.substr(0, sm_rel.size() - 5) + ".sourcemap.json";
    else sm_rel += ".sourcemap.json";

    std::string sm_text = sourcemap_json(to_forward(doc_rel), out_rel, "fsm", w.ranges());
    if (!write_tracked(mod_dir, out_rel, lua_text, "vscript-fsm", diags)) return false;
    if (!write_tracked(mod_dir, sm_rel, sm_text, "vscript-fsm", diags)) return false;

    int coop_ok = 1;
    if (file_exists(path_join(mod_dir, "mod.json"))) {
        std::string sim_err;
        coop_ok = run_coop_sim(core, mod_dir, sim_err) ? 1 : 0;
    }

    if (rep) {
        rep->ok = 1;
        copy_cstr(rep->kind, sizeof(rep->kind), "fsm");
        copy_cstr(rep->out_primary_path, sizeof(rep->out_primary_path), out_rel);
        copy_cstr(rep->out_sourcemap_path, sizeof(rep->out_sourcemap_path), sm_rel);
        rep->state_count = (int)states.size();
        rep->transition_count = total_transitions;
        rep->node_count = (int)states.size();
        rep->wire_count = total_transitions;
        rep->generated_lines = w.line_count();
        rep->coop_sim_passed = coop_ok;
    }
    return true;
}

} /* namespace dfvs */
