/* ui_phase8_rpc.cpp -- WebView2 JSON RPC bridge for Phase 8 Smart Code Intelligence,
 * Read-Only Stock Archive Asset Inspector + Copy Override to Mod, Quick-Fix Patching,
 * Frontier Studios (1..6), and Deep Engine Fine-Tuning Studios (7..9).
 * Owned and expanded by Lane 2 (p8-smart-editor-ui). Pure 7-bit ASCII.
 */
#include "ui_internal.h"
#include "../codeintel/df_code_intel.h"
#include "../frontier/df_frontier.h"
#include "../workbenches/df_deep_tune.h"

extern "C" {
#include "modauthor.h"
#include "modlook.h"
#include "sdk.h"
}

#include <algorithm>
#include <cctype>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <string>
#include <vector>

namespace {

static std::string g_last_phase8_mod_dir;
static std::string g_last_phase8_post_json;

static void post_phase8_json(DfUiApp *app, const std::string &json)
{
    g_last_phase8_post_json = json;
    df_ui_post_json(app, json);
}

static std::string to_lower_ascii(const std::string &s)
{
    std::string out = s;
    for (char &c : out) {
        if (c >= 'A' && c <= 'Z') c = static_cast<char>(c - 'A' + 'a');
    }
    return out;
}

static bool starts_with_ci(const std::string &s, const char *pfx)
{
    size_t n = std::strlen(pfx);
    if (s.size() < n) return false;
    for (size_t i = 0; i < n; i++) {
        char a = s[i];
        char b = pfx[i];
        if (a >= 'A' && a <= 'Z') a = static_cast<char>(a - 'A' + 'a');
        if (b >= 'A' && b <= 'Z') b = static_cast<char>(b - 'A' + 'a');
        if (a != b) return false;
    }
    return true;
}

static bool ends_with_ci(const std::string &s, const char *sfx)
{
    size_t n = std::strlen(sfx);
    if (s.size() < n) return false;
    size_t off = s.size() - n;
    for (size_t i = 0; i < n; i++) {
        char a = s[off + i];
        char b = sfx[i];
        if (a >= 'A' && a <= 'Z') a = static_cast<char>(a - 'A' + 'a');
        if (b >= 'A' && b <= 'Z') b = static_cast<char>(b - 'A' + 'a');
        if (a != b) return false;
    }
    return true;
}

static void ensure_code_intel_synced(DfUiApp *app)
{
    if (!app) return;
    if (!app->code_intel) {
        df_diag_list_t dl;
        df_diag_list_init(&dl);
        df_code_intel_init(&app->code_intel, &app->core, &dl);
        df_diag_list_free(&dl);
        g_last_phase8_mod_dir.clear();
    }
    if (app->code_intel && app->active_mod_dir != g_last_phase8_mod_dir) {
        df_diag_list_t dl;
        df_diag_list_init(&dl);
        df_code_intel_set_mod_dir(app->code_intel, app->active_mod_dir.c_str(), &dl);
        df_diag_list_free(&dl);
        g_last_phase8_mod_dir = app->active_mod_dir;
    }
}

static bool is_ident_ch(char c)
{
    return std::isalnum(static_cast<unsigned char>(c)) || c == '_';
}

static bool is_path_ch(char c)
{
    return std::isalnum(static_cast<unsigned char>(c)) ||
           c == '_' || c == '-' || c == '/' || c == '\\' || c == '.';
}

static void split_lines_view(const std::string &txt, std::vector<std::pair<size_t, size_t>> &out_spans)
{
    out_spans.clear();
    size_t start = 0;
    for (size_t i = 0; i < txt.size(); i++) {
        if (txt[i] == '\n') {
            size_t end = i;
            if (end > start && txt[end - 1] == '\r') end--;
            out_spans.emplace_back(start, end - start);
            start = i + 1;
        }
    }
    size_t end = txt.size();
    if (end > start && txt[end - 1] == '\r') end--;
    out_spans.emplace_back(start, end - start);
}

static std::string get_line_1based(const std::string &txt, int line_1based)
{
    if (line_1based < 1) return std::string();
    std::vector<std::pair<size_t, size_t>> spans;
    split_lines_view(txt, spans);
    if (static_cast<size_t>(line_1based) > spans.size()) return std::string();
    const auto &sp = spans[static_cast<size_t>(line_1based - 1)];
    return txt.substr(sp.first, sp.second);
}

/* Extract `@df:node <id>`, `@df:section <id>`, or `@df:brush <id>` from a line if present. */
static bool extract_df_node_annotation(const std::string &line_str,
                                       std::string &out_node_id,
                                       std::string &out_vscript_kind)
{
    out_node_id.clear();
    out_vscript_kind.clear();
    static const struct { const char *tag; const char *kind; } kTags[] = {
        { "@df:node",    "logic"  },
        { "@df:state",   "fsm"    },
        { "@df:section", "visual" },
        { "@df:brush",   "visual" }
    };
    for (const auto &t : kTags) {
        size_t pos = line_str.find(t.tag);
        if (pos == std::string::npos) continue;
        size_t p = pos + std::strlen(t.tag);
        while (p < line_str.size() && (line_str[p] == ' ' || line_str[p] == '\t' || line_str[p] == ':')) p++;
        size_t s = p;
        while (p < line_str.size() && (is_ident_ch(line_str[p]) || line_str[p] == '-' || line_str[p] == '.')) p++;
        if (p > s) {
            out_node_id = line_str.substr(s, p - s);
            out_vscript_kind = t.kind;
            return true;
        }
    }
    return false;
}

/* Extract quoted string or identifier under 1-based column `col_1based`. */
static void extract_token_at_col(const std::string &line_str, int col_1based,
                                 std::string &out_quoted, std::string &out_ident,
                                 bool &out_is_require)
{
    out_quoted.clear();
    out_ident.clear();
    out_is_require = false;
    if (line_str.empty()) return;
    size_t idx = (col_1based > 1) ? static_cast<size_t>(col_1based - 1) : 0;
    if (idx >= line_str.size()) idx = line_str.size() - 1;

    /* Check if idx falls inside a single- or double-quoted literal. */
    for (size_t i = 0; i < line_str.size(); i++) {
        char q = line_str[i];
        if (q != '"' && q != '\'') continue;
        size_t j = i + 1;
        while (j < line_str.size()) {
            if (line_str[j] == '\\') { j += 2; continue; }
            if (line_str[j] == q) break;
            j++;
        }
        if (idx >= i && idx <= j) {
            size_t content_end = (j < line_str.size()) ? j : line_str.size();
            out_quoted = line_str.substr(i + 1, content_end - (i + 1));
            std::string before = line_str.substr(0, i);
            if (before.find("require") != std::string::npos) {
                out_is_require = true;
            }
            break;
        }
        i = j;
    }

    /* Extract identifier (or unquoted path in .map/.decl) around idx. */
    size_t a = idx;
    if (!is_ident_ch(line_str[a]) && a > 0 && is_ident_ch(line_str[a - 1])) a--;
    if (is_ident_ch(line_str[a])) {
        size_t s = a;
        while (s > 0 && is_ident_ch(line_str[s - 1])) s--;
        size_t e = a + 1;
        while (e < line_str.size() && is_ident_ch(line_str[e])) e++;
        out_ident = line_str.substr(s, e - s);
    }

    if (out_quoted.empty()) {
        size_t p = idx;
        if (!is_path_ch(line_str[p]) && p > 0 && is_path_ch(line_str[p - 1])) p--;
        if (is_path_ch(line_str[p])) {
            size_t s = p;
            while (s > 0 && is_path_ch(line_str[s - 1])) s--;
            size_t e = p + 1;
            while (e < line_str.size() && is_path_ch(line_str[e])) e++;
            std::string cand = line_str.substr(s, e - s);
            if (cand.find('/') != std::string::npos || cand.find('\\') != std::string::npos) {
                out_quoted = cand;
            }
        }
    }
}

struct StockAssetView {
    bool found = false;
    bool can_override = false;
    std::string stock_path;
    std::string override_rel_path;
    std::string policy;
    std::string container;
    std::string sha256;
    uint64_t byte_size = 0;
    std::string preview;
};

struct OfflineStockEntry {
    const char *stock_path;
    const char *short_alias;
    const char *override_rel;
    const char *policy;
    bool can_override;
    const char *decl_body;
};

static const OfflineStockEntry kOfflineStockDecls[] = {
    {
        "generated/decls/entitydef/ai/demon/imp.decl",
        "ai/demon/imp",
        "decls/entitydef/ai/demon/imp.decl",
        "edit",
        true,
        "// Stock DOOM (2016) declaration: generated/decls/entitydef/ai/demon/imp.decl\n"
        "{\n"
        "    inherit = \"entitydef/ai/demon/base_demon\";\n"
        "    class = \"idAI2\";\n"
        "    expandInheritance = false;\n"
        "    poolCount = 0;\n"
        "    poolGranularity = 2;\n"
        "    networkReplicated = true;\n"
        "    disableAIPooling = false;\n"
        "    edit = {\n"
        "        renderModelInfo = {\n"
        "            model = \"models/monsters/imp/imp.bmd6model\";\n"
        "            scale = { x = 1; y = 1; z = 1; }\n"
        "        }\n"
        "        clipModelInfo = {\n"
        "            type = \"CLIPMODEL_CYLINDER\";\n"
        "            size = { x = 36; y = 36; z = 74; }\n"
        "        }\n"
        "        monsterType = \"MONSTER_TYPE_FODDER\";\n"
        "    }\n"
        "}\n"
    },
    {
        "generated/decls/entitydef/ai/demon/hellknight.decl",
        "ai/demon/hellknight",
        "decls/entitydef/ai/demon/hellknight.decl",
        "edit",
        true,
        "// Stock DOOM (2016) declaration: generated/decls/entitydef/ai/demon/hellknight.decl\n"
        "{\n"
        "    inherit = \"entitydef/ai/demon/base_heavy\";\n"
        "    class = \"idAI2\";\n"
        "    edit = {\n"
        "        renderModelInfo = {\n"
        "            model = \"models/monsters/hellknight/hellknight.bmd6model\";\n"
        "        }\n"
        "        monsterType = \"MONSTER_TYPE_HEAVY\";\n"
        "    }\n"
        "}\n"
    },
    {
        "generated/decls/entitydef/ai/demon/baron.decl",
        "ai/demon/baron",
        "decls/entitydef/ai/demon/baron.decl",
        "edit",
        true,
        "// Stock DOOM (2016) declaration: generated/decls/entitydef/ai/demon/baron.decl\n"
        "{\n"
        "    inherit = \"entitydef/ai/demon/base_super_heavy\";\n"
        "    class = \"idAI2\";\n"
        "    edit = {\n"
        "        renderModelInfo = {\n"
        "            model = \"models/monsters/baron/baron.bmd6model\";\n"
        "        }\n"
        "        monsterType = \"MONSTER_TYPE_SUPER_HEAVY\";\n"
        "    }\n"
        "}\n"
    },
    {
        "generated/decls/entitydef/weapon/player/plasma_rifle.decl",
        "weapon/player/plasma_rifle",
        "decls/entitydef/weapon/player/plasma_rifle.decl",
        "edit",
        true,
        "// Stock DOOM (2016) declaration: generated/decls/entitydef/weapon/player/plasma_rifle.decl\n"
        "{\n"
        "    class = \"idWeaponEntity\";\n"
        "    edit = {\n"
        "        weaponDecl = \"weapon/player/plasma_rifle\";\n"
        "        fireRate = 480;\n"
        "    }\n"
        "}\n"
    },
    {
        "generated/decls/entitydef/weapon/player/super_shotgun.decl",
        "weapon/player/super_shotgun",
        "decls/entitydef/weapon/player/super_shotgun.decl",
        "edit",
        true,
        "// Stock DOOM (2016) declaration: generated/decls/entitydef/weapon/player/super_shotgun.decl\n"
        "{\n"
        "    class = \"idWeaponEntity\";\n"
        "    edit = {\n"
        "        weaponDecl = \"weapon/player/super_shotgun\";\n"
        "        pelletCount = 16;\n"
        "    }\n"
        "}\n"
    },
    {
        "generated/decls/material2/models/monsters/imp/imp_body.decl",
        "models/monsters/imp/imp_body",
        "materials/models/monsters/imp/imp_body.decl",
        "create",
        true,
        "// Stock DOOM (2016) material2 declaration: models/monsters/imp/imp_body\n"
        "{\n"
        "    type layered\n"
        "    alphatest 0.0\n"
        "}\n"
    },
    {
        "generated/decls/fx/weapons/plasma_rifle/muzzle_flash.decl",
        "weapons/plasma_rifle/muzzle_flash",
        "decls/fx/weapons/plasma_rifle/muzzle_flash.decl",
        "create",
        true,
        "// Stock DOOM (2016) FX declaration: weapons/plasma_rifle/muzzle_flash\n"
        "{\n"
        "    edit = {\n"
        "        events = {\n"
        "            num = 1;\n"
        "            item[0] = {\n"
        "                type = \"FX_PARTICLE\";\n"
        "                duration = 180;\n"
        "            }\n"
        "        }\n"
        "    }\n"
        "}\n"
    }
};

static void classify_stock_override_policy(const std::string &stock_path,
                                           bool &out_can_override,
                                           std::string &out_policy,
                                           std::string &out_override_rel)
{
    std::string p = stock_path;
    for (char &c : p) if (c == '\\') c = '/';
    while (!p.empty() && p.front() == '/') p.erase(p.begin());

    std::string low = to_lower_ascii(p);
    /* Non-decl binary resources are read-only in the text override workflow. */
    if (!ends_with_ci(low, ".decl")) {
        out_can_override = false;
        out_policy = "read";
        out_override_rel.clear();
        return;
    }

    /* Read-only engine system decl folders per core.json policy. */
    static const char *const kReadOnlyKinds[] = {
        "/renderprog/", "/renderparm/", "/globalfonttable/", "/ production/", "/mapinfo/"
    };
    for (const char *rk : kReadOnlyKinds) {
        if (low.find(rk) != std::string::npos) {
            out_can_override = false;
            out_policy = "read";
            out_override_rel.clear();
            return;
        }
    }

    std::string rel = p;
    if (starts_with_ci(rel, "generated/")) {
        rel = rel.substr(10);
    }
    if (starts_with_ci(rel, "decls/material2/")) {
        out_override_rel = "materials/" + rel.substr(16);
        out_can_override = true;
        out_policy = "create";
        return;
    }
    if (!starts_with_ci(rel, "decls/") &&
        !starts_with_ci(rel, "materials/") &&
        !starts_with_ci(rel, "entities/") &&
        !starts_with_ci(rel, "weapons/") &&
        !starts_with_ci(rel, "effects/") &&
        !starts_with_ci(rel, "particles/") &&
        !starts_with_ci(rel, "environments/") &&
        !starts_with_ci(rel, "sounds/")) {
        rel = "decls/" + rel;
    }

    std::string norm;
    if (df_ui_normalize_rel_path(rel, norm)) {
        out_override_rel = norm;
        out_can_override = true;
        out_policy = (low.find("/entitydef/") != std::string::npos ||
                      low.find("/weapon/") != std::string::npos) ? "edit" : "create";
    } else {
        out_can_override = false;
        out_policy = "read";
        out_override_rel.clear();
    }
}

static bool inspect_stock_resource(DfUiApp *app, const std::string &raw_query, StockAssetView &out)
{
    out = StockAssetView();
    std::string q = raw_query;
    for (char &c : q) if (c == '\\') c = '/';
    while (!q.empty() && (q.front() == '/' || q.front() == '"' || q.front() == '\'')) q.erase(q.begin());
    while (!q.empty() && (q.back() == '"' || q.back() == '\'')) q.pop_back();
    if (starts_with_ci(q, "stock:")) q = q.substr(6);
    if (q.empty()) return false;

    std::vector<std::string> cands;
    cands.push_back(q);
    if (!ends_with_ci(q, ".decl") && q.find('.') == std::string::npos) {
        cands.push_back(q + ".decl");
        cands.push_back("generated/decls/" + q + ".decl");
        cands.push_back("generated/decls/entitydef/" + q + ".decl");
        cands.push_back("generated/decls/weapon/" + q + ".decl");
        cands.push_back("generated/decls/projectile/" + q + ".decl");
        cands.push_back("generated/decls/damage/" + q + ".decl");
        cands.push_back("generated/decls/material2/" + q + ".decl");
        cands.push_back("generated/decls/fx/" + q + ".decl");
        cands.push_back("generated/decls/statuseffect/" + q + ".decl");
        cands.push_back("generated/decls/soundenv/" + q + ".decl");
    } else if (starts_with_ci(q, "decls/")) {
        cands.push_back("generated/" + q);
    }

    if (app && app->core.has_doom_install != 0) {
        for (const std::string &c : cands) {
            if (!df_core_stock_exists(&app->core, c.c_str())) continue;
            df_stock_info_t info = {};
            int id_ok = df_core_stock_identify(&app->core, c.c_str(), &info);
            unsigned char *bytes = nullptr;
            size_t len = 0;
            int rd_ok = df_core_stock_read(&app->core, c.c_str(), &bytes, &len);
            out.found = true;
            out.stock_path = c;
            out.container = id_ok ? info.container : "gameresources";
            out.sha256 = id_ok ? info.sha256 : "";
            out.byte_size = id_ok ? info.size : static_cast<uint64_t>(len);
            classify_stock_override_policy(c, out.can_override, out.policy, out.override_rel_path);

            if (rd_ok && bytes && len > 0) {
                bool binary = (c.find(".baas_") != std::string::npos ||
                               ends_with_ci(c, ".bmd6skl") || ends_with_ci(c, ".bmd6model") ||
                               ends_with_ci(c, ".bmd6anim") || ends_with_ci(c, ".bmodel") ||
                               ends_with_ci(c, ".dmodel") || ends_with_ci(c, ".pmodel") ||
                               ends_with_ci(c, ".bimage") || ends_with_ci(c, ".mega2") ||
                               ends_with_ci(c, ".bcm") || ends_with_ci(c, ".sbsp") ||
                               ends_with_ci(c, ".ambientsh") || ends_with_ci(c, ".bswf") ||
                               ends_with_ci(c, ".bnk") || ends_with_ci(c, ".wem") ||
                               ends_with_ci(c, ".wav") || ends_with_ci(c, ".dat") ||
                               ends_with_ci(c, ".idf"));
                if (!binary) {
                    size_t check_n = std::min<size_t>(len, 512);
                    for (size_t i = 0; i < check_n; i++) {
                        if (bytes[i] == 0) { binary = true; break; }
                    }
                }
                if (!binary) {
                    out.preview.assign(reinterpret_cast<const char *>(bytes), std::min<size_t>(len, 65536));
                } else {
                    char fmt_buf[64] = {0};
                    char *decomp_c = nullptr;
                    char *hex_c = nullptr;
                    if (df_code_intel_decompile_binary(c.c_str(), bytes, len,
                                                       fmt_buf, sizeof(fmt_buf),
                                                       &decomp_c, &hex_c) && decomp_c) {
                        out.preview = decomp_c;
                    } else {
                        char hdr[192];
                        std::snprintf(hdr, sizeof(hdr),
                                      "// Stock binary resource: %s (%llu bytes, archive: %s)\n",
                                      c.c_str(), static_cast<unsigned long long>(out.byte_size),
                                      out.container.c_str());
                        out.preview = hdr;
                    }
                    std::free(decomp_c);
                    std::free(hex_c);
                    out.can_override = false;
                    out.policy = "read";
                }
            }
            if (bytes) std::free(bytes);
            return true;
        }
    }

    /* Offline reference catalog fallback (deterministic on CI without DOOM 2016 mounted). */
    std::string qlow = to_lower_ascii(q);
    if (ends_with_ci(qlow, ".decl")) {
        std::string trimmed = qlow.substr(0, qlow.size() - 5);
        for (const auto &e : kOfflineStockDecls) {
            std::string sp = to_lower_ascii(e.stock_path);
            std::string al = to_lower_ascii(e.short_alias);
            std::string ov = to_lower_ascii(e.override_rel);
            if (qlow == sp || qlow == ov || trimmed == al || sp.find(trimmed) != std::string::npos) {
                out.found = true;
                out.stock_path = e.stock_path;
                out.override_rel_path = e.override_rel;
                out.policy = e.policy;
                out.can_override = e.can_override;
                out.container = "snap_gameresources";
                out.preview = e.decl_body;
                out.byte_size = out.preview.size();
                return true;
            }
        }
    } else {
        for (const auto &e : kOfflineStockDecls) {
            std::string sp = to_lower_ascii(e.stock_path);
            std::string al = to_lower_ascii(e.short_alias);
            if (qlow == al || qlow == sp || al.find(qlow) != std::string::npos) {
                out.found = true;
                out.stock_path = e.stock_path;
                out.override_rel_path = e.override_rel;
                out.policy = e.policy;
                out.can_override = e.can_override;
                out.container = "snap_gameresources";
                out.preview = e.decl_body;
                out.byte_size = out.preview.size();
                return true;
            }
        }
    }

    return false;
}

static void write_stock_view_fields(DfJWriter &jw, const StockAssetView &sv)
{
    jw.key("stockPath"); jw.str(sv.stock_path); jw.ch(',');
    jw.key("overrideRelPath"); jw.str(sv.override_rel_path); jw.ch(',');
    jw.key("canOverride"); jw.boolean(sv.can_override); jw.ch(',');
    jw.key("policy"); jw.str(sv.policy); jw.ch(',');
    jw.key("container"); jw.str(sv.container); jw.ch(',');
    jw.key("sha256"); jw.str(sv.sha256); jw.ch(',');
    jw.key("size"); jw.u64(sv.byte_size); jw.ch(',');
    jw.key("preview"); jw.str(sv.preview);
}

static bool find_mod_file_match(const std::string &mod_dir, const std::string &raw_ref,
                                bool is_lua_require, std::string &out_rel)
{
    out_rel.clear();
    if (mod_dir.empty() || raw_ref.empty()) return false;
    std::string ref = raw_ref;
    for (char &c : ref) if (c == '\\') c = '/';
    while (!ref.empty() && ref.front() == '/') ref.erase(ref.begin());
    if (ref.empty()) return false;

    std::vector<std::string> cands;
    if (is_lua_require) {
        std::string mod_slash = ref;
        if (mod_slash.find('/') == std::string::npos && !ends_with_ci(mod_slash, ".lua")) {
            for (char &c : mod_slash) if (c == '.') c = '/';
        }
        cands.push_back(mod_slash);
        cands.push_back(mod_slash + ".lua");
        cands.push_back("scripts/" + mod_slash + ".lua");
        cands.push_back("scripts/lib/" + mod_slash + ".lua");
        cands.push_back("scripts/" + ref + ".lua");
        cands.push_back("scripts/lib/" + ref + ".lua");
    }
    cands.push_back(ref);
    if (ref.find('.') == std::string::npos) {
        cands.push_back(ref + ".decl");
        cands.push_back(ref + ".lua");
        cands.push_back("entities/" + ref + ".decl");
        cands.push_back("weapons/" + ref + ".decl");
        cands.push_back("materials/" + ref + ".decl");
        cands.push_back("effects/" + ref + ".decl");
        cands.push_back("particles/" + ref + ".decl");
        cands.push_back("environments/" + ref + ".decl");
        cands.push_back("sounds/" + ref + ".decl");
        cands.push_back("projectiles/" + ref + ".decl");
        cands.push_back("decls/" + ref + ".decl");
        cands.push_back("decls/entitydef/" + ref + ".decl");
        cands.push_back("decls/weapon/" + ref + ".decl");
        cands.push_back("decls/projectile/" + ref + ".decl");
        cands.push_back("decls/damage/" + ref + ".decl");
        cands.push_back("decls/material2/" + ref + ".decl");
        cands.push_back("decls/fx/" + ref + ".decl");
        cands.push_back("scripts/" + ref + ".lua");
    }

    for (const std::string &cand : cands) {
        std::string norm;
        if (!df_ui_normalize_rel_path(cand, norm)) continue;
        if (df_ui_file_exists(df_ui_join_path(mod_dir, norm))) {
            out_rel = norm;
            return true;
        }
    }
    return false;
}

static bool find_lua_symbol_in_text(const std::string &txt, const std::string &ident,
                                    int &out_line_1based, int &out_col_1based)
{
    if (ident.empty()) return false;
    std::vector<std::pair<size_t, size_t>> spans;
    split_lines_view(txt, spans);

    const std::string pat_fn1 = "function " + ident;
    const std::string pat_fn2 = "local function " + ident;
    const std::string pat_mfn = "." + ident;
    const std::string pat_loc = "local " + ident;

    for (size_t i = 0; i < spans.size(); i++) {
        std::string ln = txt.substr(spans[i].first, spans[i].second);
        size_t cmt = ln.find("--");
        std::string code = (cmt == std::string::npos) ? ln : ln.substr(0, cmt);

        size_t pos = code.find(pat_fn2);
        if (pos != std::string::npos) {
            size_t after = pos + pat_fn2.size();
            if (after >= code.size() || !is_ident_ch(code[after])) {
                out_line_1based = static_cast<int>(i + 1);
                out_col_1based = static_cast<int>(pos + 16);
                return true;
            }
        }
        pos = code.find(pat_fn1);
        if (pos != std::string::npos) {
            size_t after = pos + pat_fn1.size();
            if (after >= code.size() || !is_ident_ch(code[after])) {
                out_line_1based = static_cast<int>(i + 1);
                out_col_1based = static_cast<int>(pos + 10);
                return true;
            }
        }
        pos = code.find(pat_loc);
        if (pos != std::string::npos) {
            size_t after = pos + pat_loc.size();
            while (after < code.size() && (code[after] == ' ' || code[after] == '\t')) after++;
            if (after < code.size() && code[after] == '=') {
                out_line_1based = static_cast<int>(i + 1);
                out_col_1based = static_cast<int>(pos + 7);
                return true;
            }
        }
        if (code.find("function ") != std::string::npos) {
            pos = code.find(pat_mfn);
            if (pos != std::string::npos) {
                size_t after = pos + pat_mfn.size();
                if (after < code.size() && (code[after] == '(' || code[after] == ' ')) {
                    out_line_1based = static_cast<int>(i + 1);
                    out_col_1based = static_cast<int>(pos + 2);
                    return true;
                }
            }
        }
    }
    return false;
}

static std::string resolve_def_fallback_json(DfUiApp *app, const std::string &rel_path,
                                             const std::string &txt, int line_1based, int col_1based)
{
    std::string line_str = get_line_1based(txt, line_1based);

    /* 1. Bidirectional Visual-Node annotation (`-- @df:node <id>`, `// @df:section <id>`). */
    std::string node_id, vs_kind;
    if (extract_df_node_annotation(line_str, node_id, vs_kind)) {
        DfJWriter jw;
        jw.raw("{\"ok\":true,\"targetKind\":\"visual_node\",");
        jw.key("nodeId"); jw.str(node_id); jw.ch(',');
        jw.key("vscriptKind"); jw.str(vs_kind); jw.ch(',');
        jw.key("line"); jw.i64(line_1based); jw.ch(',');
        jw.key("col"); jw.i64(1);
        jw.ch('}');
        return jw.buf;
    }

    std::string quoted, ident;
    bool is_req = false;
    extract_token_at_col(line_str, col_1based, quoted, ident, is_req);

    /* 2. Mod-local asset, decl, or Lua module path. */
    if (!quoted.empty()) {
        std::string mod_hit;
        if (find_mod_file_match(app ? app->active_mod_dir : "", quoted, is_req, mod_hit)) {
            DfJWriter jw;
            jw.raw("{\"ok\":true,\"targetKind\":\"mod_file\",");
            jw.key("relPath"); jw.str(mod_hit); jw.ch(',');
            jw.key("line"); jw.i64(1); jw.ch(',');
            jw.key("col"); jw.i64(1);
            jw.ch('}');
            return jw.buf;
        }
    }

    /* 3. Lua local / module function or variable definition. */
    if (ends_with_ci(rel_path, ".lua") && !ident.empty()) {
        int def_ln = 1, def_col = 1;
        if (find_lua_symbol_in_text(txt, ident, def_ln, def_col)) {
            DfJWriter jw;
            jw.raw("{\"ok\":true,\"targetKind\":\"lua_symbol\",");
            jw.key("relPath"); jw.str(rel_path); jw.ch(',');
            jw.key("symbol"); jw.str(ident); jw.ch(',');
            jw.key("line"); jw.i64(def_ln); jw.ch(',');
            jw.key("col"); jw.i64(def_col);
            jw.ch('}');
            return jw.buf;
        }
        /* Check required mod scripts for `<mod>.<ident>` definitions. */
        if (app && !app->active_mod_dir.empty()) {
            size_t p = 0;
            while ((p = txt.find("require(", p)) != std::string::npos) {
                size_t q1 = txt.find_first_of("\"'", p + 8);
                if (q1 == std::string::npos || q1 > p + 32) { p += 8; continue; }
                char qc = txt[q1];
                size_t q2 = txt.find(qc, q1 + 1);
                if (q2 == std::string::npos) break;
                std::string req_name = txt.substr(q1 + 1, q2 - q1 - 1);
                std::string req_rel;
                if (find_mod_file_match(app->active_mod_dir, req_name, true, req_rel)) {
                    std::string req_txt;
                    if (df_ui_read_text_file(df_ui_join_path(app->active_mod_dir, req_rel), req_txt) &&
                        find_lua_symbol_in_text(req_txt, ident, def_ln, def_col)) {
                        DfJWriter jw;
                        jw.raw("{\"ok\":true,\"targetKind\":\"lua_symbol\",");
                        jw.key("relPath"); jw.str(req_rel); jw.ch(',');
                        jw.key("symbol"); jw.str(ident); jw.ch(',');
                        jw.key("line"); jw.i64(def_ln); jw.ch(',');
                        jw.key("col"); jw.i64(def_col);
                        jw.ch('}');
                        return jw.buf;
                    }
                }
                p = q2 + 1;
            }
        }
    }

    /* 4. Stock DOOM 2016 archive asset resolution -> Read-Only Stock Inspector payload. */
    std::string stock_probe = !quoted.empty() ? quoted : ident;
    if (!stock_probe.empty()) {
        StockAssetView sv;
        if (inspect_stock_resource(app, stock_probe, sv)) {
            DfJWriter jw;
            jw.raw("{\"ok\":true,\"targetKind\":\"stock_asset\",");
            write_stock_view_fields(jw, sv);
            jw.raw(",\"line\":1,\"col\":1}");
            return jw.buf;
        }
    }

    return "{\"ok\":false,\"targetKind\":\"none\"}";
}

/* Deterministic fallback quick-fix patcher when code_intel_bootstrap.cpp returns buffer unchanged. */
static bool apply_fix_fallback(const std::string &rel_path, const std::string &txt,
                               const std::string &fix_json, std::string &out_patched)
{
    DfJVal fx;
    if (!df_ui_json_parse(fix_json, fx) || fx.type != DfJType::Object) return false;
    std::string kind = fx.str("kind", "");
    std::string sel = fx.str("selector", "");
    std::string rep = fx.str("replacement", "");

    if (kind == "prepend_text" && !rep.empty()) {
        if (txt.compare(0, rep.size(), rep) != 0) {
            out_patched = rep + txt;
            return true;
        }
        return false;
    }
    if (kind == "insert_before_closing_brace" && !rep.empty()) {
        size_t bpos = txt.rfind('}');
        if (bpos != std::string::npos && txt.find(rep) == std::string::npos) {
            out_patched = txt.substr(0, bpos) + rep + txt.substr(bpos);
            return true;
        }
        return false;
    }
    if (kind == "replace_substring" && !sel.empty()) {
        size_t hit = txt.find(sel);
        if (hit != std::string::npos) {
            out_patched = txt.substr(0, hit) + rep + txt.substr(hit + sel.size());
            return true;
        }
        return false;
    }
    if (kind == "replace_range") {
        int line1 = fx.integer("line", 0);
        int col1 = fx.integer("startCol", fx.integer("col", 1));
        int col2 = fx.integer("endCol", col1);
        if (line1 <= 0 && !sel.empty()) {
            size_t c1 = sel.find(':');
            size_t c2 = (c1 != std::string::npos) ? sel.find(':', c1 + 1) : std::string::npos;
            if (c1 != std::string::npos && c2 != std::string::npos) {
                line1 = std::atoi(sel.substr(0, c1).c_str());
                col1 = std::atoi(sel.substr(c1 + 1, c2 - c1 - 1).c_str());
                col2 = std::atoi(sel.substr(c2 + 1).c_str());
            }
        }
        if (line1 >= 1 && col2 >= col1) {
            std::vector<std::pair<size_t, size_t>> spans;
            split_lines_view(txt, spans);
            if (static_cast<size_t>(line1) <= spans.size()) {
                const auto &sp = spans[static_cast<size_t>(line1 - 1)];
                size_t s = sp.first + std::min<size_t>(sp.second, static_cast<size_t>(std::max(0, col1 - 1)));
                size_t e = sp.first + std::min<size_t>(sp.second, static_cast<size_t>(std::max(0, col2 - 1)));
                out_patched = txt.substr(0, s) + rep + txt.substr(e);
                return true;
            }
        }
        return false;
    }
    if (kind == "wrap_line_host_guard") {
        int line1 = fx.integer("line", 0);
        std::vector<std::pair<size_t, size_t>> spans;
        split_lines_view(txt, spans);
        if (line1 >= 1 && static_cast<size_t>(line1) <= spans.size()) {
            const auto &sp = spans[static_cast<size_t>(line1 - 1)];
            std::string ln = txt.substr(sp.first, sp.second);
            size_t indent_n = 0;
            while (indent_n < ln.size() && (ln[indent_n] == ' ' || ln[indent_n] == '\t')) indent_n++;
            std::string indent = ln.substr(0, indent_n);
            std::string body = ln.substr(indent_n);
            std::string wrapped = indent + "if net.is_host() then " + body + " end";
            out_patched = txt.substr(0, sp.first) + wrapped + txt.substr(sp.first + sp.second);
            return true;
        }
        return false;
    }
    if ((kind == "cst_set" || kind == "patch_decl") && !sel.empty()) {
        df_diag_list_t dl;
        df_diag_list_init(&dl);
        df_cst_doc_t *doc = nullptr;
        df_cst_format_t fmt = ends_with_ci(rel_path, ".json") ? DF_CST_FMT_JSON : DF_CST_FMT_DECL;
        bool ok = false;
        if (df_cst_parse_as(txt.c_str(), fmt, &doc, &dl) && doc) {
            if (df_cst_set_value(doc, sel.c_str(), rep.c_str(), &dl)) {
                size_t slen = 0;
                char *ser = df_cst_serialize(doc, &slen);
                if (ser) {
                    out_patched.assign(ser, slen);
                    std::free(ser);
                    ok = true;
                }
            }
            df_cst_free(doc);
        }
        df_diag_list_free(&dl);
        return ok;
    }
    return false;
}

} /* namespace */

/* Test inspection accessor used by tests/smart_code_editor_test.cpp without modifying ui_internal.h. */
const std::string &df_ui_phase8_last_post_json()
{
    return g_last_phase8_post_json;
}

void df_ui_phase8_on_init(DfUiApp *app, df_diag_list_t *boot_diags)
{
    if (!app) return;
    df_code_intel_init(&app->code_intel, &app->core, boot_diags);
    g_last_phase8_mod_dir.clear();
    if (app->code_intel && !app->active_mod_dir.empty()) {
        df_code_intel_set_mod_dir(app->code_intel, app->active_mod_dir.c_str(), boot_diags);
        g_last_phase8_mod_dir = app->active_mod_dir;
    }
}

void df_ui_phase8_on_mod_opened(DfUiApp *app, const std::string &mod_dir)
{
    if (!app) return;
    if (!app->code_intel) {
        df_diag_list_t dl;
        df_diag_list_init(&dl);
        df_code_intel_init(&app->code_intel, &app->core, &dl);
        df_diag_list_free(&dl);
    }
    if (app->code_intel) {
        df_diag_list_t dl;
        df_diag_list_init(&dl);
        df_code_intel_set_mod_dir(app->code_intel, mod_dir.c_str(), &dl);
        df_diag_list_free(&dl);
        g_last_phase8_mod_dir = mod_dir;
    }
}

void df_ui_phase8_on_shutdown(DfUiApp *app)
{
    if (!app) return;
    if (app->code_intel) {
        df_code_intel_shutdown(app->code_intel);
        app->code_intel = nullptr;
    }
    g_last_phase8_mod_dir.clear();
}

bool df_ui_handle_phase8_message(DfUiApp *app, const std::string &cmd,
                                 const DfJVal &msg, const std::string &utf8_json)
{
    (void)utf8_json;
    if (!app) return false;

    /* Observe file mutations without intercepting ui_bridge.cpp's transactional writers. */
    if (cmd == "saveFile" || cmd == "saveSecondaryFile" || cmd == "createFile" ||
        cmd == "cstSetKey" || cmd == "applyQuickFix" || cmd == "undo" || cmd == "redo") {
        ensure_code_intel_synced(app);
        if (app->code_intel) {
            std::string rel = msg.str("relPath", app->open_rel_path.c_str());
            if (!rel.empty()) df_code_intel_notify_file_changed(app->code_intel, rel.c_str());
        }
        return false;
    }

    if (cmd == "codeIntelBootstrap") {
        ensure_code_intel_synced(app);
        char *js = df_code_intel_bootstrap_json(app->code_intel);
        DfJWriter jw;
        jw.raw("{\"kind\":\"codeIntelBootstrapResult\",\"schema\":");
        jw.raw((js && js[0]) ? js : "{}");
        jw.ch('}');
        std::free(js);
        post_phase8_json(app, jw.buf);
        return true;
    }
    if (cmd == "codeIntelComplete") {
        ensure_code_intel_synced(app);
        int req_id = msg.integer("reqId", 0);
        std::string rel = msg.str("relPath", app->open_rel_path.c_str());
        std::string txt = msg.str("text", "");
        int line = msg.integer("line", 1);
        int col = msg.integer("col", 1);
        std::string rig = msg.str("activeRig", "");
        int max_items = std::clamp(msg.integer("maxItems", 40), 1, 100);
        char *js = df_code_intel_complete_json(app->code_intel, rel.c_str(), txt.c_str(),
                                               line, col, rig.empty() ? nullptr : rig.c_str(), max_items);
        DfJWriter jw;
        jw.raw("{\"kind\":\"codeIntelCompleteResult\",\"reqId\":"); jw.i64(req_id);
        jw.raw(",\"relPath\":"); jw.str(rel);
        jw.raw(",\"result\":"); jw.raw((js && js[0]) ? js : "{\"ok\":false,\"items\":[]}");
        jw.ch('}');
        std::free(js);
        post_phase8_json(app, jw.buf);
        return true;
    }
    if (cmd == "codeIntelSigHelp") {
        ensure_code_intel_synced(app);
        int req_id = msg.integer("reqId", 0);
        std::string rel = msg.str("relPath", app->open_rel_path.c_str());
        std::string txt = msg.str("text", "");
        char *js = df_code_intel_signature_json(app->code_intel, rel.c_str(), txt.c_str(),
                                                msg.integer("line", 1), msg.integer("col", 1));
        DfJWriter jw;
        jw.raw("{\"kind\":\"codeIntelSigHelpResult\",\"reqId\":"); jw.i64(req_id);
        jw.raw(",\"result\":"); jw.raw((js && js[0]) ? js : "{\"ok\":false,\"signatures\":[]}");
        jw.ch('}');
        std::free(js);
        post_phase8_json(app, jw.buf);
        return true;
    }
    if (cmd == "codeIntelHover") {
        ensure_code_intel_synced(app);
        int req_id = msg.integer("reqId", 0);
        std::string rel = msg.str("relPath", app->open_rel_path.c_str());
        std::string txt = msg.str("text", "");
        int line = msg.integer("line", 1);
        int col = msg.integer("col", 1);
        char *js = df_code_intel_hover_json(app->code_intel, rel.c_str(), txt.c_str(), line, col);
        std::string res_str = (js && js[0]) ? std::string(js) : std::string("{\"ok\":false,\"found\":false}");
        std::free(js);

        /* Enrich hover on quoted mod/stock asset paths when backend returns found=false. */
        DfJVal parsed;
        if (!df_ui_json_parse(res_str, parsed) || !parsed.boolean("found", false)) {
            std::string line_str = get_line_1based(txt, line);
            std::string quoted, ident;
            bool is_req = false;
            extract_token_at_col(line_str, col, quoted, ident, is_req);
            if (!quoted.empty()) {
                std::string mod_hit;
                if (find_mod_file_match(app->active_mod_dir, quoted, is_req, mod_hit)) {
                    std::vector<uint8_t> fbytes;
                    df_ui_read_file(df_ui_join_path(app->active_mod_dir, mod_hit), fbytes);
                    DfJWriter hjw;
                    hjw.raw("{\"ok\":true,\"found\":true,");
                    hjw.key("title"); hjw.str(mod_hit); hjw.ch(',');
                    hjw.key("subtitle"); hjw.str("Mod override"); hjw.ch(',');
                    hjw.key("realm"); hjw.str(""); hjw.ch(',');
                    hjw.key("body");
                    hjw.str("Resolved in active mod workspace (" + std::to_string(fbytes.size()) + " bytes). Ctrl+Click or F12 to open.");
                    hjw.raw(",\"defLink\":{\"targetKind\":\"mod_file\",\"relPath\":");
                    hjw.str(mod_hit);
                    hjw.raw("}}");
                    res_str = hjw.buf;
                } else {
                    StockAssetView sv;
                    if (inspect_stock_resource(app, quoted, sv)) {
                        DfJWriter hjw;
                        hjw.raw("{\"ok\":true,\"found\":true,");
                        hjw.key("title"); hjw.str(sv.stock_path); hjw.ch(',');
                        hjw.key("subtitle"); hjw.str("Stock: " + sv.container); hjw.ch(',');
                        hjw.key("realm"); hjw.str(""); hjw.ch(',');
                        hjw.key("body");
                        hjw.str("Stock DOOM (2016) archive asset (" + std::to_string(sv.byte_size) +
                                " bytes, policy: " + sv.policy + "). Ctrl+Click or F12 to inspect.");
                        hjw.raw(",\"defLink\":{\"targetKind\":\"stock_asset\",\"stockPath\":");
                        hjw.str(sv.stock_path);
                        hjw.raw("}}");
                        res_str = hjw.buf;
                    }
                }
            }
        }

        DfJWriter jw;
        jw.raw("{\"kind\":\"codeIntelHoverResult\",\"reqId\":"); jw.i64(req_id);
        jw.raw(",\"result\":"); jw.raw(res_str.c_str());
        jw.ch('}');
        post_phase8_json(app, jw.buf);
        return true;
    }
    if (cmd == "codeIntelResolveDef") {
        ensure_code_intel_synced(app);
        std::string rel = msg.str("relPath", app->open_rel_path.c_str());
        std::string txt = msg.str("text", "");
        int line = msg.integer("line", 1);
        int col = msg.integer("col", 1);
        char *js = df_code_intel_resolve_def_json(app->code_intel, rel.c_str(), txt.c_str(), line, col);
        std::string res_str = (js && js[0]) ? std::string(js) : std::string();
        std::free(js);

        DfJVal parsed;
        bool backend_ok = !res_str.empty() && df_ui_json_parse(res_str, parsed) && parsed.boolean("ok", false);
        if (backend_ok && parsed.str("targetKind", "") == "stock_asset" && parsed.str("preview", "").empty()) {
            StockAssetView sv;
            if (inspect_stock_resource(app, parsed.str("stockPath", ""), sv)) {
                DfJWriter sjw;
                sjw.raw("{\"ok\":true,\"targetKind\":\"stock_asset\",");
                write_stock_view_fields(sjw, sv);
                sjw.raw(",\"line\":1,\"col\":1}");
                res_str = sjw.buf;
            }
        } else if (!backend_ok) {
            res_str = resolve_def_fallback_json(app, rel, txt, line, col);
        }

        DfJWriter jw;
        jw.raw("{\"kind\":\"codeIntelDefResolved\",\"result\":");
        jw.raw(res_str.c_str());
        jw.ch('}');
        post_phase8_json(app, jw.buf);
        return true;
    }
    if (cmd == "codeIntelInspectStock") {
        std::string req_stock = msg.str("stockPath", msg.str("resourcePath", "").c_str());
        StockAssetView sv;
        bool ok = inspect_stock_resource(app, req_stock, sv);
        DfJWriter jw;
        jw.raw("{\"kind\":\"codeIntelStockLoaded\",\"ok\":"); jw.boolean(ok);
        if (ok) {
            jw.ch(',');
            write_stock_view_fields(jw, sv);
        } else {
            jw.raw(",\"stockPath\":"); jw.str(req_stock);
            jw.raw(",\"canOverride\":false,\"error\":\"Stock archive declaration not found.\"");
        }
        jw.ch('}');
        post_phase8_json(app, jw.buf);
        return true;
    }
    if (cmd == "codeIntelCopyStockOverride") {
        if (app->active_mod_dir.empty()) {
            post_phase8_json(app, "{\"kind\":\"codeIntelStockOverridden\",\"ok\":false,\"error\":\"Open or create a mod workspace first.\"}");
            return true;
        }
        std::string req_stock = msg.str("stockPath", "");
        std::string req_target = msg.str("targetRelPath", "");
        StockAssetView sv;
        bool found = inspect_stock_resource(app, req_stock, sv);
        if (!found || !sv.can_override) {
            DfJWriter jw;
            jw.raw("{\"kind\":\"codeIntelStockOverridden\",\"ok\":false,\"stockPath\":");
            jw.str(req_stock);
            jw.raw(",\"error\":");
            jw.str(!found ? "Stock archive asset could not be resolved."
                          : "This stock resource has a read-only engine policy and cannot be overridden.");
            jw.ch('}');
            post_phase8_json(app, jw.buf);
            return true;
        }

        std::string target_cand = req_target.empty() ? sv.override_rel_path : req_target;
        std::string norm_rel;
        if (!df_ui_normalize_rel_path(target_cand, norm_rel) || !ends_with_ci(norm_rel, ".decl")) {
            post_phase8_json(app, "{\"kind\":\"codeIntelStockOverridden\",\"ok\":false,\"error\":\"Invalid override target path.\"}");
            return true;
        }

        std::string body = sv.preview;
        if (body.empty()) {
            body = "// Override of stock DOOM (2016) declaration: " + sv.stock_path + "\n{\n}\n";
        }
        std::string rel_win = norm_rel;
        for (char &c : rel_win) if (c == '/') c = '\\';

        df_diag_list_t dl;
        df_diag_list_init(&dl);
        int wrote = df_coedit_write_transactional(app->bus, app->active_mod_dir.c_str(), rel_win.c_str(),
                                                  reinterpret_cast<const unsigned char *>(body.data()),
                                                  body.size(), "stock-override", &dl);
        if (!wrote) {
            df_undo_record_write(app->active_mod_dir.c_str(), rel_win.c_str(),
                                 reinterpret_cast<const unsigned char *>(body.data()),
                                 body.size(), "stock-override", &dl);
            wrote = df_ui_write_file_atomic(df_ui_join_path(app->active_mod_dir, rel_win),
                                            body.data(), body.size()) ? 1 : 0;
        }
        df_diag_list_free(&dl);

        ensure_code_intel_synced(app);
        if (wrote && app->code_intel) {
            df_code_intel_notify_file_changed(app->code_intel, norm_rel.c_str());
        }

        size_t undo_cnt = 0;
        df_undo_count(app->active_mod_dir.c_str(), &undo_cnt);

        DfJWriter jw;
        jw.raw("{\"kind\":\"codeIntelStockOverridden\",\"ok\":"); jw.boolean(wrote != 0);
        jw.raw(",\"stockPath\":"); jw.str(sv.stock_path);
        jw.raw(",\"relPath\":"); jw.str(norm_rel);
        jw.raw(",\"content\":"); jw.str(body);
        jw.raw(",\"undoCount\":"); jw.u64(static_cast<unsigned long long>(undo_cnt));
        jw.ch('}');
        post_phase8_json(app, jw.buf);
        return true;
    }
    if (cmd == "codeIntelRigSymbols") {
        ensure_code_intel_synced(app);
        std::string rig = msg.str("rigPath", "");
        char *js = df_code_intel_rig_symbols_json(app->code_intel, rig.c_str());
        DfJWriter jw;
        jw.raw("{\"kind\":\"codeIntelRigSymbolsResult\",\"rigPath\":"); jw.str(rig);
        jw.raw(",\"result\":"); jw.raw((js && js[0]) ? js : "{\"ok\":false}");
        jw.ch('}');
        std::free(js);
        post_phase8_json(app, jw.buf);
        return true;
    }
    if (cmd == "codeIntelLintFast") {
        ensure_code_intel_synced(app);
        int req_id = msg.integer("reqId", 0);
        std::string rel = msg.str("relPath", app->open_rel_path.c_str());
        std::string txt = msg.str("text", "");
        df_diag_list_t dl;
        df_diag_list_init(&dl);
        int ok = df_code_intel_lint_fast(app->code_intel, rel.c_str(), txt.c_str(), &dl);
        char *djs = df_diag_list_to_json(&dl, ok);
        df_diag_list_free(&dl);
        DfJWriter jw;
        jw.raw("{\"kind\":\"codeIntelFastDiags\",\"reqId\":"); jw.i64(req_id);
        jw.raw(",\"relPath\":"); jw.str(rel);
        jw.raw(",\"report\":"); jw.raw((djs && djs[0]) ? djs : "{\"ok\":true,\"diagnostics\":[]}");
        jw.ch('}');
        std::free(djs);
        post_phase8_json(app, jw.buf);
        return true;
    }
    if (cmd == "codeIntelCompilePreview") {
        ensure_code_intel_synced(app);
        std::string rel = msg.str("relPath", app->open_rel_path.c_str());
        for (char &c : rel) if (c == '\\') c = '/';
        while (!rel.empty() && rel.front() == '/') rel.erase(0, 1);
        std::string txt = msg.str("text", "");
        if (txt.empty() && !app->active_mod_dir.empty() && !rel.empty()) {
            std::string norm_rel;
            if (df_ui_normalize_rel_path(rel, norm_rel)) {
                std::string rel_win = norm_rel;
                for (char &c : rel_win) if (c == '/') c = '\\';
                df_ui_read_text_file(df_ui_join_path(app->active_mod_dir, rel_win), txt);
            }
        }

        std::string salt = "dfprev01";
        if (!app->active_mod_dir.empty()) {
            std::string mj;
            if (df_ui_read_text_file(df_ui_join_path(app->active_mod_dir, "mod.json"), mj) && !mj.empty()) {
                DfJVal mj_root;
                if (df_ui_json_parse(mj, mj_root)) {
                    const DfJVal *sp = mj_root.get("snapmap-plus");
                    std::string s = sp ? sp->str("salt", "") : "";
                    if (s.size() == 8) salt = s;
                }
            }
        }

        char *req_c = nullptr;
        char *cause_c = nullptr;
        std::string req;
        if (sh_ma_request(salt.c_str(), rel.c_str(), &req_c, &cause_c) && req_c) {
            req = req_c;
        } else if (starts_with_ci(rel, "generated/decls/")) {
            req = rel;
        } else if (starts_with_ci(rel, "weapons/")) {
            req = "generated/decls/weapon/mods/" + salt + "/" + rel.substr(8);
        } else if (starts_with_ci(rel, "player/")) {
            req = "generated/decls/entitydef/mods/" + salt + "/" + rel.substr(7);
        } else if (starts_with_ci(rel, "gameplay/")) {
            req = "generated/decls/entitydef/mods/" + salt + "/" + rel.substr(9);
        }
        std::string req_cause = cause_c ? cause_c : "";
        std::free(req_c);
        std::free(cause_c);

        bool ok = false;
        bool changed = false;
        std::string compiled_txt;
        std::string notes_str;
        std::string needs_str;
        std::string err_str;

        if (req.empty() || !starts_with_ci(req, "generated/decls/")) {
            err_str = !req_cause.empty()
                ? req_cause
                : "File path does not map to a compiled DOOM 2016 declaration.";
        } else {
            size_t rw_len = 0;
            char *rw = sh_ma_text(salt.c_str(), txt.c_str(), txt.size(), nullptr, nullptr, &rw_len);
            const char *src = (rw && rw_len != (size_t)-1) ? rw : txt.c_str();
            size_t src_len = (rw && rw_len != (size_t)-1) ? rw_len : txt.size();
            char *out_c = nullptr;
            char *notes_c = nullptr;
            char *needs_c = nullptr;
            size_t out_len = 0;
            char why[512] = {0};
            int rc = sh_sdk_compile(req.c_str(), src, src_len, &out_c, &out_len,
                                    why, sizeof(why), &notes_c, &needs_c);
            if (rc == SH_LOOK_CHANGED && out_c) {
                ok = true;
                changed = true;
                compiled_txt = "// Compiled DOOM 2016 Engine Declaration (" + req + ")\n";
                compiled_txt.append(out_c, out_len);
            } else if (rc == SH_LOOK_SAME) {
                ok = true;
                changed = (rw != nullptr);
                compiled_txt = "// Engine Declaration (" + req + ")\n";
                compiled_txt.append(src, src_len);
            } else if (rc == SH_LOOK_MISTAKE) {
                ok = false;
                err_str = why[0] ? why : "Format-2 declaration compile error.";
            } else {
                ok = false;
                err_str = "Out of memory compiling Format-2 declaration.";
            }
            if (notes_c) notes_str = notes_c;
            if (needs_c) needs_str = needs_c;
            std::free(rw);
            std::free(out_c);
            std::free(notes_c);
            std::free(needs_c);
        }

        DfJWriter jw;
        jw.raw("{\"kind\":\"codeIntelCompilePreviewResult\",\"ok\":"); jw.boolean(ok);
        jw.raw(",\"relPath\":"); jw.str(rel);
        jw.raw(",\"targetPane\":"); jw.str(msg.str("targetPane", ""));
        jw.raw(",\"engineRequestPath\":"); jw.str(req);
        jw.raw(",\"changed\":"); jw.boolean(changed);
        jw.raw(",\"compiledText\":"); jw.str(compiled_txt);
        jw.raw(",\"notes\":"); jw.str(notes_str);
        jw.raw(",\"needs\":"); jw.str(needs_str);
        jw.raw(",\"error\":"); jw.str(err_str);
        jw.ch('}');
        post_phase8_json(app, jw.buf);
        return true;
    }
    if (cmd == "codeIntelSymbols") {
        ensure_code_intel_synced(app);
        int req_id = msg.integer("reqId", 0);
        std::string rel = msg.str("relPath", msg.str("file", app->open_rel_path.c_str()).c_str());
        std::string target_pane = msg.str("targetPane", "");
        std::string txt = msg.str("text", msg.str("bufferText", msg.str("content", "").c_str()).c_str());
        if (!msg.get("text") && !msg.get("bufferText") && !msg.get("content") &&
            !app->active_mod_dir.empty() && !rel.empty()) {
            std::string norm_rel;
            if (df_ui_normalize_rel_path(rel, norm_rel)) {
                df_ui_read_text_file(df_ui_join_path(app->active_mod_dir, norm_rel), txt);
            }
        }
        char *js = df_code_intel_document_symbols_json(app->code_intel, rel.c_str(), txt.c_str());
        const char *safe = (js && js[0] == '{') ? js : "{\"ok\":true,\"symbols\":[]}";
        DfJWriter jw;
        jw.raw("{\"kind\":\"codeIntelSymbolsResult\",\"reqId\":"); jw.i64(req_id);
        jw.raw(",\"relPath\":"); jw.str(rel);
        jw.raw(",\"targetPane\":"); jw.str(target_pane);
        jw.raw(",\"result\":"); jw.raw(safe);
        if (safe[0] == '{' && safe[1] != '}') { jw.ch(','); jw.raw(safe + 1); }
        else { jw.ch('}'); }
        std::free(js);
        post_phase8_json(app, jw.buf);
        return true;
    }
    if (cmd == "codeIntelSearchMod") {
        ensure_code_intel_synced(app);
        int req_id = msg.integer("reqId", 0);
        std::string q = msg.str("query", msg.str("q", "").c_str());
        std::string rep = msg.str("replace", msg.str("replacement", "").c_str());
        bool cs = msg.boolean("caseSensitive", msg.boolean("case_sensitive", false));
        bool ww = msg.boolean("wholeWord", msg.boolean("whole_word", false));
        bool rx = msg.boolean("useRegex", msg.boolean("regex", msg.boolean("use_regex", false)));
        std::string fg = msg.str("fileGlob", msg.str("glob", msg.str("file_glob", "").c_str()).c_str());
        bool apply = msg.boolean("applyReplace", msg.boolean("apply", msg.boolean("replaceAll", msg.boolean("apply_replace", false))));
        char *js = df_code_intel_search_mod_json(app->code_intel, q.c_str(), rep.c_str(),
                                                 cs ? 1 : 0, ww ? 1 : 0, rx ? 1 : 0,
                                                 fg.c_str(), apply ? 1 : 0);
        const char *safe = (js && js[0] == '{') ? js : "{\"ok\":false,\"matches\":[]}";
        size_t undo_cnt = 0;
        if (!app->active_mod_dir.empty()) df_undo_count(app->active_mod_dir.c_str(), &undo_cnt);
        DfJWriter jw;
        jw.raw("{\"kind\":\"codeIntelSearchModResult\",\"reqId\":"); jw.i64(req_id);
        jw.raw(",\"undoCount\":"); jw.u64((unsigned long long)undo_cnt);
        jw.raw(",\"result\":"); jw.raw(safe);
        if (safe[0] == '{' && safe[1] != '}') { jw.ch(','); jw.raw(safe + 1); }
        else { jw.ch('}'); }
        std::free(js);
        post_phase8_json(app, jw.buf);
        return true;
    }
    if (cmd == "codeIntelReferences") {
        ensure_code_intel_synced(app);
        int req_id = msg.integer("reqId", 0);
        std::string rel = msg.str("relPath", msg.str("file", app->open_rel_path.c_str()).c_str());
        std::string txt = msg.str("text", msg.str("bufferText", "").c_str());
        int line = msg.integer("line", 1);
        int col = msg.integer("col", 1);
        char *js = df_code_intel_find_references_json(app->code_intel, rel.c_str(), txt.c_str(), line, col);
        const char *safe = (js && js[0] == '{') ? js : "{\"ok\":false,\"references\":[]}";
        DfJWriter jw;
        jw.raw("{\"kind\":\"codeIntelReferencesResult\",\"reqId\":"); jw.i64(req_id);
        jw.raw(",\"relPath\":"); jw.str(rel);
        jw.raw(",\"result\":"); jw.raw(safe);
        if (safe[0] == '{' && safe[1] != '}') { jw.ch(','); jw.raw(safe + 1); }
        else { jw.ch('}'); }
        std::free(js);
        post_phase8_json(app, jw.buf);
        return true;
    }
    if (cmd == "codeIntelRename") {
        ensure_code_intel_synced(app);
        int req_id = msg.integer("reqId", 0);
        std::string rel = msg.str("relPath", msg.str("file", app->open_rel_path.c_str()).c_str());
        std::string txt = msg.str("text", msg.str("bufferText", "").c_str());
        int line = msg.integer("line", 1);
        int col = msg.integer("col", 1);
        std::string new_nm = msg.str("newName", msg.str("new_name", "").c_str());
        bool prev_only = msg.boolean("previewOnly", msg.boolean("preview", msg.boolean("preview_only", false)));
        char *js = df_code_intel_rename_symbol_json(app->code_intel, rel.c_str(), txt.c_str(),
                                                    line, col, new_nm.c_str(), prev_only ? 1 : 0);
        const char *safe = (js && js[0] == '{') ? js : "{\"ok\":false}";
        size_t undo_cnt = 0;
        if (!app->active_mod_dir.empty()) df_undo_count(app->active_mod_dir.c_str(), &undo_cnt);
        if (!prev_only) app->pending_bus_events.clear();
        DfJWriter jw;
        jw.raw("{\"kind\":\"codeIntelRenameResult\",\"reqId\":"); jw.i64(req_id);
        jw.raw(",\"relPath\":"); jw.str(rel);
        jw.raw(",\"undoCount\":"); jw.u64((unsigned long long)undo_cnt);
        jw.raw(",\"result\":"); jw.raw(safe);
        if (safe[0] == '{' && safe[1] != '}') { jw.ch(','); jw.raw(safe + 1); }
        else { jw.ch('}'); }
        std::free(js);
        post_phase8_json(app, jw.buf);
        return true;
    }
    if (cmd == "codeIntelFormat") {
        ensure_code_intel_synced(app);
        int req_id = msg.integer("reqId", 0);
        std::string rel = msg.str("relPath", msg.str("file", app->open_rel_path.c_str()).c_str());
        std::string target_pane = msg.str("targetPane", "");
        std::string txt = msg.str("text", msg.str("bufferText", msg.str("content", "").c_str()).c_str());
        char *js = df_code_intel_format_document_json(app->code_intel, rel.c_str(), txt.c_str());
        const char *safe = (js && js[0] == '{') ? js : "{\"ok\":false,\"changed\":false}";
        DfJWriter jw;
        jw.raw("{\"kind\":\"codeIntelFormatResult\",\"reqId\":"); jw.i64(req_id);
        jw.raw(",\"relPath\":"); jw.str(rel);
        jw.raw(",\"targetPane\":"); jw.str(target_pane);
        jw.raw(",\"result\":"); jw.raw(safe);
        if (safe[0] == '{' && safe[1] != '}') { jw.ch(','); jw.raw(safe + 1); }
        else { jw.ch('}'); }
        std::free(js);
        post_phase8_json(app, jw.buf);
        return true;
    }
    if (cmd == "codeIntelApplyFix") {
        ensure_code_intel_synced(app);
        std::string rel = msg.str("relPath", app->open_rel_path.c_str());
        std::string txt = msg.str("text", "");
        std::string fix_json = msg.str("fixJson", "");
        if (fix_json.empty()) {
            const DfJVal *fobj = msg.get("fix");
            if (fobj && fobj->type == DfJType::String) {
                fix_json = fobj->sval;
            } else if (fobj && fobj->type == DfJType::Object) {
                DfJWriter fjw;
                fjw.ch('{');
                for (size_t i = 0; i < fobj->obj.size(); i++) {
                    if (i > 0) fjw.ch(',');
                    fjw.key(fobj->obj[i].first.c_str());
                    const DfJVal &v = fobj->obj[i].second;
                    if (v.type == DfJType::String) fjw.str(v.sval);
                    else if (v.type == DfJType::Number) fjw.i64(static_cast<long long>(v.nval));
                    else if (v.type == DfJType::Bool) fjw.boolean(v.bval);
                    else fjw.raw("null");
                }
                fjw.ch('}');
                fix_json = fjw.buf;
            }
        }
        if (fix_json.empty()) fix_json = "{}";

        df_diag_list_t dl;
        df_diag_list_init(&dl);
        char *patched_c = df_code_intel_apply_fix_json(app->code_intel, rel.c_str(), txt.c_str(), fix_json.c_str(), &dl);
        df_diag_list_free(&dl);

        std::string final_txt = patched_c ? std::string(patched_c) : std::string();
        bool applied = (patched_c != nullptr && final_txt != txt);
        std::free(patched_c);

        if (!applied) {
            std::string fb;
            if (apply_fix_fallback(rel, txt, fix_json, fb) && fb != txt) {
                final_txt = fb;
                applied = true;
            } else if (final_txt.empty()) {
                final_txt = txt;
            }
        }

        bool saved = false;
        size_t undo_cnt = 0;
        if (applied && msg.boolean("save", false) && !app->active_mod_dir.empty()) {
            std::string norm_rel;
            if (df_ui_normalize_rel_path(rel, norm_rel)) {
                std::string rel_win = norm_rel;
                for (char &c : rel_win) if (c == '/') c = '\\';
                df_diag_list_t wdl;
                df_diag_list_init(&wdl);
                int wok = df_coedit_write_transactional(app->bus, app->active_mod_dir.c_str(), rel_win.c_str(),
                                                        reinterpret_cast<const unsigned char *>(final_txt.data()),
                                                        final_txt.size(), "codeintel-quickfix", &wdl);
                if (!wok) {
                    df_undo_record_write(app->active_mod_dir.c_str(), rel_win.c_str(),
                                         reinterpret_cast<const unsigned char *>(final_txt.data()),
                                         final_txt.size(), "codeintel-quickfix", &wdl);
                    wok = df_ui_write_file_atomic(df_ui_join_path(app->active_mod_dir, rel_win),
                                                  final_txt.data(), final_txt.size()) ? 1 : 0;
                }
                df_diag_list_free(&wdl);
                saved = (wok != 0);
                if (saved && app->code_intel) {
                    df_code_intel_notify_file_changed(app->code_intel, norm_rel.c_str());
                }
            }
        }
        if (!app->active_mod_dir.empty()) {
            df_undo_count(app->active_mod_dir.c_str(), &undo_cnt);
        }

        DfJWriter jw;
        jw.raw("{\"kind\":\"codeIntelFixApplied\",\"ok\":"); jw.boolean(applied);
        jw.raw(",\"saved\":"); jw.boolean(saved);
        jw.raw(",\"relPath\":"); jw.str(rel);
        jw.raw(",\"undoCount\":"); jw.u64(static_cast<unsigned long long>(undo_cnt));
        jw.raw(",\"newText\":"); jw.str(final_txt);
        jw.ch('}');
        post_phase8_json(app, jw.buf);
        return true;
    }
    if (cmd == "frontierDispatch") {
        int req_id = msg.integer("reqId", 0);
        std::string studio = msg.str("studio", "");
        std::string action = msg.str("action", "list");
        std::string payload = msg.str("payloadJson", "{}");
        df_diag_list_t dl;
        df_diag_list_init(&dl);
        char *res = df_frontier_dispatch_json(&app->core, app->active_mod_dir.c_str(),
                                              studio.c_str(), action.c_str(), payload.c_str(), &dl);
        df_diag_list_free(&dl);
        DfJWriter jw;
        jw.raw("{\"kind\":\"frontierResult\",\"reqId\":"); jw.i64(req_id);
        jw.raw(",\"studio\":"); jw.str(studio);
        jw.raw(",\"action\":"); jw.str(action);
        jw.raw(",\"result\":"); jw.raw((res && res[0]) ? res : "{\"ok\":false}");
        jw.ch('}');
        std::free(res);
        post_phase8_json(app, jw.buf);
        return true;
    }
    if (cmd == "deepTuneDispatch") {
        int req_id = msg.integer("reqId", 0);
        std::string domain = msg.str("domain", "");
        std::string action = msg.str("action", "inspect");
        std::string payload = msg.str("payloadJson", "{}");
        df_diag_list_t dl;
        df_diag_list_init(&dl);
        char *res = nullptr;
        int ok = df_deep_tune_dispatch_json(&app->core, app->bus, app->active_mod_dir.c_str(),
                                            domain.c_str(), action.c_str(), payload.c_str(), &res, &dl);
        df_diag_list_free(&dl);
        DfJWriter jw;
        jw.raw("{\"kind\":\"deepTuneResult\",\"reqId\":"); jw.i64(req_id);
        jw.raw(",\"ok\":"); jw.boolean(ok != 0);
        jw.raw(",\"domain\":"); jw.str(domain);
        jw.raw(",\"action\":"); jw.str(action);
        jw.raw(",\"result\":"); jw.raw((res && res[0]) ? res : "{\"ok\":false}");
        jw.ch('}');
        std::free(res);
        post_phase8_json(app, jw.buf);
        return true;
    }
    if (cmd == "inspectUnitCatalog") {
        int req_id = msg.integer("reqId", 0);
        bool compute_hashes = msg.boolean("computeHashes", false);
        char *uc = nullptr;
        if (!app->active_mod_dir.empty()) {
            df_diag_list_t udl;
            df_diag_list_init(&udl);
            uc = df_core_inspect_unit_assets_json(&app->core, app->active_mod_dir.c_str(),
                                                  compute_hashes ? 1 : 0, &udl);
            df_diag_list_free(&udl);
        }
        DfJWriter jw;
        jw.raw("{\"kind\":\"unitCatalogResult\",\"reqId\":"); jw.i64(req_id);
        jw.raw(",\"computeHashes\":"); jw.boolean(compute_hashes);
        jw.raw(",\"catalog\":");
        jw.raw((uc && uc[0]) ? uc : "{\"ok\":true,\"unitCount\":0,\"unreferencedCount\":0,\"units\":[],\"unreferencedFiles\":[],\"fileReasons\":{}}");
        jw.ch('}');
        std::free(uc);
        post_phase8_json(app, jw.buf);
        return true;
    }
    return false;
}
