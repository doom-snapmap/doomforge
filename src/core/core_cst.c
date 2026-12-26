/* core_cst.c -- Comment-preserving Concrete Syntax Tree (CST) parser, lossless
 * serializer, dotted key-path patcher, and 3-way structural merger for idTech 6
 * .decl files and JSON configuration files (mod.json, .ui.json, recipes).
 */
#include "core_internal.h"

#include <ctype.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

typedef struct df_cst_node_s {
    char *key;               /* normalized lookup key (unquoted) */
    char *name;              /* optional unquoted name for named blocks (e.g. tag "fx") */
    char *lead_trivia;       /* leading whitespace, comments, and line indentation */
    char *head_raw;          /* exact raw key/name header tokens */
    char *assign_raw;        /* exact raw assignment separator (" = ", ": ", " ", "") */
    int is_block;            /* 1 = { ... } block/object, 0 = scalar/array/bare leaf */
    int has_value;           /* 1 = has val_raw, 0 = bare flag word */
    char *val_raw;           /* exact raw value text when is_block == 0 */
    char *open_tok;          /* "{" when is_block == 1 (or "" for braceless root) */
    struct df_cst_node_s **children;
    size_t child_count;
    size_t child_cap;
    char *inner_tail_trivia; /* whitespace & comments after last child before close_tok */
    char *close_tok;         /* "}" when is_block == 1 (or "" for braceless root) */
    char *post_raw;          /* trailing ";" or "," + same-line space & inline comments */
} df_cst_node_t;

struct df_cst_doc_s {
    df_cst_format_t format;
    const char *eol;
    int uses_eq_blocks;
    int uses_semicolons;
    df_cst_node_t *root;
    char *eof_trivia;
};

/* -------------------------------------------------------------------------
 * CST node lifecycle & deep copy
 * ------------------------------------------------------------------------- */

static df_cst_node_t *cst_node_new(void)
{
    return (df_cst_node_t *)calloc(1, sizeof(df_cst_node_t));
}

static void cst_node_free(df_cst_node_t *n)
{
    size_t i;
    if (!n) return;
    free(n->key);
    free(n->name);
    free(n->lead_trivia);
    free(n->head_raw);
    free(n->assign_raw);
    free(n->val_raw);
    free(n->open_tok);
    for (i = 0; i < n->child_count; i++) cst_node_free(n->children[i]);
    free(n->children);
    free(n->inner_tail_trivia);
    free(n->close_tok);
    free(n->post_raw);
    free(n);
}

static int cst_node_add_child(df_cst_node_t *parent, df_cst_node_t *child)
{
    if (!parent || !child) return 0;
    if (parent->child_count == parent->child_cap) {
        size_t next_cap = parent->child_cap ? parent->child_cap * 2 : 8;
        df_cst_node_t **next = (df_cst_node_t **)realloc(parent->children, next_cap * sizeof(df_cst_node_t *));
        if (!next) return 0;
        parent->children = next;
        parent->child_cap = next_cap;
    }
    parent->children[parent->child_count++] = child;
    return 1;
}

static void cst_node_remove_child_at(df_cst_node_t *parent, size_t idx)
{
    if (!parent || idx >= parent->child_count) return;
    cst_node_free(parent->children[idx]);
    if (idx + 1 < parent->child_count) {
        memmove(parent->children + idx, parent->children + idx + 1,
                (parent->child_count - idx - 1) * sizeof(df_cst_node_t *));
    }
    parent->child_count--;
}

static df_cst_node_t *cst_node_clone(const df_cst_node_t *src)
{
    df_cst_node_t *dst;
    size_t i;
    if (!src) return NULL;
    dst = cst_node_new();
    if (!dst) return NULL;
    dst->key = df_core_strdup(src->key);
    dst->name = df_core_strdup(src->name);
    dst->lead_trivia = df_core_strdup(src->lead_trivia);
    dst->head_raw = df_core_strdup(src->head_raw);
    dst->assign_raw = df_core_strdup(src->assign_raw);
    dst->is_block = src->is_block;
    dst->has_value = src->has_value;
    dst->val_raw = df_core_strdup(src->val_raw);
    dst->open_tok = df_core_strdup(src->open_tok);
    dst->inner_tail_trivia = df_core_strdup(src->inner_tail_trivia);
    dst->close_tok = df_core_strdup(src->close_tok);
    dst->post_raw = df_core_strdup(src->post_raw);
    for (i = 0; i < src->child_count; i++) {
        df_cst_node_t *kc = cst_node_clone(src->children[i]);
        if (!kc || !cst_node_add_child(dst, kc)) {
            cst_node_free(kc);
            cst_node_free(dst);
            return NULL;
        }
    }
    return dst;
}

void df_cst_free(df_cst_doc_t *doc)
{
    if (!doc) return;
    cst_node_free(doc->root);
    free(doc->eof_trivia);
    free(doc);
}

df_cst_format_t df_cst_get_format(const df_cst_doc_t *doc)
{
    return doc ? doc->format : DF_CST_FMT_DECL;
}

/* -------------------------------------------------------------------------
 * Lexing & trivia helpers
 * ------------------------------------------------------------------------- */

static int is_space_ch(unsigned char c)
{
    return c == ' ' || c == '\t' || c == '\r' || c == '\n' || c == '\f';
}

static int line_at_offset(const char *s, size_t off)
{
    int line = 1;
    size_t i;
    for (i = 0; i < off && s[i]; i++) {
        if (s[i] == '\n') line++;
    }
    return line;
}

static size_t skip_trivia(const char *s, size_t len, size_t i, int *out_saw_comment, int *out_unclosed_comment)
{
    if (i == 0 && len >= 3 &&
        (unsigned char)s[0] == 0xEF && (unsigned char)s[1] == 0xBB && (unsigned char)s[2] == 0xBF) {
        i = 3;
    }
    for (;;) {
        while (i < len && is_space_ch((unsigned char)s[i])) i++;
        if (i + 1 < len && s[i] == '/' && s[i + 1] == '/') {
            if (out_saw_comment) *out_saw_comment = 1;
            i += 2;
            while (i < len && s[i] != '\n') i++;
            continue;
        }
        if (i + 1 < len && s[i] == '/' && s[i + 1] == '*') {
            if (out_saw_comment) *out_saw_comment = 1;
            i += 2;
            while (i + 1 < len && !(s[i] == '*' && s[i + 1] == '/')) i++;
            if (i + 1 >= len) {
                if (out_unclosed_comment) *out_unclosed_comment = 1;
                return len;
            }
            i += 2;
            continue;
        }
        break;
    }
    return i;
}

/* Skip horizontal spaces/tabs and single-line comments up to (not including) \r or \n. */
static size_t skip_same_line_trivia(const char *s, size_t len, size_t i, int *out_unclosed_comment)
{
    for (;;) {
        while (i < len && (s[i] == ' ' || s[i] == '\t')) i++;
        if (i + 1 < len && s[i] == '/' && s[i + 1] == '/') {
            i += 2;
            while (i < len && s[i] != '\r' && s[i] != '\n') i++;
            return i;
        }
        if (i + 1 < len && s[i] == '/' && s[i + 1] == '*') {
            size_t j = i + 2;
            int has_nl = 0;
            while (j + 1 < len && !(s[j] == '*' && s[j + 1] == '/')) {
                if (s[j] == '\n' || s[j] == '\r') has_nl = 1;
                j++;
            }
            if (j + 1 >= len) {
                if (out_unclosed_comment) *out_unclosed_comment = 1;
                return len;
            }
            if (has_nl) break;
            i = j + 2;
            continue;
        }
        break;
    }
    return i;
}

static int has_newline_between(const char *s, size_t from, size_t to)
{
    size_t i;
    for (i = from; i < to; i++) {
        if (s[i] == '\n' || s[i] == '\r') return 1;
    }
    return 0;
}

/* Unquote a double-quoted token (decoding \" \\ \n \r \t \uXXXX) or duplicate a bare word. */
static char *decode_quoted_or_word(const char *s, size_t n)
{
    df_strbuf_t sb;
    size_t i;
    if (!s) return df_core_strdup("");
    if (n < 2 || s[0] != '"' || s[n - 1] != '"') {
        return df_core_strndup(s, n);
    }
    df_sb_init(&sb);
    for (i = 1; i + 1 < n; i++) {
        char c = s[i];
        if (c == '\\' && i + 2 < n) {
            char esc = s[++i];
            if (esc == '"' || esc == '\\' || esc == '/') df_sb_append_char(&sb, esc);
            else if (esc == 'n') df_sb_append_char(&sb, '\n');
            else if (esc == 'r') df_sb_append_char(&sb, '\r');
            else if (esc == 't') df_sb_append_char(&sb, '\t');
            else if (esc == 'b') df_sb_append_char(&sb, '\b');
            else if (esc == 'f') df_sb_append_char(&sb, '\f');
            else if (esc == 'u' && i + 4 < n - 1) {
                unsigned code = 0;
                int k, valid = 1;
                for (k = 1; k <= 4; k++) {
                    char hc = s[i + (size_t)k];
                    unsigned hv = (hc >= '0' && hc <= '9') ? (unsigned)(hc - '0')
                                : (hc >= 'a' && hc <= 'f') ? (unsigned)(hc - 'a' + 10)
                                : (hc >= 'A' && hc <= 'F') ? (unsigned)(hc - 'A' + 10) : 99u;
                    if (hv > 15u) { valid = 0; break; }
                    code = (code << 4) | hv;
                }
                if (valid && code > 0 && code < 0x80u) {
                    df_sb_append_char(&sb, (char)code);
                    i += 4;
                } else {
                    df_sb_append_char(&sb, '\\');
                    df_sb_append_char(&sb, 'u');
                }
            } else {
                df_sb_append_char(&sb, esc);
            }
        } else {
            df_sb_append_char(&sb, c);
        }
    }
    return df_sb_detach(&sb, NULL);
}

static df_cst_format_t detect_cst_format(const char *s, size_t len)
{
    int saw_comment = 0, unclosed = 0;
    size_t i = skip_trivia(s, len, 0, &saw_comment, &unclosed);
    if (i >= len) return DF_CST_FMT_DECL;
    if (s[i] == '[') return DF_CST_FMT_JSON;
    if (s[i] == '{') {
        size_t j = skip_trivia(s, len, i + 1, &saw_comment, &unclosed);
        if (j < len && s[j] == '}') {
            return saw_comment ? DF_CST_FMT_DECL : DF_CST_FMT_JSON;
        }
        if (j < len && s[j] == '"') {
            size_t k = j + 1;
            while (k < len) {
                if (s[k] == '\\' && k + 1 < len) { k += 2; continue; }
                if (s[k] == '"') { k++; break; }
                if (s[k] == '\n' || s[k] == '\r') break;
                k++;
            }
            k = skip_trivia(s, len, k, &saw_comment, &unclosed);
            if (k < len && s[k] == ':') return DF_CST_FMT_JSON;
        }
        return DF_CST_FMT_DECL;
    }
    return DF_CST_FMT_DECL;
}

/* -------------------------------------------------------------------------
 * JSON CST Parser
 * ------------------------------------------------------------------------- */

static int scan_json_string_end(const char *s, size_t len, size_t start, size_t *out_end)
{
    size_t i = start;
    if (i >= len || s[i] != '"') return 0;
    i++;
    while (i < len) {
        unsigned char c = (unsigned char)s[i];
        if (c < 0x20) return 0;
        if (c == '\\') {
            if (i + 1 >= len) return 0;
            i += 2;
            continue;
        }
        if (c == '"') {
            *out_end = i + 1;
            return 1;
        }
        i++;
    }
    return 0;
}

static int scan_json_number_end(const char *s, size_t len, size_t start, size_t *out_end)
{
    size_t i = start;
    if (i < len && s[i] == '-') i++;
    if (i >= len || s[i] < '0' || s[i] > '9') return 0;
    if (s[i] == '0') {
        i++;
    } else {
        while (i < len && s[i] >= '0' && s[i] <= '9') i++;
    }
    if (i < len && s[i] == '.') {
        i++;
        if (i >= len || s[i] < '0' || s[i] > '9') return 0;
        while (i < len && s[i] >= '0' && s[i] <= '9') i++;
    }
    if (i < len && (s[i] == 'e' || s[i] == 'E')) {
        i++;
        if (i < len && (s[i] == '+' || s[i] == '-')) i++;
        if (i >= len || s[i] < '0' || s[i] > '9') return 0;
        while (i < len && s[i] >= '0' && s[i] <= '9') i++;
    }
    /* Ensure number terminates at a JSON delimiter or whitespace/comment. */
    if (i < len && !is_space_ch((unsigned char)s[i]) &&
        s[i] != ',' && s[i] != '}' && s[i] != ']' && s[i] != '/') {
        return 0;
    }
    *out_end = i;
    return 1;
}

static int scan_json_value_span(const char *s, size_t len, size_t start, int depth, size_t *out_end)
{
    size_t i = start;
    int unclosed = 0;
    if (depth > 64 || i >= len) return 0;
    if (s[i] == '"') return scan_json_string_end(s, len, i, out_end);
    if (s[i] == '-' || (s[i] >= '0' && s[i] <= '9')) return scan_json_number_end(s, len, i, out_end);
    if (len - i >= 4 && memcmp(s + i, "true", 4) == 0) { *out_end = i + 4; return 1; }
    if (len - i >= 5 && memcmp(s + i, "false", 5) == 0) { *out_end = i + 5; return 1; }
    if (len - i >= 4 && memcmp(s + i, "null", 4) == 0) { *out_end = i + 4; return 1; }

    if (s[i] == '[') {
        i++;
        i = skip_trivia(s, len, i, NULL, &unclosed);
        if (unclosed || i >= len) return 0;
        if (s[i] == ']') { *out_end = i + 1; return 1; }
        for (;;) {
            size_t elem_end = 0;
            if (!scan_json_value_span(s, len, i, depth + 1, &elem_end)) return 0;
            i = skip_trivia(s, len, elem_end, NULL, &unclosed);
            if (unclosed || i >= len) return 0;
            if (s[i] == ']') { *out_end = i + 1; return 1; }
            if (s[i] != ',') return 0;
            i = skip_trivia(s, len, i + 1, NULL, &unclosed);
            if (unclosed || i >= len) return 0;
        }
    }
    if (s[i] == '{') {
        i++;
        i = skip_trivia(s, len, i, NULL, &unclosed);
        if (unclosed || i >= len) return 0;
        if (s[i] == '}') { *out_end = i + 1; return 1; }
        for (;;) {
            size_t k_end = 0, v_end = 0;
            if (s[i] != '"' || !scan_json_string_end(s, len, i, &k_end)) return 0;
            i = skip_trivia(s, len, k_end, NULL, &unclosed);
            if (unclosed || i >= len || s[i] != ':') return 0;
            i = skip_trivia(s, len, i + 1, NULL, &unclosed);
            if (unclosed || i >= len) return 0;
            if (!scan_json_value_span(s, len, i, depth + 1, &v_end)) return 0;
            i = skip_trivia(s, len, v_end, NULL, &unclosed);
            if (unclosed || i >= len) return 0;
            if (s[i] == '}') { *out_end = i + 1; return 1; }
            if (s[i] != ',') return 0;
            i = skip_trivia(s, len, i + 1, NULL, &unclosed);
            if (unclosed || i >= len) return 0;
        }
    }
    return 0;
}

static int parse_json_object_members(const char *s, size_t len, size_t *pos,
                                     df_cst_node_t *obj, int depth, df_diag_list_t *diags)
{
    int need_member_after_comma = 0;
    if (depth > 64) {
        df_diag_add(diags, 0, DF_SEV_ERROR, "DF_CST_PARSE_ERROR", "", line_at_offset(s, *pos),
                    "JSON object nesting exceeds maximum depth 64.");
        return 0;
    }

    for (;;) {
        size_t lead_start = *pos;
        int unclosed = 0;
        size_t k_start = skip_trivia(s, len, lead_start, NULL, &unclosed);
        size_t k_end = 0, colon_pos, val_start, post_start, peek_next;
        df_cst_node_t *m;
        int saw_comma = 0;

        if (unclosed || k_start >= len) {
            df_diag_add(diags, 0, DF_SEV_ERROR, "DF_CST_PARSE_ERROR", "", line_at_offset(s, lead_start),
                        "Unclosed JSON object '{'.");
            return 0;
        }
        if (s[k_start] == '}') {
            if (need_member_after_comma) {
                df_diag_add(diags, 0, DF_SEV_ERROR, "DF_CST_PARSE_ERROR", "", line_at_offset(s, k_start),
                            "Trailing comma before '}' in JSON object.");
                return 0;
            }
            obj->inner_tail_trivia = df_core_strndup(s + lead_start, k_start - lead_start);
            obj->close_tok = df_core_strdup("}");
            *pos = k_start + 1;
            return obj->inner_tail_trivia && obj->close_tok;
        }
        if (s[k_start] != '"' || !scan_json_string_end(s, len, k_start, &k_end)) {
            df_diag_add(diags, 0, DF_SEV_ERROR, "DF_CST_PARSE_ERROR", "", line_at_offset(s, k_start),
                        "Expected double-quoted member key in JSON object.");
            return 0;
        }

        colon_pos = skip_trivia(s, len, k_end, NULL, &unclosed);
        if (unclosed || colon_pos >= len || s[colon_pos] != ':') {
            df_diag_add(diags, 0, DF_SEV_ERROR, "DF_CST_PARSE_ERROR", "", line_at_offset(s, k_end),
                        "Expected ':' after JSON object key.");
            return 0;
        }
        val_start = skip_trivia(s, len, colon_pos + 1, NULL, &unclosed);
        if (unclosed || val_start >= len) {
            df_diag_add(diags, 0, DF_SEV_ERROR, "DF_CST_PARSE_ERROR", "", line_at_offset(s, colon_pos),
                        "Missing JSON value after ':'.");
            return 0;
        }

        m = cst_node_new();
        if (!m) return 0;
        m->key = decode_quoted_or_word(s + k_start, k_end - k_start);
        m->lead_trivia = df_core_strndup(s + lead_start, k_start - lead_start);
        m->head_raw = df_core_strndup(s + k_start, k_end - k_start);
        m->assign_raw = df_core_strndup(s + k_end, val_start - k_end);

        if (s[val_start] == '{') {
            m->is_block = 1;
            m->open_tok = df_core_strdup("{");
            *pos = val_start + 1;
            if (!parse_json_object_members(s, len, pos, m, depth + 1, diags)) {
                cst_node_free(m);
                return 0;
            }
        } else {
            size_t val_end = 0;
            if (!scan_json_value_span(s, len, val_start, depth + 1, &val_end)) {
                df_diag_add(diags, 0, DF_SEV_ERROR, "DF_CST_PARSE_ERROR", "", line_at_offset(s, val_start),
                            "Malformed JSON member value.");
                cst_node_free(m);
                return 0;
            }
            m->is_block = 0;
            m->has_value = 1;
            m->val_raw = df_core_strndup(s + val_start, val_end - val_start);
            *pos = val_end;
        }

        post_start = *pos;
        peek_next = skip_trivia(s, len, post_start, NULL, &unclosed);
        if (unclosed || peek_next >= len) {
            df_diag_add(diags, 0, DF_SEV_ERROR, "DF_CST_PARSE_ERROR", "", line_at_offset(s, post_start),
                        "Unclosed JSON object after value.");
            cst_node_free(m);
            return 0;
        }
        if (s[peek_next] == ',') {
            size_t after_comma = skip_same_line_trivia(s, len, peek_next + 1, &unclosed);
            saw_comma = 1;
            *pos = after_comma;
        } else if (s[peek_next] == '}') {
            size_t same_line_end = skip_same_line_trivia(s, len, post_start, &unclosed);
            if (same_line_end > peek_next) same_line_end = peek_next;
            *pos = same_line_end;
        } else {
            df_diag_add(diags, 0, DF_SEV_ERROR, "DF_CST_PARSE_ERROR", "", line_at_offset(s, peek_next),
                        "Expected ',' or '}' after JSON object member.");
            cst_node_free(m);
            return 0;
        }

        m->post_raw = df_core_strndup(s + post_start, *pos - post_start);
        if (!cst_node_add_child(obj, m)) {
            cst_node_free(m);
            return 0;
        }
        need_member_after_comma = saw_comma;
    }
}

static int parse_json_doc(const char *s, size_t len, df_cst_doc_t *doc, df_diag_list_t *diags)
{
    int unclosed = 0;
    size_t tok_start = skip_trivia(s, len, 0, NULL, &unclosed);
    size_t pos = 0, tail_check;
    df_cst_node_t *root;

    if (unclosed || tok_start >= len) {
        df_diag_add(diags, 0, DF_SEV_ERROR, "DF_CST_PARSE_ERROR", "", 1, "Empty or comment-only JSON input.");
        return 0;
    }
    root = cst_node_new();
    if (!root) return 0;
    doc->root = root;
    root->lead_trivia = df_core_strndup(s, tok_start);
    root->head_raw = df_core_strdup("");
    root->assign_raw = df_core_strdup("");
    root->post_raw = df_core_strdup("");

    if (s[tok_start] == '{') {
        root->is_block = 1;
        root->open_tok = df_core_strdup("{");
        pos = tok_start + 1;
        if (!parse_json_object_members(s, len, &pos, root, 1, diags)) return 0;
    } else {
        size_t val_end = 0;
        if (!scan_json_value_span(s, len, tok_start, 1, &val_end)) {
            df_diag_add(diags, 0, DF_SEV_ERROR, "DF_CST_PARSE_ERROR", "", line_at_offset(s, tok_start),
                        "Invalid top-level JSON document.");
            return 0;
        }
        root->is_block = 0;
        root->has_value = 1;
        root->val_raw = df_core_strndup(s + tok_start, val_end - tok_start);
        pos = val_end;
    }

    tail_check = skip_trivia(s, len, pos, NULL, &unclosed);
    if (unclosed || tail_check != len) {
        df_diag_add(diags, 0, DF_SEV_ERROR, "DF_CST_PARSE_ERROR", "", line_at_offset(s, tail_check),
                    "Unexpected trailing tokens after top-level JSON value.");
        return 0;
    }
    doc->eof_trivia = df_core_strndup(s + pos, len - pos);
    return doc->eof_trivia != NULL;
}

/* -------------------------------------------------------------------------
 * idTech 6 .decl CST Parser
 * ------------------------------------------------------------------------- */

enum {
    DECL_TOK_EOF = 0,
    DECL_TOK_WORD,
    DECL_TOK_STR,
    DECL_TOK_GROUP,
    DECL_TOK_LBRACE,
    DECL_TOK_RBRACE,
    DECL_TOK_EQ,
    DECL_TOK_SEMI,
    DECL_TOK_BANG,
    DECL_TOK_BAD
};

typedef struct decl_tok_s {
    int kind;
    size_t start;
    size_t end;
} decl_tok_t;

static decl_tok_t decl_next_tok(const char *s, size_t len, size_t from)
{
    decl_tok_t t;
    int unclosed = 0;
    size_t i = skip_trivia(s, len, from, NULL, &unclosed);
    t.kind = DECL_TOK_EOF;
    t.start = i;
    t.end = i;
    if (unclosed) { t.kind = DECL_TOK_BAD; return t; }
    if (i >= len) return t;

    switch (s[i]) {
    case '{': t.kind = DECL_TOK_LBRACE; t.end = i + 1; return t;
    case '}': t.kind = DECL_TOK_RBRACE; t.end = i + 1; return t;
    case '=': t.kind = DECL_TOK_EQ;     t.end = i + 1; return t;
    case ';': t.kind = DECL_TOK_SEMI;   t.end = i + 1; return t;
    case '!':
        /* Treat '!' as standalone token when followed by space or '{' (e.g. key = ! {). */
        if (i + 1 >= len || is_space_ch((unsigned char)s[i + 1]) || s[i + 1] == '{') {
            t.kind = DECL_TOK_BANG;
            t.end = i + 1;
            return t;
        }
        break;
    case '"': {
        size_t j = i + 1;
        while (j < len) {
            if (s[j] == '\n' || s[j] == '\r') { t.kind = DECL_TOK_BAD; t.end = j; return t; }
            if (s[j] == '\\') {
                if (j + 1 >= len) { t.kind = DECL_TOK_BAD; t.end = len; return t; }
                j += 2;
                continue;
            }
            if (s[j] == '"') {
                t.kind = DECL_TOK_STR;
                t.end = j + 1;
                return t;
            }
            j++;
        }
        t.kind = DECL_TOK_BAD;
        t.end = len;
        return t;
    }
    case '(': {
        size_t j = i;
        int depth = 0, in_q = 0;
        while (j < len) {
            char c = s[j];
            if (in_q) {
                if (c == '\n' || c == '\r') { t.kind = DECL_TOK_BAD; t.end = j; return t; }
                if (c == '\\' && j + 1 < len) { j += 2; continue; }
                if (c == '"') in_q = 0;
                j++;
                continue;
            }
            if (c == '"') { in_q = 1; j++; continue; }
            if (c == '(') depth++;
            else if (c == ')') {
                depth--;
                if (depth == 0) {
                    t.kind = DECL_TOK_GROUP;
                    t.end = j + 1;
                    return t;
                }
            } else if (c == '{' || c == '}' || c == ';') {
                t.kind = DECL_TOK_BAD;
                t.end = j;
                return t;
            }
            j++;
        }
        t.kind = DECL_TOK_BAD;
        t.end = len;
        return t;
    }
    default:
        break;
    }

    {
        size_t j = i;
        while (j < len && !is_space_ch((unsigned char)s[j]) &&
               s[j] != '{' && s[j] != '}' && s[j] != '=' && s[j] != ';' &&
               s[j] != '"' && s[j] != '(' && s[j] != ')' &&
               !(j + 1 < len && s[j] == '/' && (s[j + 1] == '/' || s[j + 1] == '*'))) {
            j++;
        }
        if (j == i) {
            t.kind = DECL_TOK_BAD;
            t.end = i + 1;
        } else {
            t.kind = DECL_TOK_WORD;
            t.end = j;
        }
        return t;
    }
}

static int is_decl_val_tok(int kind)
{
    return kind == DECL_TOK_WORD || kind == DECL_TOK_STR || kind == DECL_TOK_GROUP || kind == DECL_TOK_BANG;
}

static int scan_decl_scalar_end(const char *s, size_t len, decl_tok_t first_tok, size_t *out_end)
{
    size_t end = first_tok.end;
    for (;;) {
        decl_tok_t nxt = decl_next_tok(s, len, end);
        if (nxt.kind == DECL_TOK_BAD) return 0;
        if (!is_decl_val_tok(nxt.kind) || has_newline_between(s, end, nxt.start)) break;
        end = nxt.end;
    }
    *out_end = end;
    return 1;
}

static size_t scan_decl_post_raw(const char *s, size_t len, size_t pos, int is_block,
                                 df_cst_doc_t *doc, int *out_unclosed)
{
    size_t cur = pos;
    for (;;) {
        size_t sp = skip_same_line_trivia(s, len, cur, out_unclosed);
        if (*out_unclosed) return len;
        if (sp < len && s[sp] == ';') {
            if (!is_block) doc->uses_semicolons = 1;
            cur = sp + 1;
            continue;
        }
        /* Also consume a semicolon placed on the next line immediately following a scalar value. */
        if (cur == pos && !is_block) {
            decl_tok_t peek = decl_next_tok(s, len, cur);
            if (peek.kind == DECL_TOK_SEMI) {
                doc->uses_semicolons = 1;
                cur = peek.end;
                continue;
            }
        }
        cur = sp;
        break;
    }
    return cur;
}

static int parse_decl_statements(const char *s, size_t len, size_t *pos,
                                 df_cst_node_t *parent, int expect_rbrace,
                                 int depth, df_cst_doc_t *doc, df_diag_list_t *diags)
{
    if (depth > 64) {
        df_diag_add(diags, 0, DF_SEV_ERROR, "DF_CST_PARSE_ERROR", "", line_at_offset(s, *pos),
                    "Decl block nesting exceeds maximum depth 64.");
        return 0;
    }

    for (;;) {
        size_t stmt_lead_start = *pos;
        size_t scan = stmt_lead_start;
        decl_tok_t t0, t1;
        df_cst_node_t *n;
        int unclosed = 0;

        for (;;) {
            t0 = decl_next_tok(s, len, scan);
            if (t0.kind == DECL_TOK_SEMI) {
                scan = t0.end;
                continue;
            }
            break;
        }

        if (t0.kind == DECL_TOK_BAD) {
            df_diag_add(diags, 0, DF_SEV_ERROR, "DF_CST_PARSE_ERROR", "", line_at_offset(s, t0.start),
                        "Malformed token, unclosed string, or unclosed block comment in decl.");
            return 0;
        }
        if (t0.kind == DECL_TOK_EOF) {
            if (expect_rbrace) {
                df_diag_add(diags, 0, DF_SEV_ERROR, "DF_CST_PARSE_ERROR", "", line_at_offset(s, stmt_lead_start),
                            "Unclosed '{' block in decl.");
                return 0;
            }
            parent->inner_tail_trivia = df_core_strndup(s + stmt_lead_start, len - stmt_lead_start);
            *pos = len;
            return parent->inner_tail_trivia != NULL;
        }
        if (t0.kind == DECL_TOK_RBRACE) {
            if (!expect_rbrace) {
                df_diag_add(diags, 0, DF_SEV_ERROR, "DF_CST_PARSE_ERROR", "", line_at_offset(s, t0.start),
                            "Unexpected closing '}' at top level of decl.");
                return 0;
            }
            parent->inner_tail_trivia = df_core_strndup(s + stmt_lead_start, t0.start - stmt_lead_start);
            parent->close_tok = df_core_strdup("}");
            *pos = t0.end;
            return parent->inner_tail_trivia && parent->close_tok;
        }

        n = cst_node_new();
        if (!n) return 0;
        n->lead_trivia = df_core_strndup(s + stmt_lead_start, t0.start - stmt_lead_start);

        if (t0.kind == DECL_TOK_LBRACE) {
            /* Anonymous nested block: { ... } */
            size_t sub_pos = t0.end;
            n->key = df_core_strdup("");
            n->head_raw = df_core_strdup("");
            n->assign_raw = df_core_strdup("");
            n->is_block = 1;
            n->open_tok = df_core_strdup("{");
            if (!parse_decl_statements(s, len, &sub_pos, n, 1, depth + 1, doc, diags)) {
                cst_node_free(n);
                return 0;
            }
            *pos = sub_pos;
        } else {
            size_t head_end = t0.end;
            decl_tok_t op_tok;

            if (t0.kind != DECL_TOK_WORD && t0.kind != DECL_TOK_STR) {
                df_diag_add(diags, 0, DF_SEV_ERROR, "DF_CST_PARSE_ERROR", "", line_at_offset(s, t0.start),
                            "Expected identifier or quoted key at start of decl statement.");
                cst_node_free(n);
                return 0;
            }

            n->key = decode_quoted_or_word(s + t0.start, t0.end - t0.start);
            t1 = decl_next_tok(s, len, t0.end);
            if (t1.kind == DECL_TOK_BAD) {
                df_diag_add(diags, 0, DF_SEV_ERROR, "DF_CST_PARSE_ERROR", "", line_at_offset(s, t1.start),
                            "Malformed token after decl key.");
                cst_node_free(n);
                return 0;
            }

            op_tok = t1;
            if ((t1.kind == DECL_TOK_WORD || t1.kind == DECL_TOK_STR || t1.kind == DECL_TOK_GROUP) &&
                !has_newline_between(s, t0.end, t1.start)) {
                decl_tok_t t2 = decl_next_tok(s, len, t1.end);
                if (t2.kind == DECL_TOK_BAD) {
                    df_diag_add(diags, 0, DF_SEV_ERROR, "DF_CST_PARSE_ERROR", "", line_at_offset(s, t2.start),
                                "Malformed token in decl statement.");
                    cst_node_free(n);
                    return 0;
                }
                if (t2.kind == DECL_TOK_LBRACE || t2.kind == DECL_TOK_EQ) {
                    /* Named block or named assignment: tag "fx_blade" { ... } */
                    n->name = decode_quoted_or_word(s + t1.start, t1.end - t1.start);
                    head_end = t1.end;
                    op_tok = t2;
                } else if ((t2.kind == DECL_TOK_WORD || t2.kind == DECL_TOK_STR) &&
                           !has_newline_between(s, t1.end, t2.start)) {
                    decl_tok_t t3 = decl_next_tok(s, len, t2.end);
                    if (t3.kind == DECL_TOK_EQ || t3.kind == DECL_TOK_LBRACE) {
                        /* 3-token type-annotated field: "bool" "" "noFlood" = true; */
                        free(n->key);
                        n->key = decode_quoted_or_word(s + t2.start, t2.end - t2.start);
                        head_end = t2.end;
                        op_tok = t3;
                    }
                }
            }

            n->head_raw = df_core_strndup(s + t0.start, head_end - t0.start);

            if (op_tok.kind == DECL_TOK_EQ) {
                decl_tok_t rhs = decl_next_tok(s, len, op_tok.end);
                if (rhs.kind == DECL_TOK_BANG) {
                    decl_tok_t after_bang = decl_next_tok(s, len, rhs.end);
                    if (after_bang.kind == DECL_TOK_LBRACE) rhs = after_bang;
                }
                if (rhs.kind == DECL_TOK_BAD || rhs.kind == DECL_TOK_EOF ||
                    rhs.kind == DECL_TOK_RBRACE || rhs.kind == DECL_TOK_SEMI) {
                    df_diag_add(diags, 0, DF_SEV_ERROR, "DF_CST_PARSE_ERROR", "", line_at_offset(s, op_tok.start),
                                "Missing value or '{' after '=' in decl.");
                    cst_node_free(n);
                    return 0;
                }
                if (rhs.kind == DECL_TOK_LBRACE) {
                    size_t sub_pos = rhs.end;
                    doc->uses_eq_blocks = 1;
                    n->assign_raw = df_core_strndup(s + head_end, rhs.start - head_end);
                    n->is_block = 1;
                    n->open_tok = df_core_strdup("{");
                    if (!parse_decl_statements(s, len, &sub_pos, n, 1, depth + 1, doc, diags)) {
                        cst_node_free(n);
                        return 0;
                    }
                    *pos = sub_pos;
                } else {
                    size_t val_end = 0;
                    if (!scan_decl_scalar_end(s, len, rhs, &val_end)) {
                        df_diag_add(diags, 0, DF_SEV_ERROR, "DF_CST_PARSE_ERROR", "", line_at_offset(s, rhs.start),
                                    "Invalid scalar value after '=' in decl.");
                        cst_node_free(n);
                        return 0;
                    }
                    n->assign_raw = df_core_strndup(s + head_end, rhs.start - head_end);
                    n->is_block = 0;
                    n->has_value = 1;
                    n->val_raw = df_core_strndup(s + rhs.start, val_end - rhs.start);
                    *pos = val_end;
                }
            } else if (op_tok.kind == DECL_TOK_LBRACE ||
                       (op_tok.kind == DECL_TOK_BANG && decl_next_tok(s, len, op_tok.end).kind == DECL_TOK_LBRACE)) {
                decl_tok_t lb = (op_tok.kind == DECL_TOK_LBRACE) ? op_tok : decl_next_tok(s, len, op_tok.end);
                size_t sub_pos = lb.end;
                n->assign_raw = df_core_strndup(s + head_end, lb.start - head_end);
                n->is_block = 1;
                n->open_tok = df_core_strdup("{");
                if (!parse_decl_statements(s, len, &sub_pos, n, 1, depth + 1, doc, diags)) {
                    cst_node_free(n);
                    return 0;
                }
                *pos = sub_pos;
            } else if (is_decl_val_tok(op_tok.kind) && !has_newline_between(s, head_end, op_tok.start)) {
                /* Space-separated key value statement (md6Def / Graphics SDK / archetype decls). */
                size_t val_end = 0;
                if (!scan_decl_scalar_end(s, len, op_tok, &val_end)) {
                    df_diag_add(diags, 0, DF_SEV_ERROR, "DF_CST_PARSE_ERROR", "", line_at_offset(s, op_tok.start),
                                "Invalid space-assigned value in decl.");
                    cst_node_free(n);
                    return 0;
                }
                n->assign_raw = df_core_strndup(s + head_end, op_tok.start - head_end);
                n->is_block = 0;
                n->has_value = 1;
                n->val_raw = df_core_strndup(s + op_tok.start, val_end - op_tok.start);
                *pos = val_end;
            } else {
                /* Bare single-word statement. */
                n->assign_raw = df_core_strdup("");
                n->is_block = 0;
                n->has_value = 0;
                n->val_raw = NULL;
                *pos = head_end;
            }
        }

        {
            size_t post_start = *pos;
            size_t post_end = scan_decl_post_raw(s, len, post_start, n->is_block, doc, &unclosed);
            if (unclosed) {
                df_diag_add(diags, 0, DF_SEV_ERROR, "DF_CST_PARSE_ERROR", "", line_at_offset(s, post_start),
                            "Unclosed block comment in decl.");
                cst_node_free(n);
                return 0;
            }
            n->post_raw = df_core_strndup(s + post_start, post_end - post_start);
            *pos = post_end;
        }

        if (!cst_node_add_child(parent, n)) {
            cst_node_free(n);
            return 0;
        }
    }
}

static int parse_decl_doc(const char *s, size_t len, df_cst_doc_t *doc, df_diag_list_t *diags)
{
    decl_tok_t first = decl_next_tok(s, len, 0);
    df_cst_node_t *root;

    if (first.kind == DECL_TOK_BAD) {
        df_diag_add(diags, 0, DF_SEV_ERROR, "DF_CST_PARSE_ERROR", "", line_at_offset(s, first.start),
                    "Malformed leading comment or token in decl.");
        return 0;
    }

    root = cst_node_new();
    if (!root) return 0;
    doc->root = root;
    root->is_block = 1;
    root->head_raw = df_core_strdup("");
    root->assign_raw = df_core_strdup("");

    if (first.kind == DECL_TOK_LBRACE) {
        size_t pos = first.end;
        int unclosed = 0;
        size_t post_end;
        decl_tok_t after;

        root->lead_trivia = df_core_strndup(s, first.start);
        root->open_tok = df_core_strdup("{");
        if (!parse_decl_statements(s, len, &pos, root, 1, 1, doc, diags)) return 0;

        post_end = scan_decl_post_raw(s, len, pos, 1, doc, &unclosed);
        if (unclosed) return 0;
        root->post_raw = df_core_strndup(s + pos, post_end - pos);
        pos = post_end;

        for (;;) {
            after = decl_next_tok(s, len, pos);
            if (after.kind == DECL_TOK_SEMI) { pos = after.end; continue; }
            break;
        }
        if (after.kind != DECL_TOK_EOF) {
            df_diag_add(diags, 0, DF_SEV_ERROR, "DF_CST_PARSE_ERROR", "", line_at_offset(s, after.start),
                        "Unexpected tokens after closing '}' of outer decl body.");
            return 0;
        }
        doc->eof_trivia = df_core_strndup(s + post_end, len - post_end);
        return doc->eof_trivia != NULL;
    } else {
        size_t pos = 0;
        root->lead_trivia = df_core_strdup("");
        root->open_tok = df_core_strdup("");
        root->close_tok = df_core_strdup("");
        root->post_raw = df_core_strdup("");
        if (!parse_decl_statements(s, len, &pos, root, 0, 0, doc, diags)) return 0;
        doc->eof_trivia = df_core_strdup("");
        return doc->eof_trivia != NULL;
    }
}

/* -------------------------------------------------------------------------
 * Public CST parse & serialize entry points
 * ------------------------------------------------------------------------- */

int df_cst_parse_as(const char *text, df_cst_format_t fmt, df_cst_doc_t **out_doc, df_diag_list_t *diags)
{
    df_cst_doc_t *doc;
    size_t len, i;
    int has_crlf = 0;
    int ok;

    if (!out_doc) return 0;
    *out_doc = NULL;
    if (!text) {
        df_diag_add(diags, 0, DF_SEV_ERROR, "DF_CST_PARSE_ERROR", "", 0, "NULL text passed to df_cst_parse.");
        return 0;
    }
    len = strlen(text);
    for (i = 0; i + 1 < len; i++) {
        if (text[i] == '\r' && text[i + 1] == '\n') { has_crlf = 1; break; }
    }

    doc = (df_cst_doc_t *)calloc(1, sizeof(df_cst_doc_t));
    if (!doc) return 0;
    doc->eol = has_crlf ? "\r\n" : "\n";
    doc->format = (fmt == DF_CST_FMT_AUTO) ? detect_cst_format(text, len) : fmt;
    doc->uses_eq_blocks = 1;
    doc->uses_semicolons = 1;

    if (doc->format == DF_CST_FMT_JSON) {
        ok = parse_json_doc(text, len, doc, diags);
    } else {
        doc->uses_eq_blocks = 0;
        doc->uses_semicolons = 0;
        ok = parse_decl_doc(text, len, doc, diags);
        if (doc->root && doc->root->child_count == 0) {
            doc->uses_eq_blocks = 1;
            doc->uses_semicolons = 1;
        }
    }

    if (!ok) {
        df_cst_free(doc);
        return 0;
    }
    *out_doc = doc;
    return 1;
}

int df_cst_parse(const char *text, df_cst_doc_t **out_doc, df_diag_list_t *diags)
{
    return df_cst_parse_as(text, DF_CST_FMT_AUTO, out_doc, diags);
}

static void cst_emit_node(df_strbuf_t *sb, const df_cst_node_t *n)
{
    size_t i;
    if (!n) return;
    if (n->lead_trivia) df_sb_append(sb, n->lead_trivia);
    if (n->head_raw) df_sb_append(sb, n->head_raw);
    if (n->assign_raw) df_sb_append(sb, n->assign_raw);
    if (n->is_block) {
        if (n->open_tok) df_sb_append(sb, n->open_tok);
        for (i = 0; i < n->child_count; i++) {
            cst_emit_node(sb, n->children[i]);
        }
        if (n->inner_tail_trivia) df_sb_append(sb, n->inner_tail_trivia);
        if (n->close_tok) df_sb_append(sb, n->close_tok);
    } else if (n->has_value && n->val_raw) {
        df_sb_append(sb, n->val_raw);
    }
    if (n->post_raw) df_sb_append(sb, n->post_raw);
}

char *df_cst_serialize(const df_cst_doc_t *doc, size_t *out_len)
{
    df_strbuf_t sb;
    if (!doc || !doc->root) {
        if (out_len) *out_len = 0;
        return NULL;
    }
    df_sb_init(&sb);
    cst_emit_node(&sb, doc->root);
    if (doc->eof_trivia) df_sb_append(&sb, doc->eof_trivia);
    return df_sb_detach(&sb, out_len);
}

/* -------------------------------------------------------------------------
 * Dotted key-path navigation, indentation inference, JSON comma maintenance
 * ------------------------------------------------------------------------- */

static int cst_key_eq(df_cst_format_t fmt, const char *a, const char *b)
{
    if (!a && !b) return 1;
    if (!a || !b) return 0;
    return (fmt == DF_CST_FMT_JSON) ? (strcmp(a, b) == 0) : (_stricmp(a, b) == 0);
}

/* Parse one dotted path segment, supporting optional named-block brackets: tag[fx_blade] or tag["fx_blade"].
 * Note: item[0] has numeric digits inside [...] and is a single literal key "item[0]", NOT a named block! */
static const char *next_path_segment(const char *p, char *out_key, size_t key_cap,
                                     char *out_name, size_t name_cap, int *out_has_name)
{
    const char *dot;
    size_t seg_len;
    const char *lb;

    out_key[0] = '\0';
    out_name[0] = '\0';
    *out_has_name = 0;
    if (!p || !p[0]) return NULL;

    /* Find next '.' not inside [...] or "...". */
    {
        int in_q = 0, br = 0;
        const char *c = p;
        while (*c) {
            if (*c == '"' && (c == p || c[-1] != '\\')) in_q = !in_q;
            else if (!in_q) {
                if (*c == '[') br++;
                else if (*c == ']' && br > 0) br--;
                else if (*c == '.' && br == 0) break;
            }
            c++;
        }
        dot = *c == '.' ? c : NULL;
        seg_len = dot ? (size_t)(dot - p) : strlen(p);
    }

    lb = (const char *)memchr(p, '[', seg_len);
    if (lb && p[seg_len - 1] == ']') {
        size_t inner_len = (size_t)((p + seg_len - 1) - (lb + 1));
        const char *inner = lb + 1;
        size_t d;
        int all_digits = inner_len > 0;
        for (d = 0; d < inner_len; d++) {
            if (inner[d] < '0' || inner[d] > '9') { all_digits = 0; break; }
        }
        if (!all_digits) {
            size_t klen = (size_t)(lb - p);
            if (klen >= key_cap) klen = key_cap - 1;
            memcpy(out_key, p, klen);
            out_key[klen] = '\0';

            if (inner_len >= 2 && inner[0] == '"' && inner[inner_len - 1] == '"') {
                inner++;
                inner_len -= 2;
            }
            if (inner_len >= name_cap) inner_len = name_cap - 1;
            memcpy(out_name, inner, inner_len);
            out_name[inner_len] = '\0';
            *out_has_name = 1;
            return dot ? (dot + 1) : (p + seg_len);
        }
    }

    if (seg_len >= key_cap) seg_len = key_cap - 1;
    memcpy(out_key, p, seg_len);
    out_key[seg_len] = '\0';
    return dot ? (dot + 1) : (p + seg_len);
}

static df_cst_node_t *find_child_segment(df_cst_format_t fmt, const df_cst_node_t *block,
                                         const char *seg_key, const char *seg_name, int has_seg_name,
                                         const char **io_rest_path, size_t *out_idx)
{
    size_t i;
    if (!block || !block->is_block) return NULL;

    for (i = 0; i < block->child_count; i++) {
        df_cst_node_t *c = block->children[i];
        if (!cst_key_eq(fmt, c->key, seg_key)) continue;
        if (has_seg_name) {
            if (c->name && cst_key_eq(fmt, c->name, seg_name)) {
                if (out_idx) *out_idx = i;
                return c;
            }
            continue;
        }
        if (!c->name) {
            if (out_idx) *out_idx = i;
            return c;
        }
        /* Also allow dotted lookup `tag.fx_blade.origin` where next segment matches c->name. */
        if (io_rest_path && *io_rest_path && (*io_rest_path)[0]) {
            char next_k[256], next_n[256];
            int next_has_n = 0;
            const char *after_next = next_path_segment(*io_rest_path, next_k, sizeof(next_k),
                                                       next_n, sizeof(next_n), &next_has_n);
            if (!next_has_n && cst_key_eq(fmt, c->name, next_k)) {
                *io_rest_path = after_next;
                if (out_idx) *out_idx = i;
                return c;
            }
        }
    }
    return NULL;
}

static const df_cst_node_t *resolve_node_by_path(const df_cst_doc_t *doc, const char *key_path)
{
    const df_cst_node_t *cur;
    const char *p = key_path;
    if (!doc || !doc->root || !key_path || !key_path[0]) return NULL;
    cur = doc->root;
    while (p && *p) {
        char sk[256], sn[256];
        int has_sn = 0;
        if (!cur || !cur->is_block) return NULL;
        p = next_path_segment(p, sk, sizeof(sk), sn, sizeof(sn), &has_sn);
        cur = find_child_segment(doc->format, cur, sk, sn, has_sn, &p, NULL);
        if (!cur) return NULL;
    }
    return cur;
}

char *df_cst_get_raw_value(const df_cst_doc_t *doc, const char *key_path)
{
    const df_cst_node_t *n = resolve_node_by_path(doc, key_path);
    if (!n || n->is_block || !n->has_value || !n->val_raw) return NULL;
    return df_core_strdup(n->val_raw);
}

char *df_cst_get_value(const df_cst_doc_t *doc, const char *key_path)
{
    const df_cst_node_t *n = resolve_node_by_path(doc, key_path);
    size_t len;
    if (!n || n->is_block || !n->has_value || !n->val_raw) return NULL;
    len = strlen(n->val_raw);
    if (len >= 2 && n->val_raw[0] == '"' && n->val_raw[len - 1] == '"') {
        size_t q_end = 0;
        if (scan_json_string_end(n->val_raw, len, 0, &q_end) && q_end == len) {
            return decode_quoted_or_word(n->val_raw, len);
        }
    }
    return df_core_strdup(n->val_raw);
}

/* Extract the horizontal indent string after the last newline of trivia. */
static void extract_line_indent(const char *trivia, char *out_indent, size_t cap)
{
    const char *last_nl;
    size_t w = 0;
    out_indent[0] = '\0';
    if (!trivia || cap < 2) return;
    last_nl = strrchr(trivia, '\n');
    if (last_nl) {
        const char *p = last_nl + 1;
        while ((*p == ' ' || *p == '\t') && w + 1 < cap) {
            out_indent[w++] = *p++;
        }
    }
    out_indent[w] = '\0';
}

static void infer_child_indent(const df_cst_doc_t *doc, const df_cst_node_t *block,
                               char *out_child_indent, size_t child_cap,
                               char *out_parent_indent, size_t parent_cap)
{
    const char *step = (doc->format == DF_CST_FMT_JSON) ? "  " : "\t";
    extract_line_indent(block->lead_trivia, out_parent_indent, parent_cap);

    if (block->child_count > 0) {
        const df_cst_node_t *last = block->children[block->child_count - 1];
        extract_line_indent(last->lead_trivia, out_child_indent, child_cap);
        if (out_child_indent[0] || block == doc->root) return;
    }
    if (block == doc->root && (!block->open_tok || !block->open_tok[0])) {
        out_child_indent[0] = '\0';
        return;
    }
    snprintf(out_child_indent, child_cap, "%s%s", out_parent_indent, step);
}

static void fix_json_object_commas(df_cst_node_t *block)
{
    size_t i;
    if (!block || !block->is_block) return;
    for (i = 0; i < block->child_count; i++) {
        df_cst_node_t *c = block->children[i];
        const char *pr = c->post_raw ? c->post_raw : "";
        const char *comma = strchr(pr, ',');
        int want_comma = (i + 1 < block->child_count);

        if (want_comma && !comma) {
            df_strbuf_t sb;
            df_sb_init(&sb);
            df_sb_append_char(&sb, ',');
            df_sb_append(&sb, pr);
            free(c->post_raw);
            c->post_raw = df_sb_detach(&sb, NULL);
        } else if (!want_comma && comma) {
            df_strbuf_t sb;
            df_sb_init(&sb);
            df_sb_append_n(&sb, pr, (size_t)(comma - pr));
            df_sb_append(&sb, comma + 1);
            free(c->post_raw);
            c->post_raw = df_sb_detach(&sb, NULL);
        }
    }
}

static char *format_json_quoted(const char *raw)
{
    df_strbuf_t sb;
    df_sb_init(&sb);
    df_sb_append_json_escaped(&sb, raw, strlen(raw));
    return df_sb_detach(&sb, NULL);
}

static char *normalize_value_for_target(const df_cst_doc_t *doc, const df_cst_node_t *existing, const char *value)
{
    size_t len;
    if (!value) value = "";
    len = strlen(value);

    if (doc->format == DF_CST_FMT_JSON) {
        size_t end = 0;
        if (len > 0 && scan_json_value_span(value, len, 0, 1, &end) && end == len) {
            return df_core_strdup(value);
        }
        return format_json_quoted(value);
    }

    /* Decl format: preserve existing quotes if existing scalar was a single quoted string and new value isn't quoted. */
    if (len >= 2 && ((value[0] == '"' && value[len - 1] == '"') || (value[0] == '(' && value[len - 1] == ')'))) {
        return df_core_strdup(value);
    }
    if (existing && existing->val_raw) {
        size_t olen = strlen(existing->val_raw);
        if (olen >= 2 && existing->val_raw[0] == '"' && existing->val_raw[olen - 1] == '"') {
            return format_json_quoted(value);
        }
    }

    /* For new decl keys: bare numbers, numeric vectors, booleans, and simple identifiers stay unquoted;
     * paths/strings containing '/', '\\', ':', spaces with non-numeric letters, or empty strings get quoted. */
    if (len == 0) return df_core_strdup("\"\"");
    if (strcmp(value, "true") == 0 || strcmp(value, "false") == 0) return df_core_strdup(value);
    {
        size_t i;
        int all_num_vec = 1;
        int simple_ident = 1;
        for (i = 0; i < len; i++) {
            char c = value[i];
            if (!((c >= '0' && c <= '9') || c == '-' || c == '+' || c == '.' || c == 'e' || c == 'E' || c == ' ')) {
                all_num_vec = 0;
            }
            if (!((c >= 'a' && c <= 'z') || (c >= 'A' && c <= 'Z') || (c >= '0' && c <= '9') || c == '_')) {
                simple_ident = 0;
            }
        }
        if (all_num_vec || simple_ident) return df_core_strdup(value);
    }
    return format_json_quoted(value);
}

static df_cst_node_t *create_new_child_node(const df_cst_doc_t *doc, df_cst_node_t *parent,
                                            const char *key, const char *name, int has_name,
                                            int is_block, const char *formatted_val)
{
    char child_indent[128], parent_indent[128];
    df_cst_node_t *n = cst_node_new();
    df_strbuf_t sb;
    int was_empty = (parent->child_count == 0);

    if (!n) return NULL;
    infer_child_indent(doc, parent, child_indent, sizeof(child_indent), parent_indent, sizeof(parent_indent));

    n->key = df_core_strdup(key);
    n->name = (has_name && name && name[0]) ? df_core_strdup(name) : NULL;

    df_sb_init(&sb);
    if (!(parent == doc->root && (!parent->open_tok || !parent->open_tok[0]) && was_empty)) {
        df_sb_append(&sb, doc->eol);
    }
    df_sb_append(&sb, child_indent);
    n->lead_trivia = df_sb_detach(&sb, NULL);

    if (doc->format == DF_CST_FMT_JSON) {
        n->head_raw = format_json_quoted(key);
        n->assign_raw = df_core_strdup(": ");
        n->post_raw = df_core_strdup("");
    } else {
        df_sb_init(&sb);
        df_sb_append(&sb, key);
        if (n->name) {
            df_sb_append_char(&sb, ' ');
            df_sb_append_json_escaped(&sb, n->name, strlen(n->name));
        }
        n->head_raw = df_sb_detach(&sb, NULL);

        if (is_block) {
            n->assign_raw = df_core_strdup((doc->uses_eq_blocks && !n->name) ? " = " : " ");
            n->post_raw = df_core_strdup("");
        } else {
            /* Match sibling assignment style (" = " vs " "). */
            const char *sample_assign = " = ";
            const char *sample_post = doc->uses_semicolons ? ";" : "";
            if (parent->child_count > 0) {
                size_t k;
                for (k = 0; k < parent->child_count; k++) {
                    if (!parent->children[k]->is_block && parent->children[k]->has_value) {
                        sample_assign = parent->children[k]->assign_raw ? parent->children[k]->assign_raw : " = ";
                        sample_post = (parent->children[k]->post_raw && strchr(parent->children[k]->post_raw, ';')) ? ";" : "";
                        break;
                    }
                }
            }
            n->assign_raw = df_core_strdup(sample_assign);
            n->post_raw = df_core_strdup(sample_post);
        }
    }

    if (is_block) {
        df_sb_init(&sb);
        df_sb_append(&sb, doc->eol);
        df_sb_append(&sb, child_indent);
        n->is_block = 1;
        n->open_tok = df_core_strdup("{");
        n->inner_tail_trivia = df_sb_detach(&sb, NULL);
        n->close_tok = df_core_strdup("}");
    } else {
        n->is_block = 0;
        n->has_value = 1;
        n->val_raw = df_core_strdup(formatted_val ? formatted_val : "\"\"");
    }

    if (was_empty && parent->open_tok && parent->open_tok[0] &&
        (!parent->inner_tail_trivia || !strchr(parent->inner_tail_trivia, '\n'))) {
        df_sb_init(&sb);
        df_sb_append(&sb, doc->eol);
        df_sb_append(&sb, parent_indent);
        free(parent->inner_tail_trivia);
        parent->inner_tail_trivia = df_sb_detach(&sb, NULL);
    }

    if (!cst_node_add_child(parent, n)) {
        cst_node_free(n);
        return NULL;
    }
    if (doc->format == DF_CST_FMT_JSON) {
        fix_json_object_commas(parent);
    }
    return n;
}

int df_cst_set_value(df_cst_doc_t *doc, const char *key_path, const char *value, df_diag_list_t *diags)
{
    df_cst_node_t *cur;
    const char *p = key_path;

    if (!doc || !doc->root || !doc->root->is_block || !key_path || !key_path[0]) {
        df_diag_add(diags, 0, DF_SEV_ERROR, "DF_CST_INVALID_KEY_PATH", "", 0,
                    "Invalid CST document or empty key path.");
        return 0;
    }

    cur = doc->root;
    while (p && *p) {
        char sk[256], sn[256];
        int has_sn = 0;
        const char *next_p = next_path_segment(p, sk, sizeof(sk), sn, sizeof(sn), &has_sn);
        int is_leaf = (!next_p || !*next_p);
        const char *look_ahead = next_p;
        df_cst_node_t *child = find_child_segment(doc->format, cur, sk, sn, has_sn, &look_ahead, NULL);

        if (child && look_ahead != next_p) {
            /* Dotted named block matched two segments (`tag.fx_blade`); re-evaluate leaf status. */
            next_p = look_ahead;
            is_leaf = (!next_p || !*next_p);
        }

        if (is_leaf) {
            char *norm_val = normalize_value_for_target(doc, child, value);
            if (!norm_val) return 0;
            if (child) {
                if (child->is_block) {
                    free(norm_val);
                    df_diag_add(diags, 0, DF_SEV_ERROR, "DF_CST_TYPE_MISMATCH", "", 0,
                                "Cannot overwrite a CST block/object with a scalar value.");
                    return 0;
                }
                free(child->val_raw);
                child->val_raw = norm_val;
                child->has_value = 1;
                return 1;
            } else {
                df_cst_node_t *added = create_new_child_node(doc, cur, sk, sn, has_sn, 0, norm_val);
                free(norm_val);
                return added != NULL;
            }
        } else {
            if (!child) {
                child = create_new_child_node(doc, cur, sk, sn, has_sn, 1, NULL);
                if (!child) return 0;
            } else if (!child->is_block) {
                df_diag_add(diags, 0, DF_SEV_ERROR, "DF_CST_TYPE_MISMATCH", "", 0,
                            "Intermediate key in path is a scalar leaf, not a block/object.");
                return 0;
            }
            cur = child;
            p = next_p;
        }
    }
    return 0;
}

int df_cst_delete_key(df_cst_doc_t *doc, const char *key_path)
{
    df_cst_node_t *cur;
    const char *p = key_path;

    if (!doc || !doc->root || !doc->root->is_block || !key_path || !key_path[0]) return 0;
    cur = doc->root;
    while (p && *p) {
        char sk[256], sn[256];
        int has_sn = 0;
        size_t idx = 0;
        const char *next_p = next_path_segment(p, sk, sizeof(sk), sn, sizeof(sn), &has_sn);
        const char *look_ahead = next_p;
        df_cst_node_t *child = find_child_segment(doc->format, cur, sk, sn, has_sn, &look_ahead, &idx);
        if (!child) return 0;
        next_p = look_ahead;
        if (!next_p || !*next_p) {
            cst_node_remove_child_at(cur, idx);
            if (doc->format == DF_CST_FMT_JSON) {
                fix_json_object_commas(cur);
            }
            return 1;
        }
        if (!child->is_block) return 0;
        cur = child;
        p = next_p;
    }
    return 0;
}

/* -------------------------------------------------------------------------
 * 3-Way Structural CST Merger (Base vs Theirs [New Cook] vs Ours [Author])
 * ------------------------------------------------------------------------- */

/* Normalize whitespace outside double quotes for semantic scalar comparison. */
static char *canonicalize_scalar(const char *val_raw)
{
    df_strbuf_t sb;
    size_t i = 0, n;
    int in_q = 0, prev_sp = 0;
    if (!val_raw) return df_core_strdup("");
    n = strlen(val_raw);
    while (i < n && is_space_ch((unsigned char)val_raw[i])) i++;
    while (n > i && is_space_ch((unsigned char)val_raw[n - 1])) n--;

    df_sb_init(&sb);
    for (; i < n; i++) {
        char c = val_raw[i];
        if (in_q) {
            df_sb_append_char(&sb, c);
            if (c == '\\' && i + 1 < n) {
                df_sb_append_char(&sb, val_raw[++i]);
                continue;
            }
            if (c == '"') in_q = 0;
            continue;
        }
        if (c == '"') {
            in_q = 1;
            prev_sp = 0;
            df_sb_append_char(&sb, c);
        } else if (is_space_ch((unsigned char)c)) {
            if (!prev_sp) {
                df_sb_append_char(&sb, ' ');
                prev_sp = 1;
            }
        } else {
            prev_sp = 0;
            df_sb_append_char(&sb, c);
        }
    }
    return df_sb_detach(&sb, NULL);
}

static int cst_scalar_equal(const df_cst_node_t *a, const df_cst_node_t *b)
{
    char *ca, *cb;
    int eq;
    if (a->has_value != b->has_value) return 0;
    if (!a->has_value) return 1;
    ca = canonicalize_scalar(a->val_raw);
    cb = canonicalize_scalar(b->val_raw);
    eq = (ca && cb && strcmp(ca, cb) == 0);
    free(ca);
    free(cb);
    return eq;
}

static int cst_same_slot(df_cst_format_t fmt, const df_cst_node_t *a, const df_cst_node_t *b)
{
    if (!cst_key_eq(fmt, a->key, b->key)) return 0;
    if (!a->name && !b->name) return 1;
    return a->name && b->name && cst_key_eq(fmt, a->name, b->name);
}

/* Occurrence index (0-based) of `block->children[idx]` among prior siblings with the same (key, name). */
static size_t child_occurrence_of(df_cst_format_t fmt, const df_cst_node_t *block, size_t idx)
{
    size_t k, occ = 0;
    const df_cst_node_t *target = block->children[idx];
    for (k = 0; k < idx; k++) {
        if (cst_same_slot(fmt, block->children[k], target)) occ++;
    }
    return occ;
}

static df_cst_node_t *find_matching_occ(df_cst_format_t fmt, const df_cst_node_t *block,
                                        const df_cst_node_t *proto, size_t want_occ, size_t *out_idx)
{
    size_t i, occ = 0;
    if (!block || !block->is_block) return NULL;
    for (i = 0; i < block->child_count; i++) {
        if (cst_same_slot(fmt, block->children[i], proto)) {
            if (occ == want_occ) {
                if (out_idx) *out_idx = i;
                return block->children[i];
            }
            occ++;
        }
    }
    return NULL;
}

static int cst_node_equal(df_cst_format_t fmt, const df_cst_node_t *a, const df_cst_node_t *b)
{
    size_t i;
    if (!a && !b) return 1;
    if (!a || !b) return 0;
    if (a->is_block != b->is_block) return 0;
    if (!a->is_block) return cst_scalar_equal(a, b);
    if (a->child_count != b->child_count) return 0;
    for (i = 0; i < a->child_count; i++) {
        size_t occ = child_occurrence_of(fmt, a, i);
        const df_cst_node_t *bm = find_matching_occ(fmt, b, a->children[i], occ, NULL);
        if (!bm || !cst_node_equal(fmt, a->children[i], bm)) return 0;
    }
    return 1;
}

static void format_merge_path(const char *prefix, const df_cst_node_t *node, size_t occ,
                              char *out_path, size_t cap)
{
    char seg[320];
    if (node->name && node->name[0]) {
        if (occ > 0) snprintf(seg, sizeof(seg), "%s[%s]#%zu", node->key, node->name, occ);
        else snprintf(seg, sizeof(seg), "%s[%s]", node->key, node->name);
    } else {
        if (occ > 0) snprintf(seg, sizeof(seg), "%s#%zu", node->key, occ);
        else snprintf(seg, sizeof(seg), "%s", node->key ? node->key : "");
    }
    if (prefix && prefix[0]) snprintf(out_path, cap, "%s.%s", prefix, seg);
    else strncpy_s(out_path, cap, seg, _TRUNCATE);
}

/* Re-indent an inserted subtree from `theirs` to match `ours_parent`'s indentation & EOL. */
static void reindent_inserted_subtree(const df_cst_doc_t *ours_doc, df_cst_node_t *node,
                                      const char *indent, int is_json)
{
    const char *step = is_json ? "  " : "\t";
    char kid_indent[160];
    df_strbuf_t sb;
    size_t i;

    df_sb_init(&sb);
    df_sb_append(&sb, ours_doc->eol);
    df_sb_append(&sb, indent);
    free(node->lead_trivia);
    node->lead_trivia = df_sb_detach(&sb, NULL);

    if (node->is_block) {
        snprintf(kid_indent, sizeof(kid_indent), "%s%s", indent, step);
        for (i = 0; i < node->child_count; i++) {
            reindent_inserted_subtree(ours_doc, node->children[i], kid_indent, is_json);
        }
        if (is_json) fix_json_object_commas(node);
        df_sb_init(&sb);
        if (node->child_count > 0) {
            df_sb_append(&sb, ours_doc->eol);
            df_sb_append(&sb, indent);
        }
        free(node->inner_tail_trivia);
        node->inner_tail_trivia = df_sb_detach(&sb, NULL);
    }
}

static int insert_theirs_child_into_ours(const df_cst_doc_t *ours_doc,
                                         df_cst_node_t *ours_block,
                                         const df_cst_node_t *theirs_child)
{
    char child_indent[128], parent_indent[128];
    int was_empty = (ours_block->child_count == 0);
    int is_json = (ours_doc->format == DF_CST_FMT_JSON);
    df_cst_node_t *copy = cst_node_clone(theirs_child);
    if (!copy) return 0;

    infer_child_indent(ours_doc, ours_block,
                       child_indent, sizeof(child_indent),
                       parent_indent, sizeof(parent_indent));
    reindent_inserted_subtree(ours_doc, copy, child_indent, is_json);

    if (ours_block == ours_doc->root && (!ours_block->open_tok || !ours_block->open_tok[0]) && was_empty) {
        /* Avoid leading blank line on braceless root when previously empty. */
        free(copy->lead_trivia);
        copy->lead_trivia = df_core_strdup(child_indent);
    }

    if (was_empty && ours_block->open_tok && ours_block->open_tok[0] &&
        (!ours_block->inner_tail_trivia || !strchr(ours_block->inner_tail_trivia, '\n'))) {
        df_strbuf_t sb;
        df_sb_init(&sb);
        df_sb_append(&sb, ours_doc->eol);
        df_sb_append(&sb, parent_indent);
        free(ours_block->inner_tail_trivia);
        ours_block->inner_tail_trivia = df_sb_detach(&sb, NULL);
    }

    if (!cst_node_add_child(ours_block, copy)) {
        cst_node_free(copy);
        return 0;
    }
    if (is_json) {
        fix_json_object_commas(ours_block);
    }
    return 1;
}

static int replace_ours_payload_with_theirs(const df_cst_doc_t *ours_doc,
                                            df_cst_node_t *ours_node,
                                            const df_cst_node_t *theirs_node)
{
    if (!ours_node->is_block && !theirs_node->is_block) {
        char *nv = theirs_node->val_raw ? df_core_strdup(theirs_node->val_raw) : NULL;
        if (theirs_node->val_raw && !nv) return 0;
        free(ours_node->val_raw);
        ours_node->val_raw = nv;
        ours_node->has_value = theirs_node->has_value;
        return 1;
    }

    /* Structural kind changed (scalar <-> block): adopt theirs payload while keeping ours trivia. */
    {
        size_t i;
        char indent[128];
        extract_line_indent(ours_node->lead_trivia, indent, sizeof(indent));
        for (i = 0; i < ours_node->child_count; i++) cst_node_free(ours_node->children[i]);
        free(ours_node->children);
        ours_node->children = NULL;
        ours_node->child_count = 0;
        ours_node->child_cap = 0;
        free(ours_node->val_raw);
        ours_node->val_raw = NULL;
        free(ours_node->open_tok);
        ours_node->open_tok = NULL;
        free(ours_node->inner_tail_trivia);
        ours_node->inner_tail_trivia = NULL;
        free(ours_node->close_tok);
        ours_node->close_tok = NULL;

        ours_node->is_block = theirs_node->is_block;
        ours_node->has_value = theirs_node->has_value;
        if (theirs_node->is_block) {
            char *saved_lead = ours_node->lead_trivia;
            ours_node->lead_trivia = NULL;
            ours_node->open_tok = df_core_strdup("{");
            ours_node->close_tok = df_core_strdup("}");
            for (i = 0; i < theirs_node->child_count; i++) {
                df_cst_node_t *kc = cst_node_clone(theirs_node->children[i]);
                if (!kc || !cst_node_add_child(ours_node, kc)) {
                    cst_node_free(kc);
                    ours_node->lead_trivia = saved_lead;
                    return 0;
                }
            }
            reindent_inserted_subtree(ours_doc, ours_node, indent, ours_doc->format == DF_CST_FMT_JSON);
            free(ours_node->lead_trivia);
            ours_node->lead_trivia = saved_lead;
        } else {
            ours_node->val_raw = df_core_strdup(theirs_node->val_raw);
        }
    }
    return 1;
}

static int merge_block_3way(const df_cst_doc_t *ours_doc,
                            const df_cst_node_t *base_block,
                            const df_cst_node_t *theirs_block,
                            df_cst_node_t *ours_block,
                            const char *path_prefix,
                            int *io_conflicts,
                            df_diag_list_t *diags)
{
    df_cst_format_t fmt = ours_doc->format;
    size_t i;
    int mutated_membership = 0;
    size_t *ours_occ = NULL;
    unsigned char *theirs_seen = NULL;
    size_t theirs_n = (theirs_block && theirs_block->is_block) ? theirs_block->child_count : 0;
    int ok = 0;

    if (ours_block->child_count > 0) {
        ours_occ = (size_t *)calloc(ours_block->child_count, sizeof(size_t));
        if (!ours_occ) return 0;
        for (i = 0; i < ours_block->child_count; i++) {
            ours_occ[i] = child_occurrence_of(fmt, ours_block, i);
        }
    }
    if (theirs_n > 0) {
        theirs_seen = (unsigned char *)calloc(theirs_n, 1);
        if (!theirs_seen) {
            free(ours_occ);
            return 0;
        }
    }

    /* Pass 1: Walk existing children of `ours_block` in author order. */
    i = 0;
    while (i < ours_block->child_count) {
        df_cst_node_t *O = ours_block->children[i];
        size_t occ = ours_occ[i];
        size_t t_idx = 0;
        const df_cst_node_t *B = find_matching_occ(fmt, base_block, O, occ, NULL);
        const df_cst_node_t *T = find_matching_occ(fmt, theirs_block, O, occ, &t_idx);
        char full_path[640];
        format_merge_path(path_prefix, O, occ, full_path, sizeof(full_path));

        if (T != NULL) {
            if (theirs_seen && t_idx < theirs_n) theirs_seen[t_idx] = 1;
            if (O->is_block && T->is_block) {
                if (!merge_block_3way(ours_doc, (B && B->is_block) ? B : NULL, T, O,
                                      full_path, io_conflicts, diags)) {
                    goto done;
                }
            } else if (!cst_node_equal(fmt, O, T)) {
                int o_unchanged = (B != NULL && cst_node_equal(fmt, O, B));
                int t_unchanged = (B != NULL && cst_node_equal(fmt, T, B));
                if (o_unchanged && !t_unchanged) {
                    /* Changed only in theirs (new cook) -> adopt theirs, preserve ours comments. */
                    if (!replace_ours_payload_with_theirs(ours_doc, O, T)) goto done;
                } else if (!o_unchanged && t_unchanged) {
                    /* Changed only in ours (author/agent edit) -> preserve ours untouched! */
                } else {
                    /* Both ours and theirs modified the same key to different values: keep ours! */
                    char msg[1024];
                    const char *ov = (!O->is_block && O->val_raw) ? O->val_raw : "{...}";
                    const char *tv = (!T->is_block && T->val_raw) ? T->val_raw : "{...}";
                    if (io_conflicts) (*io_conflicts)++;
                    snprintf(msg, sizeof(msg),
                             "3-way CST merge conflict at '%s': kept ours (%s) over theirs (%s).",
                             full_path, ov, tv);
                    df_diag_add(diags, 0, DF_SEV_WARNING, "DF_CST_MERGE_CONFLICT",
                                full_path, 0, msg);
                }
            }
            i++;
        } else {
            /* Absent in theirs: either added only in ours (keep) or deleted in theirs. */
            if (B == NULL) {
                /* Added only in ours -> preserve ours! */
                i++;
            } else if (cst_node_equal(fmt, O, B)) {
                /* Unchanged in ours, deleted in theirs -> delete from ours. */
                size_t rem_after = ours_block->child_count - i - 1;
                cst_node_remove_child_at(ours_block, i);
                if (rem_after > 0) {
                    memmove(ours_occ + i, ours_occ + i + 1, rem_after * sizeof(size_t));
                }
                mutated_membership = 1;
            } else {
                /* Modified in ours, deleted in theirs -> keep ours & report conflict! */
                char msg[1024];
                const char *ov = (!O->is_block && O->val_raw) ? O->val_raw : "{...}";
                if (io_conflicts) (*io_conflicts)++;
                snprintf(msg, sizeof(msg),
                         "3-way CST merge conflict at '%s': kept modified ours (%s) while theirs deleted key.",
                         full_path, ov);
                df_diag_add(diags, 0, DF_SEV_WARNING, "DF_CST_MERGE_CONFLICT",
                            full_path, 0, msg);
                i++;
            }
        }
    }

    /* Pass 2: Walk `theirs_block` to discover keys added in `theirs` (or deleted in `ours`). */
    if (theirs_block && theirs_block->is_block) {
        for (i = 0; i < theirs_block->child_count; i++) {
            const df_cst_node_t *T;
            size_t occ;
            const df_cst_node_t *B;
            char full_path[640];

            if (theirs_seen && theirs_seen[i]) continue;
            T = theirs_block->children[i];
            occ = child_occurrence_of(fmt, theirs_block, i);
            B = find_matching_occ(fmt, base_block, T, occ, NULL);
            format_merge_path(path_prefix, T, occ, full_path, sizeof(full_path));

            if (B == NULL) {
                /* Added only in theirs -> insert cleanly into ours_block! */
                if (!insert_theirs_child_into_ours(ours_doc, ours_block, T)) goto done;
                mutated_membership = 1;
            } else if (cst_node_equal(fmt, T, B)) {
                /* Deleted in ours, unchanged in theirs -> keep deleted! */
            } else {
                /* Deleted in ours, modified in theirs -> keep ours deletion & emit conflict! */
                char msg[1024];
                const char *tv = (!T->is_block && T->val_raw) ? T->val_raw : "{...}";
                if (io_conflicts) (*io_conflicts)++;
                snprintf(msg, sizeof(msg),
                         "3-way CST merge conflict at '%s': ours deleted key while theirs modified value to (%s).",
                         full_path, tv);
                df_diag_add(diags, 0, DF_SEV_WARNING, "DF_CST_MERGE_CONFLICT",
                            full_path, 0, msg);
            }
        }
    }

    if (mutated_membership && fmt == DF_CST_FMT_JSON) {
        fix_json_object_commas(ours_block);
    }
    ok = 1;

done:
    free(theirs_seen);
    free(ours_occ);
    return ok;
}

int df_cst_merge_3way(const char *base_text, const char *theirs_text, const char *ours_text,
                      char **out_merged, int *out_conflict_count, df_diag_list_t *diags)
{
    df_cst_doc_t *ours_doc = NULL;
    df_cst_doc_t *theirs_doc = NULL;
    df_cst_doc_t *base_doc = NULL;
    int conflicts = 0;
    int ok = 0;

    if (out_conflict_count) *out_conflict_count = 0;
    if (!out_merged) return 0;
    *out_merged = NULL;

    if (!ours_text || !ours_text[0]) {
        *out_merged = df_core_strdup(theirs_text ? theirs_text : "");
        return *out_merged != NULL;
    }
    if (!theirs_text || !theirs_text[0]) {
        *out_merged = df_core_strdup(ours_text);
        return *out_merged != NULL;
    }
    if (base_text && strcmp(ours_text, base_text) == 0) {
        *out_merged = df_core_strdup(theirs_text);
        return *out_merged != NULL;
    }
    if (base_text && strcmp(theirs_text, base_text) == 0) {
        *out_merged = df_core_strdup(ours_text);
        return *out_merged != NULL;
    }

    if (!df_cst_parse(ours_text, &ours_doc, diags)) goto done;
    if (!df_cst_parse_as(theirs_text, ours_doc->format, &theirs_doc, diags)) goto done;
    if (base_text && base_text[0]) {
        df_diag_list_t base_diags;
        df_diag_list_init(&base_diags);
        if (!df_cst_parse_as(base_text, ours_doc->format, &base_doc, &base_diags)) {
            base_doc = NULL;
        }
        df_diag_list_free(&base_diags);
    }

    if (!ours_doc->root || !theirs_doc->root ||
        !ours_doc->root->is_block || !theirs_doc->root->is_block) {
        /* Top-level scalar/array JSON fallback */
        const df_cst_node_t *br = base_doc ? base_doc->root : NULL;
        if (!cst_node_equal(ours_doc->format, ours_doc->root, theirs_doc->root)) {
            int o_unch = (br != NULL && cst_node_equal(ours_doc->format, ours_doc->root, br));
            int t_unch = (br != NULL && cst_node_equal(ours_doc->format, theirs_doc->root, br));
            if (o_unch && !t_unch) {
                if (!replace_ours_payload_with_theirs(ours_doc, ours_doc->root, theirs_doc->root)) goto done;
            } else if (!o_unch && !t_unch) {
                conflicts++;
                df_diag_add(diags, 0, DF_SEV_WARNING, "DF_CST_MERGE_CONFLICT", "<root>", 0,
                            "3-way CST merge conflict at root document value: kept ours.");
            }
        }
    } else {
        const df_cst_node_t *base_root = (base_doc && base_doc->root && base_doc->root->is_block)
                                       ? base_doc->root : NULL;
        if (!merge_block_3way(ours_doc, base_root, theirs_doc->root, ours_doc->root,
                              "", &conflicts, diags)) {
            goto done;
        }
    }

    *out_merged = df_cst_serialize(ours_doc, NULL);
    if (out_conflict_count) *out_conflict_count = conflicts;
    ok = (*out_merged != NULL);

done:
    df_cst_free(base_doc);
    df_cst_free(theirs_doc);
    df_cst_free(ours_doc);
    return ok;
}
