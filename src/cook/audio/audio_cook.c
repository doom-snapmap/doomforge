/* audio_cook.c -- Phase 0 stub; owned by p1-codecs-world-audio-swf in Phase 1. */
#include "../df_cook.h"

int df_cook_wem(const df_cook_audio_req_t *req, df_diag_list_t *diags)
{
    df_diag_add(diags, 0, DF_SEV_ERROR, "DF_NOT_IMPLEMENTED",
                req ? req->input_path : "", 0, "Wwise .wem compiler stub (Phase 1 lane p1-codecs-world-audio-swf).");
    return 0;
}

int df_cook_soundbank(const df_cook_bnk_req_t *req, df_diag_list_t *diags)
{
    df_diag_add(diags, 0, DF_SEV_ERROR, "DF_NOT_IMPLEMENTED",
                req ? req->out_bnk_path : "", 0, "Wwise v113 .bnk compiler stub (Phase 1 lane p1-codecs-world-audio-swf).");
    return 0;
}
