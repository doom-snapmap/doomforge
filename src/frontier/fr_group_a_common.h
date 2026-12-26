/* fr_group_a_common.h -- Shared internal helpers for Frontier Creation Studios Group A:
 *   - Studio 1 ("playable"): Playable Demons, Vehicles, Possession Devices & Mountable/Hybrid Turrets
 *   - Studio 2 ("items"):    Equipment, All-18-Class idStatusEffect Powerups, Perks & Pinata Loot
 *   - Studio 6 ("director"): Friendly TEAM_ONE AI Squadmates & 12-AI Horde/Roguelike Wave Director
 *
 * Pure 7-bit ASCII. Zero compiler warnings.
 */
#ifndef DF_FR_GROUP_A_COMMON_H
#define DF_FR_GROUP_A_COMMON_H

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

#include "df_frontier.h"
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

namespace df_fr_a {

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

    static JVal make_null() { return JVal{}; }
    static JVal make_bool(bool v) { JVal j; j.kind = JK_BOOL; j.b = v; return j; }
    static JVal make_num(double v) { JVal j; j.kind = JK_NUM; j.num = std::isfinite(v) ? v : 0.0; return j; }
    static JVal make_int(int64_t v) { JVal j; j.kind = JK_NUM; j.num = static_cast<double>(v); return j; }
    static JVal make_str(const std::string &v) { JVal j; j.kind = JK_STR; j.str = v; return j; }
    static JVal make_cstr(const char *v) { JVal j; j.kind = JK_STR; j.str = v ? v : ""; return j; }
    static JVal make_arr() { JVal j; j.kind = JK_ARR; return j; }
    static JVal make_obj() { JVal j; j.kind = JK_OBJ; return j; }

    bool is_obj() const { return kind == JK_OBJ; }
    bool is_arr() const { return kind == JK_ARR; }
    bool is_str() const { return kind == JK_STR; }
    bool is_num() const { return kind == JK_NUM; }
    bool is_bool() const { return kind == JK_BOOL; }

    const JVal *get(const char *key) const
    {
        if (kind != JK_OBJ || !key) return nullptr;
        for (const auto &kv : obj) {
            if (kv.first == key) return &kv.second;
        }
        return nullptr;
    }

    JVal *get_mut(const char *key)
    {
        if (kind != JK_OBJ || !key) return nullptr;
        for (auto &kv : obj) {
            if (kv.first == key) return &kv.second;
        }
        return nullptr;
    }

    bool has(const char *key) const { return get(key) != nullptr; }

    std::string str_or(const char *key, const char *def_v = "") const
    {
        const JVal *v = get(key);
        if (v && v->kind == JK_STR) return v->str;
        return def_v ? std::string(def_v) : std::string();
    }

    std::string str_or(const char *key, const std::string &def_v) const
    {
        const JVal *v = get(key);
        if (v && v->kind == JK_STR) return v->str;
        return def_v;
    }

    double num_or(const char *key, double def_v = 0.0) const
    {
        const JVal *v = get(key);
        if (v && v->kind == JK_NUM && std::isfinite(v->num)) return v->num;
        return def_v;
    }

    int64_t int_or(const char *key, int64_t def_v = 0) const
    {
        const JVal *v = get(key);
        if (v && v->kind == JK_NUM && std::isfinite(v->num)) return static_cast<int64_t>(std::llround(v->num));
        return def_v;
    }

    bool bool_or(const char *key, bool def_v = false) const
    {
        const JVal *v = get(key);
        if (!v) return def_v;
        if (v->kind == JK_BOOL) return v->b;
        if (v->kind == JK_NUM) return v->num != 0.0;
        return def_v;
    }

    void set(const std::string &key, JVal val)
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

    void push(JVal val)
    {
        if (kind != JK_ARR) {
            kind = JK_ARR;
            arr.clear();
        }
        arr.push_back(std::move(val));
    }
};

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

inline void append_escaped_json_str(std::string &out, const std::string &s)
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

inline void dump_json_rec(const JVal &v, bool pretty, int indent, std::string &out)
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

inline bool json_parse(const char *src, JVal &out)
{
    if (!src) return false;
    JParser p{ src, std::strlen(src), 0 };
    if (!p.parse_val(out, 0)) return false;
    p.skip_ws();
    return p.pos == p.len;
}

inline std::string json_stringify(const JVal &v, bool pretty)
{
    std::string out;
    out.reserve(pretty ? 2048u : 1024u);
    dump_json_rec(v, pretty, 0, out);
    if (pretty) out.push_back('\n');
    return out;
}

inline void parse_double_arr(const JVal *arr, double *dst, size_t n, const double *defaults)
{
    for (size_t i = 0; i < n; ++i) dst[i] = defaults ? defaults[i] : 0.0;
    if (!arr || !arr->is_arr()) return;
    for (size_t i = 0; i < n && i < arr->arr.size(); ++i) {
        if (arr->arr[i].is_num() && std::isfinite(arr->arr[i].num)) {
            dst[i] = arr->arr[i].num;
        }
    }
}

inline JVal make_double_arr(const double *src, size_t n)
{
    JVal a = JVal::make_arr();
    for (size_t i = 0; i < n; ++i) a.push(JVal::make_num(src[i]));
    return a;
}

inline JVal make_vec3(double x, double y, double z)
{
    JVal a = JVal::make_arr();
    a.push(JVal::make_num(x));
    a.push(JVal::make_num(y));
    a.push(JVal::make_num(z));
    return a;
}

inline double now_ms()
{
    LARGE_INTEGER f, t;
    QueryPerformanceFrequency(&f);
    QueryPerformanceCounter(&t);
    return (f.QuadPart > 0) ? (static_cast<double>(t.QuadPart) * 1000.0 / static_cast<double>(f.QuadPart)) : 0.0;
}

inline char *dup_cstr(const std::string &s)
{
    char *p = static_cast<char *>(std::malloc(s.size() + 1u));
    if (!p) return nullptr;
    std::memcpy(p, s.data(), s.size());
    p[s.size()] = '\0';
    return p;
}

inline std::string to_lower_ascii(const std::string &s)
{
    std::string out = s;
    for (char &c : out) {
        if (c >= 'A' && c <= 'Z') c = static_cast<char>(c - 'A' + 'a');
    }
    return out;
}

inline std::string sanitize_slug(const std::string &raw, const char *fallback)
{
    std::string out;
    out.reserve(raw.size());
    for (unsigned char uc : raw) {
        if (uc >= 'A' && uc <= 'Z') out.push_back(static_cast<char>(uc - 'A' + 'a'));
        else if ((uc >= 'a' && uc <= 'z') || (uc >= '0' && uc <= '9') || uc == '_') {
            out.push_back(static_cast<char>(uc));
        } else if (uc == '-' || uc == ' ' || uc == '.') {
            if (!out.empty() && out.back() != '_') out.push_back('_');
        }
    }
    while (!out.empty() && out.front() == '_') out.erase(out.begin());
    while (!out.empty() && out.back() == '_') out.pop_back();
    if (out.empty()) out = (fallback && fallback[0]) ? fallback : "frontier_item";
    if (out[0] >= '0' && out[0] <= '9') out = "f_" + out;
    if (out.size() > 56u) out.resize(56u);
    return out;
}

inline std::string escape_decl_str(const std::string &s)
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

inline std::string escape_lua_str(const std::string &s)
{
    std::string out;
    out.reserve(s.size() + 4u);
    for (unsigned char uc : s) {
        if (uc == '"' || uc == '\\') {
            out.push_back('\\');
            out.push_back(static_cast<char>(uc));
        } else if (uc == '\n') {
            out += "\\n";
        } else if (uc == '\r') {
            out += "\\r";
        } else if (uc == '\t') {
            out += "\\t";
        } else if (uc >= 0x20u && uc <= 0x7Eu) {
            out.push_back(static_cast<char>(uc));
        }
    }
    return out;
}

inline std::string normalize_rel_slashes(const std::string &rel)
{
    std::string out = rel;
    for (char &c : out) if (c == '\\') c = '/';
    while (!out.empty() && out.front() == '/') out.erase(out.begin());
    return out;
}

inline std::string join_win_path(const std::string &base, const std::string &rel)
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

inline bool is_abs_path_str(const std::string &p)
{
    if (p.size() >= 2u && std::isalpha(static_cast<unsigned char>(p[0])) && p[1] == ':') return true;
    if (p.size() >= 2u && ((p[0] == '\\' && p[1] == '\\') || (p[0] == '/' && p[1] == '/'))) return true;
    return false;
}

inline std::string resolve_sidecar_paths(const char *mod_dir, const char *sidecar_in, std::string &out_abs)
{
    std::string raw = sidecar_in ? sidecar_in : "";
    if (is_abs_path_str(raw)) {
        out_abs = raw;
        std::string m = normalize_rel_slashes(mod_dir ? mod_dir : "");
        while (!m.empty() && m.back() == '/') m.pop_back();
        std::string r = normalize_rel_slashes(raw);
        if (!m.empty() && r.size() > m.size() + 1u &&
            _strnicmp(r.c_str(), m.c_str(), m.size()) == 0 && r[m.size()] == '/') {
            return r.substr(m.size() + 1u);
        }
        return r;
    }
    std::string rel = normalize_rel_slashes(raw);
    out_abs = join_win_path(mod_dir ? mod_dir : "", rel);
    return rel;
}

inline void ensure_parent_dirs_abs(const std::string &abs_path)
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

inline bool file_exists_abs(const std::string &abs_path)
{
    DWORD attr = GetFileAttributesA(abs_path.c_str());
    return (attr != INVALID_FILE_ATTRIBUTES) && ((attr & FILE_ATTRIBUTE_DIRECTORY) == 0u);
}

inline bool read_bytes_abs(const std::string &abs_path, std::vector<uint8_t> &out)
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

inline bool read_text_abs(const std::string &abs_path, std::string &out)
{
    std::vector<uint8_t> b;
    if (!read_bytes_abs(abs_path, b)) return false;
    out.assign(reinterpret_cast<const char *>(b.data()), b.size());
    return true;
}

inline bool write_bytes_abs(const std::string &abs_path, const void *data, size_t len)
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

inline bool ensure_mod_workspace(const char *mod_dir, std::string &out_salt, df_diag_list_t *diags)
{
    if (!mod_dir || !mod_dir[0]) {
        df_diag_add(diags, 0, DF_SEV_ERROR, "DF_FRONTIER_INVALID_MOD_DIR", "", 0,
                    "Frontier studio requires a non-empty mod_dir.");
        return false;
    }
    std::string mj_abs = join_win_path(mod_dir, "mod.json");
    if (!file_exists_abs(mj_abs)) {
        if (!df_studio_init_project(mod_dir, "frontier_mod", "Doomforge Frontier Mod",
                                    "Doomforge", "empty", diags)) {
            return false;
        }
    } else {
        if (!df_studio_ensure_layout(mod_dir, diags)) return false;
    }

    out_salt = "dffront1";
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

inline bool write_bytes_transactional(const char *mod_dir, const std::string &rel_path,
                                      const void *data, size_t len, const char *actor_label,
                                      df_diag_list_t *diags)
{
    std::string rel = normalize_rel_slashes(rel_path);
    return df_coedit_write_transactional(nullptr, mod_dir, rel.c_str(),
                                         static_cast<const unsigned char *>(data), len,
                                         actor_label ? actor_label : "frontier", diags) != 0;
}

inline bool write_text_transactional(const char *mod_dir, const std::string &rel_path,
                                     const std::string &text, const char *actor_label,
                                     df_diag_list_t *diags)
{
    return write_bytes_transactional(mod_dir, rel_path, text.data(), text.size(), actor_label, diags);
}

inline bool write_cooked_decl_merged(const char *mod_dir, const std::string &rel_path,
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

    if (had_prior) {
        write_bytes_abs(abs, prior_bytes.data(), prior_bytes.size());
    } else {
        DeleteFileA(abs.c_str());
    }
    if (!df_undo_record_write(mod_dir, rel.c_str(), merged_bytes.data(), merged_bytes.size(),
                              actor_label ? actor_label : "frontier", diags)) {
        return false;
    }
    return write_bytes_abs(abs, merged_bytes.data(), merged_bytes.size());
}

inline bool parse_preview_doc_or_sidecar(const char *mod_dir_opt, const char *doc_json_text,
                                         JVal &out_doc, df_diag_list_t *diags)
{
    if (!doc_json_text || !doc_json_text[0]) {
        out_doc = JVal::make_obj();
        return true;
    }
    if (!json_parse(doc_json_text, out_doc) || !out_doc.is_obj()) {
        df_diag_add(diags, 0, DF_SEV_ERROR, "DF_FRONTIER_BAD_JSON", "", 0,
                    "Invalid JSON payload passed to frontier preview.");
        return false;
    }
    if (const JVal *inner = out_doc.get("doc"); inner && inner->is_obj()) {
        JVal copy = *inner;
        out_doc = std::move(copy);
        return true;
    }
    std::string sc = out_doc.str_or("sidecar_path", out_doc.str_or("rel_path", ""));
    if (!sc.empty() && mod_dir_opt && mod_dir_opt[0] && !out_doc.has("schema")) {
        std::string abs;
        resolve_sidecar_paths(mod_dir_opt, sc.c_str(), abs);
        std::string disk_txt;
        if (read_text_abs(abs, disk_txt)) {
            JVal disk_doc;
            if (json_parse(disk_txt.c_str(), disk_doc) && disk_doc.is_obj()) {
                for (const auto &kv : out_doc.obj) {
                    if (kv.first != "sidecar_path" && kv.first != "rel_path") {
                        disk_doc.set(kv.first, kv.second);
                    }
                }
                out_doc = std::move(disk_doc);
            }
        }
    }
    return true;
}

inline std::string normalize_enemy_standin(const std::string &raw)
{
    std::string s = to_lower_ascii(raw);
    static const char *const kStandins[] = {
        "imp", "zombie", "hellknight", "pinky", "revenant", "cacodemon",
        "lostsoul", "mancubus", "baron", "cybermancubus", "spectre", "summoner"
    };
    for (size_t i = 0; i < sizeof(kStandins) / sizeof(kStandins[0]); ++i) {
        if (s == kStandins[i]) return s;
    }
    if (s.find("wolf") != std::string::npos || s.find("hound") != std::string::npos) return "pinky";
    if (s.find("marine") != std::string::npos || s.find("soldier") != std::string::npos) return "zombie";
    if (s.find("fly") != std::string::npos || s.find("hover") != std::string::npos) return "cacodemon";
    if (s.find("turret") != std::string::npos) return "mancubus";
    return "hellknight";
}

struct LuaNodeSpan {
    std::string id;
    std::string title;
    std::string kind;
    int start_line = 1;
    int end_line = 1;
};

struct LuaSourceMapBuilder {
    std::string text;
    int cur_line = 1;
    std::vector<LuaNodeSpan> spans;
    int active_idx = -1;

    void line(const std::string &s)
    {
        text += s;
        text.push_back('\n');
        int nl = 1;
        for (char c : s) if (c == '\n') ++nl;
        cur_line += nl;
    }

    void blank()
    {
        text.push_back('\n');
        ++cur_line;
    }

    void begin_node(const char *id, const char *title, const char *kind)
    {
        end_node();
        LuaNodeSpan sp;
        sp.id = id ? id : "node";
        sp.title = title ? title : sp.id;
        sp.kind = kind ? kind : "section";
        sp.start_line = cur_line;
        sp.end_line = cur_line;
        line(std::string("-- @df:node ") + sp.id);
        spans.push_back(std::move(sp));
        active_idx = static_cast<int>(spans.size()) - 1;
    }

    void end_node()
    {
        if (active_idx >= 0 && active_idx < static_cast<int>(spans.size())) {
            spans[static_cast<size_t>(active_idx)].end_line = std::max(
                spans[static_cast<size_t>(active_idx)].start_line, cur_line - 1);
        }
        active_idx = -1;
    }

    JVal build_sourcemap_json(const std::string &source_rel,
                              const std::string &script_rel,
                              const char *studio_kind)
    {
        end_node();
        JVal sm = JVal::make_obj();
        sm.set("schema", JVal::make_cstr("doomforge.vscript.sourcemap/1"));
        sm.set("generator", JVal::make_cstr("doomforge.frontier/1"));
        sm.set("studio", JVal::make_cstr(studio_kind ? studio_kind : "frontier"));
        sm.set("source_path", JVal::make_str(normalize_rel_slashes(source_rel)));
        sm.set("script_path", JVal::make_str(normalize_rel_slashes(script_rel)));
        sm.set("total_lines", JVal::make_int(std::max(1, cur_line - 1)));
        JVal nodes = JVal::make_arr();
        for (const auto &sp : spans) {
            JVal n = JVal::make_obj();
            n.set("node_id", JVal::make_str(sp.id));
            n.set("title", JVal::make_str(sp.title));
            n.set("kind", JVal::make_str(sp.kind));
            n.set("start_line", JVal::make_int(sp.start_line));
            n.set("end_line", JVal::make_int(sp.end_line));
            nodes.push(std::move(n));
        }
        sm.set("nodes", std::move(nodes));
        return sm;
    }
};

/* Studio 1: Playable Demon, Vehicle, Possession & Mountable/Hybrid Turret (fr_playable.cpp) */
int   playable_init(df_core_ctx_t *core_opt, const char *mod_dir, const char *subkind,
                    const char *slug, const char *template_id, char *out_sidecar_rel,
                    size_t out_cap, df_diag_list_t *diags);
char *playable_preview(df_core_ctx_t *core_opt, const char *mod_dir_opt,
                       const char *doc_json_text, df_diag_list_t *diags);
int   playable_compile(df_core_ctx_t *core_opt, const char *mod_dir,
                       const char *sidecar_rel_path, df_frontier_report_t *out_rep,
                       df_diag_list_t *diags);

/* Studio 2: Equipment, 18-StatusEffect Powerup, Perk & Pinata Loot (fr_items_status.cpp) */
int   items_init(df_core_ctx_t *core_opt, const char *mod_dir, const char *subkind,
                 const char *slug, const char *template_id, char *out_sidecar_rel,
                 size_t out_cap, df_diag_list_t *diags);
char *items_preview(df_core_ctx_t *core_opt, const char *mod_dir_opt,
                    const char *doc_json_text, df_diag_list_t *diags);
int   items_compile(df_core_ctx_t *core_opt, const char *mod_dir,
                    const char *sidecar_rel_path, df_frontier_report_t *out_rep,
                    df_diag_list_t *diags);

/* Studio 6: Friendly AI Squadmate & Roguelike/Horde Wave Director (fr_squad_director.cpp) */
int   director_init(df_core_ctx_t *core_opt, const char *mod_dir, const char *subkind,
                    const char *slug, const char *template_id, char *out_sidecar_rel,
                    size_t out_cap, df_diag_list_t *diags);
char *director_preview(df_core_ctx_t *core_opt, const char *mod_dir_opt,
                       const char *doc_json_text, df_diag_list_t *diags);
int   director_compile(df_core_ctx_t *core_opt, const char *mod_dir,
                       const char *sidecar_rel_path, df_frontier_report_t *out_rep,
                       df_diag_list_t *diags);

} /* namespace df_fr_a */

#endif /* DF_FR_GROUP_A_COMMON_H */
