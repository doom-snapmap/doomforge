/* audit_main.c -- Phase 0 baseline Layer-1 Rule-46 audit; expanded to all 7 layers in Phase 1 (p1-audit-sim). */
#define WIN32_LEAN_AND_MEAN
#include "df_audit.h"

#include <windows.h>
#include <string.h>

int df_audit_mod(df_core_ctx_t *core, const char *mod_dir,
                 const df_audit_opts_t *opts, df_audit_report_t *out_report,
                 df_diag_list_t *diags)
{
    LARGE_INTEGER freq, t0, t1;
    QueryPerformanceFrequency(&freq);
    QueryPerformanceCounter(&t0);

    (void)opts;
    if (out_report) memset(out_report, 0, sizeof(*out_report));

    df_build_summary_t build;
    int ok = df_core_build_mod(core, mod_dir, 0, &build, diags);

    QueryPerformanceCounter(&t1);
    if (out_report) {
        out_report->passed = ok && (!diags || diags->error_count == 0);
        out_report->layers_executed = 1;
        out_report->build = build;
        out_report->elapsed_ms = (double)(t1.QuadPart - t0.QuadPart) * 1000.0 / (double)freq.QuadPart;
    }
    return ok && (!diags || diags->error_count == 0);
}
