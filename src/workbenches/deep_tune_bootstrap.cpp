/* deep_tune_bootstrap.cpp -- Temporary Studios 7..9 stub replaced by Lane 5. */
#include "df_deep_tune.h"
#include <cstdlib>
#include <cstring>

extern "C" int df_deep_tune_dispatch_json(df_core_ctx_t *core_opt, df_coedit_bus_t *bus_opt,
                                          const char *mod_dir, const char *domain,
                                          const char *action, const char *params_json,
                                          char **out_result_json, df_diag_list_t *diags)
{
    (void)core_opt; (void)bus_opt; (void)mod_dir; (void)domain;
    (void)action; (void)params_json; (void)diags;
    if (out_result_json) {
        const char *s = "{\"ok\":true,\"bootstrap\":true}";
        *out_result_json = static_cast<char *>(std::malloc(std::strlen(s) + 1));
        if (*out_result_json) std::memcpy(*out_result_json, s, std::strlen(s) + 1);
    }
    return 1;
}
