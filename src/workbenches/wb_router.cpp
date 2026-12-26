/* wb_router.cpp -- Routes df_wb_dispatch across the 6 isolated workbench domains plus Phase 8 Frontier & Deep Tune. */
#include "df_workbenches.h"
#include "df_deep_tune.h"
#include "../frontier/df_frontier.h"
#include <cstdlib>
#include <cstring>

extern "C" int df_wb_dispatch(df_core_ctx_t *core, df_coedit_bus_t *bus, const char *mod_dir,
                              const char *workbench_id, const char *action, const char *params_json,
                              char **out_result_json, df_diag_list_t *diags)
{
    if (out_result_json) *out_result_json = nullptr;
    if (!workbench_id || !workbench_id[0]) {
        df_diag_add(diags, 0, DF_SEV_ERROR, "DF_WB_INVALID_ID", "", 0, "Missing workbench_id.");
        return 0;
    }
    if (_stricmp(workbench_id, "frontier") == 0) {
        char *js = df_frontier_dispatch_json(core, mod_dir, "", action, params_json, diags);
        if (out_result_json) *out_result_json = js;
        else std::free(js);
        return (diags && diags->error_count > 0) ? 0 : 1;
    }
    if (_stricmp(workbench_id, "deep_tune") == 0 || _stricmp(workbench_id, "tune") == 0 ||
        _stricmp(workbench_id, "material_mixer") == 0 || _stricmp(workbench_id, "choreographer") == 0 ||
        _stricmp(workbench_id, "skin_matrix") == 0) {
        return df_deep_tune_dispatch_json(core, bus, mod_dir, workbench_id, action, params_json, out_result_json, diags);
    }
    if (_stricmp(workbench_id, "material") == 0 || _stricmp(workbench_id, "fx") == 0) {
        return df_wb_material_fx_dispatch(core, bus, mod_dir, workbench_id, action, params_json, out_result_json, diags);
    }
    if (_stricmp(workbench_id, "md6") == 0 || _stricmp(workbench_id, "actors") == 0) {
        return df_wb_md6_actors_dispatch(core, bus, mod_dir, workbench_id, action, params_json, out_result_json, diags);
    }
    if (_stricmp(workbench_id, "weapons") == 0 || _stricmp(workbench_id, "skins") == 0) {
        return df_wb_weapons_skins_dispatch(core, bus, mod_dir, workbench_id, action, params_json, out_result_json, diags);
    }
    if (_stricmp(workbench_id, "audio") == 0 || _stricmp(workbench_id, "gameplay") == 0) {
        return df_wb_audio_gameplay_dispatch(core, bus, mod_dir, workbench_id, action, params_json, out_result_json, diags);
    }
    if (_stricmp(workbench_id, "world") == 0 || _stricmp(workbench_id, "worlddoc") == 0) {
        return df_wb_worlddoc_dispatch(core, bus, mod_dir, workbench_id, action, params_json, out_result_json, diags);
    }
    if (_stricmp(workbench_id, "hud") == 0 || _stricmp(workbench_id, "bswf") == 0) {
        return df_wb_hud_bswf_dispatch(core, bus, mod_dir, workbench_id, action, params_json, out_result_json, diags);
    }
    df_diag_add(diags, 0, DF_SEV_ERROR, "DF_WB_UNKNOWN_ID", workbench_id, 0, "Unknown workbench_id.");
    return 0;
}
