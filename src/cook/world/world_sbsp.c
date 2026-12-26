/* world_sbsp.c -- Native DOOM 2016 SND v11 (.sbsp) single-zone & multi-zone
 * acoustic BSP compiler and structural binary verifier.
 */
#include "world_internal.h"

#include <float.h>
#include <math.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#define SBSP_MAX_BYTES   (16u * 1024u * 1024u)
#define SBSP_LIM_PLANES  65536u
#define SBSP_LIM_VERTS   65536u
#define SBSP_LIM_INDICES 65536u
#define SBSP_LIM_FACES   32769u
#define SBSP_LIM_LINKS   65536u
#define SBSP_LIM_AREAS   4096u
#define SBSP_LIM_NODES   32768u

typedef struct sbsp_plane_s {
    float p[4];
} sbsp_plane_t;

typedef struct sbsp_vec3_s {
    float v[3];
} sbsp_vec3_t;

typedef struct sbsp_face_s {
    uint16_t plane;
    uint16_t count;
    uint16_t first_idx;
    int16_t  front;
    int16_t  back;
    int16_t  center[3];
} sbsp_face_t;

typedef struct sbsp_area_s {
    uint16_t degree;
    uint16_t first_link;
    uint16_t kind;
    uint16_t slot;
} sbsp_area_t;

typedef struct sbsp_node_s {
    uint32_t plane;
    int16_t  front;
    int16_t  back;
} sbsp_node_t;

typedef struct sbsp_builder_s {
    sbsp_plane_t *planes;
    size_t plane_count, plane_cap;

    sbsp_vec3_t *verts;
    size_t vert_count, vert_cap;

    int32_t *indices;
    size_t index_count, index_cap;

    sbsp_face_t *faces;
    size_t face_count, face_cap;

    int32_t *links;
    size_t link_count, link_cap;

    sbsp_area_t *areas;
    size_t area_count, area_cap;

    sbsp_node_t *nodes;
    size_t node_count, node_cap;

    int oom;
} sbsp_builder_t;

static void sb_init(sbsp_builder_t *b)
{
    memset(b, 0, sizeof(*b));
}

static void sb_free(sbsp_builder_t *b)
{
    free(b->planes);
    free(b->verts);
    free(b->indices);
    free(b->faces);
    free(b->links);
    free(b->areas);
    free(b->nodes);
    memset(b, 0, sizeof(*b));
}

#define SB_PUSH_IMPL(fn_name, elem_t, arr_field, cnt_field, cap_field)          \
static size_t fn_name(sbsp_builder_t *b, elem_t val)                            \
{                                                                               \
    if (b->oom) return 0u;                                                      \
    if (b->cnt_field == b->cap_field) {                                         \
        size_t ncap = b->cap_field ? b->cap_field * 2u : 32u;                   \
        elem_t *p = (elem_t *)realloc(b->arr_field, ncap * sizeof(elem_t));     \
        if (!p) { b->oom = 1; return 0u; }                                      \
        b->arr_field = p;                                                       \
        b->cap_field = ncap;                                                    \
    }                                                                           \
    b->arr_field[b->cnt_field] = val;                                           \
    return b->cnt_field++;                                                      \
}

SB_PUSH_IMPL(sb_add_plane, sbsp_plane_t, planes, plane_count, plane_cap)
SB_PUSH_IMPL(sb_add_vert,  sbsp_vec3_t,  verts,  vert_count,  vert_cap)
SB_PUSH_IMPL(sb_add_index, int32_t,      indices, index_count, index_cap)
SB_PUSH_IMPL(sb_add_face,  sbsp_face_t,  faces,  face_count,  face_cap)
SB_PUSH_IMPL(sb_add_link,  int32_t,      links,  link_count,  link_cap)
SB_PUSH_IMPL(sb_add_area,  sbsp_area_t,  areas,  area_count,  area_cap)
SB_PUSH_IMPL(sb_add_node,  sbsp_node_t,  nodes,  node_count,  node_cap)

static int sb_sound_at(const sbsp_plane_t *planes, const sbsp_node_t *nodes, size_t node_count,
                       const float pt[3], int *out_area)
{
    int cur = 1;
    for (size_t step = 0; step <= node_count; step++) {
        if (cur <= 0) {
            *out_area = -cur;
            return 1;
        }
        if ((size_t)cur >= node_count) return 0;
        const sbsp_node_t *nd = &nodes[cur];
        const float *p = planes[nd->plane].p;
        float dist = p[0] * pt[0] + p[1] * pt[1] + p[2] * pt[2] + p[3];
        cur = (dist >= 0.0f) ? (int)nd->front : (int)nd->back;
    }
    return 0;
}

/* --------------------------------------------------------------------------
 * 1. Disjoint Zone Box KD-BSP Partitioner
 * -------------------------------------------------------------------------- */

typedef struct zone_item_s {
    float b[6];
    uint16_t slot;
} zone_item_t;

static int cmp_float_asc(const void *a, const void *b)
{
    float fa = *(const float *)a;
    float fb = *(const float *)b;
    return (fa < fb) ? -1 : ((fa > fb) ? 1 : 0);
}

static int16_t build_zone_kd(sbsp_builder_t *sb, const zone_item_t *zones,
                             const int *ids, size_t id_count,
                             const float lo[3], const float hi[3], int *out_err)
{
    if (*out_err || sb->oom) return 0;
    if (id_count == 0u) return 0;
    if (id_count == 1u) {
        const float *zb = zones[ids[0]].b;
        if (zb[0] <= lo[0] + 1e-4f && zb[1] <= lo[1] + 1e-4f && zb[2] <= lo[2] + 1e-4f &&
            zb[3] >= hi[0] - 1e-4f && zb[4] >= hi[1] - 1e-4f && zb[5] >= hi[2] - 1e-4f) {
            return (int16_t)(-(ids[0] + 1));
        }
    }

    int best_found = 0;
    size_t best_score = (size_t)-1;
    int best_axis = 0;
    float best_cut = 0.0f;

    float *coords = (float *)malloc((id_count * 2u + 2u) * sizeof(float));
    if (!coords) { *out_err = 1; return 0; }

    for (int axis = 0; axis < 3; axis++) {
        size_t nc = 0;
        for (size_t i = 0; i < id_count; i++) {
            float c0 = zones[ids[i]].b[axis];
            float c1 = zones[ids[i]].b[axis + 3];
            if (c0 > lo[axis] + 1e-4f && c0 < hi[axis] - 1e-4f) coords[nc++] = c0;
            if (c1 > lo[axis] + 1e-4f && c1 < hi[axis] - 1e-4f) coords[nc++] = c1;
        }
        if (nc == 0u) continue;
        qsort(coords, nc, sizeof(float), cmp_float_asc);

        for (size_t ci = 0; ci < nc; ci++) {
            float cut = coords[ci];
            if (ci > 0u && fabsf(cut - coords[ci - 1u]) <= 1e-4f) continue;
            size_t front_n = 0, back_n = 0;
            for (size_t k = 0; k < id_count; k++) {
                if (zones[ids[k]].b[axis + 3] > cut + 1e-4f) front_n++;
                if (zones[ids[k]].b[axis] < cut - 1e-4f) back_n++;
            }
            size_t diff = (front_n > back_n) ? (front_n - back_n) : (back_n - front_n);
            size_t score = (front_n + back_n) * (id_count + 1u) + diff;
            if (!best_found || score < best_score) {
                best_found = 1;
                best_score = score;
                best_axis = axis;
                best_cut = cut;
            }
        }
    }
    free(coords);

    if (!best_found || sb->node_count >= SBSP_LIM_NODES) {
        *out_err = 1;
        return 0;
    }

    sbsp_plane_t pl;
    memset(&pl, 0, sizeof(pl));
    pl.p[best_axis] = 1.0f;
    pl.p[3] = -best_cut;
    uint32_t plane_idx = (uint32_t)sb_add_plane(sb, pl);

    sbsp_node_t placeholder = { plane_idx, 0, 0 };
    size_t node_idx = sb_add_node(sb, placeholder);

    int *f_ids = (int *)malloc(id_count * sizeof(int));
    int *b_ids = (int *)malloc(id_count * sizeof(int));
    if (!f_ids || !b_ids) {
        free(f_ids);
        free(b_ids);
        *out_err = 1;
        return 0;
    }
    size_t fn = 0, bn = 0;
    for (size_t k = 0; k < id_count; k++) {
        if (zones[ids[k]].b[best_axis + 3] > best_cut + 1e-4f) f_ids[fn++] = ids[k];
        if (zones[ids[k]].b[best_axis] < best_cut - 1e-4f) b_ids[bn++] = ids[k];
    }

    float f_lo[3] = { lo[0], lo[1], lo[2] };
    float b_hi[3] = { hi[0], hi[1], hi[2] };
    f_lo[best_axis] = best_cut;
    b_hi[best_axis] = best_cut;

    int16_t front_child = build_zone_kd(sb, zones, f_ids, fn, f_lo, hi, out_err);
    int16_t back_child  = build_zone_kd(sb, zones, b_ids, bn, lo, b_hi, out_err);
    free(f_ids);
    free(b_ids);

    if (!sb->oom && node_idx < sb->node_count) {
        sb->nodes[node_idx].front = front_child;
        sb->nodes[node_idx].back  = back_child;
    }
    return (int16_t)node_idx;
}

static int clamp_i16(int v)
{
    if (v < -32768) return -32768;
    if (v > 32767) return 32767;
    return v;
}

int world_compile_sbsp(const float room_bounds[6],
                       const df_world_sound_zone_t *zones, size_t zone_count,
                       w_buf_t *out_sbsp, df_diag_list_t *diags)
{
    if (!room_bounds || !out_sbsp) return 0;
    for (int k = 0; k < 3; k++) {
        if (!(room_bounds[k + 3] > room_bounds[k])) {
            df_diag_add(diags, 3, DF_SEV_ERROR, "SBSP_BAD_BOUNDS", "", 0,
                        "Acoustic SBSP requires non-empty room bounds.");
            return 0;
        }
    }

    sbsp_builder_t sb;
    sb_init(&sb);

    /* Index 0 dummy records across vertices, faces, areas, and nodes. */
    sbsp_vec3_t zvert = { { 0.0f, 0.0f, 0.0f } };
    sbsp_face_t zface;
    memset(&zface, 0, sizeof(zface));
    sbsp_area_t zarea = { 0, 0, 0, 0 };
    sbsp_node_t znode = { 0, 0, 0 };
    sb_add_vert(&sb, zvert);
    sb_add_face(&sb, zface);
    sb_add_area(&sb, zarea);
    sb_add_node(&sb, znode);

    zone_item_t single_zone;
    zone_item_t *zlist = NULL;
    size_t zcount = 0u;

    if (!zones || zone_count <= 1u) {
        /* Canonical 6-plane box shell around room_bounds -> area -1, void 0. */
        uint16_t slot = (zones && zone_count == 1u) ? zones[0].environment_slot : 1u;
        memcpy(single_zone.b, room_bounds, sizeof(single_zone.b));
        single_zone.slot = slot;
        zlist = &single_zone;
        zcount = 1u;

        const float planes6[6][4] = {
            {  1.0f,  0.0f,  0.0f, -room_bounds[0] },
            { -1.0f,  0.0f,  0.0f,  room_bounds[3] },
            {  0.0f,  1.0f,  0.0f, -room_bounds[1] },
            {  0.0f, -1.0f,  0.0f,  room_bounds[4] },
            {  0.0f,  0.0f,  1.0f, -room_bounds[2] },
            {  0.0f,  0.0f, -1.0f,  room_bounds[5] }
        };
        for (int i = 0; i < 6; i++) {
            sbsp_plane_t pl;
            memcpy(pl.p, planes6[i], sizeof(pl.p));
            uint32_t pidx = (uint32_t)sb_add_plane(&sb, pl);
            sbsp_node_t nd;
            nd.plane = pidx;
            nd.front = (i < 5) ? (int16_t)(i + 2) : (int16_t)-1;
            nd.back  = 0;
            sb_add_node(&sb, nd);
        }
    } else {
        if (zone_count > 4095u) {
            sb_free(&sb);
            df_diag_add(diags, 3, DF_SEV_ERROR, "SBSP_TOO_MANY_ZONES", "", 0,
                        "Sound zone count exceeds SND v11 4095 area limit.");
            return 0;
        }
        zlist = (zone_item_t *)malloc(zone_count * sizeof(zone_item_t));
        int *all_ids = (int *)malloc(zone_count * sizeof(int));
        if (!zlist || !all_ids) {
            free(zlist);
            free(all_ids);
            sb_free(&sb);
            return 0;
        }
        zcount = zone_count;
        for (size_t i = 0; i < zcount; i++) {
            for (int k = 0; k < 3; k++) {
                float lo = zones[i].bounds[k];
                float hi = zones[i].bounds[k + 3];
                if (lo < room_bounds[k]) lo = room_bounds[k];
                if (hi > room_bounds[k + 3]) hi = room_bounds[k + 3];
                zlist[i].b[k] = lo;
                zlist[i].b[k + 3] = hi;
            }
            zlist[i].slot = zones[i].environment_slot;
            if (!(zlist[i].b[3] > zlist[i].b[0] &&
                  zlist[i].b[4] > zlist[i].b[1] &&
                  zlist[i].b[5] > zlist[i].b[2])) {
                free(zlist);
                free(all_ids);
                sb_free(&sb);
                df_diag_add(diags, 3, DF_SEV_ERROR, "SBSP_EMPTY_ZONE", "", 0,
                            "Sound zone has empty volume inside room bounds.");
                return 0;
            }
            /* Check pairwise interior overlap against earlier zones. */
            for (size_t j = 0; j < i; j++) {
                if (zlist[i].b[0] < zlist[j].b[3] - 1e-3f && zlist[i].b[3] > zlist[j].b[0] + 1e-3f &&
                    zlist[i].b[1] < zlist[j].b[4] - 1e-3f && zlist[i].b[4] > zlist[j].b[1] + 1e-3f &&
                    zlist[i].b[2] < zlist[j].b[5] - 1e-3f && zlist[i].b[5] > zlist[j].b[2] + 1e-3f) {
                    free(zlist);
                    free(all_ids);
                    sb_free(&sb);
                    df_diag_add(diags, 3, DF_SEV_ERROR, "SBSP_OVERLAPPING_ZONES", "", 0,
                                "Multi-zone SBSP requires non-overlapping sound zone interiors.");
                    return 0;
                }
            }
            all_ids[i] = (int)i;
        }

        float inf_lo[3] = { -FLT_MAX, -FLT_MAX, -FLT_MAX };
        float inf_hi[3] = {  FLT_MAX,  FLT_MAX,  FLT_MAX };
        int kd_err = 0;
        build_zone_kd(&sb, zlist, all_ids, zcount, inf_lo, inf_hi, &kd_err);
        free(all_ids);
        if (kd_err || sb.oom) {
            if (zlist != &single_zone) free(zlist);
            sb_free(&sb);
            df_diag_add(diags, 3, DF_SEV_ERROR, "SBSP_KD_FAILED", "", 0,
                        "Failed to build multi-zone acoustic KD-BSP tree.");
            return 0;
        }
    }

    /* Emit shared box-face 4-vertex portals between touching zones (zcount >= 2). */
    int32_t **area_inc = (int32_t **)calloc(zcount, sizeof(int32_t *));
    size_t *area_deg = (size_t *)calloc(zcount, sizeof(size_t));
    size_t *area_cap = (size_t *)calloc(zcount, sizeof(size_t));
    if (!area_inc || !area_deg || !area_cap) {
        free(area_inc);
        free(area_deg);
        free(area_cap);
        if (zlist != &single_zone) free(zlist);
        sb_free(&sb);
        return 0;
    }

    for (size_t i = 0; i < zcount; i++) {
        for (size_t j = 0; j < i; j++) {
            const float *a = zlist[i].b;
            const float *b = zlist[j].b;
            float lo[3], hi[3];
            int eq_axes = 0;
            int eq_ax = -1;
            int disjoint = 0;
            for (int k = 0; k < 3; k++) {
                lo[k] = (a[k] > b[k]) ? a[k] : b[k];
                hi[k] = (a[k + 3] < b[k + 3]) ? a[k + 3] : b[k + 3];
                if (hi[k] < lo[k] - 1e-3f) { disjoint = 1; break; }
                if (fabsf(hi[k] - lo[k]) <= 1e-3f) {
                    float mid = 0.5f * (lo[k] + hi[k]);
                    lo[k] = mid;
                    hi[k] = mid;
                    eq_axes++;
                    eq_ax = k;
                }
            }
            if (disjoint || eq_axes != 1 || eq_ax < 0) continue;

            int u_ax = (eq_ax == 0) ? 1 : 0;
            int v_ax = (eq_ax == 2) ? 1 : 2;
            float ring[4][3];
            for (int r = 0; r < 4; r++) {
                ring[r][0] = lo[0];
                ring[r][1] = lo[1];
                ring[r][2] = lo[2];
            }
            ring[1][u_ax] = hi[u_ax];
            ring[2][u_ax] = hi[u_ax];
            ring[2][v_ax] = hi[v_ax];
            ring[3][v_ax] = hi[v_ax];

            float center[3] = {
                0.25f * (ring[0][0] + ring[1][0] + ring[2][0] + ring[3][0]),
                0.25f * (ring[0][1] + ring[1][1] + ring[2][1] + ring[3][1]),
                0.25f * (ring[0][2] + ring[1][2] + ring[2][2] + ring[3][2])
            };
            /* Clockwise normal: normalize(cross(ring[2] - ring[0], ring[1] - ring[0])) */
            float d2[3] = { ring[2][0] - ring[0][0], ring[2][1] - ring[0][1], ring[2][2] - ring[0][2] };
            float d1[3] = { ring[1][0] - ring[0][0], ring[1][1] - ring[0][1], ring[1][2] - ring[0][2] };
            float nrm[3] = {
                d2[1] * d1[2] - d2[2] * d1[1],
                d2[2] * d1[0] - d2[0] * d1[2],
                d2[0] * d1[1] - d2[1] * d1[0]
            };
            float nlen = sqrtf(nrm[0] * nrm[0] + nrm[1] * nrm[1] + nrm[2] * nrm[2]);
            if (nlen <= 1e-6f) continue;
            nrm[0] /= nlen; nrm[1] /= nlen; nrm[2] /= nlen;

            int front_id = (int)(i + 1u);
            int back_id  = (int)(j + 1u);
            float p_pos[3] = { center[0] + 0.1f * nrm[0], center[1] + 0.1f * nrm[1], center[2] + 0.1f * nrm[2] };
            float p_neg[3] = { center[0] - 0.1f * nrm[0], center[1] - 0.1f * nrm[1], center[2] - 0.1f * nrm[2] };
            int s_pos = 0, s_neg = 0;
            if (!sb_sound_at(sb.planes, sb.nodes, sb.node_count, p_pos, &s_pos) ||
                !sb_sound_at(sb.planes, sb.nodes, sb.node_count, p_neg, &s_neg)) {
                continue;
            }
            if (s_pos == back_id && s_neg == front_id) {
                nrm[0] = -nrm[0]; nrm[1] = -nrm[1]; nrm[2] = -nrm[2];
                float tmp[3];
                memcpy(tmp, ring[0], 12u); memcpy(ring[0], ring[3], 12u); memcpy(ring[3], tmp, 12u);
                memcpy(tmp, ring[1], 12u); memcpy(ring[1], ring[2], 12u); memcpy(ring[2], tmp, 12u);
            } else if (!(s_pos == front_id && s_neg == back_id)) {
                continue;
            }

            if (area_deg[i] >= 128u || area_deg[j] >= 128u) continue;

            uint16_t f_idx = (uint16_t)sb.face_count;
            sbsp_plane_t fpl;
            fpl.p[0] = nrm[0];
            fpl.p[1] = nrm[1];
            fpl.p[2] = nrm[2];
            fpl.p[3] = -(nrm[0] * center[0] + nrm[1] * center[1] + nrm[2] * center[2]);
            uint16_t pl_idx = (uint16_t)sb_add_plane(&sb, fpl);
            uint16_t first_idx = (uint16_t)sb.index_count;

            for (int r = 0; r < 4; r++) {
                sbsp_vec3_t vv = { { ring[r][0], ring[r][1], ring[r][2] } };
                int32_t v_idx = (int32_t)sb_add_vert(&sb, vv);
                sb_add_index(&sb, v_idx);
            }

            sbsp_face_t fc;
            fc.plane = pl_idx;
            fc.count = 4u;
            fc.first_idx = first_idx;
            fc.front = (int16_t)front_id;
            fc.back  = (int16_t)back_id;
            fc.center[0] = (int16_t)clamp_i16((int)center[0]);
            fc.center[1] = (int16_t)clamp_i16((int)center[1]);
            fc.center[2] = (int16_t)clamp_i16((int)center[2]);
            sb_add_face(&sb, fc);

            if (area_deg[i] == area_cap[i]) {
                size_t nc = area_cap[i] ? area_cap[i] * 2u : 8u;
                area_inc[i] = (int32_t *)realloc(area_inc[i], nc * sizeof(int32_t));
                area_cap[i] = nc;
            }
            if (area_deg[j] == area_cap[j]) {
                size_t nc = area_cap[j] ? area_cap[j] * 2u : 8u;
                area_inc[j] = (int32_t *)realloc(area_inc[j], nc * sizeof(int32_t));
                area_cap[j] = nc;
            }
            if (area_inc[i]) area_inc[i][area_deg[i]++] = (int32_t)f_idx;
            if (area_inc[j]) area_inc[j][area_deg[j]++] = -(int32_t)f_idx;
        }
    }

    uint32_t max_slot = 0u;
    for (size_t i = 0; i < zcount; i++) {
        sbsp_area_t ar;
        ar.degree = (uint16_t)area_deg[i];
        ar.first_link = (uint16_t)sb.link_count;
        ar.kind = 0u;
        ar.slot = zlist[i].slot;
        if ((uint32_t)ar.slot > max_slot) max_slot = (uint32_t)ar.slot;
        sb_add_area(&sb, ar);
        for (size_t k = 0; k < area_deg[i]; k++) {
            sb_add_link(&sb, area_inc[i][k]);
        }
        free(area_inc[i]);
    }
    free(area_inc);
    free(area_deg);
    free(area_cap);
    if (zlist != &single_zone) free(zlist);

    if (sb.oom ||
        sb.plane_count > SBSP_LIM_PLANES ||
        sb.vert_count > SBSP_LIM_VERTS ||
        sb.index_count > SBSP_LIM_INDICES ||
        sb.face_count > SBSP_LIM_FACES ||
        sb.link_count > SBSP_LIM_LINKS ||
        sb.area_count > SBSP_LIM_AREAS ||
        sb.node_count > SBSP_LIM_NODES) {
        sb_free(&sb);
        df_diag_add(diags, 3, DF_SEV_ERROR, "SBSP_LIMIT_EXCEEDED", "", 0,
                    "Acoustic SBSP table count exceeded SND v11 engine limit.");
        return 0;
    }

    /* Serialize big-endian SND v11 binary. */
    static const uint8_t k_snd_magic[4] = { 'S', 'N', 'D', 0x0B };
    w_buf_put(out_sbsp, k_snd_magic, 4u);

    w_buf_u32be(out_sbsp, (uint32_t)sb.plane_count);
    for (size_t i = 0; i < sb.plane_count; i++) {
        for (int k = 0; k < 4; k++) w_buf_f32be(out_sbsp, sb.planes[i].p[k]);
    }

    w_buf_u32be(out_sbsp, (uint32_t)sb.vert_count);
    for (size_t i = 0; i < sb.vert_count; i++) {
        for (int k = 0; k < 3; k++) w_buf_f32be(out_sbsp, sb.verts[i].v[k]);
    }

    w_buf_u32be(out_sbsp, (uint32_t)sb.index_count);
    for (size_t i = 0; i < sb.index_count; i++) {
        w_buf_i32be(out_sbsp, sb.indices[i]);
    }

    w_buf_u32be(out_sbsp, (uint32_t)sb.face_count);
    for (size_t i = 0; i < sb.face_count; i++) {
        const sbsp_face_t *fc = &sb.faces[i];
        w_buf_u16be(out_sbsp, fc->plane);
        w_buf_u16be(out_sbsp, fc->count);
        w_buf_u16be(out_sbsp, fc->first_idx);
        w_buf_i16be(out_sbsp, fc->front);
        w_buf_i16be(out_sbsp, fc->back);
        w_buf_i16be(out_sbsp, fc->center[0]);
        w_buf_i16be(out_sbsp, fc->center[1]);
        w_buf_i16be(out_sbsp, fc->center[2]);
    }

    w_buf_u32be(out_sbsp, (uint32_t)sb.link_count);
    for (size_t i = 0; i < sb.link_count; i++) {
        w_buf_i32be(out_sbsp, sb.links[i]);
    }

    w_buf_u32be(out_sbsp, (uint32_t)sb.area_count);
    for (size_t i = 0; i < sb.area_count; i++) {
        const sbsp_area_t *ar = &sb.areas[i];
        w_buf_u16be(out_sbsp, ar->degree);
        w_buf_u16be(out_sbsp, ar->first_link);
        w_buf_u16be(out_sbsp, ar->kind);
        w_buf_u16be(out_sbsp, ar->slot);
    }

    w_buf_u32be(out_sbsp, (uint32_t)sb.node_count);
    for (size_t i = 0; i < sb.node_count; i++) {
        const sbsp_node_t *nd = &sb.nodes[i];
        w_buf_u32be(out_sbsp, nd->plane);
        w_buf_i16be(out_sbsp, nd->front);
        w_buf_i16be(out_sbsp, nd->back);
    }

    w_buf_u32be(out_sbsp, max_slot + 1u); /* environments */
    w_buf_u32be(out_sbsp, 0u);            /* doors */
    w_buf_put(out_sbsp, k_snd_magic, 4u);

    sb_free(&sb);
    return !out_sbsp->oom;
}

/* --------------------------------------------------------------------------
 * 2. Offline SND v11 (.sbsp) Structural Verifier
 * -------------------------------------------------------------------------- */

static int sbsp_dfs_tree(uint32_t idx, const sbsp_node_t *nodes, uint32_t node_count,
                         uint32_t area_count, uint8_t *node_state, uint8_t *area_seen)
{
    if (idx == 0u || idx >= node_count) return 0;
    if (node_state[idx] == 1u) return 0; /* cycle */
    if (node_state[idx] == 2u) return 0; /* strict tree (unmerged module has no shared nodes) */
    node_state[idx] = 1u;

    int16_t ch[2] = { nodes[idx].front, nodes[idx].back };
    for (int c = 0; c < 2; c++) {
        if (ch[c] > 0) {
            if ((uint32_t)ch[c] >= node_count) return 0;
            if (!sbsp_dfs_tree((uint32_t)ch[c], nodes, node_count, area_count, node_state, area_seen)) return 0;
        } else if (ch[c] < 0) {
            uint32_t a = (uint32_t)(-ch[c]);
            if (a == 0u || a >= area_count) return 0;
            area_seen[a] = 1u;
        }
    }
    node_state[idx] = 2u;
    return 1;
}

int df_validate_sbsp_bytes(const uint8_t *bytes, size_t len, df_sbsp_info_t *out_info, df_diag_list_t *diags)
{
    if (out_info) memset(out_info, 0, sizeof(*out_info));
    if (!bytes || len < 44u || len > SBSP_MAX_BYTES ||
        memcmp(bytes, "SND\x0b", 4u) != 0) {
        df_diag_add(diags, 3, DF_SEV_ERROR, "SBSP_BAD_MAGIC", "", 0,
                    "Invalid or missing SND v11 header magic.");
        return 0;
    }

    size_t pos = 4u;
    const size_t strides[7] = { 16u, 12u, 4u, 16u, 4u, 8u, 8u };
    const uint32_t limits[7] = {
        SBSP_LIM_PLANES, SBSP_LIM_VERTS, SBSP_LIM_INDICES,
        SBSP_LIM_FACES, SBSP_LIM_LINKS, SBSP_LIM_AREAS, SBSP_LIM_NODES
    };
    uint32_t counts[7];
    const uint8_t *ptrs[7];

    for (int t = 0; t < 7; t++) {
        if (pos + 4u > len) {
            df_diag_add(diags, 3, DF_SEV_ERROR, "SBSP_TRUNCATED", "", 0, "Truncated SND table count.");
            return 0;
        }
        counts[t] = w_rd_u32be(bytes + pos);
        pos += 4u;
        if (counts[t] > limits[t]) {
            df_diag_add(diags, 3, DF_SEV_ERROR, "SBSP_TABLE_LIMIT", "", 0, "SND table exceeds engine limit.");
            return 0;
        }
        size_t tbytes = (size_t)counts[t] * strides[t];
        if (pos + tbytes > len) {
            df_diag_add(diags, 3, DF_SEV_ERROR, "SBSP_TRUNCATED", "", 0, "Truncated SND table payload.");
            return 0;
        }
        ptrs[t] = bytes + pos;
        pos += tbytes;
    }

    if (pos + 12u != len) {
        df_diag_add(diags, 3, DF_SEV_ERROR, "SBSP_TRAILER_SIZE", "", 0,
                    "SND trailer size mismatch or trailing bytes.");
        return 0;
    }
    uint32_t environments = w_rd_u32be(bytes + pos);
    uint32_t doors        = w_rd_u32be(bytes + pos + 4u);
    if (memcmp(bytes + pos + 8u, "SND\x0b", 4u) != 0) {
        df_diag_add(diags, 3, DF_SEV_ERROR, "SBSP_BAD_TRAILER", "", 0, "Missing SND v11 trailer magic.");
        return 0;
    }
    if (counts[0] == 0u || counts[1] == 0u || counts[3] == 0u ||
        counts[5] < 2u || counts[6] < 2u ||
        environments < 1u || environments > 65535u || doors != 0u) {
        df_diag_add(diags, 3, DF_SEV_ERROR, "SBSP_BAD_COUNTS", "", 0,
                    "Invalid SND v11 table or environment/door counts.");
        return 0;
    }

    /* Unpack planes, verts, faces, areas, nodes for structural & geometric validation. */
    sbsp_plane_t *planes = (sbsp_plane_t *)malloc(counts[0] * sizeof(sbsp_plane_t));
    sbsp_vec3_t  *verts  = (sbsp_vec3_t *)malloc(counts[1] * sizeof(sbsp_vec3_t));
    sbsp_face_t  *faces  = (sbsp_face_t *)malloc(counts[3] * sizeof(sbsp_face_t));
    sbsp_area_t  *areas  = (sbsp_area_t *)malloc(counts[5] * sizeof(sbsp_area_t));
    sbsp_node_t  *nodes  = (sbsp_node_t *)malloc(counts[6] * sizeof(sbsp_node_t));
    uint8_t *node_state  = (uint8_t *)calloc(counts[6], 1u);
    uint8_t *area_seen   = (uint8_t *)calloc(counts[5], 1u);
    uint8_t *pos_sign    = (uint8_t *)calloc(counts[3], 1u);
    uint8_t *neg_sign    = (uint8_t *)calloc(counts[3], 1u);

    int ok = (planes && verts && faces && areas && nodes && node_state && area_seen && pos_sign && neg_sign);
    if (!ok) goto cleanup;

    for (uint32_t i = 0; i < counts[0]; i++) {
        for (int k = 0; k < 4; k++) {
            planes[i].p[k] = w_rd_f32be(ptrs[0] + (size_t)i * 16u + (size_t)k * 4u);
            if (!isfinite(planes[i].p[k])) { ok = 0; break; }
        }
        float n2 = planes[i].p[0] * planes[i].p[0] +
                   planes[i].p[1] * planes[i].p[1] +
                   planes[i].p[2] * planes[i].p[2];
        if (fabsf(n2 - 1.0f) > 1e-3f) ok = 0;
    }
    for (uint32_t i = 0; i < counts[1] && ok; i++) {
        for (int k = 0; k < 3; k++) {
            verts[i].v[k] = w_rd_f32be(ptrs[1] + (size_t)i * 12u + (size_t)k * 4u);
            if (!isfinite(verts[i].v[k])) ok = 0;
        }
    }
    if (ok && (verts[0].v[0] != 0.0f || verts[0].v[1] != 0.0f || verts[0].v[2] != 0.0f)) ok = 0;

    for (uint32_t i = 0; i < counts[2] && ok; i++) {
        int32_t vi = w_rd_i32be(ptrs[2] + (size_t)i * 4u);
        if (vi <= 0 || (uint32_t)vi >= counts[1]) ok = 0;
    }

    for (uint32_t i = 0; i < counts[3] && ok; i++) {
        const uint8_t *fp = ptrs[3] + (size_t)i * 16u;
        faces[i].plane     = w_rd_u16be(fp + 0u);
        faces[i].count     = w_rd_u16be(fp + 2u);
        faces[i].first_idx = w_rd_u16be(fp + 4u);
        faces[i].front     = w_rd_i16be(fp + 6u);
        faces[i].back      = w_rd_i16be(fp + 8u);
        faces[i].center[0] = w_rd_i16be(fp + 10u);
        faces[i].center[1] = w_rd_i16be(fp + 12u);
        faces[i].center[2] = w_rd_i16be(fp + 14u);
    }
    if (ok) {
        const sbsp_face_t *f0 = &faces[0];
        if (f0->plane || f0->count || f0->first_idx || f0->front || f0->back ||
            f0->center[0] || f0->center[1] || f0->center[2]) ok = 0;
    }

    for (uint32_t i = 0; i < counts[5] && ok; i++) {
        const uint8_t *ap = ptrs[5] + (size_t)i * 8u;
        areas[i].degree     = w_rd_u16be(ap + 0u);
        areas[i].first_link = w_rd_u16be(ap + 2u);
        areas[i].kind       = w_rd_u16be(ap + 4u);
        areas[i].slot       = w_rd_u16be(ap + 6u);
    }
    if (ok && (areas[0].degree || areas[0].first_link || areas[0].kind || areas[0].slot)) ok = 0;

    for (uint32_t i = 0; i < counts[6] && ok; i++) {
        const uint8_t *np = ptrs[6] + (size_t)i * 8u;
        nodes[i].plane = w_rd_u32be(np + 0u);
        nodes[i].front = w_rd_i16be(np + 4u);
        nodes[i].back  = w_rd_i16be(np + 6u);
        if (i > 0u && nodes[i].plane >= counts[0]) ok = 0;
    }
    if (ok && (nodes[0].plane || nodes[0].front || nodes[0].back)) ok = 0;

    if (!ok) {
        df_diag_add(diags, 3, DF_SEV_ERROR, "SBSP_BAD_RECORDS", "", 0,
                    "Invalid SND v11 geometry, plane normal, or sentinel record.");
        goto cleanup;
    }

    /* Validate tree reachability of all nodes 1..N-1 and areas 1..A-1. */
    if (!sbsp_dfs_tree(1u, nodes, counts[6], counts[5], node_state, area_seen)) {
        ok = 0;
    } else {
        for (uint32_t i = 1u; i < counts[6]; i++) if (node_state[i] != 2u) ok = 0;
        for (uint32_t a = 1u; a < counts[5]; a++) if (!area_seen[a]) ok = 0;
    }
    if (!ok) {
        df_diag_add(diags, 3, DF_SEV_ERROR, "SBSP_BAD_TREE", "", 0,
                    "Unreachable or cyclic SND v11 node/area in partition tree.");
        goto cleanup;
    }

    /* Validate area incidence lists & portal +/-0.1 plane classification. */
    uint32_t total_links = 0u;
    for (uint32_t a = 1u; a < counts[5] && ok; a++) {
        if (areas[a].degree > 128u ||
            (uint32_t)areas[a].first_link + (uint32_t)areas[a].degree > counts[4] ||
            areas[a].kind != 0u || areas[a].slot >= environments) {
            ok = 0;
            break;
        }
        total_links += areas[a].degree;
        for (uint32_t j = 0; j < areas[a].degree; j++) {
            int32_t ref = w_rd_i32be(ptrs[4] + (size_t)(areas[a].first_link + j) * 4u);
            uint32_t fidx = (uint32_t)(ref < 0 ? -ref : ref);
            if (ref == 0 || fidx >= counts[3]) { ok = 0; break; }
            if (ref > 0) {
                if (pos_sign[fidx] || (uint32_t)faces[fidx].front != a) { ok = 0; break; }
                pos_sign[fidx] = 1u;
            } else {
                if (neg_sign[fidx] || (uint32_t)faces[fidx].back != a) { ok = 0; break; }
                neg_sign[fidx] = 1u;
            }
        }
    }
    if (ok && total_links != counts[4]) ok = 0;

    uint32_t total_indices = 0u;
    for (uint32_t f = 1u; f < counts[3] && ok; f++) {
        const sbsp_face_t *fc = &faces[f];
        if (!pos_sign[f] || !neg_sign[f] ||
            fc->front <= 0 || fc->back <= 0 || fc->front == fc->back ||
            fc->plane >= counts[0] || fc->count < 3u || fc->count > 32u ||
            (uint32_t)fc->first_idx + (uint32_t)fc->count > counts[2]) {
            ok = 0;
            break;
        }
        total_indices += fc->count;
        float mean[3] = { 0.0f, 0.0f, 0.0f };
        const float *pl = planes[fc->plane].p;
        for (uint32_t r = 0; r < fc->count; r++) {
            int32_t vi = w_rd_i32be(ptrs[2] + (size_t)(fc->first_idx + r) * 4u);
            const float *vp = verts[vi].v;
            mean[0] += vp[0]; mean[1] += vp[1]; mean[2] += vp[2];
            float pdist = fabsf(vp[0] * pl[0] + vp[1] * pl[1] + vp[2] * pl[2] + pl[3]);
            if (pdist > 0.02f) { ok = 0; break; }
        }
        if (!ok) break;
        mean[0] /= (float)fc->count;
        mean[1] /= (float)fc->count;
        mean[2] /= (float)fc->count;
        float p_pos[3] = { mean[0] + 0.1f * pl[0], mean[1] + 0.1f * pl[1], mean[2] + 0.1f * pl[2] };
        float p_neg[3] = { mean[0] - 0.1f * pl[0], mean[1] - 0.1f * pl[1], mean[2] - 0.1f * pl[2] };
        int s_pos = 0, s_neg = 0;
        if (!sb_sound_at(planes, nodes, counts[6], p_pos, &s_pos) ||
            !sb_sound_at(planes, nodes, counts[6], p_neg, &s_neg) ||
            s_pos != (int)fc->front || s_neg != (int)fc->back) {
            ok = 0;
            break;
        }
    }
    if (ok && total_indices != counts[2]) ok = 0;

    if (!ok) {
        df_diag_add(diags, 3, DF_SEV_ERROR, "SBSP_BAD_PORTALS", "", 0,
                    "Invalid SND v11 portal incidence or +/-0.1 plane air classification.");
        goto cleanup;
    }

    if (out_info) {
        out_info->plane_count       = counts[0];
        out_info->vertex_count      = counts[1];
        out_info->portal_face_count = counts[3] - 1u;
        out_info->area_count        = counts[5];
        out_info->node_count        = counts[6];
        out_info->environment_count = environments;
    }

cleanup:
    free(planes);
    free(verts);
    free(faces);
    free(areas);
    free(nodes);
    free(node_state);
    free(area_seen);
    free(pos_sign);
    free(neg_sign);
    return ok;
}

int df_validate_sbsp_file(const char *path, df_sbsp_info_t *out_info, df_diag_list_t *diags)
{
    uint8_t *buf = NULL;
    size_t len = 0u;
    if (!w_read_file(path, &buf, &len)) {
        df_diag_add(diags, 3, DF_SEV_ERROR, "SBSP_READ_FAILED", path ? path : "", 0,
                    "Unable to read .sbsp file.");
        return 0;
    }
    int ok = df_validate_sbsp_bytes(buf, len, out_info, diags);
    free(buf);
    return ok;
}
