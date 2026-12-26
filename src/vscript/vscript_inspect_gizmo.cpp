/* vscript_inspect_gizmo.cpp -- Read-only hand-authored & generated Lua visual inspector
 * (`df_vscript_inspect_lua_json`) and 3D Viewport Spatial Gizmo CST patcher & lister
 * (`df_vscript_apply_gizmo`, `df_vscript_list_gizmos_json`).
 * Pure 7-bit ASCII.
 */
#define WIN32_LEAN_AND_MEAN
#define NOMINMAX
#include <windows.h>

#include "vscript_internal.h"

#include <algorithm>
#include <cctype>
#include <cmath>
#include <cstdio>
#include <cstdlib>
#include <cstring>

using namespace dfvs;

/* =====================================================================
 * 1. Read-Only Lua Visual Inspector (`df_vscript_inspect_lua_json`)
 * ===================================================================== */

namespace {

struct LuaTok {
    enum Kind { IDENT, STR, NUM, PUNCT } kind;
    std::string text;
    int line = 1;
};

/* Strip comments while extracting `-- @df:node <id>` and `-- @df:generated <fmt> <sidecar>`
 * metadata, and tokenize the remaining Lua code without mutating the file. */
static void lex_lua_readonly(const std::string &src,
                             std::vector<LuaTok> &tokens,
                             std::map<std::string, std::pair<int, int>> &node_ranges,
                             std::map<int, std::string> &line_to_node,
                             bool &is_generated,
                             std::string &gen_sidecar)
{
    size_t i = 0, n = src.size();
    int line = 1;
    std::string active_node;
    int active_start = 0;

    auto close_active = [&](int end_line) {
        if (!active_node.empty()) {
            int el = std::max(active_start, end_line);
            if (!node_ranges.count(active_node)) {
                node_ranges[active_node] = std::make_pair(active_start, el);
            } else {
                node_ranges[active_node].second = std::max(node_ranges[active_node].second, el);
            }
            for (int l = active_start; l <= el; l++) line_to_node[l] = active_node;
            active_node.clear();
        }
    };

    while (i < n) {
        char c = src[i];
        if (c == '\n') { line++; i++; continue; }
        if (isspace((unsigned char)c)) { i++; continue; }

        /* Comments: `--[[ ... ]]` or `-- ...` */
        if (c == '-' && i + 1 < n && src[i + 1] == '-') {
            if (i + 3 < n && src[i + 2] == '[' && (src[i + 3] == '[' || src[i + 3] == '=')) {
                size_t eqs = 0;
                size_t k = i + 3;
                while (k < n && src[k] == '=') { eqs++; k++; }
                if (k < n && src[k] == '[') {
                    i = k + 1;
                    std::string closer = "]" + std::string(eqs, '=') + "]";
                    while (i < n && src.compare(i, closer.size(), closer) != 0) {
                        if (src[i] == '\n') line++;
                        i++;
                    }
                    if (i < n) i += closer.size();
                    continue;
                }
            }
            size_t eol = src.find('\n', i + 2);
            std::string cmt = trim(src.substr(i + 2, eol == std::string::npos ? std::string::npos : (eol - (i + 2))));
            if (starts_with(cmt, "@df:node ")) {
                close_active(line - 1);
                active_node = trim(cmt.substr(9));
                active_start = line;
            } else if (starts_with(cmt, "@df:generated")) {
                is_generated = true;
                std::string rest = trim(cmt.substr(13));
                size_t sp = rest.find(' ');
                if (sp != std::string::npos) gen_sidecar = trim(rest.substr(sp + 1));
            }
            i = (eol == std::string::npos) ? n : eol;
            continue;
        }

        /* Long bracket strings `[[ ... ]]` / `[=[ ... ]=]` */
        if (c == '[' && i + 1 < n && (src[i + 1] == '[' || src[i + 1] == '=')) {
            size_t eqs = 0, k = i + 1;
            while (k < n && src[k] == '=') { eqs++; k++; }
            if (k < n && src[k] == '[') {
                size_t s0 = k + 1;
                i = s0;
                int sline = line;
                std::string closer = "]" + std::string(eqs, '=') + "]";
                while (i < n && src.compare(i, closer.size(), closer) != 0) {
                    if (src[i] == '\n') line++;
                    i++;
                }
                tokens.push_back({ LuaTok::STR, src.substr(s0, i - s0), sline });
                if (i < n) i += closer.size();
                continue;
            }
        }

        /* Quoted strings */
        if (c == '"' || c == '\'') {
            char q = c;
            int sline = line;
            i++;
            std::string val;
            while (i < n && src[i] != q) {
                if (src[i] == '\\' && i + 1 < n) {
                    char nx = src[i + 1];
                    if (nx == 'n') val += '\n';
                    else if (nx == 't') val += '\t';
                    else val += nx;
                    i += 2;
                    continue;
                }
                if (src[i] == '\n') line++;
                val += src[i++];
            }
            if (i < n && src[i] == q) i++;
            tokens.push_back({ LuaTok::STR, val, sline });
            continue;
        }

        /* Identifiers */
        if (isalpha((unsigned char)c) || c == '_') {
            size_t s0 = i;
            while (i < n && (isalnum((unsigned char)src[i]) || src[i] == '_')) i++;
            tokens.push_back({ LuaTok::IDENT, src.substr(s0, i - s0), line });
            continue;
        }

        /* Numbers */
        if (isdigit((unsigned char)c)) {
            size_t s0 = i;
            while (i < n && (isalnum((unsigned char)src[i]) || src[i] == '.' || src[i] == '_')) i++;
            tokens.push_back({ LuaTok::NUM, src.substr(s0, i - s0), line });
            continue;
        }

        /* Punctuation */
        tokens.push_back({ LuaTok::PUNCT, std::string(1, c), line });
        i++;
    }
    close_active(line);
}

static void add_unique(std::vector<std::string> &v, const std::string &s)
{
    if (s.empty()) return;
    if (std::find(v.begin(), v.end(), s) == v.end()) v.push_back(s);
}

} /* namespace */

extern "C" char *df_vscript_inspect_lua_json(df_core_ctx_t *core_opt,
                                             const char *mod_dir_opt,
                                             const char *lua_path,
                                             df_diag_list_t *diags)
{
    (void)core_opt;
    if (!lua_path || !lua_path[0]) {
        diag(diags, DF_SEV_ERROR, "VS_INSPECT_MISSING_PATH", "", 0,
             "df_vscript_inspect_lua_json requires lua_path.");
        char *err = (char *)malloc(64);
        if (err) strcpy_s(err, 64, "{\"ok\":false,\"error\":\"missing lua_path\"}");
        return err;
    }

    std::string mod_dir = (mod_dir_opt && mod_dir_opt[0]) ? std::string(mod_dir_opt) : std::string();
    std::string full = lua_path;
    if (!mod_dir.empty() && !file_exists(full)) {
        std::string cand = path_join(mod_dir, lua_path);
        if (file_exists(cand)) full = cand;
    }
    if (mod_dir.empty()) {
        std::string p = to_backslash(full);
        std::string lp = lower(p);
        size_t sp = lp.rfind("\\scripts\\");
        if (sp != std::string::npos) mod_dir = p.substr(0, sp);
    }

    std::string src;
    if (!read_text(full, src)) {
        diag(diags, DF_SEV_ERROR, "VS_INSPECT_UNREADABLE", lua_path, 0,
             "Could not read Lua script '" + full + "'.");
        std::string js = "{\"ok\":false,\"path\":" + json_str(to_forward(lua_path)) + diags_json_fields(diags) + "}";
        char *out = (char *)malloc(js.size() + 1);
        if (out) memcpy(out, js.c_str(), js.size() + 1);
        return out;
    }

    const Catalog &cat = catalog();
    std::string rel = mod_dir.empty() ? to_forward(full) : rel_from_mod(mod_dir, full);
    int total_lines = (int)split_lines(src).size();

    std::vector<LuaTok> toks;
    std::map<std::string, std::pair<int, int>> node_ranges;
    std::map<int, std::string> line_to_node;
    bool is_generated = false;
    std::string sidecar_rel;
    lex_lua_readonly(src, toks, node_ranges, line_to_node, is_generated, sidecar_rel);

    /* Probe .studio sidecars & sourcemaps if mod_dir is known */
    bool has_sidecar = false;
    if (!mod_dir.empty()) {
        if (!sidecar_rel.empty() && file_exists(path_join(mod_dir, sidecar_rel))) {
            has_sidecar = true;
        } else {
            std::string stem = file_stem(rel);
            std::string c1 = ".studio/logic/" + stem + ".graph.json";
            std::string fsm_stem = ends_with_ci(stem, "_fsm") ? stem.substr(0, stem.size() - 4) : stem;
            std::string c2 = ".studio/fsm/" + fsm_stem + ".state.json";
            if (file_exists(path_join(mod_dir, c1))) { sidecar_rel = c1; has_sidecar = true; }
            else if (file_exists(path_join(mod_dir, c2))) { sidecar_rel = c2; has_sidecar = true; }
        }
        if (has_sidecar) {
            std::string sm = sidecar_rel;
            if (ends_with_ci(sm, ".graph.json")) sm = sm.substr(0, sm.size() - 11) + ".sourcemap.json";
            else if (ends_with_ci(sm, ".state.json")) sm = sm.substr(0, sm.size() - 11) + ".sourcemap.json";
            std::string sm_txt;
            JDoc sm_doc;
            if (read_text(path_join(mod_dir, sm), sm_txt) && sm_doc.parse(sm_txt)) {
                const df_jval_t *snodes = jget(sm_doc.root, "nodes");
                if (snodes && snodes->type == DF_JSON_OBJECT) {
                    for (size_t i = 0; i < snodes->count; i++) {
                        std::string nid = snodes->pairs[i].key ? snodes->pairs[i].key : "";
                        const df_jval_t *nv = snodes->pairs[i].val;
                        int sl = (int)jnum(nv, "start_line", 0.0);
                        int el = (int)jnum(nv, "end_line", 0.0);
                        if (!nid.empty() && sl > 0 && el >= sl) {
                            node_ranges[nid] = std::make_pair(sl, el);
                            for (int l = sl; l <= el; l++) line_to_node[l] = nid;
                        }
                    }
                }
            }
        }
    }

    int api_ver = 0;
    std::vector<std::string> requires_list;
    std::vector<std::string> enemies;
    std::vector<std::string> weapons;
    std::map<std::string, std::string> local_kit_aliases; /* local var -> kit name */

    struct EventHit { std::string hook; int line; std::string realm; std::string target; };
    struct FnHit { std::string name; int line; bool is_local; };
    std::vector<EventHit> events;
    std::vector<FnHit> functions;
    std::map<std::string, std::pair<int, std::string>> api_counts; /* call -> (count, realm) */

    int server_calls = 0, client_calls = 0, shared_calls = 0;

    auto record_call = [&](const std::string &cname, const std::string &realm) {
        auto &slot = api_counts[cname];
        slot.first++;
        slot.second = realm;
        if (realm == "server") server_calls++;
        else if (realm == "client") client_calls++;
        else shared_calls++;
    };

    /* Build fast method-name -> realm lookup from catalog */
    std::unordered_map<std::string, std::string> method_realms;
    for (const auto &nd : cat.nodes) {
        if (nd.form == "method" && !method_realms.count(nd.call)) {
            method_realms[nd.call] = nd.realm;
        }
    }

    for (size_t i = 0; i < toks.size(); i++) {
        /* `api = 1` */
        if (i + 2 < toks.size() && toks[i].kind == LuaTok::IDENT && toks[i].text == "api" &&
            toks[i + 1].text == "=" && toks[i + 2].kind == LuaTok::NUM) {
            api_ver = atoi(toks[i + 2].text.c_str());
        }

        /* `[local <alias> =] require("mod")` or `require "mod"` */
        if (toks[i].kind == LuaTok::IDENT && toks[i].text == "require") {
            std::string req_name;
            if (i + 1 < toks.size() && toks[i + 1].kind == LuaTok::STR) {
                req_name = toks[i + 1].text;
            } else if (i + 2 < toks.size() && toks[i + 1].text == "(" && toks[i + 2].kind == LuaTok::STR) {
                req_name = toks[i + 2].text;
            }
            if (!req_name.empty()) {
                add_unique(requires_list, req_name);
                if (i >= 2 && toks[i - 1].text == "=" && toks[i - 2].kind == LuaTok::IDENT) {
                    local_kit_aliases[toks[i - 2].text] = req_name;
                }
            }
        }

        /* `[local] function <name>(...)` */
        if (toks[i].kind == LuaTok::IDENT && toks[i].text == "function") {
            bool is_loc = (i >= 1 && toks[i - 1].kind == LuaTok::IDENT && toks[i - 1].text == "local");
            if (i + 1 < toks.size() && toks[i + 1].kind == LuaTok::IDENT) {
                std::string fname = toks[i + 1].text;
                size_t k = i + 2;
                while (k + 1 < toks.size() && (toks[k].text == "." || toks[k].text == ":") &&
                       toks[k + 1].kind == LuaTok::IDENT) {
                    fname += toks[k].text + toks[k + 1].text;
                    k += 2;
                }
                functions.push_back({ fname, toks[i].line, is_loc });
            }
        }

        /* `on.<hook>(...)` */
        if (i + 3 < toks.size() && toks[i].kind == LuaTok::IDENT && toks[i].text == "on" &&
            toks[i + 1].text == "." && toks[i + 2].kind == LuaTok::IDENT && toks[i + 3].text == "(") {
            std::string hname = toks[i + 2].text;
            std::string arg1 = (i + 4 < toks.size() && toks[i + 4].kind == LuaTok::STR) ? toks[i + 4].text : "";
            const NodeDef *hd = find_node("on." + hname);
            std::string rl = hd ? hd->realm : "server";
            events.push_back({ hname, toks[i].line, rl, arg1 });
            record_call("on." + hname, rl);
            if ((hname == "enemy" || hname == "spawn" || hname == "damage" || hname == "death" || hname == "pain") &&
                !arg1.empty()) {
                add_unique(enemies, arg1);
            }
            if ((hname == "weapon_fire" || hname == "weapon_deploy" || hname == "weapon_reload") && !arg1.empty()) {
                add_unique(weapons, arg1);
            }
            continue;
        }

        /* `<ns>.<member>(` -- engine API field call or SDK kit call */
        if (i + 3 < toks.size() && toks[i].kind == LuaTok::IDENT &&
            (toks[i + 1].text == "." || toks[i + 1].text == ":") &&
            toks[i + 2].kind == LuaTok::IDENT && toks[i + 3].text == "(") {
            std::string lhs = toks[i].text;
            std::string sep = toks[i + 1].text;
            std::string rhs = toks[i + 2].text;
            std::string arg1 = (i + 4 < toks.size() && toks[i + 4].kind == LuaTok::STR) ? toks[i + 4].text : "";

            /* Kit alias call? */
            auto kit_it = local_kit_aliases.find(lhs);
            std::string kit_name = (kit_it != local_kit_aliases.end()) ? kit_it->second : "";
            if (kit_name.empty() && find_kit(lhs)) kit_name = lhs;

            if (!kit_name.empty()) {
                const NodeDef *kd = find_node("kit." + kit_name + "." + rhs);
                if (kd) record_call(kit_name + "." + rhs, kd->realm);
                if ((kit_name == "enemy" || starts_with(kit_name, "enemy_")) &&
                    (rhs == "bind" || rhs == "on_spawn") && !arg1.empty()) {
                    add_unique(enemies, arg1);
                }
                if (kit_name == "weapon" && (rhs == "register" || rhs == "bind") && !arg1.empty()) {
                    add_unique(weapons, arg1);
                }
            }
            if (sep == "." && lhs == "net" && rhs == "on") {
                events.push_back({ "net.on", toks[i].line, "shared", arg1 });
            }
            if (sep == ".") {
                const NodeDef *ad = find_node("api." + lhs + "." + rhs);
                if (ad) record_call(lhs + "." + rhs, ad->realm);
            } else if (sep == ":") {
                if (rhs == "bind" && !arg1.empty()) {
                    /* Heuristic: check whether enemy or weapon kit was required */
                    bool has_wpn = std::find(requires_list.begin(), requires_list.end(), "weapon") != requires_list.end();
                    bool has_enm = std::find(requires_list.begin(), requires_list.end(), "enemy") != requires_list.end();
                    if (has_wpn && !has_enm) add_unique(weapons, arg1);
                    else add_unique(enemies, arg1);
                }
                auto mit = method_realms.find(rhs);
                if (mit != method_realms.end()) record_call(":" + rhs, mit->second);
            }
        }
    }

    std::string eff_realm = "shared";
    if (server_calls > 0 && client_calls > 0) eff_realm = "mixed";
    else if (server_calls > 0) eff_realm = "server";
    else if (client_calls > 0) eff_realm = "client";

    /* Serialize inspection JSON */
    auto str_arr = [](const std::vector<std::string> &v) -> std::string {
        std::string s = "[";
        for (size_t i = 0; i < v.size(); i++) {
            if (i) s += ",";
            s += json_str(v[i]);
        }
        s += "]";
        return s;
    };

    std::string o = "{";
    o += "\"ok\":true";
    o += ",\"path\":" + json_str(rel);
    o += ",\"line_count\":" + std::to_string(total_lines);
    o += ",\"api_version\":" + std::to_string(api_ver);
    o += ",\"is_generated\":" + std::string(is_generated ? "true" : "false");
    o += ",\"has_visual_sidecar\":" + std::string(has_sidecar ? "true" : "false");
    o += ",\"sidecar_rel_path\":" + json_str(sidecar_rel);
    o += ",\"requires\":" + str_arr(requires_list);
    o += ",\"enemies\":" + str_arr(enemies);
    o += ",\"weapons\":" + str_arr(weapons);

    o += ",\"events\":[";
    for (size_t i = 0; i < events.size(); i++) {
        if (i) o += ",";
        o += "{\"hook\":" + json_str(events[i].hook) + ",\"line\":" + std::to_string(events[i].line) +
             ",\"realm\":" + json_str(events[i].realm) + ",\"target\":" + json_str(events[i].target) + "}";
    }
    o += "]";

    o += ",\"functions\":[";
    for (size_t i = 0; i < functions.size(); i++) {
        if (i) o += ",";
        o += "{\"name\":" + json_str(functions[i].name) + ",\"line\":" + std::to_string(functions[i].line) +
             ",\"local\":" + (functions[i].is_local ? "true" : "false") + "}";
    }
    o += "]";

    o += ",\"api_calls\":[";
    bool first_c = true;
    for (const auto &kv : api_counts) {
        if (!first_c) o += ",";
        first_c = false;
        o += "{\"call\":" + json_str(kv.first) + ",\"count\":" + std::to_string(kv.second.first) +
             ",\"realm\":" + json_str(kv.second.second) + "}";
    }
    o += "]";

    o += ",\"realm_summary\":{\"server_calls\":" + std::to_string(server_calls) +
         ",\"client_calls\":" + std::to_string(client_calls) +
         ",\"shared_calls\":" + std::to_string(shared_calls) +
         ",\"effective_realm\":" + json_str(eff_realm) + "}";

    o += ",\"node_line_map\":{";
    bool first_n = true;
    for (const auto &kv : node_ranges) {
        if (!first_n) o += ",";
        first_n = false;
        o += json_str(kv.first) + ":{\"start_line\":" + std::to_string(kv.second.first) +
             ",\"end_line\":" + std::to_string(kv.second.second) + "}";
    }
    o += "}";

    o += ",\"line_node_map\":{";
    bool first_l = true;
    for (const auto &kv : line_to_node) {
        if (!first_l) o += ",";
        first_l = false;
        o += "\"" + std::to_string(kv.first) + "\":" + json_str(kv.second);
    }
    o += "}";
    o += "}";

    char *out = (char *)malloc(o.size() + 1);
    if (out) memcpy(out, o.c_str(), o.size() + 1);
    return out;
}

/* =====================================================================
 * 2. 3D Viewport Spatial Gizmo CST Patcher & Lister
 * ===================================================================== */

namespace {

static std::string fmt_vec3_decl(const float v[3])
{
    return fmt_num(v[0]) + " " + fmt_num(v[1]) + " " + fmt_num(v[2]);
}

static std::string fmt_vec3_json(const float v[3])
{
    return "[" + fmt_num(v[0]) + ", " + fmt_num(v[1]) + ", " + fmt_num(v[2]) + "]";
}

static bool parse_vec3_str(const std::string &s, float out[3])
{
    out[0] = out[1] = out[2] = 0.0f;
    std::vector<float> nums;
    const char *p = s.c_str();
    while (*p) {
        while (*p && !(isdigit((unsigned char)*p) || *p == '-' || *p == '+' || *p == '.')) p++;
        if (!*p) break;
        char *endp = nullptr;
        double v = strtod(p, &endp);
        if (endp == p) { p++; continue; }
        nums.push_back((float)v);
        p = endp;
        if (nums.size() == 3) break;
    }
    if (nums.empty()) return false;
    for (size_t i = 0; i < 3 && i < nums.size(); i++) out[i] = nums[i];
    return true;
}

static bool is_safe_mod_rel(const std::string &rel)
{
    if (rel.empty() || rel[0] == '/' || rel[0] == '\\') return false;
    if (rel.find(':') != std::string::npos || rel.find("..") != std::string::npos) return false;
    return true;
}

struct GizmoEntry {
    std::string kind;
    std::string id;
    std::string target_rel;
    float pos[3] = {0, 0, 0};
    float ext[3] = {0, 0, 0};
    float radius = 0.0f;
};

static void collect_gizmos_from_file(const std::string &mod_dir, const std::string &rel,
                                     std::vector<GizmoEntry> &out)
{
    std::string text;
    if (!read_text(path_join(mod_dir, rel), text)) return;
    df_cst_doc_t *cdoc = nullptr;
    df_diag_list_t quiet;
    df_diag_list_init(&quiet);
    bool is_json = ends_with_ci(rel, ".json");
    if (!df_cst_parse_as(text.c_str(), is_json ? DF_CST_FMT_JSON : DF_CST_FMT_DECL, &cdoc, &quiet) || !cdoc) {
        df_diag_list_free(&quiet);
        return;
    }

    auto read_cst_str = [&](const char *kp) -> std::string {
        char *v = df_cst_get_value(cdoc, kp);
        std::string s = v ? v : "";
        free(v);
        return s;
    };

    if (is_json) {
        JDoc jd;
        if (jd.parse(text) && jd.root->type == DF_JSON_OBJECT) {
            auto scan_map = [&](const char *section, const char *gkind) {
                const df_jval_t *sec = jget(jd.root, section);
                if (!sec || sec->type != DF_JSON_OBJECT) return;
                for (size_t i = 0; i < sec->count; i++) {
                    GizmoEntry g;
                    g.kind = gkind;
                    g.id = sec->pairs[i].key ? sec->pairs[i].key : "";
                    g.target_rel = to_forward(rel);
                    const df_jval_t *v = sec->pairs[i].val;
                    const df_jval_t *pa = jget(v, "pos") ? jget(v, "pos") : jget(v, "origin");
                    for (size_t k = 0; k < 3 && k < jcount(pa); k++) g.pos[k] = (float)jnum(v, nullptr, 0.0);
                    if (pa && pa->type == DF_JSON_ARRAY) {
                        for (size_t k = 0; k < 3 && k < pa->count; k++) {
                            g.pos[k] = (float)(pa->items[k]->is_int ? pa->items[k]->ival : pa->items[k]->nval);
                        }
                    }
                    const df_jval_t *ea = jget(v, "angles") ? jget(v, "angles") : jget(v, "ext");
                    if (ea && ea->type == DF_JSON_ARRAY) {
                        for (size_t k = 0; k < 3 && k < ea->count; k++) {
                            g.ext[k] = (float)(ea->items[k]->is_int ? ea->items[k]->ival : ea->items[k]->nval);
                        }
                    }
                    g.radius = (float)jnum(v, "radius", 0.0);
                    if (!g.id.empty()) out.push_back(g);
                }
            };
            scan_map("sockets", "socket");
            scan_map("wound_spheres", "wound_sphere");
            scan_map("weapon_sights", "weapon_sight");
            scan_map("anchors", "room_anchor");
            const df_jval_t *eb = jget(jd.root, "editor_bounds");
            if (eb && eb->type == DF_JSON_OBJECT) {
                GizmoEntry g;
                g.kind = "editor_bounds";
                g.id = "bounds";
                g.target_rel = to_forward(rel);
                const df_jval_t *mn = jget(eb, "mins");
                const df_jval_t *mx = jget(eb, "maxs");
                if (mn && mn->type == DF_JSON_ARRAY) {
                    for (size_t k = 0; k < 3 && k < mn->count; k++)
                        g.pos[k] = (float)(mn->items[k]->is_int ? mn->items[k]->ival : mn->items[k]->nval);
                }
                if (mx && mx->type == DF_JSON_ARRAY) {
                    for (size_t k = 0; k < 3 && k < mx->count; k++)
                        g.ext[k] = (float)(mx->items[k]->is_int ? mx->items[k]->ival : mx->items[k]->nval);
                }
                out.push_back(g);
            }
        }
    } else {
        /* 1. Scan `tag "<id>" { ... }` blocks in .decl */
        size_t pos = 0;
        while ((pos = text.find("tag \"", pos)) != std::string::npos) {
            size_t q1 = pos + 5;
            size_t q2 = text.find('"', q1);
            if (q2 == std::string::npos) break;
            std::string tid = text.substr(q1, q2 - q1);
            GizmoEntry g;
            g.kind = "socket";
            g.id = tid;
            g.target_rel = to_forward(rel);
            std::string off = read_cst_str(("tag[" + tid + "].offset").c_str());
            if (off.empty()) off = read_cst_str(("tag[" + tid + "].origin").c_str());
            parse_vec3_str(off, g.pos);
            std::string ang = read_cst_str(("tag[" + tid + "].angles").c_str());
            parse_vec3_str(ang, g.ext);
            out.push_back(g);
            pos = q2 + 1;
        }
        /* 2. editorBounds */
        std::string bmins = read_cst_str("edit.editorBounds.mins");
        std::string bmaxs = read_cst_str("edit.editorBounds.maxs");
        if (!bmins.empty() || !bmaxs.empty()) {
            GizmoEntry g;
            g.kind = "editor_bounds";
            g.id = "bounds";
            g.target_rel = to_forward(rel);
            parse_vec3_str(bmins, g.pos);
            parse_vec3_str(bmaxs, g.ext);
            out.push_back(g);
        }
        /* 3. wound3PosA..T spheres in edit.woundSpheres.<id> or clippingSpheres.item[k] */
        static const char *const k_wounds[] = {
            "wound3PosA","wound3PosB","wound3PosC","wound3PosD","wound3PosE","wound3PosF","wound3PosG","wound3PosH",
            "wound3PosI","wound3PosJ","wound3PosK","wound3PosL","wound3PosM","wound3PosN","wound3PosO","wound3PosP",
            "wound3PosQ","wound3PosR","wound3PosS","wound3PosT"
        };
        for (const char *wn : k_wounds) {
            std::string wo = read_cst_str((std::string("edit.woundSpheres.") + wn + ".origin").c_str());
            std::string wr = read_cst_str((std::string("edit.woundSpheres.") + wn + ".radius").c_str());
            if (!wo.empty() || !wr.empty()) {
                GizmoEntry g;
                g.kind = "wound_sphere";
                g.id = wn;
                g.target_rel = to_forward(rel);
                parse_vec3_str(wo, g.pos);
                g.radius = (float)atof(wr.c_str());
                out.push_back(g);
            }
        }
        /* 4. weapon_sight (`edit.sight.<id>`) & room_anchor (`edit.anchors.<id>`) */
        for (const char *sight_id : { "ads_offset", "hip_offset", "iron_sight" }) {
            std::string so = read_cst_str((std::string("edit.sight.") + sight_id + ".offset").c_str());
            if (!so.empty()) {
                GizmoEntry g;
                g.kind = "weapon_sight";
                g.id = sight_id;
                g.target_rel = to_forward(rel);
                parse_vec3_str(so, g.pos);
                parse_vec3_str(read_cst_str((std::string("edit.sight.") + sight_id + ".angles").c_str()), g.ext);
                out.push_back(g);
            }
        }
        for (const char *anc_id : { "door_north", "door_south", "door_east", "door_west", "spawn_start" }) {
            std::string ao = read_cst_str((std::string("edit.anchors.") + anc_id + ".origin").c_str());
            if (!ao.empty()) {
                GizmoEntry g;
                g.kind = "room_anchor";
                g.id = anc_id;
                g.target_rel = to_forward(rel);
                parse_vec3_str(ao, g.pos);
                parse_vec3_str(read_cst_str((std::string("edit.anchors.") + anc_id + ".angles").c_str()), g.ext);
                out.push_back(g);
            }
        }
    }

    df_cst_free(cdoc);
    df_diag_list_free(&quiet);
}

static void walk_mod_gizmo_files(const std::string &mod_dir, const std::string &sub,
                                 std::vector<std::string> &rels)
{
    std::string dir = sub.empty() ? mod_dir : path_join(mod_dir, sub);
    WIN32_FIND_DATAA fd;
    HANDLE h = FindFirstFileA(path_join(dir, "*").c_str(), &fd);
    if (h == INVALID_HANDLE_VALUE) return;
    do {
        std::string n = fd.cFileName;
        if (n == "." || n == ".." || n == ".build" || n == ".git") continue;
        std::string rel = sub.empty() ? n : (sub + "/" + n);
        if (fd.dwFileAttributes & FILE_ATTRIBUTE_DIRECTORY) {
            if (_stricmp(n.c_str(), "local") == 0 || _stricmp(n.c_str(), "ledger") == 0) continue;
            walk_mod_gizmo_files(mod_dir, rel, rels);
        } else if (ends_with_ci(n, ".decl") ||
                   (starts_with(lower(rel), ".studio/recipes/") && ends_with_ci(n, ".json"))) {
            rels.push_back(rel);
        }
    } while (FindNextFileA(h, &fd));
    FindClose(h);
}

} /* namespace */

extern "C" int df_vscript_apply_gizmo(df_core_ctx_t *core_opt,
                                      const df_vscript_gizmo_req_t *req,
                                      df_vscript_gizmo_report_t *out_rep,
                                      df_diag_list_t *diags)
{
    (void)core_opt;
    if (out_rep) memset(out_rep, 0, sizeof(*out_rep));
    if (!req || !req->mod_dir || !req->mod_dir[0] ||
        !req->target_rel_path || !req->target_rel_path[0] ||
        !req->gizmo_kind || !req->gizmo_kind[0] ||
        !req->item_id || !req->item_id[0]) {
        diag(diags, DF_SEV_ERROR, "VS_GIZMO_INVALID_ARGS", "", 0,
             "df_vscript_apply_gizmo requires mod_dir, target_rel_path, gizmo_kind, and item_id.");
        return 0;
    }

    std::string mod_dir = req->mod_dir;
    std::string rel = to_forward(trim(req->target_rel_path));
    std::string gkind = lower(trim(req->gizmo_kind));
    std::string iid = trim(req->item_id);

    if (!is_safe_mod_rel(rel)) {
        diag(diags, DF_SEV_ERROR, "VS_GIZMO_UNSAFE_PATH", rel, 0,
             "Gizmo target_rel_path must stay inside mod_dir.");
        return 0;
    }
    if (gkind != "socket" && gkind != "wound_sphere" && gkind != "editor_bounds" &&
        gkind != "weapon_sight" && gkind != "room_anchor") {
        diag(diags, DF_SEV_ERROR, "VS_GIZMO_BAD_KIND", rel, 0,
             "Unknown gizmo_kind '" + gkind +
             "'; expected socket, wound_sphere, editor_bounds, weapon_sight, or room_anchor.");
        return 0;
    }
    if (gkind == "wound_sphere" && req->radius <= 0.0f) {
        diag(diags, DF_SEV_ERROR, "VS_GIZMO_BAD_RADIUS", rel, 0,
             "wound_sphere radius must be strictly positive (> 0).");
        return 0;
    }

    bool is_json = ends_with_ci(rel, ".json");
    std::string full = path_join(mod_dir, rel);
    std::string existing;
    bool existed = read_text(full, existing);
    if (!existed) existing = is_json ? "{\n}\n" : "{\n}\n";

    df_cst_doc_t *cdoc = nullptr;
    if (!df_cst_parse_as(existing.c_str(), is_json ? DF_CST_FMT_JSON : DF_CST_FMT_DECL, &cdoc, diags) || !cdoc) {
        return 0;
    }

    bool ok = true;
    if (is_json) {
        std::string pvec = fmt_vec3_json(req->pos);
        std::string evec = fmt_vec3_json(req->ext);
        if (gkind == "socket") {
            ok = df_cst_set_value(cdoc, ("sockets." + iid + ".pos").c_str(), pvec.c_str(), diags) &&
                 df_cst_set_value(cdoc, ("sockets." + iid + ".angles").c_str(), evec.c_str(), diags);
        } else if (gkind == "wound_sphere") {
            ok = df_cst_set_value(cdoc, ("wound_spheres." + iid + ".pos").c_str(), pvec.c_str(), diags) &&
                 df_cst_set_value(cdoc, ("wound_spheres." + iid + ".radius").c_str(), fmt_num(req->radius).c_str(), diags);
        } else if (gkind == "editor_bounds") {
            ok = df_cst_set_value(cdoc, "editor_bounds.mins", pvec.c_str(), diags) &&
                 df_cst_set_value(cdoc, "editor_bounds.maxs", evec.c_str(), diags);
        } else if (gkind == "weapon_sight") {
            ok = df_cst_set_value(cdoc, ("weapon_sights." + iid + ".pos").c_str(), pvec.c_str(), diags) &&
                 df_cst_set_value(cdoc, ("weapon_sights." + iid + ".angles").c_str(), evec.c_str(), diags);
        } else if (gkind == "room_anchor") {
            ok = df_cst_set_value(cdoc, ("anchors." + iid + ".pos").c_str(), pvec.c_str(), diags) &&
                 df_cst_set_value(cdoc, ("anchors." + iid + ".angles").c_str(), evec.c_str(), diags);
        }
    } else {
        std::string pvec = json_str(fmt_vec3_decl(req->pos));
        std::string evec = json_str(fmt_vec3_decl(req->ext));
        bool has_ext = (std::fabs(req->ext[0]) + std::fabs(req->ext[1]) + std::fabs(req->ext[2])) > 1e-6f;
        if (gkind == "socket") {
            std::string pfx = "tag[" + iid + "]";
            char *cur_parent = df_cst_get_value(cdoc, (pfx + ".parent").c_str());
            if (!cur_parent || !cur_parent[0]) {
                df_cst_set_value(cdoc, (pfx + ".parent").c_str(), "\"origin\"", diags);
            }
            free(cur_parent);
            ok = df_cst_set_value(cdoc, (pfx + ".offset").c_str(), pvec.c_str(), diags) != 0;
            if (ok && has_ext) {
                ok = df_cst_set_value(cdoc, (pfx + ".angles").c_str(), evec.c_str(), diags) != 0;
            }
        } else if (gkind == "wound_sphere") {
            std::string pfx = "edit.woundSpheres." + iid;
            ok = df_cst_set_value(cdoc, (pfx + ".origin").c_str(), pvec.c_str(), diags) &&
                 df_cst_set_value(cdoc, (pfx + ".radius").c_str(), fmt_num(req->radius).c_str(), diags);
        } else if (gkind == "editor_bounds") {
            ok = df_cst_set_value(cdoc, "edit.editorBounds.mins", pvec.c_str(), diags) &&
                 df_cst_set_value(cdoc, "edit.editorBounds.maxs", evec.c_str(), diags);
        } else if (gkind == "weapon_sight") {
            std::string pfx = "edit.sight." + iid;
            ok = df_cst_set_value(cdoc, (pfx + ".offset").c_str(), pvec.c_str(), diags) &&
                 df_cst_set_value(cdoc, (pfx + ".angles").c_str(), evec.c_str(), diags);
        } else if (gkind == "room_anchor") {
            std::string pfx = "edit.anchors." + iid;
            ok = df_cst_set_value(cdoc, (pfx + ".origin").c_str(), pvec.c_str(), diags) &&
                 df_cst_set_value(cdoc, (pfx + ".angles").c_str(), evec.c_str(), diags);
        }
    }

    size_t ser_len = 0;
    char *ser = ok ? df_cst_serialize(cdoc, &ser_len) : nullptr;
    df_cst_free(cdoc);
    if (!ok || !ser) {
        free(ser);
        return 0;
    }

    /* If a ledger baseline exists, merge via 3-way CST so concurrent cook/author edits stay intact */
    std::string final_text(ser, ser_len);
    free(ser);

    if (!df_studio_ensure_layout(mod_dir.c_str(), diags)) return 0;
    df_cli_ensure_parent_dir(full.c_str());
    if (!df_undo_record_write(mod_dir.c_str(), to_backslash(rel).c_str(),
                              (const unsigned char *)final_text.data(), final_text.size(),
                              "vscript-gizmo", diags)) {
        return 0;
    }

    size_t undo_cnt = 0;
    df_undo_count(mod_dir.c_str(), &undo_cnt);
    if (out_rep) {
        out_rep->ok = 1;
        copy_cstr(out_rep->patched_rel_path, sizeof(out_rep->patched_rel_path), rel);
        copy_cstr(out_rep->gizmo_kind, sizeof(out_rep->gizmo_kind), gkind);
        copy_cstr(out_rep->item_id, sizeof(out_rep->item_id), iid);
        memcpy(out_rep->pos, req->pos, sizeof(out_rep->pos));
        memcpy(out_rep->ext, req->ext, sizeof(out_rep->ext));
        out_rep->radius = req->radius;
        out_rep->undo_tx_id = (uint64_t)(undo_cnt > 0 ? undo_cnt : 1);
    }
    return 1;
}

extern "C" char *df_vscript_list_gizmos_json(df_core_ctx_t *core_opt,
                                             const char *mod_dir,
                                             const char *active_rel_path_opt,
                                             df_diag_list_t *diags)
{
    (void)core_opt;
    std::vector<GizmoEntry> items;
    if (!mod_dir || !mod_dir[0] || !dir_exists(mod_dir)) {
        diag(diags, DF_SEV_ERROR, "VS_GIZMO_BAD_MOD_DIR", mod_dir ? mod_dir : "", 0,
             "df_vscript_list_gizmos_json requires an existing mod_dir.");
        char *err = (char *)malloc(64);
        if (err) strcpy_s(err, 64, "{\"ok\":false,\"gizmos\":[]}");
        return err;
    }

    if (active_rel_path_opt && active_rel_path_opt[0]) {
        std::string rel = to_forward(trim(active_rel_path_opt));
        if (is_safe_mod_rel(rel)) collect_gizmos_from_file(mod_dir, rel, items);
    } else {
        std::vector<std::string> rels;
        walk_mod_gizmo_files(mod_dir, "", rels);
        std::sort(rels.begin(), rels.end());
        for (const auto &r : rels) collect_gizmos_from_file(mod_dir, r, items);
    }

    std::string o = "{\"ok\":true,\"count\":" + std::to_string(items.size()) + ",\"gizmos\":[";
    for (size_t i = 0; i < items.size(); i++) {
        const auto &g = items[i];
        if (i) o += ",";
        std::string p = fmt_vec3_json(g.pos);
        std::string e = fmt_vec3_json(g.ext);
        o += "{\"gizmo_kind\":" + json_str(g.kind) +
             ",\"gizmoKind\":" + json_str(g.kind) +
             ",\"item_id\":" + json_str(g.id) +
             ",\"itemId\":" + json_str(g.id) +
             ",\"target_rel_path\":" + json_str(g.target_rel) +
             ",\"targetRelPath\":" + json_str(g.target_rel) +
             ",\"pos\":" + p +
             ",\"ext\":" + e +
             ",\"radius\":" + fmt_num(g.radius);
        if (g.kind == "editor_bounds") {
            o += ",\"mins\":" + p + ",\"maxs\":" + e;
        }
        o += "}";
    }
    o += "]}";

    char *out = (char *)malloc(o.size() + 1);
    if (out) memcpy(out, o.c_str(), o.size() + 1);
    return out;
}
