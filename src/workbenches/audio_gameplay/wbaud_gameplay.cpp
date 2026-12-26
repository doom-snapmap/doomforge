/* wbaud_gameplay.cpp -- Stock 263-Decl Minimal CST Override Diff Editor,
 * Friendly AI Companion & Multi-Actor Co-op Scene Choreographer, and
 * Self-Contained Base64 .dfkit.json Prefab-Mod Kit Exporter/Importer.
 */
#define _CRT_SECURE_NO_WARNINGS
#define NOMINMAX
#define WIN32_LEAN_AND_MEAN
#include <windows.h>

#include "wbaud_internal.h"

#include <algorithm>
#include <cctype>
#include <cmath>
#include <cstdio>
#include <cstdlib>
#include <cstring>

namespace wbaud {

namespace {

struct StockPreset {
    const char *id;
    const char *label;
    const char *decl_type;
    const char *stock_name;
    const char *target_rel;
    const char *base_text;
};

static const StockPreset kStockPresets[] = {
    {
        "imp_ai",
        "AI Demon: Imp (entityDef)",
        "entityDef",
        "snapmaps/props/new/barrel01",
        "entities/custom_imp.decl",
        "{\n"
        "\tedit = {\n"
        "\t\thealth = 150;\n"
        "\t\tmass = 120;\n"
        "\t\twalkSpeed = 240;\n"
        "\t\tfov = 110;\n"
        "\t\tisSolid = true;\n"
        "\t\tallowFriendlyFireDamage = false;\n"
        "\t}\n"
        "}\n"
    },
    {
        "combat_shotgun",
        "Weapon: Combat Shotgun (weapon)",
        "weapon",
        "weapon/player/shotgun",
        "weapons/custom_shotgun.decl",
        "{\n"
        "\tedit = {\n"
        "\t\tclipSize = 8;\n"
        "\t\tfireRate = 75;\n"
        "\t\treloadTimeMS = 1400;\n"
        "\t\tspreadAngle = 4.5;\n"
        "\t\tdamageScale = 1.0;\n"
        "\t}\n"
        "}\n"
    },
    {
        "plasma_proj",
        "Projectile: Plasma Bolt (projectile)",
        "projectile",
        "projectile/player/plasma_rifle",
        "decls/projectile/custom_plasma.decl",
        "{\n"
        "\tedit = {\n"
        "\t\tspeed = 2400;\n"
        "\t\tgravity = 0.0;\n"
        "\t\tlifetimeMS = 4000;\n"
        "\t\tsplashRadius = 64;\n"
        "\t}\n"
        "}\n"
    },
    {
        "explosive_barrel",
        "Prop: Explosive Barrel (entityDef)",
        "entityDef",
        "snapmaps/props/new/barrel01",
        "entities/custom_barrel.decl",
        "{\n"
        "\tedit = {\n"
        "\t\thealth = 45;\n"
        "\t\tisSolid = true;\n"
        "\t\trenderModelInfo = {\n"
        "\t\t\tscale = {\n"
        "\t\t\t\tx = 1.0;\n"
        "\t\t\t\ty = 1.0;\n"
        "\t\t\t\tz = 1.0;\n"
        "\t\t\t}\n"
        "\t\t}\n"
        "\t}\n"
        "}\n"
    }
};

static std::string trim_ws(const std::string &s)
{
    size_t a = 0;
    while (a < s.size() && std::isspace((unsigned char)s[a])) a++;
    size_t b = s.size();
    while (b > a && std::isspace((unsigned char)s[b - 1])) b--;
    return s.substr(a, b - a);
}

static std::string canon_decl_val(const char *val)
{
    if (!val) return "";
    std::string s = trim_ws(val);
    if (s.size() >= 2 && s.front() == '"' && s.back() == '"') {
        s = s.substr(1, s.size() - 2);
    }
    /* Collapse internal whitespace runs and normalize numeric formatting (e.g. 240 vs 240.0) */
    char *endp = nullptr;
    double num = std::strtod(s.c_str(), &endp);
    if (!s.empty() && endp && *endp == '\0' && std::isfinite(num)) {
        char nbuf[48];
        std::snprintf(nbuf, sizeof(nbuf), "%.6g", num);
        return std::string(nbuf);
    }
    std::string out;
    bool in_sp = false;
    for (unsigned char c : s) {
        if (std::isspace(c)) {
            if (!in_sp) { out.push_back(' '); in_sp = true; }
        } else {
            out.push_back((char)c);
            in_sp = false;
        }
    }
    return out;
}

/* Comment-aware idTech 6 .decl key-path scanner: collects all dotted leaf key-paths
 * and post-order block key-paths so df_cst_doc_t can prune unchanged keys cleanly.
 */
struct DeclTok {
    enum Kind { Eof = 0, Word, Str, LBrace, RBrace, Eq, Semi, Group } kind = Eof;
    std::string text;
};

struct DeclKeyScanner {
    const char *s = nullptr;
    size_t len = 0;
    size_t pos = 0;

    void skip_trivia()
    {
        while (pos < len) {
            unsigned char c = (unsigned char)s[pos];
            if (std::isspace(c)) { pos++; continue; }
            if (c == '/' && pos + 1 < len && s[pos + 1] == '/') {
                pos += 2;
                while (pos < len && s[pos] != '\n') pos++;
                continue;
            }
            if (c == '/' && pos + 1 < len && s[pos + 1] == '*') {
                pos += 2;
                while (pos + 1 < len && !(s[pos] == '*' && s[pos + 1] == '/')) pos++;
                if (pos + 1 < len) pos += 2;
                else pos = len;
                continue;
            }
            break;
        }
    }

    DeclTok next()
    {
        skip_trivia();
        DeclTok t;
        if (pos >= len) return t;
        char c = s[pos];
        if (c == '{') { t.kind = DeclTok::LBrace; t.text = "{"; pos++; return t; }
        if (c == '}') { t.kind = DeclTok::RBrace; t.text = "}"; pos++; return t; }
        if (c == '=') { t.kind = DeclTok::Eq;     t.text = "="; pos++; return t; }
        if (c == ';') { t.kind = DeclTok::Semi;   t.text = ";"; pos++; return t; }
        if (c == '"') {
            t.kind = DeclTok::Str;
            pos++;
            while (pos < len) {
                char ch = s[pos++];
                if (ch == '\\' && pos < len) { t.text.push_back(s[pos++]); continue; }
                if (ch == '"') break;
                t.text.push_back(ch);
            }
            return t;
        }
        if (c == '(') {
            t.kind = DeclTok::Group;
            int depth = 0;
            bool in_q = false;
            size_t st = pos;
            while (pos < len) {
                char ch = s[pos++];
                if (in_q) {
                    if (ch == '\\' && pos < len) pos++;
                    else if (ch == '"') in_q = false;
                    continue;
                }
                if (ch == '"') in_q = true;
                else if (ch == '(') depth++;
                else if (ch == ')') { depth--; if (depth <= 0) break; }
            }
            t.text.assign(s + st, pos - st);
            return t;
        }
        t.kind = DeclTok::Word;
        size_t st = pos;
        while (pos < len) {
            unsigned char ch = (unsigned char)s[pos];
            if (std::isspace(ch) || ch == '{' || ch == '}' || ch == '=' || ch == ';' || ch == '"') break;
            if (ch == '/' && pos + 1 < len && (s[pos + 1] == '/' || s[pos + 1] == '*')) break;
            pos++;
        }
        t.text.assign(s + st, pos - st);
        return t;
    }
};

static void scan_decl_block_rec(DeclKeyScanner &sc, const std::string &prefix,
                                bool stop_on_rbrace,
                                std::vector<std::string> &out_leaves,
                                std::vector<std::string> &out_blocks_post)
{
    for (;;) {
        DeclTok k = sc.next();
        if (k.kind == DeclTok::Eof) return;
        if (k.kind == DeclTok::RBrace) {
            if (stop_on_rbrace) return;
            continue;
        }
        if (k.kind == DeclTok::Semi) continue;
        if (k.kind == DeclTok::LBrace && prefix.empty() && !stop_on_rbrace) {
            /* Outer root '{ ... }' wrapper */
            scan_decl_block_rec(sc, "", true, out_leaves, out_blocks_post);
            continue;
        }
        if (k.kind != DeclTok::Word && k.kind != DeclTok::Str) continue;

        std::string seg = k.text;
        size_t saved = sc.pos;
        DeclTok t2 = sc.next();

        if (t2.kind == DeclTok::Eq) {
            size_t saved_val = sc.pos;
            DeclTok t3 = sc.next();
            if (t3.kind == DeclTok::Word && t3.text == "!") {
                t3 = sc.next();
            }
            if (t3.kind == DeclTok::LBrace) {
                std::string child_p = prefix.empty() ? seg : (prefix + "." + seg);
                scan_decl_block_rec(sc, child_p, true, out_leaves, out_blocks_post);
                out_blocks_post.push_back(child_p);
                size_t sp = sc.pos;
                if (sc.next().kind != DeclTok::Semi) sc.pos = sp;
            } else {
                /* Scalar value up to ';' or newline/'}' */
                sc.pos = saved_val;
                for (;;) {
                    size_t before = sc.pos;
                    DeclTok vt = sc.next();
                    if (vt.kind == DeclTok::Eof || vt.kind == DeclTok::Semi) break;
                    if (vt.kind == DeclTok::RBrace) { sc.pos = before; break; }
                }
                std::string leaf_p = prefix.empty() ? seg : (prefix + "." + seg);
                out_leaves.push_back(leaf_p);
            }
        } else if (t2.kind == DeclTok::LBrace) {
            std::string child_p = prefix.empty() ? seg : (prefix + "." + seg);
            scan_decl_block_rec(sc, child_p, true, out_leaves, out_blocks_post);
            out_blocks_post.push_back(child_p);
        } else if (t2.kind == DeclTok::Str || t2.kind == DeclTok::Word || t2.kind == DeclTok::Group) {
            size_t after_t2 = sc.pos;
            DeclTok t3 = sc.next();
            if (t3.kind == DeclTok::LBrace) {
                /* Named block: e.g. tag "fx_muzzle" { ... } */
                std::string named_seg = seg + "." + t2.text;
                std::string child_p = prefix.empty() ? named_seg : (prefix + "." + named_seg);
                scan_decl_block_rec(sc, child_p, true, out_leaves, out_blocks_post);
                out_blocks_post.push_back(child_p);
            } else {
                /* Space-assigned scalar: e.g. inherit "ai/imp" */
                sc.pos = after_t2;
                size_t sp = sc.pos;
                if (sc.next().kind != DeclTok::Semi) sc.pos = sp;
                std::string leaf_p = prefix.empty() ? seg : (prefix + "." + seg);
                out_leaves.push_back(leaf_p);
            }
        } else {
            sc.pos = saved;
        }
    }
}

static void collect_decl_paths(const std::string &decl_text,
                               std::vector<std::string> &out_leaves,
                               std::vector<std::string> &out_blocks_post)
{
    out_leaves.clear();
    out_blocks_post.clear();
    DeclKeyScanner sc;
    sc.s = decl_text.c_str();
    sc.len = decl_text.size();
    sc.pos = 0;
    scan_decl_block_rec(sc, "", false, out_leaves, out_blocks_post);
}

struct ChangedKeyEntry {
    std::string key_path;
    std::string base_val;
    std::string new_val;
};

static bool load_base_stock_decl_text(df_core_ctx_t *core,
                                      const JVal &params,
                                      std::string &out_base_text,
                                      std::string &out_stock_name,
                                      df_diag_list_t *diags)
{
    out_base_text = params.str("base_decl_text", "");
    out_stock_name = params.str("stock_decl_name", params.str("inherit_parent", "").c_str());

    std::string preset_id = params.str("preset_id", "");
    if (!preset_id.empty()) {
        for (const auto &pr : kStockPresets) {
            if (iequals_ascii(pr.id, preset_id.c_str())) {
                if (out_base_text.empty()) out_base_text = pr.base_text;
                if (out_stock_name.empty()) out_stock_name = pr.stock_name;
                break;
            }
        }
    }

    if (out_base_text.empty()) {
        std::string res_path = norm_rel_fwd(params.str("stock_resource_path", ""));
        std::string dtype = to_lower_ascii(params.str("decl_type", ""));
        std::string dname = to_lower_ascii(params.str("decl_name", out_stock_name.c_str()));
        if (res_path.empty() && !dtype.empty() && !dname.empty()) {
            res_path = "generated/decls/" + dtype + "/" + dname + ".decl";
        }
        if (!res_path.empty() && core && core->has_doom_install) {
            unsigned char *raw = nullptr;
            size_t rlen = 0;
            if (df_core_stock_read(core, res_path.c_str(), &raw, &rlen) && raw) {
                out_base_text.assign((const char *)raw, rlen);
                std::free(raw);
            }
        }
        if (out_stock_name.empty() && !dname.empty()) out_stock_name = dname;
    }

    if (out_base_text.empty()) {
        df_diag_add(diags, 2, DF_SEV_ERROR, "WB_GAMEPLAY_MISSING_BASE_DECL", "", 0,
                    "Provide 'base_decl_text', a valid 'preset_id', or 'stock_resource_path' with an active DOOM 2016 install.");
        return false;
    }
    return true;
}

static bool compute_minimal_cst_override(const std::string &base_text,
                                         const std::string &edited_text,
                                         const std::string &inherit_parent,
                                         bool include_inherit,
                                         std::string &out_minimal_text,
                                         std::vector<ChangedKeyEntry> &out_changed,
                                         int &out_unchanged_count,
                                         df_diag_list_t *diags)
{
    out_minimal_text.clear();
    out_changed.clear();
    out_unchanged_count = 0;

    df_cst_doc_t *base_doc = nullptr;
    df_cst_doc_t *edit_doc = nullptr;
    if (!df_cst_parse_as(base_text.c_str(), DF_CST_FMT_DECL, &base_doc, diags)) {
        return false;
    }
    if (!df_cst_parse_as(edited_text.c_str(), DF_CST_FMT_DECL, &edit_doc, diags)) {
        df_cst_free(base_doc);
        return false;
    }

    std::vector<std::string> edit_leaves;
    std::vector<std::string> edit_blocks_post;
    collect_decl_paths(edited_text, edit_leaves, edit_blocks_post);

    std::vector<std::string> kept_leaves;
    for (const auto &kp : edit_leaves) {
        if (iequals_ascii(kp.c_str(), "inherit") || iequals_ascii(kp.c_str(), "init.inherit")) {
            kept_leaves.push_back(kp);
            continue;
        }
        char *ev_raw = df_cst_get_value(edit_doc, kp.c_str());
        if (!ev_raw) ev_raw = df_cst_get_raw_value(edit_doc, kp.c_str());
        char *bv_raw = df_cst_get_value(base_doc, kp.c_str());
        if (!bv_raw) bv_raw = df_cst_get_raw_value(base_doc, kp.c_str());

        std::string ev_c = canon_decl_val(ev_raw);
        std::string bv_c = canon_decl_val(bv_raw);
        bool same = (bv_raw != nullptr && ev_raw != nullptr && ev_c == bv_c);

        if (same) {
            df_cst_delete_key(edit_doc, kp.c_str());
            out_unchanged_count++;
        } else {
            ChangedKeyEntry ce;
            ce.key_path = kp;
            ce.base_val = bv_raw ? trim_ws(bv_raw) : "";
            ce.new_val = ev_raw ? trim_ws(ev_raw) : "";
            out_changed.push_back(std::move(ce));
            kept_leaves.push_back(kp);
        }

        if (ev_raw) std::free(ev_raw);
        if (bv_raw) std::free(bv_raw);
    }

    /* Prune intermediate blocks whose descendants were all unchanged */
    for (const auto &bp : edit_blocks_post) {
        std::string pref = bp + ".";
        bool has_kept_child = false;
        for (const auto &kl : kept_leaves) {
            if (kl == bp || (kl.size() > pref.size() && kl.compare(0, pref.size(), pref) == 0)) {
                has_kept_child = true;
                break;
            }
        }
        if (!has_kept_child) {
            df_cst_delete_key(edit_doc, bp.c_str());
        }
    }

    if (include_inherit && !inherit_parent.empty()) {
        char *existing_inh = df_cst_get_value(edit_doc, "inherit");
        if (!existing_inh) {
            /* Prepend inherit cleanly or set via CST */
            std::string qinh = "\"" + inherit_parent + "\"";
            df_cst_set_value(edit_doc, "inherit", qinh.c_str(), diags);
        } else {
            std::free(existing_inh);
        }
    } else if (!include_inherit) {
        df_cst_delete_key(edit_doc, "inherit");
    }

    size_t ser_len = 0;
    char *ser = df_cst_serialize(edit_doc, &ser_len);
    df_cst_free(base_doc);
    df_cst_free(edit_doc);
    if (!ser) return false;

    out_minimal_text.assign(ser, ser_len);
    std::free(ser);

    /* Ensure `inherit = "<parent>";` sits at the top of the root block when newly injected */
    if (include_inherit && !inherit_parent.empty()) {
        /* Re-order inherit before edit = { if df_cst_set_value appended it after edit */
        size_t pos_edit = out_minimal_text.find("edit");
        size_t pos_inh = out_minimal_text.find("inherit");
        if (pos_edit != std::string::npos && pos_inh != std::string::npos && pos_inh > pos_edit) {
            df_cst_doc_t *tmp_doc = nullptr;
            if (df_cst_parse_as(out_minimal_text.c_str(), DF_CST_FMT_DECL, &tmp_doc, nullptr)) {
                df_cst_delete_key(tmp_doc, "inherit");
                size_t clen = 0;
                char *clean = df_cst_serialize(tmp_doc, &clen);
                df_cst_free(tmp_doc);
                if (clean) {
                    std::string body(clean, clen);
                    std::free(clean);
                    size_t brace = body.find('{');
                    if (brace != std::string::npos) {
                        std::string ins = "\n\tinherit = \"" + inherit_parent + "\";";
                        body.insert(brace + 1, ins);
                        out_minimal_text = std::move(body);
                    }
                }
            }
        }
    }
    return true;
}

static std::string resolve_valid_companion_base(df_core_ctx_t *core, const std::string &requested)
{
    std::vector<std::string> cands;
    if (!requested.empty()) cands.push_back(to_lower_ascii(requested));
    cands.push_back("snapmaps/ai/imp");
    cands.push_back("snapmaps/ai/soldier_blaster");
    cands.push_back("ai/fodder/imp");
    cands.push_back("snapmaps/props/new/barrel01");
    cands.push_back("prop/static");

    if (core && core->has_doom_install) {
        for (const auto &c : cands) {
            std::string req = "generated/decls/entitydef/" + c + ".decl";
            if (df_core_stock_exists(core, req.c_str())) return c;
        }
    }
    return !requested.empty() ? to_lower_ascii(requested) : std::string("snapmaps/props/new/barrel01");
}

static bool is_text_mod_file(const std::string &rel)
{
    return ends_with_ci(rel, ".decl") ||
           ends_with_ci(rel, ".lua") ||
           ends_with_ci(rel, ".json") ||
           ends_with_ci(rel, ".txt") ||
           ends_with_ci(rel, ".cfg");
}

static std::string rebind_salt_in_text(const std::string &text,
                                       const std::string &old_salt,
                                       const std::string &new_salt)
{
    if (old_salt.empty() || new_salt.empty() || iequals_ascii(old_salt.c_str(), new_salt.c_str())) {
        return text;
    }
    std::string lo_old = to_lower_ascii(old_salt);
    std::string up_old = lo_old;
    for (char &c : up_old) c = (char)std::toupper((unsigned char)c);
    std::string lo_new = to_lower_ascii(new_salt);

    std::string s = text;
    s = replace_all_str(s, "mods/" + lo_old + "/", "mods/" + lo_new + "/");
    s = replace_all_str(s, "mods/" + up_old + "/", "mods/" + lo_new + "/");
    s = replace_all_str(s, lo_old + "_", lo_new + "_");
    s = replace_all_str(s, "\"" + lo_old + "\"", "\"" + lo_new + "\"");
    s = replace_all_str(s, lo_old, lo_new);
    return s;
}

} /* namespace */

/* -------------------------------------------------------------------------
 * Action 1: gameplay / diff_stock_decl
 * ------------------------------------------------------------------------- */

int action_gameplay_diff_stock_decl(df_core_ctx_t *core, const char *mod_dir,
                                    const JVal &params, char **out_json, df_diag_list_t *diags)
{
    (void)mod_dir;
    std::string base_text, stock_name;
    if (!load_base_stock_decl_text(core, params, base_text, stock_name, diags)) {
        return 0;
    }
    std::string edited_text = params.str("edited_decl_text", "");
    if (edited_text.empty()) edited_text = base_text;

    bool include_inh = params.boolean("include_inherit", !stock_name.empty());
    std::string minimal_text;
    std::vector<ChangedKeyEntry> changed;
    int unchanged_count = 0;
    if (!compute_minimal_cst_override(base_text, edited_text, stock_name, include_inh,
                                      minimal_text, changed, unchanged_count, diags)) {
        return 0;
    }

    JOut j;
    j.begin_obj();
    j.kv_bool("ok", true);
    j.kv_str("stock_decl_name", stock_name);
    j.kv_int("changed_count", (int64_t)changed.size());
    j.kv_int("unchanged_count", unchanged_count);
    j.kv_str("minimal_decl_text", minimal_text);
    j.key("changed_keys");
    j.begin_arr();
    for (const auto &ce : changed) {
        j.begin_obj();
        j.kv_str("key_path", ce.key_path);
        j.kv_str("base_value", ce.base_val);
        j.kv_str("new_value", ce.new_val);
        j.end_obj();
    }
    j.end_arr();
    j.end_obj();
    *out_json = j.detach_cstr();
    return *out_json != nullptr ? 1 : 0;
}

/* -------------------------------------------------------------------------
 * Action 2: gameplay / save_decl_override
 * ------------------------------------------------------------------------- */

int action_gameplay_save_decl_override(df_core_ctx_t *core, df_coedit_bus_t *bus, const char *mod_dir,
                                       const JVal &params, char **out_json, df_diag_list_t *diags)
{
    std::string salt;
    if (!ensure_mod_workspace_and_salt(mod_dir, salt, diags)) return 0;

    std::string target_rel = norm_rel_fwd(params.str("target_rel_path", params.str("out_rel_path", "").c_str()));
    if (target_rel.empty()) {
        std::string nm = sanitize_ident(params.str("name", "custom_override"), "custom_override");
        target_rel = "entities/" + nm + ".decl";
    }
    if (!ends_with_ci(target_rel, ".decl")) target_rel += ".decl";

    std::string base_text, stock_name;
    if (!load_base_stock_decl_text(core, params, base_text, stock_name, diags)) {
        return 0;
    }
    std::string edited_text = params.str("edited_decl_text", "");
    if (edited_text.empty()) {
        df_diag_add(diags, 2, DF_SEV_ERROR, "WB_GAMEPLAY_MISSING_EDITED_DECL", target_rel.c_str(), 0,
                    "save_decl_override requires 'edited_decl_text'.");
        return 0;
    }

    bool include_inh = params.boolean("include_inherit", !stock_name.empty());
    std::string minimal_text;
    std::vector<ChangedKeyEntry> changed;
    int unchanged_count = 0;
    if (!compute_minimal_cst_override(base_text, edited_text, stock_name, include_inh,
                                      minimal_text, changed, unchanged_count, diags)) {
        return 0;
    }

    int conflicts = 0;
    if (!write_cooked_cst_tx(bus, mod_dir, target_rel, minimal_text,
                             "wb_gameplay:save_decl_override", &conflicts, diags)) {
        return 0;
    }

    std::string disk_text;
    read_file_text_win(join_path_win(mod_dir, target_rel), disk_text);

    JOut j;
    j.begin_obj();
    j.kv_bool("ok", true);
    j.kv_str("target_rel_path", target_rel);
    j.kv_str("stock_decl_name", stock_name);
    j.kv_int("changed_count", (int64_t)changed.size());
    j.kv_int("unchanged_count", unchanged_count);
    j.kv_int("merge_conflicts", conflicts);
    j.kv_str("minimal_decl_text", minimal_text);
    j.kv_str("saved_decl_text", disk_text);
    j.key("changed_keys");
    j.begin_arr();
    for (const auto &ce : changed) j.val_str(ce.key_path);
    j.end_arr();
    j.end_obj();
    *out_json = j.detach_cstr();
    return *out_json != nullptr ? 1 : 0;
}

/* -------------------------------------------------------------------------
 * Action 3: gameplay / cook_companion_scene
 * ------------------------------------------------------------------------- */

int action_gameplay_cook_companion_scene(df_core_ctx_t *core, df_coedit_bus_t *bus, const char *mod_dir,
                                         const JVal &params, char **out_json, df_diag_list_t *diags)
{
    std::string salt;
    if (!ensure_mod_workspace_and_salt(mod_dir, salt, diags)) return 0;

    std::string scene_name = sanitize_ident(params.str("name", params.str("scene_name", "squad_intro").c_str()), "squad_intro");
    std::string comp_name = sanitize_ident(params.str("companion_name", scene_name + "_ally"), "ally_guard");
    std::string base_parent = resolve_valid_companion_base(core, params.str("base_archetype", ""));

    int comp_hp = std::max(50, params.integer("health", 850));
    double follow_dist = std::clamp(params.num("follow_distance", 180.0), 48.0, 2000.0);
    double leash_dist = std::clamp(params.num("leash_distance", 950.0), follow_dist + 64.0, 8000.0);
    bool combat_assist = params.boolean("combat_assist", true);

    struct SceneBeat {
        std::string actor;
        std::string anim;
        std::string vo_event;
        std::string subtitle;
        double duration_s = 1.0;
        double wx = 380.0, wy = 64.0, wz = 0.0;
    };

    std::vector<SceneBeat> beats;
    const JVal *beats_arr = params.find("beats");
    if (beats_arr && beats_arr->is_arr() && !beats_arr->arr.empty()) {
        for (const auto &b : beats_arr->arr) {
            if (!b.is_obj()) continue;
            SceneBeat sb;
            sb.actor = sanitize_ident(b.str("actor", comp_name.c_str()), comp_name.c_str());
            sb.anim = sanitize_ident(b.str("anim", "idle"), "idle");
            sb.vo_event = b.str("vo_event", "");
            sb.subtitle = b.str("subtitle", "");
            sb.duration_s = std::clamp(b.num("duration_s", 0.75), 0.1, 30.0);
            sb.wx = b.num("x", 380.0);
            sb.wy = b.num("y", 64.0);
            sb.wz = b.num("z", 0.0);
            beats.push_back(std::move(sb));
        }
    }
    if (beats.empty()) {
        beats = {
            { comp_name, "idle", "", "Companion linked to squad leader.", 0.60, 410.0, 80.0, 0.0 },
            { comp_name, "talk", "", "Perimeter clear -- advancing to mark.", 0.80, 480.0, 120.0, 0.0 },
            { comp_name, "ready", "", "Holding overwatch formation.", 0.60, 520.0, 60.0, 0.0 }
        };
    }

    /* 1. Emit Rule-46 friendly AI Companion entityDef: entities/<comp_name>.decl */
    std::string comp_decl_rel = "entities/" + comp_name + ".decl";
    char decl_buf[1024];
    std::snprintf(decl_buf, sizeof(decl_buf),
                  "// Doomforge Friendly AI Companion (%s)\n"
                  "{\n"
                  "\tinherit = \"%s\";\n"
                  "\tedit = {\n"
                  "\t\thealth = %d;\n"
                  "\t\tteam = \"GAME_TEAM_ONE\";\n"
                  "\t\tallowFriendlyFireDamage = false;\n"
                  "\t}\n"
                  "}\n",
                  comp_name.c_str(), base_parent.c_str(), comp_hp);
    if (!write_cooked_cst_tx(bus, mod_dir, comp_decl_rel, decl_buf,
                             "wb_gameplay:cook_companion_scene", nullptr, diags)) {
        return 0;
    }

    /* 2. Emit Host-authoritative 2-peer co-op companion & multi-actor choreography Lua */
    std::string lib_mod = scene_name + "_scene";
    std::string lib_rel = "scripts/lib/" + lib_mod + ".lua";
    std::string beat_var = scene_name + "_scene_beat";
    std::string cue_chan = scene_name + "_cue";

    std::string lua;
    lua.reserve(3600);
    lua += "-- Doomforge Friendly AI Companion & Multi-Actor Scene Choreographer (" + scene_name + ")\n";
    lua += "-- Host owns companion spawning, AI navigation, combat targeting, and beat progression.\n";
    lua += "-- Client receives replicated beat cues cleanly without any client authority faults.\n";
    lua += "local M = {}\n\n";
    lua += "M.config = {\n";
    lua += "  companion_def = \"" + comp_name + "\",\n";
    {
        char cbuf[256];
        std::snprintf(cbuf, sizeof(cbuf),
                      "  follow_dist = %.1f,\n  leash_dist = %.1f,\n  combat_assist = %s,\n",
                      follow_dist, leash_dist, combat_assist ? "true" : "false");
        lua += cbuf;
    }
    lua += "  beat_var = \"" + beat_var + "\",\n";
    lua += "  cue_channel = \"" + cue_chan + "\",\n";
    lua += "}\n\n";

    lua += "M.beats = {\n";
    for (const auto &b : beats) {
        char bbuf[512];
        std::snprintf(bbuf, sizeof(bbuf),
                      "  { actor = \"%s\", anim = \"%s\", vo_event = \"%s\", subtitle = \"%s\", duration_s = %.2f, pos = { x = %.1f, y = %.1f, z = %.1f } },\n",
                      b.actor.c_str(), b.anim.c_str(),
                      json_escape(b.vo_event).c_str(),
                      json_escape(b.subtitle).c_str(),
                      b.duration_s, b.wx, b.wy, b.wz);
        lua += bbuf;
    }
    lua += "}\n\n";

    lua +=
        "M.actors = {}\n"
        "M.companion = nil\n"
        "M.active_beat = 0\n"
        "M.beat_end_t = 0.0\n"
        "M.last_ai_t = -10.0\n"
        "M.local_presented_beat = 0\n\n"
        "function M.present_beat_local(beat_idx, anim_name, vo_ev, subtitle)\n"
        "  if type(beat_idx) ~= 'number' or beat_idx <= 0 or beat_idx == M.local_presented_beat then\n"
        "    return\n"
        "  end\n"
        "  M.local_presented_beat = beat_idx\n"
        "  if type(vo_ev) == 'string' and #vo_ev > 0 then\n"
        "    audio.post_event(vo_ev)\n"
        "  end\n"
        "  if type(subtitle) == 'string' and #subtitle > 0 then\n"
        "    ui.notify(subtitle)\n"
        "  end\n"
        "  if M.companion and M.companion:exists() and type(anim_name) == 'string' and #anim_name > 0 then\n"
        "    M.companion:force_animation(anim_name)\n"
        "  end\n"
        "end\n\n"
        "function M.ensure_companion_host()\n"
        "  if not net.is_host() then return nil end\n"
        "  if M.companion and M.companion:alive() then return M.companion end\n"
        "  local players = player.all()\n"
        "  local anchor = (#players > 0) and players[1]:position() or Vec3(350, 64, 0)\n"
        "  local spawn_pos = Vec3(anchor.x + 64.0, anchor.y + 64.0, anchor.z)\n"
        "  M.companion = entity.spawn(M.config.companion_def, spawn_pos)\n"
        "  M.actors[M.config.companion_def] = M.companion\n"
        "  return M.companion\n"
        "end\n\n"
        "function M.advance_beat_host(next_idx)\n"
        "  if not net.is_host() then return end\n"
        "  local b = M.beats[next_idx]\n"
        "  if not b then\n"
        "    M.active_beat = #M.beats + 1\n"
        "    return\n"
        "  end\n"
        "  M.active_beat = next_idx\n"
        "  M.beat_end_t = game.real_time() + (b.duration_s or 0.75)\n"
        "  local act = M.actors[b.actor] or M.ensure_companion_host()\n"
        "  if act and act:alive() and b.pos then\n"
        "    act:move_to(Vec3(b.pos.x, b.pos.y, b.pos.z))\n"
        "  end\n"
        "  net.set_var(M.config.beat_var, next_idx)\n"
        "  net.send_reliable('all', M.config.cue_channel, next_idx, b.anim or 'idle', b.vo_event or '', b.subtitle or '')\n"
        "  M.present_beat_local(next_idx, b.anim, b.vo_event, b.subtitle)\n"
        "end\n\n"
        "function M.step_companion_host()\n"
        "  if not net.is_host() then return end\n"
        "  local t = game.real_time()\n"
        "  if (t - M.last_ai_t) < 0.25 then return end\n"
        "  M.last_ai_t = t\n"
        "  local ally = M.ensure_companion_host()\n"
        "  if not ally or not ally:alive() then return end\n"
        "  local players = player.all()\n"
        "  if #players == 0 then return end\n"
        "  local leader = players[1]\n"
        "  local lpos = leader:position()\n"
        "  local apos = ally:position()\n"
        "  local dist = apos:distance(lpos)\n"
        "  if dist > M.config.leash_dist then\n"
        "    ally:set_position(Vec3(lpos.x + 72.0, lpos.y + 72.0, lpos.z))\n"
        "  elseif dist > M.config.follow_dist then\n"
        "    ally:move_to(Vec3(lpos.x + 64.0, lpos.y + 48.0, lpos.z))\n"
        "  end\n"
        "  if M.config.combat_assist then\n"
        "    local best_enemy = nil\n"
        "    local best_d = 1400.0\n"
        "    for _, e in ipairs(entity.all()) do\n"
        "      if e ~= ally and e:alive() and not e:is_player() and e:class() == 'idAI2' then\n"
        "        local d = apos:distance(e:position())\n"
        "        if d < best_d then best_d = d; best_enemy = e end\n"
        "      end\n"
        "    end\n"
        "    if best_enemy then ally:set_enemy(best_enemy) end\n"
        "  end\n"
        "end\n\n"
        "function M.bind()\n"
        "  net.on(M.config.cue_channel, function(_peer, beat_idx, anim_name, vo_ev, subtitle)\n"
        "    M.present_beat_local(beat_idx, anim_name, vo_ev, subtitle)\n"
        "  end)\n"
        "  net.on_var(M.config.beat_var, function(val)\n"
        "    if type(val) == 'number' and M.beats[val] then\n"
        "      local b = M.beats[val]\n"
        "      M.present_beat_local(val, b.anim, b.vo_event, b.subtitle)\n"
        "    end\n"
        "  end)\n"
        "  on.map_start(function()\n"
        "    if net.is_host() then\n"
        "      M.ensure_companion_host()\n"
        "      M.advance_beat_host(1)\n"
        "    end\n"
        "  end)\n"
        "  on.tick(function()\n"
        "    if net.is_host() then\n"
        "      if M.active_beat >= 1 and M.active_beat <= #M.beats and game.real_time() >= M.beat_end_t then\n"
        "        M.advance_beat_host(M.active_beat + 1)\n"
        "      else\n"
        "        M.step_companion_host()\n"
        "      end\n"
        "    end\n"
        "  end)\n"
        "end\n\n"
        "return M\n";

    if (!write_text_tx(bus, mod_dir, lib_rel, lua, "wb_gameplay:cook_companion_scene", diags)) {
        return 0;
    }

    std::string entry_rel;
    if (params.boolean("emit_entry_script", true)) {
        entry_rel = "scripts/" + scene_name + "_scene_driver.lua";
        std::string entry_txt =
            "api = 1\n"
            "local scene = require(\"" + lib_mod + "\")\n"
            "scene.bind()\n";
        if (!write_text_tx(bus, mod_dir, entry_rel, entry_txt, "wb_gameplay:cook_companion_scene", diags)) {
            return 0;
        }
    }

    /* 3. Persist .studio/recipes/gameplay/<name>.scene.json */
    std::string recipe_rel = ".studio/recipes/gameplay/" + scene_name + ".scene.json";
    {
        JOut rj;
        rj.begin_obj();
        rj.kv_int("schema", 1);
        rj.kv_str("scene_name", scene_name);
        rj.kv_str("companion_name", comp_name);
        rj.kv_str("base_archetype", base_parent);
        rj.kv_int("health", comp_hp);
        rj.kv_num("follow_distance", follow_dist);
        rj.kv_num("leash_distance", leash_dist);
        rj.kv_bool("combat_assist", combat_assist);
        rj.kv_str("companion_decl_rel", comp_decl_rel);
        rj.kv_str("lua_lib_rel", lib_rel);
        rj.kv_int("beat_count", (int64_t)beats.size());
        rj.end_obj();
        std::string pretty = "{\n  \"schema\": 1,\n  \"scene\": " + rj.str() + "\n}\n";
        if (!write_cooked_cst_tx(bus, mod_dir, recipe_rel, pretty,
                                 "wb_gameplay:cook_companion_scene", nullptr, diags)) {
            return 0;
        }
    }

    JOut j;
    j.begin_obj();
    j.kv_bool("ok", true);
    j.kv_str("scene_name", scene_name);
    j.kv_str("companion_name", comp_name);
    j.kv_str("base_archetype", base_parent);
    j.kv_str("companion_decl_rel", comp_decl_rel);
    j.kv_str("lua_lib_rel", lib_rel);
    j.kv_str("lua_entry_rel", entry_rel);
    j.kv_str("recipe_rel", recipe_rel);
    j.kv_int("beat_count", (int64_t)beats.size());
    j.end_obj();
    *out_json = j.detach_cstr();
    return *out_json != nullptr ? 1 : 0;
}

/* -------------------------------------------------------------------------
 * Action 4 & 5: gameplay / export_prefab_kit & import_prefab_kit (.dfkit.json)
 * ------------------------------------------------------------------------- */

int action_gameplay_export_prefab_kit(df_core_ctx_t *core, df_coedit_bus_t *bus, const char *mod_dir,
                                      const JVal &params, char **out_json, df_diag_list_t *diags)
{
    (void)core;
    std::string source_salt;
    if (!ensure_mod_workspace_and_salt(mod_dir, source_salt, diags)) return 0;

    std::string kit_name = sanitize_ident(params.str("kit_name", params.str("name", "mystery_box_kit").c_str()), "prefab_kit");
    std::string desc = params.str("description", "Self-contained Doomforge Prefab-Mod Kit");
    bool include_recipes = params.boolean("include_recipes", true);

    std::vector<std::string> candidate_rels;
    const JVal *inc = params.find("include_paths");
    if (inc && inc->is_arr() && !inc->arr.empty()) {
        for (const auto &it : inc->arr) {
            if (it.is_str() && !it.sval.empty()) {
                std::string r = norm_rel_fwd(it.sval);
                if (file_exists_win(join_path_win(mod_dir, r))) candidate_rels.push_back(r);
            }
        }
    } else {
        list_workspace_files_rel(mod_dir, include_recipes, candidate_rels);
    }

    if (candidate_rels.empty()) {
        df_diag_add(diags, 0, DF_SEV_ERROR, "WB_KIT_EMPTY", mod_dir, 0,
                    "export_prefab_kit found zero files in source mod workspace.");
        return 0;
    }

    JOut kj;
    kj.begin_obj();
    kj.kv_int("dfkit_schema", 1);
    kj.kv_str("kit_name", kit_name);
    kj.kv_str("description", desc);
    kj.kv_str("source_salt", source_salt);

    /* Configurable kit parameters metadata */
    kj.key("parameters");
    const JVal *p_obj = params.find("parameters");
    if (p_obj && p_obj->is_obj()) {
        kj.begin_obj();
        for (const auto &kv : p_obj->obj) {
            kj.key_str(kv.first);
            if (kv.second.is_num()) kj.val_num(kv.second.nval);
            else if (kv.second.type == JType::Bool) kj.val_bool(kv.second.bval);
            else kj.val_str(kv.second.sval);
        }
        kj.end_obj();
    } else {
        kj.begin_obj();
        kj.end_obj();
    }

    size_t text_count = 0;
    size_t bin_count = 0;
    size_t total_bytes = 0;

    kj.key("files");
    kj.begin_arr();
    for (const auto &rel : candidate_rels) {
        std::string full_win = join_path_win(mod_dir, rel);
        std::vector<uint8_t> raw;
        if (!read_file_bytes_win(full_win, raw)) continue;
        total_bytes += raw.size();
        std::string digest = sha256_hex(raw.data(), raw.size());

        kj.begin_obj();
        kj.kv_str("rel_path", rel);
        kj.kv_int("byte_len", (int64_t)raw.size());
        kj.kv_str("sha256", digest);
        if (is_text_mod_file(rel)) {
            std::string txt((const char *)raw.data(), raw.size());
            kj.kv_cstr("kind", "text");
            kj.kv_str("text", txt);
            text_count++;
        } else {
            kj.kv_cstr("kind", "binary");
            kj.kv_str("data_b64", b64_encode(raw.data(), raw.size()));
            bin_count++;
        }
        kj.end_obj();
    }
    kj.end_arr();
    kj.end_obj();

    std::string out_kit_param = params.str("out_kit_path", params.str("kit_path", "").c_str());
    std::string saved_path;
    if (out_kit_param.empty()) {
        std::string rel_kit = ".studio/kits/" + kit_name + ".dfkit.json";
        if (!write_text_tx(bus, mod_dir, rel_kit, kj.str(), "wb_gameplay:export_prefab_kit", diags)) {
            return 0;
        }
        saved_path = join_path_win(mod_dir, rel_kit);
    } else if (is_abs_path(out_kit_param)) {
        saved_path = out_kit_param;
        for (char &c : saved_path) if (c == '/') c = '\\';
        if (!write_raw_file_win(saved_path, kj.str().data(), kj.str().size())) {
            df_diag_add(diags, 0, DF_SEV_ERROR, "WB_KIT_WRITE_FAILED", saved_path.c_str(), 0,
                        "Could not write .dfkit.json output file.");
            return 0;
        }
    } else {
        std::string rel_kit = norm_rel_fwd(out_kit_param);
        if (!write_text_tx(bus, mod_dir, rel_kit, kj.str(), "wb_gameplay:export_prefab_kit", diags)) {
            return 0;
        }
        saved_path = join_path_win(mod_dir, rel_kit);
    }

    JOut j;
    j.begin_obj();
    j.kv_bool("ok", true);
    j.kv_str("kit_name", kit_name);
    j.kv_str("kit_path", saved_path);
    j.kv_str("source_salt", source_salt);
    j.kv_int("file_count", (int64_t)(text_count + bin_count));
    j.kv_int("text_file_count", (int64_t)text_count);
    j.kv_int("binary_file_count", (int64_t)bin_count);
    j.kv_int("total_payload_bytes", (int64_t)total_bytes);
    j.end_obj();
    *out_json = j.detach_cstr();
    return *out_json != nullptr ? 1 : 0;
}

int action_gameplay_import_prefab_kit(df_core_ctx_t *core, df_coedit_bus_t *bus, const char *mod_dir,
                                      const JVal &params, char **out_json, df_diag_list_t *diags)
{
    (void)core;
    std::string target_salt;
    if (!ensure_mod_workspace_and_salt(mod_dir, target_salt, diags)) return 0;

    std::string kit_json_txt = params.str("kit_json", "");
    std::string kit_path_param = params.str("kit_path", params.str("in_kit_path", "").c_str());
    if (kit_json_txt.empty()) {
        if (kit_path_param.empty()) {
            df_diag_add(diags, 0, DF_SEV_ERROR, "WB_KIT_MISSING_PATH", "", 0,
                        "import_prefab_kit requires 'kit_path' or inline 'kit_json'.");
            return 0;
        }
        std::string full_kit = resolve_input_path(mod_dir, kit_path_param);
        if (!read_file_text_win(full_kit, kit_json_txt)) {
            df_diag_add(diags, 0, DF_SEV_ERROR, "WB_KIT_READ_FAILED", full_kit.c_str(), 0,
                        "Could not read .dfkit.json file.");
            return 0;
        }
    }

    JVal kit;
    std::string perr;
    if (!json_parse(kit_json_txt.c_str(), kit, &perr) || !kit.is_obj()) {
        df_diag_add(diags, 0, DF_SEV_ERROR, "WB_KIT_BAD_JSON", kit_path_param.c_str(), 0,
                    perr.empty() ? "Invalid .dfkit.json syntax." : perr.c_str());
        return 0;
    }

    const JVal *files_arr = kit.find("files");
    if (!files_arr || !files_arr->is_arr() || files_arr->arr.empty()) {
        df_diag_add(diags, 0, DF_SEV_ERROR, "WB_KIT_NO_FILES", kit_path_param.c_str(), 0,
                    ".dfkit.json contains no packaged files.");
        return 0;
    }

    std::string source_salt = kit.str("source_salt", "");
    std::string kit_name = kit.str("kit_name", "prefab_kit");
    const JVal *overrides = params.find("param_overrides");

    /* Collect Rule-46 author-folder decls in the kit so any engine-spelled
     * "mods/<salt>/<stem>" reference inside .decl files normalizes cleanly to
     * "<author_folder>/<stem>" with zero L1_RULE46_WARNING diagnostics.
     */
    struct AuthorDeclMap {
        std::string engine_ref;
        std::string author_ref;
    };
    std::vector<AuthorDeclMap> author_decls;
    static const char *const kAuthorFolders[] = {
        "entities/", "materials/", "effects/", "particles/",
        "environments/", "wounds/", "sounds/", "weapons/"
    };
    for (const auto &f : files_arr->arr) {
        if (!f.is_obj()) continue;
        std::string r = norm_rel_fwd(rebind_salt_in_text(f.str("rel_path", ""), source_salt, target_salt));
        if (!ends_with_ci(r, ".decl")) continue;
        for (const char *af : kAuthorFolders) {
            size_t aflen = std::strlen(af);
            if (starts_with_ci(r, af) && r.size() > aflen + 5) {
                std::string sub = r.substr(aflen, r.size() - aflen - 5);
                if (!starts_with_ci(sub, "mods/")) {
                    AuthorDeclMap adm;
                    adm.engine_ref = "mods/" + to_lower_ascii(target_salt) + "/" + to_lower_ascii(sub);
                    adm.author_ref = std::string(af) + sub;
                    author_decls.push_back(std::move(adm));
                }
                break;
            }
        }
    }

    size_t imported_text = 0;
    size_t imported_bin = 0;
    int total_conflicts = 0;
    std::vector<std::string> imported_paths;

    for (const auto &f : files_arr->arr) {
        if (!f.is_obj()) continue;
        std::string rel = norm_rel_fwd(rebind_salt_in_text(f.str("rel_path", ""), source_salt, target_salt));
        if (rel.empty() || rel.find("..") != std::string::npos || _stricmp(rel.c_str(), "mod.json") == 0) {
            continue;
        }
        std::string kind = f.str("kind", "text");

        if (kind == "binary") {
            std::string b64 = f.str("data_b64", "");
            std::vector<uint8_t> decoded;
            if (!b64_decode(b64, decoded)) {
                df_diag_add(diags, 0, DF_SEV_ERROR, "WB_KIT_BAD_B64", rel.c_str(), 0,
                            "Corrupt Base64 binary payload in .dfkit.json.");
                return 0;
            }
            std::string expected_sha = f.str("sha256", "");
            if (!expected_sha.empty()) {
                std::string got_sha = sha256_hex(decoded.data(), decoded.size());
                if (!iequals_ascii(expected_sha.c_str(), got_sha.c_str())) {
                    df_diag_add(diags, 0, DF_SEV_ERROR, "WB_KIT_SHA_MISMATCH", rel.c_str(), 0,
                                "Binary payload SHA-256 mismatch in .dfkit.json.");
                    return 0;
                }
            }
            if (!write_bytes_tx(bus, mod_dir, rel, decoded.data(), decoded.size(),
                                "wb_gameplay:import_prefab_kit", diags)) {
                return 0;
            }
            imported_bin++;
            imported_paths.push_back(rel);
        } else {
            std::string txt = f.str("text", "");
            txt = rebind_salt_in_text(txt, source_salt, target_salt);
            if (ends_with_ci(rel, ".decl")) {
                for (const auto &adm : author_decls) {
                    txt = replace_all_str(txt, "\"" + adm.engine_ref + "\"", "\"" + adm.author_ref + "\"");
                }
            }

            /* Apply optional configurable parameter overrides */
            if (overrides && overrides->is_obj() && !overrides->obj.empty()) {
                if (ends_with_ci(rel, ".decl")) {
                    df_cst_doc_t *doc = nullptr;
                    if (df_cst_parse_as(txt.c_str(), DF_CST_FMT_DECL, &doc, nullptr) && doc) {
                        bool patched = false;
                        for (const auto &kv : overrides->obj) {
                            std::string val_s;
                            if (kv.second.is_num()) {
                                char nb[48];
                                std::snprintf(nb, sizeof(nb), "%.6g", kv.second.nval);
                                val_s = nb;
                            } else if (kv.second.type == JType::Bool) {
                                val_s = kv.second.bval ? "true" : "false";
                            } else {
                                val_s = "\"" + kv.second.sval + "\"";
                            }
                            /* Patch matching dotted key or edit.<key> if present in this decl */
                            char *cur_v = df_cst_get_value(doc, kv.first.c_str());
                            if (cur_v) {
                                std::free(cur_v);
                                df_cst_set_value(doc, kv.first.c_str(), val_s.c_str(), nullptr);
                                patched = true;
                            } else {
                                std::string edit_kp = "edit." + kv.first;
                                cur_v = df_cst_get_value(doc, edit_kp.c_str());
                                if (cur_v) {
                                    std::free(cur_v);
                                    df_cst_set_value(doc, edit_kp.c_str(), val_s.c_str(), nullptr);
                                    patched = true;
                                }
                            }
                        }
                        if (patched) {
                            size_t slen = 0;
                            char *ser = df_cst_serialize(doc, &slen);
                            if (ser) {
                                txt.assign(ser, slen);
                                std::free(ser);
                            }
                        }
                        df_cst_free(doc);
                    }
                } else if (ends_with_ci(rel, ".lua")) {
                    for (const auto &kv : overrides->obj) {
                        std::string val_s;
                        if (kv.second.is_num()) {
                            char nb[48];
                            std::snprintf(nb, sizeof(nb), "%.6g", kv.second.nval);
                            val_s = nb;
                        } else if (kv.second.type == JType::Bool) {
                            val_s = kv.second.bval ? "true" : "false";
                        } else {
                            val_s = "\"" + json_escape(kv.second.sval) + "\"";
                        }
                        txt = replace_all_str(txt, "{{" + kv.first + "}}", val_s);
                    }
                }
            }

            if (ends_with_ci(rel, ".decl") || ends_with_ci(rel, ".json")) {
                int conf = 0;
                if (!write_cooked_cst_tx(bus, mod_dir, rel, txt,
                                         "wb_gameplay:import_prefab_kit", &conf, diags)) {
                    return 0;
                }
                total_conflicts += conf;
            } else {
                if (!write_text_tx(bus, mod_dir, rel, txt,
                                   "wb_gameplay:import_prefab_kit", diags)) {
                    return 0;
                }
            }
            imported_text++;
            imported_paths.push_back(rel);
        }
    }

    JOut j;
    j.begin_obj();
    j.kv_bool("ok", true);
    j.kv_str("kit_name", kit_name);
    j.kv_str("source_salt", source_salt);
    j.kv_str("target_salt", target_salt);
    j.kv_int("imported_file_count", (int64_t)imported_paths.size());
    j.kv_int("text_file_count", (int64_t)imported_text);
    j.kv_int("binary_file_count", (int64_t)imported_bin);
    j.kv_int("merge_conflicts", total_conflicts);
    j.key("imported_paths");
    j.begin_arr();
    for (const auto &p : imported_paths) j.val_str(p);
    j.end_arr();
    j.end_obj();
    *out_json = j.detach_cstr();
    return *out_json != nullptr ? 1 : 0;
}

/* -------------------------------------------------------------------------
 * Action 6: gameplay / list_presets
 * ------------------------------------------------------------------------- */

int action_gameplay_list_presets(df_core_ctx_t *core, const char *mod_dir,
                                 const JVal &params, char **out_json, df_diag_list_t *diags)
{
    (void)mod_dir;
    (void)params;
    (void)diags;
    JOut j;
    j.begin_obj();
    j.kv_bool("ok", true);
    j.kv_bool("has_doom_install", core && core->has_doom_install != 0);
    j.key("presets");
    j.begin_arr();
    for (const auto &pr : kStockPresets) {
        j.begin_obj();
        j.kv_cstr("id", pr.id);
        j.kv_cstr("label", pr.label);
        j.kv_cstr("decl_type", pr.decl_type);
        j.kv_cstr("stock_name", pr.stock_name);
        j.kv_cstr("target_rel", pr.target_rel);
        j.kv_cstr("base_text", pr.base_text);
        j.end_obj();
    }
    j.end_arr();
    j.end_obj();
    *out_json = j.detach_cstr();
    return *out_json != nullptr ? 1 : 0;
}

} /* namespace wbaud */
