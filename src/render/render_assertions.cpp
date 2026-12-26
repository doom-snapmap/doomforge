/* render_assertions.cpp -- Per-tile pixel/geometry telemetry measurement and
 * deterministic --assert Visual & Geometric Oracle across all 6 historical
 * DOOM 2016 playtest fault classes.
 */
#define _CRT_SECURE_NO_WARNINGS
#include "render_internal.h"

#include <algorithm>
#include <cmath>
#include <cstdio>
#include <cstring>

namespace df_render {

namespace {

double srgb_u8_to_lin(uint8_t u) {
    double v = static_cast<double>(u) / 255.0;
    return (v <= 0.04045) ? (v / 12.92) : std::pow((v + 0.055) / 1.055, 2.4);
}

bool is_bg_pixel(const uint8_t *px, const uint8_t bg[4]) {
    int dr = std::abs(static_cast<int>(px[0]) - static_cast<int>(bg[0]));
    int dg = std::abs(static_cast<int>(px[1]) - static_cast<int>(bg[1]));
    int db = std::abs(static_cast<int>(px[2]) - static_cast<int>(bg[2]));
    return (dr + dg + db) <= 10;
}

} /* namespace */

void measure_and_assert_sheet(const ScenePackage &scene,
                              const AssertionInputs &in,
                              bool run_assertions,
                              std::vector<TileMetrics> &out_tiles,
                              df_render_sheet_report_t &io_report,
                              df_diag_list_t *diags)
{
    out_tiles.clear();
    if (!in.atlas_rgba || in.atlas_w <= 0 || in.atlas_h <= 0 || !in.passes || !in.bg_rgba_u8) {
        return;
    }

    /* Check if any material in the scene is a dead-color2 emissive surface */
    bool has_any_emissive_surface = false;
    bool has_dead_color2_surface = false;
    std::string dead_color2_file;
    std::string dead_color2_mat;

    for (const auto &dm : scene.world_meshes) {
        if (dm.material_idx < 0 || static_cast<size_t>(dm.material_idx) >= scene.materials.size()) continue;
        const MaterialDesc &mat = scene.materials[dm.material_idx];
        bool non_black_emi_map = false;
        if (mat.emissive_tex >= 0 && static_cast<size_t>(mat.emissive_tex) < scene.textures.size()) {
            non_black_emi_map = (scene.textures[mat.emissive_tex].max_luminance > 0.02);
        }
        if (mat.is_emissive || non_black_emi_map) {
            has_any_emissive_surface = true;
            float c2_sum = mat.emissive_color2[0] + mat.emissive_color2[1] + mat.emissive_color2[2];
            if (!mat.color2_dynamically_driven && c2_sum < 1e-3f) {
                has_dead_color2_surface = true;
                dead_color2_file = mat.rel_path.empty() ? dm.source_file : mat.rel_path;
                dead_color2_mat = mat.name;
            }
        }
    }
    /* Also check standalone materials in material-only / prop workspaces */
    for (size_t mi = 2; mi < scene.materials.size(); ++mi) {
        const MaterialDesc &mat = scene.materials[mi];
        bool non_black_emi_map = false;
        if (mat.emissive_tex >= 0 && static_cast<size_t>(mat.emissive_tex) < scene.textures.size()) {
            non_black_emi_map = (scene.textures[mat.emissive_tex].max_luminance > 0.02);
        }
        if (mat.is_emissive || non_black_emi_map) {
            has_any_emissive_surface = true;
            float c2_sum = mat.emissive_color2[0] + mat.emissive_color2[1] + mat.emissive_color2[2];
            if (!mat.color2_dynamically_driven && c2_sum < 1e-3f) {
                has_dead_color2_surface = true;
                if (dead_color2_file.empty()) dead_color2_file = mat.rel_path;
                if (dead_color2_mat.empty()) dead_color2_mat = mat.name;
            }
        }
    }

    /* 1. Measure per-viewport pixel telemetry */
    out_tiles.resize(in.pass_count);
    double sum_lit_cov = 0.0;
    int lit_cov_tiles = 0;

    for (size_t ti = 0; ti < in.pass_count; ++ti) {
        const ViewportPassDesc &vp = in.passes[ti];
        TileMetrics &tm = out_tiles[ti];
        tm.debug_mode = vp.debug_mode;
        tm.x = vp.vp_x;
        tm.y = vp.vp_y;
        tm.w = vp.vp_w;
        tm.h = vp.vp_h;

        if (vp.vp_w <= 0 || vp.vp_h <= 0 ||
            vp.vp_x < 0 || vp.vp_y < 0 ||
            vp.vp_x + vp.vp_w > in.atlas_w || vp.vp_y + vp.vp_h > in.atlas_h) {
            continue;
        }

        uint64_t total_px = static_cast<uint64_t>(vp.vp_w) * static_cast<uint64_t>(vp.vp_h);
        uint64_t non_bg = 0;
        uint64_t hazard_mag = 0;
        uint64_t hazard_amb = 0;
        double max_lum = 0.0;
        double sum_lum = 0.0;

        const uint8_t emi_bg[4] = { 0, 0, 0, 255 };
        const uint8_t *ref_bg = (vp.debug_mode == DF_VIEW_EMISSIVE_HDR) ? emi_bg : in.bg_rgba_u8;

        for (int py = 0; py < vp.vp_h; ++py) {
            const uint8_t *row = in.atlas_rgba +
                (static_cast<size_t>(vp.vp_y + py) * in.atlas_w + vp.vp_x) * 4u;
            for (int px = 0; px < vp.vp_w; ++px) {
                const uint8_t *p = row + static_cast<size_t>(px) * 4u;
                if (!is_bg_pixel(p, ref_bg)) {
                    non_bg++;
                }
                if (vp.debug_mode == DF_VIEW_ALPHA_BACKFACE_HAZARD) {
                    if (p[0] >= 200u && p[1] <= 45u && p[2] >= 200u) {
                        hazard_mag++;
                    } else if (p[0] >= 180u && p[1] >= 90u && p[1] <= 190u && p[2] <= 30u) {
                        hazard_amb++;
                    }
                }
                /* Ignore synthetic dark-red dead-color2 warning checker when measuring real emissive radiance */
                if (vp.debug_mode == DF_VIEW_EMISSIVE_HDR && has_dead_color2_surface &&
                    p[0] <= 120u && p[1] <= 3u && p[2] <= 3u) {
                    continue;
                }
                double lum = 0.2126 * srgb_u8_to_lin(p[0]) +
                             0.7152 * srgb_u8_to_lin(p[1]) +
                             0.0722 * srgb_u8_to_lin(p[2]);
                if (lum > max_lum) max_lum = lum;
                sum_lum += lum;
            }
        }

        tm.non_bg_coverage_pct = total_px ? (static_cast<double>(non_bg) * 100.0 / static_cast<double>(total_px)) : 0.0;
        tm.hazard_magenta_pct  = non_bg ? (static_cast<double>(hazard_mag) * 100.0 / static_cast<double>(non_bg)) : 0.0;
        tm.backface_amber_pct  = non_bg ? (static_cast<double>(hazard_amb) * 100.0 / static_cast<double>(non_bg)) : 0.0;
        tm.max_luminance = max_lum;
        tm.mean_luminance = total_px ? (sum_lum / static_cast<double>(total_px)) : 0.0;

        if (static_cast<int>(ti) < io_report.tile_count && vp.debug_mode == DF_VIEW_LIT_PBR) {
            sum_lit_cov += tm.non_bg_coverage_pct;
            lit_cov_tiles++;
        }
    }

    io_report.non_bg_coverage_pct = (lit_cov_tiles > 0)
        ? (sum_lit_cov / static_cast<double>(lit_cov_tiles))
        : (!out_tiles.empty() ? out_tiles[0].non_bg_coverage_pct : 0.0);

    /* 2. Alpha-card black quad telemetry */
    double black_card_pct = 0.0;
    std::string alpha_card_file;
    if (in.hazard_tile >= 0 && static_cast<size_t>(in.hazard_tile) < out_tiles.size()) {
        black_card_pct = out_tiles[in.hazard_tile].hazard_magenta_pct;
    }
    for (const auto &dm : scene.world_meshes) {
        if (dm.material_idx >= 0 && static_cast<size_t>(dm.material_idx) < scene.materials.size()) {
            const MaterialDesc &mat = scene.materials[dm.material_idx];
            if (mat.alpha_mode == 0 && mat.albedo_tex >= 0 &&
                static_cast<size_t>(mat.albedo_tex) < scene.textures.size() &&
                scene.textures[mat.albedo_tex].is_binary_alpha_cutout()) {
                alpha_card_file = mat.rel_path.empty() ? dm.source_file : mat.rel_path;
                break;
            }
        }
    }
    io_report.black_alpha_card_border_pct = black_card_pct;

    /* 3. Emissive HDR luminance telemetry */
    double emi_lum = 0.0;
    if (in.emissive_tile >= 0 && static_cast<size_t>(in.emissive_tile) < out_tiles.size()) {
        emi_lum = out_tiles[in.emissive_tile].max_luminance;
    }
    if (has_dead_color2_surface) {
        emi_lum = 0.0;
    }
    io_report.max_emissive_luminance = emi_lum;

    /* 4. Weapon first-fire muzzle pitch & FX-at-feet telemetry */
    io_report.first_fire_muzzle_pitch_deg = scene.first_fire_muzzle_pitch_deg;
    io_report.fx_at_feet_detected = scene.fx_at_feet_detected ? 1 : 0;

    /* 5. Ballistic grate/railing raycast telemetry */
    bool grate_blocked = false;
    const BallisticProbeResult *blocked_probe = nullptr;
    for (const auto &pr : scene.ballistic_probes) {
        if (pr.blocked_by_solid_01) {
            grate_blocked = true;
            blocked_probe = &pr;
            break;
        }
    }
    io_report.solid_grate_ballistic_blocked = grate_blocked ? 1 : 0;

    /* 6. SnapMap Editor Selection AABB silhouette containment & fill ratio */
    double aabb_fill_ratio = 1.0;
    double aabb_clipped_pct = 0.0;
    bool check_aabb = scene.has_explicit_editor_aabb ||
                      in.preset == DF_SHEET_ENEMY ||
                      in.preset == DF_SHEET_PROP;

    int aabb_tile = (in.gizmo_aabb_tile >= 0) ? in.gizmo_aabb_tile : in.front_lit_tile;
    if (check_aabb && scene.visual_bounds.valid() && scene.editor_aabb.valid()) {
        /* 3D volumetric intersection & clipping check (catches depth-axis displacements too!) */
        auto span_of = [](float lo, float hi) { return std::max(2.0f, hi - lo); };
        double vx = span_of(scene.visual_bounds.bmin[0], scene.visual_bounds.bmax[0]);
        double vy = span_of(scene.visual_bounds.bmin[1], scene.visual_bounds.bmax[1]);
        double vz = span_of(scene.visual_bounds.bmin[2], scene.visual_bounds.bmax[2]);
        double ex = span_of(scene.editor_aabb.bmin[0], scene.editor_aabb.bmax[0]);
        double ey = span_of(scene.editor_aabb.bmin[1], scene.editor_aabb.bmax[1]);
        double ez = span_of(scene.editor_aabb.bmin[2], scene.editor_aabb.bmax[2]);

        double ix0 = std::max(scene.visual_bounds.bmin[0], scene.editor_aabb.bmin[0]);
        double iy0 = std::max(scene.visual_bounds.bmin[1], scene.editor_aabb.bmin[1]);
        double iz0 = std::max(scene.visual_bounds.bmin[2], scene.editor_aabb.bmin[2]);
        double ix1 = std::min(scene.visual_bounds.bmax[0], scene.editor_aabb.bmax[0]);
        double iy1 = std::min(scene.visual_bounds.bmax[1], scene.editor_aabb.bmax[1]);
        double iz1 = std::min(scene.visual_bounds.bmax[2], scene.editor_aabb.bmax[2]);

        bool overlaps_3d = (ix1 > ix0 - 1.0 && iy1 > iy0 - 1.0 && iz1 > iz0 - 1.0);
        double ix = overlaps_3d ? std::max(2.0, ix1 - ix0) : 0.0;
        double iy = overlaps_3d ? std::max(2.0, iy1 - iy0) : 0.0;
        double iz = overlaps_3d ? std::max(2.0, iz1 - iz0) : 0.0;

        double vis_vol = vx * vy * vz;
        double ed_vol  = ex * ey * ez;
        double int_vol = ix * iy * iz;

        double clipped_3d = (vis_vol > 0.0) ? std::max(0.0, (1.0 - std::min(1.0, int_vol / vis_vol)) * 100.0) : 0.0;
        double fill_3d    = (ed_vol > 0.0 && overlaps_3d) ? std::pow(std::min(1.0, int_vol / ed_vol), 2.0 / 3.0) : 0.0;

        /* 2D rendered pixel silhouette vs projected 3D editor_aabb on the target tile */
        double clipped_2d = 0.0;
        double fill_2d = fill_3d;
        if (aabb_tile >= 0 && static_cast<size_t>(aabb_tile) < in.pass_count) {
            const ViewportPassDesc &vp = in.passes[aabb_tile];
            float vp_mat[16];
            mat4_mul(vp.proj_mat, vp.view_mat, vp_mat);

            float bx0 = 1e9f, by0 = 1e9f, bx1 = -1e9f, by1 = -1e9f;
            int projected_corners = 0;
            for (int c = 0; c < 8; ++c) {
                Vec3 pt{
                    (c & 1) ? scene.editor_aabb.bmax[0] : scene.editor_aabb.bmin[0],
                    (c & 2) ? scene.editor_aabb.bmax[1] : scene.editor_aabb.bmin[1],
                    (c & 4) ? scene.editor_aabb.bmax[2] : scene.editor_aabb.bmin[2]
                };
                float px = 0.0f, py = 0.0f;
                if (project_world_to_tile_px(vp_mat, pt, vp.vp_w, vp.vp_h, px, py)) {
                    bx0 = std::min(bx0, px); bx1 = std::max(bx1, px);
                    by0 = std::min(by0, py); by1 = std::max(by1, py);
                    projected_corners++;
                }
            }

            if (projected_corners >= 4) {
                uint64_t mesh_tot = 0, mesh_out = 0;
                int mx0 = vp.vp_w, my0 = vp.vp_h, mx1 = -1, my1 = -1;
                for (int py = 0; py < vp.vp_h; ++py) {
                    const uint8_t *row = in.atlas_rgba +
                        (static_cast<size_t>(vp.vp_y + py) * in.atlas_w + vp.vp_x) * 4u;
                    for (int px = 0; px < vp.vp_w; ++px) {
                        if (!is_bg_pixel(row + static_cast<size_t>(px) * 4u, in.bg_rgba_u8)) {
                            mesh_tot++;
                            mx0 = std::min(mx0, px); mx1 = std::max(mx1, px);
                            my0 = std::min(my0, py); my1 = std::max(my1, py);
                            float fpx = static_cast<float>(px) + 0.5f;
                            float fpy = static_cast<float>(py) + 0.5f;
                            if (fpx < bx0 - 2.0f || fpx > bx1 + 2.0f ||
                                fpy < by0 - 2.0f || fpy > by1 + 2.0f) {
                                mesh_out++;
                            }
                        }
                    }
                }
                if (mesh_tot > 0) {
                    clipped_2d = static_cast<double>(mesh_out) * 100.0 / static_cast<double>(mesh_tot);
                    float ix_lo = std::max(static_cast<float>(mx0), bx0);
                    float ix_hi = std::min(static_cast<float>(mx1 + 1), bx1);
                    float iy_lo = std::max(static_cast<float>(my0), by0);
                    float iy_hi = std::min(static_cast<float>(my1 + 1), by1);
                    double box_area = std::max(1.0, static_cast<double>(bx1 - bx0) * static_cast<double>(by1 - by0));
                    double ov_area = (ix_hi > ix_lo && iy_hi > iy_lo)
                        ? (static_cast<double>(ix_hi - ix_lo) * static_cast<double>(iy_hi - iy_lo))
                        : 0.0;
                    fill_2d = std::clamp(ov_area / box_area, 0.0, 1.0);
                }
            }
        }

        aabb_clipped_pct = std::max(clipped_2d, clipped_3d);
        aabb_fill_ratio = overlaps_3d ? std::min(fill_2d, fill_3d) : 0.0;
    }
    io_report.editor_aabb_fill_ratio = aabb_fill_ratio;

    /* ----------------------------------------------------------------------
     * Execute All 6 Historical Playtest Fault Assertions when --assert is set
     * ---------------------------------------------------------------------- */
    if (!run_assertions) {
        io_report.assertions_checked = 0;
        io_report.anomaly_count = 0;
        io_report.passed = 1;
        return;
    }

    io_report.assertions_checked = 6;
    int anomalies = 0;

    /* Fault 1: RSH_ALPHA_CARD_BLACK_QUAD (Marauder black axe plane bug) */
    if (io_report.black_alpha_card_border_pct >= 2.0) {
        anomalies++;
        char msg[384];
        std::snprintf(msg, sizeof(msg),
                      "Opaque pass renders binary-alpha cutout texture with %.1f%% black quad border (>= 2.0%% threshold); add 'alphatest 0.5' or 'translucent'.",
                      io_report.black_alpha_card_border_pct);
        df_diag_add(diags, 7, DF_SEV_ERROR, "RSH_ALPHA_CARD_BLACK_QUAD",
                    alpha_card_file.empty() ? scene.mod_dir.c_str() : alpha_card_file.c_str(), 1, msg);
    }

    /* Fault 2: RSH_ZERO_EMISSIVE_BLACK_SURFACE (Marauder Wolf black skin bug) */
    if (has_any_emissive_surface && (has_dead_color2_surface || io_report.max_emissive_luminance < 0.01)) {
        anomalies++;
        char msg[384];
        std::snprintf(msg, sizeof(msg),
                      "Emissive material '%s' renders max_emissive_luminance = %.4f (< 0.01) due to zeroed color2 without an active FX_RENDERPARM/parmBlock override.",
                      dead_color2_mat.empty() ? "emissive_surface" : dead_color2_mat.c_str(),
                      io_report.max_emissive_luminance);
        df_diag_add(diags, 7, DF_SEV_ERROR, "RSH_ZERO_EMISSIVE_BLACK_SURFACE",
                    dead_color2_file.empty() ? scene.mod_dir.c_str() : dead_color2_file.c_str(), 1, msg);
    }

    /* Fault 3: RSH_FX_ORIGIN_AT_FEET (Marauder editor FX between legs bug) */
    if (io_report.fx_at_feet_detected) {
        anomalies++;
        df_diag_add(diags, 7, DF_SEV_ERROR, "RSH_FX_ORIGIN_AT_FEET",
                    scene.fx_fault_file.empty() ? scene.mod_dir.c_str() : scene.fx_fault_file.c_str(), 1,
                    scene.fx_fault_detail.empty()
                        ? "Declared FX/muzzle socket resolves to (0,0,0) model origin between actor feet (body height > 24 u)."
                        : scene.fx_fault_detail.c_str());
    }

    /* Fault 4: RSH_PREMATURE_FLOOR_MUZZLE_PITCH (Marauder shotgun shooting floor during quickdraw) */
    if (scene.has_weapon_timeline && io_report.first_fire_muzzle_pitch_deg < -35.0) {
        anomalies++;
        char msg[384];
        std::snprintf(msg, sizeof(msg),
                      "Weapon muzzle forward vector at first fireable frame (frame %u) is pitched downward at %.1f deg (< -35.0 deg floor-shot threshold).",
                      scene.first_fire_frame, io_report.first_fire_muzzle_pitch_deg);
        df_diag_add(diags, 7, DF_SEV_ERROR, "RSH_PREMATURE_FLOOR_MUZZLE_PITCH",
                    scene.weapon_fault_file.empty() ? scene.mod_dir.c_str() : scene.weapon_fault_file.c_str(), 1, msg);
    }

    /* Fault 5: RSH_EDITOR_AABB_MISALIGNED (Marauder unselectable SnapMap editor bounds bug) */
    if (check_aabb && (aabb_clipped_pct > 20.0 || io_report.editor_aabb_fill_ratio < 0.15)) {
        anomalies++;
        char msg[384];
        std::snprintf(msg, sizeof(msg),
                      "SnapMap editor selection AABB clips %.1f%% of rendered silhouette (> 20%% max) with fill ratio %.2f (< 0.15 min).",
                      aabb_clipped_pct, io_report.editor_aabb_fill_ratio);
        df_diag_add(diags, 7, DF_SEV_ERROR, "RSH_EDITOR_AABB_MISALIGNED",
                    scene.editor_aabb_file.empty() ? scene.mod_dir.c_str() : scene.editor_aabb_file.c_str(), 1, msg);
    }

    /* Fault 6: RSH_SOLID_GRATE_BLOCKS_BALLISTIC_RAY (WaW Nacht bulletproof stairs/bars bug) */
    if (io_report.solid_grate_ballistic_blocked) {
        anomalies++;
        char msg[384];
        std::snprintf(msg, sizeof(msg),
                      "Grate/railing/stairwell surface '%s' is backed by BCM8 0x01 CONTENTS_SOLID instead of 0x18 (PLAYERCLIP|MONSTERCLIP), blocking ballistic hitscan rays.",
                      blocked_probe && !blocked_probe->grate_source.empty() ? blocked_probe->grate_source.c_str() : "grate");
        df_diag_add(diags, 7, DF_SEV_ERROR, "RSH_SOLID_GRATE_BLOCKS_BALLISTIC_RAY",
                    blocked_probe && !blocked_probe->bcm_file.empty() ? blocked_probe->bcm_file.c_str() : scene.mod_dir.c_str(),
                    1, msg);
    }

    io_report.anomaly_count = anomalies;
    io_report.passed = (anomalies == 0) ? 1 : 0;
}

} /* namespace df_render */
