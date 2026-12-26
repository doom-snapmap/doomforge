/* core_archive.c -- Warm libsnapmap_core stock archive queries, offline unit
 * slicing, and standalone .mega2 virtual texture page decoding via idjxr HDP.
 */
#include "core_internal.h"

#include <math.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#include "modbundle.h"
#include "modprog.h"
#include "modsalt.h"
#include "modstock.h"
#include "modunit.h"

/* third_party/idjxr/hdp.c interface */
typedef struct hdp_hdr {
    int subversion;
    int overlap;
    int rbswap;
    int alpha;
    int cf;
    int bd;
    int trimflex;
} hdp_hdr;

typedef struct hdp_enc {
    int qp_y;
    int qp_uv;
    int qp_a;
    int subband;
    int cf_internal;
} hdp_enc;

int hdp_decode(const unsigned char *stream, int len, const hdp_hdr *p,
               int w, int h, int bRGB, unsigned char *out);
int hdp_encode(const unsigned char *in, const hdp_hdr *p, const hdp_enc *e,
               int w, int h, int bRGB, unsigned char *outbuf, int cap);

/* -------------------------------------------------------------------------
 * Stock archive queries (exists, read, identify, prefix/glob list)
 * ------------------------------------------------------------------------- */

int df_core_stock_exists(const df_core_ctx_t *ctx, const char *resource_path)
{
    if (!resource_path || !resource_path[0]) return 0;
    if (sh_modprog_owns(resource_path)) return 1;
    if (!ctx || !ctx->has_doom_install) return 0;
    return sh_modstock_exists(resource_path) == 1;
}

/* Copy process-heap buffers returned by sh_modstock_read / sh_modprog_read into
 * a CRT malloc buffer (with trailing NUL byte) so callers can safely free() under /MT. */
static int copy_process_heap_to_malloc(unsigned char *heap_buf, size_t len,
                                       unsigned char **out_bytes, size_t *out_len)
{
    unsigned char *copy = (unsigned char *)malloc(len + 1);
    if (!copy) {
        if (heap_buf) HeapFree(GetProcessHeap(), 0, heap_buf);
        return 0;
    }
    if (len > 0 && heap_buf) memcpy(copy, heap_buf, len);
    copy[len] = '\0';
    if (heap_buf) HeapFree(GetProcessHeap(), 0, heap_buf);
    *out_bytes = copy;
    *out_len = len;
    return 1;
}

int df_core_stock_read(const df_core_ctx_t *ctx, const char *resource_path,
                       unsigned char **out_bytes, size_t *out_len)
{
    unsigned char *raw = NULL;
    size_t raw_len = 0;
    char sha[SH_MB_HASH_HEX + 1] = {0};
    unsigned long long sz = 0;

    if (!out_bytes || !out_len || !resource_path || !resource_path[0]) return 0;
    *out_bytes = NULL;
    *out_len = 0;

    if (sh_modprog_owns(resource_path)) {
        if (sh_modprog_read(resource_path, &raw, &raw_len) != SH_MB_STOCK_OK) return 0;
        return copy_process_heap_to_malloc(raw, raw_len, out_bytes, out_len);
    }
    if (!ctx || !ctx->has_doom_install) return 0;
    if (sh_modstock_identify(resource_path, sha, &sz) != SH_MB_STOCK_OK) return 0;
    if (sh_modstock_read(resource_path, sha, &raw, &raw_len) != SH_MB_STOCK_OK) return 0;
    return copy_process_heap_to_malloc(raw, raw_len, out_bytes, out_len);
}

int df_core_stock_identify(const df_core_ctx_t *ctx, const char *resource_path, df_stock_info_t *out_info)
{
    unsigned long long sz = 0;
    if (!out_info || !resource_path || !resource_path[0]) return 0;
    memset(out_info, 0, sizeof(*out_info));

    if (sh_modprog_owns(resource_path)) {
        unsigned char *raw = NULL;
        size_t len = 0;
        if (sh_modprog_read(resource_path, &raw, &len) != SH_MB_STOCK_OK || !raw) return 0;
        df_core_sha256_hex(raw, len, out_info->sha256);
        HeapFree(GetProcessHeap(), 0, raw);
        strncpy_s(out_info->container, sizeof(out_info->container), SH_MODPROG_CONTAINER, _TRUNCATE);
        out_info->size = (uint64_t)len;
        return 1;
    }

    if (!ctx || !ctx->has_doom_install) return 0;
    if (sh_modstock_identify(resource_path, out_info->sha256, &sz) != SH_MB_STOCK_OK) return 0;
    if (sh_modstock_container(resource_path, out_info->sha256,
                              out_info->container, sizeof(out_info->container)) != SH_MB_STOCK_OK) {
        strncpy_s(out_info->container, sizeof(out_info->container), "loose", _TRUNCATE);
    }
    out_info->size = (uint64_t)sz;
    return 1;
}

static char fold_stock_char(char c)
{
    if (c >= 'A' && c <= 'Z') return (char)(c - 'A' + 'a');
    return c == '\\' ? '/' : c;
}

static int glob_match_folded(const char *pat, const char *str)
{
    const char *star_pat = NULL;
    const char *star_str = NULL;
    while (*str) {
        if (*pat == '*') {
            while (*pat == '*') pat++;
            if (!*pat) return 1;
            star_pat = pat;
            star_str = str;
        } else if (*pat == '?' || *pat == *str) {
            pat++;
            str++;
        } else if (star_pat) {
            pat = star_pat;
            str = ++star_str;
        } else {
            return 0;
        }
    }
    while (*pat == '*') pat++;
    return *pat == '\0';
}

typedef struct stock_collect_s {
    df_stock_list_t *out;
    const char *glob_pattern;
    int has_glob;
    int oom;
} stock_collect_t;

static void stock_collect_cb(void *context, const char *path)
{
    stock_collect_t *sc = (stock_collect_t *)context;
    char *copy;
    if (!sc || sc->oom || !path) return;
    if (sc->has_glob && !glob_match_folded(sc->glob_pattern, path)) return;

    if (sc->out->count == sc->out->cap) {
        size_t next_cap = sc->out->cap ? sc->out->cap * 2 : 64;
        char **next = (char **)realloc(sc->out->paths, next_cap * sizeof(char *));
        if (!next) { sc->oom = 1; return; }
        sc->out->paths = next;
        sc->out->cap = next_cap;
    }
    copy = df_core_strdup(path);
    if (!copy) { sc->oom = 1; return; }
    sc->out->paths[sc->out->count++] = copy;
}

static int __cdecl cmp_cstr_ptr(const void *a, const void *b)
{
    const char *sa = *(const char *const *)a;
    const char *sb = *(const char *const *)b;
    return strcmp(sa, sb);
}

void df_stock_list_free(df_stock_list_t *list)
{
    size_t i;
    if (!list) return;
    for (i = 0; i < list->count; i++) free(list->paths[i]);
    free(list->paths);
    memset(list, 0, sizeof(*list));
}

int df_core_stock_list(const df_core_ctx_t *ctx, const char *prefix_or_glob, df_stock_list_t *out_list)
{
    char folded[4097];
    char prefix[4097];
    size_t i, n, prefix_len = 0;
    int has_glob = 0;
    stock_collect_t sc;

    if (!out_list) return 0;
    memset(out_list, 0, sizeof(*out_list));
    if (!ctx || !ctx->initialized) return 0;

    n = prefix_or_glob ? strlen(prefix_or_glob) : 0;
    if (n >= sizeof(folded)) return 0;
    for (i = 0; i < n; i++) {
        folded[i] = fold_stock_char(prefix_or_glob[i]);
        if (!has_glob) {
            if (folded[i] == '*' || folded[i] == '?') {
                has_glob = 1;
            } else {
                prefix[prefix_len++] = folded[i];
            }
        }
    }
    folded[n] = '\0';
    prefix[prefix_len] = '\0';

    sc.out = out_list;
    sc.glob_pattern = folded;
    sc.has_glob = has_glob;
    sc.oom = 0;

    if (ctx->has_doom_install) {
        if (sh_modstock_list(prefix, stock_collect_cb, &sc) != SH_MB_STOCK_OK) {
            df_stock_list_free(out_list);
            return 0;
        }
    } else {
        sh_modprog_list(prefix, stock_collect_cb, &sc);
    }

    if (sc.oom) {
        df_stock_list_free(out_list);
        return 0;
    }

    /* Sort and deduplicate rows present in both snap_gameresources and gameresources. */
    if (out_list->count > 1) {
        size_t w = 1;
        qsort(out_list->paths, out_list->count, sizeof(char *), cmp_cstr_ptr);
        for (i = 1; i < out_list->count; i++) {
            if (strcmp(out_list->paths[i], out_list->paths[w - 1]) == 0) {
                free(out_list->paths[i]);
            } else {
                out_list->paths[w++] = out_list->paths[i];
            }
        }
        out_list->count = w;
    }
    return 1;
}

/* -------------------------------------------------------------------------
 * Offline unit slicing via libsnapmap_core modunit
 * ------------------------------------------------------------------------- */

static int unit_stock_resolver_cb(void *ctx, const char *request)
{
    const df_core_ctx_t *core = (const df_core_ctx_t *)ctx;
    if (sh_modprog_owns(request)) return 1;
    if (!core || !core->has_doom_install) return 1;
    return sh_modstock_exists(request);
}

static int unit_game_cb(void *context, const char *request,
                        char sha256[SH_MB_HASH_HEX + 1], char *source, size_t cap)
{
    const df_core_ctx_t *core = (const df_core_ctx_t *)context;
    unsigned long long sz = 0;
    int got;

    if (sh_modprog_owns(request)) {
        unsigned char *bytes = NULL;
        size_t len = 0;
        if (sh_modprog_read(request, &bytes, &len) != SH_MB_STOCK_OK || !bytes) return -1;
        df_core_sha256_hex(bytes, len, sha256);
        HeapFree(GetProcessHeap(), 0, bytes);
        strncpy_s(source, cap, SH_MODPROG_CONTAINER, _TRUNCATE);
        return 1;
    }
    if (!core || !core->has_doom_install) return 0;
    got = sh_modstock_exists(request);
    if (got != 1) return got;
    if (sh_modstock_identify(request, sha256, &sz) != SH_MB_STOCK_OK) return -1;
    if (sh_modstock_container(request, sha256, source, cap) != SH_MB_STOCK_OK) {
        strncpy_s(source, cap, "loose", _TRUNCATE);
    }
    return 1;
}

void df_unit_slice_list_free(df_unit_slice_list_t *list)
{
    size_t i;
    if (!list) return;
    for (i = 0; i < list->count; i++) free(list->items[i].manifest_json);
    free(list->items);
    memset(list, 0, sizeof(*list));
}

int df_core_slice_units(df_core_ctx_t *ctx, const char *mod_dir,
                        const char *const *roots, size_t root_count,
                        const char *out_units_dir,
                        df_unit_slice_list_t *out_slices, df_diag_list_t *diags)
{
    sh_mb_bundle b;
    sh_mb_resolver resolver;
    sh_unit_env env;
    const char **auto_roots = NULL;
    const char *const *use_roots = roots;
    size_t use_count = root_count;
    sh_unit *units = NULL;
    char *why = NULL;
    size_t i;
    int ok = 0;

    if (out_slices) memset(out_slices, 0, sizeof(*out_slices));
    if (!ctx || !ctx->initialized || !mod_dir || !mod_dir[0] || !out_slices) {
        df_diag_add(diags, 1, DF_SEV_ERROR, "DF_SLICE_INVALID_ARGS", mod_dir, 0,
                    "Invalid arguments passed to df_core_slice_units.");
        return 0;
    }

    resolver.stock = unit_stock_resolver_cb;
    resolver.stock_context = ctx;

    if (!sh_mb_build(mod_dir, NULL, &resolver, &b)) {
        const char *first = sh_mb_first_cause(&b);
        if (first && strstr(first, "has not been scanned yet")) {
            char fresh_salt[SH_SALT_LEN + 1] = {0};
            sh_mb_free(&b);
            if (!sh_salt_generate(fresh_salt) || !sh_mb_build(mod_dir, fresh_salt, &resolver, &b)) {
                df_diag_add(diags, 1, DF_SEV_ERROR, "L1_RULE46_BUILD_FAILED", mod_dir, 0, sh_mb_first_cause(&b));
                sh_mb_free(&b);
                return 0;
            }
        } else {
            df_diag_add(diags, 1, DF_SEV_ERROR, "L1_RULE46_BUILD_FAILED", mod_dir, 0, first);
            sh_mb_free(&b);
            return 0;
        }
    }

    if (!use_roots || use_count == 0) {
        static const char *const obj_types[] = { "snapModule", "snapEditorEntityDef", "entityDef" };
        size_t t, cap = b.file_count + 3;
        auto_roots = (const char **)calloc(cap, sizeof(const char *));
        if (!auto_roots) {
            sh_mb_free(&b);
            return 0;
        }
        use_count = 0;
        for (t = 0; t < 3; t++) {
            for (i = 0; i < b.file_count; i++) {
                const sh_mb_file *f = &b.files[i];
                if (f->absent || f->cls != SH_MB_CLASS_ADD || !f->pname || !f->ptype) continue;
                if (_stricmp(f->ptype, obj_types[t]) != 0) continue;
                auto_roots[use_count++] = f->pname;
            }
        }
        auto_roots[use_count++] = SH_UNIT_ROOT_SUPPORT;
        auto_roots[use_count++] = SH_UNIT_ROOT_MAP;
        use_roots = auto_roots;
    }

    units = (sh_unit *)calloc(use_count ? use_count : 1, sizeof(sh_unit));
    if (!units) goto cleanup;

    memset(&env, 0, sizeof(env));
    env.game = unit_game_cb;
    env.game_context = ctx;

    if (!sh_unit_of_many(&b, mod_dir, use_roots, use_count, &env, units, &why)) {
        df_diag_add(diags, 1, DF_SEV_ERROR, "DF_SLICE_FAILED", mod_dir, 0,
                    why ? why : "Failed to slice mod units.");
        goto cleanup;
    }

    if (out_units_dir && out_units_dir[0]) {
        if (!df_core_ensure_dir_recursive(out_units_dir)) {
            df_diag_add(diags, 0, DF_SEV_ERROR, "DF_SLICE_WRITE_FAILED", out_units_dir, 0,
                        "Could not create unit output directory.");
            goto cleanup_units;
        }
    }

    out_slices->items = (df_unit_slice_t *)calloc(use_count ? use_count : 1, sizeof(df_unit_slice_t));
    if (!out_slices->items) goto cleanup_units;

    for (i = 0; i < use_count; i++) {
        df_unit_slice_t *dst = &out_slices->items[out_slices->count];
        /* When auto-discovering roots, skip empty support/map slices unless no non-empty slice exists. */
        if (auto_roots && units[i].empty && i + 1 < use_count) {
            continue;
        }
        if (auto_roots && units[i].empty && out_slices->count > 0) {
            continue;
        }
        dst->kind = units[i].kind;
        dst->empty = units[i].empty;
        dst->absent_root = units[i].absent_root;
        strncpy_s(dst->root, sizeof(dst->root), units[i].root ? units[i].root : use_roots[i], _TRUNCATE);
        strncpy_s(dst->hash, sizeof(dst->hash), units[i].hash, _TRUNCATE);
        dst->file_count = units[i].files;
        dst->pointer_count = units[i].pointers;
        dst->byte_size = (uint64_t)units[i].bytes;
        dst->manifest_json = units[i].manifest ? df_core_strndup(units[i].manifest, units[i].manifest_len) : df_core_strdup("");
        if (!dst->manifest_json) goto cleanup_units;

        if (out_units_dir && out_units_dir[0] && units[i].manifest && units[i].hash[0]) {
            char unit_path[1400];
            snprintf(unit_path, sizeof(unit_path), "%s\\%s.json", out_units_dir, units[i].hash);
            if (!df_core_atomic_write_bytes(unit_path, units[i].manifest, units[i].manifest_len)) {
                df_diag_add(diags, 0, DF_SEV_ERROR, "DF_SLICE_WRITE_FAILED", unit_path, 0,
                            "Could not write unit manifest JSON.");
                goto cleanup_units;
            }
        }
        out_slices->count++;
    }
    ok = 1;

cleanup_units:
    for (i = 0; i < use_count; i++) sh_unit_free(&units[i]);
    if (!ok) df_unit_slice_list_free(out_slices);
cleanup:
    free(units);
    free(why);
    free((void *)auto_roots);
    sh_unit_forget();
    sh_mb_free(&b);
    return ok;
}

/* -------------------------------------------------------------------------
 * Standalone HDP plane codec & .mega2 virtual texture tile decoder
 * ------------------------------------------------------------------------- */

int df_core_hdp_decode_plane(const unsigned char *stream, int len,
                             int subversion, int overlap, int rbswap, int alpha,
                             int cf, int bd, int trimflex,
                             int width, int height, int rgb_order,
                             unsigned char *out_rgba)
{
    hdp_hdr hdr;
    if (!stream || len <= 0 || width <= 0 || height <= 0 || !out_rgba) return 0;
    hdr.subversion = subversion;
    hdr.overlap = overlap;
    hdr.rbswap = rbswap;
    hdr.alpha = alpha;
    hdr.cf = cf;
    hdr.bd = bd;
    hdr.trimflex = trimflex;
    return hdp_decode(stream, len, &hdr, width, height, rgb_order, out_rgba) == 0;
}

static int hdp_qp_uv(int q)
{
    if (q < 16) return 2 * q;
    if (q <= 48) return (q + 18 < 255) ? (q + 18) : 255;
    return (q + 20 < 255) ? (q + 20) : 255;
}

int df_core_hdp_encode_plane(const unsigned char *rgba, int width, int height,
                             int quality, int rgb_order,
                             unsigned char *out_stream, int out_cap)
{
    hdp_hdr hdr;
    hdp_enc enc;
    int q = quality > 0 ? quality : 0x1E;
    if (!rgba || width <= 0 || height <= 0 || !out_stream || out_cap <= 0) return -1;

    hdr.subversion = 1;
    hdr.overlap = 1;
    hdr.rbswap = 0;
    hdr.alpha = 1;
    hdr.cf = 7; /* CF_RGB */
    hdr.bd = 1; /* BD_8 */
    hdr.trimflex = 0;

    enc.qp_y = q;
    enc.qp_uv = hdp_qp_uv(q);
    enc.qp_a = q;
    enc.subband = 1;     /* SB_NO_FLEXBITS */
    enc.cf_internal = 3; /* YUV_444 */

    return hdp_encode(rgba, &hdr, &enc, width, height, rgb_order, out_stream, out_cap);
}

#define MEGA2_MAGIC      0xA63FBB21u
#define MEGA2_VERSION    2u
#define MEGA2_HDR_BYTES  0x170u
#define MEGA2_PAGE_FULL  128u
#define MEGA2_PAGE_CORE  120u
#define MEGA2_BORDER     4u
#define MEGA2_EMPTY_CELL 0xFFFFFFFFu

static uint32_t rd_le32(const unsigned char *p)
{
    return (uint32_t)p[0] | ((uint32_t)p[1] << 8) | ((uint32_t)p[2] << 16) | ((uint32_t)p[3] << 24);
}

static uint64_t rd_le64(const unsigned char *p)
{
    return (uint64_t)rd_le32(p) | ((uint64_t)rd_le32(p + 4) << 32);
}

static uint16_t rd_be16(const unsigned char *p)
{
    return (uint16_t)(((unsigned)p[0] << 8) | (unsigned)p[1]);
}

static int parse_mega2_header_file(FILE *f, uint64_t *out_file_bytes,
                                   unsigned char hdr[MEGA2_HDR_BYTES],
                                   df_mega2_info_t *out_info,
                                   const char *path, df_diag_list_t *diags)
{
    long long end_pos;
    uint64_t file_bytes;
    uint32_t magic, ver, levels, page_count, cell_count;
    uint64_t table_off, index_off;

    if (_fseeki64(f, 0, SEEK_END) != 0) return 0;
    end_pos = _ftelli64(f);
    if (end_pos < (long long)MEGA2_HDR_BYTES) {
        df_diag_add(diags, 3, DF_SEV_ERROR, "DF_MEGA2_TRUNCATED", path, 0,
                    "File is smaller than the 0x170-byte .mega2 header.");
        return 0;
    }
    file_bytes = (uint64_t)end_pos;
    if (_fseeki64(f, 0, SEEK_SET) != 0 || fread(hdr, 1, MEGA2_HDR_BYTES, f) != MEGA2_HDR_BYTES) {
        df_diag_add(diags, 3, DF_SEV_ERROR, "DF_MEGA2_READ_FAILED", path, 0,
                    "Could not read .mega2 header.");
        return 0;
    }

    magic = rd_le32(hdr + 0x00);
    ver = rd_le32(hdr + 0x04);
    levels = rd_le32(hdr + 0x0C);
    table_off = rd_le64(hdr + 0x38);
    index_off = rd_le64(hdr + 0x40);
    page_count = rd_le32(hdr + 0x48);
    cell_count = rd_le32(hdr + 0x4C);

    if (magic != MEGA2_MAGIC || ver != MEGA2_VERSION) {
        df_diag_add(diags, 3, DF_SEV_ERROR, "DF_MEGA2_BAD_MAGIC", path, 0,
                    "Not a DOOM 2016 version-2 .mega2 virtual texture container.");
        return 0;
    }
    if (levels == 0 || levels > 12 ||
        index_off > file_bytes || table_off > file_bytes ||
        (uint64_t)cell_count > (file_bytes - index_off) / 4u ||
        (uint64_t)page_count > (file_bytes - table_off) / 16u) {
        df_diag_add(diags, 3, DF_SEV_ERROR, "DF_MEGA2_CORRUPT_TABLES", path, 0,
                    "Corrupt level count, cell index offset, or page table bounds in .mega2 header.");
        return 0;
    }

    if (out_file_bytes) *out_file_bytes = file_bytes;
    if (out_info) {
        out_info->version = ver;
        out_info->num_levels = levels;
        out_info->page_count = page_count;
        out_info->cell_count = cell_count;
        out_info->index_offset = index_off;
        out_info->table_offset = table_off;
    }
    return 1;
}

int df_core_mega2_inspect(const char *mega2_path, df_mega2_info_t *out_info, df_diag_list_t *diags)
{
    FILE *f = NULL;
    unsigned char hdr[MEGA2_HDR_BYTES];
    int ok;
    if (out_info) memset(out_info, 0, sizeof(*out_info));
    if (!mega2_path || !mega2_path[0]) return 0;
    if (fopen_s(&f, mega2_path, "rb") != 0 || !f) {
        df_diag_add(diags, 3, DF_SEV_ERROR, "DF_MEGA2_OPEN_FAILED", mega2_path, 0,
                    "Could not open .mega2 file.");
        return 0;
    }
    ok = parse_mega2_header_file(f, NULL, hdr, out_info, mega2_path, diags);
    fclose(f);
    return ok;
}

int df_core_mega2_decode_tile(const char *mega2_path, uint32_t level,
                              uint32_t tile_x, uint32_t tile_y,
                              df_mega2_channel_t channel, int crop_border_120,
                              unsigned char **out_rgba, int *out_width, int *out_height,
                              df_diag_list_t *diags)
{
    FILE *f = NULL;
    unsigned char hdr[MEGA2_HDR_BYTES];
    df_mega2_info_t info;
    uint64_t file_bytes = 0;
    const unsigned char *lv;
    uint32_t lx, ly, lw, lh, first_cell, lv_count;
    uint32_t local_x, local_y, cell_idx, page_id = 0;
    unsigned char pid_buf[4];
    unsigned char pt_buf[16];
    uint64_t page_off, page_size;
    unsigned char *page_buf = NULL;
    unsigned char *planes = NULL;
    unsigned char *dst = NULL;
    uint16_t l0, l1, l2, l3, lx_extra;
    unsigned char flags, absent, cover_byte;
    const unsigned char *s_p0, *s_p1, *s_p2, *s_cover = NULL;
    size_t pos;
    int need_p0 = 0, need_p1 = 0, need_p2 = 0;
    int out_w, out_h;
    int ok = 0;

    if (out_rgba) *out_rgba = NULL;
    if (out_width) *out_width = 0;
    if (out_height) *out_height = 0;
    if (!mega2_path || !mega2_path[0] || !out_rgba) return 0;

    if (fopen_s(&f, mega2_path, "rb") != 0 || !f) {
        df_diag_add(diags, 3, DF_SEV_ERROR, "DF_MEGA2_OPEN_FAILED", mega2_path, 0,
                    "Could not open .mega2 file.");
        return 0;
    }
    if (!parse_mega2_header_file(f, &file_bytes, hdr, &info, mega2_path, diags)) {
        fclose(f);
        return 0;
    }
    if (level >= info.num_levels) {
        df_diag_add(diags, 3, DF_SEV_ERROR, "DF_MEGA2_BAD_LEVEL", mega2_path, 0,
                    "Requested mip level exceeds .mega2 num_levels.");
        fclose(f);
        return 0;
    }

    lv = hdr + 0x50 + (size_t)level * 0x18u;
    lx = rd_le32(lv + 0x00);
    ly = rd_le32(lv + 0x04);
    lw = rd_le32(lv + 0x08);
    lh = rd_le32(lv + 0x0C);
    first_cell = rd_le32(lv + 0x10);
    lv_count = rd_le32(lv + 0x14);

    if (lw == 0 || lh == 0 || (uint64_t)first_cell + (uint64_t)lw * (uint64_t)lh > info.cell_count ||
        lv_count < lw * lh) {
        df_diag_add(diags, 3, DF_SEV_ERROR, "DF_MEGA2_BAD_LEVEL_TABLE", mega2_path, 0,
                    "Invalid level descriptor in .mega2 header.");
        fclose(f);
        return 0;
    }

    /* Accept either global family coordinates [lx..lx+lw) or shard-local coordinates [0..lw). */
    if (tile_x >= lx && tile_x < lx + lw && tile_y >= ly && tile_y < ly + lh) {
        local_x = tile_x - lx;
        local_y = tile_y - ly;
    } else if (tile_x < lw && tile_y < lh) {
        local_x = tile_x;
        local_y = tile_y;
    } else {
        df_diag_add(diags, 3, DF_SEV_ERROR, "DF_MEGA2_TILE_OUT_OF_RANGE", mega2_path, 0,
                    "Requested tile coordinates fall outside this .mega2 shard.");
        fclose(f);
        return 0;
    }

    cell_idx = first_cell + local_y * lw + local_x;
    if (_fseeki64(f, (long long)(info.index_offset + (uint64_t)cell_idx * 4u), SEEK_SET) != 0 ||
        fread(pid_buf, 1, 4, f) != 4) {
        df_diag_add(diags, 3, DF_SEV_ERROR, "DF_MEGA2_READ_FAILED", mega2_path, 0,
                    "Could not read cell index entry.");
        fclose(f);
        return 0;
    }
    page_id = rd_le32(pid_buf);
    if (page_id == MEGA2_EMPTY_CELL || page_id >= info.page_count) {
        df_diag_add(diags, 3, DF_SEV_WARNING, "DF_MEGA2_EMPTY_TILE", mega2_path, 0,
                    "Requested .mega2 cell is unallocated (0xFFFFFFFF).");
        fclose(f);
        return 0;
    }

    if (_fseeki64(f, (long long)(info.table_offset + (uint64_t)page_id * 16u), SEEK_SET) != 0 ||
        fread(pt_buf, 1, 16, f) != 16) {
        df_diag_add(diags, 3, DF_SEV_ERROR, "DF_MEGA2_READ_FAILED", mega2_path, 0,
                    "Could not read page table entry.");
        fclose(f);
        return 0;
    }
    page_off = rd_le64(pt_buf + 0);
    page_size = rd_le64(pt_buf + 8);
    if (page_size < 16u || page_size > (16ull << 20) ||
        page_off > file_bytes || page_size > file_bytes - page_off) {
        df_diag_add(diags, 3, DF_SEV_ERROR, "DF_MEGA2_CORRUPT_PAGE_ENTRY", mega2_path, 0,
                    "Invalid page payload offset or size in .mega2 page table.");
        fclose(f);
        return 0;
    }

    page_buf = (unsigned char *)malloc((size_t)page_size);
    if (!page_buf) {
        fclose(f);
        return 0;
    }
    if (_fseeki64(f, (long long)page_off, SEEK_SET) != 0 ||
        fread(page_buf, 1, (size_t)page_size, f) != (size_t)page_size) {
        free(page_buf);
        fclose(f);
        df_diag_add(diags, 3, DF_SEV_ERROR, "DF_MEGA2_READ_FAILED", mega2_path, 0,
                    "Could not read stored page bytes.");
        return 0;
    }
    fclose(f);
    f = NULL;

    /* Parse the 16-byte stored page header (DOOM 2016 build 13954591 contract). */
    flags = page_buf[3];
    l0 = rd_be16(page_buf + 4);
    l1 = rd_be16(page_buf + 6);
    l2 = rd_be16(page_buf + 8);
    l3 = rd_be16(page_buf + 10);
    lx_extra = rd_be16(page_buf + 12);
    absent = page_buf[14];
    cover_byte = page_buf[15];

    pos = 16u;
    if (pos + l0 + l1 + l2 + lx_extra + l3 > (size_t)page_size) {
        df_diag_add(diags, 3, DF_SEV_ERROR, "DF_MEGA2_CORRUPT_PAGE_HEADER", mega2_path, 0,
                    "Stored page stream lengths exceed page payload size.");
        goto done;
    }
    s_p0 = page_buf + pos; pos += l0;
    s_p1 = page_buf + pos; pos += l1;
    s_p2 = page_buf + pos; pos += l2;
    pos += lx_extra;
    pos += l3;
    if ((flags & 0x08u) && !(absent & 0x20u)) {
        if (pos + 0x800u > (size_t)page_size) {
            df_diag_add(diags, 3, DF_SEV_ERROR, "DF_MEGA2_CORRUPT_COVER_STREAM", mega2_path, 0,
                        "Stored page is missing its 2048-byte coverage bitmap.");
            goto done;
        }
        s_cover = page_buf + pos;
    }

    planes = (unsigned char *)calloc(3u * MEGA2_PAGE_FULL * MEGA2_PAGE_FULL * 4u, 1);
    if (!planes) goto done;

    switch (channel) {
    case DF_MEGA2_CH_ALBEDO:     need_p0 = 1; break;
    case DF_MEGA2_CH_NORMAL:     need_p0 = 1; need_p1 = 1; break;
    case DF_MEGA2_CH_SPECULAR:   need_p1 = 1; break;
    case DF_MEGA2_CH_SMOOTHNESS: need_p2 = 1; break;
    case DF_MEGA2_CH_RAW_P0:     need_p0 = 1; break;
    case DF_MEGA2_CH_RAW_P1:     need_p1 = 1; break;
    case DF_MEGA2_CH_RAW_P2:     need_p2 = 1; break;
    default:                     need_p0 = 1; break;
    }

    if (need_p0 && !(absent & 0x01u) && l0 > 0) {
        if (!df_core_hdp_decode_plane(s_p0, (int)l0, 0, 1, 0, 1, 7, 1, 0,
                                      (int)MEGA2_PAGE_FULL, (int)MEGA2_PAGE_FULL, 1,
                                      planes)) {
            df_diag_add(diags, 3, DF_SEV_ERROR, "DF_MEGA2_HDP_DECODE_FAILED", mega2_path, 0,
                        "HDP plane 0 failed to decode.");
            goto done;
        }
    }
    if (need_p1 && !(absent & 0x02u) && l1 > 0) {
        if (!df_core_hdp_decode_plane(s_p1, (int)l1, 0, 1, 0, 1, 7, 1, 0,
                                      (int)MEGA2_PAGE_FULL, (int)MEGA2_PAGE_FULL, 1,
                                      planes + MEGA2_PAGE_FULL * MEGA2_PAGE_FULL * 4u)) {
            df_diag_add(diags, 3, DF_SEV_ERROR, "DF_MEGA2_HDP_DECODE_FAILED", mega2_path, 0,
                        "HDP plane 1 failed to decode.");
            goto done;
        }
    }
    if (need_p2 && !(absent & 0x04u) && l2 > 0) {
        if (!df_core_hdp_decode_plane(s_p2, (int)l2, 0, 1, 0, 1, 7, 1, 0,
                                      (int)MEGA2_PAGE_FULL, (int)MEGA2_PAGE_FULL, 1,
                                      planes + 2u * MEGA2_PAGE_FULL * MEGA2_PAGE_FULL * 4u)) {
            df_diag_add(diags, 3, DF_SEV_ERROR, "DF_MEGA2_HDP_DECODE_FAILED", mega2_path, 0,
                        "HDP plane 2 failed to decode.");
            goto done;
        }
    }

    /* Apply engine coverage bit rule onto plane 2 channel 2 (B) and compute albedo coverage. */
    {
        unsigned char *p2 = planes + 2u * MEGA2_PAGE_FULL * MEGA2_PAGE_FULL * 4u;
        size_t px, total_px = (size_t)MEGA2_PAGE_FULL * MEGA2_PAGE_FULL;
        if (!(flags & 0x08u)) {
            for (px = 0; px < total_px; px++) p2[px * 4u + 2u] = 255u;
        } else if (absent & 0x20u) {
            for (px = 0; px < total_px; px++) {
                p2[px * 4u + 2u] = ((cover_byte >> (px & 7u)) & 1u) ? 255u : 0u;
            }
        } else if (s_cover) {
            for (px = 0; px < total_px; px++) {
                p2[px * 4u + 2u] = ((s_cover[px >> 3u] >> (px & 7u)) & 1u) ? 255u : 0u;
            }
        }
    }

    out_w = crop_border_120 ? (int)MEGA2_PAGE_CORE : (int)MEGA2_PAGE_FULL;
    out_h = out_w;
    dst = (unsigned char *)malloc((size_t)out_w * (size_t)out_h * 4u);
    if (!dst) goto done;

    {
        const unsigned char *p0 = planes;
        const unsigned char *p1 = planes + MEGA2_PAGE_FULL * MEGA2_PAGE_FULL * 4u;
        const unsigned char *p2 = planes + 2u * MEGA2_PAGE_FULL * MEGA2_PAGE_FULL * 4u;
        unsigned start = crop_border_120 ? MEGA2_BORDER : 0u;
        int y, x;
        for (y = 0; y < out_h; y++) {
            for (x = 0; x < out_w; x++) {
                size_t si = ((size_t)((unsigned)y + start) * MEGA2_PAGE_FULL + ((unsigned)x + start)) * 4u;
                unsigned char *d = dst + ((size_t)y * (size_t)out_w + (size_t)x) * 4u;
                switch (channel) {
                case DF_MEGA2_CH_ALBEDO:
                    d[0] = p0[si + 0];
                    d[1] = p0[si + 1];
                    d[2] = p0[si + 2];
                    d[3] = p2[si + 2];
                    break;
                case DF_MEGA2_CH_NORMAL: {
                    unsigned char nx = p0[si + 3];
                    unsigned char ny = p1[si + 3];
                    float fx = (float)nx * (2.0f / 255.0f) - 1.0f;
                    float fy = (float)ny * (2.0f / 255.0f) - 1.0f;
                    float z2 = 1.0f - fx * fx - fy * fy;
                    float fz = z2 > 0.0f ? sqrtf(z2) : 0.0f;
                    int nz = (int)(fz * 127.5f + 127.5f + 0.5f);
                    if (nz < 0) nz = 0;
                    else if (nz > 255) nz = 255;
                    d[0] = nx;
                    d[1] = ny;
                    d[2] = (unsigned char)nz;
                    d[3] = 255u;
                    break;
                }
                case DF_MEGA2_CH_SPECULAR:
                    d[0] = p1[si + 0];
                    d[1] = p1[si + 1];
                    d[2] = p1[si + 2];
                    d[3] = 255u;
                    break;
                case DF_MEGA2_CH_SMOOTHNESS:
                    d[0] = p2[si + 3];
                    d[1] = p2[si + 3];
                    d[2] = p2[si + 3];
                    d[3] = 255u;
                    break;
                case DF_MEGA2_CH_RAW_P0:
                    memcpy(d, p0 + si, 4);
                    break;
                case DF_MEGA2_CH_RAW_P1:
                    memcpy(d, p1 + si, 4);
                    break;
                case DF_MEGA2_CH_RAW_P2:
                    memcpy(d, p2 + si, 4);
                    break;
                default:
                    d[0] = p0[si + 0];
                    d[1] = p0[si + 1];
                    d[2] = p0[si + 2];
                    d[3] = 255u;
                    break;
                }
            }
        }
    }

    *out_rgba = dst;
    dst = NULL;
    if (out_width) *out_width = out_w;
    if (out_height) *out_height = out_h;
    ok = 1;

done:
    if (f) fclose(f);
    free(dst);
    free(planes);
    free(page_buf);
    return ok;
}
