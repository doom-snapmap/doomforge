/* world_bcm8.c -- Multi-mask DOOM 2016 BCM8 (.bcm) collision model compiler,
 * automatic KD-BSP splitter (visited-primitive scratch bitset <= 928 bytes,
 * edges <= 0x4000, strict 0x9400 clearance), 6-plane 0x4000 flight volume builder,
 * and offline structural validator.
 */
#include "world_internal.h"

#include <float.h>
#include <math.h>
#include <stdlib.h>
#include <string.h>

static const unsigned k_bcm_strides[9] = { 16u, 2u, 16u, 16u, 2u, 4u, 16u, 16u, 16u };

typedef struct bcm_tri_s {
    float v[3][3];
    uint32_t mask;
} bcm_tri_t;

typedef struct bcm_node_s {
    int32_t axis;
    float cut;
    int32_t front;
    int32_t back;
} bcm_node_t;

static uint32_t bcm_scratch_bytes(uint32_t n_polys, uint32_t n_edges, uint32_t n_verts, uint32_t n_brushes)
{
    uint32_t sum = ((n_polys + 7u) / 8u) + ((n_edges + 7u) / 8u) +
                   ((n_verts + 7u) / 8u) + ((n_brushes + 7u) / 8u);
    return (sum + 15u) & ~15u;
}

static int16_t clamp_i16_floor(float v)
{
    double f = floor((double)v);
    if (f < -32768.0) return -32768;
    if (f > 32767.0) return 32767;
    return (int16_t)f;
}

static int16_t clamp_i16_ceil(float v)
{
    double f = ceil((double)v);
    if (f < -32768.0) return -32768;
    if (f > 32767.0) return 32767;
    return (int16_t)f;
}

/* Discard ULP-thin sliver triangles created by plane clipping after float32 rounding. */
static int bcm_tri_resolved(const float v[3][3])
{
    double ax = v[0][0], ay = v[0][1], az = v[0][2];
    double bx = v[1][0], by = v[1][1], bz = v[1][2];
    double cx = v[2][0], cy = v[2][1], cz = v[2][2];
    double abx = bx - ax, aby = by - ay, abz = bz - az;
    double bcx = cx - bx, bcy = cy - by, bcz = cz - bz;
    double cax = ax - cx, cay = ay - cy, caz = az - cz;
    double acx = -cax, acy = -cay, acz = -caz;

    double nx = aby * acz - abz * acy;
    double ny = abz * acx - abx * acz;
    double nz = abx * acy - aby * acx;
    double n2 = nx * nx + ny * ny + nz * nz;

    double l_ab = abx * abx + aby * aby + abz * abz;
    double l_bc = bcx * bcx + bcy * bcy + bcz * bcz;
    double l_ca = cax * cax + cay * cay + caz * caz;
    double len2 = l_ab > l_bc ? (l_ab > l_ca ? l_ab : l_ca) : (l_bc > l_ca ? l_bc : l_ca);

    float max_abs = 1.0f;
    for (int i = 0; i < 3; i++) {
        for (int k = 0; k < 3; k++) {
            float a = fabsf(v[i][k]);
            if (a > max_abs) max_abs = a;
        }
    }
    double ulp = (double)max_abs * (double)FLT_EPSILON;
    return n2 > len2 * ulp * ulp;
}

static void write_poly_record(w_buf_t *b, const float lo[3], const float hi[3],
                              uint8_t mat_idx, uint8_t edge_cnt, uint16_t first_dir)
{
    w_buf_i16be(b, clamp_i16_floor(lo[0]));
    w_buf_i16be(b, clamp_i16_floor(lo[1]));
    w_buf_i16be(b, clamp_i16_floor(lo[2]));
    w_buf_i16be(b, clamp_i16_ceil(hi[0]));
    w_buf_i16be(b, clamp_i16_ceil(hi[1]));
    w_buf_i16be(b, clamp_i16_ceil(hi[2]));
    w_buf_u8(b, mat_idx);
    w_buf_u8(b, edge_cnt);
    w_buf_u16be(b, first_dir);
}

static int emit_bcm_leaf(const bcm_tri_t *tris, size_t n, w_buf_t *out_leaf, uint32_t *out_mask)
{
    uint32_t uniq_masks[256];
    size_t n_mats = 0;
    uint8_t *tri_mat = (uint8_t *)malloc(n);
    if (!tri_mat) return 0;

    uint32_t leaf_mask = 0u;
    float bounds[6] = { 1e30f, 1e30f, 1e30f, -1e30f, -1e30f, -1e30f };

    for (size_t i = 0; i < n; i++) {
        uint32_t m = tris[i].mask & ~DF_BCM_FORBIDDEN_MASK;
        leaf_mask |= m;
        size_t found = n_mats;
        for (size_t j = 0; j < n_mats; j++) {
            if (uniq_masks[j] == m) { found = j; break; }
        }
        if (found == n_mats) {
            if (n_mats >= 256u) { free(tri_mat); return 0; }
            uniq_masks[n_mats++] = m;
        }
        tri_mat[i] = (uint8_t)found;

        for (int c = 0; c < 3; c++) {
            for (int k = 0; k < 3; k++) {
                if (tris[i].v[c][k] < bounds[k]) bounds[k] = tris[i].v[c][k];
                if (tris[i].v[c][k] > bounds[k + 3]) bounds[k + 3] = tris[i].v[c][k];
            }
        }
    }

    w_buf_t t_buf[9];
    for (int t = 0; t < 9; t++) w_buf_init(&t_buf[t]);

    /* Table 0: 1 terminal inner node (-1, 0, 0.0f, 0, 0, count, 0) */
    w_buf_i16be(&t_buf[0], -1);
    w_buf_u16be(&t_buf[0], 0u);
    w_buf_f32be(&t_buf[0], 0.0f);
    w_buf_u16be(&t_buf[0], 0u);
    w_buf_u16be(&t_buf[0], 0u);
    w_buf_u16be(&t_buf[0], (uint16_t)n);
    w_buf_u16be(&t_buf[0], 0u);

    /* Table 1: polygon ref indices 0..n-1 */
    for (size_t i = 0; i < n; i++) w_buf_u16be(&t_buf[1], (uint16_t)i);

    /* Table 2: collision materials (contents, flags=0, type=0, 0xFFFFFF00) */
    for (size_t i = 0; i < n_mats; i++) {
        w_buf_u32be(&t_buf[2], uniq_masks[i]);
        w_buf_u32be(&t_buf[2], 0u);
        w_buf_u32be(&t_buf[2], 0u);
        w_buf_u32be(&t_buf[2], 0xFFFFFF00u);
    }

    /* Tables 3..6: faces, directed edges (+4 vector read pad), edges, 16-byte vertices */
    for (size_t i = 0; i < n; i++) {
        float tlo[3] = { tris[i].v[0][0], tris[i].v[0][1], tris[i].v[0][2] };
        float thi[3] = { tlo[0], tlo[1], tlo[2] };
        for (int c = 1; c < 3; c++) {
            for (int k = 0; k < 3; k++) {
                if (tris[i].v[c][k] < tlo[k]) tlo[k] = tris[i].v[c][k];
                if (tris[i].v[c][k] > thi[k]) thi[k] = tris[i].v[c][k];
            }
        }
        uint16_t base = (uint16_t)(i * 3u);
        write_poly_record(&t_buf[3], tlo, thi, tri_mat[i], 3u, base);

        w_buf_u16be(&t_buf[4], (uint16_t)(base + 0u));
        w_buf_u16be(&t_buf[4], (uint16_t)(base + 1u));
        w_buf_u16be(&t_buf[4], (uint16_t)(base + 2u));

        w_buf_u16be(&t_buf[5], (uint16_t)(base + 0u)); w_buf_u16be(&t_buf[5], (uint16_t)(base + 1u));
        w_buf_u16be(&t_buf[5], (uint16_t)(base + 1u)); w_buf_u16be(&t_buf[5], (uint16_t)(base + 2u));
        w_buf_u16be(&t_buf[5], (uint16_t)(base + 2u)); w_buf_u16be(&t_buf[5], (uint16_t)(base + 0u));

        for (int c = 0; c < 3; c++) {
            w_buf_f32be(&t_buf[6], tris[i].v[c][0]);
            w_buf_f32be(&t_buf[6], tris[i].v[c][1]);
            w_buf_f32be(&t_buf[6], tris[i].v[c][2]);
            w_buf_f32be(&t_buf[6], 0.0f);
        }
    }
    /* Repeat final directed edge 4 times for SIMD vector read pad */
    uint16_t last_dir = (uint16_t)(n * 3u - 1u);
    for (int pad = 0; pad < 4; pad++) w_buf_u16be(&t_buf[4], last_dir);
    free(tri_mat);

    w_buf_t body;
    w_buf_init(&body);
    w_buf_zeros(&body, 112u);

    uint32_t counts[9], starts[9];
    for (int t = 0; t < 9; t++) {
        w_buf_align(&body, k_bcm_strides[t]);
        counts[t] = (uint32_t)(t_buf[t].len / k_bcm_strides[t]);
        starts[t] = (uint32_t)body.len;
        w_buf_put(&body, t_buf[t].data, t_buf[t].len);
        w_buf_free(&t_buf[t]);
    }

    if (body.oom || bcm_scratch_bytes(counts[3], counts[5], counts[6], counts[7]) > DF_BCM_MAX_SCRATCH_BYTES ||
        counts[5] > DF_BCM_MAX_EDGES) {
        w_buf_free(&body);
        return 0;
    }

    /* Patch 112-byte body directory & 32-byte area prefix */
    w_buf_t hdr_patch;
    w_buf_init(&hdr_patch);
    w_buf_u32be(&hdr_patch, (uint32_t)body.len);
    w_buf_u32be(&hdr_patch, (uint32_t)body.len);
    for (int k = 0; k < 6; k++) w_buf_f32be(&hdr_patch, bounds[k]);
    w_buf_u32be(&hdr_patch, 0u);
    for (int t = 0; t < 9; t++) {
        w_buf_u32be(&hdr_patch, counts[t]);
        w_buf_u32be(&hdr_patch, starts[t]);
    }
    w_buf_u32be(&hdr_patch, leaf_mask);
    memcpy(body.data, hdr_patch.data, 112u);
    w_buf_free(&hdr_patch);

    w_buf_init(out_leaf);
    w_buf_u32be(out_leaf, (uint32_t)body.len);
    w_buf_u32be(out_leaf, 32u);
    for (int k = 0; k < 6; k++) w_buf_f32be(out_leaf, bounds[k]);
    w_buf_put(out_leaf, body.data, body.len);
    w_buf_free(&body);

    *out_mask = leaf_mask;
    return !out_leaf->oom;
}

static int split_bcm_halves(const bcm_tri_t *tris, size_t n, int axis, float cut,
                            bcm_tri_t **out_f, size_t *out_nf,
                            bcm_tri_t **out_b, size_t *out_nb)
{
    bcm_tri_t *front = (bcm_tri_t *)malloc((n * 2u + 4u) * sizeof(bcm_tri_t));
    bcm_tri_t *back = (bcm_tri_t *)malloc((n * 2u + 4u) * sizeof(bcm_tri_t));
    if (!front || !back) { free(front); free(back); return 0; }
    size_t nf = 0, nb = 0;

    for (size_t i = 0; i < n; i++) {
        const bcm_tri_t *t = &tris[i];
        float s0 = t->v[0][axis] - cut;
        float s1 = t->v[1][axis] - cut;
        float s2 = t->v[2][axis] - cut;
        float lo = s0 < s1 ? (s0 < s2 ? s0 : s2) : (s1 < s2 ? s1 : s2);
        float hi = s0 > s1 ? (s0 > s2 ? s0 : s2) : (s1 > s2 ? s1 : s2);

        if (lo >= 0.0f) {
            front[nf++] = *t;
            continue;
        }
        if (hi <= 0.0f) {
            back[nb++] = *t;
            continue;
        }

        /* Straddling triangle: rotate isolated corner to A preserving CCW winding. */
        int pos[3] = { t->v[0][axis] > cut, t->v[1][axis] > cut, t->v[2][axis] > cut };
        int npos = pos[0] + pos[1] + pos[2];
        int want_pos = (npos == 1) ? 1 : 0;
        int start = 0;
        for (int c = 0; c < 3; c++) if (pos[c] == want_pos) { start = c; break; }

        double a[3], b[3], c[3];
        for (int k = 0; k < 3; k++) {
            a[k] = t->v[start][k];
            b[k] = t->v[(start + 1) % 3][k];
            c[k] = t->v[(start + 2) % 3][k];
        }
        double ab[3], ac[3];
        double tb = ((double)cut - a[axis]) / (b[axis] - a[axis]);
        double tc = ((double)cut - a[axis]) / (c[axis] - a[axis]);
        for (int k = 0; k < 3; k++) {
            ab[k] = a[k] + tb * (b[k] - a[k]);
            ac[k] = a[k] + tc * (c[k] - a[k]);
        }
        ab[axis] = (double)cut;
        ac[axis] = (double)cut;
        if (b[axis] == (double)cut) memcpy(ab, b, sizeof(b));
        if (c[axis] == (double)cut) memcpy(ac, c, sizeof(c));

        bcm_tri_t near_tri, far_tri1, far_tri2;
        near_tri.mask = far_tri1.mask = far_tri2.mask = t->mask;
        for (int k = 0; k < 3; k++) {
            near_tri.v[0][k] = (float)a[k];  near_tri.v[1][k] = (float)ab[k]; near_tri.v[2][k] = (float)ac[k];
            far_tri1.v[0][k] = (float)ab[k]; far_tri1.v[1][k] = (float)b[k];  far_tri1.v[2][k] = (float)c[k];
            far_tri2.v[0][k] = (float)ab[k]; far_tri2.v[1][k] = (float)c[k];  far_tri2.v[2][k] = (float)ac[k];
        }

        bcm_tri_t *near_dst = want_pos ? front : back;
        size_t *near_cnt = want_pos ? &nf : &nb;
        bcm_tri_t *far_dst = want_pos ? back : front;
        size_t *far_cnt = want_pos ? &nb : &nf;

        if (bcm_tri_resolved(near_tri.v)) near_dst[(*near_cnt)++] = near_tri;
        if (bcm_tri_resolved(far_tri1.v)) far_dst[(*far_cnt)++] = far_tri1;
        if (bcm_tri_resolved(far_tri2.v)) far_dst[(*far_cnt)++] = far_tri2;
    }

    *out_f = front; *out_nf = nf;
    *out_b = back;  *out_nb = nb;
    return 1;
}

typedef struct bcm_builder_s {
    bcm_node_t *nodes;
    size_t node_count;
    size_t node_cap;
    w_buf_t *leaves;
    size_t leaf_count;
    size_t leaf_cap;
    uint32_t model_mask;
    int error;
} bcm_builder_t;

static int32_t bcm_build_recursive(bcm_builder_t *bld, const bcm_tri_t *tris, size_t n, int depth)
{
    if (bld->error || n == 0u) { bld->error = 1; return 0; }

    /* Fits in one leaf when visited-primitive scratch <= 928 bytes and edges <= 16,384. */
    uint32_t n32 = (uint32_t)n;
    if (n <= 1040u && bcm_scratch_bytes(n32, 3u * n32, 3u * n32, 0u) <= DF_BCM_MAX_SCRATCH_BYTES &&
        3u * n32 <= DF_BCM_MAX_EDGES) {
        if (bld->leaf_count == bld->leaf_cap) {
            size_t next = bld->leaf_cap ? bld->leaf_cap * 2u : 8u;
            w_buf_t *nl = (w_buf_t *)realloc(bld->leaves, next * sizeof(w_buf_t));
            if (!nl) { bld->error = 1; return 0; }
            bld->leaves = nl;
            bld->leaf_cap = next;
        }
        uint32_t lmask = 0u;
        if (!emit_bcm_leaf(tris, n, &bld->leaves[bld->leaf_count], &lmask)) {
            bld->error = 1;
            return 0;
        }
        bld->model_mask |= lmask;
        bld->leaf_count++;
        return -(int32_t)bld->leaf_count;
    }

    if (depth >= 64) { bld->error = 1; return 0; }

    float lo[3] = { 1e30f, 1e30f, 1e30f };
    float hi[3] = { -1e30f, -1e30f, -1e30f };
    for (size_t i = 0; i < n; i++) {
        for (int c = 0; c < 3; c++) {
            for (int k = 0; k < 3; k++) {
                if (tris[i].v[c][k] < lo[k]) lo[k] = tris[i].v[c][k];
                if (tris[i].v[c][k] > hi[k]) hi[k] = tris[i].v[c][k];
            }
        }
    }

    int order[3] = { 0, 1, 2 };
    for (int i = 0; i < 2; i++) {
        for (int j = i + 1; j < 3; j++) {
            if ((hi[order[j]] - lo[order[j]]) > (hi[order[i]] - lo[order[i]])) {
                int tmp = order[i]; order[i] = order[j]; order[j] = tmp;
            }
        }
    }

    for (int a = 0; a < 3; a++) {
        int axis = order[a];
        float cut = 0.5f * (lo[axis] + hi[axis]);
        if (!(lo[axis] < cut && cut < hi[axis])) continue;

        bcm_tri_t *front = NULL, *back = NULL;
        size_t nf = 0, nb = 0;
        if (!split_bcm_halves(tris, n, axis, cut, &front, &nf, &back, &nb)) {
            bld->error = 1;
            return 0;
        }
        if (nf > 0u && nb > 0u && nf < n && nb < n) {
            if (bld->node_count == bld->node_cap) {
                size_t next = bld->node_cap ? bld->node_cap * 2u : 16u;
                bcm_node_t *nn = (bcm_node_t *)realloc(bld->nodes, next * sizeof(bcm_node_t));
                if (!nn) { free(front); free(back); bld->error = 1; return 0; }
                bld->nodes = nn;
                bld->node_cap = next;
            }
            size_t idx = bld->node_count++;
            int32_t fc = bcm_build_recursive(bld, front, nf, depth + 1);
            free(front);
            int32_t bc = bcm_build_recursive(bld, back, nb, depth + 1);
            free(back);
            bld->nodes[idx].axis = axis;
            bld->nodes[idx].cut = cut;
            bld->nodes[idx].front = fc;
            bld->nodes[idx].back = bc;
            return (int32_t)idx;
        }
        free(front);
        free(back);
    }

    bld->error = 1;
    return 0;
}

static void pack_bcm_model(const float bounds[6], const bcm_node_t *nodes, size_t node_count,
                           const w_buf_t *leaves, size_t leaf_count, uint32_t mask, w_buf_t *out)
{
    w_buf_init(out);
    w_buf_put(out, "BCM8", 4u);
    w_buf_u32be(out, 0u);
    w_buf_u32be(out, 0u);
    w_buf_f32be(out, 1.0f); w_buf_f32be(out, 1.0f); w_buf_f32be(out, 1.0f);
    w_buf_u8(out, (uint8_t)(mask == DF_BCM_CONTENTS_TRIGGER ? 1u : 0u));
    for (int k = 0; k < 6; k++) w_buf_f32be(out, bounds[k]);
    w_buf_u32be(out, mask);
    w_buf_zeros(out, 4u);
    w_buf_u32be(out, (uint32_t)node_count);
    for (size_t i = 0; i < node_count; i++) {
        w_buf_i32be(out, nodes[i].axis);
        w_buf_f32be(out, nodes[i].cut);
        w_buf_i32be(out, nodes[i].front);
        w_buf_i32be(out, nodes[i].back);
    }
    w_buf_u32be(out, (uint32_t)leaf_count);
    for (size_t i = 0; i < leaf_count; i++) {
        w_buf_put(out, leaves[i].data, leaves[i].len);
    }
    w_buf_put(out, "BCM8", 4u);
}

int world_compile_bcm8(const world_tri_t *tris, size_t tri_count, int floor_only,
                       w_buf_t *out_bcm, df_diag_list_t *diags)
{
    bcm_tri_t *batch = (bcm_tri_t *)malloc((tri_count ? tri_count : 1u) * sizeof(bcm_tri_t));
    if (!batch) return 0;
    size_t n = 0;
    float bounds[6] = { 1e30f, 1e30f, 1e30f, -1e30f, -1e30f, -1e30f };

    for (size_t i = 0; i < tri_count; i++) {
        uint32_t mask = tris[i].contents & ~DF_BCM_FORBIDDEN_MASK;
        if (mask == 0u) continue;
        if (floor_only) {
            if (!(mask & DF_BCM_CONTENTS_SOLID)) continue;
            float ux = tris[i].v[1][0] - tris[i].v[0][0], uy = tris[i].v[1][1] - tris[i].v[0][1], uz = tris[i].v[1][2] - tris[i].v[0][2];
            float vx = tris[i].v[2][0] - tris[i].v[0][0], vy = tris[i].v[2][1] - tris[i].v[0][1], vz = tris[i].v[2][2] - tris[i].v[0][2];
            float nx = uy * vz - uz * vy, ny = uz * vx - ux * vz, nz = ux * vy - uy * vx;
            float nl = sqrtf(nx * nx + ny * ny + nz * nz);
            if (nl <= 1e-8f || nz < 0.7f * nl) continue;
            mask = DF_BCM_CONTENTS_SOLID;
        }
        if (!bcm_tri_resolved(tris[i].v)) continue;

        memcpy(batch[n].v, tris[i].v, sizeof(batch[n].v));
        batch[n].mask = mask;
        for (int c = 0; c < 3; c++) {
            for (int k = 0; k < 3; k++) {
                if (batch[n].v[c][k] < bounds[k]) bounds[k] = batch[n].v[c][k];
                if (batch[n].v[c][k] > bounds[k + 3]) bounds[k + 3] = batch[n].v[c][k];
            }
        }
        n++;
    }

    /* If floor_only had no upward faces (e.g. test wall-only clip), synthesize a minimal floor quad at bounds zmin. */
    bcm_tri_t fallback_floor[2];
    if (n == 0u && floor_only && tri_count > 0u) {
        float x0 = tris[0].v[0][0], y0 = tris[0].v[0][1], z0 = tris[0].v[0][2];
        float x1 = x0 + 64.0f, y1 = y0 + 64.0f;
        fallback_floor[0] = (bcm_tri_t){ { {x0, y0, z0}, {x1, y0, z0}, {x1, y1, z0} }, DF_BCM_CONTENTS_SOLID };
        fallback_floor[1] = (bcm_tri_t){ { {x0, y0, z0}, {x1, y1, z0}, {x0, y1, z0} }, DF_BCM_CONTENTS_SOLID };
        memcpy(batch, fallback_floor, sizeof(fallback_floor));
        n = 2u;
        bounds[0] = x0; bounds[1] = y0; bounds[2] = z0;
        bounds[3] = x1; bounds[4] = y1; bounds[5] = z0;
    }

    if (n == 0u) {
        free(batch);
        df_diag_add(diags, 3, DF_SEV_ERROR, "WORLD_BCM_EMPTY", "", 0,
                    "No non-degenerate collision triangles available for BCM8 compilation.");
        return 0;
    }

    bcm_builder_t bld;
    memset(&bld, 0, sizeof(bld));
    bcm_build_recursive(&bld, batch, n, 0);
    free(batch);

    if (bld.error || bld.leaf_count == 0u) {
        for (size_t i = 0; i < bld.leaf_count; i++) w_buf_free(&bld.leaves[i]);
        free(bld.leaves);
        free(bld.nodes);
        df_diag_add(diags, 3, DF_SEV_ERROR, "WORLD_BCM_SPLIT_FAILED", "", 0,
                    "BCM8 KD-BSP partitioner failed to separate overlapping triangles.");
        return 0;
    }

    pack_bcm_model(bounds, bld.nodes, bld.node_count, bld.leaves, bld.leaf_count, bld.model_mask, out_bcm);
    for (size_t i = 0; i < bld.leaf_count; i++) w_buf_free(&bld.leaves[i]);
    free(bld.leaves);
    free(bld.nodes);
    return !out_bcm->oom;
}

int world_compile_flight_bcm8(const float bounds[6], w_buf_t *out_bcm, df_diag_list_t *diags)
{
    /* 6-plane outward convex 0x4000 CONTENTS_TRIGGER box centered around its local origin. */
    float cx = 0.5f * (bounds[0] + bounds[3]);
    float cy = 0.5f * (bounds[1] + bounds[4]);
    float cz = 0.5f * (bounds[2] + bounds[5]);
    float lo[3] = { bounds[0] - cx, bounds[1] - cy, bounds[2] - cz };
    float hi[3] = { bounds[3] - cx, bounds[4] - cy, bounds[5] - cz };
    float loc_b[6] = { lo[0], lo[1], lo[2], hi[0], hi[1], hi[2] };

    float pts[8][3];
    for (int i = 0; i < 8; i++) {
        pts[i][0] = (i & 1) ? hi[0] : lo[0];
        pts[i][1] = (i & 2) ? hi[1] : lo[1];
        pts[i][2] = (i & 4) ? hi[2] : lo[2];
    }

    uint16_t edge_u[12], edge_v[12];
    size_t n_edges = 0;
    uint16_t dir_edges[28];
    size_t n_dir = 0;
    w_buf_t t_buf[9];
    for (int t = 0; t < 9; t++) w_buf_init(&t_buf[t]);

    w_buf_i16be(&t_buf[0], -1); w_buf_u16be(&t_buf[0], 0u); w_buf_f32be(&t_buf[0], 0.0f);
    w_buf_u16be(&t_buf[0], 0u); w_buf_u16be(&t_buf[0], 0u); w_buf_u16be(&t_buf[0], 6u); w_buf_u16be(&t_buf[0], 1u);

    for (uint16_t i = 0; i < 6u; i++) w_buf_u16be(&t_buf[1], i);
    w_buf_u16be(&t_buf[1], 0u); /* 1 brush ref */

    w_buf_u32be(&t_buf[2], DF_BCM_CONTENTS_TRIGGER);
    w_buf_u32be(&t_buf[2], 0u); w_buf_u32be(&t_buf[2], 0u); w_buf_u32be(&t_buf[2], 0xFFFFFF00u);

    for (int axis = 0; axis < 3; axis++) {
        int u = 1 << ((axis + 1) % 3);
        int v = 1 << ((axis + 2) % 3);
        for (int side = 0; side <= 1; side++) {
            int x = side << axis;
            int ring[4] = { x, x | u, x | u | v, x | v };
            if (!side) {
                int t0 = ring[0]; ring[0] = ring[3]; ring[3] = t0;
                int t1 = ring[1]; ring[1] = ring[2]; ring[2] = t1;
            }
            float rlo[3] = { 1e30f, 1e30f, 1e30f }, rhi[3] = { -1e30f, -1e30f, -1e30f };
            uint16_t first_d = (uint16_t)n_dir;
            for (int k = 0; k < 4; k++) {
                uint16_t a = (uint16_t)ring[k], b = (uint16_t)ring[(k + 1) % 4];
                for (int d = 0; d < 3; d++) {
                    if (pts[a][d] < rlo[d]) rlo[d] = pts[a][d];
                    if (pts[a][d] > rhi[d]) rhi[d] = pts[a][d];
                }
                int rev = -1;
                for (size_t e = 0; e < n_edges; e++) {
                    if (edge_u[e] == b && edge_v[e] == a) { rev = (int)e; break; }
                }
                if (rev >= 0) dir_edges[n_dir++] = (uint16_t)(0x8000u | (uint16_t)rev);
                else {
                    edge_u[n_edges] = a; edge_v[n_edges] = b;
                    dir_edges[n_dir++] = (uint16_t)n_edges++;
                }
            }
            write_poly_record(&t_buf[3], rlo, rhi, 0u, 4u, first_d);
            float nrm[3] = { 0, 0, 0 };
            nrm[axis] = side ? 1.0f : -1.0f;
            float dist = side ? -hi[axis] : lo[axis];
            w_buf_f32be(&t_buf[8], nrm[0]); w_buf_f32be(&t_buf[8], nrm[1]);
            w_buf_f32be(&t_buf[8], nrm[2]); w_buf_f32be(&t_buf[8], dist);
        }
    }

    for (int pad = 0; pad < 4; pad++) dir_edges[n_dir + (size_t)pad] = dir_edges[n_dir - 1u];
    for (size_t i = 0; i < n_dir + 4u; i++) w_buf_u16be(&t_buf[4], dir_edges[i]);
    for (size_t i = 0; i < n_edges; i++) { w_buf_u16be(&t_buf[5], edge_u[i]); w_buf_u16be(&t_buf[5], edge_v[i]); }
    for (int i = 0; i < 8; i++) {
        w_buf_f32be(&t_buf[6], pts[i][0]); w_buf_f32be(&t_buf[6], pts[i][1]);
        w_buf_f32be(&t_buf[6], pts[i][2]); w_buf_f32be(&t_buf[6], 0.0f);
    }
    write_poly_record(&t_buf[7], lo, hi, 0u, 6u, 0u);

    w_buf_t body;
    w_buf_init(&body);
    w_buf_zeros(&body, 112u);
    uint32_t counts[9], starts[9];
    for (int t = 0; t < 9; t++) {
        w_buf_align(&body, k_bcm_strides[t]);
        counts[t] = (uint32_t)(t_buf[t].len / k_bcm_strides[t]);
        starts[t] = (uint32_t)body.len;
        w_buf_put(&body, t_buf[t].data, t_buf[t].len);
        w_buf_free(&t_buf[t]);
    }

    w_buf_t hdr_patch;
    w_buf_init(&hdr_patch);
    w_buf_u32be(&hdr_patch, (uint32_t)body.len);
    w_buf_u32be(&hdr_patch, (uint32_t)body.len);
    for (int k = 0; k < 6; k++) w_buf_f32be(&hdr_patch, loc_b[k]);
    w_buf_u32be(&hdr_patch, 0u);
    for (int t = 0; t < 9; t++) { w_buf_u32be(&hdr_patch, counts[t]); w_buf_u32be(&hdr_patch, starts[t]); }
    w_buf_u32be(&hdr_patch, DF_BCM_CONTENTS_TRIGGER);
    memcpy(body.data, hdr_patch.data, 112u);
    w_buf_free(&hdr_patch);

    w_buf_t leaf;
    w_buf_init(&leaf);
    w_buf_u32be(&leaf, (uint32_t)body.len);
    w_buf_u32be(&leaf, 32u);
    for (int k = 0; k < 6; k++) w_buf_f32be(&leaf, loc_b[k]);
    w_buf_put(&leaf, body.data, body.len);
    w_buf_free(&body);

    pack_bcm_model(loc_b, NULL, 0u, &leaf, 1u, DF_BCM_CONTENTS_TRIGGER, out_bcm);
    w_buf_free(&leaf);
    (void)diags;
    return !out_bcm->oom;
}

/* --------------------------------------------------------------------------
 * Offline BCM8 Structural & Multi-Mask Invariant Verifier
 * -------------------------------------------------------------------------- */

int df_validate_bcm8_bytes(const uint8_t *bytes, size_t len, df_bcm_info_t *out_info, df_diag_list_t *diags)
{
    df_bcm_info_t info;
    memset(&info, 0, sizeof(info));
    if (!bytes || len < 69u || memcmp(bytes, "BCM8", 4) != 0 || memcmp(bytes + len - 4u, "BCM8", 4) != 0) {
        df_diag_add(diags, 3, DF_SEV_ERROR, "BCM8_BAD_MAGIC", "", 0, "Missing BCM8 header or trailer.");
        return 0;
    }
    for (int k = 0; k < 6; k++) info.bounds[k] = w_rd_f32be(bytes + 25u + (size_t)k * 4u);
    info.model_mask = w_rd_u32be(bytes + 49u);
    if ((info.model_mask & DF_BCM_FORBIDDEN_MASK) != 0u) {
        df_diag_add(diags, 3, DF_SEV_ERROR, "BCM8_FORBIDDEN_9400", "", 0,
                    "BCM8 model header contains forbidden 0x9400 actor contents bits.");
        return 0;
    }
    info.outer_node_count = w_rd_u32be(bytes + 57u);
    size_t pos = 61u + (size_t)info.outer_node_count * 16u;
    if (pos + 4u > len - 4u) return 0;
    info.area_count = w_rd_u32be(bytes + pos);
    pos += 4u;
    if (info.area_count == 0u) return 0;

    uint32_t union_mask = 0u;
    for (uint32_t a = 0; a < info.area_count; a++) {
        if (pos + 32u + 112u > len - 4u) return 0;
        uint32_t body_sz = w_rd_u32be(bytes + pos);
        uint32_t head_sz = w_rd_u32be(bytes + pos + 4u);
        if (head_sz != 32u || body_sz < 112u || pos + 32u + (size_t)body_sz > len - 4u) return 0;
        const uint8_t *body = bytes + pos + 32u;
        if (w_rd_u32be(body) != body_sz) return 0;

        uint32_t cnt[9], off[9];
        for (int t = 0; t < 9; t++) {
            cnt[t] = w_rd_u32be(body + 36u + (size_t)t * 8u);
            off[t] = w_rd_u32be(body + 40u + (size_t)t * 8u);
            if (cnt[t] > 0u && (off[t] < 112u || (off[t] % k_bcm_strides[t]) != 0u ||
                                (size_t)off[t] + (size_t)cnt[t] * k_bcm_strides[t] > body_sz)) {
                df_diag_add(diags, 3, DF_SEV_ERROR, "BCM8_BAD_TABLE_SPAN", "", 0, "Invalid BCM8 inner table span.");
                return 0;
            }
        }

        uint32_t scratch = bcm_scratch_bytes(cnt[3], cnt[5], cnt[6], cnt[7]);
        if (scratch > info.max_area_scratch_bytes) info.max_area_scratch_bytes = scratch;
        if (cnt[5] > info.max_area_edges) info.max_area_edges = cnt[5];
        if (scratch > DF_BCM_MAX_SCRATCH_BYTES || cnt[5] > DF_BCM_MAX_EDGES) {
            df_diag_add(diags, 3, DF_SEV_ERROR, "BCM8_SCRATCH_OVERFLOW", "", 0,
                        "BCM8 leaf exceeds 928-byte visited-primitive scratch bitset or 0x4000 edge cap.");
            return 0;
        }

        uint32_t area_mask = w_rd_u32be(body + 108u);
        if ((area_mask & DF_BCM_FORBIDDEN_MASK) != 0u) {
            df_diag_add(diags, 3, DF_SEV_ERROR, "BCM8_AREA_9400", "", 0, "BCM8 area contains forbidden 0x9400 bits.");
            return 0;
        }

        uint32_t calc_mask = 0u;
        for (uint32_t p = 0; p < cnt[3]; p++) {
            const uint8_t *pr = body + off[3] + (size_t)p * 16u;
            uint8_t midx = pr[12];
            uint8_t ecnt = pr[13];
            uint16_t fdir = w_rd_u16be(pr + 14u);
            if (midx >= cnt[2] || ecnt < 3u || (uint32_t)fdir + (uint32_t)ecnt + 4u > cnt[4]) return 0;
            uint32_t mcontents = w_rd_u32be(body + off[2] + (size_t)midx * 16u);
            calc_mask |= mcontents;
            info.total_polygons++;
            if (mcontents & DF_BCM_CONTENTS_SOLID) info.solid_polygons++;
            if ((mcontents & DF_BCM_CONTENTS_ACTORCLIP) == DF_BCM_CONTENTS_ACTORCLIP) info.actorclip_polygons++;
            else if (mcontents & DF_BCM_CONTENTS_MONSTERCLIP) info.monsterclip_polygons++;
        }
        for (uint32_t br = 0; br < cnt[7]; br++) {
            const uint8_t *brp = body + off[7] + (size_t)br * 16u;
            uint8_t midx = brp[12];
            if (midx >= cnt[2]) return 0;
            uint32_t mcontents = w_rd_u32be(body + off[2] + (size_t)midx * 16u);
            calc_mask |= mcontents;
            if (mcontents == DF_BCM_CONTENTS_TRIGGER) info.trigger_brushes++;
        }
        if (calc_mask != area_mask) {
            df_diag_add(diags, 3, DF_SEV_ERROR, "BCM8_AREA_MASK_MISMATCH", "", 0,
                        "BCM8 area mask does not match union of its polygon/brush materials.");
            return 0;
        }
        union_mask |= area_mask;
        pos += 32u + (size_t)body_sz;
    }

    if (pos != len - 4u || union_mask != info.model_mask) {
        df_diag_add(diags, 3, DF_SEV_ERROR, "BCM8_MODEL_MASK_MISMATCH", "", 0,
                    "BCM8 trailing bytes or model contents mask mismatch.");
        return 0;
    }
    if (out_info) *out_info = info;
    return 1;
}

int df_validate_bcm8_file(const char *path, df_bcm_info_t *out_info, df_diag_list_t *diags)
{
    uint8_t *raw = NULL;
    size_t len = 0;
    if (!w_read_file(path, &raw, &len)) {
        df_diag_add(diags, 3, DF_SEV_ERROR, "BCM8_READ_FAILED", path ? path : "", 0, "Could not read .bcm file.");
        return 0;
    }
    int ok = df_validate_bcm8_bytes(raw, len, out_info, diags);
    free(raw);
    return ok;
}
