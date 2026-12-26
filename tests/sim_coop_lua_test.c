/* sim_coop_lua_test.c -- Comprehensive tests for skeletal-coupled embedded Lua 5.4.9
 * runtime, Snapmap+ embedded SDK require(), 2-peer Host/Client co-op authority,
 * simulated 0x32 wire packet loss & reorder chaos, and cheatkeep.h guard.
 */
#define WIN32_LEAN_AND_MEAN
#include <windows.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#include "core/df_core.h"
#include "sim/df_sim.h"

static int g_checks = 0;
static int g_failures = 0;

#define CHECK(cond, msg) do { \
    g_checks++; \
    if (!(cond)) { \
        fprintf(stderr, "FAIL [%s:%d]: %s\n", __FILE__, __LINE__, (msg)); \
        g_failures++; \
    } \
} while (0)

static void remove_tree_ascii(const char *dir)
{
    char pattern[1200];
    WIN32_FIND_DATAA fd;
    snprintf(pattern, sizeof(pattern), "%s\\*", dir);
    HANDLE h = FindFirstFileA(pattern, &fd);
    if (h != INVALID_HANDLE_VALUE) {
        do {
            if (strcmp(fd.cFileName, ".") == 0 || strcmp(fd.cFileName, "..") == 0) continue;
            char child[1200];
            snprintf(child, sizeof(child), "%s\\%s", dir, fd.cFileName);
            if (fd.dwFileAttributes & FILE_ATTRIBUTE_DIRECTORY) remove_tree_ascii(child);
            else DeleteFileA(child);
        } while (FindNextFileA(h, &fd));
        FindClose(h);
    }
    RemoveDirectoryA(dir);
}

static void ensure_parent_dirs(const char *full_path)
{
    char tmp[1200];
    strncpy_s(tmp, sizeof(tmp), full_path, _TRUNCATE);
    for (char *p = tmp; *p; p++) {
        if (*p == '/' || *p == '\\') {
            char save = *p;
            *p = '\0';
            if (strlen(tmp) > 3) CreateDirectoryA(tmp, NULL);
            *p = save;
        }
    }
}

static void write_file_bytes(const char *base_dir, const char *rel, const void *data, size_t len)
{
    char full[1200];
    snprintf(full, sizeof(full), "%s\\%s", base_dir, rel);
    for (char *p = full; *p; p++) if (*p == '/') *p = '\\';
    ensure_parent_dirs(full);
    FILE *fp = NULL;
    if (fopen_s(&fp, full, "wb") == 0 && fp) {
        if (len > 0) fwrite(data, 1, len, fp);
        fclose(fp);
    }
}

static void write_file_str(const char *base_dir, const char *rel, const char *s)
{
    write_file_bytes(base_dir, rel, s, strlen(s));
}

static void put_be16(unsigned char *p, unsigned v)
{
    p[0] = (unsigned char)(v >> 8);
    p[1] = (unsigned char)(v & 0xffu);
}

static void put_be32(unsigned char *p, uint32_t v)
{
    p[0] = (unsigned char)(v >> 24);
    p[1] = (unsigned char)((v >> 16) & 0xffu);
    p[2] = (unsigned char)((v >> 8) & 0xffu);
    p[3] = (unsigned char)(v & 0xffu);
}

static void put_le32(unsigned char *p, uint32_t v)
{
    p[0] = (unsigned char)(v & 0xffu);
    p[1] = (unsigned char)((v >> 8) & 0xffu);
    p[2] = (unsigned char)((v >> 16) & 0xffu);
    p[3] = (unsigned char)(v >> 24);
}

static void put_bef(unsigned char *p, float f)
{
    uint32_t u = 0;
    memcpy(&u, &f, sizeof(u));
    put_be32(p, u);
}

/* Build a valid .bmd6skl with 16 joints (origin, hand_r, muzzle, joint_3..joint_15). */
static void write_test_bmd6skl_16(const char *mod_dir, const char *rel)
{
    const unsigned nj = 16;
    const unsigned pj = 16;
    const unsigned base = 32;
    const unsigned ptbl = base + pj * 40;
    const uint32_t data_sz = ptbl + nj * 2 + 16;

    unsigned char buf[2048];
    memset(buf, 0, sizeof(buf));
    memcpy(buf, "\x0e\x02\x53\x4d", 4);
    put_be32(buf + 4, 1);
    put_be32(buf + 8, data_sz);

    unsigned char *b = buf + 12;
    put_be16(b + 2, nj);
    put_be16(b + 4, 0);
    put_be16(b + 8, base);
    put_be16(b + 12, ptbl);

    for (unsigned j = 0; j < nj; j++) {
        /* identity quaternion (0, 0, 0, 1), scale (1, 1, 1), trans (j*4, 0, 0) */
        put_bef(b + base + j * 16 + 12, 1.0f);
        put_bef(b + base + pj * 16 + j * 12 + 0, 1.0f);
        put_bef(b + base + pj * 16 + j * 12 + 4, 1.0f);
        put_bef(b + base + pj * 16 + j * 12 + 8, 1.0f);
        put_bef(b + base + pj * 28 + j * 12 + 0, (float)j * 4.0f);
        int16_t par = (j == 0) ? -1 : (int16_t)(j - 1);
        put_be16(b + ptbl + j * 2, (unsigned)(uint16_t)par);
    }

    size_t pos = 12 + data_sz;
    for (unsigned j = 0; j < nj; j++) {
        char jname[32];
        if (j == 0) strcpy_s(jname, sizeof(jname), "origin");
        else if (j == 1) strcpy_s(jname, sizeof(jname), "hand_r");
        else if (j == 2) strcpy_s(jname, sizeof(jname), "muzzle");
        else snprintf(jname, sizeof(jname), "joint_%u", j);
        uint32_t sl = (uint32_t)strlen(jname);
        put_le32(buf + pos, sl);
        memcpy(buf + pos + 4, jname, sl);
        pos += 4 + sl;
    }
    write_file_bytes(mod_dir, rel, buf, pos);
}

/* Build a valid R1 .bmd6anim with given frame count and fps. */
static void write_test_bmd6anim(const char *mod_dir, const char *rel, unsigned num_frames, unsigned fps)
{
    const char *skl_name = "mods/simtst01/wpn.bmd6skl";
    uint32_t sl = (uint32_t)strlen(skl_name);
    size_t head = 44 + sl;

    unsigned char blob[512];
    memset(blob, 0, sizeof(blob));
    uint32_t blob_sz = 256;
    put_be32(blob + 8, blob_sz);
    put_be16(blob + 0x10, num_frames);
    put_be16(blob + 0x12, fps);
    put_be16(blob + 0x14, 1);     /* 1 frame set */
    put_be16(blob + 0x16, 0xC0);  /* table */
    put_be16(blob + 0x18, 0xC0);  /* offsets */
    put_be16(blob + 0x1A, 0xB8);  /* remap_end */
    put_be16(blob + 0x90, 1);     /* 1 skel check */

    /* 8 RLE maps at blob + 0x90 + 0x22 = blob + 0xB2, all pointing to single 0-count byte at +0x22 */
    size_t off_tbl = 0x92 + 2;    /* 0x94 */
    for (int m = 0; m < 8; m++) {
        put_be16(blob + off_tbl + (size_t)m * 2, 0x22);
    }
    blob[0x90 + 0x22] = 0; /* 0 animated RLE records (all static rest pose) */

    /* Frame-set offset table at 0xC0: set 0 starts at 0xD0 (0x0D * 16), ends at 0x100 (0x10 * 16) */
    put_be16(blob + 0xC0, 0x000D);
    put_be16(blob + 0xC2, 0x0010);
    unsigned char *set0 = blob + 0xD0;
    for (int k = 0; k < 4; k++) put_be16(set0 + k * 2, 48);
    for (int k = 0; k < 4; k++) put_be16(set0 + 8 + k * 2, 48);
    for (int k = 0; k < 4; k++) put_be16(set0 + 16 + k * 2, 48);
    put_be16(set0 + 32, 48);
    put_be16(set0 + 36, num_frames);

    unsigned char file_buf[768];
    memset(file_buf, 0, sizeof(file_buf));
    memcpy(file_buf, "\x26\x02\x41\x4d", 4);
    put_le32(file_buf + 12, sl);
    memcpy(file_buf + 16, skl_name, sl);
    put_be32(file_buf + head - 4, blob_sz);
    memcpy(file_buf + head, blob, blob_sz);

    write_file_bytes(mod_dir, rel, file_buf, head + blob_sz);
}

static int has_diag_code(const df_diag_list_t *list, const char *code)
{
    for (size_t i = 0; i < list->count; i++) {
        if (list->items[i].code && strcmp(list->items[i].code, code) == 0) return 1;
    }
    return 0;
}

static void write_base_mod(const char *mod_dir)
{
    remove_tree_ascii(mod_dir);
    write_file_str(mod_dir, "mod.json",
                   "{\n"
                   "  \"name\": \"Sim Co-op Test\",\n"
                   "  \"author\": \"Doomforge\",\n"
                   "  \"snapmap-plus\": { \"format\": 2, \"salt\": \"simtst01\" }\n"
                   "}\n");
    write_test_bmd6skl_16(mod_dir, "meshes/wpn.bmd6skl");
    write_test_bmd6anim(mod_dir, "meshes/wpn_bringup.bmd6anim", 18, 30); /* 0.60 s equip blend */
    write_test_bmd6anim(mod_dir, "meshes/wpn_fire.bmd6anim", 12, 30);
    write_file_str(mod_dir, "decls/md6def/wpn.md6.decl",
                   "{\n"
                   "\tmesh \"mods/simtst01/wpn.bmd6model\"\n"
                   "\ttag \"muzzle\" {\n"
                   "\t\tparent \"muzzle\"\n"
                   "\t}\n"
                   "\tanim \"bringup\" \"meshes/wpn_bringup.bmd6anim\" {\n"
                   "\t}\n"
                   "\tanim \"fire\" \"meshes/wpn_fire.bmd6anim\" {\n"
                   "\t\tframe 4 ae_sound \"SND_FIRE\"\n"
                   "\t}\n"
                   "}\n");
    write_file_str(mod_dir, "decls/weapon/plasma_rifle.decl",
                   "{\n"
                   "\tedit = {\n"
                   "\t\tclipSize = 30;\n"
                   "\t\tmaxAmmo = 180;\n"
                   "\t}\n"
                   "}\n");
}

int main(void)
{
    char tmp_base[MAX_PATH];
    char mod_dir[MAX_PATH + 64];
    GetTempPathA((DWORD)sizeof(tmp_base), tmp_base);
    snprintf(mod_dir, sizeof(mod_dir), "%sdf_sim_coop_test_%lu", tmp_base, (unsigned long)GetCurrentProcessId());

    df_core_ctx_t core;
    df_diag_list_t init_diags;
    df_diag_list_init(&init_diags);
    CHECK(df_core_init(&core, NULL, NULL, &init_diags) == 1, "df_core_init succeeded");
    df_diag_list_free(&init_diags);

    /* -------------------------------------------------------------------------
     * TEST 1: Clean Solo + Embedded SDK require("combat") + Skeletal Frame Events
     * ------------------------------------------------------------------------- */
    write_base_mod(mod_dir);
    write_file_str(mod_dir, "scripts/lib/helper.lua",
                   "local M = {}\n"
                   "function M.scale_dmg(x) return x * 2 end\n"
                   "return M\n");
    write_file_str(mod_dir, "scripts/main.lua",
                   "api = 1\n"
                   "local combat = require(\"combat\")\n"
                   "local helper = require(\"helper\")\n"
                   "assert(type(combat) == \"table\" and type(combat.archetypes) == \"table\")\n"
                   "assert(type(sdk) == \"table\" and helper.scale_dmg(21) == 42)\n"
                   "local fired = false\n"
                   "local frame_ev_seen = false\n"
                   "on.map_start(function()\n"
                   "    local p = player.get(1)\n"
                   "    weapon.equip(p, \"mods/simtst01/plasma_rifle\")\n"
                   "    p:force_animation(\"fire\")\n"
                   "end)\n"
                   "on.anim_event(\"ae_sound\", function(ent, arg)\n"
                   "    if arg == \"SND_FIRE\" then frame_ev_seen = true end\n"
                   "end)\n"
                   "on.tick(function(dt)\n"
                   "    local p = player.get(1)\n"
                   "    if not fired and weapon.equip_ready(p) then\n"
                   "        weapon.fire_projectile(p, \"projectile/plasma\", { speed = 900 })\n"
                   "        fired = true\n"
                   "    end\n"
                   "end)\n"
                   "on.map_end(function()\n"
                   "    assert(fired, \"weapon should have fired after equip blend\")\n"
                   "    assert(frame_ev_seen, \"skeletal frame 4 ae_sound event should have fired\")\n"
                   "end)\n");

    {
        df_diag_list_t diags;
        df_diag_list_init(&diags);
        df_sim_opts_t opts = { 90, 1, 0, 0, 101 };
        df_sim_report_t rep;
        int ok = df_sim_mod(&core, mod_dir, &opts, &rep, &diags);
        CHECK(ok == 1, "Clean solo + embedded SDK + skeletal frame-event script passed");
        CHECK(rep.scripts_loaded == 1, "Loaded 1 entry script (ignoring scripts/lib/helper.lua)");
        CHECK(rep.ticks_executed == 90, "Executed 90 solo ticks");
        CHECK(rep.coop_desync_faults == 0 && rep.cheat_guard_faults == 0, "Zero faults on clean solo mod");
        df_diag_list_free(&diags);
    }

    /* -------------------------------------------------------------------------
     * TEST 2: Premature Weapon Fire Before Equip/Aim Blend Completion
     * ------------------------------------------------------------------------- */
    write_file_str(mod_dir, "scripts/main.lua",
                   "api = 1\n"
                   "local shot = false\n"
                   "on.map_start(function()\n"
                   "    local p = player.get(1)\n"
                   "    weapon.equip(p, \"mods/simtst01/plasma_rifle\")\n"
                   "end)\n"
                   "on.tick(function()\n"
                   "    if not shot then\n"
                   "        shot = true\n"
                   "        -- Fires on tick 1 (0.016s) while 0.60s bringup blend is still aiming at floor!\n"
                   "        weapon.fire_projectile(player.get(1), \"projectile/plasma\")\n"
                   "    end\n"
                   "end)\n");
    {
        df_diag_list_t diags;
        df_diag_list_init(&diags);
        df_sim_opts_t opts = { 30, 1, 0, 0, 202 };
        df_sim_report_t rep;
        int ok = df_sim_mod(&core, mod_dir, &opts, &rep, &diags);
        CHECK(ok == 0, "Premature equip-blend projectile fire fails df_sim_mod");
        CHECK(has_diag_code(&diags, "L5_PREMATURE_EQUIP_FIRE"), "Flagged L5_PREMATURE_EQUIP_FIRE");
        df_diag_list_free(&diags);
    }

    /* -------------------------------------------------------------------------
     * TEST 3: 2-Peer Co-op Clean Sync + Packet Loss (35%) & Reorder (45%) Resilience
     * ------------------------------------------------------------------------- */
    write_file_str(mod_dir, "scripts/main.lua",
                   "api = 1\n"
                   "local highest_seq = 0\n"
                   "local client_var_seen = false\n"
                   "net.on(\"wave_ping\", function(sender, seq, demon_ent)\n"
                   "    -- Resilient monotonic sequence guard tolerates out-of-order & dropped packets\n"
                   "    if type(seq) == \"number\" and seq > highest_seq then\n"
                   "        highest_seq = seq\n"
                   "    end\n"
                   "    if net.is_client() and demon_ent then\n"
                   "        local lp = player.local_player()\n"
                   "        assert(lp:slot() == 1)\n"
                   "        assert(net.player_peer(player.get(1)) == nil)\n"
                   "        ui.hud_notify(\"Target acquired\")\n"
                   "    end\n"
                   "end)\n"
                   "local spawned_boss = nil\n"
                   "on.map_start(function()\n"
                   "    if net.is_host() then\n"
                   "        spawned_boss = entity.spawn(\"mods/simtst01/boss\", { x = 128, y = 64, z = 0 })\n"
                   "        net.set_var(\"arena_phase\", \"active\")\n"
                   "    end\n"
                   "end)\n"
                   "local seq = 0\n"
                   "on.tick(function()\n"
                   "    if net.is_host() and game.frame() % 3 == 0 then\n"
                   "        seq = seq + 1\n"
                   "        net.broadcast(\"wave_ping\", seq, spawned_boss)\n"
                   "    elseif net.is_client() then\n"
                   "        if net.get_var(\"arena_phase\") == \"active\" then\n"
                   "            client_var_seen = true\n"
                   "        end\n"
                   "    end\n"
                   "end)\n"
                   "on.map_end(function()\n"
                   "    if net.is_client() then\n"
                   "        assert(client_var_seen, \"reliable net.set_var must reach Client VM\")\n"
                   "        assert(highest_seq > 0, \"unreliable net.broadcast packets must reach Client VM under chaos\")\n"
                   "    end\n"
                   "end)\n");
    {
        df_diag_list_t diags;
        df_diag_list_init(&diags);
        df_sim_opts_t opts = { 120, 2, 35, 45, 0xC009BEEFu };
        df_sim_report_t rep;
        int ok = df_sim_mod(&core, mod_dir, &opts, &rep, &diags);
        CHECK(ok == 1, "Clean 2-peer co-op script survived 35% packet loss and 45% packet reorder");
        CHECK(rep.coop_messages_sent > 10, "Sent > 10 wire 0x32 packets across ring buffer");
        CHECK(rep.coop_desync_faults == 0, "Zero co-op authority/desync faults");
        df_diag_list_free(&diags);
    }

    /* -------------------------------------------------------------------------
     * TEST 4: 2-Peer Co-op Client Authority Faults (Even Inside pcall!)
     * ------------------------------------------------------------------------- */
    write_file_str(mod_dir, "scripts/main.lua",
                   "api = 1\n"
                   "on.map_start(function()\n"
                   "    if net.is_client() then\n"
                   "        -- Wrap illegal Client mutations in pcall to verify trap cannot be silenced!\n"
                   "        pcall(function() entity.spawn(\"ai/imp\") end)\n"
                   "        pcall(function() ai.set_goal(player.get(1), { x = 0, y = 0, z = 0 }) end)\n"
                   "        pcall(function() player.get(1):hands_play_action(\"fire\") end)\n"
                   "    end\n"
                   "end)\n");
    {
        df_diag_list_t diags;
        df_diag_list_init(&diags);
        df_sim_opts_t opts = { 20, 2, 0, 0, 303 };
        df_sim_report_t rep;
        int ok = df_sim_mod(&core, mod_dir, &opts, &rep, &diags);
        CHECK(ok == 0, "Client authority mutations fail df_sim_mod even when wrapped in pcall");
        CHECK(rep.coop_desync_faults >= 3, "Recorded >= 3 co-op authority/desync faults");
        CHECK(has_diag_code(&diags, "L6_CLIENT_AUTHORITY_FAULT"), "Flagged L6_CLIENT_AUTHORITY_FAULT");
        CHECK(has_diag_code(&diags, "L6_REMOTE_PLAYER_LOCAL_ASSUMPTION"), "Flagged L6_REMOTE_PLAYER_LOCAL_ASSUMPTION");
        df_diag_list_free(&diags);
    }

    /* -------------------------------------------------------------------------
     * TEST 5: Wire 0x32 > 1,100 B Overflow & Unserialized Local FX Handle Fault
     * ------------------------------------------------------------------------- */
    write_file_str(mod_dir, "scripts/main.lua",
                   "api = 1\n"
                   "on.map_start(function()\n"
                   "    if net.is_host() then\n"
                   "        local fx_only = entity.spawn_fx(\"fx/sparks\")\n"
                   "        net.broadcast(\"bad_ent\", fx_only)\n"
                   "        net.broadcast(\"huge_pkt\", string.rep(\"X\", 1300))\n"
                   "    end\n"
                   "end)\n");
    {
        df_diag_list_t diags;
        df_diag_list_init(&diags);
        df_sim_opts_t opts = { 15, 2, 0, 0, 404 };
        df_sim_report_t rep;
        int ok = df_sim_mod(&core, mod_dir, &opts, &rep, &diags);
        CHECK(ok == 0, "Wire >1100 B overflow and unserialized FX handle fail df_sim_mod");
        CHECK(has_diag_code(&diags, "L6_WIRE_UNSERIALIZED_ENTITY"), "Flagged L6_WIRE_UNSERIALIZED_ENTITY");
        CHECK(has_diag_code(&diags, "L6_WIRE_MSG_OVERFLOW") || has_diag_code(&diags, "L6_WIRE_STRING_TOO_LONG"),
              "Flagged oversized wire 0x32 message");
        df_diag_list_free(&diags);
    }

    /* -------------------------------------------------------------------------
     * TEST 6: cheatkeep.h Weapon / Ammo / Loadout / Cheat Flag Guard
     * ------------------------------------------------------------------------- */
    write_file_str(mod_dir, "scripts/main.lua",
                   "api = 1\n"
                   "on.map_start(function()\n"
                   "    if net.is_host() then\n"
                   "        local p = player.get(1)\n"
                   "        -- Legal NO_TARGET toggle exercises sh_cheat_keep_arm/apply cleanly\n"
                   "        player.set_no_target(p, true)\n"
                   "        player.respawn(p)\n"
                   "        -- Illegal cheat mutations caught by cheatkeep guard:\n"
                   "        weapon.equip(p, \"mods/simtst01/plasma_rifle\")\n"
                   "        weapon.set_ammo(p, -4, 50)\n"
                   "        weapon.set_ammo(p, 999, 9999)\n"
                   "        player.give_weapon(p, \"weapon/illegal_unregistered_bfg\")\n"
                   "        pcall(function() p:set(\"godmode\", true) end)\n"
                   "    end\n"
                   "end)\n");
    {
        df_diag_list_t diags;
        df_diag_list_init(&diags);
        df_sim_opts_t opts = { 20, 2, 0, 0, 505 };
        df_sim_report_t rep;
        int ok = df_sim_mod(&core, mod_dir, &opts, &rep, &diags);
        CHECK(ok == 0, "Illegal ammo/loadout/cheat mutations fail df_sim_mod");
        CHECK(rep.cheat_guard_faults >= 4, "Recorded >= 4 cheatkeep guard faults");
        CHECK(has_diag_code(&diags, "L6_CHEAT_NEGATIVE_AMMO"), "Flagged L6_CHEAT_NEGATIVE_AMMO");
        CHECK(has_diag_code(&diags, "L6_CHEAT_AMMO_CAP_EXCEEDED"), "Flagged L6_CHEAT_AMMO_CAP_EXCEEDED");
        CHECK(has_diag_code(&diags, "L6_CHEAT_INVALID_LOADOUT_WEAPON"), "Flagged L6_CHEAT_INVALID_LOADOUT_WEAPON");
        CHECK(has_diag_code(&diags, "L6_CHEAT_ILLEGAL_PLAYER_FLAG"), "Flagged L6_CHEAT_ILLEGAL_PLAYER_FLAG");
        df_diag_list_free(&diags);
    }

    /* -------------------------------------------------------------------------
     * TEST 7: Strict Nonexistent Method Rejection & Real Entity :is_solid()
     * ------------------------------------------------------------------------- */
    write_file_str(mod_dir, "scripts/main.lua",
                   "api = 1\n"
                   "on.map_start(function()\n"
                   "    local p = player.get(1)\n"
                   "    assert(p:is_solid() == true)\n"
                   "    p:set_solid(false)\n"
                   "    assert(p:is_solid() == false)\n"
                   "    p:no_such_method_xyz()\n"
                   "end)\n");
    {
        df_diag_list_t diags;
        df_diag_list_init(&diags);
        df_sim_opts_t opts = { 5, 1, 0, 0, 606 };
        df_sim_report_t rep;
        int ok = df_sim_mod(&core, mod_dir, &opts, &rep, &diags);
        CHECK(ok == 0, "Nonexistent method call fails df_sim_mod instead of returning true");
        CHECK(has_diag_code(&diags, "L5_LUA_CALLBACK_ERROR"), "Flagged L5_LUA_CALLBACK_ERROR on nonexistent method");
        df_diag_list_free(&diags);
    }

    /* Also prove bogus ai.* fallback is gone */
    write_file_str(mod_dir, "scripts/main.lua",
                   "api = 1\n"
                   "on.map_start(function()\n"
                   "    ai.nonexistent_helper()\n"
                   "end)\n");
    {
        df_diag_list_t diags;
        df_diag_list_init(&diags);
        df_sim_opts_t opts = { 5, 1, 0, 0, 607 };
        df_sim_report_t rep;
        int ok = df_sim_mod(&core, mod_dir, &opts, &rep, &diags);
        CHECK(ok == 0, "Nonexistent ai.* call fails df_sim_mod");
        CHECK(has_diag_code(&diags, "L5_LUA_CALLBACK_ERROR"), "Flagged L5_LUA_CALLBACK_ERROR on nonexistent ai.*");
        df_diag_list_free(&diags);
    }

    /* -------------------------------------------------------------------------
     * TEST 8: Strict Kind Boundary (AI-only calls rejected on idPlayer, pass on idAI2)
     * ------------------------------------------------------------------------- */
    write_file_str(mod_dir, "scripts/main.lua",
                   "api = 1\n"
                   "on.map_start(function()\n"
                   "    local p = player.get(1)\n"
                   "    local d = entity.spawn(\"ai/imp\", { x = 100, y = 0, z = 0 })\n"
                   "    local eye = d:eye_position()\n"
                   "    assert(type(eye) == \"table\" and eye.z > 0)\n"
                   "    assert(d:reclaim() == true)\n"
                   "    assert(d:set_enemy(p) == true)\n"
                   "    assert(d:move_to({ x = 200, y = 0, z = 0 }) == true)\n"
                   "    -- Verify all 4 demon-only calls fail strictly on idPlayer\n"
                   "    local calls = { \"eye_position\", \"reclaim\", \"set_enemy\", \"move_to\" }\n"
                   "    for i = 1, #calls do\n"
                   "        local name = calls[i]\n"
                   "        local ok, err = pcall(function() return p[name](p) end)\n"
                   "        assert(not ok, name .. \" must fail on idPlayer\")\n"
                   "        assert(string.find(tostring(err), \"demon call; this is an idPlayer\", 1, true) ~= nil,\n"
                   "               \"unexpected error for \" .. name .. \": \" .. tostring(err))\n"
                   "    end\n"
                   "    -- Also verify physics_body and weapon typed handles enforce boundaries\n"
                   "    local b = p:physics_body(0)\n"
                   "    assert(b:body_index() == 0)\n"
                   "    local bok, berr = pcall(function() return b:eye_position() end)\n"
                   "    assert(not bok and string.find(tostring(berr), \"demon call; this is an idPhysics\", 1, true) ~= nil)\n"
                   "    local w = p:weapon()\n"
                   "    assert(w:weapon_fire_mode() == 0)\n"
                   "    local wok, werr = pcall(function() return w:eye_position() end)\n"
                   "    assert(not wok and string.find(tostring(werr), \"demon call; this is an idWeapon\", 1, true) ~= nil)\n"
                   "end)\n");
    {
        df_diag_list_t diags;
        df_diag_list_init(&diags);
        df_sim_opts_t opts = { 10, 1, 0, 0, 707 };
        df_sim_report_t rep;
        int ok = df_sim_mod(&core, mod_dir, &opts, &rep, &diags);
        CHECK(ok == 1, "AI-only calls pass on idAI2 and raise exact wrong-kind errors on idPlayer/idPhysics/idWeapon");
        df_diag_list_free(&diags);
    }

    /* Direct un-caught :eye_position() on idPlayer must fail df_sim_mod */
    write_file_str(mod_dir, "scripts/main.lua",
                   "api = 1\n"
                   "on.map_start(function()\n"
                   "    player.get(1):eye_position()\n"
                   "end)\n");
    {
        df_diag_list_t diags;
        df_diag_list_init(&diags);
        df_sim_opts_t opts = { 5, 1, 0, 0, 708 };
        df_sim_report_t rep;
        int ok = df_sim_mod(&core, mod_dir, &opts, &rep, &diags);
        CHECK(ok == 0, "Uncaught player:eye_position() fails df_sim_mod");
        int saw_msg = 0;
        for (size_t i = 0; i < diags.count; i++) {
            if (diags.items[i].message && strstr(diags.items[i].message, "demon call; this is an idPlayer")) {
                saw_msg = 1;
            }
        }
        CHECK(saw_msg == 1, "Diagnostic reports exact demon call; this is an idPlayer error");
        df_diag_list_free(&diags);
    }

    /* -------------------------------------------------------------------------
     * TEST 9: All 18 Snapmap+ SDK Lua kits load and step cleanly under strict parity
     * ------------------------------------------------------------------------- */
    write_file_str(mod_dir, "scripts/main.lua",
                   "api = 1\n"
                   "local kits = {\n"
                   "    \"campaign\", \"combat\", \"enemy\", \"enemy_archetype\", \"enemy_locomotion\",\n"
                   "    \"enemy_phase\", \"enemy_placement\", \"enemy_probe\", \"enemy_snapmap\",\n"
                   "    \"enemy_status\", \"enemy_target\", \"enemy_weapon\", \"frontier\", \"hud\",\n"
                   "    \"playable\", \"player\", \"weapon\", \"world\"\n"
                   "}\n"
                   "for i = 1, #kits do\n"
                   "    local mod = require(kits[i])\n"
                   "    assert(type(mod) == \"table\", \"SDK kit failed to load: \" .. kits[i])\n"
                   "end\n");
    {
        df_diag_list_t diags;
        df_diag_list_init(&diags);
        df_sim_opts_t opts = { 30, 1, 0, 0, 808 };
        df_sim_report_t rep;
        int ok = df_sim_mod(&core, mod_dir, &opts, &rep, &diags);
        if (!ok) {
            for (size_t i = 0; i < diags.count; i++) {
                fprintf(stderr, "  SDK sim diag [%s]: %s\n", diags.items[i].code, diags.items[i].message);
            }
        }
        CHECK(ok == 1, "All 18 Snapmap+ SDK Lua kits load and pass strict engine-parity simulation");
        df_diag_list_free(&diags);
    }

    df_core_shutdown(&core);
    remove_tree_ascii(mod_dir);

    printf("sim_coop_lua_test: %d check(s), %d failure(s)\n", g_checks, g_failures);
    return g_failures ? 1 : 0;
}
