/* ui_shell.cpp -- Phase 2 scaffold; owned by p2-ide-shell. */
#include "df_ui.h"

int df_ui_run(const df_ui_opts_t *opts, df_diag_list_t *diags)
{
    df_diag_add(diags, 0, DF_SEV_ERROR, "DF_UI_STUB",
                opts && opts->mod_dir ? opts->mod_dir : "", 0,
                "Win32 + WebView2 Desktop IDE Shell pending p2-ide-shell.");
    return 0;
}
