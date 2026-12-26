/* swf_cook.c -- C entry points for DOOM 2016 BSW v23 (.bswf) + FMT_DXT5 (.bimage)
 * compilation and lossless .ui.json decompilation.
 */
#include "../df_cook.h"

int swf_bsw23_cook_impl(const df_cook_swf_req_t *req, df_diag_list_t *diags);
int swf_bsw23_decompile_impl(const char *bswf_path, const char *out_ui_json_path, df_diag_list_t *diags);

int df_cook_swf(const df_cook_swf_req_t *req, df_diag_list_t *diags)
{
    return swf_bsw23_cook_impl(req, diags);
}

int df_decompile_swf(const char *bswf_path, const char *out_ui_json_path, df_diag_list_t *diags)
{
    return swf_bsw23_decompile_impl(bswf_path, out_ui_json_path, diags);
}
