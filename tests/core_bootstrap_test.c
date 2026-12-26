/* core_bootstrap_test.c -- Verifies Phase 0 libsnapmap_core linkage, .studio/ Rule-46 invisibility,
 * JSON diagnostics formatting, and embedded Lua 5.4 VM startup.
 */
#define WIN32_LEAN_AND_MEAN
#include <windows.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#include "core/df_core.h"
#include "audit/df_audit.h"
#include "sim/df_sim.h"

static int g_checks = 0;
static int g_failures = 0;

#define CHECK(cond, msg) do { \
    g_checks++; \
    if (!(cond)) { \
        fprintf(stderr, "FAIL [%s:%d]: %s\n", __FILE__, __LINE__, (msg)); \
        g_failures++; \
    } \
} while (0)

static void remove_tree_ascii(const char *dir)
{
    char pattern[1200];
    WIN32_FIND_DATAA fd;
    snprintf(pattern, sizeof(pattern), "%s\\*", dir);
    HANDLE h = FindFirstFileA(pattern, &fd);
    if (h != INVALID_HANDLE_VALUE) {
        do {
            if (strcmp(fd.cFileName, ".") == 0 || strcmp(fd.cFileName, "..") == 0) continue;
            char child[1200];
            snprintf(child, sizeof(child), "%s\\%s", dir, fd.cFileName);
            if (fd.dwFileAttributes & FILE_ATTRIBUTE_DIRECTORY) remove_tree_ascii(child);
            else DeleteFileA(child);
        } while (FindNextFileA(h, &fd));
        FindClose(h);
    }
    RemoveDirectoryA(dir);
}

int main(void)
{
    char tmp_base[MAX_PATH];
    char mod_dir[MAX_PATH + 64];
    GetTempPathA(sizeof(tmp_base), tmp_base);
    snprintf(mod_dir, sizeof(mod_dir), "%sdf_boot_test_%lu", tmp_base, (unsigned long)GetCurrentProcessId());
    remove_tree_ascii(mod_dir);

    df_diag_list_t diags;
    df_diag_list_init(&diags);

    /* 1. Initialize a .studio/ mod project and put a dummy raw source inside .studio/sources/ */
    int init_ok = df_studio_init_project(mod_dir, "dfboot01", "Doomforge Bootstrap Mod", "SnapmapPlus", NULL, &diags);
    CHECK(init_ok == 1, "df_studio_init_project succeeded");

    char raw_blend[1200];
    snprintf(raw_blend, sizeof(raw_blend), "%s\\.studio\\sources\\test_raw_asset.glb", mod_dir);
    FILE *rf = NULL;
    if (fopen_s(&rf, raw_blend, "wb") == 0 && rf) {
        fwrite("glTF", 1, 4, rf);
        fclose(rf);
    }

    /* 2. Write a minimal valid mod file (scripts/main.lua) and verify Rule-46 sh_mb_build ignores .studio/! */
    char scripts_dir[1200], lua_path[1200];
    snprintf(scripts_dir, sizeof(scripts_dir), "%s\\scripts", mod_dir);
    CreateDirectoryA(scripts_dir, NULL);
    snprintf(lua_path, sizeof(lua_path), "%s\\main.lua", scripts_dir);
    FILE *lf = NULL;
    if (fopen_s(&lf, lua_path, "wb") == 0 && lf) {
        const char *code = "api = 1\nlocal M = {}\nreturn M\n";
        fwrite(code, 1, strlen(code), lf);
        fclose(lf);
    }

    df_core_ctx_t core;
    CHECK(df_core_init(&core, NULL, NULL, &diags) == 1, "df_core_init succeeded");

    df_build_summary_t sum;
    int build_ok = df_core_build_mod(&core, mod_dir, 1, &sum, &diags);
    if (!build_ok && diags.count > 0) {
        fprintf(stderr, "build diag: %s\n", diags.items[0].message);
    }
    CHECK(build_ok == 1, "Rule-46 build succeeded with .studio/sources/test_raw_asset.glb present");
    CHECK(strcmp(sum.id, "dfboot01") == 0, "Rule-46 bundle id matches mod.json");
    CHECK(strlen(sum.hash) == 64, "Rule-46 tree SHA-256 computed");

    /* 3. Verify baseline audit and Lua 5.4 simulator hooks */
    df_audit_report_t arep;
    CHECK(df_audit_mod(&core, mod_dir, NULL, &arep, &diags) == 1, "df_audit_mod passed");

    df_sim_opts_t sopts = { 120, 2, 0, 0, 42 };
    df_sim_report_t srep;
    CHECK(df_sim_mod(&core, mod_dir, &sopts, &srep, &diags) == 1, "df_sim_mod passed");
    CHECK(srep.ticks_executed == 120, "df_sim_mod executed 120 ticks");

    /* 4. Verify structured JSON diagnostic serialization */
    df_diag_add_fix(&diags, 3, DF_SEV_WARNING, "L3_TEST_FIX", "materials/foo.decl", 12,
                    "Test warning with suggested fix.", "patch_decl", "materials/foo.decl",
                    "renderParm.color2", "1 1 1 1", "Set non-zero color2");
    char *json = df_diag_list_to_json(&diags, 1);
    CHECK(json != NULL && strstr(json, "\"L3_TEST_FIX\"") != NULL, "JSON diagnostic includes code");
    CHECK(json != NULL && strstr(json, "\"suggested_fix\"") != NULL, "JSON diagnostic includes suggested_fix");
    free(json);

    df_core_shutdown(&core);
    df_diag_list_free(&diags);
    remove_tree_ascii(mod_dir);

    printf("core_bootstrap_test: %d check(s), %d failure(s)\n", g_checks, g_failures);
    return g_failures ? 1 : 0;
}
