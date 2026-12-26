/* audit_layer1.c -- Layer 1: Rule-46 Bundle & Manifest Validation.
 * Checks mod.json descriptor & salt hygiene, entry/library Lua syntax & api = 1,
 * path length <= 158 chars, prohibited shader binaries, and executes sh_mb_build
 * (which runs modlook and Graphics SDK compilers in memory without mutating disk).
 */
#include "audit_internal.h"

#include "modbundle.h"
#include "modlook.h"
#include "modprog.h"
#include "modsalt.h"
#include "modstock.h"
#include "sdk.h"
#include "script/script_compile.h"

#include <ctype.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

static int l1_stock_resolver_cb(void *u, const char *request)
{
    const df_core_ctx_t *core = (const df_core_ctx_t *)u;
    if (sh_modprog_owns(request)) return 1;
    if (!core || !core->has_doom_install) return 1;
    int ex = sh_modstock_exists(request);
    return (ex < 0) ? 1 : ex;
}

/* Extract string value for `"salt"` inside `"snapmap-plus"` in mod.json if present. */
static int extract_json_salt(const char *json, char *out_salt, size_t cap)
{
    if (out_salt && cap) out_salt[0] = '\0';
    if (!json) return 0;
    const char *blk = strstr(json, "\"snapmap-plus\"");
    const char *search = blk ? blk : json;
    const char *key = strstr(search, "\"salt\"");
    if (!key) return 0;
    const char *colon = strchr(key + 6, ':');
    if (!colon) return 0;
    const char *q1 = strchr(colon + 1, '"');
    if (!q1) return 0;
    const char *q2 = strchr(q1 + 1, '"');
    if (!q2) return 0;
    size_t n = (size_t)(q2 - (q1 + 1));
    if (out_salt && cap) {
        size_t cp = n < cap - 1 ? n : cap - 1;
        memcpy(out_salt, q1 + 1, cp);
        out_salt[cp] = '\0';
    }
    return 1;
}

static int is_entry_lua_path(const char *rel)
{
    if (!df_audit_ends_with_ci(rel, ".lua")) return 0;
    if (df_audit_starts_with_ci(rel, "scripts/")) {
        if (df_audit_starts_with_ci(rel, "scripts/lib/")) return 0;
        return 1;
    }
    const char *sub = strstr(rel, "/scripts/");
    if (sub) {
        if (df_audit_starts_with_ci(sub + 1, "scripts/lib/")) return 0;
        return 1;
    }
    return 0;
}

static int is_lib_lua_path(const char *rel)
{
    if (!df_audit_ends_with_ci(rel, ".lua")) return 0;
    if (df_audit_starts_with_ci(rel, "scripts/lib/")) return 1;
    if (strstr(rel, "/scripts/lib/") != NULL) return 1;
    return 0;
}

void df_audit_run_layer1(df_audit_ctx_t *ctx)
{
    /* Ensure libsnapmap_core compilers are registered */
    sh_mb_set_script_check(sh_script_compile_check);
    sh_mb_set_look_compiler(sh_look_compile_notes);
    sh_mb_set_sdk_compiler(sh_sdk_build_compile);

    /* 1. Check mod.json existence & salt hygiene */
    int mod_json_idx = df_audit_find_file_rel(ctx, "mod.json");
    char raw_salt[64] = {0};
    int has_salt_field = 0;

    if (mod_json_idx < 0) {
        df_diag_add(ctx->diags, 1, DF_SEV_ERROR, "L1_MISSING_MOD_JSON", "mod.json", 0,
                    "Mod folder is missing mod.json.");
    } else {
        size_t mj_len = 0;
        const char *mj = (const char *)df_audit_read_file(ctx, (size_t)mod_json_idx, &mj_len);
        if (!mj || mj_len == 0) {
            df_diag_add(ctx->diags, 1, DF_SEV_ERROR, "L1_UNREADABLE_MOD_JSON", "mod.json", 0,
                        "mod.json is empty or unreadable.");
        } else {
            has_salt_field = extract_json_salt(mj, raw_salt, sizeof(raw_salt));
            if (has_salt_field) {
                if (_stricmp(raw_salt, SH_SALT_STOCK) == 0 || !sh_salt_valid(raw_salt, strlen(raw_salt))) {
                    char msg[256];
                    snprintf(msg, sizeof(msg),
                             "Invalid mod salt '%s': Rule-46 requires 8 lowercase alphanumeric characters matching [a-z][a-z0-9]{7} (not '%s').",
                             raw_salt, SH_SALT_STOCK);
                    df_diag_add_fix(ctx->diags, 1, DF_SEV_ERROR, "L1_INVALID_MOD_SALT", "mod.json", 1, msg,
                                    "fix_mod_salt", "mod.json", raw_salt, "",
                                    "Generate a valid 8-character Rule-46 salt in mod.json.");
                } else {
                    strncpy_s(ctx->salt, sizeof(ctx->salt), raw_salt, _TRUNCATE);
                }
            }
        }
    }

    /* 2. Relative path length <= 158 chars, prohibited raw shader files, and explicit Lua compile check */
    for (size_t i = 0; i < ctx->file_count; i++) {
        const char *rel = ctx->files[i].rel_path;
        size_t rlen = strlen(rel);
        if (rlen > 158) {
            char msg[256];
            snprintf(msg, sizeof(msg),
                     "Relative path length (%zu) exceeds Snapmap+ 158-character ZIP/Windows path budget.",
                     rlen);
            df_diag_add(ctx->diags, 1, DF_SEV_ERROR, "L1_PATH_TOO_LONG", rel, 0, msg);
        }

        if (df_audit_ends_with_ci(rel, ".rp") ||
            df_audit_ends_with_ci(rel, ".vspv") ||
            df_audit_ends_with_ci(rel, ".fspv") ||
            df_audit_starts_with_ci(rel, "decls/renderprog/") ||
            df_audit_starts_with_ci(rel, "decls/renderparm/")) {
            df_diag_add(ctx->diags, 1, DF_SEV_ERROR, "L1_FORBIDDEN_SHADER_FILE", rel, 0,
                        "Mods must not carry raw renderProg/renderParm/.rp/.spv files; use Graphics SDK material types.");
        }

        if (df_audit_ends_with_ci(rel, ".lua")) {
            int is_entry = is_entry_lua_path(rel);
            int is_lib = is_lib_lua_path(rel);
            if (!is_entry && !is_lib) {
                df_diag_add(ctx->diags, 1, DF_SEV_ERROR, "L1_MISPLACED_LUA_SCRIPT", rel, 0,
                            "Lua scripts must live under scripts/<name>.lua (entry) or scripts/lib/<name>.lua (library).");
                continue;
            }
            size_t slen = 0;
            const char *stxt = (const char *)df_audit_read_file(ctx, i, &slen);
            if (!stxt) continue;

            if (is_entry) {
                long api_ver = 0;
                int api_line = 1;
                if (!sh_script_api_declared(stxt, slen, &api_ver, &api_line) || api_ver != 1) {
                    df_diag_add_fix(ctx->diags, 1, DF_SEV_ERROR, "L1_LUA_MISSING_API_1", rel,
                                    api_line > 0 ? api_line : 1,
                                    "Entry Lua script must start with 'api = 1' as its first statement.",
                                    "prepend_text", rel, "", "api = 1\n",
                                    "Prepend 'api = 1' header to entry Lua script.");
                }
            }

            int err_line = 0;
            char *what = NULL;
            char *todo = NULL;
            if (!sh_script_compile_check(rel, is_entry, stxt, slen, &err_line, &what, &todo)) {
                /* Avoid double-reporting if the only failure was missing api = 1 already flagged above */
                long api_ver = 0;
                int api_line = 1;
                int missing_api = is_entry && (!sh_script_api_declared(stxt, slen, &api_ver, &api_line) || api_ver != 1);
                if (!missing_api) {
                    char msg[512];
                    snprintf(msg, sizeof(msg), "Lua compile error: %s%s%s",
                             what ? what : "syntax error",
                             (todo && todo[0]) ? " -- " : "",
                             (todo && todo[0]) ? todo : "");
                    df_diag_add(ctx->diags, 1, DF_SEV_ERROR, "L1_LUA_SYNTAX_ERROR", rel,
                                err_line > 0 ? err_line : 1, msg);
                }
            }
            free(what);
            free(todo);
        }
    }

    /* 3. Run Rule-46 sh_mb_build (or adopt verified up-to-date .build/manifest.json when tree hash matches!) */
    if (mod_json_idx >= 0) {
        char live_tree[SH_MB_HASH_HEX + 1] = {0};
        int reused_built_manifest = 0;
        ctx->bundle_inited = 1;

        if (sh_mb_tree_hash(ctx->mod_dir, live_tree) &&
            sh_mb_load_folder(ctx->mod_dir, &ctx->bundle)) {
            if (ctx->bundle.validated &&
                ctx->bundle.rules == SH_MB_RULES &&
                ctx->bundle.tree[0] &&
                _stricmp(ctx->bundle.tree, live_tree) == 0) {
                reused_built_manifest = 1;
            } else {
                sh_mb_free(&ctx->bundle);
            }
        } else {
            sh_mb_free(&ctx->bundle);
        }

        sh_mb_resolver resolver = { l1_stock_resolver_cb, ctx->core };
        const char *build_salt = NULL;
        char temp_salt[SH_SALT_LEN + 1] = "dfaud001";
        if (!has_salt_field) {
            build_salt = temp_salt;
        }

        if (reused_built_manifest || sh_mb_build(ctx->mod_dir, build_salt, &resolver, &ctx->bundle)) {
            ctx->bundle_ok = 1;
            if (!ctx->salt[0] && ctx->bundle.id[0]) {
                strncpy_s(ctx->salt, sizeof(ctx->salt), ctx->bundle.id, _TRUNCATE);
            }
            char *salt_cause = NULL;
            if (!sh_mb_salt_paths_check(&ctx->bundle, &salt_cause)) {
                df_diag_add(ctx->diags, 1, DF_SEV_ERROR, "L1_FOREIGN_SALT_NAMESPACE", "mod.json", 0,
                            salt_cause ? salt_cause : "Carried file uses another mod's salt namespace.");
            }
            free(salt_cause);

            for (size_t w = 0; w < ctx->bundle.warning_list_count; w++) {
                if (ctx->bundle.warning_list[w] && ctx->bundle.warning_list[w][0]) {
                    df_diag_add(ctx->diags, 1, DF_SEV_WARNING, "L1_RULE46_WARNING", "mod.json", 0,
                                ctx->bundle.warning_list[w]);
                }
            }

            strncpy_s(ctx->report->build.id, sizeof(ctx->report->build.id), ctx->bundle.id, _TRUNCATE);
            strncpy_s(ctx->report->build.hash, sizeof(ctx->report->build.hash), ctx->bundle.hash, _TRUNCATE);
            ctx->report->build.file_count = ctx->bundle.file_count;
            ctx->report->build.total_size = (uint64_t)ctx->bundle.total_size;
            ctx->report->build.placeable = sh_mb_placeable(&ctx->bundle);
        } else {
            const char *cause = sh_mb_first_cause(&ctx->bundle);
            df_diag_add(ctx->diags, 1, DF_SEV_ERROR, "L1_RULE46_BUILD_ERROR", "mod.json", 0,
                        (cause && cause[0]) ? cause : "Rule-46 sh_mb_build failed.");
        }
    }
}
