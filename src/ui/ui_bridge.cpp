/* ui_bridge.cpp -- C++20 <-> WebView2 JSON RPC bridge for the Doomforge Desktop IDE Shell.
 * Connects Studio Menubar, Mod Switcher, New Mod Dialog (7 templates), Save Mod As,
 * Open Mod Folder, Asset Importer, Budget & Engine Pools inspector, comment-preserving CST
 * Code & Property Inspector, 7-Layer Offline Verifier & Lua Co-op Simulator, Quick-Fix
 * auto-repair, AI Proposal Review queue, the Phase 6 df_vscript visual authoring RPCs, and
 * the interactive 3D viewport spatial gizmo + timeline frame-scrub RPCs.
 * Pure 7-bit ASCII.
 */
#include "ui_internal.h"
#include "../cli/cli_internal.h"
#include "../episode/df_episode.h"
#include "../workbenches/df_workbenches.h"
#include "../importers/df_importers.h"
#include "../mounts/df_mounts.h"
#include "../vscript/df_vscript.h"
#include "../composer/df_composer.h"
#include "../codeintel/df_code_intel.h"
#include "../cook/model/df_model_ext.h"

#include <shellapi.h>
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

static bool is_decl_like_rel_path(const std::string &rel)
{
    static const char *const k_decl_exts[] = {
        ".decl", ".tdef", ".ebolt", ".flare", ".ribbon", ".vo", ".walkik",
        ".def", ".m2", ".af", ".aweb", ".md6def", ".prt", ".fx", ".env",
        ".cloth", ".break", ".skin", ".sndshd", ".vset", ".vmtr"
    };
    for (const char *ext : k_decl_exts) {
        if (ends_with_ci(rel, ext)) return true;
    }
    return false;
}

static bool is_known_binary_rel_path(const std::string &rel)
{
    if (rel.find(".baas_") != std::string::npos) return true;
    static const char *const k_bin_exts[] = {
        ".bmodel", ".bmd6model", ".bmd6skl", ".bmd6anim", ".dmodel", ".pmodel",
        ".bimage", ".mega2", ".bnk", ".wem", ".wav", ".bcm", ".sbsp",
        ".ambientsh", ".bswf", ".dat", ".idf", ".png", ".tga", ".jpg", ".jpeg",
        ".bmp", ".hdr", ".exr", ".glb", ".fbx", ".ttf", ".otf", ".zip", ".rawmap"
    };
    for (const char *ext : k_bin_exts) {
        if (ends_with_ci(rel, ext)) return true;
    }
    return false;
}

static std::string classify_file_category(const std::string &rel)
{
    if (_strnicmp(rel.c_str(), ".studio/sources/", 16) == 0) return "source";
    if (_strnicmp(rel.c_str(), ".studio/recipes/", 16) == 0 ||
        _strnicmp(rel.c_str(), ".studio/worlds/", 15) == 0 ||
        _strnicmp(rel.c_str(), ".studio/huds/", 13) == 0 ||
        _strnicmp(rel.c_str(), ".studio/actors/", 15) == 0 ||
        _strnicmp(rel.c_str(), ".studio/weapons/", 16) == 0 ||
        _strnicmp(rel.c_str(), ".studio/fx/", 11) == 0) return "recipe";
    if (is_decl_like_rel_path(rel)) return "decl";
    if (ends_with_ci(rel, ".lua")) return "lua";
    if (ends_with_ci(rel, ".json") || ends_with_ci(rel, ".md6rig")) return "json";
    if (ends_with_ci(rel, ".fga") || ends_with_ci(rel, ".map") || ends_with_ci(rel, ".lang")) return "source";
    if (ends_with_ci(rel, ".bmodel") || ends_with_ci(rel, ".bmd6model") ||
        ends_with_ci(rel, ".bmd6skl") || ends_with_ci(rel, ".bmd6anim") ||
        ends_with_ci(rel, ".dmodel") || ends_with_ci(rel, ".pmodel")) return "model";
    if (ends_with_ci(rel, ".bimage") || ends_with_ci(rel, ".mega2") ||
        ends_with_ci(rel, ".png") || ends_with_ci(rel, ".tga")) return "image";
    if (ends_with_ci(rel, ".bnk") || ends_with_ci(rel, ".wem") || ends_with_ci(rel, ".wav")) return "audio";
    if (ends_with_ci(rel, ".bcm") || ends_with_ci(rel, ".sbsp") ||
        ends_with_ci(rel, ".ambientsh") || rel.find(".baas_") != std::string::npos) return "world";
    if (ends_with_ci(rel, ".bswf") || ends_with_ci(rel, ".dat") || ends_with_ci(rel, ".idf")) return "swf";
    return "other";
}

static bool is_text_editable_file(const std::string &rel, const std::vector<uint8_t> &bytes)
{
    if (is_decl_like_rel_path(rel) || ends_with_ci(rel, ".lua") ||
        ends_with_ci(rel, ".json") || ends_with_ci(rel, ".md6rig") ||
        ends_with_ci(rel, ".lang") || ends_with_ci(rel, ".md") ||
        ends_with_ci(rel, ".txt") || ends_with_ci(rel, ".cfg") ||
        ends_with_ci(rel, ".gitignore") || ends_with_ci(rel, ".fgd") ||
        ends_with_ci(rel, ".obj") || ends_with_ci(rel, ".map") ||
        ends_with_ci(rel, ".fga")) {
        return true;
    }
    if (is_known_binary_rel_path(rel)) return false;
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
    jw.ch(',');
    jw.key("unitCatalog");
    if (!app->active_mod_dir.empty()) {
        df_diag_list_t udiags;
        df_diag_list_init(&udiags);
        char *uc_json = df_core_inspect_unit_assets_json(&app->core, app->active_mod_dir.c_str(), 0, &udiags);
        df_diag_list_free(&udiags);
        if (uc_json && uc_json[0]) {
            jw.raw(uc_json);
        } else {
            jw.raw("{\"ok\":false,\"units\":[],\"unreferencedFiles\":[],\"fileReasons\":{}}");
        }
        free(uc_json);
    } else {
        jw.raw("{\"ok\":true,\"buildOk\":true,\"unitCount\":0,\"unreferencedCount\":0,\"units\":[],\"unreferencedFiles\":[],\"fileReasons\":{}}");
    }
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
    std::string binary_format;
    std::string hex_preview;
    std::vector<CstFieldPreview> fields;
    if (editable) {
        text.assign(reinterpret_cast<const char *>(bytes.data()), bytes.size());
        if (is_decl_like_rel_path(rel_slash) || ends_with_ci(rel_slash, ".json") || ends_with_ci(rel_slash, ".md6rig")) {
            extract_cst_inspector_fields(rel_slash, text, fields);
        }
    } else {
        /* Structured DOOM 2016 cooked binary decompilation + formatted hex+ASCII dump */
        char fmt_buf[64] = {0};
        char *decomp_c = nullptr;
        char *hex_c = nullptr;
        if (df_code_intel_decompile_binary(rel_slash.c_str(), bytes.data(), bytes.size(),
                                           fmt_buf, sizeof(fmt_buf), &decomp_c, &hex_c)) {
            binary_format = fmt_buf;
            if (decomp_c) text = decomp_c;
            if (hex_c) hex_preview = hex_c;
        }
        std::free(decomp_c);
        std::free(hex_c);
    }

    DfJWriter jw;
    jw.raw("{\"kind\":\"fileLoaded\",");
    jw.key("relPath"); jw.str(rel_slash); jw.ch(',');
    jw.key("category"); jw.str(classify_file_category(rel_slash)); jw.ch(',');
    jw.key("size"); jw.u64((unsigned long long)bytes.size()); jw.ch(',');
    jw.key("editable"); jw.boolean(editable); jw.ch(',');
    jw.key("binaryFormat"); jw.str(binary_format); jw.ch(',');
    jw.key("content"); jw.str(text); jw.ch(',');
    jw.key("hexPreview"); jw.str(hex_preview); jw.ch(',');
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
    app->vp_world = DfVpWorldScene();
    app->vp_composer = DfVpComposerOverlay();
    df_ui_phase8_on_mod_opened(app, app->active_mod_dir);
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

static void collect_mod_files_rel_rec(const std::string &abs_dir, const std::string &rel_pfx,
                                      std::vector<std::string> &out)
{
    if (out.size() >= 4000) return;
    std::wstring pat = df_ui_widen(abs_dir + "\\*");
    WIN32_FIND_DATAW fd;
    HANDLE h = FindFirstFileW(pat.c_str(), &fd);
    if (h == INVALID_HANDLE_VALUE) return;
    do {
        if (wcscmp(fd.cFileName, L".") == 0 || wcscmp(fd.cFileName, L"..") == 0) continue;
        std::string name = df_ui_narrow(fd.cFileName);
        if (name == ".git" || name == ".local" || name == ".cache") continue;
        std::string child_abs = abs_dir + "\\" + name;
        std::string child_rel = rel_pfx.empty() ? name : (rel_pfx + "/" + name);
        if (fd.dwFileAttributes & FILE_ATTRIBUTE_DIRECTORY) {
            collect_mod_files_rel_rec(child_abs, child_rel, out);
        } else {
            out.push_back(child_rel);
        }
    } while (FindNextFileW(h, &fd) && out.size() < 4000);
    FindClose(h);
}

static void collect_mod_files_rel(const std::string &mod_dir, std::vector<std::string> &out)
{
    out.clear();
    if (mod_dir.empty()) return;
    collect_mod_files_rel_rec(mod_dir, "", out);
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

/* -------------------------------------------------------------------------
 * Phase 7: World & Terrain Builder (df_worldedit_*) and Visual Composers
 * (df_composer_*) Bridge Helpers + Bootstrap Fallbacks
 * ------------------------------------------------------------------------- */

static std::string sanitize_slug_id(const std::string &raw, const char *def_name)
{
    std::string out;
    for (char c : raw) {
        if (std::isalnum((unsigned char)c) || c == '_' || c == '-') out.push_back(c);
        else if (c == ' ' && !out.empty() && out.back() != '_') out.push_back('_');
    }
    while (!out.empty() && (out.back() == '_' || out.back() == '-')) out.pop_back();
    return out.empty() ? std::string(def_name ? def_name : "main") : out;
}

static const char *composer_subdir_for_domain(const std::string &domain)
{
    if (_stricmp(domain.c_str(), "hud") == 0) return ".studio/huds";
    if (_stricmp(domain.c_str(), "enemy") == 0) return ".studio/actors";
    if (_stricmp(domain.c_str(), "weapon") == 0) return ".studio/weapons";
    if (_stricmp(domain.c_str(), "fx") == 0) return ".studio/fx";
    return "";
}

static std::string composer_suffix_for_domain(const std::string &domain)
{
    if (_stricmp(domain.c_str(), "hud") == 0) return ".hud.json";
    if (_stricmp(domain.c_str(), "enemy") == 0) return ".enemy.json";
    if (_stricmp(domain.c_str(), "weapon") == 0) return ".weapon.json";
    if (_stricmp(domain.c_str(), "fx") == 0) return ".fx.json";
    return ".json";
}

static std::string infer_composer_domain_from_rel(const std::string &rel)
{
    if (ends_with_ci(rel, ".hud.json") || starts_with_ci(rel, ".studio/huds/")) return "hud";
    if (ends_with_ci(rel, ".enemy.json") || starts_with_ci(rel, ".studio/actors/")) return "enemy";
    if (ends_with_ci(rel, ".weapon.json") || starts_with_ci(rel, ".studio/weapons/")) return "weapon";
    if (ends_with_ci(rel, ".fx.json") || starts_with_ci(rel, ".studio/fx/")) return "fx";
    return "";
}

static void collect_world_rooms(const std::string &mod_dir, std::vector<std::string> &out_rooms)
{
    out_rooms.clear();
    std::vector<std::string> files;
    collect_vscript_docs(mod_dir, ".studio/worlds", ".world.json", files);
    for (const std::string &rel : files) {
        size_t slash = rel.find_last_of('/');
        std::string fname = (slash == std::string::npos) ? rel : rel.substr(slash + 1);
        if (ends_with_ci(fname, ".world.json") && fname.size() > 11) {
            out_rooms.push_back(fname.substr(0, fname.size() - 11));
        }
    }
}

/* Serialize current DfVpWorldScene into clean human-readable .world.json (used ONLY when
 * worldedit_bootstrap.cpp stub returns 0 with 0 diagnostics during standalone worktree tests). */
static std::string serialize_world_scene_doc_json(const DfVpWorldScene &ws)
{
    DfJWriter jw;
    jw.raw("{\n  \"schema\": \"doomforge.world/1\",\n  \"room_name\": ");
    jw.str(ws.room_name);
    jw.raw(",\n  \"template\": ");
    jw.str(ws.template_id);
    jw.raw(",\n  \"nav_hull\": ");
    jw.str(ws.nav_hull);
    jw.raw(",\n  \"explicit_empty\": ");
    jw.boolean(ws.template_id == "empty_grid");
    jw.raw(",\n  \"brushes\": [");
    for (size_t i = 0; i < ws.brushes.size(); i++) {
        const DfVpWorldBrush &b = ws.brushes[i];
        if (i > 0) jw.ch(',');
        jw.raw("\n    {");
        jw.key("id"); jw.str(b.id); jw.ch(',');
        jw.key("shape"); jw.str(b.shape); jw.ch(',');
        jw.key("material"); jw.str(b.material); jw.ch(',');
        jw.key("dir"); jw.str(b.dir); jw.ch(',');
        jw.key("mins"); write_vec3(jw, b.mins); jw.ch(',');
        jw.key("maxs"); write_vec3(jw, b.maxs); jw.ch(',');
        jw.key("step_count"); jw.i64(b.step_count); jw.ch(',');
        jw.key("wall_thickness"); jw.f64(b.wall_thickness); jw.ch(',');
        jw.key("hidden"); jw.boolean(b.hidden); jw.ch(',');
        jw.key("locked"); jw.boolean(b.locked);
        jw.ch('}');
    }
    jw.raw("],\n  \"terrains\": [");
    for (size_t i = 0; i < ws.terrains.size(); i++) {
        const DfVpTerrainPatch &tp = ws.terrains[i];
        if (i > 0) jw.ch(',');
        jw.raw("\n    {");
        jw.key("id"); jw.str(tp.id); jw.ch(',');
        jw.key("origin"); write_vec3(jw, tp.origin); jw.ch(',');
        jw.key("size"); jw.ch('['); jw.f64(tp.size[0]); jw.ch(','); jw.f64(tp.size[1]); jw.raw("],");
        jw.key("cells_x"); jw.i64(tp.cells_x); jw.ch(',');
        jw.key("cells_y"); jw.i64(tp.cells_y); jw.ch(',');
        jw.key("heights"); jw.ch('[');
        for (size_t k = 0; k < tp.heights.size(); k++) {
            if (k > 0) jw.ch(',');
            jw.f64(tp.heights[k]);
        }
        jw.raw("],");
        jw.key("splats"); jw.ch('[');
        for (size_t k = 0; k < tp.splats.size(); k++) {
            if (k > 0) jw.ch(',');
            jw.f64(tp.splats[k]);
        }
        jw.raw("]}");
    }
    jw.raw("],\n  \"volumes\": [");
    for (size_t i = 0; i < ws.volumes.size(); i++) {
        const DfVpVolume &v = ws.volumes[i];
        if (i > 0) jw.ch(',');
        jw.raw("\n    {");
        jw.key("id"); jw.str(v.id); jw.ch(',');
        jw.key("kind"); jw.str(v.kind); jw.ch(',');
        jw.key("mask"); jw.str(v.mask); jw.ch(',');
        jw.key("mins"); write_vec3(jw, v.mins); jw.ch(',');
        jw.key("maxs"); write_vec3(jw, v.maxs);
        if (v.has_target) { jw.ch(','); jw.key("target"); write_vec3(jw, v.target); }
        if (v.radius > 0.0f) { jw.ch(','); jw.key("radius"); jw.f64(v.radius); }
        jw.ch('}');
    }
    jw.raw("],\n  \"scale_refs\": [");
    for (size_t i = 0; i < ws.scale_refs.size(); i++) {
        const DfVpScaleRef &sr = ws.scale_refs[i];
        if (i > 0) jw.ch(',');
        jw.raw("\n    {");
        jw.key("id"); jw.str(sr.id); jw.ch(',');
        jw.key("kind"); jw.str(sr.kind); jw.ch(',');
        jw.key("pos"); write_vec3(jw, sr.pos); jw.ch(',');
        jw.key("yaw"); jw.f64(sr.yaw_deg);
        jw.ch('}');
    }
    jw.raw("]\n}\n");
    return jw.buf;
}

static std::string serialize_world_preview_from_vp(const DfVpWorldScene &ws)
{
    DfJWriter jw;
    jw.raw("{\"ok\":true,\"room_name\":"); jw.str(ws.room_name);
    jw.raw(",\"nav_hull\":"); jw.str(ws.nav_hull);
    jw.raw(",\"brushes\":[");
    for (size_t i = 0; i < ws.brushes.size(); i++) {
        const DfVpWorldBrush &b = ws.brushes[i];
        if (i > 0) jw.ch(',');
        jw.ch('{');
        jw.key("id"); jw.str(b.id); jw.ch(',');
        jw.key("shape"); jw.str(b.shape); jw.ch(',');
        jw.key("material"); jw.str(b.material); jw.ch(',');
        jw.key("dir"); jw.str(b.dir); jw.ch(',');
        jw.key("mins"); write_vec3(jw, b.mins); jw.ch(',');
        jw.key("maxs"); write_vec3(jw, b.maxs); jw.ch(',');
        jw.key("step_count"); jw.i64(b.step_count); jw.ch(',');
        jw.key("wall_thickness"); jw.f64(b.wall_thickness);
        jw.ch('}');
    }
    jw.raw("],\"terrains\":[");
    int steep_total = 0;
    for (size_t i = 0; i < ws.terrains.size(); i++) {
        const DfVpTerrainPatch &tp = ws.terrains[i];
        if (i > 0) jw.ch(',');
        jw.ch('{');
        jw.key("id"); jw.str(tp.id); jw.ch(',');
        jw.key("origin"); write_vec3(jw, tp.origin); jw.ch(',');
        jw.key("size"); jw.ch('['); jw.f64(tp.size[0]); jw.ch(','); jw.f64(tp.size[1]); jw.raw("],");
        jw.key("cells_x"); jw.i64(tp.cells_x); jw.ch(',');
        jw.key("cells_y"); jw.i64(tp.cells_y); jw.ch(',');
        jw.key("heights"); jw.ch('[');
        for (size_t k = 0; k < tp.heights.size(); k++) {
            if (k > 0) jw.ch(',');
            jw.f64(tp.heights[k]);
        }
        jw.raw("],\"steep_cells\":[");
        for (size_t k = 0; k < tp.steep_cells.size(); k++) {
            if (k > 0) jw.ch(',');
            jw.i64(tp.steep_cells[k] ? 1 : 0);
            if (tp.steep_cells[k]) steep_total++;
        }
        jw.raw("]}");
    }
    jw.raw("],\"volumes\":[");
    int shadow_slices = 0;
    for (size_t i = 0; i < ws.volumes.size(); i++) {
        const DfVpVolume &v = ws.volumes[i];
        if (v.kind == "light_point") shadow_slices += 6;
        else if (v.kind == "light_spot") shadow_slices += 1;
        if (i > 0) jw.ch(',');
        jw.ch('{');
        jw.key("id"); jw.str(v.id); jw.ch(',');
        jw.key("kind"); jw.str(v.kind); jw.ch(',');
        jw.key("mask"); jw.str(v.mask); jw.ch(',');
        jw.key("mins"); write_vec3(jw, v.mins); jw.ch(',');
        jw.key("maxs"); write_vec3(jw, v.maxs);
        if (v.has_target) { jw.ch(','); jw.key("target"); write_vec3(jw, v.target); }
        jw.ch('}');
    }
    jw.raw("],\"scale_refs\":[");
    for (size_t i = 0; i < ws.scale_refs.size(); i++) {
        const DfVpScaleRef &sr = ws.scale_refs[i];
        if (i > 0) jw.ch(',');
        jw.ch('{');
        jw.key("id"); jw.str(sr.id); jw.ch(',');
        jw.key("kind"); jw.str(sr.kind); jw.ch(',');
        jw.key("pos"); write_vec3(jw, sr.pos); jw.ch(',');
        jw.key("yaw"); jw.f64(sr.yaw_deg);
        jw.ch('}');
    }
    jw.raw("],\"nav_polys\":[");
    for (size_t i = 0; i < ws.nav_polys.size(); i++) {
        const DfVpNavPoly &np = ws.nav_polys[i];
        if (i > 0) jw.ch(',');
        jw.raw("{\"verts\":[");
        for (size_t k = 0; k + 2 < np.xyz.size(); k += 3) {
            if (k > 0) jw.ch(',');
            jw.ch('[');
            jw.f64(np.xyz[k]); jw.ch(','); jw.f64(np.xyz[k + 1]); jw.ch(','); jw.f64(np.xyz[k + 2]);
            jw.ch(']');
        }
        jw.raw("]}");
    }
    jw.raw("],\"traversal_arcs\":[");
    for (size_t i = 0; i < ws.traversal_arcs.size(); i++) {
        const DfVpTraversalArc &a = ws.traversal_arcs[i];
        if (i > 0) jw.ch(',');
        jw.ch('{');
        jw.key("kind"); jw.str(a.kind); jw.ch(',');
        jw.key("start"); write_vec3(jw, a.start); jw.ch(',');
        jw.key("end"); write_vec3(jw, a.end); jw.ch(',');
        jw.key("apex_z"); jw.f64(a.apex_z); jw.ch(',');
        jw.key("bidirectional"); jw.boolean(a.bidirectional);
        jw.ch('}');
    }
    jw.raw("],\"shadow_slices_used\":"); jw.i64(shadow_slices);
    jw.raw(",\"walkable_nav_polys\":"); jw.i64((long long)ws.nav_polys.size());
    jw.raw(",\"steep_unwalkable_cells\":"); jw.i64(steep_total);
    jw.ch('}');
    return jw.buf;
}

static bool is_empty_world_preview_bootstrap(const std::string &preview_txt)
{
    DfJVal p;
    if (!df_ui_json_parse(preview_txt, p) || p.type != DfJType::Object) return true;
    const DfJVal *b = p.get("brushes");
    const DfJVal *t = p.get("terrains");
    const DfJVal *v = p.get("volumes");
    bool b_empty = (!b || b->type != DfJType::Array || b->arr.empty());
    bool t_empty = (!t || t->type != DfJType::Array || t->arr.empty());
    bool v_empty = (!v || v->type != DfJType::Array || v->arr.empty());
    return b_empty && t_empty && v_empty;
}

static bool is_empty_composer_preview_bootstrap(const std::string &preview_txt)
{
    DfJVal p;
    if (!df_ui_json_parse(preview_txt, p) || p.type != DfJType::Object) return true;
    static const char *const kKeys[] = {"trajectories", "particles", "vectors", "spread", "recoil", "widgets"};
    for (const char *k : kKeys) {
        const DfJVal *a = p.get(k);
        if (a && a->type == DfJType::Array && !a->arr.empty()) return false;
    }
    return true;
}

static std::string serialize_composer_preview_from_vp(const DfVpComposerOverlay &co)
{
    DfJWriter jw;
    jw.raw("{\"ok\":true,\"domain\":"); jw.str(co.domain);
    jw.raw(",\"trajectories\":[");
    for (size_t i = 0; i < co.trajectories.size(); i++) {
        const DfVpTrajectoryArc &tr = co.trajectories[i];
        if (i > 0) jw.ch(',');
        jw.raw("{\"splash_radius\":"); jw.f64(tr.splash_radius);
        jw.raw(",\"color\":"); write_vec3(jw, tr.color);
        if (tr.has_impact) { jw.raw(",\"impact\":"); write_vec3(jw, tr.impact_pos); }
        jw.raw(",\"points\":[");
        for (size_t k = 0; k + 2 < tr.points_xyz.size(); k += 3) {
            if (k > 0) jw.ch(',');
            jw.ch('[');
            jw.f64(tr.points_xyz[k]); jw.ch(','); jw.f64(tr.points_xyz[k + 1]); jw.ch(','); jw.f64(tr.points_xyz[k + 2]);
            jw.ch(']');
        }
        jw.raw("]}");
    }
    jw.raw("],\"particles\":[");
    for (size_t i = 0; i < co.particles.size(); i++) {
        const DfVpParticleSample &ps = co.particles[i];
        if (i > 0) jw.ch(',');
        jw.raw("{\"pos\":"); write_vec3(jw, ps.pos);
        jw.raw(",\"size\":"); jw.f64(ps.size);
        jw.raw(",\"alpha\":"); jw.f64(ps.alpha);
        jw.raw(",\"color\":"); write_vec3(jw, ps.color);
        jw.ch('}');
    }
    jw.raw("],\"vectors\":[");
    for (size_t i = 0; i < co.vectors.size(); i++) {
        const DfVpVectorArrow &va = co.vectors[i];
        if (i > 0) jw.ch(',');
        jw.raw("{\"pos\":"); write_vec3(jw, va.pos);
        jw.raw(",\"vel\":"); write_vec3(jw, va.vel);
        jw.ch('}');
    }
    jw.raw("],\"ribbons\":[");
    for (size_t i = 0; i < co.ribbons.size(); i++) {
        const DfVpRibbonTrail &rb = co.ribbons[i];
        if (i > 0) jw.ch(',');
        jw.raw("{\"points\":[");
        for (size_t k = 0; k + 2 < rb.points_xyz.size(); k += 3) {
            if (k > 0) jw.ch(',');
            jw.ch('[');
            jw.f64(rb.points_xyz[k]); jw.ch(','); jw.f64(rb.points_xyz[k + 1]); jw.ch(','); jw.f64(rb.points_xyz[k + 2]);
            jw.ch(']');
        }
        jw.raw("]}");
    }
    jw.raw("],\"spread\":[],\"recoil\":[],\"widgets\":[]}");
    return jw.buf;
}

static bool apply_bootstrap_world_mutation(DfUiApp *app, const DfJVal &op_obj)
{
    DfVpWorldScene &ws = app->vp_world;
    std::string op = op_obj.str("op", "");
    if (op == "extrude_face") {
        std::string id = op_obj.str("id", ws.selected_id.c_str());
        int face = df_ui_viewport_face_from_name(op_obj.str("face", "+x").c_str());
        float delta = (float)op_obj.number("delta", 16.0);
        float grid = std::max(1.0f, (float)op_obj.number("grid", ws.grid_snap));
        if (face < 0 || face >= 6) return false;
        float snapped = std::round(delta / grid) * grid;
        int axis = face / 2;
        for (DfVpWorldBrush &b : ws.brushes) {
            if (b.id != id) continue;
            float thick = b.maxs[axis] - b.mins[axis];
            if (thick + snapped < 8.0f) snapped = 8.0f - thick;
            if ((face & 1) == 0) b.maxs[axis] += snapped;
            else b.mins[axis] -= snapped;
            b.custom_tris.clear();
            df_ui_viewport_rebuild_world_nav(app);
            return true;
        }
        for (DfVpVolume &v : ws.volumes) {
            if (v.id != id) continue;
            float thick = v.maxs[axis] - v.mins[axis];
            if (thick + snapped < 8.0f) snapped = 8.0f - thick;
            if ((face & 1) == 0) v.maxs[axis] += snapped;
            else v.mins[axis] -= snapped;
            df_ui_viewport_rebuild_world_nav(app);
            return true;
        }
        return false;
    }
    if (op == "add_brush") {
        DfVpWorldBrush b;
        char id_buf[32];
        snprintf(id_buf, sizeof(id_buf), "b_%zu", ws.brushes.size() + 1);
        b.id = op_obj.str("id", id_buf);
        b.shape = op_obj.str("shape", "box");
        b.material = op_obj.str("material", "textures/uac/wall_panel");
        b.dir = op_obj.str("dir", "+x");
        b.mins[0] = -128.0f; b.mins[1] = -128.0f; b.mins[2] = 0.0f;
        b.maxs[0] =  128.0f; b.maxs[1] =  128.0f; b.maxs[2] = 128.0f;
        jval_vec3(op_obj.get("mins"), b.mins);
        jval_vec3(op_obj.get("maxs"), b.maxs);
        for (int k = 0; k < 3; k++) if (b.mins[k] > b.maxs[k]) std::swap(b.mins[k], b.maxs[k]);
        b.step_count = op_obj.integer("step_count", 8);
        b.wall_thickness = (float)op_obj.number("wall_thickness", 32.0);
        ws.selected_id = b.id;
        ws.brushes.push_back(std::move(b));
        df_ui_viewport_rebuild_world_nav(app);
        return true;
    }
    if (op == "update_item") {
        std::string id = op_obj.str("id", ws.selected_id.c_str());
        for (DfVpWorldBrush &b : ws.brushes) {
            if (b.id != id) continue;
            jval_vec3(op_obj.get("mins"), b.mins);
            jval_vec3(op_obj.get("maxs"), b.maxs);
            if (op_obj.get("material")) b.material = op_obj.str("material", b.material.c_str());
            if (op_obj.get("hidden")) b.hidden = op_obj.boolean("hidden", b.hidden);
            if (op_obj.get("locked")) b.locked = op_obj.boolean("locked", b.locked);
            b.custom_tris.clear();
            df_ui_viewport_rebuild_world_nav(app);
            return true;
        }
        for (DfVpVolume &v : ws.volumes) {
            if (v.id != id) continue;
            jval_vec3(op_obj.get("mins"), v.mins);
            jval_vec3(op_obj.get("maxs"), v.maxs);
            if (op_obj.get("mask")) v.mask = op_obj.str("mask", v.mask.c_str());
            if (op_obj.get("hidden")) v.hidden = op_obj.boolean("hidden", v.hidden);
            df_ui_viewport_rebuild_world_nav(app);
            return true;
        }
        return false;
    }
    if (op == "delete_item") {
        std::string id = op_obj.str("id", "");
        for (size_t i = 0; i < ws.brushes.size(); i++) {
            if (ws.brushes[i].id == id) {
                ws.brushes.erase(ws.brushes.begin() + (ptrdiff_t)i);
                if (ws.selected_id == id) ws.selected_id = ws.brushes.empty() ? "" : ws.brushes[0].id;
                df_ui_viewport_rebuild_world_nav(app);
                return true;
            }
        }
        for (size_t i = 0; i < ws.volumes.size(); i++) {
            if (ws.volumes[i].id == id) {
                ws.volumes.erase(ws.volumes.begin() + (ptrdiff_t)i);
                df_ui_viewport_rebuild_world_nav(app);
                return true;
            }
        }
        return false;
    }
    if (op == "add_terrain") {
        DfVpTerrainPatch tp;
        char id_buf[32];
        snprintf(id_buf, sizeof(id_buf), "t%zu", ws.terrains.size() + 1);
        tp.id = op_obj.str("id", id_buf);
        jval_vec3(op_obj.get("origin"), tp.origin);
        const DfJVal *sz = op_obj.get("size");
        if (sz && sz->type == DfJType::Array && sz->arr.size() >= 2) {
            tp.size[0] = (float)sz->arr[0].nval;
            tp.size[1] = (float)sz->arr[1].nval;
        }
        tp.cells_x = std::clamp(op_obj.integer("cells_x", 32), 4, 128);
        tp.cells_y = std::clamp(op_obj.integer("cells_y", 32), 4, 128);
        df_ui_viewport_recompute_terrain_slopes(tp);
        ws.terrains.push_back(std::move(tp));
        df_ui_viewport_rebuild_world_nav(app);
        return true;
    }
    if (op == "add_volume") {
        std::string kind = op_obj.str("kind", "collision_shoot_through");
        if (kind == "scale_ref" || kind.find("slayer") != std::string::npos || kind.find("monster") != std::string::npos) {
            DfVpScaleRef sr;
            char id_buf[32];
            snprintf(id_buf, sizeof(id_buf), "sr_%zu", ws.scale_refs.size() + 1);
            sr.id = op_obj.str("id", id_buf);
            sr.kind = op_obj.str("subtype", kind == "scale_ref" ? "player_slayer_83u" : kind.c_str());
            jval_vec3(op_obj.get("pos") ? op_obj.get("pos") : op_obj.get("origin"), sr.pos);
            sr.yaw_deg = (float)op_obj.number("yaw", 0.0);
            ws.scale_refs.push_back(std::move(sr));
            return true;
        }
        DfVpVolume v;
        char id_buf[32];
        snprintf(id_buf, sizeof(id_buf), "v_%zu", ws.volumes.size() + 1);
        v.id = op_obj.str("id", id_buf);
        v.kind = kind;
        v.mask = op_obj.str("mask", kind == "collision_shoot_through" ? "0x18" : "0x19");
        v.mins[0] = -96.0f; v.mins[1] = -96.0f; v.mins[2] = 0.0f;
        v.maxs[0] =  96.0f; v.maxs[1] =  96.0f; v.maxs[2] = 128.0f;
        jval_vec3(op_obj.get("mins"), v.mins);
        jval_vec3(op_obj.get("maxs"), v.maxs);
        v.has_target = jval_vec3(op_obj.get("target"), v.target);
        v.radius = (float)op_obj.number("radius", 256.0);
        ws.volumes.push_back(std::move(v));
        df_ui_viewport_rebuild_world_nav(app);
        return true;
    }
    return false;
}

static void post_worldedit_scene_state(DfUiApp *app, const std::string &room_name,
                                       bool ok, const std::string &doc_txt,
                                       const std::string &preview_txt,
                                       const df_diag_list_t *diags_opt,
                                       const std::string &err_msg)
{
    std::vector<std::string> rooms;
    if (!app->active_mod_dir.empty()) collect_world_rooms(app->active_mod_dir, rooms);
    size_t undo_cnt = 0;
    if (!app->active_mod_dir.empty()) df_undo_count(app->active_mod_dir.c_str(), &undo_cnt);

    std::string rel_path = ".studio/worlds/" + room_name + ".world.json";
    std::string eff_preview = is_empty_world_preview_bootstrap(preview_txt)
        ? serialize_world_preview_from_vp(app->vp_world)
        : preview_txt;

    DfJWriter jw;
    jw.raw("{\"kind\":\"worldeditScene\",\"ok\":"); jw.boolean(ok);
    jw.raw(",\"roomName\":"); jw.str(room_name);
    jw.raw(",\"relPath\":"); jw.str(rel_path);
    jw.raw(",\"navHull\":"); jw.str(app->vp_world.nav_hull);
    jw.raw(",\"selectedId\":"); jw.str(app->vp_world.selected_id);
    jw.raw(",\"undoCount\":"); jw.u64((unsigned long long)undo_cnt);
    jw.raw(",\"rooms\":"); append_str_array(jw, rooms);
    jw.raw(",\"doc\":"); put_json_or_null(jw, doc_txt);
    jw.raw(",\"preview\":"); put_json_or_null(jw, eff_preview);
    if (diags_opt) { jw.raw(",\"diagnostics\":"); append_diags_array(jw, *diags_opt); }
    else { jw.raw(",\"diagnostics\":[]"); }
    if (!err_msg.empty()) { jw.raw(",\"error\":"); jw.str(err_msg); }
    jw.ch('}');
    df_ui_post_json(app, jw.buf);
}

static std::string build_bootstrap_composer_doc(const std::string &domain,
                                                const std::string &name,
                                                const std::string &tpl_id)
{
    DfJWriter jw;
    jw.raw("{\n  \"schema\": \"doomforge.composer/1\",\n  \"domain\": ");
    jw.str(domain);
    jw.raw(",\n  \"name\": ");
    jw.str(name);
    jw.raw(",\n  \"template\": ");
    jw.str(tpl_id.empty() ? "default" : tpl_id);
    if (domain == "enemy") {
        jw.raw(",\n  \"base_standin\": \"imp\",\n  \"scale\": 1.0,\n"
               "  \"projectile\": { \"speed\": 920.0, \"gravity\": 180.0, \"splash_radius\": 96.0, \"burst_count\": 3, \"fan_angle\": 22.0 }");
    } else if (domain == "weapon") {
        jw.raw(",\n  \"fire_rate_rpm\": 480,\n  \"pellet_count\": 5,\n  \"spread_deg\": 4.5,\n"
               "  \"projectile\": { \"speed\": 1800.0, \"gravity\": 40.0, \"splash_radius\": 32.0, \"burst_count\": 5, \"fan_angle\": 9.0 }");
    } else if (domain == "fx") {
        jw.raw(",\n  \"field_preset\": ");
        jw.str(tpl_id.empty() ? "vortex_portal_fga" : tpl_id);
        jw.raw(",\n  \"stages\": [ { \"type\": \"FX_PARTICLE\", \"count\": 48 }, { \"type\": \"FX_RIBBON\", \"width\": 3.0 } ]");
    } else if (domain == "hud") {
        jw.raw(",\n  \"aspect\": \"16:9\",\n  \"widgets\": ["
               "{ \"id\": \"w_hp\", \"kind\": \"progress_bar\", \"anchor\": \"bottom_left\", \"x\": 48, \"y\": -64, \"w\": 240, \"h\": 24, \"bind\": \"player.health\" }"
               "]");
    }
    jw.raw("\n}\n");
    return jw.buf;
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
    df_ui_phase8_on_init(app, boot_diags);

    if (app->opts.mod_dir && app->opts.mod_dir[0]) {
        open_project_internal(app, app->opts.mod_dir);
    }
}

void df_ui_bridge_shutdown(DfUiApp *app)
{
    if (!app) return;
    df_ui_phase8_on_shutdown(app);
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

    /* Every ~10 timer ticks (~1.5s): poll pending AI proposals */
    if ((tick % 10u) == 0u) {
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

    if (df_ui_handle_phase8_message(app, cmd, msg, utf8_json)) return;

    /* 1. Initial DOM handshake */
    if (cmd == "appReady") {
        app->webview_ready = true;
        if (app->hwnd && !app->headless_smoke) app->window_maximized = (IsZoomed(app->hwnd) != FALSE);

        DfJWriter jw;
        jw.raw("{\"kind\":\"initState\",");
        jw.key("version"); jw.str_c(DOOMFORGE_VERSION); jw.ch(',');
        jw.key("theme"); jw.str(app->current_theme); jw.ch(',');
        jw.key("maximized"); jw.boolean(app->window_maximized); jw.ch(',');
        jw.key("hasInitialProject"); jw.boolean(!app->active_mod_dir.empty()); jw.ch(',');
        jw.key("headlessSmoke"); jw.boolean(app->headless_smoke); jw.ch(',');
        jw.key("hasScreenshotTarget"); jw.boolean(!app->screenshot_target_path.empty() || !app->screenshot_dir.empty()); jw.ch(',');
        jw.key("hasScreenshotDir"); jw.boolean(!app->screenshot_dir.empty()); jw.ch(',');
        jw.key("hasDoomInstall"); jw.boolean(app->core.has_doom_install != 0); jw.ch(',');
        jw.key("doomRoot"); jw.str_c(app->core.doom_root); jw.ch(',');
        jw.key("modsRoot"); jw.str_c(app->core.mods_root); jw.ch(',');
        jw.key("usingWarp"); jw.boolean(app->render_ctx.using_warp != 0); jw.ch(',');
        jw.key("adapterName"); jw.str_c(app->render_ctx.adapter_name); jw.ch(',');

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
        df_ui_post_window_state(app);
        return;
    }

    /* 1b. Frameless Window Non-Client Drag, Edge Resize & Minimize/Maximize/Close Controls */
    if (cmd == "windowNcDrag") {
        int ht_code = df_ui_map_nc_hit(msg.str("hit", ""));
        if (ht_code != 0 && app->hwnd && !app->headless_smoke) {
            ReleaseCapture();
            SendMessageW(app->hwnd, WM_NCLBUTTONDOWN, (WPARAM)ht_code, 0);
        }
        return;
    }

    if (cmd == "windowControl") {
        std::string action = msg.str("action", "");
        if (app->hwnd && !app->headless_smoke) {
            if (action == "minimize") {
                ShowWindow(app->hwnd, SW_MINIMIZE);
            } else if (action == "toggleMaximize") {
                ShowWindow(app->hwnd, IsZoomed(app->hwnd) ? SW_RESTORE : SW_MAXIMIZE);
                df_ui_post_window_state(app);
            } else if (action == "close") {
                PostMessageW(app->hwnd, WM_CLOSE, 0, 0);
            }
        } else {
            if (action == "toggleMaximize") {
                app->window_maximized = !app->window_maximized;
                df_ui_post_window_state(app);
            }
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

    /* 3. Open / Close Project / List Installed Mods */
    if (cmd == "closeProject") {
        open_project_internal(app, "");
        return;
    }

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

    /* 5. Read / Create / Save File (+ Secondary Split-Pane Read/Save) + Comment-Preserving CST Property Edit */
    if (cmd == "readFile") {
        std::string rel;
        if (df_ui_normalize_rel_path(msg.str("relPath", ""), rel)) {
            send_file_loaded(app, rel);
        }
        return;
    }

    if (cmd == "readSecondaryFile") {
        if (app->active_mod_dir.empty()) return;
        std::string rel_slash;
        if (!df_ui_normalize_rel_path(msg.str("relPath", ""), rel_slash)) {
            DfJWriter jw;
            jw.raw("{\"kind\":\"toast\",\"tone\":\"err\",\"message\":\"Invalid secondary file path.\"}");
            df_ui_post_json(app, jw.buf);
            return;
        }
        std::string abs_path = df_ui_join_path(app->active_mod_dir, rel_slash);
        std::vector<uint8_t> bytes;
        if (!df_ui_read_file(abs_path, bytes)) {
            DfJWriter jw;
            jw.raw("{\"kind\":\"toast\",\"tone\":\"err\",\"message\":");
            jw.str("Could not open secondary file: " + rel_slash);
            jw.ch('}');
            df_ui_post_json(app, jw.buf);
            return;
        }

        bool editable = is_text_editable_file(rel_slash, bytes);
        std::string text;
        std::string binary_format;
        std::string hex_preview;
        if (editable) {
            text.assign(reinterpret_cast<const char *>(bytes.data()), bytes.size());
        } else {
            char fmt_buf[64] = {0};
            char *decomp_c = nullptr;
            char *hex_c = nullptr;
            if (df_code_intel_decompile_binary(rel_slash.c_str(), bytes.data(), bytes.size(),
                                               fmt_buf, sizeof(fmt_buf), &decomp_c, &hex_c)) {
                binary_format = fmt_buf;
                if (decomp_c) text = decomp_c;
                if (hex_c) hex_preview = hex_c;
            }
            std::free(decomp_c);
            std::free(hex_c);
        }

        DfJWriter jw;
        jw.raw("{\"kind\":\"secondaryFileLoaded\",\"ok\":true,");
        jw.key("relPath"); jw.str(rel_slash); jw.ch(',');
        jw.key("category"); jw.str(classify_file_category(rel_slash)); jw.ch(',');
        jw.key("size"); jw.u64((unsigned long long)bytes.size()); jw.ch(',');
        jw.key("editable"); jw.boolean(editable); jw.ch(',');
        jw.key("binaryFormat"); jw.str(binary_format); jw.ch(',');
        jw.key("content"); jw.str(text); jw.ch(',');
        jw.key("hexPreview"); jw.str(hex_preview);
        jw.ch('}');
        df_ui_post_json(app, jw.buf);
        return;
    }

    if (cmd == "saveSecondaryFile") {
        if (app->active_mod_dir.empty()) return;
        std::string rel_slash;
        if (!df_ui_normalize_rel_path(msg.str("relPath", ""), rel_slash)) {
            DfJWriter jw;
            jw.raw("{\"kind\":\"secondaryFileSaved\",\"ok\":false,\"relPath\":\"\",\"error\":\"Invalid relative file path.\"}");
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
                                               content.size(), "ide-secondary-editor", &diags);
        if (!ok) {
            df_undo_record_write(app->active_mod_dir.c_str(), rel_win.c_str(),
                                 reinterpret_cast<const unsigned char *>(content.data()),
                                 content.size(), "ide-secondary-editor", &diags);
            ok = df_ui_write_file_atomic(df_ui_join_path(app->active_mod_dir, rel_win),
                                         content.data(), content.size()) ? 1 : 0;
        }
        df_diag_list_free(&diags);

        if (ok) {
            app->pending_bus_events.clear();
            if (app->code_intel) {
                df_code_intel_notify_file_changed(app->code_intel, rel_slash.c_str());
            }
        }

        size_t undo_cnt = 0;
        df_undo_count(app->active_mod_dir.c_str(), &undo_cnt);

        DfJWriter jw;
        jw.raw("{\"kind\":\"secondaryFileSaved\",\"relPath\":");
        jw.str(rel_slash);
        jw.raw(",\"ok\":"); jw.boolean(ok != 0);
        jw.raw(",\"undoCount\":"); jw.u64((unsigned long long)undo_cnt);
        jw.ch('}');
        df_ui_post_json(app, jw.buf);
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
            app->pending_bus_events.clear();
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
            app->pending_bus_events.clear();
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
            app->pending_bus_events.clear();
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

            /* Refresh Phase 7 3D World / Terrain scene or Composer overlay if Ctrl+Z touched a sidecar */
            if (ends_with_ci(norm_rel, ".world.json") || (app->vp_world.active && !app->vp_world.room_name.empty())) {
                std::string rname = app->vp_world.room_name;
                if (ends_with_ci(norm_rel, ".world.json")) {
                    size_t sl = norm_rel.find_last_of('/');
                    std::string fn = (sl == std::string::npos) ? norm_rel : norm_rel.substr(sl + 1);
                    if (fn.size() > 11) rname = fn.substr(0, fn.size() - 11);
                }
                if (!rname.empty()) {
                    std::string wrel = ".studio/worlds/" + rname + ".world.json";
                    std::string wdoc = read_mod_text(app, wrel);
                    df_diag_list_t pdiags;
                    df_diag_list_init(&pdiags);
                    char *pjson = df_worldedit_preview_json(&app->core, app->active_mod_dir.c_str(),
                                                            rname.c_str(), app->vp_world.nav_hull.c_str(), &pdiags);
                    std::string ptxt = (pjson && pjson[0]) ? std::string(pjson) : std::string();
                    if (pjson) free(pjson);
                    if (!wdoc.empty()) {
                        df_ui_viewport_sync_world_scene(app, rname, wdoc, ptxt);
                        post_worldedit_scene_state(app, rname, true, wdoc, ptxt, &pdiags, "");
                    }
                    df_diag_list_free(&pdiags);
                }
            } else {
                std::string cdom = infer_composer_domain_from_rel(norm_rel);
                if (!cdom.empty()) {
                    std::string cdoc = read_mod_text(app, norm_rel);
                    df_diag_list_t cdiags;
                    df_diag_list_init(&cdiags);
                    char *cp = df_composer_preview_json(&app->core, app->active_mod_dir.c_str(),
                                                        cdom.c_str(), cdoc.c_str(), &cdiags);
                    std::string cptxt = (cp && cp[0]) ? std::string(cp) : std::string();
                    if (cp) free(cp);
                    df_ui_viewport_sync_composer_overlay(app, cdom, cdoc, cptxt);
                    if (is_empty_composer_preview_bootstrap(cptxt)) {
                        cptxt = serialize_composer_preview_from_vp(app->vp_composer);
                    }
                    DfJWriter cjw;
                    cjw.raw("{\"kind\":\"composerDocLoaded\",\"ok\":true,\"domain\":"); cjw.str(cdom);
                    cjw.raw(",\"relPath\":"); cjw.str(norm_rel);
                    cjw.raw(",\"doc\":"); put_json_or_null(cjw, cdoc);
                    cjw.raw(",\"preview\":"); put_json_or_null(cjw, cptxt);
                    cjw.ch('}');
                    df_ui_post_json(app, cjw.buf);
                    df_diag_list_free(&cdiags);
                }
            }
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

    /* 10. Standalone Folder Save As, Open Mod Folder, Offline Co-op Simulator & Sandbox Arena */
    if (cmd == "saveModAs") {
        std::string dst_dir = msg.str("dstDir", "");
        bool clean = msg.boolean("clean", false);
        bool switch_ws = msg.boolean("switchWorkspace", false);
        int files_copied = 0;
        df_diag_list_t diags;
        df_diag_list_init(&diags);
        int ok = df_cli_do_save_as(&app->core,
                                   app->active_mod_dir.empty() ? "" : app->active_mod_dir.c_str(),
                                   dst_dir.c_str(),
                                   clean ? 1 : 0,
                                   &files_copied,
                                   nullptr,
                                   &diags);
        std::string err_msg = (diags.count > 0 && diags.items[0].message) ? diags.items[0].message : "";
        df_diag_list_free(&diags);

        if (ok && switch_ws && !clean && !dst_dir.empty()) {
            open_project_internal(app, dst_dir);
        }

        DfJWriter jw;
        jw.raw("{\"kind\":\"saveModAsResult\",\"ok\":"); jw.boolean(ok != 0);
        jw.raw(",\"dstDir\":"); jw.str(dst_dir);
        jw.raw(",\"clean\":"); jw.boolean(clean);
        jw.raw(",\"filesCopied\":"); jw.i64(files_copied);
        jw.raw(",\"message\":");
        if (ok) {
            jw.str(clean ? "Saved clean mod folder." : "Saved mod workspace copy.");
        } else {
            jw.str(err_msg.empty() ? "Could not save mod folder." : err_msg);
        }
        jw.ch('}');
        df_ui_post_json(app, jw.buf);
        return;
    }

    if (cmd == "openModFolder") {
        bool ok = !app->active_mod_dir.empty() && df_ui_dir_exists(app->active_mod_dir);
        if (ok && !app->headless_smoke) {
            std::wstring wdir = df_ui_widen(app->active_mod_dir);
            HINSTANCE rc = ShellExecuteW(app->hwnd, L"explore", wdir.c_str(), nullptr, nullptr, SW_SHOWNORMAL);
            ok = ((INT_PTR)rc > 32);
        }
        DfJWriter jw;
        jw.raw("{\"kind\":\"openModFolderResult\",\"ok\":"); jw.boolean(ok);
        jw.raw(",\"modDir\":"); jw.str(app->active_mod_dir);
        jw.ch('}');
        df_ui_post_json(app, jw.buf);
        return;
    }

    if (cmd == "runOfflineSim") {
        df_sim_opts_t sopts;
        std::memset(&sopts, 0, sizeof(sopts));
        sopts.ticks = msg.integer("ticks", 300);
        if (sopts.ticks < 1) sopts.ticks = 300;
        if (sopts.ticks > 1800) sopts.ticks = 1800;
        sopts.coop_peers = 2;
        sopts.seed = 1u;

        df_sim_report_t srep;
        std::memset(&srep, 0, sizeof(srep));
        df_diag_list_t diags;
        df_diag_list_init(&diags);
        int ok = 0;
        if (!app->active_mod_dir.empty()) {
            ok = df_sim_mod(&app->core, app->active_mod_dir.c_str(), &sopts, &srep, &diags);
        } else {
            df_diag_add(&diags, 6, DF_SEV_ERROR, "DF_SIM_NO_MOD", "", 0,
                        "Open a mod folder before running the offline co-op simulator.");
        }

        DfJWriter jw;
        jw.raw("{\"kind\":\"simResult\",\"ok\":"); jw.boolean(ok != 0 && srep.passed != 0);
        jw.raw(",\"coop\":true");
        jw.raw(",\"ticks\":"); jw.i64(srep.ticks_executed);
        jw.raw(",\"scriptsLoaded\":"); jw.i64(srep.scripts_loaded);
        jw.raw(",\"messagesSent\":"); jw.i64(srep.coop_messages_sent);
        jw.raw(",\"desyncFaults\":"); jw.i64(srep.coop_desync_faults);
        jw.raw(",\"cheatGuardFaults\":"); jw.i64(srep.cheat_guard_faults);
        jw.raw(",\"elapsedMs\":"); jw.f64(srep.elapsed_ms);
        jw.raw(",\"error\":"); jw.str((diags.count > 0 && diags.items[0].message) ? diags.items[0].message : "");
        jw.ch('}');
        df_diag_list_free(&diags);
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

    if (cmd == "mountList") {
        df_diag_list_t diags;
        df_diag_list_init(&diags);
        char *res_json = nullptr;
        int ok = df_mount_list(&app->core, nullptr, &res_json, &diags);
        DfJWriter jw;
        jw.raw("{\"kind\":\"mountsListed\",\"ok\":"); jw.boolean(ok != 0);
        jw.raw(",\"data\":"); jw.raw((res_json && res_json[0]) ? res_json : "{\"mounts\":[]}");
        jw.ch('}');
        if (res_json) free(res_json);
        df_diag_list_free(&diags);
        df_ui_post_json(app, jw.buf);
        return;
    }

    if (cmd == "mountPackages") {
        std::string mount_id = msg.str("mount", "");
        df_diag_list_t diags;
        df_diag_list_init(&diags);
        char *res_json = nullptr;
        int ok = df_mount_list_packages(nullptr, mount_id.empty() ? nullptr : mount_id.c_str(), &res_json, &diags);
        DfJWriter jw;
        jw.raw("{\"kind\":\"mountPackagesListed\",\"ok\":"); jw.boolean(ok != 0);
        jw.raw(",\"data\":"); jw.raw((res_json && res_json[0]) ? res_json : "{\"items\":[]}");
        jw.ch('}');
        if (res_json) free(res_json);
        df_diag_list_free(&diags);
        df_ui_post_json(app, jw.buf);
        return;
    }

    if (cmd == "mountBuild") {
        std::string mount_id = msg.str("mount", "");
        std::string target = msg.str("target", "");
        std::string out_dir = msg.str("outDir", "");
        df_diag_list_t diags;
        df_diag_list_init(&diags);
        char *res_json = nullptr;
        int ok = df_mount_build_package(&app->core, nullptr, mount_id.c_str(), target.c_str(),
                                        out_dir.empty() ? nullptr : out_dir.c_str(),
                                        msg.boolean("editorPreview", false) ? 1 : 0,
                                        msg.boolean("runAudit", true) ? 1 : 0,
                                        &res_json, &diags);
        DfJWriter jw;
        jw.raw("{\"kind\":\"mountBuildResult\",\"ok\":"); jw.boolean(ok != 0);
        jw.raw(",\"data\":"); jw.raw((res_json && res_json[0]) ? res_json : "{\"ok\":false}");
        jw.ch('}');
        if (res_json) free(res_json);
        df_diag_list_free(&diags);
        df_ui_post_json(app, jw.buf);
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
    if (cmd == "timelineInspectSubject") {
        std::string req_rel = msg.str("relPath", app->open_rel_path.c_str());
        std::string rel_norm, dummy_abs;
        if (!req_rel.empty() && !jail_mod_path(app, req_rel, rel_norm, dummy_abs)) {
            df_ui_normalize_rel_path(req_rel, rel_norm);
        }

        auto lower_copy = [](std::string s) {
            for (char &c : s) c = (char)tolower((unsigned char)c);
            for (char &c : s) if (c == '\\') c = '/';
            return s;
        };
        auto stem_of = [](const std::string &p) {
            size_t sl = p.find_last_of("/\\");
            std::string b = (sl == std::string::npos) ? p : p.substr(sl + 1);
            size_t dt = b.rfind('.');
            return (dt == std::string::npos) ? b : b.substr(0, dt);
        };
        auto norm_stock_key = [&](std::string s) {
            s = lower_copy(s);
            while (!s.empty() && (s.front() == ' ' || s.front() == '\t' || s.front() == '"')) s.erase(s.begin());
            while (!s.empty() && (s.back() == ' ' || s.back() == '\t' || s.back() == '"')) s.pop_back();
            if (s.compare(0, 16, "generated/decls/") == 0) s = s.substr(16);
            if (s.compare(0, 7, "md6def/") == 0) s = s.substr(7);
            if (s.compare(0, 10, "entitydef/") == 0) s = s.substr(10);
            if (s.compare(0, 7, "weapon/") == 0) s = s.substr(7);
            if (s.compare(0, 9, "entities/") == 0) s = s.substr(9);
            if (s.compare(0, 16, "cooked/anim/md6/") == 0) s = s.substr(16);
            if (s.compare(0, 19, "generated/anim/md6/") == 0) s = s.substr(19);
            if (ends_with_ci(s, ".md6.decl")) s = s.substr(0, s.size() - 9);
            else if (ends_with_ci(s, ".decl")) s = s.substr(0, s.size() - 5);
            else if (ends_with_ci(s, ".bmd6anim")) s = s.substr(0, s.size() - 9);
            else if (ends_with_ci(s, ".bmd6model")) s = s.substr(0, s.size() - 10);
            else if (ends_with_ci(s, ".md6")) s = s.substr(0, s.size() - 4);
            return s;
        };
        auto extract_val = [](const std::string &txt, const char *k) -> std::string {
            std::string nd = k;
            size_t pos = 0;
            while ((pos = txt.find(nd, pos)) != std::string::npos) {
                size_t p = pos + nd.size();
                while (p < txt.size() && (txt[p] == ' ' || txt[p] == '\t')) p++;
                if (p < txt.size() && txt[p] == '=') {
                    p++;
                    while (p < txt.size() && (txt[p] == ' ' || txt[p] == '\t')) p++;
                }
                if (p < txt.size() && txt[p] == '"') {
                    p++;
                    size_t end = txt.find('"', p);
                    if (end != std::string::npos) return txt.substr(p, end - p);
                }
                pos += nd.size();
            }
            return "";
        };

        std::string target_md6_rel;
        std::string md6_text;
        std::string md6_ref_for_stock;

        if (!app->active_mod_dir.empty()) {
            std::vector<std::string> mod_all;
            collect_mod_files_rel(app->active_mod_dir, mod_all);

            auto read_mod_or_stock_decl = [&](const std::string &ref, std::string &out_txt, std::string &out_mod_rel) -> bool {
                out_mod_rel.clear();
                std::string k = norm_stock_key(ref);
                std::string lref = lower_copy(ref);
                for (const std::string &mf : mod_all) {
                    std::string lmf = lower_copy(mf);
                    if (lmf == lref || (ends_with_ci(lmf, ".decl") && norm_stock_key(mf) == k)) {
                        if (df_ui_read_text_file(df_ui_join_path(app->active_mod_dir, mf), out_txt)) {
                            out_mod_rel = mf;
                            return true;
                        }
                    }
                }
                if (app->core.initialized) {
                    std::string cands[4] = {
                        "generated/decls/md6def/" + k + ".md6.decl",
                        "generated/decls/entitydef/" + k + ".decl",
                        "generated/decls/weapon/" + k + ".decl",
                        k + ".decl"
                    };
                    for (int i = 0; i < 4; i++) {
                        unsigned char *buf = nullptr;
                        size_t len = 0;
                        if (df_core_stock_read(&app->core, cands[i].c_str(), &buf, &len) && buf && len > 0) {
                            out_txt.assign(reinterpret_cast<const char *>(buf), len);
                            free(buf);
                            return true;
                        }
                    }
                }
                return false;
            };

            /* Follow entityDef/weapon -> md6Def */
            std::string cur_txt, cur_mod_rel;
            if (!rel_norm.empty()) {
                if (ends_with_ci(rel_norm, ".md6.decl")) {
                    target_md6_rel = rel_norm;
                    df_ui_read_text_file(df_ui_join_path(app->active_mod_dir, rel_norm), md6_text);
                } else if (read_mod_or_stock_decl(rel_norm, cur_txt, cur_mod_rel)) {
                    for (int hop = 0; hop < 8 && md6_text.empty(); hop++) {
                        if (cur_txt.find("events {") != std::string::npos || cur_txt.find("mesh \"") != std::string::npos ||
                            cur_txt.find("anims {") != std::string::npos || cur_txt.find("animations {") != std::string::npos) {
                            md6_text = cur_txt;
                            target_md6_rel = cur_mod_rel;
                            break;
                        }
                        const char *mkeys[4] = { "renderModelInfo.model", "handsMD6", "thirdPersonMD6", "md6Def" };
                        std::string mref;
                        for (int ki = 0; ki < 4 && mref.empty(); ki++) mref = extract_val(cur_txt, mkeys[ki]);
                        if (!mref.empty()) {
                            md6_ref_for_stock = mref;
                            if (read_mod_or_stock_decl(mref, cur_txt, cur_mod_rel)) {
                                if (cur_txt.find("events {") != std::string::npos || cur_txt.find("anims {") != std::string::npos ||
                                    cur_txt.find("mesh \"") != std::string::npos || !cur_mod_rel.empty()) {
                                    md6_text = cur_txt;
                                    target_md6_rel = cur_mod_rel;
                                    break;
                                }
                            }
                            break;
                        }
                        std::string inh = extract_val(cur_txt, "inherit");
                        if (inh.empty() || !read_mod_or_stock_decl(inh, cur_txt, cur_mod_rel)) break;
                    }
                }
            }

            /* Fallback: pick first .md6.decl in mod if still unresolved */
            if (target_md6_rel.empty() && md6_text.empty()) {
                for (const std::string &mf : mod_all) {
                    if (ends_with_ci(mf, ".md6.decl")) {
                        target_md6_rel = mf;
                        df_ui_read_text_file(df_ui_join_path(app->active_mod_dir, mf), md6_text);
                        break;
                    }
                }
            }

            struct ClipEv { int frame; std::string cmd; std::string arg; };
            struct ClipRow { std::string alias; std::string anim_path; int num_frames; int fps; std::string source; std::vector<ClipEv> events; };
            std::vector<ClipRow> clips;
            std::map<std::string, size_t> seen_clips;

            auto probe_anim_info = [&](const std::string &ap, int &out_nf, int &out_fps) {
                out_nf = 0; out_fps = 60;
                std::vector<uint8_t> raw;
                bool ok = false;
                if (!ap.empty() && df_ui_read_file(df_ui_join_path(app->active_mod_dir, ap), raw)) {
                    ok = true;
                } else if (!ap.empty() && app->core.initialized) {
                    std::string k = norm_stock_key(ap);
                    std::string cands[3] = { ap, "cooked/anim/md6/" + k + ".bmd6anim", "generated/anim/md6/" + k + ".bmd6anim" };
                    for (int i = 0; i < 3; i++) {
                        unsigned char *buf = nullptr;
                        size_t len = 0;
                        if (df_core_stock_read(&app->core, cands[i].c_str(), &buf, &len) && buf) {
                            raw.assign(buf, buf + len);
                            free(buf);
                            ok = true;
                            break;
                        }
                    }
                }
                if (ok && !raw.empty()) {
                    df_md6anim_info_t info{};
                    df_diag_list_t ign{}; df_diag_list_init(&ign);
                    if (df_md6anim_inspect(raw.data(), raw.size(), &info, &ign)) {
                        if (info.num_frames > 0) out_nf = (int)info.num_frames;
                        if (info.frame_rate > 0) out_fps = (int)info.frame_rate;
                    }
                    df_diag_list_free(&ign);
                }
            };

            /* 1. Direct .bmd6anim files inside mod folder */
            for (const std::string &mf : mod_all) {
                if (!ends_with_ci(mf, ".bmd6anim")) continue;
                ClipRow cr;
                cr.alias = stem_of(mf);
                cr.anim_path = mf;
                cr.source = "mod";
                probe_anim_info(mf, cr.num_frames, cr.fps);
                if (cr.num_frames <= 0) cr.num_frames = 30;
                seen_clips[lower_copy(mf)] = clips.size();
                clips.push_back(std::move(cr));
            }

            /* 2. Parse anim aliases & existing `events { anim "..." { event "ae_*" { frame N ... } } }` from md6_text */
            if (!md6_text.empty()) {
                size_t pos = 0;
                while ((pos = md6_text.find("anim \"", pos)) != std::string::npos && clips.size() < 200) {
                    size_t qs = pos + 6;
                    size_t qe = md6_text.find('"', qs);
                    if (qe == std::string::npos) break;
                    std::string ap = md6_text.substr(qs, qe - qs);
                    pos = qe + 1;
                    if (!ends_with_ci(ap, ".bmd6anim") && ap.find('/') == std::string::npos) continue;

                    std::string low_ap = lower_copy(ap);
                    size_t idx = 0;
                    auto it = seen_clips.find(low_ap);
                    if (it != seen_clips.end()) {
                        idx = it->second;
                    } else {
                        ClipRow cr;
                        cr.alias = stem_of(ap);
                        cr.anim_path = ap;
                        cr.source = target_md6_rel.empty() ? "stock" : "md6";
                        probe_anim_info(ap, cr.num_frames, cr.fps);
                        if (cr.num_frames <= 0) cr.num_frames = 60;
                        idx = clips.size();
                        seen_clips[low_ap] = idx;
                        clips.push_back(std::move(cr));
                    }

                    /* Scan block for `event "ae_*" { frame N ... }` */
                    size_t bpos = pos;
                    while (bpos < md6_text.size() && (md6_text[bpos] == ' ' || md6_text[bpos] == '\t' || md6_text[bpos] == '\r' || md6_text[bpos] == '\n')) bpos++;
                    if (bpos < md6_text.size() && md6_text[bpos] == '{') {
                        int depth = 1;
                        bool in_q = false;
                        size_t i = bpos + 1;
                        for (; i < md6_text.size() && depth > 0; i++) {
                            char c = md6_text[i];
                            if (c == '"' && (i == 0 || md6_text[i - 1] != '\\')) in_q = !in_q;
                            else if (!in_q) {
                                if (c == '{') depth++;
                                else if (c == '}') depth--;
                            }
                        }
                        std::string ablk = md6_text.substr(bpos + 1, (i > bpos + 1) ? (i - bpos - 2) : 0);
                        size_t ep = 0;
                        while ((ep = ablk.find("event \"", ep)) != std::string::npos && clips[idx].events.size() < 128) {
                            size_t eqs = ep + 7;
                            size_t eqe = ablk.find('"', eqs);
                            if (eqe == std::string::npos) break;
                            std::string ecmd = ablk.substr(eqs, eqe - eqs);
                            size_t ebo = ablk.find('{', eqe);
                            if (ebo == std::string::npos) { ep = eqe + 1; continue; }
                            size_t ebc = ablk.find('}', ebo);
                            if (ebc == std::string::npos) { ep = ebo + 1; continue; }
                            std::string ebody = ablk.substr(ebo + 1, ebc - ebo - 1);
                            int eframe = 0;
                            size_t fp = ebody.find("frame ");
                            if (fp != std::string::npos) eframe = atoi(ebody.c_str() + fp + 6);
                            std::string earg = extract_val(ebody, "sound");
                            if (earg.empty()) earg = extract_val(ebody, "fx");
                            if (earg.empty()) earg = extract_val(ebody, "attack");
                            if (earg.empty()) earg = extract_val(ebody, "name");
                            if (earg.empty()) earg = extract_val(ebody, "parm");
                            clips[idx].events.push_back({ eframe, ecmd, earg });
                            ep = ebc + 1;
                        }
                    }
                }
            }

            /* 3. Skeleton joint names from first matching .bmd6skl */
            std::vector<std::string> joints;
            for (const std::string &mf : mod_all) {
                if (!ends_with_ci(mf, ".bmd6skl")) continue;
                std::vector<uint8_t> sraw;
                if (df_ui_read_file(df_ui_join_path(app->active_mod_dir, mf), sraw)) {
                    df_md6skl_parsed_t skl{};
                    df_diag_list_t ign{}; df_diag_list_init(&ign);
                    if (df_md6skl_parse(sraw.data(), sraw.size(), &skl, &ign)) {
                        for (uint32_t j = 0; j < skl.num_joints && joints.size() < 256; j++) {
                            if (skl.joints[j].name[0]) joints.push_back(skl.joints[j].name);
                        }
                        df_md6skl_free(&skl);
                    }
                    df_diag_list_free(&ign);
                    break;
                }
            }

            DfJWriter jw;
            jw.raw("{\"kind\":\"timelineSubjectInfo\",\"ok\":true,\"subjectPath\":");
            jw.str(rel_norm);
            jw.raw(",\"targetMd6Decl\":");
            jw.str(target_md6_rel);
            jw.raw(",\"clips\":[");
            for (size_t i = 0; i < clips.size(); i++) {
                if (i > 0) jw.ch(',');
                const auto &c = clips[i];
                jw.raw("{\"alias\":"); jw.str(c.alias);
                jw.raw(",\"animPath\":"); jw.str(c.anim_path);
                jw.raw(",\"numFrames\":"); jw.i64(c.num_frames);
                jw.raw(",\"fps\":"); jw.i64(c.fps);
                jw.raw(",\"source\":"); jw.str(c.source);
                jw.raw(",\"events\":[");
                for (size_t ei = 0; ei < c.events.size(); ei++) {
                    if (ei > 0) jw.ch(',');
                    jw.raw("{\"frame\":"); jw.i64(c.events[ei].frame);
                    jw.raw(",\"cmd\":"); jw.str(c.events[ei].cmd);
                    jw.raw(",\"arg\":"); jw.str(c.events[ei].arg);
                    jw.ch('}');
                }
                jw.raw("]}");
            }
            jw.raw("],\"joints\":[");
            for (size_t i = 0; i < joints.size(); i++) {
                if (i > 0) jw.ch(',');
                jw.str(joints[i]);
            }
            jw.raw("]}");
            df_ui_post_json(app, jw.buf);
            return;
        }

        df_ui_post_json(app, "{\"kind\":\"timelineSubjectInfo\",\"ok\":false,\"subjectPath\":\"\",\"targetMd6Decl\":\"\",\"clips\":[],\"joints\":[]}");
        return;
    }

    if (cmd == "viewportSetFrame") {
        int frame = msg.integer("frame", 0);
        int total = msg.integer("totalFrames", 0);
        std::string anim_path = msg.str("animPath", "");
        df_ui_viewport_set_frame(app, frame, total, anim_path.c_str());
        DfJWriter jw;
        jw.raw("{\"kind\":\"viewportFrameSet\",\"frame\":"); jw.i64(app->vp_frame);
        jw.raw(",\"totalFrames\":"); jw.i64(app->vp_total_frames);
        jw.raw(",\"animPath\":"); jw.str(app->vp_anim_path);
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

    /* 14b. Phase 7 WebView2 <-> df_worldedit / df_composer 10-Command Bridge + View Code + 3D Viewport Tools */
    if (cmd == "openFile" || cmd == "viewGeneratedCode") {
        if (app->active_mod_dir.empty()) {
            df_ui_post_json(app, "{\"kind\":\"viewCodeOpened\",\"ok\":false,\"relPath\":\"\",\"error\":\"Open or create a mod workspace first.\"}");
            return;
        }
        std::string req_rel = msg.str("relPath", "");
        std::string chosen_rel;
        if (!req_rel.empty()) {
            std::string norm_rel, abs_path;
            if (jail_mod_path(app, req_rel, norm_rel, abs_path) && df_ui_file_exists(abs_path)) {
                chosen_rel = norm_rel;
            }
        }
        if (chosen_rel.empty()) {
            std::string dom = msg.str("domain", "");
            std::string rname = sanitize_slug_id(msg.str("roomName", app->vp_world.room_name.c_str()), "arena_main");
            std::string cname = sanitize_slug_id(msg.str("name", "main"), "main");
            std::string kind_pref = msg.str("kind", "");

            std::vector<std::string> cands;
            if (_stricmp(dom.c_str(), "world") == 0 || (!msg.str("roomName", "").empty() && dom.empty())) {
                cands.push_back(".studio/sources/rooms/" + rname + ".map");
                cands.push_back("map-modules/" + rname + ".decl");
                cands.push_back("environments/" + rname + "_env.decl");
                cands.push_back(".studio/worlds/" + rname + ".world.json");
            } else if (_stricmp(dom.c_str(), "hud") == 0) {
                if (_stricmp(kind_pref.c_str(), "lua") == 0) cands.push_back("scripts/" + cname + "_hud.lua");
                if (_stricmp(kind_pref.c_str(), "decl") == 0) {
                    cands.push_back("player/huds/" + cname + ".decl");
                    cands.push_back("entities/" + cname + "_terminal.decl");
                }
                cands.push_back("player/huds/" + cname + ".decl");
                cands.push_back("player/huds/" + cname + ".json");
                cands.push_back(".studio/huds/" + cname + ".responsive.json");
                cands.push_back("entities/" + cname + "_terminal.decl");
                cands.push_back("scripts/" + cname + "_hud.lua");
                cands.push_back(".studio/huds/" + cname + ".ui.json");
                cands.push_back(".studio/huds/" + cname + ".hud.json");
            } else if (_stricmp(dom.c_str(), "enemy") == 0) {
                if (_stricmp(kind_pref.c_str(), "lua") == 0) cands.push_back("scripts/" + cname + "_fsm.lua");
                cands.push_back("entities/" + cname + ".decl");
                cands.push_back("decls/projectile/" + cname + "_proj.decl");
                cands.push_back("scripts/" + cname + "_fsm.lua");
                cands.push_back(".studio/actors/" + cname + ".enemy.json");
            } else if (_stricmp(dom.c_str(), "weapon") == 0) {
                if (_stricmp(kind_pref.c_str(), "lua") == 0) cands.push_back("scripts/" + cname + "_weapon.lua");
                cands.push_back("weapons/" + cname + ".decl");
                cands.push_back("entities/" + cname + ".decl");
                cands.push_back("scripts/" + cname + "_weapon.lua");
                cands.push_back(".studio/weapons/" + cname + ".spread_recoil.json");
                cands.push_back(".studio/weapons/" + cname + ".weapon.json");
            } else if (_stricmp(dom.c_str(), "fx") == 0) {
                if (_stricmp(kind_pref.c_str(), "fga") == 0) {
                    cands.push_back(".studio/fx/" + cname + ".fga");
                    cands.push_back(".studio/sources/vectorfields/" + cname + ".fga");
                    cands.push_back("fga/" + cname + ".fga");
                }
                if (_stricmp(kind_pref.c_str(), "lua") == 0) cands.push_back("scripts/" + cname + "_fx.lua");
                cands.push_back("effects/" + cname + ".decl");
                cands.push_back("particles/" + cname + ".decl");
                cands.push_back("scripts/" + cname + "_fx.lua");
                cands.push_back(".studio/fx/" + cname + ".fga");
                cands.push_back(".studio/sources/vectorfields/" + cname + ".fga");
                cands.push_back("fga/" + cname + ".fga");
                cands.push_back(".studio/fx/" + cname + ".fx.json");
            }
            for (const std::string &c : cands) {
                std::string nr, ap;
                if (jail_mod_path(app, c, nr, ap) && df_ui_file_exists(ap)) {
                    chosen_rel = nr;
                    break;
                }
            }
        }

        if (!chosen_rel.empty()) {
            send_file_loaded(app, chosen_rel);
            DfJWriter jw;
            jw.raw("{\"kind\":\"viewCodeOpened\",\"ok\":true,\"relPath\":");
            jw.str(chosen_rel);
            jw.ch('}');
            df_ui_post_json(app, jw.buf);
        } else {
            DfJWriter jw;
            jw.raw("{\"kind\":\"viewCodeOpened\",\"ok\":false,\"relPath\":");
            jw.str(req_rel);
            jw.raw(",\"error\":\"Generated code file does not exist yet; export or compile first.\"}");
            df_ui_post_json(app, jw.buf);
        }
        return;
    }

    if (cmd == "worldeditInit") {
        std::string room_name = sanitize_slug_id(msg.str("roomName", msg.str("room_name", "arena_main").c_str()), "arena_main");
        std::string tpl_id = msg.str("templateId", msg.str("template_id", msg.str("template", "arena_starter").c_str()).c_str());
        if (tpl_id.empty()) tpl_id = "arena_starter";
        std::string nav_hull = msg.str("navHull", app->vp_world.nav_hull.c_str());
        if (!nav_hull.empty()) app->vp_world.nav_hull = nav_hull;
        app->vp_world.template_id = tpl_id;

        if (app->active_mod_dir.empty()) {
            df_ui_viewport_build_fallback_world(app, tpl_id);
            app->vp_world.active = true;
            app->vp_world.room_name = room_name;
            post_worldedit_scene_state(app, room_name, false, "", "", nullptr, "Open or create a mod workspace first.");
            return;
        }

        char out_path[1024] = {0};
        df_diag_list_t diags;
        df_diag_list_init(&diags);
        int ok = df_worldedit_init(&app->core, app->active_mod_dir.c_str(),
                                   room_name.c_str(), tpl_id.c_str(),
                                   out_path, sizeof(out_path), &diags);

        std::string rel_world = ".studio/worlds/" + room_name + ".world.json";
        std::string abs_world = df_ui_join_path(app->active_mod_dir, rel_world);

        /* Pre-merge bootstrap fallback ONLY when worldedit_bootstrap.cpp returns 0 with 0 diags */
        if (!ok && diags.count == 0) {
            app->vp_world.room_name = room_name;
            app->vp_world.template_id = tpl_id;
            app->vp_world.active = true;
            df_ui_viewport_build_fallback_world(app, tpl_id);
            std::string boot_doc = serialize_world_scene_doc_json(app->vp_world);
            std::string rel_win = rel_world;
            for (char &c : rel_win) if (c == '/') c = '\\';
            ok = df_coedit_write_transactional(app->bus, app->active_mod_dir.c_str(), rel_win.c_str(),
                                               reinterpret_cast<const unsigned char *>(boot_doc.data()),
                                               boot_doc.size(), "worldedit-init", &diags);
            if (!ok) ok = df_ui_write_file_atomic(abs_world, boot_doc.data(), boot_doc.size()) ? 1 : 0;
        }

        std::string doc_txt;
        bool read_ok = (ok != 0) && df_ui_read_text_file(abs_world, doc_txt);
        char *prev_c = read_ok ? df_worldedit_preview_json(&app->core, app->active_mod_dir.c_str(),
                                                           room_name.c_str(), app->vp_world.nav_hull.c_str(), &diags)
                               : nullptr;
        std::string prev_txt = (prev_c && prev_c[0]) ? std::string(prev_c) : std::string();
        if (prev_c) free(prev_c);

        if (read_ok) {
            df_ui_viewport_sync_world_scene(app, room_name, doc_txt, prev_txt);
            post_project_tree(app);
        }
        std::string err = read_ok ? std::string() : first_diag_message(diags, "Failed to initialize 3D world scene.");
        post_worldedit_scene_state(app, room_name, read_ok, doc_txt, prev_txt, &diags, err);
        df_diag_list_free(&diags);
        return;
    }

    if (cmd == "worldeditLoad") {
        std::vector<std::string> rooms;
        if (!app->active_mod_dir.empty()) collect_world_rooms(app->active_mod_dir, rooms);
        std::string req_room = msg.str("roomName", msg.str("room_name", "").c_str());
        if (req_room.empty() && !rooms.empty()) req_room = rooms[0];
        std::string room_name = sanitize_slug_id(req_room, app->vp_world.room_name.c_str());
        std::string nav_hull = msg.str("navHull", app->vp_world.nav_hull.c_str());
        if (!nav_hull.empty()) app->vp_world.nav_hull = nav_hull;

        if (app->active_mod_dir.empty()) {
            app->vp_world.active = true;
            app->vp_world.room_name = room_name;
            df_ui_viewport_build_fallback_world(app, app->vp_world.template_id);
            post_worldedit_scene_state(app, room_name, false, "", "", nullptr, "Open or create a mod workspace first.");
            return;
        }

        std::string rel_norm, abs_world;
        bool jailed = jail_mod_path(app, ".studio/worlds/" + room_name + ".world.json", rel_norm, abs_world);
        std::string doc_txt;
        bool ok = jailed && df_ui_read_text_file(abs_world, doc_txt);

        df_diag_list_t diags;
        df_diag_list_init(&diags);
        std::string prev_txt;
        if (ok) {
            char *prev_c = df_worldedit_preview_json(&app->core, app->active_mod_dir.c_str(),
                                                     room_name.c_str(), app->vp_world.nav_hull.c_str(), &diags);
            if (prev_c) { prev_txt = prev_c; free(prev_c); }
            df_ui_viewport_sync_world_scene(app, room_name, doc_txt, prev_txt);
        } else {
            /* Keep 3D viewport stage populated with starter scene even before first room creation */
            app->vp_world.active = true;
            app->vp_world.room_name = room_name;
            if (app->vp_world.brushes.empty() && app->vp_world.terrains.empty()) {
                df_ui_viewport_build_fallback_world(app, app->vp_world.template_id);
            }
        }
        std::string err = ok ? std::string() : "Room .world.json not found; initialize a room template first.";
        post_worldedit_scene_state(app, room_name, ok, doc_txt, prev_txt, &diags, err);
        df_diag_list_free(&diags);
        return;
    }

    if (cmd == "worldeditMutate") {
        std::string room_name = sanitize_slug_id(msg.str("roomName", app->vp_world.room_name.c_str()), "arena_main");
        std::string nav_hull = msg.str("navHull", app->vp_world.nav_hull.c_str());
        if (!nav_hull.empty()) app->vp_world.nav_hull = nav_hull;

        std::string op_json = msg.str("opJson", "");
        DfJVal op_obj;
        const DfJVal *op_v = msg.get("op");
        if (op_v && op_v->type == DfJType::Object) {
            op_obj = *op_v;
            DfJWriter ojw;
            serialize_jval(ojw, *op_v);
            op_json = ojw.buf;
        } else if (op_v && op_v->type == DfJType::String) {
            op_json = op_v->sval;
            df_ui_json_parse(op_json, op_obj);
        } else if (!op_json.empty()) {
            df_ui_json_parse(op_json, op_obj);
        }

        if (app->active_mod_dir.empty() || op_json.empty()) {
            if (op_obj.type == DfJType::Object) apply_bootstrap_world_mutation(app, op_obj);
            post_worldedit_scene_state(app, room_name, !op_json.empty(),
                                       serialize_world_scene_doc_json(app->vp_world), "", nullptr,
                                       app->active_mod_dir.empty() ? "Preview updated (open a mod workspace to save)." : "Missing op payload.");
            return;
        }

        std::string rel_world = ".studio/worlds/" + room_name + ".world.json";
        std::string abs_world = df_ui_join_path(app->active_mod_dir, rel_world);
        std::string before_doc;
        df_ui_read_text_file(abs_world, before_doc);

        df_diag_list_t diags;
        df_diag_list_init(&diags);
        char *mut_res = df_worldedit_mutate_json(&app->core, app->active_mod_dir.c_str(),
                                                 room_name.c_str(), op_json.c_str(), &diags);
        std::string mut_str = (mut_res && mut_res[0]) ? std::string(mut_res) : std::string();
        if (mut_res) free(mut_res);

        std::string after_doc;
        bool has_disk = df_ui_read_text_file(abs_world, after_doc);
        bool ok = !mut_str.empty() && diags.error_count == 0;

        /* Pre-merge bootstrap detection: worldedit_bootstrap returns empty brushes/terrains without touching disk */
        if (diags.count == 0 && after_doc == before_doc && is_empty_world_preview_bootstrap(mut_str)) {
            if (app->vp_world.brushes.empty() && app->vp_world.terrains.empty()) {
                if (!before_doc.empty()) df_ui_viewport_sync_world_scene(app, room_name, before_doc, "");
                else df_ui_viewport_build_fallback_world(app, app->vp_world.template_id);
            }
            if (op_obj.type == DfJType::Object) {
                apply_bootstrap_world_mutation(app, op_obj);
            } else {
                df_ui_viewport_rebuild_world_nav(app);
            }
            after_doc = serialize_world_scene_doc_json(app->vp_world);
            std::string rel_win = rel_world;
            for (char &c : rel_win) if (c == '/') c = '\\';
            int wok = df_coedit_write_transactional(app->bus, app->active_mod_dir.c_str(), rel_win.c_str(),
                                                    reinterpret_cast<const unsigned char *>(after_doc.data()),
                                                    after_doc.size(), "worldedit-mutate", &diags);
            if (!wok) df_ui_write_file_atomic(abs_world, after_doc.data(), after_doc.size());
            has_disk = true;
            ok = true;
        }

        char *prev_c = has_disk ? df_worldedit_preview_json(&app->core, app->active_mod_dir.c_str(),
                                                            room_name.c_str(), app->vp_world.nav_hull.c_str(), &diags)
                                : nullptr;
        std::string prev_txt = (prev_c && prev_c[0]) ? std::string(prev_c) : std::string();
        if (prev_c) free(prev_c);

        if (has_disk) {
            df_ui_viewport_sync_world_scene(app, room_name, after_doc, prev_txt);
            if (same_rel_ci(app->open_rel_path, rel_world)) send_file_loaded(app, rel_world);
        }
        std::string err = ok ? std::string() : first_diag_message(diags, "World mutation failed.");
        post_worldedit_scene_state(app, room_name, ok, after_doc, prev_txt, &diags, err);
        df_diag_list_free(&diags);
        return;
    }

    if (cmd == "worldeditSculpt") {
        std::string room_name = sanitize_slug_id(msg.str("roomName", app->vp_world.room_name.c_str()), "arena_main");
        bool commit = msg.boolean("commit", true);
        const DfJVal *sv = msg.get("stroke");
        const DfJVal &st = (sv && sv->type == DfJType::Object) ? *sv : msg;

        std::string op_s = st.str("op", "raise");
        std::string tid_s = st.str("terrain_id", st.str("terrainId", "").c_str());
        df_worldedit_brush_req_t req = {};
        req.op = op_s.c_str();
        req.terrain_id = tid_s.empty() ? nullptr : tid_s.c_str();
        const DfJVal *cxy = st.get("center_xy") ? st.get("center_xy") : (st.get("centerXY") ? st.get("centerXY") : st.get("center"));
        if (cxy && cxy->type == DfJType::Array && cxy->arr.size() >= 2) {
            req.center_xy[0] = (float)cxy->arr[0].nval;
            req.center_xy[1] = (float)cxy->arr[1].nval;
        } else {
            req.center_xy[0] = (float)st.number("x", 0.0);
            req.center_xy[1] = (float)st.number("y", 0.0);
        }
        const DfJVal *exy = st.get("end_xy") ? st.get("end_xy") : (st.get("endXY") ? st.get("endXY") : st.get("end"));
        if (exy && exy->type == DfJType::Array && exy->arr.size() >= 2) {
            req.end_xy[0] = (float)exy->arr[0].nval;
            req.end_xy[1] = (float)exy->arr[1].nval;
        } else {
            req.end_xy[0] = req.center_xy[0];
            req.end_xy[1] = req.center_xy[1];
        }
        req.radius = std::max(8.0f, (float)st.number("radius", 256.0));
        req.strength = (float)st.number("strength", 18.0);
        req.target_z = (float)st.number("target_z", st.number("targetZ", 0.0));
        req.paint_layer = std::clamp(st.integer("paint_layer", st.integer("paintLayer", 0)), 0, 3);
        req.seed = (uint32_t)st.integer("seed", 1337);

        app->vp_world.sculpt_cursor.valid = true;
        app->vp_world.sculpt_cursor.op = op_s;
        app->vp_world.sculpt_cursor.radius = req.radius;
        app->vp_world.sculpt_cursor.strength = req.strength;
        app->vp_world.sculpt_cursor.paint_layer = req.paint_layer;
        app->vp_world.sculpt_cursor.pos[0] = req.center_xy[0];
        app->vp_world.sculpt_cursor.pos[1] = req.center_xy[1];

        df_diag_list_t diags;
        df_diag_list_init(&diags);
        int ok = 0;
        std::string prev_txt;

        if (!app->active_mod_dir.empty()) {
            ok = df_worldedit_sculpt_terrain(&app->core, app->active_mod_dir.c_str(),
                                             room_name.c_str(), &req, commit ? 1 : 0, &diags);
        }

        if (ok) {
            std::string rel_world = ".studio/worlds/" + room_name + ".world.json";
            std::string doc_txt = read_mod_text(app, rel_world);
            char *prev_c = df_worldedit_preview_json(&app->core, app->active_mod_dir.c_str(),
                                                     room_name.c_str(), app->vp_world.nav_hull.c_str(), &diags);
            if (prev_c) { prev_txt = prev_c; free(prev_c); }
            df_ui_viewport_sync_world_scene(app, room_name, doc_txt, prev_txt);
            if (commit && same_rel_ci(app->open_rel_path, rel_world)) send_file_loaded(app, rel_world);
        } else if (diags.count == 0) {
            /* Pre-merge bootstrap or preview-only sculpt directly on DfVpWorldScene */
            app->vp_world.active = true;
            if (app->vp_world.terrains.empty()) {
                df_ui_viewport_build_fallback_world(app, app->vp_world.template_id);
            }
            df_ui_viewport_apply_terrain_stroke(app, req);
            ok = 1;
            if (!app->active_mod_dir.empty()) {
                std::string rel_world = ".studio/worlds/" + room_name + ".world.json";
                std::string doc_txt = serialize_world_scene_doc_json(app->vp_world);
                if (commit) {
                    std::string rel_win = rel_world;
                    for (char &c : rel_win) if (c == '/') c = '\\';
                    int wok = df_coedit_write_transactional(app->bus, app->active_mod_dir.c_str(), rel_win.c_str(),
                                                            reinterpret_cast<const unsigned char *>(doc_txt.data()),
                                                            doc_txt.size(), "worldedit-sculpt", &diags);
                    if (!wok) df_ui_write_file_atomic(df_ui_join_path(app->active_mod_dir, rel_world), doc_txt.data(), doc_txt.size());
                    if (same_rel_ci(app->open_rel_path, rel_world)) send_file_loaded(app, rel_world);
                } else {
                    df_ui_write_file_atomic(df_ui_join_path(app->active_mod_dir, rel_world), doc_txt.data(), doc_txt.size());
                }
            }
            prev_txt = serialize_world_preview_from_vp(app->vp_world);
        }

        if (!app->vp_world.terrains.empty()) {
            app->vp_world.sculpt_cursor.pos[2] = df_ui_viewport_terrain_height_at(
                app->vp_world.terrains[0], req.center_xy[0], req.center_xy[1]);
        }

        size_t undo_cnt = 0;
        if (!app->active_mod_dir.empty()) df_undo_count(app->active_mod_dir.c_str(), &undo_cnt);
        if (is_empty_world_preview_bootstrap(prev_txt)) {
            prev_txt = serialize_world_preview_from_vp(app->vp_world);
        }

        DfJWriter jw;
        jw.raw("{\"kind\":\"worldeditSculpted\",\"ok\":"); jw.boolean(ok != 0);
        jw.raw(",\"roomName\":"); jw.str(room_name);
        jw.raw(",\"commit\":"); jw.boolean(commit);
        jw.raw(",\"undoCount\":"); jw.u64((unsigned long long)undo_cnt);
        jw.raw(",\"preview\":"); put_json_or_null(jw, prev_txt);
        jw.raw(",\"diagnostics\":"); append_diags_array(jw, diags);
        jw.ch('}');
        df_diag_list_free(&diags);
        df_ui_post_json(app, jw.buf);
        return;
    }

    if (cmd == "worldeditExport") {
        std::string room_name = sanitize_slug_id(msg.str("roomName", app->vp_world.room_name.c_str()), "arena_main");
        if (app->active_mod_dir.empty()) {
            df_ui_post_json(app, "{\"kind\":\"worldeditExportResult\",\"ok\":false,\"report\":{\"ok\":false},\"diagnostics\":[],\"error\":\"Open or create a mod workspace first.\"}");
            return;
        }

        df_worldedit_export_report_t rep;
        std::memset(&rep, 0, sizeof(rep));
        df_diag_list_t diags;
        df_diag_list_init(&diags);
        int ok = df_worldedit_export_module(&app->core, app->active_mod_dir.c_str(), room_name.c_str(), &rep, &diags);

        /* Pre-merge bootstrap Valve-220 .map fallback ONLY when worldedit_bootstrap returns 0 with 0 diags */
        if (!ok && diags.count == 0) {
            if (app->vp_world.brushes.empty() && app->vp_world.terrains.empty()) {
                df_ui_viewport_build_fallback_world(app, app->vp_world.template_id);
            }
            std::string map_rel = ".studio/sources/rooms/" + room_name + ".map";
            std::string decl_rel = "map-modules/" + room_name + ".decl";
            std::string map_txt = "// Valve 220 room source generated from .studio/worlds/" + room_name + ".world.json\n"
                                  "{\n\"classname\" \"worldspawn\"\n\"mapversion\" \"220\"\n";
            for (const DfVpWorldBrush &b : app->vp_world.brushes) {
                if (b.shape == "subtract") continue;
                char blk[512];
                snprintf(blk, sizeof(blk),
                    "// brush %s (%s)\n{\n"
                    "( %.0f %.0f %.0f ) ( %.0f %.0f %.0f ) ( %.0f %.0f %.0f ) %s [ 1 0 0 0 ] [ 0 -1 0 0 ] 0 1 1\n"
                    "}\n",
                    b.id.c_str(), b.shape.c_str(),
                    b.mins[0], b.mins[1], b.maxs[2], b.maxs[0], b.mins[1], b.maxs[2], b.maxs[0], b.maxs[1], b.maxs[2],
                    b.material.empty() ? "CAULK" : b.material.c_str());
                map_txt += blk;
            }
            map_txt += "}\n";
            df_ui_write_file_atomic(df_ui_join_path(app->active_mod_dir, map_rel), map_txt.data(), map_txt.size());
            std::string mod_decl = "{\n    type snapModule\n    name \"" + room_name + "\"\n}\n";
            df_ui_write_file_atomic(df_ui_join_path(app->active_mod_dir, decl_rel), mod_decl.data(), mod_decl.size());
            rep.ok = 1;
            snprintf(rep.room_name, sizeof(rep.room_name), "%s", room_name.c_str());
            snprintf(rep.world_json_path, sizeof(rep.world_json_path), ".studio/worlds/%s.world.json", room_name.c_str());
            snprintf(rep.map_source_path, sizeof(rep.map_source_path), "%s", map_rel.c_str());
            snprintf(rep.module_decl_path, sizeof(rep.module_decl_path), "%s", decl_rel.c_str());
            rep.brush_count = (int)app->vp_world.brushes.size();
            rep.terrain_patch_count = (int)app->vp_world.terrains.size();
            rep.volume_count = (int)app->vp_world.volumes.size();
            rep.walkable_nav_polys = (int)app->vp_world.nav_polys.size();
            ok = 1;
        }

        std::string world_rel = to_mod_rel(app, rep.world_json_path);
        std::string map_rel = to_mod_rel(app, rep.map_source_path);
        std::string mod_rel = to_mod_rel(app, rep.module_decl_path);
        std::string env_rel = to_mod_rel(app, rep.env_decl_path);
        std::string bmodel_rel = to_mod_rel(app, rep.bmodel_path);
        std::string bcm_rel = to_mod_rel(app, rep.bcm_path);
        bool export_ok = (ok != 0) && (rep.ok != 0);
        std::string err = export_ok ? std::string() : first_diag_message(diags, "Failed to export SnapMap room module.");

        DfJWriter jw;
        jw.raw("{\"kind\":\"worldeditExportResult\",\"ok\":"); jw.boolean(export_ok);
        jw.raw(",\"roomName\":"); jw.str(room_name);
        jw.raw(",\"report\":{");
        jw.key("ok"); jw.boolean(export_ok); jw.ch(',');
        jw.key("roomName"); jw.str_c(rep.room_name[0] ? rep.room_name : room_name.c_str()); jw.ch(',');
        jw.key("room_name"); jw.str_c(rep.room_name[0] ? rep.room_name : room_name.c_str()); jw.ch(',');
        jw.key("worldJsonRel"); jw.str(world_rel); jw.ch(',');
        jw.key("world_json_path"); jw.str(world_rel); jw.ch(',');
        jw.key("mapSourceRel"); jw.str(map_rel); jw.ch(',');
        jw.key("map_source_path"); jw.str(map_rel); jw.ch(',');
        jw.key("moduleDeclRel"); jw.str(mod_rel); jw.ch(',');
        jw.key("module_decl_path"); jw.str(mod_rel); jw.ch(',');
        jw.key("bmodelRel"); jw.str(bmodel_rel); jw.ch(',');
        jw.key("bmodel_path"); jw.str(bmodel_rel); jw.ch(',');
        jw.key("bcmRel"); jw.str(bcm_rel); jw.ch(',');
        jw.key("bcm_path"); jw.str(bcm_rel); jw.ch(',');
        jw.key("envDeclRel"); jw.str(env_rel); jw.ch(',');
        jw.key("env_decl_path"); jw.str(env_rel); jw.ch(',');
        jw.key("brushCount"); jw.i64(rep.brush_count); jw.ch(',');
        jw.key("brush_count"); jw.i64(rep.brush_count); jw.ch(',');
        jw.key("terrainPatchCount"); jw.i64(rep.terrain_patch_count); jw.ch(',');
        jw.key("terrain_patch_count"); jw.i64(rep.terrain_patch_count); jw.ch(',');
        jw.key("volumeCount"); jw.i64(rep.volume_count); jw.ch(',');
        jw.key("volume_count"); jw.i64(rep.volume_count); jw.ch(',');
        jw.key("traversalLinkCount"); jw.i64(rep.traversal_link_count); jw.ch(',');
        jw.key("traversal_link_count"); jw.i64(rep.traversal_link_count); jw.ch(',');
        jw.key("lightCount"); jw.i64(rep.light_count); jw.ch(',');
        jw.key("light_count"); jw.i64(rep.light_count); jw.ch(',');
        jw.key("shadowSlicesUsed"); jw.i64(rep.shadow_slices_used); jw.ch(',');
        jw.key("shadow_slices_used"); jw.i64(rep.shadow_slices_used); jw.ch(',');
        jw.key("walkableNavPolys"); jw.i64(rep.walkable_nav_polys); jw.ch(',');
        jw.key("walkable_nav_polys"); jw.i64(rep.walkable_nav_polys); jw.ch(',');
        jw.key("steepUnwalkableCells"); jw.i64(rep.steep_unwalkable_cells); jw.ch(',');
        jw.key("steep_unwalkable_cells"); jw.i64(rep.steep_unwalkable_cells); jw.ch(',');
        jw.key("objectsBudgetPct"); jw.f64(rep.objects_budget_pct); jw.ch(',');
        jw.key("objects_budget_pct"); jw.f64(rep.objects_budget_pct); jw.ch(',');
        jw.key("elapsedMs"); jw.f64(rep.elapsed_ms); jw.ch(',');
        jw.key("elapsed_ms"); jw.f64(rep.elapsed_ms);
        jw.raw("},\"diagnostics\":"); append_diags_array(jw, diags);
        if (!err.empty()) { jw.raw(",\"error\":"); jw.str(err); }
        jw.ch('}');
        df_diag_list_free(&diags);
        df_ui_post_json(app, jw.buf);

        if (export_ok) {
            post_project_tree(app);
            if (!app->open_rel_path.empty() &&
                (same_rel_ci(app->open_rel_path, map_rel) ||
                 same_rel_ci(app->open_rel_path, mod_rel) ||
                 same_rel_ci(app->open_rel_path, env_rel))) {
                send_file_loaded(app, app->open_rel_path);
            } else if (msg.boolean("openCode", false) && !map_rel.empty()) {
                send_file_loaded(app, map_rel);
            }
        }
        return;
    }

    /* Custom Enemy 7-Domain Bidirectional Contract RPCs */
    if (cmd == "enemyInspectList") {
        DfJWriter jw;
        jw.raw("{\"kind\":\"enemyInspectListResult\",\"ok\":true,\"enemies\":[");
        int count = 0;
        if (!app->active_mod_dir.empty()) {
            std::vector<std::string> files;
            collect_mod_files_rel(app->active_mod_dir, files);
            auto lower_str = [](std::string s) {
                for (char &c : s) c = (char)tolower((unsigned char)c);
                return s;
            };
            auto grab_q = [](const std::string &txt, const char *k) -> std::string {
                std::string nd = k;
                size_t p = 0;
                while ((p = txt.find(nd, p)) != std::string::npos) {
                    bool left_ok = (p == 0) || !(isalnum((unsigned char)txt[p - 1]) || txt[p - 1] == '_' || txt[p - 1] == '.');
                    if (!left_ok) { p += nd.size(); continue; }
                    size_t q = p + nd.size();
                    while (q < txt.size() && (txt[q] == ' ' || txt[q] == '\t')) q++;
                    if (q < txt.size() && txt[q] == '=') {
                        q++;
                        while (q < txt.size() && (txt[q] == ' ' || txt[q] == '\t')) q++;
                    }
                    if (q < txt.size() && txt[q] == '"') {
                        q++;
                        size_t e = txt.find('"', q);
                        if (e != std::string::npos) return txt.substr(q, e - q);
                    }
                    p += nd.size();
                }
                return "";
            };
            for (const std::string &rel : files) {
                if (!ends_with_ci(rel, ".decl")) continue;
                std::string low = lower_str(rel);
                if (low.find("entities/") != 0 && low.find("decls/entitydef/") != 0) continue;
                if (low.find("entities/weapons/") == 0 || low.find("weaponent") != std::string::npos) continue;
                if (low.find("placeablesnapaiencounter/") != std::string::npos) continue;
                std::string txt;
                if (!df_ui_read_text_file(df_ui_join_path(app->active_mod_dir, rel), txt)) continue;
                bool is_arch_enemy = (txt.find("type \"enemy\"") != std::string::npos ||
                                      txt.find("type enemy") != std::string::npos);
                bool is_actor = (low.find("/ai/") != std::string::npos ||
                                 low.find("demon") != std::string::npos ||
                                 low.find("monster") != std::string::npos ||
                                 low.find("boss") != std::string::npos ||
                                 low.find("guard") != std::string::npos ||
                                 low.find("mastermind") != std::string::npos ||
                                 txt.find("actorEditable") != std::string::npos ||
                                 txt.find("startingInventory") != std::string::npos ||
                                 txt.find("goreComponent") != std::string::npos ||
                                 txt.find("aiConstants") != std::string::npos ||
                                 is_arch_enemy);
                if (!is_actor) continue;
                std::string decl_name = rel;
                if (ends_with_ci(decl_name, ".decl")) decl_name = decl_name.substr(0, decl_name.size() - 5);
                size_t sl = decl_name.find_last_of('/');
                std::string slug = (sl == std::string::npos) ? decl_name : decl_name.substr(sl + 1);
                std::string disp = grab_q(txt, "displayName");
                if (disp.empty() && is_arch_enemy) disp = grab_q(txt, "name");
                if (disp.empty()) disp = slug;
                std::string inh = grab_q(txt, "inherit");
                std::string model = grab_q(txt, "renderModelInfo.model");
                if (model.empty()) model = grab_q(txt, "model");
                bool has_tune = df_ui_file_exists(df_ui_join_path(app->active_mod_dir, "scripts/lib/" + slug + "_tuning.lua"));
                if (count > 0) jw.ch(',');
                jw.raw("{\"relPath\":"); jw.str(rel);
                jw.raw(",\"declName\":"); jw.str(decl_name);
                jw.raw(",\"slug\":"); jw.str(slug);
                jw.raw(",\"displayName\":"); jw.str(disp);
                jw.raw(",\"inherit\":"); jw.str(inh);
                jw.raw(",\"model\":"); jw.str(model);
                jw.raw(",\"hasTuningLua\":"); jw.boolean(has_tune);
                jw.ch('}');
                count++;
                if (count >= 120) break;
            }
        }
        jw.raw("]}");
        df_ui_post_json(app, jw.buf);
        return;
    }

    if (cmd == "enemyInspectLoad") {
        std::string req_rel = msg.str("relPath", "");
        std::string rel_norm, abs_path;
        if (req_rel.empty() || !jail_mod_path(app, req_rel, rel_norm, abs_path) || !df_ui_file_exists(abs_path)) {
            df_ui_post_json(app, "{\"kind\":\"enemyInspectLoadResult\",\"ok\":false,\"error\":\"Actor declaration not found\"}");
            return;
        }
        std::string txt;
        df_ui_read_text_file(abs_path, txt);
        df_cst_doc_t *cdoc = nullptr;
        df_diag_list_t ign{}; df_diag_list_init(&ign);
        df_cst_parse_as(txt.c_str(), DF_CST_FMT_DECL, &cdoc, &ign);

        auto get_k = [&](const char *kp, const char *def_v) -> std::string {
            if (cdoc) {
                char *v = df_cst_get_value(cdoc, kp);
                if (v) { std::string s(v); free(v); return s; }
            }
            return std::string(def_v ? def_v : "");
        };

        std::string decl_outline = get_k("edit.outlineModel.declOutline", "");
        if (decl_outline.empty()) {
            /* Default stock demons inherit outlines/actoroutlines_coop unless explicitly cleared */
            decl_outline = (txt.find("declOutline = \"\"") != std::string::npos || txt.find("declOutline \"\"") != std::string::npos)
                ? "" : "outlines/actoroutlines_coop";
        }
        bool gk_outline_enabled = !decl_outline.empty();
        bool gk_pulse_enabled = (txt.find("syncNoVisuals = true") == std::string::npos);

        DfJWriter jw;
        jw.raw("{\"kind\":\"enemyInspectLoadResult\",\"ok\":true,\"relPath\":"); jw.str(rel_norm);
        jw.raw(",\"fields\":{");
        jw.key("inherit"); jw.str(get_k("inherit", "")); jw.ch(',');
        jw.key("displayName"); jw.str(get_k("edit.displayName", get_k("name", "").c_str())); jw.ch(',');
        jw.key("model"); jw.str(get_k("edit.renderModelInfo.model", get_k("renderModelInfo.model", "").c_str())); jw.ch(',');
        jw.key("scale"); jw.str(get_k("edit.renderModelInfo.scale", "1.0")); jw.ch(',');
        jw.key("maxHealth"); jw.str(get_k("edit.actorEditable.entityDamageComponent.maxHealth", get_k("health", "1000").c_str())); jw.ch(',');
        jw.key("entityDamage"); jw.str(get_k("edit.actorEditable.entityDamageComponent.entityDamage", "")); jw.ch(',');
        jw.key("declOutline"); jw.str(decl_outline); jw.ch(',');
        jw.key("gkOutlineEnabled"); jw.boolean(gk_outline_enabled); jw.ch(',');
        jw.key("gkPulseEnabled"); jw.boolean(gk_pulse_enabled); jw.ch(',');
        jw.key("staggerEnabled"); jw.boolean(get_k("edit.staggerEnabled", "true") != "false"); jw.ch(',');
        jw.key("syncDeathHealthRatio"); jw.str(get_k("edit.syncDeathHealthRatio", "0.25")); jw.ch(',');
        jw.key("onlyDieFromGK"); jw.boolean(get_k("edit.onlyDieFromGK", "false") == "true"); jw.ch(',');
        jw.key("chainsawMSToOverheat"); jw.str(get_k("edit.chainsawMSToOverheat", "500")); jw.ch(',');
        jw.key("goreGraph"); jw.str(get_k("edit.goreComponent.goreGraph", "")); jw.ch(',');
        jw.key("walkIKEnabled"); jw.boolean(get_k("edit.walkIK.enabled", "true") != "false"); jw.ch(',');
        jw.key("aasType"); jw.str(get_k("edit.aiConstants.aasType", "aas_monster48")); jw.ch(',');
        jw.key("walkSpeed"); jw.str(get_k("edit.aiConstants.walkSpeed", "180")); jw.ch(',');
        jw.key("runSpeed"); jw.str(get_k("edit.aiConstants.runSpeed", "340")); jw.ch(',');
        jw.key("turnRate"); jw.str(get_k("edit.aiConstants.turnRate", "360")); jw.ch(',');
        jw.key("flightEnabled"); jw.boolean(get_k("edit.aiConstants.flightEnabled", "false") == "true"); jw.ch(',');
        jw.key("aggroRadius"); jw.str(get_k("edit.aiConstants.aggroRadius", "1200")); jw.ch(',');
        jw.key("startingInventory"); jw.str(get_k("edit.startingInventory", ""));
        jw.raw("}}");
        if (cdoc) df_cst_free(cdoc);
        df_diag_list_free(&ign);
        df_ui_post_json(app, jw.buf);
        return;
    }

    if (cmd == "enemyInspectSave") {
        std::string req_rel = msg.str("relPath", "");
        std::string rel_norm, abs_path;
        if (req_rel.empty() || !jail_mod_path(app, req_rel, rel_norm, abs_path) || !df_ui_file_exists(abs_path)) {
            df_ui_post_json(app, "{\"kind\":\"enemyInspectSaveResult\",\"ok\":false,\"error\":\"Actor declaration not found\"}");
            return;
        }
        std::string txt;
        df_ui_read_text_file(abs_path, txt);
        df_cst_doc_t *cdoc = nullptr;
        df_diag_list_t diags{}; df_diag_list_init(&diags);
        if (!df_cst_parse_as(txt.c_str(), DF_CST_FMT_DECL, &cdoc, &diags) || !cdoc) {
            df_diag_list_free(&diags);
            df_ui_post_json(app, "{\"kind\":\"enemyInspectSaveResult\",\"ok\":false,\"error\":\"Could not parse actor declaration CST\"}");
            return;
        }

        const DfJVal *patches = msg.get("patches");
        if (patches && patches->type == DfJType::Object) {
            for (const auto &kv : patches->obj) {
                if (kv.first.empty()) continue;
                std::string sval;
                if (kv.second.type == DfJType::Bool) sval = kv.second.bval ? "true" : "false";
                else if (kv.second.type == DfJType::Number) {
                    char nb[64];
                    snprintf(nb, sizeof(nb), "%g", kv.second.nval);
                    sval = nb;
                } else {
                    sval = kv.second.sval;
                }
                df_cst_set_value(cdoc, kv.first.c_str(), sval.c_str(), &diags);
            }
        }
        size_t slen = 0;
        char *ser = df_cst_serialize(cdoc, &slen);
        bool wrote = false;
        if (ser && slen > 0) {
            wrote = df_ui_write_file_atomic(abs_path, ser, slen);
            free(ser);
        }
        df_cst_free(cdoc);
        df_diag_list_free(&diags);

        if (wrote) {
            if (same_rel_ci(app->open_rel_path, rel_norm)) send_file_loaded(app, rel_norm);
        }
        DfJWriter jw;
        jw.raw("{\"kind\":\"enemyInspectSaveResult\",\"ok\":"); jw.boolean(wrote);
        jw.raw(",\"relPath\":"); jw.str(rel_norm);
        jw.ch('}');
        df_ui_post_json(app, jw.buf);
        return;
    }

    /* Interactive 2D Tactical Arena & 2-Peer Co-op Simulator RPCs */
    auto send_sim_snapshot = [&](const char *kind_name) {
        auto &S = app->sim_session;
        DfJWriter jw;
        jw.raw("{\"kind\":"); jw.str_c(kind_name);
        jw.raw(",\"ok\":true,\"active\":"); jw.boolean(S.active);
        jw.raw(",\"tick\":"); jw.i64(S.tick);
        jw.raw(",\"timeS\":"); jw.f64(S.time_s);
        jw.raw(",\"actorDecl\":"); jw.str(S.actor_decl);
        jw.raw(",\"parityOk\":"); jw.boolean(S.parity_ok);
        jw.raw(",\"wire\":{\"sent\":"); jw.i64(S.sent);
        jw.raw(",\"dropped\":"); jw.i64(S.dropped);
        jw.raw(",\"reordered\":"); jw.i64(S.reordered);
        jw.raw(",\"bytesThisWindow\":"); jw.i64(S.window_bytes);
        jw.raw(",\"maxWindowBytes\":"); jw.i64(S.max_window_bytes);
        jw.raw(",\"maxMsgBytes\":"); jw.i64(S.max_msg_bytes);
        jw.raw(",\"lossPct\":"); jw.i64(S.loss_pct);
        jw.raw("},\"entities\":[");
        for (size_t i = 0; i < S.ents.size(); i++) {
            if (i > 0) jw.ch(',');
            const auto &e = S.ents[i];
            jw.raw("{\"id\":"); jw.i64(e.id);
            jw.raw(",\"sid\":"); jw.u64(e.sid);
            jw.raw(",\"isPlayer\":"); jw.boolean(e.is_player);
            jw.raw(",\"slot\":"); jw.i64(e.slot);
            jw.raw(",\"cls\":"); jw.str(e.cls);
            jw.raw(",\"def\":"); jw.str(e.def);
            jw.raw(",\"x\":"); jw.f64(e.x);
            jw.raw(",\"y\":"); jw.f64(e.y);
            jw.raw(",\"z\":"); jw.f64(e.z);
            jw.raw(",\"yaw\":"); jw.f64(e.yaw);
            jw.raw(",\"hp\":"); jw.f64(e.hp);
            jw.raw(",\"maxHp\":"); jw.f64(e.max_hp);
            jw.raw(",\"anim\":"); jw.str(e.anim);
            jw.raw(",\"staggered\":"); jw.boolean(e.staggered);
            jw.raw(",\"gkHighlight\":"); jw.boolean(e.gk_highlight);
            jw.raw(",\"targetId\":"); jw.i64(e.target_id);
            jw.raw(",\"modelOk\":"); jw.boolean(e.model_ok);
            jw.ch('}');
        }
        jw.raw("],\"projectiles\":[");
        for (size_t i = 0; i < S.projs.size(); i++) {
            if (i > 0) jw.ch(',');
            jw.raw("{\"x\":"); jw.f64(S.projs[i].x);
            jw.raw(",\"y\":"); jw.f64(S.projs[i].y);
            jw.ch('}');
        }
        jw.raw("],\"diagnostics\":[");
        for (size_t i = 0; i < S.diags.size(); i++) {
            if (i > 0) jw.ch(',');
            jw.str(S.diags[i]);
        }
        jw.raw("]}");
        df_ui_post_json(app, jw.buf);
    };

    auto step_sim_ticks = [&](int n_ticks) {
        auto &S = app->sim_session;
        if (!S.active) return;
        const float dt = 1.0f / 60.0f;
        for (int t = 0; t < n_ticks; t++) {
            S.tick++;
            S.time_s += dt;
            if ((S.tick % 60) == 0) S.window_bytes = std::max(0, S.window_bytes - 1200);

            /* Advance projectiles */
            for (size_t pi = 0; pi < S.projs.size(); ) {
                S.projs[pi].x += S.projs[pi].vx * dt;
                S.projs[pi].y += S.projs[pi].vy * dt;
                S.projs[pi].life--;
                if (S.projs[pi].life <= 0) S.projs.erase(S.projs.begin() + pi);
                else pi++;
            }

            /* Update demon kinematic pursuit & attacks */
            for (auto &d : S.ents) {
                if (d.is_player || d.hp <= 0.0f) continue;
                if (d.staggered) {
                    d.anim = "stagger_loop";
                    continue;
                }
                int best_p = -1;
                float best_d2 = 1.0e18f;
                for (size_t j = 0; j < S.ents.size(); j++) {
                    if (!S.ents[j].is_player) continue;
                    float dx = S.ents[j].x - d.x;
                    float dy = S.ents[j].y - d.y;
                    float d2 = dx * dx + dy * dy;
                    if (d2 < best_d2) { best_d2 = d2; best_p = (int)j; }
                }
                if (best_p >= 0) {
                    d.target_id = S.ents[best_p].id;
                    float dx = S.ents[best_p].x - d.x;
                    float dy = S.ents[best_p].y - d.y;
                    float dist = std::sqrt(dx * dx + dy * dy);
                    d.yaw = std::atan2(dy, dx) * (180.0f / 3.14159265f);
                    if (dist > 150.0f) {
                        d.anim = "run";
                        d.x += (dx / dist) * d.move_speed * dt;
                        d.y += (dy / dist) * d.move_speed * dt;
                    } else {
                        d.anim = "attack_ranged";
                        if ((S.tick % 45) == 0 && S.projs.size() < 24) {
                            S.projs.push_back({ d.x, d.y, (dx / std::max(1.0f, dist)) * 380.0f, (dy / std::max(1.0f, dist)) * 380.0f, 90 });
                            S.sent++;
                            S.window_bytes = std::min(S.max_window_bytes, S.window_bytes + 84);
                        }
                    }
                    /* Simulated 0x32 snapshot replication */
                    if ((S.tick % 6) == 0) {
                        S.rng = S.rng * 1664525u + 1013904223u;
                        int roll = (int)((S.rng >> 16) % 100u);
                        if (roll < S.loss_pct) S.dropped++;
                        else if (roll < S.loss_pct + S.reorder_pct) { S.reordered++; S.sent++; }
                        else { S.sent++; S.window_bytes = std::min(S.max_window_bytes, S.window_bytes + 56); }
                    }
                }
            }
        }
    };

    if (cmd == "simSessionStart") {
        auto &S = app->sim_session;
        S = DfUiApp::SimSession();
        S.active = true;
        S.loss_pct = std::clamp(msg.integer("lossPct", 0), 0, 50);
        S.reorder_pct = std::clamp(msg.integer("reorderPct", 0), 0, 50);
        S.actor_decl = msg.str("actorDecl", "entities/custom_enemy.decl");

        DfUiApp::SimActorEnt p1;
        p1.id = 1; p1.sid = 0x01000001u; p1.is_player = true; p1.slot = 0;
        p1.cls = "idPlayer"; p1.def = "player/host_p1";
        p1.x = -260.0f; p1.y = 40.0f; p1.hp = 100.0f; p1.max_hp = 100.0f; p1.anim = "idle";
        S.ents.push_back(p1);

        int peers = std::clamp(msg.integer("peers", 2), 1, 4);
        if (peers >= 2) {
            DfUiApp::SimActorEnt p2;
            p2.id = 2; p2.sid = 0x01000002u; p2.is_player = true; p2.slot = 1;
            p2.cls = "idPlayer"; p2.def = "player/guest_p2";
            p2.x = -200.0f; p2.y = -180.0f; p2.hp = 100.0f; p2.max_hp = 100.0f; p2.anim = "idle";
            S.ents.push_back(p2);
        }

        DfUiApp::SimActorEnt d1;
        d1.id = 3; d1.sid = 0x01000010u; d1.is_player = false; d1.slot = -1;
        d1.cls = "idAI2"; d1.def = S.actor_decl;
        d1.x = 240.0f; d1.y = 20.0f; d1.yaw = 180.0f;
        d1.hp = 1000.0f; d1.max_hp = 1000.0f; d1.anim = "idle";
        d1.stagger_ratio = 0.25f; d1.gk_highlight = true; d1.target_id = 1;

        /* Seed demon vitals, locomotion, stagger & Glory Kill highlight from the real actor .decl */
        if (!app->active_mod_dir.empty() && !S.actor_decl.empty()) {
            std::string arel, aabs, atxt;
            if (jail_mod_path(app, S.actor_decl, arel, aabs) && df_ui_read_text_file(aabs, atxt)) {
                df_cst_doc_t *cdoc = nullptr;
                df_diag_list_t ign{}; df_diag_list_init(&ign);
                if (df_cst_parse_as(atxt.c_str(), DF_CST_FMT_DECL, &cdoc, &ign) && cdoc) {
                    auto gk = [&](const char *kp) -> std::string {
                        char *v = df_cst_get_value(cdoc, kp);
                        if (!v) return "";
                        std::string s(v); free(v); return s;
                    };
                    std::string mhp = gk("edit.actorEditable.entityDamageComponent.maxHealth");
                    if (mhp.empty()) mhp = gk("health");
                    if (!mhp.empty() && atof(mhp.c_str()) > 0.0) {
                        d1.max_hp = d1.hp = (float)atof(mhp.c_str());
                    }
                    std::string rspd = gk("edit.aiConstants.runSpeed");
                    if (!rspd.empty() && atof(rspd.c_str()) > 10.0) {
                        d1.move_speed = (float)atof(rspd.c_str()) * 0.45f;
                    }
                    std::string sdr = gk("edit.syncDeathHealthRatio");
                    if (!sdr.empty() && atof(sdr.c_str()) > 0.0) {
                        d1.stagger_ratio = std::clamp((float)atof(sdr.c_str()), 0.05f, 0.9f);
                    }
                    std::string outl = gk("edit.outlineModel.declOutline");
                    if (atxt.find("declOutline = \"\"") != std::string::npos ||
                        atxt.find("declOutline \"\"") != std::string::npos ||
                        atxt.find("syncNoVisuals = true") != std::string::npos) {
                        d1.gk_highlight = false;
                    } else if (!outl.empty()) {
                        d1.gk_highlight = true;
                    }
                    df_cst_free(cdoc);
                }
                df_diag_list_free(&ign);
            }
        }

        /* Check live Layer 6 co-op model parity on the active mod (check_coop=1, check_all_installed=0!) */
        S.parity_ok = true;
        if (!app->active_mod_dir.empty()) {
            df_audit_opts_t ao = { 1, 0, 0, 6 };
            df_audit_report_t ar{};
            df_diag_list_t ad{}; df_diag_list_init(&ad);
            df_audit_mod(&app->core, app->active_mod_dir.c_str(), &ao, &ar, &ad);
            for (size_t di = 0; di < ad.count; di++) {
                if (ad.items[di].layer == 6 && ad.items[di].severity == DF_SEV_ERROR) {
                    S.parity_ok = false;
                    d1.model_ok = false;
                    if (S.diags.size() < 8) S.diags.push_back(std::string(ad.items[di].code ? ad.items[di].code : "L6") + ": " + (ad.items[di].message ? ad.items[di].message : ""));
                }
            }
            df_diag_list_free(&ad);
        }
        S.ents.push_back(d1);
        S.sent = 3;
        S.window_bytes = 280;
        send_sim_snapshot("simSessionSnapshot");
        return;
    }

    if (cmd == "simSessionStep") {
        if (msg.get("lossPct")) app->sim_session.loss_pct = std::clamp(msg.integer("lossPct", 0), 0, 50);
        int ticks = std::clamp(msg.integer("ticks", 15), 1, 300);
        step_sim_ticks(ticks);
        send_sim_snapshot("simSessionSnapshot");
        return;
    }

    if (cmd == "simSessionMovePlayer") {
        int slot = msg.integer("slot", 1);
        float nx = (float)msg.number("x", 0.0);
        float ny = (float)msg.number("y", 0.0);
        for (auto &e : app->sim_session.ents) {
            if (e.is_player && e.slot == slot) {
                e.x = std::clamp(nx, -480.0f, 480.0f);
                e.y = std::clamp(ny, -320.0f, 320.0f);
            }
        }
        send_sim_snapshot("simSessionSnapshot");
        return;
    }

    if (cmd == "simSessionInject") {
        auto &S = app->sim_session;
        std::string act = msg.str("action", "damage");
        if (act == "damage") {
            float amt = (float)msg.number("amount", 250.0);
            for (auto &e : S.ents) {
                if (!e.is_player) {
                    e.hp = std::max(0.0f, e.hp - amt);
                    if (e.hp > 0.0f && (e.hp / std::max(1.0f, e.max_hp)) <= e.stagger_ratio) {
                        e.staggered = true;
                        e.anim = "stagger_loop";
                    } else if (e.hp <= 0.0f) {
                        e.anim = "death";
                        e.staggered = false;
                    }
                    S.sent++;
                    S.window_bytes = std::min(S.max_window_bytes, S.window_bytes + 64);
                }
            }
        } else if (act == "force_stagger") {
            for (auto &e : S.ents) {
                if (!e.is_player && e.hp > 0.0f) {
                    e.hp = std::min(e.hp, e.max_hp * 0.2f);
                    e.staggered = true;
                    e.anim = "stagger_loop";
                    S.sent++;
                    S.window_bytes = std::min(S.max_window_bytes, S.window_bytes + 48);
                }
            }
        } else if (act == "glory_kill") {
            for (auto &e : S.ents) {
                if (!e.is_player && e.hp > 0.0f) {
                    e.hp = 0.0f;
                    e.staggered = false;
                    e.anim = "sync_glory_kill";
                    S.sent += 2;
                    S.window_bytes = std::min(S.max_window_bytes, S.window_bytes + 128);
                }
            }
        } else if (act == "late_join_guest") {
            S.sent += 4;
            S.window_bytes = std::min(S.max_window_bytes, S.window_bytes + 320);
            S.diags.push_back(S.parity_ok
                ? "Late-join Guest P2 snapshot synced: render model & spawnId verified."
                : "Late-join Guest P2 DESYNC: missing model-bearing weaponEntityDef on networked AI.");
        } else if (act == "loss_toggle") {
            S.loss_pct = (S.loss_pct > 0) ? 0 : 15;
            S.reorder_pct = (S.loss_pct > 0) ? 15 : 0;
        }
        send_sim_snapshot("simSessionSnapshot");
        return;
    }

    if (cmd == "simSessionStop") {
        app->sim_session.active = false;
        send_sim_snapshot("simSessionSnapshot");
        return;
    }

    if (cmd == "composerList") {
        std::string domain = msg.str("domain", "enemy");
        std::vector<std::string> docs;
        const char *sub = composer_subdir_for_domain(domain);
        std::string suf = composer_suffix_for_domain(domain);
        if (!app->active_mod_dir.empty() && sub[0]) {
            collect_vscript_docs(app->active_mod_dir, sub, suf.c_str(), docs);
        }
        DfJWriter jw;
        jw.raw("{\"kind\":\"composerListResult\",\"ok\":true,\"domain\":");
        jw.str(domain);
        jw.raw(",\"docs\":");
        append_str_array(jw, docs);
        jw.ch('}');
        df_ui_post_json(app, jw.buf);
        return;
    }

    if (cmd == "composerInit") {
        std::string domain = msg.str("domain", "enemy");
        std::string name = sanitize_slug_id(msg.str("name", "custom_asset"), "custom_asset");
        std::string tpl_id = msg.str("templateId", msg.str("template_id", msg.str("template", "").c_str()).c_str());

        if (app->active_mod_dir.empty()) {
            DfJWriter jw;
            jw.raw("{\"kind\":\"composerDocLoaded\",\"ok\":false,\"domain\":"); jw.str(domain);
            jw.raw(",\"relPath\":\"\",\"doc\":null,\"preview\":null,\"error\":\"Open or create a mod workspace first.\"}");
            df_ui_post_json(app, jw.buf);
            return;
        }

        const char *sub = composer_subdir_for_domain(domain);
        if (!sub[0]) {
            DfJWriter jw;
            jw.raw("{\"kind\":\"composerDocLoaded\",\"ok\":false,\"domain\":"); jw.str(domain);
            jw.raw(",\"relPath\":\"\",\"doc\":null,\"preview\":null,\"error\":\"Unsupported composer domain.\"}");
            df_ui_post_json(app, jw.buf);
            return;
        }

        char out_sidecar[1024] = {0};
        df_diag_list_t diags;
        df_diag_list_init(&diags);
        int ok = df_composer_init_doc(&app->core, app->active_mod_dir.c_str(),
                                      domain.c_str(), name.c_str(),
                                      tpl_id.empty() ? nullptr : tpl_id.c_str(),
                                      out_sidecar, sizeof(out_sidecar), &diags);

        std::string rel_cand = to_mod_rel(app, out_sidecar);
        if (rel_cand.empty()) {
            rel_cand = std::string(sub) + "/" + name + composer_suffix_for_domain(domain);
        }
        std::string rel_norm, abs_path;
        bool jailed = jail_mod_path(app, rel_cand, rel_norm, abs_path);

        /* Pre-merge bootstrap sidecar fallback ONLY when composer_bootstrap returns 0 with 0 diags */
        if (!ok && diags.count == 0 && jailed) {
            std::string boot_doc = build_bootstrap_composer_doc(domain, name, tpl_id);
            ok = df_ui_write_file_atomic(abs_path, boot_doc.data(), boot_doc.size()) ? 1 : 0;
        }

        std::string doc_txt;
        bool read_ok = (ok != 0) && jailed && df_ui_read_text_file(abs_path, doc_txt);
        char *prev_c = read_ok ? df_composer_preview_json(&app->core, app->active_mod_dir.c_str(),
                                                          domain.c_str(), doc_txt.c_str(), &diags)
                               : nullptr;
        std::string prev_txt = (prev_c && prev_c[0]) ? std::string(prev_c) : std::string();
        if (prev_c) free(prev_c);

        if (read_ok) {
            app->vp_world.active = false;
            df_ui_viewport_sync_composer_overlay(app, domain, doc_txt, prev_txt);
            if (is_empty_composer_preview_bootstrap(prev_txt)) {
                prev_txt = serialize_composer_preview_from_vp(app->vp_composer);
            }
            post_project_tree(app);
        }
        std::string err = read_ok ? std::string() : first_diag_message(diags, "Failed to initialize composer document.");

        DfJWriter jw;
        jw.raw("{\"kind\":\"composerDocLoaded\",\"ok\":"); jw.boolean(read_ok);
        jw.raw(",\"domain\":"); jw.str(domain);
        jw.raw(",\"relPath\":"); jw.str(rel_norm);
        jw.raw(",\"doc\":"); put_json_or_null(jw, doc_txt);
        jw.raw(",\"preview\":"); put_json_or_null(jw, prev_txt);
        jw.raw(",\"diagnostics\":"); append_diags_array(jw, diags);
        if (!err.empty()) { jw.raw(",\"error\":"); jw.str(err); }
        jw.ch('}');
        df_diag_list_free(&diags);
        df_ui_post_json(app, jw.buf);
        return;
    }

    if (cmd == "composerLoad") {
        std::string req_rel = msg.str("relPath", "");
        std::string domain = msg.str("domain", infer_composer_domain_from_rel(req_rel).c_str());
        std::string rel_norm, abs_path;
        bool allowed = jail_mod_path(app, req_rel, rel_norm, abs_path) &&
                       starts_with_ci(rel_norm, ".studio/") && ends_with_ci(rel_norm, ".json");
        std::string doc_txt;
        DfJVal parsed_doc;
        bool ok = allowed && df_ui_read_text_file(abs_path, doc_txt) && df_ui_json_parse(doc_txt, parsed_doc);
        if (ok && domain.empty()) domain = parsed_doc.str("domain", "enemy");

        df_diag_list_t diags;
        df_diag_list_init(&diags);
        std::string prev_txt;
        if (ok) {
            char *prev_c = df_composer_preview_json(&app->core, app->active_mod_dir.c_str(),
                                                    domain.c_str(), doc_txt.c_str(), &diags);
            if (prev_c) { prev_txt = prev_c; free(prev_c); }
            app->vp_world.active = false;
            df_ui_viewport_sync_composer_overlay(app, domain, doc_txt, prev_txt);
            if (is_empty_composer_preview_bootstrap(prev_txt)) {
                prev_txt = serialize_composer_preview_from_vp(app->vp_composer);
            }
        }

        DfJWriter jw;
        jw.raw("{\"kind\":\"composerDocLoaded\",\"ok\":"); jw.boolean(ok);
        jw.raw(",\"domain\":"); jw.str(domain);
        jw.raw(",\"relPath\":"); jw.str(rel_norm);
        jw.raw(",\"doc\":");
        if (ok) put_json_or_null(jw, doc_txt);
        else jw.raw("null");
        jw.raw(",\"preview\":"); put_json_or_null(jw, prev_txt);
        jw.raw(",\"diagnostics\":"); append_diags_array(jw, diags);
        if (!ok) {
            jw.raw(",\"error\":");
            jw.str(!allowed ? "Composer sidecar must reside under .studio/*.json inside the active mod."
                            : "Could not read or parse composer sidecar JSON.");
        }
        jw.ch('}');
        df_diag_list_free(&diags);
        df_ui_post_json(app, jw.buf);
        return;
    }

    if (cmd == "composerPreview") {
        std::string domain = msg.str("domain", "enemy");
        std::string doc_txt = msg.str("docJson", "");
        if (doc_txt.empty()) {
            const DfJVal *dv = msg.get("doc") ? msg.get("doc") : msg.get("docJson");
            if (dv && dv->type == DfJType::Object) {
                DfJWriter djw;
                serialize_jval(djw, *dv);
                doc_txt = djw.buf;
            }
        }
        if (doc_txt.empty()) doc_txt = "{}";

        df_diag_list_t diags;
        df_diag_list_init(&diags);
        char *prev_c = df_composer_preview_json(&app->core,
                                                app->active_mod_dir.empty() ? nullptr : app->active_mod_dir.c_str(),
                                                domain.c_str(), doc_txt.c_str(), &diags);
        std::string prev_txt = (prev_c && prev_c[0]) ? std::string(prev_c) : std::string();
        if (prev_c) free(prev_c);

        if (_stricmp(domain.c_str(), "hud") != 0) {
            app->vp_world.active = false;
            df_ui_viewport_sync_composer_overlay(app, domain, doc_txt, prev_txt);
            if (is_empty_composer_preview_bootstrap(prev_txt)) {
                prev_txt = serialize_composer_preview_from_vp(app->vp_composer);
            }
        }

        DfJWriter jw;
        jw.raw("{\"kind\":\"composerPreviewResult\",\"ok\":"); jw.boolean(diags.error_count == 0);
        jw.raw(",\"domain\":"); jw.str(domain);
        jw.raw(",\"preview\":"); put_json_or_null(jw, prev_txt);
        jw.raw(",\"diagnostics\":"); append_diags_array(jw, diags);
        jw.ch('}');
        df_diag_list_free(&diags);
        df_ui_post_json(app, jw.buf);
        return;
    }

    if (cmd == "composerSaveCompile") {
        std::string req_rel = msg.str("relPath", "");
        std::string domain = msg.str("domain", infer_composer_domain_from_rel(req_rel).c_str());
        std::string rel_norm, abs_path;
        bool allowed = jail_mod_path(app, req_rel, rel_norm, abs_path) &&
                       starts_with_ci(rel_norm, ".studio/") && ends_with_ci(rel_norm, ".json");

        std::string content = msg.str("content", "");
        if (content.empty()) {
            const DfJVal *cv = msg.get("content") ? msg.get("content") : msg.get("doc");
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
            jw.raw("{\"kind\":\"composerCompileResult\",\"ok\":false,\"domain\":"); jw.str(domain);
            jw.raw(",\"relPath\":"); jw.str(rel_norm);
            jw.raw(",\"report\":{\"ok\":false},\"diagnostics\":[],\"error\":");
            jw.str(!allowed ? "Composer sidecar path must reside under .studio/*.json inside the active mod."
                            : "Composer sidecar content cannot be empty.");
            jw.ch('}');
            df_ui_post_json(app, jw.buf);
            return;
        }

        std::string rel_win = rel_norm;
        for (char &c : rel_win) if (c == '/') c = '\\';
        df_diag_list_t diags;
        df_diag_list_init(&diags);
        int wrote = df_coedit_write_transactional(app->bus, app->active_mod_dir.c_str(), rel_win.c_str(),
                                                  reinterpret_cast<const unsigned char *>(content.data()),
                                                  content.size(), "composer-save", &diags);
        if (!wrote) wrote = df_ui_write_file_atomic(abs_path, content.data(), content.size()) ? 1 : 0;

        df_composer_report_t rep;
        std::memset(&rep, 0, sizeof(rep));
        int comp_ok = wrote ? df_composer_compile_doc(&app->core, app->active_mod_dir.c_str(), abs_path.c_str(), &rep, &diags) : 0;

        /* Pre-merge bootstrap compile fallback ONLY when composer_bootstrap returns 0 with 0 diags */
        if (wrote && !comp_ok && diags.count == 0) {
            DfJVal doc_v;
            df_ui_json_parse(content, doc_v);
            std::string cname = sanitize_slug_id(doc_v.str("name", "custom_asset"), "custom_asset");
            rep.ok = 1;
            snprintf(rep.domain, sizeof(rep.domain), "%s", domain.c_str());
            snprintf(rep.name, sizeof(rep.name), "%s", cname.c_str());
            snprintf(rep.sidecar_path, sizeof(rep.sidecar_path), "%s", rel_norm.c_str());
            if (_stricmp(domain.c_str(), "hud") == 0) {
                std::string p_out = "player/huds/" + cname + ".json";
                std::string s_out = "scripts/" + cname + "_hud.lua";
                std::string htxt = "{\n  \"name\": \"" + cname + "\",\n  \"aspect\": \"16:9\"\n}\n";
                std::string ltxt = "api = 1\n\nlocal M = {}\nreturn M\n";
                df_ui_write_file_atomic(df_ui_join_path(app->active_mod_dir, p_out), htxt.data(), htxt.size());
                df_ui_write_file_atomic(df_ui_join_path(app->active_mod_dir, s_out), ltxt.data(), ltxt.size());
                snprintf(rep.primary_out_path, sizeof(rep.primary_out_path), "%s", p_out.c_str());
                snprintf(rep.script_out_path, sizeof(rep.script_out_path), "%s", s_out.c_str());
                rep.files_written = 2;
            } else if (_stricmp(domain.c_str(), "enemy") == 0) {
                std::string p_out = "entities/" + cname + ".decl";
                std::string s_out = "scripts/" + cname + "_fsm.lua";
                std::string dtxt = "// Generated enemy declaration\n{\n    type enemy\n    name \"" + cname + "\"\n    standin imp\n    toybox yes\n}\n";
                std::string ltxt = "api = 1\n\nlocal M = {}\nreturn M\n";
                df_ui_write_file_atomic(df_ui_join_path(app->active_mod_dir, p_out), dtxt.data(), dtxt.size());
                df_ui_write_file_atomic(df_ui_join_path(app->active_mod_dir, s_out), ltxt.data(), ltxt.size());
                snprintf(rep.primary_out_path, sizeof(rep.primary_out_path), "%s", p_out.c_str());
                snprintf(rep.script_out_path, sizeof(rep.script_out_path), "%s", s_out.c_str());
                rep.files_written = 2;
            } else if (_stricmp(domain.c_str(), "weapon") == 0) {
                std::string p_out = "weapons/" + cname + ".decl";
                std::string s_out = "scripts/" + cname + "_weapon.lua";
                std::string dtxt = "// Generated weapon declaration\n{\n    type weapon\n    name \"" + cname + "\"\n}\n";
                std::string ltxt = "api = 1\n\nlocal M = {}\nreturn M\n";
                df_ui_write_file_atomic(df_ui_join_path(app->active_mod_dir, p_out), dtxt.data(), dtxt.size());
                df_ui_write_file_atomic(df_ui_join_path(app->active_mod_dir, s_out), ltxt.data(), ltxt.size());
                snprintf(rep.primary_out_path, sizeof(rep.primary_out_path), "%s", p_out.c_str());
                snprintf(rep.script_out_path, sizeof(rep.script_out_path), "%s", s_out.c_str());
                rep.files_written = 2;
            } else if (_stricmp(domain.c_str(), "fx") == 0) {
                std::string p_out = "effects/" + cname + ".decl";
                std::string e_out = "fga/" + cname + ".fga";
                std::string dtxt = "// Generated FX declaration\n{\n    type fx\n    name \"" + cname + "\"\n}\n";
                std::string ftxt = "4, 4, 4,\n-64, -64, 0,\n64, 64, 128,\n0, 12, 24,\n";
                df_ui_write_file_atomic(df_ui_join_path(app->active_mod_dir, p_out), dtxt.data(), dtxt.size());
                df_ui_write_file_atomic(df_ui_join_path(app->active_mod_dir, e_out), ftxt.data(), ftxt.size());
                snprintf(rep.primary_out_path, sizeof(rep.primary_out_path), "%s", p_out.c_str());
                snprintf(rep.extra_out_path, sizeof(rep.extra_out_path), "%s", e_out.c_str());
                rep.files_written = 2;
            }
            comp_ok = 1;
        }

        bool ok = wrote && (comp_ok != 0) && (rep.ok != 0);
        char *prev_c = df_composer_preview_json(&app->core, app->active_mod_dir.c_str(),
                                                domain.c_str(), content.c_str(), &diags);
        std::string prev_txt = (prev_c && prev_c[0]) ? std::string(prev_c) : std::string();
        if (prev_c) free(prev_c);
        if (_stricmp(domain.c_str(), "hud") != 0) {
            app->vp_world.active = false;
            df_ui_viewport_sync_composer_overlay(app, domain, content, prev_txt);
            if (is_empty_composer_preview_bootstrap(prev_txt)) {
                prev_txt = serialize_composer_preview_from_vp(app->vp_composer);
            }
        }

        std::string side_rel = to_mod_rel(app, rep.sidecar_path);
        if (side_rel.empty()) side_rel = rel_norm;
        std::string prim_rel = to_mod_rel(app, rep.primary_out_path);
        std::string scr_rel = to_mod_rel(app, rep.script_out_path);
        std::string ext_rel = to_mod_rel(app, rep.extra_out_path);
        std::string err = ok ? std::string() : first_diag_message(diags, "Composer compile failed.");

        DfJWriter jw;
        jw.raw("{\"kind\":\"composerCompileResult\",\"ok\":"); jw.boolean(ok);
        jw.raw(",\"domain\":"); jw.str(domain);
        jw.raw(",\"relPath\":"); jw.str(rel_norm);
        jw.raw(",\"preview\":"); put_json_or_null(jw, prev_txt);
        jw.raw(",\"report\":{");
        jw.key("ok"); jw.boolean(ok); jw.ch(',');
        jw.key("domain"); jw.str_c(rep.domain[0] ? rep.domain : domain.c_str()); jw.ch(',');
        jw.key("name"); jw.str_c(rep.name); jw.ch(',');
        jw.key("sidecarRel"); jw.str(side_rel); jw.ch(',');
        jw.key("sidecar_path"); jw.str(side_rel); jw.ch(',');
        jw.key("primaryOutRel"); jw.str(prim_rel); jw.ch(',');
        jw.key("primary_out_path"); jw.str(prim_rel); jw.ch(',');
        jw.key("scriptOutRel"); jw.str(scr_rel); jw.ch(',');
        jw.key("script_out_path"); jw.str(scr_rel); jw.ch(',');
        jw.key("extraOutRel"); jw.str(ext_rel); jw.ch(',');
        jw.key("extra_out_path"); jw.str(ext_rel); jw.ch(',');
        jw.key("filesWritten"); jw.i64(rep.files_written); jw.ch(',');
        jw.key("files_written"); jw.i64(rep.files_written); jw.ch(',');
        jw.key("elapsedMs"); jw.f64(rep.elapsed_ms); jw.ch(',');
        jw.key("elapsed_ms"); jw.f64(rep.elapsed_ms);
        jw.raw("},\"diagnostics\":"); append_diags_array(jw, diags);
        if (!err.empty()) { jw.raw(",\"error\":"); jw.str(err); }
        jw.ch('}');
        df_diag_list_free(&diags);
        df_ui_post_json(app, jw.buf);

        if (wrote) {
            post_project_tree(app);
            if (!app->open_rel_path.empty() &&
                (same_rel_ci(app->open_rel_path, rel_norm) ||
                 same_rel_ci(app->open_rel_path, prim_rel) ||
                 same_rel_ci(app->open_rel_path, scr_rel) ||
                 same_rel_ci(app->open_rel_path, ext_rel))) {
                send_file_loaded(app, app->open_rel_path);
            } else if (msg.boolean("openCode", false) && !prim_rel.empty()) {
                send_file_loaded(app, prim_rel);
            }
        }
        return;
    }

    /* Interactive 3D Viewport World / Terrain / Walk / Scale / Composer Overlay RPCs */
    if (cmd == "viewportSetWorldActive") {
        app->vp_world.active = msg.boolean("active", false);
        if (app->vp_world.active && app->vp_world.brushes.empty() && app->vp_world.terrains.empty()) {
            df_ui_viewport_build_fallback_world(app, app->vp_world.template_id);
        }
        if (!app->vp_world.active) {
            app->vp_world.brush_drag = DfVpBrushDrag();
            app->vp_world.sculpt_cursor.valid = false;
        }
        df_ui_post_json(app, "{\"kind\":\"viewportWorldUpdated\",\"ok\":true}");
        return;
    }

    if (cmd == "viewportSetWorldTool") {
        std::string mode = msg.str("mode", "select");
        if (mode == "sculpt") mode = "terrainSculpt";
        app->vp_world.tool_mode = mode;
        const DfJVal *ov = msg.get("opts");
        const DfJVal &o = (ov && ov->type == DfJType::Object) ? *ov : msg;
        if (o.get("active")) app->vp_world.active = o.boolean("active", app->vp_world.active);
        else if (mode != "none") app->vp_world.active = true;
        if (app->vp_world.active && app->vp_world.brushes.empty() && app->vp_world.terrains.empty()) {
            df_ui_viewport_build_fallback_world(app, app->vp_world.template_id);
        }
        std::string rname = o.str("roomName", "");
        if (!rname.empty()) app->vp_world.room_name = sanitize_slug_id(rname, "arena_main");
        if (o.get("grid") || o.get("snapGrid")) {
            app->vp_world.grid_snap = std::clamp((float)o.number("grid", o.number("snapGrid", 16.0)), 1.0f, 512.0f);
        }
        if (o.get("selectedId")) app->vp_world.selected_id = o.str("selectedId", "");
        if (o.get("navHull") || o.get("hull")) {
            app->vp_world.nav_hull = o.str("navHull", o.str("hull", app->vp_world.nav_hull.c_str()).c_str());
            df_ui_viewport_rebuild_world_nav(app);
        }
        if (mode == "navmeshPreview") {
            app->vp_world.scale_flags.navmesh = true;
        }
        if (o.get("brushOp") || o.get("op")) {
            app->vp_world.sculpt_cursor.op = o.str("brushOp", o.str("op", "raise").c_str());
        }
        if (o.get("terrainId")) app->vp_world.sculpt_cursor.terrain_id = o.str("terrainId", "");
        if (o.get("radius")) app->vp_world.sculpt_cursor.radius = std::max(8.0f, (float)o.number("radius", 256.0));
        if (o.get("strength")) app->vp_world.sculpt_cursor.strength = (float)o.number("strength", 18.0);
        if (o.get("targetZ") || o.get("target_z")) {
            app->vp_world.sculpt_cursor.target_z = (float)o.number("targetZ", o.number("target_z", 0.0));
        }
        if (o.get("paintLayer") || o.get("paint_layer")) {
            app->vp_world.sculpt_cursor.paint_layer = std::clamp(o.integer("paintLayer", o.integer("paint_layer", 0)), 0, 3);
        }
        if (o.get("slopeOverlay") || o.get("steepSlopes") || o.get("steepOverlay") || o.get("showSteep")) {
            bool st_on = o.boolean("slopeOverlay",
                         o.boolean("steepSlopes", o.boolean("steepOverlay", o.boolean("showSteep", true))));
            app->vp_world.scale_flags.steep_slopes = st_on;
        }
        if (mode != "terrainSculpt") app->vp_world.sculpt_cursor.valid = false;
        df_ui_post_json(app, "{\"kind\":\"viewportWorldUpdated\",\"ok\":true}");
        return;
    }

    if (cmd == "viewportSetWorldScene") {
        const DfJVal *sv = msg.get("scene");
        if (!sv || sv->type == DfJType::Null || (sv->type == DfJType::Bool && !sv->bval)) {
            app->vp_world.active = false;
            df_ui_post_json(app, "{\"kind\":\"viewportWorldUpdated\",\"ok\":true}");
            return;
        }
        std::string rname = sanitize_slug_id(msg.str("roomName", app->vp_world.room_name.c_str()), "arena_main");
        std::string doc_s, prev_s;
        if (sv->type == DfJType::Object) {
            if (sv->get("preview") && sv->get("preview")->type == DfJType::Object) {
                DfJWriter pjw; serialize_jval(pjw, *sv->get("preview")); prev_s = pjw.buf;
            }
            if (sv->get("doc") && sv->get("doc")->type == DfJType::Object) {
                DfJWriter djw; serialize_jval(djw, *sv->get("doc")); doc_s = djw.buf;
            }
            if (prev_s.empty() && doc_s.empty()) {
                DfJWriter pjw; serialize_jval(pjw, *sv); prev_s = pjw.buf;
            }
        } else if (sv->type == DfJType::String) {
            prev_s = sv->sval;
        }
        df_ui_viewport_sync_world_scene(app, rname, doc_s, prev_s);
        df_ui_post_json(app, "{\"kind\":\"viewportWorldUpdated\",\"ok\":true}");
        return;
    }

    if (cmd == "viewportSetComposerOverlay") {
        std::string domain = msg.str("domain", "");
        std::string ov_txt;
        const DfJVal *ov = msg.get("overlay");
        if (ov && ov->type == DfJType::Object) {
            DfJWriter ojw; serialize_jval(ojw, *ov); ov_txt = ojw.buf;
        } else if (ov && ov->type == DfJType::String) {
            ov_txt = ov->sval;
        }
        if (!domain.empty() && domain != "none") app->vp_world.active = false;
        df_ui_viewport_sync_composer_overlay(app, domain, ov_txt, ov_txt);
        df_ui_post_json(app, "{\"kind\":\"viewportComposerUpdated\",\"ok\":true}");
        return;
    }

    if (cmd == "viewportSetScaleRefs") {
        const DfJVal *fv = msg.get("flags");
        const DfJVal &f = (fv && fv->type == DfJType::Object) ? *fv : msg;
        DfVpScaleFlags &sf = app->vp_world.scale_flags;
        if (f.get("slayer") || f.get("slayer_83u") || f.get("player_slayer_83u") || f.get("slayer83u")) {
            sf.slayer = f.boolean("slayer", f.boolean("slayer_83u",
                        f.boolean("player_slayer_83u", f.boolean("slayer83u", sf.slayer))));
        }
        if (f.get("jumpRings") || f.get("jump_rings") || f.get("jumpEnvelope")) {
            sf.jump_rings = f.boolean("jumpRings", f.boolean("jump_rings", f.boolean("jumpEnvelope", sf.jump_rings)));
        }
        if (f.get("monster48") || f.get("imp")) {
            sf.monster48 = f.boolean("monster48", f.boolean("imp", sf.monster48));
        }
        if (f.get("monster96") || f.get("mancubus")) {
            sf.monster96 = f.boolean("monster96", f.boolean("mancubus", sf.monster96));
        }
        if (f.get("monster128") || f.get("baron")) {
            sf.monster128 = f.boolean("monster128", f.boolean("baron", sf.monster128));
        }
        if (f.get("doorways") || f.get("doorway_512x256")) {
            sf.doorways = f.boolean("doorways", f.boolean("doorway_512x256", sf.doorways));
        }
        if (f.get("navmesh") || f.get("showNavmesh")) {
            sf.navmesh = f.boolean("navmesh", f.boolean("showNavmesh", sf.navmesh));
        }
        if (f.get("steepSlopes") || f.get("steepOverlay") || f.get("slopeOverlay")) {
            sf.steep_slopes = f.boolean("steepSlopes", f.boolean("steepOverlay", f.boolean("slopeOverlay", sf.steep_slopes)));
        }
        df_ui_post_json(app, "{\"kind\":\"viewportWorldUpdated\",\"ok\":true}");
        return;
    }

    if (cmd == "viewportWorldPick") {
        std::string op = msg.str("op", "hover");
        df_viewport_camera_t cam;
        int w = 640, h = 400;
        float sx = 0.0f, sy = 0.0f;
        parse_viewport_pointer(msg, cam, w, h, sx, sy);

        if (app->vp_world.brushes.empty() && app->vp_world.terrains.empty()) {
            df_ui_viewport_build_fallback_world(app, app->vp_world.template_id);
        }

        DfVpBrushPick pick = df_ui_viewport_pick_world_brush(app, cam, w, h, sx, sy);
        bool changed = (app->vp_world.hover_index != pick.index ||
                        app->vp_world.hover_is_volume != pick.is_volume ||
                        app->vp_world.hover_face != pick.face);
        app->vp_world.hover_index = pick.index;
        app->vp_world.hover_is_volume = pick.is_volume;
        app->vp_world.hover_face = pick.face;

        bool hit_face = (pick.index >= 0 && pick.face >= 0 && pick.face < 6);
        bool hit_item = (pick.index >= 0 && !pick.item_id.empty());
        if (op == "down") {
            if (hit_face) {
                hit_face = df_ui_viewport_begin_brush_drag(app, pick, app->vp_world.grid_snap, cam, w, h, sx, sy);
            } else {
                app->vp_world.brush_drag = DfVpBrushDrag();
            }
        } else if (op == "select" && hit_item) {
            if (app->vp_world.selected_id != pick.item_id) changed = true;
            app->vp_world.selected_id = pick.item_id;
        }

        DfJWriter jw;
        jw.raw("{\"kind\":\"viewportWorldPicked\",\"op\":"); jw.str(op);
        jw.raw(",\"reqSeq\":"); jw.i64(msg.integer("reqSeq", 0));
        jw.raw(",\"hitFace\":"); jw.boolean(hit_face);
        jw.raw(",\"hitItem\":"); jw.boolean(hit_item);
        jw.raw(",\"changed\":"); jw.boolean(changed);
        jw.raw(",\"itemId\":"); jw.str(pick.item_id);
        jw.raw(",\"selectedId\":"); jw.str(app->vp_world.selected_id);
        jw.raw(",\"face\":"); jw.str_c(df_ui_viewport_face_name(pick.face));
        jw.raw(",\"grid\":"); jw.f64(app->vp_world.grid_snap);
        jw.raw(",\"label\":"); jw.str(df_ui_viewport_world_selection_label(app));
        jw.ch('}');
        df_ui_post_json(app, jw.buf);
        return;
    }

    if (cmd == "viewportWorldDrag") {
        df_viewport_camera_t cam;
        int w = 640, h = 400;
        float sx = 0.0f, sy = 0.0f;
        parse_viewport_pointer(msg, cam, w, h, sx, sy);
        bool ok = df_ui_viewport_update_brush_drag(app, cam, w, h, sx, sy);

        DfJWriter jw;
        jw.raw("{\"kind\":\"viewportWorldDragged\",\"ok\":"); jw.boolean(ok);
        jw.raw(",\"itemId\":"); jw.str(app->vp_world.brush_drag.item_id);
        jw.raw(",\"face\":"); jw.str_c(df_ui_viewport_face_name(app->vp_world.brush_drag.face));
        jw.raw(",\"delta\":"); jw.f64(app->vp_world.brush_drag.snapped_delta);
        jw.raw(",\"grid\":"); jw.f64(app->vp_world.brush_drag.grid_snap);
        jw.raw(",\"moved\":"); jw.boolean(app->vp_world.brush_drag.moved);
        jw.raw(",\"label\":"); jw.str(df_ui_viewport_world_selection_label(app));
        jw.ch('}');
        df_ui_post_json(app, jw.buf);
        return;
    }

    if (cmd == "viewportWorldCancel") {
        df_ui_viewport_cancel_brush_drag(app);
        DfJWriter jw;
        jw.raw("{\"kind\":\"viewportWorldCancelled\",\"selectedId\":");
        jw.str(app->vp_world.selected_id);
        jw.raw(",\"label\":");
        jw.str(df_ui_viewport_world_selection_label(app));
        jw.ch('}');
        df_ui_post_json(app, jw.buf);
        return;
    }

    if (cmd == "viewportTerrainHover" || cmd == "viewportTerrainPick") {
        std::string op = msg.str("op", cmd == "viewportTerrainPick" ? "down" : "hover");
        df_viewport_camera_t cam;
        int w = 640, h = 400;
        float sx = 0.0f, sy = 0.0f;
        parse_viewport_pointer(msg, cam, w, h, sx, sy);

        if (app->vp_world.terrains.empty()) {
            df_ui_viewport_build_fallback_world(app, app->vp_world.template_id);
        }

        DfVpRay ray;
        DfVpTerrainHit thit;
        bool hit = df_ui_viewport_unproject(cam, w, h, sx, sy, ray) &&
                   df_ui_viewport_raycast_terrain(app, ray, thit);
        bool prev_valid = app->vp_world.sculpt_cursor.valid;
        app->vp_world.sculpt_cursor.valid = hit;
        if (hit) {
            for (int k = 0; k < 3; k++) {
                app->vp_world.sculpt_cursor.pos[k] = thit.pos[k];
                app->vp_world.sculpt_cursor.normal[k] = thit.normal[k];
            }
            if (op == "down") {
                app->vp_world.sculpt_cursor.start_xy[0] = thit.pos[0];
                app->vp_world.sculpt_cursor.start_xy[1] = thit.pos[1];
                app->vp_world.sculpt_cursor.has_start = true;
            }
        }
        if (op == "up") {
            app->vp_world.sculpt_cursor.has_start = false;
        }

        DfJWriter jw;
        jw.raw("{\"kind\":\"viewportTerrainHit\",\"op\":"); jw.str(op);
        jw.raw(",\"reqSeq\":"); jw.i64(msg.integer("reqSeq", 0));
        jw.raw(",\"hit\":"); jw.boolean(hit);
        jw.raw(",\"changed\":"); jw.boolean(hit || prev_valid);
        jw.raw(",\"terrainId\":"); jw.str(thit.terrain_id);
        jw.raw(",\"pos\":"); write_vec3(jw, thit.pos);
        jw.raw(",\"slopeDeg\":"); jw.f64(thit.slope_deg);
        jw.ch('}');
        df_ui_post_json(app, jw.buf);
        return;
    }

    if (cmd == "viewportWalkStep") {
        float ex = (float)msg.number("x", -160.0);
        float ey = (float)msg.number("y", -96.0);
        float ez = (float)msg.number("z", DF_DOOM_PLAYER_EYE_HEIGHT);
        float yaw = (float)msg.number("yaw", 35.0);
        float pitch = (float)msg.number("pitch", -4.0);
        float fwd = (float)msg.number("forward", 0.0);
        float right = (float)msg.number("right", 0.0);
        float tgt[3] = {0, 0, 0};
        df_ui_viewport_step_walk_camera(app, ex, ey, ez, yaw, pitch, fwd, right, tgt);

        float eye[3] = {ex, ey, ez};
        DfJWriter jw;
        jw.raw("{\"kind\":\"viewportWalkPose\",\"eye\":"); write_vec3(jw, eye);
        jw.raw(",\"target\":"); write_vec3(jw, tgt);
        jw.raw(",\"floorZ\":"); jw.f64(ez - DF_DOOM_PLAYER_EYE_HEIGHT);
        jw.raw(",\"eyeHeight\":"); jw.f64(DF_DOOM_PLAYER_EYE_HEIGHT);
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
