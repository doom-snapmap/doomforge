/* wb_worlddoc.cpp -- Phase 4 Lane 1 (p4-wb-worlddoc):
 * 6-Stage Non-Destructive WorldDoc Blueprint Room Workbench, Interactive 0x01/0x18
 * Shoot-Through Collision Painter & Ballistic Raycast Probe, 8-Class AAS2 Traversal Linker,
 * Volumetric Fog Environment Stage, and Un-Swapped 12-Counter SnapMap 5-Meter Budget
 * Profiler & 1-Click Auto-Optimizer (`workbench_id == "world"` / `"worlddoc"`).
 * Pure 7-bit ASCII.
 */
#define _CRT_SECURE_NO_WARNINGS
#define NOMINMAX
#define WIN32_LEAN_AND_MEAN
#include <windows.h>

#include "wbwd_internal.h"

#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <string>

namespace {

int finish_json_response(const wbwd::JsonVal &payload, int ok, char **out_result_json)
{
    if (out_result_json) {
        std::string s = wbwd::json_stringify(payload, false);
        *out_result_json = static_cast<char *>(std::malloc(s.size() + 1u));
        if (*out_result_json) {
            std::memcpy(*out_result_json, s.c_str(), s.size() + 1u);
        }
    }
    return ok;
}

bool run_single_stage(df_core_ctx_t *core, df_coedit_bus_t *bus, const char *mod_dir,
                      const std::string &salt, wbwd::WorldDocRecipe &recipe,
                      int stage_num, wbwd::JsonVal &out_stage_res, df_diag_list_t *diags)
{
    switch (stage_num) {
        case 1: return wbwd::wbwd_run_stage_1_geometry(core, bus, mod_dir, salt, recipe, out_stage_res, diags);
        case 2: return wbwd::wbwd_run_stage_2_portals(core, bus, mod_dir, salt, recipe, out_stage_res, diags);
        case 3: return wbwd::wbwd_run_stage_3_collision(core, bus, mod_dir, salt, recipe, out_stage_res, diags);
        case 4: return wbwd::wbwd_run_stage_4_navigation(core, bus, mod_dir, salt, recipe, out_stage_res, diags);
        case 5: return wbwd::wbwd_run_stage_5_acoustics(core, bus, mod_dir, salt, recipe, out_stage_res, diags);
        case 6: return wbwd::wbwd_run_stage_6_lighting(core, bus, mod_dir, salt, recipe, out_stage_res, diags);
        default:
            df_diag_add(diags, 0, DF_SEV_ERROR, "WBWD_INVALID_STAGE", "", 0,
                        "WorldDoc stage index must be in 1..6.");
            return false;
    }
}

} /* namespace */

extern "C" int df_wb_worlddoc_dispatch(df_core_ctx_t *core, df_coedit_bus_t *bus, const char *mod_dir,
                                       const char *workbench_id, const char *action, const char *params_json,
                                       char **out_result_json, df_diag_list_t *diags)
{
    if (out_result_json) *out_result_json = nullptr;

    if (!mod_dir || !mod_dir[0]) {
        df_diag_add(diags, 0, DF_SEV_ERROR, "WBWD_NO_MOD_DIR", "", 0, "WorldDoc dispatch requires mod_dir.");
        wbwd::JsonVal err = wbwd::JsonVal::make_obj();
        err.set("ok", wbwd::JsonVal::make_bool(false));
        err.set("error", wbwd::JsonVal::make_str("Missing mod_dir"));
        return finish_json_response(err, 0, out_result_json);
    }

    std::string act = (action && action[0]) ? action : "list_rooms";
    wbwd::JsonVal params;
    if (params_json && params_json[0]) {
        if (!wbwd::json_parse(params_json, params)) {
            df_diag_add(diags, 0, DF_SEV_ERROR, "WBWD_BAD_PARAMS_JSON", "", 0, "Malformed params_json in WorldDoc dispatch.");
            wbwd::JsonVal err = wbwd::JsonVal::make_obj();
            err.set("ok", wbwd::JsonVal::make_bool(false));
            err.set("error", wbwd::JsonVal::make_str("Malformed params_json"));
            return finish_json_response(err, 0, out_result_json);
        }
    } else {
        params = wbwd::JsonVal::make_obj();
    }

    std::string salt;
    if (!wbwd::wbwd_ensure_mod_scaffold(mod_dir, salt, diags)) {
        wbwd::JsonVal err = wbwd::JsonVal::make_obj();
        err.set("ok", wbwd::JsonVal::make_bool(false));
        err.set("error", wbwd::JsonVal::make_str("Failed to initialize .studio/ or mod.json scaffold"));
        return finish_json_response(err, 0, out_result_json);
    }

    /* 1. list_rooms / status */
    if (act == "list_rooms" || act == "status") {
        wbwd::JsonVal res = wbwd::JsonVal::make_obj();
        res.set("ok", wbwd::JsonVal::make_bool(true));
        res.set("workbench", wbwd::JsonVal::make_str(workbench_id ? workbench_id : "world"));
        res.set("action", wbwd::JsonVal::make_str(act));
        res.set("salt", wbwd::JsonVal::make_str(salt));
        res.set("rooms", wbwd::wbwd_list_rooms_json(mod_dir));
        return finish_json_response(res, 1, out_result_json);
    }

    /* Resolve target room name */
    std::string room_name = params.str_or("room_name", params.str_or("module_name", "").c_str());
    if (room_name.empty()) {
        if (const wbwd::JsonVal *rec = params.get("recipe"); rec && rec->is_obj()) {
            room_name = rec->str_or("room_name");
        }
    }
    if (room_name.empty()) {
        wbwd::JsonVal existing = wbwd::wbwd_list_rooms_json(mod_dir);
        if (existing.is_arr() && !existing.arr.empty()) {
            room_name = existing.arr[0].str_or("room_name", "custom_room");
        } else {
            room_name = "custom_room";
        }
    }

    wbwd::WorldDocRecipe recipe;
    wbwd::wbwd_load_or_init_recipe(mod_dir, room_name, &params, recipe, diags);

    /* 2. inspect_room / save_recipe */
    if (act == "inspect_room" || act == "get_recipe" || act == "save_recipe") {
        if (act == "save_recipe" || params.get("recipe") || params.get("surface_rules") ||
            params.get("portals") || params.get("traversal_links") || params.get("fog_env")) {
            if (!wbwd::wbwd_save_recipe_transactional(bus, mod_dir, recipe, diags)) {
                wbwd::JsonVal err = wbwd::JsonVal::make_obj();
                err.set("ok", wbwd::JsonVal::make_bool(false));
                err.set("error", wbwd::JsonVal::make_str("Failed to save room recipe"));
                return finish_json_response(err, 0, out_result_json);
            }
        }
        wbwd::JsonVal budget;
        wbwd::wbwd_analyze_budget(core, mod_dir, salt, recipe, budget, diags);

        wbwd::JsonVal res = wbwd::JsonVal::make_obj();
        res.set("ok", wbwd::JsonVal::make_bool(true));
        res.set("action", wbwd::JsonVal::make_str(act));
        res.set("room_name", wbwd::JsonVal::make_str(recipe.room_name));
        res.set("recipe_path", wbwd::JsonVal::make_str(wbwd::wbwd_recipe_rel_path(recipe.room_name)));
        res.set("recipe", wbwd::wbwd_recipe_to_json(recipe));
        res.set("budget", std::move(budget));
        return finish_json_response(res, 1, out_result_json);
    }

    /* 3. Per-stage execution: run_stage or direct stage_geometry..stage_lighting */
    int direct_stage = wbwd::wbwd_parse_stage_index(&params, act.c_str());
    if (act == "run_stage" || (direct_stage >= 1 && direct_stage <= 6 && act != "clear_stage")) {
        int st = (act == "run_stage") ? wbwd::wbwd_parse_stage_index(&params, nullptr) : direct_stage;
        wbwd::JsonVal stage_res;
        if (!run_single_stage(core, bus, mod_dir, salt, recipe, st, stage_res, diags)) {
            wbwd::JsonVal err = wbwd::JsonVal::make_obj();
            err.set("ok", wbwd::JsonVal::make_bool(false));
            err.set("action", wbwd::JsonVal::make_str(act));
            err.set("stage", wbwd::JsonVal::make_num(st));
            return finish_json_response(err, 0, out_result_json);
        }
        wbwd::JsonVal res = wbwd::JsonVal::make_obj();
        res.set("ok", wbwd::JsonVal::make_bool(true));
        res.set("action", wbwd::JsonVal::make_str(act));
        res.set("room_name", wbwd::JsonVal::make_str(recipe.room_name));
        res.set("recipe_path", wbwd::JsonVal::make_str(wbwd::wbwd_recipe_rel_path(recipe.room_name)));
        res.set("result", std::move(stage_res));
        return finish_json_response(res, 1, out_result_json);
    }

    /* 4. clear_stage */
    if (act == "clear_stage") {
        int st = wbwd::wbwd_parse_stage_index(&params, nullptr);
        wbwd::JsonVal clr_res;
        if (!wbwd::wbwd_clear_stage(bus, mod_dir, recipe, st, clr_res, diags)) {
            wbwd::JsonVal err = wbwd::JsonVal::make_obj();
            err.set("ok", wbwd::JsonVal::make_bool(false));
            err.set("action", wbwd::JsonVal::make_str(act));
            return finish_json_response(err, 0, out_result_json);
        }
        wbwd::JsonVal res = wbwd::JsonVal::make_obj();
        res.set("ok", wbwd::JsonVal::make_bool(true));
        res.set("action", wbwd::JsonVal::make_str(act));
        res.set("room_name", wbwd::JsonVal::make_str(recipe.room_name));
        res.set("result", std::move(clr_res));
        return finish_json_response(res, 1, out_result_json);
    }

    /* 5. Full 6-stage cook_room */
    if (act == "cook_room" || act == "build_all") {
        wbwd::JsonVal stages_arr = wbwd::JsonVal::make_arr();
        for (int st = 1; st <= 6; ++st) {
            wbwd::JsonVal sr;
            if (!run_single_stage(core, bus, mod_dir, salt, recipe, st, sr, diags)) {
                wbwd::JsonVal err = wbwd::JsonVal::make_obj();
                err.set("ok", wbwd::JsonVal::make_bool(false));
                err.set("action", wbwd::JsonVal::make_str(act));
                err.set("failed_stage", wbwd::JsonVal::make_num(st));
                err.set("completed_stages", std::move(stages_arr));
                return finish_json_response(err, 0, out_result_json);
            }
            stages_arr.push(std::move(sr));
        }
        wbwd::JsonVal budget;
        wbwd::wbwd_analyze_budget(core, mod_dir, salt, recipe, budget, diags);

        wbwd::JsonVal res = wbwd::JsonVal::make_obj();
        res.set("ok", wbwd::JsonVal::make_bool(true));
        res.set("action", wbwd::JsonVal::make_str(act));
        res.set("room_name", wbwd::JsonVal::make_str(recipe.room_name));
        res.set("recipe_path", wbwd::JsonVal::make_str(wbwd::wbwd_recipe_rel_path(recipe.room_name)));
        res.set("stages", std::move(stages_arr));
        res.set("budget", std::move(budget));
        return finish_json_response(res, 1, out_result_json);
    }

    /* 6. probe_raycast */
    if (act == "probe_raycast") {
        float s_xyz[3] = { 0.0f, 0.0f, 64.0f };
        float e_xyz[3] = { 256.0f, 0.0f, 64.0f };
        if (const wbwd::JsonVal *sa = params.get("start_xyz"); sa && sa->is_arr() && sa->arr.size() >= 3u) {
            for (int k = 0; k < 3; ++k) s_xyz[k] = static_cast<float>(sa->arr[k].num);
        }
        if (const wbwd::JsonVal *ea = params.get("end_xyz"); ea && ea->is_arr() && ea->arr.size() >= 3u) {
            for (int k = 0; k < 3; ++k) e_xyz[k] = static_cast<float>(ea->arr[k].num);
        }
        wbwd::JsonVal probe_res;
        if (!wbwd::wbwd_probe_raycast(core, bus, mod_dir, salt, recipe, s_xyz, e_xyz, probe_res, diags)) {
            wbwd::JsonVal err = wbwd::JsonVal::make_obj();
            err.set("ok", wbwd::JsonVal::make_bool(false));
            err.set("action", wbwd::JsonVal::make_str(act));
            return finish_json_response(err, 0, out_result_json);
        }
        /* Flatten probe fields onto top-level response as well as `result` for direct caller convenience */
        wbwd::JsonVal res = wbwd::JsonVal::make_obj();
        res.set("ok", wbwd::JsonVal::make_bool(true));
        res.set("action", wbwd::JsonVal::make_str(act));
        res.set("room_name", wbwd::JsonVal::make_str(recipe.room_name));
        for (const auto &kv : probe_res.obj) {
            res.set(kv.first, kv.second);
        }
        res.set("result", std::move(probe_res));
        return finish_json_response(res, 1, out_result_json);
    }

    /* 7. analyze_budget */
    if (act == "analyze_budget") {
        wbwd::JsonVal budget_res;
        if (!wbwd::wbwd_analyze_budget(core, mod_dir, salt, recipe, budget_res, diags)) {
            wbwd::JsonVal err = wbwd::JsonVal::make_obj();
            err.set("ok", wbwd::JsonVal::make_bool(false));
            err.set("action", wbwd::JsonVal::make_str(act));
            return finish_json_response(err, 0, out_result_json);
        }
        wbwd::JsonVal res = wbwd::JsonVal::make_obj();
        res.set("ok", wbwd::JsonVal::make_bool(true));
        res.set("action", wbwd::JsonVal::make_str(act));
        for (const auto &kv : budget_res.obj) {
            res.set(kv.first, kv.second);
        }
        return finish_json_response(res, 1, out_result_json);
    }

    /* 8. auto_optimize_budget */
    if (act == "auto_optimize_budget") {
        wbwd::JsonVal opt_res;
        if (!wbwd::wbwd_auto_optimize_budget(core, bus, mod_dir, salt, recipe, opt_res, diags)) {
            wbwd::JsonVal err = wbwd::JsonVal::make_obj();
            err.set("ok", wbwd::JsonVal::make_bool(false));
            err.set("action", wbwd::JsonVal::make_str(act));
            return finish_json_response(err, 0, out_result_json);
        }
        wbwd::JsonVal res = wbwd::JsonVal::make_obj();
        res.set("ok", wbwd::JsonVal::make_bool(true));
        res.set("action", wbwd::JsonVal::make_str(act));
        for (const auto &kv : opt_res.obj) {
            res.set(kv.first, kv.second);
        }
        return finish_json_response(res, 1, out_result_json);
    }

    df_diag_add(diags, 0, DF_SEV_ERROR, "WBWD_UNKNOWN_ACTION", "", 0,
                ("Unknown WorldDoc action: " + act).c_str());
    wbwd::JsonVal err = wbwd::JsonVal::make_obj();
    err.set("ok", wbwd::JsonVal::make_bool(false));
    err.set("error", wbwd::JsonVal::make_str("Unknown WorldDoc action: " + act));
    return finish_json_response(err, 0, out_result_json);
}
