/* sim_internal.h -- Internal types for skeletal-coupled Lua 5.4.9 engine-parity
 * and 2-peer Host/Client co-op chaos simulator.
 */
#ifndef DF_SIM_INTERNAL_H
#define DF_SIM_INTERNAL_H

#include "df_sim.h"
#include "cheatkeep.h"
#include "lua.h"
#include "lauxlib.h"
#include "lualib.h"

#define DF_SIM_MAX_CLIPS        256
#define DF_SIM_MAX_CLIP_EVENTS   64
#define DF_SIM_MAX_TAGS         128
#define DF_SIM_MAX_ENTITIES     256
#define DF_SIM_MAX_HOOKS        512
#define DF_SIM_MAX_TIMERS       128
#define DF_SIM_MAX_CHANNELS      64
#define DF_SIM_MAX_VARS         128
#define DF_SIM_WIRE_RING_CAP    256
#define DF_SIM_WIRE_MAX_MSG    1100
#define DF_SIM_SPAWNID_BASE    0x01000000u
#define DF_SIM_SPAWNID_MASK    0x00ffffffu

typedef struct df_sim_frame_ev_s {
    int frame;
    char cmd[64];
    char arg[128];
} df_sim_frame_ev_t;

typedef struct df_sim_tag_s {
    char name[64];
    char parent_joint[64];
    float offset[3];
    float forward_pitch_deg;
} df_sim_tag_t;

typedef struct df_sim_clip_s {
    char name[128];          /* logical alias or clip stem */
    char anim_path[260];     /* relative .bmd6anim path */
    int num_frames;
    int fps;
    int num_anim_joints;
    float duration_s;
    int is_bringup;
    int is_fire;
    int aim_ready_frame;     /* ae_fKPoseFrame or equip ready frame */
    int pull_trigger_frame;  /* earliest pull_trigger / fire frame event, -1 if none */
    float muzzle_pitch_at_fire_deg; /* sampled FK pitch at pull_trigger_frame */
    int has_muzzle_pitch;
    df_sim_frame_ev_t events[DF_SIM_MAX_CLIP_EVENTS];
    int event_count;
} df_sim_clip_t;

typedef struct df_sim_weapon_spec_s {
    char name[128];
    char ammo_decl[128];
    int clip_size;
    int max_ammo;
    float bringup_duration_s;
    int valid_ammo_matched;
} df_sim_weapon_spec_t;

typedef struct df_sim_rig_db_s {
    char salt[32];
    df_sim_clip_t clips[DF_SIM_MAX_CLIPS];
    int clip_count;
    df_sim_tag_t tags[DF_SIM_MAX_TAGS];
    int tag_count;
    df_sim_weapon_spec_t weapons[32];
    int weapon_count;
    char actor_defs[64][128];
    int actor_count;
    char module_defs[32][128];
    int module_count;
    float default_equip_blend_s;
} df_sim_rig_db_t;

/* One packet in the simulated 0x32 wire ring buffer. */
typedef struct df_sim_wire_pkt_s {
    int occupied;
    int from_peer;            /* -1 = host, 0 = client */
    int reliable;             /* 1 = state var, 0 = channel message subject to chaos loss */
    uint8_t op;               /* 1 = msg, 2 = global var, 4 = entity var, 7 = multi-arg msg */
    uint32_t entity_sid;
    char channel[68];
    size_t byte_len;
    unsigned char payload[DF_SIM_WIRE_MAX_MSG];
} df_sim_wire_pkt_t;

typedef struct df_sim_wire_ring_s {
    df_sim_wire_pkt_t slots[DF_SIM_WIRE_RING_CAP];
    int count;
    uint32_t prng_state;
    int loss_pct;
    int reorder_pct;
    int total_sent;
    int total_dropped;
    int total_reordered;
    int overflow_faults;
    int bytes_in_window;
    int peak_window_bytes;
} df_sim_wire_ring_t;

typedef struct df_sim_kv_s {
    char key[68];
    int type; /* LUA_TNIL, LUA_TBOOLEAN, LUA_TNUMBER, LUA_TSTRING */
    int is_int;
    lua_Integer ival;
    lua_Number nval;
    char sval[256];
} df_sim_kv_t;

typedef struct df_sim_entity_s {
    int id;                   /* 1-based slot */
    uint32_t sid;             /* 24-bit networked spawnId | 0x01000000, or local-only < 0x01000000 */
    int serialized;           /* 1 = replicated over snapshots, 0 = local-only (FX / ESS_NEVER_SEND) */
    int alive;
    int removed;
    int is_player;
    int player_slot;          /* 0 = host player, 1 = client player */
    char def[128];
    char cls[64];
    char team[32];
    float pos[3];
    float vel[3];
    float yaw;
    float pitch;
    float hp;
    float max_hp;
    int enemy_id;
    int owner_id;
    char current_anim[128];
    double anim_start_t;
    int last_dispatched_frame;
    /* Weapon & equip-blend state */
    char equipped_weapon[128];
    double equip_start_t;
    double equip_ready_t;
    int aim_blend_complete;
    int clip_ammo;
    int reserve_ammo;
    int max_clip_cap;
    int max_reserve_cap;
    char skin[128];
    /* Physics / AI / weapon handle state */
    int solid;
    int move_type;
    float gravity;
    float mass;
    float friction;
    float bounce;
    float ang_vel[3];
    /* Kinematic AI pursuit & stagger state */
    float goal_pos[3];
    int has_goal;
    float move_speed;
    int staggered;
    float stagger_ratio;
    int reclaimed;
    int held;
    int trigger_pulled;
    int weapon_fire_mode;
    int weapon_mod;
    float weapon_charge;
    /* cheatkeep.h integration */
    sh_cheat_keep cheat_keep;
    int32_t spawn_count;
    uint8_t cheat_flags;
    uint8_t noclip_byte;
    /* Replicated per-entity net vars & arbitrary script fields */
    df_sim_kv_t net_vars[16];
    int net_var_count;
    df_sim_kv_t fields[16];
    int field_count;
    int lua_data_ref;
} df_sim_entity_t;

typedef struct df_sim_hook_s {
    int active;
    char hook[48];
    char key[128];
    char selector[64];
    int priority;
    int order;
    int fn_ref;
} df_sim_hook_t;

typedef struct df_sim_timer_s {
    int active;
    double fire_at;
    double interval;
    int fn_ref;
} df_sim_timer_t;

typedef struct df_sim_net_listener_s {
    int active;
    char channel[68];
    int fn_ref;
} df_sim_net_listener_t;

typedef struct df_sim_shared_faults_s {
    int desync_faults;
    int cheat_faults;
    int premature_fire_faults;
    int runtime_errors;
    df_diag_list_t *diags;
    const char *mod_dir;
} df_sim_shared_faults_t;

typedef struct df_sim_peer_s {
    lua_State *L;
    int is_client;            /* 0 = Host/Server VM, 1 = Client VM */
    int coop_mode;            /* 1 = 2-peer co-op active */
    int local_slot;           /* 0 on Host, 1 on Client */
    double now_s;
    double dt_s;
    int frame;
    uint32_t next_serial;
    char mod_dir[1024];
    char salt[32];
    const df_sim_rig_db_t *rigs;
    df_sim_wire_ring_t *tx_ring;
    df_sim_shared_faults_t *faults;

    df_sim_entity_t ents[DF_SIM_MAX_ENTITIES];
    int ent_count;
    int player_ent_ids[2];    /* 1-based entity IDs for player slot 0 and slot 1 */

    df_sim_hook_t hooks[DF_SIM_MAX_HOOKS];
    int hook_count;
    int next_hook_order;

    df_sim_timer_t timers[DF_SIM_MAX_TIMERS];
    int timer_count;

    df_sim_net_listener_t listeners[DF_SIM_MAX_CHANNELS];
    int listener_count;

    df_sim_kv_t shared_vars[DF_SIM_MAX_VARS];
    int shared_var_count;
    int var_watcher_refs[DF_SIM_MAX_VARS];
    char var_watcher_keys[DF_SIM_MAX_VARS][68];
    int var_watcher_count;
} df_sim_peer_t;

/* sim_rigs.c */
void df_sim_rigs_scan(const char *mod_dir, df_sim_rig_db_t *out_db);
const df_sim_clip_t *df_sim_rigs_find_clip(const df_sim_rig_db_t *db, const char *name);
const df_sim_weapon_spec_t *df_sim_rigs_find_weapon(const df_sim_rig_db_t *db, const char *name);

/* sim_wire.c */
void df_sim_wire_init(df_sim_wire_ring_t *ring, uint32_t seed, int loss_pct, int reorder_pct);
uint32_t df_sim_wire_rand(df_sim_wire_ring_t *ring);
int df_sim_wire_encode_lua_args(df_sim_peer_t *sender, lua_State *L, int first_arg, int num_args,
                                unsigned char *out_buf, size_t cap, size_t *out_len);
int df_sim_wire_decode_lua_args(df_sim_peer_t *receiver, lua_State *L,
                                const unsigned char *buf, size_t len, int *out_nargs);
int df_sim_wire_enqueue(df_sim_peer_t *sender, uint8_t op, const char *channel,
                        uint32_t entity_sid, int reliable,
                        const unsigned char *payload, size_t payload_len);
void df_sim_wire_flush(df_sim_wire_ring_t *ring, df_sim_peer_t *receiver);

/* sim_env.c */
int df_sim_peer_init(df_sim_peer_t *peer, int is_client, int coop_mode,
                     const char *mod_dir, const df_sim_rig_db_t *rigs,
                     df_sim_wire_ring_t *tx_ring, df_sim_shared_faults_t *faults);
void df_sim_peer_free(df_sim_peer_t *peer);
df_sim_entity_t *df_sim_peer_spawn_entity(df_sim_peer_t *peer, const char *def, const char *cls,
                                          int is_player, int player_slot, int serialized,
                                          uint32_t forced_sid, const float pos[3]);
df_sim_entity_t *df_sim_peer_find_by_id(df_sim_peer_t *peer, int id);
df_sim_entity_t *df_sim_peer_find_by_sid(df_sim_peer_t *peer, uint32_t sid);
void df_sim_push_entity(lua_State *L, df_sim_peer_t *peer, int ent_id);
int df_sim_peer_load_script(df_sim_peer_t *peer, const char *full_path, const char *rel_path);
void df_sim_peer_dispatch(df_sim_peer_t *peer, const char *hook_name, const char *key,
                          const char *selector, int subject_ent_id, int arg2_ent_id, double num_arg);
void df_sim_peer_step_entities_and_timers(df_sim_peer_t *peer, double dt);
void df_sim_peer_deliver_wire_packet(df_sim_peer_t *receiver, const df_sim_wire_pkt_t *pkt);
void df_sim_record_authority_fault(df_sim_peer_t *peer, const char *api_name, const char *detail);
void df_sim_record_cheat_fault(df_sim_peer_t *peer, const char *code, const char *detail);

#endif /* DF_SIM_INTERNAL_H */
