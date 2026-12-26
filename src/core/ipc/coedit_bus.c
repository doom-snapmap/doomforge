/* coedit_bus.c -- Deterministic named-pipe discovery (\\.\pipe\doomforge-<hash16>),
 * server lifecycle (start/poll/stop), structured JSON command router, and shared
 * Base64 / JSON / timing primitives for the Human + AI co-editing bus.
 */
#include "coedit_internal.h"
#include "sha256.h"

#include <ctype.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

/* -------------------------------------------------------------------------
 * Timing & Base64 helpers
 * ------------------------------------------------------------------------- */

uint64_t coedit_utc_ms(void)
{
    FILETIME ft;
    ULARGE_INTEGER uli;
    GetSystemTimeAsFileTime(&ft);
    uli.LowPart = ft.dwLowDateTime;
    uli.HighPart = ft.dwHighDateTime;
    if (uli.QuadPart < 116444736000000000ULL) return 0;
    return (uli.QuadPart - 116444736000000000ULL) / 10000ULL;
}

uint64_t coedit_qpc_now(void)
{
    LARGE_INTEGER li;
    if (!QueryPerformanceCounter(&li)) return GetTickCount64() * 1000ULL;
    return (uint64_t)li.QuadPart;
}

uint64_t coedit_qpc_freq(void)
{
    LARGE_INTEGER li;
    if (!QueryPerformanceFrequency(&li) || li.QuadPart <= 0) return 1000000ULL;
    return (uint64_t)li.QuadPart;
}

static const char g_coedit_b64[] =
    "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789+/";

char *coedit_b64_encode(const unsigned char *data, size_t len)
{
    size_t out_len = ((len + 2u) / 3u) * 4u;
    char *out = (char *)malloc(out_len + 1u);
    size_t i = 0, w = 0;
    if (!out) return NULL;
    while (i + 3u <= len) {
        unsigned v = ((unsigned)data[i] << 16) |
                     ((unsigned)data[i + 1] << 8) |
                     (unsigned)data[i + 2];
        out[w++] = g_coedit_b64[(v >> 18) & 63u];
        out[w++] = g_coedit_b64[(v >> 12) & 63u];
        out[w++] = g_coedit_b64[(v >> 6) & 63u];
        out[w++] = g_coedit_b64[v & 63u];
        i += 3u;
    }
    if (i < len) {
        unsigned v = (unsigned)data[i] << 16;
        if (i + 1u < len) v |= (unsigned)data[i + 1] << 8;
        out[w++] = g_coedit_b64[(v >> 18) & 63u];
        out[w++] = g_coedit_b64[(v >> 12) & 63u];
        out[w++] = (i + 1u < len) ? g_coedit_b64[(v >> 6) & 63u] : '=';
        out[w++] = '=';
    }
    out[w] = '\0';
    return out;
}

static int coedit_b64_digit(unsigned char c)
{
    if (c >= 'A' && c <= 'Z') return (int)(c - 'A');
    if (c >= 'a' && c <= 'z') return (int)(c - 'a' + 26);
    if (c >= '0' && c <= '9') return (int)(c - '0' + 52);
    if (c == '+') return 62;
    if (c == '/') return 63;
    return -1;
}

int coedit_b64_decode(const char *b64, size_t b64_len,
                      unsigned char **out_bytes, size_t *out_len)
{
    unsigned char *buf;
    size_t i = 0, w = 0, max_out;
    if (!out_bytes || !out_len) return 0;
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
    if (!b64 || (b64_len & 3u) != 0) return 0;
    max_out = (b64_len / 4u) * 3u;
    buf = (unsigned char *)malloc(max_out + 1u);
    if (!buf) return 0;

    while (i < b64_len) {
        int a = coedit_b64_digit((unsigned char)b64[i]);
        int b = coedit_b64_digit((unsigned char)b64[i + 1]);
        int pad2 = (b64[i + 2] == '=');
        int pad3 = (b64[i + 3] == '=');
        int c = pad2 ? 0 : coedit_b64_digit((unsigned char)b64[i + 2]);
        int d = pad3 ? 0 : coedit_b64_digit((unsigned char)b64[i + 3]);
        unsigned v;
        if (a < 0 || b < 0 || c < 0 || d < 0 ||
            (pad2 && !pad3) || (pad3 && i + 4u < b64_len)) {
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
 * Lightweight JSON DOM parser
 * ------------------------------------------------------------------------- */

static coedit_jval_t *jv_new(coedit_jtype_t t)
{
    coedit_jval_t *v = (coedit_jval_t *)calloc(1, sizeof(coedit_jval_t));
    if (v) v->type = t;
    return v;
}

void coedit_json_free(coedit_jval_t *v)
{
    size_t i;
    if (!v) return;
    free(v->sval);
    if (v->type == COEDIT_JARR) {
        for (i = 0; i < v->count; i++) coedit_json_free(v->items[i]);
        free(v->items);
    } else if (v->type == COEDIT_JOBJ) {
        for (i = 0; i < v->count; i++) {
            free(v->pairs[i].key);
            coedit_json_free(v->pairs[i].val);
        }
        free(v->pairs);
    }
    free(v);
}

static void jp_skip_ws(const char *s, size_t len, size_t *pos)
{
    while (*pos < len && (unsigned char)s[*pos] <= 0x20) (*pos)++;
}

static int jp_parse_str_raw(const char *s, size_t len, size_t *pos, char **out_str)
{
    df_strbuf_t sb;
    *out_str = NULL;
    jp_skip_ws(s, len, pos);
    if (*pos >= len || s[*pos] != '"') return 0;
    (*pos)++;
    df_sb_init(&sb);
    while (*pos < len) {
        unsigned char c = (unsigned char)s[(*pos)++];
        if (c == '"') {
            *out_str = df_sb_detach(&sb, NULL);
            return *out_str != NULL;
        }
        if (c < 0x20) {
            df_sb_free(&sb);
            return 0;
        }
        if (c == '\\') {
            unsigned char esc;
            if (*pos >= len) { df_sb_free(&sb); return 0; }
            esc = (unsigned char)s[(*pos)++];
            if (esc == '"' || esc == '\\' || esc == '/') df_sb_append_char(&sb, (char)esc);
            else if (esc == 'n') df_sb_append_char(&sb, '\n');
            else if (esc == 'r') df_sb_append_char(&sb, '\r');
            else if (esc == 't') df_sb_append_char(&sb, '\t');
            else if (esc == 'b') df_sb_append_char(&sb, '\b');
            else if (esc == 'f') df_sb_append_char(&sb, '\f');
            else if (esc == 'u' && *pos + 4 <= len) {
                unsigned code = 0;
                int k;
                for (k = 0; k < 4; k++) {
                    char hc = s[*pos + (size_t)k];
                    unsigned hv = (hc >= '0' && hc <= '9') ? (unsigned)(hc - '0')
                                : (hc >= 'a' && hc <= 'f') ? (unsigned)(hc - 'a' + 10)
                                : (hc >= 'A' && hc <= 'F') ? (unsigned)(hc - 'A' + 10) : 99u;
                    if (hv > 15u) { df_sb_free(&sb); return 0; }
                    code = (code << 4) | hv;
                }
                *pos += 4;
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

static coedit_jval_t *jp_parse_val(const char *s, size_t len, size_t *pos, int depth)
{
    coedit_jval_t *v;
    if (depth > 64) return NULL;
    jp_skip_ws(s, len, pos);
    if (*pos >= len) return NULL;

    if (s[*pos] == '"') {
        char *str = NULL;
        if (!jp_parse_str_raw(s, len, pos, &str)) return NULL;
        v = jv_new(COEDIT_JSTR);
        if (!v) { free(str); return NULL; }
        v->sval = str;
        return v;
    }
    if (s[*pos] == '{') {
        (*pos)++;
        v = jv_new(COEDIT_JOBJ);
        if (!v) return NULL;
        jp_skip_ws(s, len, pos);
        if (*pos < len && s[*pos] == '}') { (*pos)++; return v; }
        for (;;) {
            char *k = NULL;
            coedit_jval_t *child;
            if (!jp_parse_str_raw(s, len, pos, &k)) { coedit_json_free(v); return NULL; }
            jp_skip_ws(s, len, pos);
            if (*pos >= len || s[*pos] != ':') { free(k); coedit_json_free(v); return NULL; }
            (*pos)++;
            child = jp_parse_val(s, len, pos, depth + 1);
            if (!child) { free(k); coedit_json_free(v); return NULL; }
            if (v->count == v->cap) {
                size_t nc = v->cap ? v->cap * 2 : 8;
                coedit_jkv_t *np = (coedit_jkv_t *)realloc(v->pairs, nc * sizeof(coedit_jkv_t));
                if (!np) { free(k); coedit_json_free(child); coedit_json_free(v); return NULL; }
                v->pairs = np;
                v->cap = nc;
            }
            v->pairs[v->count].key = k;
            v->pairs[v->count].val = child;
            v->count++;
            jp_skip_ws(s, len, pos);
            if (*pos < len && s[*pos] == '}') { (*pos)++; return v; }
            if (*pos >= len || s[*pos] != ',') { coedit_json_free(v); return NULL; }
            (*pos)++;
        }
    }
    if (s[*pos] == '[') {
        (*pos)++;
        v = jv_new(COEDIT_JARR);
        if (!v) return NULL;
        jp_skip_ws(s, len, pos);
        if (*pos < len && s[*pos] == ']') { (*pos)++; return v; }
        for (;;) {
            coedit_jval_t *item = jp_parse_val(s, len, pos, depth + 1);
            if (!item) { coedit_json_free(v); return NULL; }
            if (v->count == v->cap) {
                size_t nc = v->cap ? v->cap * 2 : 8;
                coedit_jval_t **ni = (coedit_jval_t **)realloc(v->items, nc * sizeof(coedit_jval_t *));
                if (!ni) { coedit_json_free(item); coedit_json_free(v); return NULL; }
                v->items = ni;
                v->cap = nc;
            }
            v->items[v->count++] = item;
            jp_skip_ws(s, len, pos);
            if (*pos < len && s[*pos] == ']') { (*pos)++; return v; }
            if (*pos >= len || s[*pos] != ',') { coedit_json_free(v); return NULL; }
            (*pos)++;
        }
    }
    if (len - *pos >= 4 && memcmp(s + *pos, "true", 4) == 0) {
        *pos += 4;
        v = jv_new(COEDIT_JBOOL);
        if (v) v->bval = 1;
        return v;
    }
    if (len - *pos >= 5 && memcmp(s + *pos, "false", 5) == 0) {
        *pos += 5;
        v = jv_new(COEDIT_JBOOL);
        if (v) v->bval = 0;
        return v;
    }
    if (len - *pos >= 4 && memcmp(s + *pos, "null", 4) == 0) {
        *pos += 4;
        return jv_new(COEDIT_JNULL);
    }
    if (s[*pos] == '-' || (s[*pos] >= '0' && s[*pos] <= '9')) {
        size_t start = *pos;
        int is_float = 0;
        char *raw;
        if (s[*pos] == '-') (*pos)++;
        if (*pos >= len || s[*pos] < '0' || s[*pos] > '9') return NULL;
        while (*pos < len && s[*pos] >= '0' && s[*pos] <= '9') (*pos)++;
        if (*pos < len && s[*pos] == '.') {
            is_float = 1;
            (*pos)++;
            if (*pos >= len || s[*pos] < '0' || s[*pos] > '9') return NULL;
            while (*pos < len && s[*pos] >= '0' && s[*pos] <= '9') (*pos)++;
        }
        if (*pos < len && (s[*pos] == 'e' || s[*pos] == 'E')) {
            is_float = 1;
            (*pos)++;
            if (*pos < len && (s[*pos] == '+' || s[*pos] == '-')) (*pos)++;
            if (*pos >= len || s[*pos] < '0' || s[*pos] > '9') return NULL;
            while (*pos < len && s[*pos] >= '0' && s[*pos] <= '9') (*pos)++;
        }
        raw = df_core_strndup(s + start, *pos - start);
        if (!raw) return NULL;
        v = jv_new(COEDIT_JNUM);
        if (!v) { free(raw); return NULL; }
        v->sval = raw;
        v->is_int = !is_float;
        v->ival = _strtoi64(raw, NULL, 10);
        v->nval = strtod(raw, NULL);
        return v;
    }
    return NULL;
}

coedit_jval_t *coedit_json_parse(const char *src, size_t len)
{
    size_t pos = 0;
    coedit_jval_t *root;
    if (!src || len == 0) return NULL;
    if (len >= 3 &&
        (unsigned char)src[0] == 0xEF &&
        (unsigned char)src[1] == 0xBB &&
        (unsigned char)src[2] == 0xBF) {
        pos = 3;
    }
    root = jp_parse_val(src, len, &pos, 0);
    if (!root) return NULL;
    jp_skip_ws(src, len, &pos);
    if (pos != len) {
        coedit_json_free(root);
        return NULL;
    }
    return root;
}

const coedit_jval_t *coedit_json_get(const coedit_jval_t *obj, const char *key)
{
    size_t i;
    if (!obj || obj->type != COEDIT_JOBJ || !key) return NULL;
    for (i = 0; i < obj->count; i++) {
        if (strcmp(obj->pairs[i].key, key) == 0) return obj->pairs[i].val;
    }
    return NULL;
}

const char *coedit_json_str(const coedit_jval_t *obj, const char *key, const char *def_val)
{
    const coedit_jval_t *v = coedit_json_get(obj, key);
    if (v && v->type == COEDIT_JSTR && v->sval) return v->sval;
    return def_val;
}

int64_t coedit_json_i64(const coedit_jval_t *obj, const char *key, int64_t def_val)
{
    const coedit_jval_t *v = coedit_json_get(obj, key);
    if (!v) return def_val;
    if (v->type == COEDIT_JNUM) return v->ival;
    if (v->type == COEDIT_JBOOL) return v->bval ? 1 : 0;
    return def_val;
}

int coedit_json_bool(const coedit_jval_t *obj, const char *key, int def_val)
{
    const coedit_jval_t *v = coedit_json_get(obj, key);
    if (!v) return def_val;
    if (v->type == COEDIT_JBOOL) return v->bval ? 1 : 0;
    if (v->type == COEDIT_JNUM) return v->ival != 0;
    if (v->type == COEDIT_JSTR && v->sval) {
        if (_stricmp(v->sval, "true") == 0 || strcmp(v->sval, "1") == 0) return 1;
        if (_stricmp(v->sval, "false") == 0 || strcmp(v->sval, "0") == 0) return 0;
    }
    return def_val;
}

/* -------------------------------------------------------------------------
 * Canonical pipe discovery: \\.\pipe\doomforge-<16-lowercase-hex>
 * ------------------------------------------------------------------------- */

static int canonicalize_mod_dir(const char *mod_dir, char *out_canon, size_t cap)
{
    char pre[2048];
    char full[2048];
    size_t i = 0, w = 0, n;
    DWORD fn;

    if (!mod_dir || !out_canon || cap == 0) return 0;
    out_canon[0] = '\0';

    while (mod_dir[i] == ' ' || mod_dir[i] == '\t') i++;
    if (!mod_dir[i]) return 0;

    while (mod_dir[i] && w + 1 < sizeof(pre)) {
        char c = mod_dir[i++];
        pre[w++] = (c == '/') ? '\\' : c;
    }
    while (w > 0 && (pre[w - 1] == ' ' || pre[w - 1] == '\t')) w--;
    if (w == 0) return 0;
    pre[w] = '\0';

    fn = GetFullPathNameA(pre, (DWORD)sizeof(full), full, NULL);
    if (fn == 0 || fn >= sizeof(full)) return 0;

    n = (size_t)fn;
    w = 0;
    for (i = 0; i < n && w + 1 < cap; i++) {
        char c = full[i];
        if (c == '/') c = '\\';
        if (c >= 'A' && c <= 'Z') c = (char)(c - 'A' + 'a');
        if (c == '\\' && w >= 2 && out_canon[w - 1] == '\\') continue;
        out_canon[w++] = c;
    }
    while (w > 0 && out_canon[w - 1] == '\\') w--;
    if (w == 0) return 0;
    out_canon[w] = '\0';
    return 1;
}

int df_coedit_pipe_name(const char *mod_dir, char *out_pipe_path, size_t cap)
{
    char canon[2048];
    sh_sha256 sha;
    char hex16[17];
    int wrote;

    if (out_pipe_path && cap > 0) out_pipe_path[0] = '\0';
    if (!mod_dir || !out_pipe_path || cap == 0) return 0;
    if (!canonicalize_mod_dir(mod_dir, canon, sizeof(canon))) return 0;

    sh_sha256_init(&sha);
    sh_sha256_update(&sha, canon, strlen(canon));
    sh_sha256_hex(&sha, hex16, 16);

    wrote = snprintf(out_pipe_path, cap, "\\\\.\\pipe\\doomforge-%s", hex16);
    return (wrote > 0 && (size_t)wrote < cap) ? 1 : 0;
}

/* -------------------------------------------------------------------------
 * In-process active server registry (prevents same-thread pipe self-wait)
 * ------------------------------------------------------------------------- */

static SRWLOCK g_bus_reg_lock = SRWLOCK_INIT;
static df_coedit_bus_t *g_bus_reg[16];

static void bus_reg_add(df_coedit_bus_t *bus)
{
    size_t i;
    AcquireSRWLockExclusive(&g_bus_reg_lock);
    for (i = 0; i < sizeof(g_bus_reg) / sizeof(g_bus_reg[0]); i++) {
        if (!g_bus_reg[i]) {
            g_bus_reg[i] = bus;
            break;
        }
    }
    ReleaseSRWLockExclusive(&g_bus_reg_lock);
}

static void bus_reg_remove(df_coedit_bus_t *bus)
{
    size_t i;
    AcquireSRWLockExclusive(&g_bus_reg_lock);
    for (i = 0; i < sizeof(g_bus_reg) / sizeof(g_bus_reg[0]); i++) {
        if (g_bus_reg[i] == bus) {
            g_bus_reg[i] = NULL;
        }
    }
    ReleaseSRWLockExclusive(&g_bus_reg_lock);
}

void coedit_bus_emit(df_coedit_bus_t *bus, const char *event_kind,
                     const char *rel_path, const char *payload_json)
{
    if (!bus || !bus->on_event) return;
    bus->on_event(bus->user_data,
                  event_kind ? event_kind : "",
                  rel_path ? rel_path : "",
                  payload_json ? payload_json : "{}");
}

void coedit_bus_enqueue_event(df_coedit_bus_t *bus, const char *event_kind,
                              const char *rel_path, const char *payload_json)
{
    coedit_queued_ev_t *node;
    if (!bus || !bus->lock_init) return;
    node = (coedit_queued_ev_t *)calloc(1, sizeof(coedit_queued_ev_t));
    if (!node) return;
    node->event_kind = df_core_strdup(event_kind ? event_kind : "");
    node->rel_path = df_core_strdup(rel_path ? rel_path : "");
    node->payload_json = df_core_strdup(payload_json ? payload_json : "{}");
    if (!node->event_kind || !node->rel_path || !node->payload_json) {
        free(node->event_kind);
        free(node->rel_path);
        free(node->payload_json);
        free(node);
        return;
    }

    EnterCriticalSection(&bus->lock);
    if (bus->ev_tail) bus->ev_tail->next = node;
    else bus->ev_head = node;
    bus->ev_tail = node;
    LeaveCriticalSection(&bus->lock);
}

int coedit_bus_queue_if_same_thread(const char *mod_dir, const char *event_kind,
                                    const char *rel_path, const char *payload_json)
{
    char pipe_path[128];
    DWORD tid = GetCurrentThreadId();
    size_t i;
    int queued = 0;

    if (!df_coedit_pipe_name(mod_dir, pipe_path, sizeof(pipe_path))) return 0;
    AcquireSRWLockShared(&g_bus_reg_lock);
    for (i = 0; i < sizeof(g_bus_reg) / sizeof(g_bus_reg[0]); i++) {
        df_coedit_bus_t *b = g_bus_reg[i];
        if (b && b->owner_tid == tid && _stricmp(b->pipe_path, pipe_path) == 0) {
            coedit_bus_enqueue_event(b, event_kind, rel_path, payload_json);
            queued = 1;
            break;
        }
    }
    ReleaseSRWLockShared(&g_bus_reg_lock);
    return queued;
}

static int drain_queued_events(df_coedit_bus_t *bus, int budget)
{
    int count = 0;
    while (count < budget) {
        coedit_queued_ev_t *node = NULL;
        EnterCriticalSection(&bus->lock);
        if (bus->ev_head) {
            node = bus->ev_head;
            bus->ev_head = node->next;
            if (!bus->ev_head) bus->ev_tail = NULL;
        }
        LeaveCriticalSection(&bus->lock);
        if (!node) break;
        coedit_bus_emit(bus, node->event_kind, node->rel_path, node->payload_json);
        free(node->event_kind);
        free(node->rel_path);
        free(node->payload_json);
        free(node);
        count++;
    }
    return count;
}

static void free_queued_events(df_coedit_bus_t *bus)
{
    coedit_queued_ev_t *cur;
    if (!bus) return;
    cur = bus->ev_head;
    bus->ev_head = NULL;
    bus->ev_tail = NULL;
    while (cur) {
        coedit_queued_ev_t *nxt = cur->next;
        free(cur->event_kind);
        free(cur->rel_path);
        free(cur->payload_json);
        free(cur);
        cur = nxt;
    }
}

/* -------------------------------------------------------------------------
 * Structured JSON command router over \\.\pipe\doomforge-<hash16>
 * ------------------------------------------------------------------------- */

static char *make_error_resp(const char *cmd, const char *err_msg, const df_diag_list_t *diags)
{
    df_strbuf_t sb;
    const char *msg = (err_msg && err_msg[0]) ? err_msg
                    : (diags && diags->count > 0 && diags->items[0].message)
                        ? diags->items[0].message
                        : "Request failed.";
    df_sb_init(&sb);
    df_sb_append(&sb, "{\"ok\":false,\"cmd\":");
    df_sb_append_json_escaped(&sb, cmd ? cmd : "", cmd ? strlen(cmd) : 0);
    df_sb_append(&sb, ",\"error\":");
    df_sb_append_json_escaped(&sb, msg, strlen(msg));
    df_sb_append_char(&sb, '}');
    return df_sb_detach(&sb, NULL);
}

static int extract_payload_bytes(const coedit_jval_t *req,
                                 unsigned char **out_bytes, size_t *out_len)
{
    const char *b64 = coedit_json_str(req, "bytes_b64", NULL);
    const char *txt;
    *out_bytes = NULL;
    *out_len = 0;

    if (!b64) b64 = coedit_json_str(req, "content_b64", NULL);
    if (!b64) b64 = coedit_json_str(req, "proposed_b64", NULL);
    if (b64) {
        return coedit_b64_decode(b64, strlen(b64), out_bytes, out_len);
    }

    txt = coedit_json_str(req, "content", NULL);
    if (!txt) txt = coedit_json_str(req, "text", NULL);
    if (!txt) txt = coedit_json_str(req, "write_text", NULL);
    if (!txt) txt = coedit_json_str(req, "proposed_text", NULL);
    if (txt) {
        size_t n = strlen(txt);
        unsigned char *copy = (unsigned char *)malloc(n + 1u);
        if (!copy) return 0;
        if (n) memcpy(copy, txt, n);
        copy[n] = '\0';
        *out_bytes = copy;
        *out_len = n;
        return 1;
    }
    return 0;
}

static void jval_to_cst_scalar(const coedit_jval_t *v, char *buf, size_t cap)
{
    if (!buf || cap == 0) return;
    buf[0] = '\0';
    if (!v || v->type == COEDIT_JNULL) {
        strncpy_s(buf, cap, "null", _TRUNCATE);
    } else if (v->type == COEDIT_JSTR) {
        strncpy_s(buf, cap, v->sval ? v->sval : "", _TRUNCATE);
    } else if (v->type == COEDIT_JBOOL) {
        strncpy_s(buf, cap, v->bval ? "true" : "false", _TRUNCATE);
    } else if (v->type == COEDIT_JNUM) {
        strncpy_s(buf, cap, v->sval ? v->sval : "0", _TRUNCATE);
    }
}

char *coedit_bus_handle_request(df_coedit_bus_t *bus, const char *req_json, size_t req_len)
{
    coedit_jval_t *req;
    const char *cmd;
    df_diag_list_t diags;
    char *resp = NULL;

    if (!bus || !req_json || req_len == 0) {
        return make_error_resp("", "Empty pipe request.", NULL);
    }
    req = coedit_json_parse(req_json, req_len);
    if (!req || req->type != COEDIT_JOBJ) {
        coedit_json_free(req);
        return make_error_resp("", "Malformed JSON request object.", NULL);
    }

    cmd = coedit_json_str(req, "cmd", NULL);
    if (!cmd) cmd = coedit_json_str(req, "command", NULL);
    if (!cmd) cmd = coedit_json_str(req, "op", NULL);
    if (!cmd) cmd = coedit_json_str(req, "method", "");

    df_diag_list_init(&diags);

    if (strcmp(cmd, "ping") == 0) {
        df_strbuf_t sb;
        df_sb_init(&sb);
        df_sb_append(&sb, "{\"ok\":true,\"cmd\":\"ping\",\"mod_dir\":");
        df_sb_append_json_escaped(&sb, bus->mod_dir, strlen(bus->mod_dir));
        df_sb_append(&sb, ",\"pipe\":");
        df_sb_append_json_escaped(&sb, bus->pipe_path, strlen(bus->pipe_path));
        df_sb_append_char(&sb, '}');
        resp = df_sb_detach(&sb, NULL);
    }
    else if (strcmp(cmd, "patch_write") == 0) {
        const char *rel = coedit_json_str(req, "rel_path", NULL);
        const char *actor = coedit_json_str(req, "actor", "ipc");
        unsigned char *bytes = NULL;
        size_t len = 0;
        char norm_rel[512];
        if (!rel) rel = coedit_json_str(req, "path", "");
        if (!df_core_normalize_rel_path(rel, norm_rel, sizeof(norm_rel))) {
            resp = make_error_resp(cmd, "Invalid mod-relative path.", NULL);
        } else if (!extract_payload_bytes(req, &bytes, &len)) {
            resp = make_error_resp(cmd, "Missing content or bytes_b64 payload.", NULL);
        } else if (!df_coedit_write_transactional(bus, bus->mod_dir, norm_rel, bytes, len, actor, &diags)) {
            resp = make_error_resp(cmd, NULL, &diags);
        } else {
            char sha[65];
            char num[64];
            df_strbuf_t sb;
            df_core_sha256_hex(bytes, len, sha);
            df_sb_init(&sb);
            df_sb_append(&sb, "{\"ok\":true,\"cmd\":\"patch_write\",\"rel_path\":");
            df_sb_append_json_escaped(&sb, norm_rel, strlen(norm_rel));
            df_sb_append(&sb, ",\"sha256\":\"");
            df_sb_append(&sb, sha);
            snprintf(num, sizeof(num), "\",\"bytes\":%zu}", len);
            df_sb_append(&sb, num);
            resp = df_sb_detach(&sb, NULL);
        }
        free(bytes);
    }
    else if (strcmp(cmd, "cst_patch") == 0) {
        const char *rel = coedit_json_str(req, "rel_path", NULL);
        const char *actor = coedit_json_str(req, "actor", "ipc");
        char norm_rel[512];
        char full_path[1400];
        if (!rel) rel = coedit_json_str(req, "path", "");
        if (!df_core_normalize_rel_path(rel, norm_rel, sizeof(norm_rel)) ||
            !df_core_join_mod_path(bus->mod_dir, norm_rel, full_path, sizeof(full_path))) {
            resp = make_error_resp(cmd, "Invalid mod-relative path for cst_patch.", NULL);
        } else {
            unsigned char *cur_bytes = NULL;
            size_t cur_len = 0;
            const char *init_text = "{\n}\n";
            df_cst_doc_t *doc = NULL;
            if (df_core_file_exists(full_path) &&
                df_core_read_file_bytes(full_path, &cur_bytes, &cur_len) && cur_bytes) {
                init_text = (const char *)cur_bytes;
            }
            if (!df_cst_parse(init_text, &doc, &diags) || !doc) {
                free(cur_bytes);
                resp = make_error_resp(cmd, "Failed to parse target CST document.", &diags);
            } else {
                int ok_ops = 1;
                size_t applied = 0;
                const char *single_key = coedit_json_str(req, "key", NULL);
                const coedit_jval_t *set_obj = coedit_json_get(req, "set");
                const coedit_jval_t *ops_arr = coedit_json_get(req, "ops");
                free(cur_bytes);

                if (!single_key) single_key = coedit_json_str(req, "key_path", NULL);
                if (!single_key) single_key = coedit_json_str(req, "selector", NULL);
                if (single_key && single_key[0]) {
                    if (coedit_json_bool(req, "delete", 0)) {
                        (void)df_cst_delete_key(doc, single_key);
                        applied++;
                    } else {
                        const coedit_jval_t *vv = coedit_json_get(req, "value");
                        char vbuf[1024];
                        jval_to_cst_scalar(vv, vbuf, sizeof(vbuf));
                        if (!df_cst_set_value(doc, single_key, vbuf, &diags)) ok_ops = 0;
                        else applied++;
                    }
                }
                if (ok_ops && set_obj && set_obj->type == COEDIT_JOBJ) {
                    size_t i;
                    for (i = 0; i < set_obj->count; i++) {
                        char vbuf[1024];
                        jval_to_cst_scalar(set_obj->pairs[i].val, vbuf, sizeof(vbuf));
                        if (!df_cst_set_value(doc, set_obj->pairs[i].key, vbuf, &diags)) {
                            ok_ops = 0;
                            break;
                        }
                        applied++;
                    }
                }
                if (ok_ops && ops_arr && ops_arr->type == COEDIT_JARR) {
                    size_t i;
                    for (i = 0; i < ops_arr->count; i++) {
                        const coedit_jval_t *it = ops_arr->items[i];
                        const char *iop = coedit_json_str(it, "op", "set");
                        const char *ik = coedit_json_str(it, "key", NULL);
                        if (!ik) ik = coedit_json_str(it, "key_path", "");
                        if (!ik[0]) { ok_ops = 0; break; }
                        if (_stricmp(iop, "delete") == 0 || _stricmp(iop, "remove") == 0) {
                            (void)df_cst_delete_key(doc, ik);
                        } else {
                            char vbuf[1024];
                            jval_to_cst_scalar(coedit_json_get(it, "value"), vbuf, sizeof(vbuf));
                            if (!df_cst_set_value(doc, ik, vbuf, &diags)) {
                                ok_ops = 0;
                                break;
                            }
                        }
                        applied++;
                    }
                }

                if (!ok_ops || applied == 0) {
                    df_cst_free(doc);
                    resp = make_error_resp(cmd, applied == 0 ? "No CST patch operations specified." : NULL, &diags);
                } else {
                    size_t out_len = 0;
                    char *out_text = df_cst_serialize(doc, &out_len);
                    df_cst_free(doc);
                    if (!out_text ||
                        !df_coedit_write_transactional(bus, bus->mod_dir, norm_rel,
                                                       (const unsigned char *)out_text, out_len,
                                                       actor, &diags)) {
                        free(out_text);
                        resp = make_error_resp(cmd, NULL, &diags);
                    } else {
                        char sha[65];
                        char num[64];
                        df_strbuf_t sb;
                        df_core_sha256_hex(out_text, out_len, sha);
                        free(out_text);
                        df_sb_init(&sb);
                        df_sb_append(&sb, "{\"ok\":true,\"cmd\":\"cst_patch\",\"rel_path\":");
                        df_sb_append_json_escaped(&sb, norm_rel, strlen(norm_rel));
                        df_sb_append(&sb, ",\"sha256\":\"");
                        df_sb_append(&sb, sha);
                        snprintf(num, sizeof(num), "\",\"bytes\":%zu}", out_len);
                        df_sb_append(&sb, num);
                        resp = df_sb_detach(&sb, NULL);
                    }
                }
            }
        }
    }
    else if (strcmp(cmd, "undo") == 0) {
        char rev_rel[512] = "";
        if (!df_coedit_undo(bus, bus->mod_dir, rev_rel, sizeof(rev_rel), &diags)) {
            resp = make_error_resp(cmd, NULL, &diags);
        } else {
            df_strbuf_t sb;
            df_sb_init(&sb);
            df_sb_append(&sb, "{\"ok\":true,\"cmd\":\"undo\",\"rel_path\":");
            df_sb_append_json_escaped(&sb, rev_rel, strlen(rev_rel));
            df_sb_append_char(&sb, '}');
            resp = df_sb_detach(&sb, NULL);
        }
    }
    else if (strcmp(cmd, "redo") == 0) {
        char redone_rel[512] = "";
        if (!df_coedit_redo(bus, bus->mod_dir, redone_rel, sizeof(redone_rel), &diags)) {
            resp = make_error_resp(cmd, NULL, &diags);
        } else {
            df_strbuf_t sb;
            df_sb_init(&sb);
            df_sb_append(&sb, "{\"ok\":true,\"cmd\":\"redo\",\"rel_path\":");
            df_sb_append_json_escaped(&sb, redone_rel, strlen(redone_rel));
            df_sb_append_char(&sb, '}');
            resp = df_sb_detach(&sb, NULL);
        }
    }
    else if (strcmp(cmd, "propose_change") == 0) {
        const char *rel = coedit_json_str(req, "rel_path", NULL);
        const char *author = coedit_json_str(req, "author_agent", NULL);
        const char *rationale = coedit_json_str(req, "rationale", NULL);
        unsigned char *bytes = NULL;
        size_t len = 0;
        char prop_id[64] = "";
        char norm_rel[512] = "";

        if (!rel) rel = coedit_json_str(req, "path", "");
        if (!author) author = coedit_json_str(req, "author", NULL);
        if (!author) author = coedit_json_str(req, "actor", "agent");
        if (!rationale) rationale = coedit_json_str(req, "summary", "");

        if (!df_core_normalize_rel_path(rel, norm_rel, sizeof(norm_rel))) {
            resp = make_error_resp(cmd, "Invalid mod-relative path.", NULL);
        } else if (!extract_payload_bytes(req, &bytes, &len)) {
            resp = make_error_resp(cmd, "Missing proposed content or proposed_b64.", NULL);
        } else if (!coedit_propose_change_ex(bus, 0, bus->mod_dir, norm_rel, bytes, len,
                                             author, rationale, prop_id, sizeof(prop_id), &diags)) {
            resp = make_error_resp(cmd, NULL, &diags);
        } else {
            df_strbuf_t sb;
            df_sb_init(&sb);
            df_sb_append(&sb, "{\"ok\":true,\"cmd\":\"propose_change\",\"proposal_id\":");
            df_sb_append_json_escaped(&sb, prop_id, strlen(prop_id));
            df_sb_append(&sb, ",\"rel_path\":");
            df_sb_append_json_escaped(&sb, norm_rel, strlen(norm_rel));
            df_sb_append_char(&sb, '}');
            resp = df_sb_detach(&sb, NULL);
        }
        free(bytes);
    }
    else if (strcmp(cmd, "notify_proposal") == 0) {
        const char *prop_id = coedit_json_str(req, "proposal_id", "");
        const char *rel = coedit_json_str(req, "rel_path", "");
        const char *author = coedit_json_str(req, "author_agent", "agent");
        const char *rationale = coedit_json_str(req, "rationale", "");
        df_strbuf_t ev;
        df_sb_init(&ev);
        df_sb_append(&ev, "{\"proposal_id\":");
        df_sb_append_json_escaped(&ev, prop_id, strlen(prop_id));
        df_sb_append(&ev, ",\"rel_path\":");
        df_sb_append_json_escaped(&ev, rel, strlen(rel));
        df_sb_append(&ev, ",\"author_agent\":");
        df_sb_append_json_escaped(&ev, author, strlen(author));
        df_sb_append(&ev, ",\"rationale\":");
        df_sb_append_json_escaped(&ev, rationale, strlen(rationale));
        df_sb_append_char(&ev, '}');
        coedit_bus_emit(bus, "proposal_added", rel, ev.data ? ev.data : "{}");
        df_sb_free(&ev);
        resp = df_core_strdup("{\"ok\":true,\"cmd\":\"notify_proposal\"}");
    }
    else if (strcmp(cmd, "list_proposals") == 0) {
        char *arr_json = NULL;
        if (!df_coedit_list_proposals_json(bus->mod_dir, &arr_json, &diags) || !arr_json) {
            free(arr_json);
            resp = make_error_resp(cmd, NULL, &diags);
        } else {
            df_strbuf_t sb;
            df_sb_init(&sb);
            df_sb_append(&sb, "{\"ok\":true,\"cmd\":\"list_proposals\",\"proposals\":");
            df_sb_append(&sb, arr_json);
            df_sb_append_char(&sb, '}');
            free(arr_json);
            resp = df_sb_detach(&sb, NULL);
        }
    }
    else if (strcmp(cmd, "resolve_proposal") == 0) {
        const char *prop_id = coedit_json_str(req, "proposal_id", NULL);
        int accept = coedit_json_bool(req, "accept", 0);
        if (!prop_id) prop_id = coedit_json_str(req, "id", "");
        if (!df_coedit_resolve_proposal(bus, bus->mod_dir, prop_id, accept, &diags)) {
            resp = make_error_resp(cmd, NULL, &diags);
        } else {
            df_strbuf_t sb;
            df_sb_init(&sb);
            df_sb_append(&sb, "{\"ok\":true,\"cmd\":\"resolve_proposal\",\"proposal_id\":");
            df_sb_append_json_escaped(&sb, prop_id, strlen(prop_id));
            df_sb_append(&sb, ",\"accepted\":");
            df_sb_append(&sb, accept ? "true}" : "false}");
            resp = df_sb_detach(&sb, NULL);
        }
    }
    else if (strcmp(cmd, "notify_cook") == 0) {
        const char *rel = coedit_json_str(req, "rel_path", NULL);
        const char *domain = coedit_json_str(req, "domain", "");
        const char *sha = coedit_json_str(req, "sha256", "");
        char norm_rel[512] = "";
        df_strbuf_t ev;

        if (!rel) rel = coedit_json_str(req, "path", "");
        if (rel && rel[0]) {
            if (!df_core_normalize_rel_path(rel, norm_rel, sizeof(norm_rel))) {
                strncpy_s(norm_rel, sizeof(norm_rel), rel, _TRUNCATE);
            }
        }
        if (norm_rel[0] && strlen(sha) == 64) {
            (void)coedit_watcher_expect_sha(bus, norm_rel, sha);
        }

        df_sb_init(&ev);
        df_sb_append(&ev, "{\"domain\":");
        df_sb_append_json_escaped(&ev, domain, strlen(domain));
        df_sb_append(&ev, ",\"rel_path\":");
        df_sb_append_json_escaped(&ev, norm_rel, strlen(norm_rel));
        if (sha[0]) {
            df_sb_append(&ev, ",\"sha256\":");
            df_sb_append_json_escaped(&ev, sha, strlen(sha));
        }
        df_sb_append_char(&ev, '}');
        coedit_bus_emit(bus, "cook_notified", norm_rel, ev.data ? ev.data : "{}");
        df_sb_free(&ev);
        resp = df_core_strdup("{\"ok\":true,\"cmd\":\"notify_cook\"}");
    }
    else {
        resp = make_error_resp(cmd, "Unknown co-edit bus command.", NULL);
    }

    df_diag_list_free(&diags);
    coedit_json_free(req);
    return resp ? resp : df_core_strdup("{\"ok\":false,\"error\":\"oom\"}");
}

/* -------------------------------------------------------------------------
 * Server start / poll / stop
 * ------------------------------------------------------------------------- */

df_coedit_bus_t *df_coedit_server_start(const char *mod_dir, df_coedit_event_fn on_event,
                                        void *user_data, df_diag_list_t *diags)
{
    df_coedit_bus_t *bus;
    char full_mod[1024];
    DWORD fn;

    if (!mod_dir || !mod_dir[0]) {
        df_diag_add(diags, 0, DF_SEV_ERROR, "DF_COEDIT_INVALID_DIR", "", 0,
                    "df_coedit_server_start requires a valid mod_dir.");
        return NULL;
    }
    fn = GetFullPathNameA(mod_dir, (DWORD)sizeof(full_mod), full_mod, NULL);
    if (fn == 0 || fn >= sizeof(full_mod) || !df_core_dir_exists(full_mod)) {
        df_diag_add(diags, 0, DF_SEV_ERROR, "DF_COEDIT_DIR_NOT_FOUND", mod_dir, 0,
                    "Mod directory does not exist for co-edit server.");
        return NULL;
    }
    while (fn > 0 && (full_mod[fn - 1] == '\\' || full_mod[fn - 1] == '/') &&
           !(fn == 3 && full_mod[1] == ':')) {
        full_mod[--fn] = '\0';
    }

    bus = (df_coedit_bus_t *)calloc(1, sizeof(df_coedit_bus_t));
    if (!bus) return NULL;

    strncpy_s(bus->mod_dir, sizeof(bus->mod_dir), full_mod, _TRUNCATE);
    if (!df_coedit_pipe_name(bus->mod_dir, bus->pipe_path, sizeof(bus->pipe_path))) {
        df_diag_add(diags, 0, DF_SEV_ERROR, "DF_COEDIT_BAD_PIPE_NAME", mod_dir, 0,
                    "Failed to derive canonical named pipe path.");
        free(bus);
        return NULL;
    }

    bus->owner_tid = GetCurrentThreadId();
    bus->on_event = on_event;
    bus->user_data = user_data;
    InitializeCriticalSection(&bus->lock);
    bus->lock_init = 1;

    if (!coedit_pipe_server_init(bus, diags)) {
        df_coedit_server_stop(bus);
        return NULL;
    }
    if (!coedit_watcher_init(bus, diags)) {
        df_coedit_server_stop(bus);
        return NULL;
    }

    bus_reg_add(bus);
    return bus;
}

int df_coedit_server_poll(df_coedit_bus_t *bus, int max_messages)
{
    int budget;
    int total = 0;

    if (!bus) return 0;
    budget = (max_messages > 0) ? max_messages : 64;

    total += drain_queued_events(bus, budget - total);
    if (total < budget) {
        total += coedit_pipe_server_poll(bus, budget - total);
    }
    if (total < budget) {
        total += drain_queued_events(bus, budget - total);
    }
    if (total < budget) {
        total += coedit_watcher_poll(bus, budget - total);
    }
    return total;
}

void df_coedit_server_stop(df_coedit_bus_t *bus)
{
    if (!bus) return;
    bus_reg_remove(bus);
    coedit_watcher_shutdown(bus);
    coedit_pipe_server_shutdown(bus);
    free_queued_events(bus);
    if (bus->lock_init) {
        DeleteCriticalSection(&bus->lock);
        bus->lock_init = 0;
    }
    free(bus);
}
