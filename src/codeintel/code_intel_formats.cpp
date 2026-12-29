/* code_intel_formats.cpp -- Structured DOOM 2016 cooked binary decompiler
 * (.bmd6skl, .bmd6model, .bmd6anim, .bmodel, .dmodel, .pmodel, .bimage, .mega2,
 * .bcm, .baas_*, .sbsp, .ambientsh, .bswf, .bnk, .wem, .wav, .dat idf+/idf* font),
 * < 5 ms document symbol outliner, workspace search & transactional undo-backed
 * replace, cross-file find-references, safe workspace symbol/slug rename, and
 * comment-preserving deterministic formatter (.decl / native decls, .lua, .json/.md6rig).
 * Pure 7-bit ASCII.
 */
#define WIN32_LEAN_AND_MEAN
#define NOMINMAX
#include <windows.h>

#include "code_intel_internal.h"
#include "../cook/model/df_model_ext.h"
#include "../cook/image/df_image_ext.h"
#include "../cook/world/df_world_ext.h"
#include "../cook/light/df_light_ext.h"
#include "../cook/swf/df_swf_ext.h"
#include "../cook/audio/df_audio_ext.h"

#include <algorithm>
#include <cctype>
#include <cmath>
#include <cstdarg>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <regex>

namespace dfci {

/* =========================================================================
 * Endian Readers & Hex+ASCII Dump Formatter
 * ========================================================================= */

static uint16_t fmt_rd_u16le(const uint8_t *p)
{
    return (uint16_t)((uint16_t)p[0] | ((uint16_t)p[1] << 8));
}

static uint16_t fmt_rd_u16be(const uint8_t *p)
{
    return (uint16_t)(((uint16_t)p[0] << 8) | (uint16_t)p[1]);
}

static int16_t fmt_rd_s16be(const uint8_t *p)
{
    return (int16_t)fmt_rd_u16be(p);
}

static uint32_t fmt_rd_u32le(const uint8_t *p)
{
    return (uint32_t)p[0] |
           ((uint32_t)p[1] << 8) |
           ((uint32_t)p[2] << 16) |
           ((uint32_t)p[3] << 24);
}

static uint32_t fmt_rd_u32be(const uint8_t *p)
{
    return ((uint32_t)p[0] << 24) |
           ((uint32_t)p[1] << 16) |
           ((uint32_t)p[2] << 8) |
           (uint32_t)p[3];
}

static int32_t fmt_rd_i32be(const uint8_t *p)
{
    return (int32_t)fmt_rd_u32be(p);
}

static uint64_t fmt_rd_u64le(const uint8_t *p)
{
    return (uint64_t)fmt_rd_u32le(p) | ((uint64_t)fmt_rd_u32le(p + 4) << 32);
}

static float fmt_rd_f32be(const uint8_t *p)
{
    uint32_t u = fmt_rd_u32be(p);
    float f = 0.0f;
    std::memcpy(&f, &u, sizeof(f));
    return f;
}

static std::string build_hex_ascii_dump(const uint8_t *bytes, size_t len, size_t max_bytes = 4096)
{
    if (!bytes || len == 0) return "// (0 bytes)\n";
    size_t cap = std::min<size_t>(len, max_bytes);
    std::string out;
    out.reserve((cap / 16 + 4) * 78);
    char row[128];
    for (size_t off = 0; off < cap; off += 16) {
        size_t n = std::min<size_t>(16, cap - off);
        char hex_part[64];
        char asc_part[20];
        size_t hp = 0;
        for (size_t i = 0; i < 16; i++) {
            if (i == 8) hex_part[hp++] = ' ';
            if (i < n) {
                std::snprintf(hex_part + hp, sizeof(hex_part) - hp, "%02X ", bytes[off + i]);
                hp += 3;
                uint8_t b = bytes[off + i];
                asc_part[i] = (b >= 0x20 && b <= 0x7E) ? (char)b : '.';
            } else {
                hex_part[hp++] = ' ';
                hex_part[hp++] = ' ';
                hex_part[hp++] = ' ';
                asc_part[i] = ' ';
            }
        }
        hex_part[hp] = '\0';
        asc_part[n] = '\0';
        std::snprintf(row, sizeof(row), "%08zX  %s |%s|\n", off, hex_part, asc_part);
        out += row;
    }
    if (len > cap) {
        std::snprintf(row, sizeof(row), "// ... (%zu additional bytes omitted; total %zu bytes)\n",
                      len - cap, len);
        out += row;
    }
    return out;
}

static const char *bim_fmt_label(uint8_t fmt)
{
    switch (fmt) {
        case DF_BIM_FMT_RGBA16F: return "FMT_RGBA16F (2)";
        case DF_BIM_FMT_RGBA8:   return "FMT_RGBA8 (3)";
        case DF_BIM_FMT_ALPHA8:  return "FMT_ALPHA8 (5)";
        case DF_BIM_FMT_L8A8:    return "FMT_L8A8 (6)";
        case DF_BIM_FMT_BC1:     return "FMT_DXT1 / BC1 (10)";
        case DF_BIM_FMT_BC3:     return "FMT_DXT5 / BC3 (11)";
        case DF_BIM_FMT_BC6H:    return "FMT_BC6H_UF16 (22)";
        case DF_BIM_FMT_BC7:     return "FMT_BC7 (23)";
        case DF_BIM_FMT_BC4:     return "FMT_RGTC1 / BC4 (24)";
        case DF_BIM_FMT_BC5:     return "FMT_RGTC2 / BC5 (25)";
        default:                 return "FMT_UNKNOWN";
    }
}

static const char *bim_tt_label(uint32_t tt)
{
    switch (tt) {
        case DF_BIM_TT_2D:    return "TT_2D";
        case DF_BIM_TT_3D:    return "TT_3D";
        case DF_BIM_TT_CUBIC: return "TT_CUBIC";
        default:              return "TT_UNKNOWN";
    }
}

static const char *hirc_type_label(uint8_t t)
{
    switch (t) {
        case 1:  return "Settings";
        case DF_HIRC_SOUND:       return "Sound";
        case DF_HIRC_ACTION:      return "Action";
        case DF_HIRC_EVENT:       return "Event";
        case DF_HIRC_RANSEQ_CNTR: return "RanSeqCntr";
        case DF_HIRC_SWITCH_CNTR: return "SwitchCntr";
        case DF_HIRC_ACTOR_MIXER: return "ActorMixer";
        case 8:  return "AudioBus";
        case DF_HIRC_LAYER_CNTR:  return "LayerCntr";
        case 10: return "MusicSegment";
        case 11: return "MusicTrack";
        case 12: return "MusicSwitchCntr";
        case 13: return "MusicRanSeqCntr";
        case DF_HIRC_ATTENUATION: return "Attenuation";
        case DF_HIRC_FX_CUSTOM:   return "FxCustom";
        case DF_HIRC_ENVELOPE:    return "Envelope";
        default: return "Object";
    }
}

static int compute_aas_bsp_max_depth(const uint8_t *node_lump, uint32_t node_count)
{
    if (!node_lump || node_count < 2) return (int)node_count;
    struct StackItem { uint32_t idx; int depth; };
    std::vector<StackItem> st;
    std::vector<uint8_t> seen(node_count, 0);
    st.push_back({ 1u, 1 });
    int max_d = 1;
    while (!st.empty()) {
        StackItem cur = st.back();
        st.pop_back();
        if (cur.idx == 0 || cur.idx >= node_count) continue;
        if (cur.depth > max_d) max_d = cur.depth;
        if (seen[cur.idx] || cur.depth > 512) continue;
        seen[cur.idx] = 1;
        const uint8_t *np = node_lump + (size_t)cur.idx * 16u;
        int32_t front = fmt_rd_i32be(np + 8u);
        int32_t back = fmt_rd_i32be(np + 12u);
        if (front > 0 && (uint32_t)front < node_count) st.push_back({ (uint32_t)front, cur.depth + 1 });
        if (back > 0 && (uint32_t)back < node_count) st.push_back({ (uint32_t)back, cur.depth + 1 });
    }
    return max_d;
}

static void sb_appendf(std::string &out, const char *fmt, ...)
{
    char tmp[1024];
    va_list ap;
    va_start(ap, fmt);
    int n = std::vsnprintf(tmp, sizeof(tmp), fmt, ap);
    va_end(ap);
    if (n > 0) {
        out.append(tmp, (size_t)std::min<int>(n, (int)sizeof(tmp) - 1));
    }
}

/* =========================================================================
 * Workspace File Scanner & Editable Filter
 * ========================================================================= */

static bool is_cooked_binary_ext_low(const std::string &ext)
{
    if (ext.empty()) return false;
    if (ci_starts_with(ext, ".baas_")) return true;
    static const char *const k_bin_exts[] = {
        ".bmd6skl", ".bmd6model", ".bmd6anim", ".bmodel", ".dmodel", ".pmodel",
        ".bimage", ".mega2", ".bcm", ".sbsp", ".ambientsh", ".bswf",
        ".bnk", ".wem", ".wav", ".ogg", ".flac", ".png", ".tga", ".jpg", ".jpeg",
        ".bmp", ".hdr", ".exr", ".glb", ".fbx", ".ttf", ".otf", ".zip", ".dat", ".idf",
        ".rawmap", ".exe", ".dll", ".pdb", ".bin"
    };
    for (const char *be : k_bin_exts) {
        if (ext == be) return true;
    }
    return false;
}

static bool is_searchable_text_file(const std::string &rel_slash, const std::vector<uint8_t> &bytes)
{
    std::string ext = ci_file_ext_low(rel_slash);
    if (is_cooked_binary_ext_low(ext)) return false;
    if (ci_is_decl_like_ext(ext) || ext == ".lua" || ext == ".json" || ext == ".md6rig" ||
        ext == ".vmtr" || ext == ".fga" || ext == ".map" || ext == ".lang" ||
        ext == ".txt" || ext == ".md" || ext == ".cfg" || ext == ".fgd") {
        return true;
    }
    if (bytes.empty() || bytes.size() > (2u << 20)) return false;
    size_t check_n = std::min<size_t>(bytes.size(), 2048);
    for (size_t i = 0; i < check_n; i++) {
        if (bytes[i] == 0) return false;
    }
    return true;
}

static void collect_editable_mod_files_rec(const std::string &root_dir,
                                           const std::string &abs_dir,
                                           const std::string &rel_prefix,
                                           int depth,
                                           std::vector<std::string> &out_rels)
{
    if (depth > 18 || out_rels.size() > 8000) return;
    WIN32_FIND_DATAA fd;
    HANDLE h = FindFirstFileA(ci_path_join(abs_dir, "*").c_str(), &fd);
    if (h == INVALID_HANDLE_VALUE) return;
    do {
        std::string name = fd.cFileName;
        if (name == "." || name == "..") continue;
        if (name.find(".df_tmp_") != std::string::npos || name.find(".ui_tmp_") != std::string::npos) continue;

        std::string child_rel = rel_prefix.empty() ? name : (rel_prefix + "/" + name);
        std::string child_abs = ci_path_join(abs_dir, name);
        if (fd.dwFileAttributes & FILE_ATTRIBUTE_DIRECTORY) {
            if (depth == 0 && (_stricmp(name.c_str(), ".git") == 0 ||
                               _stricmp(name.c_str(), ".build") == 0 ||
                               _stricmp(name.c_str(), ".builds") == 0 ||
                               _stricmp(name.c_str(), "__pycache__") == 0)) {
                continue;
            }
            if (_stricmp(child_rel.c_str(), ".studio/local") == 0 ||
                _stricmp(child_rel.c_str(), ".studio/ledger") == 0) {
                continue;
            }
            collect_editable_mod_files_rec(root_dir, child_abs, child_rel, depth + 1, out_rels);
        } else {
            std::string ext = ci_file_ext_low(child_rel);
            if (!is_cooked_binary_ext_low(ext)) {
                out_rels.push_back(child_rel);
            }
        }
    } while (FindNextFileA(h, &fd));
    FindClose(h);
}

static bool wildcard_match_ci(const char *pat, const char *str)
{
    while (*pat) {
        if (*pat == '*') {
            while (*pat == '*') pat++;
            if (!*pat) return true;
            while (*str) {
                if (wildcard_match_ci(pat, str)) return true;
                str++;
            }
            return false;
        } else if (*pat == '?') {
            if (!*str) return false;
            pat++;
            str++;
        } else {
            char a = (char)std::tolower((unsigned char)*pat);
            char b = (char)std::tolower((unsigned char)*str);
            if (a == '\\') a = '/';
            if (b == '\\') b = '/';
            if (a != b) return false;
            pat++;
            str++;
        }
    }
    return *str == '\0';
}

static bool matches_file_globs(const std::string &rel_slash, const std::string &glob_list)
{
    std::string g = ci_trim(glob_list);
    if (g.empty() || g == "*") return true;
    std::string base = rel_slash;
    size_t sl = base.rfind('/');
    if (sl != std::string::npos) base = base.substr(sl + 1);

    size_t p = 0;
    while (p < g.size()) {
        size_t e = g.find_first_of(",;", p);
        std::string item = ci_trim(g.substr(p, e == std::string::npos ? std::string::npos : e - p));
        if (!item.empty()) {
            bool has_slash = (item.find('/') != std::string::npos || item.find('\\') != std::string::npos);
            if (has_slash) {
                if (wildcard_match_ci(item.c_str(), rel_slash.c_str())) return true;
            } else {
                if (wildcard_match_ci(item.c_str(), base.c_str()) ||
                    wildcard_match_ci(item.c_str(), rel_slash.c_str())) {
                    return true;
                }
            }
        }
        if (e == std::string::npos) break;
        p = e + 1;
    }
    return false;
}

static bool normalize_safe_mod_rel_path(const std::string &raw, std::string &out_rel)
{
    out_rel.clear();
    std::string s = ci_trim(ci_to_forward(raw));
    while (!s.empty() && s.front() == '/') s.erase(0, 1);
    if (s.empty() || s.find(':') != std::string::npos || s.find("..") != std::string::npos) return false;
    for (char c : s) {
        unsigned char uc = (unsigned char)c;
        if (uc < 0x20 || uc > 0x7E || c == '"' || c == '*' || c == '?' || c == '<' || c == '>' || c == '|') {
            return false;
        }
    }
    out_rel = s;
    return true;
}

static void split_lines_keep_text(const std::string &txt, std::vector<std::string> &out_lines)
{
    out_lines.clear();
    size_t p = 0;
    while (p <= txt.size()) {
        size_t e = txt.find('\n', p);
        if (e == std::string::npos) {
            out_lines.push_back(txt.substr(p));
            break;
        }
        std::string l = txt.substr(p, e - p);
        if (!l.empty() && l.back() == '\r') l.pop_back();
        out_lines.push_back(std::move(l));
        p = e + 1;
    }
}

static void serialize_jval_2space(const df_jval_t *v, df_jbuf_t *b, int indent)
{
    auto put_indent = [&](int n) {
        for (int k = 0; k < n; k++) df_jbuf_raw(b, "  ");
    };
    if (!v || v->type == DF_JSON_NULL) {
        df_jbuf_raw(b, "null");
        return;
    }
    if (v->type == DF_JSON_BOOL) {
        df_jbuf_bool(b, v->bval ? 1 : 0);
        return;
    }
    if (v->type == DF_JSON_NUMBER) {
        if (v->is_int) df_jbuf_i64(b, v->ival);
        else df_jbuf_f64(b, v->nval);
        return;
    }
    if (v->type == DF_JSON_STRING) {
        df_jbuf_str(b, v->sval ? v->sval : "");
        return;
    }
    if (v->type == DF_JSON_ARRAY) {
        if (v->count == 0) {
            df_jbuf_raw(b, "[]");
            return;
        }
        df_jbuf_raw(b, "[\n");
        for (size_t i = 0; i < v->count; i++) {
            put_indent(indent + 1);
            serialize_jval_2space(v->items[i], b, indent + 1);
            if (i + 1 < v->count) df_jbuf_raw(b, ",");
            df_jbuf_raw(b, "\n");
        }
        put_indent(indent);
        df_jbuf_raw(b, "]");
        return;
    }
    if (v->type == DF_JSON_OBJECT) {
        if (v->count == 0) {
            df_jbuf_raw(b, "{}");
            return;
        }
        df_jbuf_raw(b, "{\n");
        for (size_t i = 0; i < v->count; i++) {
            put_indent(indent + 1);
            df_jbuf_str(b, v->pairs[i].key ? v->pairs[i].key : "");
            df_jbuf_raw(b, ": ");
            serialize_jval_2space(v->pairs[i].val, b, indent + 1);
            if (i + 1 < v->count) df_jbuf_raw(b, ",");
            df_jbuf_raw(b, "\n");
        }
        put_indent(indent);
        df_jbuf_raw(b, "}");
        return;
    }
}

/* =========================================================================
 * Symbol Extraction Helpers for Find-References & Safe Rename
 * ========================================================================= */

struct CursorSymbolTarget {
    bool ok = false;
    std::string symbol;         /* primary display symbol */
    std::string kind;           /* decl, asset, lua_symbol, socket_tag, anim_clip, lang_string, toybox_tile */
    std::string decl_rel_path;  /* mod-relative defining .decl path if backed by a mod decl file */
    std::string short_slug;     /* basename slug without folder or .decl */
    std::vector<std::string> match_aliases; /* exact string forms that refer to this target */
};

static void add_unique_ci(std::vector<std::string> &vec, const std::string &val)
{
    if (val.empty()) return;
    for (const std::string &e : vec) {
        if (_stricmp(e.c_str(), val.c_str()) == 0) return;
    }
    vec.push_back(val);
}

static void build_decl_aliases_for_rel(const std::string &decl_rel,
                                       std::string &out_short_slug,
                                       std::vector<std::string> &out_aliases)
{
    std::string fwd = ci_to_forward(decl_rel);
    add_unique_ci(out_aliases, fwd);
    std::string no_ext = ci_strip_ext(fwd);
    if (ci_ends_with_ci(no_ext, ".md6")) no_ext = no_ext.substr(0, no_ext.size() - 4);
    add_unique_ci(out_aliases, no_ext);

    size_t sl = no_ext.rfind('/');
    out_short_slug = (sl == std::string::npos) ? no_ext : no_ext.substr(sl + 1);
    add_unique_ci(out_aliases, out_short_slug);

    if (ci_starts_with_ci(no_ext, "decls/entitydef/")) {
        add_unique_ci(out_aliases, no_ext.substr(16));
    } else if (ci_starts_with_ci(no_ext, "decls/weapon/")) {
        add_unique_ci(out_aliases, no_ext.substr(13));
        add_unique_ci(out_aliases, "weapons/" + no_ext.substr(13));
    } else if (ci_starts_with_ci(no_ext, "decls/material2/")) {
        add_unique_ci(out_aliases, no_ext.substr(16));
        add_unique_ci(out_aliases, "materials/" + no_ext.substr(16));
    } else if (ci_starts_with_ci(no_ext, "decls/")) {
        add_unique_ci(out_aliases, no_ext.substr(6));
    }
}

static std::string find_mod_decl_for_token(const df_code_intel_ctx_t *ctx, const std::string &tok)
{
    if (!ctx || tok.empty()) return std::string();
    std::string clean = ci_to_forward(tok);
    while (!clean.empty() && clean.front() == '/') clean.erase(0, 1);
    std::string low = ci_lower(clean);

    std::shared_lock<std::shared_mutex> rlk(ctx->mu);
    auto it = ctx->mod_file_by_low.find(low);
    if (it != ctx->mod_file_by_low.end()) return it->second;

    const char *folders[] = {
        "", "entities/", "weapons/", "materials/", "effects/", "particles/",
        "environments/", "sounds/", "wounds/", "meshes/", "player/", "gameplay/",
        "decls/entitydef/", "decls/weapon/", "decls/projectile/", "decls/damage/",
        "decls/statuseffect/", "decls/material2/", "decls/fx/", "scripts/", "scripts/lib/"
    };
    const char *exts[] = { ".decl", ".md6.decl", ".def", ".m2", ".af", ".aweb", ".md6def", ".lua" };
    for (const char *f : folders) {
        for (const char *e : exts) {
            std::string cand = std::string(f) + low + e;
            auto mit = ctx->mod_file_by_low.find(cand);
            if (mit != ctx->mod_file_by_low.end()) return mit->second;
        }
    }
    for (const auto &kv : ctx->mod_logical_assets) {
        if (_stricmp(kv.first.c_str(), clean.c_str()) == 0) return kv.second;
    }
    return std::string();
}

static CursorSymbolTarget resolve_symbol_at_cursor(const df_code_intel_ctx_t *ctx,
                                                   const std::string &rel_path,
                                                   const std::string &buffer_text,
                                                   int line_1based,
                                                   int col_1based)
{
    CursorSymbolTarget out;
    std::string rel = ci_to_forward(rel_path);
    std::string ext = ci_file_ext_low(rel);

    std::vector<std::string> lines;
    split_lines_keep_text(buffer_text, lines);
    if (line_1based < 1) line_1based = 1;
    std::string ln = ((size_t)line_1based <= lines.size()) ? lines[(size_t)(line_1based - 1)] : std::string();
    size_t col0 = std::min<size_t>((size_t)std::max(0, col_1based - 1), ln.size());

    /* 1. Check if cursor is inside or adjacent to a quoted string on `ln` */
    std::string quoted;
    for (size_t i = 0; i < ln.size(); i++) {
        if (ln[i] == '"' || ln[i] == '\'') {
            char qc = ln[i];
            size_t j = i + 1;
            while (j < ln.size()) {
                if (ln[j] == '\\' && j + 1 < ln.size()) { j += 2; continue; }
                if (ln[j] == qc) break;
                j++;
            }
            if (col0 >= i && col0 <= j && j > i + 1) {
                quoted = ln.substr(i + 1, j - i - 1);
                break;
            }
            i = j;
        }
    }

    std::string trim_ln = ci_trim(ln);

    /* Extract leading keyword on decl-like lines */
    std::string key_tok;
    if (!trim_ln.empty() && (std::isalpha((unsigned char)trim_ln[0]) || trim_ln[0] == '_')) {
        size_t ke = 0;
        while (ke < trim_ln.size() && (std::isalnum((unsigned char)trim_ln[ke]) || trim_ln[ke] == '_')) ke++;
        key_tok = ci_lower(trim_ln.substr(0, ke));
    }

    if (!quoted.empty()) {
        if (ci_starts_with_ci(quoted, "#str_")) {
            out.ok = true;
            out.symbol = quoted;
            out.kind = "lang_string";
            add_unique_ci(out.match_aliases, quoted);
            return out;
        }
        if (ci_is_decl_like_ext(ext)) {
            if (key_tok == "name" || key_tok == "display_name" || key_tok == "title") {
                /* Cursor on `name "Sentinel Striker"` header -> resolve this file's own decl/unit ID! */
                out.ok = true;
                out.kind = "decl";
                out.decl_rel_path = rel;
                build_decl_aliases_for_rel(rel, out.short_slug, out.match_aliases);
                out.symbol = out.short_slug.empty() ? ci_strip_ext(rel) : out.short_slug;
                return out;
            }
            if (key_tok == "tag" || key_tok == "muzzle" || key_tok == "muzzle_tag" ||
                key_tok == "attach" || key_tok == "at" || key_tok == "head_joint" ||
                key_tok == "joint" || key_tok == "parent") {
                out.ok = true;
                out.symbol = quoted;
                out.kind = "socket_tag";
                add_unique_ci(out.match_aliases, quoted);
                return out;
            }
            if (key_tok == "anim" || ci_starts_with(key_tok, "anim_")) {
                out.ok = true;
                out.symbol = quoted;
                out.kind = "anim_clip";
                add_unique_ci(out.match_aliases, quoted);
                return out;
            }
        }
        if (ext == ".md6rig" && (trim_ln.find("\"joint\"") != std::string::npos ||
                                 trim_ln.find("\"parentJoint\"") != std::string::npos)) {
            out.ok = true;
            out.symbol = quoted;
            out.kind = "socket_tag";
            add_unique_ci(out.match_aliases, quoted);
            return out;
        }

        std::string hit_decl = find_mod_decl_for_token(ctx, quoted);
        if (!hit_decl.empty()) {
            out.ok = true;
            out.decl_rel_path = hit_decl;
            out.kind = ci_ends_with_ci(hit_decl, ".lua") ? "asset" : "decl";
            build_decl_aliases_for_rel(hit_decl, out.short_slug, out.match_aliases);
            add_unique_ci(out.match_aliases, ci_to_forward(quoted));
            out.symbol = out.short_slug.empty() ? ci_to_forward(quoted) : out.short_slug;
            return out;
        }

        out.ok = true;
        out.symbol = ci_to_forward(quoted);
        out.kind = (ci_lower(rel) == "editor/toybox.json") ? "toybox_tile" : "asset";
        add_unique_ci(out.match_aliases, out.symbol);
        return out;
    }

    /* 2. Lua identifier at cursor */
    if (ext == ".lua") {
        auto is_lch = [](char c) { return std::isalnum((unsigned char)c) || c == '_'; };
        size_t ws = col0, we = col0;
        while (ws > 0 && is_lch(ln[ws - 1])) ws--;
        while (we < ln.size() && is_lch(ln[we])) we++;
        std::string ident = ln.substr(ws, we - ws);
        if (!ident.empty()) {
            out.ok = true;
            out.symbol = ident;
            out.kind = "lua_symbol";
            add_unique_ci(out.match_aliases, ident);
            return out;
        }
    }

    /* 3. Unquoted socket/joint/decl value or current `.decl` header fallback */
    if (ci_is_decl_like_ext(ext)) {
        auto is_tch = [](char c) { return std::isalnum((unsigned char)c) || c == '_' || c == '/' || c == '-'; };
        size_t ws = col0, we = col0;
        while (ws > 0 && is_tch(ln[ws - 1])) ws--;
        while (we < ln.size() && is_tch(ln[we])) we++;
        std::string tok = ln.substr(ws, we - ws);

        if (!tok.empty() && tok != key_tok &&
            (key_tok == "muzzle" || key_tok == "head_joint" || key_tok == "attach" || key_tok == "at")) {
            out.ok = true;
            out.symbol = tok;
            out.kind = "socket_tag";
            add_unique_ci(out.match_aliases, tok);
            return out;
        }

        if (!rel.empty()) {
            out.ok = true;
            out.kind = "decl";
            out.decl_rel_path = rel;
            build_decl_aliases_for_rel(rel, out.short_slug, out.match_aliases);
            out.symbol = out.short_slug.empty() ? ci_strip_ext(rel) : out.short_slug;
            return out;
        }
    }

    /* 4. `#str_*` key at start of `.lang` line */
    if (ext == ".lang") {
        size_t hp = trim_ln.find("#str_");
        if (hp == std::string::npos) hp = trim_ln.find("#STR_");
        if (hp != std::string::npos) {
            size_t ke = hp;
            while (ke < trim_ln.size() && !std::isspace((unsigned char)trim_ln[ke]) && trim_ln[ke] != '"') ke++;
            std::string sk = trim_ln.substr(hp, ke - hp);
            if (!sk.empty()) {
                out.ok = true;
                out.symbol = sk;
                out.kind = "lang_string";
                add_unique_ci(out.match_aliases, sk);
                return out;
            }
        }
    }

    return out;
}

/* =========================================================================
 * Deterministic Comment-Preserving Formatters (.decl, .lua, .json/.md6rig)
 * ========================================================================= */

static std::string format_decl_deterministic(const std::string &src)
{
    std::vector<std::string> raw_lines;
    split_lines_keep_text(src, raw_lines);

    std::vector<std::string> indented;
    indented.reserve(raw_lines.size());

    int depth = 0;
    bool in_blk_cmt = false;

    for (const std::string &raw_ln : raw_lines) {
        if (in_blk_cmt) {
            /* Preserve interior of multi-line block comments with clean current indentation if trimmed */
            std::string tr = ci_trim(raw_ln);
            if (tr.empty()) {
                indented.push_back("");
            } else {
                std::string pad((size_t)std::max(0, depth) * 4, ' ');
                if (ci_starts_with(tr, "*") || ci_starts_with(tr, "*/")) pad += " ";
                indented.push_back(pad + tr);
            }
            size_t ce = raw_ln.find("*/");
            if (ce != std::string::npos) in_blk_cmt = false;
            continue;
        }

        std::string tr = ci_trim(raw_ln);
        if (tr.empty()) {
            indented.push_back("");
            continue;
        }

        /* Pure single-line comment */
        if (ci_starts_with(tr, "//")) {
            std::string pad((size_t)std::max(0, depth) * 4, ' ');
            indented.push_back(pad + tr);
            continue;
        }
        if (ci_starts_with(tr, "/*")) {
            std::string pad((size_t)std::max(0, depth) * 4, ' ');
            indented.push_back(pad + tr);
            if (tr.find("*/", 2) == std::string::npos) in_blk_cmt = true;
            continue;
        }

        /* Split `code_part` and trailing comment (`//...` or `/*...`) outside quotes */
        std::string code_part;
        std::string cmt_part;
        bool in_q = false;
        for (size_t i = 0; i < tr.size(); i++) {
            char c = tr[i];
            if (in_q) {
                code_part.push_back(c);
                if (c == '\\' && i + 1 < tr.size()) code_part.push_back(tr[++i]);
                else if (c == '"') in_q = false;
                continue;
            }
            if (c == '"') {
                in_q = true;
                code_part.push_back(c);
                continue;
            }
            if (c == '/' && i + 1 < tr.size() && tr[i + 1] == '/') {
                cmt_part = tr.substr(i);
                break;
            }
            if (c == '/' && i + 1 < tr.size() && tr[i + 1] == '*') {
                size_t close_c = tr.find("*/", i + 2);
                if (close_c == std::string::npos) {
                    cmt_part = tr.substr(i);
                    in_blk_cmt = true;
                    break;
                } else {
                    /* Inline closed block comment at end of line */
                    std::string after = ci_trim(tr.substr(close_c + 2));
                    if (after.empty()) {
                        cmt_part = tr.substr(i);
                        break;
                    }
                }
            }
            code_part.push_back(c);
        }

        code_part = ci_trim(code_part);

        /* Count leading `}` and total `{` / `}` on `code_part` outside quotes */
        int lead_closes = 0;
        for (size_t i = 0; i < code_part.size(); i++) {
            if (code_part[i] == '}') lead_closes++;
            else if (code_part[i] == ' ' || code_part[i] == '\t') continue;
            else break;
        }

        int opens = 0, closes = 0;
        in_q = false;
        size_t eq_pos = std::string::npos;
        for (size_t i = 0; i < code_part.size(); i++) {
            char c = code_part[i];
            if (in_q) {
                if (c == '\\' && i + 1 < code_part.size()) i++;
                else if (c == '"') in_q = false;
                continue;
            }
            if (c == '"') { in_q = true; continue; }
            if (c == '{') opens++;
            else if (c == '}') closes++;
            else if (c == '=' && eq_pos == std::string::npos && opens == 0 && closes == 0) {
                /* Guard against `==`, `!=`, `<=`, `>=` in renderProg / expressions */
                bool prev_op = (i > 0 && (code_part[i - 1] == '!' || code_part[i - 1] == '<' ||
                                          code_part[i - 1] == '>' || code_part[i - 1] == '='));
                bool next_op = (i + 1 < code_part.size() && code_part[i + 1] == '=');
                if (!prev_op && !next_op) eq_pos = i;
            }
        }

        /* Normalize `key = val;` spacing on reflected decl assignments */
        if (eq_pos != std::string::npos) {
            std::string lhs = ci_trim(code_part.substr(0, eq_pos));
            std::string rhs = ci_trim(code_part.substr(eq_pos + 1));
            bool valid_lhs = !lhs.empty();
            for (char lc : lhs) {
                if (!(std::isalnum((unsigned char)lc) || lc == '_' || lc == '[' || lc == ']' || lc == '.' || lc == '/')) {
                    valid_lhs = false;
                    break;
                }
            }
            if (valid_lhs && !rhs.empty()) {
                /* Clean space before trailing `;` if present (`"foo" ;` -> `"foo";`) */
                if (rhs.size() >= 2 && rhs.back() == ';' && (rhs[rhs.size() - 2] == ' ' || rhs[rhs.size() - 2] == '\t')) {
                    std::string rcore = ci_trim(rhs.substr(0, rhs.size() - 1));
                    rhs = rcore + ";";
                }
                code_part = lhs + " = " + rhs;
            }
        }

        int line_depth = std::max(0, depth - lead_closes);
        std::string out_ln((size_t)line_depth * 4, ' ');
        out_ln += code_part;
        if (!cmt_part.empty()) {
            if (!code_part.empty()) out_ln += " ";
            out_ln += cmt_part;
        }
        indented.push_back(std::move(out_ln));

        depth = std::max(0, depth + opens - closes);
    }

    /* Second pass: naturalize numeric ordering of contiguous `item[K] = ...` runs within the same block
     * when out-of-order, keeping attached leading `//` / `/*` comments glued to their `item[K]` entry! */
    auto parse_item_header = [](const std::string &ln, int &out_indent, int &out_idx, int &out_net_braces) -> bool {
        size_t p = 0;
        while (p < ln.size() && ln[p] == ' ') p++;
        if (ln.compare(p, 5, "item[") != 0 && _strnicmp(ln.c_str() + p, "item[", 5) != 0) return false;
        size_t ds = p + 5;
        size_t de = ds;
        while (de < ln.size() && std::isdigit((unsigned char)ln[de])) de++;
        if (de == ds || de >= ln.size() || ln[de] != ']') return false;
        out_indent = (int)p;
        out_idx = std::atoi(ln.substr(ds, de - ds).c_str());

        int net = 0;
        bool q = false;
        for (size_t i = de + 1; i < ln.size(); i++) {
            char c = ln[i];
            if (q) {
                if (c == '\\' && i + 1 < ln.size()) i++;
                else if (c == '"') q = false;
                continue;
            }
            if (c == '"') { q = true; continue; }
            if (c == '/' && i + 1 < ln.size() && ln[i + 1] == '/') break;
            if (c == '{') net++;
            else if (c == '}') net--;
        }
        out_net_braces = net;
        return true;
    };

    auto count_line_brace_delta = [](const std::string &ln) -> int {
        int net = 0;
        bool q = false;
        for (size_t i = 0; i < ln.size(); i++) {
            char c = ln[i];
            if (q) {
                if (c == '\\' && i + 1 < ln.size()) i++;
                else if (c == '"') q = false;
                continue;
            }
            if (c == '"') { q = true; continue; }
            if (c == '/' && i + 1 < ln.size() && ln[i + 1] == '/') break;
            if (c == '{') net++;
            else if (c == '}') net--;
        }
        return net;
    };

    auto is_pure_comment_at_indent = [](const std::string &ln, int want_indent) -> bool {
        size_t p = 0;
        while (p < ln.size() && ln[p] == ' ') p++;
        if ((int)p != want_indent) return false;
        return (p + 1 < ln.size() && ln[p] == '/' && (ln[p + 1] == '/' || ln[p + 1] == '*'));
    };

    struct ItemChunk {
        int item_index = 0;
        size_t orig_order = 0;
        std::vector<std::string> lines;
    };

    std::vector<std::string> ordered;
    ordered.reserve(indented.size());
    size_t i = 0;
    while (i < indented.size()) {
        /* Peek ahead past attached same-indent comment lines to see if an `item[K]` run starts here */
        size_t cmt_start = i;
        size_t probe = i;
        while (probe < indented.size()) {
            std::string tr = ci_trim(indented[probe]);
            if (ci_starts_with(tr, "//") || (ci_starts_with(tr, "/*") && tr.find("*/") != std::string::npos)) {
                probe++;
            } else {
                break;
            }
        }
        int run_indent = 0, first_k = 0, first_net = 0;
        if (probe < indented.size() && parse_item_header(indented[probe], run_indent, first_k, first_net)) {
            /* Verify any leading comments between cmt_start..probe have `run_indent` */
            while (cmt_start < probe && !is_pure_comment_at_indent(indented[cmt_start], run_indent)) {
                ordered.push_back(indented[cmt_start++]);
            }

            std::vector<ItemChunk> chunks;
            size_t cur = cmt_start;
            while (cur < indented.size()) {
                size_t p2 = cur;
                while (p2 < indented.size() && is_pure_comment_at_indent(indented[p2], run_indent)) p2++;
                int it_indent = 0, it_k = 0, it_net = 0;
                if (p2 >= indented.size() || !parse_item_header(indented[p2], it_indent, it_k, it_net) ||
                    it_indent != run_indent) {
                    break;
                }
                ItemChunk ch;
                ch.item_index = it_k;
                ch.orig_order = chunks.size();
                for (size_t cl = cur; cl <= p2; cl++) ch.lines.push_back(indented[cl]);
                size_t end_ln = p2;
                int bopen = it_net;
                while (bopen > 0 && end_ln + 1 < indented.size()) {
                    end_ln++;
                    ch.lines.push_back(indented[end_ln]);
                    bopen += count_line_brace_delta(indented[end_ln]);
                }
                chunks.push_back(std::move(ch));
                cur = end_ln + 1;
            }

            bool out_of_order = false;
            for (size_t c = 1; c < chunks.size(); c++) {
                if (chunks[c].item_index < chunks[c - 1].item_index) {
                    out_of_order = true;
                    break;
                }
            }
            if (out_of_order) {
                std::stable_sort(chunks.begin(), chunks.end(), [](const ItemChunk &a, const ItemChunk &b) {
                    if (a.item_index != b.item_index) return a.item_index < b.item_index;
                    return a.orig_order < b.orig_order;
                });
            }
            for (const auto &ch : chunks) {
                for (const std::string &cl : ch.lines) ordered.push_back(cl);
            }
            i = cur;
            continue;
        }

        ordered.push_back(indented[i++]);
    }

    /* Join with `\n` and single trailing newline */
    while (!ordered.empty() && ordered.back().empty()) ordered.pop_back();
    std::string out;
    out.reserve(src.size() + 64);
    for (const std::string &l : ordered) {
        out += l;
        out.push_back('\n');
    }
    return out;
}

static int match_lua_long_bracket_open(const std::string &s, size_t pos)
{
    if (pos >= s.size() || s[pos] != '[') return -1;
    size_t i = pos + 1;
    int eqs = 0;
    while (i < s.size() && s[i] == '=') { eqs++; i++; }
    if (i < s.size() && s[i] == '[') return eqs;
    return -1;
}

static size_t find_lua_long_bracket_close(const std::string &s, size_t from, int eqs)
{
    std::string pat = "]" + std::string((size_t)eqs, '=') + "]";
    return s.find(pat, from);
}

static std::string format_lua_deterministic(const std::string &src)
{
    std::vector<std::string> raw_lines;
    split_lines_keep_text(src, raw_lines);

    std::vector<std::string> out_lines;
    out_lines.reserve(raw_lines.size());

    int depth = 0;
    int active_long_eqs = -1; /* >= 0 when inside multiline [[...]] or --[[...]] */

    for (const std::string &raw_ln : raw_lines) {
        if (active_long_eqs >= 0) {
            out_lines.push_back(raw_ln);
            size_t close_p = find_lua_long_bracket_close(raw_ln, 0, active_long_eqs);
            if (close_p != std::string::npos) {
                active_long_eqs = -1;
            }
            continue;
        }

        std::string tr = ci_trim(raw_ln);
        if (tr.empty()) {
            out_lines.push_back("");
            continue;
        }

        /* Tokenize code outside strings & comments, also detecting unclosed multiline `[[` / `--[[` */
        std::vector<std::string> toks;
        int entered_long_eqs = -1;
        for (size_t i = 0; i < tr.size(); i++) {
            char c = tr[i];
            if (c == ' ' || c == '\t') continue;
            if (c == '-' && i + 1 < tr.size() && tr[i + 1] == '-') {
                int eqs = match_lua_long_bracket_open(tr, i + 2);
                if (eqs >= 0) {
                    size_t after_open = i + 4 + (size_t)eqs;
                    size_t close_p = find_lua_long_bracket_close(tr, after_open, eqs);
                    if (close_p == std::string::npos) {
                        entered_long_eqs = eqs;
                        break;
                    }
                    i = close_p + 1 + (size_t)eqs;
                    continue;
                }
                break; /* single-line `--` comment */
            }
            if (c == '"' || c == '\'') {
                char qc = c;
                i++;
                while (i < tr.size()) {
                    if (tr[i] == '\\' && i + 1 < tr.size()) { i += 2; continue; }
                    if (tr[i] == qc) break;
                    i++;
                }
                toks.push_back("<str>");
                continue;
            }
            if (c == '[') {
                int eqs = match_lua_long_bracket_open(tr, i);
                if (eqs >= 0) {
                    size_t after_open = i + 2 + (size_t)eqs;
                    size_t close_p = find_lua_long_bracket_close(tr, after_open, eqs);
                    if (close_p == std::string::npos) {
                        entered_long_eqs = eqs;
                        toks.push_back("<longstr>");
                        break;
                    }
                    i = close_p + 1 + (size_t)eqs;
                    toks.push_back("<longstr>");
                    continue;
                }
            }
            if (ci_is_lua_ident_ch(c)) {
                size_t j = i;
                while (j < tr.size() && ci_is_lua_ident_ch(tr[j])) j++;
                toks.push_back(tr.substr(i, j - i));
                i = j - 1;
                continue;
            }
            toks.push_back(std::string(1, c));
        }

        /* Determine leading dedent for this line (`end`, `until`, `else`, `elseif`, or leading `}`) */
        int lead_dedent = 0;
        if (!toks.empty()) {
            const std::string &ft = toks[0];
            if (ft == "end" || ft == "until" || ft == "else" || ft == "elseif") {
                lead_dedent = 1;
            } else if (ft == "}") {
                size_t k = 0;
                while (k < toks.size() && toks[k] == "}") { lead_dedent++; k++; }
            }
        }

        int line_depth = std::max(0, depth - lead_dedent);
        std::string pad((size_t)line_depth * 4, ' ');
        out_lines.push_back(pad + tr);

        /* Compute net block/brace depth delta across `toks` */
        int delta = 0;
        bool line_has_loop_hdr = false;
        for (size_t ti = 0; ti < toks.size(); ti++) {
            const std::string &w = toks[ti];
            if (w == "for" || w == "while") {
                delta++;
                line_has_loop_hdr = true;
            } else if (w == "function" || w == "if" || w == "repeat") {
                delta++;
            } else if (w == "do") {
                if (line_has_loop_hdr) {
                    line_has_loop_hdr = false;
                } else {
                    delta++;
                }
            } else if (w == "end" || w == "until") {
                delta--;
            } else if (w == "{") {
                delta++;
            } else if (w == "}") {
                delta--;
            }
        }
        depth = std::max(0, depth + delta);
        if (entered_long_eqs >= 0) active_long_eqs = entered_long_eqs;
    }

    while (!out_lines.empty() && out_lines.back().empty()) out_lines.pop_back();
    std::string out;
    out.reserve(src.size() + 64);
    for (const std::string &l : out_lines) {
        out += l;
        out.push_back('\n');
    }
    return out;
}

} /* namespace dfci */

/* =========================================================================
 * 1. Public C API: Structured DOOM 2016 Cooked Binary Decompiler
 * ========================================================================= */

extern "C" int df_code_intel_decompile_binary(const char *rel_or_stock_path,
                                              const uint8_t *bytes,
                                              size_t len,
                                              char *out_format,
                                              size_t format_cap,
                                              char **out_decompiled,
                                              char **out_hex)
{
    if (out_decompiled) *out_decompiled = nullptr;
    if (out_hex) *out_hex = nullptr;
    if (out_format && format_cap > 0) out_format[0] = '\0';
    if (!bytes && len > 0) return 0;

    std::string disp = rel_or_stock_path ? dfci::ci_to_forward(rel_or_stock_path) : "binary.bin";
    std::string ext = dfci::ci_file_ext_low(disp);
    std::string fmt = "binary";
    std::string doc;
    doc.reserve(4096);

    df_diag_list_t quiet;
    df_diag_list_init(&quiet);

    /* 1. MD6 Skeleton (.bmd6skl) */
    if ((len >= 4 && (std::memcmp(bytes, "\x0e\x02SM", 4) == 0 ||
                      std::memcmp(bytes, "MS\x02\x0e", 4) == 0 ||
                      std::memcmp(bytes, "MD6S", 4) == 0)) || ext == ".bmd6skl") {
        fmt = "bmd6skl";
        df_md6skl_parsed_t skl;
        std::memset(&skl, 0, sizeof(skl));
        if (bytes && df_md6skl_parse(bytes, len, &skl, &quiet)) {
            dfci::sb_appendf(doc, "// Decompiled DOOM (2016) MD6 Skeleton (.bmd6skl): %s (%zu bytes)\n{\n",
                             disp.c_str(), len);
            dfci::sb_appendf(doc, "    header = {\n"
                                  "        magic = \"SM v0x020e\";\n"
                                  "        numJoints = %u;\n"
                                  "        paddedJoints = %u;\n"
                                  "        numUserChannels = %u;\n"
                                  "        crc = \"0x%04x\"; // %u\n"
                                  "        playbackJointLimit = %u;\n"
                                  "    };\n",
                             (unsigned)skl.num_joints, (unsigned)skl.padded_joints,
                             (unsigned)skl.num_user_channels, (unsigned)skl.crc, (unsigned)skl.crc,
                             (unsigned)DF_MD6_MAX_PLAYBACK_JOINTS);
            dfci::sb_appendf(doc, "    joints = {\n        num = %u;\n", (unsigned)skl.num_joints);
            for (uint16_t j = 0; j < skl.num_joints; j++) {
                const df_md6skl_joint_t &jt = skl.joints[j];
                const char *pname = (jt.parent >= 0 && jt.parent < (int16_t)skl.num_joints)
                                        ? skl.joints[jt.parent].name
                                        : "<root>";
                dfci::sb_appendf(doc,
                    "        item[%u] = { name = \"%s\"; parent = %d /* %s */; "
                    "localTrans = ( %.4f %.4f %.4f ); localQuat = ( %.4f %.4f %.4f %.4f ); }\n",
                    (unsigned)j, jt.name, (int)jt.parent, pname,
                    jt.local_trans[0], jt.local_trans[1], jt.local_trans[2],
                    jt.local_quat[0], jt.local_quat[1], jt.local_quat[2], jt.local_quat[3]);
            }
            doc += "    };\n}\n";
            df_md6skl_free(&skl);
        } else {
            uint16_t nj = (len >= 20) ? dfci::fmt_rd_u16be(bytes + 14) : 0;
            uint16_t crc = (len >= 20) ? dfci::fmt_rd_u16be(bytes + 18) : 0;
            dfci::sb_appendf(doc,
                "// Decompiled DOOM (2016) MD6 Skeleton Header (.bmd6skl): %s (%zu bytes)\n"
                "{\n    header = { numJoints = %u; crc = \"0x%04x\"; };\n}\n",
                disp.c_str(), len, (unsigned)nj, (unsigned)crc);
        }
    }
    /* 2. MD6 Skinned Mesh (.bmd6model) */
    else if ((len >= 4 && (std::memcmp(bytes, "\x2b\x02MM", 4) == 0 ||
                           std::memcmp(bytes, "MM\x02\x2b", 4) == 0 ||
                           std::memcmp(bytes, "BMD6", 4) == 0)) || ext == ".bmd6model") {
        fmt = "bmd6model";
        df_md6mesh_parsed_t mesh;
        std::memset(&mesh, 0, sizeof(mesh));
        if (bytes && df_md6mesh_parse(bytes, len, &mesh, &quiet)) {
            uint64_t tot_v = 0, tot_t = 0;
            for (uint32_t i = 0; i < mesh.mesh_count; i++) {
                tot_v += mesh.meshes[i].num_verts;
                tot_t += mesh.meshes[i].num_tris;
            }
            dfci::sb_appendf(doc, "// Decompiled DOOM (2016) MD6 Skinned Mesh (.bmd6model): %s (%zu bytes)\n{\n",
                             disp.c_str(), len);
            dfci::sb_appendf(doc,
                "    header = {\n"
                "        magic = \"MM v0x022b\";\n"
                "        skeleton = \"%s\";\n"
                "        surfaceCount = %u;\n"
                "        totalVertices = %llu;\n"
                "        totalTriangles = %llu;\n"
                "        jointRemapLength = %u;\n"
                "        boundsMin = ( %.3f %.3f %.3f );\n"
                "        boundsMax = ( %.3f %.3f %.3f );\n"
                "    };\n",
                mesh.skeleton_name, mesh.mesh_count,
                (unsigned long long)tot_v, (unsigned long long)tot_t,
                (unsigned)mesh.joint_remap_len,
                mesh.bounds_a[0], mesh.bounds_a[1], mesh.bounds_a[2],
                mesh.bounds_a[3], mesh.bounds_a[4], mesh.bounds_a[5]);
            dfci::sb_appendf(doc, "    surfaces = {\n        num = %u;\n", mesh.mesh_count);
            for (uint32_t i = 0; i < mesh.mesh_count; i++) {
                const df_md6mesh_surface_t &sf = mesh.meshes[i];
                dfci::sb_appendf(doc,
                    "        item[%u] = {\n"
                    "            name = \"%s\";\n"
                    "            material = \"%s\";\n"
                    "            numVerts = %u;\n"
                    "            numTris = %u;\n"
                    "            numJoints = %u;\n"
                    "            numBlendShapes = %u;\n"
                    "            boundsMin = ( %.3f %.3f %.3f );\n"
                    "            boundsMax = ( %.3f %.3f %.3f );\n"
                    "        }\n",
                    i, sf.name, sf.material, sf.num_verts, sf.num_tris,
                    sf.num_joints, sf.num_blend_shapes,
                    sf.bmin[0], sf.bmin[1], sf.bmin[2],
                    sf.bmax[0], sf.bmax[1], sf.bmax[2]);
            }
            doc += "    };\n}\n";
            df_md6mesh_free(&mesh);
        } else {
            dfci::sb_appendf(doc, "// Decompiled DOOM (2016) MD6 Mesh Header (.bmd6model): %s (%zu bytes)\n{\n}\n",
                             disp.c_str(), len);
        }
    }
    /* 3. MD6 R1 Animation (.bmd6anim) */
    else if ((len >= 4 && (std::memcmp(bytes, "\x26\x02AM", 4) == 0 ||
                           std::memcmp(bytes, "MA\x02\x26", 4) == 0 ||
                           std::memcmp(bytes, "MD6A", 4) == 0)) || ext == ".bmd6anim") {
        fmt = "bmd6anim";
        df_md6anim_info_t ai;
        std::memset(&ai, 0, sizeof(ai));
        if (bytes && df_md6anim_inspect(bytes, len, &ai, &quiet)) {
            double dur_s = (ai.frame_rate > 0 && ai.num_frames > 1)
                               ? (double)(ai.num_frames - 1) / (double)ai.frame_rate
                               : 0.0;
            int max_evt_frame = df_md6_last_row_frame((int)ai.num_frames);
            dfci::sb_appendf(doc,
                "// Decompiled DOOM (2016) MD6 R1 Animation (.bmd6anim): %s (%zu bytes)\n{\n"
                "    header = {\n"
                "        magic = \"MA v0x0226\";\n"
                "        skeleton = \"%s\";\n"
                "        crc = \"0x%04x\"; // %u\n"
                "        flags = \"0x%04x\";\n"
                "        numFrames = %u;\n"
                "        frameRate = %u;\n"
                "        durationSec = %.4f;\n"
                "        maxSafeEventFrame = %d; // frame < numFrames - 1\n"
                "        numFrameSets = %u;\n"
                "    };\n"
                "    tracks = {\n"
                "        constRotJoints = %u;\n"
                "        constTransJoints = %u;\n"
                "        animRotJoints = %u;\n"
                "        animTransJoints = %u;\n"
                "        startDelta = ( %.4f %.4f %.4f );\n"
                "        endDelta = ( %.4f %.4f %.4f );\n"
                "    };\n}\n",
                disp.c_str(), len, ai.skeleton_name,
                (unsigned)ai.crc, (unsigned)ai.crc, (unsigned)ai.flags,
                (unsigned)ai.num_frames, (unsigned)ai.frame_rate, dur_s,
                max_evt_frame, (unsigned)ai.num_frame_sets,
                ai.const_r_count, ai.const_t_count, ai.anim_r_count, ai.anim_t_count,
                ai.start_delta[0], ai.start_delta[1], ai.start_delta[2],
                ai.end_delta[0], ai.end_delta[1], ai.end_delta[2]);
        } else {
            dfci::sb_appendf(doc, "// Decompiled DOOM (2016) MD6 Animation Header (.bmd6anim): %s (%zu bytes)\n{\n}\n",
                             disp.c_str(), len);
        }
    }
    /* 4. Static Model (.bmodel) */
    else if ((len >= 4 && (std::memcmp(bytes, "\x1bLMB", 4) == 0 ||
                           std::memcmp(bytes, "\x1aLMB", 4) == 0 ||
                           std::memcmp(bytes, "BML\x1b", 4) == 0 ||
                           std::memcmp(bytes, "BML\x1a", 4) == 0 ||
                           std::memcmp(bytes, "BMDL", 4) == 0)) || ext == ".bmodel") {
        fmt = "bmodel";
        df_bmodel_parsed_t bm;
        std::memset(&bm, 0, sizeof(bm));
        if (bytes && df_bmodel_parse(bytes, len, &bm, &quiet)) {
            uint64_t tot_v = 0, tot_i = 0;
            for (uint32_t i = 0; i < bm.surface_count; i++) {
                tot_v += bm.surfaces[i].vert_count;
                tot_i += bm.surfaces[i].index_count;
            }
            dfci::sb_appendf(doc,
                "// Decompiled DOOM (2016) Static Render Model (.bmodel): %s (%zu bytes)\n{\n"
                "    header = {\n"
                "        magic = \"BML v%u\";\n"
                "        drawVertStride = %u;\n"
                "        surfaceCount = %u;\n"
                "        rangeCount = %u;\n"
                "        totalVertices = %llu;\n"
                "        totalTriangles = %llu;\n"
                "    };\n"
                "    surfaces = {\n        num = %u;\n",
                disp.c_str(), len, (unsigned)bm.magic8[0], (unsigned)DF_DRAWVERT_SIZE,
                bm.surface_count, bm.range_count,
                (unsigned long long)tot_v, (unsigned long long)(tot_i / 3u),
                bm.surface_count);
            for (uint32_t i = 0; i < bm.surface_count; i++) {
                const df_bmodel_surface_t &sf = bm.surfaces[i];
                dfci::sb_appendf(doc,
                    "        item[%u] = {\n"
                    "            material = \"%s\";\n"
                    "            materialHash = \"0x%08x\";\n"
                    "            vertCount = %u;\n"
                    "            triCount = %u;\n"
                    "            boundsMin = ( %.3f %.3f %.3f );\n"
                    "            boundsMax = ( %.3f %.3f %.3f );\n"
                    "        }\n",
                    i, sf.material, sf.mat_hash_be, sf.vert_count, sf.index_count / 3u,
                    sf.bmin[0], sf.bmin[1], sf.bmin[2],
                    sf.bmax[0], sf.bmax[1], sf.bmax[2]);
            }
            doc += "    };\n}\n";
            df_bmodel_free(&bm);
        } else {
            dfci::sb_appendf(doc, "// Decompiled DOOM (2016) Static Model Header (.bmodel): %s (%zu bytes)\n{\n}\n",
                             disp.c_str(), len);
        }
    }
    /* 5. Discrete Breakable (.dmodel) */
    else if ((len >= 4 && (dfci::fmt_rd_u32be(bytes) == DF_DMODEL_MAGIC_BE ||
                           std::memcmp(bytes, "DM\x02\x02", 4) == 0)) || ext == ".dmodel") {
        fmt = "dmodel";
        df_dmodel_info_t dm;
        std::memset(&dm, 0, sizeof(dm));
        if (bytes && df_dmodel_inspect(bytes, len, &dm, &quiet)) {
            dfci::sb_appendf(doc,
                "// Decompiled DOOM (2016) Discrete Breakable Model (.dmodel): %s (%zu bytes)\n{\n"
                "    header = {\n"
                "        magic = \"DM v0x0202\";\n"
                "        stamp = \"0x%08x\";\n"
                "        radius = %.3f;\n"
                "        boundsMin = ( %.3f %.3f %.3f );\n"
                "        boundsMax = ( %.3f %.3f %.3f );\n"
                "        pieceCount = %u;\n"
                "        surfaceCount = %u;\n"
                "        remapCount = %u;\n"
                "        totalVertices = %u;\n"
                "        totalTriangles = %u;\n"
                "    };\n}\n",
                disp.c_str(), len, dm.stamp, dm.radius,
                dm.bounds[0], dm.bounds[1], dm.bounds[2],
                dm.bounds[3], dm.bounds[4], dm.bounds[5],
                dm.piece_count, dm.surface_count, dm.remap_count,
                dm.total_verts, dm.total_indices / 3u);
        } else {
            dfci::sb_appendf(doc, "// Decompiled DOOM (2016) Discrete Breakable (.dmodel): %s (%zu bytes)\n{\n}\n",
                             disp.c_str(), len);
        }
    }
    /* 6. Particle Quad Mesh (.pmodel) */
    else if ((len >= 4 && std::memcmp(bytes, "\x01LMP", 4) == 0) || ext == ".pmodel") {
        fmt = "pmodel";
        df_pmodel_info_t pm;
        std::memset(&pm, 0, sizeof(pm));
        if (bytes && df_pmodel_inspect(bytes, len, &pm, &quiet)) {
            dfci::sb_appendf(doc,
                "// Decompiled DOOM (2016) Particle Mesh (.pmodel): %s (%zu bytes)\n{\n"
                "    header = {\n"
                "        magic = \"\\x01LMP\";\n"
                "        stamp = \"0x%08x\";\n"
                "        vertCount = %u; // max %u\n"
                "        quadCount = %u;\n"
                "        boundsMin = ( %.3f %.3f %.3f );\n"
                "        boundsMax = ( %.3f %.3f %.3f );\n"
                "    };\n}\n",
                disp.c_str(), len, pm.stamp, pm.vert_count, (unsigned)DF_PMODEL_MAX_VERTS,
                pm.quad_count, pm.bmin[0], pm.bmin[1], pm.bmin[2],
                pm.bmax[0], pm.bmax[1], pm.bmax[2]);
        } else {
            dfci::sb_appendf(doc, "// Decompiled DOOM (2016) Particle Mesh (.pmodel): %s (%zu bytes)\n{\n}\n",
                             disp.c_str(), len);
        }
    }
    /* 7. BIM v7 Texture (.bimage) */
    else if ((len >= 8 && (dfci::fmt_rd_u32be(bytes + 4) == DF_BIMAGE_MAGIC ||
                           std::memcmp(bytes + 4, "BIM", 3) == 0)) ||
             (len >= 4 && std::memcmp(bytes, "BIM", 3) == 0) || ext == ".bimage") {
        fmt = "bimage";
        df_bimage_file_t img;
        std::memset(&img, 0, sizeof(img));
        if (bytes && df_bimage_parse(bytes, len, &img, &quiet)) {
            uint8_t pfmt = img.fmt_block[0];
            dfci::sb_appendf(doc,
                "// Decompiled DOOM (2016) BIM v7 Texture (.bimage): %s (%zu bytes)\n{\n"
                "    header = {\n"
                "        magic = \"BIM v7 (0x074D4942)\";\n"
                "        sourceFileTime = \"0x%08x\";\n"
                "        textureType = \"%s\";\n"
                "        width = %u;\n"
                "        height = %u;\n"
                "        mipLevelCount = %u;\n"
                "        mipRecordCount = %zu;\n"
                "        pixelFormat = \"%s\";\n"
                "    };\n"
                "    mips = {\n        num = %zu;\n",
                disp.c_str(), len, img.source_file_time,
                dfci::bim_tt_label(img.texture_type), img.width, img.height,
                img.mip_level_count, img.mip_record_count, dfci::bim_fmt_label(pfmt),
                img.mip_record_count);
            for (size_t m = 0; m < img.mip_record_count; m++) {
                const df_bimage_mip_t &mp = img.mips[m];
                dfci::sb_appendf(doc,
                    "        item[%zu] = { level = %u; sliceZ = %u; width = %u; height = %u; dataBytes = %u; }\n",
                    m, mp.level, mp.dest_z, mp.width, mp.height, mp.data_size);
            }
            doc += "    };\n}\n";
            df_bimage_free(&img);
        } else {
            dfci::sb_appendf(doc, "// Decompiled DOOM (2016) BIM Texture Header (.bimage): %s (%zu bytes)\n{\n}\n",
                             disp.c_str(), len);
        }
    }
    /* 8. MEGA2 v2 Virtual Texture (.mega2) */
    else if ((len >= 8 && dfci::fmt_rd_u32le(bytes) == DF_MEGA2_MAGIC) || ext == ".mega2") {
        fmt = "mega2";
        uint32_t ver = (len >= 8) ? dfci::fmt_rd_u32le(bytes + 4) : 2u;
        uint32_t pages = (len >= 0x50) ? dfci::fmt_rd_u32le(bytes + 0x48) : 0u;
        uint32_t cells = (len >= 0x50) ? dfci::fmt_rd_u32le(bytes + 0x4C) : 0u;
        uint64_t tbl_off = (len >= 0x40) ? dfci::fmt_rd_u64le(bytes + 0x30) : 0u;
        uint64_t idx_off = (len >= 0x48) ? dfci::fmt_rd_u64le(bytes + 0x38) : 0u;
        dfci::sb_appendf(doc,
            "// Decompiled DOOM (2016) MEGA2 Virtual Texture (.mega2): %s (%zu bytes)\n{\n"
            "    header = {\n"
            "        magic = \"0xA63FBB21\";\n"
            "        version = %u;\n"
            "        headerBytes = %u;\n"
            "        levels = %u;\n"
            "        pageFullSize = %u; // %u payload + %upx border\n"
            "        pageCount = %u;\n"
            "        cellCount = %u;\n"
            "        tableOffset = %llu;\n"
            "        indexOffset = %llu;\n"
            "    };\n}\n",
            disp.c_str(), len, ver, (unsigned)DF_MEGA2_HEADER_SIZE, (unsigned)DF_MEGA2_LEVELS,
            (unsigned)DF_MEGA2_PAGE_FULL, (unsigned)DF_MEGA2_PAGE_PAYLOAD, (unsigned)DF_MEGA2_PAGE_BORDER,
            pages, cells, (unsigned long long)tbl_off, (unsigned long long)idx_off);
    }
    /* 9. BCM8 Collision Model (.bcm) */
    else if ((len >= 4 && std::memcmp(bytes, "BCM8", 4) == 0) || ext == ".bcm") {
        fmt = "bcm";
        df_bcm_info_t bi;
        std::memset(&bi, 0, sizeof(bi));
        int valid = (bytes != nullptr) ? df_validate_bcm8_bytes(bytes, len, &bi, &quiet) : 0;
        if (!valid && len >= 61) {
            for (int k = 0; k < 6; k++) bi.bounds[k] = dfci::fmt_rd_f32be(bytes + 25u + (size_t)k * 4u);
            bi.model_mask = dfci::fmt_rd_u32be(bytes + 49u);
            bi.outer_node_count = dfci::fmt_rd_u32be(bytes + 57u);
        }
        double scratch_pct = (100.0 * (double)bi.max_area_scratch_bytes) / (double)DF_BCM_MAX_SCRATCH_BYTES;
        bool scratch_ok = (bi.max_area_scratch_bytes <= DF_BCM_MAX_SCRATCH_BYTES);
        bool mask_ok = ((bi.model_mask & DF_BCM_FORBIDDEN_MASK) == 0u);
        dfci::sb_appendf(doc,
            "// Decompiled DOOM (2016) BCM8 Collision Model (.bcm): %s (%zu bytes)\n{\n"
            "    header = {\n"
            "        magic = \"BCM8\";\n"
            "        structuralValid = %s;\n"
            "        contentsMask = \"0x%08x\";\n"
            "        forbidden0x9400Clean = %s;\n"
            "        outerNodeCount = %u;\n"
            "        areaCount = %u;\n"
            "        boundsMin = ( %.3f %.3f %.3f );\n"
            "        boundsMax = ( %.3f %.3f %.3f );\n"
            "    };\n"
            "    primitives = {\n"
            "        totalPolygons = %u;\n"
            "        solidPolygons = %u;\n"
            "        actorClipPolygons = %u;\n"
            "        monsterClipPolygons = %u;\n"
            "        triggerBrushes = %u;\n"
            "    };\n"
            "    scratchBudget = {\n"
            "        visitedBitsetUsedBytes = %u;\n"
            "        visitedBitsetCeilingBytes = %u; // 0x3A0 engine stack bitset ceiling\n"
            "        utilizationPct = %.2f;\n"
            "        within0x3A0Budget = %s;\n"
            "        maxAreaEdges = %u; // max %u (14-bit edge ceiling)\n"
            "    };\n}\n",
            disp.c_str(), len, valid ? "true" : "false",
            bi.model_mask, mask_ok ? "true" : "false",
            bi.outer_node_count, bi.area_count,
            bi.bounds[0], bi.bounds[1], bi.bounds[2],
            bi.bounds[3], bi.bounds[4], bi.bounds[5],
            bi.total_polygons, bi.solid_polygons, bi.actorclip_polygons,
            bi.monsterclip_polygons, bi.trigger_brushes,
            bi.max_area_scratch_bytes, (unsigned)DF_BCM_MAX_SCRATCH_BYTES,
            scratch_pct, scratch_ok ? "true" : "false",
            bi.max_area_edges, (unsigned)DF_BCM_MAX_EDGES);
    }
    /* 10. AAS2 Navigation Mesh (.baas_*) */
    else if ((len >= 4 && (std::memcmp(bytes, "2SAA", 4) == 0 ||
                           std::memcmp(bytes, "AAS2", 4) == 0)) ||
             dfci::ci_starts_with(ext, ".baas_")) {
        fmt = "aas2";
        static const unsigned k_lump_rec[22] = {
            16, 12, 12, 4, 40, 44, 16, 12, 4, 16, 1, 132, 128, 128, 128, 56, 4, 4, 60, 24, 24, 12
        };
        static const char *const k_lump_names[22] = {
            "planes", "vertices", "edges", "edgeIndex", "reachabilities", "areas",
            "nodes", "portals", "portalIndex", "clusters", "pvs", "obstaclePVS",
            "wallCorners", "coverList", "chokePoints", "ledgeList", "ledgeEdges",
            "animEdges", "traversalPoints", "areaPortals", "trees", "areaBounds"
        };
        df_aas_info_t ai;
        std::memset(&ai, 0, sizeof(ai));
        int valid = (bytes != nullptr) ? df_validate_aas2_bytes(bytes, len, &ai, &quiet) : 0;
        uint32_t cnt[22] = {0};
        const uint8_t *node_lump = nullptr;
        if (bytes && len >= 394u + 22u * 4u) {
            if (!ai.class_name[0]) {
                std::memcpy(ai.class_name, bytes + 38u, 64u);
                ai.class_name[64] = '\0';
                ai.hull_radius = dfci::fmt_rd_f32be(bytes + 250u);
                ai.hull_height = dfci::fmt_rd_f32be(bytes + 258u);
            }
            size_t pos = 394u;
            for (int l = 0; l < 22; l++) {
                if (pos + 4u > len) break;
                cnt[l] = dfci::fmt_rd_u32be(bytes + pos);
                pos += 4u;
                if (l == 6) node_lump = bytes + pos;
                size_t span = (size_t)cnt[l] * (size_t)k_lump_rec[l];
                if (pos + span > len) break;
                pos += span;
            }
        }
        int tree_depth = dfci::compute_aas_bsp_max_depth(node_lump, cnt[6]);
        bool nodes_gate_ok = (cnt[6] >= 2u);
        bool depth_gate_ok = (tree_depth <= 128);
        dfci::sb_appendf(doc,
            "// Decompiled DOOM (2016) AAS2 v3.29 Navigation Mesh (%s): %s (%zu bytes)\n{\n"
            "    header = {\n"
            "        magic = \"2SAA v3.29\";\n"
            "        structuralValid = %s;\n"
            "        hullClass = \"%s\";\n"
            "        hullRadius = %.2f;\n"
            "        hullHeight = %.2f;\n"
            "        numNodes = %u;\n"
            "        numNodesGe2Gate = %s;\n"
            "        treeDepth = %d; // max 128 engine stack traversal depth\n"
            "        treeDepthLe128Gate = %s;\n"
            "        walkReachCount = %u;\n"
            "        ledgeDropReachCount = %u;\n"
            "    };\n"
            "    lumps = {\n        num = 22;\n",
            ext.c_str(), disp.c_str(), len, valid ? "true" : "false",
            ai.class_name, ai.hull_radius, ai.hull_height,
            cnt[6], nodes_gate_ok ? "true" : "false",
            tree_depth, depth_gate_ok ? "true" : "false",
            ai.walk_reach_count, ai.ledge_drop_reach_count);
        for (int l = 0; l < 22; l++) {
            dfci::sb_appendf(doc,
                "        item[%d] = { name = \"%s\"; count = %u; stride = %u; totalBytes = %llu; }\n",
                l, k_lump_names[l], cnt[l], k_lump_rec[l],
                (unsigned long long)cnt[l] * (unsigned long long)k_lump_rec[l]);
        }
        doc += "    };\n}\n";
    }
    /* 11. Sound BSP v11 (.sbsp) */
    else if ((len >= 4 && (std::memcmp(bytes, "SND\x0b", 4) == 0 ||
                           std::memcmp(bytes, "SBSP", 4) == 0)) || ext == ".sbsp") {
        fmt = "sbsp";
        df_sbsp_info_t si;
        std::memset(&si, 0, sizeof(si));
        int valid = (bytes != nullptr) ? df_validate_sbsp_bytes(bytes, len, &si, &quiet) : 0;
        dfci::sb_appendf(doc,
            "// Decompiled DOOM (2016) Acoustic Sound BSP v11 (.sbsp): %s (%zu bytes)\n{\n"
            "    header = {\n"
            "        magic = \"SND v11\";\n"
            "        structuralValid = %s;\n"
            "        planeCount = %u;\n"
            "        vertexCount = %u;\n"
            "        portalFaceCount = %u;\n"
            "        areaZoneCount = %u;\n"
            "        nodeCount = %u;\n"
            "        environmentSlotCount = %u;\n"
            "    };\n}\n",
            disp.c_str(), len, valid ? "true" : "false",
            si.plane_count, si.vertex_count, si.portal_face_count,
            si.area_count, si.node_count, si.environment_count);
    }
    /* 12. 9-Band Spherical Harmonics KD-DAG (.ambientsh) */
    else if ((len >= 12 && dfci::fmt_rd_u32be(bytes) == 0x21155702u) || ext == ".ambientsh") {
        fmt = "ambientsh";
        df_ambientsh_info_t sh;
        std::memset(&sh, 0, sizeof(sh));
        int valid = (bytes != nullptr) ? df_validate_ambientsh_bytes(bytes, len, &sh, &quiet) : 0;
        if (!valid && len >= 12) {
            sh.magic = dfci::fmt_rd_u32be(bytes);
            sh.node_count = dfci::fmt_rd_u32be(bytes + 4);
            sh.sample_count = dfci::fmt_rd_u32be(bytes + 8);
        }
        dfci::sb_appendf(doc,
            "// Decompiled DOOM (2016) 9-Band Spherical Harmonics KD-DAG (.ambientsh): %s (%zu bytes)\n{\n"
            "    header = {\n"
            "        magic = \"0x%08x\";\n"
            "        structuralValid = %s;\n"
            "        kdDagNodeCount = %u;\n"
            "        sh9SampleCount = %u;\n"
            "        maxDagDepth = %u;\n"
            "        hasNonzeroIrradiance = %s;\n"
            "    };\n}\n",
            disp.c_str(), len, sh.magic ? sh.magic : 0x21155702u,
            valid ? "true" : "false", sh.node_count, sh.sample_count,
            sh.max_dag_depth, sh.has_nonzero_irradiance ? "true" : "false");
    }
    /* 13. idSWF BSW v23 (.bswf) */
    else if ((len >= 4 && (std::memcmp(bytes, "BSW", 3) == 0 ||
                           (bytes[1] == 'W' && bytes[2] == 'S' && bytes[3] == 'B'))) || ext == ".bswf") {
        fmt = "bswf";
        df_bswf_info_t swf;
        std::memset(&swf, 0, sizeof(swf));
        int valid = (bytes != nullptr) ? df_inspect_bswf_bytes(bytes, len, &swf, &quiet) : 0;
        double fps = (double)swf.frame_rate_raw / 256.0;
        dfci::sb_appendf(doc,
            "// Decompiled DOOM (2016) idSWF BSW v23 Movie (.bswf): %s (%zu bytes)\n{\n"
            "    header = {\n"
            "        magic = \"BSW v23 (0x42535717)\";\n"
            "        structuralValid = %s;\n"
            "        timestamp = \"0x%08x\";\n"
            "        frameWidth = %.1f;\n"
            "        frameHeight = %.1f;\n"
            "        frameRate = %.2f;\n"
            "        atlasPackWidth = %u;\n"
            "        atlasPackHeight = %u;\n"
            "        mainFrameCount = %u;\n"
            "        mainLabelCount = %u;\n"
            "        mainCommandCount = %u;\n"
            "        mainInitActionCount = %u;\n"
            "    };\n"
            "    dictionary = {\n"
            "        totalCharacters = %u;\n"
            "        images = %u;\n"
            "        shapes = %u;\n"
            "        morphs = %u;\n"
            "        sprites = %u;\n"
            "        fonts = %u;\n"
            "        texts = %u;\n"
            "        editTexts = %u;\n"
            "    };\n}\n",
            disp.c_str(), len, valid ? "true" : "false", swf.timestamp,
            swf.frame_width, swf.frame_height, fps,
            swf.pack_image_width, swf.pack_image_height,
            (unsigned)swf.main_frame_count, swf.main_label_count,
            swf.main_command_count, swf.main_init_action_count,
            swf.dict_count, swf.count_images, swf.count_shapes, swf.count_morphs,
            swf.count_sprites, swf.count_fonts, swf.count_texts, swf.count_edittexts);
    }
    /* 14. Wwise v113 Soundbank (.bnk) */
    else if ((len >= 8 && std::memcmp(bytes, "BKHD", 4) == 0) || ext == ".bnk") {
        fmt = "bnk";
        df_bnk_info_t bi;
        std::memset(&bi, 0, sizeof(bi));
        int valid = (bytes != nullptr) ? df_inspect_soundbank_bytes(bytes, len, &bi, &quiet) : 0;
        dfci::sb_appendf(doc,
            "// Decompiled DOOM (2016) Wwise v113 SoundBank (.bnk): %s (%zu bytes)\n{\n"
            "    header = {\n"
            "        magic = \"BKHD\";\n"
            "        topologicalValid = %s;\n"
            "        wwiseVersion = %u; // DOOM 2016 expects 113 (0x71)\n"
            "        bankId = \"0x%08x\";\n"
            "        projectId = \"0x%08x\";\n"
            "        bankName = \"%s\";\n"
            "        didxMediaCount = %u;\n"
            "        hircObjectCount = %u;\n"
            "        counts = { events = %u; actions = %u; sounds = %u; ranSeq = %u; actorMixers = %u; attenuations = %u; };\n"
            "    };\n",
            disp.c_str(), len, valid ? "true" : "false",
            bi.bkhd_version, bi.bank_id, bi.project_id, bi.stid_name,
            bi.didx_count, bi.hirc_count,
            bi.count_event, bi.count_action, bi.count_sound,
            bi.count_ranseq, bi.count_actor_mixer, bi.count_attenuation);

        /* Walk DIDX & HIRC chunks directly to print embedded media and event/action/sound object table */
        size_t pos = 0;
        while (bytes && pos + 8u <= len) {
            char tag[5];
            std::memcpy(tag, bytes + pos, 4);
            tag[4] = '\0';
            uint32_t clen = dfci::fmt_rd_u32le(bytes + pos + 4u);
            if (!std::isupper((unsigned char)tag[0]) || clen > len - pos - 8u) break;
            const uint8_t *cp = bytes + pos + 8u;

            if (std::memcmp(tag, "DIDX", 4) == 0) {
                uint32_t n_med = clen / 12u;
                dfci::sb_appendf(doc, "    didxMedia = {\n        num = %u;\n", n_med);
                uint32_t show_m = std::min<uint32_t>(n_med, 128u);
                for (uint32_t m = 0; m < show_m; m++) {
                    uint32_t mid = dfci::fmt_rd_u32le(cp + m * 12u);
                    uint32_t moff = dfci::fmt_rd_u32le(cp + m * 12u + 4u);
                    uint32_t msz = dfci::fmt_rd_u32le(cp + m * 12u + 8u);
                    dfci::sb_appendf(doc,
                        "        item[%u] = { mediaId = \"0x%08x\"; dataOffset = %u; sizeBytes = %u; }\n",
                        m, mid, moff, msz);
                }
                doc += "    };\n";
            } else if (std::memcmp(tag, "HIRC", 4) == 0 && clen >= 4u) {
                uint32_t n_obj = dfci::fmt_rd_u32le(cp);
                dfci::sb_appendf(doc, "    hircObjects = {\n        num = %u;\n", n_obj);
                size_t hp = 4u;
                uint32_t show_o = std::min<uint32_t>(n_obj, 256u);
                for (uint32_t oi = 0; oi < n_obj && hp + 9u <= clen; oi++) {
                    uint8_t otype = cp[hp];
                    uint32_t olen = dfci::fmt_rd_u32le(cp + hp + 1u);
                    if (olen < 4u || hp + 5u + olen > clen) break;
                    uint32_t oid = dfci::fmt_rd_u32le(cp + hp + 5u);
                    if (oi < show_o) {
                        uint32_t target_id = 0;
                        if (otype == DF_HIRC_ACTION && olen >= 10u) {
                            target_id = dfci::fmt_rd_u32le(cp + hp + 5u + 6u);
                        } else if (otype == DF_HIRC_EVENT && olen >= 9u && cp[hp + 9u] >= 1u) {
                            target_id = dfci::fmt_rd_u32le(cp + hp + 10u);
                        } else if (otype == DF_HIRC_SOUND && olen >= 13u) {
                            target_id = dfci::fmt_rd_u32le(cp + hp + 5u + 9u);
                        }
                        if (target_id != 0) {
                            dfci::sb_appendf(doc,
                                "        item[%u] = { type = \"%s\" (%u); id = \"0x%08x\"; payloadBytes = %u; targetId = \"0x%08x\"; }\n",
                                oi, dfci::hirc_type_label(otype), (unsigned)otype, oid, olen, target_id);
                        } else {
                            dfci::sb_appendf(doc,
                                "        item[%u] = { type = \"%s\" (%u); id = \"0x%08x\"; payloadBytes = %u; }\n",
                                oi, dfci::hirc_type_label(otype), (unsigned)otype, oid, olen);
                        }
                    }
                    hp += 5u + (size_t)olen;
                }
                doc += "    };\n";
            }
            pos += 8u + (size_t)clen;
        }
        doc += "}\n";
    }
    /* 15. Wwise .wem / RIFF WAVE (.wem, .wav) */
    else if ((len >= 12 && std::memcmp(bytes, "RIFF", 4) == 0 && std::memcmp(bytes + 8, "WAVE", 4) == 0) ||
             ext == ".wem" || ext == ".wav") {
        df_wem_info_t wi;
        std::memset(&wi, 0, sizeof(wi));
        int valid = (bytes != nullptr) ? df_inspect_wem_bytes(bytes, len, &wi, &quiet) : 0;
        if (!valid && bytes && len >= 12 && std::memcmp(bytes, "RIFF", 4) == 0) {
            size_t pos = 12u;
            while (pos + 8u <= len) {
                uint32_t clen = dfci::fmt_rd_u32le(bytes + pos + 4u);
                if (std::memcmp(bytes + pos, "fmt ", 4) == 0 && pos + 24u <= len) {
                    wi.format_tag = dfci::fmt_rd_u16le(bytes + pos + 8u);
                    wi.channels = dfci::fmt_rd_u16le(bytes + pos + 10u);
                    wi.sample_rate = dfci::fmt_rd_u32le(bytes + pos + 12u);
                    wi.avg_bytes_per_sec = dfci::fmt_rd_u32le(bytes + pos + 16u);
                    wi.block_align = dfci::fmt_rd_u16le(bytes + pos + 20u);
                    wi.bits_per_sample = dfci::fmt_rd_u16le(bytes + pos + 22u);
                } else if (std::memcmp(bytes + pos, "data", 4) == 0) {
                    wi.data_offset = (uint32_t)(pos + 8u);
                    wi.data_size = clen;
                }
                if (clen > len - pos - 8u) break;
                pos += 8u + (size_t)clen + ((clen & 1u) ? 1u : 0u);
            }
        }
        fmt = (ext == ".wem" || wi.format_tag == DF_WEM_FMT_WWISE_IMA) ? "wem" : "wav";
        const char *codec_name =
            (wi.format_tag == DF_WEM_FMT_WWISE_IMA)  ? "Wwise 4-bit IMA ADPCM (0x0002)" :
            (wi.format_tag == DF_WEM_FMT_PCM)        ? "Linear PCM16 (0x0001)" :
            (wi.format_tag == DF_WEM_FMT_EXTENSIBLE) ? "WAVEFORMATEXTENSIBLE PCM16 (0xFFFE)" :
            (wi.format_tag == 0xFFFFu)               ? "Wwise Vorbis (0xFFFF)" :
                                                       "RIFF WAVE Codec";
        double duration_s = 0.0;
        if (wi.avg_bytes_per_sec > 0) {
            duration_s = (double)wi.data_size / (double)wi.avg_bytes_per_sec;
        } else if (wi.sample_rate > 0 && wi.channels > 0 && wi.bits_per_sample > 0) {
            double bps = (double)wi.sample_rate * (double)wi.channels * ((double)wi.bits_per_sample / 8.0);
            if (bps > 0.0) duration_s = (double)wi.data_size / bps;
        }
        dfci::sb_appendf(doc,
            "// Decompiled DOOM (2016) RIFF/%s Audio Stream: %s (%zu bytes)\n{\n"
            "    header = {\n"
            "        format = \"%s\";\n"
            "        codec = \"%s\";\n"
            "        formatTag = \"0x%04x\";\n"
            "        channels = %u;\n"
            "        sampleRateHz = %u;\n"
            "        avgBytesPerSec = %u;\n"
            "        blockAlign = %u;\n"
            "        bitsPerSample = %u;\n"
            "        channelMask = \"0x%08x\";\n"
            "        dataOffset = %u;\n"
            "        dataBytes = %u;\n"
            "        durationSec = %.4f;\n"
            "        hasSmplLoop = %s;\n"
            "        loopRangeFrames = ( %u %u );\n"
            "    };\n}\n",
            fmt.c_str(), disp.c_str(), len, fmt.c_str(), codec_name,
            (unsigned)wi.format_tag, (unsigned)wi.channels, wi.sample_rate,
            wi.avg_bytes_per_sec, (unsigned)wi.block_align, (unsigned)wi.bits_per_sample,
            wi.channel_mask, wi.data_offset, wi.data_size, duration_s,
            wi.has_smpl_loop ? "true" : "false", wi.loop_start, wi.loop_end);
    }
    /* 16. DOOM 2016 `idf+` / `idf*` SDF Font Metrics (.dat / .idf) */
    else if ((len >= 12 && std::memcmp(bytes, "idf", 3) == 0 && (bytes[3] == '+' || bytes[3] == '*')) ||
             ext == ".idf" || (ext == ".dat" && len >= 14 && std::memcmp(bytes, "idf", 3) == 0)) {
        fmt = "idf_font";
        bool is_plus = (len >= 4 && bytes[3] == '+');
        size_t head_len = is_plus ? 14u : 12u;
        if (bytes && len >= head_len) {
            int16_t pt_sz = dfci::fmt_rd_s16be(bytes + 4u);
            int16_t asc = dfci::fmt_rd_s16be(bytes + 6u);
            int16_t desc = dfci::fmt_rd_s16be(bytes + 8u);
            uint16_t align_w = is_plus ? dfci::fmt_rd_u16be(bytes + 10u) : 0u;
            uint16_t gcount = dfci::fmt_rd_u16be(bytes + (is_plus ? 12u : 10u));
            size_t expected = head_len + (size_t)gcount * 14u;
            bool size_ok = (len == expected);
            dfci::sb_appendf(doc,
                "// Decompiled DOOM (2016) idFont Distance-Field Metrics (%s): %s (%zu bytes)\n{\n"
                "    header = {\n"
                "        magic = \"%s\";\n"
                "        pointSize = %d;\n"
                "        ascender = %d;\n"
                "        descender = %d;\n"
                "        alignmentWord = %u;\n"
                "        glyphCount = %u;\n"
                "        exactSizeValid = %s;\n"
                "    };\n",
                is_plus ? "idf+" : "idf*", disp.c_str(), len,
                is_plus ? "idf+" : "idf*", (int)pt_sz, (int)asc, (int)desc,
                (unsigned)align_w, (unsigned)gcount, size_ok ? "true" : "false");
            if (len >= expected) {
                const uint8_t *gl_base = bytes + head_len;
                const uint8_t *cp_base = gl_base + (size_t)gcount * 10u;
                uint16_t show_g = std::min<uint16_t>(gcount, 128u);
                dfci::sb_appendf(doc, "    glyphs = {\n        num = %u;\n", (unsigned)gcount);
                for (uint16_t i = 0; i < show_g; i++) {
                    const uint8_t *gr = gl_base + (size_t)i * 10u;
                    uint32_t cp = dfci::fmt_rd_u32le(cp_base + (size_t)i * 4u);
                    char ch_disp[8];
                    if (cp >= 32u && cp <= 126u && cp != '"' && cp != '\\') {
                        std::snprintf(ch_disp, sizeof(ch_disp), "'%c'", (char)cp);
                    } else {
                        std::snprintf(ch_disp, sizeof(ch_disp), "U+%04X", cp);
                    }
                    dfci::sb_appendf(doc,
                        "        item[%u] = { codepoint = %u /* %s */; size = ( %u %u ); "
                        "bearing = ( %d %d ); xSkip = %u; atlasST = ( %u %u ); }\n",
                        (unsigned)i, cp, ch_disp, (unsigned)gr[0], (unsigned)gr[1],
                        (int)(int8_t)gr[3], (int)(int8_t)gr[2], (unsigned)gr[4],
                        (unsigned)dfci::fmt_rd_u16le(gr + 6u), (unsigned)dfci::fmt_rd_u16le(gr + 8u));
                }
                doc += "    };\n";
            }
            doc += "}\n";
        } else {
            dfci::sb_appendf(doc, "// Decompiled DOOM (2016) idFont Metrics: %s (%zu bytes)\n{\n}\n",
                             disp.c_str(), len);
        }
    }
    /* 17. Fallback raw binary summary */
    else {
        fmt = ext.empty() ? "binary" : ext.substr(1);
        dfci::sb_appendf(doc,
            "// Binary Asset: %s (%zu bytes)\n{\n"
            "    header = {\n"
            "        format = \"%s\";\n"
            "        byteLength = %zu;\n"
            "    };\n}\n",
            disp.c_str(), len, fmt.c_str(), len);
    }

    df_diag_list_free(&quiet);

    std::string hex_dump = dfci::build_hex_ascii_dump(bytes, len, 4096);
    if (out_format && format_cap > 0) {
        std::snprintf(out_format, format_cap, "%s", fmt.c_str());
    }
    if (out_decompiled) *out_decompiled = dfci::ci_strdup(doc);
    if (out_hex) *out_hex = dfci::ci_strdup(hex_dump);
    return 1;
}

/* =========================================================================
 * 2. Public C API: Document Outline Symbols (< 5 ms)
 * ========================================================================= */

extern "C" char *df_code_intel_document_symbols_json(df_code_intel_ctx_t *ctx,
                                                     const char *rel_path,
                                                     const char *buffer_text)
{
    (void)ctx;
    std::string rel = rel_path ? dfci::ci_to_forward(rel_path) : "";
    std::string ext = dfci::ci_file_ext_low(rel);
    std::string src = buffer_text ? buffer_text : "";

    struct SymItem {
        std::string name;
        std::string detail;
        std::string kind;
        std::string icon;
        std::string tone;
        int line = 1;
        int end_line = 1;
        int col = 1;
    };
    std::vector<SymItem> syms;
    std::vector<std::string> lines;
    dfci::split_lines_keep_text(src, lines);

    auto first_quoted = [](const std::string &s, size_t from = 0, size_t *after = nullptr) -> std::string {
        size_t q1 = s.find('"', from);
        size_t q2 = (q1 != std::string::npos) ? s.find('"', q1 + 1) : std::string::npos;
        if (q1 != std::string::npos && q2 != std::string::npos) {
            if (after) *after = q2 + 1;
            return s.substr(q1 + 1, q2 - q1 - 1);
        }
        return std::string();
    };

    /* A. Declarations (.decl, 19 native DOOM 2016 decl extensions, .vmtr) */
    if (dfci::ci_is_decl_like_ext(ext) || ext == ".vmtr" || ext.empty()) {
        struct OpenSym { int sym_idx; };
        std::vector<OpenSym> bstack;
        bool in_blk_cmt = false;

        for (size_t li = 0; li < lines.size(); li++) {
            int line_no = (int)(li + 1);
            const std::string &raw = lines[li];
            std::string clean;
            bool in_q = false;
            for (size_t i = 0; i < raw.size(); i++) {
                char c = raw[i];
                if (in_blk_cmt) {
                    if (c == '*' && i + 1 < raw.size() && raw[i + 1] == '/') { in_blk_cmt = false; i++; }
                    continue;
                }
                if (in_q) {
                    clean.push_back(c);
                    if (c == '\\' && i + 1 < raw.size()) clean.push_back(raw[++i]);
                    else if (c == '"') in_q = false;
                    continue;
                }
                if (c == '/' && i + 1 < raw.size() && raw[i + 1] == '/') break;
                if (c == '/' && i + 1 < raw.size() && raw[i + 1] == '*') { in_blk_cmt = true; i++; continue; }
                if (c == '"') in_q = true;
                clean.push_back(c);
            }

            std::string s = dfci::ci_trim(clean);
            if (s.empty()) continue;

            size_t col1 = 1;
            while (col1 - 1 < raw.size() && (raw[col1 - 1] == ' ' || raw[col1 - 1] == '\t')) col1++;

            int opens = 0, closes = 0;
            in_q = false;
            for (char c : s) {
                if (c == '"') in_q = !in_q;
                else if (!in_q && c == '{') opens++;
                else if (!in_q && c == '}') closes++;
            }

            std::string key;
            size_t ke = 0;
            if (std::isalpha((unsigned char)s[0]) || s[0] == '_') {
                while (ke < s.size() && (std::isalnum((unsigned char)s[ke]) || s[ke] == '_' ||
                                         s[ke] == '[' || s[ke] == ']')) {
                    ke++;
                }
                key = s.substr(0, ke);
            }
            std::string klow = dfci::ci_lower(key);
            std::string rhs = dfci::ci_trim(s.substr(ke));
            if (!rhs.empty() && rhs.front() == '=') rhs = dfci::ci_trim(rhs.substr(1));
            if (!rhs.empty() && rhs.back() == ';') { rhs.pop_back(); rhs = dfci::ci_trim(rhs); }

            int created_sym = -1;
            if (!key.empty() && bstack.size() <= 3) {
                if (klow == "type" && bstack.size() <= 1) {
                    size_t sp = rhs.find_first_of(" \t{");
                    std::string val = (sp == std::string::npos) ? rhs : rhs.substr(0, sp);
                    syms.push_back({ "type " + val, "Format-2 Archetype", "archetype", "box", "rust", line_no, line_no, (int)col1 });
                } else if ((klow == "inherit" || klow == "class" || klow == "standin" || klow == "base" || klow == "name") &&
                           bstack.size() <= 1 && opens == 0) {
                    std::string qv = first_quoted(rhs);
                    if (qv.empty()) qv = rhs;
                    syms.push_back({ key, qv, "property", "git-branch", "teal", line_no, line_no, (int)col1 });
                } else if (klow == "edit" && opens > closes) {
                    created_sym = (int)syms.size();
                    syms.push_back({ "edit", "Engine Properties", "block", "sliders", "violet", line_no, line_no, (int)col1 });
                } else if (klow == "tag" && opens > closes) {
                    std::string tn = first_quoted(rhs);
                    created_sym = (int)syms.size();
                    syms.push_back({ "tag \"" + tn + "\"", "MD6 Socket Tag", "socket", "anchor", "gold", line_no, line_no, (int)col1 });
                } else if (klow == "anim") {
                    size_t a1 = 0;
                    std::string al = first_quoted(rhs, 0, &a1);
                    std::string ap = first_quoted(rhs, a1);
                    if (!al.empty()) {
                        if (opens > closes) created_sym = (int)syms.size();
                        syms.push_back({ "anim \"" + al + "\"", ap.empty() ? "MD6 Clip" : ap, "clip", "film", "green", line_no, line_no, (int)col1 });
                    }
                } else if ((klow == "body" || klow == "fixed" || klow == "ballandsocketjoint" ||
                            klow == "universaljoint" || klow == "hinge" || klow == "slider" || klow == "spring") &&
                           opens > closes) {
                    std::string bn = first_quoted(rhs);
                    created_sym = (int)syms.size();
                    syms.push_back({ bn.empty() ? key : (key + " \"" + bn + "\""), "idDeclAF Physics", "physics", "activity", "blue", line_no, line_no, (int)col1 });
                } else if (klow == "mod" && opens > closes) {
                    size_t sp = rhs.find_first_of(" \t{");
                    std::string mid = (sp == std::string::npos) ? rhs : rhs.substr(0, sp);
                    created_sym = (int)syms.size();
                    syms.push_back({ "mod " + mid, "Weapon Mod Slot", "mod", "wrench", "rust", line_no, line_no, (int)col1 });
                } else if ((klow == "inputs" || klow == "outputs" || klow == "properties") && opens > closes) {
                    created_sym = (int)syms.size();
                    syms.push_back({ key, "Logic Node Pins", "pins", "cpu", "teal", line_no, line_no, (int)col1 });
                } else if (opens > closes) {
                    created_sym = (int)syms.size();
                    bool is_item = dfci::ci_starts_with(klow, "item[");
                    syms.push_back({ key, is_item ? "List Entry" : "Block", is_item ? "item" : "struct", "braces", "blue", line_no, line_no, (int)col1 });
                }
            }

            in_q = false;
            bool attached = false;
            for (char c : s) {
                if (c == '"') in_q = !in_q;
                else if (!in_q && c == '{') {
                    int sidx = (!attached && created_sym >= 0) ? created_sym : -1;
                    attached = true;
                    bstack.push_back({ sidx });
                } else if (!in_q && c == '}') {
                    if (!bstack.empty()) {
                        int sidx = bstack.back().sym_idx;
                        bstack.pop_back();
                        if (sidx >= 0 && (size_t)sidx < syms.size()) {
                            syms[(size_t)sidx].end_line = line_no;
                        }
                    }
                }
            }
        }
    }
    /* B. Lua 5.4 Scripts (.lua) */
    else if (ext == ".lua") {
        struct OpenBlk { int sym_idx; int depth; };
        std::vector<OpenBlk> bstack;
        int depth = 0;

        for (size_t li = 0; li < lines.size(); li++) {
            int line_no = (int)(li + 1);
            const std::string &raw = lines[li];
            std::string tr = dfci::ci_trim(raw);
            if (tr.empty()) continue;

            size_t col1 = 1;
            while (col1 - 1 < raw.size() && (raw[col1 - 1] == ' ' || raw[col1 - 1] == '\t')) col1++;

            size_t nd = tr.find("@df:node ");
            if (nd != std::string::npos) {
                std::string nid = dfci::ci_trim(tr.substr(nd + 9));
                size_t sp = nid.find_first_of(" \t");
                if (sp != std::string::npos) nid = nid.substr(0, sp);
                if (!nid.empty()) {
                    syms.push_back({ "@df:node " + nid, "Visual Graph Node", "visual_node", "workflow", "violet", line_no, line_no, (int)col1 });
                }
            }
            if (dfci::ci_starts_with(tr, "--")) continue;

            /* Strip trailing `--` comment outside quotes */
            std::string code = tr;
            bool q = false;
            char qc = '"';
            for (size_t i = 0; i < code.size(); i++) {
                if (q) {
                    if (code[i] == '\\' && i + 1 < code.size()) i++;
                    else if (code[i] == qc) q = false;
                } else if (code[i] == '"' || code[i] == '\'') {
                    q = true; qc = code[i];
                } else if (code[i] == '-' && i + 1 < code.size() && code[i + 1] == '-') {
                    code.erase(i);
                    break;
                }
            }
            code = dfci::ci_trim(code);
            if (code.empty()) continue;

            int created_sym = -1;
            if (dfci::ci_starts_with(code, "owns(") || dfci::ci_starts_with(code, "owns ") ||
                dfci::ci_starts_with(code, "uses(") || dfci::ci_starts_with(code, "uses ")) {
                std::string verb = code.substr(0, 4);
                std::string qv = first_quoted(code);
                if (!qv.empty()) {
                    syms.push_back({ verb + "(\"" + qv + "\")", "Unit-Slice Asset Claim", "asset_ref", "package", "gold", line_no, line_no, (int)col1 });
                }
            } else if (dfci::ci_starts_with(code, "on.")) {
                size_t lp = code.find('(');
                std::string hhead = dfci::ci_trim(lp == std::string::npos ? code : code.substr(0, lp));
                std::string qarg = (lp != std::string::npos) ? first_quoted(code, lp) : "";
                created_sym = (int)syms.size();
                syms.push_back({ hhead, qarg.empty() ? "Engine Event Hook" : ("filter: " + qarg), "hook", "zap", "rust", line_no, line_no, (int)col1 });
            } else if (dfci::ci_starts_with(code, "local function ") || dfci::ci_starts_with(code, "function ")) {
                bool is_loc = dfci::ci_starts_with(code, "local ");
                std::string rest = dfci::ci_trim(code.substr(is_loc ? 15 : 9));
                size_t rp = rest.find(')');
                std::string sig = (rp != std::string::npos) ? rest.substr(0, rp + 1) : rest;
                size_t lp = sig.find('(');
                std::string fn = dfci::ci_trim(lp == std::string::npos ? sig : sig.substr(0, lp));
                std::string params = (lp != std::string::npos) ? sig.substr(lp) : "()";
                created_sym = (int)syms.size();
                syms.push_back({ fn, (is_loc ? "local " : "") + params, "function", "code", "teal", line_no, line_no, (int)col1 });
            }

            /* Update Lua block depth to close `endLine` */
            int delta = 0;
            bool loop_hdr = false;
            q = false;
            for (size_t i = 0; i < code.size(); i++) {
                char c = code[i];
                if (q) {
                    if (c == '\\' && i + 1 < code.size()) i++;
                    else if (c == qc) q = false;
                    continue;
                }
                if (c == '"' || c == '\'') { q = true; qc = c; continue; }
                if (dfci::ci_is_lua_ident_ch(c)) {
                    size_t j = i;
                    while (j < code.size() && dfci::ci_is_lua_ident_ch(code[j])) j++;
                    std::string w = code.substr(i, j - i);
                    if (w == "for" || w == "while") { delta++; loop_hdr = true; }
                    else if (w == "function" || w == "if" || w == "repeat") delta++;
                    else if (w == "do") { if (loop_hdr) loop_hdr = false; else delta++; }
                    else if (w == "end" || w == "until") delta--;
                    i = j - 1;
                }
            }
            if (created_sym >= 0 && delta > 0) {
                bstack.push_back({ created_sym, depth + 1 });
            }
            depth = std::max(0, depth + delta);
            while (!bstack.empty() && depth < bstack.back().depth) {
                int sidx = bstack.back().sym_idx;
                bstack.pop_back();
                if (sidx >= 0 && (size_t)sidx < syms.size()) syms[(size_t)sidx].end_line = line_no;
            }
        }
    }
    /* C. JSON & idMD6Rig (.json, .md6rig) */
    else if (ext == ".json" || ext == ".md6rig") {
        struct JOpen { int sym_idx; char ch; };
        std::vector<JOpen> jstack;
        for (size_t li = 0; li < lines.size(); li++) {
            int line_no = (int)(li + 1);
            const std::string &raw = lines[li];
            std::string tr = dfci::ci_trim(raw);
            if (tr.empty()) continue;

            size_t col1 = 1;
            while (col1 - 1 < raw.size() && (raw[col1 - 1] == ' ' || raw[col1 - 1] == '\t')) col1++;

            int created_sym = -1;
            if (tr.front() == '"' && jstack.size() <= 3) {
                size_t q2 = tr.find('"', 1);
                size_t colon = (q2 != std::string::npos) ? tr.find(':', q2 + 1) : std::string::npos;
                if (q2 != std::string::npos && colon != std::string::npos) {
                    std::string k = tr.substr(1, q2 - 1);
                    std::string vpart = dfci::ci_trim(tr.substr(colon + 1));
                    if (!vpart.empty() && vpart.back() == ',') vpart.pop_back();
                    bool opens_blk = (!vpart.empty() && (vpart.front() == '{' || vpart.front() == '['));
                    std::string det = opens_blk ? (vpart.front() == '[' ? "Array" : "Object") : vpart;
                    if (det.size() > 48) det = det.substr(0, 45) + "...";
                    created_sym = (int)syms.size();
                    syms.push_back({ k, det, opens_blk ? "block" : "property", opens_blk ? "braces" : "key", "teal", line_no, line_no, (int)col1 });
                }
            }

            bool q = false;
            bool attached = false;
            for (size_t i = 0; i < tr.size(); i++) {
                char c = tr[i];
                if (q) {
                    if (c == '\\' && i + 1 < tr.size()) i++;
                    else if (c == '"') q = false;
                    continue;
                }
                if (c == '"') { q = true; continue; }
                if (c == '{' || c == '[') {
                    int sidx = (!attached && created_sym >= 0) ? created_sym : -1;
                    attached = true;
                    jstack.push_back({ sidx, c });
                } else if (c == '}' || c == ']') {
                    if (!jstack.empty()) {
                        int sidx = jstack.back().sym_idx;
                        jstack.pop_back();
                        if (sidx >= 0 && (size_t)sidx < syms.size()) syms[(size_t)sidx].end_line = line_no;
                    }
                }
            }
        }
    }
    /* D. Valve-220 Map (.map) */
    else if (ext == ".map") {
        int depth = 0;
        int ent_start = 1;
        int brush_cnt = 0;
        std::string cname, tname;
        for (size_t li = 0; li < lines.size(); li++) {
            int line_no = (int)(li + 1);
            std::string tr = dfci::ci_trim(lines[li]);
            if (tr.empty() || dfci::ci_starts_with(tr, "//")) continue;
            if (tr == "{") {
                depth++;
                if (depth == 1) { ent_start = line_no; brush_cnt = 0; cname.clear(); tname.clear(); }
                else if (depth == 2) brush_cnt++;
            } else if (tr == "}") {
                if (depth == 1) {
                    std::string label = cname.empty() ? "entity" : cname;
                    if (!tname.empty()) label += " (" + tname + ")";
                    syms.push_back({ label, std::to_string(brush_cnt) + " brushes", "entity", "box", "rust", ent_start, line_no, 1 });
                }
                depth = std::max(0, depth - 1);
            } else if (depth == 1 && tr.front() == '"') {
                size_t a1 = 0;
                std::string k = first_quoted(tr, 0, &a1);
                std::string v = first_quoted(tr, a1);
                if (_stricmp(k.c_str(), "classname") == 0) cname = v;
                else if (_stricmp(k.c_str(), "targetname") == 0) tname = v;
            }
        }
    }
    /* E. ASCII Vector Field (.fga) */
    else if (ext == ".fga") {
        int hdr_step = 0;
        for (size_t li = 0; li < lines.size() && hdr_step < 3; li++) {
            std::string tr = dfci::ci_trim(lines[li]);
            if (tr.empty() || tr[0] == '#' || dfci::ci_starts_with(tr, "//")) continue;
            if (hdr_step == 0) syms.push_back({ "resolution", tr, "header", "grid", "teal", (int)(li + 1), (int)(li + 1), 1 });
            else if (hdr_step == 1) syms.push_back({ "minAABB", tr, "bounds", "minimize-2", "blue", (int)(li + 1), (int)(li + 1), 1 });
            else if (hdr_step == 2) syms.push_back({ "maxAABB", tr, "bounds", "maximize-2", "blue", (int)(li + 1), (int)lines.size(), 1 });
            hdr_step++;
        }
    }
    /* F. Localization Table (.lang) */
    else if (ext == ".lang") {
        for (size_t li = 0; li < lines.size(); li++) {
            std::string tr = dfci::ci_trim(lines[li]);
            if (dfci::ci_starts_with_ci(tr, "#str_")) {
                size_t ke = 0;
                while (ke < tr.size() && !std::isspace((unsigned char)tr[ke]) && tr[ke] != '"') ke++;
                std::string k = tr.substr(0, ke);
                std::string v = first_quoted(tr, ke);
                if (v.size() > 48) v = v.substr(0, 45) + "...";
                syms.push_back({ k, v, "string", "message-square", "gold", (int)(li + 1), (int)(li + 1), 1 });
            }
        }
    }

    df_jbuf_t b;
    df_jbuf_init(&b);
    df_jbuf_raw(&b, "{\"ok\":true,\"symbols\":[");
    for (size_t i = 0; i < syms.size(); i++) {
        const SymItem &s = syms[i];
        if (i) df_jbuf_raw(&b, ",");
        df_jbuf_raw(&b, "{\"name\":"); df_jbuf_str(&b, s.name.c_str());
        df_jbuf_raw(&b, ",\"detail\":"); df_jbuf_str(&b, s.detail.c_str());
        df_jbuf_raw(&b, ",\"kind\":"); df_jbuf_str(&b, s.kind.c_str());
        df_jbuf_raw(&b, ",\"icon\":"); df_jbuf_str(&b, s.icon.c_str());
        df_jbuf_raw(&b, ",\"tone\":"); df_jbuf_str(&b, s.tone.c_str());
        df_jbuf_printf(&b, ",\"line\":%d,\"endLine\":%d,\"col\":%d}", s.line, s.end_line, s.col);
    }
    df_jbuf_raw(&b, "]}");
    return b.p ? b.p : dfci::ci_strdup("{\"ok\":true,\"symbols\":[]}");
}

/* =========================================================================
 * 3. Public C API: Project-Wide Search & Undo-Backed Replace
 * ========================================================================= */

extern "C" char *df_code_intel_search_mod_json(df_code_intel_ctx_t *ctx,
                                               const char *query,
                                               const char *replace_opt,
                                               int case_sensitive,
                                               int whole_word,
                                               int use_regex,
                                               const char *file_glob_opt,
                                               int apply_replace)
{
    std::string q = query ? query : "";
    std::string rep = replace_opt ? replace_opt : "";
    std::string globs = file_glob_opt ? file_glob_opt : "";

    if (q.empty()) {
        return dfci::ci_strdup("{\"ok\":true,\"query\":\"\",\"applied\":false,\"fileCount\":0,\"matchCount\":0,\"replacedCount\":0,\"matches\":[]}");
    }

    std::string mod_dir;
    if (ctx) {
        std::shared_lock<std::shared_mutex> rlk(ctx->mu);
        mod_dir = ctx->mod_dir;
    }
    if (mod_dir.empty() || !df_cli_dir_exists(mod_dir.c_str())) {
        return dfci::ci_strdup("{\"ok\":false,\"error\":\"No active mod workspace directory.\"}");
    }

    std::regex rx;
    if (use_regex) {
        try {
            std::regex_constants::syntax_option_type flags = std::regex_constants::ECMAScript;
            if (!case_sensitive) flags |= std::regex_constants::icase;
            rx = std::regex(q, flags);
        } catch (const std::regex_error &e) {
            df_jbuf_t eb;
            df_jbuf_init(&eb);
            df_jbuf_raw(&eb, "{\"ok\":false,\"error\":");
            df_jbuf_str(&eb, e.what());
            df_jbuf_raw(&eb, "}");
            return eb.p;
        }
    }

    std::string q_low = dfci::ci_lower(q);
    auto is_word_ch = [](char c) { return std::isalnum((unsigned char)c) || c == '_'; };

    std::vector<std::string> cand_rels;
    dfci::collect_editable_mod_files_rec(mod_dir, mod_dir, std::string(), 0, cand_rels);
    std::sort(cand_rels.begin(), cand_rels.end(), [](const std::string &a, const std::string &b) {
        bool a_dot = (!a.empty() && a[0] == '.');
        bool b_dot = (!b.empty() && b[0] == '.');
        if (a_dot != b_dot) return !a_dot;
        return a < b;
    });
    std::string globs_low = dfci::ci_lower(globs);
    bool allow_3d_ascii = (globs_low.find("obj") != std::string::npos || globs_low.find("gltf") != std::string::npos);

    struct HitItem {
        std::string rel_path;
        int line = 1;
        int col = 1;
        int end_col = 1;
        std::string preview;
    };
    std::vector<HitItem> hits;
    int hit_files = 0;
    int total_matches = 0;
    int total_replaced = 0;
    bool any_written = false;

    for (const std::string &rel : cand_rels) {
        if (!allow_3d_ascii &&
            ((rel.size() >= 4 && _stricmp(rel.c_str() + rel.size() - 4, ".obj") == 0) ||
             (rel.size() >= 5 && _stricmp(rel.c_str() + rel.size() - 5, ".gltf") == 0))) {
            continue;
        }
        if (!dfci::matches_file_globs(rel, globs)) continue;
        std::string abs_p = dfci::ci_path_join(mod_dir, rel);
        std::vector<uint8_t> bytes;
        if (!dfci::ci_read_file_bytes(abs_p, bytes) || !dfci::is_searchable_text_file(rel, bytes)) continue;

        std::string txt(reinterpret_cast<const char *>(bytes.data()), bytes.size());
        bool crlf = (txt.find("\r\n") != std::string::npos);
        bool trailing_nl = (!txt.empty() && txt.back() == '\n');
        std::vector<std::string> lines;
        dfci::split_lines_keep_text(txt, lines);
        if (trailing_nl && !lines.empty() && lines.back().empty()) lines.pop_back();

        int file_hits = 0;
        for (size_t li = 0; li < lines.size(); li++) {
            const std::string &ln = lines[li];
            std::string new_ln;
            if (apply_replace) new_ln.reserve(ln.size() + 32);

            if (use_regex) {
                size_t last_end = 0;
                auto it = std::sregex_iterator(ln.begin(), ln.end(), rx);
                auto end_it = std::sregex_iterator();
                bool line_touched = false;
                for (; it != end_it; ++it) {
                    const std::smatch &m = *it;
                    size_t ms = (size_t)m.position();
                    size_t mlen = (size_t)m.length();
                    if (mlen == 0) continue;
                    if (whole_word) {
                        if ((ms > 0 && is_word_ch(ln[ms - 1])) ||
                            (ms + mlen < ln.size() && is_word_ch(ln[ms + mlen]))) {
                            continue;
                        }
                    }
                    file_hits++;
                    total_matches++;
                    if (hits.size() < 2000) {
                        std::string prev = dfci::ci_trim(ln);
                        if (prev.size() > 160) prev = prev.substr(0, 157) + "...";
                        hits.push_back({ rel, (int)(li + 1), (int)(ms + 1), (int)(ms + 1 + mlen), prev });
                    }
                    if (apply_replace) {
                        new_ln.append(ln, last_end, ms - last_end);
                        new_ln += m.format(rep);
                        last_end = ms + mlen;
                        total_replaced++;
                        line_touched = true;
                    }
                }
                if (apply_replace && line_touched) {
                    new_ln.append(ln, last_end, ln.size() - last_end);
                    lines[li] = std::move(new_ln);
                }
            } else {
                std::string hay = case_sensitive ? ln : dfci::ci_lower(ln);
                const std::string &ndl = case_sensitive ? q : q_low;
                size_t pos = 0;
                size_t last_end = 0;
                bool line_touched = false;
                while (pos <= hay.size() && (pos = hay.find(ndl, pos)) != std::string::npos) {
                    size_t mlen = ndl.size();
                    bool word_ok = true;
                    if (whole_word) {
                        if ((pos > 0 && is_word_ch(ln[pos - 1])) ||
                            (pos + mlen < ln.size() && is_word_ch(ln[pos + mlen]))) {
                            word_ok = false;
                        }
                    }
                    if (word_ok) {
                        file_hits++;
                        total_matches++;
                        if (hits.size() < 2000) {
                            std::string prev = dfci::ci_trim(ln);
                            if (prev.size() > 160) prev = prev.substr(0, 157) + "...";
                            hits.push_back({ rel, (int)(li + 1), (int)(pos + 1), (int)(pos + 1 + mlen), prev });
                        }
                        if (apply_replace) {
                            new_ln.append(ln, last_end, pos - last_end);
                            new_ln += rep;
                            last_end = pos + mlen;
                            total_replaced++;
                            line_touched = true;
                        }
                        pos += mlen;
                    } else {
                        pos += 1;
                    }
                }
                if (apply_replace && line_touched) {
                    new_ln.append(ln, last_end, ln.size() - last_end);
                    lines[li] = std::move(new_ln);
                }
            }
        }

        if (file_hits > 0) {
            hit_files++;
            if (apply_replace) {
                std::string eol = crlf ? "\r\n" : "\n";
                std::string updated;
                updated.reserve(txt.size() + 64);
                for (size_t li = 0; li < lines.size(); li++) {
                    if (li) updated += eol;
                    updated += lines[li];
                }
                if (trailing_nl) updated += eol;

                if (updated != txt) {
                    std::string rel_win = dfci::ci_to_backslash(rel);
                    df_diag_list_t udl;
                    df_diag_list_init(&udl);
                    df_undo_record_write(mod_dir.c_str(), rel_win.c_str(),
                                         reinterpret_cast<const unsigned char *>(updated.data()),
                                         updated.size(), "codeintel-search-replace", &udl);
                    df_diag_list_free(&udl);
                    if (df_cli_write_bytes(abs_p.c_str(),
                                           reinterpret_cast<const unsigned char *>(updated.data()),
                                           updated.size())) {
                        any_written = true;
                    }
                }
            }
        }
    }

    if (any_written && ctx) {
        df_code_intel_notify_file_changed(ctx, nullptr);
    }

    df_jbuf_t b;
    df_jbuf_init(&b);
    df_jbuf_raw(&b, "{\"ok\":true,\"query\":"); df_jbuf_str(&b, q.c_str());
    df_jbuf_raw(&b, ",\"applied\":"); df_jbuf_bool(&b, apply_replace ? 1 : 0);
    df_jbuf_printf(&b, ",\"fileCount\":%d,\"matchCount\":%d,\"replacedCount\":%d,\"matches\":[",
                   hit_files, total_matches, total_replaced);
    for (size_t i = 0; i < hits.size(); i++) {
        const HitItem &h = hits[i];
        if (i) df_jbuf_raw(&b, ",");
        df_jbuf_raw(&b, "{\"relPath\":"); df_jbuf_str(&b, h.rel_path.c_str());
        df_jbuf_printf(&b, ",\"line\":%d,\"col\":%d,\"endCol\":%d,\"preview\":", h.line, h.col, h.end_col);
        df_jbuf_str(&b, h.preview.c_str());
        df_jbuf_raw(&b, "}");
    }
    df_jbuf_raw(&b, "]}");
    return b.p ? b.p : dfci::ci_strdup("{\"ok\":false}");
}

/* =========================================================================
 * 4. Public C API: Cross-File & Unit-Slice Find References
 * ========================================================================= */

extern "C" char *df_code_intel_find_references_json(df_code_intel_ctx_t *ctx,
                                                    const char *rel_path,
                                                    const char *buffer_text,
                                                    int line_1based,
                                                    int col_1based)
{
    std::string active_rel = rel_path ? dfci::ci_to_forward(rel_path) : "";
    std::string active_buf = buffer_text ? buffer_text : "";
    std::string mod_dir;
    if (ctx) {
        std::shared_lock<std::shared_mutex> rlk(ctx->mu);
        mod_dir = ctx->mod_dir;
    }
    if (active_buf.empty() && !mod_dir.empty() && !active_rel.empty()) {
        dfci::ci_read_file_text(dfci::ci_path_join(mod_dir, active_rel), active_buf);
    }

    dfci::CursorSymbolTarget target = dfci::resolve_symbol_at_cursor(ctx, active_rel, active_buf,
                                                                     line_1based, col_1based);
    if (!target.ok || target.symbol.empty()) {
        return dfci::ci_strdup("{\"ok\":true,\"symbol\":\"\",\"symbolKind\":\"none\",\"count\":0,\"references\":[]}");
    }

    struct RefHit {
        std::string rel_path;
        int line = 1;
        int col = 1;
        int end_col = 1;
        std::string role; /* definition, reference, lua, decl, toybox */
        std::string preview;
    };
    std::vector<RefHit> refs;

    /* Collect workspace files + active buffer */
    std::vector<std::string> files;
    if (!mod_dir.empty() && df_cli_dir_exists(mod_dir.c_str())) {
        dfci::collect_editable_mod_files_rec(mod_dir, mod_dir, std::string(), 0, files);
        std::sort(files.begin(), files.end());
    }
    if (!active_rel.empty()) {
        bool present = false;
        for (const std::string &f : files) {
            if (_stricmp(f.c_str(), active_rel.c_str()) == 0) { present = true; break; }
        }
        if (!present) files.push_back(active_rel);
    }

    auto is_word_ch = [](char c) { return std::isalnum((unsigned char)c) || c == '_'; };

    /* If target is backed by a mod `.decl` file, record its definition header first */
    if (!target.decl_rel_path.empty()) {
        std::string dtxt;
        if (_stricmp(target.decl_rel_path.c_str(), active_rel.c_str()) == 0 && !active_buf.empty()) {
            dtxt = active_buf;
        } else if (!mod_dir.empty()) {
            dfci::ci_read_file_text(dfci::ci_path_join(mod_dir, target.decl_rel_path), dtxt);
        }
        std::vector<std::string> dlines;
        dfci::split_lines_keep_text(dtxt, dlines);
        int def_ln = 1;
        std::string def_prev = target.decl_rel_path;
        for (size_t li = 0; li < dlines.size(); li++) {
            std::string tr = dfci::ci_trim(dlines[li]);
            if (dfci::ci_starts_with_ci(tr, "type ") || dfci::ci_starts_with_ci(tr, "name ")) {
                def_ln = (int)(li + 1);
                def_prev = tr;
                break;
            }
        }
        refs.push_back({ target.decl_rel_path, def_ln, 1, (int)def_prev.size() + 1, "definition", def_prev });
    }

    for (const std::string &rel : files) {
        if (dfci::ci_starts_with_ci(rel, ".studio/")) continue;
        std::string ext = dfci::ci_file_ext_low(rel);
        if (!dfci::ci_is_decl_like_ext(ext) && ext != ".lua" && ext != ".json" &&
            ext != ".md6rig" && ext != ".lang" && ext != ".map" && ext != ".vmtr") {
            continue;
        }

        std::string txt;
        if (_stricmp(rel.c_str(), active_rel.c_str()) == 0 && !active_buf.empty()) {
            txt = active_buf;
        } else if (!mod_dir.empty()) {
            std::vector<uint8_t> fbytes;
            if (!dfci::ci_read_file_bytes(dfci::ci_path_join(mod_dir, rel), fbytes) ||
                !dfci::is_searchable_text_file(rel, fbytes)) {
                continue;
            }
            txt.assign(reinterpret_cast<const char *>(fbytes.data()), fbytes.size());
        } else {
            continue;
        }

        std::vector<std::string> lines;
        dfci::split_lines_keep_text(txt, lines);

        if (target.kind == "lua_symbol") {
            if (ext != ".lua") continue;
            const std::string &ident = target.symbol;
            for (size_t li = 0; li < lines.size(); li++) {
                const std::string &ln = lines[li];
                /* Strip `--` comment */
                size_t cmt = ln.find("--");
                std::string code = (cmt == std::string::npos) ? ln : ln.substr(0, cmt);
                size_t pos = 0;
                while ((pos = code.find(ident, pos)) != std::string::npos) {
                    bool lok = (pos == 0 || !is_word_ch(code[pos - 1]));
                    bool rok = (pos + ident.size() >= code.size() || !is_word_ch(code[pos + ident.size()]));
                    if (lok && rok) {
                        std::string tr = dfci::ci_trim(code);
                        bool is_def = (dfci::ci_starts_with(tr, "local function " + ident) ||
                                       dfci::ci_starts_with(tr, "function " + ident) ||
                                       (dfci::ci_starts_with(tr, "function ") && tr.find("." + ident) != std::string::npos) ||
                                       (dfci::ci_starts_with(tr, "function ") && tr.find(":" + ident) != std::string::npos) ||
                                       dfci::ci_starts_with(tr, "local " + ident + " ") ||
                                       dfci::ci_starts_with(tr, "local " + ident + "="));
                        refs.push_back({
                            rel, (int)(li + 1), (int)(pos + 1), (int)(pos + 1 + ident.size()),
                            is_def ? "definition" : "lua", dfci::ci_trim(ln)
                        });
                    }
                    pos += ident.size();
                }
            }
            continue;
        }

        /* Quoted or token alias scan across .decl, .lua, editor/toybox.json, mod.json, .lang, .map */
        std::string rel_low = dfci::ci_lower(rel);
        std::string base_role =
            (rel_low == "editor/toybox.json") ? "toybox" :
            (ext == ".lua")                   ? "lua" :
            dfci::ci_is_decl_like_ext(ext)    ? "decl" :
                                                "reference";

        for (size_t li = 0; li < lines.size(); li++) {
            const std::string &ln = lines[li];
            std::string tr = dfci::ci_trim(ln);
            if (tr.empty() || dfci::ci_starts_with(tr, "//") ||
                (ext == ".lua" && dfci::ci_starts_with(tr, "--"))) {
                continue;
            }

            bool matched_line = false;
            /* Check quoted string literals on line */
            for (size_t i = 0; i < ln.size(); i++) {
                if (ln[i] == '"' || ln[i] == '\'') {
                    char qc = ln[i];
                    size_t j = i + 1;
                    while (j < ln.size()) {
                        if (ln[j] == '\\' && j + 1 < ln.size()) { j += 2; continue; }
                        if (ln[j] == qc) break;
                        j++;
                    }
                    if (j < ln.size()) {
                        std::string lit = dfci::ci_to_forward(ln.substr(i + 1, j - i - 1));
                        for (const std::string &al : target.match_aliases) {
                            if (_stricmp(lit.c_str(), al.c_str()) == 0) {
                                std::string role = base_role;
                                if ((target.kind == "socket_tag" && dfci::ci_starts_with_ci(tr, "tag ")) ||
                                    (target.kind == "anim_clip" && dfci::ci_starts_with_ci(tr, "anim "))) {
                                    role = "definition";
                                }
                                refs.push_back({
                                    rel, (int)(li + 1), (int)(i + 2), (int)(j + 1),
                                    role, tr.size() > 160 ? (tr.substr(0, 157) + "...") : tr
                                });
                                matched_line = true;
                                break;
                            }
                        }
                    }
                    i = j;
                }
            }

            /* Also check `.lang` `#str_*` key definitions and unquoted decl / `.map` tokens */
            if (!matched_line) {
                if (target.kind == "lang_string" && ext == ".lang" &&
                    dfci::ci_starts_with_ci(tr, target.symbol)) {
                    size_t p = ln.find('#');
                    if (p != std::string::npos) {
                        refs.push_back({
                            rel, (int)(li + 1), (int)(p + 1), (int)(p + 1 + target.symbol.size()),
                            "definition", tr
                        });
                    }
                } else if ((dfci::ci_is_decl_like_ext(ext) || ext == ".map") &&
                           _stricmp(rel.c_str(), target.decl_rel_path.c_str()) != 0) {
                    std::string ln_low = dfci::ci_lower(ln);
                    for (const std::string &al : target.match_aliases) {
                        std::string al_low = dfci::ci_lower(al);
                        size_t hp = ln_low.find(al_low);
                        if (hp != std::string::npos) {
                            bool lok = (hp == 0 || std::isspace((unsigned char)ln[hp - 1]));
                            size_t ae = hp + al_low.size();
                            bool rok = (ae >= ln.size() || std::isspace((unsigned char)ln[ae]) || ln[ae] == ';');
                            if (lok && rok) {
                                refs.push_back({
                                    rel, (int)(li + 1), (int)(hp + 1), (int)(ae + 1),
                                    base_role, tr
                                });
                                break;
                            }
                        }
                    }
                }
            }
        }
    }

    df_jbuf_t b;
    df_jbuf_init(&b);
    df_jbuf_raw(&b, "{\"ok\":true,\"symbol\":"); df_jbuf_str(&b, target.symbol.c_str());
    df_jbuf_raw(&b, ",\"symbolKind\":"); df_jbuf_str(&b, target.kind.c_str());
    df_jbuf_printf(&b, ",\"count\":%zu,\"references\":[", refs.size());
    for (size_t i = 0; i < refs.size(); i++) {
        const RefHit &r = refs[i];
        if (i) df_jbuf_raw(&b, ",");
        df_jbuf_raw(&b, "{\"relPath\":"); df_jbuf_str(&b, r.rel_path.c_str());
        df_jbuf_printf(&b, ",\"line\":%d,\"col\":%d,\"endCol\":%d,\"role\":", r.line, r.col, r.end_col);
        df_jbuf_str(&b, r.role.c_str());
        df_jbuf_raw(&b, ",\"preview\":"); df_jbuf_str(&b, r.preview.c_str());
        df_jbuf_raw(&b, "}");
    }
    df_jbuf_raw(&b, "]}");
    return b.p ? b.p : dfci::ci_strdup("{\"ok\":false}");
}

/* =========================================================================
 * 5. Public C API: Safe Workspace Symbol & Decl Slug Rename
 * ========================================================================= */

extern "C" char *df_code_intel_rename_symbol_json(df_code_intel_ctx_t *ctx,
                                                  const char *rel_path,
                                                  const char *buffer_text,
                                                  int line_1based,
                                                  int col_1based,
                                                  const char *new_name,
                                                  int preview_only)
{
    std::string active_rel = rel_path ? dfci::ci_to_forward(rel_path) : "";
    std::string active_buf = buffer_text ? buffer_text : "";
    std::string requested_new = new_name ? dfci::ci_trim(new_name) : "";

    auto err_json = [preview_only](const std::string &msg) -> char * {
        df_jbuf_t b;
        df_jbuf_init(&b);
        df_jbuf_raw(&b, "{\"ok\":false,\"previewOnly\":");
        df_jbuf_bool(&b, preview_only ? 1 : 0);
        df_jbuf_raw(&b, ",\"error\":");
        df_jbuf_str(&b, msg.c_str());
        df_jbuf_raw(&b, ",\"message\":");
        df_jbuf_str(&b, msg.c_str());
        df_jbuf_raw(&b, "}");
        return b.p;
    };

    if (requested_new.empty()) {
        return err_json("New symbol name must not be empty.");
    }
    for (char c : requested_new) {
        unsigned char uc = (unsigned char)c;
        if (uc <= 0x20 || uc > 0x7E || c == '"' || c == '\'' || c == '\\' || c == ':') {
            return err_json("New symbol name contains invalid characters.");
        }
    }
    if (requested_new.find("..") != std::string::npos) {
        return err_json("New symbol name must not contain '..' path traversal.");
    }

    std::string mod_dir;
    if (ctx) {
        std::shared_lock<std::shared_mutex> rlk(ctx->mu);
        mod_dir = ctx->mod_dir;
    }
    if (active_buf.empty() && !mod_dir.empty() && !active_rel.empty()) {
        dfci::ci_read_file_text(dfci::ci_path_join(mod_dir, active_rel), active_buf);
    }

    dfci::CursorSymbolTarget target = dfci::resolve_symbol_at_cursor(ctx, active_rel, active_buf,
                                                                     line_1based, col_1based);
    if (!target.ok || target.symbol.empty()) {
        return err_json("No renameable symbol or mod declaration at cursor.");
    }

    if (target.kind == "lua_symbol") {
        bool valid_lua = std::isalpha((unsigned char)requested_new[0]) || requested_new[0] == '_';
        for (char c : requested_new) {
            if (!(std::isalnum((unsigned char)c) || c == '_')) valid_lua = false;
        }
        static const char *const k_lua_kw[] = {
            "and", "break", "do", "else", "elseif", "end", "false", "for", "function",
            "goto", "if", "in", "local", "nil", "not", "or", "repeat", "return",
            "then", "true", "until", "while"
        };
        for (const char *kw : k_lua_kw) {
            if (requested_new == kw) valid_lua = false;
        }
        if (!valid_lua) {
            return err_json("Invalid Lua identifier '" + requested_new + "'.");
        }
    }

    /* Build (old_token -> new_token) mapping and optional path-jailed `.decl` file rename */
    std::vector<std::pair<std::string, std::string>> exact_quote_rewrites;
    std::string renamed_from;
    std::string renamed_to;
    std::string clean_new = requested_new;

    if (target.kind == "decl" && !target.decl_rel_path.empty()) {
        std::string old_rel = dfci::ci_to_forward(target.decl_rel_path);
        std::string old_ext = dfci::ci_file_ext_low(old_rel);
        if (dfci::ci_ends_with_ci(old_rel, ".md6.decl")) old_ext = ".md6.decl";

        std::string old_dir;
        size_t sl = old_rel.rfind('/');
        if (sl != std::string::npos) old_dir = old_rel.substr(0, sl + 1);

        /* Strip matching folder or extension if user typed full path */
        std::string new_slug = clean_new;
        if (!old_dir.empty() && dfci::ci_starts_with_ci(new_slug, old_dir)) {
            new_slug = new_slug.substr(old_dir.size());
        }
        if (!old_ext.empty() && dfci::ci_ends_with_ci(new_slug, old_ext)) {
            new_slug = new_slug.substr(0, new_slug.size() - old_ext.size());
        }
        if (new_slug.empty() || new_slug.front() == '/' || new_slug.back() == '/') {
            return err_json("Invalid renamed declaration slug.");
        }
        clean_new = new_slug;

        std::string cand_to = old_dir + new_slug + old_ext;
        if (!dfci::normalize_safe_mod_rel_path(cand_to, renamed_to)) {
            return err_json("Renamed declaration path escapes mod directory.");
        }
        renamed_from = old_rel;
        if (!mod_dir.empty() && _stricmp(renamed_from.c_str(), renamed_to.c_str()) != 0 &&
            df_cli_file_exists(dfci::ci_path_join(mod_dir, renamed_to).c_str())) {
            return err_json("Target file '" + renamed_to + "' already exists in mod.");
        }

        std::string old_no_ext = old_rel.substr(0, old_rel.size() - old_ext.size());
        std::string new_no_ext = renamed_to.substr(0, renamed_to.size() - old_ext.size());
        exact_quote_rewrites.push_back({ old_rel, renamed_to });
        exact_quote_rewrites.push_back({ old_no_ext, new_no_ext });
        if (!target.short_slug.empty()) {
            size_t nsl = new_no_ext.rfind('/');
            std::string new_short = (nsl == std::string::npos) ? new_no_ext : new_no_ext.substr(nsl + 1);
            exact_quote_rewrites.push_back({ target.short_slug, new_short });
        }
    } else {
        if (target.kind == "lang_string" && !dfci::ci_starts_with_ci(clean_new, "#str_")) {
            clean_new = "#str_" + clean_new;
        }
        exact_quote_rewrites.push_back({ target.symbol, clean_new });
    }

    if (_stricmp(target.symbol.c_str(), clean_new.c_str()) == 0 &&
        (renamed_from.empty() || renamed_from == renamed_to)) {
        df_jbuf_t nb;
        df_jbuf_init(&nb);
        df_jbuf_raw(&nb, "{\"ok\":true,\"oldName\":"); df_jbuf_str(&nb, target.symbol.c_str());
        df_jbuf_raw(&nb, ",\"newName\":"); df_jbuf_str(&nb, clean_new.c_str());
        df_jbuf_raw(&nb, ",\"previewOnly\":"); df_jbuf_bool(&nb, preview_only ? 1 : 0);
        df_jbuf_raw(&nb, ",\"fileCount\":0,\"editCount\":0,\"activeBufferText\":");
        df_jbuf_str(&nb, active_buf.c_str());
        df_jbuf_raw(&nb, ",\"renamedFileFrom\":\"\",\"renamedFileTo\":\"\",\"files\":[],\"message\":\"Unchanged.\"}");
        return nb.p;
    }

    auto rewrite_text_for_file = [&](const std::string &frel, const std::string &src, int &out_edits) -> std::string {
        out_edits = 0;
        std::string ext = dfci::ci_file_ext_low(frel);
        bool crlf = (src.find("\r\n") != std::string::npos);
        bool trailing_nl = (!src.empty() && src.back() == '\n');
        std::vector<std::string> lines;
        dfci::split_lines_keep_text(src, lines);
        if (trailing_nl && !lines.empty() && lines.back().empty()) lines.pop_back();

        auto is_w = [](char c) { return std::isalnum((unsigned char)c) || c == '_'; };

        for (std::string &ln : lines) {
            if (target.kind == "lua_symbol") {
                if (ext != ".lua") continue;
                /* Replace whole-word occurrences outside strings and `--` comments */
                std::string out_ln;
                out_ln.reserve(ln.size() + 16);
                bool q = false;
                char qc = '"';
                for (size_t i = 0; i < ln.size(); i++) {
                    char c = ln[i];
                    if (q) {
                        out_ln.push_back(c);
                        if (c == '\\' && i + 1 < ln.size()) out_ln.push_back(ln[++i]);
                        else if (c == qc) q = false;
                        continue;
                    }
                    if (c == '-' && i + 1 < ln.size() && ln[i + 1] == '-') {
                        out_ln.append(ln, i, ln.size() - i);
                        break;
                    }
                    if (c == '"' || c == '\'') {
                        q = true; qc = c;
                        out_ln.push_back(c);
                        continue;
                    }
                    if (is_w(c)) {
                        size_t j = i;
                        while (j < ln.size() && is_w(ln[j])) j++;
                        std::string w = ln.substr(i, j - i);
                        if (w == target.symbol) {
                            out_ln += clean_new;
                            out_edits++;
                        } else {
                            out_ln += w;
                        }
                        i = j - 1;
                        continue;
                    }
                    out_ln.push_back(c);
                }
                ln = std::move(out_ln);
            } else {
                /* Rewrite matching quoted string literals (+ `.lang` key headers / unquoted socket tags) */
                std::string tr = dfci::ci_trim(ln);
                if (dfci::ci_starts_with(tr, "//") || (ext == ".lua" && dfci::ci_starts_with(tr, "--"))) continue;

                std::string out_ln;
                out_ln.reserve(ln.size() + 16);
                bool replaced_on_line = false;
                for (size_t i = 0; i < ln.size(); i++) {
                    if (ln[i] == '"' || ln[i] == '\'') {
                        char qc = ln[i];
                        size_t j = i + 1;
                        while (j < ln.size()) {
                            if (ln[j] == '\\' && j + 1 < ln.size()) { j += 2; continue; }
                            if (ln[j] == qc) break;
                            j++;
                        }
                        if (j < ln.size()) {
                            std::string lit = dfci::ci_to_forward(ln.substr(i + 1, j - i - 1));
                            bool hit = false;
                            for (const auto &pr : exact_quote_rewrites) {
                                if (_stricmp(lit.c_str(), pr.first.c_str()) == 0) {
                                    out_ln.push_back(qc);
                                    out_ln += pr.second;
                                    out_ln.push_back(qc);
                                    out_edits++;
                                    replaced_on_line = true;
                                    hit = true;
                                    break;
                                }
                            }
                            if (!hit) out_ln.append(ln, i, j - i + 1);
                            i = j;
                            continue;
                        }
                    }
                    out_ln.push_back(ln[i]);
                }
                ln = std::move(out_ln);

                if (!replaced_on_line && target.kind == "lang_string" && ext == ".lang") {
                    size_t hp = ln.find(target.symbol);
                    if (hp != std::string::npos) {
                        ln.replace(hp, target.symbol.size(), clean_new);
                        out_edits++;
                    }
                } else if (!replaced_on_line && target.kind == "socket_tag" && dfci::ci_is_decl_like_ext(ext)) {
                    size_t hp = ln.find(target.symbol);
                    if (hp != std::string::npos && hp > 0 && std::isspace((unsigned char)ln[hp - 1]) &&
                        (hp + target.symbol.size() >= ln.size() ||
                         std::isspace((unsigned char)ln[hp + target.symbol.size()]))) {
                        ln.replace(hp, target.symbol.size(), clean_new);
                        out_edits++;
                    }
                }
            }
        }

        if (out_edits == 0) return src;
        std::string eol = crlf ? "\r\n" : "\n";
        std::string joined;
        joined.reserve(src.size() + 32);
        for (size_t li = 0; li < lines.size(); li++) {
            if (li) joined += eol;
            joined += lines[li];
        }
        if (trailing_nl) joined += eol;
        return joined;
    };

    struct FileEditSummary {
        std::string rel_path;
        int edit_count = 0;
        std::string new_content;
    };
    std::vector<FileEditSummary> changed_files;
    int total_edits = 0;
    std::string new_active_buf = active_buf;

    /* Always evaluate `active_buf` first */
    if (!active_rel.empty() && !active_buf.empty()) {
        int a_edits = 0;
        new_active_buf = rewrite_text_for_file(active_rel, active_buf, a_edits);
        if (a_edits > 0) {
            std::string dst_rel = (!renamed_from.empty() && _stricmp(active_rel.c_str(), renamed_from.c_str()) == 0)
                                      ? renamed_to
                                      : active_rel;
            changed_files.push_back({ dst_rel, a_edits, new_active_buf });
            total_edits += a_edits;
        }
    }

    /* Scan workspace `.decl`, `.lua`, `editor/toybox.json`, `mod.json`, `.lang`, `.md6rig`, `.map` files */
    if (!mod_dir.empty() && df_cli_dir_exists(mod_dir.c_str())) {
        std::vector<std::string> mod_files;
        dfci::collect_editable_mod_files_rec(mod_dir, mod_dir, std::string(), 0, mod_files);
        std::sort(mod_files.begin(), mod_files.end());

        for (const std::string &rel : mod_files) {
            if (dfci::ci_starts_with_ci(rel, ".studio/")) continue;
            if (!active_rel.empty() && _stricmp(rel.c_str(), active_rel.c_str()) == 0) continue;

            std::string ext = dfci::ci_file_ext_low(rel);
            if (!dfci::ci_is_decl_like_ext(ext) && ext != ".lua" && ext != ".json" &&
                ext != ".md6rig" && ext != ".lang" && ext != ".map") {
                continue;
            }
            /* Local Lua symbol rename stays file-local unless symbol is exported or global */
            if (target.kind == "lua_symbol") {
                bool is_local_only = (active_buf.find("local function " + target.symbol) != std::string::npos ||
                                      active_buf.find("local " + target.symbol) != std::string::npos);
                if (is_local_only) continue;
            }

            std::string ftxt;
            if (!dfci::ci_read_file_text(dfci::ci_path_join(mod_dir, rel), ftxt)) continue;
            int fedits = 0;
            std::string updated = rewrite_text_for_file(rel, ftxt, fedits);
            if (fedits > 0) {
                std::string dst_rel = (!renamed_from.empty() && _stricmp(rel.c_str(), renamed_from.c_str()) == 0)
                                          ? renamed_to
                                          : rel;
                changed_files.push_back({ dst_rel, fedits, std::move(updated) });
                total_edits += fedits;
            }
        }
    }

    /* Include renamed `.decl` file in file count even if its body had 0 internal self-references */
    bool has_file_move = (!renamed_from.empty() && !renamed_to.empty() &&
                          _stricmp(renamed_from.c_str(), renamed_to.c_str()) != 0);
    if (has_file_move) {
        bool already_listed = false;
        for (const auto &cf : changed_files) {
            if (_stricmp(cf.rel_path.c_str(), renamed_to.c_str()) == 0) { already_listed = true; break; }
        }
        if (!already_listed) {
            std::string body = (_stricmp(active_rel.c_str(), renamed_from.c_str()) == 0) ? new_active_buf : "";
            if (body.empty() && !mod_dir.empty()) {
                dfci::ci_read_file_text(dfci::ci_path_join(mod_dir, renamed_from), body);
            }
            changed_files.insert(changed_files.begin(), { renamed_to, 1, body });
            total_edits += 1;
        }
    }

    /* Apply writes & file move transactionally via df_undo_record_write when preview_only == 0 */
    if (!preview_only && !mod_dir.empty() && df_cli_dir_exists(mod_dir.c_str())) {
        for (const auto &cf : changed_files) {
            std::string rel_win = dfci::ci_to_backslash(cf.rel_path);
            std::string abs_dst = dfci::ci_path_join(mod_dir, cf.rel_path);
            df_cli_ensure_parent_dir(abs_dst.c_str());

            df_diag_list_t udl;
            df_diag_list_init(&udl);
            df_undo_record_write(mod_dir.c_str(), rel_win.c_str(),
                                 reinterpret_cast<const unsigned char *>(cf.new_content.data()),
                                 cf.new_content.size(), "codeintel-rename", &udl);
            df_diag_list_free(&udl);

            df_cli_write_bytes(abs_dst.c_str(),
                               reinterpret_cast<const unsigned char *>(cf.new_content.data()),
                               cf.new_content.size());
        }

        if (has_file_move) {
            std::string abs_old = dfci::ci_path_join(mod_dir, renamed_from);
            if (df_cli_file_exists(abs_old.c_str())) {
                std::string old_win = dfci::ci_to_backslash(renamed_from);
                df_diag_list_t udl;
                df_diag_list_init(&udl);
                df_undo_record_write(mod_dir.c_str(), old_win.c_str(),
                                     reinterpret_cast<const unsigned char *>(""), 0,
                                     "codeintel-rename-delete-old", &udl);
                df_diag_list_free(&udl);
                DeleteFileA(abs_old.c_str());
            }
        }

        if (ctx) df_code_intel_notify_file_changed(ctx, nullptr);
    }

    char msg_buf[256];
    std::snprintf(msg_buf, sizeof(msg_buf), "%s '%s' -> '%s' (%d edits across %zu files).",
                  preview_only ? "Preview rename" : "Renamed",
                  target.symbol.c_str(), clean_new.c_str(), total_edits, changed_files.size());

    df_jbuf_t b;
    df_jbuf_init(&b);
    df_jbuf_raw(&b, "{\"ok\":true,\"oldName\":"); df_jbuf_str(&b, target.symbol.c_str());
    df_jbuf_raw(&b, ",\"newName\":"); df_jbuf_str(&b, clean_new.c_str());
    df_jbuf_raw(&b, ",\"previewOnly\":"); df_jbuf_bool(&b, preview_only ? 1 : 0);
    df_jbuf_printf(&b, ",\"fileCount\":%zu,\"editCount\":%d,\"activeBufferText\":",
                   changed_files.size(), total_edits);
    df_jbuf_str(&b, new_active_buf.c_str());
    df_jbuf_raw(&b, ",\"renamedFileFrom\":"); df_jbuf_str(&b, has_file_move ? renamed_from.c_str() : "");
    df_jbuf_raw(&b, ",\"renamedFileTo\":"); df_jbuf_str(&b, has_file_move ? renamed_to.c_str() : "");
    df_jbuf_raw(&b, ",\"files\":[");
    for (size_t i = 0; i < changed_files.size(); i++) {
        if (i) df_jbuf_raw(&b, ",");
        df_jbuf_raw(&b, "{\"relPath\":"); df_jbuf_str(&b, changed_files[i].rel_path.c_str());
        df_jbuf_printf(&b, ",\"editCount\":%d}", changed_files[i].edit_count);
    }
    df_jbuf_raw(&b, "],\"message\":"); df_jbuf_str(&b, msg_buf);
    df_jbuf_raw(&b, "}");
    return b.p ? b.p : dfci::ci_strdup("{\"ok\":false}");
}

/* =========================================================================
 * 6. Public C API: Comment-Preserving Deterministic Document Formatter
 * ========================================================================= */

extern "C" char *df_code_intel_format_document_json(df_code_intel_ctx_t *ctx,
                                                    const char *rel_path,
                                                    const char *buffer_text)
{
    (void)ctx;
    std::string rel = rel_path ? dfci::ci_to_forward(rel_path) : "untitled.decl";
    std::string ext = dfci::ci_file_ext_low(rel);
    std::string src = buffer_text ? buffer_text : "";
    bool crlf = (src.find("\r\n") != std::string::npos);

    std::string formatted;
    if (ext == ".json" || ext == ".md6rig") {
        char err[256] = {0};
        df_jval_t *root = df_json_parse(src.c_str(), src.size(), err, sizeof(err));
        if (!root) {
            df_jbuf_t eb;
            df_jbuf_init(&eb);
            df_jbuf_raw(&eb, "{\"ok\":false,\"changed\":false,\"error\":");
            df_jbuf_str(&eb, err[0] ? err : "Invalid JSON syntax.");
            df_jbuf_raw(&eb, ",\"formattedText\":");
            df_jbuf_str(&eb, src.c_str());
            df_jbuf_raw(&eb, "}");
            return eb.p;
        }
        df_jbuf_t pj;
        df_jbuf_init(&pj);
        dfci::serialize_jval_2space(root, &pj, 0);
        df_jbuf_raw(&pj, "\n");
        df_json_free(root);
        formatted = pj.p ? pj.p : src;
        df_jbuf_free(&pj);
    } else if (ext == ".lua") {
        formatted = dfci::format_lua_deterministic(src);
    } else if (dfci::ci_is_decl_like_ext(ext) || ext == ".vmtr" || ext.empty()) {
        formatted = dfci::format_decl_deterministic(src);
    } else {
        /* Generic whitespace cleanup: trim trailing horizontal whitespace per line */
        std::vector<std::string> lines;
        dfci::split_lines_keep_text(src, lines);
        while (!lines.empty() && lines.back().empty()) lines.pop_back();
        for (std::string &l : lines) {
            while (!l.empty() && (l.back() == ' ' || l.back() == '\t')) l.pop_back();
            formatted += l;
            formatted.push_back('\n');
        }
    }

    if (crlf) {
        std::string with_crlf;
        with_crlf.reserve(formatted.size() + 64);
        for (size_t i = 0; i < formatted.size(); i++) {
            if (formatted[i] == '\n' && (i == 0 || formatted[i - 1] != '\r')) {
                with_crlf += "\r\n";
            } else {
                with_crlf.push_back(formatted[i]);
            }
        }
        formatted = std::move(with_crlf);
    }

    bool changed = (formatted != src);
    df_jbuf_t b;
    df_jbuf_init(&b);
    df_jbuf_raw(&b, "{\"ok\":true,\"changed\":"); df_jbuf_bool(&b, changed ? 1 : 0);
    df_jbuf_raw(&b, ",\"formattedText\":"); df_jbuf_str(&b, formatted.c_str());
    df_jbuf_raw(&b, "}");
    return b.p ? b.p : dfci::ci_strdup("{\"ok\":false}");
}
