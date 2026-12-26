/* importers_suite_test.cpp -- Hermetic verification suite for Doomforge's 5 clean-room
 * cross-game archive importers (stock2016, eternal, darkages, doom3, codwaw),
 * Steam libraryfolders.vdf auto-discovery, 7-layer audit + 2-peer co-op sim parity,
 * and non-clobbering 3-way CST re-import preservation.
 *
 * Synthesizes 100% clean-room mini-archives in %TEMP% at runtime (zero copyrighted bytes).
 */
#define _CRT_SECURE_NO_WARNINGS
#define WIN32_LEAN_AND_MEAN
#include <windows.h>

#define MINIZ_HEADER_FILE_ONLY
#include "tinyexr/miniz.h"

#include "importers/df_importers.h"
#include "../src/importers/imp_internal.h"
#include "audit/df_audit.h"
#include "sim/df_sim.h"
#include "cook/image/df_image_ext.h"
#include "cook/model/df_model_ext.h"
#include "cook/world/df_world_ext.h"

#include <cmath>
#include <cstdint>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <string>
#include <vector>

static int g_checks = 0;
static int g_fails  = 0;

#define CHECK(cond, msg)                                                           \
    do {                                                                           \
        g_checks++;                                                                \
        if (!(cond)) {                                                             \
            g_fails++;                                                             \
            fprintf(stderr, "[FAIL] %s:%d: %s\n", __FILE__, __LINE__, (msg));      \
        }                                                                          \
    } while (0)

/* ---------------- Temp Filesystem & Binary Builders ---------------- */

static void ensure_dir_tree(const std::string &dir_path)
{
    std::string p = dir_path;
    for (size_t i = 0; i < p.size(); ++i) if (p[i] == '/') p[i] = '\\';
    for (size_t i = 1; i < p.size(); ++i) {
        if (p[i] == '\\') {
            if (i == 2 && p[1] == ':') continue;
            std::string sub = p.substr(0, i);
            CreateDirectoryA(sub.c_str(), NULL);
        }
    }
    CreateDirectoryA(p.c_str(), NULL);
}

static void ensure_parent(const std::string &file_path)
{
    std::string p = file_path;
    for (size_t i = 0; i < p.size(); ++i) if (p[i] == '/') p[i] = '\\';
    size_t sl = p.find_last_of('\\');
    if (sl != std::string::npos) ensure_dir_tree(p.substr(0, sl));
}

static bool write_bytes_file(const std::string &path, const void *data, size_t len)
{
    ensure_parent(path);
    FILE *f = fopen(path.c_str(), "wb");
    if (!f) return false;
    size_t put = len > 0 ? fwrite(data, 1, len, f) : 0;
    fclose(f);
    return put == len;
}

static bool write_text_file(const std::string &path, const std::string &txt)
{
    return write_bytes_file(path, txt.data(), txt.size());
}

static std::string read_text_file(const std::string &path)
{
    FILE *f = fopen(path.c_str(), "rb");
    if (!f) return "";
    fseek(f, 0, SEEK_END);
    long sz = ftell(f);
    fseek(f, 0, SEEK_SET);
    if (sz <= 0) { fclose(f); return ""; }
    std::string out((size_t)sz, '\0');
    fread(&out[0], 1, (size_t)sz, f);
    fclose(f);
    return out;
}

static bool read_bytes_file(const std::string &path, std::vector<uint8_t> *out)
{
    out->clear();
    FILE *f = fopen(path.c_str(), "rb");
    if (!f) return false;
    fseek(f, 0, SEEK_END);
    long sz = ftell(f);
    fseek(f, 0, SEEK_SET);
    if (sz < 0) { fclose(f); return false; }
    out->resize((size_t)sz);
    if (sz > 0) fread(out->data(), 1, (size_t)sz, f);
    fclose(f);
    return true;
}

static void remove_tree_recursive(const std::string &dir_path)
{
    std::string pat = dir_path + "\\*";
    WIN32_FIND_DATAA fd;
    HANDLE h = FindFirstFileA(pat.c_str(), &fd);
    if (h != INVALID_HANDLE_VALUE) {
        do {
            if (strcmp(fd.cFileName, ".") == 0 || strcmp(fd.cFileName, "..") == 0) continue;
            std::string child = dir_path + "\\" + fd.cFileName;
            if (fd.dwFileAttributes & FILE_ATTRIBUTE_DIRECTORY) {
                remove_tree_recursive(child);
            } else {
                SetFileAttributesA(child.c_str(), FILE_ATTRIBUTE_NORMAL);
                DeleteFileA(child.c_str());
            }
        } while (FindNextFileA(h, &fd));
        FindClose(h);
    }
    RemoveDirectoryA(dir_path.c_str());
}

static void put_u16_le(std::vector<uint8_t> &b, uint16_t v)
{
    b.push_back((uint8_t)(v & 0xFFu));
    b.push_back((uint8_t)((v >> 8) & 0xFFu));
}

static void put_u32_le(std::vector<uint8_t> &b, uint32_t v)
{
    b.push_back((uint8_t)(v & 0xFFu));
    b.push_back((uint8_t)((v >> 8) & 0xFFu));
    b.push_back((uint8_t)((v >> 16) & 0xFFu));
    b.push_back((uint8_t)((v >> 24) & 0xFFu));
}

static void put_u64_le(std::vector<uint8_t> &b, uint64_t v)
{
    put_u32_le(b, (uint32_t)(v & 0xFFFFFFFFull));
    put_u32_le(b, (uint32_t)(v >> 32));
}

static void wr_u16_at(std::vector<uint8_t> &b, size_t off, uint16_t v)
{
    b[off + 0] = (uint8_t)(v & 0xFFu);
    b[off + 1] = (uint8_t)((v >> 8) & 0xFFu);
}

static void wr_u32_at(std::vector<uint8_t> &b, size_t off, uint32_t v)
{
    b[off + 0] = (uint8_t)(v & 0xFFu);
    b[off + 1] = (uint8_t)((v >> 8) & 0xFFu);
    b[off + 2] = (uint8_t)((v >> 16) & 0xFFu);
    b[off + 3] = (uint8_t)((v >> 24) & 0xFFu);
}

static void wr_u64_at(std::vector<uint8_t> &b, size_t off, uint64_t v)
{
    wr_u32_at(b, off, (uint32_t)(v & 0xFFFFFFFFull));
    wr_u32_at(b, off + 4, (uint32_t)(v >> 32));
}

static std::vector<uint8_t> make_pcm_wav_bytes(int sample_rate = 22050, int samples = 2205)
{
    std::vector<uint8_t> w;
    uint32_t dlen = (uint32_t)samples * 2u;
    w.insert(w.end(), { 'R', 'I', 'F', 'F' });
    put_u32_le(w, 36u + dlen);
    w.insert(w.end(), { 'W', 'A', 'V', 'E', 'f', 'm', 't', ' ' });
    put_u32_le(w, 16u);
    put_u16_le(w, 1u);
    put_u16_le(w, 1u);
    put_u32_le(w, (uint32_t)sample_rate);
    put_u32_le(w, (uint32_t)sample_rate * 2u);
    put_u16_le(w, 2u);
    put_u16_le(w, 16u);
    w.insert(w.end(), { 'd', 'a', 't', 'a' });
    put_u32_le(w, dlen);
    for (int i = 0; i < samples; ++i) {
        int16_t s = (int16_t)(sin((double)i * 0.09) * 9000.0);
        put_u16_le(w, (uint16_t)s);
    }
    return w;
}

/* ---------------- Clean-Room Synthetic ZIP (.pk4 / .iwd) Writer ---------------- */

struct synth_zip_file_t {
    std::string path;
    std::vector<uint8_t> data;
    bool deflate_it;
};

static bool write_synthetic_zip(const std::string &out_zip_path,
                                const std::vector<synth_zip_file_t> &files)
{
    std::vector<uint8_t> out;
    struct cd_rec_t {
        std::string name;
        uint16_t method;
        uint32_t crc;
        uint32_t comp_sz;
        uint32_t uncomp_sz;
        uint32_t lhdr_off;
    };
    std::vector<cd_rec_t> cds;

    for (size_t i = 0; i < files.size(); ++i) {
        const synth_zip_file_t &f = files[i];
        uint32_t crc = (uint32_t)mz_crc32(MZ_CRC32_INIT, f.data.data(), f.data.size());
        uint16_t method = 0u;
        std::vector<uint8_t> payload = f.data;

        if (f.deflate_it && !f.data.empty()) {
            size_t comp_len = 0;
            void *comp_ptr = tdefl_compress_mem_to_heap(f.data.data(), f.data.size(), &comp_len, 0);
            if (comp_ptr && comp_len > 0) {
                method = 8u;
                payload.assign((const uint8_t *)comp_ptr, (const uint8_t *)comp_ptr + comp_len);
                free(comp_ptr);
            } else if (comp_ptr) {
                free(comp_ptr);
            }
        }

        uint32_t lhdr_off = (uint32_t)out.size();
        put_u32_le(out, 0x04034B50u);
        put_u16_le(out, 20u);
        put_u16_le(out, 0u);
        put_u16_le(out, method);
        put_u16_le(out, 0u);
        put_u16_le(out, 0u);
        put_u32_le(out, crc);
        put_u32_le(out, (uint32_t)payload.size());
        put_u32_le(out, (uint32_t)f.data.size());
        put_u16_le(out, (uint16_t)f.path.size());
        put_u16_le(out, 0u);
        out.insert(out.end(), f.path.begin(), f.path.end());
        out.insert(out.end(), payload.begin(), payload.end());

        cds.push_back({ f.path, method, crc, (uint32_t)payload.size(), (uint32_t)f.data.size(), lhdr_off });
    }

    uint32_t cd_off = (uint32_t)out.size();
    for (size_t i = 0; i < cds.size(); ++i) {
        const cd_rec_t &c = cds[i];
        put_u32_le(out, 0x02014B50u);
        put_u16_le(out, 20u);
        put_u16_le(out, 20u);
        put_u16_le(out, 0u);
        put_u16_le(out, c.method);
        put_u16_le(out, 0u);
        put_u16_le(out, 0u);
        put_u32_le(out, c.crc);
        put_u32_le(out, c.comp_sz);
        put_u32_le(out, c.uncomp_sz);
        put_u16_le(out, (uint16_t)c.name.size());
        put_u16_le(out, 0u);
        put_u16_le(out, 0u);
        put_u16_le(out, 0u);
        put_u16_le(out, 0u);
        put_u32_le(out, 0u);
        put_u32_le(out, c.lhdr_off);
        out.insert(out.end(), c.name.begin(), c.name.end());
    }
    uint32_t cd_sz = (uint32_t)out.size() - cd_off;

    put_u32_le(out, 0x06054B50u);
    put_u16_le(out, 0u);
    put_u16_le(out, 0u);
    put_u16_le(out, (uint16_t)cds.size());
    put_u16_le(out, (uint16_t)cds.size());
    put_u32_le(out, cd_sz);
    put_u32_le(out, cd_off);
    put_u16_le(out, 0u);

    return write_bytes_file(out_zip_path, out.data(), out.size());
}

/* ---------------- Clean-Room Synthetic IDCL v12 (Eternal) & v13 (Dark Ages) Writer ---------------- */

struct synth_idcl_item_t {
    std::string res_type;
    std::string name;
    std::vector<uint8_t> data;
    uint32_t res_version = 9u;
};

static std::vector<uint8_t> make_bim_v21_rgba8_stub(uint32_t w, uint32_t h, bool cutout_half_alpha,
                                                    uint8_t r, uint8_t g, uint8_t b)
{
    /* Canonical 63-byte (0x3F) BIM v21 header + 36-byte (0x24) single mip entry (textureFormat = 3 RGBA8) */
    std::vector<uint8_t> out(63u + 36u, 0u);
    out[0] = 'B'; out[1] = 'I'; out[2] = 'M'; out[3] = 21u;
    wr_u32_at(out, 4u,  0u); /* TT_2D */
    wr_u32_at(out, 8u,  0u); /* TMK_NONE */
    wr_u32_at(out, 12u, w);
    wr_u32_at(out, 16u, h);
    wr_u32_at(out, 20u, 1u); /* depth */
    wr_u32_at(out, 24u, 1u); /* mip_count */
    wr_u32_at(out, 41u, 3u); /* FMT_RGBA8 */
    wr_u32_at(out, 45u, 7u); /* always7 */
    wr_u32_at(out, 59u, 0u); /* streamdb_mip_count = 0 (resident) */

    uint32_t pix_bytes = w * h * 4u;
    size_t moff = 63u;
    wr_u64_at(out, moff + 0u,  0ull);
    wr_u32_at(out, moff + 8u,  w);
    wr_u32_at(out, moff + 12u, h);
    wr_u32_at(out, moff + 20u, pix_bytes);
    wr_u32_at(out, moff + 24u, 0u);
    wr_u32_at(out, moff + 28u, pix_bytes);

    out.reserve(out.size() + pix_bytes);
    uint32_t total_px = w * h;
    for (uint32_t i = 0; i < total_px; ++i) {
        out.push_back(r);
        out.push_back(g);
        out.push_back(b);
        out.push_back((cutout_half_alpha && i < total_px / 2u) ? 0u : 255u);
    }
    return out;
}

static std::vector<uint8_t> make_test_skinned_glb_bytes(const std::string &tmp_path, int joint_count)
{
    if (joint_count < 4) joint_count = 4;
    imp_rig_scene_t rig;
    static const char *const kNames[] = {
        "origin", "pelvis", "spine_01", "spine_02", "chest", "neck", "head",
        "clavicle_l", "upperarm_l", "lowerarm_l", "hand_l",
        "clavicle_r", "upperarm_r", "lowerarm_r", "hand_r", "thigh_l"
    };
    rig.joints.resize((size_t)joint_count);
    for (int j = 0; j < joint_count; ++j) {
        rig.joints[(size_t)j].name = (j < 16) ? kNames[j] : (std::string("bone_") + std::to_string(j));
        rig.joints[(size_t)j].parent = (j == 0) ? -1 : (j - 1);
        rig.joints[(size_t)j].local_pos[0] = 0.0f;
        rig.joints[(size_t)j].local_pos[1] = (j == 0) ? 0.0f : 6.0f;
        rig.joints[(size_t)j].local_pos[2] = (j == 1) ? 28.0f : 4.0f;
        rig.joints[(size_t)j].local_quat[3] = 1.0f;
    }
    imp_rig_compute_world_mats(&rig);

    imp_rig_surf_t surf;
    surf.name = "body";
    surf.material = "colors/white";
    const float coords[4][3] = { {-12.0f, -6.0f, 0.0f}, {12.0f, -6.0f, 0.0f}, {12.0f, 6.0f, 64.0f}, {-12.0f, 6.0f, 64.0f} };
    const float uvs[4][2] = { {0.0f, 0.0f}, {1.0f, 0.0f}, {1.0f, 1.0f}, {0.0f, 1.0f} };
    for (int v = 0; v < 4; ++v) {
        imp_rig_vert_t rv;
        memcpy(rv.pos, coords[v], 12);
        rv.norm[1] = -1.0f; rv.norm[2] = 0.0f;
        memcpy(rv.uv, uvs[v], 8);
        rv.joints[0] = (uint16_t)(v < 2 ? 1 : 2);
        rv.weights[0] = 1.0f;
        surf.verts.push_back(rv);
    }
    surf.indices = { 0, 1, 2, 0, 2, 3 };
    rig.surfs.push_back(surf);

    imp_rig_anim_t anim;
    anim.name = "idle";
    anim.fps = 30.0f;
    for (int f = 0; f < 4; ++f) {
        imp_rig_anim_frame_t fr;
        fr.local_pos.resize((size_t)joint_count * 3u, 0.0f);
        fr.local_quat.resize((size_t)joint_count * 4u, 0.0f);
        for (int j = 0; j < joint_count; ++j) {
            fr.local_pos[(size_t)j * 3u + 0u] = rig.joints[(size_t)j].local_pos[0];
            fr.local_pos[(size_t)j * 3u + 1u] = rig.joints[(size_t)j].local_pos[1];
            fr.local_pos[(size_t)j * 3u + 2u] = rig.joints[(size_t)j].local_pos[2] + (j == 1 ? 0.25f * (float)f : 0.0f);
            fr.local_quat[(size_t)j * 4u + 3u] = 1.0f;
        }
        anim.frames.push_back(std::move(fr));
    }
    rig.anims.push_back(std::move(anim));

    imp_write_skinned_glb(tmp_path, rig, 0);
    std::vector<uint8_t> glb;
    read_bytes_file(tmp_path, &glb);
    DeleteFileA(tmp_path.c_str());
    return glb;
}

static bool write_synthetic_idcl_resources(const std::string &out_res_path, uint32_t version,
                                           const std::vector<synth_idcl_item_t> &items)
{
    size_t hdr_sz = (version == 12u) ? 0x7Cu : 0x70u;
    size_t entries_off = hdr_sz;
    size_t entries_sz = items.size() * 0x90u;

    /* Canonical IDCL string + path-tuple tables (verified against Eternal build 25216728) */
    std::vector<std::string> strs;
    std::vector<uint64_t> path_tuples;
    for (size_t i = 0; i < items.size(); ++i) {
        uint64_t ti = (uint64_t)strs.size();
        strs.push_back(items[i].res_type);
        uint64_t ni = (uint64_t)strs.size();
        strs.push_back(items[i].name);
        path_tuples.push_back(ti);
        path_tuples.push_back(ni);
    }

    std::vector<uint8_t> str_blk;
    put_u64_le(str_blk, (uint64_t)strs.size());
    std::vector<uint8_t> pool;
    for (size_t i = 0; i < strs.size(); ++i) {
        put_u64_le(str_blk, (uint64_t)pool.size());
        pool.insert(pool.end(), strs[i].begin(), strs[i].end());
        pool.push_back(0u);
    }
    str_blk.insert(str_blk.end(), pool.begin(), pool.end());
    while ((str_blk.size() & 7u) != 0u) str_blk.push_back(0u);

    std::vector<uint8_t> path_blk;
    for (size_t i = 0; i < path_tuples.size(); ++i) {
        put_u64_le(path_blk, path_tuples[i]);
    }

    size_t strings_addr = entries_off + entries_sz;
    size_t deps_addr = strings_addr + str_blk.size();
    size_t dep_index_addr = deps_addr; /* 0 dependency rows */
    size_t path_tuples_addr = dep_index_addr;
    size_t meta_end = path_tuples_addr + path_blk.size();
    if (version == 13u) meta_end += 4u; /* trailing "IDCL" marker before data */
    size_t data_base = meta_end;
    while ((data_base & 15u) != 0u) data_base++;

    std::vector<uint8_t> out(data_base, 0u);
    memcpy(out.data(), "IDCL", 4u);
    wr_u32_at(out, 0x04u, version);

    if (version == 12u) {
        wr_u32_at(out, 0x20u, (uint32_t)items.size());
        wr_u32_at(out, 0x24u, 0u); /* num_deps */
        wr_u32_at(out, 0x28u, 0u); /* num_dep_idx */
        wr_u32_at(out, 0x2Cu, (uint32_t)path_tuples.size());
    wr_u64_at(out, 0x38u, (uint64_t)str_blk.size());
    wr_u64_at(out, 0x40u, (uint64_t)strings_addr);
    wr_u64_at(out, 0x48u, (uint64_t)(strings_addr + str_blk.size()));
    wr_u64_at(out, 0x50u, (uint64_t)entries_off);
    wr_u64_at(out, 0x58u, (uint64_t)deps_addr);
    wr_u64_at(out, 0x60u, (uint64_t)dep_index_addr);
    wr_u64_at(out, 0x68u, (uint64_t)data_base);
    } else {
        wr_u32_at(out, 0x0Cu, (uint32_t)(path_tuples_addr + path_blk.size()));
        wr_u32_at(out, 0x20u, (uint32_t)items.size());
        wr_u32_at(out, 0x24u, 0u); /* num_deps */
        wr_u32_at(out, 0x28u, 0u); /* num_dep_idx */
        wr_u32_at(out, 0x2Cu, (uint32_t)path_tuples.size());
        wr_u64_at(out, 0x38u, (uint64_t)str_blk.size());
        wr_u64_at(out, 0x40u, (uint64_t)strings_addr);
        wr_u64_at(out, 0x48u, (uint64_t)(strings_addr + str_blk.size()));
        wr_u64_at(out, 0x50u, (uint64_t)entries_off);
        wr_u64_at(out, 0x58u, (uint64_t)deps_addr);
        wr_u64_at(out, 0x60u, (uint64_t)dep_index_addr);
        wr_u64_at(out, 0x68u, (uint64_t)data_base);
        memcpy(out.data() + path_tuples_addr + path_blk.size(), "IDCL", 4u);
    }

    memcpy(out.data() + strings_addr, str_blk.data(), str_blk.size());
    memcpy(out.data() + path_tuples_addr, path_blk.data(), path_blk.size());

    for (size_t i = 0; i < items.size(); ++i) {
        const std::vector<uint8_t> &payload = items[i].data;
        uint64_t doff = (uint64_t)out.size();
        out.insert(out.end(), payload.begin(), payload.end());
        while ((out.size() & 7u) != 0u) out.push_back(0u);

        size_t row = entries_off + i * 0x90u;
        wr_u64_at(out, row + 0x20u, (uint64_t)(i * 2u));
        wr_u64_at(out, row + 0x38u, doff);
        wr_u64_at(out, row + 0x40u, (uint64_t)payload.size());
        wr_u64_at(out, row + 0x48u, (uint64_t)payload.size());
        wr_u64_at(out, row + 0x58u, 1000ull + (uint64_t)i);
        wr_u32_at(out, row + 0x68u, items[i].res_version);
        wr_u16_at(out, row + 0x70u, 0u); /* stored */
    }

    return write_bytes_file(out_res_path, out.data(), out.size());
}

/* ---------------- Clean-Room Synthetic CoD IWi v6 ("IWi\x06") Writer ---------------- */

static std::vector<uint8_t> make_cod_iwi_v6_bgra8_mipchain(uint16_t w, uint16_t h, bool cutout_alpha)
{
    /* Reversed mip chain: 1x1, 2x2, ..., w x h */
    std::vector<std::pair<uint16_t, uint16_t>> dims;
    uint16_t cw = w, ch = h;
    while (true) {
        dims.push_back({ cw, ch });
        if (cw == 1u && ch == 1u) break;
        if (cw > 1u) cw = (uint16_t)(cw >> 1);
        if (ch > 1u) ch = (uint16_t)(ch >> 1);
    }

    std::vector<uint8_t> mip_bytes;
    uint32_t end_before_mip0 = 28u;
    for (int i = (int)dims.size() - 1; i >= 0; --i) {
        uint16_t mw = dims[(size_t)i].first;
        uint16_t mh = dims[(size_t)i].second;
        if (i == 0) end_before_mip0 = 28u + (uint32_t)mip_bytes.size();
        for (uint16_t y = 0; y < mh; ++y) {
            for (uint16_t x = 0; x < mw; ++x) {
                uint8_t a = (cutout_alpha && x < mw / 2u) ? 0u : 255u;
                mip_bytes.push_back(72u);  /* B */
                mip_bytes.push_back(118u); /* G */
                mip_bytes.push_back(164u); /* R */
                mip_bytes.push_back(a);    /* A */
            }
        }
    }
    uint32_t end0 = 28u + (uint32_t)mip_bytes.size();

    std::vector<uint8_t> iwi;
    iwi.insert(iwi.end(), { 'I', 'W', 'i', 0x06 });
    iwi.push_back(0x01u); /* ARGB8 / BGRA8 */
    iwi.push_back(0x00u); /* mipmapped */
    put_u16_le(iwi, w);
    put_u16_le(iwi, h);
    put_u16_le(iwi, 1u);
    put_u32_le(iwi, end0);
    put_u32_le(iwi, end_before_mip0);
    put_u32_le(iwi, 28u);
    put_u32_le(iwi, 28u);
    iwi.insert(iwi.end(), mip_bytes.begin(), mip_bytes.end());
    return iwi;
}

static std::vector<uint8_t> make_cod_iwi_v6_dxt5_single(uint16_t w, uint16_t h)
{
    size_t nblocks = (size_t)((w + 3u) / 4u) * (size_t)((h + 3u) / 4u);
    std::vector<uint8_t> blocks(nblocks * 16u, 0u);
    for (size_t b = 0; b < nblocks; ++b) {
        uint8_t *p = &blocks[b * 16u];
        p[0] = 255u; p[1] = 255u; /* opaque alpha endpoints */
        p[8] = 0xE0u; p[9] = 0x7Bu; /* RGB565 warm steel */
        p[10] = 0x20u; p[11] = 0x42u;
    }
    uint32_t end0 = 28u + (uint32_t)blocks.size();
    std::vector<uint8_t> iwi;
    iwi.insert(iwi.end(), { 'I', 'W', 'i', 0x06 });
    iwi.push_back(0x0Du); /* DXT5 */
    iwi.push_back(0x03u); /* no-mip flag */
    put_u16_le(iwi, w);
    put_u16_le(iwi, h);
    put_u16_le(iwi, 1u);
    put_u32_le(iwi, end0);
    put_u32_le(iwi, end0);
    put_u32_le(iwi, end0);
    put_u32_le(iwi, end0);
    iwi.insert(iwi.end(), blocks.begin(), blocks.end());
    return iwi;
}

static std::vector<uint8_t> make_cod_iwi_v6_dxt1_and_dxt3(uint16_t w, uint16_t h, bool dxt3)
{
    size_t nblocks = (size_t)((w + 3u) / 4u) * (size_t)((h + 3u) / 4u);
    size_t bsz = dxt3 ? 16u : 8u;
    std::vector<uint8_t> blocks(nblocks * bsz, 0u);
    for (size_t b = 0; b < nblocks; ++b) {
        uint8_t *p = &blocks[b * bsz];
        if (dxt3) {
            memset(p, 0xFF, 8u); /* explicit 4-bit alpha = 15 (255) */
            p += 8u;
        }
        p[0] = 0xE0u; p[1] = 0x7Bu;
        p[2] = 0x20u; p[3] = 0x42u;
    }
    uint32_t end0 = 28u + (uint32_t)blocks.size();
    std::vector<uint8_t> iwi;
    iwi.insert(iwi.end(), { 'I', 'W', 'i', 0x06 });
    iwi.push_back(dxt3 ? 0x0Cu : 0x0Bu);
    iwi.push_back(0x03u);
    put_u16_le(iwi, w);
    put_u16_le(iwi, h);
    put_u16_le(iwi, 1u);
    put_u32_le(iwi, end0);
    put_u32_le(iwi, end0);
    put_u32_le(iwi, end0);
    put_u32_le(iwi, end0);
    iwi.insert(iwi.end(), blocks.begin(), blocks.end());
    return iwi;
}

/* ---------------- Audit + 2-Peer Co-op Sim Gate Helper ---------------- */

static void assert_mod_passes_audit_and_coop_sim(df_core_ctx_t *core, const std::string &mod_dir, const char *label)
{
    df_diag_list_t adiags;
    df_diag_list_init(&adiags);
    df_audit_opts_t aopts = { 1, 0, 0, 7 }; /* check_coop = 1, all 7 layers */
    df_audit_report_t arep;
    memset(&arep, 0, sizeof(arep));
    int aok = df_audit_mod(core, mod_dir.c_str(), &aopts, &arep, &adiags);
    if (!aok || adiags.error_count > 0) {
        fprintf(stderr, "=== Audit diagnostics for %s ===\n", label);
        for (size_t i = 0; i < adiags.count; ++i) {
            fprintf(stderr, "  [L%d %s] %s: %s\n",
                    adiags.items[i].layer,
                    adiags.items[i].code ? adiags.items[i].code : "?",
                    adiags.items[i].file ? adiags.items[i].file : "",
                    adiags.items[i].message ? adiags.items[i].message : "");
        }
    }
    CHECK(aok == 1 && adiags.error_count == 0, label);
    CHECK(arep.layers_executed == 7, "df_audit_mod executed all 7 layers");
    df_diag_list_free(&adiags);

    df_diag_list_t sdiags;
    df_diag_list_init(&sdiags);
    df_sim_opts_t sopts = { 60, 2, 0, 0, 1337u }; /* 2-peer Host + Client co-op parity! */
    df_sim_report_t srep;
    memset(&srep, 0, sizeof(srep));
    int sok = df_sim_mod(core, mod_dir.c_str(), &sopts, &srep, &sdiags);
    if (!sok || sdiags.error_count > 0) {
        fprintf(stderr, "=== Sim diagnostics for %s ===\n", label);
        for (size_t i = 0; i < sdiags.count; ++i) {
            fprintf(stderr, "  [L%d %s] %s: %s\n",
                    sdiags.items[i].layer,
                    sdiags.items[i].code ? sdiags.items[i].code : "?",
                    sdiags.items[i].file ? sdiags.items[i].file : "",
                    sdiags.items[i].message ? sdiags.items[i].message : "");
        }
    }
    CHECK(sok == 1 && sdiags.error_count == 0, "df_sim_mod 2-peer co-op passed with 0 errors");
    CHECK(srep.coop_desync_faults == 0, "0 co-op desync faults");
    CHECK(srep.cheat_guard_faults == 0, "0 cheatkeep ammo faults");
    df_diag_list_free(&sdiags);
}

/* ---------------- Main Test Runner ---------------- */

int main(void)
{
    char tmp_base[MAX_PATH] = { 0 };
    GetTempPathA((DWORD)sizeof(tmp_base), tmp_base);
    char root_buf[MAX_PATH + 64];
    snprintf(root_buf, sizeof(root_buf), "%sdf_imp_suite_%lu", tmp_base, (unsigned long)GetCurrentProcessId());
    std::string work_root = root_buf;
    remove_tree_recursive(work_root);
    ensure_dir_tree(work_root);

    /* Use isolated offline df_core_ctx_t with temp mods_root so tests run identically everywhere */
    std::string temp_mods_root = work_root + "\\mods_root";
    ensure_dir_tree(temp_mods_root);
    df_core_ctx_t core;
    df_diag_list_t init_diags;
    df_diag_list_init(&init_diags);
    CHECK(df_core_init(&core, work_root.c_str(), temp_mods_root.c_str(), &init_diags) == 1, "df_core_init ok");
    df_diag_list_free(&init_diags);

    /* =====================================================================
     * TEST 1: Steam libraryfolders.vdf + appmanifest_<appid>.acf + Env Auto-Discovery
     * ===================================================================== */
    {
        std::string steam_a = work_root + "\\steam_a";
        std::string steam_b = work_root + "\\steam_b";
        std::string g_d16   = steam_a + "\\steamapps\\common\\DOOM";
        std::string g_et    = steam_a + "\\steamapps\\common\\DOOMEternal";
        std::string g_da    = steam_b + "\\steamapps\\common\\DOOMTheDarkAges";
        std::string g_d3    = steam_b + "\\steamapps\\common\\DOOM 3 BFG Edition";
        std::string g_waw   = steam_b + "\\steamapps\\common\\Call of Duty World at War";

        ensure_dir_tree(g_d16 + "\\base");
        write_text_file(g_d16 + "\\base\\gameresources.index", "IDX");
        ensure_dir_tree(g_et + "\\base");
        ensure_dir_tree(g_da + "\\base");
        write_text_file(g_da + "\\packagemapspec.json", "{\"files\":[]}");
        ensure_dir_tree(g_d3 + "\\base");
        ensure_dir_tree(g_waw + "\\main");

        std::string esc_a, esc_b;
        for (char c : steam_a) { if (c == '\\') esc_a += "\\\\"; else esc_a += c; }
        for (char c : steam_b) { if (c == '\\') esc_b += "\\\\"; else esc_b += c; }

        std::string vdf =
            "\"libraryfolders\"\n{\n"
            "\t\"0\"\n\t{\n\t\t\"path\"\t\t\"" + esc_a + "\"\n\t}\n"
            "\t\"1\"\n\t{\n\t\t\"path\"\t\t\"" + esc_b + "\"\n\t}\n"
            "}\n";
        write_text_file(steam_a + "\\steamapps\\libraryfolders.vdf", vdf);
        write_text_file(steam_a + "\\steamapps\\appmanifest_379720.acf",
                        "\"AppState\"\n{\n\t\"appid\"\t\"379720\"\n\t\"installdir\"\t\"DOOM\"\n}\n");
        write_text_file(steam_a + "\\steamapps\\appmanifest_782330.acf",
                        "\"AppState\"\n{\n\t\"appid\"\t\"782330\"\n\t\"installdir\"\t\"DOOMEternal\"\n}\n");
        write_text_file(steam_b + "\\steamapps\\appmanifest_3017860.acf",
                        "\"AppState\"\n{\n\t\"appid\"\t\"3017860\"\n\t\"installdir\"\t\"DOOMTheDarkAges\"\n}\n");
        write_text_file(steam_b + "\\steamapps\\appmanifest_208200.acf",
                        "\"AppState\"\n{\n\t\"appid\"\t\"208200\"\n\t\"installdir\"\t\"DOOM 3 BFG Edition\"\n}\n");
        write_text_file(steam_b + "\\steamapps\\appmanifest_10090.acf",
                        "\"AppState\"\n{\n\t\"appid\"\t\"10090\"\n\t\"installdir\"\t\"Call of Duty World at War\"\n}\n");

        SetEnvironmentVariableA("DOOM_ROOT", NULL);
        SetEnvironmentVariableA("SNAPMAPPLUS_DOOM_ROOT", NULL);
        SetEnvironmentVariableA("ETERNAL_ROOT", NULL);
        SetEnvironmentVariableA("DARKAGES_ROOT", NULL);
        SetEnvironmentVariableA("DOOM3_ROOT", NULL);
        SetEnvironmentVariableA("CODWAW_ROOT", NULL);
        SetEnvironmentVariableA("DF_STEAM_ROOT", steam_a.c_str());
        SetEnvironmentVariableA("DF_STEAM_HERMETIC", "1");

        df_detected_games_t det;
        df_import_detect_installs(&det);
        CHECK(_stricmp(det.doom2016_root, g_d16.c_str()) == 0, "VDF detected DOOM 2016 (379720)");
        CHECK(_stricmp(det.eternal_root,  g_et.c_str())  == 0, "VDF detected DOOM Eternal (782330)");
        CHECK(_stricmp(det.darkages_root, g_da.c_str())  == 0, "VDF detected DOOM: The Dark Ages (3017860)");
        CHECK(_stricmp(det.doom3_root,    g_d3.c_str())  == 0, "VDF detected DOOM 3 BFG (208200)");
        CHECK(_stricmp(det.codwaw_root,   g_waw.c_str()) == 0, "VDF detected CoD: World at War (10090)");

        /* Verify classic DOOM 3 appid 9050 fallback when 208200 BFG is absent */
        DeleteFileA((steam_b + "\\steamapps\\appmanifest_208200.acf").c_str());
        std::string g_d3_classic = steam_b + "\\steamapps\\common\\Doom 3";
        ensure_dir_tree(g_d3_classic + "\\base");
        write_text_file(steam_b + "\\steamapps\\appmanifest_9050.acf",
                        "\"AppState\"\n{\n\t\"appid\"\t\"9050\"\n\t\"installdir\"\t\"Doom 3\"\n}\n");
        df_import_detect_installs(&det);
        CHECK(_stricmp(det.doom3_root, g_d3_classic.c_str()) == 0, "VDF detected classic DOOM 3 (9050)");

        /* Verify env overrides take precedence */
        std::string env_et = work_root + "\\env_eternal_override";
        ensure_dir_tree(env_et + "\\base");
        SetEnvironmentVariableA("ETERNAL_ROOT", env_et.c_str());
        df_import_detect_installs(&det);
        CHECK(_stricmp(det.eternal_root, env_et.c_str()) == 0, "ETERNAL_ROOT env override took priority");

        SetEnvironmentVariableA("ETERNAL_ROOT", NULL);
        SetEnvironmentVariableA("DF_STEAM_ROOT", NULL);
        SetEnvironmentVariableA("DF_STEAM_HERMETIC", NULL);
    }

    /* =====================================================================
     * TEST 2: "stock2016" Clean-Room Staging Fixture -> Import -> Audit + Sim
     * ===================================================================== */
    std::string mod_stock = work_root + "\\mod_stock2016";
    {
        std::string src_stock = work_root + "\\src_stock2016";
        ensure_dir_tree(src_stock);
        write_text_file(src_stock + "\\entities\\uac_crate.decl",
                        "{\n\tedit = {\n\t\thealth = 225;\n\t}\n}\n");
        uint8_t crate_rgba[16 * 16 * 4];
        for (int i = 0; i < 16 * 16; ++i) {
            crate_rgba[i * 4 + 0] = 120; crate_rgba[i * 4 + 1] = 140;
            crate_rgba[i * 4 + 2] = 160; crate_rgba[i * 4 + 3] = 255;
        }
        CHECK(df_image_write_png((src_stock + "\\uac_crate.png").c_str(), 16, 16, crate_rgba) == 1,
              "Wrote synthetic stock2016 PNG");
        write_text_file(src_stock + "\\uac_crate.obj",
                        "v -12 -12 0\nv 12 -12 0\nv 12 12 0\nv -12 12 0\n"
                        "v -12 -12 24\nv 12 -12 24\nv 12 12 24\nv -12 12 24\n"
                        "vt 0 0\nvt 1 0\nvt 1 1\nvt 0 1\n"
                        "f 1/1 2/2 6/3 5/4\nf 2/1 3/2 7/3 6/4\nf 3/1 4/2 8/3 7/4\n"
                        "f 4/1 1/2 5/3 8/4\nf 5/1 6/2 7/3 8/4\nf 4/1 3/2 2/3 1/4\n");
        std::vector<uint8_t> wav = make_pcm_wav_bytes();
        write_bytes_file(src_stock + "\\uac_crate.wav", wav.data(), wav.size());

        char *list_json = NULL;
        df_diag_list_t diags;
        df_diag_list_init(&diags);
        CHECK(df_import_list_assets(&core, "stock2016", src_stock.c_str(), "uac_crate", &list_json, &diags) == 1,
              "stock2016 df_import_list_assets succeeded");
        CHECK(list_json != NULL && strstr(list_json, "uac_crate") != NULL, "stock2016 list contains uac_crate");
        free(list_json);

        df_import_req_t req = { "stock2016", src_stock.c_str(), "uac_crate", mod_stock.c_str(), "uac_crate" };
        df_import_report_t rep;
        CHECK(df_import_asset(&core, &req, &rep, &diags) == 1 && rep.ok == 1, "stock2016 df_import_asset succeeded");
        CHECK(rep.files_written >= 5, "stock2016 wrote staged + cooked files");
        df_diag_list_free(&diags);

        assert_mod_passes_audit_and_coop_sim(&core, mod_stock, "stock2016 imported mod passed 7-layer audit");
    }

    /* =====================================================================
     * TEST 3: "eternal" IDCL v12 .resources Container (Cutout Card + Emissive + 12->24 SIMD Pad)
     * ===================================================================== */
    std::string mod_eternal  = work_root + "\\mod_eternal";
    std::string src_eternal  = work_root + "\\src_eternal";
    {
        ensure_dir_tree(src_eternal);
        std::vector<uint8_t> axe_bim = make_bim_v21_rgba8_stub(16u, 16u, true, 220u, 60u, 30u);
        std::vector<uint8_t> mar_glb = make_test_skinned_glb_bytes(work_root + "\\_tmp_mar12.glb", 12);

        std::string spec_json = "{\"name\":\"marauder\",\"health\":500,\"joints\":12,\"shader\":\"basicemissive\",\"color2\":[0,0,0,1]}";
        std::vector<synth_idcl_item_t> items = {
            { "image", "textures/marauder/axe_card", axe_bim },
            { "model", "models/characters/marauder/marauder.glb", mar_glb },
            { "entityDef", "entities/marauder/actor_spec.json",
              std::vector<uint8_t>(spec_json.begin(), spec_json.end()) },
            { "sound", "sound/marauder/axe_swing.wav", make_pcm_wav_bytes() }
        };
        std::string res_v12 = src_eternal + "\\marauder_v12.resources";
        CHECK(write_synthetic_idcl_resources(res_v12, 12u, items), "Wrote synthetic Eternal IDCL v12 .resources");

        /* Negative check: Eternal archive missing textures/geometry fails honestly without fabricating files */
        {
            std::string bad_res = src_eternal + "\\empty_actor.resources";
            std::string bad_mod = work_root + "\\mod_eternal_bad";
            std::vector<synth_idcl_item_t> bad_items = {
                { "entityDef", "entities/ghost/actor_spec.json",
                  std::vector<uint8_t>(spec_json.begin(), spec_json.end()) }
            };
            CHECK(write_synthetic_idcl_resources(bad_res, 12u, bad_items), "Wrote textureless IDCL v12");
            df_diag_list_t bdiags;
            df_diag_list_init(&bdiags);
            df_import_req_t breq = { "eternal", bad_res.c_str(), "ghost", bad_mod.c_str(), "ghost" };
            df_import_report_t brep;
            CHECK(df_import_asset(&core, &breq, &brep, &bdiags) == 0 && bdiags.error_count > 0,
                  "Eternal importer rejected textureless/geometryless actor with honest diagnostic instead of fabricating placeholder");
            df_diag_list_free(&bdiags);
        }

        char *list_json = NULL;
        df_diag_list_t diags;
        df_diag_list_init(&diags);
        CHECK(df_import_list_assets(&core, "eternal", res_v12.c_str(), "marauder", &list_json, &diags) == 1,
              "eternal df_import_list_assets succeeded");
        CHECK(list_json != NULL && strstr(list_json, "axe_card") != NULL, "eternal list decoded IDCL v12 string table");
        free(list_json);

        df_import_req_t req = { "eternal", res_v12.c_str(), "marauder", mod_eternal.c_str(), "marauder" };
        df_import_report_t rep;
        CHECK(df_import_asset(&core, &req, &rep, &diags) == 1 && rep.ok == 1, "eternal df_import_asset succeeded");
        df_diag_list_free(&diags);

        /* Verify Eternal automatic hazard preventions */
        std::string axe_mat = read_text_file(mod_eternal + "\\materials\\marauder_axe_card_mat.decl");
        CHECK(axe_mat.find("alphatest 0.5") != std::string::npos && axe_mat.find("twosided") != std::string::npos,
              "Eternal cutout alpha card received alphatest 0.5 + twosided");

        std::string em_mat = read_text_file(mod_eternal + "\\materials\\marauder_emissive.decl");
        CHECK(em_mat.find("1.0, 0.45") != std::string::npos, "Eternal basicemissive received non-zero color2");

        std::string ed_md6 = read_text_file(mod_eternal + "\\meshes\\marauder_snapeditor.md6.decl");
        CHECK(ed_md6.find("axe_fx") != std::string::npos, "Eternal *_snapeditor.md6.decl mirrored axe_fx socket");

        std::vector<uint8_t> skl_bytes;
        CHECK(read_bytes_file(mod_eternal + "\\meshes\\marauder.bmd6skl", &skl_bytes), "Read cooked Eternal .bmd6skl");
        df_md6skl_parsed_t sk;
        CHECK(df_md6skl_parse(skl_bytes.data(), skl_bytes.size(), &sk, NULL) == 1, "Parsed Eternal .bmd6skl");
        CHECK(sk.num_joints == 24u, "Eternal 12-joint rig padded out of 8 < nj < 24 SIMD corruption window to 24 joints");
        df_md6skl_free(&sk);

        assert_mod_passes_audit_and_coop_sim(&core, mod_eternal, "eternal imported mod passed 7-layer audit");
    }

    /* =====================================================================
     * TEST 4: "darkages" IDCL v13 .resources + packagemapspec.json (Wounds + Child-Local-Y AF)
     * ===================================================================== */
    std::string mod_darkages = work_root + "\\mod_darkages";
    {
        std::string src_da = work_root + "\\src_darkages";
        ensure_dir_tree(src_da + "\\base");
        write_text_file(src_da + "\\packagemapspec.json",
                        "{\"packages\":[{\"file\":\"base/agaddon_v13.resources\"}]}\n");

        std::vector<uint8_t> skin_bim = make_bim_v21_rgba8_stub(16u, 16u, false, 150u, 55u, 48u);
        std::vector<uint8_t> da_glb = make_test_skinned_glb_bytes(work_root + "\\_tmp_ag14.glb", 14);
        std::string da_spec = "{\"name\":\"agaddon_hunter\",\"health\":800,\"wound_spheres\":14}";
        std::vector<synth_idcl_item_t> items = {
            { "image", "textures/agaddon/skin", skin_bim },
            { "model", "models/characters/agaddon/agaddon.glb", da_glb },
            { "entityDef", "entities/agaddon/bundle.json",
              std::vector<uint8_t>(da_spec.begin(), da_spec.end()) },
            { "sound", "sound/agaddon/shield_bash.wav", make_pcm_wav_bytes() }
        };
        CHECK(write_synthetic_idcl_resources(src_da + "\\base\\agaddon_v13.resources", 13u, items),
              "Wrote synthetic Dark Ages IDCL v13 .resources");

        char *list_json = NULL;
        df_diag_list_t diags;
        df_diag_list_init(&diags);
        CHECK(df_import_list_assets(&core, "darkages", src_da.c_str(), "agaddon", &list_json, &diags) == 1,
              "darkages df_import_list_assets succeeded");
        CHECK(list_json != NULL && strstr(list_json, "agaddon") != NULL, "darkages list discovered packagemapspec.json + IDCL v13");
        free(list_json);

        df_import_req_t req = { "darkages", src_da.c_str(), "agaddon", mod_darkages.c_str(), "agaddon" };
        df_import_report_t rep;
        CHECK(df_import_asset(&core, &req, &rep, &diags) == 1 && rep.ok == 1, "darkages df_import_asset succeeded");
        df_diag_list_free(&diags);

        std::string wcap = read_text_file(mod_darkages + "\\materials\\agaddon_wound_cap.decl");
        CHECK(wcap.find("usewoundclip 0") != std::string::npos && wcap.find("prezdrawwound") != std::string::npos,
              "Dark Ages wound cap material sets usewoundclip 0 + prezdrawwound");
        CHECK(wcap.find("wound3PosT") != std::string::npos, "Dark Ages wound cap binds 20-sphere wound3PosA..T");

        std::string af_txt = read_text_file(mod_darkages + "\\decls\\articulatedfigure\\agaddon_af.decl");
        CHECK(af_txt.find("hinge_") != std::string::npos && af_txt.find("body \"origin\"") == std::string::npos,
              "Dark Ages idDeclAF generated child-local-Y hinges with zero forbidden body names");

        assert_mod_passes_audit_and_coop_sim(&core, mod_darkages, "darkages imported mod passed 7-layer audit");
    }

    /* =====================================================================
     * TEST 5: "doom3" .pk4 ZIP Archive (.md5mesh + .md5anim + .mtr + .tga + .sndshd + .wav + brushDef3 .map)
     * ===================================================================== */
    std::string mod_doom3     = work_root + "\\mod_doom3";
    std::string mod_doom3_map = work_root + "\\mod_doom3_map";
    {
        std::string src_d3 = work_root + "\\src_doom3";
        ensure_dir_tree(src_d3 + "\\base");

        /* Synthesize TGA via df_image_write_tga */
        std::string tmp_tga = work_root + "\\_tmp_d3_imp.tga";
        uint8_t imp_rgba[16 * 16 * 4];
        for (int i = 0; i < 16 * 16; ++i) {
            imp_rgba[i * 4 + 0] = 148; imp_rgba[i * 4 + 1] = 112;
            imp_rgba[i * 4 + 2] = 92;  imp_rgba[i * 4 + 3] = 255;
        }
        CHECK(df_image_write_tga(tmp_tga.c_str(), 16, 16, imp_rgba) == 1, "Wrote synthetic DOOM 3 TGA");
        std::vector<uint8_t> tga_bytes;
        read_bytes_file(tmp_tga, &tga_bytes);
        DeleteFileA(tmp_tga.c_str());

        const char *md5mesh_txt =
            "MD5Version 10\n"
            "commandline \"cleanroom\"\n\n"
            "numJoints 3\n"
            "numMeshes 1\n\n"
            "joints {\n"
            "\t\"origin\" -1 ( 0 0 0 ) ( 0 0 0 )\n"
            "\t\"pelvis\" 0 ( 0 0 24 ) ( 0 0 0 )\n"
            "\t\"chest\" 1 ( 0 0 48 ) ( 0 0 0 )\n"
            "}\n\n"
            "mesh {\n"
            "\tshader \"models/monsters/d3imp/imp_skin\"\n"
            "\tnumverts 4\n"
            "\tvert 0 ( 0.0 0.0 ) 0 1\n"
            "\tvert 1 ( 1.0 0.0 ) 1 1\n"
            "\tvert 2 ( 1.0 1.0 ) 2 2\n"
            "\tvert 3 ( 0.0 1.0 ) 4 1\n"
            "\tnumtris 2\n"
            "\ttri 0 0 2 1\n"
            "\ttri 1 0 3 2\n"
            "\tnumweights 5\n"
            "\tweight 0 1 1.0 ( -12 -4 0 )\n"
            "\tweight 1 1 1.0 (  12 -4 0 )\n"
            "\tweight 2 1 0.5 (  12  4 24 )\n"
            "\tweight 3 2 0.5 (  12  4 0 )\n"
            "\tweight 4 2 1.0 ( -12  4 0 )\n"
            "}\n";

        const char *md5anim_txt =
            "MD5Version 10\n"
            "commandline \"cleanroom\"\n\n"
            "numFrames 6\n"
            "numJoints 3\n"
            "frameRate 24\n"
            "numAnimatedComponents 2\n\n"
            "hierarchy {\n"
            "\t\"origin\" -1 0 0\n"
            "\t\"pelvis\" 0 4 0\n"
            "\t\"chest\" 1 8 1\n"
            "}\n\n"
            "bounds {\n"
            "\t( -16 -16 0 ) ( 16 16 64 )\n"
            "\t( -16 -16 0 ) ( 16 16 64 )\n"
            "\t( -16 -16 0 ) ( 16 16 64 )\n"
            "\t( -16 -16 0 ) ( 16 16 64 )\n"
            "\t( -16 -16 0 ) ( 16 16 64 )\n"
            "\t( -16 -16 0 ) ( 16 16 64 )\n"
            "}\n\n"
            "baseframe {\n"
            "\t( 0 0 0 ) ( 0 0 0 )\n"
            "\t( 0 0 24 ) ( 0 0 0 )\n"
            "\t( 0 0 24 ) ( 0 0 0 )\n"
            "}\n\n"
            "frame 0 { 24.0 0.00 }\n"
            "frame 1 { 24.8 0.05 }\n"
            "frame 2 { 25.5 0.10 }\n"
            "frame 3 { 25.0 0.05 }\n"
            "frame 4 { 24.3 0.00 }\n"
            "frame 5 { 24.0 -0.04 }\n";

        const char *mtr_txt =
            "models/monsters/d3imp/imp_skin\n{\n"
            "\tdiffusemap\tmodels/monsters/d3imp/imp_d.tga\n"
            "}\n";

        const char *sndshd_txt =
            "monster_d3imp_sight\n{\n"
            "\tminDistance 5\n\tmaxDistance 35\n"
            "\tsound/monsters/d3imp/sight.wav\n"
            "}\n";

        /* Clean-room DOOM 3 Version 2 brushDef3 .map floor slab */
        const char *d3_map_txt =
            "Version 2\n"
            "// entity 0\n"
            "{\n"
            "\"classname\" \"worldspawn\"\n"
            "// primitive 0\n"
            "{\n"
            " brushDef3\n"
            " {\n"
            "  ( 0 0 -1 -16 ) ( ( 0.0078125 0 0 ) ( 0 0.0078125 0 ) ) \"textures/base_floor/achtung\" 0 0 0\n"
            "  ( 0 0 1 0 ) ( ( 0.0078125 0 0 ) ( 0 0.0078125 0 ) ) \"textures/base_floor/achtung\" 0 0 0\n"
            "  ( -1 0 0 -256 ) ( ( 0.0078125 0 0 ) ( 0 0.0078125 0 ) ) \"textures/base_floor/achtung\" 0 0 0\n"
            "  ( 1 0 0 -256 ) ( ( 0.0078125 0 0 ) ( 0 0.0078125 0 ) ) \"textures/base_floor/achtung\" 0 0 0\n"
            "  ( 0 -1 0 -256 ) ( ( 0.0078125 0 0 ) ( 0 0.0078125 0 ) ) \"textures/base_floor/achtung\" 0 0 0\n"
            "  ( 0 1 0 -256 ) ( ( 0.0078125 0 0 ) ( 0 0.0078125 0 ) ) \"textures/base_floor/achtung\" 0 0 0\n"
            " }\n"
            "}\n"
            "}\n";

        std::vector<uint8_t> wav = make_pcm_wav_bytes();
        std::vector<synth_zip_file_t> pk4_files = {
            { "models/md5/monsters/d3imp/d3imp.md5mesh",
              std::vector<uint8_t>(md5mesh_txt, md5mesh_txt + strlen(md5mesh_txt)), true },
            { "models/md5/monsters/d3imp/idle.md5anim",
              std::vector<uint8_t>(md5anim_txt, md5anim_txt + strlen(md5anim_txt)), true },
            { "materials/d3imp.mtr",
              std::vector<uint8_t>(mtr_txt, mtr_txt + strlen(mtr_txt)), true },
            { "models/monsters/d3imp/imp_d.tga", tga_bytes, true },
            { "sound/d3imp.sndshd",
              std::vector<uint8_t>(sndshd_txt, sndshd_txt + strlen(sndshd_txt)), false },
            { "sound/monsters/d3imp/sight.wav", wav, true },
            { "maps/game/d3_chamber.map",
              std::vector<uint8_t>(d3_map_txt, d3_map_txt + strlen(d3_map_txt)), true }
        };
        std::string pk4_path = src_d3 + "\\base\\pak000.pk4";
        CHECK(write_synthetic_zip(pk4_path, pk4_files), "Wrote synthetic DOOM 3 pak000.pk4 ZIP archive");

        char *list_json = NULL;
        df_diag_list_t diags;
        df_diag_list_init(&diags);
        CHECK(df_import_list_assets(&core, "doom3", src_d3.c_str(), "d3imp", &list_json, &diags) == 1,
              "doom3 df_import_list_assets succeeded");
        CHECK(list_json != NULL && strstr(list_json, "d3imp.md5mesh") != NULL, "doom3 list enumerated .pk4 central directory");
        free(list_json);

        df_import_req_t req = { "doom3", src_d3.c_str(), "d3imp", mod_doom3.c_str(), "d3imp" };
        df_import_report_t rep;
        CHECK(df_import_asset(&core, &req, &rep, &diags) == 1 && rep.ok == 1, "doom3 MD5 monster import succeeded");

        std::vector<uint8_t> anim_bytes;
        CHECK(read_bytes_file(mod_doom3 + "\\animations\\d3imp_idle.bmd6anim", &anim_bytes),
              "doom3 compiled MD5Anim -> R1 .bmd6anim");
        df_md6anim_info_t ainfo;
        CHECK(df_md6anim_inspect(anim_bytes.data(), anim_bytes.size(), &ainfo, NULL) == 1 && ainfo.num_frames >= 6u,
              "doom3 cooked .bmd6anim passed R1 inspection");

        /* Also verify DOOM 3 brushDef3 .map room import via df_cook_world_ex */
        df_import_req_t map_req = { "doom3", src_d3.c_str(), "d3_chamber.map", mod_doom3_map.c_str(), "d3_chamber" };
        df_import_report_t map_rep;
        CHECK(df_import_asset(&core, &map_req, &map_rep, &diags) == 1 && map_rep.ok == 1,
              "doom3 brushDef3 .map world import succeeded");
        df_diag_list_free(&diags);

        assert_mod_passes_audit_and_coop_sim(&core, mod_doom3, "doom3 MD5 monster mod passed 7-layer audit");
        assert_mod_passes_audit_and_coop_sim(&core, mod_doom3_map, "doom3 brushDef3 world mod passed 7-layer audit");
    }

    /* =====================================================================
     * TEST 6: "codwaw" .iwd ZIP Archive (IWi\x06 + WEAPONFILE + .obj + Room Grate/Fire-Card + .wav)
     * ===================================================================== */
    std::string mod_codwaw = work_root + "\\mod_codwaw";
    std::string src_cod    = work_root + "\\src_codwaw";
    {
        ensure_dir_tree(src_cod + "\\main");

        std::vector<uint8_t> iwi_bgra = make_cod_iwi_v6_bgra8_mipchain(16u, 16u, false);
        std::vector<uint8_t> iwi_dxt1 = make_cod_iwi_v6_dxt1_and_dxt3(16u, 16u, false);
        std::vector<uint8_t> iwi_dxt3 = make_cod_iwi_v6_dxt1_and_dxt3(16u, 16u, true);
        std::vector<uint8_t> iwi_dxt5 = make_cod_iwi_v6_dxt5_single(16u, 16u);
        const char *weap_txt =
            "WEAPONFILE\\displayName\\WEAPON_PPSH\\clipSize\\71\\maxAmmo\\355\\fireTime\\0.05\\reloadTime\\2.3\\ammoName\\762x25";
        const char *gun_xmodel =
            "MODEL\nVERSION 6\nNUMBONES 1\nBONE 0 -1 \"tag_weapon\"\n\n"
            "BONE 0\nOFFSET 0.0, 0.0, 0.0\nSCALE 1.0, 1.0, 1.0\nX 1.0, 0.0, 0.0\nY 0.0, 1.0, 0.0\nZ 0.0, 0.0, 1.0\n\n"
            "NUMVERTS 4\n"
            "VERT 0\nOFFSET -2.0, -16.0, 0.0\nBONES 1\nBONE 0 1.0\n"
            "VERT 1\nOFFSET  2.0, -16.0, 0.0\nBONES 1\nBONE 0 1.0\n"
            "VERT 2\nOFFSET  2.0,  22.0, 4.0\nBONES 1\nBONE 0 1.0\n"
            "VERT 3\nOFFSET -2.0,  22.0, 4.0\nBONES 1\nBONE 0 1.0\n\n"
            "NUMFACES 2\n"
            "TRI 0 0 0 0\nVERT 0\nNORMAL 0 0 1\nCOLOR 1 1 1 1\nUV 1 0.0 0.0\n"
            "VERT 1\nNORMAL 0 0 1\nCOLOR 1 1 1 1\nUV 1 1.0 0.0\n"
            "VERT 2\nNORMAL 0 0 1\nCOLOR 1 1 1 1\nUV 1 1.0 1.0\n"
            "TRI 0 0 0 0\nVERT 0\nNORMAL 0 0 1\nCOLOR 1 1 1 1\nUV 1 0.0 0.0\n"
            "VERT 2\nNORMAL 0 0 1\nCOLOR 1 1 1 1\nUV 1 1.0 1.0\n"
            "VERT 3\nNORMAL 0 0 1\nCOLOR 1 1 1 1\nUV 1 0.0 1.0\n";

        /* Room OBJ containing floor, legacy 2D fire sprite card (must be stripped!), and iron_bar_grate (must become 0x18!) */
        const char *room_obj =
            "v -128 -128 0\nv 128 -128 0\nv 128 128 0\nv -128 128 0\n"
            "v -64 0 0\nv 64 0 0\nv 64 0 96\nv -64 0 96\n"
            "v -16 32 0\nv 16 32 0\nv 16 32 32\n"
            "vt 0 0\nvt 1 0\nvt 1 1\nvt 0 1\n"
            "usemtl stone_floor\n"
            "f 1/1 2/2 3/3 4/4\n"
            "usemtl iron_bar_grate\n"
            "f 5/1 6/2 7/3 8/4\n"
            "usemtl fx_fire_card\n"
            "f 9/1 10/2 11/3\n";

        std::vector<synth_zip_file_t> iwd_files = {
            { "images/ppsh_col.iwi", iwi_bgra, true },
            { "images/ppsh_stock.iwi", iwi_dxt1, true },
            { "images/ppsh_drum.iwi", iwi_dxt3, true },
            { "images/ppsh_sight.iwi", iwi_dxt5, true },
            { "weapons/sp/ppsh", std::vector<uint8_t>(weap_txt, weap_txt + strlen(weap_txt)), true },
            { "models/weapons/ppsh.xmodel_export", std::vector<uint8_t>(gun_xmodel, gun_xmodel + strlen(gun_xmodel)), true },
            { "maps/ppsh_room.obj", std::vector<uint8_t>(room_obj, room_obj + strlen(room_obj)), true },
            { "sound/weapons/ppsh_fire.wav", make_pcm_wav_bytes(), true }
        };
        std::string iwd_path = src_cod + "\\main\\iw_00.iwd";
        CHECK(write_synthetic_zip(iwd_path, iwd_files), "Wrote synthetic CoD:WaW iw_00.iwd ZIP archive");

        char *list_json = NULL;
        df_diag_list_t diags;
        df_diag_list_init(&diags);
        CHECK(df_import_list_assets(&core, "codwaw", src_cod.c_str(), "ppsh", &list_json, &diags) == 1,
              "codwaw df_import_list_assets succeeded");
        CHECK(list_json != NULL && strstr(list_json, "ppsh_col.iwi") != NULL, "codwaw list enumerated .iwd entries");
        free(list_json);

        df_import_req_t req = { "codwaw", src_cod.c_str(), "ppsh", mod_codwaw.c_str(), "ppsh" };
        df_import_report_t rep;
        CHECK(df_import_asset(&core, &req, &rep, &diags) == 1 && rep.ok == 1, "codwaw df_import_asset succeeded");
        df_diag_list_free(&diags);

        /* Verify cheatkeep-safe weapon decl + fire-card stripping + 0x18 grate shoot-through */
        std::string wdecl = read_text_file(mod_codwaw + "\\decls\\weapon\\ppsh.decl");
        CHECK(wdecl.find("ammoPerClip = 71;") != std::string::npos, "Parsed WEAPONFILE clipSize=71");
        CHECK(wdecl.find("initialAmmoDecl = \"ammo/shared_ammo_pool/bullets\";") != std::string::npos &&
              wdecl.find("validAmmoClips") != std::string::npos,
              "CoD weapon decl includes cheatkeep-safe initialAmmoDecl inside validAmmoClips");

        std::string staged_room = read_text_file(mod_codwaw + "\\.studio\\sources\\codwaw\\ppsh\\room.obj");
        CHECK(staged_room.find("fx_fire_card") == std::string::npos,
              "CoD world sanitizer stripped legacy 2D fire sprite card surface");

        df_bcm_info_t bcm_info;
        memset(&bcm_info, 0, sizeof(bcm_info));
        df_diag_list_t bdiags;
        df_diag_list_init(&bdiags);
        CHECK(df_validate_bcm8_file((mod_codwaw + "\\map-modules\\ppsh_room\\_combo\\world.bcm").c_str(),
                                    &bcm_info, &bdiags) == 1,
              "CoD cooked room BCM8 validated cleanly");
        CHECK(bcm_info.actorclip_polygons > 0u,
              "CoD iron_bar_grate compiled as 0x18 shoot-through actorclip collision");
        df_diag_list_free(&bdiags);

        assert_mod_passes_audit_and_coop_sim(&core, mod_codwaw, "codwaw imported mod passed 7-layer audit");
    }

    /* =====================================================================
     * TEST 7: Mandatory Non-Clobbering 3-Way CST Re-Import Preservation & Undo Journal
     * ===================================================================== */
    {
        std::string ent_path = mod_eternal + "\\entities\\marauder.decl";
        std::string before_edit = read_text_file(ent_path);
        CHECK(!before_edit.empty(), "Read marauder.decl before author hand-edit");

        /* Author hand-tunes startingHealth and adds a // comment */
        std::string hand_edited =
            "{\n"
            "\t// hand-tuned by author\n"
            "\tedit = {\n"
            "\t\tstartingHealth = 9999;\n"
            "\t\tauthorCustomSpeed = 1.35;\n"
            "\t\trenderModelInfo = {\n"
            "\t\t\tmodel = \"mods/placeholder/keep_theirs_or_ours\";\n"
            "\t\t};\n"
            "\t}\n"
            "}\n";
        /* Preserve the mod's actual salt in renderModelInfo so audit stays 100% clean after merge! */
        size_t mpos = before_edit.find("\"mods/");
        if (mpos != std::string::npos) {
            size_t mend = before_edit.find(';', mpos);
            if (mend != std::string::npos) {
                std::string model_val = before_edit.substr(mpos, mend - mpos);
                hand_edited =
                    "{\n"
                    "\t// hand-tuned by author\n"
                    "\tedit = {\n"
                    "\t\tstartingHealth = 9999;\n"
                    "\t\tauthorCustomSpeed = 1.35;\n"
                    "\t\trenderModelInfo = {\n"
                    "\t\t\tmodel = " + model_val + ";\n"
                    "\t\t};\n"
                    "\t}\n"
                    "}\n";
            }
        }
        CHECK(write_text_file(ent_path, hand_edited), "Wrote author hand-edited entities/marauder.decl");

        /* Re-run df_import_asset over the existing mod workspace */
        std::string res_v12 = src_eternal + "\\marauder_v12.resources";
        df_import_req_t req = { "eternal", res_v12.c_str(), "marauder", mod_eternal.c_str(), "marauder" };
        df_import_report_t re_rep;
        df_diag_list_t diags;
        df_diag_list_init(&diags);
        CHECK(df_import_asset(&core, &req, &re_rep, &diags) == 1 && re_rep.ok == 1,
              "Re-import over hand-edited mod succeeded");
        df_diag_list_free(&diags);

        CHECK(re_rep.cst_merges_performed >= 1, "Re-import recorded cst_merges_performed >= 1");

        std::string merged_on_disk = read_text_file(ent_path);
        CHECK(merged_on_disk.find("9999") != std::string::npos,
              "3-way CST re-import preserved author's custom startingHealth = 9999");
        CHECK(merged_on_disk.find("authorCustomSpeed") != std::string::npos,
              "3-way CST re-import preserved author's added key authorCustomSpeed");
        CHECK(merged_on_disk.find("// hand-tuned by author") != std::string::npos,
              "3-way CST re-import preserved '// hand-tuned by author' comment");

        size_t undo_cnt = 0;
        CHECK(df_undo_count(mod_eternal.c_str(), &undo_cnt) == 1 && undo_cnt >= 5u,
              "Transactional undo.journal recorded importer writes");

        assert_mod_passes_audit_and_coop_sim(&core, mod_eternal,
                                             "Re-imported CST-merged Eternal mod still passes 7-layer audit + co-op sim");
    }

    df_core_shutdown(&core);
    remove_tree_recursive(work_root);

    printf("importers_suite_test: %d check(s), %d failure(s)\n", g_checks, g_fails);
    return (g_fails == 0) ? 0 : 1;
}
