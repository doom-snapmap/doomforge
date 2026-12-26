/* render_sheet.cpp -- 15-80 ms Swapchainless D3D11/WARP multi-viewport
 * render-sheet PNG/JSON Visual & Geometric Oracle across all 5 presets
 * (enemy-sheet, weapon-sheet, module-sheet, prop-sheet, hud-sheet).
 */
#define _CRT_SECURE_NO_WARNINGS
#include "render_internal.h"

#include <algorithm>
#include <cmath>
#include <cstdio>
#include <cstring>

namespace df_render {

namespace {

double qpc_now_ms() {
    static LARGE_INTEGER s_freq{};
    if (s_freq.QuadPart == 0) QueryPerformanceFrequency(&s_freq);
    LARGE_INTEGER now{};
    QueryPerformanceCounter(&now);
    return static_cast<double>(now.QuadPart) * 1000.0 / static_cast<double>(s_freq.QuadPart);
}

void put_px_clipped(uint8_t *atlas, int aw, int ah,
                    int tx, int ty, int tw, int th,
                    int x, int y, uint8_t r, uint8_t g, uint8_t b, uint8_t a = 255u)
{
    if (x < tx || x >= tx + tw || y < ty || y >= ty + th) return;
    if (x < 0 || x >= aw || y < 0 || y >= ah) return;
    uint8_t *dst = atlas + (static_cast<size_t>(y) * aw + x) * 4u;
    if (a == 255u) {
        dst[0] = r; dst[1] = g; dst[2] = b; dst[3] = 255u;
    } else {
        uint32_t ia = 255u - a;
        dst[0] = static_cast<uint8_t>((dst[0] * ia + r * a) / 255u);
        dst[1] = static_cast<uint8_t>((dst[1] * ia + g * a) / 255u);
        dst[2] = static_cast<uint8_t>((dst[2] * ia + b * a) / 255u);
        dst[3] = 255u;
    }
}

void draw_line_2d(uint8_t *atlas, int aw, int ah,
                  int tx, int ty, int tw, int th,
                  float x0, float y0, float x1, float y1,
                  uint8_t r, uint8_t g, uint8_t b, int thickness = 1)
{
    float dx = x1 - x0, dy = y1 - y0;
    float steps_f = std::max(std::fabs(dx), std::fabs(dy));
    if (steps_f < 0.5f) return;
    int steps = std::min(4096, static_cast<int>(std::ceil(steps_f)));
    float sx = dx / static_cast<float>(steps);
    float sy = dy / static_cast<float>(steps);
    float cx = x0, cy = y0;
    for (int i = 0; i <= steps; ++i) {
        int ix = tx + static_cast<int>(std::floor(cx + 0.5f));
        int iy = ty + static_cast<int>(std::floor(cy + 0.5f));
        put_px_clipped(atlas, aw, ah, tx, ty, tw, th, ix, iy, r, g, b, 255u);
        if (thickness >= 2) {
            put_px_clipped(atlas, aw, ah, tx, ty, tw, th, ix + 1, iy, r, g, b, 220u);
            put_px_clipped(atlas, aw, ah, tx, ty, tw, th, ix, iy + 1, r, g, b, 220u);
        }
        cx += sx;
        cy += sy;
    }
}

void draw_line_3d(uint8_t *atlas, int aw, int ah, const ViewportPassDesc &vp,
                  Vec3 p0, Vec3 p1, uint8_t r, uint8_t g, uint8_t b, int thickness = 1)
{
    float vpm[16];
    mat4_mul(vp.proj_mat, vp.view_mat, vpm);
    float x0 = 0, y0 = 0, x1 = 0, y1 = 0;
    if (project_world_to_tile_px(vpm, p0, vp.vp_w, vp.vp_h, x0, y0) &&
        project_world_to_tile_px(vpm, p1, vp.vp_w, vp.vp_h, x1, y1)) {
        draw_line_2d(atlas, aw, ah, vp.vp_x, vp.vp_y, vp.vp_w, vp.vp_h, x0, y0, x1, y1, r, g, b, thickness);
    }
}

void draw_aabb_3d(uint8_t *atlas, int aw, int ah, const ViewportPassDesc &vp,
                  const Aabb3 &box, uint8_t r, uint8_t g, uint8_t b, int thickness = 2)
{
    if (!box.valid()) return;
    Vec3 c[8];
    for (int i = 0; i < 8; ++i) {
        c[i] = Vec3{
            (i & 1) ? box.bmax[0] : box.bmin[0],
            (i & 2) ? box.bmax[1] : box.bmin[1],
            (i & 4) ? box.bmax[2] : box.bmin[2]
        };
    }
    static const int kEdges[12][2] = {
        {0,1},{1,3},{3,2},{2,0},
        {4,5},{5,7},{7,6},{6,4},
        {0,4},{1,5},{2,6},{3,7}
    };
    for (const auto &e : kEdges) {
        draw_line_3d(atlas, aw, ah, vp, c[e[0]], c[e[1]], r, g, b, thickness);
    }
}

void draw_sphere_gizmo_3d(uint8_t *atlas, int aw, int ah, const ViewportPassDesc &vp,
                          Vec3 cen, float rad, uint8_t r, uint8_t g, uint8_t b)
{
    if (rad <= 0.05f) return;
    const int segs = 16;
    for (int s = 0; s < segs; ++s) {
        float a0 = (static_cast<float>(s) / segs) * 2.0f * kPi;
        float a1 = (static_cast<float>(s + 1) / segs) * 2.0f * kPi;
        draw_line_3d(atlas, aw, ah, vp,
                     Vec3{cen.x + std::cos(a0)*rad, cen.y + std::sin(a0)*rad, cen.z},
                     Vec3{cen.x + std::cos(a1)*rad, cen.y + std::sin(a1)*rad, cen.z}, r, g, b, 1);
        draw_line_3d(atlas, aw, ah, vp,
                     Vec3{cen.x, cen.y + std::cos(a0)*rad, cen.z + std::sin(a0)*rad},
                     Vec3{cen.x, cen.y + std::cos(a1)*rad, cen.z + std::sin(a1)*rad}, r, g, b, 1);
    }
}

void draw_crosshair_3d(uint8_t *atlas, int aw, int ah, const ViewportPassDesc &vp,
                       Vec3 pt, float arm, uint8_t r, uint8_t g, uint8_t b)
{
    draw_line_3d(atlas, aw, ah, vp, Vec3{pt.x - arm, pt.y, pt.z}, Vec3{pt.x + arm, pt.y, pt.z}, r, g, b, 2);
    draw_line_3d(atlas, aw, ah, vp, Vec3{pt.x, pt.y - arm, pt.z}, Vec3{pt.x, pt.y + arm, pt.z}, r, g, b, 2);
    draw_line_3d(atlas, aw, ah, vp, Vec3{pt.x, pt.y, pt.z - arm}, Vec3{pt.x, pt.y, pt.z + arm}, r, g, b, 2);
}

void setup_orbit_camera(ViewportPassDesc &vp, const Aabb3 &bounds,
                        float yaw_deg, float pitch_deg, float fov_y_deg, float dist_scale = 1.0f)
{
    Vec3 center = bounds.valid() ? bounds.center() : Vec3{0.0f, 0.0f, 32.0f};
    Vec3 sz = bounds.valid() ? bounds.size() : Vec3{48.0f, 48.0f, 64.0f};
    float aspect = (vp.vp_h > 0) ? (static_cast<float>(vp.vp_w) / static_cast<float>(vp.vp_h)) : 1.3333f;
    float half_v = 0.5f * fov_y_deg * (kPi / 180.0f);
    float tan_v = std::max(0.15f, std::tan(half_v));
    float tan_h = tan_v * aspect;

    float rad = std::max(8.0f, 0.5f * v3_len(sz));
    float fit_v = (0.5f * sz.z) / tan_v + 0.5f * std::max(sz.x, sz.y);
    float fit_h = (0.5f * std::max(sz.x, sz.y)) / tan_h + 0.5f * std::max(sz.x, sz.y);
    float dist = std::max({ rad * 1.65f, fit_v * 1.28f, fit_h * 1.28f }) * dist_scale;

    float yr = yaw_deg * (kPi / 180.0f);
    float pr = pitch_deg * (kPi / 180.0f);
    Vec3 offset{
        std::cos(pr) * std::cos(yr) * dist,
        std::cos(pr) * std::sin(yr) * dist,
        std::sin(pr) * dist
    };
    vp.eye = v3_add(center, offset);
    float zn = std::max(0.25f, std::min(2.0f, dist * 0.01f));
    float zf = std::max(4000.0f, dist + rad * 10.0f);
    mat4_look_at_zup(vp.eye, center, vp.view_mat);
    mat4_perspective_d3d(fov_y_deg, aspect, zn, zf, vp.proj_mat);
}

const char *preset_name_str(df_sheet_preset_t p) {
    switch (p) {
    case DF_SHEET_ENEMY:  return "enemy-sheet";
    case DF_SHEET_WEAPON: return "weapon-sheet";
    case DF_SHEET_MODULE: return "module-sheet";
    case DF_SHEET_PROP:   return "prop-sheet";
    case DF_SHEET_HUD:    return "hud-sheet";
    default:              return "auto";
    }
}

void json_escape_append(std::string &out, const char *s) {
    out.push_back('"');
    if (s) {
        for (const unsigned char *p = reinterpret_cast<const unsigned char *>(s); *p; ++p) {
            if (*p == '"') out += "\\\"";
            else if (*p == '\\') out += "\\\\";
            else if (*p == '\n') out += "\\n";
            else if (*p == '\r') out += "\\r";
            else if (*p == '\t') out += "\\t";
            else if (*p >= 32 && *p <= 126) out.push_back(static_cast<char>(*p));
        }
    }
    out.push_back('"');
}

bool write_sidecar_json(const char *json_path,
                        df_sheet_preset_t preset,
                        const df_render_ctx_t *rctx,
                        const df_render_sheet_report_t &rep,
                        const std::vector<TileMetrics> &tiles,
                        int visible_tiles,
                        const df_diag_list_t *diags)
{
    if (!json_path || !json_path[0]) return true;

    char tmp[1200];
    size_t n = std::strlen(json_path);
    if (n < sizeof(tmp)) {
        std::memcpy(tmp, json_path, n + 1);
        for (size_t i = 0; i < n; ++i) if (tmp[i] == '/') tmp[i] = '\\';
        for (size_t i = 1; i < n; ++i) {
            if (tmp[i] == '\\') {
                if (i == 2 && tmp[1] == ':') continue;
                tmp[i] = '\0';
                CreateDirectoryA(tmp, nullptr);
                tmp[i] = '\\';
            }
        }
    }

    std::string j;
    j.reserve(4096);
    char num[1024];

    j += "{\n  \"passed\": ";
    j += rep.passed ? "true" : "false";
    j += ",\n  \"preset\": ";
    json_escape_append(j, preset_name_str(preset));
    j += ",\n  \"using_warp\": ";
    j += rep.using_warp ? "true" : "false";
    j += ",\n  \"adapter_name\": ";
    json_escape_append(j, rctx ? rctx->adapter_name : "");

    std::snprintf(num, sizeof(num),
                  ",\n  \"tile_count\": %d,\n  \"atlas_width\": %d,\n  \"atlas_height\": %d,"
                  "\n  \"assertions_checked\": %d,\n  \"anomaly_count\": %d,\n  \"elapsed_ms\": %.3f,"
                  "\n  \"telemetry\": {\n"
                  "    \"non_bg_coverage_pct\": %.3f,\n"
                  "    \"black_alpha_card_border_pct\": %.3f,\n"
                  "    \"max_emissive_luminance\": %.5f,\n"
                  "    \"first_fire_muzzle_pitch_deg\": %.3f,\n"
                  "    \"editor_aabb_fill_ratio\": %.4f,\n"
                  "    \"fx_at_feet_detected\": %s,\n"
                  "    \"solid_grate_ballistic_blocked\": %s\n  },\n  \"tiles\": [\n",
                  rep.tile_count, rep.atlas_width, rep.atlas_height,
                  rep.assertions_checked, rep.anomaly_count, rep.elapsed_ms,
                  rep.non_bg_coverage_pct, rep.black_alpha_card_border_pct,
                  rep.max_emissive_luminance, rep.first_fire_muzzle_pitch_deg,
                  rep.editor_aabb_fill_ratio,
                  rep.fx_at_feet_detected ? "true" : "false",
                  rep.solid_grate_ballistic_blocked ? "true" : "false");
    j += num;

    int tlim = std::min<int>(visible_tiles, static_cast<int>(tiles.size()));
    for (int i = 0; i < tlim; ++i) {
        if (i > 0) j += ",\n";
        const TileMetrics &t = tiles[i];
        j += "    {\"index\": ";
        std::snprintf(num, sizeof(num), "%d, \"label\": ", i);
        j += num;
        json_escape_append(j, t.label.c_str());
        std::snprintf(num, sizeof(num),
                      ", \"debug_mode\": %d, \"x\": %d, \"y\": %d, \"w\": %d, \"h\": %d,"
                      " \"non_bg_coverage_pct\": %.3f, \"hazard_magenta_pct\": %.3f,"
                      " \"max_luminance\": %.5f}",
                      static_cast<int>(t.debug_mode), t.x, t.y, t.w, t.h,
                      t.non_bg_coverage_pct, t.hazard_magenta_pct, t.max_luminance);
        j += num;
    }
    j += "\n  ],\n  \"diagnostics\": [";
    if (diags) {
        for (size_t i = 0; i < diags->count; ++i) {
            if (i > 0) j += ",";
            const df_diag_t &d = diags->items[i];
            j += "\n    {\"layer\": ";
            std::snprintf(num, sizeof(num), "%d, \"severity\": ", d.layer);
            j += num;
            json_escape_append(j, d.severity == DF_SEV_ERROR ? "error" : (d.severity == DF_SEV_WARNING ? "warning" : "info"));
            j += ", \"code\": ";
            json_escape_append(j, d.code);
            j += ", \"file\": ";
            json_escape_append(j, d.file);
            j += ", \"message\": ";
            json_escape_append(j, d.message);
            j += "}";
        }
    }
    j += "\n  ]\n}\n";

    FILE *fp = std::fopen(json_path, "wb");
    if (!fp) return false;
    size_t put = std::fwrite(j.data(), 1, j.size(), fp);
    std::fclose(fp);
    return put == j.size();
}

} /* namespace */

} /* namespace df_render */

extern "C" int df_render_sheet(df_core_ctx_t *core, const df_render_sheet_req_t *req,
                               df_render_sheet_report_t *out_report, df_diag_list_t *diags)
{
    double t0 = df_render::qpc_now_ms();
    df_render_sheet_report_t local_rep{};
    df_render_sheet_report_t &rep = out_report ? *out_report : local_rep;
    std::memset(&rep, 0, sizeof(rep));

    if (!req || !req->mod_dir || !req->mod_dir[0]) {
        df_diag_add(diags, 7, DF_SEV_ERROR, "DF_RENDER_SHEET_INVALID_REQ", "", 0,
                    "df_render_sheet requires a non-empty req->mod_dir.");
        return 0;
    }

    df_render_ctx_t *rctx = df_render::acquire_warm_render_ctx(req->prefer_warp, diags);
    if (!rctx) return 0;
    rep.using_warp = rctx->using_warp;

    const df_render::ScenePackage *scene_ptr =
        df_render::get_or_load_cached_scene(rctx, core, req->mod_dir, req->target_name ? req->target_name : "", diags);
    if (!scene_ptr) return 0;
    const df_render::ScenePackage &scene = *scene_ptr;

    df_sheet_preset_t preset = (req->preset == DF_SHEET_AUTO) ? scene.detected_preset : req->preset;
    int tw = (req->tile_width > 16) ? req->tile_width : 320;
    int th = (req->tile_height > 16) ? req->tile_height : 240;

    int cols = 3, rows = 2;
    if (preset == DF_SHEET_PROP) { cols = 2; rows = 2; }
    else if (preset == DF_SHEET_HUD) { cols = 2; rows = 1; }

    int visible_tiles = cols * rows;
    int atlas_w = cols * tw;
    int atlas_h = rows * th;
    rep.tile_count = visible_tiles;
    rep.atlas_width = atlas_w;
    rep.atlas_height = atlas_h;

    std::string out_png = (req->out_png_path && req->out_png_path[0])
        ? std::string(req->out_png_path)
        : (std::string(req->mod_dir) + "\\.studio\\local\\render-sheet.png");
    std::snprintf(rep.out_png_path, sizeof(rep.out_png_path), "%s", out_png.c_str());

    df_render::Aabb3 focus_bounds = scene.visual_bounds;
    if (!focus_bounds.valid() && !scene.bcm_meshes.empty()) {
        for (const auto &bm : scene.bcm_meshes) focus_bounds.expand_aabb(bm.local_bounds);
    }
    if (scene.has_explicit_editor_aabb && scene.editor_aabb.valid()) {
        /* Ensure camera frames BOTH visual mesh and editor AABB on gizmo tile */
    }

    std::vector<df_render::ViewportPassDesc> passes;
    std::vector<std::string> labels;
    int front_lit_tile = 0;
    int hazard_tile = -1;
    int emissive_tile = -1;
    int gizmo_aabb_tile = -1;
    int bcm_probe_tile = -1;
    int aas_nav_tile = -1;

    df_view_debug_mode_t lit_mode = (req->debug_mode != DF_VIEW_LIT_PBR) ? req->debug_mode : DF_VIEW_LIT_PBR;

    auto add_tile = [&](int col, int row, const char *lbl, df_view_debug_mode_t dbg) -> df_render::ViewportPassDesc & {
        df_render::ViewportPassDesc vp{};
        vp.vp_x = col * tw;
        vp.vp_y = row * th;
        vp.vp_w = tw;
        vp.vp_h = th;
        vp.debug_mode = dbg;
        vp.anim_clip_idx = scene.idle_clip_idx;
        vp.anim_frame = 0;
        passes.push_back(vp);
        labels.emplace_back(lbl);
        return passes.back();
    };

    if (preset == DF_SHEET_ENEMY) {
        {
            auto &vp = add_tile(0, 0, "front_lit", lit_mode);
            df_render::setup_orbit_camera(vp, focus_bounds, 0.0f, 8.0f, 40.0f);
            front_lit_tile = 0;
        }
        {
            auto &vp = add_tile(1, 0, "back_3q_lit", lit_mode);
            df_render::setup_orbit_camera(vp, focus_bounds, 142.0f, 18.0f, 40.0f);
        }
        {
            auto &vp = add_tile(2, 0, "alpha_backface_hazard", DF_VIEW_ALPHA_BACKFACE_HAZARD);
            df_render::setup_orbit_camera(vp, focus_bounds, 15.0f, 10.0f, 40.0f);
            hazard_tile = 2;
        }
        {
            auto &vp = add_tile(0, 1, "emissive_hdr", DF_VIEW_EMISSIVE_HDR);
            df_render::setup_orbit_camera(vp, focus_bounds, 15.0f, 10.0f, 40.0f);
            emissive_tile = 3;
        }
        {
            df_render::Aabb3 union_b = focus_bounds;
            if (scene.editor_aabb.valid()) union_b.expand_aabb(scene.editor_aabb);
            auto &vp = add_tile(1, 1, "sockets_wounds_editor_aabb", lit_mode);
            vp.show_wounds = true;
            df_render::setup_orbit_camera(vp, union_b, -22.0f, 12.0f, 42.0f, 1.08f);
            gizmo_aabb_tile = 4;
        }
        {
            auto &vp = add_tile(2, 1, "ragdoll_idle_pose", lit_mode);
            if (scene.idle_clip_idx >= 0 && scene.primary_rig_idx >= 0) {
                const auto &cl = scene.rigs[scene.primary_rig_idx].clips[scene.idle_clip_idx];
                vp.anim_clip_idx = scene.idle_clip_idx;
                vp.anim_frame = cl.num_frames / 2u;
            }
            df_render::setup_orbit_camera(vp, focus_bounds, -45.0f, 16.0f, 40.0f);
        }
    } else if (preset == DF_SHEET_WEAPON) {
        {
            auto &vp = add_tile(0, 0, "1p_hip_fire", lit_mode);
            vp.anim_clip_idx = scene.fire_clip_idx >= 0 ? scene.fire_clip_idx : scene.idle_clip_idx;
            vp.anim_frame = scene.first_fire_frame;
            df_render::setup_orbit_camera(vp, focus_bounds, -155.0f, 12.0f, 52.0f, 0.92f);
            front_lit_tile = 0;
        }
        {
            auto &vp = add_tile(1, 0, "1p_ads_sight_align", lit_mode);
            vp.anim_clip_idx = scene.fire_clip_idx >= 0 ? scene.fire_clip_idx : scene.idle_clip_idx;
            vp.anim_frame = scene.ready_frame;
            df_render::setup_orbit_camera(vp, focus_bounds, 180.0f, 4.0f, 36.0f, 0.88f);
        }
        {
            auto &vp = add_tile(2, 0, "3p_world_hold", lit_mode);
            df_render::setup_orbit_camera(vp, focus_bounds, -38.0f, 16.0f, 40.0f);
        }
        {
            auto &vp = add_tile(0, 1, "strip_1_equip", lit_mode);
            vp.anim_clip_idx = scene.equip_clip_idx;
            vp.anim_frame = scene.equip_frame;
            df_render::setup_orbit_camera(vp, focus_bounds, -90.0f, 8.0f, 42.0f, 1.15f);
        }
        {
            auto &vp = add_tile(1, 1, "strip_2_ready", lit_mode);
            vp.anim_clip_idx = scene.equip_clip_idx;
            vp.anim_frame = scene.ready_frame;
            df_render::setup_orbit_camera(vp, focus_bounds, -90.0f, 8.0f, 42.0f, 1.15f);
        }
        {
            auto &vp = add_tile(2, 1, "strip_3_first_fire_pitch", lit_mode);
            vp.anim_clip_idx = scene.fire_clip_idx >= 0 ? scene.fire_clip_idx : scene.equip_clip_idx;
            vp.anim_frame = scene.first_fire_frame;
            df_render::setup_orbit_camera(vp, focus_bounds, -90.0f, 8.0f, 42.0f, 1.15f);
        }
    } else if (preset == DF_SHEET_MODULE) {
        {
            auto &vp = add_tile(0, 0, "top_down_blueprint_portals", lit_mode);
            df_render::setup_orbit_camera(vp, focus_bounds, 0.0f, 89.0f, 42.0f, 1.05f);
            front_lit_tile = 0;
        }
        {
            auto &vp = add_tile(1, 0, "interior_lit_skybox", lit_mode);
            vp.draw_skybox = true;
            df_render::Vec3 c = focus_bounds.center();
            df_render::Vec3 sz = focus_bounds.size();
            vp.eye = df_render::Vec3{ c.x - sz.x * 0.30f, c.y - sz.y * 0.25f, focus_bounds.bmin[2] + std::min(68.0f, sz.z * 0.45f + 16.0f) };
            df_render::Vec3 targ{ c.x + sz.x * 0.35f, c.y + sz.y * 0.20f, vp.eye.z + 6.0f };
            df_render::mat4_look_at_zup(vp.eye, targ, vp.view_mat);
            df_render::mat4_perspective_d3d(68.0f, static_cast<float>(tw) / static_cast<float>(th), 1.0f, 16000.0f, vp.proj_mat);
        }
        {
            auto &vp = add_tile(2, 0, "bcm8_collision_ballistic_probe", DF_VIEW_COLLISION_BCM8);
            vp.content = !scene.bcm_meshes.empty() ? df_render::PassContentKind::CollisionBcm8 : df_render::PassContentKind::WorldMeshes;
            df_render::setup_orbit_camera(vp, focus_bounds, -38.0f, 34.0f, 44.0f, 1.05f);
            bcm_probe_tile = 2;
        }
        {
            auto &vp = add_tile(0, 1, "aas2_navmesh", DF_VIEW_NAV_AAS2);
            vp.content = !scene.aas_meshes.empty() ? df_render::PassContentKind::NavAas2 : df_render::PassContentKind::WorldMeshes;
            df_render::setup_orbit_camera(vp, focus_bounds, -35.0f, 52.0f, 44.0f, 1.05f);
            aas_nav_tile = 3;
        }
        {
            auto &vp = add_tile(1, 1, "alpha_backface_hazard", DF_VIEW_ALPHA_BACKFACE_HAZARD);
            df_render::setup_orbit_camera(vp, focus_bounds, -35.0f, 30.0f, 44.0f);
            hazard_tile = 4;
        }
        {
            auto &vp = add_tile(2, 1, "emissive_hdr", DF_VIEW_EMISSIVE_HDR);
            df_render::setup_orbit_camera(vp, focus_bounds, -35.0f, 30.0f, 44.0f);
            emissive_tile = 5;
        }
    } else if (preset == DF_SHEET_PROP) {
        {
            df_render::Aabb3 union_b = focus_bounds;
            if (scene.has_explicit_editor_aabb && scene.editor_aabb.valid()) union_b.expand_aabb(scene.editor_aabb);
            auto &vp = add_tile(0, 0, "front_3q_lit", lit_mode);
            df_render::setup_orbit_camera(vp, union_b, -32.0f, 20.0f, 40.0f, 1.05f);
            front_lit_tile = 0;
            gizmo_aabb_tile = 0;
        }
        {
            auto &vp = add_tile(1, 0, "rear_3q_lit", lit_mode);
            df_render::setup_orbit_camera(vp, focus_bounds, 148.0f, 22.0f, 40.0f);
        }
        {
            auto &vp = add_tile(0, 1, "alpha_backface_hazard", DF_VIEW_ALPHA_BACKFACE_HAZARD);
            df_render::setup_orbit_camera(vp, focus_bounds, -32.0f, 20.0f, 40.0f);
            hazard_tile = 2;
        }
        {
            auto &vp = add_tile(1, 1, "emissive_hdr", DF_VIEW_EMISSIVE_HDR);
            df_render::setup_orbit_camera(vp, focus_bounds, -32.0f, 20.0f, 40.0f);
            emissive_tile = 3;
        }
    } else {
        /* DF_SHEET_HUD: 2x1 (16:9 standard visor + 21:9 ultrawide visor) */
        float fw = scene.hud_frame_w > 16.0f ? scene.hud_frame_w : 1280.0f;
        float fh = scene.hud_frame_h > 16.0f ? scene.hud_frame_h : 720.0f;
        {
            auto &vp = add_tile(0, 0, "visor_16_9", lit_mode);
            vp.content = !scene.hud_meshes.empty() ? df_render::PassContentKind::Hud2D : df_render::PassContentKind::WorldMeshes;
            df_render::mat4_identity(vp.view_mat);
            df_render::mat4_ortho_off_center_d3d(0.0f, fw, fh, 0.0f, -100.0f, 100.0f, vp.proj_mat);
            front_lit_tile = 0;
        }
        {
            auto &vp = add_tile(1, 0, "visor_21_9_ultrawide", lit_mode);
            vp.content = !scene.hud_meshes.empty() ? df_render::PassContentKind::Hud2D : df_render::PassContentKind::WorldMeshes;
            df_render::mat4_identity(vp.view_mat);
            float uw_w = fh * (21.0f / 9.0f);
            float pad_x = 0.5f * (uw_w - fw);
            df_render::mat4_ortho_off_center_d3d(-pad_x, fw + pad_x, fh, 0.0f, -100.0f, 100.0f, vp.proj_mat);
        }
    }

    /* Append hidden auxiliary diagnostic viewports in extra RT row when preset omits hazard/emissive tiles */
    int rt_h = atlas_h;
    if (!scene.world_meshes.empty() && (hazard_tile < 0 || emissive_tile < 0)) {
        rt_h = atlas_h + th;
        if (hazard_tile < 0) {
            auto &vp = add_tile(0, rows, "__aux_hazard", DF_VIEW_ALPHA_BACKFACE_HAZARD);
            df_render::setup_orbit_camera(vp, focus_bounds, -30.0f, 15.0f, 40.0f);
            hazard_tile = static_cast<int>(passes.size() - 1);
        }
        if (emissive_tile < 0 && cols >= 2) {
            auto &vp = add_tile(1, rows, "__aux_emissive", DF_VIEW_EMISSIVE_HDR);
            df_render::setup_orbit_camera(vp, focus_bounds, -30.0f, 15.0f, 40.0f);
            emissive_tile = static_cast<int>(passes.size() - 1);
        }
    }

    const float clear_f[4] = { 0.075f, 0.082f, 0.098f, 1.0f };
    const uint8_t clear_u8[4] = { 19u, 21u, 25u, 255u };

    std::vector<uint8_t> rt_rgba(static_cast<size_t>(atlas_w) * rt_h * 4u, 0u);
    if (!df_render::execute_d3d11_passes(rctx, scene, atlas_w, rt_h, clear_f,
                                         passes.data(), passes.size(), rt_rgba.data(), diags)) {
        rep.elapsed_ms = df_render::qpc_now_ms() - t0;
        return 0;
    }

    /* Black out pure-emissive tile background before telemetry if clear_f had dark slate */
    /* Wait: PSMain only writes where geometry covers; non-geometry stays clear_u8. Let's measure against clear_u8! */
    std::vector<df_render::TileMetrics> tile_metrics;
    df_render::AssertionInputs ain{};
    ain.preset = preset;
    ain.atlas_rgba = rt_rgba.data();
    ain.atlas_w = atlas_w;
    ain.atlas_h = rt_h;
    ain.bg_rgba_u8 = clear_u8;
    ain.passes = passes.data();
    ain.pass_count = passes.size();
    ain.front_lit_tile = front_lit_tile;
    ain.hazard_tile = hazard_tile;
    ain.emissive_tile = emissive_tile;
    ain.gizmo_aabb_tile = gizmo_aabb_tile;

    df_render::measure_and_assert_sheet(scene, ain, req->run_assertions != 0, tile_metrics, rep, diags);
    for (size_t i = 0; i < tile_metrics.size() && i < labels.size(); ++i) {
        tile_metrics[i].label = labels[i];
    }

    /* Draw crisp 3D gizmo overlays onto visible tiles AFTER raw pixel telemetry has been measured! */
    if (gizmo_aabb_tile >= 0 && gizmo_aabb_tile < visible_tiles) {
        const auto &vp = passes[gizmo_aabb_tile];
        /* Yellow SnapMap Editor Selection AABB */
        if (scene.editor_aabb.valid() && (preset == DF_SHEET_ENEMY || scene.has_explicit_editor_aabb)) {
            df_render::draw_aabb_3d(rt_rgba.data(), atlas_w, atlas_h, vp, scene.editor_aabb, 255, 220, 32, 2);
        }
        /* Bone Sockets (cyan = valid, bright red = dropped to (0,0,0) between feet!) */
        float arm = std::max(2.5f, focus_bounds.radius() * 0.06f);
        for (const auto &rs : scene.resolved_sockets) {
            if (rs.dropped_to_origin_feet) {
                df_render::draw_crosshair_3d(rt_rgba.data(), atlas_w, atlas_h, vp, rs.world_pos, arm * 1.6f, 255, 40, 40);
            } else {
                df_render::draw_crosshair_3d(rt_rgba.data(), atlas_w, atlas_h, vp, rs.world_pos, arm, 40, 235, 255);
            }
        }
        /* 20-Sphere Living Wound Gizmos */
        if (preset == DF_SHEET_ENEMY) {
            for (int wi = 0; wi < 20; ++wi) {
                if (scene.wound_spheres[wi][3] > 0.05f) {
                    df_render::Vec3 wc{ scene.wound_spheres[wi][0], scene.wound_spheres[wi][1], scene.wound_spheres[wi][2] };
                    df_render::draw_sphere_gizmo_3d(rt_rgba.data(), atlas_w, atlas_h, vp, wc, scene.wound_spheres[wi][3], 245, 70, 85);
                }
            }
        }
    }

    if (preset == DF_SHEET_ENEMY && visible_tiles >= 6) {
        for (const auto &rb : scene.ragdoll_bodies) {
            df_render::draw_aabb_3d(rt_rgba.data(), atlas_w, atlas_h, passes[5], rb, 100, 220, 255, 1);
        }
    }

    if (preset == DF_SHEET_WEAPON && visible_tiles >= 6) {
        /* ADS Sight Crosshair on Tile 1 */
        const auto &ads_vp = passes[1];
        float cx = ads_vp.vp_w * 0.5f, cy = ads_vp.vp_h * 0.5f;
        df_render::draw_line_2d(rt_rgba.data(), atlas_w, atlas_h, ads_vp.vp_x, ads_vp.vp_y, ads_vp.vp_w, ads_vp.vp_h,
                                cx - 14.0f, cy, cx + 14.0f, cy, 80, 255, 140, 1);
        df_render::draw_line_2d(rt_rgba.data(), atlas_w, atlas_h, ads_vp.vp_x, ads_vp.vp_y, ads_vp.vp_w, ads_vp.vp_h,
                                cx, cy - 14.0f, cx, cy + 14.0f, 80, 255, 140, 1);

        /* 3D Muzzle Forward Ray Arrows on Equip (3), Ready (4), and First-Fire (5) Strip */
        if (scene.has_weapon_timeline) {
            float ray_len = std::max(18.0f, focus_bounds.radius() * 0.9f);
            df_render::draw_line_3d(rt_rgba.data(), atlas_w, atlas_h, passes[3],
                                    scene.muzzle_pos_equip,
                                    df_render::v3_add(scene.muzzle_pos_equip, df_render::v3_scale(scene.muzzle_dir_equip, ray_len)),
                                    255, 190, 60, 2);
            df_render::draw_line_3d(rt_rgba.data(), atlas_w, atlas_h, passes[4],
                                    scene.muzzle_pos_ready,
                                    df_render::v3_add(scene.muzzle_pos_ready, df_render::v3_scale(scene.muzzle_dir_ready, ray_len)),
                                    90, 220, 255, 2);
            bool bad_pitch = (scene.first_fire_muzzle_pitch_deg < -35.0);
            df_render::draw_line_3d(rt_rgba.data(), atlas_w, atlas_h, passes[5],
                                    scene.muzzle_pos_fire,
                                    df_render::v3_add(scene.muzzle_pos_fire, df_render::v3_scale(scene.muzzle_dir_fire, ray_len)),
                                    bad_pitch ? 255 : 64, bad_pitch ? 48 : 245, bad_pitch ? 48 : 110, 2);
        }
    }

    if (preset == DF_SHEET_MODULE) {
        /* Cyan 512x256 doorway portals on Tile 0 */
        for (const auto &pb : scene.portals_512x256) {
            df_render::draw_aabb_3d(rt_rgba.data(), atlas_w, atlas_h, passes[0], pb, 50, 235, 255, 2);
        }
        /* Ballistic raycast probe rays on Tile 2 (green = shoot-through 0x18, red = blocked by 0x01!) */
        if (bcm_probe_tile >= 0) {
            for (const auto &pr : scene.ballistic_probes) {
                if (pr.blocked_by_solid_01) {
                    df_render::draw_line_3d(rt_rgba.data(), atlas_w, atlas_h, passes[bcm_probe_tile],
                                            pr.origin, pr.hit_pt, 255, 45, 45, 2);
                    df_render::draw_crosshair_3d(rt_rgba.data(), atlas_w, atlas_h, passes[bcm_probe_tile],
                                                 pr.hit_pt, 8.0f, 255, 230, 50);
                } else {
                    df_render::draw_line_3d(rt_rgba.data(), atlas_w, atlas_h, passes[bcm_probe_tile],
                                            pr.origin, pr.end_pt, 60, 250, 130, 2);
                }
            }
        }
        /* AAS2 reachability links on Tile 3 */
        if (aas_nav_tile >= 0) {
            for (const auto &rl : scene.aas_reach_lines) {
                df_render::draw_line_3d(rt_rgba.data(), atlas_w, atlas_h, passes[aas_nav_tile],
                                        rl.first, rl.second, 255, 230, 90, 1);
            }
        }
    }

    if (preset == DF_SHEET_HUD && visible_tiles >= 2) {
        /* Safe-frame 16:9 anchor guides on 21:9 ultrawide tile */
        const auto &uw_vp = passes[1];
        float pillar = uw_vp.vp_w * ((21.0f / 9.0f - 16.0f / 9.0f) / (2.0f * (21.0f / 9.0f)));
        df_render::draw_line_2d(rt_rgba.data(), atlas_w, atlas_h, uw_vp.vp_x, uw_vp.vp_y, uw_vp.vp_w, uw_vp.vp_h,
                                pillar, 4.0f, pillar, static_cast<float>(uw_vp.vp_h - 4), 70, 140, 190, 1);
        df_render::draw_line_2d(rt_rgba.data(), atlas_w, atlas_h, uw_vp.vp_x, uw_vp.vp_y, uw_vp.vp_w, uw_vp.vp_h,
                                uw_vp.vp_w - pillar, 4.0f, uw_vp.vp_w - pillar, static_cast<float>(uw_vp.vp_h - 4), 70, 140, 190, 1);
    }

    /* Draw crisp 1px tile divider grid lines across the visible atlas */
    for (int c = 1; c < cols; ++c) {
        int gx = c * tw;
        for (int y = 0; y < atlas_h; ++y) {
            uint8_t *p = rt_rgba.data() + (static_cast<size_t>(y) * atlas_w + gx) * 4u;
            p[0] = 44u; p[1] = 50u; p[2] = 62u; p[3] = 255u;
        }
    }
    for (int r = 1; r < rows; ++r) {
        int gy = r * th;
        for (int x = 0; x < atlas_w; ++x) {
            uint8_t *p = rt_rgba.data() + (static_cast<size_t>(gy) * atlas_w + x) * 4u;
            p[0] = 44u; p[1] = 50u; p[2] = 62u; p[3] = 255u;
        }
    }

    /* Write visible atlas_w x atlas_h PNG (cropping any auxiliary diagnostic row) */
    if (!df_render::write_png_fast(out_png.c_str(), atlas_w, atlas_h, rt_rgba.data())) {
        df_diag_add(diags, 7, DF_SEV_ERROR, "DF_RENDER_SHEET_PNG_WRITE_FAILED", out_png.c_str(), 0,
                    "Failed to write render-sheet output PNG.");
        rep.elapsed_ms = df_render::qpc_now_ms() - t0;
        return 0;
    }

    rep.elapsed_ms = df_render::qpc_now_ms() - t0;

    if (req->out_json_path && req->out_json_path[0]) {
        if (!df_render::write_sidecar_json(req->out_json_path, preset, rctx, rep, tile_metrics, visible_tiles, diags)) {
            df_diag_add(diags, 7, DF_SEV_ERROR, "DF_RENDER_SHEET_JSON_WRITE_FAILED", req->out_json_path, 0,
                        "Failed to write render-sheet telemetry JSON.");
            return 0;
        }
    }

    return rep.passed ? 1 : 0;
}
