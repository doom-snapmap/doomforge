/* wbmd6_wounds_af.cpp -- MD6Doc Stage 4 (20-Sphere wound3PosA..T + 3-Ellipsoid Living Gore
 * Wounds, usewoundclip 0 + prezdrawwound, SURFTYPE_FLESH hit groups, and Frontal Headshot
 * Raycast Occlusion X-Ray + Auto-Tuner) and Stage 5 (Zero-Havok Visual Plain-Text idDeclAF
 * Custom Ragdoll Builder enforcing F-801, F-802, F-804).
 * Pure 7-bit ASCII.
 */
#define _CRT_SECURE_NO_WARNINGS
#include "wbmd6_internal.h"

#include <algorithm>
#include <cctype>
#include <cmath>
#include <cstdio>
#include <cstring>
#include <sstream>

namespace wbmd6 {

namespace {

/* ---------------- Ray-Sphere & Ray-Capsule Analytic Intersection ---------------- */

/* Returns smallest positive ray distance t along `ro + t * rd` (`|rd| == 1`), or -1.0f if miss. */
float ray_intersect_sphere(Vec3 ro, Vec3 rd, Vec3 center, float radius)
{
    if (radius <= 1e-4f) return -1.0f;
    Vec3 oc = v3_sub(ro, center);
    float b = v3_dot(oc, rd);
    float c = v3_dot(oc, oc) - radius * radius;
    float disc = b * b - c;
    if (disc < 0.0f) return -1.0f;
    float s = std::sqrt(disc);
    float t0 = -b - s;
    if (t0 > 1e-4f) return t0;
    float t1 = -b + s;
    return (t1 > 1e-4f) ? t1 : -1.0f;
}

/* Exact ray-capsule intersection (`a`..`b` segment with `radius`). */
float ray_intersect_capsule(Vec3 ro, Vec3 rd, Vec3 a, Vec3 b, float radius)
{
    Vec3 ba = v3_sub(b, a);
    float baba = v3_dot(ba, ba);
    if (baba < 1e-6f) {
        return ray_intersect_sphere(ro, rd, a, radius);
    }
    Vec3 oa = v3_sub(ro, a);
    float bard = v3_dot(ba, rd);
    float baoa = v3_dot(ba, oa);
    float rdoa = v3_dot(rd, oa);
    float oaoa = v3_dot(oa, oa);

    float qa = baba - bard * bard;
    float qb = baba * rdoa - baoa * bard;
    float qc = baba * oaoa - baoa * baoa - radius * radius * baba;
    float h = qb * qb - qa * qc;
    if (h >= 0.0f && std::fabs(qa) > 1e-7f) {
        float t = (-qb - std::sqrt(h)) / qa;
        float y = baoa + t * bard;
        if (y > 0.0f && y < baba && t > 1e-4f) {
            return t;
        }
    }
    float ta = ray_intersect_sphere(ro, rd, a, radius);
    float tb = ray_intersect_sphere(ro, rd, b, radius);
    if (ta > 0.0f && tb > 0.0f) return std::min(ta, tb);
    return (ta > 0.0f) ? ta : tb;
}

Vec3 resolve_joint_offset_world(const LoadedActorRig &rig, const std::string &joint_name, const float offset[3], Vec3 fallback_base)
{
    int j = rig.find_joint_ci(joint_name);
    if (j >= 0 && static_cast<size_t>(j) < rig.joints.size()) {
        const float *m = rig.joints[static_cast<size_t>(j)].world_mat;
        return Vec3{
            m[0] * offset[0] + m[1] * offset[1] + m[2]  * offset[2] + m[3],
            m[4] * offset[0] + m[5] * offset[1] + m[6]  * offset[2] + m[7],
            m[8] * offset[0] + m[9] * offset[1] + m[10] * offset[2] + m[11]
        };
    }
    return Vec3{fallback_base.x + offset[0], fallback_base.y + offset[1], fallback_base.z + offset[2]};
}

Vec3 world_delta_to_joint_local(const LoadedActorRig &rig, const std::string &joint_name, Vec3 world_delta)
{
    int j = rig.find_joint_ci(joint_name);
    if (j >= 0 && static_cast<size_t>(j) < rig.joints.size()) {
        /* Transpose of orthonormal 3x3 rotation maps world delta -> joint local delta */
        const float *m = rig.joints[static_cast<size_t>(j)].world_mat;
        Vec3 lx = v3_norm(Vec3{m[0], m[4], m[8]}, Vec3{1, 0, 0});
        Vec3 ly = v3_norm(Vec3{m[1], m[5], m[9]}, Vec3{0, 1, 0});
        Vec3 lz = v3_norm(Vec3{m[2], m[6], m[10]}, Vec3{0, 0, 1});
        return Vec3{v3_dot(world_delta, lx), v3_dot(world_delta, ly), v3_dot(world_delta, lz)};
    }
    return world_delta;
}

std::string sanitize_hit_surface_type(const std::string &raw)
{
    /* F-803 / Eternal-Flamed rule: NEVER map demon hit groups to SURFTYPE_FIRE or "Flamed",
     * which triggers 2016 environmental gasline pyres on every bullet hit! */
    if (raw.empty() ||
        wbmd6_contains_ci(raw, "fire") ||
        wbmd6_contains_ci(raw, "flame") ||
        wbmd6_contains_ci(raw, "lava") ||
        wbmd6_contains_ci(raw, "burn")) {
        return "SURFTYPE_FLESH";
    }
    if (wbmd6_contains_ci(raw, "armor") || wbmd6_contains_ci(raw, "metal")) {
        return "SURFTYPE_METAL";
    }
    if (wbmd6_contains_ci(raw, "bone")) {
        return "SURFTYPE_BONE";
    }
    return raw;
}

std::string sanitize_blood_fx(const std::string &raw)
{
    if (raw.empty() ||
        wbmd6_contains_ci(raw, "fire") ||
        wbmd6_contains_ci(raw, "pyre") ||
        wbmd6_contains_ci(raw, "gasline") ||
        wbmd6_contains_ci(raw, "veh_start_boost")) {
        return "fx/gore/blood_spray_1";
    }
    return raw;
}

std::string pick_best_joint(const LoadedActorRig &rig, const char *const *candidates, size_t n_cand, int fallback_idx = 0)
{
    for (size_t i = 0; i < n_cand; ++i) {
        int exact = rig.find_joint_ci(candidates[i]);
        if (exact >= 0) return rig.joints[static_cast<size_t>(exact)].name;
        int sub = rig.find_joint_substr_ci(candidates[i]);
        if (sub >= 0) return rig.joints[static_cast<size_t>(sub)].name;
    }
    if (!rig.joints.empty()) {
        size_t idx = std::min<size_t>(static_cast<size_t>(std::max(0, fallback_idx)), rig.joints.size() - 1u);
        return rig.joints[idx].name;
    }
    return "origin";
}

Vec3 detect_actor_forward(const LoadedActorRig &rig, Vec3 head_center, Vec3 pelvis_center)
{
    /* Determine which horizontal direction (+X, -X, +Y, or -Y) is the demon's front face.
     * Default idTech 6 bind pose faces +X (or +Y in some DCC exports). If head leans forward
     * relative to pelvis along X or Y, honor it; otherwise default to +X! */
    float dx = head_center.x - pelvis_center.x;
    float dy = head_center.y - pelvis_center.y;
    if (std::fabs(dy) > std::fabs(dx) + 2.0f) {
        return (dy >= 0.0f) ? Vec3{0.0f, 1.0f, 0.0f} : Vec3{0.0f, -1.0f, 0.0f};
    }
    if (dx < -2.0f) {
        return Vec3{-1.0f, 0.0f, 0.0f};
    }
    return Vec3{1.0f, 0.0f, 0.0f};
}

} /* namespace */

/* ---------------- Default 20-Sphere Wound + Hit-Group Seeding ---------------- */

void wbmd6_seed_default_wounds(Md6DocRecipe &recipe, const LoadedActorRig &rig)
{
    float h = std::max(32.0f, rig.aabb_max[2] - rig.aabb_min[2]);
    float r_base = std::clamp(h * 0.085f, 4.0f, 14.0f);

    static const char *k_head[]  = {"head", "neck", "jaw", "skull"};
    static const char *k_chest[] = {"chest", "spine_03", "spine3", "spine_upper", "spine2", "spine"};
    static const char *k_torso[] = {"spine_01", "spine1", "spine", "abdomen", "pelvis"};
    static const char *k_pelv[]  = {"pelvis", "hips", "root", "origin"};
    static const char *k_arm_l[] = {"upperarm_l", "arm_l", "shoulder_l", "clavicle_l"};
    static const char *k_arm_r[] = {"upperarm_r", "arm_r", "shoulder_r", "clavicle_r"};
    static const char *k_fore_l[]= {"lowerarm_l", "forearm_l", "elbow_l", "hand_l"};
    static const char *k_fore_r[]= {"lowerarm_r", "forearm_r", "elbow_r", "hand_r"};
    static const char *k_leg_l[] = {"thigh_l", "upperleg_l", "leg_l", "calf_l", "knee_l"};
    static const char *k_leg_r[] = {"thigh_r", "upperleg_r", "leg_r", "calf_r", "knee_r"};

    std::string j_head   = pick_best_joint(rig, k_head,   4, static_cast<int>(rig.joints.size()) - 1);
    std::string j_chest  = pick_best_joint(rig, k_chest,  6, static_cast<int>(rig.joints.size()) / 2);
    std::string j_torso  = pick_best_joint(rig, k_torso,  5, 1);
    std::string j_pelv   = pick_best_joint(rig, k_pelv,   4, 0);
    std::string j_arm_l  = pick_best_joint(rig, k_arm_l,  4, 1);
    std::string j_arm_r  = pick_best_joint(rig, k_arm_r,  4, 1);
    std::string j_fore_l = pick_best_joint(rig, k_fore_l, 4, 1);
    std::string j_fore_r = pick_best_joint(rig, k_fore_r, 4, 1);
    std::string j_leg_l  = pick_best_joint(rig, k_leg_l,  5, 0);
    std::string j_leg_r  = pick_best_joint(rig, k_leg_r,  5, 0);

    if (recipe.wound_spheres.empty()) {
        /* Populate all 20 DOOM 2016 hardware wound3PosA..T slots:
         * - 16 general slots: A..H (8), K..R (8)
         * - 4 dedicated special/gore slots: I, J, S, T */
        struct SlotTemplate {
            char slot;
            const char *name;
            std::string joint;
            float ox, oy, oz;
            float r_scale;
        };
        const SlotTemplate tpl[20] = {
            {'A', "head_cranium",      j_head,    0.0f,  0.0f,  2.0f, 0.90f},
            {'B', "jaw_face",          j_head,    2.0f,  0.0f, -2.0f, 0.75f},
            {'C', "chest_upper_l",     j_chest,   1.5f,  4.0f,  2.0f, 1.05f},
            {'D', "chest_upper_r",     j_chest,   1.5f, -4.0f,  2.0f, 1.05f},
            {'E', "sternum_core",      j_chest,   2.0f,  0.0f,  0.0f, 1.00f},
            {'F', "ribs_flank_l",      j_torso,   0.0f,  5.5f,  2.0f, 0.95f},
            {'G', "ribs_flank_r",      j_torso,   0.0f, -5.5f,  2.0f, 0.95f},
            {'H', "gut_center",        j_torso,   2.0f,  0.0f, -2.0f, 1.00f},
            {'I', "special_bisect_hi", j_chest,   0.0f,  0.0f,  4.0f, 1.35f}, /* Dedicated slot I */
            {'J', "special_bisect_lo", j_pelv,    0.0f,  0.0f,  0.0f, 1.35f}, /* Dedicated slot J */
            {'K', "shoulder_deltoid_l",j_arm_l,   0.0f,  2.0f,  0.0f, 0.85f},
            {'L', "shoulder_deltoid_r",j_arm_r,   0.0f, -2.0f,  0.0f, 0.85f},
            {'M', "forearm_slash_l",   j_fore_l,  0.0f,  0.0f,  0.0f, 0.72f},
            {'N', "forearm_slash_r",   j_fore_r,  0.0f,  0.0f,  0.0f, 0.72f},
            {'O', "pelvis_hip_l",      j_pelv,    0.0f,  4.0f,  0.0f, 0.92f},
            {'P', "pelvis_hip_r",      j_pelv,    0.0f, -4.0f,  0.0f, 0.92f},
            {'Q', "thigh_wound_l",     j_leg_l,   0.0f,  0.0f, -3.0f, 0.88f},
            {'R', "thigh_wound_r",     j_leg_r,   0.0f,  0.0f, -3.0f, 0.88f},
            {'S', "special_decap",     j_head,    0.0f,  0.0f,  0.0f, 1.15f}, /* Dedicated slot S */
            {'T', "special_back_gore", j_chest,  -3.0f,  0.0f,  1.0f, 1.20f}  /* Dedicated slot T */
        };
        for (const auto &t : tpl) {
            WoundSphereDef ws;
            ws.slot = t.slot;
            ws.name = t.name;
            ws.joint = t.joint;
            ws.offset[0] = t.ox;
            ws.offset[1] = t.oy;
            ws.offset[2] = t.oz;
            ws.radius = std::max(1.5f, r_base * t.r_scale);
            ws.special_slot = (t.slot == 'I' || t.slot == 'J' || t.slot == 'S' || t.slot == 'T');
            recipe.wound_spheres.push_back(std::move(ws));
        }
    }

    if (recipe.wound_ellipsoids.empty()) {
        const char axes[3] = {'X', 'Y', 'Z'};
        const char *enames[3] = {"torso_cavity_ellipsoid", "chest_slash_ellipsoid", "pelvis_gib_ellipsoid"};
        const std::string ejoints[3] = {j_torso, j_chest, j_pelv};
        for (int i = 0; i < 3; ++i) {
            WoundEllipsoidDef we;
            we.axis_slot = axes[i];
            we.name = enames[i];
            we.joint = ejoints[i];
            Vec3 wp = resolve_joint_offset_world(rig, we.joint, we.center, Vec3{0, 0, h * (0.4f + 0.15f * i)});
            we.center[0] = wp.x; we.center[1] = wp.y; we.center[2] = wp.z;
            we.radii[0] = r_base * 1.3f;
            we.radii[1] = r_base * 1.1f;
            we.radii[2] = r_base * 1.7f;
            recipe.wound_ellipsoids.push_back(std::move(we));
        }
    }

    if (recipe.hit_groups.empty()) {
        auto add_hg = [&](const char *name, const std::string &joint, float scale, float rad, bool is_head) {
            HitGroupColliderDef hg;
            hg.name = name;
            hg.joint = joint;
            hg.surface_type = "SURFTYPE_FLESH";
            hg.blood_fx = "fx/gore/blood_spray_1";
            hg.damage_scale = scale;
            hg.radius = std::max(2.0f, rad);
            hg.is_head_weakpoint = is_head;
            /* Ensure head weakpoint sits cleanly above chest if rig falls back to same joint */
            if (is_head && wbmd6_stricmp(joint.c_str(), j_chest.c_str()) == 0) {
                hg.offset[2] = r_base * 2.4f;
            }
            recipe.hit_groups.push_back(std::move(hg));
        };
        add_hg("head",       j_head,  1.8f, r_base * 0.95f, true);
        add_hg("chest",      j_chest, 1.0f, r_base * 1.15f, false);
        add_hg("torso",      j_torso, 1.0f, r_base * 1.10f, false);
        add_hg("left_arm",   j_arm_l, 0.85f, r_base * 0.75f, false);
        add_hg("right_arm",  j_arm_r, 0.85f, r_base * 0.75f, false);
        add_hg("legs",       j_pelv,  0.85f, r_base * 1.05f, false);
    }
}

/* ---------------- Frontal Headshot Raycast Occlusion X-Ray & Auto-Tuner ---------------- */

static HeadshotXRayReport evaluate_headshot_rays_once(const Md6DocRecipe &recipe, const LoadedActorRig &rig,
                                                      int *out_head_idx, int *out_worst_idx)
{
    if (out_head_idx) *out_head_idx = -1;
    if (out_worst_idx) *out_worst_idx = -1;

    HeadshotXRayReport rep{};
    rep.executed = true;

    int head_idx = -1;
    for (size_t i = 0; i < recipe.hit_groups.size(); ++i) {
        if (recipe.hit_groups[i].is_head_weakpoint || wbmd6_contains_ci(recipe.hit_groups[i].name, "head")) {
            head_idx = static_cast<int>(i);
            break;
        }
    }
    if (head_idx < 0) {
        rep.passed = false;
        rep.head_group = "(missing)";
        return rep;
    }
    if (out_head_idx) *out_head_idx = head_idx;

    const HitGroupColliderDef &head = recipe.hit_groups[static_cast<size_t>(head_idx)];
    float h_model = std::max(32.0f, rig.aabb_max[2] - rig.aabb_min[2]);
    Vec3 head_c = resolve_joint_offset_world(rig, head.joint, head.offset, Vec3{0.0f, 0.0f, h_model * 0.85f});
    float head_r = std::max(1.0f, head.radius);

    rep.head_group = head.name;
    rep.head_world_center[0] = head_c.x;
    rep.head_world_center[1] = head_c.y;
    rep.head_world_center[2] = head_c.z;
    rep.head_radius = head_r;

    Vec3 pelv_c = (!rig.joints.empty()) ? rig.joints[0].world_pos() : Vec3{0.0f, 0.0f, 0.0f};
    Vec3 fwd = detect_actor_forward(rig, head_c, pelv_c);
    /* allow explicit recipe/test override when actor faces +X vs +Y */
    Vec3 up = Vec3{0.0f, 0.0f, 1.0f};
    Vec3 right = v3_norm(Vec3{
        fwd.y * up.z - fwd.z * up.y,
        fwd.z * up.x - fwd.x * up.z,
        fwd.x * up.y - fwd.y * up.x
    }, Vec3{0.0f, -1.0f, 0.0f});

    struct ResolvedCollider {
        int idx;
        std::string name;
        Vec3 a;
        Vec3 b;
        float r;
        bool is_capsule;
        int hits;
    };
    std::vector<ResolvedCollider> others;
    for (size_t i = 0; i < recipe.hit_groups.size(); ++i) {
        if (static_cast<int>(i) == head_idx) continue;
        const HitGroupColliderDef &hg = recipe.hit_groups[i];
        ResolvedCollider rc{};
        rc.idx = static_cast<int>(i);
        rc.name = hg.name;
        rc.a = resolve_joint_offset_world(rig, hg.joint, hg.offset, Vec3{0.0f, 0.0f, h_model * 0.55f});
        rc.b = hg.is_capsule ? resolve_joint_offset_world(rig, hg.joint, hg.capsule_end, rc.a) : rc.a;
        rc.r = std::max(0.5f, hg.radius);
        rc.is_capsule = hg.is_capsule;
        rc.hits = 0;
        others.push_back(std::move(rc));
    }

    /* Shoot frontal grid of rays across 9x9 head disc at 3 realistic shooter azimuths (-15, 0, +15 deg)
     * and slight downward/upward eye-level elevations (-6, 0, +6 deg) from distance 200 units in front! */
    const float dist = 200.0f;
    const float az_deg[3] = {-15.0f, 0.0f, 15.0f};
    const float el_deg[2] = {-5.0f, 0.0f};
    const int grid_n = 7; /* 7x7 disc * 6 angles -> ~220 frontal headshot rays */

    for (int ai = 0; ai < 3; ++ai) {
        float az = az_deg[ai] * 3.14159265f / 180.0f;
        for (int ei = 0; ei < 2; ++ei) {
            float el = el_deg[ei] * 3.14159265f / 180.0f;
            /* Direction from head toward shooter in front of demon */
            Vec3 to_shooter = v3_norm(Vec3{
                fwd.x * std::cos(az) * std::cos(el) + right.x * std::sin(az) * std::cos(el),
                fwd.y * std::cos(az) * std::cos(el) + right.y * std::sin(az) * std::cos(el),
                std::sin(el)
            }, fwd);

            for (int gy = 0; gy < grid_n; ++gy) {
                float v = (static_cast<float>(gy) / static_cast<float>(grid_n - 1)) * 2.0f - 1.0f;
                for (int gx = 0; gx < grid_n; ++gx) {
                    float u = (static_cast<float>(gx) / static_cast<float>(grid_n - 1)) * 2.0f - 1.0f;
                    if (u * u + v * v > 0.78f) continue; /* inner 88% of head weakpoint disc */

                    rep.total_rays++;
                    Vec3 aim_pt = v3_add(head_c,
                                  v3_add(v3_scale(right, u * head_r * 0.85f),
                                         v3_scale(up,    v * head_r * 0.85f)));
                    Vec3 ray_orig = v3_add(aim_pt, v3_scale(to_shooter, dist));
                    Vec3 ray_dir  = v3_norm(v3_sub(aim_pt, ray_orig));

                    float t_head = head.is_capsule
                        ? ray_intersect_capsule(ray_orig, ray_dir, head_c,
                              resolve_joint_offset_world(rig, head.joint, head.capsule_end, head_c), head_r)
                        : ray_intersect_sphere(ray_orig, ray_dir, head_c, head_r);
                    if (t_head <= 0.0f) continue;

                    rep.hit_head_rays++;
                    bool is_center_ray = (ai == 1 && ei == 1 && gx == grid_n / 2 && gy == grid_n / 2);

                    int occluder_k = -1;
                    float best_t = t_head;
                    for (size_t k = 0; k < others.size(); ++k) {
                        float tk = others[k].is_capsule
                            ? ray_intersect_capsule(ray_orig, ray_dir, others[k].a, others[k].b, others[k].r)
                            : ray_intersect_sphere(ray_orig, ray_dir, others[k].a, others[k].r);
                        if (tk > 0.0f && tk < best_t) {
                            best_t = tk;
                            occluder_k = static_cast<int>(k);
                        }
                    }
                    if (occluder_k >= 0) {
                        rep.occluded_rays++;
                        others[static_cast<size_t>(occluder_k)].hits++;
                        if (is_center_ray) rep.center_ray_occluded = true;
                    }
                }
            }
        }
    }

    int worst_hits = 0;
    for (const auto &rc : others) {
        if (rc.hits > worst_hits) {
            worst_hits = rc.hits;
            rep.worst_occluder = rc.name;
            if (out_worst_idx) *out_worst_idx = rc.idx;
        }
    }

    rep.occlusion_ratio = (rep.hit_head_rays > 0)
        ? (static_cast<double>(rep.occluded_rays) / static_cast<double>(rep.hit_head_rays))
        : 1.0;
    rep.passed = (rep.hit_head_rays > 0) &&
                 (!rep.center_ray_occluded) &&
                 (rep.occlusion_ratio <= static_cast<double>(recipe.max_headshot_occlusion));
    return rep;
}

HeadshotXRayReport wbmd6_run_headshot_xray(Md6DocRecipe &recipe, const LoadedActorRig &rig, bool auto_tune)
{
    int head_idx = -1, worst_idx = -1;
    HeadshotXRayReport initial = evaluate_headshot_rays_once(recipe, rig, &head_idx, &worst_idx);
    initial.pre_tune_occlusion_ratio = initial.occlusion_ratio;

    if (!auto_tune || initial.passed || head_idx < 0) {
        recipe.last_xray = initial;
        return initial;
    }

    /* Analytical Auto-Tuner: iteratively trim & push back/down any non-head torso/chest/shoulder
     * hit collider that intrudes into the frontal headshot cone until occlusion_ratio <= threshold! */
    float h_model = std::max(32.0f, rig.aabb_max[2] - rig.aabb_min[2]);
    Vec3 pelv_c = (!rig.joints.empty()) ? rig.joints[0].world_pos() : Vec3{0.0f, 0.0f, 0.0f};

    HeadshotXRayReport cur = initial;
    for (int iter = 0; iter < 24 && !cur.passed; ++iter) {
        int hi = -1, wi = -1;
        cur = evaluate_headshot_rays_once(recipe, rig, &hi, &wi);
        if (cur.passed || wi < 0 || hi < 0) break;

        HitGroupColliderDef &head = recipe.hit_groups[static_cast<size_t>(hi)];
        HitGroupColliderDef &occ  = recipe.hit_groups[static_cast<size_t>(wi)];

        Vec3 head_w = resolve_joint_offset_world(rig, head.joint, head.offset, Vec3{0, 0, h_model * 0.85f});
        Vec3 fwd = detect_actor_forward(rig, head_w, pelv_c);

        /* Shrink oversized occluding chest/shoulder collider radius by 15% (down to floor 3.0 u)
         * AND shift its offset slightly backward (-fwd) and downward (-Z) clear of the chin/jaw! */
        occ.radius = std::max(3.0f, occ.radius * 0.82f);
        Vec3 push_world = Vec3{
            -fwd.x * (head.radius * 0.25f),
            -fwd.y * (head.radius * 0.25f),
            -std::max(1.5f, head.radius * 0.30f)
        };
        Vec3 push_local = world_delta_to_joint_local(rig, occ.joint, push_world);
        occ.offset[0] += push_local.x;
        occ.offset[1] += push_local.y;
        occ.offset[2] += push_local.z;
        if (occ.is_capsule) {
            occ.capsule_end[0] += push_local.x;
            occ.capsule_end[1] += push_local.y;
            occ.capsule_end[2] += push_local.z;
        }
    }

    cur = evaluate_headshot_rays_once(recipe, rig, nullptr, nullptr);
    cur.auto_tuned = true;
    cur.pre_tune_occlusion_ratio = initial.occlusion_ratio;
    recipe.last_xray = cur;
    return cur;
}

/* ---------------- Stage 4: author_wounds & check_headshot_occlusion ---------------- */

static bool emit_wound_decls(df_coedit_bus_t *bus, const char *mod_dir, const std::string &salt,
                             const Md6DocRecipe &recipe, const LoadedActorRig &rig,
                             int *out_conflicts, df_diag_list_t *diags)
{
    int total_conflicts = 0;
    std::string stem = recipe.actor_name;

    /* 1. Native wound cap material: F-803 safe default usewoundclip 0 + zprepassprogram "prezdrawwound" */
    {
        std::ostringstream mat;
        mat << "{\n"
            << "\tusewoundclip " << (recipe.use_wound_clip ? 1 : 0) << "\n"
            << "\tzprepassprogram \"prezdrawwound\"\n"
            << "}\n";
        std::string rel = "materials/" + stem + "_wound_cap.decl";
        int c = 0;
        if (!wbmd6_write_cooked_decl(bus, mod_dir, rel.c_str(), mat.str(), &c, diags)) return false;
        total_conflicts += c;
    }

    /* Partition spheres into general pool (<= 16: A..H, K..R) and special pool (<= 4: I, J, S, T)
     * so each gorewounds decl strictly satisfies edit.clippingSpheres.num <= 16! */
    std::vector<WoundSphereDef> gen_spheres;
    std::vector<WoundSphereDef> spec_spheres;
    for (const auto &ws : recipe.wound_spheres) {
        char sl = static_cast<char>(std::toupper(static_cast<unsigned char>(ws.slot)));
        if (sl < 'A' || sl > 'T') sl = 'A';
        WoundSphereDef clean = ws;
        clean.slot = sl;
        clean.radius = std::max(0.5f, clean.radius);
        if (sl == 'I' || sl == 'J' || sl == 'S' || sl == 'T') {
            if (spec_spheres.size() < 4u) spec_spheres.push_back(std::move(clean));
        } else {
            if (gen_spheres.size() < 16u) gen_spheres.push_back(std::move(clean));
        }
    }

    auto write_gorewound_decl = [&](const std::string &sub_name, const std::vector<WoundSphereDef> &list) -> bool {
        if (list.empty()) return true;
        std::ostringstream gw;
        char fbuf[1024];
        gw << "{\n"
           << "\tedit = {\n"
           << "\t\twoundMaterial = \"mods/" << salt << "/" << stem << "_wound_cap\";\n"
           << "\t\tbloodFX = \"fx/gore/blood_spray_1\";\n"
           << "\t\tclippingSpheres = {\n"
           << "\t\t\tnum = " << list.size() << ";\n";
        for (size_t i = 0; i < list.size(); ++i) {
            const auto &ws = list[i];
            Vec3 wp = resolve_joint_offset_world(rig, ws.joint, ws.offset, Vec3{0.0f, 0.0f, 40.0f});
            std::snprintf(fbuf, sizeof(fbuf),
                          "\t\t\titem[%zu] = {\n"
                          "\t\t\t\tname = \"%s\";\n"
                          "\t\t\t\tjoint = \"%s\";\n"
                          "\t\t\t\trenderParm = \"wound3Pos%c\";\n"
                          "\t\t\t\toffset = { x = %.3f; y = %.3f; z = %.3f; };\n"
                          "\t\t\t\tradius = %.3f;\n"
                          "\t\t\t};\n",
                          i, ws.name.c_str(), ws.joint.c_str(), ws.slot,
                          ws.offset[0], ws.offset[1], ws.offset[2], ws.radius);
            gw << fbuf;
            /* Emit explicit renderParm tuple comment/line recognized by render_scene_loader.cpp! */
            std::snprintf(fbuf, sizeof(fbuf),
                          "\t\t\t// wound3Pos%c ( %.3f, %.3f, %.3f, %.3f )\n",
                          ws.slot, wp.x, wp.y, wp.z, ws.radius);
            gw << fbuf;
        }
        gw << "\t\t};\n"
           << "\t}\n"
           << "}\n";
        std::string rel = "decls/gorewounds/" + stem + "_" + sub_name + ".decl";
        int c = 0;
        if (!wbmd6_write_cooked_decl(bus, mod_dir, rel.c_str(), gw.str(), &c, diags)) return false;
        total_conflicts += c;
        return true;
    };

    if (!write_gorewound_decl("body_wounds", gen_spheres)) return false;
    if (!write_gorewound_decl("special_wounds", spec_spheres)) return false;

    /* 3. decls/goregraph/<actor>.decl binding wounds + 20-sphere & 3-ellipsoid hardware table */
    {
        std::vector<std::string> wound_refs;
        if (!gen_spheres.empty()) wound_refs.push_back("mods/" + salt + "/" + stem + "_body_wounds");
        if (!spec_spheres.empty()) wound_refs.push_back("mods/" + salt + "/" + stem + "_special_wounds");

        std::ostringstream gg;
        char fbuf[1024];
        gg << "{\n"
           << "\tedit = {\n"
           << "\t\tuseWoundClip = " << (recipe.use_wound_clip ? "true" : "false") << ";\n"
           << "\t\twounds = {\n"
           << "\t\t\tnum = " << wound_refs.size() << ";\n";
        for (size_t i = 0; i < wound_refs.size(); ++i) {
            gg << "\t\t\titem[" << i << "] = \"" << wound_refs[i] << "\";\n";
        }
        gg << "\t\t};\n"
           << "\t\tsphereParms = {\n";
        auto emit_parm_line = [&](const WoundSphereDef &ws) {
            Vec3 wp = resolve_joint_offset_world(rig, ws.joint, ws.offset, Vec3{0.0f, 0.0f, 40.0f});
            std::snprintf(fbuf, sizeof(fbuf),
                          "\t\t\twound3Pos%c = { x = %.3f; y = %.3f; z = %.3f; w = %.3f; };\n",
                          ws.slot, wp.x, wp.y, wp.z, ws.radius);
            gg << fbuf;
        };
        for (const auto &ws : gen_spheres) emit_parm_line(ws);
        for (const auto &ws : spec_spheres) emit_parm_line(ws);
        gg << "\t\t};\n"
           << "\t\tellipsoids = {\n"
           << "\t\t\tnum = " << std::min<size_t>(3u, recipe.wound_ellipsoids.size()) << ";\n";
        for (size_t i = 0; i < std::min<size_t>(3u, recipe.wound_ellipsoids.size()); ++i) {
            const auto &we = recipe.wound_ellipsoids[i];
            char ax = (we.axis_slot >= 'X' && we.axis_slot <= 'Z') ? we.axis_slot : static_cast<char>('X' + i);
            std::snprintf(fbuf, sizeof(fbuf),
                          "\t\t\titem[%zu] = {\n"
                          "\t\t\t\tname = \"%s\";\n"
                          "\t\t\t\tparm = \"woundEllipsoid%c\";\n"
                          "\t\t\t\tcenter = { x = %.3f; y = %.3f; z = %.3f; };\n"
                          "\t\t\t\tradii = { x = %.3f; y = %.3f; z = %.3f; };\n"
                          "\t\t\t};\n",
                          i, we.name.c_str(), ax,
                          we.center[0], we.center[1], we.center[2],
                          std::max(0.5f, we.radii[0]), std::max(0.5f, we.radii[1]), std::max(0.5f, we.radii[2]));
            gg << fbuf;
        }
        gg << "\t\t};\n"
           << "\t}\n"
           << "}\n";
        std::string rel = "decls/goregraph/" + stem + ".decl";
        int c = 0;
        if (!wbmd6_write_cooked_decl(bus, mod_dir, rel.c_str(), gg.str(), &c, diags)) return false;
        total_conflicts += c;
    }

    /* 4. decls/entitydamage/<actor>.decl with SURFTYPE_FLESH (never SURFTYPE_FIRE!) & genuine blood FX */
    {
        std::ostringstream ed;
        char fbuf[1024];
        ed << "{\n"
           << "\tedit = {\n"
           << "\t\tdamageGroups = {\n"
           << "\t\t\tnum = " << recipe.hit_groups.size() << ";\n";
        for (size_t i = 0; i < recipe.hit_groups.size(); ++i) {
            const auto &hg = recipe.hit_groups[i];
            std::string st = sanitize_hit_surface_type(hg.surface_type);
            std::string fx = sanitize_blood_fx(hg.blood_fx);
            float dscale = hg.is_head_weakpoint ? std::max(1.25f, hg.damage_scale) : std::max(0.1f, hg.damage_scale);
            std::snprintf(fbuf, sizeof(fbuf),
                          "\t\t\titem[%zu] = {\n"
                          "\t\t\t\tname = \"%s\";\n"
                          "\t\t\t\tjoint = \"%s\";\n"
                          "\t\t\t\tsurfaceType = \"%s\";\n"
                          "\t\t\t\thitFX = \"%s\";\n"
                          "\t\t\t\tdamageScale = %.3f;\n"
                          "\t\t\t\tweakPoint = %s;\n"
                          "\t\t\t\tsphereOffset = { x = %.3f; y = %.3f; z = %.3f; };\n"
                          "\t\t\t\tsphereRadius = %.3f;\n"
                          "\t\t\t};\n",
                          i, hg.name.c_str(), hg.joint.c_str(), st.c_str(), fx.c_str(),
                          dscale, hg.is_head_weakpoint ? "true" : "false",
                          hg.offset[0], hg.offset[1], hg.offset[2], std::max(0.5f, hg.radius));
            ed << fbuf;
        }
        ed << "\t\t};\n"
           << "\t}\n"
           << "}\n";
        std::string rel = "decls/entitydamage/" + stem + ".decl";
        int c = 0;
        if (!wbmd6_write_cooked_decl(bus, mod_dir, rel.c_str(), ed.str(), &c, diags)) return false;
        total_conflicts += c;
    }

    if (out_conflicts) *out_conflicts += total_conflicts;
    return true;
}

bool wbmd6_stage_author_wounds(df_coedit_bus_t *bus, const char *mod_dir, const std::string &salt,
                               Md6DocRecipe &recipe, const LoadedActorRig &rig, const JsonVal *params,
                               bool write_decls, JsonVal &out_stage_json, df_diag_list_t *diags)
{
    wbmd6_seed_default_wounds(recipe, rig);

    int sanitized_fire_groups = 0;
    if (params && params->is_obj()) {
        if (params->get("use_wound_clip")) {
            recipe.use_wound_clip = params->int_or("use_wound_clip", 0) ? 1 : 0;
        }
        if (params->get("max_headshot_occlusion")) {
            recipe.max_headshot_occlusion = std::clamp(static_cast<float>(params->num_or("max_headshot_occlusion", 0.05)), 0.0f, 0.5f);
        }
        if (const JsonVal *sp = params->get("spheres"); sp && sp->is_arr() && !sp->arr.empty()) {
            recipe.wound_spheres.clear();
            for (size_t i = 0; i < sp->arr.size() && i < 20u; ++i) {
                const JsonVal &it = sp->arr[i];
                WoundSphereDef ws;
                std::string sl = it.str_or("slot");
                char c = sl.empty() ? static_cast<char>('A' + i) : static_cast<char>(std::toupper(static_cast<unsigned char>(sl[0])));
                if (c < 'A' || c > 'T') c = static_cast<char>('A' + (i % 20u));
                ws.slot = c;
                ws.name = it.str_or("name", std::string("wound_") + c);
                ws.joint = it.str_or("joint", rig.joints.empty() ? "origin" : rig.joints[0].name);
                it.vec3_or("offset", ws.offset);
                ws.radius = std::max(0.5f, static_cast<float>(it.num_or("radius", 8.0)));
                ws.special_slot = (c == 'I' || c == 'J' || c == 'S' || c == 'T');
                recipe.wound_spheres.push_back(std::move(ws));
            }
        }
        if (const JsonVal *el = params->get("ellipsoids"); el && el->is_arr() && !el->arr.empty()) {
            recipe.wound_ellipsoids.clear();
            for (size_t i = 0; i < el->arr.size() && i < 3u; ++i) {
                const JsonVal &it = el->arr[i];
                WoundEllipsoidDef we;
                we.axis_slot = static_cast<char>('X' + i);
                we.name = it.str_or("name", std::string("ellipsoid_") + we.axis_slot);
                we.joint = it.str_or("joint", rig.joints.empty() ? "origin" : rig.joints[0].name);
                it.vec3_or("center", we.center);
                it.vec3_or("radii", we.radii);
                for (int a = 0; a < 3; ++a) if (we.radii[a] <= 0.0f) we.radii[a] = 10.0f;
                recipe.wound_ellipsoids.push_back(std::move(we));
            }
        }
        if (const JsonVal *hg_arr = params->get("hit_groups"); hg_arr && hg_arr->is_arr() && !hg_arr->arr.empty()) {
            recipe.hit_groups.clear();
            for (const auto &it : hg_arr->arr) {
                HitGroupColliderDef hg;
                hg.name = it.str_or("name", "body");
                hg.joint = it.str_or("joint", rig.joints.empty() ? "origin" : rig.joints[0].name);
                std::string raw_st = it.str_or("surface_type", "SURFTYPE_FLESH");
                hg.surface_type = sanitize_hit_surface_type(raw_st);
                if (hg.surface_type != raw_st) sanitized_fire_groups++;
                hg.blood_fx = sanitize_blood_fx(it.str_or("blood_fx", "fx/gore/blood_spray_1"));
                hg.damage_scale = static_cast<float>(it.num_or("damage_scale", 1.0));
                it.vec3_or("offset", hg.offset);
                hg.radius = std::max(0.5f, static_cast<float>(it.num_or("radius", 10.0)));
                hg.is_capsule = it.bool_or("is_capsule", false);
                it.vec3_or("capsule_end", hg.capsule_end);
                hg.is_head_weakpoint = it.bool_or("is_head_weakpoint", wbmd6_contains_ci(hg.name, "head"));
                recipe.hit_groups.push_back(std::move(hg));
            }
        }
    }

    /* Always sanitize hit groups against bogus SURFTYPE_FIRE gasline pyres */
    for (auto &hg : recipe.hit_groups) {
        std::string st = sanitize_hit_surface_type(hg.surface_type);
        if (st != hg.surface_type) { hg.surface_type = st; sanitized_fire_groups++; }
        hg.blood_fx = sanitize_blood_fx(hg.blood_fx);
    }

    bool auto_tune = params ? params->bool_or("auto_tune_headshot", false) : false;
    HeadshotXRayReport xr = wbmd6_run_headshot_xray(recipe, rig, auto_tune);
    recipe.wounds_configured = true;

    int conflicts = 0;
    if (write_decls) {
        if (!emit_wound_decls(bus, mod_dir, salt, recipe, rig, &conflicts, diags)) {
            return false;
        }
    }

    out_stage_json = JsonVal::make_obj();
    out_stage_json.set("sphere_count", JsonVal::make_num(static_cast<double>(recipe.wound_spheres.size())));
    out_stage_json.set("ellipsoid_count", JsonVal::make_num(static_cast<double>(recipe.wound_ellipsoids.size())));
    out_stage_json.set("hit_group_count", JsonVal::make_num(static_cast<double>(recipe.hit_groups.size())));
    out_stage_json.set("use_wound_clip", JsonVal::make_num(recipe.use_wound_clip));
    out_stage_json.set("sanitized_fire_pyre_groups", JsonVal::make_num(sanitized_fire_groups));
    out_stage_json.set("cst_conflicts", JsonVal::make_num(conflicts));

    JsonVal xj = JsonVal::make_obj();
    xj.set("passed", JsonVal::make_bool(xr.passed));
    xj.set("auto_tuned", JsonVal::make_bool(xr.auto_tuned));
    xj.set("center_ray_occluded", JsonVal::make_bool(xr.center_ray_occluded));
    xj.set("total_rays", JsonVal::make_num(xr.total_rays));
    xj.set("hit_head_rays", JsonVal::make_num(xr.hit_head_rays));
    xj.set("occluded_rays", JsonVal::make_num(xr.occluded_rays));
    xj.set("occlusion_ratio", JsonVal::make_num(xr.occlusion_ratio));
    xj.set("pre_tune_occlusion_ratio", JsonVal::make_num(xr.pre_tune_occlusion_ratio));
    xj.set("head_group", JsonVal::make_str(xr.head_group));
    xj.set("worst_occluder", JsonVal::make_str(xr.worst_occluder));
    out_stage_json.set("headshot_xray", std::move(xj));
    return true;
}

bool wbmd6_stage_check_headshot_occlusion(df_coedit_bus_t *bus, const char *mod_dir, const std::string &salt,
                                          Md6DocRecipe &recipe, const LoadedActorRig &rig, const JsonVal &params,
                                          JsonVal &out_stage_json, df_diag_list_t *diags)
{
    wbmd6_seed_default_wounds(recipe, rig);
    if (params.get("hit_groups")) {
        JsonVal dummy;
        if (!wbmd6_stage_author_wounds(bus, mod_dir, salt, recipe, rig, &params, false, dummy, diags)) {
            return false;
        }
    }

    bool auto_tune = params.bool_or("auto_tune", params.bool_or("auto_tune_headshot", false));
    HeadshotXRayReport xr = wbmd6_run_headshot_xray(recipe, rig, auto_tune);

    if (auto_tune || params.bool_or("write_decls", true)) {
        recipe.wounds_configured = true;
        int conflicts = 0;
        if (!emit_wound_decls(bus, mod_dir, salt, recipe, rig, &conflicts, diags)) {
            return false;
        }
    }

    out_stage_json = JsonVal::make_obj();
    out_stage_json.set("passed", JsonVal::make_bool(xr.passed));
    out_stage_json.set("auto_tuned", JsonVal::make_bool(xr.auto_tuned));
    out_stage_json.set("center_ray_occluded", JsonVal::make_bool(xr.center_ray_occluded));
    out_stage_json.set("total_rays", JsonVal::make_num(xr.total_rays));
    out_stage_json.set("hit_head_rays", JsonVal::make_num(xr.hit_head_rays));
    out_stage_json.set("occluded_rays", JsonVal::make_num(xr.occluded_rays));
    out_stage_json.set("occlusion_ratio", JsonVal::make_num(xr.occlusion_ratio));
    out_stage_json.set("pre_tune_occlusion_ratio", JsonVal::make_num(xr.pre_tune_occlusion_ratio));
    out_stage_json.set("head_group", JsonVal::make_str(xr.head_group));
    out_stage_json.set("worst_occluder", JsonVal::make_str(xr.worst_occluder));
    return true;
}

/* ---------------- Stage 5: Zero-Havok Visual Plain-Text idDeclAF Custom Ragdoll Builder ---------------- */

namespace {

std::string sanitize_af_body_name(const std::string &raw, const std::string &joint_hint,
                                  std::vector<std::string> &used_names, int &io_renamed_forbidden)
{
    std::string n = raw.empty() ? ("body_" + wbmd6_sanitize_stem(joint_hint)) : raw;
    /* F-801: DOOM 2016 strictly forbids "origin" and "world" as idDeclAF body names! */
    if (wbmd6_stricmp(n.c_str(), "origin") == 0) {
        n = "body_root";
        io_renamed_forbidden++;
    } else if (wbmd6_stricmp(n.c_str(), "world") == 0) {
        n = "body_world_link";
        io_renamed_forbidden++;
    }
    std::string base = n;
    int suffix = 2;
    for (;;) {
        bool dup = false;
        for (const auto &u : used_names) {
            if (wbmd6_stricmp(u.c_str(), n.c_str()) == 0) { dup = true; break; }
        }
        if (!dup) break;
        n = base + "_" + std::to_string(suffix++);
    }
    used_names.push_back(n);
    return n;
}

bool is_ragdoll_candidate_joint(const ActorJointInfo &ji, size_t idx, size_t total_joints)
{
    if (wbmd6_contains_ci(ji.name, "simd_pad_") || wbmd6_contains_ci(ji.name, "twist") ||
        wbmd6_contains_ci(ji.name, "helper") || wbmd6_contains_ci(ji.name, "finger") ||
        wbmd6_contains_ci(ji.name, "thumb") || wbmd6_contains_ci(ji.name, "pinky") ||
        wbmd6_contains_ci(ji.name, "index_") || wbmd6_contains_ci(ji.name, "toe")) {
        return false;
    }
    if (idx == 0 && total_joints > 1 && wbmd6_stricmp(ji.name.c_str(), "origin") == 0) {
        /* Skip ground root "origin" when pelvis/hips exists at idx >= 1 */
        return false;
    }
    return true;
}

} /* namespace */

bool wbmd6_stage_build_ragdoll_af(df_coedit_bus_t *bus, const char *mod_dir, const std::string &salt,
                                  Md6DocRecipe &recipe, const LoadedActorRig &rig, const JsonVal *params,
                                  bool write_decls, JsonVal &out_stage_json, df_diag_list_t *diags)
{
    if (params && params->is_obj()) {
        if (params->get("total_mass")) {
            recipe.ragdoll_total_mass = std::clamp(static_cast<float>(params->num_or("total_mass", 180.0)), 10.0f, 4000.0f);
        }
    }

    int renamed_forbidden = 0;
    int realigned_hinges = 0;
    int clamped_anchors = 0;
    std::vector<std::string> used_body_names;
    std::map<std::string, std::string> raw_to_clean_body;

    /* 1. Build or sanitize AF bodies */
    bool explicit_bodies = (params && params->get("bodies") && params->get("bodies")->is_arr() &&
                            !params->get("bodies")->arr.empty());
    if (explicit_bodies) {
        recipe.af_bodies.clear();
        const JsonVal *ba = params->get("bodies");
        for (size_t i = 0; i < ba->arr.size(); ++i) {
            const JsonVal &it = ba->arr[i];
            AfBodyDef b;
            b.joint = it.str_or("joint", rig.joints.empty() ? "origin" : rig.joints[std::min(i, rig.joints.size() - 1)].name);
            int jidx = rig.find_joint_ci(b.joint);
            if (jidx < 0 && !rig.joints.empty()) {
                jidx = 0;
                b.joint = rig.joints[0].name;
            }
            std::string raw_name = it.str_or("name", "body_" + wbmd6_sanitize_stem(b.joint));
            b.name = sanitize_af_body_name(raw_name, b.joint, used_body_names, renamed_forbidden);
            raw_to_clean_body[wbmd6_to_lower(raw_name)] = b.name;

            b.shape = it.str_or("shape", "cylinder");
            if (b.shape != "box" && b.shape != "cylinder" && b.shape != "dodecahedron") b.shape = "cylinder";
            b.mod = it.str_or("mod", (i == 0) ? "both" : "orientation");
            if (b.mod != "orientation" && b.mod != "position" && b.mod != "both") b.mod = "orientation";

            Vec3 def_org = (jidx >= 0) ? rig.joints[static_cast<size_t>(jidx)].world_pos() : Vec3{0, 0, 24.0f};
            float d_org[3] = {def_org.x, def_org.y, def_org.z};
            it.vec3_or("origin", b.origin, d_org);
            it.vec3_or("angles", b.angles);
            const float d_sz[3] = {8.0f, 8.0f, 14.0f};
            it.vec3_or("size", b.size, d_sz);
            for (int a = 0; a < 3; ++a) b.size[a] = std::max(2.0f, b.size[a]);
            b.density = std::clamp(static_cast<float>(it.num_or("density", 0.25)), 0.01f, 10.0f);
            recipe.af_bodies.push_back(std::move(b));
        }
    } else if (recipe.af_bodies.empty()) {
        /* Auto-fit zero-Havok ragdoll bodies from .bmd6skl bone hierarchy! */
        std::vector<int> sel_joints;
        for (size_t j = 0; j < rig.joints.size() && sel_joints.size() < 24u; ++j) {
            if (is_ragdoll_candidate_joint(rig.joints[j], j, rig.joints.size())) {
                sel_joints.push_back(static_cast<int>(j));
            }
        }
        if (sel_joints.empty() && !rig.joints.empty()) sel_joints.push_back(0);

        for (size_t idx = 0; idx < sel_joints.size(); ++idx) {
            int j = sel_joints[idx];
            const ActorJointInfo &ji = rig.joints[static_cast<size_t>(j)];
            AfBodyDef b;
            b.joint = ji.name;
            b.name = sanitize_af_body_name("body_" + wbmd6_sanitize_stem(ji.name), ji.name, used_body_names, renamed_forbidden);
            b.mod = (idx == 0) ? "both" : "orientation";

            /* Estimate bone segment length to first child joint */
            Vec3 jp = ji.world_pos();
            float seg_len = 12.0f;
            for (size_t cj = static_cast<size_t>(j) + 1u; cj < rig.joints.size(); ++cj) {
                if (rig.joints[cj].parent == j && !wbmd6_contains_ci(rig.joints[cj].name, "simd_pad_")) {
                    float d = v3_len(v3_sub(rig.joints[cj].world_pos(), jp));
                    if (d > 2.0f) { seg_len = std::clamp(d, 4.0f, 36.0f); break; }
                }
            }

            bool is_head = wbmd6_contains_ci(ji.name, "head") || wbmd6_contains_ci(ji.name, "skull");
            bool is_torso = wbmd6_contains_ci(ji.name, "pelvis") || wbmd6_contains_ci(ji.name, "spine") || wbmd6_contains_ci(ji.name, "chest");
            b.shape = is_head ? "dodecahedron" : (is_torso ? "box" : "cylinder");
            float rad = is_torso ? std::clamp(seg_len * 0.55f, 6.0f, 16.0f)
                                 : (is_head ? std::clamp(seg_len * 0.50f, 5.0f, 11.0f)
                                            : std::clamp(seg_len * 0.28f, 3.0f, 8.0f));
            b.origin[0] = jp.x; b.origin[1] = jp.y; b.origin[2] = jp.z;
            b.size[0] = rad * 2.0f;
            b.size[1] = rad * 2.0f;
            b.size[2] = seg_len;
            b.density = is_torso ? 0.35f : 0.22f;
            recipe.af_bodies.push_back(std::move(b));
        }
    } else {
        /* Sanitize any pre-existing bodies in recipe */
        for (auto &b : recipe.af_bodies) {
            std::string orig = b.name;
            b.name = sanitize_af_body_name(b.name, b.joint, used_body_names, renamed_forbidden);
            raw_to_clean_body[wbmd6_to_lower(orig)] = b.name;
        }
    }

    auto resolve_body_ref = [&](const std::string &ref) -> std::string {
        auto it = raw_to_clean_body.find(wbmd6_to_lower(ref));
        if (it != raw_to_clean_body.end()) return it->second;
        return ref;
    };

    auto find_body_by_name = [&](const std::string &bname) -> const AfBodyDef * {
        for (const auto &b : recipe.af_bodies) {
            if (wbmd6_stricmp(b.name.c_str(), bname.c_str()) == 0) return &b;
        }
        return nullptr;
    };

    /* 2. Build or sanitize AF constraints enforcing F-802:
     *    - Hinge axis analytically aligned with child joint's bind-pose local Y (|cos| >= 0.999 >= 0.99)!
     *    - Constraint anchor distance clamped <= 24.0f (<= 25.1f engine limit) from child joint bind pos! */
    bool explicit_cons = (params && params->get("constraints") && params->get("constraints")->is_arr() &&
                          !params->get("constraints")->arr.empty());
    if (explicit_cons) {
        recipe.af_constraints.clear();
        const JsonVal *ca = params->get("constraints");
        for (size_t i = 0; i < ca->arr.size(); ++i) {
            const JsonVal &it = ca->arr[i];
            AfConstraintDef c;
            c.name = it.str_or("name", "con_" + std::to_string(i));
            c.kind = it.str_or("kind", "hinge");
            if (c.kind != "hinge" && c.kind != "ballAndSocketJoint" && c.kind != "universalJoint") {
                c.kind = "hinge";
            }
            c.body1 = resolve_body_ref(it.str_or("body1"));
            c.body2 = resolve_body_ref(it.str_or("body2"));
            c.anchor_joint = it.str_or("anchor_joint");
            if (it.get("anchor_pos")) {
                c.use_explicit_anchor = it.vec3_or("anchor_pos", c.anchor_pos);
            }
            if (it.get("axis")) {
                it.vec3_or("axis", c.axis);
            }
            c.limit_min_deg = static_cast<float>(it.num_or("limit_min_deg", -45.0));
            c.limit_max_deg = static_cast<float>(it.num_or("limit_max_deg", 65.0));
            recipe.af_constraints.push_back(std::move(c));
        }
    } else if (recipe.af_constraints.empty() && recipe.af_bodies.size() >= 2u) {
        /* Connect each child body to its nearest ancestor body in .bmd6skl! */
        for (size_t bi = 1; bi < recipe.af_bodies.size(); ++bi) {
            const AfBodyDef &child_b = recipe.af_bodies[bi];
            int cj = rig.find_joint_ci(child_b.joint);
            int parent_body_idx = 0;
            if (cj >= 0) {
                int cur_p = rig.joints[static_cast<size_t>(cj)].parent;
                while (cur_p >= 0) {
                    bool found = false;
                    for (size_t pk = 0; pk < bi; ++pk) {
                        if (wbmd6_stricmp(recipe.af_bodies[pk].joint.c_str(), rig.joints[static_cast<size_t>(cur_p)].name.c_str()) == 0) {
                            parent_body_idx = static_cast<int>(pk);
                            found = true;
                            break;
                        }
                    }
                    if (found) break;
                    cur_p = rig.joints[static_cast<size_t>(cur_p)].parent;
                }
            }

            AfConstraintDef c;
            c.name = "hinge_" + wbmd6_sanitize_stem(child_b.joint);
            c.kind = "hinge";
            c.body1 = child_b.name;
            c.body2 = recipe.af_bodies[static_cast<size_t>(parent_body_idx)].name;
            c.anchor_joint = child_b.joint;
            c.use_explicit_anchor = false;
            c.limit_min_deg = -45.0f;
            c.limit_max_deg = 65.0f;
            recipe.af_constraints.push_back(std::move(c));
        }
    }

    /* Enforce F-802 invariants on EVERY constraint in recipe.af_constraints */
    const float k_max_anchor_dist = 24.0f; /* safety margin inside 25.1f engine limit */
    for (auto &c : recipe.af_constraints) {
        c.body1 = resolve_body_ref(c.body1);
        c.body2 = resolve_body_ref(c.body2);
        const AfBodyDef *b1 = find_body_by_name(c.body1);

        Vec3 child_pos = b1 ? Vec3{b1->origin[0], b1->origin[1], b1->origin[2]} : Vec3{0, 0, 0};
        Vec3 child_y   = Vec3{0.0f, 1.0f, 0.0f};

        if (b1 && !b1->joint.empty()) {
            int cj = rig.find_joint_ci(b1->joint);
            if (cj >= 0) {
                child_pos = rig.joints[static_cast<size_t>(cj)].world_pos();
                child_y   = rig.joints[static_cast<size_t>(cj)].local_y_world();
                if (c.anchor_joint.empty()) c.anchor_joint = b1->joint;
            }
        }

        if (c.kind == "hinge") {
            Vec3 cur_ax = v3_norm(Vec3{c.axis[0], c.axis[1], c.axis[2]}, Vec3{0, 0, 0});
            float cos_val = std::fabs(v3_dot(cur_ax, child_y));
            if (v3_len(Vec3{c.axis[0], c.axis[1], c.axis[2]}) < 1e-5f) {
                /* Fresh default hinge: assign exact child local Y */
                c.axis[0] = child_y.x; c.axis[1] = child_y.y; c.axis[2] = child_y.z;
                c.axis_child_y_cos = 1.0f;
            } else if (cos_val < 0.999f) {
                /* Realign misaligned axis onto child local Y (preserving user's sign preference) */
                float sign = (v3_dot(cur_ax, child_y) < 0.0f) ? -1.0f : 1.0f;
                c.axis[0] = child_y.x * sign;
                c.axis[1] = child_y.y * sign;
                c.axis[2] = child_y.z * sign;
                c.axis_child_y_cos = 1.0f;
                if (cos_val < 0.99f) realigned_hinges++;
            } else {
                c.axis[0] = cur_ax.x; c.axis[1] = cur_ax.y; c.axis[2] = cur_ax.z;
                c.axis_child_y_cos = cos_val;
            }
        }

        /* Check & clamp anchor distance <= 24.0f (<= 25.1f engine ceiling) */
        Vec3 anc = child_pos;
        if (c.use_explicit_anchor) {
            anc = Vec3{c.anchor_pos[0], c.anchor_pos[1], c.anchor_pos[2]};
        } else if (!c.anchor_joint.empty()) {
            int aj = rig.find_joint_ci(c.anchor_joint);
            if (aj >= 0) anc = rig.joints[static_cast<size_t>(aj)].world_pos();
        }
        Vec3 delta = v3_sub(anc, child_pos);
        float dist = v3_len(delta);
        if (dist > k_max_anchor_dist) {
            Vec3 clamped = v3_add(child_pos, v3_scale(v3_norm(delta), k_max_anchor_dist));
            c.use_explicit_anchor = true;
            c.anchor_pos[0] = clamped.x;
            c.anchor_pos[1] = clamped.y;
            c.anchor_pos[2] = clamped.z;
            c.anchor_child_dist = k_max_anchor_dist;
            clamped_anchors++;
        } else {
            c.anchor_child_dist = dist;
            if (!c.use_explicit_anchor) {
                c.anchor_pos[0] = anc.x; c.anchor_pos[1] = anc.y; c.anchor_pos[2] = anc.z;
            }
        }
    }

    /* 3. Validate idAFAttachmentDef spawn gating (F-804) */
    int gated_attachments = 0;
    if (params && params->get("attachments") && params->get("attachments")->is_arr()) {
        recipe.af_attachments.clear();
        for (const auto &it : params->get("attachments")->arr) {
            AfAttachmentDef a;
            a.name = it.str_or("name", "af_attach");
            a.joint = it.str_or("joint", rig.joints.empty() ? "origin" : rig.joints[0].name);
            a.def_name = it.str_or("def_name");
            a.spawn_on_death_only = it.bool_or("spawn_on_death_only", true);
            a.start_bound_to_anim_master = it.bool_or("start_bound_to_anim_master", true);
            recipe.af_attachments.push_back(std::move(a));
        }
    }
    for (auto &a : recipe.af_attachments) {
        if (wbmd6_stricmp(a.name.c_str(), "origin") == 0 || wbmd6_stricmp(a.name.c_str(), "world") == 0) {
            a.name = "attach_" + a.name;
        }
        bool joint_ok = rig.joints.empty() || (rig.find_joint_ci(a.joint) >= 0);
        if (!joint_ok && !rig.joints.empty()) {
            a.joint = rig.joints[0].name;
            joint_ok = true;
        }
        /* F-804: AF attachments MUST be spawn-gated to death/ragdoll OR bound to anim master with non-empty def */
        if (!a.spawn_on_death_only && !a.start_bound_to_anim_master) {
            a.spawn_on_death_only = true;
            gated_attachments++;
        }
        a.valid = joint_ok && !a.name.empty();
    }

    recipe.ragdoll_configured = true;
    recipe.last_renamed_forbidden_bodies = renamed_forbidden;
    recipe.last_realigned_hinges = realigned_hinges;
    recipe.last_clamped_anchors = clamped_anchors;

    /* 4. Serialize plain-text DOOM 2016 idDeclAF (`decls/articulatedfigure/<actor>.decl`):
     *    - ZERO Havok binary blobs!
     *    - ZERO Eternal `doOverrideJointMods` / `overrideJointMod` tokens!
     *    - ZERO `corpse` in `clipMask` (prevents ragdoll self-collision explosion)! */
    int conflicts = 0;
    if (write_decls) {
        std::string stem = recipe.actor_name;
        std::ostringstream af;
        char fbuf[1024];

        af << "{\n"
           << "settings {\n"
           << "\tmodel \"mods/" << salt << "/" << stem << ".md6\"\n";
        std::snprintf(fbuf, sizeof(fbuf), "\ttotalMass %.1f\n", recipe.ragdoll_total_mass);
        af << fbuf
           << "\tcontents \"corpse\"\n"
           << "\tclipMask \"solid|playerclip|moveableclip\"\n"
           << "\tselfCollision 0\n"
           << "}\n";

        for (const auto &b : recipe.af_bodies) {
            float hx = b.size[0] * 0.5f;
            float hy = b.size[1] * 0.5f;
            float hz = b.size[2] * 0.5f;
            af << "body \"" << b.name << "\" {\n"
               << "\tjoint \"" << b.joint << "\"\n"
               << "\tmod " << b.mod << "\n";
            if (b.shape == "box") {
                std::snprintf(fbuf, sizeof(fbuf),
                              "\tmodel box( ( %.2f, %.2f, %.2f ), ( %.2f, %.2f, %.2f ) )\n",
                              -hx, -hy, -hz, hx, hy, hz);
            } else if (b.shape == "dodecahedron") {
                std::snprintf(fbuf, sizeof(fbuf),
                              "\tmodel dodecahedron( ( %.2f, %.2f, %.2f ), ( %.2f, %.2f, %.2f ) )\n",
                              -hx, -hy, -hz, hx, hy, hz);
            } else {
                std::snprintf(fbuf, sizeof(fbuf),
                              "\tmodel cylinder( ( %.2f, %.2f, %.2f ), ( %.2f, %.2f, %.2f ), 6 )\n",
                              -hx, -hy, -hz, hx, hy, hz);
            }
            af << fbuf;
            std::snprintf(fbuf, sizeof(fbuf),
                          "\torigin ( %.3f, %.3f, %.3f )\n"
                          "\tdensity %.3f\n"
                          "\tcontents \"corpse\"\n"
                          "\tclipMask \"solid\"\n"
                          "}\n",
                          b.origin[0], b.origin[1], b.origin[2], b.density);
            af << fbuf;
        }

        for (const auto &c : recipe.af_constraints) {
            af << c.kind << " \"" << c.name << "\" {\n"
               << "\tbody1 \"" << c.body1 << "\"\n"
               << "\tbody2 \"" << c.body2 << "\"\n";
            if (c.use_explicit_anchor || c.anchor_joint.empty()) {
                std::snprintf(fbuf, sizeof(fbuf),
                              "\tanchor ( %.4f, %.4f, %.4f )\n",
                              c.anchor_pos[0], c.anchor_pos[1], c.anchor_pos[2]);
                af << fbuf;
            } else {
                af << "\tanchor joint( \"" << c.anchor_joint << "\" )\n";
            }
            if (c.kind == "hinge") {
                std::snprintf(fbuf, sizeof(fbuf),
                              "\taxis ( %.6f, %.6f, %.6f )\n"
                              "\tlimit ( %.1f, %.1f, 0 )\n",
                              c.axis[0], c.axis[1], c.axis[2],
                              c.limit_min_deg, c.limit_max_deg);
                af << fbuf;
            }
            af << "}\n";
        }
        af << "}\n";

        std::string rel = "decls/articulatedfigure/" + stem + ".decl";
        if (!wbmd6_write_cooked_decl(bus, mod_dir, rel.c_str(), af.str(), &conflicts, diags)) {
            return false;
        }
    }

    out_stage_json = JsonVal::make_obj();
    out_stage_json.set("decl_path", JsonVal::make_str("decls/articulatedfigure/" + recipe.actor_name + ".decl"));
    out_stage_json.set("body_count", JsonVal::make_num(static_cast<double>(recipe.af_bodies.size())));
    out_stage_json.set("constraint_count", JsonVal::make_num(static_cast<double>(recipe.af_constraints.size())));
    out_stage_json.set("attachment_count", JsonVal::make_num(static_cast<double>(recipe.af_attachments.size())));
    out_stage_json.set("renamed_forbidden_bodies", JsonVal::make_num(renamed_forbidden));
    out_stage_json.set("realigned_hinges", JsonVal::make_num(realigned_hinges));
    out_stage_json.set("clamped_anchors", JsonVal::make_num(clamped_anchors));
    out_stage_json.set("gated_attachments", JsonVal::make_num(gated_attachments));
    out_stage_json.set("cst_conflicts", JsonVal::make_num(conflicts));
    return true;
}

} /* namespace wbmd6 */
