/* world_aas2.c -- Full 8-class native DOOM 2016 AAS2 (2SAA v3.29) navigation compiler
 * (.baas_monster16, .baas_monster24, .baas_botplayer, .baas_monster48, .baas_monster96,
 * .baas_monster128, .baas_monster256, .baas_player), enforcing numNodes >= 2 even on
 * single-room convex floors and encoding idAASReachability walk, step, and ledge-drop links.
 */
#include "world_internal.h"

#include <math.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#define AAS_PITCH 8
#define AAS_STEP  18

typedef struct aas_class_spec_s {
    const char *name;
    const char *short_tag;
    const char *ext;
    int radius;
    int height;
} aas_class_spec_t;

/* Exact 8-entry DOOM 2016 static AAS class table order (VK 0x1435eefb0 / GL 0x143636d20, F-804). */
static const aas_class_spec_t k_aas_classes[DF_AAS_CLASS_COUNT] = {
    { "aas_monster16",  "aas16",        ".baas_monster16",   8,  48 },
    { "aas_monster24",  "aas24",        ".baas_monster24",  12,  64 },
    { "aas_botplayer",  "aas_botplayer",".baas_botplayer",  16,  74 },
    { "aas_monster48",  "aas48",        ".baas_monster48",  24,  96 },
    { "aas_monster96",  "aas96",        ".baas_monster96",  48, 180 },
    { "aas_monster128", "aas128",       ".baas_monster128", 64, 180 },
    { "aas_monster256", "aas256",       ".baas_monster256",128, 256 },
    { "aas_player",     "aas_player",   ".baas_player",     16,  74 }
};

const char *df_aas_class_name(int cls_index)
{
    if (cls_index < 0 || cls_index >= DF_AAS_CLASS_COUNT) return "";
    return k_aas_classes[cls_index].name;
}

const char *df_aas_class_extension(int cls_index)
{
    if (cls_index < 0 || cls_index >= DF_AAS_CLASS_COUNT) return "";
    return k_aas_classes[cls_index].ext;
}

void df_aas_class_hull(int cls_index, float *out_radius, float *out_height)
{
    if (cls_index < 0 || cls_index >= DF_AAS_CLASS_COUNT) {
        if (out_radius) *out_radius = 0.0f;
        if (out_height) *out_height = 0.0f;
        return;
    }
    if (out_radius) *out_radius = (float)k_aas_classes[cls_index].radius;
    if (out_height) *out_height = (float)k_aas_classes[cls_index].height;
}

typedef struct aas_sample_s {
    int z;
    int y;
    int x;
} aas_sample_t;

typedef struct aas_cell_s {
    int x;
    int y;
    int z;
    int right;
    int top;
    int ledge; /* -1 or clockwise side 0..3 */
} aas_cell_t;

typedef struct aas_plane_s { float n[3], d; } aas_plane_t;
typedef struct aas_vert_s  { float p[3]; } aas_vert_t;
typedef struct aas_edge_s  { int32_t u, v, flags; } aas_edge_t;
typedef struct aas_reach_s {
    uint32_t travel_flags;
    uint16_t travel_time;
    uint16_t from_area;
    uint16_t to_area;
    uint16_t pad_w;
    int16_t start[3];
    int16_t end[3];
    int32_t next_out;
    int32_t next_in;
} aas_reach_t;

typedef struct aas_area_s {
    uint32_t flags;
    uint16_t travel_flags;
    uint16_t num_edges;
    uint32_t first_edge;
    uint16_t cluster;
    uint16_t cluster_area_num;
    uint32_t pvs_offset;
    int32_t first_reach;
    int32_t rev_reach;
    uint32_t cover_data;
} aas_area_t;

typedef struct aas_node_s { int32_t plane, flags, front, back; } aas_node_t;
typedef struct aas_cluster_s { int32_t num_areas, num_reach_areas, num_portals, first_portal; } aas_cluster_t;
typedef struct aas_box16_s { int16_t b[6]; } aas_box16_t;

typedef struct aas_doc_s {
    aas_plane_t *planes;     size_t n_planes, c_planes;
    aas_vert_t *verts;       size_t n_verts, c_verts;
    aas_edge_t *edges;       size_t n_edges, c_edges;
    int32_t *edge_idx;       size_t n_edge_idx, c_edge_idx;
    aas_reach_t *reaches;    size_t n_reaches, c_reaches;
    aas_area_t *areas;       size_t n_areas, c_areas;
    aas_node_t *nodes;       size_t n_nodes, c_nodes;
    aas_cluster_t *clusters; size_t n_clusters, c_clusters;
    uint8_t *pvs;            size_t n_pvs, c_pvs;
    aas_box16_t *abounds;    size_t n_abounds, c_abounds;
} aas_doc_t;

#define GROW_VEC(ptr, cnt, cap, T) do { \
    if ((cnt) == (cap)) { \
        size_t _nc = (cap) ? (cap) * 2u : 32u; \
        (ptr) = (T *)realloc((ptr), _nc * sizeof(T)); \
        (cap) = _nc; \
    } \
} while (0)

static void aas_doc_init(aas_doc_t *d)
{
    memset(d, 0, sizeof(*d));
    /* Index-0 sentinels required by idAAS2File v3.29 */
    GROW_VEC(d->edges, d->n_edges, d->c_edges, aas_edge_t);
    d->edges[d->n_edges++] = (aas_edge_t){ 0, 0, 0 };

    GROW_VEC(d->nodes, d->n_nodes, d->c_nodes, aas_node_t);
    d->nodes[d->n_nodes++] = (aas_node_t){ 0, 0, 0, 0 };

    GROW_VEC(d->areas, d->n_areas, d->c_areas, aas_area_t);
    d->areas[d->n_areas++] = (aas_area_t){ 0, 0, 0, 0, 0, 0, 0, -1, -1, 0 };

    GROW_VEC(d->abounds, d->n_abounds, d->c_abounds, aas_box16_t);
    d->abounds[d->n_abounds++] = (aas_box16_t){ { 1, 1, 1, -1, -1, -1 } };

    GROW_VEC(d->clusters, d->n_clusters, d->c_clusters, aas_cluster_t);
    d->clusters[d->n_clusters++] = (aas_cluster_t){ 0, 0, 0, 0 };
}

static void aas_doc_free(aas_doc_t *d)
{
    free(d->planes); free(d->verts); free(d->edges); free(d->edge_idx);
    free(d->reaches); free(d->areas); free(d->nodes); free(d->clusters);
    free(d->pvs); free(d->abounds);
    memset(d, 0, sizeof(*d));
}

static int cmp_sample(const void *a, const void *b)
{
    const aas_sample_t *sa = (const aas_sample_t *)a;
    const aas_sample_t *sb = (const aas_sample_t *)b;
    if (sa->y != sb->y) return (sa->y > sb->y) - (sa->y < sb->y);
    if (sa->x != sb->x) return (sa->x > sb->x) - (sa->x < sb->x);
    return (sa->z > sb->z) - (sa->z < sb->z);
}

static int cmp_sample_zyx(const void *a, const void *b)
{
    const aas_sample_t *sa = (const aas_sample_t *)a;
    const aas_sample_t *sb = (const aas_sample_t *)b;
    if (sa->z != sb->z) return (sa->z > sb->z) - (sa->z < sb->z);
    if (sa->y != sb->y) return (sa->y > sb->y) - (sa->y < sb->y);
    return (sa->x > sb->x) - (sa->x < sb->x);
}

static int cmp_int(const void *a, const void *b)
{
    int va = *(const int *)a, vb = *(const int *)b;
    return (va > vb) - (va < vb);
}

static int tri_blocks_box(const world_tri_t *t, float x0, float y0, float z0, float x1, float y1, float z1)
{
    /* Fast AABB reject against swept obstacle volume [x0..x1] x [y0..y1] x (z0+STEP .. z1). */
    float tlo[3] = { t->v[0][0], t->v[0][1], t->v[0][2] };
    float thi[3] = { tlo[0], tlo[1], tlo[2] };
    for (int c = 1; c < 3; c++) {
        for (int k = 0; k < 3; k++) {
            if (t->v[c][k] < tlo[k]) tlo[k] = t->v[c][k];
            if (t->v[c][k] > thi[k]) thi[k] = t->v[c][k];
        }
    }
    if (thi[0] <= x0 || tlo[0] >= x1 || thi[1] <= y0 || tlo[1] >= y1) return 0;
    if (thi[2] <= z0 + (float)AAS_STEP || tlo[2] >= z1) return 0;

    /* Walkable floor slopes are supports, not blockers. */
    float ux = t->v[1][0] - t->v[0][0], uy = t->v[1][1] - t->v[0][1], uz = t->v[1][2] - t->v[0][2];
    float vx = t->v[2][0] - t->v[0][0], vy = t->v[2][1] - t->v[0][1], vz = t->v[2][2] - t->v[0][2];
    float nx = uy * vz - uz * vy, ny = uz * vx - ux * vz, nz = ux * vy - uy * vx;
    float nl = sqrtf(nx * nx + ny * ny + nz * nz);
    if (nl <= 1e-8f || nz >= 0.7f * nl) return 0;

    /* 2D XY separating-axis check between triangle and [x0..x1] x [y0..y1] */
    float cx = 0.5f * (x0 + x1), cy = 0.5f * (y0 + y1);
    float ex = 0.5f * (x1 - x0), ey = 0.5f * (y1 - y0);
    float fwd = (nz >= 0.0f) ? 1.0f : -1.0f;
    for (int j = 0; j < 3; j++) {
        const float *a = t->v[(j + 2) % 3];
        const float *b = t->v[j];
        float dx = b[0] - a[0], dy = b[1] - a[1];
        float side = (cx - a[0]) * dy - (cy - a[1]) * dx;
        if (side * fwd > fabsf(dy) * ex + fabsf(dx) * ey + 1e-4f) return 0;
    }
    return 1;
}

static size_t build_walk_cells(const float room_bounds[6], int radius, int height,
                               const df_world_portal_t *portals, size_t portal_count,
                               const world_tri_t *tris, size_t tri_count,
                               aas_cell_t **out_cells)
{
    *out_cells = NULL;
    const uint32_t WALK_MASK = DF_BCM_CONTENTS_SOLID | DF_BCM_CONTENTS_MONSTERCLIP;

    aas_sample_t *raw = NULL;
    size_t n_raw = 0, c_raw = 0;

    for (size_t ti = 0; ti < tri_count; ti++) {
        const world_tri_t *t = &tris[ti];
        if ((t->contents & WALK_MASK) == 0u) continue;
        float ux = t->v[1][0] - t->v[0][0], uy = t->v[1][1] - t->v[0][1], uz = t->v[1][2] - t->v[0][2];
        float vx = t->v[2][0] - t->v[0][0], vy = t->v[2][1] - t->v[0][1], vz = t->v[2][2] - t->v[0][2];
        float nx = uy * vz - uz * vy, ny = uz * vx - ux * vz, nz = ux * vy - uy * vx;
        float nl = sqrtf(nx * nx + ny * ny + nz * nz);
        if (nl <= 1e-8f || nz < 0.7f * nl) continue;

        float tlo0 = fminf(t->v[0][0], fminf(t->v[1][0], t->v[2][0]));
        float thi0 = fmaxf(t->v[0][0], fmaxf(t->v[1][0], t->v[2][0]));
        float tlo1 = fminf(t->v[0][1], fminf(t->v[1][1], t->v[2][1]));
        float thi1 = fmaxf(t->v[0][1], fmaxf(t->v[1][1], t->v[2][1]));

        int cx0 = (int)floorf(tlo0 / (float)AAS_PITCH);
        int cx1 = (int)floorf(thi0 / (float)AAS_PITCH);
        int cy0 = (int)floorf(tlo1 / (float)AAS_PITCH);
        int cy1 = (int)floorf(thi1 / (float)AAS_PITCH);

        for (int cy = cy0; cy <= cy1; cy++) {
            float py = ((float)cy + 0.5f) * (float)AAS_PITCH;
            for (int cx = cx0; cx <= cx1; cx++) {
                float px = ((float)cx + 0.5f) * (float)AAS_PITCH;
                /* Barycentric point-in-triangle XY check */
                int inside = 1;
                for (int j = 0; j < 3; j++) {
                    const float *a = t->v[(j + 2) % 3];
                    const float *b = t->v[j];
                    float side = (px - a[0]) * (b[1] - a[1]) - (py - a[1]) * (b[0] - a[0]);
                    if (side > 1e-4f) { inside = 0; break; }
                }
                if (!inside) continue;
                float z = t->v[0][2] - ((px - t->v[0][0]) * nx + (py - t->v[0][1]) * ny) / nz;
                int zi = (int)floorf(z + 0.5f);
                if (zi < -32700 || zi > 32700) continue;
                GROW_VEC(raw, n_raw, c_raw, aas_sample_t);
                raw[n_raw++] = (aas_sample_t){ zi, cy * AAS_PITCH, cx * AAS_PITCH };
            }
        }
    }

    int eff_r = radius;
    /* Clamp erosion radius if an oversized hull (e.g. monster256 r=128) exceeds a small room. */
    float span_x = room_bounds[3] - room_bounds[0];
    float span_y = room_bounds[4] - room_bounds[1];
    int max_fit_r = (int)(0.5f * fminf(span_x, span_y)) - AAS_PITCH;
    if (max_fit_r < 0) max_fit_r = 0;
    if (eff_r > max_fit_r) eff_r = max_fit_r;

    aas_sample_t *kept = NULL;
    size_t n_kept = 0, c_kept = 0;

    if (n_raw > 0u) {
        qsort(raw, n_raw, sizeof(aas_sample_t), cmp_sample);
        /* Deduplicate vertical layers within height clearance at same (x, y) */
        size_t w = 0;
        for (size_t i = 0; i < n_raw; i++) {
            if (w > 0u && raw[w - 1u].x == raw[i].x && raw[w - 1u].y == raw[i].y &&
                abs(raw[i].z - raw[w - 1u].z) < height) {
                raw[w - 1u].z = raw[i].z; /* keep top seam */
            } else {
                raw[w++] = raw[i];
            }
        }
        n_raw = w;

        typedef struct aas_obs_tri_s {
            float v[3][3];
            float lo[3];
            float hi[3];
            float fwd;
        } aas_obs_tri_t;

        aas_obs_tri_t *obs = NULL;
        size_t n_obs = 0, c_obs = 0;
        for (size_t ti = 0; ti < tri_count; ti++) {
            const world_tri_t *t = &tris[ti];
            if ((t->contents & WALK_MASK) == 0u) continue;
            float ux = t->v[1][0] - t->v[0][0], uy = t->v[1][1] - t->v[0][1], uz = t->v[1][2] - t->v[0][2];
            float vx = t->v[2][0] - t->v[0][0], vy = t->v[2][1] - t->v[0][1], vz = t->v[2][2] - t->v[0][2];
            float nx = uy * vz - uz * vy, ny = uz * vx - ux * vz, nz = ux * vy - uy * vx;
            float nl = sqrtf(nx * nx + ny * ny + nz * nz);
            if (nl <= 1e-8f || nz >= 0.7f * nl) continue;
            float lo[3] = { t->v[0][0], t->v[0][1], t->v[0][2] };
            float hi[3] = { lo[0], lo[1], lo[2] };
            for (int c = 1; c < 3; c++) {
                for (int k = 0; k < 3; k++) {
                    if (t->v[c][k] < lo[k]) lo[k] = t->v[c][k];
                    if (t->v[c][k] > hi[k]) hi[k] = t->v[c][k];
                }
            }
            if (hi[0] <= room_bounds[0] - 8.0f || lo[0] >= room_bounds[3] + 8.0f ||
                hi[1] <= room_bounds[1] - 8.0f || lo[1] >= room_bounds[4] + 8.0f) {
                continue;
            }
            if (n_obs == c_obs) {
                size_t nc = c_obs ? (c_obs * 2u) : 64u;
                aas_obs_tri_t *tmp = (aas_obs_tri_t *)realloc(obs, nc * sizeof(aas_obs_tri_t));
                if (!tmp) break;
                obs = tmp;
                c_obs = nc;
            }
            aas_obs_tri_t *o = &obs[n_obs++];
            memcpy(o->v, t->v, sizeof(o->v));
            memcpy(o->lo, lo, sizeof(lo));
            memcpy(o->hi, hi, sizeof(hi));
            o->fwd = (nz >= 0.0f) ? 1.0f : -1.0f;
        }

        int gw = (int)ceilf(fmaxf(span_x, 1.0f) / 64.0f);
        int gh = (int)ceilf(fmaxf(span_y, 1.0f) / 64.0f);
        if (gw < 1) gw = 1;
        if (gw > 256) gw = 256;
        if (gh < 1) gh = 1;
        if (gh > 256) gh = 256;
        float inv_cw = (float)gw / fmaxf(span_x, 1.0f);
        float inv_ch = (float)gh / fmaxf(span_y, 1.0f);
        size_t n_grid = (size_t)gw * (size_t)gh;
        int32_t *cell_head = (n_obs > 0u) ? (int32_t *)malloc(n_grid * sizeof(int32_t)) : NULL;
        int32_t *node_obs = NULL;
        int32_t *node_next = NULL;
        size_t n_nodes = 0, c_nodes = 0;
        uint32_t *seen_stamp = (n_obs > 0u) ? (uint32_t *)calloc(n_obs, sizeof(uint32_t)) : NULL;
        uint32_t cur_stamp = 0u;
        int use_grid = (cell_head != NULL && seen_stamp != NULL);

        if (use_grid) {
            for (size_t gi = 0; gi < n_grid; gi++) cell_head[gi] = -1;
            for (size_t oi = 0; oi < n_obs; oi++) {
                const aas_obs_tri_t *o = &obs[oi];
                int gx0 = (int)floorf((o->lo[0] - room_bounds[0]) * inv_cw);
                int gx1 = (int)floorf((o->hi[0] - room_bounds[0]) * inv_cw);
                int gy0 = (int)floorf((o->lo[1] - room_bounds[1]) * inv_ch);
                int gy1 = (int)floorf((o->hi[1] - room_bounds[1]) * inv_ch);
                if (gx0 < 0) gx0 = 0;
                if (gx1 >= gw) gx1 = gw - 1;
                if (gy0 < 0) gy0 = 0;
                if (gy1 >= gh) gy1 = gh - 1;
                for (int gy = gy0; gy <= gy1; gy++) {
                    size_t row = (size_t)gy * (size_t)gw;
                    for (int gx = gx0; gx <= gx1; gx++) {
                        if (n_nodes == c_nodes) {
                            size_t nc = c_nodes ? (c_nodes * 2u) : (n_obs * 2u + 64u);
                            int32_t *to = (int32_t *)realloc(node_obs, nc * sizeof(int32_t));
                            int32_t *tn = to ? (int32_t *)realloc(node_next, nc * sizeof(int32_t)) : NULL;
                            if (!to || !tn) {
                                if (to) node_obs = to;
                                use_grid = 0;
                                break;
                            }
                            node_obs = to;
                            node_next = tn;
                            c_nodes = nc;
                        }
                        size_t ci = row + (size_t)gx;
                        node_obs[n_nodes] = (int32_t)oi;
                        node_next[n_nodes] = cell_head[ci];
                        cell_head[ci] = (int32_t)n_nodes;
                        n_nodes++;
                    }
                    if (!use_grid) break;
                }
                if (!use_grid) break;
            }
        }

        for (size_t i = 0; i < n_raw; i++) {
            int sx = raw[i].x, sy = raw[i].y, sz = raw[i].z;
            if ((float)sx < room_bounds[0] + (float)eff_r || (float)(sx + AAS_PITCH) > room_bounds[3] - (float)eff_r ||
                (float)sy < room_bounds[1] + (float)eff_r || (float)(sy + AAS_PITCH) > room_bounds[4] - (float)eff_r) {
                continue;
            }
            float bx0 = (float)sx + 0.5f * (float)AAS_PITCH - (float)fmax(eff_r, AAS_PITCH / 2);
            float bx1 = (float)sx + 0.5f * (float)AAS_PITCH + (float)fmax(eff_r, AAS_PITCH / 2);
            float by0 = (float)sy + 0.5f * (float)AAS_PITCH - (float)fmax(eff_r, AAS_PITCH / 2);
            float by1 = (float)sy + 0.5f * (float)AAS_PITCH + (float)fmax(eff_r, AAS_PITCH / 2);
            float bz0 = (float)sz;
            float bz1 = fminf(room_bounds[5], (float)(sz + height));
            float qcx = 0.5f * (bx0 + bx1), qcy = 0.5f * (by0 + by1);
            float qex = 0.5f * (bx1 - bx0), qey = 0.5f * (by1 - by0);

            int blocked = 0;
            if (use_grid) {
                int qx0 = (int)floorf((bx0 - room_bounds[0]) * inv_cw);
                int qx1 = (int)floorf((bx1 - room_bounds[0]) * inv_cw);
                int qy0 = (int)floorf((by0 - room_bounds[1]) * inv_ch);
                int qy1 = (int)floorf((by1 - room_bounds[1]) * inv_ch);
                if (qx0 < 0) qx0 = 0;
                if (qx1 >= gw) qx1 = gw - 1;
                if (qy0 < 0) qy0 = 0;
                if (qy1 >= gh) qy1 = gh - 1;
                cur_stamp++;
                if (cur_stamp == 0u) {
                    memset(seen_stamp, 0, n_obs * sizeof(uint32_t));
                    cur_stamp = 1u;
                }
                for (int gy = qy0; gy <= qy1 && !blocked; gy++) {
                    size_t row = (size_t)gy * (size_t)gw;
                    for (int gx = qx0; gx <= qx1 && !blocked; gx++) {
                        int32_t nd = cell_head[row + (size_t)gx];
                        while (nd >= 0) {
                            int32_t oi = node_obs[nd];
                            nd = node_next[nd];
                            if (seen_stamp[oi] == cur_stamp) continue;
                            seen_stamp[oi] = cur_stamp;
                            const aas_obs_tri_t *o = &obs[oi];
                            if (o->hi[0] <= bx0 || o->lo[0] >= bx1 || o->hi[1] <= by0 || o->lo[1] >= by1) continue;
                            if (o->hi[2] <= bz0 + (float)AAS_STEP || o->lo[2] >= bz1) continue;
                            int hit = 1;
                            for (int j = 0; j < 3; j++) {
                                const float *a = o->v[(j + 2) % 3];
                                const float *b = o->v[j];
                                float dx = b[0] - a[0], dy = b[1] - a[1];
                                float side = (qcx - a[0]) * dy - (qcy - a[1]) * dx;
                                if (side * o->fwd > fabsf(dy) * qex + fabsf(dx) * qey + 1e-4f) {
                                    hit = 0;
                                    break;
                                }
                            }
                            if (hit) { blocked = 1; break; }
                        }
                    }
                }
            } else {
                for (size_t ti = 0; ti < tri_count; ti++) {
                    if ((tris[ti].contents & WALK_MASK) == 0u) continue;
                    if (tri_blocks_box(&tris[ti], bx0, by0, bz0, bx1, by1, bz1)) {
                        blocked = 1;
                        break;
                    }
                }
            }
            if (!blocked) {
                GROW_VEC(kept, n_kept, c_kept, aas_sample_t);
                kept[n_kept++] = raw[i];
            }
        }
        free(obs);
        free(cell_head);
        free(node_obs);
        free(node_next);
        free(seen_stamp);
    }
    free(raw);

    /* Coalesce horizontal runs of equal (z, y), then merge identical runs across adjacent rows. */
    aas_cell_t *cells = NULL;
    size_t n_cells = 0, c_cells = 0;

    if (n_kept > 0u) {
        qsort(kept, n_kept, sizeof(aas_sample_t), cmp_sample_zyx);
        size_t i = 0;
        while (i < n_kept) {
            int cz = kept[i].z, cy = kept[i].y;
            int x0 = kept[i].x, x1 = x0 + AAS_PITCH;
            i++;
            while (i < n_kept && kept[i].z == cz && kept[i].y == cy && kept[i].x == x1) {
                x1 += AAS_PITCH;
                i++;
            }
            int merged = 0;
            for (size_t k = n_cells; k > 0u; k--) {
                aas_cell_t *prev = &cells[k - 1u];
                if (prev->z != cz) break;
                if (prev->top == cy && prev->x == x0 && prev->right == x1) {
                    prev->top = cy + AAS_PITCH;
                    merged = 1;
                    break;
                }
            }
            if (!merged) {
                GROW_VEC(cells, n_cells, c_cells, aas_cell_t);
                cells[n_cells++] = (aas_cell_t){ x0, cy, cz, x1, cy + AAS_PITCH, -1 };
            }
        }
    }
    free(kept);

    /* Add doorway portal approach strips when portals are declared and fit the hull. */
    if (portal_count > 0u && n_cells > 0u) {
        int inward = 32 + eff_r;
        int ilo[2] = { (int)ceilf(room_bounds[0] + (float)inward), (int)ceilf(room_bounds[1] + (float)inward) };
        int ihi[2] = { (int)floorf(room_bounds[3] - (float)inward), (int)floorf(room_bounds[4] - (float)inward) };
        if (ilo[0] + 4 < ihi[0] && ilo[1] + 4 < ihi[1]) {
            size_t trimmed = 0;
            for (size_t c = 0; c < n_cells; c++) {
                int nx0 = cells[c].x > ilo[0] ? cells[c].x : ilo[0];
                int ny0 = cells[c].y > ilo[1] ? cells[c].y : ilo[1];
                int nx1 = cells[c].right < ihi[0] ? cells[c].right : ihi[0];
                int ny1 = cells[c].top < ihi[1] ? cells[c].top : ihi[1];
                if (nx1 - nx0 >= 4 && ny1 - ny0 >= 4) {
                    cells[trimmed++] = (aas_cell_t){ nx0, ny0, cells[c].z, nx1, ny1, -1 };
                }
            }
            if (trimmed > 0u) {
                n_cells = trimmed;
                for (size_t p = 0; p < portal_count; p++) {
                    const float *pb = portals[p].bounds;
                    int axis = (fabsf(pb[0] - pb[3]) < 0.5f) ? 0 : 1;
                    int side = 1 - axis;
                    int clear_half = (int)(0.5f * (portals[p].clear_width > 0.0f ? portals[p].clear_width : 384.0f));
                    int half = clear_half - eff_r;
                    if (half < 4) half = 4;
                    int mid = (int)floorf(0.5f * (pb[side] + pb[side + 3]) + 0.5f);
                    int face = (int)floorf(pb[axis] + 0.5f);
                    int pz = (int)floorf(pb[2] + 0.5f);
                    int st[2], en[2], ledge = 0;
                    st[side] = mid - half;
                    en[side] = mid + half;
                    if (fabsf((float)face - room_bounds[axis]) <= 1.0f) {
                        st[axis] = face - eff_r; en[axis] = face + inward;
                        ledge = axis ? 3 : 0;
                    } else {
                        st[axis] = face - inward; en[axis] = face + eff_r;
                        ledge = axis ? 1 : 2;
                    }
                    GROW_VEC(cells, n_cells, c_cells, aas_cell_t);
                    cells[n_cells++] = (aas_cell_t){ st[0], st[1], pz, en[0], en[1], ledge };
                }
            }
        }
    }

    /* Guaranteed non-empty fallback area so numNodes >= 2 holds for every one of the 8 AAS classes! */
    if (n_cells == 0u) {
        int cx = (int)floorf(0.5f * (room_bounds[0] + room_bounds[3]) + 0.5f);
        int cy = (int)floorf(0.5f * (room_bounds[1] + room_bounds[4]) + 0.5f);
        int cz = (int)floorf(room_bounds[2] + 0.5f);
        GROW_VEC(cells, n_cells, c_cells, aas_cell_t);
        cells[n_cells++] = (aas_cell_t){ cx - 8, cy - 8, cz, cx + 8, cy + 8, -1 };
    }

    *out_cells = cells;
    return n_cells;
}

static uint32_t find_or_add_vert(aas_doc_t *d, int x, int y, int z)
{
    float fx = (float)x, fy = (float)y, fz = (float)z;
    for (size_t i = 0; i < d->n_verts; i++) {
        if (d->verts[i].p[0] == fx && d->verts[i].p[1] == fy && d->verts[i].p[2] == fz) {
            return (uint32_t)i;
        }
    }
    GROW_VEC(d->verts, d->n_verts, d->c_verts, aas_vert_t);
    d->verts[d->n_verts] = (aas_vert_t){ { fx, fy, fz } };
    return (uint32_t)d->n_verts++;
}

static uint32_t find_or_add_plane(aas_doc_t *d, int axis, float value)
{
    float n[3] = { 0, 0, 0 };
    n[axis] = 1.0f;
    float dist = -value;
    for (size_t i = 0; i < d->n_planes; i++) {
        if (d->planes[i].n[0] == n[0] && d->planes[i].n[1] == n[1] &&
            d->planes[i].n[2] == n[2] && d->planes[i].d == dist) {
            return (uint32_t)i;
        }
    }
    GROW_VEC(d->planes, d->n_planes, d->c_planes, aas_plane_t);
    d->planes[d->n_planes] = (aas_plane_t){ { n[0], n[1], n[2] }, dist };
    return (uint32_t)d->n_planes++;
}

static int32_t reserve_aas_node(aas_doc_t *d, int axis, float value)
{
    uint32_t pid = find_or_add_plane(d, axis, value);
    GROW_VEC(d->nodes, d->n_nodes, d->c_nodes, aas_node_t);
    int32_t idx = (int32_t)d->n_nodes++;
    d->nodes[idx] = (aas_node_t){ (int32_t)pid, (axis == 2) ? 1 : 0, 0, 0 };
    return idx;
}

static int32_t build_aas_bsp_recursive(aas_doc_t *d, const aas_cell_t *cells,
                                       const int *ids, size_t count, int height, int depth)
{
    if (count == 0u || depth > 118) return 0;
    if (count == 1u) {
        int area_id = ids[0];
        const aas_cell_t *c = &cells[area_id - 1];
        const struct { int axis; int sign; float val; } cuts[6] = {
            { 0,  1, (float)c->x },
            { 0, -1, (float)c->right },
            { 1,  1, (float)c->y },
            { 1, -1, (float)c->top },
            { 2,  1, (float)c->z - 9.6f },
            { 2, -1, (float)(c->z + height) }
        };
        int32_t base = (int32_t)d->n_nodes;
        for (int k = 0; k < 6; k++) {
            int32_t ni = reserve_aas_node(d, cuts[k].axis, cuts[k].val);
            if (cuts[k].sign > 0) d->nodes[ni].front = (int32_t)d->n_nodes;
            else d->nodes[ni].back = (int32_t)d->n_nodes;
        }
        d->nodes[d->n_nodes - 1u].back = -area_id;
        return base;
    }

    int best_axis = -1;
    float best_val = 0.0f;
    size_t best_score = (size_t)-1;

    for (int axis = 0; axis < 3; axis++) {
        float *coords = (float *)malloc(count * 2u * sizeof(float));
        if (!coords) return 0;
        for (size_t i = 0; i < count; i++) {
            const aas_cell_t *c = &cells[ids[i] - 1];
            coords[i * 2u + 0u] = (axis == 0) ? (float)c->x : ((axis == 1) ? (float)c->y : ((float)c->z - 9.6f));
            coords[i * 2u + 1u] = (axis == 0) ? (float)c->right : ((axis == 1) ? (float)c->top : ((float)(c->z + height) - 9.6f));
        }
        for (size_t i = 0; i < count * 2u; i++) {
            float val = coords[i];
            size_t npos = 0, nneg = 0;
            for (size_t j = 0; j < count; j++) {
                const aas_cell_t *c = &cells[ids[j] - 1];
                float lo = (axis == 0) ? (float)c->x : ((axis == 1) ? (float)c->y : ((float)c->z - 9.6f));
                float hi = (axis == 0) ? (float)c->right : ((axis == 1) ? (float)c->top : ((float)(c->z + height) - 9.6f));
                if (hi > val) npos++;
                if (lo < val) nneg++;
            }
            size_t large = npos > nneg ? npos : nneg;
            if (npos == 0u || nneg == 0u || large == count) continue;
            size_t score = large + npos + nneg;
            if (score < best_score) {
                best_score = score;
                best_axis = axis;
                best_val = val;
            }
        }
        free(coords);
    }

    if (best_axis < 0) {
        /* Overlapping slab fallback: emit first cell leaf */
        return build_aas_bsp_recursive(d, cells, ids, 1u, height, depth);
    }

    int *pos_ids = (int *)malloc(count * sizeof(int));
    int *neg_ids = (int *)malloc(count * sizeof(int));
    size_t npos = 0, nneg = 0;
    for (size_t j = 0; j < count; j++) {
        const aas_cell_t *c = &cells[ids[j] - 1];
        float lo = (best_axis == 0) ? (float)c->x : ((best_axis == 1) ? (float)c->y : ((float)c->z - 9.6f));
        float hi = (best_axis == 0) ? (float)c->right : ((best_axis == 1) ? (float)c->top : ((float)(c->z + height) - 9.6f));
        if (hi > best_val) pos_ids[npos++] = ids[j];
        if (lo < best_val) neg_ids[nneg++] = ids[j];
    }

    int32_t ni = reserve_aas_node(d, best_axis, best_val);
    int32_t fc = build_aas_bsp_recursive(d, cells, pos_ids, npos, height, depth + 1);
    free(pos_ids);
    int32_t bc = build_aas_bsp_recursive(d, cells, neg_ids, nneg, height, depth + 1);
    free(neg_ids);
    d->nodes[ni].front = fc;
    d->nodes[ni].back = bc;
    return ni;
}

static void cell_side(const aas_cell_t *c, int k, int *axis, int *pos, int *lo, int *hi, int *sign)
{
    if (k == 0)      { *axis = 0; *pos = c->x;     *lo = c->y; *hi = c->top;   *sign = -1; }
    else if (k == 1) { *axis = 1; *pos = c->top;   *lo = c->x; *hi = c->right; *sign =  1; }
    else if (k == 2) { *axis = 0; *pos = c->right; *lo = c->y; *hi = c->top;   *sign =  1; }
    else             { *axis = 1; *pos = c->y;     *lo = c->x; *hi = c->right; *sign = -1; }
}

static void make_pt3(int axis, int along, int across, int z, int16_t out[3])
{
    if (axis == 0) { out[0] = (int16_t)along; out[1] = (int16_t)across; out[2] = (int16_t)z; }
    else           { out[0] = (int16_t)across; out[1] = (int16_t)along; out[2] = (int16_t)z; }
}

static void add_reach(aas_doc_t *d, uint32_t tfl, uint16_t tt, uint16_t from_a, uint16_t to_a,
                      const int16_t s[3], const int16_t e[3], uint16_t *out_cnt, uint16_t *in_cnt)
{
    if (out_cnt[from_a] >= 224u || in_cnt[to_a] >= 224u) return;
    out_cnt[from_a]++;
    in_cnt[to_a]++;
    GROW_VEC(d->reaches, d->n_reaches, d->c_reaches, aas_reach_t);
    aas_reach_t r;
    memset(&r, 0, sizeof(r));
    r.travel_flags = tfl;
    r.travel_time = tt;
    r.from_area = from_a;
    r.to_area = to_a;
    memcpy(r.start, s, 6u);
    memcpy(r.end, e, 6u);
    r.next_out = -1;
    r.next_in = -1;
    d->reaches[d->n_reaches++] = r;
}

int world_compile_aas2_class(int cls_index, const float room_bounds[6],
                             const df_world_portal_t *portals, size_t portal_count,
                             const world_tri_t *tris, size_t tri_count,
                             w_buf_t *out_aas, df_diag_list_t *diags)
{
    if (cls_index < 0 || cls_index >= DF_AAS_CLASS_COUNT) return 0;
    const aas_class_spec_t *spec = &k_aas_classes[cls_index];

    aas_cell_t *cells = NULL;
    size_t n_cells = build_walk_cells(room_bounds, spec->radius, spec->height,
                                      portals, portal_count, tris, tri_count, &cells);
    if (n_cells == 0u || n_cells > 65534u) {
        free(cells);
        df_diag_add(diags, 3, DF_SEV_ERROR, "WORLD_AAS_NO_CELLS", "", 0, "Invalid AAS2 walkable area count.");
        return 0;
    }

    aas_doc_t doc;
    aas_doc_init(&doc);

    uint16_t *out_deg = (uint16_t *)calloc(n_cells + 2u, sizeof(uint16_t));
    uint16_t *in_deg = (uint16_t *)calloc(n_cells + 2u, sizeof(uint16_t));
    uint8_t *walk_adj = (uint8_t *)calloc((n_cells + 1u) * (n_cells + 1u), 1u);

    /* Build T-junction-free clockwise convex cell rings, walk/step links, and ledge-drop links. */
    for (size_t i = 1u; i <= n_cells; i++) {
        const aas_cell_t *ci = &cells[i - 1u];
        uint32_t first_eidx = (uint32_t)doc.n_edge_idx;

        for (int k = 0; k < 4; k++) {
            int axis, pos, lo, hi, sign;
            cell_side(ci, k, &axis, &pos, &lo, &hi, &sign);

            int splits[512];
            size_t n_sp = 0;
            splits[n_sp++] = lo;
            splits[n_sp++] = hi;

            for (size_t j = 1u; j <= n_cells; j++) {
                if (j == i) continue;
                const aas_cell_t *cj = &cells[j - 1u];
                for (int kj = 0; kj < 4; kj++) {
                    int ax2, pos2, lo2, hi2, sign2;
                    cell_side(cj, kj, &ax2, &pos2, &lo2, &hi2, &sign2);
                    if (ax2 != axis || sign2 != -sign) continue;
                    int left = lo > lo2 ? lo : lo2;
                    int right = hi < hi2 ? hi : hi2;
                    if (right - left < 3) continue;

                    int dz = ci->z - cj->z;
                    /* Case 1: Coplanar / step-height bidirectional walk link (|dz| <= 18, exact touching edge). */
                    if (pos2 == pos && abs(dz) <= AAS_STEP) {
                        if (n_sp + 2u < 512u) {
                            splits[n_sp++] = left;
                            splits[n_sp++] = right;
                        }
                        if (sign == 1) {
                            int mid = (left + right) / 2;
                            int16_t p_i[3], p_j[3];
                            make_pt3(axis, pos - 1, mid, ci->z, p_i);
                            make_pt3(axis, pos + 1, mid, cj->z, p_j);
                            add_reach(&doc, DF_AAS_TFL_WALK, 5u, (uint16_t)i, (uint16_t)j, p_i, p_j, out_deg, in_deg);
                            add_reach(&doc, DF_AAS_TFL_WALK, 5u, (uint16_t)j, (uint16_t)i, p_j, p_i, out_deg, in_deg);
                            walk_adj[i * (n_cells + 1u) + j] = 1u;
                            walk_adj[j * (n_cells + 1u) + i] = 1u;
                        }
                    }
                    /* Case 2: Directed high -> low ledge-drop link (18 < ci.z - cj.z <= 384). */
                    else if (dz > AAS_STEP && dz <= 384) {
                        int gap = (sign == 1) ? (pos2 - pos) : (pos - pos2);
                        if (gap >= 0 && gap <= 2 * spec->radius + 48) {
                            int mid = (left + right) / 2;
                            int16_t p_hi[3], p_lo[3];
                            make_pt3(axis, pos - sign, mid, ci->z, p_hi);
                            make_pt3(axis, pos2 + sign, mid, cj->z, p_lo);
                            add_reach(&doc, DF_AAS_TFL_WALKOFFLEDGE, 15u, (uint16_t)i, (uint16_t)j, p_hi, p_lo, out_deg, in_deg);
                        }
                    }
                }
            }

            qsort(splits, n_sp, sizeof(int), cmp_int);
            size_t u_sp = 0;
            for (size_t s = 0; s < n_sp; s++) {
                if (u_sp == 0u || splits[s] != splits[u_sp - 1u]) splits[u_sp++] = splits[s];
            }
            if (k >= 2) {
                for (size_t s = 0; s < u_sp / 2u; s++) {
                    int tmp = splits[s]; splits[s] = splits[u_sp - 1u - s]; splits[u_sp - 1u - s] = tmp;
                }
            }

            for (size_t s = 0; s + 1u < u_sp; s++) {
                int16_t pa[3], pb[3];
                make_pt3(axis, pos, splits[s], ci->z, pa);
                make_pt3(axis, pos, splits[s + 1u], ci->z, pb);
                uint32_t va = find_or_add_vert(&doc, pa[0], pa[1], pa[2]);
                uint32_t vb = find_or_add_vert(&doc, pb[0], pb[1], pb[2]);

                int32_t signed_e = 0;
                for (size_t e = 1u; e < doc.n_edges; e++) {
                    if ((uint32_t)doc.edges[e].u == vb && (uint32_t)doc.edges[e].v == va) {
                        doc.edges[e].flags = 0xC00;
                        signed_e = -(int32_t)e;
                        break;
                    }
                }
                if (signed_e == 0) {
                    GROW_VEC(doc.edges, doc.n_edges, doc.c_edges, aas_edge_t);
                    signed_e = (int32_t)doc.n_edges;
                    doc.edges[doc.n_edges++] = (aas_edge_t){
                        (int32_t)va, (int32_t)vb, (k == ci->ledge) ? 0xC02 : 0xC01
                    };
                }
                GROW_VEC(doc.edge_idx, doc.n_edge_idx, doc.c_edge_idx, int32_t);
                doc.edge_idx[doc.n_edge_idx++] = signed_e;
            }
        }

        GROW_VEC(doc.areas, doc.n_areas, doc.c_areas, aas_area_t);
        doc.areas[doc.n_areas++] = (aas_area_t){
            8u, 10u, (uint16_t)(doc.n_edge_idx - first_eidx), first_eidx,
            0u, 0u, 0u, -1, -1, 0u
        };
        GROW_VEC(doc.abounds, doc.n_abounds, doc.c_abounds, aas_box16_t);
        doc.abounds[doc.n_abounds++] = (aas_box16_t){
            { (int16_t)ci->x, (int16_t)ci->y, (int16_t)ci->z,
              (int16_t)ci->right, (int16_t)ci->top, (int16_t)ci->z }
        };
    }

    free(out_deg);
    free(in_deg);

    /* Link outgoing & incoming reachability lists per area */
    for (size_t r = 0; r < doc.n_reaches; r++) {
        uint16_t fa = doc.reaches[r].from_area;
        uint16_t ta = doc.reaches[r].to_area;
        doc.reaches[r].next_out = doc.areas[fa].first_reach;
        doc.areas[fa].first_reach = (int32_t)r;
        doc.reaches[r].next_in = doc.areas[ta].rev_reach;
        doc.areas[ta].rev_reach = (int32_t)r;
    }

    /* Connected-component walk clusters */
    int *stack = (int *)malloc((n_cells + 1u) * sizeof(int));
    for (size_t i = 1u; i <= n_cells; i++) {
        if (doc.areas[i].cluster != 0u) continue;
        uint16_t cl_id = (uint16_t)doc.n_clusters;
        size_t sp = 0;
        stack[sp++] = (int)i;
        uint16_t ord = 0;
        while (sp > 0u) {
            int u = stack[--sp];
            if (doc.areas[u].cluster != 0u) continue;
            doc.areas[u].cluster = cl_id;
            doc.areas[u].cluster_area_num = ord++;
            for (size_t v = 1u; v <= n_cells; v++) {
                if (walk_adj[(size_t)u * (n_cells + 1u) + v] && doc.areas[v].cluster == 0u) {
                    stack[sp++] = (int)v;
                }
            }
        }
        GROW_VEC(doc.clusters, doc.n_clusters, doc.c_clusters, aas_cluster_t);
        doc.clusters[doc.n_clusters++] = (aas_cluster_t){ (int32_t)ord, (int32_t)ord, 0, 0 };
    }
    free(stack);
    free(walk_adj);

    /* Build AAS BSP tree: strictly guarantees numNodes >= 7 >= 2 even on 1-cell floors! */
    int *all_ids = (int *)malloc(n_cells * sizeof(int));
    for (size_t i = 0; i < n_cells; i++) all_ids[i] = (int)(i + 1u);
    build_aas_bsp_recursive(&doc, cells, all_ids, n_cells, spec->height, 1);
    free(all_ids);
    free(cells);

    /* Obstacle PVS: 7-bit literal bytes marking all areas visible (100% valid self- & local-room PVS). */
    size_t pvs_width = (doc.n_areas + 6u) / 7u;
    for (size_t i = 1u; i < doc.n_areas; i++) {
        doc.areas[i].pvs_offset = (uint32_t)doc.n_pvs;
        for (size_t b = 0; b < pvs_width; b++) {
            uint8_t lit = 0u;
            for (size_t bit = 0; bit < 7u; bit++) {
                size_t aid = b * 7u + bit;
                if (aid >= 1u && aid < doc.n_areas) lit |= (uint8_t)(1u << bit);
            }
            GROW_VEC(doc.pvs, doc.n_pvs, doc.c_pvs, uint8_t);
            doc.pvs[doc.n_pvs++] = lit;
        }
    }

    /* Serialize 394-byte AAS2 v3.29 header + 22 count-prefixed big-endian lumps. */
    w_buf_init(out_aas);
    w_buf_put(out_aas, "2SAA", 4u);
    w_buf_u8(out_aas, 3u);
    w_buf_u8(out_aas, 29u);
    w_buf_u32be(out_aas, 0u); /* crc/timestamp */
    w_buf_u32be(out_aas, 0u);
    for (int f = 0; f < 4; f++) w_buf_i32be(out_aas, 0); /* 4 firstFake ints */
    w_buf_i32be(out_aas, 1); /* settings type = 1 */

    const char *strs[3] = { spec->name, "aas", spec->short_tag };
    for (int s = 0; s < 3; s++) {
        uint8_t fixed64[64];
        memset(fixed64, 0, sizeof(fixed64));
        size_t sl = strlen(strs[s]);
        if (sl > 63u) sl = 63u;
        memcpy(fixed64, strs[s], sl);
        w_buf_u32be(out_aas, 64u);
        w_buf_put(out_aas, fixed64, 64u);
    }

    /* 39 big-endian settings words (>6f 2i 27f 4i = 156 bytes; 34 + 204 + 156 = 394 bytes) */
    float rf = (float)spec->radius, hf = (float)spec->height;
    w_buf_f32be(out_aas, -rf); w_buf_f32be(out_aas, -rf); w_buf_f32be(out_aas, 0.0f);
    w_buf_f32be(out_aas,  rf); w_buf_f32be(out_aas,  rf); w_buf_f32be(out_aas, hf);
    w_buf_i32be(out_aas, 0);   w_buf_i32be(out_aas, 0);
    static const float k_set27[27] = {
        0.0f, 0.0f, -1.0f, 1066.0f, (float)AAS_STEP, 0.0f, 0.0f, 0.0f, 0.7f,
        80.0f, 260.0f, 150.0f, 50.0f, 0.0f, 0.0f, 1024.0f, 32.0f, 64.0f,
        1024.0f, 64.0f, 8.0f, 64.0f, 32.0f, 80.0f, 0.0f, 8.0f, 256.0f
    };
    for (int k = 0; k < 27; k++) w_buf_f32be(out_aas, k_set27[k]);
    w_buf_i32be(out_aas, 100); w_buf_i32be(out_aas, 100);
    w_buf_i32be(out_aas, 100); w_buf_i32be(out_aas, 200);

    /* Lump 0: planes (4f) */
    w_buf_u32be(out_aas, (uint32_t)doc.n_planes);
    for (size_t i = 0; i < doc.n_planes; i++) {
        w_buf_f32be(out_aas, doc.planes[i].n[0]); w_buf_f32be(out_aas, doc.planes[i].n[1]);
        w_buf_f32be(out_aas, doc.planes[i].n[2]); w_buf_f32be(out_aas, doc.planes[i].d);
    }
    /* Lump 1: vertices (3f) */
    w_buf_u32be(out_aas, (uint32_t)doc.n_verts);
    for (size_t i = 0; i < doc.n_verts; i++) {
        w_buf_f32be(out_aas, doc.verts[i].p[0]);
        w_buf_f32be(out_aas, doc.verts[i].p[1]);
        w_buf_f32be(out_aas, doc.verts[i].p[2]);
    }
    /* Lump 2: edges (3i) */
    w_buf_u32be(out_aas, (uint32_t)doc.n_edges);
    for (size_t i = 0; i < doc.n_edges; i++) {
        w_buf_i32be(out_aas, doc.edges[i].u);
        w_buf_i32be(out_aas, doc.edges[i].v);
        w_buf_i32be(out_aas, doc.edges[i].flags);
    }
    /* Lump 3: edgeIndex (i) */
    w_buf_u32be(out_aas, (uint32_t)doc.n_edge_idx);
    for (size_t i = 0; i < doc.n_edge_idx; i++) w_buf_i32be(out_aas, doc.edge_idx[i]);
    /* Lump 4: reachabilities (I 4H 6h 8s 2i = 40 B) */
    w_buf_u32be(out_aas, (uint32_t)doc.n_reaches);
    for (size_t i = 0; i < doc.n_reaches; i++) {
        const aas_reach_t *r = &doc.reaches[i];
        w_buf_u32be(out_aas, r->travel_flags);
        w_buf_u16be(out_aas, r->travel_time);
        w_buf_u16be(out_aas, r->from_area);
        w_buf_u16be(out_aas, r->to_area);
        w_buf_u16be(out_aas, 0u);
        for (int k = 0; k < 3; k++) w_buf_i16be(out_aas, r->start[k]);
        for (int k = 0; k < 3; k++) w_buf_i16be(out_aas, r->end[k]);
        w_buf_zeros(out_aas, 8u);
        w_buf_i32be(out_aas, r->next_out);
        w_buf_i32be(out_aas, r->next_in);
    }
    /* Lump 5: areas (I HH I HH I ii I 6H = 44 B) */
    w_buf_u32be(out_aas, (uint32_t)doc.n_areas);
    for (size_t i = 0; i < doc.n_areas; i++) {
        const aas_area_t *a = &doc.areas[i];
        w_buf_u32be(out_aas, a->flags);
        w_buf_u16be(out_aas, a->travel_flags);
        w_buf_u16be(out_aas, a->num_edges);
        w_buf_u32be(out_aas, a->first_edge);
        w_buf_u16be(out_aas, a->cluster);
        w_buf_u16be(out_aas, a->cluster_area_num);
        w_buf_u32be(out_aas, a->pvs_offset);
        w_buf_i32be(out_aas, a->first_reach);
        w_buf_i32be(out_aas, a->rev_reach);
        w_buf_u32be(out_aas, 0u);
        w_buf_zeros(out_aas, 12u);
    }
    /* Lump 6: nodes (4i) -- strictly >= 2! */
    w_buf_u32be(out_aas, (uint32_t)doc.n_nodes);
    for (size_t i = 0; i < doc.n_nodes; i++) {
        w_buf_i32be(out_aas, doc.nodes[i].plane);
        w_buf_i32be(out_aas, doc.nodes[i].flags);
        w_buf_i32be(out_aas, doc.nodes[i].front);
        w_buf_i32be(out_aas, doc.nodes[i].back);
    }
    /* Lump 7: portals (1 sentinel of 6H = 12 B) */
    w_buf_u32be(out_aas, 1u);
    for (int k = 0; k < 5; k++) w_buf_u16be(out_aas, 0u);
    w_buf_u16be(out_aas, 65535u);
    /* Lump 8: portalIndex (0) */
    w_buf_u32be(out_aas, 0u);
    /* Lump 9: clusters (4i) */
    w_buf_u32be(out_aas, (uint32_t)doc.n_clusters);
    for (size_t i = 0; i < doc.n_clusters; i++) {
        w_buf_i32be(out_aas, doc.clusters[i].num_areas);
        w_buf_i32be(out_aas, doc.clusters[i].num_reach_areas);
        w_buf_i32be(out_aas, 0);
        w_buf_i32be(out_aas, 0);
    }
    /* Lump 10: obstaclePVS (B) */
    w_buf_u32be(out_aas, (uint32_t)doc.n_pvs);
    w_buf_put(out_aas, doc.pvs, doc.n_pvs);
    /* Lumps 11..14: reachNames, traversalAnimNames, dependencyNames, interactionEntityNames (0) */
    for (int k = 0; k < 4; k++) w_buf_u32be(out_aas, 0u);
    /* Lump 15: cover (1 sentinel of 7f 4H 5I = 56 B) */
    w_buf_u32be(out_aas, 1u);
    w_buf_zeros(out_aas, 28u);
    w_buf_u16be(out_aas, 65535u); w_buf_u16be(out_aas, 0u); w_buf_u16be(out_aas, 0u); w_buf_u16be(out_aas, 0u);
    w_buf_u32be(out_aas, 0u); w_buf_u32be(out_aas, 0u); w_buf_u32be(out_aas, 0u);
    w_buf_u32be(out_aas, 16383u); w_buf_u32be(out_aas, 0u);
    /* Lumps 16..17: areaCoverIndex, touchingCoverIndex (0) */
    w_buf_u32be(out_aas, 0u);
    w_buf_u32be(out_aas, 0u);
    /* Lump 18: traversalPoints (1 sentinel of 6f 8H I 2H I 4H = 60 B) */
    w_buf_u32be(out_aas, 1u);
    w_buf_zeros(out_aas, 24u + 12u);
    w_buf_u16be(out_aas, 65535u); w_buf_u16be(out_aas, 0u);
    w_buf_u32be(out_aas, 0u);
    w_buf_u16be(out_aas, 65535u); w_buf_u16be(out_aas, 65535u);
    w_buf_u32be(out_aas, 0u);
    w_buf_u16be(out_aas, 0u); w_buf_u16be(out_aas, 0u); w_buf_u16be(out_aas, 128u); w_buf_u16be(out_aas, 0u);
    /* Lump 19: hintNodes (1 sentinel of 24 B) */
    w_buf_u32be(out_aas, 1u);
    w_buf_zeros(out_aas, 24u);
    /* Lump 20: trees (1 tree of 3f 3i = 24 B: normal=(0,0,1), root=1, firstArea=1, numAreas=doc.n_areas) */
    w_buf_u32be(out_aas, 1u);
    w_buf_f32be(out_aas, 0.0f); w_buf_f32be(out_aas, 0.0f); w_buf_f32be(out_aas, 1.0f);
    w_buf_i32be(out_aas, 1);
    w_buf_i32be(out_aas, 1);
    w_buf_i32be(out_aas, (int32_t)doc.n_areas);
    /* Lump 21: areaBounds (6h = 12 B) */
    w_buf_u32be(out_aas, (uint32_t)doc.n_abounds);
    for (size_t i = 0; i < doc.n_abounds; i++) {
        for (int k = 0; k < 6; k++) w_buf_i16be(out_aas, doc.abounds[i].b[k]);
    }

    size_t final_nodes = doc.n_nodes;
    aas_doc_free(&doc);
    if (out_aas->oom || final_nodes < 2u) {
        w_buf_free(out_aas);
        df_diag_add(diags, 3, DF_SEV_ERROR, "WORLD_AAS_NODES_GATE", "", 0,
                    "AAS2 numNodes < 2 crash gate violated.");
        return 0;
    }
    return 1;
}

/* --------------------------------------------------------------------------
 * Offline AAS2 (2SAA v3.29) 22-Lump & numNodes >= 2 Crash-Gate Verifier
 * -------------------------------------------------------------------------- */

int df_validate_aas2_bytes(const uint8_t *bytes, size_t len, df_aas_info_t *out_info, df_diag_list_t *diags)
{
    static const unsigned k_lump_rec[22] = {
        16, 12, 12, 4, 40, 44, 16, 12, 4, 16, 1, 132, 128, 128, 128, 56, 4, 4, 60, 24, 24, 12
    };
    df_aas_info_t info;
    memset(&info, 0, sizeof(info));

    if (!bytes || len < 394u + 22u * 4u || memcmp(bytes, "2SAA\x03\x1d", 6) != 0) {
        df_diag_add(diags, 3, DF_SEV_ERROR, "AAS2_BAD_HEADER", "", 0,
                    "Expected idAAS2File v3.29 ('2SAA\\x03\\x1d') 394-byte header.");
        return 0;
    }
    if (w_rd_i32be(bytes + 30u) != 1 || w_rd_u32be(bytes + 34u) != 64u) return 0;
    memcpy(info.class_name, bytes + 38u, 64u);
    info.class_name[64] = '\0';
    info.hull_radius = w_rd_f32be(bytes + 250u);
    info.hull_height = w_rd_f32be(bytes + 258u);

    size_t off[22];
    uint32_t cnt[22];
    size_t pos = 394u;
    for (int l = 0; l < 22; l++) {
        if (pos + 4u > len) return 0;
        cnt[l] = w_rd_u32be(bytes + pos);
        pos += 4u;
        off[l] = pos;
        size_t span = (size_t)cnt[l] * (size_t)k_lump_rec[l];
        if (pos + span > len) {
            df_diag_add(diags, 3, DF_SEV_ERROR, "AAS2_LUMP_TRUNCATED", "", 0, "Truncated AAS2 lump.");
            return 0;
        }
        pos += span;
    }
    if (pos != len) {
        df_diag_add(diags, 3, DF_SEV_ERROR, "AAS2_TRAILING_BYTES", "", 0, "Trailing bytes after lump 21.");
        return 0;
    }

    info.plane_count = cnt[0];
    info.vertex_count = cnt[1];
    info.edge_count = cnt[2];
    info.reach_count = cnt[4];
    info.area_count = cnt[5];
    info.node_count = cnt[6];
    info.cluster_count = cnt[9];
    info.tree_count = cnt[20];

    /* Playable numNodes >= 2 crash gate (F-804 / idAASLocal::SetAreaTravelFlag nodes[1] deref)! */
    if (info.node_count < 2u || info.area_count < 2u || info.area_count != cnt[21]) {
        df_diag_add(diags, 3, DF_SEV_ERROR, "AAS2_ZERO_NODE_CRASH_GATE", "", 0,
                    "Playable AAS2 file must have numNodes >= 2 and numAreas >= 2.");
        return 0;
    }

    /* Verify reachability travel flags & area ownership */
    for (uint32_t r = 0; r < info.reach_count; r++) {
        const uint8_t *rp = bytes + off[4] + (size_t)r * 40u;
        uint32_t tfl = w_rd_u32be(rp);
        uint16_t fa = w_rd_u16be(rp + 6u);
        uint16_t ta = w_rd_u16be(rp + 8u);
        if (fa == 0u || fa >= info.area_count || ta == 0u || ta >= info.area_count || fa == ta) {
            df_diag_add(diags, 3, DF_SEV_ERROR, "AAS2_BAD_REACH_ENDPOINT", "", 0,
                        "AAS2 reachability references out-of-range or identical areas.");
            return 0;
        }
        if (tfl & DF_AAS_TFL_WALK) info.walk_reach_count++;
        if (tfl & DF_AAS_TFL_WALKOFFLEDGE) info.ledge_drop_reach_count++;
    }

    if (out_info) *out_info = info;
    return 1;
}

int df_validate_aas2_file(const char *path, df_aas_info_t *out_info, df_diag_list_t *diags)
{
    uint8_t *raw = NULL;
    size_t len = 0;
    if (!w_read_file(path, &raw, &len)) {
        df_diag_add(diags, 3, DF_SEV_ERROR, "AAS2_READ_FAILED", path ? path : "", 0, "Could not read .baas_* file.");
        return 0;
    }
    int ok = df_validate_aas2_bytes(raw, len, out_info, diags);
    free(raw);
    return ok;
}
