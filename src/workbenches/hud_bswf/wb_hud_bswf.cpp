/* wb_hud_bswf.cpp -- JSON RPC dispatcher for Phase 4 Lane 3 (`p4-wb-hud-bswfc`):
 *  - Visor HUD & Reticle Workbench (`workbench_id == "hud"` / `"bswf"`):
 *      list_huds, inspect_hud, save_hud_recipe, evaluate_hud_layout, cook_hud
 *  - stb_truetype DOOM 2016 `13954591` `"idf+"` Distance-Field Font Baker:
 *      list_idf_fonts, bake_idf_font, inspect_idf_font
 *  - `bswfc` (`BSW v23` / `0x42535717`) Diegetic 3D `idGuiEntity` Terminal & Arcade GUI:
 *      list_guis, inspect_gui, save_gui_recipe, cook_gui_terminal, decompile_bswf
 * Owned by Phase 4 Lane 3 (p4-wb-hud-bswfc). Pure 7-bit ASCII.
 */
#include "wbhud_internal.h"
#include <cstring>

extern "C" int df_wb_hud_bswf_dispatch(df_core_ctx_t *core, df_coedit_bus_t *bus, const char *mod_dir,
                                       const char *workbench_id, const char *action, const char *params_json,
                                       char **out_result_json, df_diag_list_t *diags)
{
    if (out_result_json) *out_result_json = nullptr;
    if (!action || !action[0]) {
        df_diag_add(diags, 0, DF_SEV_ERROR, "WBHUD_MISSING_ACTION",
                    workbench_id ? workbench_id : "hud", 0,
                    "Missing action name in df_wb_hud_bswf_dispatch.");
        return 0;
    }

    wbhud::JVal params;
    std::string parse_err;
    if (!wbhud::json_parse(params_json, params, &parse_err) || !params.is_obj()) {
        df_diag_add(diags, 0, DF_SEV_ERROR, "WBHUD_BAD_PARAMS_JSON",
                    action, 0,
                    parse_err.empty() ? "params_json must be a valid JSON object." : parse_err.c_str());
        return 0;
    }

    wbhud::JVal res = wbhud::JVal::make_obj();
    int ok = 0;

    /* 1. stb_truetype DOOM 2016 "idf+" Distance-Field Font Baker & Inspector */
    if (_stricmp(action, "bake_idf_font") == 0) {
        ok = wbhud::action_bake_idf_font(core, bus, mod_dir, params, res, diags);
    } else if (_stricmp(action, "inspect_idf_font") == 0) {
        ok = wbhud::action_inspect_idf_font(mod_dir, params, res, diags);
    } else if (_stricmp(action, "list_idf_fonts") == 0) {
        ok = wbhud::action_list_idf_fonts(mod_dir, params, res, diags);
    }
    /* 2. WYSIWYG 16:9 / 16:10 / 21:9 Praetor Visor HUD & Reticle Pipeline */
    else if (_stricmp(action, "list_huds") == 0) {
        ok = wbhud::action_list_huds(mod_dir, params, res, diags);
    } else if (_stricmp(action, "inspect_hud") == 0) {
        ok = wbhud::action_inspect_hud(mod_dir, params, res, diags);
    } else if (_stricmp(action, "save_hud_recipe") == 0) {
        ok = wbhud::action_save_hud_recipe(bus, mod_dir, params, res, diags);
    } else if (_stricmp(action, "evaluate_hud_layout") == 0) {
        ok = wbhud::action_evaluate_hud_layout(mod_dir, params, res, diags);
    } else if (_stricmp(action, "cook_hud") == 0) {
        ok = wbhud::action_cook_hud(core, bus, mod_dir, params, res, diags);
    }
    /* 3. bswfc (BSW v23) Diegetic 3D idGuiEntity Terminal & Arcade GUI Pipeline */
    else if (_stricmp(action, "list_guis") == 0) {
        ok = wbhud::action_list_guis(mod_dir, params, res, diags);
    } else if (_stricmp(action, "inspect_gui") == 0) {
        ok = wbhud::action_inspect_gui(mod_dir, params, res, diags);
    } else if (_stricmp(action, "save_gui_recipe") == 0) {
        ok = wbhud::action_save_gui_recipe(bus, mod_dir, params, res, diags);
    } else if (_stricmp(action, "cook_gui_terminal") == 0) {
        ok = wbhud::action_cook_gui_terminal(core, bus, mod_dir, params, res, diags);
    } else if (_stricmp(action, "decompile_bswf") == 0) {
        ok = wbhud::action_decompile_bswf(bus, mod_dir, params, res, diags);
    } else if (_stricmp(action, "ping") == 0 || _stricmp(action, "capabilities") == 0) {
        res.set("ok", wbhud::JVal::make_bool(true));
        res.set("workbench", wbhud::JVal::make_cstr(workbench_id ? workbench_id : "hud"));
        wbhud::JVal acts = wbhud::JVal::make_arr();
        static const char *const kAllActions[] = {
            "bake_idf_font", "inspect_idf_font", "list_idf_fonts",
            "list_huds", "inspect_hud", "save_hud_recipe", "evaluate_hud_layout", "cook_hud",
            "list_guis", "inspect_gui", "save_gui_recipe", "cook_gui_terminal", "decompile_bswf"
        };
        for (const char *a : kAllActions) acts.push(wbhud::JVal::make_cstr(a));
        res.set("actions", std::move(acts));
        ok = 1;
    } else {
        df_diag_add(diags, 0, DF_SEV_ERROR, "WBHUD_UNKNOWN_ACTION", action, 0,
                    "Unknown action requested on HUD & BSW v23 workbench.");
        return 0;
    }

    if (ok && out_result_json) {
        *out_result_json = wbhud::json_to_malloc(res, false);
        if (!*out_result_json) {
            df_diag_add(diags, 0, DF_SEV_ERROR, "WBHUD_OOM", action, 0,
                        "Out of memory serializing workbench JSON response.");
            return 0;
        }
    }
    return ok;
}
