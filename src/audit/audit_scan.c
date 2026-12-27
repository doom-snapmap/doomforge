/* audit_scan.c -- Sidecar-free workspace scanner, cached file reader, decl lookup,
 * and deterministic --fix auto-repair engine.
 * Never skips entities/materials/meshes/sounds/movies/scripts when map-modules/ coexists.
 */
#define WIN32_LEAN_AND_MEAN
#include "audit_internal.h"

#include "modbundle.h"
#include "modsalt.h"

#include <windows.h>
#include <ctype.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

char *df_audit_strdup(const char *s)
{
    if (!s) return NULL;
    size_t n = strlen(s);
    char *p = (char *)malloc(n + 1);
    if (p) memcpy(p, s, n + 1);
    return p;
}

char *df_audit_strndup(const char *s, size_t n)
{
    if (!s) return NULL;
    char *p = (char *)malloc(n + 1);
    if (p) {
        memcpy(p, s, n);
        p[n] = '\0';
    }
    return p;
}

void df_audit_strtolower(char *s)
{
    if (!s) return;
    for (; *s; s++) {
        unsigned char c = (unsigned char)*s;
        if (c >= 'A' && c <= 'Z') *s = (char)(c + ('a' - 'A'));
    }
}

int df_audit_ends_with_ci(const char *s, const char *suffix)
{
    if (!s || !suffix) return 0;
    size_t ns = strlen(s), nf = strlen(suffix);
    if (nf > ns) return 0;
    return _stricmp(s + (ns - nf), suffix) == 0;
}

int df_audit_starts_with_ci(const char *s, const char *prefix)
{
    if (!s || !prefix) return 0;
    size_t np = strlen(prefix);
    return _strnicmp(s, prefix, np) == 0;
}

uint32_t df_audit_hash_ci(const char *s)
{
    uint32_t h = 2166136261u;
    if (!s) return h;
    for (; *s; s++) {
        unsigned char c = (unsigned char)*s;
        if (c >= 'A' && c <= 'Z') c = (unsigned char)(c + ('a' - 'A'));
        h ^= (uint32_t)c;
        h *= 16777619u;
    }
    return h;
}

static int is_prefetch_candidate(const char *rel, uint64_t size, int *out_full_read)
{
    *out_full_read = 0;
    if (df_audit_ends_with_ci(rel, ".decl") ||
        df_audit_ends_with_ci(rel, ".lua") ||
        df_audit_ends_with_ci(rel, ".json") ||
        df_audit_ends_with_ci(rel, ".bmd6skl") ||
        df_audit_ends_with_ci(rel, ".bnk") ||
        df_audit_ends_with_ci(rel, ".wem") ||
        df_audit_ends_with_ci(rel, ".bswf") ||
        df_audit_ends_with_ci(rel, ".bcm") ||
        strstr(rel, ".baas_") != NULL) {
        if (size <= (8ull << 20)) *out_full_read = 1;
        return 1;
    }
    if (df_audit_ends_with_ci(rel, ".bmodel")) {
        if (size <= (4ull << 20)) *out_full_read = 1;
        return 1;
    }
    if (df_audit_ends_with_ci(rel, ".bmd6anim") ||
        df_audit_ends_with_ci(rel, ".bmd6model") ||
        df_audit_ends_with_ci(rel, ".dmodel") ||
        df_audit_ends_with_ci(rel, ".pmodel") ||
        df_audit_ends_with_ci(rel, ".bimage") ||
        df_audit_ends_with_ci(rel, ".sbsp") ||
        df_audit_ends_with_ci(rel, ".ambientsh")) {
        if (size <= 16384ull) *out_full_read = 1;
        return 1;
    }
    return 0;
}

typedef struct prefetch_pool_s {
    df_audit_ctx_t *ctx;
    volatile LONG next_idx;
} prefetch_pool_t;

static HANDLE open_wide_seq_read(const char *abs_path)
{
    wchar_t *w = sh_mb_wpath(abs_path);
    if (w) {
        HANDLE h = CreateFileW(w, GENERIC_READ, FILE_SHARE_READ | FILE_SHARE_WRITE,
                               NULL, OPEN_EXISTING, FILE_FLAG_SEQUENTIAL_SCAN, NULL);
        free(w);
        if (h != INVALID_HANDLE_VALUE) return h;
    }
    return CreateFileA(abs_path, GENERIC_READ, FILE_SHARE_READ | FILE_SHARE_WRITE,
                       NULL, OPEN_EXISTING, FILE_FLAG_SEQUENTIAL_SCAN, NULL);
}

static DWORD WINAPI prefetch_worker_proc(LPVOID param)
{
    prefetch_pool_t *pool = (prefetch_pool_t *)param;
    df_audit_ctx_t *ctx = pool->ctx;
    for (;;) {
        LONG idx = InterlockedIncrement(&pool->next_idx) - 1;
        if (idx < 0 || (size_t)idx >= ctx->file_count) break;
        df_audit_file_t *f = &ctx->files[idx];
        int full_read = 0;
        if (!is_prefetch_candidate(f->rel_path, f->size, &full_read)) continue;

        HANDLE h = open_wide_seq_read(f->abs_path);
        if (h == INVALID_HANDLE_VALUE) continue;

        if (full_read) {
            size_t n = (size_t)f->size;
            unsigned char *buf = (unsigned char *)malloc(n + 1);
            if (buf) {
                DWORD got = 0;
                if (n == 0 || (ReadFile(h, buf, (DWORD)n, &got, NULL) && got == (DWORD)n)) {
                    buf[n] = '\0';
                    f->cached_bytes = buf;
                    f->cached_len = n;
                    f->cached_loaded = 1;
                } else {
                    free(buf);
                }
            }
        } else {
            DWORD want = f->size < sizeof(f->prefix_bytes) ? (DWORD)f->size : (DWORD)sizeof(f->prefix_bytes);
            DWORD got = 0;
            if (want > 0 && ReadFile(h, f->prefix_bytes, want, &got, NULL)) {
                f->prefix_len = (size_t)got;
            }
        }
        CloseHandle(h);
    }
    return 0;
}

void df_audit_parallel_prefetch(df_audit_ctx_t *ctx)
{
    if (!ctx || ctx->file_count == 0) return;
    prefetch_pool_t pool;
    pool.ctx = ctx;
    pool.next_idx = 0;

    if (ctx->file_count < 24) {
        prefetch_worker_proc(&pool);
        return;
    }

    HANDLE threads[16];
    DWORD nthreads = ctx->file_count < 160 ? 4 : 16;
    DWORD spawned = 0;
    for (DWORD t = 0; t < nthreads; t++) {
        HANDLE th = CreateThread(NULL, 0, prefetch_worker_proc, &pool, 0, NULL);
        if (th) threads[spawned++] = th;
    }
    if (spawned == 0) {
        prefetch_worker_proc(&pool);
        return;
    }
    WaitForMultipleObjects(spawned, threads, TRUE, INFINITE);
    for (DWORD t = 0; t < spawned; t++) CloseHandle(threads[t]);
}

static uint64_t fnv1a_mix(uint64_t h, const void *data, size_t len)
{
    const unsigned char *p = (const unsigned char *)data;
    for (size_t i = 0; i < len; i++) {
        h ^= (uint64_t)p[i];
        h *= 1099511628211ull;
    }
    return h;
}

static int cmp_audit_files(const void *a, const void *b)
{
    const df_audit_file_t *fa = (const df_audit_file_t *)a;
    const df_audit_file_t *fb = (const df_audit_file_t *)b;
    return _stricmp(fa->rel_path, fb->rel_path);
}

static int push_file(df_audit_ctx_t *ctx, const char *rel_path, const char *abs_path,
                     uint64_t size, uint64_t mtime)
{
    if (ctx->file_count == ctx->file_cap) {
        size_t next = ctx->file_cap ? ctx->file_cap * 2 : 128;
        df_audit_file_t *arr = (df_audit_file_t *)realloc(ctx->files, next * sizeof(*arr));
        if (!arr) return 0;
        ctx->files = arr;
        ctx->file_cap = next;
    }
    df_audit_file_t *f = &ctx->files[ctx->file_count++];
    memset(f, 0, sizeof(*f));
    f->rel_path = df_audit_strdup(rel_path);
    f->abs_path = df_audit_strdup(abs_path);
    f->size = size;
    f->mtime = mtime;
    return f->rel_path && f->abs_path;
}

static int scan_dir_rec(df_audit_ctx_t *ctx, const char *abs_dir, const char *rel_prefix, int depth)
{
    if (depth > 24) return 1;
    char pattern[1400];
    snprintf(pattern, sizeof(pattern), "%s\\*", abs_dir);

    WIN32_FIND_DATAA fd;
    HANDLE h = FindFirstFileExA(pattern, FindExInfoBasic, &fd, FindExSearchNameMatch, NULL, 0);
    if (h == INVALID_HANDLE_VALUE) return 1;

    do {
        const char *name = fd.cFileName;
        if (strcmp(name, ".") == 0 || strcmp(name, "..") == 0) continue;

        if (fd.dwFileAttributes & FILE_ATTRIBUTE_DIRECTORY) {
            if (depth == 0 && _stricmp(name, ".studio") == 0) {
                ctx->has_studio_dir = 1;
                continue;
            }
            if (_stricmp(name, ".build") == 0 ||
                _stricmp(name, ".git") == 0 ||
                _stricmp(name, ".studio") == 0 ||
                _stricmp(name, "__pycache__") == 0) {
                continue;
            }
            char child_abs[1400];
            char child_rel[1024];
            snprintf(child_abs, sizeof(child_abs), "%s\\%s", abs_dir, name);
            if (rel_prefix[0]) snprintf(child_rel, sizeof(child_rel), "%s/%s", rel_prefix, name);
            else strncpy_s(child_rel, sizeof(child_rel), name, _TRUNCATE);
            scan_dir_rec(ctx, child_abs, child_rel, depth + 1);
        } else {
            char file_abs[1400];
            char file_rel[1024];
            snprintf(file_abs, sizeof(file_abs), "%s\\%s", abs_dir, name);
            if (rel_prefix[0]) snprintf(file_rel, sizeof(file_rel), "%s/%s", rel_prefix, name);
            else strncpy_s(file_rel, sizeof(file_rel), name, _TRUNCATE);
            uint64_t sz = ((uint64_t)fd.nFileSizeHigh << 32) | (uint64_t)fd.nFileSizeLow;
            uint64_t mt = ((uint64_t)fd.ftLastWriteTime.dwHighDateTime << 32) |
                          (uint64_t)fd.ftLastWriteTime.dwLowDateTime;
            push_file(ctx, file_rel, file_abs, sz, mt);
        }
    } while (FindNextFileA(h, &fd));

    FindClose(h);
    return 1;
}

int df_audit_scan_workspace(df_audit_ctx_t *ctx)
{
    DWORD attr = GetFileAttributesA(ctx->mod_dir);
    if (attr == INVALID_FILE_ATTRIBUTES || !(attr & FILE_ATTRIBUTE_DIRECTORY)) {
        df_diag_add(ctx->diags, 1, DF_SEV_ERROR, "L1_MOD_DIR_NOT_FOUND", ctx->mod_dir, 0,
                    "Target mod directory does not exist.");
        return 0;
    }
    scan_dir_rec(ctx, ctx->mod_dir, "", 0);
    if (ctx->file_count > 1) {
        qsort(ctx->files, ctx->file_count, sizeof(ctx->files[0]), cmp_audit_files);
    }

    uint64_t h = 14695981039346656037ull;
    h = fnv1a_mix(h, ctx->mod_dir, strlen(ctx->mod_dir));
    int flags[4] = {
        ctx->opts ? ctx->opts->check_coop : 0,
        ctx->opts ? ctx->opts->check_all_installed : 0,
        ctx->opts ? ctx->opts->max_layer : 7,
        (ctx->core && ctx->core->has_doom_install) ? 1 : 0
    };
    h = fnv1a_mix(h, flags, sizeof(flags));
    if (ctx->core && ctx->core->mods_root[0]) {
        h = fnv1a_mix(h, ctx->core->mods_root, strlen(ctx->core->mods_root));
    }
    for (size_t i = 0; i < ctx->file_count; i++) {
        h = fnv1a_mix(h, ctx->files[i].rel_path, strlen(ctx->files[i].rel_path) + 1);
        h = fnv1a_mix(h, &ctx->files[i].size, sizeof(ctx->files[i].size));
        h = fnv1a_mix(h, &ctx->files[i].mtime, sizeof(ctx->files[i].mtime));
    }
    ctx->tree_digest = h;
    return 1;
}

const unsigned char *df_audit_read_file(df_audit_ctx_t *ctx, size_t file_idx, size_t *out_len)
{
    if (out_len) *out_len = 0;
    if (!ctx || file_idx >= ctx->file_count) return NULL;
    df_audit_file_t *f = &ctx->files[file_idx];
    if (f->cached_loaded) {
        if (out_len) *out_len = f->cached_len;
        return f->cached_bytes;
    }
    /* Cap full in-memory caching at 256 MiB for large multi-surface room .bmodel / .bcm binaries. */
    if (f->size > (256ull << 20)) return NULL;
    HANDLE h = open_wide_seq_read(f->abs_path);
    if (h == INVALID_HANDLE_VALUE) return NULL;
    size_t n = (size_t)f->size;
    unsigned char *buf = (unsigned char *)malloc(n + 1);
    if (!buf) {
        CloseHandle(h);
        return NULL;
    }
    DWORD got = 0;
    if (n > 0 && (!ReadFile(h, buf, (DWORD)n, &got, NULL) || got != (DWORD)n)) {
        free(buf);
        CloseHandle(h);
        return NULL;
    }
    buf[n] = '\0';
    CloseHandle(h);
    f->cached_bytes = buf;
    f->cached_len = n;
    f->cached_loaded = 1;
    if (out_len) *out_len = n;
    return buf;
}

const unsigned char *df_audit_peek_prefix(df_audit_ctx_t *ctx, size_t file_idx, size_t want, size_t *out_got)
{
    if (out_got) *out_got = 0;
    if (!ctx || file_idx >= ctx->file_count) return NULL;
    df_audit_file_t *f = &ctx->files[file_idx];
    if (f->cached_loaded) {
        if (out_got) *out_got = f->cached_len < want ? f->cached_len : want;
        return f->cached_bytes;
    }
    if (f->prefix_len > 0 && (want <= f->prefix_len || f->prefix_len == (size_t)f->size)) {
        if (out_got) *out_got = f->prefix_len < want ? f->prefix_len : want;
        return f->prefix_bytes;
    }
    if (want <= sizeof(f->prefix_bytes)) {
        size_t got = 0;
        if (df_audit_read_prefix(f->abs_path, f->prefix_bytes, sizeof(f->prefix_bytes), &got)) {
            f->prefix_len = got;
            if (out_got) *out_got = got < want ? got : want;
            return f->prefix_bytes;
        }
        return NULL;
    }
    size_t full_len = 0;
    const unsigned char *full = df_audit_read_file(ctx, file_idx, &full_len);
    if (full && out_got) *out_got = full_len < want ? full_len : want;
    return full;
}

int df_audit_read_prefix(const char *abs_path, unsigned char *buf, size_t want, size_t *out_got)
{
    if (out_got) *out_got = 0;
    if (!abs_path || !buf || want == 0) return 0;
    HANDLE h = open_wide_seq_read(abs_path);
    if (h == INVALID_HANDLE_VALUE) return 0;
    DWORD got = 0;
    BOOL ok = ReadFile(h, buf, (DWORD)want, &got, NULL);
    CloseHandle(h);
    if (!ok) return 0;
    if (out_got) *out_got = (size_t)got;
    return 1;
}

int df_audit_find_file_rel(const df_audit_ctx_t *ctx, const char *rel_path)
{
    if (!ctx || !rel_path || !rel_path[0]) return -1;
    char norm[1024];
    strncpy_s(norm, sizeof(norm), rel_path, _TRUNCATE);
    for (char *p = norm; *p; p++) {
        if (*p == '\\') *p = '/';
    }
    size_t lo = 0, hi = ctx->file_count;
    while (lo < hi) {
        size_t mid = lo + (hi - lo) / 2;
        int cmp = _stricmp(ctx->files[mid].rel_path, norm);
        if (cmp == 0) return (int)mid;
        if (cmp < 0) lo = mid + 1;
        else hi = mid;
    }
    return -1;
}

void df_audit_rebuild_decl_index(df_audit_ctx_t *ctx)
{
    if (!ctx) return;
    free(ctx->decl_buckets);
    ctx->decl_buckets = NULL;
    ctx->decl_bucket_mask = 0;
    if (ctx->decl_count == 0) return;

    size_t cap = 64;
    while (cap < ctx->decl_count * 2) cap *= 2;
    ctx->decl_buckets = (int *)malloc(cap * sizeof(int));
    if (!ctx->decl_buckets) return;
    for (size_t i = 0; i < cap; i++) ctx->decl_buckets[i] = -1;
    ctx->decl_bucket_mask = cap - 1;

    for (size_t i = 0; i < ctx->decl_count; i++) {
        uint32_t h = df_audit_hash_ci(ctx->decls[i].name) & (uint32_t)ctx->decl_bucket_mask;
        ctx->decls[i].next_by_name = ctx->decl_buckets[h];
        ctx->decl_buckets[h] = (int)i;
    }
}

int df_audit_find_decl(const df_audit_ctx_t *ctx, const char *type_opt, const char *name)
{
    if (!ctx || !name || !name[0]) return -1;
    if (ctx->decl_buckets && ctx->decl_bucket_mask > 0) {
        uint32_t h = df_audit_hash_ci(name) & (uint32_t)ctx->decl_bucket_mask;
        for (int idx = ctx->decl_buckets[h]; idx >= 0; idx = ctx->decls[idx].next_by_name) {
            if (_stricmp(ctx->decls[idx].name, name) == 0) {
                if (!type_opt || !type_opt[0] || _stricmp(ctx->decls[idx].type, type_opt) == 0) {
                    return idx;
                }
            }
        }
        return -1;
    }
    for (size_t i = 0; i < ctx->decl_count; i++) {
        if (_stricmp(ctx->decls[i].name, name) == 0) {
            if (!type_opt || !type_opt[0] || _stricmp(ctx->decls[i].type, type_opt) == 0) {
                return (int)i;
            }
        }
    }
    return -1;
}

static const char *const k_stock_decl_folders[] = {
    "entitydef", "material", "md6def", "animweb", "articulatedfigure",
    "fx", "particle", "weapon", "damage", "projectile", "gorewounds",
    "goregraph", "gorebehavior", "snapmoduleinfo", "snapeditorentitydef",
    "snappropertyinspectorentitydef", "aimovementgraph", "aibehavior",
    "aifsmmanager", "sound", "env", "breakable", "skins", "table",
    "flare", "ebolt", "ribbon", "cloth", "walkik"
};

int df_audit_decl_exists_anywhere(const df_audit_ctx_t *ctx, const char *type, const char *name)
{
    if (!name || !name[0]) return 0;
    if (df_audit_find_decl(ctx, type, name) >= 0) return 1;
    if (ctx && ctx->salt[0]) {
        /* Rule-46 author-folder relative inherit spellings (e.g. "entities/foo", "decls/weapon/bar") */
        static const char *const k_auth_folders[] = {
            "entities/", "materials/", "effects/", "particles/",
            "environments/", "wounds/", "sounds/", "weapons/",
            "editor/templates/", "editor/inspectors/"
        };
        for (size_t i = 0; i < sizeof(k_auth_folders) / sizeof(k_auth_folders[0]); i++) {
            size_t fl = strlen(k_auth_folders[i]);
            if (_strnicmp(name, k_auth_folders[i], fl) == 0) {
                char salted[384];
                snprintf(salted, sizeof(salted), "mods/%s/%s", ctx->salt, name + fl);
                if (df_audit_find_decl(ctx, type, salted) >= 0) return 1;
            }
        }
        if (_strnicmp(name, "decls/", 6) == 0) {
            const char *sl = strchr(name + 6, '/');
            if (sl) {
                char salted[384];
                snprintf(salted, sizeof(salted), "mods/%s/%s", ctx->salt, sl + 1);
                if (df_audit_find_decl(ctx, type, salted) >= 0 || df_audit_find_decl(ctx, NULL, sl + 1) >= 0) return 1;
            }
        }
    }
    if (type && _stricmp(type, "entityDef") == 0) {
        /* Common SnapMap built-in entityDef roots always resident in engine / SnapMap */
        if (df_audit_starts_with_ci(name, "snap_") ||
            df_audit_starts_with_ci(name, "snapmaps/") ||
            df_audit_starts_with_ci(name, "ai/") ||
            df_audit_starts_with_ci(name, "player/") ||
            df_audit_starts_with_ci(name, "weapon/") ||
            df_audit_starts_with_ci(name, "projectile/") ||
            df_audit_starts_with_ci(name, "func/") ||
            df_audit_starts_with_ci(name, "info/") ||
            df_audit_starts_with_ci(name, "logic/") ||
            df_audit_starts_with_ci(name, "prop/") ||
            df_audit_starts_with_ci(name, "item/")) {
            if (!ctx->core || !ctx->core->has_doom_install) return 1;
        }
    }
    if (!ctx->core || !ctx->core->has_doom_install) {
        /* Without a local DOOM install, only flag missingmods/<salt>/... local references! */
        if (df_audit_starts_with_ci(name, "mods/")) return 0;
        return 1;
    }

    char req[512];
    char low_name[384];
    strncpy_s(low_name, sizeof(low_name), name, _TRUNCATE);
    df_audit_strtolower(low_name);

    if (type && type[0]) {
        char low_type[64];
        strncpy_s(low_type, sizeof(low_type), type, _TRUNCATE);
        df_audit_strtolower(low_type);
        snprintf(req, sizeof(req), "generated/decls/%s/%s.decl", low_type, low_name);
        if (df_core_stock_exists(ctx->core, req)) return 1;
        if (_stricmp(low_type, "snapmodule") == 0) {
            if (df_audit_ends_with_ci(low_name, ".decl")) snprintf(req, sizeof(req), "%s", low_name);
            else snprintf(req, sizeof(req), "%s.decl", low_name);
            if (df_core_stock_exists(ctx->core, req)) return 1;
        }
        /* Also check bundle's resolved stock pointers if built */
        if (ctx->bundle_inited) {
            for (size_t i = 0; i < ctx->bundle.file_count; i++) {
                const sh_mb_file *bf = &ctx->bundle.files[i];
                if (bf->pname && _stricmp(bf->pname, low_name) == 0) return 1;
                if (bf->request && _stricmp(bf->request, req) == 0) return 1;
            }
        }
        return 0;
    }

    for (size_t i = 0; i < sizeof(k_stock_decl_folders) / sizeof(k_stock_decl_folders[0]); i++) {
        snprintf(req, sizeof(req), "generated/decls/%s/%s.decl", k_stock_decl_folders[i], low_name);
        if (df_core_stock_exists(ctx->core, req)) return 1;
    }
    return 0;
}

/* Write repaired file without creating a .studio sidecar on raw/downloaded mods;
 * if the mod ALREADY has a .studio directory, record through df_undo_record_write.
 */
static int write_repaired_file(df_audit_ctx_t *ctx, const char *rel_path,
                               const unsigned char *bytes, size_t len)
{
    if (ctx->has_studio_dir) {
        return df_undo_record_write(ctx->mod_dir, rel_path, bytes, len, "df_audit_fix", NULL);
    }
    char full[1400];
    snprintf(full, sizeof(full), "%s\\%s", ctx->mod_dir, rel_path);
    for (char *p = full; *p; p++) {
        if (*p == '/') *p = '\\';
    }
    /* Ensure parent directories exist when writing a newly synthesized file (e.g. entities/weapons/). */
    for (char *p = full + 3; *p; p++) {
        if (*p == '\\') {
            *p = '\0';
            CreateDirectoryA(full, NULL);
            *p = '\\';
        }
    }
    FILE *fp = NULL;
    if (fopen_s(&fp, full, "wb") != 0 || !fp) return 0;
    size_t wrote = len ? fwrite(bytes, 1, len, fp) : 0;
    fclose(fp);
    return wrote == len;
}

static int read_raw_disk(const char *mod_dir, const char *rel_path, char **out_text, size_t *out_len)
{
    *out_text = NULL;
    *out_len = 0;
    char full[1400];
    snprintf(full, sizeof(full), "%s\\%s", mod_dir, rel_path);
    for (char *p = full; *p; p++) {
        if (*p == '/') *p = '\\';
    }
    FILE *fp = NULL;
    if (fopen_s(&fp, full, "rb") != 0 || !fp) return 0;
    fseek(fp, 0, SEEK_END);
    long sz = ftell(fp);
    if (sz < 0) {
        fclose(fp);
        return 0;
    }
    fseek(fp, 0, SEEK_SET);
    char *buf = (char *)malloc((size_t)sz + 1);
    if (!buf) {
        fclose(fp);
        return 0;
    }
    size_t got = sz > 0 ? fread(buf, 1, (size_t)sz, fp) : 0;
    fclose(fp);
    buf[got] = '\0';
    *out_text = buf;
    *out_len = got;
    return 1;
}

int df_audit_apply_fixes(df_audit_ctx_t *ctx, const df_diag_list_t *source_diags)
{
    if (!ctx || !source_diags) return 0;
    int applied = 0;

    for (size_t i = 0; i < source_diags->count; i++) {
        const df_diag_t *d = &source_diags->items[i];
        if (!d->has_fix || !d->fix.kind || !d->fix.target_path || !d->fix.target_path[0]) continue;

        const char *kind = d->fix.kind;
        const char *rel = d->fix.target_path;

        if (strcmp(kind, "fix_mod_salt") == 0) {
            char *txt = NULL;
            size_t len = 0;
            char salt[SH_SALT_LEN + 1] = {0};
            if (d->fix.replacement && sh_salt_valid(d->fix.replacement, strlen(d->fix.replacement))) {
                memcpy(salt, d->fix.replacement, SH_SALT_LEN + 1);
            } else if (!sh_salt_generate(salt)) {
                memcpy(salt, "dfmod001", SH_SALT_LEN + 1);
            }
            if (read_raw_disk(ctx->mod_dir, rel, &txt, &len)) {
                size_t new_len = 0;
                const char *old_salt = (d->fix.selector && d->fix.selector[0]) ? d->fix.selector : NULL;
                char *patched = sh_mb_salt_modjson(txt, len, old_salt, salt, &new_len);
                if (patched) {
                    if (write_repaired_file(ctx, rel, (const unsigned char *)patched, new_len)) applied++;
                    free(patched);
                } else {
                    /* Fallback if mod.json had an invalid snapmap-plus block */
                    char fresh[512];
                    int n = snprintf(fresh, sizeof(fresh),
                                     "{\n  \"name\": \"Repaired Mod\",\n"
                                     "  \"snapmap-plus\": {\n    \"format\": 2,\n    \"salt\": \"%s\"\n  }\n}\n",
                                     salt);
                    if (n > 0 && write_repaired_file(ctx, rel, (const unsigned char *)fresh, (size_t)n)) applied++;
                }
                free(txt);
            }
        } else if (strcmp(kind, "prepend_text") == 0 && d->fix.replacement) {
            char *txt = NULL;
            size_t len = 0;
            if (read_raw_disk(ctx->mod_dir, rel, &txt, &len)) {
                size_t plen = strlen(d->fix.replacement);
                if (len < plen || memcmp(txt, d->fix.replacement, plen) != 0) {
                    char *out = (char *)malloc(plen + len + 1);
                    if (out) {
                        memcpy(out, d->fix.replacement, plen);
                        memcpy(out + plen, txt, len + 1);
                        if (write_repaired_file(ctx, rel, (const unsigned char *)out, plen + len)) applied++;
                        free(out);
                    }
                }
                free(txt);
            }
        } else if (strcmp(kind, "insert_before_closing_brace") == 0 && d->fix.replacement) {
            char *txt = NULL;
            size_t len = 0;
            if (read_raw_disk(ctx->mod_dir, rel, &txt, &len)) {
                if (!strstr(txt, d->fix.replacement)) {
                    char *last_brace = strrchr(txt, '}');
                    if (last_brace) {
                        size_t head_n = (size_t)(last_brace - txt);
                        size_t ins_n = strlen(d->fix.replacement);
                        size_t tail_n = len - head_n;
                        char *out = (char *)malloc(len + ins_n + 2);
                        if (out) {
                            memcpy(out, txt, head_n);
                            memcpy(out + head_n, d->fix.replacement, ins_n);
                            memcpy(out + head_n + ins_n, last_brace, tail_n + 1);
                            if (write_repaired_file(ctx, rel, (const unsigned char *)out, len + ins_n)) applied++;
                            free(out);
                        }
                    }
                }
                free(txt);
            }
        } else if (strcmp(kind, "synthesize_weapon_entity_def") == 0 &&
                   d->fix.selector && d->fix.selector[0] &&
                   d->fix.replacement && d->fix.replacement[0]) {
            /* 1. Write model-bearing entities/weapons/<slug>_weaponent.decl */
            char ent_rel[260];
            snprintf(ent_rel, sizeof(ent_rel), "%s.decl", d->fix.replacement);
            char ent_txt[1024];
            int en = snprintf(ent_txt, sizeof(ent_txt),
                              "{\n\tinherit = \"weapons/weaponent\";\n\tedit = {\n"
                              "\t\trenderModelInfo = {\n\t\t\tmodel = \"%s\";\n\t\t}\n"
                              "\t}\n}\n", d->fix.selector);
            if (en > 0) {
                write_repaired_file(ctx, ent_rel, (const unsigned char *)ent_txt, (size_t)en);
            }
            /* 2. Patch weaponEntityDef into weapon decl */
            char *txt = NULL;
            size_t len = 0;
            if (read_raw_disk(ctx->mod_dir, rel, &txt, &len)) {
                char patch_line[320];
                int pn = snprintf(patch_line, sizeof(patch_line), "\t\tweaponEntityDef = \"%s\";\n", d->fix.replacement);
                const char *edit_blk = strstr(txt, "edit");
                const char *ins_pos = edit_blk ? strchr(edit_blk, '{') : strchr(txt, '{');
                if (pn > 0 && ins_pos && !strstr(txt, d->fix.replacement)) {
                    size_t head_n = (size_t)(ins_pos - txt) + 1;
                    size_t tail_n = len - head_n;
                    size_t ins_n = (size_t)pn;
                    char *out = (char *)malloc(len + ins_n + 4);
                    if (out) {
                        memcpy(out, txt, head_n);
                        out[head_n] = '\n';
                        memcpy(out + head_n + 1, patch_line, ins_n);
                        memcpy(out + head_n + 1 + ins_n, txt + head_n, tail_n + 1);
                        if (write_repaired_file(ctx, rel, (const unsigned char *)out, head_n + 1 + ins_n + tail_n)) {
                            applied++;
                        }
                        free(out);
                    }
                }
                free(txt);
            }
        } else if (strcmp(kind, "replace_substring") == 0 &&
                   d->fix.selector && d->fix.selector[0] && d->fix.replacement) {
            char *txt = NULL;
            size_t len = 0;
            if (read_raw_disk(ctx->mod_dir, rel, &txt, &len)) {
                char *hit = strstr(txt, d->fix.selector);
                if (hit) {
                    size_t sel_n = strlen(d->fix.selector);
                    size_t rep_n = strlen(d->fix.replacement);
                    size_t head_n = (size_t)(hit - txt);
                    size_t tail_n = len - head_n - sel_n;
                    char *out = (char *)malloc(head_n + rep_n + tail_n + 1);
                    if (out) {
                        memcpy(out, txt, head_n);
                        memcpy(out + head_n, d->fix.replacement, rep_n);
                        memcpy(out + head_n + rep_n, hit + sel_n, tail_n + 1);
                        if (write_repaired_file(ctx, rel, (const unsigned char *)out, head_n + rep_n + tail_n)) {
                            applied++;
                        }
                        free(out);
                    }
                }
                free(txt);
            }
        }
    }
    return applied;
}

void df_audit_ctx_free(df_audit_ctx_t *ctx)
{
    if (!ctx) return;
    if (ctx->bundle_inited) {
        sh_mb_free(&ctx->bundle);
        ctx->bundle_inited = 0;
    }
    for (size_t i = 0; i < ctx->file_count; i++) {
        free(ctx->files[i].rel_path);
        free(ctx->files[i].abs_path);
        free(ctx->files[i].cached_bytes);
    }
    free(ctx->files);

    for (size_t i = 0; i < ctx->decl_count; i++) {
        free(ctx->decls[i].type);
        free(ctx->decls[i].name);
        free(ctx->decls[i].inherit);
        if (ctx->decls[i].tree) sh_dt_free(ctx->decls[i].tree);
        free(ctx->decls[i].compiled_text);
        if (ctx->decls[i].compiled_tree) sh_dt_free(ctx->decls[i].compiled_tree);
    }
    free(ctx->decls);
    free(ctx->decl_buckets);

    for (size_t i = 0; i < ctx->skel_count; i++) {
        free(ctx->skels[i].rel_path);
        free(ctx->skels[i].logical_name);
        free(ctx->skels[i].joint_names);
        free(ctx->skels[i].parent);
        free(ctx->skels[i].world_mat);
    }
    free(ctx->skels);

    for (size_t i = 0; i < ctx->anim_count; i++) {
        free(ctx->anims[i].rel_path);
        free(ctx->anims[i].logical_name);
    }
    free(ctx->anims);
    free(ctx->anim_buckets);

    for (size_t i = 0; i < ctx->rig_count; i++) {
        free(ctx->rigs[i].name);
        free(ctx->rigs[i].mesh_ref);
        free(ctx->rigs[i].tags);
        free(ctx->rigs[i].tag_parents);
        free(ctx->rigs[i].tag_lines);
        free(ctx->rigs[i].events);
    }
    free(ctx->rigs);

    for (size_t i = 0; i < ctx->mat_count; i++) {
        free(ctx->mats[i].name);
        free(ctx->mats[i].image_refs);
    }
    free(ctx->mats);

    free(ctx->dynamic_emissive_refs);
    memset(ctx, 0, sizeof(*ctx));
}
