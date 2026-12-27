/* sim_env.c -- Embedded C Lua 5.4.9 Snapmap+ api=1 host environment, skeletal clip
 * timeline & premature-fire oracle, Client realm authority traps, and cheatkeep.h guard.
 */
#define WIN32_LEAN_AND_MEAN
#include "sim_internal.h"

#include <windows.h>
#include <math.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#include "script/script_sdk.h"
#include "sim_api_tables.h"

#define SIM_PEER_REG_KEY "df_sim_peer_ptr"

static df_sim_peer_t *se_peer(lua_State *L)
{
    lua_getfield(L, LUA_REGISTRYINDEX, SIM_PEER_REG_KEY);
    df_sim_peer_t *p = (df_sim_peer_t *)lua_touserdata(L, -1);
    lua_pop(L, 1);
    return p;
}

static void se_watchdog_hook(lua_State *L, lua_Debug *ar)
{
    (void)ar;
    luaL_error(L, "script exceeded per-step instruction budget (infinite loop guard)");
}

void df_sim_record_authority_fault(df_sim_peer_t *peer, const char *api_name, const char *detail)
{
    if (!peer || !peer->faults) return;
    peer->faults->desync_faults++;
    char msg[512];
    snprintf(msg, sizeof(msg), "Co-op authority fault in %s (%s VM): %s",
             api_name ? api_name : "script",
             peer->is_client ? "Client" : "Host",
             detail ? detail : "forbidden authoritative mutation on client");
    df_diag_add(peer->faults->diags, 6, DF_SEV_ERROR, "L6_CLIENT_AUTHORITY_FAULT",
                peer->faults->mod_dir, 0, msg);
}

void df_sim_record_cheat_fault(df_sim_peer_t *peer, const char *code, const char *detail)
{
    if (!peer || !peer->faults) return;
    peer->faults->cheat_faults++;
    df_diag_add(peer->faults->diags, 6, DF_SEV_ERROR,
                (code && code[0]) ? code : "L6_CHEAT_GUARD_FAULT",
                peer->faults->mod_dir, 0,
                detail ? detail : "Weapon/ammo/loadout mutation violated cheatkeep guard.");
}

static void se_record_premature_fire(df_sim_peer_t *peer, const df_sim_entity_t *ent, const char *how)
{
    if (!peer || !peer->faults) return;
    peer->faults->premature_fire_faults++;
    char msg[512];
    snprintf(msg, sizeof(msg),
             "Premature fire via %s on '%s' at t=%.3fs before equip/aim blend completed (ready at t=%.3fs).",
             how ? how : "fire",
             ent ? ent->def : "entity",
             peer->now_s,
             ent ? ent->equip_ready_t : 0.0);
    df_diag_add(peer->faults->diags, 5, DF_SEV_ERROR, "L5_PREMATURE_EQUIP_FIRE",
                peer->faults->mod_dir, 0, msg);
}

df_sim_entity_t *df_sim_peer_find_by_id(df_sim_peer_t *peer, int id)
{
    if (!peer || id < 1 || id > peer->ent_count) return NULL;
    return &peer->ents[id - 1];
}

df_sim_entity_t *df_sim_peer_find_by_sid(df_sim_peer_t *peer, uint32_t sid)
{
    if (!peer || !sid) return NULL;
    for (int i = 0; i < peer->ent_count; i++) {
        if (!peer->ents[i].removed && peer->ents[i].sid == sid) return &peer->ents[i];
    }
    return NULL;
}

static df_sim_entity_t *se_check_ent(lua_State *L, df_sim_peer_t *peer, int idx)
{
    if (!lua_istable(L, idx)) return NULL;
    int abs_idx = lua_absindex(L, idx);
    lua_pushliteral(L, "_ent_id");
    lua_rawget(L, abs_idx);
    int id = lua_isinteger(L, -1) ? (int)lua_tointeger(L, -1) : 0;
    lua_pop(L, 1);
    return df_sim_peer_find_by_id(peer, id);
}

static void se_read_vec3(lua_State *L, int idx, float out[3])
{
    out[0] = out[1] = out[2] = 0.0f;
    if (lua_istable(L, idx)) {
        lua_getfield(L, idx, "x");
        if (lua_isnumber(L, -1)) out[0] = (float)lua_tonumber(L, -1);
        else { lua_pop(L, 1); lua_rawgeti(L, idx, 1); if (lua_isnumber(L, -1)) out[0] = (float)lua_tonumber(L, -1); }
        lua_pop(L, 1);

        lua_getfield(L, idx, "y");
        if (lua_isnumber(L, -1)) out[1] = (float)lua_tonumber(L, -1);
        else { lua_pop(L, 1); lua_rawgeti(L, idx, 2); if (lua_isnumber(L, -1)) out[1] = (float)lua_tonumber(L, -1); }
        lua_pop(L, 1);

        lua_getfield(L, idx, "z");
        if (lua_isnumber(L, -1)) out[2] = (float)lua_tonumber(L, -1);
        else { lua_pop(L, 1); lua_rawgeti(L, idx, 3); if (lua_isnumber(L, -1)) out[2] = (float)lua_tonumber(L, -1); }
        lua_pop(L, 1);
    } else if (lua_isnumber(L, idx)) {
        out[0] = (float)lua_tonumber(L, idx);
        if (lua_isnumber(L, idx + 1)) out[1] = (float)lua_tonumber(L, idx + 1);
        if (lua_isnumber(L, idx + 2)) out[2] = (float)lua_tonumber(L, idx + 2);
    }
}

static void se_push_vec3(lua_State *L, const float v[3])
{
    lua_getglobal(L, "Vec3");
    if (lua_isfunction(L, -1)) {
        lua_pushnumber(L, v[0]);
        lua_pushnumber(L, v[1]);
        lua_pushnumber(L, v[2]);
        lua_call(L, 3, 1);
    } else {
        lua_pop(L, 1);
        lua_newtable(L);
        lua_pushnumber(L, v[0]); lua_setfield(L, -2, "x");
        lua_pushnumber(L, v[1]); lua_setfield(L, -2, "y");
        lua_pushnumber(L, v[2]); lua_setfield(L, -2, "z");
    }
}

df_sim_entity_t *df_sim_peer_spawn_entity(df_sim_peer_t *peer, const char *def, const char *cls,
                                          int is_player, int player_slot, int serialized,
                                          uint32_t forced_sid, const float pos[3])
{
    if (!peer || peer->ent_count >= DF_SIM_MAX_ENTITIES) return NULL;
    df_sim_entity_t *e = &peer->ents[peer->ent_count];
    memset(e, 0, sizeof(*e));
    e->id = ++peer->ent_count;
    if (forced_sid) {
        df_sim_entity_t *clash = df_sim_peer_find_by_sid(peer, forced_sid);
        if (clash && !clash->removed && strcmp(clash->cls, cls ? cls : "idEntity") != 0) {
            df_sim_record_authority_fault(peer, "SPAWNID_CONFLICT", "Forced 24-bit spawnId collided with live entity.");
        }
        e->sid = forced_sid;
    } else {
        uint32_t low = peer->next_serial++ & DF_SIM_SPAWNID_MASK;
        if (low == 0x00fffffeu) low = peer->next_serial++ & DF_SIM_SPAWNID_MASK;
        e->sid = serialized ? (DF_SIM_SPAWNID_BASE | low) : low;
    }
    e->serialized = serialized;
    e->alive = 1;
    e->removed = 0;
    e->is_player = is_player;
    e->player_slot = player_slot;
    strncpy_s(e->def, sizeof(e->def), (def && def[0]) ? def : "entity/mock", _TRUNCATE);
    strncpy_s(e->cls, sizeof(e->cls), (cls && cls[0]) ? cls : "idEntity", _TRUNCATE);
    strncpy_s(e->team, sizeof(e->team), is_player ? "TEAM_ONE" : "TEAM_TWO", _TRUNCATE);
    strncpy_s(e->current_anim, sizeof(e->current_anim), "idle", _TRUNCATE);
    strncpy_s(e->skin, sizeof(e->skin), "default", _TRUNCATE);
    if (pos) { e->pos[0] = pos[0]; e->pos[1] = pos[1]; e->pos[2] = pos[2]; }
    e->hp = is_player ? 100.0f : 1000.0f;
    e->max_hp = e->hp;
    e->last_dispatched_frame = -1;
    e->aim_blend_complete = 1;
    e->clip_ammo = 12;
    e->reserve_ammo = 60;
    e->max_clip_cap = 30;
    e->max_reserve_cap = 300;
    e->solid = 1;
    e->gravity = 1.0f;
    e->mass = 1.0f;
    e->friction = 0.5f;
    e->bounce = 0.0f;
    e->spawn_count = 1;
    sh_cheat_keep_end(&e->cheat_keep);
    e->lua_data_ref = LUA_NOREF;
    return e;
}

static void se_check_fire_readiness(df_sim_peer_t *peer, df_sim_entity_t *ent, const char *how)
{
    if (!peer || !ent) return;
    if (!ent->aim_blend_complete && peer->now_s + 1e-6 < ent->equip_ready_t) {
        se_record_premature_fire(peer, ent, how);
        return;
    }
    if (peer->rigs && ent->current_anim[0]) {
        const df_sim_clip_t *clip = df_sim_rigs_find_clip(peer->rigs, ent->current_anim);
        if (clip) {
            int cur_frame = (int)((peer->now_s - ent->anim_start_t) * (double)(clip->fps > 0 ? clip->fps : 30));
            if (clip->is_bringup && cur_frame < clip->num_frames - 1) {
                se_record_premature_fire(peer, ent, how);
                return;
            }
            if (clip->aim_ready_frame > 0 && cur_frame < clip->aim_ready_frame) {
                se_record_premature_fire(peer, ent, how);
                return;
            }
            if (clip->has_muzzle_pitch && clip->muzzle_pitch_at_fire_deg < -45.0f && cur_frame <= clip->aim_ready_frame) {
                se_record_premature_fire(peer, ent, how);
                return;
            }
        }
    }
}

/* ---- Entity methods ---- */

static int l_ent_position(lua_State *L)
{
    df_sim_peer_t *peer = se_peer(L);
    df_sim_entity_t *e = se_check_ent(L, peer, 1);
    float p[3] = {0, 0, 0};
    if (e) { p[0] = e->pos[0]; p[1] = e->pos[1]; p[2] = e->pos[2]; }
    se_push_vec3(L, p);
    return 1;
}

static int l_ent_eye_position(lua_State *L)
{
    df_sim_peer_t *peer = se_peer(L);
    df_sim_entity_t *e = se_check_ent(L, peer, 1);
    float p[3] = {0, 0, 56.0f};
    if (e) { p[0] = e->pos[0]; p[1] = e->pos[1]; p[2] = e->pos[2] + 56.0f; }
    se_push_vec3(L, p);
    return 1;
}

static int l_ent_is_solid(lua_State *L)
{
    df_sim_peer_t *peer = se_peer(L);
    df_sim_entity_t *e = se_check_ent(L, peer, 1);
    lua_pushboolean(L, e ? (e->solid != 0) : 0);
    return 1;
}

static int l_ent_set_solid(lua_State *L)
{
    df_sim_peer_t *peer = se_peer(L);
    if (peer->is_client) {
        df_sim_record_authority_fault(peer, "entity:set_solid", "Client mutated entity solid state.");
        return luaL_error(L, "realm_refuse_client: set_solid");
    }
    df_sim_entity_t *e = se_check_ent(L, peer, 1);
    int on = lua_isnoneornil(L, 2) ? 1 : lua_toboolean(L, 2);
    if (e) e->solid = on ? 1 : 0;
    lua_pushboolean(L, 1);
    return 1;
}

static int l_ent_reclaim(lua_State *L)
{
    df_sim_peer_t *peer = se_peer(L);
    if (peer->is_client) {
        df_sim_record_authority_fault(peer, "ai:reclaim", "Client called server-only ai:reclaim.");
        return luaL_error(L, "realm_refuse_client: reclaim");
    }
    df_sim_entity_t *e = se_check_ent(L, peer, 1);
    if (e) e->reclaimed = 1;
    lua_pushboolean(L, 1);
    return 1;
}

static int l_ent_hold(lua_State *L)
{
    df_sim_peer_t *peer = se_peer(L);
    df_sim_entity_t *e = se_check_ent(L, peer, 1);
    if (e) e->held = 1;
    lua_pushboolean(L, 1);
    return 1;
}

static int l_ent_held(lua_State *L)
{
    df_sim_peer_t *peer = se_peer(L);
    df_sim_entity_t *e = se_check_ent(L, peer, 1);
    lua_pushboolean(L, e && e->held);
    return 1;
}

static int l_ent_release(lua_State *L)
{
    df_sim_peer_t *peer = se_peer(L);
    df_sim_entity_t *e = se_check_ent(L, peer, 1);
    if (e) e->held = 0;
    lua_pushboolean(L, 1);
    return 1;
}

static int l_ent_pull_trigger(lua_State *L)
{
    df_sim_peer_t *peer = se_peer(L);
    df_sim_entity_t *e = se_check_ent(L, peer, 1);
    if (e) e->trigger_pulled = 1;
    lua_pushboolean(L, 1);
    return 1;
}

static int l_ent_release_trigger(lua_State *L)
{
    df_sim_peer_t *peer = se_peer(L);
    df_sim_entity_t *e = se_check_ent(L, peer, 1);
    if (e) e->trigger_pulled = 0;
    lua_pushboolean(L, 1);
    return 1;
}

static int l_ent_trigger_pulled(lua_State *L)
{
    df_sim_peer_t *peer = se_peer(L);
    df_sim_entity_t *e = se_check_ent(L, peer, 1);
    lua_pushboolean(L, e && e->trigger_pulled);
    return 1;
}

static int l_ent_velocity_get(lua_State *L)
{
    df_sim_peer_t *peer = se_peer(L);
    df_sim_entity_t *e = se_check_ent(L, peer, 1);
    float v[3] = {0, 0, 0};
    if (e) { v[0] = e->vel[0]; v[1] = e->vel[1]; v[2] = e->vel[2]; }
    se_push_vec3(L, v);
    return 1;
}

static int l_ent_velocity_set(lua_State *L)
{
    df_sim_peer_t *peer = se_peer(L);
    if (peer->is_client) {
        df_sim_record_authority_fault(peer, "entity:set_velocity", "Client mutated entity velocity.");
        return luaL_error(L, "realm_refuse_client: set_velocity");
    }
    df_sim_entity_t *e = se_check_ent(L, peer, 1);
    if (e) se_read_vec3(L, 2, e->vel);
    lua_pushboolean(L, 1);
    return 1;
}

static int l_ent_ang_vel_get(lua_State *L)
{
    df_sim_peer_t *peer = se_peer(L);
    df_sim_entity_t *e = se_check_ent(L, peer, 1);
    float v[3] = {0, 0, 0};
    if (e) { v[0] = e->ang_vel[0]; v[1] = e->ang_vel[1]; v[2] = e->ang_vel[2]; }
    se_push_vec3(L, v);
    return 1;
}

static int l_ent_ang_vel_set(lua_State *L)
{
    df_sim_peer_t *peer = se_peer(L);
    df_sim_entity_t *e = se_check_ent(L, peer, 1);
    if (e) se_read_vec3(L, 2, e->ang_vel);
    lua_pushboolean(L, 1);
    return 1;
}

static int l_ent_mass_get(lua_State *L)
{
    df_sim_peer_t *peer = se_peer(L);
    df_sim_entity_t *e = se_check_ent(L, peer, 1);
    lua_pushnumber(L, e ? e->mass : 1.0);
    return 1;
}

static int l_ent_mass_set(lua_State *L)
{
    df_sim_peer_t *peer = se_peer(L);
    df_sim_entity_t *e = se_check_ent(L, peer, 1);
    if (e) e->mass = (float)luaL_optnumber(L, 2, 1.0);
    lua_pushboolean(L, 1);
    return 1;
}

static int l_ent_friction_get(lua_State *L)
{
    df_sim_peer_t *peer = se_peer(L);
    df_sim_entity_t *e = se_check_ent(L, peer, 1);
    lua_pushnumber(L, e ? e->friction : 0.5);
    return 1;
}

static int l_ent_friction_set(lua_State *L)
{
    df_sim_peer_t *peer = se_peer(L);
    df_sim_entity_t *e = se_check_ent(L, peer, 1);
    if (e) e->friction = (float)luaL_optnumber(L, 2, 0.5);
    lua_pushboolean(L, 1);
    return 1;
}

static int l_ent_bounce_get(lua_State *L)
{
    df_sim_peer_t *peer = se_peer(L);
    df_sim_entity_t *e = se_check_ent(L, peer, 1);
    lua_pushnumber(L, e ? e->bounce : 0.0);
    return 1;
}

static int l_ent_bounce_set(lua_State *L)
{
    df_sim_peer_t *peer = se_peer(L);
    df_sim_entity_t *e = se_check_ent(L, peer, 1);
    if (e) e->bounce = (float)luaL_optnumber(L, 2, 0.0);
    lua_pushboolean(L, 1);
    return 1;
}

static int l_ent_yaw_get(lua_State *L)
{
    df_sim_peer_t *peer = se_peer(L);
    df_sim_entity_t *e = se_check_ent(L, peer, 1);
    lua_pushnumber(L, e ? e->yaw : 0.0);
    return 1;
}

static int l_ent_yaw_set(lua_State *L)
{
    df_sim_peer_t *peer = se_peer(L);
    df_sim_entity_t *e = se_check_ent(L, peer, 1);
    if (e) e->yaw = (float)luaL_optnumber(L, 2, 0.0);
    lua_pushboolean(L, 1);
    return 1;
}

static int l_ent_team_get(lua_State *L)
{
    df_sim_peer_t *peer = se_peer(L);
    df_sim_entity_t *e = se_check_ent(L, peer, 1);
    lua_pushstring(L, e ? e->team : "TEAM_NONE");
    return 1;
}

static int l_ent_team_set(lua_State *L)
{
    df_sim_peer_t *peer = se_peer(L);
    df_sim_entity_t *e = se_check_ent(L, peer, 1);
    const char *t = luaL_optstring(L, 2, "TEAM_NONE");
    if (e) strncpy_s(e->team, sizeof(e->team), t, _TRUNCATE);
    lua_pushboolean(L, 1);
    return 1;
}

static int l_ent_gravity_get(lua_State *L)
{
    df_sim_peer_t *peer = se_peer(L);
    df_sim_entity_t *e = se_check_ent(L, peer, 1);
    lua_pushnumber(L, e ? e->gravity : 1.0);
    return 1;
}

static int l_ent_gravity_set(lua_State *L)
{
    df_sim_peer_t *peer = se_peer(L);
    df_sim_entity_t *e = se_check_ent(L, peer, 1);
    if (e) e->gravity = (float)luaL_optnumber(L, 2, 1.0);
    lua_pushboolean(L, 1);
    return 1;
}

static int l_ent_move_type_get(lua_State *L)
{
    df_sim_peer_t *peer = se_peer(L);
    df_sim_entity_t *e = se_check_ent(L, peer, 1);
    lua_pushinteger(L, e ? e->move_type : 0);
    return 1;
}

static int l_ent_move_type_set(lua_State *L)
{
    df_sim_peer_t *peer = se_peer(L);
    df_sim_entity_t *e = se_check_ent(L, peer, 1);
    if (e) e->move_type = (int)luaL_optinteger(L, 2, 0);
    lua_pushboolean(L, 1);
    return 1;
}

static int l_ent_set_angles(lua_State *L)
{
    df_sim_peer_t *peer = se_peer(L);
    df_sim_entity_t *e = se_check_ent(L, peer, 1);
    if (e && lua_istable(L, 2)) {
        lua_getfield(L, 2, "pitch");
        if (lua_isnumber(L, -1)) e->pitch = (float)lua_tonumber(L, -1);
        lua_pop(L, 1);
        lua_getfield(L, 2, "yaw");
        if (lua_isnumber(L, -1)) e->yaw = (float)lua_tonumber(L, -1);
        lua_pop(L, 1);
    }
    lua_pushboolean(L, 1);
    return 1;
}

static int l_ent_health_fraction(lua_State *L)
{
    df_sim_peer_t *peer = se_peer(L);
    df_sim_entity_t *e = se_check_ent(L, peer, 1);
    if (!e || e->max_hp <= 0.0f) { lua_pushnumber(L, 0.0); return 1; }
    lua_pushnumber(L, (double)(e->hp / e->max_hp));
    return 1;
}

static int l_ent_is_on_ground(lua_State *L)
{
    df_sim_peer_t *peer = se_peer(L);
    df_sim_entity_t *e = se_check_ent(L, peer, 1);
    lua_pushboolean(L, e && e->pos[2] <= 1.0f);
    return 1;
}

static int l_ent_is_projectile(lua_State *L)
{
    df_sim_peer_t *peer = se_peer(L);
    df_sim_entity_t *e = se_check_ent(L, peer, 1);
    lua_pushboolean(L, e && strcmp(e->cls, "idProjectile") == 0);
    return 1;
}

static int l_ent_body_count(lua_State *L)
{
    df_sim_peer_t *peer = se_peer(L);
    df_sim_entity_t *e = se_check_ent(L, peer, 1);
    lua_pushinteger(L, e ? 1 : 0);
    return 1;
}

static int l_ent_push_typed_handle(lua_State *L, int ent_id, int kind, int sub_idx)
{
    lua_newtable(L);
    lua_pushinteger(L, ent_id);
    lua_setfield(L, -2, "_ent_id");
    lua_pushinteger(L, kind);
    lua_setfield(L, -2, "_handle_kind");
    if (sub_idx >= 0) {
        lua_pushinteger(L, sub_idx);
        lua_setfield(L, -2, "_body_idx");
    }
    luaL_getmetatable(L, "df_sim_entity_mt");
    lua_setmetatable(L, -2);
    return 1;
}

static int l_ent_physics_body(lua_State *L)
{
    df_sim_peer_t *peer = se_peer(L);
    df_sim_entity_t *e = se_check_ent(L, peer, 1);
    if (!e || e->removed) { lua_pushnil(L); return 1; }
    int idx = (int)luaL_optinteger(L, 2, 0);
    if (idx < 0) { lua_pushnil(L); return 1; }
    return l_ent_push_typed_handle(L, e->id, DF_SIM_KIND_PHYSICS_BODY, idx);
}

static int l_ent_weapon_handle(lua_State *L)
{
    df_sim_peer_t *peer = se_peer(L);
    df_sim_entity_t *e = se_check_ent(L, peer, 1);
    if (!e || e->removed) { lua_pushnil(L); return 1; }
    return l_ent_push_typed_handle(L, e->id, DF_SIM_KIND_WEAPON, -1);
}

static int l_ent_hud_element_handle(lua_State *L)
{
    df_sim_peer_t *peer = se_peer(L);
    df_sim_entity_t *e = se_check_ent(L, peer, 1);
    if (!e || e->removed) { lua_pushnil(L); return 1; }
    return l_ent_push_typed_handle(L, e->id, DF_SIM_KIND_HUD_ELEMENT, -1);
}

static int l_body_index(lua_State *L)
{
    int idx = 0;
    if (lua_istable(L, 1)) {
        lua_pushliteral(L, "_body_idx");
        lua_rawget(L, 1);
        if (lua_isinteger(L, -1)) idx = (int)lua_tointeger(L, -1);
        lua_pop(L, 1);
    }
    lua_pushinteger(L, idx);
    return 1;
}

static int l_body_name(lua_State *L)
{
    lua_pushstring(L, "body_0");
    return 1;
}

static int l_handle_owner(lua_State *L)
{
    df_sim_peer_t *peer = se_peer(L);
    df_sim_entity_t *e = se_check_ent(L, peer, 1);
    if (!e || e->removed) { lua_pushnil(L); return 1; }
    df_sim_push_entity(L, peer, e->id);
    return 1;
}

static int l_wpn_fire_mode_get(lua_State *L)
{
    df_sim_peer_t *peer = se_peer(L);
    df_sim_entity_t *e = se_check_ent(L, peer, 1);
    lua_pushinteger(L, e ? e->weapon_fire_mode : 0);
    return 1;
}

static int l_wpn_fire_mode_set(lua_State *L)
{
    df_sim_peer_t *peer = se_peer(L);
    df_sim_entity_t *e = se_check_ent(L, peer, 1);
    if (e) e->weapon_fire_mode = (int)luaL_optinteger(L, 2, 0);
    lua_pushboolean(L, 1);
    return 1;
}

static int l_wpn_mod_get(lua_State *L)
{
    df_sim_peer_t *peer = se_peer(L);
    df_sim_entity_t *e = se_check_ent(L, peer, 1);
    lua_pushinteger(L, e ? e->weapon_mod : 0);
    return 1;
}

static int l_wpn_mod_set(lua_State *L)
{
    df_sim_peer_t *peer = se_peer(L);
    df_sim_entity_t *e = se_check_ent(L, peer, 1);
    if (e) e->weapon_mod = (int)luaL_optinteger(L, 2, 0);
    lua_pushboolean(L, 1);
    return 1;
}

static int l_wpn_charge_get(lua_State *L)
{
    df_sim_peer_t *peer = se_peer(L);
    df_sim_entity_t *e = se_check_ent(L, peer, 1);
    lua_pushnumber(L, e ? e->weapon_charge : 0.0);
    return 1;
}

static int l_wpn_charge_set(lua_State *L)
{
    df_sim_peer_t *peer = se_peer(L);
    df_sim_entity_t *e = se_check_ent(L, peer, 1);
    if (e) e->weapon_charge = (float)luaL_optnumber(L, 2, 0.0);
    lua_pushboolean(L, 1);
    return 1;
}

static int l_wpn_discharge(lua_State *L)
{
    df_sim_peer_t *peer = se_peer(L);
    df_sim_entity_t *e = se_check_ent(L, peer, 1);
    if (e) e->weapon_charge = 0.0f;
    lua_pushboolean(L, 1);
    return 1;
}

static int l_wpn_can_fire(lua_State *L)
{
    df_sim_peer_t *peer = se_peer(L);
    df_sim_entity_t *e = se_check_ent(L, peer, 1);
    lua_pushboolean(L, e && e->alive && e->aim_blend_complete && e->clip_ammo > 0);
    return 1;
}

static int l_ent_set_position(lua_State *L)
{
    df_sim_peer_t *peer = se_peer(L);
    if (peer->is_client) {
        df_sim_record_authority_fault(peer, "entity:set_position", "Client mutated authoritative entity position.");
        return luaL_error(L, "realm_refuse_client: set_position");
    }
    df_sim_entity_t *e = se_check_ent(L, peer, 1);
    if (e) se_read_vec3(L, 2, e->pos);
    lua_pushboolean(L, 1);
    return 1;
}

static int l_ent_health(lua_State *L)
{
    df_sim_peer_t *peer = se_peer(L);
    df_sim_entity_t *e = se_check_ent(L, peer, 1);
    lua_pushnumber(L, e ? e->hp : 0.0);
    return 1;
}

static int l_ent_max_health(lua_State *L)
{
    df_sim_peer_t *peer = se_peer(L);
    df_sim_entity_t *e = se_check_ent(L, peer, 1);
    lua_pushnumber(L, e ? e->max_hp : 100.0);
    return 1;
}

static int l_ent_set_health(lua_State *L)
{
    df_sim_peer_t *peer = se_peer(L);
    if (peer->is_client) {
        df_sim_record_authority_fault(peer, "entity:set_health", "Client mutated authoritative health.");
        return luaL_error(L, "realm_refuse_client: set_health");
    }
    df_sim_entity_t *e = se_check_ent(L, peer, 1);
    if (e) {
        e->hp = (float)luaL_checknumber(L, 2);
        e->alive = e->hp > 0.0f;
    }
    lua_pushboolean(L, 1);
    return 1;
}

static int l_ent_alive(lua_State *L)
{
    df_sim_peer_t *peer = se_peer(L);
    df_sim_entity_t *e = se_check_ent(L, peer, 1);
    lua_pushboolean(L, e && e->alive && !e->removed);
    return 1;
}

static int l_ent_exists(lua_State *L)
{
    df_sim_peer_t *peer = se_peer(L);
    df_sim_entity_t *e = se_check_ent(L, peer, 1);
    lua_pushboolean(L, e && !e->removed);
    return 1;
}

static int l_ent_remove(lua_State *L)
{
    df_sim_peer_t *peer = se_peer(L);
    if (peer->is_client) {
        df_sim_record_authority_fault(peer, "entity:remove", "Client attempted authoritative entity destroy/remove.");
        return luaL_error(L, "realm_refuse_client: remove");
    }
    df_sim_entity_t *e = se_check_ent(L, peer, 1);
    if (e && !e->removed) {
        e->removed = 1;
        e->alive = 0;
    }
    lua_pushboolean(L, 1);
    return 1;
}

static int l_ent_definition(lua_State *L)
{
    df_sim_peer_t *peer = se_peer(L);
    df_sim_entity_t *e = se_check_ent(L, peer, 1);
    lua_pushstring(L, e ? e->def : "");
    return 1;
}

static int l_ent_class(lua_State *L)
{
    df_sim_peer_t *peer = se_peer(L);
    df_sim_entity_t *e = se_check_ent(L, peer, 1);
    lua_pushstring(L, e ? e->cls : "idEntity");
    return 1;
}

static int l_ent_is_player(lua_State *L)
{
    df_sim_peer_t *peer = se_peer(L);
    df_sim_entity_t *e = se_check_ent(L, peer, 1);
    lua_pushboolean(L, e && e->is_player);
    return 1;
}

static int l_ent_slot(lua_State *L)
{
    df_sim_peer_t *peer = se_peer(L);
    df_sim_entity_t *e = se_check_ent(L, peer, 1);
    lua_pushinteger(L, e ? e->player_slot : 0);
    return 1;
}

static int l_ent_spawn_id(lua_State *L)
{
    df_sim_peer_t *peer = se_peer(L);
    df_sim_entity_t *e = se_check_ent(L, peer, 1);
    if (!e || e->removed) { lua_pushnil(L); return 1; }
    lua_pushinteger(L, (lua_Integer)e->sid);
    lua_pushboolean(L, e->serialized);
    return 2;
}

static int l_ent_data(lua_State *L)
{
    df_sim_peer_t *peer = se_peer(L);
    df_sim_entity_t *e = se_check_ent(L, peer, 1);
    if (!e) { lua_newtable(L); return 1; }
    if (e->lua_data_ref == LUA_NOREF) {
        lua_newtable(L);
        lua_pushvalue(L, -1);
        e->lua_data_ref = luaL_ref(L, LUA_REGISTRYINDEX);
        return 1;
    }
    lua_rawgeti(L, LUA_REGISTRYINDEX, e->lua_data_ref);
    return 1;
}

static int l_ent_enemy(lua_State *L)
{
    df_sim_peer_t *peer = se_peer(L);
    df_sim_entity_t *e = se_check_ent(L, peer, 1);
    if (!e || e->enemy_id <= 0) { lua_pushnil(L); return 1; }
    df_sim_entity_t *target = df_sim_peer_find_by_id(peer, e->enemy_id);
    if (!target || target->removed || !target->alive) { lua_pushnil(L); return 1; }
    /* cheatkeep.h contract: sh_player_flags_no_target hides noTarget players from AI enemy queries! */
    if (target->is_player && sh_player_flags_no_target(target->cheat_flags)) {
        lua_pushnil(L);
        return 1;
    }
    df_sim_push_entity(L, peer, target->id);
    return 1;
}

static int l_ent_set_enemy(lua_State *L)
{
    df_sim_peer_t *peer = se_peer(L);
    if (peer->is_client) {
        df_sim_record_authority_fault(peer, "ai:set_enemy", "Client mutated AI enemy target.");
        return luaL_error(L, "realm_refuse_client: set_enemy");
    }
    df_sim_entity_t *e = se_check_ent(L, peer, 1);
    df_sim_entity_t *t = se_check_ent(L, peer, 2);
    if (e) e->enemy_id = t ? t->id : 0;
    lua_pushboolean(L, 1);
    return 1;
}

static int l_ent_move_to(lua_State *L)
{
    df_sim_peer_t *peer = se_peer(L);
    if (peer->is_client) {
        df_sim_record_authority_fault(peer, "ai:move_to", "Client issued authoritative AI navigation command.");
        return luaL_error(L, "realm_refuse_client: move_to");
    }
    df_sim_entity_t *e = se_check_ent(L, peer, 1);
    if (e && e->alive) {
        df_sim_entity_t *tgt = se_check_ent(L, peer, 2);
        if (tgt) {
            e->goal_pos[0] = tgt->pos[0];
            e->goal_pos[1] = tgt->pos[1];
            e->goal_pos[2] = tgt->pos[2];
        } else {
            se_read_vec3(L, 2, e->goal_pos);
        }
        int run = 0;
        if (lua_istable(L, 4)) {
            lua_getfield(L, 4, "run");
            run = lua_toboolean(L, -1);
            lua_pop(L, 1);
        } else if (lua_istable(L, 3)) {
            lua_getfield(L, 3, "run");
            run = lua_toboolean(L, -1);
            lua_pop(L, 1);
        }
        e->move_speed = run ? 280.0f : 150.0f;
        e->has_goal = 1;
        strncpy_s(e->current_anim, sizeof(e->current_anim), run ? "run" : "walk", _TRUNCATE);
    }
    lua_pushboolean(L, 1);
    return 1;
}

static int l_ent_damage(lua_State *L)
{
    df_sim_peer_t *peer = se_peer(L);
    if (peer->is_client) {
        df_sim_record_authority_fault(peer, "entity:damage", "Client applied authoritative damage.");
        return luaL_error(L, "realm_refuse_client: damage");
    }
    df_sim_entity_t *e = se_check_ent(L, peer, 1);
    float dmg = 25.0f;
    if (lua_istable(L, 2)) {
        lua_getfield(L, 2, "amount");
        if (lua_isnumber(L, -1)) dmg = (float)lua_tonumber(L, -1);
        lua_pop(L, 1);
    } else if (lua_isnumber(L, 2)) {
        dmg = (float)lua_tonumber(L, 2);
    }
    if (e && e->alive) {
        e->hp -= dmg;
        if (e->hp <= 0.0f) { e->hp = 0.0f; e->alive = 0; }
    }
    lua_pushboolean(L, 1);
    return 1;
}

static int l_ent_force_animation(lua_State *L)
{
    df_sim_peer_t *peer = se_peer(L);
    df_sim_entity_t *e = se_check_ent(L, peer, 1);
    const char *anim_name = luaL_optstring(L, 2, "idle");
    if (e) {
        strncpy_s(e->current_anim, sizeof(e->current_anim), anim_name, _TRUNCATE);
        e->anim_start_t = peer->now_s;
        e->last_dispatched_frame = -1;
        const df_sim_clip_t *clip = df_sim_rigs_find_clip(peer->rigs, anim_name);
        if (clip && clip->is_bringup) {
            e->equip_start_t = peer->now_s;
            e->equip_ready_t = peer->now_s + (double)clip->duration_s;
            e->aim_blend_complete = 0;
        }
    }
    lua_pushboolean(L, 1);
    return 1;
}

static int l_ent_current_animation(lua_State *L)
{
    df_sim_peer_t *peer = se_peer(L);
    df_sim_entity_t *e = se_check_ent(L, peer, 1);
    lua_pushstring(L, e ? e->current_anim : "idle");
    return 1;
}

static int l_ent_animation_event(lua_State *L)
{
    df_sim_peer_t *peer = se_peer(L);
    df_sim_entity_t *e = se_check_ent(L, peer, 1);
    double dur = 0.25;
    if (e && peer->rigs) {
        const df_sim_clip_t *c = df_sim_rigs_find_clip(peer->rigs, e->current_anim);
        if (c && c->duration_s > 0.01f) dur = (double)c->duration_s;
    }
    lua_pushboolean(L, e && (peer->now_s - e->anim_start_t) >= dur);
    return 1;
}

static int l_ent_equip(lua_State *L)
{
    df_sim_peer_t *peer = se_peer(L);
    df_sim_entity_t *e = se_check_ent(L, peer, 1);
    const char *wname = luaL_optstring(L, 2, "weapon");
    if (e) {
        strncpy_s(e->equipped_weapon, sizeof(e->equipped_weapon), wname, _TRUNCATE);
        double blend = peer->rigs ? (double)peer->rigs->default_equip_blend_s : 0.25;
        const df_sim_weapon_spec_t *ws = df_sim_rigs_find_weapon(peer->rigs, wname);
        if (ws) {
            blend = (double)ws->bringup_duration_s;
            e->max_clip_cap = ws->clip_size > 0 ? ws->clip_size : 30;
            e->max_reserve_cap = ws->max_ammo > 0 ? ws->max_ammo : 300;
            e->clip_ammo = e->max_clip_cap;
            if (!ws->valid_ammo_matched) {
                df_sim_record_cheat_fault(peer, "L6_CHEAT_AMMO_DECL_MISMATCH",
                    "Weapon initialAmmoDecl is missing from validAmmoClips (host DoExecuteCheatReaction zeroes damage).");
            }
        }
        e->equip_start_t = peer->now_s;
        e->equip_ready_t = peer->now_s + blend;
        e->aim_blend_complete = (blend <= 0.0);
    }
    lua_pushboolean(L, 1);
    lua_pushstring(L, "right");
    return 2;
}

static int l_ent_hands_play_action(lua_State *L)
{
    df_sim_peer_t *peer = se_peer(L);
    df_sim_entity_t *e = se_check_ent(L, peer, 1);
    const char *action = luaL_optstring(L, 2, "");
    if (e && peer->is_client && e->is_player && e->player_slot != peer->local_slot) {
        peer->faults->desync_faults++;
        df_diag_add(peer->faults->diags, 6, DF_SEV_ERROR, "L6_REMOTE_PLAYER_LOCAL_ASSUMPTION",
                    peer->faults->mod_dir, 0,
                    "Client drove 1P viewmodel hands on remote Host player (host-only local player assumption).");
    }
    if (e && (_stricmp(action, "bringup") == 0 || _stricmp(action, "intro") == 0 || _stricmp(action, "equip") == 0)) {
        double blend = peer->rigs ? (double)peer->rigs->default_equip_blend_s : 0.25;
        const df_sim_clip_t *c = df_sim_rigs_find_clip(peer->rigs, action);
        if (c && c->duration_s > 0.01f) blend = (double)c->duration_s;
        e->equip_start_t = peer->now_s;
        e->equip_ready_t = peer->now_s + blend;
        e->aim_blend_complete = 0;
        strncpy_s(e->current_anim, sizeof(e->current_anim), action, _TRUNCATE);
        e->anim_start_t = peer->now_s;
    } else if (e && (_stricmp(action, "fire") == 0 || _stricmp(action, "shoot") == 0)) {
        se_check_fire_readiness(peer, e, "player:hands_play_action(fire)");
    }
    lua_pushboolean(L, 1);
    return 1;
}

static int l_ent_fire(lua_State *L)
{
    df_sim_peer_t *peer = se_peer(L);
    if (peer->is_client) {
        df_sim_record_authority_fault(peer, "entity:fire", "Client spawned authoritative projectile via entity:fire.");
        return luaL_error(L, "realm_refuse_client: fire");
    }
    df_sim_entity_t *e = se_check_ent(L, peer, 1);
    const char *pdecl = luaL_optstring(L, 2, "projectile/mock");
    if (e) se_check_fire_readiness(peer, e, "entity:fire");
    float pos[3] = {0, 0, 0};
    if (e) { pos[0] = e->pos[0]; pos[1] = e->pos[1]; pos[2] = e->pos[2]; }
    if (lua_istable(L, 3)) se_read_vec3(L, 3, pos);
    df_sim_entity_t *proj = df_sim_peer_spawn_entity(peer, pdecl, "idProjectile", 0, 0, 1, 0, pos);
    if (proj && e) proj->owner_id = e->id;
    if (proj) df_sim_push_entity(L, peer, proj->id);
    else lua_pushnil(L);
    return 1;
}

static int l_ent_give_weapon(lua_State *L)
{
    df_sim_peer_t *peer = se_peer(L);
    if (peer->is_client) {
        df_sim_record_authority_fault(peer, "player:give_weapon", "Client mutated authoritative weapon loadout.");
        df_sim_record_cheat_fault(peer, "L6_CHEAT_CLIENT_LOADOUT", "Client attempted unauthorized give_weapon loadout mutation.");
        return luaL_error(L, "realm_refuse_client: give_weapon");
    }
    df_sim_entity_t *e = se_check_ent(L, peer, 1);
    const char *wdecl = luaL_checkstring(L, 2);
    if (!wdecl[0] || strstr(wdecl, "cheat") || strstr(wdecl, "invalid") || strstr(wdecl, "illegal")) {
        df_sim_record_cheat_fault(peer, "L6_CHEAT_INVALID_LOADOUT_WEAPON", "Granted invalid/cheat weapon decl to player loadout.");
    }
    return l_ent_equip(L);
}

static int l_ent_set_ammo(lua_State *L)
{
    df_sim_peer_t *peer = se_peer(L);
    df_sim_entity_t *e = se_check_ent(L, peer, 1);
    int amount = (int)luaL_checkinteger(L, lua_isstring(L, 2) ? 3 : 2);
    if (peer->is_client) {
        df_sim_record_authority_fault(peer, "player:set_ammo", "Client mutated authoritative player ammo reserve.");
        df_sim_record_cheat_fault(peer, "L6_CHEAT_CLIENT_AMMO", "Client mutated ammo reserve directly.");
        return luaL_error(L, "realm_refuse_client: set_ammo");
    }
    if (e) {
        if (amount < 0) {
            df_sim_record_cheat_fault(peer, "L6_CHEAT_NEGATIVE_AMMO",
                "Script set negative player ammo (trips host DoExecuteCheatReaction).");
        } else if (amount > e->max_reserve_cap) {
            df_sim_record_cheat_fault(peer, "L6_CHEAT_AMMO_CAP_EXCEEDED",
                "Script set player ammo above maxAmmo ceiling (trips host DoExecuteCheatReaction).");
        }
        e->reserve_ammo = amount;
    }
    lua_pushboolean(L, 1);
    return 1;
}

static int l_ent_set_clip_ammo(lua_State *L)
{
    df_sim_peer_t *peer = se_peer(L);
    df_sim_entity_t *e = se_check_ent(L, peer, 1);
    int amount = (int)luaL_checkinteger(L, 2);
    if (peer->is_client) {
        df_sim_record_authority_fault(peer, "player:set_clip_ammo", "Client mutated authoritative magazine clip ammo.");
        df_sim_record_cheat_fault(peer, "L6_CHEAT_CLIENT_CLIP", "Client mutated magazine clip ammo directly.");
        return luaL_error(L, "realm_refuse_client: set_clip_ammo");
    }
    if (e) {
        if (amount < 0) {
            df_sim_record_cheat_fault(peer, "L6_CHEAT_NEGATIVE_AMMO",
                "Script set negative magazine clip ammo.");
        } else if (amount > e->max_clip_cap) {
            df_sim_record_cheat_fault(peer, "L6_CHEAT_AMMO_CAP_EXCEEDED",
                "Script set magazine clip ammo above clipSize ceiling.");
        }
        e->clip_ammo = amount;
    }
    lua_pushboolean(L, 1);
    return 1;
}

static int l_ent_ammo(lua_State *L)
{
    df_sim_peer_t *peer = se_peer(L);
    df_sim_entity_t *e = se_check_ent(L, peer, 1);
    lua_pushinteger(L, e ? e->reserve_ammo : 0);
    return 1;
}

static int l_ent_clip_ammo(lua_State *L)
{
    df_sim_peer_t *peer = se_peer(L);
    df_sim_entity_t *e = se_check_ent(L, peer, 1);
    lua_pushinteger(L, e ? e->clip_ammo : 0);
    return 1;
}

static int l_ent_set_cheat(lua_State *L)
{
    df_sim_peer_t *peer = se_peer(L);
    df_sim_entity_t *e = se_check_ent(L, peer, 1);
    const char *kind = luaL_checkstring(L, 2);
    int on = lua_isnoneornil(L, 3) ? 1 : lua_toboolean(L, 3);
    if (e && e->is_player) {
        if (_stricmp(kind, "notarget") == 0) {
            sh_cheat_keep_note(&e->cheat_keep, e, e->spawn_count, 0, SH_PLAYER_CHEAT_NOTARGET, on);
            if (on) e->cheat_flags |= SH_PLAYER_CHEAT_NOTARGET;
            else e->cheat_flags &= (uint8_t)~SH_PLAYER_CHEAT_NOTARGET;
        } else if (_stricmp(kind, "noclip") == 0) {
            sh_cheat_keep_note(&e->cheat_keep, e, e->spawn_count, 1, SH_PLAYER_NOCLIP_BIT, on);
            if (on) e->noclip_byte |= SH_PLAYER_NOCLIP_BIT;
            else e->noclip_byte &= (uint8_t)~SH_PLAYER_NOCLIP_BIT;
        } else {
            sh_cheat_keep_note(&e->cheat_keep, e, e->spawn_count, 0, 0x01u, on);
            if (on) e->cheat_flags |= 0x01u;
            else e->cheat_flags &= (uint8_t)~0x01u;
        }
        if (peer->coop_mode && sh_cheat_keep_active(&e->cheat_keep)) {
            df_sim_record_cheat_fault(peer, "L6_CHEAT_KEEP_COOP_VIOLATION",
                "Script enabled persistent player cheat bits (notarget/noclip/god) inside a Co-op session.");
        }
    }
    lua_pushboolean(L, 1);
    return 1;
}

static int l_ent_set_field(lua_State *L)
{
    df_sim_peer_t *peer = se_peer(L);
    df_sim_entity_t *e = se_check_ent(L, peer, 1);
    const char *key = luaL_checkstring(L, 2);
    if (strstr(key, "spawnId") || strstr(key, "SpawnId") ||
        strstr(key, "serializedState") || strstr(key, "networkSerialize")) {
        df_sim_record_authority_fault(peer, "entity:set", "Script attempted to mutate native replication identity field.");
        return luaL_error(L, "cannot mutate replication identity field");
    }
    if (strstr(key, "cheat") || strstr(key, "noTarget") || strstr(key, "noclip") || strstr(key, "god")) {
        df_sim_record_cheat_fault(peer, "L6_CHEAT_ILLEGAL_PLAYER_FLAG", "Script directly wrote player cheat/godmode field via entity:set.");
    }
    if (peer->is_client) {
        df_sim_record_authority_fault(peer, "entity:set", "Client wrote authoritative reflected entity field.");
        return luaL_error(L, "realm_refuse_client: set");
    }
    if (e && e->field_count < 16) {
        df_sim_kv_t *kv = &e->fields[e->field_count++];
        strncpy_s(kv->key, sizeof(kv->key), key, _TRUNCATE);
        kv->type = lua_type(L, 3);
        if (kv->type == LUA_TSTRING) strncpy_s(kv->sval, sizeof(kv->sval), lua_tostring(L, 3), _TRUNCATE);
        else if (kv->type == LUA_TNUMBER) kv->nval = lua_tonumber(L, 3);
        else if (kv->type == LUA_TBOOLEAN) kv->ival = lua_toboolean(L, 3);
    }
    lua_pushboolean(L, 1);
    return 1;
}

static int l_ent_get_field(lua_State *L)
{
    df_sim_peer_t *peer = se_peer(L);
    df_sim_entity_t *e = se_check_ent(L, peer, 1);
    const char *key = luaL_checkstring(L, 2);
    if (e) {
        for (int i = e->field_count - 1; i >= 0; i--) {
            if (strcmp(e->fields[i].key, key) == 0) {
                if (e->fields[i].type == LUA_TSTRING) { lua_pushstring(L, e->fields[i].sval); return 1; }
                if (e->fields[i].type == LUA_TNUMBER) { lua_pushnumber(L, e->fields[i].nval); return 1; }
                if (e->fields[i].type == LUA_TBOOLEAN) { lua_pushboolean(L, (int)e->fields[i].ival); return 1; }
            }
        }
    }
    lua_pushnil(L);
    return 1;
}

static int l_ent_tag(lua_State *L)
{
    df_sim_peer_t *peer = se_peer(L);
    df_sim_entity_t *e = se_check_ent(L, peer, 1);
    float p[3] = {0, 0, 48.0f};
    float fwd[3] = {1.0f, 0.0f, 0.0f};
    if (e) {
        p[0] = e->pos[0]; p[1] = e->pos[1]; p[2] = e->pos[2] + 48.0f;
        float rad = e->yaw * (3.14159265f / 180.0f);
        fwd[0] = cosf(rad); fwd[1] = sinf(rad); fwd[2] = 0.0f;
    }
    se_push_vec3(L, p);
    se_push_vec3(L, fwd);
    return 2;
}

static int l_ent_net_var(lua_State *L)
{
    df_sim_peer_t *peer = se_peer(L);
    df_sim_entity_t *e = se_check_ent(L, peer, 1);
    const char *key = luaL_checkstring(L, 2);
    if (e) {
        for (int i = 0; i < e->net_var_count; i++) {
            if (strcmp(e->net_vars[i].key, key) == 0) {
                df_sim_kv_t *kv = &e->net_vars[i];
                if (kv->type == LUA_TBOOLEAN) { lua_pushboolean(L, (int)kv->ival); return 1; }
                if (kv->type == LUA_TNUMBER) {
                    if (kv->is_int) lua_pushinteger(L, kv->ival);
                    else lua_pushnumber(L, kv->nval);
                    return 1;
                }
                if (kv->type == LUA_TSTRING) { lua_pushstring(L, kv->sval); return 1; }
                lua_pushnil(L);
                return 1;
            }
        }
    }
    lua_pushnil(L);
    return 1;
}

static int l_ent_set_net_var(lua_State *L)
{
    df_sim_peer_t *peer = se_peer(L);
    if (peer->is_client) {
        df_sim_record_authority_fault(peer, "entity:set_net_var", "Client wrote server-authoritative entity net_var.");
        return luaL_error(L, "realm_refuse_client: set_net_var");
    }
    df_sim_entity_t *e = se_check_ent(L, peer, 1);
    const char *key = luaL_checkstring(L, 2);
    if (!e) { lua_pushboolean(L, 0); return 1; }

    df_sim_kv_t *kv = NULL;
    for (int i = 0; i < e->net_var_count; i++) {
        if (strcmp(e->net_vars[i].key, key) == 0) { kv = &e->net_vars[i]; break; }
    }
    if (!kv && e->net_var_count < 16) {
        kv = &e->net_vars[e->net_var_count++];
        memset(kv, 0, sizeof(*kv));
        strncpy_s(kv->key, sizeof(kv->key), key, _TRUNCATE);
    }
    if (kv) {
        kv->type = lua_type(L, 3);
        kv->is_int = lua_isinteger(L, 3);
        if (kv->type == LUA_TBOOLEAN) kv->ival = lua_toboolean(L, 3);
        else if (kv->type == LUA_TNUMBER) {
            if (kv->is_int) kv->ival = lua_tointeger(L, 3);
            else kv->nval = lua_tonumber(L, 3);
        } else if (kv->type == LUA_TSTRING) {
            strncpy_s(kv->sval, sizeof(kv->sval), lua_tostring(L, 3), _TRUNCATE);
        }
    }
    if (peer->coop_mode && peer->tx_ring && e->serialized) {
        unsigned char buf[DF_SIM_WIRE_MAX_MSG];
        size_t blen = 0;
        if (df_sim_wire_encode_lua_args(peer, L, 3, 1, buf, sizeof(buf), &blen)) {
            df_sim_wire_enqueue(peer, 4, key, e->sid, 1, buf, blen);
        }
    }
    lua_pushboolean(L, 1);
    return 1;
}

static int l_cancel_handle_noop(lua_State *L)
{
    lua_pushboolean(L, 1);
    return 1;
}

static int l_ent_distance(lua_State *L)
{
    df_sim_peer_t *peer = se_peer(L);
    df_sim_entity_t *e = se_check_ent(L, peer, 1);
    df_sim_entity_t *o = se_check_ent(L, peer, 2);
    if (!e) { lua_pushnumber(L, 0.0); return 1; }
    float p[3] = {0, 0, 0};
    if (o) { p[0] = o->pos[0]; p[1] = o->pos[1]; p[2] = o->pos[2]; }
    else se_read_vec3(L, 2, p);
    float dx = e->pos[0] - p[0], dy = e->pos[1] - p[1], dz = e->pos[2] - p[2];
    lua_pushnumber(L, sqrt((double)(dx * dx + dy * dy + dz * dz)));
    return 1;
}

void df_sim_push_entity(lua_State *L, df_sim_peer_t *peer, int ent_id)
{
    (void)peer;
    lua_newtable(L);
    lua_pushinteger(L, ent_id);
    lua_setfield(L, -2, "_ent_id");
    luaL_getmetatable(L, "df_sim_entity_mt");
    lua_setmetatable(L, -2);
}

/* ---- Global namespaces (entity, ai, weapon, player, net, game, on, require) ---- */

static int se_def_is_ai(df_sim_peer_t *peer, const char *def)
{
    if (!def || !def[0]) return 0;
    if (_strnicmp(def, "ai/", 3) == 0 || strstr(def, "demon") != NULL) return 1;
    if (!peer || !peer->mod_dir[0]) return 0;
    const char *base = strrchr(def, '/');
    base = base ? (base + 1) : def;
    const char *base2 = strrchr(base, '\\');
    base = base2 ? (base2 + 1) : base;
    if (!base[0]) return 0;
    char path[1400];
    snprintf(path, sizeof(path), "%s\\entities\\%s.decl", peer->mod_dir, base);
    FILE *fp = NULL;
    if (fopen_s(&fp, path, "rb") != 0 || !fp) return 0;
    char buf[4096];
    size_t got = fread(buf, 1, sizeof(buf) - 1, fp);
    fclose(fp);
    buf[got] = '\0';
    if (strstr(buf, "type enemy") != NULL || strstr(buf, "idAI2") != NULL || strstr(buf, "ai/") != NULL) {
        return 1;
    }
    return 0;
}

static int l_entity_spawn(lua_State *L)
{
    df_sim_peer_t *peer = se_peer(L);
    if (peer->is_client) {
        df_sim_record_authority_fault(peer, "entity.spawn", "Client attempted authoritative entity.spawn.");
        return luaL_error(L, "realm_refuse_client: entity.spawn");
    }
    const char *def = luaL_checkstring(L, 1);
    float pos[3] = {0, 0, 0};
    if (!lua_isnoneornil(L, 2)) se_read_vec3(L, 2, pos);
    int is_ai = se_def_is_ai(peer, def);
    df_sim_entity_t *e = df_sim_peer_spawn_entity(peer, def, is_ai ? "idAI2" : "idEntity", 0, 0, 1, 0, pos);
    if (!e) { lua_pushnil(L); return 1; }
    df_sim_peer_dispatch(peer, "spawn", e->def, NULL, e->id, 0, 0.0);
    df_sim_push_entity(L, peer, e->id);
    return 1;
}

static int l_entity_spawn_fx(lua_State *L)
{
    df_sim_peer_t *peer = se_peer(L);
    const char *def = luaL_optstring(L, 1, "fx/mock");
    float pos[3] = {0, 0, 0};
    if (!lua_isnoneornil(L, 2)) se_read_vec3(L, 2, pos);
    /* Local-only ESS_NEVER_SEND FX entity (serialized = 0, sid < 0x01000000) */
    df_sim_entity_t *e = df_sim_peer_spawn_entity(peer, def, "idEntityFx", 0, 0, 0, 0, pos);
    if (!e) { lua_pushnil(L); return 1; }
    df_sim_push_entity(L, peer, e->id);
    return 1;
}

static int l_player_get(lua_State *L)
{
    df_sim_peer_t *peer = se_peer(L);
    int idx = (int)luaL_optinteger(L, 1, 1); /* 1-based Lua index -> 0-based slot */
    int slot = idx >= 1 ? idx - 1 : 0;
    int max_p = peer->coop_mode ? 2 : 1;
    if (slot < 0 || slot >= max_p) { lua_pushnil(L); return 1; }
    df_sim_entity_t *e = df_sim_peer_find_by_id(peer, peer->player_ent_ids[slot]);
    if (e && !e->removed) df_sim_push_entity(L, peer, e->id);
    else lua_pushnil(L);
    return 1;
}

static int l_player_set_no_target(lua_State *L)
{
    df_sim_peer_t *peer = se_peer(L);
    if (peer->is_client) {
        df_sim_record_authority_fault(peer, "player.set_no_target", "Client mutated server player NO_TARGET flag.");
        return luaL_error(L, "realm_refuse_client: set_no_target");
    }
    df_sim_entity_t *e = se_check_ent(L, peer, 1);
    int on = lua_toboolean(L, 2);
    if (e && e->is_player) {
        sh_cheat_keep_note(&e->cheat_keep, e, e->spawn_count, 0, SH_PLAYER_CHEAT_NOTARGET, on);
        if (on) e->cheat_flags |= SH_PLAYER_CHEAT_NOTARGET;
        else e->cheat_flags &= (uint8_t)~SH_PLAYER_CHEAT_NOTARGET;
    }
    lua_pushboolean(L, 1);
    return 1;
}

static int l_player_respawn(lua_State *L)
{
    df_sim_peer_t *peer = se_peer(L);
    if (peer->is_client) {
        df_sim_record_authority_fault(peer, "player.respawn", "Client called server-only player.respawn.");
        return luaL_error(L, "realm_refuse_client: respawn");
    }
    df_sim_entity_t *e = se_check_ent(L, peer, 1);
    if (e && e->is_player) {
        e->spawn_count++;
        e->cheat_flags = 0;
        e->noclip_byte = 0;
        sh_cheat_keep_frame(&e->cheat_keep, e, e->spawn_count, &e->cheat_flags, &e->noclip_byte);
    }
    lua_pushboolean(L, 1);
    return 1;
}

static int l_weapon_equip_ready(lua_State *L)
{
    df_sim_peer_t *peer = se_peer(L);
    df_sim_entity_t *e = se_check_ent(L, peer, 1);
    if (!e) e = df_sim_peer_find_by_id(peer, peer->player_ent_ids[peer->local_slot]);
    int ready = (!e) || (e->aim_blend_complete || peer->now_s + 1e-6 >= e->equip_ready_t);
    lua_pushboolean(L, ready);
    return 1;
}

static int l_weapon_set_ammo_pair(lua_State *L)
{
    df_sim_peer_t *peer = se_peer(L);
    df_sim_entity_t *e = se_check_ent(L, peer, 1);
    if (peer->is_client) {
        df_sim_record_authority_fault(peer, "weapon.set_ammo", "Client mutated authoritative weapon ammo.");
        df_sim_record_cheat_fault(peer, "L6_CHEAT_CLIENT_AMMO", "Client mutated weapon ammo directly.");
        return luaL_error(L, "realm_refuse_client: weapon.set_ammo");
    }
    int clip = (int)luaL_checkinteger(L, 2);
    int res  = (int)luaL_optinteger(L, 3, e ? e->reserve_ammo : 0);
    if (e) {
        if (clip < 0 || res < 0) {
            df_sim_record_cheat_fault(peer, "L6_CHEAT_NEGATIVE_AMMO",
                "Script set negative clip or reserve ammo (trips host DoExecuteCheatReaction).");
        }
        if (clip > e->max_clip_cap || res > e->max_reserve_cap) {
            df_sim_record_cheat_fault(peer, "L6_CHEAT_AMMO_CAP_EXCEEDED",
                "Script set clip or reserve ammo above weapon decl clipSize/maxAmmo ceiling.");
        }
        e->clip_ammo = clip;
        e->reserve_ammo = res;
    }
    lua_pushboolean(L, 1);
    return 1;
}

static int l_ai_server_mutator(lua_State *L);

static int l_entity_destroy(lua_State *L)
{
    df_sim_peer_t *peer = se_peer(L);
    if (peer->is_client) {
        df_sim_record_authority_fault(peer, "entity.destroy", "Client attempted authoritative entity.destroy.");
        return luaL_error(L, "realm_refuse_client: entity.destroy");
    }
    df_sim_entity_t *e = se_check_ent(L, peer, 1);
    if (e) { e->removed = 1; e->alive = 0; }
    lua_pushboolean(L, 1);
    return 1;
}

static int l_entity_all(lua_State *L)
{
    df_sim_peer_t *peer = se_peer(L);
    lua_newtable(L);
    int out_idx = 1;
    for (int i = 0; i < peer->ent_count; i++) {
        if (!peer->ents[i].removed) {
            df_sim_push_entity(L, peer, peer->ents[i].id);
            lua_rawseti(L, -2, out_idx++);
        }
    }
    return 1;
}

static int l_player_all(lua_State *L)
{
    df_sim_peer_t *peer = se_peer(L);
    int local_only = 0;
    if (lua_istable(L, 1)) {
        lua_getfield(L, 1, "local_only");
        local_only = lua_toboolean(L, -1);
        lua_pop(L, 1);
    }
    lua_newtable(L);
    int out_idx = 1;
    int max_p = peer->coop_mode ? 2 : 1;
    for (int s = 0; s < max_p; s++) {
        if (local_only && s != peer->local_slot) continue;
        int id = peer->player_ent_ids[s];
        df_sim_entity_t *e = df_sim_peer_find_by_id(peer, id);
        if (e && !e->removed) {
            df_sim_push_entity(L, peer, e->id);
            lua_rawseti(L, -2, out_idx++);
        }
    }
    return 1;
}

static int l_player_local(lua_State *L)
{
    df_sim_peer_t *peer = se_peer(L);
    int id = peer->player_ent_ids[peer->local_slot];
    df_sim_entity_t *e = df_sim_peer_find_by_id(peer, id);
    if (e && !e->removed) df_sim_push_entity(L, peer, e->id);
    else lua_pushnil(L);
    return 1;
}

static int l_ai_server_mutator(lua_State *L)
{
    df_sim_peer_t *peer = se_peer(L);
    const char *op = lua_tostring(L, lua_upvalueindex(1));
    if (peer->is_client) {
        df_sim_record_authority_fault(peer, op ? op : "ai.*", "Client called server-authoritative ai.* mutation.");
        return luaL_error(L, "realm_refuse_client: %s", op ? op : "ai");
    }
    if (op && strcmp(op, "ai.spawn") == 0) return l_entity_spawn(L);
    lua_pushboolean(L, 1);
    return 1;
}

static int l_weapon_fire(lua_State *L)
{
    df_sim_peer_t *peer = se_peer(L);
    df_sim_entity_t *shooter = se_check_ent(L, peer, 1);
    if (!shooter) shooter = df_sim_peer_find_by_id(peer, peer->player_ent_ids[peer->local_slot]);
    if (shooter) {
        se_check_fire_readiness(peer, shooter, "weapon.fire");
        if (shooter->clip_ammo <= 0) {
            df_sim_record_cheat_fault(peer, "L6_CHEAT_NEGATIVE_AMMO_FIRE",
                "Weapon fired with <= 0 clip ammo (negative ammo debit trips host cheat reaction).");
        } else {
            shooter->clip_ammo--;
        }
    }
    lua_pushboolean(L, 1);
    return 1;
}

/* ---- net.* ---- */

static int l_net_is_host(lua_State *L) { lua_pushboolean(L, !se_peer(L)->is_client); return 1; }
static int l_net_is_client(lua_State *L) { lua_pushboolean(L, se_peer(L)->is_client); return 1; }
static int l_net_is_mp(lua_State *L) { lua_pushboolean(L, se_peer(L)->coop_mode); return 1; }
static int l_net_realm(lua_State *L) { lua_pushstring(L, se_peer(L)->is_client ? "client" : "server"); return 1; }
static int l_net_peer_count(lua_State *L) { lua_pushinteger(L, se_peer(L)->coop_mode ? 2 : 1); return 1; }
static int l_net_local_peer(lua_State *L) { lua_pushinteger(L, se_peer(L)->is_client ? 0 : -1); return 1; }

static int l_net_player_peer(lua_State *L)
{
    df_sim_peer_t *peer = se_peer(L);
    df_sim_entity_t *e = se_check_ent(L, peer, 1);
    if (!e || !e->is_player) { lua_pushnil(L); return 1; }
    /* On Client, remote Host player has no client peer slot (returns nil per #161 parity). */
    if (peer->is_client && e->player_slot == 0) {
        lua_pushnil(L);
        return 1;
    }
    lua_pushinteger(L, e->player_slot - 1);
    return 1;
}

static void se_push_cancel_handle(lua_State *L)
{
    lua_newtable(L);
    lua_pushcfunction(L, l_cancel_handle_noop);
    lua_setfield(L, -2, "remove");
    lua_pushcfunction(L, l_cancel_handle_noop);
    lua_setfield(L, -2, "cancel");
}

static int l_net_on(lua_State *L)
{
    df_sim_peer_t *peer = se_peer(L);
    const char *ch = luaL_checkstring(L, 1);
    luaL_checktype(L, 2, LUA_TFUNCTION);
    if (peer->listener_count < DF_SIM_MAX_CHANNELS) {
        df_sim_net_listener_t *ls = &peer->listeners[peer->listener_count++];
        ls->active = 1;
        strncpy_s(ls->channel, sizeof(ls->channel), ch, _TRUNCATE);
        lua_pushvalue(L, 2);
        ls->fn_ref = luaL_ref(L, LUA_REGISTRYINDEX);
    }
    se_push_cancel_handle(L);
    return 1;
}

static int l_net_send_common(lua_State *L, int reliable)
{
    df_sim_peer_t *peer = se_peer(L);
    const char *channel = NULL;
    int first_arg = 3;
    int send_local = 0, send_remote = 0;

    if (lua_type(L, 1) == LUA_TSTRING) {
        const char *tgt = lua_tostring(L, 1);
        if (strcmp(tgt, "all") == 0) { send_local = 1; send_remote = 1; }
        else if (strcmp(tgt, "local") == 0) { send_local = 1; }
        else if (strcmp(tgt, "host") == 0) {
            if (!peer->is_client) send_local = 1;
            else send_remote = 1;
        } else {
            send_remote = 1;
        }
    } else if (lua_isinteger(L, 1)) {
        int pid = (int)lua_tointeger(L, 1);
        int my_pid = peer->is_client ? 0 : -1;
        if (pid == my_pid) send_local = 1;
        else send_remote = 1;
    } else {
        send_remote = 1;
    }
    channel = luaL_checkstring(L, 2);
    int nargs = lua_gettop(L) - (first_arg - 1);
    if (nargs < 0) nargs = 0;

    unsigned char payload[DF_SIM_WIRE_MAX_MSG];
    size_t plen = 0;
    if (!df_sim_wire_encode_lua_args(peer, L, first_arg, nargs, payload, sizeof(payload), &plen)) {
        lua_pushboolean(L, 0);
        return 1;
    }

    if (send_local) {
        df_sim_wire_pkt_t local_pkt;
        memset(&local_pkt, 0, sizeof(local_pkt));
        local_pkt.occupied = 1;
        local_pkt.from_peer = peer->is_client ? 0 : -1;
        local_pkt.op = 1;
        strncpy_s(local_pkt.channel, sizeof(local_pkt.channel), channel, _TRUNCATE);
        local_pkt.byte_len = plen;
        if (plen) memcpy(local_pkt.payload, payload, plen);
        df_sim_peer_deliver_wire_packet(peer, &local_pkt);
    }
    if (send_remote && peer->coop_mode && peer->tx_ring) {
        if (!df_sim_wire_enqueue(peer, 1, channel, 0, reliable, payload, plen)) {
            lua_pushboolean(L, 0);
            return 1;
        }
    }
    lua_pushboolean(L, 1);
    return 1;
}

static int l_net_send(lua_State *L) { return l_net_send_common(L, 0); }
static int l_net_send_reliable(lua_State *L) { return l_net_send_common(L, 1); }

static int l_net_send_all(lua_State *L)
{
    lua_pushstring(L, "all");
    lua_insert(L, 1);
    return l_net_send_common(L, 0);
}

static int l_net_send_host(lua_State *L)
{
    lua_pushstring(L, "host");
    lua_insert(L, 1);
    return l_net_send_common(L, 0);
}

static int l_net_var(lua_State *L)
{
    df_sim_peer_t *peer = se_peer(L);
    const char *key = luaL_checkstring(L, 1);
    for (int i = 0; i < peer->shared_var_count; i++) {
        if (strcmp(peer->shared_vars[i].key, key) == 0) {
            df_sim_kv_t *kv = &peer->shared_vars[i];
            if (kv->type == LUA_TBOOLEAN) { lua_pushboolean(L, (int)kv->ival); return 1; }
            if (kv->type == LUA_TNUMBER) {
                if (kv->is_int) lua_pushinteger(L, kv->ival);
                else lua_pushnumber(L, kv->nval);
                return 1;
            }
            if (kv->type == LUA_TSTRING) { lua_pushstring(L, kv->sval); return 1; }
            lua_pushnil(L);
            return 1;
        }
    }
    lua_pushnil(L);
    return 1;
}

static void se_apply_shared_var(df_sim_peer_t *peer, const char *key, int val_idx)
{
    lua_State *L = peer->L;
    df_sim_kv_t *kv = NULL;
    for (int i = 0; i < peer->shared_var_count; i++) {
        if (strcmp(peer->shared_vars[i].key, key) == 0) { kv = &peer->shared_vars[i]; break; }
    }
    if (!kv && peer->shared_var_count < DF_SIM_MAX_VARS) {
        kv = &peer->shared_vars[peer->shared_var_count++];
        memset(kv, 0, sizeof(*kv));
        strncpy_s(kv->key, sizeof(kv->key), key, _TRUNCATE);
    }
    if (!kv) return;
    kv->type = lua_type(L, val_idx);
    kv->is_int = lua_isinteger(L, val_idx);
    if (kv->type == LUA_TBOOLEAN) kv->ival = lua_toboolean(L, val_idx);
    else if (kv->type == LUA_TNUMBER) {
        if (kv->is_int) kv->ival = lua_tointeger(L, val_idx);
        else kv->nval = lua_tonumber(L, val_idx);
    } else if (kv->type == LUA_TSTRING) {
        strncpy_s(kv->sval, sizeof(kv->sval), lua_tostring(L, val_idx), _TRUNCATE);
    }
    for (int i = 0; i < peer->var_watcher_count; i++) {
        if (strcmp(peer->var_watcher_keys[i], key) == 0 && peer->var_watcher_refs[i] != LUA_NOREF) {
            lua_rawgeti(L, LUA_REGISTRYINDEX, peer->var_watcher_refs[i]);
            lua_pushvalue(L, val_idx);
            lua_pushstring(L, key);
            if (lua_pcall(L, 2, 0, 0) != LUA_OK) lua_pop(L, 1);
        }
    }
}

static int l_net_set_var(lua_State *L)
{
    df_sim_peer_t *peer = se_peer(L);
    if (peer->is_client) {
        df_sim_record_authority_fault(peer, "net.set_var", "Client attempted server-only net.set_var.");
        return luaL_error(L, "realm_refuse_client: net.set_var");
    }
    const char *key = luaL_checkstring(L, 1);
    se_apply_shared_var(peer, key, 2);
    if (peer->coop_mode && peer->tx_ring) {
        unsigned char buf[DF_SIM_WIRE_MAX_MSG];
        size_t blen = 0;
        if (df_sim_wire_encode_lua_args(peer, L, 2, 1, buf, sizeof(buf), &blen)) {
            df_sim_wire_enqueue(peer, 2, key, 0, 1, buf, blen);
        }
    }
    lua_pushboolean(L, 1);
    return 1;
}

static int l_net_on_var(lua_State *L)
{
    df_sim_peer_t *peer = se_peer(L);
    const char *key = luaL_checkstring(L, 1);
    luaL_checktype(L, 2, LUA_TFUNCTION);
    if (peer->var_watcher_count < DF_SIM_MAX_VARS) {
        int idx = peer->var_watcher_count++;
        strncpy_s(peer->var_watcher_keys[idx], 68, key, _TRUNCATE);
        lua_pushvalue(L, 2);
        peer->var_watcher_refs[idx] = luaL_ref(L, LUA_REGISTRYINDEX);
    }
    se_push_cancel_handle(L);
    return 1;
}

/* ---- Hooks (on.*), Timers (after, every), and Require (scripts/lib + SH_SCRIPT_SDK_LIBS) ---- */

static int l_on_register(lua_State *L)
{
    df_sim_peer_t *peer = se_peer(L);
    const char *hook = lua_tostring(L, lua_upvalueindex(1));
    if (!hook) return 0;

    if (strcmp(hook, "enemy") == 0) {
        lua_getglobal(L, "on");
        lua_pushboolean(L, 1);
        return 2;
    }

    const char *key = "";
    const char *selector = "";
    int fn_idx = 0;

    if (strcmp(hook, "anim_event") == 0) hook = "frame_event";

    if (strcmp(hook, "map_start") == 0 || strcmp(hook, "map_end") == 0 ||
        strcmp(hook, "modules_ready") == 0 || strcmp(hook, "modules_end") == 0) {
        if (lua_isfunction(L, 1)) fn_idx = 1;
        else if (lua_isfunction(L, 2)) { key = luaL_optstring(L, 1, ""); fn_idx = 2; }
    } else if (strcmp(hook, "frame_event") == 0) {
        if (lua_isfunction(L, 2)) {
            selector = luaL_optstring(L, 1, "");
            fn_idx = 2;
        } else {
            key = luaL_optstring(L, 1, "");
            selector = luaL_optstring(L, 2, "");
            if (lua_isfunction(L, 3)) fn_idx = 3;
        }
    } else {
        if (lua_isfunction(L, 1)) {
            fn_idx = 1;
        } else {
            if (lua_isstring(L, 1)) key = lua_tostring(L, 1);
            if (lua_isfunction(L, 2)) fn_idx = 2;
            else if (lua_isfunction(L, 3)) { selector = luaL_optstring(L, 2, ""); fn_idx = 3; }
        }
    }

    if (!fn_idx || peer->hook_count >= DF_SIM_MAX_HOOKS) {
        lua_pushboolean(L, 0);
        return 1;
    }
    df_sim_hook_t *h = &peer->hooks[peer->hook_count++];
    memset(h, 0, sizeof(*h));
    h->active = 1;
    strncpy_s(h->hook, sizeof(h->hook), hook, _TRUNCATE);
    strncpy_s(h->key, sizeof(h->key), key, _TRUNCATE);
    strncpy_s(h->selector, sizeof(h->selector), selector, _TRUNCATE);
    h->order = ++peer->next_hook_order;
    lua_pushvalue(L, fn_idx);
    h->fn_ref = luaL_ref(L, LUA_REGISTRYINDEX);
    lua_pushboolean(L, 1);
    return 1;
}

static int l_on_index(lua_State *L)
{
    const char *name = luaL_checkstring(L, 2);
    lua_pushstring(L, name);
    lua_pushcclosure(L, l_on_register, 1);
    return 1;
}

static int l_timer_after(lua_State *L)
{
    df_sim_peer_t *peer = se_peer(L);
    double delay = (double)luaL_checknumber(L, 1);
    luaL_checktype(L, 2, LUA_TFUNCTION);
    if (peer->timer_count < DF_SIM_MAX_TIMERS) {
        df_sim_timer_t *tm = &peer->timers[peer->timer_count++];
        tm->active = 1;
        tm->fire_at = peer->now_s + (delay > 0.0 ? delay : 0.0);
        tm->interval = 0.0;
        lua_pushvalue(L, 2);
        tm->fn_ref = luaL_ref(L, LUA_REGISTRYINDEX);
    }
    se_push_cancel_handle(L);
    return 1;
}

static int l_timer_every(lua_State *L)
{
    df_sim_peer_t *peer = se_peer(L);
    double delay = (double)luaL_checknumber(L, 1);
    luaL_checktype(L, 2, LUA_TFUNCTION);
    if (delay < 0.001) delay = 0.016;
    if (peer->timer_count < DF_SIM_MAX_TIMERS) {
        df_sim_timer_t *tm = &peer->timers[peer->timer_count++];
        tm->active = 1;
        tm->fire_at = peer->now_s + delay;
        tm->interval = delay;
        lua_pushvalue(L, 2);
        tm->fn_ref = luaL_ref(L, LUA_REGISTRYINDEX);
    }
    se_push_cancel_handle(L);
    return 1;
}

static int l_game_now(lua_State *L) { lua_pushnumber(L, se_peer(L)->now_s); return 1; }
static int l_game_dt(lua_State *L) { lua_pushnumber(L, se_peer(L)->dt_s); return 1; }
static int l_game_frame(lua_State *L) { lua_pushinteger(L, se_peer(L)->frame); return 1; }
static int l_game_difficulty(lua_State *L) { lua_pushinteger(L, 2); return 1; }

static int l_ent_active_weapon(lua_State *L)
{
    df_sim_peer_t *peer = se_peer(L);
    df_sim_entity_t *e = se_check_ent(L, peer, 1);
    if (e && peer && peer->rigs && peer->rigs->weapon_count > 0 && peer->rigs->weapons[0].name[0]) {
        lua_pushstring(L, peer->rigs->weapons[0].name);
    } else {
        lua_pushstring(L, "weapons/pistol");
    }
    return 1;
}

static int l_ent_weapon_magazine(lua_State *L)
{
    df_sim_peer_t *peer = se_peer(L);
    df_sim_entity_t *e = se_check_ent(L, peer, 1);
    lua_pushinteger(L, e ? e->clip_ammo : 12);
    lua_pushinteger(L, e ? e->max_clip_cap : 30);
    lua_pushinteger(L, e ? e->reserve_ammo : 60);
    return 3;
}

static int l_ent_hands_state(lua_State *L)
{
    lua_newtable(L);
    return 1;
}

static int l_game_set_server_only(lua_State *L)
{
    df_sim_peer_t *peer = se_peer(L);
    if (peer->is_client) {
        df_sim_record_authority_fault(peer, "game.set_*", "Client mutated server-only game state/time_scale.");
        return luaL_error(L, "realm_refuse_client: game.set");
    }
    lua_pushboolean(L, 1);
    return 1;
}

static int l_custom_require(lua_State *L)
{
    df_sim_peer_t *peer = se_peer(L);
    const char *modname = luaL_checkstring(L, 1);

    /* 1. Check _LOADED */
    lua_getfield(L, LUA_REGISTRYINDEX, LUA_LOADED_TABLE);
    lua_getfield(L, -1, modname);
    if (!lua_isnil(L, -1)) return 1;
    lua_pop(L, 1);

    /* 2. Check <mod_dir>/scripts/lib/<name>.lua */
    char rel[256] = {0};
    strncpy_s(rel, sizeof(rel), modname, _TRUNCATE);
    for (char *c = rel; *c; c++) if (*c == '.') *c = '\\';
    char disk_path[1400];
    snprintf(disk_path, sizeof(disk_path), "%s\\scripts\\lib\\%s.lua", peer->mod_dir, rel);
    FILE *fp = NULL;
    if (fopen_s(&fp, disk_path, "rb") == 0 && fp) {
        fseek(fp, 0, SEEK_END);
        long sz = ftell(fp);
        fseek(fp, 0, SEEK_SET);
        if (sz >= 0 && sz <= 4 * 1024 * 1024) {
            char *buf = (char *)malloc((size_t)sz + 1);
            if (buf) {
                size_t got = sz > 0 ? fread(buf, 1, (size_t)sz, fp) : 0;
                fclose(fp);
                char chunk_name[300];
                snprintf(chunk_name, sizeof(chunk_name), "@scripts/lib/%s.lua", modname);
                if (luaL_loadbufferx(L, buf, got, chunk_name, "t") != LUA_OK) {
                    free(buf);
                    return lua_error(L);
                }
                free(buf);
                lua_pushstring(L, modname);
                lua_call(L, 1, 1);
                if (lua_isnil(L, -1)) { lua_pop(L, 1); lua_pushboolean(L, 1); }
                lua_pushvalue(L, -1);
                lua_setfield(L, -3, modname);
                return 1;
            }
        }
        fclose(fp);
    }

    /* 3. Check embedded Snapmap+ SDK Lua libraries (script_sdk_lua.c) */
    const char *lookup = modname;
    if (_strnicmp(modname, "sdk.", 4) == 0) lookup = modname + 4;
    const sh_script_sdk_lib *sdk_lib = sh_script_sdk_find(lookup);
    if (sdk_lib && sdk_lib->text && sdk_lib->length > 0) {
        char chunk_name[128];
        snprintf(chunk_name, sizeof(chunk_name), "@sdk/%s.lua", sdk_lib->name);
        if (luaL_loadbufferx(L, sdk_lib->text, sdk_lib->length, chunk_name, "t") != LUA_OK) {
            return lua_error(L);
        }
        lua_pushstring(L, sdk_lib->name);
        lua_call(L, 1, 1);
        if (lua_isnil(L, -1)) { lua_pop(L, 1); lua_pushboolean(L, 1); }
        lua_pushvalue(L, -1);
        lua_setfield(L, -3, modname);
        return 1;
    }

    return luaL_error(L, "module '%s' not found in scripts/lib or Snapmap+ SDK", modname);
}

static int l_console_set(lua_State *L)
{
    df_sim_peer_t *peer = se_peer(L);
    const char *cvar = luaL_checkstring(L, 1);
    if (_stricmp(cvar, "g_infiniteAmmo") == 0 || _stricmp(cvar, "god") == 0 ||
        _stricmp(cvar, "notarget") == 0 || _stricmp(cvar, "noclip") == 0) {
        df_sim_record_cheat_fault(peer, "L6_CHEAT_CVAR_MUTATION", "Script enabled restricted player cheat CVar.");
    }
    if (peer->is_client) {
        df_sim_record_authority_fault(peer, "console.set", "Client mutated server CVar in shared Co-op session.");
        return luaL_error(L, "realm_refuse_client: console.set");
    }
    lua_pushboolean(L, 1);
    return 1;
}

/* Pure-ASCII Lua helper bootstrap for Vec3, Angles, usercmd, store, ui, hud, snapmap, physics, sdk. */
static const char *k_sim_bootstrap_lua =
    "local V = {}\n"
    "V.__index = V\n"
    "function Vec3(x, y, z)\n"
    "  if type(x) == 'table' then x, y, z = x.x or x[1], x.y or x[2], x.z or x[3] end\n"
    "  return setmetatable({ x = x or 0.0, y = y or 0.0, z = z or 0.0 }, V)\n"
    "end\n"
    "function V.__add(a, b) return Vec3(a.x + b.x, a.y + b.y, a.z + b.z) end\n"
    "function V.__sub(a, b) return Vec3(a.x - b.x, a.y - b.y, a.z - b.z) end\n"
    "function V.__unm(a) return Vec3(-a.x, -a.y, -a.z) end\n"
    "function V.__mul(a, b) if type(a) == 'number' then a, b = b, a end; return Vec3(a.x * b, a.y * b, a.z * b) end\n"
    "function V.__div(a, b) return Vec3(a.x / b, a.y / b, a.z / b) end\n"
    "function V.__eq(a, b) return a.x == b.x and a.y == b.y and a.z == b.z end\n"
    "function V:dot(b) return self.x * b.x + self.y * b.y + self.z * b.z end\n"
    "function V:length() return math.sqrt(self:dot(self)) end\n"
    "function V:normalized() local l = self:length(); return l == 0 and Vec3() or (self / l) end\n"
    "function V:cross(b) return Vec3(self.y*b.z - self.z*b.y, self.z*b.x - self.x*b.z, self.x*b.y - self.y*b.x) end\n"
    "function V:distance(b) return (self - Vec3(b)):length() end\n"
    "function Angles(p, y, r) return { pitch = p or 0.0, yaw = y or 0.0, roll = r or 0.0 } end\n"
    "physics = physics or {}\n"
    "physics.vec3 = Vec3\n"
    "physics.MASK_DEMON = 0x00123095; physics.MASK_SOLID = 0x00100001; physics.MASK_ALL = 0xffffffff\n"
    "physics.CONTENTS_PLAYER = 0x00008000\n"
    "function physics.angle_vectors(a)\n"
    "  local p, y, r = math.rad(a.pitch or 0), math.rad(a.yaw or 0), math.rad(a.roll or 0)\n"
    "  local cp, sp, cy, sy, cr, sr = math.cos(p), math.sin(p), math.cos(y), math.sin(y), math.cos(r), math.sin(r)\n"
    "  local f = Vec3(cp*cy, cp*sy, -sp)\n"
    "  local rt = Vec3(sy*cr - cy*sp*sr, -cy*cr - sy*sp*sr, -cp*sr)\n"
    "  return f, rt, rt:cross(f)\n"
    "end\n"
    "function physics.to_angles(d)\n"
    "  local flat = math.sqrt(d.x*d.x + d.y*d.y)\n"
    "  return Angles(math.deg(math.atan(-d.z, flat)), math.deg(math.atan(d.y, d.x)), 0)\n"
    "end\n"
    "function physics.trace(a, b) return nil end\n"
    "function physics.trace_box(a, b) return { fraction = 1.0 } end\n"
    "function physics.ground_below(p) local v = Vec3(p); return Vec3(v.x, v.y, 0) end\n"
    "function physics.entities_near() return {} end\n"
    "function physics.overlap_box() return {} end\n"
    "function physics.overlap_sphere() return {} end\n"
    "function physics.sweep_capsule() return nil end\n"
    "function physics.mask(m) return type(m) == 'number' and m or (physics[m] or 1) end\n"
    "function usercmd(f)\n"
    "  local c = { buttons = 0, pressed_buttons = 0, released_buttons = 0, forward = 0, right = 0, up = 0, keys = {} }\n"
    "  for k, v in pairs(f or {}) do c[k] = v end\n"
    "  function c:held() return false end; function c:pressed() return false end; function c:released() return false end\n"
    "  function c:clear_button() end; function c:set_button() end; function c:clear_move() end\n"
    "  function c:move() return self.forward, self.right, self.up end\n"
    "  function c:set_move(x, y, z) self.forward, self.right, self.up = x or 0, y or 0, z or 0 end\n"
    "  return c\n"
    "end\n"
    "local function make_store()\n"
    "  local d = {}\n"
    "  return {\n"
    "    get = function(_, k, def) if d[k] == nil then return def end; return d[k] end,\n"
    "    set = function(_, k, v) d[k] = v; return true end,\n"
    "    remove = function(_, k) d[k] = nil; return true end,\n"
    "    keys = function() local o = {}; for k in pairs(d) do o[#o+1] = k end; table.sort(o); return o end,\n"
    "    usage = function() return 0, 65536 end,\n"
    "  }\n"
    "end\n"
    "store = { mod = make_store(), map = make_store(), player = make_store() }\n"
    "ui = setmetatable({ hide_widget = function() return true end, is_paused = function() return false end,\n"
    "       measure_text = function(s) return #(s or '') * 8, 16 end, hud_material = function(n) return n end },\n"
    "     { __index = function() return function() return true end end })\n"
    "hud = setmetatable({ width = 1280, height = 720 }, { __index = function() return function() return true end end })\n"
    "draw3d = setmetatable({}, { __index = function() return function() return true end end })\n"
    "render = setmetatable({ cvar = function() return nil end }, { __index = function() return function() return true end end })\n"
    "audio = setmetatable({ sound_area = function() return 0 end }, { __index = function() return function() return true end end })\n"
    "snapmap = { node = function(n) return { name = n, fire = function() return true end } end,\n"
    "            modules = function() return {} end, module_entities = function() return {} end }\n"
    "vars = { get = function() return nil end, set = function() return true end, fire = function() return true end }\n"
    "fsm = setmetatable({ new = function() return { mem = {}, step = function() return true end, stop = function() return true end, pipe = function() return true end, state = function() return 'idle' end, transition = function() return true end } end }, { __index = function() return function() return true end end })\n"
    "events = { info = function() return nil end }\n"
    "anim = { pose_program = function(...) return {...} end }\n"
    "bot = { add = function() return true, 1 end, remove = function() return true end }\n"
    "decl = function(t, n) return { type = function() return t end, name = function() return n end } end\n"
    "native = function(n) return n end\n"
    "enum = function() return {} end\n"
    "text = function(k) return k end\n"
    "platform = function() return { renderer = 'mock', language = 'english' } end\n"
    "owns = function() end; uses = function() end; warn = function() end\n"
    "sdk = setmetatable({}, { __index = function(t, k) local ok, m = pcall(require, k); if ok then rawset(t, k, m); return m end; return nil end })\n";

static const char *se_article(const char *word)
{
    if (!word || !word[0]) return "a";
    char c = word[0];
    if (c == 'a' || c == 'e' || c == 'i' || c == 'o' || c == 'u' ||
        c == 'A' || c == 'E' || c == 'I' || c == 'O' || c == 'U') {
        return "an";
    }
    return "a";
}

static int se_class_to_kind(const char *cls)
{
    if (!cls || !cls[0]) return DF_SIM_KIND_ENTITY;
    for (int i = 0; i < DF_SIM_KIND_COUNT; i++) {
        if (k_sim_kinds[i].is_entity && strcmp(k_sim_kinds[i].engine_class, cls) == 0) {
            return i;
        }
    }
    if (strcmp(cls, "idAI") == 0) return DF_SIM_KIND_AI;
    return DF_SIM_KIND_ENTITY;
}

static int se_kind_inherits(int kind, int ancestor)
{
    for (int k = kind; k >= 0 && k < DF_SIM_KIND_COUNT; k = k_sim_kinds[k].parent) {
        if (k == ancestor) return 1;
    }
    return 0;
}

static const df_sim_method_row_t *se_find_method_for_kind(const char *name, int kind)
{
    if (!name || !name[0]) return NULL;
    int lo = 0, hi = DF_SIM_METHOD_COUNT - 1;
    while (lo <= hi) {
        int mid = (lo + hi) / 2;
        int cmp = strcmp(k_sim_methods[mid].name, name);
        if (cmp < 0) lo = mid + 1;
        else if (cmp > 0) hi = mid - 1;
        else {
            int first = mid;
            while (first > 0 && strcmp(k_sim_methods[first - 1].name, name) == 0) first--;
            for (int i = first; i < DF_SIM_METHOD_COUNT && strcmp(k_sim_methods[i].name, name) == 0; i++) {
                if (se_kind_inherits(kind, k_sim_methods[i].kind)) {
                    return &k_sim_methods[i];
                }
            }
            return NULL;
        }
    }
    return NULL;
}

static const df_sim_method_row_t *se_find_any_method(const char *name)
{
    if (!name || !name[0]) return NULL;
    int lo = 0, hi = DF_SIM_METHOD_COUNT - 1;
    while (lo <= hi) {
        int mid = (lo + hi) / 2;
        int cmp = strcmp(k_sim_methods[mid].name, name);
        if (cmp < 0) lo = mid + 1;
        else if (cmp > 0) hi = mid - 1;
        else {
            while (mid > 0 && strcmp(k_sim_methods[mid - 1].name, name) == 0) mid--;
            return &k_sim_methods[mid];
        }
    }
    return NULL;
}

static int l_ent_wrong_kind(lua_State *L)
{
    const char *mname = lua_tostring(L, lua_upvalueindex(1));
    const char *owner_label = lua_tostring(L, lua_upvalueindex(2));
    const char *actual_cls = lua_tostring(L, lua_upvalueindex(3));
    return luaL_error(L, "\"%s\" is %s %s call; this is %s %s",
                      mname ? mname : "?",
                      se_article(owner_label), owner_label ? owner_label : "entity",
                      se_article(actual_cls), actual_cls ? actual_cls : "idEntity");
}

static int l_ent_verified_stub(lua_State *L)
{
    df_sim_peer_t *peer = se_peer(L);
    const char *mname = lua_tostring(L, lua_upvalueindex(1));
    int realm = (int)lua_tointeger(L, lua_upvalueindex(2));
    int is_query = (int)lua_tointeger(L, lua_upvalueindex(3));
    if (realm == 0 && peer && peer->is_client && !is_query) {
        df_sim_record_authority_fault(peer, mname ? mname : "method", "Client called server-only method.");
        return luaL_error(L, "realm_refuse_client: %s", mname ? mname : "method");
    }
    if (is_query) lua_pushnil(L);
    else lua_pushboolean(L, 1);
    return 1;
}

static int l_ent_fallback_index(lua_State *L)
{
    df_sim_peer_t *peer = se_peer(L);
    if (lua_type(L, 2) != LUA_TSTRING) {
        lua_pushnil(L);
        return 1;
    }
    const char *mname = lua_tostring(L, 2);

    /* Determine handle kind strictly from _handle_kind or entity engine class (rawget avoids __index recursion). */
    int kind = -1;
    if (lua_istable(L, 1)) {
        lua_pushliteral(L, "_handle_kind");
        lua_rawget(L, 1);
        if (lua_isinteger(L, -1)) {
            kind = (int)lua_tointeger(L, -1);
        }
        lua_pop(L, 1);
    }
    if (kind < 0 || kind >= DF_SIM_KIND_COUNT) {
        df_sim_entity_t *e = se_check_ent(L, peer, 1);
        kind = se_class_to_kind(e ? e->cls : "idEntity");
    }

    const df_sim_method_row_t *row = se_find_method_for_kind(mname, kind);
    if (!row) {
        const df_sim_method_row_t *other = se_find_any_method(mname);
        if (other) {
            /* Exists on a different handle kind: raise real Snapmap+ wrong-kind Lua error. */
            lua_pushstring(L, mname);
            lua_pushstring(L, k_sim_kinds[other->kind].label);
            lua_pushstring(L, k_sim_kinds[kind].engine_class);
            lua_pushcclosure(L, l_ent_wrong_kind, 3);
            return 1;
        }
        /* Nonexistent method: return nil so Lua raises a runtime error instead of silently returning true. */
        lua_pushnil(L);
        return 1;
    }

    /* Check bespoke C method table for the resolved handle kind chain. */
    const char *tbl_name = "df_sim_entity_methods";
    if (kind == DF_SIM_KIND_PHYSICS_BODY) tbl_name = "df_sim_body_methods";
    else if (kind == DF_SIM_KIND_WEAPON || kind == DF_SIM_KIND_ITEM) tbl_name = "df_sim_weapon_methods";
    else if (kind == DF_SIM_KIND_PLAYER) tbl_name = "df_sim_player_methods";
    else if (kind == DF_SIM_KIND_AI) tbl_name = "df_sim_ai_methods";

    luaL_getmetatable(L, tbl_name);
    lua_pushvalue(L, 2);
    lua_rawget(L, -2);
    if (!lua_isnil(L, -1)) return 1;
    lua_pop(L, 2);

    /* Fall back to base entity methods for entity-derived kinds only. */
    if (k_sim_kinds[kind].is_entity && strcmp(tbl_name, "df_sim_entity_methods") != 0) {
        luaL_getmetatable(L, "df_sim_entity_methods");
        lua_pushvalue(L, 2);
        lua_rawget(L, -2);
        if (!lua_isnil(L, -1)) return 1;
        lua_pop(L, 2);
    }

    /* Valid Snapmap+ API method without bespoke sim state: typed realm-aware stub. */
    lua_pushstring(L, mname);
    lua_pushinteger(L, row->realm);
    lua_pushinteger(L, row->is_query);
    lua_pushcclosure(L, l_ent_verified_stub, 3);
    return 1;
}

static int l_ent_angles(lua_State *L)
{
    df_sim_peer_t *peer = se_peer(L);
    df_sim_entity_t *e = se_check_ent(L, peer, 1);
    lua_getglobal(L, "Angles");
    lua_pushnumber(L, e ? e->pitch : 0.0);
    lua_pushnumber(L, e ? e->yaw : 0.0);
    lua_pushnumber(L, 0.0);
    lua_call(L, 3, 1);
    return 1;
}

static int l_ent_axis(lua_State *L)
{
    lua_newtable(L);
    float f[3] = {1, 0, 0}, l[3] = {0, 1, 0}, u[3] = {0, 0, 1};
    se_push_vec3(L, f); lua_setfield(L, -2, "forward");
    se_push_vec3(L, l); lua_setfield(L, -2, "left");
    se_push_vec3(L, u); lua_setfield(L, -2, "up");
    return 1;
}

static int l_ent_bounds(lua_State *L)
{
    float lo[3] = {-32, -32, 0}, hi[3] = {32, 32, 96};
    se_push_vec3(L, lo);
    se_push_vec3(L, hi);
    return 2;
}

static int l_ent_skin(lua_State *L)
{
    df_sim_peer_t *peer = se_peer(L);
    df_sim_entity_t *e = se_check_ent(L, peer, 1);
    lua_pushstring(L, e ? e->skin : "default");
    return 1;
}

static int l_ent_set_skin(lua_State *L)
{
    df_sim_peer_t *peer = se_peer(L);
    df_sim_entity_t *e = se_check_ent(L, peer, 1);
    const char *sk = luaL_optstring(L, 2, "default");
    if (e) strncpy_s(e->skin, sizeof(e->skin), sk, _TRUNCATE);
    lua_pushboolean(L, 1);
    return 1;
}

int df_sim_peer_init(df_sim_peer_t *peer, int is_client, int coop_mode,
                     const char *mod_dir, const df_sim_rig_db_t *rigs,
                     df_sim_wire_ring_t *tx_ring, df_sim_shared_faults_t *faults)
{
    memset(peer, 0, sizeof(*peer));
    peer->is_client = is_client;
    peer->coop_mode = coop_mode;
    peer->local_slot = is_client ? 1 : 0;
    peer->now_s = 0.0;
    peer->dt_s = 1.0 / 60.0;
    peer->next_serial = 1;
    strncpy_s(peer->mod_dir, sizeof(peer->mod_dir), mod_dir ? mod_dir : "", _TRUNCATE);
    strncpy_s(peer->salt, sizeof(peer->salt), (rigs && rigs->salt[0]) ? rigs->salt : "dfsim001", _TRUNCATE);
    peer->rigs = rigs;
    peer->tx_ring = tx_ring;
    peer->faults = faults;

    lua_State *L = luaL_newstate();
    if (!L) return 0;
    peer->L = L;

    luaL_requiref(L, LUA_GNAME, luaopen_base, 1); lua_pop(L, 1);
    luaL_requiref(L, LUA_TABLIBNAME, luaopen_table, 1); lua_pop(L, 1);
    luaL_requiref(L, LUA_STRLIBNAME, luaopen_string, 1); lua_pop(L, 1);
    luaL_requiref(L, LUA_MATHLIBNAME, luaopen_math, 1); lua_pop(L, 1);
    luaL_requiref(L, LUA_UTF8LIBNAME, luaopen_utf8, 1); lua_pop(L, 1);
    luaL_requiref(L, LUA_COLIBNAME, luaopen_coroutine, 1); lua_pop(L, 1);

    lua_pushlightuserdata(L, peer);
    lua_setfield(L, LUA_REGISTRYINDEX, SIM_PEER_REG_KEY);

    /* _LOADED registry table for custom require */
    lua_newtable(L);
    lua_setfield(L, LUA_REGISTRYINDEX, LUA_LOADED_TABLE);

    if (luaL_dostring(L, k_sim_bootstrap_lua) != LUA_OK) {
        lua_close(L);
        peer->L = NULL;
        return 0;
    }

    /* Override require */
    lua_pushcfunction(L, l_custom_require);
    lua_setglobal(L, "require");

    /* Kind-scoped C method tables (checked strictly against sim_api_tables.h). */
    static const luaL_Reg entity_methods[] = {
        { "position", l_ent_position },
        { "set_position", l_ent_set_position },
        { "velocity", l_ent_velocity_get },
        { "set_velocity", l_ent_velocity_set },
        { "angles", l_ent_angles },
        { "set_angles", l_ent_set_angles },
        { "yaw", l_ent_yaw_get },
        { "set_yaw", l_ent_yaw_set },
        { "axis", l_ent_axis },
        { "bounds", l_ent_bounds },
        { "distance", l_ent_distance },
        { "health", l_ent_health },
        { "max_health", l_ent_max_health },
        { "set_health", l_ent_set_health },
        { "health_fraction", l_ent_health_fraction },
        { "alive", l_ent_alive },
        { "exists", l_ent_exists },
        { "remove", l_ent_remove },
        { "definition", l_ent_definition },
        { "class", l_ent_class },
        { "is_player", l_ent_is_player },
        { "is_projectile", l_ent_is_projectile },
        { "is_solid", l_ent_is_solid },
        { "set_solid", l_ent_set_solid },
        { "team", l_ent_team_get },
        { "set_team", l_ent_team_set },
        { "body_count", l_ent_body_count },
        { "physics_body", l_ent_physics_body },
        { "mass", l_ent_mass_get },
        { "set_mass", l_ent_mass_set },
        { "friction", l_ent_friction_get },
        { "set_friction", l_ent_friction_set },
        { "bounce", l_ent_bounce_get },
        { "set_bounce", l_ent_bounce_set },
        { "spawn_id", l_ent_spawn_id },
        { "data", l_ent_data },
        { "damage", l_ent_damage },
        { "force_animation", l_ent_force_animation },
        { "animation_state", l_ent_force_animation },
        { "current_animation", l_ent_current_animation },
        { "animation_event", l_ent_animation_event },
        { "set", l_ent_set_field },
        { "get", l_ent_get_field },
        { "tag", l_ent_tag },
        { "tag_frame", l_ent_tag },
        { "net_var", l_ent_net_var },
        { "set_net_var", l_ent_set_net_var },
        { NULL, NULL }
    };
    static const luaL_Reg ai_methods[] = {
        { "eye_position", l_ent_eye_position },
        { "enemy", l_ent_enemy },
        { "set_enemy", l_ent_set_enemy },
        { "move_to", l_ent_move_to },
        { "move_to_entity", l_ent_move_to },
        { "pursue", l_ent_move_to },
        { "reclaim", l_ent_reclaim },
        { "hold", l_ent_hold },
        { "held", l_ent_held },
        { "release", l_ent_release },
        { "pull_trigger", l_ent_pull_trigger },
        { "release_trigger", l_ent_release_trigger },
        { "trigger_pulled", l_ent_trigger_pulled },
        { "equip", l_ent_equip },
        { "fire", l_ent_fire },
        { "is_on_ground", l_ent_is_on_ground },
        { "force_animation_via", l_ent_force_animation },
        { NULL, NULL }
    };
    static const luaL_Reg player_methods[] = {
        { "slot", l_ent_slot },
        { "view_angles", l_ent_angles },
        { "set_view_angles", l_ent_set_angles },
        { "gravity", l_ent_gravity_get },
        { "set_gravity", l_ent_gravity_set },
        { "move_type", l_ent_move_type_get },
        { "set_move_type", l_ent_move_type_set },
        { "is_on_ground", l_ent_is_on_ground },
        { "hands_play_action", l_ent_hands_play_action },
        { "hands_state", l_ent_hands_state },
        { "give_weapon", l_ent_give_weapon },
        { "weapon", l_ent_weapon_handle },
        { "active_weapon", l_ent_active_weapon },
        { "weapon_magazine", l_ent_weapon_magazine },
        { "weapon_ammo", l_ent_clip_ammo },
        { "set_weapon_ammo", l_ent_set_ammo },
        { "weapon_fire_mode", l_wpn_fire_mode_get },
        { "set_weapon_fire_mode", l_wpn_fire_mode_set },
        { "weapon_mod", l_wpn_mod_get },
        { "set_weapon_mod", l_wpn_mod_set },
        { "weapon_charge", l_wpn_charge_get },
        { "set_weapon_charge", l_wpn_charge_set },
        { "weapon_can_fire", l_wpn_can_fire },
        { "discharge_weapon_charge", l_wpn_discharge },
        { "hud_element", l_ent_hud_element_handle },
        { "skin", l_ent_skin },
        { "set_skin", l_ent_set_skin },
        { "respawn", l_player_respawn },
        { NULL, NULL }
    };
    static const luaL_Reg body_methods[] = {
        { "body_index", l_body_index },
        { "body_name", l_body_name },
        { "owner", l_handle_owner },
        { "position", l_ent_position },
        { "set_position", l_ent_set_position },
        { "velocity", l_ent_velocity_get },
        { "set_velocity", l_ent_velocity_set },
        { "angular_velocity", l_ent_ang_vel_get },
        { "set_angular_velocity", l_ent_ang_vel_set },
        { "angles", l_ent_angles },
        { "set_angles", l_ent_set_angles },
        { "mass", l_ent_mass_get },
        { "set_mass", l_ent_mass_set },
        { "friction", l_ent_friction_get },
        { "set_friction", l_ent_friction_set },
        { "bounce", l_ent_bounce_get },
        { "set_bounce", l_ent_bounce_set },
        { "is_on_ground", l_ent_is_on_ground },
        { "exists", l_ent_exists },
        { "class", l_ent_class },
        { "get", l_ent_get_field },
        { "set", l_ent_set_field },
        { NULL, NULL }
    };
    static const luaL_Reg weapon_methods[] = {
        { "owner", l_handle_owner },
        { "weapon_fire_mode", l_wpn_fire_mode_get },
        { "set_weapon_fire_mode", l_wpn_fire_mode_set },
        { "weapon_mod", l_wpn_mod_get },
        { "set_weapon_mod", l_wpn_mod_set },
        { "weapon_charge", l_wpn_charge_get },
        { "set_weapon_charge", l_wpn_charge_set },
        { "weapon_can_fire", l_wpn_can_fire },
        { "discharge_weapon_charge", l_wpn_discharge },
        { "exists", l_ent_exists },
        { "class", l_ent_class },
        { "get", l_ent_get_field },
        { "set", l_ent_set_field },
        { NULL, NULL }
    };
    luaL_newmetatable(L, "df_sim_entity_methods"); luaL_setfuncs(L, entity_methods, 0); lua_pop(L, 1);
    luaL_newmetatable(L, "df_sim_ai_methods");     luaL_setfuncs(L, ai_methods, 0);     lua_pop(L, 1);
    luaL_newmetatable(L, "df_sim_player_methods"); luaL_setfuncs(L, player_methods, 0); lua_pop(L, 1);
    luaL_newmetatable(L, "df_sim_body_methods");   luaL_setfuncs(L, body_methods, 0);   lua_pop(L, 1);
    luaL_newmetatable(L, "df_sim_weapon_methods"); luaL_setfuncs(L, weapon_methods, 0); lua_pop(L, 1);

    luaL_newmetatable(L, "df_sim_entity_mt");
    lua_pushcfunction(L, l_ent_fallback_index);
    lua_setfield(L, -2, "__index");
    lua_pop(L, 1);

    /* on.* dynamic hook table */
    lua_newtable(L);
    lua_newtable(L);
    lua_pushcfunction(L, l_on_index);
    lua_setfield(L, -2, "__index");
    lua_setmetatable(L, -2);
    lua_setglobal(L, "on");

    /* game.* */
    lua_newtable(L);
    lua_pushcfunction(L, l_game_now); lua_setfield(L, -2, "real_time");
    lua_pushcfunction(L, l_game_dt); lua_setfield(L, -2, "frame_time");
    lua_pushcfunction(L, l_game_frame); lua_setfield(L, -2, "frame");
    lua_pushcfunction(L, l_game_difficulty); lua_setfield(L, -2, "difficulty");
    lua_pushcfunction(L, l_game_set_server_only); lua_setfield(L, -2, "set_time_scale");
    lua_pushcfunction(L, l_game_set_server_only); lua_setfield(L, -2, "set_paused");
    lua_pushcfunction(L, l_game_set_server_only); lua_setfield(L, -2, "set_state");
    lua_pushcfunction(L, l_game_set_server_only); lua_setfield(L, -2, "set_team_score");
    lua_setglobal(L, "game");

    lua_pushcfunction(L, l_game_now); lua_setglobal(L, "now");
    lua_pushcfunction(L, l_game_now); lua_setglobal(L, "clock");
    lua_pushcfunction(L, l_timer_after); lua_setglobal(L, "after");
    lua_pushcfunction(L, l_timer_every); lua_setglobal(L, "every");

    /* entity.* */
    lua_newtable(L);
    lua_pushcfunction(L, l_entity_spawn); lua_setfield(L, -2, "spawn");
    lua_pushcfunction(L, l_entity_spawn_fx); lua_setfield(L, -2, "spawn_fx");
    lua_pushcfunction(L, l_entity_destroy); lua_setfield(L, -2, "destroy");
    lua_pushcfunction(L, l_entity_all); lua_setfield(L, -2, "all");
    lua_pushcfunction(L, l_player_all); lua_setfield(L, -2, "players");
    lua_pushcfunction(L, l_player_local); lua_setfield(L, -2, "local_player");
    lua_setglobal(L, "entity");

    /* player.* */
    lua_newtable(L);
    lua_pushcfunction(L, l_player_all); lua_setfield(L, -2, "all");
    lua_pushcfunction(L, l_player_get); lua_setfield(L, -2, "get");
    lua_pushcfunction(L, l_player_local); lua_setfield(L, -2, "local_player");
    lua_pushcfunction(L, l_ent_give_weapon); lua_setfield(L, -2, "give_weapon");
    lua_pushcfunction(L, l_player_set_no_target); lua_setfield(L, -2, "set_no_target");
    lua_pushcfunction(L, l_player_respawn); lua_setfield(L, -2, "respawn");
    lua_setglobal(L, "player");

    /* ai.* */
    lua_newtable(L);
    static const char *const ai_ops[] = { "spawn", "kill", "set_enemy", "command", "move_to", "set_goal", "damage" };
    for (size_t i = 0; i < sizeof(ai_ops) / sizeof(ai_ops[0]); i++) {
        char full_op[32];
        snprintf(full_op, sizeof(full_op), "ai.%s", ai_ops[i]);
        lua_pushstring(L, full_op);
        lua_pushcclosure(L, l_ai_server_mutator, 1);
        lua_setfield(L, -2, ai_ops[i]);
    }
    lua_pushcfunction(L, l_cancel_handle_noop); lua_setfield(L, -2, "destructible");
    lua_setglobal(L, "ai");

    /* weapon.* */
    lua_newtable(L);
    lua_pushcfunction(L, l_ent_equip); lua_setfield(L, -2, "equip");
    lua_pushcfunction(L, l_weapon_equip_ready); lua_setfield(L, -2, "equip_ready");
    lua_pushcfunction(L, l_weapon_fire); lua_setfield(L, -2, "fire");
    lua_pushcfunction(L, l_ent_fire); lua_setfield(L, -2, "fire_projectile");
    lua_pushcfunction(L, l_weapon_fire); lua_setfield(L, -2, "hitscan");
    lua_pushcfunction(L, l_weapon_set_ammo_pair); lua_setfield(L, -2, "set_ammo");
    lua_pushcfunction(L, l_cancel_handle_noop); lua_setfield(L, -2, "register");
    lua_pushcfunction(L, l_cancel_handle_noop); lua_setfield(L, -2, "set_weapon_spread_response");
    lua_pushcfunction(L, l_cancel_handle_noop); lua_setfield(L, -2, "set_first_person_weapon_tracers");
    lua_setglobal(L, "weapon");

    /* console.* */
    lua_newtable(L);
    lua_pushcfunction(L, l_console_set); lua_setfield(L, -2, "set");
    lua_pushcfunction(L, l_cancel_handle_noop); lua_setfield(L, -2, "get");
    lua_pushcfunction(L, l_cancel_handle_noop); lua_setfield(L, -2, "command");
    lua_pushcfunction(L, l_cancel_handle_noop); lua_setfield(L, -2, "variable");
    lua_setglobal(L, "console");

    /* net.* */
    lua_newtable(L);
    lua_pushcfunction(L, l_net_is_host); lua_setfield(L, -2, "is_host");
    lua_pushcfunction(L, l_net_is_host); lua_setfield(L, -2, "is_admin");
    lua_pushcfunction(L, l_net_is_client); lua_setfield(L, -2, "is_client");
    lua_pushcfunction(L, l_net_is_mp); lua_setfield(L, -2, "is_multiplayer");
    lua_pushcfunction(L, l_net_realm); lua_setfield(L, -2, "realm");
    lua_pushcfunction(L, l_net_peer_count); lua_setfield(L, -2, "peer_count");
    lua_pushcfunction(L, l_net_local_peer); lua_setfield(L, -2, "local_peer");
    lua_pushcfunction(L, l_net_player_peer); lua_setfield(L, -2, "player_peer");
    lua_pushcfunction(L, l_net_on); lua_setfield(L, -2, "on");
    lua_pushcfunction(L, l_net_send); lua_setfield(L, -2, "send");
    lua_pushcfunction(L, l_net_send_reliable); lua_setfield(L, -2, "send_reliable");
    lua_pushcfunction(L, l_net_send_all); lua_setfield(L, -2, "send_all");
    lua_pushcfunction(L, l_net_send_all); lua_setfield(L, -2, "broadcast");
    lua_pushcfunction(L, l_net_send_host); lua_setfield(L, -2, "send_host");
    lua_pushcfunction(L, l_net_var); lua_setfield(L, -2, "var");
    lua_pushcfunction(L, l_net_var); lua_setfield(L, -2, "get_var");
    lua_pushcfunction(L, l_net_set_var); lua_setfield(L, -2, "set_var");
    lua_pushcfunction(L, l_net_on_var); lua_setfield(L, -2, "on_var");
    lua_pushcfunction(L, l_cancel_handle_noop); lua_setfield(L, -2, "show_message");
    lua_setglobal(L, "net");

    /* Spawn default players (slot 0, and slot 1 if coop_mode). */
    float p0_pos[3] = { 350.0f, 0.0f, 0.0f };
    df_sim_entity_t *p0 = df_sim_peer_spawn_entity(peer, "player", "idPlayer", 1, 0, 1,
                                                   DF_SIM_SPAWNID_BASE | 1u, p0_pos);
    peer->player_ent_ids[0] = p0 ? p0->id : 0;
    if (coop_mode) {
        float p1_pos[3] = { 650.0f, 0.0f, 0.0f };
        df_sim_entity_t *p1 = df_sim_peer_spawn_entity(peer, "player", "idPlayer", 1, 1, 1,
                                                       DF_SIM_SPAWNID_BASE | 2u, p1_pos);
        peer->player_ent_ids[1] = p1 ? p1->id : 0;
        peer->next_serial = 3;
    } else {
        peer->next_serial = 2;
    }

    return 1;
}

void df_sim_peer_free(df_sim_peer_t *peer)
{
    if (!peer) return;
    if (peer->L) {
        lua_close(peer->L);
        peer->L = NULL;
    }
}

int df_sim_peer_load_script(df_sim_peer_t *peer, const char *full_path, const char *rel_path)
{
    if (!peer || !peer->L || !full_path) return 0;
    FILE *fp = NULL;
    if (fopen_s(&fp, full_path, "rb") != 0 || !fp) return 0;
    fseek(fp, 0, SEEK_END);
    long sz = ftell(fp);
    fseek(fp, 0, SEEK_SET);
    if (sz < 0 || sz > 8 * 1024 * 1024) { fclose(fp); return 0; }
    char *buf = (char *)malloc((size_t)sz + 1);
    if (!buf) { fclose(fp); return 0; }
    size_t got = sz > 0 ? fread(buf, 1, (size_t)sz, fp) : 0;
    fclose(fp);

    /* Strip UTF-8 BOM if present */
    const char *src = buf;
    size_t slen = got;
    if (slen >= 3 && (unsigned char)src[0] == 0xEF && (unsigned char)src[1] == 0xBB && (unsigned char)src[2] == 0xBF) {
        src += 3;
        slen -= 3;
    }

    char chunk_name[512];
    snprintf(chunk_name, sizeof(chunk_name), "@%s", rel_path ? rel_path : full_path);
    lua_State *L = peer->L;
    lua_sethook(L, se_watchdog_hook, LUA_MASKCOUNT, 500000);
    int rc = luaL_loadbufferx(L, src, slen, chunk_name, "t");
    free(buf);
    if (rc != LUA_OK) {
        const char *err = lua_tostring(L, -1);
        peer->faults->runtime_errors++;
        df_diag_add(peer->faults->diags, 5, DF_SEV_ERROR, "L5_LUA_LOAD_ERROR",
                    rel_path ? rel_path : full_path, 0, err ? err : "Lua compile failure");
        lua_pop(L, 1);
        lua_sethook(L, NULL, 0, 0);
        return 0;
    }
    if (lua_pcall(L, 0, 0, 0) != LUA_OK) {
        const char *err = lua_tostring(L, -1);
        peer->faults->runtime_errors++;
        df_diag_add(peer->faults->diags, 5, DF_SEV_ERROR, "L5_LUA_RUNTIME_ERROR",
                    rel_path ? rel_path : full_path, 0, err ? err : "Lua top-level execution error");
        lua_pop(L, 1);
        lua_sethook(L, NULL, 0, 0);
        return 0;
    }
    lua_sethook(L, NULL, 0, 0);
    return 1;
}

void df_sim_peer_dispatch(df_sim_peer_t *peer, const char *hook_name, const char *key,
                          const char *selector, int subject_ent_id, int arg2_ent_id, double num_arg)
{
    if (!peer || !peer->L || !hook_name) return;
    /* Server-only lifecycle/entity hooks do not fire on Client VM unless shared/client hooks. */
    if (peer->is_client) {
        if (strcmp(hook_name, "damage") == 0 || strcmp(hook_name, "before_damage") == 0 ||
            strcmp(hook_name, "after_damage") == 0 || strcmp(hook_name, "pain") == 0 ||
            strcmp(hook_name, "death") == 0 || strcmp(hook_name, "spawn") == 0 ||
            strcmp(hook_name, "think") == 0) {
            return;
        }
    }

    lua_State *L = peer->L;
    int snap_count = peer->hook_count;
    for (int i = 0; i < snap_count; i++) {
        df_sim_hook_t *h = &peer->hooks[i];
        if (!h->active || strcmp(h->hook, hook_name) != 0) continue;
        if (key && key[0] && h->key[0] && strcmp(h->key, key) != 0) {
            /* For keyed hooks like on.tick("my_tick", fn), h->key is registration label, not entity def! */
            if (strcmp(hook_name, "spawn") == 0 || strcmp(hook_name, "think") == 0 ||
                strcmp(hook_name, "damage") == 0 || strcmp(hook_name, "pain") == 0 ||
                strcmp(hook_name, "death") == 0 || strcmp(hook_name, "remove") == 0 ||
                strcmp(hook_name, "frame_event") == 0) {
                continue;
            }
        }
        if (selector && selector[0] && h->selector[0] && strcmp(h->selector, selector) != 0) continue;

        lua_rawgeti(L, LUA_REGISTRYINDEX, h->fn_ref);
        int nargs = 0;
        if (strcmp(hook_name, "tick") == 0 || strcmp(hook_name, "pre_tick") == 0) {
            lua_pushnumber(L, num_arg);
            lua_pushnumber(L, peer->now_s);
            nargs = 2;
        } else if (subject_ent_id > 0) {
            df_sim_push_entity(L, peer, subject_ent_id);
            nargs = 1;
            if (strcmp(hook_name, "frame_event") == 0 && selector && selector[0]) {
                lua_pushstring(L, selector);
                nargs = 2;
            } else if (arg2_ent_id > 0) {
                df_sim_push_entity(L, peer, arg2_ent_id);
                nargs = 2;
            } else if (strcmp(hook_name, "player_spawn") == 0) {
                lua_newtable(L);
                lua_pushboolean(L, 1); lua_setfield(L, -2, "first");
                nargs = 2;
            }
        }

        lua_sethook(L, se_watchdog_hook, LUA_MASKCOUNT, 250000);
        if (lua_pcall(L, nargs, 0, 0) != LUA_OK) {
            const char *err = lua_tostring(L, -1);
            /* Avoid double-counting errors already recorded by realm_refuse_client */
            if (!err || strstr(err, "realm_refuse_client") == NULL) {
                peer->faults->runtime_errors++;
                df_diag_add(peer->faults->diags, peer->is_client ? 6 : 5, DF_SEV_ERROR,
                            "L5_LUA_CALLBACK_ERROR", peer->faults->mod_dir, 0,
                            err ? err : "Lua hook callback error");
            }
            lua_pop(L, 1);
        }
        lua_sethook(L, NULL, 0, 0);
    }
}

void df_sim_peer_step_entities_and_timers(df_sim_peer_t *peer, double dt)
{
    if (!peer || !peer->L) return;
    peer->dt_s = dt;
    peer->now_s += dt;
    peer->frame++;

    /* 1. Advance equip-blend readiness and skeletal clip frame events! */
    for (int i = 0; i < peer->ent_count; i++) {
        df_sim_entity_t *e = &peer->ents[i];
        if (e->removed || !e->alive) continue;
        if (!e->aim_blend_complete && peer->now_s >= e->equip_ready_t) {
            e->aim_blend_complete = 1;
        }
        if (e->is_player) {
            sh_cheat_keep_frame(&e->cheat_keep, e, e->spawn_count, &e->cheat_flags, &e->noclip_byte);
        }
        /* Advance kinematic AI pursuit toward goal_pos */
        if (e->has_goal && !e->is_player && !e->staggered) {
            float dx = e->goal_pos[0] - e->pos[0];
            float dy = e->goal_pos[1] - e->pos[1];
            float dz = e->goal_pos[2] - e->pos[2];
            float dist = sqrtf(dx * dx + dy * dy + dz * dz);
            float spd = (e->move_speed > 1.0f) ? e->move_speed : 150.0f;
            float step = spd * (float)dt;
            if (dist <= step || dist < 4.0f) {
                e->pos[0] = e->goal_pos[0];
                e->pos[1] = e->goal_pos[1];
                e->pos[2] = e->goal_pos[2];
                e->has_goal = 0;
                strncpy_s(e->current_anim, sizeof(e->current_anim), "idle", _TRUNCATE);
            } else {
                float inv = 1.0f / dist;
                e->pos[0] += dx * inv * step;
                e->pos[1] += dy * inv * step;
                e->pos[2] += dz * inv * step;
                e->yaw = atan2f(dy, dx) * (180.0f / 3.14159265f);
            }
        }
        if (e->stagger_ratio > 0.0f && !e->is_player && e->max_hp > 0.0f &&
            (e->hp / e->max_hp) <= e->stagger_ratio && !e->staggered) {
            e->staggered = 1;
            strncpy_s(e->current_anim, sizeof(e->current_anim), "stagger_loop", _TRUNCATE);
        }
        if (peer->rigs && e->current_anim[0]) {
            const df_sim_clip_t *clip = df_sim_rigs_find_clip(peer->rigs, e->current_anim);
            if (clip && clip->event_count > 0 && clip->fps > 0) {
                int cur_frame = (int)((peer->now_s - e->anim_start_t) * (double)clip->fps);
                if (cur_frame >= clip->num_frames) cur_frame = clip->num_frames - 1;
                if (cur_frame > e->last_dispatched_frame) {
                    for (int ev = 0; ev < clip->event_count; ev++) {
                        int f = clip->events[ev].frame;
                        if (f > e->last_dispatched_frame && f <= cur_frame) {
                            const char *cmd = clip->events[ev].cmd;
                            const char *arg = clip->events[ev].arg[0] ? clip->events[ev].arg : cmd;
                            df_sim_peer_dispatch(peer, "frame_event", e->def, arg, e->id, 0, 0.0);
                            if (cmd[0] && strcmp(cmd, arg) != 0) {
                                /* Also dispatch handlers keyed by frame-event command (e.g. on.anim_event("ae_sound", fn))
                                 * passing the event argument ("SND_FIRE") via temporary key/selector convention. */
                                lua_State *L = peer->L;
                                int snap_count = peer->hook_count;
                                for (int hi = 0; hi < snap_count; hi++) {
                                    df_sim_hook_t *h = &peer->hooks[hi];
                                    if (!h->active || strcmp(h->hook, "frame_event") != 0) continue;
                                    if (strcmp(h->selector, cmd) != 0) continue;
                                    lua_rawgeti(L, LUA_REGISTRYINDEX, h->fn_ref);
                                    df_sim_push_entity(L, peer, e->id);
                                    lua_pushstring(L, arg);
                                    if (lua_pcall(L, 2, 0, 0) != LUA_OK) lua_pop(L, 1);
                                }
                            }
                        }
                    }
                    e->last_dispatched_frame = cur_frame;
                }
            }
        }
        if (!peer->is_client && !e->is_player && strcmp(e->cls, "idAI2") == 0) {
            df_sim_peer_dispatch(peer, "think", e->def, NULL, e->id, 0, dt);
        }
    }

    /* 2. Fire due timers */
    int tcount = peer->timer_count;
    for (int i = 0; i < tcount; i++) {
        df_sim_timer_t *tm = &peer->timers[i];
        if (!tm->active || peer->now_s + 1e-9 < tm->fire_at) continue;
        if (tm->interval > 0.0) tm->fire_at = peer->now_s + tm->interval;
        else tm->active = 0;

        lua_rawgeti(peer->L, LUA_REGISTRYINDEX, tm->fn_ref);
        lua_sethook(peer->L, se_watchdog_hook, LUA_MASKCOUNT, 250000);
        if (lua_pcall(peer->L, 0, 0, 0) != LUA_OK) {
            const char *err = lua_tostring(peer->L, -1);
            if (!err || strstr(err, "realm_refuse_client") == NULL) {
                peer->faults->runtime_errors++;
                df_diag_add(peer->faults->diags, peer->is_client ? 6 : 5, DF_SEV_ERROR,
                            "L5_LUA_TIMER_ERROR", peer->faults->mod_dir, 0,
                            err ? err : "Lua timer callback error");
            }
            lua_pop(peer->L, 1);
        }
        lua_sethook(peer->L, NULL, 0, 0);
    }
}

void df_sim_peer_deliver_wire_packet(df_sim_peer_t *receiver, const df_sim_wire_pkt_t *pkt)
{
    if (!receiver || !receiver->L || !pkt || !pkt->occupied) return;
    lua_State *L = receiver->L;
    int base_top = lua_gettop(L);

    if (pkt->op == 2) {
        /* Shared net.set_var replication from Host -> Client */
        int nargs = 0;
        if (df_sim_wire_decode_lua_args(receiver, L, pkt->payload, pkt->byte_len, &nargs) && nargs >= 1) {
            se_apply_shared_var(receiver, pkt->channel, base_top + 1);
        }
        lua_settop(L, base_top);
        return;
    }
    if (pkt->op == 4) {
        /* Entity net_var replication from Host -> Client */
        df_sim_entity_t *e = df_sim_peer_find_by_sid(receiver, pkt->entity_sid);
        int nargs = 0;
        if (e && df_sim_wire_decode_lua_args(receiver, L, pkt->payload, pkt->byte_len, &nargs) && nargs >= 1) {
            int v_idx = base_top + 1;
            df_sim_kv_t *kv = NULL;
            for (int i = 0; i < e->net_var_count; i++) {
                if (strcmp(e->net_vars[i].key, pkt->channel) == 0) { kv = &e->net_vars[i]; break; }
            }
            if (!kv && e->net_var_count < 16) {
                kv = &e->net_vars[e->net_var_count++];
                memset(kv, 0, sizeof(*kv));
                strncpy_s(kv->key, sizeof(kv->key), pkt->channel, _TRUNCATE);
            }
            if (kv) {
                kv->type = lua_type(L, v_idx);
                kv->is_int = lua_isinteger(L, v_idx);
                if (kv->type == LUA_TBOOLEAN) kv->ival = lua_toboolean(L, v_idx);
                else if (kv->type == LUA_TNUMBER) {
                    if (kv->is_int) kv->ival = lua_tointeger(L, v_idx);
                    else kv->nval = lua_tonumber(L, v_idx);
                } else if (kv->type == LUA_TSTRING) {
                    strncpy_s(kv->sval, sizeof(kv->sval), lua_tostring(L, v_idx), _TRUNCATE);
                }
            }
        }
        lua_settop(L, base_top);
        return;
    }

    /* Channel message (op == 1 / 7): deliver to net.on(channel, fn) listeners! */
    int lcount = receiver->listener_count;
    for (int i = 0; i < lcount; i++) {
        df_sim_net_listener_t *ls = &receiver->listeners[i];
        if (!ls->active || strcmp(ls->channel, pkt->channel) != 0) continue;
        lua_rawgeti(L, LUA_REGISTRYINDEX, ls->fn_ref);
        lua_pushinteger(L, pkt->from_peer);
        int nargs = 0;
        if (!df_sim_wire_decode_lua_args(receiver, L, pkt->payload, pkt->byte_len, &nargs)) {
            lua_settop(L, base_top);
            continue;
        }
        lua_pushstring(L, pkt->channel);
        lua_sethook(L, se_watchdog_hook, LUA_MASKCOUNT, 250000);
        if (lua_pcall(L, 1 + nargs + 1, 0, 0) != LUA_OK) {
            const char *err = lua_tostring(L, -1);
            if (!err || strstr(err, "realm_refuse_client") == NULL) {
                receiver->faults->desync_faults++;
                df_diag_add(receiver->faults->diags, 6, DF_SEV_ERROR, "L6_WIRE_HANDLER_FAULT",
                            receiver->faults->mod_dir, 0,
                            err ? err : "Co-op net.on handler faulted under wire delivery");
            }
            lua_pop(L, 1);
        }
        lua_sethook(L, NULL, 0, 0);
        lua_settop(L, base_top);
    }
}
