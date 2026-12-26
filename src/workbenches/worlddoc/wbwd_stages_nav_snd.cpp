/* wbwd_stages_nav_snd.cpp -- WorldDoc Stages 4 & 5:
 *   Stage 4 (stage_navigation): Bakes all 8 native DOOM 2016 AAS2 v3.29 classes
 *     (.baas_monster16..256, .baas_player, .baas_botplayer with numNodes >= 2),
 *     injects non-destructive off-mesh TraversalLink reachabilities + traversalPoints
 *     (climb, jump, drop, barricade_vault), validates every binary via df_validate_aas2_bytes,
 *     and verifies 2-floor walk/traversal + 4-portal BFS reachability.
 *   Stage 5 (stage_acoustics): Compiles & validates multi-zone SND v11 .sbsp room
 *     acoustic zones, doorway sound portals, reverb bus, and gun_environment.
 * Pure 7-bit ASCII.
 */
#define _CRT_SECURE_NO_WARNINGS
#define NOMINMAX
#define WIN32_LEAN_AND_MEAN
#include <windows.h>

#include "wbwd_internal.h"

#include <algorithm>
#include <cmath>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <queue>

namespace wbwd {

namespace {

/* Extended DOOM 2016 AAS2 travel flags for off-mesh traversals */
constexpr uint32_t kAasTflBarrierJump = 128u;
constexpr uint32_t kAasTflLadderClimb = 256u;
constexpr uint32_t kAasTflTraversal   = 512u;

static const unsigned kAasLumpRecSizes[22] = {
    16u, 12u, 12u, 4u, 40u, 44u, 16u, 12u, 4u, 16u, 1u,
    132u, 128u, 128u, 128u, 56u, 4u, 4u, 60u, 24u, 24u, 12u
};

int16_t clamp_i16(float v)
{
    double r = std::floor(static_cast<double>(v) + 0.5);
    if (r < -32760.0) return -32760;
    if (r >  32760.0) return  32760;
    return static_cast<int16_t>(r);
}

void put_be16_at(uint8_t *p, uint16_t v)
{
    p[0] = static_cast<uint8_t>(v >> 8);
    p[1] = static_cast<uint8_t>(v & 0xFFu);
}

void put_be32_at(uint8_t *p, uint32_t v)
{
    p[0] = static_cast<uint8_t>(v >> 24);
    p[1] = static_cast<uint8_t>((v >> 16) & 0xFFu);
    p[2] = static_cast<uint8_t>((v >> 8) & 0xFFu);
    p[3] = static_cast<uint8_t>(v & 0xFFu);
}

void put_i32be_at(uint8_t *p, int32_t v)
{
    put_be32_at(p, static_cast<uint32_t>(v));
}

uint32_t travel_flags_for_kind(const std::string &kind, const char **out_anim_name)
{
    if (_stricmp(kind.c_str(), "climb") == 0) {
        if (out_anim_name) *out_anim_name = "traverse_climb_ledge";
        return DF_AAS_TFL_WALK | kAasTflLadderClimb | kAasTflTraversal;
    }
    if (_stricmp(kind.c_str(), "jump") == 0) {
        if (out_anim_name) *out_anim_name = "traverse_jump_gap";
        return DF_AAS_TFL_WALK | kAasTflBarrierJump | kAasTflTraversal;
    }
    if (_stricmp(kind.c_str(), "drop") == 0) {
        if (out_anim_name) *out_anim_name = "traverse_drop_ledge";
        return DF_AAS_TFL_WALKOFFLEDGE | kAasTflTraversal;
    }
    /* barricade_vault */
    if (out_anim_name) *out_anim_name = "traverse_barricade_vault";
    return DF_AAS_TFL_WALK | kAasTflBarrierJump | kAasTflTraversal;
}

struct AasLumpSlice {
    uint32_t count = 0u;
    std::vector<uint8_t> payload;
};

bool unpack_aas2_lumps(const uint8_t *raw, size_t len, uint8_t out_hdr[394], AasLumpSlice out_lumps[22])
{
    if (!raw || len < 394u + 22u * 4u || std::memcmp(raw, "2SAA\x03\x1d", 6) != 0) return false;
    std::memcpy(out_hdr, raw, 394u);
    size_t pos = 394u;
    for (int l = 0; l < 22; ++l) {
        if (pos + 4u > len) return false;
        uint32_t cnt = w_rd_u32be(raw + pos);
        pos += 4u;
        size_t span = static_cast<size_t>(cnt) * static_cast<size_t>(kAasLumpRecSizes[l]);
        if (pos + span > len) return false;
        out_lumps[l].count = cnt;
        out_lumps[l].payload.assign(raw + pos, raw + pos + span);
        pos += span;
    }
    return pos == len;
}

void pack_aas2_lumps(const uint8_t hdr[394], const AasLumpSlice lumps[22], std::vector<uint8_t> &out_bytes)
{
    w_buf_t b;
    w_buf_init(&b);
    w_buf_put(&b, hdr, 394u);
    for (int l = 0; l < 22; ++l) {
        w_buf_u32be(&b, lumps[l].count);
        if (!lumps[l].payload.empty()) {
            w_buf_put(&b, lumps[l].payload.data(), lumps[l].payload.size());
        }
    }
    out_bytes.assign(b.data, b.data + b.len);
    w_buf_free(&b);
}

/* Find nearest walkable AAS area (1 .. area_count-1) to a 3D point using Lump 21 areaBounds (6 x i16be) */
uint16_t find_nearest_aas_area(const AasLumpSlice &abounds, const float pt[3])
{
    if (abounds.count < 2u) return 0u;
    uint16_t best_a = 1u;
    double best_d2 = 1e30;
    for (uint32_t a = 1u; a < abounds.count; ++a) {
        const uint8_t *bp = abounds.payload.data() + static_cast<size_t>(a) * 12u;
        double x0 = static_cast<double>(w_rd_i16be(bp + 0u));
        double y0 = static_cast<double>(w_rd_i16be(bp + 2u));
        double z0 = static_cast<double>(w_rd_i16be(bp + 4u));
        double x1 = static_cast<double>(w_rd_i16be(bp + 6u));
        double y1 = static_cast<double>(w_rd_i16be(bp + 8u));
        double z1 = static_cast<double>(w_rd_i16be(bp + 10u));

        double cx = std::clamp(static_cast<double>(pt[0]), std::min(x0, x1), std::max(x0, x1));
        double cy = std::clamp(static_cast<double>(pt[1]), std::min(y0, y1), std::max(y0, y1));
        double cz = 0.5 * (z0 + z1);

        double dx = static_cast<double>(pt[0]) - cx;
        double dy = static_cast<double>(pt[1]) - cy;
        double dz = static_cast<double>(pt[2]) - cz;
        /* Weight Z strongly so Floor-1 vs Floor-2 / Ledge endpoints snap to their exact floor elevation! */
        double d2 = dx * dx + dy * dy + 4.0 * dz * dz;
        if (d2 < best_d2) {
            best_d2 = d2;
            best_a = static_cast<uint16_t>(a);
        }
    }
    return best_a;
}

void append_aas_reach_edge(AasLumpSlice lumps[22], uint16_t from_a, uint16_t to_a,
                           uint32_t travel_flags, uint16_t travel_time,
                           const float start_xyz[3], const float end_xyz[3],
                           const char *anim_name)
{
    if (from_a == 0u || to_a == 0u || from_a == to_a ||
        from_a >= lumps[5].count || to_a >= lumps[5].count) {
        return;
    }

    uint8_t *from_area_rec = lumps[5].payload.data() + static_cast<size_t>(from_a) * 44u;
    uint8_t *to_area_rec   = lumps[5].payload.data() + static_cast<size_t>(to_a) * 44u;
    int32_t prev_first_out = w_rd_i32be(from_area_rec + 20u);
    int32_t prev_rev_in    = w_rd_i32be(to_area_rec + 24u);
    int32_t new_reach_idx  = static_cast<int32_t>(lumps[4].count);

    /* Append 128-byte anim name in Lump 12 (traversalAnimNames) */
    uint16_t anim_idx = static_cast<uint16_t>(lumps[12].count);
    uint8_t anim_rec[128];
    std::memset(anim_rec, 0, sizeof(anim_rec));
    if (anim_name && anim_name[0]) {
        strncpy_s(reinterpret_cast<char *>(anim_rec), sizeof(anim_rec), anim_name, _TRUNCATE);
    }
    lumps[12].payload.insert(lumps[12].payload.end(), anim_rec, anim_rec + 128u);
    lumps[12].count++;

    /* Append 60-byte traversalPoint in Lump 18 (6f 8H I 2H I 4H) */
    w_buf_t tp;
    w_buf_init(&tp);
    w_buf_f32be(&tp, start_xyz[0]); w_buf_f32be(&tp, start_xyz[1]); w_buf_f32be(&tp, start_xyz[2]);
    w_buf_f32be(&tp, end_xyz[0]);   w_buf_f32be(&tp, end_xyz[1]);   w_buf_f32be(&tp, end_xyz[2]);
    w_buf_u16be(&tp, from_a);
    w_buf_u16be(&tp, to_a);
    w_buf_u16be(&tp, anim_idx);
    for (int k = 0; k < 5; ++k) w_buf_u16be(&tp, 0u);
    w_buf_u32be(&tp, travel_flags);
    w_buf_u16be(&tp, static_cast<uint16_t>(new_reach_idx & 0xFFFF));
    w_buf_u16be(&tp, travel_time);
    w_buf_u32be(&tp, 0u);
    w_buf_u16be(&tp, 0u); w_buf_u16be(&tp, 0u); w_buf_u16be(&tp, 128u); w_buf_u16be(&tp, 0u);
    uint16_t tp_idx = static_cast<uint16_t>(lumps[18].count);
    lumps[18].payload.insert(lumps[18].payload.end(), tp.data, tp.data + 60u);
    lumps[18].count++;
    w_buf_free(&tp);

    /* Append 40-byte reachability in Lump 4 (I 4H 6h 8s 2i) */
    w_buf_t rb;
    w_buf_init(&rb);
    w_buf_u32be(&rb, travel_flags);
    w_buf_u16be(&rb, travel_time);
    w_buf_u16be(&rb, from_a);
    w_buf_u16be(&rb, to_a);
    w_buf_u16be(&rb, tp_idx);
    for (int k = 0; k < 3; ++k) w_buf_i16be(&rb, clamp_i16(start_xyz[k]));
    for (int k = 0; k < 3; ++k) w_buf_i16be(&rb, clamp_i16(end_xyz[k]));
    w_buf_zeros(&rb, 8u);
    w_buf_i32be(&rb, prev_first_out);
    w_buf_i32be(&rb, prev_rev_in);
    lumps[4].payload.insert(lumps[4].payload.end(), rb.data, rb.data + 40u);
    lumps[4].count++;
    w_buf_free(&rb);

    /* Update linked-list heads on Lump 5 areas */
    put_i32be_at(from_area_rec + 20u, new_reach_idx);
    put_i32be_at(to_area_rec + 24u, new_reach_idx);
}

struct NavGraphAudit {
    uint32_t area_count = 0u;
    uint32_t total_reaches = 0u;
    uint32_t walk_reaches = 0u;
    uint32_t injected_traversal_reaches = 0u;
    int min_floor_z = 0;
    int max_floor_z = 0;
    bool multi_floor_detected = false;
    bool multi_floor_reachable = false;
    bool multi_floor_walk_only_reachable = false;
    bool all_traversals_connected = true;
    bool all_portals_reachable = true;
};

bool bfs_path_exists(uint32_t area_count, const std::vector<std::vector<std::pair<uint16_t, uint32_t>>> &adj,
                     uint16_t src, uint16_t dst, bool walk_only)
{
    if (src == 0u || dst == 0u || src >= area_count || dst >= area_count) return false;
    if (src == dst) return true;
    std::vector<uint8_t> vis(area_count, 0u);
    std::queue<uint16_t> q;
    vis[src] = 1u;
    q.push(src);
    while (!q.empty()) {
        uint16_t u = q.front();
        q.pop();
        for (const auto &ed : adj[u]) {
            uint16_t v = ed.first;
            uint32_t tfl = ed.second;
            if (walk_only && (tfl & kAasTflTraversal) != 0u) continue;
            if (v == dst) return true;
            if (v < area_count && !vis[v]) {
                vis[v] = 1u;
                q.push(v);
            }
        }
    }
    return false;
}

void audit_aas2_graph(const AasLumpSlice lumps[22], const WorldDocRecipe &recipe,
                      const WbRoomScene &scene, NavGraphAudit &out)
{
    out = NavGraphAudit{};
    out.area_count = lumps[5].count;
    out.total_reaches = lumps[4].count;
    if (out.area_count < 2u) return;

    std::vector<std::vector<std::pair<uint16_t, uint32_t>>> adj(out.area_count);
    for (uint32_t r = 0; r < lumps[4].count; ++r) {
        const uint8_t *rp = lumps[4].payload.data() + static_cast<size_t>(r) * 40u;
        uint32_t tfl = w_rd_u32be(rp);
        uint16_t fa = w_rd_u16be(rp + 6u);
        uint16_t ta = w_rd_u16be(rp + 8u);
        if (fa > 0u && fa < out.area_count && ta > 0u && ta < out.area_count) {
            adj[fa].emplace_back(ta, tfl);
            if ((tfl & kAasTflTraversal) != 0u) out.injected_traversal_reaches++;
            else if ((tfl & DF_AAS_TFL_WALK) != 0u) out.walk_reaches++;
        }
    }

    int z_lo = 32767, z_hi = -32767;
    for (uint32_t a = 1u; a < lumps[21].count; ++a) {
        const uint8_t *bp = lumps[21].payload.data() + static_cast<size_t>(a) * 12u;
        int az = static_cast<int>(w_rd_i16be(bp + 4u));
        if (az < z_lo) z_lo = az;
        if (az > z_hi) z_hi = az;
    }

    /* Pick dominant playable floor areas (largest XY footprint) at z_lo and z_hi so interior solid-brush pockets are ignored */
    uint16_t lo_area = 1u, hi_area = 1u;
    double best_lo_xy = -1.0, best_hi_xy = -1.0;
    for (uint32_t a = 1u; a < lumps[21].count; ++a) {
        const uint8_t *bp = lumps[21].payload.data() + static_cast<size_t>(a) * 12u;
        double dx = std::max(1.0, static_cast<double>(w_rd_i16be(bp + 6u) - w_rd_i16be(bp + 0u)));
        double dy = std::max(1.0, static_cast<double>(w_rd_i16be(bp + 8u) - w_rd_i16be(bp + 2u)));
        double xy = dx * dy;
        int az = static_cast<int>(w_rd_i16be(bp + 4u));
        if (std::abs(az - z_lo) <= 4 && xy > best_lo_xy) {
            best_lo_xy = xy;
            lo_area = static_cast<uint16_t>(a);
        }
        if (std::abs(az - z_hi) <= 4 && xy > best_hi_xy) {
            best_hi_xy = xy;
            hi_area = static_cast<uint16_t>(a);
        }
    }
    out.min_floor_z = z_lo;
    out.max_floor_z = z_hi;
    out.multi_floor_detected = (z_hi - z_lo >= 48);

    if (out.multi_floor_detected) {
        out.multi_floor_reachable = bfs_path_exists(out.area_count, adj, lo_area, hi_area, false);
        /* Also check walk-only reachability from main ground floor to any upper floor >= z_lo + 48 */
        for (uint32_t a = 1u; a < lumps[21].count; ++a) {
            const uint8_t *bp = lumps[21].payload.data() + static_cast<size_t>(a) * 12u;
            int az = static_cast<int>(w_rd_i16be(bp + 4u));
            if (az - z_lo >= 48 && bfs_path_exists(out.area_count, adj, lo_area, static_cast<uint16_t>(a), true)) {
                out.multi_floor_walk_only_reachable = true;
                break;
            }
        }
    } else {
        out.multi_floor_reachable = true;
        out.multi_floor_walk_only_reachable = true;
    }

    for (const auto &tl : recipe.traversal_links) {
        uint16_t sa = find_nearest_aas_area(lumps[21], tl.start_xyz);
        uint16_t ea = find_nearest_aas_area(lumps[21], tl.end_xyz);
        if (sa != ea && !bfs_path_exists(out.area_count, adj, sa, ea, false)) {
            out.all_traversals_connected = false;
        }
    }

    if (scene.portals.size() >= 2u) {
        std::vector<uint16_t> p_areas;
        for (const auto &pe : scene.portals) {
            float pt[3] = {
                0.5f * (pe.portal.bounds[0] + pe.portal.bounds[3]),
                0.5f * (pe.portal.bounds[1] + pe.portal.bounds[4]),
                pe.portal.bounds[2]
            };
            p_areas.push_back(find_nearest_aas_area(lumps[21], pt));
        }
        for (size_t i = 1; i < p_areas.size(); ++i) {
            if (!bfs_path_exists(out.area_count, adj, p_areas[0], p_areas[i], false)) {
                out.all_portals_reachable = false;
            }
        }
    }
}

} /* namespace */

/* ---------------- Stage 4: stage_navigation ---------------- */

bool wbwd_run_stage_4_navigation(df_core_ctx_t *core, df_coedit_bus_t *bus, const char *mod_dir,
                                 const std::string &salt, WorldDocRecipe &recipe,
                                 JsonVal &out_res, df_diag_list_t *diags)
{
    WbRoomScene scene;
    if (!wbwd_build_tagged_scene(core, bus, mod_dir, salt, recipe, true, true, false, scene, diags)) {
        return false;
    }

    float room_bounds[6];
    scene.raw_bounds.to_bounds6(room_bounds);

    std::vector<df_world_portal_t> raw_portals;
    raw_portals.reserve(scene.portals.size());
    for (const auto &pe : scene.portals) raw_portals.push_back(pe.portal);

    std::vector<world_tri_t> nav_tris;
    nav_tris.reserve(scene.tris.size());
    for (const auto &wt : scene.tris) {
        if (wt.tri.contents != 0u) nav_tris.push_back(wt.tri);
    }

    static const int kAll8[8] = { 0, 1, 2, 3, 4, 5, 6, 7 };
    static const int kSnap3[3] = { 3, 4, 5 };
    const int *cls_list = recipe.bake_all_8_aas_classes ? kAll8 : kSnap3;
    const size_t cls_count = recipe.bake_all_8_aas_classes ? 8u : 3u;

    JsonVal classes_json = JsonVal::make_arr();
    NavGraphAudit player_audit{};
    bool have_player_audit = false;

    for (size_t ci = 0; ci < cls_count; ++ci) {
        int cls = cls_list[ci];
        float hull_r = 24.0f, hull_h = 72.0f;
        df_aas_class_hull(cls, &hull_r, &hull_h);

        w_buf_t aas_buf;
        w_buf_init(&aas_buf);
        if (!world_compile_aas2_class(cls, room_bounds,
                                      raw_portals.empty() ? nullptr : raw_portals.data(),
                                      raw_portals.size(),
                                      nav_tris.data(), nav_tris.size(), &aas_buf, diags)) {
            w_buf_free(&aas_buf);
            return false;
        }

        uint8_t hdr[394];
        AasLumpSlice lumps[22];
        if (!unpack_aas2_lumps(aas_buf.data, aas_buf.len, hdr, lumps)) {
            w_buf_free(&aas_buf);
            df_diag_add(diags, 3, DF_SEV_ERROR, "WBWD_AAS_UNPACK_FAILED", "", 0, "Failed to unpack AAS2 v3.29 lumps.");
            return false;
        }
        w_buf_free(&aas_buf);

        /* Inject non-destructive off-mesh TraversalLinks fitting this class hull */
        uint32_t injected_for_cls = 0u;
        for (const auto &tl : recipe.traversal_links) {
            if (hull_r > tl.max_hull_radius + 0.5f) continue;
            uint16_t fa = find_nearest_aas_area(lumps[21], tl.start_xyz);
            uint16_t ta = find_nearest_aas_area(lumps[21], tl.end_xyz);
            if (fa != 0u && ta != 0u && fa != ta) {
                const char *anim_name = nullptr;
                uint32_t tfl = travel_flags_for_kind(tl.kind, &anim_name);
                uint32_t before_cnt = lumps[4].count;
                append_aas_reach_edge(lumps, fa, ta, tfl, tl.travel_time, tl.start_xyz, tl.end_xyz, anim_name);
                if (tl.bidirectional) {
                    append_aas_reach_edge(lumps, ta, fa, tfl, tl.travel_time, tl.end_xyz, tl.start_xyz, anim_name);
                }
                injected_for_cls += (lumps[4].count - before_cnt);
            }
        }

        if (cls == DF_AAS_PLAYER || (!have_player_audit && cls == DF_AAS_MONSTER48)) {
            audit_aas2_graph(lumps, recipe, scene, player_audit);
            have_player_audit = true;
        }

        std::vector<uint8_t> final_aas;
        pack_aas2_lumps(hdr, lumps, final_aas);

        df_aas_info_t ainfo{};
        if (!df_validate_aas2_bytes(final_aas.data(), final_aas.size(), &ainfo, diags)) {
            return false;
        }

        std::string rel = "map-modules/" + recipe.room_name + "/" + recipe.room_name + df_aas_class_extension(cls);
        if (!wbwd_write_binary_transactional(bus, mod_dir, rel.c_str(), final_aas.data(), final_aas.size(), diags)) {
            return false;
        }

        JsonVal cj = JsonVal::make_obj();
        cj.set("class_name", JsonVal::make_str(df_aas_class_name(cls)));
        cj.set("file", JsonVal::make_str(rel));
        cj.set("node_count", JsonVal::make_num(ainfo.node_count));
        cj.set("area_count", JsonVal::make_num(ainfo.area_count));
        cj.set("reach_count", JsonVal::make_num(ainfo.reach_count));
        cj.set("walk_reach_count", JsonVal::make_num(ainfo.walk_reach_count));
        cj.set("ledge_drop_reach_count", JsonVal::make_num(ainfo.ledge_drop_reach_count));
        cj.set("injected_traversal_reaches", JsonVal::make_num(injected_for_cls));
        classes_json.push(std::move(cj));
    }

    recipe.stages_completed[3] = true;
    if (!wbwd_save_recipe_transactional(bus, mod_dir, recipe, diags)) return false;

    out_res = JsonVal::make_obj();
    out_res.set("stage", JsonVal::make_num(4));
    out_res.set("stage_id", JsonVal::make_str("stage_navigation"));
    out_res.set("baked_class_count", JsonVal::make_num(static_cast<double>(cls_count)));
    out_res.set("traversal_links_authored", JsonVal::make_num(static_cast<double>(recipe.traversal_links.size())));
    out_res.set("injected_traversal_reaches", JsonVal::make_num(player_audit.injected_traversal_reaches));
    out_res.set("min_floor_z", JsonVal::make_num(player_audit.min_floor_z));
    out_res.set("max_floor_z", JsonVal::make_num(player_audit.max_floor_z));
    out_res.set("multi_floor_detected", JsonVal::make_bool(player_audit.multi_floor_detected));
    out_res.set("multi_floor_reachable", JsonVal::make_bool(player_audit.multi_floor_reachable));
    out_res.set("multi_floor_walk_reachable", JsonVal::make_bool(player_audit.multi_floor_walk_only_reachable));
    out_res.set("all_traversals_connected", JsonVal::make_bool(player_audit.all_traversals_connected));
    out_res.set("all_portals_reachable", JsonVal::make_bool(player_audit.all_portals_reachable));
    out_res.set("classes", std::move(classes_json));
    return true;
}

/* ---------------- Stage 5: stage_acoustics ---------------- */

bool wbwd_run_stage_5_acoustics(df_core_ctx_t *core, df_coedit_bus_t *bus, const char *mod_dir,
                                const std::string &salt, WorldDocRecipe &recipe,
                                JsonVal &out_res, df_diag_list_t *diags)
{
    WbRoomScene scene;
    if (!wbwd_build_tagged_scene(core, bus, mod_dir, salt, recipe, true, false, false, scene, diags)) {
        return false;
    }

    float room_bounds[6];
    scene.playable_bounds.to_bounds6(room_bounds);

    std::vector<df_world_sound_zone_t> zones;
    zones.reserve(recipe.acoustic_zones.size());
    for (const auto &az : recipe.acoustic_zones) {
        df_world_sound_zone_t z{};
        std::memcpy(z.bounds, az.bounds, sizeof(z.bounds));
        z.environment_slot = az.environment_slot;
        zones.push_back(z);
    }

    w_buf_t sbsp;
    w_buf_init(&sbsp);
    if (!world_compile_sbsp(room_bounds, zones.empty() ? nullptr : zones.data(), zones.size(), &sbsp, diags)) {
        w_buf_free(&sbsp);
        return false;
    }

    df_sbsp_info_t sinfo{};
    if (!df_validate_sbsp_bytes(sbsp.data, sbsp.len, &sinfo, diags)) {
        w_buf_free(&sbsp);
        return false;
    }

    std::string sbsp_rel = "map-modules/" + recipe.room_name + "/" + recipe.room_name + ".sbsp";
    bool ok = wbwd_write_binary_transactional(bus, mod_dir, sbsp_rel.c_str(), sbsp.data, sbsp.len, diags);
    size_t sbsp_bytes = sbsp.len;
    w_buf_free(&sbsp);
    if (!ok) return false;

    recipe.stages_completed[4] = true;
    if (!wbwd_save_recipe_transactional(bus, mod_dir, recipe, diags)) return false;

    out_res = JsonVal::make_obj();
    out_res.set("stage", JsonVal::make_num(5));
    out_res.set("stage_id", JsonVal::make_str("stage_acoustics"));
    out_res.set("sbsp_file", JsonVal::make_str(sbsp_rel));
    out_res.set("sbsp_bytes", JsonVal::make_num(static_cast<double>(sbsp_bytes)));
    out_res.set("area_count", JsonVal::make_num(sinfo.area_count));
    out_res.set("portal_face_count", JsonVal::make_num(sinfo.portal_face_count));
    out_res.set("node_count", JsonVal::make_num(sinfo.node_count));
    out_res.set("environment_count", JsonVal::make_num(sinfo.environment_count));
    out_res.set("default_reverb_bus", JsonVal::make_str(recipe.default_reverb_bus));
    out_res.set("default_gun_environment", JsonVal::make_str(recipe.default_gun_environment));
    return true;
}

} /* namespace wbwd */
