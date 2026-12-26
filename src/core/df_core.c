/* df_core.c -- Phase 0 baseline implementation of df_core.h; expanded in Phase 1 (p1-core-bridge). */
#define WIN32_LEAN_AND_MEAN
#include "df_core.h"

#include <windows.h>
#include <shlobj.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#include "modbundle.h"
#include "modlook.h"
#include "modprog.h"
#include "modsalt.h"
#include "modstock.h"
#include "sdk.h"
#include "script/script_compile.h"

typedef struct hdp_hdr {
    int subversion;
    int overlap;
    int rbswap;
    int alpha;
    int cf;
    int bd;
    int trimflex;
} hdp_hdr;

int hdp_decode(const unsigned char *stream, int len, const hdp_hdr *p,
               int w, int h, int bRGB, unsigned char *out);

static char *df_strdup_safe(const char *s)
{
    if (!s) return NULL;
    size_t n = strlen(s);
    char *p = (char *)malloc(n + 1);
    if (p) memcpy(p, s, n + 1);
    return p;
}

void df_diag_list_init(df_diag_list_t *list)
{
    if (!list) return;
    memset(list, 0, sizeof(*list));
}

void df_diag_list_free(df_diag_list_t *list)
{
    if (!list) return;
    for (size_t i = 0; i < list->count; i++) {
        free(list->items[i].code);
        free(list->items[i].file);
        free(list->items[i].message);
        free(list->items[i].fix.kind);
        free(list->items[i].fix.target_path);
        free(list->items[i].fix.selector);
        free(list->items[i].fix.replacement);
        free(list->items[i].fix.summary);
    }
    free(list->items);
    memset(list, 0, sizeof(*list));
}

void df_diag_add_fix(df_diag_list_t *list, int layer, df_severity_t sev,
                     const char *code, const char *file, int line, const char *message,
                     const char *fix_kind, const char *target_path,
                     const char *selector, const char *replacement, const char *fix_summary)
{
    if (!list) return;
    if (list->count == list->cap) {
        size_t next_cap = list->cap ? list->cap * 2 : 16;
        df_diag_t *next = (df_diag_t *)realloc(list->items, next_cap * sizeof(df_diag_t));
        if (!next) return;
        list->items = next;
        list->cap = next_cap;
    }
    df_diag_t *d = &list->items[list->count++];
    memset(d, 0, sizeof(*d));
    d->layer = layer;
    d->severity = sev;
    d->code = df_strdup_safe(code ? code : "DF_GENERIC");
    d->file = df_strdup_safe(file ? file : "");
    d->line = line;
    d->message = df_strdup_safe(message ? message : "");
    if (fix_kind && fix_kind[0]) {
        d->has_fix = 1;
        d->fix.kind = df_strdup_safe(fix_kind);
        d->fix.target_path = df_strdup_safe(target_path ? target_path : "");
        d->fix.selector = df_strdup_safe(selector ? selector : "");
        d->fix.replacement = df_strdup_safe(replacement ? replacement : "");
        d->fix.summary = df_strdup_safe(fix_summary ? fix_summary : "");
    }
    if (sev == DF_SEV_ERROR) list->error_count++;
    else if (sev == DF_SEV_WARNING) list->warning_count++;
}

void df_diag_add(df_diag_list_t *list, int layer, df_severity_t sev,
                 const char *code, const char *file, int line, const char *message)
{
    df_diag_add_fix(list, layer, sev, code, file, line, message, NULL, NULL, NULL, NULL, NULL);
}

static void json_append_raw(char **buf, size_t *len, size_t *cap, const char *s)
{
    if (!s) return;
    size_t n = strlen(s);
    if (*len + n + 1 > *cap) {
        size_t next = (*cap + n + 256) * 2;
        char *p = (char *)realloc(*buf, next);
        if (!p) return;
        *buf = p;
        *cap = next;
    }
    memcpy(*buf + *len, s, n);
    *len += n;
    (*buf)[*len] = '\0';
}

static void json_append_escaped(char **buf, size_t *len, size_t *cap, const char *s)
{
    json_append_raw(buf, len, cap, "\"");
    if (s) {
        char tmp[8];
        for (const unsigned char *p = (const unsigned char *)s; *p; p++) {
            if (*p == '"') json_append_raw(buf, len, cap, "\\\"");
            else if (*p == '\\') json_append_raw(buf, len, cap, "\\\\");
            else if (*p == '\n') json_append_raw(buf, len, cap, "\\n");
            else if (*p == '\r') json_append_raw(buf, len, cap, "\\r");
            else if (*p == '\t') json_append_raw(buf, len, cap, "\\t");
            else if (*p < 0x20) {
                snprintf(tmp, sizeof(tmp), "\\u%04x", (unsigned)*p);
                json_append_raw(buf, len, cap, tmp);
            } else {
                tmp[0] = (char)*p;
                tmp[1] = '\0';
                json_append_raw(buf, len, cap, tmp);
            }
        }
    }
    json_append_raw(buf, len, cap, "\"");
}

char *df_diag_list_to_json(const df_diag_list_t *list, int ok_override)
{
    char *buf = NULL;
    size_t len = 0, cap = 0;
    char num[64];
    int ok = ok_override >= 0 ? ok_override : (list && list->error_count == 0 ? 1 : 0);

    json_append_raw(&buf, &len, &cap, "{\"ok\":");
    json_append_raw(&buf, &len, &cap, ok ? "true" : "false");
    snprintf(num, sizeof(num), ",\"errors\":%zu,\"warnings\":%zu,\"diagnostics\":[",
             list ? list->error_count : 0, list ? list->warning_count : 0);
    json_append_raw(&buf, &len, &cap, num);

    if (list) {
        for (size_t i = 0; i < list->count; i++) {
            const df_diag_t *d = &list->items[i];
            const char *sev = d->severity == DF_SEV_ERROR ? "error"
                            : d->severity == DF_SEV_WARNING ? "warning" : "info";
            if (i > 0) json_append_raw(&buf, &len, &cap, ",");
            snprintf(num, sizeof(num), "{\"layer\":%d,\"severity\":\"%s\",\"code\":", d->layer, sev);
            json_append_raw(&buf, &len, &cap, num);
            json_append_escaped(&buf, &len, &cap, d->code);
            json_append_raw(&buf, &len, &cap, ",\"file\":");
            json_append_escaped(&buf, &len, &cap, d->file);
            snprintf(num, sizeof(num), ",\"line\":%d,\"message\":", d->line);
            json_append_raw(&buf, &len, &cap, num);
            json_append_escaped(&buf, &len, &cap, d->message);
            if (d->has_fix) {
                json_append_raw(&buf, &len, &cap, ",\"suggested_fix\":{\"kind\":");
                json_append_escaped(&buf, &len, &cap, d->fix.kind);
                json_append_raw(&buf, &len, &cap, ",\"target_path\":");
                json_append_escaped(&buf, &len, &cap, d->fix.target_path);
                json_append_raw(&buf, &len, &cap, ",\"selector\":");
                json_append_escaped(&buf, &len, &cap, d->fix.selector);
                json_append_raw(&buf, &len, &cap, ",\"summary\":");
                json_append_escaped(&buf, &len, &cap, d->fix.summary);
                json_append_raw(&buf, &len, &cap, "}");
            }
            json_append_raw(&buf, &len, &cap, "}");
        }
    }
    json_append_raw(&buf, &len, &cap, "]}");
    return buf;
}

static int file_exists_ascii(const char *path)
{
    if (!path || !path[0]) return 0;
    DWORD attr = GetFileAttributesA(path);
    return attr != INVALID_FILE_ATTRIBUTES && !(attr & FILE_ATTRIBUTE_DIRECTORY);
}

int df_core_auto_detect_doom(char *out_buf, size_t cap)
{
    static const char *const candidates[] = {
        "D:\\SteamLibrary\\steamapps\\common\\DOOM",
        "C:\\Program Files (x86)\\Steam\\steamapps\\common\\DOOM",
        "C:\\SteamLibrary\\steamapps\\common\\DOOM",
        "E:\\SteamLibrary\\steamapps\\common\\DOOM"
    };
    if (!out_buf || cap == 0) return 0;
    out_buf[0] = '\0';
    const char *env = getenv("DOOM_ROOT");
    if (env && env[0]) {
        char probe[1100];
        snprintf(probe, sizeof(probe), "%s\\base\\gameresources.index", env);
        if (file_exists_ascii(probe)) {
            strncpy_s(out_buf, cap, env, _TRUNCATE);
            return 1;
        }
    }
    for (size_t i = 0; i < sizeof(candidates) / sizeof(candidates[0]); i++) {
        char probe[1100];
        snprintf(probe, sizeof(probe), "%s\\base\\gameresources.index", candidates[i]);
        if (file_exists_ascii(probe)) {
            strncpy_s(out_buf, cap, candidates[i], _TRUNCATE);
            return 1;
        }
    }
    return 0;
}

int df_core_default_mods_root(char *out_buf, size_t cap)
{
    if (!out_buf || cap == 0) return 0;
    out_buf[0] = '\0';
    const char *local = getenv("LOCALAPPDATA");
    if (!local || !local[0]) return 0;
    snprintf(out_buf, cap, "%s\\snapmap-plus\\mods", local);
    return 1;
}

static int df_stock_resolver_cb(void *ctx, const char *request)
{
    const df_core_ctx_t *core = (const df_core_ctx_t *)ctx;
    if (sh_modprog_owns(request)) return 1;
    if (!core || !core->has_doom_install) return 1;
    return sh_modstock_exists(request);
}

int df_core_init(df_core_ctx_t *ctx, const char *doom_root, const char *mods_root, df_diag_list_t *diags)
{
    if (!ctx) return 0;
    memset(ctx, 0, sizeof(*ctx));

    if (doom_root && doom_root[0]) {
        strncpy_s(ctx->doom_root, sizeof(ctx->doom_root), doom_root, _TRUNCATE);
    } else {
        df_core_auto_detect_doom(ctx->doom_root, sizeof(ctx->doom_root));
    }
    if (mods_root && mods_root[0]) {
        strncpy_s(ctx->mods_root, sizeof(ctx->mods_root), mods_root, _TRUNCATE);
    } else {
        df_core_default_mods_root(ctx->mods_root, sizeof(ctx->mods_root));
    }

    if (ctx->doom_root[0]) {
        char probe[1100];
        snprintf(probe, sizeof(probe), "%s\\base\\gameresources.index", ctx->doom_root);
        if (file_exists_ascii(probe)) {
            sh_modstock_set_install(ctx->doom_root);
            sh_modstock_register();
            ctx->has_doom_install = 1;
        } else if (diags) {
            df_diag_add(diags, 0, DF_SEV_WARNING, "DF_DOOM_NOT_FOUND", ctx->doom_root, 0,
                        "DOOM 2016 gameresources.index was not found under the requested install root.");
        }
    }

    sh_mb_set_script_check(sh_script_compile_check);
    sh_mb_set_look_compiler(sh_look_compile_notes);
    sh_mb_set_sdk_compiler(sh_sdk_build_compile);
    ctx->initialized = 1;
    return 1;
}

void df_core_shutdown(df_core_ctx_t *ctx)
{
    if (!ctx || !ctx->initialized) return;
    sh_modprog_reset();
    sh_modstock_reset();
    sh_mb_set_stock_ops(NULL);
    sh_mb_set_script_check(NULL);
    sh_mb_set_look_compiler(NULL);
    sh_mb_set_sdk_compiler(NULL);
    memset(ctx, 0, sizeof(*ctx));
}

int df_core_stock_exists(const df_core_ctx_t *ctx, const char *resource_path)
{
    if (!resource_path || !resource_path[0]) return 0;
    if (sh_modprog_owns(resource_path)) return 1;
    if (!ctx || !ctx->has_doom_install) return 0;
    return sh_modstock_exists(resource_path) == 1;
}

int df_core_stock_read(const df_core_ctx_t *ctx, const char *resource_path,
                       unsigned char **out_bytes, size_t *out_len)
{
    if (!out_bytes || !out_len || !resource_path) return 0;
    *out_bytes = NULL;
    *out_len = 0;
    if (sh_modprog_owns(resource_path)) {
        return sh_modprog_read(resource_path, out_bytes, out_len) == SH_MB_STOCK_OK;
    }
    if (!ctx || !ctx->has_doom_install) return 0;
    char sha[SH_MB_HASH_HEX + 1] = {0};
    unsigned long long sz = 0;
    if (sh_modstock_identify(resource_path, sha, &sz) != SH_MB_STOCK_OK) return 0;
    return sh_modstock_read(resource_path, sha, out_bytes, out_len) == SH_MB_STOCK_OK;
}

int df_core_hdp_decode_plane(const unsigned char *stream, int len,
                             int subversion, int overlap, int rbswap, int alpha,
                             int cf, int bd, int trimflex,
                             int width, int height, int rgb_order,
                             unsigned char *out_rgba)
{
    hdp_hdr hdr;
    hdr.subversion = subversion;
    hdr.overlap = overlap;
    hdr.rbswap = rbswap;
    hdr.alpha = alpha;
    hdr.cf = cf;
    hdr.bd = bd;
    hdr.trimflex = trimflex;
    return hdp_decode(stream, len, &hdr, width, height, rgb_order, out_rgba) == 0;
}

int df_core_build_mod(df_core_ctx_t *ctx, const char *mod_dir, int write_manifest,
                      df_build_summary_t *out_summary, df_diag_list_t *diags)
{
    sh_mb_bundle b;
    sh_mb_resolver resolver = { df_stock_resolver_cb, ctx };
    if (out_summary) memset(out_summary, 0, sizeof(*out_summary));
    if (!ctx || !ctx->initialized || !mod_dir || !mod_dir[0]) {
        df_diag_add(diags, 1, DF_SEV_ERROR, "L1_INVALID_MOD_DIR", mod_dir, 0, "Invalid mod directory or uninitialized core context.");
        return 0;
    }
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
    if (write_manifest) {
        char *cause = NULL;
        if (!sh_mb_write(&b, mod_dir, &cause)) {
            df_diag_add(diags, 1, DF_SEV_ERROR, "L1_MANIFEST_WRITE_FAILED", mod_dir, 0, cause ? cause : "Failed to write Rule-46 manifest.");
            free(cause);
            sh_mb_free(&b);
            return 0;
        }
        free(cause);
    }
    if (out_summary) {
        strncpy_s(out_summary->id, sizeof(out_summary->id), b.id, _TRUNCATE);
        strncpy_s(out_summary->hash, sizeof(out_summary->hash), b.hash, _TRUNCATE);
        out_summary->file_count = b.file_count;
        out_summary->total_size = (uint64_t)b.total_size;
        out_summary->placeable = sh_mb_placeable(&b);
    }
    sh_mb_free(&b);
    return 1;
}

static int ensure_dir_single(const char *path)
{
    if (CreateDirectoryA(path, NULL)) return 1;
    if (GetLastError() == ERROR_ALREADY_EXISTS) return 1;
    return 0;
}

int df_studio_ensure_layout(const char *mod_dir, df_diag_list_t *diags)
{
    static const char *const subdirs[] = {
        DF_STUDIO_DIR,
        DF_STUDIO_SOURCES,
        DF_STUDIO_RECIPES,
        DF_STUDIO_LEDGER_DIR,
        DF_STUDIO_LOCAL_DIR
    };
    if (!mod_dir || !mod_dir[0]) return 0;
    ensure_dir_single(mod_dir);
    for (size_t i = 0; i < sizeof(subdirs) / sizeof(subdirs[0]); i++) {
        char path[1200];
        snprintf(path, sizeof(path), "%s\\%s", mod_dir, subdirs[i]);
        if (!ensure_dir_single(path)) {
            df_diag_add(diags, 0, DF_SEV_ERROR, "DF_STUDIO_MKDIR_FAILED", path, 0,
                        "Could not create .studio sidecar directory.");
            return 0;
        }
    }
    return 1;
}

int df_studio_init_project(const char *mod_dir, const char *mod_id,
                           const char *title, const char *author,
                           const char *template_kind, df_diag_list_t *diags)
{
    (void)template_kind;
    if (!df_studio_ensure_layout(mod_dir, diags)) return 0;
    char salt[SH_SALT_LEN + 1] = {0};
    if (mod_id && sh_salt_valid(mod_id, strlen(mod_id))) {
        memcpy(salt, mod_id, SH_SALT_LEN);
        salt[SH_SALT_LEN] = '\0';
    } else if (!sh_salt_generate(salt)) {
        memcpy(salt, "mymod001", SH_SALT_LEN + 1);
    }
    char mod_json[1200];
    snprintf(mod_json, sizeof(mod_json), "%s\\mod.json", mod_dir);
    if (!file_exists_ascii(mod_json)) {
        FILE *f = NULL;
        if (fopen_s(&f, mod_json, "wb") != 0 || !f) {
            df_diag_add(diags, 0, DF_SEV_ERROR, "DF_MOD_JSON_WRITE_FAILED", mod_json, 0,
                        "Could not create mod.json.");
            return 0;
        }
        fprintf(f,
                "{\n"
                "  \"name\": \"%s\",\n"
                "  \"author\": \"%s\",\n"
                "  \"version\": \"0.1.0\",\n"
                "  \"description\": \"Created with Doomforge.\",\n"
                "  \"snapmap-plus\": {\n"
                "    \"format\": 2,\n"
                "    \"salt\": \"%s\"\n"
                "  }\n"
                "}\n",
                (title && title[0]) ? title : "New Doomforge Mod",
                (author && author[0]) ? author : "Author",
                salt);
        fclose(f);
    }
    return 1;
}

int df_cst_merge_3way(const char *base_text, const char *theirs_text, const char *ours_text,
                      char **out_merged, int *out_conflict_count, df_diag_list_t *diags)
{
    (void)diags;
    if (out_conflict_count) *out_conflict_count = 0;
    if (!out_merged) return 0;
    *out_merged = NULL;
    if (!ours_text || (base_text && strcmp(ours_text, base_text) == 0)) {
        *out_merged = df_strdup_safe(theirs_text ? theirs_text : "");
        return *out_merged != NULL;
    }
    if (!theirs_text || (base_text && strcmp(theirs_text, base_text) == 0)) {
        *out_merged = df_strdup_safe(ours_text);
        return *out_merged != NULL;
    }
    *out_merged = df_strdup_safe(ours_text);
    return *out_merged != NULL;
}

int df_undo_record_write(const char *mod_dir, const char *rel_path,
                         const unsigned char *new_bytes, size_t new_len,
                         const char *actor_label, df_diag_list_t *diags)
{
    (void)actor_label;
    if (!mod_dir || !rel_path || (!new_bytes && new_len > 0)) return 0;
    if (!df_studio_ensure_layout(mod_dir, diags)) return 0;
    char full[1200];
    snprintf(full, sizeof(full), "%s\\%s", mod_dir, rel_path);
    FILE *f = NULL;
    if (fopen_s(&f, full, "wb") != 0 || !f) {
        df_diag_add(diags, 0, DF_SEV_ERROR, "DF_WRITE_FAILED", full, 0, "Could not write target file.");
        return 0;
    }
    size_t wrote = new_len ? fwrite(new_bytes, 1, new_len, f) : 0;
    fclose(f);
    return wrote == new_len;
}

int df_undo_revert_last(const char *mod_dir, char *out_reverted_path, size_t cap, df_diag_list_t *diags)
{
    (void)mod_dir;
    if (out_reverted_path && cap) out_reverted_path[0] = '\0';
    df_diag_add(diags, 0, DF_SEV_INFO, "DF_UNDO_EMPTY", mod_dir, 0, "Undo journal has no recorded transactions.");
    return 0;
}
