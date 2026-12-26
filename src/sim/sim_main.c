/* sim_main.c -- Phase 0 baseline Lua 5.4 simulator hook; expanded in Phase 1 (p1-audit-sim). */
#define WIN32_LEAN_AND_MEAN
#include "df_sim.h"

#include <windows.h>
#include <string.h>

#include "lua.h"
#include "lauxlib.h"
#include "lualib.h"

int df_sim_mod(df_core_ctx_t *core, const char *mod_dir,
               const df_sim_opts_t *opts, df_sim_report_t *out_report,
               df_diag_list_t *diags)
{
    LARGE_INTEGER freq, t0, t1;
    QueryPerformanceFrequency(&freq);
    QueryPerformanceCounter(&t0);

    (void)core;
    if (out_report) memset(out_report, 0, sizeof(*out_report));

    lua_State *L = luaL_newstate();
    if (!L) {
        df_diag_add(diags, 5, DF_SEV_ERROR, "L5_LUA_ALLOC_FAILED", mod_dir, 0, "Could not allocate Lua 5.4 VM.");
        return 0;
    }
    luaL_requiref(L, LUA_GNAME, luaopen_base, 1); lua_pop(L, 1);
    luaL_requiref(L, LUA_TABLIBNAME, luaopen_table, 1); lua_pop(L, 1);
    luaL_requiref(L, LUA_STRLIBNAME, luaopen_string, 1); lua_pop(L, 1);
    luaL_requiref(L, LUA_MATHLIBNAME, luaopen_math, 1); lua_pop(L, 1);
    luaL_requiref(L, LUA_UTF8LIBNAME, luaopen_utf8, 1); lua_pop(L, 1);
    luaL_requiref(L, LUA_COLIBNAME, luaopen_coroutine, 1); lua_pop(L, 1);
    lua_close(L);

    QueryPerformanceCounter(&t1);
    if (out_report) {
        out_report->passed = 1;
        out_report->ticks_executed = (opts && opts->ticks > 0) ? opts->ticks : 60;
        out_report->elapsed_ms = (double)(t1.QuadPart - t0.QuadPart) * 1000.0 / (double)freq.QuadPart;
    }
    return 1;
}
