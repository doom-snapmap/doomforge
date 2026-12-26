/* df_shaders.h -- HLSL SM5 translation and D3DCompile interface for all 7 DOOM 2016
 * platform .rp shader families, skybox DeGamma, 20-sphere living wounds, and debug passes.
 */
#ifndef DF_SHADERS_H
#define DF_SHADERS_H

#include "../core/df_core.h"
#include <stddef.h>
#include <stdint.h>

#ifdef __cplusplus
extern "C" {
#endif

typedef enum df_prog_family_e {
    DF_PROG_LAYERED = 0,
    DF_PROG_PARTICLE = 1,
    DF_PROG_HAIR = 2,
    DF_PROG_RIBBON = 3,
    DF_PROG_MODELFRAMES = 4,
    DF_PROG_SOFTSURFACE = 5,
    DF_PROG_REFRACTION = 6,
    DF_PROG_SKYBOX_DEGAMMA = 7,
    DF_PROG_FAMILY_COUNT = 8
} df_prog_family_t;

typedef enum df_view_debug_mode_e {
    DF_VIEW_LIT_PBR = 0,
    DF_VIEW_ALPHA_BACKFACE_HAZARD = 1,
    DF_VIEW_EMISSIVE_HDR = 2,
    DF_VIEW_COLLISION_BCM8 = 3,
    DF_VIEW_NAV_AAS2 = 4,
    DF_VIEW_WIREFRAME_UV = 5
} df_view_debug_mode_t;

/* 16-byte aligned per-frame cbuffer (register b0) */
typedef struct df_hlsl_frame_cb_s {
    float view_proj[16];
    float view_mat[16];
    float inv_view_proj[16];
    float camera_pos_time[4];   /* xyz = world eye, w = time_s */
    float sun_dir_intensity[4]; /* xyz = normalized sun dir, w = sun intensity */
    float sun_color_ambient[4]; /* rgb = sun color, w = ambient sky scale */
    float debug_params[4];      /* x = df_view_debug_mode_t, y = exposure, z = show_wounds, w = pad */
} df_hlsl_frame_cb_t;

/* 16-byte aligned per-surface/material cbuffer (register b1) */
typedef struct df_hlsl_surface_cb_s {
    float model_mat[16];
    float base_color_tint[4];   /* rgba albedo multiplier */
    float emissive_color2[4];   /* rgb = color2 emissive multiplier, w = emissive_power */
    float pbr_params[4];        /* x = smoothness_scale, y = spec_scale, z = alphatest_ref, w = alpha_mode (0=opaque,1=cutout,2=blend) */
    float surface_flags[4];     /* x = twosided, y = has_alpha_tex_hazard, z = bcm_contents_mask, w = skybox_degamma */
    float flipbook_refract[4];  /* x = frame_cols, y = frame_rows, z = frame_idx, w = refract_ior */
    float wound_spheres[20][4]; /* xyz = model-space wound center (A..T), w = radius (<=0 inactive) */
    float wound_ellipsoids[3][4];/* xyz = inv radii, w = active flag */
} df_hlsl_surface_cb_t;

/* Standard 64-byte vertex layout matching DOOM 2016 static/skinned/particle streams */
typedef struct df_render_vertex_s {
    float pos[3];
    float normal[3];
    float tangent[4]; /* xyz + handedness w */
    float uv0[2];
    float uv1[2];
    uint8_t color[4];
    uint8_t joints[4];
    uint8_t weights[4];
} df_render_vertex_t;

typedef struct df_compiled_shader_s {
    unsigned char *vs_bytecode;
    size_t vs_len;
    unsigned char *ps_bytecode;
    size_t ps_len;
} df_compiled_shader_t;

void df_compiled_shader_free(df_compiled_shader_t *sh);

/* Generate pure-ASCII HLSL SM5 source for the requested DOOM 2016 .rp family and debug mode. */
int df_shader_build_hlsl(df_prog_family_t family, df_view_debug_mode_t debug_mode,
                         int skinned, char **out_hlsl_source, df_diag_list_t *diags);

/* Compile VS (vs_5_0) and PS (ps_5_0) bytecode in-memory via D3DCompile (d3dcompiler_47.dll). */
int df_shader_compile_sm5(df_prog_family_t family, df_view_debug_mode_t debug_mode,
                          int skinned, df_compiled_shader_t *out_shader, df_diag_list_t *diags);

const char *df_shader_family_name(df_prog_family_t family);

#ifdef __cplusplus
}
#endif

#endif /* DF_SHADERS_H */
