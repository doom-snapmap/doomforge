/* wbhud_common.cpp -- JSON parser/serializer, Rule-46 mod/studio setup,
 * transactional 3-way CST merger + undo writers, and TGA helpers.
 * Owned by Phase 4 Lane 3 (p4-wb-hud-bswfc). Pure 7-bit ASCII.
 */
#ifndef _CRT_SECURE_NO_WARNINGS
#define _CRT_SECURE_NO_WARNINGS
#endif
#ifndef WIN32_LEAN_AND_MEAN
#define WIN32_LEAN_AND_MEAN
#endif
#ifndef NOMINMAX
#define NOMINMAX
#endif

#include <windows.h>
#include "wbhud_internal.h"

#include <algorithm>
#include <cmath>
#include <cstdio>
#include <cstdlib>
#include <cstring>

namespace wbhud {

namespace {

struct JParser {
    const char *s = nullptr;
    size_t len = 0;
    size_t pos = 0;
    int depth = 0;
    std::string err;

    void skip_ws() {
        while (pos < len) {
            char c = s[pos];
            if (c == ' ' || c == '\t' || c == '\r' || c == '\n') pos++;
            else break;
        }
    }

    bool fail(const char *msg) {
        if (err.empty()) err = msg ? msg : "JSON parse error";
        return false;
    }

    int hex_val(char c) {
        if (c >= '0' && c <= '9') return c - '0';
        if (c >= 'a' && c <= 'f') return 10 + (c - 'a');
        if (c >= 'A' && c <= 'F') return 10 + (c - 'A');
        return -1;
    }

    void append_utf8(std::string &out, uint32_t cp) {
        if (cp <= 0x7Fu) {
            out.push_back(static_cast<char>(cp));
        } else if (cp <= 0x7FFu) {
            out.push_back(static_cast<char>(0xC0u | (cp >> 6)));
            out.push_back(static_cast<char>(0x80u | (cp & 0x3Fu)));
        } else if (cp <= 0xFFFFu) {
            out.push_back(static_cast<char>(0xE0u | (cp >> 12)));
            out.push_back(static_cast<char>(0x80u | ((cp >> 6) & 0x3Fu)));
            out.push_back(static_cast<char>(0x80u | (cp & 0x3Fu)));
        } else {
            out.push_back(static_cast<char>(0xF0u | (cp >> 18)));
            out.push_back(static_cast<char>(0x80u | ((cp >> 12) & 0x3Fu)));
            out.push_back(static_cast<char>(0x80u | ((cp >> 6) & 0x3Fu)));
            out.push_back(static_cast<char>(0x80u | (cp & 0x3Fu)));
        }
    }

    bool parse_string(std::string &out) {
        if (pos >= len || s[pos] != '"') return fail("expected '\"'");
        pos++;
        out.clear();
        while (pos < len) {
            unsigned char c = static_cast<unsigned char>(s[pos++]);
            if (c == '"') return true;
            if (c < 0x20u) return fail("unescaped control character in string");
            if (c != '\\') {
                out.push_back(static_cast<char>(c));
                continue;
            }
            if (pos >= len) return fail("unterminated escape sequence");
            char e = s[pos++];
            switch (e) {
            case '"':  out.push_back('"'); break;
            case '\\': out.push_back('\\'); break;
            case '/':  out.push_back('/'); break;
            case 'b':  out.push_back('\b'); break;
            case 'f':  out.push_back('\f'); break;
            case 'n':  out.push_back('\n'); break;
            case 'r':  out.push_back('\r'); break;
            case 't':  out.push_back('\t'); break;
            case 'u': {
                if (pos + 4 > len) return fail("truncated \\uXXXX escape");
                uint32_t u = 0;
                for (int k = 0; k < 4; ++k) {
                    int h = hex_val(s[pos++]);
                    if (h < 0) return fail("invalid hex digit in \\uXXXX");
                    u = (u << 4) | static_cast<uint32_t>(h);
                }
                if (u >= 0xD800u && u <= 0xDBFFu && pos + 6 <= len && s[pos] == '\\' && s[pos + 1] == 'u') {
                    uint32_t u2 = 0;
                    bool ok2 = true;
                    for (int k = 0; k < 4; ++k) {
                        int h = hex_val(s[pos + 2 + k]);
                        if (h < 0) { ok2 = false; break; }
                        u2 = (u2 << 4) | static_cast<uint32_t>(h);
                    }
                    if (ok2 && u2 >= 0xDC00u && u2 <= 0xDFFFu) {
                        pos += 6;
                        u = 0x10000u + ((u - 0xD800u) << 10) + (u2 - 0xDC00u);
                    }
                }
                append_utf8(out, u);
                break;
            }
            default:
                return fail("invalid JSON string escape");
            }
        }
        return fail("unterminated JSON string");
    }

    bool parse_value(JVal &out) {
        if (depth > 96) return fail("JSON nesting depth exceeded");
        skip_ws();
        if (pos >= len) return fail("unexpected end of JSON");
        char c = s[pos];
        if (c == '{') {
            pos++;
            depth++;
            out = JVal::make_obj();
            skip_ws();
            if (pos < len && s[pos] == '}') {
                pos++;
                depth--;
                return true;
            }
            for (;;) {
                skip_ws();
                std::string k;
                if (!parse_string(k)) return false;
                skip_ws();
                if (pos >= len || s[pos] != ':') return fail("expected ':' after object key");
                pos++;
                JVal v;
                if (!parse_value(v)) return false;
                out.set(k, std::move(v));
                skip_ws();
                if (pos < len && s[pos] == ',') { pos++; continue; }
                if (pos < len && s[pos] == '}') { pos++; depth--; return true; }
                return fail("expected ',' or '}' in object");
            }
        }
        if (c == '[') {
            pos++;
            depth++;
            out = JVal::make_arr();
            skip_ws();
            if (pos < len && s[pos] == ']') {
                pos++;
                depth--;
                return true;
            }
            for (;;) {
                JVal elem;
                if (!parse_value(elem)) return false;
                out.push(std::move(elem));
                skip_ws();
                if (pos < len && s[pos] == ',') { pos++; continue; }
                if (pos < len && s[pos] == ']') { pos++; depth--; return true; }
                return fail("expected ',' or ']' in array");
            }
        }
        if (c == '"') {
            std::string str;
            if (!parse_string(str)) return false;
            out = JVal::make_str(str);
            return true;
        }
        if (c == 't' && pos + 4 <= len && std::memcmp(s + pos, "true", 4) == 0) {
            pos += 4;
            out = JVal::make_bool(true);
            return true;
        }
        if (c == 'f' && pos + 5 <= len && std::memcmp(s + pos, "false", 5) == 0) {
            pos += 5;
            out = JVal::make_bool(false);
            return true;
        }
        if (c == 'n' && pos + 4 <= len && std::memcmp(s + pos, "null", 4) == 0) {
            pos += 4;
            out = JVal::make_null();
            return true;
        }
        if (c == '-' || (c >= '0' && c <= '9')) {
            size_t start = pos;
            if (s[pos] == '-') pos++;
            if (pos >= len || !(s[pos] >= '0' && s[pos] <= '9')) return fail("malformed number");
            while (pos < len && s[pos] >= '0' && s[pos] <= '9') pos++;
            bool has_frac = false;
            if (pos < len && s[pos] == '.') {
                has_frac = true;
                pos++;
                if (pos >= len || !(s[pos] >= '0' && s[pos] <= '9')) return fail("malformed decimal fraction");
                while (pos < len && s[pos] >= '0' && s[pos] <= '9') pos++;
            }
            if (pos < len && (s[pos] == 'e' || s[pos] == 'E')) {
                has_frac = true;
                pos++;
                if (pos < len && (s[pos] == '+' || s[pos] == '-')) pos++;
                if (pos >= len || !(s[pos] >= '0' && s[pos] <= '9')) return fail("malformed exponent");
                while (pos < len && s[pos] >= '0' && s[pos] <= '9') pos++;
            }
            std::string tok(s + start, pos - start);
            if (!has_frac && tok.size() <= 18) {
                char *ep = nullptr;
                long long iv = std::strtoll(tok.c_str(), &ep, 10);
                if (ep && *ep == '\0') {
                    out = JVal::make_int(static_cast<int64_t>(iv));
                    return true;
                }
            }
            char *ep = nullptr;
            double dv = std::strtod(tok.c_str(), &ep);
            if (!ep || *ep != '\0' || !std::isfinite(dv)) return fail("number out of range");
            out = JVal::make_num(dv);
            return true;
        }
        return fail("unexpected JSON token");
    }
};

void dump_escaped_string(std::string &out, const std::string &s)
{
    static const char hex[] = "0123456789abcdef";
    out.push_back('"');
    for (unsigned char c : s) {
        switch (c) {
        case '"':  out += "\\\""; break;
        case '\\': out += "\\\\"; break;
        case '\b': out += "\\b"; break;
        case '\f': out += "\\f"; break;
        case '\n': out += "\\n"; break;
        case '\r': out += "\\r"; break;
        case '\t': out += "\\t"; break;
        default:
            if (c < 0x20u || c > 0x7Eu) {
                char u[7] = { '\\', 'u', '0', '0', hex[c >> 4], hex[c & 15u], '\0' };
                out += u;
            } else {
                out.push_back(static_cast<char>(c));
            }
            break;
        }
    }
    out.push_back('"');
}

void dump_rec(std::string &out, const JVal &v, bool pretty, int indent)
{
    auto pad = [&](int d) {
        if (pretty) out.append(static_cast<size_t>(d) * 2u, ' ');
    };
    switch (v.type) {
    case JType::Null:
        out += "null";
        break;
    case JType::Bool:
        out += v.b ? "true" : "false";
        break;
    case JType::Number: {
        char buf[64];
        if (v.is_int) {
            std::snprintf(buf, sizeof(buf), "%lld", static_cast<long long>(v.i64));
        } else {
            double d = std::isfinite(v.num) ? v.num : 0.0;
            if (std::fabs(d) < 1e-12) d = 0.0;
            std::snprintf(buf, sizeof(buf), "%.6f", d);
            char *dot = std::strchr(buf, '.');
            if (dot) {
                char *end = buf + std::strlen(buf) - 1;
                while (end > dot + 1 && *end == '0') *end-- = '\0';
            }
        }
        out += buf;
        break;
    }
    case JType::String:
        dump_escaped_string(out, v.str);
        break;
    case JType::Array:
        if (v.arr.empty()) {
            out += "[]";
            break;
        }
        out.push_back('[');
        if (pretty) out.push_back('\n');
        for (size_t i = 0; i < v.arr.size(); ++i) {
            pad(indent + 1);
            dump_rec(out, v.arr[i], pretty, indent + 1);
            if (i + 1 < v.arr.size()) out.push_back(',');
            if (pretty) out.push_back('\n');
        }
        pad(indent);
        out.push_back(']');
        break;
    case JType::Object:
        if (v.obj.empty()) {
            out += "{}";
            break;
        }
        out.push_back('{');
        if (pretty) out.push_back('\n');
        for (size_t i = 0; i < v.obj.size(); ++i) {
            pad(indent + 1);
            dump_escaped_string(out, v.obj[i].first);
            out += pretty ? ": " : ":";
            dump_rec(out, v.obj[i].second, pretty, indent + 1);
            if (i + 1 < v.obj.size()) out.push_back(',');
            if (pretty) out.push_back('\n');
        }
        pad(indent);
        out.push_back('}');
        break;
    }
}

std::string derive_deterministic_salt(const char *mod_dir)
{
    uint32_t h = 2166136261u;
    for (const char *p = mod_dir ? mod_dir : "doomforge_hud"; *p; ++p) {
        unsigned char c = static_cast<unsigned char>(*p);
        if (c >= 'A' && c <= 'Z') c = static_cast<unsigned char>(c - 'A' + 'a');
        h = (h ^ c) * 16777619u;
    }
    static const char alpha[] = "abcdefghijklmnopqrstuvwxyz";
    static const char alnum[] = "abcdefghijklmnopqrstuvwxyz0123456789";
    char salt[9];
    salt[0] = alpha[h % 26u];
    for (int i = 1; i < 8; ++i) {
        h = (h ^ static_cast<uint32_t>(i * 79u)) * 16777619u;
        salt[i] = alnum[h % 36u];
    }
    salt[8] = '\0';
    return std::string(salt);
}

} /* namespace */

bool json_parse(const char *text, JVal &out_val, std::string *out_err)
{
    if (!text || !text[0]) {
        out_val = JVal::make_obj();
        return true;
    }
    size_t len = std::strlen(text);
    if (len >= 3 &&
        static_cast<unsigned char>(text[0]) == 0xEFu &&
        static_cast<unsigned char>(text[1]) == 0xBBu &&
        static_cast<unsigned char>(text[2]) == 0xBFu) {
        text += 3;
        len -= 3;
    }
    JParser p;
    p.s = text;
    p.len = len;
    if (!p.parse_value(out_val)) {
        if (out_err) *out_err = p.err;
        return false;
    }
    p.skip_ws();
    if (p.pos != p.len) {
        if (out_err) *out_err = "trailing characters after JSON root value";
        return false;
    }
    return true;
}

std::string json_dump(const JVal &val, bool pretty)
{
    std::string out;
    out.reserve(512);
    dump_rec(out, val, pretty, 0);
    if (pretty) out.push_back('\n');
    return out;
}

char *json_to_malloc(const JVal &val, bool pretty)
{
    std::string s = json_dump(val, pretty);
    char *buf = static_cast<char *>(std::malloc(s.size() + 1u));
    if (buf) std::memcpy(buf, s.c_str(), s.size() + 1u);
    return buf;
}

std::string sanitize_slug(const std::string &raw, const char *fallback)
{
    std::string out;
    out.reserve(raw.size());
    for (unsigned char c : raw) {
        if (c >= 'A' && c <= 'Z') out.push_back(static_cast<char>(c - 'A' + 'a'));
        else if ((c >= 'a' && c <= 'z') || (c >= '0' && c <= '9') || c == '_' || c == '-') {
            out.push_back(static_cast<char>(c));
        } else if (c == ' ' || c == '.') {
            if (!out.empty() && out.back() != '_') out.push_back('_');
        }
    }
    while (!out.empty() && (out.front() == '_' || out.front() == '-')) out.erase(out.begin());
    while (!out.empty() && (out.back() == '_' || out.back() == '-')) out.pop_back();
    if (out.empty()) out = (fallback && fallback[0]) ? fallback : "visor";
    if (out.size() > 48u) out.resize(48u);
    return out;
}

std::string sanitize_font_stem(const std::string &raw, const char *fallback)
{
    /* Matches asset_stage_media.c:779-781: font name with spaces and hyphens as underscores. */
    std::string out;
    out.reserve(raw.size());
    for (unsigned char c : raw) {
        if (c >= 'A' && c <= 'Z') out.push_back(static_cast<char>(c - 'A' + 'a'));
        else if ((c >= 'a' && c <= 'z') || (c >= '0' && c <= '9') || c == '_') {
            out.push_back(static_cast<char>(c));
        } else if (c == ' ' || c == '-' || c == '.') {
            if (!out.empty() && out.back() != '_') out.push_back('_');
        }
    }
    while (!out.empty() && out.front() == '_') out.erase(out.begin());
    while (!out.empty() && out.back() == '_') out.pop_back();
    if (out.empty()) out = (fallback && fallback[0]) ? fallback : "custom_font";
    if (out.size() > 64u) out.resize(64u);
    return out;
}

std::string escape_decl_str(const std::string &raw)
{
    std::string out;
    out.reserve(raw.size());
    for (unsigned char c : raw) {
        if (c == '"' || c == '\\') continue;
        if (c >= 0x20u && c <= 0x7Eu) out.push_back(static_cast<char>(c));
    }
    return out;
}

std::string normalize_rel_path(const std::string &rel)
{
    std::string out;
    out.reserve(rel.size());
    for (char c : rel) {
        char sc = (c == '\\') ? '/' : c;
        if (sc == '/' && !out.empty() && out.back() == '/') continue;
        out.push_back(sc);
    }
    while (!out.empty() && out.front() == '/') out.erase(out.begin());
    return out;
}

bool is_abs_win_path(const std::string &p)
{
    if (p.size() >= 3u && ((p[0] >= 'A' && p[0] <= 'Z') || (p[0] >= 'a' && p[0] <= 'z')) &&
        p[1] == ':' && (p[2] == '\\' || p[2] == '/')) {
        return true;
    }
    if (p.size() >= 2u && ((p[0] == '\\' && p[1] == '\\') || (p[0] == '/' && p[1] == '/'))) {
        return true;
    }
    return false;
}

std::string join_win_path(const std::string &dir, const std::string &rel)
{
    if (is_abs_win_path(rel)) {
        std::string abs = rel;
        for (char &c : abs) if (c == '/') c = '\\';
        return abs;
    }
    std::string out = dir;
    for (char &c : out) if (c == '/') c = '\\';
    while (!out.empty() && out.back() == '\\') out.pop_back();
    std::string r = normalize_rel_path(rel);
    for (char &c : r) if (c == '/') c = '\\';
    if (!r.empty()) {
        out.push_back('\\');
        out += r;
    }
    return out;
}

void ensure_parent_dirs_abs(const std::string &abs_file)
{
    std::string tmp = abs_file;
    for (size_t i = 0; i < tmp.size(); ++i) {
        if (tmp[i] == '\\' || tmp[i] == '/') {
            if (i == 2 && tmp[1] == ':') continue;
            char sv = tmp[i];
            tmp[i] = '\0';
            if (!tmp.empty()) CreateDirectoryA(tmp.c_str(), nullptr);
            tmp[i] = sv;
        }
    }
}

bool file_exists_abs(const std::string &abs_path)
{
    DWORD attr = GetFileAttributesA(abs_path.c_str());
    return attr != INVALID_FILE_ATTRIBUTES && !(attr & FILE_ATTRIBUTE_DIRECTORY);
}

bool file_exists_rel(const char *mod_dir, const std::string &rel)
{
    if (is_abs_win_path(rel)) return file_exists_abs(rel);
    if (!mod_dir || !mod_dir[0] || rel.empty()) return false;
    return file_exists_abs(join_win_path(mod_dir, rel));
}

bool read_file_bytes_abs(const std::string &abs_path, std::vector<uint8_t> &out)
{
    out.clear();
    FILE *fp = std::fopen(abs_path.c_str(), "rb");
    if (!fp) return false;
    if (std::fseek(fp, 0, SEEK_END) != 0) { std::fclose(fp); return false; }
    long sz = std::ftell(fp);
    if (sz < 0) { std::fclose(fp); return false; }
    std::fseek(fp, 0, SEEK_SET);
    out.resize(static_cast<size_t>(sz));
    if (sz > 0) {
        size_t got = std::fread(out.data(), 1, static_cast<size_t>(sz), fp);
        if (got != static_cast<size_t>(sz)) {
            std::fclose(fp);
            out.clear();
            return false;
        }
    }
    std::fclose(fp);
    return true;
}

bool read_file_bytes_rel(const char *mod_dir, const std::string &rel, std::vector<uint8_t> &out)
{
    if (is_abs_win_path(rel)) return read_file_bytes_abs(rel, out);
    if (!mod_dir || !mod_dir[0] || rel.empty()) return false;
    return read_file_bytes_abs(join_win_path(mod_dir, rel), out);
}

bool read_file_text_abs(const std::string &abs_path, std::string &out)
{
    out.clear();
    std::vector<uint8_t> bytes;
    if (!read_file_bytes_abs(abs_path, bytes)) return false;
    out.assign(reinterpret_cast<const char *>(bytes.data()), bytes.size());
    return true;
}

bool read_file_text_rel(const char *mod_dir, const std::string &rel, std::string &out)
{
    if (is_abs_win_path(rel)) return read_file_text_abs(rel, out);
    if (!mod_dir || !mod_dir[0] || rel.empty()) return false;
    return read_file_text_abs(join_win_path(mod_dir, rel), out);
}

bool write_raw_bytes_abs(const std::string &abs_file, const void *data, size_t len)
{
    ensure_parent_dirs_abs(abs_file);
    FILE *fp = std::fopen(abs_file.c_str(), "wb");
    if (!fp) return false;
    size_t nw = (len > 0 && data) ? std::fwrite(data, 1, len, fp) : 0;
    std::fclose(fp);
    return nw == len;
}

void list_dir_files_rel(const char *mod_dir, const char *rel_dir, const char *suffix_ci,
                        std::vector<std::string> &out_rels)
{
    out_rels.clear();
    if (!mod_dir || !mod_dir[0]) return;
    std::string base = (rel_dir && rel_dir[0]) ? normalize_rel_path(rel_dir) : "";
    std::string dir_abs = base.empty() ? std::string(mod_dir) : join_win_path(mod_dir, base);
    std::string pat = dir_abs + "\\*";

    WIN32_FIND_DATAA fd;
    HANDLE h = FindFirstFileA(pat.c_str(), &fd);
    if (h == INVALID_HANDLE_VALUE) return;
    size_t sfx_len = suffix_ci ? std::strlen(suffix_ci) : 0;
    do {
        if (std::strcmp(fd.cFileName, ".") == 0 || std::strcmp(fd.cFileName, "..") == 0) continue;
        if (fd.dwFileAttributes & FILE_ATTRIBUTE_DIRECTORY) continue;
        std::string fn = fd.cFileName;
        if (sfx_len > 0) {
            if (fn.size() < sfx_len) continue;
            if (_stricmp(fn.c_str() + (fn.size() - sfx_len), suffix_ci) != 0) continue;
        }
        out_rels.push_back(base.empty() ? fn : (base + "/" + fn));
    } while (FindNextFileA(h, &fd));
    FindClose(h);
    std::sort(out_rels.begin(), out_rels.end());
}

void list_subdirs_rel(const char *mod_dir, const char *rel_dir, std::vector<std::string> &out_names)
{
    out_names.clear();
    if (!mod_dir || !mod_dir[0]) return;
    std::string base = (rel_dir && rel_dir[0]) ? normalize_rel_path(rel_dir) : "";
    std::string dir_abs = base.empty() ? std::string(mod_dir) : join_win_path(mod_dir, base);
    std::string pat = dir_abs + "\\*";

    WIN32_FIND_DATAA fd;
    HANDLE h = FindFirstFileA(pat.c_str(), &fd);
    if (h == INVALID_HANDLE_VALUE) return;
    do {
        if (std::strcmp(fd.cFileName, ".") == 0 || std::strcmp(fd.cFileName, "..") == 0) continue;
        if (!(fd.dwFileAttributes & FILE_ATTRIBUTE_DIRECTORY)) continue;
        out_names.emplace_back(fd.cFileName);
    } while (FindNextFileA(h, &fd));
    FindClose(h);
    std::sort(out_names.begin(), out_names.end());
}

std::string ensure_mod_and_studio(const char *mod_dir, df_diag_list_t *diags)
{
    if (!mod_dir || !mod_dir[0]) return "dfhudb01";
    df_studio_ensure_layout(mod_dir, diags);

    ensure_parent_dirs_abs(join_win_path(mod_dir, ".studio/recipes/huds/.keep"));
    ensure_parent_dirs_abs(join_win_path(mod_dir, ".studio/recipes/guis/.keep"));
    ensure_parent_dirs_abs(join_win_path(mod_dir, ".studio/sources/ui/.keep"));

    std::string mj_text;
    if (read_file_text_rel(mod_dir, "mod.json", mj_text)) {
        JVal mj;
        if (json_parse(mj_text.c_str(), mj)) {
            const JVal *sp = mj.get("snapmap-plus");
            if (sp && sp->is_obj()) {
                std::string s = sp->str_or("salt", "");
                if (s.size() == 8u) return s;
            }
        }
    } else {
        std::string salt = derive_deterministic_salt(mod_dir);
        JVal mj = JVal::make_obj();
        mj.set("name", JVal::make_cstr("Doomforge HUD & BSW v23 Mod"));
        mj.set("author", JVal::make_cstr("Doomforge Studio"));
        mj.set("version", JVal::make_cstr("1.0.0"));
        JVal sp = JVal::make_obj();
        sp.set("format", JVal::make_int(2));
        sp.set("salt", JVal::make_str(salt));
        mj.set("snapmap-plus", std::move(sp));
        std::string dumped = json_dump(mj, true);
        write_raw_bytes_abs(join_win_path(mod_dir, "mod.json"), dumped.data(), dumped.size());
        return salt;
    }
    return derive_deterministic_salt(mod_dir);
}

bool write_bytes_transactional(df_coedit_bus_t *bus, const char *mod_dir,
                               const std::string &rel_path,
                               const void *data, size_t len,
                               const char *actor, df_diag_list_t *diags)
{
    if (!mod_dir || !mod_dir[0] || rel_path.empty()) return false;
    ensure_mod_and_studio(mod_dir, diags);
    std::string norm_rel = normalize_rel_path(rel_path);
    const unsigned char *ptr = data ? static_cast<const unsigned char *>(data)
                                    : reinterpret_cast<const unsigned char *>("");
    return df_coedit_write_transactional(bus, mod_dir, norm_rel.c_str(),
                                         ptr, len,
                                         actor ? actor : "wb_hud_bswf",
                                         diags) == 1;
}

bool write_text_transactional(df_coedit_bus_t *bus, const char *mod_dir,
                              const std::string &rel_path,
                              const std::string &text,
                              const char *actor, df_diag_list_t *diags)
{
    return write_bytes_transactional(bus, mod_dir, rel_path, text.data(), text.size(), actor, diags);
}

bool write_recipe_transactional(df_coedit_bus_t *bus, const char *mod_dir,
                                const std::string &rel_path,
                                const JVal &recipe_obj,
                                const char *actor, df_diag_list_t *diags)
{
    std::string dumped = json_dump(recipe_obj, true);
    return write_text_transactional(bus, mod_dir, rel_path, dumped, actor, diags);
}

bool write_cooked_merged_transactional(df_coedit_bus_t *bus, const char *mod_dir,
                                       const std::string &rel_path,
                                       const std::string &cooked_text,
                                       const char *actor,
                                       int *out_conflicts,
                                       df_diag_list_t *diags)
{
    if (out_conflicts) *out_conflicts = 0;
    if (!mod_dir || !mod_dir[0] || rel_path.empty()) return false;
    ensure_mod_and_studio(mod_dir, diags);

    std::string norm_rel = normalize_rel_path(rel_path);
    std::string abs_path = join_win_path(mod_dir, norm_rel);

    /* 1. Snapshot exact pre-cook disk state so Ctrl+Z undo journal records true prior bytes */
    std::vector<uint8_t> prior_bytes;
    bool had_prior = read_file_bytes_abs(abs_path, prior_bytes);

    /* 2. Run 3-way CST Ledger merge (updates .studio/ledger/cook-state.json & preserves '//' comments) */
    int conflicts = 0;
    if (!df_ledger_merge_or_write_cooked(mod_dir, norm_rel.c_str(), cooked_text.c_str(), &conflicts, diags)) {
        return false;
    }
    if (out_conflicts) *out_conflicts = conflicts;

    /* 3. Read back merged result, restore pre-write state, and commit via df_coedit_write_transactional */
    std::vector<uint8_t> merged_bytes;
    if (!read_file_bytes_abs(abs_path, merged_bytes)) {
        merged_bytes.assign(cooked_text.begin(), cooked_text.end());
    }
    if (had_prior) {
        write_raw_bytes_abs(abs_path, prior_bytes.data(), prior_bytes.size());
    } else {
        DeleteFileA(abs_path.c_str());
    }

    return df_coedit_write_transactional(bus, mod_dir, norm_rel.c_str(),
                                         merged_bytes.data(), merged_bytes.size(),
                                         actor ? actor : "wb_hud_bswf",
                                         diags) == 1;
}

bool encode_tga_rgba8_bytes(const uint8_t *rgba, uint32_t w, uint32_t h, std::vector<uint8_t> &out_tga)
{
    out_tga.clear();
    if (!rgba || w == 0u || h == 0u || w > 16384u || h > 16384u) return false;
    size_t px_count = static_cast<size_t>(w) * static_cast<size_t>(h);
    out_tga.resize(18u + px_count * 4u, 0u);
    out_tga[2] = 2u; /* uncompressed true-color */
    out_tga[12] = static_cast<uint8_t>(w & 0xFFu);
    out_tga[13] = static_cast<uint8_t>((w >> 8) & 0xFFu);
    out_tga[14] = static_cast<uint8_t>(h & 0xFFu);
    out_tga[15] = static_cast<uint8_t>((h >> 8) & 0xFFu);
    out_tga[16] = 32u;   /* 32-bit BGRA */
    out_tga[17] = 0x28u; /* top-left origin (0x20) + 8-bit alpha (0x08) */

    uint8_t *dst = out_tga.data() + 18u;
    for (size_t i = 0; i < px_count; ++i) {
        dst[i * 4u + 0u] = rgba[i * 4u + 2u]; /* B */
        dst[i * 4u + 1u] = rgba[i * 4u + 1u]; /* G */
        dst[i * 4u + 2u] = rgba[i * 4u + 0u]; /* R */
        dst[i * 4u + 3u] = rgba[i * 4u + 3u]; /* A */
    }
    return true;
}

bool inspect_tga_dimensions(const uint8_t *bytes, size_t len, uint32_t &out_w, uint32_t &out_h)
{
    out_w = 0u;
    out_h = 0u;
    if (!bytes || len < 18u) return false;
    uint8_t img_type = bytes[2];
    if (img_type != 2u && img_type != 3u && img_type != 10u && img_type != 11u) return false;
    uint32_t w = static_cast<uint32_t>(bytes[12]) | (static_cast<uint32_t>(bytes[13]) << 8);
    uint32_t h = static_cast<uint32_t>(bytes[14]) | (static_cast<uint32_t>(bytes[15]) << 8);
    if (w == 0u || h == 0u) return false;
    out_w = w;
    out_h = h;
    return true;
}

} /* namespace wbhud */
