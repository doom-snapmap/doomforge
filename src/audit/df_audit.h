/* df_audit.h -- Unified sidecar-free 7-Layer Offline idTech 6 Build-Check.
 * Evaluates raw/external mods and .studio/ mods alike in < 600 ms cold / < 150 ms warm.
 */
#ifndef DF_AUDIT_H
#define DF_AUDIT_H

#include "../core/df_core.h"

#ifdef __cplusplus
extern "C" {
#endif

typedef struct df_budget_projection_s {
    double network_pct;
    double objects_pct;
    double memory_pct;
    double demons_pct;
    double decals_pct;
    uint32_t shadow_atlas_slices_used;
    uint32_t dynamic_lights_used;
    uint32_t render_models_used;
    int exceeds_vanilla_100;
    int exceeds_gl_shadow_cap_819;
    int exceeds_vk_shadow_cap_1024;
} df_budget_projection_t;

typedef struct df_audit_opts_s {
    int check_coop;         /* include Layer 6 2-peer co-op & cheat-guard audit */
    int check_all_installed;/* include Layer 4 multi-mod collision check across mods_root */
    int apply_safe_fixes;   /* automatically apply deterministic suggested_fixes */
    int max_layer;          /* 0 or 7 = all 7 layers */
} df_audit_opts_t;

typedef struct df_audit_report_s {
    int passed;
    int layers_executed;
    int fixes_applied;
    double elapsed_ms;
    df_build_summary_t build;
    df_budget_projection_t budget;
} df_audit_report_t;

int df_audit_mod(df_core_ctx_t *core, const char *mod_dir,
                 const df_audit_opts_t *opts, df_audit_report_t *out_report,
                 df_diag_list_t *diags);

#ifdef __cplusplus
}
#endif

#endif /* DF_AUDIT_H */
