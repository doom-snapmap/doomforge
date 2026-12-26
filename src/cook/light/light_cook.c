/* light_cook.c -- Native DOOM 2016 9-band spherical-harmonics ambient probe
 * compiler (.ambientsh, magic 0x21155702) and offline DAG/binary16 verifier.
 */
#include "../world/world_internal.h"
#include "mp_json.h"

#include <math.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#define AMBIENTSH_MAGIC     0x21155702u
#define AMBIENTSH_LEAF_TAG  0x40000000u
#define AMBIENTSH_MAX_BYTES (16u * 1024u * 1024u)
#define AMBIENTSH_MAX_DEPTH 11u
#define AMBIENTSH_MAX_COST  (1u << 21)

/* --------------------------------------------------------------------------
 * 1. IEEE-754 float32 <-> binary16 (half-float) Codec
 * -------------------------------------------------------------------------- */

static uint16_t f32_to_f16(float f)
{
    uint32_t x = 0u;
    memcpy(&x, &f, 4u);
    uint32_t sign = (x >> 16) & 0x8000u;
    int32_t exp32 = (int32_t)((x >> 23) & 0xFFu) - 127;
    uint32_t mant = x & 0x7FFFFFu;

    if (exp32 == 128) {
        /* Inf or NaN -> clamp finite in encoder, preserve in general helper */
        return (uint16_t)(sign | 0x7C00u | (mant ? 0x0200u : 0u));
    }
    if (exp32 > 15) {
        /* Clamp to max finite half (65504.0 -> 0x7BFF) */
        return (uint16_t)(sign | 0x7BFFu);
    }
    if (exp32 < -24) {
        return (uint16_t)sign;
    }
    if (exp32 < -14) {
        /* Subnormal binary16 */
        mant |= 0x800000u;
        int shift = -14 - exp32 + 13;
        uint32_t half_m = mant >> shift;
        uint32_t rem = mant & ((1u << shift) - 1u);
        uint32_t half_way = 1u << (shift - 1);
        if (rem > half_way || (rem == half_way && (half_m & 1u))) half_m++;
        return (uint16_t)(sign | half_m);
    }
    uint32_t exp16 = (uint32_t)(exp32 + 15);
    uint32_t half_m = mant >> 13;
    uint32_t rem = mant & 0x1FFFu;
    if (rem > 0x1000u || (rem == 0x1000u && (half_m & 1u))) {
        half_m++;
        if (half_m == 0x0400u) {
            half_m = 0u;
            exp16++;
            if (exp16 >= 31u) return (uint16_t)(sign | 0x7BFFu);
        }
    }
    return (uint16_t)(sign | (exp16 << 10) | half_m);
}

static int f16_is_finite_and_nonzero(uint16_t h, int *out_nonzero)
{
    uint16_t exp16 = (uint16_t)((h >> 10) & 0x1Fu);
    uint16_t mag = (uint16_t)(h & 0x7FFFu);
    if (exp16 == 31u) return 0;
    if (mag != 0u) *out_nonzero = 1;
    return 1;
}

/* --------------------------------------------------------------------------
 * 2. 9-Band Real Spherical Harmonics Probe Projection & Octree KD-DAG Builder
 * -------------------------------------------------------------------------- */

typedef struct sh_sample_s {
    int16_t xyz[3];
    float   rgb27[27]; /* 9 SH bands * 3 RGB channels */
} sh_sample_t;

typedef struct sh_node8_s {
    uint32_t child[8];
} sh_node8_t;

typedef struct sh_tree_s {
    sh_node8_t *nodes;
    size_t count;
    size_t cap;
    /* Terminal 8-tuple deduplication indices */
    size_t *term_indices;
    size_t term_count;
    size_t term_cap;
    int oom;
} sh_tree_t;

static size_t sh_push_node(sh_tree_t *t, const sh_node8_t *nd)
{
    if (t->oom) return 0u;
    if (t->count == t->cap) {
        size_t nc = t->cap ? t->cap * 2u : 64u;
        sh_node8_t *p = (sh_node8_t *)realloc(t->nodes, nc * sizeof(sh_node8_t));
        if (!p) { t->oom = 1; return 0u; }
        t->nodes = p;
        t->cap = nc;
    }
    t->nodes[t->count] = *nd;
    return t->count++;
}

static uint32_t sh_intern_terminal(sh_tree_t *t, const uint32_t key8[8])
{
    for (size_t i = 0; i < t->term_count; i++) {
        size_t idx = t->term_indices[i];
        if (memcmp(t->nodes[idx].child, key8, 32u) == 0) return (uint32_t)idx;
    }
    sh_node8_t nd;
    memcpy(nd.child, key8, 32u);
    size_t idx = sh_push_node(t, &nd);
    if (!t->oom) {
        if (t->term_count == t->term_cap) {
            size_t nc = t->term_cap ? t->term_cap * 2u : 32u;
            size_t *p = (size_t *)realloc(t->term_indices, nc * sizeof(size_t));
            if (p) { t->term_indices = p; t->term_cap = nc; }
        }
        if (t->term_count < t->term_cap) t->term_indices[t->term_count++] = idx;
    }
    return (uint32_t)idx;
}

static uint32_t sh_nearest_sample(const sh_sample_t *samples, size_t sample_count,
                                  int64_t cx, int64_t cy, int64_t cz, int64_t *out_dist2)
{
    uint32_t best_id = 0u;
    int64_t best_d2 = INT64_MAX;
    for (size_t i = 0; i < sample_count; i++) {
        int64_t dx = (int64_t)samples[i].xyz[0] - cx;
        int64_t dy = (int64_t)samples[i].xyz[1] - cy;
        int64_t dz = (int64_t)samples[i].xyz[2] - cz;
        int64_t d2 = dx * dx + dy * dy + dz * dz;
        if (d2 < best_d2) {
            best_d2 = d2;
            best_id = (uint32_t)i;
        }
    }
    *out_dist2 = best_d2;
    return best_id;
}

static int cmp_u32_asc(const void *a, const void *b)
{
    uint32_t ua = *(const uint32_t *)a;
    uint32_t ub = *(const uint32_t *)b;
    return (ua < ub) ? -1 : ((ua > ub) ? 1 : 0);
}

static uint32_t sh_build_octree(sh_tree_t *t, const sh_sample_t *samples, size_t sample_count,
                                int64_t ox, int64_t oy, int64_t oz, int64_t side)
{
    if (t->oom) return 0u;
    uint32_t nearest[8];
    uint32_t min_id = 0xFFFFFFFFu, max_id = 0u;
    int64_t min_d2 = INT64_MAX;

    for (int c = 0; c < 8; c++) {
        int64_t cx = ox + ((c & 1) ? side : 0);
        int64_t cy = oy + (((c >> 1) & 1) ? side : 0);
        int64_t cz = oz + (((c >> 2) & 1) ? side : 0);
        int64_t d2 = 0;
        uint32_t id = sh_nearest_sample(samples, sample_count, cx, cy, cz, &d2);
        nearest[c] = AMBIENTSH_LEAF_TAG | id;
        if (id < min_id) min_id = id;
        if (id > max_id) max_id = id;
        if (d2 < min_d2) min_d2 = d2;
    }

    if (side > 64 && min_d2 < side * side && min_id != max_id) {
        sh_node8_t placeholder;
        memset(&placeholder, 0, sizeof(placeholder));
        size_t my_idx = sh_push_node(t, &placeholder);
        int64_t half = side / 2;
        uint32_t ch[8];
        for (int c = 0; c < 8; c++) {
            int64_t cx = ox + ((c & 1) ? half : 0);
            int64_t cy = oy + (((c >> 1) & 1) ? half : 0);
            int64_t cz = oz + (((c >> 2) & 1) ? half : 0);
            ch[c] = sh_build_octree(t, samples, sample_count, cx, cy, cz, half);
        }
        if (!t->oom) memcpy(t->nodes[my_idx].child, ch, 32u);
        return (uint32_t)my_idx;
    }

    if (min_id == max_id) {
        return AMBIENTSH_LEAF_TAG | min_id;
    }

    /* Sort and deduplicate the 2..8 distinct leaf IDs, padding tail with last ID. */
    uint32_t sorted[8];
    memcpy(sorted, nearest, 32u);
    qsort(sorted, 8u, sizeof(uint32_t), cmp_u32_asc);
    uint32_t uniq[8];
    size_t ucnt = 0u;
    for (int i = 0; i < 8; i++) {
        if (ucnt == 0u || sorted[i] != uniq[ucnt - 1u]) uniq[ucnt++] = sorted[i];
    }
    while (ucnt < 8u) {
        uniq[ucnt] = uniq[ucnt - 1u];
        ucnt++;
    }
    return sh_intern_terminal(t, uniq);
}

static int cmp_sample_xyz(const void *a, const void *b)
{
    const sh_sample_t *sa = (const sh_sample_t *)a;
    const sh_sample_t *sb = (const sh_sample_t *)b;
    for (int k = 0; k < 3; k++) {
        if (sa->xyz[k] != sb->xyz[k]) return (sa->xyz[k] < sb->xyz[k]) ? -1 : 1;
    }
    return 0;
}

static int16_t snap_lattice_64(float v)
{
    int q = (int)floorf(v / 64.0f + 0.5f) * 64;
    if (q < -32704) q = -32704;
    if (q > 32704)  q = 32704;
    return (int16_t)q;
}

static void eval_sh9_basis(float dx, float dy, float dz, float out_b[9])
{
    out_b[0] = 0.282095f;
    out_b[1] = 0.488603f * dy * (2.0f / 3.0f);
    out_b[2] = 0.488603f * dz * (2.0f / 3.0f);
    out_b[3] = 0.488603f * dx * (2.0f / 3.0f);
    out_b[4] = 1.092548f * dx * dy * 0.25f;
    out_b[5] = 1.092548f * dy * dz * 0.25f;
    out_b[6] = 0.315392f * (3.0f * dz * dz - 1.0f) * 0.25f;
    out_b[7] = 1.092548f * dx * dz * 0.25f;
    out_b[8] = 0.546274f * (dx * dx - dy * dy) * 0.25f;
}

int light_bake_ambientsh_scene(const float bounds[6], int grid_x, int grid_y, int grid_z,
                               const float ambient_rgb[3],
                               const df_world_light_t *lights, size_t light_count,
                               w_buf_t *out_sh, df_diag_list_t *diags)
{
    if (!bounds || !out_sh) return 0;
    int gx = (grid_x > 0) ? grid_x : 2;
    int gy = (grid_y > 0) ? grid_y : 2;
    int gz = (grid_z > 0) ? grid_z : 1;
    if (gx > 64) gx = 64;
    if (gy > 64) gy = 64;
    if (gz > 32) gz = 32;

    float amb[3] = { 0.0f, 0.0f, 0.0f };
    if (ambient_rgb) {
        for (int c = 0; c < 3; c++) amb[c] = (ambient_rgb[c] > 0.0f) ? ambient_rgb[c] : 0.0f;
    }
    int has_any_energy = (amb[0] > 0.0f || amb[1] > 0.0f || amb[2] > 0.0f);
    for (size_t l = 0; l < light_count && !has_any_energy; l++) {
        if (lights[l].color_rgb[0] > 0.0f || lights[l].color_rgb[1] > 0.0f || lights[l].color_rgb[2] > 0.0f) {
            has_any_energy = 1;
        }
    }
    if (!has_any_energy) {
        amb[0] = 0.05f;
        amb[1] = 0.05f;
        amb[2] = 0.06f;
    }

    size_t max_raw = (size_t)gx * (size_t)gy * (size_t)gz;
    sh_sample_t *samples = (sh_sample_t *)calloc(max_raw ? max_raw : 1u, sizeof(sh_sample_t));
    if (!samples) return 0;

    size_t raw_n = 0u;
    float sx = bounds[3] - bounds[0];
    float sy = bounds[4] - bounds[1];
    float sz = bounds[5] - bounds[2];
    for (int ix = 0; ix < gx; ix++) {
        float fx = (gx == 1) ? 0.5f : ((float)ix + 0.5f) / (float)gx;
        float px = bounds[0] + fx * sx;
        for (int iy = 0; iy < gy; iy++) {
            float fy = (gy == 1) ? 0.5f : ((float)iy + 0.5f) / (float)gy;
            float py = bounds[1] + fy * sy;
            for (int iz = 0; iz < gz; iz++) {
                float fz = (gz == 1) ? 0.0f : ((float)iz + 0.5f) / (float)gz;
                float pz = (gz == 1) ? (bounds[2] + 64.0f) : (bounds[2] + fz * sz);
                samples[raw_n].xyz[0] = snap_lattice_64(px);
                samples[raw_n].xyz[1] = snap_lattice_64(py);
                samples[raw_n].xyz[2] = snap_lattice_64(pz);
                raw_n++;
            }
        }
    }

    /* Sort & deduplicate 64-unit lattice positions so every sample is a unique octree corner. */
    qsort(samples, raw_n, sizeof(sh_sample_t), cmp_sample_xyz);
    size_t scount = 0u;
    for (size_t i = 0; i < raw_n; i++) {
        if (scount == 0u || cmp_sample_xyz(&samples[i], &samples[scount - 1u]) != 0) {
            samples[scount++] = samples[i];
        }
    }

    /* Project ambient + lights onto the 9 real SH bands at each probe. */
    for (size_t i = 0; i < scount; i++) {
        sh_sample_t *sp = &samples[i];
        memset(sp->rgb27, 0, sizeof(sp->rgb27));
        sp->rgb27[0] = amb[0];
        sp->rgb27[1] = amb[1];
        sp->rgb27[2] = amb[2];

        for (size_t l = 0; l < light_count; l++) {
            const df_world_light_t *lt = &lights[l];
            float lcol[3] = {
                lt->color_rgb[0] > 0.0f ? lt->color_rgb[0] : 0.0f,
                lt->color_rgb[1] > 0.0f ? lt->color_rgb[1] : 0.0f,
                lt->color_rgb[2] > 0.0f ? lt->color_rgb[2] : 0.0f
            };
            if (lcol[0] <= 0.0f && lcol[1] <= 0.0f && lcol[2] <= 0.0f) continue;

            if (lt->kind == 2) {
                /* Sky hemisphere fill */
                const float k_sky_z = 0.4330127f; /* sqrt(3)/4 */
                for (int c = 0; c < 3; c++) {
                    sp->rgb27[0 * 3 + c] += lcol[c] * 0.5f;
                    sp->rgb27[2 * 3 + c] += lcol[c] * k_sky_z;
                }
                continue;
            }

            float vx = lt->pos_or_dir[0];
            float vy = lt->pos_or_dir[1];
            float vz = lt->pos_or_dir[2];
            float gain = 1.0f;
            if (lt->kind == 0) {
                vx -= (float)sp->xyz[0];
                vy -= (float)sp->xyz[1];
                vz -= (float)sp->xyz[2];
                float rad = (lt->radius > 1.0f) ? lt->radius : 512.0f;
                float r2 = (vx * vx + vy * vy + vz * vz) / (rad * rad);
                float denom = 1.0f + r2;
                gain = 1.0f / (denom * denom);
            }
            float vlen = sqrtf(vx * vx + vy * vy + vz * vz);
            if (vlen <= 1e-5f) {
                vx = 0.0f; vy = 0.0f; vz = 1.0f; vlen = 1.0f;
            }
            float basis[9];
            eval_sh9_basis(vx / vlen, vy / vlen, vz / vlen, basis);
            for (int band = 0; band < 9; band++) {
                for (int c = 0; c < 3; c++) {
                    sp->rgb27[band * 3 + c] += basis[band] * gain * lcol[c];
                }
            }
        }

        for (int k = 0; k < 27; k++) {
            if (!isfinite(sp->rgb27[k])) sp->rgb27[k] = 0.0f;
            if (sp->rgb27[k] > 65504.0f)  sp->rgb27[k] = 65504.0f;
            if (sp->rgb27[k] < -65504.0f) sp->rgb27[k] = -65504.0f;
        }
    }

    sh_tree_t tree;
    memset(&tree, 0, sizeof(tree));
    uint32_t root = sh_build_octree(&tree, samples, scount, -32768, -32768, -32768, 65536);
    if (root & AMBIENTSH_LEAF_TAG) {
        sh_node8_t single;
        for (int c = 0; c < 8; c++) single.child[c] = root;
        sh_push_node(&tree, &single);
    }

    if (tree.oom || tree.count == 0u) {
        free(tree.nodes);
        free(tree.term_indices);
        free(samples);
        df_diag_add(diags, 3, DF_SEV_ERROR, "AMBIENTSH_OOM", "", 0,
                    "Out of memory building .ambientsh octree DAG.");
        return 0;
    }

    w_buf_u32be(out_sh, AMBIENTSH_MAGIC);
    w_buf_u32be(out_sh, (uint32_t)tree.count);
    w_buf_u32be(out_sh, (uint32_t)scount);
    for (size_t i = 0; i < tree.count; i++) {
        for (int c = 0; c < 8; c++) w_buf_u32be(out_sh, tree.nodes[i].child[c]);
    }
    for (size_t i = 0; i < scount; i++) {
        for (int k = 0; k < 27; k++) w_buf_u16be(out_sh, f32_to_f16(samples[i].rgb27[k]));
        for (int k = 0; k < 3; k++)  w_buf_i16be(out_sh, samples[i].xyz[k]);
    }

    free(tree.nodes);
    free(tree.term_indices);
    free(samples);
    return !out_sh->oom;
}

/* --------------------------------------------------------------------------
 * 3. Offline .ambientsh Structural & DAG Verifier
 * -------------------------------------------------------------------------- */

static int amb_dfs_dag(uint32_t idx, const uint8_t *node_bytes, uint32_t node_count,
                       uint8_t *state, uint32_t *height, uint64_t *cost,
                       uint8_t *sample_seen, uint32_t sample_count)
{
    if (idx >= node_count) return 0;
    if (state[idx] == 1u) return 0; /* cycle */
    if (state[idx] == 2u) return 1; /* shared DAG node already verified */
    state[idx] = 1u;

    uint32_t max_h = 0u;
    uint64_t sum_cost = 1u;
    const uint8_t *row = node_bytes + (size_t)idx * 32u;
    for (int c = 0; c < 8; c++) {
        uint32_t ref = w_rd_u32be(row + (size_t)c * 4u);
        if (ref & 0x80000000u) return 0; /* reserved bit 31 must be 0 */
        if (ref & AMBIENTSH_LEAF_TAG) {
            uint32_t sid = ref ^ AMBIENTSH_LEAF_TAG;
            if (sid >= sample_count) return 0;
            sample_seen[sid] = 1u;
            if (1u > max_h) max_h = 1u;
        } else {
            if (ref >= node_count) return 0;
            if (!amb_dfs_dag(ref, node_bytes, node_count, state, height, cost, sample_seen, sample_count)) {
                return 0;
            }
            uint32_t ch_h = height[ref] + 1u;
            if (ch_h > max_h) max_h = ch_h;
            sum_cost += cost[ref];
            if (sum_cost > AMBIENTSH_MAX_COST) return 0;
        }
    }
    if (max_h > AMBIENTSH_MAX_DEPTH) return 0;
    height[idx] = max_h;
    cost[idx] = sum_cost;
    state[idx] = 2u;
    return 1;
}

int df_validate_ambientsh_bytes(const uint8_t *bytes, size_t len, df_ambientsh_info_t *out_info, df_diag_list_t *diags)
{
    if (out_info) memset(out_info, 0, sizeof(*out_info));
    if (!bytes || len < 12u || len > AMBIENTSH_MAX_BYTES) {
        df_diag_add(diags, 3, DF_SEV_ERROR, "AMBIENTSH_BAD_SIZE", "", 0,
                    "Invalid .ambientsh byte size.");
        return 0;
    }
    uint32_t magic = w_rd_u32be(bytes + 0u);
    uint32_t n_nodes = w_rd_u32be(bytes + 4u);
    uint32_t n_samples = w_rd_u32be(bytes + 8u);
    if (magic != AMBIENTSH_MAGIC || n_nodes == 0u || n_samples == 0u ||
        12u + (size_t)n_nodes * 32u + (size_t)n_samples * 60u != len) {
        df_diag_add(diags, 3, DF_SEV_ERROR, "AMBIENTSH_BAD_HEADER", "", 0,
                    "Invalid .ambientsh magic (expected 0x21155702), counts, or file length.");
        return 0;
    }

    uint8_t  *state       = (uint8_t *)calloc(n_nodes, 1u);
    uint32_t *height      = (uint32_t *)calloc(n_nodes, sizeof(uint32_t));
    uint64_t *cost        = (uint64_t *)calloc(n_nodes, sizeof(uint64_t));
    uint8_t  *sample_seen = (uint8_t *)calloc(n_samples, 1u);
    sh_sample_t *pos_chk  = (sh_sample_t *)calloc(n_samples, sizeof(sh_sample_t));
    int ok = (state && height && cost && sample_seen && pos_chk);
    if (!ok) goto cleanup;

    if (!amb_dfs_dag(0u, bytes + 12u, n_nodes, state, height, cost, sample_seen, n_samples)) {
        ok = 0;
    } else {
        for (uint32_t i = 0; i < n_nodes; i++) if (state[i] != 2u) ok = 0;
        for (uint32_t s = 0; s < n_samples; s++) if (!sample_seen[s]) ok = 0;
    }
    if (!ok) {
        df_diag_add(diags, 3, DF_SEV_ERROR, "AMBIENTSH_BAD_DAG", "", 0,
                    "Invalid .ambientsh octree DAG (cycle, depth > 11, cost > 2^21, or unreachable node/sample).");
        goto cleanup;
    }

    const uint8_t *s_base = bytes + 12u + (size_t)n_nodes * 32u;
    int any_nonzero = 0;
    for (uint32_t s = 0; s < n_samples && ok; s++) {
        const uint8_t *sp = s_base + (size_t)s * 60u;
        for (int k = 0; k < 27; k++) {
            uint16_t h = w_rd_u16be(sp + (size_t)k * 2u);
            if (!f16_is_finite_and_nonzero(h, &any_nonzero)) { ok = 0; break; }
        }
        pos_chk[s].xyz[0] = w_rd_i16be(sp + 54u);
        pos_chk[s].xyz[1] = w_rd_i16be(sp + 56u);
        pos_chk[s].xyz[2] = w_rd_i16be(sp + 58u);
    }
    if (ok) {
        qsort(pos_chk, n_samples, sizeof(sh_sample_t), cmp_sample_xyz);
        for (uint32_t s = 1u; s < n_samples; s++) {
            if (cmp_sample_xyz(&pos_chk[s], &pos_chk[s - 1u]) == 0) { ok = 0; break; }
        }
    }
    if (!ok) {
        df_diag_add(diags, 3, DF_SEV_ERROR, "AMBIENTSH_BAD_SAMPLES", "", 0,
                    "Non-finite binary16 SH coefficient or duplicate probe XYZ coordinate.");
        goto cleanup;
    }

    if (out_info) {
        out_info->magic = magic;
        out_info->node_count = n_nodes;
        out_info->sample_count = n_samples;
        out_info->max_dag_depth = height[0];
        out_info->has_nonzero_irradiance = any_nonzero;
    }

cleanup:
    free(state);
    free(height);
    free(cost);
    free(sample_seen);
    free(pos_chk);
    return ok;
}

int df_validate_ambientsh_file(const char *path, df_ambientsh_info_t *out_info, df_diag_list_t *diags)
{
    uint8_t *buf = NULL;
    size_t len = 0u;
    if (!w_read_file(path, &buf, &len)) {
        df_diag_add(diags, 3, DF_SEV_ERROR, "AMBIENTSH_READ_FAILED", path ? path : "", 0,
                    "Unable to read .ambientsh file.");
        return 0;
    }
    int ok = df_validate_ambientsh_bytes(buf, len, out_info, diags);
    free(buf);
    return ok;
}

/* --------------------------------------------------------------------------
 * 4. Public Entry Point: df_cook_ambientsh
 * -------------------------------------------------------------------------- */

int df_cook_ambientsh(const df_cook_light_req_t *req, df_diag_list_t *diags)
{
    if (!req || !req->out_ambientsh_path || !req->out_ambientsh_path[0]) {
        df_diag_add(diags, 3, DF_SEV_ERROR, "AMBIENTSH_INVALID_REQ", "", 0,
                    "df_cook_ambientsh requires a valid out_ambientsh_path.");
        return 0;
    }

    float bounds[6] = { -512.0f, -512.0f, 0.0f, 512.0f, 512.0f, 256.0f };
    df_world_light_t *lights = NULL;
    size_t light_count = 0u;

    if (req->world_dir && req->world_dir[0]) {
        char meta_path[1200];
        snprintf(meta_path, sizeof(meta_path), "%s\\world_meta.json", req->world_dir);
        uint8_t *meta_raw = NULL;
        size_t meta_len = 0u;
        if (w_read_file(meta_path, &meta_raw, &meta_len) && meta_raw) {
            mpj *dom = mpj_parse_decoded((const char *)meta_raw, meta_len, 64u);
            if (dom && dom->type == MPJ_OBJ) {
                const mpj *jb = mpj_get(dom, "bounds");
                if (jb && jb->type == MPJ_ARR && jb->n == 6) {
                    float tb[6];
                    for (int k = 0; k < 6; k++) tb[k] = (float)mpj_num(jb->items[k]);
                    if (tb[3] > tb[0] && tb[4] > tb[1] && tb[5] > tb[2]) {
                        memcpy(bounds, tb, sizeof(bounds));
                    }
                }
                const mpj *jl = mpj_get(dom, "lights");
                if (jl && jl->type == MPJ_ARR && jl->n > 0) {
                    lights = (df_world_light_t *)calloc((size_t)jl->n, sizeof(df_world_light_t));
                    if (lights) {
                        for (int i = 0; i < jl->n; i++) {
                            const mpj *it = jl->items[i];
                            lights[light_count].kind = (int)mpj_int(mpj_get(it, "kind"));
                            const mpj *jp = mpj_get(it, "pos");
                            if (jp && jp->type == MPJ_ARR && jp->n >= 3) {
                                for (int k = 0; k < 3; k++) lights[light_count].pos_or_dir[k] = (float)mpj_num(jp->items[k]);
                            }
                            const mpj *jc = mpj_get(it, "color");
                            if (jc && jc->type == MPJ_ARR && jc->n >= 3) {
                                for (int k = 0; k < 3; k++) lights[light_count].color_rgb[k] = (float)mpj_num(jc->items[k]);
                            }
                            lights[light_count].radius = (float)mpj_num(mpj_get(it, "radius"));
                            light_count++;
                        }
                    }
                }
            }
            if (dom) mpj_free(dom);
            free(meta_raw);
        }
    }

    w_buf_t sh;
    w_buf_init(&sh);
    int ok = light_bake_ambientsh_scene(bounds, req->grid_x, req->grid_y, req->grid_z,
                                        req->ambient_rgb, lights, light_count, &sh, diags);
    free(lights);
    if (!ok) {
        w_buf_free(&sh);
        return 0;
    }

    if (!df_validate_ambientsh_bytes(sh.data, sh.len, NULL, diags)) {
        w_buf_free(&sh);
        return 0;
    }
    if (!w_write_file(req->out_ambientsh_path, sh.data, sh.len)) {
        w_buf_free(&sh);
        df_diag_add(diags, 3, DF_SEV_ERROR, "AMBIENTSH_WRITE_FAILED", req->out_ambientsh_path, 0,
                    "Failed to write .ambientsh output file.");
        return 0;
    }
    w_buf_free(&sh);
    return 1;
}
