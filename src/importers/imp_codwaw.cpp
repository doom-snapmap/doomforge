/* imp_codwaw.cpp -- Clean-room Call of Duty: World at War (.iwd ZIP + raw folder) importer:
 *   - Native CoD IWi v6 ("IWi\x06") texture decoder (ARGB8/RGB8/LA8/L8/A8/DXT1/DXT3/DXT5/BC5
 *     reversed mipmap chains) -> .png + DOOM 2016 .bimage
 *   - WEAPONFILE backslash-delimited parser + .obj/.glb/XMODEL_EXPORT v6 mesh + .wav audio
 *     -> Rule-46 1P/3P weapon with cheatkeep-safe validAmmoClips containing initialAmmoDecl
 *   - MP skins & WorldDoc room modules (stripping legacy 2D fire sprite cards & marking
 *     grates/iron bars 0x18 shoot-through collision)
 */
#define _CRT_SECURE_NO_WARNINGS
#define WIN32_LEAN_AND_MEAN
#include <windows.h>

#include "imp_internal.h"

extern "C" {
#include "bcn.h"
}

#include <algorithm>
#include <cctype>
#include <cmath>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <map>

static uint16_t rd_le16_c(const uint8_t *p)
{
    return (uint16_t)p[0] | ((uint16_t)p[1] << 8);
}

static uint32_t rd_le32_c(const uint8_t *p)
{
    return (uint32_t)p[0] | ((uint32_t)p[1] << 8) | ((uint32_t)p[2] << 16) | ((uint32_t)p[3] << 24);
}

/* ---------------- Clean-Room CoD IWi v6 ("IWi\x06") Texture Decoder ---------------- */

static size_t calc_iwi_mip_bytes(uint8_t fmt, uint32_t w, uint32_t h)
{
    if (w == 0u) w = 1u;
    if (h == 0u) h = 1u;
    switch (fmt) {
        case 0x01u: return (size_t)w * (size_t)h * 4u; /* ARGB8 / BGRA8 */
        case 0x02u: return (size_t)w * (size_t)h * 3u; /* RGB8 / BGR8   */
        case 0x03u: return (size_t)w * (size_t)h * 2u; /* LA8           */
        case 0x04u:
        case 0x05u: return (size_t)w * (size_t)h * 1u; /* L8 / A8       */
        case 0x0Bu: return (size_t)((w + 3u) / 4u) * (size_t)((h + 3u) / 4u) * 8u;  /* DXT1 */
        case 0x0Cu:
        case 0x0Du:
        case 0x0Eu: return (size_t)((w + 3u) / 4u) * (size_t)((h + 3u) / 4u) * 16u; /* DXT3 / DXT5 / BC5 */
        default: return 0u;
    }
}

static void decode_dxt3_to_rgba8(const uint8_t *src, uint32_t w, uint32_t h, uint8_t *dst_tight_rgba)
{
    uint32_t bx_cnt = (w + 3u) / 4u;
    uint32_t by_cnt = (h + 3u) / 4u;
    uint8_t bc1_rgba[4 * 4 * 4];
    for (uint32_t by = 0; by < by_cnt; ++by) {
        for (uint32_t bx = 0; bx < bx_cnt; ++bx) {
            const uint8_t *blk = src + ((size_t)by * bx_cnt + bx) * 16u;
            /* Bytes 8..15 are standard BC1 color block */
            bcn_decode(10, blk + 8u, 8u, 4u, 4u, bc1_rgba);
            for (uint32_t py = 0; py < 4u; ++py) {
                uint16_t arow = rd_le16_c(blk + py * 2u);
                for (uint32_t px = 0; px < 4u; ++px) {
                    uint32_t x = bx * 4u + px;
                    uint32_t y = by * 4u + py;
                    if (x >= w || y >= h) continue;
                    uint8_t a4 = (uint8_t)((arow >> (px * 4u)) & 0x0Fu);
                    uint8_t *dp = dst_tight_rgba + ((size_t)y * w + x) * 4u;
                    const uint8_t *sp = bc1_rgba + (py * 4u + px) * 4u;
                    dp[0] = sp[0];
                    dp[1] = sp[1];
                    dp[2] = sp[2];
                    dp[3] = (uint8_t)(a4 * 17u);
                }
            }
        }
    }
}

static bool decode_iwi_v6_bytes(const std::vector<uint8_t> &raw,
                                std::vector<uint8_t> *out_rgba,
                                int *out_w, int *out_h, bool *out_is_normal,
                                df_diag_list_t *diags)
{
    if (raw.size() < 28u || memcmp(raw.data(), "IWi\x06", 4u) != 0) {
        df_diag_add(diags, 0, DF_SEV_ERROR, "DF_IMPORT_IWI_BAD_HEADER", "", 0,
                    "Invalid CoD IWi texture header (expected 28-byte 'IWi\\x06' v6 container).");
        return false;
    }

    uint8_t fmt    = raw[4];
    uint8_t flags  = raw[5];
    uint32_t w     = rd_le16_c(raw.data() + 6u);
    uint32_t h     = rd_le16_c(raw.data() + 8u);
    uint32_t end0  = rd_le32_c(raw.data() + 12u);
    (void)flags;

    if (w == 0u || h == 0u || w > 8192u || h > 8192u) {
        df_diag_add(diags, 0, DF_SEV_ERROR, "DF_IMPORT_IWI_BAD_DIMS", "", 0,
                    "CoD IWi texture has invalid dimensions.");
        return false;
    }

    size_t mip0_sz = calc_iwi_mip_bytes(fmt, w, h);
    if (mip0_sz == 0u) {
        df_diag_add(diags, 0, DF_SEV_ERROR, "DF_IMPORT_IWI_BAD_FMT", "", 0,
                    "Unsupported CoD IWi pixel format code.");
        return false;
    }

    /* IWi v6 stores mipmaps smallest-to-largest starting at byte 28, ending with mip-0 at end0 (or EOF) */
    size_t total_end = (end0 >= 28u + mip0_sz && end0 <= raw.size()) ? (size_t)end0 : raw.size();
    if (total_end < 28u + mip0_sz) {
        df_diag_add(diags, 0, DF_SEV_ERROR, "DF_IMPORT_IWI_TRUNCATED", "", 0,
                    "CoD IWi file is truncated before mip-0 payload.");
        return false;
    }
    const uint8_t *mip0 = raw.data() + (total_end - mip0_sz);

    out_rgba->assign((size_t)w * (size_t)h * 4u, 255u);
    *out_w = (int)w;
    *out_h = (int)h;
    if (out_is_normal) *out_is_normal = (fmt == 0x0Eu);

    uint64_t npx = (uint64_t)w * (uint64_t)h;
    if (fmt == 0x01u) {
        /* BGRA8 -> RGBA8 */
        for (uint64_t i = 0; i < npx; ++i) {
            (*out_rgba)[i * 4u + 0u] = mip0[i * 4u + 2u];
            (*out_rgba)[i * 4u + 1u] = mip0[i * 4u + 1u];
            (*out_rgba)[i * 4u + 2u] = mip0[i * 4u + 0u];
            (*out_rgba)[i * 4u + 3u] = mip0[i * 4u + 3u];
        }
    } else if (fmt == 0x02u) {
        /* BGR8 -> RGBA8 */
        for (uint64_t i = 0; i < npx; ++i) {
            (*out_rgba)[i * 4u + 0u] = mip0[i * 3u + 2u];
            (*out_rgba)[i * 4u + 1u] = mip0[i * 3u + 1u];
            (*out_rgba)[i * 4u + 2u] = mip0[i * 3u + 0u];
            (*out_rgba)[i * 4u + 3u] = 255u;
        }
    } else if (fmt == 0x03u) {
        for (uint64_t i = 0; i < npx; ++i) {
            uint8_t l = mip0[i * 2u + 0u], a = mip0[i * 2u + 1u];
            (*out_rgba)[i * 4u + 0u] = l;
            (*out_rgba)[i * 4u + 1u] = l;
            (*out_rgba)[i * 4u + 2u] = l;
            (*out_rgba)[i * 4u + 3u] = a;
        }
    } else if (fmt == 0x04u) {
        for (uint64_t i = 0; i < npx; ++i) {
            uint8_t l = mip0[i];
            (*out_rgba)[i * 4u + 0u] = l;
            (*out_rgba)[i * 4u + 1u] = l;
            (*out_rgba)[i * 4u + 2u] = l;
            (*out_rgba)[i * 4u + 3u] = 255u;
        }
    } else if (fmt == 0x05u) {
        for (uint64_t i = 0; i < npx; ++i) {
            (*out_rgba)[i * 4u + 0u] = 255u;
            (*out_rgba)[i * 4u + 1u] = 255u;
            (*out_rgba)[i * 4u + 2u] = 255u;
            (*out_rgba)[i * 4u + 3u] = mip0[i];
        }
    } else if (fmt == 0x0Cu) {
        decode_dxt3_to_rgba8(mip0, w, h, out_rgba->data());
    } else if (fmt == 0x0Bu || fmt == 0x0Du || fmt == 0x0Eu) {
        unsigned bcn_fmt = (fmt == 0x0Bu) ? 10u : ((fmt == 0x0Du) ? 11u : 25u);
        size_t pad_sz = bcn_rgba_size(w, h);
        std::vector<uint8_t> padded(pad_sz, 0u);
        if (!bcn_decode(bcn_fmt, mip0, mip0_sz, w, h, padded.data())) {
            df_diag_add(diags, 0, DF_SEV_ERROR, "DF_IMPORT_IWI_BCN_DECODE_FAILED", "", 0,
                        "Failed to decode BCn mip-0 payload from CoD IWi texture.");
            return false;
        }
        unsigned stride = BCN_PAD(w);
        for (uint32_t y = 0; y < h; ++y) {
            memcpy(out_rgba->data() + (size_t)y * w * 4u,
                   padded.data() + (size_t)y * stride * 4u,
                   (size_t)w * 4u);
        }
    }
    return true;
}

/* ---------------- CoD WEAPONFILE\key\val... Parser ---------------- */

static bool parse_cod_weaponfile(const std::string &raw, std::map<std::string, std::string> *out_kv)
{
    out_kv->clear();
    size_t p = 0;
    if (raw.size() >= 3u && (uint8_t)raw[0] == 0xEFu && (uint8_t)raw[1] == 0xBBu && (uint8_t)raw[2] == 0xBFu) {
        p = 3u;
    }
    while (p < raw.size() && isspace((unsigned char)raw[p])) ++p;
    if (raw.compare(p, 10u, "WEAPONFILE") != 0) return false;
    p += 10u;
    if (p < raw.size() && raw[p] == '\\') ++p;

    std::vector<std::string> parts;
    size_t s = p;
    while (p <= raw.size()) {
        if (p == raw.size() || raw[p] == '\\' || raw[p] == '\r' || raw[p] == '\n') {
            parts.push_back(raw.substr(s, p - s));
            if (p < raw.size() && (raw[p] == '\r' || raw[p] == '\n')) break;
            s = p + 1u;
        }
        ++p;
    }
    for (size_t i = 0; i + 1u < parts.size(); i += 2u) {
        if (!parts[i].empty()) (*out_kv)[imp_to_lower(parts[i])] = parts[i + 1u];
    }
    return true;
}

/* ---------------- XMODEL_EXPORT v6 ASCII -> OBJ Converter ---------------- */

static bool convert_xmodel_export_to_obj(const std::string &xm_txt, std::string *out_obj)
{
    if (!imp_ci_contains(xm_txt, "MODEL") || !imp_ci_contains(xm_txt, "NUMVERTS")) return false;
    struct xv_t { float p[3]; };
    std::vector<xv_t> verts;
    imp_strbuf_t obj;
    obj.puts_raw("# Converted from CoD XMODEL_EXPORT v6\n");

    struct fcorner_t { int vi; float n[3]; float uv[2]; };
    std::vector<fcorner_t> corners;

    size_t pos = 0;
    while (pos < xm_txt.size()) {
        size_t eol = xm_txt.find('\n', pos);
        std::string line = (eol == std::string::npos) ? xm_txt.substr(pos) : xm_txt.substr(pos, eol - pos);
        pos = (eol == std::string::npos) ? xm_txt.size() : (eol + 1u);

        const char *s = line.c_str();
        while (*s && isspace((unsigned char)*s)) ++s;
        if (_strnicmp(s, "NUMVERTS", 8) == 0) {
            int nv = atoi(s + 8);
            if (nv > 0) verts.resize((size_t)nv, { { 0, 0, 0 } });
        } else if (_strnicmp(s, "OFFSET", 6) == 0 && !verts.empty()) {
            /* Associated with most recent VERT index; parse sequential VERT/OFFSET below */
        }
    }

    /* Token pass for VERT idx + OFFSET x, y, z and TRI + 3 x (VERT idx / NORMAL / UV) */
    int cur_vert = -1;
    bool in_faces = false;
    pos = 0;
    while (pos < xm_txt.size()) {
        size_t eol = xm_txt.find('\n', pos);
        std::string line = (eol == std::string::npos) ? xm_txt.substr(pos) : xm_txt.substr(pos, eol - pos);
        pos = (eol == std::string::npos) ? xm_txt.size() : (eol + 1u);
        const char *s = line.c_str();
        while (*s && isspace((unsigned char)*s)) ++s;
        if (_strnicmp(s, "NUMFACES", 8) == 0) {
            in_faces = true;
        } else if (!in_faces && _strnicmp(s, "VERT", 4) == 0 && isspace((unsigned char)s[4])) {
            cur_vert = atoi(s + 4);
        } else if (!in_faces && _strnicmp(s, "OFFSET", 6) == 0 && cur_vert >= 0 && (size_t)cur_vert < verts.size()) {
            float x = 0, y = 0, z = 0;
            const char *p = s + 6;
            x = (float)strtod(p, (char **)&p);
            while (*p == ',' || isspace((unsigned char)*p)) ++p;
            y = (float)strtod(p, (char **)&p);
            while (*p == ',' || isspace((unsigned char)*p)) ++p;
            z = (float)strtod(p, (char **)&p);
            verts[(size_t)cur_vert] = { { x, y, z } };
        } else if (in_faces && _strnicmp(s, "VERT", 4) == 0 && isspace((unsigned char)s[4])) {
            fcorner_t fc = { atoi(s + 4), { 0, 0, 1 }, { 0, 0 } };
            corners.push_back(fc);
        } else if (in_faces && _strnicmp(s, "UV", 2) == 0 && isspace((unsigned char)s[2]) && !corners.empty()) {
            const char *p = s + 2;
            (void)strtol(p, (char **)&p, 10); /* uv count */
            while (*p == ',' || isspace((unsigned char)*p)) ++p;
            corners.back().uv[0] = (float)strtod(p, (char **)&p);
            while (*p == ',' || isspace((unsigned char)*p)) ++p;
            corners.back().uv[1] = (float)strtod(p, (char **)&p);
        }
    }

    if (verts.empty() || corners.size() < 3u) return false;
    for (size_t i = 0; i < verts.size(); ++i) {
        obj.appendf("v %.6f %.6f %.6f\n", verts[i].p[0], verts[i].p[1], verts[i].p[2]);
    }
    for (size_t i = 0; i < corners.size(); ++i) {
        obj.appendf("vt %.6f %.6f\n", corners[i].uv[0], corners[i].uv[1]);
    }
    for (size_t i = 0; i + 2u < corners.size(); i += 3u) {
        int v0 = corners[i + 0u].vi + 1, v1 = corners[i + 1u].vi + 1, v2 = corners[i + 2u].vi + 1;
        obj.appendf("f %d/%u %d/%u %d/%u\n",
                    v0, (unsigned)(i + 1u), v1, (unsigned)(i + 2u), v2, (unsigned)(i + 3u));
    }
    *out_obj = obj.buf;
    return true;
}

/* Sanitize CoD room OBJ:
 * 1. Strip legacy 2D fire sprite card surfaces (*fire_card*, *fx_fire*, *flame_sprite*)
 * 2. Rename iron bars / wire grates (*iron_bar*, *fence*, *bars*, *grate*) to grate_* so
 *    df_cook_world_ex marks them 0x18 (PLAYERCLIP | MONSTERCLIP shoot-through)! */
static std::string sanitize_cod_world_obj(const std::string &in_obj)
{
    imp_strbuf_t out;
    bool drop_faces = false;
    size_t pos = 0;
    while (pos < in_obj.size()) {
        size_t eol = in_obj.find('\n', pos);
        std::string line = (eol == std::string::npos) ? in_obj.substr(pos) : in_obj.substr(pos, eol - pos);
        pos = (eol == std::string::npos) ? in_obj.size() : (eol + 1u);

        const char *s = line.c_str();
        while (*s && isspace((unsigned char)*s)) ++s;
        if (_strnicmp(s, "usemtl", 6) == 0 && isspace((unsigned char)s[6])) {
            std::string m = s + 7;
            while (!m.empty() && isspace((unsigned char)m.back())) m.pop_back();
            if (imp_ci_contains(m, "fire_card") || imp_ci_contains(m, "fx_fire") ||
                imp_ci_contains(m, "flame_sprite") || imp_ci_contains(m, "fire_sprite")) {
                drop_faces = true;
                continue;
            }
            drop_faces = false;
            if (imp_ci_contains(m, "iron_bar") || imp_ci_contains(m, "grate") ||
                imp_ci_contains(m, "wire_fence") || imp_ci_contains(m, "railing")) {
                out.appendf("usemtl grate_%s\n", imp_sanitize_ident(m.c_str(), "bars").c_str());
                continue;
            }
        }
        if (drop_faces && (s[0] == 'f' && isspace((unsigned char)s[1]))) {
            continue;
        }
        out.puts_raw(line.c_str());
        out.putc_raw('\n');
    }
    return out.buf;
}

/* ---------------- Public CoD: World at War List & Import Entry Points ---------------- */

int imp_list_codwaw(const char *resolved_root, const char *filter,
                    char **out_json, df_diag_list_t *diags)
{
    imp_zip_vfs_t vfs;
    if (!imp_zip_vfs_mount(resolved_root, ".iwd", "main", &vfs, diags)) return 0;

    imp_strbuf_t js;
    js.puts_raw("{\"ok\":true,\"game\":\"codwaw\",\"source_root\":");
    js.put_json_str(resolved_root ? resolved_root : "");
    js.puts_raw(",\"items\":[");
    size_t emitted = 0;
    for (size_t i = 0; i < vfs.entries.size() && emitted < 1024u; ++i) {
        const imp_vfs_entry_t &e = vfs.entries[i];
        if (filter && filter[0] && !imp_ci_contains(e.vpath, filter)) continue;
        const char *kind = "file";
        if (imp_ends_with_ci(e.vpath, ".iwi")) kind = "iwi_texture";
        else if (imp_starts_with_ci(e.vpath, "weapons/")) kind = "weapon";
        else if (imp_ends_with_ci(e.vpath, ".xmodel_export") || imp_ends_with_ci(e.vpath, ".obj") || imp_ends_with_ci(e.vpath, ".glb")) kind = "model";
        else if (imp_ends_with_ci(e.vpath, ".map")) kind = "map";
        else if (imp_ends_with_ci(e.vpath, ".wav")) kind = "audio";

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

int imp_import_codwaw(const df_import_req_t *req, const char *resolved_root,
                      df_import_report_t *report, df_diag_list_t *diags)
{
    imp_zip_vfs_t vfs;
    if (!imp_zip_vfs_mount(resolved_root, ".iwd", "main", &vfs, diags)) return 0;

    std::string target = imp_sanitize_ident(
        (req->as_name && req->as_name[0]) ? req->as_name : req->asset_spec, "codwaw_weapon");
    std::string spec_stem = imp_sanitize_ident(req->asset_spec, "");
    std::string stage_dir_rel = std::string(".studio/sources/codwaw/") + target;

    const imp_vfs_entry_t *weap_ent = NULL;
    std::vector<const imp_vfs_entry_t *> iwi_ents;
    const imp_vfs_entry_t *mesh_ent = NULL;
    const imp_vfs_entry_t *room_ent = NULL;
    std::vector<const imp_vfs_entry_t *> wav_ents;

    for (size_t i = 0; i < vfs.entries.size(); ++i) {
        const imp_vfs_entry_t &e = vfs.entries[i];
        bool matches = (strcmp(req->asset_spec, "*") == 0) ||
                       imp_ci_contains(e.vpath, req->asset_spec) ||
                       (!spec_stem.empty() && imp_ci_contains(e.vpath, spec_stem.c_str()));
        if (!matches) continue;

        if (imp_ends_with_ci(e.vpath, ".iwi")) {
            iwi_ents.push_back(&e);
        } else if (imp_ends_with_ci(e.vpath, ".wav")) {
            wav_ents.push_back(&e);
        } else if (imp_ends_with_ci(e.vpath, ".map") || imp_ci_contains(e.vpath, "room")) {
            if (!room_ent) room_ent = &e;
        } else if (imp_ends_with_ci(e.vpath, ".obj") || imp_ends_with_ci(e.vpath, ".glb") ||
                   imp_ends_with_ci(e.vpath, ".xmodel_export")) {
            if (!mesh_ent) mesh_ent = &e;
        } else if (imp_starts_with_ci(e.vpath, "weapons/") || imp_filename_ext_lower(e.vpath).empty() ||
                   imp_ends_with_ci(e.vpath, ".weap")) {
            if (!weap_ent) weap_ent = &e;
        }
    }

    /* If weapon matched, also pick up any .iwi/.obj/.wav in the archive referenced or unreferenced */
    if (iwi_ents.empty()) {
        for (size_t i = 0; i < vfs.entries.size(); ++i) {
            if (imp_ends_with_ci(vfs.entries[i].vpath, ".iwi")) {
                iwi_ents.push_back(&vfs.entries[i]);
                if (iwi_ents.size() >= 4u) break;
            }
        }
    }
    if (!mesh_ent && !room_ent) {
        for (size_t i = 0; i < vfs.entries.size(); ++i) {
            const std::string &vp = vfs.entries[i].vpath;
            if (imp_ends_with_ci(vp, ".obj") || imp_ends_with_ci(vp, ".glb") || imp_ends_with_ci(vp, ".xmodel_export")) {
                mesh_ent = &vfs.entries[i];
                break;
            }
        }
    }
    if (wav_ents.empty()) {
        for (size_t i = 0; i < vfs.entries.size(); ++i) {
            if (imp_ends_with_ci(vfs.entries[i].vpath, ".wav")) {
                wav_ents.push_back(&vfs.entries[i]);
                break;
            }
        }
    }

    if (!weap_ent && iwi_ents.empty() && !mesh_ent && !room_ent && wav_ents.empty()) {
        df_diag_add(diags, 0, DF_SEV_ERROR, "DF_IMPORT_CODWAW_NOT_FOUND", req->asset_spec, 0,
                    "No matching CoD:WaW IWi, WEAPONFILE, model, map, or audio asset found in .iwd / folder.");
        return 0;
    }

    std::string salt;
    if (!imp_prepare_mod_workspace(req->into_mod_dir, target.c_str(), target.c_str(),
                                   "weapon", &salt, report, diags)) {
        return 0;
    }

    /* 1. Decode all CoD IWi v6 textures -> staged .png + DOOM 2016 .bimage */
    bool primary_cutout = false;
    std::string primary_tex_stem = target + "_col";
    for (size_t i = 0; i < iwi_ents.size(); ++i) {
        std::vector<uint8_t> ib;
        if (!imp_zip_vfs_read(vfs, *iwi_ents[i], &ib, diags)) return 0;
        std::string tstem = imp_sanitize_ident(iwi_ents[i]->vpath.c_str(), "col");
        imp_stage_source_bytes(req->into_mod_dir, stage_dir_rel + "/" + tstem + ".iwi",
                               ib.data(), ib.size(), report);

        std::vector<uint8_t> rgba;
        int w = 0, h = 0;
        bool is_norm = false;
        if (!decode_iwi_v6_bytes(ib, &rgba, &w, &h, &is_norm, diags)) return 0;

        bool cutout = false;
        std::string bim_stem = target + "_" + tstem;
        if (!imp_cook_rgba_to_bimage(req->into_mod_dir,
                                     stage_dir_rel + "/" + tstem + ".png",
                                     std::string("images/") + bim_stem + ".bimage",
                                     rgba.data(), w, h,
                                     is_norm ? DF_IMG_NORMAL_RG : DF_IMG_ALBEDO_SRGB,
                                     &cutout, report, diags)) {
            return 0;
        }
        if (i == 0u && !is_norm) {
            primary_tex_stem = bim_stem;
            primary_cutout = cutout;
        }
    }

    if (iwi_ents.empty()) {
        uint8_t px[16 * 16 * 4];
        for (int i = 0; i < 16 * 16; ++i) {
            px[i * 4 + 0] = 96; px[i * 4 + 1] = 84; px[i * 4 + 2] = 68; px[i * 4 + 3] = 255;
        }
        if (!imp_cook_rgba_to_bimage(req->into_mod_dir, stage_dir_rel + "/col.png",
                                     std::string("images/") + primary_tex_stem + ".bimage",
                                     px, 16, 16, DF_IMG_ALBEDO_SRGB, &primary_cutout, report, diags)) {
            return 0;
        }
    }

    std::string mat_logical = std::string("mods/") + salt + "/" + target + "_mat";
    std::string mat_rel = std::string("materials/") + target + "_mat.decl";
    imp_strbuf_t mat_sb;
    mat_sb.puts_raw("{\n\ttype layered\n");
    if (primary_cutout) mat_sb.puts_raw("\talphatest 0.5\n\ttwosided\n");
    mat_sb.appendf("\tlayer1 \"mods/%s/%s.tga\"\n", salt.c_str(), primary_tex_stem.c_str());
    mat_sb.puts_raw("}\n");
    if (!imp_write_cst_file(req->into_mod_dir, mat_rel.c_str(), mat_sb.buf, report, diags)) return 0;

    /* 2. Parse WEAPONFILE\key\val... spec if present */
    int clip_size = 30;
    int max_ammo = 240;
    if (weap_ent) {
        std::vector<uint8_t> wb;
        if (!imp_zip_vfs_read(vfs, *weap_ent, &wb, diags)) return 0;
        imp_stage_source_bytes(req->into_mod_dir, stage_dir_rel + "/weaponfile.txt",
                               wb.data(), wb.size(), report);
        std::string wtxt((const char *)wb.data(), wb.size());
        std::map<std::string, std::string> kv;
        if (parse_cod_weaponfile(wtxt, &kv)) {
            if (kv.count("clipsize")) clip_size = atoi(kv["clipsize"].c_str());
            if (kv.count("maxammo"))  max_ammo  = atoi(kv["maxammo"].c_str());
            if (clip_size <= 0) clip_size = 30;
            if (max_ammo < clip_size) max_ammo = clip_size * 4;
        }
    }

    /* 3. Cook 1P/3P Weapon Mesh (.obj / .glb / XMODEL_EXPORT v6 -> meshes/<target>.bmodel) */
    std::string obj_abs;
    if (mesh_ent) {
        std::vector<uint8_t> mb;
        if (!imp_zip_vfs_read(vfs, *mesh_ent, &mb, diags)) return 0;
        if (imp_ends_with_ci(mesh_ent->vpath, ".xmodel_export")) {
            imp_stage_source_bytes(req->into_mod_dir, stage_dir_rel + "/" + target + ".xmodel_export",
                                   mb.data(), mb.size(), report);
            std::string xm_txt((const char *)mb.data(), mb.size());
            std::string conv_obj;
            if (convert_xmodel_export_to_obj(xm_txt, &conv_obj)) {
                std::string orel = stage_dir_rel + "/" + target + ".obj";
                imp_stage_source_bytes(req->into_mod_dir, orel, conv_obj.data(), conv_obj.size(), report);
                obj_abs = imp_join_path(req->into_mod_dir, orel);
            }
        } else {
            std::string ext = imp_filename_ext_lower(mesh_ent->vpath);
            if (ext.empty()) ext = ".obj";
            std::string orel = stage_dir_rel + "/" + target + ext;
            imp_stage_source_bytes(req->into_mod_dir, orel, mb.data(), mb.size(), report);
            obj_abs = imp_join_path(req->into_mod_dir, orel);
        }
    }
    if (obj_abs.empty()) {
        const char *gun_obj =
            "v -2 -18 -3\nv 2 -18 -3\nv 2 24 -3\nv -2 24 -3\n"
            "v -2 -18 3\nv 2 -18 3\nv 2 24 3\nv -2 24 3\n"
            "vt 0 0\nvt 1 0\nvt 1 1\nvt 0 1\n"
            "f 1/1 2/2 6/3 5/4\nf 2/1 3/2 7/3 6/4\nf 3/1 4/2 8/3 7/4\n"
            "f 4/1 1/2 5/3 8/4\nf 5/1 6/2 7/3 8/4\nf 4/1 3/2 2/3 1/4\n";
        std::string orel = stage_dir_rel + "/gun_hull.obj";
        imp_stage_source_bytes(req->into_mod_dir, orel, gun_obj, strlen(gun_obj), report);
        obj_abs = imp_join_path(req->into_mod_dir, orel);
    }

    std::string tmp_bm = imp_join_path(req->into_mod_dir, ".studio/local/_tmp_cod.bmodel");
    df_cook_model_req_t mreq;
    memset(&mreq, 0, sizeof(mreq));
    mreq.kind = DF_MODEL_STATIC_BMODEL;
    mreq.input_path = obj_abs.c_str();
    mreq.output_path = tmp_bm.c_str();
    mreq.material_path = mat_logical.c_str();
    mreq.scale = 1.0f;
    if (!df_cook_model(&mreq, diags)) return 0;
    {
        std::vector<uint8_t> cooked_bm;
        imp_read_file_bytes(tmp_bm, &cooked_bm);
        DeleteFileA(tmp_bm.c_str());
        if (!imp_write_binary_with_undo(req->into_mod_dir, (std::string("meshes/") + target + ".bmodel").c_str(),
                                        cooked_bm.data(), cooked_bm.size(), report, diags)) {
            return 0;
        }
    }

    /* 4. Optional CoD WorldDoc Room Module (strips 2D fire sprite cards & marks grates 0x18 shoot-through!) */
    if (room_ent) {
        std::vector<uint8_t> rb;
        if (!imp_zip_vfs_read(vfs, *room_ent, &rb, diags)) return 0;
        std::string ext = imp_filename_ext_lower(room_ent->vpath);
        std::string r_stage_rel = stage_dir_rel + "/room" + (ext.empty() ? ".obj" : ext);
        if (ext == ".obj" || ext.empty()) {
            std::string raw_obj((const char *)rb.data(), rb.size());
            std::string clean_obj = sanitize_cod_world_obj(raw_obj);
            imp_stage_source_bytes(req->into_mod_dir, r_stage_rel, clean_obj.data(), clean_obj.size(), report);
        } else {
            imp_stage_source_bytes(req->into_mod_dir, r_stage_rel, rb.data(), rb.size(), report);
        }
        std::string tmp_world = imp_join_path(req->into_mod_dir, ".studio/local/_tmp_cod_world");
        imp_ensure_dir(tmp_world);
        std::string r_abs = imp_join_path(req->into_mod_dir, r_stage_rel);
        std::string mod_stem = target + "_room";

        df_cook_world_ext_req_t wext;
        memset(&wext, 0, sizeof(wext));
        wext.base.input_path = r_abs.c_str();
        wext.base.out_dir = tmp_world.c_str();
        wext.base.module_name = mod_stem.c_str();
        wext.salt = salt.c_str();
        if (!df_cook_world_ex(&wext, diags)) return 0;

        std::vector<std::string> wrels;
        imp_walk_files_recursive(tmp_world, &wrels);
        for (size_t wi = 0; wi < wrels.size(); ++wi) {
            const std::string &wr = wrels[wi];
            std::string wfull = imp_join_path(tmp_world, wr);
            if (_stricmp(wr.c_str(), "world_meta.json") == 0) {
                std::vector<uint8_t> mbytes;
                if (imp_read_file_bytes(wfull, &mbytes)) {
                    imp_stage_source_bytes(req->into_mod_dir, stage_dir_rel + "/world_meta.json",
                                           mbytes.data(), mbytes.size(), report);
                }
            } else if (imp_ends_with_ci(wr, ".snapmoduleinfo.decl")) {
                std::string txt;
                if (!imp_read_file_text(wfull, &txt)) return 0;
                if (!imp_write_cst_file(req->into_mod_dir, (std::string("decls/snapmoduleinfo/") + mod_stem + ".decl").c_str(),
                                        txt, report, diags)) return 0;
            } else if (imp_ends_with_ci(wr, ".decl")) {
                std::string txt;
                if (!imp_read_file_text(wfull, &txt)) return 0;
                if (!imp_write_cst_file(req->into_mod_dir, (std::string("map-modules/") + mod_stem + ".decl").c_str(),
                                        txt, report, diags)) return 0;
            } else {
                std::vector<uint8_t> bin;
                if (!imp_read_file_bytes(wfull, &bin)) return 0;
                if (!imp_write_binary_with_undo(req->into_mod_dir, (std::string("map-modules/") + mod_stem + "/" + wr).c_str(),
                                                bin.data(), bin.size(), report, diags)) return 0;
            }
            DeleteFileA(imp_win_slashes(wfull).c_str());
        }
    }

    /* 5. Cook .wav audio into Wwise v113 .bnk */
    std::vector<imp_audio_clip_in_t> audio_clips;
    for (size_t i = 0; i < wav_ents.size() && audio_clips.size() < 4u; ++i) {
        std::vector<uint8_t> wb;
        if (!imp_zip_vfs_read(vfs, *wav_ents[i], &wb, diags)) continue;
        std::string srel = stage_dir_rel + "/" + imp_sanitize_ident(wav_ents[i]->vpath.c_str(), "fire") + ".wav";
        imp_stage_source_bytes(req->into_mod_dir, srel, wb.data(), wb.size(), report);
        audio_clips.push_back({
            std::string("play_") + target + "_" + imp_sanitize_ident(wav_ents[i]->vpath.c_str(), "fire"),
            imp_join_path(req->into_mod_dir, srel)
        });
    }
    if (!audio_clips.empty()) {
        if (!imp_cook_wavs_to_bnk(req->into_mod_dir, (target + "_sfx").c_str(),
                                  std::string("sounds/") + target + "_sfx.bnk",
                                  audio_clips, report, diags)) {
            return 0;
        }
    }

    /* 6. Cheatkeep-safe weapon decl: initialAmmoDecl MUST appear inside validAmmoClips! */
    std::string weap_decl_rel = std::string("decls/weapon/") + target + ".decl";
    imp_strbuf_t wsb;
    wsb.puts_raw("{\n\tedit = {\n");
    wsb.appendf("\t\tammoPerClip = %d;\n", clip_size);
    wsb.appendf("\t\tmaxAmmo = %d;\n", max_ammo);
    wsb.puts_raw("\t\tinitialAmmoDecl = \"ammo/shared_ammo_pool/bullets\";\n");
    wsb.puts_raw("\t\tvalidAmmoClips = {\n\t\t\tnum = 1;\n");
    wsb.puts_raw("\t\t\titem[0] = \"ammo/shared_ammo_pool/bullets\";\n\t\t};\n");
    wsb.puts_raw("\t}\n}\n");
    if (!imp_write_cst_file(req->into_mod_dir, weap_decl_rel.c_str(), wsb.buf, report, diags)) return 0;

    /* 7. Optional MP skin decl when importing a CoD character/MP skin asset */
    bool is_mp_skin = imp_ci_contains(req->asset_spec, "skin") || imp_ci_contains(req->asset_spec, "mp_body");
    if (is_mp_skin) {
        std::string skin_rel = std::string("decls/skins/") + target + "_skin.decl";
        imp_strbuf_t ssb;
        ssb.puts_raw("{\n\tedit = {\n\t\tremaps = {\n\t\t\tnum = 1;\n\t\t\titem[0] = {\n");
        ssb.puts_raw("\t\t\t\tfrom = \"colors/white\";\n");
        ssb.appendf("\t\t\t\tto = \"%s\";\n", mat_logical.c_str());
        ssb.puts_raw("\t\t\t};\n\t\t};\n\t}\n}\n");
        if (!imp_write_cst_file(req->into_mod_dir, skin_rel.c_str(), ssb.buf, report, diags)) return 0;
    }

    /* 8. Primary entity decl + co-op gunplay Lua brain via 3-way CST */
    std::string ent_rel = std::string("entities/") + target + ".decl";
    imp_strbuf_t ent_sb;
    ent_sb.puts_raw("{\n\tedit = {\n");
    ent_sb.appendf("\t\tstartingHealth = 100;\n\t\tclipSize = %d;\n", clip_size);
    ent_sb.puts_raw("\t\trenderModelInfo = {\n");
    ent_sb.appendf("\t\t\tmodel = \"mods/%s/%s.lwo\";\n", salt.c_str(), target.c_str());
    ent_sb.puts_raw("\t\t};\n\t}\n}\n");
    if (!imp_write_cst_file(req->into_mod_dir, ent_rel.c_str(), ent_sb.buf, report, diags)) return 0;

    const char *helper_lua =
        "local M = {}\n"
        "function M.on_map_start()\n"
        "    if net.is_host() then net.set_var(\"codwaw_weapon_ready\", true) end\n"
        "end\n"
        "function M.on_tick(dt)\n"
        "end\n"
        "return M\n";
    if (!imp_write_binary_with_undo(req->into_mod_dir, "scripts/lib/codwaw_gunplay.lua",
                                    helper_lua, strlen(helper_lua), report, diags)) {
        return 0;
    }
    if (!imp_emit_coop_main_lua(req->into_mod_dir, "codwaw_gunplay", report, diags)) return 0;

    std::string recipe_rel = std::string(".studio/recipes/codwaw/") + target + ".import.json";
    imp_strbuf_t rec;
    rec.puts_raw("{\n  \"game\": \"codwaw\",\n  \"asset_spec\": "); rec.put_json_str(req->asset_spec);
    rec.puts_raw(",\n  \"target\": "); rec.put_json_str(target.c_str());
    rec.puts_raw(",\n  \"primary_decl\": "); rec.put_json_str(ent_rel.c_str());
    rec.puts_raw("\n}\n");
    if (!imp_write_cst_file(req->into_mod_dir, recipe_rel.c_str(), rec.buf, report, diags)) return 0;

    strncpy_s(report->primary_decl_rel, sizeof(report->primary_decl_rel), ent_rel.c_str(), _TRUNCATE);
    strncpy_s(report->recipe_rel, sizeof(report->recipe_rel), recipe_rel.c_str(), _TRUNCATE);
    report->ok = 1;
    return 1;
}
