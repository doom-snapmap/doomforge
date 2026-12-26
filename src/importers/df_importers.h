/* df_importers.h -- Clean-room local cross-game archive importers (stock2016, eternal,
 * darkages, doom3, codwaw) populating standard .studio/sources/ + .studio/recipes/ projects
 * with 3-way CST re-cook preservation and zero redistributed copyrighted bytes.
 */
#ifndef DF_IMPORTERS_H
#define DF_IMPORTERS_H

#include "../core/df_core.h"

#ifdef __cplusplus
extern "C" {
#endif

typedef struct df_detected_games_s {
    char doom2016_root[1024];
    char eternal_root[1024];
    char darkages_root[1024];
    char doom3_root[1024];
    char codwaw_root[1024];
} df_detected_games_t;

void df_import_detect_installs(df_detected_games_t *out_games);

int df_import_list_assets(df_core_ctx_t *core, const char *game_kind,
                          const char *source_root, const char *filter,
                          char **out_json, df_diag_list_t *diags);

typedef struct df_import_req_s {
    const char *game_kind;    /* "stock2016", "eternal", "darkages", "doom3", "codwaw" */
    const char *source_root;  /* optional override for local Steam install / archive folder */
    const char *asset_spec;   /* asset identifier / path / recipe spec */
    const char *into_mod_dir; /* target Rule-46 mod workspace */
    const char *as_name;      /* optional renamed logical target */
} df_import_req_t;

typedef struct df_import_report_s {
    int ok;
    int files_written;
    int cst_merges_performed;
    int cst_conflicts_preserved;
    double elapsed_ms;
    char primary_decl_rel[512];
    char recipe_rel[512];
} df_import_report_t;

int df_import_asset(df_core_ctx_t *core, const df_import_req_t *req,
                    df_import_report_t *out_report, df_diag_list_t *diags);

/* Cross-game UI / HUD element catalog & real extraction (DOOM Eternal, DOOM 3, Dark Ages, raw SWF) */
int df_import_list_ui_catalog(df_core_ctx_t *core, const char *game_kind,
                              const char *source_root, const char *ui_category,
                              const char *filter, char **out_json, df_diag_list_t *diags);

typedef struct df_import_ui_req_s {
    const char *game_kind;      /* "eternal", "doom3", "darkages", "raw_swf", "stock2016" */
    const char *source_root;    /* optional override path (install dir, .resources, .pk4, or .swf/.bswf file) */
    const char *asset_id;       /* catalog entry id or relative path */
    const char *into_mod_dir;   /* target Rule-46 mod workspace */
    const char *as_name;        /* optional output slug */
    int emit_crosshair_decl;    /* 1 -> emit player/crosshairs/<slug>.decl too */
} df_import_ui_req_t;

typedef struct df_import_ui_report_s {
    int ok;
    int files_written;
    int width;
    int height;
    int glyph_count;
    int dict_count;
    char ui_category[32];       /* "swf", "icon", "atlas", "reticle", "font", "material" */
    char material_path[260];    /* e.g. "materials/hud/<slug>" */
    char image_rel[260];        /* e.g. "images/hud/<slug>.bimage" */
    char font_id[128];          /* e.g. "<slug>" when ui_category == "font" */
    char crosshair_rel[260];    /* e.g. "player/crosshairs/<slug>.decl" */
    char ui_recipe_rel[260];    /* e.g. ".studio/huds/<slug>.ui.json" */
    char staged_manifest_rel[260];
} df_import_ui_report_t;

int df_import_ui_element(df_core_ctx_t *core, const df_import_ui_req_t *req,
                         df_import_ui_report_t *out_report, df_diag_list_t *diags);

#ifdef __cplusplus
}
#endif

#endif /* DF_IMPORTERS_H */
