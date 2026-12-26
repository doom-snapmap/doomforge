/* image_cook.c -- Phase 0 stub; owned by p1-codecs-mesh-img in Phase 1. */
#include "../df_cook.h"

int df_cook_image(const df_cook_image_req_t *req, df_diag_list_t *diags)
{
    df_diag_add(diags, 0, DF_SEV_ERROR, "DF_NOT_IMPLEMENTED",
                req ? req->input_path : "", 0, "Image BIM v7 compiler stub (Phase 1 lane p1-codecs-mesh-img).");
    return 0;
}

int df_cook_vt_family(const df_cook_vt_req_t *req, df_diag_list_t *diags)
{
    df_diag_add(diags, 0, DF_SEV_ERROR, "DF_NOT_IMPLEMENTED",
                req ? req->out_mega2_path : "", 0, "MEGA2 VT family compiler stub (Phase 1 lane p1-codecs-mesh-img).");
    return 0;
}
