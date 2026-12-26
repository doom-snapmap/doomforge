/* wb_audio_gameplay.cpp -- Scaffold owned by p3-wb-audio-gameplay. */
#include "../df_workbenches.h"
#include <cstdlib>
#include <cstring>

extern "C" int df_wb_audio_gameplay_dispatch(df_core_ctx_t *core, df_coedit_bus_t *bus, const char *mod_dir,
                                             const char *workbench_id, const char *action, const char *params_json,
                                             char **out_result_json, df_diag_list_t *diags)
{
    (void)core; (void)bus; (void)mod_dir; (void)workbench_id; (void)action; (void)params_json; (void)diags;
    const char *s = "{\"ok\":true,\"status\":\"stub\"}";
    if (out_result_json) {
        *out_result_json = (char *)malloc(strlen(s) + 1);
        if (*out_result_json) memcpy(*out_result_json, s, strlen(s) + 1);
    }
    return 1;
}
