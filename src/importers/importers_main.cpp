/* importers_main.cpp -- Scaffold owned by p3-importers. */
#include "df_importers.h"
#include <cstdlib>
#include <cstring>

extern "C" void df_import_detect_installs(df_detected_games_t *out_games)
{
    if (!out_games) return;
    memset(out_games, 0, sizeof(*out_games));
    df_core_auto_detect_doom(out_games->doom2016_root, sizeof(out_games->doom2016_root));
}

extern "C" int df_import_list_assets(df_core_ctx_t *core, const char *game_kind,
                                     const char *source_root, const char *filter,
                                     char **out_json, df_diag_list_t *diags)
{
    (void)core; (void)game_kind; (void)source_root; (void)filter; (void)diags;
    const char *s = "{\"ok\":true,\"items\":[]}";
    if (out_json) {
        *out_json = (char *)malloc(strlen(s) + 1);
        if (*out_json) memcpy(*out_json, s, strlen(s) + 1);
    }
    return 1;
}

extern "C" int df_import_asset(df_core_ctx_t *core, const df_import_req_t *req,
                               df_import_report_t *out_report, df_diag_list_t *diags)
{
    (void)core;
    if (out_report) memset(out_report, 0, sizeof(*out_report));
    if (req && req->into_mod_dir && req->into_mod_dir[0]) {
        df_studio_ensure_layout(req->into_mod_dir, diags);
    }
    df_diag_add(diags, 0, DF_SEV_INFO, "DF_IMPORT_STUB", req ? req->asset_spec : "", 0,
                "Cross-game importer pending p3-importers.");
    return 1;
}
