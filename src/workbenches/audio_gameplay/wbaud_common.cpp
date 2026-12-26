/* wbaud_common.cpp -- RFC 8259 JSON parser/writer, Base64, SHA-256, Win32 path
 * helpers, Rule-46 salt management, and transactional 3-way CST commit helpers.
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

/* -------------------------------------------------------------------------
 * JVal accessors & RFC 8259 JSON Parser
 * ------------------------------------------------------------------------- */

const JVal *JVal::find(const char *key) const
{
    if (type != JType::Object || !key) return nullptr;
    for (const auto &kv : obj) {
        if (kv.first == key) return &kv.second;
    }
    return nullptr;
}

std::string JVal::str(const char *key, const char *def_val) const
{
    const JVal *v = find(key);
    if (!v) return def_val ? def_val : "";
    if (v->type == JType::String) return v->sval;
    return def_val ? def_val : "";
}

double JVal::num(const char *key, double def_val) const
{
    const JVal *v = find(key);
    if (!v) return def_val;
    if (v->type == JType::Number) return v->nval;
    if (v->type == JType::String && !v->sval.empty()) {
        char *endp = nullptr;
        double d = std::strtod(v->sval.c_str(), &endp);
        if (endp && endp != v->sval.c_str()) return d;
    }
    return def_val;
}

int JVal::integer(const char *key, int def_val) const
{
    return (int)std::llround(num(key, (double)def_val));
}

bool JVal::boolean(const char *key, bool def_val) const
{
    const JVal *v = find(key);
    if (!v) return def_val;
    if (v->type == JType::Bool) return v->bval;
    if (v->type == JType::Number) return v->nval != 0.0;
    if (v->type == JType::String) {
        if (iequals_ascii(v->sval.c_str(), "true") || v->sval == "1") return true;
        if (iequals_ascii(v->sval.c_str(), "false") || v->sval == "0") return false;
    }
    return def_val;
}

namespace {

struct JParser {
    const char *s = nullptr;
    size_t len = 0;
    size_t pos = 0;
    std::string err;

    void skip_ws()
    {
        while (pos < len) {
            unsigned char c = (unsigned char)s[pos];
            if (c == ' ' || c == '\t' || c == '\r' || c == '\n') {
                pos++;
                continue;
            }
            if (c == '/' && pos + 1 < len && s[pos + 1] == '/') {
                pos += 2;
                while (pos < len && s[pos] != '\n') pos++;
                continue;
            }
            break;
        }
    }

    bool parse_string(std::string &out)
    {
        out.clear();
        if (pos >= len || s[pos] != '"') {
            err = "expected '\"'";
            return false;
        }
        pos++;
        while (pos < len) {
            char c = s[pos++];
            if (c == '"') return true;
            if (c == '\\') {
                if (pos >= len) { err = "unterminated escape"; return false; }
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
                    if (pos + 4 > len) { err = "short \\uXXXX"; return false; }
                    unsigned code = 0;
                    for (int k = 0; k < 4; ++k) {
                        char hc = s[pos++];
                        unsigned hv = (hc >= '0' && hc <= '9') ? (unsigned)(hc - '0')
                                    : (hc >= 'a' && hc <= 'f') ? (unsigned)(hc - 'a' + 10)
                                    : (hc >= 'A' && hc <= 'F') ? (unsigned)(hc - 'A' + 10) : 99u;
                        if (hv > 15u) { err = "bad hex in \\uXXXX"; return false; }
                        code = (code << 4) | hv;
                    }
                    if (code < 0x80u) {
                        out.push_back((char)code);
                    } else if (code < 0x800u) {
                        out.push_back((char)(0xC0u | (code >> 6)));
                        out.push_back((char)(0x80u | (code & 0x3Fu)));
                    } else {
                        out.push_back((char)(0xE0u | (code >> 12)));
                        out.push_back((char)(0x80u | ((code >> 6) & 0x3Fu)));
                        out.push_back((char)(0x80u | (code & 0x3Fu)));
                    }
                    break;
                }
                default: out.push_back(e); break;
                }
            } else {
                out.push_back(c);
            }
        }
        err = "unterminated JSON string";
        return false;
    }

    bool parse_value(JVal &out, int depth)
    {
        if (depth > 96) { err = "JSON nesting too deep"; return false; }
        skip_ws();
        if (pos >= len) { err = "unexpected end of JSON"; return false; }
        char c = s[pos];
        if (c == '"') {
            out = JVal{};
            out.type = JType::String;
            return parse_string(out.sval);
        }
        if (c == '{') {
            out = JVal{};
            out.type = JType::Object;
            pos++;
            skip_ws();
            if (pos < len && s[pos] == '}') { pos++; return true; }
            for (;;) {
                skip_ws();
                std::string k;
                if (!parse_string(k)) return false;
                skip_ws();
                if (pos >= len || s[pos] != ':') { err = "expected ':' in object"; return false; }
                pos++;
                JVal v;
                if (!parse_value(v, depth + 1)) return false;
                out.obj.emplace_back(std::move(k), std::move(v));
                skip_ws();
                if (pos < len && s[pos] == '}') { pos++; return true; }
                if (pos >= len || s[pos] != ',') { err = "expected ',' or '}' in object"; return false; }
                pos++;
            }
        }
        if (c == '[') {
            out = JVal{};
            out.type = JType::Array;
            pos++;
            skip_ws();
            if (pos < len && s[pos] == ']') { pos++; return true; }
            for (;;) {
                JVal elem;
                if (!parse_value(elem, depth + 1)) return false;
                out.arr.push_back(std::move(elem));
                skip_ws();
                if (pos < len && s[pos] == ']') { pos++; return true; }
                if (pos >= len || s[pos] != ',') { err = "expected ',' or ']' in array"; return false; }
                pos++;
            }
        }
        if (len - pos >= 4 && std::memcmp(s + pos, "true", 4) == 0) {
            out = JVal{};
            out.type = JType::Bool;
            out.bval = true;
            pos += 4;
            return true;
        }
        if (len - pos >= 5 && std::memcmp(s + pos, "false", 5) == 0) {
            out = JVal{};
            out.type = JType::Bool;
            out.bval = false;
            pos += 5;
            return true;
        }
        if (len - pos >= 4 && std::memcmp(s + pos, "null", 4) == 0) {
            out = JVal{};
            out.type = JType::Null;
            pos += 4;
            return true;
        }
        if (c == '-' || (c >= '0' && c <= '9')) {
            char *endp = nullptr;
            double d = std::strtod(s + pos, &endp);
            if (!endp || endp == s + pos) { err = "malformed JSON number"; return false; }
            out = JVal{};
            out.type = JType::Number;
            out.nval = std::isfinite(d) ? d : 0.0;
            pos = (size_t)(endp - s);
            return true;
        }
        err = "unexpected token in JSON";
        return false;
    }
};

} /* namespace */

bool json_parse(const char *text, JVal &out_val, std::string *out_err)
{
    out_val = JVal{};
    if (!text || !text[0]) {
        out_val.type = JType::Object;
        return true;
    }
    JParser p;
    p.s = text;
    p.len = std::strlen(text);
    if (p.len >= 3 &&
        (unsigned char)p.s[0] == 0xEF &&
        (unsigned char)p.s[1] == 0xBB &&
        (unsigned char)p.s[2] == 0xBF) {
        p.pos = 3;
    }
    if (!p.parse_value(out_val, 0)) {
        if (out_err) *out_err = p.err;
        return false;
    }
    p.skip_ws();
    if (p.pos != p.len) {
        if (out_err) *out_err = "trailing characters after JSON root";
        return false;
    }
    return true;
}

std::string json_escape(const std::string &s)
{
    std::string out;
    out.reserve(s.size() + 8);
    for (unsigned char c : s) {
        switch (c) {
        case '"': out += "\\\""; break;
        case '\\': out += "\\\\"; break;
        case '\b': out += "\\b"; break;
        case '\f': out += "\\f"; break;
        case '\n': out += "\\n"; break;
        case '\r': out += "\\r"; break;
        case '\t': out += "\\t"; break;
        default:
            if (c < 0x20 || c >= 0x7F) {
                char tmp[8];
                std::snprintf(tmp, sizeof(tmp), "\\u%04x", (unsigned)c);
                out += tmp;
            } else {
                out.push_back((char)c);
            }
            break;
        }
    }
    return out;
}

/* -------------------------------------------------------------------------
 * JOut JSON Builder
 * ------------------------------------------------------------------------- */

void JOut::pre_val()
{
    if (stack_.empty()) return;
    Scope &sc = stack_.back();
    if (sc.is_obj) {
        sc.awaiting_val = false;
    } else {
        if (sc.has_items) buf_.push_back(',');
        sc.has_items = true;
    }
}

void JOut::begin_obj()
{
    pre_val();
    buf_.push_back('{');
    stack_.push_back({ true, false, false });
}

void JOut::end_obj()
{
    if (!stack_.empty()) stack_.pop_back();
    buf_.push_back('}');
}

void JOut::begin_arr()
{
    pre_val();
    buf_.push_back('[');
    stack_.push_back({ false, false, false });
}

void JOut::end_arr()
{
    if (!stack_.empty()) stack_.pop_back();
    buf_.push_back(']');
}

void JOut::key(const char *k)
{
    key_str(k ? k : "");
}

void JOut::key_str(const std::string &k)
{
    if (!stack_.empty()) {
        Scope &sc = stack_.back();
        if (sc.has_items) buf_.push_back(',');
        sc.has_items = true;
        sc.awaiting_val = true;
    }
    buf_.push_back('"');
    buf_ += json_escape(k);
    buf_ += "\":";
}

void JOut::val_null()
{
    pre_val();
    buf_ += "null";
}

void JOut::val_bool(bool v)
{
    pre_val();
    buf_ += (v ? "true" : "false");
}

void JOut::val_int(int64_t v)
{
    pre_val();
    char tmp[32];
    std::snprintf(tmp, sizeof(tmp), "%lld", (long long)v);
    buf_ += tmp;
}

void JOut::val_num(double v)
{
    pre_val();
    if (!std::isfinite(v)) {
        buf_ += "0";
        return;
    }
    char tmp[48];
    std::snprintf(tmp, sizeof(tmp), "%.6g", v);
    buf_ += tmp;
}

void JOut::val_str(const std::string &v)
{
    pre_val();
    buf_.push_back('"');
    buf_ += json_escape(v);
    buf_.push_back('"');
}

void JOut::val_cstr(const char *v)
{
    val_str(v ? v : "");
}

void JOut::val_raw_json(const std::string &raw)
{
    pre_val();
    buf_ += raw.empty() ? "null" : raw;
}

char *JOut::detach_cstr() const
{
    char *p = (char *)std::malloc(buf_.size() + 1);
    if (!p) return nullptr;
    std::memcpy(p, buf_.data(), buf_.size());
    p[buf_.size()] = '\0';
    return p;
}

/* -------------------------------------------------------------------------
 * Base64 & SHA-256
 * ------------------------------------------------------------------------- */

std::string b64_encode(const uint8_t *data, size_t len)
{
    static const char k_tbl[] =
        "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789+/";
    if (!data || len == 0) return "";
    std::string out;
    out.reserve(((len + 2) / 3) * 4);
    for (size_t i = 0; i < len; i += 3) {
        uint32_t v = (uint32_t)data[i] << 16;
        if (i + 1 < len) v |= (uint32_t)data[i + 1] << 8;
        if (i + 2 < len) v |= (uint32_t)data[i + 2];
        out.push_back(k_tbl[(v >> 18) & 0x3Fu]);
        out.push_back(k_tbl[(v >> 12) & 0x3Fu]);
        out.push_back((i + 1 < len) ? k_tbl[(v >> 6) & 0x3Fu] : '=');
        out.push_back((i + 2 < len) ? k_tbl[v & 0x3Fu] : '=');
    }
    return out;
}

bool b64_decode(const std::string &b64, std::vector<uint8_t> &out_bytes)
{
    out_bytes.clear();
    out_bytes.reserve((b64.size() * 3) / 4 + 4);
    auto dec_ch = [](unsigned char c) -> int {
        if (c >= 'A' && c <= 'Z') return (int)(c - 'A');
        if (c >= 'a' && c <= 'z') return (int)(c - 'a' + 26);
        if (c >= '0' && c <= '9') return (int)(c - '0' + 52);
        if (c == '+') return 62;
        if (c == '/') return 63;
        return -1;
    };
    uint32_t acc = 0;
    int bits = 0;
    for (unsigned char c : b64) {
        if (c == ' ' || c == '\t' || c == '\r' || c == '\n') continue;
        if (c == '=') break;
        int d = dec_ch(c);
        if (d < 0) return false;
        acc = (acc << 6) | (uint32_t)d;
        bits += 6;
        if (bits >= 8) {
            bits -= 8;
            out_bytes.push_back((uint8_t)((acc >> bits) & 0xFFu));
        }
    }
    return true;
}

namespace {

static inline uint32_t rotr32(uint32_t x, uint32_t n)
{
    return (x >> n) | (x << (32u - n));
}

static void sha256_block(uint32_t st[8], const uint8_t blk[64])
{
    static const uint32_t k[64] = {
        0x428a2f98u, 0x71374491u, 0xb5c0fbcfu, 0xe9b5dba5u, 0x3956c25bu, 0x59f111f1u, 0x923f82a4u, 0xab1c5ed5u,
        0xd807aa98u, 0x12835b01u, 0x243185beu, 0x550c7dc3u, 0x72be5d74u, 0x80deb1feu, 0x9bdc06a7u, 0xc19bf174u,
        0xe49b69c1u, 0xefbe4786u, 0x0fc19dc6u, 0x240ca1ccu, 0x2de92c6fu, 0x4a7484aau, 0x5cb0a9dcu, 0x76f988dau,
        0x983e5152u, 0xa831c66du, 0xb00327c8u, 0xbf597fc7u, 0xc6e00bf3u, 0xd5a79147u, 0x06ca6351u, 0x14292967u,
        0x27b70a85u, 0x2e1b2138u, 0x4d2c6dfcu, 0x53380d13u, 0x650a7354u, 0x766a0abbu, 0x81c2c92eu, 0x92722c85u,
        0xa2bfe8a1u, 0xa81a664bu, 0xc24b8b70u, 0xc76c51a3u, 0xd192e819u, 0xd6990624u, 0xf40e3585u, 0x106aa070u,
        0x19a4c116u, 0x1e376c08u, 0x2748774cu, 0x34b0bcb5u, 0x391c0cb3u, 0x4ed8aa4au, 0x5b9cca4fu, 0x682e6ff3u,
        0x748f82eeu, 0x78a5636fu, 0x84c87814u, 0x8cc70208u, 0x90befffau, 0xa4506cebu, 0xbef9a3f7u, 0xc67178f2u
    };
    uint32_t w[64];
    for (int i = 0; i < 16; ++i) {
        w[i] = ((uint32_t)blk[i * 4 + 0] << 24) |
               ((uint32_t)blk[i * 4 + 1] << 16) |
               ((uint32_t)blk[i * 4 + 2] << 8) |
               ((uint32_t)blk[i * 4 + 3]);
    }
    for (int i = 16; i < 64; ++i) {
        uint32_t s0 = rotr32(w[i - 15], 7) ^ rotr32(w[i - 15], 18) ^ (w[i - 15] >> 3);
        uint32_t s1 = rotr32(w[i - 2], 17) ^ rotr32(w[i - 2], 19) ^ (w[i - 2] >> 10);
        w[i] = w[i - 16] + s0 + w[i - 7] + s1;
    }
    uint32_t a = st[0], b = st[1], c = st[2], d = st[3];
    uint32_t e = st[4], f = st[5], g = st[6], h = st[7];
    for (int i = 0; i < 64; ++i) {
        uint32_t S1 = rotr32(e, 6) ^ rotr32(e, 11) ^ rotr32(e, 25);
        uint32_t ch = (e & f) ^ ((~e) & g);
        uint32_t t1 = h + S1 + ch + k[i] + w[i];
        uint32_t S0 = rotr32(a, 2) ^ rotr32(a, 13) ^ rotr32(a, 22);
        uint32_t maj = (a & b) ^ (a & c) ^ (b & c);
        uint32_t t2 = S0 + maj;
        h = g; g = f; f = e; e = d + t1;
        d = c; c = b; b = a; a = t1 + t2;
    }
    st[0] += a; st[1] += b; st[2] += c; st[3] += d;
    st[4] += e; st[5] += f; st[6] += g; st[7] += h;
}

} /* namespace */

std::string sha256_hex(const uint8_t *data, size_t len)
{
    uint32_t st[8] = {
        0x6a09e667u, 0xbb67ae85u, 0x3c6ef372u, 0xa54ff53au,
        0x510e527fu, 0x9b05688cu, 0x1f83d9abu, 0x5be0cd19u
    };
    size_t off = 0;
    while (off + 64 <= len) {
        sha256_block(st, data + off);
        off += 64;
    }
    uint8_t tail[128];
    std::memset(tail, 0, sizeof(tail));
    size_t rem = len - off;
    if (rem > 0 && data) std::memcpy(tail, data + off, rem);
    tail[rem] = 0x80u;
    size_t pad_len = (rem < 56) ? 64 : 128;
    uint64_t bit_len = (uint64_t)len * 8ull;
    for (int i = 0; i < 8; ++i) {
        tail[pad_len - 1 - i] = (uint8_t)((bit_len >> (i * 8)) & 0xFFu);
    }
    sha256_block(st, tail);
    if (pad_len == 128) sha256_block(st, tail + 64);

    char hex[65];
    for (int i = 0; i < 8; ++i) {
        std::snprintf(hex + i * 8, 9, "%08x", st[i]);
    }
    hex[64] = '\0';
    return std::string(hex);
}

/* -------------------------------------------------------------------------
 * String, Rule-46 Identifier & Bank Sanitization
 * ------------------------------------------------------------------------- */

std::string to_lower_ascii(const std::string &s)
{
    std::string out = s;
    for (char &c : out) {
        if (c >= 'A' && c <= 'Z') c = (char)(c + ('a' - 'A'));
    }
    return out;
}

bool iequals_ascii(const char *a, const char *b)
{
    if (!a || !b) return a == b;
    return _stricmp(a, b) == 0;
}

bool ends_with_ci(const std::string &s, const char *suffix)
{
    if (!suffix) return false;
    size_t slen = std::strlen(suffix);
    if (s.size() < slen) return false;
    return _stricmp(s.c_str() + (s.size() - slen), suffix) == 0;
}

bool starts_with_ci(const std::string &s, const char *prefix)
{
    if (!prefix) return false;
    size_t plen = std::strlen(prefix);
    if (s.size() < plen) return false;
    return _strnicmp(s.c_str(), prefix, plen) == 0;
}

std::string sanitize_ident(const std::string &raw, const char *fallback)
{
    std::string out;
    out.reserve(raw.size());
    bool last_us = false;
    for (unsigned char ch : raw) {
        if (ch >= 'A' && ch <= 'Z') ch = (unsigned char)(ch + ('a' - 'A'));
        if ((ch >= 'a' && ch <= 'z') || (ch >= '0' && ch <= '9')) {
            out.push_back((char)ch);
            last_us = false;
        } else if (!out.empty() && !last_us) {
            out.push_back('_');
            last_us = true;
        }
    }
    while (!out.empty() && out.back() == '_') out.pop_back();
    if (out.empty()) out = fallback ? fallback : "item";
    if (out[0] >= '0' && out[0] <= '9') out = std::string("m_") + out;
    return out;
}

std::string sanitize_bank_stem(const std::string &raw, const char *fallback)
{
    std::string stem = raw;
    size_t slash = stem.find_last_of("/\\");
    if (slash != std::string::npos) stem = stem.substr(slash + 1);
    if (ends_with_ci(stem, ".bnk.json")) stem.resize(stem.size() - 9);
    else if (ends_with_ci(stem, ".bnk")) stem.resize(stem.size() - 4);
    else if (ends_with_ci(stem, ".json")) stem.resize(stem.size() - 5);

    stem = sanitize_ident(stem, fallback ? fallback : "sfx_bank");

    /* Rule-46 sh_mb_bank_rule: cannot equal "init" or contain "_sp", "_snapmaps", or "initial". */
    stem = replace_all_str(stem, "_snapmaps", "_smap");
    stem = replace_all_str(stem, "_sp", "_solo");
    stem = replace_all_str(stem, "initial", "intro");
    if (stem == "init" || stem.empty()) stem = fallback ? fallback : "sfx_bank";
    return stem;
}

std::string strip_play_prefix(const std::string &event_or_stem)
{
    std::string s = sanitize_ident(event_or_stem, "sfx");
    if (starts_with_ci(s, "play_") && s.size() > 5) return s.substr(5);
    if (starts_with_ci(s, "stop_") && s.size() > 5) return s.substr(5);
    return s;
}

std::string replace_all_str(const std::string &src, const std::string &needle, const std::string &repl)
{
    if (needle.empty()) return src;
    std::string out;
    out.reserve(src.size());
    size_t pos = 0;
    for (;;) {
        size_t hit = src.find(needle, pos);
        if (hit == std::string::npos) {
            out.append(src, pos, std::string::npos);
            break;
        }
        out.append(src, pos, hit - pos);
        out.append(repl);
        pos = hit + needle.size();
    }
    return out;
}

/* -------------------------------------------------------------------------
 * Path & Disk IO Helpers
 * ------------------------------------------------------------------------- */

std::string norm_rel_fwd(const std::string &rel)
{
    std::string out;
    out.reserve(rel.size());
    size_t i = 0;
    while (i < rel.size() && (rel[i] == '/' || rel[i] == '\\')) i++;
    for (; i < rel.size(); ++i) {
        char c = rel[i];
        if (c == '\\') c = '/';
        if (c == '/' && !out.empty() && out.back() == '/') continue;
        out.push_back(c);
    }
    return out;
}

bool is_abs_path(const std::string &p)
{
    if (p.size() >= 2 && std::isalpha((unsigned char)p[0]) && p[1] == ':') return true;
    if (p.size() >= 2 && ((p[0] == '\\' && p[1] == '\\') || (p[0] == '/' && p[1] == '/'))) return true;
    return false;
}

std::string join_path_win(const std::string &base, const std::string &rel)
{
    if (is_abs_path(rel)) {
        std::string out = rel;
        for (char &c : out) if (c == '/') c = '\\';
        return out;
    }
    std::string b = base;
    for (char &c : b) if (c == '/') c = '\\';
    while (!b.empty() && b.back() == '\\') b.pop_back();
    std::string r = norm_rel_fwd(rel);
    for (char &c : r) if (c == '/') c = '\\';
    if (b.empty()) return r;
    if (r.empty()) return b;
    return b + "\\" + r;
}

std::string resolve_input_path(const std::string &mod_dir, const std::string &path_param)
{
    if (path_param.empty()) return "";
    if (is_abs_path(path_param)) {
        std::string out = path_param;
        for (char &c : out) if (c == '/') c = '\\';
        return out;
    }
    return join_path_win(mod_dir, path_param);
}

bool ensure_parent_dirs_win(const std::string &full_win_path)
{
    std::string tmp = full_win_path;
    for (char &c : tmp) if (c == '/') c = '\\';
    for (size_t i = 0; i < tmp.size(); ++i) {
        if (tmp[i] == '\\') {
            if (i <= 2 && tmp.size() >= 2 && tmp[1] == ':') continue;
            std::string sub = tmp.substr(0, i);
            if (!sub.empty()) CreateDirectoryA(sub.c_str(), nullptr);
        }
    }
    return true;
}

bool file_exists_win(const std::string &full_win_path)
{
    DWORD attr = GetFileAttributesA(full_win_path.c_str());
    return (attr != INVALID_FILE_ATTRIBUTES) && ((attr & FILE_ATTRIBUTE_DIRECTORY) == 0);
}

bool read_file_bytes_win(const std::string &full_win_path, std::vector<uint8_t> &out_bytes)
{
    out_bytes.clear();
    FILE *fp = std::fopen(full_win_path.c_str(), "rb");
    if (!fp) return false;
    std::fseek(fp, 0, SEEK_END);
    long sz = std::ftell(fp);
    if (sz < 0) {
        std::fclose(fp);
        return false;
    }
    std::fseek(fp, 0, SEEK_SET);
    out_bytes.resize((size_t)sz);
    if (sz > 0) {
        size_t got = std::fread(out_bytes.data(), 1, (size_t)sz, fp);
        if (got != (size_t)sz) {
            std::fclose(fp);
            out_bytes.clear();
            return false;
        }
    }
    std::fclose(fp);
    return true;
}

bool read_file_text_win(const std::string &full_win_path, std::string &out_text)
{
    std::vector<uint8_t> bytes;
    if (!read_file_bytes_win(full_win_path, bytes)) {
        out_text.clear();
        return false;
    }
    size_t start = 0;
    if (bytes.size() >= 3 && bytes[0] == 0xEF && bytes[1] == 0xBB && bytes[2] == 0xBF) {
        start = 3;
    }
    out_text.assign((const char *)bytes.data() + start, bytes.size() - start);
    return true;
}

bool write_raw_file_win(const std::string &full_win_path, const void *data, size_t len)
{
    ensure_parent_dirs_win(full_win_path);
    FILE *fp = std::fopen(full_win_path.c_str(), "wb");
    if (!fp) return false;
    size_t wrote = (len > 0 && data) ? std::fwrite(data, 1, len, fp) : 0;
    std::fclose(fp);
    return wrote == len;
}

namespace {

static void scan_mod_dir_rec(const std::string &abs_dir, const std::string &rel_prefix,
                             bool include_studio_recipes, int depth,
                             std::vector<std::string> &out_rels)
{
    if (depth > 20) return;
    std::string pat = abs_dir + "\\*";
    WIN32_FIND_DATAA fd;
    HANDLE h = FindFirstFileA(pat.c_str(), &fd);
    if (h == INVALID_HANDLE_VALUE) return;
    do {
        const char *nm = fd.cFileName;
        if (std::strcmp(nm, ".") == 0 || std::strcmp(nm, "..") == 0) continue;
        std::string child_abs = abs_dir + "\\" + nm;
        std::string child_rel = rel_prefix.empty() ? std::string(nm) : (rel_prefix + "/" + nm);
        if (fd.dwFileAttributes & FILE_ATTRIBUTE_DIRECTORY) {
            if (_stricmp(nm, ".git") == 0 ||
                _stricmp(nm, ".build") == 0 ||
                _stricmp(nm, ".builds") == 0 ||
                _stricmp(nm, "__pycache__") == 0) {
                continue;
            }
            if (depth == 0 && _stricmp(nm, ".studio") == 0) {
                if (include_studio_recipes) {
                    std::string rec_abs = child_abs + "\\recipes";
                    DWORD rattr = GetFileAttributesA(rec_abs.c_str());
                    if (rattr != INVALID_FILE_ATTRIBUTES && (rattr & FILE_ATTRIBUTE_DIRECTORY)) {
                        scan_mod_dir_rec(rec_abs, ".studio/recipes", false, depth + 2, out_rels);
                    }
                }
                continue;
            }
            scan_mod_dir_rec(child_abs, child_rel, include_studio_recipes, depth + 1, out_rels);
        } else {
            if (depth == 0 && _stricmp(nm, "mod.json") == 0) continue;
            if (ends_with_ci(child_rel, ".dfkit.json")) continue;
            out_rels.push_back(child_rel);
        }
    } while (FindNextFileA(h, &fd));
    FindClose(h);
}

} /* namespace */

void list_workspace_files_rel(const std::string &mod_dir, bool include_studio_recipes,
                              std::vector<std::string> &out_rels)
{
    out_rels.clear();
    scan_mod_dir_rec(mod_dir, "", include_studio_recipes, 0, out_rels);
    std::sort(out_rels.begin(), out_rels.end());
}

/* -------------------------------------------------------------------------
 * Rule-46 Salt & Transactional / 3-Way CST Commit Helpers
 * ------------------------------------------------------------------------- */

bool ensure_mod_workspace_and_salt(const char *mod_dir, std::string &out_salt, df_diag_list_t *diags)
{
    out_salt.clear();
    if (!mod_dir || !mod_dir[0]) {
        df_diag_add(diags, 0, DF_SEV_ERROR, "WB_MISSING_MOD_DIR", "", 0,
                    "Workbench action requires a non-empty mod_dir.");
        return false;
    }

    std::string mod_json_win = join_path_win(mod_dir, "mod.json");
    if (!file_exists_win(mod_json_win)) {
        if (!df_studio_init_project(mod_dir, "df_mod", "Doomforge Mod", "Author", "empty", diags)) {
            return false;
        }
    } else {
        if (!df_studio_ensure_layout(mod_dir, diags)) {
            return false;
        }
    }

    std::string mod_json_txt;
    if (read_file_text_win(mod_json_win, mod_json_txt)) {
        JVal root;
        if (json_parse(mod_json_txt.c_str(), root)) {
            const JVal *sp = root.find("snapmap-plus");
            if (sp && sp->is_obj()) {
                out_salt = sp->str("salt", "");
            }
            if (out_salt.empty()) {
                out_salt = root.str("salt", "");
            }
        }
    }
    if (out_salt.size() != 8) {
        std::string h = sha256_hex((const uint8_t *)mod_dir, std::strlen(mod_dir));
        out_salt = "df" + h.substr(0, 6);
    }
    out_salt = to_lower_ascii(out_salt);
    return true;
}

bool write_bytes_tx(df_coedit_bus_t *bus, const char *mod_dir, const std::string &rel_path,
                    const uint8_t *bytes, size_t len, const char *actor, df_diag_list_t *diags)
{
    if (!mod_dir || !mod_dir[0] || rel_path.empty()) return false;
    df_studio_ensure_layout(mod_dir, diags);
    std::string rel = norm_rel_fwd(rel_path);
    std::string full_win = join_path_win(mod_dir, rel);
    ensure_parent_dirs_win(full_win);
    static const uint8_t k_empty = 0;
    const uint8_t *ptr = (bytes && len > 0) ? bytes : &k_empty;
    return df_coedit_write_transactional(bus, mod_dir, rel.c_str(), ptr, len,
                                         actor ? actor : "wb_audio_gameplay", diags) != 0;
}

bool write_text_tx(df_coedit_bus_t *bus, const char *mod_dir, const std::string &rel_path,
                   const std::string &text, const char *actor, df_diag_list_t *diags)
{
    return write_bytes_tx(bus, mod_dir, rel_path,
                          (const uint8_t *)text.data(), text.size(), actor, diags);
}

bool write_cooked_cst_tx(df_coedit_bus_t *bus, const char *mod_dir, const std::string &rel_path,
                         const std::string &cooked_text, const char *actor,
                         int *out_conflicts, df_diag_list_t *diags)
{
    if (out_conflicts) *out_conflicts = 0;
    if (!mod_dir || !mod_dir[0] || rel_path.empty()) return false;
    if (!df_studio_ensure_layout(mod_dir, diags)) return false;

    std::string rel = norm_rel_fwd(rel_path);
    std::string full_win = join_path_win(mod_dir, rel);
    ensure_parent_dirs_win(full_win);

    if (!file_exists_win(full_win)) {
        /* First-time emission: write transactionally so undo.journal records existed_before=0,
         * then record baseline in .studio/ledger/cook-state.json.
         */
        if (!write_text_tx(bus, mod_dir, rel, cooked_text, actor, diags)) return false;
        df_ledger_record_cooked_text(mod_dir, rel.c_str(), cooked_text.c_str(), diags);
        return true;
    }

    /* Existing file on disk: run 3-way structural CST merge preserving author comments/edits,
     * commit merged result transactionally (capturing pre-cook bytes in undo.journal), and
     * update cook-state.json baseline to cooked_text.
     */
    std::string ours_text;
    if (!read_file_text_win(full_win, ours_text)) {
        return false;
    }

    char *base_text = nullptr;
    df_diag_list_t ign;
    df_diag_list_init(&ign);
    int has_base = df_ledger_get_base_text(mod_dir, rel.c_str(), &base_text, nullptr, &ign);
    df_diag_list_free(&ign);

    const char *effective_base = (has_base && base_text) ? base_text : cooked_text.c_str();
    char *merged = nullptr;
    int conflicts = 0;
    df_diag_list_t merge_diags;
    df_diag_list_init(&merge_diags);
    int merge_ok = df_cst_merge_3way(effective_base, cooked_text.c_str(), ours_text.c_str(),
                                     &merged, &conflicts, &merge_diags);
    df_diag_list_free(&merge_diags);
    if (base_text) std::free(base_text);

    std::string final_text = (merge_ok && merged) ? std::string(merged) : cooked_text;
    if (merged) std::free(merged);
    if (out_conflicts) *out_conflicts = conflicts;

    if (!write_text_tx(bus, mod_dir, rel, final_text, actor, diags)) {
        return false;
    }
    df_ledger_record_cooked_text(mod_dir, rel.c_str(), cooked_text.c_str(), diags);
    return true;
}

} /* namespace wbaud */
