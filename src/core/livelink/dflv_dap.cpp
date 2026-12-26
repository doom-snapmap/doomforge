/* dflv_dap.cpp -- Standard JSON-RPC / Debug Adapter Protocol (DAP) and 0x32
 * co-op wire telemetry client over \\.\pipe\snapmap-plus-dap.<pid>.
 */
#define WIN32_LEAN_AND_MEAN
#include <windows.h>

#include <cctype>
#include <cstdio>
#include <cstdlib>
#include <cstring>

#include "df_livelink.h"
#include "../../cli/cli_internal.h"

static double dap_qpc_ms(LARGE_INTEGER t0, LARGE_INTEGER freq)
{
    LARGE_INTEGER t1;
    QueryPerformanceCounter(&t1);
    if (freq.QuadPart <= 0) return 0.0;
    return (double)(t1.QuadPart - t0.QuadPart) * 1000.0 / (double)freq.QuadPart;
}

static HANDLE dap_connect_pipe(const char *pipe_path, uint32_t timeout_ms)
{
    LARGE_INTEGER freq, t0;
    QueryPerformanceFrequency(&freq);
    QueryPerformanceCounter(&t0);

    for (;;) {
        HANDLE h = CreateFileA(pipe_path, GENERIC_READ | GENERIC_WRITE, 0, NULL,
                               OPEN_EXISTING, FILE_FLAG_OVERLAPPED, NULL);
        if (h != INVALID_HANDLE_VALUE) return h;
        if (GetLastError() != ERROR_PIPE_BUSY) return INVALID_HANDLE_VALUE;

        double elapsed = dap_qpc_ms(t0, freq);
        if (elapsed >= (double)timeout_ms) return INVALID_HANDLE_VALUE;
        DWORD rem = (DWORD)((double)timeout_ms - elapsed);
        if (rem == 0) rem = 1;
        if (!WaitNamedPipeA(pipe_path, rem)) return INVALID_HANDLE_VALUE;
    }
}

static int dap_write_all(HANDLE hPipe, const char *buf, size_t len, uint32_t timeout_ms)
{
    HANDLE hEv = CreateEventA(NULL, TRUE, FALSE, NULL);
    if (!hEv) return 0;
    size_t sent = 0;
    while (sent < len) {
        OVERLAPPED ov;
        memset(&ov, 0, sizeof(ov));
        ov.hEvent = hEv;
        ResetEvent(hEv);
        DWORD wrote = 0;
        BOOL ok = WriteFile(hPipe, buf + sent, (DWORD)(len - sent), &wrote, &ov);
        if (!ok) {
            if (GetLastError() != ERROR_IO_PENDING) {
                CloseHandle(hEv);
                return 0;
            }
            if (WaitForSingleObject(hEv, timeout_ms) != WAIT_OBJECT_0 ||
                !GetOverlappedResult(hPipe, &ov, &wrote, FALSE)) {
                CancelIoEx(hPipe, &ov);
                CloseHandle(hEv);
                return 0;
            }
        }
        if (wrote == 0) {
            CloseHandle(hEv);
            return 0;
        }
        sent += (size_t)wrote;
    }
    CloseHandle(hEv);
    return 1;
}

static int parse_dap_content_length(const char *hdr, size_t hdr_len, size_t *out_len)
{
    const char *needle = "content-length:";
    size_t nlen = 15;
    *out_len = 0;
    for (size_t i = 0; i + nlen <= hdr_len; i++) {
        if (_strnicmp(hdr + i, needle, nlen) == 0 &&
            (i == 0 || hdr[i - 1] == '\n' || hdr[i - 1] == '\r')) {
            size_t p = i + nlen;
            size_t val = 0;
            int digits = 0;
            while (p < hdr_len && (hdr[p] == ' ' || hdr[p] == '\t')) p++;
            while (p < hdr_len && isdigit((unsigned char)hdr[p])) {
                val = val * 10 + (size_t)(hdr[p] - '0');
                p++;
                digits++;
            }
            if (digits > 0 && val <= (16u << 20)) {
                *out_len = val;
                return 1;
            }
            return 0;
        }
    }
    return 0;
}

/* Read one complete DAP / JSON-RPC response frame (supports both Content-Length and NDJSON). */
static char *dap_read_frame(HANDLE hPipe, uint32_t timeout_ms)
{
    HANDLE hEv = CreateEventA(NULL, TRUE, FALSE, NULL);
    if (!hEv) return NULL;

    LARGE_INTEGER freq, t0;
    QueryPerformanceFrequency(&freq);
    QueryPerformanceCounter(&t0);

    df_jbuf_t rx;
    df_jbuf_init(&rx);
    char *extracted = NULL;

    for (;;) {
        if (rx.p && rx.len > 0) {
            size_t s = 0;
            while (s < rx.len && (rx.p[s] == ' ' || rx.p[s] == '\t' || rx.p[s] == '\r' || rx.p[s] == '\n')) s++;
            if (s < rx.len) {
                const char *cur = rx.p + s;
                size_t avail = rx.len - s;
                if (cur[0] == '{' || cur[0] == '[') {
                    const char *nl = (const char *)memchr(cur, '\n', avail);
                    if (nl) {
                        size_t mlen = (size_t)(nl - cur);
                        while (mlen > 0 && (cur[mlen - 1] == '\r' || cur[mlen - 1] == ' ')) mlen--;
                        extracted = df_cli_strndup(cur, mlen);
                        break;
                    }
                } else {
                    for (size_t h = 0; h + 1 < avail; h++) {
                        size_t tlen = 0;
                        if (h + 3 < avail && cur[h] == '\r' && cur[h + 1] == '\n' &&
                            cur[h + 2] == '\r' && cur[h + 3] == '\n') tlen = 4;
                        else if (cur[h] == '\n' && cur[h + 1] == '\n') tlen = 2;
                        if (tlen > 0) {
                            size_t body_len = 0;
                            if (parse_dap_content_length(cur, h, &body_len) &&
                                avail >= h + tlen + body_len) {
                                extracted = df_cli_strndup(cur + h + tlen, body_len);
                            }
                            break;
                        }
                    }
                    if (extracted) break;
                }
            }
        }

        double elapsed = dap_qpc_ms(t0, freq);
        if (elapsed >= (double)timeout_ms) break;
        DWORD rem = (DWORD)((double)timeout_ms - elapsed);
        if (rem == 0) rem = 1;

        OVERLAPPED ov;
        memset(&ov, 0, sizeof(ov));
        ov.hEvent = hEv;
        ResetEvent(hEv);

        char chunk[2048];
        DWORD got = 0;
        BOOL ok = ReadFile(hPipe, chunk, sizeof(chunk), &got, &ov);
        if (!ok) {
            if (GetLastError() == ERROR_IO_PENDING) {
                if (WaitForSingleObject(hEv, rem) != WAIT_OBJECT_0) {
                    CancelIoEx(hPipe, &ov);
                    WaitForSingleObject(hEv, 10);
                    break;
                }
                if (!GetOverlappedResult(hPipe, &ov, &got, FALSE)) break;
            } else {
                break;
            }
        }
        if (got == 0) break;
        df_jbuf_raw_n(&rx, chunk, (size_t)got);
    }

    if (!extracted && rx.p && rx.len > 0) {
        size_t s = 0;
        while (s < rx.len && isspace((unsigned char)rx.p[s])) s++;
        size_t e = rx.len;
        while (e > s && isspace((unsigned char)rx.p[e - 1])) e--;
        if (e > s && (rx.p[s] == '{' || rx.p[s] == '[')) {
            extracted = df_cli_strndup(rx.p + s, e - s);
        }
    }

    df_jbuf_free(&rx);
    CloseHandle(hEv);
    return extracted;
}

static void build_dap_arguments(const df_dap_req_t *req, const char *op, df_jbuf_t *jb)
{
    int thread_id = req->thread_id > 0 ? req->thread_id : 1;
    df_jbuf_raw(jb, "{");
    int need_comma = 0;

    if (req->mod_id && req->mod_id[0]) {
        df_jbuf_raw(jb, "\"mod\":");
        df_jbuf_str(jb, req->mod_id);
        need_comma = 1;
    }

    if (_stricmp(op, "setBreakpoints") == 0) {
        const char *src = (req->source_path && req->source_path[0]) ? req->source_path : "scripts/main.lua";
        if (need_comma) df_jbuf_raw(jb, ",");
        df_jbuf_raw(jb, "\"source\":{\"path\":");
        df_jbuf_str(jb, src);
        df_jbuf_raw(jb, "},\"lines\":[");
        for (size_t i = 0; i < req->line_count; i++) {
            if (i > 0) df_jbuf_raw(jb, ",");
            df_jbuf_i64(jb, req->lines[i]);
        }
        df_jbuf_raw(jb, "],\"breakpoints\":[");
        for (size_t i = 0; i < req->line_count; i++) {
            if (i > 0) df_jbuf_raw(jb, ",");
            df_jbuf_raw(jb, "{\"line\":");
            df_jbuf_i64(jb, req->lines[i]);
            if (req->condition && req->condition[0]) {
                df_jbuf_raw(jb, ",\"condition\":");
                df_jbuf_str(jb, req->condition);
            }
            df_jbuf_raw(jb, "}");
        }
        df_jbuf_raw(jb, "]");
    } else if (_stricmp(op, "continue") == 0 || _stricmp(op, "next") == 0 ||
               _stricmp(op, "stepIn") == 0 || _stricmp(op, "stepOut") == 0 ||
               _stricmp(op, "stackTrace") == 0) {
        if (need_comma) df_jbuf_raw(jb, ",");
        df_jbuf_printf(jb, "\"threadId\":%d", thread_id);
    } else if (_stricmp(op, "scopes") == 0) {
        if (need_comma) df_jbuf_raw(jb, ",");
        df_jbuf_printf(jb, "\"frameId\":%d", req->frame_id);
    } else if (_stricmp(op, "variables") == 0) {
        int vref = req->variables_reference > 0 ? req->variables_reference : 1;
        if (need_comma) df_jbuf_raw(jb, ",");
        df_jbuf_printf(jb, "\"variablesReference\":%d", vref);
    } else if (_stricmp(op, "evaluate") == 0) {
        if (need_comma) df_jbuf_raw(jb, ",");
        df_jbuf_raw(jb, "\"expression\":");
        df_jbuf_str(jb, req->expression ? req->expression : "");
        df_jbuf_printf(jb, ",\"frameId\":%d,\"context\":\"watch\"", req->frame_id);
    }

    df_jbuf_raw(jb, "}");
}

extern "C" void df_dap_report_free(df_dap_report_t *rep)
{
    if (!rep) return;
    free(rep->response_json);
    rep->response_json = NULL;
}

extern "C" int df_dap_request(const df_dap_req_t *req, df_dap_report_t *out_report, df_diag_list_t *diags)
{
    LARGE_INTEGER freq, t0;
    df_dap_report_t rep;
    uint32_t wait_ms;
    int seq;

    QueryPerformanceFrequency(&freq);
    QueryPerformanceCounter(&t0);

    memset(&rep, 0, sizeof(rep));
    if (!req || !req->op || !req->op[0]) {
        df_diag_add(diags, 0, DF_SEV_ERROR, "DF_DAP_INVALID_OP", "", 0,
                    "df_dap_request requires a non-empty DAP operation name.");
        if (out_report) *out_report = rep;
        return 0;
    }

    wait_ms = req->timeout_ms > 0 ? req->timeout_ms : 1000;
    seq = req->seq > 0 ? req->seq : 1;
    rep.request_seq = seq;
    snprintf(rep.command, sizeof(rep.command), "%s", req->op);

    if (req->pipe_override && req->pipe_override[0]) {
        snprintf(rep.pipe_path, sizeof(rep.pipe_path), "%s", req->pipe_override);
    } else if (req->target_pid > 0) {
        snprintf(rep.pipe_path, sizeof(rep.pipe_path),
                 "\\\\.\\pipe\\snapmap-plus-dap.%u", req->target_pid);
    } else {
        char discovered[4][256];
        size_t n = df_dap_discover_pipes(discovered, 4);
        if (n > 0) {
            snprintf(rep.pipe_path, sizeof(rep.pipe_path), "%s", discovered[0]);
        }
    }

    if (!rep.pipe_path[0]) {
        snprintf(rep.pipe_path, sizeof(rep.pipe_path), "%s", "\\\\.\\pipe\\snapmap-plus-dap*");
        snprintf(rep.error_message, sizeof(rep.error_message), "%s",
                 "No active Snapmap+ Lua DAP pipe discovered.");
        df_diag_add(diags, 0, DF_SEV_WARNING, "DF_DAP_OFFLINE", rep.pipe_path, 0, rep.error_message);
        rep.elapsed_ms = dap_qpc_ms(t0, freq);
        if (out_report) *out_report = rep;
        return 0;
    }

    HANDLE hPipe = dap_connect_pipe(rep.pipe_path, wait_ms);
    if (hPipe == INVALID_HANDLE_VALUE) {
        snprintf(rep.error_message, sizeof(rep.error_message), "%s",
                 "Could not connect to Snapmap+ Lua DAP named pipe.");
        df_diag_add(diags, 0, DF_SEV_WARNING, "DF_DAP_CONNECT_FAILED", rep.pipe_path, 0, rep.error_message);
        rep.elapsed_ms = dap_qpc_ms(t0, freq);
        if (out_report) *out_report = rep;
        return 0;
    }

    df_jbuf_t args_jb, body_jb, wire_jb;
    df_jbuf_init(&args_jb);
    df_jbuf_init(&body_jb);
    df_jbuf_init(&wire_jb);

    build_dap_arguments(req, req->op, &args_jb);

    df_jbuf_printf(&body_jb, "{\"jsonrpc\":\"2.0\",\"id\":%d,\"seq\":%d,\"type\":\"request\",\"command\":",
                   seq, seq);
    df_jbuf_str(&body_jb, req->op);
    df_jbuf_raw(&body_jb, ",\"method\":");
    df_jbuf_str(&body_jb, req->op);
    df_jbuf_raw(&body_jb, ",\"arguments\":");
    df_jbuf_raw(&body_jb, args_jb.p ? args_jb.p : "{}");
    df_jbuf_raw(&body_jb, ",\"params\":");
    df_jbuf_raw(&body_jb, args_jb.p ? args_jb.p : "{}");
    df_jbuf_raw(&body_jb, "}");

    if (req->use_content_length) {
        df_jbuf_printf(&wire_jb, "Content-Length: %zu\r\n\r\n", body_jb.len);
        if (body_jb.p) df_jbuf_raw_n(&wire_jb, body_jb.p, body_jb.len);
    } else {
        if (body_jb.p) df_jbuf_raw_n(&wire_jb, body_jb.p, body_jb.len);
        df_jbuf_raw(&wire_jb, "\n");
    }

    int sent = (wire_jb.p && dap_write_all(hPipe, wire_jb.p, wire_jb.len, wait_ms));
    df_jbuf_free(&args_jb);
    df_jbuf_free(&body_jb);
    df_jbuf_free(&wire_jb);

    if (!sent) {
        CloseHandle(hPipe);
        snprintf(rep.error_message, sizeof(rep.error_message), "%s",
                 "Failed writing DAP request frame to named pipe.");
        df_diag_add(diags, 0, DF_SEV_ERROR, "DF_DAP_WRITE_FAILED", rep.pipe_path, 0, rep.error_message);
        rep.elapsed_ms = dap_qpc_ms(t0, freq);
        if (out_report) *out_report = rep;
        return 0;
    }

    rep.connected = 1;
    rep.response_json = dap_read_frame(hPipe, wait_ms);
    CloseHandle(hPipe);

    if (!rep.response_json || !rep.response_json[0]) {
        free(rep.response_json);
        rep.response_json = NULL;
        snprintf(rep.error_message, sizeof(rep.error_message), "%s",
                 "Timed out or received empty response from Snapmap+ DAP server.");
        df_diag_add(diags, 0, DF_SEV_ERROR, "DF_DAP_EMPTY_RESPONSE", rep.pipe_path, 0, rep.error_message);
        rep.elapsed_ms = dap_qpc_ms(t0, freq);
        if (out_report) *out_report = rep;
        return 0;
    }

    df_jval_t *doc = df_json_parse(rep.response_json, strlen(rep.response_json), NULL, 0);
    if (!doc || doc->type != DF_JSON_OBJECT) {
        df_json_free(doc);
        snprintf(rep.error_message, sizeof(rep.error_message), "%s",
                 "Malformed JSON in Snapmap+ DAP response.");
        df_diag_add(diags, 0, DF_SEV_ERROR, "DF_DAP_BAD_JSON", rep.pipe_path, 0, rep.error_message);
        rep.elapsed_ms = dap_qpc_ms(t0, freq);
        if (out_report) *out_report = rep;
        return 0;
    }

    rep.ok = 1;
    if (df_json_get(doc, "success") != NULL && !df_json_bool(doc, "success", 1)) {
        rep.ok = 0;
    }
    if (df_json_get(doc, "ok") != NULL && !df_json_bool(doc, "ok", 1)) {
        rep.ok = 0;
    }
    const df_jval_t *err_obj = df_json_get(doc, "error");
    if (err_obj && err_obj->type != DF_JSON_NULL) {
        rep.ok = 0;
        if (err_obj->type == DF_JSON_STRING) {
            snprintf(rep.error_message, sizeof(rep.error_message), "%s", err_obj->sval ? err_obj->sval : "DAP error");
        } else {
            snprintf(rep.error_message, sizeof(rep.error_message), "%s",
                     df_json_str(err_obj, "message", "DAP error"));
        }
    } else if (!rep.ok) {
        snprintf(rep.error_message, sizeof(rep.error_message), "%s",
                 df_json_str(doc, "message", "DAP request rejected."));
    }

    if (!rep.ok) {
        df_diag_add(diags, 0, DF_SEV_ERROR, "DF_DAP_REMOTE_REJECTED",
                    rep.pipe_path, 0, rep.error_message);
    }

    df_json_free(doc);
    rep.elapsed_ms = dap_qpc_ms(t0, freq);
    if (out_report) *out_report = rep;
    return rep.ok;
}
