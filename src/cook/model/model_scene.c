/* model_scene.c -- Unified scene loader (.obj, .gltf/.glb via cgltf, .fbx via ufbx)
 * and shared matrix / quaternion / CRC helpers.
 */
#define _CRT_SECURE_NO_WARNINGS
#define WIN32_LEAN_AND_MEAN
#include <windows.h>

#include <ctype.h>
#include <math.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#include "cgltf/cgltf.h"
#include "ufbx/ufbx.h"
#include "model_internal.h"

/* ---------------- CRC32 & CRC-16-CCITT (crc_hqx) ---------------- */

uint32_t df_model_crc32(const void *data, size_t len)
{
    const uint8_t *p = (const uint8_t *)data;
    uint32_t crc = 0xFFFFFFFFu;
    for (size_t i = 0; i < len; ++i) {
        crc ^= (uint32_t)p[i];
        for (int b = 0; b < 8; ++b) {
            uint32_t mask = (uint32_t)(-(int)(crc & 1u));
            crc = (crc >> 1) ^ (0xEDB88320u & mask);
        }
    }
    return ~crc;
}

uint16_t df_model_crc16_hqx(const void *data, size_t len)
{
    const uint8_t *p = (const uint8_t *)data;
    uint16_t crc = 0xFFFFu;
    for (size_t i = 0; i < len; ++i) {
        crc ^= (uint16_t)((uint16_t)p[i] << 8);
        for (int b = 0; b < 8; ++b) {
            if (crc & 0x8000u) crc = (uint16_t)((crc << 1) ^ 0x1021u);
            else crc = (uint16_t)(crc << 1);
        }
    }
    return crc;
}

/* ---------------- File & Path Helpers ---------------- */

static int ensure_parent_dir(const char *file_path)
{
    if (!file_path || !file_path[0]) return 0;
    char tmp[1200];
    size_t n = strlen(file_path);
    if (n >= sizeof(tmp)) return 0;
    memcpy(tmp, file_path, n + 1);
    for (size_t i = 0; i < n; ++i) if (tmp[i] == '/') tmp[i] = '\\';
    for (size_t i = 1; i < n; ++i) {
        if (tmp[i] == '\\') {
            if (i == 2 && tmp[1] == ':') continue;
            tmp[i] = '\0';
            CreateDirectoryA(tmp, NULL);
            tmp[i] = '\\';
        }
    }
    return 1;
}

int df_model_read_file(const char *path, uint8_t **out_buf, size_t *out_len)
{
    if (out_buf) *out_buf = NULL;
    if (out_len) *out_len = 0;
    if (!path || !out_buf || !out_len) return 0;
    FILE *f = fopen(path, "rb");
    if (!f) return 0;
    if (fseek(f, 0, SEEK_END) != 0) { fclose(f); return 0; }
    long sz = ftell(f);
    if (sz < 0) { fclose(f); return 0; }
    if (fseek(f, 0, SEEK_SET) != 0) { fclose(f); return 0; }
    uint8_t *buf = (uint8_t *)malloc((size_t)sz + 1u);
    if (!buf) { fclose(f); return 0; }
    size_t got = sz > 0 ? fread(buf, 1, (size_t)sz, f) : 0;
    fclose(f);
    if (got != (size_t)sz) { free(buf); return 0; }
    buf[got] = 0;
    *out_buf = buf;
    *out_len = got;
    return 1;
}

int df_model_write_file(const char *path, const uint8_t *buf, size_t len)
{
    if (!path || (!buf && len > 0)) return 0;
    ensure_parent_dir(path);
    FILE *f = fopen(path, "wb");
    if (!f) return 0;
    size_t put = len > 0 ? fwrite(buf, 1, len, f) : 0;
    fclose(f);
    return put == len ? 1 : 0;
}

void df_model_resolve_material(const char *prim_mat, const char *req_mat, char *out_mat, size_t cap)
{
    if (!cap) return;
    const char *src = (req_mat && req_mat[0]) ? req_mat : ((prim_mat && prim_mat[0]) ? prim_mat : "colors/white");
    char tmp[512];
    size_t n = strlen(src);
    if (n >= sizeof(tmp)) n = sizeof(tmp) - 1u;
    for (size_t i = 0; i < n; ++i) {
        tmp[i] = (src[i] == '\\') ? '/' : src[i];
    }
    tmp[n] = '\0';
    if (n > 5 && _stricmp(tmp + n - 5, ".decl") == 0) tmp[n - 5] = '\0';
    if (!strchr(tmp, '/')) {
        snprintf(out_mat, cap, "materials/%s", tmp);
    } else {
        snprintf(out_mat, cap, "%s", tmp);
    }
}

void df_model_derive_skel_logical_path(const char *output_or_skel_path, char *out_logical, size_t cap)
{
    if (!cap) return;
    if (!output_or_skel_path || !output_or_skel_path[0]) {
        snprintf(out_logical, cap, "md6/custom_rig.md6skl");
        return;
    }
    char norm[1024];
    size_t n = strlen(output_or_skel_path);
    if (n >= sizeof(norm)) n = sizeof(norm) - 1u;
    for (size_t i = 0; i < n; ++i) {
        char c = output_or_skel_path[i];
        if (c == '\\') c = '/';
        norm[i] = c;
    }
    norm[n] = '\0';

    const char *meshes = strstr(norm, "/meshes/");
    const char *stem_start = NULL;
    if (meshes) {
        stem_start = meshes + 8;
    } else if (strncmp(norm, "meshes/", 7) == 0) {
        stem_start = norm + 7;
    } else {
        const char *slash = strrchr(norm, '/');
        stem_start = slash ? (slash + 1) : norm;
    }

    char stem[512];
    snprintf(stem, sizeof(stem), "%s", stem_start);
    char *dot = strrchr(stem, '.');
    if (dot) *dot = '\0';
    snprintf(out_logical, cap, "md6/%s.md6skl", stem[0] ? stem : "custom_rig");
}

/* ---------------- Matrix & Quaternion Helpers (Row-Major 4x4) ---------------- */

void df_mat4_identity(float out[16])
{
    memset(out, 0, 16 * sizeof(float));
    out[0] = out[5] = out[10] = out[15] = 1.0f;
}

void df_mat4_mul(const float a[16], const float b[16], float out[16])
{
    float r[16];
    for (int row = 0; row < 4; ++row) {
        for (int col = 0; col < 4; ++col) {
            r[row * 4 + col] =
                a[row * 4 + 0] * b[0 * 4 + col] +
                a[row * 4 + 1] * b[1 * 4 + col] +
                a[row * 4 + 2] * b[2 * 4 + col] +
                a[row * 4 + 3] * b[3 * 4 + col];
        }
    }
    memcpy(out, r, sizeof(r));
}

float df_mat3_det_from_mat4(const float m[16])
{
    return m[0] * (m[5] * m[10] - m[6] * m[9]) -
           m[1] * (m[4] * m[10] - m[6] * m[8]) +
           m[2] * (m[4] * m[9]  - m[5] * m[8]);
}

int df_mat4_invert(const float m[16], float inv_out[16])
{
    double inv[16], det;
    double a[16];
    for (int i = 0; i < 16; ++i) a[i] = (double)m[i];

    inv[0] = a[5]  * a[10] * a[15] - a[5]  * a[11] * a[14] - a[9]  * a[6]  * a[15] +
             a[9]  * a[7]  * a[14] + a[13] * a[6]  * a[11] - a[13] * a[7]  * a[10];
    inv[4] = -a[4] * a[10] * a[15] + a[4]  * a[11] * a[14] + a[8]  * a[6]  * a[15] -
              a[8] * a[7]  * a[14] - a[12] * a[6]  * a[11] + a[12] * a[7]  * a[10];
    inv[8] = a[4]  * a[9]  * a[15] - a[4]  * a[11] * a[13] - a[8]  * a[5]  * a[15] +
             a[8]  * a[7]  * a[13] + a[12] * a[5]  * a[11] - a[12] * a[7]  * a[9];
    inv[12]= -a[4] * a[9]  * a[14] + a[4]  * a[10] * a[13] + a[8]  * a[5]  * a[14] -
              a[8] * a[6]  * a[13] - a[12] * a[5]  * a[10] + a[12] * a[6]  * a[9];

    inv[1] = -a[1] * a[10] * a[15] + a[1]  * a[11] * a[14] + a[9]  * a[2]  * a[15] -
              a[9] * a[3]  * a[14] - a[13] * a[2]  * a[11] + a[13] * a[3]  * a[10];
    inv[5] = a[0]  * a[10] * a[15] - a[0]  * a[11] * a[14] - a[8]  * a[2]  * a[15] +
             a[8]  * a[3]  * a[14] + a[12] * a[2]  * a[11] - a[12] * a[3]  * a[10];
    inv[9] = -a[0] * a[9]  * a[15] + a[0]  * a[11] * a[13] + a[8]  * a[1]  * a[15] -
              a[8] * a[3]  * a[13] - a[12] * a[1]  * a[11] + a[12] * a[3]  * a[9];
    inv[13]= a[0]  * a[9]  * a[14] - a[0]  * a[10] * a[13] - a[8]  * a[1]  * a[14] +
             a[8]  * a[2]  * a[13] + a[12] * a[1]  * a[10] - a[12] * a[2]  * a[9];

    inv[2] = a[1]  * a[6]  * a[15] - a[1]  * a[7]  * a[14] - a[5]  * a[2]  * a[15] +
             a[5]  * a[3]  * a[14] + a[13] * a[2]  * a[7]  - a[13] * a[3]  * a[6];
    inv[6] = -a[0] * a[6]  * a[15] + a[0]  * a[7]  * a[14] + a[4]  * a[2]  * a[15] -
              a[4] * a[3]  * a[14] - a[12] * a[2]  * a[7]  + a[12] * a[3]  * a[6];
    inv[10]= a[0]  * a[5]  * a[15] - a[0]  * a[7]  * a[13] - a[4]  * a[1]  * a[15] +
             a[4]  * a[3]  * a[13] + a[12] * a[1]  * a[7]  - a[12] * a[3]  * a[5];
    inv[14]= -a[0] * a[5]  * a[14] + a[0]  * a[6]  * a[13] + a[4]  * a[1]  * a[14] -
              a[4] * a[2]  * a[13] - a[12] * a[1]  * a[6]  + a[12] * a[2]  * a[5];

    inv[3] = -a[1] * a[6]  * a[11] + a[1]  * a[7]  * a[10] + a[5]  * a[2]  * a[11] -
              a[5] * a[3]  * a[10] - a[9]  * a[2]  * a[7]  + a[9]  * a[3]  * a[6];
    inv[7] = a[0]  * a[6]  * a[11] - a[0]  * a[7]  * a[10] - a[4]  * a[2]  * a[11] +
             a[4]  * a[3]  * a[10] + a[8]  * a[2]  * a[7]  - a[8]  * a[3]  * a[6];
    inv[11]= -a[0] * a[5]  * a[11] + a[0]  * a[7]  * a[9]  + a[4]  * a[1]  * a[11] -
              a[4] * a[3]  * a[9]  - a[8]  * a[1]  * a[7]  + a[8]  * a[3]  * a[5];
    inv[15]= a[0]  * a[5]  * a[10] - a[0]  * a[6]  * a[9]  - a[4]  * a[1]  * a[10] +
             a[4]  * a[2]  * a[9]  + a[8]  * a[1]  * a[6]  - a[8]  * a[2]  * a[5];

    det = a[0] * inv[0] + a[1] * inv[4] + a[2] * inv[8] + a[3] * inv[12];
    if (fabs(det) < 1e-18) {
        df_mat4_identity(inv_out);
        return 0;
    }
    det = 1.0 / det;
    for (int i = 0; i < 16; ++i) inv_out[i] = (float)(inv[i] * det);
    return 1;
}

void df_quat_normalize(float q[4])
{
    float n = sqrtf(q[0] * q[0] + q[1] * q[1] + q[2] * q[2] + q[3] * q[3]);
    if (n > 1e-8f) {
        q[0] /= n; q[1] /= n; q[2] /= n; q[3] /= n;
    } else {
        q[0] = q[1] = q[2] = 0.0f; q[3] = 1.0f;
    }
}

void df_mat4_from_trs(const float t[3], const float q_in[4], const float s[3], float out[16])
{
    float q[4] = { q_in[0], q_in[1], q_in[2], q_in[3] };
    df_quat_normalize(q);
    float x = q[0], y = q[1], z = q[2], w = q[3];
    float r00 = 1.0f - 2.0f * (y * y + z * z);
    float r01 = 2.0f * (x * y - z * w);
    float r02 = 2.0f * (x * z + y * w);
    float r10 = 2.0f * (x * y + z * w);
    float r11 = 1.0f - 2.0f * (x * x + z * z);
    float r12 = 2.0f * (y * z - x * w);
    float r20 = 2.0f * (x * z - y * w);
    float r21 = 2.0f * (y * z + x * w);
    float r22 = 1.0f - 2.0f * (x * x + y * y);

    out[0]  = r00 * s[0]; out[1]  = r01 * s[1]; out[2]  = r02 * s[2]; out[3]  = t[0];
    out[4]  = r10 * s[0]; out[5]  = r11 * s[1]; out[6]  = r12 * s[2]; out[7]  = t[1];
    out[8]  = r20 * s[0]; out[9]  = r21 * s[1]; out[10] = r22 * s[2]; out[11] = t[2];
    out[12] = 0.0f;       out[13] = 0.0f;       out[14] = 0.0f;       out[15] = 1.0f;
}

void df_quat_from_mat4(const float m[16], float out_xyzw[4])
{
    double a = m[0], b = m[5], c = m[10];
    double x = (double)m[1] + m[4];
    double y = (double)m[2] + m[8];
    double z = (double)m[6] + m[9];
    double u = (double)m[9] - m[6];
    double v = (double)m[2] - m[8];
    double w = (double)m[4] - m[1];
    double rows[4][4] = {
        { 1.0 + a - b - c, x, y, u },
        { x, 1.0 - a + b - c, z, v },
        { y, z, 1.0 - a - b + c, w },
        { u, v, w, 1.0 + a + b + c }
    };
    int best = 0;
    for (int i = 1; i < 4; ++i) {
        if (rows[i][i] > rows[best][best]) best = i;
    }
    double len = sqrt(rows[best][0] * rows[best][0] + rows[best][1] * rows[best][1] +
                      rows[best][2] * rows[best][2] + rows[best][3] * rows[best][3]);
    if (len > 1e-12) {
        for (int i = 0; i < 4; ++i) out_xyzw[i] = (float)(rows[best][i] / len);
    } else {
        out_xyzw[0] = out_xyzw[1] = out_xyzw[2] = 0.0f;
        out_xyzw[3] = 1.0f;
    }
}

void df_quat_slerp(const float a[4], const float b_in[4], float t, float out_q[4])
{
    float b[4] = { b_in[0], b_in[1], b_in[2], b_in[3] };
    float dot = a[0] * b[0] + a[1] * b[1] + a[2] * b[2] + a[3] * b[3];
    if (dot < 0.0f) {
        dot = -dot;
        b[0] = -b[0]; b[1] = -b[1]; b[2] = -b[2]; b[3] = -b[3];
    }
    if (dot < 0.9995f) {
        float cl = dot > 1.0f ? 1.0f : dot;
        float angle = acosf(cl);
        float sa = sinf(angle);
        float wa = sinf((1.0f - t) * angle) / sa;
        float wb = sinf(t * angle) / sa;
        for (int i = 0; i < 4; ++i) out_q[i] = a[i] * wa + b[i] * wb;
    } else {
        for (int i = 0; i < 4; ++i) out_q[i] = a[i] + (b[i] - a[i]) * t;
    }
    df_quat_normalize(out_q);
}

static void transform_prim_to_world(df_scene_prim_t *prim, const float world_mat[16], float scale)
{
    float det = df_mat3_det_from_mat4(world_mat);
    float inv_world[16];
    df_mat4_invert(world_mat, inv_world);

    for (uint32_t i = 0; i < prim->vert_count; ++i) {
        df_scene_vertex_t *v = &prim->verts[i];
        float px = v->pos[0], py = v->pos[1], pz = v->pos[2];
        v->pos[0] = (world_mat[0] * px + world_mat[1] * py + world_mat[2]  * pz + world_mat[3])  * scale;
        v->pos[1] = (world_mat[4] * px + world_mat[5] * py + world_mat[6]  * pz + world_mat[7])  * scale;
        v->pos[2] = (world_mat[8] * px + world_mat[9] * py + world_mat[10] * pz + world_mat[11]) * scale;

        if (v->has_norm) {
            /* Row-vector normal * inv(M3) == transpose(inv(M3)) * col_normal */
            float nx = v->norm[0], ny = v->norm[1], nz = v->norm[2];
            float tnx = inv_world[0] * nx + inv_world[4] * ny + inv_world[8]  * nz;
            float tny = inv_world[1] * nx + inv_world[5] * ny + inv_world[9]  * nz;
            float tnz = inv_world[2] * nx + inv_world[6] * ny + inv_world[10] * nz;
            float nl = sqrtf(tnx * tnx + tny * tny + tnz * tnz);
            if (nl > 1e-8f) {
                v->norm[0] = tnx / nl;
                v->norm[1] = tny / nl;
                v->norm[2] = tnz / nl;
            } else {
                v->has_norm = 0;
            }
        }
    }

    for (uint32_t b = 0; b < prim->blendshape_count; ++b) {
        for (uint32_t i = 0; i < prim->vert_count; ++i) {
            float *dp = prim->blendshapes[b].deltas[i].dpos;
            float x = dp[0], y = dp[1], z = dp[2];
            dp[0] = (world_mat[0] * x + world_mat[1] * y + world_mat[2]  * z) * scale;
            dp[1] = (world_mat[4] * x + world_mat[5] * y + world_mat[6]  * z) * scale;
            dp[2] = (world_mat[8] * x + world_mat[9] * y + world_mat[10] * z) * scale;
        }
    }

    /* DOOM 2016 expects clockwise front faces; reverse standard CCW triangles when det > 0. */
    if (det > 0.0f) {
        for (uint32_t i = 0; i + 2u < prim->index_count; i += 3u) {
            uint32_t tmp = prim->indices[i + 1u];
            prim->indices[i + 1u] = prim->indices[i + 2u];
            prim->indices[i + 2u] = tmp;
        }
    }

    /* Generate smooth/face normals if missing. */
    int any_missing = 0;
    for (uint32_t i = 0; i < prim->vert_count; ++i) {
        if (!prim->verts[i].has_norm) { any_missing = 1; break; }
    }
    if (any_missing) {
        for (uint32_t i = 0; i < prim->vert_count; ++i) {
            if (!prim->verts[i].has_norm) {
                prim->verts[i].norm[0] = prim->verts[i].norm[1] = prim->verts[i].norm[2] = 0.0f;
            }
        }
        for (uint32_t i = 0; i + 2u < prim->index_count; i += 3u) {
            uint32_t i0 = prim->indices[i + 0u];
            uint32_t i1 = prim->indices[i + 1u];
            uint32_t i2 = prim->indices[i + 2u];
            const float *p0 = prim->verts[i0].pos;
            const float *p1 = prim->verts[i1].pos;
            const float *p2 = prim->verts[i2].pos;
            float e1[3] = { p1[0] - p0[0], p1[1] - p0[1], p1[2] - p0[2] };
            float e2[3] = { p2[0] - p0[0], p2[1] - p0[1], p2[2] - p0[2] };
            /* Clockwise front face -> outward normal is e2 x e1. */
            float fn[3] = {
                e2[1] * e1[2] - e2[2] * e1[1],
                e2[2] * e1[0] - e2[0] * e1[2],
                e2[0] * e1[1] - e2[1] * e1[0]
            };
            uint32_t tri[3] = { i0, i1, i2 };
            for (int k = 0; k < 3; ++k) {
                if (!prim->verts[tri[k]].has_norm) {
                    prim->verts[tri[k]].norm[0] += fn[0];
                    prim->verts[tri[k]].norm[1] += fn[1];
                    prim->verts[tri[k]].norm[2] += fn[2];
                }
            }
        }
        for (uint32_t i = 0; i < prim->vert_count; ++i) {
            if (!prim->verts[i].has_norm) {
                float *n = prim->verts[i].norm;
                float len = sqrtf(n[0] * n[0] + n[1] * n[1] + n[2] * n[2]);
                if (len > 1e-8f) { n[0] /= len; n[1] /= len; n[2] /= len; }
                else { n[0] = 0.0f; n[1] = 0.0f; n[2] = 1.0f; }
                prim->verts[i].has_norm = 1u;
            }
        }
    }
}

/* ---------------- Clean Fast Wavefront .OBJ Loader ---------------- */

typedef struct obj_group_acc_s {
    char name[128];
    char material[256];
    df_scene_vertex_t *verts;
    uint32_t vert_count;
    uint32_t vert_cap;
    uint32_t *indices;
    uint32_t index_count;
    uint32_t index_cap;
} obj_group_acc_t;

static int obj_parse_index_triplet(const char *tok, int nv, int nvt, int nvn, int *vi, int *ti, int *ni)
{
    *vi = *ti = *ni = -1;
    char *end1 = NULL;
    long v = strtol(tok, &end1, 10);
    if (end1 == tok || v == 0) return 0;
    *vi = (v > 0) ? ((int)v - 1) : (nv + (int)v);
    if (*vi < 0 || *vi >= nv) return 0;
    if (*end1 != '/') return 1;

    const char *p2 = end1 + 1;
    if (*p2 != '/' && *p2 != '\0') {
        char *end2 = NULL;
        long t = strtol(p2, &end2, 10);
        if (end2 != p2 && t != 0) {
            *ti = (t > 0) ? ((int)t - 1) : (nvt + (int)t);
            if (*ti < 0 || *ti >= nvt) *ti = -1;
        }
        p2 = end2;
    }
    if (*p2 == '/') {
        const char *p3 = p2 + 1;
        char *end3 = NULL;
        long n = strtol(p3, &end3, 10);
        if (end3 != p3 && n != 0) {
            *ni = (n > 0) ? ((int)n - 1) : (nvn + (int)n);
            if (*ni < 0 || *ni >= nvn) *ni = -1;
        }
    }
    return 1;
}

static uint32_t obj_append_vert(obj_group_acc_t *g, const df_scene_vertex_t *v)
{
    /* Fast recent-window vertex deduplication to share vertices within triangles/quads. */
    uint32_t window = (g->vert_count > 32u) ? (g->vert_count - 32u) : 0u;
    for (uint32_t i = g->vert_count; i > window; --i) {
        if (memcmp(&g->verts[i - 1u], v, sizeof(*v)) == 0) return i - 1u;
    }
    if (g->vert_count == g->vert_cap) {
        uint32_t ncap = g->vert_cap ? g->vert_cap * 2u : 256u;
        df_scene_vertex_t *nv = (df_scene_vertex_t *)realloc(g->verts, (size_t)ncap * sizeof(*nv));
        if (!nv) return UINT32_MAX;
        g->verts = nv;
        g->vert_cap = ncap;
    }
    g->verts[g->vert_count] = *v;
    return g->vert_count++;
}

static int obj_append_tri(obj_group_acc_t *g, uint32_t a, uint32_t b, uint32_t c)
{
    if (g->index_count + 3u > g->index_cap) {
        uint32_t ncap = g->index_cap ? g->index_cap * 2u : 512u;
        uint32_t *ni = (uint32_t *)realloc(g->indices, (size_t)ncap * sizeof(*ni));
        if (!ni) return 0;
        g->indices = ni;
        g->index_cap = ncap;
    }
    g->indices[g->index_count++] = a;
    g->indices[g->index_count++] = b;
    g->indices[g->index_count++] = c;
    return 1;
}

static int load_obj_scene(const char *path, float scale, int z_up, df_scene_t *out, df_diag_list_t *diags)
{
    uint8_t *raw = NULL;
    size_t len = 0;
    if (!df_model_read_file(path, &raw, &len)) {
        df_diag_add(diags, 0, DF_SEV_ERROR, "DF_SCENE_IO_READ", path, 0, "Could not open .obj file.");
        return 0;
    }

    if (strstr((const char *)raw, "exported by SnapMap+ from DOOM (2016)") != NULL) {
        out->detected_game_units = 1;
        z_up = 1;
    }

    float (*pos_pool)[3] = NULL; int pos_n = 0, pos_cap = 0;
    float (*uv_pool)[2]  = NULL; int uv_n  = 0, uv_cap  = 0;
    float (*nrm_pool)[3] = NULL; int nrm_n = 0, nrm_cap = 0;

    obj_group_acc_t *groups = NULL;
    uint32_t group_count = 0, group_cap = 0;
    char cur_obj[128] = "mesh_0";
    char cur_mat[256] = "";
    int active_group = -1;

    char *cursor = (char *)raw;
    while (*cursor) {
        char *line = cursor;
        char *nl = strchr(cursor, '\n');
        if (nl) {
            *nl = '\0';
            cursor = nl + 1;
        } else {
            cursor += strlen(cursor);
        }
        while (*line == ' ' || *line == '\t' || *line == '\r') line++;
        size_t l = strlen(line);
        while (l > 0 && (line[l - 1] == '\r' || line[l - 1] == ' ' || line[l - 1] == '\t')) line[--l] = '\0';
        if (!line[0] || line[0] == '#') continue;

        if (line[0] == 'v' && (line[1] == ' ' || line[1] == '\t')) {
            float x = 0.0f, y = 0.0f, z = 0.0f;
            if (sscanf(line + 2, "%f %f %f", &x, &y, &z) >= 3) {
                if (pos_n == pos_cap) {
                    pos_cap = pos_cap ? pos_cap * 2 : 256;
                    pos_pool = (float (*)[3])realloc(pos_pool, (size_t)pos_cap * sizeof(*pos_pool));
                }
                pos_pool[pos_n][0] = x; pos_pool[pos_n][1] = y; pos_pool[pos_n][2] = z;
                pos_n++;
            }
        } else if (line[0] == 'v' && line[1] == 't' && (line[2] == ' ' || line[2] == '\t')) {
            float u = 0.0f, v = 0.0f;
            if (sscanf(line + 3, "%f %f", &u, &v) >= 2) {
                if (uv_n == uv_cap) {
                    uv_cap = uv_cap ? uv_cap * 2 : 256;
                    uv_pool = (float (*)[2])realloc(uv_pool, (size_t)uv_cap * sizeof(*uv_pool));
                }
                uv_pool[uv_n][0] = u;
                uv_pool[uv_n][1] = 1.0f - v; /* OBJ bottom-left -> DOOM top-left */
                uv_n++;
            }
        } else if (line[0] == 'v' && line[1] == 'n' && (line[2] == ' ' || line[2] == '\t')) {
            float nx = 0.0f, ny = 0.0f, nz = 0.0f;
            if (sscanf(line + 3, "%f %f %f", &nx, &ny, &nz) >= 3) {
                if (nrm_n == nrm_cap) {
                    nrm_cap = nrm_cap ? nrm_cap * 2 : 256;
                    nrm_pool = (float (*)[3])realloc(nrm_pool, (size_t)nrm_cap * sizeof(*nrm_pool));
                }
                nrm_pool[nrm_n][0] = nx; nrm_pool[nrm_n][1] = ny; nrm_pool[nrm_n][2] = nz;
                nrm_n++;
            }
        } else if ((line[0] == 'o' || line[0] == 'g') && (line[1] == ' ' || line[1] == '\t')) {
            const char *nm = line + 2;
            while (*nm == ' ' || *nm == '\t') nm++;
            if (*nm) snprintf(cur_obj, sizeof(cur_obj), "%s", nm);
            active_group = -1;
        } else if (strncmp(line, "usemtl", 6) == 0 && (line[6] == ' ' || line[6] == '\t')) {
            const char *mt = line + 7;
            while (*mt == ' ' || *mt == '\t') mt++;
            snprintf(cur_mat, sizeof(cur_mat), "%s", mt);
            active_group = -1;
        } else if (line[0] == 'f' && (line[1] == ' ' || line[1] == '\t')) {
            if (active_group < 0) {
                for (uint32_t gi = 0; gi < group_count; ++gi) {
                    if (strcmp(groups[gi].name, cur_obj) == 0 && strcmp(groups[gi].material, cur_mat) == 0) {
                        active_group = (int)gi;
                        break;
                    }
                }
                if (active_group < 0) {
                    if (group_count == group_cap) {
                        group_cap = group_cap ? group_cap * 2u : 8u;
                        groups = (obj_group_acc_t *)realloc(groups, (size_t)group_cap * sizeof(*groups));
                    }
                    obj_group_acc_t *ng = &groups[group_count];
                    memset(ng, 0, sizeof(*ng));
                    snprintf(ng->name, sizeof(ng->name), "%s", cur_obj);
                    snprintf(ng->material, sizeof(ng->material), "%s", cur_mat);
                    active_group = (int)group_count++;
                }
            }
            obj_group_acc_t *g = &groups[active_group];
            uint32_t poly[64];
            uint32_t poly_n = 0;
            char *p = line + 2;
            while (*p && poly_n < 64u) {
                while (*p == ' ' || *p == '\t') p++;
                if (!*p) break;
                char *tok = p;
                while (*p && *p != ' ' && *p != '\t') p++;
                if (*p) *p++ = '\0';
                int vi = -1, ti = -1, ni = -1;
                if (!obj_parse_index_triplet(tok, pos_n, uv_n, nrm_n, &vi, &ti, &ni)) {
                    poly_n = 0;
                    break;
                }
                df_scene_vertex_t sv;
                memset(&sv, 0, sizeof(sv));
                sv.pos[0] = pos_pool[vi][0];
                sv.pos[1] = pos_pool[vi][1];
                sv.pos[2] = pos_pool[vi][2];
                sv.color[0] = sv.color[1] = sv.color[2] = sv.color[3] = 255u;
                if (ti >= 0) {
                    sv.uv0[0] = uv_pool[ti][0];
                    sv.uv0[1] = uv_pool[ti][1];
                    sv.has_uv0 = 1u;
                }
                if (ni >= 0) {
                    sv.norm[0] = nrm_pool[ni][0];
                    sv.norm[1] = nrm_pool[ni][1];
                    sv.norm[2] = nrm_pool[ni][2];
                    sv.has_norm = 1u;
                }
                uint32_t idx = obj_append_vert(g, &sv);
                if (idx == UINT32_MAX) { poly_n = 0; break; }
                poly[poly_n++] = idx;
            }
            for (uint32_t k = 1u; k + 1u < poly_n; ++k) {
                obj_append_tri(g, poly[0], poly[k], poly[k + 1u]);
            }
        }
    }

    free(raw);
    free(pos_pool);
    free(uv_pool);
    free(nrm_pool);

    uint32_t valid_groups = 0;
    for (uint32_t i = 0; i < group_count; ++i) {
        if (groups[i].index_count >= 3u) valid_groups++;
    }
    if (valid_groups == 0) {
        for (uint32_t i = 0; i < group_count; ++i) { free(groups[i].verts); free(groups[i].indices); }
        free(groups);
        df_diag_add(diags, 0, DF_SEV_ERROR, "DF_SCENE_EMPTY", path, 0, "OBJ file contains no mesh triangles.");
        return 0;
    }

    float basis[16];
    df_mat4_identity(basis);
    if (!z_up) {
        /* Y-up -> DOOM Z-up: X' = X, Y' = -Z, Z' = Y */
        memset(basis, 0, sizeof(basis));
        basis[0] = 1.0f;
        basis[6] = -1.0f;
        basis[9] = 1.0f;
        basis[15] = 1.0f;
    }
    memcpy(out->basis_mat, basis, sizeof(basis));

    out->node_count = 1u + valid_groups;
    out->nodes = (df_scene_node_t *)calloc(out->node_count, sizeof(df_scene_node_t));
    out->prim_count = valid_groups;
    out->prims = (df_scene_prim_t *)calloc(valid_groups, sizeof(df_scene_prim_t));

    snprintf(out->nodes[0].name, sizeof(out->nodes[0].name), "RootNode");
    out->nodes[0].parent = -1;
    df_mat4_identity(out->nodes[0].local_mat);
    memcpy(out->nodes[0].world_mat, basis, sizeof(basis));

    uint32_t dst_i = 0;
    for (uint32_t i = 0; i < group_count; ++i) {
        if (groups[i].index_count < 3u) {
            free(groups[i].verts);
            free(groups[i].indices);
            continue;
        }
        df_scene_node_t *nd = &out->nodes[1u + dst_i];
        snprintf(nd->name, sizeof(nd->name), "%s", groups[i].name);
        nd->parent = 0;
        df_mat4_identity(nd->local_mat);
        memcpy(nd->world_mat, basis, sizeof(basis));

        df_scene_prim_t *pr = &out->prims[dst_i];
        snprintf(pr->name, sizeof(pr->name), "%s", groups[i].name);
        snprintf(pr->material, sizeof(pr->material), "%s", groups[i].material);
        pr->node_index = (int)(1u + dst_i);
        pr->verts = groups[i].verts;
        pr->vert_count = groups[i].vert_count;
        pr->indices = groups[i].indices;
        pr->index_count = groups[i].index_count;
        transform_prim_to_world(pr, nd->world_mat, scale);
        dst_i++;
    }
    free(groups);
    return 1;
}

/* ---------------- glTF 2.0 / GLB Loader (cgltf) ---------------- */

static void cgltf_col_to_row4(const float cm[16], float rm[16])
{
    for (int r = 0; r < 4; ++r) {
        for (int c = 0; c < 4; ++c) {
            rm[r * 4 + c] = cm[c * 4 + r];
        }
    }
}

static int load_gltf_scene(const char *path, float scale, int z_up, df_scene_t *out, df_diag_list_t *diags)
{
    cgltf_options options;
    memset(&options, 0, sizeof(options));
    cgltf_data *data = NULL;
    if (cgltf_parse_file(&options, path, &data) != cgltf_result_success || !data) {
        df_diag_add(diags, 0, DF_SEV_ERROR, "DF_SCENE_GLTF_PARSE", path, 0, "Failed to parse glTF/GLB file.");
        return 0;
    }
    if (cgltf_load_buffers(&options, data, path) != cgltf_result_success) {
        cgltf_free(data);
        df_diag_add(diags, 0, DF_SEV_ERROR, "DF_SCENE_GLTF_BUFFERS", path, 0, "Failed to load glTF/GLB binary buffers.");
        return 0;
    }

    if (data->asset.generator && strcmp(data->asset.generator, "SnapMap+ Asset Workbench") == 0) {
        out->detected_game_units = 1;
    }

    float basis[16];
    df_mat4_identity(basis);
    if (!z_up) {
        memset(basis, 0, sizeof(basis));
        basis[0] = 1.0f;
        basis[6] = -1.0f;
        basis[9] = 1.0f;
        basis[15] = 1.0f;
    }
    memcpy(out->basis_mat, basis, sizeof(basis));

    /* Node index [0] is synthetic scene root; glTF nodes[0..N-1] map to [1..N]. */
    uint32_t gltf_nodes = (uint32_t)data->nodes_count;
    out->node_count = 1u + gltf_nodes;
    out->nodes = (df_scene_node_t *)calloc(out->node_count, sizeof(df_scene_node_t));
    snprintf(out->nodes[0].name, sizeof(out->nodes[0].name), "RootNode");
    out->nodes[0].parent = -1;
    df_mat4_identity(out->nodes[0].local_mat);
    memcpy(out->nodes[0].world_mat, basis, sizeof(basis));

    for (uint32_t i = 0; i < gltf_nodes; ++i) {
        const cgltf_node *gn = &data->nodes[i];
        df_scene_node_t *nd = &out->nodes[1u + i];
        if (gn->name && gn->name[0]) {
            snprintf(nd->name, sizeof(nd->name), "%s", gn->name);
        } else {
            snprintf(nd->name, sizeof(nd->name), "node_%u", i);
        }
        nd->parent = gn->parent ? (1 + (int)(gn->parent - data->nodes)) : 0;
        float cm_local[16], cm_world[16], rm_world[16];
        cgltf_node_transform_local(gn, cm_local);
        cgltf_node_transform_world(gn, cm_world);
        cgltf_col_to_row4(cm_local, nd->local_mat);
        cgltf_col_to_row4(cm_world, rm_world);
        df_mat4_mul(basis, rm_world, nd->world_mat);
    }

    /* Mark skin joints and capture inverseBindMatrices -> rest world matrices. */
    for (size_t s = 0; s < data->skins_count; ++s) {
        const cgltf_skin *sk = &data->skins[s];
        /* Find a node referencing this skin to include its world transform if non-identity. */
        float mesh_world[16];
        memcpy(mesh_world, basis, sizeof(basis));
        for (uint32_t ni = 0; ni < gltf_nodes; ++ni) {
            if (data->nodes[ni].skin == sk) {
                memcpy(mesh_world, out->nodes[1u + ni].world_mat, sizeof(mesh_world));
                break;
            }
        }
        for (size_t j = 0; j < sk->joints_count; ++j) {
            int node_idx = 1 + (int)(sk->joints[j] - data->nodes);
            out->nodes[node_idx].is_joint = 1;
            if (sk->inverse_bind_matrices && j < sk->inverse_bind_matrices->count) {
                float ibm_col[16], ibm_row[16], ibm_inv[16];
                if (cgltf_accessor_read_float(sk->inverse_bind_matrices, j, ibm_col, 16)) {
                    cgltf_col_to_row4(ibm_col, ibm_row);
                    if (df_mat4_invert(ibm_row, ibm_inv)) {
                        df_mat4_mul(mesh_world, ibm_inv, out->nodes[node_idx].bind_world_mat);
                        out->nodes[node_idx].has_bind = 1;
                    }
                }
            }
        }
    }

    /* Count triangle primitives across nodes (or directly across data->meshes if unreferenced by nodes). */
    uint32_t prim_total = 0;
    for (uint32_t ni = 0; ni < gltf_nodes; ++ni) {
        const cgltf_mesh *gm = data->nodes[ni].mesh;
        if (!gm) continue;
        for (size_t p = 0; p < gm->primitives_count; ++p) {
            if (gm->primitives[p].type == cgltf_primitive_type_triangles) prim_total++;
        }
    }

    if (prim_total > 0) {
        out->prims = (df_scene_prim_t *)calloc(prim_total, sizeof(df_scene_prim_t));
    }
    uint32_t prim_out_idx = 0;

    for (uint32_t ni = 0; ni < gltf_nodes; ++ni) {
        const cgltf_node *gn = &data->nodes[ni];
        const cgltf_mesh *gm = gn->mesh;
        if (!gm) continue;
        for (size_t p = 0; p < gm->primitives_count; ++p) {
            const cgltf_primitive *gp = &gm->primitives[p];
            if (gp->type != cgltf_primitive_type_triangles) continue;

            const cgltf_accessor *acc_pos = NULL, *acc_nrm = NULL, *acc_uv0 = NULL, *acc_uv1 = NULL;
            const cgltf_accessor *acc_col = NULL, *acc_jnt = NULL, *acc_wgt = NULL;
            for (size_t a = 0; a < gp->attributes_count; ++a) {
                const cgltf_attribute *at = &gp->attributes[a];
                if (at->type == cgltf_attribute_type_position && at->index == 0) acc_pos = at->data;
                else if (at->type == cgltf_attribute_type_normal && at->index == 0) acc_nrm = at->data;
                else if (at->type == cgltf_attribute_type_texcoord && at->index == 0) acc_uv0 = at->data;
                else if (at->type == cgltf_attribute_type_texcoord && at->index == 1) acc_uv1 = at->data;
                else if (at->type == cgltf_attribute_type_color && at->index == 0) acc_col = at->data;
                else if (at->type == cgltf_attribute_type_joints && at->index == 0) acc_jnt = at->data;
                else if (at->type == cgltf_attribute_type_weights && at->index == 0) acc_wgt = at->data;
            }
            if (!acc_pos || acc_pos->count == 0) continue;

            uint32_t vc = (uint32_t)acc_pos->count;
            uint32_t ic = gp->indices ? (uint32_t)gp->indices->count : vc;
            if (ic < 3u) continue;
            ic = (ic / 3u) * 3u;

            df_scene_prim_t *pr = &out->prims[prim_out_idx++];
            if (gm->name && gm->name[0]) {
                if (gm->primitives_count > 1) snprintf(pr->name, sizeof(pr->name), "%s_%u", gm->name, (unsigned)p);
                else snprintf(pr->name, sizeof(pr->name), "%s", gm->name);
            } else {
                snprintf(pr->name, sizeof(pr->name), "%s_prim%u", out->nodes[1u + ni].name, (unsigned)p);
            }
            if (gp->material && gp->material->name && gp->material->name[0]) {
                snprintf(pr->material, sizeof(pr->material), "%s", gp->material->name);
            }
            pr->node_index = (int)(1u + ni);
            pr->vert_count = vc;
            pr->verts = (df_scene_vertex_t *)calloc(vc, sizeof(df_scene_vertex_t));
            pr->index_count = ic;
            pr->indices = (uint32_t *)malloc((size_t)ic * sizeof(uint32_t));

            for (uint32_t v = 0; v < vc; ++v) {
                df_scene_vertex_t *dv = &pr->verts[v];
                cgltf_accessor_read_float(acc_pos, v, dv->pos, 3);
                dv->color[0] = dv->color[1] = dv->color[2] = dv->color[3] = 255u;
                if (acc_nrm && v < acc_nrm->count) {
                    cgltf_accessor_read_float(acc_nrm, v, dv->norm, 3);
                    dv->has_norm = 1u;
                }
                if (acc_uv0 && v < acc_uv0->count) {
                    cgltf_accessor_read_float(acc_uv0, v, dv->uv0, 2);
                    dv->has_uv0 = 1u;
                }
                if (acc_uv1 && v < acc_uv1->count) {
                    cgltf_accessor_read_float(acc_uv1, v, dv->uv1, 2);
                    dv->has_uv1 = 1u;
                }
                if (acc_col && v < acc_col->count) {
                    float cf[4] = { 1.0f, 1.0f, 1.0f, 1.0f };
                    cgltf_accessor_read_float(acc_col, v, cf, 4);
                    for (int c = 0; c < 4; ++c) {
                        int q = (int)(cf[c] * 255.0f + 0.5f);
                        dv->color[c] = (uint8_t)(q < 0 ? 0 : (q > 255 ? 255 : q));
                    }
                }
                if (gn->skin && acc_jnt && acc_wgt && v < acc_jnt->count && v < acc_wgt->count) {
                    cgltf_uint jr[4] = { 0, 0, 0, 0 };
                    float wr[4] = { 0.0f, 0.0f, 0.0f, 0.0f };
                    cgltf_accessor_read_uint(acc_jnt, v, jr, 4);
                    cgltf_accessor_read_float(acc_wgt, v, wr, 4);
                    for (int k = 0; k < 4; ++k) {
                        uint16_t scene_j = 0u;
                        if (jr[k] < gn->skin->joints_count) {
                            scene_j = (uint16_t)(1u + (uint32_t)(gn->skin->joints[jr[k]] - data->nodes));
                        }
                        dv->joints[k] = scene_j;
                        dv->weights[k] = wr[k];
                    }
                    dv->has_skin = 1u;
                }
            }

            for (uint32_t i = 0; i < ic; ++i) {
                uint32_t idx = gp->indices ? (uint32_t)cgltf_accessor_read_index(gp->indices, i) : i;
                pr->indices[i] = (idx < vc) ? idx : 0u;
            }

            /* Morph targets / blendshapes */
            if (gp->targets_count > 0) {
                pr->blendshape_count = (uint32_t)gp->targets_count;
                pr->blendshapes = (df_scene_blendshape_t *)calloc(pr->blendshape_count, sizeof(df_scene_blendshape_t));
                for (uint32_t ti = 0; ti < pr->blendshape_count; ++ti) {
                    if (gm->target_names && ti < gm->target_names_count && gm->target_names[ti]) {
                        snprintf(pr->blendshapes[ti].name, sizeof(pr->blendshapes[ti].name), "%s", gm->target_names[ti]);
                    } else {
                        snprintf(pr->blendshapes[ti].name, sizeof(pr->blendshapes[ti].name), "morph_%u", ti);
                    }
                    pr->blendshapes[ti].deltas = (df_scene_morph_delta_t *)calloc(vc, sizeof(df_scene_morph_delta_t));
                    const cgltf_morph_target *mt = &gp->targets[ti];
                    for (size_t ma = 0; ma < mt->attributes_count; ++ma) {
                        const cgltf_attribute *mattr = &mt->attributes[ma];
                        if (mattr->type == cgltf_attribute_type_position && mattr->data) {
                            for (uint32_t v = 0; v < vc && v < mattr->data->count; ++v) {
                                cgltf_accessor_read_float(mattr->data, v, pr->blendshapes[ti].deltas[v].dpos, 3);
                            }
                        } else if (mattr->type == cgltf_attribute_type_normal && mattr->data) {
                            for (uint32_t v = 0; v < vc && v < mattr->data->count; ++v) {
                                cgltf_accessor_read_float(mattr->data, v, pr->blendshapes[ti].deltas[v].dnorm, 3);
                            }
                        }
                    }
                }
            }

            transform_prim_to_world(pr, out->nodes[1u + ni].world_mat, scale);
        }
    }
    out->prim_count = prim_out_idx;

    /* Animations */
    if (data->animations_count > 0) {
        out->clip_count = (uint32_t)data->animations_count;
        out->clips = (df_scene_anim_clip_t *)calloc(out->clip_count, sizeof(df_scene_anim_clip_t));
        for (size_t ai = 0; ai < data->animations_count; ++ai) {
            const cgltf_animation *ga = &data->animations[ai];
            df_scene_anim_clip_t *cl = &out->clips[ai];
            if (ga->name && ga->name[0]) snprintf(cl->name, sizeof(cl->name), "%s", ga->name);
            else snprintf(cl->name, sizeof(cl->name), "clip_%u", (unsigned)ai);
            cl->fps_hint = 30.0;

            /* Group channels by target node. */
            df_scene_anim_channel_t *chans = (df_scene_anim_channel_t *)calloc(gltf_nodes ? gltf_nodes : 1u, sizeof(*chans));
            uint32_t chan_count = 0;
            int *node_to_chan = (int *)malloc((size_t)(out->node_count) * sizeof(int));
            for (uint32_t k = 0; k < out->node_count; ++k) node_to_chan[k] = -1;

            double tmin = 1e30, tmax = -1e30;
            for (size_t ci = 0; ci < ga->channels_count; ++ci) {
                const cgltf_animation_channel *gc = &ga->channels[ci];
                if (!gc->target_node || !gc->sampler || !gc->sampler->input || !gc->sampler->output) continue;
                if (gc->target_path != cgltf_animation_path_type_translation &&
                    gc->target_path != cgltf_animation_path_type_rotation &&
                    gc->target_path != cgltf_animation_path_type_scale) continue;

                int nidx = 1 + (int)(gc->target_node - data->nodes);
                int ch_idx = node_to_chan[nidx];
                if (ch_idx < 0) {
                    ch_idx = (int)chan_count++;
                    node_to_chan[nidx] = ch_idx;
                    chans[ch_idx].node_index = nidx;
                    snprintf(chans[ch_idx].node_name, sizeof(chans[ch_idx].node_name), "%s", out->nodes[nidx].name);
                }
                df_scene_anim_channel_t *dst_c = &chans[ch_idx];
                uint32_t kc = (uint32_t)gc->sampler->input->count;
                if (kc == 0) continue;
                int cubic = (gc->sampler->interpolation == cgltf_interpolation_type_cubic_spline);

                if (gc->target_path == cgltf_animation_path_type_translation) {
                    free(dst_c->pos_keys);
                    dst_c->pos_keys = (df_scene_key_vec3_t *)calloc(kc, sizeof(df_scene_key_vec3_t));
                    dst_c->pos_count = kc;
                    for (uint32_t k = 0; k < kc; ++k) {
                        float tf = 0.0f;
                        cgltf_accessor_read_float(gc->sampler->input, k, &tf, 1);
                        cgltf_accessor_read_float(gc->sampler->output, cubic ? (k * 3u + 1u) : k, dst_c->pos_keys[k].v, 3);
                        dst_c->pos_keys[k].time = (double)tf;
                        if ((double)tf < tmin) tmin = (double)tf;
                        if ((double)tf > tmax) tmax = (double)tf;
                    }
                } else if (gc->target_path == cgltf_animation_path_type_rotation) {
                    free(dst_c->rot_keys);
                    dst_c->rot_keys = (df_scene_key_quat_t *)calloc(kc, sizeof(df_scene_key_quat_t));
                    dst_c->rot_count = kc;
                    for (uint32_t k = 0; k < kc; ++k) {
                        float tf = 0.0f;
                        cgltf_accessor_read_float(gc->sampler->input, k, &tf, 1);
                        cgltf_accessor_read_float(gc->sampler->output, cubic ? (k * 3u + 1u) : k, dst_c->rot_keys[k].q, 4);
                        df_quat_normalize(dst_c->rot_keys[k].q);
                        dst_c->rot_keys[k].time = (double)tf;
                        if ((double)tf < tmin) tmin = (double)tf;
                        if ((double)tf > tmax) tmax = (double)tf;
                    }
                } else if (gc->target_path == cgltf_animation_path_type_scale) {
                    free(dst_c->scale_keys);
                    dst_c->scale_keys = (df_scene_key_vec3_t *)calloc(kc, sizeof(df_scene_key_vec3_t));
                    dst_c->scale_count = kc;
                    for (uint32_t k = 0; k < kc; ++k) {
                        float tf = 0.0f;
                        cgltf_accessor_read_float(gc->sampler->input, k, &tf, 1);
                        cgltf_accessor_read_float(gc->sampler->output, cubic ? (k * 3u + 1u) : k, dst_c->scale_keys[k].v, 3);
                        dst_c->scale_keys[k].time = (double)tf;
                        if ((double)tf < tmin) tmin = (double)tf;
                        if ((double)tf > tmax) tmax = (double)tf;
                    }
                }
            }
            free(node_to_chan);
            cl->channels = chans;
            cl->channel_count = chan_count;
            cl->time_begin = (tmin <= tmax) ? tmin : 0.0;
            cl->time_end = (tmin <= tmax) ? tmax : 0.0;
        }
    }

    cgltf_free(data);
    if (out->prim_count == 0 && out->clip_count == 0) {
        df_scene_free(out);
        df_diag_add(diags, 0, DF_SEV_ERROR, "DF_SCENE_EMPTY", path, 0, "glTF/GLB file contains neither triangles nor animation clips.");
        return 0;
    }
    return 1;
}

/* ---------------- FBX Loader (ufbx) ---------------- */

static void ufbx_mat_to_row4(const ufbx_matrix *um, float rm[16])
{
    rm[0]  = (float)um->m00; rm[1]  = (float)um->m01; rm[2]  = (float)um->m02; rm[3]  = (float)um->m03;
    rm[4]  = (float)um->m10; rm[5]  = (float)um->m11; rm[6]  = (float)um->m12; rm[7]  = (float)um->m13;
    rm[8]  = (float)um->m20; rm[9]  = (float)um->m21; rm[10] = (float)um->m22; rm[11] = (float)um->m23;
    rm[12] = 0.0f;           rm[13] = 0.0f;           rm[14] = 0.0f;           rm[15] = 1.0f;
}

static int load_fbx_scene(const char *path, float scale, int z_up, df_scene_t *out, df_diag_list_t *diags)
{
    ufbx_load_opts opts;
    memset(&opts, 0, sizeof(opts));
    opts.generate_missing_normals = true;
    opts.clean_skin_weights = true;
    opts.ignore_missing_external_files = true;
    opts.target_unit_meters = 1.0f;
    opts.space_conversion = UFBX_SPACE_CONVERSION_TRANSFORM_ROOT;

    ufbx_error err;
    memset(&err, 0, sizeof(err));
    ufbx_scene *fscene = ufbx_load_file(path, &opts, &err);
    if (!fscene) {
        char msg[512];
        snprintf(msg, sizeof(msg), "Failed to load FBX file: %s", err.description.data ? err.description.data : "ufbx error");
        df_diag_add(diags, 0, DF_SEV_ERROR, "DF_SCENE_FBX_LOAD", path, 0, msg);
        return 0;
    }

    int file_is_z_up = z_up || (fscene->settings.axes.up == UFBX_COORDINATE_AXIS_POSITIVE_Z);
    float basis[16];
    df_mat4_identity(basis);
    if (!file_is_z_up) {
        memset(basis, 0, sizeof(basis));
        basis[0] = 1.0f;
        basis[6] = -1.0f;
        basis[9] = 1.0f;
        basis[15] = 1.0f;
    }
    memcpy(out->basis_mat, basis, sizeof(basis));

    uint32_t fnodes = (uint32_t)fscene->nodes.count;
    out->node_count = fnodes;
    out->nodes = (df_scene_node_t *)calloc(fnodes ? fnodes : 1u, sizeof(df_scene_node_t));

    for (uint32_t i = 0; i < fnodes; ++i) {
        const ufbx_node *fn = fscene->nodes.data[i];
        df_scene_node_t *nd = &out->nodes[i];
        if (fn->is_root) {
            snprintf(nd->name, sizeof(nd->name), "RootNode");
            nd->parent = -1;
            ufbx_mat_to_row4(&fn->node_to_parent, nd->local_mat);
            df_mat4_mul(basis, nd->local_mat, nd->world_mat);
        } else {
            if (fn->name.data && fn->name.length > 0) {
                snprintf(nd->name, sizeof(nd->name), "%s", fn->name.data);
            } else {
                snprintf(nd->name, sizeof(nd->name), "fbx_node_%u", i);
            }
            nd->parent = fn->parent ? (int)fn->parent->typed_id : 0;
            ufbx_mat_to_row4(&fn->node_to_parent, nd->local_mat);
            float fworld[16];
            ufbx_mat_to_row4(&fn->node_to_world, fworld);
            df_mat4_mul(basis, fworld, nd->world_mat);
            if (fn->bone != NULL) nd->is_joint = 1;
        }
    }

    /* Count material parts across all mesh nodes. */
    uint32_t total_parts = 0;
    for (uint32_t ni = 0; ni < fnodes; ++ni) {
        const ufbx_node *fn = fscene->nodes.data[ni];
        if (!fn->mesh) continue;
        for (size_t pi = 0; pi < fn->mesh->material_parts.count; ++pi) {
            if (fn->mesh->material_parts.data[pi].num_triangles > 0) total_parts++;
        }
    }

    if (total_parts > 0) {
        out->prims = (df_scene_prim_t *)calloc(total_parts, sizeof(df_scene_prim_t));
    }
    uint32_t prim_idx = 0;

    for (uint32_t ni = 0; ni < fnodes; ++ni) {
        const ufbx_node *fn = fscene->nodes.data[ni];
        const ufbx_mesh *fm = fn->mesh;
        if (!fm) continue;

        const ufbx_skin_deformer *skin = (fm->skin_deformers.count > 0) ? fm->skin_deformers.data[0] : NULL;
        float geom_world[16];
        {
            float fgw[16];
            ufbx_mat_to_row4(&fn->geometry_to_world, fgw);
            df_mat4_mul(basis, fgw, geom_world);
        }

        if (skin) {
            for (size_t ci = 0; ci < skin->clusters.count; ++ci) {
                const ufbx_skin_cluster *cl = skin->clusters.data[ci];
                if (!cl->bone_node) continue;
                uint32_t bidx = cl->bone_node->typed_id;
                out->nodes[bidx].is_joint = 1;
                float g2b[16], b2g[16];
                ufbx_mat_to_row4(&cl->geometry_to_bone, g2b);
                if (df_mat4_invert(g2b, b2g)) {
                    df_mat4_mul(geom_world, b2g, out->nodes[bidx].bind_world_mat);
                    out->nodes[bidx].has_bind = 1;
                }
            }
        }

        size_t max_tri_idx = fm->max_face_triangles * 3u;
        uint32_t *tri_scratch = (uint32_t *)malloc((max_tri_idx > 3u ? max_tri_idx : 3u) * sizeof(uint32_t));

        for (size_t pi = 0; pi < fm->material_parts.count; ++pi) {
            const ufbx_mesh_part *part = &fm->material_parts.data[pi];
            if (part->num_triangles == 0) continue;

            df_scene_prim_t *pr = &out->prims[prim_idx++];
            if (fm->material_parts.count > 1) {
                snprintf(pr->name, sizeof(pr->name), "%s_%u", out->nodes[ni].name, (unsigned)pi);
            } else {
                snprintf(pr->name, sizeof(pr->name), "%s", out->nodes[ni].name);
            }
            if (pi < fn->materials.count && fn->materials.data[pi] && fn->materials.data[pi]->name.data) {
                snprintf(pr->material, sizeof(pr->material), "%s", fn->materials.data[pi]->name.data);
            } else if (pi < fm->materials.count && fm->materials.data[pi] && fm->materials.data[pi]->name.data) {
                snprintf(pr->material, sizeof(pr->material), "%s", fm->materials.data[pi]->name.data);
            }
            pr->node_index = (int)ni;

            uint32_t corner_count = (uint32_t)(part->num_triangles * 3u);
            pr->verts = (df_scene_vertex_t *)calloc(corner_count, sizeof(df_scene_vertex_t));
            pr->indices = (uint32_t *)malloc((size_t)corner_count * sizeof(uint32_t));
            uint32_t *orig_vtx = (uint32_t *)malloc((size_t)corner_count * sizeof(uint32_t));

            uint32_t cur_v = 0;
            for (size_t fi = 0; fi < part->num_faces; ++fi) {
                ufbx_face face = fm->faces.data[part->face_indices.data[fi]];
                if (face.num_indices < 3u) continue;
                uint32_t ntris = ufbx_triangulate_face(tri_scratch, max_tri_idx, fm, face);
                for (uint32_t t = 0; t < ntris * 3u && cur_v < corner_count; ++t) {
                    uint32_t ix = tri_scratch[t];
                    uint32_t vx = fm->vertex_indices.data[ix];
                    orig_vtx[cur_v] = vx;
                    df_scene_vertex_t *dv = &pr->verts[cur_v];
                    ufbx_vec3 pos = ufbx_get_vertex_vec3(&fm->vertex_position, ix);
                    dv->pos[0] = (float)pos.x; dv->pos[1] = (float)pos.y; dv->pos[2] = (float)pos.z;
                    dv->color[0] = dv->color[1] = dv->color[2] = dv->color[3] = 255u;

                    if (fm->vertex_normal.exists) {
                        ufbx_vec3 nrm = ufbx_get_vertex_vec3(&fm->vertex_normal, ix);
                        dv->norm[0] = (float)nrm.x; dv->norm[1] = (float)nrm.y; dv->norm[2] = (float)nrm.z;
                        dv->has_norm = 1u;
                    }
                    if (fm->vertex_uv.exists) {
                        ufbx_vec2 uv = ufbx_get_vertex_vec2(&fm->vertex_uv, ix);
                        dv->uv0[0] = (float)uv.x;
                        dv->uv0[1] = 1.0f - (float)uv.y;
                        dv->has_uv0 = 1u;
                    }
                    if (fm->uv_sets.count > 1 && fm->uv_sets.data[1].vertex_uv.exists) {
                        ufbx_vec2 uv1 = ufbx_get_vertex_vec2(&fm->uv_sets.data[1].vertex_uv, ix);
                        dv->uv1[0] = (float)uv1.x;
                        dv->uv1[1] = 1.0f - (float)uv1.y;
                        dv->has_uv1 = 1u;
                    }
                    if (fm->vertex_color.exists) {
                        ufbx_vec4 col = ufbx_get_vertex_vec4(&fm->vertex_color, ix);
                        for (int c = 0; c < 4; ++c) {
                            int q = (int)((float)col.v[c] * 255.0f + 0.5f);
                            dv->color[c] = (uint8_t)(q < 0 ? 0 : (q > 255 ? 255 : q));
                        }
                    }
                    if (skin && vx < skin->vertices.count) {
                        ufbx_skin_vertex sv = skin->vertices.data[vx];
                        /* Collect up to 4 strongest cluster weights (ufbx sorts weights descending when clean_skin_weights=true). */
                        uint32_t nw = sv.num_weights < 4u ? sv.num_weights : 4u;
                        for (uint32_t wk = 0; wk < nw; ++wk) {
                            ufbx_skin_weight sw = skin->weights.data[sv.weight_begin + wk];
                            if (sw.cluster_index < skin->clusters.count && skin->clusters.data[sw.cluster_index]->bone_node) {
                                dv->joints[wk] = (uint16_t)skin->clusters.data[sw.cluster_index]->bone_node->typed_id;
                                dv->weights[wk] = (float)sw.weight;
                            }
                        }
                        if (nw > 0) dv->has_skin = 1u;
                    }
                    pr->indices[cur_v] = cur_v;
                    cur_v++;
                }
            }
            pr->vert_count = cur_v;
            pr->index_count = cur_v;

            /* FBX blend deformers -> blendshapes */
            if (fm->blend_deformers.count > 0 && fm->blend_deformers.data[0]->channels.count > 0) {
                const ufbx_blend_deformer *bd = fm->blend_deformers.data[0];
                pr->blendshape_count = (uint32_t)bd->channels.count;
                pr->blendshapes = (df_scene_blendshape_t *)calloc(pr->blendshape_count, sizeof(df_scene_blendshape_t));
                for (uint32_t bi = 0; bi < pr->blendshape_count; ++bi) {
                    const ufbx_blend_channel *bc = bd->channels.data[bi];
                    snprintf(pr->blendshapes[bi].name, sizeof(pr->blendshapes[bi].name), "%s",
                             (bc->name.data && bc->name.length) ? bc->name.data : "blend");
                    pr->blendshapes[bi].deltas = (df_scene_morph_delta_t *)calloc(pr->vert_count, sizeof(df_scene_morph_delta_t));
                    const ufbx_blend_shape *bs = bc->target_shape;
                    if (bs) {
                        for (size_t oi = 0; oi < bs->num_offsets; ++oi) {
                            uint32_t target_vx = bs->offset_vertices.data[oi];
                            ufbx_vec3 po = bs->position_offsets.data[oi];
                            for (uint32_t cv = 0; cv < pr->vert_count; ++cv) {
                                if (orig_vtx[cv] == target_vx) {
                                    pr->blendshapes[bi].deltas[cv].dpos[0] = (float)po.x;
                                    pr->blendshapes[bi].deltas[cv].dpos[1] = (float)po.y;
                                    pr->blendshapes[bi].deltas[cv].dpos[2] = (float)po.z;
                                }
                            }
                        }
                    }
                }
            }
            free(orig_vtx);
            transform_prim_to_world(pr, geom_world, scale);
        }
        free(tri_scratch);
    }
    out->prim_count = prim_idx;

    /* Baked FBX Animation Stacks */
    if (fscene->anim_stacks.count > 0) {
        out->clip_count = (uint32_t)fscene->anim_stacks.count;
        out->clips = (df_scene_anim_clip_t *)calloc(out->clip_count, sizeof(df_scene_anim_clip_t));
        uint32_t valid_clips = 0;
        for (size_t si = 0; si < fscene->anim_stacks.count; ++si) {
            const ufbx_anim_stack *st = fscene->anim_stacks.data[si];
            ufbx_error berr;
            memset(&berr, 0, sizeof(berr));
            ufbx_baked_anim *baked = ufbx_bake_anim(fscene, st->anim, NULL, &berr);
            if (!baked) continue;
            if (baked->nodes.count > 0 && baked->playback_time_end > baked->playback_time_begin) {
                df_scene_anim_clip_t *cl = &out->clips[valid_clips++];
                snprintf(cl->name, sizeof(cl->name), "%s",
                         (st->name.data && st->name.length) ? st->name.data : "fbx_clip");
                cl->time_begin = baked->playback_time_begin;
                cl->time_end = baked->playback_time_end;
                cl->fps_hint = fscene->settings.frames_per_second > 0.0 ? fscene->settings.frames_per_second : 30.0;
                cl->channel_count = (uint32_t)baked->nodes.count;
                cl->channels = (df_scene_anim_channel_t *)calloc(cl->channel_count, sizeof(df_scene_anim_channel_t));
                for (size_t bni = 0; bni < baked->nodes.count; ++bni) {
                    const ufbx_baked_node *bn = &baked->nodes.data[bni];
                    df_scene_anim_channel_t *dc = &cl->channels[bni];
                    dc->node_index = (int)bn->typed_id;
                    if (bn->typed_id < out->node_count) {
                        snprintf(dc->node_name, sizeof(dc->node_name), "%s", out->nodes[bn->typed_id].name);
                    }
                    dc->pos_count = (uint32_t)bn->translation_keys.count;
                    if (dc->pos_count) {
                        dc->pos_keys = (df_scene_key_vec3_t *)calloc(dc->pos_count, sizeof(df_scene_key_vec3_t));
                        for (uint32_t k = 0; k < dc->pos_count; ++k) {
                            dc->pos_keys[k].time = bn->translation_keys.data[k].time;
                            dc->pos_keys[k].v[0] = (float)bn->translation_keys.data[k].value.x;
                            dc->pos_keys[k].v[1] = (float)bn->translation_keys.data[k].value.y;
                            dc->pos_keys[k].v[2] = (float)bn->translation_keys.data[k].value.z;
                        }
                    }
                    dc->rot_count = (uint32_t)bn->rotation_keys.count;
                    if (dc->rot_count) {
                        dc->rot_keys = (df_scene_key_quat_t *)calloc(dc->rot_count, sizeof(df_scene_key_quat_t));
                        for (uint32_t k = 0; k < dc->rot_count; ++k) {
                            dc->rot_keys[k].time = bn->rotation_keys.data[k].time;
                            dc->rot_keys[k].q[0] = (float)bn->rotation_keys.data[k].value.x;
                            dc->rot_keys[k].q[1] = (float)bn->rotation_keys.data[k].value.y;
                            dc->rot_keys[k].q[2] = (float)bn->rotation_keys.data[k].value.z;
                            dc->rot_keys[k].q[3] = (float)bn->rotation_keys.data[k].value.w;
                            df_quat_normalize(dc->rot_keys[k].q);
                        }
                    }
                    dc->scale_count = (uint32_t)bn->scale_keys.count;
                    if (dc->scale_count) {
                        dc->scale_keys = (df_scene_key_vec3_t *)calloc(dc->scale_count, sizeof(df_scene_key_vec3_t));
                        for (uint32_t k = 0; k < dc->scale_count; ++k) {
                            dc->scale_keys[k].time = bn->scale_keys.data[k].time;
                            dc->scale_keys[k].v[0] = (float)bn->scale_keys.data[k].value.x;
                            dc->scale_keys[k].v[1] = (float)bn->scale_keys.data[k].value.y;
                            dc->scale_keys[k].v[2] = (float)bn->scale_keys.data[k].value.z;
                        }
                    }
                }
            }
            ufbx_free_baked_anim(baked);
        }
        out->clip_count = valid_clips;
    }

    ufbx_free_scene(fscene);
    if (out->prim_count == 0 && out->clip_count == 0) {
        df_scene_free(out);
        df_diag_add(diags, 0, DF_SEV_ERROR, "DF_SCENE_EMPTY", path, 0, "FBX file contains neither triangles nor animation clips.");
        return 0;
    }
    return 1;
}

/* ---------------- Public Scene Entry Points ---------------- */

static int has_ext_ci(const char *path, const char *ext)
{
    size_t n = strlen(path), k = strlen(ext);
    return n >= k && _stricmp(path + n - k, ext) == 0;
}

int df_scene_load(const char *path, const df_scene_load_opts_t *opts, df_scene_t *out_scene, df_diag_list_t *diags)
{
    if (!out_scene) return 0;
    memset(out_scene, 0, sizeof(*out_scene));
    if (!path || !path[0]) {
        df_diag_add(diags, 0, DF_SEV_ERROR, "DF_SCENE_INVALID_PATH", "", 0, "Scene input_path is empty.");
        return 0;
    }
    float scale = (opts && opts->scale > 0.0f) ? opts->scale : 1.0f;
    int z_up = (opts && opts->z_up) ? 1 : 0;

    if (has_ext_ci(path, ".obj")) {
        return load_obj_scene(path, scale, z_up, out_scene, diags);
    }
    if (has_ext_ci(path, ".gltf") || has_ext_ci(path, ".glb")) {
        return load_gltf_scene(path, scale, z_up, out_scene, diags);
    }
    if (has_ext_ci(path, ".fbx")) {
        return load_fbx_scene(path, scale, z_up, out_scene, diags);
    }

    df_diag_add(diags, 0, DF_SEV_ERROR, "DF_SCENE_UNSUPPORTED_EXT", path, 0,
                "Unsupported scene extension (expected .obj, .gltf, .glb, or .fbx).");
    return 0;
}

void df_scene_free(df_scene_t *scene)
{
    if (!scene) return;
    for (uint32_t i = 0; i < scene->prim_count; ++i) {
        free(scene->prims[i].verts);
        free(scene->prims[i].indices);
        for (uint32_t b = 0; b < scene->prims[i].blendshape_count; ++b) {
            free(scene->prims[i].blendshapes[b].deltas);
        }
        free(scene->prims[i].blendshapes);
    }
    free(scene->prims);
    free(scene->nodes);
    for (uint32_t c = 0; c < scene->clip_count; ++c) {
        for (uint32_t ch = 0; ch < scene->clips[c].channel_count; ++ch) {
            free(scene->clips[c].channels[ch].pos_keys);
            free(scene->clips[c].channels[ch].rot_keys);
            free(scene->clips[c].channels[ch].scale_keys);
        }
        free(scene->clips[c].channels);
    }
    free(scene->clips);
    memset(scene, 0, sizeof(*scene));
}
