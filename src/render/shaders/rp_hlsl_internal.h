/* rp_hlsl_internal.h -- Internal declarations for DOOM 2016 .rp -> HLSL SM5
 * source generation, D3DCompile compilation, and 96-permutation bytecode cache.
 */
#ifndef RP_HLSL_INTERNAL_H
#define RP_HLSL_INTERNAL_H

#include "../df_shaders.h"

#ifdef __cplusplus
extern "C" {
#endif

#define RP_DEBUG_MODE_COUNT 6

/* Compile arbitrary HLSL SM5 source ("VSMain" vs_5_0 + "PSMain" ps_5_0) via D3DCompile.
 * Used by df_shader_compile_sm5 and by unit tests verifying diagnostic reporting and
 * warning-free compilation. When warnings_as_errors != 0, passes D3DCOMPILE_WARNINGS_ARE_ERRORS.
 */
int rp_hlsl_compile_raw_source(const char *source_name,
                               const char *hlsl_source,
                               int warnings_as_errors,
                               df_compiled_shader_t *out_shader,
                               df_diag_list_t *diags);

/* Query whether a (family, debug_mode, skinned) slot is already populated in the cache. */
int rp_hlsl_is_cached(df_prog_family_t family, df_view_debug_mode_t debug_mode, int skinned);

#ifdef __cplusplus
}
#endif

#endif /* RP_HLSL_INTERNAL_H */
