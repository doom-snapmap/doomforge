/* render_bake_icon.cpp -- Dual-backdrop (pure black + pure white) 2x2 SSAA
 * exact analytical alpha matte icon baker (df_bake_icon) + optional FMT_DXT5
 * GUI .bimage compilation via df_cook_image (DF_IMG_UI_DXT5).
 */
#define _CRT_SECURE_NO_WARNINGS
#include "render_internal.h"

#include <algorithm>
#include <cmath>
#include <cstdio>
#include <cstring>

namespace df_render {

namespace {

double bake_qpc_ms() {
    static LARGE_INTEGER s_freq{};
    if (s_freq.QuadPart == 0) QueryPerformanceFrequency(&s_freq);
    LARGE_INTEGER now{};
    QueryPerformanceCounter(&now);
    return static_cast<double>(now.QuadPart) * 1000.0 / static_cast<double>(s_freq.QuadPart);
}

void setup_icon_studio_camera(ViewportPassDesc &vp, const ScenePackage &scene, int ssaa_px)
{
    vp.vp_x = 0;
    vp.vp_y = 0;
    vp.vp_w = ssaa_px;
    vp.vp_h = ssaa_px;
    vp.debug_mode = DF_VIEW_LIT_PBR;
    vp.matte_lighting = true;
    vp.draw_skybox = false;
    vp.show_wounds = false;
    vp.anim_clip_idx = scene.idle_clip_idx;
    vp.anim_frame = 0;

    if (scene.detected_preset == DF_SHEET_HUD && scene.world_meshes.empty() && !scene.hud_meshes.empty()) {
        vp.content = PassContentKind::Hud2D;
        mat4_identity(vp.view_mat);
        float fw = scene.hud_frame_w > 16.0f ? scene.hud_frame_w : 1280.0f;
        float fh = scene.hud_frame_h > 16.0f ? scene.hud_frame_h : 720.0f;
        float span = std::max(fw, fh) * 1.12f;
        float cx = fw * 0.5f, cy = fh * 0.5f;
        mat4_ortho_off_center_d3d(cx - 0.5f * span, cx + 0.5f * span,
                                  cy + 0.5f * span, cy - 0.5f * span,
                                  -100.0f, 100.0f, vp.proj_mat);
        return;
    }

    vp.content = PassContentKind::WorldMeshes;
    Aabb3 bounds = scene.visual_bounds;
    if (!bounds.valid() && !scene.bcm_meshes.empty()) {
        for (const auto &bm : scene.bcm_meshes) bounds.expand_aabb(bm.local_bounds);
    }
    Vec3 center = bounds.valid() ? bounds.center() : Vec3{0.0f, 0.0f, 24.0f};
    Vec3 sz = bounds.valid() ? bounds.size() : Vec3{32.0f, 32.0f, 48.0f};

    const float fov_deg = 38.0f;
    float tan_half = std::tan(0.5f * fov_deg * (kPi / 180.0f));
    float rad = std::max(4.0f, 0.5f * v3_len(sz));
    /* Hero 20-deg elevation pitch, -35-deg azimuth yaw framing ~78% of Toybox tile */
    float dist = (rad / tan_half) * 1.28f;
    float yaw = -35.0f * (kPi / 180.0f);
    float pitch = 20.0f * (kPi / 180.0f);

    vp.eye = Vec3{
        center.x + std::cos(pitch) * std::cos(yaw) * dist,
        center.y + std::cos(pitch) * std::sin(yaw) * dist,
        center.z + std::sin(pitch) * dist
    };
    float zn = std::max(0.2f, std::min(2.0f, dist * 0.01f));
    float zf = std::max(4000.0f, dist + rad * 10.0f);
    mat4_look_at_zup(vp.eye, center, vp.view_mat);
    mat4_perspective_d3d(fov_deg, 1.0f, zn, zf, vp.proj_mat);
}

} /* namespace */

} /* namespace df_render */

extern "C" int df_bake_icon(df_core_ctx_t *core, const df_bake_icon_req_t *req,
                            df_bake_icon_report_t *out_report, df_diag_list_t *diags)
{
    double t0 = df_render::bake_qpc_ms();
    df_bake_icon_report_t local_rep{};
    df_bake_icon_report_t &rep = out_report ? *out_report : local_rep;
    std::memset(&rep, 0, sizeof(rep));

    if (!req || !req->mod_dir || !req->mod_dir[0]) {
        df_diag_add(diags, 0, DF_SEV_ERROR, "DF_BAKE_ICON_INVALID_REQ", "", 0,
                    "df_bake_icon requires a non-empty req->mod_dir.");
        return 0;
    }

    int size_px = (req->size_px > 0) ? req->size_px : 256;
    if (size_px < 8 || size_px > 2048) {
        df_diag_add(diags, 0, DF_SEV_ERROR, "DF_BAKE_ICON_BAD_SIZE", req->mod_dir, 0,
                    "df_bake_icon size_px must be between 8 and 2048.");
        return 0;
    }
    int ssaa_px = size_px * 2;
    rep.size_px = size_px;

    df_render_ctx_t *rctx = df_render::acquire_warm_render_ctx(req->prefer_warp, diags);
    if (!rctx) return 0;

    const df_render::ScenePackage *scene_ptr =
        df_render::get_or_load_cached_scene(rctx, core, req->mod_dir, req->target_name ? req->target_name : "", diags);
    if (!scene_ptr) return 0;
    const df_render::ScenePackage &scene = *scene_ptr;

    df_render::ViewportPassDesc pass{};
    df_render::setup_icon_studio_camera(pass, scene, ssaa_px);

    size_t hi_bytes = static_cast<size_t>(ssaa_px) * ssaa_px * 4u;
    std::vector<uint8_t> frame_black(hi_bytes, 0u);
    std::vector<uint8_t> frame_white(hi_bytes, 255u);

    const float kPureBlack[4] = { 0.0f, 0.0f, 0.0f, 1.0f };
    const float kPureWhite[4] = { 1.0f, 1.0f, 1.0f, 1.0f };

    /* Pass 1: Render target at 2 * size_px over pure black (0, 0, 0) -> C_b */
    if (!df_render::execute_d3d11_passes(rctx, scene, ssaa_px, ssaa_px, kPureBlack,
                                         &pass, 1, frame_black.data(), diags)) {
        return 0;
    }
    /* Pass 2: Render target at 2 * size_px over pure white (1, 1, 1) -> C_w */
    if (!df_render::execute_d3d11_passes(rctx, scene, ssaa_px, ssaa_px, kPureWhite,
                                         &pass, 1, frame_white.data(), diags)) {
        return 0;
    }

    /* Analytical two-backdrop alpha matte at 2x2 SSAA resolution + premultiplied downsample to size_px:
     *   a   = clamp(1.0 - ((C_w.r - C_b.r) + (C_w.g - C_b.g) + (C_w.b - C_b.b)) / 3.0, 0.0, 1.0)
     *   rgb = (a > 1e-4) ? clamp(C_b / a, 0.0, 1.0) : 0.0
     */
    std::vector<uint8_t> out_rgba(static_cast<size_t>(size_px) * size_px * 4u, 0u);
    size_t covered_px = 0;

    for (int y = 0; y < size_px; ++y) {
        for (int x = 0; x < size_px; ++x) {
            double sum_pm_r = 0.0, sum_pm_g = 0.0, sum_pm_b = 0.0, sum_a = 0.0;
            for (int sy = 0; sy < 2; ++sy) {
                int hy = y * 2 + sy;
                for (int sx = 0; sx < 2; ++sx) {
                    int hx = x * 2 + sx;
                    size_t off = (static_cast<size_t>(hy) * ssaa_px + hx) * 4u;
                    double cb_r = static_cast<double>(frame_black[off + 0]) / 255.0;
                    double cb_g = static_cast<double>(frame_black[off + 1]) / 255.0;
                    double cb_b = static_cast<double>(frame_black[off + 2]) / 255.0;

                    double cw_r = static_cast<double>(frame_white[off + 0]) / 255.0;
                    double cw_g = static_cast<double>(frame_white[off + 1]) / 255.0;
                    double cw_b = static_cast<double>(frame_white[off + 2]) / 255.0;

                    double a = 1.0 - ((cw_r - cb_r) + (cw_g - cb_g) + (cw_b - cb_b)) / 3.0;
                    a = std::clamp(a, 0.0, 1.0);
                    if (a < (0.5 / 255.0)) a = 0.0;

                    double ur = 0.0, ug = 0.0, ub = 0.0;
                    if (a > 1e-4) {
                        ur = std::clamp(cb_r / a, 0.0, 1.0);
                        ug = std::clamp(cb_g / a, 0.0, 1.0);
                        ub = std::clamp(cb_b / a, 0.0, 1.0);
                    }
                    /* Accumulate alpha-weighted RGB for halo-free 2x2 SSAA downsample */
                    sum_pm_r += ur * a;
                    sum_pm_g += ug * a;
                    sum_pm_b += ub * a;
                    sum_a += a;
                }
            }

            double avg_a = std::clamp(sum_a * 0.25, 0.0, 1.0);
            double out_r = 0.0, out_g = 0.0, out_b = 0.0;
            if (sum_a > 1e-4) {
                out_r = std::clamp(sum_pm_r / sum_a, 0.0, 1.0);
                out_g = std::clamp(sum_pm_g / sum_a, 0.0, 1.0);
                out_b = std::clamp(sum_pm_b / sum_a, 0.0, 1.0);
            }

            uint8_t qa = static_cast<uint8_t>(avg_a * 255.0 + 0.5);
            size_t doff = (static_cast<size_t>(y) * size_px + x) * 4u;
            if (qa > 0) {
                out_rgba[doff + 0] = static_cast<uint8_t>(out_r * 255.0 + 0.5);
                out_rgba[doff + 1] = static_cast<uint8_t>(out_g * 255.0 + 0.5);
                out_rgba[doff + 2] = static_cast<uint8_t>(out_b * 255.0 + 0.5);
                out_rgba[doff + 3] = qa;
                covered_px++;
            }
        }
    }

    std::string out_png = (req->out_png_path && req->out_png_path[0])
        ? std::string(req->out_png_path)
        : (std::string(req->mod_dir) + "\\.studio\\local\\icon.png");
    if (!df_render::write_png_fast(out_png.c_str(), size_px, size_px, out_rgba.data())) {
        df_diag_add(diags, 0, DF_SEV_ERROR, "DF_BAKE_ICON_PNG_WRITE", out_png.c_str(), 0,
                    "Failed to write transparent icon PNG.");
        return 0;
    }
    std::snprintf(rep.out_png_path, sizeof(rep.out_png_path), "%s", out_png.c_str());

    if (req->out_bimage_path && req->out_bimage_path[0]) {
        df_cook_image_req_t creq{};
        creq.usage = DF_IMG_UI_DXT5;
        creq.input_path = out_png.c_str();
        creq.output_path = req->out_bimage_path;
        creq.generate_mips = 0;
        creq.preserve_alpha_coverage = 0;
        if (!df_cook_image(&creq, diags)) {
            return 0;
        }
        std::snprintf(rep.out_bimage_path, sizeof(rep.out_bimage_path), "%s", req->out_bimage_path);
    }

    rep.alpha_coverage_pct =
        (static_cast<double>(covered_px) * 100.0) / (static_cast<double>(size_px) * static_cast<double>(size_px));
    rep.elapsed_ms = df_render::bake_qpc_ms() - t0;
    rep.ok = 1;
    return 1;
}
