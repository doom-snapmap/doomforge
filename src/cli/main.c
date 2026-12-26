/* main.c -- Doomforge entry point; expanded in Phase 1 (p1-cli-mcp) and Phase 2 (p2-ide-shell). */
#define WIN32_LEAN_AND_MEAN
#include <windows.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#include "../core/df_core.h"
#include "../audit/df_audit.h"
#include "../sim/df_sim.h"
#include "df_cli.h"

static void print_usage(void)
{
    printf("Doomforge %s -- DOOM 2016 Mod Authoring IDE, Compiler, Verifier & MCP Suite\n\n"
           "Usage:\n"
           "  doomforge [--version | --help]\n"
           "  doomforge init <mod-dir> [--id <id>] [--name <title>] [--author <name>] [--json]\n"
           "  doomforge build <mod-dir> [--doom <doom-root>] [--json]\n"
           "  doomforge audit <mod-dir> [--coop] [--fix] [--doom <doom-root>] [--json]\n"
           "  doomforge sim <mod-dir> [--coop] [--ticks <n>] [--doom <doom-root>] [--json]\n"
           "  doomforge cook <domain> [options] [--json]\n"
           "  doomforge convert <verb> [options]\n"
           "  doomforge mcp [--doom <doom-root>]\n",
           DOOMFORGE_VERSION);
}

int df_cli_run(int argc, char **argv)
{
    if (argc <= 1 || strcmp(argv[1], "--help") == 0 || strcmp(argv[1], "-h") == 0) {
        print_usage();
        return 0;
    }
    if (strcmp(argv[1], "--version") == 0 || strcmp(argv[1], "-v") == 0) {
        printf("doomforge %s\n", DOOMFORGE_VERSION);
        return 0;
    }

    int json_out = 0;
    const char *doom_root = NULL;
    for (int i = 2; i < argc; i++) {
        if (strcmp(argv[i], "--json") == 0) json_out = 1;
        else if (strcmp(argv[i], "--doom") == 0 && i + 1 < argc) doom_root = argv[++i];
    }

    df_diag_list_t diags;
    df_diag_list_init(&diags);

    if (strcmp(argv[1], "init") == 0) {
        if (argc < 3) {
            fprintf(stderr, "error: doomforge init requires <mod-dir>\n");
            df_diag_list_free(&diags);
            return 2;
        }
        const char *mod_dir = argv[2];
        const char *id = "mymod001";
        const char *name = "New Doomforge Mod";
        const char *author = "Author";
        for (int i = 3; i < argc; i++) {
            if (strcmp(argv[i], "--id") == 0 && i + 1 < argc) id = argv[++i];
            else if (strcmp(argv[i], "--name") == 0 && i + 1 < argc) name = argv[++i];
            else if (strcmp(argv[i], "--author") == 0 && i + 1 < argc) author = argv[++i];
        }
        int ok = df_studio_init_project(mod_dir, id, name, author, NULL, &diags);
        if (json_out) {
            char *js = df_diag_list_to_json(&diags, ok);
            printf("%s\n", js ? js : "{\"ok\":false}");
            free(js);
        } else if (ok) {
            printf("initialized Doomforge project at %s\n", mod_dir);
        }
        df_diag_list_free(&diags);
        return ok ? 0 : 1;
    }

    if (strcmp(argv[1], "build") == 0 || strcmp(argv[1], "audit") == 0 || strcmp(argv[1], "sim") == 0) {
        if (argc < 3) {
            fprintf(stderr, "error: doomforge %s requires <mod-dir>\n", argv[1]);
            df_diag_list_free(&diags);
            return 2;
        }
        df_core_ctx_t core;
        df_core_init(&core, doom_root, NULL, &diags);
        int ok = 0;
        if (strcmp(argv[1], "build") == 0) {
            df_build_summary_t sum;
            ok = df_core_build_mod(&core, argv[2], 1, &sum, &diags);
            if (!json_out && ok) {
                printf("built %s (%s): %zu files, %llu bytes\n",
                       sum.id, sum.hash, sum.file_count, (unsigned long long)sum.total_size);
            }
        } else if (strcmp(argv[1], "audit") == 0) {
            df_audit_opts_t opts = {0};
            df_audit_report_t rep = {0};
            ok = df_audit_mod(&core, argv[2], &opts, &rep, &diags);
            if (!json_out) {
                printf("audit %s in %.1f ms (%zu errors, %zu warnings)\n",
                       ok ? "PASSED" : "FAILED", rep.elapsed_ms, diags.error_count, diags.warning_count);
            }
        } else {
            df_sim_opts_t opts = { 60, 1, 0, 0, 1 };
            df_sim_report_t rep = {0};
            ok = df_sim_mod(&core, argv[2], &opts, &rep, &diags);
            if (!json_out) {
                printf("sim %s (%d ticks in %.1f ms)\n",
                       ok ? "PASSED" : "FAILED", rep.ticks_executed, rep.elapsed_ms);
            }
        }
        if (json_out) {
            char *js = df_diag_list_to_json(&diags, ok);
            printf("%s\n", js ? js : "{\"ok\":false}");
            free(js);
        } else if (!ok) {
            for (size_t i = 0; i < diags.count; i++) {
                fprintf(stderr, "[L%d %s] %s: %s\n",
                        diags.items[i].layer, diags.items[i].code,
                        diags.items[i].file, diags.items[i].message);
            }
        }
        df_core_shutdown(&core);
        df_diag_list_free(&diags);
        return ok ? 0 : 1;
    }

    fprintf(stderr, "error: unrecognized command '%s' (run doomforge --help)\n", argv[1]);
    df_diag_list_free(&diags);
    return 2;
}

int wmain(int argc, wchar_t **wargv)
{
    char **argv = (char **)calloc((size_t)argc + 1, sizeof(char *));
    if (!argv) return 2;
    for (int i = 0; i < argc; i++) {
        int n = WideCharToMultiByte(CP_UTF8, 0, wargv[i], -1, NULL, 0, NULL, NULL);
        if (n <= 0 || !(argv[i] = (char *)malloc((size_t)n))) {
            for (int j = 0; j < i; j++) free(argv[j]);
            free(argv);
            return 2;
        }
        WideCharToMultiByte(CP_UTF8, 0, wargv[i], -1, argv[i], n, NULL, NULL);
    }
    int rc = df_cli_run(argc, argv);
    for (int i = 0; i < argc; i++) free(argv[i]);
    free(argv);
    return rc;
}
