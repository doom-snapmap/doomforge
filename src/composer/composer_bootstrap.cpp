/* composer_bootstrap.cpp -- Initial compilable baseline for df_composer_* on main
 * while parallel Phase 7 lanes build out the HUD, Enemy, Weapon, and FX compilers.
 * Replaced by src/composer/composer_*.cpp in Lane 2. Pure 7-bit ASCII.
 */
#include "df_composer.h"

#include <cstdlib>
#include <cstring>

static char *cp_dup(const char *s)
{
    size_t n = s ? std::strlen(s) : 0;
    char *p = (char *)std::malloc(n + 1);
    if (p) {
        if (n) std::memcpy(p, s, n);
        p[n] = '\0';
    }
    return p;
}

extern "C" int df_composer_init_doc(df_core_ctx_t *core_opt,
                                    const char *mod_dir,
                                    const char *domain,
                                    const char *name,
                                    const char *template_id,
                                    char *out_sidecar_path,
                                    size_t out_cap,
                                    df_diag_list_t *diags)
{
    (void)core_opt; (void)mod_dir; (void)domain; (void)name; (void)template_id; (void)diags;
    if (out_sidecar_path && out_cap > 0) out_sidecar_path[0] = '\0';
    return 0;
}

extern "C" int df_composer_compile_doc(df_core_ctx_t *core_opt,
                                       const char *mod_dir,
                                       const char *sidecar_json_path,
                                       df_composer_report_t *out_rep,
                                       df_diag_list_t *diags)
{
    (void)core_opt; (void)mod_dir; (void)sidecar_json_path; (void)diags;
    if (out_rep) std::memset(out_rep, 0, sizeof(*out_rep));
    return 0;
}

extern "C" char *df_composer_preview_json(df_core_ctx_t *core_opt,
                                          const char *mod_dir_opt,
                                          const char *domain,
                                          const char *doc_json_text,
                                          df_diag_list_t *diags)
{
    (void)core_opt; (void)mod_dir_opt; (void)domain; (void)doc_json_text; (void)diags;
    return cp_dup("{\"ok\":true,\"trajectories\":[],\"particles\":[],\"vectors\":[],\"spread\":[],\"recoil\":[],\"widgets\":[]}");
}
