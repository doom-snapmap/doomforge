/* wbmf_common.cpp -- JSON DOM, UTF-8 Win32 I/O, and transactional 3-way CST + Undo helpers.
 * Owned by p3-wb-material-fx. Pure 7-bit ASCII.
 */
#include "wbmf_internal.h"

#include <windows.h>

#include <algorithm>
#include <cctype>
#include <cmath>
#include <cstdio>
#include <cstdlib>
#include <cstring>

namespace wbmf {

/* -------------------------------------------------------------------------
 * JsonVal methods
 * ------------------------------------------------------------------------- */

const JsonVal *JsonVal::find(const char *key) const
{
    if (kind != J_OBJ || !key) return nullptr;
    for (const auto &kv : obj) {
        if (kv.first == key) return &kv.second;
    }
    return nullptr;
}

JsonVal *JsonVal::find_mut(const char *key)
{
    if (kind != J_OBJ || !key) return nullptr;
    for (auto &kv : obj) {
        if (kv.first == key) return &kv.second;
    }
    return nullptr;
}

void JsonVal::set(const std::string &key, const JsonVal &val)
{
    if (kind != J_OBJ) {
        kind = J_OBJ;
        obj.clear();
    }
    for (auto &kv : obj) {
        if (kv.first == key) {
            kv.second = val;
            return;
        }
    }
    obj.emplace_back(key, val);
}

void JsonVal::set(const std::string &key, JsonVal &&val)
{
    if (kind != J_OBJ) {
        kind = J_OBJ;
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

std::string JsonVal::str(const char *key, const std::string &def) const
{
    const JsonVal *v = find(key);
    if (!v) return def;
    if (v->kind == J_STR) return v->sval;
    return def;
}

double JsonVal::num(const char *key, double def) const
{
    const JsonVal *v = find(key);
    if (!v) return def;
    if (v->kind == J_NUM && std::isfinite(v->nval)) return v->nval;
    if (v->kind == J_STR && !v->sval.empty()) {
        char *ep = nullptr;
        double d = std::strtod(v->sval.c_str(), &ep);
        if (ep != v->sval.c_str() && std::isfinite(d)) return d;
    }
    return def;
}

int JsonVal::integer(const char *key, int def) const
{
    const JsonVal *v = find(key);
    if (!v) return def;
    if (v->kind == J_NUM && std::isfinite(v->nval)) return static_cast<int>(std::llround(v->nval));
    if (v->kind == J_BOOL) return v->bval ? 1 : 0;
    if (v->kind == J_STR && !v->sval.empty()) return std::atoi(v->sval.c_str());
    return def;
}

bool JsonVal::flag(const char *key, bool def) const
{
    const JsonVal *v = find(key);
    if (!v) return def;
    if (v->kind == J_BOOL) return v->bval;
    if (v->kind == J_NUM) return v->nval != 0.0;
    if (v->kind == J_STR) {
        std::string low = to_lower_ascii(trim_ascii(v->sval));
        if (low == "true" || low == "1" || low == "yes" || low == "on") return true;
        if (low == "false" || low == "0" || low == "no" || low == "off") return false;
    }
    return def;
}

/* -------------------------------------------------------------------------
 * JSON Parser & Serializer
 * ------------------------------------------------------------------------- */

namespace {

struct JParser {
    const char *s = nullptr;
    size_t n = 0;
    size_t i = 0;
    std::string err;

    void skip_ws()
    {
        while (i < n) {
            unsigned char c = static_cast<unsigned char>(s[i]);
            if (c == ' ' || c == '\t' || c == '\r' || c == '\n') {
                ++i;
            } else if (c == '/' && i + 1 < n && s[i + 1] == '/') {
                i += 2;
                while (i < n && s[i] != '\n') ++i;
            } else if (c == '/' && i + 1 < n && s[i + 1] == '*') {
                i += 2;
                while (i + 1 < n && !(s[i] == '*' && s[i + 1] == '/')) ++i;
                i = (i + 1 < n) ? (i + 2) : n;
            } else {
                break;
            }
        }
    }

    static void append_utf8_cp(std::string &out, uint32_t cp)
    {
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

    bool parse_hex4(uint32_t &out_u)
    {
        if (i + 4 > n) return false;
        uint32_t v = 0;
        for (int k = 0; k < 4; ++k) {
            char c = s[i++];
            v <<= 4;
            if (c >= '0' && c <= '9') v |= static_cast<uint32_t>(c - '0');
            else if (c >= 'a' && c <= 'f') v |= static_cast<uint32_t>(10 + (c - 'a'));
            else if (c >= 'A' && c <= 'F') v |= static_cast<uint32_t>(10 + (c - 'A'));
            else return false;
        }
        out_u = v;
        return true;
    }

    bool parse_str_raw(std::string &out)
    {
        if (i >= n || s[i] != '"') {
            err = "Expected '\"'";
            return false;
        }
        ++i;
        out.clear();
        while (i < n) {
            char c = s[i++];
            if (c == '"') return true;
            if (c == '\\') {
                if (i >= n) { err = "Unterminated escape"; return false; }
                char e = s[i++];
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
                    uint32_t u1 = 0;
                    if (!parse_hex4(u1)) { err = "Bad \\u escape"; return false; }
                    if (u1 >= 0xD800u && u1 <= 0xDBFFu && i + 2 <= n && s[i] == '\\' && s[i + 1] == 'u') {
                        i += 2;
                        uint32_t u2 = 0;
                        if (!parse_hex4(u2)) { err = "Bad surrogate \\u escape"; return false; }
                        uint32_t cp = 0x10000u + (((u1 - 0xD800u) << 10) | (u2 - 0xDC00u));
                        append_utf8_cp(out, cp);
                    } else {
                        append_utf8_cp(out, u1);
                    }
                    break;
                }
                default:
                    out.push_back(e);
                    break;
                }
            } else {
                out.push_back(c);
            }
        }
        err = "Unterminated string";
        return false;
    }

    bool parse_val(JsonVal &out, int depth)
    {
        if (depth > 64) { err = "JSON nesting too deep"; return false; }
        skip_ws();
        if (i >= n) { err = "Unexpected end of JSON"; return false; }
        char c = s[i];
        if (c == '"') {
            out = JsonVal::make_str("");
            return parse_str_raw(out.sval);
        }
        if (c == '{') {
            ++i;
            out = JsonVal::make_obj();
            skip_ws();
            if (i < n && s[i] == '}') { ++i; return true; }
            for (;;) {
                skip_ws();
                std::string k;
                if (!parse_str_raw(k)) return false;
                skip_ws();
                if (i >= n || s[i] != ':') { err = "Expected ':' in object"; return false; }
                ++i;
                JsonVal mv;
                if (!parse_val(mv, depth + 1)) return false;
                out.set(k, std::move(mv));
                skip_ws();
                if (i < n && s[i] == '}') { ++i; return true; }
                if (i >= n || s[i] != ',') { err = "Expected ',' or '}' in object"; return false; }
                ++i;
            }
        }
        if (c == '[') {
            ++i;
            out = JsonVal::make_arr();
            skip_ws();
            if (i < n && s[i] == ']') { ++i; return true; }
            for (;;) {
                JsonVal ev;
                if (!parse_val(ev, depth + 1)) return false;
                out.push(std::move(ev));
                skip_ws();
                if (i < n && s[i] == ']') { ++i; return true; }
                if (i >= n || s[i] != ',') { err = "Expected ',' or ']' in array"; return false; }
                ++i;
            }
        }
        if (i + 4 <= n && std::memcmp(s + i, "true", 4) == 0) {
            i += 4;
            out = JsonVal::make_bool(true);
            return true;
        }
        if (i + 5 <= n && std::memcmp(s + i, "false", 5) == 0) {
            i += 5;
            out = JsonVal::make_bool(false);
            return true;
        }
        if (i + 4 <= n && std::memcmp(s + i, "null", 4) == 0) {
            i += 4;
            out = JsonVal::make_null();
            return true;
        }
        if (c == '-' || (c >= '0' && c <= '9')) {
            char *ep = nullptr;
            double d = std::strtod(s + i, &ep);
            if (!ep || ep == s + i || !std::isfinite(d)) {
                err = "Invalid JSON number";
                return false;
            }
            i = static_cast<size_t>(ep - s);
            out = JsonVal::make_num(d);
            return true;
        }
        err = "Unexpected token in JSON";
        return false;
    }
};

void append_json_escaped(std::string &out, const std::string &s)
{
    static const char hex[] = "0123456789abcdef";
    out.push_back('"');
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
            if (c < 0x20u || c >= 0x7Fu) {
                out += "\\u00";
                out.push_back(hex[(c >> 4) & 0xFu]);
                out.push_back(hex[c & 0xFu]);
            } else {
                out.push_back(static_cast<char>(c));
            }
            break;
        }
    }
    out.push_back('"');
}

void serialize_rec(const JsonVal &v, bool pretty, int indent, std::string &out)
{
    switch (v.kind) {
    case J_NULL:
        out += "null";
        break;
    case J_BOOL:
        out += (v.bval ? "true" : "false");
        break;
    case J_NUM: {
        if (!std::isfinite(v.nval)) {
            out += "0";
        } else {
            double r = std::round(v.nval);
            if (std::fabs(v.nval - r) < 1e-12 && std::fabs(r) < 9e15) {
                char buf[48];
                std::snprintf(buf, sizeof(buf), "%lld", static_cast<long long>(r));
                out += buf;
            } else {
                char buf[64];
                std::snprintf(buf, sizeof(buf), "%.8g", v.nval);
                out += buf;
            }
        }
        break;
    }
    case J_STR:
        append_json_escaped(out, v.sval);
        break;
    case J_ARR: {
        if (v.arr.empty()) {
            out += "[]";
            break;
        }
        bool all_scalar = true;
        for (const auto &el : v.arr) {
            if (el.kind == J_OBJ || el.kind == J_ARR) { all_scalar = false; break; }
        }
        out.push_back('[');
        for (size_t idx = 0; idx < v.arr.size(); ++idx) {
            if (idx > 0) out += (pretty && all_scalar) ? ", " : ",";
            if (pretty && !all_scalar) {
                out.push_back('\n');
                out.append(static_cast<size_t>((indent + 1) * 2), ' ');
            }
            serialize_rec(v.arr[idx], pretty, indent + 1, out);
        }
        if (pretty && !all_scalar) {
            out.push_back('\n');
            out.append(static_cast<size_t>(indent * 2), ' ');
        }
        out.push_back(']');
        break;
    }
    case J_OBJ: {
        if (v.obj.empty()) {
            out += "{}";
            break;
        }
        out.push_back('{');
        for (size_t idx = 0; idx < v.obj.size(); ++idx) {
            if (idx > 0) out.push_back(',');
            if (pretty) {
                out.push_back('\n');
                out.append(static_cast<size_t>((indent + 1) * 2), ' ');
            }
            append_json_escaped(out, v.obj[idx].first);
            out += pretty ? ": " : ":";
            serialize_rec(v.obj[idx].second, pretty, indent + 1, out);
        }
        if (pretty) {
            out.push_back('\n');
            out.append(static_cast<size_t>(indent * 2), ' ');
        }
        out.push_back('}');
        break;
    }
    }
}

} /* namespace */

bool parse_json(const std::string &src, JsonVal &out, std::string *out_err)
{
    if (trim_ascii(src).empty()) {
        out = JsonVal::make_obj();
        return true;
    }
    JParser p;
    p.s = src.data();
    p.n = src.size();
    if (!p.parse_val(out, 0)) {
        if (out_err) *out_err = p.err;
        return false;
    }
    p.skip_ws();
    if (p.i != p.n) {
        if (out_err) *out_err = "Trailing characters after JSON document";
        return false;
    }
    return true;
}

std::string serialize_json(const JsonVal &v, bool pretty, int indent)
{
    std::string out;
    out.reserve(256);
    serialize_rec(v, pretty, indent, out);
    if (pretty) out.push_back('\n');
    return out;
}

int write_json_response(const JsonVal &v, char **out_result_json)
{
    if (out_result_json) {
        std::string s = serialize_json(v, false, 0);
        char *buf = static_cast<char *>(std::malloc(s.size() + 1));
        if (!buf) {
            *out_result_json = nullptr;
            return 0;
        }
        std::memcpy(buf, s.c_str(), s.size() + 1);
        *out_result_json = buf;
    }
    return 1;
}

int fail_response(df_diag_list_t *diags, const char *code, const char *file_path,
                  const std::string &msg, char **out_result_json)
{
    df_diag_add(diags, 0, DF_SEV_ERROR, code ? code : "DF_WBMF_ERROR",
                file_path ? file_path : "", 0, msg.c_str());
    JsonVal err = JsonVal::make_obj();
    err.set("ok", JsonVal::make_bool(false));
    err.set("code", JsonVal::make_str(code ? code : "DF_WBMF_ERROR"));
    err.set("error", JsonVal::make_str(msg));
    if (out_result_json) {
        std::string s = serialize_json(err, false, 0);
        char *buf = static_cast<char *>(std::malloc(s.size() + 1));
        if (buf) std::memcpy(buf, s.c_str(), s.size() + 1);
        *out_result_json = buf;
    }
    return 0;
}

/* -------------------------------------------------------------------------
 * ASCII String Helpers
 * ------------------------------------------------------------------------- */

std::string to_lower_ascii(const std::string &s)
{
    std::string r = s;
    for (char &c : r) {
        if (c >= 'A' && c <= 'Z') c = static_cast<char>(c - 'A' + 'a');
    }
    return r;
}

std::string trim_ascii(const std::string &s)
{
    size_t b = 0;
    while (b < s.size() && std::isspace(static_cast<unsigned char>(s[b]))) ++b;
    size_t e = s.size();
    while (e > b && std::isspace(static_cast<unsigned char>(s[e - 1]))) --e;
    return s.substr(b, e - b);
}

bool starts_with_ci(const std::string &s, const char *prefix)
{
    if (!prefix) return false;
    size_t pn = std::strlen(prefix);
    if (s.size() < pn) return false;
    return _strnicmp(s.c_str(), prefix, pn) == 0;
}

bool ends_with_ci(const std::string &s, const char *suffix)
{
    if (!suffix) return false;
    size_t sn = std::strlen(suffix);
    if (s.size() < sn) return false;
    return _stricmp(s.c_str() + (s.size() - sn), suffix) == 0;
}

std::string normalize_slashes(const std::string &p)
{
    std::string r = p;
    for (char &c : r) {
        if (c == '\\') c = '/';
    }
    while (!r.empty() && r.front() == '/') r.erase(r.begin());
    return r;
}

std::string sanitize_stem(const std::string &raw)
{
    std::string s = normalize_slashes(trim_ascii(raw));
    while (!s.empty() && s.back() == '/') s.pop_back();

    static const char *const prefixes[] = {
        ".studio/recipes/materials/",
        ".studio/recipes/fx/",
        ".studio/sources/vectorfields/",
        ".studio/sources/vt/",
        "materials/",
        "effects/",
        "particles/",
        "fx/",
        "virtual-textures/",
        nullptr
    };
    for (int i = 0; prefixes[i]; ++i) {
        if (starts_with_ci(s, prefixes[i])) {
            s = s.substr(std::strlen(prefixes[i]));
            break;
        }
    }

    static const char *const suffixes[] = {
        ".mat.json", ".fx.json", ".decl", ".fga", ".vmtr", ".mega2", ".tga", ".png", ".bimage", nullptr
    };
    for (int i = 0; suffixes[i]; ++i) {
        if (ends_with_ci(s, suffixes[i])) {
            s.resize(s.size() - std::strlen(suffixes[i]));
            break;
        }
    }

    std::string out;
    out.reserve(s.size());
    bool prev_slash = false;
    for (char ch : s) {
        char c = (ch >= 'A' && ch <= 'Z') ? static_cast<char>(ch - 'A' + 'a') : ch;
        if ((c >= 'a' && c <= 'z') || (c >= '0' && c <= '9') || c == '_' || c == '-') {
            out.push_back(c);
            prev_slash = false;
        } else if (c == '/') {
            if (!out.empty() && !prev_slash) {
                out.push_back('/');
                prev_slash = true;
            }
        } else if (c == ' ' || c == '.') {
            out.push_back('_');
            prev_slash = false;
        }
    }
    while (!out.empty() && out.back() == '/') out.pop_back();
    if (out.find("..") != std::string::npos) return "";
    return out;
}

std::string flatten_stem_id(const std::string &stem)
{
    std::string r;
    r.reserve(stem.size());
    for (char c : stem) {
        if ((c >= 'a' && c <= 'z') || (c >= '0' && c <= '9') || c == '_') r.push_back(c);
        else r.push_back('_');
    }
    return r;
}

std::string format_float(double v, int precision)
{
    if (!std::isfinite(v)) v = 0.0;
    char buf[64];
    std::snprintf(buf, sizeof(buf), "%.*f", precision, v);
    return std::string(buf);
}

/* -------------------------------------------------------------------------
 * UTF-8 Win32 Filesystem Helpers
 * ------------------------------------------------------------------------- */

std::wstring utf8_to_wide(const std::string &u8)
{
    if (u8.empty()) return std::wstring();
    int n = MultiByteToWideChar(CP_UTF8, 0, u8.c_str(), static_cast<int>(u8.size()), nullptr, 0);
    if (n <= 0) return std::wstring();
    std::wstring w(static_cast<size_t>(n), L'\0');
    MultiByteToWideChar(CP_UTF8, 0, u8.c_str(), static_cast<int>(u8.size()), &w[0], n);
    return w;
}

std::string wide_to_utf8(const std::wstring &w)
{
    if (w.empty()) return std::string();
    int n = WideCharToMultiByte(CP_UTF8, 0, w.c_str(), static_cast<int>(w.size()), nullptr, 0, nullptr, nullptr);
    if (n <= 0) return std::string();
    std::string u8(static_cast<size_t>(n), '\0');
    WideCharToMultiByte(CP_UTF8, 0, w.c_str(), static_cast<int>(w.size()), &u8[0], n, nullptr, nullptr);
    return u8;
}

std::string join_path(const std::string &dir, const std::string &rel)
{
    if (dir.empty()) return rel;
    if (rel.empty()) return dir;
    std::string d = dir;
    while (!d.empty() && (d.back() == '\\' || d.back() == '/')) d.pop_back();
    std::string r = rel;
    for (char &c : r) {
        if (c == '/') c = '\\';
    }
    while (!r.empty() && r.front() == '\\') r.erase(r.begin());
    return d + "\\" + r;
}

bool ensure_parent_dirs(const std::string &full_path_utf8)
{
    std::wstring w = utf8_to_wide(full_path_utf8);
    if (w.empty()) return false;
    for (wchar_t &c : w) {
        if (c == L'/') c = L'\\';
    }
    size_t start = 0;
    if (w.size() >= 2 && w[1] == L':') start = 3;
    for (size_t i = start; i < w.size(); ++i) {
        if (w[i] == L'\\') {
            std::wstring sub = w.substr(0, i);
            if (!sub.empty()) {
                CreateDirectoryW(sub.c_str(), nullptr);
            }
        }
    }
    return true;
}

bool file_exists(const std::string &full_path_utf8)
{
    std::wstring w = utf8_to_wide(full_path_utf8);
    if (w.empty()) return false;
    DWORD attr = GetFileAttributesW(w.c_str());
    return (attr != INVALID_FILE_ATTRIBUTES) && ((attr & FILE_ATTRIBUTE_DIRECTORY) == 0);
}

bool delete_file_utf8(const std::string &full_path_utf8)
{
    std::wstring w = utf8_to_wide(full_path_utf8);
    if (w.empty()) return false;
    if (GetFileAttributesW(w.c_str()) == INVALID_FILE_ATTRIBUTES) return true;
    return DeleteFileW(w.c_str()) != 0;
}

bool read_file_bytes(const std::string &full_path_utf8, std::vector<uint8_t> &out)
{
    out.clear();
    std::wstring w = utf8_to_wide(full_path_utf8);
    if (w.empty()) return false;
    HANDLE h = CreateFileW(w.c_str(), GENERIC_READ,
                           FILE_SHARE_READ | FILE_SHARE_WRITE | FILE_SHARE_DELETE,
                           nullptr, OPEN_EXISTING, FILE_ATTRIBUTE_NORMAL, nullptr);
    if (h == INVALID_HANDLE_VALUE) return false;
    LARGE_INTEGER sz;
    if (!GetFileSizeEx(h, &sz) || sz.QuadPart < 0 || sz.QuadPart > (1LL << 28)) {
        CloseHandle(h);
        return false;
    }
    size_t total = static_cast<size_t>(sz.QuadPart);
    out.resize(total);
    size_t done = 0;
    while (done < total) {
        DWORD chunk = static_cast<DWORD>(std::min<size_t>(total - done, 1u << 20));
        DWORD got = 0;
        if (!ReadFile(h, out.data() + done, chunk, &got, nullptr) || got == 0) {
            CloseHandle(h);
            out.clear();
            return false;
        }
        done += got;
    }
    CloseHandle(h);
    return true;
}

bool read_file_text(const std::string &full_path_utf8, std::string &out)
{
    std::vector<uint8_t> bytes;
    if (!read_file_bytes(full_path_utf8, bytes)) return false;
    out.assign(reinterpret_cast<const char *>(bytes.data()), bytes.size());
    return true;
}

bool write_file_bytes_atomic(const std::string &full_path_utf8, const void *data, size_t len)
{
    if (!ensure_parent_dirs(full_path_utf8)) return false;
    std::string tmp_path = full_path_utf8 + ".wbmf_tmp";
    std::wstring wtmp = utf8_to_wide(tmp_path);
    std::wstring wdst = utf8_to_wide(full_path_utf8);
    if (wtmp.empty() || wdst.empty()) return false;

    HANDLE h = CreateFileW(wtmp.c_str(), GENERIC_WRITE, 0, nullptr,
                           CREATE_ALWAYS, FILE_ATTRIBUTE_NORMAL, nullptr);
    if (h == INVALID_HANDLE_VALUE) return false;

    const uint8_t *ptr = static_cast<const uint8_t *>(data);
    size_t done = 0;
    while (done < len) {
        DWORD chunk = static_cast<DWORD>(std::min<size_t>(len - done, 1u << 20));
        DWORD wr = 0;
        if (!WriteFile(h, ptr + done, chunk, &wr, nullptr) || wr != chunk) {
            CloseHandle(h);
            DeleteFileW(wtmp.c_str());
            return false;
        }
        done += wr;
    }
    CloseHandle(h);

    if (!MoveFileExW(wtmp.c_str(), wdst.c_str(), MOVEFILE_REPLACE_EXISTING | MOVEFILE_WRITE_THROUGH)) {
        DeleteFileW(wtmp.c_str());
        return false;
    }
    return true;
}

void list_files_recursive(const std::string &base_dir_utf8,
                          const std::string &rel_prefix,
                          const char *ext_ci,
                          std::vector<std::string> &out_rel_paths)
{
    std::wstring wsearch = utf8_to_wide(join_path(base_dir_utf8, "*"));
    if (wsearch.empty()) return;
    WIN32_FIND_DATAW fd;
    HANDLE h = FindFirstFileW(wsearch.c_str(), &fd);
    if (h == INVALID_HANDLE_VALUE) return;
    do {
        if (wcscmp(fd.cFileName, L".") == 0 || wcscmp(fd.cFileName, L"..") == 0) continue;
        std::string name = wide_to_utf8(fd.cFileName);
        if (name.empty()) continue;
        std::string child_rel = rel_prefix.empty() ? name : (rel_prefix + "/" + name);
        std::string child_abs = join_path(base_dir_utf8, name);
        if ((fd.dwFileAttributes & FILE_ATTRIBUTE_DIRECTORY) != 0) {
            list_files_recursive(child_abs, child_rel, ext_ci, out_rel_paths);
        } else {
            if (!ext_ci || ends_with_ci(name, ext_ci)) {
                out_rel_paths.push_back(child_rel);
            }
        }
    } while (FindNextFileW(h, &fd));
    FindClose(h);
    std::sort(out_rel_paths.begin(), out_rel_paths.end());
}

/* -------------------------------------------------------------------------
 * Mod Metadata & Path Resolution
 * ------------------------------------------------------------------------- */

std::string read_mod_salt(const std::string &mod_dir)
{
    std::string mod_json_txt;
    if (read_file_text(join_path(mod_dir, "mod.json"), mod_json_txt)) {
        JsonVal doc;
        if (parse_json(mod_json_txt, doc, nullptr) && doc.kind == J_OBJ) {
            std::string salt = trim_ascii(doc.str("salt", ""));
            if (salt.empty()) salt = trim_ascii(doc.str("id", ""));
            salt = to_lower_ascii(salt);
            if (!salt.empty()) return salt;
        }
    }
    return "mod00001";
}

std::string resolve_source_path(const std::string &mod_dir, const std::string &src_path)
{
    std::string t = trim_ascii(src_path);
    if (t.empty()) return "";
    if (file_exists(t)) return t;
    std::string joined = join_path(mod_dir, t);
    if (file_exists(joined)) return joined;
    return joined;
}

/* -------------------------------------------------------------------------
 * Transactional 3-Way CST Merge + Undo Journal + Co-Edit Bus Writers
 * ------------------------------------------------------------------------- */

/* Collapse multiline numeric vector blocks (e.g. "color2\t{\n\t6.0, 2.5, 0.5, 1.0\n}")
 * produced by CST block re-indentation back onto a single "{ 6.0, 2.5, 0.5, 1.0 }" line
 * so line-oriented look/audit/scene parsers and human authors see canonical vector tuples.
 */
static std::string collapse_numeric_brace_tuples(const std::string &src)
{
    std::string out;
    out.reserve(src.size());
    size_t i = 0;
    const size_t n = src.size();
    bool in_str = false;
    while (i < n) {
        char c = src[i];
        if (in_str) {
            out.push_back(c);
            if (c == '\\' && i + 1 < n) {
                out.push_back(src[++i]);
            } else if (c == '"') {
                in_str = false;
            }
            ++i;
            continue;
        }
        if (c == '"') {
            in_str = true;
            out.push_back(c);
            ++i;
            continue;
        }
        if (c == '/' && i + 1 < n && src[i + 1] == '/') {
            while (i < n && src[i] != '\n') out.push_back(src[i++]);
            continue;
        }
        if (c == '{') {
            size_t j = i + 1;
            bool has_nl = false;
            bool has_digit = false;
            bool pure_numeric_tuple = true;
            while (j < n && src[j] != '}') {
                char tc = src[j];
                if (tc == '\n' || tc == '\r') has_nl = true;
                else if (tc >= '0' && tc <= '9') has_digit = true;
                else if (!(tc == ' ' || tc == '\t' || tc == ',' || tc == '.' ||
                           tc == '-' || tc == '+' || tc == 'e' || tc == 'E')) {
                    pure_numeric_tuple = false;
                    break;
                }
                ++j;
            }
            if (pure_numeric_tuple && has_digit && has_nl && j < n && src[j] == '}') {
                std::string inner;
                bool prev_space = false;
                for (size_t k = i + 1; k < j; ++k) {
                    char ic = src[k];
                    if (ic == ' ' || ic == '\t' || ic == '\r' || ic == '\n') {
                        if (!inner.empty() && !prev_space) {
                            inner.push_back(' ');
                            prev_space = true;
                        }
                    } else {
                        inner.push_back(ic);
                        prev_space = false;
                    }
                }
                if (!inner.empty() && inner.back() == ' ') inner.pop_back();
                out += "{ ";
                out += inner;
                out += " }";
                i = j + 1;
                continue;
            }
        }
        out.push_back(c);
        ++i;
    }
    return out;
}

bool write_cooked_decl_transactional(df_coedit_bus_t *bus,
                                     const std::string &mod_dir,
                                     const std::string &rel_path,
                                     const std::string &cooked_text,
                                     const char *actor_label,
                                     size_t *out_conflicts,
                                     df_diag_list_t *diags)
{
    if (out_conflicts) *out_conflicts = 0;
    std::string norm_rel = normalize_slashes(rel_path);
    std::string full_path = join_path(mod_dir, norm_rel);

    /* 1. Snapshot exact pre-cook disk state before df_ledger_merge_or_write_cooked touches disk. */
    std::vector<uint8_t> prior_bytes;
    bool had_prior = read_file_bytes(full_path, prior_bytes);

    /* 2. Run canonical 3-way CST merge + update .studio/ledger/cook-state.json. */
    int conflicts = 0;
    if (!df_ledger_merge_or_write_cooked(mod_dir.c_str(), norm_rel.c_str(),
                                         cooked_text.c_str(), &conflicts, diags)) {
        return false;
    }
    if (out_conflicts) *out_conflicts = static_cast<size_t>(std::max(conflicts, 0));

    /* 3. Read merged bytes produced by 3-way CST merge and keep numeric vector tuples single-line. */
    std::vector<uint8_t> merged_bytes;
    if (!read_file_bytes(full_path, merged_bytes)) {
        df_diag_add(diags, 0, DF_SEV_ERROR, "DF_WBMF_MERGED_READ_FAILED", norm_rel.c_str(), 0,
                    "Failed reading merged decl output after CST merge.");
        return false;
    }
    {
        std::string merged_str(reinterpret_cast<const char *>(merged_bytes.data()), merged_bytes.size());
        std::string tidy = collapse_numeric_brace_tuples(merged_str);
        merged_bytes.assign(reinterpret_cast<const uint8_t *>(tidy.data()),
                            reinterpret_cast<const uint8_t *>(tidy.data()) + tidy.size());
    }

    /* 4. Restore prior disk state so df_coedit_write_transactional records true prior_bytes in undo.journal. */
    if (had_prior) {
        (void)df_coedit_expect_write(bus, norm_rel.c_str(), prior_bytes.data(), prior_bytes.size());
        (void)write_file_bytes_atomic(full_path, prior_bytes.data(), prior_bytes.size());
    } else {
        (void)delete_file_utf8(full_path);
    }

    /* 5. Commit merged decl transactionally to disk + undo.journal + co-edit bus. */
    if (!df_coedit_write_transactional(bus, mod_dir.c_str(), norm_rel.c_str(),
                                       merged_bytes.data(), merged_bytes.size(),
                                       actor_label ? actor_label : "wb.material_fx", diags)) {
        return false;
    }
    return true;
}

bool write_raw_transactional(df_coedit_bus_t *bus,
                             const std::string &mod_dir,
                             const std::string &rel_path,
                             const void *bytes,
                             size_t len,
                             const char *actor_label,
                             df_diag_list_t *diags)
{
    std::string norm_rel = normalize_slashes(rel_path);
    return df_coedit_write_transactional(bus, mod_dir.c_str(), norm_rel.c_str(),
                                         static_cast<const unsigned char *>(bytes), len,
                                         actor_label ? actor_label : "wb.material_fx", diags) != 0;
}

bool write_sidecar_quiet(df_coedit_bus_t *bus,
                         const std::string &mod_dir,
                         const std::string &rel_path,
                         const void *bytes,
                         size_t len)
{
    std::string norm_rel = normalize_slashes(rel_path);
    (void)df_coedit_expect_write(bus, norm_rel.c_str(),
                                 static_cast<const unsigned char *>(bytes), len);
    return write_file_bytes_atomic(join_path(mod_dir, norm_rel), bytes, len);
}

} /* namespace wbmf */
