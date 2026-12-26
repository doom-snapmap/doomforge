/* wb_material_fx.cpp -- Top-level dispatcher for Material/VT & FX/Vector-Field Workbenches.
 * Owned by p3-wb-material-fx. Pure 7-bit ASCII.
 */
#include "wbmf_internal.h"

#include <cstring>

extern "C" int df_wb_material_fx_dispatch(df_core_ctx_t *core, df_coedit_bus_t *bus, const char *mod_dir,
                                          const char *workbench_id, const char *action, const char *params_json,
                                          char **out_result_json, df_diag_list_t *diags)
{
    if (out_result_json) *out_result_json = nullptr;

    if (!workbench_id || !workbench_id[0] || !action || !action[0]) {
        return wbmf::fail_response(diags, "DF_WBMF_INVALID_ARGS", "",
                                   "Missing workbench_id or action in df_wb_material_fx_dispatch.",
                                   out_result_json);
    }
    if (!mod_dir || !mod_dir[0]) {
        return wbmf::fail_response(diags, "DF_WBMF_NO_MOD_DIR", "",
                                   "Open a mod project folder first.",
                                   out_result_json);
    }

    wbmf::JsonVal params = wbmf::JsonVal::make_obj();
    if (params_json && params_json[0]) {
        std::string perr;
        if (!wbmf::parse_json(std::string(params_json), params, &perr)) {
            return wbmf::fail_response(diags, "DF_WBMF_BAD_JSON", "",
                                       "Malformed params_json: " + perr,
                                       out_result_json);
        }
        if (params.kind != wbmf::J_OBJ) {
            return wbmf::fail_response(diags, "DF_WBMF_BAD_PARAMS", "",
                                       "params_json must be a JSON object.",
                                       out_result_json);
        }
    }

    std::string wb = wbmf::to_lower_ascii(wbmf::trim_ascii(workbench_id));
    std::string act = wbmf::to_lower_ascii(wbmf::trim_ascii(action));
    std::string dir(mod_dir);

    if (wb == "material") {
        return wbmf::dispatch_material_workbench(core, bus, dir, act, params, out_result_json, diags);
    }
    if (wb == "fx") {
        return wbmf::dispatch_fx_workbench(core, bus, dir, act, params, out_result_json, diags);
    }

    return wbmf::fail_response(diags, "DF_WBMF_UNKNOWN_WORKBENCH", "",
                               "Unsupported workbench_id '" + wb + "' in df_wb_material_fx_dispatch.",
                               out_result_json);
}
