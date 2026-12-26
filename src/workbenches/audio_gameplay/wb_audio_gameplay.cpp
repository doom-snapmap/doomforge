/* wb_audio_gameplay.cpp -- Zero-Wwise Audio, Dynamic Combat Music & Phoneme Lip-Sync
 * VO Workbench ("audio") AND Stock 263-Decl Minimal Diff, Friendly AI Companion /
 * Multi-Actor Scene Choreographer & .dfkit.json Prefab-Mod Kit Workbench ("gameplay").
 */
#include "wbaud_internal.h"

#include <cstdlib>
#include <cstring>
#include <string>

extern "C" int df_wb_audio_gameplay_dispatch(
    df_core_ctx_t *core, df_coedit_bus_t *bus, const char *mod_dir,
    const char *workbench_id, const char *action, const char *params_json,
    char **out_result_json, df_diag_list_t *diags)
{
    if (!out_result_json) return 0;
    *out_result_json = nullptr;

    if (!workbench_id || !action || !action[0]) {
        df_diag_add(diags, 0, DF_SEV_ERROR, "WB_BAD_DISPATCH_ARGS", "", 0,
                    "Workbench dispatch requires non-empty workbench_id and action.");
        return 0;
    }

    wbaud::JVal params;
    std::string parse_err;
    if (!wbaud::json_parse(params_json, params, &parse_err)) {
        df_diag_add(diags, 0, DF_SEV_ERROR, "WB_BAD_PARAMS_JSON", "", 0,
                    parse_err.empty() ? "Malformed params_json payload." : parse_err.c_str());
        return 0;
    }

    if (wbaud::iequals_ascii(workbench_id, "audio")) {
        if (wbaud::iequals_ascii(action, "normalize_clip")) {
            return wbaud::action_audio_normalize_clip(core, bus, mod_dir, params, out_result_json, diags);
        }
        if (wbaud::iequals_ascii(action, "cook_soundbank_recipe")) {
            return wbaud::action_audio_cook_soundbank_recipe(core, bus, mod_dir, params, out_result_json, diags);
        }
        if (wbaud::iequals_ascii(action, "cook_combat_music")) {
            return wbaud::action_audio_cook_combat_music(core, bus, mod_dir, params, out_result_json, diags);
        }
        if (wbaud::iequals_ascii(action, "bake_lipsync_vo")) {
            return wbaud::action_audio_bake_lipsync_vo(core, bus, mod_dir, params, out_result_json, diags);
        }
        if (wbaud::iequals_ascii(action, "list_recipes") || wbaud::iequals_ascii(action, "status")) {
            return wbaud::action_audio_list_recipes(core, mod_dir, params, out_result_json, diags);
        }
        df_diag_add(diags, 0, DF_SEV_ERROR, "WB_AUDIO_UNKNOWN_ACTION", action, 0,
                    "Unknown audio workbench action.");
        return 0;
    }

    if (wbaud::iequals_ascii(workbench_id, "gameplay")) {
        if (wbaud::iequals_ascii(action, "diff_stock_decl")) {
            return wbaud::action_gameplay_diff_stock_decl(core, mod_dir, params, out_result_json, diags);
        }
        if (wbaud::iequals_ascii(action, "save_decl_override")) {
            return wbaud::action_gameplay_save_decl_override(core, bus, mod_dir, params, out_result_json, diags);
        }
        if (wbaud::iequals_ascii(action, "cook_companion_scene")) {
            return wbaud::action_gameplay_cook_companion_scene(core, bus, mod_dir, params, out_result_json, diags);
        }
        if (wbaud::iequals_ascii(action, "export_prefab_kit")) {
            return wbaud::action_gameplay_export_prefab_kit(core, bus, mod_dir, params, out_result_json, diags);
        }
        if (wbaud::iequals_ascii(action, "import_prefab_kit")) {
            return wbaud::action_gameplay_import_prefab_kit(core, bus, mod_dir, params, out_result_json, diags);
        }
        if (wbaud::iequals_ascii(action, "list_stock_presets") ||
            wbaud::iequals_ascii(action, "list_presets") ||
            wbaud::iequals_ascii(action, "status")) {
            return wbaud::action_gameplay_list_presets(core, mod_dir, params, out_result_json, diags);
        }
        df_diag_add(diags, 0, DF_SEV_ERROR, "WB_GAMEPLAY_UNKNOWN_ACTION", action, 0,
                    "Unknown gameplay workbench action.");
        return 0;
    }

    df_diag_add(diags, 0, DF_SEV_ERROR, "WB_UNKNOWN_ID", workbench_id, 0,
                "df_wb_audio_gameplay_dispatch handles only 'audio' and 'gameplay'.");
    return 0;
}
