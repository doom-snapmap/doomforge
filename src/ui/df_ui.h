/* df_ui.h -- Win32/C++20 + WebView2 Desktop IDE Shell host (studio.css tokens,
 * DirectComposition D3D11 3D viewport, Project & Universal Stock/Mod Asset Explorer,
 * 351-decl schema inspector, Problems & 1-Click Quick-Fix drawer, and Workshop Publisher).
 */
#ifndef DF_UI_H
#define DF_UI_H

#include "../core/df_core.h"

#ifdef __cplusplus
extern "C" {
#endif

typedef struct df_ui_opts_s {
    const char *mod_dir;                 /* initial project folder to open (optional) */
    const char *doom_root;               /* explicit DOOM 2016 root (optional, auto-detected) */
    const char *mods_root;               /* Snapmap+ mods root (optional) */
    const char *theme;                   /* "dark" (default) or "light" */
    int prefer_warp;                     /* force WARP D3D11 viewport rasterizer */
    int headless_smoke;                  /* boot UI + WebView2 DOM, verify readiness, dump state & exit */
    const char *headless_dump_json_path; /* optional JSON state receipt for automated UI tests */
    int width;                           /* default 1440 */
    int height;                          /* default 900 */
} df_ui_opts_t;

int df_ui_run(const df_ui_opts_t *opts, df_diag_list_t *diags);

#ifdef __cplusplus
}
#endif

#endif /* DF_UI_H */
