/* imp_idcl.cpp -- Clean-room IDCL v12/v13 container reader, .streamdb index, BIM v21 image
 * decoder and runtime-loaded Oodle Kraken codec (see imp_idcl.h for provenance and policy).
 */
#define _CRT_SECURE_NO_WARNINGS
#define WIN32_LEAN_AND_MEAN
#include <windows.h>

#include "imp_idcl.h"

extern "C" {
#include "bcn.h"
}

#include <algorithm>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <mutex>

static uint16_t rd16(const uint8_t *p) { return (uint16_t)(p[0] | (p[1] << 8)); }
static uint32_t rd32(const uint8_t *p)
{
    return (uint32_t)p[0] | ((uint32_t)p[1] << 8) | ((uint32_t)p[2] << 16) | ((uint32_t)p[3] << 24);
}
static uint64_t rd64(const uint8_t *p) { return (uint64_t)rd32(p) | ((uint64_t)rd32(p + 4) << 32); }
static int32_t rdi32(const uint8_t *p) { return (int32_t)rd32(p); }

/* =========================================================================
 * Oodle Kraken codec, loaded from the user's own install at runtime
 * ========================================================================= */

typedef intptr_t(__stdcall *imp_oodle_decompress_fn)(const void *, intptr_t, void *, intptr_t, int, int, int,
                                                      void *, intptr_t, void *, void *, void *, intptr_t, int);

static std::mutex g_oodle_mu;
static HMODULE g_oodle_mod = NULL;
static imp_oodle_decompress_fn g_oodle_fn = NULL;
static imp_oodle_info_t g_oodle_info;

static bool path_is_absolute(const std::string &p)
{
    return p.size() > 2 && ((p[1] == ':' && (p[2] == '\\' || p[2] == '/')) || (p[0] == '\\' && p[1] == '\\'));
}

static bool regular_file_size(const std::string &p, uint64_t *out_size)
{
    WIN32_FILE_ATTRIBUTE_DATA fad;
    if (!GetFileAttributesExA(p.c_str(), GetFileExInfoStandard, &fad)) return false;
    if (fad.dwFileAttributes & (FILE_ATTRIBUTE_DIRECTORY | FILE_ATTRIBUTE_REPARSE_POINT)) return false;
    if (out_size) *out_size = ((uint64_t)fad.nFileSizeHigh << 32) | fad.nFileSizeLow;
    return true;
}

static bool try_load_oodle(const std::string &path, const char *source)
{
    uint64_t sz = 0;
    if (!path_is_absolute(path) || !regular_file_size(path, &sz)) return false;
    int wlen = MultiByteToWideChar(CP_UTF8, 0, path.c_str(), -1, NULL, 0);
    if (wlen <= 0) return false;
    std::wstring wpath((size_t)wlen, L'\0');
    MultiByteToWideChar(CP_UTF8, 0, path.c_str(), -1, &wpath[0], wlen);
    HMODULE mod = LoadLibraryExW(wpath.c_str(), NULL, LOAD_WITH_ALTERED_SEARCH_PATH);
    if (!mod) return false;
    FARPROC fp = GetProcAddress(mod, "OodleLZ_Decompress");
    if (!fp) {
        FreeLibrary(mod);
        return false;
    }
    g_oodle_mod = mod;
    g_oodle_fn = (imp_oodle_decompress_fn)(void *)fp;
    g_oodle_info.loaded = true;
    g_oodle_info.path = path;
    size_t sl = path.find_last_of("\\/");
    g_oodle_info.filename = (sl == std::string::npos) ? path : path.substr(sl + 1u);
    g_oodle_info.byte_size = sz;
    g_oodle_info.source = source;
    return true;
}

static void add_install_candidates(std::string p, std::vector<std::string> *out)
{
    if (p.empty()) return;
    p = imp_win_slashes(p);
    while (!p.empty() && (p.back() == '\\')) p.pop_back();
    if (imp_file_exists(p)) p = imp_win_slashes(imp_parent_dir(p));
    for (int depth = 0; depth < 4 && !p.empty(); ++depth) {
        out->push_back(imp_join_path(p, "oo2core_8_win64.dll"));
        out->push_back(imp_join_path(p, "oo2core_9_win64.dll"));
        std::string parent = imp_win_slashes(imp_parent_dir(p));
        if (parent.empty() || parent == p) break;
        p = parent;
    }
}

bool imp_oodle_acquire(const std::string &hint_root, imp_oodle_info_t *out_info, df_diag_list_t *diags)
{
    std::lock_guard<std::mutex> lock(g_oodle_mu);
    if (g_oodle_fn) {
        if (out_info) *out_info = g_oodle_info;
        return true;
    }
    static const char *const kEnv[] = { "DOOMFORGE_OODLE_LIBRARY", "OODLE_LIBRARY" };
    for (const char *ev : kEnv) {
        char buf[2048];
        DWORD n = GetEnvironmentVariableA(ev, buf, (DWORD)sizeof(buf));
        if (n > 0 && n < sizeof(buf)) {
            /* An explicit setting is authoritative: never fall back past a wrong one. */
            if (try_load_oodle(buf, ev[0] == 'D' ? "env:DOOMFORGE_OODLE_LIBRARY" : "env:OODLE_LIBRARY")) {
                if (out_info) *out_info = g_oodle_info;
                return true;
            }
            df_diag_add(diags, 0, DF_SEV_ERROR, "DF_IMPORT_OODLE_UNAVAILABLE", buf, 0,
                        "The Oodle codec named by the environment could not be loaded (it must be an absolute path "
                        "to oo2core_8_win64.dll from your own DOOM Eternal install, exporting OodleLZ_Decompress).");
            return false;
        }
    }
    std::vector<std::string> cands;
    add_install_candidates(hint_root, &cands);
    df_detected_games_t det;
    memset(&det, 0, sizeof(det));
    df_import_detect_installs(&det);
    add_install_candidates(det.eternal_root, &cands);
    for (const std::string &c : cands) {
        if (try_load_oodle(c, "install")) {
            if (out_info) *out_info = g_oodle_info;
            return true;
        }
    }
    df_diag_add(diags, 0, DF_SEV_ERROR, "DF_IMPORT_OODLE_UNAVAILABLE", hint_root.c_str(), 0,
                "This resource is Oodle-compressed. Doomforge never ships that codec: install DOOM Eternal (its folder "
                "holds oo2core_8_win64.dll) or set DOOMFORGE_OODLE_LIBRARY to that DLL from your own install.");
    return false;
}

bool imp_oodle_decode(const uint8_t *src, size_t src_len, uint8_t *dst, size_t out_len)
{
    imp_oodle_decompress_fn fn;
    {
        std::lock_guard<std::mutex> lock(g_oodle_mu);
        fn = g_oodle_fn;
    }
    if (!fn || !src || !dst || src_len == 0 || out_len == 0) return false;
    intptr_t got = fn(src, (intptr_t)src_len, dst, (intptr_t)out_len, 1, 0, 0, NULL, 0, NULL, NULL, NULL, 0, 3);
    return got == (intptr_t)out_len;
}

void imp_oodle_reset_for_tests(void)
{
    std::lock_guard<std::mutex> lock(g_oodle_mu);
    if (g_oodle_mod) FreeLibrary(g_oodle_mod);
    g_oodle_mod = NULL;
    g_oodle_fn = NULL;
    g_oodle_info = imp_oodle_info_t();
}

/* =========================================================================
 * IDCL v12 (Eternal) and v13 (Dark Ages) metadata
 *   header: u32 counts at 0x20 (entries, dependencies, dependency indexes, path indexes),
 *           u64 regions at 0x40 strings, 0x50 entries, 0x58 dependencies, 0x60 dependency
 *           indexes (path indexes follow), 0x68 data. Entries start at 0x7C (v12) / 0x70 (v13).
 *   entry (0x90): 0x18 dep first, 0x20 path tuple, 0x38 offset, 0x40 stored, 0x48 size,
 *           0x50 checksum, 0x58 timestamp (v12), 0x60 stream hash, 0x68 version, 0x70 mode,
 *           0x84 dep count.
 * ========================================================================= */

static bool read_file_range(const std::string &path, uint64_t off, size_t len, std::vector<uint8_t> *out)
{
    FILE *f = fopen(imp_win_slashes(path).c_str(), "rb");
    if (!f) return false;
    out->resize(len);
    bool ok = _fseeki64(f, (int64_t)off, SEEK_SET) == 0 && (len == 0 || fread(out->data(), 1, len, f) == len);
    fclose(f);
    return ok;
}

bool imp_idcl_parse_archive(const std::string &path, imp_idcl_archive_t *a,
                            std::vector<imp_idcl_entry_t> *rows, df_diag_list_t *diags)
{
    uint64_t fsz = 0;
    if (!regular_file_size(imp_win_slashes(path), &fsz)) {
        df_diag_add(diags, 0, DF_SEV_ERROR, "DF_IMPORT_IDCL_OPEN_FAILED", path.c_str(), 0,
                    "Failed to open IDCL .resources container.");
        return false;
    }
    std::vector<uint8_t> hdr;
    if (fsz < 0x70u || !read_file_range(path, 0, 0x80u < fsz ? 0x80u : (size_t)fsz, &hdr) ||
        memcmp(hdr.data(), "IDCL", 4u) != 0) {
        df_diag_add(diags, 0, DF_SEV_ERROR, "DF_IMPORT_IDCL_BAD_MAGIC", path.c_str(), 0,
                    "Invalid .resources container magic (expected 'IDCL').");
        return false;
    }
    uint32_t version = rd32(hdr.data() + 4u);
    if (version != 12u && version != 13u) {
        df_diag_add(diags, 0, DF_SEV_ERROR, "DF_IMPORT_IDCL_BAD_VERSION", path.c_str(), 0,
                    "Unsupported IDCL .resources version (expected v12 Eternal or v13 Dark Ages).");
        return false;
    }
    const uint64_t hsize = version == 12u ? 0x7Cu : 0x70u;
    uint32_t n_entries = rd32(hdr.data() + 0x20u), n_deps = rd32(hdr.data() + 0x24u);
    uint32_t n_dep_idx = rd32(hdr.data() + 0x28u), n_path_idx = rd32(hdr.data() + 0x2Cu);
    uint64_t strings_off = rd64(hdr.data() + 0x40u), entries_off = rd64(hdr.data() + 0x50u);
    uint64_t deps_off = rd64(hdr.data() + 0x58u), depidx_off = rd64(hdr.data() + 0x60u);
    uint64_t data_off = rd64(hdr.data() + 0x68u);
    uint64_t meta_end = depidx_off + (uint64_t)n_dep_idx * 4u + (uint64_t)n_path_idx * 8u;
    if (entries_off != hsize || entries_off + (uint64_t)n_entries * 0x90u > strings_off ||
        !(strings_off < deps_off && deps_off <= depidx_off) ||
        deps_off + (uint64_t)n_deps * 0x20u != depidx_off || meta_end > data_off || data_off > fsz ||
        meta_end > (uint64_t)0x7FFFFFFF) {
        df_diag_add(diags, 0, DF_SEV_ERROR, "DF_IMPORT_IDCL_TRUNCATED", path.c_str(), 0,
                    "IDCL metadata regions are out of order or extend beyond the file.");
        return false;
    }
    std::vector<uint8_t> meta;
    if (!read_file_range(path, 0, (size_t)meta_end, &meta)) {
        df_diag_add(diags, 0, DF_SEV_ERROR, "DF_IMPORT_IDCL_OPEN_FAILED", path.c_str(), 0,
                    "Failed to read IDCL metadata.");
        return false;
    }
    const uint8_t *b = meta.data();
    uint64_t n_strings = rd64(b + strings_off);
    uint64_t offs_start = strings_off + 8u;
    if (n_strings > (deps_off - offs_start) / 8u) {
        df_diag_add(diags, 0, DF_SEV_ERROR, "DF_IMPORT_IDCL_TRUNCATED", path.c_str(), 0,
                    "IDCL string offset table overruns the dependency table.");
        return false;
    }
    uint64_t blob_start = offs_start + n_strings * 8u;
    uint64_t blob_len = deps_off - blob_start;
    a->path = path;
    a->version = version;
    a->file_size = fsz;
    a->strings.assign((size_t)n_strings, std::string());
    for (uint64_t s = 0; s < n_strings; ++s) {
        uint64_t so = rd64(b + offs_start + s * 8u);
        uint64_t se = (s + 1u < n_strings) ? rd64(b + offs_start + (s + 1u) * 8u) : blob_len;
        if (so > blob_len || se > blob_len || se < so) continue;
        const char *sp = (const char *)(b + blob_start + so);
        a->strings[(size_t)s].assign(sp, strnlen(sp, (size_t)(se - so)));
    }
    a->dep_rows.resize((size_t)n_deps * 2u);
    for (uint32_t d = 0; d < n_deps; ++d) {
        a->dep_rows[d * 2u] = rd64(b + deps_off + (uint64_t)d * 0x20u);
        a->dep_rows[d * 2u + 1u] = rd64(b + deps_off + (uint64_t)d * 0x20u + 8u);
    }
    a->dep_index.resize(n_dep_idx);
    for (uint32_t d = 0; d < n_dep_idx; ++d) a->dep_index[d] = rd32(b + depidx_off + (uint64_t)d * 4u);
    const uint64_t path_off = depidx_off + (uint64_t)n_dep_idx * 4u;

    for (uint32_t i = 0; i < n_entries; ++i) {
        const uint8_t *row = b + entries_off + (uint64_t)i * 0x90u;
        uint64_t tuple = rd64(row + 0x20u);
        if (tuple + 1u >= n_path_idx) continue;
        uint64_t ti = rd64(b + path_off + tuple * 8u), ni = rd64(b + path_off + (tuple + 1u) * 8u);
        if (ti >= n_strings || ni >= n_strings) continue;
        imp_idcl_entry_t e;
        e.res_type = a->strings[(size_t)ti];
        e.name = a->strings[(size_t)ni];
        if (e.name.empty()) continue;
        e.row = i;
        e.dep_first = (uint32_t)rd64(row + 0x18u);
        e.data_offset = rd64(row + 0x38u);
        e.comp_size = rd64(row + 0x40u);
        e.uncomp_size = rd64(row + 0x48u);
        e.checksum = rd64(row + 0x50u);
        e.timestamp = version == 12u ? rd64(row + 0x58u) : 0u;
        e.stream_hash = rd64(row + 0x60u);
        e.res_version = rd32(row + 0x68u);
        e.comp_mode = rd16(row + 0x70u);
        e.dep_count = rd16(row + 0x84u);
        e.idcl_version = version;
        if (e.dep_first > n_dep_idx || e.dep_count > n_dep_idx - e.dep_first) e.dep_count = 0;
        if (e.comp_size > 0 && (e.data_offset < data_off || e.data_offset + e.comp_size > fsz)) continue;
        rows->push_back(e);
    }
    return true;
}

static std::string entry_key(const std::string &t, const std::string &n) { return t + "\n" + n; }

static bool has_body(const imp_idcl_entry_t &e)
{
    return !e.loose_disk_path.empty() || (e.comp_size > 0 && e.uncomp_size > 0);
}

static int family_rank(const imp_idcl_mount_t &m, const imp_idcl_entry_t &e)
{
    if (e.archive < 0) return 0;
    const std::string &rel = m.archives[(size_t)e.archive].rel;
    return imp_starts_with_ci(rel, "gameresources") ? 0 : 1;
}

static void add_entry(imp_idcl_mount_t *m, const imp_idcl_entry_t &e)
{
    std::string k = entry_key(e.res_type, e.name);
    auto it = m->by_key.find(k);
    if (it == m->by_key.end()) {
        m->by_key[k] = m->entries.size();
        m->entries.push_back(e);
        return;
    }
    imp_idcl_entry_t &cur = m->entries[it->second];
    bool nb = has_body(e), cb = has_body(cur);
    bool take = false;
    if (nb != cb) take = nb;
    else if (e.timestamp != cur.timestamp) take = e.timestamp > cur.timestamp;
    else take = family_rank(*m, e) < family_rank(*m, cur);
    if (take) cur = e;
}

static bool is_shared_archive(const std::string &rel, uint32_t version)
{
    std::string base = rel;
    size_t sl = base.find_last_of('/');
    if (sl != std::string::npos) base = base.substr(sl + 1u);
    if (version == 13u) {
        return imp_starts_with_ci(base, "common") || imp_starts_with_ci(base, "meta") ||
               imp_starts_with_ci(base, "gameresources");
    }
    return imp_starts_with_ci(base, "gameresources") ||
           imp_starts_with_ci(base, "warehouse") ||
           imp_starts_with_ci(base, "meta") ||
           imp_starts_with_ci(base, "e1m1_intro") ||
           imp_starts_with_ci(base, "e5m2_earth_patch1") ||
           imp_starts_with_ci(base, "hub") ||
           imp_starts_with_ci(base, "pvp_");
}

struct SharedMountCacheEntry {
    std::string check_path;
    uint64_t check_size = 0;
    imp_idcl_mount_t mount;
};

static std::mutex g_shared_mount_mu;
static std::unordered_map<std::string, SharedMountCacheEntry> g_shared_mounts;

bool imp_idcl_mount(const char *root_c, uint32_t expected_version, imp_idcl_scope_t scope,
                    imp_idcl_mount_t *m, df_diag_list_t *diags)
{
    *m = imp_idcl_mount_t();
    if (!root_c || !root_c[0]) {
        df_diag_add(diags, 0, DF_SEV_ERROR, "DF_IMPORT_SOURCE_MISSING", "", 0,
                    "No source root or .resources archive found.");
        return false;
    }
    std::string root = imp_win_slashes(root_c);
    while (root.size() > 3 && root.back() == '\\') root.pop_back();
    if (imp_file_exists(root) && imp_ends_with_ci(root, "packagemapspec.json")) root = imp_win_slashes(imp_parent_dir(root));
    m->root = root;

    std::string cache_key;
    if (scope == IMP_IDCL_SCOPE_SHARED) {
        cache_key = root + "#" + std::to_string(expected_version);
        std::lock_guard<std::mutex> lk(g_shared_mount_mu);
        auto it = g_shared_mounts.find(cache_key);
        if (it != g_shared_mounts.end() && !it->second.check_path.empty()) {
            uint64_t cur_sz = 0;
            if (regular_file_size(it->second.check_path, &cur_sz) && cur_sz == it->second.check_size) {
                *m = it->second.mount;
                return true;
            }
        }
    }

    if (imp_file_exists(root)) {
        m->base_dir = imp_win_slashes(imp_parent_dir(root));
        imp_idcl_archive_t a;
        std::vector<imp_idcl_entry_t> rows;
        if (!imp_idcl_parse_archive(root, &a, &rows, diags)) return false;
        if (expected_version && a.version != expected_version) {
            df_diag_add(diags, 0, DF_SEV_ERROR, "DF_IMPORT_IDCL_BAD_VERSION", root.c_str(), 0,
                        expected_version == 12u ? "Expected a DOOM Eternal IDCL v12 archive."
                                                : "Expected a DOOM: The Dark Ages IDCL v13 archive.");
            return false;
        }
        size_t sl = root.find_last_of('\\');
        a.rel = sl == std::string::npos ? root : root.substr(sl + 1u);
        m->archives.push_back(a);
        for (auto &r : rows) { r.archive = 0; add_entry(m, r); }
    } else if (imp_dir_exists(root)) {
        std::string base = imp_join_path(root, "base");
        m->base_dir = imp_dir_exists(base) ? imp_win_slashes(base) : root;
        std::vector<std::string> rels;
        imp_walk_files_recursive(m->base_dir, &rels);
        std::sort(rels.begin(), rels.end());
        std::vector<std::string> loose;
        size_t parsed = 0;
        for (const std::string &rel : rels) {
            std::string nrel = imp_norm_slashes(rel);
            if (imp_ends_with_ci(nrel, ".resources")) {
                if (scope == IMP_IDCL_SCOPE_SHARED &&
                    !is_shared_archive(nrel, expected_version ? expected_version : 12u)) {
                    continue;
                }
                std::string full = imp_join_path(m->base_dir, rel);
                imp_idcl_archive_t a;
                std::vector<imp_idcl_entry_t> rows;
                df_diag_list_t local;
                df_diag_list_init(&local);
                bool ok = imp_idcl_parse_archive(full, &a, &rows, &local);
                df_diag_list_free(&local);
                if (!ok || (expected_version && a.version != expected_version)) continue;
                ++parsed;
                a.rel = nrel;
                int ai = (int)m->archives.size();
                m->archives.push_back(a);
                for (auto &r : rows) { r.archive = ai; add_entry(m, r); }
            } else if (imp_ends_with_ci(nrel, ".streamdb")) {
                m->streamdb_paths.push_back(imp_join_path(m->base_dir, rel));
            } else if (!imp_ends_with_ci(nrel, "packagemapspec.json")) {
                loose.push_back(rel);
            }
        }
        if (parsed == 0) {
            /* A staging folder of already-loose files (no containers at all). */
            for (const std::string &rel : loose) {
                imp_idcl_entry_t e;
                e.name = imp_norm_slashes(rel);
                e.res_type = imp_filename_ext_lower(rel);
                e.loose_disk_path = imp_join_path(m->base_dir, rel);
                uint64_t sz = 0;
                regular_file_size(e.loose_disk_path, &sz);
                e.comp_size = e.uncomp_size = sz;
                add_entry(m, e);
            }
        }
        if (parsed == 0 && loose.empty()) {
            df_diag_add(diags, 0, DF_SEV_ERROR, "DF_IMPORT_IDCL_NO_ARCHIVES", root.c_str(), 0,
                        expected_version == 13u ? "No readable DOOM: The Dark Ages IDCL v13 .resources archives found."
                                                : "No readable DOOM Eternal IDCL v12 .resources archives found.");
            return false;
        }
    } else {
        df_diag_add(diags, 0, DF_SEV_ERROR, "DF_IMPORT_SOURCE_NOT_FOUND", root_c, 0,
                    "Source root directory does not exist.");
        return false;
    }
    if (scope == IMP_IDCL_SCOPE_SHARED && !m->archives.empty() && !cache_key.empty()) {
        uint64_t sz = 0;
        if (regular_file_size(m->archives[0].path, &sz)) {
            std::lock_guard<std::mutex> lk(g_shared_mount_mu);
            SharedMountCacheEntry ce;
            ce.check_path = m->archives[0].path;
            ce.check_size = sz;
            ce.mount = *m;
            g_shared_mounts[cache_key] = std::move(ce);
        }
    }
    return true;
}

const imp_idcl_entry_t *imp_idcl_find(const imp_idcl_mount_t &m, const std::string &type, const std::string &name)
{
    auto it = m.by_key.find(entry_key(type, name));
    return it == m.by_key.end() ? NULL : &m.entries[it->second];
}

bool imp_idcl_read(const imp_idcl_mount_t &m, const imp_idcl_entry_t &e, std::vector<uint8_t> *out,
                   df_diag_list_t *diags)
{
    if (!e.loose_disk_path.empty()) return imp_read_file_bytes(e.loose_disk_path, out);
    if (e.archive < 0 || (size_t)e.archive >= m.archives.size() || !has_body(e)) {
        df_diag_add(diags, 0, DF_SEV_ERROR, "DF_IMPORT_IDCL_NO_BODY", e.name.c_str(), 0,
                    "This archive lists the resource but holds no body for it.");
        return false;
    }
    if (e.comp_size > (uint64_t)0x7FFFFFFF || e.uncomp_size > (uint64_t)0x7FFFFFFF) {
        df_diag_add(diags, 0, DF_SEV_ERROR, "DF_IMPORT_IDCL_TOO_LARGE", e.name.c_str(), 0,
                    "IDCL body is larger than 2 GiB.");
        return false;
    }
    std::vector<uint8_t> stored;
    if (!read_file_range(m.archives[(size_t)e.archive].path, e.data_offset, (size_t)e.comp_size, &stored)) {
        df_diag_add(diags, 0, DF_SEV_ERROR, "DF_IMPORT_IDCL_READ_FAILED", e.name.c_str(), 0,
                    "Short read of an IDCL body.");
        return false;
    }
    if (e.comp_mode == 0u) {
        if (e.comp_size != e.uncomp_size) {
            df_diag_add(diags, 0, DF_SEV_ERROR, "DF_IMPORT_IDCL_SIZE_MISMATCH", e.name.c_str(), 0,
                        "Stored IDCL body sizes disagree.");
            return false;
        }
        *out = std::move(stored);
        return true;
    }
    if (e.comp_mode == 2u) {
        if (!imp_oodle_acquire(m.root, NULL, diags)) return false;
        out->assign((size_t)e.uncomp_size, 0);
        if (!imp_oodle_decode(stored.data(), stored.size(), out->data(), out->size())) {
            df_diag_add(diags, 0, DF_SEV_ERROR, "DF_IMPORT_IDCL_DECODE_FAILED", e.name.c_str(), 0,
                        "Oodle Kraken decoding of an IDCL body failed or returned the wrong size.");
            return false;
        }
        return true;
    }
    char msg[160];
    snprintf(msg, sizeof(msg), "IDCL body uses compression mode %u, which no id Tech 7/8 reader here decodes.",
             (unsigned)e.comp_mode);
    df_diag_add(diags, 0, DF_SEV_ERROR, "DF_IMPORT_IDCL_CODEC_UNSUPPORTED", e.name.c_str(), 0, msg);
    return false;
}

void imp_idcl_dependencies(const imp_idcl_mount_t &m, const imp_idcl_entry_t &e,
                           std::vector<std::pair<std::string, std::string>> *out)
{
    out->clear();
    if (e.archive < 0 || (size_t)e.archive >= m.archives.size()) return;
    const imp_idcl_archive_t &a = m.archives[(size_t)e.archive];
    for (uint32_t k = 0; k < e.dep_count; ++k) {
        uint32_t di = e.dep_first + k;
        if (di >= a.dep_index.size()) break;
        uint32_t row = a.dep_index[di];
        if ((size_t)row * 2u + 1u >= a.dep_rows.size()) continue;
        uint64_t ti = a.dep_rows[row * 2u], ni = a.dep_rows[row * 2u + 1u];
        if (ti >= a.strings.size() || ni >= a.strings.size()) continue;
        out->push_back(std::make_pair(a.strings[(size_t)ti], a.strings[(size_t)ni]));
    }
}

/* =========================================================================
 * .streamdb index (header 0x20: u64 magic, u32 data offset, 3 reserved, u32 count, u32 flags;
 * then count x {u64 file id, u32 offset/16, u32 stored size})
 * ========================================================================= */

static void load_streams(imp_idcl_mount_t &m)
{
    if (m.streams_loaded) return;
    m.streams_loaded = true;
    std::sort(m.streamdb_paths.begin(), m.streamdb_paths.end());
    for (size_t d = 0; d < m.streamdb_paths.size(); ++d) {
        std::vector<uint8_t> hdr;
        uint64_t fsz = 0;
        if (!regular_file_size(m.streamdb_paths[d], &fsz) || fsz < 0x20u ||
            !read_file_range(m.streamdb_paths[d], 0, 0x20u, &hdr)) continue;
        if (rd64(hdr.data()) != 0x61C7F32E29C2A550ull) continue;
        uint32_t count = rd32(hdr.data() + 0x18u);
        uint64_t table = (uint64_t)count * 16u;
        if (count == 0 || 0x20u + table > fsz || table > 0x40000000ull) continue;
        std::vector<uint8_t> tab;
        if (!read_file_range(m.streamdb_paths[d], 0x20u, (size_t)table, &tab)) continue;
        for (uint32_t i = 0; i < count; ++i) {
            const uint8_t *r = tab.data() + (size_t)i * 16u;
            imp_streamdb_hit_t h;
            h.db = (uint32_t)d;
            h.offset16 = rd32(r + 8u);
            h.size = rd32(r + 12u);
            m.streams.emplace(rd64(r), h);
        }
    }
}

uint64_t imp_stream_file_id(uint64_t stream_hash, int mip_count)
{
    /* Port of SAMUEL CalculateStreamDBIndex as maintained in doomforge/eternal/read/archives.py. */
    uint64_t sw = _byteswap_uint64(stream_hash);
    int d[16];
    for (int i = 0; i < 16; ++i) d[i] = (int)((sw >> (60 - 4 * i)) & 0xFu);
    for (int i = 0; i < 16; i += 2) std::swap(d[i], d[i + 1]);
    int last = d[15];
    for (int i = 15; i > 0; --i) d[i] = d[i - 1];
    d[0] = last;
    for (int i = 0; i < 16; i += 2) std::swap(d[i], d[i + 1]);
    d[1] = (6 + mip_count) & 0xF;
    uint64_t v = 0;
    for (int i = 0; i < 16; ++i) v = (v << 4) | (uint64_t)d[i];
    return _byteswap_uint64(v);
}

/* =========================================================================
 * BIM v21 stub: 63-byte header, mip ledger of 36-byte rows, resident tail
 * ========================================================================= */

static int source_block_bytes(int fmt)
{
    switch (fmt) {
    case 10: case 33: case 24: case 54: return 8;
    case 11: case 34: case 35: case 23: case 41: case 25: return 16;
    default: return 0;
    }
}

static unsigned bcn_code_for(int fmt)
{
    switch (fmt) {
    case 3: return 3u;
    case 5: return 5u;
    case 6: return 6u;
    case 10: case 33: case 54: return 10u;
    case 11: case 34: return 11u;
    case 23: case 35: case 41: return 23u;
    case 24: return 24u;
    case 25: return 25u;
    default: return 0u;
    }
}

const char *imp_bim_format_label(int fmt)
{
    switch (fmt) {
    case 3: return "RGBA8";
    case 5: return "ALPHA8";
    case 6: return "L8A8";
    case 10: return "BC1";
    case 33: return "BC1_SRGB";
    case 54: return "BC1_ZERO_ALPHA";
    case 11: return "BC3";
    case 34: return "BC3_SRGB";
    case 23: return "BC7";
    case 35: return "BC7_SRGB";
    case 41: return "BC7_NORMAL";
    case 24: return "BC4";
    case 25: return "BC5";
    default: return "";
    }
}

bool imp_bim_parse(const uint8_t *s, size_t len, imp_bim_info_t *o, std::string *err)
{
    *o = imp_bim_info_t();
    if (len < 63u || memcmp(s, "BIM", 3u) != 0) { if (err) *err = "not a BIM stub"; return false; }
    o->version = s[3];
    if (o->version != 21) { if (err) *err = "unsupported BIM version"; return false; }
    o->texture_type = rdi32(s + 4);
    o->material_kind = rdi32(s + 8);
    o->width = rdi32(s + 12);
    o->height = rdi32(s + 16);
    o->depth = rdi32(s + 20);
    o->mip_count = rdi32(s + 24);
    o->texture_format = rdi32(s + 41);
    int always7 = rdi32(s + 45);
    o->is_streamed = s[55];
    uint32_t si = rd32(s + 59);
    o->streamdb_mip_count = (int)(si & 0xFu);
    o->min_mip = (int)(si >> 4);
    if (o->width <= 0 || o->height <= 0 || o->width > 65536 || o->height > 65536 || o->mip_count <= 0 ||
        o->mip_count > 32 || always7 != 7 || o->streamdb_mip_count > o->mip_count || o->min_mip >= o->mip_count) {
        if (err) *err = "BIM header values are outside the v21 bounds";
        return false;
    }
    size_t off = 63u;
    if (off + (size_t)o->mip_count * 36u > len) { if (err) *err = "BIM mip ledger truncated"; return false; }
    size_t resident = 0;
    for (int i = 0; i < o->mip_count; ++i, off += 36u) {
        imp_bim_mip_t mp;
        mp.level = (int)rd64(s + off);
        mp.w = rdi32(s + off + 8);
        mp.h = rdi32(s + off + 12);
        mp.decompressed_size = rdi32(s + off + 20);
        mp.compressed = rdi32(s + off + 24);
        mp.compressed_size = rdi32(s + off + 28);
        mp.cum_streamdb = rdi32(s + off + 32);
        if (mp.level != i || mp.w <= 0 || mp.h <= 0 || mp.decompressed_size <= 0) {
            if (err) *err = "BIM mip row violates v21 semantics";
            return false;
        }
        if (i >= o->streamdb_mip_count) resident += (size_t)mp.decompressed_size;
        o->mips.push_back(mp);
    }
    o->resident_offset = off;
    if (off + resident != len) { if (err) *err = "BIM resident tail size disagrees with its ledger"; return false; }
    return true;
}

static bool decode_mip_rgba(int fmt, const uint8_t *src, size_t n, int w, int h, std::vector<uint8_t> *out)
{
    unsigned code = bcn_code_for(fmt);
    if (!code || w <= 0 || h <= 0) return false;
    if (fmt == 3) {
        if (n < (size_t)w * (size_t)h * 4u) return false;
        out->assign(src, src + (size_t)w * (size_t)h * 4u);
        return true;
    }
    if (fmt == 5) {
        if (n < (size_t)w * (size_t)h) return false;
    } else if (fmt == 6) {
        if (n < (size_t)w * (size_t)h * 2u) return false;
    } else {
        size_t need = (size_t)((w + 3) / 4) * (size_t)((h + 3) / 4) * (size_t)source_block_bytes(fmt);
        if (n < need) return false;
    }
    size_t padded = bcn_rgba_size((unsigned)w, (unsigned)h);
    if (!padded) return false;
    std::vector<uint8_t> tmp(padded);
    if (!bcn_decode(code, src, n, (unsigned)w, (unsigned)h, tmp.data())) return false;
    unsigned stride = BCN_PAD(w) * 4u;
    out->resize((size_t)w * (size_t)h * 4u);
    for (int y = 0; y < h; ++y) memcpy(out->data() + (size_t)y * (size_t)w * 4u, tmp.data() + (size_t)y * stride, (size_t)w * 4u);
    if (fmt == 54) for (size_t p = 3; p < out->size(); p += 4) (*out)[p] = 0;
    return true;
}

bool imp_bim_decode_rgba(imp_idcl_mount_t &m, const imp_idcl_entry_t &e, std::vector<uint8_t> *out_rgba,
                         int *out_w, int *out_h, imp_bim_info_t *out_info, df_diag_list_t *diags)
{
    std::vector<uint8_t> stub;
    if (!imp_idcl_read(m, e, &stub, diags)) return false;
    imp_bim_info_t info;
    std::string err;
    if (!imp_bim_parse(stub.data(), stub.size(), &info, &err)) {
        df_diag_add(diags, 0, DF_SEV_ERROR, "DF_IMPORT_BIM_INVALID", e.name.c_str(), 0, err.c_str());
        return false;
    }
    if (out_info) *out_info = info;
    if (info.texture_type != 0 || info.depth > 1) {
        df_diag_add(diags, 0, DF_SEV_ERROR, "DF_IMPORT_BIM_LAYOUT_UNSUPPORTED", e.name.c_str(), 0,
                    "Only 2D BIM images decode here (cube maps and volumes are not HUD elements).");
        return false;
    }
    if (!bcn_code_for(info.texture_format)) {
        char msg[128];
        snprintf(msg, sizeof(msg), "BIM textureFormat %d has no decoder.", info.texture_format);
        df_diag_add(diags, 0, DF_SEV_ERROR, "DF_IMPORT_BIM_FORMAT_UNSUPPORTED", e.name.c_str(), 0, msg);
        return false;
    }
    bool missing_stream = false;
    for (int lvl = info.min_mip; lvl < info.mip_count; ++lvl) {
        const imp_bim_mip_t &mp = info.mips[(size_t)lvl];
        std::vector<uint8_t> payload;
        if (lvl < info.streamdb_mip_count) {
            load_streams(m);
            bool found = false;
            const int prev_mc = (info.mip_count > 1) ? (info.mip_count - 1) : 0;
            const uint64_t cand_fids[4] = {
                (((e.stream_hash << 4) | ((uint64_t)info.mip_count & 0xFu)) - (uint64_t)lvl),
                (((e.stream_hash << 4) | ((uint64_t)prev_mc & 0xFu)) - (uint64_t)lvl),
                (imp_stream_file_id(e.stream_hash, info.streamdb_mip_count) - (uint64_t)lvl),
                (imp_stream_file_id(e.stream_hash, info.streamdb_mip_count - 1) - (uint64_t)lvl)
            };
            for (int ci = 0; ci < 4 && !found; ++ci) {
                uint64_t fid = cand_fids[ci];
                auto range = m.streams.equal_range(fid);
                for (auto it = range.first; it != range.second && !found; ++it) {
                    if (it->second.size != (uint32_t)mp.compressed_size) continue;
                    std::vector<uint8_t> chunk;
                    if (!read_file_range(m.streamdb_paths[it->second.db], (uint64_t)it->second.offset16 * 16u,
                                         it->second.size, &chunk)) continue;
                    if (mp.compressed) {
                        if (!imp_oodle_acquire(m.root, NULL, diags)) return false;
                        payload.assign((size_t)mp.decompressed_size, 0);
                        if (!imp_oodle_decode(chunk.data(), chunk.size(), payload.data(), payload.size())) continue;
                    } else {
                        payload = std::move(chunk);
                    }
                    found = true;
                }
            }
            if (!found) { missing_stream = true; continue; }
        } else {
            size_t off = info.resident_offset;
            for (int k = info.streamdb_mip_count; k < lvl; ++k) off += (size_t)info.mips[(size_t)k].decompressed_size;
            payload.assign(stub.begin() + (ptrdiff_t)off, stub.begin() + (ptrdiff_t)(off + (size_t)mp.decompressed_size));
        }
        if (!decode_mip_rgba(info.texture_format, payload.data(), payload.size(), mp.w, mp.h, out_rgba)) {
            df_diag_add(diags, 0, DF_SEV_ERROR, "DF_IMPORT_BIM_DECODE_FAILED", e.name.c_str(), 0,
                        "BIM mip bytes do not match the size its format requires.");
            return false;
        }
        if (lvl > 0 || missing_stream) {
            char msg[200];
            snprintf(msg, sizeof(msg), "Decoded mip %d (%dx%d): the install's stream databases do not hold the larger mips.",
                     lvl, mp.w, mp.h);
            df_diag_add(diags, 0, DF_SEV_WARNING, "DF_IMPORT_BIM_REDUCED_MIP", e.name.c_str(), 0, msg);
        }
        *out_w = mp.w;
        *out_h = mp.h;
        return true;
    }
    df_diag_add(diags, 0, DF_SEV_ERROR, "DF_IMPORT_BIM_STREAM_MISSING", e.name.c_str(), 0,
                "No mip of this image is resident or present in the install's .streamdb files.");
    return false;
}
