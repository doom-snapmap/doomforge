/* wbwpn_solvers.cpp -- Analytical idQuat Hip-vs-ADS Iron-Sight Auto-Centering
 * Solver (solve_ads_sight) and Per-Frame Equip-to-Fire Barrel-Pitch Timeline
 * Solver (solve_barrel_pitch) over .bmd6skl + .bmd6anim + .md6.decl rigs.
 * Pure 7-bit ASCII.
 */
#include "wbwpn_internal.h"

#include <algorithm>
#include <cctype>

namespace wbwpn {

namespace {

struct Md6SocketDef {
    std::string name;
    std::string parent_joint;
    Vec3d local_offset{0.0, 0.0, 0.0};
    Quatd local_quat{0.0, 0.0, 0.0, 1.0};
    bool has_local_rot = false;
};

static bool contains_ci_str(const std::string &hay, const char *needle)
{
    if (!needle || !needle[0]) return false;
    std::string lh = to_lower_ascii(hay);
    std::string ln = to_lower_ascii(needle);
    return lh.find(ln) != std::string::npos;
}

static bool extract_quoted_tok(const char *s, std::string &out)
{
    out.clear();
    if (!s) return false;
    const char *q1 = std::strchr(s, '"');
    if (!q1) return false;
    const char *q2 = std::strchr(q1 + 1, '"');
    if (!q2) return false;
    out.assign(q1 + 1, static_cast<size_t>(q2 - (q1 + 1)));
    return true;
}

static int parse_tuple_doubles(const char *s, double *out_vals, int max_vals)
{
    if (!s || max_vals <= 0) return 0;
    const char *p = std::strchr(s, '(');
    p = p ? (p + 1) : s;
    int count = 0;
    while (*p && *p != ')' && *p != '}' && *p != ';' && count < max_vals) {
        while (*p && (std::isspace(static_cast<unsigned char>(*p)) || *p == ',' || *p == '=')) ++p;
        if (!*p || *p == ')' || *p == '}' || *p == ';') break;
        char *endp = nullptr;
        double v = std::strtod(p, &endp);
        if (!endp || endp == p) break;
        out_vals[count++] = v;
        p = endp;
    }
    return count;
}

static void parse_md6_decl_sockets(const std::string &txt, std::vector<Md6SocketDef> &out_sockets)
{
    out_sockets.clear();
    int depth = 0;
    int tag_depth = -1;
    Md6SocketDef cur{};
    size_t pos = 0;
    while (pos < txt.size()) {
        size_t eol = txt.find('\n', pos);
        std::string line = (eol == std::string::npos) ? txt.substr(pos) : txt.substr(pos, eol - pos);
        pos = (eol == std::string::npos) ? txt.size() : (eol + 1);

        size_t cmt = line.find("//");
        if (cmt != std::string::npos) line.erase(cmt);
        const char *s = line.c_str();
        while (*s && std::isspace(static_cast<unsigned char>(*s))) ++s;

        int opens = 0, closes = 0;
        bool in_q = false;
        for (const char *c = s; *c; ++c) {
            if (*c == '"') in_q = !in_q;
            else if (!in_q && *c == '{') opens++;
            else if (!in_q && *c == '}') closes++;
        }

        if (*s) {
            if (_strnicmp(s, "tag", 3) == 0 && (std::isspace(static_cast<unsigned char>(s[3])) || s[3] == '"') && opens > closes) {
                cur = Md6SocketDef{};
                extract_quoted_tok(s + 3, cur.name);
                tag_depth = depth + 1;
            } else if (tag_depth > 0 && _strnicmp(s, "parent", 6) == 0) {
                extract_quoted_tok(s + 6, cur.parent_joint);
            } else if (tag_depth > 0 && (_strnicmp(s, "offset", 6) == 0 || _strnicmp(s, "trans", 5) == 0)) {
                double v[3]{};
                int kw = (_strnicmp(s, "offset", 6) == 0) ? 6 : 5;
                if (parse_tuple_doubles(s + kw, v, 3) >= 3) {
                    cur.local_offset = Vec3d{v[0], v[1], v[2]};
                }
            } else if (tag_depth > 0 && _strnicmp(s, "rot", 3) == 0 &&
                       (std::isspace(static_cast<unsigned char>(s[3])) || s[3] == '(' || s[3] == '=')) {
                double v[4]{};
                int n = parse_tuple_doubles(s + 3, v, 4);
                if (n == 4) {
                    cur.local_quat = quat_canonical_norm(Quatd{v[0], v[1], v[2], v[3]});
                    cur.has_local_rot = true;
                }
            } else if (tag_depth > 0 && _strnicmp(s, "angles", 6) == 0 &&
                       (std::isspace(static_cast<unsigned char>(s[6])) || s[6] == '(' || s[6] == '=')) {
                double v[3]{};
                if (parse_tuple_doubles(s + 6, v, 3) >= 3) {
                    cur.local_quat = pyr_deg_to_quat(v[0], v[1], v[2]);
                    cur.has_local_rot = true;
                }
            }
        }

        depth += opens - closes;
        if (tag_depth > 0 && depth < tag_depth) {
            if (!cur.name.empty()) out_sockets.push_back(cur);
            cur = Md6SocketDef{};
            tag_depth = -1;
        }
    }
}

static void evaluate_fk_world_pose(const df_md6skl_parsed_t &skl,
                                   const uint8_t *anim_bytes, size_t anim_len,
                                   uint32_t frame_idx, uint32_t anim_num_frames,
                                   std::vector<Mat4d> &out_world_mats,
                                   std::vector<Mat3d> &out_world_rots)
{
    uint32_t nj = std::min<uint32_t>(skl.num_joints, 256u);
    out_world_mats.assign(nj, Mat4d{});
    out_world_rots.assign(nj, Mat3d{});
    if (nj == 0) return;

    float anim_q[256][4]{};
    float anim_t[256][3]{};
    uint8_t has_r[256]{};
    uint8_t has_t[256]{};

    if (anim_bytes && anim_len > 0 && anim_num_frames > 0) {
        uint32_t f = std::min<uint32_t>(frame_idx, anim_num_frames - 1u);
        df_diag_list_t ign{};
        df_diag_list_init(&ign);
        df_md6anim_decode_frame(anim_bytes, anim_len, f, nj, anim_q, anim_t, has_r, has_t, &ign);
        df_diag_list_free(&ign);
    }

    for (uint32_t j = 0; j < nj; ++j) {
        const df_md6skl_joint_t &sj = skl.joints[j];
        const float *qf = has_r[j] ? anim_q[j] : sj.local_quat;
        const float *tf = has_t[j] ? anim_t[j] : sj.local_trans;
        Vec3d sc{ sj.local_scale[0], sj.local_scale[1], sj.local_scale[2] };
        if (std::fabs(sc.x) < 1e-5 && std::fabs(sc.y) < 1e-5 && std::fabs(sc.z) < 1e-5) {
            sc = Vec3d{1.0, 1.0, 1.0};
        }
        Quatd qloc = quat_canonical_norm(Quatd{qf[0], qf[1], qf[2], qf[3]});
        Vec3d tloc{tf[0], tf[1], tf[2]};

        Mat4d loc_m = mat4_from_trs_d(tloc, qloc, sc);
        Mat3d loc_r = quat_to_mat3(qloc);

        if (sj.parent >= 0 && static_cast<uint32_t>(sj.parent) < j) {
            out_world_mats[j] = mat4_mul_d(out_world_mats[static_cast<size_t>(sj.parent)], loc_m);
            out_world_rots[j] = mat3_mul(out_world_rots[static_cast<size_t>(sj.parent)], loc_r);
        } else {
            out_world_mats[j] = loc_m;
            out_world_rots[j] = loc_r;
        }
    }
}

static int find_joint_by_name_or_hint(const df_md6skl_parsed_t &skl, const std::string &want,
                                      const char *const *hints, size_t hint_count)
{
    if (!want.empty()) {
        for (uint16_t j = 0; j < skl.num_joints; ++j) {
            if (_stricmp(skl.joints[j].name, want.c_str()) == 0) return static_cast<int>(j);
        }
        for (uint16_t j = 0; j < skl.num_joints; ++j) {
            if (contains_ci_str(skl.joints[j].name, want.c_str())) return static_cast<int>(j);
        }
    }
    for (size_t h = 0; h < hint_count; ++h) {
        for (uint16_t j = 0; j < skl.num_joints; ++j) {
            if (_stricmp(skl.joints[j].name, hints[h]) == 0) return static_cast<int>(j);
        }
    }
    for (size_t h = 0; h < hint_count; ++h) {
        for (uint16_t j = 0; j < skl.num_joints; ++j) {
            if (contains_ci_str(skl.joints[j].name, hints[h])) return static_cast<int>(j);
        }
    }
    return -1;
}

static bool resolve_socket_world(const df_md6skl_parsed_t &skl,
                                 const std::vector<Md6SocketDef> &sockets,
                                 const std::vector<Mat4d> &world_mats,
                                 const std::vector<Mat3d> &world_rots,
                                 const std::string &requested_name,
                                 const char *const *hints, size_t hint_count,
                                 Vec3d &out_pos, Mat3d &out_rot, std::string &out_resolved_name)
{
    /* 1. Check .md6.decl socket tags */
    const Md6SocketDef *matched_sock = nullptr;
    if (!requested_name.empty()) {
        for (const auto &sk : sockets) {
            if (_stricmp(sk.name.c_str(), requested_name.c_str()) == 0) {
                matched_sock = &sk;
                break;
            }
        }
    }
    if (!matched_sock) {
        for (size_t h = 0; h < hint_count && !matched_sock; ++h) {
            for (const auto &sk : sockets) {
                if (_stricmp(sk.name.c_str(), hints[h]) == 0 || contains_ci_str(sk.name, hints[h])) {
                    matched_sock = &sk;
                    break;
                }
            }
        }
    }
    if (matched_sock) {
        int pj = find_joint_by_name_or_hint(skl, matched_sock->parent_joint, nullptr, 0);
        if (pj < 0 && skl.num_joints > 0) pj = 0;
        if (pj >= 0 && static_cast<size_t>(pj) < world_mats.size()) {
            out_pos = mat4_transform_point_d(world_mats[static_cast<size_t>(pj)], matched_sock->local_offset);
            if (matched_sock->has_local_rot) {
                out_rot = mat3_mul(world_rots[static_cast<size_t>(pj)], quat_to_mat3(matched_sock->local_quat));
            } else {
                out_rot = world_rots[static_cast<size_t>(pj)];
            }
            out_resolved_name = matched_sock->name + "->" + skl.joints[pj].name;
            return true;
        }
    }

    /* 2. Check skeleton joints directly */
    int jidx = find_joint_by_name_or_hint(skl, requested_name, hints, hint_count);
    if (jidx >= 0 && static_cast<size_t>(jidx) < world_mats.size()) {
        const Mat4d &wm = world_mats[static_cast<size_t>(jidx)];
        out_pos = Vec3d{wm.m[3], wm.m[7], wm.m[11]};
        out_rot = world_rots[static_cast<size_t>(jidx)];
        out_resolved_name = skl.joints[jidx].name;
        return true;
    }
    return false;
}

static bool read_vec3_json(const JVal *v, Vec3d &out)
{
    if (!v) return false;
    if (v->is_arr() && v->arr.size() >= 3) {
        out.x = v->arr[0].num;
        out.y = v->arr[1].num;
        out.z = v->arr[2].num;
        return true;
    }
    if (v->is_obj()) {
        if (v->has("x") || v->has("y") || v->has("z")) {
            out.x = v->num_or("x", 0.0);
            out.y = v->num_or("y", 0.0);
            out.z = v->num_or("z", 0.0);
            return true;
        }
        if (v->has("pitch") || v->has("yaw") || v->has("roll")) {
            out.x = v->num_or("pitch", 0.0);
            out.y = v->num_or("yaw", 0.0);
            out.z = v->num_or("roll", 0.0);
            return true;
        }
    }
    return false;
}

static bool read_quat_json(const JVal *v, Quatd &out)
{
    if (!v) return false;
    if (v->is_arr() && v->arr.size() >= 4) {
        out = quat_canonical_norm(Quatd{v->arr[0].num, v->arr[1].num, v->arr[2].num, v->arr[3].num});
        return true;
    }
    if (v->is_obj() && (v->has("w") || v->has("x"))) {
        out = quat_canonical_norm(Quatd{
            v->num_or("x", 0.0),
            v->num_or("y", 0.0),
            v->num_or("z", 0.0),
            v->num_or("w", 1.0)
        });
        return true;
    }
    return false;
}

static JVal make_vec3_arr(Vec3d v)
{
    JVal a = JVal::make_arr();
    a.push(JVal::make_num(v.x));
    a.push(JVal::make_num(v.y));
    a.push(JVal::make_num(v.z));
    return a;
}

static JVal make_quat_arr(Quatd q)
{
    JVal a = JVal::make_arr();
    a.push(JVal::make_num(q.x));
    a.push(JVal::make_num(q.y));
    a.push(JVal::make_num(q.z));
    a.push(JVal::make_num(q.w));
    return a;
}

static void scan_files_ext_rec(const char *mod_dir, const std::string &rel_dir,
                               const char *ext_ci, std::vector<std::string> &out)
{
    if (!mod_dir || !mod_dir[0]) return;
    std::string abs_dir = rel_dir.empty() ? std::string(mod_dir) : join_win_path(mod_dir, rel_dir);
    std::string pat = abs_dir + "\\*";
    WIN32_FIND_DATAA fd;
    HANDLE h = FindFirstFileA(pat.c_str(), &fd);
    if (h == INVALID_HANDLE_VALUE) return;
    size_t elen = std::strlen(ext_ci);
    do {
        if (fd.cFileName[0] == '.') continue;
        std::string child_rel = rel_dir.empty() ? std::string(fd.cFileName) : (rel_dir + "/" + fd.cFileName);
        if (fd.dwFileAttributes & FILE_ATTRIBUTE_DIRECTORY) {
            scan_files_ext_rec(mod_dir, child_rel, ext_ci, out);
        } else {
            size_t fl = std::strlen(fd.cFileName);
            if (fl >= elen && _stricmp(fd.cFileName + (fl - elen), ext_ci) == 0) {
                out.push_back(child_rel);
            }
        }
    } while (FindNextFileA(h, &fd));
    FindClose(h);
}

static Mat3d build_orthonormal_basis_from_fwd_up(Vec3d fwd_hint, Vec3d up_hint)
{
    Vec3d f = v3_norm(fwd_hint, Vec3d{1.0, 0.0, 0.0});
    Vec3d l = v3_cross(up_hint, f);
    if (v3_len(l) < 1e-7) {
        Vec3d alt_up = (std::fabs(f.z) < 0.9) ? Vec3d{0.0, 0.0, 1.0} : Vec3d{0.0, 1.0, 0.0};
        l = v3_cross(alt_up, f);
    }
    l = v3_norm(l, Vec3d{0.0, 1.0, 0.0});
    Vec3d u = v3_norm(v3_cross(f, l), Vec3d{0.0, 0.0, 1.0});

    /* Columns 0, 1, 2 = [f, l, u] */
    Mat3d r;
    r.m[0] = f.x; r.m[1] = l.x; r.m[2] = u.x;
    r.m[3] = f.y; r.m[4] = l.y; r.m[5] = u.y;
    r.m[6] = f.z; r.m[7] = l.z; r.m[8] = u.z;
    return r;
}

static std::string resolve_abs_or_mod_path(const char *mod_dir, const std::string &path_in)
{
    if (path_in.empty()) return "";
    if ((path_in.size() >= 2 && path_in[1] == ':') || path_in[0] == '\\' || path_in[0] == '/') {
        if (file_exists_abs(path_in)) return path_in;
    }
    if (mod_dir && mod_dir[0]) {
        std::string cand = join_win_path(mod_dir, path_in);
        if (file_exists_abs(cand)) return cand;
    }
    return "";
}

static std::string stem_no_ext(const std::string &rel)
{
    std::string n = normalize_rel_path(rel);
    size_t sl = n.find_last_of('/');
    std::string base = (sl == std::string::npos) ? n : n.substr(sl + 1);
    size_t dot = base.find('.');
    return (dot == std::string::npos) ? base : base.substr(0, dot);
}

/* Patch or synthesize a rig .md6.decl with muzzle socket tag & equip readiness frame events */
static std::string patch_or_build_md6_decl_readiness(const std::string &existing_txt,
                                                     const std::string &mesh_rel_in_mod,
                                                     const std::string &anim_rel_in_mod,
                                                     const std::string &muzzle_joint,
                                                     uint32_t clamped_ready_frame)
{
    std::string anim_stem = stem_no_ext(anim_rel_in_mod);
    /* Format Rule-46 anim reference: if under animations/*.bmd6anim -> animations/<stem>.md6anim, else keep path */
    std::string anim_decl_ref = normalize_rel_path(anim_rel_in_mod);
    if (anim_decl_ref.compare(0, 11, "animations/") == 0 &&
        anim_decl_ref.size() > 9 &&
        _stricmp(anim_decl_ref.c_str() + (anim_decl_ref.size() - 9), ".bmd6anim") == 0) {
        anim_decl_ref = anim_decl_ref.substr(0, anim_decl_ref.size() - 9) + ".md6anim";
    }

    std::string mesh_decl_ref = normalize_rel_path(mesh_rel_in_mod);
    if (mesh_decl_ref.compare(0, 7, "meshes/") == 0 &&
        mesh_decl_ref.size() > 10 &&
        _stricmp(mesh_decl_ref.c_str() + (mesh_decl_ref.size() - 10), ".bmd6model") == 0) {
        mesh_decl_ref = mesh_decl_ref.substr(0, mesh_decl_ref.size() - 10) + ".md6mesh";
    }

    char ev_lines[256];
    std::snprintf(ev_lines, sizeof(ev_lines),
                  "\t\tanim \"%s\" {\n"
                  "\t\t\tframe %u ae_fKPoseFrame \"ready\"\n"
                  "\t\t\tframe %u ae_aIPullTrigger \"fire\"\n"
                  "\t\t}\n",
                  anim_decl_ref.c_str(),
                  static_cast<unsigned>(clamped_ready_frame),
                  static_cast<unsigned>(clamped_ready_frame));

    if (existing_txt.empty()) {
        std::string out = "{\n";
        if (!mesh_decl_ref.empty()) {
            out += "\tinit {\n\t\tmesh \"" + mesh_decl_ref + "\"\n\t}\n";
        }
        if (!muzzle_joint.empty()) {
            out += "\tprops {\n\t\tprop \"_info\" {\n"
                   "\t\t\ttag \"tag_flash\" {\n\t\t\t\tparent \"" + muzzle_joint + "\"\n\t\t\t}\n"
                   "\t\t\ttag \"tag_muzzle\" {\n\t\t\t\tparent \"" + muzzle_joint + "\"\n\t\t\t}\n"
                   "\t\t}\n\t}\n";
        }
        out += "\tevents {\n";
        out += ev_lines;
        out += "\t}\n}\n";
        return out;
    }

    /* Existing .md6.decl: rewrite any existing ae_fKPoseFrame / ae_weaponReady / ae_aIPullTrigger / ae_fireWeapon
     * frame lines, or append an events block before the final closing '}' if none were present! */
    std::string rebuilt;
    rebuilt.reserve(existing_txt.size() + 256);
    bool replaced_ready = false;
    bool replaced_fire = false;
    size_t pos = 0;
    while (pos < existing_txt.size()) {
        size_t eol = existing_txt.find('\n', pos);
        std::string line = (eol == std::string::npos)
            ? existing_txt.substr(pos)
            : existing_txt.substr(pos, eol - pos + 1);
        pos = (eol == std::string::npos) ? existing_txt.size() : (eol + 1);

        std::string low = to_lower_ascii(line);
        if (low.find("frame ") != std::string::npos || low.find("frame\t") != std::string::npos) {
            if (low.find("ae_fkposeframe") != std::string::npos ||
                low.find("ae_weaponready") != std::string::npos) {
                char buf[160];
                std::snprintf(buf, sizeof(buf), "\t\tframe %u ae_fKPoseFrame \"ready\"\n",
                              static_cast<unsigned>(clamped_ready_frame));
                rebuilt += buf;
                replaced_ready = true;
                continue;
            }
            if (low.find("ae_aipulltrigger") != std::string::npos ||
                low.find("ae_fireweapon") != std::string::npos) {
                char buf[160];
                std::snprintf(buf, sizeof(buf), "\t\tframe %u ae_aIPullTrigger \"fire\"\n",
                              static_cast<unsigned>(clamped_ready_frame));
                rebuilt += buf;
                replaced_fire = true;
                continue;
            }
        }
        rebuilt += line;
    }

    if (!replaced_ready || !replaced_fire) {
        size_t last_rb = rebuilt.rfind('}');
        std::string ins;
        if (!replaced_ready && !replaced_fire) {
            ins = "\tevents {\n" + std::string(ev_lines) + "\t}\n";
        } else if (!replaced_ready) {
            char buf[192];
            std::snprintf(buf, sizeof(buf),
                          "\tevents {\n\t\tanim \"%s\" {\n\t\t\tframe %u ae_fKPoseFrame \"ready\"\n\t\t}\n\t}\n",
                          anim_decl_ref.c_str(), static_cast<unsigned>(clamped_ready_frame));
            ins = buf;
        } else {
            char buf[192];
            std::snprintf(buf, sizeof(buf),
                          "\tevents {\n\t\tanim \"%s\" {\n\t\t\tframe %u ae_aIPullTrigger \"fire\"\n\t\t}\n\t}\n",
                          anim_decl_ref.c_str(), static_cast<unsigned>(clamped_ready_frame));
            ins = buf;
        }
        if (last_rb != std::string::npos) {
            rebuilt.insert(last_rb, ins);
        } else {
            rebuilt += "{\n" + ins + "}\n";
        }
    }
    return rebuilt;
}

} /* namespace */

/* =========================================================================
 * 1. Analytical idQuat Hip-vs-ADS Iron-Sight Auto-Centering Solver
 * ========================================================================= */

int action_solve_ads_sight(df_core_ctx_t *core, df_coedit_bus_t *bus, const char *mod_dir,
                           const JVal &params, JVal &out_res, df_diag_list_t *diags)
{
    (void)core;
    std::string raw_name = params.str_or("name", "");
    if (raw_name.empty()) raw_name = params.str_or("weapon_name", "");
    std::string slug = raw_name.empty() ? "" : sanitize_slug(raw_name, "custom_weapon");

    JVal recipe = JVal::make_obj();
    std::string recipe_rel;
    if (!slug.empty() && mod_dir && mod_dir[0]) {
        recipe_rel = ".studio/recipes/weapons/" + slug + ".weapon.json";
        std::string rtxt;
        if (read_file_text_rel(mod_dir, recipe_rel, rtxt)) {
            json_parse(rtxt.c_str(), recipe);
        }
    }

    std::string skl_in = params.str_or("skl_path", "");
    if (skl_in.empty()) skl_in = recipe.str_or("skl_path", "");
    std::string anim_in = params.str_or("anim_path", "");
    if (anim_in.empty()) anim_in = params.str_or("ads_anim", "");
    if (anim_in.empty()) anim_in = params.str_or("idle_anim", "");
    if (anim_in.empty()) anim_in = recipe.str_or("ads_anim", "");
    if (anim_in.empty()) anim_in = recipe.str_or("idle_anim", "");

    std::string md6_in = params.str_or("md6_decl_path", "");
    if (md6_in.empty()) md6_in = recipe.str_or("md6_decl_path", "");

    std::string sight_tag = params.str_or("sight_tag", "");
    if (sight_tag.empty()) sight_tag = recipe.str_or("sight_tag", "tag_sight");
    std::string barrel_tag = params.str_or("barrel_tag", "");
    if (barrel_tag.empty()) barrel_tag = recipe.str_or("barrel_tag", "tag_flash");

    uint32_t pose_frame = static_cast<uint32_t>(std::max<int64_t>(0, params.int_or("pose_frame", 0)));
    double eye_relief_x = params.num_or("eye_relief_x", recipe.num_or("eye_relief_x", 12.0));

    Vec3d sight_pos{0.0, 0.0, 0.0};
    Mat3d sight_rot{};
    bool resolved_from_rig = false;
    std::string resolved_sight_source = "explicit_input";
    std::string resolved_barrel_source;

    /* Auto-discover .bmd6skl in mod_dir if not passed and no explicit sight_pos was passed */
    bool has_explicit_pos = params.has("sight_pos") || params.has("sight_offset");
    if (skl_in.empty() && !has_explicit_pos && mod_dir && mod_dir[0]) {
        std::vector<std::string> skls;
        scan_files_ext_rec(mod_dir, "", ".bmd6skl", skls);
        if (!skls.empty()) skl_in = skls[0];
    }

    std::string skl_abs = resolve_abs_or_mod_path(mod_dir, skl_in);
    if (!skl_abs.empty()) {
        std::vector<uint8_t> skl_bytes;
        if (read_file_bytes_abs(skl_abs, skl_bytes)) {
            df_md6skl_parsed_t skl{};
            if (df_md6skl_parse(skl_bytes.data(), skl_bytes.size(), &skl, diags)) {
                std::vector<uint8_t> anim_bytes;
                uint32_t anim_frames = 0;
                std::string anim_abs = resolve_abs_or_mod_path(mod_dir, anim_in);
                if (!anim_abs.empty() && read_file_bytes_abs(anim_abs, anim_bytes)) {
                    df_md6anim_info_t ah{};
                    df_diag_list_t ign{};
                    df_diag_list_init(&ign);
                    if (df_md6anim_inspect(anim_bytes.data(), anim_bytes.size(), &ah, &ign)) {
                        anim_frames = ah.num_frames;
                    }
                    df_diag_list_free(&ign);
                }

                std::vector<Md6SocketDef> sockets;
                if (md6_in.empty() && mod_dir && mod_dir[0]) {
                    std::vector<std::string> md6s;
                    scan_files_ext_rec(mod_dir, "", ".md6.decl", md6s);
                    for (const auto &cand : md6s) {
                        if (!contains_ci_str(cand, "_snapeditor")) { md6_in = cand; break; }
                    }
                }
                std::string md6_abs = resolve_abs_or_mod_path(mod_dir, md6_in);
                if (!md6_abs.empty()) {
                    std::vector<uint8_t> mbytes;
                    if (read_file_bytes_abs(md6_abs, mbytes)) {
                        std::string mtxt(reinterpret_cast<const char *>(mbytes.data()), mbytes.size());
                        parse_md6_decl_sockets(mtxt, sockets);
                    }
                }

                std::vector<Mat4d> wmats;
                std::vector<Mat3d> wrots;
                evaluate_fk_world_pose(skl,
                                       anim_bytes.empty() ? nullptr : anim_bytes.data(),
                                       anim_bytes.size(),
                                       pose_frame, anim_frames, wmats, wrots);

                static const char *const kSightHints[] = {
                    "tag_sight", "tag_ads", "sight", "ads", "iron_sight", "optic", "scope",
                    "tag_flash", "tag_muzzle", "muzzle", "barrel", "gun", "weapon", "origin"
                };
                if (resolve_socket_world(skl, sockets, wmats, wrots, sight_tag,
                                         kSightHints, sizeof(kSightHints) / sizeof(kSightHints[0]),
                                         sight_pos, sight_rot, resolved_sight_source)) {
                    resolved_from_rig = true;
                }

                if (params.bool_or("use_barrel_axis", false)) {
                    Vec3d b_pos{};
                    Mat3d b_rot{};
                    static const char *const kBarrelHints[] = {
                        "tag_flash", "tag_muzzle", "muzzle", "barrel", "flash"
                    };
                    if (resolve_socket_world(skl, sockets, wmats, wrots, barrel_tag,
                                             kBarrelHints, sizeof(kBarrelHints) / sizeof(kBarrelHints[0]),
                                             b_pos, b_rot, resolved_barrel_source)) {
                        Vec3d bfwd{b_rot.m[0], b_rot.m[3], b_rot.m[6]};
                        Vec3d sup{sight_rot.m[2], sight_rot.m[5], sight_rot.m[8]};
                        sight_rot = build_orthonormal_basis_from_fwd_up(bfwd, sup);
                    }
                }

                df_md6skl_free(&skl);
            }
        }
    }

    /* Apply explicit socket position / orientation inputs or local refinements */
    Vec3d explicit_pos{};
    if (read_vec3_json(params.get("sight_pos"), explicit_pos) ||
        read_vec3_json(params.get("sight_offset"), explicit_pos)) {
        sight_pos = explicit_pos;
        if (!resolved_from_rig) resolved_sight_source = "sight_pos";
    } else if (!resolved_from_rig) {
        Vec3d rec_pos{};
        if (read_vec3_json(recipe.get("sight_pos"), rec_pos)) {
            sight_pos = rec_pos;
            resolved_sight_source = "recipe.sight_pos";
        }
    }

    Vec3d local_off{};
    if (read_vec3_json(params.get("sight_local_offset"), local_off)) {
        sight_pos = v3_add(sight_pos, mat3_mul_vec(sight_rot, local_off));
    }

    Quatd explicit_q{};
    Vec3d explicit_pyr{};
    Vec3d explicit_fwd{};
    if (read_quat_json(params.get("sight_quat"), explicit_q)) {
        sight_rot = quat_to_mat3(explicit_q);
    } else if (read_vec3_json(params.get("sight_angles_pyr"), explicit_pyr)) {
        sight_rot = pyr_deg_to_mat3(explicit_pyr.x, explicit_pyr.y, explicit_pyr.z);
    } else if (read_vec3_json(params.get("barrel_forward"), explicit_fwd)) {
        Vec3d sup{0.0, 0.0, 1.0};
        read_vec3_json(params.get("sight_up"), sup);
        sight_rot = build_orthonormal_basis_from_fwd_up(explicit_fwd, sup);
    } else if (!resolved_from_rig) {
        if (read_quat_json(recipe.get("sight_quat"), explicit_q)) {
            sight_rot = quat_to_mat3(explicit_q);
        } else if (read_vec3_json(recipe.get("sight_angles_pyr"), explicit_pyr)) {
            sight_rot = pyr_deg_to_mat3(explicit_pyr.x, explicit_pyr.y, explicit_pyr.z);
        }
    }

    /* Ensure sight_rot is strictly orthonormal right-handed SO(3) */
    Vec3d sfwd{sight_rot.m[0], sight_rot.m[3], sight_rot.m[6]};
    Vec3d sup{sight_rot.m[2], sight_rot.m[5], sight_rot.m[8]};
    Mat3d r_sight = build_orthonormal_basis_from_fwd_up(sfwd, sup);
    Quatd q_sight = mat3_to_quat(r_sight);

    /* Analytical closed-form ADS camera-space alignment:
     * R_ads = R_sight^T  (aligns barrel/sight +X to camera +X and sight +Z to camera +Z)
     * t_ads = (eye_relief_x, 0, 0) - R_ads * sight_pos (places tag_sight coaxially on crosshair ray y=0, z=0) */
    Mat3d r_ads = mat3_transpose(r_sight);
    Quatd q_ads = mat3_to_quat(r_ads);
    Mat3d r_ads_q = quat_to_mat3(q_ads);
    Vec3d ads_pyr_deg = mat3_to_pyr_deg(r_ads_q);

    Vec3d target_cam_pt{eye_relief_x, 0.0, 0.0};
    Vec3d rot_sight_pos = mat3_mul_vec(r_ads_q, sight_pos);
    Vec3d t_ads = v3_sub(target_cam_pt, rot_sight_pos);

    /* Optional Hip-to-ADS relative transform when a hip pose offset/rotation is configured */
    Vec3d hip_pos{0.0, 0.0, 0.0};
    read_vec3_json(params.get("hip_pos"), hip_pos);
    Mat3d r_hip{};
    Quatd hip_q{};
    Vec3d hip_pyr{};
    if (read_quat_json(params.get("hip_quat"), hip_q)) {
        r_hip = quat_to_mat3(hip_q);
    } else if (read_vec3_json(params.get("hip_angles_pyr"), hip_pyr)) {
        r_hip = pyr_deg_to_mat3(hip_pyr.x, hip_pyr.y, hip_pyr.z);
    }
    Mat3d r_hip_to_ads = mat3_mul(r_ads_q, mat3_transpose(r_hip));
    Quatd q_hip_to_ads = mat3_to_quat(r_hip_to_ads);
    Vec3d t_hip_to_ads = v3_sub(t_ads, mat3_mul_vec(r_hip_to_ads, hip_pos));

    /* Exact closed-loop residual verification */
    Vec3d aligned_pos = v3_add(mat3_mul_vec(r_ads_q, sight_pos), t_ads);
    Vec3d s_fwd_col{r_sight.m[0], r_sight.m[3], r_sight.m[6]};
    Vec3d s_up_col{r_sight.m[2], r_sight.m[5], r_sight.m[8]};
    Vec3d aligned_fwd = mat3_mul_vec(r_ads_q, s_fwd_col);
    Vec3d aligned_up = mat3_mul_vec(r_ads_q, s_up_col);

    double pos_err = v3_len(v3_sub(aligned_pos, target_cam_pt));
    double fwd_err = v3_len(v3_sub(aligned_fwd, Vec3d{1.0, 0.0, 0.0}));
    double up_err  = v3_len(v3_sub(aligned_up, Vec3d{0.0, 0.0, 1.0}));
    double crosshair_yz_err = std::sqrt(aligned_pos.y * aligned_pos.y + aligned_pos.z * aligned_pos.z);
    double total_residual = pos_err + fwd_err + up_err;

    if (total_residual >= 1e-4) {
        df_diag_add(diags, 3, DF_SEV_ERROR, "WBWPN_ADS_RESIDUAL_EXCEEDED",
                    slug.c_str(), 0, "ADS sight alignment residual exceeded 1e-4 tolerance.");
        return 0;
    }

    /* Persist into weapon recipe if weapon name + mod_dir provided */
    bool persisted = false;
    if (!slug.empty() && mod_dir && mod_dir[0] && params.bool_or("persist", true)) {
        recipe.set("name", JVal::make_str(slug));
        if (!skl_in.empty()) recipe.set("skl_path", JVal::make_str(normalize_rel_path(skl_in)));
        if (!anim_in.empty()) recipe.set("ads_anim", JVal::make_str(normalize_rel_path(anim_in)));
        if (!md6_in.empty()) recipe.set("md6_decl_path", JVal::make_str(normalize_rel_path(md6_in)));
        recipe.set("sight_tag", JVal::make_str(sight_tag));
        recipe.set("eye_relief_x", JVal::make_num(eye_relief_x));
        recipe.set("sight_pos", make_vec3_arr(sight_pos));
        recipe.set("sight_quat", make_quat_arr(q_sight));
        recipe.set("ads_offset_xyz", make_vec3_arr(t_ads));
        recipe.set("ads_angles_pyr", make_vec3_arr(ads_pyr_deg));
        recipe.set("ads_quat", make_quat_arr(q_ads));
        recipe.set("ads_residual", JVal::make_num(total_residual));
        persisted = write_recipe_transactional(bus, mod_dir, recipe_rel, recipe, "wb_weapons:solve_ads_sight", diags);
    }

    out_res = JVal::make_obj();
    out_res.set("ok", JVal::make_bool(true));
    out_res.set("action", JVal::make_cstr("solve_ads_sight"));
    if (!slug.empty()) out_res.set("name", JVal::make_str(slug));
    out_res.set("sight_source", JVal::make_str(resolved_sight_source));
    if (!resolved_barrel_source.empty()) out_res.set("barrel_source", JVal::make_str(resolved_barrel_source));
    out_res.set("resolved_from_rig", JVal::make_bool(resolved_from_rig));
    out_res.set("eye_relief_x", JVal::make_num(eye_relief_x));
    out_res.set("sight_pos", make_vec3_arr(sight_pos));
    out_res.set("sight_quat", make_quat_arr(q_sight));
    out_res.set("ads_offset_xyz", make_vec3_arr(t_ads));
    out_res.set("ads_angles_pyr", make_vec3_arr(ads_pyr_deg));
    out_res.set("ads_quat", make_quat_arr(q_ads));
    out_res.set("hip_to_ads_offset_xyz", make_vec3_arr(t_hip_to_ads));
    out_res.set("hip_to_ads_quat", make_quat_arr(q_hip_to_ads));
    out_res.set("aligned_sight_pos", make_vec3_arr(aligned_pos));
    out_res.set("aligned_forward", make_vec3_arr(aligned_fwd));
    out_res.set("aligned_up", make_vec3_arr(aligned_up));
    out_res.set("crosshair_yz_residual", JVal::make_num(crosshair_yz_err));
    out_res.set("residual", JVal::make_num(total_residual));
    out_res.set("persisted", JVal::make_bool(persisted));
    if (persisted) out_res.set("recipe_path", JVal::make_str(recipe_rel));
    return 1;
}

/* =========================================================================
 * 2. Equip-to-Fire Barrel-Pitch Timeline Solver
 * ========================================================================= */

int action_solve_barrel_pitch(df_core_ctx_t *core, df_coedit_bus_t *bus, const char *mod_dir,
                              const JVal &params, JVal &out_res, df_diag_list_t *diags)
{
    std::string raw_name = params.str_or("name", "");
    if (raw_name.empty()) raw_name = params.str_or("weapon_name", "");
    std::string slug = raw_name.empty() ? "" : sanitize_slug(raw_name, "custom_weapon");

    JVal recipe = JVal::make_obj();
    std::string recipe_rel;
    if (!slug.empty() && mod_dir && mod_dir[0]) {
        recipe_rel = ".studio/recipes/weapons/" + slug + ".weapon.json";
        std::string rtxt;
        if (read_file_text_rel(mod_dir, recipe_rel, rtxt)) {
            json_parse(rtxt.c_str(), recipe);
        }
    }

    std::string skl_in = params.str_or("skl_path", "");
    if (skl_in.empty()) skl_in = recipe.str_or("skl_path", "");
    if (skl_in.empty() && mod_dir && mod_dir[0]) {
        std::vector<std::string> skls;
        scan_files_ext_rec(mod_dir, "", ".bmd6skl", skls);
        if (!skls.empty()) skl_in = skls[0];
    }

    std::string anim_in = params.str_or("bringup_anim", "");
    if (anim_in.empty()) anim_in = params.str_or("anim_path", "");
    if (anim_in.empty()) anim_in = params.str_or("equip_anim", "");
    if (anim_in.empty()) anim_in = recipe.str_or("bringup_anim", "");
    if (anim_in.empty() && mod_dir && mod_dir[0]) {
        std::vector<std::string> anims;
        scan_files_ext_rec(mod_dir, "", ".bmd6anim", anims);
        for (const auto &a : anims) {
            if (contains_ci_str(a, "bringup") || contains_ci_str(a, "equip") ||
                contains_ci_str(a, "raise") || contains_ci_str(a, "quickdraw")) {
                anim_in = a;
                break;
            }
        }
        if (anim_in.empty() && !anims.empty()) anim_in = anims[0];
    }

    std::string md6_in = params.str_or("md6_decl_path", "");
    if (md6_in.empty()) md6_in = recipe.str_or("md6_decl_path", "");
    if (md6_in.empty() && mod_dir && mod_dir[0]) {
        std::vector<std::string> md6s;
        scan_files_ext_rec(mod_dir, "", ".md6.decl", md6s);
        for (const auto &m : md6s) {
            if (!contains_ci_str(m, "_snapeditor")) { md6_in = m; break; }
        }
    }

    std::string skl_abs = resolve_abs_or_mod_path(mod_dir, skl_in);
    std::string anim_abs = resolve_abs_or_mod_path(mod_dir, anim_in);
    if (skl_abs.empty() || anim_abs.empty()) {
        df_diag_add(diags, 3, DF_SEV_ERROR, "WBWPN_MISSING_RIG_OR_BRINGUP",
                    skl_in.empty() ? anim_in.c_str() : skl_in.c_str(), 0,
                    "solve_barrel_pitch requires a readable .bmd6skl skeleton and bringup .bmd6anim clip.");
        return 0;
    }

    std::vector<uint8_t> skl_bytes, anim_bytes;
    if (!read_file_bytes_abs(skl_abs, skl_bytes) || !read_file_bytes_abs(anim_abs, anim_bytes)) {
        df_diag_add(diags, 3, DF_SEV_ERROR, "WBWPN_IO_READ_FAIL", skl_in.c_str(), 0,
                    "Failed to read .bmd6skl or bringup .bmd6anim bytes.");
        return 0;
    }

    df_md6skl_parsed_t skl{};
    if (!df_md6skl_parse(skl_bytes.data(), skl_bytes.size(), &skl, diags)) {
        return 0;
    }

    df_md6anim_info_t ah{};
    if (!df_md6anim_inspect(anim_bytes.data(), anim_bytes.size(), &ah, diags) || ah.num_frames == 0) {
        df_md6skl_free(&skl);
        df_diag_add(diags, 3, DF_SEV_ERROR, "WBWPN_INVALID_BRINGUP_ANIM", anim_in.c_str(), 0,
                    "Bringup .bmd6anim header invalid or has 0 frames.");
        return 0;
    }

    std::vector<Md6SocketDef> sockets;
    std::string existing_md6_txt;
    std::string md6_abs = resolve_abs_or_mod_path(mod_dir, md6_in);
    if (!md6_abs.empty()) {
        std::vector<uint8_t> mb;
        if (read_file_bytes_abs(md6_abs, mb)) {
            existing_md6_txt.assign(reinterpret_cast<const char *>(mb.data()), mb.size());
            parse_md6_decl_sockets(existing_md6_txt, sockets);
        }
    }

    std::string muzzle_tag = params.str_or("muzzle_tag", "");
    if (muzzle_tag.empty()) muzzle_tag = recipe.str_or("muzzle_tag", "");

    /* Resolve muzzle joint index matching render_scene_loader.cpp priority */
    int muzzle_j = -1;
    std::string muzzle_joint_name;
    static const char *const kMuzzleHints[] = {
        "tag_flash", "tag_muzzle", "muzzle", "barrel", "flash", "weapon", "gun", "hand", "origin"
    };
    if (!muzzle_tag.empty()) {
        for (const auto &sk : sockets) {
            if (_stricmp(sk.name.c_str(), muzzle_tag.c_str()) == 0) {
                muzzle_j = find_joint_by_name_or_hint(skl, sk.parent_joint, nullptr, 0);
                break;
            }
        }
        if (muzzle_j < 0) muzzle_j = find_joint_by_name_or_hint(skl, muzzle_tag, nullptr, 0);
    }
    if (muzzle_j < 0) {
        for (const auto &sk : sockets) {
            if (contains_ci_str(sk.name, "muzzle") || contains_ci_str(sk.name, "barrel") ||
                contains_ci_str(sk.name, "flash")) {
                muzzle_j = find_joint_by_name_or_hint(skl, sk.parent_joint, nullptr, 0);
                if (muzzle_j >= 0) break;
            }
        }
    }
    if (muzzle_j < 0) {
        muzzle_j = find_joint_by_name_or_hint(skl, "", kMuzzleHints, sizeof(kMuzzleHints) / sizeof(kMuzzleHints[0]));
    }
    if (muzzle_j < 0) muzzle_j = 0;
    muzzle_joint_name = (muzzle_j >= 0 && muzzle_j < static_cast<int>(skl.num_joints))
        ? skl.joints[muzzle_j].name
        : "origin";

    double max_pitch_deg = params.num_or("max_pitch_deg", recipe.num_or("max_pitch_deg", 10.0));
    if (max_pitch_deg <= 0.0) max_pitch_deg = 10.0;

    uint32_t num_frames = ah.num_frames;
    double fps = (ah.frame_rate > 0) ? static_cast<double>(ah.frame_rate) : 30.0;

    std::vector<double> pitches(num_frames, 0.0);
    JVal timeline_arr = JVal::make_arr();
    int floor_hazard_frames = 0;
    int off_target_frames = 0;
    double min_pitch_deg = 999.0;
    double max_obs_pitch_deg = -999.0;

    std::vector<Mat4d> wmats;
    std::vector<Mat3d> wrots;
    for (uint32_t f = 0; f < num_frames; ++f) {
        evaluate_fk_world_pose(skl, anim_bytes.data(), anim_bytes.size(), f, num_frames, wmats, wrots);
        Vec3d fwd{1.0, 0.0, 0.0};
        if (static_cast<size_t>(muzzle_j) < wmats.size()) {
            const Mat4d &m = wmats[static_cast<size_t>(muzzle_j)];
            fwd = v3_norm(Vec3d{m.m[0], m.m[4], m.m[8]}, Vec3d{1.0, 0.0, 0.0});
        }
        double horiz = std::sqrt(fwd.x * fwd.x + fwd.y * fwd.y);
        double pitch = std::atan2(fwd.z, horiz) * kRadToDeg;
        pitches[f] = pitch;
        if (pitch < min_pitch_deg) min_pitch_deg = pitch;
        if (pitch > max_obs_pitch_deg) max_obs_pitch_deg = pitch;

        bool is_floor = (pitch < -35.0);
        bool in_band = (std::fabs(pitch) <= max_pitch_deg);
        if (is_floor) floor_hazard_frames++;
        if (!in_band) off_target_frames++;

        JVal row = JVal::make_obj();
        row.set("frame", JVal::make_int(static_cast<int64_t>(f)));
        row.set("time_ms", JVal::make_num((static_cast<double>(f) * 1000.0) / fps));
        row.set("pitch_deg", JVal::make_num(pitch));
        row.set("forward", make_vec3_arr(fwd));
        row.set("floor_pointing", JVal::make_bool(is_floor));
        row.set("within_aim_cone", JVal::make_bool(in_band));
        timeline_arr.push(std::move(row));
    }

    df_md6skl_free(&skl);

    /* Solve exact aim_ready_frame: earliest frame f0 where |pitch_deg[f]| <= max_pitch_deg
     * holds continuously through the settled bringup end (falling back to earliest in-band frame,
     * or minimum-|pitch| frame if the clip never enters max_pitch_deg). */
    int aim_ready_frame = -1;
    for (uint32_t f = 0; f < num_frames; ++f) {
        bool all_settled = true;
        for (uint32_t k = f; k < num_frames; ++k) {
            if (std::fabs(pitches[k]) > max_pitch_deg) {
                all_settled = false;
                break;
            }
        }
        if (all_settled) {
            aim_ready_frame = static_cast<int>(f);
            break;
        }
    }
    if (aim_ready_frame < 0) {
        for (uint32_t f = 0; f < num_frames; ++f) {
            if (std::fabs(pitches[f]) <= max_pitch_deg) {
                aim_ready_frame = static_cast<int>(f);
                break;
            }
        }
    }
    if (aim_ready_frame < 0) {
        double best_abs = 1e9;
        aim_ready_frame = static_cast<int>(num_frames - 1u);
        for (uint32_t f = 0; f < num_frames; ++f) {
            if (std::fabs(pitches[f]) < best_abs) {
                best_abs = std::fabs(pitches[f]);
                aim_ready_frame = static_cast<int>(f);
            }
        }
    }

    uint32_t clamped_event_frame = df_md6_clamp_event_frame(static_cast<uint32_t>(aim_ready_frame), num_frames);
    double aim_ready_ms = (static_cast<double>(aim_ready_frame) * 1000.0) / fps;
    double ready_pitch_deg = pitches[static_cast<size_t>(aim_ready_frame)];

    /* Update or synthesize rig .md6.decl readiness & trigger frame events if inside mod_dir */
    bool updated_md6_decl = false;
    if (mod_dir && mod_dir[0] && params.bool_or("update_md6_decl", true)) {
        std::vector<std::string> models;
        scan_files_ext_rec(mod_dir, "", ".bmd6model", models);
        std::string mesh_rel = models.empty() ? "" : models[0];
        if (md6_in.empty() && !mesh_rel.empty()) {
            if (mesh_rel.size() > 10 &&
                _stricmp(mesh_rel.c_str() + (mesh_rel.size() - 10), ".bmd6model") == 0) {
                md6_in = mesh_rel.substr(0, mesh_rel.size() - 10) + ".md6.decl";
            }
        }
        if (!md6_in.empty()) {
            std::string norm_md6 = normalize_rel_path(md6_in);
            std::string patched = patch_or_build_md6_decl_readiness(
                existing_md6_txt, mesh_rel, anim_in, muzzle_joint_name, clamped_event_frame);
            ensure_mod_and_studio(mod_dir, diags);
            (void)df_ledger_record_cooked_text(mod_dir, norm_md6.c_str(), patched.c_str(), diags);
            updated_md6_decl = (df_coedit_write_transactional(
                bus, mod_dir, norm_md6.c_str(),
                reinterpret_cast<const unsigned char *>(patched.data()), patched.size(),
                "wb_weapons:solve_barrel_pitch", diags) == 1);
        }
    }

    /* Persist readiness gate into weapon recipe, and re-cook weapon decl + Lua guard if already cooked */
    bool persisted = false;
    bool recooked_weapon = false;
    if (!slug.empty() && mod_dir && mod_dir[0] && params.bool_or("persist", true)) {
        recipe.set("name", JVal::make_str(slug));
        recipe.set("skl_path", JVal::make_str(normalize_rel_path(skl_in)));
        recipe.set("bringup_anim", JVal::make_str(normalize_rel_path(anim_in)));
        if (!md6_in.empty()) recipe.set("md6_decl_path", JVal::make_str(normalize_rel_path(md6_in)));
        recipe.set("muzzle_joint", JVal::make_str(muzzle_joint_name));
        recipe.set("max_pitch_deg", JVal::make_num(max_pitch_deg));
        recipe.set("aim_ready_frame", JVal::make_int(aim_ready_frame));
        recipe.set("aim_ready_event_frame", JVal::make_int(static_cast<int64_t>(clamped_event_frame)));
        recipe.set("aim_ready_ms", JVal::make_num(aim_ready_ms));
        recipe.set("min_bringup_pitch_deg", JVal::make_num(min_pitch_deg));
        recipe.set("ready_pitch_deg", JVal::make_num(ready_pitch_deg));
        persisted = write_recipe_transactional(bus, mod_dir, recipe_rel, recipe,
                                               "wb_weapons:solve_barrel_pitch", diags);

        std::string decl_rel = "entities/" + slug + ".decl";
        if (params.bool_or("cook_after_solve", file_exists_rel(mod_dir, decl_rel))) {
            JVal cook_p = JVal::make_obj();
            cook_p.set("name", JVal::make_str(slug));
            JVal cook_out;
            recooked_weapon = (action_cook_weapon(core, bus, mod_dir, cook_p, cook_out, diags) == 1);
        }
    }

    out_res = JVal::make_obj();
    out_res.set("ok", JVal::make_bool(true));
    out_res.set("action", JVal::make_cstr("solve_barrel_pitch"));
    if (!slug.empty()) out_res.set("name", JVal::make_str(slug));
    out_res.set("skl_path", JVal::make_str(normalize_rel_path(skl_in)));
    out_res.set("bringup_anim", JVal::make_str(normalize_rel_path(anim_in)));
    out_res.set("muzzle_joint", JVal::make_str(muzzle_joint_name));
    out_res.set("num_frames", JVal::make_int(static_cast<int64_t>(num_frames)));
    out_res.set("fps", JVal::make_num(fps));
    out_res.set("max_pitch_deg", JVal::make_num(max_pitch_deg));
    out_res.set("min_pitch_deg", JVal::make_num(min_pitch_deg));
    out_res.set("max_observed_pitch_deg", JVal::make_num(max_obs_pitch_deg));
    out_res.set("floor_hazard_frames", JVal::make_int(floor_hazard_frames));
    out_res.set("off_target_frames", JVal::make_int(off_target_frames));
    out_res.set("aim_ready_frame", JVal::make_int(aim_ready_frame));
    out_res.set("aim_ready_event_frame", JVal::make_int(static_cast<int64_t>(clamped_event_frame)));
    out_res.set("aim_ready_ms", JVal::make_num(aim_ready_ms));
    out_res.set("ready_pitch_deg", JVal::make_num(ready_pitch_deg));
    out_res.set("updated_md6_decl", JVal::make_bool(updated_md6_decl));
    if (updated_md6_decl) out_res.set("md6_decl_path", JVal::make_str(normalize_rel_path(md6_in)));
    out_res.set("persisted", JVal::make_bool(persisted));
    out_res.set("recooked_weapon", JVal::make_bool(recooked_weapon));
    out_res.set("frames", std::move(timeline_arr));
    return 1;
}

} /* namespace wbwpn */
