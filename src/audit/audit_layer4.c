/* audit_layer4.c -- Layer 4: 7-Mode Serving & Multi-Mod Collision Parity.
 * Drives modserve (-DSH_MODSERVE_PURE) in process without mutating mod_dir to verify:
 * 1. Editor & Gameplay decl registration plans (sh_modserve_plan_editor, sh_modserve_plan_bundles)
 *    have zero blocked steps;
 * 2. Graphics SDK / modlook derived assets resolve across author/player serving modes;
 * 3. Cross-mod request path, decl name, and salt collisions across core->mods_root
 *    when opts->check_all_installed is set.
 */
#define WIN32_LEAN_AND_MEAN
#include "audit_internal.h"

#include "modbundle.h"
#include "modlook.h"
#include "modprog.h"
#include "modserve.h"
#include "modstock.h"
#include "sdk.h"

#include <windows.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

static int l4_stock_resolver_cb(void *u, const char *request)
{
    const df_core_ctx_t *core = (const df_core_ctx_t *)u;
    if (sh_modprog_owns(request)) return 1;
    if (!core || !core->has_doom_install) return 1;
    int ex = sh_modstock_exists(request);
    return (ex < 0) ? 1 : ex;
}

static char g_stage_id[65];
static char g_stage_dir[1200];
static int g_stage_active;

static size_t l4_workshop_cb(sh_modserve_workshop_fn fn, void *context)
{
    if (!g_stage_active || !g_stage_dir[0]) return 0;
    fn(context, g_stage_id, g_stage_dir);
    return 1;
}

/* Stage a tiny read-only 2-file descriptor directory (mod.json + .build\manifest.json) in %TEMP%
 * when auditing an unbuilt or out-of-tree mod folder so mod_dir itself is NEVER mutated!
 */
static int create_ephemeral_stage(const df_audit_ctx_t *ctx, char *out_dir, size_t cap)
{
    out_dir[0] = '\0';
    if (!ctx->bundle_inited || !ctx->bundle_ok || !ctx->bundle.canonical) return 0;

    char tmp_base[MAX_PATH];
    DWORD tn = GetTempPathA((DWORD)sizeof(tmp_base), tmp_base);
    if (!tn || tn >= sizeof(tmp_base)) return 0;

    static volatile LONG s_seq = 0;
    LONG seq = InterlockedIncrement(&s_seq);
    snprintf(out_dir, cap, "%sdf_l4_stage_%lu_%ld", tmp_base, (unsigned long)GetCurrentProcessId(), (long)seq);
    if (!CreateDirectoryA(out_dir, NULL) && GetLastError() != ERROR_ALREADY_EXISTS) return 0;

    char build_sub[1260];
    snprintf(build_sub, sizeof(build_sub), "%s\\.build", out_dir);
    CreateDirectoryA(build_sub, NULL);

    /* Write mod.json with spliced builder block */
    int mj_idx = df_audit_find_file_rel(ctx, "mod.json");
    size_t raw_len = 0;
    const char *raw_mj = mj_idx >= 0 ? (const char *)df_audit_read_file((df_audit_ctx_t *)ctx, (size_t)mj_idx, &raw_len) : NULL;
    size_t full_mj_len = 0;
    char *full_mj = sh_mb_modjson_text(&ctx->bundle, raw_mj, raw_len, &full_mj_len);
    if (!full_mj) {
        RemoveDirectoryA(build_sub);
        RemoveDirectoryA(out_dir);
        out_dir[0] = '\0';
        return 0;
    }

    char mj_path[1260], mf_path[1260];
    snprintf(mj_path, sizeof(mj_path), "%s\\mod.json", out_dir);
    snprintf(mf_path, sizeof(mf_path), "%s\\.build\\manifest.json", out_dir);

    int ok = 0;
    FILE *fp = NULL;
    if (fopen_s(&fp, mj_path, "wb") == 0 && fp) {
        fwrite(full_mj, 1, full_mj_len, fp);
        fclose(fp);
        fp = NULL;
        if (fopen_s(&fp, mf_path, "wb") == 0 && fp) {
            fwrite(ctx->bundle.canonical, 1, ctx->bundle.canonical_len, fp);
            fclose(fp);
            ok = 1;
        }
    }
    free(full_mj);

    if (!ok) {
        DeleteFileA(mf_path);
        DeleteFileA(mj_path);
        RemoveDirectoryA(build_sub);
        RemoveDirectoryA(out_dir);
        out_dir[0] = '\0';
    }
    return ok;
}

static void cleanup_ephemeral_stage(const char *stage_dir)
{
    if (!stage_dir || !stage_dir[0]) return;
    char p[1260];
    snprintf(p, sizeof(p), "%s\\.build\\manifest.json", stage_dir);
    DeleteFileA(p);
    snprintf(p, sizeof(p), "%s\\.build", stage_dir);
    RemoveDirectoryA(p);
    snprintf(p, sizeof(p), "%s\\mod.json", stage_dir);
    DeleteFileA(p);
    RemoveDirectoryA(stage_dir);
}

typedef struct l4_bundle_obs_s {
    df_audit_ctx_t *ctx;
    const char *target_id;
    const char *target_hash;
    int target_admitted;
} l4_bundle_obs_t;

static void l4_each_bundle_cb(void *u, const char *id, const char *hash, int admitted,
                              const char *cause, int files, int place)
{
    l4_bundle_obs_t *obs = (l4_bundle_obs_t *)u;
    (void)files;
    if (place) return;
    if (obs->target_hash[0] && hash && _stricmp(hash, obs->target_hash) == 0) {
        if (admitted) {
            obs->target_admitted = 1;
        } else {
            char msg[384];
            snprintf(msg, sizeof(msg), "modserve refused bundle '%s': %s",
                     id ? id : "", (cause && cause[0]) ? cause : "unadmitted");
            df_diag_add(obs->ctx->diags, 4, DF_SEV_ERROR, "L4_MODSERVE_BUNDLE_REFUSED", "mod.json", 0, msg);
        }
    }
}

static int norm_dir_same(const char *a, const char *b)
{
    if (!a || !b) return 0;
    char na[MAX_PATH], nb[MAX_PATH];
    DWORD la = GetFullPathNameA(a, MAX_PATH, na, NULL);
    DWORD lb = GetFullPathNameA(b, MAX_PATH, nb, NULL);
    const char *sa = (la > 0 && la < MAX_PATH) ? na : a;
    const char *sb = (lb > 0 && lb < MAX_PATH) ? nb : b;
    size_t n1 = strlen(sa), n2 = strlen(sb);
    while (n1 > 0 && (sa[n1 - 1] == '\\' || sa[n1 - 1] == '/')) n1--;
    while (n2 > 0 && (sb[n2 - 1] == '\\' || sb[n2 - 1] == '/')) n2--;
    return n1 == n2 && _strnicmp(sa, sb, n1) == 0;
}

/* Direct scan of sibling mod folders in core->mods_root when check_all_installed is set:
 * catches cross-mod collisions on BOTH pre-built AND unbuilt sibling mod folders!
 */
static void check_sibling_mods_root_collisions(df_audit_ctx_t *ctx)
{
    if (!ctx->core || !ctx->core->mods_root[0] || !ctx->bundle_inited) return;
    DWORD attr = GetFileAttributesA(ctx->core->mods_root);
    if (attr == INVALID_FILE_ATTRIBUTES || !(attr & FILE_ATTRIBUTE_DIRECTORY)) return;

    char pat[1300];
    snprintf(pat, sizeof(pat), "%s\\*", ctx->core->mods_root);
    WIN32_FIND_DATAA fd;
    HANDLE h = FindFirstFileExA(pat, FindExInfoBasic, &fd, FindExSearchNameMatch, NULL, 0);
    if (h == INVALID_HANDLE_VALUE) return;

    do {
        if (!(fd.dwFileAttributes & FILE_ATTRIBUTE_DIRECTORY)) continue;
        if (strcmp(fd.cFileName, ".") == 0 || strcmp(fd.cFileName, "..") == 0 || fd.cFileName[0] == '.') continue;

        char sib_dir[1300];
        snprintf(sib_dir, sizeof(sib_dir), "%s\\%s", ctx->core->mods_root, fd.cFileName);
        if (norm_dir_same(sib_dir, ctx->mod_dir)) continue;

        char sib_mj[1340];
        snprintf(sib_mj, sizeof(sib_mj), "%s\\mod.json", sib_dir);
        if (GetFileAttributesA(sib_mj) == INVALID_FILE_ATTRIBUTES) continue;

        sh_mb_bundle sib;
        int loaded = sh_mb_load_folder(sib_dir, &sib);
        if (!loaded) {
            /* Unbuilt sibling folder in mods_root: build in-memory to inspect its requests & salt */
            sh_mb_resolver resolver = { l4_stock_resolver_cb, ctx->core };
            sh_mb_free(&sib);
            loaded = sh_mb_build(sib_dir, NULL, &resolver, &sib);
        }
        if (loaded) {
            if (ctx->bundle.id[0] && sib.id[0] && _stricmp(ctx->bundle.id, sib.id) == 0) {
                char msg[384];
                snprintf(msg, sizeof(msg),
                         "Cross-mod salt collision: installed mod folder '%s' shares salt '%s' with this mod.",
                         fd.cFileName, sib.id);
                df_diag_add(ctx->diags, 4, DF_SEV_ERROR, "L4_CROSS_MOD_SALT_COLLISION", "mod.json", 0, msg);
            } else {
                for (size_t i = 0; i < ctx->bundle.file_count; i++) {
                    const sh_mb_file *af = &ctx->bundle.files[i];
                    if (!af->request || af->absent || af->stock || af->edited) continue;
                    for (size_t j = 0; j < sib.file_count; j++) {
                        const sh_mb_file *bf = &sib.files[j];
                        if (!bf->request || bf->absent || bf->stock || bf->edited) continue;
                        if (_stricmp(af->request, bf->request) == 0 &&
                            strcmp(af->blob, bf->blob) != 0) {
                            char msg[420];
                            snprintf(msg, sizeof(msg),
                                     "Cross-mod request/decl collision on '%s' between this mod ('%s') and installed mod '%s' ('%s').",
                                     af->request, af->path ? af->path : "",
                                     fd.cFileName, bf->path ? bf->path : "");
                            df_diag_add(ctx->diags, 4, DF_SEV_ERROR, "L4_CROSS_MOD_PATH_COLLISION",
                                        af->path ? af->path : "mod.json", 0, msg);
                        }
                    }
                }
            }
        }
        sh_mb_free(&sib);
    } while (FindNextFileA(h, &fd));

    FindClose(h);
}

void df_audit_run_layer4(df_audit_ctx_t *ctx)
{
    if (!ctx->bundle_inited || !ctx->bundle_ok) return;

    sh_modserve_set_material_filter(sh_sdk_serve_compile);
    sh_modserve_set_entity_rows_provider(sh_sdk_entity_rows);
    sh_modserve_set_product_owner(sh_modprog_owns);
    sh_modserve_set_product_reader(sh_modprog_read);

    char stage_dir[1200] = {0};
    char empty_root[1200] = {0};
    if (!create_ephemeral_stage(ctx, stage_dir, sizeof(stage_dir))) return;

    /* Create an empty directory for single-mod isolated modserve verification when !check_all_installed */
    snprintf(empty_root, sizeof(empty_root), "%s_empty_root", stage_dir);
    CreateDirectoryA(empty_root, NULL);

    strncpy_s(g_stage_id, sizeof(g_stage_id), ctx->bundle.id, _TRUNCATE);
    strncpy_s(g_stage_dir, sizeof(g_stage_dir), stage_dir, _TRUNCATE);
    g_stage_active = 1;
    sh_modserve_set_workshop_source(l4_workshop_cb);

    const char *index_root = (ctx->opts && ctx->opts->check_all_installed &&
                              ctx->core && ctx->core->mods_root[0])
                             ? ctx->core->mods_root
                             : empty_root;

    int admitted = sh_modserve_index_build(index_root);
    if (admitted < 0) {
        df_diag_add(ctx->diags, 4, DF_SEV_ERROR, "L4_MODSERVE_INDEX_FAILED", "mod.json", 0,
                    "sh_modserve_index_build failed to construct serving table.");
    } else {
        l4_bundle_obs_t obs = { ctx, ctx->bundle.id, ctx->bundle.hash, 0 };
        sh_modserve_each_bundle(l4_each_bundle_cb, &obs);

        /* 1. Verify Editor decl registration plan (Toybox / preview modes) */
        sh_modserve_plan ed_plan = {0};
        if (sh_modserve_plan_editor(&ed_plan) >= 0) {
            for (int s = 0; s < ed_plan.count; s++) {
                const sh_modserve_step *st = &ed_plan.steps[s];
                if (st->blocked && st->bundle_id && _stricmp(st->bundle_id, ctx->bundle.id) == 0) {
                    char msg[384];
                    snprintf(msg, sizeof(msg),
                             "Editor registration step '%s/%s' is blocked: %s",
                             st->type ? st->type : "", st->name ? st->name : "", st->blocked);
                    df_diag_add(ctx->diags, 4, DF_SEV_ERROR, "L4_EDITOR_PLAN_BLOCKED", "mod.json", 0, msg);
                }
            }
            sh_modserve_plan_free(&ed_plan);
        }

        /* 2. Verify Gameplay bundle decl registration plan (Play / Co-op / Published modes) */
        const char *bhashes[1] = { ctx->bundle.hash };
        int unknown = 0;
        sh_modserve_plan play_plan = {0};
        if (sh_modserve_plan_bundles(bhashes, 1, &play_plan, &unknown) >= 0) {
            for (int s = 0; s < play_plan.count; s++) {
                const sh_modserve_step *st = &play_plan.steps[s];
                if (st->blocked) {
                    char msg[384];
                    snprintf(msg, sizeof(msg),
                             "Gameplay registration step '%s/%s' is blocked: %s",
                             st->type ? st->type : "", st->name ? st->name : "", st->blocked);
                    df_diag_add(ctx->diags, 4, DF_SEV_ERROR, "L4_GAMEPLAY_PLAN_BLOCKED", "mod.json", 0, msg);
                }
            }
            sh_modserve_plan_free(&play_plan);
        }

        /* 3. Verify modserve conflict table when check_all_installed is enabled */
        if (ctx->opts && ctx->opts->check_all_installed) {
            for (size_t i = 0; i < ctx->bundle.file_count; i++) {
                const sh_mb_file *bf = &ctx->bundle.files[i];
                if (!bf->request) continue;
                sh_modserve_conflict cf;
                if (sh_modserve_conflict_info(bf->request, &cf) && !cf.composed) {
                    char msg[420];
                    snprintf(msg, sizeof(msg),
                             "modserve multi-mod conflict on '%s' across %d providers (%s).",
                             bf->request, cf.count, cf.providers ? cf.providers : "installed mods");
                    df_diag_add(ctx->diags, 4, DF_SEV_ERROR, "L4_MODSERVE_PATH_CONFLICT",
                                bf->path ? bf->path : "mod.json", 0, msg);
                }
            }
        }
    }

    /* Reset workshop hook and clean up ephemeral temp files */
    g_stage_active = 0;
    g_stage_dir[0] = '\0';
    sh_modserve_set_workshop_source(NULL);
    sh_modserve_index_build(empty_root);
    sh_modserve_index_retire();

    RemoveDirectoryA(empty_root);
    cleanup_ephemeral_stage(stage_dir);

    /* Direct sibling cross-mod collision scan (also catches unbuilt folders in mods_root) */
    if (ctx->opts && ctx->opts->check_all_installed) {
        check_sibling_mods_root_collisions(ctx);
    }
}
