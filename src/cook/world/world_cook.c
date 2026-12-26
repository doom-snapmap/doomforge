/* world_cook.c -- Phase 0 stub; owned by p1-codecs-world-audio-swf in Phase 1. */
#include "../df_cook.h"

int df_cook_world(const df_cook_world_req_t *req, df_diag_list_t *diags)
{
    df_diag_add(diags, 0, DF_SEV_ERROR, "DF_NOT_IMPLEMENTED",
                req ? req->input_path : "", 0, "World BCM8/AAS2/SBSP compiler stub (Phase 1 lane p1-codecs-world-audio-swf).");
    return 0;
}
