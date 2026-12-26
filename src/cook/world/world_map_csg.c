/* world_map_csg.c -- Shared big-endian buffer utilities, scene management,
 * DOOM 2016 collision material classification, and Quake / TrenchBroom Valve 220 /
 * DOOM 3 brushDef3 .map half-space CSG polygon compiler.
 */
#define WIN32_LEAN_AND_MEAN
#include <windows.h>

#include "world_internal.h"

#include <ctype.h>
#include <math.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

/* --------------------------------------------------------------------------
 * Buffer & File I/O Helpers
 * -------------------------------------------------------------------------- */

void w_buf_init(w_buf_t *b)
{
    memset(b, 0, sizeof(*b));
}

void w_buf_free(w_buf_t *b)
{
    free(b->data);
    memset(b, 0, sizeof(*b));
}

int w_buf_reserve(w_buf_t *b, size_t extra)
{
    if (b->oom) return 0;
    if (b->len + extra <= b->cap) return 1;
    size_t next = b->cap ? b->cap * 2u : 512u;
    while (next < b->len + extra) next *= 2u;
    uint8_t *p = (uint8_t *)realloc(b->data, next);
    if (!p) { b->oom = 1; return 0; }
    b->data = p;
    b->cap = next;
    return 1;
}

void w_buf_put(w_buf_t *b, const void *src, size_t n)
{
    if (!n || !w_buf_reserve(b, n)) return;
    memcpy(b->data + b->len, src, n);
    b->len += n;
}

void w_buf_zeros(w_buf_t *b, size_t n)
{
    if (!n || !w_buf_reserve(b, n)) return;
    memset(b->data + b->len, 0, n);
    b->len += n;
}

void w_buf_align(w_buf_t *b, size_t align)
{
    if (align <= 1u) return;
    size_t rem = b->len % align;
    if (rem != 0u) w_buf_zeros(b, align - rem);
}

void w_buf_u8(w_buf_t *b, uint8_t v)
{
    w_buf_put(b, &v, 1u);
}

void w_buf_u16be(w_buf_t *b, uint16_t v)
{
    uint8_t raw[2] = { (uint8_t)((v >> 8) & 0xFFu), (uint8_t)(v & 0xFFu) };
    w_buf_put(b, raw, 2u);
}

void w_buf_i16be(w_buf_t *b, int16_t v)
{
    w_buf_u16be(b, (uint16_t)v);
}

void w_buf_u32be(w_buf_t *b, uint32_t v)
{
    uint8_t raw[4] = {
        (uint8_t)((v >> 24) & 0xFFu), (uint8_t)((v >> 16) & 0xFFu),
        (uint8_t)((v >> 8) & 0xFFu),  (uint8_t)(v & 0xFFu)
    };
    w_buf_put(b, raw, 4u);
}

void w_buf_i32be(w_buf_t *b, int32_t v)
{
    w_buf_u32be(b, (uint32_t)v);
}

void w_buf_u32le(w_buf_t *b, uint32_t v)
{
    uint8_t raw[4] = {
        (uint8_t)(v & 0xFFu),         (uint8_t)((v >> 8) & 0xFFu),
        (uint8_t)((v >> 16) & 0xFFu), (uint8_t)((v >> 24) & 0xFFu)
    };
    w_buf_put(b, raw, 4u);
}

void w_buf_f32be(w_buf_t *b, float v)
{
    uint32_t u = 0;
    memcpy(&u, &v, sizeof(u));
    w_buf_u32be(b, u);
}

uint16_t w_rd_u16be(const uint8_t *p)
{
    return (uint16_t)(((uint16_t)p[0] << 8) | (uint16_t)p[1]);
}

int16_t w_rd_i16be(const uint8_t *p)
{
    return (int16_t)w_rd_u16be(p);
}

uint32_t w_rd_u32be(const uint8_t *p)
{
    return ((uint32_t)p[0] << 24) | ((uint32_t)p[1] << 16) | ((uint32_t)p[2] << 8) | (uint32_t)p[3];
}

int32_t w_rd_i32be(const uint8_t *p)
{
    return (int32_t)w_rd_u32be(p);
}

uint32_t w_rd_u32le(const uint8_t *p)
{
    return (uint32_t)p[0] | ((uint32_t)p[1] << 8) | ((uint32_t)p[2] << 16) | ((uint32_t)p[3] << 24);
}

float w_rd_f32be(const uint8_t *p)
{
    uint32_t u = w_rd_u32be(p);
    float f = 0.0f;
    memcpy(&f, &u, sizeof(f));
    return f;
}

int w_ensure_dir_tree(const char *dir_path)
{
    if (!dir_path || !dir_path[0]) return 0;
    char tmp[1200];
    strncpy_s(tmp, sizeof(tmp), dir_path, _TRUNCATE);
    size_t len = strlen(tmp);
    for (size_t i = 0; i < len; i++) {
        if (tmp[i] == '/') tmp[i] = '\\';
    }
    for (size_t i = 1; i <= len; i++) {
        if (tmp[i] == '\\' || tmp[i] == '\0') {
            char save = tmp[i];
            tmp[i] = '\0';
            if (!(i == 2 && tmp[1] == ':')) {
                if (!CreateDirectoryA(tmp, NULL) && GetLastError() != ERROR_ALREADY_EXISTS) {
                    tmp[i] = save;
                    return 0;
                }
            }
            tmp[i] = save;
        }
    }
    return 1;
}

int w_write_file(const char *path, const uint8_t *data, size_t len)
{
    if (!path || !path[0]) return 0;
    char dir[1200];
    strncpy_s(dir, sizeof(dir), path, _TRUNCATE);
    char *slash1 = strrchr(dir, '\\');
    char *slash2 = strrchr(dir, '/');
    char *slash = (slash1 && slash2) ? (slash1 > slash2 ? slash1 : slash2) : (slash1 ? slash1 : slash2);
    if (slash) {
        *slash = '\0';
        w_ensure_dir_tree(dir);
    }
    FILE *f = NULL;
    if (fopen_s(&f, path, "wb") != 0 || !f) return 0;
    size_t wrote = len ? fwrite(data, 1u, len, f) : 0u;
    fclose(f);
    return wrote == len;
}

int w_read_file(const char *path, uint8_t **out_data, size_t *out_len)
{
    FILE *f = NULL;
    long sz = 0;
    *out_data = NULL;
    *out_len = 0;
    if (!path || !path[0]) return 0;
    if (fopen_s(&f, path, "rb") != 0 || !f) return 0;
    if (fseek(f, 0, SEEK_END) != 0) { fclose(f); return 0; }
    sz = ftell(f);
    if (sz < 0 || fseek(f, 0, SEEK_SET) != 0) { fclose(f); return 0; }
    uint8_t *buf = (uint8_t *)malloc((size_t)sz + 1u);
    if (!buf) { fclose(f); return 0; }
    if (sz > 0 && fread(buf, 1u, (size_t)sz, f) != (size_t)sz) {
        free(buf);
        fclose(f);
        return 0;
    }
    buf[sz] = 0;
    fclose(f);
    *out_data = buf;
    *out_len = (size_t)sz;
    return 1;
}

/* --------------------------------------------------------------------------
 * Scene Management & Material Classifier
 * -------------------------------------------------------------------------- */

void world_scene_init(world_scene_t *s)
{
    memset(s, 0, sizeof(*s));
}

void world_scene_free(world_scene_t *s)
{
    if (!s) return;
    free(s->tris);
    free(s->portals);
    free(s->flight_boxes);
    free(s->sound_zones);
    free(s->lights);
    memset(s, 0, sizeof(*s));
}

static void lower_ascii(const char *src, char *dst, size_t cap)
{
    size_t i = 0;
    if (!src) { dst[0] = '\0'; return; }
    for (; src[i] && i + 1u < cap; i++) {
        unsigned char c = (unsigned char)src[i];
        if (c >= 'A' && c <= 'Z') c = (unsigned char)(c + ('a' - 'A'));
        if (c == '\\') c = '/';
        dst[i] = (char)c;
    }
    dst[i] = '\0';
}

static int token_match(const char *low, const char *tok)
{
    return strstr(low, tok) != NULL;
}

void world_classify_material(const char *mat_name, int *out_emit_render,
                             uint32_t *out_contents, int *out_is_flight, int *out_is_portal)
{
    char low[256];
    lower_ascii(mat_name ? mat_name : "_default", low, sizeof(low));
    *out_emit_render = 1;
    *out_contents = DF_BCM_CONTENTS_SOLID;
    *out_is_flight = 0;
    *out_is_portal = 0;

    const char *leaf = strrchr(low, '/');
    leaf = leaf ? (leaf + 1) : low;

    if (strcmp(leaf, "portal") == 0 || token_match(leaf, "snap_portal") || token_match(leaf, "door_portal")) {
        *out_emit_render = 0;
        *out_contents = 0u;
        *out_is_portal = 1;
        return;
    }
    if (strcmp(leaf, "flight") == 0 || token_match(leaf, "volume_flight") || strcmp(leaf, "trigger") == 0) {
        *out_emit_render = 0;
        *out_contents = 0u;
        *out_is_flight = 1;
        return;
    }
    /* Invisible shoot-through clip brushes: clip, actorclip, playerclip, monsterclip */
    if (strcmp(leaf, "clip") == 0 || token_match(leaf, "actorclip") ||
        token_match(leaf, "playerclip") || token_match(leaf, "monsterclip") ||
        token_match(leaf, "full_clip") || token_match(low, "common/clip") ||
        token_match(low, "common/player_clip") || token_match(low, "common/monster_clip")) {
        *out_emit_render = 0;
        *out_contents = DF_BCM_CONTENTS_ACTORCLIP; /* 0x18 = PLAYERCLIP | MONSTERCLIP */
        return;
    }
    /* Visible shoot-through grates, fences, and railings: render + 0x18 actor-clip */
    if (token_match(leaf, "grate") || token_match(leaf, "railing") || token_match(leaf, "chainlink")) {
        *out_emit_render = 1;
        *out_contents = DF_BCM_CONTENTS_ACTORCLIP;
        return;
    }
    /* Caulk seals structural solid collision without emitting render triangles */
    if (token_match(leaf, "caulk")) {
        *out_emit_render = 0;
        *out_contents = DF_BCM_CONTENTS_SOLID;
        return;
    }
    /* Nodraw / skip / hint / visportal / areaportal / origin: non-rendered, non-solid */
    if (token_match(leaf, "nodraw") || strcmp(leaf, "skip") == 0 || strcmp(leaf, "hint") == 0 ||
        token_match(leaf, "visportal") || token_match(leaf, "areaportal") || strcmp(leaf, "origin") == 0) {
        *out_emit_render = 0;
        *out_contents = 0u;
        return;
    }
}

int world_scene_add_tri(world_scene_t *s, const world_tri_t *tri)
{
    for (int c = 0; c < 3; c++) {
        for (int k = 0; k < 3; k++) {
            if (!isfinite(tri->v[c][k])) return 0;
        }
    }
    /* Reject zero-area degenerate triangles. */
    double ux = (double)tri->v[1][0] - (double)tri->v[0][0];
    double uy = (double)tri->v[1][1] - (double)tri->v[0][1];
    double uz = (double)tri->v[1][2] - (double)tri->v[0][2];
    double vx = (double)tri->v[2][0] - (double)tri->v[0][0];
    double vy = (double)tri->v[2][1] - (double)tri->v[0][1];
    double vz = (double)tri->v[2][2] - (double)tri->v[0][2];
    double nx = uy * vz - uz * vy;
    double ny = uz * vx - ux * vz;
    double nz = ux * vy - uy * vx;
    if (nx * nx + ny * ny + nz * nz < 1e-10) return 1;

    if (s->tri_count == s->tri_cap) {
        size_t next = s->tri_cap ? s->tri_cap * 2u : 256u;
        world_tri_t *p = (world_tri_t *)realloc(s->tris, next * sizeof(world_tri_t));
        if (!p) return 0;
        s->tris = p;
        s->tri_cap = next;
    }
    world_tri_t copy = *tri;
    copy.contents &= ~DF_BCM_FORBIDDEN_MASK; /* strictly clear 0x9400 */
    if (!copy.material[0]) strncpy_s(copy.material, sizeof(copy.material), "_default", _TRUNCATE);
    s->tris[s->tri_count++] = copy;
    return 1;
}

int world_scene_add_portal(world_scene_t *s, const df_world_portal_t *p)
{
    if (s->portal_count == s->portal_cap) {
        size_t next = s->portal_cap ? s->portal_cap * 2u : 8u;
        df_world_portal_t *arr = (df_world_portal_t *)realloc(s->portals, next * sizeof(df_world_portal_t));
        if (!arr) return 0;
        s->portals = arr;
        s->portal_cap = next;
    }
    s->portals[s->portal_count++] = *p;
    return 1;
}

int world_scene_add_flight(world_scene_t *s, const float bounds[6])
{
    if (bounds[3] <= bounds[0] || bounds[4] <= bounds[1] || bounds[5] <= bounds[2]) return 1;
    if (s->flight_count == s->flight_cap) {
        size_t next = s->flight_cap ? s->flight_cap * 2u : 8u;
        world_box_t *arr = (world_box_t *)realloc(s->flight_boxes, next * sizeof(world_box_t));
        if (!arr) return 0;
        s->flight_boxes = arr;
        s->flight_cap = next;
    }
    memcpy(s->flight_boxes[s->flight_count].b, bounds, sizeof(float) * 6u);
    s->flight_boxes[s->flight_count].slot = 0u;
    s->flight_count++;
    return 1;
}

int world_scene_add_zone(world_scene_t *s, const df_world_sound_zone_t *z)
{
    if (z->bounds[3] <= z->bounds[0] || z->bounds[4] <= z->bounds[1] || z->bounds[5] <= z->bounds[2]) return 1;
    if (s->sound_zone_count == s->sound_zone_cap) {
        size_t next = s->sound_zone_cap ? s->sound_zone_cap * 2u : 8u;
        df_world_sound_zone_t *arr = (df_world_sound_zone_t *)realloc(s->sound_zones, next * sizeof(df_world_sound_zone_t));
        if (!arr) return 0;
        s->sound_zones = arr;
        s->sound_zone_cap = next;
    }
    s->sound_zones[s->sound_zone_count++] = *z;
    return 1;
}

int world_scene_add_light(world_scene_t *s, const df_world_light_t *l)
{
    if (s->light_count == s->light_cap) {
        size_t next = s->light_cap ? s->light_cap * 2u : 16u;
        df_world_light_t *arr = (df_world_light_t *)realloc(s->lights, next * sizeof(df_world_light_t));
        if (!arr) return 0;
        s->lights = arr;
        s->light_cap = next;
    }
    s->lights[s->light_count++] = *l;
    return 1;
}

void world_scene_compute_bounds(world_scene_t *s)
{
    float lo[3] = { 1e30f, 1e30f, 1e30f };
    float hi[3] = { -1e30f, -1e30f, -1e30f };
    int any = 0;
    for (size_t i = 0; i < s->tri_count; i++) {
        const world_tri_t *t = &s->tris[i];
        if (!t->emit_render && t->contents == 0u) continue;
        for (int c = 0; c < 3; c++) {
            for (int k = 0; k < 3; k++) {
                if (t->v[c][k] < lo[k]) lo[k] = t->v[c][k];
                if (t->v[c][k] > hi[k]) hi[k] = t->v[c][k];
                any = 1;
            }
        }
    }
    if (!any) {
        lo[0] = -256.0f; lo[1] = -256.0f; lo[2] = 0.0f;
        hi[0] = 256.0f;  hi[1] = 256.0f;  hi[2] = 256.0f;
    } else {
        if (hi[0] - lo[0] < 16.0f) hi[0] = lo[0] + 256.0f;
        if (hi[1] - lo[1] < 16.0f) hi[1] = lo[1] + 256.0f;
        if (hi[2] - lo[2] < 16.0f) hi[2] = lo[2] + 256.0f;
    }
    s->bounds[0] = lo[0]; s->bounds[1] = lo[1]; s->bounds[2] = lo[2];
    s->bounds[3] = hi[0]; s->bounds[4] = hi[1]; s->bounds[5] = hi[2];
    s->has_bounds = 1;
}

/* --------------------------------------------------------------------------
 * Quake / TrenchBroom Valve 220 / DOOM 3 brushDef3 .map Lexer & Half-Space CSG
 * -------------------------------------------------------------------------- */

typedef struct map_lex_s {
    const char *src;
    size_t len;
    size_t pos;
    int line;
} map_lex_t;

static void lex_skip_ws(map_lex_t *lx)
{
    while (lx->pos < lx->len) {
        char c = lx->src[lx->pos];
        if (c == '\n') { lx->line++; lx->pos++; }
        else if ((unsigned char)c <= 0x20u) { lx->pos++; }
        else if (c == '/' && lx->pos + 1u < lx->len && lx->src[lx->pos + 1u] == '/') {
            lx->pos += 2u;
            while (lx->pos < lx->len && lx->src[lx->pos] != '\n') lx->pos++;
        } else if (c == '/' && lx->pos + 1u < lx->len && lx->src[lx->pos + 1u] == '*') {
            lx->pos += 2u;
            while (lx->pos + 1u < lx->len && !(lx->src[lx->pos] == '*' && lx->src[lx->pos + 1u] == '/')) {
                if (lx->src[lx->pos] == '\n') lx->line++;
                lx->pos++;
            }
            if (lx->pos + 1u < lx->len) lx->pos += 2u;
        } else {
            break;
        }
    }
}

static void lex_skip_rest_of_line(map_lex_t *lx)
{
    while (lx->pos < lx->len && lx->src[lx->pos] != '\n') lx->pos++;
}

static int lex_next(map_lex_t *lx, char *tok, size_t cap, int *out_quoted)
{
    if (out_quoted) *out_quoted = 0;
    lex_skip_ws(lx);
    if (lx->pos >= lx->len) { tok[0] = '\0'; return 0; }

    char c = lx->src[lx->pos];
    if (c == '{' || c == '}' || c == '(' || c == ')' || c == '[' || c == ']') {
        tok[0] = c;
        tok[1] = '\0';
        lx->pos++;
        return 1;
    }
    if (c == '"') {
        if (out_quoted) *out_quoted = 1;
        lx->pos++;
        size_t n = 0;
        while (lx->pos < lx->len && lx->src[lx->pos] != '"') {
            char ch = lx->src[lx->pos++];
            if (ch == '\\' && lx->pos < lx->len) ch = lx->src[lx->pos++];
            if (ch == '\n') lx->line++;
            if (n + 1u < cap) tok[n++] = ch;
        }
        if (lx->pos < lx->len && lx->src[lx->pos] == '"') lx->pos++;
        tok[n] = '\0';
        return 1;
    }
    size_t n = 0;
    while (lx->pos < lx->len) {
        char ch = lx->src[lx->pos];
        if ((unsigned char)ch <= 0x20u || ch == '{' || ch == '}' ||
            ch == '(' || ch == ')' || ch == '[' || ch == ']' || ch == '"') {
            break;
        }
        if (ch == '/' && lx->pos + 1u < lx->len &&
            (lx->src[lx->pos + 1u] == '/' || lx->src[lx->pos + 1u] == '*')) {
            break;
        }
        if (n + 1u < cap) tok[n++] = ch;
        lx->pos++;
    }
    tok[n] = '\0';
    return n > 0u;
}

static int lex_peek(map_lex_t *lx, char *tok, size_t cap)
{
    size_t saved_pos = lx->pos;
    int saved_line = lx->line;
    int ok = lex_next(lx, tok, cap, NULL);
    lx->pos = saved_pos;
    lx->line = saved_line;
    return ok;
}

static int lex_expect(map_lex_t *lx, const char *want)
{
    char tok[64];
    return lex_next(lx, tok, sizeof(tok), NULL) && strcmp(tok, want) == 0;
}

static int lex_double(map_lex_t *lx, double *out)
{
    char tok[128];
    if (!lex_next(lx, tok, sizeof(tok), NULL)) return 0;
    char *endp = NULL;
    *out = strtod(tok, &endp);
    return endp && endp != tok && isfinite(*out);
}

typedef enum brush_uv_mode_e {
    UV_QUAKE_STD = 0,
    UV_VALVE_220 = 1,
    UV_BRUSHDEF3 = 2
} brush_uv_mode_t;

typedef struct brush_plane_s {
    double n[3]; /* outward unit normal */
    double d;    /* plane eq: n.x*x + n.y*y + n.z*z + d = 0; inside is <= 0 */
    brush_uv_mode_t uv_mode;
    /* Valve 220: [ux uy uz uOff] [vx vy vz vOff] uScale vScale */
    double u_axis[4];
    double v_axis[4];
    double u_scale;
    double v_scale;
    double rot_deg;
    /* DOOM 3 brushDef3 2x3 matrix: ((xx xy tx) (yx yy ty)) */
    double bp[2][3];
    char material[128];
} brush_plane_t;

static void doom3_compute_axis_base(const double n[3], double texS[3], double texT[3])
{
    double n0 = (fabs(n[0]) < 1e-6) ? 0.0 : n[0];
    double n1 = (fabs(n[1]) < 1e-6) ? 0.0 : n[1];
    double n2 = (fabs(n[2]) < 1e-6) ? 0.0 : n[2];
    double rotY = -atan2(n2, sqrt(n1 * n1 + n0 * n0));
    double rotZ = atan2(n1, n0);
    texS[0] = -sin(rotZ);
    texS[1] =  cos(rotZ);
    texS[2] =  0.0;
    texT[0] = -sin(rotY) * cos(rotZ);
    texT[1] = -sin(rotY) * sin(rotZ);
    texT[2] = -cos(rotY);
}

static void evaluate_plane_uv(const brush_plane_t *pl, const double p[3], float out_uv[2])
{
    if (pl->uv_mode == UV_VALVE_220) {
        double us = (fabs(pl->u_scale) < 1e-6) ? 1.0 : pl->u_scale;
        double vs = (fabs(pl->v_scale) < 1e-6) ? 1.0 : pl->v_scale;
        double u = ((p[0] * pl->u_axis[0] + p[1] * pl->u_axis[1] + p[2] * pl->u_axis[2]) / us + pl->u_axis[3]) / 256.0;
        double v = ((p[0] * pl->v_axis[0] + p[1] * pl->v_axis[1] + p[2] * pl->v_axis[2]) / vs + pl->v_axis[3]) / 256.0;
        out_uv[0] = (float)u;
        out_uv[1] = (float)v;
        return;
    }
    if (pl->uv_mode == UV_BRUSHDEF3) {
        double texS[3], texT[3];
        doom3_compute_axis_base(pl->n, texS, texT);
        double s = p[0] * texS[0] + p[1] * texS[1] + p[2] * texS[2];
        double t = p[0] * texT[0] + p[1] * texT[1] + p[2] * texT[2];
        out_uv[0] = (float)(pl->bp[0][0] * s + pl->bp[0][1] * t + pl->bp[0][2]);
        out_uv[1] = (float)(pl->bp[1][0] * s + pl->bp[1][1] * t + pl->bp[1][2]);
        return;
    }
    /* Quake standard principal axis projection */
    int ax = 0;
    if (fabs(pl->n[1]) > fabs(pl->n[ax])) ax = 1;
    if (fabs(pl->n[2]) > fabs(pl->n[ax])) ax = 2;
    double u0 = (ax == 0) ? p[1] : p[0];
    double v0 = (ax == 2) ? -p[1] : -p[2];
    double rad = pl->rot_deg * (3.14159265358979323846 / 180.0);
    double cs = cos(rad), sn = sin(rad);
    double ur = u0 * cs - v0 * sn;
    double vr = u0 * sn + v0 * cs;
    double us = (fabs(pl->u_scale) < 1e-6) ? 1.0 : pl->u_scale;
    double vs = (fabs(pl->v_scale) < 1e-6) ? 1.0 : pl->v_scale;
    out_uv[0] = (float)((ur / us + pl->u_axis[3]) / 256.0);
    out_uv[1] = (float)((vr / vs + pl->v_axis[3]) / 256.0);
}

#define MAX_WINDING_VERTS 128

static size_t build_clipped_winding(const brush_plane_t *planes, size_t plane_count,
                                    size_t idx, double out_pts[MAX_WINDING_VERTS][3])
{
    const brush_plane_t *pl = &planes[idx];
    /* Orthonormal basis (u, v) on plane idx with (u x v) == pl->n (CCW viewed from outside). */
    int min_ax = 0;
    if (fabs(pl->n[1]) < fabs(pl->n[min_ax])) min_ax = 1;
    if (fabs(pl->n[2]) < fabs(pl->n[min_ax])) min_ax = 2;
    double ref[3] = { 0.0, 0.0, 0.0 };
    ref[min_ax] = 1.0;

    double u[3] = {
        ref[1] * pl->n[2] - ref[2] * pl->n[1],
        ref[2] * pl->n[0] - ref[0] * pl->n[2],
        ref[0] * pl->n[1] - ref[1] * pl->n[0]
    };
    double ulen = sqrt(u[0] * u[0] + u[1] * u[1] + u[2] * u[2]);
    if (ulen < 1e-12) return 0;
    u[0] /= ulen; u[1] /= ulen; u[2] /= ulen;

    /* v = n x u so u x v = u x (n x u) = n */
    double v[3] = {
        pl->n[1] * u[2] - pl->n[2] * u[1],
        pl->n[2] * u[0] - pl->n[0] * u[2],
        pl->n[0] * u[1] - pl->n[1] * u[0]
    };

    double org[3] = { -pl->d * pl->n[0], -pl->d * pl->n[1], -pl->d * pl->n[2] };
    const double EXT = 262144.0;

    double poly[MAX_WINDING_VERTS][3];
    size_t n = 4u;
    for (int k = 0; k < 3; k++) {
        poly[0][k] = org[k] - EXT * u[k] - EXT * v[k];
        poly[1][k] = org[k] + EXT * u[k] - EXT * v[k];
        poly[2][k] = org[k] + EXT * u[k] + EXT * v[k];
        poly[3][k] = org[k] - EXT * u[k] + EXT * v[k];
    }

    /* Clip against all other brush half-spaces: n_j . x + d_j <= 0. */
    const double EPS = 1e-4;
    for (size_t j = 0; j < plane_count && n >= 3u; j++) {
        if (j == idx) continue;
        const brush_plane_t *cut = &planes[j];
        /* Skip exact duplicate coplanar half-spaces if already processed earlier. */
        double dot_n = pl->n[0] * cut->n[0] + pl->n[1] * cut->n[1] + pl->n[2] * cut->n[2];
        if (dot_n > 0.999999 && fabs(pl->d - cut->d) < 1e-3) {
            if (j < idx) return 0;
            continue;
        }

        double dists[MAX_WINDING_VERTS];
        int sides[MAX_WINDING_VERTS];
        int any_in = 0, any_out = 0;
        for (size_t i = 0; i < n; i++) {
            double dist = cut->n[0] * poly[i][0] + cut->n[1] * poly[i][1] + cut->n[2] * poly[i][2] + cut->d;
            dists[i] = dist;
            if (dist > EPS) { sides[i] = 1; any_out = 1; }
            else if (dist < -EPS) { sides[i] = -1; any_in = 1; }
            else { sides[i] = 0; }
        }
        if (!any_out) continue;
        if (!any_in) return 0;

        double next_poly[MAX_WINDING_VERTS][3];
        size_t next_n = 0;
        for (size_t i = 0; i < n; i++) {
            size_t ip = (i + 1u) % n;
            if (sides[i] <= 0 && next_n < MAX_WINDING_VERTS) {
                memcpy(next_poly[next_n++], poly[i], sizeof(double) * 3u);
            }
            if ((sides[i] < 0 && sides[ip] > 0) || (sides[i] > 0 && sides[ip] < 0)) {
                double t = dists[i] / (dists[i] - dists[ip]);
                if (next_n < MAX_WINDING_VERTS) {
                    for (int k = 0; k < 3; k++) {
                        next_poly[next_n][k] = poly[i][k] + t * (poly[ip][k] - poly[i][k]);
                    }
                    next_n++;
                }
            }
        }
        n = next_n;
        memcpy(poly, next_poly, n * sizeof(double) * 3u);
    }

    /* Weld near-coincident corners. */
    size_t out_n = 0;
    for (size_t i = 0; i < n; i++) {
        const double *prev = (out_n > 0) ? out_pts[out_n - 1u] : poly[n - 1u];
        double dx = poly[i][0] - prev[0];
        double dy = poly[i][1] - prev[1];
        double dz = poly[i][2] - prev[2];
        if (dx * dx + dy * dy + dz * dz < 1e-6) continue;
        memcpy(out_pts[out_n++], poly[i], sizeof(double) * 3u);
    }
    if (out_n < 3u) return 0;

    double area2 = 0.0;
    for (size_t i = 1u; i + 1u < out_n; i++) {
        double ax = out_pts[i][0] - out_pts[0][0];
        double ay = out_pts[i][1] - out_pts[0][1];
        double az = out_pts[i][2] - out_pts[0][2];
        double bx = out_pts[i + 1u][0] - out_pts[0][0];
        double by = out_pts[i + 1u][1] - out_pts[0][1];
        double bz = out_pts[i + 1u][2] - out_pts[0][2];
        double cx = ay * bz - az * by;
        double cy = az * bx - ax * bz;
        double cz = ax * by - ay * bx;
        area2 += sqrt(cx * cx + cy * cy + cz * cz);
    }
    return (area2 >= 1e-2) ? out_n : 0u;
}

static int parse_brush_sides(map_lex_t *lx, brush_plane_t **out_planes, size_t *out_count)
{
    *out_planes = NULL;
    *out_count = 0;
    size_t cap = 16u, cnt = 0u;
    brush_plane_t *planes = (brush_plane_t *)calloc(cap, sizeof(brush_plane_t));
    if (!planes) return 0;

    char peek[128];
    if (!lex_peek(lx, peek, sizeof(peek))) { free(planes); return 0; }

    if (strcmp(peek, "brushDef3") == 0 || strcmp(peek, "brushDef2") == 0 || strcmp(peek, "brushDef") == 0) {
        int is_bd3 = (strcmp(peek, "brushDef3") == 0);
        lex_next(lx, peek, sizeof(peek), NULL);
        if (!lex_expect(lx, "{")) { free(planes); return 0; }

        while (lex_peek(lx, peek, sizeof(peek))) {
            if (strcmp(peek, "}") == 0) {
                lex_next(lx, peek, sizeof(peek), NULL);
                break;
            }
            if (cnt == cap) {
                cap *= 2u;
                brush_plane_t *np = (brush_plane_t *)realloc(planes, cap * sizeof(brush_plane_t));
                if (!np) { free(planes); return 0; }
                planes = np;
            }
            brush_plane_t *pl = &planes[cnt];
            memset(pl, 0, sizeof(*pl));
            pl->uv_mode = UV_BRUSHDEF3;

            if (is_bd3) {
                /* ( nx ny nz d ) */
                if (!lex_expect(lx, "(")) { free(planes); return 0; }
                if (!lex_double(lx, &pl->n[0]) || !lex_double(lx, &pl->n[1]) ||
                    !lex_double(lx, &pl->n[2]) || !lex_double(lx, &pl->d) ||
                    !lex_expect(lx, ")")) {
                    free(planes);
                    return 0;
                }
                double nlen = sqrt(pl->n[0] * pl->n[0] + pl->n[1] * pl->n[1] + pl->n[2] * pl->n[2]);
                if (nlen < 1e-12) { free(planes); return 0; }
                pl->n[0] /= nlen; pl->n[1] /= nlen; pl->n[2] /= nlen; pl->d /= nlen;
            } else {
                /* 3-point brushDef / brushDef2 */
                double pts[3][3];
                for (int p = 0; p < 3; p++) {
                    if (!lex_expect(lx, "(") || !lex_double(lx, &pts[p][0]) ||
                        !lex_double(lx, &pts[p][1]) || !lex_double(lx, &pts[p][2]) ||
                        !lex_expect(lx, ")")) {
                        free(planes);
                        return 0;
                    }
                }
                double ux = pts[2][0] - pts[0][0], uy = pts[2][1] - pts[0][1], uz = pts[2][2] - pts[0][2];
                double vx = pts[1][0] - pts[0][0], vy = pts[1][1] - pts[0][1], vz = pts[1][2] - pts[0][2];
                pl->n[0] = uy * vz - uz * vy;
                pl->n[1] = uz * vx - ux * vz;
                pl->n[2] = ux * vy - uy * vx;
                double nlen = sqrt(pl->n[0] * pl->n[0] + pl->n[1] * pl->n[1] + pl->n[2] * pl->n[2]);
                if (nlen < 1e-12) { free(planes); return 0; }
                pl->n[0] /= nlen; pl->n[1] /= nlen; pl->n[2] /= nlen;
                pl->d = -(pl->n[0] * pts[0][0] + pl->n[1] * pts[0][1] + pl->n[2] * pts[0][2]);
            }

            /* ( ( xx xy tx ) ( yx yy ty ) ) "material" [detail 0 0] */
            if (!lex_expect(lx, "(") || !lex_expect(lx, "(") ||
                !lex_double(lx, &pl->bp[0][0]) || !lex_double(lx, &pl->bp[0][1]) || !lex_double(lx, &pl->bp[0][2]) ||
                !lex_expect(lx, ")") || !lex_expect(lx, "(") ||
                !lex_double(lx, &pl->bp[1][0]) || !lex_double(lx, &pl->bp[1][1]) || !lex_double(lx, &pl->bp[1][2]) ||
                !lex_expect(lx, ")") || !lex_expect(lx, ")")) {
                free(planes);
                return 0;
            }
            if (!lex_next(lx, pl->material, sizeof(pl->material), NULL)) {
                free(planes);
                return 0;
            }
            lex_skip_rest_of_line(lx);
            cnt++;
        }
        /* Closing '}' of outer brush block */
        if (!lex_expect(lx, "}")) { free(planes); return 0; }
        *out_planes = planes;
        *out_count = cnt;
        return 1;
    }

    if (strcmp(peek, "patchDef2") == 0 || strcmp(peek, "patchDef3") == 0) {
        /* Skip DOOM 3 Bezier patch blocks gracefully cleanly to balanced '}'. */
        int depth = 1;
        while (depth > 0 && lex_next(lx, peek, sizeof(peek), NULL)) {
            if (strcmp(peek, "{") == 0) depth++;
            else if (strcmp(peek, "}") == 0) depth--;
        }
        free(planes);
        *out_count = 0;
        return 1;
    }

    /* Quake Standard or TrenchBroom Valve 220 brush */
    while (lex_peek(lx, peek, sizeof(peek))) {
        if (strcmp(peek, "}") == 0) {
            lex_next(lx, peek, sizeof(peek), NULL);
            break;
        }
        if (cnt == cap) {
            cap *= 2u;
            brush_plane_t *np = (brush_plane_t *)realloc(planes, cap * sizeof(brush_plane_t));
            if (!np) { free(planes); return 0; }
            planes = np;
        }
        brush_plane_t *pl = &planes[cnt];
        memset(pl, 0, sizeof(*pl));

        double pts[3][3];
        for (int p = 0; p < 3; p++) {
            if (!lex_expect(lx, "(") || !lex_double(lx, &pts[p][0]) ||
                !lex_double(lx, &pts[p][1]) || !lex_double(lx, &pts[p][2]) ||
                !lex_expect(lx, ")")) {
                free(planes);
                return 0;
            }
        }
        /* Quake / Valve 220 clockwise-from-outside points -> outward n = normalize((p3 - p1) x (p2 - p1)). */
        double ux = pts[2][0] - pts[0][0], uy = pts[2][1] - pts[0][1], uz = pts[2][2] - pts[0][2];
        double vx = pts[1][0] - pts[0][0], vy = pts[1][1] - pts[0][1], vz = pts[1][2] - pts[0][2];
        pl->n[0] = uy * vz - uz * vy;
        pl->n[1] = uz * vx - ux * vz;
        pl->n[2] = ux * vy - uy * vx;
        double nlen = sqrt(pl->n[0] * pl->n[0] + pl->n[1] * pl->n[1] + pl->n[2] * pl->n[2]);
        if (nlen < 1e-12) { free(planes); return 0; }
        pl->n[0] /= nlen; pl->n[1] /= nlen; pl->n[2] /= nlen;
        pl->d = -(pl->n[0] * pts[0][0] + pl->n[1] * pts[0][1] + pl->n[2] * pts[0][2]);

        if (!lex_next(lx, pl->material, sizeof(pl->material), NULL)) {
            free(planes);
            return 0;
        }
        if (!lex_peek(lx, peek, sizeof(peek))) { free(planes); return 0; }
        if (strcmp(peek, "[") == 0) {
            pl->uv_mode = UV_VALVE_220;
            if (!lex_expect(lx, "[") || !lex_double(lx, &pl->u_axis[0]) || !lex_double(lx, &pl->u_axis[1]) ||
                !lex_double(lx, &pl->u_axis[2]) || !lex_double(lx, &pl->u_axis[3]) || !lex_expect(lx, "]") ||
                !lex_expect(lx, "[") || !lex_double(lx, &pl->v_axis[0]) || !lex_double(lx, &pl->v_axis[1]) ||
                !lex_double(lx, &pl->v_axis[2]) || !lex_double(lx, &pl->v_axis[3]) || !lex_expect(lx, "]") ||
                !lex_double(lx, &pl->rot_deg) || !lex_double(lx, &pl->u_scale) || !lex_double(lx, &pl->v_scale)) {
                free(planes);
                return 0;
            }
        } else {
            pl->uv_mode = UV_QUAKE_STD;
            if (!lex_double(lx, &pl->u_axis[3]) || !lex_double(lx, &pl->v_axis[3]) ||
                !lex_double(lx, &pl->rot_deg) || !lex_double(lx, &pl->u_scale) || !lex_double(lx, &pl->v_scale)) {
                free(planes);
                return 0;
            }
        }
        lex_skip_rest_of_line(lx);
        cnt++;
    }

    *out_planes = planes;
    *out_count = cnt;
    return 1;
}

typedef struct kv_pair_s {
    char key[64];
    char val[256];
} kv_pair_t;

static const char *kv_find(const kv_pair_t *kvs, size_t n, const char *key)
{
    for (size_t i = 0; i < n; i++) {
        if (_stricmp(kvs[i].key, key) == 0) return kvs[i].val;
    }
    return NULL;
}

int world_parse_map_file(const char *path, world_scene_t *scene, df_diag_list_t *diags)
{
    uint8_t *raw = NULL;
    size_t raw_len = 0;
    if (!w_read_file(path, &raw, &raw_len) || raw_len == 0u) {
        free(raw);
        df_diag_add(diags, 3, DF_SEV_ERROR, "WORLD_MAP_READ_FAILED", path ? path : "", 0,
                    "Could not read input .map file.");
        return 0;
    }

    map_lex_t lx = { (const char *)raw, raw_len, 0u, 1 };
    char tok[256];

    /* Optional DOOM 3 'Version 2' or Quake4 'Version 3' header */
    if (lex_peek(&lx, tok, sizeof(tok)) && _stricmp(tok, "Version") == 0) {
        lex_next(&lx, tok, sizeof(tok), NULL);
        lex_next(&lx, tok, sizeof(tok), NULL);
    }

    while (lex_next(&lx, tok, sizeof(tok), NULL)) {
        if (strcmp(tok, "{") != 0) {
            free(raw);
            df_diag_add(diags, 3, DF_SEV_ERROR, "WORLD_MAP_SYNTAX", path, lx.line,
                        "Expected '{' starting entity block in .map file.");
            return 0;
        }

        kv_pair_t kvs[64];
        size_t kv_count = 0;
        float ent_bmin[3] = { 1e30f, 1e30f, 1e30f };
        float ent_bmax[3] = { -1e30f, -1e30f, -1e30f };
        int ent_has_brush = 0;

        /* Collect brushes first so entity classname can redirect func_portal / volume_flight / sound_zone. */
        brush_plane_t **ent_brushes = NULL;
        size_t *ent_brush_lens = NULL;
        size_t ent_brush_count = 0, ent_brush_cap = 0;

        while (lex_peek(&lx, tok, sizeof(tok))) {
            if (strcmp(tok, "}") == 0) {
                lex_next(&lx, tok, sizeof(tok), NULL);
                break;
            }
            if (strcmp(tok, "{") == 0) {
                lex_next(&lx, tok, sizeof(tok), NULL);
                brush_plane_t *planes = NULL;
                size_t pcnt = 0;
                if (!parse_brush_sides(&lx, &planes, &pcnt)) {
                    for (size_t b = 0; b < ent_brush_count; b++) free(ent_brushes[b]);
                    free(ent_brushes); free(ent_brush_lens); free(raw);
                    df_diag_add(diags, 3, DF_SEV_ERROR, "WORLD_MAP_BRUSH_SYNTAX", path, lx.line,
                                "Malformed brush plane definition in .map file.");
                    return 0;
                }
                if (pcnt >= 4u) {
                    if (ent_brush_count == ent_brush_cap) {
                        size_t next = ent_brush_cap ? ent_brush_cap * 2u : 16u;
                        brush_plane_t **nb = (brush_plane_t **)realloc(ent_brushes, next * sizeof(*nb));
                        size_t *nl = (size_t *)realloc(ent_brush_lens, next * sizeof(*nl));
                        if (!nb || !nl) { free(planes); free(nb); free(nl); free(raw); return 0; }
                        ent_brushes = nb;
                        ent_brush_lens = nl;
                        ent_brush_cap = next;
                    }
                    ent_brushes[ent_brush_count] = planes;
                    ent_brush_lens[ent_brush_count] = pcnt;
                    ent_brush_count++;
                } else {
                    free(planes);
                }
            } else {
                char k[256], v[256];
                if (!lex_next(&lx, k, sizeof(k), NULL) || !lex_next(&lx, v, sizeof(v), NULL)) {
                    for (size_t b = 0; b < ent_brush_count; b++) free(ent_brushes[b]);
                    free(ent_brushes); free(ent_brush_lens); free(raw);
                    df_diag_add(diags, 3, DF_SEV_ERROR, "WORLD_MAP_KV_SYNTAX", path, lx.line,
                                "Malformed entity key-value pair in .map file.");
                    return 0;
                }
                if (kv_count < 64u) {
                    strncpy_s(kvs[kv_count].key, sizeof(kvs[kv_count].key), k, _TRUNCATE);
                    strncpy_s(kvs[kv_count].val, sizeof(kvs[kv_count].val), v, _TRUNCATE);
                    kv_count++;
                }
            }
        }

        const char *cls = kv_find(kvs, kv_count, "classname");
        if (!cls) cls = "worldspawn";
        int ent_is_flight = (_stricmp(cls, "volume_flight") == 0 || _stricmp(cls, "func_flight") == 0);
        int ent_is_portal = (_stricmp(cls, "func_portal") == 0 || _stricmp(cls, "info_portal") == 0 ||
                             _stricmp(cls, "snap_portal") == 0);
        int ent_is_zone = (_stricmp(cls, "trigger_sound_zone") == 0 || _stricmp(cls, "info_sound_zone") == 0 ||
                           _stricmp(cls, "func_sound_zone") == 0);
        int ent_is_clip = (_stricmp(cls, "func_clip") == 0 || _stricmp(cls, "func_playerclip") == 0 ||
                           _stricmp(cls, "func_monsterclip") == 0);

        /* CSG-intersect each convex brush into polygon windings and triangles. */
        for (size_t b = 0; b < ent_brush_count; b++) {
            const brush_plane_t *planes = ent_brushes[b];
            size_t pcnt = ent_brush_lens[b];

            /* Check brush-level tool semantics (if any face is clip/flight/portal). */
            int brush_clip = ent_is_clip;
            int brush_flight = ent_is_flight;
            int brush_portal = ent_is_portal;
            for (size_t i = 0; i < pcnt; i++) {
                int er = 1, fl = 0, po = 0;
                uint32_t cm = 1u;
                world_classify_material(planes[i].material, &er, &cm, &fl, &po);
                if (!er && cm == DF_BCM_CONTENTS_ACTORCLIP) brush_clip = 1;
                if (fl) brush_flight = 1;
                if (po) brush_portal = 1;
            }

            float bmin[3] = { 1e30f, 1e30f, 1e30f };
            float bmax[3] = { -1e30f, -1e30f, -1e30f };
            int brush_any_pts = 0;

            for (size_t i = 0; i < pcnt; i++) {
                double wpts[MAX_WINDING_VERTS][3];
                size_t wn = build_clipped_winding(planes, pcnt, i, wpts);
                if (wn < 3u) continue;

                for (size_t k = 0; k < wn; k++) {
                    for (int a = 0; a < 3; a++) {
                        float fv = (float)wpts[k][a];
                        if (fv < bmin[a]) bmin[a] = fv;
                        if (fv > bmax[a]) bmax[a] = fv;
                        if (fv < ent_bmin[a]) ent_bmin[a] = fv;
                        if (fv > ent_bmax[a]) ent_bmax[a] = fv;
                    }
                    brush_any_pts = 1;
                    ent_has_brush = 1;
                }

                if (brush_flight || brush_portal || ent_is_zone) continue;

                int emit_render = 1, fl = 0, po = 0;
                uint32_t contents = DF_BCM_CONTENTS_SOLID;
                world_classify_material(planes[i].material, &emit_render, &contents, &fl, &po);
                if (brush_clip) {
                    emit_render = 0;
                    contents = DF_BCM_CONTENTS_ACTORCLIP;
                }
                if (!emit_render && contents == 0u) continue;

                for (size_t k = 1u; k + 1u < wn; k++) {
                    world_tri_t tri;
                    memset(&tri, 0, sizeof(tri));
                    const double *p0 = wpts[0];
                    const double *p1 = wpts[k];
                    const double *p2 = wpts[k + 1u];
                    for (int a = 0; a < 3; a++) {
                        tri.v[0][a] = (float)p0[a];
                        tri.v[1][a] = (float)p1[a];
                        tri.v[2][a] = (float)p2[a];
                        tri.n[0][a] = (float)planes[i].n[a];
                        tri.n[1][a] = (float)planes[i].n[a];
                        tri.n[2][a] = (float)planes[i].n[a];
                    }
                    evaluate_plane_uv(&planes[i], p0, tri.uv[0]);
                    evaluate_plane_uv(&planes[i], p1, tri.uv[1]);
                    evaluate_plane_uv(&planes[i], p2, tri.uv[2]);
                    tri.contents = contents;
                    tri.emit_render = emit_render;
                    strncpy_s(tri.material, sizeof(tri.material), planes[i].material, _TRUNCATE);
                    world_scene_add_tri(scene, &tri);
                }
            }

            if (brush_any_pts && brush_flight && !ent_is_flight) {
                float fb[6] = { bmin[0], bmin[1], bmin[2], bmax[0], bmax[1], bmax[2] };
                world_scene_add_flight(scene, fb);
            }
            if (brush_any_pts && brush_portal && !ent_is_portal) {
                df_world_portal_t p;
                p.bounds[0] = bmin[0]; p.bounds[1] = bmin[1]; p.bounds[2] = bmin[2];
                p.bounds[3] = bmax[0]; p.bounds[4] = bmax[1]; p.bounds[5] = bmax[2];
                p.clear_width = 384.0f;
                world_scene_add_portal(scene, &p);
            }
            free(ent_brushes[b]);
        }
        free(ent_brushes);
        free(ent_brush_lens);

        if (ent_has_brush && ent_is_flight) {
            float fb[6] = { ent_bmin[0], ent_bmin[1], ent_bmin[2], ent_bmax[0], ent_bmax[1], ent_bmax[2] };
            world_scene_add_flight(scene, fb);
        } else if (ent_has_brush && ent_is_zone) {
            df_world_sound_zone_t z;
            z.bounds[0] = ent_bmin[0]; z.bounds[1] = ent_bmin[1]; z.bounds[2] = ent_bmin[2];
            z.bounds[3] = ent_bmax[0]; z.bounds[4] = ent_bmax[1]; z.bounds[5] = ent_bmax[2];
            const char *slot_s = kv_find(kvs, kv_count, "slot");
            z.environment_slot = (uint16_t)(slot_s ? atoi(slot_s) : 1);
            world_scene_add_zone(scene, &z);
        } else if (ent_is_portal) {
            df_world_portal_t p;
            memset(&p, 0, sizeof(p));
            p.clear_width = 384.0f;
            if (ent_has_brush) {
                p.bounds[0] = ent_bmin[0]; p.bounds[1] = ent_bmin[1]; p.bounds[2] = ent_bmin[2];
                p.bounds[3] = ent_bmax[0]; p.bounds[4] = ent_bmax[1]; p.bounds[5] = ent_bmax[2];
            } else {
                const char *org_s = kv_find(kvs, kv_count, "origin");
                float ox = 0.0f, oy = 0.0f, oz = 0.0f;
                if (org_s) sscanf_s(org_s, "%f %f %f", &ox, &oy, &oz);
                p.bounds[0] = ox; p.bounds[1] = oy - 256.0f; p.bounds[2] = oz;
                p.bounds[3] = ox; p.bounds[4] = oy + 256.0f; p.bounds[5] = oz + 256.0f;
            }
            world_scene_add_portal(scene, &p);
        } else if (_stricmp(cls, "light") == 0) {
            df_world_light_t lt;
            memset(&lt, 0, sizeof(lt));
            lt.kind = 0;
            lt.color_rgb[0] = 1.0f; lt.color_rgb[1] = 0.95f; lt.color_rgb[2] = 0.85f;
            lt.radius = 400.0f;
            const char *org_s = kv_find(kvs, kv_count, "origin");
            if (org_s) sscanf_s(org_s, "%f %f %f", &lt.pos_or_dir[0], &lt.pos_or_dir[1], &lt.pos_or_dir[2]);
            const char *col_s = kv_find(kvs, kv_count, "_color");
            if (!col_s) col_s = kv_find(kvs, kv_count, "color");
            if (col_s) sscanf_s(col_s, "%f %f %f", &lt.color_rgb[0], &lt.color_rgb[1], &lt.color_rgb[2]);
            const char *rad_s = kv_find(kvs, kv_count, "light");
            if (!rad_s) rad_s = kv_find(kvs, kv_count, "radius");
            if (rad_s) {
                float r = (float)atof(rad_s);
                if (r > 1.0f) lt.radius = r;
            }
            world_scene_add_light(scene, &lt);
        }
    }

    free(raw);
    if (scene->tri_count == 0u) {
        df_diag_add(diags, 3, DF_SEV_ERROR, "WORLD_MAP_EMPTY", path, 0,
                    "Parsed .map file produced zero collision or render triangles.");
        return 0;
    }
    world_scene_compute_bounds(scene);
    return 1;
}
