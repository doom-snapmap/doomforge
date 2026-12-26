/* wbmd6_rig_budget.cpp -- MD6Doc Stage 1 (Rig & Mesh Ingestion / Inspection) and
 * Stage 2 (Joint Budget Folding <= 248/255 + 8 < numJoints < 24 -> 24 SIMD Padding
 * with 4-bone DrawVert skin-weight remapping & CRC-16-CCITT recalculation).
 * Pure 7-bit ASCII.
 */
#define _CRT_SECURE_NO_WARNINGS
#define NOMINMAX
#define WIN32_LEAN_AND_MEAN
#include <windows.h>

#include "wbmd6_internal.h"

#include <algorithm>
#include <array>
#include <cctype>
#include <cmath>
#include <cstdio>
#include <cstdlib>
#include <cstring>

namespace wbmd6 {

namespace {

static const uint8_t k_md6skl_magic[4]  = { 0x0E, 0x02, 0x53, 0x4D };
static const uint8_t k_md6mesh_magic[4] = { 0x2B, 0x02, 0x4D, 0x4D };
static const uint8_t k_md6mesh_stamp[4] = { 0x52, 0x44, 0xB4, 0x20 };

void quat_trs_to_mat3x4(const float q[4], const float s[3], const float t[3], float m[12])
{
    float x = q[0], y = q[1], z = q[2], w = q[3];
    float x2 = x + x, y2 = y + y, z2 = z + z;
    float xx2 = x * x2, yy2 = y * y2, zz2 = z * z2;
    float xy = x * y2, xz = x * z2, yz = y * z2;
    float wx = w * x2, wy = w * y2, wz = w * z2;

    m[0]  = (1.0f - (yy2 + zz2)) * s[0];
    m[1]  = (xy - wz) * s[1];
    m[2]  = (xz + wy) * s[2];
    m[3]  = t[0];

    m[4]  = (xy + wz) * s[0];
    m[5]  = (1.0f - (xx2 + zz2)) * s[1];
    m[6]  = (yz - wx) * s[2];
    m[7]  = t[1];

    m[8]  = (xz - wy) * s[0];
    m[9]  = (yz + wx) * s[1];
    m[10] = (1.0f - (xx2 + yy2)) * s[2];
    m[11] = t[2];
}

void mul_mat3x4(const float a[12], const float b[12], float out[12])
{
    float r[12];
    for (int i = 0; i < 3; ++i) {
        for (int j = 0; j < 4; ++j) {
            r[i * 4 + j] = a[i * 4 + 0] * b[0 + j] +
                           a[i * 4 + 1] * b[4 + j] +
                           a[i * 4 + 2] * b[8 + j] +
                           (j == 3 ? a[i * 4 + 3] : 0.0f);
        }
    }
    std::memcpy(out, r, sizeof(r));
}

void invert_rigid_mat3x4(const float m[12], float inv[12])
{
    /* Orthonormalize/invert 3x3 basis + translation */
    float r00 = m[0], r01 = m[1], r02 = m[2];
    float r10 = m[4], r11 = m[5], r12 = m[6];
    float r20 = m[8], r21 = m[9], r22 = m[10];
    float det = r00 * (r11 * r22 - r12 * r21) -
                r01 * (r10 * r22 - r12 * r20) +
                r02 * (r10 * r21 - r11 * r20);
    if (std::fabs(det) < 1e-8f) {
        static const float k_id[12] = {1,0,0,0, 0,1,0,0, 0,0,1,0};
        std::memcpy(inv, k_id, sizeof(k_id));
        return;
    }
    float id = 1.0f / det;
    inv[0]  =  (r11 * r22 - r12 * r21) * id;
    inv[1]  = -(r01 * r22 - r02 * r21) * id;
    inv[2]  =  (r01 * r12 - r02 * r11) * id;
    inv[4]  = -(r10 * r22 - r12 * r20) * id;
    inv[5]  =  (r00 * r22 - r02 * r20) * id;
    inv[6]  = -(r00 * r12 - r02 * r10) * id;
    inv[8]  =  (r10 * r21 - r11 * r20) * id;
    inv[9]  = -(r00 * r21 - r01 * r20) * id;
    inv[10] =  (r00 * r11 - r01 * r10) * id;

    float tx = m[3], ty = m[7], tz = m[11];
    inv[3]  = -(inv[0] * tx + inv[1] * ty + inv[2]  * tz);
    inv[7]  = -(inv[4] * tx + inv[5] * ty + inv[6]  * tz);
    inv[11] = -(inv[8] * tx + inv[9] * ty + inv[10] * tz);
}

void mat3x4_to_quat_trans(const float m[12], float out_q[4], float out_t[3])
{
    out_t[0] = m[3];
    out_t[1] = m[7];
    out_t[2] = m[11];

    float r00 = m[0], r01 = m[1], r02 = m[2];
    float r10 = m[4], r11 = m[5], r12 = m[6];
    float r20 = m[8], r21 = m[9], r22 = m[10];
    float tr = r00 + r11 + r22;
    float qx, qy, qz, qw;
    if (tr > 0.0f) {
        float S = std::sqrt(tr + 1.0f) * 2.0f;
        qw = 0.25f * S;
        qx = (r21 - r12) / S;
        qy = (r02 - r20) / S;
        qz = (r10 - r01) / S;
    } else if (r00 > r11 && r00 > r22) {
        float S = std::sqrt(1.0f + r00 - r11 - r22) * 2.0f;
        qw = (r21 - r12) / S;
        qx = 0.25f * S;
        qy = (r01 + r10) / S;
        qz = (r02 + r20) / S;
    } else if (r11 > r22) {
        float S = std::sqrt(1.0f + r11 - r00 - r22) * 2.0f;
        qw = (r02 - r20) / S;
        qx = (r01 + r10) / S;
        qy = 0.25f * S;
        qz = (r12 + r21) / S;
    } else {
        float S = std::sqrt(1.0f + r22 - r00 - r11) * 2.0f;
        qw = (r10 - r01) / S;
        qx = (r02 + r20) / S;
        qy = (r12 + r21) / S;
        qz = 0.25f * S;
    }
    float ql = std::sqrt(qx * qx + qy * qy + qz * qz + qw * qw);
    if (ql > 1e-7f) {
        out_q[0] = qx / ql; out_q[1] = qy / ql; out_q[2] = qz / ql; out_q[3] = qw / ql;
    } else {
        out_q[0] = 0.0f; out_q[1] = 0.0f; out_q[2] = 0.0f; out_q[3] = 1.0f;
    }
}

uint16_t crc16_ccitt_parents_be(const int16_t *parents, size_t nj)
{
    uint16_t crc = 0xFFFFu;
    for (size_t i = 0; i < nj; ++i) {
        uint16_t u = static_cast<uint16_t>(parents[i]);
        uint8_t b[2] = { static_cast<uint8_t>((u >> 8) & 0xFFu), static_cast<uint8_t>(u & 0xFFu) };
        for (int k = 0; k < 2; ++k) {
            crc ^= static_cast<uint16_t>(b[k]) << 8;
            for (int bit = 0; bit < 8; ++bit) {
                crc = (crc & 0x8000u) ? static_cast<uint16_t>((crc << 1) ^ 0x1021u)
                                      : static_cast<uint16_t>(crc << 1);
            }
        }
    }
    return crc;
}

/* Big-endian / Little-endian binary buffer writer */
struct BinBuf {
    std::vector<uint8_t> d;
    void put(const void *p, size_t n) {
        const uint8_t *b = static_cast<const uint8_t *>(p);
        d.insert(d.end(), b, b + n);
    }
    void put_u8(uint8_t v) { d.push_back(v); }
    void put_zeros(size_t n) { d.insert(d.end(), n, 0u); }
    void put_be16(uint16_t v) {
        d.push_back(static_cast<uint8_t>((v >> 8) & 0xFFu));
        d.push_back(static_cast<uint8_t>(v & 0xFFu));
    }
    void put_be32(uint32_t v) {
        d.push_back(static_cast<uint8_t>((v >> 24) & 0xFFu));
        d.push_back(static_cast<uint8_t>((v >> 16) & 0xFFu));
        d.push_back(static_cast<uint8_t>((v >> 8) & 0xFFu));
        d.push_back(static_cast<uint8_t>(v & 0xFFu));
    }
    void put_le32(uint32_t v) {
        d.push_back(static_cast<uint8_t>(v & 0xFFu));
        d.push_back(static_cast<uint8_t>((v >> 8) & 0xFFu));
        d.push_back(static_cast<uint8_t>((v >> 16) & 0xFFu));
        d.push_back(static_cast<uint8_t>((v >> 24) & 0xFFu));
    }
    void put_bef32(float f) {
        uint32_t u = 0;
        std::memcpy(&u, &f, 4u);
        put_be32(u);
    }
    void put_idstr(const std::string &s) {
        put_le32(static_cast<uint32_t>(s.size()));
        if (!s.empty()) put(s.data(), s.size());
    }
};

struct RepackJoint {
    std::string name;
    int16_t parent = -1;
    float local_quat[4] = {0.0f, 0.0f, 0.0f, 1.0f};
    float local_trans[3] = {0.0f, 0.0f, 0.0f};
    float inv_bind[12] = {1,0,0,0, 0,1,0,0, 0,0,1,0};
    uint8_t torso_weight = 255u;
};

bool serialize_bmd6skl_binary(const std::vector<RepackJoint> &joints, uint16_t crc, std::vector<uint8_t> &out_bytes)
{
    uint32_t nj = static_cast<uint32_t>(joints.size());
    if (nj == 0 || nj > 256u) return false;
    uint32_t pj = (nj + 7u) & ~7u;
    uint32_t nc = 0u, pc = 0u;
    uint32_t base = 64u;
    uint32_t ptbl = base + pj * 0x28u + pc * 4u;
    uint32_t htbl = ptbl + pj * 2u;
    uint32_t utbl = htbl + pj * 2u;
    uint32_t user_start = utbl + pc * 2u;
    uint32_t w0_off = user_start;
    uint32_t w2_off = w0_off + pj;
    uint32_t users_at = w2_off + pj;
    uint16_t jw[8] = {
        static_cast<uint16_t>(w0_off),
        static_cast<uint16_t>(w2_off),
        static_cast<uint16_t>(w2_off),
        static_cast<uint16_t>(users_at),
        static_cast<uint16_t>(users_at),
        static_cast<uint16_t>(users_at),
        static_cast<uint16_t>(users_at),
        static_cast<uint16_t>(users_at)
    };
    uint16_t uw[8];
    for (int i = 0; i < 8; ++i) uw[i] = static_cast<uint16_t>(users_at);
    uint32_t inv_off = (users_at + 15u) & ~15u;
    uint32_t blk_size = inv_off + pj * 48u;
    if (blk_size > 0xFFFFu) return false;

    BinBuf blk;
    blk.put_be16(static_cast<uint16_t>(blk_size));
    blk.put_be16(static_cast<uint16_t>(nj));
    blk.put_be16(static_cast<uint16_t>(nc));
    blk.put_be16(crc);
    blk.put_be16(static_cast<uint16_t>(base));
    blk.put_be16(static_cast<uint16_t>(inv_off));
    blk.put_be16(static_cast<uint16_t>(ptbl));
    blk.put_be16(static_cast<uint16_t>(htbl));
    blk.put_be16(static_cast<uint16_t>(utbl));
    for (int i = 0; i < 8; ++i) blk.put_be16(jw[i]);
    for (int i = 0; i < 8; ++i) blk.put_be16(uw[i]);
    blk.put_zeros(14u);

    for (uint32_t i = 0; i < pj; ++i) {
        if (i < nj) {
            for (int k = 0; k < 4; ++k) blk.put_bef32(joints[i].local_quat[k]);
        } else {
            blk.put_bef32(0.0f); blk.put_bef32(0.0f); blk.put_bef32(0.0f); blk.put_bef32(1.0f);
        }
    }
    for (uint32_t i = 0; i < pj; ++i) {
        blk.put_bef32(1.0f); blk.put_bef32(1.0f); blk.put_bef32(1.0f);
    }
    for (uint32_t i = 0; i < pj; ++i) {
        if (i < nj) {
            for (int k = 0; k < 3; ++k) blk.put_bef32(joints[i].local_trans[k]);
        } else {
            blk.put_bef32(0.0f); blk.put_bef32(0.0f); blk.put_bef32(0.0f);
        }
    }
    for (uint32_t i = 0; i < pj; ++i) {
        int16_t p = (i < nj) ? joints[i].parent : -1;
        blk.put_be16(static_cast<uint16_t>(p));
    }
    for (uint32_t i = 0; i < pj; ++i) blk.put_be16(0xFFFFu);
    for (uint32_t i = 0; i < pj; ++i) blk.put_u8((i < nj) ? 255u : 0u);
    for (uint32_t i = 0; i < pj; ++i) blk.put_u8((i < nj) ? joints[i].torso_weight : 0u);
    if (blk.d.size() < inv_off) blk.put_zeros(inv_off - blk.d.size());

    static const float k_ident[12] = {1,0,0,0, 0,1,0,0, 0,0,1,0};
    for (uint32_t i = 0; i < pj; ++i) {
        const float *m = (i < nj) ? joints[i].inv_bind : k_ident;
        for (int k = 0; k < 12; ++k) blk.put_bef32(m[k]);
    }
    if (blk.d.size() != blk_size) return false;

    BinBuf out;
    out.put(k_md6skl_magic, 4u);
    out.put_be32(0x5244B420u);
    out.put_be32(blk_size);
    out.put(blk.d.data(), blk.d.size());
    for (uint32_t i = 0; i < pj; ++i) {
        out.put_idstr((i < nj) ? joints[i].name : "");
    }
    out.put(k_md6skl_magic, 4u);
    out_bytes = std::move(out.d);
    return true;
}

void pack_remapped_4bone(const uint16_t in_j[4], const float in_w[4],
                         uint16_t out_j[4], uint8_t &out_w1, uint8_t &out_w23)
{
    uint16_t j[4] = {0, 0, 0, 0};
    float w[4] = {0.0f, 0.0f, 0.0f, 0.0f};
    int count = 0;
    for (int k = 0; k < 4; ++k) {
        if (std::isfinite(in_w[k]) && in_w[k] > 1e-6f) {
            bool merged = false;
            for (int m = 0; m < count; ++m) {
                if (j[m] == in_j[k]) { w[m] += in_w[k]; merged = true; break; }
            }
            if (!merged) {
                j[count] = in_j[k];
                w[count] = in_w[k];
                count++;
            }
        }
    }
    if (count == 0) { j[0] = 0u; w[0] = 1.0f; count = 1; }
    for (int a = 0; a < count; ++a) {
        for (int b = a + 1; b < count; ++b) {
            if (w[b] > w[a]) {
                std::swap(w[a], w[b]);
                std::swap(j[a], j[b]);
            }
        }
    }
    float sum = 0.0f;
    for (int k = 0; k < count; ++k) sum += w[k];
    if (sum > 1e-8f) {
        for (int k = 0; k < count; ++k) w[k] /= sum;
    } else {
        w[0] = 1.0f; count = 1;
    }
    for (int k = count; k < 4; ++k) { j[k] = j[0]; w[k] = 0.0f; }

    int q1 = static_cast<int>(std::floor(w[1] * 254.0f + 0.5f));
    int q2 = static_cast<int>(std::floor(w[2] * 45.0f  + 0.5f));
    int q3 = static_cast<int>(std::floor(w[3] * 60.0f  + 0.5f));
    if (q1 < 0) q1 = 0; if (q1 > 127) q1 = 127;
    if (q2 < 0) q2 = 0; if (q2 > 15)  q2 = 15;
    if (q3 < 0) q3 = 0; if (q3 > 15)  q3 = 15;

    for (int k = 0; k < 4; ++k) out_j[k] = j[k];
    out_w1 = static_cast<uint8_t>(q1);
    out_w23 = static_cast<uint8_t>((q2 << 4) | q3);
}

bool serialize_bmd6model_remapped(const df_md6mesh_parsed_t &parsed,
                                  const std::string &skel_logical,
                                  uint32_t new_padded_joints,
                                  const std::vector<int> &old_to_new_joint,
                                  std::vector<uint8_t> &out_bytes)
{
    if (parsed.mesh_count == 0) return false;

    BinBuf out;
    out.put(k_md6mesh_magic, 4u);
    out.put(k_md6mesh_stamp, 4u);
    out.put(k_md6mesh_stamp, 4u);
    out.put_idstr(skel_logical);
    for (int k = 0; k < 6; ++k) out.put_bef32(parsed.bounds_a[k]);
    out.put_u8(1u);
    out.put_idstr("");
    out.put_be16(static_cast<uint16_t>(new_padded_joints));
    for (uint32_t j = 0; j < new_padded_joints; ++j) {
        out.put_u8(static_cast<uint8_t>(j < 255u ? j : 255u));
    }
    for (int k = 0; k < 6; ++k) out.put_bef32(parsed.bounds_b[k]);
    out.put_zeros(40u); /* 0 mid_shapes + 36-byte trailer */
    out.put_be32(parsed.mesh_count);

    for (uint32_t m = 0; m < parsed.mesh_count; ++m) {
        const df_md6mesh_surface_t &sf = parsed.meshes[m];
        uint32_t vc = sf.num_verts;
        std::vector<uint8_t> vbuf(sf.verts_raw, sf.verts_raw + static_cast<size_t>(vc) * 48u);

        uint16_t min_j = 0xFFFFu, max_j = 0u;
        std::vector<std::array<uint16_t, 4>> remapped_j(vc);

        for (uint32_t v = 0; v < vc; ++v) {
            uint8_t *v48 = vbuf.data() + static_cast<size_t>(v) * 48u;
            uint8_t w23 = v48[0x17];
            uint8_t sgn = static_cast<uint8_t>(v48[0x1B] & 0x80u);
            uint8_t q1  = static_cast<uint8_t>(v48[0x1B] & 0x7Fu);

            float w1 = static_cast<float>(q1) / 254.0f;
            float w2 = static_cast<float>((w23 >> 4) & 0x0Fu) / 45.0f;
            float w3 = static_cast<float>(w23 & 0x0Fu) / 60.0f;
            float w0 = std::max(0.0f, 1.0f - (w1 + w2 + w3));
            float raw_w[4] = { w0, w1, w2, w3 };
            uint16_t raw_j[4] = {0, 0, 0, 0};

            for (int k = 0; k < 4; ++k) {
                uint32_t old_j = sf.joint_offset + static_cast<uint32_t>(v48[0x1C + k]);
                int nj = (old_j < old_to_new_joint.size()) ? old_to_new_joint[old_j] : 0;
                if (nj < 0) nj = 0;
                raw_j[k] = static_cast<uint16_t>(nj);
            }

            uint8_t nw1 = 0, nw23 = 0;
            pack_remapped_4bone(raw_j, raw_w, remapped_j[v].data(), nw1, nw23);
            v48[0x17] = nw23;
            v48[0x1B] = static_cast<uint8_t>(sgn | (nw1 & 0x7Fu));

            for (int k = 0; k < 4; ++k) {
                if (remapped_j[v][k] < min_j) min_j = remapped_j[v][k];
                if (remapped_j[v][k] > max_j) max_j = remapped_j[v][k];
            }
        }

        if (min_j == 0xFFFFu) { min_j = 0u; max_j = 0u; }
        uint32_t j_offset = static_cast<uint32_t>(min_j & ~15u);
        if (max_j - j_offset > 255u) {
            /* Clamp span into 256 window if needed */
            j_offset = (max_j > 255u) ? ((max_j - 255u) & ~15u) : 0u;
        }
        uint32_t j_span = static_cast<uint32_t>(max_j) - j_offset + 1u;

        for (uint32_t v = 0; v < vc; ++v) {
            uint8_t *v48 = vbuf.data() + static_cast<size_t>(v) * 48u;
            for (int k = 0; k < 4; ++k) {
                int rel = static_cast<int>(remapped_j[v][k]) - static_cast<int>(j_offset);
                if (rel < 0) rel = 0;
                if (rel > 255) rel = 255;
                v48[0x1C + k] = static_cast<uint8_t>(rel);
            }
        }

        out.put_idstr(sf.name);
        out.put_idstr(sf.material);
        out.put_u8(1u);
        out.put_be32(1u);
        out.put_be32(vc);
        out.put_be32(sf.num_tris);
        for (int a = 0; a < 3; ++a) out.put_bef32(sf.bmin[a]);
        for (int a = 0; a < 3; ++a) out.put_bef32(sf.bmax[a]);
        out.put(vbuf.data(), vbuf.size());
        for (uint32_t k = 0; k < sf.num_tris * 3u; ++k) {
            out.put_be16(sf.indices[k]);
        }
        out.put_be32(j_offset);
        out.put_be32(j_span);
        out.put_be32(0u); /* checksum */
        out.put_u8(0u);   /* has_morph_normals */
        out.put_be32(0u); /* 0 blendshapes on repacked mesh */
    }

    out.put_be32(parsed.mesh_count);
    for (uint32_t m = 0; m < parsed.mesh_count; ++m) {
        out.put_idstr(parsed.meshes[m].material);
        out.put_be32(m);
        out.put_be32(0u);
        out.put_be32(parsed.meshes[m].num_verts > 0 ? parsed.meshes[m].num_verts - 1u : 0u);
    }
    out.put(k_md6mesh_magic, 4u);
    out_bytes = std::move(out.d);
    return true;
}

bool is_helper_leaf_bone_name(const std::string &name)
{
    static const char *k_tokens[] = {
        "twist", "helper", "roll", "nub", "_end", "end_", "ik_", "_ik",
        "pole", "jiggle", "cloth_end", "leaf", "dummy", "ctrl", "socket_helper"
    };
    for (const char *tok : k_tokens) {
        if (wbmd6_contains_ci(name, tok)) return true;
    }
    return false;
}

} /* namespace */

/* ---------------- LoadedActorRig Joint Lookup & Loader ---------------- */

int LoadedActorRig::find_joint_ci(const std::string &jname) const
{
    if (jname.empty()) return -1;
    for (size_t i = 0; i < joints.size(); ++i) {
        if (wbmd6_stricmp(joints[i].name.c_str(), jname.c_str()) == 0) {
            return static_cast<int>(i);
        }
    }
    return -1;
}

int LoadedActorRig::find_joint_substr_ci(const char *needle) const
{
    if (!needle || !needle[0]) return -1;
    for (size_t i = 0; i < joints.size(); ++i) {
        if (wbmd6_contains_ci(joints[i].name, needle)) {
            return static_cast<int>(i);
        }
    }
    return -1;
}

bool wbmd6_load_actor_rig(const char *mod_dir, const std::string &actor_name,
                          LoadedActorRig &out_rig, df_diag_list_t *diags)
{
    out_rig = LoadedActorRig{};
    std::string stem = wbmd6_sanitize_stem(actor_name);
    out_rig.skl_rel_path = "meshes/" + stem + ".bmd6skl";
    out_rig.mesh_rel_path = "meshes/" + stem + ".bmd6model";

    std::string skl_abs = wbmd6_join_path(mod_dir, out_rig.skl_rel_path);
    std::vector<uint8_t> skl_raw;
    if (wbmd6_read_file(skl_abs, skl_raw)) {
        df_md6skl_parsed_t skl{};
        if (df_md6skl_parse(skl_raw.data(), skl_raw.size(), &skl, diags)) {
            out_rig.has_skl = true;
            out_rig.crc = skl.crc;
            out_rig.padded_joints = skl.padded_joints;
            out_rig.joints.resize(skl.num_joints);
            for (uint16_t j = 0; j < skl.num_joints; ++j) {
                ActorJointInfo &ji = out_rig.joints[j];
                ji.name = skl.joints[j].name;
                ji.parent = skl.joints[j].parent;
                std::memcpy(ji.local_quat, skl.joints[j].local_quat, 16u);
                std::memcpy(ji.local_trans, skl.joints[j].local_trans, 12u);
                float loc[12];
                quat_trs_to_mat3x4(skl.joints[j].local_quat, skl.joints[j].local_scale, skl.joints[j].local_trans, loc);
                if (ji.parent >= 0 && ji.parent < static_cast<int>(j)) {
                    mul_mat3x4(out_rig.joints[static_cast<size_t>(ji.parent)].world_mat, loc, ji.world_mat);
                } else {
                    std::memcpy(ji.world_mat, loc, sizeof(loc));
                }
            }
            df_md6skl_free(&skl);
        }
    }

    std::string mesh_abs = wbmd6_join_path(mod_dir, out_rig.mesh_rel_path);
    std::vector<uint8_t> mesh_raw;
    if (wbmd6_read_file(mesh_abs, mesh_raw)) {
        df_md6mesh_parsed_t mesh{};
        if (df_md6mesh_parse(mesh_raw.data(), mesh_raw.size(), &mesh, diags)) {
            out_rig.has_mesh = true;
            out_rig.skeleton_logical = mesh.skeleton_name;
            float gmin[3] = { 1e30f,  1e30f,  1e30f};
            float gmax[3] = {-1e30f, -1e30f, -1e30f};
            for (uint32_t m = 0; m < mesh.mesh_count; ++m) {
                const df_md6mesh_surface_t &sf = mesh.meshes[m];
                ActorSubmeshInfo sm;
                sm.name = sf.name;
                sm.material = sf.material;
                sm.num_verts = sf.num_verts;
                sm.num_tris = sf.num_tris;
                sm.num_blend_shapes = sf.num_blend_shapes;
                std::memcpy(sm.bmin, sf.bmin, 12u);
                std::memcpy(sm.bmax, sf.bmax, 12u);
                for (int a = 0; a < 3; ++a) {
                    if (sf.bmin[a] < gmin[a]) gmin[a] = sf.bmin[a];
                    if (sf.bmax[a] > gmax[a]) gmax[a] = sf.bmax[a];
                }
                out_rig.submeshes.push_back(std::move(sm));
            }
            if (gmin[0] <= gmax[0]) {
                std::memcpy(out_rig.aabb_min, gmin, 12u);
                std::memcpy(out_rig.aabb_max, gmax, 12u);
            }
            df_md6mesh_free(&mesh);
        }
    }

    /* Discover animations/<actor>*.bmd6anim clips */
    std::string anim_glob = wbmd6_join_path(mod_dir, "animations\\*.bmd6anim");
    WIN32_FIND_DATAA fd;
    HANDLE h = FindFirstFileA(anim_glob.c_str(), &fd);
    if (h != INVALID_HANDLE_VALUE) {
        do {
            if (fd.dwFileAttributes & FILE_ATTRIBUTE_DIRECTORY) continue;
            std::string fn = fd.cFileName;
            std::string rel = "animations/" + fn;
            std::vector<uint8_t> araw;
            if (wbmd6_read_file(wbmd6_join_path(mod_dir, rel), araw)) {
                df_md6anim_info_t info{};
                df_diag_list_t ign{};
                df_diag_list_init(&ign);
                if (df_md6anim_inspect(araw.data(), araw.size(), &info, &ign)) {
                    ActorAnimClipInfo cl;
                    cl.rel_path = rel;
                    std::string astem = wbmd6_sanitize_stem(fn);
                    std::string pref = stem + "_";
                    if (astem.compare(0, pref.size(), pref) == 0 && astem.size() > pref.size()) {
                        cl.alias = astem.substr(pref.size());
                    } else {
                        cl.alias = astem;
                    }
                    cl.num_frames = static_cast<int>(info.num_frames);
                    cl.fps = info.frame_rate > 0 ? static_cast<int>(info.frame_rate) : 30;
                    out_rig.clips.push_back(std::move(cl));
                }
                df_diag_list_free(&ign);
            }
        } while (FindNextFileA(h, &fd));
        FindClose(h);
    }

    return out_rig.has_skl || out_rig.has_mesh;
}

static JsonVal build_rig_inspect_json(const std::string &actor_name, const LoadedActorRig &rig)
{
    JsonVal res = JsonVal::make_obj();
    res.set("actor_name", JsonVal::make_str(actor_name));
    res.set("has_skeleton", JsonVal::make_bool(rig.has_skl));
    res.set("has_mesh", JsonVal::make_bool(rig.has_mesh));
    res.set("skl_path", JsonVal::make_str(rig.skl_rel_path));
    res.set("mesh_path", JsonVal::make_str(rig.mesh_rel_path));
    res.set("joint_count", JsonVal::make_num(static_cast<double>(rig.joints.size())));
    res.set("padded_joints", JsonVal::make_num(rig.padded_joints));
    res.set("crc", JsonVal::make_num(rig.crc));
    res.set("within_skinning_248", JsonVal::make_bool(rig.joints.size() <= 248u));
    res.set("simd_24_safe", JsonVal::make_bool(!(rig.joints.size() > 8u && rig.joints.size() < 24u)));

    JsonVal amin = JsonVal::make_arr(), amax = JsonVal::make_arr();
    for (int i = 0; i < 3; ++i) {
        amin.push(JsonVal::make_num(rig.aabb_min[i]));
        amax.push(JsonVal::make_num(rig.aabb_max[i]));
    }
    res.set("aabb_min", std::move(amin));
    res.set("aabb_max", std::move(amax));

    JsonVal jarr = JsonVal::make_arr();
    for (size_t i = 0; i < rig.joints.size(); ++i) {
        const ActorJointInfo &ji = rig.joints[i];
        JsonVal j = JsonVal::make_obj();
        j.set("index", JsonVal::make_num(static_cast<double>(i)));
        j.set("name", JsonVal::make_str(ji.name));
        j.set("parent", JsonVal::make_num(ji.parent));
        Vec3 wp = ji.world_pos();
        JsonVal pos = JsonVal::make_arr();
        pos.push(JsonVal::make_num(wp.x));
        pos.push(JsonVal::make_num(wp.y));
        pos.push(JsonVal::make_num(wp.z));
        j.set("world_pos", std::move(pos));
        jarr.push(std::move(j));
    }
    res.set("joints", std::move(jarr));

    JsonVal sarr = JsonVal::make_arr();
    uint32_t total_verts = 0, total_tris = 0;
    for (const auto &sm : rig.submeshes) {
        JsonVal s = JsonVal::make_obj();
        s.set("name", JsonVal::make_str(sm.name));
        s.set("material", JsonVal::make_str(sm.material));
        s.set("num_verts", JsonVal::make_num(sm.num_verts));
        s.set("num_tris", JsonVal::make_num(sm.num_tris));
        s.set("num_blend_shapes", JsonVal::make_num(sm.num_blend_shapes));
        total_verts += sm.num_verts;
        total_tris += sm.num_tris;
        sarr.push(std::move(s));
    }
    res.set("submeshes", std::move(sarr));
    res.set("total_verts", JsonVal::make_num(total_verts));
    res.set("total_tris", JsonVal::make_num(total_tris));

    JsonVal carr = JsonVal::make_arr();
    for (const auto &cl : rig.clips) {
        JsonVal c = JsonVal::make_obj();
        c.set("alias", JsonVal::make_str(cl.alias));
        c.set("path", JsonVal::make_str(cl.rel_path));
        c.set("num_frames", JsonVal::make_num(cl.num_frames));
        c.set("fps", JsonVal::make_num(cl.fps));
        carr.push(std::move(c));
    }
    res.set("clips", std::move(carr));
    return res;
}

/* ---------------- Stage 1: ingest_rig & inspect_actor ---------------- */

bool wbmd6_stage_ingest_rig(df_coedit_bus_t *bus, const char *mod_dir, const std::string &salt,
                            Md6DocRecipe &recipe, const JsonVal &params,
                            LoadedActorRig &out_rig, JsonVal &out_stage_json, df_diag_list_t *diags)
{
    std::string stem = recipe.actor_name;
    std::string src = params.str_or("input_path", params.str_or("source_path", recipe.source_path));
    if (params.get("scale")) recipe.import_scale = static_cast<float>(params.num_or("scale", 1.0));
    if (params.get("z_up")) recipe.import_z_up = params.bool_or("z_up", true);
    if (params.get("material_path")) recipe.default_material = params.str_or("material_path");

    if (recipe.default_material.empty()) {
        recipe.default_material = "mods/" + salt + "/" + stem + "_skin";
    }

    std::string out_mesh_rel = "meshes/" + stem + ".bmd6model";
    std::string out_skl_rel  = "meshes/" + stem + ".bmd6skl";
    std::string out_mesh_abs = wbmd6_join_path(mod_dir, out_mesh_rel);
    std::string out_skl_abs  = wbmd6_join_path(mod_dir, out_skl_rel);

    if (!src.empty()) {
        std::string resolved_src = src;
        if (!wbmd6_file_exists(resolved_src)) {
            std::string cand = wbmd6_join_path(mod_dir, src);
            if (wbmd6_file_exists(cand)) resolved_src = cand;
        }
        std::string low_src = wbmd6_to_lower(resolved_src);
        bool is_existing_bmd6 = (low_src.find(".bmd6model") != std::string::npos ||
                                 low_src.find(".bmd6skl") != std::string::npos);
        if (!is_existing_bmd6) {
            if (!wbmd6_file_exists(resolved_src)) {
                df_diag_add(diags, 0, DF_SEV_ERROR, "WBMD6_SOURCE_NOT_FOUND", src.c_str(), 0,
                            "MD6Doc ingest_rig input_path does not exist.");
                return false;
            }
            recipe.source_path = src;

            std::string md6_decl_rel = "meshes/" + stem + ".md6.decl";
            std::string md6_decl_abs = wbmd6_join_path(mod_dir, md6_decl_rel);
            bool md6_existed_before = wbmd6_file_exists(md6_decl_abs);
            std::vector<uint8_t> md6_prior_bytes;
            if (md6_existed_before) {
                wbmd6_read_file(md6_decl_abs, md6_prior_bytes);
            }

            df_cook_model_req_t req{};
            req.kind = DF_MODEL_SKELETAL_MD6;
            req.input_path = resolved_src.c_str();
            req.output_path = out_mesh_abs.c_str();
            req.skeleton_path = out_skl_abs.c_str();
            req.material_path = recipe.default_material.c_str();
            req.scale = (recipe.import_scale > 0.0f) ? recipe.import_scale : 1.0f;
            req.auto_uv_unwrap_uv1 = 0;

            if (!df_cook_model(&req, diags)) {
                return false;
            }

            /* Restore pre-existing .md6.decl (or remove df_cook_model's unsalted scratch .md6.decl)
             * so wbmd6_emit_md6_pair writes Rule-46 meshes/<stem>.md6mesh non-destructively via CST! */
            if (md6_existed_before) {
                FILE *fp = std::fopen(md6_decl_abs.c_str(), "wb");
                if (fp) {
                    if (!md6_prior_bytes.empty()) std::fwrite(md6_prior_bytes.data(), 1, md6_prior_bytes.size(), fp);
                    std::fclose(fp);
                }
            } else {
                DeleteFileA(md6_decl_abs.c_str());
            }

            /* Record cooked .bmd6model and .bmd6skl into coedit/undo journal */
            std::vector<uint8_t> cooked_b;
            if (wbmd6_read_file(out_skl_abs, cooked_b)) {
                df_coedit_expect_write(bus, out_skl_rel.c_str(), cooked_b.data(), cooked_b.size());
            }
            if (wbmd6_read_file(out_mesh_abs, cooked_b)) {
                df_coedit_expect_write(bus, out_mesh_rel.c_str(), cooked_b.data(), cooked_b.size());
            }

            /* If the DCC scene also carries animation clips, cook primary clip as <actor>_idle.bmd6anim */
            if (params.bool_or("cook_animations", true)) {
                df_scene_t sc{};
                df_scene_load_opts_t sopts{req.scale, recipe.import_z_up ? 1 : 0};
                df_diag_list_t ign{};
                df_diag_list_init(&ign);
                if (df_scene_load(resolved_src.c_str(), &sopts, &sc, &ign) && sc.clip_count > 0) {
                    for (uint32_t ci = 0; ci < sc.clip_count && ci < 8u; ++ci) {
                        std::string cname = wbmd6_sanitize_stem(sc.clips[ci].name);
                        if (cname.empty() || cname == "custom_demon") {
                            cname = (ci == 0) ? "idle" : ("clip_" + std::to_string(ci));
                        }
                        std::string anim_rel = "animations/" + stem + "_" + cname + ".bmd6anim";
                        std::string anim_abs = wbmd6_join_path(mod_dir, anim_rel);
                        df_cook_model_req_t areq{};
                        areq.kind = DF_MODEL_ANIM_MD6;
                        areq.input_path = resolved_src.c_str();
                        areq.output_path = anim_abs.c_str();
                        areq.skeleton_path = out_skl_abs.c_str();
                        areq.scale = req.scale;
                        if (df_cook_model(&areq, &ign)) {
                            std::vector<uint8_t> ab;
                            if (wbmd6_read_file(anim_abs, ab)) {
                                df_coedit_expect_write(bus, anim_rel.c_str(), ab.data(), ab.size());
                            }
                        }
                        break; /* df_cook_model cooks primary clip per file */
                    }
                }
                df_scene_free(&sc);
                df_diag_list_free(&ign);
            }
        }
    }

    if (!wbmd6_load_actor_rig(mod_dir, stem, out_rig, diags)) {
        df_diag_add(diags, 0, DF_SEV_ERROR, "WBMD6_NO_RIG_FOUND", out_skl_rel.c_str(), 0,
                    "Actor has neither cooked .bmd6skl/.bmd6model nor a valid input_path.");
        return false;
    }

    /* Seed default MeshKits (Gore & Melee_Highlight hidden in SnapMap editor preview!) if empty */
    if (recipe.mesh_kits.empty()) {
        MeshKitDef gore_kit;
        gore_kit.name = "Gore";
        gore_kit.hide_in_snapeditor = true;
        MeshKitDef hl_kit;
        hl_kit.name = "Melee_Highlight";
        hl_kit.hide_in_snapeditor = true;
        for (const auto &sm : out_rig.submeshes) {
            if (wbmd6_contains_ci(sm.name, "gore") || wbmd6_contains_ci(sm.name, "gib") || wbmd6_contains_ci(sm.name, "stump")) {
                gore_kit.meshes.push_back(sm.name);
            } else if (wbmd6_contains_ci(sm.name, "highlight") || wbmd6_contains_ci(sm.name, "outline")) {
                hl_kit.meshes.push_back(sm.name);
            }
        }
        recipe.mesh_kits.push_back(std::move(gore_kit));
        recipe.mesh_kits.push_back(std::move(hl_kit));
    }

    wbmd6_emit_md6_pair(bus, mod_dir, salt, recipe, out_rig, nullptr, diags);
    out_stage_json = build_rig_inspect_json(stem, out_rig);
    return true;
}

bool wbmd6_stage_inspect_actor(const char *mod_dir, Md6DocRecipe &recipe,
                               LoadedActorRig &out_rig, JsonVal &out_stage_json, df_diag_list_t *diags)
{
    wbmd6_load_actor_rig(mod_dir, recipe.actor_name, out_rig, diags);
    out_stage_json = build_rig_inspect_json(recipe.actor_name, out_rig);
    out_stage_json.set("recipe", wbmd6_recipe_to_json(recipe));
    return true;
}

/* ---------------- Stage 2: fold_joint_budget & SIMD-24 Padding ---------------- */

bool wbmd6_stage_fold_joint_budget(df_coedit_bus_t *bus, const char *mod_dir, const std::string &salt,
                                   Md6DocRecipe &recipe, const JsonVal &params,
                                   LoadedActorRig &out_rig, JsonVal &out_stage_json, df_diag_list_t *diags)
{
    if (params.get("max_joints")) recipe.max_joints = std::clamp(params.int_or("max_joints", 248), 8, 255);
    if (params.get("fold_leaf_helpers")) recipe.fold_leaf_helpers = params.bool_or("fold_leaf_helpers", true);
    if (params.get("enforce_simd_24")) recipe.enforce_simd_24 = params.bool_or("enforce_simd_24", true);

    std::string stem = recipe.actor_name;
    std::string skl_rel = "meshes/" + stem + ".bmd6skl";
    std::string mesh_rel = "meshes/" + stem + ".bmd6model";
    std::string skl_abs = wbmd6_join_path(mod_dir, skl_rel);
    std::string mesh_abs = wbmd6_join_path(mod_dir, mesh_rel);

    std::vector<uint8_t> skl_raw;
    if (!wbmd6_read_file(skl_abs, skl_raw)) {
        df_diag_add(diags, 3, DF_SEV_ERROR, "WBMD6_FOLD_NO_SKL", skl_rel.c_str(), 0,
                    "Cannot run fold_joint_budget: missing .bmd6skl.");
        return false;
    }
    df_md6skl_parsed_t skl{};
    if (!df_md6skl_parse(skl_raw.data(), skl_raw.size(), &skl, diags)) {
        return false;
    }

    uint32_t orig_nj = skl.num_joints;
    std::vector<bool> keep(orig_nj, true);
    std::vector<int> child_count(orig_nj, 0);
    std::vector<int> depth(orig_nj, 0);
    for (uint32_t j = 0; j < orig_nj; ++j) {
        int p = skl.joints[j].parent;
        if (p >= 0 && static_cast<uint32_t>(p) < orig_nj) {
            child_count[static_cast<size_t>(p)]++;
            depth[j] = depth[static_cast<size_t>(p)] + 1;
        }
    }

    /* Protect sockets & core anatomical chains unless forced over max_joints */
    auto is_protected_socket_joint = [&](const std::string &jname) {
        if (wbmd6_stricmp(jname.c_str(), "origin") == 0) return true;
        for (const auto &sk : recipe.sockets) {
            if (wbmd6_stricmp(sk.joint.c_str(), jname.c_str()) == 0) return true;
        }
        return false;
    };

    uint32_t active_nj = orig_nj;
    int folded_count = 0;

    /* Pass A: Fold leaf helper/twist/nub/end/ik bones when fold_leaf_helpers is true
     * (while keeping >= 24 joints if orig_nj >= 24 so we don't needlessly drop into 8..23). */
    uint32_t helper_floor = (orig_nj >= 24u) ? 24u : 1u;
    if (params.bool_or("aggressive_fold_helpers", false)) helper_floor = 1u;

    if (recipe.fold_leaf_helpers) {
        bool progress = true;
        while (progress && active_nj > helper_floor) {
            progress = false;
            for (int j = static_cast<int>(orig_nj) - 1; j >= 1; --j) {
                if (!keep[static_cast<size_t>(j)] || child_count[static_cast<size_t>(j)] > 0) continue;
                if (is_protected_socket_joint(skl.joints[j].name)) continue;
                if (is_helper_leaf_bone_name(skl.joints[j].name)) {
                    keep[static_cast<size_t>(j)] = false;
                    int p = skl.joints[j].parent;
                    if (p >= 0 && static_cast<uint32_t>(p) < orig_nj) child_count[static_cast<size_t>(p)]--;
                    active_nj--;
                    folded_count++;
                    progress = true;
                    if (active_nj <= helper_floor && active_nj <= static_cast<uint32_t>(recipe.max_joints)) break;
                }
            }
        }
    }

    /* Pass B: Strictly enforce active_nj <= recipe.max_joints (<= 248 skinning / <= 255 engine)
     * by folding deepest remaining leaf bones into their parents. */
    while (active_nj > static_cast<uint32_t>(recipe.max_joints) && active_nj > 1u) {
        int best_j = -1;
        int best_score = -1000000;
        for (uint32_t j = 1; j < orig_nj; ++j) {
            if (!keep[j] || child_count[j] > 0) continue;
            int score = depth[j] * 10;
            if (is_helper_leaf_bone_name(skl.joints[j].name)) score += 500;
            if (is_protected_socket_joint(skl.joints[j].name)) score -= 500;
            if (score > best_score) {
                best_score = score;
                best_j = static_cast<int>(j);
            }
        }
        if (best_j <= 0) break;
        keep[static_cast<size_t>(best_j)] = false;
        int p = skl.joints[best_j].parent;
        if (p >= 0 && static_cast<uint32_t>(p) < orig_nj) child_count[static_cast<size_t>(p)]--;
        active_nj--;
        folded_count++;
    }

    /* Compute world matrices for all original joints so surviving joints preserve exact world bind transforms */
    std::vector<std::array<float, 12>> orig_world(orig_nj);
    for (uint32_t j = 0; j < orig_nj; ++j) {
        float loc[12];
        quat_trs_to_mat3x4(skl.joints[j].local_quat, skl.joints[j].local_scale, skl.joints[j].local_trans, loc);
        int p = skl.joints[j].parent;
        if (p >= 0 && static_cast<uint32_t>(p) < j) {
            mul_mat3x4(orig_world[static_cast<size_t>(p)].data(), loc, orig_world[j].data());
        } else {
            std::memcpy(orig_world[j].data(), loc, sizeof(loc));
        }
    }

    std::vector<RepackJoint> new_joints;
    new_joints.reserve(std::max<uint32_t>(active_nj, 24u));
    std::vector<int> surviving_new_idx(orig_nj, -1);

    for (uint32_t j = 0; j < orig_nj; ++j) {
        if (!keep[j]) continue;
        int cur_p = skl.joints[j].parent;
        while (cur_p >= 0 && static_cast<uint32_t>(cur_p) < orig_nj && !keep[static_cast<size_t>(cur_p)]) {
            cur_p = skl.joints[cur_p].parent;
        }
        int16_t new_parent = (cur_p >= 0) ? static_cast<int16_t>(surviving_new_idx[static_cast<size_t>(cur_p)]) : -1;

        RepackJoint rj;
        rj.name = skl.joints[j].name;
        rj.parent = new_parent;
        rj.torso_weight = skl.torso_weights ? skl.torso_weights[j] : 255u;
        std::memcpy(rj.inv_bind, skl.joints[j].inv_bind, 48u);

        if (cur_p == skl.joints[j].parent) {
            std::memcpy(rj.local_quat, skl.joints[j].local_quat, 16u);
            std::memcpy(rj.local_trans, skl.joints[j].local_trans, 12u);
        } else if (cur_p >= 0) {
            float inv_pw[12], new_loc[12];
            invert_rigid_mat3x4(orig_world[static_cast<size_t>(cur_p)].data(), inv_pw);
            mul_mat3x4(inv_pw, orig_world[j].data(), new_loc);
            mat3x4_to_quat_trans(new_loc, rj.local_quat, rj.local_trans);
        } else {
            mat3x4_to_quat_trans(orig_world[j].data(), rj.local_quat, rj.local_trans);
        }

        surviving_new_idx[j] = static_cast<int>(new_joints.size());
        new_joints.push_back(std::move(rj));
    }

    /* Map every original joint (including folded leaf joints) to its nearest surviving ancestor! */
    std::vector<int> old_to_new(orig_nj, 0);
    for (uint32_t j = 0; j < orig_nj; ++j) {
        if (surviving_new_idx[j] >= 0) {
            old_to_new[j] = surviving_new_idx[j];
        } else {
            int p = skl.joints[j].parent;
            while (p >= 0 && static_cast<uint32_t>(p) < orig_nj && surviving_new_idx[static_cast<size_t>(p)] < 0) {
                p = skl.joints[p].parent;
            }
            old_to_new[j] = (p >= 0) ? surviving_new_idx[static_cast<size_t>(p)] : 0;
        }
    }

    /* Pass C: Enforce DOOM 2016 SIMD-24 invariant (8 < numJoints < 24 -> pad to 24 joints!) */
    int simd_padded = 0;
    if (recipe.enforce_simd_24 && new_joints.size() > 8u && new_joints.size() < 24u) {
        while (new_joints.size() < 24u) {
            RepackJoint pad;
            pad.name = "simd_pad_" + std::to_string(new_joints.size());
            pad.parent = 0;
            pad.torso_weight = 0u;
            new_joints.push_back(std::move(pad));
            simd_padded++;
        }
    }

    df_md6skl_free(&skl);

    bool modified = (folded_count > 0 || simd_padded > 0);
    if (modified) {
        std::vector<int16_t> parents_arr(new_joints.size());
        for (size_t i = 0; i < new_joints.size(); ++i) parents_arr[i] = new_joints[i].parent;
        uint16_t new_crc = crc16_ccitt_parents_be(parents_arr.data(), parents_arr.size());

        std::vector<uint8_t> new_skl_bytes;
        if (!serialize_bmd6skl_binary(new_joints, new_crc, new_skl_bytes)) {
            df_diag_add(diags, 3, DF_SEV_ERROR, "WBMD6_SKL_SERIALIZE_FAIL", skl_rel.c_str(), 0,
                        "Failed to serialize folded/padded .bmd6skl.");
            return false;
        }
        df_md6skl_parsed_t verify_skl{};
        if (!df_md6skl_parse(new_skl_bytes.data(), new_skl_bytes.size(), &verify_skl, diags)) {
            return false;
        }
        uint32_t new_pj = verify_skl.padded_joints;
        df_md6skl_free(&verify_skl);

        if (!wbmd6_write_binary_transactional(bus, mod_dir, skl_rel.c_str(),
                                              new_skl_bytes.data(), new_skl_bytes.size(), diags)) {
            return false;
        }

        /* Remap .bmd6model skin weights & joint_remap table if mesh exists */
        std::vector<uint8_t> mesh_raw;
        if (wbmd6_read_file(mesh_abs, mesh_raw)) {
            df_md6mesh_parsed_t mesh{};
            if (df_md6mesh_parse(mesh_raw.data(), mesh_raw.size(), &mesh, diags)) {
                std::string skel_log = mesh.skeleton_name[0]
                    ? std::string(mesh.skeleton_name)
                    : ("mods/" + salt + "/" + stem + ".bmd6skl");
                std::vector<uint8_t> new_mesh_bytes;
                if (!serialize_bmd6model_remapped(mesh, skel_log, new_pj, old_to_new, new_mesh_bytes)) {
                    df_md6mesh_free(&mesh);
                    df_diag_add(diags, 3, DF_SEV_ERROR, "WBMD6_MESH_REMAP_FAIL", mesh_rel.c_str(), 0,
                                "Failed to remap .bmd6model skin weights after joint folding.");
                    return false;
                }
                df_md6mesh_free(&mesh);

                df_md6mesh_parsed_t verify_mesh{};
                if (!df_md6mesh_parse(new_mesh_bytes.data(), new_mesh_bytes.size(), &verify_mesh, diags)) {
                    return false;
                }
                df_md6mesh_free(&verify_mesh);

                if (!wbmd6_write_binary_transactional(bus, mod_dir, mesh_rel.c_str(),
                                                      new_mesh_bytes.data(), new_mesh_bytes.size(), diags)) {
                    return false;
                }
            }
        }

        /* Also remap any existing socket parent references if a socket pointed at a folded leaf bone */
        for (auto &sk_def : recipe.sockets) {
            bool still_exists = false;
            for (const auto &nj : new_joints) {
                if (wbmd6_stricmp(nj.name.c_str(), sk_def.joint.c_str()) == 0) {
                    still_exists = true;
                    break;
                }
            }
            if (!still_exists && !new_joints.empty()) {
                sk_def.joint = new_joints[0].name;
            }
        }
    }

    recipe.last_folded_joints = folded_count;
    recipe.last_simd_padded_joints = simd_padded;

    wbmd6_load_actor_rig(mod_dir, stem, out_rig, diags);
    out_stage_json = build_rig_inspect_json(stem, out_rig);
    out_stage_json.set("original_joint_count", JsonVal::make_num(orig_nj));
    out_stage_json.set("final_joint_count", JsonVal::make_num(static_cast<double>(out_rig.joints.size())));
    out_stage_json.set("folded_joints", JsonVal::make_num(folded_count));
    out_stage_json.set("simd_padded_joints", JsonVal::make_num(simd_padded));
    out_stage_json.set("max_joints_budget", JsonVal::make_num(recipe.max_joints));
    return true;
}

} /* namespace wbmd6 */
