/* core_ledger.c -- .studio/ledger/cook-state.json persistence storing the last
 * cooked base text and SHA-256 per mod-relative file so every re-cook runs a
 * non-clobbering 3-way structural CST merge against hand edits on disk.
 */
#include "core_internal.h"

#include <stdio.h>
#include <stdlib.h>
#include <string.h>

/* Built on top of our lossless JSON CST parser! Notice how using df_cst_parse_as(..., DF_CST_FMT_JSON)
 * for cook-state.json makes reading/updating cook-state.json clean, self-consistent, and comment-safe!
 * Wait: rel_path contains '/' (and '.' in extensions like "entities/imp.decl"), so we must NOT pass
 * rel_path as a dotted key path! Let's parse/serialize cook-state.json with an explicit entry table
 * so arbitrary paths containing '.', '[', ']' or '/' round-trip with zero delimiter ambiguity! */

typedef struct ledger_entry_s {
    char *rel_path;
    char sha256[65];
    char *base_text;
} ledger_entry_t;

typedef struct ledger_table_s {
    ledger_entry_t *items;
    size_t count;
    size_t cap;
} ledger_table_t;

static void ledger_table_free(ledger_table_t *t)
{
    size_t i;
    if (!t) return;
    for (i = 0; i < t->count; i++) {
        free(t->items[i].rel_path);
        free(t->items[i].base_text);
    }
    free(t->items);
    memset(t, 0, sizeof(*t));
}

static int ledger_table_upsert(ledger_table_t *t, const char *norm_rel,
                               const char *sha256, const char *base_text)
{
    size_t i;
    for (i = 0; i < t->count; i++) {
        if (_stricmp(t->items[i].rel_path, norm_rel) == 0) {
            char *nb = df_core_strdup(base_text ? base_text : "");
            if (!nb) return 0;
            free(t->items[i].base_text);
            t->items[i].base_text = nb;
            strncpy_s(t->items[i].sha256, sizeof(t->items[i].sha256), sha256 ? sha256 : "", _TRUNCATE);
            return 1;
        }
    }
    if (t->count == t->cap) {
        size_t next_cap = t->cap ? t->cap * 2 : 16;
        ledger_entry_t *next = (ledger_entry_t *)realloc(t->items, next_cap * sizeof(ledger_entry_t));
        if (!next) return 0;
        t->items = next;
        t->cap = next_cap;
    }
    {
        ledger_entry_t *e = &t->items[t->count];
        memset(e, 0, sizeof(*e));
        e->rel_path = df_core_strdup(norm_rel);
        e->base_text = df_core_strdup(base_text ? base_text : "");
        if (!e->rel_path || !e->base_text) {
            free(e->rel_path);
            free(e->base_text);
            return 0;
        }
        strncpy_s(e->sha256, sizeof(e->sha256), sha256 ? sha256 : "", _TRUNCATE);
        t->count++;
    }
    return 1;
}

/* Minimal strict JSON scanner for cook-state.json:
 * {"format":1,"files":{"<rel_path>":{"cooked_sha256":"...","base_text":"..."}}} */
static void j_skip_ws(const char *s, size_t len, size_t *pos)
{
    size_t i = *pos;
    while (i < len && ((unsigned char)s[i] <= 0x20)) i++;
    *pos = i;
}

static int j_read_str(const char *s, size_t len, size_t *pos, char **out_str)
{
    df_strbuf_t sb;
    size_t i;
    *out_str = NULL;
    j_skip_ws(s, len, pos);
    i = *pos;
    if (i >= len || s[i] != '"') return 0;
    i++;
    df_sb_init(&sb);
    while (i < len) {
        unsigned char c = (unsigned char)s[i++];
        if (c == '"') {
            *pos = i;
            *out_str = df_sb_detach(&sb, NULL);
            return *out_str != NULL;
        }
        if (c == '\\') {
            unsigned char esc;
            if (i >= len) { df_sb_free(&sb); return 0; }
            esc = (unsigned char)s[i++];
            if (esc == '"' || esc == '\\' || esc == '/') df_sb_append_char(&sb, (char)esc);
            else if (esc == 'n') df_sb_append_char(&sb, '\n');
            else if (esc == 'r') df_sb_append_char(&sb, '\r');
            else if (esc == 't') df_sb_append_char(&sb, '\t');
            else if (esc == 'b') df_sb_append_char(&sb, '\b');
            else if (esc == 'f') df_sb_append_char(&sb, '\f');
            else if (esc == 'u' && i + 4 <= len) {
                unsigned code = 0;
                int k;
                for (k = 0; k < 4; k++) {
                    char hc = s[i + (size_t)k];
                    unsigned hv = (hc >= '0' && hc <= '9') ? (unsigned)(hc - '0')
                                : (hc >= 'a' && hc <= 'f') ? (unsigned)(hc - 'a' + 10)
                                : (hc >= 'A' && hc <= 'F') ? (unsigned)(hc - 'A' + 10) : 99u;
                    if (hv > 15u) { df_sb_free(&sb); return 0; }
                    code = (code << 4) | hv;
                }
                i += 4;
                df_sb_append_char(&sb, (char)(code < 0x80u ? code : '?'));
            } else {
                df_sb_free(&sb);
                return 0;
            }
        } else {
            df_sb_append_char(&sb, (char)c);
        }
    }
    df_sb_free(&sb);
    return 0;
}

static int j_skip_any(const char *s, size_t len, size_t *pos, int depth)
{
    size_t i;
    if (depth > 64) return 0;
    j_skip_ws(s, len, pos);
    i = *pos;
    if (i >= len) return 0;
    if (s[i] == '"') {
        char *tmp = NULL;
        int ok = j_read_str(s, len, pos, &tmp);
        free(tmp);
        return ok;
    }
    if (s[i] == '{') {
        *pos = i + 1;
        j_skip_ws(s, len, pos);
        if (*pos < len && s[*pos] == '}') { (*pos)++; return 1; }
        for (;;) {
            char *k = NULL;
            if (!j_read_str(s, len, pos, &k)) return 0;
            free(k);
            j_skip_ws(s, len, pos);
            if (*pos >= len || s[*pos] != ':') return 0;
            (*pos)++;
            if (!j_skip_any(s, len, pos, depth + 1)) return 0;
            j_skip_ws(s, len, pos);
            if (*pos < len && s[*pos] == '}') { (*pos)++; return 1; }
            if (*pos >= len || s[*pos] != ',') return 0;
            (*pos)++;
        }
    }
    if (s[i] == '[') {
        *pos = i + 1;
        j_skip_ws(s, len, pos);
        if (*pos < len && s[*pos] == ']') { (*pos)++; return 1; }
        for (;;) {
            if (!j_skip_any(s, len, pos, depth + 1)) return 0;
            j_skip_ws(s, len, pos);
            if (*pos < len && s[*pos] == ']') { (*pos)++; return 1; }
            if (*pos >= len || s[*pos] != ',') return 0;
            (*pos)++;
        }
    }
    while (i < len && (unsigned char)s[i] > 0x20 && s[i] != ',' && s[i] != '}' && s[i] != ']') i++;
    if (i == *pos) return 0;
    *pos = i;
    return 1;
}

static int ledger_load(const char *mod_dir, ledger_table_t *out, df_diag_list_t *diags)
{
    char path[1400];
    unsigned char *bytes = NULL;
    size_t len = 0, pos = 0;
    const char *s;

    memset(out, 0, sizeof(*out));
    snprintf(path, sizeof(path), "%s\\%s", mod_dir, DF_STUDIO_COOK_STATE);
    if (!df_core_file_exists(path)) return 1;

    if (!df_core_read_file_bytes(path, &bytes, &len) || !bytes) {
        df_diag_add(diags, 0, DF_SEV_ERROR, "DF_LEDGER_READ_FAILED", path, 0,
                    "Could not read .studio/ledger/cook-state.json.");
        return 0;
    }
    s = (const char *)bytes;
    j_skip_ws(s, len, &pos);
    if (pos >= len || s[pos] != '{') goto corrupt;
    pos++;
    j_skip_ws(s, len, &pos);
    if (pos < len && s[pos] == '}') {
        free(bytes);
        return 1;
    }

    for (;;) {
        char *top_k = NULL;
        if (!j_read_str(s, len, &pos, &top_k)) goto corrupt;
        j_skip_ws(s, len, &pos);
        if (pos >= len || s[pos] != ':') { free(top_k); goto corrupt; }
        pos++;
        if (strcmp(top_k, "files") == 0) {
            free(top_k);
            j_skip_ws(s, len, &pos);
            if (pos >= len || s[pos] != '{') goto corrupt;
            pos++;
            j_skip_ws(s, len, &pos);
            if (pos < len && s[pos] == '}') {
                pos++;
            } else {
                for (;;) {
                    char *rel_k = NULL;
                    char sha[65] = {0};
                    char *btext = NULL;
                    if (!j_read_str(s, len, &pos, &rel_k)) goto corrupt;
                    j_skip_ws(s, len, &pos);
                    if (pos >= len || s[pos] != ':') { free(rel_k); goto corrupt; }
                    pos++;
                    j_skip_ws(s, len, &pos);
                    if (pos >= len || s[pos] != '{') { free(rel_k); goto corrupt; }
                    pos++;
                    j_skip_ws(s, len, &pos);
                    if (pos < len && s[pos] == '}') {
                        pos++;
                    } else {
                        for (;;) {
                            char *fk = NULL;
                            if (!j_read_str(s, len, &pos, &fk)) { free(rel_k); free(btext); goto corrupt; }
                            j_skip_ws(s, len, &pos);
                            if (pos >= len || s[pos] != ':') { free(fk); free(rel_k); free(btext); goto corrupt; }
                            pos++;
                            if (strcmp(fk, "cooked_sha256") == 0) {
                                char *sv = NULL;
                                free(fk);
                                if (!j_read_str(s, len, &pos, &sv)) { free(rel_k); free(btext); goto corrupt; }
                                strncpy_s(sha, sizeof(sha), sv, _TRUNCATE);
                                free(sv);
                            } else if (strcmp(fk, "base_text") == 0) {
                                free(fk);
                                free(btext);
                                if (!j_read_str(s, len, &pos, &btext)) { free(rel_k); goto corrupt; }
                            } else {
                                free(fk);
                                if (!j_skip_any(s, len, &pos, 2)) { free(rel_k); free(btext); goto corrupt; }
                            }
                            j_skip_ws(s, len, &pos);
                            if (pos < len && s[pos] == '}') { pos++; break; }
                            if (pos >= len || s[pos] != ',') { free(rel_k); free(btext); goto corrupt; }
                            pos++;
                        }
                    }
                    if (!ledger_table_upsert(out, rel_k, sha, btext ? btext : "")) {
                        free(rel_k);
                        free(btext);
                        goto corrupt;
                    }
                    free(rel_k);
                    free(btext);
                    j_skip_ws(s, len, &pos);
                    if (pos < len && s[pos] == '}') { pos++; break; }
                    if (pos >= len || s[pos] != ',') goto corrupt;
                    pos++;
                }
            }
        } else {
            free(top_k);
            if (!j_skip_any(s, len, &pos, 1)) goto corrupt;
        }
        j_skip_ws(s, len, &pos);
        if (pos < len && s[pos] == '}') { pos++; break; }
        if (pos >= len || s[pos] != ',') goto corrupt;
        pos++;
    }

    free(bytes);
    return 1;

corrupt:
    free(bytes);
    ledger_table_free(out);
    df_diag_add(diags, 0, DF_SEV_ERROR, "DF_LEDGER_CORRUPT", path, 0,
                "Malformed JSON in .studio/ledger/cook-state.json.");
    return 0;
}

static int ledger_save(const char *mod_dir, const ledger_table_t *t, df_diag_list_t *diags)
{
    char path[1400];
    df_strbuf_t sb;
    char *json;
    size_t len = 0, i;
    int ok;

    if (!df_studio_ensure_layout(mod_dir, diags)) return 0;
    snprintf(path, sizeof(path), "%s\\%s", mod_dir, DF_STUDIO_COOK_STATE);

    df_sb_init(&sb);
    df_sb_append(&sb, "{\n  \"format\": 1,\n  \"files\": {");
    for (i = 0; i < t->count; i++) {
        const ledger_entry_t *e = &t->items[i];
        if (i > 0) df_sb_append_char(&sb, ',');
        df_sb_append(&sb, "\n    ");
        df_sb_append_json_escaped(&sb, e->rel_path, strlen(e->rel_path));
        df_sb_append(&sb, ": {\n      \"cooked_sha256\": ");
        df_sb_append_json_escaped(&sb, e->sha256, strlen(e->sha256));
        df_sb_append(&sb, ",\n      \"base_text\": ");
        df_sb_append_json_escaped(&sb, e->base_text, strlen(e->base_text));
        df_sb_append(&sb, "\n    }");
    }
    if (t->count > 0) df_sb_append(&sb, "\n  ");
    df_sb_append(&sb, "}\n}\n");

    json = df_sb_detach(&sb, &len);
    if (!json) return 0;
    ok = df_core_atomic_write_bytes(path, json, len);
    free(json);
    if (!ok) {
        df_diag_add(diags, 0, DF_SEV_ERROR, "DF_LEDGER_WRITE_FAILED", path, 0,
                    "Failed to atomically write .studio/ledger/cook-state.json.");
    }
    return ok;
}

int df_ledger_record_cooked_text(const char *mod_dir, const char *rel_path,
                                 const char *cooked_text, df_diag_list_t *diags)
{
    char norm_rel[1024];
    char sha[65];
    ledger_table_t table;
    int ok;

    if (!mod_dir || !mod_dir[0] || !rel_path || !cooked_text) {
        df_diag_add(diags, 0, DF_SEV_ERROR, "DF_LEDGER_INVALID_ARGS", rel_path, 0,
                    "Invalid arguments passed to df_ledger_record_cooked_text.");
        return 0;
    }
    if (!df_core_normalize_rel_path(rel_path, norm_rel, sizeof(norm_rel))) {
        df_diag_add(diags, 0, DF_SEV_ERROR, "DF_LEDGER_BAD_PATH", rel_path, 0,
                    "Invalid mod-relative path for cook-state ledger.");
        return 0;
    }
    if (!ledger_load(mod_dir, &table, diags)) return 0;

    df_core_sha256_hex(cooked_text, strlen(cooked_text), sha);
    ok = ledger_table_upsert(&table, norm_rel, sha, cooked_text) && ledger_save(mod_dir, &table, diags);
    ledger_table_free(&table);
    return ok;
}

int df_ledger_get_base_text(const char *mod_dir, const char *rel_path,
                            char **out_base_text, char out_sha256[65],
                            df_diag_list_t *diags)
{
    char norm_rel[1024];
    ledger_table_t table;
    size_t i;
    int found = 0;

    if (out_base_text) *out_base_text = NULL;
    if (out_sha256) out_sha256[0] = '\0';
    if (!mod_dir || !mod_dir[0] || !rel_path) return 0;
    if (!df_core_normalize_rel_path(rel_path, norm_rel, sizeof(norm_rel))) return 0;
    if (!ledger_load(mod_dir, &table, diags)) return 0;

    for (i = 0; i < table.count; i++) {
        if (_stricmp(table.items[i].rel_path, norm_rel) == 0) {
            if (out_base_text) {
                *out_base_text = df_core_strdup(table.items[i].base_text);
                if (!*out_base_text) break;
            }
            if (out_sha256) {
                strncpy_s(out_sha256, 65, table.items[i].sha256, _TRUNCATE);
            }
            found = 1;
            break;
        }
    }
    ledger_table_free(&table);
    return found;
}

int df_ledger_merge_or_write_cooked(const char *mod_dir, const char *rel_path,
                                    const char *new_cooked_text,
                                    int *out_conflict_count, df_diag_list_t *diags)
{
    char full_path[1400];
    size_t cooked_len;

    if (out_conflict_count) *out_conflict_count = 0;
    if (!mod_dir || !mod_dir[0] || !rel_path || !new_cooked_text) {
        df_diag_add(diags, 0, DF_SEV_ERROR, "DF_LEDGER_INVALID_ARGS", rel_path, 0,
                    "Invalid arguments passed to df_ledger_merge_or_write_cooked.");
        return 0;
    }
    if (!df_core_join_mod_path(mod_dir, rel_path, full_path, sizeof(full_path))) {
        df_diag_add(diags, 0, DF_SEV_ERROR, "DF_LEDGER_BAD_PATH", rel_path, 0,
                    "Invalid mod-relative target path.");
        return 0;
    }

    cooked_len = strlen(new_cooked_text);
    if (!df_core_file_exists(full_path)) {
        if (!df_core_atomic_write_bytes(full_path, new_cooked_text, cooked_len)) {
            df_diag_add(diags, 0, DF_SEV_ERROR, "DF_WRITE_FAILED", full_path, 0,
                        "Could not write cooked declaration to disk.");
            return 0;
        }
        return df_ledger_record_cooked_text(mod_dir, rel_path, new_cooked_text, diags);
    }

    /* Existing file on disk: perform 3-way structural CST merge (Base vs New Cook vs Disk Ours). */
    {
        unsigned char *ours_bytes = NULL;
        size_t ours_len = 0;
        char *base_text = NULL;
        char *merged_text = NULL;
        int conflicts = 0;
        int ok;

        if (!df_core_read_file_bytes(full_path, &ours_bytes, &ours_len) || !ours_bytes) {
            df_diag_add(diags, 0, DF_SEV_ERROR, "DF_READ_FAILED", full_path, 0,
                        "Could not read existing file on disk before 3-way merge.");
            return 0;
        }
        (void)df_ledger_get_base_text(mod_dir, rel_path, &base_text, NULL, diags);

        ok = df_cst_merge_3way(base_text, new_cooked_text, (const char *)ours_bytes,
                               &merged_text, &conflicts, diags);
        free(base_text);
        free(ours_bytes);
        if (!ok || !merged_text) {
            free(merged_text);
            return 0;
        }

        if (!df_core_atomic_write_bytes(full_path, merged_text, strlen(merged_text))) {
            free(merged_text);
            df_diag_add(diags, 0, DF_SEV_ERROR, "DF_WRITE_FAILED", full_path, 0,
                        "Could not write 3-way merged file to disk.");
            return 0;
        }
        free(merged_text);
        if (out_conflict_count) *out_conflict_count = conflicts;

        /* Record `new_cooked_text` as the updated cooker baseline so future re-cooks
         * continue to recognize author overrides without clobbering them. */
        return df_ledger_record_cooked_text(mod_dir, rel_path, new_cooked_text, diags);
    }
}
