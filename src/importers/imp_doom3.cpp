/* imp_doom3.cpp -- Clean-room DOOM 3 / BFG (.pk4 ZIP + loose folder) importer:
 *   - MD5Version 10 .md5mesh + .md5anim parser -> glTF 2.0 (.glb) -> DOOM 2016
 *     .bmd6skl + .bmd6model + .bmd6anim + gameplay/snapeditor .md6.decl
 *   - .mtr material parser + .tga/.png -> .bimage + materials/*.decl (3-way CST)
 *   - .sndshd sound shader parser + .wav/.ogg -> Wwise v113 .wem + .bnk
 *   - DOOM 3 brushDef3 .map room compiler via df_cook_world_ex
 */
#define _CRT_SECURE_NO_WARNINGS
#define WIN32_LEAN_AND_MEAN
#include <windows.h>

#include "imp_internal.h"

extern "C" {
#include "../cook/model/model_internal.h"
}

#include <algorithm>
#include <cctype>
#include <cmath>
#include <cstdio>
#include <cstdlib>
#include <cstring>

/* ---------------- Lexer for DOOM 3 Text Formats (.md5mesh, .md5anim, .mtr, .sndshd) ---------------- */

struct d3_lex_t {
    const char *src = NULL;
    size_t len = 0;
    size_t pos = 0;

    void init(const std::string &s) { src = s.c_str(); len = s.size(); pos = 0; }

    void skip_ws_and_comments()
    {
        while (pos < len) {
            unsigned char c = (unsigned char)src[pos];
            if (isspace(c)) { ++pos; continue; }
            if (c == '/' && pos + 1u < len && src[pos + 1u] == '/') {
                pos += 2u;
                while (pos < len && src[pos] != '\n') ++pos;
                continue;
            }
            if (c == '/' && pos + 1u < len && src[pos + 1u] == '*') {
                pos += 2u;
                while (pos + 1u < len && !(src[pos] == '*' && src[pos + 1u] == '/')) ++pos;
                if (pos + 1u < len) pos += 2u;
                continue;
            }
            break;
        }
    }

    bool next_tok(std::string *out, bool *was_quoted = NULL)
    {
        if (was_quoted) *was_quoted = false;
        skip_ws_and_comments();
        if (pos >= len) return false;
        char c = src[pos];
        if (c == '{' || c == '}' || c == '(' || c == ')' || c == ',') {
            out->assign(1u, c);
            ++pos;
            return true;
        }
        if (c == '"') {
            if (was_quoted) *was_quoted = true;
            ++pos;
            out->clear();
            while (pos < len && src[pos] != '"') {
                out->push_back(src[pos++]);
            }
            if (pos < len && src[pos] == '"') ++pos;
            return true;
        }
        size_t s = pos;
        while (pos < len) {
            unsigned char uc = (unsigned char)src[pos];
            if (isspace(uc) || uc == '{' || uc == '}' || uc == '(' || uc == ')' || uc == ',' || uc == '"') break;
            if (uc == '/' && pos + 1u < len && (src[pos + 1u] == '/' || src[pos + 1u] == '*')) break;
            ++pos;
        }
        out->assign(src + s, pos - s);
        return true;
    }

    bool expect(const char *lit)
    {
        std::string t;
        return next_tok(&t) && t == lit;
    }

    bool next_int(int *out_v)
    {
        std::string t;
        if (!next_tok(&t)) return false;
        *out_v = atoi(t.c_str());
        return true;
    }

    bool next_float(float *out_v)
    {
        std::string t;
        if (!next_tok(&t)) return false;
        *out_v = (float)atof(t.c_str());
        return true;
    }
};

/* idTech 4 compressed 3-component quaternion -> right-handed Hamilton XYZW quaternion */
static void md5_quat_from_xyz(float qx, float qy, float qz, float out_q[4])
{
    float t = 1.0f - (qx * qx + qy * qy + qz * qz);
    float qw = (t > 0.0f) ? sqrtf(t) : 0.0f;
    out_q[0] = -qx;
    out_q[1] = -qy;
    out_q[2] = -qz;
    out_q[3] = qw;
    df_quat_normalize(out_q);
}

static void quat_rotate_vec3(const float q[4], const float v[3], float out[3])
{
    float ux = q[1] * v[2] - q[2] * v[1];
    float uy = q[2] * v[0] - q[0] * v[2];
    float uz = q[0] * v[1] - q[1] * v[0];
    float wx = q[1] * uz - q[2] * uy;
    float wy = q[2] * ux - q[0] * uz;
    float wz = q[0] * uy - q[1] * ux;
    out[0] = v[0] + 2.0f * (q[3] * ux + wx);
    out[1] = v[1] + 2.0f * (q[3] * uy + wy);
    out[2] = v[2] + 2.0f * (q[3] * uz + wz);
}

static void quat_conj(const float q[4], float out[4])
{
    out[0] = -q[0]; out[1] = -q[1]; out[2] = -q[2]; out[3] = q[3];
}

static void quat_mul_rh(const float a[4], const float b[4], float out[4])
{
    out[0] = a[3] * b[0] + a[0] * b[3] + a[1] * b[2] - a[2] * b[1];
    out[1] = a[3] * b[1] - a[0] * b[2] + a[1] * b[3] + a[2] * b[0];
    out[2] = a[3] * b[2] + a[0] * b[1] - a[1] * b[0] + a[2] * b[3];
    out[3] = a[3] * b[3] - a[0] * b[0] - a[1] * b[1] - a[2] * b[2];
    df_quat_normalize(out);
}

/* ---------------- Clean-Room MD5Version 10 .md5mesh & .md5anim Parser ---------------- */

static bool parse_md5mesh_text(const std::string &text, const std::string &default_mat,
                               imp_rig_scene_t *out_rig, std::vector<std::string> *out_shaders,
                               df_diag_list_t *diags)
{
    d3_lex_t lx;
    lx.init(text);
    std::string tok;
    int version = 0, num_joints = 0, num_meshes = 0;

    struct md5_world_joint_t {
        std::string name;
        int parent = -1;
        float pos[3] = { 0, 0, 0 };
        float quat[4] = { 0, 0, 0, 1 };
    };
    std::vector<md5_world_joint_t> wjoints;

    while (lx.next_tok(&tok)) {
        if (tok == "MD5Version") {
            lx.next_int(&version);
            if (version != 10) {
                df_diag_add(diags, 0, DF_SEV_ERROR, "DF_IMPORT_MD5_BAD_VERSION", "", 0,
                            "Unsupported MD5Version in .md5mesh (expected 10).");
                return false;
            }
        } else if (tok == "commandline") {
            std::string dummy;
            lx.next_tok(&dummy);
        } else if (tok == "numJoints") {
            lx.next_int(&num_joints);
        } else if (tok == "numMeshes") {
            lx.next_int(&num_meshes);
        } else if (tok == "joints") {
            if (!lx.expect("{")) return false;
            while (lx.next_tok(&tok) && tok != "}") {
                md5_world_joint_t j;
                j.name = tok;
                if (!lx.next_int(&j.parent)) return false;
                if (!lx.expect("(")) return false;
                lx.next_float(&j.pos[0]); lx.next_float(&j.pos[1]); lx.next_float(&j.pos[2]);
                if (!lx.expect(")")) return false;
                float qx = 0, qy = 0, qz = 0;
                if (!lx.expect("(")) return false;
                lx.next_float(&qx); lx.next_float(&qy); lx.next_float(&qz);
                if (!lx.expect(")")) return false;
                md5_quat_from_xyz(qx, qy, qz, j.quat);
                wjoints.push_back(j);
            }
        } else if (tok == "mesh") {
            if (!lx.expect("{")) return false;
            std::string shader_name;
            struct raw_v_t { float u, v; int start_w, count_w; };
            struct raw_t_t { int i0, i1, i2; };
            struct raw_w_t { int joint; float bias; float pos[3]; };
            std::vector<raw_v_t> rverts;
            std::vector<raw_t_t> rtris;
            std::vector<raw_w_t> rweights;

            while (lx.next_tok(&tok) && tok != "}") {
                if (tok == "shader") {
                    lx.next_tok(&shader_name);
                    if (out_shaders && !shader_name.empty()) out_shaders->push_back(shader_name);
                } else if (tok == "numverts") {
                    int nv = 0; lx.next_int(&nv);
                    if (nv > 0) rverts.resize((size_t)nv);
                } else if (tok == "vert") {
                    int idx = 0; lx.next_int(&idx);
                    raw_v_t rv = { 0, 0, 0, 0 };
                    lx.expect("("); lx.next_float(&rv.u); lx.next_float(&rv.v); lx.expect(")");
                    lx.next_int(&rv.start_w); lx.next_int(&rv.count_w);
                    if (idx >= 0 && (size_t)idx < rverts.size()) rverts[(size_t)idx] = rv;
                } else if (tok == "numtris") {
                    int nt = 0; lx.next_int(&nt);
                    if (nt > 0) rtris.resize((size_t)nt);
                } else if (tok == "tri") {
                    int idx = 0; lx.next_int(&idx);
                    raw_t_t rt = { 0, 0, 0 };
                    lx.next_int(&rt.i0); lx.next_int(&rt.i1); lx.next_int(&rt.i2);
                    if (idx >= 0 && (size_t)idx < rtris.size()) rtris[(size_t)idx] = rt;
                } else if (tok == "numweights") {
                    int nw = 0; lx.next_int(&nw);
                    if (nw > 0) rweights.resize((size_t)nw);
                } else if (tok == "weight") {
                    int idx = 0; lx.next_int(&idx);
                    raw_w_t rw = { 0, 0, { 0, 0, 0 } };
                    lx.next_int(&rw.joint); lx.next_float(&rw.bias);
                    lx.expect("("); lx.next_float(&rw.pos[0]); lx.next_float(&rw.pos[1]); lx.next_float(&rw.pos[2]); lx.expect(")");
                    if (idx >= 0 && (size_t)idx < rweights.size()) rweights[(size_t)idx] = rw;
                }
            }

            if (!rverts.empty() && !rtris.empty() && !wjoints.empty()) {
                imp_rig_surf_t surf;
                surf.name = shader_name.empty() ? "md5_surf" : imp_sanitize_ident(shader_name.c_str(), "md5_surf");
                surf.material = default_mat;
                surf.verts.resize(rverts.size());

                for (size_t v = 0; v < rverts.size(); ++v) {
                    const raw_v_t &rv = rverts[v];
                    imp_rig_vert_t &dv = surf.verts[v];
                    dv.uv[0] = rv.u;
                    dv.uv[1] = rv.v;
                    dv.pos[0] = dv.pos[1] = dv.pos[2] = 0.0f;

                    struct jw_pair_t { uint16_t j; float b; };
                    std::vector<jw_pair_t> influences;
                    for (int k = 0; k < rv.count_w; ++k) {
                        int wi = rv.start_w + k;
                        if (wi < 0 || (size_t)wi >= rweights.size()) continue;
                        const raw_w_t &rw = rweights[(size_t)wi];
                        int ji = (rw.joint >= 0 && (size_t)rw.joint < wjoints.size()) ? rw.joint : 0;
                        float rot_w[3];
                        quat_rotate_vec3(wjoints[(size_t)ji].quat, rw.pos, rot_w);
                        dv.pos[0] += rw.bias * (wjoints[(size_t)ji].pos[0] + rot_w[0]);
                        dv.pos[1] += rw.bias * (wjoints[(size_t)ji].pos[1] + rot_w[1]);
                        dv.pos[2] += rw.bias * (wjoints[(size_t)ji].pos[2] + rot_w[2]);
                        influences.push_back({ (uint16_t)ji, rw.bias });
                    }
                    std::sort(influences.begin(), influences.end(),
                              [](const jw_pair_t &a, const jw_pair_t &b) { return a.b > b.b; });
                    float sum = 0.0f;
                    for (size_t k = 0; k < 4u; ++k) {
                        if (k < influences.size()) {
                            dv.joints[k] = influences[k].j;
                            dv.weights[k] = influences[k].b;
                            sum += influences[k].b;
                        } else {
                            dv.joints[k] = 0u;
                            dv.weights[k] = 0.0f;
                        }
                    }
                    if (sum > 1e-6f) {
                        for (int k = 0; k < 4; ++k) dv.weights[k] /= sum;
                    } else {
                        dv.weights[0] = 1.0f;
                    }
                    dv.norm[0] = dv.norm[1] = dv.norm[2] = 0.0f;
                }

                /* Triangles: idTech 4 MD5 winding (i0, i2, i1) -> counter-clockwise outward normals */
                for (size_t t = 0; t < rtris.size(); ++t) {
                    uint32_t i0 = (uint32_t)rtris[t].i0;
                    uint32_t i1 = (uint32_t)rtris[t].i2;
                    uint32_t i2 = (uint32_t)rtris[t].i1;
                    if (i0 >= surf.verts.size() || i1 >= surf.verts.size() || i2 >= surf.verts.size()) continue;
                    surf.indices.push_back(i0);
                    surf.indices.push_back(i1);
                    surf.indices.push_back(i2);

                    const float *p0 = surf.verts[i0].pos;
                    const float *p1 = surf.verts[i1].pos;
                    const float *p2 = surf.verts[i2].pos;
                    float e1[3] = { p1[0] - p0[0], p1[1] - p0[1], p1[2] - p0[2] };
                    float e2[3] = { p2[0] - p0[0], p2[1] - p0[1], p2[2] - p0[2] };
                    float fn[3] = {
                        e1[1] * e2[2] - e1[2] * e2[1],
                        e1[2] * e2[0] - e1[0] * e2[2],
                        e1[0] * e2[1] - e1[1] * e2[0]
                    };
                    for (int c = 0; c < 3; ++c) {
                        surf.verts[i0].norm[c] += fn[c];
                        surf.verts[i1].norm[c] += fn[c];
                        surf.verts[i2].norm[c] += fn[c];
                    }
                }
                for (size_t v = 0; v < surf.verts.size(); ++v) {
                    float *n = surf.verts[v].norm;
                    float nl = sqrtf(n[0] * n[0] + n[1] * n[1] + n[2] * n[2]);
                    if (nl > 1e-6f) { n[0] /= nl; n[1] /= nl; n[2] /= nl; }
                    else { n[0] = 0.0f; n[1] = 0.0f; n[2] = 1.0f; }
                }
                out_rig->surfs.push_back(surf);
            }
        }
    }
    (void)num_joints; (void)num_meshes;

    if (wjoints.empty() || out_rig->surfs.empty()) {
        df_diag_add(diags, 0, DF_SEV_ERROR, "DF_IMPORT_MD5MESH_EMPTY", "", 0,
                    "Parsed .md5mesh contained no valid joints or triangle surfaces.");
        return false;
    }

    /* Convert model-space MD5 joints into parent-local joints */
    out_rig->joints.resize(wjoints.size());
    for (size_t j = 0; j < wjoints.size(); ++j) {
        imp_rig_joint_t &dj = out_rig->joints[j];
        dj.name = wjoints[j].name.empty() ? "origin" : wjoints[j].name;
        dj.parent = (wjoints[j].parent >= 0 && (size_t)wjoints[j].parent < j) ? wjoints[j].parent : -1;
        if (dj.parent < 0) {
            memcpy(dj.local_pos, wjoints[j].pos, 12u);
            memcpy(dj.local_quat, wjoints[j].quat, 16u);
        } else {
            const md5_world_joint_t &par = wjoints[(size_t)dj.parent];
            float diff[3] = {
                wjoints[j].pos[0] - par.pos[0],
                wjoints[j].pos[1] - par.pos[1],
                wjoints[j].pos[2] - par.pos[2]
            };
            float inv_pq[4];
            quat_conj(par.quat, inv_pq);
            quat_rotate_vec3(inv_pq, diff, dj.local_pos);
            quat_mul_rh(inv_pq, wjoints[j].quat, dj.local_quat);
        }
    }
    imp_rig_compute_world_mats(out_rig);

    imp_rig_socket_t s0;
    s0.tag_name = "chest_fx";
    s0.parent_joint = out_rig->joints[out_rig->joints.size() > 1u ? 1u : 0u].name;
    out_rig->sockets.push_back(s0);
    return true;
}

static bool parse_md5anim_text(const std::string &text, const std::string &clip_name,
                               const imp_rig_scene_t &rig, imp_rig_anim_t *out_clip,
                               df_diag_list_t *diags)
{
    d3_lex_t lx;
    lx.init(text);
    std::string tok;
    int version = 0, num_frames = 0, num_joints = 0, num_comp = 0;
    float fps = 24.0f;

    struct h_row_t { std::string name; int parent; int flags; int start_idx; };
    struct bf_row_t { float p[3]; float qxyz[3]; };
    std::vector<h_row_t> hier;
    std::vector<bf_row_t> baseframe;
    std::vector<std::vector<float>> raw_frames;

    while (lx.next_tok(&tok)) {
        if (tok == "MD5Version") {
            lx.next_int(&version);
            if (version != 10) {
                df_diag_add(diags, 0, DF_SEV_ERROR, "DF_IMPORT_MD5ANIM_BAD_VERSION", "", 0,
                            "Unsupported MD5Version in .md5anim (expected 10).");
                return false;
            }
        } else if (tok == "commandline") {
            std::string dummy; lx.next_tok(&dummy);
        } else if (tok == "numFrames") {
            lx.next_int(&num_frames);
        } else if (tok == "numJoints") {
            lx.next_int(&num_joints);
        } else if (tok == "frameRate") {
            lx.next_float(&fps);
        } else if (tok == "numAnimatedComponents") {
            lx.next_int(&num_comp);
        } else if (tok == "hierarchy") {
            if (!lx.expect("{")) return false;
            while (lx.next_tok(&tok) && tok != "}") {
                h_row_t h = { tok, -1, 0, 0 };
                lx.next_int(&h.parent); lx.next_int(&h.flags); lx.next_int(&h.start_idx);
                hier.push_back(h);
            }
        } else if (tok == "bounds") {
            if (!lx.expect("{")) return false;
            while (lx.next_tok(&tok) && tok != "}") {}
        } else if (tok == "baseframe") {
            if (!lx.expect("{")) return false;
            while (lx.next_tok(&tok) && tok != "}") {
                if (tok != "(") continue;
                bf_row_t b = { { 0, 0, 0 }, { 0, 0, 0 } };
                lx.next_float(&b.p[0]); lx.next_float(&b.p[1]); lx.next_float(&b.p[2]);
                lx.expect(")");
                lx.expect("(");
                lx.next_float(&b.qxyz[0]); lx.next_float(&b.qxyz[1]); lx.next_float(&b.qxyz[2]);
                lx.expect(")");
                baseframe.push_back(b);
            }
        } else if (tok == "frame") {
            int fidx = 0; lx.next_int(&fidx);
            (void)fidx;
            if (!lx.expect("{")) return false;
            std::vector<float> comps;
            while (lx.next_tok(&tok) && tok != "}") {
                comps.push_back((float)atof(tok.c_str()));
            }
            raw_frames.push_back(std::move(comps));
        }
    }
    (void)num_frames; (void)num_joints; (void)num_comp;
    if (hier.empty() || baseframe.size() < hier.size() || raw_frames.empty()) return false;

    out_clip->name = clip_name.empty() ? "idle" : clip_name;
    out_clip->fps = (fps > 0.0f) ? fps : 24.0f;
    out_clip->frames.clear();

    size_t rj_count = rig.joints.size();
    for (size_t f = 0; f < raw_frames.size(); ++f) {
        const std::vector<float> &comps = raw_frames[f];
        imp_rig_anim_frame_t fr;
        fr.local_pos.resize(rj_count * 3u);
        fr.local_quat.resize(rj_count * 4u);

        for (size_t j = 0; j < rj_count; ++j) {
            fr.local_pos[j * 3u + 0u] = rig.joints[j].local_pos[0];
            fr.local_pos[j * 3u + 1u] = rig.joints[j].local_pos[1];
            fr.local_pos[j * 3u + 2u] = rig.joints[j].local_pos[2];
            memcpy(&fr.local_quat[j * 4u], rig.joints[j].local_quat, 16u);

            /* Match joint by index if name matches, else linear lookup by name */
            int hi = -1;
            if (j < hier.size() && _stricmp(hier[j].name.c_str(), rig.joints[j].name.c_str()) == 0) {
                hi = (int)j;
            } else {
                for (size_t k = 0; k < hier.size(); ++k) {
                    if (_stricmp(hier[k].name.c_str(), rig.joints[j].name.c_str()) == 0) {
                        hi = (int)k;
                        break;
                    }
                }
            }
            if (hi >= 0 && (size_t)hi < baseframe.size()) {
                float p[3] = { baseframe[(size_t)hi].p[0], baseframe[(size_t)hi].p[1], baseframe[(size_t)hi].p[2] };
                float qxyz[3] = { baseframe[(size_t)hi].qxyz[0], baseframe[(size_t)hi].qxyz[1], baseframe[(size_t)hi].qxyz[2] };
                int fl = hier[(size_t)hi].flags;
                size_t ci = (size_t)(hier[(size_t)hi].start_idx >= 0 ? hier[(size_t)hi].start_idx : 0);
                if ((fl & 1)  && ci < comps.size()) p[0]    = comps[ci++];
                if ((fl & 2)  && ci < comps.size()) p[1]    = comps[ci++];
                if ((fl & 4)  && ci < comps.size()) p[2]    = comps[ci++];
                if ((fl & 8)  && ci < comps.size()) qxyz[0] = comps[ci++];
                if ((fl & 16) && ci < comps.size()) qxyz[1] = comps[ci++];
                if ((fl & 32) && ci < comps.size()) qxyz[2] = comps[ci++];

                fr.local_pos[j * 3u + 0u] = p[0];
                fr.local_pos[j * 3u + 1u] = p[1];
                fr.local_pos[j * 3u + 2u] = p[2];
                md5_quat_from_xyz(qxyz[0], qxyz[1], qxyz[2], &fr.local_quat[j * 4u]);
            }
        }
        out_clip->frames.push_back(std::move(fr));
    }
    /* R-004 invariant: R1 .bmd6anim requires numFrames >= 2 */
    if (out_clip->frames.size() == 1u) {
        out_clip->frames.push_back(out_clip->frames[0]);
    }
    return out_clip->frames.size() >= 2u;
}

/* ---------------- DOOM 3 .mtr & .sndshd Block Parsers ---------------- */

struct d3_mtr_info_t {
    std::string diffuse_map;
    std::string bump_map;
    std::string spec_map;
    bool alphatest = false;
    bool twosided = false;
};

static void parse_d3_mtr_text(const std::string &mtr_txt, d3_mtr_info_t *out_info)
{
    d3_lex_t lx;
    lx.init(mtr_txt);
    std::string tok;
    while (lx.next_tok(&tok)) {
        if (_stricmp(tok.c_str(), "diffusemap") == 0) {
            lx.next_tok(&out_info->diffuse_map);
        } else if (_stricmp(tok.c_str(), "bumpmap") == 0) {
            std::string b;
            if (lx.next_tok(&b) && _stricmp(b.c_str(), "addnormals") != 0 && _stricmp(b.c_str(), "heightmap") != 0) {
                out_info->bump_map = b;
            }
        } else if (_stricmp(tok.c_str(), "specularmap") == 0) {
            lx.next_tok(&out_info->spec_map);
        } else if (_stricmp(tok.c_str(), "alphatest") == 0) {
            out_info->alphatest = true;
        } else if (_stricmp(tok.c_str(), "twosided") == 0) {
            out_info->twosided = true;
        }
    }
}

static void parse_d3_sndshd_wavs(const std::string &snd_txt, std::vector<std::string> *out_wavs)
{
    d3_lex_t lx;
    lx.init(snd_txt);
    std::string tok;
    while (lx.next_tok(&tok)) {
        if (imp_ends_with_ci(tok, ".wav") || imp_ends_with_ci(tok, ".ogg")) {
            out_wavs->push_back(imp_norm_slashes(tok));
        }
    }
}

static const imp_vfs_entry_t *find_d3_tex_in_vfs(const imp_zip_vfs_t &vfs, const std::string &raw_ref)
{
    if (raw_ref.empty()) return NULL;
    std::string base = imp_norm_slashes(raw_ref);
    size_t dot = base.find_last_of('.');
    std::string no_ext = (dot != std::string::npos) ? base.substr(0, dot) : base;
    const std::string cands[3] = { base, no_ext + ".tga", no_ext + ".png" };
    for (int i = 0; i < 3; ++i) {
        const imp_vfs_entry_t *e = imp_zip_vfs_find(vfs, cands[i].c_str());
        if (e) return e;
    }
    return NULL;
}

/* ---------------- Commit Cooked World Module Directory into Rule-46 Mod ---------------- */

static bool commit_cooked_world_dir(const char *mod_dir, const std::string &tmp_world_dir,
                                    const std::string &module_stem,
                                    df_import_report_t *report, df_diag_list_t *diags)
{
    std::vector<std::string> rels;
    imp_walk_files_recursive(tmp_world_dir, &rels);
    for (size_t i = 0; i < rels.size(); ++i) {
        const std::string &r = rels[i];
        std::string full = imp_join_path(tmp_world_dir, r);
        if (_stricmp(r.c_str(), "world_meta.json") == 0) {
            std::vector<uint8_t> mb;
            if (imp_read_file_bytes(full, &mb)) {
                imp_stage_source_bytes(mod_dir, std::string(".studio/sources/world/") + module_stem + "/world_meta.json",
                                       mb.data(), mb.size(), report);
            }
        } else if (imp_ends_with_ci(r, ".snapmoduleinfo.decl")) {
            std::string txt;
            if (!imp_read_file_text(full, &txt)) return false;
            std::string dst = std::string("decls/snapmoduleinfo/") + module_stem + ".decl";
            if (!imp_write_cst_file(mod_dir, dst.c_str(), txt, report, diags)) return false;
        } else if (imp_ends_with_ci(r, ".decl")) {
            std::string txt;
            if (!imp_read_file_text(full, &txt)) return false;
            std::string dst = std::string("map-modules/") + module_stem + ".decl";
            if (!imp_write_cst_file(mod_dir, dst.c_str(), txt, report, diags)) return false;
        } else {
            std::vector<uint8_t> bin;
            if (!imp_read_file_bytes(full, &bin)) return false;
            std::string dst = std::string("map-modules/") + module_stem + "/" + r;
            if (!imp_write_binary_with_undo(mod_dir, dst.c_str(), bin.data(), bin.size(), report, diags)) {
                return false;
            }
        }
        DeleteFileA(imp_win_slashes(full).c_str());
    }
    return true;
}

/* ---------------- Public DOOM 3 List & Import Entry Points ---------------- */

int imp_list_doom3(const char *resolved_root, const char *filter,
                   char **out_json, df_diag_list_t *diags)
{
    imp_zip_vfs_t vfs;
    if (!imp_zip_vfs_mount(resolved_root, ".pk4", "base", &vfs, diags)) return 0;

    imp_strbuf_t js;
    js.puts_raw("{\"ok\":true,\"game\":\"doom3\",\"source_root\":");
    js.put_json_str(resolved_root ? resolved_root : "");
    js.puts_raw(",\"items\":[");
    size_t emitted = 0;
    for (size_t i = 0; i < vfs.entries.size() && emitted < 1024u; ++i) {
        const imp_vfs_entry_t &e = vfs.entries[i];
        if (filter && filter[0] && !imp_ci_contains(e.vpath, filter)) continue;
        const char *kind = "file";
        if (imp_ends_with_ci(e.vpath, ".md5mesh")) kind = "md5mesh";
        else if (imp_ends_with_ci(e.vpath, ".md5anim")) kind = "md5anim";
        else if (imp_ends_with_ci(e.vpath, ".mtr")) kind = "material";
        else if (imp_ends_with_ci(e.vpath, ".sndshd")) kind = "soundshader";
        else if (imp_ends_with_ci(e.vpath, ".map")) kind = "map";
        else if (imp_ends_with_ci(e.vpath, ".tga") || imp_ends_with_ci(e.vpath, ".png")) kind = "texture";
        else if (imp_ends_with_ci(e.vpath, ".wav") || imp_ends_with_ci(e.vpath, ".ogg")) kind = "audio";

        if (emitted++ > 0) js.putc_raw(',');
        js.puts_raw("{\"id\":"); js.put_json_str(e.vpath.c_str());
        js.puts_raw(",\"kind\":"); js.put_json_str(kind);
        js.puts_raw(",\"archive\":"); js.put_json_str(e.archive_name.c_str());
        js.appendf(",\"size\":%llu}", (unsigned long long)e.uncomp_size);
    }
    js.puts_raw("]}");
    if (out_json) *out_json = js.detach_malloc();
    return 1;
}

int imp_import_doom3(const df_import_req_t *req, const char *resolved_root,
                     df_import_report_t *report, df_diag_list_t *diags)
{
    imp_zip_vfs_t vfs;
    if (!imp_zip_vfs_mount(resolved_root, ".pk4", "base", &vfs, diags)) return 0;

    std::string target = imp_sanitize_ident(
        (req->as_name && req->as_name[0]) ? req->as_name : req->asset_spec, "doom3_asset");
    std::string spec_stem = imp_sanitize_ident(req->asset_spec, "");
    std::string stage_dir_rel = std::string(".studio/sources/doom3/") + target;

    /* Locate matching .md5mesh, .md5anim, .mtr, .sndshd, .map, .tga/.png, .wav/.ogg */
    const imp_vfs_entry_t *md5mesh_ent = NULL;
    std::vector<const imp_vfs_entry_t *> md5anim_ents;
    std::vector<const imp_vfs_entry_t *> mtr_ents;
    std::vector<const imp_vfs_entry_t *> sndshd_ents;
    const imp_vfs_entry_t *map_ent = NULL;
    const imp_vfs_entry_t *fallback_tex_ent = NULL;
    const imp_vfs_entry_t *fallback_wav_ent = NULL;

    bool want_map_explicit = imp_ends_with_ci(req->asset_spec, ".map");

    for (size_t i = 0; i < vfs.entries.size(); ++i) {
        const imp_vfs_entry_t &e = vfs.entries[i];
        bool matches = (strcmp(req->asset_spec, "*") == 0) ||
                       imp_ci_contains(e.vpath, req->asset_spec) ||
                       (!spec_stem.empty() && imp_ci_contains(e.vpath, spec_stem.c_str()));
        if (imp_ends_with_ci(e.vpath, ".mtr")) {
            mtr_ents.push_back(&e);
        } else if (imp_ends_with_ci(e.vpath, ".sndshd")) {
            sndshd_ents.push_back(&e);
        }
        if (!matches) {
            /* Also pair sibling .md5anim in the same directory as matched .md5mesh */
            continue;
        }
        if (imp_ends_with_ci(e.vpath, ".md5mesh") && !md5mesh_ent) md5mesh_ent = &e;
        else if (imp_ends_with_ci(e.vpath, ".md5anim")) md5anim_ents.push_back(&e);
        else if (imp_ends_with_ci(e.vpath, ".map") && !map_ent) map_ent = &e;
        else if ((imp_ends_with_ci(e.vpath, ".tga") || imp_ends_with_ci(e.vpath, ".png")) && !fallback_tex_ent) fallback_tex_ent = &e;
        else if ((imp_ends_with_ci(e.vpath, ".wav") || imp_ends_with_ci(e.vpath, ".ogg")) && !fallback_wav_ent) fallback_wav_ent = &e;
    }

    if (md5mesh_ent && md5anim_ents.empty()) {
        std::string mesh_dir = imp_parent_dir(md5mesh_ent->vpath);
        for (size_t i = 0; i < vfs.entries.size(); ++i) {
            const imp_vfs_entry_t &e = vfs.entries[i];
            if (imp_ends_with_ci(e.vpath, ".md5anim") && _stricmp(imp_parent_dir(e.vpath).c_str(), mesh_dir.c_str()) == 0) {
                md5anim_ents.push_back(&e);
            }
        }
    }

    if (!md5mesh_ent && !map_ent && !fallback_tex_ent && !fallback_wav_ent) {
        df_diag_add(diags, 0, DF_SEV_ERROR, "DF_IMPORT_DOOM3_NOT_FOUND", req->asset_spec, 0,
                    "No matching .md5mesh, .map, texture, or audio asset found in DOOM 3 .pk4 / base folder.");
        return 0;
    }

    std::string salt;
    if (!imp_prepare_mod_workspace(req->into_mod_dir, target.c_str(), target.c_str(),
                                   (want_map_explicit && !md5mesh_ent) ? "world" : "enemy",
                                   &salt, report, diags)) {
        return 0;
    }

    /* 1. Parse .mtr files + cook diffuse/normal/specular .tga/.png into .bimage */
    d3_mtr_info_t mtr_info;
    for (size_t i = 0; i < mtr_ents.size(); ++i) {
        std::vector<uint8_t> mb;
        if (!imp_zip_vfs_read(vfs, *mtr_ents[i], &mb, diags)) continue;
        std::string mtxt((const char *)mb.data(), mb.size());
        imp_stage_source_bytes(req->into_mod_dir, stage_dir_rel + "/" + imp_filename_stem(mtr_ents[i]->vpath) + ".mtr",
                               mb.data(), mb.size(), report);
        parse_d3_mtr_text(mtxt, &mtr_info);
    }

    const imp_vfs_entry_t *diff_ent = find_d3_tex_in_vfs(vfs, mtr_info.diffuse_map);
    if (!diff_ent) diff_ent = fallback_tex_ent;

    bool is_cutout = false;
    std::string diff_bim_rel = std::string("images/") + target + "_d.bimage";
    if (diff_ent) {
        std::vector<uint8_t> tb;
        if (!imp_zip_vfs_read(vfs, *diff_ent, &tb, diags)) return 0;
        std::string ext = imp_filename_ext_lower(diff_ent->vpath);
        if (ext.empty()) ext = ".tga";
        std::string st_rel = stage_dir_rel + "/" + target + "_d" + ext;
        imp_stage_source_bytes(req->into_mod_dir, st_rel, tb.data(), tb.size(), report);
        if (!imp_cook_image_file_to_bimage(req->into_mod_dir, imp_join_path(req->into_mod_dir, st_rel),
                                           diff_bim_rel, DF_IMG_ALBEDO_SRGB, &is_cutout, report, diags)) {
            return 0;
        }
    } else {
        uint8_t px[16 * 16 * 4];
        for (int i = 0; i < 16 * 16; ++i) {
            px[i * 4 + 0] = 155; px[i * 4 + 1] = 128; px[i * 4 + 2] = 108; px[i * 4 + 3] = 255;
        }
        if (!imp_cook_rgba_to_bimage(req->into_mod_dir, stage_dir_rel + "/fallback_d.png",
                                     diff_bim_rel, px, 16, 16, DF_IMG_ALBEDO_SRGB, &is_cutout, report, diags)) {
            return 0;
        }
    }

    bool has_norm_bim = false;
    const imp_vfs_entry_t *norm_ent = find_d3_tex_in_vfs(vfs, mtr_info.bump_map);
    if (norm_ent) {
        std::vector<uint8_t> nb;
        if (imp_zip_vfs_read(vfs, *norm_ent, &nb, diags)) {
            std::string ext = imp_filename_ext_lower(norm_ent->vpath);
            if (ext.empty()) ext = ".tga";
            std::string st_rel = stage_dir_rel + "/" + target + "_n" + ext;
            imp_stage_source_bytes(req->into_mod_dir, st_rel, nb.data(), nb.size(), report);
            if (imp_cook_image_file_to_bimage(req->into_mod_dir, imp_join_path(req->into_mod_dir, st_rel),
                                              std::string("images/") + target + "_n.bimage",
                                              DF_IMG_NORMAL_RG, NULL, report, diags)) {
                has_norm_bim = true;
            }
        }
    }

    std::string mat_logical = std::string("mods/") + salt + "/" + target + "_mat";
    std::string mat_rel = std::string("materials/") + target + "_mat.decl";
    imp_strbuf_t mat_sb;
    mat_sb.puts_raw("{\n\ttype layered\n");
    if (is_cutout || mtr_info.alphatest) mat_sb.puts_raw("\talphatest 0.5\n");
    if (is_cutout || mtr_info.twosided)  mat_sb.puts_raw("\ttwosided\n");
    mat_sb.appendf("\tlayer1 \"mods/%s/%s_d.tga\"\n", salt.c_str(), target.c_str());
    if (has_norm_bim) {
        mat_sb.appendf("\tlayer1normal \"mods/%s/%s_n.tga\"\n", salt.c_str(), target.c_str());
    }
    mat_sb.puts_raw("}\n");
    if (!imp_write_cst_file(req->into_mod_dir, mat_rel.c_str(), mat_sb.buf, report, diags)) return 0;

    /* 2. Compile .md5mesh + .md5anim into DOOM 2016 .bmd6skl + .bmd6model + .bmd6anim */
    if (md5mesh_ent) {
        std::vector<uint8_t> mesh_raw;
        if (!imp_zip_vfs_read(vfs, *md5mesh_ent, &mesh_raw, diags)) return 0;
        imp_stage_source_bytes(req->into_mod_dir, stage_dir_rel + "/" + target + ".md5mesh",
                               mesh_raw.data(), mesh_raw.size(), report);

        imp_rig_scene_t rig;
        std::vector<std::string> shaders;
        std::string mesh_txt((const char *)mesh_raw.data(), mesh_raw.size());
        if (!parse_md5mesh_text(mesh_txt, mat_logical, &rig, &shaders, diags)) return 0;

        for (size_t ai = 0; ai < md5anim_ents.size() && ai < 8u; ++ai) {
            std::vector<uint8_t> anim_raw;
            if (!imp_zip_vfs_read(vfs, *md5anim_ents[ai], &anim_raw, diags)) continue;
            std::string clip_stem = imp_sanitize_ident(md5anim_ents[ai]->vpath.c_str(), "idle");
            imp_stage_source_bytes(req->into_mod_dir, stage_dir_rel + "/" + clip_stem + ".md5anim",
                                   anim_raw.data(), anim_raw.size(), report);
            imp_rig_anim_t clip;
            std::string anim_txt((const char *)anim_raw.data(), anim_raw.size());
            if (parse_md5anim_text(anim_txt, clip_stem, rig, &clip, diags)) {
                rig.anims.push_back(std::move(clip));
            }
        }
        if (!imp_cook_rig_to_md6(req->into_mod_dir, "doom3", target.c_str(), salt, rig, report, diags)) {
            return 0;
        }
    }

    /* 3. Parse .sndshd + cook .wav/.ogg into Wwise v113 .wem + .bnk */
    std::vector<std::string> snd_wav_refs;
    for (size_t i = 0; i < sndshd_ents.size(); ++i) {
        std::vector<uint8_t> sb;
        if (!imp_zip_vfs_read(vfs, *sndshd_ents[i], &sb, diags)) continue;
        imp_stage_source_bytes(req->into_mod_dir, stage_dir_rel + "/" + imp_filename_stem(sndshd_ents[i]->vpath) + ".sndshd",
                               sb.data(), sb.size(), report);
        std::string stxt((const char *)sb.data(), sb.size());
        parse_d3_sndshd_wavs(stxt, &snd_wav_refs);
    }
    std::vector<imp_audio_clip_in_t> audio_clips;
    for (size_t i = 0; i < snd_wav_refs.size() && audio_clips.size() < 4u; ++i) {
        const imp_vfs_entry_t *we = imp_zip_vfs_find(vfs, snd_wav_refs[i].c_str());
        if (!we) continue;
        std::vector<uint8_t> wb;
        if (!imp_zip_vfs_read(vfs, *we, &wb, diags)) continue;
        std::string ext = imp_filename_ext_lower(we->vpath);
        if (ext.empty()) ext = ".wav";
        std::string srel = stage_dir_rel + "/snd_" + imp_sanitize_ident(we->vpath.c_str(), "clip") + ext;
        imp_stage_source_bytes(req->into_mod_dir, srel, wb.data(), wb.size(), report);
        audio_clips.push_back({
            std::string("play_") + target + "_" + imp_sanitize_ident(we->vpath.c_str(), "clip"),
            imp_join_path(req->into_mod_dir, srel)
        });
    }
    if (audio_clips.empty() && fallback_wav_ent) {
        std::vector<uint8_t> wb;
        if (imp_zip_vfs_read(vfs, *fallback_wav_ent, &wb, diags)) {
            std::string srel = stage_dir_rel + "/sfx.wav";
            imp_stage_source_bytes(req->into_mod_dir, srel, wb.data(), wb.size(), report);
            audio_clips.push_back({ std::string("play_") + target, imp_join_path(req->into_mod_dir, srel) });
        }
    }
    if (!audio_clips.empty()) {
        if (!imp_cook_wavs_to_bnk(req->into_mod_dir, (target + "_sfx").c_str(),
                                  std::string("sounds/") + target + "_sfx.bnk",
                                  audio_clips, report, diags)) {
            return 0;
        }
    }

    /* 4. Compile DOOM 3 brushDef3 .map room via df_cook_world_ex if present */
    std::string primary_decl;
    if (map_ent) {
        std::vector<uint8_t> map_raw;
        if (!imp_zip_vfs_read(vfs, *map_ent, &map_raw, diags)) return 0;
        std::string map_stage_rel = stage_dir_rel + "/" + target + ".map";
        imp_stage_source_bytes(req->into_mod_dir, map_stage_rel, map_raw.data(), map_raw.size(), report);

        std::string tmp_world = imp_join_path(req->into_mod_dir, ".studio/local/_tmp_d3_world");
        imp_ensure_dir(tmp_world);
        std::string map_abs = imp_join_path(req->into_mod_dir, map_stage_rel);

        df_cook_world_ext_req_t wext;
        memset(&wext, 0, sizeof(wext));
        wext.base.input_path = map_abs.c_str();
        wext.base.out_dir = tmp_world.c_str();
        wext.base.module_name = target.c_str();
        wext.base.snap_portals_512x256 = 0;
        wext.base.bake_all_8_aas_classes = 0;
        wext.salt = salt.c_str();
        if (!df_cook_world_ex(&wext, diags)) return 0;
        if (!commit_cooked_world_dir(req->into_mod_dir, tmp_world, target, report, diags)) return 0;
        primary_decl = std::string("map-modules/") + target + ".decl";
    }

    /* 5. Emit entity decl via 3-way CST + co-op Lua brain */
    std::string ent_rel = std::string("entities/") + target + ".decl";
    if (md5mesh_ent || !map_ent) {
        imp_strbuf_t ent_sb;
        ent_sb.puts_raw("{\n\tedit = {\n\t\tstartingHealth = 250;\n");
        if (md5mesh_ent) {
            ent_sb.puts_raw("\t\trenderModelInfo = {\n");
            ent_sb.appendf("\t\t\tmodel = \"mods/%s/%s.md6\";\n", salt.c_str(), target.c_str());
            ent_sb.puts_raw("\t\t};\n");
        }
        ent_sb.puts_raw("\t}\n}\n");
        if (!imp_write_cst_file(req->into_mod_dir, ent_rel.c_str(), ent_sb.buf, report, diags)) return 0;
        primary_decl = ent_rel;
    }

    const char *helper_lua =
        "local M = {}\n"
        "function M.on_map_start()\n"
        "    if net.is_host() then net.set_var(\"doom3_spawn_ready\", true) end\n"
        "end\n"
        "function M.on_tick(dt)\n"
        "end\n"
        "return M\n";
    if (!imp_write_binary_with_undo(req->into_mod_dir, "scripts/lib/doom3_behavior.lua",
                                    helper_lua, strlen(helper_lua), report, diags)) {
        return 0;
    }
    if (!imp_emit_coop_main_lua(req->into_mod_dir, "doom3_behavior", report, diags)) return 0;

    std::string recipe_rel = std::string(".studio/recipes/doom3/") + target + ".import.json";
    imp_strbuf_t rec;
    rec.puts_raw("{\n  \"game\": \"doom3\",\n  \"asset_spec\": "); rec.put_json_str(req->asset_spec);
    rec.puts_raw(",\n  \"target\": "); rec.put_json_str(target.c_str());
    rec.puts_raw(",\n  \"primary_decl\": "); rec.put_json_str(primary_decl.c_str());
    rec.puts_raw("\n}\n");
    if (!imp_write_cst_file(req->into_mod_dir, recipe_rel.c_str(), rec.buf, report, diags)) return 0;

    strncpy_s(report->primary_decl_rel, sizeof(report->primary_decl_rel), primary_decl.c_str(), _TRUNCATE);
    strncpy_s(report->recipe_rel, sizeof(report->recipe_rel), recipe_rel.c_str(), _TRUNCATE);
    report->ok = 1;
    return 1;
}
