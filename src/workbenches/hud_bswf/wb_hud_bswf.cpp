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
        if (ok && params.bool_or("bootstrap", false)) {
            df_diag_list_t sub_d{};
            df_diag_list_init(&sub_d);
            wbhud::JVal empty_p = wbhud::JVal::make_obj();

            wbhud::JVal nat_res = wbhud::JVal::make_obj();
            if (wbhud::action_list_native_bindings(mod_dir, empty_p, nat_res, &sub_d)) {
                const wbhud::JVal *binds = nat_res.get("bindings");
                if (binds && binds->is_arr()) {
                    if (!binds->arr.empty() && binds->arr[0].is_obj()) {
                        wbhud::JVal ip = wbhud::JVal::make_obj();
                        ip.set("name", wbhud::JVal::make_str(binds->arr[0].str_or("name", "")));
                        wbhud::JVal irec = wbhud::JVal::make_obj();
                        if (wbhud::action_inspect_native_binding(mod_dir, ip, irec, &sub_d)) {
                            const wbhud::JVal *rc = irec.get("recipe");
                            if (rc && rc->is_obj()) res.set("first_native_recipe", *rc);
                        }
                    }
                    res.set("native_bindings", *binds);
                }
            }

            wbhud::JVal mui_res = wbhud::JVal::make_obj();
            if (wbhud::action_list_mod_ui_elements(mod_dir, empty_p, mui_res, &sub_d)) {
                res.set("mod_ui", std::move(mui_res));
            }

            wbhud::JVal src_res = wbhud::JVal::make_obj();
            if (wbhud::action_detect_ui_sources(empty_p, src_res, &sub_d)) {
                const wbhud::JVal *srcs = src_res.get("sources");
                if (srcs && srcs->is_arr()) res.set("sources", *srcs);
            }

            std::string def_rt = res.str_or("default_route", params.str_or("tab", "hud").c_str());
            if (def_rt == "import" || params.str_or("tab", "") == "import") {
                wbhud::JVal bp = wbhud::JVal::make_obj();
                bp.set("game", wbhud::JVal::make_cstr("eternal"));
                wbhud::JVal cat_res = wbhud::JVal::make_obj();
                if (wbhud::action_browse_imported_ui(core, bp, cat_res, &sub_d)) {
                    res.set("import_catalog", std::move(cat_res));
                }
            }
            df_diag_list_free(&sub_d);
        }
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
    }
    /* 4. Route 2: DOOM 2016 Native Default HUD Bindings (weapons, playable demons, equipment) */
    else if (_stricmp(action, "list_native_bindings") == 0) {
        ok = wbhud::action_list_native_bindings(mod_dir, params, res, diags);
    } else if (_stricmp(action, "inspect_native_binding") == 0) {
        ok = wbhud::action_inspect_native_binding(mod_dir, params, res, diags);
    } else if (_stricmp(action, "save_native_binding") == 0) {
        ok = wbhud::action_save_native_binding(bus, mod_dir, params, res, diags);
    } else if (_stricmp(action, "cook_native_hud") == 0) {
        ok = wbhud::action_cook_native_hud(core, bus, mod_dir, params, res, diags);
    }
    /* 5. Route 3: Cross-Game Imported UI Browser (DOOM Eternal, DOOM 3, Dark Ages, Raw SWF) */
    else if (_stricmp(action, "detect_ui_sources") == 0) {
        ok = wbhud::action_detect_ui_sources(params, res, diags);
    } else if (_stricmp(action, "browse_imported_ui") == 0) {
        ok = wbhud::action_browse_imported_ui(core, params, res, diags);
    } else if (_stricmp(action, "import_ui_element") == 0) {
        ok = wbhud::action_import_ui_element(core, mod_dir, params, res, diags);
    } else if (_stricmp(action, "list_mod_ui_elements") == 0) {
        ok = wbhud::action_list_mod_ui_elements(mod_dir, params, res, diags);
    } else if (_stricmp(action, "ping") == 0 || _stricmp(action, "capabilities") == 0) {
        res.set("ok", wbhud::JVal::make_bool(true));
        res.set("workbench", wbhud::JVal::make_cstr(workbench_id ? workbench_id : "hud"));
        wbhud::JVal acts = wbhud::JVal::make_arr();
        static const char *const kAllActions[] = {
            "bake_idf_font", "inspect_idf_font", "list_idf_fonts",
            "list_huds", "inspect_hud", "save_hud_recipe", "evaluate_hud_layout", "cook_hud",
            "list_native_bindings", "inspect_native_binding", "save_native_binding", "cook_native_hud",
            "detect_ui_sources", "browse_imported_ui", "import_ui_element", "list_mod_ui_elements",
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
