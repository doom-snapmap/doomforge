/* imp_detect_zip.cpp -- Local Steam libraryfolders.vdf + appmanifest_<appid>.acf
 * + env override game auto-discovery (DOOM 2016, Eternal, Dark Ages, DOOM 3, CoD:WaW)
 * and clean-room ZIP (.pk4 / .iwd) central-directory + store/deflate VFS reader.
 */
#define _CRT_SECURE_NO_WARNINGS
#define WIN32_LEAN_AND_MEAN
#include <windows.h>

#define MINIZ_HEADER_FILE_ONLY
#include "tinyexr/miniz.h"

#include "imp_internal.h"

#include <algorithm>
#include <cctype>
#include <cstdio>
#include <cstdlib>
#include <cstring>

/* ---------------- Directory Signature Checks per Game ---------------- */

static bool dir_has_file_with_ext(const std::string &dir_path, const char *ext_ci)
{
    if (!imp_dir_exists(dir_path)) return false;
    std::string pat = imp_win_slashes(dir_path) + "\\*";
    WIN32_FIND_DATAA fd;
    HANDLE h = FindFirstFileExA(pat.c_str(), FindExInfoBasic, &fd, FindExSearchNameMatch, NULL, 0);
    if (h == INVALID_HANDLE_VALUE) return false;
    bool found = false;
    do {
        if ((fd.dwFileAttributes & FILE_ATTRIBUTE_DIRECTORY) == 0) {
            if (imp_ends_with_ci(fd.cFileName, ext_ci)) {
                found = true;
                break;
            }
        }
    } while (FindNextFileA(h, &fd));
    FindClose(h);
    return found;
}

static bool verify_doom2016_root(const std::string &root)
{
    if (!imp_dir_exists(root)) return false;
    return imp_file_exists(imp_join_path(root, "base\\gameresources.index")) ||
           imp_file_exists(imp_join_path(root, "base\\gameresources.pindex")) ||
           imp_file_exists(imp_join_path(root, "DOOMx64.exe")) ||
           imp_file_exists(imp_join_path(root, "DOOMx64vk.exe")) ||
           imp_dir_exists(imp_join_path(root, "base"));
}

static bool verify_eternal_root(const std::string &root)
{
    if (!imp_dir_exists(root)) return false;
    return imp_file_exists(imp_join_path(root, "DOOMEternalx64vk.exe")) ||
           imp_dir_exists(imp_join_path(root, "base")) ||
           dir_has_file_with_ext(root, ".resources") ||
           dir_has_file_with_ext(imp_join_path(root, "base"), ".resources");
}

static bool verify_darkages_root(const std::string &root)
{
    if (!imp_dir_exists(root)) return false;
    return imp_file_exists(imp_join_path(root, "DOOMTheDarkAges.exe")) ||
           imp_file_exists(imp_join_path(root, "packagemapspec.json")) ||
           imp_file_exists(imp_join_path(root, "base\\packagemapspec.json")) ||
           imp_dir_exists(imp_join_path(root, "base")) ||
           dir_has_file_with_ext(root, ".resources");
}

static bool verify_doom3_root(const std::string &root)
{
    if (!imp_dir_exists(root)) return false;
    return imp_file_exists(imp_join_path(root, "Doom3BFG.exe")) ||
           imp_file_exists(imp_join_path(root, "DOOM3.exe")) ||
           imp_dir_exists(imp_join_path(root, "base")) ||
           dir_has_file_with_ext(root, ".pk4") ||
           dir_has_file_with_ext(imp_join_path(root, "base"), ".pk4");
}

static bool verify_codwaw_root(const std::string &root)
{
    if (!imp_dir_exists(root)) return false;
    return imp_file_exists(imp_join_path(root, "CoDWaW.exe")) ||
           imp_file_exists(imp_join_path(root, "CoDWaWmp.exe")) ||
           imp_dir_exists(imp_join_path(root, "main")) ||
           imp_dir_exists(imp_join_path(root, "raw")) ||
           dir_has_file_with_ext(root, ".iwd") ||
           dir_has_file_with_ext(imp_join_path(root, "main"), ".iwd");
}

/* ---------------- Valve KeyValues (.vdf / .acf) Helpers ---------------- */

static std::string unescape_vdf_str(const std::string &raw)
{
    std::string out;
    out.reserve(raw.size());
    for (size_t i = 0; i < raw.size(); ++i) {
        if (raw[i] == '\\' && i + 1u < raw.size()) {
            char nx = raw[++i];
            if (nx == 'n') out.push_back('\n');
            else if (nx == 't') out.push_back('\t');
            else out.push_back(nx);
        } else {
            out.push_back(raw[i]);
        }
    }
    return out;
}

static void parse_vdf_tokens(const std::string &text, std::vector<std::string> *out_tokens)
{
    out_tokens->clear();
    size_t i = 0, n = text.size();
    while (i < n) {
        unsigned char c = (unsigned char)text[i];
        if (isspace(c)) { ++i; continue; }
        if (c == '/' && i + 1u < n && text[i + 1u] == '/') {
            i += 2u;
            while (i < n && text[i] != '\n') ++i;
            continue;
        }
        if (c == '{' || c == '}') {
            out_tokens->push_back(std::string(1u, (char)c));
            ++i;
            continue;
        }
        if (c == '"') {
            ++i;
            std::string raw;
            while (i < n) {
                if (text[i] == '\\' && i + 1u < n) {
                    raw.push_back(text[i]);
                    raw.push_back(text[i + 1u]);
                    i += 2u;
                    continue;
                }
                if (text[i] == '"') { ++i; break; }
                raw.push_back(text[i++]);
            }
            out_tokens->push_back(unescape_vdf_str(raw));
            continue;
        }
        size_t s = i;
        while (i < n && !isspace((unsigned char)text[i]) && text[i] != '{' && text[i] != '}' && text[i] != '"') {
            ++i;
        }
        out_tokens->push_back(text.substr(s, i - s));
    }
}

static void add_unique_dir(std::vector<std::string> *dirs, const std::string &cand)
{
    if (cand.empty()) return;
    std::string w = imp_win_slashes(cand);
    if (!imp_dir_exists(w)) return;
    for (size_t i = 0; i < dirs->size(); ++i) {
        if (_stricmp((*dirs)[i].c_str(), w.c_str()) == 0) return;
    }
    dirs->push_back(w);
}

static void parse_libraryfolders_vdf(const std::string &vdf_path, std::vector<std::string> *lib_dirs)
{
    std::string text;
    if (!imp_read_file_text(vdf_path, &text)) return;
    std::vector<std::string> toks;
    parse_vdf_tokens(text, &toks);
    for (size_t i = 0; i + 1u < toks.size(); ++i) {
        const std::string &k = toks[i];
        const std::string &v = toks[i + 1u];
        if (v == "{" || v == "}" || k == "{" || k == "}") continue;
        if (_stricmp(k.c_str(), "path") == 0) {
            add_unique_dir(lib_dirs, v);
            ++i;
        } else {
            /* Legacy Steam VDF format: "1" "D:\\SteamLibrary" */
            bool all_digits = !k.empty();
            for (size_t d = 0; d < k.size(); ++d) {
                if (!isdigit((unsigned char)k[d])) { all_digits = false; break; }
            }
            if (all_digits && v.size() >= 3u && (v[1] == ':' || v[0] == '/')) {
                add_unique_dir(lib_dirs, v);
                ++i;
            }
        }
    }
}

static bool resolve_appmanifest_installdir(const std::string &lib_dir, unsigned appid, std::string *out_dir)
{
    char acf_rel[128];
    snprintf(acf_rel, sizeof(acf_rel), "steamapps\\appmanifest_%u.acf", appid);
    std::string acf_path = imp_join_path(lib_dir, acf_rel);
    std::string text;
    if (!imp_read_file_text(acf_path, &text)) return false;
    std::vector<std::string> toks;
    parse_vdf_tokens(text, &toks);
    for (size_t i = 0; i + 1u < toks.size(); ++i) {
        if (_stricmp(toks[i].c_str(), "installdir") == 0 && toks[i + 1u] != "{" && toks[i + 1u] != "}") {
            *out_dir = imp_join_path(lib_dir, std::string("steamapps\\common\\") + toks[i + 1u]);
            return true;
        }
    }
    return false;
}

static void query_reg_steam_dir(HKEY root_key, const char *subkey, const char *val_name,
                                std::vector<std::string> *steam_roots)
{
    char buf[1024] = { 0 };
    DWORD sz = sizeof(buf) - 1u;
    if (RegGetValueA(root_key, subkey, val_name, RRF_RT_REG_SZ, NULL, buf, &sz) == ERROR_SUCCESS && buf[0]) {
        add_unique_dir(steam_roots, buf);
    }
}

static bool get_env_dir(const char *env_name, std::string *out_dir)
{
    char buf[1024] = { 0 };
    DWORD n = GetEnvironmentVariableA(env_name, buf, (DWORD)sizeof(buf));
    if (n > 0 && n < sizeof(buf) && buf[0]) {
        *out_dir = imp_win_slashes(buf);
        return true;
    }
    return false;
}

extern "C" void df_import_detect_installs(df_detected_games_t *out_games)
{
    if (!out_games) return;
    memset(out_games, 0, sizeof(*out_games));

    std::string env_dir;
    /* 1. Explicit environment variable overrides (highest priority) */
    if ((get_env_dir("DOOM_ROOT", &env_dir) || get_env_dir("SNAPMAPPLUS_DOOM_ROOT", &env_dir)) &&
        verify_doom2016_root(env_dir)) {
        strncpy_s(out_games->doom2016_root, sizeof(out_games->doom2016_root), env_dir.c_str(), _TRUNCATE);
    }
    if (get_env_dir("ETERNAL_ROOT", &env_dir) && verify_eternal_root(env_dir)) {
        strncpy_s(out_games->eternal_root, sizeof(out_games->eternal_root), env_dir.c_str(), _TRUNCATE);
    }
    if (get_env_dir("DARKAGES_ROOT", &env_dir) && verify_darkages_root(env_dir)) {
        strncpy_s(out_games->darkages_root, sizeof(out_games->darkages_root), env_dir.c_str(), _TRUNCATE);
    }
    if (get_env_dir("DOOM3_ROOT", &env_dir) && verify_doom3_root(env_dir)) {
        strncpy_s(out_games->doom3_root, sizeof(out_games->doom3_root), env_dir.c_str(), _TRUNCATE);
    }
    if (get_env_dir("CODWAW_ROOT", &env_dir) && verify_codwaw_root(env_dir)) {
        strncpy_s(out_games->codwaw_root, sizeof(out_games->codwaw_root), env_dir.c_str(), _TRUNCATE);
    }

    /* 2. Discover Steam roots via DF_STEAM_ROOT/STEAM_ROOT, Windows Registry, and standard paths */
    std::vector<std::string> steam_roots;
    if (get_env_dir("DF_STEAM_ROOT", &env_dir)) add_unique_dir(&steam_roots, env_dir);
    if (get_env_dir("STEAM_ROOT", &env_dir)) add_unique_dir(&steam_roots, env_dir);

    /* If DF_STEAM_ROOT is NOT forcing hermetic test isolation, also query system Steam roots */
    bool hermetic_steam_only = false;
    {
        char herm[32] = { 0 };
        if (GetEnvironmentVariableA("DF_STEAM_HERMETIC", herm, sizeof(herm)) > 0 && herm[0] == '1') {
            hermetic_steam_only = true;
        }
    }
    if (!hermetic_steam_only) {
        query_reg_steam_dir(HKEY_CURRENT_USER,  "Software\\Valve\\Steam", "SteamPath", &steam_roots);
        query_reg_steam_dir(HKEY_CURRENT_USER,  "Software\\Valve\\Steam", "InstallPath", &steam_roots);
        query_reg_steam_dir(HKEY_LOCAL_MACHINE, "SOFTWARE\\WOW6432Node\\Valve\\Steam", "InstallPath", &steam_roots);
        query_reg_steam_dir(HKEY_LOCAL_MACHINE, "SOFTWARE\\Valve\\Steam", "InstallPath", &steam_roots);
        add_unique_dir(&steam_roots, "C:\\Program Files (x86)\\Steam");
        add_unique_dir(&steam_roots, "C:\\Program Files\\Steam");
    }

    std::vector<std::string> lib_dirs;
    for (size_t i = 0; i < steam_roots.size(); ++i) {
        add_unique_dir(&lib_dirs, steam_roots[i]);
        parse_libraryfolders_vdf(imp_join_path(steam_roots[i], "steamapps\\libraryfolders.vdf"), &lib_dirs);
        parse_libraryfolders_vdf(imp_join_path(steam_roots[i], "config\\libraryfolders.vdf"), &lib_dirs);
    }
    if (!hermetic_steam_only) {
        static const char *const k_drive_libs[] = {
            "C:\\SteamLibrary", "D:\\SteamLibrary", "E:\\SteamLibrary", "F:\\SteamLibrary", "G:\\SteamLibrary"
        };
        for (size_t i = 0; i < sizeof(k_drive_libs) / sizeof(k_drive_libs[0]); ++i) {
            add_unique_dir(&lib_dirs, k_drive_libs[i]);
        }
    }

    /* 3. Resolve appmanifest_<appid>.acf + common/<installdir> across every Steam library folder */
    for (size_t i = 0; i < lib_dirs.size(); ++i) {
        const std::string &lib = lib_dirs[i];
        std::string cand;

        if (!out_games->doom2016_root[0]) {
            if ((resolve_appmanifest_installdir(lib, 379720u, &cand) && verify_doom2016_root(cand)) ||
                verify_doom2016_root(cand = imp_join_path(lib, "steamapps\\common\\DOOM"))) {
                strncpy_s(out_games->doom2016_root, sizeof(out_games->doom2016_root), cand.c_str(), _TRUNCATE);
            }
        }
        if (!out_games->eternal_root[0]) {
            if ((resolve_appmanifest_installdir(lib, 782330u, &cand) && verify_eternal_root(cand)) ||
                verify_eternal_root(cand = imp_join_path(lib, "steamapps\\common\\DOOMEternal"))) {
                strncpy_s(out_games->eternal_root, sizeof(out_games->eternal_root), cand.c_str(), _TRUNCATE);
            }
        }
        if (!out_games->darkages_root[0]) {
            if ((resolve_appmanifest_installdir(lib, 3017860u, &cand) && verify_darkages_root(cand)) ||
                verify_darkages_root(cand = imp_join_path(lib, "steamapps\\common\\DOOMTheDarkAges")) ||
                verify_darkages_root(cand = imp_join_path(lib, "steamapps\\common\\DOOM The Dark Ages"))) {
                strncpy_s(out_games->darkages_root, sizeof(out_games->darkages_root), cand.c_str(), _TRUNCATE);
            }
        }
        if (!out_games->doom3_root[0]) {
            if ((resolve_appmanifest_installdir(lib, 208200u, &cand) && verify_doom3_root(cand)) ||
                (resolve_appmanifest_installdir(lib, 9050u, &cand) && verify_doom3_root(cand)) ||
                verify_doom3_root(cand = imp_join_path(lib, "steamapps\\common\\DOOM 3 BFG Edition")) ||
                verify_doom3_root(cand = imp_join_path(lib, "steamapps\\common\\Doom 3"))) {
                strncpy_s(out_games->doom3_root, sizeof(out_games->doom3_root), cand.c_str(), _TRUNCATE);
            }
        }
        if (!out_games->codwaw_root[0]) {
            if ((resolve_appmanifest_installdir(lib, 10090u, &cand) && verify_codwaw_root(cand)) ||
                verify_codwaw_root(cand = imp_join_path(lib, "steamapps\\common\\Call of Duty World at War"))) {
                strncpy_s(out_games->codwaw_root, sizeof(out_games->codwaw_root), cand.c_str(), _TRUNCATE);
            }
        }
    }

    if (!hermetic_steam_only && !out_games->doom2016_root[0]) {
        df_core_auto_detect_doom(out_games->doom2016_root, sizeof(out_games->doom2016_root));
    }
}

/* ---------------- Clean-Room ZIP (.pk4 / .iwd) Central Directory Reader ---------------- */

static uint16_t rd_u16_le(const uint8_t *p)
{
    return (uint16_t)p[0] | ((uint16_t)p[1] << 8);
}

static uint32_t rd_u32_le(const uint8_t *p)
{
    return (uint32_t)p[0] | ((uint32_t)p[1] << 8) | ((uint32_t)p[2] << 16) | ((uint32_t)p[3] << 24);
}

static void upsert_vfs_entry(std::vector<imp_vfs_entry_t> *entries, const imp_vfs_entry_t &ent)
{
    for (size_t i = 0; i < entries->size(); ++i) {
        if (_stricmp((*entries)[i].vpath.c_str(), ent.vpath.c_str()) == 0) {
            (*entries)[i] = ent;
            return;
        }
    }
    entries->push_back(ent);
}

static bool index_single_zip_archive(const std::string &zip_path, size_t archive_idx,
                                     std::vector<imp_vfs_entry_t> *entries, df_diag_list_t *diags)
{
    FILE *f = fopen(imp_win_slashes(zip_path).c_str(), "rb");
    if (!f) {
        df_diag_add(diags, 0, DF_SEV_ERROR, "DF_IMPORT_ZIP_OPEN_FAILED", zip_path.c_str(), 0,
                    "Failed to open ZIP archive container.");
        return false;
    }
    if (_fseeki64(f, 0, SEEK_END) != 0) { fclose(f); return false; }
    int64_t fsz = _ftelli64(f);
    if (fsz < 22) {
        fclose(f);
        df_diag_add(diags, 0, DF_SEV_ERROR, "DF_IMPORT_ZIP_TRUNCATED", zip_path.c_str(), 0,
                    "Archive is smaller than 22-byte ZIP EOCD header.");
        return false;
    }

    int64_t tail_len = (fsz < 65557) ? fsz : 65557;
    std::vector<uint8_t> tail((size_t)tail_len);
    _fseeki64(f, fsz - tail_len, SEEK_SET);
    if (fread(tail.data(), 1, (size_t)tail_len, f) != (size_t)tail_len) {
        fclose(f);
        return false;
    }

    int64_t eocd_pos = -1;
    for (int64_t p = tail_len - 22; p >= 0; --p) {
        if (rd_u32_le(&tail[(size_t)p]) == 0x06054B50u) {
            eocd_pos = p;
            break;
        }
    }
    if (eocd_pos < 0) {
        fclose(f);
        df_diag_add(diags, 0, DF_SEV_ERROR, "DF_IMPORT_ZIP_NO_EOCD", zip_path.c_str(), 0,
                    "Missing ZIP End-of-Central-Directory signature (0x06054B50).");
        return false;
    }

    const uint8_t *eocd = &tail[(size_t)eocd_pos];
    uint16_t cd_entries = rd_u16_le(eocd + 10);
    uint32_t cd_size    = rd_u32_le(eocd + 12);
    uint32_t cd_offset  = rd_u32_le(eocd + 16);
    if ((int64_t)cd_offset + (int64_t)cd_size > fsz) {
        fclose(f);
        df_diag_add(diags, 0, DF_SEV_ERROR, "DF_IMPORT_ZIP_BAD_CD", zip_path.c_str(), 0,
                    "ZIP Central Directory extends past end of file.");
        return false;
    }

    std::vector<uint8_t> cd(cd_size);
    _fseeki64(f, (int64_t)cd_offset, SEEK_SET);
    if (cd_size > 0 && fread(cd.data(), 1, cd_size, f) != cd_size) {
        fclose(f);
        return false;
    }
    fclose(f);

    std::string arc_base = imp_norm_slashes(zip_path);
    size_t sl = arc_base.find_last_of('/');
    if (sl != std::string::npos) arc_base = arc_base.substr(sl + 1u);

    size_t at = 0;
    for (uint16_t i = 0; i < cd_entries && at + 46u <= cd.size(); ++i) {
        const uint8_t *hdr = &cd[at];
        if (rd_u32_le(hdr) != 0x02014B50u) break;
        uint16_t method    = rd_u16_le(hdr + 10);
        uint32_t crc32     = rd_u32_le(hdr + 16);
        uint32_t comp_sz   = rd_u32_le(hdr + 20);
        uint32_t uncomp_sz = rd_u32_le(hdr + 24);
        uint16_t fn_len    = rd_u16_le(hdr + 28);
        uint16_t ex_len    = rd_u16_le(hdr + 30);
        uint16_t cm_len    = rd_u16_le(hdr + 32);
        uint32_t lhdr_off  = rd_u32_le(hdr + 42);

        if (at + 46u + fn_len > cd.size()) break;
        std::string name((const char *)(hdr + 46u), fn_len);
        at += 46u + (size_t)fn_len + (size_t)ex_len + (size_t)cm_len;

        name = imp_norm_slashes(name);
        while (!name.empty() && name.front() == '/') name.erase(name.begin());
        if (name.empty() || name.back() == '/') continue;

        imp_vfs_entry_t ent;
        ent.vpath = name;
        ent.archive_name = arc_base;
        ent.data_offset = lhdr_off;
        ent.comp_size = comp_sz;
        ent.uncomp_size = uncomp_sz;
        ent.comp_method = method;
        ent.crc32 = crc32;
        ent.archive_index = archive_idx;
        upsert_vfs_entry(entries, ent);
    }
    return true;
}

static void collect_archives_in_dir(const std::string &dir_path, const char *ext_filter,
                                    std::vector<std::string> *out_arcs)
{
    if (!imp_dir_exists(dir_path)) return;
    std::string pat = imp_win_slashes(dir_path) + "\\*";
    WIN32_FIND_DATAA fd;
    HANDLE h = FindFirstFileExA(pat.c_str(), FindExInfoBasic, &fd, FindExSearchNameMatch, NULL, 0);
    if (h == INVALID_HANDLE_VALUE) return;
    std::vector<std::string> local_hits;
    do {
        if ((fd.dwFileAttributes & FILE_ATTRIBUTE_DIRECTORY) == 0) {
            if (!ext_filter || !ext_filter[0] || imp_ends_with_ci(fd.cFileName, ext_filter)) {
                local_hits.push_back(imp_join_path(dir_path, fd.cFileName));
            }
        }
    } while (FindNextFileA(h, &fd));
    FindClose(h);
    std::sort(local_hits.begin(), local_hits.end());
    for (size_t i = 0; i < local_hits.size(); ++i) out_arcs->push_back(local_hits[i]);
}

static void overlay_loose_dir(const std::string &dir_path, const char *ext_exclude,
                              std::vector<imp_vfs_entry_t> *entries)
{
    if (!imp_dir_exists(dir_path)) return;
    std::vector<std::string> rels;
    imp_walk_files_recursive(dir_path, &rels);
    for (size_t i = 0; i < rels.size(); ++i) {
        if (ext_exclude && ext_exclude[0] && imp_ends_with_ci(rels[i], ext_exclude)) continue;
        std::string full = imp_join_path(dir_path, rels[i]);
        WIN32_FILE_ATTRIBUTE_DATA fad;
        uint64_t sz = 0;
        if (GetFileAttributesExA(full.c_str(), GetFileExInfoStandard, &fad)) {
            sz = ((uint64_t)fad.nFileSizeHigh << 32) | (uint64_t)fad.nFileSizeLow;
        }
        imp_vfs_entry_t ent;
        ent.vpath = imp_norm_slashes(rels[i]);
        ent.archive_name = "loose";
        ent.disk_path = full;
        ent.comp_size = sz;
        ent.uncomp_size = sz;
        ent.comp_method = 0;
        upsert_vfs_entry(entries, ent);
    }
}

bool imp_zip_vfs_mount(const char *root_or_archive, const char *ext_filter,
                       const char *subdir_hint, imp_zip_vfs_t *out_vfs,
                       df_diag_list_t *diags)
{
    if (!out_vfs) return false;
    *out_vfs = imp_zip_vfs_t();
    if (!root_or_archive || !root_or_archive[0]) {
        df_diag_add(diags, 0, DF_SEV_ERROR, "DF_IMPORT_SOURCE_MISSING", "", 0,
                    "No source root or archive path found (specify --from or install via Steam).");
        return false;
    }
    out_vfs->root_path = imp_win_slashes(root_or_archive);

    if (imp_file_exists(out_vfs->root_path)) {
        out_vfs->archive_paths.push_back(out_vfs->root_path);
        return index_single_zip_archive(out_vfs->root_path, 0u, &out_vfs->entries, diags);
    }
    if (!imp_dir_exists(out_vfs->root_path)) {
        df_diag_add(diags, 0, DF_SEV_ERROR, "DF_IMPORT_SOURCE_NOT_FOUND", root_or_archive, 0,
                    "Specified source_root directory or archive file does not exist.");
        return false;
    }

    collect_archives_in_dir(out_vfs->root_path, ext_filter, &out_vfs->archive_paths);
    if (subdir_hint && subdir_hint[0]) {
        std::string sub = imp_join_path(out_vfs->root_path, subdir_hint);
        collect_archives_in_dir(sub, ext_filter, &out_vfs->archive_paths);
    }

    for (size_t i = 0; i < out_vfs->archive_paths.size(); ++i) {
        if (!index_single_zip_archive(out_vfs->archive_paths[i], i, &out_vfs->entries, diags)) {
            return false;
        }
    }

    /* Overlay loose unpacked files (highest precedence over packed archives) */
    overlay_loose_dir(out_vfs->root_path, ext_filter, &out_vfs->entries);
    if (subdir_hint && subdir_hint[0]) {
        overlay_loose_dir(imp_join_path(out_vfs->root_path, subdir_hint), ext_filter, &out_vfs->entries);
    }
    if (_stricmp(ext_filter ? ext_filter : "", ".iwd") == 0) {
        overlay_loose_dir(imp_join_path(out_vfs->root_path, "raw"), ext_filter, &out_vfs->entries);
    } else if (_stricmp(ext_filter ? ext_filter : "", ".pk4") == 0) {
        overlay_loose_dir(imp_join_path(out_vfs->root_path, "d3xp"), ext_filter, &out_vfs->entries);
    }

    std::sort(out_vfs->entries.begin(), out_vfs->entries.end(),
              [](const imp_vfs_entry_t &a, const imp_vfs_entry_t &b) {
                  return _stricmp(a.vpath.c_str(), b.vpath.c_str()) < 0;
              });
    return true;
}

const imp_vfs_entry_t *imp_zip_vfs_find(const imp_zip_vfs_t &vfs, const char *vpath)
{
    if (!vpath || !vpath[0]) return NULL;
    std::string want = imp_norm_slashes(vpath);
    while (!want.empty() && want.front() == '/') want.erase(want.begin());
    for (size_t i = 0; i < vfs.entries.size(); ++i) {
        if (_stricmp(vfs.entries[i].vpath.c_str(), want.c_str()) == 0) {
            return &vfs.entries[i];
        }
    }
    return NULL;
}

bool imp_zip_vfs_read(const imp_zip_vfs_t &vfs, const imp_vfs_entry_t &ent,
                      std::vector<uint8_t> *out_bytes, df_diag_list_t *diags)
{
    if (!out_bytes) return false;
    out_bytes->clear();

    if (!ent.disk_path.empty()) {
        return imp_read_file_bytes(ent.disk_path, out_bytes);
    }
    if (ent.archive_index >= vfs.archive_paths.size()) return false;
    const std::string &zip_path = vfs.archive_paths[ent.archive_index];

    FILE *f = fopen(imp_win_slashes(zip_path).c_str(), "rb");
    if (!f) return false;
    if (_fseeki64(f, (int64_t)ent.data_offset, SEEK_SET) != 0) { fclose(f); return false; }

    uint8_t lhdr[30];
    if (fread(lhdr, 1, 30u, f) != 30u || rd_u32_le(lhdr) != 0x04034B50u) {
        fclose(f);
        df_diag_add(diags, 0, DF_SEV_ERROR, "DF_IMPORT_ZIP_BAD_LHDR", ent.vpath.c_str(), 0,
                    "Invalid ZIP Local File Header signature (expected 0x04034B50).");
        return false;
    }
    uint16_t fn_len = rd_u16_le(lhdr + 26);
    uint16_t ex_len = rd_u16_le(lhdr + 28);
    int64_t payload_off = (int64_t)ent.data_offset + 30 + (int64_t)fn_len + (int64_t)ex_len;
    if (_fseeki64(f, payload_off, SEEK_SET) != 0) { fclose(f); return false; }

    std::vector<uint8_t> comp((size_t)ent.comp_size);
    if (ent.comp_size > 0 && fread(comp.data(), 1, (size_t)ent.comp_size, f) != (size_t)ent.comp_size) {
        fclose(f);
        return false;
    }
    fclose(f);

    if (ent.comp_method == 0u) {
        *out_bytes = std::move(comp);
    } else if (ent.comp_method == 8u) {
        out_bytes->resize((size_t)ent.uncomp_size);
        if (ent.uncomp_size > 0) {
            size_t got = tinfl_decompress_mem_to_mem(out_bytes->data(), out_bytes->size(),
                                                     comp.data(), comp.size(), 0);
            if (got == TINFL_DECOMPRESS_MEM_TO_MEM_FAILED || got != out_bytes->size()) {
                df_diag_add(diags, 0, DF_SEV_ERROR, "DF_IMPORT_ZIP_INFLATE_FAILED", ent.vpath.c_str(), 0,
                            "Failed to inflate DEFLATE entry from ZIP archive.");
                return false;
            }
        }
    } else {
        df_diag_add(diags, 0, DF_SEV_ERROR, "DF_IMPORT_ZIP_UNSUPPORTED_METHOD", ent.vpath.c_str(), 0,
                    "Unsupported ZIP compression method (only Store=0 and Deflate=8 supported).");
        return false;
    }

    if (ent.crc32 != 0u && !out_bytes->empty()) {
        mz_ulong calc = mz_crc32(MZ_CRC32_INIT, out_bytes->data(), out_bytes->size());
        if ((uint32_t)calc != ent.crc32) {
            df_diag_add(diags, 0, DF_SEV_ERROR, "DF_IMPORT_ZIP_CRC_MISMATCH", ent.vpath.c_str(), 0,
                        "CRC-32 mismatch on extracted ZIP archive entry.");
            return false;
        }
    }
    return true;
}

bool imp_zip_vfs_read_by_path(const imp_zip_vfs_t &vfs, const char *vpath,
                              std::vector<uint8_t> *out_bytes, df_diag_list_t *diags)
{
    const imp_vfs_entry_t *e = imp_zip_vfs_find(vfs, vpath);
    if (!e) return false;
    return imp_zip_vfs_read(vfs, *e, out_bytes, diags);
}
