/* vscript_bootstrap.cpp -- Initial compilable scaffold for df_vscript.h on main
 * while parallel Phase 6 lanes implement the full compiler, UI canvases, and 3D gizmos.
 * Replaced by src/vscript/vscript_*.cpp in Lane 1. Pure 7-bit ASCII.
 */
#include "df_vscript.h"

#include <cstdio>
#include <cstdlib>
#include <cstring>

static char *dup_cstr(const char *s)
{
    size_t n = s ? std::strlen(s) : 0;
    char *p = (char *)std::malloc(n + 1);
    if (p) {
        if (n) std::memcpy(p, s, n);
        p[n] = '\0';
    }
    return p;
}

extern "C" char *df_vscript_catalog_query_json(df_core_ctx_t *core_opt,
                                               const char *query_opt,
                                               const char *module_opt,
                                               const char *realm_opt,
                                               df_diag_list_t *diags)
{
    (void)core_opt; (void)query_opt; (void)module_opt; (void)realm_opt; (void)diags;
    return dup_cstr("{\"ok\":true,\"total_nodes\":0,\"categories\":[],\"nodes\":[]}");
}

extern "C" int df_vscript_init_doc(df_core_ctx_t *core_opt,
                                   const char *mod_dir,
                                   const char *kind,
                                   const char *name,
                                   const char *template_id,
                                   const char *target_decl_rel_opt,
                                   char *out_json_path,
                                   size_t out_cap,
                                   df_diag_list_t *diags)
{
    (void)core_opt; (void)mod_dir; (void)kind; (void)name;
    (void)template_id; (void)target_decl_rel_opt; (void)diags;
    if (out_json_path && out_cap > 0) out_json_path[0] = '\0';
    return 0;
}

extern "C" int df_vscript_compile_file(df_core_ctx_t *core_opt,
                                       const char *mod_dir_opt,
                                       const char *doc_json_path,
                                       df_vscript_compile_report_t *out_rep,
                                       df_diag_list_t *diags)
{
    (void)core_opt; (void)mod_dir_opt; (void)doc_json_path; (void)diags;
    if (out_rep) std::memset(out_rep, 0, sizeof(*out_rep));
    return 0;
}

extern "C" int df_vscript_compile_mod(df_core_ctx_t *core_opt,
                                      const char *mod_dir,
                                      int *out_docs_compiled,
                                      df_diag_list_t *diags)
{
    (void)core_opt; (void)mod_dir; (void)diags;
    if (out_docs_compiled) *out_docs_compiled = 0;
    return 1;
}

extern "C" char *df_vscript_inspect_lua_json(df_core_ctx_t *core_opt,
                                             const char *mod_dir_opt,
                                             const char *lua_path,
                                             df_diag_list_t *diags)
{
    (void)core_opt; (void)mod_dir_opt; (void)lua_path; (void)diags;
    return dup_cstr("{\"ok\":true,\"has_visual_sidecar\":false,\"requires\":[],\"events\":[],\"enemies\":[],\"weapons\":[],\"api_calls\":[],\"node_line_map\":{}}");
}

extern "C" int df_vscript_apply_gizmo(df_core_ctx_t *core_opt,
                                      const df_vscript_gizmo_req_t *req,
                                      df_vscript_gizmo_report_t *out_rep,
                                      df_diag_list_t *diags)
{
    (void)core_opt; (void)req; (void)diags;
    if (out_rep) std::memset(out_rep, 0, sizeof(*out_rep));
    return 0;
}

extern "C" char *df_vscript_list_gizmos_json(df_core_ctx_t *core_opt,
                                             const char *mod_dir,
                                             const char *active_rel_path_opt,
                                             df_diag_list_t *diags)
{
    (void)core_opt; (void)mod_dir; (void)active_rel_path_opt; (void)diags;
    return dup_cstr("{\"ok\":true,\"gizmos\":[]}");
}
