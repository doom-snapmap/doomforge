/* core_undo.c -- Transactional multi-step undo journal (.studio/local/undo.journal)
 * using atomic sibling temp-file staging + MoveFileExA(MOVEFILE_REPLACE_EXISTING).
 */
#include "core_internal.h"

#include <stdio.h>
#include <stdlib.h>
#include <string.h>

static uint64_t current_utc_ms(void)
{
    FILETIME ft;
    ULARGE_INTEGER uli;
    GetSystemTimeAsFileTime(&ft);
    uli.LowPart = ft.dwLowDateTime;
    uli.HighPart = ft.dwHighDateTime;
    /* Convert 100-ns ticks since 1601-01-01 to Unix epoch milliseconds (1970-01-01). */
    if (uli.QuadPart < 116444736000000000ULL) return 0;
    return (uli.QuadPart - 116444736000000000ULL) / 10000ULL;
}

/* -------------------------------------------------------------------------
 * Pure 7-bit ASCII Base64 codec for arbitrary binary/text prior snapshots
 * ------------------------------------------------------------------------- */

static const char g_b64_enc[] = "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789+/";

static char *base64_encode(const unsigned char *data, size_t len)
{
    size_t out_len = ((len + 2u) / 3u) * 4u;
    char *out = (char *)malloc(out_len + 1u);
    size_t i = 0, w = 0;
    if (!out) return NULL;
    while (i + 3u <= len) {
        unsigned v = ((unsigned)data[i] << 16) | ((unsigned)data[i + 1] << 8) | (unsigned)data[i + 2];
        out[w++] = g_b64_enc[(v >> 18) & 63u];
        out[w++] = g_b64_enc[(v >> 12) & 63u];
        out[w++] = g_b64_enc[(v >> 6) & 63u];
        out[w++] = g_b64_enc[v & 63u];
        i += 3u;
    }
    if (i < len) {
        unsigned v = (unsigned)data[i] << 16;
        if (i + 1u < len) v |= (unsigned)data[i + 1] << 8;
        out[w++] = g_b64_enc[(v >> 18) & 63u];
        out[w++] = g_b64_enc[(v >> 12) & 63u];
        out[w++] = (i + 1u < len) ? g_b64_enc[(v >> 6) & 63u] : '=';
        out[w++] = '=';
    }
    out[w] = '\0';
    return out;
}

static int b64_val(unsigned char c)
{
    if (c >= 'A' && c <= 'Z') return (int)(c - 'A');
    if (c >= 'a' && c <= 'z') return (int)(c - 'a' + 26);
    if (c >= '0' && c <= '9') return (int)(c - '0' + 52);
    if (c == '+') return 62;
    if (c == '/') return 63;
    return -1;
}

static int base64_decode(const char *b64, size_t b64_len, unsigned char **out_bytes, size_t *out_len)
{
    unsigned char *buf;
    size_t i = 0, w = 0, max_out;
    *out_bytes = NULL;
    *out_len = 0;
    if (b64_len == 0) {
        buf = (unsigned char *)malloc(1);
        if (!buf) return 0;
        buf[0] = 0;
        *out_bytes = buf;
        *out_len = 0;
        return 1;
    }
    if ((b64_len & 3u) != 0) return 0;
    max_out = (b64_len / 4u) * 3u;
    buf = (unsigned char *)malloc(max_out + 1u);
    if (!buf) return 0;

    while (i < b64_len) {
        int a = b64_val((unsigned char)b64[i]);
        int b = b64_val((unsigned char)b64[i + 1]);
        int pad2 = (b64[i + 2] == '=');
        int pad3 = (b64[i + 3] == '=');
        int c = pad2 ? 0 : b64_val((unsigned char)b64[i + 2]);
        int d = pad3 ? 0 : b64_val((unsigned char)b64[i + 3]);
        unsigned v;
        if (a < 0 || b < 0 || c < 0 || d < 0 || (pad2 && !pad3) || (pad3 && i + 4u < b64_len)) {
            free(buf);
            return 0;
        }
        v = ((unsigned)a << 18) | ((unsigned)b << 12) | ((unsigned)c << 6) | (unsigned)d;
        buf[w++] = (unsigned char)((v >> 16) & 0xFFu);
        if (!pad2) buf[w++] = (unsigned char)((v >> 8) & 0xFFu);
        if (!pad3) buf[w++] = (unsigned char)(v & 0xFFu);
        i += 4u;
    }
    buf[w] = 0;
    *out_bytes = buf;
    *out_len = w;
    return 1;
}

/* -------------------------------------------------------------------------
 * JSONL transaction line parser
 * ------------------------------------------------------------------------- */

typedef struct undo_record_s {
    uint64_t ts_ms;
    char actor[64];
    char rel_path[512];
    int existed_before;
    size_t prior_len;
    char *prior_b64;
    char post_sha256[65];
} undo_record_t;

static void undo_record_free(undo_record_t *r)
{
    if (!r) return;
    free(r->prior_b64);
    memset(r, 0, sizeof(*r));
}

static void u_skip_ws(const char *s, size_t len, size_t *pos)
{
    while (*pos < len && (unsigned char)s[*pos] <= 0x20) (*pos)++;
}

static int u_read_str(const char *s, size_t len, size_t *pos, char **out)
{
    df_strbuf_t sb;
    *out = NULL;
    u_skip_ws(s, len, pos);
    if (*pos >= len || s[*pos] != '"') return 0;
    (*pos)++;
    df_sb_init(&sb);
    while (*pos < len) {
        char c = s[(*pos)++];
        if (c == '"') {
            *out = df_sb_detach(&sb, NULL);
            return *out != NULL;
        }
        if (c == '\\') {
            char esc;
            if (*pos >= len) { df_sb_free(&sb); return 0; }
            esc = s[(*pos)++];
            if (esc == '"' || esc == '\\' || esc == '/') df_sb_append_char(&sb, esc);
            else if (esc == 'n') df_sb_append_char(&sb, '\n');
            else if (esc == 'r') df_sb_append_char(&sb, '\r');
            else if (esc == 't') df_sb_append_char(&sb, '\t');
            else df_sb_append_char(&sb, esc);
        } else {
            df_sb_append_char(&sb, c);
        }
    }
    df_sb_free(&sb);
    return 0;
}

static int u_read_u64(const char *s, size_t len, size_t *pos, uint64_t *out)
{
    uint64_t v = 0;
    size_t start;
    u_skip_ws(s, len, pos);
    start = *pos;
    while (*pos < len && s[*pos] >= '0' && s[*pos] <= '9') {
        v = v * 10u + (uint64_t)(s[(*pos)++] - '0');
    }
    if (*pos == start) return 0;
    *out = v;
    return 1;
}

static int parse_undo_line(const char *line, size_t len, undo_record_t *out)
{
    size_t pos = 0;
    int saw_path = 0, saw_existed = 0;
    memset(out, 0, sizeof(*out));
    u_skip_ws(line, len, &pos);
    if (pos >= len || line[pos] != '{') return 0;
    pos++;

    for (;;) {
        char *k = NULL;
        u_skip_ws(line, len, &pos);
        if (pos < len && line[pos] == '}') { pos++; break; }
        if (!u_read_str(line, len, &pos, &k)) { undo_record_free(out); return 0; }
        u_skip_ws(line, len, &pos);
        if (pos >= len || line[pos] != ':') { free(k); undo_record_free(out); return 0; }
        pos++;

        if (strcmp(k, "v") == 0) {
            uint64_t v = 0;
            free(k);
            if (!u_read_u64(line, len, &pos, &v) || v != 1u) { undo_record_free(out); return 0; }
        } else if (strcmp(k, "ts") == 0) {
            free(k);
            if (!u_read_u64(line, len, &pos, &out->ts_ms)) { undo_record_free(out); return 0; }
        } else if (strcmp(k, "actor") == 0) {
            char *v = NULL;
            free(k);
            if (!u_read_str(line, len, &pos, &v)) { undo_record_free(out); return 0; }
            strncpy_s(out->actor, sizeof(out->actor), v, _TRUNCATE);
            free(v);
        } else if (strcmp(k, "path") == 0) {
            char *v = NULL;
            free(k);
            if (!u_read_str(line, len, &pos, &v)) { undo_record_free(out); return 0; }
            strncpy_s(out->rel_path, sizeof(out->rel_path), v, _TRUNCATE);
            free(v);
            saw_path = 1;
        } else if (strcmp(k, "existed_before") == 0) {
            uint64_t v = 0;
            free(k);
            if (!u_read_u64(line, len, &pos, &v)) { undo_record_free(out); return 0; }
            out->existed_before = (v != 0);
            saw_existed = 1;
        } else if (strcmp(k, "prior_len") == 0) {
            uint64_t v = 0;
            free(k);
            if (!u_read_u64(line, len, &pos, &v)) { undo_record_free(out); return 0; }
            out->prior_len = (size_t)v;
        } else if (strcmp(k, "prior_b64") == 0) {
            free(k);
            free(out->prior_b64);
            if (!u_read_str(line, len, &pos, &out->prior_b64)) { undo_record_free(out); return 0; }
        } else if (strcmp(k, "post_sha256") == 0) {
            char *v = NULL;
            free(k);
            if (!u_read_str(line, len, &pos, &v)) { undo_record_free(out); return 0; }
            strncpy_s(out->post_sha256, sizeof(out->post_sha256), v, _TRUNCATE);
            free(v);
        } else {
            free(k);
            undo_record_free(out);
            return 0;
        }

        u_skip_ws(line, len, &pos);
        if (pos < len && line[pos] == '}') { pos++; break; }
        if (pos >= len || line[pos] != ',') { undo_record_free(out); return 0; }
        pos++;
    }

    if (!saw_path || !saw_existed) {
        undo_record_free(out);
        return 0;
    }
    if (!out->prior_b64) out->prior_b64 = df_core_strdup("");
    return out->prior_b64 != NULL;
}

/* Locate the byte range [out_line_start .. out_line_end) of the last non-empty line in `buf`. */
static int locate_last_journal_line(const unsigned char *buf, size_t len,
                                    size_t *out_line_start, size_t *out_line_end)
{
    size_t end = len, start;
    while (end > 0 && (buf[end - 1] == '\n' || buf[end - 1] == '\r' || buf[end - 1] == ' ' || buf[end - 1] == '\t')) {
        end--;
    }
    if (end == 0) return 0;
    start = end;
    while (start > 0 && buf[start - 1] != '\n') start--;
    *out_line_start = start;
    *out_line_end = end;
    return 1;
}

/* -------------------------------------------------------------------------
 * Transactional Undo Journal Public API
 * ------------------------------------------------------------------------- */

int df_undo_record_write(const char *mod_dir, const char *rel_path,
                         const unsigned char *new_bytes, size_t new_len,
                         const char *actor_label, df_diag_list_t *diags)
{
    char norm_rel[512];
    char target_full[1400];
    char journal_full[1400];
    unsigned char *prior_bytes = NULL;
    size_t prior_len = 0;
    int existed_before = 0;
    char *prior_b64 = NULL;
    unsigned char *old_journal = NULL;
    size_t old_journal_len = 0;
    char post_sha[65];
    const char *actor = (actor_label && actor_label[0]) ? actor_label : "cli";
    df_strbuf_t sb;
    char num_buf[128];
    char *new_journal_bytes = NULL;
    size_t new_journal_len = 0;
    int ok = 0;

    if (!mod_dir || !mod_dir[0] || !rel_path || (!new_bytes && new_len > 0)) {
        df_diag_add(diags, 0, DF_SEV_ERROR, "DF_UNDO_INVALID_ARGS", rel_path, 0,
                    "Invalid arguments passed to df_undo_record_write.");
        return 0;
    }
    if (!df_core_normalize_rel_path(rel_path, norm_rel, sizeof(norm_rel)) ||
        !df_core_join_mod_path(mod_dir, norm_rel, target_full, sizeof(target_full))) {
        df_diag_add(diags, 0, DF_SEV_ERROR, "DF_UNDO_BAD_PATH", rel_path, 0,
                    "Invalid or escaping mod-relative target path.");
        return 0;
    }
    if (!df_studio_ensure_layout(mod_dir, diags)) return 0;

    if (df_core_file_exists(target_full)) {
        existed_before = 1;
        if (!df_core_read_file_bytes(target_full, &prior_bytes, &prior_len)) {
            df_diag_add(diags, 0, DF_SEV_ERROR, "DF_UNDO_SNAPSHOT_FAILED", target_full, 0,
                        "Could not snapshot existing file prior to transactional write.");
            return 0;
        }
    }

    prior_b64 = base64_encode(prior_bytes, prior_len);
    free(prior_bytes);
    prior_bytes = NULL;
    if (!prior_b64) return 0;

    df_core_sha256_hex(new_bytes, new_len, post_sha);

    snprintf(journal_full, sizeof(journal_full), "%s\\%s", mod_dir, DF_STUDIO_UNDO_FILE);
    if (df_core_file_exists(journal_full)) {
        if (!df_core_read_file_bytes(journal_full, &old_journal, &old_journal_len)) {
            free(prior_b64);
            df_diag_add(diags, 0, DF_SEV_ERROR, "DF_UNDO_JOURNAL_READ_FAILED", journal_full, 0,
                        "Could not read existing undo.journal.");
            return 0;
        }
    }

    df_sb_init(&sb);
    if (old_journal && old_journal_len > 0) {
        df_sb_append_n(&sb, (const char *)old_journal, old_journal_len);
        if (old_journal[old_journal_len - 1] != '\n') df_sb_append_char(&sb, '\n');
    }
    free(old_journal);
    old_journal = NULL;

    snprintf(num_buf, sizeof(num_buf), "{\"v\":1,\"ts\":%llu,\"actor\":",
             (unsigned long long)current_utc_ms());
    df_sb_append(&sb, num_buf);
    df_sb_append_json_escaped(&sb, actor, strlen(actor));
    df_sb_append(&sb, ",\"path\":");
    df_sb_append_json_escaped(&sb, norm_rel, strlen(norm_rel));
    snprintf(num_buf, sizeof(num_buf), ",\"existed_before\":%d,\"prior_len\":%zu,\"prior_b64\":\"",
             existed_before, prior_len);
    df_sb_append(&sb, num_buf);
    df_sb_append(&sb, prior_b64);
    df_sb_append(&sb, "\",\"post_sha256\":\"");
    df_sb_append(&sb, post_sha);
    df_sb_append(&sb, "\"}\n");
    free(prior_b64);
    prior_b64 = NULL;

    new_journal_bytes = df_sb_detach(&sb, &new_journal_len);
    if (!new_journal_bytes) return 0;

    /* Atomically replace target file via sibling temp file + MoveFileExA, then commit journal. */
    if (!df_core_atomic_write_bytes(target_full, new_bytes, new_len)) {
        free(new_journal_bytes);
        df_diag_add(diags, 0, DF_SEV_ERROR, "DF_WRITE_FAILED", target_full, 0,
                    "Atomic MoveFileExA replacement of target file failed.");
        return 0;
    }
    ok = df_core_atomic_write_bytes(journal_full, new_journal_bytes, new_journal_len);
    free(new_journal_bytes);
    if (!ok) {
        df_diag_add(diags, 0, DF_SEV_ERROR, "DF_UNDO_JOURNAL_WRITE_FAILED", journal_full, 0,
                    "Could not commit undo.journal entry.");
    }
    return ok;
}

int df_undo_revert_last(const char *mod_dir, char *out_reverted_path, size_t cap, df_diag_list_t *diags)
{
    char journal_full[1400];
    char target_full[1400];
    unsigned char *jbytes = NULL;
    size_t jlen = 0, line_start = 0, line_end = 0;
    undo_record_t rec;

    if (out_reverted_path && cap > 0) out_reverted_path[0] = '\0';
    if (!mod_dir || !mod_dir[0]) return 0;

    snprintf(journal_full, sizeof(journal_full), "%s\\%s", mod_dir, DF_STUDIO_UNDO_FILE);
    if (!df_core_file_exists(journal_full)) {
        df_diag_add(diags, 0, DF_SEV_INFO, "DF_UNDO_EMPTY", mod_dir, 0,
                    "Undo journal has no recorded transactions.");
        return 0;
    }
    if (!df_core_read_file_bytes(journal_full, &jbytes, &jlen) || !jbytes) {
        df_diag_add(diags, 0, DF_SEV_ERROR, "DF_UNDO_JOURNAL_READ_FAILED", journal_full, 0,
                    "Could not read undo.journal.");
        return 0;
    }
    if (!locate_last_journal_line(jbytes, jlen, &line_start, &line_end)) {
        free(jbytes);
        df_diag_add(diags, 0, DF_SEV_INFO, "DF_UNDO_EMPTY", mod_dir, 0,
                    "Undo journal has no recorded transactions.");
        return 0;
    }
    if (!parse_undo_line((const char *)(jbytes + line_start), line_end - line_start, &rec)) {
        free(jbytes);
        df_diag_add(diags, 0, DF_SEV_ERROR, "DF_UNDO_JOURNAL_CORRUPT", journal_full, 0,
                    "Last entry in undo.journal is malformed.");
        return 0;
    }
    if (!df_core_join_mod_path(mod_dir, rec.rel_path, target_full, sizeof(target_full))) {
        undo_record_free(&rec);
        free(jbytes);
        df_diag_add(diags, 0, DF_SEV_ERROR, "DF_UNDO_BAD_PATH", journal_full, 0,
                    "Recorded undo path is invalid.");
        return 0;
    }

    if (rec.post_sha256[0] && df_core_file_exists(target_full)) {
        unsigned char *cur_bytes = NULL;
        size_t cur_len = 0;
        if (df_core_read_file_bytes(target_full, &cur_bytes, &cur_len) && cur_bytes) {
            char cur_sha[65];
            df_core_sha256_hex(cur_bytes, cur_len, cur_sha);
            if (_stricmp(cur_sha, rec.post_sha256) != 0) {
                df_diag_add(diags, 0, DF_SEV_WARNING, "DF_UNDO_EXTERNAL_DRIFT", rec.rel_path, 0,
                            "File was modified outside undo journal since last recorded write; reverting to snapshot.");
            }
            free(cur_bytes);
        }
    }

    if (rec.existed_before) {
        unsigned char *prior_bytes = NULL;
        size_t decoded_len = 0;
        if (!base64_decode(rec.prior_b64, strlen(rec.prior_b64), &prior_bytes, &decoded_len) ||
            decoded_len != rec.prior_len) {
            free(prior_bytes);
            undo_record_free(&rec);
            free(jbytes);
            df_diag_add(diags, 0, DF_SEV_ERROR, "DF_UNDO_DECODE_FAILED", journal_full, 0,
                        "Prior snapshot base64 payload in undo.journal failed integrity check.");
            return 0;
        }
        if (!df_core_atomic_write_bytes(target_full, prior_bytes, decoded_len)) {
            free(prior_bytes);
            undo_record_free(&rec);
            free(jbytes);
            df_diag_add(diags, 0, DF_SEV_ERROR, "DF_UNDO_RESTORE_FAILED", target_full, 0,
                        "Could not atomically restore prior file snapshot.");
            return 0;
        }
        free(prior_bytes);
    } else {
        if (df_core_file_exists(target_full) && !DeleteFileA(target_full)) {
            undo_record_free(&rec);
            free(jbytes);
            df_diag_add(diags, 0, DF_SEV_ERROR, "DF_UNDO_DELETE_FAILED", target_full, 0,
                        "Could not remove newly created file during undo revert.");
            return 0;
        }
    }

    /* Pop the reverted entry and atomically rewrite undo.journal. */
    if (!df_core_atomic_write_bytes(journal_full, jbytes, line_start)) {
        undo_record_free(&rec);
        free(jbytes);
        df_diag_add(diags, 0, DF_SEV_ERROR, "DF_UNDO_JOURNAL_WRITE_FAILED", journal_full, 0,
                    "Could not pop reverted transaction from undo.journal.");
        return 0;
    }

    if (out_reverted_path && cap > 0) {
        strncpy_s(out_reverted_path, cap, rec.rel_path, _TRUNCATE);
    }
    undo_record_free(&rec);
    free(jbytes);
    return 1;
}

int df_undo_count(const char *mod_dir, size_t *out_count)
{
    char journal_full[1400];
    unsigned char *jbytes = NULL;
    size_t jlen = 0, i = 0, count = 0;

    if (!out_count) return 0;
    *out_count = 0;
    if (!mod_dir || !mod_dir[0]) return 0;

    snprintf(journal_full, sizeof(journal_full), "%s\\%s", mod_dir, DF_STUDIO_UNDO_FILE);
    if (!df_core_file_exists(journal_full)) return 1;
    if (!df_core_read_file_bytes(journal_full, &jbytes, &jlen) || !jbytes) return 0;

    while (i < jlen) {
        int non_ws = 0;
        while (i < jlen && jbytes[i] != '\n') {
            if (jbytes[i] > 0x20) non_ws = 1;
            i++;
        }
        if (non_ws) count++;
        if (i < jlen && jbytes[i] == '\n') i++;
    }
    free(jbytes);
    *out_count = count;
    return 1;
}

int df_undo_peek_last(const char *mod_dir, df_undo_entry_info_t *out_info)
{
    char journal_full[1400];
    unsigned char *jbytes = NULL;
    size_t jlen = 0, line_start = 0, line_end = 0;
    undo_record_t rec;

    if (!out_info || !mod_dir || !mod_dir[0]) return 0;
    memset(out_info, 0, sizeof(*out_info));
    snprintf(journal_full, sizeof(journal_full), "%s\\%s", mod_dir, DF_STUDIO_UNDO_FILE);
    if (!df_core_file_exists(journal_full)) return 0;
    if (!df_core_read_file_bytes(journal_full, &jbytes, &jlen) || !jbytes) return 0;
    if (!locate_last_journal_line(jbytes, jlen, &line_start, &line_end) ||
        !parse_undo_line((const char *)(jbytes + line_start), line_end - line_start, &rec)) {
        free(jbytes);
        return 0;
    }
    out_info->timestamp_utc_ms = rec.ts_ms;
    strncpy_s(out_info->actor, sizeof(out_info->actor), rec.actor, _TRUNCATE);
    strncpy_s(out_info->rel_path, sizeof(out_info->rel_path), rec.rel_path, _TRUNCATE);
    out_info->existed_before = rec.existed_before;
    out_info->prior_size = rec.prior_len;
    strncpy_s(out_info->post_sha256, sizeof(out_info->post_sha256), rec.post_sha256, _TRUNCATE);
    undo_record_free(&rec);
    free(jbytes);
    return 1;
}
