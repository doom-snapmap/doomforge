/* model_internal.h -- Shared byte-packing, math, buffer, and sub-compiler
 * declarations across src/cook/model/.
 */
#ifndef DF_MODEL_INTERNAL_H
#define DF_MODEL_INTERNAL_H

#include "df_model_ext.h"
#include <math.h>
#include <stddef.h>
#include <stdint.h>
#include <stdlib.h>
#include <string.h>

/* Growable byte buffer */
typedef struct df_bytebuf_s {
    uint8_t *data;
    size_t   len;
    size_t   cap;
    int      failed;
} df_bytebuf_t;

static __inline void df_bb_init(df_bytebuf_t *b)
{
    memset(b, 0, sizeof(*b));
}

static __inline void df_bb_free(df_bytebuf_t *b)
{
    free(b->data);
    memset(b, 0, sizeof(*b));
}

static __inline int df_bb_reserve(df_bytebuf_t *b, size_t extra)
{
    if (b->failed) return 0;
    if (b->len + extra <= b->cap) return 1;
    size_t next = b->cap ? b->cap * 2u : 256u;
    while (next < b->len + extra) next *= 2u;
    uint8_t *p = (uint8_t *)realloc(b->data, next);
    if (!p) { b->failed = 1; return 0; }
    b->data = p;
    b->cap = next;
    return 1;
}

static __inline void df_bb_put(df_bytebuf_t *b, const void *src, size_t n)
{
    if (!n) return;
    if (!df_bb_reserve(b, n)) return;
    memcpy(b->data + b->len, src, n);
    b->len += n;
}

static __inline void df_bb_put_zeros(df_bytebuf_t *b, size_t n)
{
    if (!n) return;
    if (!df_bb_reserve(b, n)) return;
    memset(b->data + b->len, 0, n);
    b->len += n;
}

static __inline void df_bb_put_u8(df_bytebuf_t *b, uint8_t v)
{
    df_bb_put(b, &v, 1u);
}

static __inline void df_bb_put_be16(df_bytebuf_t *b, uint16_t v)
{
    uint8_t tmp[2] = { (uint8_t)(v >> 8), (uint8_t)v };
    df_bb_put(b, tmp, 2u);
}

static __inline void df_bb_put_be32(df_bytebuf_t *b, uint32_t v)
{
    uint8_t tmp[4] = { (uint8_t)(v >> 24), (uint8_t)(v >> 16), (uint8_t)(v >> 8), (uint8_t)v };
    df_bb_put(b, tmp, 4u);
}

static __inline void df_bb_put_le32(df_bytebuf_t *b, uint32_t v)
{
    uint8_t tmp[4] = { (uint8_t)v, (uint8_t)(v >> 8), (uint8_t)(v >> 16), (uint8_t)(v >> 24) };
    df_bb_put(b, tmp, 4u);
}

static __inline void df_bb_put_bef32(df_bytebuf_t *b, float f)
{
    uint32_t u = 0;
    memcpy(&u, &f, 4u);
    df_bb_put_be32(b, u);
}

static __inline void df_bb_put_idstr(df_bytebuf_t *b, const char *s)
{
    size_t n = s ? strlen(s) : 0u;
    df_bb_put_le32(b, (uint32_t)n);
    if (n) df_bb_put(b, s, n);
}

static __inline uint16_t df_rd_be16(const uint8_t *p)
{
    return (uint16_t)(((uint16_t)p[0] << 8) | (uint16_t)p[1]);
}

static __inline int16_t df_rd_bes16(const uint8_t *p)
{
    return (int16_t)df_rd_be16(p);
}

static __inline uint32_t df_rd_be32(const uint8_t *p)
{
    return ((uint32_t)p[0] << 24) | ((uint32_t)p[1] << 16) | ((uint32_t)p[2] << 8) | (uint32_t)p[3];
}

static __inline uint32_t df_rd_le32(const uint8_t *p)
{
    return (uint32_t)p[0] | ((uint32_t)p[1] << 8) | ((uint32_t)p[2] << 16) | ((uint32_t)p[3] << 24);
}

static __inline float df_rd_bef32(const uint8_t *p)
{
    uint32_t u = df_rd_be32(p);
    float f = 0.0f;
    memcpy(&f, &u, 4u);
    return f;
}

static __inline void df_wr_be16(uint8_t *p, uint16_t v)
{
    p[0] = (uint8_t)(v >> 8);
    p[1] = (uint8_t)v;
}

static __inline void df_wr_be32(uint8_t *p, uint32_t v)
{
    p[0] = (uint8_t)(v >> 24);
    p[1] = (uint8_t)(v >> 16);
    p[2] = (uint8_t)(v >> 8);
    p[3] = (uint8_t)v;
}

static __inline void df_wr_bef32(uint8_t *p, float f)
{
    uint32_t u = 0;
    memcpy(&u, &f, 4u);
    df_wr_be32(p, u);
}

static __inline uint8_t df_pack_unit_u8(float c)
{
    int v = (int)floorf((c + 1.0f) * 127.5f + 0.5f);
    if (v < 0) v = 0;
    if (v > 255) v = 255;
    return (uint8_t)v;
}

/* Shared utilities in model_scene.c */
uint32_t df_model_crc32(const void *data, size_t len);
uint16_t df_model_crc16_hqx(const void *data, size_t len);
int df_model_read_file(const char *path, uint8_t **out_buf, size_t *out_len);
int df_model_write_file(const char *path, const uint8_t *buf, size_t len);
void df_model_resolve_material(const char *prim_mat, const char *req_mat, char *out_mat, size_t cap);
void df_model_derive_skel_logical_path(const char *output_or_skel_path, char *out_logical, size_t cap);

/* Row-major 4x4 matrix utilities in model_scene.c */
void df_mat4_identity(float out[16]);
void df_mat4_mul(const float a[16], const float b[16], float out[16]);
int  df_mat4_invert(const float m[16], float inv_out[16]);
float df_mat3_det_from_mat4(const float m[16]);
void df_mat4_from_trs(const float t[3], const float q_xyzw[4], const float s[3], float out[16]);
void df_quat_from_mat4(const float m[16], float out_xyzw[4]);
void df_quat_normalize(float q[4]);
void df_quat_slerp(const float a[4], const float b[4], float t, float out_q[4]);

/* Tangent solver in model_bmodel.c (reused by md6, dmodel, pmodel) */
void df_compute_tangents(uint32_t vert_count,
                         const float (*positions)[3],
                         const float (*uvs)[2],
                         const float (*normals)[3],
                         const uint32_t *indices,
                         uint32_t index_count,
                         float (*out_tangents)[3],
                         uint8_t *out_signs_u8);

/* Sub-compilers */
int df_cook_bmodel_from_scene(const df_scene_t *scene, const df_cook_model_req_t *req, df_diag_list_t *diags);
int df_cook_rebind_bmodel(const df_cook_model_req_t *req, df_diag_list_t *diags);

typedef struct df_built_rig_s {
    uint32_t joint_count;
    char   (*names)[128];
    int16_t *parents;
    int     *scene_nodes;     /* -1 for synthetic origin or R1 pad joints */
    float  (*world_bind)[16]; /* scaled world bind matrices */
    float  (*local_quat)[4];
    float  (*local_trans)[3];
    float  (*inv_bind)[12];
    uint16_t crc;
    uint8_t *skl_bytes;
    size_t   skl_len;
} df_built_rig_t;

int  df_md6_build_rig_from_scene(const df_scene_t *scene, float scale,
                                 const df_md6skl_parsed_t *target_skl,
                                 df_built_rig_t *out_rig, df_diag_list_t *diags);
void df_md6_free_built_rig(df_built_rig_t *rig);

int df_cook_skeletal_md6(const df_scene_t *scene, const df_cook_model_req_t *req, df_diag_list_t *diags);
int df_cook_anim_md6(const df_cook_model_req_t *req, df_diag_list_t *diags);
int df_cook_discrete_dmodel(const df_scene_t *scene, const df_cook_model_req_t *req, df_diag_list_t *diags);
int df_cook_particle_pmodel(const df_scene_t *scene, const df_cook_model_req_t *req, df_diag_list_t *diags);

#endif /* DF_MODEL_INTERNAL_H */
