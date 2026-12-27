/* mnt_registry.cpp -- s&box-style Game Mount discovery, local path resolution,
 * package/pack enumeration, native importer dispatch, and Python recipe runner.
 * Pure 7-bit ASCII.
 */
#define _CRT_SECURE_NO_WARNINGS
#define WIN32_LEAN_AND_MEAN
#include <windows.h>

#include "df_mounts.h"
#include "../audit/df_audit.h"
#include "../cli/cli_internal.h"
#include "../importers/imp_internal.h"
#include "../sim/df_sim.h"

#include <algorithm>
#include <cctype>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <map>
#include <string>
#include <vector>

struct df_mount_desc_t {
    std::string id;
    std::string title;
    std::string engine;
    std::string native_kind;
    std::string description;
    std::string mount_dir;
    bool has_manifest = false;
    bool supports_ui_catalog = false;
    std::vector<std::string> aliases;
    std::vector<std::string> env_vars;
    std::vector<std::string> local_path_vars;
    std::vector<std::string> signatures;
    std::vector<std::string> codec_notes;
    std::vector<unsigned> steam_app_ids;
};

static std::string mnt_lower(const std::string &s)
{
    std::string o = s;
    for (char &c : o) c = (char)tolower((unsigned char)c);
    return o;
}

static bool mnt_match_id_or_alias(const df_mount_desc_t &m, const char *q)
{
    if (!q || !q[0]) return false;
    if (_stricmp(m.id.c_str(), q) == 0) return true;
    if (!m.native_kind.empty() && _stricmp(m.native_kind.c_str(), q) == 0) return true;
    for (const std::string &a : m.aliases) {
        if (_stricmp(a.c_str(), q) == 0) return true;
    }
    return false;
}

static bool mnt_exe_dir(std::string *out)
{
    char buf[1024];
    DWORD n = GetModuleFileNameA(NULL, buf, (DWORD)sizeof(buf));
    if (n == 0 || n >= sizeof(buf)) return false;
    std::string p(buf, n);
    size_t sl = p.find_last_of("\\/");
    if (sl == std::string::npos) return false;
    *out = p.substr(0, sl);
    return true;
}

extern "C" int df_mount_resolve_dir(char *out_dir, size_t cap)
{
    if (!out_dir || cap == 0) return 0;
    out_dir[0] = '\0';

    char env_buf[1024];
    DWORD en = GetEnvironmentVariableA("DOOMFORGE_MOUNTS_DIR", env_buf, (DWORD)sizeof(env_buf));
    if (en > 0 && en < sizeof(env_buf) && imp_dir_exists(env_buf)) {
        strncpy_s(out_dir, cap, env_buf, _TRUNCATE);
        return 1;
    }

    std::vector<std::string> cands;
    DWORD rn = GetEnvironmentVariableA("DOOMFORGE_ROOT", env_buf, (DWORD)sizeof(env_buf));
    if (rn > 0 && rn < sizeof(env_buf)) {
        cands.push_back(imp_join_path(env_buf, "mounts"));
    }
    cands.push_back("mounts");
    std::string exe_dir;
    if (mnt_exe_dir(&exe_dir)) {
        cands.push_back(imp_join_path(exe_dir, "mounts"));
        std::string p1 = imp_parent_dir(exe_dir);
        if (!p1.empty()) {
            cands.push_back(imp_join_path(p1, "mounts"));
            std::string p2 = imp_parent_dir(p1);
            if (!p2.empty()) cands.push_back(imp_join_path(p2, "mounts"));
        }
    }

    for (const std::string &c : cands) {
        if (imp_dir_exists(c)) {
            char full[1024];
            DWORD fn = GetFullPathNameA(c.c_str(), (DWORD)sizeof(full), full, NULL);
            if (fn > 0 && fn < sizeof(full)) {
                strncpy_s(out_dir, cap, full, _TRUNCATE);
                return 1;
            }
            strncpy_s(out_dir, cap, c.c_str(), _TRUNCATE);
            return 1;
        }
    }
    return 0;
}

static void mnt_add_builtin_defaults(std::vector<df_mount_desc_t> *out)
{
    df_mount_desc_t d16;
    d16.id = "doom2016";
    d16.title = "DOOM (2016)";
    d16.engine = "idTech 6";
    d16.native_kind = "stock2016";
    d16.description = "Zero-redistribution stock DOOM 2016 archive pointers and custom world modules.";
    d16.aliases = { "stock2016", "doom_2016" };
    d16.env_vars = { "DOOM_INSTALL", "DOOM_ROOT", "SNAPMAPPLUS_DOOM_ROOT" };
    d16.local_path_vars = { "DOOM_INSTALL" };
    d16.steam_app_ids = { 379720u };
    d16.signatures = { "base/gameresources.index", "base/gameresources.pindex", "DOOMx64vk.exe", "DOOMx64.exe" };
    d16.supports_ui_catalog = true;
    out->push_back(d16);

    df_mount_desc_t et;
    et.id = "doom_eternal";
    et.title = "DOOM Eternal";
    et.engine = "idTech 7";
    et.native_kind = "eternal";
    et.description = "DOOM Eternal IDCL v12 containers, BIM v21 textures, UI catalog, demons, and weapons.";
    et.aliases = { "eternal", "doom-eternal" };
    et.env_vars = { "ETERNAL_INSTALL", "ETERNAL_ROOT" };
    et.local_path_vars = { "ETERNAL_INSTALL" };
    et.steam_app_ids = { 782330u };
    et.signatures = { "DOOMEternalx64vk.exe", "base/gameresources.resources" };
    et.codec_notes = { "oo2core_8_win64.dll (runtime-loaded from your own install)" };
    et.supports_ui_catalog = true;
    out->push_back(et);

    df_mount_desc_t da;
    da.id = "doom_dark_ages";
    da.title = "DOOM: The Dark Ages";
    da.engine = "idTech 8";
    da.native_kind = "darkages";
    da.description = "DOOM: The Dark Ages IDCL v13 containers, Cosmic Realm demons, and prop packs.";
    da.aliases = { "darkages", "dark-ages", "doom-the-dark-ages" };
    da.env_vars = { "DARK_AGES_INSTALL", "DARKAGES_ROOT" };
    da.local_path_vars = { "DARK_AGES_INSTALL" };
    da.steam_app_ids = { 3017860u };
    da.signatures = { "DOOMTheDarkAges.exe", "base/packagemapspec.json", "packagemapspec.json" };
    da.codec_notes = { "oo2core_8_win64.dll or oo2core_9_win64.dll (runtime-loaded from your own install)" };
    da.supports_ui_catalog = true;
    out->push_back(da);

    df_mount_desc_t d3;
    d3.id = "doom3";
    d3.title = "DOOM 3 / RoE / BFG";
    d3.engine = "idTech 4";
    d3.native_kind = "doom3";
    d3.description = "DOOM 3, Resurrection of Evil, and BFG Edition .pk4 archives, MD5 rigs, weapons, and HUDs.";
    d3.aliases = { "doom-3", "doom3bfg" };
    d3.env_vars = { "DOOM3_INSTALL", "DOOM3_ROOT", "DOOM3_BFG_INSTALL" };
    d3.local_path_vars = { "DOOM3_INSTALL", "DOOM3_BFG_INSTALL" };
    d3.steam_app_ids = { 9050u, 208200u };
    d3.signatures = { "DOOM3.exe", "Doom3BFG.exe", "base/pak000.pk4" };
    d3.supports_ui_catalog = true;
    out->push_back(d3);

    df_mount_desc_t waw;
    waw.id = "cod_waw";
    waw.title = "Call of Duty: World at War";
    waw.engine = "IW 3.0 / T4";
    waw.native_kind = "codwaw";
    waw.description = "World at War .iwd / FastFile archives, IWi v6 textures, WEAPONFILE specs, and world modules.";
    waw.aliases = { "codwaw", "cod-waw", "waw" };
    waw.env_vars = { "COD_WAW_INSTALL", "CODWAW_ROOT" };
    waw.local_path_vars = { "COD_WAW_INSTALL" };
    waw.steam_app_ids = { 10090u };
    waw.signatures = { "CoDWaW.exe", "CoDWaWmp.exe", "main" };
    waw.codec_notes = { "Optional OpenAssetTools Unlinker.exe for FastFile zone extraction" };
    out->push_back(waw);
}

static void mnt_json_str_vec(const df_jval_t *obj, const char *key, std::vector<std::string> *out)
{
    const df_jval_t *arr = df_json_get(obj, key);
    if (!arr || arr->type != DF_JSON_ARRAY) return;
    out->clear();
    for (size_t i = 0; i < arr->count; ++i) {
        if (arr->items[i] && arr->items[i]->type == DF_JSON_STRING && arr->items[i]->sval) {
            out->push_back(arr->items[i]->sval);
        }
    }
}

static void mnt_json_u32_vec(const df_jval_t *obj, const char *key, std::vector<unsigned> *out)
{
    const df_jval_t *arr = df_json_get(obj, key);
    if (!arr || arr->type != DF_JSON_ARRAY) return;
    out->clear();
    for (size_t i = 0; i < arr->count; ++i) {
        if (arr->items[i] && arr->items[i]->type == DF_JSON_NUMBER) {
            long long v = arr->items[i]->is_int ? arr->items[i]->ival : (long long)arr->items[i]->nval;
            if (v > 0) out->push_back((unsigned)v);
        }
    }
}

static void mnt_load_registry(const char *mounts_dir_arg, std::string *out_mounts_dir,
                              std::vector<df_mount_desc_t> *out_mounts)
{
    out_mounts->clear();
    mnt_add_builtin_defaults(out_mounts);

    std::string mdir;
    if (mounts_dir_arg && mounts_dir_arg[0]) {
        mdir = mounts_dir_arg;
    } else {
        char resolved[1024];
        if (df_mount_resolve_dir(resolved, sizeof(resolved))) mdir = resolved;
    }
    if (out_mounts_dir) *out_mounts_dir = mdir;
    if (mdir.empty() || !imp_dir_exists(mdir)) return;

    std::string pat = imp_win_slashes(mdir) + "\\*";
    WIN32_FIND_DATAA fd;
    HANDLE h = FindFirstFileExA(pat.c_str(), FindExInfoBasic, &fd, FindExSearchLimitToDirectories, NULL, 0);
    if (h == INVALID_HANDLE_VALUE) return;

    std::vector<std::string> subdirs;
    do {
        if ((fd.dwFileAttributes & FILE_ATTRIBUTE_DIRECTORY) == 0) continue;
        if (fd.cFileName[0] == '.') continue;
        if (_stricmp(fd.cFileName, "sdk") == 0 || _stricmp(fd.cFileName, "__pycache__") == 0) continue;
        subdirs.push_back(fd.cFileName);
    } while (FindNextFileA(h, &fd));
    FindClose(h);
    std::sort(subdirs.begin(), subdirs.end());

    for (const std::string &sub : subdirs) {
        std::string sub_abs = imp_join_path(mdir, sub);
        std::string manifest_path = imp_join_path(sub_abs, "mount.json");
        if (!imp_file_exists(manifest_path)) continue;

        std::string text;
        if (!imp_read_file_text(manifest_path, &text)) continue;
        char err[256] = { 0 };
        df_jval_t *root = df_json_parse(text.c_str(), text.size(), err, sizeof(err));
        if (!root || root->type != DF_JSON_OBJECT) {
            if (root) df_json_free(root);
            continue;
        }

        const char *mid = df_json_str(root, "id", sub.c_str());
        df_mount_desc_t *slot = NULL;
        for (df_mount_desc_t &m : *out_mounts) {
            if (_stricmp(m.id.c_str(), mid) == 0) {
                slot = &m;
                break;
            }
        }
        if (!slot) {
            df_mount_desc_t fresh;
            fresh.id = mid;
            out_mounts->push_back(fresh);
            slot = &out_mounts->back();
        }
        slot->id = mid;
        slot->mount_dir = sub_abs;
        slot->has_manifest = true;
        if (df_json_get(root, "title")) slot->title = df_json_str(root, "title", slot->title.c_str());
        if (df_json_get(root, "engine")) slot->engine = df_json_str(root, "engine", slot->engine.c_str());
        if (df_json_get(root, "native_kind")) slot->native_kind = df_json_str(root, "native_kind", slot->native_kind.c_str());
        if (df_json_get(root, "description")) slot->description = df_json_str(root, "description", slot->description.c_str());
        if (df_json_get(root, "supports_ui_catalog")) slot->supports_ui_catalog = df_json_bool(root, "supports_ui_catalog", slot->supports_ui_catalog ? 1 : 0) != 0;
        mnt_json_str_vec(root, "aliases", &slot->aliases);
        mnt_json_str_vec(root, "env_vars", &slot->env_vars);
        mnt_json_str_vec(root, "local_path_vars", &slot->local_path_vars);
        mnt_json_str_vec(root, "signatures", &slot->signatures);
        mnt_json_str_vec(root, "codec_notes", &slot->codec_notes);
        mnt_json_u32_vec(root, "steam_app_ids", &slot->steam_app_ids);
        df_json_free(root);
    }
}

static void mnt_load_local_paths(const std::string &mounts_dir, std::map<std::string, std::string> *out_kv)
{
    out_kv->clear();
    std::vector<std::string> files;
    if (!mounts_dir.empty()) {
        std::string root = imp_parent_dir(mounts_dir);
        if (!root.empty()) {
            files.push_back(imp_join_path(root, ".local\\local-paths.md"));
            files.push_back(imp_join_path(root, ".re-discipline\\local-paths.md"));
        }
    }
    files.push_back(".local\\local-paths.md");
    std::string exe_dir;
    if (mnt_exe_dir(&exe_dir)) {
        std::string p1 = imp_parent_dir(exe_dir);
        if (!p1.empty()) files.push_back(imp_join_path(p1, ".local\\local-paths.md"));
        files.push_back(imp_join_path(exe_dir, ".local\\local-paths.md"));
    }

    for (const std::string &pf : files) {
        std::string text;
        if (!imp_read_file_text(pf, &text)) continue;
        size_t pos = 0;
        while (pos < text.size()) {
            size_t eol = text.find('\n', pos);
            std::string ln = (eol == std::string::npos) ? text.substr(pos) : text.substr(pos, eol - pos);
            pos = (eol == std::string::npos) ? text.size() : (eol + 1u);
            while (!ln.empty() && (ln.back() == '\r' || ln.back() == ' ' || ln.back() == '\t')) ln.pop_back();
            size_t lead = 0;
            while (lead < ln.size() && (ln[lead] == ' ' || ln[lead] == '\t')) ++lead;
            if (lead >= ln.size() || ln[lead] != '$') continue;
            size_t eq = ln.find('=', lead + 1u);
            if (eq == std::string::npos) continue;
            std::string k = ln.substr(lead + 1u, eq - (lead + 1u));
            while (!k.empty() && (k.back() == ' ' || k.back() == '\t')) k.pop_back();
            std::string v = ln.substr(eq + 1u);
            size_t vs = 0;
            while (vs < v.size() && (v[vs] == ' ' || v[vs] == '\t')) ++vs;
            v = v.substr(vs);
            if (v.size() >= 2u && v.front() == '"' && v.back() == '"') v = v.substr(1u, v.size() - 2u);
            if (!k.empty() && !v.empty() && out_kv->find(k) == out_kv->end()) {
                (*out_kv)[k] = v;
            }
        }
    }
}

static bool mnt_verify_root(const df_mount_desc_t &m, const std::string &root)
{
    if (root.empty() || !imp_dir_exists(root)) return false;
    if (m.signatures.empty()) return true;
    for (const std::string &sig : m.signatures) {
        std::string full = imp_join_path(root, imp_win_slashes(sig));
        if (imp_file_exists(full) || imp_dir_exists(full)) return true;
    }
    return false;
}

static std::string mnt_resolve_install_root(const df_mount_desc_t &m,
                                            const df_detected_games_t &det,
                                            const std::map<std::string, std::string> &local_kv,
                                            const char *explicit_root,
                                            std::string *out_source)
{
    if (explicit_root && explicit_root[0]) {
        if (out_source) *out_source = "explicit";
        return explicit_root;
    }
    for (const std::string &ev : m.env_vars) {
        char buf[1024];
        DWORD n = GetEnvironmentVariableA(ev.c_str(), buf, (DWORD)sizeof(buf));
        if (n > 0 && n < sizeof(buf) && mnt_verify_root(m, buf)) {
            if (out_source) *out_source = std::string("env:") + ev;
            return buf;
        }
    }
    for (const std::string &lv : m.local_path_vars) {
        auto it = local_kv.find(lv);
        if (it != local_kv.end() && mnt_verify_root(m, it->second)) {
            if (out_source) *out_source = std::string("local-paths:$") + lv;
            return it->second;
        }
    }
    const char *det_root = "";
    if (_stricmp(m.native_kind.c_str(), "stock2016") == 0) det_root = det.doom2016_root;
    else if (_stricmp(m.native_kind.c_str(), "eternal") == 0) det_root = det.eternal_root;
    else if (_stricmp(m.native_kind.c_str(), "darkages") == 0) det_root = det.darkages_root;
    else if (_stricmp(m.native_kind.c_str(), "doom3") == 0) det_root = det.doom3_root;
    else if (_stricmp(m.native_kind.c_str(), "codwaw") == 0) det_root = det.codwaw_root;
    if (det_root && det_root[0]) {
        if (out_source) *out_source = "steam";
        return det_root;
    }
    if (out_source) *out_source = "missing";
    return "";
}

struct mnt_pkg_item_t {
    std::string mount_id;
    std::string entry_type; /* "package" or "pack" */
    std::string id;
    std::string name;
    std::string kind;
    std::string rel_path;
};

static void mnt_collect_packages_for_mount(const df_mount_desc_t &m, std::vector<mnt_pkg_item_t> *out)
{
    if (m.mount_dir.empty() || !imp_dir_exists(m.mount_dir)) return;

    std::string pkg_root = imp_join_path(m.mount_dir, "packages");
    if (imp_dir_exists(pkg_root)) {
        std::vector<std::string> rels;
        imp_walk_files_recursive(pkg_root, &rels);
        std::sort(rels.begin(), rels.end());
        for (const std::string &r : rels) {
            std::string rn = imp_norm_slashes(r);
            if (!imp_ends_with_ci(rn, "/package.json") && _stricmp(rn.c_str(), "package.json") != 0) continue;
            std::string full = imp_join_path(pkg_root, r);
            std::string text;
            if (!imp_read_file_text(full, &text)) continue;
            df_jval_t *root = df_json_parse(text.c_str(), text.size(), NULL, 0);
            if (!root || root->type != DF_JSON_OBJECT) {
                if (root) df_json_free(root);
                continue;
            }
            mnt_pkg_item_t it;
            it.mount_id = m.id;
            it.entry_type = "package";
            std::string folder_id = imp_parent_dir(rn);
            size_t fsl = folder_id.find_last_of('/');
            if (fsl != std::string::npos) folder_id = folder_id.substr(fsl + 1u);
            it.id = df_json_str(root, "id", folder_id.c_str());
            it.name = df_json_str(root, "name", df_json_str(root, "title", it.id.c_str()));
            const char *def_kind = imp_starts_with_ci(rn, "worlds/") ? "world"
                                 : (imp_starts_with_ci(rn, "weapons/") ? "weapon"
                                 : (imp_starts_with_ci(rn, "demons/") ? "enemy" : "asset"));
            it.kind = df_json_str(root, "kind", def_kind);
            it.rel_path = std::string("mounts/") + m.id + "/packages/" + rn;
            df_json_free(root);
            if (!it.id.empty()) out->push_back(it);
        }
    }

    std::string packs_root = imp_join_path(m.mount_dir, "packs");
    if (imp_dir_exists(packs_root)) {
        std::vector<std::string> rels;
        imp_walk_files_recursive(packs_root, &rels);
        std::sort(rels.begin(), rels.end());
        for (const std::string &r : rels) {
            std::string rn = imp_norm_slashes(r);
            if (!imp_ends_with_ci(rn, ".mod.json") && !imp_ends_with_ci(rn, ".props.json")) continue;
            std::string full = imp_join_path(packs_root, r);
            std::string text;
            if (!imp_read_file_text(full, &text)) continue;
            df_jval_t *root = df_json_parse(text.c_str(), text.size(), NULL, 0);
            if (!root || root->type != DF_JSON_OBJECT) {
                if (root) df_json_free(root);
                continue;
            }
            mnt_pkg_item_t it;
            it.mount_id = m.id;
            it.entry_type = "pack";
            it.id = df_json_str(root, "id", imp_filename_stem(rn).c_str());
            it.name = df_json_str(root, "name", it.id.c_str());
            it.kind = imp_ends_with_ci(rn, ".props.json") ? "props" : "pack";
            it.rel_path = std::string("mounts/") + m.id + "/packs/" + rn;
            df_json_free(root);
            out->push_back(it);
        }
    }
}

extern "C" int df_mount_canonical_id(const char *mounts_dir, const char *id_or_alias,
                                     char *out_id, size_t cap)
{
    if (!id_or_alias || !id_or_alias[0] || !out_id || cap == 0) return 0;
    out_id[0] = '\0';
    std::vector<df_mount_desc_t> mounts;
    mnt_load_registry(mounts_dir, NULL, &mounts);
    for (const df_mount_desc_t &m : mounts) {
        if (mnt_match_id_or_alias(m, id_or_alias)) {
            strncpy_s(out_id, cap, m.id.c_str(), _TRUNCATE);
            return 1;
        }
    }
    return 0;
}

extern "C" const char *df_mount_native_kind(const char *id_or_alias)
{
    if (!id_or_alias || !id_or_alias[0]) return "";
    if (_stricmp(id_or_alias, "doom2016") == 0 || _stricmp(id_or_alias, "stock2016") == 0 || _stricmp(id_or_alias, "doom_2016") == 0) return "stock2016";
    if (_stricmp(id_or_alias, "doom_eternal") == 0 || _stricmp(id_or_alias, "eternal") == 0 || _stricmp(id_or_alias, "doom-eternal") == 0) return "eternal";
    if (_stricmp(id_or_alias, "doom_dark_ages") == 0 || _stricmp(id_or_alias, "darkages") == 0 || _stricmp(id_or_alias, "dark-ages") == 0 || _stricmp(id_or_alias, "doom-the-dark-ages") == 0) return "darkages";
    if (_stricmp(id_or_alias, "doom3") == 0 || _stricmp(id_or_alias, "doom-3") == 0 || _stricmp(id_or_alias, "doom3bfg") == 0) return "doom3";
    if (_stricmp(id_or_alias, "cod_waw") == 0 || _stricmp(id_or_alias, "codwaw") == 0 || _stricmp(id_or_alias, "cod-waw") == 0 || _stricmp(id_or_alias, "waw") == 0) return "codwaw";
    if (_stricmp(id_or_alias, "raw_swf") == 0) return "raw_swf";
    return "";
}

static bool mnt_probe_oodle_present(const std::string &eternal_root, const std::string &darkages_root)
{
    std::vector<std::string> dirs;
    if (!eternal_root.empty()) dirs.push_back(eternal_root);
    if (!darkages_root.empty()) dirs.push_back(darkages_root);
    char env_buf[1024];
    if (GetEnvironmentVariableA("OODLE_LIBRARY", env_buf, (DWORD)sizeof(env_buf)) > 0 && imp_file_exists(env_buf)) return true;
    if (GetEnvironmentVariableA("DOOMFORGE_OODLE_LIBRARY", env_buf, (DWORD)sizeof(env_buf)) > 0 && imp_file_exists(env_buf)) return true;
    for (const std::string &d : dirs) {
        if (imp_file_exists(imp_join_path(d, "oo2core_8_win64.dll"))) return true;
        if (imp_file_exists(imp_join_path(d, "oo2core_9_win64.dll"))) return true;
    }
    return false;
}

extern "C" int df_mount_list(df_core_ctx_t *core, const char *mounts_dir,
                             char **out_json, df_diag_list_t *diags)
{
    (void)core;
    (void)diags;
    if (out_json) *out_json = NULL;

    std::string resolved_mdir;
    std::vector<df_mount_desc_t> mounts;
    mnt_load_registry(mounts_dir, &resolved_mdir, &mounts);

    std::map<std::string, std::string> local_kv;
    mnt_load_local_paths(resolved_mdir, &local_kv);

    df_detected_games_t det;
    memset(&det, 0, sizeof(det));
    df_import_detect_installs(&det);

    std::string et_root_for_oodle = det.eternal_root;
    if (et_root_for_oodle.empty() && local_kv.count("ETERNAL_INSTALL")) et_root_for_oodle = local_kv["ETERNAL_INSTALL"];
    std::string da_root_for_oodle = det.darkages_root;
    if (da_root_for_oodle.empty() && local_kv.count("DARK_AGES_INSTALL")) da_root_for_oodle = local_kv["DARK_AGES_INSTALL"];
    bool has_oodle = mnt_probe_oodle_present(et_root_for_oodle, da_root_for_oodle);

    imp_strbuf_t js;
    js.puts_raw("{\"ok\":true,\"command\":\"mount\",\"op\":\"list\",\"mounts_dir\":");
    js.put_json_str(resolved_mdir.c_str());
    js.puts_raw(",\"mounts\":[");

    for (size_t i = 0; i < mounts.size(); ++i) {
        const df_mount_desc_t &m = mounts[i];
        std::string src_kind;
        std::string install_root = mnt_resolve_install_root(m, det, local_kv, NULL, &src_kind);
        bool installed = !install_root.empty() && imp_dir_exists(install_root);

        std::vector<mnt_pkg_item_t> items;
        mnt_collect_packages_for_mount(m, &items);
        int pkg_count = 0, pack_count = 0;
        for (const mnt_pkg_item_t &it : items) {
            if (it.entry_type == "pack") pack_count++;
            else pkg_count++;
        }

        const char *codec_status = "native";
        if (m.native_kind == "eternal" || m.native_kind == "darkages") {
            codec_status = has_oodle ? "oodle_ready" : "oodle_missing";
        } else if (m.native_kind == "codwaw") {
            codec_status = "iwd_native";
        }

        if (i > 0) js.putc_raw(',');
        js.puts_raw("{\"id\":"); js.put_json_str(m.id.c_str());
        js.puts_raw(",\"title\":"); js.put_json_str(m.title.c_str());
        js.puts_raw(",\"engine\":"); js.put_json_str(m.engine.c_str());
        js.puts_raw(",\"native_kind\":"); js.put_json_str(m.native_kind.c_str());
        js.puts_raw(",\"description\":"); js.put_json_str(m.description.c_str());
        js.appendf(",\"has_manifest\":%s,\"installed\":%s,\"supports_ui_catalog\":%s",
                   m.has_manifest ? "true" : "false",
                   installed ? "true" : "false",
                   m.supports_ui_catalog ? "true" : "false");
        js.puts_raw(",\"resolved_root\":"); js.put_json_str(install_root.c_str());
        js.puts_raw(",\"resolved_via\":"); js.put_json_str(src_kind.c_str());
        js.puts_raw(",\"codec_status\":"); js.put_json_str(codec_status);
        js.appendf(",\"package_count\":%d,\"pack_count\":%d", pkg_count, pack_count);
        js.puts_raw(",\"aliases\":[");
        for (size_t a = 0; a < m.aliases.size(); ++a) {
            if (a > 0) js.putc_raw(',');
            js.put_json_str(m.aliases[a].c_str());
        }
        js.puts_raw("]}");
    }

    js.puts_raw("]}");
    if (out_json) *out_json = js.detach_malloc();
    return 1;
}

extern "C" int df_mount_list_packages(const char *mounts_dir, const char *mount_id_or_null,
                                      char **out_json, df_diag_list_t *diags)
{
    (void)diags;
    if (out_json) *out_json = NULL;

    std::string resolved_mdir;
    std::vector<df_mount_desc_t> mounts;
    mnt_load_registry(mounts_dir, &resolved_mdir, &mounts);

    std::vector<mnt_pkg_item_t> all_items;
    for (const df_mount_desc_t &m : mounts) {
        if (mount_id_or_null && mount_id_or_null[0] && !mnt_match_id_or_alias(m, mount_id_or_null)) continue;
        mnt_collect_packages_for_mount(m, &all_items);
    }

    imp_strbuf_t js;
    js.puts_raw("{\"ok\":true,\"command\":\"mount\",\"op\":\"packages\",\"mount\":");
    js.put_json_str(mount_id_or_null ? mount_id_or_null : "");
    js.appendf(",\"count\":%zu,\"items\":[", all_items.size());
    for (size_t i = 0; i < all_items.size(); ++i) {
        const mnt_pkg_item_t &it = all_items[i];
        if (i > 0) js.putc_raw(',');
        js.puts_raw("{\"mount\":"); js.put_json_str(it.mount_id.c_str());
        js.puts_raw(",\"type\":"); js.put_json_str(it.entry_type.c_str());
        js.puts_raw(",\"id\":"); js.put_json_str(it.id.c_str());
        js.puts_raw(",\"name\":"); js.put_json_str(it.name.c_str());
        js.puts_raw(",\"kind\":"); js.put_json_str(it.kind.c_str());
        js.puts_raw(",\"path\":"); js.put_json_str(it.rel_path.c_str());
        js.putc_raw('}');
    }
    js.puts_raw("]}");
    if (out_json) *out_json = js.detach_malloc();
    return 1;
}

extern "C" int df_mount_catalog(df_core_ctx_t *core, const char *mounts_dir,
                                const char *id_or_alias, const char *source_root,
                                int ui_only, const char *ui_category, const char *filter,
                                char **out_json, df_diag_list_t *diags)
{
    std::string resolved_mdir;
    std::vector<df_mount_desc_t> mounts;
    mnt_load_registry(mounts_dir, &resolved_mdir, &mounts);

    std::string game_kind = df_mount_native_kind(id_or_alias);
    std::string eff_root = (source_root && source_root[0]) ? source_root : "";
    for (const df_mount_desc_t &m : mounts) {
        if (mnt_match_id_or_alias(m, id_or_alias)) {
            if (!m.native_kind.empty()) game_kind = m.native_kind;
            if (eff_root.empty()) {
                std::map<std::string, std::string> local_kv;
                mnt_load_local_paths(resolved_mdir, &local_kv);
                df_detected_games_t det;
                memset(&det, 0, sizeof(det));
                df_import_detect_installs(&det);
                eff_root = mnt_resolve_install_root(m, det, local_kv, NULL, NULL);
            }
            break;
        }
    }
    if (game_kind.empty()) {
        df_diag_add(diags, 0, DF_SEV_ERROR, "DF_MOUNT_UNKNOWN", id_or_alias ? id_or_alias : "", 0,
                    "Unknown game mount id or alias.");
        return 0;
    }
    if (ui_only) {
        return df_import_list_ui_catalog(core, game_kind.c_str(),
                                         eff_root.empty() ? NULL : eff_root.c_str(),
                                         ui_category, filter, out_json, diags);
    }
    return df_import_list_assets(core, game_kind.c_str(),
                                 eff_root.empty() ? NULL : eff_root.c_str(),
                                 filter, out_json, diags);
}

extern "C" int df_mount_import(df_core_ctx_t *core, const char *mounts_dir,
                               const char *id_or_alias, const char *source_root,
                               const char *asset_spec, const char *into_mod_dir,
                               const char *as_name, df_import_report_t *out_report,
                               df_diag_list_t *diags)
{
    std::string resolved_mdir;
    std::vector<df_mount_desc_t> mounts;
    mnt_load_registry(mounts_dir, &resolved_mdir, &mounts);

    std::string game_kind = df_mount_native_kind(id_or_alias);
    std::string eff_root = (source_root && source_root[0]) ? source_root : "";
    for (const df_mount_desc_t &m : mounts) {
        if (mnt_match_id_or_alias(m, id_or_alias)) {
            if (!m.native_kind.empty()) game_kind = m.native_kind;
            if (eff_root.empty()) {
                std::map<std::string, std::string> local_kv;
                mnt_load_local_paths(resolved_mdir, &local_kv);
                df_detected_games_t det;
                memset(&det, 0, sizeof(det));
                df_import_detect_installs(&det);
                eff_root = mnt_resolve_install_root(m, det, local_kv, NULL, NULL);
            }
            break;
        }
    }
    if (game_kind.empty()) {
        df_diag_add(diags, 0, DF_SEV_ERROR, "DF_MOUNT_UNKNOWN", id_or_alias ? id_or_alias : "", 0,
                    "Unknown game mount id or alias.");
        return 0;
    }

    df_import_req_t req;
    memset(&req, 0, sizeof(req));
    req.game_kind = game_kind.c_str();
    req.source_root = eff_root.empty() ? NULL : eff_root.c_str();
    req.asset_spec = asset_spec;
    req.into_mod_dir = into_mod_dir;
    req.as_name = as_name;
    return df_import_asset(core, &req, out_report, diags);
}

static std::string mnt_find_python(const std::string &mounts_dir)
{
    char env_buf[1024];
    if (GetEnvironmentVariableA("DOOMFORGE_PYTHON", env_buf, (DWORD)sizeof(env_buf)) > 0 && imp_file_exists(env_buf)) {
        return env_buf;
    }
    if (!mounts_dir.empty()) {
        std::string root = imp_parent_dir(mounts_dir);
        std::string local_venv = imp_join_path(root, ".venv\\Scripts\\python.exe");
        if (imp_file_exists(local_venv)) return local_venv;
        std::string sib_venv = imp_join_path(imp_parent_dir(root), "snaphak-re\\.venv\\Scripts\\python.exe");
        if (imp_file_exists(sib_venv)) return sib_venv;
    }
    return "python.exe";
}

extern "C" int df_mount_build_package(df_core_ctx_t *core, const char *mounts_dir,
                                      const char *id_or_alias, const char *target,
                                      const char *out_mod_dir, int editor_preview,
                                      int run_audit, char **out_json, df_diag_list_t *diags)
{
    if (out_json) *out_json = NULL;
    std::string resolved_mdir;
    std::vector<df_mount_desc_t> mounts;
    mnt_load_registry(mounts_dir, &resolved_mdir, &mounts);

    if (resolved_mdir.empty() || !imp_dir_exists(resolved_mdir)) {
        df_diag_add(diags, 0, DF_SEV_ERROR, "DF_MOUNT_NO_DIR", "", 0,
                    "No mounts/ directory found next to doomforge.exe or the workspace.");
        return 0;
    }
    if (!target || !target[0]) {
        df_diag_add(diags, 0, DF_SEV_ERROR, "DF_MOUNT_MISSING_TARGET", "", 0,
                    "doomforge mount build requires a package or pack target id.");
        return 0;
    }

    std::string canon = (id_or_alias && id_or_alias[0]) ? id_or_alias : "";
    for (const df_mount_desc_t &m : mounts) {
        if (mnt_match_id_or_alias(m, id_or_alias)) {
            canon = m.id;
            break;
        }
    }

    std::string repo_root = imp_parent_dir(resolved_mdir);
    std::string py = mnt_find_python(resolved_mdir);
    std::string cmd = "\"" + py + "\" -m mounts emit \"" + target + "\"";
    if (out_mod_dir && out_mod_dir[0]) cmd += " --out \"" + std::string(out_mod_dir) + "\"";
    if (editor_preview) cmd += " --editor-preview";

    STARTUPINFOA si;
    PROCESS_INFORMATION pi;
    memset(&si, 0, sizeof(si));
    memset(&pi, 0, sizeof(pi));
    si.cb = sizeof(si);

    std::vector<char> cmd_mut(cmd.begin(), cmd.end());
    cmd_mut.push_back('\0');
    BOOL launched = CreateProcessA(NULL, cmd_mut.data(), NULL, NULL, FALSE,
                                   CREATE_NO_WINDOW, NULL,
                                   repo_root.empty() ? NULL : repo_root.c_str(),
                                   &si, &pi);
    DWORD exit_code = 1;
    if (!launched) {
        df_diag_add(diags, 0, DF_SEV_ERROR, "DF_MOUNT_PY_LAUNCH_FAILED", py.c_str(), 0,
                    "Could not launch Python runtime to execute mount recipe builder.");
        return 0;
    }
    WaitForSingleObject(pi.hProcess, INFINITE);
    GetExitCodeProcess(pi.hProcess, &exit_code);
    CloseHandle(pi.hThread);
    CloseHandle(pi.hProcess);

    int ok = (exit_code == 0);
    int audit_ran = 0, audit_ok = 1;
    int sim_ran = 0, sim_ok = 1;
    std::string eff_out = (out_mod_dir && out_mod_dir[0]) ? out_mod_dir : imp_join_path(repo_root, std::string(".local\\mods\\") + target);

    if (ok && run_audit && imp_dir_exists(eff_out)) {
        df_audit_opts_t aopts;
        df_audit_report_t arep;
        memset(&aopts, 0, sizeof(aopts));
        memset(&arep, 0, sizeof(arep));
        aopts.check_coop = 1;
        audit_ran = 1;
        audit_ok = df_audit_mod(core, eff_out.c_str(), &aopts, &arep, diags) ? (arep.passed != 0) : 0;
        ok = ok && audit_ok;

        if (ok) {
            df_sim_opts_t sopts;
            df_sim_report_t srep;
            memset(&sopts, 0, sizeof(sopts));
            memset(&srep, 0, sizeof(srep));
            sopts.coop_peers = 2;
            sopts.ticks = 120;
            sim_ran = 1;
            sim_ok = df_sim_mod(core, eff_out.c_str(), &sopts, &srep, diags) ? (srep.passed != 0) : 0;
            ok = ok && sim_ok;
        }
    }

    imp_strbuf_t js;
    js.puts_raw("{\"ok\":"); js.puts_raw(ok ? "true" : "false");
    js.puts_raw(",\"command\":\"mount\",\"op\":\"build\",\"mount\":"); js.put_json_str(canon.c_str());
    js.puts_raw(",\"target\":"); js.put_json_str(target);
    js.puts_raw(",\"out_mod_dir\":"); js.put_json_str(eff_out.c_str());
    js.appendf(",\"exit_code\":%lu,\"audit_ran\":%s,\"audit_ok\":%s,\"sim_ran\":%s,\"sim_ok\":%s}",
               (unsigned long)exit_code,
               audit_ran ? "true" : "false", audit_ok ? "true" : "false",
               sim_ran ? "true" : "false", sim_ok ? "true" : "false");
    if (out_json) *out_json = js.detach_malloc();
    return ok ? 1 : 0;
}
