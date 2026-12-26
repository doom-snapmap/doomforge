/* cli_json.c -- Dynamic JSON builder, recursive JSON DOM parser/serializer,
 * filesystem utilities, and fallback undo journal helper.
 */
#define WIN32_LEAN_AND_MEAN
#include <windows.h>
#include <ctype.h>
#include <math.h>
#include <stdarg.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#include "cli_internal.h"

/* ---------------- String & memory helpers ---------------- */

char *df_cli_strndup(const char *s, size_t n)
{
    char *p;
    if (!s) return NULL;
    p = (char *)malloc(n + 1);
    if (!p) return NULL;
    if (n > 0) memcpy(p, s, n);
    p[n] = '\0';
    return p;
}

char *df_cli_strdup(const char *s)
{
    return s ? df_cli_strndup(s, strlen(s)) : NULL;
}

/* ---------------- Dynamic JSON output buffer ---------------- */

void df_jbuf_init(df_jbuf_t *b)
{
    if (!b) return;
    memset(b, 0, sizeof(*b));
}

void df_jbuf_free(df_jbuf_t *b)
{
    if (!b) return;
    free(b->p);
    memset(b, 0, sizeof(*b));
}

static int df_jbuf_reserve(df_jbuf_t *b, size_t extra)
{
    size_t need;
    size_t next;
    char *grown;
    if (!b || b->oom) return 0;
    need = b->len + extra + 1;
    if (need <= b->cap) return 1;
    next = b->cap ? b->cap * 2 : 256;
    while (next < need) next *= 2;
    grown = (char *)realloc(b->p, next);
    if (!grown) {
        b->oom = 1;
        return 0;
    }
    b->p = grown;
    b->cap = next;
    return 1;
}

void df_jbuf_raw_n(df_jbuf_t *b, const char *s, size_t n)
{
    if (!b || !s || b->oom) return;
    if (!df_jbuf_reserve(b, n)) return;
    if (n > 0) memcpy(b->p + b->len, s, n);
    b->len += n;
    b->p[b->len] = '\0';
}

void df_jbuf_raw(df_jbuf_t *b, const char *s)
{
    if (!s) return;
    df_jbuf_raw_n(b, s, strlen(s));
}

void df_jbuf_printf(df_jbuf_t *b, const char *fmt, ...)
{
    va_list ap, ap2;
    int n;
    if (!b || !fmt || b->oom) return;
    va_start(ap, fmt);
    va_copy(ap2, ap);
    n = vsnprintf(NULL, 0, fmt, ap);
    va_end(ap);
    if (n < 0) {
        va_end(ap2);
        b->oom = 1;
        return;
    }
    if (df_jbuf_reserve(b, (size_t)n)) {
        vsnprintf(b->p + b->len, (size_t)n + 1, fmt, ap2);
        b->len += (size_t)n;
    }
    va_end(ap2);
}

void df_jbuf_str_n(df_jbuf_t *b, const char *s, size_t n)
{
    static const char hex[] = "0123456789abcdef";
    size_t i;
    df_jbuf_raw_n(b, "\"", 1);
    if (s) {
        for (i = 0; i < n; i++) {
            unsigned char c = (unsigned char)s[i];
            if (c == '"') df_jbuf_raw_n(b, "\\\"", 2);
            else if (c == '\\') df_jbuf_raw_n(b, "\\\\", 2);
            else if (c == '\b') df_jbuf_raw_n(b, "\\b", 2);
            else if (c == '\f') df_jbuf_raw_n(b, "\\f", 2);
            else if (c == '\n') df_jbuf_raw_n(b, "\\n", 2);
            else if (c == '\r') df_jbuf_raw_n(b, "\\r", 2);
            else if (c == '\t') df_jbuf_raw_n(b, "\\t", 2);
            else if (c < 0x20) {
                char esc[6];
                esc[0] = '\\';
                esc[1] = 'u';
                esc[2] = '0';
                esc[3] = '0';
                esc[4] = hex[(c >> 4) & 0xF];
                esc[5] = hex[c & 0xF];
                df_jbuf_raw_n(b, esc, 6);
            } else {
                char ch = (char)c;
                df_jbuf_raw_n(b, &ch, 1);
            }
        }
    }
    df_jbuf_raw_n(b, "\"", 1);
}

void df_jbuf_str(df_jbuf_t *b, const char *s)
{
    df_jbuf_str_n(b, s ? s : "", s ? strlen(s) : 0);
}

void df_jbuf_bool(df_jbuf_t *b, int v)
{
    df_jbuf_raw(b, v ? "true" : "false");
}

void df_jbuf_i64(df_jbuf_t *b, int64_t v)
{
    df_jbuf_printf(b, "%lld", (long long)v);
}

void df_jbuf_u64(df_jbuf_t *b, uint64_t v)
{
    df_jbuf_printf(b, "%llu", (unsigned long long)v);
}

void df_jbuf_f64(df_jbuf_t *b, double v)
{
    if (!isfinite(v)) {
        df_jbuf_raw(b, "0.0");
        return;
    }
    df_jbuf_printf(b, "%.4f", v);
}

void df_jbuf_append_diags(df_jbuf_t *b, const df_diag_list_t *list)
{
    size_t i;
    df_jbuf_raw(b, "[");
    if (list) {
        for (i = 0; i < list->count; i++) {
            const df_diag_t *d = &list->items[i];
            const char *sev = d->severity == DF_SEV_ERROR ? "error"
                            : d->severity == DF_SEV_WARNING ? "warning" : "info";
            if (i > 0) df_jbuf_raw(b, ",");
            df_jbuf_printf(b, "{\"layer\":%d,\"severity\":\"%s\",\"code\":", d->layer, sev);
            df_jbuf_str(b, d->code ? d->code : "");
            df_jbuf_raw(b, ",\"file\":");
            df_jbuf_str(b, d->file ? d->file : "");
            df_jbuf_printf(b, ",\"line\":%d,\"message\":", d->line);
            df_jbuf_str(b, d->message ? d->message : "");
            if (d->has_fix) {
                df_jbuf_raw(b, ",\"suggested_fix\":{\"kind\":");
                df_jbuf_str(b, d->fix.kind ? d->fix.kind : "");
                df_jbuf_raw(b, ",\"target_path\":");
                df_jbuf_str(b, d->fix.target_path ? d->fix.target_path : "");
                df_jbuf_raw(b, ",\"selector\":");
                df_jbuf_str(b, d->fix.selector ? d->fix.selector : "");
                df_jbuf_raw(b, ",\"replacement\":");
                df_jbuf_str(b, d->fix.replacement ? d->fix.replacement : "");
                df_jbuf_raw(b, ",\"summary\":");
                df_jbuf_str(b, d->fix.summary ? d->fix.summary : "");
                df_jbuf_raw(b, "}");
            }
            df_jbuf_raw(b, "}");
        }
    }
    df_jbuf_raw(b, "]");
}

void df_jbuf_append_diag_fields(df_jbuf_t *b, const df_diag_list_t *list)
{
    df_jbuf_printf(b, ",\"errors\":%zu,\"warnings\":%zu,\"diagnostics\":",
                   list ? list->error_count : (size_t)0,
                   list ? list->warning_count : (size_t)0);
    df_jbuf_append_diags(b, list);
}

void df_jbuf_append_build_obj(df_jbuf_t *b, const df_build_summary_t *sum)
{
    df_jbuf_raw(b, "{\"id\":");
    df_jbuf_str(b, sum ? sum->id : "");
    df_jbuf_raw(b, ",\"hash\":");
    df_jbuf_str(b, sum ? sum->hash : "");
    df_jbuf_printf(b, ",\"file_count\":%zu,\"total_bytes\":%llu,\"placeable\":%s}",
                   sum ? sum->file_count : (size_t)0,
                   sum ? (unsigned long long)sum->total_size : 0ULL,
                   (sum && sum->placeable) ? "true" : "false");
}

/* ---------------- Recursive JSON DOM parser & serializer ---------------- */

df_jval_t *df_json_new(df_jtype_t type)
{
    df_jval_t *v = (df_jval_t *)calloc(1, sizeof(df_jval_t));
    if (v) v->type = type;
    return v;
}

df_jval_t *df_json_new_str(const char *s)
{
    df_jval_t *v = df_json_new(DF_JSON_STRING);
    if (!v) return NULL;
    v->slen = s ? strlen(s) : 0;
    v->sval = df_cli_strndup(s ? s : "", v->slen);
    if (!v->sval) {
        free(v);
        return NULL;
    }
    return v;
}

df_jval_t *df_json_new_bool(int b)
{
    df_jval_t *v = df_json_new(DF_JSON_BOOL);
    if (v) v->bval = b ? 1 : 0;
    return v;
}

df_jval_t *df_json_new_num(double n, int is_int, int64_t iv)
{
    df_jval_t *v = df_json_new(DF_JSON_NUMBER);
    if (v) {
        v->nval = n;
        v->is_int = is_int;
        v->ival = iv;
    }
    return v;
}

void df_json_free(df_jval_t *v)
{
    size_t i;
    if (!v) return;
    free(v->sval);
    if (v->type == DF_JSON_ARRAY && v->items) {
        for (i = 0; i < v->count; i++) df_json_free(v->items[i]);
        free(v->items);
    } else if (v->type == DF_JSON_OBJECT && v->pairs) {
        for (i = 0; i < v->count; i++) {
            free(v->pairs[i].key);
            df_json_free(v->pairs[i].val);
        }
        free(v->pairs);
    }
    free(v);
}

int df_json_arr_push(df_jval_t *arr, df_jval_t *item)
{
    if (!arr || arr->type != DF_JSON_ARRAY || !item) return 0;
    if (arr->count == arr->cap) {
        size_t nc = arr->cap ? arr->cap * 2 : 8;
        df_jval_t **grown = (df_jval_t **)realloc(arr->items, nc * sizeof(df_jval_t *));
        if (!grown) return 0;
        arr->items = grown;
        arr->cap = nc;
    }
    arr->items[arr->count++] = item;
    return 1;
}

int df_json_obj_set(df_jval_t *obj, const char *key, df_jval_t *val)
{
    size_t i;
    char *kcopy;
    if (!obj || obj->type != DF_JSON_OBJECT || !key || !val) return 0;
    for (i = 0; i < obj->count; i++) {
        if (strcmp(obj->pairs[i].key, key) == 0) {
            df_json_free(obj->pairs[i].val);
            obj->pairs[i].val = val;
            return 1;
        }
    }
    if (obj->count == obj->cap) {
        size_t nc = obj->cap ? obj->cap * 2 : 8;
        df_jkv_t *grown = (df_jkv_t *)realloc(obj->pairs, nc * sizeof(df_jkv_t));
        if (!grown) return 0;
        obj->pairs = grown;
        obj->cap = nc;
    }
    kcopy = df_cli_strdup(key);
    if (!kcopy) return 0;
    obj->pairs[obj->count].key = kcopy;
    obj->pairs[obj->count].val = val;
    obj->count++;
    return 1;
}

typedef struct jparse_s {
    const char *src;
    size_t len;
    size_t pos;
    int depth;
    char *err;
    size_t err_cap;
} jparse_t;

static void jp_error(jparse_t *p, const char *msg)
{
    if (p->err && p->err_cap > 0 && p->err[0] == '\0') {
        snprintf(p->err, p->err_cap, "%s at byte %zu", msg, p->pos);
    }
}

static void jp_skip_ws(jparse_t *p)
{
    while (p->pos < p->len) {
        unsigned char c = (unsigned char)p->src[p->pos];
        if (c == ' ' || c == '\t' || c == '\r' || c == '\n') p->pos++;
        else break;
    }
}

static int jp_hex_digit(char c)
{
    if (c >= '0' && c <= '9') return c - '0';
    if (c >= 'a' && c <= 'f') return 10 + (c - 'a');
    if (c >= 'A' && c <= 'F') return 10 + (c - 'A');
    return -1;
}

static char *jp_parse_raw_string(jparse_t *p, size_t *out_len)
{
    df_jbuf_t sb;
    if (p->pos >= p->len || p->src[p->pos] != '"') {
        jp_error(p, "expected '\"'");
        return NULL;
    }
    p->pos++;
    df_jbuf_init(&sb);
    while (p->pos < p->len) {
        unsigned char c = (unsigned char)p->src[p->pos++];
        if (c == '"') {
            if (!sb.p) {
                sb.p = df_cli_strdup("");
                sb.len = 0;
            }
            if (out_len) *out_len = sb.len;
            return sb.p;
        }
        if (c < 0x20) {
            df_jbuf_free(&sb);
            jp_error(p, "unescaped control character in JSON string");
            return NULL;
        }
        if (c == '\\') {
            unsigned char e;
            if (p->pos >= p->len) {
                df_jbuf_free(&sb);
                jp_error(p, "unterminated escape in JSON string");
                return NULL;
            }
            e = (unsigned char)p->src[p->pos++];
            if (e == '"' || e == '\\' || e == '/') {
                char ch = (char)e;
                df_jbuf_raw_n(&sb, &ch, 1);
            } else if (e == 'b') df_jbuf_raw_n(&sb, "\b", 1);
            else if (e == 'f') df_jbuf_raw_n(&sb, "\f", 1);
            else if (e == 'n') df_jbuf_raw_n(&sb, "\n", 1);
            else if (e == 'r') df_jbuf_raw_n(&sb, "\r", 1);
            else if (e == 't') df_jbuf_raw_n(&sb, "\t", 1);
            else if (e == 'u') {
                int h0, h1, h2, h3;
                unsigned cp;
                char utf8[4];
                if (p->pos + 4 > p->len) {
                    df_jbuf_free(&sb);
                    jp_error(p, "truncated \\uXXXX escape");
                    return NULL;
                }
                h0 = jp_hex_digit(p->src[p->pos]);
                h1 = jp_hex_digit(p->src[p->pos + 1]);
                h2 = jp_hex_digit(p->src[p->pos + 2]);
                h3 = jp_hex_digit(p->src[p->pos + 3]);
                if (h0 < 0 || h1 < 0 || h2 < 0 || h3 < 0) {
                    df_jbuf_free(&sb);
                    jp_error(p, "invalid hex in \\uXXXX escape");
                    return NULL;
                }
                p->pos += 4;
                cp = (unsigned)((h0 << 12) | (h1 << 8) | (h2 << 4) | h3);
                if (cp < 0x80) {
                    utf8[0] = (char)cp;
                    df_jbuf_raw_n(&sb, utf8, 1);
                } else if (cp < 0x800) {
                    utf8[0] = (char)(0xC0 | (cp >> 6));
                    utf8[1] = (char)(0x80 | (cp & 0x3F));
                    df_jbuf_raw_n(&sb, utf8, 2);
                } else {
                    utf8[0] = (char)(0xE0 | (cp >> 12));
                    utf8[1] = (char)(0x80 | ((cp >> 6) & 0x3F));
                    utf8[2] = (char)(0x80 | (cp & 0x3F));
                    df_jbuf_raw_n(&sb, utf8, 3);
                }
            } else {
                df_jbuf_free(&sb);
                jp_error(p, "invalid escape sequence");
                return NULL;
            }
        } else {
            char ch = (char)c;
            df_jbuf_raw_n(&sb, &ch, 1);
        }
    }
    df_jbuf_free(&sb);
    jp_error(p, "unterminated JSON string");
    return NULL;
}

static df_jval_t *jp_parse_value(jparse_t *p);

static df_jval_t *jp_parse_number(jparse_t *p)
{
    size_t start = p->pos;
    int is_float = 0;
    char num_buf[128];
    size_t nlen;
    char *endp = NULL;
    double dv;
    int64_t iv = 0;

    if (p->pos < p->len && p->src[p->pos] == '-') p->pos++;
    if (p->pos >= p->len || !isdigit((unsigned char)p->src[p->pos])) {
        jp_error(p, "invalid number");
        return NULL;
    }
    if (p->src[p->pos] == '0') {
        p->pos++;
    } else {
        while (p->pos < p->len && isdigit((unsigned char)p->src[p->pos])) p->pos++;
    }
    if (p->pos < p->len && p->src[p->pos] == '.') {
        is_float = 1;
        p->pos++;
        if (p->pos >= p->len || !isdigit((unsigned char)p->src[p->pos])) {
            jp_error(p, "invalid fractional number");
            return NULL;
        }
        while (p->pos < p->len && isdigit((unsigned char)p->src[p->pos])) p->pos++;
    }
    if (p->pos < p->len && (p->src[p->pos] == 'e' || p->src[p->pos] == 'E')) {
        is_float = 1;
        p->pos++;
        if (p->pos < p->len && (p->src[p->pos] == '+' || p->src[p->pos] == '-')) p->pos++;
        if (p->pos >= p->len || !isdigit((unsigned char)p->src[p->pos])) {
            jp_error(p, "invalid exponent in number");
            return NULL;
        }
        while (p->pos < p->len && isdigit((unsigned char)p->src[p->pos])) p->pos++;
    }
    nlen = p->pos - start;
    if (nlen >= sizeof(num_buf)) {
        jp_error(p, "number literal too long");
        return NULL;
    }
    memcpy(num_buf, p->src + start, nlen);
    num_buf[nlen] = '\0';
    dv = strtod(num_buf, &endp);
    if (!is_float) {
        iv = _strtoi64(num_buf, NULL, 10);
    } else {
        iv = (int64_t)dv;
    }
    return df_json_new_num(dv, !is_float, iv);
}

static df_jval_t *jp_parse_array(jparse_t *p)
{
    df_jval_t *arr;
    p->pos++; /* '[' */
    jp_skip_ws(p);
    arr = df_json_new(DF_JSON_ARRAY);
    if (!arr) return NULL;
    if (p->pos < p->len && p->src[p->pos] == ']') {
        p->pos++;
        return arr;
    }
    for (;;) {
        df_jval_t *item;
        jp_skip_ws(p);
        item = jp_parse_value(p);
        if (!item) {
            df_json_free(arr);
            return NULL;
        }
        if (!df_json_arr_push(arr, item)) {
            df_json_free(item);
            df_json_free(arr);
            return NULL;
        }
        jp_skip_ws(p);
        if (p->pos < p->len && p->src[p->pos] == ',') {
            p->pos++;
            continue;
        }
        if (p->pos < p->len && p->src[p->pos] == ']') {
            p->pos++;
            return arr;
        }
        df_json_free(arr);
        jp_error(p, "expected ',' or ']' in array");
        return NULL;
    }
}

static df_jval_t *jp_parse_object(jparse_t *p)
{
    df_jval_t *obj;
    p->pos++; /* '{' */
    jp_skip_ws(p);
    obj = df_json_new(DF_JSON_OBJECT);
    if (!obj) return NULL;
    if (p->pos < p->len && p->src[p->pos] == '}') {
        p->pos++;
        return obj;
    }
    for (;;) {
        char *key;
        size_t klen = 0;
        df_jval_t *val;
        jp_skip_ws(p);
        key = jp_parse_raw_string(p, &klen);
        if (!key) {
            df_json_free(obj);
            return NULL;
        }
        jp_skip_ws(p);
        if (p->pos >= p->len || p->src[p->pos] != ':') {
            free(key);
            df_json_free(obj);
            jp_error(p, "expected ':' after object key");
            return NULL;
        }
        p->pos++;
        jp_skip_ws(p);
        val = jp_parse_value(p);
        if (!val) {
            free(key);
            df_json_free(obj);
            return NULL;
        }
        if (!df_json_obj_set(obj, key, val)) {
            free(key);
            df_json_free(val);
            df_json_free(obj);
            return NULL;
        }
        free(key);
        jp_skip_ws(p);
        if (p->pos < p->len && p->src[p->pos] == ',') {
            p->pos++;
            continue;
        }
        if (p->pos < p->len && p->src[p->pos] == '}') {
            p->pos++;
            return obj;
        }
        df_json_free(obj);
        jp_error(p, "expected ',' or '}' in object");
        return NULL;
    }
}

static df_jval_t *jp_parse_value(jparse_t *p)
{
    char c;
    if (p->depth > 128) {
        jp_error(p, "JSON nesting too deep");
        return NULL;
    }
    jp_skip_ws(p);
    if (p->pos >= p->len) {
        jp_error(p, "unexpected end of JSON");
        return NULL;
    }
    c = p->src[p->pos];
    if (c == '{') {
        df_jval_t *r;
        p->depth++;
        r = jp_parse_object(p);
        p->depth--;
        return r;
    }
    if (c == '[') {
        df_jval_t *r;
        p->depth++;
        r = jp_parse_array(p);
        p->depth--;
        return r;
    }
    if (c == '"') {
        size_t slen = 0;
        char *s = jp_parse_raw_string(p, &slen);
        df_jval_t *v;
        if (!s) return NULL;
        v = df_json_new(DF_JSON_STRING);
        if (!v) { free(s); return NULL; }
        v->sval = s;
        v->slen = slen;
        return v;
    }
    if (c == 't' && p->pos + 4 <= p->len && memcmp(p->src + p->pos, "true", 4) == 0) {
        p->pos += 4;
        return df_json_new_bool(1);
    }
    if (c == 'f' && p->pos + 5 <= p->len && memcmp(p->src + p->pos, "false", 5) == 0) {
        p->pos += 5;
        return df_json_new_bool(0);
    }
    if (c == 'n' && p->pos + 4 <= p->len && memcmp(p->src + p->pos, "null", 4) == 0) {
        p->pos += 4;
        return df_json_new(DF_JSON_NULL);
    }
    if (c == '-' || isdigit((unsigned char)c)) {
        return jp_parse_number(p);
    }
    jp_error(p, "unexpected token in JSON");
    return NULL;
}

df_jval_t *df_json_parse(const char *text, size_t len, char *err_buf, size_t err_cap)
{
    jparse_t p;
    df_jval_t *root;
    if (err_buf && err_cap > 0) err_buf[0] = '\0';
    if (!text) {
        if (err_buf && err_cap > 0) snprintf(err_buf, err_cap, "null JSON input");
        return NULL;
    }
    /* Skip optional UTF-8 BOM */
    if (len >= 3 && (unsigned char)text[0] == 0xEF &&
        (unsigned char)text[1] == 0xBB && (unsigned char)text[2] == 0xBF) {
        text += 3;
        len -= 3;
    }
    memset(&p, 0, sizeof(p));
    p.src = text;
    p.len = len;
    p.err = err_buf;
    p.err_cap = err_cap;
    root = jp_parse_value(&p);
    if (!root) return NULL;
    jp_skip_ws(&p);
    if (p.pos != p.len) {
        jp_error(&p, "trailing characters after JSON value");
        df_json_free(root);
        return NULL;
    }
    return root;
}

static void jindent(df_jbuf_t *out, int count)
{
    int i;
    for (i = 0; i < count; i++) df_jbuf_raw(out, "  ");
}

void df_json_serialize(const df_jval_t *v, df_jbuf_t *out, int pretty, int indent)
{
    size_t i;
    if (!v) {
        df_jbuf_raw(out, "null");
        return;
    }
    switch (v->type) {
    case DF_JSON_NULL:
        df_jbuf_raw(out, "null");
        break;
    case DF_JSON_BOOL:
        df_jbuf_bool(out, v->bval);
        break;
    case DF_JSON_NUMBER:
        if (v->is_int) df_jbuf_i64(out, v->ival);
        else df_jbuf_printf(out, "%g", v->nval);
        break;
    case DF_JSON_STRING:
        df_jbuf_str_n(out, v->sval ? v->sval : "", v->slen);
        break;
    case DF_JSON_ARRAY:
        if (v->count == 0) {
            df_jbuf_raw(out, "[]");
            break;
        }
        df_jbuf_raw(out, pretty ? "[\n" : "[");
        for (i = 0; i < v->count; i++) {
            if (i > 0) df_jbuf_raw(out, pretty ? ",\n" : ",");
            if (pretty) jindent(out, indent + 1);
            df_json_serialize(v->items[i], out, pretty, indent + 1);
        }
        if (pretty) {
            df_jbuf_raw(out, "\n");
            jindent(out, indent);
        }
        df_jbuf_raw(out, "]");
        break;
    case DF_JSON_OBJECT:
        if (v->count == 0) {
            df_jbuf_raw(out, "{}");
            break;
        }
        df_jbuf_raw(out, pretty ? "{\n" : "{");
        for (i = 0; i < v->count; i++) {
            if (i > 0) df_jbuf_raw(out, pretty ? ",\n" : ",");
            if (pretty) jindent(out, indent + 1);
            df_jbuf_str(out, v->pairs[i].key);
            df_jbuf_raw(out, pretty ? ": " : ":");
            df_json_serialize(v->pairs[i].val, out, pretty, indent + 1);
        }
        if (pretty) {
            df_jbuf_raw(out, "\n");
            jindent(out, indent);
        }
        df_jbuf_raw(out, "}");
        break;
    }
}

const df_jval_t *df_json_get(const df_jval_t *obj, const char *key)
{
    size_t i;
    if (!obj || obj->type != DF_JSON_OBJECT || !key) return NULL;
    for (i = 0; i < obj->count; i++) {
        if (strcmp(obj->pairs[i].key, key) == 0) return obj->pairs[i].val;
    }
    return NULL;
}

df_jval_t *df_json_get_mut(df_jval_t *obj, const char *key)
{
    size_t i;
    if (!obj || obj->type != DF_JSON_OBJECT || !key) return NULL;
    for (i = 0; i < obj->count; i++) {
        if (strcmp(obj->pairs[i].key, key) == 0) return obj->pairs[i].val;
    }
    return NULL;
}

const char *df_json_str(const df_jval_t *obj, const char *key, const char *def_val)
{
    const df_jval_t *v = df_json_get(obj, key);
    if (v && v->type == DF_JSON_STRING && v->sval) return v->sval;
    return def_val;
}

int df_json_bool(const df_jval_t *obj, const char *key, int def_val)
{
    const df_jval_t *v = df_json_get(obj, key);
    if (v && v->type == DF_JSON_BOOL) return v->bval;
    if (v && v->type == DF_JSON_NUMBER) return v->nval != 0.0;
    return def_val;
}

int64_t df_json_i64(const df_jval_t *obj, const char *key, int64_t def_val)
{
    const df_jval_t *v = df_json_get(obj, key);
    if (v && v->type == DF_JSON_NUMBER) return v->is_int ? v->ival : (int64_t)v->nval;
    return def_val;
}

double df_json_f64(const df_jval_t *obj, const char *key, double def_val)
{
    const df_jval_t *v = df_json_get(obj, key);
    if (v && v->type == DF_JSON_NUMBER) return v->nval;
    return def_val;
}

/* ---------------- Filesystem & path utilities ---------------- */

int df_cli_file_exists(const char *path)
{
    DWORD attr;
    if (!path || !path[0]) return 0;
    attr = GetFileAttributesA(path);
    return attr != INVALID_FILE_ATTRIBUTES && !(attr & FILE_ATTRIBUTE_DIRECTORY);
}

int df_cli_dir_exists(const char *path)
{
    DWORD attr;
    if (!path || !path[0]) return 0;
    attr = GetFileAttributesA(path);
    return attr != INVALID_FILE_ATTRIBUTES && (attr & FILE_ATTRIBUTE_DIRECTORY) != 0;
}

int df_cli_path_exists(const char *path)
{
    DWORD attr;
    if (!path || !path[0]) return 0;
    attr = GetFileAttributesA(path);
    return attr != INVALID_FILE_ATTRIBUTES;
}

void df_cli_normalize_slashes(char *s, char sep)
{
    if (!s) return;
    for (; *s; s++) {
        if (*s == '/' || *s == '\\') *s = sep;
    }
}

void df_cli_join_path(char *out, size_t cap, const char *a, const char *b)
{
    size_t alen;
    if (!out || cap == 0) return;
    out[0] = '\0';
    if (!a || !a[0]) {
        snprintf(out, cap, "%s", b ? b : "");
        return;
    }
    if (!b || !b[0]) {
        snprintf(out, cap, "%s", a);
        return;
    }
    alen = strlen(a);
    while (alen > 0 && (a[alen - 1] == '\\' || a[alen - 1] == '/')) alen--;
    while (*b == '\\' || *b == '/') b++;
    snprintf(out, cap, "%.*s\\%s", (int)alen, a, b);
}

int df_cli_ensure_dir_tree(const char *dir_path)
{
    char buf[1200];
    size_t n, i;
    if (!dir_path || !dir_path[0]) return 0;
    snprintf(buf, sizeof(buf), "%s", dir_path);
    df_cli_normalize_slashes(buf, '\\');
    n = strlen(buf);
    while (n > 1 && buf[n - 1] == '\\' && buf[n - 2] != ':') buf[--n] = '\0';
    for (i = 0; i < n; i++) {
        if (buf[i] == '\\') {
            if (i == 0) continue;
            if (i == 2 && buf[1] == ':') continue;
            buf[i] = '\0';
            if (!df_cli_dir_exists(buf)) {
                if (!CreateDirectoryA(buf, NULL) && GetLastError() != ERROR_ALREADY_EXISTS) {
                    return 0;
                }
            }
            buf[i] = '\\';
        }
    }
    if (!df_cli_dir_exists(buf)) {
        if (!CreateDirectoryA(buf, NULL) && GetLastError() != ERROR_ALREADY_EXISTS) {
            return 0;
        }
    }
    return 1;
}

int df_cli_ensure_parent_dir(const char *file_path)
{
    char buf[1200];
    char *last;
    if (!file_path || !file_path[0]) return 0;
    snprintf(buf, sizeof(buf), "%s", file_path);
    df_cli_normalize_slashes(buf, '\\');
    last = strrchr(buf, '\\');
    if (!last) return 1;
    if (last == buf + 2 && buf[1] == ':') return 1;
    *last = '\0';
    return df_cli_ensure_dir_tree(buf);
}

int df_cli_read_file(const char *path, unsigned char **out_bytes, size_t *out_len)
{
    FILE *f = NULL;
    long sz;
    unsigned char *buf;
    size_t got;
    if (out_bytes) *out_bytes = NULL;
    if (out_len) *out_len = 0;
    if (!path || !out_bytes || !out_len) return 0;
    if (fopen_s(&f, path, "rb") != 0 || !f) return 0;
    if (fseek(f, 0, SEEK_END) != 0) { fclose(f); return 0; }
    sz = ftell(f);
    if (sz < 0) { fclose(f); return 0; }
    if (fseek(f, 0, SEEK_SET) != 0) { fclose(f); return 0; }
    buf = (unsigned char *)malloc((size_t)sz + 1);
    if (!buf) { fclose(f); return 0; }
    got = sz > 0 ? fread(buf, 1, (size_t)sz, f) : 0;
    fclose(f);
    if (got != (size_t)sz) {
        free(buf);
        return 0;
    }
    buf[got] = '\0';
    *out_bytes = buf;
    *out_len = got;
    return 1;
}

int df_cli_write_bytes(const char *path, const unsigned char *bytes, size_t len)
{
    FILE *f = NULL;
    size_t wrote;
    if (!path || (!bytes && len > 0)) return 0;
    if (!df_cli_ensure_parent_dir(path)) return 0;
    if (fopen_s(&f, path, "wb") != 0 || !f) return 0;
    wrote = len > 0 ? fwrite(bytes, 1, len, f) : 0;
    fclose(f);
    return wrote == len;
}

int df_cli_write_file_if_missing(const char *path, const char *text)
{
    if (!path || !text) return 0;
    if (df_cli_file_exists(path)) return 1;
    return df_cli_write_bytes(path, (const unsigned char *)text, strlen(text));
}

void df_cli_stem_from_path(const char *path, char *out, size_t cap)
{
    const char *base = path ? path : "";
    const char *p;
    const char *dot;
    size_t n;
    if (!out || cap == 0) return;
    out[0] = '\0';
    for (p = base; *p; p++) {
        if (*p == '/' || *p == '\\') base = p + 1;
    }
    dot = strrchr(base, '.');
    n = dot && dot > base ? (size_t)(dot - base) : strlen(base);
    if (n >= cap) n = cap - 1;
    if (n > 0) memcpy(out, base, n);
    out[n] = '\0';
}

int df_cli_sanitize_asset_name(const char *raw, char *out, size_t cap)
{
    size_t i = 0;
    size_t w = 0;
    int last_underscore = 0;
    if (!out || cap == 0) return 0;
    out[0] = '\0';
    if (!raw || !raw[0]) {
        snprintf(out, cap, "asset");
        return 1;
    }
    for (i = 0; raw[i] && w + 1 < cap; i++) {
        unsigned char c = (unsigned char)raw[i];
        if (c == '\\') c = '/';
        if (c >= 'A' && c <= 'Z') c = (unsigned char)(c - 'A' + 'a');
        if ((c >= 'a' && c <= 'z') || (c >= '0' && c <= '9') || c == '-' || c == '_') {
            out[w++] = (char)c;
            last_underscore = 0;
        } else if (c == '/') {
            if (w > 0 && out[w - 1] != '/') {
                out[w++] = '/';
                last_underscore = 0;
            }
        } else {
            if (!last_underscore && w > 0 && out[w - 1] != '/') {
                out[w++] = '_';
                last_underscore = 1;
            }
        }
    }
    while (w > 0 && (out[w - 1] == '/' || out[w - 1] == '_')) w--;
    out[w] = '\0';
    if (w == 0) snprintf(out, cap, "asset");
    return 1;
}

/* ---------------- Fallback undo stack for Phase 0 core stub ----------------
 * Binary record layout in .studio\local\cli_undo_fallback.bin:
 *   [u32 path_len][path bytes][u8 existed][u32 prev_len][prev bytes][u32 record_total_bytes]
 * Appending the trailing u32 record_total_bytes lets revert pop the last record in O(1)!
 */

#define DF_CLI_UNDO_FALLBACK_REL ".studio\\local\\cli_undo_fallback.bin"

void df_cli_undo_fallback_record(const char *mod_dir, const char *rel_path)
{
    char journal_path[1200];
    char fallback_path[1200];
    char target_path[1200];
    unsigned char *prev_bytes = NULL;
    size_t prev_len = 0;
    unsigned char existed = 0;
    uint32_t plen;
    uint32_t dlen;
    uint32_t total;
    FILE *f = NULL;

    if (!mod_dir || !rel_path || !rel_path[0]) return;
    df_cli_join_path(journal_path, sizeof(journal_path), mod_dir, DF_STUDIO_UNDO_FILE);
    if (df_cli_file_exists(journal_path)) {
        /* Real core undo.journal is active; do not duplicate state. */
        return;
    }
    df_cli_join_path(target_path, sizeof(target_path), mod_dir, rel_path);
    if (df_cli_file_exists(target_path)) {
        if (df_cli_read_file(target_path, &prev_bytes, &prev_len)) {
            existed = 1;
        }
    }
    df_cli_join_path(fallback_path, sizeof(fallback_path), mod_dir, DF_CLI_UNDO_FALLBACK_REL);
    if (!df_cli_ensure_parent_dir(fallback_path)) {
        free(prev_bytes);
        return;
    }
    if (fopen_s(&f, fallback_path, "ab") != 0 || !f) {
        free(prev_bytes);
        return;
    }
    plen = (uint32_t)strlen(rel_path);
    dlen = (uint32_t)prev_len;
    total = 4u + plen + 1u + 4u + dlen + 4u;
    fwrite(&plen, 4, 1, f);
    fwrite(rel_path, 1, plen, f);
    fwrite(&existed, 1, 1, f);
    fwrite(&dlen, 4, 1, f);
    if (dlen > 0 && prev_bytes) fwrite(prev_bytes, 1, dlen, f);
    fwrite(&total, 4, 1, f);
    fclose(f);
    free(prev_bytes);
}

int df_cli_undo_fallback_revert(const char *mod_dir, char *out_reverted_path, size_t cap)
{
    char journal_path[1200];
    char fallback_path[1200];
    char target_path[1200];
    unsigned char *buf = NULL;
    size_t len = 0;
    uint32_t rec_total = 0;
    size_t rec_off;
    uint32_t plen = 0;
    uint32_t dlen = 0;
    unsigned char existed = 0;
    char rel_buf[1024];
    int ok = 0;

    if (out_reverted_path && cap > 0) out_reverted_path[0] = '\0';
    if (!mod_dir) return 0;
    df_cli_join_path(journal_path, sizeof(journal_path), mod_dir, DF_STUDIO_UNDO_FILE);
    if (df_cli_file_exists(journal_path)) return 0;

    df_cli_join_path(fallback_path, sizeof(fallback_path), mod_dir, DF_CLI_UNDO_FALLBACK_REL);
    if (!df_cli_read_file(fallback_path, &buf, &len) || len < 13) {
        free(buf);
        return 0;
    }
    memcpy(&rec_total, buf + len - 4, 4);
    if (rec_total < 13 || (size_t)rec_total > len) {
        free(buf);
        return 0;
    }
    rec_off = len - (size_t)rec_total;
    memcpy(&plen, buf + rec_off, 4);
    if (plen == 0 || plen >= sizeof(rel_buf) || rec_off + 4u + plen + 5u > len - 4u) {
        free(buf);
        return 0;
    }
    memcpy(rel_buf, buf + rec_off + 4, plen);
    rel_buf[plen] = '\0';
    existed = buf[rec_off + 4 + plen];
    memcpy(&dlen, buf + rec_off + 4 + plen + 1, 4);
    if (rec_off + 4u + plen + 1u + 4u + dlen + 4u != len) {
        free(buf);
        return 0;
    }

    df_cli_join_path(target_path, sizeof(target_path), mod_dir, rel_buf);
    if (existed) {
        ok = df_cli_write_bytes(target_path, buf + rec_off + 4 + plen + 5, dlen);
    } else {
        ok = DeleteFileA(target_path) || !df_cli_file_exists(target_path);
    }
    if (ok) {
        if (rec_off == 0) {
            DeleteFileA(fallback_path);
        } else {
            df_cli_write_bytes(fallback_path, buf, rec_off);
        }
        if (out_reverted_path && cap > 0) {
            snprintf(out_reverted_path, cap, "%s", rel_buf);
        }
    }
    free(buf);
    return ok;
}
