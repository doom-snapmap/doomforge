/* core_unit_assets.cpp -- Canonical modunit-backed Unit-Slice Asset Catalog &
 * Provenance Engine for Doomforge.
 *
 * Derives a mod's logical Assets directly from Snapmap+'s Format-2 unit-slice
 * architecture (`sh_mb_load_folder` / `sh_mb_build` + `sh_unit_bank_open` /
 * `sh_unit_bank_trace` / `sh_unit_of_many` / `sh_unit_reasons`):
 *   1. Room Modules (`SH_UNIT_MODULE`: `map-modules/*`)
 *   2. Toybox Cards & Format-2 SDK Tiles (`SH_UNIT_TOYBOX` / `sh_mb_generated_tile`)
 *      with automatic helper-entityDef folding (gore fragments, projectiles,
 *      co-op pickup chains stay inside their owning Toybox unit closure)
 *   3. Player Catalog Units (`SH_UNIT_ASSET`: `player_huds`, `crosshairs`,
 *      `fonts`, `player_skins` mapped back to `player/<cat>/<id>.decl`)
 *   4. Unclaimed Standalone `entityDef`s (`SH_UNIT_ENTITY`: WIP entities with
 *      `toybox no` or script-spawned standalone actors)
 *   5. Authoring-only `.studio/` drafts (`.world.json`, `.map`, `.hud.json`,
 *      `.enemy.json`, `.weapon.json`, `.fx.json`) attached to their cooked unit
 *      or surfaced as `[Draft]` units before first cook
 *   6. Shared Mod Support / Whole-Map Rules (`SH_UNIT_SUPPORT` / `SH_UNIT_MAP`)
 *   7. Unreferenced / Orphan payload files (`roots == 0`)
 *
 * Strictly read-only on disk. Pure 7-bit ASCII.
 */
#ifndef WIN32_LEAN_AND_MEAN
#define WIN32_LEAN_AND_MEAN
#endif
#ifndef NOMINMAX
#define NOMINMAX
#endif
#include <windows.h>

#include <algorithm>
#include <cctype>
#include <cmath>
#include <cstdint>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <map>
#include <set>
#include <string>
#include <unordered_map>
#include <vector>

extern "C" {
#include "core_internal.h"
#include "modbundle.h"
#include "modprog.h"
#include "modsalt.h"
#include "modstock.h"
#include "modunit.h"
#include "mp_json.h"
#include "player_hud_def.h"
#include "player_skin_def.h"
#include "decl_tree.h"
}

namespace {

static std::string to_lower_ascii(const std::string &s)
{
    std::string out = s;
    for (char &c : out) {
        if (c >= 'A' && c <= 'Z') c = static_cast<char>(c - 'A' + 'a');
    }
    return out;
}

static std::string norm_rel_slash(const std::string &p)
{
    std::string out;
    out.reserve(p.size());
    for (char c : p) {
        out.push_back(c == '\\' ? '/' : c);
    }
    while (!out.empty() && out.front() == '/') out.erase(out.begin());
    return out;
}

static std::string join_win_path(const std::string &base, const std::string &rel)
{
    std::string r = rel;
    for (char &c : r) {
        if (c == '/') c = '\\';
    }
    if (base.empty()) return r;
    if (base.back() == '\\' || base.back() == '/') return base + r;
    return base + "\\" + r;
}

static bool disk_file_exists(const std::string &abs_path, uint64_t *out_size = nullptr)
{
    WIN32_FILE_ATTRIBUTE_DATA fad{};
    if (!GetFileAttributesExA(abs_path.c_str(), GetFileExInfoStandard, &fad)) return false;
    if (fad.dwFileAttributes & FILE_ATTRIBUTE_DIRECTORY) return false;
    if (out_size) {
        *out_size = (static_cast<uint64_t>(fad.nFileSizeHigh) << 32) | static_cast<uint64_t>(fad.nFileSizeLow);
    }
    return true;
}

static bool read_disk_text(const std::string &abs_path, std::string &out_txt, size_t max_bytes = 2u * 1024u * 1024u)
{
    out_txt.clear();
    HANDLE h = CreateFileA(abs_path.c_str(), GENERIC_READ,
                           FILE_SHARE_READ | FILE_SHARE_WRITE | FILE_SHARE_DELETE,
                           nullptr, OPEN_EXISTING, FILE_ATTRIBUTE_NORMAL, nullptr);
    if (h == INVALID_HANDLE_VALUE) return false;
    LARGE_INTEGER sz{};
    if (!GetFileSizeEx(h, &sz) || sz.QuadPart < 0 || static_cast<uint64_t>(sz.QuadPart) > max_bytes) {
        CloseHandle(h);
        return false;
    }
    size_t n = static_cast<size_t>(sz.QuadPart);
    out_txt.resize(n);
    DWORD got = 0;
    bool ok = (n == 0) || (ReadFile(h, &out_txt[0], static_cast<DWORD>(n), &got, nullptr) && got == static_cast<DWORD>(n));
    CloseHandle(h);
    if (!ok) {
        out_txt.clear();
        return false;
    }
    if (out_txt.size() >= 3 &&
        static_cast<unsigned char>(out_txt[0]) == 0xEFu &&
        static_cast<unsigned char>(out_txt[1]) == 0xBBu &&
        static_cast<unsigned char>(out_txt[2]) == 0xBFu) {
        out_txt.erase(0, 3);
    }
    return true;
}

static bool ends_with_ci(const std::string &s, const char *suf)
{
    size_t n = std::strlen(suf);
    if (s.size() < n) return false;
    return _strnicmp(s.c_str() + (s.size() - n), suf, n) == 0;
}

static bool starts_with_ci(const std::string &s, const char *pre)
{
    size_t n = std::strlen(pre);
    if (s.size() < n) return false;
    return _strnicmp(s.c_str(), pre, n) == 0;
}

static std::string strip_extension(const std::string &rel)
{
    size_t slash = rel.find_last_of('/');
    size_t dot = rel.find_last_of('.');
    if (dot != std::string::npos && (slash == std::string::npos || dot > slash)) {
        return rel.substr(0, dot);
    }
    return rel;
}

static std::string leaf_stem(const std::string &rel)
{
    std::string no_ext = strip_extension(norm_rel_slash(rel));
    size_t slash = no_ext.find_last_of('/');
    return slash == std::string::npos ? no_ext : no_ext.substr(slash + 1);
}

static std::string humanize_slug(const std::string &slug)
{
    std::string s = slug;
    if (ends_with_ci(s, "_enc") && s.size() > 4) s.resize(s.size() - 4);
    std::string out;
    out.reserve(s.size());
    bool cap_next = true;
    for (char c : s) {
        if (c == '_' || c == '-') {
            if (!out.empty() && out.back() != ' ') out.push_back(' ');
            cap_next = true;
        } else {
            if (cap_next && c >= 'a' && c <= 'z') out.push_back(static_cast<char>(c - 'a' + 'A'));
            else out.push_back(c);
            cap_next = false;
        }
    }
    return out.empty() ? slug : out;
}

/* Minimal safe JSON builder (pure 7-bit ASCII escaping for > 0x7F bytes). */
struct JOut {
    std::string b;
    void raw(const char *s) { if (s) b += s; }
    void ch(char c) { b.push_back(c); }
    void boolean(bool v) { b += (v ? "true" : "false"); }
    void u64(uint64_t v) { char buf[32]; std::snprintf(buf, sizeof(buf), "%llu", (unsigned long long)v); b += buf; }
    void i64(int64_t v) { char buf[32]; std::snprintf(buf, sizeof(buf), "%lld", (long long)v); b += buf; }
    void f64(double v) {
        if (!std::isfinite(v)) v = 0.0;
        char buf[48];
        std::snprintf(buf, sizeof(buf), "%.2f", v);
        b += buf;
    }
    void str(const std::string &s) {
        b.push_back('"');
        for (size_t i = 0; i < s.size(); ) {
            unsigned char c = static_cast<unsigned char>(s[i]);
            if (c == '"') { b += "\\\""; i++; }
            else if (c == '\\') { b += "\\\\"; i++; }
            else if (c == '\b') { b += "\\b"; i++; }
            else if (c == '\f') { b += "\\f"; i++; }
            else if (c == '\n') { b += "\\n"; i++; }
            else if (c == '\r') { b += "\\r"; i++; }
            else if (c == '\t') { b += "\\t"; i++; }
            else if (c < 0x20u) {
                char u[8];
                std::snprintf(u, sizeof(u), "\\u%04x", (unsigned)c);
                b += u;
                i++;
            } else if (c >= 0x80u) {
                /* Decode UTF-8 sequence or emit safe \uXXXX so output stays pure 7-bit ASCII */
                uint32_t cp = 0xFFFDu;
                size_t adv = 1;
                if ((c & 0xE0u) == 0xC0u && i + 1 < s.size()) {
                    cp = ((uint32_t)(c & 0x1Fu) << 6) | (uint32_t)(static_cast<unsigned char>(s[i + 1]) & 0x3Fu);
                    adv = 2;
                } else if ((c & 0xF0u) == 0xE0u && i + 2 < s.size()) {
                    cp = ((uint32_t)(c & 0x0Fu) << 12) |
                         ((uint32_t)(static_cast<unsigned char>(s[i + 1]) & 0x3Fu) << 6) |
                         (uint32_t)(static_cast<unsigned char>(s[i + 2]) & 0x3Fu);
                    adv = 3;
                } else if ((c & 0xF8u) == 0xF0u && i + 3 < s.size()) {
                    cp = '?';
                    adv = 4;
                }
                char u[8];
                std::snprintf(u, sizeof(u), "\\u%04x", (unsigned)(cp <= 0xFFFFu ? cp : '?'));
                b += u;
                i += adv;
            } else {
                b.push_back(static_cast<char>(c));
                i++;
            }
        }
        b.push_back('"');
    }
    void key(const char *k) { str(k ? k : ""); b.push_back(':'); }
};

static int ua_stock_resolver_cb(void *ctx, const char *request)
{
    const df_core_ctx_t *core = static_cast<const df_core_ctx_t *>(ctx);
    if (sh_modprog_owns(request)) return 1;
    if (!core || !core->has_doom_install) return 1;
    return sh_modstock_exists(request);
}

static int ua_unit_game_cb(void *context, const char *request,
                           char sha256[SH_MB_HASH_HEX + 1], char *source, size_t cap)
{
    const df_core_ctx_t *core = static_cast<const df_core_ctx_t *>(context);
    unsigned long long sz = 0;
    if (sh_modprog_owns(request)) {
        unsigned char *bytes = nullptr;
        size_t len = 0;
        if (sh_modprog_read(request, &bytes, &len) != SH_MB_STOCK_OK || !bytes) return -1;
        df_core_sha256_hex(bytes, len, sha256);
        HeapFree(GetProcessHeap(), 0, bytes);
        strncpy_s(source, cap, SH_MODPROG_CONTAINER, _TRUNCATE);
        return 1;
    }
    if (!core || !core->has_doom_install) {
        /* Offline synthetic hash when DOOM 2016 install is absent so unit manifests still compute deterministically */
        df_core_sha256_hex(request, std::strlen(request), sha256);
        strncpy_s(source, cap, "gameresources", _TRUNCATE);
        return 1;
    }
    int got = sh_modstock_exists(request);
    if (got != 1) return got;
    if (sh_modstock_identify(request, sha256, &sz) != SH_MB_STOCK_OK) return -1;
    if (sh_modstock_container(request, sha256, source, cap) != SH_MB_STOCK_OK) {
        strncpy_s(source, cap, "loose", _TRUNCATE);
    }
    return 1;
}

static bool is_editable_text_path(const std::string &rel)
{
    return ends_with_ci(rel, ".decl") || ends_with_ci(rel, ".lua") || ends_with_ci(rel, ".json") ||
           ends_with_ci(rel, ".map") || ends_with_ci(rel, ".fga") || ends_with_ci(rel, ".lang") ||
           ends_with_ci(rel, ".txt") || ends_with_ci(rel, ".cfg") || ends_with_ci(rel, ".md6");
}

static const char *classify_member_role(const std::string &rel, bool is_primary)
{
    if (is_primary) return "primary";
    std::string p = to_lower_ascii(rel);
    if (starts_with_ci(p, ".studio/")) return "studio";
    if (ends_with_ci(p, ".lua")) return "script";
    if (ends_with_ci(p, ".bmd6anim") || starts_with_ci(p, "animations/") || p.find("/animweb/") != std::string::npos) return "anim";
    if (ends_with_ci(p, ".bmd6model") || ends_with_ci(p, ".bmd6skl") || ends_with_ci(p, ".bmodel") ||
        ends_with_ci(p, ".md6") || ends_with_ci(p, ".obj") || ends_with_ci(p, ".glb") || starts_with_ci(p, "meshes/")) return "model";
    if (starts_with_ci(p, "map-modules/") || ends_with_ci(p, ".bcm") || ends_with_ci(p, ".sbsp") ||
        ends_with_ci(p, ".ambientsh") || p.find(".baas_") != std::string::npos || ends_with_ci(p, ".map")) return "world";
    if (starts_with_ci(p, "materials/") || p.find("/material/") != std::string::npos) return "material";
    if (ends_with_ci(p, ".bimage") || ends_with_ci(p, ".mega2") || ends_with_ci(p, ".vmtr") ||
        ends_with_ci(p, ".pages") || starts_with_ci(p, "images/") || starts_with_ci(p, "virtual-textures/") ||
        starts_with_ci(p, "atlases/")) return "texture";
    if (starts_with_ci(p, "effects/") || starts_with_ci(p, "particles/") || ends_with_ci(p, ".fga")) return "fx";
    if (starts_with_ci(p, "sounds/") || starts_with_ci(p, "audio/") || ends_with_ci(p, ".bnk") ||
        ends_with_ci(p, ".wem") || ends_with_ci(p, ".wav")) return "audio";
    if (ends_with_ci(p, ".decl")) return "decl";
    return "other";
}

static int role_sort_rank(const std::string &role)
{
    if (role == "primary") return 0;
    if (role == "studio") return 1;
    if (role == "script") return 2;
    if (role == "decl") return 3;
    if (role == "world") return 4;
    if (role == "model") return 5;
    if (role == "anim") return 6;
    if (role == "material") return 7;
    if (role == "fx") return 8;
    if (role == "audio") return 9;
    if (role == "texture") return 10;
    return 11;
}

struct ToyboxEntryInfo {
    std::string tile_key;
    std::string entity_path;
    std::string template_path;
    std::string title_key;
    std::string desc_key;
    std::string icon_path;
};

static void load_strings_and_toybox(const std::string &mod_dir,
                                    const char *bundle_extra,
                                    std::unordered_map<std::string, std::string> &out_strings,
                                    std::unordered_map<std::string, ToyboxEntryInfo> &out_toybox_by_key)
{
    auto ingest_strings_mpj = [&](const mpj *obj) {
        if (!obj || obj->type != MPJ_OBJ) return;
        for (int i = 0; i < obj->n; ++i) {
            const char *k = obj->keys[i];
            const mpj *v = obj->items[i];
            if (k && v && v->type == MPJ_STR && v->text) {
                out_strings[to_lower_ascii(k)] = v->text;
            }
        }
    };

    if (bundle_extra && bundle_extra[0]) {
        mpj *ex = mpj_parse(bundle_extra, std::strlen(bundle_extra));
        if (ex) {
            ingest_strings_mpj(mpj_get(ex, "strings"));
            mpj_free(ex);
        }
    }

    const char *str_files[2] = { "editor/strings.json", "editor/strings/en.json" };
    for (const char *sf : str_files) {
        std::string txt;
        if (read_disk_text(join_win_path(mod_dir, sf), txt) && !txt.empty()) {
            mpj *doc = mpj_parse(txt.c_str(), txt.size());
            if (doc) {
                ingest_strings_mpj(doc);
                mpj_free(doc);
            }
        }
    }

    std::string tb_txt;
    if (read_disk_text(join_win_path(mod_dir, "editor/toybox.json"), tb_txt) && !tb_txt.empty()) {
        mpj *doc = mpj_parse(tb_txt.c_str(), tb_txt.size());
        if (doc && doc->type == MPJ_OBJ) {
            const mpj *tiles = mpj_get(doc, "tiles");
            if (tiles && tiles->type == MPJ_OBJ) {
                for (int i = 0; i < tiles->n; ++i) {
                    const char *tk = tiles->keys[i];
                    const mpj *tv = tiles->items[i];
                    if (!tk || !tv || tv->type != MPJ_OBJ) continue;
                    ToyboxEntryInfo info;
                    info.tile_key = norm_rel_slash(tk);
                    auto rd_s = [&](const char *fk) -> std::string {
                        const mpj *fv = mpj_get(tv, fk);
                        return (fv && fv->type == MPJ_STR && fv->text) ? std::string(fv->text) : std::string();
                    };
                    info.entity_path = norm_rel_slash(rd_s("entity"));
                    info.template_path = norm_rel_slash(rd_s("template"));
                    info.title_key = rd_s("title");
                    info.desc_key = rd_s("description");
                    info.icon_path = norm_rel_slash(rd_s("icon"));
                    out_toybox_by_key[to_lower_ascii(info.tile_key)] = std::move(info);
                }
            }
        }
        mpj_free(doc);
    }
}

static std::string resolve_localized_string(const std::unordered_map<std::string, std::string> &strings,
                                            const std::string &salt,
                                            const std::string &raw)
{
    if (raw.empty()) return std::string();
    std::string k = to_lower_ascii(raw);
    auto it0 = strings.find(k);
    if (it0 != strings.end() && !it0->second.empty()) return it0->second;

    if (starts_with_ci(k, "#str_")) {
        std::string tail = k.substr(5);
        auto it1 = strings.find(tail);
        if (it1 != strings.end() && !it1->second.empty()) return it1->second;
        std::string salt_pre = to_lower_ascii(salt) + "_";
        if (!salt.empty() && starts_with_ci(tail, salt_pre.c_str())) {
            auto it2 = strings.find(tail.substr(salt_pre.size()));
            if (it2 != strings.end() && !it2->second.empty()) return it2->second;
        }
    }
    if (!starts_with_ci(raw, "#str_")) return raw;
    return std::string();
}

/* Extract top-level Format-2 SDK `type` and `name`/`label` or raw decl `inherit` / `displayNameTag` */
struct DeclQuickMeta {
    std::string sdk_type;
    std::string title;
    std::string inherit_val;
    bool has_placeable_false = false;
};

static DeclQuickMeta inspect_decl_quick_meta(const std::string &mod_dir,
                                             const std::string &rel_path,
                                             const std::unordered_map<std::string, std::string> &strings,
                                             const std::string &salt)
{
    DeclQuickMeta m;
    std::string txt;
    if (!read_disk_text(join_win_path(mod_dir, rel_path), txt) || txt.empty()) return m;

    /* Scan top-level (brace depth == 1) Format-2 `type`, `name`, `label`, `title` key-value pairs */
    {
        int depth = 0;
        size_t i = 0, n = txt.size();
        auto skip_ws_and_comments = [&]() {
            while (i < n) {
                unsigned char c = static_cast<unsigned char>(txt[i]);
                if (c <= 0x20u) { ++i; continue; }
                if (c == '/' && i + 1 < n && txt[i + 1] == '/') {
                    i += 2;
                    while (i < n && txt[i] != '\n') ++i;
                    continue;
                }
                if (c == '/' && i + 1 < n && txt[i + 1] == '*') {
                    i += 2;
                    while (i + 1 < n && !(txt[i] == '*' && txt[i + 1] == '/')) ++i;
                    if (i + 1 < n) i += 2;
                    continue;
                }
                break;
            }
        };
        auto read_tok = [&]() -> std::string {
            skip_ws_and_comments();
            if (i >= n) return std::string();
            char c = txt[i];
            if (c == '{' || c == '}' || c == '=' || c == ';') { ++i; return std::string(1, c); }
            if (c == '"') {
                ++i;
                std::string out;
                while (i < n && txt[i] != '"') {
                    if (txt[i] == '\\' && i + 1 < n) ++i;
                    out.push_back(txt[i++]);
                }
                if (i < n && txt[i] == '"') ++i;
                return out;
            }
            size_t s0 = i;
            while (i < n) {
                unsigned char uc = static_cast<unsigned char>(txt[i]);
                if (uc <= 0x20u || uc == '{' || uc == '}' || uc == '=' || uc == ';') break;
                ++i;
            }
            return txt.substr(s0, i - s0);
        };

        std::string nm;
        while (i < n) {
            std::string k = read_tok();
            if (k.empty()) break;
            if (k == "{") { ++depth; continue; }
            if (k == "}") { if (depth > 0) --depth; continue; }
            if (k == ";" || k == "=") continue;
            if (depth != 1) continue;
            skip_ws_and_comments();
            if (i < n && txt[i] == '=') ++i;
            skip_ws_and_comments();
            if (i < n && txt[i] == '{') { ++i; ++depth; continue; }
            std::string v = read_tok();
            std::string lk = to_lower_ascii(k);
            if (lk == "type" && m.sdk_type.empty()) {
                m.sdk_type = to_lower_ascii(v);
            } else if ((lk == "name" || lk == "label" || lk == "title") && nm.empty() && !v.empty()) {
                nm = v;
            }
        }
        if (!nm.empty()) {
            std::string loc = resolve_localized_string(strings, salt, nm);
            m.title = loc.empty() ? nm : loc;
        }
    }

    sh_dt *tree = sh_dt_parse(txt.c_str(), txt.size(), nullptr, 0);
    if (tree) {
        sh_dt_node *root = sh_dt_root(tree);
        auto rd_node = [](sh_dt_node *parent, const char *field) -> std::string {
            sh_dt_node *n = parent ? sh_dt_child(parent, field) : nullptr;
            if (!n || !n->val || !n->val_n) return std::string();
            if (n->val[0] == '"' && n->val_n >= 2) return std::string(n->val + 1, n->val_n - 2);
            return std::string(n->val, n->val_n);
        };
        m.inherit_val = rd_node(root, "inherit");
        sh_dt_node *ev = sh_dt_child(root, "editorVars");
        if (rd_node(ev, "placeable") == "false") m.has_placeable_false = true;
        sh_dt_node *edit = sh_dt_child(root, "edit");
        if (m.title.empty()) {
            std::string dtag = rd_node(edit, "displayNameTag");
            if (dtag.empty()) dtag = rd_node(edit, "npcName");
            if (!dtag.empty()) m.title = resolve_localized_string(strings, salt, dtag);
        }
        sh_dt_free(tree);
    }
    return m;
}

static void classify_unit_domain_and_group(int sh_kind,
                                           const std::string &root_name,
                                           const std::string &primary_file,
                                           const DeclQuickMeta &meta,
                                           std::string &out_domain,
                                           std::string &out_group)
{
    std::string r = to_lower_ascii(root_name);
    std::string p = to_lower_ascii(primary_file);
    std::string st = meta.sdk_type;
    std::string inh = to_lower_ascii(meta.inherit_val);

    if (sh_kind == SH_UNIT_SUPPORT || sh_kind == SH_UNIT_MAP) {
        out_domain = "scene";
        out_group = "shared";
        return;
    }
    if (sh_kind == SH_UNIT_MODULE || starts_with_ci(r, "map-modules/") || ends_with_ci(p, ".map") || ends_with_ci(p, ".world.json")) {
        out_domain = "world";
        out_group = "worlds";
        return;
    }
    if (starts_with_ci(r, "asset/player_huds/") || starts_with_ci(r, "asset/crosshairs/") ||
        starts_with_ci(r, "asset/fonts/") || st == "hud" || st == "crosshair" || st == "gui_terminal" ||
        ends_with_ci(p, ".hud.json")) {
        out_domain = "hud";
        out_group = (st == "gui_terminal") ? "props" : "huds";
        return;
    }
    if (starts_with_ci(r, "asset/player_skins/") || st == "player_skin") {
        out_domain = "weapons";
        out_group = "huds";
        return;
    }
    if (st == "playable_demon" || p.find("/playable/") != std::string::npos || r.find("playable") != std::string::npos) {
        out_domain = "md6";
        out_group = "playable";
        return;
    }
    if (st == "weapon" || st == "equipment" || st == "powerup" || st == "status_effect" ||
        st == "perk" || st == "loot_pool" || starts_with_ci(p, "weapons/") ||
        r.find("/weapons/") != std::string::npos || p.find("/weapons/") != std::string::npos ||
        inh.find("weapon") != std::string::npos || ends_with_ci(p, ".weapon.json")) {
        out_domain = "weapons";
        out_group = "weapons";
        return;
    }
    if (st == "enemy" || st == "wound" || r.find("/demons/") != std::string::npos ||
        p.find("entities/ai/") != std::string::npos || inh.find("ai/") != std::string::npos ||
        inh.find("demons/") != std::string::npos || r.find("_enc") != std::string::npos ||
        r.find("/encounter") != std::string::npos || ends_with_ci(p, ".enemy.json")) {
        out_domain = "md6";
        out_group = "demons";
        return;
    }
    if (st == "sound" || st == "speech" || st == "music_pack" || st == "dialogue" ||
        st == "subtitle_pack" || st == "codex_entry" || starts_with_ci(p, "sounds/")) {
        out_domain = "audio";
        out_group = "props";
        return;
    }
    if (st == "layered" || st == "recolourable" || st == "sky" || st == "ribbon" ||
        st == "distortion" || st == "softsurface" || st == "environment" || st == "atmosphere_theme" ||
        st == "effect" || st == "fx_emitter" || st == "particle" || starts_with_ci(p, "materials/") ||
        starts_with_ci(p, "effects/") || starts_with_ci(p, "environments/") || ends_with_ci(p, ".fx.json")) {
        out_domain = "material";
        out_group = "props";
        return;
    }
    if (st == "logic_node" || st == "vehicle" || st == "turret" || st == "squadmate" ||
        st == "wave_director" || st == "prefab_kit" || st == "episode") {
        out_domain = "gameplay";
        out_group = "props";
        return;
    }
    out_domain = "md6";
    out_group = "props";
}

struct UnitMemberRec {
    std::string path;
    std::string role;
    bool editable = false;
    bool on_disk = true;
    uint64_t bytes = 0;
    uint32_t shared_units = 1;
    std::string via;
};

struct UnitAssetRec {
    std::string id;
    std::string root;
    std::string kind_str;
    int sh_kind = 0;
    std::string domain;
    std::string group;
    std::string title;
    std::string hash;
    std::string primary_file;
    std::string model_file;
    std::vector<std::string> script_files;
    std::vector<UnitMemberRec> members;
    size_t file_count = 0;
    size_t compiled_count = 0;
    size_t pointer_count = 0;
    uint64_t byte_size = 0;
};

struct StudioDraftRec {
    std::string rel_path;
    std::string stem;
    std::string domain;
    std::string group;
    uint64_t bytes = 0;
};

static void walk_studio_drafts(const std::string &mod_dir,
                               const std::string &sub_rel,
                               std::vector<StudioDraftRec> &out)
{
    std::string dir = join_win_path(mod_dir, sub_rel);
    std::string pat = dir + "\\*";
    WIN32_FIND_DATAA fd{};
    HANDLE h = FindFirstFileA(pat.c_str(), &fd);
    if (h == INVALID_HANDLE_VALUE) return;
    do {
        if (std::strcmp(fd.cFileName, ".") == 0 || std::strcmp(fd.cFileName, "..") == 0) continue;
        std::string child_rel = sub_rel + "/" + fd.cFileName;
        if (fd.dwFileAttributes & FILE_ATTRIBUTE_DIRECTORY) {
            walk_studio_drafts(mod_dir, child_rel, out);
        } else {
            uint64_t sz = (static_cast<uint64_t>(fd.nFileSizeHigh) << 32) | static_cast<uint64_t>(fd.nFileSizeLow);
            std::string lp = to_lower_ascii(child_rel);
            StudioDraftRec rec;
            rec.rel_path = child_rel;
            rec.bytes = sz;
            if (ends_with_ci(lp, ".world.json")) {
                rec.stem = leaf_stem(lp.substr(0, lp.size() - 11));
                rec.domain = "world"; rec.group = "worlds";
                out.push_back(std::move(rec));
            } else if (ends_with_ci(lp, ".map")) {
                rec.stem = leaf_stem(lp);
                rec.domain = "world"; rec.group = "worlds";
                out.push_back(std::move(rec));
            } else if (ends_with_ci(lp, ".hud.json")) {
                rec.stem = leaf_stem(lp.substr(0, lp.size() - 9));
                rec.domain = "hud"; rec.group = "huds";
                out.push_back(std::move(rec));
            } else if (ends_with_ci(lp, ".enemy.json")) {
                rec.stem = leaf_stem(lp.substr(0, lp.size() - 11));
                rec.domain = "md6"; rec.group = "demons";
                out.push_back(std::move(rec));
            } else if (ends_with_ci(lp, ".weapon.json")) {
                rec.stem = leaf_stem(lp.substr(0, lp.size() - 12));
                rec.domain = "weapons"; rec.group = "weapons";
                out.push_back(std::move(rec));
            } else if (ends_with_ci(lp, ".fx.json")) {
                rec.stem = leaf_stem(lp.substr(0, lp.size() - 8));
                rec.domain = "material"; rec.group = "props";
                out.push_back(std::move(rec));
            } else if (starts_with_ci(lp, ".studio/sources/models/") &&
                       (ends_with_ci(lp, ".obj") || ends_with_ci(lp, ".glb") || ends_with_ci(lp, ".gltf") || ends_with_ci(lp, ".fbx"))) {
                rec.stem = leaf_stem(lp);
                rec.domain = "md6"; rec.group = "props";
                out.push_back(std::move(rec));
            }
        }
    } while (FindNextFileA(h, &fd));
    FindClose(h);
}

static void walk_fallback_mod_files(const std::string &mod_dir,
                                    const std::string &rel_prefix,
                                    std::vector<std::pair<std::string, uint64_t>> &out)
{
    std::string dir = rel_prefix.empty() ? mod_dir : join_win_path(mod_dir, rel_prefix);
    std::string pat = dir + "\\*";
    WIN32_FIND_DATAA fd{};
    HANDLE h = FindFirstFileA(pat.c_str(), &fd);
    if (h == INVALID_HANDLE_VALUE) return;
    do {
        if (std::strcmp(fd.cFileName, ".") == 0 || std::strcmp(fd.cFileName, "..") == 0) continue;
        if (rel_prefix.empty() && fd.cFileName[0] == '.') continue;
        std::string child_rel = rel_prefix.empty() ? std::string(fd.cFileName) : (rel_prefix + "/" + fd.cFileName);
        if (fd.dwFileAttributes & FILE_ATTRIBUTE_DIRECTORY) {
            walk_fallback_mod_files(mod_dir, child_rel, out);
        } else {
            uint64_t sz = (static_cast<uint64_t>(fd.nFileSizeHigh) << 32) | static_cast<uint64_t>(fd.nFileSizeLow);
            out.push_back({ child_rel, sz });
        }
    } while (FindNextFileA(h, &fd));
    FindClose(h);
}

static const char *unit_kind_name(int sh_kind)
{
    switch (sh_kind) {
    case SH_UNIT_TOYBOX:  return "toybox";
    case SH_UNIT_MODULE:  return "module";
    case SH_UNIT_ENTITY:  return "entity";
    case SH_UNIT_ASSET:   return "asset";
    case SH_UNIT_SUPPORT: return "support";
    case SH_UNIT_MAP:     return "map";
    default:              return "draft";
    }
}

static std::string author_name_of_file(const sh_mb_file *f)
{
    if (!f || !f->path) return std::string();
    return strip_extension(norm_rel_slash(f->path));
}

} /* namespace */

extern "C" char *df_core_inspect_unit_assets_json(df_core_ctx_t *ctx_opt,
                                                  const char *mod_dir,
                                                  int compute_hashes,
                                                  df_diag_list_t *diags)
{
    LARGE_INTEGER qpf{}, t0{}, t1{};
    QueryPerformanceFrequency(&qpf);
    QueryPerformanceCounter(&t0);

    if (!mod_dir || !mod_dir[0]) {
        df_diag_add(diags, 0, DF_SEV_ERROR, "DF_UNIT_ASSETS_BAD_ARGS", "", 0,
                    "df_core_inspect_unit_assets_json requires a non-empty mod_dir.");
        return _strdup("{\"ok\":false,\"error\":\"Missing mod_dir\",\"units\":[],\"unreferencedFiles\":[]}");
    }

    std::string mod_root(mod_dir);
    sh_mb_bundle b{};
    sh_mb_resolver resolver{};
    resolver.stock = ua_stock_resolver_cb;
    resolver.stock_context = ctx_opt;

    bool bundle_ok = false;
    bool used_cached_manifest = false;
    std::string build_error;

    /* Fast path: if .build/manifest.json is already current (`b.tree == sh_mb_tree_hash`),
     * load the pre-built bundle in ~2 ms without re-hashing thousands of binary assets. */
    if (sh_mb_load_folder(mod_dir, &b) && !b.errors && b.rules == SH_MB_RULES && b.tree[0] != '\0') {
        char cur_tree[SH_MB_HASH_HEX + 1] = {0};
        if (sh_mb_tree_hash(mod_dir, cur_tree) && std::strcmp(cur_tree, b.tree) == 0) {
            bundle_ok = true;
            used_cached_manifest = true;
        }
    }
    if (!bundle_ok) {
        sh_mb_free(&b);
        std::memset(&b, 0, sizeof(b));
        if (sh_mb_build(mod_dir, nullptr, &resolver, &b) && !b.errors) {
            bundle_ok = true;
        } else {
            const char *first = sh_mb_first_cause(&b);
            if (first && (std::strstr(first, "has not been scanned yet") || std::strstr(first, "salt"))) {
                sh_mb_free(&b);
                std::memset(&b, 0, sizeof(b));
                if (sh_mb_build(mod_dir, "dftmp001", &resolver, &b) && !b.errors) {
                    bundle_ok = true;
                }
            }
            if (!bundle_ok) {
                build_error = sh_mb_first_cause(&b);
            }
        }
    }

    std::unordered_map<std::string, std::string> strings;
    std::unordered_map<std::string, ToyboxEntryInfo> toybox_by_key;
    load_strings_and_toybox(mod_root, bundle_ok ? b.extra : nullptr, strings, toybox_by_key);
    std::string salt = (bundle_ok && b.id[0]) ? std::string(b.id) : std::string();

    std::vector<StudioDraftRec> studio_drafts;
    walk_studio_drafts(mod_root, ".studio", studio_drafts);
    std::vector<bool> studio_draft_attached(studio_drafts.size(), false);

    std::vector<UnitAssetRec> units;
    std::vector<std::string> unreferenced_files;

    struct FileProv {
        std::string root;
        std::string root_title;
        uint32_t roots_count = 0;
        std::string via;
    };
    std::map<std::string, FileProv> file_reasons;

    if (bundle_ok && sh_salt_valid(b.id, std::strlen(b.id))) {
        std::vector<bool> on_disk_vec(b.file_count, false);
        for (size_t i = 0; i < b.file_count; ++i) {
            const sh_mb_file *f = &b.files[i];
            if (!f->stock && !f->absent && f->path && f->path[0]) {
                on_disk_vec[i] = disk_file_exists(join_win_path(mod_root, f->path));
            }
        }

        sh_unit_bank_reader *reader = sh_unit_bank_open(&b, mod_dir);
        if (reader) {
            struct CandidateRoot {
                std::string trace_name;
                int expected_kind = 0;
                int bundle_file_idx = -1;
                std::string explicit_disk_source;
                std::string explicit_title;
            };
            std::vector<CandidateRoot> cands;

            /* Pass 1: Room Modules (`SH_UNIT_MODULE`) */
            for (size_t i = 0; i < b.file_count; ++i) {
                const sh_mb_file *f = &b.files[i];
                if (!f->is_module || f->stock || f->absent || f->shadowed) continue;
                CandidateRoot c;
                c.trace_name = author_name_of_file(f);
                c.expected_kind = SH_UNIT_MODULE;
                c.bundle_file_idx = static_cast<int>(i);
                cands.push_back(std::move(c));
            }

            /* Pass 2: Toybox Cards & Format-2 Generated Tiles (`SH_UNIT_TOYBOX` / `sh_mb_generated_tile`) */
            for (size_t i = 0; i < b.file_count; ++i) {
                const sh_mb_file *f = &b.files[i];
                if (f->stock || f->absent || f->shadowed || f->cls == SH_MB_CLASS_EDITOR) continue;
                bool is_snap_ed = (f->ptype && _stricmp(f->ptype, "snapEditorEntityDef") == 0);
                bool is_gen_tile = (sh_mb_generated_tile(f) != 0);
                if (!is_snap_ed && !is_gen_tile) continue;
                CandidateRoot c;
                c.trace_name = author_name_of_file(f);
                c.expected_kind = is_snap_ed ? SH_UNIT_TOYBOX : SH_UNIT_ENTITY;
                c.bundle_file_idx = static_cast<int>(i);
                cands.push_back(std::move(c));
            }

            /* Pass 3: Player Catalog Units (`player_huds`, `crosshairs`, `fonts`, `player_skins`) */
            mpj *h_extra = hud_extra(b.extra);
            static const char *const hud_disk_dirs[HUD_KINDS] = { "player/huds/", "player/crosshairs/", "player/fonts/" };
            for (int hk = 0; h_extra && hk < HUD_KINDS; ++hk) {
                const mpj *list = mpj_get(h_extra, hud_catalogs[hk]);
                for (int k = 0; list && list->type == MPJ_ARR && k < list->n; ++k) {
                    const char *id = hud_string(list->items[k], "id");
                    const char *nm = hud_string(list->items[k], "name");
                    if (!id || !id[0]) continue;
                    CandidateRoot c;
                    c.trace_name = std::string(SH_UNIT_ROOT_ASSET) + hud_catalogs[hk] + "/" + id;
                    c.expected_kind = SH_UNIT_ASSET;
                    std::string disk_cand = std::string(hud_disk_dirs[hk]) + id + ".decl";
                    if (disk_file_exists(join_win_path(mod_root, disk_cand))) {
                        c.explicit_disk_source = disk_cand;
                    }
                    c.explicit_title = (nm && nm[0]) ? std::string(nm) : humanize_slug(id);
                    cands.push_back(std::move(c));
                }
            }
            mpj_free(h_extra);

            mpj *s_extra = sh_skin_extra(b.extra);
            if (s_extra) {
                const mpj *list = mpj_get(s_extra, "player_skins");
                for (int k = 0; list && list->type == MPJ_ARR && k < list->n; ++k) {
                    const char *id = sh_skin_string(list->items[k], "id");
                    const char *nm = sh_skin_string(list->items[k], "name");
                    if (!id || !id[0]) continue;
                    CandidateRoot c;
                    c.trace_name = std::string(SH_UNIT_ROOT_ASSET) + SH_SKIN_PATH + id;
                    c.expected_kind = SH_UNIT_ASSET;
                    std::string disk_cand = std::string("player/skins/") + id + ".decl";
                    if (disk_file_exists(join_win_path(mod_root, disk_cand))) {
                        c.explicit_disk_source = disk_cand;
                    }
                    c.explicit_title = (nm && nm[0]) ? std::string(nm) : humanize_slug(id);
                    cands.push_back(std::move(c));
                }
                mpj_free(s_extra);
            }

            std::vector<uint32_t> file_unit_counts(b.file_count, 0);
            std::vector<bool> claimed_entity_def(b.file_count, false);

            auto trace_and_append = [&](const CandidateRoot &cand, bool mark_entity_claims) {
                sh_unit u{};
                char *why = nullptr;
                if (!sh_unit_bank_trace(reader, cand.trace_name.c_str(), &u, &why)) {
                    std::free(why);
                    sh_unit_free(&u);
                    return;
                }
                std::free(why);
                if (u.absent_root) {
                    sh_unit_free(&u);
                    return;
                }

                size_t kept_local = 0;
                uint64_t kept_bytes = 0;
                for (size_t i = 0; u.keep && i < b.file_count; ++i) {
                    if (!u.keep[i]) continue;
                    const sh_mb_file *f = &b.files[i];
                    if (f->stock || f->absent) continue;
                    kept_local++;
                    kept_bytes += f->size;
                    if (mark_entity_claims && f->ptype && _stricmp(f->ptype, "entityDef") == 0) {
                        claimed_entity_def[i] = true;
                    }
                }

                if ((u.kind == SH_UNIT_SUPPORT || u.kind == SH_UNIT_MAP) && kept_local == 0 && cand.explicit_disk_source.empty()) {
                    sh_unit_free(&u);
                    return;
                }

                UnitAssetRec rec;
                rec.root = u.root ? std::string(u.root) : cand.trace_name;
                rec.id = rec.root;
                rec.sh_kind = u.kind ? u.kind : cand.expected_kind;
                rec.kind_str = unit_kind_name(rec.sh_kind);

                /* Resolve Toybox template / primary editable disk file */
                std::string toybox_tpl_disk;
                std::string toybox_ent_disk;
                std::string toybox_title;
                if (starts_with_ci(rec.root, "decls/snapeditorentitydef/")) {
                    std::string tb_key = to_lower_ascii(rec.root.substr(std::strlen("decls/snapeditorentitydef/")));
                    auto tbit = toybox_by_key.find(tb_key);
                    if (tbit != toybox_by_key.end()) {
                        if (!tbit->second.title_key.empty()) {
                            toybox_title = resolve_localized_string(strings, salt, tbit->second.title_key);
                        }
                        if (!tbit->second.template_path.empty() && disk_file_exists(join_win_path(mod_root, tbit->second.template_path))) {
                            toybox_tpl_disk = tbit->second.template_path;
                        }
                        std::string ep = tbit->second.entity_path;
                        if (!ep.empty() && !ends_with_ci(ep, ".decl")) ep += ".decl";
                        if (!ep.empty() && disk_file_exists(join_win_path(mod_root, ep))) {
                            toybox_ent_disk = ep;
                        }
                    }
                }

                /* Collect member files from closure */
                std::set<std::string> seen_member_paths;
                auto build_via_chain = [&](size_t idx) -> std::string {
                    if (!u.from || u.from[idx] < 0) return std::string();
                    std::vector<std::string> hops;
                    long cur = u.from[idx];
                    int guard = 0;
                    while (cur >= 0 && static_cast<size_t>(cur) < b.file_count && guard++ < 16) {
                        const char *hp = b.files[cur].path;
                        if (hp && hp[0]) hops.push_back(hp);
                        cur = u.from[cur];
                    }
                    std::reverse(hops.begin(), hops.end());
                    std::string s;
                    for (size_t hi = 0; hi < hops.size(); ++hi) {
                        if (hi > 0) s += " -> ";
                        s += hops[hi];
                    }
                    return s;
                };

                /* Add explicit catalog disk source first when outside b.files (e.g. player/huds/*.decl) */
                if (!cand.explicit_disk_source.empty()) {
                    uint64_t dsz = 0;
                    if (disk_file_exists(join_win_path(mod_root, cand.explicit_disk_source), &dsz)) {
                        UnitMemberRec m;
                        m.path = cand.explicit_disk_source;
                        m.role = "primary";
                        m.editable = true;
                        m.on_disk = true;
                        m.bytes = dsz;
                        rec.members.push_back(m);
                        seen_member_paths.insert(to_lower_ascii(m.path));
                        kept_bytes += dsz;
                    }
                }
                if (!toybox_tpl_disk.empty() && seen_member_paths.find(to_lower_ascii(toybox_tpl_disk)) == seen_member_paths.end()) {
                    uint64_t tsz = 0;
                    if (disk_file_exists(join_win_path(mod_root, toybox_tpl_disk), &tsz)) {
                        UnitMemberRec m;
                        m.path = toybox_tpl_disk;
                        m.role = "decl";
                        m.editable = true;
                        m.on_disk = true;
                        m.bytes = tsz;
                        rec.members.push_back(m);
                        seen_member_paths.insert(to_lower_ascii(m.path));
                    }
                }

                for (size_t i = 0; u.keep && i < b.file_count; ++i) {
                    if (!u.keep[i]) continue;
                    const sh_mb_file *f = &b.files[i];
                    if (f->stock || f->absent || !f->path || !f->path[0]) continue;
                    file_unit_counts[i]++;

                    std::string rel = norm_rel_slash(f->path);
                    std::string via_str = build_via_chain(i);
                    auto &fp = file_reasons[rel];
                    fp.roots_count++;
                    if (fp.root.empty()) {
                        fp.root = rec.root;
                        fp.via = via_str;
                    }

                    if (!on_disk_vec[i]) continue; /* Skip .build/ generated outputs in editable member list */
                    if (!seen_member_paths.insert(to_lower_ascii(rel)).second) continue;

                    UnitMemberRec m;
                    m.path = rel;
                    m.on_disk = true;
                    m.editable = is_editable_text_path(rel);
                    m.bytes = f->size;
                    m.via = via_str;
                    m.role = classify_member_role(rel, false);
                    rec.members.push_back(std::move(m));
                }

                /* Attach matching .studio/ authoring sidecar if present (e.g. .studio/worlds/<room>.world.json or .map) */
                std::string rstem = to_lower_ascii(leaf_stem(rec.root));
                for (size_t sdi = 0; sdi < studio_drafts.size(); ++sdi) {
                    if (to_lower_ascii(studio_drafts[sdi].stem) == rstem &&
                        seen_member_paths.insert(to_lower_ascii(studio_drafts[sdi].rel_path)).second) {
                        studio_draft_attached[sdi] = true;
                        UnitMemberRec sm;
                        sm.path = studio_drafts[sdi].rel_path;
                        sm.role = "studio";
                        sm.editable = is_editable_text_path(sm.path);
                        sm.on_disk = true;
                        sm.bytes = studio_drafts[sdi].bytes;
                        rec.members.push_back(std::move(sm));
                    }
                }

                /* Choose best primary editable file on disk */
                if (!cand.explicit_disk_source.empty()) {
                    rec.primary_file = cand.explicit_disk_source;
                } else if (cand.bundle_file_idx >= 0 && on_disk_vec[static_cast<size_t>(cand.bundle_file_idx)]) {
                    rec.primary_file = norm_rel_slash(b.files[cand.bundle_file_idx].path);
                } else {
                    /* For editor/toybox.json units (like eternal-demons demons/marauder_enc or doom3-weapons weapons/d3_bfg),
                     * score editable .decl members so the main actor/weapon declaration wins over syncmelee/projectile helpers! */
                    std::string best_scored_decl;
                    int best_decl_score = -1;
                    for (const auto &m : rec.members) {
                        if (!m.editable || !ends_with_ci(m.path, ".decl")) continue;
                        std::string lp = to_lower_ascii(m.path);
                        std::string mstem = to_lower_ascii(leaf_stem(lp));
                        if (lp.find("/fragments/") != std::string::npos ||
                            lp.find("_drop.decl") != std::string::npos ||
                            lp.find("_one_use.decl") != std::string::npos ||
                            lp.find("spawn_fx") != std::string::npos) {
                            continue;
                        }
                        int dsc = 10;
                        if (starts_with_ci(lp, "entities/ai/")) dsc = 95;
                        else if (starts_with_ci(lp, "weapons/") || starts_with_ci(lp, "decls/weapon/")) dsc = 94;
                        else if (starts_with_ci(lp, "entities/") &&
                                 lp.find("syncmelee/") == std::string::npos &&
                                 lp.find("projectile/") == std::string::npos &&
                                 lp.find("placeablesnapaiencounter/") == std::string::npos &&
                                 lp.find("snapmaps/pickups/") == std::string::npos) dsc = 88;
                        else if (lp.find("snapmaps/pickups/weapons/") != std::string::npos) dsc = 78;
                        else if (starts_with_ci(lp, "editor/templates/")) dsc = 72;
                        else if (lp.find("placeablesnapaiencounter/") != std::string::npos) dsc = 65;
                        else if (lp.find("syncmelee/") != std::string::npos || lp.find("projectile/") != std::string::npos) dsc = 20;
                        if (!rstem.empty() && mstem == rstem) dsc += 5;
                        else if (!rstem.empty() && rstem.size() > 4 && ends_with_ci(rstem, "_enc") &&
                                 mstem == rstem.substr(0, rstem.size() - 4)) dsc += 6;
                        if (dsc > best_decl_score) {
                            best_decl_score = dsc;
                            best_scored_decl = m.path;
                        }
                    }
                    if (!best_scored_decl.empty() && best_decl_score >= 60) rec.primary_file = best_scored_decl;
                    else if (!toybox_ent_disk.empty()) rec.primary_file = toybox_ent_disk;
                    else if (!toybox_tpl_disk.empty()) rec.primary_file = toybox_tpl_disk;
                    else if (!best_scored_decl.empty()) rec.primary_file = best_scored_decl;
                    else if (!rec.members.empty()) rec.primary_file = rec.members[0].path;
                }

                /* Pick primary 3D model preview target & collect script members */
                for (auto &m : rec.members) {
                    if (m.path == rec.primary_file) m.role = "primary";
                    if (ends_with_ci(m.path, ".lua")) {
                        rec.script_files.push_back(m.path);
                    }
                }
                if (rec.primary_file.empty() && !rec.script_files.empty()) {
                    rec.primary_file = rec.script_files[0];
                }

                /* Best 3D model inside the closure: prefer non-snapeditor .bmd6model / .md6 / .bmodel / .obj / .map */
                int best_model_score = -1;
                for (const auto &m : rec.members) {
                    std::string lp = to_lower_ascii(m.path);
                    int sc = -1;
                    if (ends_with_ci(lp, ".world.json") || ends_with_ci(lp, ".map")) sc = 96;
                    else if (ends_with_ci(lp, "_world.bmodel")) sc = 93;
                    else if (starts_with_ci(lp, "map-modules/") && ends_with_ci(lp, ".bmodel"))
                        sc = (lp.find("single_surface") == std::string::npos) ? 91 : 72;
                    else if (ends_with_ci(lp, ".bmd6model"))
                        sc = (lp.find("snapeditor") == std::string::npos && lp.find("/gore/") == std::string::npos) ? 88 : 60;
                    else if (ends_with_ci(lp, ".md6") || (starts_with_ci(lp, "meshes/") && ends_with_ci(lp, ".decl")))
                        sc = (lp.find("snapeditor") == std::string::npos && lp.find("/gore/") == std::string::npos) ? 84 : 58;
                    else if (ends_with_ci(lp, ".bmodel")) sc = (lp.find("/gore/") == std::string::npos) ? 80 : 50;
                    else if (ends_with_ci(lp, ".glb") || ends_with_ci(lp, ".gltf") || ends_with_ci(lp, ".obj")) sc = 78;
                    if (sc > best_model_score) {
                        best_model_score = sc;
                        rec.model_file = m.path;
                    }
                }

                DeclQuickMeta qmeta;
                if (!rec.primary_file.empty() && ends_with_ci(rec.primary_file, ".decl")) {
                    qmeta = inspect_decl_quick_meta(mod_root, rec.primary_file, strings, salt);
                } else if (!toybox_tpl_disk.empty()) {
                    qmeta = inspect_decl_quick_meta(mod_root, toybox_tpl_disk, strings, salt);
                }

                if (rec.sh_kind == SH_UNIT_SUPPORT) {
                    rec.title = "Shared Mod Support";
                } else if (rec.sh_kind == SH_UNIT_MAP) {
                    rec.title = "Whole-Map Rules";
                } else if (!cand.explicit_title.empty()) {
                    rec.title = cand.explicit_title;
                } else if (!toybox_title.empty()) {
                    rec.title = toybox_title;
                } else if (!qmeta.title.empty()) {
                    rec.title = qmeta.title;
                } else {
                    rec.title = humanize_slug(leaf_stem(rec.root));
                }

                classify_unit_domain_and_group(rec.sh_kind, rec.root, rec.primary_file, qmeta, rec.domain, rec.group);

                std::sort(rec.members.begin(), rec.members.end(), [](const UnitMemberRec &a, const UnitMemberRec &b_m) {
                    int ra = role_sort_rank(a.role);
                    int rb = role_sort_rank(b_m.role);
                    if (ra != rb) return ra < rb;
                    return a.path < b_m.path;
                });

                rec.file_count = rec.members.size();
                rec.compiled_count = kept_local > rec.members.size() ? kept_local : rec.members.size();
                rec.byte_size = kept_bytes;
                units.push_back(std::move(rec));
                sh_unit_free(&u);
            };

            for (const auto &c : cands) {
                trace_and_append(c, true);
            }

            /* Pass 4: Standalone unclaimed top-level entityDefs (`!claimed_entity_def[i]`) */
            for (size_t i = 0; i < b.file_count; ++i) {
                if (claimed_entity_def[i]) continue;
                const sh_mb_file *f = &b.files[i];
                if (f->stock || f->absent || f->shadowed || f->cls != SH_MB_CLASS_ADD) continue;
                if (!f->ptype || _stricmp(f->ptype, "entityDef") != 0) continue;
                if (!on_disk_vec[i]) continue;
                CandidateRoot c;
                c.trace_name = author_name_of_file(f);
                c.expected_kind = SH_UNIT_ENTITY;
                c.bundle_file_idx = static_cast<int>(i);
                trace_and_append(c, true);
            }

            /* Pass 5: Shared Support / Map Unit (`SH_UNIT_SUPPORT` or `SH_UNIT_MAP`) */
            if (!sh_mb_editor_only(&b)) {
                CandidateRoot sc;
                sc.trace_name = sh_mb_placeable(&b) ? SH_UNIT_ROOT_SUPPORT : SH_UNIT_ROOT_MAP;
                sc.expected_kind = sh_mb_placeable(&b) ? SH_UNIT_SUPPORT : SH_UNIT_MAP;
                trace_and_append(sc, false);
            }

            sh_unit_bank_close(reader);

            /* Backfill sharedUnits count on each member androot titles on file_reasons */
            std::unordered_map<std::string, std::string> title_by_root;
            for (const auto &u : units) title_by_root[u.root] = u.title;

            for (auto &kv : file_reasons) {
                auto tit = title_by_root.find(kv.second.root);
                if (tit != title_by_root.end()) kv.second.root_title = tit->second;
            }
            for (auto &u : units) {
                for (auto &m : u.members) {
                    auto fit = file_reasons.find(m.path);
                    if (fit != file_reasons.end() && fit->second.roots_count > 0) {
                        m.shared_units = fit->second.roots_count;
                    }
                }
            }

            /* Collect unreferenced disk payload files (`file_unit_counts[i] == 0`) */
            for (size_t i = 0; i < b.file_count; ++i) {
                const sh_mb_file *f = &b.files[i];
                if (f->stock || f->absent || !on_disk_vec[i]) continue;
                if (file_unit_counts[i] == 0 && f->cls != SH_MB_CLASS_EDITOR) {
                    unreferenced_files.push_back(norm_rel_slash(f->path));
                }
            }

            /* Optional cryptographic SHA-256 Format-2 unit manifest hashes via sh_unit_of_many */
            if (compute_hashes && !units.empty()) {
                std::vector<const char *> hroots;
                std::vector<size_t> uidx;
                for (size_t ui = 0; ui < units.size(); ++ui) {
                    if (units[ui].sh_kind != 0) {
                        hroots.push_back(units[ui].root.c_str());
                        uidx.push_back(ui);
                    }
                }
                if (!hroots.empty()) {
                    std::vector<sh_unit> full_units(hroots.size());
                    sh_unit_env env{};
                    env.game = ua_unit_game_cb;
                    env.game_context = ctx_opt;
                    char *why_many = nullptr;
                    if (sh_unit_of_many(&b, mod_dir, hroots.data(), hroots.size(), &env, full_units.data(), &why_many)) {
                        for (size_t hi = 0; hi < hroots.size(); ++hi) {
                            if (!full_units[hi].absent_root && full_units[hi].hash[0]) {
                                units[uidx[hi]].hash = full_units[hi].hash;
                                units[uidx[hi]].pointer_count = full_units[hi].pointers;
                            }
                            sh_unit_free(&full_units[hi]);
                        }
                    }
                    std::free(why_many);
                }
            }
        }
    } else {
        /* Broken-build fallback: scan real .decl / .lua files on disk so Assets never goes blank mid-edit */
        std::vector<std::pair<std::string, uint64_t>> raw_files;
        walk_fallback_mod_files(mod_root, "", raw_files);
        for (const auto &rf : raw_files) {
            std::string lp = to_lower_ascii(rf.first);
            if (lp == "mod.json" || starts_with_ci(lp, "editor/strings") || lp == "editor/toybox.json") continue;
            if (!ends_with_ci(lp, ".decl")) continue;
            if (!starts_with_ci(lp, "entities/") && !starts_with_ci(lp, "weapons/") &&
                !starts_with_ci(lp, "player/") && !starts_with_ci(lp, "map-modules/")) continue;

            DeclQuickMeta qm = inspect_decl_quick_meta(mod_root, rf.first, strings, salt);
            UnitAssetRec rec;
            rec.root = strip_extension(rf.first);
            rec.id = rec.root;
            rec.sh_kind = 0;
            rec.kind_str = "draft";
            rec.primary_file = rf.first;
            rec.title = qm.title.empty() ? humanize_slug(leaf_stem(rf.first)) : qm.title;
            classify_unit_domain_and_group(0, rec.root, rf.first, qm, rec.domain, rec.group);
            UnitMemberRec m;
            m.path = rf.first;
            m.role = "primary";
            m.editable = true;
            m.on_disk = true;
            m.bytes = rf.second;
            rec.members.push_back(m);
            rec.file_count = 1;
            rec.compiled_count = 1;
            rec.byte_size = rf.second;
            units.push_back(std::move(rec));
        }
    }

    /* Append any unattached .studio/ authoring drafts (e.g. brand-new room .map / .world.json before first cook) */
    for (size_t sdi = 0; sdi < studio_drafts.size(); ++sdi) {
        if (studio_draft_attached[sdi]) continue;
        const auto &sd = studio_drafts[sdi];
        UnitAssetRec rec;
        rec.root = "draft/" + strip_extension(sd.rel_path);
        rec.id = rec.root;
        rec.sh_kind = 0;
        rec.kind_str = "draft";
        rec.domain = sd.domain;
        rec.group = sd.group;
        rec.title = humanize_slug(sd.stem);
        rec.primary_file = sd.rel_path;
        if (sd.domain == "world" || ends_with_ci(sd.rel_path, ".obj") || ends_with_ci(sd.rel_path, ".glb")) {
            rec.model_file = sd.rel_path;
        }
        UnitMemberRec m;
        m.path = sd.rel_path;
        m.role = "primary";
        m.editable = is_editable_text_path(sd.rel_path);
        m.on_disk = true;
        m.bytes = sd.bytes;
        rec.members.push_back(std::move(m));
        rec.file_count = 1;
        rec.compiled_count = 1;
        rec.byte_size = sd.bytes;
        units.push_back(std::move(rec));
    }

    sh_mb_free(&b);

    QueryPerformanceCounter(&t1);
    double elapsed_ms = (qpf.QuadPart > 0)
        ? (static_cast<double>(t1.QuadPart - t0.QuadPart) * 1000.0 / static_cast<double>(qpf.QuadPart))
        : 0.0;

    JOut j;
    j.ch('{');
    j.key("ok"); j.boolean(true); j.ch(',');
    j.key("buildOk"); j.boolean(bundle_ok); j.ch(',');
    j.key("usedCachedManifest"); j.boolean(used_cached_manifest); j.ch(',');
    j.key("buildError"); j.str(build_error); j.ch(',');
    j.key("salt"); j.str(salt); j.ch(',');
    j.key("elapsedMs"); j.f64(elapsed_ms); j.ch(',');
    j.key("unitCount"); j.u64(units.size()); j.ch(',');
    j.key("unreferencedCount"); j.u64(unreferenced_files.size()); j.ch(',');

    j.key("units");
    j.ch('[');
    for (size_t ui = 0; ui < units.size(); ++ui) {
        if (ui > 0) j.ch(',');
        const auto &u = units[ui];
        j.ch('{');
        j.key("id"); j.str(u.id); j.ch(',');
        j.key("root"); j.str(u.root); j.ch(',');
        j.key("kind"); j.str(u.kind_str); j.ch(',');
        j.key("domain"); j.str(u.domain); j.ch(',');
        j.key("group"); j.str(u.group); j.ch(',');
        j.key("title"); j.str(u.title); j.ch(',');
        j.key("hash"); j.str(u.hash); j.ch(',');
        j.key("primaryFile"); j.str(u.primary_file); j.ch(',');
        j.key("modelFile"); j.str(u.model_file); j.ch(',');
        j.key("fileCount"); j.u64(u.file_count); j.ch(',');
        j.key("compiledCount"); j.u64(u.compiled_count); j.ch(',');
        j.key("pointerCount"); j.u64(u.pointer_count); j.ch(',');
        j.key("byteSize"); j.u64(u.byte_size); j.ch(',');

        j.key("scriptFiles");
        j.ch('[');
        for (size_t si = 0; si < u.script_files.size(); ++si) {
            if (si > 0) j.ch(',');
            j.str(u.script_files[si]);
        }
        j.raw("],");

        j.key("members");
        j.ch('[');
        for (size_t mi = 0; mi < u.members.size(); ++mi) {
            if (mi > 0) j.ch(',');
            const auto &m = u.members[mi];
            j.ch('{');
            j.key("path"); j.str(m.path); j.ch(',');
            j.key("role"); j.str(m.role); j.ch(',');
            j.key("editable"); j.boolean(m.editable); j.ch(',');
            j.key("bytes"); j.u64(m.bytes); j.ch(',');
            j.key("sharedUnits"); j.u64(m.shared_units); j.ch(',');
            j.key("via"); j.str(m.via);
            j.ch('}');
        }
        j.raw("]}");
    }
    j.raw("],");

    j.key("unreferencedFiles");
    j.ch('[');
    for (size_t oi = 0; oi < unreferenced_files.size(); ++oi) {
        if (oi > 0) j.ch(',');
        j.str(unreferenced_files[oi]);
    }
    j.raw("],");

    j.key("fileReasons");
    j.ch('{');
    bool first_fr = true;
    for (const auto &kv : file_reasons) {
        if (!first_fr) j.ch(',');
        first_fr = false;
        j.str(kv.first);
        j.raw(":{");
        j.key("root"); j.str(kv.second.root); j.ch(',');
        j.key("rootTitle"); j.str(kv.second.root_title); j.ch(',');
        j.key("rootsCount"); j.u64(kv.second.roots_count); j.ch(',');
        j.key("via"); j.str(kv.second.via);
        j.ch('}');
    }
    j.raw("}}");

    char *out = static_cast<char *>(std::malloc(j.b.size() + 1));
    if (!out) return nullptr;
    std::memcpy(out, j.b.c_str(), j.b.size() + 1);
    return out;
}
