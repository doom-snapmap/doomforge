/* vscript_ui_gizmo_test.cpp -- Unit tests for Phase 6 Lane 3:
 *   1. 3D camera ray unprojection and projection round-trip across camera presets.
 *   2. X/Y/Z translate triad, wound-sphere radius ring, and editorBounds corner hit-testing.
 *   3. Axis-constrained 3D drag delta accuracy (< 0.05 game-unit error) + cancel restore.
 *   4. Wound-sphere radius drag and editorBounds mins/maxs corner drag + clamping.
 *   5. Timeline frame-scrub pose articulation and rendered RGBA8 viewport frame differentiation.
 *   6. df_ui_handle_web_message JSON RPC routing, path-jail enforcement, and gizmo JSON sync.
 * Pure 7-bit ASCII.
 */
#include "ui/ui_internal.h"
#include "cook/model/df_model_ext.h"
#include "vscript/df_vscript.h"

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

static df_viewport_camera_t make_persp_cam()
{
    df_viewport_camera_t cam = {};
    cam.eye[0] = 104.0f;
    cam.eye[1] = -91.0f;
    cam.eye[2] = 86.6f;
    cam.target[0] = 0.0f;
    cam.target[1] = 0.0f;
    cam.target[2] = 36.0f;
    cam.fov_y_deg = 50.0f;
    cam.debug_mode = (df_view_debug_mode_t)0;
    cam.time_s = 0.0f;
    return cam;
}

static float point_to_ray_dist(const DfVpRay &ray, const float p[3])
{
    float wx = p[0] - ray.origin[0];
    float wy = p[1] - ray.origin[1];
    float wz = p[2] - ray.origin[2];
    float cx = wy * ray.dir[2] - wz * ray.dir[1];
    float cy = wz * ray.dir[0] - wx * ray.dir[2];
    float cz = wx * ray.dir[1] - wy * ray.dir[0];
    return std::sqrt(cx * cx + cy * cy + cz * cz);
}

static uint32_t fnv1a_rgba(const std::vector<uint8_t> &rgba)
{
    uint32_t h = 2166136261u;
    size_t step = rgba.size() > 4096 ? (rgba.size() / 2048) : 1;
    for (size_t i = 0; i < rgba.size(); i += step) {
        h ^= rgba[i];
        h *= 16777619u;
    }
    return h;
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

static void test_camera_ray_unprojection()
{
    const int W = 800, H = 500;
    const df_viewport_camera_t cam = make_persp_cam();

    /* Center ray must point straight from eye to target. */
    DfVpRay center_ray;
    CHECK(df_ui_viewport_unproject(cam, W, H, W * 0.5f, H * 0.5f, center_ray),
          "unproject center pixel succeeds");
    CHECK(point_to_ray_dist(center_ray, cam.target) < 1e-3f,
          "center ray passes through camera target within 1e-3 units");

    /* Projecting arbitrary 3D world points and unprojecting their screen coordinates
     * must yield a ray intersecting the original 3D point across camera angles. */
    const float samples[4][3] = {
        {36.0f, -18.5f, 38.0f},
        {0.5f, 0.0f, 68.5f},
        {-20.0f, 15.0f, 12.0f},
        {24.0f, 22.0f, 54.0f}
    };
    for (int i = 0; i < 4; i++) {
        float xy[2] = {0.0f, 0.0f};
        CHECK(df_ui_viewport_project(cam, W, H, samples[i], xy), "project sample point succeeds");
        DfVpRay ray;
        CHECK(df_ui_viewport_unproject(cam, W, H, xy[0], xy[1], ray), "unproject projected sample succeeds");
        float err = point_to_ray_dist(ray, samples[i]);
        CHECK(err < 0.01f, "unprojected ray passes through projected 3D sample (< 0.01 unit error)");
    }

    /* Top-down camera preset (singular Z-up fallback in look_at) must remain consistent. */
    df_viewport_camera_t top_cam = cam;
    top_cam.eye[0] = 0.0f;
    top_cam.eye[1] = -8.0f;
    top_cam.eye[2] = 496.0f;
    top_cam.fov_y_deg = 18.0f;
    float top_xy[2] = {0.0f, 0.0f};
    CHECK(df_ui_viewport_project(top_cam, W, H, samples[0], top_xy), "top camera projection succeeds");
    DfVpRay top_ray;
    CHECK(df_ui_viewport_unproject(top_cam, W, H, top_xy[0], top_xy[1], top_ray), "top camera unprojection succeeds");
    CHECK(point_to_ray_dist(top_ray, samples[0]) < 0.02f, "top camera project/unproject matches (< 0.02 unit)");
}

static void test_triad_hit_testing_and_axis_drag()
{
    const int W = 960, H = 600;
    const df_viewport_camera_t cam = make_persp_cam();

    std::vector<DfVpGizmo> gizmos;
    DfVpGizmo muz;
    muz.kind = "socket";
    muz.item_id = "muzzle";
    muz.pos[0] = 28.0f; muz.pos[1] = 4.0f; muz.pos[2] = 42.0f;
    muz.authored = true;
    gizmos.push_back(muz);
    int muzzle_idx = df_ui_viewport_find_gizmo(gizmos, "socket", "muzzle");
    CHECK(muzzle_idx >= 0, "authored weapon gizmos include muzzle socket");
    if (muzzle_idx < 0) return;

    /* With Sockets overlay disabled, triad handles must not be picked. */
    float muzzle_xy[2] = {0.0f, 0.0f};
    CHECK(df_ui_viewport_project(cam, W, H, gizmos[(size_t)muzzle_idx].pos, muzzle_xy), "project muzzle origin");
    DfVpPick hidden_pick = df_ui_viewport_pick_gizmo(gizmos, -1, DF_VP_OVERLAY_GRID, 0, cam, W, H, muzzle_xy[0], muzzle_xy[1]);
    CHECK(hidden_pick.handle == DF_VP_HANDLE_NONE, "sockets are not picked when Sockets overlay is off");

    /* Test X, Y, Z triad axis picking and axis-constrained 3D drag accuracy (< 0.05 game units). */
    const float expected_deltas[3] = {18.5f, -14.25f, 11.75f};
    for (int axis = 0; axis < 3; axis++) {
        gizmos[0].pos[0] = 28.0f; gizmos[0].pos[1] = 4.0f; gizmos[0].pos[2] = 42.0f;
        const DfVpGizmo &orig = gizmos[(size_t)muzzle_idx];
        const float start_pos[3] = {orig.pos[0], orig.pos[1], orig.pos[2]};
        const float len = df_ui_viewport_handle_len(cam, H, start_pos, true);

        float grab_world[3] = {start_pos[0], start_pos[1], start_pos[2]};
        grab_world[axis] += len * 0.72f;
        float grab_xy[2] = {0.0f, 0.0f};
        CHECK(df_ui_viewport_project(cam, W, H, grab_world, grab_xy), "project axis grab point");

        DfVpPick pick = df_ui_viewport_pick_gizmo(gizmos, muzzle_idx,
                                                  DF_VP_OVERLAY_GRID | DF_VP_OVERLAY_SOCKETS, 0,
                                                  cam, W, H, grab_xy[0], grab_xy[1]);
        CHECK(pick.gizmo == muzzle_idx, "axis pick selects muzzle gizmo");
        CHECK(pick.handle == DF_VP_HANDLE_AXIS_X + axis, "axis pick hits exact X/Y/Z triad handle");

        DfVpDrag drag;
        CHECK(df_ui_viewport_begin_drag(drag, gizmos, pick, cam, W, H, grab_xy[0], grab_xy[1]),
              "begin axis drag succeeds");

        float dest_world[3] = {grab_world[0], grab_world[1], grab_world[2]};
        dest_world[axis] += expected_deltas[axis];
        float dest_xy[2] = {0.0f, 0.0f};
        CHECK(df_ui_viewport_project(cam, W, H, dest_world, dest_xy), "project shifted axis target");
        CHECK(df_ui_viewport_drag_gizmo(drag, gizmos, cam, W, H, dest_xy[0], dest_xy[1]),
              "drag_gizmo along axis succeeds");

        const DfVpGizmo &moved = gizmos[(size_t)muzzle_idx];
        float actual_delta = moved.pos[axis] - start_pos[axis];
        float err = std::fabs(actual_delta - expected_deltas[axis]);
        CHECK(err < 0.05f, "axis-constrained drag delta error is < 0.05 game units");

        for (int other = 0; other < 3; other++) {
            if (other == axis) continue;
            CHECK(std::fabs(moved.pos[other] - start_pos[other]) < 1e-5f,
                  "non-dragged orthogonal axes have zero drift");
        }

        std::string lbl = df_ui_viewport_gizmo_label(moved, pick.handle);
        CHECK(lbl.find("Socket muzzle: (") == 0, "live footer label formats Socket muzzle coordinates");

        /* Cancel must restore exact pre-drag coordinates. */
        df_ui_viewport_cancel_drag(drag, gizmos);
        for (int k = 0; k < 3; k++) {
            CHECK(std::fabs(gizmos[(size_t)muzzle_idx].pos[k] - start_pos[k]) < 1e-6f,
                  "cancel_drag restores exact pre-drag coordinates");
        }
    }
}

static void test_sphere_radius_and_bounds_corner_drag()
{
    const int W = 960, H = 600;
    const df_viewport_camera_t cam = make_persp_cam();

    std::vector<DfVpGizmo> gizmos;
    DfVpGizmo sp;
    sp.kind = "wound_sphere";
    sp.item_id = "head_weakpoint";
    sp.pos[0] = 0.0f; sp.pos[1] = 0.0f; sp.pos[2] = 60.0f;
    sp.radius = 12.0f;
    sp.authored = true;
    gizmos.push_back(sp);
    DfVpGizmo eb;
    eb.kind = "editor_bounds";
    eb.item_id = "bounds";
    eb.pos[0] = -24.0f; eb.pos[1] = -24.0f; eb.pos[2] = 0.0f;
    eb.ext[0] = 24.0f; eb.ext[1] = 24.0f; eb.ext[2] = 72.0f;
    eb.authored = true;
    gizmos.push_back(eb);
    int sphere_idx = df_ui_viewport_find_gizmo(gizmos, "wound_sphere", "head_weakpoint");
    int bounds_idx = df_ui_viewport_find_gizmo(gizmos, "editor_bounds", "bounds");
    CHECK(sphere_idx >= 0, "authored actor gizmos include head_weakpoint wound_sphere");
    CHECK(bounds_idx >= 0, "authored actor gizmos include editor_bounds");
    if (sphere_idx < 0 || bounds_idx < 0) return;

    /* 1. Wound-sphere radius drag in Hit Zones pass (shade_mode == 9) without Sockets overlay. */
    const DfVpGizmo &sp0 = gizmos[(size_t)sphere_idx];
    const float center[3] = {sp0.pos[0], sp0.pos[1], sp0.pos[2]};
    /* Camera right vector in XY for eye=(104,-91,86.6)->target=(0,0,36) is unit((-91, -104, 0)*-1) = normalize(91, 104, 0). */
    float f[3] = {cam.target[0] - cam.eye[0], cam.target[1] - cam.eye[1], cam.target[2] - cam.eye[2]};
    float rx = f[1], ry = -f[0];
    float rlen = std::sqrt(rx * rx + ry * ry);
    rx /= rlen;
    ry /= rlen;

    float handle_pt[3] = {center[0] + rx * sp0.radius, center[1] + ry * sp0.radius, center[2]};
    float hxy[2] = {0.0f, 0.0f};
    CHECK(df_ui_viewport_project(cam, W, H, handle_pt, hxy), "project wound_sphere radius handle");

    DfVpPick rpick = df_ui_viewport_pick_gizmo(gizmos, sphere_idx, DF_VP_OVERLAY_GRID, 9, cam, W, H, hxy[0], hxy[1]);
    CHECK(rpick.gizmo == sphere_idx && rpick.handle == DF_VP_HANDLE_RADIUS,
          "wound_sphere radius handle is picked in Hit Zones pass (mode 9)");

    DfVpDrag rdrag;
    CHECK(df_ui_viewport_begin_drag(rdrag, gizmos, rpick, cam, W, H, hxy[0], hxy[1]),
          "begin wound_sphere radius drag succeeds");

    const float target_radius = 15.25f;
    float dest_pt[3] = {center[0] + rx * target_radius, center[1] + ry * target_radius, center[2]};
    float dxy[2] = {0.0f, 0.0f};
    CHECK(df_ui_viewport_project(cam, W, H, dest_pt, dxy), "project expanded radius point");
    CHECK(df_ui_viewport_drag_gizmo(rdrag, gizmos, cam, W, H, dxy[0], dxy[1]),
          "drag wound_sphere radius succeeds");
    CHECK(std::fabs(gizmos[(size_t)sphere_idx].radius - target_radius) < 0.05f,
          "wound_sphere radius drag matches target radius (< 0.05 unit error)");
    CHECK(std::fabs(gizmos[(size_t)sphere_idx].pos[0] - center[0]) < 1e-5f &&
          std::fabs(gizmos[(size_t)sphere_idx].pos[1] - center[1]) < 1e-5f &&
          std::fabs(gizmos[(size_t)sphere_idx].pos[2] - center[2]) < 1e-5f,
          "wound_sphere center stays invariant during radius drag");

    /* 2. editorBounds maxs & mins corner drag when Bounds overlay is enabled. */
    /* Use a front-facing camera where dominant forward axis is +Y (axis 1), so corner drag moves cleanly in X/Z! */
    df_viewport_camera_t front_cam = cam;
    front_cam.eye[0] = 0.0f;
    front_cam.eye[1] = -260.0f;
    front_cam.eye[2] = 36.0f;
    front_cam.fov_y_deg = 45.0f;

    const float start_max[3] = {
        gizmos[(size_t)bounds_idx].ext[0],
        gizmos[(size_t)bounds_idx].ext[1],
        gizmos[(size_t)bounds_idx].ext[2]
    };
    float max_xy[2] = {0.0f, 0.0f};
    CHECK(df_ui_viewport_project(front_cam, W, H, start_max, max_xy), "project editorBounds maxs corner");
    DfVpPick bpick = df_ui_viewport_pick_gizmo(gizmos, -1, DF_VP_OVERLAY_GRID | DF_VP_OVERLAY_BOUNDS, 0,
                                               front_cam, W, H, max_xy[0], max_xy[1]);
    CHECK(bpick.gizmo == bounds_idx && bpick.handle == DF_VP_HANDLE_BOUNDS_MAX,
          "editorBounds maxs corner handle picked when Bounds overlay is on");

    DfVpDrag bdrag;
    CHECK(df_ui_viewport_begin_drag(bdrag, gizmos, bpick, front_cam, W, H, max_xy[0], max_xy[1]),
          "begin editorBounds maxs drag succeeds");

    float goal_max[3] = {start_max[0] + 12.0f, start_max[1], start_max[2] + 9.5f};
    float goal_xy[2] = {0.0f, 0.0f};
    CHECK(df_ui_viewport_project(front_cam, W, H, goal_max, goal_xy), "project shifted maxs corner");
    CHECK(df_ui_viewport_drag_gizmo(bdrag, gizmos, front_cam, W, H, goal_xy[0], goal_xy[1]),
          "drag editorBounds maxs corner succeeds");
    CHECK(std::fabs(gizmos[(size_t)bounds_idx].ext[0] - goal_max[0]) < 0.05f &&
          std::fabs(gizmos[(size_t)bounds_idx].ext[2] - goal_max[2]) < 0.05f,
          "editorBounds maxs corner drag accuracy is < 0.05 game units");

    /* Dragging maxs past mins must clamp cleanly so mins < maxs by at least 1 game unit. */
    float invert_try[3] = {-90.0f, start_max[1], -20.0f};
    float inv_xy[2] = {0.0f, 0.0f};
    CHECK(df_ui_viewport_project(front_cam, W, H, invert_try, inv_xy), "project inverted corner attempt");
    CHECK(df_ui_viewport_drag_gizmo(bdrag, gizmos, front_cam, W, H, inv_xy[0], inv_xy[1]),
          "drag editorBounds clamping succeeds");
    CHECK(gizmos[(size_t)bounds_idx].ext[0] >= gizmos[(size_t)bounds_idx].pos[0] + 1.0f &&
          gizmos[(size_t)bounds_idx].ext[2] >= gizmos[(size_t)bounds_idx].pos[2] + 1.0f,
          "editorBounds maxs clamps >= mins + 1.0 unit");
}

static void test_timeline_pose_and_viewport_rendering()
{
    /* Verify frameless Win32 non-client hit-test token mapping */
    CHECK(df_ui_map_nc_hit("caption") == HTCAPTION, "caption maps to HTCAPTION");
    CHECK(df_ui_map_nc_hit("top") == HTTOP && df_ui_map_nc_hit("bottom") == HTBOTTOM, "top/bottom map to HTTOP/HTBOTTOM");
    CHECK(df_ui_map_nc_hit("left") == HTLEFT && df_ui_map_nc_hit("right") == HTRIGHT, "left/right map to HTLEFT/HTRIGHT");
    CHECK(df_ui_map_nc_hit("topleft") == HTTOPLEFT && df_ui_map_nc_hit("topright") == HTTOPRIGHT &&
          df_ui_map_nc_hit("bottomleft") == HTBOTTOMLEFT && df_ui_map_nc_hit("bottomright") == HTBOTTOMRIGHT,
          "4 corner hit strips map to HTTOPLEFT..HTBOTTOMRIGHT");
    CHECK(df_ui_map_nc_hit("invalid") == 0, "unknown hit token maps to 0");

    CHECK(std::fabs(df_ui_viewport_frame_phase(0, 48) - 0.0f) < 1e-6f, "phase at frame 0/48 is 0.0");
    CHECK(std::fabs(df_ui_viewport_frame_phase(12, 48) - 0.25f) < 1e-6f, "phase at frame 12/48 is 0.25");
    CHECK(std::fabs(df_ui_viewport_frame_phase(24, 48) - 0.5f) < 1e-6f, "phase at frame 24/48 is 0.5");
    CHECK(std::fabs(df_ui_viewport_frame_phase(99, 48) - 1.0f) < 1e-6f, "phase clamps > totalFrames to 1.0");

    DfVpPose actor_f0 = df_ui_viewport_pose_at(0.0f, false, true);
    DfVpPose actor_f12 = df_ui_viewport_pose_at(0.25f, false, true);
    DfVpPose actor_f24 = df_ui_viewport_pose_at(0.50f, false, true);
    CHECK(std::fabs(actor_f12.arm_swing) > 4.5f && std::fabs(actor_f0.arm_swing) < 1e-4f,
          "actor arm_swing articulates smoothly at quarter-cycle");
    CHECK(actor_f24.emissive_gain > actor_f0.emissive_gain + 0.8f,
          "emissive pulse peaks at mid-timeline phase");

    DfVpPose weap_peak = df_ui_viewport_pose_at(0.12f, true, true);
    DfVpPose weap_tail = df_ui_viewport_pose_at(0.85f, true, true);
    CHECK(weap_peak.recoil > 5.5f && weap_tail.recoil < 0.2f,
          "weapon timeline recoil kicks and decays smoothly");

    /* 1. Verify zero-robot empty stage when no mod/model is assigned */
    DfUiApp app;
    const df_viewport_camera_t cam = make_persp_cam();
    std::vector<uint8_t> rgba_empty, rgba0, rgba24, rgba_gizmos, dfvs_pkt;
    std::string src;
    DfViewportStats st = {};

    CHECK(df_ui_render_viewport_frame(&app, "", cam, 0, DF_VP_OVERLAY_GRID, 320, 200, rgba_empty, src, &st),
          "render cold-launch empty stage succeeds");
    CHECK(st.tris == 0 && src == "empty_stage", "cold-launch empty stage has 0 tris (zero fake robot geometry)");

    CHECK(df_ui_render_viewport_frame(&app, "mod.json", cam, 0, DF_VP_OVERLAY_GRID, 320, 200, rgba_empty, src, &st),
          "render non-3D mod.json stage succeeds");
    CHECK(st.tris == 0 && src == "empty_stage", "non-3D mod.json stage has 0 tris");

    CHECK(df_ui_render_viewport_frame(&app, "entities/sentinel_striker.decl", cam, 0, DF_VP_OVERLAY_GRID, 320, 200, rgba_empty, src, &st),
          "render model-less entity decl succeeds");
    CHECK(st.tris == 0 && src == "no_model", "model-less entity decl reports no_model with 0 tris");

    CHECK(df_ui_export_viewport_scene(&app, "", dfvs_pkt, src, &st) && dfvs_pkt.size() >= 16,
          "export DFVS v1 binary packet for empty stage");
    uint32_t magic = 0;
    std::memcpy(&magic, dfvs_pkt.data(), 4);
    CHECK(magic == 0x53564644u && st.tris == 0 && src == "empty_stage",
          "DFVS v1 packet carries 'DFVS' magic 0x53564644 and 0 tris on empty stage");

    /* 2. Author a real cooked .bmodel + emissive material in a temp workspace and verify real rendering + timeline scrub */
    char tmp[MAX_PATH] = {0};
    GetTempPathA(MAX_PATH, tmp);
    char folder[128];
    std::snprintf(folder, sizeof(folder), "df_p6_real_vp_%lu", (unsigned long)GetCurrentProcessId());
    std::string mod_dir = std::string(tmp) + folder;
    remove_tree_ascii(mod_dir);
    df_ui_ensure_dir(df_ui_join_path(mod_dir, "entities"));
    df_ui_ensure_dir(df_ui_join_path(mod_dir, "materials"));
    df_ui_ensure_dir(df_ui_join_path(mod_dir, "generated/model/monsters"));
    df_ui_ensure_dir(df_ui_join_path(mod_dir, ".studio/sources"));

    const char *obj_txt =
        "o sentinel_core\n"
        "usemtl materials/sentinel_glow\n"
        "v -18 -18  4\n"
        "v  18 -18  4\n"
        "v  18  18  4\n"
        "v -18  18  4\n"
        "v -14 -14 68\n"
        "v  14 -14 68\n"
        "v  14  14 68\n"
        "v -14  14 68\n"
        "vt 0 0\n"
        "vt 1 0\n"
        "vt 1 1\n"
        "vt 0 1\n"
        "f 1/1 4/4 3/3 2/2\n"
        "f 5/1 6/2 7/3 8/4\n"
        "f 1/1 2/2 6/3 5/4\n"
        "f 2/1 3/2 7/3 6/4\n"
        "f 3/1 4/2 8/3 7/4\n"
        "f 4/1 1/2 5/3 8/4\n";
    std::string obj_path = df_ui_join_path(mod_dir, ".studio/sources/sentinel_core.obj");
    std::string bm_path = df_ui_join_path(mod_dir, "generated/model/monsters/sentinel_core.bmodel");
    df_ui_write_file_atomic(obj_path, obj_txt, std::strlen(obj_txt));

    df_diag_list_t cdiags = {};
    df_diag_list_init(&cdiags);
    df_cook_model_req_t mreq = { DF_MODEL_STATIC_BMODEL, obj_path.c_str(), bm_path.c_str(), nullptr, nullptr, 1.0f, 0 };
    CHECK(df_cook_model(&mreq, &cdiags) == 1, "cooked real sentinel_core.bmodel for viewport test");
    df_diag_list_free(&cdiags);

    const char *mat_txt =
        "material {\n"
        "    program \"basicemissive\"\n"
        "    color 0.35 0.55 0.85 1.0\n"
        "    color2 0.90 0.45 0.15 1.6\n"
        "}\n";
    df_ui_write_file_atomic(df_ui_join_path(mod_dir, "materials/sentinel_glow.decl"), mat_txt, std::strlen(mat_txt));

    const char *ent_txt =
        "{\n"
        "    type enemy\n"
        "    model \"generated/model/monsters/sentinel_core.bmodel\"\n"
        "}\n";
    df_ui_write_file_atomic(df_ui_join_path(mod_dir, "entities/sentinel_striker.decl"), ent_txt, std::strlen(ent_txt));

    app.active_mod_dir = mod_dir;
    df_ui_viewport_set_frame(&app, 0, 48);
    CHECK(df_ui_render_viewport_frame(&app, "entities/sentinel_striker.decl", cam, 0,
                                      DF_VP_OVERLAY_GRID, 320, 200, rgba0, src, &st),
          "render real entity model at timeline frame 0/48 succeeds");
    CHECK(st.tris == 12 && src == "cooked_model" && rgba0.size() == 320u * 200u * 4u,
          "entity decl resolves and renders exact 12-triangle cooked .bmodel");

    CHECK(df_ui_export_viewport_scene(&app, "entities/sentinel_striker.decl", dfvs_pkt, src, &st),
          "export DFVS v1 binary scene for resolved entity .bmodel");
    uint32_t jlen = 0, boff = 0;
    std::memcpy(&jlen, dfvs_pkt.data() + 8, 4);
    std::memcpy(&boff, dfvs_pkt.data() + 12, 4);
    std::string meta_json(reinterpret_cast<const char *>(dfvs_pkt.data() + 16), jlen);
    CHECK(meta_json.find("\"tris\":12") != std::string::npos &&
          meta_json.find("\"hasSubject\":true") != std::string::npos &&
          dfvs_pkt.size() >= boff + 36u * 80u,
          "DFVS v1 packet contains 12 real triangles (36 * 80-byte GPU vertices)");

    df_ui_viewport_set_frame(&app, 24, 48);
    CHECK(df_ui_render_viewport_frame(&app, "entities/sentinel_striker.decl", cam, 0,
                                      DF_VP_OVERLAY_GRID, 320, 200, rgba24, src, &st),
          "render real entity model at timeline frame 24/48 succeeds");
    DfVpPose p0 = df_ui_viewport_pose_at(df_ui_viewport_frame_phase(0, 48), false, true);
    DfVpPose p24 = df_ui_viewport_pose_at(df_ui_viewport_frame_phase(24, 48), false, true);
    CHECK(std::fabs(p0.emissive_gain - p24.emissive_gain) > 0.1f,
          "timeline pose phase advances cleanly from frame 0 to frame 24 without faking static .bmodel bob");

    CHECK(df_ui_render_viewport_frame(&app, "entities/sentinel_striker.decl", cam, 9,
                                      DF_VP_OVERLAY_GRID | DF_VP_OVERLAY_BOUNDS | DF_VP_OVERLAY_SOCKETS,
                                      320, 200, rgba_gizmos, src, &st),
          "render viewport with Sockets + Bounds + Hit Zones gizmos succeeds");
    CHECK(fnv1a_rgba(rgba24) != fnv1a_rgba(rgba_gizmos),
          "spatial gizmos and Hit Zones alter rendered viewport output");

    remove_tree_ascii(mod_dir);
}

static void test_bridge_vscript_rpcs_and_path_jail()
{
    char tmp[MAX_PATH] = {0};
    GetTempPathA(MAX_PATH, tmp);
    char folder[128];
    std::snprintf(folder, sizeof(folder), "df_p6_gizmo_test_%lu", (unsigned long)GetCurrentProcessId());
    std::string mod_dir = std::string(tmp) + folder;
    std::string outside_file = std::string(tmp) + "df_p6_jail_escape_probe.json";
    DeleteFileA(outside_file.c_str());
    remove_tree_ascii(mod_dir);

    df_ui_ensure_dir(df_ui_join_path(mod_dir, ".studio/logic"));
    df_ui_ensure_dir(df_ui_join_path(mod_dir, ".studio/fsm"));
    df_ui_ensure_dir(df_ui_join_path(mod_dir, ".studio/timelines"));
    df_ui_ensure_dir(df_ui_join_path(mod_dir, "entities"));
    df_ui_ensure_dir(df_ui_join_path(mod_dir, "scripts"));

    const char *lua_txt = "api = 1\nlocal M = {}\nreturn M\n";
    df_ui_write_file_atomic(df_ui_join_path(mod_dir, "scripts/main.lua"), lua_txt, std::strlen(lua_txt));

    DfUiApp app;
    app.active_mod_dir = mod_dir;
    app.open_rel_path = "entities/sentinel.decl";

    /* 1. Merge authored gizmos JSON into viewport state. */
    const char *authored_json =
        "{\"ok\":true,\"gizmos\":["
        "{\"gizmo_kind\":\"socket\",\"item_id\":\"muzzle\",\"target_rel_path\":\"entities/sentinel.decl\",\"pos\":[51.5,-12.0,42.0]},"
        "{\"gizmo_kind\":\"wound_sphere\",\"item_id\":\"head_weakpoint\",\"target_rel_path\":\"entities/sentinel.decl\",\"pos\":[1.0,0.0,70.0],\"radius\":11.5},"
        "{\"gizmo_kind\":\"editor_bounds\",\"item_id\":\"bounds\",\"target_rel_path\":\"entities/sentinel.decl\",\"mins\":[-25.0,-24.0,0.0],\"maxs\":[42.0,24.0,78.0]}"
        "]}";
    int merged = df_ui_viewport_merge_gizmos_json(&app, "entities/sentinel.decl", authored_json);
    CHECK(merged == 3, "merge_gizmos_json merges 3 authored gizmos over defaults");
    int mi = df_ui_viewport_find_gizmo(app.vp_gizmos, "socket", "muzzle");
    CHECK(mi >= 0 && app.vp_gizmos[(size_t)mi].authored &&
          std::fabs(app.vp_gizmos[(size_t)mi].pos[0] - 51.5f) < 1e-4f,
          "authored muzzle socket position overrides default");

    /* 2. Path-jail enforcement on vscriptSaveCompile must reject ../ traversal. */
    df_ui_handle_web_message(&app,
        "{\"cmd\":\"vscriptSaveCompile\",\"relPath\":\"../df_p6_jail_escape_probe.json\",\"content\":\"{\\\"ok\\\":true}\"}");
    CHECK(!df_ui_file_exists(outside_file), "vscriptSaveCompile path jail blocks ../ escape outside mod_dir");

    /* 3. Valid vscriptSaveCompile atomically writes .studio/logic/combat.graph.json. */
    const char *graph_msg =
        "{\"cmd\":\"vscriptSaveCompile\",\"relPath\":\".studio/logic/combat.graph.json\","
        "\"content\":\"{\\\"schema\\\":\\\"doomforge.vscript/1\\\",\\\"kind\\\":\\\"logic\\\",\\\"name\\\":\\\"combat\\\",\\\"nodes\\\":[],\\\"wires\\\":[]}\"}";
    df_ui_handle_web_message(&app, graph_msg);
    std::string saved_graph;
    CHECK(df_ui_read_text_file(df_ui_join_path(mod_dir, ".studio/logic/combat.graph.json"), saved_graph) &&
          saved_graph.find("doomforge.vscript/1") != std::string::npos,
          "vscriptSaveCompile atomically writes valid .studio/logic/*.graph.json");

    /* 4. Exercise remaining RPC commands cleanly with null webview (no crash, clean state updates). */
    df_ui_handle_web_message(&app, "{\"cmd\":\"vscriptCatalog\",\"query\":\"spawn\",\"module\":\"\",\"realm\":\"\"}");
    df_ui_handle_web_message(&app, "{\"cmd\":\"vscriptListDocs\"}");
    df_ui_handle_web_message(&app, "{\"cmd\":\"vscriptInitDoc\",\"docKind\":\"logic\",\"name\":\"hooks\",\"templateId\":\"enemy-hooks\"}");
    df_ui_handle_web_message(&app, "{\"cmd\":\"vscriptLoadDoc\",\"relPath\":\".studio/logic/combat.graph.json\"}");
    df_ui_handle_web_message(&app, "{\"cmd\":\"vscriptInspectLua\",\"relPath\":\"scripts/main.lua\"}");
    df_ui_handle_web_message(&app, "{\"cmd\":\"gizmoList\",\"relPath\":\"entities/sentinel.decl\"}");
    df_ui_handle_web_message(&app, "{\"cmd\":\"viewportSetFrame\",\"frame\":18,\"totalFrames\":60}");
    CHECK(app.vp_frame == 18 && app.vp_total_frames == 60,
          "viewportSetFrame RPC updates DfUiApp preview frame state");

    remove_tree_ascii(mod_dir);
}

} /* namespace */

int main()
{
    test_camera_ray_unprojection();
    test_triad_hit_testing_and_axis_drag();
    test_sphere_radius_and_bounds_corner_drag();
    test_timeline_pose_and_viewport_rendering();
    test_bridge_vscript_rpcs_and_path_jail();

    std::printf("[vscript_ui_gizmo_test] %d checks, %d failures\n", g_checks, g_failures);
    return g_failures == 0 ? 0 : 1;
}
