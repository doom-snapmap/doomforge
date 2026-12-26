/* df_model_ext.h -- Extended native DOOM 2016 model, MD6 skeleton/mesh/anim,
 * breakable (.dmodel), and particle mesh (.pmodel) compilers and readers.
 */
#ifndef DF_MODEL_EXT_H
#define DF_MODEL_EXT_H

#include "../df_cook.h"

#ifdef __cplusplus
extern "C" {
#endif

/* Magic constants (on-disk byte order / big-endian words). */
#define DF_BMODEL_MAGIC_LE  0x424D4C1Bu /* bytes: 1B 4C 4D 42 */
#define DF_BMODEL_MAGIC_BE  0x1B4C4D42u
#define DF_MD6SKL_MAGIC_BE  0x0E02534Du /* bytes: 0E 02 53 4D ("SM" v0x020e) */
#define DF_MD6MESH_MAGIC_BE 0x2B024D4Du /* bytes: 2B 02 4D 4D ("MM" v0x022b) */
#define DF_MD6ANIM_MAGIC_BE 0x2602414Du /* bytes: 26 02 41 4D ("MA" v0x0226) */
#define DF_DMODEL_MAGIC_BE  0x02024D44u /* bytes: 02 02 4D 44 ("DM" v0x0202) */
#define DF_PMODEL_MAGIC_BE  0x014C4D50u /* bytes: 01 4C 4D 50 ("\x01LMP")    */

#define DF_DRAWVERT_SIZE          48u
#define DF_BMODEL_MAX_SURF_VERTS  65535u
#define DF_PMODEL_MAX_VERTS       136u
#define DF_MD6_MAX_PLAYBACK_JOINTS 248u
#define DF_UNITS_PER_METRE        (1.0f / 0.01905f)

/* ---------------- Unified Scene Representation ---------------- */

typedef struct df_scene_vertex_s {
    float    pos[3];
    float    norm[3];
    float    uv0[2];
    float    uv1[2];
    uint8_t  color[4];
    uint16_t joints[4];  /* scene node indices before rig compaction */
    float    weights[4];
    uint8_t  has_norm;
    uint8_t  has_uv0;
    uint8_t  has_uv1;
    uint8_t  has_skin;
} df_scene_vertex_t;

typedef struct df_scene_morph_delta_s {
    float dpos[3];
    float dnorm[3];
} df_scene_morph_delta_t;

typedef struct df_scene_blendshape_s {
    char name[128];
    df_scene_morph_delta_t *deltas; /* length == prim.vert_count */
} df_scene_blendshape_t;

typedef struct df_scene_prim_s {
    char     name[128];
    char     material[256];
    int      node_index;
    df_scene_vertex_t *verts;
    uint32_t vert_count;
    uint32_t *indices;
    uint32_t index_count;
    df_scene_blendshape_t *blendshapes;
    uint32_t blendshape_count;
} df_scene_prim_t;

typedef struct df_scene_node_s {
    char  name[128];
    int   parent;            /* -1 for root */
    float local_mat[16];     /* row-major 4x4 */
    float world_mat[16];     /* row-major 4x4 (includes root axis basis, unscaled by req.scale) */
    float bind_world_mat[16];/* row-major 4x4 rest/bind matrix when is_joint && has_bind */
    int   is_joint;
    int   has_bind;
} df_scene_node_t;

typedef struct df_scene_key_vec3_s {
    double time;
    float  v[3];
} df_scene_key_vec3_t;

typedef struct df_scene_key_quat_s {
    double time;
    float  q[4]; /* x, y, z, w */
} df_scene_key_quat_t;

typedef struct df_scene_anim_channel_s {
    int   node_index;
    char  node_name[128];
    df_scene_key_vec3_t *pos_keys;
    uint32_t pos_count;
    df_scene_key_quat_t *rot_keys;
    uint32_t rot_count;
    df_scene_key_vec3_t *scale_keys;
    uint32_t scale_count;
} df_scene_anim_channel_t;

typedef struct df_scene_anim_clip_s {
    char   name[128];
    double time_begin;
    double time_end;
    double fps_hint;
    df_scene_anim_channel_t *channels;
    uint32_t channel_count;
} df_scene_anim_clip_t;

typedef struct df_scene_s {
    df_scene_node_t *nodes;
    uint32_t node_count;
    df_scene_prim_t *prims;
    uint32_t prim_count;
    df_scene_anim_clip_t *clips;
    uint32_t clip_count;
    float basis_mat[16]; /* root coordinate conversion matrix applied */
    int detected_game_units;
} df_scene_t;

typedef struct df_scene_load_opts_s {
    float scale; /* <= 0 defaults to 1.0f */
    int   z_up;  /* 1 = input is already Z-up; 0 = convert standard Y-up DCC to Z-up */
} df_scene_load_opts_t;

int df_scene_load(const char *path, const df_scene_load_opts_t *opts, df_scene_t *out_scene, df_diag_list_t *diags);
void df_scene_free(df_scene_t *scene);

/* ---------------- Static .bmodel Reader, Compiler & Rebinder ---------------- */

typedef struct df_bmodel_surface_s {
    char     material[256];
    uint32_t mat_hash_be;
    uint32_t vert_count;
    uint32_t index_count;
    float    bmin[3];
    float    bmax[3];
    uint8_t *verts_raw;     /* vert_count * 48 bytes */
    uint16_t *indices;      /* index_count host-order indices */
} df_bmodel_surface_t;

typedef struct df_bmodel_range_s {
    char     material[256];
    uint32_t surface_index;
    uint32_t first_vert;
    uint32_t last_vert;
} df_bmodel_range_t;

typedef struct df_bmodel_parsed_s {
    uint8_t  magic8[8];
    df_bmodel_surface_t *surfaces;
    uint32_t surface_count;
    df_bmodel_range_t *ranges;
    uint32_t range_count;
} df_bmodel_parsed_t;

int df_bmodel_parse(const uint8_t *data, size_t len, df_bmodel_parsed_t *out_model, df_diag_list_t *diags);
void df_bmodel_free(df_bmodel_parsed_t *model);

typedef struct df_material_remap_s {
    const char *old_material;
    const char *new_material;
} df_material_remap_t;

int df_bmodel_inspect_materials(const uint8_t *data, size_t len,
                                char ***out_names, size_t *out_count,
                                df_diag_list_t *diags);
void df_bmodel_free_material_list(char **names, size_t count);

int df_bmodel_rebind_materials(const uint8_t *data, size_t len,
                               const df_material_remap_t *rules, size_t rule_count,
                               const char *override_all_material,
                               uint8_t **out_bytes, size_t *out_len,
                               df_diag_list_t *diags);

/* ---------------- MD6 Skeleton (.bmd6skl), Mesh (.bmd6model), Decl & Anim (.bmd6anim) ---------------- */

typedef struct df_md6skl_joint_s {
    char    name[128];
    int16_t parent;
    float   local_quat[4];  /* x, y, z, w */
    float   local_scale[3];
    float   local_trans[3];
    float   inv_bind[12];   /* 3x4 row-major model-to-joint matrix */
} df_md6skl_joint_t;

typedef struct df_md6skl_parsed_s {
    uint16_t num_joints;
    uint16_t padded_joints;
    uint16_t num_user_channels;
    uint16_t crc;
    df_md6skl_joint_t *joints; /* num_joints entries */
    uint8_t *torso_weights;    /* num_joints bytes (slot 2 weight group) */
} df_md6skl_parsed_t;

int df_md6skl_parse(const uint8_t *data, size_t len, df_md6skl_parsed_t *out_skl, df_diag_list_t *diags);
void df_md6skl_free(df_md6skl_parsed_t *skl);

typedef struct df_md6mesh_surface_s {
    char     name[128];
    char     material[256];
    uint32_t num_verts;
    uint32_t num_tris;
    uint32_t joint_offset;
    uint32_t num_joints;
    uint32_t num_blend_shapes;
    float    bmin[3];
    float    bmax[3];
    uint8_t *verts_raw; /* num_verts * 48 */
    uint16_t *indices;  /* num_tris * 3 */
} df_md6mesh_surface_t;

typedef struct df_md6mesh_parsed_s {
    char     skeleton_name[256];
    float    bounds_a[6];
    float    bounds_b[6];
    uint16_t joint_remap_len;
    uint8_t *joint_remap;
    df_md6mesh_surface_t *meshes;
    uint32_t mesh_count;
} df_md6mesh_parsed_t;

int df_md6mesh_parse(const uint8_t *data, size_t len, df_md6mesh_parsed_t *out_mesh, df_diag_list_t *diags);
void df_md6mesh_free(df_md6mesh_parsed_t *mesh);

/* R-004 frame-event clamp helper: enforces frame < num_frames - 1 (last_row_frame). */
int df_md6_last_row_frame(int num_frames);
int df_md6_clamp_event_frame(int frame, int num_frames);

typedef struct df_md6_decl_event_s {
    const char *anim_alias;
    int         frame;
    const char *command;
    const char *arg;
} df_md6_decl_event_t;

typedef struct df_md6_decl_alias_s {
    const char *alias_name;
    const char *anim_path;
    int         num_frames; /* > 0 enforces frame < num_frames - 1 on matching events */
} df_md6_decl_alias_t;

int df_md6_format_decl(const char *mesh_ref,
                       const df_md6_decl_alias_t *aliases, size_t alias_count,
                       const df_md6_decl_event_t *events, size_t event_count,
                       char **out_text, df_diag_list_t *diags);

typedef struct df_md6anim_info_s {
    char     skeleton_name[256];
    uint16_t crc;
    uint16_t flags;
    uint16_t num_frames;
    uint16_t frame_rate;
    uint16_t num_frame_sets;
    uint32_t const_r_count;
    uint32_t const_t_count;
    uint32_t anim_r_count;
    uint32_t anim_t_count;
    int16_t  trans_bounds[6];
    float    start_delta[3];
    float    end_delta[3];
} df_md6anim_info_t;

int df_md6anim_inspect(const uint8_t *data, size_t len, df_md6anim_info_t *out_info, df_diag_list_t *diags);

/* Evaluate R1 .bmd6anim pose at `frame` (0 .. num_frames-1) into joint_count XYZW quats and XYZ translations. */
int df_md6anim_decode_frame(const uint8_t *data, size_t len, uint32_t frame,
                            uint32_t max_joints,
                            float (*out_quats)[4], float (*out_trans)[3],
                            uint8_t *out_has_rot, uint8_t *out_has_trans,
                            df_diag_list_t *diags);

/* ---------------- Discrete Breakables (.dmodel) & Particle Mesh (.pmodel) Readers ---------------- */

typedef struct df_dmodel_info_s {
    uint32_t stamp;
    float    radius;
    float    bounds[6];
    uint32_t piece_count;
    uint32_t surface_count;
    uint32_t remap_count;
    uint32_t total_verts;
    uint32_t total_indices;
} df_dmodel_info_t;

int df_dmodel_inspect(const uint8_t *data, size_t len, df_dmodel_info_t *out_info, df_diag_list_t *diags);

typedef struct df_pmodel_info_s {
    uint32_t stamp;
    uint32_t vert_count;
    uint32_t quad_count;
    float    bmin[3];
    float    bmax[3];
} df_pmodel_info_t;

int df_pmodel_inspect(const uint8_t *data, size_t len, df_pmodel_info_t *out_info, df_diag_list_t *diags);

#ifdef __cplusplus
}
#endif

#endif /* DF_MODEL_EXT_H */
