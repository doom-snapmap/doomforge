/* df_workbenches.h -- Modular C/C++ JSON RPC authoring engines for all 8 Doomforge
 * visual workbenches (callable from both the WebView2 Desktop IDE and headless CLI/MCP/tests).
 */
#ifndef DF_WORKBENCHES_H
#define DF_WORKBENCHES_H

#include "../core/df_core.h"
#include "../core/ipc/df_coedit_bus.h"

#ifdef __cplusplus
extern "C" {
#endif

/* Dispatch a JSON-parameterized workbench operation (`action`, `params_json`) against `mod_dir`.
 * Writes via `df_coedit_write_transactional` / `df_ledger_merge_or_write_cooked` so every visual
 * workbench edit preserves hand-authored comments and is 1-keystroke Ctrl+Z undoable.
 * Allocates `*out_result_json` with malloc (caller frees). Returns 1 on success, 0 on error. */
int df_wb_dispatch(df_core_ctx_t *core, df_coedit_bus_t *bus, const char *mod_dir,
                   const char *workbench_id, const char *action, const char *params_json,
                   char **out_result_json, df_diag_list_t *diags);

/* Per-lane dispatchers (each owned by a dedicated isolated swarm lane) */
int df_wb_material_fx_dispatch(df_core_ctx_t *core, df_coedit_bus_t *bus, const char *mod_dir,
                               const char *workbench_id, const char *action, const char *params_json,
                               char **out_result_json, df_diag_list_t *diags);

int df_wb_md6_actors_dispatch(df_core_ctx_t *core, df_coedit_bus_t *bus, const char *mod_dir,
                              const char *workbench_id, const char *action, const char *params_json,
                              char **out_result_json, df_diag_list_t *diags);

int df_wb_weapons_skins_dispatch(df_core_ctx_t *core, df_coedit_bus_t *bus, const char *mod_dir,
                                 const char *workbench_id, const char *action, const char *params_json,
                                 char **out_result_json, df_diag_list_t *diags);

int df_wb_audio_gameplay_dispatch(df_core_ctx_t *core, df_coedit_bus_t *bus, const char *mod_dir,
                                  const char *workbench_id, const char *action, const char *params_json,
                                  char **out_result_json, df_diag_list_t *diags);

int df_wb_worlddoc_dispatch(df_core_ctx_t *core, df_coedit_bus_t *bus, const char *mod_dir,
                            const char *workbench_id, const char *action, const char *params_json,
                            char **out_result_json, df_diag_list_t *diags);

int df_wb_hud_bswf_dispatch(df_core_ctx_t *core, df_coedit_bus_t *bus, const char *mod_dir,
                            const char *workbench_id, const char *action, const char *params_json,
                            char **out_result_json, df_diag_list_t *diags);

#ifdef __cplusplus
}
#endif

#endif /* DF_WORKBENCHES_H */
