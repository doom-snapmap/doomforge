/* df_light_ext.h -- Hybrid Path-Traced + Intel OpenImageDenoise (OIDN) / Joint A-Trous SVGF
 * World Light, 3-Basis Directional RNM, UV1 Lightmap, BC6H Specular Probe, Raytraced 9-Band
 * .ambientsh, and 256/819/1024 Frustum Shadow-Slice Auditor Contracts (Phase 4).
 * Pure 7-bit ASCII.
 */
#ifndef DF_LIGHT_EXT_H
#define DF_LIGHT_EXT_H

#include "../df_cook.h"
#include "../world/df_world_ext.h"

#ifdef __cplusplus
extern "C" {
#endif

typedef enum df_light_mobility_e {
    DF_LIGHT_MOB_STATIC                = 0, /* 100% baked into RNM/UV1/ambientsh/probes; 0 runtime entities or slices */
    DF_LIGHT_MOB_STATIONARY_UNSHADOWED = 1, /* Baked static shadows + bounce GI; unshadowed runtime specular light (0 slices) */
    DF_LIGHT_MOB_STATIONARY_SHADOWED   = 2, /* Baked indirect GI; runtime shadow-casting spot (1 slice) or point (6 slices) */
    DF_LIGHT_MOB_DYNAMIC               = 3  /* Scripted/flicker runtime-only light; excluded from static bake */
} df_light_mobility_t;

typedef enum df_light_shape_e {
    DF_LIGHT_SHAPE_POINT = 0, /* 6 shadow slices when shadowed */
    DF_LIGHT_SHAPE_SPOT  = 1, /* 1 shadow slice when shadowed  */
    DF_LIGHT_SHAPE_SUN   = 2, /* Directional sun light         */
    DF_LIGHT_SHAPE_SKY   = 3  /* Hemisphere / cubemap sky fill */
} df_light_shape_t;

typedef struct df_authored_light_s {
    char name[64];
    df_light_shape_t shape;
    df_light_mobility_t mobility;
    float pos[3];
    float dir[3];          /* Normalized forward direction for spot / sun */
    float color_rgb[3];    /* Linear HDR color * intensity */
    float radius;          /* Falloff radius in DOOM units */
    float spot_outer_deg;  /* Full cone angle in degrees for spot (default 75) */
    float spot_inner_deg;  /* Inner cone angle in degrees for spot (default 45) */
    int cast_shadows;      /* Non-zero if runtime shadow-casting requested */
} df_authored_light_t;

typedef struct df_shadow_audit_report_s {
    int ok;
    uint32_t total_authored_lights;
    uint32_t runtime_entity_lights;      /* Excludes DF_LIGHT_MOB_STATIC */
    uint32_t shadow_casting_lights;
    uint32_t total_shadow_slices;        /* 6 * shadowed_point + 1 * shadowed_spot */
    uint32_t worst_frustum_slices;       /* Max simultaneously visible slices across room viewpoints */
    uint32_t recommended_max_slices;     /* 160 safe target (256 retail default, 819 GL ext, 1024 VK ext) */
    int exceeds_safe_160;
    int exceeds_default_256;
    int exceeds_gl_819;
    int exceeds_vk_1024;
    int offending_light_index;           /* Highest-cost visible point light for 1-click auto-fix, or -1 */
} df_shadow_audit_report_t;

/* Audit worst-case camera frustum shadow-slice usage across room bounds / walk viewpoints. */
int df_audit_shadow_frustums(const float room_bounds[6],
                             const df_authored_light_t *lights, size_t light_count,
                             df_shadow_audit_report_t *out_report, df_diag_list_t *diags);

/* Denoise a W x H float32 RGB HDR image using Intel OpenImageDenoise (OpenImageDenoise.dll
 * loaded dynamically when available) or deterministic multi-pass Joint Albedo+Normal A-Trous
 * Wavelet (SVGF) fallback when OIDN DLL is absent. Sets *out_used_oidn = 1 when OIDN ran. */
int df_denoise_hdr_oidn_or_svgf(int width, int height,
                                const float *noisy_hdr_rgb,
                                const float *albedo_rgb,      /* optional W*H*3 [0..1] */
                                const float *world_norm_xyz,  /* optional W*H*3 [-1..1] */
                                int prefer_oidn,
                                float *out_denoised_rgb,
                                int *out_used_oidn,
                                df_diag_list_t *diags);

typedef struct df_light_probe_spec_s {
    char stem[64];
    float origin[3];
    float influence_radius;
} df_light_probe_spec_t;

typedef struct df_bake_world_light_req_s {
    const char *bmodel_in_path;       /* Source room .bmodel to raytrace and stamp 3-basis RNM vertices */
    const char *bmodel_out_path;      /* Output .bmodel with 3-basis RNM encoded in 0x1C, 0x28, 0x2C (may alias in_path) */
    const char *out_ambientsh_path;   /* Optional raytraced 9-band .ambientsh output path */
    const char *out_lightmap_bimage;  /* Optional UV1 denoised HDR/BC6H or sRGB BC7 lightmap+AO .bimage */
    const char *out_probes_dir;       /* Optional maps/<mod>/lightprobes/ output dir for 128x128x6 BC6H cubemaps */
    const df_authored_light_t *lights;
    size_t light_count;
    const df_light_probe_spec_t *probes;
    size_t probe_count;
    float ambient_sky_rgb[3];
    int samples_per_element;          /* Monte Carlo rays per vertex/texel/probe (default 32) */
    int bounce_count;                 /* Indirect GI bounces (1..3, default 2) */
    int lightmap_resolution;          /* UV1 lightmap square size when out_lightmap_bimage != NULL (default 256) */
    int subdivide_shadow_edges;       /* Adaptive triangle split along high-gradient shadow boundaries */
    int prefer_oidn;                  /* 1 = use OpenImageDenoise.dll if available, fallback to SVGF */
} df_bake_world_light_req_t;

typedef struct df_bake_world_light_report_s {
    int ok;
    int used_oidn;
    uint32_t vertices_baked;
    uint32_t rnm_directional_vertices;
    uint32_t ambientsh_samples;
    uint32_t probes_baked;
    int lightmap_baked;
    double elapsed_ms;
    df_shadow_audit_report_t shadow_audit;
} df_bake_world_light_report_t;

/* Execute hybrid multi-bounce path-traced + OIDN/SVGF world light baking across a room .bmodel:
 * 1. Stamps backward-compatible 3-basis tangent-space RNM into 48-byte .bmodel vertices:
 *    - bytes 0x1C..0x1F (in_Color):  encode_hdr_rgba8(Basis0_RGB) -> vofi_TexCoord8
 *    - bytes 0x28..0x2B (tail[0..3]):encode_hdr_rgba8(Basis1_RGB) -> vofi_TexCoord9
 *    - bytes 0x2C..0x2F (tail[4..7]):encode_hdr_rgba8(Basis2_RGB) -> vofi_TexCoord10
 * 2. Bakes raytraced + LOS-smoothed 9-band .ambientsh (0x21155702).
 * 3. Renders scene-occluded 128x128x6 7-mip GGX-convolved BC6H UF16 lightprobe .bimage cubemaps.
 * 4. Optionally bakes OIDN/SVGF-denoised UV1 lightmap + micro-AO .bimage. */
int df_bake_world_lighting(const df_bake_world_light_req_t *req,
                           df_bake_world_light_report_t *out_report,
                           df_diag_list_t *diags);

/* Encode/decode helper for DOOM 2016 world_irradiance RGBA8 HDR: linear_rgb = (rgb/255)^2 * ((a/255)*2)^2. */
void df_encode_irradiance_rgba8(const float linear_rgb[3], uint8_t out_rgba[4]);
void df_decode_irradiance_rgba8(const uint8_t rgba[4], float out_linear_rgb[3]);

#ifdef __cplusplus
}
#endif

#endif /* DF_LIGHT_EXT_H */
