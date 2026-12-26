/* world_mesh_io.c -- Wavefront OBJ, Autodesk FBX (ufbx), and Khronos glTF 2.0 / GLB
 * static world scene loaders, 512x256 SnapMap portal snapping & wall aperture cutter,
 * and DOOM 2016 BMODEL + SnapMap module .decl emitters.
 */
#include "world_internal.h"
#include "mp_json.h"
#include "ufbx/ufbx.h"

#include <ctype.h>
#include <math.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

static int has_ext_ci(const char *path, const char *ext)
{
    size_t pl = path ? strlen(path) : 0u;
    size_t el = ext ? strlen(ext) : 0u;
    if (pl < el || el == 0u) return 0;
    return _stricmp(path + (pl - el), ext) == 0;
}

static void compute_tri_flat_normal(world_tri_t *t)
{
    float ux = t->v[1][0] - t->v[0][0], uy = t->v[1][1] - t->v[0][1], uz = t->v[1][2] - t->v[0][2];
    float vx = t->v[2][0] - t->v[0][0], vy = t->v[2][1] - t->v[0][1], vz = t->v[2][2] - t->v[0][2];
    float nx = uy * vz - uz * vy;
    float ny = uz * vx - ux * vz;
    float nz = ux * vy - uy * vx;
    float len = sqrtf(nx * nx + ny * ny + nz * nz);
    if (len > 1e-8f) { nx /= len; ny /= len; nz /= len; }
    else { nx = 0.0f; ny = 0.0f; nz = 1.0f; }
    for (int c = 0; c < 3; c++) {
        t->n[c][0] = nx; t->n[c][1] = ny; t->n[c][2] = nz;
    }
}

/* --------------------------------------------------------------------------
 * 1. Wavefront .OBJ Loader
 * -------------------------------------------------------------------------- */

static int parse_obj_index(const char *tok, size_t count, size_t *out)
{
    long v = strtol(tok, NULL, 10);
    if (v > 0 && (size_t)v <= count) { *out = (size_t)(v - 1); return 1; }
    if (v < 0 && (size_t)(-v) <= count) { *out = count - (size_t)(-v); return 1; }
    return 0;
}

static int parse_obj_scene(const char *path, world_scene_t *scene, df_diag_list_t *diags)
{
    uint8_t *raw = NULL;
    size_t raw_len = 0;
    if (!w_read_file(path, &raw, &raw_len) || raw_len == 0u) {
        free(raw);
        df_diag_add(diags, 3, DF_SEV_ERROR, "WORLD_OBJ_READ_FAILED", path, 0, "Could not read .obj file.");
        return 0;
    }

    float (*pos)[3] = NULL; size_t pos_n = 0, pos_cap = 0;
    float (*uvs)[2] = NULL; size_t uv_n = 0, uv_cap = 0;
    float (*nrm)[3] = NULL; size_t nrm_n = 0, nrm_cap = 0;
    char cur_mat[128] = "_default";

    char *cur = (char *)raw;
    while (*cur) {
        char *eol = strchr(cur, '\n');
        if (eol) *eol = '\0';
        while (*cur && (unsigned char)*cur <= 0x20u) cur++;
        if (*cur && *cur != '#') {
            if (cur[0] == 'v' && (unsigned char)cur[1] <= 0x20u) {
                float x = 0, y = 0, z = 0;
                if (sscanf_s(cur + 2, "%f %f %f", &x, &y, &z) == 3) {
                    if (pos_n == pos_cap) {
                        pos_cap = pos_cap ? pos_cap * 2u : 256u;
                        pos = (float (*)[3])realloc(pos, pos_cap * sizeof(*pos));
                    }
                    pos[pos_n][0] = x; pos[pos_n][1] = y; pos[pos_n][2] = z; pos_n++;
                }
            } else if (cur[0] == 'v' && cur[1] == 't' && (unsigned char)cur[2] <= 0x20u) {
                float u = 0, v = 0;
                if (sscanf_s(cur + 3, "%f %f", &u, &v) >= 2) {
                    if (uv_n == uv_cap) {
                        uv_cap = uv_cap ? uv_cap * 2u : 256u;
                        uvs = (float (*)[2])realloc(uvs, uv_cap * sizeof(*uvs));
                    }
                    uvs[uv_n][0] = u; uvs[uv_n][1] = 1.0f - v; uv_n++;
                }
            } else if (cur[0] == 'v' && cur[1] == 'n' && (unsigned char)cur[2] <= 0x20u) {
                float x = 0, y = 0, z = 0;
                if (sscanf_s(cur + 3, "%f %f %f", &x, &y, &z) == 3) {
                    if (nrm_n == nrm_cap) {
                        nrm_cap = nrm_cap ? nrm_cap * 2u : 256u;
                        nrm = (float (*)[3])realloc(nrm, nrm_cap * sizeof(*nrm));
                    }
                    nrm[nrm_n][0] = x; nrm[nrm_n][1] = y; nrm[nrm_n][2] = z; nrm_n++;
                }
            } else if (strncmp(cur, "usemtl", 6) == 0 && (unsigned char)cur[6] <= 0x20u) {
                char *m = cur + 6;
                while (*m && (unsigned char)*m <= 0x20u) m++;
                char *endm = m + strlen(m);
                while (endm > m && (unsigned char)endm[-1] <= 0x20u) *--endm = '\0';
                if (*m) strncpy_s(cur_mat, sizeof(cur_mat), m, _TRUNCATE);
            } else if (cur[0] == 'f' && (unsigned char)cur[1] <= 0x20u) {
                size_t fv[64], ft[64], fn[64];
                int has_t[64], has_n[64];
                size_t fc = 0;
                char *p = cur + 2;
                while (*p && fc < 64u) {
                    while (*p && (unsigned char)*p <= 0x20u) p++;
                    if (!*p) break;
                    char *tok = p;
                    while (*p && (unsigned char)*p > 0x20u) p++;
                    if (*p) *p++ = '\0';

                    has_t[fc] = 0; has_n[fc] = 0;
                    char *s1 = strchr(tok, '/');
                    if (s1) {
                        *s1++ = '\0';
                        char *s2 = strchr(s1, '/');
                        if (s2) {
                            *s2++ = '\0';
                            if (*s2 && parse_obj_index(s2, nrm_n, &fn[fc])) has_n[fc] = 1;
                        }
                        if (*s1 && parse_obj_index(s1, uv_n, &ft[fc])) has_t[fc] = 1;
                    }
                    if (!parse_obj_index(tok, pos_n, &fv[fc])) break;
                    fc++;
                }
                int emit_render = 1, fl = 0, po = 0;
                uint32_t contents = DF_BCM_CONTENTS_SOLID;
                world_classify_material(cur_mat, &emit_render, &contents, &fl, &po);
                if (fc >= 3u && (emit_render || contents != 0u)) {
                    for (size_t k = 1u; k + 1u < fc; k++) {
                        size_t ids[3] = { 0u, k, k + 1u };
                        world_tri_t tri;
                        memset(&tri, 0, sizeof(tri));
                        int any_missing_n = 0;
                        for (int c = 0; c < 3; c++) {
                            memcpy(tri.v[c], pos[fv[ids[c]]], sizeof(float) * 3u);
                            if (has_t[ids[c]]) memcpy(tri.uv[c], uvs[ft[ids[c]]], sizeof(float) * 2u);
                            if (has_n[ids[c]]) memcpy(tri.n[c], nrm[fn[ids[c]]], sizeof(float) * 3u);
                            else any_missing_n = 1;
                        }
                        if (any_missing_n) compute_tri_flat_normal(&tri);
                        tri.contents = contents;
                        tri.emit_render = emit_render;
                        strncpy_s(tri.material, sizeof(tri.material), cur_mat, _TRUNCATE);
                        world_scene_add_tri(scene, &tri);
                    }
                }
            }
        }
        if (!eol) break;
        cur = eol + 1;
    }

    free(pos); free(uvs); free(nrm); free(raw);
    if (scene->tri_count == 0u) {
        df_diag_add(diags, 3, DF_SEV_ERROR, "WORLD_OBJ_EMPTY", path, 0, "No valid triangles in .obj file.");
        return 0;
    }
    world_scene_compute_bounds(scene);
    return 1;
}

/* --------------------------------------------------------------------------
 * 2. Autodesk .FBX Loader (via vendored ufbx.c in doomforge_lib.lib)
 * -------------------------------------------------------------------------- */

static int parse_fbx_scene(const char *path, world_scene_t *scene, df_diag_list_t *diags)
{
    ufbx_load_opts opts;
    memset(&opts, 0, sizeof(opts));
    opts.target_axes = ufbx_axes_right_handed_z_up;
    ufbx_error err;
    ufbx_scene *fbx = ufbx_load_file(path, &opts, &err);
    if (!fbx) {
        df_diag_add(diags, 3, DF_SEV_ERROR, "WORLD_FBX_LOAD_FAILED", path, 0,
                    err.description.data ? err.description.data : "ufbx failed to load .fbx file.");
        return 0;
    }

    uint32_t tri_indices[256 * 3];
    for (size_t ni = 0; ni < fbx->nodes.count; ni++) {
        const ufbx_node *node = fbx->nodes.data[ni];
        if (!node || !node->mesh) continue;
        const ufbx_mesh *mesh = node->mesh;
        ufbx_matrix g2w = node->geometry_to_world;

        for (size_t fi = 0; fi < mesh->faces.count; fi++) {
            ufbx_face face = mesh->faces.data[fi];
            if (face.num_indices < 3u || face.num_indices > 256u) continue;
            const char *mname = "_default";
            if (mesh->face_material.count == mesh->faces.count) {
                uint32_t mid = mesh->face_material.data[fi];
                if (mid < mesh->materials.count && mesh->materials.data[mid] &&
                    mesh->materials.data[mid]->name.length > 0) {
                    mname = mesh->materials.data[mid]->name.data;
                }
            } else if (mesh->materials.count > 0u && mesh->materials.data[0] &&
                       mesh->materials.data[0]->name.length > 0u) {
                mname = mesh->materials.data[0]->name.data;
            }
            int emit_render = 1, fl = 0, po = 0;
            uint32_t contents = DF_BCM_CONTENTS_SOLID;
            world_classify_material(mname, &emit_render, &contents, &fl, &po);
            if (!emit_render && contents == 0u) continue;

            uint32_t ntris = ufbx_triangulate_face(tri_indices, 256u * 3u, mesh, face);
            for (uint32_t t = 0; t < ntris; t++) {
                world_tri_t tri;
                memset(&tri, 0, sizeof(tri));
                int has_n = mesh->vertex_normal.exists ? 1 : 0;
                for (int c = 0; c < 3; c++) {
                    uint32_t idx = tri_indices[t * 3u + (uint32_t)c];
                    ufbx_vec3 p = ufbx_transform_position(&g2w, ufbx_get_vertex_vec3(&mesh->vertex_position, idx));
                    tri.v[c][0] = (float)p.x; tri.v[c][1] = (float)p.y; tri.v[c][2] = (float)p.z;
                    if (mesh->vertex_uv.exists) {
                        ufbx_vec2 uv = ufbx_get_vertex_vec2(&mesh->vertex_uv, idx);
                        tri.uv[c][0] = (float)uv.x; tri.uv[c][1] = 1.0f - (float)uv.y;
                    }
                    if (has_n) {
                        ufbx_vec3 vn = ufbx_transform_direction(&g2w, ufbx_get_vertex_vec3(&mesh->vertex_normal, idx));
                        float nl = sqrtf((float)(vn.x * vn.x + vn.y * vn.y + vn.z * vn.z));
                        if (nl > 1e-6f) {
                            tri.n[c][0] = (float)vn.x / nl;
                            tri.n[c][1] = (float)vn.y / nl;
                            tri.n[c][2] = (float)vn.z / nl;
                        } else has_n = 0;
                    }
                }
                if (!has_n) compute_tri_flat_normal(&tri);
                tri.contents = contents;
                tri.emit_render = emit_render;
                strncpy_s(tri.material, sizeof(tri.material), mname, _TRUNCATE);
                world_scene_add_tri(scene, &tri);
            }
        }
    }

    ufbx_free_scene(fbx);
    if (scene->tri_count == 0u) {
        df_diag_add(diags, 3, DF_SEV_ERROR, "WORLD_FBX_EMPTY", path, 0, "No valid mesh triangles in .fbx file.");
        return 0;
    }
    world_scene_compute_bounds(scene);
    return 1;
}

/* --------------------------------------------------------------------------
 * 3. Khronos glTF 2.0 (.glb / .gltf) Static World Loader (Zero Symbol Collisions)
 * -------------------------------------------------------------------------- */

static int b64_val(unsigned char c)
{
    if (c >= 'A' && c <= 'Z') return c - 'A';
    if (c >= 'a' && c <= 'z') return 26 + (c - 'a');
    if (c >= '0' && c <= '9') return 52 + (c - '0');
    if (c == '+') return 62;
    if (c == '/') return 63;
    return -1;
}

static uint8_t *decode_data_uri_b64(const char *uri, size_t *out_len)
{
    *out_len = 0;
    const char *comma = strchr(uri, ',');
    if (!comma) return NULL;
    const char *s = comma + 1;
    size_t slen = strlen(s);
    uint8_t *out = (uint8_t *)malloc((slen * 3u) / 4u + 4u);
    if (!out) return NULL;
    size_t o = 0;
    int acc = 0, bits = 0;
    for (size_t i = 0; i < slen; i++) {
        if (s[i] == '=') break;
        int v = b64_val((unsigned char)s[i]);
        if (v < 0) continue;
        acc = (acc << 6) | v;
        bits += 6;
        if (bits >= 8) {
            bits -= 8;
            out[o++] = (uint8_t)((acc >> bits) & 0xFF);
        }
    }
    *out_len = o;
    return out;
}

typedef struct gltf_buf_s {
    uint8_t *data;
    size_t len;
    int owned;
} gltf_buf_t;

static int read_gltf_accessor_f32(const mpj *dom, const gltf_buf_t *bufs, int nbufs,
                                  int acc_idx, int comps, size_t elem, float out[4])
{
    const mpj *accs = mpj_get(dom, "accessors");
    const mpj *bvs = mpj_get(dom, "bufferViews");
    if (!accs || accs->type != MPJ_ARR || acc_idx < 0 || acc_idx >= accs->n || !bvs || bvs->type != MPJ_ARR) return 0;
    const mpj *acc = accs->items[acc_idx];
    int bv_idx = (int)mpj_int(mpj_get(acc, "bufferView"));
    size_t count = (size_t)mpj_int(mpj_get(acc, "count"));
    int ctype = (int)mpj_int(mpj_get(acc, "componentType"));
    if (elem >= count || bv_idx < 0 || bv_idx >= bvs->n) return 0;
    const mpj *bv = bvs->items[bv_idx];
    int b_idx = (int)mpj_int(mpj_get(bv, "buffer"));
    if (b_idx < 0 || b_idx >= nbufs || !bufs[b_idx].data) return 0;

    size_t csize = (ctype == 5126) ? 4u : ((ctype == 5123 || ctype == 5122) ? 2u : 1u);
    size_t stride = (size_t)mpj_int(mpj_get(bv, "byteStride"));
    if (stride == 0u) stride = csize * (size_t)comps;
    size_t off = (size_t)mpj_int(mpj_get(bv, "byteOffset")) + (size_t)mpj_int(mpj_get(acc, "byteOffset")) + elem * stride;
    if (off + csize * (size_t)comps > bufs[b_idx].len) return 0;
    const uint8_t *p = bufs[b_idx].data + off;

    for (int c = 0; c < comps; c++) {
        if (ctype == 5126) {
            float fv = 0.0f;
            memcpy(&fv, p + (size_t)c * 4u, 4u);
            out[c] = fv;
        } else if (ctype == 5123) {
            uint16_t u = (uint16_t)p[c * 2] | (uint16_t)((uint16_t)p[c * 2 + 1] << 8);
            out[c] = (float)u / 65535.0f;
        } else if (ctype == 5121) {
            out[c] = (float)p[c] / 255.0f;
        } else {
            return 0;
        }
    }
    return 1;
}

static int read_gltf_index(const mpj *dom, const gltf_buf_t *bufs, int nbufs,
                           int acc_idx, size_t elem, uint32_t *out_idx)
{
    const mpj *accs = mpj_get(dom, "accessors");
    const mpj *bvs = mpj_get(dom, "bufferViews");
    if (!accs || acc_idx < 0 || acc_idx >= accs->n || !bvs) return 0;
    const mpj *acc = accs->items[acc_idx];
    int bv_idx = (int)mpj_int(mpj_get(acc, "bufferView"));
    size_t count = (size_t)mpj_int(mpj_get(acc, "count"));
    int ctype = (int)mpj_int(mpj_get(acc, "componentType"));
    if (elem >= count || bv_idx < 0 || bv_idx >= bvs->n) return 0;
    const mpj *bv = bvs->items[bv_idx];
    int b_idx = (int)mpj_int(mpj_get(bv, "buffer"));
    if (b_idx < 0 || b_idx >= nbufs || !bufs[b_idx].data) return 0;

    size_t csize = (ctype == 5125) ? 4u : ((ctype == 5123) ? 2u : 1u);
    size_t stride = (size_t)mpj_int(mpj_get(bv, "byteStride"));
    if (stride == 0u) stride = csize;
    size_t off = (size_t)mpj_int(mpj_get(bv, "byteOffset")) + (size_t)mpj_int(mpj_get(acc, "byteOffset")) + elem * stride;
    if (off + csize > bufs[b_idx].len) return 0;
    const uint8_t *p = bufs[b_idx].data + off;
    if (ctype == 5125) *out_idx = w_rd_u32le(p);
    else if (ctype == 5123) *out_idx = (uint32_t)p[0] | ((uint32_t)p[1] << 8);
    else if (ctype == 5121) *out_idx = p[0];
    else return 0;
    return 1;
}

static void mat4_identity(float m[16])
{
    memset(m, 0, sizeof(float) * 16u);
    m[0] = m[5] = m[10] = m[15] = 1.0f;
}

static void mat4_mul(const float a[16], const float b[16], float out[16])
{
    float r[16];
    for (int col = 0; col < 4; col++) {
        for (int row = 0; row < 4; row++) {
            r[col * 4 + row] = a[0 * 4 + row] * b[col * 4 + 0] +
                               a[1 * 4 + row] * b[col * 4 + 1] +
                               a[2 * 4 + row] * b[col * 4 + 2] +
                               a[3 * 4 + row] * b[col * 4 + 3];
        }
    }
    memcpy(out, r, sizeof(r));
}

static void gltf_node_local_mat(const mpj *node, float m[16])
{
    mat4_identity(m);
    const mpj *mat = mpj_get(node, "matrix");
    if (mat && mat->type == MPJ_ARR && mat->n == 16) {
        for (int i = 0; i < 16; i++) m[i] = (float)mpj_num(mat->items[i]);
        return;
    }
    float tx = 0, ty = 0, tz = 0, qx = 0, qy = 0, qz = 0, qw = 1, sx = 1, sy = 1, sz = 1;
    const mpj *tr = mpj_get(node, "translation");
    if (tr && tr->type == MPJ_ARR && tr->n == 3) {
        tx = (float)mpj_num(tr->items[0]); ty = (float)mpj_num(tr->items[1]); tz = (float)mpj_num(tr->items[2]);
    }
    const mpj *rot = mpj_get(node, "rotation");
    if (rot && rot->type == MPJ_ARR && rot->n == 4) {
        qx = (float)mpj_num(rot->items[0]); qy = (float)mpj_num(rot->items[1]);
        qz = (float)mpj_num(rot->items[2]); qw = (float)mpj_num(rot->items[3]);
    }
    const mpj *sc = mpj_get(node, "scale");
    if (sc && sc->type == MPJ_ARR && sc->n == 3) {
        sx = (float)mpj_num(sc->items[0]); sy = (float)mpj_num(sc->items[1]); sz = (float)mpj_num(sc->items[2]);
    }
    float xx = qx * qx, yy = qy * qy, zz = qz * qz;
    float xy = qx * qy, xz = qx * qz, yz = qy * qz;
    float wx = qw * qx, wy = qw * qy, wz = qw * qz;
    m[0] = (1.0f - 2.0f * (yy + zz)) * sx;
    m[1] = (2.0f * (xy + wz)) * sx;
    m[2] = (2.0f * (xz - wy)) * sx;
    m[4] = (2.0f * (xy - wz)) * sy;
    m[5] = (1.0f - 2.0f * (xx + zz)) * sy;
    m[6] = (2.0f * (yz + wx)) * sy;
    m[8] = (2.0f * (xz + wy)) * sz;
    m[9] = (2.0f * (yz - wx)) * sz;
    m[10] = (1.0f - 2.0f * (xx + yy)) * sz;
    m[12] = tx; m[13] = ty; m[14] = tz; m[15] = 1.0f;
}

static void gltf_emit_mesh(const mpj *dom, const gltf_buf_t *bufs, int nbufs,
                           int mesh_idx, const float world_m[16], world_scene_t *scene)
{
    const mpj *meshes = mpj_get(dom, "meshes");
    const mpj *mats = mpj_get(dom, "materials");
    const mpj *accs = mpj_get(dom, "accessors");
    if (!meshes || mesh_idx < 0 || mesh_idx >= meshes->n || !accs) return;
    const mpj *prims = mpj_get(meshes->items[mesh_idx], "primitives");
    if (!prims || prims->type != MPJ_ARR) return;

    for (int pi = 0; pi < prims->n; pi++) {
        const mpj *prim = prims->items[pi];
        const mpj *mode_v = mpj_get(prim, "mode");
        if (mode_v && mpj_int(mode_v) != 4) continue; /* TRIANGLES only */
        const mpj *attrs = mpj_get(prim, "attributes");
        const mpj *pos_a = attrs ? mpj_get(attrs, "POSITION") : NULL;
        if (!pos_a || !mpj_is_num(pos_a)) continue;
        int pos_idx = (int)mpj_int(pos_a);
        const mpj *uv_a = attrs ? mpj_get(attrs, "TEXCOORD_0") : NULL;
        int uv_idx = (uv_a && mpj_is_num(uv_a)) ? (int)mpj_int(uv_a) : -1;

        const char *mname = "_default";
        const mpj *mat_v = mpj_get(prim, "material");
        if (mat_v && mpj_is_num(mat_v) && mats && mats->type == MPJ_ARR) {
            int mid = (int)mpj_int(mat_v);
            if (mid >= 0 && mid < mats->n) {
                const mpj *mn = mpj_get(mats->items[mid], "name");
                if (mn && mn->type == MPJ_STR && mn->len > 0) mname = mn->text;
            }
        }
        int emit_render = 1, fl = 0, po = 0;
        uint32_t contents = DF_BCM_CONTENTS_SOLID;
        world_classify_material(mname, &emit_render, &contents, &fl, &po);
        if (!emit_render && contents == 0u) continue;

        const mpj *idx_a = mpj_get(prim, "indices");
        int idx_acc = (idx_a && mpj_is_num(idx_a)) ? (int)mpj_int(idx_a) : -1;
        size_t elem_cnt = (idx_acc >= 0 && idx_acc < accs->n)
                        ? (size_t)mpj_int(mpj_get(accs->items[idx_acc], "count"))
                        : (size_t)mpj_int(mpj_get(accs->items[pos_idx], "count"));

        for (size_t t = 0; t + 2u < elem_cnt; t += 3u) {
            world_tri_t tri;
            memset(&tri, 0, sizeof(tri));
            int ok = 1;
            for (int c = 0; c < 3; c++) {
                uint32_t vi = (uint32_t)(t + (size_t)c);
                if (idx_acc >= 0 && !read_gltf_index(dom, bufs, nbufs, idx_acc, t + (size_t)c, &vi)) {
                    ok = 0; break;
                }
                float p[4] = {0};
                if (!read_gltf_accessor_f32(dom, bufs, nbufs, pos_idx, 3, vi, p)) { ok = 0; break; }
                /* glTF Y-up -> DOOM Z-up: (x, -z, y) after node transform */
                float wx = world_m[0] * p[0] + world_m[4] * p[1] + world_m[8] * p[2] + world_m[12];
                float wy = world_m[1] * p[0] + world_m[5] * p[1] + world_m[9] * p[2] + world_m[13];
                float wz = world_m[2] * p[0] + world_m[6] * p[1] + world_m[10] * p[2] + world_m[14];
                tri.v[c][0] = wx;
                tri.v[c][1] = -wz;
                tri.v[c][2] = wy;
                if (uv_idx >= 0) {
                    float uv[4] = {0};
                    if (read_gltf_accessor_f32(dom, bufs, nbufs, uv_idx, 2, vi, uv)) {
                        tri.uv[c][0] = uv[0]; tri.uv[c][1] = uv[1];
                    }
                }
            }
            if (!ok) continue;
            compute_tri_flat_normal(&tri);
            tri.contents = contents;
            tri.emit_render = emit_render;
            strncpy_s(tri.material, sizeof(tri.material), mname, _TRUNCATE);
            world_scene_add_tri(scene, &tri);
        }
    }
}

static void gltf_walk_node(const mpj *dom, const gltf_buf_t *bufs, int nbufs,
                           int node_idx, const float parent_m[16], int depth, world_scene_t *scene)
{
    const mpj *nodes = mpj_get(dom, "nodes");
    if (!nodes || nodes->type != MPJ_ARR || node_idx < 0 || node_idx >= nodes->n || depth > 32) return;
    const mpj *node = nodes->items[node_idx];
    float local[16], world_m[16];
    gltf_node_local_mat(node, local);
    mat4_mul(parent_m, local, world_m);

    const mpj *mesh_v = mpj_get(node, "mesh");
    if (mesh_v && mpj_is_num(mesh_v)) {
        gltf_emit_mesh(dom, bufs, nbufs, (int)mpj_int(mesh_v), world_m, scene);
    }
    const mpj *ch = mpj_get(node, "children");
    if (ch && ch->type == MPJ_ARR) {
        for (int i = 0; i < ch->n; i++) {
            gltf_walk_node(dom, bufs, nbufs, (int)mpj_int(ch->items[i]), world_m, depth + 1, scene);
        }
    }
}

static int parse_gltf_scene(const char *path, world_scene_t *scene, df_diag_list_t *diags)
{
    uint8_t *raw = NULL;
    size_t raw_len = 0;
    if (!w_read_file(path, &raw, &raw_len) || raw_len < 12u) {
        free(raw);
        df_diag_add(diags, 3, DF_SEV_ERROR, "WORLD_GLTF_READ_FAILED", path, 0, "Could not read glTF/GLB file.");
        return 0;
    }

    const char *json_ptr = (const char *)raw;
    size_t json_len = raw_len;
    const uint8_t *glb_bin = NULL;
    size_t glb_bin_len = 0;

    if (w_rd_u32le(raw) == 0x46546C67u) { /* 'glTF' */
        if (w_rd_u32le(raw + 4u) != 2u || raw_len < 20u) {
            free(raw);
            df_diag_add(diags, 3, DF_SEV_ERROR, "WORLD_GLB_BAD_HEADER", path, 0, "Invalid GLB v2 header.");
            return 0;
        }
        size_t pos = 12u;
        json_ptr = NULL; json_len = 0;
        while (pos + 8u <= raw_len) {
            uint32_t clen = w_rd_u32le(raw + pos);
            uint32_t ctype = w_rd_u32le(raw + pos + 4u);
            pos += 8u;
            if (pos + clen > raw_len) break;
            if (ctype == 0x4E4F534Au && !json_ptr) { json_ptr = (const char *)(raw + pos); json_len = clen; }
            else if (ctype == 0x004E4942u && !glb_bin) { glb_bin = raw + pos; glb_bin_len = clen; }
            pos += clen;
        }
    }

    mpj *dom = json_ptr ? mpj_parse_decoded(json_ptr, json_len, 0) : NULL;
    if (!dom) {
        free(raw);
        df_diag_add(diags, 3, DF_SEV_ERROR, "WORLD_GLTF_BAD_JSON", path, 0, "Invalid JSON in glTF/GLB.");
        return 0;
    }

    const mpj *jbufs = mpj_get(dom, "buffers");
    int nbufs = (jbufs && jbufs->type == MPJ_ARR) ? jbufs->n : 0;
    gltf_buf_t *bufs = (gltf_buf_t *)calloc(nbufs ? (size_t)nbufs : 1u, sizeof(gltf_buf_t));
    for (int i = 0; i < nbufs; i++) {
        const mpj *bo = jbufs->items[i];
        const mpj *uri = mpj_get(bo, "uri");
        if (!uri && i == 0 && glb_bin) {
            bufs[i].data = (uint8_t *)glb_bin;
            bufs[i].len = glb_bin_len;
            bufs[i].owned = 0;
        } else if (uri && uri->type == MPJ_STR) {
            if (strncmp(uri->text, "data:", 5) == 0) {
                bufs[i].data = decode_data_uri_b64(uri->text, &bufs[i].len);
                bufs[i].owned = 1;
            } else {
                char full[1200];
                strncpy_s(full, sizeof(full), path, _TRUNCATE);
                char *s1 = strrchr(full, '\\'), *s2 = strrchr(full, '/');
                char *sl = (s1 && s2) ? (s1 > s2 ? s1 : s2) : (s1 ? s1 : s2);
                if (sl) { sl[1] = '\0'; strncat_s(full, sizeof(full), uri->text, _TRUNCATE); }
                else strncpy_s(full, sizeof(full), uri->text, _TRUNCATE);
                if (w_read_file(full, &bufs[i].data, &bufs[i].len)) bufs[i].owned = 1;
            }
        }
    }

    float id_m[16];
    mat4_identity(id_m);
    const mpj *scenes = mpj_get(dom, "scenes");
    if (scenes && scenes->type == MPJ_ARR && scenes->n > 0) {
        int sc_idx = (int)mpj_int(mpj_get(dom, "scene"));
        if (sc_idx < 0 || sc_idx >= scenes->n) sc_idx = 0;
        const mpj *rnodes = mpj_get(scenes->items[sc_idx], "nodes");
        if (rnodes && rnodes->type == MPJ_ARR) {
            for (int i = 0; i < rnodes->n; i++) {
                gltf_walk_node(dom, bufs, nbufs, (int)mpj_int(rnodes->items[i]), id_m, 0, scene);
            }
        }
    } else {
        const mpj *meshes = mpj_get(dom, "meshes");
        if (meshes && meshes->type == MPJ_ARR) {
            for (int m = 0; m < meshes->n; m++) gltf_emit_mesh(dom, bufs, nbufs, m, id_m, scene);
        }
    }

    for (int i = 0; i < nbufs; i++) if (bufs[i].owned) free(bufs[i].data);
    free(bufs);
    mpj_free(dom);
    free(raw);

    if (scene->tri_count == 0u) {
        df_diag_add(diags, 3, DF_SEV_ERROR, "WORLD_GLTF_EMPTY", path, 0, "No triangles decoded from glTF/GLB.");
        return 0;
    }
    world_scene_compute_bounds(scene);
    return 1;
}

int world_parse_mesh_file(const char *path, world_scene_t *scene, df_diag_list_t *diags)
{
    if (has_ext_ci(path, ".map")) return world_parse_map_file(path, scene, diags);
    if (has_ext_ci(path, ".obj")) return parse_obj_scene(path, scene, diags);
    if (has_ext_ci(path, ".fbx")) return parse_fbx_scene(path, scene, diags);
    if (has_ext_ci(path, ".glb") || has_ext_ci(path, ".gltf")) return parse_gltf_scene(path, scene, diags);
    df_diag_add(diags, 3, DF_SEV_ERROR, "WORLD_UNSUPPORTED_EXT", path ? path : "", 0,
                "Unsupported world input extension (expected .map, .obj, .fbx, .glb, or .gltf).");
    return 0;
}

/* --------------------------------------------------------------------------
 * 4. 512x256 SnapMap Portal Snapping & Doorway Aperture Cutter
 * -------------------------------------------------------------------------- */

typedef struct clip_vtx_s {
    float p[3];
    float uv[2];
    float n[3];
} clip_vtx_t;

static size_t clip_poly_axis(const clip_vtx_t *in_v, size_t n, int axis, float val, float sign, clip_vtx_t *out_v)
{
    size_t out_n = 0;
    for (size_t i = 0; i < n; i++) {
        const clip_vtx_t *a = &in_v[(i + n - 1u) % n];
        const clip_vtx_t *b = &in_v[i];
        float sa = sign * (a->p[axis] - val);
        float sb = sign * (b->p[axis] - val);
        if (sa * sb < 0.0f) {
            float t = sa / (sa - sb);
            clip_vtx_t mid;
            for (int k = 0; k < 3; k++) {
                mid.p[k] = a->p[k] + t * (b->p[k] - a->p[k]);
                mid.n[k] = a->n[k] + t * (b->n[k] - a->n[k]);
            }
            mid.p[axis] = val;
            for (int k = 0; k < 2; k++) mid.uv[k] = a->uv[k] + t * (b->uv[k] - a->uv[k]);
            out_v[out_n++] = mid;
        }
        if (sb >= 0.0f) out_v[out_n++] = *b;
    }
    return out_n;
}

int world_snap_and_cut_portals(world_scene_t *scene, int snap_512x256, df_diag_list_t *diags)
{
    (void)diags;
    if (scene->portal_count == 0u) return 1;
    if (!scene->has_bounds) world_scene_compute_bounds(scene);

    for (size_t i = 0; i < scene->portal_count; i++) {
        df_world_portal_t *p = &scene->portals[i];
        float cx = 0.5f * (p->bounds[0] + p->bounds[3]);
        float cy = 0.5f * (p->bounds[1] + p->bounds[4]);
        float d_xmin = fabsf(cx - scene->bounds[0]);
        float d_xmax = fabsf(cx - scene->bounds[3]);
        float d_ymin = fabsf(cy - scene->bounds[1]);
        float d_ymax = fabsf(cy - scene->bounds[4]);

        int axis = 0;
        float wall_coord = scene->bounds[0];
        float best_d = d_xmin;
        if (d_xmax < best_d) { best_d = d_xmax; axis = 0; wall_coord = scene->bounds[3]; }
        if (d_ymin < best_d) { best_d = d_ymin; axis = 1; wall_coord = scene->bounds[1]; }
        if (d_ymax < best_d) { best_d = d_ymax; axis = 1; wall_coord = scene->bounds[4]; }

        int side = 1 - axis;
        float orig_ax_lo = p->bounds[axis] - 0.5f;
        float orig_ax_hi = p->bounds[axis + 3] + 0.5f;
        float mid = (side == 0) ? cx : cy;
        float sill = p->bounds[2];

        if (snap_512x256) {
            mid = floorf(mid / 256.0f + 0.5f) * 256.0f;
            float rlo = scene->bounds[side] + 256.0f;
            float rhi = scene->bounds[side + 3] - 256.0f;
            if (rlo <= rhi) {
                if (mid < rlo) mid = rlo;
                if (mid > rhi) mid = rhi;
            } else {
                mid = floorf(0.5f * (scene->bounds[side] + scene->bounds[side + 3]) + 0.5f);
            }
            sill = floorf(sill / 64.0f + 0.5f) * 64.0f;
            if (scene->bounds[5] - scene->bounds[2] >= 256.0f) {
                if (sill < scene->bounds[2]) sill = ceilf(scene->bounds[2] / 64.0f) * 64.0f;
                if (sill + 256.0f > scene->bounds[5]) sill = floorf((scene->bounds[5] - 256.0f) / 64.0f) * 64.0f;
            }
            wall_coord = floorf(wall_coord + 0.5f);

            p->bounds[axis] = wall_coord;
            p->bounds[axis + 3] = wall_coord;
            p->bounds[side] = mid - 256.0f;
            p->bounds[side + 3] = mid + 256.0f;
            p->bounds[2] = sill;
            p->bounds[5] = sill + 256.0f;
            p->clear_width = 384.0f;
        } else {
            p->bounds[axis] = wall_coord;
            p->bounds[axis + 3] = wall_coord;
            if (p->clear_width <= 0.0f) p->clear_width = p->bounds[side + 3] - p->bounds[side];
        }
        if (wall_coord - 0.5f < orig_ax_lo) orig_ax_lo = wall_coord - 0.5f;
        if (wall_coord + 0.5f > orig_ax_hi) orig_ax_hi = wall_coord + 0.5f;

        /* Subtract the clear doorway aperture from coplanar wall triangles. */
        float half_w = 0.5f * p->clear_width;
        float cuts[4][3] = {
            { (float)side, mid - half_w,  1.0f },
            { (float)side, mid + half_w, -1.0f },
            { 2.0f,        p->bounds[2],  1.0f },
            { 2.0f,        p->bounds[5], -1.0f }
        };

        size_t orig_count = scene->tri_count;
        world_tri_t *kept = NULL;
        size_t kept_n = 0, kept_cap = orig_count + 32u;
        kept = (world_tri_t *)malloc(kept_cap * sizeof(world_tri_t));
        if (!kept) return 0;

        for (size_t ti = 0; ti < orig_count; ti++) {
            const world_tri_t *t = &scene->tris[ti];
            int coplanar = (fabsf(t->v[0][axis] - t->v[1][axis]) < 0.05f &&
                            fabsf(t->v[0][axis] - t->v[2][axis]) < 0.05f &&
                            t->v[0][axis] >= orig_ax_lo && t->v[0][axis] <= orig_ax_hi);
            int overlaps = coplanar;
            if (overlaps) {
                for (int c = 0; c < 4; c++) {
                    int k = (int)cuts[c][0];
                    float lim = cuts[c][1], sgn = cuts[c][2];
                    if (!((t->v[0][k] - lim) * sgn > 1e-3f ||
                          (t->v[1][k] - lim) * sgn > 1e-3f ||
                          (t->v[2][k] - lim) * sgn > 1e-3f)) {
                        overlaps = 0;
                        break;
                    }
                }
            }
            if (!overlaps) {
                if (kept_n == kept_cap) {
                    kept_cap *= 2u;
                    kept = (world_tri_t *)realloc(kept, kept_cap * sizeof(world_tri_t));
                }
                kept[kept_n++] = *t;
                continue;
            }

            clip_vtx_t ring[32];
            size_t rn = 3u;
            for (int v = 0; v < 3; v++) {
                memcpy(ring[v].p, t->v[v], 12u);
                memcpy(ring[v].uv, t->uv[v], 8u);
                memcpy(ring[v].n, t->n[v], 12u);
            }
            for (int c = 0; c < 4 && rn >= 3u; c++) {
                int k = (int)cuts[c][0];
                float lim = cuts[c][1], sgn = cuts[c][2];
                clip_vtx_t outside[32], inside[32];
                size_t on = clip_poly_axis(ring, rn, k, lim, -sgn, outside);
                for (size_t j = 1u; j + 1u < on; j++) {
                    world_tri_t piece = *t;
                    const clip_vtx_t *cv[3] = { &outside[0], &outside[j], &outside[j + 1u] };
                    for (int q = 0; q < 3; q++) {
                        memcpy(piece.v[q], cv[q]->p, 12u);
                        memcpy(piece.uv[q], cv[q]->uv, 8u);
                        memcpy(piece.n[q], cv[q]->n, 12u);
                    }
                    if (kept_n == kept_cap) {
                        kept_cap *= 2u;
                        kept = (world_tri_t *)realloc(kept, kept_cap * sizeof(world_tri_t));
                    }
                    kept[kept_n++] = piece;
                }
                rn = clip_poly_axis(ring, rn, k, lim, sgn, inside);
                memcpy(ring, inside, rn * sizeof(clip_vtx_t));
            }
        }
        free(scene->tris);
        scene->tris = kept;
        scene->tri_count = kept_n;
        scene->tri_cap = kept_cap;
    }
    return 1;
}

/* --------------------------------------------------------------------------
 * 5. DOOM 2016 Inline BMODEL (0x1b4c4d42) & SnapMap Module .decl Emitter
 * -------------------------------------------------------------------------- */

static uint32_t crc32_ascii(const char *s, size_t n)
{
    uint32_t crc = 0xFFFFFFFFu;
    for (size_t i = 0; i < n; i++) {
        crc ^= (uint8_t)s[i];
        for (int b = 0; b < 8; b++) {
            crc = (crc >> 1) ^ (0xEDB88320u & (uint32_t)(-(int32_t)(crc & 1u)));
        }
    }
    return ~crc;
}

static uint8_t pack_norm_u8(float v)
{
    int q = (int)floorf(128.0f + 127.0f * v + 0.5f);
    if (q < 0) q = 0;
    if (q > 255) q = 255;
    return (uint8_t)q;
}

static void pack_bmodel_vertex(uint8_t dst48[48], const float p[3], const float uv[2], const float n[3])
{
    static const uint8_t k_tail16[16] = {
        0, 0, 0, 0, 0, 0, 0, 0, 0xFF, 0xFF, 0, 0, 0, 0, 0, 0
    };
    w_buf_t tmp;
    w_buf_init(&tmp);
    w_buf_f32be(&tmp, p[0]); w_buf_f32be(&tmp, p[1]); w_buf_f32be(&tmp, p[2]);
    w_buf_f32be(&tmp, uv[0]); w_buf_f32be(&tmp, uv[1]);
    memcpy(dst48, tmp.data, 20u);
    w_buf_free(&tmp);

    dst48[20] = pack_norm_u8(n[0]);
    dst48[21] = pack_norm_u8(n[1]);
    dst48[22] = pack_norm_u8(n[2]);
    dst48[23] = 0u;
    /* Orthogonal tangent */
    float tx = (fabsf(n[2]) < 0.9f) ? -n[1] : 1.0f;
    float ty = (fabsf(n[2]) < 0.9f) ?  n[0] : 0.0f;
    float tz = 0.0f;
    float tl = sqrtf(tx * tx + ty * ty + tz * tz);
    if (tl > 1e-6f) { tx /= tl; ty /= tl; }
    dst48[24] = pack_norm_u8(tx);
    dst48[25] = pack_norm_u8(ty);
    dst48[26] = pack_norm_u8(tz);
    dst48[27] = 0u;
    dst48[28] = 255u; dst48[29] = 255u; dst48[30] = 255u; dst48[31] = 255u;
    memcpy(dst48 + 32u, k_tail16, 16u);
}

static int cmp_tri_by_material(const void *a, const void *b)
{
    const world_tri_t *ta = (const world_tri_t *)a;
    const world_tri_t *tb = (const world_tri_t *)b;
    const char *ma = ta->material[0] ? ta->material : "_default";
    const char *mb = tb->material[0] ? tb->material : "_default";
    return strcmp(ma, mb);
}

static int emit_bmodel_from_tris(const world_tri_t *tris, size_t count, const char *path)
{
    static const uint8_t k_editor_hdr[8] = { 0x1B, 0x4C, 0x4D, 0x42, 0x50, 0xE5, 0xBC, 0x05 };
    static const uint8_t k_desc[4] = { 0x00, 0x01, 0x80, 0x1F };
    static const uint8_t k_mark[4] = { 0x1B, 0x4C, 0x4D, 0x42 };
    static const float k_hfloats[10] = { 1, 1, 1, 0, 0, 0, 1, 1, 0, 0 };

    if (count == 0u) return 0;
    world_tri_t *sorted = (world_tri_t *)malloc(count * sizeof(world_tri_t));
    if (!sorted) return 0;
    memcpy(sorted, tris, count * sizeof(world_tri_t));
    qsort(sorted, count, sizeof(world_tri_t), cmp_tri_by_material);

    /* Group by material and chunk into <= 21,845 triangles (<= 65,535 vertices) per surface. */
    const size_t MAX_TRIS_PER_SURF = 21845u;
    size_t num_surfs = 0;
    for (size_t i = 0; i < count; ) {
        const char *m0 = sorted[i].material[0] ? sorted[i].material : "_default";
        size_t end = i + 1u;
        while (end < count && (end - i) < MAX_TRIS_PER_SURF) {
            const char *m1 = sorted[end].material[0] ? sorted[end].material : "_default";
            if (strcmp(m0, m1) != 0) break;
            end++;
        }
        num_surfs++;
        i = end;
    }

    w_buf_t b;
    w_buf_init(&b);
    w_buf_put(&b, k_editor_hdr, 8u);
    w_buf_u32be(&b, (uint32_t)num_surfs);

    for (size_t start = 0; start < count; ) {
        const char *mat = sorted[start].material[0] ? sorted[start].material : "_default";
        size_t end = start + 1u;
        while (end < count && (end - start) < MAX_TRIS_PER_SURF) {
            const char *m1 = sorted[end].material[0] ? sorted[end].material : "_default";
            if (strcmp(mat, m1) != 0) break;
            end++;
        }
        size_t ntri = end - start;
        size_t mlen = strlen(mat);
        uint32_t nv = (uint32_t)(ntri * 3u);

        w_buf_u32le(&b, (uint32_t)mlen);
        w_buf_put(&b, mat, mlen);
        w_buf_u32be(&b, crc32_ascii(mat, mlen));
        w_buf_u32be(&b, 0xFFFFFFFFu);
        w_buf_u32be(&b, 0u);
        w_buf_u32be(&b, 0u); /* 0 patches */
        w_buf_u32be(&b, nv);
        w_buf_u32be(&b, nv);
        w_buf_put(&b, k_desc, 4u);
        for (int f = 0; f < 10; f++) w_buf_f32be(&b, k_hfloats[f]);

        float smin[3] = { 1e30f, 1e30f, 1e30f };
        float smax[3] = { -1e30f, -1e30f, -1e30f };
        for (size_t t = 0; t < ntri; t++) {
            const world_tri_t *tr = &sorted[start + t];
            /* Reverse CCW collision face (0, 1, 2) -> CW render face (0, 2, 1) */
            const int order[3] = { 0, 2, 1 };
            for (int c = 0; c < 3; c++) {
                int src_c = order[c];
                uint8_t v48[48];
                pack_bmodel_vertex(v48, tr->v[src_c], tr->uv[src_c], tr->n[src_c]);
                w_buf_put(&b, v48, 48u);
                for (int k = 0; k < 3; k++) {
                    if (tr->v[src_c][k] < smin[k]) smin[k] = tr->v[src_c][k];
                    if (tr->v[src_c][k] > smax[k]) smax[k] = tr->v[src_c][k];
                }
            }
        }
        for (uint32_t idx = 0; idx < nv; idx++) w_buf_u16be(&b, (uint16_t)idx);
        for (int k = 0; k < 3; k++) w_buf_f32be(&b, smin[k]);
        for (int k = 0; k < 3; k++) w_buf_f32be(&b, smax[k]);
        w_buf_u32be(&b, 0u);
        w_buf_put(&b, k_mark, 4u);
        start = end;
    }

    /* Trailing material range table */
    w_buf_u32be(&b, (uint32_t)num_surfs);
    size_t surf_idx = 0;
    for (size_t start = 0; start < count; surf_idx++) {
        const char *mat = sorted[start].material[0] ? sorted[start].material : "_default";
        size_t end = start + 1u;
        while (end < count && (end - start) < MAX_TRIS_PER_SURF) {
            const char *m1 = sorted[end].material[0] ? sorted[end].material : "_default";
            if (strcmp(mat, m1) != 0) break;
            end++;
        }
        size_t ntri = end - start;
        size_t mlen = strlen(mat);
        w_buf_u32le(&b, (uint32_t)mlen);
        w_buf_put(&b, mat, mlen);
        w_buf_u32be(&b, (uint32_t)surf_idx);
        w_buf_u32be(&b, 0u);
        w_buf_u32be(&b, (uint32_t)(ntri * 3u - 1u));
        start = end;
    }

    free(sorted);
    int ok = !b.oom && w_write_file(path, b.data, b.len);
    w_buf_free(&b);
    return ok;
}

static void make_quad_tris(const float c0[3], const float c1[3], const float c2[3], const float c3[3],
                           const float n[3], world_tri_t out2[2])
{
    memset(out2, 0, sizeof(world_tri_t) * 2u);
    memcpy(out2[0].v[0], c0, 12u); memcpy(out2[0].v[1], c1, 12u); memcpy(out2[0].v[2], c2, 12u);
    memcpy(out2[1].v[0], c0, 12u); memcpy(out2[1].v[1], c2, 12u); memcpy(out2[1].v[2], c3, 12u);
    for (int t = 0; t < 2; t++) {
        for (int c = 0; c < 3; c++) memcpy(out2[t].n[c], n, 12u);
        out2[t].emit_render = 1;
        strncpy_s(out2[t].material, sizeof(out2[t].material), "_default", _TRUNCATE);
    }
}

int world_emit_bmodels_and_decls(const world_scene_t *scene, const char *out_dir,
                                 const char *module_name, const char *salt,
                                 size_t world_bcm_bytes, df_diag_list_t *diags)
{
    const float *b = scene->bounds;
    world_tri_t *render_tris = (world_tri_t *)malloc((scene->tri_count ? scene->tri_count : 1u) * sizeof(world_tri_t));
    if (!render_tris) return 0;
    size_t rcnt = 0;
    for (size_t i = 0; i < scene->tri_count; i++) {
        if (scene->tris[i].emit_render) render_tris[rcnt++] = scene->tris[i];
    }
    /* Fallback outline quad if input map consisted solely of caulk/clip brushes. */
    world_tri_t fallback[2];
    if (rcnt == 0u) {
        float c0[3] = { b[0], b[1], b[2] }, c1[3] = { b[3], b[1], b[2] };
        float c2[3] = { b[3], b[4], b[2] }, c3[3] = { b[0], b[4], b[2] };
        float up[3] = { 0, 0, 1 };
        make_quad_tris(c0, c1, c2, c3, up, fallback);
        memcpy(render_tris, fallback, sizeof(fallback));
        rcnt = 2u;
    }

    char path[1200];
    snprintf(path, sizeof(path), "%s\\_combo\\_world.bmodel", out_dir);
    if (!emit_bmodel_from_tris(render_tris, rcnt, path)) {
        free(render_tris);
        df_diag_add(diags, 3, DF_SEV_ERROR, "WORLD_BMODEL_WRITE_FAILED", path, 0, "Failed to write _world.bmodel.");
        return 0;
    }
    FILE *wf = NULL;
    size_t world_bmodel_bytes = 1024u;
    if (fopen_s(&wf, path, "rb") == 0 && wf) {
        fseek(wf, 0, SEEK_END);
        world_bmodel_bytes = (size_t)ftell(wf);
        fclose(wf);
    }
    free(render_tris);

    /* Schematic blueprint floor & 4 walls .bmodel files */
    float z = b[2];
    float corners[4][3] = {
        { b[0], b[1], z }, { b[3], b[1], z }, { b[3], b[4], z }, { b[0], b[4], z }
    };
    float up_n[3] = { 0, 0, 1 };
    world_tri_t floor_q[2];
    make_quad_tris(corners[0], corners[1], corners[2], corners[3], up_n, floor_q);
    snprintf(path, sizeof(path), "%s\\%s_walls_floor.bmodel", out_dir, module_name);
    if (!emit_bmodel_from_tris(floor_q, 2u, path)) return 0;

    static const float wall_normals[4][3] = {
        { 0, 1, 0 }, { -1, 0, 0 }, { 0, -1, 0 }, { 1, 0, 0 }
    };
    world_tri_t all_walls[8];
    for (int w = 0; w < 4; w++) {
        const float *a = corners[w];
        const float *c = corners[(w + 1) % 4];
        float p0[3] = { a[0], a[1], b[2] }, p1[3] = { c[0], c[1], b[2] };
        float p2[3] = { c[0], c[1], b[5] }, p3[3] = { a[0], a[1], b[5] };
        make_quad_tris(p0, p1, p2, p3, wall_normals[w], &all_walls[w * 2]);
        snprintf(path, sizeof(path), "%s\\%s_wall_%d.bmodel", out_dir, module_name, w);
        if (!emit_bmodel_from_tris(&all_walls[w * 2], 2u, path)) return 0;
    }
    snprintf(path, sizeof(path), "%s\\%s_single_surface_walls.bmodel", out_dir, module_name);
    if (!emit_bmodel_from_tris(all_walls, 8u, path)) return 0;

    /* Emit module .decl & snapmoduleinfo .decl */
    const char *eff_salt = (salt && salt[0]) ? salt : "modworld";
    snprintf(path, sizeof(path), "%s\\%s.decl", out_dir, module_name);
    FILE *df = NULL;
    if (fopen_s(&df, path, "wb") != 0 || !df) return 0;
    fprintf(df,
            "{\n"
            "\tedit = {\n"
            "\t\tmodule = {\n"
            "\t\t\tname = \"modules/mods/%s/%s.map\";\n"
            "\t\t\tbounds = { b = { b[0] = { x = %.4f; y = %.4f; z = %.4f; }; b[1] = { x = %.4f; y = %.4f; z = %.4f; }; }; };\n"
            "\t\t\tcomments = \"\";\n"
            "\t\t\tportals = {\n"
            "\t\t\t\tnum = %zu;\n",
            eff_salt, module_name, b[0], b[1], b[2], b[3], b[4], b[5], scene->portal_count);
    for (size_t p = 0; p < scene->portal_count; p++) {
        const float *pb = scene->portals[p].bounds;
        const char *pdir = "PORTAL_DIR_POS_X";
        if (fabsf(pb[0] - pb[3]) < 0.01f) {
            pdir = (fabsf(pb[0] - b[0]) < fabsf(pb[0] - b[3])) ? "PORTAL_DIR_NEG_X" : "PORTAL_DIR_POS_X";
        } else {
            pdir = (fabsf(pb[1] - b[1]) < fabsf(pb[1] - b[4])) ? "PORTAL_DIR_NEG_Y" : "PORTAL_DIR_POS_Y";
        }
        fprintf(df,
                "\t\t\t\titem[%zu] = {\n"
                "\t\t\t\t\tbounds = { b = { b[0] = { x = %.4f; y = %.4f; z = %.4f; }; b[1] = { x = %.4f; y = %.4f; z = %.4f; }; }; };\n"
                "\t\t\t\t\tdir = \"%s\";\n"
                "\t\t\t\t};\n",
                p, pb[0], pb[1], pb[2], pb[3], pb[4], pb[5], pdir);
    }
    fprintf(df,
            "\t\t\t};\n"
            "\t\t\tlayerMask = 1;\n"
            "\t\t\trestrictionMask = 0;\n"
            "\t\t\tentities = {\n"
            "\t\t\t\tnum = %zu;\n"
            "\t\t\t\titem[0] = {\n"
            "\t\t\t\t\tname = \"world\";\n"
            "\t\t\t\t\ttext = \"{ inherit = \\\"worldspawn\\\"; edit = { }; }\";\n"
            "\t\t\t\t\tdisplayName = \"\";\n"
            "\t\t\t\t\tcustomIcon = NULL;\n"
            "\t\t\t\t\tlayerMask = 1;\n"
            "\t\t\t\t\trestrictionMask = 0;\n"
            "\t\t\t\t\tuniqueId = 1;\n"
            "\t\t\t\t\tpinned = false;\n"
            "\t\t\t\t\tisMegaModel = false;\n"
            "\t\t\t\t};\n",
            1u + scene->flight_count);
    for (size_t f = 0; f < scene->flight_count; f++) {
        const float *fb = scene->flight_boxes[f].b;
        float cx = 0.5f * (fb[0] + fb[3]), cy = 0.5f * (fb[1] + fb[4]), cz = 0.5f * (fb[2] + fb[5]);
        fprintf(df,
                "\t\t\t\titem[%zu] = {\n"
                "\t\t\t\t\tname = \"volume_flight_%zu\";\n"
                "\t\t\t\t\ttext = \"{ inherit = \\\"volume/flight\\\"; edit = { spawnPosition = { x = %.4f; y = %.4f; z = %.4f; }; renderModelInfo = { model = \\\"maps/modules/mods/%s/%s/volume_flight_%zu\\\"; }; clipModelInfo = { clipModelName = \\\"maps/modules/mods/%s/%s/volume_flight_%zu\\\"; }; }; }\";\n"
                "\t\t\t\t\tdisplayName = \"\";\n"
                "\t\t\t\t\tcustomIcon = NULL;\n"
                "\t\t\t\t\tlayerMask = 1;\n"
                "\t\t\t\t\trestrictionMask = 0;\n"
                "\t\t\t\t\tuniqueId = %zu;\n"
                "\t\t\t\t\tpinned = false;\n"
                "\t\t\t\t\tisMegaModel = false;\n"
                "\t\t\t\t};\n",
                f + 1u, f, cx, cy, cz, eff_salt, module_name, f, eff_salt, module_name, f, f + 2u);
    }
    fprintf(df,
            "\t\t\t};\n"
            "\t\t\tfloorDiff = 0;\n"
            "\t\t\tenvironment = NULL;\n"
            "\t\t\tnavClipPolytopes = { num = 0; };\n"
            "\t\t\tnavModelInfo = { num = 0; };\n"
            "\t\t};\n"
            "\t};\n"
            "}\n");
    fclose(df);

    /* SnapMap Toybox card snapmoduleinfo decl */
    snprintf(path, sizeof(path), "%s\\%s.snapmoduleinfo.decl", out_dir, module_name);
    if (fopen_s(&df, path, "wb") != 0 || !df) return 0;
    unsigned render_kb = (unsigned)((world_bmodel_bytes + 1023u) / 1024u);
    unsigned coll_kb = (unsigned)((world_bcm_bytes + 1023u) / 1024u);
    fprintf(df,
            "{\n"
            "\tedit = {\n"
            "\t\tmoduleType = \"MODULE_TYPE_C\";\n"
            "\t\tpreviewImage = \"textures/guis/snapmaps/module_icons/hell/ind_totally_blank_room_4x\";\n"
            "\t\tdisplayName = \"#str_room_%s\";\n"
            "\t\tdisplayDescriptionTag = \"#str_about_%s\";\n"
            "\t\ttheme = \"#str_snap_module_theme_industrial\";\n"
            "\t\tfunction = \"#str_snap_module_category_function_arena\";\n"
            "\t\tsizeCategory = \"#str_snap_module_category_size_large\";\n"
            "\t\tmotif = \"#str_snap_module_category_motif_none\";\n"
            "\t\tfloor = \"maps/modules/mods/%s/%s/%s_walls_floor.bmodel\";\n"
            "\t\tsingleSurfaceWalls = \"maps/modules/mods/%s/%s/%s_single_surface_walls.bmodel\";\n"
            "\t\tfloors = { num = 1; item[0] = { floorModel = \"maps/modules/mods/%s/%s/%s_walls_floor.bmodel\"; floorHeight = %.4f; }; };\n"
            "\t\tmemoryLimitsInfo = { renderMemoryKB = %u; collisionMemoryKB = %u; };\n",
            module_name, module_name, eff_salt, module_name, module_name,
            eff_salt, module_name, module_name, eff_salt, module_name, module_name,
            z, render_kb ? render_kb : 1u, coll_kb ? coll_kb : 1u);
    if (scene->portal_count > 0u) {
        fprintf(df,
                "\t\tportalInfoDefault = { frameDecl = \"doors/industrial_frame\"; minimalFrameDecl = \"doors/industrial_frame_nodoor\"; allowedCaps = \"industrial\"; };\n");
    }
    fprintf(df, "\t};\n}\n");
    fclose(df);

    /* Save world_meta.json so standalone df_cook_ambientsh(world_dir) resolves exact bounds & lights. */
    snprintf(path, sizeof(path), "%s\\world_meta.json", out_dir);
    if (fopen_s(&df, path, "wb") == 0 && df) {
        fprintf(df, "{\n  \"bounds\": [%.4f, %.4f, %.4f, %.4f, %.4f, %.4f],\n  \"lights\": [\n",
                b[0], b[1], b[2], b[3], b[4], b[5]);
        for (size_t l = 0; l < scene->light_count; l++) {
            const df_world_light_t *lt = &scene->lights[l];
            fprintf(df, "    {\"kind\": %d, \"pos\": [%.4f, %.4f, %.4f], \"color\": [%.4f, %.4f, %.4f], \"radius\": %.4f}%s\n",
                    lt->kind, lt->pos_or_dir[0], lt->pos_or_dir[1], lt->pos_or_dir[2],
                    lt->color_rgb[0], lt->color_rgb[1], lt->color_rgb[2], lt->radius,
                    (l + 1u < scene->light_count) ? "," : "");
        }
        fprintf(df, "  ]\n}\n");
        fclose(df);
    }
    return 1;
}
