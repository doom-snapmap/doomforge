/* sim_main.c -- Skeletal-coupled Embedded C Lua 5.4.9 Engine-Parity & 2-Peer Host/Client
 * Co-op Chaos Simulator entry point (df_sim_mod).
 */
#define WIN32_LEAN_AND_MEAN
#include "sim_internal.h"

#include <windows.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

typedef struct sim_script_list_s {
    char full[64][1200];
    char rel[64][260];
    int count;
} sim_script_list_t;

static void sm_collect_entry_scripts_dir(const char *mod_dir, const char *sub_rel, sim_script_list_t *list)
{
    char pattern[1200];
    snprintf(pattern, sizeof(pattern), "%s\\%s\\*.lua", mod_dir, sub_rel);
    for (char *p = pattern; *p; p++) if (*p == '/') *p = '\\';

    WIN32_FIND_DATAA fd;
    HANDLE h = FindFirstFileExA(pattern, FindExInfoBasic, &fd, FindExSearchNameMatch, NULL, 0);
    if (h == INVALID_HANDLE_VALUE) return;
    do {
        if (fd.dwFileAttributes & FILE_ATTRIBUTE_DIRECTORY) continue;
        if (list->count >= 64) break;
        int idx = list->count++;
        snprintf(list->rel[idx], sizeof(list->rel[idx]), "%s/%s", sub_rel, fd.cFileName);
        snprintf(list->full[idx], sizeof(list->full[idx]), "%s\\%s\\%s", mod_dir, sub_rel, fd.cFileName);
        for (char *p = list->full[idx]; *p; p++) if (*p == '/') *p = '\\';
    } while (FindNextFileA(h, &fd));
    FindClose(h);
}

static void sm_sync_snapshot(df_sim_peer_t *host, df_sim_peer_t *client)
{
    if (!host || !client) return;
    for (int i = 0; i < host->ent_count; i++) {
        const df_sim_entity_t *he = &host->ents[i];
        if (!he->serialized || he->sid < DF_SIM_SPAWNID_BASE) continue;
        df_sim_entity_t *ce = df_sim_peer_find_by_sid(client, he->sid);
        if (he->removed) {
            if (ce) { ce->removed = 1; ce->alive = 0; }
        } else {
            if (!ce) {
                ce = df_sim_peer_spawn_entity(client, he->def, he->cls, he->is_player,
                                              he->player_slot, 1, he->sid, he->pos);
            }
            if (ce) {
                ce->alive = he->alive;
                ce->hp = he->hp;
                ce->max_hp = he->max_hp;
                memcpy(ce->pos, he->pos, sizeof(ce->pos));
                strncpy_s(ce->skin, sizeof(ce->skin), he->skin, _TRUNCATE);
            }
        }
    }
}

int df_sim_mod(df_core_ctx_t *core, const char *mod_dir,
               const df_sim_opts_t *opts, df_sim_report_t *out_report,
               df_diag_list_t *diags)
{
    LARGE_INTEGER freq, t0, t1;
    QueryPerformanceFrequency(&freq);
    QueryPerformanceCounter(&t0);

    (void)core;
    if (out_report) memset(out_report, 0, sizeof(*out_report));

    int ticks = (opts && opts->ticks > 0) ? opts->ticks : 300;
    int coop_peers = (opts && opts->coop_peers >= 2) ? 2 : 1;
    int loss_pct = opts ? opts->packet_loss_pct : 0;
    int reorder_pct = opts ? opts->reorder_pct : 0;
    uint32_t seed = (opts && opts->seed) ? opts->seed : 0xDF2016u;

    if (!mod_dir || !mod_dir[0]) {
        df_diag_add(diags, 5, DF_SEV_ERROR, "L5_SIM_INVALID_DIR", "", 0, "Invalid mod directory passed to df_sim_mod.");
        return 0;
    }

    df_sim_rig_db_t *rigs = (df_sim_rig_db_t *)calloc(1, sizeof(df_sim_rig_db_t));
    sim_script_list_t *scripts = (sim_script_list_t *)calloc(1, sizeof(sim_script_list_t));
    df_sim_wire_ring_t *h2c_ring = (df_sim_wire_ring_t *)calloc(1, sizeof(df_sim_wire_ring_t));
    df_sim_wire_ring_t *c2h_ring = (df_sim_wire_ring_t *)calloc(1, sizeof(df_sim_wire_ring_t));
    df_sim_peer_t *host = (df_sim_peer_t *)calloc(1, sizeof(df_sim_peer_t));
    df_sim_peer_t *client = (coop_peers == 2) ? (df_sim_peer_t *)calloc(1, sizeof(df_sim_peer_t)) : NULL;

    if (!rigs || !scripts || !h2c_ring || !c2h_ring || !host || (coop_peers == 2 && !client)) {
        free(rigs); free(scripts); free(h2c_ring); free(c2h_ring); free(host); free(client);
        df_diag_add(diags, 5, DF_SEV_ERROR, "L5_LUA_ALLOC_FAILED", mod_dir, 0, "Out of memory initializing simulator.");
        return 0;
    }

    df_sim_rigs_scan(mod_dir, rigs);
    sm_collect_entry_scripts_dir(mod_dir, "scripts", scripts);
    sm_collect_entry_scripts_dir(mod_dir, "scripts/huds", scripts);
    sm_collect_entry_scripts_dir(mod_dir, "scripts/crosshairs", scripts);

    df_sim_shared_faults_t faults;
    memset(&faults, 0, sizeof(faults));
    faults.diags = diags;
    faults.mod_dir = mod_dir;

    /* Check static rig clip timelines for premature fire before equip/aim ready frame! */
    for (int i = 0; i < rigs->clip_count; i++) {
        const df_sim_clip_t *c = &rigs->clips[i];
        if (c->pull_trigger_frame >= 0) {
            if ((c->aim_ready_frame > 0 && c->pull_trigger_frame < c->aim_ready_frame) ||
                (c->has_muzzle_pitch && c->muzzle_pitch_at_fire_deg < -45.0f)) {
                faults.premature_fire_faults++;
                char msg[512];
                snprintf(msg, sizeof(msg),
                         "Clip '%s' fires trigger at frame %d before aim/FK pose frame %d (muzzle pitch %.1f deg).",
                         c->name, c->pull_trigger_frame, c->aim_ready_frame, c->muzzle_pitch_at_fire_deg);
                df_diag_add(diags, 5, DF_SEV_ERROR, "L5_PREMATURE_EQUIP_FIRE", mod_dir, 0, msg);
            }
        }
    }
    /* Check static weapon ammo decl cheat-guard parity! */
    for (int i = 0; i < rigs->weapon_count; i++) {
        if (!rigs->weapons[i].valid_ammo_matched) {
            faults.cheat_faults++;
            df_diag_add(diags, 6, DF_SEV_ERROR, "L6_CHEAT_AMMO_DECL_MISMATCH", mod_dir, 0,
                        "Weapon initialAmmoDecl is missing from validAmmoClips (trips host DoExecuteCheatReaction).");
        }
    }

    df_sim_wire_init(h2c_ring, seed ^ 0xA5A5A5A5u, loss_pct, reorder_pct);
    df_sim_wire_init(c2h_ring, seed ^ 0x5A5A5A5Au, loss_pct, reorder_pct);

    if (!df_sim_peer_init(host, 0, coop_peers == 2, mod_dir, rigs, h2c_ring, &faults) ||
        (client && !df_sim_peer_init(client, 1, 1, mod_dir, rigs, c2h_ring, &faults))) {
        df_sim_peer_free(host);
        df_sim_peer_free(client);
        free(rigs); free(scripts); free(h2c_ring); free(c2h_ring); free(host); free(client);
        df_diag_add(diags, 5, DF_SEV_ERROR, "L5_LUA_ALLOC_FAILED", mod_dir, 0, "Could not allocate Lua 5.4 VM.");
        return 0;
    }

    int scripts_loaded = 0;
    for (int i = 0; i < scripts->count; i++) {
        int ok_h = df_sim_peer_load_script(host, scripts->full[i], scripts->rel[i]);
        int ok_c = client ? df_sim_peer_load_script(client, scripts->full[i], scripts->rel[i]) : 1;
        if (ok_h && ok_c) scripts_loaded++;
    }

    const double dt = 1.0 / 60.0;
    if (scripts->count > 0) {
        /* 1. Map lifecycle + player spawn + cheatkeep peer-join release check */
        df_sim_peer_dispatch(host, "map_start", NULL, NULL, 0, 0, 0.0);
        df_sim_peer_dispatch(host, "modules_ready", NULL, NULL, 0, 0, 0.0);
        if (client) {
            df_sim_peer_dispatch(client, "map_start", NULL, NULL, 0, 0, 0.0);
            df_sim_peer_dispatch(client, "modules_ready", NULL, NULL, 0, 0, 0.0);
        }

        for (int s = 0; s < (coop_peers == 2 ? 2 : 1); s++) {
            int hp_id = host->player_ent_ids[s];
            df_sim_peer_dispatch(host, "player_spawn", NULL, NULL, hp_id, 0, 0.0);
            df_sim_peer_dispatch(host, "player_join", NULL, NULL, hp_id, 0, 0.0);
            if (client) {
                int cp_id = client->player_ent_ids[s];
                df_sim_peer_dispatch(client, "player_spawn", NULL, NULL, cp_id, 0, 0.0);
                df_sim_peer_dispatch(client, "player_join", NULL, NULL, cp_id, 0, 0.0);
            }
        }

        /* Exercise cheatkeep.h release on peer join & respawn frame restore on Host player 0. */
        df_sim_entity_t *hp0 = df_sim_peer_find_by_id(host, host->player_ent_ids[0]);
        if (hp0 && client) {
            sh_cheat_keep_release(&hp0->cheat_keep, hp0, hp0->spawn_count, &hp0->cheat_flags, &hp0->noclip_byte);
        }

        /* 2. Spawn up to 4 discovered AI actor defs to exercise spawn/think/combat/pain/death hooks */
        int max_actors = rigs->actor_count < 4 ? rigs->actor_count : 4;
        int spawned_ai[4] = {0};
        for (int a = 0; a < max_actors; a++) {
            float apos[3] = { 700.0f + (float)a * 120.0f, 100.0f, 0.0f };
            df_sim_entity_t *ai_ent = df_sim_peer_spawn_entity(host, rigs->actor_defs[a], "idAI2", 0, 0, 1, 0, apos);
            if (ai_ent) {
                ai_ent->enemy_id = host->player_ent_ids[0];
                spawned_ai[a] = ai_ent->id;
                df_sim_peer_dispatch(host, "spawn", ai_ent->def, NULL, ai_ent->id, 0, 0.0);
            }
        }

        /* 3. Exercise weapon deploy on local player if mod carries weapons */
        if (rigs->weapon_count > 0 && hp0) {
            strncpy_s(hp0->equipped_weapon, sizeof(hp0->equipped_weapon), rigs->weapons[0].name, _TRUNCATE);
            hp0->equip_start_t = host->now_s;
            hp0->equip_ready_t = host->now_s + (double)rigs->weapons[0].bringup_duration_s;
            hp0->aim_blend_complete = 0;
            df_sim_peer_dispatch(host, "weapon_deploy", rigs->weapons[0].name, NULL, hp0->id, 0, 0.0);
            if (client) {
                df_sim_entity_t *cp1 = df_sim_peer_find_by_id(client, client->player_ent_ids[1]);
                if (cp1) {
                    strncpy_s(cp1->equipped_weapon, sizeof(cp1->equipped_weapon), rigs->weapons[0].name, _TRUNCATE);
                    cp1->equip_start_t = client->now_s;
                    cp1->equip_ready_t = client->now_s + (double)rigs->weapons[0].bringup_duration_s;
                    cp1->aim_blend_complete = 0;
                    df_sim_peer_dispatch(client, "weapon_deploy", rigs->weapons[0].name, NULL, cp1->id, 0, 0.0);
                }
            }
        }

        if (client) {
            sm_sync_snapshot(host, client);
            df_sim_wire_flush(h2c_ring, client);
            df_sim_wire_flush(c2h_ring, host);
        }

        /* 4. Step simulation ticks */
        int fire_probe_tick = ticks / 2;
        for (int t = 0; t < ticks; t++) {
            df_sim_peer_dispatch(host, "pre_tick", NULL, NULL, 0, 0, dt);
            df_sim_peer_step_entities_and_timers(host, dt);
            df_sim_peer_dispatch(host, "tick", NULL, NULL, 0, 0, dt);

            if (client) {
                df_sim_peer_dispatch(client, "pre_tick", NULL, NULL, 0, 0, dt);
                df_sim_peer_step_entities_and_timers(client, dt);
                df_sim_peer_dispatch(client, "tick", NULL, NULL, 0, 0, dt);

                sm_sync_snapshot(host, client);
                df_sim_wire_flush(h2c_ring, client);
                df_sim_wire_flush(c2h_ring, host);
            }

            if (t == fire_probe_tick && rigs->weapon_count > 0 && hp0 && hp0->aim_blend_complete) {
                df_sim_peer_dispatch(host, "weapon_fire", rigs->weapons[0].name, NULL, hp0->id, 0, 0.0);
                df_sim_peer_dispatch(host, "weapon_reload", rigs->weapons[0].name, NULL, hp0->id, 0, 0.0);
            }
            if (t == ticks - 2 && max_actors > 0 && spawned_ai[0] > 0) {
                df_sim_entity_t *ai0 = df_sim_peer_find_by_id(host, spawned_ai[0]);
                if (ai0 && !ai0->removed) {
                    df_sim_peer_dispatch(host, "damage", ai0->def, NULL, ai0->id, host->player_ent_ids[0], 80.0);
                    df_sim_peer_dispatch(host, "pain", ai0->def, NULL, ai0->id, host->player_ent_ids[0], 80.0);
                    ai0->alive = 0;
                    ai0->hp = 0.0f;
                    df_sim_peer_dispatch(host, "death", ai0->def, NULL, ai0->id, 0, 0.0);
                }
            }
        }

        df_sim_peer_dispatch(host, "modules_end", NULL, NULL, 0, 0, 0.0);
        df_sim_peer_dispatch(host, "map_end", NULL, NULL, 0, 0, 0.0);
        if (client) {
            df_sim_peer_dispatch(client, "modules_end", NULL, NULL, 0, 0, 0.0);
            df_sim_peer_dispatch(client, "map_end", NULL, NULL, 0, 0, 0.0);
            df_sim_wire_flush(h2c_ring, client);
            df_sim_wire_flush(c2h_ring, host);
        }
    }

    int total_msgs = h2c_ring->total_sent + c2h_ring->total_sent;
    int passed = (faults.desync_faults == 0 &&
                  faults.cheat_faults == 0 &&
                  faults.premature_fire_faults == 0 &&
                  faults.runtime_errors == 0);

    df_sim_peer_free(host);
    df_sim_peer_free(client);
    free(rigs);
    free(scripts);
    free(h2c_ring);
    free(c2h_ring);
    free(host);
    free(client);

    QueryPerformanceCounter(&t1);
    if (out_report) {
        out_report->passed = passed;
        out_report->scripts_loaded = scripts_loaded;
        out_report->ticks_executed = ticks;
        out_report->coop_messages_sent = total_msgs;
        out_report->coop_desync_faults = faults.desync_faults;
        out_report->cheat_guard_faults = faults.cheat_faults;
        out_report->elapsed_ms = (double)(t1.QuadPart - t0.QuadPart) * 1000.0 / (double)freq.QuadPart;
    }
    return passed;
}
