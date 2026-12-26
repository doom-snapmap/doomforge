/* df_coedit_bus.h -- Named-pipe Human + AI co-editing bus (\\.\pipe\doomforge-<hash16>),
 * ReadDirectoryChangesW expected-SHA self-write filter, Ctrl+Z/Ctrl+Y undo/redo,
 * and Split-Viewport Before/After AI Proposal Review staging.
 */
#ifndef DF_COEDIT_BUS_H
#define DF_COEDIT_BUS_H

#include "../df_core.h"

#ifdef __cplusplus
extern "C" {
#endif

typedef struct df_coedit_bus_s df_coedit_bus_t;

typedef void (*df_coedit_event_fn)(void *user_data, const char *event_kind,
                                   const char *rel_path, const char *payload_json);

/* Compute canonical named pipe path: \\.\pipe\doomforge-<16-hex-sha256-of-canonical-mod-dir> */
int df_coedit_pipe_name(const char *mod_dir, char *out_pipe_path, size_t cap);

/* Start/poll/stop the IDE co-editing named-pipe server + ReadDirectoryChangesW file watcher. */
df_coedit_bus_t *df_coedit_server_start(const char *mod_dir, df_coedit_event_fn on_event,
                                        void *user_data, df_diag_list_t *diags);
int df_coedit_server_poll(df_coedit_bus_t *bus, int max_messages);
void df_coedit_server_stop(df_coedit_bus_t *bus);

/* Suppress watcher self-echo when the IDE or bus itself writes expected SHA-256 bytes to rel_path. */
int df_coedit_expect_write(df_coedit_bus_t *bus, const char *rel_path,
                           const unsigned char *bytes, size_t len);
int df_coedit_write_transactional(df_coedit_bus_t *bus, const char *mod_dir,
                                  const char *rel_path, const unsigned char *bytes, size_t len,
                                  const char *actor_label, df_diag_list_t *diags);

/* Multi-level Ctrl+Z (undo) and Ctrl+Y (redo) backed by .studio/local/undo.journal + redo.journal. */
int df_coedit_undo(df_coedit_bus_t *bus, const char *mod_dir,
                   char *out_rel_path, size_t cap, df_diag_list_t *diags);
int df_coedit_redo(df_coedit_bus_t *bus, const char *mod_dir,
                   char *out_rel_path, size_t cap, df_diag_list_t *diags);

/* Client call from CLI / MCP to a running Doomforge IDE instance over \\.\pipe\doomforge-<hash16>.
 * Returns 1 if an active IDE session accepted and handled the JSON request, 0 if offline. */
int df_coedit_client_send(const char *mod_dir, const char *request_json,
                          char **out_response_json, uint32_t timeout_ms);

/* Split-Viewport Before/After AI Proposal staging (.studio/local/proposals/<id>.json). */
int df_coedit_propose_change(const char *mod_dir, const char *rel_path,
                             const unsigned char *proposed_bytes, size_t proposed_len,
                             const char *author_agent, const char *rationale,
                             char *out_proposal_id, size_t id_cap, df_diag_list_t *diags);
int df_coedit_list_proposals_json(const char *mod_dir, char **out_json, df_diag_list_t *diags);
int df_coedit_resolve_proposal(df_coedit_bus_t *bus, const char *mod_dir,
                               const char *proposal_id, int accept, df_diag_list_t *diags);

#ifdef __cplusplus
}
#endif

#endif /* DF_COEDIT_BUS_H */
