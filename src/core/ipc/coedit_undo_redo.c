/* coedit_undo_redo.c -- Unified Ctrl+Z / Ctrl+Y multi-step undo & redo backed by
 * .studio/local/undo.journal and .studio/local/redo.journal with expected-SHA
 * watcher self-echo suppression.
 */
#include "coedit_internal.h"

#include <stdio.h>
#include <stdlib.h>
#include <string.h>

typedef struct redo_record_s {
    uint64_t ts_ms;
    char actor[64];
    char rel_path[512];
    int existed;
    size_t data_len;
    char *data_b64;
} redo_record_t;

static void redo_record_free(redo_record_t *r)
{
    if (!r) return;
    free(r->data_b64);
    memset(r, 0, sizeof(*r));
}

static int locate_last_jsonl_line(const unsigned char *buf, size_t len,
                                  size_t *out_start, size_t *out_end)
{
    size_t end = len, start;
    while (end > 0 && (buf[end - 1] == '\n' || buf[end - 1] == '\r' ||
                       buf[end - 1] == ' ' || buf[end - 1] == '\t')) {
        end--;
    }
    if (end == 0) return 0;
    start = end;
    while (start > 0 && buf[start - 1] != '\n') start--;
    *out_start = start;
    *out_end = end;
    return 1;
}

static void clear_redo_journal(const char *mod_dir)
{
    char redo_full[1400];
    snprintf(redo_full, sizeof(redo_full), "%s\\%s", mod_dir, DF_STUDIO_REDO_FILE);
    if (df_core_file_exists(redo_full)) {
        (void)DeleteFileA(redo_full);
    }
}

/* Append a snapshot onto .studio/local/redo.journal; optionally returns prior journal length
 * so the caller can truncate back on downstream revert failure. */
static int push_redo_snapshot(const char *mod_dir, const char *norm_rel,
                              const char *actor, int existed,
                              const unsigned char *bytes, size_t len,
                              size_t *out_prev_journal_len,
                              df_diag_list_t *diags)
{
    char redo_full[1400];
    unsigned char *old_j = NULL;
    size_t old_j_len = 0;
    char *b64;
    df_strbuf_t sb;
    char num[128];
    char *new_j = NULL;
    size_t new_j_len = 0;
    int ok;

    if (out_prev_journal_len) *out_prev_journal_len = 0;
    if (!df_studio_ensure_layout(mod_dir, diags)) return 0;

    b64 = coedit_b64_encode(bytes, existed ? len : 0u);
    if (!b64) return 0;

    snprintf(redo_full, sizeof(redo_full), "%s\\%s", mod_dir, DF_STUDIO_REDO_FILE);
    if (df_core_file_exists(redo_full)) {
        if (!df_core_read_file_bytes(redo_full, &old_j, &old_j_len)) {
            free(b64);
            df_diag_add(diags, 0, DF_SEV_ERROR, "DF_REDO_READ_FAILED", redo_full, 0,
                        "Could not read .studio/local/redo.journal.");
            return 0;
        }
    }

    df_sb_init(&sb);
    if (old_j && old_j_len > 0) {
        df_sb_append_n(&sb, (const char *)old_j, old_j_len);
        if (old_j[old_j_len - 1] != '\n') df_sb_append_char(&sb, '\n');
    }
    if (out_prev_journal_len) *out_prev_journal_len = sb.len;
    free(old_j);

    snprintf(num, sizeof(num), "{\"v\":1,\"ts\":%llu,\"actor\":",
             (unsigned long long)coedit_utc_ms());
    df_sb_append(&sb, num);
    df_sb_append_json_escaped(&sb, actor ? actor : "undo", actor ? strlen(actor) : 4u);
    df_sb_append(&sb, ",\"path\":");
    df_sb_append_json_escaped(&sb, norm_rel, strlen(norm_rel));
    snprintf(num, sizeof(num), ",\"existed\":%d,\"len\":%zu,\"b64\":\"",
             existed ? 1 : 0, existed ? len : 0u);
    df_sb_append(&sb, num);
    df_sb_append(&sb, b64);
    df_sb_append(&sb, "\"}\n");
    free(b64);

    new_j = df_sb_detach(&sb, &new_j_len);
    if (!new_j) return 0;

    ok = df_core_atomic_write_bytes(redo_full, new_j, new_j_len);
    free(new_j);
    if (!ok) {
        df_diag_add(diags, 0, DF_SEV_ERROR, "DF_REDO_WRITE_FAILED", redo_full, 0,
                    "Could not commit .studio/local/redo.journal entry.");
    }
    return ok;
}

static void rollback_redo_push(const char *mod_dir, size_t prev_len)
{
    char redo_full[1400];
    unsigned char *j = NULL;
    size_t jlen = 0;
    snprintf(redo_full, sizeof(redo_full), "%s\\%s", mod_dir, DF_STUDIO_REDO_FILE);
    if (prev_len == 0) {
        (void)DeleteFileA(redo_full);
        return;
    }
    if (df_core_read_file_bytes(redo_full, &j, &jlen) && j && jlen >= prev_len) {
        (void)df_core_atomic_write_bytes(redo_full, j, prev_len);
    }
    free(j);
}

static int parse_redo_line(const char *line, size_t len, redo_record_t *out)
{
    coedit_jval_t *doc = coedit_json_parse(line, len);
    const char *path_str;
    const char *actor_str;
    const char *b64_str;

    memset(out, 0, sizeof(*out));
    if (!doc || doc->type != COEDIT_JOBJ) {
        coedit_json_free(doc);
        return 0;
    }
    if (coedit_json_i64(doc, "v", 0) != 1) {
        coedit_json_free(doc);
        return 0;
    }
    path_str = coedit_json_str(doc, "path", "");
    if (!path_str[0] || !coedit_json_get(doc, "existed")) {
        coedit_json_free(doc);
        return 0;
    }
    actor_str = coedit_json_str(doc, "actor", "redo");
    b64_str = coedit_json_str(doc, "b64", "");

    out->ts_ms = (uint64_t)coedit_json_i64(doc, "ts", 0);
    strncpy_s(out->actor, sizeof(out->actor), actor_str, _TRUNCATE);
    strncpy_s(out->rel_path, sizeof(out->rel_path), path_str, _TRUNCATE);
    out->existed = coedit_json_bool(doc, "existed", 0);
    out->data_len = (size_t)coedit_json_i64(doc, "len", 0);
    out->data_b64 = df_core_strdup(b64_str);
    coedit_json_free(doc);
    return out->data_b64 != NULL;
}

/* Append a delete transaction onto undo.journal (for the rare case where redo re-applies a deletion). */
static int record_undo_delete(const char *mod_dir, const char *norm_rel,
                              const char *actor, df_diag_list_t *diags)
{
    char target_full[1400];
    char journal_full[1400];
    unsigned char *prior_bytes = NULL;
    size_t prior_len = 0;
    int existed_before = 0;
    char *prior_b64;
    unsigned char *old_j = NULL;
    size_t old_j_len = 0;
    df_strbuf_t sb;
    char num[128];
    char *new_j = NULL;
    size_t new_j_len = 0;
    int ok;

    if (!df_core_join_mod_path(mod_dir, norm_rel, target_full, sizeof(target_full))) return 0;
    if (!df_studio_ensure_layout(mod_dir, diags)) return 0;

    if (df_core_file_exists(target_full)) {
        existed_before = 1;
        if (!df_core_read_file_bytes(target_full, &prior_bytes, &prior_len)) return 0;
    }
    prior_b64 = coedit_b64_encode(prior_bytes, prior_len);
    free(prior_bytes);
    if (!prior_b64) return 0;

    snprintf(journal_full, sizeof(journal_full), "%s\\%s", mod_dir, DF_STUDIO_UNDO_FILE);
    if (df_core_file_exists(journal_full)) {
        if (!df_core_read_file_bytes(journal_full, &old_j, &old_j_len)) {
            free(prior_b64);
            return 0;
        }
    }

    df_sb_init(&sb);
    if (old_j && old_j_len > 0) {
        df_sb_append_n(&sb, (const char *)old_j, old_j_len);
        if (old_j[old_j_len - 1] != '\n') df_sb_append_char(&sb, '\n');
    }
    free(old_j);

    snprintf(num, sizeof(num), "{\"v\":1,\"ts\":%llu,\"actor\":",
             (unsigned long long)coedit_utc_ms());
    df_sb_append(&sb, num);
    df_sb_append_json_escaped(&sb, actor ? actor : "redo", actor ? strlen(actor) : 4u);
    df_sb_append(&sb, ",\"path\":");
    df_sb_append_json_escaped(&sb, norm_rel, strlen(norm_rel));
    snprintf(num, sizeof(num), ",\"existed_before\":%d,\"prior_len\":%zu,\"prior_b64\":\"",
             existed_before, prior_len);
    df_sb_append(&sb, num);
    df_sb_append(&sb, prior_b64);
    df_sb_append(&sb, "\",\"post_sha256\":\"\"}\n");
    free(prior_b64);

    new_j = df_sb_detach(&sb, &new_j_len);
    if (!new_j) return 0;

    if (df_core_file_exists(target_full) && !DeleteFileA(target_full)) {
        free(new_j);
        return 0;
    }
    ok = df_core_atomic_write_bytes(journal_full, new_j, new_j_len);
    free(new_j);
    return ok;
}

int df_coedit_write_transactional(df_coedit_bus_t *bus, const char *mod_dir,
                                  const char *rel_path, const unsigned char *bytes, size_t len,
                                  const char *actor_label, df_diag_list_t *diags)
{
    char norm_rel[512];
    char sha[65];
    const char *actor = (actor_label && actor_label[0]) ? actor_label : "cli";

    if (!mod_dir || !mod_dir[0] || !rel_path || (!bytes && len > 0)) {
        df_diag_add(diags, 0, DF_SEV_ERROR, "DF_COEDIT_INVALID_ARGS", rel_path, 0,
                    "Invalid arguments passed to df_coedit_write_transactional.");
        return 0;
    }
    if (!df_core_normalize_rel_path(rel_path, norm_rel, sizeof(norm_rel))) {
        df_diag_add(diags, 0, DF_SEV_ERROR, "DF_COEDIT_BAD_PATH", rel_path, 0,
                    "Invalid or escaping mod-relative target path.");
        return 0;
    }

    /* 1. Pre-register expected SHA-256 BEFORE disk write so ReadDirectoryChangesW never self-echoes. */
    (void)df_coedit_expect_write(bus, norm_rel, bytes, len);

    /* 2. Atomically commit file + undo.journal record. */
    if (!df_undo_record_write(mod_dir, norm_rel, bytes, len, actor, diags)) {
        return 0;
    }

    /* 3. Any new forward edit clears .studio/local/redo.journal. */
    clear_redo_journal(mod_dir);

    /* 4. Notify co-edit bus subscribers. */
    if (bus) {
        df_strbuf_t sb;
        char num[64];
        df_core_sha256_hex(bytes, len, sha);
        df_sb_init(&sb);
        df_sb_append(&sb, "{\"rel_path\":");
        df_sb_append_json_escaped(&sb, norm_rel, strlen(norm_rel));
        df_sb_append(&sb, ",\"actor\":");
        df_sb_append_json_escaped(&sb, actor, strlen(actor));
        df_sb_append(&sb, ",\"sha256\":\"");
        df_sb_append(&sb, sha);
        snprintf(num, sizeof(num), "\",\"bytes\":%zu}", len);
        df_sb_append(&sb, num);
        coedit_bus_emit(bus, "file_written", norm_rel, sb.data ? sb.data : "{}");
        df_sb_free(&sb);
    }

    return 1;
}

int df_coedit_undo(df_coedit_bus_t *bus, const char *mod_dir,
                   char *out_rel_path, size_t cap, df_diag_list_t *diags)
{
    char undo_full[1400];
    char target_full[1400];
    unsigned char *uj = NULL;
    size_t uj_len = 0, ls = 0, le = 0;
    coedit_jval_t *urec = NULL;
    char norm_rel[512];
    char actor[64];
    int existed_before;
    size_t prior_len;
    const char *prior_b64;
    unsigned char *cur_bytes = NULL;
    size_t cur_len = 0;
    int cur_existed = 0;
    size_t prev_redo_len = 0;
    char reverted_path[512] = "";

    if (out_rel_path && cap > 0) out_rel_path[0] = '\0';
    if (!mod_dir || !mod_dir[0]) return 0;

    snprintf(undo_full, sizeof(undo_full), "%s\\%s", mod_dir, DF_STUDIO_UNDO_FILE);
    if (!df_core_file_exists(undo_full)) {
        df_diag_add(diags, 0, DF_SEV_INFO, "DF_UNDO_EMPTY", mod_dir, 0,
                    "Undo journal has no recorded transactions.");
        return 0;
    }
    if (!df_core_read_file_bytes(undo_full, &uj, &uj_len) || !uj) {
        df_diag_add(diags, 0, DF_SEV_ERROR, "DF_UNDO_JOURNAL_READ_FAILED", undo_full, 0,
                    "Could not read undo.journal.");
        return 0;
    }
    if (!locate_last_jsonl_line(uj, uj_len, &ls, &le)) {
        free(uj);
        df_diag_add(diags, 0, DF_SEV_INFO, "DF_UNDO_EMPTY", mod_dir, 0,
                    "Undo journal has no recorded transactions.");
        return 0;
    }

    urec = coedit_json_parse((const char *)(uj + ls), le - ls);
    free(uj);
    if (!urec || urec->type != COEDIT_JOBJ ||
        !df_core_normalize_rel_path(coedit_json_str(urec, "path", ""), norm_rel, sizeof(norm_rel)) ||
        !df_core_join_mod_path(mod_dir, norm_rel, target_full, sizeof(target_full))) {
        coedit_json_free(urec);
        df_diag_add(diags, 0, DF_SEV_ERROR, "DF_UNDO_JOURNAL_CORRUPT", undo_full, 0,
                    "Top entry in undo.journal is malformed.");
        return 0;
    }

    strncpy_s(actor, sizeof(actor), coedit_json_str(urec, "actor", "undo"), _TRUNCATE);
    existed_before = coedit_json_bool(urec, "existed_before", 0);
    prior_len = (size_t)coedit_json_i64(urec, "prior_len", 0);
    prior_b64 = coedit_json_str(urec, "prior_b64", "");

    /* 1. Snapshot current on-disk state of target file onto .studio/local/redo.journal. */
    if (df_core_file_exists(target_full)) {
        cur_existed = 1;
        if (!df_core_read_file_bytes(target_full, &cur_bytes, &cur_len)) {
            coedit_json_free(urec);
            df_diag_add(diags, 0, DF_SEV_ERROR, "DF_UNDO_SNAPSHOT_FAILED", target_full, 0,
                        "Could not snapshot current file state for redo.journal.");
            return 0;
        }
    }
    if (!push_redo_snapshot(mod_dir, norm_rel, actor, cur_existed, cur_bytes, cur_len,
                            &prev_redo_len, diags)) {
        free(cur_bytes);
        coedit_json_free(urec);
        return 0;
    }
    free(cur_bytes);

    /* 2. Pre-register watcher self-echo suppression for the reverted target state. */
    if (existed_before) {
        unsigned char *rev_bytes = NULL;
        size_t rev_len = 0;
        if (coedit_b64_decode(prior_b64, strlen(prior_b64), &rev_bytes, &rev_len) &&
            rev_len == prior_len) {
            (void)df_coedit_expect_write(bus, norm_rel, rev_bytes, rev_len);
        }
        free(rev_bytes);
    } else {
        (void)coedit_watcher_expect_sha(bus, norm_rel, DF_COEDIT_TOMBSTONE_SHA);
    }
    coedit_json_free(urec);

    /* 3. Revert via core transactional undo journal. */
    if (!df_undo_revert_last(mod_dir, reverted_path, sizeof(reverted_path), diags)) {
        rollback_redo_push(mod_dir, prev_redo_len);
        return 0;
    }

    if (out_rel_path && cap > 0) {
        strncpy_s(out_rel_path, cap, reverted_path, _TRUNCATE);
    }

    /* 4. Emit undo_applied event. */
    if (bus) {
        df_strbuf_t sb;
        df_sb_init(&sb);
        df_sb_append(&sb, "{\"rel_path\":");
        df_sb_append_json_escaped(&sb, reverted_path, strlen(reverted_path));
        df_sb_append(&sb, ",\"actor\":");
        df_sb_append_json_escaped(&sb, actor, strlen(actor));
        df_sb_append(&sb, ",\"restored_exists\":");
        df_sb_append(&sb, existed_before ? "true}" : "false}");
        coedit_bus_emit(bus, "undo_applied", reverted_path, sb.data ? sb.data : "{}");
        df_sb_free(&sb);
    }

    return 1;
}

int df_coedit_redo(df_coedit_bus_t *bus, const char *mod_dir,
                   char *out_rel_path, size_t cap, df_diag_list_t *diags)
{
    char redo_full[1400];
    unsigned char *rj = NULL;
    size_t rj_len = 0, ls = 0, le = 0;
    redo_record_t rec;
    char norm_rel[512];

    if (out_rel_path && cap > 0) out_rel_path[0] = '\0';
    if (!mod_dir || !mod_dir[0]) {
        df_diag_add(diags, 0, DF_SEV_INFO, "DF_REDO_EMPTY", "", 0, "Redo stack empty.");
        return 0;
    }

    snprintf(redo_full, sizeof(redo_full), "%s\\%s", mod_dir, DF_STUDIO_REDO_FILE);
    if (!df_core_file_exists(redo_full)) {
        df_diag_add(diags, 0, DF_SEV_INFO, "DF_REDO_EMPTY", mod_dir, 0, "Redo stack empty.");
        return 0;
    }
    if (!df_core_read_file_bytes(redo_full, &rj, &rj_len) || !rj) {
        df_diag_add(diags, 0, DF_SEV_ERROR, "DF_REDO_READ_FAILED", redo_full, 0,
                    "Could not read .studio/local/redo.journal.");
        return 0;
    }
    if (!locate_last_jsonl_line(rj, rj_len, &ls, &le)) {
        free(rj);
        df_diag_add(diags, 0, DF_SEV_INFO, "DF_REDO_EMPTY", mod_dir, 0, "Redo stack empty.");
        return 0;
    }
    if (!parse_redo_line((const char *)(rj + ls), le - ls, &rec) ||
        !df_core_normalize_rel_path(rec.rel_path, norm_rel, sizeof(norm_rel))) {
        redo_record_free(&rec);
        free(rj);
        df_diag_add(diags, 0, DF_SEV_ERROR, "DF_REDO_CORRUPT", redo_full, 0,
                    "Top entry in redo.journal is malformed.");
        return 0;
    }

    if (rec.existed) {
        unsigned char *bytes = NULL;
        size_t decoded_len = 0;
        if (!coedit_b64_decode(rec.data_b64, strlen(rec.data_b64), &bytes, &decoded_len) ||
            decoded_len != rec.data_len) {
            free(bytes);
            redo_record_free(&rec);
            free(rj);
            df_diag_add(diags, 0, DF_SEV_ERROR, "DF_REDO_DECODE_FAILED", redo_full, 0,
                        "Redo snapshot Base64 payload failed integrity check.");
            return 0;
        }
        (void)df_coedit_expect_write(bus, norm_rel, bytes, decoded_len);
        /* Record back onto undo.journal and write target file WITHOUT clearing redo.journal! */
        if (!df_undo_record_write(mod_dir, norm_rel, bytes, decoded_len,
                                  rec.actor[0] ? rec.actor : "redo", diags)) {
            free(bytes);
            redo_record_free(&rec);
            free(rj);
            return 0;
        }
        free(bytes);
    } else {
        (void)coedit_watcher_expect_sha(bus, norm_rel, DF_COEDIT_TOMBSTONE_SHA);
        if (!record_undo_delete(mod_dir, norm_rel, rec.actor[0] ? rec.actor : "redo", diags)) {
            redo_record_free(&rec);
            free(rj);
            df_diag_add(diags, 0, DF_SEV_ERROR, "DF_REDO_DELETE_FAILED", norm_rel, 0,
                        "Could not apply deletion redo entry.");
            return 0;
        }
    }

    /* Pop top snapshot from redo.journal while preserving remaining redo entries. */
    if (!df_core_atomic_write_bytes(redo_full, rj, ls)) {
        redo_record_free(&rec);
        free(rj);
        df_diag_add(diags, 0, DF_SEV_ERROR, "DF_REDO_WRITE_FAILED", redo_full, 0,
                    "Could not pop applied transaction from redo.journal.");
        return 0;
    }
    free(rj);

    if (out_rel_path && cap > 0) {
        strncpy_s(out_rel_path, cap, norm_rel, _TRUNCATE);
    }

    if (bus) {
        df_strbuf_t sb;
        df_sb_init(&sb);
        df_sb_append(&sb, "{\"rel_path\":");
        df_sb_append_json_escaped(&sb, norm_rel, strlen(norm_rel));
        df_sb_append(&sb, ",\"actor\":");
        df_sb_append_json_escaped(&sb, rec.actor, strlen(rec.actor));
        df_sb_append(&sb, ",\"existed\":");
        df_sb_append(&sb, rec.existed ? "true}" : "false}");
        coedit_bus_emit(bus, "redo_applied", norm_rel, sb.data ? sb.data : "{}");
        df_sb_free(&sb);
    }

    redo_record_free(&rec);
    return 1;
}
