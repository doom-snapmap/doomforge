/* rp_hlsl_compile.cpp -- In-memory D3DCompile (vs_5_0 / ps_5_0) compiler and
 * thread-safe 96-slot (family x debug_mode x skinned) bytecode cache.
 */
#define WIN32_LEAN_AND_MEAN
#include <windows.h>
#include <d3dcompiler.h>

#include "rp_hlsl_internal.h"

#include <stdio.h>
#include <stdlib.h>
#include <string.h>

namespace {

struct CachedPermutation {
    int            ready;
    unsigned char *vs_bytecode;
    size_t         vs_len;
    unsigned char *ps_bytecode;
    size_t         ps_len;
};

static CachedPermutation g_perm_cache[DF_PROG_FAMILY_COUNT][RP_DEBUG_MODE_COUNT][2];
static SRWLOCK g_perm_lock = SRWLOCK_INIT;

static int clone_compiled_bytes(const unsigned char *vs_src, size_t vs_len,
                                const unsigned char *ps_src, size_t ps_len,
                                df_compiled_shader_t *out_shader,
                                df_diag_list_t *diags)
{
    unsigned char *vs_copy = (unsigned char *)malloc(vs_len > 0 ? vs_len : 1u);
    unsigned char *ps_copy = (unsigned char *)malloc(ps_len > 0 ? ps_len : 1u);
    if (!vs_copy || !ps_copy) {
        free(vs_copy);
        free(ps_copy);
        df_diag_add(diags, 0, DF_SEV_ERROR, "DF_SHADER_OOM", "", 0,
                    "Out of memory cloning compiled SM5 shader bytecode.");
        return 0;
    }
    if (vs_len > 0) memcpy(vs_copy, vs_src, vs_len);
    if (ps_len > 0) memcpy(ps_copy, ps_src, ps_len);
    out_shader->vs_bytecode = vs_copy;
    out_shader->vs_len = vs_len;
    out_shader->ps_bytecode = ps_copy;
    out_shader->ps_len = ps_len;
    return 1;
}

static void report_d3dcompile_error(df_diag_list_t *diags, const char *source_name,
                                    const char *stage_label, HRESULT hr, ID3DBlob *err_blob)
{
    char msg_buf[1536];
    const char *raw_err = (err_blob && err_blob->GetBufferPointer())
        ? (const char *)err_blob->GetBufferPointer()
        : NULL;
    if (raw_err && raw_err[0]) {
        size_t n = err_blob->GetBufferSize();
        while (n > 0 && (raw_err[n - 1] == '\0' || raw_err[n - 1] == '\n' ||
                         raw_err[n - 1] == '\r' || raw_err[n - 1] == ' ')) {
            --n;
        }
        if (n > 1280u) n = 1280u;
        snprintf(msg_buf, sizeof(msg_buf), "D3DCompile %s failed (0x%08lX): %.*s",
                 stage_label, (unsigned long)hr, (int)n, raw_err);
    } else {
        snprintf(msg_buf, sizeof(msg_buf), "D3DCompile %s failed with HRESULT 0x%08lX.",
                 stage_label, (unsigned long)hr);
    }
    /* Sanitize any non-ASCII bytes from OS/FXC locale strings just in case. */
    for (size_t i = 0; msg_buf[i] != '\0'; ++i) {
        unsigned char c = (unsigned char)msg_buf[i];
        if (c < 0x20u && c != '\n' && c != '\t') {
            msg_buf[i] = ' ';
        } else if (c > 0x7Eu) {
            msg_buf[i] = '?';
        }
    }
    df_diag_add(diags, 0, DF_SEV_ERROR, "DF_HLSL_COMPILE_ERROR",
                source_name ? source_name : "", 0, msg_buf);
}

} /* namespace */

extern "C" void df_compiled_shader_free(df_compiled_shader_t *sh)
{
    if (!sh) return;
    free(sh->vs_bytecode);
    free(sh->ps_bytecode);
    memset(sh, 0, sizeof(*sh));
}

extern "C" const char *df_shader_family_name(df_prog_family_t family)
{
    static const char *const k_names[] = {
        "layered", "particle", "hair", "ribbon",
        "modelframes", "softsurface", "refraction", "skybox_degamma"
    };
    if ((int)family < 0 || family >= DF_PROG_FAMILY_COUNT) return "unknown";
    return k_names[family];
}

extern "C" int rp_hlsl_compile_raw_source(const char *source_name,
                                          const char *hlsl_source,
                                          int warnings_as_errors,
                                          df_compiled_shader_t *out_shader,
                                          df_diag_list_t *diags)
{
    if (out_shader) {
        memset(out_shader, 0, sizeof(*out_shader));
    }
    if (!hlsl_source || !out_shader) {
        df_diag_add(diags, 0, DF_SEV_ERROR, "DF_SHADER_BAD_ARG",
                    source_name ? source_name : "", 0,
                    "rp_hlsl_compile_raw_source requires non-NULL hlsl_source and out_shader.");
        return 0;
    }

    size_t src_len = strlen(hlsl_source);
    UINT flags = D3DCOMPILE_OPTIMIZATION_LEVEL3;
    if (warnings_as_errors) {
        flags |= D3DCOMPILE_WARNINGS_ARE_ERRORS;
    }

    ID3DBlob *vs_blob = NULL;
    ID3DBlob *ps_blob = NULL;
    ID3DBlob *err_blob = NULL;

    HRESULT hr = D3DCompile(hlsl_source, src_len,
                            source_name ? source_name : "rp_hlsl.hlsl",
                            NULL, NULL, "VSMain", "vs_5_0",
                            flags, 0, &vs_blob, &err_blob);
    if (FAILED(hr) || !vs_blob) {
        report_d3dcompile_error(diags, source_name, "VSMain (vs_5_0)", hr, err_blob);
        if (err_blob) err_blob->Release();
        if (vs_blob) vs_blob->Release();
        return 0;
    }
    if (err_blob) {
        err_blob->Release();
        err_blob = NULL;
    }

    hr = D3DCompile(hlsl_source, src_len,
                    source_name ? source_name : "rp_hlsl.hlsl",
                    NULL, NULL, "PSMain", "ps_5_0",
                    flags, 0, &ps_blob, &err_blob);
    if (FAILED(hr) || !ps_blob) {
        report_d3dcompile_error(diags, source_name, "PSMain (ps_5_0)", hr, err_blob);
        if (err_blob) err_blob->Release();
        if (ps_blob) ps_blob->Release();
        vs_blob->Release();
        return 0;
    }
    if (err_blob) {
        err_blob->Release();
        err_blob = NULL;
    }

    int ok = clone_compiled_bytes(
        (const unsigned char *)vs_blob->GetBufferPointer(), vs_blob->GetBufferSize(),
        (const unsigned char *)ps_blob->GetBufferPointer(), ps_blob->GetBufferSize(),
        out_shader, diags);

    vs_blob->Release();
    ps_blob->Release();
    return ok;
}

extern "C" int rp_hlsl_is_cached(df_prog_family_t family, df_view_debug_mode_t debug_mode, int skinned)
{
    if ((int)family < 0 || (int)family >= DF_PROG_FAMILY_COUNT) return 0;
    if ((int)debug_mode < 0 || (int)debug_mode >= RP_DEBUG_MODE_COUNT) return 0;
    int sk = (skinned != 0) ? 1 : 0;
    AcquireSRWLockShared(&g_perm_lock);
    int ready = g_perm_cache[(int)family][(int)debug_mode][sk].ready;
    ReleaseSRWLockShared(&g_perm_lock);
    return ready;
}

extern "C" int df_shader_compile_sm5(df_prog_family_t family, df_view_debug_mode_t debug_mode,
                                     int skinned, df_compiled_shader_t *out_shader, df_diag_list_t *diags)
{
    if (out_shader) {
        memset(out_shader, 0, sizeof(*out_shader));
    }
    if ((int)family < 0 || (int)family >= DF_PROG_FAMILY_COUNT) {
        df_diag_add(diags, 0, DF_SEV_ERROR, "DF_SHADER_BAD_FAMILY", "", 0,
                    "Requested shader program family is out of range (expected 0..7).");
        return 0;
    }
    if ((int)debug_mode < 0 || (int)debug_mode >= RP_DEBUG_MODE_COUNT) {
        df_diag_add(diags, 0, DF_SEV_ERROR, "DF_SHADER_BAD_DEBUG_MODE", "", 0,
                    "Requested shader debug view mode is out of range (expected 0..5).");
        return 0;
    }
    if (!out_shader) {
        df_diag_add(diags, 0, DF_SEV_ERROR, "DF_SHADER_BAD_ARG", "", 0,
                    "df_shader_compile_sm5 requires a non-NULL out_shader pointer.");
        return 0;
    }

    int fam = (int)family;
    int dbg = (int)debug_mode;
    int sk  = (skinned != 0) ? 1 : 0;

    /* Fast path: shared reader lock lookup (< 0.005 ms). */
    AcquireSRWLockShared(&g_perm_lock);
    if (g_perm_cache[fam][dbg][sk].ready) {
        const CachedPermutation &slot = g_perm_cache[fam][dbg][sk];
        int ok = clone_compiled_bytes(slot.vs_bytecode, slot.vs_len,
                                      slot.ps_bytecode, slot.ps_len,
                                      out_shader, diags);
        ReleaseSRWLockShared(&g_perm_lock);
        return ok;
    }
    ReleaseSRWLockShared(&g_perm_lock);

    /* Cache miss: generate HLSL and compile outside the lock so distinct permutations compile concurrently. */
    char *hlsl_src = NULL;
    if (!df_shader_build_hlsl(family, debug_mode, sk, &hlsl_src, diags)) {
        return 0;
    }

    char src_name[96];
    snprintf(src_name, sizeof(src_name), "df_%s_dbg%d_skin%d.hlsl",
             df_shader_family_name(family), dbg, sk);

    df_compiled_shader_t fresh;
    memset(&fresh, 0, sizeof(fresh));
    if (!rp_hlsl_compile_raw_source(src_name, hlsl_src, 0, &fresh, diags)) {
        free(hlsl_src);
        return 0;
    }
    free(hlsl_src);

    /* Publish to the 96-slot permutation cache under exclusive lock. */
    AcquireSRWLockExclusive(&g_perm_lock);
    CachedPermutation &slot = g_perm_cache[fam][dbg][sk];
    if (!slot.ready) {
        unsigned char *cache_vs = (unsigned char *)malloc(fresh.vs_len > 0 ? fresh.vs_len : 1u);
        unsigned char *cache_ps = (unsigned char *)malloc(fresh.ps_len > 0 ? fresh.ps_len : 1u);
        if (cache_vs && cache_ps) {
            if (fresh.vs_len > 0) memcpy(cache_vs, fresh.vs_bytecode, fresh.vs_len);
            if (fresh.ps_len > 0) memcpy(cache_ps, fresh.ps_bytecode, fresh.ps_len);
            slot.vs_bytecode = cache_vs;
            slot.vs_len = fresh.vs_len;
            slot.ps_bytecode = cache_ps;
            slot.ps_len = fresh.ps_len;
            slot.ready = 1;
        } else {
            free(cache_vs);
            free(cache_ps);
        }
    }
    ReleaseSRWLockExclusive(&g_perm_lock);

    *out_shader = fresh;
    return 1;
}
