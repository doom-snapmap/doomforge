/* composer_hud.cpp -- Doomforge Phase 7 From-Scratch WYSIWYG Snap-Grid HUD & 3D World-Screen
 * Compiler + Shared Composer Router & Transactional 3-Way CST Helpers.
 *
 * Implements:
 *   - Public C API routers: df_composer_init_doc, df_composer_compile_doc, df_composer_preview_json
 *   - HUD templates: visor_combat, boss_arena_hud, arcade_terminal_3d, coop_squad_hud
 *   - Responsive 9-anchor evaluation across 16:9 (1920x1080), 16:10 (1920x1200), and
 *     21:9 (2560x1080) with Praetor 3D visor-tilt keystone corner projection and live
 *     simulated telemetry for progress_bar, radial_meter, sdf_text, icon_sprite,
 *     reticle, coop_card, and world_button widgets.
 *   - Rule-46 compilation into player/huds/<name>.decl (3-way CST merged), responsive
 *     layout JSON (.studio/huds/<name>.responsive.json), BSW v23 .ui.json ->
 *     movies/guis/<name>.bswf & .bimage (via df_cook_swf) + placeable 3D terminal prop
 *     when is_world_screen or custom SWF layer is enabled, and co-op safe scripts/<name>_hud.lua.
 *
 * Pure 7-bit ASCII. Zero compiler warnings.
 */
#ifndef _CRT_SECURE_NO_WARNINGS
#define _CRT_SECURE_NO_WARNINGS
#endif
#ifndef NOMINMAX
#define NOMINMAX
#endif
#ifndef WIN32_LEAN_AND_MEAN
#define WIN32_LEAN_AND_MEAN
#endif

#include <windows.h>

#include "df_composer.h"
#include "../cook/df_cook.h"
#include "../core/ipc/df_coedit_bus.h"

#include <algorithm>
#include <cctype>
#include <cmath>
#include <cstdint>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <string>
#include <utility>
#include <vector>

namespace df_comp {

/* =========================================================================
 * Minimal Lossless JSON DOM (shared across all 4 composer translation units)
 * ========================================================================= */

enum JKind {
    JK_NULL = 0,
    JK_BOOL = 1,
    JK_NUM  = 2,
    JK_STR  = 3,
    JK_ARR  = 4,
    JK_OBJ  = 5
};

struct JVal {
    JKind kind = JK_NULL;
    bool b = false;
    double num = 0.0;
    std::string str;
    std::vector<JVal> arr;
    std::vector<std::pair<std::string, JVal>> obj;

    static JVal make_null();
    static JVal make_bool(bool v);
    static JVal make_num(double v);
    static JVal make_int(int64_t v);
    static JVal make_str(const std::string &v);
    static JVal make_cstr(const char *v);
    static JVal make_arr();
    static JVal make_obj();

    bool is_obj() const { return kind == JK_OBJ; }
    bool is_arr() const { return kind == JK_ARR; }
    bool is_str() const { return kind == JK_STR; }
    bool is_num() const { return kind == JK_NUM; }
    bool is_bool() const { return kind == JK_BOOL; }

    const JVal *get(const char *key) const;
    JVal *get_mut(const char *key);
    bool has(const char *key) const { return get(key) != nullptr; }
    std::string str_or(const char *key, const char *def_v = "") const;
    double num_or(const char *key, double def_v = 0.0) const;
    int64_t int_or(const char *key, int64_t def_v = 0) const;
    bool bool_or(const char *key, bool def_v = false) const;

    void set(const std::string &key, JVal val);
    void push(JVal val);
};

JVal JVal::make_null() { return JVal{}; }
JVal JVal::make_bool(bool v) { JVal j; j.kind = JK_BOOL; j.b = v; return j; }
JVal JVal::make_num(double v) { JVal j; j.kind = JK_NUM; j.num = std::isfinite(v) ? v : 0.0; return j; }
JVal JVal::make_int(int64_t v) { JVal j; j.kind = JK_NUM; j.num = static_cast<double>(v); return j; }
JVal JVal::make_str(const std::string &v) { JVal j; j.kind = JK_STR; j.str = v; return j; }
JVal JVal::make_cstr(const char *v) { JVal j; j.kind = JK_STR; j.str = v ? v : ""; return j; }
JVal JVal::make_arr() { JVal j; j.kind = JK_ARR; return j; }
JVal JVal::make_obj() { JVal j; j.kind = JK_OBJ; return j; }

const JVal *JVal::get(const char *key) const
{
    if (kind != JK_OBJ || !key) return nullptr;
    for (const auto &kv : obj) {
        if (kv.first == key) return &kv.second;
    }
    return nullptr;
}

JVal *JVal::get_mut(const char *key)
{
    if (kind != JK_OBJ || !key) return nullptr;
    for (auto &kv : obj) {
        if (kv.first == key) return &kv.second;
    }
    return nullptr;
}

std::string JVal::str_or(const char *key, const char *def_v) const
{
    const JVal *v = get(key);
    if (v && v->kind == JK_STR) return v->str;
    return def_v ? std::string(def_v) : std::string();
}

double JVal::num_or(const char *key, double def_v) const
{
    const JVal *v = get(key);
    if (v && v->kind == JK_NUM && std::isfinite(v->num)) return v->num;
    return def_v;
}

int64_t JVal::int_or(const char *key, int64_t def_v) const
{
    const JVal *v = get(key);
    if (v && v->kind == JK_NUM && std::isfinite(v->num)) return static_cast<int64_t>(std::llround(v->num));
    return def_v;
}

bool JVal::bool_or(const char *key, bool def_v) const
{
    const JVal *v = get(key);
    if (!v) return def_v;
    if (v->kind == JK_BOOL) return v->b;
    if (v->kind == JK_NUM) return v->num != 0.0;
    return def_v;
}

void JVal::set(const std::string &key, JVal val)
{
    if (kind != JK_OBJ) {
        kind = JK_OBJ;
        obj.clear();
    }
    for (auto &kv : obj) {
        if (kv.first == key) {
            kv.second = std::move(val);
            return;
        }
    }
    obj.emplace_back(key, std::move(val));
}

void JVal::push(JVal val)
{
    if (kind != JK_ARR) {
        kind = JK_ARR;
        arr.clear();
    }
    arr.push_back(std::move(val));
}

namespace {

struct JParser {
    const char *s = nullptr;
    size_t len = 0;
    size_t pos = 0;

    void skip_ws()
    {
        while (pos < len) {
            unsigned char c = static_cast<unsigned char>(s[pos]);
            if (c <= 0x20u) {
                ++pos;
            } else if (c == '/' && pos + 1 < len && s[pos + 1] == '/') {
                pos += 2;
                while (pos < len && s[pos] != '\n') ++pos;
            } else {
                break;
            }
        }
    }

    bool parse_str(std::string &out)
    {
        skip_ws();
        if (pos >= len || s[pos] != '"') return false;
        ++pos;
        out.clear();
        while (pos < len) {
            char c = s[pos++];
            if (c == '"') return true;
            if (c == '\\') {
                if (pos >= len) return false;
                char e = s[pos++];
                switch (e) {
                case '"': case '\\': case '/': out.push_back(e); break;
                case 'b': out.push_back('\b'); break;
                case 'f': out.push_back('\f'); break;
                case 'n': out.push_back('\n'); break;
                case 'r': out.push_back('\r'); break;
                case 't': out.push_back('\t'); break;
                case 'u':
                    if (pos + 4 > len) return false;
                    {
                        unsigned cp = 0;
                        for (int k = 0; k < 4; ++k) {
                            char h = s[pos++];
                            unsigned d = (h >= '0' && h <= '9') ? static_cast<unsigned>(h - '0')
                                       : (h >= 'a' && h <= 'f') ? static_cast<unsigned>(h - 'a' + 10)
                                       : (h >= 'A' && h <= 'F') ? static_cast<unsigned>(h - 'A' + 10) : 16u;
                            if (d >= 16u) return false;
                            cp = (cp << 4u) | d;
                        }
                        out.push_back((cp >= 0x20u && cp <= 0x7Eu) ? static_cast<char>(cp) : '?');
                    }
                    break;
                default:
                    out.push_back(e);
                    break;
                }
            } else {
                out.push_back(c);
            }
        }
        return false;
    }

    bool parse_val(JVal &out, int depth)
    {
        if (depth > 64) return false;
        skip_ws();
        if (pos >= len) return false;
        char c = s[pos];
        if (c == '"') {
            std::string st;
            if (!parse_str(st)) return false;
            out = JVal::make_str(st);
            return true;
        }
        if (c == '{') {
            ++pos;
            out = JVal::make_obj();
            skip_ws();
            if (pos < len && s[pos] == '}') { ++pos; return true; }
            while (pos < len) {
                std::string key;
                if (!parse_str(key)) return false;
                skip_ws();
                if (pos >= len || s[pos] != ':') return false;
                ++pos;
                JVal child;
                if (!parse_val(child, depth + 1)) return false;
                out.set(key, std::move(child));
                skip_ws();
                if (pos < len && s[pos] == '}') { ++pos; return true; }
                if (pos >= len || s[pos] != ',') return false;
                ++pos;
            }
            return false;
        }
        if (c == '[') {
            ++pos;
            out = JVal::make_arr();
            skip_ws();
            if (pos < len && s[pos] == ']') { ++pos; return true; }
            while (pos < len) {
                JVal item;
                if (!parse_val(item, depth + 1)) return false;
                out.push(std::move(item));
                skip_ws();
                if (pos < len && s[pos] == ']') { ++pos; return true; }
                if (pos >= len || s[pos] != ',') return false;
                ++pos;
            }
            return false;
        }
        if (pos + 4 <= len && std::memcmp(s + pos, "true", 4) == 0) {
            pos += 4;
            out = JVal::make_bool(true);
            return true;
        }
        if (pos + 5 <= len && std::memcmp(s + pos, "false", 5) == 0) {
            pos += 5;
            out = JVal::make_bool(false);
            return true;
        }
        if (pos + 4 <= len && std::memcmp(s + pos, "null", 4) == 0) {
            pos += 4;
            out = JVal::make_null();
            return true;
        }
        if (c == '-' || (c >= '0' && c <= '9')) {
            char *ep = nullptr;
            double v = std::strtod(s + pos, &ep);
            if (!ep || ep == s + pos || !std::isfinite(v)) return false;
            pos = static_cast<size_t>(ep - s);
            out = JVal::make_num(v);
            return true;
        }
        return false;
    }
};

void append_escaped_json_str(std::string &out, const std::string &s)
{
    out.push_back('"');
    for (unsigned char uc : s) {
        if (uc == '"') out += "\\\"";
        else if (uc == '\\') out += "\\\\";
        else if (uc == '\b') out += "\\b";
        else if (uc == '\f') out += "\\f";
        else if (uc == '\n') out += "\\n";
        else if (uc == '\r') out += "\\r";
        else if (uc == '\t') out += "\\t";
        else if (uc < 0x20u || uc > 0x7Eu) {
            char hex[8];
            std::snprintf(hex, sizeof(hex), "\\u%04x", static_cast<unsigned>(uc & 0x7Fu));
            out += hex;
        } else {
            out.push_back(static_cast<char>(uc));
        }
    }
    out.push_back('"');
}

void dump_json_rec(const JVal &v, bool pretty, int indent, std::string &out)
{
    auto pad = [&](int d) {
        if (pretty) {
            for (int i = 0; i < d; ++i) out += "  ";
        }
    };
    switch (v.kind) {
    case JK_NULL:
        out += "null";
        break;
    case JK_BOOL:
        out += (v.b ? "true" : "false");
        break;
    case JK_NUM: {
        double x = std::isfinite(v.num) ? v.num : 0.0;
        double rx = std::round(x);
        char buf[64];
        if (std::fabs(x - rx) < 1e-9 && std::fabs(rx) < 9.0e15) {
            std::snprintf(buf, sizeof(buf), "%lld", static_cast<long long>(rx));
        } else {
            std::snprintf(buf, sizeof(buf), "%.6g", x);
            if (!std::strchr(buf, '.') && !std::strchr(buf, 'e') && !std::strchr(buf, 'E')) {
                std::snprintf(buf, sizeof(buf), "%.4f", x);
            }
        }
        out += buf;
        break;
    }
    case JK_STR:
        append_escaped_json_str(out, v.str);
        break;
    case JK_ARR: {
        if (v.arr.empty()) {
            out += "[]";
            break;
        }
        bool all_scalar = v.arr.size() <= 6u;
        for (const auto &it : v.arr) {
            if (it.kind == JK_OBJ || it.kind == JK_ARR) { all_scalar = false; break; }
        }
        if (!pretty || all_scalar) {
            out.push_back('[');
            for (size_t i = 0; i < v.arr.size(); ++i) {
                if (i > 0) out += (pretty ? ", " : ",");
                dump_json_rec(v.arr[i], false, 0, out);
            }
            out.push_back(']');
        } else {
            out += "[\n";
            for (size_t i = 0; i < v.arr.size(); ++i) {
                pad(indent + 1);
                dump_json_rec(v.arr[i], true, indent + 1, out);
                if (i + 1 < v.arr.size()) out.push_back(',');
                out.push_back('\n');
            }
            pad(indent);
            out.push_back(']');
        }
        break;
    }
    case JK_OBJ:
        if (v.obj.empty()) {
            out += "{}";
            break;
        }
        out += (pretty ? "{\n" : "{");
        for (size_t i = 0; i < v.obj.size(); ++i) {
            if (pretty) pad(indent + 1);
            append_escaped_json_str(out, v.obj[i].first);
            out += (pretty ? ": " : ":");
            dump_json_rec(v.obj[i].second, pretty, indent + 1, out);
            if (i + 1 < v.obj.size()) out.push_back(',');
            if (pretty) out.push_back('\n');
        }
        if (pretty) pad(indent);
        out.push_back('}');
        break;
    }
}

double now_ms()
{
    LARGE_INTEGER f, t;
    QueryPerformanceFrequency(&f);
    QueryPerformanceCounter(&t);
    return (f.QuadPart > 0) ? (static_cast<double>(t.QuadPart) * 1000.0 / static_cast<double>(f.QuadPart)) : 0.0;
}

void ensure_parent_dirs_abs(const std::string &abs_path)
{
    std::string tmp = abs_path;
    for (size_t i = 0; i < tmp.size(); ++i) {
        if (tmp[i] == '/' || tmp[i] == '\\') {
            if (i <= 2 && tmp.size() > 1 && tmp[1] == ':') continue;
            std::string sub = tmp.substr(0, i);
            if (!sub.empty()) CreateDirectoryA(sub.c_str(), nullptr);
        }
    }
}

} /* namespace */

bool json_parse(const char *src, JVal &out)
{
    if (!src) return false;
    JParser p{ src, std::strlen(src), 0 };
    if (!p.parse_val(out, 0)) return false;
    p.skip_ws();
    return p.pos == p.len;
}

std::string json_stringify(const JVal &v, bool pretty)
{
    std::string out;
    out.reserve(pretty ? 2048u : 1024u);
    dump_json_rec(v, pretty, 0, out);
    if (pretty) out.push_back('\n');
    return out;
}

char *dup_cstr(const std::string &s)
{
    char *p = static_cast<char *>(std::malloc(s.size() + 1u));
    if (!p) return nullptr;
    std::memcpy(p, s.data(), s.size());
    p[s.size()] = '\0';
    return p;
}

std::string to_lower_ascii(const std::string &s)
{
    std::string out = s;
    for (char &c : out) {
        if (c >= 'A' && c <= 'Z') c = static_cast<char>(c - 'A' + 'a');
    }
    return out;
}

std::string sanitize_slug(const std::string &raw, const char *fallback)
{
    std::string out;
    out.reserve(raw.size());
    for (unsigned char uc : raw) {
        if (uc >= 'A' && uc <= 'Z') out.push_back(static_cast<char>(uc - 'A' + 'a'));
        else if ((uc >= 'a' && uc <= 'z') || (uc >= '0' && uc <= '9') || uc == '_' || uc == '-') {
            out.push_back(static_cast<char>(uc));
        } else if (uc == ' ') {
            out.push_back('_');
        }
    }
    while (!out.empty() && (out.front() == '_' || out.front() == '-')) out.erase(out.begin());
    while (!out.empty() && (out.back() == '_' || out.back() == '-')) out.pop_back();
    if (out.empty()) out = (fallback && fallback[0]) ? fallback : "item";
    if (out[0] >= '0' && out[0] <= '9') out = "c_" + out;
    if (out.size() > 64u) out.resize(64u);
    return out;
}

std::string escape_decl_str(const std::string &s)
{
    std::string out;
    out.reserve(s.size() + 4u);
    for (unsigned char uc : s) {
        if (uc == '"' || uc == '\\') {
            out.push_back('\\');
            out.push_back(static_cast<char>(uc));
        } else if (uc >= 0x20u && uc <= 0x7Eu) {
            out.push_back(static_cast<char>(uc));
        }
    }
    return out;
}

std::string normalize_rel_slashes(const std::string &rel)
{
    std::string out = rel;
    for (char &c : out) if (c == '\\') c = '/';
    while (!out.empty() && out.front() == '/') out.erase(out.begin());
    return out;
}

std::string join_win_path(const std::string &base, const std::string &rel)
{
    if (base.empty()) return rel;
    std::string out = base;
    for (char &c : out) if (c == '/') c = '\\';
    while (!out.empty() && out.back() == '\\') out.pop_back();
    std::string r = rel;
    for (char &c : r) if (c == '/') c = '\\';
    while (!r.empty() && r.front() == '\\') r.erase(r.begin());
    if (!r.empty()) {
        out.push_back('\\');
        out += r;
    }
    return out;
}

bool is_abs_path_str(const std::string &p)
{
    if (p.size() >= 2u && std::isalpha(static_cast<unsigned char>(p[0])) && p[1] == ':') return true;
    if (p.size() >= 2u && ((p[0] == '\\' && p[1] == '\\') || (p[0] == '/' && p[1] == '/'))) return true;
    return false;
}

bool file_exists_abs(const std::string &abs_path)
{
    DWORD attr = GetFileAttributesA(abs_path.c_str());
    return (attr != INVALID_FILE_ATTRIBUTES) && ((attr & FILE_ATTRIBUTE_DIRECTORY) == 0u);
}

bool read_bytes_abs(const std::string &abs_path, std::vector<uint8_t> &out)
{
    out.clear();
    FILE *fp = std::fopen(abs_path.c_str(), "rb");
    if (!fp) return false;
    std::fseek(fp, 0, SEEK_END);
    long sz = std::ftell(fp);
    std::rewind(fp);
    if (sz < 0) { std::fclose(fp); return false; }
    if (sz > 0) {
        out.resize(static_cast<size_t>(sz));
        size_t got = std::fread(out.data(), 1u, static_cast<size_t>(sz), fp);
        if (got != static_cast<size_t>(sz)) {
            std::fclose(fp);
            out.clear();
            return false;
        }
    }
    std::fclose(fp);
    return true;
}

bool read_text_abs(const std::string &abs_path, std::string &out)
{
    std::vector<uint8_t> b;
    if (!read_bytes_abs(abs_path, b)) return false;
    out.assign(reinterpret_cast<const char *>(b.data()), b.size());
    return true;
}

bool write_bytes_abs(const std::string &abs_path, const void *data, size_t len)
{
    ensure_parent_dirs_abs(abs_path);
    std::string tmp = abs_path + ".dftmp";
    FILE *fp = std::fopen(tmp.c_str(), "wb");
    if (!fp) return false;
    if (len > 0 && std::fwrite(data, 1u, len, fp) != len) {
        std::fclose(fp);
        DeleteFileA(tmp.c_str());
        return false;
    }
    std::fclose(fp);
    if (!MoveFileExA(tmp.c_str(), abs_path.c_str(), MOVEFILE_REPLACE_EXISTING | MOVEFILE_WRITE_THROUGH)) {
        DeleteFileA(tmp.c_str());
        return false;
    }
    return true;
}

bool ensure_mod_workspace(const char *mod_dir, std::string &out_salt, df_diag_list_t *diags)
{
    if (!mod_dir || !mod_dir[0]) {
        df_diag_add(diags, 0, DF_SEV_ERROR, "DF_COMP_INVALID_MOD_DIR", "", 0,
                    "Composer requires a non-empty mod_dir.");
        return false;
    }
    std::string mj_abs = join_win_path(mod_dir, "mod.json");
    if (!file_exists_abs(mj_abs)) {
        if (!df_studio_init_project(mod_dir, "composed_mod", "Doomforge Composed Mod",
                                    "Doomforge", "empty", diags)) {
            return false;
        }
    } else {
        if (!df_studio_ensure_layout(mod_dir, diags)) return false;
    }

    out_salt = "dfcomp01";
    std::string mj_txt;
    if (read_text_abs(mj_abs, mj_txt)) {
        JVal mj;
        if (json_parse(mj_txt.c_str(), mj)) {
            const JVal *sp = mj.get("snapmap-plus");
            std::string s = sp ? sp->str_or("salt", "") : mj.str_or("salt", "");
            if (s.size() == 8u && s[0] >= 'a' && s[0] <= 'z') {
                out_salt = s;
            }
        }
    }
    return true;
}

bool write_bytes_transactional(const char *mod_dir, const std::string &rel_path,
                               const void *data, size_t len, const char *actor_label,
                               df_diag_list_t *diags)
{
    std::string rel = normalize_rel_slashes(rel_path);
    if (!df_coedit_write_transactional(nullptr, mod_dir, rel.c_str(),
                                       static_cast<const unsigned char *>(data), len,
                                       actor_label ? actor_label : "composer", diags)) {
        return false;
    }
    return true;
}

bool write_text_transactional(const char *mod_dir, const std::string &rel_path,
                              const std::string &text, const char *actor_label,
                              df_diag_list_t *diags)
{
    return write_bytes_transactional(mod_dir, rel_path, text.data(), text.size(), actor_label, diags);
}

/* 3-way structural CST merge preserving hand-authored '//' comments AND recording
 * exact pre/post snapshots in .studio/local/undo.journal for Ctrl+Z / Ctrl+Y. */
bool write_cooked_decl_merged(const char *mod_dir, const std::string &rel_path,
                              const std::string &decl_text, const char *actor_label,
                              int *out_conflicts, df_diag_list_t *diags)
{
    std::string rel = normalize_rel_slashes(rel_path);
    std::string abs = join_win_path(mod_dir, rel);

    std::vector<uint8_t> prior_bytes;
    bool had_prior = file_exists_abs(abs) && read_bytes_abs(abs, prior_bytes);

    int conflicts = 0;
    if (!df_ledger_merge_or_write_cooked(mod_dir, rel.c_str(), decl_text.c_str(), &conflicts, diags)) {
        return false;
    }
    if (out_conflicts) *out_conflicts = conflicts;

    std::vector<uint8_t> merged_bytes;
    if (!read_bytes_abs(abs, merged_bytes)) return false;

    /* Restore prior disk state momentarily so df_undo_record_write snapshots the pre-merge file,
     * then atomically commit merged_bytes with matching post_sha256. */
    if (had_prior) {
        write_bytes_abs(abs, prior_bytes.data(), prior_bytes.size());
    } else {
        DeleteFileA(abs.c_str());
    }
    if (!df_undo_record_write(mod_dir, rel.c_str(), merged_bytes.data(), merged_bytes.size(),
                              actor_label ? actor_label : "composer", diags)) {
        return false;
    }
    return write_bytes_abs(abs, merged_bytes.data(), merged_bytes.size());
}

void parse_double_arr(const JVal *arr, double *dst, size_t n, const double *defaults)
{
    for (size_t i = 0; i < n; ++i) dst[i] = defaults ? defaults[i] : 0.0;
    if (!arr || !arr->is_arr()) return;
    for (size_t i = 0; i < n && i < arr->arr.size(); ++i) {
        if (arr->arr[i].is_num() && std::isfinite(arr->arr[i].num)) {
            dst[i] = arr->arr[i].num;
        }
    }
}

JVal make_double_arr(const double *src, size_t n)
{
    JVal a = JVal::make_arr();
    for (size_t i = 0; i < n; ++i) a.push(JVal::make_num(src[i]));
    return a;
}

/* =========================================================================
 * 1. WYSIWYG Snap-Grid HUD & 3D World-Screen Compiler (domain == "hud")
 * ========================================================================= */

namespace {

JVal make_hud_widget(const char *id, const char *type, const char *label,
                     const char *anchor, double ox, double oy, double w, double h,
                     const char *data_source, double r, double g, double b, double a,
                     int layer = 0, const char *callback = "", const char *cmd_arg = "")
{
    JVal o = JVal::make_obj();
    o.set("id", JVal::make_cstr(id));
    o.set("type", JVal::make_cstr(type));
    o.set("label", JVal::make_cstr(label));
    o.set("anchor", JVal::make_cstr(anchor));
    o.set("offset_x", JVal::make_num(ox));
    o.set("offset_y", JVal::make_num(oy));
    o.set("w", JVal::make_num(w));
    o.set("h", JVal::make_num(h));
    o.set("layer", JVal::make_int(layer));
    o.set("data_source", JVal::make_cstr(data_source));
    double col[4] = { r, g, b, a };
    o.set("rgba", make_double_arr(col, 4));
    if (callback && callback[0]) o.set("callback", JVal::make_cstr(callback));
    if (cmd_arg && cmd_arg[0]) o.set("command_arg", JVal::make_cstr(cmd_arg));
    return o;
}

bool build_hud_template_doc(const std::string &slug, const std::string &tpl_in, JVal &out, df_diag_list_t *diags)
{
    std::string tpl = to_lower_ascii(tpl_in.empty() ? "visor_combat" : tpl_in);
    if (tpl != "visor_combat" && tpl != "boss_arena_hud" &&
        tpl != "arcade_terminal_3d" && tpl != "coop_squad_hud") {
        df_diag_add(diags, 0, DF_SEV_ERROR, "DF_COMP_HUD_UNKNOWN_TEMPLATE", slug.c_str(), 0,
                    "Unknown HUD template (expected visor_combat, boss_arena_hud, arcade_terminal_3d, or coop_squad_hud).");
        return false;
    }

    out = JVal::make_obj();
    out.set("schema", JVal::make_cstr("doomforge.composer.hud/1"));
    out.set("domain", JVal::make_cstr("hud"));
    out.set("name", JVal::make_str(slug));
    out.set("template", JVal::make_str(tpl));
    out.set("grid_snap", JVal::make_int(8));
    out.set("safe_margin_x", JVal::make_num(48.0));
    out.set("safe_margin_y", JVal::make_num(36.0));
    out.set("telemetry_mode", JVal::make_cstr("combat_nominal"));

    JVal widgets = JVal::make_arr();

    if (tpl == "visor_combat") {
        out.set("title", JVal::make_cstr("Praetor Tactical Combat Visor"));
        out.set("description", JVal::make_cstr("Responsive 16:9/16:10/21:9 Praetor combat visor HUD with 3D keystone tilt."));
        out.set("is_world_screen", JVal::make_bool(false));
        out.set("enable_swf", JVal::make_bool(false));
        out.set("visor_tilt", JVal::make_bool(true));
        out.set("visor_yaw_deg", JVal::make_num(11.5));
        out.set("visor_pitch_deg", JVal::make_num(4.5));
        out.set("visor_curvature", JVal::make_num(0.18));

        widgets.push(make_hud_widget("hp_bar", "progress_bar", "HEALTH", "bottom_left",
                                     0.0, -48.0, 320.0, 28.0, "player.health", 0.18, 0.86, 0.96, 0.92, 1));
        widgets.push(make_hud_widget("armor_bar", "progress_bar", "ARMOR", "bottom_left",
                                     0.0, -8.0, 280.0, 20.0, "player.armor", 0.24, 0.92, 0.48, 0.90, 1));
        widgets.push(make_hud_widget("blood_punch_ring", "radial_meter", "BLOOD PUNCH", "bottom_left",
                                     336.0, -48.0, 64.0, 64.0, "net.var.blood_punch_pct", 0.98, 0.52, 0.14, 0.95, 1));
        widgets.push(make_hud_widget("ammo_readout", "sdf_text", "AMMO", "bottom_right",
                                     0.0, -24.0, 240.0, 56.0, "weapon.clip", 0.92, 0.96, 1.00, 0.96, 1));
        widgets.push(make_hud_widget("frag_icon", "icon_sprite", "EQUIPMENT", "bottom_right",
                                     -256.0, -24.0, 56.0, 56.0, "equipment.ready", 0.40, 0.92, 0.72, 0.90, 1));
        widgets.push(make_hud_widget("center_reticle", "reticle", "RETICLE", "center",
                                     0.0, 0.0, 48.0, 48.0, "weapon.spread", 0.85, 0.98, 1.00, 0.88, 2));
    } else if (tpl == "boss_arena_hud") {
        out.set("title", JVal::make_cstr("Hell Arena Boss Telemetry Overlay"));
        out.set("description", JVal::make_cstr("Top-anchored segmented boss health, phase shield radial, and BSW v23 title banner."));
        out.set("is_world_screen", JVal::make_bool(false));
        out.set("enable_swf", JVal::make_bool(true));
        out.set("visor_tilt", JVal::make_bool(true));
        out.set("visor_yaw_deg", JVal::make_num(8.0));
        out.set("visor_pitch_deg", JVal::make_num(3.0));
        out.set("visor_curvature", JVal::make_num(0.12));

        widgets.push(make_hud_widget("boss_title", "sdf_text", "CYBER OVERLORD", "top_center",
                                     0.0, 8.0, 520.0, 32.0, "net.var.boss_title", 1.00, 0.82, 0.36, 0.96, 1));
        widgets.push(make_hud_widget("boss_hp", "progress_bar", "BOSS VITALITY", "top_center",
                                     0.0, 48.0, 640.0, 24.0, "net.var.boss_hp_pct", 0.95, 0.22, 0.18, 0.95, 1));
        widgets.push(make_hud_widget("phase_shield", "radial_meter", "SIPHON SHIELD", "top_right",
                                     0.0, 16.0, 72.0, 72.0, "net.var.boss_shield_pct", 0.32, 0.84, 1.00, 0.92, 1));
        widgets.push(make_hud_widget("hazard_badge", "icon_sprite", "ARENA HAZARD", "top_left",
                                     0.0, 16.0, 64.0, 64.0, "net.var.hazard_active", 1.00, 0.44, 0.12, 0.92, 1));
        widgets.push(make_hud_widget("player_hp_compact", "progress_bar", "SLAYER HP", "bottom_left",
                                     0.0, -16.0, 288.0, 24.0, "player.health", 0.20, 0.88, 0.96, 0.92, 1));
        widgets.push(make_hud_widget("arena_reticle", "reticle", "BOSS RETICLE", "center",
                                     0.0, 0.0, 40.0, 40.0, "weapon.spread", 1.00, 0.90, 0.72, 0.90, 2));
    } else if (tpl == "arcade_terminal_3d") {
        out.set("title", JVal::make_cstr("UAC Lazarus 3D Diegetic Terminal & Arcade Screen"));
        out.set("description", JVal::make_cstr("Interactive in-world 3D BSW v23 idGuiEntity terminal with co-op host callbacks."));
        out.set("is_world_screen", JVal::make_bool(true));
        out.set("enable_swf", JVal::make_bool(true));
        out.set("world_width", JVal::make_num(56.0));
        out.set("world_height", JVal::make_num(31.5));
        out.set("visor_tilt", JVal::make_bool(false));
        out.set("visor_yaw_deg", JVal::make_num(0.0));
        out.set("visor_pitch_deg", JVal::make_num(0.0));
        out.set("visor_curvature", JVal::make_num(0.0));

        widgets.push(make_hud_widget("term_header", "sdf_text", "UAC SECURITY TERMINAL // LEVEL 4", "top_center",
                                     0.0, 16.0, 880.0, 56.0, "net.var.terminal_status", 0.42, 0.92, 1.00, 1.00, 1));
        widgets.push(make_hud_widget("term_charge", "progress_bar", "ARGENT CAPACITOR", "center",
                                     0.0, -96.0, 720.0, 32.0, "net.var.argent_charge", 0.25, 0.96, 0.62, 0.95, 1));
        widgets.push(make_hud_widget("term_emblem", "icon_sprite", "UAC SEAL", "top_left",
                                     16.0, 16.0, 64.0, 64.0, "net.var.lock_state", 0.45, 0.90, 1.00, 0.95, 1));
        widgets.push(make_hud_widget("btn_unlock", "world_button", "AUTHORIZE AIRLOCK", "bottom_left",
                                     128.0, -80.0, 360.0, 96.0, "net.var.airlock_open", 0.18, 0.82, 0.54, 0.96, 2,
                                     "ShowGui_AcceptCallback", "authorize_airlock"));
        widgets.push(make_hud_widget("btn_purge", "world_button", "VENT CHAMBER", "bottom_right",
                                     -128.0, -80.0, 360.0, 96.0, "net.var.chamber_purge", 0.92, 0.36, 0.18, 0.96, 2,
                                     "ShowGui_CancelCallback", "vent_chamber"));
    } else {
        /* coop_squad_hud */
        out.set("title", JVal::make_cstr("Co-op Vanguard Squad Telemetry HUD"));
        out.set("description", JVal::make_cstr("2-4 peer co-op squad status cards, revive radial, and shared objective readout."));
        out.set("is_world_screen", JVal::make_bool(false));
        out.set("enable_swf", JVal::make_bool(false));
        out.set("visor_tilt", JVal::make_bool(true));
        out.set("visor_yaw_deg", JVal::make_num(9.5));
        out.set("visor_pitch_deg", JVal::make_num(3.5));
        out.set("visor_curvature", JVal::make_num(0.15));

        widgets.push(make_hud_widget("squad_peer_1", "coop_card", "PEER 01 // HOST", "center_left",
                                     0.0, -88.0, 256.0, 64.0, "net.var.peer1_hp", 0.24, 0.88, 0.98, 0.92, 1));
        widgets.push(make_hud_widget("squad_peer_2", "coop_card", "PEER 02 // VANGUARD", "center_left",
                                     0.0, -8.0, 256.0, 64.0, "net.var.peer2_hp", 0.32, 0.94, 0.62, 0.92, 1));
        widgets.push(make_hud_widget("revive_beacon", "radial_meter", "REVIVE LINK", "top_right",
                                     0.0, 16.0, 64.0, 64.0, "net.var.revive_pct", 0.98, 0.76, 0.20, 0.94, 1));
        widgets.push(make_hud_widget("coop_objective", "sdf_text", "DEFEND EXTRACTION CONDUIT", "top_center",
                                     0.0, 16.0, 560.0, 36.0, "net.var.objective_text", 0.88, 0.96, 1.00, 0.95, 1));
        widgets.push(make_hud_widget("local_hp", "progress_bar", "VITALITY", "bottom_left",
                                     0.0, -24.0, 304.0, 28.0, "player.health", 0.18, 0.86, 0.96, 0.94, 1));
        widgets.push(make_hud_widget("local_ammo", "sdf_text", "CLIP", "bottom_right",
                                     0.0, -24.0, 224.0, 48.0, "weapon.clip", 0.94, 0.98, 1.00, 0.96, 1));
        widgets.push(make_hud_widget("squad_reticle", "reticle", "SQUAD RETICLE", "center",
                                     0.0, 0.0, 44.0, 44.0, "weapon.spread", 0.82, 0.98, 0.92, 0.88, 2));
    }

    out.set("widgets", std::move(widgets));
    return true;
}

struct TelemetrySample {
    double value = 100.0;
    double norm_01 = 1.0;
    std::string display_text;
};

TelemetrySample simulate_widget_telemetry(const std::string &wtype, const std::string &label,
                                          const std::string &src, const std::string &mode)
{
    TelemetrySample t;
    bool low_hp = (mode == "low_health_critical");
    bool downed = (mode == "coop_teammate_downed");

    if (src == "player.health") {
        t.value = low_hp ? 18.0 : 100.0;
        t.norm_01 = t.value / 100.0;
        char b[64];
        std::snprintf(b, sizeof(b), "%s %d", label.c_str(), static_cast<int>(t.value));
        t.display_text = b;
    } else if (src == "player.armor") {
        t.value = low_hp ? 0.0 : 75.0;
        t.norm_01 = t.value / 100.0;
        char b[64];
        std::snprintf(b, sizeof(b), "%s %d", label.c_str(), static_cast<int>(t.value));
        t.display_text = b;
    } else if (src == "weapon.clip" || src == "weapon.reserve") {
        t.value = (mode == "chainsaw_low_fuel") ? 1.0 : 42.0;
        t.norm_01 = std::clamp(t.value / 60.0, 0.0, 1.0);
        char b[64];
        std::snprintf(b, sizeof(b), "%d / 180", static_cast<int>(t.value));
        t.display_text = b;
    } else if (src.find("boss_hp") != std::string::npos) {
        t.value = 68.5;
        t.norm_01 = 0.685;
        t.display_text = "68.5%";
    } else if (src.find("peer2") != std::string::npos && downed) {
        t.value = 0.0;
        t.norm_01 = 0.0;
        t.display_text = label + " [BLEEDOUT]";
    } else if (wtype == "coop_card") {
        t.value = 92.0;
        t.norm_01 = 0.92;
        t.display_text = label + " [92 HP]";
    } else if (wtype == "radial_meter") {
        t.value = (mode == "glory_kill_ready") ? 100.0 : 80.0;
        t.norm_01 = t.value / 100.0;
        char b[64];
        std::snprintf(b, sizeof(b), "%d%%", static_cast<int>(t.value));
        t.display_text = b;
    } else if (wtype == "world_button") {
        t.value = 1.0;
        t.norm_01 = 1.0;
        t.display_text = "[ " + label + " ]";
    } else if (wtype == "reticle") {
        t.value = 1.25;
        t.norm_01 = 0.25;
        t.display_text = "+";
    } else if (wtype == "icon_sprite") {
        t.value = 1.0;
        t.norm_01 = 1.0;
        t.display_text = label;
    } else {
        t.value = 84.0;
        t.norm_01 = 0.84;
        t.display_text = label.empty() ? src : label;
    }
    return t;
}

void anchor_base_xy(const std::string &anchor, double vw, double vh,
                    double mx, double my, double ww, double wh,
                    double &out_x, double &out_y)
{
    std::string a = to_lower_ascii(anchor);
    if (a == "top_left") {
        out_x = mx;
        out_y = my;
    } else if (a == "top_center") {
        out_x = 0.5 * (vw - ww);
        out_y = my;
    } else if (a == "top_right") {
        out_x = vw - mx - ww;
        out_y = my;
    } else if (a == "center_left") {
        out_x = mx;
        out_y = 0.5 * (vh - wh);
    } else if (a == "center_right") {
        out_x = vw - mx - ww;
        out_y = 0.5 * (vh - wh);
    } else if (a == "bottom_left") {
        out_x = mx;
        out_y = vh - my - wh;
    } else if (a == "bottom_center") {
        out_x = 0.5 * (vw - ww);
        out_y = vh - my - wh;
    } else if (a == "bottom_right") {
        out_x = vw - mx - ww;
        out_y = vh - my - wh;
    } else {
        /* center */
        out_x = 0.5 * (vw - ww);
        out_y = 0.5 * (vh - wh);
    }
}

/* Praetor 3D visor-tilt keystone corner projection: peripheral left/right HUD panels
 * angle inward toward the Slayer's eye line while staying convex and inside viewport bounds. */
void project_visor_quad(double x, double y, double w, double h,
                        double vw, double vh, bool tilt_on,
                        double yaw_deg, double pitch_deg, double curvature,
                        double out_px[4][2])
{
    const double raw[4][2] = {
        { x,     y     },
        { x + w, y     },
        { x + w, y + h },
        { x,     y + h }
    };
    if (!tilt_on || (std::fabs(yaw_deg) < 1e-4 && std::fabs(pitch_deg) < 1e-4 && std::fabs(curvature) < 1e-4)) {
        for (int i = 0; i < 4; ++i) {
            out_px[i][0] = raw[i][0];
            out_px[i][1] = raw[i][1];
        }
        return;
    }

    const double cx = 0.5 * vw;
    const double cy = 0.5 * vh;
    const double wcx = (x + 0.5 * w - cx) / std::max(1.0, cx); /* [-1..1] */
    const double yaw_rad = yaw_deg * (3.14159265358979323846 / 180.0);
    const double pitch_rad = pitch_deg * (3.14159265358979323846 / 180.0);

    /* Signed inward yaw: left widgets rotate +yaw, right widgets rotate -yaw */
    const double panel_yaw = -wcx * yaw_rad;
    const double focal = 1.65;

    for (int i = 0; i < 4; ++i) {
        double nx = (raw[i][0] - cx) / std::max(1.0, cx);
        double ny = (raw[i][1] - cy) / std::max(1.0, cy);
        double lx = (raw[i][0] - (x + 0.5 * w)) / std::max(1.0, cx);

        double z = lx * std::sin(panel_yaw) + ny * std::sin(pitch_rad) * 0.25 + curvature * (nx * nx) * 0.18;
        double persp = focal / std::max(0.45, focal + z);

        double px = cx + (nx * persp) * cx;
        double py = cy + (ny * persp + curvature * (nx * nx) * (ny >= 0.0 ? -0.025 : 0.025)) * cy;

        out_px[i][0] = px;
        out_px[i][1] = py;
    }
}

bool quad_is_convex(const double q[4][2])
{
    int pos_sign = 0, neg_sign = 0;
    for (int i = 0; i < 4; ++i) {
        int j = (i + 1) & 3;
        int k = (i + 2) & 3;
        double dx1 = q[j][0] - q[i][0];
        double dy1 = q[j][1] - q[i][1];
        double dx2 = q[k][0] - q[j][0];
        double dy2 = q[k][1] - q[j][1];
        double cross = dx1 * dy2 - dy1 * dx2;
        if (cross > 1e-5) ++pos_sign;
        else if (cross < -1e-5) ++neg_sign;
    }
    return (pos_sign == 4 && neg_sign == 0) || (neg_sign == 4 && pos_sign == 0);
}

JVal evaluate_hud_preview_dom(const JVal &doc)
{
    std::string slug = sanitize_slug(doc.str_or("name", "visor_hud"), "visor_hud");
    std::string mode = doc.str_or("telemetry_mode", "combat_nominal");
    bool is_world = doc.bool_or("is_world_screen", false);
    bool enable_swf = is_world || doc.bool_or("enable_swf", false) || doc.bool_or("custom_swf_layer", false);
    bool tilt_on = !is_world && doc.bool_or("visor_tilt", true);
    double yaw_deg = doc.num_or("visor_yaw_deg", 10.0);
    double pitch_deg = doc.num_or("visor_pitch_deg", 3.5);
    double curvature = doc.num_or("visor_curvature", 0.15);
    double snap = std::max(1.0, doc.num_or("grid_snap", 8.0));
    double safe_x = std::max(0.0, doc.num_or("safe_margin_x", 48.0));
    double safe_y = std::max(0.0, doc.num_or("safe_margin_y", 36.0));

    struct AspectSpec { const char *key; int w; int h; };
    static const AspectSpec kAspects[3] = {
        { "16:9",  1920, 1080 },
        { "16:10", 1920, 1200 },
        { "21:9",  2560, 1080 }
    };

    const JVal *warr = doc.get("widgets");
    JVal aspects_obj = JVal::make_obj();
    JVal primary_widgets_16_9 = JVal::make_arr();
    JVal telemetry_map = JVal::make_obj();

    bool all_in_bounds = true;
    bool any_overlaps = false;
    int total_clip_hazards = 0;

    for (int ai = 0; ai < 3; ++ai) {
        const double vw = static_cast<double>(kAspects[ai].w);
        const double vh = static_cast<double>(kAspects[ai].h);
        const double scale_h = vh / 1080.0;

        struct RectBox { double x0, y0, x1, y1; int layer; };
        std::vector<RectBox> placed;
        JVal eval_widgets = JVal::make_arr();
        int aspect_clips = 0;
        int aspect_overlaps = 0;

        if (warr && warr->is_arr()) {
            for (size_t wi = 0; wi < warr->arr.size(); ++wi) {
                const JVal &w = warr->arr[wi];
                std::string wid = w.str_or("id", ("w_" + std::to_string(wi)).c_str());
                std::string wtype = w.str_or("type", "progress_bar");
                std::string wlabel = w.str_or("label", wid.c_str());
                std::string anchor = w.str_or("anchor", "center");
                std::string dsrc = w.str_or("data_source", "player.health");
                int layer = static_cast<int>(w.int_or("layer", 0));

                double ww = std::max(8.0, std::round((w.num_or("w", 160.0) * scale_h) / snap) * snap);
                double wh = std::max(8.0, std::round((w.num_or("h", 32.0) * scale_h) / snap) * snap);
                double ox = std::round((w.num_or("offset_x", 0.0) * scale_h) / snap) * snap;
                double oy = std::round((w.num_or("offset_y", 0.0) * scale_h) / snap) * snap;

                double bx = 0.0, by = 0.0;
                anchor_base_xy(anchor, vw, vh, safe_x * scale_h, safe_y * scale_h, ww, wh, bx, by);
                double rx = bx + ox;
                double ry = by + oy;

                double qpx[4][2];
                project_visor_quad(rx, ry, ww, wh, vw, vh, tilt_on, yaw_deg, pitch_deg, curvature, qpx);
                bool convex = quad_is_convex(qpx);
                bool in_bounds = (rx >= 0.0 && ry >= 0.0 && rx + ww <= vw && ry + wh <= vh);
                for (int c = 0; c < 4; ++c) {
                    if (qpx[c][0] < 0.0 || qpx[c][0] > vw || qpx[c][1] < 0.0 || qpx[c][1] > vh) {
                        in_bounds = false;
                    }
                }
                if (!in_bounds) {
                    all_in_bounds = false;
                    ++aspect_clips;
                    ++total_clip_hazards;
                }

                for (const auto &pr : placed) {
                    if (pr.layer != layer) continue;
                    bool sep = (rx + ww <= pr.x0 + 1.0) || (pr.x1 <= rx + 1.0) ||
                               (ry + wh <= pr.y0 + 1.0) || (pr.y1 <= ry + 1.0);
                    if (!sep) {
                        any_overlaps = true;
                        ++aspect_overlaps;
                    }
                }
                placed.push_back(RectBox{ rx, ry, rx + ww, ry + wh, layer });

                TelemetrySample ts = simulate_widget_telemetry(wtype, wlabel, dsrc, mode);
                if (ai == 0) {
                    telemetry_map.set(dsrc, JVal::make_num(ts.value));
                }

                double col_def[4] = { 0.20, 0.88, 0.96, 0.92 };
                double rgba[4];
                parse_double_arr(w.get("rgba"), rgba, 4, col_def);

                JVal ew = JVal::make_obj();
                ew.set("id", JVal::make_str(wid));
                ew.set("type", JVal::make_str(wtype));
                ew.set("label", JVal::make_str(wlabel));
                ew.set("anchor", JVal::make_str(anchor));
                ew.set("data_source", JVal::make_str(dsrc));
                ew.set("layer", JVal::make_int(layer));
                ew.set("x", JVal::make_num(rx));
                ew.set("y", JVal::make_num(ry));
                ew.set("w", JVal::make_num(ww));
                ew.set("h", JVal::make_num(wh));
                double nrect[4] = { rx / vw, ry / vh, ww / vw, wh / vh };
                ew.set("norm_rect", make_double_arr(nrect, 4));

                JVal qpx_arr = JVal::make_arr();
                JVal qnm_arr = JVal::make_arr();
                for (int c = 0; c < 4; ++c) {
                    qpx_arr.push(make_double_arr(qpx[c], 2));
                    double qn[2] = { qpx[c][0] / vw, qpx[c][1] / vh };
                    qnm_arr.push(make_double_arr(qn, 2));
                }
                ew.set("quad_px", std::move(qpx_arr));
                ew.set("quad_norm", std::move(qnm_arr));
                ew.set("rgba", make_double_arr(rgba, 4));
                ew.set("sim_value", JVal::make_num(ts.value));
                ew.set("sim_norm_01", JVal::make_num(ts.norm_01));
                ew.set("display_text", JVal::make_str(ts.display_text));
                ew.set("in_bounds", JVal::make_bool(in_bounds));
                ew.set("is_convex", JVal::make_bool(convex));
                if (w.has("callback")) ew.set("callback", JVal::make_str(w.str_or("callback")));
                if (w.has("command_arg")) ew.set("command_arg", JVal::make_str(w.str_or("command_arg")));

                eval_widgets.push(ew);
                if (ai == 0) primary_widgets_16_9.push(std::move(ew));
            }
        }

        JVal ao = JVal::make_obj();
        ao.set("aspect", JVal::make_cstr(kAspects[ai].key));
        ao.set("width", JVal::make_int(kAspects[ai].w));
        ao.set("height", JVal::make_int(kAspects[ai].h));
        ao.set("clipping_count", JVal::make_int(aspect_clips));
        ao.set("overlap_count", JVal::make_int(aspect_overlaps));
        ao.set("widgets", std::move(eval_widgets));
        aspects_obj.set(kAspects[ai].key, std::move(ao));
    }

    JVal res = JVal::make_obj();
    res.set("ok", JVal::make_bool(true));
    res.set("domain", JVal::make_cstr("hud"));
    res.set("name", JVal::make_str(slug));
    res.set("is_world_screen", JVal::make_bool(is_world));
    res.set("enable_swf", JVal::make_bool(enable_swf));
    res.set("visor_tilt", JVal::make_bool(tilt_on));
    res.set("telemetry_mode", JVal::make_str(mode));
    res.set("all_in_bounds", JVal::make_bool(all_in_bounds));
    res.set("has_overlaps", JVal::make_bool(any_overlaps));
    res.set("clipping_hazard_count", JVal::make_int(total_clip_hazards));
    res.set("telemetry", std::move(telemetry_map));
    res.set("widgets", std::move(primary_widgets_16_9));
    res.set("aspects", std::move(aspects_obj));
    return res;
}

/* Build declarative BSW v23 .ui.json for df_cook_swf -> movies/guis/<name>.bswf + .bimage */
JVal build_hud_bsw23_ui_json(const std::string &slug, const JVal &doc, const JVal &preview_16_9)
{
    const double fw = 1280.0;
    const double fh = 720.0;
    const double sx = fw / 1920.0;
    const double sy = fh / 1080.0;

    JVal root = JVal::make_obj();
    root.set("format", JVal::make_cstr("doom2016_bsw_v23"));
    root.set("timestamp", JVal::make_int(20160513));
    root.set("frame_width", JVal::make_num(fw));
    root.set("frame_height", JVal::make_num(fh));
    root.set("frame_rate", JVal::make_num(60.0));

    /* 1. Embedded 32x16 RGBA scanline badge packed into 128-aligned FMT_DXT5 .bimage */
    JVal images = JVal::make_arr();
    {
        JVal im = JVal::make_obj();
        im.set("id", JVal::make_int(1));
        im.set("material", JVal::make_cstr("."));
        im.set("width", JVal::make_int(32));
        im.set("height", JVal::make_int(16));
        JVal px = JVal::make_arr();
        for (int y = 0; y < 16; ++y) {
            for (int x = 0; x < 32; ++x) {
                bool border = (x < 3 || x >= 29 || y < 2 || y >= 14);
                bool scan = ((y & 1) == 0);
                px.push(JVal::make_int(border ? 80 : 28));
                px.push(JVal::make_int(border ? 232 : (scan ? 156 : 112)));
                px.push(JVal::make_int(border ? 255 : (scan ? 224 : 180)));
                px.push(JVal::make_int(255));
            }
        }
        im.set("pixels_rgba", std::move(px));
        images.push(std::move(im));
    }
    root.set("images", std::move(images));

    /* 2. Embedded BSW v23 vector font (id = 2) */
    JVal fonts = JVal::make_arr();
    {
        JVal fn = JVal::make_obj();
        fn.set("id", JVal::make_int(2));
        fn.set("name", JVal::make_cstr("Eurostileconreg"));
        fn.set("ascent", JVal::make_int(800));
        fn.set("descent", JVal::make_int(200));
        fn.set("leading", JVal::make_int(100));
        JVal glyphs = JVal::make_arr();
        for (int cp = 32; cp <= 90; ++cp) {
            JVal gl = JVal::make_obj();
            gl.set("code", JVal::make_int(cp));
            gl.set("advance", JVal::make_int(cp == 32 ? 280 : 540));
            if (cp != 32) {
                JVal vs = JVal::make_arr();
                double p0[2] = { 40.0, -720.0 }, p1[2] = { 460.0, -720.0 };
                double p2[2] = { 460.0, 0.0 },   p3[2] = { 40.0, 0.0 };
                vs.push(make_double_arr(p0, 2));
                vs.push(make_double_arr(p1, 2));
                vs.push(make_double_arr(p2, 2));
                vs.push(make_double_arr(p3, 2));
                gl.set("verts", std::move(vs));
                JVal ix = JVal::make_arr();
                ix.push(JVal::make_int(0)); ix.push(JVal::make_int(2)); ix.push(JVal::make_int(1));
                ix.push(JVal::make_int(0)); ix.push(JVal::make_int(3)); ix.push(JVal::make_int(2));
                gl.set("indices", std::move(ix));
            }
            glyphs.push(std::move(gl));
        }
        fn.set("glyphs", std::move(glyphs));
        fonts.push(std::move(fn));
    }
    root.set("fonts", std::move(fonts));

    JVal shapes = JVal::make_arr();
    JVal edit_texts = JVal::make_arr();
    JVal sprites = JVal::make_arr();
    JVal main_cmds = JVal::make_arr();

    int next_id = 3;
    int next_depth = 1;

    auto add_rect_shape = [&](double x0, double y0, double x1, double y1,
                              int r, int g, int b, int a, int img_id) -> int {
        int sid = next_id++;
        JVal sh = JVal::make_obj();
        sh.set("id", JVal::make_int(sid));
        double bnds[4] = { x0, y0, x1, y1 };
        sh.set("bounds", make_double_arr(bnds, 4));
        JVal fills = JVal::make_arr();
        JVal fd = JVal::make_obj();
        if (img_id > 0) {
            fd.set("type", JVal::make_int(65));
            fd.set("image_id", JVal::make_int(img_id));
        } else {
            fd.set("type", JVal::make_int(0));
            JVal col = JVal::make_arr();
            col.push(JVal::make_int(r));
            col.push(JVal::make_int(g));
            col.push(JVal::make_int(b));
            col.push(JVal::make_int(a));
            fd.set("color", std::move(col));
        }
        JVal vs = JVal::make_arr();
        double v0[2] = { x0, y0 }, v1[2] = { x1, y0 }, v2[2] = { x1, y1 }, v3[2] = { x0, y1 };
        vs.push(make_double_arr(v0, 2));
        vs.push(make_double_arr(v1, 2));
        vs.push(make_double_arr(v2, 2));
        vs.push(make_double_arr(v3, 2));
        fd.set("verts", std::move(vs));
        JVal ix = JVal::make_arr();
        ix.push(JVal::make_int(0)); ix.push(JVal::make_int(1)); ix.push(JVal::make_int(2));
        ix.push(JVal::make_int(0)); ix.push(JVal::make_int(2)); ix.push(JVal::make_int(3));
        fd.set("indices", std::move(ix));
        fills.push(std::move(fd));
        sh.set("fill_draws", std::move(fills));
        shapes.push(std::move(sh));
        return sid;
    };

    /* Backdrop + image emblem */
    int bg_id = add_rect_shape(24.0, 24.0, fw - 24.0, fh - 24.0, 10, 22, 34, 210, 0);
    {
        JVal pc = JVal::make_obj();
        pc.set("tag", JVal::make_int(26));
        pc.set("depth", JVal::make_int(next_depth++));
        pc.set("character_id", JVal::make_int(bg_id));
        main_cmds.push(std::move(pc));
    }
    int emb_id = add_rect_shape(48.0, 40.0, 144.0, 88.0, 255, 255, 255, 255, 1);
    {
        JVal pc = JVal::make_obj();
        pc.set("tag", JVal::make_int(26));
        pc.set("depth", JVal::make_int(next_depth++));
        pc.set("character_id", JVal::make_int(emb_id));
        main_cmds.push(std::move(pc));
    }

    const JVal *wlist = preview_16_9.get("widgets");
    if (wlist && wlist->is_arr()) {
        for (size_t i = 0; i < wlist->arr.size(); ++i) {
            const JVal &w = wlist->arr[i];
            std::string wid = sanitize_slug(w.str_or("id", "widget"), "widget");
            std::string wtype = w.str_or("type", "progress_bar");
            double x0 = std::clamp(w.num_or("x", 64.0) * sx, 0.0, fw - 16.0);
            double y0 = std::clamp(w.num_or("y", 64.0) * sy, 0.0, fh - 16.0);
            double ww = std::clamp(w.num_or("w", 160.0) * sx, 16.0, fw);
            double wh = std::clamp(w.num_or("h", 40.0) * sy, 16.0, fh);
            double col_d[4] = { 0.25, 0.88, 0.96, 0.92 };
            double rgba[4];
            parse_double_arr(w.get("rgba"), rgba, 4, col_d);
            int cr = std::clamp(static_cast<int>(std::llround(rgba[0] * 255.0)), 0, 255);
            int cg = std::clamp(static_cast<int>(std::llround(rgba[1] * 255.0)), 0, 255);
            int cb = std::clamp(static_cast<int>(std::llround(rgba[2] * 255.0)), 0, 255);
            int ca = std::clamp(static_cast<int>(std::llround(rgba[3] * 255.0)), 32, 255);

            if (wtype == "world_button") {
                int normal_sh = add_rect_shape(0.0, 0.0, ww, wh, cr, cg, cb, ca, 0);
                int active_sh = add_rect_shape(0.0, 0.0, ww, wh,
                                               std::min(255, cr + 40), std::min(255, cg + 40), std::min(255, cb + 40), 255, 0);
                int lbl_et = next_id++;
                {
                    JVal et = JVal::make_obj();
                    et.set("id", JVal::make_int(lbl_et));
                    et.set("font_id", JVal::make_int(2));
                    et.set("font_height", JVal::make_int(380));
                    double eb[4] = { 8.0, 8.0, ww - 8.0, wh - 8.0 };
                    et.set("bounds", make_double_arr(eb, 4));
                    et.set("variable", JVal::make_str("g_btn_" + wid));
                    et.set("initial_text", JVal::make_str(w.str_or("label", wid.c_str())));
                    et.set("align", JVal::make_cstr("center"));
                    et.set("readonly", JVal::make_bool(true));
                    JVal tc = JVal::make_arr();
                    tc.push(JVal::make_int(245)); tc.push(JVal::make_int(252));
                    tc.push(JVal::make_int(255)); tc.push(JVal::make_int(255));
                    et.set("color", std::move(tc));
                    edit_texts.push(std::move(et));
                }

                int sp_id = next_id++;
                JVal sp = JVal::make_obj();
                sp.set("id", JVal::make_int(sp_id));
                sp.set("frame_count", JVal::make_int(2));
                JVal flbls = JVal::make_arr();
                {
                    JVal f1 = JVal::make_obj(); f1.set("frame", JVal::make_int(1)); f1.set("label", JVal::make_cstr("up"));
                    JVal f2 = JVal::make_obj(); f2.set("frame", JVal::make_int(2)); f2.set("label", JVal::make_cstr("press"));
                    flbls.push(std::move(f1)); flbls.push(std::move(f2));
                }
                sp.set("frame_labels", std::move(flbls));

                JVal frames = JVal::make_arr();
                for (int fi = 0; fi < 2; ++fi) {
                    JVal fo = JVal::make_obj();
                    JVal fcmds = JVal::make_arr();
                    JVal pbg = JVal::make_obj();
                    pbg.set("tag", JVal::make_int(26));
                    pbg.set("depth", JVal::make_int(1));
                    pbg.set("character_id", JVal::make_int(fi == 0 ? normal_sh : active_sh));
                    fcmds.push(std::move(pbg));

                    if (fi == 0) {
                        JVal plb = JVal::make_obj();
                        plb.set("tag", JVal::make_int(26));
                        plb.set("depth", JVal::make_int(2));
                        plb.set("character_id", JVal::make_int(lbl_et));
                        fcmds.push(std::move(plb));

                        JVal da = JVal::make_obj();
                        da.set("tag", JVal::make_int(12));
                        JVal acts = JVal::make_arr();
                        JVal st = JVal::make_obj(); st.set("op", JVal::make_cstr("stop"));
                        acts.push(std::move(st));
                        da.set("actions", std::move(acts));
                        fcmds.push(std::move(da));
                    } else {
                        JVal da = JVal::make_obj();
                        da.set("tag", JVal::make_int(12));
                        JVal acts = JVal::make_arr();
                        JVal cb_op = JVal::make_obj();
                        cb_op.set("op", JVal::make_cstr("gui_callback"));
                        cb_op.set("callback", JVal::make_str(w.str_or("callback", "ShowGui_AcceptCallback")));
                        JVal args = JVal::make_arr();
                        args.push(JVal::make_str(w.str_or("command_arg", wid.c_str())));
                        cb_op.set("args", std::move(args));
                        acts.push(std::move(cb_op));
                        JVal st = JVal::make_obj(); st.set("op", JVal::make_cstr("stop"));
                        acts.push(std::move(st));
                        da.set("actions", std::move(acts));
                        fcmds.push(std::move(da));
                    }
                    fo.set("commands", std::move(fcmds));
                    frames.push(std::move(fo));
                }
                sp.set("frames", std::move(frames));
                sprites.push(std::move(sp));

                JVal pc = JVal::make_obj();
                pc.set("tag", JVal::make_int(70));
                pc.set("depth", JVal::make_int(next_depth++));
                pc.set("character_id", JVal::make_int(sp_id));
                pc.set("name", JVal::make_str(wid));
                pc.set("x", JVal::make_num(x0));
                pc.set("y", JVal::make_num(y0));
                main_cmds.push(std::move(pc));
            } else if (wtype == "sdf_text" || wtype == "coop_card") {
                int et_id = next_id++;
                JVal et = JVal::make_obj();
                et.set("id", JVal::make_int(et_id));
                et.set("font_id", JVal::make_int(2));
                et.set("font_height", JVal::make_int(420));
                double eb[4] = { x0, y0, x0 + ww, y0 + wh };
                et.set("bounds", make_double_arr(eb, 4));
                et.set("variable", JVal::make_str("g_" + wid));
                et.set("initial_text", JVal::make_str(w.str_or("display_text", w.str_or("label", wid.c_str()).c_str())));
                et.set("align", JVal::make_cstr("center"));
                et.set("readonly", JVal::make_bool(true));
                JVal tc = JVal::make_arr();
                tc.push(JVal::make_int(cr)); tc.push(JVal::make_int(cg));
                tc.push(JVal::make_int(cb)); tc.push(JVal::make_int(255));
                et.set("color", std::move(tc));
                edit_texts.push(std::move(et));

                JVal pc = JVal::make_obj();
                pc.set("tag", JVal::make_int(26));
                pc.set("depth", JVal::make_int(next_depth++));
                pc.set("character_id", JVal::make_int(et_id));
                main_cmds.push(std::move(pc));
            } else {
                int sh_id = add_rect_shape(x0, y0, x0 + ww, y0 + wh, cr, cg, cb, ca, 0);
                JVal pc = JVal::make_obj();
                pc.set("tag", JVal::make_int(26));
                pc.set("depth", JVal::make_int(next_depth++));
                pc.set("character_id", JVal::make_int(sh_id));
                main_cmds.push(std::move(pc));
            }
        }
    }

    /* Root Tag 12 DoAction */
    {
        JVal da = JVal::make_obj();
        da.set("tag", JVal::make_int(12));
        JVal acts = JVal::make_arr();
        JVal rdy = JVal::make_obj();
        rdy.set("op", JVal::make_cstr("gui_callback"));
        rdy.set("callback", JVal::make_cstr("ShowGui_ReadyCallback"));
        JVal args = JVal::make_arr();
        args.push(JVal::make_str(slug));
        rdy.set("args", std::move(args));
        acts.push(std::move(rdy));
        JVal st = JVal::make_obj(); st.set("op", JVal::make_cstr("stop"));
        acts.push(std::move(st));
        da.set("actions", std::move(acts));
        main_cmds.push(std::move(da));
    }

    root.set("shapes", std::move(shapes));
    root.set("edit_texts", std::move(edit_texts));
    root.set("sprites", std::move(sprites));

    JVal main_sp = JVal::make_obj();
    main_sp.set("frame_count", JVal::make_int(1));
    JVal flbls = JVal::make_arr();
    {
        JVal fl = JVal::make_obj();
        fl.set("frame", JVal::make_int(1));
        fl.set("label", JVal::make_cstr("hud_active"));
        flbls.push(std::move(fl));
    }
    main_sp.set("frame_labels", std::move(flbls));
    main_sp.set("commands", std::move(main_cmds));

    JVal inits = JVal::make_arr();
    {
        JVal ia = JVal::make_obj();
        JVal acts = JVal::make_arr();
        JVal sp_prop = JVal::make_obj();
        sp_prop.set("op", JVal::make_cstr("set_prop"));
        sp_prop.set("target", JVal::make_cstr("_root"));
        sp_prop.set("member", JVal::make_cstr("focusEnabled"));
        sp_prop.set("value", JVal::make_bool(doc.bool_or("is_world_screen", false)));
        acts.push(std::move(sp_prop));
        ia.set("actions", std::move(acts));
        inits.push(std::move(ia));
    }
    main_sp.set("do_init_actions", std::move(inits));
    root.set("main_sprite", std::move(main_sp));
    return root;
}

std::string build_hud_lua_script(const std::string &slug, const JVal &doc, const JVal &preview_dom)
{
    bool is_world = doc.bool_or("is_world_screen", false);
    std::string title = escape_decl_str(doc.str_or("title", slug.c_str()));
    std::string chan = "hud_" + slug + "_cmd";
    std::string state_var = "hud_" + slug + "_state";

    std::string lua;
    lua.reserve(4096u);
    lua += "api = 1\n";
    lua += "-- Compiled by Doomforge Phase 7 HUD & 3D World-Screen Composer for '" + slug + "'\n";
    lua += "-- Client/shared co-op safe: reads local_player() and replicated net.var() without client authority mutations.\n\n";
    lua += "local HUD_SLUG = \"" + slug + "\"\n";
    lua += "local HUD_TITLE = \"" + title + "\"\n";
    lua += "local IS_WORLD_SCREEN = " + std::string(is_world ? "true" : "false") + "\n";
    lua += "local MSG_CHAN = \"" + chan + "\"\n";
    lua += "local STATE_VAR = \"" + state_var + "\"\n\n";

    lua +=
        "local function read_net_var(key, fallback)\n"
        "    if net and type(net.get_var) == \"function\" then\n"
        "        local v = net.get_var(key)\n"
        "        if v ~= nil then return v end\n"
        "    elseif net and type(net.var) == \"function\" then\n"
        "        local v = net.var(key)\n"
        "        if v ~= nil then return v end\n"
        "    end\n"
        "    return fallback\n"
        "end\n\n"
        "local function read_data_source(ply, src)\n"
        "    if src == \"player.health\" then\n"
        "        if ply and type(ply.health) == \"function\" then return ply:health() or 100 end\n"
        "        if player and type(player.health) == \"function\" and ply then return player.health(ply) or 100 end\n"
        "        return 100\n"
        "    elseif src == \"player.armor\" then\n"
        "        if ply and type(ply.armor) == \"function\" then return ply:armor() or 75 end\n"
        "        if player and type(player.armor) == \"function\" and ply then return player.armor(ply) or 75 end\n"
        "        return 75\n"
        "    elseif src == \"weapon.clip\" then\n"
        "        if weapon and type(weapon.clip) == \"function\" and ply then return weapon.clip(ply) or 30 end\n"
        "        return 30\n"
        "    elseif src == \"weapon.reserve\" then\n"
        "        if weapon and type(weapon.ammo) == \"function\" and ply then return weapon.ammo(ply) or 120 end\n"
        "        return 120\n"
        "    elseif string.sub(src, 1, 8) == \"net.var.\" then\n"
        "        return read_net_var(string.sub(src, 9), 100)\n"
        "    end\n"
        "    return read_net_var(src, 100)\n"
        "end\n\n"
        "local function host_apply_button(cmd_arg)\n"
        "    if not (net and type(net.is_host) == \"function\" and net.is_host()) then\n"
        "        return\n"
        "    end\n"
        "    net.set_var(STATE_VAR, tostring(cmd_arg or \"active\"))\n"
        "end\n\n"
        "on.map_start(function()\n"
        "    if net and type(net.is_host) == \"function\" and net.is_host() then\n"
        "        net.set_var(STATE_VAR, \"READY\")\n"
        "    end\n"
        "end)\n\n"
        "if net and type(net.on) == \"function\" then\n"
        "    net.on(MSG_CHAN, function(_peer, cmd_arg)\n"
        "        if net.is_host() then\n"
        "            host_apply_button(cmd_arg)\n"
        "        end\n"
        "    end)\n"
        "end\n\n"
        "local function on_world_button(cmd_arg)\n"
        "    if net and type(net.is_host) == \"function\" and net.is_host() then\n"
        "        host_apply_button(cmd_arg)\n"
        "    elseif net and type(net.send_host) == \"function\" then\n"
        "        net.send_host(MSG_CHAN, tostring(cmd_arg or \"activate\"))\n"
        "    end\n"
        "end\n\n";

    lua += "local WIDGETS = {\n";
    const JVal *wlist = preview_dom.get("widgets");
    if (wlist && wlist->is_arr()) {
        for (const auto &w : wlist->arr) {
            double col_d[4] = { 0.20, 0.88, 0.96, 0.92 };
            double rgba[4];
            parse_double_arr(w.get("rgba"), rgba, 4, col_d);
            char row[512];
            std::snprintf(row, sizeof(row),
                          "    { id = \"%s\", kind = \"%s\", label = \"%s\", src = \"%s\", x = %.1f, y = %.1f, w = %.1f, h = %.1f, r = %.3f, g = %.3f, b = %.3f, a = %.3f },\n",
                          escape_decl_str(w.str_or("id", "w")).c_str(),
                          escape_decl_str(w.str_or("type", "progress_bar")).c_str(),
                          escape_decl_str(w.str_or("label", "")).c_str(),
                          escape_decl_str(w.str_or("data_source", "player.health")).c_str(),
                          w.num_or("x", 0.0), w.num_or("y", 0.0),
                          w.num_or("w", 120.0), w.num_or("h", 24.0),
                          rgba[0], rgba[1], rgba[2], rgba[3]);
            lua += row;
        }
    }
    lua += "}\n\n";

    lua +=
        "local hud_kit = require(\"hud\")\n\n"
        "if not IS_WORLD_SCREEN and hud_kit and type(hud_kit.register_theme) == \"function\" then\n"
        "    hud_kit.register_theme(HUD_SLUG, {\n"
        "        virtual_size = { 1280, 720 },\n"
        "        safe_frame_16_9 = true,\n"
        "        slots = {\n"
        "            vitals = function(c)\n"
        "                local ply = (player and type(player.local_player) == \"function\") and player.local_player() or nil\n"
        "                for i = 1, #WIDGETS do\n"
        "                    local w = WIDGETS[i]\n"
        "                    local val = read_data_source(ply, w.src)\n"
        "                    local col = { w.r, w.g, w.b, w.a }\n"
        "                    if w.kind == \"progress_bar\" then\n"
        "                        local num = tonumber(val) or 100.0\n"
        "                        local pct = math.max(0.0, math.min(1.0, num / 100.0))\n"
        "                        c:bar(w.x, w.y, w.w, w.h, pct, col, { 0.03, 0.06, 0.09, 0.72 })\n"
        "                    else\n"
        "                        c:text(w.x, w.y, w.label .. \" \" .. tostring(val), { color = col, scale = 0.85 })\n"
        "                    end\n"
        "                end\n"
        "            end,\n"
        "        },\n"
        "    })\n"
        "end\n\n"
        "return {\n"
        "    title = HUD_TITLE,\n"
        "    is_world_screen = IS_WORLD_SCREEN,\n"
        "    press_button = on_world_button,\n"
        "}\n";
    return lua;
}

} /* namespace */

int hud_init_doc(df_core_ctx_t *core_opt, const char *mod_dir, const std::string &slug,
                 const char *template_id, char *out_sidecar_path, size_t out_cap, df_diag_list_t *diags)
{
    (void)core_opt;
    std::string salt;
    if (!ensure_mod_workspace(mod_dir, salt, diags)) return 0;

    JVal doc;
    if (!build_hud_template_doc(slug, template_id ? template_id : "visor_combat", doc, diags)) {
        return 0;
    }

    std::string rel = ".studio/huds/" + slug + ".hud.json";
    std::string txt = json_stringify(doc, true);
    if (!write_text_transactional(mod_dir, rel, txt, "composer.hud.init", diags)) {
        return 0;
    }
    std::string abs = join_win_path(mod_dir, rel);
    if (out_sidecar_path && out_cap > 0) {
        strncpy_s(out_sidecar_path, out_cap, abs.c_str(), _TRUNCATE);
    }
    return 1;
}

char *hud_preview_json(df_core_ctx_t *core_opt, const char *mod_dir_opt,
                       const char *doc_json_text, df_diag_list_t *diags)
{
    (void)core_opt;
    (void)mod_dir_opt;
    JVal doc;
    if (!doc_json_text || !doc_json_text[0]) {
        build_hud_template_doc("visor_hud", "visor_combat", doc, diags);
    } else if (!json_parse(doc_json_text, doc) || !doc.is_obj()) {
        df_diag_add(diags, 0, DF_SEV_ERROR, "DF_COMP_HUD_BAD_JSON", "", 0,
                    "Invalid JSON passed to HUD df_composer_preview_json.");
        return nullptr;
    }
    if (!doc.has("widgets")) {
        std::string tpl = doc.str_or("template", "visor_combat");
        std::string slug = sanitize_slug(doc.str_or("name", "visor_hud"), "visor_hud");
        JVal seeded;
        if (build_hud_template_doc(slug, tpl, seeded, diags)) {
            for (const auto &kv : doc.obj) seeded.set(kv.first, kv.second);
            doc = std::move(seeded);
        }
    }

    JVal prev = evaluate_hud_preview_dom(doc);
    return dup_cstr(json_stringify(prev, false));
}

int hud_compile_doc(df_core_ctx_t *core_opt, const char *mod_dir, const std::string &sidecar_abs,
                    const std::string &sidecar_rel, const std::string &doc_txt,
                    df_composer_report_t *out_rep, df_diag_list_t *diags)
{
    (void)core_opt;
    (void)sidecar_abs;
    const double t0 = now_ms();

    std::string salt;
    if (!ensure_mod_workspace(mod_dir, salt, diags)) return 0;

    JVal doc;
    if (!json_parse(doc_txt.c_str(), doc) || !doc.is_obj()) {
        df_diag_add(diags, 0, DF_SEV_ERROR, "DF_COMP_HUD_PARSE_FAILED", sidecar_rel.c_str(), 0,
                    "Could not parse .hud.json sidecar document.");
        return 0;
    }

    std::string slug = sanitize_slug(doc.str_or("name", "visor_hud"), "visor_hud");
    if (!doc.has("widgets")) {
        JVal seeded;
        if (build_hud_template_doc(slug, doc.str_or("template", "visor_combat"), seeded, diags)) {
            for (const auto &kv : doc.obj) seeded.set(kv.first, kv.second);
            doc = std::move(seeded);
        }
    }

    JVal preview = evaluate_hud_preview_dom(doc);
    int files_written = 0;

    /* 1. Responsive Snapmap+ HUD layout JSON inside .studio/huds/<name>.responsive.json */
    std::string resp_rel = ".studio/huds/" + slug + ".responsive.json";
    if (!write_text_transactional(mod_dir, resp_rel, json_stringify(preview, true),
                                  "composer.hud.responsive", diags)) {
        return 0;
    }
    ++files_written;

    /* 2. Client/shared co-op safe Lua HUD binder: scripts/<name>_hud.lua */
    std::string lua_rel = "scripts/" + slug + "_hud.lua";
    std::string lua_txt = build_hud_lua_script(slug, doc, preview);
    if (!write_text_transactional(mod_dir, lua_rel, lua_txt, "composer.hud.lua", diags)) {
        return 0;
    }
    ++files_written;

    /* 3. Optional / Diegetic 3D World-Screen BSW v23 (.ui.json -> movies/guis/<name>.bswf & .bimage) */
    bool is_world = doc.bool_or("is_world_screen", false);
    bool enable_swf = is_world || doc.bool_or("enable_swf", false) || doc.bool_or("custom_swf_layer", false);
    std::string extra_rel = resp_rel;

    if (enable_swf) {
        std::string ui_rel = ".studio/huds/" + slug + ".ui.json";
        std::string bswf_rel = "movies/guis/" + slug + ".bswf";
        std::string bim_rel  = "movies/guis/" + slug + ".bimage";

        JVal ui_dom = build_hud_bsw23_ui_json(slug, doc, preview);
        if (!write_text_transactional(mod_dir, ui_rel, json_stringify(ui_dom, true),
                                      "composer.hud.ui_json", diags)) {
            return 0;
        }
        ++files_written;

        std::string ui_abs   = join_win_path(mod_dir, ui_rel);
        std::string bswf_abs = join_win_path(mod_dir, bswf_rel);
        std::string bim_abs  = join_win_path(mod_dir, bim_rel);
        ensure_parent_dirs_abs(bswf_abs);

        std::vector<uint8_t> prior_bswf, prior_bim;
        bool had_bswf = file_exists_abs(bswf_abs) && read_bytes_abs(bswf_abs, prior_bswf);
        bool had_bim  = file_exists_abs(bim_abs) && read_bytes_abs(bim_abs, prior_bim);

        df_cook_swf_req_t sreq{};
        sreq.input_ui_json_path = ui_abs.c_str();
        sreq.out_bswf_path = bswf_abs.c_str();
        sreq.out_atlas_bimage_path = bim_abs.c_str();
        if (!df_cook_swf(&sreq, diags)) {
            return 0;
        }

        std::vector<uint8_t> cooked_bswf, cooked_bim;
        if (!read_bytes_abs(bswf_abs, cooked_bswf) || !read_bytes_abs(bim_abs, cooked_bim)) {
            df_diag_add(diags, 3, DF_SEV_ERROR, "DF_COMP_HUD_SWF_READ_FAILED", bswf_rel.c_str(), 0,
                        "Failed reading cooked BSW v23 binaries.");
            return 0;
        }
        if (had_bswf) write_bytes_abs(bswf_abs, prior_bswf.data(), prior_bswf.size());
        else DeleteFileA(bswf_abs.c_str());
        if (had_bim) write_bytes_abs(bim_abs, prior_bim.data(), prior_bim.size());
        else DeleteFileA(bim_abs.c_str());

        if (!write_bytes_transactional(mod_dir, bswf_rel, cooked_bswf.data(), cooked_bswf.size(),
                                       "composer.hud.bswf", diags)) {
            return 0;
        }
        if (!write_bytes_transactional(mod_dir, bim_rel, cooked_bim.data(), cooked_bim.size(),
                                       "composer.hud.bimage", diags)) {
            return 0;
        }
        files_written += 2;
        extra_rel = bswf_rel;

        if (is_world) {
            double ww = std::clamp(doc.num_or("world_width", 56.0), 8.0, 512.0);
            double wh = std::clamp(doc.num_or("world_height", 31.5), 8.0, 512.0);
            std::string title_esc = escape_decl_str(doc.str_or("title", "UAC 3D Terminal"));
            std::string desc_esc  = escape_decl_str(doc.str_or("description", "Interactive 3D BSW v23 terminal."));
            char term_buf[1024];
            std::snprintf(term_buf, sizeof(term_buf),
                "{\n"
                "\ttype prop\n"
                "\tname \"%s\"\n"
                "\tdescription \"%s\"\n"
                "\tcollision yes\n"
                "\thealth 250\n"
                "\ttoybox yes\n"
                "\tedit {\n"
                "\t\tguiComponent = {\n"
                "\t\t\tgui = \"movies/guis/%s.swf\";\n"
                "\t\t\tinteractive = true;\n"
                "\t\t\tworldWidth = %.2f;\n"
                "\t\t\tworldHeight = %.2f;\n"
                "\t\t}\n"
                "\t}\n"
                "}\n",
                title_esc.c_str(), desc_esc.c_str(), slug.c_str(), ww, wh);

            std::string term_rel = "entities/" + slug + "_terminal.decl";
            if (!write_cooked_decl_merged(mod_dir, term_rel, term_buf, "composer.hud.terminal_decl", nullptr, diags)) {
                return 0;
            }
            ++files_written;
        }
    }

    /* 4. Primary Rule-46 HUD declaration: player/huds/<name>.decl (3-way CST merged LAST for Ctrl+Z!) */
    std::string hud_decl_rel = "player/huds/" + slug + ".decl";
    std::string title_esc = escape_decl_str(doc.str_or("title", slug.c_str()));
    std::string desc_esc  = escape_decl_str(doc.str_or("description", "Responsive Snapmap+ HUD."));
    std::string hud_decl =
        "{\n"
        "\ttype hud\n"
        "\tname \"" + title_esc + "\"\n"
        "\tdescription \"" + desc_esc + "\"\n"
        "\tscript \"" + lua_rel + "\"\n"
        "}\n";
    if (!write_cooked_decl_merged(mod_dir, hud_decl_rel, hud_decl, "composer.hud.decl", nullptr, diags)) {
        return 0;
    }
    ++files_written;

    if (out_rep) {
        std::memset(out_rep, 0, sizeof(*out_rep));
        out_rep->ok = 1;
        strncpy_s(out_rep->domain, sizeof(out_rep->domain), "hud", _TRUNCATE);
        strncpy_s(out_rep->name, sizeof(out_rep->name), slug.c_str(), _TRUNCATE);
        strncpy_s(out_rep->sidecar_path, sizeof(out_rep->sidecar_path), sidecar_rel.c_str(), _TRUNCATE);
        strncpy_s(out_rep->primary_out_path, sizeof(out_rep->primary_out_path), hud_decl_rel.c_str(), _TRUNCATE);
        strncpy_s(out_rep->script_out_path, sizeof(out_rep->script_out_path), lua_rel.c_str(), _TRUNCATE);
        strncpy_s(out_rep->extra_out_path, sizeof(out_rep->extra_out_path), extra_rel.c_str(), _TRUNCATE);
        out_rep->files_written = files_written;
        out_rep->elapsed_ms = now_ms() - t0;
    }
    return 1;
}

/* Forward declarations of the other 3 domain engines */
int enemy_init_doc(df_core_ctx_t *core_opt, const char *mod_dir, const std::string &slug,
                   const char *template_id, char *out_sidecar_path, size_t out_cap, df_diag_list_t *diags);
int enemy_compile_doc(df_core_ctx_t *core_opt, const char *mod_dir, const std::string &sidecar_abs,
                      const std::string &sidecar_rel, const std::string &doc_txt,
                      df_composer_report_t *out_rep, df_diag_list_t *diags);
char *enemy_preview_json(df_core_ctx_t *core_opt, const char *mod_dir_opt,
                         const char *doc_json_text, df_diag_list_t *diags);

int weapon_init_doc(df_core_ctx_t *core_opt, const char *mod_dir, const std::string &slug,
                    const char *template_id, char *out_sidecar_path, size_t out_cap, df_diag_list_t *diags);
int weapon_compile_doc(df_core_ctx_t *core_opt, const char *mod_dir, const std::string &sidecar_abs,
                       const std::string &sidecar_rel, const std::string &doc_txt,
                       df_composer_report_t *out_rep, df_diag_list_t *diags);
char *weapon_preview_json(df_core_ctx_t *core_opt, const char *mod_dir_opt,
                          const char *doc_json_text, df_diag_list_t *diags);

int fx_init_doc(df_core_ctx_t *core_opt, const char *mod_dir, const std::string &slug,
                const char *template_id, char *out_sidecar_path, size_t out_cap, df_diag_list_t *diags);
int fx_compile_doc(df_core_ctx_t *core_opt, const char *mod_dir, const std::string &sidecar_abs,
                   const std::string &sidecar_rel, const std::string &doc_txt,
                   df_composer_report_t *out_rep, df_diag_list_t *diags);
char *fx_preview_json(df_core_ctx_t *core_opt, const char *mod_dir_opt,
                      const char *doc_json_text, df_diag_list_t *diags);

namespace {

std::string detect_domain_from_path_or_doc(const std::string &path_str, const std::string &doc_txt)
{
    std::string low = to_lower_ascii(path_str);
    if (low.find(".hud.json") != std::string::npos || low.find("/huds/") != std::string::npos ||
        low.find("\\huds\\") != std::string::npos) {
        return "hud";
    }
    if (low.find(".enemy.json") != std::string::npos || low.find("/actors/") != std::string::npos ||
        low.find("\\actors\\") != std::string::npos) {
        return "enemy";
    }
    if (low.find(".weapon.json") != std::string::npos || low.find("/weapons/") != std::string::npos ||
        low.find("\\weapons\\") != std::string::npos) {
        return "weapon";
    }
    if (low.find(".fx.json") != std::string::npos || low.find("/fx/") != std::string::npos ||
        low.find("\\fx\\") != std::string::npos) {
        return "fx";
    }
    JVal parsed;
    if (json_parse(doc_txt.c_str(), parsed) && parsed.is_obj()) {
        std::string d = to_lower_ascii(parsed.str_or("domain", ""));
        if (d == "hud" || d == "enemy" || d == "weapon" || d == "fx") return d;
    }
    return "";
}

} /* namespace */

} /* namespace df_comp */

/* =========================================================================
 * Public C Entry Points (df_composer.h)
 * ========================================================================= */

extern "C" {

int df_composer_init_doc(df_core_ctx_t *core_opt,
                         const char *mod_dir,
                         const char *domain,
                         const char *name,
                         const char *template_id,
                         char *out_sidecar_path,
                         size_t out_cap,
                         df_diag_list_t *diags)
{
    if (out_sidecar_path && out_cap > 0) out_sidecar_path[0] = '\0';
    if (!mod_dir || !mod_dir[0] || !domain || !domain[0] || !name || !name[0]) {
        df_diag_add(diags, 0, DF_SEV_ERROR, "DF_COMP_INVALID_ARGS", "", 0,
                    "df_composer_init_doc requires non-empty mod_dir, domain, and name.");
        return 0;
    }

    std::string dom = df_comp::to_lower_ascii(domain);
    std::string slug = df_comp::sanitize_slug(name, dom.c_str());

    if (dom == "hud") {
        return df_comp::hud_init_doc(core_opt, mod_dir, slug, template_id, out_sidecar_path, out_cap, diags);
    }
    if (dom == "enemy") {
        return df_comp::enemy_init_doc(core_opt, mod_dir, slug, template_id, out_sidecar_path, out_cap, diags);
    }
    if (dom == "weapon") {
        return df_comp::weapon_init_doc(core_opt, mod_dir, slug, template_id, out_sidecar_path, out_cap, diags);
    }
    if (dom == "fx") {
        return df_comp::fx_init_doc(core_opt, mod_dir, slug, template_id, out_sidecar_path, out_cap, diags);
    }

    df_diag_add(diags, 0, DF_SEV_ERROR, "DF_COMP_UNKNOWN_DOMAIN", domain, 0,
                "Unknown composer domain (expected hud, enemy, weapon, or fx).");
    return 0;
}

int df_composer_compile_doc(df_core_ctx_t *core_opt,
                            const char *mod_dir,
                            const char *sidecar_json_path,
                            df_composer_report_t *out_rep,
                            df_diag_list_t *diags)
{
    if (out_rep) std::memset(out_rep, 0, sizeof(*out_rep));
    if (!mod_dir || !mod_dir[0] || !sidecar_json_path || !sidecar_json_path[0]) {
        df_diag_add(diags, 0, DF_SEV_ERROR, "DF_COMP_INVALID_ARGS", "", 0,
                    "df_composer_compile_doc requires non-empty mod_dir and sidecar_json_path.");
        return 0;
    }

    std::string in_path(sidecar_json_path);
    std::string sidecar_abs = df_comp::is_abs_path_str(in_path)
        ? in_path
        : df_comp::join_win_path(mod_dir, in_path);

    std::string sidecar_rel = df_comp::normalize_rel_slashes(in_path);
    if (df_comp::is_abs_path_str(in_path)) {
        std::string mod_norm = df_comp::normalize_rel_slashes(mod_dir);
        std::string abs_norm = df_comp::normalize_rel_slashes(in_path);
        if (abs_norm.size() > mod_norm.size() + 1u &&
            _strnicmp(abs_norm.c_str(), mod_norm.c_str(), mod_norm.size()) == 0 &&
            abs_norm[mod_norm.size()] == '/') {
            sidecar_rel = abs_norm.substr(mod_norm.size() + 1u);
        }
    }

    std::string doc_txt;
    if (!df_comp::read_text_abs(sidecar_abs, doc_txt)) {
        df_diag_add(diags, 0, DF_SEV_ERROR, "DF_COMP_SIDECAR_NOT_FOUND", sidecar_abs.c_str(), 0,
                    "Could not read composer sidecar JSON file from disk.");
        return 0;
    }

    std::string dom = df_comp::detect_domain_from_path_or_doc(sidecar_abs, doc_txt);
    if (dom == "hud") {
        return df_comp::hud_compile_doc(core_opt, mod_dir, sidecar_abs, sidecar_rel, doc_txt, out_rep, diags);
    }
    if (dom == "enemy") {
        return df_comp::enemy_compile_doc(core_opt, mod_dir, sidecar_abs, sidecar_rel, doc_txt, out_rep, diags);
    }
    if (dom == "weapon") {
        return df_comp::weapon_compile_doc(core_opt, mod_dir, sidecar_abs, sidecar_rel, doc_txt, out_rep, diags);
    }
    if (dom == "fx") {
        return df_comp::fx_compile_doc(core_opt, mod_dir, sidecar_abs, sidecar_rel, doc_txt, out_rep, diags);
    }

    df_diag_add(diags, 0, DF_SEV_ERROR, "DF_COMP_UNDETECTED_DOMAIN", sidecar_abs.c_str(), 0,
                "Could not determine composer domain (hud, enemy, weapon, fx) from sidecar path or JSON.");
    return 0;
}

char *df_composer_preview_json(df_core_ctx_t *core_opt,
                               const char *mod_dir_opt,
                               const char *domain,
                               const char *doc_json_text,
                               df_diag_list_t *diags)
{
    if (!domain || !domain[0]) {
        df_diag_add(diags, 0, DF_SEV_ERROR, "DF_COMP_INVALID_DOMAIN", "", 0,
                    "df_composer_preview_json requires a non-empty domain.");
        return nullptr;
    }
    std::string dom = df_comp::to_lower_ascii(domain);
    if (dom == "hud") {
        return df_comp::hud_preview_json(core_opt, mod_dir_opt, doc_json_text, diags);
    }
    if (dom == "enemy") {
        return df_comp::enemy_preview_json(core_opt, mod_dir_opt, doc_json_text, diags);
    }
    if (dom == "weapon") {
        return df_comp::weapon_preview_json(core_opt, mod_dir_opt, doc_json_text, diags);
    }
    if (dom == "fx") {
        return df_comp::fx_preview_json(core_opt, mod_dir_opt, doc_json_text, diags);
    }

    df_diag_add(diags, 0, DF_SEV_ERROR, "DF_COMP_UNKNOWN_DOMAIN", domain, 0,
                "Unknown composer domain (expected hud, enemy, weapon, or fx).");
    return nullptr;
}

} /* extern "C" */
