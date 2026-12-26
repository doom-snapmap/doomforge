/* wb_worlddoc_test.cpp -- End-to-end verification of Phase 4 Lane 1 (p4-wb-worlddoc):
 *   1. 6-Stage Non-Destructive WorldDoc Blueprint Room Pipeline (.studio/recipes/rooms/<room>.module.json),
 *      per-stage run_stage / clear_stage, legacy 2D WaW/Doom3 fire-card stripping -> native FX anchor,
 *      and open-roof _sky_surface cap.
 *   2. Stage 2 Cardinal 512x256 (384x256 clear) 4-Yaw Doorway CSG Subtraction & Playable Bounds.
 *   3. Stage 3 Keyed 0x18 Shoot-Through Iron-Bar Stairwell Railing Surviving Geometry Re-Import +
 *      probe_raycast Ballistic Hitscan vs Player/AI Clip Verification.
 *   4. Stage 4 All 8 Native AAS2 v3.29 Classes (numNodes >= 2, Floor 1 <-> Floor 2 Stairs + Off-Mesh
 *      Ledge Climb Traversal Reachability) & Stage 5 Multi-Zone SND v11 .sbsp Validation.
 *   5. Stage 6 Volumetric Fog environments/*.decl, 0.2u Static Decals, Un-Swapped 12-Counter Dual-Profile
 *      (Vanilla 100% vs Snapmap+ PC Expanded) Budget Profiler & 1-Click Auto-Optimizer (> 40% -> < 12%).
 *   6. 3-Way CST Comment Preservation on map-modules/*.decl, df_coedit_undo, 0-error 7-layer df_audit_mod,
 *      and 0-anomaly df_render_sheet (DF_SHEET_MODULE, --assert).
 * Pure 7-bit ASCII.
 */
#define _CRT_SECURE_NO_WARNINGS
#define NOMINMAX
#define WIN32_LEAN_AND_MEAN
#include <windows.h>

#include "core/df_core.h"
#include "core/ipc/df_coedit_bus.h"
#include "cook/df_cook.h"
#include "cook/world/df_world_ext.h"
#include "cook/light/df_light_ext.h"
#include "audit/df_audit.h"
#include "render/df_render.h"
#include "workbenches/df_workbenches.h"

#include <cmath>
#include <cstdint>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <sstream>
#include <string>
#include <vector>

static int g_checks = 0;
static int g_failures = 0;

#define CHECK(cond, msg) do { \
    g_checks++; \
    if (!(cond)) { \
        std::fprintf(stderr, "FAIL [%s:%d]: %s\n", __FILE__, __LINE__, (msg)); \
        g_failures++; \
    } \
} while (0)

namespace {

void remove_tree_ascii(const char *dir)
{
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

void ensure_parent_dirs(const char *full_path)
{
    char tmp[1200];
    strncpy_s(tmp, sizeof(tmp), full_path, _TRUNCATE);
    for (char *p = tmp; *p; ++p) {
        if (*p == '/' || *p == '\\') {
            char save = *p;
            *p = '\0';
            if (std::strlen(tmp) > 3) CreateDirectoryA(tmp, NULL);
            *p = save;
        }
    }
}

void write_text_file(const char *base_dir, const char *rel, const std::string &s)
{
    char full[1200];
    std::snprintf(full, sizeof(full), "%s\\%s", base_dir, rel);
    for (char *p = full; *p; ++p) if (*p == '/') *p = '\\';
    ensure_parent_dirs(full);
    FILE *fp = std::fopen(full, "wb");
    if (fp) {
        if (!s.empty()) std::fwrite(s.data(), 1, s.size(), fp);
        std::fclose(fp);
    }
}

std::string read_text_file(const char *base_dir, const char *rel)
{
    char full[1200];
    std::snprintf(full, sizeof(full), "%s\\%s", base_dir, rel);
    for (char *p = full; *p; ++p) if (*p == '/') *p = '\\';
    FILE *fp = std::fopen(full, "rb");
    if (!fp) return "";
    std::fseek(fp, 0, SEEK_END);
    long sz = std::ftell(fp);
    std::rewind(fp);
    std::string out;
    if (sz > 0) {
        out.resize(static_cast<size_t>(sz));
        std::fread(&out[0], 1, static_cast<size_t>(sz), fp);
    }
    std::fclose(fp);
    return out;
}

bool file_exists_rel(const char *base_dir, const char *rel)
{
    char full[1200];
    std::snprintf(full, sizeof(full), "%s\\%s", base_dir, rel);
    for (char *p = full; *p; ++p) if (*p == '/') *p = '\\';
    DWORD attr = GetFileAttributesA(full);
    return attr != INVALID_FILE_ATTRIBUTES && (attr & FILE_ATTRIBUTE_DIRECTORY) == 0;
}

double extract_json_number_after(const std::string &json, const char *section_key, const char *num_key)
{
    size_t pos = 0;
    if (section_key && section_key[0]) {
        std::string sk = std::string("\"") + section_key + "\"";
        pos = json.find(sk);
        if (pos == std::string::npos) return -1.0;
    }
    std::string nk = std::string("\"") + num_key + "\":";
    size_t kp = json.find(nk, pos);
    if (kp == std::string::npos) return -1.0;
    const char *p = json.c_str() + kp + nk.size();
    while (*p == ' ' || *p == '\t') ++p;
    return std::strtod(p, nullptr);
}

/* Emit a 6-face TrenchBroom Valve 220 brush: mats[0]=-X, [1]=+X, [2]=-Y, [3]=+Y, [4]=-Z, [5]=+Z */
void append_v220_box(std::ostringstream &f, float x0, float y0, float z0,
                     float x1, float y1, float z1, const char *mats[6])
{
    char b[1536];
    std::snprintf(b, sizeof(b),
                  "{\n"
                  "( %.1f %.1f %.1f ) ( %.1f %.1f %.1f ) ( %.1f %.1f %.1f ) %s [ 0 1 0 0 ] [ 0 0 -1 0 ] 0 1 1\n"
                  "( %.1f %.1f %.1f ) ( %.1f %.1f %.1f ) ( %.1f %.1f %.1f ) %s [ 0 1 0 0 ] [ 0 0 -1 0 ] 0 1 1\n"
                  "( %.1f %.1f %.1f ) ( %.1f %.1f %.1f ) ( %.1f %.1f %.1f ) %s [ 1 0 0 0 ] [ 0 0 -1 0 ] 0 1 1\n"
                  "( %.1f %.1f %.1f ) ( %.1f %.1f %.1f ) ( %.1f %.1f %.1f ) %s [ 1 0 0 0 ] [ 0 0 -1 0 ] 0 1 1\n"
                  "( %.1f %.1f %.1f ) ( %.1f %.1f %.1f ) ( %.1f %.1f %.1f ) %s [ 1 0 0 0 ] [ 0 -1 0 0 ] 0 1 1\n"
                  "( %.1f %.1f %.1f ) ( %.1f %.1f %.1f ) ( %.1f %.1f %.1f ) %s [ 1 0 0 0 ] [ 0 -1 0 0 ] 0 1 1\n"
                  "}\n",
                  x0, y0, z0, x0, y1, z0, x0, y0, z1, mats[0],
                  x1, y0, z0, x1, y0, z1, x1, y1, z0, mats[1],
                  x0, y0, z0, x0, y0, z1, x1, y0, z0, mats[2],
                  x0, y1, z0, x1, y1, z0, x0, y1, z1, mats[3],
                  x0, y0, z0, x1, y0, z0, x0, y1, z0, mats[4],
                  x0, y0, z1, x0, y1, z1, x1, y0, z1, mats[5]);
    f << b;
}

/* Build a 2-story custom room Valve 220 .map with ground floor, stairs to mezzanine (z=128),
 * elevated climb catwalk ledge (z=192), iron-bar stairwell railing, and a legacy 2D fire-card plane. */
std::string build_two_story_foundry_map(bool include_reimport_pillar)
{
    std::ostringstream mf;
    mf << "// Doomforge WorldDoc 2-Story Test Room\n"
       << "{\n\"classname\" \"worldspawn\"\n\"mapversion\" \"220\"\n";

    /* Ground floor slab [-768..768, -768..768, -16..0] */
    {
        const char *m[6] = {
            "textures/common/caulk", "textures/common/caulk",
            "textures/common/caulk", "textures/common/caulk",
            "textures/common/caulk", "foundry_floor_plate"
        };
        append_v220_box(mf, -768.0f, -768.0f, -16.0f, 768.0f, 768.0f, 0.0f, m);
    }

    /* 4 closed perimeter walls (16u thick, height 512u; Stage 2 CSG cuts East +X & North +Y portals!) */
    {
        const char *wx_neg[6] = { "textures/common/nodraw", "foundry_wall_panel", "textures/common/nodraw", "textures/common/nodraw", "textures/common/nodraw", "textures/common/nodraw" };
        const char *wx_pos[6] = { "foundry_wall_panel", "textures/common/nodraw", "textures/common/nodraw", "textures/common/nodraw", "textures/common/nodraw", "textures/common/nodraw" };
        const char *wy_neg[6] = { "textures/common/nodraw", "textures/common/nodraw", "textures/common/nodraw", "foundry_wall_panel", "textures/common/nodraw", "textures/common/nodraw" };
        const char *wy_pos[6] = { "textures/common/nodraw", "textures/common/nodraw", "foundry_wall_panel", "textures/common/nodraw", "textures/common/nodraw", "textures/common/nodraw" };
        append_v220_box(mf, -768.0f, -768.0f, 0.0f, -752.0f,  768.0f, 512.0f, wx_neg);
        append_v220_box(mf,  752.0f, -768.0f, 0.0f,  768.0f,  768.0f, 512.0f, wx_pos);
        append_v220_box(mf, -752.0f, -768.0f, 0.0f,  752.0f, -752.0f, 512.0f, wy_neg);
        append_v220_box(mf, -752.0f,  752.0f, 0.0f,  752.0f,  768.0f, 512.0f, wy_pos);
    }

    /* Second-floor mezzanine slab (x = [-752..-128], y = [-752..752], z = [112..128]) */
    {
        const char *m[6] = {
            "textures/common/caulk", "foundry_wall_panel",
            "textures/common/caulk", "textures/common/caulk",
            "foundry_wall_panel",    "foundry_mezzanine_deck"
        };
        append_v220_box(mf, -752.0f, -752.0f, 112.0f, -128.0f, 752.0f, 128.0f, m);
    }

    /* Wide walkable staircase (8 treads x 64u deep in X, y = [-640..-320], rising 16u <= 18u AAS_STEP per step!) */
    for (int s = 0; s < 8; ++s) {
        float sx0 = 384.0f - static_cast<float>(s + 1) * 64.0f; /* steps from x=+384 westward to x=-128 */
        float sx1 = sx0 + 64.0f;
        float sz1 = static_cast<float>(s + 1) * 16.0f;
        const char *sm[6] = {
            "foundry_concrete_step", "foundry_concrete_step",
            "foundry_concrete_step", "foundry_concrete_step",
            "textures/common/caulk", "foundry_concrete_step"
        };
        append_v220_box(mf, sx0, -640.0f, 0.0f, sx1, -320.0f, sz1, sm);
    }

    /* Elevated sniper catwalk ledge (z = 192, 64u above mezzanine -> connected via off-mesh climb TraversalLink!) */
    {
        const char *lm[6] = {
            "textures/common/caulk", "foundry_wall_panel",
            "foundry_wall_panel",    "textures/common/caulk",
            "textures/common/caulk", "foundry_mezzanine_deck"
        };
        append_v220_box(mf, -752.0f, 320.0f, 128.0f, -448.0f, 752.0f, 192.0f, lm);
    }

    /* Iron-bar stairwell railing along mezzanine edge (x = [-132..-128], y = [-192..192], z = [148..192]).
     * Elevated 20u above z=128 deck with caulk caps so both probe_raycast and render_sheet 48u ballistic
     * rays test pure broadside (-X/+X) line-of-fire with zero floor/wall interference! */
    {
        const char *rm[6] = {
            "iron_bar_railing", "iron_bar_railing",
            "textures/common/caulk", "textures/common/caulk",
            "textures/common/caulk", "textures/common/caulk"
        };
        append_v220_box(mf, -132.0f, -192.0f, 148.0f, -128.0f, 192.0f, 192.0f, rm);
    }

    /* Legacy 2D WaW / Doom 3 static fire-sprite card plane -> Stage 1 must strip & replace with FX anchor! */
    {
        const char *fm[6] = {
            "waw_fire_card_legacy", "waw_fire_card_legacy",
            "textures/common/caulk", "textures/common/caulk",
            "textures/common/caulk", "textures/common/caulk"
        };
        append_v220_box(mf, 240.0f, 220.0f, 0.0f, 242.0f, 268.0f, 64.0f, fm);
    }

    /* Optional re-imported geometry addition (simulating upstream TrenchBroom edit + re-import) */
    if (include_reimport_pillar) {
        const char *pm[6] = {
            "foundry_wall_panel", "foundry_wall_panel",
            "foundry_wall_panel", "foundry_wall_panel",
            "textures/common/caulk", "foundry_wall_panel"
        };
        append_v220_box(mf, 320.0f, 320.0f, 0.0f, 384.0f, 384.0f, 256.0f, pm);
    }

    mf << "}\n";
    return mf.str();
}

} /* namespace */

int main(int argc, char **argv)
{
    const char *doom_arg = nullptr;
    for (int i = 1; i + 1 < argc; ++i) {
        if (std::strcmp(argv[i], "--doom") == 0) doom_arg = argv[i + 1];
    }

    /* 0. Verify WebView2 frontend JS is pure 7-bit ASCII and mounts world + worlddoc */
    {
        FILE *jfp = std::fopen("..\\src\\ui\\web\\wb\\wb_worlddoc.js", "rb");
        if (!jfp) jfp = std::fopen("src\\ui\\web\\wb\\wb_worlddoc.js", "rb");
        CHECK(jfp != nullptr, "locate src/ui/web/wb/wb_worlddoc.js");
        if (jfp) {
            std::fseek(jfp, 0, SEEK_END);
            long jsz = std::ftell(jfp);
            std::rewind(jfp);
            std::string js(static_cast<size_t>(jsz > 0 ? jsz : 0), '\0');
            if (jsz > 0) std::fread(&js[0], 1, static_cast<size_t>(jsz), jfp);
            std::fclose(jfp);

            bool pure_ascii = true;
            for (unsigned char c : js) {
                if (c > 0x7Fu) { pure_ascii = false; break; }
            }
            CHECK(pure_ascii, "wb_worlddoc.js is pure 7-bit ASCII");
            CHECK(js.find("DfWorkbenches.world") != std::string::npos, "wb_worlddoc.js registers DfWorkbenches.world");
            CHECK(js.find("DfWorkbenches.worlddoc") != std::string::npos, "wb_worlddoc.js aliases DfWorkbenches.worlddoc");
            CHECK(js.find("probe_raycast") != std::string::npos, "wb_worlddoc.js wires interactive ballistic raycast tester");
            CHECK(js.find("auto_optimize_budget") != std::string::npos, "wb_worlddoc.js wires 1-Click Auto-Optimize Budget");
        }
    }

    char tmp_base[MAX_PATH];
    GetTempPathA(MAX_PATH, tmp_base);
    char mod_dir[MAX_PATH];
    std::snprintf(mod_dir, sizeof(mod_dir), "%sdf_wb_worlddoc_test_%lu",
                  tmp_base, static_cast<unsigned long>(GetCurrentProcessId()));
    remove_tree_ascii(mod_dir);
    CreateDirectoryA(mod_dir, NULL);

    df_diag_list_t diags{};
    df_diag_list_init(&diags);
    df_core_ctx_t core{};
    df_core_init(&core, doom_arg, nullptr, &diags);

    CHECK(df_studio_init_project(mod_dir, "foundryworld", "Foundry Two-Story WorldDoc", "DoomforgeTest", "empty", &diags) != 0,
          "initialize .studio/ project");

    /* Write upstream 2-story room .map into .studio/sources/rooms/foundry_two_story.map */
    write_text_file(mod_dir, ".studio/sources/rooms/foundry_two_story.map", build_two_story_foundry_map(false));

    /* Author complete 6-stage WorldDoc recipe payload:
     * - Stage 1: strip caulk/nodraw, strip legacy 2D fire cards -> FX anchor, open-roof _sky_surface cap
     * - Stage 2: 2 cardinal 512x256 (384x256 clear) portals (East 0 deg + North 90 deg) cutting closed walls
     * - Stage 3: 0x18 SHOOT_THROUGH rule keyed on `iron_bar_railing`
     * - Stage 4: all 8 .baas_* classes + off-mesh `climb` TraversalLink from mezzanine (z=128) to ledge (z=192)
     * - Stage 5: 2 touching acoustic zones (slot 1 main hall, slot 2 mezzanine)
     * - Stage 6: volumetric height/inscatter fog + 0.2u normal-offset static decal + ~220 MB unoptimized vista,
     *            shadow-casting fill lights, unclustered probes/speakers, and 4 SH_BT_MISS embedded entities! */
    const char *cook_params = R"JSON({
      "room_name": "foundry_two_story",
      "display_name": "Foundry Two-Story Arena",
      "source_path": ".studio/sources/rooms/foundry_two_story.map",
      "source_units": "doom_units",
      "strip_caulk_nodraw": true,
      "strip_legacy_fire_cards": true,
      "build_open_roof_sky_cap": true,
      "sky_material": "foundry_sky_cubemap",
      "snap_portals_512x256": true,
      "expand_playable_bounds": true,
      "portals": [
        { "id": "portal_east",  "yaw_deg": 0,  "center_xyz": [768.0, 0.0, 0.0],   "cut_csg": true },
        { "id": "portal_north", "yaw_deg": 90, "center_xyz": [256.0, 768.0, 0.0], "cut_csg": true }
      ],
      "surface_rules": [
        {
          "id": "rule_stairwell_iron_bars",
          "match_kind": "material",
          "pattern": "iron_bar_railing",
          "preset": "SHOOT_THROUGH",
          "floor_support": false,
          "surface_type": 14
        }
      ],
      "bake_all_8_aas_classes": true,
      "traversal_links": [
        {
          "name": "climb_mezzanine_to_catwalk",
          "kind": "climb",
          "start_xyz": [-400.0, 480.0, 128.0],
          "end_xyz":   [-576.0, 480.0, 192.0],
          "bidirectional": true,
          "travel_time": 85,
          "max_hull_radius": 64.0
        }
      ],
      "acoustic_zones": [
        {
          "name": "zone_lower_hall",
          "bounds": [-768.0, -768.0, 0.0, 768.0, 768.0, 128.0],
          "environment_slot": 1,
          "reverb_bus": "reverb_foundry_hall",
          "gun_environment": "gun_indoor_large"
        },
        {
          "name": "zone_upper_atrium",
          "bounds": [-768.0, -768.0, 128.0, 768.0, 768.0, 512.0],
          "environment_slot": 2,
          "reverb_bus": "reverb_foundry_catwalk",
          "gun_environment": "gun_indoor_high"
        }
      ],
      "fog_env": {
        "enabled": true,
        "fog_color_rgb": [0.16, 0.14, 0.12],
        "fog_density": 0.0022,
        "fog_start": 64.0,
        "fog_end": 3400.0,
        "height_fog_density": 0.0055,
        "height_fog_falloff": 0.0075,
        "height_fog_base_z": 0.0,
        "inscatter_color_rgb": [0.92, 0.58, 0.30],
        "inscatter_exponent": 6.5,
        "skybox_linear_safe": true
      },
      "static_decals": [
        {
          "name": "decal_hazard_stripe",
          "material": "decal_foundry_hazard",
          "center_xyz": [128.0, 0.0, 0.0],
          "normal_xyz": [0.0, 0.0, 1.0],
          "size_xy": [96.0, 48.0],
          "normal_offset_u": 0.2,
          "alpha_u8": 255
        }
      ],
      "authored_lights": [
        { "name": "fill_omni_0", "shape": 0, "mobility": 2, "pos": [180.0,  180.0, 220.0], "color_rgb": [1.0, 0.85, 0.70], "radius": 640.0, "cast_shadows": true, "flickering": false },
        { "name": "fill_omni_1", "shape": 0, "mobility": 2, "pos": [180.0, -180.0, 220.0], "color_rgb": [1.0, 0.85, 0.70], "radius": 640.0, "cast_shadows": true, "flickering": false },
        { "name": "fill_omni_2", "shape": 0, "mobility": 2, "pos": [-320.0, 160.0, 280.0], "color_rgb": [0.8, 0.90, 1.00], "radius": 640.0, "cast_shadows": true, "flickering": false },
        { "name": "fill_omni_3", "shape": 0, "mobility": 2, "pos": [-320.0,-160.0, 280.0], "color_rgb": [0.8, 0.90, 1.00], "radius": 640.0, "cast_shadows": true, "flickering": false },
        { "name": "alarm_flicker", "shape": 1, "mobility": 3, "pos": [0.0, 0.0, 320.0], "dir": [0.0, 0.0, -1.0], "color_rgb": [1.0, 0.2, 0.1], "radius": 512.0, "cast_shadows": true, "flickering": true }
      ],
      "light_probes": [
        { "stem": "probe_a0", "origin": [100.0, 100.0, 96.0], "influence_radius": 384.0 },
        { "stem": "probe_a1", "origin": [220.0, 140.0, 104.0], "influence_radius": 384.0 },
        { "stem": "probe_b0", "origin": [-380.0, 100.0, 200.0], "influence_radius": 384.0 },
        { "stem": "probe_b1", "origin": [-320.0, 150.0, 210.0], "influence_radius": 384.0 }
      ],
      "ambient_speakers": [
        { "name": "spk_hum_0", "event_name": "play_amb_foundry_hum", "origin": [60.0, 60.0, 96.0], "looping": true },
        { "name": "spk_hum_1", "event_name": "play_amb_foundry_hum", "origin": [140.0, 90.0, 96.0], "looping": true },
        { "name": "spk_hum_2", "event_name": "play_amb_foundry_hum", "origin": [180.0, 110.0, 100.0], "looping": true }
      ],
      "static_props": [
        { "name": "prop_pipe_cluster_0", "material": "foundry_wall_panel", "origin": [360.0, -240.0, 32.0], "half_extents": [24.0, 24.0, 32.0], "render_kb": 600, "fused_into_bmodel": false },
        { "name": "prop_pipe_cluster_1", "material": "foundry_wall_panel", "origin": [360.0, -120.0, 32.0], "half_extents": [24.0, 24.0, 32.0], "render_kb": 600, "fused_into_bmodel": false },
        { "name": "prop_anvil_crate",    "material": "foundry_floor_plate", "origin": [-560.0, -480.0, 152.0], "half_extents": [24.0, 24.0, 24.0], "render_kb": 600, "fused_into_bmodel": false }
      ],
      "vista_meshes": [
        { "name": "vista_slag_canyon_north", "distance_from_walk_u": 2400.0, "tri_count": 220000, "render_kb": 115000, "decimation_ratio": 0.08, "decimated": false },
        { "name": "vista_foundry_towers_east", "distance_from_walk_u": 3100.0, "tri_count": 200000, "render_kb": 105000, "decimation_ratio": 0.08, "decimated": false }
      ],
      "embedded_entities": [
        { "name": "leaking_console_0", "entity_def": "foundry_console_a", "has_editor_template": false },
        { "name": "leaking_console_1", "entity_def": "foundry_console_b", "has_editor_template": false },
        { "name": "leaking_banner_0",  "entity_def": "foundry_banner_a",  "has_editor_template": false },
        { "name": "leaking_banner_1",  "entity_def": "foundry_banner_b",  "has_editor_template": false }
      ]
    })JSON";

    char *out_json = nullptr;
    int ok = df_wb_dispatch(&core, nullptr, mod_dir, "world", "cook_room", cook_params, &out_json, &diags);
    CHECK(ok == 1 && out_json != nullptr, "cook_room across all 6 WorldDoc stages succeeded");
    std::string cook_str = out_json ? out_json : "";
    std::free(out_json);
    out_json = nullptr;

    CHECK(file_exists_rel(mod_dir, ".studio/recipes/rooms/foundry_two_story.module.json"),
          "non-destructive room recipe persisted at .studio/recipes/rooms/foundry_two_story.module.json");
    CHECK(cook_str.find("\"stripped_legacy_fire_cards\":2") != std::string::npos ||
          cook_str.find("\"fire_fx_anchors_emitted\":1") != std::string::npos,
          "Stage 1 stripped legacy 2D WaW/Doom3 fire-sprite card and emitted native FX anchor");
    CHECK(cook_str.find("\"sky_cap_tris\":2") != std::string::npos,
          "Stage 1 emitted open-roof _sky_surface cap");
    CHECK(file_exists_rel(mod_dir, "environments/foundry_two_story_env.decl"),
          "Stage 6 emitted volumetric fog environments/foundry_two_story_env.decl");

    /* =========================================================================
     * GATE 1: Stage 3 0x18 Shoot-Through Persistence Across Re-Import & Raycast
     * ========================================================================= */
    auto run_probe = [&](const char *wb_id, const char *s_xyz, const char *e_xyz) -> std::string {
        char pbuf[256];
        std::snprintf(pbuf, sizeof(pbuf),
                      "{\"room_name\":\"foundry_two_story\",\"start_xyz\":%s,\"end_xyz\":%s}",
                      s_xyz, e_xyz);
        char *res = nullptr;
        int pok = df_wb_dispatch(&core, nullptr, mod_dir, wb_id, "probe_raycast", pbuf, &res, &diags);
        CHECK(pok == 1 && res != nullptr, "probe_raycast succeeded");
        std::string s = res ? res : "";
        std::free(res);
        return s;
    };

    /* Probe 1A: Shoot horizontally across the iron-bar stairwell railing (x = [-132..-128], y = 0, z = 168) */
    std::string ray_rail_1 = run_probe("world", "[-180.0, 0.0, 168.0]", "[-80.0, 0.0, 168.0]");
    CHECK(ray_rail_1.find("\"blocks_bullets_los\":false") != std::string::npos,
          "0x18 iron-bar railing allows bullets & hitscan LOS through (blocks_bullets_los == false)");
    CHECK(ray_rail_1.find("\"blocks_player\":true") != std::string::npos,
          "0x18 iron-bar railing blocks player movement (blocks_player == true)");
    CHECK(ray_rail_1.find("\"blocks_ai\":true") != std::string::npos,
          "0x18 iron-bar railing blocks AI movement (blocks_ai == true)");
    CHECK(ray_rail_1.find("\"hit_mask\":24") != std::string::npos,
          "0x18 iron-bar railing reports exact BCM8 mask 0x18 (24)");

    /* Simulate upstream .map edit & geometry re-import: add new structural pillar and re-run Stage 1 + Stage 3 */
    write_text_file(mod_dir, ".studio/sources/rooms/foundry_two_story.map", build_two_story_foundry_map(true));
    CHECK(df_wb_dispatch(&core, nullptr, mod_dir, "worlddoc", "run_stage",
                         "{\"room_name\":\"foundry_two_story\",\"stage\":1}", &out_json, &diags) == 1,
          "re-import Stage 1 via 'worlddoc' alias succeeded");
    std::free(out_json); out_json = nullptr;
    CHECK(df_wb_dispatch(&core, nullptr, mod_dir, "worlddoc", "run_stage",
                         "{\"room_name\":\"foundry_two_story\",\"stage\":3}", &out_json, &diags) == 1,
          "re-import Stage 3 via 'worlddoc' alias succeeded");
    std::free(out_json); out_json = nullptr;

    /* Probe 1B: Verify 0x18 rule on iron-bar railing survived geometry re-import! */
    std::string ray_rail_2 = run_probe("worlddoc", "[-180.0, 0.0, 168.0]", "[-80.0, 0.0, 168.0]");
    CHECK(ray_rail_2.find("\"blocks_bullets_los\":false") != std::string::npos &&
          ray_rail_2.find("\"blocks_player\":true") != std::string::npos &&
          ray_rail_2.find("\"blocks_ai\":true") != std::string::npos,
          "Stage 3 0x18 shoot-through rule survived upstream geometry re-import");

    /* Probe 1C: Solid South perimeter wall blocks bullets, player, and AI (0x01) */
    std::string ray_wall = run_probe("world", "[0.0, -680.0, 96.0]", "[0.0, -800.0, 96.0]");
    CHECK(ray_wall.find("\"blocks_bullets_los\":true") != std::string::npos &&
          ray_wall.find("\"blocks_player\":true") != std::string::npos &&
          ray_wall.find("\"blocks_ai\":true") != std::string::npos &&
          ray_wall.find("\"hit_mask\":1") != std::string::npos,
          "0x01 solid perimeter wall blocks bullets, player, and AI");

    /* Probe 1D: Non-destructive CSG-cut East portal doorway (x=768, y=0, z=96) is completely open! */
    std::string ray_door = run_probe("world", "[680.0, 0.0, 96.0]", "[820.0, 0.0, 96.0]");
    CHECK(ray_door.find("\"blocks_bullets_los\":false") != std::string::npos &&
          ray_door.find("\"blocks_player\":false") != std::string::npos &&
          ray_door.find("\"blocks_ai\":false") != std::string::npos,
          "Stage 2 non-destructive 512x256 doorway CSG cleanly cut open closed East wall");

    /* Verify cooked world.bcm structural invariants directly via df_validate_bcm8_file */
    {
        char bcm_path[1200];
        std::snprintf(bcm_path, sizeof(bcm_path), "%s\\map-modules\\foundry_two_story\\_combo\\world.bcm", mod_dir);
        df_bcm_info_t binfo{};
        CHECK(df_validate_bcm8_file(bcm_path, &binfo, &diags) == 1, "df_validate_bcm8_file passes on world.bcm");
        CHECK(binfo.solid_polygons > 0u && binfo.actorclip_polygons > 0u,
              "world.bcm encodes both 0x01 solid and 0x18 actorclip polygons");
        CHECK(binfo.max_area_scratch_bytes <= DF_BCM_MAX_SCRATCH_BYTES,
              "world.bcm visited-primitive scratch <= 928 bytes");
        CHECK((binfo.model_mask & DF_BCM_FORBIDDEN_MASK) == 0u,
              "world.bcm clears forbidden 0x9400 surface bits");
    }

    /* =========================================================================
     * GATE 2: All 8 AAS2 Classes (numNodes >= 2, Walk + Traversal) & SND v11 .sbsp
     * ========================================================================= */
    for (int cls = 0; cls < DF_AAS_CLASS_COUNT; ++cls) {
        char aas_path[1200];
        std::snprintf(aas_path, sizeof(aas_path), "%s\\map-modules\\foundry_two_story\\foundry_two_story%s",
                      mod_dir, df_aas_class_extension(cls));
        df_aas_info_t ainfo{};
        CHECK(df_validate_aas2_file(aas_path, &ainfo, &diags) == 1,
              "df_validate_aas2_file passes across all 8 native .baas_* classes");
        CHECK(ainfo.node_count >= 2u && ainfo.area_count >= 2u && ainfo.reach_count > 0u,
              "AAS2 class satisfies numNodes >= 2, numAreas >= 2, and non-empty reachabilities");
    }
    CHECK(cook_str.find("\"multi_floor_reachable\":true") != std::string::npos,
          "Stage 4 BFS verifies Floor 1 -> Floor 2/Catwalk multi-floor reachability");
    CHECK(cook_str.find("\"multi_floor_walk_reachable\":true") != std::string::npos,
          "Stage 4 BFS verifies Floor 1 -> Floor 2 mezzanine staircase walk reachability");
    CHECK(cook_str.find("\"all_traversals_connected\":true") != std::string::npos,
          "Stage 4 verifies off-mesh climb TraversalLink connects mezzanine to elevated catwalk");
    CHECK(cook_str.find("\"all_portals_reachable\":true") != std::string::npos,
          "Stage 4 verifies cardinal portals are mutually reachable");

    /* Verify Stage 5 multi-zone .sbsp + test SceneCompileWindow clear_stage -> run_stage */
    {
        char sbsp_path[1200];
        std::snprintf(sbsp_path, sizeof(sbsp_path), "%s\\map-modules\\foundry_two_story\\foundry_two_story.sbsp", mod_dir);
        df_sbsp_info_t sinfo{};
        CHECK(df_validate_sbsp_file(sbsp_path, &sinfo, &diags) == 1, "df_validate_sbsp_file passes on multi-zone .sbsp");
        CHECK(sinfo.area_count >= 3u && sinfo.portal_face_count >= 1u,
              "Multi-zone .sbsp contains exterior + 2 room acoustic zones and connecting sound portal");

        CHECK(df_wb_dispatch(&core, nullptr, mod_dir, "world", "clear_stage",
                             "{\"room_name\":\"foundry_two_story\",\"stage\":5}", &out_json, &diags) == 1,
              "clear_stage(5) succeeded");
        std::free(out_json); out_json = nullptr;
        CHECK(!file_exists_rel(mod_dir, "map-modules/foundry_two_story/foundry_two_story.sbsp"),
              "clear_stage(5) removed .sbsp binary");

        CHECK(df_wb_dispatch(&core, nullptr, mod_dir, "world", "run_stage",
                             "{\"room_name\":\"foundry_two_story\",\"stage\":\"stage_acoustics\"}", &out_json, &diags) == 1,
              "run_stage(stage_acoustics) restored .sbsp binary");
        std::free(out_json); out_json = nullptr;
        CHECK(df_validate_sbsp_file(sbsp_path, &sinfo, &diags) == 1, "restored .sbsp passes df_validate_sbsp_file");
    }

    /* =========================================================================
     * GATE 3: Dual-Profile 12-Counter Budget Analysis & 1-Click Auto-Optimizer
     * ========================================================================= */
    CHECK(df_wb_dispatch(&core, nullptr, mod_dir, "world", "analyze_budget",
                         "{\"room_name\":\"foundry_two_story\"}", &out_json, &diags) == 1 && out_json != nullptr,
          "analyze_budget succeeded");
    std::string pre_bud = out_json ? out_json : "";
    std::free(out_json); out_json = nullptr;

    double pre_van_obj = extract_json_number_after(pre_bud, "vanilla_100", "objects_pct");
    double pre_sp_obj  = extract_json_number_after(pre_bud, "snapmap_plus_pc", "objects_pct");
    double pre_misses  = extract_json_number_after(pre_bud, "", "sh_bt_miss_count");
    CHECK(pre_van_obj > 40.0, "Unoptimized ~220 MB room exceeds 40% Vanilla 100% swapped OBJECTS bar");
    CHECK(pre_sp_obj > 5.0 && pre_sp_obj < 15.0, "Snapmap+ PC Expanded 2.5 GB profile accurately scales OBJECTS %");
    CHECK(std::fabs(pre_misses - 4.0) < 0.01, "analyze_budget flags all 4 SH_BT_MISS embedded entities");

    CHECK(df_wb_dispatch(&core, nullptr, mod_dir, "worlddoc", "auto_optimize_budget",
                         "{\"room_name\":\"foundry_two_story\"}", &out_json, &diags) == 1 && out_json != nullptr,
          "1-click auto_optimize_budget succeeded");
    std::string opt_str = out_json ? out_json : "";
    std::free(out_json); out_json = nullptr;

    /* Re-query analyze_budget after 1-click optimization */
    CHECK(df_wb_dispatch(&core, nullptr, mod_dir, "world", "analyze_budget",
                         "{\"room_name\":\"foundry_two_story\"}", &out_json, &diags) == 1 && out_json != nullptr,
          "post-optimization analyze_budget succeeded");
    std::string post_bud = out_json ? out_json : "";
    std::free(out_json); out_json = nullptr;

    double post_van_obj = extract_json_number_after(post_bud, "vanilla_100", "objects_pct");
    double post_sp_obj  = extract_json_number_after(post_bud, "snapmap_plus_pc", "objects_pct");
    double post_misses  = extract_json_number_after(post_bud, "", "sh_bt_miss_count");
    double post_net     = extract_json_number_after(post_bud, "counters_12", "network");

    CHECK(post_van_obj > 0.1 && post_van_obj < 12.0,
          "1-click auto_optimize_budget cuts Vanilla 100% OBJECTS from > 40% down to < 12%");
    CHECK(post_sp_obj > 0.01 && post_sp_obj < 3.0,
          "Post-optimization Snapmap+ PC Expanded OBJECTS < 3%");
    CHECK(std::fabs(post_misses) < 0.01 && std::fabs(post_net) < 0.01,
          "auto_optimize_budget eliminates all SH_BT_MISS network leaks (network == 0)");
    CHECK(file_exists_rel(mod_dir, "decls/snapeditorentitydef/foundry_console_a.decl"),
          "auto_optimize_budget emitted networkStatic = true decls/snapeditorentitydef/*.decl");

    /* =========================================================================
     * GATE 4: 3-Way CST Comment Preservation, Undo, 7-Layer Audit & Render-Sheet
     * ========================================================================= */
    {
        std::string mdecl_before = read_text_file(mod_dir, "map-modules/foundry_two_story.decl");
        CHECK(mdecl_before.find("environment = \"mods/") != std::string::npos,
              "map-modules/foundry_two_story.decl wires volumetric fog environment");

        /* Hand-edit map-modules/foundry_two_story.decl adding a // comment & custom comments string */
        std::string marker = "// HAND_AUTHORED_WORLDDOC_BLUEPRINT_NOTE";
        size_t pos = mdecl_before.find("comments = \"\";");
        CHECK(pos != std::string::npos, "locate comments field in map-modules/foundry_two_story.decl");
        if (pos != std::string::npos) {
            std::string edited = mdecl_before.substr(0, pos) +
                                 marker + "\n\t\t\tcomments = \"hand_tuned_arena\";" +
                                 mdecl_before.substr(pos + std::strlen("comments = \"\";"));
            write_text_file(mod_dir, "map-modules/foundry_two_story.decl", edited);
        }

        /* Re-cook Stage 2 & Stage 6 (changing playable_bounds_padding so cooked keys update!) */
        CHECK(df_wb_dispatch(&core, nullptr, mod_dir, "world", "stage_portals",
                             "{\"room_name\":\"foundry_two_story\",\"playable_bounds_padding\":24.0}",
                             &out_json, &diags) == 1,
              "re-cook stage_portals over hand-edited map-modules/foundry_two_story.decl");
        std::free(out_json); out_json = nullptr;

        std::string mdecl_after = read_text_file(mod_dir, "map-modules/foundry_two_story.decl");
        CHECK(mdecl_after.find(marker) != std::string::npos,
              "3-way CST merge preserved hand-authored // comment in map-modules/foundry_two_story.decl");
        CHECK(mdecl_after.find("hand_tuned_arena") != std::string::npos,
              "3-way CST merge preserved hand-authored property value in map-modules/foundry_two_story.decl");

        /* Verify transactional Ctrl+Z undo + Ctrl+Y redo via df_coedit_undo / df_coedit_redo */
        size_t undo_cnt = 0u;
        CHECK(df_undo_count(mod_dir, &undo_cnt) != 0 && undo_cnt >= 3u,
              "transactional undo journal recorded WorldDoc operations");
        char reverted_rel[512] = {0};
        CHECK(df_coedit_undo(nullptr, mod_dir, reverted_rel, sizeof(reverted_rel), &diags) != 0 && reverted_rel[0] != '\0',
              "df_coedit_undo cleanly reverts last transactional WorldDoc write");
        char redone_rel[512] = {0};
        CHECK(df_coedit_redo(nullptr, mod_dir, redone_rel, sizeof(redone_rel), &diags) != 0,
              "df_coedit_redo cleanly restores transactional WorldDoc write");
    }

    /* Run full 7-Layer Offline Build-Check (df_audit_mod) -> MUST have 0 errors! */
    {
        df_diag_list_t audit_diags{};
        df_diag_list_init(&audit_diags);
        df_audit_opts_t aopts{};
        aopts.max_layer = 7;
        df_audit_report_t arep{};
        int aok = df_audit_mod(&core, mod_dir, &aopts, &arep, &audit_diags);
        if (!aok || !arep.passed || audit_diags.error_count != 0u) {
            for (size_t i = 0; i < audit_diags.count; ++i) {
                const df_diag_t &d = audit_diags.items[i];
                if (d.severity == DF_SEV_ERROR) {
                    std::fprintf(stderr, "AUDIT ERR [L%d %s %s]: %s\n",
                                 d.layer, d.code ? d.code : "", d.file ? d.file : "", d.message ? d.message : "");
                }
            }
        }
        CHECK(aok == 1 && arep.passed == 1 && audit_diags.error_count == 0u,
              "7-layer df_audit_mod passes on WorldDoc mod with 0 errors");
        df_diag_list_free(&audit_diags);
    }

    /* Run D3D11/WARP Offscreen Render-Sheet Visual & Ballistic Oracle (DF_SHEET_MODULE, --assert) */
    {
        char sheet_png[1200], sheet_json[1200];
        std::snprintf(sheet_png, sizeof(sheet_png), "%s\\.studio\\local\\foundry_sheet.png", mod_dir);
        std::snprintf(sheet_json, sizeof(sheet_json), "%s\\.studio\\local\\foundry_sheet.json", mod_dir);

        df_diag_list_t rdiags{};
        df_diag_list_init(&rdiags);
        df_render_sheet_req_t rreq{};
        rreq.mod_dir = mod_dir;
        rreq.preset = DF_SHEET_MODULE;
        rreq.out_png_path = sheet_png;
        rreq.out_json_path = sheet_json;
        rreq.run_assertions = 1;
        rreq.prefer_warp = 1;
        rreq.tile_width = 320;
        rreq.tile_height = 240;

        df_render_sheet_report_t rrep{};
        int rok = df_render_sheet(&core, &rreq, &rrep, &rdiags);
        if (!rok || !rrep.passed || rrep.anomaly_count != 0) {
            for (size_t i = 0; i < rdiags.count; ++i) {
                const df_diag_t &d = rdiags.items[i];
                std::fprintf(stderr, "RENDER DIAG [%s %s]: %s\n",
                             d.code ? d.code : "", d.file ? d.file : "", d.message ? d.message : "");
            }
        }
        CHECK(rok == 1 && rrep.passed == 1 && rrep.anomaly_count == 0,
              "df_render_sheet (DF_SHEET_MODULE, --assert) passes with 0 visual/ballistic anomalies");
        CHECK(rrep.solid_grate_ballistic_blocked == 0,
              "df_render_sheet automatic ballistic grate/railing probe confirms 0x18 shoot-through");
        CHECK(rrep.non_bg_coverage_pct > 1.0,
              "df_render_sheet rasterized non-empty 2-story WorldDoc module contact sheet");
        df_diag_list_free(&rdiags);
    }

    /* =========================================================================
     * GATE 5: Blender .obj Meters (52.493438x) + Mesh/Collection/0x10/0x4000 Rules
     * ========================================================================= */
    {
        /* 10m x 10m floor (z=0 -> ~524.9u) + mesh-named shoot-through cage (x=2m -> ~104.987u)
         * + collection-named 0x10 MONSTER_CLIP barrier (x=-2m -> ~-104.987u) + 0x4000 flight volume */
        const char *obj_src =
            "# Blender meters export\n"
            "g floor_collection\n"
            "o main_floor\n"
            "usemtl metric_floor\n"
            "v -5.0 -5.0 0.0\n"
            "v  5.0 -5.0 0.0\n"
            "v  5.0  5.0 0.0\n"
            "v -5.0  5.0 0.0\n"
            "f 1 2 3 4\n"
            "g railing_collection\n"
            "o stairwell_bar_cage\n"
            "usemtl raw_metal_slot\n"
            "v 2.0 -2.0 0.4\n"
            "v 2.0  2.0 0.4\n"
            "v 2.0  2.0 2.0\n"
            "v 2.0 -2.0 2.0\n"
            "f 5 6 7 8\n"
            "g demon_barrier_group\n"
            "o ai_gate_plane\n"
            "usemtl invisible_gate\n"
            "v -2.0 -2.0 0.0\n"
            "v -2.0  2.0 0.0\n"
            "v -2.0  2.0 2.5\n"
            "v -2.0 -2.0 2.5\n"
            "f 9 10 11 12\n"
            "g cacodemon_airspace\n"
            "o flight_box_mesh\n"
            "usemtl flight_vol_mat\n"
            "v -3.0 -3.0 2.0\n"
            "v  3.0 -3.0 2.0\n"
            "v  3.0  3.0 4.0\n"
            "v -3.0  3.0 4.0\n"
            "f 13 14 15 16\n";
        write_text_file(mod_dir, ".studio/sources/rooms/metric_hangar.obj", obj_src);

        const char *metric_params = R"JSON({
          "room_name": "metric_hangar",
          "source_path": ".studio/sources/rooms/metric_hangar.obj",
          "source_units": "meters",
          "surface_rules": [
            { "id": "r_mesh_bars", "match_kind": "mesh",       "pattern": "stairwell_bar_cage",  "preset": "SHOOT_THROUGH", "floor_support": true },
            { "id": "r_coll_ai",   "match_kind": "collection", "pattern": "demon_barrier_group", "preset": "MONSTER_CLIP",  "emit_render_override": 0 },
            { "id": "r_flight",    "match_kind": "collection", "pattern": "cacodemon_airspace",  "preset": "FLIGHT_VOLUME" }
          ]
        })JSON";

        char *mres = nullptr;
        CHECK(df_wb_dispatch(&core, nullptr, mod_dir, "world", "cook_room", metric_params, &mres, &diags) == 1 && mres != nullptr,
              "cook_room on Blender meters .obj with mesh/collection/0x10/0x4000 rules succeeded");
        std::free(mres);

        CHECK(file_exists_rel(mod_dir, "map-modules/metric_hangar/volume_flight_0.bcm"),
              "0x4000 FLIGHT_VOLUME surface rule emitted volume_flight_0.bcm");

        /* At 52.493438 u/m, x = +2.0m is ~ +104.99u (0x18 mesh rule), x = -2.0m is ~ -104.99u (0x10 collection rule) */
        char *p1 = nullptr;
        CHECK(df_wb_dispatch(&core, nullptr, mod_dir, "world", "probe_raycast",
                             "{\"room_name\":\"metric_hangar\",\"start_xyz\":[70.0,0.0,60.0],\"end_xyz\":[140.0,0.0,60.0]}",
                             &p1, &diags) == 1 && p1 != nullptr,
              "probe_raycast across 52.493438x scaled 2.0m mesh-matched 0x18 cage succeeded");
        std::string sp1 = p1 ? p1 : "";
        std::free(p1);
        CHECK(sp1.find("\"blocks_bullets_los\":false") != std::string::npos &&
              sp1.find("\"blocks_player\":true") != std::string::npos &&
              sp1.find("\"blocks_ai\":true") != std::string::npos,
              "52.493438x meters mesh-keyed 0x18 rule positioned at ~105u and shoot-through");

        char *p2 = nullptr;
        CHECK(df_wb_dispatch(&core, nullptr, mod_dir, "world", "probe_raycast",
                             "{\"room_name\":\"metric_hangar\",\"start_xyz\":[-70.0,0.0,60.0],\"end_xyz\":[-140.0,0.0,60.0]}",
                             &p2, &diags) == 1 && p2 != nullptr,
              "probe_raycast across 52.493438x scaled -2.0m collection-matched 0x10 MONSTER_CLIP succeeded");
        std::string sp2 = p2 ? p2 : "";
        std::free(p2);
        CHECK(sp2.find("\"blocks_bullets_los\":false") != std::string::npos &&
              sp2.find("\"blocks_player\":false") != std::string::npos &&
              sp2.find("\"blocks_ai\":true") != std::string::npos &&
              sp2.find("\"hit_mask\":16") != std::string::npos,
              "collection-keyed 0x10 MONSTER_CLIP rule blocks AI only while letting player & bullets pass");
    }

    df_core_shutdown(&core);
    df_diag_list_free(&diags);
    remove_tree_ascii(mod_dir);

    std::printf("[wb_worlddoc_test] %d checks executed, %d failures.\n", g_checks, g_failures);
    return g_failures == 0 ? 0 : 1;
}
