/* mcp_stdio_test.c -- Spawns `build\doomforge.exe mcp` over anonymous Win32
 * CreatePipe stdin/stdout handles and verifies BOTH newline-delimited JSON-RPC 2.0
 * AND `Content-Length: <N>\r\n\r\n` binary-framed sessions across initialize,
 * notifications/initialized, ping, tools/list (all 10 tools), resources/list,
 * resources/read, and tools/call (project_init, project_patch, project_undo,
 * asset_convert, mod_build, mod_audit, mod_sim, project_inspect, live_reload).
 */
#define WIN32_LEAN_AND_MEAN
#include <windows.h>
#include <ctype.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#include "cli/cli_internal.h"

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

static int locate_doomforge_exe(char *out, size_t cap)
{
    char self[MAX_PATH];
    char *p;
    int up;
    DWORD n = GetModuleFileNameA(NULL, self, sizeof(self));
    if (n == 0 || n >= sizeof(self)) return 0;
    for (up = 0; up < 4; up++) {
        p = strrchr(self, '\\');
        if (!p) return 0;
        *p = '\0';
    }
    snprintf(out, cap, "%s\\build\\doomforge.exe", self);
    return df_cli_file_exists(out);
}

typedef struct mcp_child_s {
    PROCESS_INFORMATION pi;
    HANDLE stdin_write;
    HANDLE stdout_read;
    df_jbuf_t rx;
    size_t rx_off;
} mcp_child_t;

static int spawn_mcp_server(const char *exe_path, mcp_child_t *c)
{
    SECURITY_ATTRIBUTES sa;
    HANDLE in_r = NULL, in_w = NULL;
    HANDLE out_r = NULL, out_w = NULL;
    STARTUPINFOA si;
    char cmdline[1024];

    memset(c, 0, sizeof(*c));
    memset(&sa, 0, sizeof(sa));
    sa.nLength = sizeof(sa);
    sa.bInheritHandle = TRUE;

    if (!CreatePipe(&in_r, &in_w, &sa, 0)) return 0;
    if (!CreatePipe(&out_r, &out_w, &sa, 0)) {
        CloseHandle(in_r);
        CloseHandle(in_w);
        return 0;
    }

    /* Parent-side handles must NOT be inherited by child */
    SetHandleInformation(in_w, HANDLE_FLAG_INHERIT, 0);
    SetHandleInformation(out_r, HANDLE_FLAG_INHERIT, 0);

    memset(&si, 0, sizeof(si));
    si.cb = sizeof(si);
    si.dwFlags = STARTF_USESTDHANDLES;
    si.hStdInput = in_r;
    si.hStdOutput = out_w;
    si.hStdError = GetStdHandle(STD_ERROR_HANDLE);

    snprintf(cmdline, sizeof(cmdline), "\"%s\" mcp", exe_path);
    if (!CreateProcessA(exe_path, cmdline, NULL, NULL, TRUE, CREATE_NO_WINDOW, NULL, NULL, &si, &c->pi)) {
        CloseHandle(in_r);
        CloseHandle(in_w);
        CloseHandle(out_r);
        CloseHandle(out_w);
        return 0;
    }

    CloseHandle(in_r);
    CloseHandle(out_w);
    c->stdin_write = in_w;
    c->stdout_read = out_r;
    df_jbuf_init(&c->rx);
    c->rx_off = 0;
    return 1;
}

static int close_and_wait_mcp(mcp_child_t *c, DWORD *out_exit_code)
{
    DWORD rc = 999;
    if (c->stdin_write) {
        CloseHandle(c->stdin_write);
        c->stdin_write = NULL;
    }
    WaitForSingleObject(c->pi.hProcess, 10000);
    GetExitCodeProcess(c->pi.hProcess, &rc);
    if (c->stdout_read) CloseHandle(c->stdout_read);
    CloseHandle(c->pi.hThread);
    CloseHandle(c->pi.hProcess);
    df_jbuf_free(&c->rx);
    if (out_exit_code) *out_exit_code = rc;
    return 1;
}

static int write_pipe_all(HANDLE h, const char *buf, size_t len)
{
    size_t off = 0;
    while (off < len) {
        DWORD wrote = 0;
        DWORD chunk = (DWORD)(len - off);
        if (!WriteFile(h, buf + off, chunk, &wrote, NULL) || wrote == 0) return 0;
        off += (size_t)wrote;
    }
    return 1;
}

static int send_ndjson(mcp_child_t *c, const char *json)
{
    if (!write_pipe_all(c->stdin_write, json, strlen(json))) return 0;
    return write_pipe_all(c->stdin_write, "\n", 1);
}

static int send_content_length(mcp_child_t *c, const char *json)
{
    char hdr[64];
    size_t n = strlen(json);
    int hlen = snprintf(hdr, sizeof(hdr), "Content-Length: %zu\r\n\r\n", n);
    if (hlen <= 0 || !write_pipe_all(c->stdin_write, hdr, (size_t)hlen)) return 0;
    return write_pipe_all(c->stdin_write, json, n);
}

static df_jval_t *recv_ndjson(mcp_child_t *c)
{
    for (;;) {
        if (c->rx.p && c->rx_off < c->rx.len) {
            const char *cur = c->rx.p + c->rx_off;
            size_t avail = c->rx.len - c->rx_off;
            const char *nl = (const char *)memchr(cur, '\n', avail);
            if (nl) {
                size_t mlen = (size_t)(nl - cur);
                size_t trim = mlen;
                df_jval_t *doc;
                while (trim > 0 && (cur[trim - 1] == '\r' || cur[trim - 1] == ' ')) trim--;
                c->rx_off += mlen + 1;
                if (trim == 0) continue;
                /* Ensure no Content-Length header leaked onto NDJSON stream */
                if (_strnicmp(cur, "Content-Length:", 15) == 0) return NULL;
                doc = df_json_parse(cur, trim, NULL, 0);
                return doc;
            }
        }
        {
            char chunk[4096];
            DWORD got = 0;
            if (!ReadFile(c->stdout_read, chunk, sizeof(chunk), &got, NULL) || got == 0) {
                return NULL;
            }
            df_jbuf_raw_n(&c->rx, chunk, (size_t)got);
        }
    }
}

static df_jval_t *recv_content_length(mcp_child_t *c)
{
    for (;;) {
        if (c->rx.p && c->rx_off < c->rx.len) {
            const char *cur = c->rx.p + c->rx_off;
            size_t avail = c->rx.len - c->rx_off;
            size_t i;
            for (i = 0; i + 3 < avail; i++) {
                if (cur[i] == '\r' && cur[i + 1] == '\n' &&
                    cur[i + 2] == '\r' && cur[i + 3] == '\n') {
                    unsigned long long clen = 0;
                    const char *p;
                    if (_strnicmp(cur, "Content-Length:", 15) != 0) return NULL;
                    p = cur + 15;
                    while (p < cur + i && (*p == ' ' || *p == '\t')) p++;
                    while (p < cur + i && isdigit((unsigned char)*p)) {
                        clen = clen * 10ULL + (unsigned long long)(*p - '0');
                        p++;
                    }
                    if (avail >= i + 4 + (size_t)clen) {
                        df_jval_t *doc = df_json_parse(cur + i + 4, (size_t)clen, NULL, 0);
                        c->rx_off += i + 4 + (size_t)clen;
                        return doc;
                    }
                    break;
                }
            }
        }
        {
            char chunk[4096];
            DWORD got = 0;
            if (!ReadFile(c->stdout_read, chunk, sizeof(chunk), &got, NULL) || got == 0) {
                return NULL;
            }
            df_jbuf_raw_n(&c->rx, chunk, (size_t)got);
        }
    }
}

static void exercise_mcp_protocol(const char *exe_path, const char *mod_dir, int use_content_length)
{
    mcp_child_t child;
    df_jval_t *resp;
    const df_jval_t *res;
    df_jbuf_t req;
    DWORD exit_code = 999;

    int (*send_fn)(mcp_child_t *, const char *) = use_content_length ? send_content_length : send_ndjson;
    df_jval_t *(*recv_fn)(mcp_child_t *) = use_content_length ? recv_content_length : recv_ndjson;

    CHECK(spawn_mcp_server(exe_path, &child) == 1, "spawned doomforge.exe mcp child process");

    /* 1. initialize */
    CHECK(send_fn(&child, "{\"jsonrpc\":\"2.0\",\"id\":1,\"method\":\"initialize\","
                          "\"params\":{\"protocolVersion\":\"2024-11-05\",\"capabilities\":{},"
                          "\"clientInfo\":{\"name\":\"mcp_test\",\"version\":\"1.0\"}}}") == 1,
          "sent initialize request");
    resp = recv_fn(&child);
    CHECK(resp != NULL && df_json_i64(resp, "id", 0) == 1, "received initialize response with matching id");
    res = df_json_get(resp, "result");
    CHECK(res != NULL && strcmp(df_json_str(res, "protocolVersion", ""), "2024-11-05") == 0,
          "initialize protocolVersion == 2024-11-05");
    {
        const df_jval_t *sinfo = df_json_get(res, "serverInfo");
        const df_jval_t *caps = df_json_get(res, "capabilities");
        CHECK(sinfo && strcmp(df_json_str(sinfo, "name", ""), "doomforge") == 0, "serverInfo.name == doomforge");
        CHECK(caps && df_json_get(caps, "tools") != NULL && df_json_get(caps, "resources") != NULL,
              "capabilities advertise tools and resources");
    }
    df_json_free(resp);

    /* 2. notifications/initialized (no response) followed immediately by ping */
    CHECK(send_fn(&child, "{\"jsonrpc\":\"2.0\",\"method\":\"notifications/initialized\"}") == 1,
          "sent notifications/initialized");
    CHECK(send_fn(&child, "{\"jsonrpc\":\"2.0\",\"id\":2,\"method\":\"ping\"}") == 1,
          "sent ping");
    resp = recv_fn(&child);
    CHECK(resp != NULL && df_json_i64(resp, "id", 0) == 2,
          "notifications/initialized emitted no frame and ping returned id=2");
    df_json_free(resp);

    /* 3. tools/list (all 28 tools with JSON Schema inputSchema) */
    CHECK(send_fn(&child, "{\"jsonrpc\":\"2.0\",\"id\":3,\"method\":\"tools/list\"}") == 1,
          "sent tools/list");
    resp = recv_fn(&child);
    res = df_json_get(resp, "result");
    {
        const df_jval_t *tools = df_json_get(res, "tools");
        static const char *const k_expected_tools[28] = {
            "project_init", "project_inspect", "project_patch", "project_undo", "asset_cook",
            "asset_convert", "mod_build", "mod_audit", "mod_sim", "live_reload",
            "doomforge_episode_audit", "doomforge_sandbox", "doomforge_live_reload",
            "doomforge_vscript_catalog", "doomforge_vscript_compile", "doomforge_vscript_inspect",
            "doomforge_world_builder", "doomforge_compose_entity",
            "doomforge_code_intel", "doomforge_frontier_studio", "doomforge_deep_tune",
            "doomforge_hud_studio", "doomforge_import_asset",
            "mount_list", "mount_packages", "mount_catalog", "mount_import", "mount_build"
        };
        size_t ti, kj;
        CHECK(tools && tools->type == DF_JSON_ARRAY && tools->count == 28, "tools/list exposes all 28 tools");
        for (kj = 0; kj < 28; kj++) {
            int found = 0;
            if (tools) {
                for (ti = 0; ti < tools->count; ti++) {
                    const df_jval_t *t = tools->items[ti];
                    if (strcmp(df_json_str(t, "name", ""), k_expected_tools[kj]) == 0) {
                        const df_jval_t *schema = df_json_get(t, "inputSchema");
                        found = (schema && strcmp(df_json_str(schema, "type", ""), "object") == 0);
                    }
                }
            }
            CHECK(found == 1, "expected MCP tool present with object inputSchema");
        }
    }
    df_json_free(resp);

    /* 4. resources/list & resources/read */
    CHECK(send_fn(&child, "{\"jsonrpc\":\"2.0\",\"id\":4,\"method\":\"resources/list\"}") == 1, "sent resources/list");
    resp = recv_fn(&child);
    res = df_json_get(resp, "result");
    CHECK(res && df_json_get(res, "resources") != NULL, "resources/list returned resources array");
    df_json_free(resp);

    CHECK(send_fn(&child, "{\"jsonrpc\":\"2.0\",\"id\":5,\"method\":\"resources/read\","
                          "\"params\":{\"uri\":\"doomforge://info/server\"}}") == 1, "sent resources/read");
    resp = recv_fn(&child);
    res = df_json_get(resp, "result");
    CHECK(res && df_json_get(res, "contents") != NULL, "resources/read returned contents");
    df_json_free(resp);

    /* 5. tools/call: project_init */
    df_jbuf_init(&req);
    df_jbuf_raw(&req, "{\"jsonrpc\":\"2.0\",\"id\":10,\"method\":\"tools/call\","
                      "\"params\":{\"name\":\"project_init\",\"arguments\":{\"mod_dir\":");
    df_jbuf_str(&req, mod_dir);
    df_jbuf_raw(&req, ",\"id\":\"mcptest1\",\"name\":\"MCP Demon\",\"template\":\"enemy\"}}}");
    CHECK(send_fn(&child, req.p) == 1, "sent tools/call project_init");
    df_jbuf_free(&req);

    resp = recv_fn(&child);
    res = df_json_get(resp, "result");
    CHECK(res && df_json_bool(res, "isError", 1) == 0, "project_init isError == false");
    {
        const df_jval_t *sc = df_json_get(res, "structuredContent");
        const df_jval_t *content = df_json_get(res, "content");
        CHECK(sc && df_json_bool(sc, "ok", 0) == 1 && strcmp(df_json_str(sc, "id", ""), "mcptest1") == 0,
              "project_init structuredContent ok=true, id=mcptest1");
        CHECK(content && content->type == DF_JSON_ARRAY && content->count == 1,
              "project_init returned MCP text content array");
    }
    df_json_free(resp);

    /* 6. tools/call: project_patch + project_undo */
    df_jbuf_init(&req);
    df_jbuf_raw(&req, "{\"jsonrpc\":\"2.0\",\"id\":11,\"method\":\"tools/call\","
                      "\"params\":{\"name\":\"project_patch\",\"arguments\":{\"mod_dir\":");
    df_jbuf_str(&req, mod_dir);
    df_jbuf_raw(&req, ",\"rel_path\":\"entities/enemy.decl\",\"set\":{\"health\":900},\"actor\":\"mcp-agent\"}}}");
    CHECK(send_fn(&child, req.p) == 1, "sent tools/call project_patch");
    df_jbuf_free(&req);
    resp = recv_fn(&child);
    res = df_json_get(resp, "result");
    CHECK(res && df_json_bool(res, "isError", 1) == 0, "project_patch isError == false");
    df_json_free(resp);

    df_jbuf_init(&req);
    df_jbuf_raw(&req, "{\"jsonrpc\":\"2.0\",\"id\":12,\"method\":\"tools/call\","
                      "\"params\":{\"name\":\"project_undo\",\"arguments\":{\"mod_dir\":");
    df_jbuf_str(&req, mod_dir);
    df_jbuf_raw(&req, "}}}");
    CHECK(send_fn(&child, req.p) == 1, "sent tools/call project_undo");
    df_jbuf_free(&req);
    resp = recv_fn(&child);
    res = df_json_get(resp, "result");
    CHECK(res && df_json_bool(res, "isError", 1) == 0, "project_undo isError == false");
    df_json_free(resp);

    /* 7. tools/call: mod_build */
    df_jbuf_init(&req);
    df_jbuf_raw(&req, "{\"jsonrpc\":\"2.0\",\"id\":13,\"method\":\"tools/call\","
                      "\"params\":{\"name\":\"mod_build\",\"arguments\":{\"mod_dir\":");
    df_jbuf_str(&req, mod_dir);
    df_jbuf_raw(&req, "}}}");
    CHECK(send_fn(&child, req.p) == 1, "sent tools/call mod_build");
    df_jbuf_free(&req);
    resp = recv_fn(&child);
    res = df_json_get(resp, "result");
    CHECK(res && df_json_bool(res, "isError", 1) == 0, "mod_build isError == false");
    {
        const df_jval_t *sc = df_json_get(res, "structuredContent");
        CHECK(sc && strlen(df_json_str(sc, "hash", "")) == 64 && df_json_bool(sc, "placeable", 0) == 1,
              "mod_build returned 64-char SHA-256 and placeable=true");
    }
    df_json_free(resp);

    /* 8. tools/call: mod_audit */
    df_jbuf_init(&req);
    df_jbuf_raw(&req, "{\"jsonrpc\":\"2.0\",\"id\":14,\"method\":\"tools/call\","
                      "\"params\":{\"name\":\"mod_audit\",\"arguments\":{\"mod_dir\":");
    df_jbuf_str(&req, mod_dir);
    df_jbuf_raw(&req, ",\"coop\":true}}}");
    CHECK(send_fn(&child, req.p) == 1, "sent tools/call mod_audit");
    df_jbuf_free(&req);
    resp = recv_fn(&child);
    res = df_json_get(resp, "result");
    CHECK(res && df_json_bool(res, "isError", 1) == 0, "mod_audit isError == false");
    {
        const df_jval_t *sc = df_json_get(res, "structuredContent");
        CHECK(sc && df_json_bool(sc, "passed", 0) == 1 && df_json_get(sc, "budget") != NULL,
              "mod_audit passed=true with budget projection");
    }
    df_json_free(resp);

    /* 9. tools/call: mod_sim */
    df_jbuf_init(&req);
    df_jbuf_raw(&req, "{\"jsonrpc\":\"2.0\",\"id\":15,\"method\":\"tools/call\","
                      "\"params\":{\"name\":\"mod_sim\",\"arguments\":{\"mod_dir\":");
    df_jbuf_str(&req, mod_dir);
    df_jbuf_raw(&req, ",\"coop\":true,\"ticks\":90,\"seed\":7}}}");
    CHECK(send_fn(&child, req.p) == 1, "sent tools/call mod_sim");
    df_jbuf_free(&req);
    resp = recv_fn(&child);
    res = df_json_get(resp, "result");
    CHECK(res && df_json_bool(res, "isError", 1) == 0, "mod_sim isError == false");
    {
        const df_jval_t *sc = df_json_get(res, "structuredContent");
        CHECK(sc && df_json_i64(sc, "ticks_executed", 0) == 90 && df_json_i64(sc, "coop_peers", 0) == 2,
              "mod_sim executed 90 co-op ticks");
    }
    df_json_free(resp);

    /* 10. tools/call: project_inspect, asset_convert (dry_run), and live_reload */
    df_jbuf_init(&req);
    df_jbuf_raw(&req, "{\"jsonrpc\":\"2.0\",\"id\":16,\"method\":\"tools/call\","
                      "\"params\":{\"name\":\"project_inspect\",\"arguments\":{\"path\":");
    df_jbuf_str(&req, mod_dir);
    df_jbuf_raw(&req, "}}}");
    CHECK(send_fn(&child, req.p) == 1, "sent tools/call project_inspect");
    df_jbuf_free(&req);
    resp = recv_fn(&child);
    res = df_json_get(resp, "result");
    CHECK(res && df_json_bool(res, "isError", 1) == 0, "project_inspect isError == false");
    {
        const df_jval_t *sc = df_json_get(res, "structuredContent");
        CHECK(sc && strcmp(df_json_str(sc, "kind", ""), "mod_directory") == 0,
              "project_inspect returned mod_directory inventory");
    }
    df_json_free(resp);

    df_jbuf_init(&req);
    df_jbuf_raw(&req, "{\"jsonrpc\":\"2.0\",\"id\":17,\"method\":\"tools/call\","
                      "\"params\":{\"name\":\"asset_convert\",\"arguments\":{\"verb\":\"bmodel\","
                      "\"input_path\":\"crate.glb\",\"output_dir\":");
    df_jbuf_str(&req, mod_dir);
    df_jbuf_raw(&req, ",\"name\":\"props/crate\",\"dry_run\":true}}}");
    CHECK(send_fn(&child, req.p) == 1, "sent tools/call asset_convert dry_run");
    df_jbuf_free(&req);
    resp = recv_fn(&child);
    res = df_json_get(resp, "result");
    CHECK(res && df_json_bool(res, "isError", 1) == 0, "asset_convert dry_run isError == false");
    df_json_free(resp);

    CHECK(send_fn(&child, "{\"jsonrpc\":\"2.0\",\"id\":18,\"method\":\"tools/call\","
                          "\"params\":{\"name\":\"live_reload\",\"arguments\":{\"pid\":999992,\"timeout_ms\":15}}}") == 1,
          "sent tools/call live_reload");
    resp = recv_fn(&child);
    res = df_json_get(resp, "result");
    CHECK(res && df_json_bool(res, "isError", 1) == 0, "live_reload isError == false");
    df_json_free(resp);

    /* 10b. tools/call: doomforge_sandbox, doomforge_live_reload, and doomforge_episode_audit */
    {
        char sb_out[1200];
        char ep_dir[1200];
        df_diag_list_t ep_diags;
        snprintf(sb_out, sizeof(sb_out), "%s_sandbox.rawmap", mod_dir);
        snprintf(ep_dir, sizeof(ep_dir), "%s_episode", mod_dir);
        df_diag_list_init(&ep_diags);
        CHECK(df_episode_init(ep_dir, "mcp-ep-test", "MCP Episode", "MCP", &ep_diags) == 1,
              "scaffolded episode for MCP audit tool");
        df_diag_list_free(&ep_diags);

        df_jbuf_init(&req);
        df_jbuf_raw(&req, "{\"jsonrpc\":\"2.0\",\"id\":21,\"method\":\"tools/call\","
                          "\"params\":{\"name\":\"doomforge_sandbox\",\"arguments\":{\"mod_dir\":");
        df_jbuf_str(&req, mod_dir);
        df_jbuf_raw(&req, ",\"preset\":\"enemy\",\"out_rawmap_path\":");
        df_jbuf_str(&req, sb_out);
        df_jbuf_raw(&req, "}}}");
        CHECK(send_fn(&child, req.p) == 1, "sent tools/call doomforge_sandbox");
        df_jbuf_free(&req);
        resp = recv_fn(&child);
        res = df_json_get(resp, "result");
        CHECK(res && df_json_bool(res, "isError", 1) == 0, "doomforge_sandbox isError == false");
        df_json_free(resp);
        DeleteFileA(sb_out);

        df_jbuf_init(&req);
        df_jbuf_raw(&req, "{\"jsonrpc\":\"2.0\",\"id\":22,\"method\":\"tools/call\","
                          "\"params\":{\"name\":\"doomforge_live_reload\",\"arguments\":{\"mod_dir\":");
        df_jbuf_str(&req, mod_dir);
        df_jbuf_raw(&req, ",\"pid\":999993,\"timeout_ms\":15}}}");
        CHECK(send_fn(&child, req.p) == 1, "sent tools/call doomforge_live_reload");
        df_jbuf_free(&req);
        resp = recv_fn(&child);
        res = df_json_get(resp, "result");
        CHECK(res && df_json_bool(res, "isError", 1) == 0, "doomforge_live_reload isError == false");
        df_json_free(resp);

        df_jbuf_init(&req);
        df_jbuf_raw(&req, "{\"jsonrpc\":\"2.0\",\"id\":23,\"method\":\"tools/call\","
                          "\"params\":{\"name\":\"doomforge_episode_audit\",\"arguments\":{\"episode_dir\":");
        df_jbuf_str(&req, ep_dir);
        df_jbuf_raw(&req, "}}}");
        CHECK(send_fn(&child, req.p) == 1, "sent tools/call doomforge_episode_audit");
        df_jbuf_free(&req);
        resp = recv_fn(&child);
        res = df_json_get(resp, "result");
        CHECK(res && df_json_bool(res, "isError", 1) == 0, "doomforge_episode_audit isError == false");
        df_json_free(resp);
        remove_tree_ascii(ep_dir);
    }

    /* 10c. tools/call: doomforge_vscript_catalog, doomforge_vscript_compile, doomforge_vscript_inspect */
    {
        char vs_doc_path[1200] = "";
        df_diag_list_t vs_diags;
        df_diag_list_init(&vs_diags);
        CHECK(df_vscript_init_doc(NULL, mod_dir, "logic", "mcp_proc", "weapon-proc", NULL,
                                  vs_doc_path, sizeof(vs_doc_path), &vs_diags) == 1,
              "scaffolded logic graph for MCP vscript compile test");
        df_diag_list_free(&vs_diags);

        CHECK(send_fn(&child, "{\"jsonrpc\":\"2.0\",\"id\":24,\"method\":\"tools/call\","
                              "\"params\":{\"name\":\"doomforge_vscript_catalog\","
                              "\"arguments\":{\"query\":\"spawn\",\"module\":\"entity\"}}}") == 1,
              "sent tools/call doomforge_vscript_catalog");
        resp = recv_fn(&child);
        res = df_json_get(resp, "result");
        CHECK(res && df_json_bool(res, "isError", 1) == 0, "doomforge_vscript_catalog isError == false");
        {
            const df_jval_t *sc = df_json_get(res, "structuredContent");
            CHECK(sc && df_json_i64(sc, "engine_api_nodes", 0) >= 784 && df_json_i64(sc, "sdk_kits", 0) == 18,
                  "doomforge_vscript_catalog reports >= 784 API nodes and 18 SDK kits");
        }
        df_json_free(resp);

        df_jbuf_init(&req);
        df_jbuf_raw(&req, "{\"jsonrpc\":\"2.0\",\"id\":25,\"method\":\"tools/call\","
                          "\"params\":{\"name\":\"doomforge_vscript_compile\",\"arguments\":{\"mod_dir\":");
        df_jbuf_str(&req, mod_dir);
        df_jbuf_raw(&req, ",\"doc_path\":");
        df_jbuf_str(&req, vs_doc_path);
        df_jbuf_raw(&req, "}}}");
        CHECK(send_fn(&child, req.p) == 1, "sent tools/call doomforge_vscript_compile");
        df_jbuf_free(&req);
        resp = recv_fn(&child);
        res = df_json_get(resp, "result");
        CHECK(res && df_json_bool(res, "isError", 1) == 0, "doomforge_vscript_compile isError == false");
        df_json_free(resp);

        df_jbuf_init(&req);
        df_jbuf_raw(&req, "{\"jsonrpc\":\"2.0\",\"id\":26,\"method\":\"tools/call\","
                          "\"params\":{\"name\":\"doomforge_vscript_inspect\",\"arguments\":{\"mod_dir\":");
        df_jbuf_str(&req, mod_dir);
        df_jbuf_raw(&req, ",\"rel_path\":\"scripts/mcp_proc.lua\"}}}");
        CHECK(send_fn(&child, req.p) == 1, "sent tools/call doomforge_vscript_inspect");
        df_jbuf_free(&req);
        resp = recv_fn(&child);
        res = df_json_get(resp, "result");
        CHECK(res && df_json_bool(res, "isError", 1) == 0, "doomforge_vscript_inspect isError == false");
        {
            const df_jval_t *sc = df_json_get(res, "structuredContent");
            CHECK(sc && df_json_bool(sc, "has_visual_sidecar", 0) == 1,
                  "doomforge_vscript_inspect linked compiled Lua to its visual sidecar");
        }
        df_json_free(resp);
    }

    /* 10d. tools/call: doomforge_world_builder & doomforge_compose_entity (Phase 7) */
    {
        df_jbuf_init(&req);
        df_jbuf_raw(&req, "{\"jsonrpc\":\"2.0\",\"id\":265,\"method\":\"tools/call\","
                          "\"params\":{\"name\":\"doomforge_world_builder\",\"arguments\":{\"action\":\"init\","
                          "\"mod_dir\":");
        df_jbuf_str(&req, mod_dir);
        df_jbuf_raw(&req, ",\"room_name\":\"arena_01\",\"template_id\":\"arena_starter\"}}}");
        CHECK(send_fn(&child, req.p) == 1, "sent tools/call doomforge_world_builder init");
        df_jbuf_free(&req);
        resp = recv_fn(&child);
        res = df_json_get(resp, "result");
        CHECK(res && df_json_bool(res, "isError", 1) == 0, "doomforge_world_builder init isError == false");
        df_json_free(resp);

        df_jbuf_init(&req);
        df_jbuf_raw(&req, "{\"jsonrpc\":\"2.0\",\"id\":27,\"method\":\"tools/call\","
                          "\"params\":{\"name\":\"doomforge_world_builder\",\"arguments\":{\"action\":\"preview\","
                          "\"mod_dir\":");
        df_jbuf_str(&req, mod_dir);
        df_jbuf_raw(&req, ",\"room_name\":\"arena_01\",\"nav_hull\":\"monster48\"}}}");
        CHECK(send_fn(&child, req.p) == 1, "sent tools/call doomforge_world_builder preview");
        df_jbuf_free(&req);
        resp = recv_fn(&child);
        res = df_json_get(resp, "result");
        CHECK(res && df_json_bool(res, "isError", 1) == 0, "doomforge_world_builder preview isError == false");
        {
            const df_jval_t *sc = df_json_get(res, "structuredContent");
            CHECK(sc && strcmp(df_json_str(sc, "command", ""), "worldedit") == 0 &&
                  df_json_get(sc, "preview") != NULL,
                  "doomforge_world_builder returned structured worldedit preview envelope");
        }
        df_json_free(resp);

        df_jbuf_init(&req);
        df_jbuf_raw(&req, "{\"jsonrpc\":\"2.0\",\"id\":28,\"method\":\"tools/call\","
                          "\"params\":{\"name\":\"doomforge_compose_entity\",\"arguments\":{\"action\":\"init\","
                          "\"domain\":\"weapon\",\"mod_dir\":");
        df_jbuf_str(&req, mod_dir);
        df_jbuf_raw(&req, ",\"name\":\"mcp_rail\",\"template_id\":\"arc_rail_cannon\"}}}");
        CHECK(send_fn(&child, req.p) == 1, "sent tools/call doomforge_compose_entity init");
        df_jbuf_free(&req);
        resp = recv_fn(&child);
        res = df_json_get(resp, "result");
        CHECK(res && df_json_bool(res, "isError", 1) == 0, "doomforge_compose_entity init isError == false");
        df_json_free(resp);

        df_jbuf_init(&req);
        df_jbuf_raw(&req, "{\"jsonrpc\":\"2.0\",\"id\":29,\"method\":\"tools/call\","
                          "\"params\":{\"name\":\"doomforge_compose_entity\",\"arguments\":{\"action\":\"preview\","
                          "\"domain\":\"weapon\",\"mod_dir\":");
        df_jbuf_str(&req, mod_dir);
        df_jbuf_raw(&req, ",\"name\":\"mcp_rail\"}}}");
        CHECK(send_fn(&child, req.p) == 1, "sent tools/call doomforge_compose_entity preview");
        df_jbuf_free(&req);
        resp = recv_fn(&child);
        res = df_json_get(resp, "result");
        CHECK(res && df_json_bool(res, "isError", 1) == 0, "doomforge_compose_entity preview isError == false");
        {
            const df_jval_t *sc = df_json_get(res, "structuredContent");
            const df_jval_t *pv = sc ? df_json_get(sc, "preview") : NULL;
            CHECK(pv && df_json_get(pv, "recoil") != NULL && df_json_get(pv, "spread_10m") != NULL,
                  "doomforge_compose_entity preview returned weapon spread & recoil curves");
        }
        df_json_free(resp);

        df_jbuf_init(&req);
        df_jbuf_raw(&req, "{\"jsonrpc\":\"2.0\",\"id\":30,\"method\":\"tools/call\","
                          "\"params\":{\"name\":\"doomforge_compose_entity\",\"arguments\":{\"action\":\"compile\","
                          "\"domain\":\"weapon\",\"mod_dir\":");
        df_jbuf_str(&req, mod_dir);
        df_jbuf_raw(&req, ",\"name\":\"mcp_rail\"}}}");
        CHECK(send_fn(&child, req.p) == 1, "sent tools/call doomforge_compose_entity compile");
        df_jbuf_free(&req);
        resp = recv_fn(&child);
        res = df_json_get(resp, "result");
        CHECK(res && df_json_bool(res, "isError", 1) == 0, "doomforge_compose_entity compile isError == false");
        df_json_free(resp);

        /* Phase 8 MCP tools: doomforge_code_intel, doomforge_frontier_studio, doomforge_deep_tune */
        df_jbuf_init(&req);
        df_jbuf_raw(&req, "{\"jsonrpc\":\"2.0\",\"id\":31,\"method\":\"tools/call\","
                          "\"params\":{\"name\":\"doomforge_code_intel\",\"arguments\":{\"action\":\"complete\","
                          "\"mod_dir\":");
        df_jbuf_str(&req, mod_dir);
        df_jbuf_raw(&req, ",\"rel_path\":\"scripts/main.lua\",\"line\":1,\"col\":1}}}");
        CHECK(send_fn(&child, req.p) == 1, "sent tools/call doomforge_code_intel complete");
        df_jbuf_free(&req);
        resp = recv_fn(&child);
        res = df_json_get(resp, "result");
        CHECK(res && df_json_bool(res, "isError", 1) == 0, "doomforge_code_intel complete isError == false");
        df_json_free(resp);

        df_jbuf_init(&req);
        df_jbuf_raw(&req, "{\"jsonrpc\":\"2.0\",\"id\":32,\"method\":\"tools/call\","
                          "\"params\":{\"name\":\"doomforge_frontier_studio\",\"arguments\":{\"studio\":\"playable\","
                          "\"action\":\"list\",\"mod_dir\":");
        df_jbuf_str(&req, mod_dir);
        df_jbuf_raw(&req, "}}}");
        CHECK(send_fn(&child, req.p) == 1, "sent tools/call doomforge_frontier_studio list");
        df_jbuf_free(&req);
        resp = recv_fn(&child);
        res = df_json_get(resp, "result");
        CHECK(res && df_json_bool(res, "isError", 1) == 0, "doomforge_frontier_studio list isError == false");
        df_json_free(resp);

        df_jbuf_init(&req);
        df_jbuf_raw(&req, "{\"jsonrpc\":\"2.0\",\"id\":33,\"method\":\"tools/call\","
                          "\"params\":{\"name\":\"doomforge_deep_tune\",\"arguments\":{\"domain\":\"skin_matrix\","
                          "\"action\":\"sweep_weapons_poses\",\"mod_dir\":");
        df_jbuf_str(&req, mod_dir);
        df_jbuf_raw(&req, ",\"params\":{\"slug\":\"mcp_praetor\",\"fov_deg\":105}}}}");
        CHECK(send_fn(&child, req.p) == 1, "sent tools/call doomforge_deep_tune skin_matrix");
        df_jbuf_free(&req);
        resp = recv_fn(&child);
        res = df_json_get(resp, "result");
        CHECK(res && df_json_bool(res, "isError", 1) == 0, "doomforge_deep_tune skin_matrix isError == false");
        {
            const df_jval_t *sc = df_json_get(res, "structuredContent");
            const df_jval_t *inner = sc ? df_json_get(sc, "result") : NULL;
            CHECK(inner && df_json_i64(inner, "stock_weapon_count", 0) == 10 &&
                  df_json_i64(inner, "pose_sweep_count", 0) == 24,
                  "doomforge_deep_tune returned 10 stock weapons and 24-pose sweep");
        }
        df_json_free(resp);
    }

    /* 11. tools/call: asset_cook + string id + unknown method (-32601) */
    CHECK(send_fn(&child, "{\"jsonrpc\":\"2.0\",\"id\":\"str-id-19\",\"method\":\"tools/call\","
                          "\"params\":{\"name\":\"asset_cook\",\"arguments\":{\"domain\":\"model\","
                          "\"kind\":\"bmodel\",\"input_path\":\"in.glb\",\"output_path\":\"out.bmodel\"}}}") == 1,
          "sent tools/call asset_cook with string id");
    resp = recv_fn(&child);
    CHECK(resp && strcmp(df_json_str(resp, "id", ""), "str-id-19") == 0, "echoed string JSON-RPC id");
    res = df_json_get(resp, "result");
    CHECK(res && df_json_get(res, "structuredContent") != NULL, "asset_cook returned structuredContent");
    df_json_free(resp);

    CHECK(send_fn(&child, "{\"jsonrpc\":\"2.0\",\"id\":20,\"method\":\"unknown/method\"}") == 1,
          "sent unknown method");
    resp = recv_fn(&child);
    {
        const df_jval_t *err = df_json_get(resp, "error");
        CHECK(err && df_json_i64(err, "code", 0) == -32601, "unknown method returned JSON-RPC -32601");
    }
    df_json_free(resp);

    close_and_wait_mcp(&child, &exit_code);
    CHECK(exit_code == 0, "doomforge.exe mcp exited cleanly with code 0 on stdin EOF");
}

int main(int argc, char **argv)
{
    char exe_path[MAX_PATH];
    char tmp_base[MAX_PATH];
    char root_tmp[MAX_PATH + 64];
    char mod_ndjson[MAX_PATH + 96];
    char mod_clen[MAX_PATH + 96];

    (void)argc;
    (void)argv;

    CHECK(locate_doomforge_exe(exe_path, sizeof(exe_path)) == 1, "located build\\doomforge.exe");

    GetTempPathA(sizeof(tmp_base), tmp_base);
    snprintf(root_tmp, sizeof(root_tmp), "%sdf_mcp_test_%lu", tmp_base, (unsigned long)GetCurrentProcessId());
    remove_tree_ascii(root_tmp);
    df_cli_ensure_dir_tree(root_tmp);

    snprintf(mod_ndjson, sizeof(mod_ndjson), "%s\\mod_ndjson", root_tmp);
    snprintf(mod_clen, sizeof(mod_clen), "%s\\mod_content_length", root_tmp);

    /* Session 1: Newline-delimited JSON-RPC 2.0 */
    exercise_mcp_protocol(exe_path, mod_ndjson, 0);

    /* Session 2: Content-Length: <N>\r\n\r\n LSP/MCP binary framing */
    exercise_mcp_protocol(exe_path, mod_clen, 1);

    remove_tree_ascii(root_tmp);

    printf("mcp_stdio_test: %d check(s), %d failure(s)\n", g_checks, g_failures);
    return g_failures ? 1 : 0;
}
