/* fr_kiosk_prefab.cpp -- Doomforge Phase 8 Frontier Studio 3 ("kiosk"):
 *   - Diegetic 3D Touchscreens, Zero-Flash Pure-Lua Cursor Kiosks, BSW v23 idSnapGuiEntity
 *     Terminals, Bink2 (.bk2) Video Monitors, and Cryptographically Pinned .sh_prefab.zip
 *     Multi-Entity Economy & Gameplay Kits.
 *   - Also hosts shared Group B ("kiosk" | "narrative" | "atmosphere") pure-ASCII JSON DOM,
 *     transactional co-edit writers, 3-way CST merger, Lua .sourcemap.json emitter,
 *     FIPS 180-4 SHA-256, IEEE 802.3 CRC-32 PKZIP builder, and Group B router entry points.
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

#include "df_frontier.h"
#include "../core/ipc/df_coedit_bus.h"
#include "../cook/df_cook.h"
#include "../cook/image/df_image_ext.h"

#include <algorithm>
#include <cmath>
#include <cstdint>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <sstream>
#include <string>
#include <utility>
#include <vector>

namespace df_fr_b {

/* -------------------------------------------------------------------------
 * Shared Pure-ASCII JSON DOM & Serializer (Group B)
 * ------------------------------------------------------------------------- */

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

    static JVal make_null() { return JVal(); }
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
        return (v && v->kind == JK_STR) ? v->str : std::string(def_v ? def_v : "");
    }

    double num_or(const char *key, double def_v = 0.0) const
    {
        const JVal *v = get(key);
        if (v && v->kind == JK_NUM) return std::isfinite(v->num) ? v->num : def_v;
        return def_v;
    }

    int64_t int_or(const char *key, int64_t def_v = 0) const
    {
        const JVal *v = get(key);
        if (v && v->kind == JK_NUM && std::isfinite(v->num)) {
            return static_cast<int64_t>(std::llround(v->num));
        }
        return def_v;
    }

    bool bool_or(const char *key, bool def_v = false) const
    {
        const JVal *v = get(key);
        if (v && v->kind == JK_BOOL) return v->b;
        if (v && v->kind == JK_NUM) return v->num != 0.0;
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

namespace {

struct JParser {
    const char *s = nullptr;
    size_t len = 0;
    size_t pos = 0;

    void skip_ws()
    {
        while (pos < len) {
            unsigned char c = static_cast<unsigned char>(s[pos]);
            if (c == ' ' || c == '\t' || c == '\r' || c == '\n') {
                ++pos;
                continue;
            }
            if (c == '/' && pos + 1 < len && s[pos + 1] == '/') {
                pos += 2;
                while (pos < len && s[pos] != '\n') ++pos;
                continue;
            }
            break;
        }
    }

    bool parse_str_raw(std::string &out)
    {
        out.clear();
        if (pos >= len || s[pos] != '"') return false;
        ++pos;
        while (pos < len) {
            char c = s[pos++];
            if (c == '"') return true;
            if (c == '\\') {
                if (pos >= len) return false;
                char e = s[pos++];
                switch (e) {
                case '"': out.push_back('"'); break;
                case '\\': out.push_back('\\'); break;
                case '/': out.push_back('/'); break;
                case 'b': out.push_back('\b'); break;
                case 'f': out.push_back('\f'); break;
                case 'n': out.push_back('\n'); break;
                case 'r': out.push_back('\r'); break;
                case 't': out.push_back('\t'); break;
                case 'u': {
                    if (pos + 4 > len) return false;
                    unsigned code = 0;
                    for (int k = 0; k < 4; ++k) {
                        char hc = s[pos++];
                        code <<= 4;
                        if (hc >= '0' && hc <= '9') code |= static_cast<unsigned>(hc - '0');
                        else if (hc >= 'a' && hc <= 'f') code |= static_cast<unsigned>(10 + hc - 'a');
                        else if (hc >= 'A' && hc <= 'F') code |= static_cast<unsigned>(10 + hc - 'A');
                        else return false;
                    }
                    out.push_back((code >= 0x20u && code <= 0x7Eu) ? static_cast<char>(code) : '?');
                    break;
                }
                default:
                    out.push_back(e);
                    break;
                }
            } else {
                unsigned char uc = static_cast<unsigned char>(c);
                out.push_back((uc < 0x80u) ? c : '?');
            }
        }
        return false;
    }

    bool parse_val(JVal &out, int depth)
    {
        if (depth > 96) return false;
        skip_ws();
        if (pos >= len) return false;
        char c = s[pos];
        if (c == '"') {
            std::string st;
            if (!parse_str_raw(st)) return false;
            out = JVal::make_str(st);
            return true;
        }
        if (c == '{') {
            ++pos;
            out = JVal::make_obj();
            skip_ws();
            if (pos < len && s[pos] == '}') { ++pos; return true; }
            while (pos < len) {
                skip_ws();
                std::string key;
                if (!parse_str_raw(key)) return false;
                skip_ws();
                if (pos >= len || s[pos] != ':') return false;
                ++pos;
                JVal child;
                if (!parse_val(child, depth + 1)) return false;
                out.set(key, std::move(child));
                skip_ws();
                if (pos < len && s[pos] == ',') {
                    ++pos;
                    skip_ws();
                    if (pos < len && s[pos] == '}') { ++pos; return true; }
                    continue;
                }
                if (pos < len && s[pos] == '}') { ++pos; return true; }
                return false;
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
                if (pos < len && s[pos] == ',') {
                    ++pos;
                    skip_ws();
                    if (pos < len && s[pos] == ']') { ++pos; return true; }
                    continue;
                }
                if (pos < len && s[pos] == ']') { ++pos; return true; }
                return false;
            }
            return false;
        }
        if (pos + 4 <= len && std::memcmp(s + pos, "true", 4) == 0) {
            pos += 4; out = JVal::make_bool(true); return true;
        }
        if (pos + 5 <= len && std::memcmp(s + pos, "false", 5) == 0) {
            pos += 5; out = JVal::make_bool(false); return true;
        }
        if (pos + 4 <= len && std::memcmp(s + pos, "null", 4) == 0) {
            pos += 4; out = JVal::make_null(); return true;
        }
        if (c == '-' || c == '+' || (c >= '0' && c <= '9')) {
            char *endp = nullptr;
            double v = std::strtod(s + pos, &endp);
            if (!endp || endp == s + pos) return false;
            pos = static_cast<size_t>(endp - s);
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
        bool all_scalar = v.arr.size() <= 8u;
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

} /* namespace */

bool json_parse(const char *src, JVal &out)
{
    out = JVal::make_null();
    if (!src) return false;
    JParser p;
    p.s = src;
    p.len = std::strlen(src);
    p.pos = 0;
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
    std::memcpy(p, s.c_str(), s.size() + 1u);
    return p;
}

double now_ms()
{
    LARGE_INTEGER f, t;
    QueryPerformanceFrequency(&f);
    QueryPerformanceCounter(&t);
    return (f.QuadPart > 0) ? (static_cast<double>(t.QuadPart) * 1000.0 / static_cast<double>(f.QuadPart)) : 0.0;
}

std::string to_lower_ascii(const std::string &s)
{
    std::string r = s;
    for (char &c : r) {
        if (c >= 'A' && c <= 'Z') c = static_cast<char>(c - 'A' + 'a');
    }
    return r;
}

std::string sanitize_slug(const std::string &raw, const char *fallback)
{
    std::string out;
    out.reserve(raw.size());
    for (unsigned char uc : raw) {
        if (uc >= 'A' && uc <= 'Z') out.push_back(static_cast<char>(uc - 'A' + 'a'));
        else if ((uc >= 'a' && uc <= 'z') || (uc >= '0' && uc <= '9') || uc == '_') out.push_back(static_cast<char>(uc));
        else if (uc == '-' || uc == ' ' || uc == '.') out.push_back('_');
    }
    while (!out.empty() && out.front() == '_') out.erase(out.begin());
    while (!out.empty() && out.back() == '_') out.pop_back();
    if (out.empty()) out = (fallback && fallback[0]) ? fallback : "item";
    if (out[0] >= '0' && out[0] <= '9') out = std::string("s_") + out;
    if (out.size() > 48u) out.resize(48u);
    return out;
}

std::string escape_decl_str(const std::string &s)
{
    std::string out;
    out.reserve(s.size() + 8u);
    for (unsigned char uc : s) {
        if (uc == '"' || uc == '\\') { out.push_back('\\'); out.push_back(static_cast<char>(uc)); }
        else if (uc == '\n' || uc == '\r' || uc == '\t') out.push_back(' ');
        else if (uc >= 0x20u && uc <= 0x7Eu) out.push_back(static_cast<char>(uc));
    }
    return out;
}

std::string norm_rel_fwd(const std::string &rel)
{
    std::string r = rel;
    for (char &c : r) {
        if (c == '\\') c = '/';
    }
    while (!r.empty() && r.front() == '/') r.erase(r.begin());
    return r;
}

std::string join_win_path(const std::string &base, const std::string &rel)
{
    std::string r = base;
    while (!r.empty() && (r.back() == '\\' || r.back() == '/')) r.pop_back();
    for (char &c : r) if (c == '/') c = '\\';
    std::string sub = rel;
    while (!sub.empty() && (sub.front() == '\\' || sub.front() == '/')) sub.erase(sub.begin());
    for (char &c : sub) if (c == '/') c = '\\';
    if (sub.empty()) return r;
    return r + "\\" + sub;
}

void ensure_parent_dirs_abs(const std::string &abs_file)
{
    std::string norm = abs_file;
    for (char &c : norm) if (c == '/') c = '\\';
    size_t start = 0;
    if (norm.size() >= 3u && norm[1] == ':' && norm[2] == '\\') start = 3u;
    for (size_t i = start; i < norm.size(); ++i) {
        if (norm[i] == '\\') {
            std::string dir = norm.substr(0, i);
            if (!dir.empty()) CreateDirectoryA(dir.c_str(), nullptr);
        }
    }
}

bool file_exists_abs(const std::string &abs_path)
{
    DWORD a = GetFileAttributesA(abs_path.c_str());
    return (a != INVALID_FILE_ATTRIBUTES) && ((a & FILE_ATTRIBUTE_DIRECTORY) == 0);
}

bool read_bytes_abs(const std::string &abs_path, std::vector<uint8_t> &out)
{
    out.clear();
    FILE *fp = std::fopen(abs_path.c_str(), "rb");
    if (!fp) return false;
    if (std::fseek(fp, 0, SEEK_END) != 0) { std::fclose(fp); return false; }
    long sz = std::ftell(fp);
    if (sz < 0) { std::fclose(fp); return false; }
    std::rewind(fp);
    if (sz > 0) {
        out.resize(static_cast<size_t>(sz));
        if (std::fread(out.data(), 1u, out.size(), fp) != out.size()) {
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
    if (!read_bytes_abs(abs_path, b)) { out.clear(); return false; }
    out.assign(reinterpret_cast<const char *>(b.data()), b.size());
    return true;
}

bool write_bytes_abs(const std::string &abs_path, const void *data, size_t len)
{
    ensure_parent_dirs_abs(abs_path);
    FILE *fp = std::fopen(abs_path.c_str(), "wb");
    if (!fp) return false;
    size_t nw = (len > 0 && data) ? std::fwrite(data, 1u, len, fp) : 0u;
    std::fclose(fp);
    return nw == len;
}

void parse_double_arr(const JVal *arr, double *dst, size_t n, const double *defaults)
{
    for (size_t i = 0; i < n; ++i) dst[i] = defaults ? defaults[i] : 0.0;
    if (!arr || !arr->is_arr()) return;
    size_t lim = std::min(n, arr->arr.size());
    for (size_t i = 0; i < lim; ++i) {
        if (arr->arr[i].is_num() && std::isfinite(arr->arr[i].num)) dst[i] = arr->arr[i].num;
    }
}

JVal make_double_arr(const double *src, size_t n)
{
    JVal a = JVal::make_arr();
    for (size_t i = 0; i < n; ++i) a.push(JVal::make_num(src[i]));
    return a;
}

/* -------------------------------------------------------------------------
 * Pure C++ FIPS 180-4 SHA-256 & IEEE 802.3 CRC-32 PKZIP Packager
 * ------------------------------------------------------------------------- */

namespace {

static inline uint32_t rotr32(uint32_t x, uint32_t n)
{
    return (x >> n) | (x << (32u - n));
}

void sha256_compute(const uint8_t *data, size_t len, uint8_t out32[32])
{
    static const uint32_t k[64] = {
        0x428a2f98u, 0x71374491u, 0xb5c0fbcfu, 0xe9b5dba5u, 0x3956c25bu, 0x59f111f1u, 0x923f82a4u, 0xab1c5ed5u,
        0xd807aa98u, 0x12835b01u, 0x243185beu, 0x550c7dc3u, 0x72be5d74u, 0x80deb1feu, 0x9bdc06a7u, 0xc19bf174u,
        0xe49b69c1u, 0xefbe4786u, 0x0fc19dc6u, 0x240ca1ccu, 0x2de92c6fu, 0x4a7484aau, 0x5cb0a9dcu, 0x76f988dau,
        0x983e5152u, 0xa831c66du, 0xb00327c8u, 0xbf597fc7u, 0xc6e00bf3u, 0xd5a79147u, 0x06ca6351u, 0x14292967u,
        0x27b70a85u, 0x2e1b2138u, 0x4d2c6dfc,  0x53380d13u, 0x650a7354u, 0x766a0abbu, 0x81c2c92eu, 0x92722c85u,
        0xa2bfe8a1u, 0xa81a664bu, 0xc24b8b70u, 0xc76c51a3u, 0xd192e819u, 0xd6990624u, 0xf40e3585u, 0x106aa070u,
        0x19a4c116u, 0x1e376c08u, 0x2748774cu, 0x34b0bcb5u, 0x391c0cb3u, 0x4ed8aa4au, 0x5b9cca4fu, 0x682e6ff3u,
        0x748f82eeu, 0x78a5636fu, 0x84c87814u, 0x8cc70208u, 0x90befffa,  0xa4506cebu, 0xbef9a3f7u, 0xc67178f2u
    };
    uint32_t h[8] = {
        0x6a09e667u, 0xbb67ae85u, 0x3c6ef372u, 0xa54ff53au,
        0x510e527fu, 0x9b05688cu, 0x1f83d9abu, 0x5be0cd19u
    };

    uint64_t bit_len = static_cast<uint64_t>(len) * 8ull;
    size_t rem = len % 64u;
    size_t pad_len = (rem < 56u) ? (56u - rem) : (120u - rem);
    std::vector<uint8_t> msg(len + pad_len + 8u, 0u);
    if (len > 0 && data) std::memcpy(msg.data(), data, len);
    msg[len] = 0x80u;
    for (int i = 0; i < 8; ++i) {
        msg[msg.size() - 8u + static_cast<size_t>(i)] = static_cast<uint8_t>((bit_len >> (56 - i * 8)) & 0xFFu);
    }

    for (size_t blk = 0; blk < msg.size(); blk += 64u) {
        uint32_t w[64];
        for (int i = 0; i < 16; ++i) {
            const uint8_t *p = msg.data() + blk + static_cast<size_t>(i) * 4u;
            w[i] = (static_cast<uint32_t>(p[0]) << 24) |
                   (static_cast<uint32_t>(p[1]) << 16) |
                   (static_cast<uint32_t>(p[2]) << 8)  |
                    static_cast<uint32_t>(p[3]);
        }
        for (int i = 16; i < 64; ++i) {
            uint32_t s0 = rotr32(w[i - 15], 7u) ^ rotr32(w[i - 15], 18u) ^ (w[i - 15] >> 3u);
            uint32_t s1 = rotr32(w[i - 2], 17u) ^ rotr32(w[i - 2], 19u) ^ (w[i - 2] >> 10u);
            w[i] = w[i - 16] + s0 + w[i - 7] + s1;
        }
        uint32_t a = h[0], b = h[1], c = h[2], d = h[3];
        uint32_t e = h[4], f = h[5], g = h[6], hh = h[7];
        for (int i = 0; i < 64; ++i) {
            uint32_t S1 = rotr32(e, 6u) ^ rotr32(e, 11u) ^ rotr32(e, 25u);
            uint32_t ch = (e & f) ^ ((~e) & g);
            uint32_t temp1 = hh + S1 + ch + k[i] + w[i];
            uint32_t S0 = rotr32(a, 2u) ^ rotr32(a, 13u) ^ rotr32(a, 22u);
            uint32_t maj = (a & b) ^ (a & c) ^ (b & c);
            uint32_t temp2 = S0 + maj;
            hh = g; g = f; f = e; e = d + temp1;
            d = c; c = b; b = a; a = temp1 + temp2;
        }
        h[0] += a; h[1] += b; h[2] += c; h[3] += d;
        h[4] += e; h[5] += f; h[6] += g; h[7] += hh;
    }

    for (int i = 0; i < 8; ++i) {
        out32[i * 4 + 0] = static_cast<uint8_t>((h[i] >> 24) & 0xFFu);
        out32[i * 4 + 1] = static_cast<uint8_t>((h[i] >> 16) & 0xFFu);
        out32[i * 4 + 2] = static_cast<uint8_t>((h[i] >> 8) & 0xFFu);
        out32[i * 4 + 3] = static_cast<uint8_t>(h[i] & 0xFFu);
    }
}

uint32_t crc32_ieee(const uint8_t *data, size_t len)
{
    uint32_t crc = 0xFFFFFFFFu;
    for (size_t i = 0; i < len; ++i) {
        crc ^= static_cast<uint32_t>(data[i]);
        for (int b = 0; b < 8; ++b) {
            uint32_t mask = static_cast<uint32_t>(-static_cast<int32_t>(crc & 1u));
            crc = (crc >> 1u) ^ (0xEDB88320u & mask);
        }
    }
    return ~crc;
}

inline void zip_u16(std::vector<uint8_t> &b, uint16_t v)
{
    b.push_back(static_cast<uint8_t>(v & 0xFFu));
    b.push_back(static_cast<uint8_t>((v >> 8u) & 0xFFu));
}

inline void zip_u32(std::vector<uint8_t> &b, uint32_t v)
{
    b.push_back(static_cast<uint8_t>(v & 0xFFu));
    b.push_back(static_cast<uint8_t>((v >> 8u) & 0xFFu));
    b.push_back(static_cast<uint8_t>((v >> 16u) & 0xFFu));
    b.push_back(static_cast<uint8_t>((v >> 24u) & 0xFFu));
}

} /* namespace */

std::string sha256_hex_bytes(const void *data, size_t len)
{
    uint8_t d[32];
    sha256_compute(static_cast<const uint8_t *>(data), len, d);
    static const char kHex[] = "0123456789abcdef";
    std::string out(64u, '0');
    for (size_t i = 0; i < 32u; ++i) {
        out[i * 2u + 0u] = kHex[(d[i] >> 4u) & 0xFu];
        out[i * 2u + 1u] = kHex[d[i] & 0xFu];
    }
    return out;
}

struct ZipEntry {
    std::string rel_path;
    std::vector<uint8_t> data;
};

void build_store_zip_bytes(const std::vector<ZipEntry> &entries, std::vector<uint8_t> &out_zip)
{
    out_zip.clear();
    struct CdRec {
        std::string name;
        uint32_t crc = 0;
        uint32_t sz = 0;
        uint32_t local_off = 0;
    };
    std::vector<CdRec> cd;
    cd.reserve(entries.size());

    for (const auto &e : entries) {
        std::string nm = norm_rel_fwd(e.rel_path);
        uint32_t sz = static_cast<uint32_t>(e.data.size());
        uint32_t crc = sz ? crc32_ieee(e.data.data(), e.data.size()) : 0u;
        uint32_t off = static_cast<uint32_t>(out_zip.size());

        /* Local file header PK\x03\x04 */
        zip_u32(out_zip, 0x04034B50u);
        zip_u16(out_zip, 20u); /* version needed 2.0 */
        zip_u16(out_zip, 0u);  /* flags */
        zip_u16(out_zip, 0u);  /* method 0 = STORE (reproducible deterministic archive) */
        zip_u16(out_zip, 0u);  /* mod time */
        zip_u16(out_zip, 0x559Au); /* mod date (deterministic) */
        zip_u32(out_zip, crc);
        zip_u32(out_zip, sz);
        zip_u32(out_zip, sz);
        zip_u16(out_zip, static_cast<uint16_t>(nm.size()));
        zip_u16(out_zip, 0u);
        out_zip.insert(out_zip.end(), nm.begin(), nm.end());
        if (!e.data.empty()) {
            out_zip.insert(out_zip.end(), e.data.begin(), e.data.end());
        }

        CdRec r;
        r.name = nm;
        r.crc = crc;
        r.sz = sz;
        r.local_off = off;
        cd.push_back(std::move(r));
    }

    uint32_t cd_off = static_cast<uint32_t>(out_zip.size());
    for (const auto &r : cd) {
        /* Central directory header PK\x01\x02 */
        zip_u32(out_zip, 0x02014B50u);
        zip_u16(out_zip, 20u);
        zip_u16(out_zip, 20u);
        zip_u16(out_zip, 0u);
        zip_u16(out_zip, 0u);
        zip_u16(out_zip, 0u);
        zip_u16(out_zip, 0x559Au);
        zip_u32(out_zip, r.crc);
        zip_u32(out_zip, r.sz);
        zip_u32(out_zip, r.sz);
        zip_u16(out_zip, static_cast<uint16_t>(r.name.size()));
        zip_u16(out_zip, 0u);
        zip_u16(out_zip, 0u);
        zip_u16(out_zip, 0u);
        zip_u16(out_zip, 0u);
        zip_u32(out_zip, 0u);
        zip_u32(out_zip, r.local_off);
        out_zip.insert(out_zip.end(), r.name.begin(), r.name.end());
    }
    uint32_t cd_sz = static_cast<uint32_t>(out_zip.size()) - cd_off;

    /* End of central directory PK\x05\x06 */
    zip_u32(out_zip, 0x06054B50u);
    zip_u16(out_zip, 0u);
    zip_u16(out_zip, 0u);
    zip_u16(out_zip, static_cast<uint16_t>(cd.size()));
    zip_u16(out_zip, static_cast<uint16_t>(cd.size()));
    zip_u32(out_zip, cd_sz);
    zip_u32(out_zip, cd_off);
    zip_u16(out_zip, 0u);
}

/* -------------------------------------------------------------------------
 * Workspace, Transactional Co-Edit Writers, 3-Way CST Merge & Sourcemap
 * ------------------------------------------------------------------------- */

bool ensure_mod_workspace(const char *mod_dir, std::string &out_salt, df_diag_list_t *diags)
{
    out_salt = "frnt2016";
    if (!mod_dir || !mod_dir[0]) {
        df_diag_add(diags, 0, DF_SEV_ERROR, "DF_FRONTIER_NO_MOD_DIR", "", 0,
                    "Frontier Studio requires a non-empty mod_dir.");
        return false;
    }
    CreateDirectoryA(mod_dir, nullptr);
    if (!df_studio_ensure_layout(mod_dir, diags)) return false;

    CreateDirectoryA(join_win_path(mod_dir, ".studio/frontier").c_str(), nullptr);
    CreateDirectoryA(join_win_path(mod_dir, ".studio/frontier/kiosk").c_str(), nullptr);
    CreateDirectoryA(join_win_path(mod_dir, ".studio/frontier/narrative").c_str(), nullptr);
    CreateDirectoryA(join_win_path(mod_dir, ".studio/frontier/atmosphere").c_str(), nullptr);
    CreateDirectoryA(join_win_path(mod_dir, ".studio/exports").c_str(), nullptr);
    CreateDirectoryA(join_win_path(mod_dir, ".studio/exports/prefabs").c_str(), nullptr);
    CreateDirectoryA(join_win_path(mod_dir, ".studio/sources/strings").c_str(), nullptr);
    CreateDirectoryA(join_win_path(mod_dir, ".studio/sources/audio").c_str(), nullptr);
    CreateDirectoryA(join_win_path(mod_dir, ".studio/sources/video").c_str(), nullptr);
    CreateDirectoryA(join_win_path(mod_dir, ".studio/sources/sky").c_str(), nullptr);
    CreateDirectoryA(join_win_path(mod_dir, ".studio/decls").c_str(), nullptr);

    std::string mj_abs = join_win_path(mod_dir, "mod.json");
    if (!file_exists_abs(mj_abs)) {
        const char *default_mj =
            "{\n"
            "  \"id\": \"frontier-studio-mod\",\n"
            "  \"name\": \"Frontier Studio Mod\",\n"
            "  \"version\": \"1.0.0\",\n"
            "  \"author\": \"Doomforge Studio\",\n"
            "  \"snapmap-plus\": {\n"
            "    \"format\": 2,\n"
            "    \"salt\": \"frnt2016\"\n"
            "  }\n"
            "}\n";
        if (!df_coedit_write_transactional(nullptr, mod_dir, "mod.json",
                                           reinterpret_cast<const unsigned char *>(default_mj),
                                           std::strlen(default_mj), "frontier.init_mod", diags)) {
            return false;
        }
    } else {
        std::string mj_txt;
        if (read_text_abs(mj_abs, mj_txt)) {
            JVal mj;
            if (json_parse(mj_txt.c_str(), mj) && mj.is_obj()) {
                const JVal *sp = mj.get("snapmap-plus");
                if (sp && sp->is_obj()) {
                    std::string s = sp->str_or("salt", "");
                    if (s.size() == 8u) out_salt = s;
                }
            }
        }
    }
    return true;
}

bool write_bytes_tx(const char *mod_dir, const std::string &rel_path,
                    const void *data, size_t len, const char *actor_label,
                    df_diag_list_t *diags)
{
    std::string rel = norm_rel_fwd(rel_path);
    const auto *p = static_cast<const unsigned char *>(data ? data : "");
    return df_coedit_write_transactional(nullptr, mod_dir, rel.c_str(), p, len,
                                         actor_label ? actor_label : "frontier", diags) != 0;
}

bool write_text_tx(const char *mod_dir, const std::string &rel_path,
                   const std::string &text, const char *actor_label,
                   df_diag_list_t *diags)
{
    return write_bytes_tx(mod_dir, rel_path, text.data(), text.size(), actor_label, diags);
}

bool write_cooked_decl_merged(const char *mod_dir, const std::string &rel_path,
                              const std::string &decl_text, const char *actor_label,
                              int *out_conflicts, df_diag_list_t *diags)
{
    std::string rel = norm_rel_fwd(rel_path);
    std::string abs = join_win_path(mod_dir, rel);
    std::vector<uint8_t> prior;
    bool had_prior = file_exists_abs(abs) && read_bytes_abs(abs, prior);

    int conflicts = 0;
    if (!df_ledger_merge_or_write_cooked(mod_dir, rel.c_str(), decl_text.c_str(), &conflicts, diags)) {
        return false;
    }
    if (out_conflicts) *out_conflicts = conflicts;

    std::vector<uint8_t> merged_bytes;
    if (!read_bytes_abs(abs, merged_bytes)) return false;

    if (had_prior) write_bytes_abs(abs, prior.data(), prior.size());
    else DeleteFileA(abs.c_str());

    if (!df_undo_record_write(mod_dir, rel.c_str(), merged_bytes.data(), merged_bytes.size(),
                              actor_label ? actor_label : "frontier.cst_merge", diags)) {
        if (!had_prior) write_bytes_abs(abs, merged_bytes.data(), merged_bytes.size());
        return false;
    }
    if (!write_bytes_abs(abs, merged_bytes.data(), merged_bytes.size())) {
        df_diag_add(diags, 0, DF_SEV_ERROR, "DF_FRONTIER_WRITE_FAILED", rel.c_str(), 0,
                    "Failed writing merged CST declaration to disk.");
        return false;
    }
    DeleteFileA(join_win_path(mod_dir, ".studio/local/redo.journal").c_str());
    return true;
}

bool write_lua_with_sourcemap(const char *mod_dir, const std::string &sidecar_rel,
                              const std::string &lua_rel, const std::string &lua_text,
                              const char *actor_label, int &io_files_written,
                              df_diag_list_t *diags)
{
    if (!write_text_tx(mod_dir, lua_rel, lua_text, actor_label, diags)) return false;
    ++io_files_written;

    /* Extract `-- @df:node <id>` anchor markers into `.studio/frontier/.../<slug>.sourcemap.json` */
    JVal sm = JVal::make_obj();
    sm.set("schema_version", JVal::make_int(1));
    sm.set("sidecar_path", JVal::make_str(norm_rel_fwd(sidecar_rel)));
    sm.set("script_path", JVal::make_str(norm_rel_fwd(lua_rel)));
    JVal mappings = JVal::make_arr();

    int line_no = 1;
    size_t pos = 0;
    while (pos < lua_text.size()) {
        size_t eol = lua_text.find('\n', pos);
        std::string ln = (eol == std::string::npos) ? lua_text.substr(pos) : lua_text.substr(pos, eol - pos);
        if (!ln.empty() && ln.back() == '\r') ln.pop_back();
        size_t tag = ln.find("@df:node ");
        if (tag != std::string::npos) {
            std::string nid = ln.substr(tag + 9u);
            while (!nid.empty() && (nid.front() == ' ' || nid.front() == '\t')) nid.erase(nid.begin());
            while (!nid.empty() && (nid.back() == ' ' || nid.back() == '\t')) nid.pop_back();
            if (!nid.empty()) {
                JVal m = JVal::make_obj();
                m.set("node_id", JVal::make_str(nid));
                m.set("line", JVal::make_int(line_no));
                mappings.push(std::move(m));
            }
        }
        if (eol == std::string::npos) break;
        pos = eol + 1u;
        ++line_no;
    }
    sm.set("mappings", std::move(mappings));

    std::string sm_rel = norm_rel_fwd(sidecar_rel);
    if (sm_rel.size() > 5u && sm_rel.compare(sm_rel.size() - 5u, 5u, ".json") == 0) {
        sm_rel.resize(sm_rel.size() - 5u);
    }
    sm_rel += ".sourcemap.json";
    if (!write_text_tx(mod_dir, sm_rel, json_stringify(sm, true), actor_label, diags)) return false;
    ++io_files_written;
    return true;
}

/* Forward declarations for Studio 4 ("narrative") & Studio 5 ("atmosphere") */
int narrative_init_doc(df_core_ctx_t *core_opt, const char *mod_dir, const char *subkind,
                       const std::string &slug, const char *template_id,
                       char *out_sidecar_rel, size_t out_cap, df_diag_list_t *diags);
char *narrative_preview_json(df_core_ctx_t *core_opt, const char *mod_dir_opt,
                             const char *doc_json_text, df_diag_list_t *diags);
int narrative_compile_doc(df_core_ctx_t *core_opt, const char *mod_dir,
                          const std::string &sidecar_rel, const std::string &doc_txt,
                          df_frontier_report_t *out_rep, df_diag_list_t *diags);

int atmosphere_init_doc(df_core_ctx_t *core_opt, const char *mod_dir, const char *subkind,
                        const std::string &slug, const char *template_id,
                        char *out_sidecar_rel, size_t out_cap, df_diag_list_t *diags);
char *atmosphere_preview_json(df_core_ctx_t *core_opt, const char *mod_dir_opt,
                              const char *doc_json_text, df_diag_list_t *diags);
int atmosphere_compile_doc(df_core_ctx_t *core_opt, const char *mod_dir,
                           const std::string &sidecar_rel, const std::string &doc_txt,
                           df_frontier_report_t *out_rep, df_diag_list_t *diags);

/* =========================================================================
 * STUDIO 3: "kiosk" (Diegetic 3D Touchscreens, Cursor Kiosks, Bink2 & Kits)
 * ========================================================================= */

namespace {

static constexpr double kPi = 3.14159265358979323846;

/* Build a valid 44-byte Bink2 ("KB2j") header + deterministic stub payload so offline
 * header magic, dimensions, frame rate, and audio track inspection work hermetically. */
void build_synthetic_bink2_header(uint32_t width, uint32_t height,
                                  uint32_t frame_count, uint32_t fps_num, uint32_t fps_den,
                                  std::vector<uint8_t> &out_bk2)
{
    out_bk2.clear();
    if (width == 0) width = 1280u;
    if (height == 0) height = 720u;
    if (frame_count == 0) frame_count = 120u;
    if (fps_num == 0) fps_num = 30u;
    if (fps_den == 0) fps_den = 1u;

    const uint32_t payload_bytes = 64u;
    const uint32_t file_size_field = 44u - 8u + payload_bytes; /* RAD Bink2 stores file_size - 8 at offset 4 */

    auto put32 = [&](uint32_t v) {
        out_bk2.push_back(static_cast<uint8_t>(v & 0xFFu));
        out_bk2.push_back(static_cast<uint8_t>((v >> 8u) & 0xFFu));
        out_bk2.push_back(static_cast<uint8_t>((v >> 16u) & 0xFFu));
        out_bk2.push_back(static_cast<uint8_t>((v >> 24u) & 0xFFu));
    };

    /* 0x00: Magic "KB2j" (Bink 2.2+) */
    out_bk2.push_back('K'); out_bk2.push_back('B'); out_bk2.push_back('2'); out_bk2.push_back('j');
    /* 0x04: File size minus 8 */
    put32(file_size_field);
    /* 0x08: Frame count */
    put32(frame_count);
    /* 0x0C: Largest frame size in bytes */
    put32(16384u);
    /* 0x10: Internal frame count */
    put32(frame_count);
    /* 0x14: Video width */
    put32(width);
    /* 0x18: Video height */
    put32(height);
    /* 0x1C: FPS dividend (numerator) */
    put32(fps_num);
    /* 0x20: FPS divisor (denominator) */
    put32(fps_den);
    /* 0x24: Video flags */
    put32(0x00000000u);
    /* 0x28: Audio track count */
    put32(1u);
    /* 0x2C..0x6B: Frame offset table & audio track descriptor stub */
    for (uint32_t i = 0; i < payload_bytes; ++i) {
        out_bk2.push_back(static_cast<uint8_t>((i * 29u + 7u) & 0xFFu));
    }
}

JVal inspect_bink2_bytes(const std::vector<uint8_t> &b, const std::string &path_label)
{
    JVal r = JVal::make_obj();
    r.set("path", JVal::make_str(path_label));
    r.set("file_size", JVal::make_int(static_cast<int64_t>(b.size())));
    if (b.size() < 44u) {
        r.set("valid", JVal::make_bool(false));
        r.set("magic", JVal::make_cstr(""));
        r.set("error", JVal::make_cstr("Bink2 header truncated (< 44 bytes)."));
        return r;
    }
    auto rd32 = [&](size_t off) -> uint32_t {
        return static_cast<uint32_t>(b[off]) |
               (static_cast<uint32_t>(b[off + 1u]) << 8u) |
               (static_cast<uint32_t>(b[off + 2u]) << 16u) |
               (static_cast<uint32_t>(b[off + 3u]) << 24u);
    };
    std::string magic(reinterpret_cast<const char *>(b.data()), 4u);
    bool magic_ok = (b[0] == 'K' && b[1] == 'B' && b[2] == '2' &&
                     b[3] >= 'a' && b[3] <= 'z');
    uint32_t fsz_m8 = rd32(4u);
    uint32_t frames = rd32(8u);
    uint32_t max_fr = rd32(12u);
    uint32_t width  = rd32(20u);
    uint32_t height = rd32(24u);
    uint32_t fps_n  = rd32(28u);
    uint32_t fps_d  = rd32(32u);
    uint32_t vflags = rd32(36u);
    uint32_t aud_tr = rd32(40u);
    double fps = (fps_d > 0u) ? (static_cast<double>(fps_n) / static_cast<double>(fps_d)) : 0.0;
    bool dims_ok = (width >= 16u && width <= 8192u && height >= 16u && height <= 8192u && frames >= 1u && fps > 0.1);

    r.set("valid", JVal::make_bool(magic_ok && dims_ok));
    r.set("magic", JVal::make_str(magic));
    r.set("header_size_field", JVal::make_int(fsz_m8));
    r.set("frame_count", JVal::make_int(frames));
    r.set("max_frame_bytes", JVal::make_int(max_fr));
    r.set("width", JVal::make_int(width));
    r.set("height", JVal::make_int(height));
    r.set("fps_num", JVal::make_int(fps_n));
    r.set("fps_den", JVal::make_int(fps_d));
    r.set("fps", JVal::make_num(fps));
    r.set("video_flags", JVal::make_int(vflags));
    r.set("audio_tracks", JVal::make_int(aud_tr));
    r.set("duration_sec", JVal::make_num(fps > 0.0 ? static_cast<double>(frames) / fps : 0.0));
    return r;
}

bool is_prefab_kit_template(const std::string &subkind, const std::string &tpl)
{
    std::string sk = to_lower_ascii(subkind);
    std::string tp = to_lower_ascii(tpl);
    if (sk == "prefab_kit" || sk == "kit" || sk == "sh_prefab") return true;
    if (tp == "mystery_weapon_crate_kit" || tp == "perk_shrine_kit") return true;
    return false;
}

void build_kiosk_template_doc(const std::string &slug, const std::string &subkind_in,
                              const std::string &tpl_in, JVal &doc)
{
    std::string tpl = to_lower_ascii(tpl_in);
    bool is_kit = is_prefab_kit_template(subkind_in, tpl);

    if (is_kit) {
        if (tpl != "perk_shrine_kit") tpl = "mystery_weapon_crate_kit";
        doc = JVal::make_obj();
        doc.set("schemaVersion", JVal::make_int(1));
        doc.set("studio", JVal::make_cstr("kiosk"));
        doc.set("subkind", JVal::make_cstr("prefab_kit"));
        doc.set("kitId", JVal::make_str(slug));
        doc.set("template", JVal::make_str(tpl));

        if (tpl == "perk_shrine_kit") {
            doc.set("title", JVal::make_cstr("Argent Rune Trial Perk Shrine Kit"));
            doc.set("category", JVal::make_cstr("Progression"));
            doc.set("description", JVal::make_cstr("Drop-in multi-entity Argent Rune shrine pedestal, touchscreen glyph selector, and FX relay."));
        } else {
            doc.set("title", JVal::make_cstr("UAC Mystery Weapon Crate Kit"));
            doc.set("category", JVal::make_cstr("Economy"));
            doc.set("description", JVal::make_cstr("Drop-in multi-entity weapon vendor crate, diegetic price terminal, and weighted roll controller."));
        }

        auto mk_ent = [](const char *id, const char *def, double x, double y, double z, double yaw) {
            JVal e = JVal::make_obj();
            e.set("localId", JVal::make_cstr(id));
            e.set("entityDef", JVal::make_cstr(def));
            double p[3] = { x, y, z };
            double a[3] = { 0.0, yaw, 0.0 };
            double s[3] = { 1.0, 1.0, 1.0 };
            e.set("pos", make_double_arr(p, 3));
            e.set("angles", make_double_arr(a, 3));
            e.set("scale", make_double_arr(s, 3));
            return e;
        };

        JVal ents = JVal::make_arr();
        std::string own_ent = "entities/" + slug + ".decl";
        if (tpl == "perk_shrine_kit") {
            ents.push(mk_ent("shrine_pedestal", own_ent.c_str(), 0.0, 0.0, 0.0, 0.0));
            ents.push(mk_ent("rune_kiosk", own_ent.c_str(), 18.0, 0.0, 44.0, 180.0));
            ents.push(mk_ent("shrine_fx_relay", own_ent.c_str(), 0.0, 0.0, 72.0, 0.0));
        } else {
            ents.push(mk_ent("crate_body", own_ent.c_str(), 0.0, 0.0, 0.0, 0.0));
            ents.push(mk_ent("kiosk_screen", own_ent.c_str(), 0.0, -24.0, 46.0, 90.0));
            ents.push(mk_ent("logic_controller", own_ent.c_str(), 0.0, 0.0, 64.0, 0.0));
        }
        doc.set("entities", std::move(ents));

        JVal wiring = JVal::make_arr();
        if (tpl == "perk_shrine_kit") {
            JVal w1 = JVal::make_obj();
            w1.set("from", JVal::make_cstr("rune_kiosk"));
            w1.set("signal", JVal::make_cstr("OnTrialAccepted"));
            w1.set("to", JVal::make_cstr("shrine_fx_relay"));
            w1.set("slot", JVal::make_cstr("GrantPerk"));
            w1.set("delayMs", JVal::make_int(0));
            wiring.push(std::move(w1));

            JVal w2 = JVal::make_obj();
            w2.set("from", JVal::make_cstr("shrine_fx_relay"));
            w2.set("signal", JVal::make_cstr("OnPerkGranted"));
            w2.set("to", JVal::make_cstr("shrine_pedestal"));
            w2.set("slot", JVal::make_cstr("DeactivateShrine"));
            w2.set("delayMs", JVal::make_int(250));
            wiring.push(std::move(w2));
        } else {
            JVal w1 = JVal::make_obj();
            w1.set("from", JVal::make_cstr("kiosk_screen"));
            w1.set("signal", JVal::make_cstr("OnPurchased"));
            w1.set("to", JVal::make_cstr("logic_controller"));
            w1.set("slot", JVal::make_cstr("RollWeapon"));
            w1.set("delayMs", JVal::make_int(0));
            wiring.push(std::move(w1));

            JVal w2 = JVal::make_obj();
            w2.set("from", JVal::make_cstr("logic_controller"));
            w2.set("signal", JVal::make_cstr("OnWeaponReady"));
            w2.set("to", JVal::make_cstr("crate_body"));
            w2.set("slot", JVal::make_cstr("OpenLid"));
            w2.set("delayMs", JVal::make_int(150));
            wiring.push(std::move(w2));
        }
        doc.set("wiring", std::move(wiring));

        JVal props = JVal::make_arr();
        {
            JVal p = JVal::make_obj();
            p.set("name", JVal::make_cstr(tpl == "perk_shrine_kit" ? "perk_cost" : "activation_cost"));
            p.set("type", JVal::make_cstr("int"));
            p.set("default", JVal::make_int(tpl == "perk_shrine_kit" ? 500 : 950));
            p.set("targetEntity", JVal::make_cstr(tpl == "perk_shrine_kit" ? "shrine_fx_relay" : "logic_controller"));
            props.push(std::move(p));
        }
        doc.set("exposedProps", std::move(props));

        JVal roots = JVal::make_arr();
        roots.push(JVal::make_str("entities/" + slug + ".decl"));
        roots.push(JVal::make_str("scripts/" + slug + "_kiosk.lua"));
        doc.set("requiredRoots", std::move(roots));
        return;
    }

    if (tpl != "security_keypad_bswf" && tpl != "security_bink2_monitor") {
        tpl = "armory_upgrade_kiosk";
    }

    doc = JVal::make_obj();
    doc.set("schemaVersion", JVal::make_int(1));
    doc.set("studio", JVal::make_cstr("kiosk"));
    doc.set("subkind", JVal::make_cstr("kiosk"));
    doc.set("kioskId", JVal::make_str(slug));
    doc.set("template", JVal::make_str(tpl));

    std::string backend = "zero_flash_lua";
    std::string theme = "uac_amber";
    std::string title = "UAC Armory Upgrade Terminal";
    if (tpl == "security_keypad_bswf") {
        backend = "bswf_v23";
        theme = "uac_cyan_bswf";
        title = "UAC Security Access Keypad";
    } else if (tpl == "security_bink2_monitor") {
        backend = "bink2_video";
        theme = "lazarus_green";
        title = "UAC Surveillance Bink2 Monitor";
    }
    doc.set("title", JVal::make_str(title));
    doc.set("backend", JVal::make_str(backend));
    doc.set("hostPropModel", JVal::make_cstr("snapmaps/props/new/terminal_01"));
    doc.set("cursorTheme", JVal::make_str(theme));

    double canvas_px[2] = { 1024.0, 640.0 };
    doc.set("canvasPx", make_double_arr(canvas_px, 2));

    JVal quad = JVal::make_obj();
    double q_origin[3] = { 14.5, 0.0, 56.0 };
    double q_normal[3] = { 1.0, 0.0, 0.18 };
    quad.set("origin", make_double_arr(q_origin, 3));
    quad.set("normal", make_double_arr(q_normal, 3));
    quad.set("widthUnits", JVal::make_num(36.0));
    quad.set("heightUnits", JVal::make_num(22.5));
    doc.set("screenQuadLocal", std::move(quad));

    JVal cam = JVal::make_obj();
    double eye[3] = { 46.0, 0.0, 59.0 };
    double look[3] = { 14.5, 0.0, 56.0 };
    cam.set("eyeOffset", make_double_arr(eye, 3));
    cam.set("lookAtOffset", make_double_arr(look, 3));
    cam.set("fov", JVal::make_num(62.0));
    cam.set("blendInMs", JVal::make_int(300));
    doc.set("cameraAnchor", std::move(cam));

    if (backend == "bink2_video") {
        doc.set("videoBk2Path", JVal::make_str(".studio/sources/video/" + slug + ".bk2"));
    } else {
        doc.set("videoBk2Path", JVal::make_cstr(""));
    }

    JVal pages = JVal::make_arr();
    JVal page = JVal::make_obj();
    page.set("id", JVal::make_cstr("main"));
    page.set("backgroundMaterial", JVal::make_str(
        backend == "bink2_video" ? ("materials/" + slug + "_video") : "_white"));

    JVal hotspots = JVal::make_arr();
    if (tpl == "security_keypad_bswf") {
        const char *k_labels[4] = { "1", "2", "3", "ENTER" };
        const char *k_ids[4]    = { "key_1", "key_2", "key_3", "key_enter" };
        for (int i = 0; i < 4; ++i) {
            JVal h = JVal::make_obj();
            h.set("id", JVal::make_cstr(k_ids[i]));
            h.set("shape", JVal::make_cstr("rect"));
            double r[4] = { 96.0 + i * 216.0, 240.0, 184.0, 140.0 };
            h.set("rectPx", make_double_arr(r, 4));
            h.set("label", JVal::make_cstr(k_labels[i]));
            h.set("costVar", JVal::make_cstr(""));
            h.set("costAmount", JVal::make_int(0));
            h.set("serverRpc", JVal::make_str(std::string("keypad_") + k_ids[i]));
            h.set("soundClick", JVal::make_cstr("play_ui_select"));
            hotspots.push(std::move(h));
        }
    } else {
        {
            JVal h1 = JVal::make_obj();
            h1.set("id", JVal::make_cstr("btn_damage_tier"));
            h1.set("shape", JVal::make_cstr("rect"));
            double r1[4] = { 80.0, 160.0, 380.0, 120.0 };
            h1.set("rectPx", make_double_arr(r1, 4));
            h1.set("label", JVal::make_cstr("ARGENT DAMAGE +25%"));
            h1.set("costVar", JVal::make_cstr("credits"));
            h1.set("costAmount", JVal::make_int(500));
            h1.set("serverRpc", JVal::make_cstr("buy_damage_tier"));
            h1.set("soundClick", JVal::make_cstr("play_ui_confirm"));
            hotspots.push(std::move(h1));
        }
        {
            JVal h2 = JVal::make_obj();
            h2.set("id", JVal::make_cstr("btn_armor_tier"));
            h2.set("shape", JVal::make_cstr("rect"));
            double r2[4] = { 80.0, 320.0, 380.0, 120.0 };
            h2.set("rectPx", make_double_arr(r2, 4));
            h2.set("label", JVal::make_cstr("PRAETOR PLATING +50"));
            h2.set("costVar", JVal::make_cstr("credits"));
            h2.set("costAmount", JVal::make_int(350));
            h2.set("serverRpc", JVal::make_cstr("buy_armor_tier"));
            h2.set("soundClick", JVal::make_cstr("play_ui_confirm"));
            hotspots.push(std::move(h2));
        }
        {
            /* Circle hotspot so both rect AND circle cursor hit-testing are exercised! */
            JVal h3 = JVal::make_obj();
            h3.set("id", JVal::make_cstr("orb_overcharge"));
            h3.set("shape", JVal::make_cstr("circle"));
            double c3[3] = { 740.0, 300.0, 110.0 }; /* cx, cy, radiusPx */
            h3.set("circlePx", make_double_arr(c3, 3));
            h3.set("label", JVal::make_cstr("SIPHON OVERCHARGE"));
            h3.set("costVar", JVal::make_cstr("credits"));
            h3.set("costAmount", JVal::make_int(750));
            h3.set("serverRpc", JVal::make_cstr("buy_overcharge"));
            h3.set("soundClick", JVal::make_cstr("play_ui_confirm"));
            hotspots.push(std::move(h3));
        }
    }
    page.set("hotspots", std::move(hotspots));
    pages.push(std::move(page));
    doc.set("pages", std::move(pages));
}

void vec3_norm(double v[3])
{
    double l = std::sqrt(v[0] * v[0] + v[1] * v[1] + v[2] * v[2]);
    if (l > 1e-8) { v[0] /= l; v[1] /= l; v[2] /= l; }
    else { v[0] = 1.0; v[1] = 0.0; v[2] = 0.0; }
}

void vec3_cross(const double a[3], const double b[3], double out[3])
{
    out[0] = a[1] * b[2] - a[2] * b[1];
    out[1] = a[2] * b[0] - a[0] * b[2];
    out[2] = a[0] * b[1] - a[1] * b[0];
}

JVal evaluate_kiosk_preview_dom(const char *mod_dir_opt, const JVal &doc, df_diag_list_t *diags)
{
    JVal out = JVal::make_obj();
    out.set("ok", JVal::make_bool(true));
    out.set("studio", JVal::make_cstr("kiosk"));

    std::string subkind = to_lower_ascii(doc.str_or("subkind", doc.has("kitId") ? "prefab_kit" : "kiosk"));
    if (subkind == "prefab_kit" || doc.has("kitId")) {
        std::string slug = sanitize_slug(doc.str_or("kitId", doc.str_or("slug", "kit").c_str()), "kit");
        out.set("subkind", JVal::make_cstr("prefab_kit"));
        out.set("slug", JVal::make_str(slug));
        out.set("title", JVal::make_str(doc.str_or("title", "Prefab Kit")));
        out.set("category", JVal::make_str(doc.str_or("category", "Economy")));

        const JVal *ents = doc.get("entities");
        const JVal *wires = doc.get("wiring");
        const JVal *roots = doc.get("requiredRoots");

        double bmin[3] = {  1e9,  1e9,  1e9 };
        double bmax[3] = { -1e9, -1e9, -1e9 };
        std::vector<std::string> ids;
        JVal ent_out = JVal::make_arr();
        if (ents && ents->is_arr()) {
            for (const auto &e : ents->arr) {
                std::string lid = e.str_or("localId", "node");
                ids.push_back(lid);
                double pdef[3] = { 0.0, 0.0, 0.0 };
                double adef[3] = { 0.0, 0.0, 0.0 };
                double p[3], a[3];
                parse_double_arr(e.get("pos"), p, 3, pdef);
                parse_double_arr(e.get("angles"), a, 3, adef);
                for (int k = 0; k < 3; ++k) {
                    bmin[k] = std::min(bmin[k], p[k] - 24.0);
                    bmax[k] = std::max(bmax[k], p[k] + 24.0);
                }
                JVal eo = JVal::make_obj();
                eo.set("local_id", JVal::make_str(lid));
                eo.set("entity_def", JVal::make_str(e.str_or("entityDef", "")));
                eo.set("pos", make_double_arr(p, 3));
                eo.set("angles", make_double_arr(a, 3));
                ent_out.push(std::move(eo));
            }
        }
        if (ids.empty()) {
            bmin[0] = bmin[1] = bmin[2] = -24.0;
            bmax[0] = bmax[1] = bmax[2] =  24.0;
        }
        out.set("entity_count", JVal::make_int(static_cast<int64_t>(ids.size())));
        out.set("entities", std::move(ent_out));

        JVal aabb = JVal::make_obj();
        aabb.set("min", make_double_arr(bmin, 3));
        aabb.set("max", make_double_arr(bmax, 3));
        out.set("bounds_aabb", std::move(aabb));

        int valid_wires = 0;
        int broken_wires = 0;
        JVal wire_out = JVal::make_arr();
        if (wires && wires->is_arr()) {
            for (const auto &w : wires->arr) {
                std::string fn = w.str_or("from", "");
                std::string tn = w.str_or("to", "");
                bool has_f = std::find(ids.begin(), ids.end(), fn) != ids.end();
                bool has_t = std::find(ids.begin(), ids.end(), tn) != ids.end();
                bool ok_w = has_f && has_t && !w.str_or("signal", "").empty() && !w.str_or("slot", "").empty();
                if (ok_w) ++valid_wires;
                else {
                    ++broken_wires;
                    df_diag_add(diags, 2, DF_SEV_WARNING, "DF_FRONTIER_KIT_BROKEN_WIRE", slug.c_str(), 0,
                                "Prefab kit wiring references an unknown localId or empty signal/slot.");
                }
                JVal wo = JVal::make_obj();
                wo.set("from", JVal::make_str(fn));
                wo.set("signal", JVal::make_str(w.str_or("signal", "")));
                wo.set("to", JVal::make_str(tn));
                wo.set("slot", JVal::make_str(w.str_or("slot", "")));
                wo.set("delay_ms", JVal::make_int(w.int_or("delayMs", 0)));
                wo.set("valid", JVal::make_bool(ok_w));
                wire_out.push(std::move(wo));
            }
        }
        JVal wsum = JVal::make_obj();
        wsum.set("total_edges", JVal::make_int(valid_wires + broken_wires));
        wsum.set("valid_edges", JVal::make_int(valid_wires));
        wsum.set("broken_edges", JVal::make_int(broken_wires));
        wsum.set("edges", std::move(wire_out));
        out.set("wiring_summary", std::move(wsum));

        JVal slice_sum = JVal::make_obj();
        JVal rlist = JVal::make_arr();
        int existing_roots = 0;
        if (roots && roots->is_arr()) {
            for (const auto &rt : roots->arr) {
                if (!rt.is_str()) continue;
                std::string rel = norm_rel_fwd(rt.str);
                bool ex = (mod_dir_opt && mod_dir_opt[0]) ? file_exists_abs(join_win_path(mod_dir_opt, rel)) : false;
                if (ex) ++existing_roots;
                JVal ro = JVal::make_obj();
                ro.set("root", JVal::make_str(rel));
                ro.set("present_on_disk", JVal::make_bool(ex));
                rlist.push(std::move(ro));
            }
        }
        slice_sum.set("required_root_count", JVal::make_int(static_cast<int64_t>(rlist.arr.size())));
        slice_sum.set("present_root_count", JVal::make_int(existing_roots));
        slice_sum.set("export_zip_rel", JVal::make_str(".studio/exports/prefabs/" + slug + ".sh_prefab.zip"));
        slice_sum.set("roots", std::move(rlist));
        out.set("unit_slice_summary", std::move(slice_sum));
        return out;
    }

    /* Kiosk 3D screen quad + gui_look_anchor frustum + normalized hit-test boxes + Bink2 inspector */
    std::string slug = sanitize_slug(doc.str_or("kioskId", doc.str_or("slug", "kiosk").c_str()), "kiosk");
    std::string backend = to_lower_ascii(doc.str_or("backend", "zero_flash_lua"));
    out.set("subkind", JVal::make_cstr("kiosk"));
    out.set("slug", JVal::make_str(slug));
    out.set("backend", JVal::make_str(backend));

    double cdef[2] = { 1024.0, 640.0 };
    double canvas_px[2];
    parse_double_arr(doc.get("canvasPx"), canvas_px, 2, cdef);
    canvas_px[0] = std::max(64.0, canvas_px[0]);
    canvas_px[1] = std::max(64.0, canvas_px[1]);
    out.set("canvas_px", make_double_arr(canvas_px, 2));

    /* 1. 3D Terminal Screen Quad */
    const JVal *qobj = doc.get("screenQuadLocal");
    double odef[3] = { 14.5, 0.0, 56.0 };
    double ndef[3] = { 1.0, 0.0, 0.18 };
    double q_org[3], q_nrm[3];
    parse_double_arr(qobj ? qobj->get("origin") : nullptr, q_org, 3, odef);
    parse_double_arr(qobj ? qobj->get("normal") : nullptr, q_nrm, 3, ndef);
    vec3_norm(q_nrm);
    double qw = std::max(2.0, qobj ? qobj->num_or("widthUnits", 36.0) : 36.0);
    double qh = std::max(2.0, qobj ? qobj->num_or("heightUnits", 22.5) : 22.5);

    double world_up[3] = { 0.0, 0.0, 1.0 };
    if (std::fabs(q_nrm[2]) > 0.96) { world_up[0] = 1.0; world_up[2] = 0.0; }
    double q_right[3], q_up[3];
    vec3_cross(world_up, q_nrm, q_right);
    vec3_norm(q_right);
    vec3_cross(q_nrm, q_right, q_up);
    vec3_norm(q_up);

    /* Corners: top-left, top-right, bottom-right, bottom-left */
    double corners[4][3];
    const double sx[4] = { -0.5 * qw,  0.5 * qw,  0.5 * qw, -0.5 * qw };
    const double sy[4] = {  0.5 * qh,  0.5 * qh, -0.5 * qh, -0.5 * qh };
    JVal jcorners = JVal::make_arr();
    for (int i = 0; i < 4; ++i) {
        for (int k = 0; k < 3; ++k) {
            corners[i][k] = q_org[k] + q_right[k] * sx[i] + q_up[k] * sy[i];
        }
        jcorners.push(make_double_arr(corners[i], 3));
    }

    JVal jquad = JVal::make_obj();
    jquad.set("center", make_double_arr(q_org, 3));
    jquad.set("normal", make_double_arr(q_nrm, 3));
    jquad.set("right", make_double_arr(q_right, 3));
    jquad.set("up", make_double_arr(q_up, 3));
    jquad.set("width_units", JVal::make_num(qw));
    jquad.set("height_units", JVal::make_num(qh));
    jquad.set("aspect_ratio", JVal::make_num(qw / qh));
    jquad.set("corners", std::move(jcorners));
    out.set("screen_quad", std::move(jquad));

    /* 2. gui_look_anchor Camera Frustum Wedge */
    const JVal *cobj = doc.get("cameraAnchor");
    double edef[3] = { 46.0, 0.0, 59.0 };
    double eye[3], look[3];
    parse_double_arr(cobj ? cobj->get("eyeOffset") : nullptr, eye, 3, edef);
    parse_double_arr(cobj ? cobj->get("lookAtOffset") : nullptr, look, 3, q_org);
    double fov_deg = std::clamp(cobj ? cobj->num_or("fov", 62.0) : 62.0, 20.0, 120.0);
    int64_t blend_ms = std::max<int64_t>(0, cobj ? cobj->int_or("blendInMs", 300) : 300);

    double fwd[3] = { look[0] - eye[0], look[1] - eye[1], look[2] - eye[2] };
    double look_dist = std::sqrt(fwd[0] * fwd[0] + fwd[1] * fwd[1] + fwd[2] * fwd[2]);
    vec3_norm(fwd);
    double c_up_ref[3] = { 0.0, 0.0, 1.0 };
    if (std::fabs(fwd[2]) > 0.96) { c_up_ref[0] = 1.0; c_up_ref[2] = 0.0; }
    double c_right[3], c_up[3];
    vec3_cross(fwd, c_up_ref, c_right);
    vec3_norm(c_right);
    vec3_cross(c_right, fwd, c_up);
    vec3_norm(c_up);

    double aspect = canvas_px[0] / canvas_px[1];
    double tan_half_v = std::tan((fov_deg * 0.5) * (kPi / 180.0));
    double near_d = 4.0;
    double far_d = std::max(look_dist + 12.0, 24.0);

    auto build_frustum_plane = [&](double dist) {
        double hh = dist * tan_half_v;
        double hw = hh * aspect;
        const double px[4] = { -hw,  hw,  hw, -hw };
        const double py[4] = {  hh,  hh, -hh, -hh };
        JVal pl = JVal::make_arr();
        for (int i = 0; i < 4; ++i) {
            double pt[3];
            for (int k = 0; k < 3; ++k) {
                pt[k] = eye[k] + fwd[k] * dist + c_right[k] * px[i] + c_up[k] * py[i];
            }
            pl.push(make_double_arr(pt, 3));
        }
        return pl;
    };

    JVal jfrust = JVal::make_obj();
    jfrust.set("anchor_tag", JVal::make_cstr("gui_look_anchor"));
    jfrust.set("eye_offset", make_double_arr(eye, 3));
    jfrust.set("look_target", make_double_arr(look, 3));
    jfrust.set("forward", make_double_arr(fwd, 3));
    jfrust.set("fov_deg", JVal::make_num(fov_deg));
    jfrust.set("aspect", JVal::make_num(aspect));
    jfrust.set("near_dist", JVal::make_num(near_d));
    jfrust.set("far_dist", JVal::make_num(far_d));
    jfrust.set("blend_in_ms", JVal::make_int(blend_ms));
    jfrust.set("near_quad", build_frustum_plane(near_d));
    jfrust.set("far_quad", build_frustum_plane(far_d));
    out.set("gui_look_frustum", std::move(jfrust));

    /* 3. Normalized Cursor Hit-Test Boxes (rect & circle) */
    JVal hit_boxes = JVal::make_arr();
    int out_of_bounds_count = 0;
    const JVal *pages = doc.get("pages");
    if (pages && pages->is_arr()) {
        for (const auto &pg : pages->arr) {
            std::string pid = pg.str_or("id", "main");
            const JVal *hs = pg.get("hotspots");
            if (!hs || !hs->is_arr()) continue;
            for (const auto &h : hs->arr) {
                std::string hid = h.str_or("id", "btn");
                std::string shape = to_lower_ascii(h.str_or("shape", "rect"));
                JVal hb = JVal::make_obj();
                hb.set("page_id", JVal::make_str(pid));
                hb.set("id", JVal::make_str(hid));
                hb.set("label", JVal::make_str(h.str_or("label", hid.c_str())));
                hb.set("server_rpc", JVal::make_str(h.str_or("serverRpc", hid.c_str())));
                hb.set("cost_amount", JVal::make_int(h.int_or("costAmount", 0)));

                if (shape == "circle") {
                    double c3def[3] = { 512.0, 320.0, 64.0 };
                    double c3[3];
                    parse_double_arr(h.get("circlePx"), c3, 3, c3def);
                    double ncx = c3[0] / canvas_px[0];
                    double ncy = c3[1] / canvas_px[1];
                    double nrx = std::max(1.0, c3[2]) / canvas_px[0];
                    double nry = std::max(1.0, c3[2]) / canvas_px[1];
                    bool in_b = (ncx - nrx >= 0.0 && ncx + nrx <= 1.0 &&
                                 ncy - nry >= 0.0 && ncy + nry <= 1.0);
                    if (!in_b) ++out_of_bounds_count;
                    hb.set("shape", JVal::make_cstr("circle"));
                    double norm_c[4] = { ncx, ncy, nrx, nry };
                    hb.set("norm_circle", make_double_arr(norm_c, 4));
                    double norm_bb[4] = { ncx - nrx, ncy - nry, nrx * 2.0, nry * 2.0 };
                    hb.set("norm_rect", make_double_arr(norm_bb, 4));
                    hb.set("in_canvas_bounds", JVal::make_bool(in_b));
                } else {
                    double r4def[4] = { 64.0, 64.0, 200.0, 80.0 };
                    double r4[4];
                    parse_double_arr(h.get("rectPx"), r4, 4, r4def);
                    double nx = r4[0] / canvas_px[0];
                    double ny = r4[1] / canvas_px[1];
                    double nw = std::max(1.0, r4[2]) / canvas_px[0];
                    double nh = std::max(1.0, r4[3]) / canvas_px[1];
                    bool in_b = (nx >= 0.0 && ny >= 0.0 && nx + nw <= 1.0001 && ny + nh <= 1.0001);
                    if (!in_b) ++out_of_bounds_count;
                    hb.set("shape", JVal::make_cstr("rect"));
                    double norm_r[4] = { nx, ny, nw, nh };
                    hb.set("norm_rect", make_double_arr(norm_r, 4));
                    hb.set("in_canvas_bounds", JVal::make_bool(in_b));
                }
                hit_boxes.push(std::move(hb));
            }
        }
    }
    out.set("hotspot_count", JVal::make_int(static_cast<int64_t>(hit_boxes.arr.size())));
    out.set("out_of_bounds_hotspots", JVal::make_int(out_of_bounds_count));
    out.set("hit_test_boxes", std::move(hit_boxes));

    /* 4. Bink2 (.bk2) Header Inspector */
    std::string bk2_rel = norm_rel_fwd(doc.str_or("videoBk2Path", ""));
    if (backend == "bink2_video" || !bk2_rel.empty()) {
        if (bk2_rel.empty()) bk2_rel = ".studio/sources/video/" + slug + ".bk2";
        std::vector<uint8_t> bk2_bytes;
        bool loaded = false;
        if (mod_dir_opt && mod_dir_opt[0]) {
            std::string bk2_abs = join_win_path(mod_dir_opt, bk2_rel);
            loaded = file_exists_abs(bk2_abs) && read_bytes_abs(bk2_abs, bk2_bytes);
        }
        if (!loaded) {
            /* Inspect default synthesized Bink2 header when preview runs prior to disk write */
            build_synthetic_bink2_header(1280u, 720u, 120u, 30u, 1u, bk2_bytes);
        }
        JVal b2 = inspect_bink2_bytes(bk2_bytes, bk2_rel);
        b2.set("from_disk", JVal::make_bool(loaded));
        if (!b2.bool_or("valid", false)) {
            df_diag_add(diags, 3, DF_SEV_ERROR, "DF_FRONTIER_BINK2_INVALID_HEADER", bk2_rel.c_str(), 0,
                        "Invalid Bink2 (.bk2) header magic or dimensions (expected KB2a..KB2z).");
        }
        out.set("bink2_info", std::move(b2));
    }

    return out;
}

JVal build_kiosk_bsw23_ui_json(const std::string &slug, const JVal &doc, const JVal &preview_dom)
{
    double cdef[2] = { 1024.0, 640.0 };
    double cpx[2];
    parse_double_arr(doc.get("canvasPx"), cpx, 2, cdef);
    double w_tw = std::max(1280.0, cpx[0] * 20.0);
    double h_tw = std::max(1280.0, cpx[1] * 20.0);

    JVal root = JVal::make_obj();
    root.set("schema", JVal::make_cstr("doomforge.swf_ui.v1"));
    root.set("version", JVal::make_int(23));
    root.set("frame_rate", JVal::make_num(60.0));
    double fsz[4] = { 0.0, 0.0, w_tw, h_tw };
    root.set("frame_size", make_double_arr(fsz, 4));

    JVal shapes = JVal::make_arr();
    JVal edit_texts = JVal::make_arr();
    JVal sprites = JVal::make_arr();
    JVal main_cmds = JVal::make_arr();
    int next_id = 1;
    int next_depth = 1;

    auto add_rect_shape = [&](double x0, double y0, double x1, double y1,
                              int r, int g, int b, int a) -> int {
        int id = next_id++;
        JVal sh = JVal::make_obj();
        sh.set("id", JVal::make_int(id));
        double bd[4] = { x0, y0, x1, y1 };
        sh.set("bounds", make_double_arr(bd, 4));
        JVal paths = JVal::make_arr();
        JVal p = JVal::make_obj();
        JVal col = JVal::make_arr();
        col.push(JVal::make_int(r)); col.push(JVal::make_int(g));
        col.push(JVal::make_int(b)); col.push(JVal::make_int(a));
        p.set("color", std::move(col));
        double q[4] = { x0, y0, x1, y1 };
        p.set("rect", make_double_arr(q, 4));
        paths.push(std::move(p));
        sh.set("paths", std::move(paths));
        shapes.push(std::move(sh));
        return id;
    };

    /* Backdrop panel */
    int bg_id = add_rect_shape(0.0, 0.0, w_tw, h_tw, 12, 22, 34, 235);
    {
        JVal pc = JVal::make_obj();
        pc.set("tag", JVal::make_int(26));
        pc.set("depth", JVal::make_int(next_depth++));
        pc.set("character_id", JVal::make_int(bg_id));
        main_cmds.push(std::move(pc));
    }

    const JVal *hbs = preview_dom.get("hit_test_boxes");
    if (hbs && hbs->is_arr()) {
        for (const auto &hb : hbs->arr) {
            double nr_def[4] = { 0.1, 0.2, 0.2, 0.15 };
            double nr[4];
            parse_double_arr(hb.get("norm_rect"), nr, 4, nr_def);
            double x0 = nr[0] * w_tw;
            double y0 = nr[1] * h_tw;
            double x1 = (nr[0] + nr[2]) * w_tw;
            double y1 = (nr[1] + nr[3]) * h_tw;

            int btn_sh = add_rect_shape(x0, y0, x1, y1, 24, 168, 214, 220);
            {
                JVal pc = JVal::make_obj();
                pc.set("tag", JVal::make_int(26));
                pc.set("depth", JVal::make_int(next_depth++));
                pc.set("character_id", JVal::make_int(btn_sh));
                main_cmds.push(std::move(pc));
            }

            int et_id = next_id++;
            JVal et = JVal::make_obj();
            et.set("id", JVal::make_int(et_id));
            et.set("font_id", JVal::make_int(2));
            et.set("font_height", JVal::make_int(380));
            double eb[4] = { x0, y0, x1, y1 };
            et.set("bounds", make_double_arr(eb, 4));
            et.set("variable", JVal::make_str("g_" + hb.str_or("id", "key")));
            et.set("initial_text", JVal::make_str(hb.str_or("label", "KEY")));
            et.set("align", JVal::make_cstr("center"));
            et.set("readonly", JVal::make_bool(true));
            JVal tc = JVal::make_arr();
            tc.push(JVal::make_int(240)); tc.push(JVal::make_int(250));
            tc.push(JVal::make_int(255)); tc.push(JVal::make_int(255));
            et.set("color", std::move(tc));
            edit_texts.push(std::move(et));

            {
                JVal pc = JVal::make_obj();
                pc.set("tag", JVal::make_int(26));
                pc.set("depth", JVal::make_int(next_depth++));
                pc.set("character_id", JVal::make_int(et_id));
                main_cmds.push(std::move(pc));
            }
        }
    }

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
        JVal st = JVal::make_obj();
        st.set("op", JVal::make_cstr("stop"));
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
        fl.set("label", JVal::make_cstr("kiosk_ready"));
        flbls.push(std::move(fl));
    }
    main_sp.set("frame_labels", std::move(flbls));
    main_sp.set("commands", std::move(main_cmds));
    root.set("main_sprite", std::move(main_sp));
    return root;
}

std::string build_kiosk_lua_script(const std::string &slug, const JVal &doc, const JVal &preview_dom)
{
    std::string subkind = to_lower_ascii(doc.str_or("subkind", doc.has("kitId") ? "prefab_kit" : "kiosk"));
    std::string backend = to_lower_ascii(doc.str_or("backend", "zero_flash_lua"));
    std::string title   = escape_decl_str(doc.str_or("title", slug.c_str()));

    std::string lua;
    lua.reserve(4600u);
    lua += "api = 1\n";
    lua += "-- Doomforge Phase 8 Studio 3 Diegetic Kiosk & Prefab-Kit Controller ('" + slug + "')\n";
    lua += "-- Co-op safe: client cursor/HUD hit-test sends typed 'sh_term_click' RPC; host validates proximity & cost.\n\n";
    lua += "-- @df:node kiosk_header\n";
    lua += "local KIOSK_ID = \"" + escape_decl_str(slug) + "\"\n";
    lua += "local KIOSK_TITLE = \"" + title + "\"\n";
    lua += "local KIOSK_BACKEND = \"" + escape_decl_str(backend) + "\"\n";
    lua += "local IS_PREFAB_KIT = " + std::string(subkind == "prefab_kit" ? "true" : "false") + "\n";
    lua += "local STATE_VAR = \"sh_terminal_" + escape_decl_str(slug) + "\"\n";
    lua += "local CREDITS_VAR = \"sh_credits_" + escape_decl_str(slug) + "\"\n";
    lua += "local CLICK_CHAN = \"sh_term_click\"\n\n";

    lua += "-- @df:node kiosk_hotspots\n";
    lua += "local HOTSPOTS = {\n";
    const JVal *hbs = preview_dom.get("hit_test_boxes");
    if (hbs && hbs->is_arr()) {
        for (const auto &hb : hbs->arr) {
            std::string shape = hb.str_or("shape", "rect");
            char row[512];
            if (shape == "circle") {
                double nc_def[4] = { 0.5, 0.5, 0.1, 0.1 };
                double nc[4];
                parse_double_arr(hb.get("norm_circle"), nc, 4, nc_def);
                std::snprintf(row, sizeof(row),
                              "    { id = \"%s\", shape = \"circle\", cx = %.4f, cy = %.4f, rx = %.4f, ry = %.4f, label = \"%s\", rpc = \"%s\", cost = %lld },\n",
                              escape_decl_str(hb.str_or("id", "orb")).c_str(),
                              nc[0], nc[1], nc[2], nc[3],
                              escape_decl_str(hb.str_or("label", "")).c_str(),
                              escape_decl_str(hb.str_or("server_rpc", "")).c_str(),
                              static_cast<long long>(hb.int_or("cost_amount", 0)));
            } else {
                double nr_def[4] = { 0.1, 0.2, 0.3, 0.15 };
                double nr[4];
                parse_double_arr(hb.get("norm_rect"), nr, 4, nr_def);
                std::snprintf(row, sizeof(row),
                              "    { id = \"%s\", shape = \"rect\", x = %.4f, y = %.4f, w = %.4f, h = %.4f, label = \"%s\", rpc = \"%s\", cost = %lld },\n",
                              escape_decl_str(hb.str_or("id", "btn")).c_str(),
                              nr[0], nr[1], nr[2], nr[3],
                              escape_decl_str(hb.str_or("label", "")).c_str(),
                              escape_decl_str(hb.str_or("server_rpc", "")).c_str(),
                              static_cast<long long>(hb.int_or("cost_amount", 0)));
            }
            lua += row;
        }
    }
    lua += "}\n\n";

    lua +=
        "local function hit_test_hotspot(h, cx, cy)\n"
        "    if h.shape == \"circle\" then\n"
        "        local dx = (cx - h.cx) / math.max(0.001, h.rx)\n"
        "        local dy = (cy - h.cy) / math.max(0.001, h.ry)\n"
        "        return (dx * dx + dy * dy) <= 1.0\n"
        "    end\n"
        "    return cx >= h.x and cx <= (h.x + h.w) and cy >= h.y and cy <= (h.y + h.h)\n"
        "end\n\n"
        "-- @df:node kiosk_host_authority\n"
        "local function host_handle_click(peer_slot, kiosk_id, hotspot_id)\n"
        "    if not (net and type(net.is_host) == \"function\" and net.is_host()) then\n"
        "        return false\n"
        "    end\n"
        "    if tostring(kiosk_id or \"\") ~= KIOSK_ID then return false end\n"
        "    local chosen = nil\n"
        "    for i = 1, #HOTSPOTS do\n"
        "        if HOTSPOTS[i].id == hotspot_id then chosen = HOTSPOTS[i]; break end\n"
        "    end\n"
        "    if not chosen and not IS_PREFAB_KIT then\n"
        "        net.set_var(STATE_VAR, \"CLICK:\" .. tostring(hotspot_id or \"use\"))\n"
        "        return true\n"
        "    end\n"
        "    local ply = (player and type(player.get) == \"function\") and player.get(tonumber(peer_slot) or 0) or nil\n"
        "    if ply and type(ply.alive) == \"function\" and not ply:alive() then\n"
        "        return false\n"
        "    end\n"
        "    local credits = tonumber(net.var(CREDITS_VAR)) or 1500\n"
        "    local cost = chosen and (tonumber(chosen.cost) or 0) or 0\n"
        "    if credits < cost then\n"
        "        net.set_var(STATE_VAR, \"DENIED_FUNDS\")\n"
        "        return false\n"
        "    end\n"
        "    net.set_var(CREDITS_VAR, credits - cost)\n"
        "    net.set_var(STATE_VAR, \"OK:\" .. tostring(chosen and chosen.rpc or hotspot_id))\n"
        "    return true\n"
        "end\n\n"
        "if net and type(net.on) == \"function\" then\n"
        "    net.on(CLICK_CHAN, function(from_peer, kiosk_id, hotspot_id)\n"
        "        if net.is_host() then\n"
        "            host_handle_click(from_peer, kiosk_id, hotspot_id)\n"
        "        end\n"
        "    end)\n"
        "end\n\n"
        "-- @df:node kiosk_client_cursor\n"
        "local g_cursor_active = false\n"
        "local function set_kiosk_focus(active)\n"
        "    g_cursor_active = (active == true)\n"
        "    if ui and type(ui.set_cursor) == \"function\" then\n"
        "        ui.set_cursor(g_cursor_active)\n"
        "    end\n"
        "end\n\n"
        "local function client_click_hotspot(hotspot_id)\n"
        "    if net and type(net.is_host) == \"function\" and net.is_host() then\n"
        "        host_handle_click(0, KIOSK_ID, hotspot_id)\n"
        "    elseif net and type(net.send_host) == \"function\" then\n"
        "        net.send_host(CLICK_CHAN, KIOSK_ID, tostring(hotspot_id or \"activate\"))\n"
        "    elseif net and type(net.send) == \"function\" then\n"
        "        net.send(\"host\", CLICK_CHAN, KIOSK_ID, tostring(hotspot_id or \"activate\"))\n"
        "    end\n"
        "end\n\n"
        "on.map_start(function()\n"
        "    if net and type(net.is_host) == \"function\" and net.is_host() then\n"
        "        net.set_var(CREDITS_VAR, 1500)\n"
        "        net.set_var(STATE_VAR, \"READY\")\n"
        "    end\n"
        "end)\n\n"
        "on.tick(function()\n"
        "    if not hud then return end\n"
        "    if g_cursor_active and ui and type(ui.set_cursor) == \"function\" then\n"
        "        ui.set_cursor(true)\n"
        "    end\n"
        "    local cx, cy, clicked = 0.5, 0.5, false\n"
        "    if ui and type(ui.cursor) == \"function\" then\n"
        "        local rx, ry, rc = ui.cursor()\n"
        "        if type(rx) == \"number\" and type(ry) == \"number\" then\n"
        "            cx, cy, clicked = rx, ry, (rc == true)\n"
        "        end\n"
        "    end\n"
        "    for i = 1, #HOTSPOTS do\n"
        "        local h = HOTSPOTS[i]\n"
        "        local hovered = hit_test_hotspot(h, cx, cy)\n"
        "        if type(hud.box) == \"function\" and h.shape == \"rect\" then\n"
        "            hud.box(h.x * 1280, h.y * 720, h.w * 1280, h.h * 720, 0.12, hovered and 0.85 or 0.55, 0.95, 0.85)\n"
        "        end\n"
        "        if hovered and clicked then\n"
        "            client_click_hotspot(h.id)\n"
        "        end\n"
        "    end\n"
        "end)\n\n"
        "on.map_end(function()\n"
        "    if g_cursor_active and ui and type(ui.set_cursor) == \"function\" then\n"
        "        ui.set_cursor(false)\n"
        "    end\n"
        "    g_cursor_active = false\n"
        "end)\n\n";

    if (subkind == "prefab_kit") {
        lua += "-- @df:node prefab_kit_wiring\n";
    }

    lua +=
        "return {\n"
        "    kiosk_id = KIOSK_ID,\n"
        "    title = KIOSK_TITLE,\n"
        "    backend = KIOSK_BACKEND,\n"
        "    set_focus = set_kiosk_focus,\n"
        "    click = client_click_hotspot,\n"
        "}\n";
    return lua;
}

std::string build_kiosk_entity_decl(const std::string &slug, const JVal &doc, bool is_bswf)
{
    std::string title = escape_decl_str(doc.str_or("title", slug.c_str()));
    const JVal *qobj = doc.get("screenQuadLocal");
    double ww = std::max(8.0, qobj ? qobj->num_or("widthUnits", 36.0) : 36.0);
    double wh = std::max(8.0, qobj ? qobj->num_or("heightUnits", 22.5) : 22.5);
    const JVal *cobj = doc.get("cameraAnchor");
    double fov = std::clamp(cobj ? cobj->num_or("fov", 62.0) : 62.0, 20.0, 120.0);

    char buf[2048];
    if (is_bswf) {
        /* Exact class = "idSnapGuiEntity" per R-011 Section 2.3.2 for editor SWF extraction RTTI check */
        std::snprintf(buf, sizeof(buf),
            "// Doomforge Studio 3 BSW v23 Diegetic Gui Terminal ('%s', fov=%.1f)\n"
            "{\n"
            "\tedit = {\n"
            "\t\tclass = \"idSnapGuiEntity\";\n"
            "\t\tspawnOrientation = {\n"
            "\t\t\tmat = {\n"
            "\t\t\t\tmat[0] = { x = 1.0000; y = 0.0000; z = 0.0000; }\n"
            "\t\t\t\tmat[1] = { x = 0.0000; y = 1.0000; z = 0.0000; }\n"
            "\t\t\t\tmat[2] = { x = 0.0000; y = 0.0000; z = 1.0000; }\n"
            "\t\t\t}\n"
            "\t\t}\n"
            "\t\trenderModelInfo = {\n"
            "\t\t\tsize = { x = 32.0000; y = %.4f; z = 72.0000; }\n"
            "\t\t\tmin = { x = -16.0000; y = %.4f; z = 0.0000; }\n"
            "\t\t\tmax = { x = 16.0000; y = %.4f; z = 72.0000; }\n"
            "\t\t}\n"
            "\t\tguiComponent = {\n"
            "\t\t\tgui = \"movies/guis/%s.swf\";\n"
            "\t\t\tinteractive = true;\n"
            "\t\t\tworldWidth = %.4f;\n"
            "\t\t\tworldHeight = %.4f;\n"
            "\t\t}\n"
            "\t}\n"
            "}\n",
            title.c_str(), fov,
            ww + 8.0, -0.5 * (ww + 8.0), 0.5 * (ww + 8.0),
            slug.c_str(), ww, wh);
    } else {
        /* Zero-Flash Pure-Lua Cursor Kiosk, Bink2 Monitor, or Prefab-Kit Anchor:
         * idProp_Coop with explicit non-zero renderModelInfo bounds so tag-only/minigame
         * tiles remain selectable and visible in the 3D SnapMap editor! */
        std::snprintf(buf, sizeof(buf),
            "// Doomforge Studio 3 Diegetic Terminal / Kit Prop ('%s', gui_look_anchor fov=%.1f)\n"
            "{\n"
            "\tedit = {\n"
            "\t\tclass = \"idProp_Coop\";\n"
            "\t\trenderModelInfo = {\n"
            "\t\t\tsize = { x = 36.0000; y = %.4f; z = 76.0000; }\n"
            "\t\t\tmin = { x = -18.0000; y = %.4f; z = 0.0000; }\n"
            "\t\t\tmax = { x = 18.0000; y = %.4f; z = 76.0000; }\n"
            "\t\t}\n"
            "\t\tclipModelInfo = {\n"
            "\t\t\ttype = \"CLIPMODEL_BOX\";\n"
            "\t\t\tsize = { x = 36.0000; y = %.4f; z = 76.0000; }\n"
            "\t\t}\n"
            "\t}\n"
            "}\n",
            title.c_str(), fov,
            ww + 12.0, -0.5 * (ww + 12.0), 0.5 * (ww + 12.0),
            ww + 12.0);
    }
    return std::string(buf);
}

} /* namespace */

int kiosk_init_doc(df_core_ctx_t *core_opt, const char *mod_dir, const char *subkind,
                   const std::string &slug, const char *template_id,
                   char *out_sidecar_rel, size_t out_cap, df_diag_list_t *diags)
{
    (void)core_opt;
    std::string salt;
    if (!ensure_mod_workspace(mod_dir, salt, diags)) return 0;

    std::string tpl = (template_id && template_id[0]) ? template_id : "";
    std::string sk  = (subkind && subkind[0]) ? subkind : "";
    bool is_kit = is_prefab_kit_template(sk, tpl);

    JVal doc;
    build_kiosk_template_doc(slug, sk, tpl, doc);

    std::string ext = is_kit ? ".prefab_kit.json" : ".kiosk.json";
    std::string rel = ".studio/frontier/kiosk/" + slug + ext;
    if (!write_text_tx(mod_dir, rel, json_stringify(doc, true), "frontier.kiosk.init", diags)) {
        return 0;
    }

    /* When initializing a Bink2 monitor template, also scaffold a deterministic valid KB2j header
     * in .studio/sources/video/<slug>.bk2 so preview & compile inspect a real on-disk .bk2 stream. */
    if (!is_kit && to_lower_ascii(doc.str_or("backend", "")) == "bink2_video") {
        std::string bk2_rel = norm_rel_fwd(doc.str_or("videoBk2Path", (".studio/sources/video/" + slug + ".bk2").c_str()));
        std::string bk2_abs = join_win_path(mod_dir, bk2_rel);
        if (!file_exists_abs(bk2_abs)) {
            std::vector<uint8_t> bk2;
            build_synthetic_bink2_header(1280u, 720u, 120u, 30u, 1u, bk2);
            if (!write_bytes_tx(mod_dir, bk2_rel, bk2.data(), bk2.size(), "frontier.kiosk.init_bk2", diags)) {
                return 0;
            }
        }
    }

    if (out_sidecar_rel && out_cap > 0) {
        strncpy_s(out_sidecar_rel, out_cap, rel.c_str(), _TRUNCATE);
    }
    return 1;
}

char *kiosk_preview_json(df_core_ctx_t *core_opt, const char *mod_dir_opt,
                         const char *doc_json_text, df_diag_list_t *diags)
{
    (void)core_opt;
    JVal doc;
    if (!doc_json_text || !doc_json_text[0] || !json_parse(doc_json_text, doc) || !doc.is_obj()) {
        build_kiosk_template_doc("preview_kiosk", "kiosk", "armory_upgrade_kiosk", doc);
    }
    JVal prev = evaluate_kiosk_preview_dom(mod_dir_opt, doc, diags);
    return dup_cstr(json_stringify(prev, false));
}

int kiosk_compile_doc(df_core_ctx_t *core_opt, const char *mod_dir,
                      const std::string &sidecar_rel, const std::string &doc_txt,
                      df_frontier_report_t *out_rep, df_diag_list_t *diags)
{
    const double t0 = now_ms();
    std::string salt;
    if (!ensure_mod_workspace(mod_dir, salt, diags)) return 0;

    JVal doc;
    if (!json_parse(doc_txt.c_str(), doc) || !doc.is_obj()) {
        df_diag_add(diags, 0, DF_SEV_ERROR, "DF_FRONTIER_KIOSK_PARSE_FAILED", sidecar_rel.c_str(), 0,
                    "Could not parse Studio 3 kiosk/prefab_kit JSON sidecar.");
        return 0;
    }

    bool is_kit = is_prefab_kit_template(doc.str_or("subkind", ""), doc.str_or("template", "")) ||
                  doc.has("kitId") || sidecar_rel.find(".prefab_kit.json") != std::string::npos;

    std::string raw_id = is_kit ? doc.str_or("kitId", doc.str_or("slug", "kit").c_str())
                                : doc.str_or("kioskId", doc.str_or("slug", "kiosk").c_str());
    std::string slug = sanitize_slug(raw_id, is_kit ? "kit" : "kiosk");

    if (is_kit && !doc.has("entities")) {
        JVal seeded;
        build_kiosk_template_doc(slug, "prefab_kit", doc.str_or("template", "mystery_weapon_crate_kit"), seeded);
        for (const auto &kv : doc.obj) seeded.set(kv.first, kv.second);
        doc = std::move(seeded);
    } else if (!is_kit && !doc.has("pages")) {
        JVal seeded;
        build_kiosk_template_doc(slug, "kiosk", doc.str_or("template", "armory_upgrade_kiosk"), seeded);
        for (const auto &kv : doc.obj) seeded.set(kv.first, kv.second);
        doc = std::move(seeded);
    }

    JVal preview = evaluate_kiosk_preview_dom(mod_dir, doc, diags);
    int files_written = 0;

    std::string ent_rel = "entities/" + slug + ".decl";
    std::string lua_rel = "scripts/" + slug + "_kiosk.lua";
    std::string artifact_rel;

    if (!is_kit) {
        std::string backend = to_lower_ascii(doc.str_or("backend", "zero_flash_lua"));
        bool is_bswf = (backend == "bswf_v23");
        bool is_bink2 = (backend == "bink2_video");

        /* 1. Co-op safe Lua terminal controller + .sourcemap.json */
        std::string lua_txt = build_kiosk_lua_script(slug, doc, preview);
        if (!write_lua_with_sourcemap(mod_dir, sidecar_rel, lua_rel, lua_txt,
                                      "frontier.kiosk.lua", files_written, diags)) {
            return 0;
        }

        /* 2a. BSW v23 (.bswf + .bimage) via df_cook_swf when BSW mode is chosen */
        if (is_bswf) {
            std::string ui_rel   = ".studio/frontier/kiosk/" + slug + ".ui.json";
            std::string bswf_rel = "movies/guis/" + slug + ".bswf";
            std::string bim_rel  = "movies/guis/" + slug + ".bimage";

            JVal ui_dom = build_kiosk_bsw23_ui_json(slug, doc, preview);
            if (!write_text_tx(mod_dir, ui_rel, json_stringify(ui_dom, true), "frontier.kiosk.ui_json", diags)) {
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
            if (!df_cook_swf(&sreq, diags)) return 0;

            std::vector<uint8_t> cooked_bswf, cooked_bim;
            if (!read_bytes_abs(bswf_abs, cooked_bswf) || !read_bytes_abs(bim_abs, cooked_bim)) {
                df_diag_add(diags, 3, DF_SEV_ERROR, "DF_FRONTIER_KIOSK_SWF_READ", bswf_rel.c_str(), 0,
                            "Failed reading cooked BSW v23 binaries.");
                return 0;
            }
            if (had_bswf) write_bytes_abs(bswf_abs, prior_bswf.data(), prior_bswf.size());
            else DeleteFileA(bswf_abs.c_str());
            if (had_bim) write_bytes_abs(bim_abs, prior_bim.data(), prior_bim.size());
            else DeleteFileA(bim_abs.c_str());

            if (!write_bytes_tx(mod_dir, bswf_rel, cooked_bswf.data(), cooked_bswf.size(),
                                "frontier.kiosk.bswf", diags)) return 0;
            if (!write_bytes_tx(mod_dir, bim_rel, cooked_bim.data(), cooked_bim.size(),
                                "frontier.kiosk.bimage", diags)) return 0;
            files_written += 2;
            artifact_rel = bswf_rel;
        }

        /* 2b. Bink2 (.bk2) header validation & videoMap material emission */
        if (is_bink2) {
            std::string bk2_rel = norm_rel_fwd(doc.str_or("videoBk2Path", (".studio/sources/video/" + slug + ".bk2").c_str()));
            if (bk2_rel.empty()) bk2_rel = ".studio/sources/video/" + slug + ".bk2";
            std::string bk2_abs = join_win_path(mod_dir, bk2_rel);
            if (!file_exists_abs(bk2_abs)) {
                std::vector<uint8_t> bk2;
                build_synthetic_bink2_header(1280u, 720u, 120u, 30u, 1u, bk2);
                if (!write_bytes_tx(mod_dir, bk2_rel, bk2.data(), bk2.size(), "frontier.kiosk.bk2", diags)) {
                    return 0;
                }
                ++files_written;
            }
            std::vector<uint8_t> bk2_bytes;
            if (!read_bytes_abs(bk2_abs, bk2_bytes)) return 0;
            JVal b2 = inspect_bink2_bytes(bk2_bytes, bk2_rel);
            if (!b2.bool_or("valid", false)) {
                df_diag_add(diags, 3, DF_SEV_ERROR, "DF_FRONTIER_BINK2_INVALID", bk2_rel.c_str(), 0,
                            "Bink2 (.bk2) file failed KB2 header inspection.");
                return 0;
            }

            std::string mat_rel = "materials/" + slug + "_video.decl";
            char mat_buf[1024];
            std::snprintf(mat_buf, sizeof(mat_buf),
                "// Doomforge Studio 3 Bink2 videoMap monitor material ('%s', %lldx%lld @ %.2f fps)\n"
                "{\n"
                "\tedit = {\n"
                "\t\tParms = {\n"
                "\t\t\t// videoMap loop \"%s\"\n"
                "\t\t\tvideoMap = loop;\n"
                "\t\t\tdiffusemap = \"_white\";\n"
                "\t\t}\n"
                "\t}\n"
                "}\n",
                slug.c_str(),
                static_cast<long long>(b2.int_or("width", 1280)),
                static_cast<long long>(b2.int_or("height", 720)),
                b2.num_or("fps", 30.0),
                escape_decl_str(bk2_rel).c_str());

            if (!write_cooked_decl_merged(mod_dir, mat_rel, mat_buf, "frontier.kiosk.video_mat", nullptr, diags)) {
                return 0;
            }
            ++files_written;
            artifact_rel = mat_rel;
        }

        /* 3. Primary placeable terminal entityDef (3-way CST merged LAST for Ctrl+Z!) */
        std::string ent_txt = build_kiosk_entity_decl(slug, doc, is_bswf);
        if (!write_cooked_decl_merged(mod_dir, ent_rel, ent_txt, "frontier.kiosk.entity", nullptr, diags)) {
            return 0;
        }
        ++files_written;

        if (out_rep) {
            std::memset(out_rep, 0, sizeof(*out_rep));
            out_rep->ok = 1;
            strncpy_s(out_rep->studio, sizeof(out_rep->studio), "kiosk", _TRUNCATE);
            strncpy_s(out_rep->subkind, sizeof(out_rep->subkind), "kiosk", _TRUNCATE);
            strncpy_s(out_rep->slug, sizeof(out_rep->slug), slug.c_str(), _TRUNCATE);
            strncpy_s(out_rep->sidecar_path, sizeof(out_rep->sidecar_path), sidecar_rel.c_str(), _TRUNCATE);
            strncpy_s(out_rep->primary_decl_path, sizeof(out_rep->primary_decl_path), ent_rel.c_str(), _TRUNCATE);
            strncpy_s(out_rep->script_path, sizeof(out_rep->script_path), lua_rel.c_str(), _TRUNCATE);
            strncpy_s(out_rep->artifact_path, sizeof(out_rep->artifact_path), artifact_rel.c_str(), _TRUNCATE);
            out_rep->files_written = files_written;
            out_rep->elapsed_ms = now_ms() - t0;
        }
        return 1;
    }

    /* ---------------------------------------------------------------------
     * Subkind "prefab_kit": Cryptographically Pinned .sh_prefab.zip Packager
     * --------------------------------------------------------------------- */
    std::string lua_txt = build_kiosk_lua_script(slug, doc, preview);
    if (!write_lua_with_sourcemap(mod_dir, sidecar_rel, lua_rel, lua_txt,
                                  "frontier.prefab_kit.lua", files_written, diags)) {
        return 0;
    }

    std::string ent_txt = build_kiosk_entity_decl(slug, doc, false);
    if (!write_cooked_decl_merged(mod_dir, ent_rel, ent_txt, "frontier.prefab_kit.entity", nullptr, diags)) {
        return 0;
    }
    ++files_written;

    /* Gather requiredRoots (ensuring entities/<slug>.decl and scripts/<slug>_kiosk.lua are included) */
    std::vector<std::string> root_strs;
    auto add_unique_root = [&](const std::string &r) {
        std::string nr = norm_rel_fwd(r);
        if (nr.empty()) return;
        if (!file_exists_abs(join_win_path(mod_dir, nr))) return;
        if (std::find(root_strs.begin(), root_strs.end(), nr) == root_strs.end()) {
            root_strs.push_back(nr);
        }
    };
    add_unique_root(ent_rel);
    add_unique_root(lua_rel);
    const JVal *req_roots = doc.get("requiredRoots");
    if (req_roots && req_roots->is_arr()) {
        for (const auto &rt : req_roots->arr) {
            if (rt.is_str()) add_unique_root(rt.str);
        }
    }

    std::vector<const char *> root_ptrs;
    for (const auto &s : root_strs) root_ptrs.push_back(s.c_str());

    df_core_ctx_t local_core{};
    df_core_ctx_t *eff_core = core_opt;
    if (!eff_core) {
        df_core_init(&local_core, nullptr, nullptr, nullptr);
        eff_core = &local_core;
    }

    std::string units_out_abs = join_win_path(mod_dir, ".studio/exports/prefabs/units_" + slug);
    CreateDirectoryA(units_out_abs.c_str(), nullptr);

    df_unit_slice_list_t slices{};
    df_diag_list_t slice_diags{};
    df_diag_list_init(&slice_diags);
    int slice_ok = df_core_slice_units(eff_core, mod_dir,
                                       root_ptrs.data(), root_ptrs.size(),
                                       units_out_abs.c_str(), &slices, &slice_diags);
    df_diag_list_free(&slice_diags);
    if (!core_opt) df_core_shutdown(&local_core);

    std::vector<ZipEntry> zip_entries;
    JVal unit_digests = JVal::make_arr();

    if (slice_ok && slices.count > 0) {
        for (size_t i = 0; i < slices.count; ++i) {
            const df_unit_slice_t &us = slices.items[i];
            std::string mjson = us.manifest_json ? us.manifest_json : "{}";
            std::string msha = sha256_hex_bytes(mjson.data(), mjson.size());
            std::string uhash = us.hash[0] ? std::string(us.hash) : msha;

            JVal ud = JVal::make_obj();
            ud.set("root", JVal::make_cstr(us.root));
            ud.set("unit_hash_sha256", JVal::make_str(uhash));
            ud.set("manifest_sha256", JVal::make_str(msha));
            ud.set("file_count", JVal::make_int(static_cast<int64_t>(us.file_count)));
            ud.set("byte_size", JVal::make_int(static_cast<int64_t>(us.byte_size)));
            unit_digests.push(std::move(ud));

            ZipEntry ze;
            ze.rel_path = "units/unit_" + std::to_string(i) + ".manifest.json";
            ze.data.assign(reinterpret_cast<const uint8_t *>(mjson.data()),
                           reinterpret_cast<const uint8_t *>(mjson.data()) + mjson.size());
            zip_entries.push_back(std::move(ze));
        }
    } else {
        /* Fallback deterministic file-level SHA-256 slice pinning if unit slicer returned 0 items */
        for (size_t i = 0; i < root_strs.size(); ++i) {
            std::vector<uint8_t> fb;
            read_bytes_abs(join_win_path(mod_dir, root_strs[i]), fb);
            std::string fsha = sha256_hex_bytes(fb.data(), fb.size());
            JVal ud = JVal::make_obj();
            ud.set("root", JVal::make_str(root_strs[i]));
            ud.set("unit_hash_sha256", JVal::make_str(fsha));
            ud.set("manifest_sha256", JVal::make_str(fsha));
            ud.set("file_count", JVal::make_int(1));
            ud.set("byte_size", JVal::make_int(static_cast<int64_t>(fb.size())));
            unit_digests.push(std::move(ud));
        }
    }
    df_unit_slice_list_free(&slices);

    /* Embed root source files into payload/ inside the .sh_prefab.zip bundle */
    for (const auto &r : root_strs) {
        std::vector<uint8_t> fb;
        if (read_bytes_abs(join_win_path(mod_dir, r), fb)) {
            ZipEntry ze;
            ze.rel_path = "payload/" + r;
            ze.data = std::move(fb);
            zip_entries.push_back(std::move(ze));
        }
    }

    /* Construct cryptographically pinned prefab.json manifest */
    JVal prefab_manifest = JVal::make_obj();
    prefab_manifest.set("schema_version", JVal::make_int(1));
    prefab_manifest.set("format", JVal::make_cstr("snapmap_plus.sh_prefab"));
    prefab_manifest.set("mod_id", JVal::make_str(salt));
    prefab_manifest.set("kit_id", JVal::make_str(slug));
    prefab_manifest.set("title", JVal::make_str(doc.str_or("title", slug.c_str())));
    prefab_manifest.set("category", JVal::make_str(doc.str_or("category", "Economy")));
    prefab_manifest.set("entities", doc.has("entities") ? *doc.get("entities") : JVal::make_arr());
    prefab_manifest.set("wiring", doc.has("wiring") ? *doc.get("wiring") : JVal::make_arr());
    prefab_manifest.set("exposed_props", doc.has("exposedProps") ? *doc.get("exposedProps") : JVal::make_arr());
    prefab_manifest.set("unit_slices", std::move(unit_digests));

    std::string prefab_json_txt = json_stringify(prefab_manifest, true);
    {
        ZipEntry pze;
        pze.rel_path = "prefab.json";
        pze.data.assign(reinterpret_cast<const uint8_t *>(prefab_json_txt.data()),
                        reinterpret_cast<const uint8_t *>(prefab_json_txt.data()) + prefab_json_txt.size());
        zip_entries.insert(zip_entries.begin(), std::move(pze));
    }

    std::vector<uint8_t> zip_bytes;
    build_store_zip_bytes(zip_entries, zip_bytes);

    std::string zip_rel = ".studio/exports/prefabs/" + slug + ".sh_prefab.zip";
    if (!write_bytes_tx(mod_dir, zip_rel, zip_bytes.data(), zip_bytes.size(),
                        "frontier.prefab_kit.zip", diags)) {
        return 0;
    }
    ++files_written;

    if (out_rep) {
        std::memset(out_rep, 0, sizeof(*out_rep));
        out_rep->ok = 1;
        strncpy_s(out_rep->studio, sizeof(out_rep->studio), "kiosk", _TRUNCATE);
        strncpy_s(out_rep->subkind, sizeof(out_rep->subkind), "prefab_kit", _TRUNCATE);
        strncpy_s(out_rep->slug, sizeof(out_rep->slug), slug.c_str(), _TRUNCATE);
        strncpy_s(out_rep->sidecar_path, sizeof(out_rep->sidecar_path), sidecar_rel.c_str(), _TRUNCATE);
        strncpy_s(out_rep->primary_decl_path, sizeof(out_rep->primary_decl_path), ent_rel.c_str(), _TRUNCATE);
        strncpy_s(out_rep->script_path, sizeof(out_rep->script_path), lua_rel.c_str(), _TRUNCATE);
        strncpy_s(out_rep->artifact_path, sizeof(out_rep->artifact_path), zip_rel.c_str(), _TRUNCATE);
        out_rep->files_written = files_written;
        out_rep->elapsed_ms = now_ms() - t0;
    }
    return 1;
}

} /* namespace df_fr_b */

/* =========================================================================
 * Group B Exported C Entry Points (kiosk | narrative | atmosphere)
 * ========================================================================= */

extern "C" int df_frontier_group_b_init(df_core_ctx_t *core_opt, const char *mod_dir, const char *studio,
                                        const char *subkind, const char *slug, const char *template_id,
                                        char *out_sidecar_rel, size_t out_cap, df_diag_list_t *diags)
{
    if (out_sidecar_rel && out_cap > 0) out_sidecar_rel[0] = '\0';
    if (!studio || !studio[0]) return 0;

    std::string clean_slug = df_fr_b::sanitize_slug(slug ? slug : "", "frontier_item");
    if (_stricmp(studio, "kiosk") == 0) {
        return df_fr_b::kiosk_init_doc(core_opt, mod_dir, subkind, clean_slug, template_id,
                                       out_sidecar_rel, out_cap, diags);
    }
    if (_stricmp(studio, "narrative") == 0) {
        return df_fr_b::narrative_init_doc(core_opt, mod_dir, subkind, clean_slug, template_id,
                                           out_sidecar_rel, out_cap, diags);
    }
    if (_stricmp(studio, "atmosphere") == 0) {
        return df_fr_b::atmosphere_init_doc(core_opt, mod_dir, subkind, clean_slug, template_id,
                                            out_sidecar_rel, out_cap, diags);
    }

    df_diag_add(diags, 0, DF_SEV_ERROR, "DF_FRONTIER_GROUP_B_UNKNOWN", studio, 0,
                "Expected kiosk, narrative, or atmosphere for Group B init.");
    return 0;
}

extern "C" char *df_frontier_group_b_preview(df_core_ctx_t *core_opt, const char *mod_dir_opt,
                                             const char *studio, const char *doc_json_text, df_diag_list_t *diags)
{
    if (studio && _stricmp(studio, "kiosk") == 0) {
        return df_fr_b::kiosk_preview_json(core_opt, mod_dir_opt, doc_json_text, diags);
    }
    if (studio && _stricmp(studio, "narrative") == 0) {
        return df_fr_b::narrative_preview_json(core_opt, mod_dir_opt, doc_json_text, diags);
    }
    if (studio && _stricmp(studio, "atmosphere") == 0) {
        return df_fr_b::atmosphere_preview_json(core_opt, mod_dir_opt, doc_json_text, diags);
    }
    df_diag_add(diags, 0, DF_SEV_ERROR, "DF_FRONTIER_GROUP_B_UNKNOWN", studio ? studio : "", 0,
                "Expected kiosk, narrative, or atmosphere for Group B preview.");
    return df_fr_b::dup_cstr("{\"ok\":false,\"error\":\"Unknown Group B studio.\"}");
}

extern "C" int df_frontier_group_b_compile(df_core_ctx_t *core_opt, const char *mod_dir, const char *studio,
                                           const char *sidecar_rel_path, df_frontier_report_t *out_rep,
                                           df_diag_list_t *diags)
{
    if (!mod_dir || !mod_dir[0] || !sidecar_rel_path || !sidecar_rel_path[0]) {
        df_diag_add(diags, 0, DF_SEV_ERROR, "DF_FRONTIER_BAD_ARGS", "", 0,
                    "Group B compile requires mod_dir and sidecar_rel_path.");
        return 0;
    }
    std::string rel = df_fr_b::norm_rel_fwd(sidecar_rel_path);
    std::string abs = df_fr_b::join_win_path(mod_dir, rel);
    std::string txt;
    if (!df_fr_b::read_text_abs(abs, txt)) {
        df_diag_add(diags, 0, DF_SEV_ERROR, "DF_FRONTIER_SIDECAR_NOT_FOUND", rel.c_str(), 0,
                    "Could not read Frontier Group B sidecar JSON from disk.");
        return 0;
    }

    if (studio && _stricmp(studio, "kiosk") == 0) {
        return df_fr_b::kiosk_compile_doc(core_opt, mod_dir, rel, txt, out_rep, diags);
    }
    if (studio && _stricmp(studio, "narrative") == 0) {
        return df_fr_b::narrative_compile_doc(core_opt, mod_dir, rel, txt, out_rep, diags);
    }
    if (studio && _stricmp(studio, "atmosphere") == 0) {
        return df_fr_b::atmosphere_compile_doc(core_opt, mod_dir, rel, txt, out_rep, diags);
    }

    df_diag_add(diags, 0, DF_SEV_ERROR, "DF_FRONTIER_GROUP_B_UNKNOWN", studio ? studio : "", 0,
                "Expected kiosk, narrative, or atmosphere for Group B compile.");
    return 0;
}
