/* df_sim.h -- Embedded C Lua 5.4.9 Engine-Parity & 2-Peer Co-op Chaos Simulator
 * coupled to skeletal .bmd6anim poses and frame events.
 */
#ifndef DF_SIM_H
#define DF_SIM_H

#include "../core/df_core.h"

#ifdef __cplusplus
extern "C" {
#endif

typedef struct df_sim_opts_s {
    int ticks;            /* default 300 (5.0s @ 60 Hz) */
    int coop_peers;       /* 1 = solo, 2 = Host + Client co-op parity */
    int packet_loss_pct;  /* simulated unreliable message drop percentage */
    int reorder_pct;      /* simulated out-of-order message percentage */
    uint32_t seed;        /* deterministic PRNG seed */
} df_sim_opts_t;

typedef struct df_sim_report_s {
    int passed;
    int scripts_loaded;
    int ticks_executed;
    int coop_messages_sent;
    int coop_desync_faults;
    int cheat_guard_faults;
    double elapsed_ms;
} df_sim_report_t;

int df_sim_mod(df_core_ctx_t *core, const char *mod_dir,
               const df_sim_opts_t *opts, df_sim_report_t *out_report,
               df_diag_list_t *diags);

#ifdef __cplusplus
}
#endif

#endif /* DF_SIM_H */
