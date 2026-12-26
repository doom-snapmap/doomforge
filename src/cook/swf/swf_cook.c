/* swf_cook.c -- Phase 0 stub; owned by p1-codecs-world-audio-swf in Phase 1. */
#include "../df_cook.h"

int df_cook_swf(const df_cook_swf_req_t *req, df_diag_list_t *diags)
{
    df_diag_add(diags, 0, DF_SEV_ERROR, "DF_NOT_IMPLEMENTED",
                req ? req->input_ui_json_path : "", 0, "BSW v23 .bswf compiler stub (Phase 1 lane p1-codecs-world-audio-swf).");
    return 0;
}

int df_decompile_swf(const char *bswf_path, const char *out_ui_json_path, df_diag_list_t *diags)
{
    (void)out_ui_json_path;
    df_diag_add(diags, 0, DF_SEV_ERROR, "DF_NOT_IMPLEMENTED",
                bswf_path ? bswf_path : "", 0, "BSW v23 .bswf decompiler stub (Phase 1 lane p1-codecs-world-audio-swf).");
    return 0;
}
