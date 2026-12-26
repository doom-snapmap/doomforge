/* df_livelink.h -- Pre-gated < 50 ms DOOM 2016 Live-Link client
 * (\\.\pipe\snapmap-plus-livelink.<pid>) and Lua 5.4.9 DAP / 0x32 wire
 * telemetry client (\\.\pipe\snapmap-plus-dap.<pid>).
 */
#ifndef DF_LIVELINK_H
#define DF_LIVELINK_H

#include <stddef.h>
#include <stdint.h>

#include "../df_core.h"

#ifdef __cplusplus
extern "C" {
#endif

/* Discover active \\.\pipe\snapmap-plus-livelink* named pipes on the local machine.
 * Writes full "\\.\pipe\<name>" paths into out_pipes[0..count-1] and returns total found. */
size_t df_livelink_discover_pipes(char (*out_pipes)[256], size_t max_pipes);

/* Discover active \\.\pipe\snapmap-plus-dap* named pipes on the local machine. */
size_t df_dap_discover_pipes(char (*out_pipes)[256], size_t max_pipes);

typedef struct df_livelink_req_s {
    const char *mod_dir;            /* target Rule-46 mod workspace (empty/NULL = ping only) */
    const char *pipe_override;      /* optional explicit pipe path (e.g. unit test mock pipe) */
    uint32_t target_pid;            /* optional target DOOM PID (0 = auto-discover) */
    uint32_t timeout_ms;            /* pipe connect/read timeout in ms (0 = default 250 ms) */
    int preserve_state;             /* 1 = preserve Lua store & entity.state across hot-swap */
    int skip_pregate;               /* 0 = mandatory df_core_build_mod + df_audit_mod pre-gate */
    const char *const *domains;     /* optional domain list: materials, textures, md6, fx, audio, hud, scripts */
    size_t domain_count;
} df_livelink_req_t;

typedef struct df_livelink_report_s {
    int ok;                         /* 1 if pre-gate passed and (offline probe or remote ok) */
    int pregate_executed;           /* 1 if offline build + audit pre-gate ran */
    int pregate_passed;             /* 1 if offline pre-gate passed with 0 errors */
    int pregate_aborted;            /* 1 if pre-gate failed and blocked pipe transmission */
    int connected;                  /* 1 if pipe connected and request was delivered */
    uint32_t server_pid;            /* remote DOOM PID if reported */
    double pregate_ms;              /* offline pre-gate duration in ms */
    double push_ms;                 /* named-pipe round-trip duration in ms */
    double total_ms;                /* end-to-end duration in ms */
    double server_elapsed_ms;       /* in-engine EndFrame reload duration reported by Snapmap+ */
    char mod_id[64];                /* verified 8-char Rule-46 salt */
    char mod_hash[65];              /* verified 64-char Rule-46 bundle SHA-256 */
    char renderer[16];              /* "vk" or "gl" when reported by Snapmap+ */
    char pipe_path[256];            /* resolved \\.\pipe\snapmap-plus-livelink.<id> path */
    char status[64];                /* "reloaded", "offline", "pregate_aborted", "remote_error" */
    char raw_reply[1024];           /* raw single-line JSON reply received from pipe */
} df_livelink_report_t;

/* Pre-validate `req->mod_dir` offline (aborting before touching the pipe if any binary
 * header, lexer grammar, look, or Lua check fails so DOOM never enters ResourceReconstruct),
 * then push a newline-delimited JSON reload batch to \\.\pipe\snapmap-plus-livelink.<pid>.
 * Returns 1 when `out_report->ok == 1`, 0 on pre-gate failure or explicit remote error. */
int df_livelink_push(df_core_ctx_t *core_opt, const df_livelink_req_t *req,
                     df_livelink_report_t *out_report, df_diag_list_t *diags);

/* ---------------- Lua 5.4.9 DAP & 0x32 Co-op Wire Client ---------------- */

typedef struct df_dap_req_s {
    const char *op;                 /* setBreakpoints, continue, next, stepIn, stepOut, stackTrace, scopes, variables, evaluate, netWireStats */
    const char *pipe_override;      /* optional explicit \\.\pipe\snapmap-plus-dap.<id> */
    uint32_t target_pid;            /* optional target DOOM PID (0 = auto-discover) */
    uint32_t timeout_ms;            /* timeout in ms (0 = default 1000 ms) */
    int seq;                        /* DAP sequence number (0 = default 1) */
    int use_content_length;         /* 0 = newline-delimited JSON, 1 = Content-Length framing */
    const char *mod_id;             /* target mod salt or folder name */
    const char *source_path;        /* mod-relative Lua script path for setBreakpoints */
    const int *lines;               /* 1-based breakpoint line numbers */
    size_t line_count;
    const char *condition;          /* optional conditional breakpoint Lua expression */
    int thread_id;                  /* DAP threadId (0 = default 1) */
    int frame_id;                   /* stack frameId for scopes / evaluate */
    int variables_reference;        /* variablesReference for variables request */
    const char *expression;         /* watch expression for evaluate */
} df_dap_req_t;

typedef struct df_dap_report_s {
    int ok;
    int connected;
    int request_seq;
    double elapsed_ms;
    char command[64];
    char pipe_path[256];
    char error_message[256];
    char *response_json;            /* malloc'd JSON response payload; free via df_dap_report_free */
} df_dap_report_t;

int df_dap_request(const df_dap_req_t *req, df_dap_report_t *out_report, df_diag_list_t *diags);
void df_dap_report_free(df_dap_report_t *rep);

#ifdef __cplusplus
}
#endif

#endif /* DF_LIVELINK_H */
