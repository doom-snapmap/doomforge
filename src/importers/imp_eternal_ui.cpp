/* imp_eternal_ui.cpp -- Clean-room cross-game UI & HUD catalog and real asset extractor for:
 *   - DOOM Eternal (IDCL v12 + Oodle Kraken + BIM v21 + .streamdb):
 *       cswf (v8 & v9 idSWFResource), font (idFont SDF + glyph table), UI atlases/icons,
 *       reticles (weaponreticleswfinfo & *reticle*), and GUI material2 decls.
 *   - DOOM: The Dark Ages (IDCL v13 + BIM v21 UI textures/icons/fonts)
 *   - DOOM 3 (.pk4 / loose UI textures, crosshairs, and .gui assets)
 *   - DOOM 2016 stock (.bimage / .bswf inspection & re-hosting)
 *   - Raw SWF / BSW v23 (.swf FWS/CWS and .bswf files)
 *
 * Binary grammars for Eternal cswf and idFont verified against /DOOMEternalx64vk.25216728.exe
 * (idSWFResource::Construct @ 0x14183c910, idSWFSprite::Read @ 0x141866910,
 * idFont::Construct @ 0x141802050, glyph reader @ 0x141802c10).
 * Zero copyrighted bytes or codec binaries are embedded; extracted sources stage strictly under
 * <mod_dir>/.studio/sources/. Pure 7-bit ASCII.
 */
#define _CRT_SECURE_NO_WARNINGS
#define WIN32_LEAN_AND_MEAN
#ifndef NOMINMAX
#define NOMINMAX
#endif
#include <windows.h>

#include "imp_idcl.h"
#include "../cook/swf/swf_internal.h"

#include <algorithm>
#include <cctype>
#include <cmath>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <set>

namespace {

uint16_t be16(const uint8_t *p) { return (uint16_t)(((uint16_t)p[0] << 8) | p[1]); }
int16_t  be16s(const uint8_t *p) { return (int16_t)be16(p); }
uint32_t be32(const uint8_t *p) {
    return ((uint32_t)p[0] << 24) | ((uint32_t)p[1] << 16) | ((uint32_t)p[2] << 8) | (uint32_t)p[3];
}
uint32_t le32(const uint8_t *p) {
    return (uint32_t)p[0] | ((uint32_t)p[1] << 8) | ((uint32_t)p[2] << 16) | ((uint32_t)p[3] << 24);
}
uint16_t le16(const uint8_t *p) { return (uint16_t)p[0] | ((uint16_t)p[1] << 8); }
float bef32(const uint8_t *p) {
    uint32_t u = be32(p);
    float f = 0.0f;
    memcpy(&f, &u, 4);
    return f;
}

std::string strip_dollar_opts(const std::string &name)
{
    size_t d = name.find('$');
    return (d == std::string::npos) ? name : name.substr(0, d);
}

std::string strip_extension(const std::string &path)
{
    std::string clean = strip_dollar_opts(path);
    size_t sl = clean.find_last_of('/');
    size_t dot = clean.find_last_of('.');
    if (dot != std::string::npos && (sl == std::string::npos || dot > sl)) {
        return clean.substr(0, dot);
    }
    return clean;
}

std::string make_short_hud_slug(const char *raw, const char *fallback)
{
    std::string s = imp_sanitize_ident(raw, fallback);
    if (s.size() > 28u) {
        /* Preserve tail uniqueness while staying well inside SH_HUD_KEY_CAP */
        uint32_t h = 2166136261u;
        for (unsigned char c : s) h = (h ^ c) * 16777619u;
        char suf[12];
        snprintf(suf, sizeof(suf), "_%04x", (unsigned)(h & 0xFFFFu));
        s = s.substr(s.size() - 23u) + suf;
        if (!s.empty() && s[0] == '_') s[0] = 'u';
    }
    return s;
}

std::string human_title_from_slug(const std::string &slug)
{
    std::string out = slug;
    for (size_t i = 0; i < out.size(); ++i) {
        if (out[i] == '_' || out[i] == '-') out[i] = ' ';
        else if (i == 0 || out[i - 1] == ' ') out[i] = (char)toupper((unsigned char)out[i]);
    }
    return out.empty() ? std::string("Imported UI") : out;
}

bool is_full_idcl_install_root(const char *resolved_root)
{
    if (!resolved_root || !resolved_root[0]) return false;
    if (!imp_dir_exists(resolved_root)) return false;
    return imp_file_exists(imp_join_path(resolved_root, "base\\gameresources.resources")) ||
           imp_file_exists(imp_join_path(resolved_root, "gameresources.resources"));
}

const char *classify_doom3_ui_category(const std::string &vpath)
{
    std::string low = imp_to_lower(imp_norm_slashes(vpath));
    std::string ext = imp_filename_ext_lower(low);
    if (ext == ".gui") return "swf";
    if (ext == ".dat" && imp_starts_with_ci(low, "fonts/")) return "font";
    if (ext != ".tga" && ext != ".png" && ext != ".dds" && ext != ".jpg") return "";
    if (imp_ci_contains(low, "crosshair") || imp_ci_contains(low, "reticle")) return "reticle";
    if (imp_starts_with_ci(low, "guis/assets/") ||
        imp_starts_with_ci(low, "textures/guis/") ||
        imp_starts_with_ci(low, "ui/") ||
        imp_starts_with_ci(low, "gfx/guis/") ||
        imp_ci_contains(low, "/hud")) {
        return imp_ci_contains(low, "atlas") ? "atlas" : "icon";
    }
    return "";
}

bool emit_hud_rgba_material(const char *mod_dir, const char *game_tag, const std::string &slug,
                            const uint8_t *rgba, int w, int h, bool emit_crosshair,
                            df_import_report_t *rep, df_import_ui_report_t *ui_rep,
                            df_diag_list_t *diags)
{
    if (!rgba || w <= 0 || h <= 0) {
        df_diag_add(diags, 0, DF_SEV_ERROR, "DF_IMPORT_UI_EMPTY_IMAGE", slug.c_str(), 0,
                    "Decoded UI image has invalid dimensions.");
        return false;
    }

    std::string stage_png_rel = std::string(".studio/sources/") + game_tag + "/" + slug + "/" + slug + ".png";
    std::string bim_rel = "images/hud/" + slug + ".bimage";
    bool is_cutout = false;
    if (!imp_cook_rgba_to_bimage(mod_dir, stage_png_rel, bim_rel, rgba, w, h,
                                 DF_IMG_UI_DXT5, &is_cutout, rep, diags)) {
        return false;
    }

    std::string mat_rel = "materials/hud/" + slug + ".decl";
    std::string mat_logical = "materials/hud/" + slug;
    imp_strbuf_t msb;
    msb.puts_raw("{\n\tstageprogram\tguiblend\n");
    msb.appendf("\ttransmap\t\"images/hud/%s.tga\"\n}\n", slug.c_str());
    if (!imp_write_cst_file(mod_dir, mat_rel.c_str(), msb.buf, rep, diags)) {
        return false;
    }

    ui_rep->width = w;
    ui_rep->height = h;
    strncpy_s(ui_rep->material_path, sizeof(ui_rep->material_path), mat_logical.c_str(), _TRUNCATE);
    strncpy_s(ui_rep->image_rel, sizeof(ui_rep->image_rel), bim_rel.c_str(), _TRUNCATE);

    if (emit_crosshair) {
        std::string ch_rel = "player/crosshairs/" + slug + ".decl";
        std::string title = human_title_from_slug(slug);
        imp_strbuf_t csb;
        csb.puts_raw("{\n\ttype crosshair\n");
        csb.appendf("\tname \"%s\"\n", title.c_str());
        csb.appendf("\tmaterial \"%s\"\n", mat_logical.c_str());
        csb.puts_raw("\tsize 48\n}\n");
        if (!imp_write_cst_file(mod_dir, ch_rel.c_str(), csb.buf, rep, diags)) {
            return false;
        }
        strncpy_s(ui_rep->crosshair_rel, sizeof(ui_rep->crosshair_rel), ch_rel.c_str(), _TRUNCATE);
    }
    return true;
}

/* ---------------- Eternal cswf (v8 & v9 idSWFResource) Parser ---------------- */

struct CswfImageSub {
    int char_id = 0;
    std::string material_name;
    uint32_t w = 0, h = 0, ox = 0, oy = 0;
    float channel_scale[4] = { 1.0f, 1.0f, 1.0f, 1.0f };
};

struct CswfTriShape {
    int char_id = 0;
    float bounds[4] = { 0, 0, 0, 0 };
    struct FillMesh {
        uint8_t style_type = 0;
        uint8_t rgba[4] = { 255, 255, 255, 255 };
        uint16_t bitmap_id = 0xFFFFu;
        std::vector<df_swf::Vec2> verts;
        std::vector<uint16_t> indices;
    };
    std::vector<FillMesh> fills;
};

struct CswfEditText {
    int char_id = 0;
    float bounds[4] = { 0, 0, 0, 0 };
    uint16_t font_height = 240;
    uint8_t rgba[4] = { 255, 255, 255, 255 };
    std::string variable;
    std::string initial_text;
};

struct CswfSpriteSummary {
    int char_id = -1; /* -1 = mainsprite */
    uint16_t frame_count = 1;
    uint32_t command_count = 0;
    std::string linkage_class;
    std::vector<std::pair<uint32_t, std::string>> labels;
    struct PlacedCmd {
        uint32_t tag = 0;
        std::vector<uint8_t> payload;
    };
    std::vector<PlacedCmd> commands;
};

struct CswfParsed {
    uint8_t flags = 0;
    float frame_w = 1280.0f;
    float frame_h = 720.0f;
    uint16_t frame_rate = 0x3C00u;
    float swf_version = 3.0f;
    uint8_t has_pack_image = 0;
    uint32_t pack_w = 0;
    uint32_t pack_h = 0;
    uint32_t dict_count = 0;
    uint32_t count_by_kind[8] = { 0 };
    size_t abc_bytes = 0;
    CswfSpriteSummary main_sprite;
    std::vector<CswfImageSub> images;
    std::vector<CswfTriShape> shapes;
    std::vector<CswfSpriteSummary> sprites;
    std::vector<CswfEditText> edit_texts;
};

bool read_idstr_le(const uint8_t *b, size_t n, size_t &pos, std::string &out)
{
    if (pos + 4u > n) return false;
    uint32_t sl = le32(b + pos);
    pos += 4u;
    if (sl > n - pos) return false;
    out.assign((const char *)(b + pos), sl);
    pos += sl;
    return true;
}

bool parse_cswf_sprite(const uint8_t *b, size_t n, size_t &pos, uint32_t res_version,
                       int char_id, CswfSpriteSummary &out)
{
    if (pos + 6u > n) return false;
    out.char_id = char_id;
    out.frame_count = be16(b + pos);
    uint32_t off_count = be32(b + pos + 2u);
    pos += 6u;
    if (off_count > (n - pos) / 4u) return false;
    pos += (size_t)off_count * 4u;

    if (pos + 4u > n) return false;
    uint32_t nlabels = be32(b + pos);
    pos += 4u;
    if (nlabels > 65536u) return false;
    for (uint32_t i = 0; i < nlabels; ++i) {
        if (pos + 4u > n) return false;
        uint32_t frm = be32(b + pos);
        pos += 4u;
        std::string lbl;
        if (!read_idstr_le(b, n, pos, lbl)) return false;
        out.labels.emplace_back(frm, std::move(lbl));
    }

    if (pos + 4u > n) return false;
    uint32_t ncmds = be32(b + pos);
    pos += 4u;
    if (ncmds > 262144u) return false;
    out.command_count = ncmds;
    for (uint32_t i = 0; i < ncmds; ++i) {
        if (pos + 8u > n) return false;
        uint32_t tag = be32(b + pos);
        uint32_t clen = be32(b + pos + 4u);
        pos += 8u;
        if (clen > n - pos) return false;
        if (out.commands.size() < 256u && (tag == 26u || tag == 28u || tag == 70u)) {
            CswfSpriteSummary::PlacedCmd pc;
            pc.tag = tag;
            pc.payload.assign(b + pos, b + pos + clen);
            out.commands.push_back(std::move(pc));
        }
        pos += clen;
    }

    if (pos + 4u > n) return false;
    uint32_t ninit = be32(b + pos);
    pos += 4u;
    if (ninit > 65536u) return false;
    for (uint32_t i = 0; i < ninit; ++i) {
        if (pos + 4u > n) return false;
        uint32_t ilen = be32(b + pos);
        pos += 4u;
        if (ilen > n - pos) return false;
        pos += ilen;
    }

    if (!read_idstr_le(b, n, pos, out.linkage_class)) return false;
    if (res_version >= 9u) {
        /* useScale9Grid (u8) + idSWFRect scale9Grid (16B) */
        if (pos + 17u > n) return false;
        pos += 17u;
    }
    return true;
}

bool parse_cswf_bytes(const uint8_t *b, size_t n, uint32_t res_version, CswfParsed &out, std::string *err)
{
    if (n < 35u) {
        if (err) *err = "cswf stream shorter than 35-byte minimum header.";
        return false;
    }
    out = CswfParsed{};
    out.flags = b[0];
    out.frame_w = bef32(b + 1);
    out.frame_h = bef32(b + 5);
    out.frame_rate = be16(b + 9);
    out.swf_version = bef32(b + 11);
    out.has_pack_image = b[15];
    out.pack_w = be32(b + 16);
    out.pack_h = be32(b + 20);

    auto try_parse_with_rver = [&](uint32_t rver, CswfParsed &dst) -> bool {
        size_t pos = 25u;
        if (!parse_cswf_sprite(b, n, pos, rver, -1, dst.main_sprite)) return false;
        if (pos + 4u > n) return false;
        dst.dict_count = be32(b + pos);
        pos += 4u;
        if (dst.dict_count > 131072u) return false;

        for (uint32_t di = 0; di < dst.dict_count; ++di) {
            if (pos + 4u > n) return false;
            uint32_t kind = be32(b + pos);
            pos += 4u;
            if (kind >= 8u) return false;
            dst.count_by_kind[kind]++;

            if (kind == 0u) {
                /* NULL */
            } else if (kind == 1u) {
                CswfImageSub im;
                im.char_id = (int)di;
                if (!read_idstr_le(b, n, pos, im.material_name)) return false;
                if (pos + 32u > n) return false;
                im.w  = be32(b + pos + 0u);
                im.ox = be32(b + pos + 4u);
                im.h  = be32(b + pos + 8u);
                im.oy = be32(b + pos + 12u);
                for (int c = 0; c < 4; ++c) im.channel_scale[c] = bef32(b + pos + 16u + (size_t)c * 4u);
                pos += 32u;
                dst.images.push_back(std::move(im));
            } else if (kind == 2u || kind == 3u) {
                if (pos + 36u > n) return false;
                CswfTriShape sh;
                sh.char_id = (int)di;
                for (int c = 0; c < 4; ++c) sh.bounds[c] = bef32(b + pos + (size_t)c * 4u);
                uint32_t nfills = be32(b + pos + 32u);
                pos += 36u;
                if (nfills > 65536u) return false;
                for (uint32_t fi = 0; fi < nfills; ++fi) {
                    if (pos + 59u > n) return false;
                    CswfTriShape::FillMesh fm;
                    fm.style_type = b[pos + 0u];
                    memcpy(fm.rgba, b + pos + 2u, 4u);
                    uint8_t ngrad = b[pos + 58u];
                    pos += 59u;
                    size_t grad_skip = (size_t)ngrad * 10u + 6u;
                    if (pos + grad_skip > n) return false;
                    fm.bitmap_id = be16(b + pos + (size_t)ngrad * 10u + 4u);
                    pos += grad_skip;

                    if (pos + 4u > n) return false;
                    uint32_t nv1 = be32(b + pos);
                    pos += 4u;
                    if (nv1 > (n - pos) / 8u) return false;
                    if (fm.verts.size() < 4096u && nv1 <= 4096u) {
                        fm.verts.resize(nv1);
                        for (uint32_t v = 0; v < nv1; ++v) {
                            fm.verts[v].x = bef32(b + pos + (size_t)v * 8u);
                            fm.verts[v].y = bef32(b + pos + (size_t)v * 8u + 4u);
                        }
                    }
                    pos += (size_t)nv1 * 8u;

                    if (pos + 4u > n) return false;
                    uint32_t nv2 = be32(b + pos);
                    pos += 4u;
                    if (nv2 > (n - pos) / 8u) return false;
                    pos += (size_t)nv2 * 8u;

                    if (pos + 4u > n) return false;
                    uint32_t ni = be32(b + pos);
                    pos += 4u;
                    if (ni > (n - pos) / 2u) return false;
                    if (!fm.verts.empty() && ni <= 16384u) {
                        fm.indices.resize(ni);
                        for (uint32_t k = 0; k < ni; ++k) fm.indices[k] = be16(b + pos + (size_t)k * 2u);
                    }
                    pos += (size_t)ni * 2u;
                    if (sh.fills.size() < 128u) sh.fills.push_back(std::move(fm));
                }
                if (pos + 4u > n) return false;
                uint32_t nlines = be32(b + pos);
                pos += 4u;
                if (nlines > 65536u) return false;
                for (uint32_t li = 0; li < nlines; ++li) {
                    if (pos + 16u > n) return false;
                    uint32_t nv1 = be32(b + pos + 12u);
                    pos += 16u;
                    if (nv1 > (n - pos) / 8u) return false;
                    pos += (size_t)nv1 * 8u;
                    if (pos + 4u > n) return false;
                    uint32_t nv2 = be32(b + pos);
                    pos += 4u;
                    if (nv2 > (n - pos) / 8u) return false;
                    pos += (size_t)nv2 * 8u;
                    if (pos + 4u > n) return false;
                    uint32_t ni = be32(b + pos);
                    pos += 4u;
                    if (ni > (n - pos) / 2u) return false;
                    pos += (size_t)ni * 2u;
                }
                dst.shapes.push_back(std::move(sh));
            } else if (kind == 4u) {
                CswfSpriteSummary sp;
                if (!parse_cswf_sprite(b, n, pos, rver, (int)di, sp)) return false;
                dst.sprites.push_back(std::move(sp));
            } else if (kind == 5u) {
                std::string fname;
                if (!read_idstr_le(b, n, pos, fname)) return false;
                if (pos + 10u > n) return false;
                uint32_t ng = be32(b + pos + 6u);
                pos += 10u;
                if (ng > 65536u) return false;
                for (uint32_t gi = 0; gi < ng; ++gi) {
                    if (pos + 8u > n) return false;
                    uint32_t nv = be32(b + pos + 4u);
                    pos += 8u;
                    if (nv > (n - pos) / 8u) return false;
                    pos += (size_t)nv * 8u;
                    if (pos + 4u > n) return false;
                    uint32_t ni = be32(b + pos);
                    pos += 4u;
                    if (ni > (n - pos) / 2u) return false;
                    pos += (size_t)ni * 2u;
                }
            } else if (kind == 6u) {
                if (pos + 44u > n) return false;
                uint32_t nrec = be32(b + pos + 40u);
                pos += 44u;
                if (nrec > (n - pos) / 15u) return false;
                pos += (size_t)nrec * 15u;
                if (pos + 4u > n) return false;
                uint32_t ng = be32(b + pos);
                pos += 4u;
                if (ng > (n - pos) / 8u) return false;
                pos += (size_t)ng * 8u;
            } else if (kind == 7u) {
                if (pos + 42u > n) return false;
                CswfEditText et;
                et.char_id = (int)di;
                for (int c = 0; c < 4; ++c) et.bounds[c] = bef32(b + pos + (size_t)c * 4u);
                et.font_height = be16(b + pos + 22u);
                memcpy(et.rgba, b + pos + 24u, 4u);
                pos += 42u;
                if (!read_idstr_le(b, n, pos, et.variable)) return false;
                if (!read_idstr_le(b, n, pos, et.initial_text)) return false;
                dst.edit_texts.push_back(std::move(et));
            }
        }
        dst.abc_bytes = n - pos;
        return true;
    };

    uint32_t primary_rver = (res_version > 0u) ? res_version : 9u;
    CswfParsed attempt = out;
    if (try_parse_with_rver(primary_rver, attempt)) {
        out = std::move(attempt);
        return true;
    }
    CswfParsed fallback = out;
    uint32_t alt_rver = (primary_rver >= 9u) ? 8u : 9u;
    if (try_parse_with_rver(alt_rver, fallback)) {
        out = std::move(fallback);
        return true;
    }
    if (err) *err = "Failed to decode Eternal idSWFResource cswf dictionary stream.";
    return false;
}

/* Rasterize extracted cswf pre-triangulated vector shapes to RGBA8 when hasPackImage == 0 */
void rasterize_cswf_vector_shapes(const CswfParsed &cswf, int out_w, int out_h, std::vector<uint8_t> &out_rgba)
{
    out_rgba.assign((size_t)out_w * (size_t)out_h * 4u, 0u);
    float min_x = 1e9f, min_y = 1e9f, max_x = -1e9f, max_y = -1e9f;
    size_t tri_count = 0;
    for (const auto &sh : cswf.shapes) {
        for (const auto &fm : sh.fills) {
            if (fm.indices.size() < 3u || fm.verts.empty()) continue;
            for (const auto &v : fm.verts) {
                min_x = std::min(min_x, v.x);
                min_y = std::min(min_y, v.y);
                max_x = std::max(max_x, v.x);
                max_y = std::max(max_y, v.y);
            }
            tri_count += fm.indices.size() / 3u;
        }
    }
    if (tri_count == 0u || !(max_x > min_x && max_y > min_y)) {
        min_x = 0.0f; min_y = 0.0f;
        max_x = cswf.frame_w > 1.0f ? cswf.frame_w : 256.0f;
        max_y = cswf.frame_h > 1.0f ? cswf.frame_h : 256.0f;
    }

    float span_x = std::max(1.0f, max_x - min_x);
    float span_y = std::max(1.0f, max_y - min_y);
    float pad = 8.0f;
    float scale = std::min(((float)out_w - 2.0f * pad) / span_x, ((float)out_h - 2.0f * pad) / span_y);
    float off_x = ((float)out_w - span_x * scale) * 0.5f - min_x * scale;
    float off_y = ((float)out_h - span_y * scale) * 0.5f - min_y * scale;

    for (const auto &sh : cswf.shapes) {
        for (const auto &fm : sh.fills) {
            uint8_t cr = fm.rgba[0], cg = fm.rgba[1], cb = fm.rgba[2], ca = fm.rgba[3];
            if (ca == 0u && fm.style_type != 0u) ca = 220u;
            if (ca == 0u) continue;
            for (size_t i = 0; i + 2u < fm.indices.size(); i += 3u) {
                uint16_t i0 = fm.indices[i], i1 = fm.indices[i + 1], i2 = fm.indices[i + 2];
                if (i0 >= fm.verts.size() || i1 >= fm.verts.size() || i2 >= fm.verts.size()) continue;
                float x0 = fm.verts[i0].x * scale + off_x, y0 = fm.verts[i0].y * scale + off_y;
                float x1 = fm.verts[i1].x * scale + off_x, y1 = fm.verts[i1].y * scale + off_y;
                float x2 = fm.verts[i2].x * scale + off_x, y2 = fm.verts[i2].y * scale + off_y;
                int bx0 = std::max(0, (int)std::floor(std::min({ x0, x1, x2 })));
                int by0 = std::max(0, (int)std::floor(std::min({ y0, y1, y2 })));
                int bx1 = std::min(out_w - 1, (int)std::ceil(std::max({ x0, x1, x2 })));
                int by1 = std::min(out_h - 1, (int)std::ceil(std::max({ y0, y1, y2 })));
                float area = (x1 - x0) * (y2 - y0) - (y1 - y0) * (x2 - x0);
                if (std::fabs(area) < 1e-5f) continue;
                float inv_area = 1.0f / area;
                for (int py = by0; py <= by1; ++py) {
                    for (int px = bx0; px <= bx1; ++px) {
                        float cx = (float)px + 0.5f, cy = (float)py + 0.5f;
                        float w0 = ((x1 - cx) * (y2 - cy) - (y1 - cy) * (x2 - cx)) * inv_area;
                        float w1 = ((x2 - cx) * (y0 - cy) - (y2 - cy) * (x0 - cx)) * inv_area;
                        float w2 = 1.0f - w0 - w1;
                        if (w0 >= -1e-4f && w1 >= -1e-4f && w2 >= -1e-4f) {
                            uint8_t *dst = out_rgba.data() + ((size_t)py * (size_t)out_w + (size_t)px) * 4u;
                            float a = (float)ca / 255.0f;
                            float da = (float)dst[3] / 255.0f;
                            float oa = a + da * (1.0f - a);
                            if (oa > 1e-5f) {
                                dst[0] = (uint8_t)std::clamp(((float)cr * a + (float)dst[0] * da * (1.0f - a)) / oa, 0.0f, 255.0f);
                                dst[1] = (uint8_t)std::clamp(((float)cg * a + (float)dst[1] * da * (1.0f - a)) / oa, 0.0f, 255.0f);
                                dst[2] = (uint8_t)std::clamp(((float)cb * a + (float)dst[2] * da * (1.0f - a)) / oa, 0.0f, 255.0f);
                                dst[3] = (uint8_t)std::clamp(oa * 255.0f, 0.0f, 255.0f);
                            }
                        }
                    }
                }
            }
        }
    }
}

const imp_idcl_entry_t *find_idcl_image_for_path(const imp_idcl_mount_t &m, const std::string &img_path_raw)
{
    std::string clean = imp_to_lower(imp_norm_slashes(strip_dollar_opts(img_path_raw)));
    if (clean.empty()) return nullptr;
    const imp_idcl_entry_t *exact = imp_idcl_find(m, "image", clean);
    if (exact) return exact;

    std::string no_ext = strip_extension(clean);
    const imp_idcl_entry_t *best = nullptr;
    for (const auto &e : m.entries) {
        if (_stricmp(e.res_type.c_str(), "image") != 0 &&
            e.res_type != ".png" && e.res_type != ".tga" && e.res_type != ".bimage") {
            continue;
        }
        std::string en_clean = imp_to_lower(strip_dollar_opts(e.name));
        if (en_clean == clean) return &e;
        if (!best && strip_extension(en_clean) == no_ext) best = &e;
    }
    return best;
}

const imp_idcl_entry_t *find_idcl_pack_image_for_cswf(const imp_idcl_mount_t &m, const imp_idcl_entry_t &cswf_ent)
{
    /* 1. Check explicit IDCL dependency table first */
    std::vector<std::pair<std::string, std::string>> deps;
    imp_idcl_dependencies(m, cswf_ent, &deps);
    for (const auto &dp : deps) {
        if (_stricmp(dp.first.c_str(), "image") == 0) {
            const imp_idcl_entry_t *hit = imp_idcl_find(m, dp.first, dp.second);
            if (hit) return hit;
        }
    }
    /* 2. Eternal convention: swf/foo/bar.swf -> generated/swf/foo/bar.bimage */
    std::string stem = strip_extension(imp_norm_slashes(cswf_ent.name));
    std::string cand1 = "generated/" + stem + ".bimage";
    const imp_idcl_entry_t *hit = find_idcl_image_for_path(m, cand1);
    if (hit) return hit;
    return find_idcl_image_for_path(m, stem + ".bimage");
}

bool extract_filepath_from_decl_text(const std::string &txt, std::string &out_path)
{
    static const char *const kKeys[] = { "filePath", "transmap", "albedo", "swf", "reticleSwf" };
    for (const char *key : kKeys) {
        size_t pos = 0;
        while ((pos = txt.find(key, pos)) != std::string::npos) {
            size_t q1 = txt.find('"', pos + strlen(key));
            size_t nl = txt.find('\n', pos);
            if (q1 != std::string::npos && (nl == std::string::npos || q1 < nl)) {
                size_t q2 = txt.find('"', q1 + 1u);
                if (q2 != std::string::npos && q2 > q1 + 1u) {
                    out_path = txt.substr(q1 + 1u, q2 - (q1 + 1u));
                    return true;
                }
            }
            pos += strlen(key);
        }
    }
    return false;
}

bool import_eternal_font_entry(imp_idcl_mount_t &mount, const imp_idcl_entry_t &ent,
                               const char *mod_dir, const char *game_tag, const std::string &slug,
                               df_import_report_t *rep, df_import_ui_report_t *ui_rep,
                               df_diag_list_t *diags)
{
    std::vector<uint8_t> raw;
    if (!imp_idcl_read(mount, ent, &raw, diags)) return false;
    if (raw.size() < 14u) {
        df_diag_add(diags, 0, DF_SEV_ERROR, "DF_IMPORT_FONT_TRUNCATED", ent.name.c_str(), 0,
                    "idFont payload is shorter than the 14-byte header.");
        return false;
    }

    int point_size = (int)be16s(raw.data() + 0u);
    int ascender   = (int)be16s(raw.data() + 2u);
    int descender  = (int)be16s(raw.data() + 4u);
    int edge_exp   = (int)be16s(raw.data() + 6u);
    int num_glyphs = (int)be16s(raw.data() + 8u);
    if (num_glyphs <= 0 || 10u + (size_t)num_glyphs * 14u + 4u > raw.size()) {
        df_diag_add(diags, 0, DF_SEV_ERROR, "DF_IMPORT_FONT_CORRUPT", ent.name.c_str(), 0,
                    "idFont glyph table exceeds stream length.");
        return false;
    }

    size_t pos = 10u + (size_t)num_glyphs * 14u;
    std::string dat_path;
    if (!read_idstr_le(raw.data(), raw.size(), pos, dat_path)) {
        df_diag_add(diags, 0, DF_SEV_ERROR, "DF_IMPORT_FONT_NO_ATLAS_PATH", ent.name.c_str(), 0,
                    "idFont stream is missing trailing atlas .dat path.");
        return false;
    }

    const imp_idcl_entry_t *atlas_ent = nullptr;
    std::string tga_guess = strip_extension(imp_norm_slashes(dat_path)) + ".tga";
    atlas_ent = find_idcl_image_for_path(mount, tga_guess);
    if (!atlas_ent) {
        std::vector<std::pair<std::string, std::string>> deps;
        imp_idcl_dependencies(mount, ent, &deps);
        for (const auto &dp : deps) {
            if (_stricmp(dp.first.c_str(), "image") == 0) {
                atlas_ent = imp_idcl_find(mount, dp.first, dp.second);
                if (atlas_ent) break;
            }
        }
    }
    if (!atlas_ent) {
        df_diag_add(diags, 0, DF_SEV_ERROR, "DF_IMPORT_FONT_ATLAS_NOT_FOUND", tga_guess.c_str(), 0,
                    "Could not find backing SDF font atlas image in IDCL container.");
        return false;
    }

    std::vector<uint8_t> rgba;
    int aw = 0, ah = 0;
    imp_bim_info_t binfo;
    if (!imp_bim_decode_rgba(mount, *atlas_ent, &rgba, &aw, &ah, &binfo, diags)) {
        return false;
    }

    /* Convert distance-field Alpha8 around contour 128 into crisp straight-alpha white RGBA8 */
    if (imp_ci_contains(dat_path, "_df") || binfo.texture_format == 5) {
        for (size_t p = 0; p + 3u < rgba.size(); p += 4u) {
            float d = (float)rgba[p + 3u];
            float t = std::clamp((d - 114.0f) / (142.0f - 114.0f), 0.0f, 1.0f);
            float sm = t * t * (3.0f - 2.0f * t);
            rgba[p + 0u] = 255u;
            rgba[p + 1u] = 255u;
            rgba[p + 2u] = 255u;
            rgba[p + 3u] = (uint8_t)std::clamp(std::lround(sm * 255.0f), 0l, 255l);
        }
    }

    /* Stage raw font stream + metrics under .studio/sources/ */
    std::string stage_base = std::string(".studio/sources/") + game_tag + "/" + slug;
    imp_stage_source_bytes(mod_dir, stage_base + "/source.idfont", raw.data(), raw.size(), rep);

    /* Write fonts/<slug>.png */
    std::string png_rel = "fonts/" + slug + ".png";
    std::string tmp_png = imp_join_path(mod_dir, ".studio/local/_tmp_font_" + slug + ".png");
    imp_ensure_parent_dir(tmp_png);
    if (!df_image_write_png(tmp_png.c_str(), aw, ah, rgba.data())) {
        df_diag_add(diags, 0, DF_SEV_ERROR, "DF_IMPORT_FONT_PNG_FAILED", png_rel.c_str(), 0,
                    "Failed to encode font atlas PNG.");
        return false;
    }
    std::vector<uint8_t> png_bytes;
    bool read_ok = imp_read_file_bytes(tmp_png, &png_bytes);
    DeleteFileA(tmp_png.c_str());
    if (!read_ok || !imp_write_binary_with_undo(mod_dir, png_rel.c_str(), png_bytes.data(), png_bytes.size(), rep, diags)) {
        return false;
    }

    int span_h = ascender - descender;
    int line_h = std::max({ 1, point_size, span_h });
    int baseline = std::clamp(ascender > 0 ? ascender : point_size, 0, line_h);
    float sx = (binfo.width > 0 && aw != binfo.width) ? ((float)aw / (float)binfo.width) : 1.0f;
    float sy = (binfo.height > 0 && ah != binfo.height) ? ((float)ah / (float)binfo.height) : 1.0f;

    const uint8_t *g_tbl = raw.data() + 10u;
    const uint8_t *c_tbl = raw.data() + 10u + (size_t)num_glyphs * 10u;

    std::string title = human_title_from_slug(ent.name);
    imp_strbuf_t fjs;
    fjs.puts_raw("{\n  \"name\": "); fjs.put_json_str(title.c_str());
    fjs.puts_raw(",\n  \"texture\": "); fjs.put_json_str(png_rel.c_str());
    fjs.appendf(",\n  \"atlas_width\": %d,\n  \"atlas_height\": %d,\n  \"line_height\": %d,\n  \"baseline\": %d,\n  \"glyphs\": {\n",
                aw, ah, line_h, baseline);

    std::set<uint32_t> seen_cp;
    int emitted = 0;
    for (int i = 0; i < num_glyphs; ++i) {
        uint32_t cp = le32(c_tbl + (size_t)i * 4u);
        if (cp == 0u || cp > 0x10FFFFu || (cp >= 0xD800u && cp <= 0xDFFFu)) continue;
        if (seen_cp.count(cp)) continue;

        const uint8_t *gr = g_tbl + (size_t)i * 10u;
        int gw   = (int)gr[0];
        int gh   = (int)gr[1];
        int top  = (int)(int8_t)gr[2];
        int left = (int)(int8_t)gr[3];
        int xsk  = (int)gr[4];
        int gs   = (int)le16(gr + 6u);
        int gt   = (int)le16(gr + 8u);

        int x = std::clamp((int)std::lround((float)gs * sx), 0, aw);
        int y = std::clamp((int)std::lround((float)gt * sy), 0, ah);
        int w_px = std::clamp((int)std::lround((float)gw * sx), 0, aw - x);
        int h_px = std::clamp((int)std::lround((float)gh * sy), 0, ah - y);
        int adv  = std::max(1, (int)std::lround((float)(xsk > 0 ? xsk : gw) * sx));
        int xoff = (int)std::lround((float)left * sx);
        int yoff = baseline - (int)std::lround((float)top * sy);

        seen_cp.insert(cp);
        if (emitted++ > 0) fjs.puts_raw(",\n");
        fjs.appendf("    \"%u\": { \"x\": %d, \"y\": %d, \"w\": %d, \"h\": %d, \"advance\": %d, \"x_off\": %d, \"y_off\": %d }",
                    (unsigned)cp, x, y, w_px, h_px, adv, xoff, yoff);
    }
    if (emitted == 0) {
        /* Guarantee at least ASCII space (32) so sh_font_load never rejects an empty glyph map */
        fjs.puts_raw("    \"32\": { \"x\": 0, \"y\": 0, \"w\": 0, \"h\": 0, \"advance\": 8, \"x_off\": 0, \"y_off\": 0 }");
        emitted = 1;
    }
    fjs.puts_raw("\n  }\n}\n");

    std::string json_rel = "fonts/" + slug + ".json";
    if (!imp_write_cst_file(mod_dir, json_rel.c_str(), fjs.buf, rep, diags)) return false;

    std::string manifest_rel = stage_base + "/font_metrics.json";
    imp_strbuf_t mjs;
    mjs.puts_raw("{\n  \"source_font\": "); mjs.put_json_str(ent.name.c_str());
    mjs.puts_raw(",\n  \"atlas_dat\": "); mjs.put_json_str(dat_path.c_str());
    mjs.puts_raw(",\n  \"atlas_image\": "); mjs.put_json_str(atlas_ent->name.c_str());
    mjs.appendf(",\n  \"point_size\": %d,\n  \"ascender\": %d,\n  \"descender\": %d,\n  \"edge_expand\": %d,\n  \"glyph_count\": %d\n}\n",
                point_size, ascender, descender, edge_exp, emitted);
    imp_stage_source_bytes(mod_dir, manifest_rel, mjs.buf.data(), mjs.buf.size(), rep);

    ui_rep->width = aw;
    ui_rep->height = ah;
    ui_rep->glyph_count = emitted;
    strncpy_s(ui_rep->ui_category, sizeof(ui_rep->ui_category), "font", _TRUNCATE);
    strncpy_s(ui_rep->font_id, sizeof(ui_rep->font_id), slug.c_str(), _TRUNCATE);
    strncpy_s(ui_rep->image_rel, sizeof(ui_rep->image_rel), png_rel.c_str(), _TRUNCATE);
    strncpy_s(ui_rep->staged_manifest_rel, sizeof(ui_rep->staged_manifest_rel), manifest_rel.c_str(), _TRUNCATE);
    return true;
}

bool import_eternal_cswf_entry(imp_idcl_mount_t &mount, const imp_idcl_entry_t &ent,
                               const char *mod_dir, const char *game_tag, const std::string &slug,
                               bool emit_crosshair, df_import_report_t *rep,
                               df_import_ui_report_t *ui_rep, df_diag_list_t *diags)
{
    std::vector<uint8_t> raw;
    if (!imp_idcl_read(mount, ent, &raw, diags)) return false;

    CswfParsed cswf;
    std::string perr;
    if (!parse_cswf_bytes(raw.data(), raw.size(), ent.res_version, cswf, &perr)) {
        df_diag_add(diags, 0, DF_SEV_ERROR, "DF_IMPORT_CSWF_PARSE_FAILED", ent.name.c_str(), 0, perr.c_str());
        return false;
    }

    std::string stage_base = std::string(".studio/sources/") + game_tag + "/" + slug;
    imp_stage_source_bytes(mod_dir, stage_base + "/source.cswf", raw.data(), raw.size(), rep);

    /* Decode packed atlas BIM v21 if present, else rasterize real vector shapes from the cswf */
    std::vector<uint8_t> atlas_rgba;
    int aw = 0, ah = 0;
    std::string pack_img_name;
    if (cswf.has_pack_image) {
        const imp_idcl_entry_t *pack_ent = find_idcl_pack_image_for_cswf(mount, ent);
        if (pack_ent) {
            pack_img_name = pack_ent->name;
            imp_bim_info_t binfo;
            if (!imp_bim_decode_rgba(mount, *pack_ent, &atlas_rgba, &aw, &ah, &binfo, diags)) {
                return false;
            }
        }
    }
    if (atlas_rgba.empty()) {
        aw = 256;
        ah = 256;
        rasterize_cswf_vector_shapes(cswf, aw, ah, atlas_rgba);
    }

    bool is_reticle = emit_crosshair || imp_ci_contains(ent.name, "reticle") || imp_ci_contains(ent.name, "crosshair");
    if (!emit_hud_rgba_material(mod_dir, game_tag, slug, atlas_rgba.data(), aw, ah, is_reticle, rep, ui_rep, diags)) {
        return false;
    }

    /* Emit full clean-room cswf inspection manifest under .studio/sources/ */
    std::string manifest_rel = stage_base + "/" + slug + ".cswf.json";
    imp_strbuf_t mjs;
    mjs.puts_raw("{\n  \"source_swf\": "); mjs.put_json_str(ent.name.c_str());
    mjs.appendf(",\n  \"res_version\": %u,\n  \"frame_width\": %.2f,\n  \"frame_height\": %.2f,\n  \"frame_rate_fps\": %.2f",
                (unsigned)ent.res_version, cswf.frame_w, cswf.frame_h, (double)cswf.frame_rate / 256.0);
    mjs.appendf(",\n  \"has_pack_image\": %s,\n  \"pack_width\": %u,\n  \"pack_height\": %u",
                cswf.has_pack_image ? "true" : "false", (unsigned)cswf.pack_w, (unsigned)cswf.pack_h);
    mjs.puts_raw(",\n  \"pack_image_entry\": "); mjs.put_json_str(pack_img_name.c_str());
    mjs.appendf(",\n  \"dict_count\": %u,\n  \"abc_bytecode_bytes\": %llu",
                (unsigned)cswf.dict_count, (unsigned long long)cswf.abc_bytes);
    mjs.appendf(",\n  \"counts\": { \"images\": %u, \"shapes\": %u, \"morphs\": %u, \"sprites\": %u, \"fonts\": %u, \"texts\": %u, \"edit_texts\": %u }",
                cswf.count_by_kind[1], cswf.count_by_kind[2], cswf.count_by_kind[3],
                cswf.count_by_kind[4], cswf.count_by_kind[5], cswf.count_by_kind[6], cswf.count_by_kind[7]);
    mjs.puts_raw(",\n  \"images\": [");
    for (size_t i = 0; i < cswf.images.size(); ++i) {
        const auto &im = cswf.images[i];
        if (i > 0) mjs.putc_raw(',');
        mjs.appendf("\n    { \"character_id\": %d, \"material\": ", im.char_id);
        mjs.put_json_str(im.material_name.c_str());
        mjs.appendf(", \"w\": %u, \"h\": %u, \"ox\": %u, \"oy\": %u }",
                    (unsigned)im.w, (unsigned)im.h, (unsigned)im.ox, (unsigned)im.oy);
    }
    mjs.puts_raw("\n  ],\n  \"sprites\": [");
    size_t sp_cap = std::min<size_t>(cswf.sprites.size(), 64u);
    for (size_t i = 0; i < sp_cap; ++i) {
        const auto &sp = cswf.sprites[i];
        if (i > 0) mjs.putc_raw(',');
        mjs.appendf("\n    { \"character_id\": %d, \"frames\": %u, \"commands\": %u, \"linkage\": ",
                    sp.char_id, (unsigned)sp.frame_count, (unsigned)sp.command_count);
        mjs.put_json_str(sp.linkage_class.c_str());
        mjs.puts_raw(" }");
    }
    mjs.puts_raw("\n  ],\n  \"edit_texts\": [");
    for (size_t i = 0; i < cswf.edit_texts.size(); ++i) {
        const auto &et = cswf.edit_texts[i];
        if (i > 0) mjs.putc_raw(',');
        mjs.appendf("\n    { \"character_id\": %d, \"variable\": ", et.char_id);
        mjs.put_json_str(et.variable.c_str());
        mjs.puts_raw(", \"initial_text\": ");
        mjs.put_json_str(et.initial_text.c_str());
        mjs.puts_raw(" }");
    }
    mjs.puts_raw("\n  ]\n}\n");
    imp_stage_source_bytes(mod_dir, manifest_rel, mjs.buf.data(), mjs.buf.size(), rep);

    /* Emit declarative DOOM 2016 BSW v23 recipe (.studio/huds/<slug>.ui.json) preserving extracted shapes/atlas */
    std::string stage_png_abs = imp_win_slashes(imp_join_path(mod_dir, stage_base + "/" + slug + ".png"));
    imp_strbuf_t ujs;
    float fw = cswf.frame_w > 1.0f ? cswf.frame_w : 1280.0f;
    float fh = cswf.frame_h > 1.0f ? cswf.frame_h : 720.0f;
    ujs.appendf("{\n  \"frame_width\": %.1f,\n  \"frame_height\": %.1f,\n  \"frame_rate\": %.1f,\n",
                fw, fh, (double)cswf.frame_rate / 256.0);
    ujs.puts_raw("  \"images\": [\n    { \"character_id\": 1, \"path\": ");
    ujs.put_json_str(imp_norm_slashes(stage_png_abs).c_str());
    ujs.puts_raw(" }\n  ],\n  \"shapes\": [\n");

    int emitted_shapes = 0;
    std::vector<int> placed_cids;
    for (size_t si = 0; si < cswf.shapes.size() && emitted_shapes < 24; ++si) {
        const auto &sh = cswf.shapes[si];
        bool any_tri = false;
        for (const auto &fm : sh.fills) {
            if (fm.style_type == 0u && fm.indices.size() >= 3u && fm.verts.size() >= 3u) { any_tri = true; break; }
        }
        if (!any_tri) continue;
        int cid = 2 + emitted_shapes;
        if (emitted_shapes++ > 0) ujs.puts_raw(",\n");
        ujs.appendf("    {\n      \"character_id\": %d,\n      \"polygons\": [\n", cid);
        int poly_n = 0;
        for (const auto &fm : sh.fills) {
            if (fm.style_type != 0u) continue;
            for (size_t ti = 0; ti + 2u < fm.indices.size() && poly_n < 32; ti += 3u) {
                uint16_t i0 = fm.indices[ti], i1 = fm.indices[ti + 1], i2 = fm.indices[ti + 2];
                if (i0 >= fm.verts.size() || i1 >= fm.verts.size() || i2 >= fm.verts.size()) continue;
                if (poly_n++ > 0) ujs.puts_raw(",\n");
                ujs.appendf("        { \"points\": [[%.2f, %.2f], [%.2f, %.2f], [%.2f, %.2f]], \"color\": [%u, %u, %u, %u] }",
                            fm.verts[i0].x, fm.verts[i0].y,
                            fm.verts[i1].x, fm.verts[i1].y,
                            fm.verts[i2].x, fm.verts[i2].y,
                            (unsigned)fm.rgba[0], (unsigned)fm.rgba[1], (unsigned)fm.rgba[2], (unsigned)fm.rgba[3]);
            }
        }
        ujs.puts_raw("\n      ]\n    }");
        placed_cids.push_back(cid);
    }
    if (emitted_shapes == 0) {
        ujs.appendf("    {\n      \"character_id\": 2,\n      \"bitmap_quads\": [\n"
                    "        { \"bitmap_id\": 1, \"x\": 0, \"y\": 0, \"w\": %.1f, \"h\": %.1f }\n"
                    "      ]\n    }",
                    (float)aw, (float)ah);
        placed_cids.push_back(2);
    }
    ujs.puts_raw("\n  ],\n  \"main_sprite\": {\n    \"frame_count\": 1,\n    \"commands\": [\n");
    for (size_t ci = 0; ci < placed_cids.size(); ++ci) {
        if (ci > 0) ujs.puts_raw(",\n");
        ujs.appendf("      { \"tag\": 26, \"depth\": %u, \"character_id\": %d, \"x\": 0, \"y\": 0 }",
                    (unsigned)(ci + 1u), placed_cids[ci]);
    }
    ujs.puts_raw("\n    ]\n  }\n}\n");

    std::string ui_recipe_rel = ".studio/huds/" + slug + ".ui.json";
    if (!imp_write_cst_file(mod_dir, ui_recipe_rel.c_str(), ujs.buf, rep, diags)) return false;

    ui_rep->dict_count = (int)cswf.dict_count;
    strncpy_s(ui_rep->ui_category, sizeof(ui_rep->ui_category), is_reticle ? "reticle" : "swf", _TRUNCATE);
    strncpy_s(ui_rep->ui_recipe_rel, sizeof(ui_rep->ui_recipe_rel), ui_recipe_rel.c_str(), _TRUNCATE);
    strncpy_s(ui_rep->staged_manifest_rel, sizeof(ui_rep->staged_manifest_rel), manifest_rel.c_str(), _TRUNCATE);
    return true;
}

} /* namespace */

const char *imp_classify_idcl_ui_category(const std::string &res_type, const std::string &name)
{
    std::string rt = imp_to_lower(res_type);
    std::string clean = imp_to_lower(imp_norm_slashes(strip_dollar_opts(name)));

    if (rt == "cswf" || imp_ends_with_ci(clean, ".swf") || imp_ends_with_ci(clean, ".bswf")) {
        if (imp_ci_contains(clean, "reticle") || imp_ci_contains(clean, "crosshair")) return "reticle";
        return "swf";
    }
    if (rt == "font" || (rt != "image" && imp_starts_with_ci(clean, "fonts/") &&
                         !imp_ends_with_ci(clean, ".tga") && !imp_ends_with_ci(clean, ".png") &&
                         !imp_ends_with_ci(clean, ".bimage"))) {
        return "font";
    }
    if (rt == "rs_streamfile" || rt == "material2" || rt == ".decl") {
        if (imp_starts_with_ci(clean, "generated/decls/hudelement/") && imp_ci_contains(clean, "reticle")) {
            return "reticle";
        }
        if (rt == "material2" ||
            imp_starts_with_ci(clean, "generated/decls/material2/art/ui/") ||
            imp_starts_with_ci(clean, "generated/decls/material2/textures/guis/") ||
            imp_starts_with_ci(clean, "generated/decls/material2/textures/swf_images/") ||
            imp_starts_with_ci(clean, "generated/decls/material2/template/gui/") ||
            imp_starts_with_ci(clean, "materials/hud/")) {
            return "material";
        }
        return "";
    }
    if (rt == "image" || rt == ".png" || rt == ".tga" || rt == ".bimage") {
        if (imp_ci_contains(clean, "reticle") || imp_ci_contains(clean, "crosshair")) {
            return "reticle";
        }
        if (imp_starts_with_ci(clean, "generated/swf/")) {
            return "atlas";
        }
        if (imp_starts_with_ci(clean, "textures/swf_images/") ||
            imp_starts_with_ci(clean, "textures/guis/") ||
            imp_starts_with_ci(clean, "art/ui/") ||
            imp_starts_with_ci(clean, "ui/") ||
            imp_starts_with_ci(clean, "guis/") ||
            imp_starts_with_ci(clean, "images/hud/")) {
            return imp_ci_contains(clean, "atlas") ? "atlas" : "icon";
        }
    }
    return "";
}

int imp_list_ui_catalog_impl(df_core_ctx_t *core, const char *game_kind, const char *resolved_root,
                             const char *ui_category, const char *filter,
                             char **out_json, df_diag_list_t *diags)
{
    if (out_json) *out_json = NULL;
    bool want_all_cat = (!ui_category || !ui_category[0] || _stricmp(ui_category, "all") == 0);

    size_t cnt_swf = 0, cnt_icon = 0, cnt_atlas = 0, cnt_ret = 0, cnt_font = 0, cnt_mat = 0;
    auto bump_cat = [&](const char *cat) {
        if (strcmp(cat, "swf") == 0) cnt_swf++;
        else if (strcmp(cat, "icon") == 0) cnt_icon++;
        else if (strcmp(cat, "atlas") == 0) cnt_atlas++;
        else if (strcmp(cat, "reticle") == 0) cnt_ret++;
        else if (strcmp(cat, "font") == 0) cnt_font++;
        else if (strcmp(cat, "material") == 0) cnt_mat++;
    };

    imp_strbuf_t items_js;
    size_t total_matches = 0;
    size_t emitted = 0;

    if (_stricmp(game_kind, "eternal") == 0 || _stricmp(game_kind, "darkages") == 0) {
        uint32_t ver = (_stricmp(game_kind, "darkages") == 0) ? 13u : 12u;
        imp_idcl_scope_t scope = is_full_idcl_install_root(resolved_root) ? IMP_IDCL_SCOPE_SHARED : IMP_IDCL_SCOPE_ALL;
        imp_idcl_mount_t mount;
        if (!imp_idcl_mount(resolved_root, ver, scope, &mount, diags)) return 0;

        for (const auto &e : mount.entries) {
            if (e.loose_disk_path.empty() && (e.comp_size == 0u || e.uncomp_size == 0u)) continue;
            const char *cat = imp_classify_idcl_ui_category(e.res_type, e.name);
            if (!cat[0]) continue;
            bump_cat(cat);
            if (!want_all_cat && _stricmp(cat, ui_category) != 0) continue;
            if (filter && filter[0] &&
                !imp_ci_contains(e.name, filter) &&
                !imp_ci_contains(e.res_type, filter) &&
                !imp_ci_contains(cat, filter)) {
                continue;
            }
            total_matches++;
            if (emitted < 512u) {
                if (emitted++ > 0) items_js.putc_raw(',');
                items_js.puts_raw("{\"id\":"); items_js.put_json_str(e.name.c_str());
                items_js.puts_raw(",\"res_type\":"); items_js.put_json_str(e.res_type.c_str());
                items_js.puts_raw(",\"ui_category\":"); items_js.put_json_str(cat);
                items_js.appendf(",\"size\":%llu,\"comp_mode\":%u}",
                                 (unsigned long long)e.uncomp_size, (unsigned)e.comp_mode);
            }
        }
    } else if (_stricmp(game_kind, "doom3") == 0) {
        imp_zip_vfs_t vfs;
        if (!imp_zip_vfs_mount(resolved_root, NULL, NULL, &vfs, diags)) return 0;
        for (const auto &e : vfs.entries) {
            const char *cat = classify_doom3_ui_category(e.vpath);
            if (!cat[0]) continue;
            bump_cat(cat);
            if (!want_all_cat && _stricmp(cat, ui_category) != 0) continue;
            if (filter && filter[0] && !imp_ci_contains(e.vpath, filter) && !imp_ci_contains(cat, filter)) continue;
            total_matches++;
            if (emitted < 512u) {
                if (emitted++ > 0) items_js.putc_raw(',');
                items_js.puts_raw("{\"id\":"); items_js.put_json_str(e.vpath.c_str());
                items_js.puts_raw(",\"res_type\":\"pk4_entry\",\"ui_category\":"); items_js.put_json_str(cat);
                items_js.appendf(",\"size\":%llu,\"comp_mode\":%u}",
                                 (unsigned long long)e.uncomp_size, (unsigned)e.comp_method);
            }
        }
    } else if (_stricmp(game_kind, "raw_swf") == 0) {
        if (!resolved_root || !resolved_root[0]) {
            df_diag_add(diags, 0, DF_SEV_ERROR, "DF_IMPORT_RAW_SWF_NO_PATH", "", 0,
                        "raw_swf catalog requires source_root pointing to a .swf/.bswf file or folder.");
            return 0;
        }
        std::string root = imp_win_slashes(resolved_root);
        if (imp_file_exists(root)) {
            std::string norm = imp_norm_slashes(root);
            cnt_swf = 1;
            if (want_all_cat || _stricmp(ui_category, "swf") == 0) {
                if (!filter || !filter[0] || imp_ci_contains(norm, filter)) {
                    total_matches = 1;
                    emitted = 1;
                    items_js.puts_raw("{\"id\":"); items_js.put_json_str(norm.c_str());
                    items_js.puts_raw(",\"res_type\":\"swf\",\"ui_category\":\"swf\",\"size\":0,\"comp_mode\":0}");
                }
            }
        } else if (imp_dir_exists(root)) {
            std::vector<std::string> rels;
            imp_walk_files_recursive(root, &rels);
            for (const auto &r : rels) {
                std::string ext = imp_filename_ext_lower(r);
                if (ext != ".swf" && ext != ".bswf") continue;
                cnt_swf++;
                if (!want_all_cat && _stricmp(ui_category, "swf") != 0) continue;
                if (filter && filter[0] && !imp_ci_contains(r, filter)) continue;
                total_matches++;
                if (emitted < 512u) {
                    if (emitted++ > 0) items_js.putc_raw(',');
                    items_js.puts_raw("{\"id\":"); items_js.put_json_str(r.c_str());
                    items_js.puts_raw(",\"res_type\":"); items_js.put_json_str(ext.c_str() + 1);
                    items_js.puts_raw(",\"ui_category\":\"swf\",\"size\":0,\"comp_mode\":0}");
                }
            }
        } else {
            df_diag_add(diags, 0, DF_SEV_ERROR, "DF_IMPORT_SOURCE_NOT_FOUND", resolved_root, 0,
                        "raw_swf source_root does not exist.");
            return 0;
        }
    } else if (_stricmp(game_kind, "stock2016") == 0) {
        df_core_ctx_t temp_core;
        memset(&temp_core, 0, sizeof(temp_core));
        const df_core_ctx_t *use_core = core;
        bool own_temp = false;
        if ((!use_core || !use_core->has_doom_install) && resolved_root && resolved_root[0]) {
            if (df_core_init(&temp_core, resolved_root, NULL, NULL) && temp_core.has_doom_install) {
                use_core = &temp_core;
                own_temp = true;
            }
        }
        if (use_core && use_core->has_doom_install) {
            df_stock_list_t list;
            memset(&list, 0, sizeof(list));
            const char *q = (filter && filter[0]) ? filter : "generated/swf/";
            if (df_core_stock_list(use_core, q, &list)) {
                for (size_t i = 0; i < list.count; ++i) {
                    std::string p = list.paths[i];
                    const char *cat = imp_ends_with_ci(p, ".bswf") ? "swf"
                                    : (imp_ends_with_ci(p, ".bimage") ? "icon" : "");
                    if (!cat[0]) continue;
                    bump_cat(cat);
                    if (!want_all_cat && _stricmp(cat, ui_category) != 0) continue;
                    total_matches++;
                    if (emitted < 512u) {
                        if (emitted++ > 0) items_js.putc_raw(',');
                        items_js.puts_raw("{\"id\":"); items_js.put_json_str(p.c_str());
                        items_js.puts_raw(",\"res_type\":\"stock2016\",\"ui_category\":"); items_js.put_json_str(cat);
                        items_js.puts_raw(",\"size\":0,\"comp_mode\":0}");
                    }
                }
                df_stock_list_free(&list);
            }
        }
        if (own_temp) df_core_shutdown(&temp_core);
    } else {
        df_diag_add(diags, 0, DF_SEV_ERROR, "DF_IMPORT_UNKNOWN_GAME_KIND", game_kind, 0,
                    "Unsupported game_kind for UI catalog (expected eternal, doom3, darkages, stock2016, or raw_swf).");
        return 0;
    }

    imp_strbuf_t js;
    js.puts_raw("{\"ok\":true,\"game\":"); js.put_json_str(game_kind);
    js.puts_raw(",\"source_root\":"); js.put_json_str(resolved_root ? resolved_root : "");
    js.appendf(",\"total_matches\":%llu,\"counts\":{\"swf\":%llu,\"icon\":%llu,\"atlas\":%llu,\"reticle\":%llu,\"font\":%llu,\"material\":%llu},\"items\":[",
               (unsigned long long)total_matches,
               (unsigned long long)cnt_swf, (unsigned long long)cnt_icon, (unsigned long long)cnt_atlas,
               (unsigned long long)cnt_ret, (unsigned long long)cnt_font, (unsigned long long)cnt_mat);
    js.puts_raw(items_js.buf.c_str());
    js.puts_raw("]}");
    if (out_json) *out_json = js.detach_malloc();
    return 1;
}

int imp_import_ui_element_impl(df_core_ctx_t *core, const df_import_ui_req_t *req,
                               const char *resolved_root,
                               df_import_ui_report_t *out_rep,
                               df_import_report_t *base_rep_opt,
                               df_diag_list_t *diags)
{
    df_import_report_t local_base;
    memset(&local_base, 0, sizeof(local_base));
    df_import_report_t *rep = base_rep_opt ? base_rep_opt : &local_base;

    std::string raw_slug_src = (req->as_name && req->as_name[0])
                             ? std::string(req->as_name)
                             : imp_filename_stem(strip_dollar_opts(req->asset_id));
    std::string slug = make_short_hud_slug(raw_slug_src.c_str(), "imported_ui");
    std::string salt;
    if (!imp_prepare_mod_workspace(req->into_mod_dir, slug.c_str(),
                                   human_title_from_slug(slug).c_str(), "hud",
                                   &salt, rep, diags)) {
        return 0;
    }

    /* 1. DOOM Eternal (IDCL v12) & DOOM: The Dark Ages (IDCL v13) */
    if (_stricmp(req->game_kind, "eternal") == 0 || _stricmp(req->game_kind, "darkages") == 0) {
        uint32_t ver = (_stricmp(req->game_kind, "darkages") == 0) ? 13u : 12u;
        const char *gtag = (_stricmp(req->game_kind, "darkages") == 0) ? "darkages" : "eternal";
        imp_idcl_mount_t mount;
        bool full_inst = is_full_idcl_install_root(resolved_root);
        if (!imp_idcl_mount(resolved_root, ver, full_inst ? IMP_IDCL_SCOPE_SHARED : IMP_IDCL_SCOPE_ALL, &mount, diags)) {
            return 0;
        }

        auto locate_entry = [&](const imp_idcl_mount_t &m) -> const imp_idcl_entry_t * {
            std::string needle = imp_norm_slashes(req->asset_id);
            std::string needle_clean = imp_to_lower(strip_dollar_opts(needle));
            /* Check "type:name" explicit form */
            size_t colon = needle.find(':');
            if (colon != std::string::npos && colon > 1u) {
                const imp_idcl_entry_t *ex = imp_idcl_find(m, needle.substr(0, colon), needle.substr(colon + 1u));
                if (ex) return ex;
            }
            const imp_idcl_entry_t *ci_exact = nullptr;
            const imp_idcl_entry_t *ui_sub = nullptr;
            const imp_idcl_entry_t *any_sub = nullptr;
            for (const auto &e : m.entries) {
                if (_stricmp(e.name.c_str(), needle.c_str()) == 0) return &e;
                if (!ci_exact && imp_to_lower(strip_dollar_opts(e.name)) == needle_clean) ci_exact = &e;
                if (imp_ci_contains(e.name, needle.c_str())) {
                    const char *cat = imp_classify_idcl_ui_category(e.res_type, e.name);
                    if (cat[0] && !ui_sub) ui_sub = &e;
                    if (!any_sub) any_sub = &e;
                }
            }
            return ci_exact ? ci_exact : (ui_sub ? ui_sub : any_sub);
        };

        const imp_idcl_entry_t *ent = locate_entry(mount);
        if (!ent && full_inst) {
            if (!imp_idcl_mount(resolved_root, ver, IMP_IDCL_SCOPE_ALL, &mount, diags)) return 0;
            ent = locate_entry(mount);
        }
        if (!ent) {
            df_diag_add(diags, 0, DF_SEV_ERROR, "DF_IMPORT_UI_NOT_FOUND", req->asset_id, 0,
                        "Requested UI element was not found in IDCL .resources archive.");
            return 0;
        }

        const char *cat = imp_classify_idcl_ui_category(ent->res_type, ent->name);
        if (_stricmp(ent->res_type.c_str(), "font") == 0 || strcmp(cat, "font") == 0) {
            if (!import_eternal_font_entry(mount, *ent, req->into_mod_dir, gtag, slug, rep, out_rep, diags)) {
                return 0;
            }
        } else if (_stricmp(ent->res_type.c_str(), "cswf") == 0) {
            if (!import_eternal_cswf_entry(mount, *ent, req->into_mod_dir, gtag, slug,
                                           req->emit_crosshair_decl != 0, rep, out_rep, diags)) {
                return 0;
            }
        } else if (_stricmp(ent->res_type.c_str(), "rs_streamfile") == 0 ||
                   _stricmp(ent->res_type.c_str(), "material2") == 0 ||
                   _stricmp(ent->res_type.c_str(), "weaponreticleswfinfo") == 0 ||
                   ent->res_type == ".decl") {
            std::vector<uint8_t> raw;
            if (!imp_idcl_read(mount, *ent, &raw, diags)) return 0;
            std::string stage_rel = std::string(".studio/sources/") + gtag + "/" + slug + "/source.decl";
            imp_stage_source_bytes(req->into_mod_dir, stage_rel, raw.data(), raw.size(), rep);
            strncpy_s(out_rep->staged_manifest_rel, sizeof(out_rep->staged_manifest_rel), stage_rel.c_str(), _TRUNCATE);

            std::string txt((const char *)raw.data(), raw.size());
            bool is_ret = (_stricmp(ent->res_type.c_str(), "weaponreticleswfinfo") == 0) ||
                          strcmp(cat, "reticle") == 0 || (req->emit_crosshair_decl != 0);

            const imp_idcl_entry_t *img_target = nullptr;
            const imp_idcl_entry_t *swf_target = nullptr;
            std::string fpath;
            if (extract_filepath_from_decl_text(txt, fpath)) {
                if (imp_ends_with_ci(fpath, ".swf")) {
                    swf_target = imp_idcl_find(mount, "cswf", imp_norm_slashes(fpath));
                } else {
                    img_target = find_idcl_image_for_path(mount, fpath);
                }
            }
            if (!img_target && !swf_target) {
                std::vector<std::pair<std::string, std::string>> deps;
                imp_idcl_dependencies(mount, *ent, &deps);
                for (const auto &dp : deps) {
                    if (!img_target && _stricmp(dp.first.c_str(), "image") == 0) {
                        img_target = imp_idcl_find(mount, dp.first, dp.second);
                    } else if (!swf_target && _stricmp(dp.first.c_str(), "cswf") == 0) {
                        swf_target = imp_idcl_find(mount, dp.first, dp.second);
                    }
                }
            }
            if (img_target) {
                std::vector<uint8_t> rgba;
                int w = 0, h = 0;
                imp_bim_info_t binfo;
                if (!imp_bim_decode_rgba(mount, *img_target, &rgba, &w, &h, &binfo, diags)) return 0;
                if (!emit_hud_rgba_material(req->into_mod_dir, gtag, slug, rgba.data(), w, h, is_ret, rep, out_rep, diags)) {
                    return 0;
                }
                strncpy_s(out_rep->ui_category, sizeof(out_rep->ui_category), is_ret ? "reticle" : "material", _TRUNCATE);
            } else if (swf_target) {
                if (!import_eternal_cswf_entry(mount, *swf_target, req->into_mod_dir, gtag, slug,
                                               is_ret, rep, out_rep, diags)) {
                    return 0;
                }
            } else {
                df_diag_add(diags, 0, DF_SEV_ERROR, "DF_IMPORT_UI_DECL_NO_IMAGE", ent->name.c_str(), 0,
                            "UI declaration does not reference a decodable BIM v21 image or cswf movie.");
                return 0;
            }
        } else if (_stricmp(ent->res_type.c_str(), "image") == 0 ||
                   ent->res_type == ".png" || ent->res_type == ".tga" || ent->res_type == ".bimage") {
            std::vector<uint8_t> rgba;
            int w = 0, h = 0;
            std::string fmt_label = "RGBA8";
            if (!ent->loose_disk_path.empty() && (ent->res_type == ".png" || ent->res_type == ".tga")) {
                uint8_t *loaded = NULL;
                if (!df_image_load_rgba8(ent->loose_disk_path.c_str(), &loaded, &w, &h, diags) || !loaded) {
                    return 0;
                }
                rgba.assign(loaded, loaded + (size_t)w * (size_t)h * 4u);
                free(loaded);
            } else {
                imp_bim_info_t binfo;
                if (!imp_bim_decode_rgba(mount, *ent, &rgba, &w, &h, &binfo, diags)) return 0;
                const char *fl = imp_bim_format_label(binfo.texture_format);
                if (fl && fl[0]) fmt_label = fl;
            }

            bool is_ret = (strcmp(cat, "reticle") == 0) || (req->emit_crosshair_decl != 0);
            if (!emit_hud_rgba_material(req->into_mod_dir, gtag, slug, rgba.data(), w, h, is_ret, rep, out_rep, diags)) {
                return 0;
            }
            const char *eff_cat = is_ret ? "reticle" : (cat[0] ? cat : "icon");
            strncpy_s(out_rep->ui_category, sizeof(out_rep->ui_category), eff_cat, _TRUNCATE);

            std::string manifest_rel = std::string(".studio/sources/") + gtag + "/" + slug + "/image_manifest.json";
            imp_strbuf_t mjs;
            mjs.puts_raw("{\n  \"source_image\": "); mjs.put_json_str(ent->name.c_str());
            mjs.puts_raw(",\n  \"format\": "); mjs.put_json_str(fmt_label.c_str());
            mjs.appendf(",\n  \"width\": %d,\n  \"height\": %d\n}\n", w, h);
            imp_stage_source_bytes(req->into_mod_dir, manifest_rel, mjs.buf.data(), mjs.buf.size(), rep);
            strncpy_s(out_rep->staged_manifest_rel, sizeof(out_rep->staged_manifest_rel), manifest_rel.c_str(), _TRUNCATE);
        } else {
            df_diag_add(diags, 0, DF_SEV_ERROR, "DF_IMPORT_UI_UNSUPPORTED_TYPE", ent->res_type.c_str(), 0,
                        "Selected IDCL resource type is not a supported UI/HUD element.");
            return 0;
        }
    }
    /* 2. DOOM 3 (.pk4 / loose UI textures, crosshairs, .gui) */
    else if (_stricmp(req->game_kind, "doom3") == 0) {
        imp_zip_vfs_t vfs;
        if (!imp_zip_vfs_mount(resolved_root, NULL, NULL, &vfs, diags)) return 0;

        const imp_vfs_entry_t *ent = imp_zip_vfs_find(vfs, req->asset_id);
        if (!ent) {
            for (const auto &e : vfs.entries) {
                if (imp_ci_contains(e.vpath, req->asset_id)) { ent = &e; break; }
            }
        }
        if (!ent) {
            df_diag_add(diags, 0, DF_SEV_ERROR, "DF_IMPORT_UI_NOT_FOUND", req->asset_id, 0,
                        "Requested DOOM 3 UI element was not found in .pk4 / directory.");
            return 0;
        }

        std::vector<uint8_t> bytes;
        if (!imp_zip_vfs_read(vfs, *ent, &bytes, diags)) return 0;
        std::string ext = imp_filename_ext_lower(ent->vpath);
        std::string stage_dir = ".studio/sources/doom3/" + slug;
        std::string stage_rel = stage_dir + "/source" + (ext.empty() ? ".dat" : ext);
        imp_stage_source_bytes(req->into_mod_dir, stage_rel, bytes.data(), bytes.size(), rep);
        strncpy_s(out_rep->staged_manifest_rel, sizeof(out_rep->staged_manifest_rel), stage_rel.c_str(), _TRUNCATE);

        const imp_vfs_entry_t *img_ent = nullptr;
        std::vector<uint8_t> img_bytes;
        if (ext == ".tga" || ext == ".png" || ext == ".jpg") {
            img_ent = ent;
            img_bytes = std::move(bytes);
        } else if (ext == ".gui") {
            std::string gtxt((const char *)bytes.data(), bytes.size());
            /* Locate first referenced guis/assets or ui texture inside .gui */
            for (const auto &cand : vfs.entries) {
                std::string cext = imp_filename_ext_lower(cand.vpath);
                if (cext != ".tga" && cext != ".png") continue;
                std::string no_ext = strip_extension(cand.vpath);
                if (imp_ci_contains(gtxt, no_ext.c_str())) {
                    if (imp_zip_vfs_read(vfs, cand, &img_bytes, diags)) {
                        img_ent = &cand;
                        break;
                    }
                }
            }
            if (!img_ent) {
                df_diag_add(diags, 0, DF_SEV_ERROR, "DF_IMPORT_DOOM3_GUI_NO_TEXTURE", ent->vpath.c_str(), 0,
                            "DOOM 3 .gui file references no decodable .tga/.png texture in mounted .pk4 archives.");
                return 0;
            }
        } else {
            df_diag_add(diags, 0, DF_SEV_ERROR, "DF_IMPORT_UI_UNSUPPORTED_TYPE", ent->vpath.c_str(), 0,
                        "Unsupported DOOM 3 UI file extension (expected .tga, .png, or .gui).");
            return 0;
        }

        std::string iext = imp_filename_ext_lower(img_ent->vpath);
        std::string tmp_img = imp_join_path(req->into_mod_dir, stage_dir + "/_decoded_in" + iext);
        imp_write_raw_bytes(tmp_img, img_bytes.data(), img_bytes.size());
        uint8_t *rgba = NULL;
        int w = 0, h = 0;
        int lok = df_image_load_rgba8(tmp_img.c_str(), &rgba, &w, &h, diags);
        DeleteFileA(tmp_img.c_str());
        if (!lok || !rgba) return 0;

        bool is_ret = imp_ci_contains(ent->vpath, "crosshair") || imp_ci_contains(ent->vpath, "reticle") ||
                      (req->emit_crosshair_decl != 0);
        bool eok = emit_hud_rgba_material(req->into_mod_dir, "doom3", slug, rgba, w, h, is_ret, rep, out_rep, diags);
        free(rgba);
        if (!eok) return 0;
        strncpy_s(out_rep->ui_category, sizeof(out_rep->ui_category), is_ret ? "reticle" : "icon", _TRUNCATE);
    }
    /* 3. Raw SWF (FWS/CWS .swf) or DOOM 2016 BSW v23 (.bswf) */
    else if (_stricmp(req->game_kind, "raw_swf") == 0) {
        std::string src_path = req->asset_id;
        if (resolved_root && resolved_root[0] && imp_dir_exists(resolved_root) && !imp_file_exists(src_path)) {
            src_path = imp_join_path(resolved_root, req->asset_id);
        } else if (resolved_root && resolved_root[0] && imp_file_exists(resolved_root) && !imp_file_exists(src_path)) {
            src_path = resolved_root;
        }
        std::vector<uint8_t> swf_bytes;
        if (!imp_read_file_bytes(src_path, &swf_bytes) || swf_bytes.size() < 8u) {
            df_diag_add(diags, 0, DF_SEV_ERROR, "DF_IMPORT_RAW_SWF_READ_FAILED", src_path.c_str(), 0,
                        "Could not read .swf / .bswf source file.");
            return 0;
        }

        std::string ext = imp_filename_ext_lower(src_path);
        std::string stage_rel = ".studio/sources/raw_swf/" + slug + "/source" + (ext.empty() ? ".swf" : ext);
        imp_stage_source_bytes(req->into_mod_dir, stage_rel, swf_bytes.data(), swf_bytes.size(), rep);
        strncpy_s(out_rep->staged_manifest_rel, sizeof(out_rep->staged_manifest_rel), stage_rel.c_str(), _TRUNCATE);

        df_swf::Movie movie;
        if (swf_bytes.size() >= 4u && be32(swf_bytes.data()) == DF_BSW_MAGIC_V23) {
            if (!df_swf::parse_bsw23(swf_bytes.data(), swf_bytes.size(), movie, NULL, diags)) return 0;
        } else {
            if (!df_swf::parse_raw_swf_bytes(swf_bytes.data(), swf_bytes.size(), src_path.c_str(), movie, diags)) {
                return 0;
            }
        }

        std::vector<uint8_t> bsw_bytes;
        if (!df_swf::serialize_bsw23(movie, bsw_bytes, diags)) return 0;
        std::string bswf_rel = "movies/" + slug + ".bswf";
        if (!imp_write_binary_with_undo(req->into_mod_dir, bswf_rel.c_str(), bsw_bytes.data(), bsw_bytes.size(), rep, diags)) {
            return 0;
        }

        std::string tmp_bim = imp_join_path(req->into_mod_dir, ".studio/local/_tmp_raw_swf.bimage");
        imp_ensure_parent_dir(tmp_bim);
        if (!df_swf::pack_and_write_swf_bimage(movie, tmp_bim.c_str(), diags)) return 0;
        std::vector<uint8_t> bim_bytes;
        imp_read_file_bytes(tmp_bim, &bim_bytes);

        uint32_t dw = 0, dh = 0;
        uint8_t *dec_rgba = NULL;
        if (df_decode_swf_bimage_rgba(tmp_bim.c_str(), &dw, &dh, &dec_rgba, diags) && dec_rgba) {
            emit_hud_rgba_material(req->into_mod_dir, "raw_swf", slug, dec_rgba, (int)dw, (int)dh,
                                   req->emit_crosshair_decl != 0, rep, out_rep, diags);
            free(dec_rgba);
        }
        DeleteFileA(tmp_bim.c_str());

        std::string swf_bim_rel = "movies/" + slug + ".bimage";
        if (!imp_write_binary_with_undo(req->into_mod_dir, swf_bim_rel.c_str(), bim_bytes.data(), bim_bytes.size(), rep, diags)) {
            return 0;
        }

        std::string ui_rel = ".studio/huds/" + slug + ".ui.json";
        std::string ui_abs = imp_join_path(req->into_mod_dir, ui_rel);
        std::string bswf_abs = imp_join_path(req->into_mod_dir, bswf_rel);
        imp_ensure_parent_dir(ui_abs);
        if (df_decompile_swf(bswf_abs.c_str(), ui_abs.c_str(), diags)) {
            std::string ui_txt;
            if (imp_read_file_text(ui_abs, &ui_txt)) {
                imp_write_cst_file(req->into_mod_dir, ui_rel.c_str(), ui_txt, rep, diags);
            }
        }
        out_rep->dict_count = (int)movie.dict.size();
        strncpy_s(out_rep->ui_category, sizeof(out_rep->ui_category),
                  req->emit_crosshair_decl ? "reticle" : "swf", _TRUNCATE);
        strncpy_s(out_rep->ui_recipe_rel, sizeof(out_rep->ui_recipe_rel), ui_rel.c_str(), _TRUNCATE);
    }
    /* 4. Stock DOOM 2016 (.bimage) */
    else if (_stricmp(req->game_kind, "stock2016") == 0) {
        df_core_ctx_t temp_core;
        memset(&temp_core, 0, sizeof(temp_core));
        const df_core_ctx_t *use_core = core;
        bool own_temp = false;
        if ((!use_core || !use_core->has_doom_install) && resolved_root && resolved_root[0]) {
            if (df_core_init(&temp_core, resolved_root, NULL, NULL) && temp_core.has_doom_install) {
                use_core = &temp_core;
                own_temp = true;
            }
        }
        if (!use_core || !use_core->has_doom_install) {
            if (own_temp) df_core_shutdown(&temp_core);
            df_diag_add(diags, 0, DF_SEV_ERROR, "DF_IMPORT_STOCK_NO_INSTALL", req->asset_id, 0,
                        "DOOM 2016 install is required for stock2016 UI import.");
            return 0;
        }
        unsigned char *raw = NULL;
        size_t raw_len = 0;
        if (!df_core_stock_read(use_core, req->asset_id, &raw, &raw_len) || !raw) {
            if (own_temp) df_core_shutdown(&temp_core);
            df_diag_add(diags, 0, DF_SEV_ERROR, "DF_IMPORT_STOCK_NOT_FOUND", req->asset_id, 0,
                        "Requested DOOM 2016 UI resource was not found in mounted archives.");
            return 0;
        }
        df_bimage_file_t bim;
        memset(&bim, 0, sizeof(bim));
        bool ok = false;
        if (df_bimage_parse(raw, raw_len, &bim, diags) && bim.mip_record_count > 0) {
            uint8_t *rgba = NULL;
            uint32_t w = 0, h = 0;
            if (df_bimage_decode_mip_rgba8(&bim, 0, &rgba, &w, &h, diags) && rgba) {
                ok = emit_hud_rgba_material(req->into_mod_dir, "stock2016", slug, rgba, (int)w, (int)h,
                                            req->emit_crosshair_decl != 0, rep, out_rep, diags);
                free(rgba);
                strncpy_s(out_rep->ui_category, sizeof(out_rep->ui_category),
                          req->emit_crosshair_decl ? "reticle" : "icon", _TRUNCATE);
            }
            df_bimage_free(&bim);
        } else {
            df_diag_add(diags, 0, DF_SEV_ERROR, "DF_IMPORT_STOCK_UNSUPPORTED_ASSET", req->asset_id, 0,
                        "Stock DOOM 2016 UI import requires a decodable BIM v7 .bimage resource.");
        }
        free(raw);
        if (own_temp) df_core_shutdown(&temp_core);
        if (!ok) return 0;
    } else {
        df_diag_add(diags, 0, DF_SEV_ERROR, "DF_IMPORT_UNKNOWN_GAME_KIND", req->game_kind, 0,
                    "Unsupported game_kind for UI import.");
        return 0;
    }

    out_rep->files_written = rep->files_written;
    out_rep->ok = 1;
    if (base_rep_opt) {
        if (out_rep->crosshair_rel[0]) {
            strncpy_s(base_rep_opt->primary_decl_rel, sizeof(base_rep_opt->primary_decl_rel),
                      out_rep->crosshair_rel, _TRUNCATE);
        } else if (out_rep->material_path[0]) {
            std::string mdecl = std::string(out_rep->material_path) + ".decl";
            strncpy_s(base_rep_opt->primary_decl_rel, sizeof(base_rep_opt->primary_decl_rel),
                      mdecl.c_str(), _TRUNCATE);
        } else if (out_rep->font_id[0]) {
            std::string fjson = std::string("fonts/") + out_rep->font_id + ".json";
            strncpy_s(base_rep_opt->primary_decl_rel, sizeof(base_rep_opt->primary_decl_rel),
                      fjson.c_str(), _TRUNCATE);
        }
        if (out_rep->ui_recipe_rel[0]) {
            strncpy_s(base_rep_opt->recipe_rel, sizeof(base_rep_opt->recipe_rel),
                      out_rep->ui_recipe_rel, _TRUNCATE);
        }
        base_rep_opt->ok = 1;
    }
    return 1;
}
