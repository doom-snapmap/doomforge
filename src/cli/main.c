/* main.c -- Doomforge UTF-16 wmain entry point delegating to df_cli_run. */
#define WIN32_LEAN_AND_MEAN
#include <windows.h>
#include <stdlib.h>

#include "df_cli.h"

int wmain(int argc, wchar_t **wargv)
{
    char **argv;
    int i;
    int rc;

    argv = (char **)calloc((size_t)argc + 1, sizeof(char *));
    if (!argv) return 2;

    for (i = 0; i < argc; i++) {
        int n = WideCharToMultiByte(CP_UTF8, 0, wargv[i], -1, NULL, 0, NULL, NULL);
        if (n <= 0 || !(argv[i] = (char *)malloc((size_t)n))) {
            int j;
            for (j = 0; j < i; j++) free(argv[j]);
            free(argv);
            return 2;
        }
        WideCharToMultiByte(CP_UTF8, 0, wargv[i], -1, argv[i], n, NULL, NULL);
    }

    rc = df_cli_run(argc, argv);

    for (i = 0; i < argc; i++) free(argv[i]);
    free(argv);
    return rc;
}
