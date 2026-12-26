/* wb_weapons_skins.cpp -- C-ABI JSON RPC dispatcher for the Doomforge 1P/3P
 * Custom Weapon Workbench ("weapons") and 91-Joint Multiplayer/Co-op Player
 * Skin Workbench ("skins"). Pure 7-bit ASCII.
 */
#include "wbwpn_internal.h"

extern "C" int df_wb_weapons_skins_dispatch(df_core_ctx_t *core, df_coedit_bus_t *bus, const char *mod_dir,
                                            const char *workbench_id, const char *action, const char *params_json,
                                            char **out_result_json, df_diag_list_t *diags)
{
    if (out_result_json) *out_result_json = nullptr;

    wbwpn::JVal params;
    std::string jerr;
    if (!wbwpn::json_parse(params_json, params, &jerr) || !params.is_obj()) {
        df_diag_add(diags, 0, DF_SEV_ERROR, "WBWPN_BAD_JSON", "", 0,
                    jerr.empty() ? "params_json must be a valid JSON object." : jerr.c_str());
        if (out_result_json) {
            wbwpn::JVal err = wbwpn::JVal::make_obj();
            err.set("ok", wbwpn::JVal::make_bool(false));
            err.set("error", wbwpn::JVal::make_str(jerr.empty() ? "invalid params_json" : jerr));
            *out_result_json = wbwpn::json_to_malloc(err, false);
        }
        return 0;
    }

    std::string wb = wbwpn::to_lower_ascii(workbench_id ? workbench_id : "weapons");
    std::string act = wbwpn::to_lower_ascii(action ? action : "");
    bool is_skin_wb = (wb == "skins" || wb == "skin" || wb == "player_skins" || act.compare(0, 5, "skin_") == 0);

    /* Strip optional "skin_" prefix when normalizing skin actions */
    std::string norm_act = act;
    if (norm_act.compare(0, 5, "skin_") == 0) {
        norm_act.erase(0, 5);
    }

    wbwpn::JVal res = wbwpn::JVal::make_obj();
    int rc = 0;

    /* Weapon Workbench actions */
    if (act == "list_weapons" || (!is_skin_wb && (act == "list" || act.empty()))) {
        rc = wbwpn::action_list_weapons(mod_dir, params, res, diags);
    } else if (act == "inspect_weapon" || (!is_skin_wb && act == "inspect")) {
        rc = wbwpn::action_inspect_weapon(mod_dir, params, res, diags);
    } else if (act == "save_weapon_recipe" || (!is_skin_wb && act == "save_recipe")) {
        rc = wbwpn::action_save_weapon_recipe(bus, mod_dir, params, res, diags);
    } else if (act == "solve_ads_sight" || act == "solve_ads") {
        rc = wbwpn::action_solve_ads_sight(core, bus, mod_dir, params, res, diags);
    } else if (act == "solve_barrel_pitch" || act == "solve_pitch" || act == "solve_equip_pitch") {
        rc = wbwpn::action_solve_barrel_pitch(core, bus, mod_dir, params, res, diags);
    } else if (act == "cook_weapon" || (!is_skin_wb && act == "cook")) {
        rc = wbwpn::action_cook_weapon(core, bus, mod_dir, params, res, diags);
    }
    /* 91-Joint MP/Co-op Player Skin Workbench actions */
    else if (act == "list_skins" || (is_skin_wb && (norm_act == "list" || norm_act.empty()))) {
        rc = wbwpn::action_list_skins(mod_dir, params, res, diags);
    } else if (act == "inspect_skin" || (is_skin_wb && norm_act == "inspect")) {
        rc = wbwpn::action_inspect_skin(mod_dir, params, res, diags);
    } else if (act == "save_skin_recipe" || (is_skin_wb && norm_act == "save_recipe")) {
        rc = wbwpn::action_save_skin_recipe(bus, mod_dir, params, res, diags);
    } else if (act == "remap_skin_joints" || (is_skin_wb && (norm_act == "remap_joints" || norm_act == "remap"))) {
        rc = wbwpn::action_remap_skin_joints(bus, mod_dir, params, res, diags);
    } else if (act == "cook_skin" || (is_skin_wb && norm_act == "cook")) {
        rc = wbwpn::action_cook_skin(core, bus, mod_dir, params, res, diags);
    } else {
        std::string msg = "Unknown weapons/skins workbench action: '" + act + "'";
        df_diag_add(diags, 0, DF_SEV_ERROR, "WBWPN_UNKNOWN_ACTION", "", 0, msg.c_str());
        res.set("ok", wbwpn::JVal::make_bool(false));
        res.set("error", wbwpn::JVal::make_str(msg));
        rc = 0;
    }

    if (!rc && !res.has("ok")) {
        res.set("ok", wbwpn::JVal::make_bool(false));
        if (diags && diags->count > 0 && diags->items[diags->count - 1].message) {
            res.set("error", wbwpn::JVal::make_cstr(diags->items[diags->count - 1].message));
        }
    }

    if (out_result_json) {
        *out_result_json = wbwpn::json_to_malloc(res, false);
    }
    return rc;
}
