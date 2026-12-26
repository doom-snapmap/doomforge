/* wbhud_visor_hud.cpp -- WYSIWYG 16:9 / 16:10 / 21:9 Praetor 3D Visor HUD & Reticle Pipeline.
 * Implements:
 *  - 9-anchor responsive safe-zone positioning (top_left..bottom_right)
 *  - 4-Corner hud.quad Praetor 3D Visor-Tilt Perspective & Barrel-Curvature Solver
 *  - Convexity, viewport off-screen clipping, and pairwise SAT polygon overlap oracle
 *  - 5-Mode Telemetry State Scrubber (combat_nominal, low_health_critical, glory_kill_ready,
 *    chainsaw_low_fuel, coop_teammate_downed)
 *  - Rule-46 cook_hud -> player/huds/<name>.decl (3-way CST merged + transactional undo),
 *    co-op client-safe scripts/hud_<name>.lua (api = 1), and BSW v23 movies/<name>_hud.bswf + .bimage.
 * Owned by Phase 4 Lane 3 (p4-wb-hud-bswfc). Pure 7-bit ASCII.
 */
#ifndef _CRT_SECURE_NO_WARNINGS
#define _CRT_SECURE_NO_WARNINGS
#endif
#ifndef WIN32_LEAN_AND_MEAN
#define WIN32_LEAN_AND_MEAN
#endif
#ifndef NOMINMAX
#define NOMINMAX
#endif

#include <windows.h>
#include "wbhud_internal.h"

#include <algorithm>
#include <cmath>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <map>

namespace wbhud {

namespace {

constexpr double kPi = 3.14159265358979323846;
constexpr double kDegToRad = kPi / 180.0;

struct Pt2 {
    double x = 0.0;
    double y = 0.0;
};

struct AnchorSpec {
    const char *name;
    double px; /* 0.0 = left, 0.5 = center, 1.0 = right */
    double py; /* 0.0 = top,  0.5 = middle, 1.0 = bottom */
    double auto_yaw_sign;   /* +1 left tilts right toward eye, -1 right tilts left toward eye */
    double auto_pitch_sign; /* -1 top pitches down toward eye, +1 bottom pitches up toward eye */
};

static const AnchorSpec kAnchors[9] = {
    { "top_left",      0.0, 0.0, +1.0, -1.0 },
    { "top_center",    0.5, 0.0,  0.0, -1.0 },
    { "top_right",     1.0, 0.0, -1.0, -1.0 },
    { "center_left",   0.0, 0.5, +1.0,  0.0 },
    { "center",        0.5, 0.5,  0.0,  0.0 },
    { "center_right",  1.0, 0.5, -1.0,  0.0 },
    { "bottom_left",   0.0, 1.0, +1.0, +1.0 },
    { "bottom_center", 0.5, 1.0,  0.0, +1.0 },
    { "bottom_right",  1.0, 1.0, -1.0, +1.0 }
};

const AnchorSpec &find_anchor(const std::string &name)
{
    for (const auto &a : kAnchors) {
        if (_stricmp(name.c_str(), a.name) == 0) return a;
    }
    return kAnchors[4]; /* default "center" */
}

struct AspectPreset {
    const char *id;
    int width;
    int height;
};

static const AspectPreset kAspects[3] = {
    { "16:9",  1920, 1080 },
    { "16:10", 1920, 1200 },
    { "21:9",  2560, 1080 }
};

struct TelemetrySnapshot {
    const char *mode_id;
    int health;
    int max_health;
    int armor;
    int max_armor;
    int clip_ammo;
    int reserve_ammo;
    int chainsaw_fuel;
    bool glory_kill_target;
    bool coop_peer_downed;
    double coop_revive_sec;
    int accent_rgba[4];
    int alert_rgba[4];
    const char *banner_text;
};

static const TelemetrySnapshot kTelemetryModes[5] = {
    { "combat_nominal",       100, 100, 75, 100, 24, 120, 3, false, false, 0.0,
      {  64, 224, 255, 235 }, {  80, 245, 160, 220 }, "SYSTEMS NOMINAL" },
    { "low_health_critical",   14, 100,  0, 100,  5,  24, 1, false, false, 0.0,
      { 255,  56,  48, 245 }, { 255,  40,  40, 250 }, "CRITICAL SUIT INTEGRITY" },
    { "glory_kill_ready",      55, 100, 30, 100, 12,  60, 2, true,  false, 0.0,
      { 255, 196,  48, 245 }, { 255, 215,  64, 250 }, "STAGGER TARGET // GLORY KILL" },
    { "chainsaw_low_fuel",     80, 100, 40, 100, 18,  90, 0, false, false, 0.0,
      { 255, 140,  36, 240 }, { 255, 120,  24, 245 }, "NO FUEL // FIND FUEL CANISTER" },
    { "coop_teammate_downed",  90, 100, 60, 100, 20, 100, 2, false, true,  8.5,
      {  96, 190, 255, 240 }, { 255,  88,  64, 250 }, "ALLY DOWNED // REVIVE 8.5S" }
};

const TelemetrySnapshot &find_telemetry_mode(const std::string &mode)
{
    for (const auto &m : kTelemetryModes) {
        if (_stricmp(mode.c_str(), m.mode_id) == 0) return m;
    }
    return kTelemetryModes[0];
}

std::string normalize_reticle_style(const std::string &raw)
{
    if (_stricmp(raw.c_str(), "precision_dot") == 0 || _stricmp(raw.c_str(), "dot") == 0) return "precision_dot";
    if (_stricmp(raw.c_str(), "tactical_cross") == 0 || _stricmp(raw.c_str(), "cross") == 0) return "tactical_cross";
    if (_stricmp(raw.c_str(), "shotgun_circle") == 0 || _stricmp(raw.c_str(), "circle") == 0) return "shotgun_circle";
    if (_stricmp(raw.c_str(), "gauss_diamond") == 0 || _stricmp(raw.c_str(), "diamond") == 0) return "gauss_diamond";
    if (_stricmp(raw.c_str(), "hidden") == 0 || _stricmp(raw.c_str(), "none") == 0) return "hidden";
    return "praetor_chevron";
}

JVal build_default_9anchor_widgets()
{
    struct DefW {
        const char *id;
        const char *label;
        const char *anchor;
        const char *binding;
        double ox, oy, w, h;
        int layer;
        int rgba[4];
    };
    static const DefW kDefs[9] = {
        { "objective_tracker", "Mission Directive",     "top_left",      "objective",        10.0,  10.0, 276.0,  62.0, 0, {  54, 198, 242, 215 } },
        { "compass_strip",     "Visor Tactical Compass","top_center",    "compass",           0.0,   8.0, 420.0,  40.0, 0, {  72, 218, 255, 220 } },
        { "coop_roster",       "Squad & Wave Status",   "top_right",     "coop_status",     -10.0,  10.0, 268.0,  62.0, 0, {  88, 210, 255, 215 } },
        { "left_shield_arc",   "Praetor Left Rim",      "center_left",   "shield_pip",        8.0,   0.0,  68.0, 210.0, 0, {  48, 205, 235, 195 } },
        { "weapon_reticle",    "Combat Reticle",        "center",        "reticle",           0.0,   0.0,  76.0,  76.0, 1, { 110, 255, 185, 235 } },
        { "right_equip_arc",   "Praetor Right Rim",     "center_right",  "equipment_charge", -8.0,   0.0,  68.0, 210.0, 0, {  48, 205, 235, 195 } },
        { "vitals_cluster",    "Health & Praetor Armor","bottom_left",   "health_armor",     14.0, -12.0, 344.0,  92.0, 0, {  58, 232, 180, 230 } },
        { "tactical_banner",   "Telemetry Alert Strip", "bottom_center", "tactical_alert",    0.0, -14.0, 368.0,  52.0, 0, { 255, 184,  56, 225 } },
        { "ammo_fuel_cluster", "Ammo & Chainsaw Fuel",  "bottom_right",  "ammo_fuel",       -14.0, -12.0, 344.0,  92.0, 0, { 255, 162,  48, 230 } }
    };

    JVal arr = JVal::make_arr();
    for (const auto &d : kDefs) {
        JVal w = JVal::make_obj();
        w.set("id", JVal::make_cstr(d.id));
        w.set("label", JVal::make_cstr(d.label));
        w.set("anchor", JVal::make_cstr(d.anchor));
        w.set("binding", JVal::make_cstr(d.binding));
        w.set("offset_x", JVal::make_num(d.ox));
        w.set("offset_y", JVal::make_num(d.oy));
        w.set("w", JVal::make_num(d.w));
        w.set("h", JVal::make_num(d.h));
        w.set("layer", JVal::make_int(d.layer));
        w.set("visor_tilt", JVal::make_bool(std::strcmp(d.anchor, "center") != 0));
        JVal col = JVal::make_arr();
        for (int c = 0; c < 4; ++c) col.push(JVal::make_int(d.rgba[c]));
        w.set("color", std::move(col));
        arr.push(std::move(w));
    }
    return arr;
}

void populate_hud_recipe(const std::string &slug, const JVal &existing, const JVal &incoming, JVal &out)
{
    auto pick_str = [&](const char *k, const char *def_v) -> std::string {
        if (incoming.has(k) && incoming.get(k)->is_str()) return incoming.str_or(k, def_v);
        if (existing.has(k) && existing.get(k)->is_str()) return existing.str_or(k, def_v);
        return def_v ? std::string(def_v) : std::string();
    };
    auto pick_num = [&](const char *k, double def_v) -> double {
        if (incoming.has(k) && incoming.get(k)->is_num()) return incoming.num_or(k, def_v);
        if (existing.has(k) && existing.get(k)->is_num()) return existing.num_or(k, def_v);
        return def_v;
    };
    auto pick_bool = [&](const char *k, bool def_v) -> bool {
        if (incoming.has(k)) return incoming.bool_or(k, def_v);
        if (existing.has(k)) return existing.bool_or(k, def_v);
        return def_v;
    };

    out = JVal::make_obj();
    out.set("schema", JVal::make_cstr("doomforge.hud_recipe.v1"));
    out.set("name", JVal::make_str(slug));
    out.set("title", JVal::make_str(pick_str("title", "Praetor Tactical Visor HUD")));
    out.set("description", JVal::make_str(pick_str("description", "Curved 3D Praetor visor HUD with responsive 9-anchor safe zones.")));
    out.set("reticle_style", JVal::make_str(normalize_reticle_style(pick_str("reticle_style", "praetor_chevron"))));
    out.set("reticle_size", JVal::make_num(std::clamp(pick_num("reticle_size", 44.0), 8.0, 256.0)));
    out.set("reticle_material", JVal::make_str(pick_str("reticle_material", "")));
    out.set("font_name", JVal::make_str(pick_str("font_name", "tt_supermolot")));
    out.set("emit_player_hud_decl", JVal::make_bool(pick_bool("emit_player_hud_decl", true)));
    out.set("safe_margin_pct", JVal::make_num(std::clamp(pick_num("safe_margin_pct", 0.04), 0.0, 0.20)));
    out.set("ultrawide_clamp_16_9", JVal::make_bool(pick_bool("ultrawide_clamp_16_9", false)));
    out.set("visor_tilt_enabled", JVal::make_bool(pick_bool("visor_tilt_enabled", true)));
    out.set("visor_yaw_deg", JVal::make_num(std::clamp(pick_num("visor_yaw_deg", 11.5), -40.0, 40.0)));
    out.set("visor_pitch_deg", JVal::make_num(std::clamp(pick_num("visor_pitch_deg", 5.5), -30.0, 30.0)));
    out.set("visor_curvature", JVal::make_num(std::clamp(pick_num("visor_curvature", 0.055), 0.0, 0.30)));
    out.set("visor_fov_deg", JVal::make_num(std::clamp(pick_num("visor_fov_deg", 74.0), 35.0, 120.0)));
    out.set("telemetry_mode", JVal::make_str(find_telemetry_mode(pick_str("telemetry_mode", "combat_nominal")).mode_id));

    const JVal *w_in = incoming.get("widgets");
    const JVal *w_ex = existing.get("widgets");
    if (w_in && w_in->is_arr() && !w_in->arr.empty()) {
        out.set("widgets", *w_in);
    } else if (w_ex && w_ex->is_arr() && !w_ex->arr.empty()) {
        out.set("widgets", *w_ex);
    } else {
        out.set("widgets", build_default_9anchor_widgets());
    }
}

/* 2D cross product (B - A) x (C - B). In Y-down screen coords, clockwise perimeter C0->C1->C2->C3 has cross > 0. */
double cross_2d(Pt2 a, Pt2 b, Pt2 c)
{
    return (b.x - a.x) * (c.y - b.y) - (b.y - a.y) * (c.x - b.x);
}

bool quad_is_strictly_convex_cw(const Pt2 q[4], double &out_area)
{
    double c0 = cross_2d(q[0], q[1], q[2]);
    double c1 = cross_2d(q[1], q[2], q[3]);
    double c2 = cross_2d(q[2], q[3], q[0]);
    double c3 = cross_2d(q[3], q[0], q[1]);

    double shoelace = 0.0;
    for (int i = 0; i < 4; ++i) {
        int j = (i + 1) & 3;
        shoelace += q[i].x * q[j].y - q[j].x * q[i].y;
    }
    out_area = 0.5 * std::fabs(shoelace);
    return (c0 > 1e-3 && c1 > 1e-3 && c2 > 1e-3 && c3 > 1e-3 && out_area > 1.0);
}

/* Separating Axis Theorem (SAT) intersection test for two convex 4-corner quads */
bool convex_quads_overlap(const Pt2 a[4], const Pt2 b[4])
{
    const Pt2 *polys[2] = { a, b };
    for (int p = 0; p < 2; ++p) {
        const Pt2 *poly = polys[p];
        for (int i = 0; i < 4; ++i) {
            int j = (i + 1) & 3;
            double ex = poly[j].x - poly[i].x;
            double ey = poly[j].y - poly[i].y;
            double nx = -ey;
            double ny = ex;
            double nlen = std::sqrt(nx * nx + ny * ny);
            if (nlen < 1e-8) continue;
            nx /= nlen;
            ny /= nlen;

            double min_a = 1e18, max_a = -1e18;
            double min_b = 1e18, max_b = -1e18;
            for (int k = 0; k < 4; ++k) {
                double da = a[k].x * nx + a[k].y * ny;
                double db = b[k].x * nx + b[k].y * ny;
                if (da < min_a) min_a = da;
                if (da > max_a) max_a = da;
                if (db < min_b) min_b = db;
                if (db > max_b) max_b = db;
            }
            /* 0.5 px touch tolerance */
            if (max_a <= min_b + 0.5 || max_b <= min_a + 0.5) {
                return false;
            }
        }
    }
    return true;
}

/* Project a 2D widget box through the Praetor 3D Helmet-Visor Tilt & Barrel Curvature Solver
 * onto exact 4-corner (x0,y0)..(x3,y3) hud.quad coordinates! */
void solve_praetor_visor_quad(double x0, double y0, double x1, double y1,
                              double vp_w, double vp_h,
                              double yaw_deg, double pitch_deg, double roll_deg,
                              double depth_z, double curvature_k, double fov_deg,
                              Pt2 out_q[4])
{
    const double cx = 0.5 * (x0 + x1);
    const double cy = 0.5 * (y0 + y1);
    const double hw = 0.5 * (x1 - x0);
    const double hh = 0.5 * (y1 - y0);

    const double local_pts[4][2] = {
        { -hw, -hh }, /* C0: top-left */
        { +hw, -hh }, /* C1: top-right */
        { +hw, +hh }, /* C2: bottom-right */
        { -hw, +hh }  /* C3: bottom-left */
    };

    const double yaw = yaw_deg * kDegToRad;
    const double pitch = pitch_deg * kDegToRad;
    const double roll = roll_deg * kDegToRad;

    const double cyaw = std::cos(yaw), syaw = std::sin(yaw);
    const double cp = std::cos(pitch), sp = std::sin(pitch);
    const double cr = std::cos(roll),  sr = std::sin(roll);

    const double focal = std::max(240.0, (0.5 * vp_h) / std::tan(0.5 * fov_deg * kDegToRad));
    const double vcx = 0.5 * vp_w;
    const double vcy = 0.5 * vp_h;
    const double half_vw = std::max(1.0, 0.5 * vp_w);
    const double half_vh = std::max(1.0, 0.5 * vp_h);

    for (int i = 0; i < 4; ++i) {
        /* 1. Local roll in widget plane */
        double lx = local_pts[i][0] * cr - local_pts[i][1] * sr;
        double ly = local_pts[i][0] * sr + local_pts[i][1] * cr;
        double lz = 0.0;

        /* 2. Pitch around widget horizontal X axis (screen Y-down, Z into screen > 0) */
        double py = ly * cp - lz * sp;
        double pz = ly * sp + lz * cp;

        /* 3. Yaw around widget vertical Y axis (+yaw tilts left edge closer, right edge deeper) */
        double rx = lx * cyaw + pz * syaw;
        double rz = -lx * syaw + pz * cyaw;

        /* 4. Perspective projection onto visor plane */
        double denom = std::max(0.30 * focal, focal + rz + depth_z);
        double persp = focal / denom;
        double sx = cx + rx * persp;
        double sy = cy + py * persp;

        /* 5. Praetor spherical/cylindrical helmet-visor barrel curvature inward pull */
        if (curvature_k > 1e-6) {
            double nx = (sx - vcx) / half_vw;
            double ny = (sy - vcy) / half_vh;
            double r2 = nx * nx + ny * ny;
            double warped_nx = nx * (1.0 - curvature_k * 0.16 * r2);
            double warped_ny = ny * (1.0 - curvature_k * 0.32 * (nx * nx));
            sx = vcx + warped_nx * half_vw;
            sy = vcy + warped_ny * half_vh;
        }

        out_q[i].x = sx;
        out_q[i].y = sy;
    }
}

void resolve_widget_telemetry(const std::string &binding, const JVal &w_obj,
                              const TelemetrySnapshot &tm,
                              int out_rgba[4], std::string &out_text, bool &out_visible, double &out_pulse_hz)
{
    out_rgba[0] = tm.accent_rgba[0];
    out_rgba[1] = tm.accent_rgba[1];
    out_rgba[2] = tm.accent_rgba[2];
    out_rgba[3] = tm.accent_rgba[3];

    const JVal *col = w_obj.get("color");
    if (col && col->is_arr() && col->arr.size() >= 3u) {
        out_rgba[0] = static_cast<int>(std::clamp<int64_t>(static_cast<int64_t>(col->arr[0].num), 0, 255));
        out_rgba[1] = static_cast<int>(std::clamp<int64_t>(static_cast<int64_t>(col->arr[1].num), 0, 255));
        out_rgba[2] = static_cast<int>(std::clamp<int64_t>(static_cast<int64_t>(col->arr[2].num), 0, 255));
        out_rgba[3] = (col->arr.size() >= 4u)
            ? static_cast<int>(std::clamp<int64_t>(static_cast<int64_t>(col->arr[3].num), 0, 255))
            : 230;
    }

    out_visible = w_obj.bool_or("visible", true);
    out_pulse_hz = 0.0;
    char buf[128];

    if (_stricmp(binding.c_str(), "health_armor") == 0) {
        std::snprintf(buf, sizeof(buf), "HP %3d  //  ARMOR %3d", tm.health, tm.armor);
        out_text = buf;
        if (tm.health <= 25) {
            std::memcpy(out_rgba, tm.alert_rgba, sizeof(int) * 4);
            out_pulse_hz = 3.5;
        }
    } else if (_stricmp(binding.c_str(), "ammo_fuel") == 0) {
        std::snprintf(buf, sizeof(buf), "AMMO %2d / %3d  [FUEL %d]", tm.clip_ammo, tm.reserve_ammo, tm.chainsaw_fuel);
        out_text = buf;
        if (tm.chainsaw_fuel == 0) {
            std::memcpy(out_rgba, tm.alert_rgba, sizeof(int) * 4);
            out_pulse_hz = 2.0;
        }
    } else if (_stricmp(binding.c_str(), "tactical_alert") == 0) {
        out_text = tm.banner_text;
        bool is_alert = (std::strcmp(tm.mode_id, "combat_nominal") != 0);
        if (is_alert) {
            std::memcpy(out_rgba, tm.alert_rgba, sizeof(int) * 4);
            out_pulse_hz = 2.5;
        }
    } else if (_stricmp(binding.c_str(), "coop_status") == 0) {
        if (tm.coop_peer_downed) {
            std::snprintf(buf, sizeof(buf), "PEER-2 DOWN (%.1fS)", tm.coop_revive_sec);
            std::memcpy(out_rgba, tm.alert_rgba, sizeof(int) * 4);
            out_pulse_hz = 4.0;
        } else {
            std::snprintf(buf, sizeof(buf), "CO-OP SQUAD: 2 ONLINE");
        }
        out_text = buf;
    } else if (_stricmp(binding.c_str(), "reticle") == 0) {
        out_text = tm.glory_kill_target ? "GLORY_LOCK" : "RETICLE";
        if (tm.glory_kill_target) {
            std::memcpy(out_rgba, tm.alert_rgba, sizeof(int) * 4);
            out_pulse_hz = 3.0;
        }
    } else if (_stricmp(binding.c_str(), "compass") == 0) {
        out_text = "NW  330  |  N  000  |  NE  030";
    } else if (_stricmp(binding.c_str(), "objective") == 0) {
        out_text = "SECURE LAZARUS TERMINAL";
    } else {
        out_text = w_obj.str_or("label", "HUD WIDGET");
    }
}

struct EvaluatedWidget {
    std::string id;
    std::string label;
    std::string anchor;
    std::string binding;
    std::string kind;
    std::string material;
    std::string font;
    double box_x = 0.0;
    double box_y = 0.0;
    double box_w = 160.0;
    double box_h = 48.0;
    int layer = 0;
    bool visible = true;
    bool is_convex = true;
    bool in_bounds = true;
    double out_of_bounds_px = 0.0;
    double area_px2 = 0.0;
    double pulse_hz = 0.0;
    int rgba[4] = { 64, 220, 255, 230 };
    std::string display_text;
    Pt2 quad[4]{};
};

JVal evaluate_aspect_layout(const JVal &recipe, const AspectPreset &asp,
                            const TelemetrySnapshot &tm,
                            std::vector<EvaluatedWidget> *out_raw_widgets,
                            int &io_total_hazards)
{
    const double vp_w = static_cast<double>(asp.width);
    const double vp_h = static_cast<double>(asp.height);
    const double ui_scale = std::min(vp_w / 1920.0, vp_h / 1080.0);
    const double safe_pct = std::clamp(recipe.num_or("safe_margin_pct", 0.04), 0.0, 0.20);
    const bool clamp_16_9 = recipe.bool_or("ultrawide_clamp_16_9", false);

    double frame_x0 = 0.0;
    double frame_x1 = vp_w;
    if (clamp_16_9 && vp_w > vp_h * (16.0 / 9.0) + 1.0) {
        double w16 = vp_h * (16.0 / 9.0);
        frame_x0 = 0.5 * (vp_w - w16);
        frame_x1 = vp_w - frame_x0;
    }
    const double safe_x0 = frame_x0 + (frame_x1 - frame_x0) * safe_pct;
    const double safe_x1 = frame_x1 - (frame_x1 - frame_x0) * safe_pct;
    const double safe_y0 = vp_h * safe_pct;
    const double safe_y1 = vp_h * (1.0 - safe_pct);

    const bool tilt_on = recipe.bool_or("visor_tilt_enabled", true);
    const double base_yaw = recipe.num_or("visor_yaw_deg", 11.5);
    const double base_pitch = recipe.num_or("visor_pitch_deg", 5.5);
    const double curvature = tilt_on ? recipe.num_or("visor_curvature", 0.055) : 0.0;
    const double fov_deg = recipe.num_or("visor_fov_deg", 74.0);

    const JVal *widgets_v = recipe.get("widgets");
    std::vector<EvaluatedWidget> evals;
    JVal hazards = JVal::make_arr();
    int offscreen_cnt = 0;
    int overlap_cnt = 0;
    int non_convex_cnt = 0;

    if (widgets_v && widgets_v->is_arr()) {
        evals.reserve(widgets_v->arr.size());
        for (size_t wi = 0; wi < widgets_v->arr.size(); ++wi) {
            const JVal &w = widgets_v->arr[wi];
            if (!w.is_obj()) continue;

            EvaluatedWidget ew;
            ew.id = sanitize_slug(w.str_or("id", ("widget_" + std::to_string(wi)).c_str()), "widget");
            ew.label = w.str_or("label", ew.id.c_str());
            const AnchorSpec &anc = find_anchor(w.str_or("anchor", "center"));
            ew.anchor = anc.name;
            ew.binding = w.str_or("binding", "custom");
            ew.kind = w.str_or("kind", "quad");
            ew.material = w.str_or("material", "");
            ew.font = w.str_or("font", "");
            ew.layer = static_cast<int>(w.int_or("layer", 0));

            resolve_widget_telemetry(ew.binding, w, tm, ew.rgba, ew.display_text, ew.visible, ew.pulse_hz);

            const double ww = std::max(4.0, w.num_or("w", 160.0)) * ui_scale;
            const double wh = std::max(4.0, w.num_or("h", 48.0)) * ui_scale;
            const double ox = w.num_or("offset_x", 0.0) * ui_scale;
            const double oy = w.num_or("offset_y", 0.0) * ui_scale;

            double ax = (anc.px <= 0.01) ? safe_x0 : ((anc.px >= 0.99) ? safe_x1 : (0.5 * vp_w));
            double ay = (anc.py <= 0.01) ? safe_y0 : ((anc.py >= 0.99) ? safe_y1 : (0.5 * vp_h));

            double rx0 = ax + ox - anc.px * ww;
            double ry0 = ay + oy - anc.py * wh;
            double rx1 = rx0 + ww;
            double ry1 = ry0 + wh;
            ew.box_x = rx0;
            ew.box_y = ry0;
            ew.box_w = ww;
            ew.box_h = wh;

            bool w_tilt = tilt_on && w.bool_or("visor_tilt", anc.px != 0.5 || anc.py != 0.5);
            double yaw_deg = w.has("tilt_yaw_deg")
                ? w.num_or("tilt_yaw_deg", 0.0)
                : (w_tilt ? (anc.auto_yaw_sign * base_yaw) : 0.0);
            double pitch_deg = w.has("tilt_pitch_deg")
                ? w.num_or("tilt_pitch_deg", 0.0)
                : (w_tilt ? (anc.auto_pitch_sign * base_pitch) : 0.0);
            double roll_deg = w.num_or("tilt_roll_deg", 0.0);
            double depth_z = w.num_or("depth_z", 0.0);

            solve_praetor_visor_quad(rx0, ry0, rx1, ry1, vp_w, vp_h,
                                     yaw_deg, pitch_deg, roll_deg, depth_z,
                                     w_tilt ? curvature : 0.0, fov_deg, ew.quad);

            ew.is_convex = quad_is_strictly_convex_cw(ew.quad, ew.area_px2);
            if (!ew.is_convex) {
                non_convex_cnt++;
                JVal hz = JVal::make_obj();
                hz.set("kind", JVal::make_cstr("non_convex_quad"));
                hz.set("aspect", JVal::make_cstr(asp.id));
                hz.set("widget_id", JVal::make_str(ew.id));
                hazards.push(std::move(hz));
            }

            double max_over = 0.0;
            for (int c = 0; c < 4; ++c) {
                if (ew.quad[c].x < 0.0) max_over = std::max(max_over, -ew.quad[c].x);
                if (ew.quad[c].x > vp_w) max_over = std::max(max_over, ew.quad[c].x - vp_w);
                if (ew.quad[c].y < 0.0) max_over = std::max(max_over, -ew.quad[c].y);
                if (ew.quad[c].y > vp_h) max_over = std::max(max_over, ew.quad[c].y - vp_h);
            }
            ew.out_of_bounds_px = max_over;
            ew.in_bounds = (max_over <= 1e-4);
            if (!ew.in_bounds) {
                offscreen_cnt++;
                JVal hz = JVal::make_obj();
                hz.set("kind", JVal::make_cstr("offscreen_clipping"));
                hz.set("aspect", JVal::make_cstr(asp.id));
                hz.set("widget_id", JVal::make_str(ew.id));
                hz.set("overflow_px", JVal::make_num(max_over));
                hazards.push(std::move(hz));
            }

            evals.push_back(std::move(ew));
        }
    }

    /* Pairwise SAT overlap check across visible widgets on the same z-layer */
    for (size_t i = 0; i < evals.size(); ++i) {
        if (!evals[i].visible) continue;
        for (size_t j = i + 1u; j < evals.size(); ++j) {
            if (!evals[j].visible || evals[i].layer != evals[j].layer) continue;
            if (convex_quads_overlap(evals[i].quad, evals[j].quad)) {
                overlap_cnt++;
                JVal hz = JVal::make_obj();
                hz.set("kind", JVal::make_cstr("widget_overlap"));
                hz.set("aspect", JVal::make_cstr(asp.id));
                hz.set("widget_a", JVal::make_str(evals[i].id));
                hz.set("widget_b", JVal::make_str(evals[j].id));
                hazards.push(std::move(hz));
            }
        }
    }

    io_total_hazards += offscreen_cnt + overlap_cnt + non_convex_cnt;

    JVal w_arr = JVal::make_arr();
    for (const auto &ew : evals) {
        JVal wj = JVal::make_obj();
        wj.set("id", JVal::make_str(ew.id));
        wj.set("label", JVal::make_str(ew.label));
        wj.set("anchor", JVal::make_str(ew.anchor));
        wj.set("binding", JVal::make_str(ew.binding));
        wj.set("kind", JVal::make_str(ew.kind));
        wj.set("material", JVal::make_str(ew.material));
        wj.set("font", JVal::make_str(ew.font));
        wj.set("layer", JVal::make_int(ew.layer));
        wj.set("visible", JVal::make_bool(ew.visible));
        wj.set("display_text", JVal::make_str(ew.display_text));
        wj.set("pulse_hz", JVal::make_num(ew.pulse_hz));
        wj.set("is_convex", JVal::make_bool(ew.is_convex));
        wj.set("area_px2", JVal::make_num(ew.area_px2));
        wj.set("in_bounds", JVal::make_bool(ew.in_bounds));
        wj.set("out_of_bounds_px", JVal::make_num(ew.out_of_bounds_px));

        JVal rgba_j = JVal::make_arr();
        for (int c = 0; c < 4; ++c) rgba_j.push(JVal::make_int(ew.rgba[c]));
        wj.set("rgba", std::move(rgba_j));

        static const double kUvs[4][2] = { {0.0, 0.0}, {1.0, 0.0}, {1.0, 1.0}, {0.0, 1.0} };
        JVal q_px = JVal::make_arr();
        JVal q_nm = JVal::make_arr();
        JVal q_uv = JVal::make_arr();
        for (int c = 0; c < 4; ++c) {
            JVal p = JVal::make_arr();
            p.push(JVal::make_num(ew.quad[c].x));
            p.push(JVal::make_num(ew.quad[c].y));
            q_px.push(std::move(p));

            JVal np = JVal::make_arr();
            np.push(JVal::make_num(ew.quad[c].x / vp_w));
            np.push(JVal::make_num(ew.quad[c].y / vp_h));
            q_nm.push(std::move(np));

            JVal uvp = JVal::make_arr();
            uvp.push(JVal::make_num(ew.quad[c].x));
            uvp.push(JVal::make_num(ew.quad[c].y));
            uvp.push(JVal::make_num(kUvs[c][0]));
            uvp.push(JVal::make_num(kUvs[c][1]));
            q_uv.push(std::move(uvp));
        }
        wj.set("quad_px", std::move(q_px));
        wj.set("quad_norm", std::move(q_nm));
        wj.set("hud_quad", std::move(q_uv));
        w_arr.push(std::move(wj));
    }

    if (out_raw_widgets) *out_raw_widgets = std::move(evals);

    JVal out = JVal::make_obj();
    out.set("aspect", JVal::make_cstr(asp.id));
    out.set("width", JVal::make_int(asp.width));
    out.set("height", JVal::make_int(asp.height));
    out.set("safe_x0", JVal::make_num(safe_x0));
    out.set("safe_y0", JVal::make_num(safe_y0));
    out.set("safe_x1", JVal::make_num(safe_x1));
    out.set("safe_y1", JVal::make_num(safe_y1));
    out.set("all_in_bounds", JVal::make_bool(offscreen_cnt == 0));
    out.set("all_convex", JVal::make_bool(non_convex_cnt == 0));
    out.set("has_overlaps", JVal::make_bool(overlap_cnt > 0));
    out.set("offscreen_count", JVal::make_int(offscreen_cnt));
    out.set("overlap_count", JVal::make_int(overlap_cnt));
    out.set("hazard_count", JVal::make_int(offscreen_cnt + overlap_cnt + non_convex_cnt));
    out.set("hazards", std::move(hazards));
    out.set("widgets", std::move(w_arr));
    return out;
}

JVal build_hud_bswf_ui_json(const JVal &recipe, const std::vector<EvaluatedWidget> &widgets_16_9)
{
    JVal root = JVal::make_obj();
    root.set("format", JVal::make_cstr("doom2016_bsw_v23"));
    root.set("frame_width", JVal::make_num(1920.0));
    root.set("frame_height", JVal::make_num(1080.0));
    root.set("frame_rate", JVal::make_num(60.0));

    /* 1. 16x16 Praetor visor emblem bitmap so companion FMT_DXT5 .bimage has crisp emblem texels */
    JVal imgs = JVal::make_arr();
    {
        JVal im = JVal::make_obj();
        im.set("id", JVal::make_int(1));
        im.set("material", JVal::make_cstr("."));
        im.set("width", JVal::make_int(16));
        im.set("height", JVal::make_int(16));
        JVal px = JVal::make_arr();
        for (int y = 0; y < 16; ++y) {
            for (int x = 0; x < 16; ++x) {
                bool border = (x == 0 || x == 15 || y == 0 || y == 15);
                bool cross = (std::abs(x - 8) <= 1 || std::abs(y - 8) <= 1);
                px.push(JVal::make_int(border ? 80 : (cross ? 255 : 40)));
                px.push(JVal::make_int(border ? 230 : (cross ? 200 : 140)));
                px.push(JVal::make_int(255));
                px.push(JVal::make_int(235));
            }
        }
        im.set("pixels_rgba", std::move(px));
        imgs.push(std::move(im));
    }
    root.set("images", std::move(imgs));

    /* 2. Vector polygons for every Praetor 4-corner visor widget + custom weapon reticle */
    JVal shapes = JVal::make_arr();
    JVal cmds = JVal::make_arr();
    int next_char_id = 2;
    int next_depth = 1;

    for (const auto &ew : widgets_16_9) {
        if (!ew.visible) continue;
        int cid = next_char_id++;
        JVal sh = JVal::make_obj();
        sh.set("id", JVal::make_int(cid));

        JVal polys = JVal::make_arr();
        if (_stricmp(ew.binding.c_str(), "reticle") == 0) {
            std::string style = recipe.str_or("reticle_style", "praetor_chevron");
            if (style != "hidden") {
                double rsz = std::clamp(recipe.num_or("reticle_size", 44.0), 12.0, 160.0) * 0.5;
                const double cx = 960.0, cy = 540.0;
                auto push_box = [&](double x0, double y0, double x1, double y1) {
                    JVal po = JVal::make_obj();
                    JVal pts = JVal::make_arr();
                    auto pt = [](double px, double py) {
                        JVal a = JVal::make_arr();
                        a.push(JVal::make_num(px));
                        a.push(JVal::make_num(py));
                        return a;
                    };
                    pts.push(pt(x0, y0));
                    pts.push(pt(x1, y0));
                    pts.push(pt(x1, y1));
                    pts.push(pt(x0, y1));
                    po.set("points", std::move(pts));
                    JVal col = JVal::make_arr();
                    for (int c = 0; c < 4; ++c) col.push(JVal::make_int(ew.rgba[c]));
                    po.set("color", std::move(col));
                    polys.push(std::move(po));
                };
                if (style == "precision_dot") {
                    push_box(cx - 4.0, cy - 4.0, cx + 4.0, cy + 4.0);
                } else if (style == "tactical_cross") {
                    push_box(cx - rsz, cy - 2.0, cx - 6.0, cy + 2.0);
                    push_box(cx + 6.0, cy - 2.0, cx + rsz, cy + 2.0);
                    push_box(cx - 2.0, cy - rsz, cx + 2.0, cy - 6.0);
                    push_box(cx - 2.0, cy + 6.0, cx + 2.0, cy + rsz);
                } else {
                    /* praetor_chevron / circle / diamond */
                    JVal po = JVal::make_obj();
                    JVal pts = JVal::make_arr();
                    auto pt = [](double px, double py) {
                        JVal a = JVal::make_arr();
                        a.push(JVal::make_num(px));
                        a.push(JVal::make_num(py));
                        return a;
                    };
                    pts.push(pt(cx, cy - rsz));
                    pts.push(pt(cx + rsz, cy));
                    pts.push(pt(cx, cy + rsz));
                    pts.push(pt(cx - rsz, cy));
                    po.set("points", std::move(pts));
                    JVal col = JVal::make_arr();
                    for (int c = 0; c < 4; ++c) col.push(JVal::make_int(ew.rgba[c]));
                    po.set("color", std::move(col));
                    polys.push(std::move(po));
                }
            }
        } else {
            JVal po = JVal::make_obj();
            JVal pts = JVal::make_arr();
            for (int c = 0; c < 4; ++c) {
                JVal pt = JVal::make_arr();
                pt.push(JVal::make_num(ew.quad[c].x));
                pt.push(JVal::make_num(ew.quad[c].y));
                pts.push(std::move(pt));
            }
            po.set("points", std::move(pts));
            JVal col = JVal::make_arr();
            for (int c = 0; c < 4; ++c) col.push(JVal::make_int(ew.rgba[c]));
            po.set("color", std::move(col));
            polys.push(std::move(po));
        }

        if (polys.arr.empty()) continue;
        sh.set("polygons", std::move(polys));
        if (next_depth == 1) {
            JVal bqs = JVal::make_arr();
            JVal bq = JVal::make_obj();
            bq.set("bitmap_id", JVal::make_int(1));
            bq.set("x", JVal::make_num(ew.quad[0].x + 6.0));
            bq.set("y", JVal::make_num(ew.quad[0].y + 6.0));
            bq.set("w", JVal::make_num(20.0));
            bq.set("h", JVal::make_num(20.0));
            bqs.push(std::move(bq));
            sh.set("bitmap_quads", std::move(bqs));
        }
        shapes.push(std::move(sh));

        JVal pc = JVal::make_obj();
        pc.set("tag", JVal::make_int(26));
        pc.set("depth", JVal::make_int(next_depth++));
        pc.set("character_id", JVal::make_int(cid));
        pc.set("name", JVal::make_str(ew.id));
        pc.set("x", JVal::make_num(0.0));
        pc.set("y", JVal::make_num(0.0));
        cmds.push(std::move(pc));
    }

    root.set("shapes", std::move(shapes));

    JVal ms = JVal::make_obj();
    ms.set("frame_count", JVal::make_int(1));
    ms.set("commands", std::move(cmds));
    root.set("main_sprite", std::move(ms));
    return root;
}

std::string map_binding_to_theme_slot(const std::string &binding)
{
    if (_stricmp(binding.c_str(), "ammo_fuel") == 0 || _stricmp(binding.c_str(), "weapon") == 0) return "weapon";
    if (_stricmp(binding.c_str(), "equipment_charge") == 0 || _stricmp(binding.c_str(), "shield_pip") == 0 ||
        _stricmp(binding.c_str(), "abilities") == 0) return "abilities";
    if (_stricmp(binding.c_str(), "objective") == 0 || _stricmp(binding.c_str(), "compass") == 0) return "objectives";
    if (_stricmp(binding.c_str(), "coop_status") == 0) return "match";
    if (_stricmp(binding.c_str(), "tactical_alert") == 0) return "comms";
    if (_stricmp(binding.c_str(), "reticle") == 0) return "crosshair";
    return "vitals";
}

std::string generate_hud_lua_script(const std::string &slug, const JVal &recipe,
                                    const std::vector<EvaluatedWidget> &widgets_16_9)
{
    std::string reticle = recipe.str_or("reticle_style", "praetor_chevron");
    std::string reticle_mat = escape_decl_str(recipe.str_or("reticle_material", ""));
    std::string theme_font = escape_decl_str(recipe.str_or("font_name", "tt_supermolot"));
    double rsz = std::clamp(recipe.num_or("reticle_size", 44.0), 8.0, 256.0);
    bool clamp_16_9 = recipe.bool_or("ultrawide_clamp_16_9", false);

    bool has_slot_vitals = false, has_slot_weapon = false, has_slot_abilities = false;
    bool has_slot_objectives = false, has_slot_match = false, has_slot_comms = false;
    bool has_slot_crosshair = (reticle != "hidden") || !reticle_mat.empty();

    std::string lua;
    lua.reserve(6144);
    lua += "api = 1\n";
    lua += "-- Route 1: Primitives HUD Theme '" + slug + "' (active only when selected on a Player HUD logic node)\n";
    lua += "local hud = require(\"hud\")\n\n";
    lua += "local THEME_FONT = \"" + (theme_font.empty() ? std::string("tt_supermolot") : theme_font) + "\"\n";
    lua += "local RETICLE_STYLE = \"" + reticle + "\"\n";
    lua += "local RETICLE_MAT = \"" + reticle_mat + "\"\n";
    char rbuf[64];
    std::snprintf(rbuf, sizeof(rbuf), "local RETICLE_SIZE = %.2f\n\n", rsz);
    lua += rbuf;

    lua += "local WIDGETS = {\n";
    for (const auto &ew : widgets_16_9) {
        if (!ew.visible) continue;
        std::string slot = map_binding_to_theme_slot(ew.binding);
        if (slot == "vitals") has_slot_vitals = true;
        else if (slot == "weapon") has_slot_weapon = true;
        else if (slot == "abilities") has_slot_abilities = true;
        else if (slot == "objectives") has_slot_objectives = true;
        else if (slot == "match") has_slot_match = true;
        else if (slot == "comms") has_slot_comms = true;
        else if (slot == "crosshair") has_slot_crosshair = true;

        if (slot == "crosshair") continue; /* drawn in dedicated crosshair slot */
        std::string wfont = escape_decl_str(ew.font);
        std::string wmat = escape_decl_str(ew.material);
        std::string wlbl = escape_decl_str(ew.label);
        std::string wkind = escape_decl_str(ew.kind.empty() ? "quad" : ew.kind);
        char wbuf[768];
        std::snprintf(wbuf, sizeof(wbuf),
            "    { id = \"%s\", slot = \"%s\", kind = \"%s\", binding = \"%s\", label = \"%s\",\n"
            "      material = \"%s\", font = \"%s\", x = %.2f, y = %.2f, w = %.2f, h = %.2f,\n"
            "      rgba = { %.3f, %.3f, %.3f, %.3f },\n"
            "      quad = { %.2f, %.2f, %.2f, %.2f, %.2f, %.2f, %.2f, %.2f } },\n",
            ew.id.c_str(), slot.c_str(), wkind.c_str(), ew.binding.c_str(), wlbl.c_str(),
            wmat.c_str(), wfont.c_str(), ew.box_x, ew.box_y, ew.box_w, ew.box_h,
            ew.rgba[0] / 255.0, ew.rgba[1] / 255.0, ew.rgba[2] / 255.0, ew.rgba[3] / 255.0,
            ew.quad[0].x, ew.quad[0].y, ew.quad[1].x, ew.quad[1].y,
            ew.quad[2].x, ew.quad[2].y, ew.quad[3].x, ew.quad[3].y);
        lua += wbuf;
    }
    lua += "}\n\n";

    lua +=
        "local function paint_slot(c, s, slot_name)\n"
        "    local v = (s and s.vitals) or {}\n"
        "    local wpn = (s and s.weapon) or {}\n"
        "    local low_hp = (tonumber(v.health) or 100) <= 25\n"
        "    for i = 1, #WIDGETS do\n"
        "        local w = WIDGETS[i]\n"
        "        if w.slot == slot_name then\n"
        "            local col = { w.rgba[1], w.rgba[2], w.rgba[3], w.rgba[4] }\n"
        "            if low_hp and w.binding == \"health_armor\" then col = { 1.0, 0.22, 0.18, col[4] } end\n"
        "            local fnt = (w.font ~= \"\") and w.font or THEME_FONT\n"
        "            if w.kind == \"bar\" then\n"
        "                local frac = 1.0\n"
        "                if w.binding == \"health_armor\" then\n"
        "                    frac = (tonumber(v.health) or 100) / math.max(1, tonumber(v.health_max) or 100)\n"
        "                elseif w.binding == \"ammo_fuel\" and (tonumber(wpn.clip_size) or 0) > 0 then\n"
        "                    frac = (tonumber(wpn.clip) or 0) / math.max(1, tonumber(wpn.clip_size) or 1)\n"
        "                end\n"
        "                c:bar(w.x, w.y, w.w, w.h, math.max(0, math.min(1, frac)), col, { 0.03, 0.06, 0.09, 0.72 })\n"
        "            elseif w.kind == \"image\" and w.material ~= \"\" then\n"
        "                c:quad(w.quad, col, { material = w.material })\n"
        "            elseif w.kind == \"text\" then\n"
        "                local txt = w.label\n"
        "                if w.binding == \"health_armor\" then\n"
        "                    txt = string.format(\"HP %d // ARMOR %d\", math.ceil(tonumber(v.health) or 100), math.ceil(tonumber(v.armor) or 0))\n"
        "                elseif w.binding == \"ammo_fuel\" then\n"
        "                    txt = string.format(\"AMMO %d / %d\", tonumber(wpn.clip or wpn.count) or 0, tonumber(wpn.reserve) or 0)\n"
        "                end\n"
        "                c:text(w.x + 8, w.y + 8, txt, { font = fnt, color = col, scale = 1.0, shadow = true })\n"
        "            else\n"
        "                local qopts = (w.material ~= \"\") and { material = w.material } or nil\n"
        "                c:quad(w.quad, col, qopts)\n"
        "                if w.label ~= \"\" and w.material == \"\" then\n"
        "                    c:text(w.x + 12, w.y + 10, w.label, { font = fnt, color = { 1, 1, 1, 0.92 }, scale = 0.85, shadow = true })\n"
        "                end\n"
        "            end\n"
        "        end\n"
        "    end\n"
        "end\n\n"
        "local function paint_crosshair(c)\n"
        "    local cx, cy = c:anchor(\"center\")\n"
        "    if RETICLE_MAT ~= \"\" then\n"
        "        local half = RETICLE_SIZE * 0.5\n"
        "        c:image(cx - half, cy - half, RETICLE_SIZE, RETICLE_SIZE, RETICLE_MAT, { 1, 1, 1, 0.95 })\n"
        "        return\n"
        "    end\n"
        "    if RETICLE_STYLE == \"hidden\" then return end\n"
        "    local r = RETICLE_SIZE * 0.5\n"
        "    local col = { 0.43, 1.0, 0.73, 0.92 }\n"
        "    if RETICLE_STYLE == \"precision_dot\" then\n"
        "        c:circle(cx, cy, math.max(2.0, r * 0.18), { color = col, filled = true })\n"
        "    elseif RETICLE_STYLE == \"tactical_cross\" then\n"
        "        c:line(cx - r, cy, cx - 4, cy, 2.0, col)\n"
        "        c:line(cx + 4, cy, cx + r, cy, 2.0, col)\n"
        "        c:line(cx, cy - r, cx, cy - 4, 2.0, col)\n"
        "        c:line(cx, cy + 4, cx, cy + r, 2.0, col)\n"
        "    else\n"
        "        c:circle(cx, cy, r, { color = col, filled = false, thickness = 2.0 })\n"
        "    end\n"
        "end\n\n";

    lua += "hud.register_theme(\"" + slug + "\", {\n";
    lua += "    virtual_size = { 1920, 1080 },\n";
    lua += std::string("    safe_frame_16_9 = ") + (clamp_16_9 ? "true" : "false") + ",\n";
    lua += "    slots = {\n";
    if (has_slot_vitals)     lua += "        vitals = function(c, s) paint_slot(c, s, \"vitals\") end,\n";
    if (has_slot_weapon)     lua += "        weapon = function(c, s) paint_slot(c, s, \"weapon\") end,\n";
    if (has_slot_abilities)  lua += "        abilities = function(c, s) paint_slot(c, s, \"abilities\") end,\n";
    if (has_slot_objectives) lua += "        objectives = function(c, s) paint_slot(c, s, \"objectives\") end,\n";
    if (has_slot_match)      lua += "        match = function(c, s) paint_slot(c, s, \"match\") end,\n";
    if (has_slot_comms)      lua += "        comms = function(c, s) paint_slot(c, s, \"comms\") end,\n";
    if (has_slot_crosshair)  lua += "        crosshair = function(c) paint_crosshair(c) end,\n";
    lua += "    },\n";
    lua += "})\n";
    return lua;
}

} /* namespace */

int action_list_huds(const char *mod_dir, const JVal &params, JVal &out_res, df_diag_list_t *diags)
{
    (void)params;
    (void)diags;
    out_res = JVal::make_obj();
    out_res.set("ok", JVal::make_bool(true));
    out_res.set("action", JVal::make_cstr("list_huds"));

    std::map<std::string, JVal> items;
    if (mod_dir && mod_dir[0]) {
        std::vector<std::string> rec_files;
        list_dir_files_rel(mod_dir, ".studio/recipes/huds", ".hud.json", rec_files);
        for (const auto &rf : rec_files) {
            std::string txt;
            JVal rec;
            if (read_file_text_rel(mod_dir, rf, txt) && json_parse(txt.c_str(), rec)) {
                std::string nm = sanitize_slug(rec.str_or("name", "visor"), "visor");
                JVal row = JVal::make_obj();
                row.set("name", JVal::make_str(nm));
                row.set("title", JVal::make_str(rec.str_or("title", nm.c_str())));
                row.set("reticle_style", JVal::make_str(rec.str_or("reticle_style", "praetor_chevron")));
                row.set("recipe_path", JVal::make_str(rf));
                row.set("has_decl", JVal::make_bool(file_exists_rel(mod_dir, "player/huds/" + nm + ".decl")));
                row.set("has_bswf", JVal::make_bool(file_exists_rel(mod_dir, "movies/" + nm + "_hud.bswf")));
                items[nm] = std::move(row);
            }
        }

        std::vector<std::string> decl_files;
        list_dir_files_rel(mod_dir, "player/huds", ".decl", decl_files);
        for (const auto &df : decl_files) {
            size_t sl = df.find_last_of('/');
            std::string base = (sl == std::string::npos) ? df : df.substr(sl + 1u);
            std::string nm = base.substr(0, base.size() - 5u);
            if (items.find(nm) == items.end()) {
                JVal row = JVal::make_obj();
                row.set("name", JVal::make_str(nm));
                row.set("title", JVal::make_str(nm));
                row.set("reticle_style", JVal::make_cstr("praetor_chevron"));
                row.set("has_decl", JVal::make_bool(true));
                row.set("has_bswf", JVal::make_bool(file_exists_rel(mod_dir, "movies/" + nm + "_hud.bswf")));
                items[nm] = std::move(row);
            }
        }
    }

    std::string default_route = "hud";
    if (mod_dir && mod_dir[0]) {
        std::string rcfg_txt;
        JVal rcfg;
        if (read_file_text_rel(mod_dir, ".studio/recipes/huds/_studio_route.json", rcfg_txt) &&
            json_parse(rcfg_txt.c_str(), rcfg) && rcfg.is_obj()) {
            default_route = rcfg.str_or("default_route", "hud");
        }
    }

    JVal arr = JVal::make_arr();
    for (auto &kv : items) arr.push(std::move(kv.second));
    out_res.set("default_route", JVal::make_str(default_route));
    out_res.set("count", JVal::make_int(static_cast<int64_t>(arr.arr.size())));
    out_res.set("huds", std::move(arr));
    return 1;
}

int action_inspect_hud(const char *mod_dir, const JVal &params, JVal &out_res, df_diag_list_t *diags)
{
    std::string slug = sanitize_slug(params.str_or("name", params.str_or("hud_name", "praetor_visor")), "praetor_visor");
    std::string recipe_rel = ".studio/recipes/huds/" + slug + ".hud.json";
    std::string decl_rel = "player/huds/" + slug + ".decl";

    JVal existing = JVal::make_obj();
    bool has_recipe = false;
    if (mod_dir && mod_dir[0]) {
        std::string rtxt;
        if (read_file_text_rel(mod_dir, recipe_rel, rtxt) && json_parse(rtxt.c_str(), existing)) {
            has_recipe = true;
        }
    }

    const JVal *rec_in = params.get("recipe");
    const JVal &src = (rec_in && rec_in->is_obj()) ? *rec_in : params;
    JVal recipe;
    populate_hud_recipe(slug, existing, src, recipe);

    JVal layout_res;
    action_evaluate_hud_layout(mod_dir, recipe, layout_res, diags);

    const TelemetrySnapshot &tm = find_telemetry_mode(recipe.str_or("telemetry_mode", "combat_nominal"));
    std::vector<EvaluatedWidget> widgets_16_9;
    int dummy_hazards = 0;
    evaluate_aspect_layout(recipe, kAspects[0], tm, &widgets_16_9, dummy_hazards);
    std::string lua_preview = generate_hud_lua_script(slug, recipe, widgets_16_9);
    bool has_decl = file_exists_rel(mod_dir, decl_rel);

    out_res = JVal::make_obj();
    out_res.set("ok", JVal::make_bool(true));
    out_res.set("action", JVal::make_cstr("inspect_hud"));
    out_res.set("name", JVal::make_str(slug));
    out_res.set("has_recipe", JVal::make_bool(has_recipe));
    out_res.set("has_decl", JVal::make_bool(has_decl));
    out_res.set("requires_player_hud_node", JVal::make_bool(true));
    out_res.set("player_hud_decl_present", JVal::make_bool(has_decl));
    out_res.set("recipe_path", JVal::make_str(recipe_rel));
    out_res.set("decl_path", JVal::make_str(decl_rel));
    out_res.set("generated_lua", JVal::make_str(lua_preview));
    out_res.set("recipe", std::move(recipe));
    out_res.set("layout", std::move(layout_res));
    return 1;
}

int action_save_hud_recipe(df_coedit_bus_t *bus, const char *mod_dir,
                           const JVal &params, JVal &out_res, df_diag_list_t *diags)
{
    if (!mod_dir || !mod_dir[0]) {
        df_diag_add(diags, 0, DF_SEV_ERROR, "WBHUD_NO_MOD_DIR", "", 0,
                    "save_hud_recipe requires a valid mod_dir.");
        return 0;
    }

    const JVal *rec_in = params.get("recipe");
    const JVal &src = (rec_in && rec_in->is_obj()) ? *rec_in : params;
    std::string slug = sanitize_slug(
        src.str_or("name", params.str_or("name", "praetor_visor").c_str()), "praetor_visor");
    std::string recipe_rel = ".studio/recipes/huds/" + slug + ".hud.json";

    JVal existing = JVal::make_obj();
    std::string rtxt;
    if (read_file_text_rel(mod_dir, recipe_rel, rtxt)) {
        json_parse(rtxt.c_str(), existing);
    }

    JVal recipe;
    populate_hud_recipe(slug, existing, src, recipe);

    if (!write_recipe_transactional(bus, mod_dir, recipe_rel, recipe, "wb_hud:save_hud_recipe", diags)) {
        return 0;
    }

    out_res = JVal::make_obj();
    out_res.set("ok", JVal::make_bool(true));
    out_res.set("action", JVal::make_cstr("save_hud_recipe"));
    out_res.set("name", JVal::make_str(slug));
    out_res.set("recipe_path", JVal::make_str(recipe_rel));
    out_res.set("recipe", std::move(recipe));
    return 1;
}

int action_evaluate_hud_layout(const char *mod_dir, const JVal &params, JVal &out_res, df_diag_list_t *diags)
{
    (void)diags;
    const JVal *rec_in = params.get("recipe");
    const JVal &src = (rec_in && rec_in->is_obj()) ? *rec_in : params;
    std::string slug = sanitize_slug(
        src.str_or("name", params.str_or("name", "praetor_visor").c_str()), "praetor_visor");

    JVal existing = JVal::make_obj();
    if (mod_dir && mod_dir[0]) {
        std::string rtxt;
        if (read_file_text_rel(mod_dir, ".studio/recipes/huds/" + slug + ".hud.json", rtxt)) {
            json_parse(rtxt.c_str(), existing);
        }
    }

    JVal recipe;
    populate_hud_recipe(slug, existing, src, recipe);

    std::string req_mode = params.str_or("telemetry_mode", recipe.str_or("telemetry_mode", "combat_nominal").c_str());
    const TelemetrySnapshot &tm = find_telemetry_mode(req_mode);

    int total_hazards = 0;
    JVal aspects_obj = JVal::make_obj();
    bool all_in_bounds = true;
    bool all_convex = true;
    bool any_overlaps = false;

    for (const auto &asp : kAspects) {
        JVal ev = evaluate_aspect_layout(recipe, asp, tm, nullptr, total_hazards);
        if (!ev.bool_or("all_in_bounds", true)) all_in_bounds = false;
        if (!ev.bool_or("all_convex", true)) all_convex = false;
        if (ev.bool_or("has_overlaps", false)) any_overlaps = true;
        aspects_obj.set(asp.id, std::move(ev));
    }

    JVal tm_obj = JVal::make_obj();
    tm_obj.set("mode", JVal::make_cstr(tm.mode_id));
    tm_obj.set("health", JVal::make_int(tm.health));
    tm_obj.set("max_health", JVal::make_int(tm.max_health));
    tm_obj.set("armor", JVal::make_int(tm.armor));
    tm_obj.set("max_armor", JVal::make_int(tm.max_armor));
    tm_obj.set("clip_ammo", JVal::make_int(tm.clip_ammo));
    tm_obj.set("reserve_ammo", JVal::make_int(tm.reserve_ammo));
    tm_obj.set("chainsaw_fuel", JVal::make_int(tm.chainsaw_fuel));
    tm_obj.set("glory_kill_ready", JVal::make_bool(tm.glory_kill_target));
    tm_obj.set("coop_teammate_downed", JVal::make_bool(tm.coop_peer_downed));
    tm_obj.set("coop_revive_sec", JVal::make_num(tm.coop_revive_sec));
    tm_obj.set("banner_text", JVal::make_cstr(tm.banner_text));

    JVal modes_arr = JVal::make_arr();
    for (const auto &m : kTelemetryModes) modes_arr.push(JVal::make_cstr(m.mode_id));

    JVal anchors_arr = JVal::make_arr();
    for (const auto &a : kAnchors) anchors_arr.push(JVal::make_cstr(a.name));

    out_res = JVal::make_obj();
    out_res.set("ok", JVal::make_bool(true));
    out_res.set("action", JVal::make_cstr("evaluate_hud_layout"));
    out_res.set("name", JVal::make_str(slug));
    out_res.set("telemetry_mode", JVal::make_cstr(tm.mode_id));
    out_res.set("telemetry_state", std::move(tm_obj));
    out_res.set("available_telemetry_modes", std::move(modes_arr));
    out_res.set("supported_anchors", std::move(anchors_arr));
    out_res.set("all_in_bounds", JVal::make_bool(all_in_bounds));
    out_res.set("all_convex", JVal::make_bool(all_convex));
    out_res.set("has_overlaps", JVal::make_bool(any_overlaps));
    out_res.set("clipping_hazard_count", JVal::make_int(total_hazards));
    out_res.set("aspects", std::move(aspects_obj));
    return 1;
}

int action_cook_hud(df_core_ctx_t *core, df_coedit_bus_t *bus, const char *mod_dir,
                    const JVal &params, JVal &out_res, df_diag_list_t *diags)
{
    (void)core;
    if (!mod_dir || !mod_dir[0]) {
        df_diag_add(diags, 0, DF_SEV_ERROR, "WBHUD_COOK_NO_MOD_DIR", "", 0,
                    "cook_hud requires a valid mod_dir.");
        return 0;
    }

    std::string salt = ensure_mod_and_studio(mod_dir, diags);

    const JVal *rec_in = params.get("recipe");
    const JVal &src = (rec_in && rec_in->is_obj()) ? *rec_in : params;
    std::string slug = sanitize_slug(
        src.str_or("name", params.str_or("name", "praetor_visor").c_str()), "praetor_visor");

    std::string recipe_rel = ".studio/recipes/huds/" + slug + ".hud.json";
    std::string ui_json_rel = ".studio/sources/ui/" + slug + "_hud.ui.json";
    std::string bswf_rel = "movies/" + slug + "_hud.bswf";
    std::string bimage_rel = "movies/" + slug + "_hud.bimage";
    std::string lua_rel = "scripts/hud_" + slug + ".lua";
    std::string decl_rel = "player/huds/" + slug + ".decl";

    JVal existing = JVal::make_obj();
    std::string rtxt;
    if (read_file_text_rel(mod_dir, recipe_rel, rtxt)) {
        json_parse(rtxt.c_str(), existing);
    }

    JVal recipe;
    populate_hud_recipe(slug, existing, src, recipe);

    const TelemetrySnapshot &tm = find_telemetry_mode(recipe.str_or("telemetry_mode", "combat_nominal"));
    std::vector<EvaluatedWidget> widgets_16_9;
    int total_hazards = 0;
    JVal aspects_obj = JVal::make_obj();
    for (size_t ai = 0; ai < 3u; ++ai) {
        JVal ev = evaluate_aspect_layout(recipe, kAspects[ai], tm, (ai == 0u) ? &widgets_16_9 : nullptr, total_hazards);
        aspects_obj.set(kAspects[ai].id, std::move(ev));
    }

    if (params.bool_or("strict_bounds", false) && total_hazards > 0) {
        df_diag_add(diags, 2, DF_SEV_ERROR, "WBHUD_LAYOUT_CLIPPING_HAZARD", recipe_rel.c_str(), 0,
                    "HUD layout contains off-screen clipping, non-convex quads, or overlapping widgets.");
        return 0;
    }

    /* 1. Persist .studio/recipes/huds/<slug>.hud.json */
    if (!write_recipe_transactional(bus, mod_dir, recipe_rel, recipe, "wb_hud:cook_hud_recipe", diags)) {
        return 0;
    }

    /* 2. Generate .studio/sources/ui/<slug>_hud.ui.json and cook BSW v23 .bswf + FMT_DXT5 .bimage */
    JVal ui_doc = build_hud_bswf_ui_json(recipe, widgets_16_9);
    if (!write_recipe_transactional(bus, mod_dir, ui_json_rel, ui_doc, "wb_hud:cook_hud_ui_json", diags)) {
        return 0;
    }

    std::string abs_ui = join_win_path(mod_dir, ui_json_rel);
    std::string abs_bswf = join_win_path(mod_dir, bswf_rel);
    std::string abs_bim = join_win_path(mod_dir, bimage_rel);

    std::vector<uint8_t> prior_bswf, prior_bim;
    bool had_bswf = read_file_bytes_abs(abs_bswf, prior_bswf);
    bool had_bim  = read_file_bytes_abs(abs_bim, prior_bim);
    ensure_parent_dirs_abs(abs_bswf);

    df_cook_swf_req_t sreq{ abs_ui.c_str(), abs_bswf.c_str(), abs_bim.c_str() };
    if (!df_cook_swf(&sreq, diags)) {
        return 0;
    }

    std::vector<uint8_t> bswf_bytes, bim_bytes;
    if (!read_file_bytes_abs(abs_bswf, bswf_bytes) || !read_file_bytes_abs(abs_bim, bim_bytes)) {
        df_diag_add(diags, 3, DF_SEV_ERROR, "WBHUD_SWF_READBACK_FAILED", bswf_rel.c_str(), 0,
                    "Failed to read back cooked HUD .bswf / .bimage artifacts.");
        return 0;
    }
    if (had_bswf) write_raw_bytes_abs(abs_bswf, prior_bswf.data(), prior_bswf.size());
    else DeleteFileA(abs_bswf.c_str());
    if (had_bim) write_raw_bytes_abs(abs_bim, prior_bim.data(), prior_bim.size());
    else DeleteFileA(abs_bim.c_str());

    if (!write_bytes_transactional(bus, mod_dir, bswf_rel, bswf_bytes.data(), bswf_bytes.size(),
                                   "wb_hud:cook_hud_bswf", diags)) {
        return 0;
    }
    if (!write_bytes_transactional(bus, mod_dir, bimage_rel, bim_bytes.data(), bim_bytes.size(),
                                   "wb_hud:cook_hud_bimage", diags)) {
        return 0;
    }

    /* 3. Emit co-op client-safe scripts/hud_<slug>.lua (api = 1) */
    std::string lua_src = generate_hud_lua_script(slug, recipe, widgets_16_9);
    if (!write_text_transactional(bus, mod_dir, lua_rel, lua_src, "wb_hud:cook_hud_lua", diags)) {
        return 0;
    }

    /* 4. Emit Rule-46 player/huds/<slug>.decl LAST via 3-way CST merger + transactional undo! */
    bool emit_decl = params.bool_or("emit_player_hud_decl", recipe.bool_or("emit_player_hud_decl", true));
    int cst_conflicts = 0;
    if (emit_decl) {
        std::string title_esc = escape_decl_str(recipe.str_or("title", "Praetor Tactical Visor HUD"));
        std::string desc_esc  = escape_decl_str(recipe.str_or("description", "Curved 3D Praetor visor HUD."));
        if (title_esc.empty()) title_esc = slug;

        std::string hud_decl;
        hud_decl.reserve(384);
        hud_decl += "{\n";
        hud_decl += "\ttype hud\n";
        hud_decl += "\tname \"" + title_esc + "\"\n";
        if (!desc_esc.empty()) {
            hud_decl += "\tdescription \"" + desc_esc + "\"\n";
        }
        hud_decl += "\tscript \"" + lua_rel + "\"\n";
        hud_decl += "}\n";

        if (!write_cooked_merged_transactional(bus, mod_dir, decl_rel, hud_decl,
                                               "wb_hud:cook_hud_decl", &cst_conflicts, diags)) {
            return 0;
        }
    }
    bool decl_present = file_exists_rel(mod_dir, decl_rel);
    if (!decl_present) {
        df_diag_add(diags, 2, DF_SEV_WARNING, "WBHUD_THEME_MISSING_PLAYER_HUD_DECL", lua_rel.c_str(), 1,
                    "Primitives HUD theme requires player/huds/<name>.decl and a Player HUD logic node in SnapMap to activate.");
    }

    out_res = JVal::make_obj();
    out_res.set("ok", JVal::make_bool(true));
    out_res.set("action", JVal::make_cstr("cook_hud"));
    out_res.set("name", JVal::make_str(slug));
    out_res.set("salt", JVal::make_str(salt));
    out_res.set("requires_player_hud_node", JVal::make_bool(true));
    out_res.set("player_hud_decl_present", JVal::make_bool(decl_present));
    out_res.set("recipe_path", JVal::make_str(recipe_rel));
    out_res.set("ui_json_path", JVal::make_str(ui_json_rel));
    out_res.set("bswf_path", JVal::make_str(bswf_rel));
    out_res.set("bimage_path", JVal::make_str(bimage_rel));
    out_res.set("engine_bswf_path", JVal::make_str("generated/swf/mods/" + salt + "/" + slug + "_hud.bswf"));
    out_res.set("engine_bimage_path", JVal::make_str("generated/swf/mods/" + salt + "/" + slug + "_hud.bimage"));
    out_res.set("lua_script_path", JVal::make_str(lua_rel));
    out_res.set("decl_path", JVal::make_str(decl_present ? decl_rel : ""));
    out_res.set("generated_lua", JVal::make_str(lua_src));
    out_res.set("cst_conflicts", JVal::make_int(cst_conflicts));
    out_res.set("clipping_hazard_count", JVal::make_int(total_hazards));
    out_res.set("aspects", std::move(aspects_obj));
    return 1;
}

} /* namespace wbhud */
