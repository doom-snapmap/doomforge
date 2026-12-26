/* df_world_ext.h -- Extended native DOOM 2016 world/room (.map CSG + OBJ/FBX/GLB ->
 * multi-mask BCM8, 8-class AAS2 v3.29, multi-zone SND v11 .sbsp, .bmodel + module .decl,
 * and 9-band .ambientsh) contracts and structural verifiers.
 */
#ifndef DF_WORLD_EXT_H
#define DF_WORLD_EXT_H

#include "../df_cook.h"

#ifdef __cplusplus
extern "C" {
#endif

/* DOOM 2016 (build 13954591) BCM8 collision content masks. */
#define DF_BCM_CONTENTS_SOLID        0x00000001u
#define DF_BCM_CONTENTS_PLAYERCLIP   0x00000008u
#define DF_BCM_CONTENTS_MONSTERCLIP  0x00000010u
#define DF_BCM_CONTENTS_ACTORCLIP    0x00000018u /* PLAYERCLIP | MONSTERCLIP (shoot-through) */
#define DF_BCM_CONTENTS_TRIGGER      0x00004000u /* flight volume brush */
#define DF_BCM_FORBIDDEN_MASK        0x00009400u /* AI | CORPSE | PLAYER (refused by PrecacheModuleCollision) */
#define DF_BCM_MAX_SCRATCH_BYTES     928u        /* 0x3A0 visited-primitive bitset ceiling */
#define DF_BCM_MAX_EDGES             16384u      /* 0x4000 14-bit edge index ceiling */

/* Canonical 8-entry DOOM 2016 AAS class table (VK 0x1435eefb0 / GL 0x143636d20, F-804). */
typedef enum df_aas_class_e {
    DF_AAS_MONSTER16   = 0, /* .baas_monster16  */
    DF_AAS_MONSTER24   = 1, /* .baas_monster24  */
    DF_AAS_BOTPLAYER   = 2, /* .baas_botplayer  */
    DF_AAS_MONSTER48   = 3, /* .baas_monster48  */
    DF_AAS_MONSTER96   = 4, /* .baas_monster96  */
    DF_AAS_MONSTER128  = 5, /* .baas_monster128 */
    DF_AAS_MONSTER256  = 6, /* .baas_monster256 */
    DF_AAS_PLAYER      = 7, /* .baas_player     */
    DF_AAS_CLASS_COUNT = 8
} df_aas_class_t;

/* Native AAS2 travel flags (build 13954591). */
#define DF_AAS_TFL_WALK         32u
#define DF_AAS_TFL_WALKOFFLEDGE 64u

typedef struct df_world_portal_s {
    float bounds[6]; /* xmin, ymin, zmin, xmax, ymax, zmax */
    float clear_width;
} df_world_portal_t;

typedef struct df_world_sound_zone_s {
    float bounds[6]; /* xmin, ymin, zmin, xmax, ymax, zmax */
    uint16_t environment_slot;
} df_world_sound_zone_t;

typedef struct df_world_light_s {
    int kind;        /* 0 = point, 1 = sun, 2 = sky */
    float pos_or_dir[3];
    float color_rgb[3];
    float radius;
} df_world_light_t;

typedef struct df_cook_world_ext_req_s {
    df_cook_world_req_t base;
    const char *salt; /* 8-char Rule-46 mod salt (defaults to "modworld" if NULL) */
    const df_world_portal_t *portals;
    size_t portal_count;
    const df_world_sound_zone_t *sound_zones;
    size_t sound_zone_count;
    const df_world_light_t *lights;
    size_t light_count;
    float ambient_rgb[3];
    int has_ambient_override;
} df_cook_world_ext_req_t;

typedef struct df_bcm_info_s {
    uint32_t model_mask;
    uint32_t outer_node_count;
    uint32_t area_count;
    uint32_t total_polygons;
    uint32_t solid_polygons;
    uint32_t actorclip_polygons;
    uint32_t monsterclip_polygons;
    uint32_t trigger_brushes;
    uint32_t max_area_scratch_bytes;
    uint32_t max_area_edges;
    float bounds[6];
} df_bcm_info_t;

typedef struct df_aas_info_s {
    char class_name[65];
    float hull_radius;
    float hull_height;
    uint32_t plane_count;
    uint32_t vertex_count;
    uint32_t edge_count;
    uint32_t reach_count;
    uint32_t walk_reach_count;
    uint32_t ledge_drop_reach_count;
    uint32_t area_count;
    uint32_t node_count;
    uint32_t cluster_count;
    uint32_t tree_count;
} df_aas_info_t;

typedef struct df_sbsp_info_s {
    uint32_t plane_count;
    uint32_t vertex_count;
    uint32_t portal_face_count;
    uint32_t area_count;
    uint32_t node_count;
    uint32_t environment_count;
} df_sbsp_info_t;

typedef struct df_ambientsh_info_s {
    uint32_t magic;
    uint32_t node_count;
    uint32_t sample_count;
    uint32_t max_dag_depth;
    int has_nonzero_irradiance;
} df_ambientsh_info_t;

const char *df_aas_class_name(int cls_index);
const char *df_aas_class_extension(int cls_index);
void df_aas_class_hull(int cls_index, float *out_radius, float *out_height);

int df_cook_world_ex(const df_cook_world_ext_req_t *req, df_diag_list_t *diags);

/* Offline binary validators & structural inspectors for cooked world/light artifacts. */
int df_validate_bcm8_bytes(const uint8_t *bytes, size_t len, df_bcm_info_t *out_info, df_diag_list_t *diags);
int df_validate_bcm8_file(const char *path, df_bcm_info_t *out_info, df_diag_list_t *diags);

int df_validate_aas2_bytes(const uint8_t *bytes, size_t len, df_aas_info_t *out_info, df_diag_list_t *diags);
int df_validate_aas2_file(const char *path, df_aas_info_t *out_info, df_diag_list_t *diags);

int df_validate_sbsp_bytes(const uint8_t *bytes, size_t len, df_sbsp_info_t *out_info, df_diag_list_t *diags);
int df_validate_sbsp_file(const char *path, df_sbsp_info_t *out_info, df_diag_list_t *diags);

int df_validate_ambientsh_bytes(const uint8_t *bytes, size_t len, df_ambientsh_info_t *out_info, df_diag_list_t *diags);
int df_validate_ambientsh_file(const char *path, df_ambientsh_info_t *out_info, df_diag_list_t *diags);

#ifdef __cplusplus
}
#endif

#endif /* DF_WORLD_EXT_H */
