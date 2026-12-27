/* sim_wire.c -- Simulated DOOM 2016 opcode 0x32 (SH\x01) co-op wire ring buffer:
 * 1,100-byte max frame size, 24-bit networked spawnId checks, deterministic PRNG
 * packet_loss_pct drop, and reorder_pct out-of-order shuffle.
 */
#include "sim_internal.h"

#include <math.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

void df_sim_wire_init(df_sim_wire_ring_t *ring, uint32_t seed, int loss_pct, int reorder_pct)
{
    if (!ring) return;
    memset(ring, 0, sizeof(*ring));
    ring->prng_state = seed ? seed : 0xDF201699u;
    ring->loss_pct = loss_pct < 0 ? 0 : (loss_pct > 100 ? 100 : loss_pct);
    ring->reorder_pct = reorder_pct < 0 ? 0 : (reorder_pct > 100 ? 100 : reorder_pct);
}

uint32_t df_sim_wire_rand(df_sim_wire_ring_t *ring)
{
    uint32_t x = ring->prng_state ? ring->prng_state : 0x9E3779B9u;
    x ^= x << 13;
    x ^= x >> 17;
    x ^= x << 5;
    ring->prng_state = x;
    return x;
}

static int sw_append(unsigned char *dst, size_t cap, size_t *pos, const void *src, size_t len)
{
    if (*pos + len > cap) return 0;
    if (len) memcpy(dst + *pos, src, len);
    *pos += len;
    return 1;
}

static int sw_encode_val(df_sim_peer_t *sender, lua_State *L, int idx, int depth,
                         unsigned char *dst, size_t cap, size_t *pos)
{
    if (depth > 4) {
        df_sim_record_authority_fault(sender, "net.send", "Wire payload table nesting exceeds maximum depth 4.");
        return 0;
    }
    int abs_idx = lua_absindex(L, idx);
    int t = lua_type(L, abs_idx);
    if (t == LUA_TNIL || t == LUA_TNONE) {
        uint8_t tag = 0;
        return sw_append(dst, cap, pos, &tag, 1);
    }
    if (t == LUA_TBOOLEAN) {
        uint8_t tag = lua_toboolean(L, abs_idx) ? 2 : 1;
        return sw_append(dst, cap, pos, &tag, 1);
    }
    if (t == LUA_TNUMBER) {
        if (lua_isinteger(L, abs_idx)) {
            uint8_t tag = 7;
            int64_t v = (int64_t)lua_tointeger(L, abs_idx);
            return sw_append(dst, cap, pos, &tag, 1) && sw_append(dst, cap, pos, &v, sizeof(v));
        } else {
            uint8_t tag = 3;
            double v = (double)lua_tonumber(L, abs_idx);
            if (!isfinite(v)) v = 0.0;
            return sw_append(dst, cap, pos, &tag, 1) && sw_append(dst, cap, pos, &v, sizeof(v));
        }
    }
    if (t == LUA_TSTRING) {
        size_t slen = 0;
        const char *s = lua_tolstring(L, abs_idx, &slen);
        if (slen > 512) {
            if (sender && sender->faults) {
                sender->faults->desync_faults++;
                df_diag_add(sender->faults->diags, 6, DF_SEV_ERROR,
                            slen > DF_SIM_WIRE_MAX_MSG ? "L6_WIRE_MSG_OVERFLOW" : "L6_WIRE_STRING_TOO_LONG",
                            sender->faults->mod_dir, 0,
                            "Wire string payload exceeds SH\\x01 0x32 message limit (512 B string / 1,100 B packet).");
            }
            return 0;
        }
        uint8_t tag = 4;
        uint16_t ulen = (uint16_t)slen;
        return sw_append(dst, cap, pos, &tag, 1) &&
               sw_append(dst, cap, pos, &ulen, sizeof(ulen)) &&
               sw_append(dst, cap, pos, s, slen);
    }
    if (t == LUA_TTABLE) {
        /* Check if entity wrapper table (_ent_id). */
        lua_getfield(L, abs_idx, "_ent_id");
        if (lua_isinteger(L, -1)) {
            int ent_id = (int)lua_tointeger(L, -1);
            lua_pop(L, 1);
            df_sim_entity_t *ent = df_sim_peer_find_by_id(sender, ent_id);
            if (!ent || ent->removed) {
                uint8_t tag = 0;
                return sw_append(dst, cap, pos, &tag, 1);
            }
            if (!ent->serialized || ent->sid < DF_SIM_SPAWNID_BASE ||
                (ent->sid & DF_SIM_SPAWNID_MASK) == 0x00fffffeu) {
                if (sender && sender->faults) {
                    sender->faults->desync_faults++;
                    df_diag_add(sender->faults->diags, 6, DF_SEV_ERROR, "L6_WIRE_UNSERIALIZED_ENTITY",
                                sender->faults->mod_dir, 0,
                                "Attempted to serialize local-only / ESS_NEVER_SEND entity across 0x32 co-op wire.");
                }
                return 0;
            }
            uint8_t tag = 8;
            uint32_t low24 = ent->sid & DF_SIM_SPAWNID_MASK;
            return sw_append(dst, cap, pos, &tag, 1) && sw_append(dst, cap, pos, &low24, sizeof(low24));
        }
        lua_pop(L, 1);

        /* Check if Vec3 ({x, y, z} numbers). */
        lua_getfield(L, abs_idx, "x");
        lua_getfield(L, abs_idx, "y");
        lua_getfield(L, abs_idx, "z");
        if (lua_isnumber(L, -3) && lua_isnumber(L, -2) && lua_isnumber(L, -1)) {
            float xyz[3] = {
                (float)lua_tonumber(L, -3),
                (float)lua_tonumber(L, -2),
                (float)lua_tonumber(L, -1)
            };
            lua_pop(L, 3);
            /* Verify no other non-xyz fields before treating as pure Vec3 */
            int extra_keys = 0;
            lua_pushnil(L);
            while (lua_next(L, abs_idx) != 0) {
                lua_pop(L, 1);
                if (lua_type(L, -1) == LUA_TSTRING) {
                    const char *k = lua_tostring(L, -1);
                    if (strcmp(k, "x") != 0 && strcmp(k, "y") != 0 && strcmp(k, "z") != 0) {
                        extra_keys = 1;
                    }
                } else {
                    extra_keys = 1;
                }
            }
            if (!extra_keys) {
                uint8_t tag = 5;
                return sw_append(dst, cap, pos, &tag, 1) && sw_append(dst, cap, pos, xyz, sizeof(xyz));
            }
        } else {
            lua_pop(L, 3);
        }

        /* Generic table */
        uint8_t tag = 6;
        if (!sw_append(dst, cap, pos, &tag, 1)) return 0;
        size_t count_pos = *pos;
        uint16_t count = 0;
        if (!sw_append(dst, cap, pos, &count, sizeof(count))) return 0;
        lua_pushnil(L);
        while (lua_next(L, abs_idx) != 0) {
            if (count >= 128) {
                lua_pop(L, 2);
                df_sim_record_authority_fault(sender, "net.send", "Wire payload table exceeds 128 entries.");
                return 0;
            }
            if (!sw_encode_val(sender, L, -2, depth + 1, dst, cap, pos) ||
                !sw_encode_val(sender, L, -1, depth + 1, dst, cap, pos)) {
                lua_pop(L, 2);
                return 0;
            }
            count++;
            lua_pop(L, 1);
        }
        memcpy(dst + count_pos, &count, sizeof(count));
        return 1;
    }
    df_sim_record_authority_fault(sender, "net.send", "Unsupported Lua type serialized over 0x32 wire.");
    return 0;
}

int df_sim_wire_encode_lua_args(df_sim_peer_t *sender, lua_State *L, int first_arg, int num_args,
                                unsigned char *out_buf, size_t cap, size_t *out_len)
{
    size_t pos = 0;
    if (num_args < 0) num_args = 0;
    if (num_args > 16) {
        df_sim_record_authority_fault(sender, "net.send", "Wire frame exceeds 16 arguments.");
        return 0;
    }
    uint8_t count = (uint8_t)num_args;
    if (!sw_append(out_buf, cap, &pos, &count, 1)) return 0;
    for (int i = 0; i < num_args; i++) {
        if (!sw_encode_val(sender, L, first_arg + i, 0, out_buf, cap, &pos)) return 0;
    }
    if (out_len) *out_len = pos;
    return 1;
}

static int sw_decode_val(df_sim_peer_t *receiver, lua_State *L,
                         const unsigned char *buf, size_t len, size_t *pos, int depth)
{
    if (*pos >= len || depth > 5) return 0;
    uint8_t tag = buf[(*pos)++];
    if (tag == 0) { lua_pushnil(L); return 1; }
    if (tag == 1 || tag == 2) { lua_pushboolean(L, tag == 2); return 1; }
    if (tag == 3) {
        double v = 0.0;
        if (*pos + sizeof(v) > len) return 0;
        memcpy(&v, buf + *pos, sizeof(v));
        *pos += sizeof(v);
        lua_pushnumber(L, (lua_Number)v);
        return 1;
    }
    if (tag == 4) {
        uint16_t slen = 0;
        if (*pos + sizeof(slen) > len) return 0;
        memcpy(&slen, buf + *pos, sizeof(slen));
        *pos += sizeof(slen);
        if (*pos + slen > len) return 0;
        lua_pushlstring(L, (const char *)(buf + *pos), slen);
        *pos += slen;
        return 1;
    }
    if (tag == 5) {
        float xyz[3] = {0};
        if (*pos + sizeof(xyz) > len) return 0;
        memcpy(xyz, buf + *pos, sizeof(xyz));
        *pos += sizeof(xyz);
        lua_getglobal(L, "Vec3");
        if (lua_isfunction(L, -1)) {
            lua_pushnumber(L, xyz[0]);
            lua_pushnumber(L, xyz[1]);
            lua_pushnumber(L, xyz[2]);
            lua_call(L, 3, 1);
        } else {
            lua_pop(L, 1);
            lua_newtable(L);
            lua_pushnumber(L, xyz[0]); lua_setfield(L, -2, "x");
            lua_pushnumber(L, xyz[1]); lua_setfield(L, -2, "y");
            lua_pushnumber(L, xyz[2]); lua_setfield(L, -2, "z");
        }
        return 1;
    }
    if (tag == 6) {
        uint16_t count = 0;
        if (*pos + sizeof(count) > len || count > 128) return 0;
        memcpy(&count, buf + *pos, sizeof(count));
        *pos += sizeof(count);
        lua_createtable(L, 0, count);
        for (uint16_t i = 0; i < count; i++) {
            if (!sw_decode_val(receiver, L, buf, len, pos, depth + 1)) return 0;
            if (!sw_decode_val(receiver, L, buf, len, pos, depth + 1)) return 0;
            if (!lua_isnil(L, -2)) lua_rawset(L, -3);
            else lua_pop(L, 2);
        }
        return 1;
    }
    if (tag == 7) {
        int64_t v = 0;
        if (*pos + sizeof(v) > len) return 0;
        memcpy(&v, buf + *pos, sizeof(v));
        *pos += sizeof(v);
        lua_pushinteger(L, (lua_Integer)v);
        return 1;
    }
    if (tag == 8) {
        uint32_t low24 = 0;
        if (*pos + sizeof(low24) > len) return 0;
        memcpy(&low24, buf + *pos, sizeof(low24));
        *pos += sizeof(low24);
        df_sim_entity_t *ent = df_sim_peer_find_by_sid(receiver, DF_SIM_SPAWNID_BASE | (low24 & DF_SIM_SPAWNID_MASK));
        if (ent && !ent->removed) df_sim_push_entity(L, receiver, ent->id);
        else lua_pushnil(L);
        return 1;
    }
    return 0;
}

int df_sim_wire_decode_lua_args(df_sim_peer_t *receiver, lua_State *L,
                                const unsigned char *buf, size_t len, int *out_nargs)
{
    if (out_nargs) *out_nargs = 0;
    if (!buf || len < 1) return 0;
    size_t pos = 0;
    uint8_t count = buf[pos++];
    if (count > 16) return 0;
    for (uint8_t i = 0; i < count; i++) {
        if (!sw_decode_val(receiver, L, buf, len, &pos, 0)) return 0;
    }
    if (out_nargs) *out_nargs = (int)count;
    return 1;
}

int df_sim_wire_enqueue(df_sim_peer_t *sender, uint8_t op, const char *channel,
                        uint32_t entity_sid, int reliable,
                        const unsigned char *payload, size_t payload_len)
{
    if (!sender || !sender->tx_ring || !channel) return 0;
    df_sim_wire_ring_t *ring = sender->tx_ring;
    size_t ch_len = strlen(channel);
    if (ch_len == 0 || ch_len > 64) {
        df_sim_record_authority_fault(sender, "net.send", "Invalid 0x32 wire channel name length (must be 1..64).");
        return 0;
    }
    /* Wire envelope overhead: "SH\1" (3) + op (1) + salt (1+len) + key (1+len) + opt sid (4) + payload_len */
    size_t wire_bytes = 3u + 1u + 1u + strlen(sender->salt) + 1u + ch_len + (op == 4 ? 4u : 0u) + payload_len;
    if (wire_bytes > 1024u || payload_len > 1024u) {
        ring->overflow_faults++;
        sender->faults->desync_faults++;
        df_diag_add(sender->faults->diags, 6, DF_SEV_ERROR, "L6_WIRE_MSG_OVERFLOW",
                    sender->faults->mod_dir, 0,
                    "Co-op 0x32 wire message exceeds 1,024-byte maximum packet limit.");
        return 0;
    }
    if (ring->bytes_in_window + (int)wire_bytes > 4000) {
        ring->peak_window_bytes = ring->bytes_in_window + (int)wire_bytes;
    } else {
        ring->bytes_in_window += (int)wire_bytes;
        if (ring->bytes_in_window > ring->peak_window_bytes) ring->peak_window_bytes = ring->bytes_in_window;
    }
    if (ring->count >= DF_SIM_WIRE_RING_CAP) {
        ring->overflow_faults++;
        sender->faults->desync_faults++;
        df_diag_add(sender->faults->diags, 6, DF_SEV_ERROR, "L6_WIRE_RING_EXHAUSTED",
                    sender->faults->mod_dir, 0,
                    "Co-op 0x32 wire ring buffer exhausted by unthrottled per-tick message spam.");
        return 0;
    }

    /* Chaos simulator: apply deterministic packet_loss_pct drop on transient messages. */
    ring->total_sent++;
    if (!reliable && ring->loss_pct > 0) {
        uint32_t roll = df_sim_wire_rand(ring) % 100u;
        if ((int)roll < ring->loss_pct) {
            ring->total_dropped++;
            return 1;
        }
    }

    df_sim_wire_pkt_t *pkt = &ring->slots[ring->count++];
    memset(pkt, 0, sizeof(*pkt));
    pkt->occupied = 1;
    pkt->from_peer = sender->is_client ? 0 : -1;
    pkt->reliable = reliable;
    pkt->op = op;
    pkt->entity_sid = entity_sid;
    strncpy_s(pkt->channel, sizeof(pkt->channel), channel, _TRUNCATE);
    pkt->byte_len = payload_len;
    if (payload_len) memcpy(pkt->payload, payload, payload_len);
    return 1;
}

void df_sim_wire_flush(df_sim_wire_ring_t *ring, df_sim_peer_t *receiver)
{
    if (!ring || !receiver || ring->count <= 0) return;

    /* Chaos simulator: apply deterministic reorder_pct packet swaps before delivery. */
    if (ring->reorder_pct > 0 && ring->count > 1) {
        for (int i = 0; i + 1 < ring->count; i++) {
            uint32_t roll = df_sim_wire_rand(ring) % 100u;
            if ((int)roll < ring->reorder_pct) {
                df_sim_wire_pkt_t tmp = ring->slots[i];
                ring->slots[i] = ring->slots[i + 1];
                ring->slots[i + 1] = tmp;
                ring->total_reordered++;
            }
        }
    }

    /* Snapshot queued packets before invoking Lua listeners (listeners may enqueue replies). */
    int n = ring->count;
    df_sim_wire_pkt_t *batch = (df_sim_wire_pkt_t *)malloc((size_t)n * sizeof(df_sim_wire_pkt_t));
    if (!batch) {
        ring->count = 0;
        return;
    }
    memcpy(batch, ring->slots, (size_t)n * sizeof(df_sim_wire_pkt_t));
    ring->count = 0;

    for (int i = 0; i < n; i++) {
        df_sim_peer_deliver_wire_packet(receiver, &batch[i]);
    }
    free(batch);
}
