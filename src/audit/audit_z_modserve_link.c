/* audit_z_modserve_link.c -- Pure offline fallback definitions for the 9 symbols
 * referenced by modserve*.obj under -DSH_MODSERVE_PURE when module_catalog.c,
 * editor_sheets.c, and map_cvars.c are not compiled into doomforge_lib.lib.
 * Kept in an isolated translation unit with no direct callers so static archiving
 * pulls it only when no other object defines these symbols.
 */
#include "editor_sheets.h"
#include "map_cvars.h"
#include "modserve_internal.h"

#include <string.h>

int ms_prepare_modules(ms_index *x, const ms_index *old)
{
    (void)x;
    (void)old;
    return 1;
}

int ms_module_model(const ms_index *x, int root)
{
    (void)x;
    (void)root;
    return -1;
}

int sh_editor_sheets_apply(sh_dt *tree, const sh_editor_sheet_source *sources, size_t count)
{
    (void)tree;
    (void)sources;
    (void)count;
    return 0;
}

uint64_t sh_editor_sheets_preferences_key(const sh_editor_sheet_source *sources, size_t count)
{
    (void)sources;
    (void)count;
    return 0;
}

int sh_map_cvar_same(const char *a, const char *b)
{
    return strcmp(a ? a : "", b ? b : "") == 0;
}

int sh_map_cvar_hold(enum sh_cvar_owner owner, const char *name, const char *before,
                     const char *value, sh_cvar_setter set, void *context)
{
    (void)owner;
    (void)before;
    return set ? set(context, name, value) : 1;
}

const char *sh_map_cvar_restore_to(enum sh_cvar_owner owner, const char *name, const char *now)
{
    (void)owner;
    (void)name;
    (void)now;
    return NULL;
}

void sh_map_cvar_release(enum sh_cvar_owner owner, const char *name)
{
    (void)owner;
    (void)name;
}

void sh_map_cvars_flush(void)
{
}
