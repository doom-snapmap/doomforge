/* wb_md6_actors_test.cpp -- End-to-end verification of Phase 3 Lane 2:
 * 9-Stage MD6Doc Skeletal Actor, 20-Sphere Living Gore Wounds + Frontal Headshot X-Ray,
 * Zero-Havok Plain-Text idDeclAF Custom Ragdoll, 2-Actor Glory Kill Sync,
 * 3-Way CST Comment/Hand-Edit Preservation, and 0-error df_audit_mod + df_sim_mod +
 * df_render_sheet (DF_SHEET_ENEMY, --assert).
 * Pure 7-bit ASCII.
 */
#define _CRT_SECURE_NO_WARNINGS
#define NOMINMAX
#define WIN32_LEAN_AND_MEAN
#include <windows.h>

#include "core/df_core.h"
#include "core/ipc/df_coedit_bus.h"
#include "cook/df_cook.h"
#include "cook/model/df_model_ext.h"
#include "audit/df_audit.h"
#include "render/df_render.h"
#include "sim/df_sim.h"
#include "workbenches/df_workbenches.h"

#include <cmath>
#include <cstdint>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <sstream>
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

void remove_tree_ascii(const char *dir)
{
    char pattern[1200];
    WIN32_FIND_DATAA fd;
    std::snprintf(pattern, sizeof(pattern), "%s\\*", dir);
    HANDLE h = FindFirstFileA(pattern, &fd);
    if (h != INVALID_HANDLE_VALUE) {
        do {
            if (std::strcmp(fd.cFileName, ".") == 0 || std::strcmp(fd.cFileName, "..") == 0) continue;
            char child[1200];
            std::snprintf(child, sizeof(child), "%s\\%s", dir, fd.cFileName);
            if (fd.dwFileAttributes & FILE_ATTRIBUTE_DIRECTORY) remove_tree_ascii(child);
            else DeleteFileA(child);
        } while (FindNextFileA(h, &fd));
        FindClose(h);
    }
    RemoveDirectoryA(dir);
}

void ensure_parent_dirs(const char *full_path)
{
    char tmp[1200];
    strncpy_s(tmp, sizeof(tmp), full_path, _TRUNCATE);
    for (char *p = tmp; *p; ++p) {
        if (*p == '/' || *p == '\\') {
            char save = *p;
            *p = '\0';
            if (std::strlen(tmp) > 3) CreateDirectoryA(tmp, NULL);
            *p = save;
        }
    }
}

void write_bytes(const char *base_dir, const char *rel, const void *data, size_t len)
{
    char full[1200];
    std::snprintf(full, sizeof(full), "%s\\%s", base_dir, rel);
    for (char *p = full; *p; ++p) if (*p == '/') *p = '\\';
    ensure_parent_dirs(full);
    FILE *fp = std::fopen(full, "wb");
    if (fp) {
        if (len > 0) std::fwrite(data, 1, len, fp);
        std::fclose(fp);
    }
}

void write_str(const char *base_dir, const char *rel, const std::string &s)
{
    write_bytes(base_dir, rel, s.data(), s.size());
}

std::string read_str(const char *base_dir, const char *rel)
{
    char full[1200];
    std::snprintf(full, sizeof(full), "%s\\%s", base_dir, rel);
    for (char *p = full; *p; ++p) if (*p == '/') *p = '\\';
    FILE *fp = std::fopen(full, "rb");
    if (!fp) return "";
    std::fseek(fp, 0, SEEK_END);
    long sz = std::ftell(fp);
    std::rewind(fp);
    std::string out;
    if (sz > 0) {
        out.resize(static_cast<size_t>(sz));
        std::fread(&out[0], 1, static_cast<size_t>(sz), fp);
    }
    std::fclose(fp);
    return out;
}

void put_be16(uint8_t *p, unsigned v) { p[0] = static_cast<uint8_t>(v >> 8); p[1] = static_cast<uint8_t>(v & 0xFFu); }
void put_le16(uint8_t *p, unsigned v) { p[0] = static_cast<uint8_t>(v & 0xFFu); p[1] = static_cast<uint8_t>(v >> 8); }
void put_be32(uint8_t *p, uint32_t v) {
    p[0] = static_cast<uint8_t>(v >> 24);
    p[1] = static_cast<uint8_t>((v >> 16) & 0xFFu);
    p[2] = static_cast<uint8_t>((v >> 8) & 0xFFu);
    p[3] = static_cast<uint8_t>(v & 0xFFu);
}
void put_le32(uint8_t *p, uint32_t v) {
    p[0] = static_cast<uint8_t>(v & 0xFFu);
    p[1] = static_cast<uint8_t>((v >> 8) & 0xFFu);
    p[2] = static_cast<uint8_t>((v >> 16) & 0xFFu);
    p[3] = static_cast<uint8_t>(v >> 24);
}
void put_bef(uint8_t *p, float f) { uint32_t u = 0; std::memcpy(&u, &f, 4); put_be32(p, u); }

/* Emit opaque 8x8 BC3 (FMT_DXT5 = 11) BIM v7 texture for the demon skin */
void emit_opaque_bc3_bimage(const char *mod_dir, const char *rel)
{
    const uint32_t w = 8, h = 8, payload_sz = 64;
    uint8_t buf[62 + 64];
    std::memset(buf, 0, sizeof(buf));
    put_be32(buf + 4, 0x074D4942u); /* BIM v7 */
    put_be32(buf + 16, w);
    put_be32(buf + 20, h);
    put_be32(buf + 24, 1);
    buf[32] = 11; /* FMT_DXT5 */
    put_be32(buf + 42 + 8, w);
    put_be32(buf + 42 + 12, h);
    put_be32(buf + 42 + 16, payload_sz);
    uint8_t *pix = buf + 62;
    for (int blk = 0; blk < 4; ++blk) {
        uint8_t *b = pix + blk * 16;
        b[0] = 255;
        b[1] = 255;
        put_le16(b + 8, 0xC186u);  /* crimson demon armor tone */
        put_le16(b + 10, 0x78E3u);
    }
    write_bytes(mod_dir, rel, buf, sizeof(buf));
}

/* Emit a valid DOOM 2016 R1 .bmd6anim (MA v0x0226) matching `skl_logical` and `crc` */
void emit_valid_bmd6anim(const char *mod_dir, const char *rel, const char *skl_logical,
                         uint16_t skl_crc, uint16_t num_frames)
{
    uint32_t sl = static_cast<uint32_t>(std::strlen(skl_logical));
    size_t head = 44u + sl;
    uint32_t blob_sz = 256u;
    uint8_t blob[256];
    std::memset(blob, 0, sizeof(blob));
    put_be32(blob + 0x08, blob_sz);
    put_be16(blob + 0x10, num_frames);
    put_be16(blob + 0x12, 30);
    put_be16(blob + 0x14, 1);
    put_be16(blob + 0x16, 0x00C0u);
    put_be16(blob + 0x18, 0x00C0u);
    put_be16(blob + 0x1A, 0x00B8u);
    put_be16(blob + 0x1E, 0x00B8u);
    put_be16(blob + 0x90, 1);
    put_be16(blob + 0x92, skl_crc);
    for (int m = 0; m < 8; ++m) put_be16(blob + 0x94 + static_cast<size_t>(m) * 2u, 0x0022u);
    blob[0x90 + 0x22] = 0u;
    put_be16(blob + 0xC0, 0x000Du);
    put_be16(blob + 0xC2, 0x0010u);
    uint8_t *set0 = blob + 0xD0;
    for (int k = 0; k < 4; ++k) {
        put_be16(set0 + k * 2, 48u);
        put_be16(set0 + 8 + k * 2, 48u);
        put_be16(set0 + 16 + k * 2, 48u);
    }
    put_be16(set0 + 32, 48u);
    put_be16(set0 + 34, 0u);
    put_be16(set0 + 36, num_frames);
    std::memcpy(set0 + 38, "_FRAMESET_", 10u);

    std::vector<uint8_t> out(head + blob_sz, 0u);
    std::memcpy(out.data(), "\x26\x02\x41\x4D", 4u);
    put_le32(out.data() + 12u, sl);
    std::memcpy(out.data() + 16u, skl_logical, sl);
    put_be32(out.data() + head - 4u, blob_sz);
    std::memcpy(out.data() + head, blob, blob_sz);
    write_bytes(mod_dir, rel, out.data(), out.size());
}

/* Emit a valid 260-joint .bmd6skl directly to test >248 skinning budget folding (260 -> 248) */
void emit_260_joint_bmd6skl(const char *mod_dir, const char *rel)
{
    const uint32_t nj = 255u; /* max raw engine joints > 248 skinning budget */
    const uint32_t pj = (nj + 7u) & ~7u; /* 256 */
    const uint32_t base = 64u;
    const uint32_t ptbl = base + pj * 0x28u;
    const uint32_t htbl = ptbl + pj * 2u;
    const uint32_t utbl = htbl + pj * 2u;
    const uint32_t w0_off = utbl;
    const uint32_t w2_off = w0_off + pj;
    const uint32_t users_at = w2_off + pj;
    const uint32_t inv_off = (users_at + 15u) & ~15u;
    const uint32_t blk_size = inv_off + pj * 48u;

    std::vector<uint8_t> blk(blk_size, 0u);
    put_be16(blk.data() + 0, static_cast<uint16_t>(blk_size));
    put_be16(blk.data() + 2, static_cast<uint16_t>(nj));
    put_be16(blk.data() + 4, 0);
    put_be16(blk.data() + 6, 0x1234u);
    put_be16(blk.data() + 8, static_cast<uint16_t>(base));
    put_be16(blk.data() + 10, static_cast<uint16_t>(inv_off));
    put_be16(blk.data() + 12, static_cast<uint16_t>(ptbl));
    put_be16(blk.data() + 14, static_cast<uint16_t>(htbl));
    put_be16(blk.data() + 16, static_cast<uint16_t>(utbl));
    uint16_t jw[8] = {
        static_cast<uint16_t>(w0_off), static_cast<uint16_t>(w2_off), static_cast<uint16_t>(w2_off),
        static_cast<uint16_t>(users_at), static_cast<uint16_t>(users_at), static_cast<uint16_t>(users_at),
        static_cast<uint16_t>(users_at), static_cast<uint16_t>(users_at)
    };
    for (int i = 0; i < 8; ++i) put_be16(blk.data() + 18 + i * 2, jw[i]);
    for (int i = 0; i < 8; ++i) put_be16(blk.data() + 34 + i * 2, static_cast<uint16_t>(users_at));

    for (uint32_t i = 0; i < pj; ++i) {
        put_bef(blk.data() + base + i * 16 + 12, 1.0f);
        put_bef(blk.data() + base + pj * 16 + i * 12 + 0, 1.0f);
        put_bef(blk.data() + base + pj * 16 + i * 12 + 4, 1.0f);
        put_bef(blk.data() + base + pj * 16 + i * 12 + 8, 1.0f);
        if (i < nj) put_bef(blk.data() + base + pj * 28 + i * 12 + 2, static_cast<float>(i) * 0.5f);
        int16_t par = (i == 0 || i >= nj) ? -1 : (i < 40 ? static_cast<int16_t>(i - 1) : 39);
        put_be16(blk.data() + ptbl + i * 2, static_cast<uint16_t>(par));
        put_be16(blk.data() + htbl + i * 2, 0xFFFFu);
        blk[w0_off + i] = (i < nj) ? 255u : 0u;
        blk[w2_off + i] = (i < nj) ? 255u : 0u;
        put_bef(blk.data() + inv_off + i * 48 + 0,  1.0f);
        put_bef(blk.data() + inv_off + i * 48 + 20, 1.0f);
        put_bef(blk.data() + inv_off + i * 48 + 40, 1.0f);
    }

    std::vector<uint8_t> out;
    out.insert(out.end(), {'\x0E', '\x02', '\x53', '\x4D'});
    uint8_t hdr8[8];
    put_be32(hdr8, 0x5244B420u);
    put_be32(hdr8 + 4, blk_size);
    out.insert(out.end(), hdr8, hdr8 + 8);
    out.insert(out.end(), blk.begin(), blk.end());
    for (uint32_t i = 0; i < pj; ++i) {
        std::string nm;
        if (i == 0) nm = "origin";
        else if (i < 240) nm = "spine_chain_" + std::to_string(i);
        else if (i < nj) nm = "cloth_twist_leaf_" + std::to_string(i);
        uint8_t sl4[4];
        put_le32(sl4, static_cast<uint32_t>(nm.size()));
        out.insert(out.end(), sl4, sl4 + 4);
        out.insert(out.end(), nm.begin(), nm.end());
    }
    out.insert(out.end(), {'\x0E', '\x02', '\x53', '\x4D'});
    write_bytes(mod_dir, rel, out.data(), out.size());
}

/* Synthesize a clean multi-bone demon .glb (GLB v2 binary container) with:
 * - 13 skeleton joints (pelvis, spine_01, chest, head, arm_l rotated 41 deg, elbow_l,
 *   arm_l_twist_leaf, arm_r rotated -41 deg, elbow_r, arm_r_helper_end, thigh_l, thigh_r, jaw)
 *   Note: df_cook_model auto-inserts "origin" root -> 14 joints (8 < 14 < 24), and folding the
 *   2 leaf twist/helper bones yields 12 active joints -> padded cleanly to 24 SIMD joints!
 * - Skinned 24-vertex upright demon torso+head prism [-18..18, 0..76, -14..14] in Y-up glTF
 *   (which df_scene_load converts to Z-up [-18..18, -14..14, 0..76]!).
 */
void emit_synthetic_demon_glb(const char *mod_dir, const char *rel)
{
    struct Vtx {
        float pos[3];
        float nrm[3];
        float uv[2];
        uint16_t j[4];
        float w[4];
    };

    /* Upright demon box in glTF Y-up space: X in [-18, 18], Y (up) in [0, 76], Z (forward) in [-14, 14] */
    const float x0 = -18.0f, x1 = 18.0f;
    const float y0 = 0.0f,   y1 = 76.0f;
    const float z0 = -14.0f, z1 = 14.0f;

    struct FaceDef {
        float n[3];
        float c[4][3];
    };
    const FaceDef faces[6] = {
        {{ 0, 0, 1}, {{x0,y0,z1}, {x1,y0,z1}, {x1,y1,z1}, {x0,y1,z1}}},
        {{ 0, 0,-1}, {{x1,y0,z0}, {x0,y0,z0}, {x0,y1,z0}, {x1,y1,z0}}},
        {{ 1, 0, 0}, {{x1,y0,z1}, {x1,y0,z0}, {x1,y1,z0}, {x1,y1,z1}}},
        {{-1, 0, 0}, {{x0,y0,z0}, {x0,y0,z1}, {x0,y1,z1}, {x0,y1,z0}}},
        {{ 0, 1, 0}, {{x0,y1,z1}, {x1,y1,z1}, {x1,y1,z0}, {x0,y1,z0}}},
        {{ 0,-1, 0}, {{x0,y0,z0}, {x1,y0,z0}, {x1,y0,z1}, {x0,y0,z1}}}
    };

    std::vector<Vtx> verts;
    std::vector<uint16_t> indices;
    for (int f = 0; f < 6; ++f) {
        uint16_t base = static_cast<uint16_t>(verts.size());
        const float uvs[4][2] = {{0.1f,0.1f}, {0.9f,0.1f}, {0.9f,0.9f}, {0.1f,0.9f}};
        for (int k = 0; k < 4; ++k) {
            Vtx v{};
            std::memcpy(v.pos, faces[f].c[k], 12);
            std::memcpy(v.nrm, faces[f].n, 12);
            v.uv[0] = uvs[k][0];
            v.uv[1] = uvs[k][1];
            /* Skin bottom vertices to pelvis (joint 0) and top vertices to chest/head (joints 2, 3) */
            if (v.pos[1] > 40.0f) {
                v.j[0] = 2; v.j[1] = 3; v.j[2] = 6; v.j[3] = 0;
                v.w[0] = 0.65f; v.w[1] = 0.25f; v.w[2] = 0.10f; v.w[3] = 0.0f;
            } else {
                v.j[0] = 0; v.j[1] = 1; v.j[2] = 0; v.j[3] = 0;
                v.w[0] = 0.75f; v.w[1] = 0.25f; v.w[2] = 0.0f; v.w[3] = 0.0f;
            }
            verts.push_back(v);
        }
        indices.push_back(base + 0); indices.push_back(base + 1); indices.push_back(base + 2);
        indices.push_back(base + 0); indices.push_back(base + 2); indices.push_back(base + 3);
    }

    /* 13 inverse bind matrices (column-major 4x4 floats for glTF) */
    const int num_skin_joints = 13;
    std::vector<float> ibms(num_skin_joints * 16, 0.0f);
    for (int j = 0; j < num_skin_joints; ++j) {
        ibms[j * 16 + 0]  = 1.0f;
        ibms[j * 16 + 5]  = 1.0f;
        ibms[j * 16 + 10] = 1.0f;
        ibms[j * 16 + 15] = 1.0f;
    }

    /* Pack binary buffer sections (4-byte aligned) */
    std::vector<uint8_t> bin;
    auto append_aligned = [&](const void *ptr, size_t sz) -> std::pair<size_t, size_t> {
        while (bin.size() % 4u != 0u) bin.push_back(0u);
        size_t off = bin.size();
        const uint8_t *b = static_cast<const uint8_t *>(ptr);
        bin.insert(bin.end(), b, b + sz);
        return {off, sz};
    };

    std::vector<float> pos_buf, nrm_buf, uv_buf, wgt_buf;
    std::vector<uint16_t> jnt_buf;
    for (const auto &v : verts) {
        pos_buf.insert(pos_buf.end(), {v.pos[0], v.pos[1], v.pos[2]});
        nrm_buf.insert(nrm_buf.end(), {v.nrm[0], v.nrm[1], v.nrm[2]});
        uv_buf.insert(uv_buf.end(),   {v.uv[0],  v.uv[1]});
        jnt_buf.insert(jnt_buf.end(), {v.j[0], v.j[1], v.j[2], v.j[3]});
        wgt_buf.insert(wgt_buf.end(), {v.w[0], v.w[1], v.w[2], v.w[3]});
    }

    auto bv_pos = append_aligned(pos_buf.data(), pos_buf.size() * 4u);
    auto bv_nrm = append_aligned(nrm_buf.data(), nrm_buf.size() * 4u);
    auto bv_uv  = append_aligned(uv_buf.data(),  uv_buf.size()  * 4u);
    auto bv_jnt = append_aligned(jnt_buf.data(), jnt_buf.size() * 2u);
    auto bv_wgt = append_aligned(wgt_buf.data(), wgt_buf.size() * 4u);
    auto bv_idx = append_aligned(indices.data(), indices.size() * 2u);
    auto bv_ibm = append_aligned(ibms.data(),    ibms.size()    * 4u);
    while (bin.size() % 4u != 0u) bin.push_back(0u);

    /* 41-degree rotation quaternion around Z: sin(20.5 deg) = 0.350207, cos(20.5 deg) = 0.936672 */
    std::ostringstream js;
    js << "{"
       << "\"asset\":{\"version\":\"2.0\"},"
       << "\"scene\":0,"
       << "\"scenes\":[{\"nodes\":[0,14]}],"
       << "\"nodes\":["
       /* 0 */  << "{\"name\":\"pelvis\",\"translation\":[0,34,0],\"children\":[1,10,11]},"
       /* 1 */  << "{\"name\":\"spine_01\",\"translation\":[0,10,0],\"children\":[2]},"
       /* 2 */  << "{\"name\":\"chest\",\"translation\":[0,12,0],\"children\":[3,4,7]},"
       /* 3 */  << "{\"name\":\"head\",\"translation\":[0,14,1],\"children\":[12]},"
       /* 4 */  << "{\"name\":\"arm_l\",\"translation\":[-14,2,0],\"rotation\":[0,0,0.350207,0.936672],\"children\":[5]},"
       /* 5 */  << "{\"name\":\"elbow_l\",\"translation\":[-10,0,0],\"rotation\":[0,0,0.258819,0.965926],\"children\":[6]},"
       /* 6 */  << "{\"name\":\"arm_l_twist_leaf\",\"translation\":[-4,0,0]},"
       /* 7 */  << "{\"name\":\"arm_r\",\"translation\":[14,2,0],\"rotation\":[0,0,-0.350207,0.936672],\"children\":[8]},"
       /* 8 */  << "{\"name\":\"elbow_r\",\"translation\":[10,0,0],\"children\":[9]},"
       /* 9 */  << "{\"name\":\"arm_r_helper_end\",\"translation\":[4,0,0]},"
       /* 10 */ << "{\"name\":\"thigh_l\",\"translation\":[-8,-16,0]},"
       /* 11 */ << "{\"name\":\"thigh_r\",\"translation\":[8,-16,0]},"
       /* 12 */ << "{\"name\":\"jaw\",\"translation\":[0,-3,3]},"
       /* 13 */ << "{\"name\":\"unused_root_pad\"},"
       /* 14 */ << "{\"name\":\"demon_mesh_node\",\"mesh\":0,\"skin\":0}"
       << "],"
       << "\"skins\":[{\"joints\":[0,1,2,3,4,5,6,7,8,9,10,11,12],\"inverseBindMatrices\":6,\"skeleton\":0}],"
       << "\"meshes\":[{\"name\":\"cyber_bruiser_body\",\"primitives\":[{"
       << "\"attributes\":{\"POSITION\":0,\"NORMAL\":1,\"TEXCOORD_0\":2,\"JOINTS_0\":3,\"WEIGHTS_0\":4},"
       << "\"indices\":5}]}],"
       << "\"buffers\":[{\"byteLength\":" << bin.size() << "}],"
       << "\"bufferViews\":["
       << "{\"buffer\":0,\"byteOffset\":" << bv_pos.first << ",\"byteLength\":" << bv_pos.second << "},"
       << "{\"buffer\":0,\"byteOffset\":" << bv_nrm.first << ",\"byteLength\":" << bv_nrm.second << "},"
       << "{\"buffer\":0,\"byteOffset\":" << bv_uv.first  << ",\"byteLength\":" << bv_uv.second  << "},"
       << "{\"buffer\":0,\"byteOffset\":" << bv_jnt.first << ",\"byteLength\":" << bv_jnt.second << "},"
       << "{\"buffer\":0,\"byteOffset\":" << bv_wgt.first << ",\"byteLength\":" << bv_wgt.second << "},"
       << "{\"buffer\":0,\"byteOffset\":" << bv_idx.first << ",\"byteLength\":" << bv_idx.second << "},"
       << "{\"buffer\":0,\"byteOffset\":" << bv_ibm.first << ",\"byteLength\":" << bv_ibm.second << "}"
       << "],"
       << "\"accessors\":["
       << "{\"bufferView\":0,\"componentType\":5126,\"count\":" << verts.size() << ",\"type\":\"VEC3\","
       << "\"min\":[-18,0,-14],\"max\":[18,76,14]},"
       << "{\"bufferView\":1,\"componentType\":5126,\"count\":" << verts.size() << ",\"type\":\"VEC3\"},"
       << "{\"bufferView\":2,\"componentType\":5126,\"count\":" << verts.size() << ",\"type\":\"VEC2\"},"
       << "{\"bufferView\":3,\"componentType\":5123,\"count\":" << verts.size() << ",\"type\":\"VEC4\"},"
       << "{\"bufferView\":4,\"componentType\":5126,\"count\":" << verts.size() << ",\"type\":\"VEC4\"},"
       << "{\"bufferView\":5,\"componentType\":5123,\"count\":" << indices.size() << ",\"type\":\"SCALAR\"},"
       << "{\"bufferView\":6,\"componentType\":5126,\"count\":" << num_skin_joints << ",\"type\":\"MAT4\"}"
       << "]}";

    std::string json_str = js.str();
    while (json_str.size() % 4u != 0u) json_str.push_back(' ');

    uint32_t total_len = 12u + 8u + static_cast<uint32_t>(json_str.size()) + 8u + static_cast<uint32_t>(bin.size());
    std::vector<uint8_t> glb(total_len);
    put_le32(glb.data() + 0,  0x46546C67u); /* "glTF" */
    put_le32(glb.data() + 4,  2u);
    put_le32(glb.data() + 8,  total_len);
    put_le32(glb.data() + 12, static_cast<uint32_t>(json_str.size()));
    put_le32(glb.data() + 16, 0x4E4F534Au); /* "JSON" */
    std::memcpy(glb.data() + 20, json_str.data(), json_str.size());
    size_t bin_hdr = 20u + json_str.size();
    put_le32(glb.data() + bin_hdr + 0, static_cast<uint32_t>(bin.size()));
    put_le32(glb.data() + bin_hdr + 4, 0x004E4942u); /* "BIN\0" */
    std::memcpy(glb.data() + bin_hdr + 8, bin.data(), bin.size());

    write_bytes(mod_dir, rel, glb.data(), glb.size());
}

std::string call_wb(df_core_ctx_t *core, df_coedit_bus_t *bus, const char *mod_dir,
                    const char *wb_id, const char *action, const std::string &params_json,
                    int *out_rc, df_diag_list_t *diags)
{
    char *res = nullptr;
    int rc = df_wb_dispatch(core, bus, mod_dir, wb_id, action, params_json.c_str(), &res, diags);
    if (out_rc) *out_rc = rc;
    std::string s = res ? std::string(res) : "";
    std::free(res);
    return s;
}

} /* namespace */

int main(void)
{
    char tmp_base[MAX_PATH];
    char work_root[MAX_PATH + 64];
    char mod_dir[MAX_PATH + 96];
    GetTempPathA(static_cast<DWORD>(sizeof(tmp_base)), tmp_base);
    std::snprintf(work_root, sizeof(work_root), "%sdf_wb_md6_test_%lu",
                  tmp_base, static_cast<unsigned long>(GetCurrentProcessId()));
    std::snprintf(mod_dir, sizeof(mod_dir), "%s\\demon_mod", work_root);
    remove_tree_ascii(work_root);

    df_core_ctx_t core{};
    df_diag_list_t diags{};
    df_diag_list_init(&diags);
    CHECK(df_core_init(&core, NULL, NULL, &diags) == 1, "df_core_init succeeded");
    df_diag_list_free(&diags);

    /* Initialize Rule-46 mod.json + .studio workspace + skin material/texture */
    const char *salt = "md6act01";
    write_str(mod_dir, "mod.json",
              "{\n"
              "  \"name\": \"Cyber Bruiser MD6Doc Verification Mod\",\n"
              "  \"author\": \"Doomforge\",\n"
              "  \"version\": \"1.0.0\",\n"
              "  \"snapmap-plus\": { \"format\": 2, \"salt\": \"md6act01\" }\n"
              "}\n");
    emit_opaque_bc3_bimage(mod_dir, "images/cyber_bruiser_albedo.bimage");
    write_str(mod_dir, "materials/cyber_bruiser_skin.decl",
              "{\n"
              "\ttype layered\n"
              "\tlayer1 \"mods/md6act01/cyber_bruiser_albedo.tga\"\n"
              "}\n");

    /* Synthesize multi-bone demon .glb in .studio/sources/ (excluded from mod bundle, tracked by recipe) */
    emit_synthetic_demon_glb(mod_dir, ".studio/sources/cyber_bruiser.glb");

    /* ----------------------------------------------------------------------
     * STAGE 1: ingest_rig & inspect_actor (via both "md6" and "actors" IDs)
     * ---------------------------------------------------------------------- */
    df_diag_list_init(&diags);
    int rc = 0;
    std::string r1 = call_wb(&core, nullptr, mod_dir, "md6", "ingest_rig",
                             "{\"actor_name\":\"cyber_bruiser\","
                             "\"input_path\":\".studio/sources/cyber_bruiser.glb\","
                             "\"material_path\":\"mods/md6act01/cyber_bruiser_skin\"}",
                             &rc, &diags);
    CHECK(rc == 1, "Stage 1 ingest_rig succeeded");
    CHECK(r1.find("\"has_skeleton\":true") != std::string::npos, "Stage 1 cooked .bmd6skl");
    CHECK(r1.find("\"has_mesh\":true") != std::string::npos, "Stage 1 cooked .bmd6model");
    CHECK(r1.find("\"arm_l_twist_leaf\"") != std::string::npos, "Stage 1 ingested leaf twist helper bone");
    df_diag_list_free(&diags);

    /* ----------------------------------------------------------------------
     * STAGE 2: fold_joint_budget (leaf twist/helper folding + SIMD-24 pad + >248 cap)
     * ---------------------------------------------------------------------- */
    df_diag_list_init(&diags);
    std::string r2 = call_wb(&core, nullptr, mod_dir, "actors", "fold_joint_budget",
                             "{\"actor_name\":\"cyber_bruiser\","
                             "\"max_joints\":248,"
                             "\"fold_leaf_helpers\":true,"
                             "\"aggressive_fold_helpers\":true,"
                             "\"enforce_simd_24\":true}",
                             &rc, &diags);
    CHECK(rc == 1, "Stage 2 fold_joint_budget succeeded");
    CHECK(r2.find("\"folded_joints\":2") != std::string::npos,
          "Stage 2 folded arm_l_twist_leaf and arm_r_helper_end into parent bones");
    CHECK(r2.find("\"final_joint_count\":24") != std::string::npos,
          "Stage 2 enforced 8 < numJoints < 24 -> 24 SIMD joint padding");
    CHECK(r2.find("\"simd_24_safe\":true") != std::string::npos, "Stage 2 rig is SIMD-24 safe");
    df_diag_list_free(&diags);

    /* Also verify >248 skinning budget folding (255 joints -> <= 248 joints) in isolated sub-workspace */
    {
        char over_dir[MAX_PATH + 120];
        std::snprintf(over_dir, sizeof(over_dir), "%s\\over248_mod", work_root);
        emit_260_joint_bmd6skl(over_dir, "meshes/hydra_titan.bmd6skl");
        df_diag_list_init(&diags);
        std::string ro = call_wb(&core, nullptr, over_dir, "md6", "fold_joint_budget",
                                 "{\"actor_name\":\"hydra_titan\",\"max_joints\":248}",
                                 &rc, &diags);
        CHECK(rc == 1, "Stage 2 >248 joint rig folded cleanly");
        CHECK(ro.find("\"within_skinning_248\":true") != std::string::npos,
              "Stage 2 folded 255-joint rig down to <= 248 skinning budget");
        df_diag_list_free(&diags);
    }

    /* Read cooked cyber_bruiser.bmd6skl CRC and emit a 20-frame .bmd6anim clip */
    uint16_t skl_crc = 0;
    {
        std::string skl_bytes = read_str(mod_dir, "meshes/cyber_bruiser.bmd6skl");
        df_md6skl_parsed_t pskl{};
        df_diag_list_init(&diags);
        CHECK(df_md6skl_parse(reinterpret_cast<const uint8_t *>(skl_bytes.data()), skl_bytes.size(), &pskl, &diags) == 1,
              "Folded & SIMD-24 padded .bmd6skl parses cleanly");
        CHECK(pskl.num_joints == 24u, "Parsed .bmd6skl has exact 24 joints");
        skl_crc = pskl.crc;
        df_md6skl_free(&pskl);
        df_diag_list_free(&diags);
    }
    emit_valid_bmd6anim(mod_dir, "animations/cyber_bruiser_idle.bmd6anim",
                        "mods/md6act01/cyber_bruiser.bmd6skl", skl_crc, 20);

    /* ----------------------------------------------------------------------
     * STAGE 3: set_sockets (+ *_snapeditor.md6 auto-mirror & (null) parent repair)
     * ---------------------------------------------------------------------- */
    df_diag_list_init(&diags);
    std::string r3 = call_wb(&core, nullptr, mod_dir, "md6", "set_sockets",
                             "{\"actor_name\":\"cyber_bruiser\","
                             "\"mirror_snapeditor\":true,"
                             "\"emit_eye_fx_decl\":true,"
                             "\"eye_fx_socket\":\"tag_fx_eyes\","
                             "\"sockets\":["
                             "  {\"name\":\"tag_fx_eyes\",\"joint\":\"head\",\"origin\":[3.5,0.0,2.0],\"angles\":[0,0,0]},"
                             "  {\"name\":\"tag_chest_core\",\"joint\":\"chest\",\"origin\":[4.0,0.0,1.0],\"angles\":[0,0,0]},"
                             "  {\"name\":\"tag_weapon_r\",\"joint\":\"(null)\",\"origin\":[0.0,0.0,0.0],\"angles\":[0,0,0]}"
                             "]}",
                             &rc, &diags);
    CHECK(rc == 1, "Stage 3 set_sockets succeeded");
    CHECK(r3.find("\"mirrored_to_snapeditor\":true") != std::string::npos, "Stage 3 mirrored sockets flag true");
    CHECK(r3.find("\"repaired_parent_joints\":1") != std::string::npos, "Stage 3 repaired '(null)' socket parent");

    std::string play_md6 = read_str(mod_dir, "meshes/cyber_bruiser.md6.decl");
    std::string snap_md6 = read_str(mod_dir, "meshes/cyber_bruiser_snapeditor.md6.decl");
    CHECK(play_md6.find("tag \"tag_fx_eyes\"") != std::string::npos &&
          snap_md6.find("tag \"tag_fx_eyes\"") != std::string::npos,
          "tag_fx_eyes mirrored identically onto gameplay .md6 and *_snapeditor.md6");
    CHECK(play_md6.find("tag \"tag_chest_core\"") != std::string::npos &&
          snap_md6.find("tag \"tag_chest_core\"") != std::string::npos,
          "tag_chest_core mirrored onto *_snapeditor.md6");
    CHECK(play_md6.find("(null)") == std::string::npos && snap_md6.find("(null)") == std::string::npos,
          "Zero '(null)' socket parents in gameplay or snapeditor md6Def");
    CHECK(snap_md6.find("meshKit \"Gore\"") != std::string::npos &&
          snap_md6.find("hidden 1") != std::string::npos,
          "*_snapeditor.md6 hides Gore/Melee_Highlight meshKits in SnapMap editor preview");
    df_diag_list_free(&diags);

    /* ----------------------------------------------------------------------
     * STAGE 4: 20-Sphere Gore Wounds (usewoundclip 0) + Frontal Headshot X-Ray
     * ---------------------------------------------------------------------- */
    /* 4a. Default 20-sphere wound authoring + SURFTYPE_FIRE sanitization */
    df_diag_list_init(&diags);
    std::string r4a = call_wb(&core, nullptr, mod_dir, "md6", "author_wounds",
                              "{\"actor_name\":\"cyber_bruiser\",\"use_wound_clip\":0}",
                              &rc, &diags);
    CHECK(rc == 1, "Stage 4 author_wounds (20-sphere default) succeeded");
    CHECK(r4a.find("\"sphere_count\":20") != std::string::npos, "Stage 4 authored all 20 wound3PosA..T spheres");
    CHECK(r4a.find("\"ellipsoid_count\":3") != std::string::npos, "Stage 4 authored all 3 wound ellipsoids");

    std::string wcap_mat = read_str(mod_dir, "materials/cyber_bruiser_wound_cap.decl");
    std::string ggraph   = read_str(mod_dir, "decls/goregraph/cyber_bruiser.decl");
    CHECK(wcap_mat.find("usewoundclip 0") != std::string::npos &&
          wcap_mat.find("prezdrawwound") != std::string::npos,
          "Wound cap material enforces F-803 safe usewoundclip 0 + prezdrawwound");
    CHECK(ggraph.find("wound3PosA") != std::string::npos &&
          ggraph.find("wound3PosI") != std::string::npos &&
          ggraph.find("wound3PosT") != std::string::npos,
          "goreGraph binds all 20 hardware wound3PosA..T parms including special I,J,S,T");
    df_diag_list_free(&diags);

    /* 4b. Inject oversized Bruiser-style chest collider blocking frontal headshots + bogus SURFTYPE_FIRE! */
    df_diag_list_init(&diags);
    std::string r4_occ = call_wb(
        &core, nullptr, mod_dir, "md6", "check_headshot_occlusion",
        "{\"actor_name\":\"cyber_bruiser\","
        "\"auto_tune\":false,"
        "\"hit_groups\":["
        "  {\"name\":\"head\",\"joint\":\"head\",\"radius\":7.0,\"offset\":[0,0,0],\"damage_scale\":2.0,\"is_head_weakpoint\":true,\"surface_type\":\"SURFTYPE_FLESH\"},"
        "  {\"name\":\"chest\",\"joint\":\"chest\",\"radius\":32.0,\"offset\":[12.0,0.0,14.0],\"damage_scale\":1.0,\"is_head_weakpoint\":false,\"surface_type\":\"SURFTYPE_FIRE\"}"
        "]}",
        &rc, &diags);
    CHECK(rc == 1, "Stage 4 check_headshot_occlusion executed");
    CHECK(r4_occ.find("\"passed\":false") != std::string::npos,
          "Frontal Headshot X-Ray caught oversized chest sphere occluding head weakpoint");
    CHECK(r4_occ.find("\"worst_occluder\":\"chest\"") != std::string::npos,
          "Frontal Headshot X-Ray identified 'chest' as the occluding collider");

    std::string edmg_txt = read_str(mod_dir, "decls/entitydamage/cyber_bruiser.decl");
    CHECK(edmg_txt.find("SURFTYPE_FIRE") == std::string::npos &&
          edmg_txt.find("SURFTYPE_FLESH") != std::string::npos,
          "Sanitized bogus SURFTYPE_FIRE hit group to SURFTYPE_FLESH (zero gasline pyres)");
    df_diag_list_free(&diags);

    /* 4c. Auto-tune oversized chest collider and assert 0% frontal headshot occlusion! */
    df_diag_list_init(&diags);
    std::string r4_tuned = call_wb(&core, nullptr, mod_dir, "md6", "check_headshot_occlusion",
                                   "{\"actor_name\":\"cyber_bruiser\",\"auto_tune\":true}",
                                   &rc, &diags);
    CHECK(rc == 1, "Stage 4 check_headshot_occlusion auto_tune succeeded");
    CHECK(r4_tuned.find("\"passed\":true") != std::string::npos &&
          r4_tuned.find("\"auto_tuned\":true") != std::string::npos &&
          r4_tuned.find("\"center_ray_occluded\":false") != std::string::npos,
          "Frontal Headshot X-Ray passed with 0% center occlusion after auto_tune");
    df_diag_list_free(&diags);

    /* ----------------------------------------------------------------------
     * STAGE 5: Zero-Havok Plain-Text idDeclAF Custom Ragdoll (F-801, F-802, F-804)
     * ---------------------------------------------------------------------- */
    df_diag_list_init(&diags);
    std::string r5 = call_wb(
        &core, nullptr, mod_dir, "md6", "build_ragdoll_af",
        "{\"actor_name\":\"cyber_bruiser\","
        "\"total_mass\":240,"
        "\"bodies\":["
        "  {\"name\":\"origin\",\"joint\":\"pelvis\",\"shape\":\"box\",\"size\":[16,14,16],\"mod\":\"both\"},"
        "  {\"name\":\"world\",\"joint\":\"chest\",\"shape\":\"box\",\"size\":[18,14,18],\"mod\":\"orientation\"},"
        "  {\"name\":\"body_arm_l\",\"joint\":\"arm_l\",\"shape\":\"cylinder\",\"size\":[7,7,12],\"mod\":\"orientation\"},"
        "  {\"name\":\"body_elbow_l\",\"joint\":\"elbow_l\",\"shape\":\"cylinder\",\"size\":[6,6,10],\"mod\":\"orientation\"},"
        "  {\"name\":\"body_head\",\"joint\":\"head\",\"shape\":\"dodecahedron\",\"size\":[10,10,10],\"mod\":\"orientation\"}"
        "],"
        "\"constraints\":["
        "  {\"name\":\"spine_hinge\",\"kind\":\"hinge\",\"body1\":\"world\",\"body2\":\"origin\",\"axis\":[0,1,0]},"
        "  {\"name\":\"arm_l_hinge\",\"kind\":\"hinge\",\"body1\":\"body_arm_l\",\"body2\":\"world\",\"axis\":[1,0,0]},"
        "  {\"name\":\"elbow_l_hinge\",\"kind\":\"hinge\",\"body1\":\"body_elbow_l\",\"body2\":\"body_arm_l\","
        "   \"axis\":[1,0,0],\"anchor_pos\":[120,0,60]},"
        "  {\"name\":\"neck_ball\",\"kind\":\"ballAndSocketJoint\",\"body1\":\"body_head\",\"body2\":\"world\"}"
        "],"
        "\"attachments\":["
        "  {\"name\":\"shoulder_cannon\",\"joint\":\"chest\",\"def_name\":\"prop_cannon\","
        "   \"spawn_on_death_only\":false,\"start_bound_to_anim_master\":false}"
        "]}",
        &rc, &diags);
    CHECK(rc == 1, "Stage 5 build_ragdoll_af succeeded");
    CHECK(r5.find("\"renamed_forbidden_bodies\":2") != std::string::npos,
          "Stage 5 renamed forbidden 'origin' and 'world' idDeclAF body names");
    CHECK(r5.find("\"realigned_hinges\":") != std::string::npos &&
          r5.find("\"realigned_hinges\":0") == std::string::npos,
          "Stage 5 realigned misaligned 41-deg arm/elbow hinge axes to child bone local Y");
    CHECK(r5.find("\"clamped_anchors\":1") != std::string::npos,
          "Stage 5 clamped >25.1u elbow anchor distance to <= 24.0u");
    CHECK(r5.find("\"gated_attachments\":1") != std::string::npos,
          "Stage 5 enforced idAFAttachmentDef spawn gating (F-804)");

    std::string af_decl = read_str(mod_dir, "decls/articulatedfigure/cyber_bruiser.decl");
    CHECK(af_decl.find("body \"origin\"") == std::string::npos &&
          af_decl.find("body \"world\"") == std::string::npos,
          "Zero forbidden 'origin'/'world' body names in decls/articulatedfigure/cyber_bruiser.decl");
    CHECK(af_decl.find("doOverrideJointMods") == std::string::npos,
          "Zero Eternal-only doOverrideJointMods tokens in DOOM 2016 idDeclAF");
    df_diag_list_free(&diags);

    /* ----------------------------------------------------------------------
     * STAGE 6: fit_editor_bounds (tight rest-pose vertex AABB + preview SFX)
     * ---------------------------------------------------------------------- */
    df_diag_list_init(&diags);
    std::string r6 = call_wb(&core, nullptr, mod_dir, "md6", "fit_editor_bounds",
                             "{\"actor_name\":\"cyber_bruiser\","
                             "\"display_name\":\"Cyber Bruiser\","
                             "\"padding\":0.5,"
                             "\"preview_sfx\":\"play_tweety_bird_digital\"}",
                             &rc, &diags);
    CHECK(rc == 1, "Stage 6 fit_editor_bounds succeeded");
    CHECK(r6.find("\"preview_sfx\":\"play_hellknight_alert\"") != std::string::npos,
          "Stage 6 sanitized Tweety dizzy SFX to genuine demon preview SFX");
    std::string ent_decl = read_str(mod_dir, "entities/cyber_bruiser.decl");
    CHECK(ent_decl.find("editorBounds") != std::string::npos &&
          ent_decl.find("-18.500") != std::string::npos &&
          ent_decl.find("76.500") != std::string::npos,
          "Stage 6 wrote tight rest-pose vertex AABB editorBounds [-18.5..18.5, -14.5..14.5, -0.5..76.5]");
    df_diag_list_free(&diags);

    /* ----------------------------------------------------------------------
     * STAGE 7, 8, 9: AnimWeb Stagger Policy, 2-Actor Glory Kill & Frame Clamping
     * ---------------------------------------------------------------------- */
    /* Stage 9 first with out-of-bounds frame 19 & 25 on 20-frame clip + Eternal dizzy star event */
    df_diag_list_init(&diags);
    std::string r9 = call_wb(
        &core, nullptr, mod_dir, "md6", "author_anim_events",
        "{\"actor_name\":\"cyber_bruiser\","
        "\"events\":["
        "  {\"anim_alias\":\"idle\",\"frame\":5,\"command\":\"ae_sound\",\"arg\":\"play_hellknight_step\"},"
        "  {\"anim_alias\":\"idle\",\"frame\":19,\"command\":\"ae_meleeAttack\",\"arg\":\"claw_swipe\"},"
        "  {\"anim_alias\":\"idle\",\"frame\":25,\"command\":\"ae_sound\",\"arg\":\"play_hellknight_roar\"},"
        "  {\"anim_alias\":\"idle\",\"frame\":4,\"command\":\"ae_fx\",\"arg\":\"FX_VEH_START_BOOST3\"}"
        "]}",
        &rc, &diags);
    CHECK(rc == 1, "Stage 9 author_anim_events succeeded");
    CHECK(r9.find("\"clamped_event_count\":2") != std::string::npos,
          "Stage 9 clamped frame 19 and frame 25 to frame 18 (< numFrames - 1 == 19)");
    CHECK(r9.find("FX_VEH_START_BOOST3") == std::string::npos,
          "Stage 9 stripped Eternal FX_VEH_START_BOOST3 dizzy stars from gunfire/idle clip");
    df_diag_list_free(&diags);

    /* Stage 7 AnimWeb */
    df_diag_list_init(&diags);
    std::string r7 = call_wb(&core, nullptr, mod_dir, "md6", "build_animweb",
                             "{\"actor_name\":\"cyber_bruiser\","
                             "\"pain_policy\":\"PAIN_STAGGER_VULNERABLE\","
                             "\"strip_eternal_dizzy_fx\":true,"
                             "\"sync_death_health_ratio\":0.25}",
                             &rc, &diags);
    CHECK(rc == 1, "Stage 7 build_animweb succeeded");
    std::string aw_decl = read_str(mod_dir, "decls/animweb/cyber_bruiser.decl");
    CHECK(aw_decl.find("PAIN_STAGGER_VULNERABLE") != std::string::npos &&
          aw_decl.find("SYNC_FILTER_STAGGERED_ONLY") != std::string::npos,
          "Stage 7 wrote PAIN_STAGGER_VULNERABLE and SYNC_FILTER_STAGGERED_ONLY");
    df_diag_list_free(&diags);

    /* Stage 8: Verify strict validation catches bad offset/yaw/frame window when auto_align=false,
     * then auto-aligns cleanly when auto_align=true! */
    df_diag_list_init(&diags);
    call_wb(&core, nullptr, mod_dir, "md6", "author_sync_interaction",
            "{\"actor_name\":\"cyber_bruiser\","
            "\"auto_align\":false,"
            "\"interactions\":[{"
            "  \"name\":\"bad_gk\",\"approach\":\"front\",\"victim_anim\":\"idle\","
            "  \"attacker_offset\":[350,0,0],\"victim_yaw_deg\":12.0,"
            "  \"window_start_frame\":4,\"window_end_frame\":19,\"kill_frame\":10"
            "}]}",
            &rc, &diags);
    CHECK(rc == 0, "Stage 8 rejected out-of-envelope 350u offset, 12-deg front yaw, and frame 19 >= N-1");
    df_diag_list_free(&diags);

    df_diag_list_init(&diags);
    std::string r8 = call_wb(&core, nullptr, mod_dir, "md6", "author_sync_interaction",
                             "{\"actor_name\":\"cyber_bruiser\","
                             "\"auto_align\":true,"
                             "\"interactions\":[{"
                             "  \"name\":\"front_crush_gk\",\"approach\":\"front\",\"victim_anim\":\"idle\","
                             "  \"attacker_offset\":[72,0,0],\"victim_yaw_deg\":180.0,"
                             "  \"window_start_frame\":3,\"window_end_frame\":15,\"kill_frame\":9"
                             "}]}",
                             &rc, &diags);
    CHECK(rc == 1 && r8.find("\"valid_count\":1") != std::string::npos,
          "Stage 8 validated 2-actor front Glory Kill sync interaction");
    df_diag_list_free(&diags);

    /* ----------------------------------------------------------------------
     * 3-WAY CST HAND-EDIT & COMMENT PRESERVATION + CTRL+Z UNDO ON RE-COOK
     * ---------------------------------------------------------------------- */
    {
        /* Author manually edits entities/cyber_bruiser.decl and decls/articulatedfigure/cyber_bruiser.decl */
        std::string ent_cur = read_str(mod_dir, "entities/cyber_bruiser.decl");
        size_t ins = ent_cur.find("edit = {");
        CHECK(ins != std::string::npos, "Located edit block in entities/cyber_bruiser.decl");
        if (ins != std::string::npos) {
            ent_cur.insert(ins + 8,
                           "\n\t\t// AUTHOR HAND-TUNED BOSS COMMENT: preserve across re-cook!\n"
                           "\t\tcustomBossArmorRating = 425;\n");
            write_str(mod_dir, "entities/cyber_bruiser.decl", ent_cur);
        }

        std::string af_cur = read_str(mod_dir, "decls/articulatedfigure/cyber_bruiser.decl");
        af_cur = "// HAND-TUNED RAGDOLL HEADER COMMENT\n" + af_cur;
        write_str(mod_dir, "decls/articulatedfigure/cyber_bruiser.decl", af_cur);

        size_t undo_before = 0;
        df_undo_count(mod_dir, &undo_before);

        /* Re-run 1-Click cook_actor changing preview_sfx & total_mass while preserving hand edits! */
        df_diag_list_init(&diags);
        std::string rcook = call_wb(&core, nullptr, mod_dir, "md6", "cook_actor",
                                    "{\"actor_name\":\"cyber_bruiser\","
                                    "\"ragdoll_af\":{\"total_mass\":260},"
                                    "\"editor_bounds\":{\"preview_sfx\":\"play_baron_alert\"}}",
                                    &rc, &diags);
        CHECK(rc == 1, "1-Click cook_actor re-cook succeeded");
        df_diag_list_free(&diags);

        std::string ent_after = read_str(mod_dir, "entities/cyber_bruiser.decl");
        CHECK(ent_after.find("AUTHOR HAND-TUNED BOSS COMMENT") != std::string::npos,
              "3-way CST merge preserved // hand-authored comment in entities/cyber_bruiser.decl");
        CHECK(ent_after.find("customBossArmorRating = 425") != std::string::npos,
              "3-way CST merge preserved hand-edited customBossArmorRating = 425");
        CHECK(ent_after.find("play_baron_alert") != std::string::npos,
              "3-way CST merge applied newly cooked previewSound = play_baron_alert");

        std::string af_after = read_str(mod_dir, "decls/articulatedfigure/cyber_bruiser.decl");
        CHECK(af_after.find("HAND-TUNED RAGDOLL HEADER COMMENT") != std::string::npos,
              "3-way CST merge preserved // comment in plain-text idDeclAF");
        CHECK(af_after.find("totalMass 260.0") != std::string::npos,
              "3-way CST merge updated totalMass to 260.0 in idDeclAF");

        size_t undo_after = 0;
        df_undo_count(mod_dir, &undo_after);
        CHECK(undo_after > undo_before, "Transactional undo.journal recorded re-cook entries");

        /* Test Ctrl+Z undo + Ctrl+Y redo roundtrip via df_coedit_undo / df_coedit_redo */
        char rev_path[512] = {0};
        df_diag_list_init(&diags);
        CHECK(df_coedit_undo(nullptr, mod_dir, rev_path, sizeof(rev_path), &diags) == 1,
              "Ctrl+Z df_coedit_undo reverted last transactional actor write");
        CHECK(df_coedit_redo(nullptr, mod_dir, rev_path, sizeof(rev_path), &diags) == 1,
              "Ctrl+Y df_coedit_redo restored last transactional actor write");
        df_diag_list_free(&diags);

        CHECK(!read_str(mod_dir, ".studio/recipes/actors/cyber_bruiser.md6doc.json").empty(),
              "Persisted .studio/recipes/actors/cyber_bruiser.md6doc.json sidecar recipe");
    }

    /* ----------------------------------------------------------------------
     * FULL 7-LAYER AUDIT + 2-PEER CO-OP SIM + D3D11/WARP RENDER SHEET (--assert)
     * ---------------------------------------------------------------------- */
    {
        df_diag_list_init(&diags);
        df_audit_opts_t aopts{};
        aopts.check_coop = 1;
        aopts.check_all_installed = 0;
        aopts.apply_safe_fixes = 0;
        aopts.max_layer = 7;
        df_audit_report_t arep{};
        int aok = df_audit_mod(&core, mod_dir, &aopts, &arep, &diags);
        if (!aok || diags.error_count > 0) {
            char *j = df_diag_list_to_json(&diags, aok);
            std::fprintf(stderr, "df_audit_mod diagnostics:\n%s\n", j ? j : "(null)");
            std::free(j);
        }
        CHECK(aok == 1 && arep.passed == 1 && diags.error_count == 0,
              "df_audit_mod (all 7 layers + co-op) passed with 0 errors");
        df_diag_list_free(&diags);
    }

    {
        df_diag_list_init(&diags);
        df_sim_opts_t sopts{};
        sopts.ticks = 120;
        sopts.coop_peers = 2;
        sopts.packet_loss_pct = 5;
        sopts.reorder_pct = 5;
        sopts.seed = 0xD0062016u;
        df_sim_report_t srep{};
        int sok = df_sim_mod(&core, mod_dir, &sopts, &srep, &diags);
        if (!sok || diags.error_count > 0) {
            char *j = df_diag_list_to_json(&diags, sok);
            std::fprintf(stderr, "df_sim_mod diagnostics:\n%s\n", j ? j : "(null)");
            std::free(j);
        }
        CHECK(sok == 1 && srep.passed == 1 && srep.coop_desync_faults == 0 && srep.cheat_guard_faults == 0,
              "df_sim_mod (2-peer co-op chaos + skeletal pose sim) passed with 0 errors");
        df_diag_list_free(&diags);
    }

    for (int warp_pass = 0; warp_pass <= 1; ++warp_pass) {
        df_diag_list_init(&diags);
        char png_out[MAX_PATH + 128];
        char json_out[MAX_PATH + 128];
        std::snprintf(png_out, sizeof(png_out), "%s\\enemy_sheet_%d.png", work_root, warp_pass);
        std::snprintf(json_out, sizeof(json_out), "%s\\enemy_sheet_%d.json", work_root, warp_pass);

        df_render_sheet_req_t rreq{};
        rreq.mod_dir = mod_dir;
        rreq.target_name = "cyber_bruiser";
        rreq.preset = DF_SHEET_ENEMY;
        rreq.debug_mode = DF_VIEW_LIT_PBR;
        rreq.out_png_path = png_out;
        rreq.out_json_path = json_out;
        rreq.run_assertions = 1;
        rreq.prefer_warp = warp_pass;
        rreq.tile_width = 320;
        rreq.tile_height = 240;

        df_render_sheet_report_t rrep{};
        int rok = df_render_sheet(&core, &rreq, &rrep, &diags);
        if (!rok || !rrep.passed || diags.error_count > 0) {
            char *j = df_diag_list_to_json(&diags, rok);
            std::fprintf(stderr, "df_render_sheet (warp=%d) diagnostics:\n%s\n", warp_pass, j ? j : "(null)");
            std::free(j);
        }
        CHECK(rok == 1 && rrep.passed == 1 && rrep.anomaly_count == 0 && diags.error_count == 0,
              warp_pass ? "df_render_sheet DF_SHEET_ENEMY --assert passed on WARP with 0 anomalies"
                        : "df_render_sheet DF_SHEET_ENEMY --assert passed on GPU with 0 anomalies");
        CHECK(rrep.fx_at_feet_detected == 0, "Zero FX-at-feet detected on gameplay + *_snapeditor.md6");
        CHECK(rrep.editor_aabb_fill_ratio >= 0.15, "SnapMap yellow-box editorBounds tightly frames rendered demon");
        CHECK(rrep.non_bg_coverage_pct > 2.0, "Rendered demon sheet has clear non-background mesh coverage");
        df_diag_list_free(&diags);
    }

    df_core_shutdown(&core);
    remove_tree_ascii(work_root);

    std::printf("[wb_md6_actors_test] %d checks executed, %d failures.\n", g_checks, g_failures);
    return (g_failures == 0) ? 0 : 1;
}
