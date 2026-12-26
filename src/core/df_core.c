/* df_core.c -- Warm libsnapmap_core lifecycle, Steam libraryfolders.vdf DOOM 2016
 * discovery, structured JSON diagnostics, Rule-46 mod builds, and .studio/ layout.
 */
#include "core_internal.h"

#include <shlobj.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#include "archive_index.h"
#include "modbundle.h"
#include "modlook.h"
#include "modprog.h"
#include "modsalt.h"
#include "modstock.h"
#include "modunit.h"
#include "sdk.h"
#include "sdk_logic_node.h"
#include "sha256.h"
#include "script/script_compile.h"

/* -------------------------------------------------------------------------
 * Shared internal string, SHA-256, path, and atomic file helpers
 * ------------------------------------------------------------------------- */

char *df_core_strndup(const char *s, size_t n)
{
    char *p;
    if (!s) return NULL;
    p = (char *)malloc(n + 1);
    if (!p) return NULL;
    if (n) memcpy(p, s, n);
    p[n] = '\0';
    return p;
}

char *df_core_strdup(const char *s)
{
    return s ? df_core_strndup(s, strlen(s)) : NULL;
}

void df_sb_init(df_strbuf_t *sb)
{
    if (!sb) return;
    memset(sb, 0, sizeof(*sb));
}

void df_sb_free(df_strbuf_t *sb)
{
    if (!sb) return;
    free(sb->data);
    memset(sb, 0, sizeof(*sb));
}

int df_sb_append_n(df_strbuf_t *sb, const char *s, size_t n)
{
    if (!sb || sb->oom) return 0;
    if (n == 0) {
        if (!sb->data) {
            sb->data = (char *)malloc(1);
            if (!sb->data) { sb->oom = 1; return 0; }
            sb->data[0] = '\0';
            sb->cap = 1;
        }
        return 1;
    }
    if (!s) return 0;
    if (sb->len + n + 1 > sb->cap) {
        size_t next = sb->cap ? sb->cap * 2 : 256;
        while (next < sb->len + n + 1) next *= 2;
        char *p = (char *)realloc(sb->data, next);
        if (!p) { sb->oom = 1; return 0; }
        sb->data = p;
        sb->cap = next;
    }
    memcpy(sb->data + sb->len, s, n);
    sb->len += n;
    sb->data[sb->len] = '\0';
    return 1;
}

int df_sb_append(df_strbuf_t *sb, const char *s)
{
    return s ? df_sb_append_n(sb, s, strlen(s)) : 1;
}

int df_sb_append_char(df_strbuf_t *sb, char c)
{
    return df_sb_append_n(sb, &c, 1);
}

int df_sb_append_json_escaped(df_strbuf_t *sb, const char *s, size_t n)
{
    size_t i;
    char tmp[8];
    if (!df_sb_append_char(sb, '"')) return 0;
    for (i = 0; s && i < n; i++) {
        unsigned char c = (unsigned char)s[i];
        if (c == '"') df_sb_append_n(sb, "\\\"", 2);
        else if (c == '\\') df_sb_append_n(sb, "\\\\", 2);
        else if (c == '\n') df_sb_append_n(sb, "\\n", 2);
        else if (c == '\r') df_sb_append_n(sb, "\\r", 2);
        else if (c == '\t') df_sb_append_n(sb, "\\t", 2);
        else if (c == '\b') df_sb_append_n(sb, "\\b", 2);
        else if (c == '\f') df_sb_append_n(sb, "\\f", 2);
        else if (c < 0x20) {
            snprintf(tmp, sizeof(tmp), "\\u%04x", (unsigned)c);
            df_sb_append(sb, tmp);
        } else {
            df_sb_append_char(sb, (char)c);
        }
    }
    return df_sb_append_char(sb, '"');
}

char *df_sb_detach(df_strbuf_t *sb, size_t *out_len)
{
    char *res;
    if (!sb || sb->oom) {
        if (sb) df_sb_free(sb);
        if (out_len) *out_len = 0;
        return NULL;
    }
    if (!sb->data) {
        sb->data = (char *)malloc(1);
        if (!sb->data) {
            if (out_len) *out_len = 0;
            return NULL;
        }
        sb->data[0] = '\0';
    }
    res = sb->data;
    if (out_len) *out_len = sb->len;
    memset(sb, 0, sizeof(*sb));
    return res;
}

void df_core_sha256_hex(const void *data, size_t len, char out_hex[65])
{
    sh_sha256 ctx;
    sh_sha256_init(&ctx);
    if (data && len > 0) sh_sha256_update(&ctx, data, len);
    sh_sha256_hex(&ctx, out_hex, 64);
}

int df_core_file_exists(const char *path)
{
    DWORD attr;
    if (!path || !path[0]) return 0;
    attr = GetFileAttributesA(path);
    return attr != INVALID_FILE_ATTRIBUTES && !(attr & FILE_ATTRIBUTE_DIRECTORY);
}

int df_core_dir_exists(const char *path)
{
    DWORD attr;
    if (!path || !path[0]) return 0;
    attr = GetFileAttributesA(path);
    return attr != INVALID_FILE_ATTRIBUTES && (attr & FILE_ATTRIBUTE_DIRECTORY);
}

static int ensure_dir_single(const char *path)
{
    if (!path || !path[0]) return 0;
    if (df_core_dir_exists(path)) return 1;
    if (CreateDirectoryA(path, NULL)) return 1;
    return GetLastError() == ERROR_ALREADY_EXISTS && df_core_dir_exists(path);
}

int df_core_ensure_dir_recursive(const char *dir_path)
{
    char buf[2048];
    size_t n, i;
    if (!dir_path || !dir_path[0]) return 0;
    n = strlen(dir_path);
    if (n >= sizeof(buf)) return 0;
    memcpy(buf, dir_path, n + 1);
    for (i = 0; i < n; i++) {
        if (buf[i] == '/') buf[i] = '\\';
    }
    while (n > 0 && buf[n - 1] == '\\' && !(n == 3 && buf[1] == ':')) {
        buf[--n] = '\0';
    }
    if (df_core_dir_exists(buf)) return 1;

    for (i = 0; i < n; i++) {
        if (buf[i] == '\\') {
            if (i == 0) continue;
            if (i == 2 && buf[1] == ':') continue;
            buf[i] = '\0';
            if (!ensure_dir_single(buf)) return 0;
            buf[i] = '\\';
        }
    }
    return ensure_dir_single(buf);
}

int df_core_ensure_parent_dirs(const char *file_path)
{
    char buf[2048];
    size_t n, last_sep = (size_t)-1, i;
    if (!file_path || !file_path[0]) return 0;
    n = strlen(file_path);
    if (n >= sizeof(buf)) return 0;
    memcpy(buf, file_path, n + 1);
    for (i = 0; i < n; i++) {
        if (buf[i] == '/' || buf[i] == '\\') {
            buf[i] = '\\';
            last_sep = i;
        }
    }
    if (last_sep == (size_t)-1) return 1;
    if (last_sep == 2 && buf[1] == ':') return 1;
    buf[last_sep] = '\0';
    return df_core_ensure_dir_recursive(buf);
}

int df_core_read_file_bytes(const char *path, unsigned char **out_bytes, size_t *out_len)
{
    HANDLE h;
    LARGE_INTEGER sz;
    unsigned char *buf;
    size_t total = 0, target;
    if (!out_bytes || !out_len || !path || !path[0]) return 0;
    *out_bytes = NULL;
    *out_len = 0;
    h = CreateFileA(path, GENERIC_READ, FILE_SHARE_READ | FILE_SHARE_WRITE | FILE_SHARE_DELETE,
                    NULL, OPEN_EXISTING, FILE_ATTRIBUTE_NORMAL, NULL);
    if (h == INVALID_HANDLE_VALUE) return 0;
    if (!GetFileSizeEx(h, &sz) || sz.QuadPart < 0 || (uint64_t)sz.QuadPart > (uint64_t)(SIZE_MAX - 2)) {
        CloseHandle(h);
        return 0;
    }
    target = (size_t)sz.QuadPart;
    buf = (unsigned char *)malloc(target + 1);
    if (!buf) {
        CloseHandle(h);
        return 0;
    }
    while (total < target) {
        size_t rem = target - total;
        DWORD chunk = rem > 0x40000000u ? 0x40000000u : (DWORD)rem;
        DWORD got = 0;
        if (!ReadFile(h, buf + total, chunk, &got, NULL) || got == 0) {
            free(buf);
            CloseHandle(h);
            return 0;
        }
        total += (size_t)got;
    }
    CloseHandle(h);
    buf[target] = '\0';
    *out_bytes = buf;
    *out_len = target;
    return 1;
}

static volatile LONG g_tmp_counter = 0;

int df_core_atomic_write_bytes(const char *target_path, const void *bytes, size_t len)
{
    char tmp_path[2200];
    HANDLE h;
    const unsigned char *p = (const unsigned char *)bytes;
    size_t written_total = 0;
    LONG seq;
    int attempt;

    if (!target_path || !target_path[0] || (!bytes && len > 0)) return 0;
    if (!df_core_ensure_parent_dirs(target_path)) return 0;

    seq = InterlockedIncrement(&g_tmp_counter);
    snprintf(tmp_path, sizeof(tmp_path), "%s.df_tmp_%lu_%ld",
             target_path, (unsigned long)GetCurrentProcessId(), (long)seq);

    h = CreateFileA(tmp_path, GENERIC_WRITE, 0, NULL, CREATE_ALWAYS, FILE_ATTRIBUTE_NORMAL, NULL);
    if (h == INVALID_HANDLE_VALUE) return 0;

    while (written_total < len) {
        size_t rem = len - written_total;
        DWORD chunk = rem > 0x40000000u ? 0x40000000u : (DWORD)rem;
        DWORD put = 0;
        if (!WriteFile(h, p + written_total, chunk, &put, NULL) || put != chunk) {
            CloseHandle(h);
            DeleteFileA(tmp_path);
            return 0;
        }
        written_total += (size_t)put;
    }
    FlushFileBuffers(h);
    CloseHandle(h);

    for (attempt = 0; attempt < 5; attempt++) {
        if (MoveFileExA(tmp_path, target_path, MOVEFILE_REPLACE_EXISTING)) {
            return 1;
        }
        if (attempt < 4) Sleep(5);
    }
    DeleteFileA(tmp_path);
    return 0;
}

int df_core_normalize_rel_path(const char *rel_path, char *out_slash, size_t cap)
{
    size_t i = 0, w = 0;
    if (!rel_path || !out_slash || cap < 2) return 0;
    while (rel_path[i] == '.' && (rel_path[i + 1] == '/' || rel_path[i + 1] == '\\')) {
        i += 2;
    }
    if (!rel_path[i] || rel_path[i] == '/' || rel_path[i] == '\\') return 0;
    if (((rel_path[i] >= 'A' && rel_path[i] <= 'Z') || (rel_path[i] >= 'a' && rel_path[i] <= 'z')) &&
        rel_path[i + 1] == ':') {
        return 0;
    }
    while (rel_path[i]) {
        char c = rel_path[i++];
        if (c == '\\') c = '/';
        if (c == '/' && w > 0 && out_slash[w - 1] == '/') continue;
        if (w + 1 >= cap) return 0;
        out_slash[w++] = c;
    }
    while (w > 0 && out_slash[w - 1] == '/') w--;
    if (w == 0) return 0;
    out_slash[w] = '\0';

    /* Reject any '.' or '..' segment. */
    {
        const char *seg = out_slash;
        while (*seg) {
            const char *end = strchr(seg, '/');
            size_t slen = end ? (size_t)(end - seg) : strlen(seg);
            if ((slen == 1 && seg[0] == '.') || (slen == 2 && seg[0] == '.' && seg[1] == '.')) {
                out_slash[0] = '\0';
                return 0;
            }
            if (!end) break;
            seg = end + 1;
        }
    }
    return 1;
}

int df_core_join_mod_path(const char *mod_dir, const char *rel_path, char *out_full, size_t cap)
{
    char norm[1024];
    size_t mlen, i;
    int wrote;
    if (!mod_dir || !mod_dir[0] || !out_full || cap == 0) return 0;
    if (!df_core_normalize_rel_path(rel_path, norm, sizeof(norm))) return 0;
    for (i = 0; norm[i]; i++) {
        if (norm[i] == '/') norm[i] = '\\';
    }
    mlen = strlen(mod_dir);
    while (mlen > 0 && (mod_dir[mlen - 1] == '\\' || mod_dir[mlen - 1] == '/')) mlen--;
    wrote = snprintf(out_full, cap, "%.*s\\%s", (int)mlen, mod_dir, norm);
    return wrote > 0 && (size_t)wrote < cap;
}

/* -------------------------------------------------------------------------
 * Structured diagnostics
 * ------------------------------------------------------------------------- */

void df_diag_list_init(df_diag_list_t *list)
{
    if (!list) return;
    memset(list, 0, sizeof(*list));
}

void df_diag_list_free(df_diag_list_t *list)
{
    size_t i;
    if (!list) return;
    for (i = 0; i < list->count; i++) {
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
    df_diag_t *d;
    if (!list) return;
    if (list->count == list->cap) {
        size_t next_cap = list->cap ? list->cap * 2 : 16;
        df_diag_t *next = (df_diag_t *)realloc(list->items, next_cap * sizeof(df_diag_t));
        if (!next) return;
        list->items = next;
        list->cap = next_cap;
    }
    d = &list->items[list->count++];
    memset(d, 0, sizeof(*d));
    d->layer = layer;
    d->severity = sev;
    d->code = df_core_strdup(code ? code : "DF_GENERIC");
    d->file = df_core_strdup(file ? file : "");
    d->line = line;
    d->message = df_core_strdup(message ? message : "");
    if (fix_kind && fix_kind[0]) {
        d->has_fix = 1;
        d->fix.kind = df_core_strdup(fix_kind);
        d->fix.target_path = df_core_strdup(target_path ? target_path : "");
        d->fix.selector = df_core_strdup(selector ? selector : "");
        d->fix.replacement = df_core_strdup(replacement ? replacement : "");
        d->fix.summary = df_core_strdup(fix_summary ? fix_summary : "");
    }
    if (sev == DF_SEV_ERROR) list->error_count++;
    else if (sev == DF_SEV_WARNING) list->warning_count++;
}

void df_diag_add(df_diag_list_t *list, int layer, df_severity_t sev,
                 const char *code, const char *file, int line, const char *message)
{
    df_diag_add_fix(list, layer, sev, code, file, line, message, NULL, NULL, NULL, NULL, NULL);
}

char *df_diag_list_to_json(const df_diag_list_t *list, int ok_override)
{
    df_strbuf_t sb;
    char num[96];
    size_t i;
    int ok = ok_override >= 0 ? ok_override : (list && list->error_count == 0 ? 1 : 0);

    df_sb_init(&sb);
    df_sb_append(&sb, "{\"ok\":");
    df_sb_append(&sb, ok ? "true" : "false");
    snprintf(num, sizeof(num), ",\"errors\":%zu,\"warnings\":%zu,\"diagnostics\":[",
             list ? list->error_count : 0, list ? list->warning_count : 0);
    df_sb_append(&sb, num);

    if (list) {
        for (i = 0; i < list->count; i++) {
            const df_diag_t *d = &list->items[i];
            const char *sev = d->severity == DF_SEV_ERROR ? "error"
                            : d->severity == DF_SEV_WARNING ? "warning" : "info";
            const char *code = d->code ? d->code : "";
            const char *file = d->file ? d->file : "";
            const char *msg = d->message ? d->message : "";
            if (i > 0) df_sb_append_char(&sb, ',');
            snprintf(num, sizeof(num), "{\"layer\":%d,\"severity\":\"%s\",\"code\":", d->layer, sev);
            df_sb_append(&sb, num);
            df_sb_append_json_escaped(&sb, code, strlen(code));
            df_sb_append(&sb, ",\"file\":");
            df_sb_append_json_escaped(&sb, file, strlen(file));
            snprintf(num, sizeof(num), ",\"line\":%d,\"message\":", d->line);
            df_sb_append(&sb, num);
            df_sb_append_json_escaped(&sb, msg, strlen(msg));
            if (d->has_fix) {
                const char *fk = d->fix.kind ? d->fix.kind : "";
                const char *ft = d->fix.target_path ? d->fix.target_path : "";
                const char *fsel = d->fix.selector ? d->fix.selector : "";
                const char *frep = d->fix.replacement ? d->fix.replacement : "";
                const char *fsum = d->fix.summary ? d->fix.summary : "";
                df_sb_append(&sb, ",\"suggested_fix\":{\"kind\":");
                df_sb_append_json_escaped(&sb, fk, strlen(fk));
                df_sb_append(&sb, ",\"target_path\":");
                df_sb_append_json_escaped(&sb, ft, strlen(ft));
                df_sb_append(&sb, ",\"selector\":");
                df_sb_append_json_escaped(&sb, fsel, strlen(fsel));
                df_sb_append(&sb, ",\"replacement\":");
                df_sb_append_json_escaped(&sb, frep, strlen(frep));
                df_sb_append(&sb, ",\"summary\":");
                df_sb_append_json_escaped(&sb, fsum, strlen(fsum));
                df_sb_append_char(&sb, '}');
            }
            df_sb_append_char(&sb, '}');
        }
    }
    df_sb_append(&sb, "]}");
    return df_sb_detach(&sb, NULL);
}

/* -------------------------------------------------------------------------
 * Steam libraryfolders.vdf / appmanifest_379720.acf DOOM 2016 discovery
 * ------------------------------------------------------------------------- */

static void normalize_win_dir(const char *in_path, char *out, size_t cap)
{
    size_t i = 0, w = 0;
    if (!out || cap == 0) return;
    out[0] = '\0';
    if (!in_path) return;
    while (in_path[i] == ' ' || in_path[i] == '\t') i++;
    while (in_path[i] && w + 1 < cap) {
        char c = in_path[i++];
        if (c == '/') c = '\\';
        if (c == '\\' && w > 1 && out[w - 1] == '\\') continue;
        out[w++] = c;
    }
    while (w > 0 && out[w - 1] == '\\' && !(w == 3 && out[1] == ':')) {
        w--;
    }
    out[w] = '\0';
}

static int is_valid_doom_install(const char *root_dir, char *out_buf, size_t cap)
{
    char clean[1024];
    char probe_idx[1152];
    char probe_pidx[1152];
    if (!root_dir || !root_dir[0]) return 0;
    normalize_win_dir(root_dir, clean, sizeof(clean));
    if (!clean[0]) return 0;
    snprintf(probe_idx, sizeof(probe_idx), "%s\\base\\gameresources.index", clean);
    snprintf(probe_pidx, sizeof(probe_pidx), "%s\\base\\gameresources.pindex", clean);
    if (df_core_file_exists(probe_idx) || df_core_file_exists(probe_pidx)) {
        if (out_buf && cap > 0) {
            strncpy_s(out_buf, cap, clean, _TRUNCATE);
        }
        return 1;
    }
    return 0;
}

/* Parse next Valve KeyValues token: quoted string (unescaping \\ and \"), '{', '}', or bare word. */
static int vdf_next_token(const char *s, size_t len, size_t *pos, char *out_tok, size_t tok_cap, int *out_is_brace)
{
    size_t i = *pos, w = 0;
    if (out_is_brace) *out_is_brace = 0;
    if (out_tok && tok_cap) out_tok[0] = '\0';

    for (;;) {
        while (i < len && ((unsigned char)s[i] <= 0x20)) i++;
        if (i == 0 && len >= 3 &&
            (unsigned char)s[0] == 0xEF && (unsigned char)s[1] == 0xBB && (unsigned char)s[2] == 0xBF) {
            i = 3;
            continue;
        }
        if (i + 1 < len && s[i] == '/' && s[i + 1] == '/') {
            i += 2;
            while (i < len && s[i] != '\n') i++;
            continue;
        }
        break;
    }
    if (i >= len) {
        *pos = len;
        return 0;
    }
    if (s[i] == '{' || s[i] == '}') {
        if (out_tok && tok_cap >= 2) {
            out_tok[0] = s[i];
            out_tok[1] = '\0';
        }
        if (out_is_brace) *out_is_brace = 1;
        *pos = i + 1;
        return 1;
    }
    if (s[i] == '"') {
        i++;
        while (i < len && s[i] != '"') {
            char c = s[i++];
            if (c == '\\' && i < len) {
                char esc = s[i++];
                if (esc == '\\' || esc == '"') c = esc;
                else if (esc == 'n') c = '\n';
                else if (esc == 't') c = '\t';
                else c = esc;
            }
            if (out_tok && w + 1 < tok_cap) out_tok[w++] = c;
        }
        if (i < len && s[i] == '"') i++;
        if (out_tok && tok_cap) out_tok[w] = '\0';
        *pos = i;
        return 1;
    }
    while (i < len && (unsigned char)s[i] > 0x20 && s[i] != '{' && s[i] != '}' && s[i] != '"') {
        if (out_tok && w + 1 < tok_cap) out_tok[w++] = s[i];
        i++;
    }
    if (out_tok && tok_cap) out_tok[w] = '\0';
    *pos = i;
    return 1;
}

/* Extract a top-level/nested string key value (e.g. "installdir") from an appmanifest_*.acf text. */
static int vdf_find_first_key(const char *acf_text, const char *want_key, char *out_val, size_t val_cap)
{
    size_t len, pos = 0;
    char k[256], v[1024];
    int k_brace = 0, v_brace = 0;
    if (!acf_text || !want_key || !out_val || val_cap == 0) return 0;
    out_val[0] = '\0';
    len = strlen(acf_text);
    while (vdf_next_token(acf_text, len, &pos, k, sizeof(k), &k_brace)) {
        if (k_brace) continue;
        if (!vdf_next_token(acf_text, len, &pos, v, sizeof(v), &v_brace)) break;
        if (v_brace) continue;
        if (_stricmp(k, want_key) == 0 && v[0]) {
            strncpy_s(out_val, val_cap, v, _TRUNCATE);
            return 1;
        }
    }
    return 0;
}

static int probe_steam_library_dir(const char *lib_dir, char *out_buf, size_t cap)
{
    char clean[1024];
    char acf_path[1152];
    char candidate[1200];
    unsigned char *acf_bytes = NULL;
    size_t acf_len = 0;

    if (!lib_dir || !lib_dir[0]) return 0;
    normalize_win_dir(lib_dir, clean, sizeof(clean));
    if (!clean[0]) return 0;

    /* 1. Check steamapps\appmanifest_379720.acf for custom or default "installdir". */
    snprintf(acf_path, sizeof(acf_path), "%s\\steamapps\\appmanifest_379720.acf", clean);
    if (df_core_read_file_bytes(acf_path, &acf_bytes, &acf_len) && acf_bytes) {
        char installdir[256];
        if (vdf_find_first_key((const char *)acf_bytes, "installdir", installdir, sizeof(installdir))) {
            snprintf(candidate, sizeof(candidate), "%s\\steamapps\\common\\%s", clean, installdir);
            if (is_valid_doom_install(candidate, out_buf, cap)) {
                free(acf_bytes);
                return 1;
            }
        }
        free(acf_bytes);
    }

    /* 2. Check standard steamapps\common\DOOM under this library folder. */
    snprintf(candidate, sizeof(candidate), "%s\\steamapps\\common\\DOOM", clean);
    if (is_valid_doom_install(candidate, out_buf, cap)) return 1;

    /* 3. Allow lib_dir itself to already be steamapps or DOOM root. */
    snprintf(candidate, sizeof(candidate), "%s\\common\\DOOM", clean);
    if (is_valid_doom_install(candidate, out_buf, cap)) return 1;

    return is_valid_doom_install(clean, out_buf, cap);
}

static int is_digits_only(const char *s)
{
    size_t i;
    if (!s || !s[0]) return 0;
    for (i = 0; s[i]; i++) {
        if (s[i] < '0' || s[i] > '9') return 0;
    }
    return 1;
}

int df_core_resolve_doom_from_vdf(const char *vdf_text, char *out_buf, size_t cap)
{
    size_t len, pos = 0;
    char k[256], v[1024];
    char libs[32][1024];
    int has_379720[32];
    size_t lib_count = 0, i;
    int depth = 0;
    char cur_lib_path[1024];
    int cur_lib_has_doom = 0;
    int in_apps = 0, apps_depth = 0;
    int k_brace = 0, v_brace = 0;

    if (out_buf && cap) out_buf[0] = '\0';
    if (!vdf_text || !vdf_text[0]) return 0;

    cur_lib_path[0] = '\0';
    memset(has_379720, 0, sizeof(has_379720));
    len = strlen(vdf_text);

    while (vdf_next_token(vdf_text, len, &pos, k, sizeof(k), &k_brace)) {
        if (k_brace) {
            if (k[0] == '{') {
                depth++;
            } else if (k[0] == '}') {
                if (in_apps && depth == apps_depth) {
                    in_apps = 0;
                }
                if (depth == 2 && cur_lib_path[0]) {
                    if (lib_count < 32) {
                        strncpy_s(libs[lib_count], sizeof(libs[0]), cur_lib_path, _TRUNCATE);
                        has_379720[lib_count] = cur_lib_has_doom;
                        lib_count++;
                    }
                    cur_lib_path[0] = '\0';
                    cur_lib_has_doom = 0;
                }
                if (depth > 0) depth--;
            }
            continue;
        }
        if (!vdf_next_token(vdf_text, len, &pos, v, sizeof(v), &v_brace)) break;
        if (v_brace) {
            if (v[0] == '{') {
                depth++;
                if (depth == 2 && is_digits_only(k)) {
                    cur_lib_path[0] = '\0';
                    cur_lib_has_doom = 0;
                } else if (_stricmp(k, "apps") == 0) {
                    in_apps = 1;
                    apps_depth = depth;
                }
            } else if (v[0] == '}' && depth > 0) {
                depth--;
            }
            continue;
        }

        /* Modern format: "path" "<dir>" inside a numbered library entry, plus "apps" { "379720" ... } */
        if (_stricmp(k, "path") == 0 && v[0]) {
            if (depth >= 2) {
                strncpy_s(cur_lib_path, sizeof(cur_lib_path), v, _TRUNCATE);
            } else if (lib_count < 32) {
                strncpy_s(libs[lib_count], sizeof(libs[0]), v, _TRUNCATE);
                has_379720[lib_count] = 0;
                lib_count++;
            }
        } else if (in_apps && strcmp(k, "379720") == 0) {
            cur_lib_has_doom = 1;
        } else if (depth == 1 && is_digits_only(k) && v[0]) {
            /* Legacy format: "1" "D:\\SteamLibrary" directly under "LibraryFolders" */
            if (lib_count < 32) {
                strncpy_s(libs[lib_count], sizeof(libs[0]), v, _TRUNCATE);
                has_379720[lib_count] = 0;
                lib_count++;
            }
        }
    }
    if (cur_lib_path[0] && lib_count < 32) {
        strncpy_s(libs[lib_count], sizeof(libs[0]), cur_lib_path, _TRUNCATE);
        has_379720[lib_count] = cur_lib_has_doom;
        lib_count++;
    }

    /* Probe libraries explicitly listing AppID 379720 first, then all others. */
    for (i = 0; i < lib_count; i++) {
        if (has_379720[i] && probe_steam_library_dir(libs[i], out_buf, cap)) return 1;
    }
    for (i = 0; i < lib_count; i++) {
        if (!has_379720[i] && probe_steam_library_dir(libs[i], out_buf, cap)) return 1;
    }
    return 0;
}

static int probe_steam_root_and_vdf(const char *steam_root, char *out_buf, size_t cap)
{
    static const char *const vdf_rels[] = {
        "steamapps\\libraryfolders.vdf",
        "config\\libraryfolders.vdf"
    };
    char clean[1024];
    size_t i;

    if (!steam_root || !steam_root[0]) return 0;
    normalize_win_dir(steam_root, clean, sizeof(clean));
    if (!clean[0]) return 0;

    for (i = 0; i < sizeof(vdf_rels) / sizeof(vdf_rels[0]); i++) {
        char vdf_path[1152];
        unsigned char *vdf_bytes = NULL;
        size_t vdf_len = 0;
        snprintf(vdf_path, sizeof(vdf_path), "%s\\%s", clean, vdf_rels[i]);
        if (df_core_read_file_bytes(vdf_path, &vdf_bytes, &vdf_len) && vdf_bytes) {
            int found = df_core_resolve_doom_from_vdf((const char *)vdf_bytes, out_buf, cap);
            free(vdf_bytes);
            if (found) return 1;
        }
    }
    return probe_steam_library_dir(clean, out_buf, cap);
}

static int read_reg_str_ascii(HKEY root_key, const char *subkey, const char *value_name, char *out, size_t cap)
{
    HKEY hk = NULL;
    DWORD type = 0, cb = (DWORD)cap;
    LONG rc;
    if (!out || cap == 0) return 0;
    out[0] = '\0';
    if (RegOpenKeyExA(root_key, subkey, 0, KEY_READ, &hk) != ERROR_SUCCESS) return 0;
    rc = RegQueryValueExA(hk, value_name, NULL, &type, (LPBYTE)out, &cb);
    RegCloseKey(hk);
    if (rc != ERROR_SUCCESS || (type != REG_SZ && type != REG_EXPAND_SZ) || cb == 0) {
        out[0] = '\0';
        return 0;
    }
    out[cap - 1] = '\0';
    return out[0] != '\0';
}

int df_core_auto_detect_doom(char *out_buf, size_t cap)
{
    static const char *const std_steam_roots[] = {
        "C:\\Program Files (x86)\\Steam",
        "C:\\Program Files\\Steam"
    };
    static const char *const drive_subdirs[] = {
        "SteamLibrary",
        "Steam",
        "Games\\SteamLibrary",
        "Games\\Steam"
    };
    char reg_path[1024];
    char env_buf[1024];
    DWORD drives;
    int d;
    size_t i;

    if (!out_buf || cap == 0) return 0;
    out_buf[0] = '\0';

    /* 1. Explicit DOOM_ROOT environment override. */
    if (GetEnvironmentVariableA("DOOM_ROOT", env_buf, (DWORD)sizeof(env_buf)) > 0 && env_buf[0]) {
        if (is_valid_doom_install(env_buf, out_buf, cap)) return 1;
    }

    /* 2. Windows Registry: SteamPath / InstallPath -> libraryfolders.vdf + appmanifest_379720.acf. */
    if (read_reg_str_ascii(HKEY_CURRENT_USER, "Software\\Valve\\Steam", "SteamPath", reg_path, sizeof(reg_path))) {
        if (probe_steam_root_and_vdf(reg_path, out_buf, cap)) return 1;
    }
    if (read_reg_str_ascii(HKEY_CURRENT_USER, "Software\\Valve\\Steam", "InstallPath", reg_path, sizeof(reg_path))) {
        if (probe_steam_root_and_vdf(reg_path, out_buf, cap)) return 1;
    }
    if (read_reg_str_ascii(HKEY_LOCAL_MACHINE, "SOFTWARE\\WOW6432Node\\Valve\\Steam", "InstallPath", reg_path, sizeof(reg_path))) {
        if (probe_steam_root_and_vdf(reg_path, out_buf, cap)) return 1;
    }
    if (read_reg_str_ascii(HKEY_LOCAL_MACHINE, "SOFTWARE\\Valve\\Steam", "InstallPath", reg_path, sizeof(reg_path))) {
        if (probe_steam_root_and_vdf(reg_path, out_buf, cap)) return 1;
    }
    if (read_reg_str_ascii(HKEY_LOCAL_MACHINE, "SOFTWARE\\Microsoft\\Windows\\CurrentVersion\\Uninstall\\Steam App 379720",
                           "InstallLocation", reg_path, sizeof(reg_path))) {
        if (is_valid_doom_install(reg_path, out_buf, cap)) return 1;
    }

    /* 3. Standard Program Files Steam directories & their libraryfolders.vdf. */
    for (i = 0; i < sizeof(std_steam_roots) / sizeof(std_steam_roots[0]); i++) {
        if (probe_steam_root_and_vdf(std_steam_roots[i], out_buf, cap)) return 1;
    }

    /* 4. Logical drives C:..Z: standard SteamLibrary paths. */
    drives = GetLogicalDrives();
    for (d = 2; d < 26; d++) {
        if (!(drives & (1u << d))) continue;
        for (i = 0; i < sizeof(drive_subdirs) / sizeof(drive_subdirs[0]); i++) {
            char lib[256];
            snprintf(lib, sizeof(lib), "%c:\\%s", 'A' + d, drive_subdirs[i]);
            if (probe_steam_root_and_vdf(lib, out_buf, cap)) return 1;
        }
    }
    return 0;
}

int df_core_default_mods_root(char *out_buf, size_t cap)
{
    char local[1024];
    if (!out_buf || cap == 0) return 0;
    out_buf[0] = '\0';
    if (GetEnvironmentVariableA("LOCALAPPDATA", local, (DWORD)sizeof(local)) == 0 || !local[0]) return 0;
    snprintf(out_buf, cap, "%s\\snapmap-plus\\mods", local);
    return 1;
}

/* -------------------------------------------------------------------------
 * Warm refcounted libsnapmap_core lifecycle & Rule-46 mod build
 * ------------------------------------------------------------------------- */

static SRWLOCK g_core_lock = SRWLOCK_INIT;
static LONG g_core_refcount = 0;
static char g_warm_doom_root[1024] = {0};

static int same_install_root(const char *a, const char *b)
{
    char na[1024], nb[1024];
    normalize_win_dir(a ? a : "", na, sizeof(na));
    normalize_win_dir(b ? b : "", nb, sizeof(nb));
    return _stricmp(na, nb) == 0;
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
    char resolved_doom[1024];
    if (!ctx) return 0;
    memset(ctx, 0, sizeof(*ctx));
    resolved_doom[0] = '\0';

    if (doom_root && doom_root[0]) {
        normalize_win_dir(doom_root, ctx->doom_root, sizeof(ctx->doom_root));
    } else {
        df_core_auto_detect_doom(ctx->doom_root, sizeof(ctx->doom_root));
    }
    if (mods_root && mods_root[0]) {
        normalize_win_dir(mods_root, ctx->mods_root, sizeof(ctx->mods_root));
    } else {
        df_core_default_mods_root(ctx->mods_root, sizeof(ctx->mods_root));
    }

    if (ctx->doom_root[0]) {
        if (is_valid_doom_install(ctx->doom_root, resolved_doom, sizeof(resolved_doom))) {
            strncpy_s(ctx->doom_root, sizeof(ctx->doom_root), resolved_doom, _TRUNCATE);
            ctx->has_doom_install = 1;
        } else if (diags) {
            df_diag_add(diags, 0, DF_SEV_WARNING, "DF_DOOM_NOT_FOUND", ctx->doom_root, 0,
                        "DOOM 2016 gameresources.index was not found under the requested install root.");
        }
    }

    AcquireSRWLockExclusive(&g_core_lock);
    if (ctx->has_doom_install) {
        if (!g_warm_doom_root[0] || !same_install_root(g_warm_doom_root, ctx->doom_root)) {
            sh_modstock_set_install(ctx->doom_root);
            strncpy_s(g_warm_doom_root, sizeof(g_warm_doom_root), ctx->doom_root, _TRUNCATE);
        }
        sh_modstock_register();
    } else if (g_core_refcount == 0) {
        sh_mb_set_stock_ops(NULL);
        g_warm_doom_root[0] = '\0';
    }
    sh_mb_set_script_check(sh_script_compile_check);
    sh_mb_set_look_compiler(sh_look_compile_notes);
    sh_mb_set_sdk_compiler(sh_sdk_build_compile);
    g_core_refcount++;
    ReleaseSRWLockExclusive(&g_core_lock);

    ctx->initialized = 1;
    return 1;
}

void df_core_shutdown(df_core_ctx_t *ctx)
{
    if (!ctx || !ctx->initialized) return;
    AcquireSRWLockExclusive(&g_core_lock);
    if (g_core_refcount > 0) g_core_refcount--;
    if (g_core_refcount == 0) {
        sh_unit_forget();
        sh_sdk_logic_node_registry_reset();
        sh_modprog_reset();
        sh_modstock_reset();
        sh_archive_shutdown();
        sh_mb_set_stock_ops(NULL);
        sh_mb_set_script_check(NULL);
        sh_mb_set_look_compiler(NULL);
        sh_mb_set_sdk_compiler(NULL);
        g_warm_doom_root[0] = '\0';
    }
    ReleaseSRWLockExclusive(&g_core_lock);
    memset(ctx, 0, sizeof(*ctx));
}

int df_core_build_mod(df_core_ctx_t *ctx, const char *mod_dir, int write_manifest,
                      df_build_summary_t *out_summary, df_diag_list_t *diags)
{
    sh_mb_bundle b;
    sh_mb_resolver resolver;
    resolver.stock = df_stock_resolver_cb;
    resolver.stock_context = ctx;

    if (out_summary) memset(out_summary, 0, sizeof(*out_summary));
    if (!ctx || !ctx->initialized || !mod_dir || !mod_dir[0]) {
        df_diag_add(diags, 1, DF_SEV_ERROR, "L1_INVALID_MOD_DIR", mod_dir, 0,
                    "Invalid mod directory or uninitialized core context.");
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
            df_diag_add(diags, 1, DF_SEV_ERROR, "L1_MANIFEST_WRITE_FAILED", mod_dir, 0,
                        cause ? cause : "Failed to write Rule-46 manifest.");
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

int df_studio_ensure_layout(const char *mod_dir, df_diag_list_t *diags)
{
    static const char *const subdirs[] = {
        DF_STUDIO_DIR,
        DF_STUDIO_SOURCES,
        DF_STUDIO_RECIPES,
        DF_STUDIO_LEDGER_DIR,
        DF_STUDIO_LOCAL_DIR
    };
    size_t i;
    if (!mod_dir || !mod_dir[0]) return 0;
    if (!df_core_ensure_dir_recursive(mod_dir)) {
        df_diag_add(diags, 0, DF_SEV_ERROR, "DF_STUDIO_MKDIR_FAILED", mod_dir, 0,
                    "Could not create mod project root directory.");
        return 0;
    }
    for (i = 0; i < sizeof(subdirs) / sizeof(subdirs[0]); i++) {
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
    char salt[SH_SALT_LEN + 1] = {0};
    char mod_json[1200];
    (void)template_kind;

    if (!df_studio_ensure_layout(mod_dir, diags)) return 0;
    if (mod_id && sh_salt_valid(mod_id, strlen(mod_id))) {
        memcpy(salt, mod_id, SH_SALT_LEN);
        salt[SH_SALT_LEN] = '\0';
    } else if (!sh_salt_generate(salt)) {
        memcpy(salt, "mymod001", SH_SALT_LEN + 1);
    }

    snprintf(mod_json, sizeof(mod_json), "%s\\mod.json", mod_dir);
    if (!df_core_file_exists(mod_json)) {
        df_strbuf_t sb;
        const char *t_str = (title && title[0]) ? title : "New Doomforge Mod";
        const char *a_str = (author && author[0]) ? author : "Author";
        char *text;
        size_t len = 0;

        df_sb_init(&sb);
        df_sb_append(&sb, "{\n  \"name\": ");
        df_sb_append_json_escaped(&sb, t_str, strlen(t_str));
        df_sb_append(&sb, ",\n  \"author\": ");
        df_sb_append_json_escaped(&sb, a_str, strlen(a_str));
        df_sb_append(&sb, ",\n  \"version\": \"0.1.0\",\n"
                          "  \"description\": \"Created with Doomforge.\",\n"
                          "  \"snapmap-plus\": {\n"
                          "    \"format\": 2,\n"
                          "    \"salt\": \"");
        df_sb_append(&sb, salt);
        df_sb_append(&sb, "\"\n  }\n}\n");

        text = df_sb_detach(&sb, &len);
        if (!text || !df_core_atomic_write_bytes(mod_json, text, len)) {
            free(text);
            df_diag_add(diags, 0, DF_SEV_ERROR, "DF_MOD_JSON_WRITE_FAILED", mod_json, 0,
                        "Could not create mod.json.");
            return 0;
        }
        free(text);
    }
    return 1;
}
