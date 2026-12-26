/* code_intel_bootstrap.cpp -- Temporary Phase 8 bootstrap stubs replaced by Lane 1. */
#include "df_code_intel.h"
#include <cstdlib>
#include <cstring>

struct df_code_intel_ctx_s { int placeholder; };

static char *ci_dup(const char *s)
{
    size_t n = std::strlen(s);
    char *p = static_cast<char *>(std::malloc(n + 1));
    if (p) std::memcpy(p, s, n + 1);
    return p;
}

extern "C" int df_code_intel_init(df_code_intel_ctx_t **out_ctx, df_core_ctx_t *core_opt, df_diag_list_t *diags)
{
    (void)core_opt; (void)diags;
    if (!out_ctx) return 0;
    *out_ctx = static_cast<df_code_intel_ctx_t *>(std::calloc(1, sizeof(df_code_intel_ctx_t)));
    return *out_ctx != nullptr ? 1 : 0;
}

extern "C" void df_code_intel_shutdown(df_code_intel_ctx_t *ctx)
{
    std::free(ctx);
}

extern "C" int df_code_intel_set_mod_dir(df_code_intel_ctx_t *ctx, const char *mod_dir, df_diag_list_t *diags)
{
    (void)ctx; (void)mod_dir; (void)diags;
    return 1;
}

extern "C" int df_code_intel_notify_file_changed(df_code_intel_ctx_t *ctx, const char *rel_path)
{
    (void)ctx; (void)rel_path;
    return 1;
}

extern "C" char *df_code_intel_bootstrap_json(df_code_intel_ctx_t *ctx)
{
    (void)ctx;
    return ci_dup("{\"ok\":true,\"bootstrap\":true,\"declTypeCount\":263,\"archetypeCount\":45,\"luaCallableCount\":860}");
}

extern "C" char *df_code_intel_complete_json(df_code_intel_ctx_t *ctx, const char *rel_path,
                                             const char *buffer_text, int line_1based, int col_1based,
                                             const char *active_rig_rel_opt, int max_items)
{
    (void)ctx; (void)rel_path; (void)buffer_text; (void)line_1based; (void)col_1based;
    (void)active_rig_rel_opt; (void)max_items;
    return ci_dup("{\"ok\":true,\"prefix\":\"\",\"replaceCols\":[1,1],\"items\":[]}");
}

extern "C" char *df_code_intel_signature_json(df_code_intel_ctx_t *ctx, const char *rel_path,
                                              const char *buffer_text, int line_1based, int col_1based)
{
    (void)ctx; (void)rel_path; (void)buffer_text; (void)line_1based; (void)col_1based;
    return ci_dup("{\"ok\":true,\"activeSig\":0,\"activeParam\":0,\"signatures\":[]}");
}

extern "C" char *df_code_intel_hover_json(df_code_intel_ctx_t *ctx, const char *rel_path,
                                          const char *buffer_text, int line_1based, int col_1based)
{
    (void)ctx; (void)rel_path; (void)buffer_text; (void)line_1based; (void)col_1based;
    return ci_dup("{\"ok\":true,\"found\":false}");
}

extern "C" char *df_code_intel_resolve_def_json(df_code_intel_ctx_t *ctx, const char *rel_path,
                                                const char *buffer_text, int line_1based, int col_1based)
{
    (void)ctx; (void)rel_path; (void)buffer_text; (void)line_1based; (void)col_1based;
    return ci_dup("{\"ok\":false,\"targetKind\":\"none\"}");
}

extern "C" char *df_code_intel_rig_symbols_json(df_code_intel_ctx_t *ctx, const char *rig_or_decl_rel_path)
{
    (void)ctx; (void)rig_or_decl_rel_path;
    return ci_dup("{\"ok\":true,\"joints\":[],\"tags\":[],\"submeshes\":[],\"clips\":[]}");
}

extern "C" int df_code_intel_lint_fast(df_code_intel_ctx_t *ctx, const char *rel_path,
                                       const char *buffer_text, df_diag_list_t *out_diags)
{
    (void)ctx; (void)rel_path; (void)buffer_text; (void)out_diags;
    return 1;
}

extern "C" char *df_code_intel_apply_fix_json(df_code_intel_ctx_t *ctx, const char *rel_path,
                                              const char *buffer_text, const char *fix_json,
                                              df_diag_list_t *diags)
{
    (void)ctx; (void)rel_path; (void)fix_json; (void)diags;
    return ci_dup(buffer_text ? buffer_text : "");
}
