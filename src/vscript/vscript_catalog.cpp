/* vscript_catalog.cpp -- Schema-driven visual node catalog for Doomforge visual scripting:
 * every engine Lua API row under third_party/snapmap_format/src/sdk/api/**.json (fields,
 * methods, globals and on.* hooks), every SDK kit module function from
 * src/sdk/lua/kit_types.json, and the built-in structural Event / Branch / Math / Vec3 /
 * Co-op / SnapMap / Custom Lua nodes. Falls back to a compact embedded table on
 * standalone dist/ runs without third_party/. The parsed catalog and its serialized node
 * fragments are cached for the life of the process.
 * Also hosts the shared path, JSON, tracked-write, 3-way merge, Lua-check and source-map
 * helpers used by the logic, state-machine and timeline compilers.
 * Pure 7-bit ASCII.
 */
#define WIN32_LEAN_AND_MEAN
#include <windows.h>

#include "vscript_internal.h"
#include "../sim/df_sim.h"
#include "../common/snapmap_lua_catalog.gen.inc"

extern "C" {
#include "lua.h"
#include "lauxlib.h"
}

#include <algorithm>
#include <cctype>
#include <cmath>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <mutex>
#include <set>

namespace dfvs {

/* =====================================================================
 * Generic helpers
 * ===================================================================== */

double now_ms()
{
    static LARGE_INTEGER freq = { 0 };
    LARGE_INTEGER t;
    if (freq.QuadPart == 0) QueryPerformanceFrequency(&freq);
    QueryPerformanceCounter(&t);
    return (double)t.QuadPart * 1000.0 / (double)freq.QuadPart;
}

std::string lower(const std::string &s)
{
    std::string o(s);
    for (auto &c : o) c = (char)tolower((unsigned char)c);
    return o;
}

bool ends_with_ci(const std::string &s, const std::string &suffix)
{
    if (suffix.size() > s.size()) return false;
    return _stricmp(s.c_str() + (s.size() - suffix.size()), suffix.c_str()) == 0;
}

bool starts_with(const std::string &s, const std::string &prefix)
{
    return s.size() >= prefix.size() && s.compare(0, prefix.size(), prefix) == 0;
}

std::string trim(const std::string &s)
{
    size_t a = 0, b = s.size();
    while (a < b && isspace((unsigned char)s[a])) a++;
    while (b > a && isspace((unsigned char)s[b - 1])) b--;
    return s.substr(a, b - a);
}

std::string ident(const std::string &s)
{
    std::string o;
    for (char c : s) {
        if (isalnum((unsigned char)c) || c == '_') o += c;
        else o += '_';
    }
    if (o.empty() || isdigit((unsigned char)o[0])) o = "_" + o;
    static const char *const kw[] = {
        "and", "break", "do", "else", "elseif", "end", "false", "for", "function", "goto", "if",
        "in", "local", "nil", "not", "or", "repeat", "return", "then", "true", "until", "while"
    };
    for (const char *k : kw) {
        if (o == k) return o + "_";
    }
    return o;
}

std::string lua_quote(const std::string &s)
{
    std::string o = "\"";
    for (unsigned char c : s) {
        switch (c) {
        case '\\': o += "\\\\"; break;
        case '"': o += "\\\""; break;
        case '\n': o += "\\n"; break;
        case '\r': o += "\\r"; break;
        case '\t': o += "\\t"; break;
        default:
            if (c < 0x20 || c >= 0x7f) {
                char b[8];
                snprintf(b, sizeof(b), "\\%03u", (unsigned)c);
                o += b;
            } else {
                o += (char)c;
            }
        }
    }
    o += "\"";
    return o;
}

std::string fmt_num(double v)
{
    char b[64];
    if (std::isfinite(v) && v == std::floor(v) && std::fabs(v) < 1e15) {
        snprintf(b, sizeof(b), "%lld", (long long)v);
    } else if (!std::isfinite(v)) {
        return v > 0 ? "math.huge" : (v < 0 ? "-math.huge" : "0");
    } else {
        snprintf(b, sizeof(b), "%.6g", v);
    }
    return b;
}

std::string humanize(const std::string &s)
{
    std::string o;
    bool up = true;
    for (char c : s) {
        if (c == '_' || c == '.' || c == ':') {
            o += ' ';
            up = true;
        } else if (up) {
            o += (char)toupper((unsigned char)c);
            up = false;
        } else {
            o += c;
        }
    }
    return o;
}

std::vector<std::string> split_lines(const std::string &s)
{
    std::vector<std::string> out;
    size_t p = 0;
    while (p <= s.size()) {
        size_t e = s.find('\n', p);
        if (e == std::string::npos) {
            if (p < s.size()) out.push_back(s.substr(p));
            break;
        }
        std::string l = s.substr(p, e - p);
        if (!l.empty() && l.back() == '\r') l.pop_back();
        out.push_back(l);
        p = e + 1;
    }
    return out;
}

std::string to_backslash(std::string s)
{
    for (auto &c : s) if (c == '/') c = '\\';
    return s;
}

std::string to_forward(std::string s)
{
    for (auto &c : s) if (c == '\\') c = '/';
    return s;
}

std::string path_join(const std::string &a, const std::string &b)
{
    if (a.empty()) return to_backslash(b);
    std::string o = to_backslash(a);
    if (o.back() != '\\') o += '\\';
    std::string bb = to_backslash(b);
    while (!bb.empty() && bb[0] == '\\') bb.erase(0, 1);
    return o + bb;
}

std::string mod_dir_from_doc(const std::string &doc_path)
{
    std::string p = to_backslash(doc_path);
    std::string lp = lower(p);
    size_t at = lp.rfind("\\.studio\\");
    if (at == std::string::npos) return std::string();
    return p.substr(0, at);
}

std::string rel_from_mod(const std::string &mod_dir, const std::string &full)
{
    std::string m = to_backslash(mod_dir);
    std::string f = to_backslash(full);
    if (!m.empty() && m.back() != '\\') m += '\\';
    if (f.size() > m.size() && _strnicmp(f.c_str(), m.c_str(), m.size()) == 0) {
        return to_forward(f.substr(m.size()));
    }
    return to_forward(f);
}

std::string file_stem(const std::string &path)
{
    std::string p = to_forward(path);
    size_t sl = p.rfind('/');
    std::string base = sl == std::string::npos ? p : p.substr(sl + 1);
    size_t dot = base.find('.');
    return dot == std::string::npos ? base : base.substr(0, dot);
}

bool read_text(const std::string &path, std::string &out)
{
    unsigned char *bytes = nullptr;
    size_t len = 0;
    out.clear();
    if (!df_cli_read_file(path.c_str(), &bytes, &len) || !bytes) return false;
    size_t off = (len >= 3 && bytes[0] == 0xEF && bytes[1] == 0xBB && bytes[2] == 0xBF) ? 3 : 0;
    out.assign((const char *)bytes + off, len - off);
    free(bytes);
    return true;
}

bool file_exists(const std::string &path) { return df_cli_file_exists(path.c_str()) != 0; }
bool dir_exists(const std::string &path) { return df_cli_dir_exists(path.c_str()) != 0; }

std::vector<std::string> list_files(const std::string &dir, const std::string &suffix)
{
    std::vector<std::string> out;
    WIN32_FIND_DATAA fd;
    std::string pat = path_join(dir, "*");
    HANDLE h = FindFirstFileA(pat.c_str(), &fd);
    if (h == INVALID_HANDLE_VALUE) return out;
    do {
        if (fd.dwFileAttributes & FILE_ATTRIBUTE_DIRECTORY) continue;
        std::string n = fd.cFileName;
        if (suffix.empty() || ends_with_ci(n, suffix)) out.push_back(n);
    } while (FindNextFileA(h, &fd));
    FindClose(h);
    std::sort(out.begin(), out.end());
    return out;
}

void diag(df_diag_list_t *d, df_severity_t sev, const char *code, const std::string &file, int line,
          const std::string &msg)
{
    if (!d) return;
    df_diag_add(d, 0, sev, code, file.c_str(), line, msg.c_str());
}

void copy_cstr(char *dst, size_t cap, const std::string &src)
{
    if (!dst || cap == 0) return;
    size_t n = src.size() < cap - 1 ? src.size() : cap - 1;
    memcpy(dst, src.data(), n);
    dst[n] = '\0';
}

/* ---------------- JSON ---------------- */

bool JDoc::parse(const std::string &text)
{
    char err[256] = {0};
    if (root) df_json_free(root);
    root = df_json_parse(text.c_str(), text.size(), err, sizeof(err));
    error = err;
    return root != nullptr;
}

const df_jval_t *jget(const df_jval_t *o, const char *k) { return df_json_get(o, k); }

std::string jstr(const df_jval_t *o, const char *k, const std::string &def)
{
    const df_jval_t *v = df_json_get(o, k);
    if (!v) return def;
    if (v->type == DF_JSON_STRING) return v->sval ? std::string(v->sval, v->slen) : def;
    if (v->type == DF_JSON_NUMBER || v->type == DF_JSON_BOOL) return jscalar_text(v);
    return def;
}

double jnum(const df_jval_t *o, const char *k, double def)
{
    const df_jval_t *v = df_json_get(o, k);
    if (!v) return def;
    if (v->type == DF_JSON_NUMBER) return v->is_int ? (double)v->ival : v->nval;
    if (v->type == DF_JSON_STRING && v->sval) {
        char *e = nullptr;
        double d = strtod(v->sval, &e);
        if (e && e != v->sval) return d;
    }
    if (v->type == DF_JSON_BOOL) return v->bval ? 1.0 : 0.0;
    return def;
}

bool jbool(const df_jval_t *o, const char *k, bool def)
{
    const df_jval_t *v = df_json_get(o, k);
    if (!v) return def;
    if (v->type == DF_JSON_BOOL) return v->bval != 0;
    if (v->type == DF_JSON_NUMBER) return (v->is_int ? v->ival != 0 : v->nval != 0.0);
    if (v->type == DF_JSON_STRING && v->sval) {
        return _stricmp(v->sval, "true") == 0 || _stricmp(v->sval, "yes") == 0 || strcmp(v->sval, "1") == 0;
    }
    return def;
}

bool jhas(const df_jval_t *o, const char *k) { return df_json_get(o, k) != nullptr; }

size_t jcount(const df_jval_t *a)
{
    if (!a || (a->type != DF_JSON_ARRAY && a->type != DF_JSON_OBJECT)) return 0;
    return a->count;
}

const df_jval_t *jitem(const df_jval_t *a, size_t i)
{
    if (!a || a->type != DF_JSON_ARRAY || i >= a->count) return nullptr;
    return a->items[i];
}

std::string jscalar_text(const df_jval_t *v)
{
    if (!v) return std::string();
    if (v->type == DF_JSON_STRING) return v->sval ? std::string(v->sval, v->slen) : std::string();
    if (v->type == DF_JSON_BOOL) return v->bval ? "true" : "false";
    if (v->type == DF_JSON_NUMBER) return v->is_int ? std::to_string((long long)v->ival) : fmt_num(v->nval);
    if (v->type == DF_JSON_NULL) return std::string();
    df_jbuf_t b;
    df_jbuf_init(&b);
    df_json_serialize(v, &b, 0, 0);
    std::string o = b.p ? b.p : "";
    df_jbuf_free(&b);
    return o;
}

std::string json_str(const std::string &s)
{
    df_jbuf_t b;
    df_jbuf_init(&b);
    df_jbuf_str_n(&b, s.data(), s.size());
    std::string o = b.p ? b.p : "\"\"";
    df_jbuf_free(&b);
    return o;
}

std::string diags_json_fields(const df_diag_list_t *d)
{
    df_jbuf_t b;
    df_jbuf_init(&b);
    df_jbuf_append_diag_fields(&b, d);
    std::string o = b.p ? b.p : "";
    df_jbuf_free(&b);
    return o;
}

/* ---------------- Tracked writes & merge ---------------- */

bool write_tracked(const std::string &mod_dir, const std::string &rel, const std::string &text,
                   const char *actor, df_diag_list_t *diags)
{
    std::string full = path_join(mod_dir, rel);
    std::string existing;
    if (read_text(full, existing) && existing == text) return true;
    df_cli_ensure_parent_dir(full.c_str());
    return df_undo_record_write(mod_dir.c_str(), to_backslash(rel).c_str(),
                                (const unsigned char *)text.data(), text.size(),
                                actor ? actor : "vscript", diags) != 0;
}

MergeResult merge_decl_text(const std::string &mod_dir, const std::string &rel,
                            const std::string &base_or_disk, const std::string &theirs,
                            const std::string &disk, bool disk_exists, bool have_base,
                            const std::string &theirs_from_disk, const char *actor, df_diag_list_t *diags)
{
    MergeResult r;
    std::string rel_bs = to_backslash(rel);
    if (!disk_exists) {
        r.created = true;
        r.merged = theirs;
    } else {
        char *merged = nullptr;
        int conflicts = 0;
        df_diag_list_t md;
        df_diag_list_init(&md);
        int ok = df_cst_merge_3way(have_base ? base_or_disk.c_str() : disk.c_str(), theirs.c_str(),
                                   disk.c_str(), &merged, &conflicts, &md);
        df_diag_list_free(&md);
        if (ok && merged && conflicts == 0) {
            r.merged = merged;
        } else {
            /* Structural merge could not reconcile the author's copy with the regenerated
             * baseline: re-derive the patch directly from the author's disk text, which
             * only rewrites generator-owned lines and keeps every author comment. */
            r.used_fallback = true;
            r.conflicts = conflicts;
            r.merged = theirs_from_disk;
            diag(diags, DF_SEV_WARNING, "VS_MERGE_FALLBACK", to_forward(rel), 0,
                 "3-way CST merge could not reconcile author edits with the regenerated baseline; "
                 "applied the generator patch directly to the author's copy.");
        }
        free(merged);
    }
    if (!write_tracked(mod_dir, rel, r.merged, actor, diags)) return r;
    df_diag_list_t ld;
    df_diag_list_init(&ld);
    df_ledger_record_cooked_text(mod_dir.c_str(), rel_bs.c_str(), r.merged.c_str(), &ld);
    df_diag_list_free(&ld);
    r.ok = true;
    return r;
}

bool lua_syntax_ok(const std::string &text, const std::string &chunk, std::string &err, int &err_line)
{
    err.clear();
    err_line = 0;
    lua_State *L = luaL_newstate();
    if (!L) {
        err = "could not allocate Lua state";
        return false;
    }
    std::string name = "=" + chunk;
    int rc = luaL_loadbufferx(L, text.data(), text.size(), name.c_str(), "t");
    if (rc != LUA_OK) {
        const char *m = lua_tostring(L, -1);
        err = m ? m : "syntax error";
        size_t c1 = err.find(':');
        if (c1 != std::string::npos) {
            size_t c2 = err.find(':', c1 + 1);
            if (c2 != std::string::npos) err_line = atoi(err.substr(c1 + 1, c2 - c1 - 1).c_str());
        }
    }
    lua_close(L);
    return rc == LUA_OK;
}

bool run_coop_sim(df_core_ctx_t *core, const std::string &mod_dir, std::string &first_error)
{
    df_sim_opts_t opts;
    df_sim_report_t rep;
    df_diag_list_t sd;
    memset(&opts, 0, sizeof(opts));
    memset(&rep, 0, sizeof(rep));
    opts.ticks = 90;
    opts.coop_peers = 2;
    opts.packet_loss_pct = 10;
    opts.reorder_pct = 15;
    opts.seed = 0xDFC00902u;
    df_diag_list_init(&sd);
    int passed = df_sim_mod(core, mod_dir.c_str(), &opts, &rep, &sd);
    first_error.clear();
    for (size_t i = 0; i < sd.count; i++) {
        if (sd.items[i].severity == DF_SEV_ERROR) {
            first_error = std::string(sd.items[i].code ? sd.items[i].code : "") + ": " +
                          (sd.items[i].message ? sd.items[i].message : "");
            break;
        }
    }
    df_diag_list_free(&sd);
    return passed != 0 && rep.passed != 0;
}

/* ---------------- Lua writer ---------------- */

void LuaWriter::line(const std::string &s)
{
    if (s.empty()) {
        lines_.push_back(std::string());
        return;
    }
    lines_.push_back(std::string((size_t)depth_ * 4, ' ') + s);
}

void LuaWriter::blank() { lines_.push_back(std::string()); }

size_t LuaWriter::begin_node(const std::string &id)
{
    NodeRange r;
    r.id = id;
    line("-- @df:node " + id);
    r.start_line = (int)lines_.size();
    ranges_.push_back(r);
    return ranges_.size() - 1;
}

void LuaWriter::end_node(size_t token)
{
    if (token < ranges_.size()) ranges_[token].end_line = (int)lines_.size();
}

std::string LuaWriter::text() const
{
    std::string o;
    for (const auto &l : lines_) {
        o += l;
        o += "\n";
    }
    return o;
}

std::string sourcemap_json(const std::string &source_rel, const std::string &output_rel,
                           const std::string &kind, const std::vector<NodeRange> &ranges)
{
    std::map<int, std::string> line_owner;
    std::map<std::string, std::pair<int, int>> first;
    std::map<std::string, std::vector<std::pair<int, int>>> all;
    for (const auto &r : ranges) {
        if (!first.count(r.id)) first[r.id] = std::make_pair(r.start_line, r.end_line);
        all[r.id].push_back(std::make_pair(r.start_line, r.end_line));
        for (int l = r.start_line; l <= r.end_line; l++) line_owner[l] = r.id;
    }
    std::string o = "{\n  \"schema\": \"doomforge.vscript.sourcemap/1\",\n  \"kind\": " + json_str(kind) +
                    ",\n  \"source\": " + json_str(source_rel) + ",\n  \"output\": " + json_str(output_rel) +
                    ",\n  \"nodes\": {";
    bool firstn = true;
    for (const auto &kv : first) {
        o += firstn ? "\n" : ",\n";
        firstn = false;
        o += "    " + json_str(kv.first) + ": { \"start_line\": " + std::to_string(kv.second.first) +
             ", \"end_line\": " + std::to_string(kv.second.second);
        const auto &rs = all[kv.first];
        if (rs.size() > 1) {
            o += ", \"ranges\": [";
            for (size_t i = 0; i < rs.size(); i++) {
                if (i) o += ", ";
                o += "[" + std::to_string(rs[i].first) + ", " + std::to_string(rs[i].second) + "]";
            }
            o += "]";
        }
        o += " }";
    }
    o += firstn ? "},\n" : "\n  },\n";
    o += "  \"lines\": {";
    bool firstl = true;
    for (const auto &kv : line_owner) {
        o += firstl ? "\n" : ",\n";
        firstl = false;
        o += "    \"" + std::to_string(kv.first) + "\": " + json_str(kv.second);
    }
    o += firstl ? "}\n}\n" : "\n  }\n}\n";
    return o;
}

bool output_is_ours(const std::string &mod_dir, const std::string &rel, df_diag_list_t *diags)
{
    std::string text;
    if (!read_text(path_join(mod_dir, rel), text)) return true;
    if (text.find("-- @df:generated") != std::string::npos) return true;
    diag(diags, DF_SEV_ERROR, "VS_OUTPUT_HAND_AUTHORED", rel, 1,
         "Refusing to overwrite hand-authored Lua '" + rel +
         "' (no '-- @df:generated' marker); set the document's \"output\" to a new script path.");
    return false;
}

/* =====================================================================
 * Catalog
 * ===================================================================== */

const PinDef *NodeDef::find_input(const std::string &n) const
{
    for (const auto &p : inputs) if (p.name == n) return &p;
    return nullptr;
}

const PinDef *NodeDef::find_output(const std::string &n) const
{
    for (const auto &p : outputs) if (p.name == n) return &p;
    return nullptr;
}

bool NodeDef::has_exec_out(const std::string &n) const
{
    for (const auto &e : exec_outs) if (e == n) return true;
    return false;
}

struct ToneIcon {
    const char *id;
    const char *label;
    const char *tone;
    const char *icon;
};

static const ToneIcon k_categories[] = {
    { "event",   "Events",          "gold",   "zap" },
    { "flow",    "Branch & Filter", "teal",   "git-branch" },
    { "math",    "Math",            "blue",   "sigma" },
    { "vec3",    "Vectors",         "green",  "move-3d" },
    { "net",     "Co-op Net",       "teal",   "network" },
    { "snapmap", "SnapMap",         "module", "layers" },
    { "lua",     "Custom Lua",      "blue",   "code" },
    { "ai",      "AI",              "rust",   "skull" },
    { "anim",    "Animation",       "green",  "circle-play" },
    { "audio",   "Audio",           "teal",   "volume-2" },
    { "core",    "Core",            "blue",   "braces" },
    { "entity",  "Entity",          "rust",   "box" },
    { "game",    "Game Rules",      "gold",   "flag" },
    { "physics", "Physics",         "teal",   "shield" },
    { "player",  "Player",          "gold",   "user" },
    { "render",  "Render & FX",     "violet", "sparkles" },
    { "ui",      "HUD & UI",        "blue",   "layout-dashboard" },
    { "weapon",  "Weapon",          "rust",   "crosshair" },
    { "kit",     "SDK Kits",        "module", "package" }
};

static const ToneIcon *category_style(const std::string &id)
{
    for (const auto &c : k_categories) if (id == c.id) return &c;
    return &k_categories[10]; /* core */
}

struct KitStyle {
    const char *name;
    const char *tone;
    const char *icon;
    const char *realm;
};

static const KitStyle k_kit_styles[] = {
    { "campaign",         "gold",   "map",              "server" },
    { "combat",           "rust",   "swords",           "server" },
    { "enemy",            "rust",   "skull",            "server" },
    { "enemy_archetype",  "rust",   "skull",            "server" },
    { "enemy_locomotion", "rust",   "footprints",       "server" },
    { "enemy_phase",      "rust",   "heart-pulse",      "server" },
    { "enemy_placement",  "module", "layers",           "server" },
    { "enemy_probe",      "rust",   "activity",         "server" },
    { "enemy_snapmap",    "module", "layers",           "server" },
    { "enemy_status",     "rust",   "activity",         "server" },
    { "enemy_target",     "rust",   "target",           "server" },
    { "enemy_weapon",     "rust",   "crosshair",        "server" },
    { "hud",              "blue",   "layout-dashboard", "client" },
    { "player",           "gold",   "user",             "shared" },
    { "weapon",           "rust",   "crosshair",        "server" },
    { "world",            "module", "globe",            "server" }
};

static const KitStyle &kit_style(const std::string &name)
{
    for (const auto &k : k_kit_styles) if (name == k.name) return k;
    static const KitStyle def = { "", "module", "package", "shared" };
    return def;
}

/* ---------------- Type mapping ---------------- */

static bool asset_hint(const std::string &arg)
{
    static const char *const hints[] = {
        "definition", "def", "decl", "entitydef", "material", "shader", "sound", "projectile",
        "model", "path", "fx", "skin", "anim", "animation", "weapon", "item", "damage", "image"
    };
    std::string a = lower(arg);
    for (const char *h : hints) if (a == h) return true;
    return false;
}

static std::vector<std::string> split_top(const std::string &s, char sep)
{
    std::vector<std::string> out;
    int depth = 0;
    std::string cur;
    for (char c : s) {
        if (c == '(' || c == '<' || c == '{' || c == '[') depth++;
        else if (c == ')' || c == '>' || c == '}' || c == ']') depth--;
        if (c == sep && depth == 0) {
            out.push_back(cur);
            cur.clear();
        } else {
            cur += c;
        }
    }
    out.push_back(cur);
    return out;
}

static std::string map_one_type(const std::string &raw, const std::string &arg)
{
    std::string t = trim(raw);
    if (!t.empty() && t.back() == '?') t.pop_back();
    if (t.empty()) return "any";
    bool cap = isupper((unsigned char)t[0]) != 0;
    std::string l = lower(t);
    if (starts_with(l, "fun(") || l == "function") return "callback";
    if (l == "nil") return "";
    if (l.find("[]") != std::string::npos || starts_with(l, "table")) return "table";
    if (starts_with(l, "enum:")) return "string";
    if (l == "number" || l == "integer") return "number";
    if (l == "boolean") return "boolean";
    if (l == "string") return asset_hint(arg) ? "asset" : "string";
    if (l == "game_name" || l == "gamename" || l == "decl") return "asset";
    if (l == "vec3" || l == "worldpoint") return "vec3";
    if (l == "player") return "player";
    static const char *const ents[] = {
        "entity", "ai", "actor", "projectile", "trigger", "light", "sound", "weapon", "item", "node",
        "mover", "camera", "prop", "door", "handle", "status_effect", "pickup", "volume"
    };
    for (const char *e : ents) if (l == e) return "entity";
    if (l == "any" || l == "peer" || l == "...") return "any";
    if (l == "angles" || l == "color" || l == "usercmd") return "table";
    if (cap) return "table";
    return "any";
}

std::string map_api_type(const std::string &raw, const std::string &arg_name)
{
    std::set<std::string> kinds;
    for (const auto &part : split_top(raw, '|')) {
        std::string m = map_one_type(part, arg_name);
        if (!m.empty()) kinds.insert(m);
    }
    if (kinds.empty()) return "any";
    if (kinds.count("callback")) return "callback";
    if (kinds.size() == 1) return *kinds.begin();
    if (kinds.size() == 2 && kinds.count("entity") && kinds.count("player")) return "entity";
    bool all_text = true;
    for (const auto &k : kinds) if (k != "string" && k != "asset") all_text = false;
    if (all_text) return "asset";
    return "any";
}

bool types_compatible(const std::string &from, const std::string &to)
{
    if (from == "exec" || to == "exec") return from == to;
    if (from == to) return true;
    if (from == "any" || to == "any") return true;
    if (from == "player" && to == "entity") return true;
    if ((from == "string" && to == "asset") || (from == "asset" && to == "string")) return true;
    return false;
}

/* ---------------- Pure-call heuristics ---------------- */

static bool is_mutating_verb(const std::string &name)
{
    std::string n = name;
    size_t d = n.find_last_of(".:");
    if (d != std::string::npos) n = n.substr(d + 1);
    static const char *const verbs[] = {
        "set", "add", "remove", "damage", "kill", "give", "take", "use", "spawn", "fire", "launch",
        "play", "stop", "start", "send", "apply", "clear", "reset", "enable", "disable", "wake",
        "sleep", "explode", "detonate", "equip", "trigger", "cancel", "register", "unregister",
        "request", "block", "push", "pop", "emit", "post", "say", "print", "warn", "destroy",
        "teleport", "respawn", "force", "hide", "show", "open", "close", "toggle", "attach",
        "detach", "bind", "unbind", "write", "run", "wait", "after", "every", "on", "unhook",
        "steer", "face", "pursue", "move", "aim", "laser", "recoil", "configure", "drop", "throw",
        "refill", "grant", "revoke", "mark", "begin", "end", "sync", "speak", "draw", "flash",
        "shake", "fade", "notify", "unlock", "lock", "save", "load", "restore", "transition",
        "checkpoint", "publish", "suppress", "unsuppress", "glow", "tint", "place", "release",
        "own", "disown", "install", "extend", "dodge", "swing", "spawn_fx", "broadcast"
    };
    for (const char *v : verbs) {
        size_t vl = strlen(v);
        if (n == v) return true;
        if (n.size() > vl && n.compare(0, vl, v) == 0 && n[vl] == '_') return true;
    }
    return false;
}

static bool is_cheatkeep_name(const std::string &name)
{
    std::string n = lower(name);
    size_t d = n.find_last_of(".:");
    if (d != std::string::npos) n = n.substr(d + 1);
    if (n == "give_weapon" || n == "take_weapon" || n == "remove_weapon" || n == "set_loadout") return true;
    if (n.find("ammo") == std::string::npos) return false;
    return starts_with(n, "set_") || starts_with(n, "add_") || starts_with(n, "give_") ||
           starts_with(n, "take_") || starts_with(n, "refill") || starts_with(n, "grant_");
}

/* ---------------- Node JSON ---------------- */

static void append_pins_json(df_jbuf_t *b, const std::vector<PinDef> &pins,
                             bool prepend_exec_in, const std::vector<std::string> *exec_outs)
{
    df_jbuf_raw(b, "[");
    bool first = true;
    if (prepend_exec_in) {
        df_jbuf_raw(b, "{\"id\":\"exec_in\",\"name\":\"Exec\",\"type\":\"exec\",\"optional\":false}");
        first = false;
    }
    if (exec_outs) {
        for (const auto &eo : *exec_outs) {
            if (!first) df_jbuf_raw(b, ",");
            first = false;
            std::string pid = (eo == "exec") ? "exec_out" : eo;
            std::string pname = (eo == "exec") ? "Exec" : humanize(eo);
            df_jbuf_raw(b, "{\"id\":");
            df_jbuf_str(b, pid.c_str());
            df_jbuf_raw(b, ",\"name\":");
            df_jbuf_str(b, pname.c_str());
            df_jbuf_raw(b, ",\"type\":\"exec\",\"optional\":false}");
        }
    }
    for (size_t i = 0; i < pins.size(); i++) {
        if (!first) df_jbuf_raw(b, ",");
        first = false;
        df_jbuf_raw(b, "{\"id\":");
        df_jbuf_str(b, pins[i].name.c_str());
        df_jbuf_raw(b, ",\"name\":");
        df_jbuf_str(b, pins[i].name.c_str());
        df_jbuf_raw(b, ",\"type\":");
        df_jbuf_str(b, pins[i].type.c_str());
        df_jbuf_raw(b, ",\"optional\":");
        df_jbuf_bool(b, pins[i].optional ? 1 : 0);
        df_jbuf_raw(b, "}");
    }
    df_jbuf_raw(b, "]");
}

static std::string node_json(const NodeDef &n)
{
    df_jbuf_t b;
    df_jbuf_init(&b);
    df_jbuf_raw(&b, "{\"id\":");
    df_jbuf_str(&b, n.id.c_str());
    df_jbuf_raw(&b, ",\"name\":");
    df_jbuf_str(&b, n.title.c_str());
    df_jbuf_raw(&b, ",\"title\":");
    df_jbuf_str(&b, n.title.c_str());
    df_jbuf_raw(&b, ",\"category\":");
    df_jbuf_str(&b, n.category.c_str());
    df_jbuf_raw(&b, ",\"domain\":");
    df_jbuf_str(&b, n.category.c_str());
    df_jbuf_raw(&b, ",\"kind\":");
    df_jbuf_str(&b, n.kind.c_str());
    df_jbuf_raw(&b, ",\"realm\":");
    df_jbuf_str(&b, n.realm.c_str());
    df_jbuf_raw(&b, ",\"client_callable\":");
    df_jbuf_bool(&b, n.client_callable ? 1 : 0);
    df_jbuf_raw(&b, ",\"tone\":");
    df_jbuf_str(&b, n.tone.c_str());
    df_jbuf_raw(&b, ",\"icon\":");
    df_jbuf_str(&b, n.icon.c_str());
    df_jbuf_raw(&b, ",\"form\":");
    df_jbuf_str(&b, n.form.c_str());
    if (!n.call.empty()) {
        df_jbuf_raw(&b, ",\"call\":");
        df_jbuf_str(&b, n.call.c_str());
    }
    if (!n.on.empty()) {
        df_jbuf_raw(&b, ",\"on\":");
        df_jbuf_str(&b, n.on.c_str());
    }
    if (!n.kit.empty()) {
        df_jbuf_raw(&b, ",\"kit\":");
        df_jbuf_str(&b, n.kit.c_str());
    }
    if (n.cheatkeep) df_jbuf_raw(&b, ",\"cheatkeep\":true");
    df_jbuf_raw(&b, ",\"exec_in\":");
    df_jbuf_bool(&b, n.exec_in ? 1 : 0);
    df_jbuf_raw(&b, ",\"exec_outs\":[");
    for (size_t i = 0; i < n.exec_outs.size(); i++) {
        if (i) df_jbuf_raw(&b, ",");
        df_jbuf_str(&b, n.exec_outs[i].c_str());
    }
    df_jbuf_raw(&b, "],\"inputs\":");
    append_pins_json(&b, n.inputs, n.exec_in, nullptr);
    df_jbuf_raw(&b, ",\"outputs\":");
    append_pins_json(&b, n.outputs, false, &n.exec_outs);
    df_jbuf_raw(&b, ",\"doc\":");
    df_jbuf_str(&b, n.doc.c_str());
    df_jbuf_raw(&b, "}");
    std::string o = b.p ? b.p : "{}";
    df_jbuf_free(&b);
    return o;
}

/* ---------------- Builders ---------------- */

static PinDef pin(const std::string &name, const std::string &type, bool optional = false,
                  const std::string &doc = std::string())
{
    PinDef p;
    p.name = name;
    p.type = type;
    p.optional = optional;
    p.doc = doc;
    return p;
}

static void style_from_category(NodeDef &n)
{
    const ToneIcon *s = category_style(n.category);
    if (n.tone.empty()) n.tone = s->tone;
    if (n.icon.empty()) n.icon = s->icon;
}

struct RawArg {
    std::string name;
    std::string type;
    bool optional = false;
    std::string doc;
};

struct RawRow {
    std::string module;
    std::string name;
    std::string form;
    std::string on;
    std::string realm;
    bool cc = false;
    std::string teardown;
    std::string doc;
    std::vector<RawArg> args;
    std::vector<std::string> returns;
    std::vector<RawArg> handler;
};

static void add_api_node(Catalog &cat, const RawRow &r)
{
    NodeDef n;
    n.category = r.module;
    n.realm = r.realm.empty() ? "shared" : r.realm;
    n.client_callable = r.cc;
    n.teardown = r.teardown;
    n.doc = r.doc;
    n.form = r.form;
    if (r.form == "hook") {
        n.id = "on." + r.name;
        n.kind = "event";
        n.call = r.name;
        n.title = "On " + humanize(r.name);
        n.exec_outs.push_back("exec");
        for (const auto &a : r.args) {
            std::string t = map_api_type(a.type, a.name);
            if (t == "callback" || a.name == "opts" || a.name == "fn") continue;
            PinDef p = pin(a.name, t == "any" ? "string" : t, true, a.doc);
            n.hook_reg_args.push_back(p);
            n.inputs.push_back(p);
        }
        if (n.hook_reg_args.empty()) {
            n.inputs.push_back(pin("key", "string", true, "Registration key, or the entity definition for entity hooks."));
        }
        for (const auto &h : r.handler) {
            std::string t = map_api_type(h.type, h.name);
            if (t == "callback") t = "any";
            n.outputs.push_back(pin(h.name, t, false, h.doc));
        }
        for (size_t ri = 0; ri < r.returns.size(); ri++) {
            std::string rt = map_api_type(r.returns[ri], "return");
            if (rt == "callback") rt = "any";
            n.outputs.push_back(pin(ri == 0 ? "return_val" : ("return_" + std::to_string(ri + 1)), rt, false, "Hook handler return value."));
        }
        n.tone = "gold";
        n.icon = "zap";
        cat.hook_nodes++;
    } else {
        bool method = (r.form == "method");
        std::string on = r.on.empty() ? "entity" : r.on;
        if (on == "*") on = "any";
        n.id = method ? ("api." + on + ":" + r.name) : ("api." + r.name);
        n.call = r.name;
        n.on = method ? on : std::string();
        n.title = method ? (humanize(on) + ": " + humanize(r.name)) : humanize(r.name);
        if (method) {
            std::string st = (on == "player") ? "player" : (on == "any" ? "any" : "entity");
            n.inputs.push_back(pin("self", st, false, "Receiver (" + on + ")."));
        }
        bool has_callback = false;
        for (const auto &a : r.args) {
            CallArg ca;
            ca.name = a.name == "..." ? "args" : a.name;
            ca.type = map_api_type(a.type, a.name);
            ca.optional = a.optional || a.name == "...";
            if (ca.type == "callback") {
                has_callback = true;
            } else {
                n.inputs.push_back(pin(ca.name, ca.type, ca.optional, a.doc));
            }
            n.args.push_back(ca);
        }
        for (size_t i = 0; i < r.returns.size(); i++) {
            std::string t = map_api_type(r.returns[i], "");
            if (t == "callback") t = "any";
            n.outputs.push_back(pin(i == 0 ? "out" : ("out" + std::to_string(i + 1)), t));
        }
        bool pure = r.teardown == "none" && !r.returns.empty() && !has_callback && !is_mutating_verb(r.name);
        n.kind = pure ? "pure" : "action";
        if (!pure) {
            n.exec_in = true;
            n.exec_outs.push_back("exec");
            for (const auto &ca : n.args) if (ca.type == "callback") n.exec_outs.push_back(ca.name);
        }
        n.cheatkeep = is_cheatkeep_name(r.name) && !pure;
    }
    style_from_category(n);
    cat.by_id[n.id] = cat.nodes.size();
    cat.nodes.push_back(n);
    cat.api_rows++;
}

static void parse_args_json(const df_jval_t *arr, std::vector<RawArg> &out)
{
    for (size_t i = 0; i < jcount(arr); i++) {
        const df_jval_t *a = jitem(arr, i);
        RawArg ra;
        ra.name = jstr(a, "name", "arg" + std::to_string(i + 1));
        ra.type = jstr(a, "type", "any");
        ra.optional = jbool(a, "optional", false);
        ra.doc = jstr(a, "doc", "");
        out.push_back(ra);
    }
}

static void scan_api_dir(const std::string &dir, const std::string &module, Catalog &cat)
{
    WIN32_FIND_DATAA fd;
    std::string pat = path_join(dir, "*");
    HANDLE h = FindFirstFileA(pat.c_str(), &fd);
    if (h == INVALID_HANDLE_VALUE) return;
    std::vector<std::string> subdirs, files;
    do {
        std::string n = fd.cFileName;
        if (n == "." || n == "..") continue;
        if (fd.dwFileAttributes & FILE_ATTRIBUTE_DIRECTORY) subdirs.push_back(n);
        else if (ends_with_ci(n, ".json")) files.push_back(n);
    } while (FindNextFileA(h, &fd));
    FindClose(h);
    std::sort(subdirs.begin(), subdirs.end());
    std::sort(files.begin(), files.end());
    for (const auto &f : files) {
        std::string text;
        if (!read_text(path_join(dir, f), text)) continue;
        JDoc doc;
        if (!doc.parse(text)) continue;
        const df_jval_t *api = jget(doc.root, "api");
        const df_jval_t *nss = jget(doc.root, "namespaces");
        std::string mod = module.empty() ? file_stem(f) : module;
        std::set<std::string> colon_handles;
        for (size_t i = 0; i < jcount(nss); i++) {
            const df_jval_t *ns = jitem(nss, i);
            std::string ns_name = jstr(ns, "name");
            bool is_global = jbool(ns, "global", false);
            std::string call_sep = jstr(ns, "call", ".");
            if (is_global && !ns_name.empty()) cat.namespaces.insert(ns_name);
            if (!is_global && call_sep == ":" && !ns_name.empty()) colon_handles.insert(ns_name);
            const df_jval_t *fields = jget(ns, "fields");
            for (size_t fi = 0; fi < jcount(fields); fi++) {
                const df_jval_t *fld = jitem(fields, fi);
                std::string fname = jstr(fld, "name");
                if (ns_name.empty() || fname.empty()) continue;
                NodeDef fn;
                fn.category = mod;
                fn.kind = "pure";
                fn.realm = (mod == "ui" || mod == "audio") ? "client" : "shared";
                fn.client_callable = true;
                fn.teardown = "none";
                fn.doc = jstr(fld, "doc");
                if (is_global) {
                    fn.id = "api." + ns_name + "." + fname;
                    fn.form = "property";
                    fn.call = ns_name + "." + fname;
                    fn.title = humanize(ns_name) + ": " + humanize(fname);
                } else {
                    fn.id = "api." + ns_name + "." + fname;
                    fn.form = "member_property";
                    fn.call = fname;
                    fn.on = ns_name;
                    fn.title = humanize(ns_name) + "." + humanize(fname);
                    fn.inputs.push_back(pin("self", map_api_type(ns_name, "self"), false, "Handle (" + ns_name + ")."));
                }
                fn.outputs.push_back(pin("out", map_api_type(jstr(fld, "type", "any"), fname)));
                style_from_category(fn);
                if (!cat.by_id.count(fn.id)) {
                    cat.by_id[fn.id] = cat.nodes.size();
                    cat.nodes.push_back(fn);
                    cat.api_rows++;
                }
            }
        }
        if (!api || api->type != DF_JSON_ARRAY) continue;
        cat.api_files++;
        for (size_t i = 0; i < api->count; i++) {
            const df_jval_t *row = api->items[i];
            RawRow r;
            r.module = mod;
            r.name = jstr(row, "name");
            r.form = jstr(row, "form", "field");
            r.on = jstr(row, "on");
            r.realm = jstr(row, "realm", "shared");
            r.cc = jbool(row, "client_callable", false);
            const df_jval_t *tdv = jget(row, "teardown");
            if (tdv && tdv->type == DF_JSON_ARRAY) {
                std::string tacc;
                for (size_t tk = 0; tk < tdv->count; tk++) {
                    std::string tv = jscalar_text(tdv->items[tk]);
                    if (tv.empty()) continue;
                    if (!tacc.empty()) tacc += ",";
                    tacc += tv;
                }
                r.teardown = tacc.empty() ? "none" : tacc;
            } else {
                r.teardown = jstr(row, "teardown", "none");
            }
            r.doc = jstr(row, "doc");
            parse_args_json(jget(row, "args"), r.args);
            const df_jval_t *rets = jget(row, "returns");
            for (size_t k = 0; k < jcount(rets); k++) r.returns.push_back(jstr(jitem(rets, k), "type", "any"));
            parse_args_json(jget(jget(row, "handler"), "args"), r.handler);
            if (r.form == "hook") {
                const df_jval_t *hrets = jget(jget(row, "handler"), "returns");
                for (size_t k = 0; k < jcount(hrets); k++) r.returns.push_back(jstr(jitem(hrets, k), "type", "any"));
            }
            if (r.name.empty()) continue;
            if (r.form == "field" && r.on.empty()) {
                size_t dot = r.name.find('.');
                if (dot != std::string::npos) {
                    std::string pfx = r.name.substr(0, dot);
                    if (colon_handles.count(pfx)) {
                        r.form = "method";
                        r.on = pfx;
                        r.name = r.name.substr(dot + 1);
                    } else {
                        cat.namespaces.insert(pfx);
                    }
                }
            } else if (r.form == "global") {
                size_t dot = r.name.find('.');
                if (dot != std::string::npos) cat.namespaces.insert(r.name.substr(0, dot));
            }
            add_api_node(cat, r);
        }
    }
    for (const auto &s : subdirs) scan_api_dir(path_join(dir, s), module.empty() ? s : module, cat);
}

/* ---------------- Kit signature parsing ---------------- */

static bool parse_fun_sig(const std::string &sig, std::vector<RawArg> &params, std::vector<std::string> &rets)
{
    std::string s = trim(sig);
    if (!starts_with(s, "fun(")) return false;
    int depth = 0;
    size_t close = std::string::npos;
    for (size_t i = 3; i < s.size(); i++) {
        if (s[i] == '(') depth++;
        else if (s[i] == ')') {
            depth--;
            if (depth == 0) {
                close = i;
                break;
            }
        }
    }
    if (close == std::string::npos) return false;
    std::string inner = s.substr(4, close - 4);
    if (!trim(inner).empty()) {
        for (const auto &part : split_top(inner, ',')) {
            std::string p = trim(part);
            size_t colon = p.find(':');
            RawArg a;
            if (colon == std::string::npos) {
                a.name = p;
                a.type = "any";
            } else {
                a.name = trim(p.substr(0, colon));
                a.type = trim(p.substr(colon + 1));
            }
            if (!a.name.empty() && a.name.back() == '?') {
                a.optional = true;
                a.name.pop_back();
            }
            if (a.name == "...") a.optional = true;
            params.push_back(a);
        }
    }
    std::string rest = trim(s.substr(close + 1));
    if (!rest.empty() && rest[0] == ':') {
        for (const auto &r : split_top(rest.substr(1), ',')) {
            std::string t = trim(r);
            if (!t.empty()) rets.push_back(t);
        }
    }
    return true;
}

static void add_kit(Catalog &cat, const std::string &kit, const df_jval_t *entry)
{
    KitDef kd;
    kd.name = kit;
    const KitStyle &ks = kit_style(kit);
    kd.realm = ks.realm;
    std::string alias = jstr(entry, "alias");
    if (!alias.empty()) {
        kd.alias_of = alias;
        cat.kits.push_back(kd);
        return;
    }
    kd.module = jstr(entry, "module");
    const df_jval_t *types = jget(entry, "types");
    const df_jval_t *mod = nullptr;
    if (types && types->type == DF_JSON_OBJECT) {
        for (size_t i = 0; i < types->count; i++) {
            std::string k = types->pairs[i].key ? types->pairs[i].key : "";
            std::string base = trim(k.substr(0, k.find(':')));
            if (base == kd.module) {
                mod = types->pairs[i].val;
                break;
            }
        }
    }
    std::string local = kit;
    if (cat.namespaces.count(kit) || kit == "math" || kit == "string" || kit == "table") local = kit + "_kit";
    kd.local = local;
    if (mod && mod->type == DF_JSON_OBJECT) {
        for (size_t i = 0; i < mod->count; i++) {
            std::string member = mod->pairs[i].key ? mod->pairs[i].key : "";
            const df_jval_t *sv = mod->pairs[i].val;
            if (!sv || sv->type != DF_JSON_STRING || !sv->sval) continue;
            std::vector<RawArg> params;
            std::vector<std::string> rets;
            if (!parse_fun_sig(sv->sval, params, rets)) continue;
            NodeDef n;
            n.id = "kit." + kit + "." + member;
            n.title = humanize(kit) + ": " + humanize(member);
            n.category = "kit:" + kit;
            n.kind = "kit";
            n.form = "kit";
            n.call = member;
            n.kit = kit;
            n.kit_local = local;
            n.realm = ks.realm;
            n.tone = ks.tone;
            n.icon = ks.icon;
            n.doc = std::string("require(\"") + kit + "\")." + member + " -- " + sv->sval;
            n.exec_in = true;
            n.exec_outs.push_back("exec");
            size_t start = 0;
            if (!params.empty() && params[0].name == "self") {
                n.kit_method = true;
                start = 1;
            }
            for (size_t p = start; p < params.size(); p++) {
                CallArg ca;
                ca.name = params[p].name == "..." ? "args" : params[p].name;
                ca.type = map_api_type(params[p].type, params[p].name);
                ca.optional = params[p].optional;
                if (ca.type == "callback") {
                    std::vector<RawArg> cbp;
                    std::vector<std::string> cbr;
                    std::string ft = trim(params[p].type);
                    size_t bar = ft.find("|nil");
                    if (bar != std::string::npos) ft = ft.substr(0, bar);
                    if (parse_fun_sig(ft, cbp, cbr)) {
                        for (const auto &c : cbp) {
                            std::string ct = map_api_type(c.type, c.name);
                            if (ct == "callback") ct = "any";
                            ca.callback_params.push_back(pin(c.name, ct));
                            n.outputs.push_back(pin(ca.name + "_" + c.name, ct, false, "Callback parameter."));
                        }
                    }
                    n.exec_outs.push_back(ca.name);
                } else {
                    n.inputs.push_back(pin(ca.name, ca.type, ca.optional));
                }
                n.args.push_back(ca);
            }
            for (size_t r = 0; r < rets.size(); r++) {
                std::string t = map_api_type(rets[r], "");
                if (t == "callback") t = "any";
                n.outputs.push_back(pin(r == 0 ? "out" : ("out" + std::to_string(r + 1)), t));
            }
            n.cheatkeep = is_cheatkeep_name(member);
            cat.by_id[n.id] = cat.nodes.size();
            cat.nodes.push_back(n);
            cat.kit_nodes++;
            kd.functions++;
        }
    }
    cat.kits.push_back(kd);
}

/* ---------------- Structural nodes ---------------- */

static NodeDef structural(const std::string &id, const std::string &title, const std::string &category,
                          const std::string &kind, const std::string &realm, const std::string &doc)
{
    NodeDef n;
    n.id = id;
    n.title = title;
    n.category = category;
    n.kind = kind;
    n.realm = realm;
    n.form = "structural";
    n.doc = doc;
    style_from_category(n);
    return n;
}

static void push_structural(Catalog &cat, NodeDef n)
{
    cat.by_id[n.id] = cat.nodes.size();
    cat.nodes.push_back(n);
    cat.structural_nodes++;
}

static void add_structural_nodes(Catalog &cat)
{
    struct Ev {
        const char *id, *title, *realm, *doc;
        std::vector<PinDef> params;
        std::vector<PinDef> outs;
    };
    std::vector<Ev> evs = {
        { "event.map_start", "On Map Start", "shared", "Runs once on every peer when the map starts.", {}, {} },
        { "event.think", "On Think (every tick)", "shared", "Runs every game tick on every peer (on.tick).",
          { pin("key", "string", true) }, { pin("dt", "number"), pin("time", "number") } },
        { "event.weapon_fire", "On Weapon Fire", "server", "Host: a player fired a weapon.",
          { pin("weapon", "asset", true, "Only react to this weapon declaration.") },
          { pin("player", "player"), pin("weapon", "string"), pin("info", "table") } },
        { "event.weapon_reload", "On Weapon Reload", "server", "Host: a player's weapon reload phase changed.",
          { pin("weapon", "asset", true) },
          { pin("player", "player"), pin("weapon", "any"), pin("mode", "number"), pin("phase", "string") } },
        { "event.projectile_hit", "On Projectile Hit", "server", "Host: a projectile impacted (on.projectile_impact).",
          {}, { pin("projectile", "entity"), pin("info", "table") } },
        { "event.actor_spawn", "On Actor Spawn", "server", "Host: an entity of this definition spawned.",
          { pin("def", "asset", false, "Entity definition to watch.") }, { pin("self", "entity") } },
        { "event.actor_damaged", "On Actor Damaged", "server", "Host: an entity of this definition took damage.",
          { pin("def", "asset", false) }, { pin("self", "entity"), pin("hit", "table") } },
        { "event.actor_killed", "On Actor Killed", "server", "Host: an entity of this definition died.",
          { pin("def", "asset", false) }, { pin("self", "entity"), pin("hit", "table") } },
        { "event.player_spawn", "On Player Spawn", "shared",
          "A player (re)spawned; co-op replays it on every peer, so host-only work needs a guard.",
          {}, { pin("player", "player"), pin("info", "table") } },
        { "event.player_use", "On Player Use", "server", "Host: a player pressed use on a target.",
          {}, { pin("player", "player"), pin("target", "entity") } },
        { "event.coop_sync", "On Co-op Message", "server",
          "A net.send message arrived. direction=to_host runs on the host; broadcast runs on every peer.",
          { pin("channel", "string", false), pin("direction", "string", true) },
          { pin("peer", "any"), pin("value", "any") } },
        { "event.snapmap_input", "On SnapMap Input", "server", "Host: a custom SnapMap logic tile input fired.",
          { pin("node_type", "string", false), pin("pin", "string", true) },
          { pin("node", "entity"), pin("activator", "entity"), pin("props", "table") } }
    };
    for (auto &e : evs) {
        NodeDef n = structural(e.id, e.title, "event", "event", e.realm, e.doc);
        n.exec_outs.push_back("exec");
        n.inputs = e.params;
        n.hook_reg_args = e.params;
        n.outputs = e.outs;
        push_structural(cat, n);
    }

    auto flow = [&](const char *id, const char *title, const char *doc, std::vector<PinDef> ins,
                    std::vector<std::string> outs, std::vector<PinDef> data_outs) {
        NodeDef n = structural(id, title, "flow", "flow", "shared", doc);
        n.exec_in = true;
        n.inputs = ins;
        n.exec_outs = outs;
        n.outputs = data_outs;
        push_structural(cat, n);
    };
    flow("flow.branch", "If / Branch", "Route execution on a boolean.", { pin("cond", "boolean") }, { "true", "false" }, {});
    flow("flow.compare", "Compare", "Compare two values with op (==, ~=, <, <=, >, >=).",
         { pin("a", "any"), pin("b", "any"), pin("op", "string", true) }, { "true", "false" }, {});
    flow("flow.is_host", "Is Host Authority", "True on the host / listen server; host-only work belongs on the true branch.",
         {}, { "true", "false" }, {});
    flow("flow.cooldown", "Cooldown", "Pass at most once every `seconds`.", { pin("seconds", "number", true) },
         { "true", "false" }, {});
    flow("flow.chance", "Chance", "Pass with probability `percent` (0..100).", { pin("percent", "number", true) },
         { "true", "false" }, {});
    flow("flow.is_alive", "Is Alive", "Target exists and has health left.", { pin("target", "entity") },
         { "true", "false" }, {});
    flow("flow.for_each", "For Each", "Loop over a list.", { pin("list", "table") }, { "loop", "done" },
         { pin("item", "any"), pin("index", "number") });
    flow("flow.sequence", "Sequence", "Run then_0..then_3 in order.", {}, { "then_0", "then_1", "then_2", "then_3" }, {});

    auto pure = [&](const char *id, const char *title, const char *cat_id, const char *doc,
                    std::vector<PinDef> ins, std::vector<PinDef> outs) {
        NodeDef n = structural(id, title, cat_id, "pure", "shared", doc);
        n.inputs = ins;
        n.outputs = outs;
        push_structural(cat, n);
    };
    PinDef pa = pin("a", "number"), pb = pin("b", "number"), pout = pin("out", "number");
    pure("math.number", "Number", "math", "Constant number.", { pin("value", "number") }, { pout });
    pure("math.boolean", "Boolean", "math", "Constant boolean.", { pin("value", "boolean") }, { pin("out", "boolean") });
    pure("math.string", "Text", "math", "Constant string.", { pin("value", "string") }, { pin("out", "string") });
    pure("math.add", "Add", "math", "a + b", { pa, pb }, { pout });
    pure("math.sub", "Subtract", "math", "a - b", { pa, pb }, { pout });
    pure("math.mul", "Multiply", "math", "a * b", { pa, pb }, { pout });
    pure("math.div", "Divide", "math", "a / b", { pa, pb }, { pout });
    pure("math.min", "Min", "math", "Smaller of a and b.", { pa, pb }, { pout });
    pure("math.max", "Max", "math", "Larger of a and b.", { pa, pb }, { pout });
    pure("math.abs", "Absolute", "math", "|a|", { pa }, { pout });
    pure("math.clamp", "Clamp", "math", "Clamp value into [min, max].",
         { pin("value", "number"), pin("min", "number"), pin("max", "number") }, { pout });
    pure("math.lerp", "Lerp", "math", "a + (b - a) * t", { pa, pb, pin("t", "number") }, { pout });
    pure("math.random_range", "Random Range", "math", "Uniform random number in [min, max).",
         { pin("min", "number"), pin("max", "number") }, { pout });
    pure("math.not", "Not", "math", "Logical not.", { pin("a", "boolean") }, { pin("out", "boolean") });
    pure("math.and", "And", "math", "Logical and.", { pin("a", "boolean"), pin("b", "boolean") }, { pin("out", "boolean") });
    pure("math.or", "Or", "math", "Logical or.", { pin("a", "boolean"), pin("b", "boolean") }, { pin("out", "boolean") });
    PinDef pv = pin("v", "vec3"), pva = pin("a", "vec3"), pvb = pin("b", "vec3"), pvo = pin("out", "vec3");
    pure("vec3.make", "Make Vector", "vec3", "Build a vec3 from x, y, z.",
         { pin("x", "number"), pin("y", "number"), pin("z", "number") }, { pvo });
    pure("vec3.add", "Vector Add", "vec3", "a + b", { pva, pvb }, { pvo });
    pure("vec3.sub", "Vector Subtract", "vec3", "a - b", { pva, pvb }, { pvo });
    pure("vec3.scale", "Vector Scale", "vec3", "v * s", { pv, pin("s", "number") }, { pvo });
    pure("vec3.length", "Vector Length", "vec3", "|v|", { pv }, { pout });
    pure("vec3.distance", "Distance", "vec3", "|a - b|", { pva, pvb }, { pout });
    pure("vec3.normalize", "Normalize", "vec3", "Unit-length v.", { pv }, { pvo });
    pure("vec3.split", "Split Vector", "vec3", "x, y, z of v.", { pv },
         { pin("x", "number"), pin("y", "number"), pin("z", "number") });

    NodeDef gv = structural("net.get_var", "Get Co-op Variable", "net", "pure", "shared",
                            "Read a host-replicated co-op variable (net.var).");
    gv.inputs = { pin("key", "string") };
    gv.outputs = { pin("value", "any") };
    push_structural(cat, gv);
    NodeDef sv = structural("net.set_var", "Set Co-op Variable", "net", "action", "server",
                            "Host: write a replicated co-op variable (net.set_var).");
    sv.exec_in = true;
    sv.exec_outs = { "exec" };
    sv.inputs = { pin("key", "string"), pin("value", "any") };
    push_structural(cat, sv);
    NodeDef fo = structural("snapmap.fire_output", "Fire SnapMap Output", "snapmap", "action", "server",
                            "Host: fire a custom logic tile output pin (node:fire_output).");
    fo.exec_in = true;
    fo.exec_outs = { "exec" };
    fo.inputs = { pin("node", "entity"), pin("output", "string"), pin("activator", "entity", true) };
    push_structural(cat, fo);
    NodeDef li = structural("lua.inline", "Custom Lua", "lua", "lua", "shared",
                            "Escape hatch: inline Lua statement or expression with typed {pin} placeholders.");
    li.exec_in = true;
    li.exec_outs = { "exec" };
    li.inputs = { pin("code", "string"), pin("mode", "string", true), pin("realm", "string", true) };
    push_structural(cat, li);
}

/* ---------------- Embedded fallback ---------------- */

/* form|name|on|realm|cc|teardown|module|args|returns  (args: name:type[?];...) */
static const char *const k_embedded_rows[] = {
    "global|now||shared|0|none|core||number",
    "global|after||shared|0|time|core|seconds:number;fn:function|table",
    "global|every||shared|0|time|core|seconds:number;fn:function|table",
    "global|print||shared|0|none|core|...:any|",
    "field|entity.spawn||server|0|entity|entity|definition:string;position:vec3;yaw_or_opts:number|table?|entity|nil",
    "field|entity.all||server|1|none|entity|filter_or_opts:string|table?|entity[]",
    "method|position|entity|server|1|none|entity||vec3|nil",
    "method|set_position|entity|server|0|entity|entity|position:vec3|boolean",
    "method|yaw|entity|server|1|none|entity||number|nil",
    "method|set_yaw|entity|server|0|entity|entity|yaw:number|boolean",
    "method|velocity|entity|server|1|none|entity||vec3|nil",
    "method|set_velocity|entity|server|0|entity|entity|velocity:vec3|boolean",
    "method|health|entity|server|1|none|entity||number|nil",
    "method|max_health|entity|server|1|none|entity||number|nil",
    "method|set_health|entity|server|0|entity|entity|health:number|boolean",
    "method|alive|entity|server|1|none|entity||boolean",
    "method|definition|entity|server|1|none|entity||string|nil",
    "method|distance|entity|server|1|none|entity|to:vec3|entity|number|nil",
    "method|remove|entity|server|0|entity|entity||boolean",
    "method|force_animation|entity|server|0|entity|entity|node:string;blend:number?|boolean",
    "method|glow|entity|server|0|entity|entity|red:number;green:number;blue:number;seconds:number?|boolean|nil",
    "method|damage|entity|server|0|none|entity|damage:string;attacker:entity?;from:vec3|entity?|boolean",
    "method|team|entity|server|1|none|entity||string|nil",
    "hook|spawn||server|0|hooks|core||",
    "hook|think||server|0|hooks|core||",
    "hook|damage||server|0|hooks|core||",
    "hook|death||server|0|hooks|core||",
    "hook|pain||server|0|hooks|core||",
    "hook|map_start||shared|0|hooks|core||",
    "hook|map_end||shared|0|hooks|core||",
    "hook|tick||shared|0|hooks|core||",
    "method|move_to|ai|server|0|entity|ai|pos:vec3;tolerance:number?|boolean",
    "method|pursue|ai|server|0|entity|ai|target:entity;opts:table?|boolean",
    "method|stop|ai|server|0|entity|ai||boolean",
    "method|face|ai|server|0|entity|ai|target:entity|vec3;opts:table?|boolean",
    "method|set_enemy|ai|server|0|entity|ai|enemy:entity|nil?|boolean",
    "method|enemy|ai|server|1|none|ai||entity|nil",
    "method|can_see|ai|server|1|none|ai|target:entity|boolean|nil",
    "method|fire|ai|server|0|entity|weapon|projectile:string;origin:string|vec3;target:entity|vec3|projectile|boolean|nil",
    "field|player.all||server|1|none|player|opts:table?|player[]",
    "field|player.local_player||shared|0|none|player||player|nil",
    "method|set_invulnerable|player|server|0|entity|player|duration:number|boolean|boolean",
    "method|add_impulse|player|server|0|entity|player|impulse:vec3;opts:table?|boolean",
    "method|set_ammo|player|server|0|entity|weapon|ammo:string;amount:integer|boolean",
    "method|give_weapon|player|server|0|entity|weapon|weapon:string|boolean",
    "hook|weapon_fire||server|0|hooks|weapon||",
    "hook|weapon_reload||server|0|hooks|weapon||",
    "hook|projectile_impact||server|0|hooks|weapon||",
    "hook|player_spawn||server|0|hooks|player||",
    "hook|player_use||server|0|hooks|player||",
    "field|net.is_host||shared|0|none|net||boolean",
    "field|net.is_client||shared|0|none|net||boolean",
    "field|net.send||shared|0|net|net|target:string|nil;channel:string;...:any?|boolean",
    "field|net.on||shared|0|net|net|channel:string;handler:function|table",
    "field|net.set_var||server|0|net|net|key:string;value:any?|boolean",
    "field|net.var||shared|0|none|net|key:string|any",
    "field|audio.post_event||client|0|audio|audio|event:string;source:entity?|boolean",
    "method|play_sound|entity|client|0|audio|audio|shader:string|boolean",
    "field|hud.text||client|0|hud|ui|x:number;y:number;text:string|boolean",
    "method|fire_output|entity|server|0|entity|snapmap|output_pin:string;activator:entity?|boolean",
    "hook|node_input||server|0|hooks|snapmap||",
    "field|game.set_time_scale||server|0|time|game|scale:number|boolean",
    "field|game.frame||shared|0|none|game||integer",
    "field|physics.trace||server|1|none|physics|from:vec3;to:vec3|table|nil",
    "field|render.light||client|0|entity|render|position:vec3;opts:table?|entity|nil"
};

static const char *const k_embedded_kits[] = {
    "campaign|CampaignKit|checkpoint:anchor_id:string;state_tbl:table?",
    "combat|CombatKit|damage_hit:target:Entity;opts:DamageOptions",
    "enemy|Enemy|bind:def:string;spec:EnemySpec?",
    "enemy_archetype|EnemyArchetype|ground:spec:EnemySpec?",
    "enemy_locomotion|EnemyLocomotion|new:adapter:table;spec:table?",
    "enemy_phase|EnemyPhase|begin:actor:AI;steps:EnemyPhaseStep[]?",
    "enemy_placement|=enemy_snapmap|",
    "enemy_probe|EnemyProbe|snapshot:actor:AI",
    "enemy_snapmap|EnemySnapmap|pursue:actor:AI;target:Entity;radius:number?",
    "enemy_status|EnemyStatus|apply:actor:AI;kind:string;duration:number",
    "enemy_target|EnemyTarget|hostile:actor:AI;other:Entity",
    "enemy_weapon|EnemyWeapon|focus:actor:AI;target:Entity?",
    "hud|HudKit|suppress:owner:any;widgets:string",
    "player|PlayerKit|dodge:opts:DodgeOptions?",
    "weapon|WeaponKit|register:def_name:string;spec:table",
    "world|World|impulse:target:Entity;dir:Vec3;speed:number"
};

static std::vector<std::string> split_char(const std::string &s, char c)
{
    std::vector<std::string> out;
    size_t p = 0;
    for (;;) {
        size_t e = s.find(c, p);
        out.push_back(s.substr(p, e == std::string::npos ? std::string::npos : e - p));
        if (e == std::string::npos) break;
        p = e + 1;
    }
    return out;
}

static void load_embedded(Catalog &cat)
{
    cat.source = "generated_inc";
    cat.api_files = DF_GEN_API_FILE_COUNT;
    for (int i = 0; i < DF_GEN_API_ROW_COUNT; i++) {
        const df_gen_api_row_t &g = DF_GEN_API_ROWS[i];
        RawRow r;
        r.module = g.module;
        r.form = g.form;
        r.name = g.name;
        r.on = g.on;
        r.realm = g.realm;
        r.cc = (g.client_callable != 0);
        r.teardown = (g.teardown && g.teardown[0]) ? g.teardown : "none";
        r.doc = g.doc ? g.doc : "";
        if (g.args && g.args[0]) {
            for (const auto &a : split_char(g.args, ';')) {
                RawArg ra;
                size_t c = a.find(':');
                ra.name = c == std::string::npos ? a : a.substr(0, c);
                ra.type = c == std::string::npos ? "any" : a.substr(c + 1);
                if (!ra.type.empty() && ra.type.back() == '?') { ra.optional = true; ra.type.pop_back(); }
                r.args.push_back(ra);
            }
        }
        if (g.returns && g.returns[0]) {
            for (const auto &rt : split_char(g.returns, ';')) r.returns.push_back(rt);
        }
        if (g.handler_args && g.handler_args[0]) {
            for (const auto &a : split_char(g.handler_args, ';')) {
                RawArg ra;
                size_t c = a.find(':');
                ra.name = c == std::string::npos ? a : a.substr(0, c);
                ra.type = c == std::string::npos ? "any" : a.substr(c + 1);
                if (!ra.type.empty() && ra.type.back() == '?') { ra.optional = true; ra.type.pop_back(); }
                r.handler.push_back(ra);
            }
        }
        if (r.form == "hook" && g.handler_returns && g.handler_returns[0]) {
            for (const auto &rt : split_char(g.handler_returns, ';')) r.returns.push_back(rt);
        }
        if (r.form == "field" || r.form == "global") {
            size_t dot = r.name.find('.');
            if (dot != std::string::npos) cat.namespaces.insert(r.name.substr(0, dot));
        }
        add_api_node(cat, r);
    }
    for (int i = 0; i < DF_GEN_API_NS_FIELD_COUNT; i++) {
        const df_gen_ns_field_t &nf = DF_GEN_NS_FIELDS[i];
        NodeDef fn;
        fn.category = nf.module;
        fn.realm = "shared";
        fn.client_callable = true;
        fn.teardown = "none";
        fn.kind = "pure";
        fn.doc = nf.doc ? nf.doc : "";
        if (nf.is_global) {
            fn.id = std::string("api.") + nf.ns + "." + nf.name;
            fn.form = "property";
            fn.call = std::string(nf.ns) + "." + nf.name;
            fn.title = humanize(nf.ns) + ": " + humanize(nf.name);
        } else {
            fn.id = std::string("api.") + nf.ns + "." + nf.name;
            fn.form = "member_property";
            fn.call = nf.name;
            fn.on = nf.ns;
            fn.title = humanize(nf.ns) + "." + nf.name;
            fn.inputs.push_back(pin("self", map_api_type(nf.ns, "self"), false, std::string("Handle (") + nf.ns + ")."));
        }
        fn.outputs.push_back(pin("out", map_api_type(nf.type, nf.name)));
        style_from_category(fn);
        if (!cat.by_id.count(fn.id)) {
            cat.by_id[fn.id] = cat.nodes.size();
            cat.nodes.push_back(fn);
            cat.api_rows++;
        }
    }
    std::map<std::string, std::string> kit_js;
    std::map<std::string, std::string> kit_mod;
    for (int i = 0; i < DF_GEN_SDK_MEMBER_COUNT; i++) {
        const df_gen_kit_member_t &km = DF_GEN_KIT_MEMBERS[i];
        if (std::strcmp(km.owner, "alias") == 0) {
            KitDef kd;
            kd.name = km.kit;
            kd.alias_of = km.name;
            kd.realm = kit_style(kd.name).realm;
            cat.kits.push_back(kd);
            continue;
        }
        kit_mod[km.kit] = km.module;
        std::string &buf = kit_js[std::string(km.kit) + "\n" + km.owner];
        if (!buf.empty()) buf += ",";
        buf += json_str(km.name) + ":" + json_str(km.sig);
    }
    for (const auto &kv : kit_mod) {
        const std::string &kn = kv.first;
        std::string types_json = "{";
        bool first_t = true;
        std::string prefix = kn + "\n";
        for (const auto &tv : kit_js) {
            if (tv.first.compare(0, prefix.size(), prefix) != 0) continue;
            if (!first_t) types_json += ",";
            first_t = false;
            types_json += json_str(tv.first.substr(prefix.size())) + ":{" + tv.second + "}";
        }
        types_json += "}";
        std::string full_js = "{\"module\":" + json_str(kv.second) + ",\"types\":" + types_json + "}";
        JDoc d;
        if (d.parse(full_js)) add_kit(cat, kn, d.root);
    }
}

/* ---------------- Locate third_party ---------------- */

static std::string locate_sdk_src()
{
    char buf[MAX_PATH * 2];
    DWORD n = GetEnvironmentVariableA("DOOMFORGE_SNAPMAP_PLUS_SRC", buf, (DWORD)sizeof(buf));
    if (n > 0 && n < sizeof(buf) && file_exists(path_join(buf, "sdk\\api\\schema.json"))) return buf;
    std::vector<std::string> starts;
    n = GetEnvironmentVariableA("DOOMFORGE_ROOT", buf, (DWORD)sizeof(buf));
    if (n > 0 && n < sizeof(buf)) {
        starts.push_back(buf);
    }
    n = GetModuleFileNameA(NULL, buf, (DWORD)sizeof(buf));
    if (n > 0 && n < sizeof(buf)) {
        std::string p = buf;
        size_t sl = p.find_last_of("\\/");
        if (sl != std::string::npos) starts.push_back(p.substr(0, sl));
    }
    n = GetCurrentDirectoryA((DWORD)sizeof(buf), buf);
    if (n > 0 && n < sizeof(buf)) starts.push_back(buf);
    for (auto dir : starts) {
        for (int up = 0; up < 8 && !dir.empty(); up++) {
            std::string cand = path_join(dir, "third_party\\snapmap_format\\src");
            if (file_exists(path_join(cand, "sdk\\api\\schema.json"))) return cand;
            size_t sl = dir.find_last_of("\\/");
            if (sl == std::string::npos || sl < 3) break;
            dir = dir.substr(0, sl);
        }
    }
    return std::string();
}

static Catalog *g_catalog = nullptr;
static std::once_flag g_catalog_once;

static void build_catalog()
{
    double t0 = now_ms();
    Catalog *cat = new Catalog();
    std::string src = locate_sdk_src();
    if (!src.empty()) {
        cat->source = "third_party";
        cat->api_root = to_forward(path_join(src, "sdk\\api"));
        scan_api_dir(path_join(src, "sdk\\api"), std::string(), *cat);
        std::string kt;
        JDoc kd;
        if (read_text(path_join(src, "sdk\\lua\\kit_types.json"), kt) && kd.parse(kt) &&
            kd.root->type == DF_JSON_OBJECT) {
            for (size_t i = 0; i < kd.root->count; i++) {
                add_kit(*cat, kd.root->pairs[i].key ? kd.root->pairs[i].key : "", kd.root->pairs[i].val);
            }
        }
        if (cat->api_rows == 0) {
            Catalog *fresh = new Catalog();
            delete cat;
            cat = fresh;
            load_embedded(*cat);
        }
    } else {
        load_embedded(*cat);
    }
    add_structural_nodes(*cat);

    std::map<std::string, int> counts;
    for (const auto &n : cat->nodes) counts[n.category]++;
    std::set<std::string> emitted_cats;
    for (const auto &c : k_categories) {
        CategoryDef cd;
        cd.id = c.id;
        cd.label = c.label;
        cd.tone = c.tone;
        cd.icon = c.icon;
        cd.count = counts.count(c.id) ? counts[c.id] : 0;
        if (cd.count > 0) {
            cat->categories.push_back(cd);
            emitted_cats.insert(cd.id);
        }
    }
    for (const auto &kv : counts) {
        if (emitted_cats.count(kv.first) || kv.second <= 0) continue;
        CategoryDef cd;
        cd.id = kv.first;
        std::string lbl = kv.first;
        if (starts_with(lbl, "kit:")) lbl = humanize(lbl.substr(4)) + " Kit";
        else lbl = humanize(lbl);
        cd.label = lbl;
        cd.tone = starts_with(kv.first, "kit:") ? kit_style(kv.first.substr(4)).tone : "blue";
        cd.icon = starts_with(kv.first, "kit:") ? kit_style(kv.first.substr(4)).icon : "code";
        cd.count = kv.second;
        cat->categories.push_back(cd);
    }
    std::string all = "[";
    for (size_t i = 0; i < cat->nodes.size(); i++) {
        cat->nodes[i].json = node_json(cat->nodes[i]);
        if (i) all += ",";
        all += cat->nodes[i].json;
    }
    all += "]";
    cat->full_json_nodes = all;
    cat->build_ms = now_ms() - t0;
    g_catalog = cat;
}

const Catalog &catalog()
{
    std::call_once(g_catalog_once, build_catalog);
    return *g_catalog;
}

const NodeDef *find_node(const std::string &id)
{
    const Catalog &c = catalog();
    auto it = c.by_id.find(id);
    if (it != c.by_id.end()) return &c.nodes[it->second];
    if (id == "api.player:set_ammo" || id == "player:set_ammo") {
        it = c.by_id.find("api.player:set_weapon_ammo");
        if (it != c.by_id.end()) return &c.nodes[it->second];
    }
    const std::string tries[] = {
        "api." + id,
        "kit." + id,
        "on." + id,
        "event." + id,
        "flow." + id,
        "api.entity:" + id
    };
    for (const auto &t : tries) {
        it = c.by_id.find(t);
        if (it != c.by_id.end()) return &c.nodes[it->second];
    }
    size_t dot = id.find('.');
    if (dot != std::string::npos) {
        std::string colon_try = "api." + id.substr(0, dot) + ":" + id.substr(dot + 1);
        it = c.by_id.find(colon_try);
        if (it != c.by_id.end()) return &c.nodes[it->second];
    }
    return nullptr;
}

const KitDef *find_kit(const std::string &name)
{
    for (const auto &k : catalog().kits) if (k.name == name) return &k;
    return nullptr;
}

static bool realm_matches(const NodeDef &n, const std::string &realm)
{
    if (realm.empty() || realm == "all" || realm == "any") return true;
    if (realm == "server") return n.realm == "server" || n.realm == "shared";
    if (realm == "client") return n.realm == "client" || n.realm == "shared" || n.client_callable;
    return n.realm == realm;
}

static bool contains_ci(const std::string &hay, const std::string &needle)
{
    if (needle.empty()) return true;
    return lower(hay).find(needle) != std::string::npos;
}

} /* namespace dfvs */

using namespace dfvs;

extern "C" char *df_vscript_catalog_query_json(df_core_ctx_t *core_opt,
                                               const char *query_opt,
                                               const char *module_opt,
                                               const char *realm_opt,
                                               df_diag_list_t *diags)
{
    (void)core_opt;
    double t0 = now_ms();
    const Catalog &cat = catalog();
    std::string q = lower(trim(query_opt ? query_opt : ""));
    std::string mod = lower(trim(module_opt ? module_opt : ""));
    std::string realm = lower(trim(realm_opt ? realm_opt : ""));
    if (cat.source == "embedded") {
        diag(diags, DF_SEV_INFO, "VS_CATALOG_EMBEDDED", "", 0,
             "third_party/snapmap_format/src/sdk/api was not found; serving the compact embedded node table.");
    }
    std::vector<std::string> terms;
    {
        std::string cur;
        for (char c : q) {
            if (c == ' ') {
                if (!cur.empty()) terms.push_back(cur);
                cur.clear();
            } else {
                cur += c;
            }
        }
        if (!cur.empty()) terms.push_back(cur);
    }
    bool unfiltered = terms.empty() && mod.empty() && realm.empty();
    std::string nodes;
    size_t matched = 0;
    if (unfiltered) {
        nodes = cat.full_json_nodes;
        matched = cat.nodes.size();
    } else {
        nodes.reserve(cat.full_json_nodes.size() / 4);
        nodes = "[";
        for (const auto &n : cat.nodes) {
            if (!mod.empty()) {
                std::string c = lower(n.category);
                bool ok = c == mod || c == "kit:" + mod || (mod == "kit" && starts_with(c, "kit:")) ||
                          starts_with(lower(n.id), mod + ".");
                if (!ok) continue;
            }
            if (!realm_matches(n, realm)) continue;
            bool all_terms = true;
            for (const auto &t : terms) {
                if (!contains_ci(n.id, t) && !contains_ci(n.title, t) && !contains_ci(n.category, t) &&
                    !contains_ci(n.doc, t)) {
                    all_terms = false;
                    break;
                }
            }
            if (!all_terms) continue;
            if (matched) nodes += ",";
            nodes += n.json;
            matched++;
        }
        nodes += "]";
    }
    std::string o;
    o.reserve(nodes.size() + 4096);
    o += "{\"ok\":true,\"source\":" + json_str(cat.source);
    o += ",\"api_root\":" + json_str(cat.api_root);
    o += ",\"total_nodes\":" + std::to_string(cat.nodes.size());
    o += ",\"engine_api_nodes\":" + std::to_string(cat.api_rows);
    o += ",\"engine_api_files\":" + std::to_string(cat.api_files);
    o += ",\"hook_nodes\":" + std::to_string(cat.hook_nodes);
    o += ",\"sdk_kits\":" + std::to_string(cat.kits.size());
    o += ",\"kit_nodes\":" + std::to_string(cat.kit_nodes);
    o += ",\"structural_nodes\":" + std::to_string(cat.structural_nodes);
    o += ",\"matched\":" + std::to_string(matched);
    char ms[64];
    snprintf(ms, sizeof(ms), "%.3f", cat.build_ms);
    o += ",\"build_ms\":";
    o += ms;
    o += ",\"query\":{\"query\":" + json_str(q) + ",\"module\":" + json_str(mod) + ",\"realm\":" + json_str(realm) + "}";
    o += ",\"categories\":[";
    for (size_t i = 0; i < cat.categories.size(); i++) {
        const auto &c = cat.categories[i];
        if (i) o += ",";
        o += "{\"id\":" + json_str(c.id) + ",\"name\":" + json_str(c.label) + ",\"label\":" + json_str(c.label) +
             ",\"tone\":" + json_str(c.tone) + ",\"icon\":" + json_str(c.icon) +
             ",\"count\":" + std::to_string(c.count) + "}";
    }
    o += "],\"kits\":[";
    for (size_t i = 0; i < cat.kits.size(); i++) {
        const auto &k = cat.kits[i];
        if (i) o += ",";
        o += "{\"name\":" + json_str(k.name) + ",\"module\":" + json_str(k.module) +
             ",\"alias_of\":" + json_str(k.alias_of) + ",\"local\":" + json_str(k.local) +
             ",\"realm\":" + json_str(k.realm) + ",\"functions\":" + std::to_string(k.functions) + "}";
    }
    o += "],\"nodes\":";
    o += nodes;
    snprintf(ms, sizeof(ms), "%.3f", now_ms() - t0);
    o += ",\"elapsed_ms\":";
    o += ms;
    o += "}";
    char *out = (char *)malloc(o.size() + 1);
    if (!out) return nullptr;
    memcpy(out, o.c_str(), o.size() + 1);
    return out;
}
