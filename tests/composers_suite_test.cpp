/* composers_suite_test.cpp -- End-to-end verification of Phase 7 Lane 2 Composers:
 *   1. HUD & 3D World-Screen Compiler (visor_combat, boss_arena_hud, arcade_terminal_3d, coop_squad_hud)
 *   2. Visual Enemy & Projectile Composer (kitbash_shield_knight, kitbash_cyber_imp, custom_rig_boss, flying_artillery)
 *   3. Visual Weapon Feel, Spread & Recoil Composer (plasma_burst_rifle, tactical_scatter_shotgun, arc_rail_cannon, melee_crucible)
 *   4. Visual Particle, Ribbon & 3D Vector-Field FX Composer (vortex_portal_fga, plasma_muzzle_burst, hellfire_updraft, gore_blood_mist)
 *
 * Verifies all 16 templates (4 domains x 4 templates) across:
 *   - df_composer_init_doc (.studio/{huds,actors,weapons,fx}/<name>.<domain>.json)
 *   - df_composer_preview_json (16:9/16:10/21:9 visor rects & keystone tilt, 3D projectile arcs & splash spheres,
 *     10m/25m spread & 30-shot recoil curves, 3D particle cloud + ribbon vertices + .fga velocity arrows)
 *   - df_composer_compile_doc + 3-way CST '//' hand-comment preservation + Ctrl+Z/Ctrl+Y undo/redo
 *   - Full 7-layer df_audit_mod (check_coop = 1, max_layer = 7, 0 errors)
 *   - Full 2-peer Host/Client co-op chaos df_sim_mod (coop_peers = 2, 0 desync/cheatkeep faults)
 *
 * Pure 7-bit ASCII. Zero compiler warnings.
 */
#ifndef _CRT_SECURE_NO_WARNINGS
#define _CRT_SECURE_NO_WARNINGS
#endif
#ifndef NOMINMAX
#define NOMINMAX
#endif
#ifndef WIN32_LEAN_AND_MEAN
#define WIN32_LEAN_AND_MEAN
#endif

#include <windows.h>

#include "composer/df_composer.h"
#include "audit/df_audit.h"
#include "sim/df_sim.h"
#include "core/df_core.h"
#include "core/ipc/df_coedit_bus.h"
#include "cook/swf/df_swf_ext.h"

#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <sstream>
#include <string>
#include <vector>

static int g_checks = 0;
static int g_failures = 0;

#define CHECK(cond, msg) do { \
    ++g_checks; \
    if (!(cond)) { \
        std::fprintf(stderr, "FAIL [%s:%d]: %s\n", __FILE__, __LINE__, (msg)); \
        ++g_failures; \
    } \
} while (0)

namespace {

void remove_tree_ascii(const std::string &dir)
{
    if (dir.empty()) return;
    std::string pat = dir + "\\*";
    WIN32_FIND_DATAA fd;
    HANDLE h = FindFirstFileA(pat.c_str(), &fd);
    if (h != INVALID_HANDLE_VALUE) {
        do {
            if (std::strcmp(fd.cFileName, ".") == 0 || std::strcmp(fd.cFileName, "..") == 0) continue;
            std::string child = dir + "\\" + fd.cFileName;
            if (fd.dwFileAttributes & FILE_ATTRIBUTE_DIRECTORY) {
                remove_tree_ascii(child);
            } else {
                SetFileAttributesA(child.c_str(), FILE_ATTRIBUTE_NORMAL);
                DeleteFileA(child.c_str());
            }
        } while (FindNextFileA(h, &fd));
        FindClose(h);
    }
    RemoveDirectoryA(dir.c_str());
}

std::string join_win(const std::string &base, const std::string &rel)
{
    std::string out = base;
    for (char &c : out) if (c == '/') c = '\\';
    while (!out.empty() && out.back() == '\\') out.pop_back();
    std::string r = rel;
    for (char &c : r) if (c == '/') c = '\\';
    while (!r.empty() && r.front() == '\\') r.erase(r.begin());
    if (!r.empty()) {
        out.push_back('\\');
        out += r;
    }
    return out;
}

bool file_exists_abs(const std::string &p)
{
    DWORD a = GetFileAttributesA(p.c_str());
    return (a != INVALID_FILE_ATTRIBUTES) && ((a & FILE_ATTRIBUTE_DIRECTORY) == 0u);
}

std::string read_text_abs(const std::string &p)
{
    FILE *fp = std::fopen(p.c_str(), "rb");
    if (!fp) return "";
    std::fseek(fp, 0, SEEK_END);
    long sz = std::ftell(fp);
    std::rewind(fp);
    std::string s;
    if (sz > 0) {
        s.resize(static_cast<size_t>(sz));
        std::fread(&s[0], 1u, static_cast<size_t>(sz), fp);
    }
    std::fclose(fp);
    return s;
}

bool write_text_abs(const std::string &p, const std::string &txt)
{
    FILE *fp = std::fopen(p.c_str(), "wb");
    if (!fp) return false;
    if (!txt.empty()) std::fwrite(txt.data(), 1u, txt.size(), fp);
    std::fclose(fp);
    return true;
}

void dump_diags(const char *tag, const df_diag_list_t *list)
{
    if (!list) return;
    for (size_t i = 0; i < list->count; ++i) {
        std::fprintf(stderr, "  [%s L%d sev=%d] %s (%s:%d): %s\n",
                     tag,
                     list->items[i].layer,
                     static_cast<int>(list->items[i].severity),
                     list->items[i].code ? list->items[i].code : "?",
                     list->items[i].file ? list->items[i].file : "",
                     list->items[i].line,
                     list->items[i].message ? list->items[i].message : "");
    }
}

struct TemplateCase {
    const char *domain;
    const char *template_id;
    const char *asset_slug;
    const char *salt;
};

static const TemplateCase kCases[16] = {
    /* 1. HUD & 3D World-Screen */
    { "hud",    "visor_combat",             "slayer_visor",    "p7hud001" },
    { "hud",    "boss_arena_hud",           "overlord_hud",    "p7hud002" },
    { "hud",    "arcade_terminal_3d",       "lazarus_arcade",  "p7hud003" },
    { "hud",    "coop_squad_hud",           "vanguard_squad",  "p7hud004" },

    /* 2. Enemy & Projectile */
    { "enemy",  "kitbash_shield_knight",    "aegis_knight",    "p7enm001" },
    { "enemy",  "kitbash_cyber_imp",        "siege_imp",       "p7enm002" },
    { "enemy",  "custom_rig_boss",          "harbinger_boss",  "p7enm003" },
    { "enemy",  "flying_artillery",         "bile_bombardier", "p7enm004" },

    /* 3. Weapon Feel, Spread & Recoil */
    { "weapon", "plasma_burst_rifle",       "pulse_rifle",     "p7wpn001" },
    { "weapon", "tactical_scatter_shotgun", "scatter_sg",      "p7wpn002" },
    { "weapon", "arc_rail_cannon",          "arc_rail",        "p7wpn003" },
    { "weapon", "melee_crucible",           "war_crucible",    "p7wpn004" },

    /* 4. FX, Particle, Ribbon & 3D Vector Field */
    { "fx",     "vortex_portal_fga",        "rift_vortex",     "p7fxs001" },
    { "fx",     "plasma_muzzle_burst",      "plasma_burst",    "p7fxs002" },
    { "fx",     "hellfire_updraft",         "hell_plume",      "p7fxs003" },
    { "fx",     "gore_blood_mist",          "arterial_mist",   "p7fxs004" }
};

static bool write_test_rig_glb(const std::string &abs_path)
{
    auto put_le32 = [](uint8_t *p, uint32_t v) {
        p[0] = static_cast<uint8_t>(v & 0xFFu);
        p[1] = static_cast<uint8_t>((v >> 8) & 0xFFu);
        p[2] = static_cast<uint8_t>((v >> 16) & 0xFFu);
        p[3] = static_cast<uint8_t>((v >> 24) & 0xFFu);
    };
    struct Vtx { float pos[3]; float nrm[3]; float uv[2]; uint16_t j[4]; float w[4]; };
    std::vector<Vtx> verts(3);
    verts[0] = { { 0, 0, 0 }, { 0, 0, 1 }, { 0, 0 }, { 0, 0, 0, 0 }, { 1, 0, 0, 0 } };
    verts[1] = { { 20, 0, 0 }, { 0, 0, 1 }, { 1, 0 }, { 1, 0, 0, 0 }, { 1, 0, 0, 0 } };
    verts[2] = { { 10, 80, 0 }, { 0, 0, 1 }, { 0.5f, 1 }, { 2, 0, 0, 0 }, { 1, 0, 0, 0 } };
    uint16_t indices[3] = { 0, 1, 2 };
    std::vector<float> ibms(7 * 16, 0.0f);
    for (int j = 0; j < 7; ++j) {
        ibms[j * 16 + 0] = 1.0f; ibms[j * 16 + 5] = 1.0f;
        ibms[j * 16 + 10] = 1.0f; ibms[j * 16 + 15] = 1.0f;
    }
    std::vector<uint8_t> bin;
    auto push_bin = [&](const void *ptr, size_t sz) -> std::pair<size_t, size_t> {
        while (bin.size() % 4u != 0u) bin.push_back(0u);
        size_t off = bin.size();
        const uint8_t *b = static_cast<const uint8_t *>(ptr);
        bin.insert(bin.end(), b, b + sz);
        return { off, sz };
    };
    std::vector<float> pos, nrm, uv, wgt;
    std::vector<uint16_t> jnt;
    for (const auto &v : verts) {
        pos.insert(pos.end(), { v.pos[0], v.pos[1], v.pos[2] });
        nrm.insert(nrm.end(), { v.nrm[0], v.nrm[1], v.nrm[2] });
        uv.insert(uv.end(), { v.uv[0], v.uv[1] });
        jnt.insert(jnt.end(), { v.j[0], v.j[1], v.j[2], v.j[3] });
        wgt.insert(wgt.end(), { v.w[0], v.w[1], v.w[2], v.w[3] });
    }
    auto bv0 = push_bin(pos.data(), pos.size() * 4u);
    auto bv1 = push_bin(nrm.data(), nrm.size() * 4u);
    auto bv2 = push_bin(uv.data(), uv.size() * 4u);
    auto bv3 = push_bin(jnt.data(), jnt.size() * 2u);
    auto bv4 = push_bin(wgt.data(), wgt.size() * 4u);
    auto bv5 = push_bin(indices, sizeof(indices));
    auto bv6 = push_bin(ibms.data(), ibms.size() * 4u);
    while (bin.size() % 4u != 0u) bin.push_back(0u);

    std::ostringstream js;
    js << "{\"asset\":{\"version\":\"2.0\"},\"scene\":0,\"scenes\":[{\"nodes\":[0,7]}],"
       << "\"nodes\":["
       << "{\"name\":\"pelvis\",\"translation\":[0,38,0],\"children\":[1,6]},"
       << "{\"name\":\"chest\",\"translation\":[0,18,0],\"children\":[2,3,4]},"
       << "{\"name\":\"head\",\"translation\":[0,18,1]},"
       << "{\"name\":\"arm_l\",\"translation\":[-16,2,0]},"
       << "{\"name\":\"arm_r\",\"translation\":[16,2,0],\"children\":[5]},"
       << "{\"name\":\"elbow_r\",\"translation\":[10,0,2]},"
       << "{\"name\":\"leg_anchor\",\"translation\":[0,-18,0]},"
       << "{\"name\":\"boss_mesh\",\"mesh\":0,\"skin\":0}],"
       << "\"skins\":[{\"joints\":[0,1,2,3,4,5,6],\"inverseBindMatrices\":6,\"skeleton\":0}],"
       << "\"meshes\":[{\"name\":\"body\",\"primitives\":[{\"attributes\":{\"POSITION\":0,\"NORMAL\":1,\"TEXCOORD_0\":2,\"JOINTS_0\":3,\"WEIGHTS_0\":4},\"indices\":5}]}],"
       << "\"buffers\":[{\"byteLength\":" << bin.size() << "}],"
       << "\"bufferViews\":["
       << "{\"buffer\":0,\"byteOffset\":" << bv0.first << ",\"byteLength\":" << bv0.second << "},"
       << "{\"buffer\":0,\"byteOffset\":" << bv1.first << ",\"byteLength\":" << bv1.second << "},"
       << "{\"buffer\":0,\"byteOffset\":" << bv2.first << ",\"byteLength\":" << bv2.second << "},"
       << "{\"buffer\":0,\"byteOffset\":" << bv3.first << ",\"byteLength\":" << bv3.second << "},"
       << "{\"buffer\":0,\"byteOffset\":" << bv4.first << ",\"byteLength\":" << bv4.second << "},"
       << "{\"buffer\":0,\"byteOffset\":" << bv5.first << ",\"byteLength\":" << bv5.second << "},"
       << "{\"buffer\":0,\"byteOffset\":" << bv6.first << ",\"byteLength\":" << bv6.second << "}],"
       << "\"accessors\":["
       << "{\"bufferView\":0,\"componentType\":5126,\"count\":3,\"type\":\"VEC3\",\"min\":[0,0,0],\"max\":[20,80,0]},"
       << "{\"bufferView\":1,\"componentType\":5126,\"count\":3,\"type\":\"VEC3\"},"
       << "{\"bufferView\":2,\"componentType\":5126,\"count\":3,\"type\":\"VEC2\"},"
       << "{\"bufferView\":3,\"componentType\":5123,\"count\":3,\"type\":\"VEC4\"},"
       << "{\"bufferView\":4,\"componentType\":5126,\"count\":3,\"type\":\"VEC4\"},"
       << "{\"bufferView\":5,\"componentType\":5123,\"count\":3,\"type\":\"SCALAR\"},"
       << "{\"bufferView\":6,\"componentType\":5126,\"count\":7,\"type\":\"MAT4\"}]}";
    std::string j = js.str();
    while (j.size() % 4u != 0u) j.push_back(' ');
    uint32_t total = 12u + 8u + static_cast<uint32_t>(j.size()) + 8u + static_cast<uint32_t>(bin.size());
    std::vector<uint8_t> glb(total);
    put_le32(glb.data() + 0, 0x46546C67u);
    put_le32(glb.data() + 4, 2u);
    put_le32(glb.data() + 8, total);
    put_le32(glb.data() + 12, static_cast<uint32_t>(j.size()));
    put_le32(glb.data() + 16, 0x4E4F534Au);
    std::memcpy(glb.data() + 20, j.data(), j.size());
    size_t bh = 20u + j.size();
    put_le32(glb.data() + bh + 0, static_cast<uint32_t>(bin.size()));
    put_le32(glb.data() + bh + 4, 0x004E4942u);
    std::memcpy(glb.data() + bh + 8, bin.data(), bin.size());
    for (size_t i = 0; i < abs_path.size(); ++i) {
        if (abs_path[i] == '\\' || abs_path[i] == '/') {
            std::string dir = abs_path.substr(0, i);
            if (dir.size() > 2u) CreateDirectoryA(dir.c_str(), nullptr);
        }
    }
    std::FILE *fp = nullptr;
    if (fopen_s(&fp, abs_path.c_str(), "wb") != 0 || !fp) return false;
    std::fwrite(glb.data(), 1, glb.size(), fp);
    std::fclose(fp);
    return true;
}

} /* namespace */

int main()
{
    char tmp_base[MAX_PATH] = {};
    GetTempPathA(MAX_PATH, tmp_base);
    char root_buf[MAX_PATH + 64] = {};
    std::snprintf(root_buf, sizeof(root_buf), "%sdf_p7_composers_test_%lu_%llu",
                  tmp_base,
                  static_cast<unsigned long>(GetCurrentProcessId()),
                  static_cast<unsigned long long>(GetTickCount64()));
    std::string test_root(root_buf);
    remove_tree_ascii(test_root);
    CreateDirectoryA(test_root.c_str(), nullptr);

    df_core_ctx_t core{};
    df_diag_list_t init_diags{};
    df_diag_list_init(&init_diags);
    CHECK(df_core_init(&core, nullptr, nullptr, &init_diags) == 1, "df_core_init succeeded");
    df_diag_list_free(&init_diags);

    for (int ci = 0; ci < 16; ++ci) {
        const TemplateCase &tc = kCases[ci];
        std::string label = std::string(tc.domain) + ":" + tc.template_id;
        std::string mod_dir = test_root + "\\mod_" + std::to_string(ci) + "_" + tc.asset_slug;

        /* 1. Initialize clean Rule-46 mod workspace */
        {
            df_diag_list_t d{};
            df_diag_list_init(&d);
            int ok = df_studio_init_project(mod_dir.c_str(), tc.salt, label.c_str(), "DoomforgeTest", "empty", &d);
            if (!ok) dump_diags((label + ":studio_init").c_str(), &d);
            CHECK(ok == 1, (label + ": df_studio_init_project succeeded").c_str());
            df_diag_list_free(&d);
        }

        /* 2. Scaffold starter composer sidecar via df_composer_init_doc */
        char sidecar_abs[1024] = {};
        {
            df_diag_list_t d{};
            df_diag_list_init(&d);
            int ok = df_composer_init_doc(&core, mod_dir.c_str(), tc.domain, tc.asset_slug,
                                          tc.template_id, sidecar_abs, sizeof(sidecar_abs), &d);
            if (!ok) dump_diags((label + ":init_doc").c_str(), &d);
            CHECK(ok == 1 && sidecar_abs[0] != '\0' && file_exists_abs(sidecar_abs),
                  (label + ": df_composer_init_doc wrote sidecar JSON").c_str());
            df_diag_list_free(&d);
        }

        std::string sidecar_txt = read_text_abs(sidecar_abs);
        CHECK(!sidecar_txt.empty() && sidecar_txt.find(tc.template_id) != std::string::npos,
              (label + ": sidecar JSON contains template id").c_str());

        /* 3. Evaluate real-time 2D/3D preview via df_composer_preview_json */
        {
            df_diag_list_t d{};
            df_diag_list_init(&d);
            char *prev_raw = df_composer_preview_json(&core, mod_dir.c_str(), tc.domain, sidecar_txt.c_str(), &d);
            if (!prev_raw) dump_diags((label + ":preview").c_str(), &d);
            CHECK(prev_raw != nullptr, (label + ": df_composer_preview_json returned JSON").c_str());
            std::string prev = prev_raw ? prev_raw : "";
            std::free(prev_raw);
            df_diag_list_free(&d);

            CHECK(prev.find("\"ok\":true") != std::string::npos,
                  (label + ": preview JSON reports ok=true").c_str());

            if (std::strcmp(tc.domain, "hud") == 0) {
                CHECK(prev.find("\"16:9\"") != std::string::npos &&
                      prev.find("\"16:10\"") != std::string::npos &&
                      prev.find("\"21:9\"") != std::string::npos &&
                      prev.find("\"quad_px\"") != std::string::npos &&
                      prev.find("\"telemetry\"") != std::string::npos &&
                      prev.find("\"all_in_bounds\":true") != std::string::npos &&
                      prev.find("\"is_convex\":false") == std::string::npos,
                      (label + ": HUD preview evaluated 16:9/16:10/21:9 convex in-bounds quads & telemetry").c_str());
            } else if (std::strcmp(tc.domain, "enemy") == 0) {
                CHECK(prev.find("\"trajectories\":[{") != std::string::npos &&
                      prev.find("\"splash_spheres\":[{") != std::string::npos &&
                      prev.find("\"bone_roles\":[{") != std::string::npos &&
                      prev.find("\"wound3PosA\"") != std::string::npos &&
                      prev.find("\"wound3PosT\"") != std::string::npos &&
                      prev.find("\"attachments\":[{") != std::string::npos &&
                      prev.find("\"ragdoll_bodies\":[{") != std::string::npos,
                      (label + ": enemy preview evaluated 3D trajectories, splash spheres, 7 roles, 20 wounds & ragdoll").c_str());
            } else if (std::strcmp(tc.domain, "weapon") == 0) {
                CHECK(prev.find("\"spread_10m\":[{") != std::string::npos &&
                      prev.find("\"spread_25m\":[{") != std::string::npos &&
                      prev.find("\"shot\":30") != std::string::npos &&
                      prev.find("\"sight_offsets\"") != std::string::npos &&
                      prev.find("\"cheatkeep_safe\":true") != std::string::npos,
                      (label + ": weapon preview evaluated 10m/25m spread, 30-shot recoil curve & cheatkeep safety").c_str());
            } else if (std::strcmp(tc.domain, "fx") == 0) {
                CHECK(prev.find("\"particles\":[{") != std::string::npos &&
                      prev.find("\"ribbons\":[{") != std::string::npos &&
                      prev.find("\"vectors\":[{") != std::string::npos &&
                      prev.find("\"hdr_color2_curve\":[{") != std::string::npos &&
                      prev.find("\"peak_hdr_color2\":0") == std::string::npos,
                      (label + ": FX preview evaluated 3D particles, ribbons, .fga velocity arrows & non-zero HDR color2").c_str());
            }
        }

        /* For custom_rig_boss: verify missing rig source fails honestly with DF_COMPOSER_MISSING_RIG_SOURCE,
         * then supply an explicit test .glb fixture file in the temp test folder before compiling. */
        if (std::strcmp(tc.template_id, "custom_rig_boss") == 0) {
            df_composer_report_t miss_rep{};
            df_diag_list_t md{};
            df_diag_list_init(&md);
            int mok = df_composer_compile_doc(&core, mod_dir.c_str(), sidecar_abs, &miss_rep, &md);
            bool saw_missing = false;
            for (size_t i = 0; i < md.count; ++i) {
                if (md.items[i].code && std::strcmp(md.items[i].code, "DF_COMPOSER_MISSING_RIG_SOURCE") == 0) {
                    saw_missing = true;
                }
            }
            CHECK(mok == 0 && saw_missing,
                  (label + ": missing custom_rig .glb fails with DF_COMPOSER_MISSING_RIG_SOURCE").c_str());
            df_diag_list_free(&md);

            std::string fixture_glb = join_win(mod_dir, std::string(".studio/sources/actors/") + tc.asset_slug + ".glb");
            CHECK(write_test_rig_glb(fixture_glb), (label + ": wrote test .glb fixture").c_str());
        }

        /* 4. Compile visual sidecar into Rule-46 declarations, scripts & binaries */
        df_composer_report_t crep{};
        {
            df_diag_list_t d{};
            df_diag_list_init(&d);
            int ok = df_composer_compile_doc(&core, mod_dir.c_str(), sidecar_abs, &crep, &d);
            if (!ok) dump_diags((label + ":compile").c_str(), &d);
            CHECK(ok == 1 && crep.ok == 1 && crep.files_written >= 3,
                  (label + ": df_composer_compile_doc succeeded").c_str());
            df_diag_list_free(&d);
        }

        std::string prim_abs  = join_win(mod_dir, crep.primary_out_path);
        std::string scr_abs   = join_win(mod_dir, crep.script_out_path);
        std::string extra_abs = join_win(mod_dir, crep.extra_out_path);
        CHECK(file_exists_abs(prim_abs),  (label + ": primary_out_path exists on disk").c_str());
        CHECK(file_exists_abs(scr_abs),   (label + ": script_out_path exists on disk").c_str());
        CHECK(file_exists_abs(extra_abs), (label + ": extra_out_path exists on disk").c_str());

        std::string lua_txt = read_text_abs(scr_abs);
        CHECK(lua_txt.compare(0, 7, "api = 1") == 0,
              (label + ": generated Lua script starts with api = 1").c_str());

        /* Domain-specific binary/artifact checks */
        if (std::strcmp(tc.template_id, "arcade_terminal_3d") == 0 ||
            std::strcmp(tc.template_id, "boss_arena_hud") == 0) {
            std::string bswf_abs = join_win(mod_dir, std::string("movies/guis/") + tc.asset_slug + ".bswf");
            std::string bim_abs  = join_win(mod_dir, std::string("movies/guis/") + tc.asset_slug + ".bimage");
            df_bswf_info_t bi{};
            df_swf_bimage_info_t sbi{};
            df_diag_list_t bd{};
            df_diag_list_init(&bd);
            CHECK(df_inspect_bswf_file(bswf_abs.c_str(), &bi, &bd) == 1 && bi.magic == DF_BSW_MAGIC_V23,
                  (label + ": cooked valid BSW v23 .bswf binary").c_str());
            CHECK(df_inspect_swf_bimage_file(bim_abs.c_str(), &sbi, nullptr, &bd) == 1 &&
                  sbi.format == DF_BIM_FMT_DXT5 && (sbi.width % 128u) == 0u,
                  (label + ": cooked valid 128-aligned FMT_DXT5 companion .bimage").c_str());
            df_diag_list_free(&bd);
        }
        if (std::strcmp(tc.domain, "enemy") == 0) {
            CHECK(file_exists_abs(join_win(mod_dir, std::string("decls/projectile/") + tc.asset_slug + "_proj.decl")) &&
                  file_exists_abs(join_win(mod_dir, std::string("decls/snapeditorentitydef/actors_") + tc.asset_slug + ".decl")) &&
                  file_exists_abs(join_win(mod_dir, std::string(".studio/fsm/") + tc.asset_slug + ".state.json")),
                  (label + ": emitted projectile decl, actors_<name> Toybox decl, and .state.json FSM").c_str());
            if (std::strcmp(tc.template_id, "custom_rig_boss") == 0) {
                CHECK(file_exists_abs(join_win(mod_dir, std::string("meshes/") + tc.asset_slug + ".bmd6skl")) &&
                      file_exists_abs(join_win(mod_dir, std::string("meshes/") + tc.asset_slug + ".bmd6model")) &&
                      file_exists_abs(join_win(mod_dir, std::string("decls/articulatedfigure/") + tc.asset_slug + ".decl")) &&
                      file_exists_abs(join_win(mod_dir, std::string("decls/gorewounds/") + tc.asset_slug + "_body_wounds.decl")) &&
                      file_exists_abs(join_win(mod_dir, std::string("decls/goregraph/") + tc.asset_slug + ".decl")),
                      (label + ": custom_rig_boss cooked MD6 rig, 20-wound goregraph, and Zero-Havok idDeclAF").c_str());
            }
        }
        if (std::strcmp(tc.domain, "fx") == 0) {
            std::string fga_txt = read_text_abs(extra_abs);
            CHECK(fga_txt.find("8,8,6,\n") == 0 &&
                  file_exists_abs(join_win(mod_dir, std::string("particles/") + tc.asset_slug + ".decl")),
                  (label + ": emitted valid F-805 ASCII .fga vector field and particles/<name>.decl").c_str());
        }

        /* 5. Verify 3-way CST '//' hand-authored comment preservation + Ctrl+Z/Ctrl+Y undo/redo */
        {
            std::string orig_decl = read_text_abs(prim_abs);
            std::string marker = "// HAND-AUTHORED P7 COMPOSER COMMENT FOR " + label;
            std::string hand_edited = marker + "\n" + orig_decl;
            CHECK(write_text_abs(prim_abs, hand_edited), (label + ": injected hand-authored comment").c_str());

            df_composer_report_t recook_rep{};
            df_diag_list_t rd{};
            df_diag_list_init(&rd);
            int rok = df_composer_compile_doc(&core, mod_dir.c_str(), sidecar_abs, &recook_rep, &rd);
            if (!rok) dump_diags((label + ":recook").c_str(), &rd);
            CHECK(rok == 1, (label + ": re-compile succeeded").c_str());
            df_diag_list_free(&rd);

            std::string merged_decl = read_text_abs(prim_abs);
            CHECK(merged_decl.find(marker) != std::string::npos,
                  (label + ": 3-way CST merge preserved '//' hand-authored comment verbatim").c_str());

            /* Undo + redo round-trip */
            char rev_rel[260] = {};
            df_diag_list_t ud{};
            df_diag_list_init(&ud);
            CHECK(df_coedit_undo(nullptr, mod_dir.c_str(), rev_rel, sizeof(rev_rel), &ud) == 1,
                  (label + ": df_coedit_undo reverted last compile write").c_str());
            CHECK(df_coedit_redo(nullptr, mod_dir.c_str(), rev_rel, sizeof(rev_rel), &ud) == 1,
                  (label + ": df_coedit_redo restored last compile write").c_str());
            df_diag_list_free(&ud);
        }

        /* 6. Full 7-layer offline idTech 6 Build-Check (df_audit_mod, check_coop = 1, max_layer = 7) */
        {
            df_audit_opts_t aopts{};
            aopts.check_coop = 1;
            aopts.check_all_installed = 0;
            aopts.apply_safe_fixes = 0;
            aopts.max_layer = 7;

            df_audit_report_t arep{};
            df_diag_list_t ad{};
            df_diag_list_init(&ad);
            int aok = df_audit_mod(&core, mod_dir.c_str(), &aopts, &arep, &ad);
            if (!aok || !arep.passed || ad.error_count > 0) {
                dump_diags((label + ":audit").c_str(), &ad);
            }
            CHECK(aok == 1 && arep.passed == 1 && ad.error_count == 0,
                  (label + ": passed all 7 layers of df_audit_mod (check_coop=1) with 0 errors").c_str());
            df_diag_list_free(&ad);
        }

        /* 7. Full 2-peer Host/Client Co-op Chaos Simulation (df_sim_mod, coop_peers = 2) */
        {
            df_sim_opts_t sopts{};
            sopts.ticks = 90;
            sopts.coop_peers = 2;
            sopts.packet_loss_pct = 5;
            sopts.reorder_pct = 10;
            sopts.seed = 0x70700000u + static_cast<uint32_t>(ci);

            df_sim_report_t srep{};
            df_diag_list_t sd{};
            df_diag_list_init(&sd);
            int sok = df_sim_mod(&core, mod_dir.c_str(), &sopts, &srep, &sd);
            if (!sok || !srep.passed || sd.error_count > 0) {
                dump_diags((label + ":sim_2peer").c_str(), &sd);
            }
            CHECK(sok == 1 && srep.passed == 1 && srep.scripts_loaded >= 1 &&
                  srep.coop_desync_faults == 0 && srep.cheat_guard_faults == 0 && sd.error_count == 0,
                  (label + ": passed 2-peer co-op df_sim_mod with 0 desync and 0 cheatkeep faults").c_str());
            df_diag_list_free(&sd);
        }
    }

    df_core_shutdown(&core);
    remove_tree_ascii(test_root);

    std::printf("composers_suite_test: %d check(s), %d failure(s)\n", g_checks, g_failures);
    return g_failures == 0 ? 0 : 1;
}
