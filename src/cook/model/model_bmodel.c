/* model_bmodel.c -- Retail DOOM 2016 static .bmodel (v0x1b) compiler, reader,
 * tangent basis solver, automatic box/chart UV1 lightmap unwrapper, >65535-vert
 * surface chunker, and byte-preserving material slot rebinder.
 */
#define _CRT_SECURE_NO_WARNINGS
#include "model_internal.h"

#include <stdio.h>

static const uint8_t k_bmodel_editor_header[8] = { 0x1B, 0x4C, 0x4D, 0x42, 0x50, 0xE5, 0xBC, 0x05 };
static const uint8_t k_bmodel_magic4[4]        = { 0x1B, 0x4C, 0x4D, 0x42 };
static const uint8_t k_bmodel_descriptor[4]    = { 0x00, 0x01, 0x80, 0x1F };
static const float   k_bmodel_hfloats[10]      = { 1.0f, 1.0f, 1.0f, 0.0f, 0.0f, 0.0f, 1.0f, 1.0f, 0.0f, 0.0f };
static const uint8_t k_bmodel_tail8[8]         = { 0xFF, 0xFF, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00 };

/* ---------------- Tangent Basis Solver ---------------- */

void df_compute_tangents(uint32_t vert_count,
                         const float (*positions)[3],
                         const float (*uvs)[2],
                         const float (*normals)[3],
                         const uint32_t *indices,
                         uint32_t index_count,
                         float (*out_tangents)[3],
                         uint8_t *out_signs_u8)
{
    if (!vert_count || !positions || !uvs || !normals || !out_tangents || !out_signs_u8) return;
    double (*ts)[3] = (double (*)[3])calloc(vert_count, sizeof(*ts));
    double (*bs)[3] = (double (*)[3])calloc(vert_count, sizeof(*bs));
    if (!ts || !bs) {
        free(ts); free(bs);
        for (uint32_t i = 0; i < vert_count; ++i) {
            out_tangents[i][0] = 1.0f; out_tangents[i][1] = 0.0f; out_tangents[i][2] = 0.0f;
            out_signs_u8[i] = 0u;
        }
        return;
    }

    for (uint32_t f = 0; f + 2u < index_count; f += 3u) {
        uint32_t i0 = indices[f + 0u];
        uint32_t i1 = indices[f + 1u];
        uint32_t i2 = indices[f + 2u];
        if (i0 >= vert_count || i1 >= vert_count || i2 >= vert_count) continue;

        double e1[3] = {
            (double)positions[i1][0] - positions[i0][0],
            (double)positions[i1][1] - positions[i0][1],
            (double)positions[i1][2] - positions[i0][2]
        };
        double e2[3] = {
            (double)positions[i2][0] - positions[i0][0],
            (double)positions[i2][1] - positions[i0][1],
            (double)positions[i2][2] - positions[i0][2]
        };
        double d1[2] = { (double)uvs[i1][0] - uvs[i0][0], (double)uvs[i1][1] - uvs[i0][1] };
        double d2[2] = { (double)uvs[i2][0] - uvs[i0][0], (double)uvs[i2][1] - uvs[i0][1] };
        double det = d1[0] * d2[1] - d2[0] * d1[1];
        double inv = (fabs(det) > 1e-12) ? (1.0 / det) : 0.0;
        double sdir[3] = {
            (e1[0] * d2[1] - e2[0] * d1[1]) * inv,
            (e1[1] * d2[1] - e2[1] * d1[1]) * inv,
            (e1[2] * d2[1] - e2[2] * d1[1]) * inv
        };
        double tdir[3] = {
            (e2[0] * d1[0] - e1[0] * d2[0]) * inv,
            (e2[1] * d1[0] - e1[1] * d2[0]) * inv,
            (e2[2] * d1[0] - e1[2] * d2[0]) * inv
        };
        uint32_t tri[3] = { i0, i1, i2 };
        for (int k = 0; k < 3; ++k) {
            uint32_t vi = tri[k];
            ts[vi][0] += sdir[0]; ts[vi][1] += sdir[1]; ts[vi][2] += sdir[2];
            bs[vi][0] += tdir[0]; bs[vi][1] += tdir[1]; bs[vi][2] += tdir[2];
        }
    }

    for (uint32_t i = 0; i < vert_count; ++i) {
        double nx = normals[i][0], ny = normals[i][1], nz = normals[i][2];
        double nl = sqrt(nx * nx + ny * ny + nz * nz);
        if (nl > 1e-12) { nx /= nl; ny /= nl; nz /= nl; }
        else { nx = 0.0; ny = 0.0; nz = 1.0; }

        double dot_nt = ts[i][0] * nx + ts[i][1] * ny + ts[i][2] * nz;
        double tx = ts[i][0] - nx * dot_nt;
        double ty = ts[i][1] - ny * dot_nt;
        double tz = ts[i][2] - nz * dot_nt;
        double tl = sqrt(tx * tx + ty * ty + tz * tz);
        if (tl < 1e-8) {
            /* Pick perpendicular direction to smallest magnitude component of N. */
            int amin = 0;
            if (fabs(ny) < fabs(nx)) amin = 1;
            if (fabs(nz) < fabs( amin == 0 ? nx : ny )) amin = 2;
            double ax[3] = { amin == 0 ? 1.0 : 0.0, amin == 1 ? 1.0 : 0.0, amin == 2 ? 1.0 : 0.0 };
            tx = ny * ax[2] - nz * ax[1];
            ty = nz * ax[0] - nx * ax[2];
            tz = nx * ax[1] - ny * ax[0];
            tl = sqrt(tx * tx + ty * ty + tz * tz);
        }
        if (tl > 1e-12) { tx /= tl; ty /= tl; tz /= tl; }
        else { tx = 1.0; ty = 0.0; tz = 0.0; }

        out_tangents[i][0] = (float)tx;
        out_tangents[i][1] = (float)ty;
        out_tangents[i][2] = (float)tz;

        /* Handedness: ((N x T) . B >= 0) ? 128 : 0 (matches tangents.py). */
        double cx = ny * tz - nz * ty;
        double cy = nz * tx - nx * tz;
        double cz = nx * ty - ny * tx;
        double hand = cx * bs[i][0] + cy * bs[i][1] + cz * bs[i][2];
        out_signs_u8[i] = (hand >= 0.0) ? 128u : 0u;
    }

    free(ts);
    free(bs);
}

/* ---------------- Box/Chart UV1 Lightmap Unwrap ---------------- */

static int dominant_signed_axis(const float n[3])
{
    float ax = fabsf(n[0]), ay = fabsf(n[1]), az = fabsf(n[2]);
    if (ax >= ay && ax >= az) return (n[0] >= 0.0f) ? 0 : 1;
    if (ay >= ax && ay >= az) return (n[1] >= 0.0f) ? 2 : 3;
    return (n[2] >= 0.0f) ? 4 : 5;
}

static void project_chart_axis_2d(int axis6, const float pos[3], float *out_u, float *out_v)
{
    switch (axis6) {
    case 0: *out_u =  pos[1]; *out_v = pos[2]; break; /* +X */
    case 1: *out_u = -pos[1]; *out_v = pos[2]; break; /* -X */
    case 2: *out_u = -pos[0]; *out_v = pos[2]; break; /* +Y */
    case 3: *out_u =  pos[0]; *out_v = pos[2]; break; /* -Y */
    case 4: *out_u =  pos[0]; *out_v = pos[1]; break; /* +Z */
    default:*out_u = -pos[0]; *out_v = pos[1]; break; /* -Z */
    }
}

/* Rebuilds a primitive with non-overlapping per-triangle-chart lightmap UV1 in [0, 1]^2.
 * Splits shared vertices across chart boundaries so no face bleeds across UV1 seams.
 */
static int unwrap_prim_uv1_charts(const df_scene_prim_t *src,
                                  df_scene_vertex_t **out_verts, uint32_t *out_vc,
                                  uint32_t **out_indices, uint32_t *out_ic)
{
    uint32_t tri_count = src->index_count / 3u;
    if (tri_count == 0) return 0;

    int *tri_axis = (int *)malloc((size_t)tri_count * sizeof(int));
    if (!tri_axis) return 0;

    /* Assign each triangle to one of 6 signed box-normal planes (connected planar chart grouping
     * further subdivides non-overlapping components via per-triangle or connected-component islands).
     * Connected-component flood fill over shared vertices within the same normal axis ensures two
     * parallel walls at the same coordinates never overlap in UV1! */
    uint32_t *vert_head = (uint32_t *)malloc((size_t)src->vert_count * sizeof(uint32_t));
    uint32_t *corner_next = (uint32_t *)malloc((size_t)src->index_count * sizeof(uint32_t));
    int *tri_chart = (int *)malloc((size_t)tri_count * sizeof(int));
    uint32_t *queue = (uint32_t *)malloc((size_t)tri_count * sizeof(uint32_t));
    if (!vert_head || !corner_next || !tri_chart || !queue) {
        free(tri_axis); free(vert_head); free(corner_next); free(tri_chart); free(queue);
        return 0;
    }

    for (uint32_t v = 0; v < src->vert_count; ++v) vert_head[v] = UINT32_MAX;
    for (uint32_t t = 0; t < tri_count; ++t) {
        tri_chart[t] = -1;
        uint32_t i0 = src->indices[t * 3u + 0u];
        uint32_t i1 = src->indices[t * 3u + 1u];
        uint32_t i2 = src->indices[t * 3u + 2u];
        const float *p0 = src->verts[i0].pos;
        const float *p1 = src->verts[i1].pos;
        const float *p2 = src->verts[i2].pos;
        float e1[3] = { p1[0] - p0[0], p1[1] - p0[1], p1[2] - p0[2] };
        float e2[3] = { p2[0] - p0[0], p2[1] - p0[1], p2[2] - p0[2] };
        float fn[3] = {
            e2[1] * e1[2] - e2[2] * e1[1],
            e2[2] * e1[0] - e2[0] * e1[2],
            e2[0] * e1[1] - e2[1] * e1[0]
        };
        tri_axis[t] = dominant_signed_axis(fn);
        for (uint32_t k = 0; k < 3u; ++k) {
            uint32_t c = t * 3u + k;
            uint32_t v = src->indices[c];
            corner_next[c] = vert_head[v];
            vert_head[v] = c;
        }
    }

    int chart_count = 0;
    for (uint32_t t = 0; t < tri_count; ++t) {
        if (tri_chart[t] >= 0) continue;
        int cid = chart_count++;
        int ax = tri_axis[t];
        tri_chart[t] = cid;
        uint32_t qh = 0, qt = 0;
        queue[qt++] = t;
        while (qh < qt) {
            uint32_t cur = queue[qh++];
            for (uint32_t k = 0; k < 3u; ++k) {
                uint32_t v = src->indices[cur * 3u + k];
                for (uint32_t c = vert_head[v]; c != UINT32_MAX; c = corner_next[c]) {
                    uint32_t nb = c / 3u;
                    if (tri_chart[nb] < 0 && tri_axis[nb] == ax) {
                        tri_chart[nb] = cid;
                        queue[qt++] = nb;
                    }
                }
            }
        }
    }

    free(vert_head);
    free(corner_next);
    free(queue);

    typedef struct chart_box_s {
        int axis;
        float umin, umax, vmin, vmax;
        float w, h;
        float pack_u, pack_v;
    } chart_box_t;

    chart_box_t *charts = (chart_box_t *)calloc((size_t)chart_count, sizeof(chart_box_t));
    if (!charts) { free(tri_axis); free(tri_chart); return 0; }
    for (int c = 0; c < chart_count; ++c) {
        charts[c].umin = charts[c].vmin = 1e30f;
        charts[c].umax = charts[c].vmax = -1e30f;
    }
    for (uint32_t t = 0; t < tri_count; ++t) {
        int c = tri_chart[t];
        charts[c].axis = tri_axis[t];
        for (uint32_t k = 0; k < 3u; ++k) {
            uint32_t vi = src->indices[t * 3u + k];
            float pu = 0.0f, pv = 0.0f;
            project_chart_axis_2d(charts[c].axis, src->verts[vi].pos, &pu, &pv);
            if (pu < charts[c].umin) charts[c].umin = pu;
            if (pu > charts[c].umax) charts[c].umax = pu;
            if (pv < charts[c].vmin) charts[c].vmin = pv;
            if (pv > charts[c].vmax) charts[c].vmax = pv;
        }
    }

    double total_area = 0.0;
    float max_w = 1e-3f;
    for (int c = 0; c < chart_count; ++c) {
        charts[c].w = charts[c].umax - charts[c].umin;
        charts[c].h = charts[c].vmax - charts[c].vmin;
        if (charts[c].w < 1e-3f) charts[c].w = 1e-3f;
        if (charts[c].h < 1e-3f) charts[c].h = 1e-3f;
        float pad = 0.04f * (charts[c].w > charts[c].h ? charts[c].w : charts[c].h);
        if (pad < 1e-3f) pad = 1e-3f;
        total_area += (double)(charts[c].w + pad) * (double)(charts[c].h + pad);
        if (charts[c].w + pad > max_w) max_w = charts[c].w + pad;
    }

    /* Shelf pack all charts into an atlas square, then normalize to [0.02, 0.98]^2. */
    float target_row_w = (float)sqrt(total_area * 1.25);
    if (target_row_w < max_w) target_row_w = max_w;
    float gutter = target_row_w * 0.015f;
    if (gutter < 1e-4f) gutter = 1e-4f;

    float cur_x = gutter, cur_y = gutter, row_h = 0.0f;
    float atlas_w = target_row_w + gutter * 2.0f;
    for (int c = 0; c < chart_count; ++c) {
        if (cur_x > gutter && cur_x + charts[c].w + gutter > atlas_w) {
            cur_x = gutter;
            cur_y += row_h + gutter;
            row_h = 0.0f;
        }
        charts[c].pack_u = cur_x;
        charts[c].pack_v = cur_y;
        cur_x += charts[c].w + gutter;
        if (cur_x > atlas_w) atlas_w = cur_x;
        if (charts[c].h > row_h) row_h = charts[c].h;
    }
    float atlas_h = cur_y + row_h + gutter;
    float atlas_span = (atlas_w > atlas_h) ? atlas_w : atlas_h;
    if (atlas_span < 1e-5f) atlas_span = 1.0f;

    /* Emit split vertices deduplicated per (orig_vert, chart_id) via last-seen cache per orig_vert. */
    int *last_chart = (int *)malloc((size_t)src->vert_count * sizeof(int));
    uint32_t *last_new_v = (uint32_t *)malloc((size_t)src->vert_count * sizeof(uint32_t));
    df_scene_vertex_t *nverts = (df_scene_vertex_t *)malloc((size_t)src->index_count * sizeof(df_scene_vertex_t));
    uint32_t *nindices = (uint32_t *)malloc((size_t)src->index_count * sizeof(uint32_t));
    if (!last_chart || !last_new_v || !nverts || !nindices) {
        free(tri_axis); free(tri_chart); free(charts);
        free(last_chart); free(last_new_v); free(nverts); free(nindices);
        return 0;
    }
    for (uint32_t v = 0; v < src->vert_count; ++v) last_chart[v] = -1;

    uint32_t nvc = 0;
    for (uint32_t t = 0; t < tri_count; ++t) {
        int c = tri_chart[t];
        for (uint32_t k = 0; k < 3u; ++k) {
            uint32_t ov = src->indices[t * 3u + k];
            if (last_chart[ov] == c) {
                nindices[t * 3u + k] = last_new_v[ov];
            } else {
                df_scene_vertex_t sv = src->verts[ov];
                float pu = 0.0f, pv = 0.0f;
                project_chart_axis_2d(charts[c].axis, sv.pos, &pu, &pv);
                sv.uv1[0] = 0.02f + 0.96f * ((charts[c].pack_u + (pu - charts[c].umin)) / atlas_span);
                sv.uv1[1] = 0.02f + 0.96f * ((charts[c].pack_v + (pv - charts[c].vmin)) / atlas_span);
                sv.has_uv1 = 1u;
                uint32_t nv_idx = nvc++;
                nverts[nv_idx] = sv;
                last_chart[ov] = c;
                last_new_v[ov] = nv_idx;
                nindices[t * 3u + k] = nv_idx;
            }
        }
    }

    free(tri_axis);
    free(tri_chart);
    free(charts);
    free(last_chart);
    free(last_new_v);

    *out_verts = nverts;
    *out_vc = nvc;
    *out_indices = nindices;
    *out_ic = tri_count * 3u;
    return 1;
}

/* ---------------- .bmodel Packing & Serialization ---------------- */

typedef struct bmodel_draw_chunk_s {
    char     material[256];
    uint8_t *verts_48;
    uint32_t nv;
    uint16_t *indices;
    uint32_t ni;
    float    bmin[3];
    float    bmax[3];
} bmodel_draw_chunk_t;

static void pack_bmodel_vertex(uint8_t dst[48],
                               const float pos[3], const float uv0[2],
                               const float norm[3], const float tan[3], uint8_t sign_u8,
                               const uint8_t color[4],
                               int has_uv1, const float uv1[2])
{
    df_wr_bef32(dst + 0x00, pos[0]);
    df_wr_bef32(dst + 0x04, pos[1]);
    df_wr_bef32(dst + 0x08, pos[2]);
    df_wr_bef32(dst + 0x0C, uv0[0]);
    df_wr_bef32(dst + 0x10, uv0[1]);
    dst[0x14] = df_pack_unit_u8(norm[0]);
    dst[0x15] = df_pack_unit_u8(norm[1]);
    dst[0x16] = df_pack_unit_u8(norm[2]);
    dst[0x17] = 0u;
    dst[0x18] = df_pack_unit_u8(tan[0]);
    dst[0x19] = df_pack_unit_u8(tan[1]);
    dst[0x1A] = df_pack_unit_u8(tan[2]);
    dst[0x1B] = sign_u8;
    memcpy(dst + 0x1C, color, 4u);
    if (has_uv1) {
        df_wr_bef32(dst + 0x20, uv1[0]);
        df_wr_bef32(dst + 0x24, uv1[1]);
    } else {
        memset(dst + 0x20, 0, 8u);
    }
    memcpy(dst + 0x28, k_bmodel_tail8, 8u);
}

static int serialize_bmodel_chunks(const bmodel_draw_chunk_t *chunks, uint32_t chunk_count,
                                   uint8_t **out_bytes, size_t *out_len)
{
    if (!chunks || !chunk_count) return 0;
    df_bytebuf_t b;
    df_bb_init(&b);
    df_bb_put(&b, k_bmodel_editor_header, 8u);
    df_bb_put_be32(&b, chunk_count);

    for (uint32_t i = 0; i < chunk_count; ++i) {
        const bmodel_draw_chunk_t *c = &chunks[i];
        size_t mlen = strlen(c->material);
        uint32_t mhash = df_model_crc32(c->material, mlen);
        df_bb_put_idstr(&b, c->material);
        df_bb_put_be32(&b, mhash);
        df_bb_put_be32(&b, 0xFFFFFFFFu);
        df_bb_put_zeros(&b, 8u);
        df_bb_put_be32(&b, c->nv);
        df_bb_put_be32(&b, c->ni);
        df_bb_put(&b, k_bmodel_descriptor, 4u);
        for (int hf = 0; hf < 10; ++hf) df_bb_put_bef32(&b, k_bmodel_hfloats[hf]);
        df_bb_put(&b, c->verts_48, (size_t)c->nv * 48u);
        for (uint32_t k = 0; k < c->ni; ++k) df_bb_put_be16(&b, c->indices[k]);
        for (int a = 0; a < 3; ++a) df_bb_put_bef32(&b, c->bmin[a]);
        for (int a = 0; a < 3; ++a) df_bb_put_bef32(&b, c->bmax[a]);
        df_bb_put_zeros(&b, 4u);
        df_bb_put(&b, k_bmodel_magic4, 4u);
    }

    /* Trailing material range table */
    df_bb_put_be32(&b, chunk_count);
    for (uint32_t i = 0; i < chunk_count; ++i) {
        df_bb_put_idstr(&b, chunks[i].material);
        df_bb_put_be32(&b, i);
        df_bb_put_be32(&b, 0u);
        df_bb_put_be32(&b, chunks[i].nv - 1u);
    }

    if (b.failed) { df_bb_free(&b); return 0; }
    *out_bytes = b.data;
    *out_len = b.len;
    return 1;
}

int df_cook_bmodel_from_scene(const df_scene_t *scene, const df_cook_model_req_t *req, df_diag_list_t *diags)
{
    if (!scene || scene->prim_count == 0) {
        df_diag_add(diags, 0, DF_SEV_ERROR, "DF_BMODEL_EMPTY_SCENE", req->input_path, 0, "Scene has no mesh primitives for .bmodel.");
        return 0;
    }

    bmodel_draw_chunk_t *chunks = NULL;
    uint32_t chunk_count = 0, chunk_cap = 0;

    for (uint32_t p = 0; p < scene->prim_count; ++p) {
        const df_scene_prim_t *pr = &scene->prims[p];
        if (pr->vert_count == 0 || pr->index_count < 3u) continue;

        const df_scene_vertex_t *vsrc = pr->verts;
        uint32_t vc = pr->vert_count;
        const uint32_t *isrc = pr->indices;
        uint32_t ic = pr->index_count;

        df_scene_vertex_t *uv1_verts = NULL;
        uint32_t *uv1_indices = NULL;
        if (req->auto_uv_unwrap_uv1) {
            if (unwrap_prim_uv1_charts(pr, &uv1_verts, &vc, &uv1_indices, &ic)) {
                vsrc = uv1_verts;
                isrc = uv1_indices;
            }
        }

        float (*pos_arr)[3] = (float (*)[3])malloc((size_t)vc * sizeof(*pos_arr));
        float (*uv0_arr)[2] = (float (*)[2])malloc((size_t)vc * sizeof(*uv0_arr));
        float (*nrm_arr)[3] = (float (*)[3])malloc((size_t)vc * sizeof(*nrm_arr));
        float (*tan_arr)[3] = (float (*)[3])malloc((size_t)vc * sizeof(*tan_arr));
        uint8_t *sgn_arr    = (uint8_t *)malloc((size_t)vc);
        for (uint32_t i = 0; i < vc; ++i) {
            memcpy(pos_arr[i], vsrc[i].pos, 12u);
            memcpy(uv0_arr[i], vsrc[i].uv0, 8u);
            memcpy(nrm_arr[i], vsrc[i].norm, 12u);
        }
        df_compute_tangents(vc,
                            (const float (*)[3])pos_arr,
                            (const float (*)[2])uv0_arr,
                            (const float (*)[3])nrm_arr,
                            isrc, ic, tan_arr, sgn_arr);

        char mat_resolved[256];
        df_model_resolve_material(pr->material, req->material_path, mat_resolved, sizeof(mat_resolved));

        /* Auto-split along whole-triangle boundaries whenever vc > 65535 (R-004). */
        uint32_t *remap = (uint32_t *)malloc((size_t)vc * sizeof(uint32_t));
        uint32_t tri_cursor = 0;
        uint32_t total_tris = ic / 3u;
        while (tri_cursor < total_tris) {
            for (uint32_t i = 0; i < vc; ++i) remap[i] = UINT32_MAX;
            uint32_t max_chunk_verts = vc < DF_BMODEL_MAX_SURF_VERTS ? vc : DF_BMODEL_MAX_SURF_VERTS;
            uint8_t *cverts = (uint8_t *)malloc((size_t)max_chunk_verts * 48u);
            uint16_t *cidx  = (uint16_t *)malloc((size_t)(total_tris - tri_cursor) * 3u * sizeof(uint16_t));
            uint32_t cnv = 0, cni = 0;
            float bmin[3] = { 1e30f, 1e30f, 1e30f };
            float bmax[3] = { -1e30f, -1e30f, -1e30f };

            while (tri_cursor < total_tris) {
                uint32_t t0 = isrc[tri_cursor * 3u + 0u];
                uint32_t t1 = isrc[tri_cursor * 3u + 1u];
                uint32_t t2 = isrc[tri_cursor * 3u + 2u];
                uint32_t need_new = (remap[t0] == UINT32_MAX ? 1u : 0u) +
                                    (t1 != t0 && remap[t1] == UINT32_MAX ? 1u : 0u) +
                                    (t2 != t0 && t2 != t1 && remap[t2] == UINT32_MAX ? 1u : 0u);
                if (cnv + need_new > DF_BMODEL_MAX_SURF_VERTS) break;

                uint32_t tri_v[3] = { t0, t1, t2 };
                for (int k = 0; k < 3; ++k) {
                    uint32_t ov = tri_v[k];
                    if (remap[ov] == UINT32_MAX) {
                        uint32_t lid = cnv++;
                        remap[ov] = lid;
                        const uint8_t white[4] = { 255u, 255u, 255u, 255u };
                        pack_bmodel_vertex(cverts + (size_t)lid * 48u,
                                           vsrc[ov].pos, vsrc[ov].uv0,
                                           vsrc[ov].norm, tan_arr[ov], sgn_arr[ov],
                                           white, vsrc[ov].has_uv1, vsrc[ov].uv1);
                        for (int a = 0; a < 3; ++a) {
                            if (vsrc[ov].pos[a] < bmin[a]) bmin[a] = vsrc[ov].pos[a];
                            if (vsrc[ov].pos[a] > bmax[a]) bmax[a] = vsrc[ov].pos[a];
                        }
                    }
                    cidx[cni++] = (uint16_t)remap[ov];
                }
                tri_cursor++;
            }

            if (cnv > 0 && cni >= 3u) {
                if (chunk_count == chunk_cap) {
                    chunk_cap = chunk_cap ? chunk_cap * 2u : 8u;
                    chunks = (bmodel_draw_chunk_t *)realloc(chunks, (size_t)chunk_cap * sizeof(*chunks));
                }
                bmodel_draw_chunk_t *dst_c = &chunks[chunk_count++];
                memset(dst_c, 0, sizeof(*dst_c));
                snprintf(dst_c->material, sizeof(dst_c->material), "%s", mat_resolved);
                dst_c->verts_48 = cverts;
                dst_c->nv = cnv;
                dst_c->indices = cidx;
                dst_c->ni = cni;
                memcpy(dst_c->bmin, bmin, 12u);
                memcpy(dst_c->bmax, bmax, 12u);
            } else {
                free(cverts);
                free(cidx);
                break;
            }
        }

        free(remap);
        free(pos_arr); free(uv0_arr); free(nrm_arr); free(tan_arr); free(sgn_arr);
        free(uv1_verts); free(uv1_indices);
    }

    if (chunk_count == 0) {
        free(chunks);
        df_diag_add(diags, 0, DF_SEV_ERROR, "DF_BMODEL_NO_CHUNKS", req->input_path, 0, "No valid triangle draw surfaces produced.");
        return 0;
    }

    uint8_t *raw = NULL;
    size_t raw_len = 0;
    int ok = serialize_bmodel_chunks(chunks, chunk_count, &raw, &raw_len);
    for (uint32_t i = 0; i < chunk_count; ++i) {
        free(chunks[i].verts_48);
        free(chunks[i].indices);
    }
    free(chunks);
    if (!ok) return 0;

    /* Self-verify binary layout via df_bmodel_parse before writing disk. */
    df_bmodel_parsed_t check;
    if (!df_bmodel_parse(raw, raw_len, &check, diags)) {
        free(raw);
        return 0;
    }
    df_bmodel_free(&check);

    ok = df_model_write_file(req->output_path, raw, raw_len);
    free(raw);
    if (!ok) {
        df_diag_add(diags, 0, DF_SEV_ERROR, "DF_BMODEL_WRITE_FAILED", req->output_path, 0, "Failed to write .bmodel output file.");
    }
    return ok;
}

/* ---------------- .bmodel Binary Parser & Material Rebinder ---------------- */

void df_bmodel_free(df_bmodel_parsed_t *model)
{
    if (!model) return;
    for (uint32_t i = 0; i < model->surface_count; ++i) {
        free(model->surfaces[i].verts_raw);
        free(model->surfaces[i].indices);
    }
    free(model->surfaces);
    free(model->ranges);
    memset(model, 0, sizeof(*model));
}

int df_bmodel_parse(const uint8_t *data, size_t len, df_bmodel_parsed_t *out_model, df_diag_list_t *diags)
{
    if (!out_model) return 0;
    memset(out_model, 0, sizeof(*out_model));
    if (!data || len < 12u || memcmp(data, k_bmodel_magic4, 4u) != 0) {
        df_diag_add(diags, 3, DF_SEV_ERROR, "DF_BMODEL_BAD_MAGIC", "", 0, "Invalid .bmodel magic (expected 1B 4C 4D 42).");
        return 0;
    }
    memcpy(out_model->magic8, data, 8u);
    uint32_t surf_count = df_rd_be32(data + 8u);
    if (surf_count == 0 || surf_count > 16384u) {
        df_diag_add(diags, 3, DF_SEV_ERROR, "DF_BMODEL_SURF_COUNT", "", 0, "Invalid .bmodel surface count.");
        return 0;
    }
    out_model->surfaces = (df_bmodel_surface_t *)calloc(surf_count, sizeof(df_bmodel_surface_t));
    if (!out_model->surfaces) return 0;
    out_model->surface_count = surf_count;

    size_t pos = 12u;
    for (uint32_t s = 0; s < surf_count; ++s) {
        if (pos + 4u > len) { df_bmodel_free(out_model); return 0; }
        uint32_t mlen = df_rd_le32(data + pos);
        pos += 4u;
        if (mlen > 1024u || pos + mlen + 16u + 52u > len) {
            df_bmodel_free(out_model);
            df_diag_add(diags, 3, DF_SEV_ERROR, "DF_BMODEL_TRUNCATED", "", 0, "Truncated .bmodel surface header.");
            return 0;
        }
        df_bmodel_surface_t *sf = &out_model->surfaces[s];
        size_t copy_len = mlen < sizeof(sf->material) - 1u ? mlen : sizeof(sf->material) - 1u;
        memcpy(sf->material, data + pos, copy_len);
        sf->material[copy_len] = '\0';
        pos += mlen;

        sf->mat_hash_be = df_rd_be32(data + pos);
        pos += 4u;
        pos += 4u; /* minus1 */
        uint32_t patches = df_rd_be32(data + pos + 4u);
        pos += 8u; /* zeros8 */
        if (patches != 0) {
            df_bmodel_free(out_model);
            df_diag_add(diags, 3, DF_SEV_ERROR, "DF_BMODEL_PATCHES_UNSUPPORTED", "", 0, "Inline .bmodel rebind/parse expects 0 VT draw patches.");
            return 0;
        }

        sf->vert_count = df_rd_be32(data + pos);
        sf->index_count = df_rd_be32(data + pos + 4u);
        pos += 8u;
        if (memcmp(data + pos, k_bmodel_descriptor, 4u) != 0) {
            df_bmodel_free(out_model);
            df_diag_add(diags, 3, DF_SEV_ERROR, "DF_BMODEL_BAD_DESC", "", 0, "Unexpected .bmodel vertex stream descriptor.");
            return 0;
        }
        pos += 4u + 40u; /* descriptor + 10 floats */

        size_t vbytes = (size_t)sf->vert_count * 48u;
        size_t ibytes = (size_t)sf->index_count * 2u;
        if (sf->vert_count == 0 || sf->vert_count > DF_BMODEL_MAX_SURF_VERTS ||
            (sf->index_count % 3u) != 0 || pos + vbytes + ibytes + 32u > len) {
            df_bmodel_free(out_model);
            df_diag_add(diags, 3, DF_SEV_ERROR, "DF_BMODEL_GEOM_TRUNCATED", "", 0, "Invalid or truncated .bmodel vertex/index buffer.");
            return 0;
        }
        sf->verts_raw = (uint8_t *)malloc(vbytes);
        sf->indices = (uint16_t *)malloc(ibytes ? ibytes : 2u);
        if (!sf->verts_raw || !sf->indices) { df_bmodel_free(out_model); return 0; }
        memcpy(sf->verts_raw, data + pos, vbytes);
        pos += vbytes;
        for (uint32_t k = 0; k < sf->index_count; ++k) {
            uint16_t idx = df_rd_be16(data + pos + (size_t)k * 2u);
            if (idx >= sf->vert_count) {
                df_bmodel_free(out_model);
                df_diag_add(diags, 3, DF_SEV_ERROR, "DF_BMODEL_INDEX_OOB", "", 0, ".bmodel triangle index exceeds surface vertex count.");
                return 0;
            }
            sf->indices[k] = idx;
        }
        pos += ibytes;

        for (int a = 0; a < 3; ++a) sf->bmin[a] = df_rd_bef32(data + pos + (size_t)a * 4u);
        for (int a = 0; a < 3; ++a) sf->bmax[a] = df_rd_bef32(data + pos + 12u + (size_t)a * 4u);
        if (memcmp(data + pos + 28u, k_bmodel_magic4, 4u) != 0) {
            df_bmodel_free(out_model);
            df_diag_add(diags, 3, DF_SEV_ERROR, "DF_BMODEL_BAD_FOOTER", "", 0, "Missing .bmodel surface footer mark.");
            return 0;
        }
        pos += 32u;
    }

    if (pos + 4u > len) { df_bmodel_free(out_model); return 0; }
    uint32_t range_count = df_rd_be32(data + pos);
    pos += 4u;
    if (range_count > 16384u) { df_bmodel_free(out_model); return 0; }
    out_model->ranges = (df_bmodel_range_t *)calloc(range_count ? range_count : 1u, sizeof(df_bmodel_range_t));
    out_model->range_count = range_count;

    for (uint32_t r = 0; r < range_count; ++r) {
        if (pos + 4u > len) { df_bmodel_free(out_model); return 0; }
        uint32_t mlen = df_rd_le32(data + pos);
        pos += 4u;
        if (mlen > 1024u || pos + mlen + 12u > len) { df_bmodel_free(out_model); return 0; }
        df_bmodel_range_t *rg = &out_model->ranges[r];
        size_t copy_len = mlen < sizeof(rg->material) - 1u ? mlen : sizeof(rg->material) - 1u;
        memcpy(rg->material, data + pos, copy_len);
        rg->material[copy_len] = '\0';
        pos += mlen;
        rg->surface_index = df_rd_be32(data + pos);
        rg->first_vert = df_rd_be32(data + pos + 4u);
        rg->last_vert = df_rd_be32(data + pos + 8u);
        pos += 12u;
        if (rg->surface_index >= surf_count || rg->first_vert > rg->last_vert ||
            rg->last_vert >= out_model->surfaces[rg->surface_index].vert_count) {
            df_bmodel_free(out_model);
            df_diag_add(diags, 3, DF_SEV_ERROR, "DF_BMODEL_RANGE_OOB", "", 0, ".bmodel material range lies outside surface vertices.");
            return 0;
        }
    }

    if (pos != len) {
        df_bmodel_free(out_model);
        df_diag_add(diags, 3, DF_SEV_ERROR, "DF_BMODEL_TRAILING", "", 0, "Unexpected trailing bytes after .bmodel material ranges.");
        return 0;
    }
    return 1;
}

int df_bmodel_inspect_materials(const uint8_t *data, size_t len,
                                char ***out_names, size_t *out_count,
                                df_diag_list_t *diags)
{
    if (out_names) *out_names = NULL;
    if (out_count) *out_count = 0;
    df_bmodel_parsed_t parsed;
    if (!df_bmodel_parse(data, len, &parsed, diags)) return 0;

    size_t cap = (size_t)parsed.surface_count + parsed.range_count + 1u;
    char **list = (char **)calloc(cap, sizeof(char *));
    size_t cnt = 0;

    for (uint32_t i = 0; i < parsed.surface_count; ++i) {
        int dup = 0;
        for (size_t j = 0; j < cnt; ++j) {
            if (strcmp(list[j], parsed.surfaces[i].material) == 0) { dup = 1; break; }
        }
        if (!dup) {
            size_t sl = strlen(parsed.surfaces[i].material);
            list[cnt] = (char *)malloc(sl + 1u);
            memcpy(list[cnt], parsed.surfaces[i].material, sl + 1u);
            cnt++;
        }
    }
    for (uint32_t i = 0; i < parsed.range_count; ++i) {
        int dup = 0;
        for (size_t j = 0; j < cnt; ++j) {
            if (strcmp(list[j], parsed.ranges[i].material) == 0) { dup = 1; break; }
        }
        if (!dup) {
            size_t sl = strlen(parsed.ranges[i].material);
            list[cnt] = (char *)malloc(sl + 1u);
            memcpy(list[cnt], parsed.ranges[i].material, sl + 1u);
            cnt++;
        }
    }

    df_bmodel_free(&parsed);
    *out_names = list;
    *out_count = cnt;
    return 1;
}

void df_bmodel_free_material_list(char **names, size_t count)
{
    if (!names) return;
    for (size_t i = 0; i < count; ++i) free(names[i]);
    free(names);
}

static const char *lookup_rebind(const char *old_mat,
                                 const df_material_remap_t *rules, size_t rule_count,
                                 const char *override_all)
{
    for (size_t i = 0; i < rule_count; ++i) {
        if (rules[i].old_material && strcmp(rules[i].old_material, old_mat) == 0) {
            return rules[i].new_material;
        }
    }
    if (override_all && override_all[0]) return override_all;
    return old_mat;
}

int df_bmodel_rebind_materials(const uint8_t *data, size_t len,
                               const df_material_remap_t *rules, size_t rule_count,
                               const char *override_all_material,
                               uint8_t **out_bytes, size_t *out_len,
                               df_diag_list_t *diags)
{
    if (out_bytes) *out_bytes = NULL;
    if (out_len) *out_len = 0;
    df_bmodel_parsed_t before;
    if (!df_bmodel_parse(data, len, &before, diags)) return 0;

    /* Rewrite length-prefixed material names and CRC32s while copying all geometry/bounds verbatim. */
    df_bytebuf_t out;
    df_bb_init(&out);
    df_bb_put(&out, data, 12u);

    size_t pos = 12u;
    for (uint32_t s = 0; s < before.surface_count; ++s) {
        uint32_t old_mlen = df_rd_le32(data + pos);
        const char *old_mat = before.surfaces[s].material;
        const char *new_mat = lookup_rebind(old_mat, rules, rule_count, override_all_material);
        df_bb_put_idstr(&out, new_mat);

        size_t after_old_str = pos + 4u + old_mlen;
        if (strcmp(old_mat, new_mat) != 0) {
            df_bb_put_be32(&out, df_model_crc32(new_mat, strlen(new_mat)));
        } else {
            df_bb_put(&out, data + after_old_str, 4u);
        }

        /* Copy from minus1 (+4 after mat_hash) through end of surface footer verbatim. */
        size_t geom_header_off = after_old_str + 4u;
        uint32_t nv = before.surfaces[s].vert_count;
        uint32_t ni = before.surfaces[s].index_count;
        size_t verbatim_len = 12u + 52u + (size_t)nv * 48u + (size_t)ni * 2u + 32u;
        df_bb_put(&out, data + geom_header_off, verbatim_len);
        pos = geom_header_off + verbatim_len;
    }

    df_bb_put_be32(&out, before.range_count);
    for (uint32_t r = 0; r < before.range_count; ++r) {
        const char *old_mat = before.ranges[r].material;
        const char *new_mat = lookup_rebind(old_mat, rules, rule_count, override_all_material);
        df_bb_put_idstr(&out, new_mat);
        df_bb_put_be32(&out, before.ranges[r].surface_index);
        df_bb_put_be32(&out, before.ranges[r].first_vert);
        df_bb_put_be32(&out, before.ranges[r].last_vert);
    }

    if (out.failed) {
        df_bb_free(&out);
        df_bmodel_free(&before);
        return 0;
    }

    /* Read back and assert every vertex & index buffer stayed byte-identical. */
    df_bmodel_parsed_t after;
    if (!df_bmodel_parse(out.data, out.len, &after, diags)) {
        df_bb_free(&out);
        df_bmodel_free(&before);
        return 0;
    }
    int geom_ok = (before.surface_count == after.surface_count);
    for (uint32_t s = 0; s < before.surface_count && geom_ok; ++s) {
        if (before.surfaces[s].vert_count != after.surfaces[s].vert_count ||
            before.surfaces[s].index_count != after.surfaces[s].index_count ||
            memcmp(before.surfaces[s].verts_raw, after.surfaces[s].verts_raw, (size_t)before.surfaces[s].vert_count * 48u) != 0 ||
            memcmp(before.surfaces[s].indices, after.surfaces[s].indices, (size_t)before.surfaces[s].index_count * 2u) != 0) {
            geom_ok = 0;
        }
    }
    df_bmodel_free(&before);
    df_bmodel_free(&after);
    if (!geom_ok) {
        df_bb_free(&out);
        df_diag_add(diags, 3, DF_SEV_ERROR, "DF_BMODEL_REBIND_DRIFT", "", 0, "Geometry changed during .bmodel rebind readback.");
        return 0;
    }

    *out_bytes = out.data;
    *out_len = out.len;
    return 1;
}

int df_cook_rebind_bmodel(const df_cook_model_req_t *req, df_diag_list_t *diags)
{
    uint8_t *src = NULL;
    size_t src_len = 0;
    if (!df_model_read_file(req->input_path, &src, &src_len)) {
        df_diag_add(diags, 0, DF_SEV_ERROR, "DF_BMODEL_IO_READ", req->input_path, 0, "Could not read input .bmodel for rebind.");
        return 0;
    }

    /* Inspection-only mode when output_path is omitted. */
    if (!req->output_path || !req->output_path[0]) {
        char **names = NULL;
        size_t count = 0;
        int ok = df_bmodel_inspect_materials(src, src_len, &names, &count, diags);
        free(src);
        if (!ok) return 0;
        for (size_t i = 0; i < count; ++i) {
            df_diag_add(diags, 0, DF_SEV_INFO, "DF_BMODEL_MATERIAL_SLOT", req->input_path, (int)(i + 1), names[i]);
        }
        df_bmodel_free_material_list(names, count);
        return 1;
    }

    if (!req->material_path || !req->material_path[0]) {
        free(src);
        df_diag_add(diags, 0, DF_SEV_ERROR, "DF_BMODEL_REBIND_NO_MAT", req->input_path, 0,
                    "DF_MODEL_REBIND_MATERIALS requires material_path (either 'old=new;...' or a replacement material path).");
        return 0;
    }

    /* Parse optional semicolon/comma-separated 'old=new' rules or global override. */
    char *spec = _strdup(req->material_path);
    df_material_remap_t rules[64];
    size_t rule_count = 0;
    const char *override_all = NULL;

    if (strchr(spec, '=') != NULL) {
        char *ctx = NULL;
        for (char *tok = strtok_s(spec, ";,", &ctx); tok && rule_count < 64u; tok = strtok_s(NULL, ";,", &ctx)) {
            char *eq = strchr(tok, '=');
            if (!eq || eq == tok || !eq[1]) {
                free(spec); free(src);
                df_diag_add(diags, 0, DF_SEV_ERROR, "DF_BMODEL_REBIND_RULE", req->input_path, 0, "Malformed OLD=NEW material remap rule.");
                return 0;
            }
            *eq = '\0';
            rules[rule_count].old_material = tok;
            rules[rule_count].new_material = eq + 1;
            rule_count++;
        }
    } else {
        override_all = req->material_path;
    }

    uint8_t *out_buf = NULL;
    size_t out_len = 0;
    int ok = df_bmodel_rebind_materials(src, src_len, rules, rule_count, override_all, &out_buf, &out_len, diags);
    free(spec);
    free(src);
    if (!ok) return 0;

    ok = df_model_write_file(req->output_path, out_buf, out_len);
    free(out_buf);
    if (!ok) {
        df_diag_add(diags, 0, DF_SEV_ERROR, "DF_BMODEL_WRITE_FAILED", req->output_path, 0, "Failed to write rebound .bmodel.");
    }
    return ok;
}
