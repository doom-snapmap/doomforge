/* dflv_livelink.cpp -- Pre-gated < 50 ms Live-Link client over
 * \\.\pipe\snapmap-plus-livelink.<pid>. Runs df_core_build_mod + df_audit_mod
 * before opening the pipe so invalid headers or declarations never reach DOOM
 * and never trigger ResourceReconstruct staticResource lifetime demotion.
 */
#define WIN32_LEAN_AND_MEAN
#include <windows.h>

#include <cstdio>
#include <cstdlib>
#include <cstring>

#include "df_livelink.h"
#include "../../audit/df_audit.h"
#include "../../cli/cli_internal.h"

static double qpc_elapsed_ms(LARGE_INTEGER t0, LARGE_INTEGER freq)
{
    LARGE_INTEGER t1;
    QueryPerformanceCounter(&t1);
    if (freq.QuadPart <= 0) return 0.0;
    return (double)(t1.QuadPart - t0.QuadPart) * 1000.0 / (double)freq.QuadPart;
}

static size_t discover_named_pipes_prefix(const char *prefix, char (*out_pipes)[256], size_t max_pipes)
{
    char pattern[256];
    WIN32_FIND_DATAA fd;
    HANDLE hFind;
    size_t found = 0;
    size_t plen = strlen(prefix);

    snprintf(pattern, sizeof(pattern), "\\\\.\\pipe\\%s*", prefix);
    hFind = FindFirstFileA(pattern, &fd);
    if (hFind != INVALID_HANDLE_VALUE) {
        do {
            if (_strnicmp(fd.cFileName, prefix, plen) == 0) {
                if (out_pipes && found < max_pipes) {
                    snprintf(out_pipes[found], 256, "\\\\.\\pipe\\%s", fd.cFileName);
                }
                found++;
            }
        } while (FindNextFileA(hFind, &fd));
        FindClose(hFind);
        return found;
    }

    /* Fallback full \\.\pipe\* scan across NPFS drivers */
    hFind = FindFirstFileA("\\\\.\\pipe\\*", &fd);
    if (hFind != INVALID_HANDLE_VALUE) {
        do {
            if (_strnicmp(fd.cFileName, prefix, plen) == 0) {
                if (out_pipes && found < max_pipes) {
                    snprintf(out_pipes[found], 256, "\\\\.\\pipe\\%s", fd.cFileName);
                }
                found++;
            }
        } while (FindNextFileA(hFind, &fd));
        FindClose(hFind);
    }
    return found;
}

extern "C" size_t df_livelink_discover_pipes(char (*out_pipes)[256], size_t max_pipes)
{
    return discover_named_pipes_prefix("snapmap-plus-livelink", out_pipes, max_pipes);
}

extern "C" size_t df_dap_discover_pipes(char (*out_pipes)[256], size_t max_pipes)
{
    return discover_named_pipes_prefix("snapmap-plus-dap", out_pipes, max_pipes);
}

static void detect_mod_domains(const char *mod_dir, const char **out_doms, size_t *out_count)
{
    static const struct {
        const char *subdir;
        const char *domain;
    } k_probes[] = {
        { "materials",   "materials" },
        { "environments","materials" },
        { "images",      "textures"  },
        { "meshes",      "md6"       },
        { "animations",  "md6"       },
        { "effects",     "fx"        },
        { "particles",   "fx"        },
        { "fga",         "fx"        },
        { "sounds",      "audio"     },
        { "audio",       "audio"     },
        { "player\\huds","hud"       },
        { "fonts",       "hud"       },
        { "scripts",     "scripts"   },
        { "entities",    "scripts"   }
    };
    size_t count = 0;
    for (size_t i = 0; i < sizeof(k_probes) / sizeof(k_probes[0]); i++) {
        char probe[1200];
        df_cli_join_path(probe, sizeof(probe), mod_dir, k_probes[i].subdir);
        if (df_cli_dir_exists(probe)) {
            int dup = 0;
            for (size_t k = 0; k < count; k++) {
                if (strcmp(out_doms[k], k_probes[i].domain) == 0) {
                    dup = 1;
                    break;
                }
            }
            if (!dup && count < 8) {
                out_doms[count++] = k_probes[i].domain;
            }
        }
    }
    if (count == 0) {
        out_doms[count++] = "scripts";
    }
    *out_count = count;
}

static int write_overlapped_all(HANDLE hPipe, const char *buf, size_t len, uint32_t timeout_ms)
{
    HANDLE hEv = CreateEventA(NULL, TRUE, FALSE, NULL);
    if (!hEv) return 0;

    size_t sent = 0;
    while (sent < len) {
        OVERLAPPED ov;
        memset(&ov, 0, sizeof(ov));
        ov.hEvent = hEv;
        ResetEvent(hEv);

        DWORD chunk = (DWORD)(len - sent);
        DWORD wrote = 0;
        BOOL ok = WriteFile(hPipe, buf + sent, chunk, &wrote, &ov);
        if (!ok) {
            DWORD err = GetLastError();
            if (err != ERROR_IO_PENDING) {
                CloseHandle(hEv);
                return 0;
            }
            DWORD w = WaitForSingleObject(hEv, timeout_ms);
            if (w != WAIT_OBJECT_0 || !GetOverlappedResult(hPipe, &ov, &wrote, FALSE)) {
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

static size_t read_overlapped_line(HANDLE hPipe, char *out_buf, size_t cap, uint32_t timeout_ms)
{
    if (!out_buf || cap < 2) return 0;
    out_buf[0] = '\0';

    HANDLE hEv = CreateEventA(NULL, TRUE, FALSE, NULL);
    if (!hEv) return 0;

    LARGE_INTEGER freq, t0;
    QueryPerformanceFrequency(&freq);
    QueryPerformanceCounter(&t0);

    size_t total = 0;
    while (total + 1 < cap) {
        double elapsed = qpc_elapsed_ms(t0, freq);
        if (elapsed >= (double)timeout_ms) break;
        DWORD rem_ms = (DWORD)((double)timeout_ms - elapsed);
        if (rem_ms == 0) rem_ms = 1;

        OVERLAPPED ov;
        memset(&ov, 0, sizeof(ov));
        ov.hEvent = hEv;
        ResetEvent(hEv);

        DWORD got = 0;
        DWORD want = (DWORD)(cap - 1 - total);
        if (want > 512) want = 512;
        BOOL ok = ReadFile(hPipe, out_buf + total, want, &got, &ov);
        if (!ok) {
            DWORD err = GetLastError();
            if (err == ERROR_IO_PENDING) {
                DWORD w = WaitForSingleObject(hEv, rem_ms);
                if (w != WAIT_OBJECT_0) {
                    CancelIoEx(hPipe, &ov);
                    WaitForSingleObject(hEv, 10);
                    break;
                }
                if (!GetOverlappedResult(hPipe, &ov, &got, FALSE)) {
                    break;
                }
            } else {
                break;
            }
        }
        if (got == 0) break;
        total += (size_t)got;
        out_buf[total] = '\0';
        if (memchr(out_buf, '\n', total) != NULL) break;
    }

    CloseHandle(hEv);
    while (total > 0 && (out_buf[total - 1] == '\n' || out_buf[total - 1] == '\r')) {
        out_buf[--total] = '\0';
    }
    return total;
}

static HANDLE connect_pipe_overlapped(const char *pipe_path, uint32_t timeout_ms)
{
    LARGE_INTEGER freq, t0;
    QueryPerformanceFrequency(&freq);
    QueryPerformanceCounter(&t0);

    for (;;) {
        HANDLE h = CreateFileA(pipe_path, GENERIC_READ | GENERIC_WRITE, 0, NULL,
                               OPEN_EXISTING, FILE_FLAG_OVERLAPPED, NULL);
        if (h != INVALID_HANDLE_VALUE) return h;

        DWORD err = GetLastError();
        if (err != ERROR_PIPE_BUSY) return INVALID_HANDLE_VALUE;

        double elapsed = qpc_elapsed_ms(t0, freq);
        if (elapsed >= (double)timeout_ms) return INVALID_HANDLE_VALUE;
        DWORD rem = (DWORD)((double)timeout_ms - elapsed);
        if (rem == 0) rem = 1;
        if (!WaitNamedPipeA(pipe_path, rem)) return INVALID_HANDLE_VALUE;
    }
}

extern "C" int df_livelink_push(df_core_ctx_t *core_opt, const df_livelink_req_t *req,
                                df_livelink_report_t *out_report, df_diag_list_t *diags)
{
    LARGE_INTEGER freq, t_start, t_phase;
    df_livelink_report_t rep;
    uint32_t wait_ms;
    int has_mod;

    QueryPerformanceFrequency(&freq);
    QueryPerformanceCounter(&t_start);

    memset(&rep, 0, sizeof(rep));
    if (!req) {
        df_diag_add(diags, 0, DF_SEV_ERROR, "DF_LIVELINK_NULL_REQ", "", 0,
                    "df_livelink_push requires a non-NULL request.");
        if (out_report) *out_report = rep;
        return 0;
    }

    wait_ms = req->timeout_ms > 0 ? req->timeout_ms : 4000;
    has_mod = (req->mod_dir && req->mod_dir[0]) ? 1 : 0;

    /* 1. Mandatory Offline Pre-Gate (df_core_build_mod + df_audit_mod) */
    if (has_mod && !req->skip_pregate) {
        df_core_ctx_t local_core;
        df_core_ctx_t *eff_core = core_opt;
        int owns_core = 0;
        df_build_summary_t bsum;
        df_audit_opts_t aopts = { 0, 0, 0, 4 };
        df_audit_report_t arep;
        df_diag_list_t gate_diags;
        int build_ok = 0;
        int audit_ok = 0;

        QueryPerformanceCounter(&t_phase);
        rep.pregate_executed = 1;

        if (!eff_core || !eff_core->initialized) {
            char native_dir[1200];
            int needs_stock = 0;
            df_cli_join_path(native_dir, sizeof(native_dir), req->mod_dir, "native");
            if (df_cli_dir_exists(native_dir)) needs_stock = 1;
            memset(&local_core, 0, sizeof(local_core));
            /* Auto-mount stock DOOM archives when mod has native/ stock-diff decls */
            df_core_init(&local_core, needs_stock ? NULL : "__offline_pregate__", NULL, NULL);
            eff_core = &local_core;
            owns_core = 1;
        }

        df_diag_list_init(&gate_diags);
        memset(&bsum, 0, sizeof(bsum));
        memset(&arep, 0, sizeof(arep));

        if (!df_cli_dir_exists(req->mod_dir)) {
            df_diag_add(&gate_diags, 1, DF_SEV_ERROR, "DF_LIVELINK_MISSING_MOD_DIR",
                        req->mod_dir, 0, "Target mod directory does not exist.");
        } else {
            build_ok = df_core_build_mod(eff_core, req->mod_dir, 0, &bsum, &gate_diags);
            if (build_ok && gate_diags.error_count == 0) {
                audit_ok = df_audit_mod(eff_core, req->mod_dir, &aopts, &arep, &gate_diags);
            }
        }

        if (owns_core) {
            df_core_shutdown(&local_core);
        }

        rep.pregate_ms = qpc_elapsed_ms(t_phase, freq);
        snprintf(rep.mod_id, sizeof(rep.mod_id), "%s", bsum.id);
        snprintf(rep.mod_hash, sizeof(rep.mod_hash), "%s", bsum.hash);

        if (diags) {
            for (size_t i = 0; i < gate_diags.count; i++) {
                const df_diag_t *d = &gate_diags.items[i];
                if (d->has_fix) {
                    df_diag_add_fix(diags, d->layer, d->severity, d->code, d->file, d->line, d->message,
                                    d->fix.kind, d->fix.target_path, d->fix.selector,
                                    d->fix.replacement, d->fix.summary);
                } else {
                    df_diag_add(diags, d->layer, d->severity, d->code, d->file, d->line, d->message);
                }
            }
        }

        if (!build_ok || !audit_ok || !arep.passed || gate_diags.error_count > 0) {
            df_diag_list_free(&gate_diags);
            rep.pregate_passed = 0;
            rep.pregate_aborted = 1;
            rep.connected = 0;
            rep.ok = 0;
            snprintf(rep.status, sizeof(rep.status), "%s", "pregate_aborted");
            rep.total_ms = qpc_elapsed_ms(t_start, freq);
            if (out_report) *out_report = rep;
            return 0;
        }

        df_diag_list_free(&gate_diags);
        rep.pregate_passed = 1;
    }

    /* 2. Resolve target \\.\pipe\snapmap-plus-livelink.<id> pipe */
    if (req->pipe_override && req->pipe_override[0]) {
        snprintf(rep.pipe_path, sizeof(rep.pipe_path), "%s", req->pipe_override);
    } else if (req->target_pid > 0) {
        snprintf(rep.pipe_path, sizeof(rep.pipe_path),
                 "\\\\.\\pipe\\snapmap-plus-livelink.%u", req->target_pid);
    } else {
        char discovered[4][256];
        size_t n = df_livelink_discover_pipes(discovered, 4);
        if (n > 0) {
            snprintf(rep.pipe_path, sizeof(rep.pipe_path), "%s", discovered[0]);
        }
    }

    if (!rep.pipe_path[0]) {
        snprintf(rep.pipe_path, sizeof(rep.pipe_path), "%s", "\\\\.\\pipe\\snapmap-plus-livelink*");
        rep.connected = 0;
        rep.ok = 1;
        snprintf(rep.status, sizeof(rep.status), "%s", "offline");
        rep.total_ms = qpc_elapsed_ms(t_start, freq);
        if (out_report) *out_report = rep;
        return 1;
    }

    /* 3. Connect and transmit newline-terminated JSON reload batch */
    QueryPerformanceCounter(&t_phase);
    HANDLE hPipe = connect_pipe_overlapped(rep.pipe_path, wait_ms);
    if (hPipe == INVALID_HANDLE_VALUE) {
        rep.connected = 0;
        rep.ok = 1;
        snprintf(rep.status, sizeof(rep.status), "%s", "offline");
        rep.push_ms = qpc_elapsed_ms(t_phase, freq);
        rep.total_ms = qpc_elapsed_ms(t_start, freq);
        if (out_report) *out_report = rep;
        return 1;
    }

    df_jbuf_t frame;
    df_jbuf_init(&frame);
    if (has_mod) {
        const char *auto_doms[8];
        const char *const *doms = req->domains;
        size_t dom_count = req->domain_count;
        if (!doms || dom_count == 0) {
            detect_mod_domains(req->mod_dir, auto_doms, &dom_count);
            doms = auto_doms;
        }
        df_jbuf_raw(&frame, "{\"op\":\"reload\",\"modDir\":");
        df_jbuf_str(&frame, req->mod_dir);
        df_jbuf_raw(&frame, ",\"mod_dir\":");
        df_jbuf_str(&frame, req->mod_dir);
        df_jbuf_raw(&frame, ",\"preserveState\":");
        df_jbuf_bool(&frame, req->preserve_state ? 1 : 0);
        df_jbuf_raw(&frame, ",\"domains\":[");
        for (size_t i = 0; i < dom_count; i++) {
            if (i > 0) df_jbuf_raw(&frame, ",");
            df_jbuf_str(&frame, doms[i] ? doms[i] : "scripts");
        }
        df_jbuf_raw(&frame, "]}\n");
    } else {
        df_jbuf_raw(&frame, "{\"op\":\"ping\",\"version\":");
        df_jbuf_str(&frame, DOOMFORGE_VERSION);
        df_jbuf_raw(&frame, "}\n");
    }

    int sent = (frame.p && write_overlapped_all(hPipe, frame.p, frame.len, wait_ms));
    df_jbuf_free(&frame);

    if (!sent) {
        CloseHandle(hPipe);
        rep.connected = 0;
        rep.ok = 1;
        snprintf(rep.status, sizeof(rep.status), "%s", "offline");
        rep.push_ms = qpc_elapsed_ms(t_phase, freq);
        rep.total_ms = qpc_elapsed_ms(t_start, freq);
        if (out_report) *out_report = rep;
        return 1;
    }

    rep.connected = 1;
    read_overlapped_line(hPipe, rep.raw_reply, sizeof(rep.raw_reply), wait_ms);
    CloseHandle(hPipe);

    rep.push_ms = qpc_elapsed_ms(t_phase, freq);
    rep.ok = 1;
    snprintf(rep.status, sizeof(rep.status), "%s", "reloaded");

    if (rep.raw_reply[0]) {
        df_jval_t *rdoc = df_json_parse(rep.raw_reply, strlen(rep.raw_reply), NULL, 0);
        if (rdoc && rdoc->type == DF_JSON_OBJECT) {
            if (df_json_get(rdoc, "ok") != NULL) {
                rep.ok = df_json_bool(rdoc, "ok", 1);
            } else if (df_json_get(rdoc, "ack") != NULL) {
                rep.ok = df_json_bool(rdoc, "ack", 1);
            }
            rep.server_elapsed_ms = df_json_f64(rdoc, "elapsed_ms", 0.0);
            rep.server_pid = (uint32_t)df_json_i64(rdoc, "pid", (int64_t)req->target_pid);
            snprintf(rep.renderer, sizeof(rep.renderer), "%s", df_json_str(rdoc, "renderer", ""));
            if (!rep.ok) {
                const char *emsg = df_json_str(rdoc, "error", "Snapmap+ Live-Link reported reload error.");
                snprintf(rep.status, sizeof(rep.status), "%s", "remote_error");
                df_diag_add(diags, 0, DF_SEV_ERROR, "DF_LIVELINK_REMOTE_ERROR",
                            req->mod_dir ? req->mod_dir : "", 0, emsg);
            }
        }
        df_json_free(rdoc);
    }

    rep.total_ms = qpc_elapsed_ms(t_start, freq);
    if (out_report) *out_report = rep;
    return rep.ok;
}
