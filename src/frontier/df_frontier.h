/* df_frontier.h -- Doomforge Phase 8 Frontier Creation Studios (Studios 1..6):
 *   Group A (Lane 3): "playable" (Playable Demon, Vehicle, Possession & Turret),
 *                     "items"    (Equipment, 18-Class Powerup/StatusEffect, Perk & Pinata Loot),
 *                     "director" (Friendly AI Squadmate & Roguelike/Horde Wave Director)
 *   Group B (Lane 4): "kiosk"      (Diegetic 3D Touchscreen, Zero-Flash Cursor Kiosk, Bink2 & Prefab-Kit),
 *                     "narrative"  (Bar/Beat Multi-Stem Music, Dialogue, 11-Lang Subtitles & 6-Page Codex),
 *                     "atmosphere" (Atmosphere, Weather, Color-Grade, DeGamma Skybox & soundEnv Reverb)
 * Pure 7-bit ASCII.
 */
#ifndef DF_FRONTIER_H
#define DF_FRONTIER_H

#include <stddef.h>
#include <stdint.h>
#include "../core/df_core.h"

#ifdef __cplusplus
extern "C" {
#endif

typedef struct df_frontier_report_s {
    int    ok;
    char   studio[32];            /* "playable"|"items"|"kiosk"|"narrative"|"atmosphere"|"director" */
    char   subkind[32];           /* e.g. "playable_demon", "turret", "powerup", "prefab_kit", ... */
    char   slug[128];
    char   sidecar_path[1024];    /* .studio/frontier/<studio>/<slug>.<subkind>.json */
    char   primary_decl_path[1024];
    char   script_path[1024];
    char   artifact_path[1024];   /* optional .sh_prefab.zip, .bnk, .bswf, or sky .bimage */
    int    files_written;
    double elapsed_ms;
} df_frontier_report_t;

char *df_frontier_list_json(const char *mod_dir, const char *studio_opt, df_diag_list_t *diags);

int df_frontier_init_doc(df_core_ctx_t *core_opt,
                         const char *mod_dir,
                         const char *studio,
                         const char *subkind,
                         const char *slug,
                         const char *template_id,
                         char *out_sidecar_rel,
                         size_t out_cap,
                         df_diag_list_t *diags);

char *df_frontier_preview_json(df_core_ctx_t *core_opt,
                               const char *mod_dir_opt,
                               const char *studio,
                               const char *doc_json_text,
                               df_diag_list_t *diags);

int df_frontier_compile_doc(df_core_ctx_t *core_opt,
                            const char *mod_dir,
                            const char *sidecar_rel_path,
                            df_frontier_report_t *out_rep,
                            df_diag_list_t *diags);

char *df_frontier_dispatch_json(df_core_ctx_t *core_opt,
                                const char *mod_dir,
                                const char *studio,
                                const char *action,
                                const char *payload_json,
                                df_diag_list_t *diags);

/* Internal split-group entry points so Lane 3 ("playable"|"items"|"director") and
 * Lane 4 ("kiosk"|"narrative"|"atmosphere") compile and merge with zero shared files. */
int   df_frontier_group_a_init(df_core_ctx_t *core_opt, const char *mod_dir, const char *studio,
                               const char *subkind, const char *slug, const char *template_id,
                               char *out_sidecar_rel, size_t out_cap, df_diag_list_t *diags);
char *df_frontier_group_a_preview(df_core_ctx_t *core_opt, const char *mod_dir_opt,
                                  const char *studio, const char *doc_json_text, df_diag_list_t *diags);
int   df_frontier_group_a_compile(df_core_ctx_t *core_opt, const char *mod_dir, const char *studio,
                                  const char *sidecar_rel_path, df_frontier_report_t *out_rep, df_diag_list_t *diags);

int   df_frontier_group_b_init(df_core_ctx_t *core_opt, const char *mod_dir, const char *studio,
                               const char *subkind, const char *slug, const char *template_id,
                               char *out_sidecar_rel, size_t out_cap, df_diag_list_t *diags);
char *df_frontier_group_b_preview(df_core_ctx_t *core_opt, const char *mod_dir_opt,
                                  const char *studio, const char *doc_json_text, df_diag_list_t *diags);
int   df_frontier_group_b_compile(df_core_ctx_t *core_opt, const char *mod_dir, const char *studio,
                                  const char *sidecar_rel_path, df_frontier_report_t *out_rep, df_diag_list_t *diags);

#ifdef __cplusplus
}
#endif

#endif /* DF_FRONTIER_H */
