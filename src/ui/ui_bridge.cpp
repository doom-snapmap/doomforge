/* ui_bridge.cpp -- C++20 <-> WebView2 JSON RPC bridge for the Doomforge Desktop IDE Shell.
 * Connects Studio Menubar, Mod Switcher, New Mod Dialog (7 templates), Asset Importer,
 * Budget & Engine Pools inspector, comment-preserving CST Code & Property Inspector,
 * 7-Layer Offline Verifier & Lua Co-op Simulator, Quick-Fix auto-repair, AI Proposal
 * Review queue, Live DOOM reload, \\.\pipe\doomforge-studio workspace handoff, the Phase 6
 * df_vscript visual authoring RPCs (catalog, docs, compile, Lua inspector), and the
 * interactive 3D viewport spatial gizmo + timeline frame-scrub RPCs.
 * Pure 7-bit ASCII.
 */
#include "ui_internal.h"
#include "../core/livelink/df_livelink.h"
#include "../episode/df_episode.h"
#include "../workbenches/df_workbenches.h"
#include "../importers/df_importers.h"
#include "../vscript/df_vscript.h"

#include <algorithm>
#include <cctype>
#include <cmath>
#include <cstdio>
#include <cstdlib>
#include <cstring>

extern "C" {
#include "modbundle.h"
#include "modsalt.h"
}

/* -------------------------------------------------------------------------
 * UTF-8 <-> UTF-16 & Filesystem Helpers
 * ------------------------------------------------------------------------- */

std::wstring df_ui_widen(const std::string &utf8)
{
    if (utf8.empty()) return std::wstring();
    int n = MultiByteToWideChar(CP_UTF8, 0, utf8.data(), (int)utf8.size(), nullptr, 0);
    if (n <= 0) return std::wstring();
    std::wstring w((size_t)n, L'\0');
    MultiByteToWideChar(CP_UTF8, 0, utf8.data(), (int)utf8.size(), &w[0], n);
    return w;
}

std::string df_ui_narrow(const std::wstring &wide)
{
    if (wide.empty()) return std::string();
    int n = WideCharToMultiByte(CP_UTF8, 0, wide.data(), (int)wide.size(), nullptr, 0, nullptr, nullptr);
    if (n <= 0) return std::string();
    std::string s((size_t)n, '\0');
    WideCharToMultiByte(CP_UTF8, 0, wide.data(), (int)wide.size(), &s[0], n, nullptr, nullptr);
    return s;
}

static std::wstring to_win_long_wpath(const std::string &abs_utf8)
{
    std::wstring w = df_ui_widen(abs_utf8);
    for (wchar_t &c : w) {
        if (c == L'/') c = L'\\';
    }
    if (w.compare(0, 4, L"\\\\?\\") == 0) return w;
    if (w.size() >= 3 && w[1] == L':' && w[2] == L'\\') return L"\\\\?\\" + w;
    return w;
}

bool df_ui_file_exists(const std::string &abs_path)
{
    if (abs_path.empty()) return false;
    DWORD attr = GetFileAttributesW(to_win_long_wpath(abs_path).c_str());
    return attr != INVALID_FILE_ATTRIBUTES && !(attr & FILE_ATTRIBUTE_DIRECTORY);
}

bool df_ui_dir_exists(const std::string &abs_path)
{
    if (abs_path.empty()) return false;
    DWORD attr = GetFileAttributesW(to_win_long_wpath(abs_path).c_str());
    return attr != INVALID_FILE_ATTRIBUTES && (attr & FILE_ATTRIBUTE_DIRECTORY);
}

bool df_ui_ensure_dir(const std::string &abs_dir)
{
    if (abs_dir.empty()) return false;
    std::string clean = abs_dir;
    for (char &c : clean) if (c == '/') c = '\\';
    while (clean.size() > 3 && clean.back() == '\\') clean.pop_back();
    if (df_ui_dir_exists(clean)) return true;

    for (size_t i = 0; i < clean.size(); i++) {
        if (clean[i] == '\\') {
            if (i == 0 || (i == 2 && clean[1] == ':')) continue;
            std::string sub = clean.substr(0, i);
            if (!df_ui_dir_exists(sub)) {
                CreateDirectoryW(df_ui_widen(sub).c_str(), nullptr);
            }
        }
    }
    if (!df_ui_dir_exists(clean)) {
        CreateDirectoryW(df_ui_widen(clean).c_str(), nullptr);
    }
    return df_ui_dir_exists(clean);
}

static bool ensure_parent_dir(const std::string &abs_file)
{
    std::string clean = abs_file;
    for (char &c : clean) if (c == '/') c = '\\';
    size_t sep = clean.find_last_of('\\');
    if (sep == std::string::npos) return true;
    if (sep == 2 && clean[1] == ':') return true;
    return df_ui_ensure_dir(clean.substr(0, sep));
}

bool df_ui_read_file(const std::string &abs_path, std::vector<uint8_t> &out_bytes)
{
    out_bytes.clear();
    if (abs_path.empty()) return false;
    HANDLE h = CreateFileW(to_win_long_wpath(abs_path).c_str(), GENERIC_READ,
                           FILE_SHARE_READ | FILE_SHARE_WRITE | FILE_SHARE_DELETE,
                           nullptr, OPEN_EXISTING, FILE_ATTRIBUTE_NORMAL, nullptr);
    if (h == INVALID_HANDLE_VALUE) return false;
    LARGE_INTEGER sz;
    if (!GetFileSizeEx(h, &sz) || sz.QuadPart < 0 || sz.QuadPart > (64ll << 20)) {
        CloseHandle(h);
        return false;
    }
    size_t target = (size_t)sz.QuadPart;
    out_bytes.resize(target);
    size_t got_total = 0;
    while (got_total < target) {
        DWORD chunk = (DWORD)std::min<size_t>(target - got_total, 1u << 20);
        DWORD got = 0;
        if (!ReadFile(h, out_bytes.data() + got_total, chunk, &got, nullptr) || got == 0) {
            CloseHandle(h);
            out_bytes.clear();
            return false;
        }
        got_total += (size_t)got;
    }
    CloseHandle(h);
    return true;
}

bool df_ui_read_text_file(const std::string &abs_path, std::string &out_text)
{
    std::vector<uint8_t> bytes;
    if (!df_ui_read_file(abs_path, bytes)) {
        out_text.clear();
        return false;
    }
    out_text.assign(reinterpret_cast<const char *>(bytes.data()), bytes.size());
    return true;
}

bool df_ui_write_file_atomic(const std::string &abs_path, const void *data, size_t len)
{
    if (abs_path.empty()) return false;
    if (!ensure_parent_dir(abs_path)) return false;

    static volatile LONG s_seq = 0;
    LONG seq = InterlockedIncrement(&s_seq);
    char suffix[64];
    snprintf(suffix, sizeof(suffix), ".ui_tmp_%lu_%ld", (unsigned long)GetCurrentProcessId(), (long)seq);
    std::wstring tmp_w = to_win_long_wpath(abs_path + suffix);
    std::wstring dst_w = to_win_long_wpath(abs_path);

    HANDLE h = CreateFileW(tmp_w.c_str(), GENERIC_WRITE, 0, nullptr, CREATE_ALWAYS, FILE_ATTRIBUTE_NORMAL, nullptr);
    if (h == INVALID_HANDLE_VALUE) return false;
    const uint8_t *p = static_cast<const uint8_t *>(data);
    size_t put_total = 0;
    while (put_total < len) {
        DWORD chunk = (DWORD)std::min<size_t>(len - put_total, 1u << 20);
        DWORD put = 0;
        if (!WriteFile(h, p + put_total, chunk, &put, nullptr) || put != chunk) {
            CloseHandle(h);
            DeleteFileW(tmp_w.c_str());
            return false;
        }
        put_total += (size_t)put;
    }
    FlushFileBuffers(h);
    CloseHandle(h);

    for (int attempt = 0; attempt < 5; attempt++) {
        if (MoveFileExW(tmp_w.c_str(), dst_w.c_str(), MOVEFILE_REPLACE_EXISTING)) {
            return true;
        }
        Sleep(5);
    }
    DeleteFileW(tmp_w.c_str());
    return false;
}

bool df_ui_normalize_rel_path(const std::string &in_rel, std::string &out_rel_slash)
{
    out_rel_slash.clear();
    size_t i = 0;
    while (i + 1 < in_rel.size() && in_rel[i] == '.' && (in_rel[i + 1] == '/' || in_rel[i + 1] == '\\')) {
        i += 2;
    }
    if (i >= in_rel.size() || in_rel[i] == '/' || in_rel[i] == '\\') return false;
    if (in_rel.find(':') != std::string::npos) return false;

    std::string norm;
    norm.reserve(in_rel.size());
    for (; i < in_rel.size(); i++) {
        char c = in_rel[i];
        if (c == '\\') c = '/';
        if (c == '/' && !norm.empty() && norm.back() == '/') continue;
        norm.push_back(c);
    }
    while (!norm.empty() && norm.back() == '/') norm.pop_back();
    if (norm.empty()) return false;

    size_t start = 0;
    while (start < norm.size()) {
        size_t slash = norm.find('/', start);
        size_t slen = (slash == std::string::npos) ? (norm.size() - start) : (slash - start);
        if ((slen == 1 && norm[start] == '.') ||
            (slen == 2 && norm[start] == '.' && norm[start + 1] == '.')) {
            return false;
        }
        if (slash == std::string::npos) break;
        start = slash + 1;
    }
    out_rel_slash = norm;
    return true;
}

std::string df_ui_join_path(const std::string &base, const std::string &rel)
{
    std::string b = base;
    for (char &c : b) if (c == '/') c = '\\';
    while (b.size() > 3 && b.back() == '\\') b.pop_back();
    if (rel.empty()) return b;
    std::string r = rel;
    for (char &c : r) if (c == '/') c = '\\';
    while (!r.empty() && r.front() == '\\') r.erase(r.begin());
    return b + "\\" + r;
}

/* -------------------------------------------------------------------------
 * Minimal RFC 8259 JSON Parser & Writer
 * ------------------------------------------------------------------------- */

const DfJVal *DfJVal::get(const char *key) const
{
    if (type != DfJType::Object || !key) return nullptr;
    for (const auto &kv : obj) {
        if (kv.first == key) return &kv.second;
    }
    return nullptr;
}

std::string DfJVal::str(const char *key, const char *def_val) const
{
    const DfJVal *v = get(key);
    if (v && v->type == DfJType::String) return v->sval;
    return def_val ? std::string(def_val) : std::string();
}

int DfJVal::integer(const char *key, int def_val) const
{
    const DfJVal *v = get(key);
    if (v && v->type == DfJType::Number) return (int)v->nval;
    if (v && v->type == DfJType::Bool) return v->bval ? 1 : 0;
    return def_val;
}

double DfJVal::number(const char *key, double def_val) const
{
    const DfJVal *v = get(key);
    if (v && v->type == DfJType::Number) return v->nval;
    return def_val;
}

bool DfJVal::boolean(const char *key, bool def_val) const
{
    const DfJVal *v = get(key);
    if (v && v->type == DfJType::Bool) return v->bval;
    if (v && v->type == DfJType::Number) return v->nval != 0.0;
    return def_val;
}

namespace {

struct JParser {
    const char *s;
    size_t n;
    size_t p;

    void skip_ws() {
        while (p < n && (s[p] == ' ' || s[p] == '\t' || s[p] == '\r' || s[p] == '\n')) p++;
    }

    static void append_utf8_cp(std::string &out, uint32_t cp) {
        if (cp <= 0x7Fu) {
            out.push_back((char)cp);
        } else if (cp <= 0x7FFu) {
            out.push_back((char)(0xC0u | (cp >> 6)));
            out.push_back((char)(0x80u | (cp & 0x3Fu)));
        } else if (cp <= 0xFFFFu) {
            out.push_back((char)(0xE0u | (cp >> 12)));
            out.push_back((char)(0x80u | ((cp >> 6) & 0x3Fu)));
            out.push_back((char)(0x80u | (cp & 0x3Fu)));
        } else {
            out.push_back((char)(0xF0u | (cp >> 18)));
            out.push_back((char)(0x80u | ((cp >> 12) & 0x3Fu)));
            out.push_back((char)(0x80u | ((cp >> 6) & 0x3Fu)));
            out.push_back((char)(0x80u | (cp & 0x3Fu)));
        }
    }

    bool parse_str(std::string &out) {
        out.clear();
        if (p >= n || s[p] != '"') return false;
        p++;
        while (p < n) {
            char c = s[p++];
            if (c == '"') return true;
            if (c == '\\') {
                if (p >= n) return false;
                char e = s[p++];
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
                    if (p + 4 > n) return false;
                    char hex[5] = {s[p], s[p + 1], s[p + 2], s[p + 3], 0};
                    uint32_t cp = (uint32_t)strtoul(hex, nullptr, 16);
                    p += 4;
                    if (cp >= 0xD800u && cp <= 0xDBFFu && p + 6 <= n && s[p] == '\\' && s[p + 1] == 'u') {
                        char hex2[5] = {s[p + 2], s[p + 3], s[p + 4], s[p + 5], 0};
                        uint32_t lo = (uint32_t)strtoul(hex2, nullptr, 16);
                        if (lo >= 0xDC00u && lo <= 0xDFFFu) {
                            cp = 0x10000u + (((cp - 0xD800u) << 10) | (lo - 0xDC00u));
                            p += 6;
                        }
                    }
                    append_utf8_cp(out, cp);
                    break;
                }
                default: out.push_back(e); break;
                }
            } else {
                out.push_back(c);
            }
        }
        return false;
    }

    bool parse_val(DfJVal &out, int depth) {
        if (depth > 64) return false;
        skip_ws();
        if (p >= n) return false;
        char c = s[p];
        if (c == '"') {
            out.type = DfJType::String;
            return parse_str(out.sval);
        }
        if (c == '{') {
            out.type = DfJType::Object;
            out.obj.clear();
            p++;
            skip_ws();
            if (p < n && s[p] == '}') { p++; return true; }
            for (;;) {
                skip_ws();
                std::string k;
                if (!parse_str(k)) return false;
                skip_ws();
                if (p >= n || s[p] != ':') return false;
                p++;
                DfJVal child;
                if (!parse_val(child, depth + 1)) return false;
                out.obj.emplace_back(std::move(k), std::move(child));
                skip_ws();
                if (p < n && s[p] == ',') { p++; continue; }
                if (p < n && s[p] == '}') { p++; return true; }
                return false;
            }
        }
        if (c == '[') {
            out.type = DfJType::Array;
            out.arr.clear();
            p++;
            skip_ws();
            if (p < n && s[p] == ']') { p++; return true; }
            for (;;) {
                DfJVal elem;
                if (!parse_val(elem, depth + 1)) return false;
                out.arr.push_back(std::move(elem));
                skip_ws();
                if (p < n && s[p] == ',') { p++; continue; }
                if (p < n && s[p] == ']') { p++; return true; }
                return false;
            }
        }
        if (c == 't' && p + 4 <= n && memcmp(s + p, "true", 4) == 0) {
            out.type = DfJType::Bool; out.bval = true; p += 4; return true;
        }
        if (c == 'f' && p + 5 <= n && memcmp(s + p, "false", 5) == 0) {
            out.type = DfJType::Bool; out.bval = false; p += 5; return true;
        }
        if (c == 'n' && p + 4 <= n && memcmp(s + p, "null", 4) == 0) {
            out.type = DfJType::Null; p += 4; return true;
        }
        if (c == '-' || (c >= '0' && c <= '9')) {
            char *endp = nullptr;
            double v = strtod(s + p, &endp);
            if (!endp || endp == s + p) return false;
            out.type = DfJType::Number;
            out.nval = v;
            p = (size_t)(endp - s);
            return true;
        }
        return false;
    }
};

} /* namespace */

bool df_ui_json_parse(const std::string &text, DfJVal &out_root)
{
    JParser jp{text.c_str(), text.size(), 0};
    if (!jp.parse_val(out_root, 0)) return false;
    jp.skip_ws();
    return jp.p == jp.n;
}

void DfJWriter::i64(long long v)
{
    char tmp[32];
    snprintf(tmp, sizeof(tmp), "%lld", v);
    buf += tmp;
}

void DfJWriter::u64(unsigned long long v)
{
    char tmp[32];
    snprintf(tmp, sizeof(tmp), "%llu", v);
    buf += tmp;
}

void DfJWriter::f64(double v)
{
    if (!std::isfinite(v)) {
        buf += "0";
        return;
    }
    char tmp[48];
    snprintf(tmp, sizeof(tmp), "%.3f", v);
    buf += tmp;
}

void DfJWriter::str(const std::string &s)
{
    buf.push_back('"');
    for (unsigned char c : s) {
        switch (c) {
        case '"': buf += "\\\""; break;
        case '\\': buf += "\\\\"; break;
        case '\n': buf += "\\n"; break;
        case '\r': buf += "\\r"; break;
        case '\t': buf += "\\t"; break;
        case '\b': buf += "\\b"; break;
        case '\f': buf += "\\f"; break;
        default:
            if (c < 0x20) {
                char tmp[8];
                snprintf(tmp, sizeof(tmp), "\\u%04x", (unsigned)c);
                buf += tmp;
            } else {
                buf.push_back((char)c);
            }
            break;
        }
    }
    buf.push_back('"');
}

/* -------------------------------------------------------------------------
 * Starter Templates, Project Tree, Base64, CST Field Extraction & Fixes
 * ------------------------------------------------------------------------- */

namespace {

struct StarterTemplate {
    const char *name;
    const char *title;
    const char *summary;
};

static const StarterTemplate kTemplates[7] = {
    { "empty",  "Empty Mod",              "Minimal mod workspace with scripts/main.lua and authoring sidecar" },
    { "enemy",  "Custom Actor / Demon",   "Placeable Toybox character or enemy (entities/, meshes/, materials/, scripts/)" },
    { "weapon", "Custom Weapon",          "First-person weapon with hands alignment, sights, and co-op ammo setup" },
    { "module", "Custom Room / World",    "SnapMap room module with collision, AI navigation, acoustics, and lighting" },
    { "hud",    "Visor HUD & UI",         "Custom player visor HUD layout, reticles, fonts, and interactive screens" },
    { "skin",   "Player Armor Skin",      "Multiplayer and co-op player skin mapped to the 91-joint player rig" },
    { "prop",   "Placeable Prop",         "Static or breakable Toybox prop with custom mesh and collision" }
};

static const char *kAuditLayerNames[7] = {
    "Rule-46 Packaging & Salt",
    "idTypeInfo & Decl Grammars",
    "Binary Codecs & Rig Closure",
    "7-Mode Serving & Collisions",
    "Skeletal Lua 5.4 Solo Runtime",
    "2-Peer Co-op Chaos & Wire 0x32",
    "SnapMap 5-Meter Budget & VK/GL"
};

struct ProjectFileEntry {
    std::string rel_path;
    uint64_t size;
    std::string category;
};

static bool ends_with_ci(const std::string &s, const char *suf)
{
    size_t sl = strlen(suf);
    if (s.size() < sl) return false;
    return _stricmp(s.c_str() + s.size() - sl, suf) == 0;
}

static std::string classify_file_category(const std::string &rel)
{
    if (_strnicmp(rel.c_str(), ".studio/sources/", 16) == 0) return "source";
    if (_strnicmp(rel.c_str(), ".studio/recipes/", 16) == 0) return "recipe";
    if (ends_with_ci(rel, ".decl")) return "decl";
    if (ends_with_ci(rel, ".lua")) return "lua";
    if (ends_with_ci(rel, ".json")) return "json";
    if (ends_with_ci(rel, ".bmodel") || ends_with_ci(rel, ".bmd6model") ||
        ends_with_ci(rel, ".bmd6skl") || ends_with_ci(rel, ".bmd6anim") ||
        ends_with_ci(rel, ".dmodel") || ends_with_ci(rel, ".pmodel")) return "model";
    if (ends_with_ci(rel, ".bimage") || ends_with_ci(rel, ".mega2") ||
        ends_with_ci(rel, ".png") || ends_with_ci(rel, ".tga")) return "image";
    if (ends_with_ci(rel, ".bnk") || ends_with_ci(rel, ".wem") || ends_with_ci(rel, ".wav")) return "audio";
    if (ends_with_ci(rel, ".bcm") || ends_with_ci(rel, ".sbsp") ||
        ends_with_ci(rel, ".ambientsh") || rel.find(".baas_") != std::string::npos) return "world";
    if (ends_with_ci(rel, ".bswf")) return "swf";
    return "other";
}

static bool is_text_editable_file(const std::string &rel, const std::vector<uint8_t> &bytes)
{
    if (ends_with_ci(rel, ".decl") || ends_with_ci(rel, ".lua") ||
        ends_with_ci(rel, ".json") || ends_with_ci(rel, ".md") ||
        ends_with_ci(rel, ".txt") || ends_with_ci(rel, ".cfg") ||
        ends_with_ci(rel, ".gitignore") || ends_with_ci(rel, ".fgd") ||
        ends_with_ci(rel, ".obj") || ends_with_ci(rel, ".map")) {
        return true;
    }
    if (bytes.size() > 262144) return false;
    for (size_t i = 0; i < std::min<size_t>(bytes.size(), 2048); i++) {
        if (bytes[i] == 0) return false;
    }
    return !bytes.empty();
}

/* Walks mod_dir showing .studio/sources/ and .studio/recipes/ while hiding .studio/ledger/ and .studio/local/ */
static void scan_project_dir_rec(const std::string &abs_dir, const std::string &rel_prefix,
                                 int depth, std::vector<ProjectFileEntry> &out)
{
    if (depth > 16 || out.size() > 4000) return;
    std::wstring pat = to_win_long_wpath(abs_dir + "\\*");
    WIN32_FIND_DATAW fd;
    HANDLE h = FindFirstFileW(pat.c_str(), &fd);
    if (h == INVALID_HANDLE_VALUE) return;

    do {
        if (wcscmp(fd.cFileName, L".") == 0 || wcscmp(fd.cFileName, L"..") == 0) continue;
        std::string name = df_ui_narrow(fd.cFileName);
        if (name.empty()) continue;
        if (name.find(".df_tmp_") != std::string::npos || name.find(".ui_tmp_") != std::string::npos) continue;

        std::string child_rel = rel_prefix.empty() ? name : (rel_prefix + "/" + name);
        std::string child_abs = abs_dir + "\\" + name;

        if (fd.dwFileAttributes & FILE_ATTRIBUTE_DIRECTORY) {
            if (depth == 0) {
                if (_stricmp(name.c_str(), ".git") == 0 ||
                    _stricmp(name.c_str(), ".build") == 0 ||
                    _stricmp(name.c_str(), ".builds") == 0 ||
                    _stricmp(name.c_str(), "__pycache__") == 0) {
                    continue;
                }
            }
            if (_stricmp(child_rel.c_str(), ".studio/ledger") == 0 ||
                _stricmp(child_rel.c_str(), ".studio/local") == 0) {
                continue;
            }
            scan_project_dir_rec(child_abs, child_rel, depth + 1, out);
        } else {
            uint64_t sz = ((uint64_t)fd.nFileSizeHigh << 32) | (uint64_t)fd.nFileSizeLow;
            out.push_back({child_rel, sz, classify_file_category(child_rel)});
        }
    } while (FindNextFileW(h, &fd));
    FindClose(h);
}

static void scan_project_files(const std::string &mod_dir, std::vector<ProjectFileEntry> &out)
{
    out.clear();
    if (mod_dir.empty() || !df_ui_dir_exists(mod_dir)) return;
    scan_project_dir_rec(mod_dir, "", 0, out);
    std::sort(out.begin(), out.end(), [](const ProjectFileEntry &a, const ProjectFileEntry &b) {
        return _stricmp(a.rel_path.c_str(), b.rel_path.c_str()) < 0;
    });
}

static bool probe_livelink_pipe(std::string &out_pipe_name)
{
    out_pipe_name.clear();
    WIN32_FIND_DATAA fd;
    HANDLE h = FindFirstFileA("\\\\.\\pipe\\snapmap-plus-livelink*", &fd);
    if (h == INVALID_HANDLE_VALUE) return false;
    out_pipe_name = std::string("\\\\.\\pipe\\") + fd.cFileName;
    FindClose(h);
    return true;
}

static bool decode_base64(const std::string &b64, std::vector<uint8_t> &out)
{
    out.clear();
    static const int8_t lut[256] = {
        -1,-1,-1,-1,-1,-1,-1,-1,-1,-1,-1,-1,-1,-1,-1,-1,-1,-1,-1,-1,-1,-1,-1,-1,-1,-1,-1,-1,-1,-1,-1,-1,
        -1,-1,-1,-1,-1,-1,-1,-1,-1,-1,-1,62,-1,-1,-1,63,52,53,54,55,56,57,58,59,60,61,-1,-1,-1,-2,-1,-1,
        -1, 0, 1, 2, 3, 4, 5, 6, 7, 8, 9,10,11,12,13,14,15,16,17,18,19,20,21,22,23,24,25,-1,-1,-1,-1,-1,
        -1,26,27,28,29,30,31,32,33,34,35,36,37,38,39,40,41,42,43,44,45,46,47,48,49,50,51,-1,-1,-1,-1,-1,
        -1,-1,-1,-1,-1,-1,-1,-1,-1,-1,-1,-1,-1,-1,-1,-1,-1,-1,-1,-1,-1,-1,-1,-1,-1,-1,-1,-1,-1,-1,-1,-1,
        -1,-1,-1,-1,-1,-1,-1,-1,-1,-1,-1,-1,-1,-1,-1,-1,-1,-1,-1,-1,-1,-1,-1,-1,-1,-1,-1,-1,-1,-1,-1,-1,
        -1,-1,-1,-1,-1,-1,-1,-1,-1,-1,-1,-1,-1,-1,-1,-1,-1,-1,-1,-1,-1,-1,-1,-1,-1,-1,-1,-1,-1,-1,-1,-1,
        -1,-1,-1,-1,-1,-1,-1,-1,-1,-1,-1,-1,-1,-1,-1,-1,-1,-1,-1,-1,-1,-1,-1,-1,-1,-1,-1,-1,-1,-1,-1,-1
    };
    uint32_t acc = 0;
    int bits = 0;
    for (unsigned char c : b64) {
        int8_t d = lut[c];
        if (d == -1) continue;
        if (d == -2) break;
        acc = (acc << 6) | (uint32_t)d;
        bits += 6;
        if (bits >= 8) {
            bits -= 8;
            out.push_back((uint8_t)((acc >> bits) & 0xFFu));
        }
    }
    return true;
}

struct CstFieldPreview {
    std::string key;
    std::string value;
    std::string kind; /* "string", "number", "bool" */
};

/* Discover scalar CST keys from a .decl or .json document so the Typed Property Inspector
 * automatically surfaces editable rows while writing back via df_cst_set_value! */
static void extract_cst_inspector_fields(const std::string &rel_path, const std::string &text,
                                         std::vector<CstFieldPreview> &out_fields)
{
    out_fields.clear();
    df_diag_list_t diags;
    df_diag_list_init(&diags);
    df_cst_doc_t *doc = nullptr;
    df_cst_format_t fmt = ends_with_ci(rel_path, ".json") ? DF_CST_FMT_JSON : DF_CST_FMT_DECL;
    if (!df_cst_parse_as(text.c_str(), fmt, &doc, &diags) || !doc) {
        df_diag_list_free(&diags);
        return;
    }

    /* Probe candidate keys: well-known Rule-46 / mod.json keys + scanned identifiers from text */
    std::vector<std::string> candidates = {
        "name", "author", "version", "description", "snapmap-plus.salt", "snapmap-plus.format",
        "type", "inherit", "standin", "toybox", "collision", "script", "icon",
        "stageprogram", "alphatest", "twosided", "layer1", "color2", "baseglow",
        "edit.renderMemoryKB", "edit.collisionMemoryKB", "edit.renderModelInfo.scale"
    };

    /* Also scan lines for top-level `key = val` or `key val` identifiers */
    size_t pos = 0;
    int brace_depth = 0;
    while (pos < text.size() && candidates.size() < 64) {
        size_t eol = text.find('\n', pos);
        if (eol == std::string::npos) eol = text.size();
        std::string line = text.substr(pos, eol - pos);
        pos = eol + 1;

        size_t i = 0;
        while (i < line.size() && (line[i] == ' ' || line[i] == '\t')) i++;
        if (i < line.size() && line[i] == '/' && i + 1 < line.size() && line[i + 1] == '/') continue;

        /* Extract leading key identifier at depth 0 or 1 */
        if (brace_depth <= 1 && i < line.size()) {
            std::string k;
            if (line[i] == '"') {
                size_t q = line.find('"', i + 1);
                if (q != std::string::npos) k = line.substr(i + 1, q - i - 1);
            } else if (std::isalpha((unsigned char)line[i]) || line[i] == '_') {
                size_t s = i;
                while (i < line.size() && (std::isalnum((unsigned char)line[i]) || line[i] == '_' || line[i] == '-')) i++;
                k = line.substr(s, i - s);
            }
            if (!k.empty() && k.size() < 64) {
                if (std::find(candidates.begin(), candidates.end(), k) == candidates.end()) {
                    candidates.push_back(k);
                }
            }
        }
        for (char ch : line) {
            if (ch == '{') brace_depth++;
            else if (ch == '}' && brace_depth > 0) brace_depth--;
        }
    }

    for (const std::string &k : candidates) {
        char *val = df_cst_get_value(doc, k.c_str());
        if (!val) continue;
        std::string v(val);
        free(val);

        std::string kind = "string";
        if (v == "true" || v == "false" || v == "yes" || v == "no") {
            kind = "bool";
        } else if (!v.empty()) {
            char *endp = nullptr;
            (void)strtod(v.c_str(), &endp);
            if (endp && *endp == '\0') kind = "number";
        }
        out_fields.push_back({k, v, kind});
        if (out_fields.size() >= 32) break;
    }

    df_cst_free(doc);
    df_diag_list_free(&diags);
}

static void write_scaffold_if_missing(const std::string &mod_dir, const std::string &rel, const std::string &content)
{
    std::string full = df_ui_join_path(mod_dir, rel);
    if (!df_ui_file_exists(full)) {
        df_ui_write_file_atomic(full, content.data(), content.size());
    }
}

static std::string sanitize_decl_str(const std::string &in)
{
    std::string out;
    for (char c : in) {
        if (c == '"' || c == '\\') { out.push_back('\\'); out.push_back(c); }
        else if (c != '\r' && c != '\n') out.push_back(c);
    }
    return out;
}

static bool scaffold_template_files(const std::string &mod_dir, const std::string &title,
                                    const std::string &author, const std::string &tpl)
{
    DfJWriter pjw;
    pjw.raw("{\n  \"schema\": 1,\n  \"template\": ");
    pjw.str(tpl);
    pjw.raw(",\n  \"name\": ");
    pjw.str(title);
    pjw.raw(",\n  \"author\": ");
    pjw.str(author);
    pjw.raw("\n}\n");
    write_scaffold_if_missing(mod_dir, ".studio/project.json", pjw.buf);
    write_scaffold_if_missing(mod_dir, ".gitignore", ".build/\n.studio/local/\n");

    df_ui_ensure_dir(df_ui_join_path(mod_dir, "scripts"));
    std::string safe_t = sanitize_decl_str(title);

    if (_stricmp(tpl.c_str(), "enemy") == 0) {
        df_ui_ensure_dir(df_ui_join_path(mod_dir, "entities"));
        df_ui_ensure_dir(df_ui_join_path(mod_dir, "materials"));
        df_ui_ensure_dir(df_ui_join_path(mod_dir, "meshes"));
        df_ui_ensure_dir(df_ui_join_path(mod_dir, "animations"));
        write_scaffold_if_missing(mod_dir, "entities/enemy.decl",
            "// Placeable SnapMap Demon declaration\n{\n    type enemy\n    name \"" + safe_t + "\"\n    standin imp\n    toybox yes\n}\n");
    } else if (_stricmp(tpl.c_str(), "weapon") == 0) {
        df_ui_ensure_dir(df_ui_join_path(mod_dir, "entities"));
        df_ui_ensure_dir(df_ui_join_path(mod_dir, "materials"));
        df_ui_ensure_dir(df_ui_join_path(mod_dir, "meshes"));
        df_ui_ensure_dir(df_ui_join_path(mod_dir, "animations"));
        write_scaffold_if_missing(mod_dir, "entities/weapon.decl",
            "// Custom first-person weapon declaration\n{\n    type weapon\n    name \"" + safe_t + "\"\n}\n");
    } else if (_stricmp(tpl.c_str(), "prop") == 0) {
        df_ui_ensure_dir(df_ui_join_path(mod_dir, "entities"));
        df_ui_ensure_dir(df_ui_join_path(mod_dir, "materials"));
        df_ui_ensure_dir(df_ui_join_path(mod_dir, "meshes"));
        df_ui_ensure_dir(df_ui_join_path(mod_dir, "collision"));
        write_scaffold_if_missing(mod_dir, "entities/prop.decl",
            "// Placeable Toybox prop declaration\n{\n    type prop\n    name \"" + safe_t + "\"\n    collision yes\n}\n");
    } else if (_stricmp(tpl.c_str(), "module") == 0) {
        df_ui_ensure_dir(df_ui_join_path(mod_dir, "map-modules"));
        df_ui_ensure_dir(df_ui_join_path(mod_dir, "decls/snapmoduleinfo"));
        df_ui_ensure_dir(df_ui_join_path(mod_dir, "materials"));
        df_ui_ensure_dir(df_ui_join_path(mod_dir, "meshes"));
        df_ui_ensure_dir(df_ui_join_path(mod_dir, ".studio/sources/rooms"));
    } else if (_stricmp(tpl.c_str(), "hud") == 0) {
        df_ui_ensure_dir(df_ui_join_path(mod_dir, "player/huds"));
        df_ui_ensure_dir(df_ui_join_path(mod_dir, "movies"));
        df_ui_ensure_dir(df_ui_join_path(mod_dir, "images"));
        df_ui_ensure_dir(df_ui_join_path(mod_dir, "materials"));
        df_ui_ensure_dir(df_ui_join_path(mod_dir, ".studio/sources/ui"));
        write_scaffold_if_missing(mod_dir, "player/huds/hud.decl",
            "// Custom player visor HUD declaration\n{\n    type hud\n    name \"" + safe_t + "\"\n    script \"scripts/main.lua\"\n}\n");
    } else if (_stricmp(tpl.c_str(), "skin") == 0) {
        df_ui_ensure_dir(df_ui_join_path(mod_dir, "player/skins"));
        df_ui_ensure_dir(df_ui_join_path(mod_dir, "meshes"));
        df_ui_ensure_dir(df_ui_join_path(mod_dir, "materials"));
        df_ui_ensure_dir(df_ui_join_path(mod_dir, "images"));
    } else {
        df_ui_ensure_dir(df_ui_join_path(mod_dir, "entities"));
        df_ui_ensure_dir(df_ui_join_path(mod_dir, "materials"));
        df_ui_ensure_dir(df_ui_join_path(mod_dir, "meshes"));
    }
    write_scaffold_if_missing(mod_dir, "scripts/main.lua", "api = 1\n\nlocal M = {}\nreturn M\n");
    return true;
}

/* Transactional deterministic single-diagnostic repair matching src/audit/audit_scan.c */
static bool apply_single_diag_fix(DfUiApp *app, const df_diag_t &d, df_diag_list_t *out_diags)
{
    if (!app || app->active_mod_dir.empty() || !d.has_fix || !d.fix.kind || !d.fix.target_path || !d.fix.target_path[0]) {
        return false;
    }
    std::string rel_slash;
    if (!df_ui_normalize_rel_path(d.fix.target_path, rel_slash)) return false;
    std::string rel_win = rel_slash;
    for (char &c : rel_win) if (c == '/') c = '\\';

    std::string full = df_ui_join_path(app->active_mod_dir, rel_win);
    std::string txt;
    if (!df_ui_read_text_file(full, txt)) return false;

    const char *kind = d.fix.kind;
    const char *sel = d.fix.selector ? d.fix.selector : "";
    const char *rep = d.fix.replacement ? d.fix.replacement : "";
    std::string out_txt;
    bool modified = false;

    if (strcmp(kind, "fix_mod_salt") == 0) {
        char salt[SH_SALT_LEN + 1] = {0};
        if (rep[0] && sh_salt_valid(rep, strlen(rep))) {
            memcpy(salt, rep, SH_SALT_LEN + 1);
        } else if (!sh_salt_generate(salt)) {
            memcpy(salt, "dfmod001", SH_SALT_LEN + 1);
        }
        size_t new_len = 0;
        char *patched = sh_mb_salt_modjson(txt.c_str(), txt.size(), sel[0] ? sel : nullptr, salt, &new_len);
        if (patched) {
            out_txt.assign(patched, new_len);
            free(patched);
            modified = true;
        } else {
            char fresh[512];
            int n = snprintf(fresh, sizeof(fresh),
                             "{\n  \"name\": \"Repaired Mod\",\n"
                             "  \"snapmap-plus\": {\n    \"format\": 2,\n    \"salt\": \"%s\"\n  }\n}\n",
                             salt);
            if (n > 0) {
                out_txt.assign(fresh, (size_t)n);
                modified = true;
            }
        }
    } else if (strcmp(kind, "prepend_text") == 0 && rep[0]) {
        size_t plen = strlen(rep);
        if (txt.size() < plen || memcmp(txt.data(), rep, plen) != 0) {
            out_txt = std::string(rep) + txt;
            modified = true;
        }
    } else if (strcmp(kind, "insert_before_closing_brace") == 0 && rep[0]) {
        if (txt.find(rep) == std::string::npos) {
            size_t bpos = txt.rfind('}');
            if (bpos != std::string::npos) {
                out_txt = txt.substr(0, bpos) + rep + txt.substr(bpos);
                modified = true;
            }
        }
    } else if (strcmp(kind, "replace_substring") == 0 && sel[0]) {
        size_t hit = txt.find(sel);
        if (hit != std::string::npos) {
            out_txt = txt.substr(0, hit) + rep + txt.substr(hit + strlen(sel));
            modified = true;
        }
    } else if ((strcmp(kind, "patch_decl") == 0 || strcmp(kind, "cst_set") == 0) && sel[0]) {
        df_cst_doc_t *doc = nullptr;
        if (df_cst_parse(txt.c_str(), &doc, out_diags) && doc) {
            if (df_cst_set_value(doc, sel, rep, out_diags)) {
                size_t slen = 0;
                char *ser = df_cst_serialize(doc, &slen);
                if (ser) {
                    out_txt.assign(ser, slen);
                    free(ser);
                    modified = true;
                }
            }
            df_cst_free(doc);
        }
    }

    if (!modified) return false;

    return df_coedit_write_transactional(app->bus, app->active_mod_dir.c_str(), rel_win.c_str(),
                                         reinterpret_cast<const unsigned char *>(out_txt.data()),
                                         out_txt.size(), "ide-quickfix", out_diags) != 0;
}

static void append_project_snapshot_fields(DfUiApp *app, DfJWriter &jw)
{
    std::string mod_name = "No Project Open";
    std::string mod_author;
    std::string mod_version;
    std::string mod_salt;
    std::string mod_tpl = "custom";

    if (!app->active_mod_dir.empty()) {
        std::string mj_txt;
        if (df_ui_read_text_file(df_ui_join_path(app->active_mod_dir, "mod.json"), mj_txt)) {
            DfJVal mj;
            if (df_ui_json_parse(mj_txt, mj)) {
                mod_name = mj.str("name", "Untitled Mod");
                mod_author = mj.str("author", "");
                mod_version = mj.str("version", "0.1.0");
                const DfJVal *sp = mj.get("snapmap-plus");
                if (sp) mod_salt = sp->str("salt", "");
            }
        } else {
            size_t slash = app->active_mod_dir.find_last_of("\\/");
            mod_name = (slash == std::string::npos) ? app->active_mod_dir : app->active_mod_dir.substr(slash + 1);
        }
        std::string pj_txt;
        if (df_ui_read_text_file(df_ui_join_path(app->active_mod_dir, ".studio\\project.json"), pj_txt)) {
            DfJVal pj;
            if (df_ui_json_parse(pj_txt, pj)) {
                mod_tpl = pj.str("template", "custom");
            }
        }
    }

    size_t undo_cnt = 0;
    if (!app->active_mod_dir.empty()) {
        df_undo_count(app->active_mod_dir.c_str(), &undo_cnt);
    }

    std::vector<ProjectFileEntry> files;
    scan_project_files(app->active_mod_dir, files);

    jw.key("modDir"); jw.str(app->active_mod_dir); jw.ch(',');
    jw.key("modName"); jw.str(mod_name); jw.ch(',');
    jw.key("modAuthor"); jw.str(mod_author); jw.ch(',');
    jw.key("modVersion"); jw.str(mod_version); jw.ch(',');
    jw.key("modSalt"); jw.str(mod_salt); jw.ch(',');
    jw.key("modTemplate"); jw.str(mod_tpl); jw.ch(',');
    jw.key("undoCount"); jw.u64((unsigned long long)undo_cnt); jw.ch(',');
    jw.key("files"); jw.ch('[');
    for (size_t i = 0; i < files.size(); i++) {
        if (i > 0) jw.ch(',');
        jw.ch('{');
        jw.key("path"); jw.str(files[i].rel_path); jw.ch(',');
        jw.key("size"); jw.u64(files[i].size); jw.ch(',');
        jw.key("category"); jw.str(files[i].category);
        jw.ch('}');
    }
    jw.ch(']');
}

static void append_installed_mods_array(const std::string &mods_root, DfJWriter &jw)
{
    jw.ch('[');
    if (!mods_root.empty() && df_ui_dir_exists(mods_root)) {
        std::wstring pat = to_win_long_wpath(mods_root + "\\*");
        WIN32_FIND_DATAW fd;
        HANDLE h = FindFirstFileW(pat.c_str(), &fd);
        bool first = true;
        if (h != INVALID_HANDLE_VALUE) {
            int count = 0;
            do {
                if (!(fd.dwFileAttributes & FILE_ATTRIBUTE_DIRECTORY)) continue;
                if (fd.cFileName[0] == L'.') continue;
                std::string folder = df_ui_narrow(fd.cFileName);
                std::string dir = df_ui_join_path(mods_root, folder);
                std::string mj_path = df_ui_join_path(dir, "mod.json");
                if (!df_ui_file_exists(mj_path)) continue;
                std::string title = folder;
                std::string salt;
                std::string mj_txt;
                if (df_ui_read_text_file(mj_path, mj_txt)) {
                    DfJVal mj;
                    if (df_ui_json_parse(mj_txt, mj)) {
                        std::string n = mj.str("name", "");
                        if (!n.empty()) title = n;
                        const DfJVal *sp = mj.get("snapmap-plus");
                        if (sp) salt = sp->str("salt", "");
                    }
                }
                if (!first) jw.ch(',');
                first = false;
                jw.ch('{');
                jw.key("folder"); jw.str(folder); jw.ch(',');
                jw.key("dir"); jw.str(dir); jw.ch(',');
                jw.key("name"); jw.str(title); jw.ch(',');
                jw.key("salt"); jw.str(salt);
                jw.ch('}');
                if (++count >= 80) break;
            } while (FindNextFileW(h, &fd));
            FindClose(h);
        }
    }
    jw.ch(']');
}

/* Non-blocking message-mode \\.\pipe\doomforge-studio listener for Snapmap+ "Open in Doomforge".
 * Fails silently if another Doomforge instance already holds the pipe. */
static constexpr const wchar_t *kStudioPipeName = L"\\\\.\\pipe\\doomforge-studio";

static void init_studio_pipe(DfUiApp *app)
{
    if (!app) return;
    app->studio_pipes[0] = INVALID_HANDLE_VALUE;
    app->studio_pipes[1] = INVALID_HANDLE_VALUE;
    app->studio_pipe_listening = false;

    HANDLE h0 = CreateNamedPipeW(
        kStudioPipeName,
        PIPE_ACCESS_INBOUND | FILE_FLAG_FIRST_PIPE_INSTANCE,
        PIPE_TYPE_MESSAGE | PIPE_READMODE_MESSAGE | PIPE_NOWAIT,
        2, 0, 16384, 0, nullptr);
    if (h0 == INVALID_HANDLE_VALUE) {
        return; /* Another instance already holds \\.\pipe\doomforge-studio */
    }
    app->studio_pipes[0] = h0;
    app->studio_pipe_listening = true;

    HANDLE h1 = CreateNamedPipeW(
        kStudioPipeName,
        PIPE_ACCESS_INBOUND,
        PIPE_TYPE_MESSAGE | PIPE_READMODE_MESSAGE | PIPE_NOWAIT,
        2, 0, 16384, 0, nullptr);
    app->studio_pipes[1] = h1;
}

static void shutdown_studio_pipe(DfUiApp *app)
{
    if (!app) return;
    for (int i = 0; i < 2; i++) {
        if (app->studio_pipes[i] != INVALID_HANDLE_VALUE) {
            DisconnectNamedPipe(app->studio_pipes[i]);
            CloseHandle(app->studio_pipes[i]);
            app->studio_pipes[i] = INVALID_HANDLE_VALUE;
        }
    }
    app->studio_pipe_listening = false;
}

/* Build complete pending AI proposals JSON array (combining df_coedit_list_proposals_json
 * with .studio/local/proposals/*.json fallback prior to p2-coedit-bus merge). */
static std::string collect_proposals_array_json(DfUiApp *app)
{
    if (!app || app->active_mod_dir.empty()) return "[]";

    df_diag_list_t diags;
    df_diag_list_init(&diags);
    char *bus_json = nullptr;
    int ok = df_coedit_list_proposals_json(app->active_mod_dir.c_str(), &bus_json, &diags);
    df_diag_list_free(&diags);

    std::string raw_arr = (ok && bus_json && bus_json[0]) ? std::string(bus_json) : std::string("[]");
    if (bus_json) free(bus_json);

    DfJVal parsed;
    std::vector<DfJVal> items;
    if (df_ui_json_parse(raw_arr, parsed) && parsed.type == DfJType::Array) {
        items = parsed.arr;
    }

    /* If coedit_bus stub returned "[]", scan .studio/local/proposals/*.json directly */
    if (items.empty()) {
        std::string pdir = df_ui_join_path(app->active_mod_dir, ".studio\\local\\proposals");
        if (df_ui_dir_exists(pdir)) {
            std::wstring pat = to_win_long_wpath(pdir + "\\*.json");
            WIN32_FIND_DATAW fd;
            HANDLE h = FindFirstFileW(pat.c_str(), &fd);
            if (h != INVALID_HANDLE_VALUE) {
                do {
                    if (fd.dwFileAttributes & FILE_ATTRIBUTE_DIRECTORY) continue;
                    std::string fname = df_ui_narrow(fd.cFileName);
                    std::string ptxt;
                    if (df_ui_read_text_file(pdir + "\\" + fname, ptxt)) {
                        DfJVal pdoc;
                        if (df_ui_json_parse(ptxt, pdoc) && pdoc.type == DfJType::Object) {
                            items.push_back(std::move(pdoc));
                        }
                    }
                } while (FindNextFileW(h, &fd));
                FindClose(h);
            }
        }
    }

    DfJWriter jw;
    jw.ch('[');
    for (size_t i = 0; i < items.size(); i++) {
        const DfJVal &it = items[i];
        std::string pid_fb = it.str("id", "");
        std::string auth_fb = it.str("author", "ai-agent");
        std::string rat_fb = it.str("summary", "Proposed Workspace Patch");
        std::string diff_fb = it.str("unified_diff", "");
        std::string pid = it.str("proposal_id", pid_fb.c_str());
        std::string rel = it.str("rel_path", "");
        std::string author = it.str("author_agent", auth_fb.c_str());
        std::string rationale = it.str("rationale", rat_fb.c_str());
        std::string diff_text = it.str("diff", diff_fb.c_str());
        std::string before_text = it.str("before_text", "");
        std::string after_text = it.str("after_text", "");

        if (before_text.empty()) {
            std::string b64 = it.str("before_b64", "");
            std::vector<uint8_t> dec;
            if (!b64.empty() && decode_base64(b64, dec)) {
                before_text.assign(reinterpret_cast<const char *>(dec.data()), std::min<size_t>(dec.size(), 32768));
            } else if (!rel.empty()) {
                df_ui_read_text_file(df_ui_join_path(app->active_mod_dir, rel), before_text);
            }
        }
        if (after_text.empty()) {
            std::string b64 = it.str("proposed_b64", "");
            std::vector<uint8_t> dec;
            if (!b64.empty() && decode_base64(b64, dec)) {
                after_text.assign(reinterpret_cast<const char *>(dec.data()), std::min<size_t>(dec.size(), 32768));
            }
        }

        if (i > 0) jw.ch(',');
        jw.ch('{');
        jw.key("proposalId"); jw.str(pid); jw.ch(',');
        jw.key("relPath"); jw.str(rel); jw.ch(',');
        jw.key("authorAgent"); jw.str(author); jw.ch(',');
        jw.key("rationale"); jw.str(rationale); jw.ch(',');
        jw.key("diff"); jw.str(diff_text); jw.ch(',');
        jw.key("beforeText"); jw.str(before_text); jw.ch(',');
        jw.key("afterText"); jw.str(after_text);
        jw.ch('}');
    }
    jw.ch(']');
    return jw.buf;
}

static void send_file_loaded(DfUiApp *app, const std::string &rel_slash)
{
    if (!app || app->active_mod_dir.empty()) return;
    std::string abs_path = df_ui_join_path(app->active_mod_dir, rel_slash);
    std::vector<uint8_t> bytes;
    if (!df_ui_read_file(abs_path, bytes)) {
        DfJWriter jw;
        jw.raw("{\"kind\":\"toast\",\"tone\":\"err\",\"message\":");
        jw.str("Could not open file: " + rel_slash);
        jw.ch('}');
        df_ui_post_json(app, jw.buf);
        return;
    }

    app->open_rel_path = rel_slash;
    bool editable = is_text_editable_file(rel_slash, bytes);
    std::string text;
    std::vector<CstFieldPreview> fields;
    if (editable) {
        text.assign(reinterpret_cast<const char *>(bytes.data()), bytes.size());
        if (ends_with_ci(rel_slash, ".decl") || ends_with_ci(rel_slash, ".json")) {
            extract_cst_inspector_fields(rel_slash, text, fields);
        }
    } else {
        /* Hex header preview for cooked binary assets */
        char hdr[256];
        snprintf(hdr, sizeof(hdr), "// Binary asset: %s (%zu bytes)\n// Hex header:\n", rel_slash.c_str(), bytes.size());
        text = hdr;
        size_t lim = std::min<size_t>(bytes.size(), 96);
        for (size_t i = 0; i < lim; i++) {
            char hx[8];
            snprintf(hx, sizeof(hx), "%02X%s", bytes[i], ((i + 1) % 16 == 0) ? "\n" : " ");
            text += hx;
        }
    }

    DfJWriter jw;
    jw.raw("{\"kind\":\"fileLoaded\",");
    jw.key("relPath"); jw.str(rel_slash); jw.ch(',');
    jw.key("category"); jw.str(classify_file_category(rel_slash)); jw.ch(',');
    jw.key("size"); jw.u64((unsigned long long)bytes.size()); jw.ch(',');
    jw.key("editable"); jw.boolean(editable); jw.ch(',');
    jw.key("content"); jw.str(text); jw.ch(',');
    jw.key("cstFields"); jw.ch('[');
    for (size_t i = 0; i < fields.size(); i++) {
        if (i > 0) jw.ch(',');
        jw.ch('{');
        jw.key("key"); jw.str(fields[i].key); jw.ch(',');
        jw.key("value"); jw.str(fields[i].value); jw.ch(',');
        jw.key("type"); jw.str(fields[i].kind);
        jw.ch('}');
    }
    jw.raw("]}");
    df_ui_post_json(app, jw.buf);
}

static void open_project_internal(DfUiApp *app, const std::string &mod_dir_in)
{
    if (!app) return;
    if (app->bus) {
        df_coedit_server_stop(app->bus);
        app->bus = nullptr;
    }

    std::string clean = mod_dir_in;
    for (char &c : clean) if (c == '/') c = '\\';
    while (clean.size() > 3 && clean.back() == '\\') clean.pop_back();

    if (!clean.empty() && df_ui_dir_exists(clean)) {
        char full_buf[1400] = {0};
        if (GetFullPathNameA(clean.c_str(), sizeof(full_buf), full_buf, nullptr) > 0) {
            clean = full_buf;
        }
        app->active_mod_dir = clean;
        df_diag_list_t bdiags;
        df_diag_list_init(&bdiags);
        app->bus = df_coedit_server_start(app->active_mod_dir.c_str(), df_ui_on_bus_event, app, &bdiags);
        df_diag_list_free(&bdiags);
    } else {
        app->active_mod_dir.clear();
    }

    app->open_rel_path.clear();
    app->vp_gizmos.clear();
    app->vp_gizmos_ready = false;
    app->vp_gizmo_asset.clear();
    app->vp_selected = -1;
    app->vp_hover_gizmo = -1;
    app->vp_hover_handle = DF_VP_HANDLE_NONE;
    app->vp_drag = DfVpDrag();
    df_ui_viewport_set_frame(app, 0, 0);
    app->cold_audit_ms = 0.0;
    app->warm_audit_ms = 0.0;
    app->audit_pass_count = 0;
    if (app->has_last_audit) {
        df_diag_list_free(&app->last_audit_diags);
        df_diag_list_init(&app->last_audit_diags);
        app->has_last_audit = false;
    }

    if (app->webview_ready) {
        DfJWriter jw;
        jw.raw("{\"kind\":\"projectOpened\",");
        append_project_snapshot_fields(app, jw);
        jw.ch(',');
        jw.key("proposals");
        jw.raw(collect_proposals_array_json(app).c_str());
        jw.ch('}');
        df_ui_post_json(app, jw.buf);

        /* Auto-open the best starter declaration or script so the editor & inspector populate immediately */
        if (!app->active_mod_dir.empty()) {
            std::vector<ProjectFileEntry> files;
            scan_project_files(app->active_mod_dir, files);
            std::string pick;
            for (const auto &f : files) {
                if (_strnicmp(f.rel_path.c_str(), "entities/", 9) == 0 && ends_with_ci(f.rel_path, ".decl")) {
                    pick = f.rel_path; break;
                }
            }
            if (pick.empty()) {
                for (const auto &f : files) {
                    if (ends_with_ci(f.rel_path, ".decl")) { pick = f.rel_path; break; }
                }
            }
            if (pick.empty()) {
                for (const auto &f : files) {
                    if (ends_with_ci(f.rel_path, ".lua")) { pick = f.rel_path; break; }
                }
            }
            if (pick.empty() && df_ui_file_exists(df_ui_join_path(app->active_mod_dir, "mod.json"))) {
                pick = "mod.json";
            }
            if (!pick.empty()) {
                send_file_loaded(app, pick);
            }
        }
    }
}

static void execute_verify_and_post(DfUiApp *app, bool check_coop, const char *trigger_reason)
{
    if (!app || app->active_mod_dir.empty()) return;

    df_diag_list_free(&app->last_audit_diags);
    df_diag_list_init(&app->last_audit_diags);
    memset(&app->last_audit_report, 0, sizeof(app->last_audit_report));
    memset(&app->last_sim_report, 0, sizeof(app->last_sim_report));

    df_audit_opts_t aopts = {};
    aopts.check_coop = check_coop ? 1 : 0;
    aopts.check_all_installed = 0;
    aopts.apply_safe_fixes = 0;
    aopts.max_layer = 7;

    int audit_ok = df_audit_mod(&app->core, app->active_mod_dir.c_str(), &aopts,
                                &app->last_audit_report, &app->last_audit_diags);
    app->has_last_audit = true;
    app->audit_pass_count++;

    bool is_warm = (app->audit_pass_count > 1);
    if (app->audit_pass_count == 1) {
        app->cold_audit_ms = app->last_audit_report.elapsed_ms;
        /* Prime and measure warm cache pass so both cold & warm timings are immediately visible! */
        df_audit_report_t warm_rep = {};
        df_diag_list_t warm_diags;
        df_diag_list_init(&warm_diags);
        df_audit_mod(&app->core, app->active_mod_dir.c_str(), &aopts, &warm_rep, &warm_diags);
        df_diag_list_free(&warm_diags);
        app->warm_audit_ms = warm_rep.elapsed_ms;
    } else {
        app->warm_audit_ms = app->last_audit_report.elapsed_ms;
    }

    /* Run standalone 2-peer Lua co-op sim summary when audit has 0 syntax/L1 errors */
    df_sim_opts_t sopts = { 120, check_coop ? 2 : 1, 5, 5, 0xDF2016u };
    df_diag_list_t sim_diags;
    df_diag_list_init(&sim_diags);
    df_sim_mod(&app->core, app->active_mod_dir.c_str(), &sopts, &app->last_sim_report, &sim_diags);
    df_diag_list_free(&sim_diags);

    size_t undo_cnt = 0;
    df_undo_count(app->active_mod_dir.c_str(), &undo_cnt);

    const df_audit_report_t &rep = app->last_audit_report;
    const df_diag_list_t &dl = app->last_audit_diags;

    DfJWriter jw;
    jw.raw("{\"kind\":\"verifyResult\",");
    jw.key("reason"); jw.str_c(trigger_reason ? trigger_reason : "manual"); jw.ch(',');
    jw.key("passed"); jw.boolean(audit_ok != 0 && rep.passed != 0); jw.ch(',');
    jw.key("layersExecuted"); jw.i64(rep.layers_executed); jw.ch(',');
    jw.key("elapsedMs"); jw.f64(rep.elapsed_ms); jw.ch(',');
    jw.key("coldMs"); jw.f64(app->cold_audit_ms); jw.ch(',');
    jw.key("warmMs"); jw.f64(app->warm_audit_ms); jw.ch(',');
    jw.key("isWarm"); jw.boolean(is_warm); jw.ch(',');
    jw.key("errorCount"); jw.u64((unsigned long long)dl.error_count); jw.ch(',');
    jw.key("warningCount"); jw.u64((unsigned long long)dl.warning_count); jw.ch(',');
    jw.key("undoCount"); jw.u64((unsigned long long)undo_cnt); jw.ch(',');

    jw.key("build"); jw.ch('{');
    jw.key("id"); jw.str_c(rep.build.id); jw.ch(',');
    jw.key("hash"); jw.str_c(rep.build.hash); jw.ch(',');
    jw.key("fileCount"); jw.u64((unsigned long long)rep.build.file_count); jw.ch(',');
    jw.key("totalSize"); jw.u64((unsigned long long)rep.build.total_size); jw.ch(',');
    jw.key("placeable"); jw.boolean(rep.build.placeable != 0);
    jw.raw("},");

    jw.key("budget"); jw.ch('{');
    jw.key("networkPct"); jw.f64(rep.budget.network_pct); jw.ch(',');
    jw.key("objectsPct"); jw.f64(rep.budget.objects_pct); jw.ch(',');
    jw.key("memoryPct"); jw.f64(rep.budget.memory_pct); jw.ch(',');
    jw.key("demonsPct"); jw.f64(rep.budget.demons_pct); jw.ch(',');
    jw.key("decalsPct"); jw.f64(rep.budget.decals_pct); jw.ch(',');
    jw.key("shadowAtlasSlices"); jw.u64(rep.budget.shadow_atlas_slices_used); jw.ch(',');
    jw.key("dynamicLights"); jw.u64(rep.budget.dynamic_lights_used); jw.ch(',');
    jw.key("renderModels"); jw.u64(rep.budget.render_models_used); jw.ch(',');
    jw.key("exceedsVanilla100"); jw.boolean(rep.budget.exceeds_vanilla_100 != 0); jw.ch(',');
    jw.key("exceedsGlShadow819"); jw.boolean(rep.budget.exceeds_gl_shadow_cap_819 != 0); jw.ch(',');
    jw.key("exceedsVkShadow1024"); jw.boolean(rep.budget.exceeds_vk_shadow_cap_1024 != 0);
    jw.raw("},");

    jw.key("sim"); jw.ch('{');
    jw.key("passed"); jw.boolean(app->last_sim_report.passed != 0); jw.ch(',');
    jw.key("scriptsLoaded"); jw.i64(app->last_sim_report.scripts_loaded); jw.ch(',');
    jw.key("ticksExecuted"); jw.i64(app->last_sim_report.ticks_executed); jw.ch(',');
    jw.key("coopMessages"); jw.i64(app->last_sim_report.coop_messages_sent); jw.ch(',');
    jw.key("coopDesyncs"); jw.i64(app->last_sim_report.coop_desync_faults); jw.ch(',');
    jw.key("cheatFaults"); jw.i64(app->last_sim_report.cheat_guard_faults); jw.ch(',');
    jw.key("elapsedMs"); jw.f64(app->last_sim_report.elapsed_ms);
    jw.raw("},");

    jw.key("layers"); jw.ch('[');
    for (int l = 1; l <= 7; l++) {
        size_t lerr = 0, lwarn = 0;
        for (size_t k = 0; k < dl.count; k++) {
            if (dl.items[k].layer == l) {
                if (dl.items[k].severity == DF_SEV_ERROR) lerr++;
                else if (dl.items[k].severity == DF_SEV_WARNING) lwarn++;
            }
        }
        if (l > 1) jw.ch(',');
        jw.ch('{');
        jw.key("layer"); jw.i64(l); jw.ch(',');
        jw.key("name"); jw.str_c(kAuditLayerNames[l - 1]); jw.ch(',');
        jw.key("errors"); jw.u64((unsigned long long)lerr); jw.ch(',');
        jw.key("warnings"); jw.u64((unsigned long long)lwarn); jw.ch(',');
        jw.key("passed"); jw.boolean(lerr == 0 && l <= rep.layers_executed);
        jw.ch('}');
    }
    jw.raw("],");

    jw.key("diagnostics"); jw.ch('[');
    for (size_t i = 0; i < dl.count; i++) {
        const df_diag_t &d = dl.items[i];
        const char *sev = (d.severity == DF_SEV_ERROR) ? "error"
                        : (d.severity == DF_SEV_WARNING) ? "warning" : "info";
        if (i > 0) jw.ch(',');
        jw.ch('{');
        jw.key("index"); jw.u64((unsigned long long)i); jw.ch(',');
        jw.key("layer"); jw.i64(d.layer); jw.ch(',');
        jw.key("severity"); jw.str_c(sev); jw.ch(',');
        jw.key("code"); jw.str_c(d.code ? d.code : ""); jw.ch(',');
        jw.key("file"); jw.str_c(d.file ? d.file : ""); jw.ch(',');
        jw.key("line"); jw.i64(d.line); jw.ch(',');
        jw.key("message"); jw.str_c(d.message ? d.message : ""); jw.ch(',');
        jw.key("hasFix"); jw.boolean(d.has_fix != 0);
        if (d.has_fix) {
            jw.ch(',');
            jw.key("fix"); jw.ch('{');
            jw.key("kind"); jw.str_c(d.fix.kind ? d.fix.kind : ""); jw.ch(',');
            jw.key("targetPath"); jw.str_c(d.fix.target_path ? d.fix.target_path : ""); jw.ch(',');
            jw.key("selector"); jw.str_c(d.fix.selector ? d.fix.selector : ""); jw.ch(',');
            jw.key("replacement"); jw.str_c(d.fix.replacement ? d.fix.replacement : ""); jw.ch(',');
            jw.key("summary"); jw.str_c(d.fix.summary ? d.fix.summary : "Apply deterministic fix");
            jw.ch('}');
        }
        jw.ch('}');
    }
    jw.raw("]}");
    df_ui_post_json(app, jw.buf);
}

/* -------------------------------------------------------------------------
 * Phase 6 Visual Authoring (df_vscript) + 3D Viewport Spatial Gizmo helpers
 * ------------------------------------------------------------------------- */

static bool starts_with_ci(const std::string &s, const char *pre)
{
    size_t pl = strlen(pre);
    return s.size() >= pl && _strnicmp(s.c_str(), pre, pl) == 0;
}

/* Absolute-or-relative engine path -> mod-relative forward-slash path (empty when outside the mod). */
static std::string to_mod_rel(const DfUiApp *app, const char *path)
{
    if (!app || !path || !path[0]) return std::string();
    std::string p = path;
    for (char &c : p) if (c == '\\') c = '/';
    std::string mod = app->active_mod_dir;
    for (char &c : mod) if (c == '\\') c = '/';
    while (!mod.empty() && mod.back() == '/') mod.pop_back();
    if (!mod.empty() && p.size() > mod.size() + 1 &&
        _strnicmp(p.c_str(), mod.c_str(), mod.size()) == 0 && p[mod.size()] == '/') {
        p = p.substr(mod.size() + 1);
    } else if ((p.size() >= 2 && p[1] == ':') || (p.size() >= 2 && p[0] == '/' && p[1] == '/')) {
        return std::string();
    }
    std::string norm;
    if (!df_ui_normalize_rel_path(p, norm)) return std::string();
    return norm;
}

/* Path jail: normalized relative path whose canonical absolute form stays inside active_mod_dir. */
static bool jail_mod_path(const DfUiApp *app, const std::string &rel_in, std::string &out_rel, std::string &out_abs)
{
    out_rel.clear();
    out_abs.clear();
    if (!app || app->active_mod_dir.empty()) return false;
    std::string norm;
    if (!df_ui_normalize_rel_path(rel_in, norm)) return false;
    std::string abs_path = df_ui_join_path(app->active_mod_dir, norm);

    wchar_t full_abs[2048] = {0};
    wchar_t full_root[2048] = {0};
    DWORD na = GetFullPathNameW(df_ui_widen(abs_path).c_str(), 2048, full_abs, nullptr);
    DWORD nr = GetFullPathNameW(df_ui_widen(app->active_mod_dir).c_str(), 2048, full_root, nullptr);
    if (na == 0 || na >= 2048 || nr == 0 || nr >= 2048) return false;
    std::wstring wa(full_abs), wr(full_root);
    while (!wr.empty() && (wr.back() == L'\\' || wr.back() == L'/')) wr.pop_back();
    if (wa.size() <= wr.size() + 1 || _wcsnicmp(wa.c_str(), wr.c_str(), wr.size()) != 0 || wa[wr.size()] != L'\\') {
        return false;
    }
    out_rel = norm;
    out_abs = abs_path;
    return true;
}

static const char *vscript_doc_kind(const std::string &rel)
{
    if (ends_with_ci(rel, ".graph.json")) return "logic";
    if (ends_with_ci(rel, ".state.json")) return "fsm";
    if (ends_with_ci(rel, ".timeline.json")) return "timeline";
    return "";
}

static bool is_vscript_doc_rel(const std::string &rel)
{
    return (starts_with_ci(rel, ".studio/logic/") && ends_with_ci(rel, ".graph.json")) ||
           (starts_with_ci(rel, ".studio/fsm/") && ends_with_ci(rel, ".state.json")) ||
           (starts_with_ci(rel, ".studio/timelines/") && ends_with_ci(rel, ".timeline.json"));
}

static bool same_rel_ci(const std::string &a, const std::string &b)
{
    return !a.empty() && !b.empty() && _stricmp(a.c_str(), b.c_str()) == 0;
}

/* Embeds validated JSON verbatim, or null when absent / malformed (PostWebMessageAsJson needs valid JSON). */
static void put_json_or_null(DfJWriter &jw, const std::string &text)
{
    size_t skip = (text.size() >= 3 && (unsigned char)text[0] == 0xEF &&
                   (unsigned char)text[1] == 0xBB && (unsigned char)text[2] == 0xBF) ? 3u : 0u;
    std::string body = text.substr(skip);
    DfJVal probe;
    if (!body.empty() && df_ui_json_parse(body, probe)) jw.raw(body.c_str());
    else jw.raw("null");
}

static std::string read_mod_text(const DfUiApp *app, const std::string &rel)
{
    std::string txt;
    if (app && !rel.empty() && !app->active_mod_dir.empty()) {
        df_ui_read_text_file(df_ui_join_path(app->active_mod_dir, rel), txt);
    }
    return txt;
}

static std::string first_diag_message(const df_diag_list_t &dl, const char *fallback)
{
    for (size_t i = 0; i < dl.count; i++) {
        if (dl.items[i].severity == DF_SEV_ERROR && dl.items[i].message) return dl.items[i].message;
    }
    if (dl.count > 0 && dl.items[0].message) return dl.items[0].message;
    return fallback ? std::string(fallback) : std::string();
}

static void append_diags_array(DfJWriter &jw, const df_diag_list_t &dl)
{
    jw.ch('[');
    for (size_t i = 0; i < dl.count; i++) {
        const df_diag_t &d = dl.items[i];
        const char *sev = (d.severity == DF_SEV_ERROR) ? "error"
                        : (d.severity == DF_SEV_WARNING) ? "warning" : "info";
        if (i > 0) jw.ch(',');
        jw.ch('{');
        jw.key("layer"); jw.i64(d.layer); jw.ch(',');
        jw.key("severity"); jw.str_c(sev); jw.ch(',');
        jw.key("code"); jw.str_c(d.code ? d.code : ""); jw.ch(',');
        jw.key("file"); jw.str_c(d.file ? d.file : ""); jw.ch(',');
        jw.key("line"); jw.i64(d.line); jw.ch(',');
        jw.key("message"); jw.str_c(d.message ? d.message : "");
        jw.ch('}');
    }
    jw.ch(']');
}

/* Sidecar sourcemap: compile report path first, then conventional locations beside the doc / script. */
static std::string find_sourcemap_rel(const DfUiApp *app, const std::string &doc_rel, const std::string &primary_rel)
{
    if (!app || app->active_mod_dir.empty()) return std::string();
    std::vector<std::string> cands;
    size_t slash = doc_rel.find_last_of('/');
    std::string dir = (slash == std::string::npos) ? std::string() : doc_rel.substr(0, slash + 1);
    std::string file = (slash == std::string::npos) ? doc_rel : doc_rel.substr(slash + 1);
    std::string stem = file;
    static const char *const kSuffixes[] = {".graph.json", ".state.json", ".timeline.json", ".json"};
    for (const char *suf : kSuffixes) {
        if (ends_with_ci(stem, suf)) { stem = stem.substr(0, stem.size() - strlen(suf)); break; }
    }
    if (!stem.empty()) {
        cands.push_back(dir + stem + ".sourcemap.json");
        if (ends_with_ci(doc_rel, ".json")) cands.push_back(doc_rel.substr(0, doc_rel.size() - 5) + ".sourcemap.json");
    }
    if (!primary_rel.empty()) {
        cands.push_back(primary_rel + ".sourcemap.json");
        size_t dot = primary_rel.find_last_of('.');
        size_t pslash = primary_rel.find_last_of('/');
        if (dot != std::string::npos && (pslash == std::string::npos || dot > pslash)) {
            cands.push_back(primary_rel.substr(0, dot) + ".sourcemap.json");
        }
    }
    if (!stem.empty()) {
        cands.push_back("scripts/" + stem + ".sourcemap.json");
        cands.push_back("scripts/" + stem + "_fsm.sourcemap.json");
    }
    for (const std::string &c : cands) {
        std::string norm;
        if (df_ui_normalize_rel_path(c, norm) && df_ui_file_exists(df_ui_join_path(app->active_mod_dir, norm))) {
            return norm;
        }
    }
    return std::string();
}

static void collect_vscript_docs(const std::string &mod_dir, const char *sub_rel, const char *suffix,
                                 std::vector<std::string> &out)
{
    out.clear();
    if (mod_dir.empty()) return;
    std::string abs_sub = df_ui_join_path(mod_dir, sub_rel);
    if (!df_ui_dir_exists(abs_sub)) return;
    std::vector<ProjectFileEntry> entries;
    scan_project_dir_rec(abs_sub, sub_rel, 1, entries);
    for (const ProjectFileEntry &e : entries) {
        if (ends_with_ci(e.rel_path, suffix)) out.push_back(e.rel_path);
    }
    std::sort(out.begin(), out.end(), [](const std::string &a, const std::string &b) {
        return _stricmp(a.c_str(), b.c_str()) < 0;
    });
}

static void append_str_array(DfJWriter &jw, const std::vector<std::string> &items)
{
    jw.ch('[');
    for (size_t i = 0; i < items.size(); i++) {
        if (i > 0) jw.ch(',');
        jw.str(items[i]);
    }
    jw.ch(']');
}

static void post_project_tree(DfUiApp *app)
{
    if (!app || app->active_mod_dir.empty()) return;
    DfJWriter tjw;
    tjw.raw("{\"kind\":\"projectTreeUpdated\",");
    append_project_snapshot_fields(app, tjw);
    tjw.ch('}');
    df_ui_post_json(app, tjw.buf);
}

static void write_vec3(DfJWriter &jw, const float v[3])
{
    jw.ch('[');
    jw.f64(v[0]); jw.ch(',');
    jw.f64(v[1]); jw.ch(',');
    jw.f64(v[2]);
    jw.ch(']');
}

static bool jval_vec3(const DfJVal *v, float out[3])
{
    if (!v || v->type != DfJType::Array || v->arr.size() < 3) return false;
    for (int k = 0; k < 3; k++) {
        if (v->arr[(size_t)k].type != DfJType::Number || !std::isfinite(v->arr[(size_t)k].nval)) return false;
    }
    for (int k = 0; k < 3; k++) out[k] = (float)v->arr[(size_t)k].nval;
    return true;
}

static void write_gizmo_json(DfJWriter &jw, const DfUiApp *app, int index, int handle)
{
    const DfVpGizmo &g = app->vp_gizmos[(size_t)index];
    jw.ch('{');
    jw.key("index"); jw.i64(index); jw.ch(',');
    jw.key("gizmoKind"); jw.str(g.kind); jw.ch(',');
    jw.key("gizmo_kind"); jw.str(g.kind); jw.ch(',');
    jw.key("itemId"); jw.str(g.item_id); jw.ch(',');
    jw.key("item_id"); jw.str(g.item_id); jw.ch(',');
    jw.key("targetRelPath"); jw.str(g.target_rel_path); jw.ch(',');
    jw.key("target_rel_path"); jw.str(g.target_rel_path); jw.ch(',');
    jw.key("pos"); write_vec3(jw, g.pos); jw.ch(',');
    jw.key("ext"); write_vec3(jw, g.ext); jw.ch(',');
    jw.key("radius"); jw.f64(g.radius); jw.ch(',');
    jw.key("authored"); jw.boolean(g.authored); jw.ch(',');
    jw.key("selected"); jw.boolean(app->vp_selected == index); jw.ch(',');
    jw.key("label"); jw.str(df_ui_viewport_gizmo_label(g, handle));
    jw.ch('}');
}

static void serialize_jval(DfJWriter &jw, const DfJVal &v)
{
    switch (v.type) {
    case DfJType::Null: jw.raw("null"); break;
    case DfJType::Bool: jw.boolean(v.bval); break;
    case DfJType::Number: {
        double iv = std::floor(v.nval);
        if (std::isfinite(v.nval) && iv == v.nval && std::fabs(v.nval) < 9.0e15) jw.i64((long long)v.nval);
        else jw.f64(v.nval);
        break;
    }
    case DfJType::String: jw.str(v.sval); break;
    case DfJType::Array:
        jw.ch('[');
        for (size_t i = 0; i < v.arr.size(); i++) {
            if (i > 0) jw.ch(',');
            serialize_jval(jw, v.arr[i]);
        }
        jw.ch(']');
        break;
    case DfJType::Object:
        jw.ch('{');
        for (size_t i = 0; i < v.obj.size(); i++) {
            if (i > 0) jw.ch(',');
            jw.str(v.obj[i].first);
            jw.ch(':');
            serialize_jval(jw, v.obj[i].second);
        }
        jw.ch('}');
        break;
    }
}

/* Camera + pointer payload shared by viewportGizmoPick / viewportGizmoDrag. */
static void parse_viewport_pointer(const DfJVal &msg, df_viewport_camera_t &cam, int &w, int &h, float &x, float &y)
{
    std::memset(&cam, 0, sizeof(cam));
    cam.eye[0] = 115.0f; cam.eye[1] = -95.0f; cam.eye[2] = 72.0f;
    cam.target[0] = 0.0f; cam.target[1] = 0.0f; cam.target[2] = 36.0f;
    cam.fov_y_deg = 50.0f;
    const DfJVal *c = msg.get("cam");
    if (c && c->type == DfJType::Object) {
        jval_vec3(c->get("eye"), cam.eye);
        jval_vec3(c->get("target"), cam.target);
        cam.fov_y_deg = (float)c->number("fov", 50.0);
    }
    w = std::clamp(msg.integer("w", 640), 64, 1920);
    h = std::clamp(msg.integer("h", 400), 64, 1200);
    x = (float)msg.number("x", 0.0);
    y = (float)msg.number("y", 0.0);
}

/* Merge df_vscript_list_gizmos_json authored gizmos over the preview defaults for `asset`. */
static int sync_gizmos_from_doc(DfUiApp *app, const std::string &asset)
{
    df_ui_viewport_ensure_gizmos(app, asset);
    if (app->active_mod_dir.empty()) return 0;
    df_diag_list_t diags;
    df_diag_list_init(&diags);
    char *js = df_vscript_list_gizmos_json(&app->core, app->active_mod_dir.c_str(),
                                           asset.empty() ? nullptr : asset.c_str(), &diags);
    int authored = 0;
    if (js) {
        authored = df_ui_viewport_merge_gizmos_json(app, asset, js);
        free(js);
    }
    df_diag_list_free(&diags);
    return authored;
}

static void post_gizmo_list(DfUiApp *app, const std::string &asset, int authored)
{
    DfJWriter jw;
    jw.raw("{\"kind\":\"gizmoListResult\",");
    jw.key("relPath"); jw.str(asset); jw.ch(',');
    jw.key("authored"); jw.i64(authored); jw.ch(',');
    jw.key("selected"); jw.i64(app->vp_selected); jw.ch(',');
    jw.key("gizmos"); jw.ch('[');
    for (size_t i = 0; i < app->vp_gizmos.size(); i++) {
        if (i > 0) jw.ch(',');
        write_gizmo_json(jw, app, (int)i, DF_VP_HANDLE_NONE);
    }
    jw.raw("]}");
    df_ui_post_json(app, jw.buf);
}

/* gizmoApply: patch the authored decl / recipe via df_vscript_apply_gizmo (CST merge + undo
 * journal), then mirror the authoritative values into the viewport gizmo state. Drag commits
 * use the C++-side drag result; failed drag commits restore the pre-drag handle. */
static void apply_gizmo_and_post(DfUiApp *app, const DfJVal &msg, bool force_from_drag)
{
    const bool from_drag = force_from_drag || msg.boolean("fromDrag", false);
    std::string asset = msg.str("asset", app->vp_gizmo_asset.c_str());
    if (!app->vp_gizmos_ready || asset != app->vp_gizmo_asset) df_ui_viewport_ensure_gizmos(app, asset);

    DfVpDrag drag = app->vp_drag;
    app->vp_drag.active = false;

    std::string kind = msg.str("gizmoKind", "");
    std::string item = msg.str("itemId", "");
    int idx = -1;
    if (from_drag && drag.gizmo >= 0 && (size_t)drag.gizmo < app->vp_gizmos.size()) idx = drag.gizmo;
    else if (!kind.empty()) idx = df_ui_viewport_find_gizmo(app->vp_gizmos, kind, item);

    DfVpGizmo g;
    if (idx >= 0) {
        g = app->vp_gizmos[(size_t)idx];
    } else {
        g.kind = kind;
        g.item_id = item;
    }
    if (!from_drag) {
        if (!kind.empty()) g.kind = kind;
        if (!item.empty()) g.item_id = item;
        jval_vec3(msg.get("pos"), g.pos);
        jval_vec3(msg.get("ext"), g.ext);
        const DfJVal *rv = msg.get("radius");
        if (rv && rv->type == DfJType::Number && std::isfinite(rv->nval)) g.radius = (float)rv->nval;
    }
    if (g.item_id.empty()) g.item_id = (g.kind == "editor_bounds") ? "bounds" : g.kind;

    const int handle = from_drag ? drag.handle : DF_VP_HANDLE_NONE;
    auto post_result = [&](bool ok, bool local_only, bool reverted, bool unchanged, const std::string &err,
                           const df_vscript_gizmo_report_t *rep) {
        size_t undo_cnt = 0;
        if (!app->active_mod_dir.empty()) df_undo_count(app->active_mod_dir.c_str(), &undo_cnt);
        DfJWriter jw;
        jw.raw("{\"kind\":\"gizmoApplied\",\"ok\":"); jw.boolean(ok);
        jw.raw(",\"fromDrag\":"); jw.boolean(from_drag);
        jw.raw(",\"localOnly\":"); jw.boolean(local_only);
        jw.raw(",\"reverted\":"); jw.boolean(reverted);
        jw.raw(",\"unchanged\":"); jw.boolean(unchanged);
        jw.raw(",\"undoCount\":"); jw.u64((unsigned long long)undo_cnt);
        jw.raw(",\"selected\":"); jw.i64(app->vp_selected);
        if (!err.empty()) { jw.raw(",\"error\":"); jw.str(err); }
        jw.raw(",\"gizmo\":");
        if (idx >= 0 && (size_t)idx < app->vp_gizmos.size()) write_gizmo_json(jw, app, idx, handle);
        else jw.raw("null");
        jw.raw(",\"report\":{");
        if (rep) {
            std::string patched_rel = to_mod_rel(app, rep->patched_rel_path);
            jw.key("ok"); jw.boolean(rep->ok != 0); jw.ch(',');
            jw.key("patchedRelPath"); jw.str(patched_rel); jw.ch(',');
            jw.key("patched_rel_path"); jw.str(patched_rel); jw.ch(',');
            jw.key("gizmoKind"); jw.str_c(rep->gizmo_kind); jw.ch(',');
            jw.key("gizmo_kind"); jw.str_c(rep->gizmo_kind); jw.ch(',');
            jw.key("itemId"); jw.str_c(rep->item_id); jw.ch(',');
            jw.key("item_id"); jw.str_c(rep->item_id); jw.ch(',');
            jw.key("pos"); write_vec3(jw, rep->pos); jw.ch(',');
            jw.key("ext"); write_vec3(jw, rep->ext); jw.ch(',');
            jw.key("radius"); jw.f64(rep->radius); jw.ch(',');
            jw.key("undoTxId"); jw.u64((unsigned long long)rep->undo_tx_id); jw.ch(',');
            jw.key("undo_tx_id"); jw.u64((unsigned long long)rep->undo_tx_id);
        }
        jw.raw("}}");
        df_ui_post_json(app, jw.buf);
    };

    if (g.kind.empty()) {
        post_result(false, false, false, false, "gizmoApply needs a gizmoKind.", nullptr);
        return;
    }
    if (from_drag && !drag.moved) {
        post_result(true, false, false, true, "", nullptr);
        return;
    }

    std::string target = msg.str("targetRelPath", "");
    if (target.empty()) target = g.target_rel_path;
    if (target.empty() && (ends_with_ci(asset, ".decl") || starts_with_ci(asset, ".studio/recipes/"))) target = asset;
    if (target.empty() && (ends_with_ci(app->open_rel_path, ".decl") || starts_with_ci(app->open_rel_path, ".studio/recipes/"))) {
        target = app->open_rel_path;
    }
    std::string target_norm, target_abs;
    if (!target.empty() && !jail_mod_path(app, target, target_norm, target_abs)) target_norm.clear();

    if (app->active_mod_dir.empty() || target_norm.empty()) {
        /* Preview-only handle (no authored decl or recipe to patch): keep the edit in the viewport. */
        if (idx >= 0) app->vp_gizmos[(size_t)idx] = g;
        else { app->vp_gizmos.push_back(g); idx = (int)app->vp_gizmos.size() - 1; }
        app->vp_selected = idx;
        post_result(false, true, false, false,
                    app->active_mod_dir.empty() ? "Open a mod to save spatial edits."
                                                : "Open the actor, weapon, or room declaration to save this spatial edit.",
                    nullptr);
        return;
    }

    df_vscript_gizmo_req_t greq;
    std::memset(&greq, 0, sizeof(greq));
    greq.mod_dir = app->active_mod_dir.c_str();
    greq.target_rel_path = target_norm.c_str();
    greq.gizmo_kind = g.kind.c_str();
    greq.item_id = g.item_id.c_str();
    for (int k = 0; k < 3; k++) {
        greq.pos[k] = g.pos[k];
        greq.ext[k] = g.ext[k];
    }
    greq.radius = g.radius;

    df_vscript_gizmo_report_t rep;
    std::memset(&rep, 0, sizeof(rep));
    df_diag_list_t diags;
    df_diag_list_init(&diags);
    bool ok = df_vscript_apply_gizmo(&app->core, &greq, &rep, &diags) != 0;
    std::string err = ok ? std::string() : first_diag_message(diags, "The spatial edit could not be written.");
    df_diag_list_free(&diags);

    if (ok) {
        if (rep.gizmo_kind[0]) {
            for (int k = 0; k < 3; k++) {
                if (std::isfinite(rep.pos[k])) g.pos[k] = rep.pos[k];
                if (std::isfinite(rep.ext[k])) g.ext[k] = rep.ext[k];
            }
            if (g.kind == "wound_sphere" && std::isfinite(rep.radius) && rep.radius > 0.0f) g.radius = rep.radius;
        }
        std::string patched = to_mod_rel(app, rep.patched_rel_path);
        g.target_rel_path = patched.empty() ? target_norm : patched;
        g.authored = true;
        if (idx >= 0) app->vp_gizmos[(size_t)idx] = g;
        else { app->vp_gizmos.push_back(g); idx = (int)app->vp_gizmos.size() - 1; }
        app->vp_selected = idx;
        post_result(true, false, false, false, "", &rep);
        post_project_tree(app);
        if (same_rel_ci(app->open_rel_path, g.target_rel_path)) send_file_loaded(app, app->open_rel_path);
        return;
    }

    bool reverted = false;
    if (from_drag && idx >= 0 && drag.gizmo == idx) {
        df_ui_viewport_cancel_drag(drag, app->vp_gizmos);
        reverted = true;
    }
    post_result(false, false, reverted, false, err, &rep);
}

} /* namespace */

/* -------------------------------------------------------------------------
 * Bridge Lifecycle, Bus Callback, Background Poll & Message Router
 * ------------------------------------------------------------------------- */

void df_ui_bridge_init(DfUiApp *app, df_diag_list_t *boot_diags)
{
    if (!app) return;
    df_diag_list_init(&app->last_audit_diags);
    df_core_init(&app->core, app->opts.doom_root, app->opts.mods_root, boot_diags);
    df_render_init(&app->render_ctx, app->opts.prefer_warp, boot_diags);
    app->livelink_online = probe_livelink_pipe(app->livelink_pipe);
    init_studio_pipe(app);

    if (app->opts.mod_dir && app->opts.mod_dir[0]) {
        open_project_internal(app, app->opts.mod_dir);
    }
}

void df_ui_bridge_shutdown(DfUiApp *app)
{
    if (!app) return;
    shutdown_studio_pipe(app);
    if (app->bus) {
        df_coedit_server_stop(app->bus);
        app->bus = nullptr;
    }
    df_diag_list_free(&app->last_audit_diags);
    df_render_shutdown(&app->render_ctx);
    df_core_shutdown(&app->core);
}

void df_ui_on_bus_event(void *user_data, const char *event_kind,
                        const char *rel_path, const char *payload_json)
{
    DfUiApp *app = static_cast<DfUiApp *>(user_data);
    if (!app || !event_kind) return;
    app->pending_bus_events.push_back({
        event_kind,
        rel_path ? rel_path : "",
        (payload_json && payload_json[0]) ? payload_json : "{}"
    });
}

void df_ui_poll_background(DfUiApp *app, unsigned tick)
{
    if (!app || !app->webview_ready) return;

    /* Poll \\.\pipe\doomforge-studio non-blockingly for "Open in Doomforge" requests */
    for (int i = 0; i < 2; i++) {
        HANDLE h = app->studio_pipes[i];
        if (h == INVALID_HANDLE_VALUE) continue;

        BOOL conn = ConnectNamedPipe(h, nullptr);
        DWORD err = conn ? ERROR_SUCCESS : GetLastError();
        if (!conn && err == ERROR_PIPE_LISTENING) {
            continue;
        }

        DWORD avail = 0;
        BOOL peek_ok = PeekNamedPipe(h, nullptr, 0, nullptr, &avail, nullptr);
        if (peek_ok && avail == 0) {
            continue; /* Connected client has not written payload yet */
        }

        std::string payload;
        if (avail > 0 || !peek_ok) {
            char buf[4096];
            for (;;) {
                DWORD got = 0;
                BOOL rd = ReadFile(h, buf, sizeof(buf), &got, nullptr);
                if (got > 0) {
                    payload.append(buf, got);
                }
                if (rd) {
                    DWORD more = 0;
                    if (!PeekNamedPipe(h, nullptr, 0, nullptr, &more, nullptr) || more == 0) break;
                    continue;
                }
                if (GetLastError() == ERROR_MORE_DATA) continue;
                break;
            }
        }

        DisconnectNamedPipe(h);

        if (!payload.empty()) {
            size_t pos = 0;
            while (pos < payload.size()) {
                size_t eol = payload.find('\n', pos);
                if (eol == std::string::npos) eol = payload.size();
                std::string line = payload.substr(pos, eol - pos);
                pos = eol + 1;
                while (!line.empty() && (line.back() == '\r' || line.back() == ' ' || line.back() == '\t' || line.back() == '\0')) {
                    line.pop_back();
                }
                size_t lead = 0;
                while (lead < line.size() && (line[lead] == ' ' || line[lead] == '\t')) lead++;
                if (lead > 0) line.erase(0, lead);
                if (line.empty()) continue;

                DfJVal cmd_obj;
                if (df_ui_json_parse(line, cmd_obj) && cmd_obj.type == DfJType::Object) {
                    std::string c = cmd_obj.str("cmd", "");
                    std::string mdir = cmd_obj.str("modDir", "");
                    if ((c == "openWorkspace" || c == "openProject") && !mdir.empty() && df_ui_dir_exists(mdir)) {
                        open_project_internal(app, mdir);
                        if (!app->headless_smoke && app->hwnd) {
                            if (IsIconic(app->hwnd)) {
                                ShowWindow(app->hwnd, SW_RESTORE);
                            }
                            SetForegroundWindow(app->hwnd);
                            BringWindowToTop(app->hwnd);
                        }
                        DfJWriter sjw;
                        sjw.raw("{\"kind\":\"studioPipeWorkspaceOpened\",\"modDir\":");
                        sjw.str(app->active_mod_dir);
                        sjw.ch('}');
                        df_ui_post_json(app, sjw.buf);
                    }
                }
            }
        }
    }

    if (app->bus) {
        df_coedit_server_poll(app->bus, 16);
    }

    if (!app->pending_bus_events.empty()) {
        std::vector<DfUiApp::BusEvent> batch;
        batch.swap(app->pending_bus_events);
        bool refresh_tree = false;
        bool refresh_proposals = false;
        std::string reload_open_file;

        for (const auto &ev : batch) {
            DfJWriter jw;
            jw.raw("{\"kind\":\"coeditEvent\",");
            jw.key("eventKind"); jw.str(ev.kind); jw.ch(',');
            jw.key("relPath"); jw.str(ev.rel_path); jw.ch(',');
            jw.key("payload"); jw.raw(ev.payload_json.c_str());
            jw.ch('}');
            df_ui_post_json(app, jw.buf);

            if (ev.kind == "external_file_changed" || ev.kind == "file_written" ||
                ev.kind == "undo_applied" || ev.kind == "redo_applied") {
                refresh_tree = true;
                std::string norm;
                if (df_ui_normalize_rel_path(ev.rel_path, norm) &&
                    _stricmp(norm.c_str(), app->open_rel_path.c_str()) == 0) {
                    reload_open_file = app->open_rel_path;
                }
            }
            if (ev.kind.find("proposal") != std::string::npos) {
                refresh_proposals = true;
            }
        }

        if (refresh_tree && !app->active_mod_dir.empty()) {
            DfJWriter jw;
            jw.raw("{\"kind\":\"projectTreeUpdated\",");
            append_project_snapshot_fields(app, jw);
            jw.ch('}');
            df_ui_post_json(app, jw.buf);
        }
        if (!reload_open_file.empty()) {
            send_file_loaded(app, reload_open_file);
        }
        if (refresh_proposals) {
            app->last_proposals_sig.clear();
        }
    }

    /* Every ~10 timer ticks (~1.5s): poll Live DOOM pipe status and pending AI proposals */
    if ((tick % 10u) == 0u) {
        std::string pipe;
        bool online = probe_livelink_pipe(pipe);
        if (online != app->livelink_online || pipe != app->livelink_pipe) {
            app->livelink_online = online;
            app->livelink_pipe = pipe;
            DfJWriter jw;
            jw.raw("{\"kind\":\"livelinkStatus\",\"online\":");
            jw.boolean(online);
            jw.raw(",\"pipe\":");
            jw.str(online ? pipe : "\\\\.\\pipe\\snapmap-plus-livelink*");
            jw.ch('}');
            df_ui_post_json(app, jw.buf);
        }

        if (!app->active_mod_dir.empty()) {
            std::string pjson = collect_proposals_array_json(app);
            if (pjson != app->last_proposals_sig) {
                app->last_proposals_sig = pjson;
                DfJWriter jw;
                jw.raw("{\"kind\":\"proposalsUpdated\",\"proposals\":");
                jw.raw(pjson.c_str());
                jw.ch('}');
                df_ui_post_json(app, jw.buf);
            }
        }
    }
}

void df_ui_handle_web_message(DfUiApp *app, const std::string &utf8_json)
{
    if (!app) return;
    DfJVal msg;
    if (!df_ui_json_parse(utf8_json, msg) || msg.type != DfJType::Object) return;

    std::string cmd = msg.str("cmd", "");
    if (cmd.empty()) return;

    /* 1. Initial DOM handshake */
    if (cmd == "appReady") {
        app->webview_ready = true;

        DfJWriter jw;
        jw.raw("{\"kind\":\"initState\",");
        jw.key("version"); jw.str_c(DOOMFORGE_VERSION); jw.ch(',');
        jw.key("theme"); jw.str(app->current_theme); jw.ch(',');
        jw.key("headlessSmoke"); jw.boolean(app->headless_smoke); jw.ch(',');
        jw.key("hasScreenshotTarget"); jw.boolean(!app->screenshot_target_path.empty() || !app->screenshot_dir.empty()); jw.ch(',');
        jw.key("hasScreenshotDir"); jw.boolean(!app->screenshot_dir.empty()); jw.ch(',');
        jw.key("studioPipeListening"); jw.boolean(app->studio_pipe_listening); jw.ch(',');
        jw.key("hasDoomInstall"); jw.boolean(app->core.has_doom_install != 0); jw.ch(',');
        jw.key("doomRoot"); jw.str_c(app->core.doom_root); jw.ch(',');
        jw.key("modsRoot"); jw.str_c(app->core.mods_root); jw.ch(',');
        jw.key("usingWarp"); jw.boolean(app->render_ctx.using_warp != 0); jw.ch(',');
        jw.key("adapterName"); jw.str_c(app->render_ctx.adapter_name); jw.ch(',');
        jw.key("livelinkOnline"); jw.boolean(app->livelink_online); jw.ch(',');
        jw.key("livelinkPipe"); jw.str(app->livelink_online ? app->livelink_pipe : "\\\\.\\pipe\\snapmap-plus-livelink*"); jw.ch(',');

        jw.key("templates"); jw.ch('[');
        for (size_t i = 0; i < 7; i++) {
            if (i > 0) jw.ch(',');
            jw.ch('{');
            jw.key("name"); jw.str_c(kTemplates[i].name); jw.ch(',');
            jw.key("title"); jw.str_c(kTemplates[i].title); jw.ch(',');
            jw.key("summary"); jw.str_c(kTemplates[i].summary);
            jw.ch('}');
        }
        jw.raw("],");

        jw.key("installedMods");
        append_installed_mods_array(app->core.mods_root, jw);
        jw.ch('}');
        df_ui_post_json(app, jw.buf);

        if (!app->active_mod_dir.empty()) {
            open_project_internal(app, app->active_mod_dir);
        }
        return;
    }

    /* 2. Theme Switcher (syncs Win32 DWM titlebar dark/light) */
    if (cmd == "setTheme") {
        std::string t = msg.str("theme", "dark");
        app->current_theme = (t == "light") ? "light" : "dark";
        df_ui_apply_dwm_theme(app->hwnd, app->current_theme == "dark");
        DfJWriter jw;
        jw.raw("{\"kind\":\"themeChanged\",\"theme\":");
        jw.str(app->current_theme);
        jw.ch('}');
        df_ui_post_json(app, jw.buf);
        return;
    }

    /* 3. Open Project / List Installed Mods */
    if (cmd == "openProject") {
        std::string dir = msg.str("modDir", "");
        if (dir.empty() || !df_ui_dir_exists(dir)) {
            DfJWriter jw;
            jw.raw("{\"kind\":\"toast\",\"tone\":\"err\",\"message\":");
            jw.str("Project folder does not exist: " + dir);
            jw.ch('}');
            df_ui_post_json(app, jw.buf);
            return;
        }
        open_project_internal(app, dir);
        return;
    }

    if (cmd == "listInstalledMods") {
        DfJWriter jw;
        jw.raw("{\"kind\":\"installedModsList\",\"installedMods\":");
        append_installed_mods_array(app->core.mods_root, jw);
        jw.ch('}');
        df_ui_post_json(app, jw.buf);
        return;
    }

    /* 4. New Mod Wizard across all 7 templates */
    if (cmd == "createProject") {
        std::string dir = msg.str("modDir", "");
        std::string title = msg.str("title", "New Doomforge Mod");
        std::string author = msg.str("author", "Author");
        std::string mod_id = msg.str("modId", "");
        std::string tpl = msg.str("templateKind", "enemy");

        if (dir.empty()) {
            /* Default under mods_root/<slug> */
            std::string slug;
            for (char c : title) {
                if (std::isalnum((unsigned char)c)) slug.push_back((char)std::tolower((unsigned char)c));
                else if ((c == ' ' || c == '-' || c == '_') && !slug.empty() && slug.back() != '-') slug.push_back('-');
            }
            while (!slug.empty() && slug.back() == '-') slug.pop_back();
            if (slug.empty()) slug = "new-mod";
            dir = df_ui_join_path(app->core.mods_root, slug);
        }

        df_diag_list_t diags;
        df_diag_list_init(&diags);
        int ok = df_studio_init_project(dir.c_str(), mod_id.empty() ? nullptr : mod_id.c_str(),
                                        title.c_str(), author.c_str(), tpl.c_str(), &diags);
        if (ok) {
            scaffold_template_files(dir, title, author, tpl);
            open_project_internal(app, dir);
            DfJWriter jw;
            jw.raw("{\"kind\":\"projectCreated\",\"ok\":true,\"modDir\":");
            jw.str(dir);
            jw.raw(",\"template\":");
            jw.str(tpl);
            jw.ch('}');
            df_ui_post_json(app, jw.buf);
        } else {
            std::string err = (diags.count > 0 && diags.items[0].message) ? diags.items[0].message : "Failed to initialize project.";
            DfJWriter jw;
            jw.raw("{\"kind\":\"projectCreated\",\"ok\":false,\"error\":");
            jw.str(err);
            jw.ch('}');
            df_ui_post_json(app, jw.buf);
        }
        df_diag_list_free(&diags);
        return;
    }

    /* 5. Read / Create / Save File + Comment-Preserving CST Property Edit */
    if (cmd == "readFile") {
        std::string rel;
        if (df_ui_normalize_rel_path(msg.str("relPath", ""), rel)) {
            send_file_loaded(app, rel);
        }
        return;
    }

    if (cmd == "createFile" || cmd == "saveFile") {
        if (app->active_mod_dir.empty()) return;
        std::string rel_slash;
        if (!df_ui_normalize_rel_path(msg.str("relPath", ""), rel_slash)) {
            DfJWriter jw;
            jw.raw("{\"kind\":\"toast\",\"tone\":\"err\",\"message\":\"Invalid relative file path.\"}");
            df_ui_post_json(app, jw.buf);
            return;
        }
        std::string content = msg.str("content", "");
        std::string rel_win = rel_slash;
        for (char &c : rel_win) if (c == '/') c = '\\';

        df_diag_list_t diags;
        df_diag_list_init(&diags);
        int ok = df_coedit_write_transactional(app->bus, app->active_mod_dir.c_str(), rel_win.c_str(),
                                               reinterpret_cast<const unsigned char *>(content.data()),
                                               content.size(),
                                               cmd == "createFile" ? "ide-new-file" : "ide-editor",
                                               &diags);
        df_diag_list_free(&diags);

        size_t undo_cnt = 0;
        df_undo_count(app->active_mod_dir.c_str(), &undo_cnt);

        DfJWriter jw;
        jw.raw("{\"kind\":\"fileSaved\",\"ok\":");
        jw.boolean(ok != 0);
        jw.raw(",\"relPath\":"); jw.str(rel_slash);
        jw.raw(",\"undoCount\":"); jw.u64((unsigned long long)undo_cnt);
        jw.ch('}');
        df_ui_post_json(app, jw.buf);

        if (ok) {
            if (cmd == "createFile") {
                DfJWriter tjw;
                tjw.raw("{\"kind\":\"projectTreeUpdated\",");
                append_project_snapshot_fields(app, tjw);
                tjw.ch('}');
                df_ui_post_json(app, tjw.buf);
            }
            send_file_loaded(app, rel_slash);
        }
        return;
    }

    if (cmd == "cstSetKey") {
        if (app->active_mod_dir.empty()) return;
        std::string rel_slash;
        std::string key_path = msg.str("keyPath", "");
        std::string value = msg.str("value", "");
        if (!df_ui_normalize_rel_path(msg.str("relPath", app->open_rel_path.c_str()), rel_slash) || key_path.empty()) {
            return;
        }
        std::string abs_path = df_ui_join_path(app->active_mod_dir, rel_slash);
        std::string text;
        if (!df_ui_read_text_file(abs_path, text)) return;

        df_diag_list_t diags;
        df_diag_list_init(&diags);
        df_cst_doc_t *doc = nullptr;
        df_cst_format_t fmt = ends_with_ci(rel_slash, ".json") ? DF_CST_FMT_JSON : DF_CST_FMT_DECL;
        bool ok = false;
        if (df_cst_parse_as(text.c_str(), fmt, &doc, &diags) && doc) {
            if (df_cst_set_value(doc, key_path.c_str(), value.c_str(), &diags)) {
                size_t new_len = 0;
                char *ser = df_cst_serialize(doc, &new_len);
                if (ser) {
                    std::string rel_win = rel_slash;
                    for (char &c : rel_win) if (c == '/') c = '\\';
                    ok = df_coedit_write_transactional(app->bus, app->active_mod_dir.c_str(), rel_win.c_str(),
                                                       reinterpret_cast<const unsigned char *>(ser), new_len,
                                                       "ide-inspector", &diags) != 0;
                    free(ser);
                }
            }
            df_cst_free(doc);
        }
        std::string err_msg = (!ok && diags.count > 0 && diags.items[0].message) ? diags.items[0].message : "";
        df_diag_list_free(&diags);

        size_t undo_cnt = 0;
        df_undo_count(app->active_mod_dir.c_str(), &undo_cnt);

        DfJWriter jw;
        jw.raw("{\"kind\":\"cstPatchResult\",\"ok\":");
        jw.boolean(ok);
        jw.raw(",\"relPath\":"); jw.str(rel_slash);
        jw.raw(",\"keyPath\":"); jw.str(key_path);
        jw.raw(",\"undoCount\":"); jw.u64((unsigned long long)undo_cnt);
        if (!err_msg.empty()) {
            jw.raw(",\"error\":"); jw.str(err_msg);
        }
        jw.ch('}');
        df_ui_post_json(app, jw.buf);

        if (ok) {
            send_file_loaded(app, rel_slash);
        }
        return;
    }

    /* 6. Transactional Ctrl+Z / Ctrl+Y Undo & Redo */
    if (cmd == "undo" || cmd == "redo") {
        if (app->active_mod_dir.empty()) return;
        char affected[1024] = {0};
        df_diag_list_t diags;
        df_diag_list_init(&diags);
        int ok = 0;
        if (cmd == "undo") {
            ok = df_coedit_undo(app->bus, app->active_mod_dir.c_str(), affected, sizeof(affected), &diags);
        } else {
            ok = df_coedit_redo(app->bus, app->active_mod_dir.c_str(), affected, sizeof(affected), &diags);
        }
        std::string info_msg = (diags.count > 0 && diags.items[0].message) ? diags.items[0].message : "";
        df_diag_list_free(&diags);

        std::string norm_rel;
        if (affected[0]) df_ui_normalize_rel_path(affected, norm_rel);

        size_t undo_cnt = 0;
        df_undo_count(app->active_mod_dir.c_str(), &undo_cnt);

        DfJWriter jw;
        jw.raw("{\"kind\":\"undoRedoResult\",\"op\":");
        jw.str(cmd);
        jw.raw(",\"ok\":"); jw.boolean(ok != 0);
        jw.raw(",\"relPath\":"); jw.str(norm_rel);
        jw.raw(",\"undoCount\":"); jw.u64((unsigned long long)undo_cnt);
        if (!info_msg.empty()) {
            jw.raw(",\"message\":"); jw.str(info_msg);
        }
        jw.ch('}');
        df_ui_post_json(app, jw.buf);

        if (ok) {
            DfJWriter tjw;
            tjw.raw("{\"kind\":\"projectTreeUpdated\",");
            append_project_snapshot_fields(app, tjw);
            tjw.ch('}');
            df_ui_post_json(app, tjw.buf);

            if (!norm_rel.empty() && df_ui_file_exists(df_ui_join_path(app->active_mod_dir, norm_rel))) {
                send_file_loaded(app, norm_rel);
            } else if (!app->open_rel_path.empty() && df_ui_file_exists(df_ui_join_path(app->active_mod_dir, app->open_rel_path))) {
                send_file_loaded(app, app->open_rel_path);
            }
            /* Refresh 3D viewport spatial gizmos so Ctrl+Z / Ctrl+Y undoes or redoes gizmo drags live */
            std::string g_asset = app->vp_gizmo_asset.empty() ? app->open_rel_path : app->vp_gizmo_asset;
            app->vp_gizmos_ready = false;
            int auth = sync_gizmos_from_doc(app, g_asset);
            post_gizmo_list(app, g_asset, auth);
        }
        return;
    }

    /* 7. Build & 7-Layer Verify + 1-Click Quick-Fix */
    if (cmd == "runVerify") {
        bool coop = msg.boolean("checkCoop", true);
        execute_verify_and_post(app, coop, "manual");
        return;
    }

    if (cmd == "applyQuickFix") {
        if (app->active_mod_dir.empty()) return;
        if (!app->has_last_audit) {
            execute_verify_and_post(app, true, "pre_fix");
        }
        bool fix_all = msg.boolean("fixAll", false);
        int diag_idx = msg.integer("diagIndex", -1);
        int applied = 0;
        std::string last_fixed_rel;

        df_diag_list_t fdiags;
        df_diag_list_init(&fdiags);
        if (fix_all) {
            for (size_t i = 0; i < app->last_audit_diags.count; i++) {
                const df_diag_t &d = app->last_audit_diags.items[i];
                if (d.has_fix && apply_single_diag_fix(app, d, &fdiags)) {
                    applied++;
                    if (d.fix.target_path) df_ui_normalize_rel_path(d.fix.target_path, last_fixed_rel);
                }
            }
        } else if (diag_idx >= 0 && (size_t)diag_idx < app->last_audit_diags.count) {
            const df_diag_t &d = app->last_audit_diags.items[(size_t)diag_idx];
            if (d.has_fix && apply_single_diag_fix(app, d, &fdiags)) {
                applied++;
                if (d.fix.target_path) df_ui_normalize_rel_path(d.fix.target_path, last_fixed_rel);
            }
        }
        df_diag_list_free(&fdiags);

        if (!app->open_rel_path.empty() && df_ui_file_exists(df_ui_join_path(app->active_mod_dir, app->open_rel_path))) {
            send_file_loaded(app, app->open_rel_path);
        } else if (!last_fixed_rel.empty()) {
            send_file_loaded(app, last_fixed_rel);
        }

        /* Immediately run warm <150ms 7-Layer re-check */
        execute_verify_and_post(app, true, "quick_fix");

        DfJWriter jw;
        jw.raw("{\"kind\":\"quickFixResult\",\"ok\":");
        jw.boolean(applied > 0);
        jw.raw(",\"fixesApplied\":"); jw.i64(applied);
        jw.raw(",\"passedAfter\":"); jw.boolean(app->last_audit_report.passed != 0);
        jw.raw(",\"warmMs\":"); jw.f64(app->warm_audit_ms);
        jw.ch('}');
        df_ui_post_json(app, jw.buf);
        return;
    }

    /* 8. Universal Stock DOOM 2016 Archive Browser */
    if (cmd == "stockSearch") {
        std::string query = msg.str("query", "");
        int limit = std::clamp(msg.integer("limit", 150), 10, 500);
        std::string qlow = query;
        for (char &c : qlow) c = (char)std::tolower((unsigned char)c);

        DfJWriter jw;
        jw.raw("{\"kind\":\"stockSearchResult\",\"hasDoomInstall\":");
        jw.boolean(app->core.has_doom_install != 0);
        jw.raw(",\"query\":"); jw.str(query);
        jw.raw(",\"items\":[");

        int emitted = 0;
        if (app->core.has_doom_install != 0) {
            df_stock_list_t list = {};
            if (df_core_stock_list(&app->core, "", &list) && list.count > 0) {
                for (size_t i = 0; i < list.count && emitted < limit; i++) {
                    if (!list.paths[i]) continue;
                    std::string p(list.paths[i]);
                    if (!qlow.empty()) {
                        std::string plow = p;
                        for (char &c : plow) c = (char)std::tolower((unsigned char)c);
                        if (plow.find(qlow) == std::string::npos) continue;
                    }
                    if (emitted > 0) jw.ch(',');
                    jw.str(p);
                    emitted++;
                }
            }
            df_stock_list_free(&list);
        }

        if (emitted == 0 && app->core.has_doom_install == 0) {
            /* Curated offline stock catalog preview when DOOM 2016 archives are absent on CI */
            static const char *const kOfflineCatalog[] = {
                "generated/decls/entitydef/ai/demon/imp.decl",
                "generated/decls/entitydef/ai/demon/hellknight.decl",
                "generated/decls/entitydef/ai/demon/baron.decl",
                "generated/decls/entitydef/weapon/player/plasma_rifle.decl",
                "generated/decls/entitydef/weapon/player/super_shotgun.decl",
                "generated/decls/material2/models/monsters/imp/imp_body.decl",
                "generated/decls/fx/weapons/plasma_rifle/muzzle_flash.decl",
                "models/monsters/imp/imp.bmd6model",
                "models/weapons/plasma_rifle/plasma_rifle.bmd6model"
            };
            for (const char *item : kOfflineCatalog) {
                std::string p(item);
                if (!qlow.empty() && p.find(qlow) == std::string::npos) continue;
                if (emitted > 0) jw.ch(',');
                jw.str(p);
                emitted++;
            }
        }

        jw.raw("]}");
        df_ui_post_json(app, jw.buf);
        return;
    }

    if (cmd == "stockInspect") {
        std::string res = msg.str("resourcePath", "");
        df_stock_info_t info = {};
        int id_ok = (!res.empty() && app->core.has_doom_install)
                  ? df_core_stock_identify(&app->core, res.c_str(), &info) : 0;
        unsigned char *bytes = nullptr;
        size_t len = 0;
        int rd_ok = (!res.empty() && app->core.has_doom_install)
                  ? df_core_stock_read(&app->core, res.c_str(), &bytes, &len) : 0;

        std::string preview;
        if (rd_ok && bytes && len > 0) {
            bool binary = false;
            size_t check_n = std::min<size_t>(len, 512);
            for (size_t i = 0; i < check_n; i++) {
                if (bytes[i] == 0) { binary = true; break; }
            }
            if (!binary) {
                preview.assign(reinterpret_cast<const char *>(bytes), std::min<size_t>(len, 32768));
            } else {
                char hdr[160];
                snprintf(hdr, sizeof(hdr), "// Stock binary resource: %s (%zu bytes)\n", res.c_str(), len);
                preview = hdr;
                for (size_t i = 0; i < std::min<size_t>(len, 96); i++) {
                    char hx[8];
                    snprintf(hx, sizeof(hx), "%02X%s", bytes[i], ((i + 1) % 16 == 0) ? "\n" : " ");
                    preview += hx;
                }
            }
        } else {
            preview = "// Stock archive preview for " + res + "\n// Mount a local DOOM 2016 install (--doom) to stream raw archive bytes.\n";
        }
        if (bytes) free(bytes);

        DfJWriter jw;
        jw.raw("{\"kind\":\"stockInspectResult\",");
        jw.key("resourcePath"); jw.str(res); jw.ch(',');
        jw.key("found"); jw.boolean(id_ok != 0 || rd_ok != 0); jw.ch(',');
        jw.key("container"); jw.str_c(id_ok ? info.container : "offline_reference"); jw.ch(',');
        jw.key("sha256"); jw.str_c(id_ok ? info.sha256 : ""); jw.ch(',');
        jw.key("size"); jw.u64(id_ok ? info.size : (unsigned long long)len); jw.ch(',');
        jw.key("preview"); jw.str(preview);
        jw.ch('}');
        df_ui_post_json(app, jw.buf);
        return;
    }

    /* 9. Render Contact Sheet & Bake Toybox Icon triggers */
    if (cmd == "renderSheet") {
        if (app->active_mod_dir.empty()) return;
        std::string cap_dir = df_ui_join_path(app->active_mod_dir, ".studio\\local\\captures");
        df_ui_ensure_dir(cap_dir);
        std::string out_png = df_ui_join_path(cap_dir, "contact_sheet.png");
        std::string out_json = df_ui_join_path(cap_dir, "contact_sheet.json");
        std::string target = msg.str("targetName", "");

        df_render_sheet_req_t req = {};
        req.mod_dir = app->active_mod_dir.c_str();
        req.target_name = target.empty() ? nullptr : target.c_str();
        req.preset = DF_SHEET_AUTO;
        req.debug_mode = (df_view_debug_mode_t)std::clamp(msg.integer("debugMode", 0), 0, 5);
        req.out_png_path = out_png.c_str();
        req.out_json_path = out_json.c_str();
        req.run_assertions = 1;
        req.prefer_warp = app->opts.prefer_warp;
        req.tile_width = 320;
        req.tile_height = 240;

        df_render_sheet_report_t rep = {};
        df_diag_list_t diags;
        df_diag_list_init(&diags);
        int ok = df_render_sheet(&app->core, &req, &rep, &diags);
        std::string note = (diags.count > 0 && diags.items[0].message) ? diags.items[0].message : "";
        df_diag_list_free(&diags);

        DfJWriter jw;
        jw.raw("{\"kind\":\"renderSheetResult\",\"ok\":");
        jw.boolean(ok != 0);
        jw.raw(",\"outPng\":"); jw.str(rep.out_png_path[0] ? rep.out_png_path : out_png);
        jw.raw(",\"elapsedMs\":"); jw.f64(rep.elapsed_ms);
        jw.raw(",\"anomalies\":"); jw.i64(rep.anomaly_count);
        jw.raw(",\"message\":"); jw.str(ok ? "Rendered 3D contact sheet." : note);
        jw.ch('}');
        df_ui_post_json(app, jw.buf);
        return;
    }

    if (cmd == "bakeIcon") {
        if (app->active_mod_dir.empty()) return;
        std::string cap_dir = df_ui_join_path(app->active_mod_dir, ".studio\\local\\captures");
        df_ui_ensure_dir(cap_dir);
        std::string out_png = df_ui_join_path(cap_dir, "toybox_icon_256.png");
        std::string target = msg.str("targetName", "");

        df_bake_icon_req_t req = {};
        req.mod_dir = app->active_mod_dir.c_str();
        req.target_name = target.empty() ? nullptr : target.c_str();
        req.out_png_path = out_png.c_str();
        req.size_px = 256;
        req.prefer_warp = app->opts.prefer_warp;

        df_bake_icon_report_t rep = {};
        df_diag_list_t diags;
        df_diag_list_init(&diags);
        int ok = df_bake_icon(&app->core, &req, &rep, &diags);
        std::string note = (diags.count > 0 && diags.items[0].message) ? diags.items[0].message : "";
        df_diag_list_free(&diags);

        DfJWriter jw;
        jw.raw("{\"kind\":\"bakeIconResult\",\"ok\":");
        jw.boolean(ok != 0);
        jw.raw(",\"outPng\":"); jw.str(rep.out_png_path[0] ? rep.out_png_path : out_png);
        jw.raw(",\"alphaCoveragePct\":"); jw.f64(rep.alpha_coverage_pct);
        jw.raw(",\"elapsedMs\":"); jw.f64(rep.elapsed_ms);
        jw.raw(",\"message\":"); jw.str(ok ? "Baked 256x256 exact-alpha Toybox icon." : note);
        jw.ch('}');
        df_ui_post_json(app, jw.buf);
        return;
    }

    /* 10. Pre-Gated Live-Link Hot-Reload, Ephemeral Sandbox Arena, & Lua DAP */
    if (cmd == "reloadLive") {
        df_livelink_req_t lreq;
        std::memset(&lreq, 0, sizeof(lreq));
        lreq.mod_dir = app->active_mod_dir.empty() ? nullptr : app->active_mod_dir.c_str();
        lreq.preserve_state = msg.boolean("preserveState", true) ? 1 : 0;
        lreq.timeout_ms = 4000;

        df_livelink_report_t lrep;
        std::memset(&lrep, 0, sizeof(lrep));
        df_diag_list_t diags;
        df_diag_list_init(&diags);
        df_livelink_push(&app->core, &lreq, &lrep, &diags);
        df_diag_list_free(&diags);

        bool connected = (lrep.connected != 0);
        app->livelink_online = connected;
        app->livelink_pipe = lrep.pipe_path[0] ? std::string(lrep.pipe_path) : std::string();

        DfJWriter jw;
        jw.raw("{\"kind\":\"reloadLiveResult\",\"ok\":"); jw.boolean(lrep.ok != 0);
        jw.raw(",\"connected\":"); jw.boolean(connected);
        jw.raw(",\"pregateAborted\":"); jw.boolean(lrep.pregate_aborted != 0);
        jw.raw(",\"status\":"); jw.str_c(lrep.status);
        jw.raw(",\"renderer\":"); jw.str_c(lrep.renderer);
        jw.raw(",\"elapsedMs\":"); jw.f64(lrep.total_ms);
        jw.raw(",\"pipe\":"); jw.str(app->livelink_pipe.empty() ? "\\\\.\\pipe\\snapmap-plus-livelink*" : app->livelink_pipe);
        jw.ch('}');
        df_ui_post_json(app, jw.buf);
        return;
    }

    if (cmd == "synthesizeSandbox") {
        df_sandbox_req_t sreq;
        std::memset(&sreq, 0, sizeof(sreq));
        std::string preset = msg.str("preset", "auto");
        std::string target_def = msg.str("targetDef", "");
        sreq.mod_dir = app->active_mod_dir.empty() ? nullptr : app->active_mod_dir.c_str();
        sreq.preset = preset.c_str();
        sreq.target_def = target_def.empty() ? nullptr : target_def.c_str();
        sreq.seed = 1u;

        df_sandbox_report_t srep;
        std::memset(&srep, 0, sizeof(srep));
        df_diag_list_t diags;
        df_diag_list_init(&diags);
        int ok = df_sandbox_synthesize_arena(&app->core, &sreq, &srep, &diags);
        df_diag_list_free(&diags);

        DfJWriter jw;
        jw.raw("{\"kind\":\"sandboxResult\",\"ok\":"); jw.boolean(ok != 0 && srep.ok != 0);
        jw.raw(",\"preset\":"); jw.str_c(srep.preset_used);
        jw.raw(",\"targetDef\":"); jw.str_c(srep.primary_target_def);
        jw.raw(",\"outRawmap\":"); jw.str_c(srep.out_rawmap_path);
        jw.ch('}');
        df_ui_post_json(app, jw.buf);
        return;
    }

    if (cmd == "dapSetBreakpoints" || cmd == "dapPoll") {
        df_dap_req_t dreq;
        std::memset(&dreq, 0, sizeof(dreq));
        std::string rel_path = msg.str("relPath", "");
        std::string lines_csv = msg.str("linesCsv", "");
        std::vector<int> lines;
        if (cmd == "dapSetBreakpoints") {
            dreq.op = "setBreakpoints";
            dreq.source_path = rel_path.c_str();
            size_t pos = 0;
            while (pos < lines_csv.size()) {
                size_t comma = lines_csv.find(',', pos);
                std::string tok = lines_csv.substr(pos, comma == std::string::npos ? std::string::npos : (comma - pos));
                int ln = std::atoi(tok.c_str());
                if (ln > 0) lines.push_back(ln);
                if (comma == std::string::npos) break;
                pos = comma + 1;
            }
            dreq.lines = lines.empty() ? nullptr : lines.data();
            dreq.line_count = lines.size();
        } else {
            dreq.op = "netWireStats";
        }
        dreq.timeout_ms = 120;

        df_dap_report_t drep;
        std::memset(&drep, 0, sizeof(drep));
        df_diag_list_t diags;
        df_diag_list_init(&diags);
        df_dap_request(&dreq, &drep, &diags);
        df_diag_list_free(&diags);

        DfJWriter jw;
        jw.raw("{\"kind\":\"dapResult\",\"ok\":"); jw.boolean(drep.ok != 0);
        jw.raw(",\"connected\":"); jw.boolean(drep.connected != 0);
        jw.raw(",\"command\":"); jw.str_c(drep.command);
        jw.raw(",\"pipe\":"); jw.str_c(drep.pipe_path);
        jw.raw(",\"payload\":");
        if (drep.response_json && drep.response_json[0] == '{') jw.raw(drep.response_json);
        else jw.raw("null");
        jw.ch('}');
        df_dap_report_free(&drep);
        df_ui_post_json(app, jw.buf);
        return;
    }

    /* 11. AI Proposal Review Queue (list & Accept/Reject resolution) */
    if (cmd == "listProposals") {
        std::string pjson = collect_proposals_array_json(app);
        app->last_proposals_sig = pjson;
        DfJWriter jw;
        jw.raw("{\"kind\":\"proposalsUpdated\",\"proposals\":");
        jw.raw(pjson.c_str());
        jw.ch('}');
        df_ui_post_json(app, jw.buf);
        return;
    }

    if (cmd == "resolveProposal") {
        if (app->active_mod_dir.empty()) return;
        std::string pid = msg.str("proposalId", "");
        bool accept = msg.boolean("accept", false);
        if (pid.empty()) return;

        df_diag_list_t diags;
        df_diag_list_init(&diags);
        int ok = df_coedit_resolve_proposal(app->bus, app->active_mod_dir.c_str(),
                                            pid.c_str(), accept ? 1 : 0, &diags);

        /* Pre-merge fallback when coedit_bus.c scaffold emits DF_COEDIT_STUB */
        bool is_stub = false;
        for (size_t i = 0; i < diags.count; i++) {
            if (diags.items[i].code && strcmp(diags.items[i].code, "DF_COEDIT_STUB") == 0) {
                is_stub = true;
                break;
            }
        }
        df_diag_list_free(&diags);

        if (!ok && is_stub && pid.find("..") == std::string::npos && pid.find('\\') == std::string::npos && pid.find('/') == std::string::npos) {
            std::string pfile = df_ui_join_path(app->active_mod_dir, ".studio\\local\\proposals\\" + pid + ".json");
            std::string ptxt;
            if (df_ui_read_text_file(pfile, ptxt)) {
                DfJVal pdoc;
                if (df_ui_json_parse(ptxt, pdoc)) {
                    if (accept) {
                        std::string rel;
                        if (df_ui_normalize_rel_path(pdoc.str("rel_path", ""), rel)) {
                            std::vector<uint8_t> bytes;
                            std::string b64 = pdoc.str("proposed_b64", "");
                            if (!b64.empty()) decode_base64(b64, bytes);
                            else {
                                std::string atxt = pdoc.str("after_text", "");
                                bytes.assign(atxt.begin(), atxt.end());
                            }
                            std::string rel_win = rel;
                            for (char &c : rel_win) if (c == '/') c = '\\';
                            df_diag_list_t wdiags;
                            df_diag_list_init(&wdiags);
                            ok = df_coedit_write_transactional(app->bus, app->active_mod_dir.c_str(), rel_win.c_str(),
                                                               bytes.data(), bytes.size(), "ai-proposal", &wdiags);
                            df_diag_list_free(&wdiags);
                        }
                    } else {
                        ok = 1;
                    }
                    if (ok) DeleteFileW(to_win_long_wpath(pfile).c_str());
                }
            }
        }

        std::string pjson = collect_proposals_array_json(app);
        app->last_proposals_sig = pjson;
        DfJWriter jw;
        jw.raw("{\"kind\":\"proposalResolved\",\"ok\":");
        jw.boolean(ok != 0);
        jw.raw(",\"proposalId\":"); jw.str(pid);
        jw.raw(",\"accepted\":"); jw.boolean(accept);
        jw.raw(",\"proposals\":"); jw.raw(pjson.c_str());
        jw.ch('}');
        df_ui_post_json(app, jw.buf);

        if (ok && accept) {
            DfJWriter tjw;
            tjw.raw("{\"kind\":\"projectTreeUpdated\",");
            append_project_snapshot_fields(app, tjw);
            tjw.ch('}');
            df_ui_post_json(app, tjw.buf);
            if (!app->open_rel_path.empty()) send_file_loaded(app, app->open_rel_path);
        }
        return;
    }

    /* 12. Visual Workbenches & Cross-Game / DCC Importers RPC */
    if (cmd == "workbenchAction") {
        std::string wb_id = msg.str("workbench", "");
        std::string action = msg.str("action", "");
        std::string params = msg.str("paramsJson", "{}");
        std::string req_id = msg.str("reqId", "");
        char *res_json = nullptr;
        df_diag_list_t diags;
        df_diag_list_init(&diags);
        int ok = df_wb_dispatch(&app->core, app->bus, app->active_mod_dir.c_str(),
                                wb_id.c_str(), action.c_str(), params.c_str(), &res_json, &diags);
        std::string err_msg = (!ok && diags.count > 0 && diags.items[0].message) ? diags.items[0].message : "";
        df_diag_list_free(&diags);

        DfJWriter jw;
        jw.raw("{\"kind\":\"workbenchResult\",\"ok\":");
        jw.boolean(ok != 0);
        jw.raw(",\"workbench\":"); jw.str(wb_id);
        jw.raw(",\"action\":"); jw.str(action);
        jw.raw(",\"reqId\":"); jw.str(req_id);
        jw.raw(",\"data\":"); jw.raw((res_json && res_json[0]) ? res_json : "{}");
        if (!err_msg.empty()) {
            jw.raw(",\"error\":"); jw.str(err_msg);
        }
        jw.ch('}');
        if (res_json) free(res_json);
        df_ui_post_json(app, jw.buf);

        if (ok && !app->active_mod_dir.empty()) {
            DfJWriter tjw;
            tjw.raw("{\"kind\":\"projectTreeUpdated\",");
            append_project_snapshot_fields(app, tjw);
            tjw.ch('}');
            df_ui_post_json(app, tjw.buf);
        }
        return;
    }

    if (cmd == "importerAction") {
        std::string op = msg.str("op", "detect");
        std::string game = msg.str("gameKind", "stock2016");
        std::string src_root = msg.str("sourceRoot", "");
        std::string asset = msg.str("assetSpec", "");
        std::string as_name = msg.str("asName", "");
        df_diag_list_t diags;
        df_diag_list_init(&diags);

        DfJWriter jw;
        jw.raw("{\"kind\":\"importerResult\",\"op\":");
        jw.str(op);
        jw.raw(",\"gameKind\":");
        jw.str(game);

        bool refresh_tree = false;
        std::string open_after_import;

        if (op == "detect") {
            df_detected_games_t det = {};
            df_import_detect_installs(&det);
            jw.raw(",\"ok\":true,\"installs\":{");
            jw.key("stock2016"); jw.str_c(det.doom2016_root); jw.ch(',');
            jw.key("eternal"); jw.str_c(det.eternal_root); jw.ch(',');
            jw.key("darkages"); jw.str_c(det.darkages_root); jw.ch(',');
            jw.key("doom3"); jw.str_c(det.doom3_root); jw.ch(',');
            jw.key("codwaw"); jw.str_c(det.codwaw_root);
            jw.ch('}');
        } else if (op == "list") {
            char *list_json = nullptr;
            int ok = df_import_list_assets(&app->core, game.c_str(),
                                           src_root.empty() ? nullptr : src_root.c_str(),
                                           asset.c_str(), &list_json, &diags);
            std::string err_msg = (!ok && diags.count > 0 && diags.items[0].message) ? diags.items[0].message : "";
            jw.raw(",\"ok\":"); jw.boolean(ok != 0);
            jw.raw(",\"data\":"); jw.raw((list_json && list_json[0]) ? list_json : "{\"items\":[]}");
            if (!err_msg.empty()) {
                jw.raw(",\"error\":"); jw.str(err_msg);
            }
            if (list_json) free(list_json);
        } else if (game == "dcc" || op == "importDcc") {
            std::vector<uint8_t> bytes;
            if (app->active_mod_dir.empty()) {
                jw.raw(",\"ok\":false,\"error\":\"Open or create a mod workspace first.\"");
            } else if (asset.empty() || !df_ui_read_file(asset, bytes)) {
                jw.raw(",\"ok\":false,\"error\":");
                jw.str("Could not read DCC source file: " + asset);
            } else {
                size_t slash = asset.find_last_of("\\/");
                std::string base_name = (slash == std::string::npos) ? asset : asset.substr(slash + 1);
                if (!as_name.empty()) {
                    size_t dot = base_name.find_last_of('.');
                    std::string ext = (dot == std::string::npos) ? "" : base_name.substr(dot);
                    base_name = as_name + (as_name.find('.') == std::string::npos ? ext : "");
                }
                std::string subdir = "models";
                if (ends_with_ci(base_name, ".map")) subdir = "rooms";
                else if (ends_with_ci(base_name, ".wav") || ends_with_ci(base_name, ".ogg") || ends_with_ci(base_name, ".flac")) subdir = "audio";
                else if (ends_with_ci(base_name, ".png") || ends_with_ci(base_name, ".tga")) subdir = "textures";
                else if (ends_with_ci(base_name, ".ttf") || ends_with_ci(base_name, ".otf")) subdir = "ui";

                std::string rel_slash = ".studio/sources/" + subdir + "/" + base_name;
                std::string norm_rel;
                if (!df_ui_normalize_rel_path(rel_slash, norm_rel)) {
                    jw.raw(",\"ok\":false,\"error\":\"Invalid target filename.\"");
                } else {
                    std::string rel_win = norm_rel;
                    for (char &c : rel_win) if (c == '/') c = '\\';
                    int wok = df_coedit_write_transactional(app->bus, app->active_mod_dir.c_str(), rel_win.c_str(),
                                                            bytes.data(), bytes.size(), "ide-import-dcc", &diags);
                    jw.raw(",\"ok\":"); jw.boolean(wok != 0);
                    jw.raw(",\"filesWritten\":"); jw.i64(wok ? 1 : 0);
                    jw.raw(",\"cstMerges\":0,\"primaryDecl\":"); jw.str(norm_rel);
                    if (wok) {
                        refresh_tree = true;
                        if (is_text_editable_file(norm_rel, bytes)) open_after_import = norm_rel;
                    }
                }
            }
        } else {
            df_import_req_t ireq = {};
            ireq.game_kind = game.c_str();
            ireq.source_root = src_root.empty() ? nullptr : src_root.c_str();
            ireq.asset_spec = asset.c_str();
            ireq.into_mod_dir = app->active_mod_dir.c_str();
            ireq.as_name = as_name.empty() ? nullptr : as_name.c_str();
            df_import_report_t irep = {};
            int ok = df_import_asset(&app->core, &ireq, &irep, &diags);
            std::string err_msg = (!ok && diags.count > 0 && diags.items[0].message) ? diags.items[0].message : "";
            jw.raw(",\"ok\":"); jw.boolean(ok != 0);
            jw.raw(",\"filesWritten\":"); jw.i64(irep.files_written);
            jw.raw(",\"cstMerges\":"); jw.i64(irep.cst_merges_performed);
            jw.raw(",\"primaryDecl\":"); jw.str_c(irep.primary_decl_rel);
            if (!err_msg.empty()) {
                jw.raw(",\"error\":"); jw.str(err_msg);
            }
            if (ok) {
                refresh_tree = true;
                if (irep.primary_decl_rel[0]) {
                    df_ui_normalize_rel_path(irep.primary_decl_rel, open_after_import);
                }
            }
        }
        jw.ch('}');
        df_diag_list_free(&diags);
        df_ui_post_json(app, jw.buf);

        if (refresh_tree && !app->active_mod_dir.empty()) {
            DfJWriter tjw;
            tjw.raw("{\"kind\":\"projectTreeUpdated\",");
            append_project_snapshot_fields(app, tjw);
            tjw.ch('}');
            df_ui_post_json(app, tjw.buf);
            if (!open_after_import.empty()) {
                send_file_loaded(app, open_after_import);
            }
        }
        return;
    }

    /* 13. Phase 6 Visual Authoring (df_vscript) 8-Command JSON RPC Bridge */
    if (cmd == "vscriptCatalog") {
        std::string query = msg.str("query", "");
        std::string mod_filter = msg.str("module", "");
        std::string realm = msg.str("realm", "");
        df_diag_list_t diags;
        df_diag_list_init(&diags);
        char *cat_json = df_vscript_catalog_query_json(
            &app->core,
            query.empty() ? nullptr : query.c_str(),
            mod_filter.empty() ? nullptr : mod_filter.c_str(),
            realm.empty() ? nullptr : realm.c_str(),
            &diags);
        df_diag_list_free(&diags);

        std::string body = (cat_json && cat_json[0]) ? std::string(cat_json) : std::string();
        if (cat_json) free(cat_json);

        DfJWriter jw;
        jw.raw("{\"kind\":\"vscriptCatalogResult\",\"catalog\":");
        DfJVal probe;
        if (!body.empty() && df_ui_json_parse(body, probe)) {
            jw.raw(body.c_str());
        } else {
            jw.raw("{\"ok\":false,\"total_nodes\":0,\"categories\":[],\"nodes\":[]}");
        }
        jw.ch('}');
        df_ui_post_json(app, jw.buf);
        return;
    }

    if (cmd == "vscriptListDocs") {
        std::vector<std::string> logic_docs, fsm_docs, timeline_docs;
        if (!app->active_mod_dir.empty()) {
            collect_vscript_docs(app->active_mod_dir, ".studio/logic", ".graph.json", logic_docs);
            collect_vscript_docs(app->active_mod_dir, ".studio/fsm", ".state.json", fsm_docs);
            collect_vscript_docs(app->active_mod_dir, ".studio/timelines", ".timeline.json", timeline_docs);
        }
        DfJWriter jw;
        jw.raw("{\"kind\":\"vscriptDocsList\",\"logic\":");
        append_str_array(jw, logic_docs);
        jw.raw(",\"fsm\":");
        append_str_array(jw, fsm_docs);
        jw.raw(",\"timelines\":");
        append_str_array(jw, timeline_docs);
        jw.ch('}');
        df_ui_post_json(app, jw.buf);
        return;
    }

    if (cmd == "vscriptInitDoc") {
        std::string doc_kind = msg.str("docKind", "");
        if (doc_kind.empty()) doc_kind = msg.str("kind", "logic");
        std::string name = msg.str("name", "main");
        std::string tpl_id = msg.str("templateId", "");
        if (tpl_id.empty()) tpl_id = msg.str("template", "");
        std::string target_decl = msg.str("targetDecl", "");
        if (target_decl.empty()) target_decl = msg.str("targetDeclRel", "");

        if (app->active_mod_dir.empty()) {
            DfJWriter jw;
            jw.raw("{\"kind\":\"vscriptDocLoaded\",\"ok\":false,\"docKind\":");
            jw.str(doc_kind);
            jw.raw(",\"relPath\":\"\",\"doc\":null,\"sourcemap\":null,\"error\":\"Open or create a mod workspace first.\"}");
            df_ui_post_json(app, jw.buf);
            return;
        }

        std::string norm_target;
        if (!target_decl.empty()) {
            std::string dummy_abs;
            if (!jail_mod_path(app, target_decl, norm_target, dummy_abs)) norm_target.clear();
        }

        char out_path[1024] = {0};
        df_diag_list_t diags;
        df_diag_list_init(&diags);
        int ok = df_vscript_init_doc(
            &app->core,
            app->active_mod_dir.c_str(),
            doc_kind.c_str(),
            name.c_str(),
            tpl_id.empty() ? nullptr : tpl_id.c_str(),
            norm_target.empty() ? nullptr : norm_target.c_str(),
            out_path, sizeof(out_path),
            &diags);

        std::string rel_cand = to_mod_rel(app, out_path);
        std::string rel_norm, abs_path;
        bool jailed = !rel_cand.empty() && jail_mod_path(app, rel_cand, rel_norm, abs_path);
        std::string doc_txt;
        bool read_ok = (ok != 0) && jailed && df_ui_read_text_file(abs_path, doc_txt);
        std::string sm_rel = read_ok ? find_sourcemap_rel(app, rel_norm, "") : std::string();
        std::string sm_txt = read_mod_text(app, sm_rel);
        std::string err = read_ok ? std::string() : first_diag_message(diags, "Failed to initialize visual document.");

        DfJWriter jw;
        jw.raw("{\"kind\":\"vscriptDocLoaded\",\"ok\":"); jw.boolean(read_ok);
        jw.raw(",\"docKind\":"); jw.str(doc_kind);
        jw.raw(",\"relPath\":"); jw.str(rel_norm);
        jw.raw(",\"doc\":"); put_json_or_null(jw, doc_txt);
        jw.raw(",\"sourcemap\":"); put_json_or_null(jw, sm_txt);
        jw.raw(",\"diagnostics\":"); append_diags_array(jw, diags);
        if (!err.empty()) { jw.raw(",\"error\":"); jw.str(err); }
        jw.ch('}');
        df_diag_list_free(&diags);
        df_ui_post_json(app, jw.buf);

        if (read_ok) {
            post_project_tree(app);
        }
        return;
    }

    if (cmd == "vscriptLoadDoc") {
        std::string req_rel = msg.str("relPath", "");
        std::string rel_norm, abs_path;
        bool allowed = jail_mod_path(app, req_rel, rel_norm, abs_path) &&
                       starts_with_ci(rel_norm, ".studio/") && ends_with_ci(rel_norm, ".json");
        std::string doc_txt;
        bool ok = allowed && df_ui_read_text_file(abs_path, doc_txt);

        std::string doc_kind = vscript_doc_kind(rel_norm);
        DfJVal parsed_doc;
        if (ok && df_ui_json_parse(doc_txt, parsed_doc)) {
            if (doc_kind.empty()) doc_kind = parsed_doc.str("kind", "");
        } else if (ok) {
            ok = false;
        }
        if (doc_kind.empty()) doc_kind = msg.str("docKind", "");

        std::string sm_rel = ok ? find_sourcemap_rel(app, rel_norm, "") : std::string();
        std::string sm_txt = read_mod_text(app, sm_rel);

        DfJWriter jw;
        jw.raw("{\"kind\":\"vscriptDocLoaded\",\"ok\":"); jw.boolean(ok);
        jw.raw(",\"docKind\":"); jw.str(doc_kind);
        jw.raw(",\"relPath\":"); jw.str(rel_norm);
        jw.raw(",\"doc\":");
        if (ok) put_json_or_null(jw, doc_txt);
        else jw.raw("null");
        jw.raw(",\"sourcemap\":"); put_json_or_null(jw, sm_txt);
        if (!ok) {
            jw.raw(",\"error\":");
            jw.str(!allowed ? "Document path must reside under .studio/*.json inside the active mod."
                            : "Could not read or parse visual document JSON.");
        }
        jw.ch('}');
        df_ui_post_json(app, jw.buf);
        return;
    }

    if (cmd == "vscriptSaveCompile") {
        std::string req_rel = msg.str("relPath", "");
        std::string rel_norm, abs_path;
        bool allowed = jail_mod_path(app, req_rel, rel_norm, abs_path) &&
                       is_vscript_doc_rel(rel_norm);

        std::string content = msg.str("content", "");
        if (content.empty()) {
            const DfJVal *cv = msg.get("content");
            if (!cv || cv->type != DfJType::Object) cv = msg.get("doc");
            if (cv && cv->type == DfJType::Object) {
                DfJWriter cjw;
                serialize_jval(cjw, *cv);
                content = cjw.buf;
            } else if (cv && cv->type == DfJType::String) {
                content = cv->sval;
            }
        }

        if (!allowed || content.empty()) {
            DfJWriter jw;
            jw.raw("{\"kind\":\"vscriptCompileResult\",\"ok\":false,\"relPath\":");
            jw.str(rel_norm);
            jw.raw(",\"outPrimaryRel\":\"\",\"sourcemap\":null,\"report\":{\"ok\":false},\"diagnostics\":[],\"error\":");
            jw.str(!allowed ? "Visual document path must match .studio/{logic,fsm,timelines}/*.{graph,state,timeline}.json."
                            : "Visual document content cannot be empty.");
            jw.ch('}');
            df_ui_post_json(app, jw.buf);
            return;
        }

        bool wrote = df_ui_write_file_atomic(abs_path, content.data(), content.size());
        df_vscript_compile_report_t rep;
        std::memset(&rep, 0, sizeof(rep));
        df_diag_list_t diags;
        df_diag_list_init(&diags);
        int comp_ok = wrote ? df_vscript_compile_file(&app->core, app->active_mod_dir.c_str(), abs_path.c_str(), &rep, &diags) : 0;
        bool ok = wrote && (comp_ok != 0) && (rep.ok != 0);

        std::string out_primary_rel = to_mod_rel(app, rep.out_primary_path);
        std::string out_sm_rel = to_mod_rel(app, rep.out_sourcemap_path);
        std::string out_tile_rel = to_mod_rel(app, rep.out_tile_decl_path);
        if (out_sm_rel.empty()) out_sm_rel = find_sourcemap_rel(app, rel_norm, out_primary_rel);
        std::string sm_txt = read_mod_text(app, out_sm_rel);
        std::string err = ok ? std::string() : first_diag_message(diags, wrote ? "Visual document compile failed." : "Could not write visual sidecar file.");

        DfJWriter jw;
        jw.raw("{\"kind\":\"vscriptCompileResult\",\"ok\":"); jw.boolean(ok);
        jw.raw(",\"relPath\":"); jw.str(rel_norm);
        jw.raw(",\"outPrimaryRel\":"); jw.str(out_primary_rel);
        jw.raw(",\"outSourcemapRel\":"); jw.str(out_sm_rel);
        jw.raw(",\"outTileDeclRel\":"); jw.str(out_tile_rel);
        jw.raw(",\"sourcemap\":"); put_json_or_null(jw, sm_txt);
        jw.raw(",\"report\":{");
        jw.key("ok"); jw.boolean(rep.ok != 0); jw.ch(',');
        jw.key("kind"); jw.str_c(rep.kind[0] ? rep.kind : vscript_doc_kind(rel_norm)); jw.ch(',');
        jw.key("inputRel"); jw.str(rel_norm); jw.ch(',');
        jw.key("outPrimaryRel"); jw.str(out_primary_rel); jw.ch(',');
        jw.key("outSourcemapRel"); jw.str(out_sm_rel); jw.ch(',');
        jw.key("outTileDeclRel"); jw.str(out_tile_rel); jw.ch(',');
        jw.key("nodeCount"); jw.i64(rep.node_count); jw.ch(',');
        jw.key("node_count"); jw.i64(rep.node_count); jw.ch(',');
        jw.key("wireCount"); jw.i64(rep.wire_count); jw.ch(',');
        jw.key("wire_count"); jw.i64(rep.wire_count); jw.ch(',');
        jw.key("stateCount"); jw.i64(rep.state_count); jw.ch(',');
        jw.key("state_count"); jw.i64(rep.state_count); jw.ch(',');
        jw.key("transitionCount"); jw.i64(rep.transition_count); jw.ch(',');
        jw.key("transition_count"); jw.i64(rep.transition_count); jw.ch(',');
        jw.key("trackCount"); jw.i64(rep.track_count); jw.ch(',');
        jw.key("track_count"); jw.i64(rep.track_count); jw.ch(',');
        jw.key("markerCount"); jw.i64(rep.marker_count); jw.ch(',');
        jw.key("marker_count"); jw.i64(rep.marker_count); jw.ch(',');
        jw.key("clampedFrameEvents"); jw.i64(rep.clamped_frame_events); jw.ch(',');
        jw.key("clamped_frame_events"); jw.i64(rep.clamped_frame_events); jw.ch(',');
        jw.key("generatedLines"); jw.i64(rep.generated_lines); jw.ch(',');
        jw.key("generated_lines"); jw.i64(rep.generated_lines); jw.ch(',');
        jw.key("coopSimPassed"); jw.boolean(rep.coop_sim_passed != 0); jw.ch(',');
        jw.key("coop_sim_passed"); jw.i64(rep.coop_sim_passed); jw.ch(',');
        jw.key("elapsedMs"); jw.f64(rep.elapsed_ms); jw.ch(',');
        jw.key("elapsed_ms"); jw.f64(rep.elapsed_ms);
        jw.raw("},\"diagnostics\":");
        append_diags_array(jw, diags);
        if (!err.empty()) { jw.raw(",\"error\":"); jw.str(err); }
        jw.ch('}');
        df_diag_list_free(&diags);
        df_ui_post_json(app, jw.buf);

        if (wrote) {
            post_project_tree(app);
            if (!app->open_rel_path.empty() &&
                (same_rel_ci(app->open_rel_path, out_primary_rel) ||
                 same_rel_ci(app->open_rel_path, out_tile_rel) ||
                 same_rel_ci(app->open_rel_path, rel_norm))) {
                send_file_loaded(app, app->open_rel_path);
            }
        }
        return;
    }

    if (cmd == "vscriptInspectLua") {
        std::string req_rel = msg.str("relPath", app->open_rel_path.c_str());
        std::string rel_norm, abs_path;
        bool jailed = jail_mod_path(app, req_rel, rel_norm, abs_path) && ends_with_ci(rel_norm, ".lua");
        df_diag_list_t diags;
        df_diag_list_init(&diags);
        char *info_json = jailed
            ? df_vscript_inspect_lua_json(&app->core, app->active_mod_dir.c_str(), abs_path.c_str(), &diags)
            : nullptr;
        std::string body = (info_json && info_json[0]) ? std::string(info_json) : std::string();
        if (info_json) free(info_json);

        DfJVal probe;
        bool valid = !body.empty() && df_ui_json_parse(body, probe);
        DfJWriter jw;
        jw.raw("{\"kind\":\"vscriptInspectResult\",\"ok\":"); jw.boolean(valid);
        jw.raw(",\"relPath\":"); jw.str(jailed ? rel_norm : req_rel);
        jw.raw(",\"info\":");
        if (valid) jw.raw(body.c_str());
        else jw.raw("{\"ok\":false,\"has_visual_sidecar\":false,\"requires\":[],\"events\":[],\"enemies\":[],\"weapons\":[],\"api_calls\":[],\"node_line_map\":{}}");
        jw.raw(",\"diagnostics\":"); append_diags_array(jw, diags);
        jw.ch('}');
        df_diag_list_free(&diags);
        df_ui_post_json(app, jw.buf);
        return;
    }

    if (cmd == "gizmoList") {
        std::string req_rel = msg.str("relPath", app->open_rel_path.c_str());
        std::string rel_norm, dummy_abs;
        if (!req_rel.empty() && !jail_mod_path(app, req_rel, rel_norm, dummy_abs)) {
            df_ui_normalize_rel_path(req_rel, rel_norm);
        }
        app->vp_gizmos_ready = false;
        int authored = sync_gizmos_from_doc(app, rel_norm);
        post_gizmo_list(app, rel_norm, authored);
        return;
    }

    if (cmd == "gizmoApply") {
        apply_gizmo_and_post(app, msg, false);
        return;
    }

    /* 14. Interactive 3D Viewport Spatial Gizmo Manipulation & Timeline Frame Scrubbing */
    if (cmd == "viewportSetFrame") {
        int frame = msg.integer("frame", 0);
        int total = msg.integer("totalFrames", 0);
        df_ui_viewport_set_frame(app, frame, total);
        DfJWriter jw;
        jw.raw("{\"kind\":\"viewportFrameSet\",\"frame\":"); jw.i64(app->vp_frame);
        jw.raw(",\"totalFrames\":"); jw.i64(app->vp_total_frames);
        jw.raw(",\"phase\":"); jw.f64(df_ui_viewport_frame_phase(app->vp_frame, app->vp_total_frames));
        jw.ch('}');
        df_ui_post_json(app, jw.buf);
        return;
    }

    if (cmd == "viewportGizmoPick") {
        std::string op = msg.str("op", "hover");
        std::string asset = msg.str("asset", app->open_rel_path.c_str());
        if (!app->vp_gizmos_ready || app->vp_gizmo_asset != asset) {
            sync_gizmos_from_doc(app, asset);
        }
        int shade = std::clamp(msg.integer("mode", 0), 0, 9);
        unsigned overlays = (unsigned)msg.integer("overlays", (int)DF_VP_OVERLAY_GRID);
        df_viewport_camera_t cam;
        int w = 640, h = 400;
        float sx = 0.0f, sy = 0.0f;
        parse_viewport_pointer(msg, cam, w, h, sx, sy);

        DfVpPick pick = df_ui_viewport_pick_gizmo(app->vp_gizmos, app->vp_selected, overlays, shade, cam, w, h, sx, sy);
        bool changed = (app->vp_hover_gizmo != pick.gizmo || app->vp_hover_handle != pick.handle);
        app->vp_hover_gizmo = pick.gizmo;
        app->vp_hover_handle = pick.handle;

        bool hit = (pick.handle != DF_VP_HANDLE_NONE && pick.gizmo >= 0);
        if (op == "down") {
            if (hit) {
                if (app->vp_selected != pick.gizmo) changed = true;
                app->vp_selected = pick.gizmo;
                hit = df_ui_viewport_begin_drag(app->vp_drag, app->vp_gizmos, pick, cam, w, h, sx, sy);
            } else {
                app->vp_drag = DfVpDrag();
            }
        }

        DfJWriter jw;
        jw.raw("{\"kind\":\"viewportGizmoPicked\",\"op\":"); jw.str(op);
        jw.raw(",\"reqSeq\":"); jw.i64(msg.integer("reqSeq", 0));
        jw.raw(",\"hit\":"); jw.boolean(hit);
        jw.raw(",\"changed\":"); jw.boolean(changed);
        jw.raw(",\"gizmoIndex\":"); jw.i64(pick.gizmo);
        jw.raw(",\"handle\":"); jw.str_c(df_ui_viewport_handle_name(pick.handle));
        jw.raw(",\"gizmo\":");
        int gidx = hit ? pick.gizmo : app->vp_selected;
        if (gidx >= 0 && (size_t)gidx < app->vp_gizmos.size()) {
            write_gizmo_json(jw, app, gidx, hit ? pick.handle : DF_VP_HANDLE_NONE);
        } else {
            jw.raw("null");
        }
        jw.ch('}');
        df_ui_post_json(app, jw.buf);
        return;
    }

    if (cmd == "viewportGizmoDrag") {
        df_viewport_camera_t cam;
        int w = 640, h = 400;
        float sx = 0.0f, sy = 0.0f;
        parse_viewport_pointer(msg, cam, w, h, sx, sy);
        bool ok = df_ui_viewport_drag_gizmo(app->vp_drag, app->vp_gizmos, cam, w, h, sx, sy);

        DfJWriter jw;
        jw.raw("{\"kind\":\"viewportGizmoDragged\",\"ok\":"); jw.boolean(ok);
        jw.raw(",\"gizmoIndex\":"); jw.i64(app->vp_drag.gizmo);
        jw.raw(",\"handle\":"); jw.str_c(df_ui_viewport_handle_name(app->vp_drag.handle));
        jw.raw(",\"gizmo\":");
        if (app->vp_drag.gizmo >= 0 && (size_t)app->vp_drag.gizmo < app->vp_gizmos.size()) {
            write_gizmo_json(jw, app, app->vp_drag.gizmo, app->vp_drag.handle);
        } else {
            jw.raw("null");
        }
        jw.ch('}');
        df_ui_post_json(app, jw.buf);
        return;
    }

    if (cmd == "viewportGizmoCommit") {
        apply_gizmo_and_post(app, msg, true);
        return;
    }

    if (cmd == "viewportGizmoCancel") {
        df_ui_viewport_cancel_drag(app->vp_drag, app->vp_gizmos);
        DfJWriter jw;
        jw.raw("{\"kind\":\"viewportGizmoCancelled\",\"selected\":"); jw.i64(app->vp_selected);
        jw.raw(",\"gizmo\":");
        if (app->vp_selected >= 0 && (size_t)app->vp_selected < app->vp_gizmos.size()) {
            write_gizmo_json(jw, app, app->vp_selected, DF_VP_HANDLE_NONE);
        } else {
            jw.raw("null");
        }
        jw.ch('}');
        df_ui_post_json(app, jw.buf);
        return;
    }

    /* 15. Full-Window PNG Screenshot Capture & Headless Smoke Completion */
    if (cmd == "captureScreenshot") {
        std::string name = msg.str("name", "");
        std::string target_path;
        if (!name.empty() && !app->screenshot_dir.empty() &&
            name.find("..") == std::string::npos &&
            name.find('/') == std::string::npos &&
            name.find('\\') == std::string::npos &&
            name.find(':') == std::string::npos) {
            df_ui_ensure_dir(app->screenshot_dir);
            target_path = df_ui_join_path(app->screenshot_dir, name);
        } else if (!app->screenshot_target_path.empty()) {
            target_path = app->screenshot_target_path;
        }

        if (!target_path.empty() && !app->screenshot_in_flight) {
            df_ui_request_screenshot(app, target_path, false);
        } else {
            df_ui_post_json(app, "{\"kind\":\"screenshotCaptured\",\"ok\":true}");
        }
        return;
    }

    if (cmd == "headlessSmokeDone") {
        app->smoke_passed = msg.boolean("ok", false);
        app->smoke_error = msg.str("error", "");
        app->smoke_receipt_json = utf8_json;
        app->smoke_finished = true;

        if (app->opts.headless_dump_json_path && app->opts.headless_dump_json_path[0]) {
            df_ui_write_file_atomic(app->opts.headless_dump_json_path,
                                    utf8_json.data(), utf8_json.size());
        }

        if (!app->screenshot_target_path.empty() && !app->screenshot_captured && !app->screenshot_in_flight) {
            df_ui_request_screenshot(app, app->screenshot_target_path, true);
        } else if (!app->screenshot_in_flight && app->hwnd) {
            PostMessageW(app->hwnd, WM_CLOSE, 0, 0);
        }
        return;
    }
}
