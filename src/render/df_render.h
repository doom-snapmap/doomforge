/* df_render.h -- Swapchainless D3D11 + WARP offscreen renderer, 15-80 ms render-sheet
 * visual/geometric oracle (--assert across all 6 historical fault classes), interactive
 * viewport frame rasterizer, and dual-backdrop exact-alpha bake-icon.
 */
#ifndef DF_RENDER_H
#define DF_RENDER_H

#include "../core/df_core.h"
#include "df_shaders.h"

#ifdef __cplusplus
extern "C" {
#endif

typedef enum df_sheet_preset_e {
    DF_SHEET_AUTO = 0,
    DF_SHEET_ENEMY = 1,
    DF_SHEET_WEAPON = 2,
    DF_SHEET_MODULE = 3,
    DF_SHEET_PROP = 4,
    DF_SHEET_HUD = 5
} df_sheet_preset_t;

typedef struct df_render_ctx_s {
    int initialized;
    int using_warp;
    char adapter_name[128];
    void *internal_state; /* opaque D3D11 device/context/cache */
} df_render_ctx_t;

int df_render_init(df_render_ctx_t *rctx, int prefer_warp, df_diag_list_t *diags);
void df_render_shutdown(df_render_ctx_t *rctx);

typedef struct df_render_sheet_req_s {
    const char *mod_dir;
    const char *target_name; /* optional specific entity/weapon/module/material */
    df_sheet_preset_t preset;
    df_view_debug_mode_t debug_mode;
    const char *out_png_path;
    const char *out_json_path; /* optional sidecar telemetry file */
    int run_assertions;        /* --assert: fail & emit diagnostics on visual/geometric faults */
    int prefer_warp;           /* force D3D_DRIVER_TYPE_WARP software rasterizer */
    int tile_width;            /* default 320 */
    int tile_height;           /* default 240 */
} df_render_sheet_req_t;

typedef struct df_render_sheet_report_s {
    int passed;
    int using_warp;
    int tile_count;
    int atlas_width;
    int atlas_height;
    int assertions_checked;
    int anomaly_count;
    double elapsed_ms;
    /* Telemetry summary across tiles */
    double non_bg_coverage_pct;
    double black_alpha_card_border_pct;
    double max_emissive_luminance;
    double first_fire_muzzle_pitch_deg;
    double editor_aabb_fill_ratio;
    int fx_at_feet_detected;
    int solid_grate_ballistic_blocked;
    char out_png_path[1024];
} df_render_sheet_report_t;

int df_render_sheet(df_core_ctx_t *core, const df_render_sheet_req_t *req,
                    df_render_sheet_report_t *out_report, df_diag_list_t *diags);

typedef struct df_bake_icon_req_s {
    const char *mod_dir;
    const char *target_name;
    const char *out_png_path;
    const char *out_bimage_path; /* optional FMT_DXT5 GUI .bimage */
    int size_px;                 /* default 256 */
    int prefer_warp;
} df_bake_icon_req_t;

typedef struct df_bake_icon_report_s {
    int ok;
    int size_px;
    double alpha_coverage_pct;
    double elapsed_ms;
    char out_png_path[1024];
    char out_bimage_path[1024];
} df_bake_icon_report_t;

int df_bake_icon(df_core_ctx_t *core, const df_bake_icon_req_t *req,
                 df_bake_icon_report_t *out_report, df_diag_list_t *diags);

/* Interactive single-viewport RGBA8 frame render used by the Desktop IDE Shell. */
typedef struct df_viewport_camera_s {
    float eye[3];
    float target[3];
    float fov_y_deg;
    df_view_debug_mode_t debug_mode;
    float time_s;
} df_viewport_camera_t;

int df_render_viewport_rgba(df_render_ctx_t *rctx, df_core_ctx_t *core,
                            const char *mod_dir, const char *target_asset,
                            const df_viewport_camera_t *cam,
                            int width, int height, uint8_t *out_rgba, df_diag_list_t *diags);

#ifdef __cplusplus
}
#endif

#endif /* DF_RENDER_H */
