/* rp_hlsl_compile.cpp -- Phase 2 scaffold; owned by p2-rp-hlsl. */
#include "../df_shaders.h"
#include <stdlib.h>
#include <string.h>

void df_compiled_shader_free(df_compiled_shader_t *sh)
{
    if (!sh) return;
    free(sh->vs_bytecode);
    free(sh->ps_bytecode);
    memset(sh, 0, sizeof(*sh));
}

const char *df_shader_family_name(df_prog_family_t family)
{
    static const char *const k_names[] = {
        "layered", "particle", "hair", "ribbon",
        "modelframes", "softsurface", "refraction", "skybox_degamma"
    };
    if ((int)family < 0 || family >= DF_PROG_FAMILY_COUNT) return "unknown";
    return k_names[family];
}

int df_shader_build_hlsl(df_prog_family_t family, df_view_debug_mode_t debug_mode,
                         int skinned, char **out_hlsl_source, df_diag_list_t *diags)
{
    (void)family;
    (void)debug_mode;
    (void)skinned;
    if (out_hlsl_source) *out_hlsl_source = NULL;
    df_diag_add(diags, 0, DF_SEV_ERROR, "DF_SHADER_STUB", "", 0, "HLSL SM5 shader translator pending p2-rp-hlsl.");
    return 0;
}

int df_shader_compile_sm5(df_prog_family_t family, df_view_debug_mode_t debug_mode,
                          int skinned, df_compiled_shader_t *out_shader, df_diag_list_t *diags)
{
    if (out_shader) memset(out_shader, 0, sizeof(*out_shader));
    return df_shader_build_hlsl(family, debug_mode, skinned, NULL, diags);
}
