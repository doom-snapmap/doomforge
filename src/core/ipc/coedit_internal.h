/* coedit_internal.h -- Private shared types and helpers for src/core/ipc/coedit_*.c. */
#ifndef DF_COEDIT_INTERNAL_H
#define DF_COEDIT_INTERNAL_H

#include "../core_internal.h"
#include "df_coedit_bus.h"

#define DF_COEDIT_PIPE_INSTANCES  4
#define DF_COEDIT_PIPE_BUF_BYTES  65536u
#define DF_COEDIT_EXPECT_RING_CAP 64
#define DF_COEDIT_EXT_DEDUP_CAP   32
#define DF_COEDIT_WATCH_BUF_DWORDS 16384

#define DF_STUDIO_REDO_FILE       ".studio\\local\\redo.journal"
#define DF_STUDIO_PROPOSALS_DIR   ".studio\\local\\proposals"
#define DF_COEDIT_TOMBSTONE_SHA   "__DELETED__"

/* -------------------------------------------------------------------------
 * Self-contained JSON DOM parser for IPC commands, journals, and proposals
 * ------------------------------------------------------------------------- */

typedef enum coedit_jtype_e {
    COEDIT_JNULL = 0,
    COEDIT_JBOOL,
    COEDIT_JNUM,
    COEDIT_JSTR,
    COEDIT_JARR,
    COEDIT_JOBJ
} coedit_jtype_t;

typedef struct coedit_jval_s coedit_jval_t;

typedef struct coedit_jkv_s {
    char *key;
    coedit_jval_t *val;
} coedit_jkv_t;

struct coedit_jval_s {
    coedit_jtype_t type;
    int bval;
    int is_int;
    int64_t ival;
    double nval;
    char *sval; /* string value for JSTR, or raw literal text for JNUM */
    coedit_jval_t **items;
    coedit_jkv_t *pairs;
    size_t count;
    size_t cap;
};

coedit_jval_t *coedit_json_parse(const char *src, size_t len);
void coedit_json_free(coedit_jval_t *v);
const coedit_jval_t *coedit_json_get(const coedit_jval_t *obj, const char *key);
const char *coedit_json_str(const coedit_jval_t *obj, const char *key, const char *def_val);
int64_t coedit_json_i64(const coedit_jval_t *obj, const char *key, int64_t def_val);
int coedit_json_bool(const coedit_jval_t *obj, const char *key, int def_val);

/* -------------------------------------------------------------------------
 * Shared time & Base64 helpers (coedit_bus.c)
 * ------------------------------------------------------------------------- */

uint64_t coedit_utc_ms(void);
uint64_t coedit_qpc_now(void);
uint64_t coedit_qpc_freq(void);

char *coedit_b64_encode(const unsigned char *data, size_t len);
int coedit_b64_decode(const char *b64, size_t b64_len,
                      unsigned char **out_bytes, size_t *out_len);

/* -------------------------------------------------------------------------
 * Pipe instance, ReadDirectoryChangesW watcher, and Bus instance structs
 * ------------------------------------------------------------------------- */

typedef enum coedit_pipe_state_e {
    COEDIT_PIPE_CLOSED = 0,
    COEDIT_PIPE_CONNECTING = 1,
    COEDIT_PIPE_READING = 2,
    COEDIT_PIPE_WRITING = 3
} coedit_pipe_state_t;

typedef struct coedit_pipe_slot_s {
    HANDLE hPipe;
    HANDLE hEvent;
    OVERLAPPED ov;
    coedit_pipe_state_t state;
    unsigned char rx_chunk[DF_COEDIT_PIPE_BUF_BYTES];
    df_strbuf_t rx_msg;
    char *tx_buf;
    size_t tx_len;
    size_t tx_sent;
} coedit_pipe_slot_t;

typedef struct coedit_expect_entry_s {
    int active;
    char rel_path[512];
    char expected_sha256[65];
    uint64_t expire_qpc;
} coedit_expect_entry_t;

typedef struct coedit_ext_dedup_s {
    int active;
    char rel_path[512];
    char last_sha256[65];
    uint64_t seen_qpc;
} coedit_ext_dedup_t;

typedef struct coedit_watcher_s {
    HANDLE hDir;
    HANDLE hEvent;
    OVERLAPPED ov;
    int armed;
    int active_buf;
    DWORD raw_buf[2][DF_COEDIT_WATCH_BUF_DWORDS];
} coedit_watcher_t;

typedef struct coedit_queued_ev_s {
    char *event_kind;
    char *rel_path;
    char *payload_json;
    struct coedit_queued_ev_s *next;
} coedit_queued_ev_t;

struct df_coedit_bus_s {
    char mod_dir[1024];
    char pipe_path[128];
    DWORD owner_tid;
    df_coedit_event_fn on_event;
    void *user_data;

    CRITICAL_SECTION lock;
    int lock_init;

    coedit_pipe_slot_t pipes[DF_COEDIT_PIPE_INSTANCES];
    coedit_watcher_t watcher;

    coedit_expect_entry_t expect_ring[DF_COEDIT_EXPECT_RING_CAP];
    size_t expect_cursor;

    coedit_ext_dedup_t ext_dedup[DF_COEDIT_EXT_DEDUP_CAP];
    size_t ext_dedup_cursor;

    coedit_queued_ev_t *ev_head;
    coedit_queued_ev_t *ev_tail;
};

/* Event dispatch & in-process same-thread notification helpers (coedit_bus.c) */
void coedit_bus_emit(df_coedit_bus_t *bus, const char *event_kind,
                     const char *rel_path, const char *payload_json);
void coedit_bus_enqueue_event(df_coedit_bus_t *bus, const char *event_kind,
                              const char *rel_path, const char *payload_json);
int coedit_bus_queue_if_same_thread(const char *mod_dir, const char *event_kind,
                                    const char *rel_path, const char *payload_json);
char *coedit_bus_handle_request(df_coedit_bus_t *bus, const char *req_json, size_t req_len);

/* Named-pipe pool lifecycle (coedit_pipe.c) */
int coedit_pipe_server_init(df_coedit_bus_t *bus, df_diag_list_t *diags);
int coedit_pipe_server_poll(df_coedit_bus_t *bus, int budget);
void coedit_pipe_server_shutdown(df_coedit_bus_t *bus);

/* Directory watcher & expected-SHA ring (coedit_watcher.c) */
int coedit_watcher_init(df_coedit_bus_t *bus, df_diag_list_t *diags);
int coedit_watcher_poll(df_coedit_bus_t *bus, int budget);
void coedit_watcher_shutdown(df_coedit_bus_t *bus);
int coedit_watcher_expect_sha(df_coedit_bus_t *bus, const char *rel_path,
                              const char *expected_sha256);

/* Internal proposal helper supporting direct server dispatch without self-RPC (coedit_proposals.c) */
int coedit_propose_change_ex(df_coedit_bus_t *server_bus, int notify_pipe,
                             const char *mod_dir, const char *rel_path,
                             const unsigned char *proposed_bytes, size_t proposed_len,
                             const char *author_agent, const char *rationale,
                             char *out_proposal_id, size_t id_cap, df_diag_list_t *diags);

#endif /* DF_COEDIT_INTERNAL_H */
