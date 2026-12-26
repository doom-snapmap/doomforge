/* fr_group_b_bootstrap.cpp -- Temporary Group B ("kiosk"|"narrative"|"atmosphere") stubs replaced by Lane 4. */
#include "df_frontier.h"
#include <cstdlib>
#include <cstring>

extern "C" int df_frontier_group_b_init(df_core_ctx_t *core_opt, const char *mod_dir, const char *studio,
                                        const char *subkind, const char *slug, const char *template_id,
                                        char *out_sidecar_rel, size_t out_cap, df_diag_list_t *diags)
{
    (void)core_opt; (void)mod_dir; (void)studio; (void)subkind; (void)slug; (void)template_id;
    (void)out_sidecar_rel; (void)out_cap; (void)diags;
    return 0;
}

extern "C" char *df_frontier_group_b_preview(df_core_ctx_t *core_opt, const char *mod_dir_opt,
                                             const char *studio, const char *doc_json_text, df_diag_list_t *diags)
{
    (void)core_opt; (void)mod_dir_opt; (void)studio; (void)doc_json_text; (void)diags;
    const char *s = "{\"ok\":true,\"bootstrap\":true}";
    char *p = static_cast<char *>(std::malloc(std::strlen(s) + 1));
    if (p) std::memcpy(p, s, std::strlen(s) + 1);
    return p;
}

extern "C" int df_frontier_group_b_compile(df_core_ctx_t *core_opt, const char *mod_dir, const char *studio,
                                           const char *sidecar_rel_path, df_frontier_report_t *out_rep,
                                           df_diag_list_t *diags)
{
    (void)core_opt; (void)mod_dir; (void)studio; (void)sidecar_rel_path; (void)out_rep; (void)diags;
    return 0;
}
