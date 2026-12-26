/* coedit_bus.c -- Phase 2 scaffold; owned by p2-coedit-bus. */
#include "df_coedit_bus.h"
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

int df_coedit_pipe_name(const char *mod_dir, char *out_pipe_path, size_t cap)
{
    if (!out_pipe_path || cap == 0 || !mod_dir) return 0;
    snprintf(out_pipe_path, cap, "\\\\.\\pipe\\doomforge-0000000000000000");
    return 1;
}

df_coedit_bus_t *df_coedit_server_start(const char *mod_dir, df_coedit_event_fn on_event,
                                        void *user_data, df_diag_list_t *diags)
{
    (void)mod_dir; (void)on_event; (void)user_data; (void)diags;
    return NULL;
}

int df_coedit_server_poll(df_coedit_bus_t *bus, int max_messages)
{
    (void)bus; (void)max_messages;
    return 0;
}

void df_coedit_server_stop(df_coedit_bus_t *bus)
{
    (void)bus;
}

int df_coedit_expect_write(df_coedit_bus_t *bus, const char *rel_path,
                           const unsigned char *bytes, size_t len)
{
    (void)bus; (void)rel_path; (void)bytes; (void)len;
    return 1;
}

int df_coedit_write_transactional(df_coedit_bus_t *bus, const char *mod_dir,
                                  const char *rel_path, const unsigned char *bytes, size_t len,
                                  const char *actor_label, df_diag_list_t *diags)
{
    (void)bus;
    return df_undo_record_write(mod_dir, rel_path, bytes, len, actor_label, diags);
}

int df_coedit_undo(df_coedit_bus_t *bus, const char *mod_dir,
                   char *out_rel_path, size_t cap, df_diag_list_t *diags)
{
    (void)bus;
    return df_undo_revert_last(mod_dir, out_rel_path, cap, diags);
}

int df_coedit_redo(df_coedit_bus_t *bus, const char *mod_dir,
                   char *out_rel_path, size_t cap, df_diag_list_t *diags)
{
    (void)bus; (void)mod_dir;
    if (out_rel_path && cap) out_rel_path[0] = '\0';
    df_diag_add(diags, 0, DF_SEV_INFO, "DF_REDO_EMPTY", "", 0, "Redo stack empty.");
    return 0;
}

int df_coedit_client_send(const char *mod_dir, const char *request_json,
                          char **out_response_json, uint32_t timeout_ms)
{
    (void)mod_dir; (void)request_json; (void)timeout_ms;
    if (out_response_json) *out_response_json = NULL;
    return 0;
}

int df_coedit_propose_change(const char *mod_dir, const char *rel_path,
                             const unsigned char *proposed_bytes, size_t proposed_len,
                             const char *author_agent, const char *rationale,
                             char *out_proposal_id, size_t id_cap, df_diag_list_t *diags)
{
    (void)mod_dir; (void)rel_path; (void)proposed_bytes; (void)proposed_len;
    (void)author_agent; (void)rationale;
    if (out_proposal_id && id_cap) out_proposal_id[0] = '\0';
    df_diag_add(diags, 0, DF_SEV_ERROR, "DF_COEDIT_STUB", "", 0, "Proposal queue pending p2-coedit-bus.");
    return 0;
}

int df_coedit_list_proposals_json(const char *mod_dir, char **out_json, df_diag_list_t *diags)
{
    (void)mod_dir; (void)diags;
    if (!out_json) return 0;
    *out_json = (char *)malloc(3);
    if (*out_json) memcpy(*out_json, "[]", 3);
    return *out_json != NULL;
}

int df_coedit_resolve_proposal(df_coedit_bus_t *bus, const char *mod_dir,
                               const char *proposal_id, int accept, df_diag_list_t *diags)
{
    (void)bus; (void)mod_dir; (void)proposal_id; (void)accept;
    df_diag_add(diags, 0, DF_SEV_ERROR, "DF_COEDIT_STUB", "", 0, "Proposal resolver pending p2-coedit-bus.");
    return 0;
}
