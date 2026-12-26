/* wb_weapons_skins_test.cpp -- End-to-end verification of Phase 3 Workbench 3:
 *  1. Analytical idQuat ADS Iron-Sight Auto-Centering Solver (< 1e-4 residual)
 *  2. Equip-to-Fire Barrel-Pitch Timeline Solver (-63 deg frames 0..9 -> 0 deg
 *     frames 10..19 -> aim_ready_frame == 10) + df_render_sheet(DF_SHEET_WEAPON, --assert)
 *     with 0 RSH_PREMATURE_FLOOR_MUZZLE_PITCH errors
 *  3. cook_weapon + cheatkeep-safe Co-op Ammo Matrix passing 7-layer df_audit_mod
 *     AND 2-peer df_sim_mod (coop_peers = 2) with 0 cheatkeep ammo mismatches
 *  4. 91-Joint MP/Co-op Player Skin bone alias remapper + cook_skin passing df_audit_mod
 *  5. Lossless 3-way CST re-cook preserving hand-edited weapon stats & '//' comments + Ctrl+Z undo
 * Pure 7-bit ASCII.
 */
#define _CRT_SECURE_NO_WARNINGS
#define WIN32_LEAN_AND_MEAN
#define NOMINMAX
#include <windows.h>

#include <cmath>
#include <cstddef>
#include <cstdint>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <string>
#include <vector>

#include "core/df_core.h"
#include "core/ipc/df_coedit_bus.h"
#include "cook/df_cook.h"
#include "cook/image/df_image_ext.h"
#include "cook/model/df_model_ext.h"
#include "audit/df_audit.h"
#include "sim/df_sim.h"
#include "render/df_render.h"
#include "workbenches/df_workbenches.h"

static int g_checks = 0;
static int g_failures = 0;

#define CHECK(cond, msg) do { \
    g_checks++; \
    if (!(cond)) { \
        std::fprintf(stderr, "FAIL [%s:%d]: %s\n", __FILE__, __LINE__, (msg)); \
        g_failures++; \
    } \
} while (0)

static void remove_tree_ascii(const char *dir)
{
    if (!dir || !dir[0]) return;
    char pattern[1200];
    WIN32_FIND_DATAA fd;
    std::snprintf(pattern, sizeof(pattern), "%s\\*", dir);
    HANDLE h = FindFirstFileA(pattern, &fd);
    if (h != INVALID_HANDLE_VALUE) {
        do {
            if (std::strcmp(fd.cFileName, ".") == 0 || std::strcmp(fd.cFileName, "..") == 0) continue;
            char child[1200];
            std::snprintf(child, sizeof(child), "%s\\%s", dir, fd.cFileName);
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
    for (char *p = tmp; *p; ++p) {
        if (*p == '/' || *p == '\\') {
            if ((p - tmp) == 2 && tmp[1] == ':') continue;
            char sv = *p;
            *p = '\0';
            if (std::strlen(tmp) > 0) CreateDirectoryA(tmp, nullptr);
            *p = sv;
        }
    }
}

static bool write_bytes_abs(const char *abs_path, const void *data, size_t len)
{
    ensure_parent_dirs(abs_path);
    FILE *fp = std::fopen(abs_path, "wb");
    if (!fp) return false;
    size_t nw = len ? std::fwrite(data, 1, len, fp) : 0;
    std::fclose(fp);
    return nw == len;
}

static bool write_text_rel(const char *mod_dir, const char *rel, const char *txt)
{
    char full[1200];
    std::snprintf(full, sizeof(full), "%s\\%s", mod_dir, rel);
    for (char *p = full; *p; ++p) if (*p == '/') *p = '\\';
    return write_bytes_abs(full, txt, std::strlen(txt));
}

static std::string read_text_rel(const char *mod_dir, const char *rel)
{
    char full[1200];
    std::snprintf(full, sizeof(full), "%s\\%s", mod_dir, rel);
    for (char *p = full; *p; ++p) if (*p == '/') *p = '\\';
    FILE *fp = std::fopen(full, "rb");
    if (!fp) return "";
    std::fseek(fp, 0, SEEK_END);
    long sz = std::ftell(fp);
    std::fseek(fp, 0, SEEK_SET);
    if (sz <= 0) { std::fclose(fp); return ""; }
    std::string s(static_cast<size_t>(sz), '\0');
    size_t got = std::fread(&s[0], 1, static_cast<size_t>(sz), fp);
    std::fclose(fp);
    s.resize(got);
    return s;
}

static bool has_diag_code(const df_diag_list_t *list, const char *code)
{
    if (!list || !code) return false;
    for (size_t i = 0; i < list->count; ++i) {
        if (list->items[i].code && std::strcmp(list->items[i].code, code) == 0) return true;
    }
    return false;
}

static void dump_diags(const char *tag, const df_diag_list_t *list)
{
    if (!list) return;
    for (size_t i = 0; i < list->count; ++i) {
        std::fprintf(stderr, "  [%s diag L%d sev=%d] %s (%s:%d): %s\n",
                     tag,
                     list->items[i].layer,
                     static_cast<int>(list->items[i].severity),
                     list->items[i].code ? list->items[i].code : "?",
                     list->items[i].file ? list->items[i].file : "",
                     list->items[i].line,
                     list->items[i].message ? list->items[i].message : "");
    }
}

/* Extract a JSON numeric field `"<key>": <number>` for quick test assertions */
static bool extract_json_num(const std::string &json, const char *key, double &out_val)
{
    std::string pat = std::string("\"") + key + "\"";
    size_t kp = json.find(pat);
    if (kp == std::string::npos) return false;
    size_t col = json.find(':', kp + pat.size());
    if (col == std::string::npos) return false;
    const char *p = json.c_str() + col + 1;
    while (*p && (*p == ' ' || *p == '\t' || *p == '\r' || *p == '\n')) ++p;
    char *endp = nullptr;
    double v = std::strtod(p, &endp);
    if (!endp || endp == p) return false;
    out_val = v;
    return true;
}

/* Extract a JSON array of N numbers `"<key>": [a, b, c, ...]` */
static bool extract_json_num_arr(const std::string &json, const char *key, double *out_vals, int count)
{
    std::string pat = std::string("\"") + key + "\"";
    size_t kp = json.find(pat);
    if (kp == std::string::npos) return false;
    size_t lb = json.find('[', kp + pat.size());
    if (lb == std::string::npos) return false;
    const char *p = json.c_str() + lb + 1;
    for (int i = 0; i < count; ++i) {
        while (*p && (*p == ' ' || *p == '\t' || *p == '\r' || *p == '\n' || *p == ',')) ++p;
        char *endp = nullptr;
        double v = std::strtod(p, &endp);
        if (!endp || endp == p) return false;
        out_vals[i] = v;
        p = endp;
    }
    return true;
}

/* Cook a 24-joint (SIMD-safe nj >= 24) glTF 2.0 weapon rig whose barrel joint ("gun_barrel",
 * joint 5) points -63.0 deg at the floor for frames 0..9 and levels out to 0.0 deg horizontal
 * for frames 10..19 (numFrames == 20 at 30 FPS)! */
static bool cook_20frame_bringup_weapon_rig(const char *src_dir,
                                            const char *out_skl,
                                            const char *out_mesh,
                                            const char *out_anim,
                                            const char *mat_name)
{
    constexpr int kNj = 24;
    constexpr int kKeys = 20;
    struct WpnRigBin {
        float    pos[8 * 3];
        float    uv[8 * 2];
        uint16_t joints[8 * 4];
        float    weights[8 * 4];
        uint16_t indices[36];
        float    ibms[kNj * 16];
        float    anim_times[kKeys];
        float    anim_rots[kNj][kKeys][4];
    };

    WpnRigBin rb{};
    const float x0 = -4.0f, x1 = 22.0f;
    const float y0 = -3.0f, y1 =  4.0f;
    const float z0 = -3.0f, z1 =  3.0f;
    const float p8[8][3] = {
        {x0, y0, z0}, {x1, y0, z0}, {x1, y1, z0}, {x0, y1, z0},
        {x0, y0, z1}, {x1, y0, z1}, {x1, y1, z1}, {x0, y1, z1}
    };
    std::memcpy(rb.pos, p8, sizeof(p8));

    const float uv8[8][2] = {
        {0.0f, 0.0f}, {1.0f, 0.0f}, {1.0f, 1.0f}, {0.0f, 1.0f},
        {0.0f, 0.0f}, {1.0f, 0.0f}, {1.0f, 1.0f}, {0.0f, 1.0f}
    };
    std::memcpy(rb.uv, uv8, sizeof(uv8));

    for (int v = 0; v < 8; ++v) {
        rb.joints[v * 4 + 0] = 5u; /* gun_barrel */
        rb.weights[v * 4 + 0] = 1.0f;
    }

    const uint16_t box_idx[36] = {
        0,3,2, 0,2,1,  4,5,6, 4,6,7,  0,1,5, 0,5,4,
        2,3,7, 2,7,6,  0,4,7, 0,7,3,  1,2,6, 1,6,5
    };
    std::memcpy(rb.indices, box_idx, sizeof(box_idx));

    for (int j = 0; j < kNj; ++j) {
        float *m = &rb.ibms[j * 16];
        m[0] = 1.0f; m[5] = 1.0f; m[10] = 1.0f; m[15] = 1.0f;
    }

    /* 20 frames at 30 FPS: duration = 19/30 s -> numFrames = floor(19/30 * 30 + 0.5) + 1 = 20!
     * Frames 0..9: -63.0 deg downward into floor; Frames 10..19: 0.0 deg horizontal (+X). */
    for (int k = 0; k < kKeys; ++k) {
        rb.anim_times[k] = static_cast<float>(k) / 30.0f;
        for (int j = 0; j < kNj; ++j) {
            if (j == 5) {
                float deg = (k < 10) ? -63.0f : 0.0f;
                float rad = deg * (3.1415926535f / 180.0f);
                rb.anim_rots[j][k][0] = 0.0f;
                rb.anim_rots[j][k][1] = 0.0f;
                rb.anim_rots[j][k][2] = std::sin(rad * 0.5f);
                rb.anim_rots[j][k][3] = std::cos(rad * 0.5f);
            } else {
                rb.anim_rots[j][k][0] = 0.0f;
                rb.anim_rots[j][k][1] = 0.0f;
                rb.anim_rots[j][k][2] = 0.0f;
                rb.anim_rots[j][k][3] = 1.0f;
            }
        }
    }

    char bin_path[1200], gltf_path[1200];
    std::snprintf(bin_path, sizeof(bin_path), "%s\\wpn_bringup.bin", src_dir);
    std::snprintf(gltf_path, sizeof(gltf_path), "%s\\wpn_bringup.gltf", src_dir);
    if (!write_bytes_abs(bin_path, &rb, sizeof(rb))) return false;

    std::string g;
    g.reserve(48000);
    char buf[1024];
    std::snprintf(buf, sizeof(buf),
        "{\n"
        "  \"asset\": { \"version\": \"2.0\" },\n"
        "  \"buffers\": [{ \"uri\": \"wpn_bringup.bin\", \"byteLength\": %u }],\n"
        "  \"bufferViews\": [\n"
        "    { \"buffer\": 0, \"byteOffset\": %u, \"byteLength\": %u },\n"
        "    { \"buffer\": 0, \"byteOffset\": %u, \"byteLength\": %u },\n"
        "    { \"buffer\": 0, \"byteOffset\": %u, \"byteLength\": %u },\n"
        "    { \"buffer\": 0, \"byteOffset\": %u, \"byteLength\": %u },\n"
        "    { \"buffer\": 0, \"byteOffset\": %u, \"byteLength\": %u },\n"
        "    { \"buffer\": 0, \"byteOffset\": %u, \"byteLength\": %u },\n"
        "    { \"buffer\": 0, \"byteOffset\": %u, \"byteLength\": %u }",
        static_cast<unsigned>(sizeof(rb)),
        static_cast<unsigned>(offsetof(WpnRigBin, pos)),        static_cast<unsigned>(sizeof(rb.pos)),
        static_cast<unsigned>(offsetof(WpnRigBin, uv)),         static_cast<unsigned>(sizeof(rb.uv)),
        static_cast<unsigned>(offsetof(WpnRigBin, joints)),     static_cast<unsigned>(sizeof(rb.joints)),
        static_cast<unsigned>(offsetof(WpnRigBin, weights)),    static_cast<unsigned>(sizeof(rb.weights)),
        static_cast<unsigned>(offsetof(WpnRigBin, indices)),    static_cast<unsigned>(sizeof(rb.indices)),
        static_cast<unsigned>(offsetof(WpnRigBin, ibms)),       static_cast<unsigned>(sizeof(rb.ibms)),
        static_cast<unsigned>(offsetof(WpnRigBin, anim_times)), static_cast<unsigned>(sizeof(rb.anim_times)));
    g += buf;

    for (int j = 0; j < kNj; ++j) {
        std::snprintf(buf, sizeof(buf),
            ",\n    { \"buffer\": 0, \"byteOffset\": %u, \"byteLength\": %u }",
            static_cast<unsigned>(offsetof(WpnRigBin, anim_rots) + static_cast<size_t>(j) * sizeof(rb.anim_rots[0])),
            static_cast<unsigned>(sizeof(rb.anim_rots[0])));
        g += buf;
    }

    std::snprintf(buf, sizeof(buf),
        "\n  ],\n"
        "  \"accessors\": [\n"
        "    { \"bufferView\": 0, \"componentType\": 5126, \"count\": 8, \"type\": \"VEC3\" },\n"
        "    { \"bufferView\": 1, \"componentType\": 5126, \"count\": 8, \"type\": \"VEC2\" },\n"
        "    { \"bufferView\": 2, \"componentType\": 5123, \"count\": 8, \"type\": \"VEC4\" },\n"
        "    { \"bufferView\": 3, \"componentType\": 5126, \"count\": 8, \"type\": \"VEC4\" },\n"
        "    { \"bufferView\": 4, \"componentType\": 5123, \"count\": 36, \"type\": \"SCALAR\" },\n"
        "    { \"bufferView\": 5, \"componentType\": 5126, \"count\": %d, \"type\": \"MAT4\" },\n"
        "    { \"bufferView\": 6, \"componentType\": 5126, \"count\": %d, \"type\": \"SCALAR\" }",
        kNj, kKeys);
    g += buf;

    for (int j = 0; j < kNj; ++j) {
        std::snprintf(buf, sizeof(buf),
            ",\n    { \"bufferView\": %d, \"componentType\": 5126, \"count\": %d, \"type\": \"VEC4\" }",
            7 + j, kKeys);
        g += buf;
    }

    std::snprintf(buf, sizeof(buf),
        "\n  ],\n"
        "  \"materials\": [{ \"name\": \"%s\" }],\n"
        "  \"meshes\": [{\n"
        "    \"name\": \"wpn_mesh\",\n"
        "    \"primitives\": [{\n"
        "      \"attributes\": { \"POSITION\": 0, \"TEXCOORD_0\": 1, \"JOINTS_0\": 2, \"WEIGHTS_0\": 3 },\n"
        "      \"indices\": 4,\n"
        "      \"material\": 0\n"
        "    }]\n"
        "  }],\n"
        "  \"nodes\": [\n",
        mat_name);
    g += buf;

    for (int j = 0; j < kNj; ++j) {
        char jname[48];
        if (j == 0) std::snprintf(jname, sizeof(jname), "origin");
        else if (j == 5) std::snprintf(jname, sizeof(jname), "gun_barrel");
        else if (j == 6) std::snprintf(jname, sizeof(jname), "tag_sight");
        else std::snprintf(jname, sizeof(jname), "wpn_bone_%d", j);

        if (j == 6) {
            /* Off-axis sight bone on the weapon body for rig-backed ADS test! */
            std::snprintf(buf, sizeof(buf),
                "    { \"name\": \"%s\", \"translation\": [2.5, 1.8, -0.75]%s },\n",
                jname, (j + 1 < kNj) ? ", \"children\": [7]" : "");
        } else if (j + 1 < kNj) {
            std::snprintf(buf, sizeof(buf),
                "    { \"name\": \"%s\", \"children\": [%d] },\n", jname, j + 1);
        } else {
            std::snprintf(buf, sizeof(buf),
                "    { \"name\": \"%s\" },\n", jname);
        }
        g += buf;
    }
    std::snprintf(buf, sizeof(buf),
        "    { \"name\": \"mesh_root\", \"mesh\": 0, \"skin\": 0 }\n"
        "  ],\n"
        "  \"skins\": [{\n"
        "    \"inverseBindMatrices\": 5,\n"
        "    \"skeleton\": 0,\n"
        "    \"joints\": [0,1,2,3,4,5,6,7,8,9,10,11,12,13,14,15,16,17,18,19,20,21,22,23]\n"
        "  }],\n"
        "  \"animations\": [{\n"
        "    \"name\": \"bringup\",\n"
        "    \"samplers\": [\n");
    g += buf;

    for (int j = 0; j < kNj; ++j) {
        std::snprintf(buf, sizeof(buf),
            "      { \"input\": 6, \"interpolation\": \"STEP\", \"output\": %d }%s\n",
            7 + j, (j + 1 < kNj) ? "," : "");
        g += buf;
    }
    g += "    ],\n    \"channels\": [\n";
    for (int j = 0; j < kNj; ++j) {
        std::snprintf(buf, sizeof(buf),
            "      { \"sampler\": %d, \"target\": { \"node\": %d, \"path\": \"rotation\" } }%s\n",
            j, j, (j + 1 < kNj) ? "," : "");
        g += buf;
    }
    std::snprintf(buf, sizeof(buf),
        "    ]\n"
        "  }],\n"
        "  \"scenes\": [{ \"nodes\": [0, %d] }],\n"
        "  \"scene\": 0\n"
        "}\n",
        kNj);
    g += buf;

    if (!write_bytes_abs(gltf_path, g.data(), g.size())) return false;

    ensure_parent_dirs(out_skl);
    ensure_parent_dirs(out_mesh);
    ensure_parent_dirs(out_anim);

    df_diag_list_t diags{};
    df_diag_list_init(&diags);
    df_cook_model_req_t mreq{ DF_MODEL_SKELETAL_MD6, gltf_path, out_mesh, out_skl, mat_name, 1.0f, 0 };
    int ok = df_cook_model(&mreq, &diags);
    if (ok) {
        df_cook_model_req_t areq{ DF_MODEL_ANIM_MD6, gltf_path, out_anim, out_skl, nullptr, 1.0f, 0 };
        ok = df_cook_model(&areq, &diags);
    }
    if (!ok) dump_diags("cook_20frame_bringup_weapon_rig", &diags);
    df_diag_list_free(&diags);
    return ok == 1;
}

/* Big-endian / little-endian helpers for synthesizing a 24-joint external humanoid .bmd6skl */
static void put_be16(uint8_t *p, unsigned v) { p[0] = static_cast<uint8_t>(v >> 8); p[1] = static_cast<uint8_t>(v & 0xFFu); }
static void put_be32(uint8_t *p, uint32_t v) {
    p[0] = static_cast<uint8_t>(v >> 24); p[1] = static_cast<uint8_t>((v >> 16) & 0xFFu);
    p[2] = static_cast<uint8_t>((v >> 8) & 0xFFu); p[3] = static_cast<uint8_t>(v & 0xFFu);
}
static void put_le32(uint8_t *p, uint32_t v) {
    p[0] = static_cast<uint8_t>(v & 0xFFu); p[1] = static_cast<uint8_t>((v >> 8) & 0xFFu);
    p[2] = static_cast<uint8_t>((v >> 16) & 0xFFu); p[3] = static_cast<uint8_t>(v >> 24);
}
static void put_bef(uint8_t *p, float f) { uint32_t u = 0; std::memcpy(&u, &f, 4); put_be32(p, u); }

/* Synthesize a valid 24-joint external humanoid .bmd6skl mixing UE4, ValveBiped, Bip01, and CoD bone aliases */
static bool emit_external_humanoid_bmd6skl_24(const char *abs_path)
{
    static const struct { const char *name; int16_t parent; } kJoints[24] = {
        { "j_mainroot",              -1 },
        { "pelvis",                   0 },
        { "spine_01",                 1 },
        { "spine_02",                 2 },
        { "spine_03",                 3 },
        { "clavicle_l",               4 },
        { "j_shoulder_le",            5 },
        { "lowerarm_l",               6 },
        { "hand_l",                   7 },
        { "clavicle_r",               4 },
        { "upperarm_r",               9 },
        { "j_elbow_ri",              10 },
        { "j_wrist_ri",              11 },
        { "neck_01",                  4 },
        { "j_head",                  13 },
        { "ValveBiped.Bip01_L_Thigh", 1 },
        { "ValveBiped.Bip01_L_Calf", 15 },
        { "ValveBiped.Bip01_L_Foot", 16 },
        { "ball_l",                  17 },
        { "Bip01_R_Thigh",            1 },
        { "Bip01_R_Calf",            19 },
        { "Bip01_R_Foot",            20 },
        { "Bip01_R_Toe0",            21 },
        { "tag_camera",               0 }
    };

    const uint32_t nj = 24u;
    const uint32_t pj = 24u; /* multiple of 8, nj >= 24 SIMD-safe */
    const uint32_t base = 64u;
    const uint32_t ptbl = base + pj * 0x28u;
    const uint32_t htbl = ptbl + pj * 2u;
    const uint32_t utbl = htbl + pj * 2u;
    const uint32_t w0_off = utbl;
    const uint32_t w2_off = w0_off + pj;
    const uint32_t users_at = w2_off + pj;
    const uint32_t inv_off = (users_at + 15u) & ~15u;
    const uint32_t data_sz = inv_off + pj * 48u;

    std::vector<uint8_t> buf(12 + data_sz + 2048, 0u);
    std::memcpy(buf.data(), "\x0e\x02\x53\x4d", 4);
    put_be32(buf.data() + 4, 1);
    put_be32(buf.data() + 8, data_sz);

    uint8_t *b = buf.data() + 12;
    put_be16(b + 0, static_cast<unsigned>(data_sz));
    put_be16(b + 2, nj);
    put_be16(b + 4, 0);
    put_be16(b + 6, 8090);
    put_be16(b + 8, base);
    put_be16(b + 10, inv_off);
    put_be16(b + 12, ptbl);
    put_be16(b + 14, htbl);
    put_be16(b + 16, utbl);
    const uint16_t jw[8] = {
        static_cast<uint16_t>(w0_off), static_cast<uint16_t>(w2_off), static_cast<uint16_t>(w2_off),
        static_cast<uint16_t>(users_at), static_cast<uint16_t>(users_at), static_cast<uint16_t>(users_at),
        static_cast<uint16_t>(users_at), static_cast<uint16_t>(users_at)
    };
    for (int i = 0; i < 8; ++i) put_be16(b + 18 + i * 2, jw[i]);
    for (int i = 0; i < 8; ++i) put_be16(b + 34 + i * 2, static_cast<unsigned>(users_at));

    for (unsigned j = 0; j < nj; ++j) {
        put_bef(b + base + j * 16 + 12, 1.0f);               /* local quat w = 1 */
        put_bef(b + base + pj * 16 + j * 12 + 0, 1.0f);      /* scale x = 1 */
        put_bef(b + base + pj * 16 + j * 12 + 4, 1.0f);      /* scale y = 1 */
        put_bef(b + base + pj * 16 + j * 12 + 8, 1.0f);      /* scale z = 1 */
        put_bef(b + base + pj * 28 + j * 12 + 8, static_cast<float>(j) * 3.0f);
        put_be16(b + ptbl + j * 2, static_cast<unsigned>(static_cast<uint16_t>(kJoints[j].parent)));
        b[w0_off + j] = 255u;
        b[w2_off + j] = (j >= 2u && j <= 14u) ? 255u : 0u;
        /* 3x4 identity inverse-bind matrix */
        uint8_t *ib = b + inv_off + j * 48;
        put_bef(ib + 0, 1.0f);
        put_bef(ib + 20, 1.0f);
        put_bef(ib + 40, 1.0f);
    }

    size_t pos = 12 + data_sz;
    for (unsigned j = 0; j < pj; ++j) {
        uint32_t sl = static_cast<uint32_t>(std::strlen(kJoints[j].name));
        put_le32(buf.data() + pos, sl);
        std::memcpy(buf.data() + pos + 4, kJoints[j].name, sl);
        pos += 4 + sl;
    }
    std::memcpy(buf.data() + pos, "\x0e\x02\x53\x4d", 4);
    pos += 4;
    return write_bytes_abs(abs_path, buf.data(), pos);
}

int main(void)
{
    char tmp_base[MAX_PATH];
    GetTempPathA(static_cast<DWORD>(sizeof(tmp_base)), tmp_base);

    char root_dir[MAX_PATH + 64];
    std::snprintf(root_dir, sizeof(root_dir), "%sdf_wb_wpn_skins_test_%lu",
                  tmp_base, static_cast<unsigned long>(GetCurrentProcessId()));
    remove_tree_ascii(root_dir);

    df_core_ctx_t core{};
    df_diag_list_t init_diags{};
    df_diag_list_init(&init_diags);
    CHECK(df_core_init(&core, nullptr, nullptr, &init_diags) == 1, "df_core_init succeeded");
    df_diag_list_free(&init_diags);

    df_coedit_bus_t *bus = nullptr;

    /* =========================================================================
     * TEST 1: Analytical idQuat ADS Iron-Sight Auto-Centering Solver (< 1e-4)
     * ========================================================================= */
    {
        char mod_t1[1200];
        std::snprintf(mod_t1, sizeof(mod_t1), "%s\\t1_ads_mod", root_dir);

        const char *params_ads =
            "{"
            "  \"name\": \"precision_carbine\","
            "  \"eye_relief_x\": 14.5,"
            "  \"sight_pos\": [4.35, -2.80, 3.65],"
            "  \"sight_angles_pyr\": [-6.5, 4.25, -11.75],"
            "  \"hip_pos\": [8.0, -5.5, -4.0],"
            "  \"hip_angles_pyr\": [1.5, -2.0, 3.0]"
            "}";

        char *res_json = nullptr;
        df_diag_list_t diags{};
        df_diag_list_init(&diags);
        int ok = df_wb_dispatch(&core, bus, mod_t1, "weapons", "solve_ads_sight", params_ads, &res_json, &diags);
        if (!ok) dump_diags("Test1_ADS", &diags);
        CHECK(ok == 1 && res_json != nullptr, "Test 1a: solve_ads_sight succeeded via df_wb_dispatch");

        std::string rstr = res_json ? res_json : "";
        std::free(res_json);
        df_diag_list_free(&diags);

        double residual = 1.0, yz_res = 1.0;
        double aligned_pos[3]{}, aligned_fwd[3]{}, aligned_up[3]{}, ads_quat[4]{};
        CHECK(extract_json_num(rstr, "residual", residual), "Test 1a: extracted residual");
        CHECK(residual < 1e-4, "Test 1a: Analytical idQuat ADS sight solver residual < 1e-4");
        CHECK(extract_json_num(rstr, "crosshair_yz_residual", yz_res) && yz_res < 1e-4,
              "Test 1a: tag_sight centered coaxially on crosshair ray (y=0, z=0) within < 1e-4");
        CHECK(extract_json_num_arr(rstr, "aligned_sight_pos", aligned_pos, 3) &&
              std::fabs(aligned_pos[0] - 14.5) < 1e-4 &&
              std::fabs(aligned_pos[1]) < 1e-4 &&
              std::fabs(aligned_pos[2]) < 1e-4,
              "Test 1a: aligned_sight_pos sits at (14.5, 0.0, 0.0)");
        CHECK(extract_json_num_arr(rstr, "aligned_forward", aligned_fwd, 3) &&
              std::fabs(aligned_fwd[0] - 1.0) < 1e-4 &&
              std::fabs(aligned_fwd[1]) < 1e-4 &&
              std::fabs(aligned_fwd[2]) < 1e-4,
              "Test 1a: aligned barrel/sight forward axis matches camera +X (1, 0, 0)");
        CHECK(extract_json_num_arr(rstr, "aligned_up", aligned_up, 3) &&
              std::fabs(aligned_up[0]) < 1e-4 &&
              std::fabs(aligned_up[1]) < 1e-4 &&
              std::fabs(aligned_up[2] - 1.0) < 1e-4,
              "Test 1a: aligned sight up axis matches camera +Z (0, 0, 1)");
        CHECK(extract_json_num_arr(rstr, "ads_quat", ads_quat, 4) && ads_quat[3] >= 0.0,
              "Test 1a: solved idQuat canonicalized to hemisphere w >= 0");

        std::string saved_rec = read_text_rel(mod_t1, ".studio/recipes/weapons/precision_carbine.weapon.json");
        CHECK(saved_rec.find("\"ads_offset_xyz\"") != std::string::npos &&
              saved_rec.find("\"ads_angles_pyr\"") != std::string::npos,
              "Test 1a: persisted solved ADS parameters to .studio/recipes/weapons/<name>.weapon.json");
    }

    /* =========================================================================
     * TEST 2: Barrel-Pitch Timeline Solver (-63 deg frames 0..9 -> 0 deg frames 10..19)
     *         + df_render_sheet(DF_SHEET_WEAPON, --assert) with 0 RSH_PREMATURE_FLOOR_MUZZLE_PITCH
     * ========================================================================= */
    {
        char mod_t2[1200], src_t2[1200], skl_p[1200], mesh_p[1200], anim_p[1200], out_png[1200], out_json[1200];
        std::snprintf(mod_t2,  sizeof(mod_t2),  "%s\\t2_pitch_mod", root_dir);
        std::snprintf(src_t2,  sizeof(src_t2),  "%s\\t2_gltf_src", root_dir);
        std::snprintf(skl_p,   sizeof(skl_p),   "%s\\meshes\\tactical_sg.bmd6skl", mod_t2);
        std::snprintf(mesh_p,  sizeof(mesh_p),  "%s\\meshes\\tactical_sg.bmd6model", mod_t2);
        std::snprintf(anim_p,  sizeof(anim_p),  "%s\\animations\\tactical_sg_bringup.bmd6anim", mod_t2);
        std::snprintf(out_png, sizeof(out_png), "%s\\t2_out\\weapon_sheet.png", root_dir);
        std::snprintf(out_json,sizeof(out_json),"%s\\t2_out\\weapon_sheet.json", root_dir);

        write_text_rel(mod_t2, "mod.json",
            "{\n"
            "  \"name\": \"Barrel Pitch Verification Mod\",\n"
            "  \"author\": \"Doomforge\",\n"
            "  \"snapmap-plus\": { \"format\": 2, \"salt\": \"wbwpnt02\" }\n"
            "}\n");

        CHECK(cook_20frame_bringup_weapon_rig(src_t2, skl_p, mesh_p, anim_p, "materials/wpn_sg_mat"),
              "Test 2: cooked 20-frame weapon rig (-63 deg frames 0..9, 0 deg frames 10..19)");

        /* First also test rig-backed solve_ads_sight on the cooked .bmd6skl + .bmd6anim tag_sight bone! */
        {
            char *ads_rig_json = nullptr;
            df_diag_list_t adiags{};
            df_diag_list_init(&adiags);
            int aok = df_wb_dispatch(&core, bus, mod_t2, "weapons", "solve_ads_sight",
                                     "{\"name\":\"tactical_sg\",\"skl_path\":\"meshes/tactical_sg.bmd6skl\","
                                     "\"ads_anim\":\"animations/tactical_sg_bringup.bmd6anim\",\"pose_frame\":12,"
                                     "\"sight_tag\":\"tag_sight\",\"eye_relief_x\":11.0}",
                                     &ads_rig_json, &adiags);
            CHECK(aok == 1 && ads_rig_json != nullptr, "Test 1b: rig-backed solve_ads_sight on .bmd6skl + .bmd6anim succeeded");
            std::string ar = ads_rig_json ? ads_rig_json : "";
            std::free(ads_rig_json);
            df_diag_list_free(&adiags);
            double r_rig = 1.0;
            CHECK(ar.find("\"resolved_from_rig\":true") != std::string::npos &&
                  extract_json_num(ar, "residual", r_rig) && r_rig < 1e-4,
                  "Test 1b: rig-backed tag_sight solved to < 1e-4 crosshair residual");
        }

        /* Verify ungated frame-0 trigger WOULD trip RSH_PREMATURE_FLOOR_MUZZLE_PITCH (-63 deg < -35 deg) */
        write_text_rel(mod_t2, "meshes/tactical_sg.md6.decl",
            "{\n"
            "\tinit {\n"
            "\t\tmesh \"meshes/tactical_sg.md6mesh\"\n"
            "\t}\n"
            "\tprops {\n"
            "\t\tprop \"_info\" {\n"
            "\t\t\ttag \"tag_flash\" {\n"
            "\t\t\t\tparent \"gun_barrel\"\n"
            "\t\t\t}\n"
            "\t\t}\n"
            "\t}\n"
            "\tevents {\n"
            "\t\tanim \"animations/tactical_sg_bringup.md6anim\" {\n"
            "\t\t\tframe 0 ae_aIPullTrigger \"fire\"\n"
            "\t\t}\n"
            "\t}\n"
            "}\n");

        {
            df_render_sheet_req_t bad_req{};
            bad_req.mod_dir = mod_t2;
            bad_req.preset = DF_SHEET_WEAPON;
            bad_req.debug_mode = DF_VIEW_LIT_PBR;
            bad_req.out_png_path = out_png;
            bad_req.out_json_path = out_json;
            bad_req.run_assertions = 1;
            bad_req.prefer_warp = 1;
            bad_req.tile_width = 320;
            bad_req.tile_height = 240;

            df_render_sheet_report_t bad_rep{};
            df_diag_list_t bdiags{};
            df_diag_list_init(&bdiags);
            int bok = df_render_sheet(&core, &bad_req, &bad_rep, &bdiags);
            CHECK(bok == 0 && bad_rep.passed == 0 && has_diag_code(&bdiags, "RSH_PREMATURE_FLOOR_MUZZLE_PITCH"),
                  "Test 2 pre-check: ungated frame 0 (-63 deg) caught RSH_PREMATURE_FLOOR_MUZZLE_PITCH");
            df_diag_list_free(&bdiags);
        }

        Sleep(20); /* Ensure mtime advances past render_scene_loader fingerprint cache */

        /* Now invoke solve_barrel_pitch + cook_weapon */
        char *pitch_json = nullptr;
        df_diag_list_t pdiags{};
        df_diag_list_init(&pdiags);
        int pok = df_wb_dispatch(&core, bus, mod_t2, "weapons", "solve_barrel_pitch",
                                 "{"
                                 "  \"name\": \"tactical_sg\","
                                 "  \"skl_path\": \"meshes/tactical_sg.bmd6skl\","
                                 "  \"bringup_anim\": \"animations/tactical_sg_bringup.bmd6anim\","
                                 "  \"muzzle_tag\": \"tag_flash\","
                                 "  \"max_pitch_deg\": 10.0,"
                                 "  \"cook_after_solve\": true"
                                 "}",
                                 &pitch_json, &pdiags);
        if (!pok) dump_diags("Test2_Pitch", &pdiags);
        CHECK(pok == 1 && pitch_json != nullptr, "Test 2: solve_barrel_pitch succeeded");

        std::string pstr = pitch_json ? pitch_json : "";
        std::free(pitch_json);
        df_diag_list_free(&pdiags);

        double ready_f = -1.0, floor_cnt = -1.0, min_pitch = 0.0, ready_pitch = 999.0, num_f = 0.0;
        CHECK(extract_json_num(pstr, "num_frames", num_f) && static_cast<int>(num_f) == 20,
              "Test 2: bringup clip has num_frames == 20");
        CHECK(extract_json_num(pstr, "aim_ready_frame", ready_f) && static_cast<int>(ready_f) == 10,
              "Test 2: Barrel-Pitch Timeline Solver solved exact aim_ready_frame == 10");
        CHECK(extract_json_num(pstr, "floor_hazard_frames", floor_cnt) && static_cast<int>(floor_cnt) == 10,
              "Test 2: flagged all 10 downward floor-pointing frames (frames 0..9)");
        CHECK(extract_json_num(pstr, "min_pitch_deg", min_pitch) && std::fabs(min_pitch - (-63.0)) < 1.5,
              "Test 2: measured -63 deg downward bringup floor pitch");
        CHECK(extract_json_num(pstr, "ready_pitch_deg", ready_pitch) && std::fabs(ready_pitch) <= 10.0,
              "Test 2: ready_pitch_deg at frame 10 is level (|pitch| <= 10 deg)");

        /* Verify generated Lua fire guard & weapon decl contain the solved readiness gate */
        std::string wpn_lua = read_text_rel(mod_t2, "scripts/weapon_tactical_sg.lua");
        std::string wpn_decl = read_text_rel(mod_t2, "entities/tactical_sg.decl");
        CHECK(wpn_lua.find("AIM_READY_FRAME = 10") != std::string::npos &&
              wpn_decl.find("equipAimReadyFrame = 10;") != std::string::npos,
              "Test 2: readiness gate written to both weapon decl and generated Lua fire guard");

        /* Verify df_render_sheet (DF_SHEET_WEAPON, --assert) passes with 0 RSH_PREMATURE_FLOOR_MUZZLE_PITCH */
        for (int warp = 0; warp <= 1; ++warp) {
            df_render_sheet_req_t req{};
            req.mod_dir = mod_t2;
            req.preset = DF_SHEET_WEAPON;
            req.debug_mode = DF_VIEW_LIT_PBR;
            req.out_png_path = out_png;
            req.out_json_path = out_json;
            req.run_assertions = 1;
            req.prefer_warp = warp;
            req.tile_width = 320;
            req.tile_height = 240;

            df_render_sheet_report_t rep{};
            df_diag_list_t rdiags{};
            df_diag_list_init(&rdiags);
            int rok = df_render_sheet(&core, &req, &rep, &rdiags);
            if (!rok) dump_diags(warp ? "Test2_RenderWARP" : "Test2_RenderGPU", &rdiags);
            CHECK(rok == 1 && rep.passed == 1 && rep.anomaly_count == 0,
                  "Test 2: df_render_sheet(DF_SHEET_WEAPON, --assert) passed cleanly after solve_barrel_pitch");
            CHECK(!has_diag_code(&rdiags, "RSH_PREMATURE_FLOOR_MUZZLE_PITCH"),
                  "Test 2: 0 RSH_PREMATURE_FLOOR_MUZZLE_PITCH errors");
            CHECK(rep.first_fire_muzzle_pitch_deg >= -10.0,
                  "Test 2: first_fire_muzzle_pitch_deg is level (>= -10.0 deg)");
            df_diag_list_free(&rdiags);
        }
    }

    /* =========================================================================
     * TEST 3: cook_weapon + cheatkeep Co-op Ammo Matrix Auto-Heal + df_audit_mod
     *         + 2-Peer df_sim_mod (coop_peers = 2)
     * ========================================================================= */
    char mod_t3[1200];
    std::snprintf(mod_t3, sizeof(mod_t3), "%s\\t3_coop_wpn_mod", root_dir);
    {
        write_text_rel(mod_t3, "mod.json",
            "{\n"
            "  \"name\": \"Co-op Weapon & Skin Audit Mod\",\n"
            "  \"author\": \"Doomforge\",\n"
            "  \"snapmap-plus\": { \"format\": 2, \"salt\": \"wbwpnt03\" }\n"
            "}\n");

        /* Intentionally pass valid_ammo_clips WITHOUT initial ammo ("cells") to verify cheatkeep auto-heal! */
        const char *cook_params =
            "{"
            "  \"name\": \"arc_repeater\","
            "  \"label\": \"Arc Repeater\","
            "  \"hold_pose\": \"shotgun\","
            "  \"slot\": \"plasma\","
            "  \"ammo\": \"ammo/sharedammopool/cells\","
            "  \"clip\": 24,"
            "  \"starting_ammo\": 96,"
            "  \"max_ammo\": 240,"
            "  \"fire_interval\": 0.15,"
            "  \"valid_ammo_clips\": ["
            "    { \"valid_ammo_decl\": \"ammo/sharedammopool/rockets\", \"clip_size\": 6 }"
            "  ]"
            "}";

        char *cook_json = nullptr;
        df_diag_list_t cdiags{};
        df_diag_list_init(&cdiags);
        int cok = df_wb_dispatch(&core, bus, mod_t3, "weapons", "cook_weapon", cook_params, &cook_json, &cdiags);
        if (!cok) dump_diags("Test3_CookWeapon", &cdiags);
        CHECK(cok == 1 && cook_json != nullptr, "Test 3: cook_weapon succeeded");

        std::string cstr = cook_json ? cook_json : "";
        std::free(cook_json);
        df_diag_list_free(&cdiags);

        CHECK(cstr.find("\"ammo_matrix_auto_healed\":true") != std::string::npos,
              "Test 3: cook_weapon detected & auto-healed mismatched valid_ammo_clips matrix");
        CHECK(cstr.find("\"weapon_anim_set\":\"WEAPONANIM_SHOTGUN\"") != std::string::npos,
              "Test 3: mapped 3P co-op hold_pose 'shotgun' -> WEAPONANIM_SHOTGUN");

        std::string decl_txt = read_text_rel(mod_t3, "entities/arc_repeater.decl");
        CHECK(decl_txt.find("initialAmmoDecl = \"ammo/player/coop/loadout/plasma_rifle_mp_base\";") != std::string::npos &&
              decl_txt.find("item[0] = {\n\t\t\t\tvalidAmmoDecl = \"ammo/player/coop/loadout/plasma_rifle_mp_base\";") != std::string::npos &&
              decl_txt.find("item[1] = {\n\t\t\t\tvalidAmmoDecl = \"ammo/player/coop/loadout/rocket_launcher_mp_base\";") != std::string::npos &&
              decl_txt.find("num = 2;") != std::string::npos,
              "Test 3: validAmmoClips item[0] equals normalized SnapMap initialAmmoDecl with exact num = 2");

        /* Full 7-layer df_audit_mod (including Layer 1 sh_mb_build + Layer 6 2-peer co-op sim!) */
        df_audit_opts_t aopts{};
        aopts.check_coop = 1;
        aopts.check_all_installed = 0;
        aopts.apply_safe_fixes = 0;
        aopts.max_layer = 7;

        df_audit_report_t arep{};
        df_diag_list_t adiags{};
        df_diag_list_init(&adiags);
        int aok = df_audit_mod(&core, mod_t3, &aopts, &arep, &adiags);
        if (!aok) dump_diags("Test3_Audit", &adiags);
        CHECK(aok == 1 && arep.passed == 1 && adiags.error_count == 0,
              "Test 3: cook_weapon passed all 7 layers of df_audit_mod with 0 errors");
        CHECK(!has_diag_code(&adiags, "L6_CHEAT_AMMO_DECL_MISMATCH"),
              "Test 3: 0 L6_CHEAT_AMMO_DECL_MISMATCH errors in df_audit_mod");
        df_diag_list_free(&adiags);

        /* Explicit 2-peer df_sim_mod (coop_peers = 2) with packet loss & reorder */
        df_sim_opts_t sopts{};
        sopts.ticks = 90;
        sopts.coop_peers = 2;
        sopts.packet_loss_pct = 20;
        sopts.reorder_pct = 25;
        sopts.seed = 0x51A1C009u;

        df_sim_report_t srep{};
        df_diag_list_t sdiags{};
        df_diag_list_init(&sdiags);
        int sok = df_sim_mod(&core, mod_t3, &sopts, &srep, &sdiags);
        if (!sok) dump_diags("Test3_Sim2Peer", &sdiags);
        CHECK(sok == 1 && srep.passed == 1, "Test 3: 2-peer df_sim_mod (coop_peers = 2) passed on cooked weapon");
        CHECK(srep.cheat_guard_faults == 0 && srep.coop_desync_faults == 0,
              "Test 3: 0 cheatkeep faults and 0 co-op desync faults");
        CHECK(!has_diag_code(&sdiags, "L6_CHEAT_AMMO_DECL_MISMATCH") &&
              !has_diag_code(&sdiags, "L5_PREMATURE_EQUIP_FIRE"),
              "Test 3: 0 cheatkeep ammo mismatch or premature fire diagnostics in 2-peer sim");
        df_diag_list_free(&sdiags);
    }

    /* =========================================================================
     * TEST 4: 91-Joint MP/Co-op Player Skin Bone Remapper + cook_skin + df_audit_mod
     * ========================================================================= */
    {
        char mod_t4[1200], skl_t4[1200];
        std::snprintf(mod_t4, sizeof(mod_t4), "%s\\t4_mp_skin_mod", root_dir);
        std::snprintf(skl_t4, sizeof(skl_t4), "%s\\meshes\\skins\\striker_ext.bmd6skl", mod_t4);

        write_text_rel(mod_t4, "mod.json",
            "{\n"
            "  \"name\": \"91-Joint MP Player Skin Verification Mod\",\n"
            "  \"author\": \"Doomforge\",\n"
            "  \"snapmap-plus\": { \"format\": 2, \"salt\": \"wbsknt04\" }\n"
            "}\n");

        CHECK(emit_external_humanoid_bmd6skl_24(skl_t4),
              "Test 4: synthesized 24-joint external humanoid .bmd6skl (UE4 + ValveBiped + Bip01 + CoD aliases)");

        char *remap_json = nullptr;
        df_diag_list_t rdiags{};
        df_diag_list_init(&rdiags);
        int rok = df_wb_dispatch(&core, bus, mod_t4, "skins", "remap_skin_joints",
                                 "{"
                                 "  \"name\": \"uac_vanguard\","
                                 "  \"skl_path\": \"meshes/skins/striker_ext.bmd6skl\""
                                 "}",
                                 &remap_json, &rdiags);
        if (!rok) dump_diags("Test4_Remap", &rdiags);
        CHECK(rok == 1 && remap_json != nullptr, "Test 4: remap_skin_joints succeeded");

        std::string rstr = remap_json ? remap_json : "";
        std::free(remap_json);
        df_diag_list_free(&rdiags);

        double canon_cnt = 0, src_cnt = 0, mapped_cnt = 0, unmapped_cnt = 99, core_cov = 0, core_tot = -1;
        CHECK(extract_json_num(rstr, "canonical_joint_count", canon_cnt) && static_cast<int>(canon_cnt) == 91,
              "Test 4: canonical MP player rig reports 91 joints");
        CHECK(extract_json_num(rstr, "source_joint_count", src_cnt) && static_cast<int>(src_cnt) == 24 &&
              extract_json_num(rstr, "mapped_joint_count", mapped_cnt) && static_cast<int>(mapped_cnt) == 24 &&
              extract_json_num(rstr, "unmapped_joint_count", unmapped_cnt) && static_cast<int>(unmapped_cnt) == 0,
              "Test 4: auto-remapped all 24 UE4/ValveBiped/Bip01/CoD aliases with 0 unmapped bones");
        CHECK(extract_json_num(rstr, "core_covered_count", core_cov) &&
              extract_json_num(rstr, "core_total_count", core_tot) &&
              static_cast<int>(core_cov) == static_cast<int>(core_tot),
              "Test 4: 100% of core humanoid 1P/3P MP joints covered");
        CHECK(rstr.find("\"pelvis\":\"hips\"") != std::string::npos &&
              rstr.find("\"spine_01\":\"spine\"") != std::string::npos &&
              rstr.find("\"spine_02\":\"spine1\"") != std::string::npos &&
              rstr.find("\"spine_03\":\"spine2\"") != std::string::npos &&
              rstr.find("\"clavicle_l\":\"leftshoulder_body\"") != std::string::npos &&
              rstr.find("\"j_shoulder_le\":\"leftarm\"") != std::string::npos &&
              rstr.find("\"lowerarm_l\":\"leftforearm\"") != std::string::npos &&
              rstr.find("\"hand_l\":\"lefthand\"") != std::string::npos &&
              rstr.find("\"j_wrist_ri\":\"righthand\"") != std::string::npos &&
              rstr.find("\"j_head\":\"head\"") != std::string::npos &&
              rstr.find("\"ValveBiped.Bip01_L_Thigh\":\"leftupleg\"") != std::string::npos &&
              rstr.find("\"Bip01_R_Foot\":\"rightfoot\"") != std::string::npos,
              "Test 4: verified exact canonical 91-joint MP alias targets");
        CHECK(rstr.find("\"fp_tp_coop_parity_ok\":true") != std::string::npos,
              "Test 4: 1P hands vs 3P armor co-op parity validated");

        /* Cook skin -> player/skins/uac_vanguard.decl + 3P carrier -> audit all 7 layers! */
        char *scook_json = nullptr;
        df_diag_list_t sdiags{};
        df_diag_list_init(&sdiags);
        int scok = df_wb_dispatch(&core, bus, mod_t4, "skins", "cook_skin",
                                  "{"
                                  "  \"name\": \"uac_vanguard\","
                                  "  \"label\": \"UAC Vanguard Co-op Armor\","
                                  "  \"fallback\": \"praetor\","
                                  "  \"skl_path\": \"meshes/skins/striker_ext.bmd6skl\""
                                  "}",
                                  &scook_json, &sdiags);
        if (!scok) dump_diags("Test4_CookSkin", &sdiags);
        CHECK(scok == 1 && scook_json != nullptr, "Test 4: cook_skin succeeded");
        std::free(scook_json);
        df_diag_list_free(&sdiags);

        std::string skin_decl = read_text_rel(mod_t4, "player/skins/uac_vanguard.decl");
        CHECK(skin_decl.find("type player_skin") != std::string::npos &&
              skin_decl.find("name \"UAC Vanguard Co-op Armor\"") != std::string::npos &&
              skin_decl.find("fallback \"praetor\"") != std::string::npos &&
              skin_decl.find("third_person \"entities/skins/uac_vanguard_tp\"") != std::string::npos,
              "Test 4: emitted valid Rule-46 player/skins/uac_vanguard.decl");

        /* Remove unreferenced raw .bmd6skl test input before bundle closure check OR keep .md6.decl paired?
         * Wait: let's check whether an unreferenced meshes/skins/striker_ext.bmd6skl passes df_audit_mod! */
        df_audit_opts_t aopts{ 1, 0, 0, 7 };
        df_audit_report_t arep{};
        df_diag_list_t adiags{};
        df_diag_list_init(&adiags);
        int aok = df_audit_mod(&core, mod_t4, &aopts, &arep, &adiags);
        if (!aok) dump_diags("Test4_AuditSkin", &adiags);
        CHECK(aok == 1 && arep.passed == 1 && adiags.error_count == 0,
              "Test 4: cooked 91-joint MP player skin passed all 7 layers of df_audit_mod with 0 errors");
        df_diag_list_free(&adiags);
    }

    /* =========================================================================
     * TEST 5: 3-Way CST Re-Cook Preserves Hand-Edited Weapon Stats & '//' Comments
     *         + 1-Keystroke Ctrl+Z Undo Verification
     * ========================================================================= */
    {
        std::string orig_decl = read_text_rel(mod_t3, "entities/arc_repeater.decl");
        CHECK(!orig_decl.empty(), "Test 5: read initial entities/arc_repeater.decl");

        /* Simulate a weapon author hand-editing stats & adding '//' comments directly in the text editor */
        std::string hand_edited = orig_decl;
        size_t p_fi = hand_edited.find("fire_interval 150.0");
        CHECK(p_fi != std::string::npos, "Test 5: located fire_interval in initial decl");
        if (p_fi != std::string::npos) {
            hand_edited.replace(p_fi, std::strlen("fire_interval 150.0"),
                                "// Author hand-tuned rapid fire cadence for Nightmare Co-op\n\tfire_interval 75.0");
        }
        size_t p_ma = hand_edited.find("maxAmmo = 240;");
        CHECK(p_ma != std::string::npos, "Test 5: located maxAmmo in initial decl");
        if (p_ma != std::string::npos) {
            hand_edited.replace(p_ma, std::strlen("maxAmmo = 240;"),
                                "// Custom co-op battery reserve tuning\n\t\tmaxAmmo = 275;");
        }
        CHECK(write_text_rel(mod_t3, "entities/arc_repeater.decl", hand_edited.c_str()),
              "Test 5: wrote hand-edited stats and '//' comments to entities/arc_repeater.decl");

        /* Re-cook weapon from workbench updating DIFFERENT properties (hold_pose -> heavy, ads_fov -> 46.5) */
        char *recook_json = nullptr;
        df_diag_list_t rcdiags{};
        df_diag_list_init(&rcdiags);
        int rcok = df_wb_dispatch(&core, bus, mod_t3, "weapons", "cook_weapon",
                                  "{"
                                  "  \"name\": \"arc_repeater\","
                                  "  \"hold_pose\": \"heavy\","
                                  "  \"ads_fov\": 46.5"
                                  "}",
                                  &recook_json, &rcdiags);
        if (!rcok) dump_diags("Test5_Recook", &rcdiags);
        CHECK(rcok == 1 && recook_json != nullptr, "Test 5: 3-way CST re-cook succeeded");
        std::free(recook_json);
        df_diag_list_free(&rcdiags);

        std::string merged_decl = read_text_rel(mod_t3, "entities/arc_repeater.decl");
        CHECK(merged_decl.find("WEAPONANIM_CHARGEBALL") != std::string::npos &&
              merged_decl.find("zoomedFOV = 46.50;") != std::string::npos,
              "Test 5: 3-way CST re-cook applied newly cooked hold_pose & zoomedFOV changes");
        CHECK(merged_decl.find("fire_interval 75.0") != std::string::npos &&
              merged_decl.find("maxAmmo = 275;") != std::string::npos,
              "Test 5: 3-way CST re-cook preserved hand-edited weapon stats (fire_interval & maxAmmo)");
        CHECK(merged_decl.find("// Author hand-tuned rapid fire cadence for Nightmare Co-op") != std::string::npos &&
              merged_decl.find("// Custom co-op battery reserve tuning") != std::string::npos,
              "Test 5: 3-way CST re-cook preserved hand-authored '//' comments verbatim");

        /* Verify merged decl still passes full 7-layer df_audit_mod */
        df_audit_opts_t aopts{ 1, 0, 0, 7 };
        df_audit_report_t arep{};
        df_diag_list_t adiags{};
        df_diag_list_init(&adiags);
        int aok = df_audit_mod(&core, mod_t3, &aopts, &arep, &adiags);
        if (!aok) dump_diags("Test5_AuditMerged", &adiags);
        CHECK(aok == 1 && arep.passed == 1 && adiags.error_count == 0,
              "Test 5: 3-way CST merged weapon decl passes all 7 layers of df_audit_mod");
        df_diag_list_free(&adiags);

        /* Verify transactional Ctrl+Z undo rolls back lua + decl writes cleanly */
        char undone_rel[260]{};
        df_diag_list_t udiags{};
        df_diag_list_init(&udiags);
        /* Undo Lua write, then undo Decl write */
        CHECK(df_coedit_undo(bus, mod_t3, undone_rel, sizeof(undone_rel), &udiags) == 1,
              "Test 5: first Ctrl+Z undo (Lua script) succeeded");
        CHECK(df_coedit_undo(bus, mod_t3, undone_rel, sizeof(undone_rel), &udiags) == 1,
              "Test 5: second Ctrl+Z undo (weapon decl) succeeded");
        df_diag_list_free(&udiags);

        std::string after_undo = read_text_rel(mod_t3, "entities/arc_repeater.decl");
        CHECK(after_undo == hand_edited,
              "Test 5: Ctrl+Z transactional undo restored exact pre-recook hand-edited entities/arc_repeater.decl");

        /* Re-apply (redo) so mod_t3 stays at latest cooked state, and verify list/inspect & all 6 hold poses */
        df_diag_list_t rdiags2{};
        df_diag_list_init(&rdiags2);
        CHECK(df_coedit_redo(bus, mod_t3, undone_rel, sizeof(undone_rel), &rdiags2) == 1 &&
              df_coedit_redo(bus, mod_t3, undone_rel, sizeof(undone_rel), &rdiags2) == 1,
              "Test 5: Ctrl+Y transactional redo restored merged weapon decl + Lua script");
        df_diag_list_free(&rdiags2);

        char *list_json = nullptr;
        df_diag_list_t ldiags{};
        df_diag_list_init(&ldiags);
        CHECK(df_wb_dispatch(&core, bus, mod_t3, "weapons", "list_weapons", "{}", &list_json, &ldiags) == 1 &&
              list_json != nullptr && std::strstr(list_json, "arc_repeater") != nullptr,
              "Test 5: list_weapons enumerates cooked weapon recipe & decl");
        std::free(list_json);
        df_diag_list_free(&ldiags);

        static const struct { const char *pose; const char *anim; } kPoses[6] = {
            { "rifle",    "WEAPONANIM_RIFLE" },
            { "pistol",   "WEAPONANIM_PISTOL" },
            { "shotgun",  "WEAPONANIM_SHOTGUN" },
            { "heavy",    "WEAPONANIM_CHARGEBALL" },
            { "chaingun", "WEAPONANIM_CHAINGUN" },
            { "launcher", "WEAPONANIM_ROCKET_LAUNCHER" }
        };
        for (int pi = 0; pi < 6; ++pi) {
            char pbuf[256];
            std::snprintf(pbuf, sizeof(pbuf), "{\"name\":\"pose_probe\",\"hold_pose\":\"%s\"}", kPoses[pi].pose);
            char *sjson = nullptr;
            df_diag_list_t pdiags{};
            df_diag_list_init(&pdiags);
            int pok = df_wb_dispatch(&core, bus, mod_t3, "weapons", "save_weapon_recipe", pbuf, &sjson, &pdiags);
            CHECK(pok == 1 && sjson != nullptr && std::strstr(sjson, kPoses[pi].anim) != nullptr,
                  "Test 5: verified 3P co-op WEAPONANIM_* hold-pose class mapping");
            std::free(sjson);
            df_diag_list_free(&pdiags);
        }

        /* Verify skin_* prefix dispatch via workbench_id == "weapons" */
        char *sk_list_json = nullptr;
        df_diag_list_t skdiags{};
        df_diag_list_init(&skdiags);
        CHECK(df_wb_dispatch(&core, bus, mod_t3, "weapons", "skin_inspect", "{\"name\":\"coop_marine\"}", &sk_list_json, &skdiags) == 1 &&
              sk_list_json != nullptr && std::strstr(sk_list_json, "\"canonical_joint_count\":91") != nullptr,
              "Test 5: action prefixed 'skin_' routes cleanly through workbench_id == 'weapons'");
        std::free(sk_list_json);
        df_diag_list_free(&skdiags);
    }

    df_core_shutdown(&core);
    remove_tree_ascii(root_dir);

    std::printf("wb_weapons_skins_test: %d check(s), %d failure(s)\n", g_checks, g_failures);
    return g_failures ? 1 : 0;
}
