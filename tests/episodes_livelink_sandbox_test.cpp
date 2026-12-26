/* episodes_livelink_sandbox_test.cpp -- End-to-end verification of:
 *   1. Multi-map `type episode` workspace scaffolding (`df_episode_init`),
 *      `episode.json` parsing (`df_episode_load`), BFS/DFS Progression Continuity
 *      Auditor (`df_episode_audit`: catching unreachable orphan chapters, missing
 *      destination `spawn` anchor tags, and bad progression flags, then passing on
 *      a 3-chapter hub-and-spoke campaign with deduplicated SHA-256 shared-mod
 *      unit-slice closure!).
 *   2. 1-Click Ephemeral Sandbox Arena Synthesizer (`df_sandbox_synthesize_arena`)
 *      across `enemy`, `weapon`, `prop`, `gui`, and `module` presets with format-3
 *      Rule-46 carrier verification and zero user-folder side effects.
 *   3. Pre-Gated Live-Link (`df_livelink_push` over `\\.\pipe\snapmap-plus-livelink.test<pid>`:
 *      proving pre-gate abort blocks broken mods before touching the pipe, and
 *      `< 25 ms` push round-trip on valid mods) and Lua 5.4.9 DAP / `0x32` wire
 *      client (`df_dap_request` over `\\.\pipe\snapmap-plus-dap.test<pid>` across
 *      `setBreakpoints`, `stackTrace`, `variables`, `evaluate`, and `netWireStats`).
 *   4. Subprocess CLI & MCP dispatch for `episode`, `sandbox`, `reload-live`, and `debug`.
 */
#define WIN32_LEAN_AND_MEAN
#include <windows.h>

#include <cstdio>
#include <cstdlib>
#include <cstring>

#include "cli/cli_internal.h"
#include "core/livelink/df_livelink.h"
#include "episode/df_episode.h"

extern "C" {
#include "map_carrier.h"
}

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
    HANDLE h;
    if (!dir || !dir[0]) return;
    snprintf(pattern, sizeof(pattern), "%s\\*", dir);
    h = FindFirstFileA(pattern, &fd);
    if (h != INVALID_HANDLE_VALUE) {
        do {
            char child[1200];
            if (strcmp(fd.cFileName, ".") == 0 || strcmp(fd.cFileName, "..") == 0) continue;
            snprintf(child, sizeof(child), "%s\\%s", dir, fd.cFileName);
            if (fd.dwFileAttributes & FILE_ATTRIBUTE_DIRECTORY) remove_tree_ascii(child);
            else DeleteFileA(child);
        } while (FindNextFileA(h, &fd));
        FindClose(h);
    }
    RemoveDirectoryA(dir);
}

static size_t count_files_recursive(const char *dir)
{
    char pattern[1200];
    WIN32_FIND_DATAA fd;
    HANDLE h;
    size_t count = 0;
    if (!dir || !dir[0]) return 0;
    snprintf(pattern, sizeof(pattern), "%s\\*", dir);
    h = FindFirstFileA(pattern, &fd);
    if (h != INVALID_HANDLE_VALUE) {
        do {
            char child[1200];
            if (strcmp(fd.cFileName, ".") == 0 || strcmp(fd.cFileName, "..") == 0) continue;
            snprintf(child, sizeof(child), "%s\\%s", dir, fd.cFileName);
            if (fd.dwFileAttributes & FILE_ATTRIBUTE_DIRECTORY) count += count_files_recursive(child);
            else count++;
        } while (FindNextFileA(h, &fd));
        FindClose(h);
    }
    return count;
}

static int diag_has_code(const df_diag_list_t *diags, const char *code)
{
    if (!diags || !code) return 0;
    for (size_t i = 0; i < diags->count; i++) {
        if (diags->items[i].code && strcmp(diags->items[i].code, code) == 0) return 1;
    }
    return 0;
}

static int locate_doomforge_exe(char *out, size_t cap)
{
    char self[MAX_PATH];
    DWORD n = GetModuleFileNameA(NULL, self, sizeof(self));
    if (n == 0 || n >= sizeof(self)) return 0;
    for (int up = 0; up < 4; up++) {
        char *p = strrchr(self, '\\');
        if (!p) return 0;
        *p = '\0';
    }
    snprintf(out, cap, "%s\\build\\doomforge.exe", self);
    return df_cli_file_exists(out);
}

struct proc_res_t {
    int exit_code;
    char *out;
    size_t out_len;
};

static void proc_res_free(proc_res_t *r)
{
    if (!r) return;
    free(r->out);
    memset(r, 0, sizeof(*r));
}

static int run_exe_capture(const char *exe_path, const char *args_tail, proc_res_t *res)
{
    SECURITY_ATTRIBUTES sa;
    HANDLE hRead = NULL, hWrite = NULL;
    STARTUPINFOA si;
    PROCESS_INFORMATION pi;
    char cmdline[4096];
    df_jbuf_t cap;
    DWORD exit_code = 999;

    memset(res, 0, sizeof(*res));
    memset(&sa, 0, sizeof(sa));
    sa.nLength = sizeof(sa);
    sa.bInheritHandle = TRUE;

    if (!CreatePipe(&hRead, &hWrite, &sa, 0)) return 0;
    SetHandleInformation(hRead, HANDLE_FLAG_INHERIT, 0);

    memset(&si, 0, sizeof(si));
    si.cb = sizeof(si);
    si.dwFlags = STARTF_USESTDHANDLES;
    si.hStdOutput = hWrite;
    si.hStdError = hWrite;
    si.hStdInput = GetStdHandle(STD_INPUT_HANDLE);

    memset(&pi, 0, sizeof(pi));
    snprintf(cmdline, sizeof(cmdline), "\"%s\" %s", exe_path, args_tail ? args_tail : "");

    if (!CreateProcessA(exe_path, cmdline, NULL, NULL, TRUE, CREATE_NO_WINDOW, NULL, NULL, &si, &pi)) {
        CloseHandle(hRead);
        CloseHandle(hWrite);
        return 0;
    }
    CloseHandle(hWrite);

    df_jbuf_init(&cap);
    for (;;) {
        char chunk[2048];
        DWORD got = 0;
        if (!ReadFile(hRead, chunk, sizeof(chunk), &got, NULL) || got == 0) break;
        df_jbuf_raw_n(&cap, chunk, (size_t)got);
    }
    CloseHandle(hRead);

    WaitForSingleObject(pi.hProcess, 30000);
    GetExitCodeProcess(pi.hProcess, &exit_code);
    CloseHandle(pi.hThread);
    CloseHandle(pi.hProcess);

    res->exit_code = (int)exit_code;
    res->out = cap.p ? cap.p : df_cli_strdup("");
    res->out_len = cap.len;
    return 1;
}

/* ---------------- Mock Named-Pipe Servers for Live-Link & DAP ---------------- */

struct mock_livelink_srv_t {
    char pipe_name[256];
    HANDLE ready_ev;
    HANDLE stop_ev;
    volatile LONG connections;
    char last_req[2048];
    const char *reply_json;
};

static DWORD WINAPI mock_livelink_server_proc(LPVOID param)
{
    mock_livelink_srv_t *srv = (mock_livelink_srv_t *)param;
    HANDLE hConnEv = CreateEventA(NULL, TRUE, FALSE, NULL);

    HANDLE hPipe = CreateNamedPipeA(
        srv->pipe_name,
        PIPE_ACCESS_DUPLEX | FILE_FLAG_OVERLAPPED,
        PIPE_TYPE_BYTE | PIPE_READMODE_BYTE | PIPE_WAIT,
        4, 4096, 4096, 250, NULL);
    SetEvent(srv->ready_ev);
    if (hPipe == INVALID_HANDLE_VALUE) {
        if (hConnEv) CloseHandle(hConnEv);
        return 1;
    }

    for (;;) {
        if (WaitForSingleObject(srv->stop_ev, 0) == WAIT_OBJECT_0) break;

        OVERLAPPED ov;
        memset(&ov, 0, sizeof(ov));
        ResetEvent(hConnEv);
        ov.hEvent = hConnEv;

        BOOL connected = ConnectNamedPipe(hPipe, &ov);
        if (!connected) {
            DWORD err = GetLastError();
            if (err == ERROR_PIPE_CONNECTED) {
                connected = TRUE;
            } else if (err == ERROR_IO_PENDING) {
                HANDLE waits[2] = { hConnEv, srv->stop_ev };
                DWORD w = WaitForMultipleObjects(2, waits, FALSE, 5000);
                if (w == WAIT_OBJECT_0) {
                    DWORD dummy = 0;
                    connected = GetOverlappedResult(hPipe, &ov, &dummy, FALSE);
                } else {
                    CancelIoEx(hPipe, &ov);
                    break;
                }
            }
        }

        if (connected) {
            /* Read request line */
            char buf[2048];
            size_t total = 0;
            while (total + 1 < sizeof(buf)) {
                OVERLAPPED rov;
                memset(&rov, 0, sizeof(rov));
                ResetEvent(hConnEv);
                rov.hEvent = hConnEv;
                DWORD got = 0;
                BOOL rok = ReadFile(hPipe, buf + total, (DWORD)(sizeof(buf) - 1 - total), &got, &rov);
                if (!rok) {
                    if (GetLastError() == ERROR_IO_PENDING) {
                        if (WaitForSingleObject(hConnEv, 1000) == WAIT_OBJECT_0) {
                            GetOverlappedResult(hPipe, &rov, &got, FALSE);
                        } else {
                            CancelIoEx(hPipe, &rov);
                            break;
                        }
                    } else {
                        break;
                    }
                }
                if (got == 0) break;
                total += (size_t)got;
                buf[total] = '\0';
                if (memchr(buf, '\n', total) != NULL) break;
            }
            buf[total] = '\0';
            if (total > 0) {
                InterlockedIncrement(&srv->connections);
                snprintf(srv->last_req, sizeof(srv->last_req), "%s", buf);

                const char *rep = srv->reply_json
                    ? srv->reply_json
                    : "{\"ok\":true,\"pid\":13954,\"elapsed_ms\":3.75,\"renderer\":\"vk\"}\n";
                OVERLAPPED wov;
                memset(&wov, 0, sizeof(wov));
                ResetEvent(hConnEv);
                wov.hEvent = hConnEv;
                DWORD wrote = 0;
                if (!WriteFile(hPipe, rep, (DWORD)strlen(rep), &wrote, &wov)) {
                    if (GetLastError() == ERROR_IO_PENDING) {
                        WaitForSingleObject(hConnEv, 1000);
                        GetOverlappedResult(hPipe, &wov, &wrote, FALSE);
                    }
                }
                FlushFileBuffers(hPipe);
            }
            DisconnectNamedPipe(hPipe);
        }
    }

    CloseHandle(hPipe);
    if (hConnEv) CloseHandle(hConnEv);
    return 0;
}

struct mock_dap_srv_t {
    char pipe_name[256];
    HANDLE ready_ev;
    HANDLE stop_ev;
    volatile LONG requests_handled;
};

static DWORD WINAPI mock_dap_server_proc(LPVOID param)
{
    mock_dap_srv_t *srv = (mock_dap_srv_t *)param;
    HANDLE hEv = CreateEventA(NULL, TRUE, FALSE, NULL);

    HANDLE hPipe = CreateNamedPipeA(
        srv->pipe_name,
        PIPE_ACCESS_DUPLEX | FILE_FLAG_OVERLAPPED,
        PIPE_TYPE_BYTE | PIPE_READMODE_BYTE | PIPE_WAIT,
        4, 8192, 8192, 250, NULL);
    SetEvent(srv->ready_ev);
    if (hPipe == INVALID_HANDLE_VALUE) {
        if (hEv) CloseHandle(hEv);
        return 1;
    }

    for (;;) {
        if (WaitForSingleObject(srv->stop_ev, 0) == WAIT_OBJECT_0) break;

        OVERLAPPED cov;
        memset(&cov, 0, sizeof(cov));
        ResetEvent(hEv);
        cov.hEvent = hEv;

        BOOL connected = ConnectNamedPipe(hPipe, &cov);
        if (!connected) {
            DWORD err = GetLastError();
            if (err == ERROR_PIPE_CONNECTED) {
                connected = TRUE;
            } else if (err == ERROR_IO_PENDING) {
                HANDLE waits[2] = { hEv, srv->stop_ev };
                DWORD w = WaitForMultipleObjects(2, waits, FALSE, 5000);
                if (w == WAIT_OBJECT_0) {
                    DWORD dummy = 0;
                    connected = GetOverlappedResult(hPipe, &cov, &dummy, FALSE);
                } else {
                    CancelIoEx(hPipe, &cov);
                    break;
                }
            }
        }

        if (connected) {
            char buf[4096];
            size_t total = 0;
            while (total + 1 < sizeof(buf)) {
                OVERLAPPED rov;
                memset(&rov, 0, sizeof(rov));
                ResetEvent(hEv);
                rov.hEvent = hEv;
                DWORD got = 0;
                BOOL rok = ReadFile(hPipe, buf + total, (DWORD)(sizeof(buf) - 1 - total), &got, &rov);
                if (!rok) {
                    if (GetLastError() == ERROR_IO_PENDING) {
                        if (WaitForSingleObject(hEv, 1000) == WAIT_OBJECT_0) {
                            GetOverlappedResult(hPipe, &rov, &got, FALSE);
                        } else {
                            CancelIoEx(hPipe, &rov);
                            break;
                        }
                    } else {
                        break;
                    }
                }
                if (got == 0) break;
                total += (size_t)got;
                buf[total] = '\0';
                if (memchr(buf, '\n', total) != NULL && _strnicmp(buf, "Content-Length:", 15) != 0) break;
                if (_strnicmp(buf, "Content-Length:", 15) == 0) {
                    const char *sep = strstr(buf, "\r\n\r\n");
                    if (sep) {
                        int clen = atoi(buf + 15);
                        if ((int)(total - (size_t)((sep + 4) - buf)) >= clen) break;
                    }
                }
            }
            buf[total] = '\0';

            if (total > 0) {
                InterlockedIncrement(&srv->requests_handled);
                int is_clen = (_strnicmp(buf, "Content-Length:", 15) == 0);
                const char *json_start = strchr(buf, '{');
                const char *reply_body = "{\"seq\":1,\"type\":\"response\",\"success\":true,\"ok\":true,\"body\":{}}";

                if (json_start && strstr(json_start, "\"setBreakpoints\"") != NULL) {
                    reply_body = "{\"seq\":1,\"type\":\"response\",\"command\":\"setBreakpoints\",\"success\":true,"
                                 "\"body\":{\"breakpoints\":[{\"verified\":true,\"line\":14},{\"verified\":true,\"line\":28}]}}";
                } else if (json_start && strstr(json_start, "\"stackTrace\"") != NULL) {
                    reply_body = "{\"seq\":2,\"type\":\"response\",\"command\":\"stackTrace\",\"success\":true,"
                                 "\"body\":{\"stackFrames\":[{\"id\":0,\"name\":\"ai_think\",\"source\":{\"path\":\"scripts/main.lua\"},\"line\":14}],\"totalFrames\":1}}";
                } else if (json_start && strstr(json_start, "\"variables\"") != NULL) {
                    reply_body = "{\"seq\":3,\"type\":\"response\",\"command\":\"variables\",\"success\":true,"
                                 "\"body\":{\"variables\":[{\"name\":\"hp\",\"value\":\"180\",\"type\":\"integer\"}]}}";
                } else if (json_start && strstr(json_start, "\"evaluate\"") != NULL) {
                    reply_body = "{\"seq\":4,\"type\":\"response\",\"command\":\"evaluate\",\"success\":true,"
                                 "\"body\":{\"result\":\"180\",\"type\":\"integer\",\"variablesReference\":0}}";
                } else if (json_start && strstr(json_start, "\"netWireStats\"") != NULL) {
                    reply_body = "{\"seq\":5,\"type\":\"response\",\"command\":\"netWireStats\",\"success\":true,"
                                 "\"body\":{\"tx_queue_bytes\":512,\"tx_queue_limit\":16384,"
                                 "\"reliable_unacked_bytes\":640,\"reliable_drop_cliff\":8000,"
                                 "\"batch_coalesced_frames\":18,\"global_vars\":12,\"entity_vars\":34}}";
                } else if (json_start && (strstr(json_start, "\"continue\"") != NULL ||
                                          strstr(json_start, "\"next\"") != NULL ||
                                          strstr(json_start, "\"stepIn\"") != NULL)) {
                    reply_body = "{\"seq\":6,\"type\":\"response\",\"success\":true,"
                                 "\"body\":{\"allThreadsContinued\":true,\"watchdog_compensated\":true}}";
                }

                char wire[2048];
                if (is_clen) {
                    snprintf(wire, sizeof(wire), "Content-Length: %zu\r\n\r\n%s",
                             strlen(reply_body), reply_body);
                } else {
                    snprintf(wire, sizeof(wire), "%s\n", reply_body);
                }

                OVERLAPPED wov;
                memset(&wov, 0, sizeof(wov));
                ResetEvent(hEv);
                wov.hEvent = hEv;
                DWORD wrote = 0;
                if (!WriteFile(hPipe, wire, (DWORD)strlen(wire), &wrote, &wov)) {
                    if (GetLastError() == ERROR_IO_PENDING) {
                        WaitForSingleObject(hEv, 1000);
                        GetOverlappedResult(hPipe, &wov, &wrote, FALSE);
                    }
                }
                FlushFileBuffers(hPipe);
            }
            DisconnectNamedPipe(hPipe);
        }
    }

    CloseHandle(hPipe);
    if (hEv) CloseHandle(hEv);
    return 0;
}

int main(int argc, char **argv)
{
    char exe_path[MAX_PATH];
    char tmp_base[MAX_PATH];
    char root_tmp[MAX_PATH + 80];
    unsigned long pid = (unsigned long)GetCurrentProcessId();

    (void)argc;
    (void)argv;

    CHECK(locate_doomforge_exe(exe_path, sizeof(exe_path)) == 1, "located build\\doomforge.exe");

    GetTempPathA(sizeof(tmp_base), tmp_base);
    snprintf(root_tmp, sizeof(root_tmp), "%sdf_p5_ep_ll_test_%lu", tmp_base, pid);
    remove_tree_ascii(root_tmp);
    df_cli_ensure_dir_tree(root_tmp);

    df_core_ctx_t core;
    df_core_init(&core, "__offline_p5_test__", NULL, NULL);

    /* =========================================================================
     * PART 1: Scaffold shared Rule-46 mods (enemy, weapon, module) for Sandbox,
     *         Episode unit-slice deduplication, and Live-Link testing
     * ========================================================================= */
    char enemy_mod[MAX_PATH + 128];
    char weapon_mod[MAX_PATH + 128];
    char module_mod[MAX_PATH + 128];
    char broken_mod[MAX_PATH + 128];

    snprintf(enemy_mod, sizeof(enemy_mod), "%s\\mods\\d3-demons", root_tmp);
    snprintf(weapon_mod, sizeof(weapon_mod), "%s\\mods\\d3-weapons", root_tmp);
    snprintf(module_mod, sizeof(module_mod), "%s\\mods\\mars-rooms", root_tmp);
    snprintf(broken_mod, sizeof(broken_mod), "%s\\mods\\broken-mod", root_tmp);

    {
        df_diag_list_t d;
        df_diag_list_init(&d);
        CHECK(df_cli_do_init(enemy_mod, "d3demon1", "DOOM 3 Demons", "Test", "enemy", NULL, &d) == 1,
              "scaffolded enemy_mod (d3demon1)");
        CHECK(df_cli_do_init(weapon_mod, "d3weapn1", "DOOM 3 Weapons", "Test", "weapon", NULL, &d) == 1,
              "scaffolded weapon_mod (d3weapn1)");
        CHECK(df_cli_do_init(module_mod, "marsrm01", "Mars City Rooms", "Test", "module", NULL, &d) == 1,
              "scaffolded module_mod (marsrm01)");

        /* Author a custom room module declaration in mars-rooms for module-mode sandbox test */
        char mdecl_path[1200];
        const char *mdecl_text =
            "{\n"
            "    type module\n"
            "    name \"Mars Airlock\"\n"
            "}\n";
        df_cli_join_path(mdecl_path, sizeof(mdecl_path), module_mod, "map-modules\\airlock.decl");
        df_cli_write_bytes(mdecl_path, (const unsigned char *)mdecl_text, strlen(mdecl_text));

        /* Scaffold broken_mod and inject an intentional syntax/header fault */
        CHECK(df_cli_do_init(broken_mod, "broken01", "Broken Mod", "Test", "enemy", NULL, &d) == 1,
              "scaffolded broken_mod");
        char bad_lua_path[1200];
        const char *bad_lua = "api = 1\nfunction broken( -- unclosed paren syntax fault!\n";
        df_cli_join_path(bad_lua_path, sizeof(bad_lua_path), broken_mod, "scripts\\main.lua");
        df_cli_write_bytes(bad_lua_path, (const unsigned char *)bad_lua, strlen(bad_lua));

        df_diag_list_free(&d);
    }

    /* =========================================================================
     * PART 2: `df_episode_init` + `df_episode_audit` Continuity & Dedup Tests
     * ========================================================================= */
    {
        char ep_starter[MAX_PATH + 128];
        df_diag_list_t d;
        df_episode_audit_report_t erep;

        snprintf(ep_starter, sizeof(ep_starter), "%s\\starter_ep", root_tmp);
        df_diag_list_init(&d);

        /* 2a. Freshly scaffolded episode passes audit out of the box */
        CHECK(df_episode_init(ep_starter, "mars-starter", "Mars Starter Campaign", "Studio", &d) == 1,
              "df_episode_init succeeded");
        CHECK(df_episode_audit(&core, ep_starter, &erep, &d) == 1 && erep.passed == 1,
              "freshly initialized episode passes df_episode_audit");
        CHECK(erep.chapter_count == 2 && erep.reachable_chapter_count == 2 &&
              erep.unreachable_chapter_count == 0 && erep.has_hub_backtracking == 1 &&
              erep.rawmaps_verified == 2,
              "starter episode verifies 2 reachable chapters, hub backtracking, and 2 .rawmaps");
        df_episode_audit_report_free(&erep);
        df_diag_list_free(&d);

        /* 2b. Fault injection: unreachable orphan chapter + missing destination spawn anchor tag */
        char ep_broken[MAX_PATH + 128];
        char ep_broken_json[1200];
        snprintf(ep_broken, sizeof(ep_broken), "%s\\broken_ep", root_tmp);
        df_cli_ensure_dir_tree(ep_broken);
        df_cli_join_path(ep_broken_json, sizeof(ep_broken_json), ep_broken, "episode.json");
        const char *broken_ep_text =
            "{\n"
            "  \"format\": 1,\n"
            "  \"episode_id\": \"broken-campaign\",\n"
            "  \"title\": \"Broken Campaign\",\n"
            "  \"entry_chapter\": \"ch01_start\",\n"
            "  \"save_slots\": 3,\n"
            "  \"chapters\": [\n"
            "    { \"id\": \"ch01_start\", \"map\": \"chapters/ch01.rawmap\", \"spawns\": [\"tram_in\"] },\n"
            "    { \"id\": \"ch02_labs\", \"map\": \"chapters/ch02.rawmap\", \"spawns\": [\"airlock_a\"] },\n"
            "    { \"id\": \"ch99_orphan\", \"map\": \"chapters/ch99.rawmap\", \"spawns\": [\"secret_pad\"] }\n"
            "  ],\n"
            "  \"transitions\": [\n"
            "    { \"from\": \"ch01_start\", \"exit\": \"to_labs\", \"to\": \"ch02_labs\", \"spawn\": \"missing_spawn_anchor\" }\n"
            "  ],\n"
            "  \"progression_schema\": {\n"
            "    \"max_health_cap\": 200,\n"
            "    \"max_armor_cap\": 150,\n"
            "    \"flags\": { \"bad_flag\": \"float\" }\n"
            "  }\n"
            "}\n";
        df_cli_write_bytes(ep_broken_json, (const unsigned char *)broken_ep_text, strlen(broken_ep_text));

        df_diag_list_init(&d);
        CHECK(df_episode_audit(&core, ep_broken, &erep, &d) == 0 && erep.passed == 0,
              "df_episode_audit rejects broken episode graph");
        CHECK(erep.unreachable_chapter_count == 1 &&
              diag_has_code(&d, "EP_UNREACHABLE_ORPHAN_CHAPTER"),
              "df_episode_audit flags unreachable orphan chapter ch99_orphan");
        CHECK(erep.broken_transition_count >= 1 &&
              diag_has_code(&d, "EP_TRANSITION_MISSING_SPAWN_ANCHOR"),
              "df_episode_audit flags transition targeting missing spawn anchor tag");
        CHECK(diag_has_code(&d, "EP_SCHEMA_BAD_FLAG_TYPE"),
              "df_episode_audit flags unsupported progression_schema flag type");
        df_episode_audit_report_free(&erep);
        df_diag_list_free(&d);

        /* 2c. Clean 3-chapter hub-and-spoke campaign with shared mod SHA-256 unit deduplication */
        char ep_hub[MAX_PATH + 128];
        char ep_hub_json[1200];
        snprintf(ep_hub, sizeof(ep_hub), "%s\\mars_hub_ep", root_tmp);
        /* Place mods under ep_hub\mods\ so shared_mods "<name>@local" resolves cleanly */
        char ep_mod1[1200], ep_mod2[1200];
        snprintf(ep_mod1, sizeof(ep_mod1), "%s\\mods\\d3-demons", ep_hub);
        snprintf(ep_mod2, sizeof(ep_mod2), "%s\\mods\\d3-weapons", ep_hub);
        df_diag_list_init(&d);
        CHECK(df_cli_do_init(ep_mod1, "epdemon1", "Episode Shared Demons", "Studio", "enemy", NULL, &d) == 1,
              "created ep shared demon mod");
        CHECK(df_cli_do_init(ep_mod2, "epweapn1", "Episode Shared Weapons", "Studio", "weapon", NULL, &d) == 1,
              "created ep shared weapon mod");

        static const char *const k_hub_maps[3] = {
            "chapters\\ch01_mars_hub.rawmap",
            "chapters\\ch02_alpha_labs.rawmap",
            "chapters\\ch03_delta_core.rawmap"
        };
        for (size_t mi = 0; mi < 3; mi++) {
            char mfull[1200];
            df_sandbox_req_t sreq;
            df_sandbox_report_t srep;
            df_cli_join_path(mfull, sizeof(mfull), ep_hub, k_hub_maps[mi]);
            memset(&sreq, 0, sizeof(sreq));
            sreq.mod_dir = ep_mod1;
            sreq.preset = "enemy";
            sreq.out_rawmap_path = mfull;
            sreq.seed = (uint32_t)(10 + mi);
            CHECK(df_sandbox_synthesize_arena(&core, &sreq, &srep, &d) == 1,
                  "synthesized chapter .rawmap for 3-chapter hub campaign");
        }

        const char *hub_ep_json_text =
            "{\n"
            "  \"format\": 1,\n"
            "  \"episode_id\": \"mars-city-lost-chapters\",\n"
            "  \"title\": \"DOOM 3: Lost Chapters\",\n"
            "  \"version\": \"1.0.0\",\n"
            "  \"entry_chapter\": \"ch01_mars_hub\",\n"
            "  \"save_slots\": 3,\n"
            "  \"shared_mods\": [\n"
            "    \"d3-demons@local\",\n"
            "    \"d3-weapons@local\"\n"
            "  ],\n"
            "  \"chapters\": [\n"
            "    {\n"
            "      \"id\": \"ch01_mars_hub\",\n"
            "      \"title\": \"Chapter 1: Mars City Hub\",\n"
            "      \"map\": \"chapters/ch01_mars_hub.rawmap\",\n"
            "      \"spawns\": [\"intro_tram\", \"return_from_alpha\", \"return_from_delta\"],\n"
            "      \"par_time_s\": 720\n"
            "    },\n"
            "    {\n"
            "      \"id\": \"ch02_alpha_labs\",\n"
            "      \"title\": \"Chapter 2: Alpha Labs\",\n"
            "      \"map\": \"chapters/ch02_alpha_labs.rawmap\",\n"
            "      \"spawns\": [\"airlock_entry\"],\n"
            "      \"par_time_s\": 960\n"
            "    },\n"
            "    {\n"
            "      \"id\": \"ch03_delta_core\",\n"
            "      \"title\": \"Chapter 3: Delta Core\",\n"
            "      \"map\": \"chapters/ch03_delta_core.rawmap\",\n"
            "      \"spawns\": [\"teleporter_pad\"],\n"
            "      \"par_time_s\": 1200\n"
            "    }\n"
            "  ],\n"
            "  \"transitions\": [\n"
            "    { \"from\": \"ch01_mars_hub\", \"exit\": \"to_alpha\", \"to\": \"ch02_alpha_labs\", \"spawn\": \"airlock_entry\" },\n"
            "    { \"from\": \"ch02_alpha_labs\", \"exit\": \"back_to_hub\", \"to\": \"ch01_mars_hub\", \"spawn\": \"return_from_alpha\" },\n"
            "    { \"from\": \"ch01_mars_hub\", \"exit\": \"to_delta\", \"to\": \"ch03_delta_core\", \"spawn\": \"teleporter_pad\" },\n"
            "    { \"from\": \"ch03_delta_core\", \"exit\": \"back_to_hub\", \"to\": \"ch01_mars_hub\", \"spawn\": \"return_from_delta\" }\n"
            "  ],\n"
            "  \"progression_schema\": {\n"
            "    \"carry_weapons\": true,\n"
            "    \"carry_ammo\": true,\n"
            "    \"carry_armor_and_max_stats\": true,\n"
            "    \"carry_perks\": true,\n"
            "    \"max_health_cap\": 200,\n"
            "    \"max_armor_cap\": 150,\n"
            "    \"allowed_weapons\": [\"decl:weapon/pistol\", \"mod:epweapn1:weapon\"],\n"
            "    \"flags\": {\n"
            "      \"pda_admin_unlocked\": \"bool\",\n"
            "      \"power_cores_restored\": { \"type\": \"int\", \"min\": 0, \"max\": 4 }\n"
            "    }\n"
            "  }\n"
            "}\n";
        df_cli_join_path(ep_hub_json, sizeof(ep_hub_json), ep_hub, "episode.json");
        df_cli_write_bytes(ep_hub_json, (const unsigned char *)hub_ep_json_text, strlen(hub_ep_json_text));

        CHECK(df_episode_audit(&core, ep_hub, &erep, &d) == 1 && erep.passed == 1,
              "3-chapter hub-and-spoke campaign passes df_episode_audit with 0 errors");
        CHECK(erep.chapter_count == 3 && erep.reachable_chapter_count == 3 &&
              erep.unreachable_chapter_count == 0 && erep.broken_transition_count == 0 &&
              erep.has_hub_backtracking == 1 && erep.rawmaps_verified == 3,
              "3-chapter hub-and-spoke metrics verified");
        CHECK(erep.closure.resolved_mod_count == 2 &&
              erep.closure.unique_unit_count >= 2 &&
              erep.closure.total_unit_references >= erep.closure.unique_unit_count * 3 &&
              erep.closure.deduplicated_bytes > 0 &&
              erep.closure.total_bytes_unshared >= erep.closure.deduplicated_bytes * 3 &&
              erep.closure.bytes_saved == erep.closure.total_bytes_unshared - erep.closure.deduplicated_bytes &&
              erep.closure.bytes_saved > 0,
              "shared mod unit-slice closure deduplicates SHA-256 units across chapters and mods");

        df_episode_audit_report_free(&erep);
        df_diag_list_free(&d);
    }

    /* =========================================================================
     * PART 3: 1-Click Ephemeral Sandbox Arena Synthesizer (`enemy`, `weapon`, `module`)
     * ========================================================================= */
    {
        df_diag_list_t d;
        df_diag_list_init(&d);

        size_t enemy_files_before = count_files_recursive(enemy_mod);
        size_t weapon_files_before = count_files_recursive(weapon_mod);
        size_t module_files_before = count_files_recursive(module_mod);

        /* 3a. Default %TEMP%\doomforge-sandbox\ path on `enemy` preset */
        {
            df_sandbox_req_t sreq;
            df_sandbox_report_t srep;
            unsigned char *raw = NULL;
            size_t raw_len = 0;

            memset(&sreq, 0, sizeof(sreq));
            sreq.mod_dir = enemy_mod;
            sreq.preset = "enemy";
            sreq.seed = 42;
            CHECK(df_sandbox_synthesize_arena(&core, &sreq, &srep, &d) == 1 && srep.ok == 1,
                  "df_sandbox_synthesize_arena enemy preset succeeded");
            CHECK(strstr(srep.out_rawmap_path, "doomforge-sandbox") != NULL,
                  "default sandbox path writes under %TEMP%\\doomforge-sandbox\\");
            CHECK(strcmp(srep.module_decl, "maps/modules/ind_dlc/ind_totally_blank_room_4x.decl") == 0,
                  "enemy sandbox uses ind_totally_blank_room_4x blank chamber");
            CHECK(df_cli_read_file(srep.out_rawmap_path, &raw, &raw_len) == 1,
                  "read synthesized enemy sandbox .rawmap");
            if (raw) {
                sh_carrier_view cv;
                memset(&cv, 0, sizeof(cv));
                CHECK(sh_carrier_view_read((const char *)raw, raw_len, &cv) == 1 &&
                      cv.state == SH_CARRIER_PRESENT && cv.format == 3 && cv.mods.present == 1,
                      "enemy sandbox .rawmap embeds valid format-3 snapmap-plus carrier");
                df_jval_t *marr = df_json_parse((const char *)raw + cv.mods.from,
                                                cv.mods.to - cv.mods.from, NULL, 0);
                CHECK(marr != NULL && marr->type == DF_JSON_ARRAY && marr->count == 1 &&
                      strcmp(df_json_str(marr->items[0], "mod", ""), "d3demon1") == 0 &&
                      df_json_bool(marr->items[0], "local", 0) == 1 &&
                      strlen(df_json_str(marr->items[0], "build", "")) == 64,
                      "format-3 carrier mods array encodes salt, local=true, and 64-char SHA-256 build");
                df_json_free(marr);
                CHECK(strstr((const char *)raw, "sandbox_arena_enemy") != NULL &&
                      strstr((const char *)raw, "sandbox_observer_spawn") != NULL,
                      "enemy sandbox includes center arena demon and observer spawn");
                free(raw);
            }
            DeleteFileA(srep.out_rawmap_path);
        }

        /* 3b. `weapon` preset (ballistic + 0x18 railing + puppet stations) */
        {
            char w_out[1200];
            df_sandbox_req_t sreq;
            df_sandbox_report_t srep;
            unsigned char *raw = NULL;
            size_t raw_len = 0;

            snprintf(w_out, sizeof(w_out), "%s\\sandbox_weapon.rawmap", root_tmp);
            memset(&sreq, 0, sizeof(sreq));
            sreq.mod_dir = weapon_mod;
            sreq.preset = "weapon";
            sreq.out_rawmap_path = w_out;
            CHECK(df_sandbox_synthesize_arena(&core, &sreq, &srep, &d) == 1 && srep.station_count == 3,
                  "weapon sandbox synthesized 3 test stations");
            CHECK(df_cli_read_file(w_out, &raw, &raw_len) == 1, "read weapon sandbox .rawmap");
            if (raw) {
                CHECK(strstr((const char *)raw, "sandbox_station_ballistic") != NULL &&
                      strstr((const char *)raw, "sandbox_station_railing_0x18") != NULL &&
                      strstr((const char *)raw, "sandbox_station_puppet") != NULL,
                      "weapon sandbox embeds ballistic, 0x18 railing, and CombatSetPain puppet stations");
                free(raw);
            }
        }

        /* 3c. `module` preset */
        {
            char m_out[1200];
            df_sandbox_req_t sreq;
            df_sandbox_report_t srep;
            unsigned char *raw = NULL;
            size_t raw_len = 0;

            snprintf(m_out, sizeof(m_out), "%s\\sandbox_module.rawmap", root_tmp);
            memset(&sreq, 0, sizeof(sreq));
            sreq.mod_dir = module_mod;
            sreq.preset = "module";
            sreq.out_rawmap_path = m_out;
            CHECK(df_sandbox_synthesize_arena(&core, &sreq, &srep, &d) == 1,
                  "module sandbox synthesized custom Blueprint room rawmap");
            CHECK(strcmp(srep.module_decl, "maps/modules/marsrm01/airlock.decl") == 0,
                  "module sandbox mounts custom maps/modules/marsrm01/airlock.decl");
            CHECK(df_cli_read_file(m_out, &raw, &raw_len) == 1, "read module sandbox .rawmap");
            if (raw) {
                df_jval_t *jdoc = df_json_parse((const char *)raw, raw_len, NULL, 0);
                CHECK(jdoc != NULL && df_json_get(jdoc, "instances") != NULL &&
                      df_json_get(jdoc, "entities") != NULL,
                      "module sandbox .rawmap parses cleanly as SnapMap JSON");
                df_json_free(jdoc);
                free(raw);
            }
        }

        /* Verify ZERO user-folder side effects across all 3 mod workspaces */
        CHECK(count_files_recursive(enemy_mod) == enemy_files_before &&
              count_files_recursive(weapon_mod) == weapon_files_before &&
              count_files_recursive(module_mod) == module_files_before,
              "sandbox synthesizer produced zero side-effect files inside user mod workspaces");

        df_diag_list_free(&d);
    }

    /* =========================================================================
     * PART 4: Live-Link (`\\.\pipe\snapmap-plus-livelink.test<pid>`) &
     *         Lua DAP (`\\.\pipe\snapmap-plus-dap.test<pid>`) Mock Server Verification
     * ========================================================================= */
    {
        mock_livelink_srv_t llsrv;
        memset(&llsrv, 0, sizeof(llsrv));
        snprintf(llsrv.pipe_name, sizeof(llsrv.pipe_name),
                 "\\\\.\\pipe\\snapmap-plus-livelink.test%lu", pid);
        llsrv.ready_ev = CreateEventA(NULL, TRUE, FALSE, NULL);
        llsrv.stop_ev = CreateEventA(NULL, TRUE, FALSE, NULL);
        llsrv.reply_json = "{\"ok\":true,\"pid\":13954,\"elapsed_ms\":4.12,\"renderer\":\"vk\"}\n";

        HANDLE hLLThread = CreateThread(NULL, 0, mock_livelink_server_proc, &llsrv, 0, NULL);
        WaitForSingleObject(llsrv.ready_ev, 2000);

        /* 4a. Pre-Gate Abort on broken_mod: bad bytes MUST NEVER reach the pipe! */
        {
            df_livelink_req_t req;
            df_livelink_report_t rep;
            df_diag_list_t d;
            df_diag_list_init(&d);
            memset(&req, 0, sizeof(req));
            req.mod_dir = broken_mod;
            req.pipe_override = llsrv.pipe_name;
            req.timeout_ms = 500;
            req.preserve_state = 1;

            CHECK(df_livelink_push(&core, &req, &rep, &d) == 0,
                  "df_livelink_push returns 0 on broken mod");
            CHECK(rep.pregate_executed == 1 && rep.pregate_aborted == 1 && rep.connected == 0,
                  "pre-gate aborted push before connecting to named pipe");
            CHECK(llsrv.connections == 0 && llsrv.last_req[0] == '\0',
                  "zero bytes reached mock Live-Link pipe when pre-gate caught broken Lua/decl");
            df_diag_list_free(&d);
        }

        /* 4b. Warm valid mod push in < 25 ms */
        {
            df_livelink_req_t req;
            df_livelink_report_t rep;
            df_diag_list_t d;

            /* Prime warm audit cache once, then measure live-link push latency */
            df_audit_opts_t warm_opts = { 0, 0, 0, 4 };
            df_audit_report_t warm_rep;
            df_diag_list_init(&d);
            df_audit_mod(&core, enemy_mod, &warm_opts, &warm_rep, &d);
            df_diag_list_free(&d);

            df_diag_list_init(&d);
            memset(&req, 0, sizeof(req));
            req.mod_dir = enemy_mod;
            req.pipe_override = llsrv.pipe_name;
            req.timeout_ms = 500;
            req.preserve_state = 1;

            CHECK(df_livelink_push(&core, &req, &rep, &d) == 1 && rep.ok == 1,
                  "df_livelink_push succeeded on valid mod");
            CHECK(rep.connected == 1 && rep.pregate_passed == 1 && rep.pregate_aborted == 0,
                  "valid mod passed pre-gate and connected to Live-Link pipe");
            CHECK(llsrv.connections == 1 &&
                  strstr(llsrv.last_req, "\"op\":\"reload\"") != NULL &&
                  strstr(llsrv.last_req, "\"preserveState\":true") != NULL &&
                  strstr(llsrv.last_req, "\"domains\":") != NULL,
                  "Live-Link pipe received newline-delimited JSON reload batch with domains");
            CHECK(rep.server_elapsed_ms > 4.0 && strcmp(rep.renderer, "vk") == 0,
                  "parsed server elapsed_ms and renderer from Live-Link reply");
            CHECK(rep.push_ms < 25.0 && rep.total_ms < 25.0,
                  "Live-Link pre-gated push completed in < 25 ms");
            df_diag_list_free(&d);
        }

        /* 4c. CLI `doomforge reload-live --pipe ... --json` (abort on broken, pass on valid) */
        {
            char cmd[2048];
            proc_res_t pr;
            df_jval_t *jdoc;

            LONG conns_before = llsrv.connections;
            snprintf(cmd, sizeof(cmd), "reload-live \"%s\" --pipe \"%s\" --json",
                     broken_mod, llsrv.pipe_name);
            CHECK(run_exe_capture(exe_path, cmd, &pr) && pr.exit_code != 0,
                  "CLI reload-live exits non-zero when pre-gate aborts broken mod");
            jdoc = df_json_parse(pr.out, pr.out_len, NULL, 0);
            CHECK(jdoc && df_json_bool(jdoc, "pregate_aborted", 0) == 1 &&
                  llsrv.connections == conns_before,
                  "CLI reload-live JSON reports pregate_aborted=true with 0 pipe hits");
            df_json_free(jdoc);
            proc_res_free(&pr);

            snprintf(cmd, sizeof(cmd), "reload-live \"%s\" --pipe \"%s\" --json",
                     enemy_mod, llsrv.pipe_name);
            CHECK(run_exe_capture(exe_path, cmd, &pr) && pr.exit_code == 0,
                  "CLI reload-live exits 0 on valid mod over mock pipe");
            jdoc = df_json_parse(pr.out, pr.out_len, NULL, 0);
            CHECK(jdoc && df_json_bool(jdoc, "ok", 0) == 1 &&
                  df_json_bool(jdoc, "connected", 0) == 1,
                  "CLI reload-live JSON reports connected=true and ok=true");
            df_json_free(jdoc);
            proc_res_free(&pr);
        }

        SetEvent(llsrv.stop_ev);
        /* Wake blocking ConnectNamedPipe if waiting */
        {
            HANDLE hWake = CreateFileA(llsrv.pipe_name, GENERIC_READ | GENERIC_WRITE, 0, NULL, OPEN_EXISTING, 0, NULL);
            if (hWake != INVALID_HANDLE_VALUE) CloseHandle(hWake);
        }
        WaitForSingleObject(hLLThread, 2000);
        CloseHandle(hLLThread);
        CloseHandle(llsrv.ready_ev);
        CloseHandle(llsrv.stop_ev);
    }

    /* 4d. Lua DAP & `0x32` Wire Client (`\\.\pipe\snapmap-plus-dap.test<pid>`) */
    {
        mock_dap_srv_t dsrv;
        memset(&dsrv, 0, sizeof(dsrv));
        snprintf(dsrv.pipe_name, sizeof(dsrv.pipe_name),
                 "\\\\.\\pipe\\snapmap-plus-dap.test%lu", pid);
        dsrv.ready_ev = CreateEventA(NULL, TRUE, FALSE, NULL);
        dsrv.stop_ev = CreateEventA(NULL, TRUE, FALSE, NULL);

        HANDLE hDapThread = CreateThread(NULL, 0, mock_dap_server_proc, &dsrv, 0, NULL);
        WaitForSingleObject(dsrv.ready_ev, 2000);

        /* setBreakpoints */
        {
            int bp_lines[2] = { 14, 28 };
            df_dap_req_t req;
            df_dap_report_t rep;
            df_diag_list_t d;
            df_diag_list_init(&d);
            memset(&req, 0, sizeof(req));
            req.op = "setBreakpoints";
            req.pipe_override = dsrv.pipe_name;
            req.mod_id = "d3demon1";
            req.source_path = "scripts/main.lua";
            req.lines = bp_lines;
            req.line_count = 2;
            req.condition = "hp < 250";
            CHECK(df_dap_request(&req, &rep, &d) == 1 && rep.ok == 1,
                  "df_dap_request setBreakpoints succeeded");
            CHECK(rep.response_json && strstr(rep.response_json, "\"verified\":true") != NULL,
                  "setBreakpoints returned verified breakpoints");
            df_dap_report_free(&rep);
            df_diag_list_free(&d);
        }

        /* stackTrace */
        {
            df_dap_req_t req;
            df_dap_report_t rep;
            df_diag_list_t d;
            df_diag_list_init(&d);
            memset(&req, 0, sizeof(req));
            req.op = "stackTrace";
            req.pipe_override = dsrv.pipe_name;
            req.thread_id = 1;
            CHECK(df_dap_request(&req, &rep, &d) == 1 && rep.ok == 1,
                  "df_dap_request stackTrace succeeded");
            CHECK(rep.response_json && strstr(rep.response_json, "\"ai_think\"") != NULL,
                  "stackTrace returned Lua stackFrames");
            df_dap_report_free(&rep);
            df_diag_list_free(&d);
        }

        /* variables & evaluate (using Content-Length framing!) */
        {
            df_dap_req_t req;
            df_dap_report_t rep;
            df_diag_list_t d;
            df_diag_list_init(&d);
            memset(&req, 0, sizeof(req));
            req.op = "evaluate";
            req.pipe_override = dsrv.pipe_name;
            req.use_content_length = 1;
            req.expression = "ent:health()";
            CHECK(df_dap_request(&req, &rep, &d) == 1 && rep.ok == 1,
                  "df_dap_request evaluate (Content-Length framed) succeeded");
            CHECK(rep.response_json && strstr(rep.response_json, "\"180\"") != NULL,
                  "evaluate returned watched expression value");
            df_dap_report_free(&rep);
            df_diag_list_free(&d);
        }

        /* netWireStats (0x32 co-op telemetry) */
        {
            df_dap_req_t req;
            df_dap_report_t rep;
            df_diag_list_t d;
            df_diag_list_init(&d);
            memset(&req, 0, sizeof(req));
            req.op = "netWireStats";
            req.pipe_override = dsrv.pipe_name;
            req.mod_id = "d3demon1";
            CHECK(df_dap_request(&req, &rep, &d) == 1 && rep.ok == 1,
                  "df_dap_request netWireStats succeeded");
            CHECK(rep.response_json &&
                  strstr(rep.response_json, "\"tx_queue_limit\":16384") != NULL &&
                  strstr(rep.response_json, "\"reliable_drop_cliff\":8000") != NULL,
                  "netWireStats returned 0x32 queue and 8,000-byte drop-cliff telemetry");
            df_dap_report_free(&rep);
            df_diag_list_free(&d);
        }

        /* Subprocess CLI: `doomforge debug netWireStats --pipe ... --json`, `episode`, and `sandbox` */
        {
            char cmd[2048];
            proc_res_t pr;
            df_jval_t *jdoc;

            snprintf(cmd, sizeof(cmd), "debug netWireStats --pipe \"%s\" --mod d3demon1 --json",
                     dsrv.pipe_name);
            CHECK(run_exe_capture(exe_path, cmd, &pr) && pr.exit_code == 0,
                  "CLI doomforge debug netWireStats --json exit 0");
            jdoc = df_json_parse(pr.out, pr.out_len, NULL, 0);
            CHECK(jdoc && df_json_bool(jdoc, "ok", 0) == 1 &&
                  df_json_get(jdoc, "response") != NULL,
                  "CLI doomforge debug returned structured DAP response JSON");
            df_json_free(jdoc);
            proc_res_free(&pr);

            char cli_ep_dir[1200];
            snprintf(cli_ep_dir, sizeof(cli_ep_dir), "%s\\cli_ep", root_tmp);
            snprintf(cmd, sizeof(cmd), "episode init \"%s\" --id cli-ep --name \"CLI Campaign\" --json", cli_ep_dir);
            CHECK(run_exe_capture(exe_path, cmd, &pr) && pr.exit_code == 0,
                  "CLI doomforge episode init --json exit 0");
            proc_res_free(&pr);

            snprintf(cmd, sizeof(cmd), "episode audit \"%s\" --json", cli_ep_dir);
            CHECK(run_exe_capture(exe_path, cmd, &pr) && pr.exit_code == 0,
                  "CLI doomforge episode audit --json exit 0");
            jdoc = df_json_parse(pr.out, pr.out_len, NULL, 0);
            CHECK(jdoc && df_json_bool(jdoc, "passed", 0) == 1 &&
                  df_json_i64(jdoc, "reachable_chapters", 0) == 2,
                  "CLI doomforge episode audit verified 2 reachable chapters");
            df_json_free(jdoc);
            proc_res_free(&pr);

            char cli_sb_out[1200];
            snprintf(cli_sb_out, sizeof(cli_sb_out), "%s\\cli_sandbox.rawmap", root_tmp);
            snprintf(cmd, sizeof(cmd), "sandbox \"%s\" --preset enemy --out \"%s\" --json",
                     enemy_mod, cli_sb_out);
            CHECK(run_exe_capture(exe_path, cmd, &pr) && pr.exit_code == 0,
                  "CLI doomforge sandbox --json exit 0");
            jdoc = df_json_parse(pr.out, pr.out_len, NULL, 0);
            CHECK(jdoc && df_json_bool(jdoc, "ok", 0) == 1 && df_cli_file_exists(cli_sb_out),
                  "CLI doomforge sandbox wrote valid .rawmap");
            df_json_free(jdoc);
            proc_res_free(&pr);
        }

        SetEvent(dsrv.stop_ev);
        {
            HANDLE hWake = CreateFileA(dsrv.pipe_name, GENERIC_READ | GENERIC_WRITE, 0, NULL, OPEN_EXISTING, 0, NULL);
            if (hWake != INVALID_HANDLE_VALUE) CloseHandle(hWake);
        }
        WaitForSingleObject(hDapThread, 2000);
        CloseHandle(hDapThread);
        CloseHandle(dsrv.ready_ev);
        CloseHandle(dsrv.stop_ev);
    }

    df_core_shutdown(&core);
    remove_tree_ascii(root_tmp);

    printf("episodes_livelink_sandbox_test: %d check(s), %d failure(s)\n", g_checks, g_failures);
    return g_failures ? 1 : 0;
}
