/* audit_main.c -- Unified sidecar-free 7-Layer Offline idTech 6 Build-Check driver.
 * Evaluates any mod folder on disk (raw/external mods and .studio/ mods alike)
 * in < 600 ms cold / < 150 ms warm without mutual-exclusion folder skips.
 */
#define WIN32_LEAN_AND_MEAN
#include "audit_internal.h"
#include "../sim/df_sim.h"

#include <windows.h>
#include <stdlib.h>
#include <string.h>

#define DF_WARM_CACHE_SLOTS 8

typedef struct df_audit_cache_slot_s {
    int valid;
    uint64_t digest;
    df_audit_report_t report;
    df_diag_list_t diags;
} df_audit_cache_slot_t;

static SRWLOCK g_audit_cache_lock = SRWLOCK_INIT;
static df_audit_cache_slot_t g_audit_cache[DF_WARM_CACHE_SLOTS];
static size_t g_audit_cache_hand = 0;

static void clone_diag_list(df_diag_list_t *dst, const df_diag_list_t *src)
{
    if (!dst || !src) return;
    for (size_t i = 0; i < src->count; i++) {
        const df_diag_t *d = &src->items[i];
        if (d->has_fix) {
            df_diag_add_fix(dst, d->layer, d->severity, d->code, d->file, d->line, d->message,
                            d->fix.kind, d->fix.target_path, d->fix.selector,
                            d->fix.replacement, d->fix.summary);
        } else {
            df_diag_add(dst, d->layer, d->severity, d->code, d->file, d->line, d->message);
        }
    }
}

static int warm_cache_lookup(uint64_t digest, df_audit_report_t *out_report, df_diag_list_t *out_diags)
{
    int hit = 0;
    AcquireSRWLockShared(&g_audit_cache_lock);
    for (size_t i = 0; i < DF_WARM_CACHE_SLOTS; i++) {
        if (g_audit_cache[i].valid && g_audit_cache[i].digest == digest) {
            if (out_report) *out_report = g_audit_cache[i].report;
            if (out_diags) clone_diag_list(out_diags, &g_audit_cache[i].diags);
            hit = 1;
            break;
        }
    }
    ReleaseSRWLockShared(&g_audit_cache_lock);
    return hit;
}

static void warm_cache_store(uint64_t digest, const df_audit_report_t *report, const df_diag_list_t *diags)
{
    AcquireSRWLockExclusive(&g_audit_cache_lock);
    size_t slot = g_audit_cache_hand % DF_WARM_CACHE_SLOTS;
    for (size_t i = 0; i < DF_WARM_CACHE_SLOTS; i++) {
        if (g_audit_cache[i].valid && g_audit_cache[i].digest == digest) {
            slot = i;
            break;
        }
    }
    if (g_audit_cache[slot].valid) {
        df_diag_list_free(&g_audit_cache[slot].diags);
    }
    memset(&g_audit_cache[slot], 0, sizeof(g_audit_cache[slot]));
    g_audit_cache[slot].valid = 1;
    g_audit_cache[slot].digest = digest;
    g_audit_cache[slot].report = *report;
    df_diag_list_init(&g_audit_cache[slot].diags);
    clone_diag_list(&g_audit_cache[slot].diags, diags);
    if (slot == (g_audit_cache_hand % DF_WARM_CACHE_SLOTS)) g_audit_cache_hand++;
    ReleaseSRWLockExclusive(&g_audit_cache_lock);
}

static int has_lua_scripts(const df_audit_ctx_t *ctx)
{
    for (size_t i = 0; i < ctx->file_count; i++) {
        if (df_audit_ends_with_ci(ctx->files[i].rel_path, ".lua")) return 1;
    }
    return 0;
}

static void execute_single_pass(df_core_ctx_t *core, const char *mod_dir,
                                const df_audit_opts_t *opts, int max_layer,
                                df_audit_report_t *rep, df_diag_list_t *pass_diags,
                                uint64_t *out_digest, int allow_warm_cache)
{
    df_audit_ctx_t ctx;
    memset(&ctx, 0, sizeof(ctx));
    ctx.core = core;
    ctx.mod_dir = mod_dir;
    ctx.opts = opts;
    ctx.report = rep;
    ctx.diags = pass_diags;

    if (!df_audit_scan_workspace(&ctx)) {
        rep->layers_executed = 1;
        rep->passed = 0;
        df_audit_ctx_free(&ctx);
        return;
    }
    if (out_digest) *out_digest = ctx.tree_digest;

    if (allow_warm_cache && ctx.tree_digest != 0 &&
        warm_cache_lookup(ctx.tree_digest, rep, pass_diags)) {
        df_audit_ctx_free(&ctx);
        return;
    }

    df_audit_parallel_prefetch(&ctx);

    /* Layer 1: Rule-46 Bundle, Salt, Lua Syntax & api = 1, modlook & Graphics SDK */
    if (max_layer >= 1) {
        df_audit_run_layer1(&ctx);
        rep->layers_executed = 1;
    }

    /* Pre-index .bmd6skl & .bmd6anim once before Layer 2 so idDeclAF ragdoll checks
     * and Layer 3 md6Def rig closure share the exact bind-pose matrices and frame counts. */
    if (max_layer >= 2) {
        df_audit_preindex_skels_and_anims(&ctx);
        df_audit_run_layer2(&ctx);
        rep->layers_executed = 2;
    }

    /* Layer 3: Binary Format & Cross-Asset Rig/Material/World/Audio/SWF Closure */
    if (max_layer >= 3) {
        df_audit_run_layer3_rig_img(&ctx);
        df_audit_run_layer3_world_media(&ctx);
        rep->layers_executed = 3;
    }

    /* Layer 4: 7-Mode Serving & Multi-Mod Collision Parity */
    if (max_layer >= 4) {
        df_audit_run_layer4(&ctx);
        rep->layers_executed = 4;
    }

    /* Layer 5: Skeletal-Coupled Embedded Lua 5.4.9 Solo Runtime Verification */
    if (max_layer >= 5) {
        if (has_lua_scripts(&ctx) && pass_diags->error_count == 0) {
            /* Run fast 60-tick skeletal-coupled solo verification in Layer 5 (or full 2-peer in Layer 6 when check_coop) */
            if (!(max_layer >= 6 && opts && opts->check_coop)) {
                df_sim_opts_t sim_opts = { 60, 1, 0, 0, 0xDF510001u };
                df_sim_report_t sim_rep;
                df_sim_mod(core, mod_dir, &sim_opts, &sim_rep, pass_diags);
            }
        }
        rep->layers_executed = 5;
    }

    /* Layer 6: Static Co-op Contract (even on decl-only mods!) + 2-Peer Chaos Simulation */
    if (max_layer >= 6) {
        if (opts && opts->check_coop) {
            df_audit_run_layer6_static(&ctx);
            if (has_lua_scripts(&ctx)) {
                df_sim_opts_t coop_opts = { 90, 2, 10, 15, 0xDFC00902u };
                df_sim_report_t coop_rep;
                df_sim_mod(core, mod_dir, &coop_opts, &coop_rep, pass_diags);
            }
        }
        rep->layers_executed = 6;
    }

    /* Layer 7: Static 12-Counter SnapMap 5-Meter Budget & VK/GL Limits */
    if (max_layer >= 7) {
        df_audit_run_layer7(&ctx);
        rep->layers_executed = 7;
    }

    rep->passed = (pass_diags->error_count == 0) ? 1 : 0;

    if (allow_warm_cache && ctx.tree_digest != 0) {
        warm_cache_store(ctx.tree_digest, rep, pass_diags);
    }

    df_audit_ctx_free(&ctx);
}

int df_audit_mod(df_core_ctx_t *core, const char *mod_dir,
                 const df_audit_opts_t *opts, df_audit_report_t *out_report,
                 df_diag_list_t *diags)
{
    LARGE_INTEGER freq, t0, t1;
    QueryPerformanceFrequency(&freq);
    QueryPerformanceCounter(&t0);

    df_audit_opts_t def_opts = { 1, 0, 0, 7 };
    if (!opts) opts = &def_opts;
    int max_layer = (opts->max_layer <= 0 || opts->max_layer > 7) ? 7 : opts->max_layer;

    df_audit_report_t local_rep;
    memset(&local_rep, 0, sizeof(local_rep));

    if (!mod_dir || !mod_dir[0]) {
        df_diag_add(diags, 1, DF_SEV_ERROR, "L1_INVALID_MOD_DIR", "", 0,
                    "mod_dir argument is NULL or empty.");
        if (out_report) *out_report = local_rep;
        return 0;
    }

    /* Support being passed an uninitialized/NULL core by initializing an ephemeral core context */
    df_core_ctx_t temp_core;
    int owns_temp_core = 0;
    if (!core || !core->initialized) {
        memset(&temp_core, 0, sizeof(temp_core));
        df_core_init(&temp_core, NULL, NULL, NULL);
        core = &temp_core;
        owns_temp_core = 1;
    }

    df_diag_list_t pass_diags;
    df_diag_list_init(&pass_diags);

    uint64_t digest = 0;
    int allow_cache = (!opts->apply_safe_fixes) ? 1 : 0;
    execute_single_pass(core, mod_dir, opts, max_layer, &local_rep, &pass_diags, &digest, allow_cache);

    /* Deterministic --fix auto-repair loop: apply machine-applicable fixes and re-audit cleanly! */
    if (opts->apply_safe_fixes && pass_diags.count > 0) {
        df_audit_ctx_t fix_ctx;
        memset(&fix_ctx, 0, sizeof(fix_ctx));
        fix_ctx.core = core;
        fix_ctx.mod_dir = mod_dir;
        fix_ctx.opts = opts;
        df_audit_scan_workspace(&fix_ctx);
        int fixed = df_audit_apply_fixes(&fix_ctx, &pass_diags);
        df_audit_ctx_free(&fix_ctx);

        if (fixed > 0) {
            df_diag_list_free(&pass_diags);
            df_diag_list_init(&pass_diags);
            memset(&local_rep, 0, sizeof(local_rep));
            execute_single_pass(core, mod_dir, opts, max_layer, &local_rep, &pass_diags, &digest, 0);
            local_rep.fixes_applied = fixed;
            if (digest != 0) warm_cache_store(digest, &local_rep, &pass_diags);
        }
    }

    if (diags) {
        clone_diag_list(diags, &pass_diags);
    }
    df_diag_list_free(&pass_diags);

    if (owns_temp_core) {
        df_core_shutdown(&temp_core);
    }

    QueryPerformanceCounter(&t1);
    local_rep.elapsed_ms = (double)(t1.QuadPart - t0.QuadPart) * 1000.0 / (double)freq.QuadPart;

    if (out_report) *out_report = local_rep;
    return local_rep.passed;
}
