/* render_sheet.cpp -- Phase 2 scaffold; owned by p2-render-sheet. */
#include "df_render.h"
#include <string.h>

int df_render_init(df_render_ctx_t *rctx, int prefer_warp, df_diag_list_t *diags)
{
    (void)diags;
    if (!rctx) return 0;
    memset(rctx, 0, sizeof(*rctx));
    rctx->using_warp = prefer_warp ? 1 : 0;
    rctx->initialized = 1;
    return 1;
}

void df_render_shutdown(df_render_ctx_t *rctx)
{
    if (!rctx) return;
    memset(rctx, 0, sizeof(*rctx));
}

int df_render_sheet(df_core_ctx_t *core, const df_render_sheet_req_t *req,
                    df_render_sheet_report_t *out_report, df_diag_list_t *diags)
{
    (void)core;
    if (out_report) memset(out_report, 0, sizeof(*out_report));
    df_diag_add(diags, 0, DF_SEV_ERROR, "DF_RENDER_STUB",
                req && req->mod_dir ? req->mod_dir : "", 0,
                "D3D11/WARP render-sheet engine pending p2-render-sheet.");
    return 0;
}

int df_bake_icon(df_core_ctx_t *core, const df_bake_icon_req_t *req,
                 df_bake_icon_report_t *out_report, df_diag_list_t *diags)
{
    (void)core;
    if (out_report) memset(out_report, 0, sizeof(*out_report));
    df_diag_add(diags, 0, DF_SEV_ERROR, "DF_BAKE_ICON_STUB",
                req && req->mod_dir ? req->mod_dir : "", 0,
                "Dual-backdrop exact-alpha bake-icon pending p2-render-sheet.");
    return 0;
}

int df_render_viewport_rgba(df_render_ctx_t *rctx, df_core_ctx_t *core,
                            const char *mod_dir, const char *target_asset,
                            const df_viewport_camera_t *cam,
                            int width, int height, uint8_t *out_rgba, df_diag_list_t *diags)
{
    (void)rctx; (void)core; (void)mod_dir; (void)target_asset; (void)cam; (void)diags;
    if (out_rgba && width > 0 && height > 0) {
        memset(out_rgba, 0, (size_t)width * (size_t)height * 4u);
    }
    return 1;
}
