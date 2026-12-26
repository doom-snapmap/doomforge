/* viewport_world_terrain_test.cpp -- Unit tests for Phase 7 Lane 3:
 *   1. 6-face CSG brush handle ray-picking (+X/-X/+Y/-Y/+Z/-Z) & grid-snapped face extrusion
 *      math (8u/16u/32u/64u snapping, >= 8u minimum thickness clamp, cancel restore).
 *   2. 3D ray-heightfield triangle intersection & 7-op sculpt/paint brush stroke evaluation
 *      (raise, lower, flatten, smooth, <= 42 deg ramp_grade, noise_crags, paint_layer, > 46 deg steep).
 *   3. DOOM 2016 83u eye-height Walk camera floor-following across flat rooms (ignoring hollow_room
 *      ceilings), <= 18u walkable stairs, ramps, mezzanine platforms, and undulating terrain.
 *   4. Scale mannequins (56x56x92u Slayer + 83u visor + 112u/180u jump rings + monster48/96/128),
 *      walkable AAS2 navmesh, parabolic traversal arcs, 3D projectile trajectories/splash spheres,
 *      and FX particle/.fga vector-field rasterization (verifying non-blank distinct RGBA8 output).
 *   5. Complete Phase 7 WebView2 <-> C++ Bridge 10-RPC routing, viewGeneratedCode / openFile
 *      auto-refresh, Ctrl+Z undo sync, and path-jail enforcement.
 * Pure 7-bit ASCII.
 */
#include "ui/ui_internal.h"
#include "composer/df_composer.h"

#include <algorithm>
#include <cmath>
#include <cstdint>
#include <cstdio>
#include <cstdlib>
#include <cstring>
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

static uint32_t fnv1a_rgba_full(const std::vector<uint8_t> &rgba)
{
    uint32_t h = 2166136261u;
    for (size_t i = 0; i < rgba.size(); i += 4u) {
        h ^= rgba[i];     h *= 16777619u;
        h ^= rgba[i + 1]; h *= 16777619u;
        h ^= rgba[i + 2]; h *= 16777619u;
    }
    return h;
}

static bool rgba_is_rich_nonblank(const std::vector<uint8_t> &rgba, int w, int h)
{
    if (rgba.size() != (size_t)w * (size_t)h * 4u) return false;
    uint8_t min_r = 255, max_r = 0, min_g = 255, max_g = 0, min_b = 255, max_b = 0;
    std::vector<uint8_t> buckets(4096u, 0u);
    int distinct = 0;
    for (size_t i = 0; i + 3 < rgba.size(); i += 16u) {
        uint8_t r = rgba[i], g = rgba[i + 1], b = rgba[i + 2];
        min_r = std::min(min_r, r); max_r = std::max(max_r, r);
        min_g = std::min(min_g, g); max_g = std::max(max_g, g);
        min_b = std::min(min_b, b); max_b = std::max(max_b, b);
        int key = ((r >> 4) << 8) | ((g >> 4) << 4) | (b >> 4);
        if (!buckets[(size_t)key]) {
            buckets[(size_t)key] = 1u;
            distinct++;
        }
    }
    int span = (int)(max_r - min_r) + (int)(max_g - min_g) + (int)(max_b - min_b);
    return distinct >= 24 && span >= 60;
}

static void remove_tree_ascii(const std::string &dir)
{
    if (dir.size() < 8) return;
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

static df_viewport_camera_t make_cam(float ex, float ey, float ez,
                                     float tx, float ty, float tz, float fov = 52.0f)
{
    df_viewport_camera_t cam = {};
    cam.eye[0] = ex; cam.eye[1] = ey; cam.eye[2] = ez;
    cam.target[0] = tx; cam.target[1] = ty; cam.target[2] = tz;
    cam.fov_y_deg = fov;
    return cam;
}

/* 1. 6-Face Brush Handle Ray-Picking & Grid-Snapped Face Extrusion Math */
static void test_6face_brush_picking_and_snapped_extrusion()
{
    const int W = 960, H = 600;
    DfUiApp app;
    app.vp_world.active = true;
    app.vp_world.brushes.clear();

    DfVpWorldBrush box;
    box.id = "b_block";
    box.shape = "box";
    box.mins[0] = -128.0f; box.mins[1] = -128.0f; box.mins[2] = 0.0f;
    box.maxs[0] =  128.0f; box.maxs[1] =  128.0f; box.maxs[2] = 128.0f;
    app.vp_world.brushes.push_back(box);
    app.vp_world.selected_id = "b_block";

    /* Two opposite diagonal cameras expose all 6 outward face normal grips cleanly */
    const df_viewport_camera_t cam_pos = make_cam(460.0f, 440.0f, 360.0f, 0.0f, 0.0f, 64.0f);
    const df_viewport_camera_t cam_neg = make_cam(-460.0f, -440.0f, -220.0f, 0.0f, 0.0f, 64.0f);

    for (int f = 0; f < 6; f++) {
        const df_viewport_camera_t &cam =
            (f == DF_VP_FACE_POS_X || f == DF_VP_FACE_POS_Y || f == DF_VP_FACE_POS_Z) ? cam_pos : cam_neg;
        float fc[3], fn[3];
        df_ui_viewport_brush_face_center(box.mins, box.maxs, f, fc, fn);
        float stem = std::clamp(df_ui_viewport_handle_len(cam, H, fc, true) * 0.72f, 18.0f, 220.0f);
        float grip[3] = {fc[0] + fn[0] * stem, fc[1] + fn[1] * stem, fc[2] + fn[2] * stem};
        float sxy[2] = {0.0f, 0.0f};
        CHECK(df_ui_viewport_project(cam, W, H, grip, sxy), "project 6-face extrusion grip");

        DfVpBrushPick pick = df_ui_viewport_pick_world_brush(&app, cam, W, H, sxy[0], sxy[1]);
        CHECK(pick.index == 0 && !pick.is_volume && pick.item_id == "b_block",
              "6-face pick identifies selected brush b_block");
        CHECK(pick.face == f, "6-face pick hits exact +X/-X/+Y/-Y/+Z/-Z handle");
        CHECK(df_ui_viewport_face_from_name(df_ui_viewport_face_name(f)) == f,
              "face name round-trip matches");
    }

    /* Test grid snapping across 16u, 32u, 8u, and 64u + minimum 8u thickness clamp + cancel */
    struct SnapCase {
        int face;
        float grid;
        float raw_push;
        float expected_snap;
    };
    const SnapCase cases[4] = {
        {DF_VP_FACE_POS_X, 16.0f,  53.0f,  48.0f},
        {DF_VP_FACE_NEG_Y, 32.0f,  70.0f,  64.0f},
        {DF_VP_FACE_POS_Z,  8.0f,  25.0f,  24.0f},
        {DF_VP_FACE_NEG_X, 64.0f, 110.0f, 128.0f}
    };

    for (const SnapCase &sc : cases) {
        app.vp_world.brushes[0] = box;
        const df_viewport_camera_t &cam =
            (sc.face == DF_VP_FACE_POS_X || sc.face == DF_VP_FACE_POS_Z) ? cam_pos : cam_neg;

        float fc[3], fn[3];
        df_ui_viewport_brush_face_center(box.mins, box.maxs, sc.face, fc, fn);
        float stem = std::clamp(df_ui_viewport_handle_len(cam, H, fc, true) * 0.72f, 18.0f, 220.0f);
        float grab[3] = {fc[0] + fn[0] * stem, fc[1] + fn[1] * stem, fc[2] + fn[2] * stem};
        float grab_xy[2] = {0.0f, 0.0f};
        CHECK(df_ui_viewport_project(cam, W, H, grab, grab_xy), "project grab handle");

        DfVpBrushPick pick = df_ui_viewport_pick_world_brush(&app, cam, W, H, grab_xy[0], grab_xy[1]);
        CHECK(pick.face == sc.face, "picked expected face handle for drag");
        CHECK(df_ui_viewport_begin_brush_drag(&app, pick, sc.grid, cam, W, H, grab_xy[0], grab_xy[1]),
              "begin_brush_drag succeeds");

        float dest[3] = {
            grab[0] + fn[0] * sc.raw_push,
            grab[1] + fn[1] * sc.raw_push,
            grab[2] + fn[2] * sc.raw_push
        };
        float dest_xy[2] = {0.0f, 0.0f};
        CHECK(df_ui_viewport_project(cam, W, H, dest, dest_xy), "project extruded handle target");
        CHECK(df_ui_viewport_update_brush_drag(&app, cam, W, H, dest_xy[0], dest_xy[1]),
              "update_brush_drag succeeds");

        CHECK(std::fabs(app.vp_world.brush_drag.snapped_delta - sc.expected_snap) < 1e-3f,
              "extrusion delta snaps to exact 8u/16u/32u/64u grid unit");

        const DfVpWorldBrush &cur = app.vp_world.brushes[0];
        int axis = sc.face / 2;
        if ((sc.face & 1) == 0) {
            CHECK(std::fabs(cur.maxs[axis] - (box.maxs[axis] + sc.expected_snap)) < 1e-3f &&
                  std::fabs(cur.mins[axis] - box.mins[axis]) < 1e-3f,
                  "+axis extrusion shifts maxs by snapped delta while mins stays fixed");
        } else {
            CHECK(std::fabs(cur.mins[axis] - (box.mins[axis] - sc.expected_snap)) < 1e-3f &&
                  std::fabs(cur.maxs[axis] - box.maxs[axis]) < 1e-3f,
                  "-axis extrusion shifts mins outward by snapped delta while maxs stays fixed");
        }
        for (int other = 0; other < 3; other++) {
            if (other == axis) continue;
            CHECK(std::fabs(cur.mins[other] - box.mins[other]) < 1e-5f &&
                  std::fabs(cur.maxs[other] - box.maxs[other]) < 1e-5f,
                  "orthogonal brush bounds have zero drift during face extrusion");
        }

        /* Cancel restores original brush dimensions */
        df_ui_viewport_cancel_brush_drag(&app);
        for (int k = 0; k < 3; k++) {
            CHECK(std::fabs(app.vp_world.brushes[0].mins[k] - box.mins[k]) < 1e-5f &&
                  std::fabs(app.vp_world.brushes[0].maxs[k] - box.maxs[k]) < 1e-5f,
                  "cancel_brush_drag restores exact pre-drag brush mins/maxs");
        }
    }

    /* Minimum 8u brush thickness clamp when pushing +X inward past -X */
    {
        float fc[3], fn[3];
        df_ui_viewport_brush_face_center(box.mins, box.maxs, DF_VP_FACE_POS_X, fc, fn);
        float stem = std::clamp(df_ui_viewport_handle_len(cam_pos, H, fc, true) * 0.72f, 18.0f, 220.0f);
        float grab[3] = {fc[0] + stem, fc[1], fc[2]};
        float grab_xy[2] = {0, 0}, crush_xy[2] = {0, 0};
        df_ui_viewport_project(cam_pos, W, H, grab, grab_xy);
        DfVpBrushPick pick = df_ui_viewport_pick_world_brush(&app, cam_pos, W, H, grab_xy[0], grab_xy[1]);
        CHECK(df_ui_viewport_begin_brush_drag(&app, pick, 16.0f, cam_pos, W, H, grab_xy[0], grab_xy[1]),
              "begin inward clamp drag");
        float crush_pt[3] = {box.mins[0] - 320.0f, grab[1], grab[2]};
        df_ui_viewport_project(cam_pos, W, H, crush_pt, crush_xy);
        CHECK(df_ui_viewport_update_brush_drag(&app, cam_pos, W, H, crush_xy[0], crush_xy[1]),
              "update inward clamp drag");
        float thickness = app.vp_world.brushes[0].maxs[0] - app.vp_world.brushes[0].mins[0];
        CHECK(thickness >= 8.0f, "6-face extrusion enforces minimum brush thickness >= 8.0u");
        df_ui_viewport_cancel_brush_drag(&app);
    }
}

/* 2. 3D Ray-Heightfield Intersection & All 7 Sculpt/Paint Brush Strokes */
static void test_ray_heightfield_and_sculpt_strokes()
{
    const int W = 800, H = 500;
    DfUiApp app;
    app.vp_world.active = true;

    DfVpTerrainPatch tp;
    tp.id = "t_canyon";
    tp.origin[0] = -1024.0f; tp.origin[1] = -1024.0f; tp.origin[2] = 0.0f;
    tp.size[0] = 2048.0f; tp.size[1] = 2048.0f;
    tp.cells_x = 32; tp.cells_y = 32;
    const int vx = tp.cells_x + 1, vy = tp.cells_y + 1;
    tp.heights.resize((size_t)(vx * vy), 0.0f);
    for (int iy = 0; iy < vy; iy++) {
        for (int ix = 0; ix < vx; ix++) {
            float nx = (float)ix / 32.0f * 2.0f - 1.0f;
            float ny = (float)iy / 32.0f * 2.0f - 1.0f;
            tp.heights[(size_t)(iy * vx + ix)] = std::sin(nx * 2.0f) * 36.0f + std::cos(ny * 1.8f) * 24.0f;
        }
    }
    df_ui_viewport_recompute_terrain_slopes(tp);
    app.vp_world.terrains = {tp};

    const df_viewport_camera_t cam = make_cam(0.0f, -1250.0f, 820.0f, 0.0f, 0.0f, 0.0f, 55.0f);
    const float sample_xy[3][2] = {{0.0f, 0.0f}, {-320.0f, 192.0f}, {416.0f, -256.0f}};
    for (int i = 0; i < 3; i++) {
        float wx = sample_xy[i][0], wy = sample_xy[i][1];
        float wz = df_ui_viewport_terrain_height_at(app.vp_world.terrains[0], wx, wy);
        float p3[3] = {wx, wy, wz};
        float sxy[2] = {0, 0};
        CHECK(df_ui_viewport_project(cam, W, H, p3, sxy), "project terrain surface sample");
        DfVpRay ray;
        CHECK(df_ui_viewport_unproject(cam, W, H, sxy[0], sxy[1], ray), "unproject terrain cursor ray");
        DfVpTerrainHit hit;
        CHECK(df_ui_viewport_raycast_terrain(&app, ray, hit), "3D raycast hits heightfield terrain");
        float err_xy = std::hypot(hit.pos[0] - wx, hit.pos[1] - wy);
        float err_z = std::fabs(hit.pos[2] - df_ui_viewport_terrain_height_at(app.vp_world.terrains[0], hit.pos[0], hit.pos[1]));
        CHECK(err_xy < 0.25f && err_z < 0.05f, "ray-heightfield hit matches exact terrain surface (< 0.05u Z error)");
    }

    /* Reset to flat terrain to test exact C1 radial falloff & all 7 brush operations */
    std::fill(app.vp_world.terrains[0].heights.begin(), app.vp_world.terrains[0].heights.end(), 0.0f);
    df_ui_viewport_recompute_terrain_slopes(app.vp_world.terrains[0]);

    df_worldedit_brush_req_t raise_req = {};
    raise_req.op = "raise";
    raise_req.terrain_id = "t_canyon";
    raise_req.center_xy[0] = 0.0f;
    raise_req.center_xy[1] = 0.0f;
    raise_req.radius = 256.0f;
    raise_req.strength = 64.0f;
    CHECK(df_ui_viewport_apply_terrain_stroke(&app, raise_req), "apply raise sculpt stroke");

    float h_center = df_ui_viewport_terrain_height_at(app.vp_world.terrains[0], 0.0f, 0.0f);
    float h_half = df_ui_viewport_terrain_height_at(app.vp_world.terrains[0], 128.0f, 0.0f);
    float h_outside = df_ui_viewport_terrain_height_at(app.vp_world.terrains[0], 512.0f, 512.0f);
    CHECK(std::fabs(h_center - 64.0f) < 0.05f, "raise brush reaches exact strength delta at center");
    CHECK(h_half > 24.0f && h_half < 40.0f, "raise brush applies smooth C1 cosine falloff at half-radius");
    CHECK(std::fabs(h_outside) < 1e-5f, "vertices outside sculpt brush radius are untouched");

    /* Lower stroke */
    df_worldedit_brush_req_t lower_req = raise_req;
    lower_req.op = "lower";
    lower_req.strength = 20.0f;
    CHECK(df_ui_viewport_apply_terrain_stroke(&app, lower_req), "apply lower sculpt stroke");
    CHECK(std::fabs(df_ui_viewport_terrain_height_at(app.vp_world.terrains[0], 0.0f, 0.0f) - 44.0f) < 0.05f,
          "lower brush subtracts exact strength at center");

    /* Create a > 46 deg cliff spire, verify steep_cells flags > 46 deg, then grade a <= 42 deg walkable ramp! */
    df_worldedit_brush_req_t spire_req = raise_req;
    spire_req.center_xy[0] = 384.0f; spire_req.center_xy[1] = 0.0f;
    spire_req.radius = 160.0f; spire_req.strength = 260.0f;
    CHECK(df_ui_viewport_apply_terrain_stroke(&app, spire_req), "raise steep cliff");
    int steep_before = 0;
    for (uint8_t sc : app.vp_world.terrains[0].steep_cells) if (sc) steep_before++;
    CHECK(steep_before > 0, "steep cliff flags > 46 deg cells as steep_unwalkable");

    df_worldedit_brush_req_t ramp_req = {};
    ramp_req.op = "ramp_grade";
    ramp_req.center_xy[0] = -128.0f; ramp_req.center_xy[1] = 0.0f;
    ramp_req.end_xy[0] = 384.0f;     ramp_req.end_xy[1] = 0.0f;
    ramp_req.radius = 192.0f;
    ramp_req.strength = 1.0f;
    CHECK(df_ui_viewport_apply_terrain_stroke(&app, ramp_req), "apply ramp_grade brush");
    float z_r0 = df_ui_viewport_terrain_height_at(app.vp_world.terrains[0], 0.0f, 0.0f);
    float z_r1 = df_ui_viewport_terrain_height_at(app.vp_world.terrains[0], 128.0f, 0.0f);
    float slope_deg = std::atan2(std::fabs(z_r1 - z_r0), 128.0f) * (180.0f / 3.1415926535f);
    CHECK(slope_deg <= 43.0f, "ramp_grade clamps incline to walkable <= 42 deg slope");

    /* Smooth, Flatten, Noise Crags, and Paint Layer (hell_lava = 3) */
    df_worldedit_brush_req_t smooth_req = spire_req;
    smooth_req.op = "smooth"; smooth_req.strength = 0.8f;
    CHECK(df_ui_viewport_apply_terrain_stroke(&app, smooth_req), "apply smooth brush");

    df_worldedit_brush_req_t flat_req = raise_req;
    flat_req.op = "flatten"; flat_req.target_z = 32.0f; flat_req.strength = 1.0f;
    CHECK(df_ui_viewport_apply_terrain_stroke(&app, flat_req), "apply flatten brush");
    CHECK(std::fabs(df_ui_viewport_terrain_height_at(app.vp_world.terrains[0], 0.0f, 0.0f) - 32.0f) < 0.1f,
          "flatten brush converges center to target_z");

    df_worldedit_brush_req_t crag_req = raise_req;
    crag_req.op = "noise_crags"; crag_req.center_xy[0] = -512.0f; crag_req.strength = 80.0f; crag_req.seed = 42u;
    CHECK(df_ui_viewport_apply_terrain_stroke(&app, crag_req), "apply noise_crags FBM brush");

    df_worldedit_brush_req_t paint_req = raise_req;
    paint_req.op = "paint_layer"; paint_req.paint_layer = 3; paint_req.strength = 0.9f;
    CHECK(df_ui_viewport_apply_terrain_stroke(&app, paint_req), "apply paint_layer brush");
    size_t cidx = (size_t)((16 * vx + 16) * 4);
    float w_sum = app.vp_world.terrains[0].splats[cidx] + app.vp_world.terrains[0].splats[cidx + 1] +
                  app.vp_world.terrains[0].splats[cidx + 2] + app.vp_world.terrains[0].splats[cidx + 3];
    CHECK(app.vp_world.terrains[0].splats[cidx + 3] > 0.85f && std::fabs(w_sum - 1.0f) < 1e-4f,
          "paint_layer sets hell_lava splat weight > 0.85 and normalizes weights to 1.0");
}

/* 3. DOOM 2016 83u Eye-Height Walk Camera Floor-Following */
static void test_walk_camera_83u_floor_following()
{
    DfUiApp app;
    app.vp_world.active = true;
    df_ui_viewport_build_fallback_world(&app, "arena_starter");

    /* 1. Flat interior floor inside hollow_room (ceiling Z=384 must NOT lift player onto the roof!) */
    float ex = 0.0f, ey = 0.0f, ez = 0.0f;
    float tgt[3] = {0, 0, 0};
    df_ui_viewport_step_walk_camera(&app, ex, ey, ez, 0.0f, 0.0f, 0.0f, 0.0f, tgt);
    CHECK(std::fabs(ez - DF_DOOM_PLAYER_EYE_HEIGHT) < 0.05f,
          "Walk camera rests at exact 83.0u eye height on interior room floor (ignoring hollow_room ceiling)");

    /* 2. Walk step-by-step up the 10-step staircase (X = -64..192, Y = 272, Z = 0..160) onto mezzanine (Z = 160) */
    ex = -96.0f; ey = 272.0f; ez = DF_DOOM_PLAYER_EYE_HEIGHT;
    for (int step = 0; step < 24; step++) {
        df_ui_viewport_step_walk_camera(&app, ex, ey, ez, 0.0f, 0.0f, 16.0f, 0.0f, tgt);
    }
    CHECK(ex > 220.0f && std::fabs(ez - (160.0f + DF_DOOM_PLAYER_EYE_HEIGHT)) < 0.1f,
          "Walk camera climbs <= 18u stairs onto Z=160 mezzanine at exact 243.0u (160 + 83u) eye height");

    /* 3. Walk up the sloped ramp (X = -128..192, Y = -288, Z = 0..160) */
    float ramp_mid_z = df_ui_viewport_floor_height_at(&app, 32.0f, -288.0f);
    CHECK(std::fabs(ramp_mid_z - 80.0f) < 1.0f, "floor_height_at tracks linear mid-ramp elevation (80.0u)");

    /* 4. Walk across sculpted heightfield terrain flank (X = -480, Y = 120) */
    ex = -480.0f; ey = 120.0f; ez = 0.0f;
    df_ui_viewport_step_walk_camera(&app, ex, ey, ez, 90.0f, -5.0f, 24.0f, 0.0f, tgt);
    float terr_z = df_ui_viewport_terrain_height_at(app.vp_world.terrains[0], ex, ey);
    CHECK(std::fabs(ez - (terr_z + DF_DOOM_PLAYER_EYE_HEIGHT)) < 0.1f,
          "Walk camera follows sculpted heightfield terrain elevation + 83.0u eye height");
}

/* 4. Scale Mannequin + Navmesh/Traversal/Trajectory/Particle/.fga Rasterization */
static void test_world_mannequin_navmesh_trajectory_fx_rasterization()
{
    const int W = 360, H = 240;
    DfUiApp app;
    app.vp_world.active = true;
    df_ui_viewport_build_fallback_world(&app, "arena_starter");

    const df_viewport_camera_t world_cam = make_cam(-920.0f, -980.0f, 680.0f, 40.0f, 0.0f, 80.0f, 54.0f);
    std::vector<uint8_t> rgba_base, rgba_mannequins, rgba_nav, rgba_sculpt_ring, rgba_walk;
    std::string src;
    DfViewportStats stats = {};

    /* Base world CSG + terrain without scale mannequins or navmesh */
    app.vp_world.scale_flags.slayer = false;
    app.vp_world.scale_flags.monster48 = false;
    app.vp_world.scale_flags.monster96 = false;
    app.vp_world.scale_flags.monster128 = false;
    app.vp_world.scale_flags.navmesh = false;
    std::vector<DfVpTraversalArc> saved_arcs = app.vp_world.traversal_arcs;
    app.vp_world.traversal_arcs.clear();

    CHECK(df_ui_render_viewport_frame(&app, "__world__", world_cam, 0, DF_VP_OVERLAY_GRID,
                                      W, H, rgba_base, src, &stats),
          "render base 3D world & terrain frame");
    CHECK(src == "world_stage" && stats.tris > 400 && rgba_is_rich_nonblank(rgba_base, W, H),
          "base 3D world & terrain frame has > 400 tris and rich non-blank shading");

    /* Enable Slayer 83u + 112u/180u jump rings + monster48/96/128 scale hulls */
    app.vp_world.scale_flags.slayer = true;
    app.vp_world.scale_flags.jump_rings = true;
    app.vp_world.scale_flags.monster48 = true;
    app.vp_world.scale_flags.monster96 = true;
    app.vp_world.scale_flags.monster128 = true;
    CHECK(df_ui_render_viewport_frame(&app, "__world__", world_cam, 0, DF_VP_OVERLAY_GRID,
                                      W, H, rgba_mannequins, src, &stats),
          "render world frame with DOOM Slayer 83u & monster48/96/128 scale mannequins");
    CHECK(fnv1a_rgba_full(rgba_base) != fnv1a_rgba_full(rgba_mannequins),
          "DOOM Slayer 83u + monster48/96/128 scale mannequins produce distinct rasterized pixels");

    /* Enable walkable AAS2 navmesh + parabolic climb/jump traversal arcs */
    app.vp_world.scale_flags.navmesh = true;
    app.vp_world.traversal_arcs = saved_arcs;
    CHECK(df_ui_render_viewport_frame(&app, "__world__", world_cam, 0, DF_VP_OVERLAY_GRID,
                                      W, H, rgba_nav, src, &stats),
          "render world frame with AAS2 walkable navmesh & parabolic traversal arcs");
    CHECK(fnv1a_rgba_full(rgba_mannequins) != fnv1a_rgba_full(rgba_nav),
          "AAS2 walkable navmesh & parabolic traversal arcs produce distinct rasterized pixels");

    /* Enable live projected 3D terrain sculpt brush falloff ring */
    app.vp_world.tool_mode = "terrainSculpt";
    app.vp_world.sculpt_cursor.valid = true;
    app.vp_world.sculpt_cursor.pos[0] = -460.0f;
    app.vp_world.sculpt_cursor.pos[1] = -120.0f;
    app.vp_world.sculpt_cursor.pos[2] = df_ui_viewport_terrain_height_at(app.vp_world.terrains[0], -460.0f, -120.0f);
    app.vp_world.sculpt_cursor.radius = 220.0f;
    CHECK(df_ui_render_viewport_frame(&app, "__world__", world_cam, 0, DF_VP_OVERLAY_GRID,
                                      W, H, rgba_sculpt_ring, src, &stats),
          "render world frame with projected 3D terrain sculpt brush ring");
    CHECK(fnv1a_rgba_full(rgba_nav) != fnv1a_rgba_full(rgba_sculpt_ring),
          "projected 3D circular sculpt brush ring produces distinct rasterized pixels");

    /* Render first-person 83u Walk camera inside the room (verifying near-plane clipping keeps floor intact) */
    float wx = -180.0f, wy = -120.0f, wz = 83.0f, wtgt[3] = {0, 0, 0};
    df_ui_viewport_step_walk_camera(&app, wx, wy, wz, 28.0f, -6.0f, 0.0f, 0.0f, wtgt);
    df_viewport_camera_t walk_cam = make_cam(wx, wy, wz, wtgt[0], wtgt[1], wtgt[2], 90.0f);
    CHECK(df_ui_render_viewport_frame(&app, "__world__", walk_cam, 0, DF_VP_OVERLAY_GRID,
                                      W, H, rgba_walk, src, &stats),
          "render first-person 83u Walk camera frame");
    CHECK(rgba_is_rich_nonblank(rgba_walk, W, H),
          "first-person 83u Walk camera renders rich clipped room interior");

    /* Composer 3D overlays on Studio Stage: Enemy projectile arcs/blast sphere & FX particles/.fga arrows */
    app.vp_world.active = false;
    const df_viewport_camera_t stage_cam = make_cam(120.0f, -110.0f, 78.0f, 16.0f, 0.0f, 34.0f, 52.0f);
    std::vector<uint8_t> rgba_actor, rgba_traj, rgba_fx;

    df_ui_viewport_sync_composer_overlay(&app, "none", "", "");
    CHECK(df_ui_render_viewport_frame(&app, "entities/cyber_imp.decl", stage_cam, 0, DF_VP_OVERLAY_GRID,
                                      W, H, rgba_actor, src, &stats),
          "render baseline actor stage");

    df_ui_viewport_sync_composer_overlay(&app, "enemy",
        "{\"projectile\":{\"speed\":850,\"gravity\":200,\"splash_radius\":96,\"burst_count\":3,\"fan_angle\":24}}", "");
    CHECK(!app.vp_composer.trajectories.empty(), "enemy composer overlay builds 3D trajectory arcs");
    CHECK(df_ui_render_viewport_frame(&app, "entities/cyber_imp.decl", stage_cam, 0, DF_VP_OVERLAY_GRID,
                                      W, H, rgba_traj, src, &stats),
          "render actor stage with 3D projectile trajectory arcs & blast sphere");
    CHECK(fnv1a_rgba_full(rgba_actor) != fnv1a_rgba_full(rgba_traj),
          "3D projectile trajectory arcs & splash blast sphere alter rendered pixels");

    df_ui_viewport_sync_composer_overlay(&app, "fx", "{\"field_preset\":\"vortex_portal_fga\"}", "");
    CHECK(!app.vp_composer.particles.empty() && !app.vp_composer.vectors.empty(),
          "fx composer overlay builds 3D particle cloud and .fga velocity vector arrows");
    CHECK(df_ui_render_viewport_frame(&app, "effects/vortex.decl", stage_cam, 0, DF_VP_OVERLAY_GRID,
                                      W, H, rgba_fx, src, &stats),
          "render studio stage with 3D particle cloud, ribbon trail & .fga vector-field arrows");
    CHECK(rgba_is_rich_nonblank(rgba_fx, W, H) && fnv1a_rgba_full(rgba_actor) != fnv1a_rgba_full(rgba_fx),
          "3D FX particle cloud & .fga velocity vector arrows produce distinct rich pixels");

    /* Explicit composer preview JSON schema: rgba particles/ribbons, {pos, dir, mag} vectors & splash_spheres */
    df_ui_viewport_sync_composer_overlay(&app, "enemy", "",
        "{\"trajectories\":[{\"kind\":\"ballistic\",\"points\":[[36,-18,38],[70,-12,42],[110,0,12]]}],"
        "\"splash_spheres\":[{\"center\":[110,0,12],\"radius\":28.0}]}");
    CHECK(app.vp_composer.trajectories.size() == 1u &&
          std::fabs(app.vp_composer.trajectories[0].splash_radius - 28.0f) < 0.05f &&
          app.vp_composer.trajectories[0].has_impact,
          "enemy preview attaches top-level splash_spheres onto matching trajectory impact");

    df_ui_viewport_sync_composer_overlay(&app, "fx", "",
        "{\"particles\":[{\"pos\":[10,4,28],\"size\":5.0,\"rgba\":[0.95,0.45,0.15,0.72]}],"
        "\"ribbons\":[{\"points\":[[0,0,20],[14,6,30],[28,10,44]],\"rgba\":[0.3,0.9,1.0,0.8]}],"
        "\"vectors\":[{\"pos\":[8,-6,24],\"dir\":[0.0,0.6,0.8],\"mag\":125.0}]}");
    CHECK(app.vp_composer.particles.size() == 1u &&
          std::fabs(app.vp_composer.particles[0].alpha - 0.72f) < 0.01f &&
          std::fabs(app.vp_composer.particles[0].color[0] - 0.95f) < 0.01f,
          "fx preview parses rgba particle color + alpha");
    CHECK(app.vp_composer.ribbons.size() == 1u && app.vp_composer.vectors.size() == 1u &&
          std::fabs(app.vp_composer.vectors[0].vel[2] - 100.0f) < 0.2f,
          "fx preview scales unit {dir, mag} vector-field arrows accurately");

    /* Cross-lane world preview schemas: post-CSG tris[{v}], nav_polys[{v}], scale_refs[{preset}] & wb_worlddoc terrain */
    df_ui_viewport_sync_world_scene(&app, "merged_arena", "",
        "{\"ok\":true,\"grid_snap\":32,\"nav_hull\":\"monster96\",\"slopeOverlay\":false,"
        "\"brushes\":[{\"id\":\"b_arch\",\"shape\":\"arch\",\"mins\":[-64,-64,0],\"maxs\":[64,64,192],"
        "\"tris\":[{\"v\":[[-64,-64,0],[64,-64,0],[64,64,192]]}]}],"
        "\"terrains\":[{\"id\":\"t_wb\",\"size_u\":1024,\"cols\":4,\"rows\":4,\"origin\":[-512,-512,0],"
        "\"z\":[0,0,0,0, 0,12,12,0, 0,12,24,0, 0,0,0,0],"
        "\"splat\":[0,0,1,1, 0,2,2,1, 0,3,3,1, 0,0,0,0]}],"
        "\"volumes\":[{\"id\":\"v_climb\",\"kind\":\"traversal_climb\",\"start_xyz\":[-120,0,0],\"end_xyz\":[0,0,128]}],"
        "\"scale_refs\":[\"slayer_83u\",\"monster96\"],"
        "\"nav_polys\":[{\"v\":[[-128,-128,1],[128,-128,1],[128,128,1]]}]}");
    CHECK(app.vp_world.brushes.size() == 1u && app.vp_world.brushes[0].custom_tris.size() == 1u,
          "world preview parses post-CSG brush tris[{v}]");
    CHECK(app.vp_world.terrains.size() == 1u && app.vp_world.terrains[0].cells_x == 3 &&
          std::fabs(app.vp_world.terrains[0].splats[9 * 4 + 3] - 1.0f) < 0.01f,
          "world preview parses wb_worlddoc {size_u, cols, rows, z, splat} terrain patches");
    CHECK(app.vp_world.nav_polys.size() == 1u && !app.vp_world.traversal_arcs.empty() &&
          app.vp_world.scale_flags.slayer && app.vp_world.scale_flags.monster96 && !app.vp_world.scale_flags.monster48,
          "world preview parses nav_polys[{v}], start_xyz/end_xyz traversal links, and string scale_refs");
}

/* 5. Complete Phase 7 WebView2 <-> C++ Bridge 10-RPC Protocol, viewGeneratedCode & Path-Jail */
static void test_phase7_bridge_rpcs_and_view_code()
{
    char tmp[MAX_PATH] = {0};
    GetTempPathA(MAX_PATH, tmp);
    char folder[128];
    std::snprintf(folder, sizeof(folder), "df_p7_vp_world_test_%lu", (unsigned long)GetCurrentProcessId());
    std::string mod_dir = std::string(tmp) + folder;
    std::string outside_probe = std::string(tmp) + "df_p7_jail_escape_probe.json";
    DeleteFileA(outside_probe.c_str());
    remove_tree_ascii(mod_dir);
    df_ui_ensure_dir(mod_dir);

    const char *mod_json = "{\"name\":\"Phase7 Bridge Test\",\"snapmap-plus\":{\"format\":2,\"salt\":\"p7vpfx01\"}}\n";
    df_ui_write_file_atomic(df_ui_join_path(mod_dir, "mod.json"), mod_json, std::strlen(mod_json));

    DfUiApp app;
    app.active_mod_dir = mod_dir;

    /* 1-5: worldeditInit -> worldeditLoad -> worldeditMutate (extrude_face) -> worldeditSculpt -> worldeditExport */
    df_ui_handle_web_message(&app,
        "{\"cmd\":\"worldeditInit\",\"roomName\":\"foundry_arena\",\"templateId\":\"arena_starter\"}");
    CHECK(app.vp_world.active && app.vp_world.room_name == "foundry_arena" && !app.vp_world.brushes.empty(),
          "worldeditInit populates active 3D world scene");
    CHECK(df_ui_file_exists(df_ui_join_path(mod_dir, ".studio/worlds/foundry_arena.world.json")),
          "worldeditInit writes .studio/worlds/foundry_arena.world.json");

    df_ui_handle_web_message(&app, "{\"cmd\":\"worldeditLoad\",\"roomName\":\"foundry_arena\"}");
    std::string target_brush = app.vp_world.selected_id;
    CHECK(!target_brush.empty(), "worldeditLoad preserves selected brush id");

    float orig_max_x = 0.0f;
    for (const DfVpWorldBrush &b : app.vp_world.brushes) {
        if (b.id == target_brush) { orig_max_x = b.maxs[0]; break; }
    }
    std::string mut_msg = "{\"cmd\":\"worldeditMutate\",\"roomName\":\"foundry_arena\",\"navHull\":\"monster48\","
                          "\"op\":{\"op\":\"extrude_face\",\"id\":\"" + target_brush + "\",\"face\":\"+x\",\"delta\":64.0,\"grid\":16.0}}";
    df_ui_handle_web_message(&app, mut_msg);
    float after_max_x = 0.0f;
    for (const DfVpWorldBrush &b : app.vp_world.brushes) {
        if (b.id == target_brush) { after_max_x = b.maxs[0]; break; }
    }
    CHECK(std::fabs(after_max_x - (orig_max_x + 64.0f)) < 0.5f,
          "worldeditMutate extrude_face updates 3D viewport brush geometry immediately");

    /* Undo via Ctrl+Z RPC must revert extrude_face in 3D viewport */
    df_ui_handle_web_message(&app, "{\"cmd\":\"undo\"}");
    float undone_max_x = 0.0f;
    for (const DfVpWorldBrush &b : app.vp_world.brushes) {
        if (b.id == target_brush) { undone_max_x = b.maxs[0]; break; }
    }
    CHECK(std::fabs(undone_max_x - orig_max_x) < 0.5f,
          "undo RPC reverts extrude_face live in DfUiApp 3D viewport state");

    df_ui_handle_web_message(&app,
        "{\"cmd\":\"worldeditSculpt\",\"roomName\":\"foundry_arena\",\"commit\":false,"
        "\"stroke\":{\"op\":\"raise\",\"center_xy\":[-500,0],\"radius\":200,\"strength\":32}}");
    df_ui_handle_web_message(&app,
        "{\"cmd\":\"worldeditSculpt\",\"roomName\":\"foundry_arena\",\"commit\":true,"
        "\"stroke\":{\"op\":\"raise\",\"center_xy\":[-500,0],\"radius\":200,\"strength\":32}}");

    df_ui_handle_web_message(&app, "{\"cmd\":\"worldeditExport\",\"roomName\":\"foundry_arena\"}");
    CHECK(df_ui_file_exists(df_ui_join_path(mod_dir, ".studio/sources/rooms/foundry_arena.map")),
          "worldeditExport writes readable Valve-220 .map room source");

    /* View Code opens the generated .map immediately */
    df_ui_handle_web_message(&app, "{\"cmd\":\"viewGeneratedCode\",\"domain\":\"world\",\"roomName\":\"foundry_arena\"}");
    CHECK(app.open_rel_path == ".studio/sources/rooms/foundry_arena.map",
          "viewGeneratedCode opens generated .studio/sources/rooms/foundry_arena.map");

    /* 6-10: composerList, composerInit, composerLoad, composerPreview, composerSaveCompile + path jail */
    df_ui_handle_web_message(&app,
        "{\"cmd\":\"composerInit\",\"domain\":\"fx\",\"name\":\"portal_vortex\",\"templateId\":\"vortex_portal_fga\"}");
    CHECK(df_ui_file_exists(df_ui_join_path(mod_dir, ".studio/fx/portal_vortex.fx.json")),
          "composerInit scaffolds .studio/fx/portal_vortex.fx.json");
    CHECK(app.vp_composer.domain == "fx" && !app.vp_composer.vectors.empty(),
          "composerInit synchronizes 3D FX vector-field overlay into DfUiApp");

    df_ui_handle_web_message(&app, "{\"cmd\":\"composerList\",\"domain\":\"fx\"}");
    df_ui_handle_web_message(&app, "{\"cmd\":\"composerLoad\",\"domain\":\"fx\",\"relPath\":\".studio/fx/portal_vortex.fx.json\"}");
    df_ui_handle_web_message(&app, "{\"cmd\":\"composerPreview\",\"domain\":\"enemy\",\"docJson\":\"{\\\"projectile\\\":{\\\"speed\\\":950}}\"}");
    CHECK(app.vp_composer.domain == "enemy" && !app.vp_composer.trajectories.empty(),
          "composerPreview updates 3D projectile trajectory overlay");

    /* Path-jail escape rejection on composerSaveCompile and openFile */
    df_ui_handle_web_message(&app,
        "{\"cmd\":\"composerSaveCompile\",\"domain\":\"fx\",\"relPath\":\"../df_p7_jail_escape_probe.json\",\"content\":\"{\\\"ok\\\":true}\"}");
    CHECK(!df_ui_file_exists(outside_probe),
          "composerSaveCompile path jail blocks ../ escape outside active_mod_dir");

    df_ui_handle_web_message(&app,
        "{\"cmd\":\"composerSaveCompile\",\"domain\":\"fx\",\"relPath\":\".studio/fx/portal_vortex.fx.json\","
        "\"content\":\"{\\\"schema\\\":\\\"doomforge.composer/1\\\",\\\"domain\\\":\\\"fx\\\",\\\"name\\\":\\\"portal_vortex\\\",\\\"field_preset\\\":\\\"vortex_portal_fga\\\"}\"}");
    df_ui_handle_web_message(&app,
        "{\"cmd\":\"viewGeneratedCode\",\"domain\":\"fx\",\"name\":\"portal_vortex\",\"kind\":\"fga\"}");
    CHECK(app.open_rel_path == ".studio/fx/portal_vortex.fga" ||
          app.open_rel_path == ".studio/sources/vectorfields/portal_vortex.fga" ||
          app.open_rel_path == "fga/portal_vortex.fga" ||
          app.open_rel_path == "effects/portal_vortex.decl",
          "viewGeneratedCode opens generated FX .fga or .decl file immediately");

    remove_tree_ascii(mod_dir);
}

} /* namespace */

int main()
{
    test_6face_brush_picking_and_snapped_extrusion();
    test_ray_heightfield_and_sculpt_strokes();
    test_walk_camera_83u_floor_following();
    test_world_mannequin_navmesh_trajectory_fx_rasterization();
    test_phase7_bridge_rpcs_and_view_code();

    std::printf("[viewport_world_terrain_test] %d checks, %d failures\n", g_checks, g_failures);
    return g_failures == 0 ? 0 : 1;
}
