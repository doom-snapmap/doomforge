/* importers_main.cpp -- Top-level C entry points for Doomforge clean-room local
 * cross-game archive importers (stock2016, eternal, darkages, doom3, codwaw).
 */
#define _CRT_SECURE_NO_WARNINGS
#define WIN32_LEAN_AND_MEAN
#include <windows.h>

#include "imp_internal.h"

#include <cstdlib>
#include <cstring>

static const char *resolve_game_root(const char *game_kind, const char *explicit_root,
                                     const df_detected_games_t *detected)
{
    if (explicit_root && explicit_root[0]) return explicit_root;
    if (!detected || !game_kind) return "";
    if (_stricmp(game_kind, "stock2016") == 0) return detected->doom2016_root;
    if (_stricmp(game_kind, "eternal") == 0)   return detected->eternal_root;
    if (_stricmp(game_kind, "darkages") == 0)  return detected->darkages_root;
    if (_stricmp(game_kind, "doom3") == 0)     return detected->doom3_root;
    if (_stricmp(game_kind, "codwaw") == 0)    return detected->codwaw_root;
    return "";
}

extern "C" int df_import_list_assets(df_core_ctx_t *core, const char *game_kind,
                                     const char *source_root, const char *filter,
                                     char **out_json, df_diag_list_t *diags)
{
    if (out_json) *out_json = NULL;
    if (!game_kind || !game_kind[0]) {
        df_diag_add(diags, 0, DF_SEV_ERROR, "DF_IMPORT_BAD_GAME_KIND", "", 0,
                    "df_import_list_assets requires a valid game_kind (stock2016, eternal, darkages, doom3, codwaw).");
        return 0;
    }

    df_detected_games_t detected;
    memset(&detected, 0, sizeof(detected));
    if (!source_root || !source_root[0]) {
        df_import_detect_installs(&detected);
    }
    const char *root = resolve_game_root(game_kind, source_root, &detected);

    if (_stricmp(game_kind, "stock2016") == 0) {
        return imp_list_stock2016(core, root, filter, out_json, diags);
    }
    if (_stricmp(game_kind, "eternal") == 0) {
        return imp_list_eternal(root, filter, out_json, diags);
    }
    if (_stricmp(game_kind, "darkages") == 0) {
        return imp_list_darkages(root, filter, out_json, diags);
    }
    if (_stricmp(game_kind, "doom3") == 0) {
        return imp_list_doom3(root, filter, out_json, diags);
    }
    if (_stricmp(game_kind, "codwaw") == 0) {
        return imp_list_codwaw(root, filter, out_json, diags);
    }

    df_diag_add(diags, 0, DF_SEV_ERROR, "DF_IMPORT_UNKNOWN_GAME_KIND", game_kind, 0,
                "Unknown game_kind (expected stock2016, eternal, darkages, doom3, or codwaw).");
    return 0;
}

extern "C" int df_import_asset(df_core_ctx_t *core, const df_import_req_t *req,
                               df_import_report_t *out_report, df_diag_list_t *diags)
{
    df_import_report_t local_rep;
    memset(&local_rep, 0, sizeof(local_rep));
    df_import_report_t *rep = out_report ? out_report : &local_rep;
    memset(rep, 0, sizeof(*rep));

    LARGE_INTEGER qpc_freq, qpc_t0, qpc_t1;
    QueryPerformanceFrequency(&qpc_freq);
    QueryPerformanceCounter(&qpc_t0);

    if (!req || !req->game_kind || !req->game_kind[0] ||
        !req->asset_spec || !req->asset_spec[0] ||
        !req->into_mod_dir || !req->into_mod_dir[0]) {
        df_diag_add(diags, 0, DF_SEV_ERROR, "DF_IMPORT_INVALID_REQ", "", 0,
                    "df_import_asset requires non-empty game_kind, asset_spec, and into_mod_dir.");
        return 0;
    }

    df_detected_games_t detected;
    memset(&detected, 0, sizeof(detected));
    if (!req->source_root || !req->source_root[0]) {
        df_import_detect_installs(&detected);
    }
    const char *root = resolve_game_root(req->game_kind, req->source_root, &detected);

    int ok = 0;
    if (_stricmp(req->game_kind, "stock2016") == 0) {
        ok = imp_import_stock2016(core, req, root, rep, diags);
    } else if (_stricmp(req->game_kind, "eternal") == 0) {
        ok = imp_import_eternal(req, root, rep, diags);
    } else if (_stricmp(req->game_kind, "darkages") == 0) {
        ok = imp_import_darkages(req, root, rep, diags);
    } else if (_stricmp(req->game_kind, "doom3") == 0) {
        ok = imp_import_doom3(req, root, rep, diags);
    } else if (_stricmp(req->game_kind, "codwaw") == 0) {
        ok = imp_import_codwaw(req, root, rep, diags);
    } else {
        df_diag_add(diags, 0, DF_SEV_ERROR, "DF_IMPORT_UNKNOWN_GAME_KIND", req->game_kind, 0,
                    "Unknown game_kind (expected stock2016, eternal, darkages, doom3, or codwaw).");
        ok = 0;
    }

    QueryPerformanceCounter(&qpc_t1);
    rep->elapsed_ms = (double)(qpc_t1.QuadPart - qpc_t0.QuadPart) * 1000.0 / (double)qpc_freq.QuadPart;
    rep->ok = ok ? 1 : 0;
    return rep->ok;
}

extern "C" int df_import_list_ui_catalog(df_core_ctx_t *core, const char *game_kind,
                                         const char *source_root, const char *ui_category,
                                         const char *filter, char **out_json, df_diag_list_t *diags)
{
    if (out_json) *out_json = NULL;
    if (!game_kind || !game_kind[0]) {
        df_diag_add(diags, 0, DF_SEV_ERROR, "DF_IMPORT_BAD_GAME_KIND", "", 0,
                    "df_import_list_ui_catalog requires game_kind (eternal, doom3, darkages, stock2016, or raw_swf).");
        return 0;
    }

    df_detected_games_t detected;
    memset(&detected, 0, sizeof(detected));
    if ((!source_root || !source_root[0]) && _stricmp(game_kind, "raw_swf") != 0) {
        df_import_detect_installs(&detected);
    }
    const char *root = resolve_game_root(game_kind, source_root, &detected);
    return imp_list_ui_catalog_impl(core, game_kind, root, ui_category, filter, out_json, diags);
}

extern "C" int df_import_ui_element(df_core_ctx_t *core, const df_import_ui_req_t *req,
                                    df_import_ui_report_t *out_report, df_diag_list_t *diags)
{
    df_import_ui_report_t local_rep;
    memset(&local_rep, 0, sizeof(local_rep));
    df_import_ui_report_t *rep = out_report ? out_report : &local_rep;
    memset(rep, 0, sizeof(*rep));

    if (!req || !req->game_kind || !req->game_kind[0] ||
        !req->asset_id || !req->asset_id[0] ||
        !req->into_mod_dir || !req->into_mod_dir[0]) {
        df_diag_add(diags, 0, DF_SEV_ERROR, "DF_IMPORT_UI_INVALID_REQ", "", 0,
                    "df_import_ui_element requires non-empty game_kind, asset_id, and into_mod_dir.");
        return 0;
    }

    df_detected_games_t detected;
    memset(&detected, 0, sizeof(detected));
    if ((!req->source_root || !req->source_root[0]) && _stricmp(req->game_kind, "raw_swf") != 0) {
        df_import_detect_installs(&detected);
    }
    const char *root = resolve_game_root(req->game_kind, req->source_root, &detected);
    int ok = imp_import_ui_element_impl(core, req, root, rep, NULL, diags);
    rep->ok = ok ? 1 : 0;
    return rep->ok;
}
