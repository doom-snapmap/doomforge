/* df_cook.h -- Unified native DOOM 2016 asset compiler contracts across
 * models/MD6, images/BIM/MEGA2 VT, world/BCM8/AAS2/SBSP, light/.ambientsh,
 * audio/Wwise v113 (.wem + .bnk), and Scaleform BSW v23 (.bswf + .bimage).
 */
#ifndef DF_COOK_H
#define DF_COOK_H

#include "../core/df_core.h"

#ifdef __cplusplus
extern "C" {
#endif

typedef enum df_model_kind_e {
    DF_MODEL_STATIC_BMODEL = 0,
    DF_MODEL_SKELETAL_MD6 = 1,
    DF_MODEL_ANIM_MD6 = 2,
    DF_MODEL_DISCRETE_DMODEL = 3,
    DF_MODEL_PARTICLE_PMODEL = 4,
    DF_MODEL_REBIND_MATERIALS = 5
} df_model_kind_t;

typedef struct df_cook_model_req_s {
    df_model_kind_t kind;
    const char *input_path;
    const char *output_path;
    const char *skeleton_path; /* optional .bmd6skl for anim/mesh */
    const char *material_path; /* default or rebound material path */
    float scale;               /* 1.0f default */
    int auto_uv_unwrap_uv1;    /* generate lightmap UV1 for room/static meshes */
} df_cook_model_req_t;

int df_cook_model(const df_cook_model_req_t *req, df_diag_list_t *diags);

typedef enum df_bimage_usage_e {
    DF_IMG_ALBEDO_SRGB = 0,
    DF_IMG_NORMAL_RG = 1,
    DF_IMG_SPECULAR_LINEAR = 2,
    DF_IMG_SMOOTHNESS_LINEAR = 3,
    DF_IMG_ROUGHNESS_TO_SMOOTHNESS = 4,
    DF_IMG_MASK_ALPHA = 5,
    DF_IMG_CUBEMAP_BC6H = 6,
    DF_IMG_UI_DXT5 = 7
} df_bimage_usage_t;

typedef struct df_cook_image_req_s {
    df_bimage_usage_t usage;
    const char *input_path;
    const char *output_path;
    int generate_mips;
    int preserve_alpha_coverage;
} df_cook_image_req_t;

typedef struct df_cook_vt_req_s {
    const char *albedo_path;
    const char *normal_path;
    const char *specular_path;
    const char *smoothness_path;
    int roughness_input;
    const char *material_logical_path;
    const char *out_vmtr_path;
    const char *out_mega2_path;
} df_cook_vt_req_t;

int df_cook_image(const df_cook_image_req_t *req, df_diag_list_t *diags);
int df_cook_vt_family(const df_cook_vt_req_t *req, df_diag_list_t *diags);

typedef struct df_cook_world_req_s {
    const char *input_path;    /* .glb/.fbx/.obj or TrenchBroom .map */
    const char *out_dir;       /* target module output directory */
    const char *module_name;   /* logical module stem */
    int snap_portals_512x256;  /* snap door portals to 512x256 grid */
    int bake_all_8_aas_classes;/* aas_monster16..256 + aas_player + aas_botplayer */
} df_cook_world_req_t;

int df_cook_world(const df_cook_world_req_t *req, df_diag_list_t *diags);

typedef struct df_cook_light_req_s {
    const char *world_dir;
    const char *out_ambientsh_path;
    int grid_x;
    int grid_y;
    int grid_z;
    float ambient_rgb[3];
} df_cook_light_req_t;

int df_cook_ambientsh(const df_cook_light_req_t *req, df_diag_list_t *diags);

typedef struct df_cook_audio_req_s {
    const char *input_path;   /* .wav, .ogg, .flac */
    const char *out_wem_path; /* Wwise v113 .wem */
    int use_pcm16;            /* 0 = 0x0002 4-bit IMA ADPCM (cbSize=6), 1 = 0x0001 PCM16 */
    int loop_enabled;
} df_cook_audio_req_t;

typedef struct df_cook_bnk_event_s {
    const char *event_name;
    const char *wem_path;
    uint32_t wem_short_id;
    float volume_db;
    float attenuation_max_dist;
} df_cook_bnk_event_t;

typedef struct df_cook_bnk_req_s {
    const char *bank_name;
    const char *out_bnk_path;
    const df_cook_bnk_event_t *events;
    size_t event_count;
    int embed_media_didx;
} df_cook_bnk_req_t;

int df_cook_wem(const df_cook_audio_req_t *req, df_diag_list_t *diags);
int df_cook_soundbank(const df_cook_bnk_req_t *req, df_diag_list_t *diags);

/* Scaleform BSW v23 (0x42535717) .bswf compiler/decompiler + mandatory FMT_DXT5 .bimage atlas. */
typedef struct df_cook_swf_req_s {
    const char *input_ui_json_path;
    const char *out_bswf_path;
    const char *out_atlas_bimage_path;
} df_cook_swf_req_t;

int df_cook_swf(const df_cook_swf_req_t *req, df_diag_list_t *diags);
int df_decompile_swf(const char *bswf_path, const char *out_ui_json_path, df_diag_list_t *diags);

#ifdef __cplusplus
}
#endif

#endif /* DF_COOK_H */
