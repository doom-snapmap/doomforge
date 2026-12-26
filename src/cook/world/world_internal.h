/* world_internal.h -- Shared scene representation and big-endian buffer utilities
 * across world_map_csg.c, world_mesh_io.c, world_bcm8.c, world_aas2.c, world_sbsp.c,
 * world_cook.c, and light_cook.c.
 */
#ifndef DF_WORLD_INTERNAL_H
#define DF_WORLD_INTERNAL_H

#include "df_world_ext.h"

#include <stddef.h>
#include <stdint.h>

#ifdef __cplusplus
extern "C" {
#endif

typedef struct w_buf_s {
    uint8_t *data;
    size_t len;
    size_t cap;
    int oom;
} w_buf_t;

void w_buf_init(w_buf_t *b);
void w_buf_free(w_buf_t *b);
int  w_buf_reserve(w_buf_t *b, size_t extra);
void w_buf_put(w_buf_t *b, const void *src, size_t n);
void w_buf_zeros(w_buf_t *b, size_t n);
void w_buf_align(w_buf_t *b, size_t align);
void w_buf_u8(w_buf_t *b, uint8_t v);
void w_buf_u16be(w_buf_t *b, uint16_t v);
void w_buf_i16be(w_buf_t *b, int16_t v);
void w_buf_u32be(w_buf_t *b, uint32_t v);
void w_buf_i32be(w_buf_t *b, int32_t v);
void w_buf_u32le(w_buf_t *b, uint32_t v);
void w_buf_f32be(w_buf_t *b, float v);

uint16_t w_rd_u16be(const uint8_t *p);
int16_t  w_rd_i16be(const uint8_t *p);
uint32_t w_rd_u32be(const uint8_t *p);
int32_t  w_rd_i32be(const uint8_t *p);
uint32_t w_rd_u32le(const uint8_t *p);
float    w_rd_f32be(const uint8_t *p);

int w_write_file(const char *path, const uint8_t *data, size_t len);
int w_read_file(const char *path, uint8_t **out_data, size_t *out_len);
int w_ensure_dir_tree(const char *dir_path);

typedef struct world_tri_s {
    float v[3][3];        /* CCW outward trace / geometry positions */
    float uv[3][2];       /* UV0 coordinates */
    float n[3][3];        /* per-corner normal */
    uint32_t contents;    /* DF_BCM_CONTENTS_* (0 if render-only) */
    int emit_render;      /* 1 = include in .bmodel, 0 = tool/clip/caulk/nodraw */
    char material[128];   /* material/texture name */
} world_tri_t;

typedef struct world_box_s {
    float b[6]; /* xmin, ymin, zmin, xmax, ymax, zmax */
    uint16_t slot;
} world_box_t;

typedef struct world_scene_s {
    world_tri_t *tris;
    size_t tri_count;
    size_t tri_cap;

    df_world_portal_t *portals;
    size_t portal_count;
    size_t portal_cap;

    world_box_t *flight_boxes;
    size_t flight_count;
    size_t flight_cap;

    df_world_sound_zone_t *sound_zones;
    size_t sound_zone_count;
    size_t sound_zone_cap;

    df_world_light_t *lights;
    size_t light_count;
    size_t light_cap;

    float bounds[6];
    int has_bounds;
} world_scene_t;

void world_scene_init(world_scene_t *s);
void world_scene_free(world_scene_t *s);
void world_classify_material(const char *mat_name, int *out_emit_render,
                             uint32_t *out_contents, int *out_is_flight, int *out_is_portal);
int  world_scene_add_tri(world_scene_t *s, const world_tri_t *tri);
int  world_scene_add_portal(world_scene_t *s, const df_world_portal_t *p);
int  world_scene_add_flight(world_scene_t *s, const float bounds[6]);
int  world_scene_add_zone(world_scene_t *s, const df_world_sound_zone_t *z);
int  world_scene_add_light(world_scene_t *s, const df_world_light_t *l);
void world_scene_compute_bounds(world_scene_t *s);

/* Parsers */
int world_parse_map_file(const char *path, world_scene_t *scene, df_diag_list_t *diags);
int world_parse_mesh_file(const char *path, world_scene_t *scene, df_diag_list_t *diags);

/* Portal snapping & doorway aperture cutting */
int world_snap_and_cut_portals(world_scene_t *scene, int snap_512x256, df_diag_list_t *diags);

/* Sub-compilers */
int world_compile_bcm8(const world_tri_t *tris, size_t tri_count, int floor_only,
                       w_buf_t *out_bcm, df_diag_list_t *diags);
int world_compile_flight_bcm8(const float bounds[6], w_buf_t *out_bcm, df_diag_list_t *diags);

int world_compile_aas2_class(int cls_index, const float room_bounds[6],
                             const df_world_portal_t *portals, size_t portal_count,
                             const world_tri_t *tris, size_t tri_count,
                             w_buf_t *out_aas, df_diag_list_t *diags);

int world_compile_sbsp(const float room_bounds[6],
                       const df_world_sound_zone_t *zones, size_t zone_count,
                       w_buf_t *out_sbsp, df_diag_list_t *diags);

int world_emit_bmodels_and_decls(const world_scene_t *scene, const char *out_dir,
                                 const char *module_name, const char *salt,
                                 size_t world_bcm_bytes, df_diag_list_t *diags);

int light_bake_ambientsh_scene(const float bounds[6], int grid_x, int grid_y, int grid_z,
                               const float ambient_rgb[3],
                               const df_world_light_t *lights, size_t light_count,
                               w_buf_t *out_sh, df_diag_list_t *diags);

#ifdef __cplusplus
}
#endif

#endif /* DF_WORLD_INTERNAL_H */
