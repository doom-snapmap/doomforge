/* code_intel_nav.cpp -- Ctrl+Click / F12 definition & bidirectional visual-node
 * resolver (`mod_file`, `stock_asset`, `lua_symbol`, `visual_node`), `.md6.decl` /
 * `.bmd6skl` / `.bmd6model` rig symbol extractor, and < 8 ms Tier-A in-memory fast
 * structural, 263-decl schema, enum, list-count, anim-frame, and Lua co-op realm
 * linter + atomic quick-fix engine.
 * Pure 7-bit ASCII.
 */
#define WIN32_LEAN_AND_MEAN
#define NOMINMAX
#include <windows.h>

#include "code_intel_internal.h"

extern "C" {
#include "lua.h"
#include "lauxlib.h"
#include "modauthor.h"
#include "modlook.h"
#include "sdk.h"
}

#include <algorithm>
#include <cctype>
#include <cmath>
#include <cstdio>
#include <cstdlib>
#include <cstring>

namespace dfci {

/* =========================================================================
 * .md6 Rig Symbol Extractor (.md6.decl, .bmd6skl, .bmd6model -- Mod or Stock)
 * ========================================================================= */

static bool load_mod_or_stock_bytes_unlocked(const df_code_intel_ctx_t *ctx,
                                             const std::string &logical_or_rel,
                                             const std::vector<std::string> &prefixes,
                                             const std::vector<std::string> &exts,
                                             std::vector<uint8_t> &out_bytes,
                                             std::string &out_resolved_path)
{
    out_bytes.clear();
    out_resolved_path.clear();
    if (logical_or_rel.empty()) return false;

    std::string clean = ci_to_forward(logical_or_rel);
    while (!clean.empty() && clean.front() == '/') clean.erase(0, 1);

    std::vector<std::string> candidates;
    candidates.push_back(clean);
    for (const std::string &ext : exts) {
        if (!ci_ends_with_ci(clean, ext)) candidates.push_back(clean + ext);
    }
    std::string stem_no_ext = ci_strip_ext(clean);
    for (const std::string &ext : exts) {
        candidates.push_back(stem_no_ext + ext);
    }
    for (const std::string &pfx : prefixes) {
        if (!ci_starts_with_ci(clean, pfx)) {
            candidates.push_back(pfx + clean);
            for (const std::string &ext : exts) {
                if (!ci_ends_with_ci(clean, ext)) candidates.push_back(pfx + clean + ext);
                candidates.push_back(pfx + stem_no_ext + ext);
            }
        }
    }

    /* 1. Probe mod_dir first */
    if (ctx && !ctx->mod_dir.empty()) {
        for (const std::string &cand : candidates) {
            std::string clow = ci_lower(cand);
            auto it = ctx->mod_file_by_low.find(clow);
            std::string rel_hit = (it != ctx->mod_file_by_low.end()) ? it->second : cand;
            std::string abs_p = ci_path_join(ctx->mod_dir, rel_hit);
            if (df_cli_file_exists(abs_p.c_str()) && ci_read_file_bytes(abs_p, out_bytes)) {
                out_resolved_path = ci_to_forward(rel_hit);
                return true;
            }
        }
    }

    /* 2. Probe DOOM 2016 stock archives if warm */
    if (ctx && ctx->core && ctx->core->initialized && ctx->core->has_doom_install) {
        for (const std::string &cand : candidates) {
            unsigned char *sbytes = nullptr;
            size_t slen = 0;
            if (df_core_stock_read(ctx->core, cand.c_str(), &sbytes, &slen) && sbytes) {
                out_bytes.assign(sbytes, sbytes + slen);
                std::free(sbytes);
                out_resolved_path = cand;
                return true;
            }
        }
    }
    return false;
}

static void parse_md6_decl_text(const std::string &txt,
                                const df_code_intel_ctx_t *ctx,
                                RigSymbolSet &out_set)
{
    int depth = 0;
    int tag_depth = -1;
    std::string cur_tag;
    int cur_tag_line = 1;

    int anim_depth = -1;
    std::string cur_anim_alias;
    std::string cur_anim_path;

    size_t p = 0;
    int line_no = 1;
    while (p <= txt.size()) {
        size_t e = txt.find('\n', p);
        std::string raw_ln = txt.substr(p, e == std::string::npos ? std::string::npos : e - p);
        size_t cmt = raw_ln.find("//");
        if (cmt != std::string::npos) raw_ln.erase(cmt);
        std::string s = ci_trim(raw_ln);

        int opens = 0, closes = 0;
        bool in_q = false;
        for (char c : s) {
            if (c == '"') in_q = !in_q;
            else if (!in_q && c == '{') opens++;
            else if (!in_q && c == '}') closes++;
        }

        auto first_quoted = [](const std::string &str, size_t from, size_t *after_q = nullptr) -> std::string {
            size_t q1 = str.find('"', from);
            size_t q2 = (q1 != std::string::npos) ? str.find('"', q1 + 1) : std::string::npos;
            if (q1 != std::string::npos && q2 != std::string::npos) {
                if (after_q) *after_q = q2 + 1;
                return str.substr(q1 + 1, q2 - q1 - 1);
            }
            return std::string();
        };

        if (!s.empty()) {
            if (out_set.mesh_path.empty() && ci_starts_with_ci(s, "mesh") &&
                s.size() > 4 && (std::isspace((unsigned char)s[4]) || s[4] == '=' || s[4] == '"')) {
                out_set.mesh_path = ci_to_forward(first_quoted(s, 4));
            } else if (out_set.skel_path.empty() && ci_starts_with_ci(s, "skeleton") &&
                       s.size() > 8 && (std::isspace((unsigned char)s[8]) || s[8] == '=' || s[8] == '"')) {
                out_set.skel_path = ci_to_forward(first_quoted(s, 8));
            } else if (ci_starts_with_ci(s, "tag") && s.size() > 3 &&
                       (std::isspace((unsigned char)s[3]) || s[3] == '"') && opens > closes) {
                std::string tname = first_quoted(s, 3);
                if (!tname.empty()) {
                    cur_tag = tname;
                    cur_tag_line = line_no;
                    tag_depth = depth + 1;
                }
            } else if (tag_depth > 0 && ci_starts_with_ci(s, "parent") && s.size() > 6 &&
                       (std::isspace((unsigned char)s[6]) || s[6] == '=' || s[6] == '"')) {
                std::string pj = first_quoted(s, 6);
                if (!cur_tag.empty()) {
                    out_set.tags.push_back({ cur_tag, pj, cur_tag_line });
                    cur_tag.clear();
                }
            } else if (ci_starts_with_ci(s, "anim") && s.size() > 4 &&
                       (std::isspace((unsigned char)s[4]) || s[4] == '"') && !ci_starts_with_ci(s, "animaliases") &&
                       !ci_starts_with_ci(s, "animfile") && !ci_starts_with_ci(s, "animweb")) {
                size_t after1 = 4;
                std::string q1 = first_quoted(s, 4, &after1);
                std::string q2 = first_quoted(s, after1);
                if (!q1.empty() && !q2.empty()) {
                    RigClipInfo cl;
                    cl.alias = q1;
                    cl.path = ci_to_forward(q2);
                    if (ctx) {
                        std::string k = ci_lower(ci_strip_ext(cl.path));
                        auto fit = ctx->anim_frames_by_key.find(k);
                        if (fit != ctx->anim_frames_by_key.end()) cl.num_frames = fit->second;
                    }
                    out_set.clips.push_back(std::move(cl));
                } else if (!q1.empty() && opens > closes) {
                    cur_anim_alias = q1;
                    cur_anim_path.clear();
                    anim_depth = depth + 1;
                }
            } else if (anim_depth > 0 && ci_starts_with_ci(s, "animFile") && s.size() > 8) {
                cur_anim_path = ci_to_forward(first_quoted(s, 8));
            } else if (out_set.mesh_path.empty()) {
                /* If caller passed an entity `.decl` referencing `model "meshes/..."`, follow it */
                for (const char *mk : { "model", "handsModelMD6", "thirdPersonMD6" }) {
                    size_t kl = std::strlen(mk);
                    if (ci_starts_with_ci(s, mk) && s.size() > kl &&
                        (std::isspace((unsigned char)s[kl]) || s[kl] == '=' || s[kl] == '"')) {
                        std::string mref = ci_to_forward(first_quoted(s, kl));
                        if (!mref.empty()) {
                            out_set.rig_path = mref;
                            break;
                        }
                    }
                }
            }
        }

        depth += opens - closes;
        if (tag_depth > 0 && depth < tag_depth) {
            if (!cur_tag.empty()) {
                out_set.tags.push_back({ cur_tag, "", cur_tag_line });
                cur_tag.clear();
            }
            tag_depth = -1;
        }
        if (anim_depth > 0 && depth < anim_depth) {
            if (!cur_anim_alias.empty()) {
                RigClipInfo cl;
                cl.alias = cur_anim_alias;
                cl.path = cur_anim_path.empty() ? cur_anim_alias : cur_anim_path;
                if (ctx) {
                    std::string k = ci_lower(ci_strip_ext(cl.path));
                    auto fit = ctx->anim_frames_by_key.find(k);
                    if (fit != ctx->anim_frames_by_key.end()) cl.num_frames = fit->second;
                }
                out_set.clips.push_back(std::move(cl));
                cur_anim_alias.clear();
                cur_anim_path.clear();
            }
            anim_depth = -1;
        }

        if (e == std::string::npos) break;
        p = e + 1;
        line_no++;
    }
}

bool ci_extract_rig_symbols(df_code_intel_ctx_t *ctx,
                            const std::string &rig_or_decl_rel_path,
                            RigSymbolSet &out_set)
{
    out_set = RigSymbolSet();
    std::string target = ci_trim(ci_to_forward(rig_or_decl_rel_path));
    if (target.empty()) return false;
    std::string key_low = ci_lower(target);

    if (ctx) {
        std::shared_lock<std::shared_mutex> rlk(ctx->mu);
        auto it = ctx->rig_cache.find(key_low);
        if (it != ctx->rig_cache.end()) {
            out_set = it->second;
            return out_set.ok;
        }
    }

    RigSymbolSet res;
    res.rig_path = target;

    std::shared_lock<std::shared_mutex> rlk;
    if (ctx) rlk = std::shared_lock<std::shared_mutex>(ctx->mu);

    auto load_decl_and_follow = [&](const std::string &decl_cand) {
        std::vector<uint8_t> dbytes;
        std::string resolved;
        if (load_mod_or_stock_bytes_unlocked(ctx, decl_cand,
                                             { "", "meshes/", "decls/md6def/", "generated/decls/md6def/", "entities/" },
                                             { ".md6.decl", ".md6def", ".decl" }, dbytes, resolved)) {
            std::string prev_rig = res.rig_path;
            res.rig_path = resolved;
            std::string txt(reinterpret_cast<const char *>(dbytes.data()), dbytes.size());
            parse_md6_decl_text(txt, ctx, res);
            /* If it was an entity `.decl` hopping to an `.md6` rig path, follow once */
            if (res.mesh_path.empty() && res.skel_path.empty() &&
                res.tags.empty() && res.rig_path != resolved && !res.rig_path.empty()) {
                std::string hop = res.rig_path;
                if (load_mod_or_stock_bytes_unlocked(ctx, hop,
                                                     { "", "meshes/", "decls/md6def/", "generated/decls/md6def/" },
                                                     { ".md6.decl", ".md6def", ".decl" }, dbytes, resolved)) {
                    res.rig_path = resolved;
                    std::string txt2(reinterpret_cast<const char *>(dbytes.data()), dbytes.size());
                    parse_md6_decl_text(txt2, ctx, res);
                }
            }
        }
    };

    if (ci_ends_with_ci(target, ".bmd6skl")) {
        res.skel_path = target;
    } else if (ci_ends_with_ci(target, ".bmd6model")) {
        res.mesh_path = target;
    } else {
        load_decl_and_follow(target);
        if (res.mesh_path.empty()) res.mesh_path = ci_strip_ext(target) + ".bmd6model";
    }

    /* Parse .bmd6model for submeshes and embedded skeleton_name */
    if (!res.mesh_path.empty()) {
        std::vector<uint8_t> mbytes;
        std::string mres;
        if (load_mod_or_stock_bytes_unlocked(ctx, res.mesh_path,
                                             { "", "meshes/", "generated/model/md6/" },
                                             { ".bmd6model" }, mbytes, mres)) {
            res.mesh_path = mres;
            df_md6mesh_parsed_t parsed_mesh;
            std::memset(&parsed_mesh, 0, sizeof(parsed_mesh));
            df_diag_list_t quiet;
            df_diag_list_init(&quiet);
            if (df_md6mesh_parse(mbytes.data(), mbytes.size(), &parsed_mesh, &quiet)) {
                if (res.skel_path.empty() && parsed_mesh.skeleton_name[0]) {
                    res.skel_path = ci_to_forward(parsed_mesh.skeleton_name);
                }
                for (uint32_t i = 0; i < parsed_mesh.mesh_count; i++) {
                    RigSubmeshInfo sm;
                    sm.name = parsed_mesh.meshes[i].name;
                    sm.material = parsed_mesh.meshes[i].material;
                    sm.verts = parsed_mesh.meshes[i].num_verts;
                    sm.tris = parsed_mesh.meshes[i].num_tris;
                    res.submeshes.push_back(std::move(sm));
                }
                df_md6mesh_free(&parsed_mesh);
            }
            df_diag_list_free(&quiet);
        }
    }

    if (res.skel_path.empty()) {
        std::string stem = ci_strip_ext(target);
        if (ci_ends_with_ci(stem, ".md6")) stem = stem.substr(0, stem.size() - 4);
        res.skel_path = stem + ".bmd6skl";
    }

    /* Parse .bmd6skl for exact joint names, indices, and parent hierarchy */
    if (!res.skel_path.empty()) {
        std::vector<uint8_t> sbytes;
        std::string sres;
        if (load_mod_or_stock_bytes_unlocked(ctx, res.skel_path,
                                             { "", "meshes/", "generated/skeleton/md6/" },
                                             { ".bmd6skl" }, sbytes, sres)) {
            res.skel_path = sres;
            df_md6skl_parsed_t parsed_skl;
            std::memset(&parsed_skl, 0, sizeof(parsed_skl));
            df_diag_list_t quiet;
            df_diag_list_init(&quiet);
            if (df_md6skl_parse(sbytes.data(), sbytes.size(), &parsed_skl, &quiet)) {
                res.crc = parsed_skl.crc;
                res.joints.reserve(parsed_skl.num_joints);
                for (uint16_t j = 0; j < parsed_skl.num_joints; j++) {
                    RigJointInfo ji;
                    ji.name = parsed_skl.joints[j].name;
                    ji.index = (int)j;
                    ji.parent = (int)parsed_skl.joints[j].parent;
                    if (ji.parent >= 0 && ji.parent < (int)parsed_skl.num_joints) {
                        ji.parent_name = parsed_skl.joints[ji.parent].name;
                    }
                    res.joints.push_back(std::move(ji));
                }
                df_md6skl_free(&parsed_skl);
            }
            df_diag_list_free(&quiet);
        }
    }

    /* Fallback to .md6rig JSON sidecar when .bmd6skl binary is not yet cooked */
    if (res.joints.empty()) {
        std::string rig_stem = ci_strip_ext(target);
        if (ci_ends_with_ci(rig_stem, ".md6")) rig_stem = rig_stem.substr(0, rig_stem.size() - 4);
        std::vector<uint8_t> rbytes;
        std::string rres;
        if (load_mod_or_stock_bytes_unlocked(ctx, rig_stem,
                                             { "", "meshes/" },
                                             { ".md6rig" }, rbytes, rres) && !rbytes.empty()) {
            char jerr[256] = {0};
            df_jval_t *jroot = df_json_parse(reinterpret_cast<const char *>(rbytes.data()), rbytes.size(), jerr, sizeof(jerr));
            if (jroot) {
                const df_jval_t *jarr = df_json_get(jroot, "joints");
                if (jarr && jarr->type == DF_JSON_ARRAY) {
                    for (size_t ji = 0; ji < jarr->count; ji++) {
                        const df_jval_t *jel = jarr->items[ji];
                        if (!jel) continue;
                        RigJointInfo info;
                        info.index = (int)ji;
                        if (jel->type == DF_JSON_STRING && jel->sval) {
                            info.name = jel->sval;
                        } else if (jel->type == DF_JSON_OBJECT) {
                            const char *nm = df_json_str(jel, "name", "");
                            if (!nm[0]) nm = df_json_str(jel, "joint", "");
                            info.name = nm;
                            info.parent_name = df_json_str(jel, "parent", "");
                            info.parent = (int)df_json_i64(jel, "parentIndex", -1);
                        }
                        if (!info.name.empty()) res.joints.push_back(std::move(info));
                    }
                }
                df_json_free(jroot);
            }
        }
    }

    /* Enrich clip numFrames if .bmd6anim exists on disk and wasn't pre-indexed */
    for (auto &cl : res.clips) {
        if (cl.num_frames <= 0 && !cl.path.empty()) {
            std::vector<uint8_t> abytes;
            std::string ares;
            if (load_mod_or_stock_bytes_unlocked(ctx, cl.path,
                                                 { "", "animations/", "meshes/", "generated/anim/md6/" },
                                                 { ".bmd6anim" }, abytes, ares)) {
                df_md6anim_info_t ainfo;
                std::memset(&ainfo, 0, sizeof(ainfo));
                df_diag_list_t quiet;
                df_diag_list_init(&quiet);
                if (df_md6anim_inspect(abytes.data(), abytes.size(), &ainfo, &quiet)) {
                    cl.num_frames = (int)ainfo.num_frames;
                    cl.fps = ainfo.frame_rate > 0 ? (int)ainfo.frame_rate : 30;
                }
                df_diag_list_free(&quiet);
            }
        }
    }

    res.ok = !res.joints.empty() || !res.tags.empty() || !res.submeshes.empty() || !res.clips.empty();
    if (rlk.owns_lock()) rlk.unlock();

    if (ctx && res.ok) {
        std::unique_lock<std::shared_mutex> wlk(ctx->mu);
        ctx->rig_cache[key_low] = res;
    }
    out_set = std::move(res);
    return out_set.ok;
}

/* =========================================================================
 * Tier-A (< 8 ms) In-Memory Fast Linter & Quick-Fix Builder
 * ========================================================================= */

static bool parse_item_subscript_idx(const std::string &key_tok, int &out_idx)
{
    out_idx = -1;
    if (!ci_starts_with_ci(key_tok, "item[")) return false;
    size_t rb = key_tok.find(']', 5);
    if (rb == std::string::npos || rb == 5 || rb + 1 != key_tok.size()) return false;
    for (size_t i = 5; i < rb; i++) {
        if (!std::isdigit((unsigned char)key_tok[i])) return false;
    }
    long v = std::strtol(key_tok.c_str() + 5, nullptr, 10);
    if (v < 0 || v > 65535) return false;
    out_idx = (int)v;
    return true;
}

static std::string format_slot_index_list(const std::vector<int> &slots)
{
    if (slots.empty()) return "item[?]";
    if (slots.size() == 1) return "item[" + std::to_string(slots[0]) + "]";
    bool contiguous = true;
    for (size_t i = 1; i < slots.size(); i++) {
        if (slots[i] != slots[i - 1] + 1) {
            contiguous = false;
            break;
        }
    }
    if (contiguous) {
        return "item[" + std::to_string(slots.front()) + ".." + std::to_string(slots.back()) + "]";
    }
    std::string out = "item[";
    size_t cap = std::min<size_t>(slots.size(), 6);
    for (size_t i = 0; i < cap; i++) {
        if (i) out += ", ";
        out += std::to_string(slots[i]);
    }
    if (slots.size() > cap) out += ", ...";
    out += "]";
    return out;
}

static bool parse_strict_finite_double(const std::string &tok, double &out_val)
{
    std::string s = ci_trim(tok);
    if (s.empty()) return false;
    for (char c : s) {
        if (std::isspace((unsigned char)c)) return false;
    }
    char *ep = nullptr;
    double v = std::strtod(s.c_str(), &ep);
    if (!ep || *ep != '\0' || !std::isfinite(v)) return false;
    out_val = v;
    return true;
}

/* Validates DOOM 2016 idDeclRenderParm::ParseVectorValue (FUN_141756f30):
 * accepts either a single finite scalar (broadcast to 4 lanes) OR
 * `{ a }`, `{ a, b }`, `{ a, b, c }`, `{ a, b, c, d }` with 1..4 comma-separated finite numbers. */
static bool validate_renderparm_vec4_value(const std::string &raw_val,
                                           const std::string &def_val,
                                           std::string &out_reason,
                                           std::string &out_fixed)
{
    out_reason.clear();
    std::string fallback = (!def_val.empty() && def_val.front() == '{') ? def_val : "{ 0, 0, 0, 0 }";
    out_fixed = fallback;

    std::string t = ci_trim(raw_val);
    if (t.empty()) {
        out_reason = "empty Vec4 value; expected '{ x, y, z, w }' or a scalar number";
        out_fixed = "{ 0, 0, 0, 0 }";
        return false;
    }

    double scalar_v = 0.0;
    if (t.find('{') == std::string::npos && t.find('}') == std::string::npos &&
        t.find(',') == std::string::npos && parse_strict_finite_double(t, scalar_v)) {
        return true;
    }

    auto build_recovery_fix = [&]() {
        /* Try recovering 1..4 clean numeric tokens to wrap as `{ a, b, c, d }` */
        std::vector<std::string> nums;
        size_t i = 0;
        bool all_numeric = true;
        while (i < t.size()) {
            char c = t[i];
            if (std::isspace((unsigned char)c) || c == ',' || c == '{' || c == '}' ||
                c == '(' || c == ')' || c == '[' || c == ']') {
                i++;
                continue;
            }
            size_t j = i;
            while (j < t.size() && !std::isspace((unsigned char)t[j]) && t[j] != ',' &&
                   t[j] != '{' && t[j] != '}' && t[j] != '(' && t[j] != ')' &&
                   t[j] != '[' && t[j] != ']') {
                j++;
            }
            std::string piece = t.substr(i, j - i);
            double dv = 0.0;
            if (!parse_strict_finite_double(piece, dv)) {
                all_numeric = false;
                break;
            }
            nums.push_back(piece);
            i = j;
        }
        if (all_numeric && !nums.empty() && nums.size() <= 4) {
            std::string w = "{ ";
            for (size_t k = 0; k < nums.size(); k++) {
                if (k) w += ", ";
                w += nums[k];
            }
            w += " }";
            out_fixed = w;
        } else {
            out_fixed = "{ 0, 0, 0, 0 }";
        }
    };

    if (t.front() != '{' || t.back() != '}') {
        out_reason = "Vec4 tuple must be enclosed in '{ x, y, z, w }' braces (or be a single scalar)";
        build_recovery_fix();
        return false;
    }

    std::string inner = ci_trim(t.substr(1, t.size() - 2));
    if (inner.empty()) {
        out_reason = "Vec4 tuple '{}' has 0 components; expected 1 to 4 comma-separated numbers";
        out_fixed = "{ 0, 0, 0, 0 }";
        return false;
    }
    if (inner.find('{') != std::string::npos || inner.find('}') != std::string::npos) {
        out_reason = "Vec4 tuple contains nested braces; expected '{ x, y, z, w }'";
        build_recovery_fix();
        return false;
    }
    if (inner.front() == ',' || inner.back() == ',') {
        out_reason = "Vec4 tuple has a leading or trailing comma; expected '{ x, y, z, w }'";
        build_recovery_fix();
        return false;
    }

    std::vector<std::string> comps;
    size_t start = 0;
    while (start <= inner.size()) {
        size_t cm = inner.find(',', start);
        std::string part = (cm == std::string::npos) ? inner.substr(start) : inner.substr(start, cm - start);
        comps.push_back(ci_trim(part));
        if (cm == std::string::npos) break;
        start = cm + 1;
    }

    if (comps.empty() || comps.size() > 4) {
        out_reason = "Vec4 tuple has " + std::to_string(comps.size()) +
                     " components; DOOM 2016 expects 1 to 4 comma-separated numbers";
        out_fixed = "{ 0, 0, 0, 0 }";
        return false;
    }

    for (size_t ci = 0; ci < comps.size(); ci++) {
        double dv = 0.0;
        if (!parse_strict_finite_double(comps[ci], dv)) {
            if (comps[ci].find_first_of(" \t") != std::string::npos) {
                out_reason = "Vec4 components must be separated by commas (e.g. '{ x, y, z, w }')";
            } else {
                out_reason = "invalid non-numeric Vec4 component '" + comps[ci] + "'";
            }
            build_recovery_fix();
            return false;
        }
    }

    return true;
}

static bool is_static_zero_joint_model_path(const std::string &model_path)
{
    std::string m = ci_lower(ci_trim(ci_to_forward(model_path)));
    return ci_ends_with_ci(m, ".lwo") || ci_ends_with_ci(m, ".bmodel") ||
           ci_ends_with_ci(m, ".ase") || ci_ends_with_ci(m, ".obj");
}

static void lint_decl_fast(df_code_intel_ctx_t *ctx,
                           const std::string &rel_path,
                           const char *buf,
                           size_t len,
                           df_diag_list_t *out_diags,
                           bool *out_has_structural_err = nullptr)
{
    if (out_has_structural_err) *out_has_structural_err = false;
    const GlobalSchema &gs = global_schema();
    const CiDeclType *file_dt = resolve_decl_type_for_path(rel_path);

    int id_render_parm_sid = -1;
    int id_entity_flags_sid = -1;
    int id_bind_info_sid = -1;
    int id_aim_point_joint_sid = -1;
    {
        auto it1 = gs.struct_by_lower.find("idrenderparm");
        if (it1 != gs.struct_by_lower.end()) id_render_parm_sid = it1->second;
        auto it2 = gs.struct_by_lower.find("identity_entityflags_t");
        if (it2 != gs.struct_by_lower.end()) id_entity_flags_sid = it2->second;
        auto it3 = gs.struct_by_lower.find("identity_idbindinfo");
        if (it3 != gs.struct_by_lower.end()) id_bind_info_sid = it3->second;
        auto it4 = gs.struct_by_lower.find("idactor_idactorconstant_aimpointjoint_t");
        if (it4 != gs.struct_by_lower.end()) id_aim_point_joint_sid = it4->second;
    }

    struct OpenBrace {
        int line = 1;
        std::string header_key;
        std::string edit_dot_path;
        bool in_edit_subtree = false;
        bool is_list_block = false;
        bool is_dynamic_idlist = false;
        bool has_reset_bang = false;
        CiListElemInfo list_elem;

        int num_declared = -1;
        int num_line = 0;
        std::string num_raw_tok;
        int item_count = 0;
        std::map<int, int> item_line_by_idx;

        int struct_id = -1;

        /* idRenderParm (`item[k] = { parm = "..."; value = "..."; }`) state */
        bool rp_saw_parm = false;
        std::string rp_parm_name;
        int rp_parm_line = 0;
        int rp_parm_col1 = 0;
        int rp_parm_col2 = 0;
        bool rp_saw_value = false;
        std::string rp_value_raw;
        int rp_value_line = 0;
        int rp_value_col1 = 0;
        int rp_value_col2 = 0;
    };

    struct PendingJointCheck {
        std::string joint_name;
        std::string field_label;
        int line = 1;
        int col1 = 0;
        int col2 = 0;
    };
    std::vector<PendingJointCheck> pending_joint_checks;

    std::string top_arch_name;
    const CiArchetype *top_arch = nullptr;
    std::string entity_class;
    std::string active_inherit_decl;
    std::string active_model_path;
    int root_struct_id = (file_dt && file_dt->struct_id >= 0) ? file_dt->struct_id : -1;
    if (file_dt && file_dt->key == "entitydef") {
        auto it = gs.struct_by_lower.find("idprop_coop");
        if (it != gs.struct_by_lower.end()) root_struct_id = it->second;
    }

    std::vector<OpenBrace> bstack;
    bool in_blk_cmt = false;
    int blk_cmt_line = 1;

    /* Pending Allman-style block header (`renderParms =\n{` or `renderParms = !\n{`) */
    std::string pending_open_key;
    bool pending_open_bang = false;

    /* For md6Def / animWeb `frame <N>` checks */
    std::string active_anim_clip;
    int active_anim_depth = -1;

    auto unquote_rhs = [](const std::string &r, bool &was_quoted) -> std::string {
        was_quoted = false;
        if (r.size() >= 2 && r.front() == '"' && r.back() == '"') {
            was_quoted = true;
            return r.substr(1, r.size() - 2);
        }
        return r;
    };

    /* Find exact 1-based [startCol, endCol) inside double quotes `"..."` within `raw_line[seg_s .. seg_e)` */
    auto locate_quoted_val_cols = [](const std::string &raw_line, size_t seg_s, size_t seg_e,
                                     size_t eq_or_key_end, int &out_c1, int &out_c2) -> bool {
        out_c1 = 0;
        out_c2 = 0;
        size_t from = std::max(seg_s, std::min(eq_or_key_end, seg_e));
        size_t q1 = raw_line.find('"', from);
        if (q1 == std::string::npos || q1 >= seg_e) return false;
        size_t q2 = q1 + 1;
        while (q2 < seg_e) {
            if (raw_line[q2] == '\\' && q2 + 1 < seg_e) { q2 += 2; continue; }
            if (raw_line[q2] == '"') break;
            q2++;
        }
        if (q2 >= seg_e || raw_line[q2] != '"') return false;
        out_c1 = (int)(q1 + 2); /* 1-based column of first char after opening '"' */
        out_c2 = (int)(q2 + 1); /* 1-based column of closing '"' */
        return true;
    };

    auto validate_closed_render_parm_item = [&](const OpenBrace &closed) {
        if (id_render_parm_sid < 0 || closed.struct_id != id_render_parm_sid) return;
        if (!closed.rp_saw_parm) return;

        CiRenderParm rp_info;
        bool known = false;
        if (!closed.rp_parm_name.empty()) {
            std::shared_lock<std::shared_mutex> rlk;
            if (ctx) rlk = std::shared_lock<std::shared_mutex>(ctx->mu);
            known = ci_lookup_render_parm(ctx, closed.rp_parm_name, rp_info);
        }
        if (!known) {
            std::string best;
            {
                std::shared_lock<std::shared_mutex> rlk;
                if (ctx) rlk = std::shared_lock<std::shared_mutex>(ctx->mu);
                best = ci_suggest_render_parm(ctx, closed.rp_parm_name, 4);
            }
            std::string msg = "Play crash: empty or unknown renderParm '" + closed.rp_parm_name +
                              "' resolves to NULL and crashes idDeclRenderParm::ParseValue on Play" +
                              (best.empty() ? "." : ("; did you mean '" + best + "'?"));
            int diag_ln = closed.rp_parm_line > 0 ? closed.rp_parm_line : closed.line;
            if (!best.empty() && closed.rp_parm_col1 >= 1 && closed.rp_parm_col2 >= closed.rp_parm_col1) {
                std::string sel = std::to_string(diag_ln) + ":" +
                                  std::to_string(closed.rp_parm_col1) + ":" +
                                  std::to_string(closed.rp_parm_col2);
                df_diag_add_fix(out_diags, 2, DF_SEV_ERROR, "CI_DECL_NULL_RENDERPARM",
                                rel_path.c_str(), diag_ln, msg.c_str(),
                                "replace_range", rel_path.c_str(), sel.c_str(), best.c_str(),
                                ("Use renderParm '" + best + "'.").c_str());
            } else {
                df_diag_add(out_diags, 2, DF_SEV_ERROR, "CI_DECL_NULL_RENDERPARM",
                            rel_path.c_str(), diag_ln, msg.c_str());
            }
            return;
        }

        if (closed.rp_saw_value && rp_info.kind == "Vec4") {
            std::string reason, fixed_val;
            if (!validate_renderparm_vec4_value(closed.rp_value_raw, rp_info.def_val, reason, fixed_val)) {
                int diag_ln = closed.rp_value_line > 0 ? closed.rp_value_line : closed.line;
                std::string msg = "Invalid Vec4 value '" + closed.rp_value_raw + "' for renderParm '" +
                                  rp_info.name + "': " + reason + ".";
                if (closed.rp_value_col1 >= 1 && closed.rp_value_col2 >= closed.rp_value_col1) {
                    std::string sel = std::to_string(diag_ln) + ":" +
                                      std::to_string(closed.rp_value_col1) + ":" +
                                      std::to_string(closed.rp_value_col2);
                    df_diag_add_fix(out_diags, 2, DF_SEV_ERROR, "CI_DECL_RENDERPARM_VALUE",
                                    rel_path.c_str(), diag_ln, msg.c_str(),
                                    "replace_range", rel_path.c_str(), sel.c_str(), fixed_val.c_str(),
                                    ("Set Vec4 value to '" + fixed_val + "'.").c_str());
                } else {
                    df_diag_add(out_diags, 2, DF_SEV_ERROR, "CI_DECL_RENDERPARM_VALUE",
                                rel_path.c_str(), diag_ln, msg.c_str());
                }
            }
        }
    };

    auto validate_closed_idlist_block = [&](const OpenBrace &closed, int close_line) {
        if (!closed.is_dynamic_idlist && closed.num_declared < 0 && closed.item_line_by_idx.empty()) {
            return;
        }
        /* Skip if totally empty `{}` with neither `num` nor `item[k]` */
        if (closed.num_declared < 0 && closed.item_line_by_idx.empty()) {
            return;
        }

        int raw_base_num = 0;
        if (!closed.has_reset_bang && !active_inherit_decl.empty() && !closed.edit_dot_path.empty()) {
            std::shared_lock<std::shared_mutex> rlk;
            if (ctx) rlk = std::shared_lock<std::shared_mutex>(ctx->mu);
            std::string dt_key = file_dt ? file_dt->key : "entitydef";
            raw_base_num = ci_resolve_inherited_list_base_num(ctx, dt_key, active_inherit_decl, closed.edit_dot_path);
        }
        int effective_base_num = closed.has_reset_bang ? 0 : raw_base_num;
        int effective_num = (closed.num_declared >= 0) ? closed.num_declared : effective_base_num;

        std::string list_label = closed.header_key.empty() ? "idList" : closed.header_key;
        size_t lbr = list_label.find('[');
        if (lbr != std::string::npos) list_label = list_label.substr(0, lbr);

        int max_item_idx = closed.item_line_by_idx.empty() ? -1 : closed.item_line_by_idx.rbegin()->first;

        /* 1. Check sparse / unpopulated slots in `0 .. effective_num - 1` where `k >= effective_base_num` */
        std::vector<int> missing_slots;
        for (int k = std::max(0, effective_base_num); k < effective_num; k++) {
            if (!closed.item_line_by_idx.count(k)) {
                missing_slots.push_back(k);
            }
        }

        if (!missing_slots.empty()) {
            int first_hole = missing_slots.front();
            bool has_items_after_hole = (max_item_idx > first_hole);
            int diag_ln = closed.num_line > 0 ? closed.num_line : closed.line;
            std::string missing_desc = format_slot_index_list(missing_slots);
            std::string msg = "Play crash: missing " + missing_desc + " in " + list_label +
                              " (num = " + std::to_string(effective_num) +
                              ", inherited = " + std::to_string(effective_base_num) +
                              "); unpopulated slots dereference NULL on Play.";

            if (has_items_after_hole) {
                /* Interior hole before higher item[k] entries: compact/reindex from rebase_from */
                int rebase_from = effective_base_num;
                if (!closed.item_line_by_idx.empty() && closed.item_line_by_idx.begin()->first < effective_base_num) {
                    /* Count how many authored items sit >= effective_base_num vs overrides < effective_base_num */
                    bool contiguous_from_zero = closed.item_line_by_idx.count(0) != 0;
                    if (contiguous_from_zero) rebase_from = 0;
                }
                int kept_above = 0;
                for (const auto &kv : closed.item_line_by_idx) {
                    if (kv.first >= rebase_from) kept_above++;
                }
                int compacted_num = rebase_from + kept_above;
                std::string sel = std::to_string(closed.line) + ":" +
                                  std::to_string(close_line) + ":" +
                                  std::to_string(rebase_from);
                std::string rep = std::to_string(compacted_num);
                df_diag_add_fix(out_diags, 2, DF_SEV_ERROR, "CI_DECL_LIST_SPARSE_HOLE",
                                rel_path.c_str(), diag_ln, msg.c_str(),
                                "reindex_list", rel_path.c_str(), sel.c_str(), rep.c_str(),
                                ("Compact `" + list_label + "` indices and set `num = " + rep + ";`.").c_str());
            } else if (closed.num_line > 0 && !closed.num_raw_tok.empty()) {
                std::string want = std::to_string(first_hole);
                std::string sel = std::to_string(closed.num_line) + ":" + closed.num_raw_tok;
                df_diag_add_fix(out_diags, 2, DF_SEV_ERROR, "CI_DECL_LIST_SPARSE_HOLE",
                                rel_path.c_str(), diag_ln, msg.c_str(),
                                "fix_list_count", rel_path.c_str(), sel.c_str(), want.c_str(),
                                ("Set `num` to " + want + ".").c_str());
            } else {
                df_diag_add(out_diags, 2, DF_SEV_ERROR, "CI_DECL_LIST_SPARSE_HOLE",
                            rel_path.c_str(), diag_ln, msg.c_str());
            }
        }

        /* 2. Check orphan `item[k]` entries where `k >= effective_num` (silently ignored by DOOM 2016) */
        std::vector<int> orphan_slots;
        int first_orphan_line = 0;
        for (const auto &kv : closed.item_line_by_idx) {
            if (kv.first >= effective_num) {
                orphan_slots.push_back(kv.first);
                if (first_orphan_line == 0) first_orphan_line = kv.second;
            }
        }

        if (!orphan_slots.empty()) {
            int want_num = max_item_idx + 1;
            bool would_create_hole = false;
            for (int k = std::max(0, effective_base_num); k < want_num; k++) {
                if (!closed.item_line_by_idx.count(k)) {
                    would_create_hole = true;
                    break;
                }
            }
            int diag_ln = first_orphan_line > 0 ? first_orphan_line : closed.line;
            std::string orphan_desc = format_slot_index_list(orphan_slots);
            std::string msg;
            if (closed.num_declared < 0) {
                msg = "Orphan " + orphan_desc + " in `" + list_label +
                      "` without `num = " + std::to_string(want_num) +
                      ";` (inherited num = " + std::to_string(effective_base_num) +
                      "); DOOM 2016 silently ignores items >= effective `num`.";
            } else {
                msg = "Orphan " + orphan_desc + " in `" + list_label +
                      "` exceeds `num = " + std::to_string(effective_num) +
                      "`; DOOM 2016 silently ignores items >= `num`.";
            }

            if (would_create_hole) {
                /* Avoid emitting a duplicate reindex fix if SPARSE_HOLE already emitted one on this block */
                if (missing_slots.empty()) {
                    int rebase_from = effective_base_num;
                    if (!closed.item_line_by_idx.empty() && closed.item_line_by_idx.count(0)) rebase_from = 0;
                    int kept_above = 0;
                    for (const auto &kv : closed.item_line_by_idx) {
                        if (kv.first >= rebase_from) kept_above++;
                    }
                    std::string rep = std::to_string(rebase_from + kept_above);
                    std::string sel = std::to_string(closed.line) + ":" +
                                      std::to_string(close_line) + ":" +
                                      std::to_string(rebase_from);
                    df_diag_add_fix(out_diags, 2, DF_SEV_WARNING, "CI_DECL_LIST_ORPHAN_ITEM",
                                    rel_path.c_str(), diag_ln, msg.c_str(),
                                    "reindex_list", rel_path.c_str(), sel.c_str(), rep.c_str(),
                                    ("Compact `" + list_label + "` indices and set `num = " + rep + ";`.").c_str());
                } else {
                    df_diag_add(out_diags, 2, DF_SEV_WARNING, "CI_DECL_LIST_ORPHAN_ITEM",
                                rel_path.c_str(), diag_ln, msg.c_str());
                }
            } else if (closed.num_declared >= 0 && closed.num_line > 0 && !closed.num_raw_tok.empty()) {
                std::string want = std::to_string(want_num);
                std::string sel = std::to_string(closed.num_line) + ":" + closed.num_raw_tok;
                df_diag_add_fix(out_diags, 2, DF_SEV_WARNING, "CI_DECL_LIST_ORPHAN_ITEM",
                                rel_path.c_str(), diag_ln, msg.c_str(),
                                "fix_list_count", rel_path.c_str(), sel.c_str(), want.c_str(),
                                ("Update `num` to " + want + ".").c_str());
            } else {
                std::string want = std::to_string(want_num);
                std::string sel = std::to_string(closed.line);
                df_diag_add_fix(out_diags, 2, DF_SEV_WARNING, "CI_DECL_LIST_ORPHAN_ITEM",
                                rel_path.c_str(), diag_ln, msg.c_str(),
                                "insert_list_num", rel_path.c_str(), sel.c_str(), want.c_str(),
                                ("Insert `num = " + want + ";` in `" + list_label + "`.").c_str());
            }
        }
    };

    auto push_decl_open_brace = [&](int line_no, const std::string &hdr_key, bool had_bang) {
        OpenBrace ob;
        ob.line = line_no;
        ob.header_key = hdr_key;
        ob.has_reset_bang = had_bang;

        if (bstack.empty()) {
            ob.struct_id = root_struct_id;
            ob.in_edit_subtree = (!top_arch && file_dt && file_dt->key != "entitydef" &&
                                  file_dt->custom_grammar == CI_CG_NONE);
        } else {
            const OpenBrace &parent = bstack.back();
            std::string ck = hdr_key;
            size_t br = ck.find('[');
            if (br != std::string::npos) ck = ck.substr(0, br);
            std::string ck_low = ci_lower(ck);

            if (ck_low == "edit") {
                ob.struct_id = root_struct_id;
                ob.in_edit_subtree = true;
                ob.edit_dot_path.clear();
            } else {
                ob.in_edit_subtree = parent.in_edit_subtree;
                if (ob.in_edit_subtree && !hdr_key.empty()) {
                    std::string seg_low = ci_lower(hdr_key);
                    ob.edit_dot_path = parent.edit_dot_path.empty()
                        ? seg_low
                        : (parent.edit_dot_path + "." + seg_low);
                } else {
                    ob.edit_dot_path = parent.edit_dot_path;
                }

                if (parent.is_list_block) {
                    if (ck.empty() || ck_low == "item") {
                        if ((parent.list_elem.elem_kind == CI_FK_STRUCT ||
                             parent.list_elem.elem_kind == CI_FK_VEC) &&
                            parent.list_elem.target_id >= 0) {
                            ob.struct_id = parent.list_elem.target_id;
                        } else {
                            ob.struct_id = -1;
                        }
                    } else {
                        ob.struct_id = -1;
                    }
                } else if (parent.struct_id >= 0) {
                    if (ck.empty() || ck_low == "item") {
                        ob.struct_id = parent.struct_id;
                    } else {
                        CiStructFieldView fv;
                        if (rtti_lookup_struct_field(parent.struct_id, ck, fv)) {
                            CiListElemInfo le;
                            if (rtti_resolve_list_element(fv, le) && le.is_dynamic_idlist) {
                                ob.is_list_block = true;
                                ob.is_dynamic_idlist = true;
                                ob.list_elem = std::move(le);
                                ob.struct_id = -1;
                            } else if ((fv.kind == CI_FK_STRUCT || fv.kind == CI_FK_VEC) && fv.target_id >= 0) {
                                ob.struct_id = fv.target_id;
                            } else if (le.is_list && (le.elem_kind == CI_FK_STRUCT || le.elem_kind == CI_FK_VEC) &&
                                       le.target_id >= 0) {
                                /* Fixed C-array `Struct foo[N]` written as `foo[0] = { ... }` */
                                ob.struct_id = le.target_id;
                            } else {
                                ob.struct_id = -1;
                            }
                        } else {
                            ob.struct_id = -1;
                        }
                    }
                }
            }
        }
        bstack.push_back(std::move(ob));
    };

    auto process_decl_segment = [&](int line_no,
                                    const std::string &raw_line,
                                    const std::string &clean_line,
                                    size_t seg_s,
                                    size_t seg_e,
                                    char term_ch,
                                    bool line_is_standalone_stmt) {
        size_t a = seg_s;
        while (a < seg_e && std::isspace((unsigned char)clean_line[a])) a++;
        size_t b = seg_e;
        while (b > a && std::isspace((unsigned char)clean_line[b - 1])) b--;

        if (a >= b) {
            if (term_ch == '{') {
                push_decl_open_brace(line_no, pending_open_key, pending_open_bang);
                pending_open_key.clear();
                pending_open_bang = false;
            }
            return;
        }

        std::string s = clean_line.substr(a, b - a);
        pending_open_key.clear();
        pending_open_bang = false;

        std::string key_tok;
        size_t ke = 0;
        if (std::isalpha((unsigned char)s[0]) || s[0] == '_') {
            while (ke < s.size() && (std::isalnum((unsigned char)s[ke]) || s[ke] == '_' ||
                                     s[ke] == '[' || s[ke] == ']')) {
                ke++;
            }
            key_tok = s.substr(0, ke);
        }

        size_t key_end_col0 = a + ke;
        std::string rhs = ci_trim(s.substr(ke));
        bool had_eq = false;
        bool had_bang = false;
        if (!rhs.empty() && rhs[0] == '=') {
            had_eq = true;
            rhs = ci_trim(rhs.substr(1));
        }
        if (!rhs.empty() && rhs[0] == '!') {
            had_bang = true;
            rhs = ci_trim(rhs.substr(1));
        }

        bool opens_brace_now = (term_ch == '{');
        bool waits_for_allman_brace = (term_ch == '\0' && !key_tok.empty() && rhs.empty() && (had_eq || had_bang || bstack.size() >= 1));

        bool in_edit = false;
        bool in_superscript_objs = false;
        for (const auto &ob : bstack) {
            if (_stricmp(ob.header_key.c_str(), "edit") == 0) in_edit = true;
            if (_stricmp(ob.header_key.c_str(), "superScriptObjects") == 0) in_superscript_objs = true;
        }

        auto lint_superscript_name = [&](const std::string &ss_cls) {
            if (ss_cls.empty() || find_superscript_class(ss_cls) != nullptr) return;
            std::string best;
            int best_d = 999;
            for (const auto &sc : gs.superscript_classes) {
                int d = ci_levenshtein(ss_cls, sc.name, 32);
                if (d < best_d) { best_d = d; best = sc.name; }
            }
            if (best.empty() && !gs.superscript_classes.empty()) best = gs.superscript_classes[0].name;
            int c1 = 0, c2 = 0;
            std::string msg = "Unknown DOOM 2016 idSSObject SuperScript class '" + ss_cls + "'" +
                              (best.empty() ? "." : ("; did you mean '" + best + "'?"));
            if (!best.empty() && locate_quoted_val_cols(raw_line, a, b, a, c1, c2)) {
                std::string sel = std::to_string(line_no) + ":" +
                                  std::to_string(c1) + ":" +
                                  std::to_string(c2);
                df_diag_add_fix(out_diags, 2, DF_SEV_ERROR, "CI_DECL_UNKNOWN_SUPERSCRIPT",
                                rel_path.c_str(), line_no, msg.c_str(),
                                "replace_range", rel_path.c_str(), sel.c_str(), best.c_str(),
                                ("Replace SuperScript class with '" + best + "'.").c_str());
            } else {
                df_diag_add(out_diags, 2, DF_SEV_ERROR, "CI_DECL_UNKNOWN_SUPERSCRIPT",
                            rel_path.c_str(), line_no, msg.c_str());
            }
        };

        if (in_superscript_objs && key_tok.empty() && s.size() >= 2 && s.front() == '"') {
            size_t q2 = s.find('"', 1);
            if (q2 != std::string::npos) {
                lint_superscript_name(s.substr(1, q2 - 1));
            }
        }

        /* Top-level `type <archetype>` check */
        if (_stricmp(key_tok.c_str(), "type") == 0 && bstack.size() <= 1 && !in_edit && !had_eq) {
            bool wq = false;
            std::string aname = unquote_rhs(rhs, wq);
            size_t sp = aname.find_first_of(" \t{");
            if (sp != std::string::npos) aname = aname.substr(0, sp);
            if (!aname.empty()) {
                top_arch = find_archetype(aname);
                if (top_arch) {
                    top_arch_name = top_arch->name;
                    if (active_inherit_decl.empty() && !top_arch->base_decl.empty()) {
                        active_inherit_decl = top_arch->base_decl;
                    }
                    if (!top_arch->lowered_class.empty()) {
                        auto sit = gs.struct_by_lower.find(ci_lower(top_arch->lowered_class));
                        if (sit != gs.struct_by_lower.end()) root_struct_id = sit->second;
                    }
                } else {
                    std::string best;
                    int best_d = 3;
                    for (const auto &ar : gs.archetypes) {
                        int d = ci_levenshtein(aname, ar.name, 2);
                        if (d < best_d) { best_d = d; best = ar.name; }
                    }
                    std::string msg = "Unknown Rule-46 / Frontier archetype '" + aname + "'" +
                                      (best.empty() ? "." : ("; did you mean '" + best + "'?"));
                    std::string sel = std::to_string(line_no) + ":" + aname;
                    df_diag_add_fix(out_diags, 1, DF_SEV_ERROR, "CI_DECL_UNKNOWN_ARCHETYPE",
                                    rel_path.c_str(), line_no, msg.c_str(),
                                    best.empty() ? nullptr : "replace_line_token",
                                    rel_path.c_str(), sel.c_str(), best.c_str(),
                                    best.empty() ? nullptr : ("Replace '" + aname + "' with '" + best + "'.").c_str());
                }
            }
        } else if (_stricmp(key_tok.c_str(), "class") == 0 && bstack.size() <= 1 && !in_edit) {
            bool wq = false;
            std::string cls = unquote_rhs(rhs, wq);
            auto sit = gs.struct_by_lower.find(ci_lower(cls));
            if (sit != gs.struct_by_lower.end()) {
                entity_class = cls;
                root_struct_id = sit->second;
                if (!bstack.empty()) bstack[0].struct_id = root_struct_id;
            } else if (!cls.empty()) {
                std::string best;
                int best_d = 3;
                for (int esid : gs.entity_struct_ids) {
                    const char *ecn = rtti_struct_name(esid);
                    int d = ci_levenshtein(cls, ecn, 2);
                    if (d < best_d) { best_d = d; best = ecn; }
                }
                std::string msg = "Unknown DOOM 2016 C++ entity class '" + cls + "'" +
                                  (best.empty() ? "." : ("; did you mean '" + best + "'?"));
                std::string sel = std::to_string(line_no) + ":" + cls;
                df_diag_add_fix(out_diags, 2, DF_SEV_ERROR, "CI_DECL_UNKNOWN_ENTITY_CLASS",
                                rel_path.c_str(), line_no, msg.c_str(),
                                best.empty() ? nullptr : "replace_line_token",
                                rel_path.c_str(), sel.c_str(), best.c_str(),
                                best.empty() ? nullptr : ("Replace '" + cls + "' with '" + best + "'.").c_str());
            }
        } else if (_stricmp(key_tok.c_str(), "inherit") == 0 && bstack.size() <= 1 && !in_edit) {
            bool wq = false;
            std::string inh = unquote_rhs(rhs, wq);
            if (!inh.empty()) {
                active_inherit_decl = inh;
                if (entity_class.empty()) {
                    std::shared_lock<std::shared_mutex> rlk;
                    if (ctx) rlk = std::shared_lock<std::shared_mutex>(ctx->mu);
                    int sid = ci_resolve_inherited_entity_struct(ctx, inh);
                    if (sid >= 0) {
                        root_struct_id = sid;
                        if (!bstack.empty()) bstack[0].struct_id = sid;
                    }
                }
            }
        } else if (!key_tok.empty() && _stricmp(key_tok.c_str(), "edit") != 0 &&
                   _stricmp(key_tok.c_str(), "inherit") != 0) {
            /* Track active entity model path (`edit.renderModelInfo.model` or top-level `model`/`demon_model`) */
            if (!opens_brace_now && !rhs.empty()) {
                std::string kl_m = ci_lower(key_tok);
                if (kl_m == "model" || kl_m == "demon_model" || kl_m == "mesh" || kl_m == "skeleton") {
                    bool wq = false;
                    std::string mval = unquote_rhs(rhs, wq);
                    if (wq && !mval.empty() && mval != "box" && mval != "octahedron" &&
                        mval != "dodecahedron" && mval != "cylinder" && mval != "cone" && mval != "bone") {
                        active_model_path = mval;
                    }
                }
            }

            /* Track `num = K;` and `item[k]` inside any block for inheritance-aware idList validation */
            if (!bstack.empty()) {
                OpenBrace &top_b = bstack.back();
                if (_stricmp(key_tok.c_str(), "num") == 0 && !rhs.empty()) {
                    char *ep = nullptr;
                    long nv = std::strtol(rhs.c_str(), &ep, 10);
                    if (ep && ep != rhs.c_str() && nv >= 0) {
                        top_b.num_declared = (int)nv;
                        top_b.num_line = line_no;
                        top_b.num_raw_tok = std::string(rhs.c_str(), (size_t)(ep - rhs.c_str()));
                    }
                } else if (ci_starts_with_ci(key_tok, "item[")) {
                    top_b.item_count++;
                    int sub_idx = -1;
                    if (parse_item_subscript_idx(key_tok, sub_idx)) {
                        if (!top_b.item_line_by_idx.count(sub_idx)) {
                            top_b.item_line_by_idx[sub_idx] = line_no;
                        }
                    }
                    /* Scalar `item[k] = ...;` inside an unwrapped idList container */
                    if (!opens_brace_now && !waits_for_allman_brace && !rhs.empty() && top_b.is_list_block) {
                        if (top_b.list_elem.elem_kind == CI_FK_ENUM && top_b.list_elem.target_id >= 0) {
                            bool wq = false;
                            std::string eval = unquote_rhs(rhs, wq);
                            if (!eval.empty() && eval.find_first_of(" \t|") == std::string::npos &&
                                !std::isdigit((unsigned char)eval[0]) && eval[0] != '-' &&
                                !rtti_enum_has_value(top_b.list_elem.target_id, eval)) {
                                std::vector<const char *> valid_vals;
                                rtti_collect_enum_values(top_b.list_elem.target_id, valid_vals);
                                std::string best = valid_vals.empty() ? "" : valid_vals[0];
                                int best_d = 999;
                                for (const char *vv : valid_vals) {
                                    int d = ci_levenshtein(eval, vv, 24);
                                    if (d < best_d) { best_d = d; best = vv; }
                                }
                                const char *ename = rtti_enum_name(top_b.list_elem.target_id);
                                std::string msg = "Invalid `" + std::string(ename) + "` enum constant '" + eval + "'" +
                                                  (best.empty() ? "." : ("; closest is '" + best + "'."));
                                std::string sel = std::to_string(line_no) + ":" + eval;
                                df_diag_add_fix(out_diags, 2, DF_SEV_ERROR, "CI_DECL_INVALID_ENUM",
                                                rel_path.c_str(), line_no, msg.c_str(),
                                                best.empty() ? nullptr : "replace_line_token",
                                                rel_path.c_str(), sel.c_str(), best.c_str(),
                                                best.empty() ? nullptr : ("Replace '" + eval + "' with '" + best + "'.").c_str());
                            }
                        } else if (_stricmp(top_b.header_key.c_str(), "radiusDamageJoints") == 0) {
                            bool wq = false;
                            std::string jname = unquote_rhs(rhs, wq);
                            if (wq && !jname.empty()) {
                                int c1 = 0, c2 = 0;
                                locate_quoted_val_cols(raw_line, a, b, key_end_col0, c1, c2);
                                pending_joint_checks.push_back({ jname, "radiusDamageJoints." + key_tok, line_no, c1, c2 });
                            }
                        }
                    }
                }
            }

            /* Track md6Def `anim` clip and check `frame >= numFrames - 1` */
            if (file_dt && (file_dt->custom_grammar == CI_CG_MD6DEF || file_dt->custom_grammar == CI_CG_ANIMWEB)) {
                if (_stricmp(key_tok.c_str(), "anim") == 0 && opens_brace_now) {
                    size_t q1 = rhs.find('"');
                    size_t q2 = (q1 != std::string::npos) ? rhs.find('"', q1 + 1) : std::string::npos;
                    size_t q3 = (q2 != std::string::npos) ? rhs.find('"', q2 + 1) : std::string::npos;
                    size_t q4 = (q3 != std::string::npos) ? rhs.find('"', q3 + 1) : std::string::npos;
                    if (q3 != std::string::npos && q4 != std::string::npos) {
                        active_anim_clip = rhs.substr(q3 + 1, q4 - q3 - 1);
                    } else if (q1 != std::string::npos && q2 != std::string::npos) {
                        active_anim_clip = rhs.substr(q1 + 1, q2 - q1 - 1);
                    }
                    active_anim_depth = (int)bstack.size() + 1;
                } else if (active_anim_depth > 0 && _stricmp(key_tok.c_str(), "animFile") == 0) {
                    bool wq = false;
                    active_anim_clip = unquote_rhs(rhs, wq);
                } else if (_stricmp(key_tok.c_str(), "frame") == 0 && !rhs.empty()) {
                    char *ep = nullptr;
                    long fidx = std::strtol(rhs.c_str(), &ep, 10);
                    if (ep && ep != rhs.c_str()) {
                        std::string ftok(rhs.c_str(), (size_t)(ep - rhs.c_str()));
                        int nframes = 0;
                        if (ctx && !active_anim_clip.empty()) {
                            std::shared_lock<std::shared_mutex> rlk(ctx->mu);
                            std::string k1 = ci_lower(ci_to_forward(active_anim_clip));
                            std::string k2 = ci_strip_ext(k1);
                            size_t sl = k2.rfind('/');
                            std::string k3 = sl == std::string::npos ? k2 : k2.substr(sl + 1);
                            if (ctx->anim_frames_by_key.count(k1)) nframes = ctx->anim_frames_by_key.at(k1);
                            else if (ctx->anim_frames_by_key.count(k2)) nframes = ctx->anim_frames_by_key.at(k2);
                            else if (ctx->anim_frames_by_key.count(k3)) nframes = ctx->anim_frames_by_key.at(k3);
                        }
                        if (nframes >= 2 && fidx >= (long)(nframes - 1)) {
                            int clamped = std::max(0, nframes - 2);
                            std::string cstr = std::to_string(clamped);
                            std::string sel = std::to_string(line_no) + ":" + ftok;
                            std::string msg = "Frame event at frame " + ftok + " >= numFrames - 1 (" +
                                              std::to_string(nframes - 1) + ") is skipped by DOOM 2016; clamp to " + cstr + ".";
                            df_diag_add_fix(out_diags, 3, DF_SEV_ERROR, "CI_MD6_FRAME_OOB",
                                            rel_path.c_str(), line_no, msg.c_str(),
                                            "clamp_frame_event", rel_path.c_str(),
                                            sel.c_str(), cstr.c_str(),
                                            ("Clamp frame event index to " + cstr + ".").c_str());
                        }
                    }
                }
            }

            /* idDeclAF (`articulatedFigure`) forbidden "origin" / "world" body-name check */
            if (file_dt && file_dt->custom_grammar == CI_CG_ARTICULATED_FIGURE &&
                _stricmp(key_tok.c_str(), "body") == 0 && !rhs.empty()) {
                std::string bname;
                if (rhs.front() == '"') {
                    size_t q2 = rhs.find('"', 1);
                    if (q2 != std::string::npos) bname = rhs.substr(1, q2 - 1);
                } else {
                    size_t sp = rhs.find_first_of(" \t{");
                    bname = (sp == std::string::npos) ? rhs : rhs.substr(0, sp);
                }
                if (_stricmp(bname.c_str(), "origin") == 0 || _stricmp(bname.c_str(), "world") == 0) {
                    size_t qhit = raw_line.find("\"" + bname + "\"", a);
                    size_t c0 = (qhit != std::string::npos && qhit < b) ? (qhit + 1) : raw_line.find(bname, a);
                    std::string msg = "idDeclAF forbids body name '" + bname +
                                      "'; 'origin' and 'world' are reserved by the physics solver.";
                    if (c0 != std::string::npos && c0 < b) {
                        std::string sel = std::to_string(line_no) + ":" +
                                          std::to_string(c0 + 1) + ":" +
                                          std::to_string(c0 + 1 + bname.size());
                        df_diag_add_fix(out_diags, 2, DF_SEV_ERROR, "CI_AF_FORBIDDEN_BODY_NAME",
                                        rel_path.c_str(), line_no, msg.c_str(),
                                        "replace_range", rel_path.c_str(), sel.c_str(), "root_body",
                                        ("Rename forbidden AF body '" + bname + "' to 'root_body'.").c_str());
                    } else {
                        df_diag_add(out_diags, 2, DF_SEV_ERROR, "CI_AF_FORBIDDEN_BODY_NAME",
                                    rel_path.c_str(), line_no, msg.c_str());
                    }
                }
            }

            /* Validate `superScriptObjects` class entries (`idSSObject`, 287 classes) */
            if (in_superscript_objs && !opens_brace_now && !rhs.empty()) {
                std::string klow = ci_lower(key_tok);
                if (klow == "object" || klow == "classname" || klow == "scriptobject" ||
                    ci_starts_with(klow, "item[")) {
                    bool wq = false;
                    std::string ss_cls = unquote_rhs(rhs, wq);
                    if (wq && !ss_cls.empty()) {
                        lint_superscript_name(ss_cls);
                    }
                }
            }

            /* Update Format-2 `standin` / `base` lowered C++ RTTI struct & inheritance chain for `edit { ... }` */
            if (top_arch && !in_edit && bstack.size() <= 1 && !opens_brace_now && !rhs.empty()) {
                if (_stricmp(key_tok.c_str(), "standin") == 0) {
                    bool wq = false;
                    std::string st_val = unquote_rhs(rhs, wq);
                    size_t sp = st_val.find_first_of(" \t");
                    if (sp != std::string::npos) st_val = st_val.substr(0, sp);
                    if (const CiEnemyStandinInfo *st = find_enemy_standin(st_val)) {
                        active_inherit_decl = st->inherit_def;
                    } else if (!st_val.empty()) {
                        active_inherit_decl = st_val;
                    }
                    std::shared_lock<std::shared_mutex> rlk;
                    if (ctx) rlk = std::shared_lock<std::shared_mutex>(ctx->mu);
                    int sid = ci_resolve_inherited_entity_struct(ctx, st_val);
                    if (sid >= 0) root_struct_id = sid;
                } else if (_stricmp(key_tok.c_str(), "base") == 0 && top_arch->lowered_class != "idDeclWeapon") {
                    bool wq = false;
                    std::string bs_val = unquote_rhs(rhs, wq);
                    if (!bs_val.empty()) active_inherit_decl = bs_val;
                    std::shared_lock<std::shared_mutex> rlk;
                    if (ctx) rlk = std::shared_lock<std::shared_mutex>(ctx->mu);
                    int sid = ci_resolve_inherited_entity_struct(ctx, bs_val);
                    if (sid >= 0) root_struct_id = sid;
                }
            }

            /* Validate Rule-46 / Frontier archetype field names & enum values */
            if (top_arch && !in_edit && top_arch->tier != "graphics") {
                const std::vector<CiArchetypeField> *allowed = &top_arch->fields;
                bool freeform_pin_block = false;
                if (bstack.size() >= 2) {
                    std::string inner_b = ci_lower(bstack.back().header_key);
                    if (inner_b == "inputs" || inner_b == "outputs" || inner_b == "properties" ||
                        inner_b == "pages" || inner_b == "waves" || inner_b == "abilities" ||
                        inner_b == "entities" || inner_b == "wiring" || inner_b == "items" ||
                        inner_b == "chapters" || inner_b == "languages" || inner_b == "mutators" ||
                        inner_b == "restrict") {
                        freeform_pin_block = true;
                    }
                    for (const auto &sb : top_arch->sub_blocks) {
                        if (ci_lower(sb.name) == inner_b && !sb.fields.empty()) {
                            allowed = &sb.fields;
                            freeform_pin_block = false;
                            break;
                        }
                    }
                }
                if (!freeform_pin_block) {
                    const CiArchetypeField *hit_f = nullptr;
                    for (const auto &f : *allowed) {
                        if (_stricmp(f.name.c_str(), key_tok.c_str()) == 0) { hit_f = &f; break; }
                    }
                    if (!hit_f) {
                        std::string best;
                        int best_d = 3;
                        for (const auto &f : *allowed) {
                            int d = ci_levenshtein(key_tok, f.name, 2);
                            if (d < best_d) { best_d = d; best = f.name; }
                        }
                        std::string msg = "Unknown field '" + key_tok + "' on `type " + top_arch->name + "`" +
                                          (best.empty() ? "." : ("; did you mean '" + best + "'?"));
                        std::string sel = std::to_string(line_no) + ":" + key_tok;
                        df_diag_add_fix(out_diags, 2, DF_SEV_ERROR, "CI_DECL_FIELD_TYPO",
                                        rel_path.c_str(), line_no, msg.c_str(),
                                        best.empty() ? nullptr : "replace_line_token",
                                        rel_path.c_str(), sel.c_str(), best.c_str(),
                                        best.empty() ? nullptr : ("Rename '" + key_tok + "' to '" + best + "'.").c_str());
                    } else if (!hit_f->enum_values.empty() && !opens_brace_now && !rhs.empty()) {
                        bool wq = false;
                        std::string val = unquote_rhs(rhs, wq);
                        size_t sp = val.find_first_of(" \t");
                        if (sp != std::string::npos) val = val.substr(0, sp);
                        bool ok_ev = false;
                        for (const std::string &ev : hit_f->enum_values) {
                            if (_stricmp(ev.c_str(), val.c_str()) == 0) { ok_ev = true; break; }
                        }
                        if (!ok_ev && !val.empty()) {
                            std::string best = hit_f->enum_values[0];
                            int best_d = 999;
                            for (const std::string &ev : hit_f->enum_values) {
                                int d = ci_levenshtein(val, ev, 16);
                                if (d < best_d) { best_d = d; best = ev; }
                            }
                            std::string msg = "Invalid value '" + val + "' for `" + hit_f->name + "`; expected '" + best + "'.";
                            std::string sel = std::to_string(line_no) + ":" + val;
                            df_diag_add_fix(out_diags, 2, DF_SEV_ERROR, "CI_DECL_INVALID_ENUM",
                                            rel_path.c_str(), line_no, msg.c_str(),
                                            "replace_line_token", rel_path.c_str(),
                                            sel.c_str(), best.c_str(),
                                            ("Replace '" + val + "' with '" + best + "'.").c_str());
                        }
                    }
                }
            } else if (!in_superscript_objs && !bstack.empty() &&
                       (in_edit || (!top_arch && file_dt && file_dt->custom_grammar == CI_CG_NONE))) {
                /* Validate DOOM 2016 C++ RTTI `DECL_SCHEMA_263` struct fields, list containers, renderParms, joints & flags! */
                OpenBrace &cur_b = bstack.back();
                int cur_sid = cur_b.struct_id;
                std::string clean_key = key_tok;
                size_t br = clean_key.find('[');
                if (br != std::string::npos) clean_key = clean_key.substr(0, br);
                std::string ck_low = ci_lower(clean_key);

                if (cur_b.is_list_block && ck_low != "num" && ck_low != "item") {
                    std::string msg = "Field '" + clean_key + "' inside idList `" + cur_b.header_key +
                                      "` must be placed inside an `item[k] = { ... }` element block.";
                    df_diag_add(out_diags, 2, DF_SEV_WARNING, "CI_DECL_UNKNOWN_FIELD",
                                rel_path.c_str(), line_no, msg.c_str());
                } else if (cur_sid >= 0 && ck_low != "item" && !gs.decl_alias_keys_low.count(ck_low)) {
                    CiStructFieldView fv;
                    if (!rtti_lookup_struct_field(cur_sid, clean_key, fv)) {
                        std::vector<CiStructFieldView> all_f;
                        rtti_collect_struct_fields(cur_sid, all_f);
                        std::string best;
                        int best_d = 3;
                        for (const auto &cand_f : all_f) {
                            int d = ci_levenshtein(clean_key, cand_f.name, 2);
                            if (d < best_d) { best_d = d; best = cand_f.name; }
                        }
                        std::string sname = rtti_struct_name(cur_sid);
                        if (!best.empty()) {
                            std::string msg = "Unknown field '" + clean_key + "' on `" + sname +
                                              "`; did you mean '" + best + "'?";
                            std::string sel = std::to_string(line_no) + ":" + clean_key;
                            df_diag_add_fix(out_diags, 2, DF_SEV_ERROR, "CI_DECL_FIELD_TYPO",
                                            rel_path.c_str(), line_no, msg.c_str(),
                                            "replace_line_token", rel_path.c_str(),
                                            sel.c_str(), best.c_str(),
                                            ("Replace '" + clean_key + "' with '" + best + "'.").c_str());
                        } else {
                            std::string msg = "Unknown field '" + clean_key + "' on DOOM 2016 struct `" + sname + "`.";
                            df_diag_add(out_diags, 2, DF_SEV_WARNING, "CI_DECL_UNKNOWN_FIELD",
                                        rel_path.c_str(), line_no, msg.c_str());
                        }
                    } else {
                        /* 1. Enum validation */
                        if (fv.kind == CI_FK_ENUM && fv.target_id >= 0 && !opens_brace_now && !rhs.empty()) {
                            bool wq = false;
                            std::string eval = unquote_rhs(rhs, wq);
                            if (!eval.empty() && eval.find_first_of(" \t|") == std::string::npos &&
                                !std::isdigit((unsigned char)eval[0]) && eval[0] != '-' &&
                                !rtti_enum_has_value(fv.target_id, eval)) {
                                std::vector<const char *> valid_vals;
                                rtti_collect_enum_values(fv.target_id, valid_vals);
                                std::string best = valid_vals.empty() ? "" : valid_vals[0];
                                int best_d = 999;
                                for (const char *vv : valid_vals) {
                                    int d = ci_levenshtein(eval, vv, 24);
                                    if (d < best_d) { best_d = d; best = vv; }
                                }
                                const char *ename = rtti_enum_name(fv.target_id);
                                std::string msg = "Invalid `" + std::string(ename) + "` enum constant '" + eval + "'" +
                                                  (best.empty() ? "." : ("; closest is '" + best + "'."));
                                std::string sel = std::to_string(line_no) + ":" + eval;
                                df_diag_add_fix(out_diags, 2, DF_SEV_ERROR, "CI_DECL_INVALID_ENUM",
                                                rel_path.c_str(), line_no, msg.c_str(),
                                                best.empty() ? nullptr : "replace_line_token",
                                                rel_path.c_str(), sel.c_str(), best.c_str(),
                                                best.empty() ? nullptr : ("Replace '" + eval + "' with '" + best + "'.").c_str());
                            }
                        }

                        /* 2. Non-editable runtime-only `idEntity::entityFlags_t` check */
                        if (cur_sid == id_entity_flags_sid) {
                            const char *canon_flag = nullptr;
                            if (ci_is_non_editable_entity_flag(clean_key, &canon_flag)) {
                                std::string msg = "Flag '" + std::string(canon_flag) +
                                                  "' on idEntity::entityFlags_t is not marked __edit/__def and is ignored with a console warning on spawn.";
                                if (line_is_standalone_stmt) {
                                    std::string sel = std::to_string(line_no);
                                    df_diag_add_fix(out_diags, 2, DF_SEV_WARNING, "CI_DECL_NON_EDITABLE_FLAG",
                                                    rel_path.c_str(), line_no, msg.c_str(),
                                                    "delete_line", rel_path.c_str(), sel.c_str(), "",
                                                    ("Remove non-editable runtime flag '" + std::string(canon_flag) + "'.").c_str());
                                } else {
                                    size_t del_e = (term_ch == ';' && seg_e < raw_line.size()) ? (seg_e + 1) : b;
                                    while (del_e < raw_line.size() && (raw_line[del_e] == ' ' || raw_line[del_e] == '\t')) del_e++;
                                    std::string sel = std::to_string(line_no) + ":" +
                                                      std::to_string(a + 1) + ":" +
                                                      std::to_string(del_e + 1);
                                    df_diag_add_fix(out_diags, 2, DF_SEV_WARNING, "CI_DECL_NON_EDITABLE_FLAG",
                                                    rel_path.c_str(), line_no, msg.c_str(),
                                                    "replace_range", rel_path.c_str(), sel.c_str(), "",
                                                    ("Remove non-editable runtime flag '" + std::string(canon_flag) + "'.").c_str());
                                }
                            }
                        }

                        /* 3. `idRenderParm` (`parm = "..."`, `value = "..."`) capture */
                        if (cur_sid == id_render_parm_sid && !opens_brace_now) {
                            bool wq = false;
                            std::string uval = unquote_rhs(rhs, wq);
                            int c1 = 0, c2 = 0;
                            locate_quoted_val_cols(raw_line, a, b, key_end_col0, c1, c2);
                            if (ck_low == "parm") {
                                cur_b.rp_saw_parm = true;
                                cur_b.rp_parm_name = ci_trim(uval);
                                cur_b.rp_parm_line = line_no;
                                cur_b.rp_parm_col1 = c1;
                                cur_b.rp_parm_col2 = c2;
                            } else if (ck_low == "value") {
                                cur_b.rp_saw_value = true;
                                cur_b.rp_value_raw = uval;
                                cur_b.rp_value_line = line_no;
                                cur_b.rp_value_col1 = c1;
                                cur_b.rp_value_col2 = c2;
                            }
                        }

                        /* 4. Skeleton joint references (`bindToJoint` and `aimPointJoints.item[k].name`) */
                        if (!opens_brace_now && !rhs.empty()) {
                            bool check_joint = false;
                            std::string jlabel;
                            if ((cur_sid == id_bind_info_sid || ck_low == "bindtojoint") && ck_low == "bindtojoint") {
                                check_joint = true;
                                jlabel = "bindInfo.bindToJoint";
                            } else if (cur_sid == id_aim_point_joint_sid && ck_low == "name") {
                                check_joint = true;
                                jlabel = "aimPointJoints." + cur_b.header_key + ".name";
                            }
                            if (check_joint) {
                                bool wq = false;
                                std::string jname = unquote_rhs(rhs, wq);
                                if (wq && !jname.empty()) {
                                    int c1 = 0, c2 = 0;
                                    locate_quoted_val_cols(raw_line, a, b, key_end_col0, c1, c2);
                                    pending_joint_checks.push_back({ jname, jlabel, line_no, c1, c2 });
                                }
                            }
                        }
                    }
                }
            }
        }

        if (opens_brace_now) {
            push_decl_open_brace(line_no, key_tok, had_bang);
        } else if (term_ch == '\0' && !key_tok.empty()) {
            /* Save header key if the opening `{` sits on the next line (Allman brace style) */
            pending_open_key = key_tok;
            pending_open_bang = had_bang;
        }
    };

    size_t pos = 0;
    int line_no = 1;
    while (pos <= len) {
        const char *nl = (pos < len) ? static_cast<const char *>(std::memchr(buf + pos, '\n', len - pos)) : nullptr;
        size_t e = nl ? (size_t)(nl - buf) : len;
        size_t raw_e = (e > pos && buf[e - 1] == '\r') ? (e - 1) : e;
        std::string raw_line(buf + pos, raw_e - pos);

        /* Build index-aligned `clean_line` (replacing block comments with spaces so columns match `raw_line`) */
        std::string clean_line(raw_line.size(), ' ');
        bool in_q = false;
        size_t clean_end = raw_line.size();
        for (size_t i = 0; i < raw_line.size(); i++) {
            char c = raw_line[i];
            if (in_blk_cmt) {
                if (c == '*' && i + 1 < raw_line.size() && raw_line[i + 1] == '/') {
                    in_blk_cmt = false;
                    i++;
                }
                continue;
            }
            if (in_q) {
                clean_line[i] = c;
                if (c == '\\' && i + 1 < raw_line.size()) {
                    clean_line[i + 1] = raw_line[i + 1];
                    i++;
                    continue;
                }
                if (c == '"') in_q = false;
                continue;
            }
            if (c == '/' && i + 1 < raw_line.size() && raw_line[i + 1] == '/') {
                clean_end = i;
                break;
            }
            if (c == '/' && i + 1 < raw_line.size() && raw_line[i + 1] == '*') {
                in_blk_cmt = true;
                blk_cmt_line = line_no;
                i++;
                continue;
            }
            if (c == '"') in_q = true;
            clean_line[i] = c;
        }
        clean_line.resize(clean_end);

        if (in_q) {
            if (out_has_structural_err) *out_has_structural_err = true;
            df_diag_add_fix(out_diags, 1, DF_SEV_ERROR, "CI_UNCLOSED_STRING", rel_path.c_str(), line_no,
                            "Unclosed string literal on line.",
                            "append_line_quote", rel_path.c_str(), std::to_string(line_no).c_str(), "\"",
                            "Close string literal with '\"'.");
        }

        /* Count non-quoted braces & semicolons to detect single-statement lines vs compound single-line blocks */
        int line_delims = 0;
        int line_braces = 0;
        {
            bool q = false;
            for (size_t i = 0; i < clean_line.size(); i++) {
                char c = clean_line[i];
                if (q) {
                    if (c == '\\' && i + 1 < clean_line.size()) { i++; continue; }
                    if (c == '"') q = false;
                    continue;
                }
                if (c == '"') { q = true; continue; }
                if (c == '{' || c == '}') { line_braces++; line_delims++; }
                else if (c == ';') line_delims++;
            }
        }
        bool standalone_stmt = (line_braces == 0 && line_delims <= 1);

        /* Segment line at `{`, `}`, and `;` outside string literals */
        size_t seg_start = 0;
        bool q = false;
        for (size_t i = 0; i < clean_line.size(); i++) {
            char c = clean_line[i];
            if (q) {
                if (c == '\\' && i + 1 < clean_line.size()) { i++; continue; }
                if (c == '"') q = false;
                continue;
            }
            if (c == '"') { q = true; continue; }

            if (c == '{') {
                process_decl_segment(line_no, raw_line, clean_line, seg_start, i, '{', false);
                seg_start = i + 1;
            } else if (c == ';') {
                /* Check if anything non-whitespace follows `;` on this line */
                bool more_on_line = false;
                for (size_t k = i + 1; k < clean_line.size(); k++) {
                    if (!std::isspace((unsigned char)clean_line[k])) { more_on_line = true; break; }
                }
                process_decl_segment(line_no, raw_line, clean_line, seg_start, i, ';', standalone_stmt && !more_on_line);
                seg_start = i + 1;
            } else if (c == '}') {
                process_decl_segment(line_no, raw_line, clean_line, seg_start, i, ';', false);
                seg_start = i + 1;

                if (bstack.empty()) {
                    if (out_has_structural_err) *out_has_structural_err = true;
                    df_diag_add(out_diags, 1, DF_SEV_ERROR, "CI_UNMATCHED_CLOSE_BRACE",
                                rel_path.c_str(), line_no, "Unmatched closing '}' brace.");
                } else {
                    OpenBrace closed = std::move(bstack.back());
                    bstack.pop_back();
                    if (active_anim_depth > 0 && (int)bstack.size() < active_anim_depth) {
                        active_anim_clip.clear();
                        active_anim_depth = -1;
                    }
                    validate_closed_render_parm_item(closed);
                    validate_closed_idlist_block(closed, line_no);
                }
            }
        }
        if (seg_start < clean_line.size()) {
            process_decl_segment(line_no, raw_line, clean_line, seg_start, clean_line.size(), '\0', standalone_stmt);
        }

        if (!nl) break;
        pos = e + 1;
        line_no++;
    }

    /* Evaluate deferred skeleton joint checks once full entity model / inheritance is known */
    if (!pending_joint_checks.empty()) {
        std::string resolved_model = active_model_path;
        if (resolved_model.empty() && !active_inherit_decl.empty()) {
            std::shared_lock<std::shared_mutex> rlk;
            if (ctx) rlk = std::shared_lock<std::shared_mutex>(ctx->mu);
            resolved_model = ci_resolve_inherited_entity_model(ctx, active_inherit_decl);
        }

        if (!resolved_model.empty() && is_static_zero_joint_model_path(resolved_model)) {
            for (const auto &jc : pending_joint_checks) {
                std::string msg = "Joint '" + jc.joint_name + "' on `" + jc.field_label +
                                  "` targets static mesh '" + resolved_model +
                                  "' (0 skeleton joints); DOOM 2016 cannot bind to static .lwo/.bmodel geometry.";
                df_diag_add(out_diags, 3, DF_SEV_WARNING, "CI_DECL_STATIC_MODEL_JOINT",
                            rel_path.c_str(), jc.line, msg.c_str());
            }
        } else {
            RigSymbolSet rig;
            bool have_rig = false;
            if (!resolved_model.empty()) {
                have_rig = ci_extract_rig_symbols(ctx, resolved_model, rig) && !rig.joints.empty();
            }
            if (!have_rig && resolved_model.empty() && ctx) {
                std::string fb_rig;
                {
                    std::shared_lock<std::shared_mutex> rlk(ctx->mu);
                    for (const std::string &f : ctx->mod_files) {
                        if (ci_ends_with_ci(f, ".md6.decl") || ci_ends_with_ci(f, ".md6def") ||
                            ci_ends_with_ci(f, ".bmd6skl") || ci_ends_with_ci(f, ".md6rig")) {
                            fb_rig = f;
                            break;
                        }
                    }
                }
                if (!fb_rig.empty()) {
                    have_rig = ci_extract_rig_symbols(ctx, fb_rig, rig) && !rig.joints.empty();
                }
            }

            if (have_rig && !rig.joints.empty()) {
                for (const auto &jc : pending_joint_checks) {
                    bool found_jt = false;
                    for (const auto &jt : rig.joints) {
                        if (_stricmp(jt.name.c_str(), jc.joint_name.c_str()) == 0) {
                            found_jt = true;
                            break;
                        }
                    }
                    if (!found_jt) {
                        for (const auto &tg : rig.tags) {
                            if (_stricmp(tg.name.c_str(), jc.joint_name.c_str()) == 0) {
                                found_jt = true;
                                break;
                            }
                        }
                    }
                    if (!found_jt) {
                        std::string best;
                        int best_d = 5;
                        for (const auto &jt : rig.joints) {
                            int d = ci_levenshtein(jc.joint_name, jt.name, 4);
                            if (d < best_d) { best_d = d; best = jt.name; }
                        }
                        std::string rig_label = !rig.skel_path.empty() ? rig.skel_path : rig.rig_path;
                        std::string msg = "Joint '" + jc.joint_name + "' on `" + jc.field_label +
                                          "` is not in skeleton '" + rig_label + "' (" +
                                          std::to_string(rig.joints.size()) + " joints)" +
                                          (best.empty() ? "." : ("; did you mean '" + best + "'?"));
                        if (!best.empty() && jc.col1 >= 1 && jc.col2 >= jc.col1) {
                            std::string sel = std::to_string(jc.line) + ":" +
                                              std::to_string(jc.col1) + ":" +
                                              std::to_string(jc.col2);
                            df_diag_add_fix(out_diags, 3, DF_SEV_WARNING, "CI_DECL_UNKNOWN_JOINT",
                                            rel_path.c_str(), jc.line, msg.c_str(),
                                            "replace_range", rel_path.c_str(), sel.c_str(), best.c_str(),
                                            ("Replace joint with '" + best + "'.").c_str());
                        } else {
                            df_diag_add(out_diags, 3, DF_SEV_WARNING, "CI_DECL_UNKNOWN_JOINT",
                                        rel_path.c_str(), jc.line, msg.c_str());
                        }
                    }
                }
            }
        }
    }

    if (in_blk_cmt) {
        if (out_has_structural_err) *out_has_structural_err = true;
        df_diag_add(out_diags, 1, DF_SEV_ERROR, "CI_UNCLOSED_COMMENT",
                    rel_path.c_str(), blk_cmt_line, "Unclosed '/*' block comment.");
    }
    if (!bstack.empty()) {
        if (out_has_structural_err) *out_has_structural_err = true;
        std::string pad;
        for (size_t i = 0; i < bstack.size(); i++) pad += "\n}";
        df_diag_add_fix(out_diags, 1, DF_SEV_ERROR, "CI_UNCLOSED_BRACE",
                        rel_path.c_str(), bstack.back().line,
                        "Unclosed '{' block; missing closing '}'.",
                        "append_text", rel_path.c_str(), "", pad.c_str(),
                        "Append missing closing '}' brace.");
    }
}

static void lint_lua_fast(df_code_intel_ctx_t *ctx,
                          const std::string &rel_path,
                          const char *buf,
                          size_t len,
                          df_diag_list_t *out_diags)
{
    const GlobalSchema &gs = global_schema();
    std::string full_txt(buf, len);

    /* 1. Embedded Lua 5.4 in-memory syntax check (< 0.25 ms) */
    lua_State *L = luaL_newstate();
    if (L) {
        std::string chunk = "=" + rel_path;
        int rc = luaL_loadbufferx(L, buf, len, chunk.c_str(), "t");
        if (rc != LUA_OK) {
            const char *m = lua_tostring(L, -1);
            std::string err = m ? m : "Lua syntax error";
            int err_line = 1;
            size_t c1 = err.find(':');
            if (c1 != std::string::npos) {
                size_t c2 = err.find(':', c1 + 1);
                if (c2 != std::string::npos) {
                    err_line = std::max(1, std::atoi(err.substr(c1 + 1, c2 - c1 - 1).c_str()));
                    err = ci_trim(err.substr(c2 + 1));
                }
            }
            bool unclosed_str = (err.find("unfinished string") != std::string::npos);
            df_diag_add(out_diags, 1, DF_SEV_ERROR,
                        unclosed_str ? "CI_UNCLOSED_STRING" : "CI_LUA_SYNTAX_ERROR",
                        rel_path.c_str(), err_line, err.c_str());
        }
        lua_close(L);
    }

    /* 2. Check `api = 1` header in `scripts/*.lua` (excluding `scripts/lib/*.lua` library modules) */
    std::string rel_low = ci_lower(rel_path);
    bool is_entry_script = (ci_starts_with(rel_low, "scripts/") && !ci_starts_with(rel_low, "scripts/lib/"));
    bool found_api_1 = false;

    /* 3. Single-pass line scan for `api = 1` and `CLIENT` hook -> `SERVER`-only call realm mismatches */
    int block_depth = 0;
    int client_hook_depth = -1;
    std::string active_client_hook;
    int host_guard_depth = -1;

    auto count_lua_depth_delta = [](const std::string &code_line) -> int {
        int delta = 0;
        bool in_q = false;
        char qc = '"';
        for (size_t i = 0; i < code_line.size(); i++) {
            char c = code_line[i];
            if (in_q) {
                if (c == '\\' && i + 1 < code_line.size()) { i++; continue; }
                if (c == qc) in_q = false;
                continue;
            }
            if (c == '-' && i + 1 < code_line.size() && code_line[i + 1] == '-') break;
            if (c == '"' || c == '\'') { in_q = true; qc = c; continue; }
            if (ci_is_lua_ident_ch(c)) {
                size_t j = i;
                while (j < code_line.size() && ci_is_lua_ident_ch(code_line[j])) j++;
                std::string w = code_line.substr(i, j - i);
                if (w == "function" || w == "if" || w == "for" || w == "while" || w == "repeat") {
                    delta++;
                } else if (w == "do") {
                    /* Only count standalone `do`, not `while ... do` or `for ... do` on same line */
                    std::string before = ci_trim(code_line.substr(0, i));
                    if (!ci_starts_with(before, "for ") && !ci_starts_with(before, "while ") &&
                        before.find(" for ") == std::string::npos && before.find(" while ") == std::string::npos) {
                        delta++;
                    }
                } else if (w == "end" || w == "until") {
                    delta--;
                }
                i = j - 1;
            }
        }
        return delta;
    };

    size_t pos = 0;
    int line_no = 1;
    while (pos <= len) {
        const char *nl = (pos < len) ? static_cast<const char *>(std::memchr(buf + pos, '\n', len - pos)) : nullptr;
        size_t e = nl ? (size_t)(nl - buf) : len;
        size_t raw_e = (e > pos && buf[e - 1] == '\r') ? (e - 1) : e;
        std::string raw_line(buf + pos, raw_e - pos);

        /* Strip trailing `--` comment outside quotes */
        std::string code = raw_line;
        {
            bool q = false;
            char qc = '"';
            for (size_t i = 0; i < code.size(); i++) {
                if (q) {
                    if (code[i] == '\\' && i + 1 < code.size()) { i++; continue; }
                    if (code[i] == qc) q = false;
                } else {
                    if (code[i] == '"' || code[i] == '\'') { q = true; qc = code[i]; }
                    else if (code[i] == '-' && i + 1 < code.size() && code[i + 1] == '-') {
                        code.erase(i);
                        break;
                    }
                }
            }
        }
        std::string t = ci_trim(code);

        if (!found_api_1 && ci_starts_with(t, "api")) {
            size_t eq = t.find('=');
            if (eq != std::string::npos && ci_trim(t.substr(0, eq)) == "api") {
                std::string rv = ci_trim(t.substr(eq + 1));
                if (!rv.empty() && rv[0] == '1') found_api_1 = true;
            }
        }

        /* Detect entering a `CLIENT` hook (`on.hud_paint`, `on.camera`, `on.hud_draw`, `on.client_tick`, etc.) */
        if (client_hook_depth < 0) {
            size_t on_p = t.find("on.");
            if (on_p != std::string::npos && (on_p == 0 || !ci_is_lua_ident_ch(t[on_p - 1]))) {
                size_t hs = on_p + 3, he = hs;
                while (he < t.size() && ci_is_lua_ident_ch(t[he])) he++;
                std::string hname = ci_lower(t.substr(hs, he - hs));
                bool is_client_h = (hname == "hud_paint" || hname == "hud_draw" || hname == "camera" ||
                                    hname == "client_tick" || ci_starts_with(hname, "ui_") ||
                                    ci_starts_with(hname, "hud_"));
                if (!is_client_h) {
                    auto hit = gs.lua_hook_by_low.find(hname);
                    if (hit != gs.lua_hook_by_low.end() && gs.lua_callables[hit->second].realm == "CLIENT") {
                        is_client_h = true;
                    }
                }
                if (is_client_h && t.find("function", he) != std::string::npos) {
                    client_hook_depth = block_depth + 1;
                    active_client_hook = "on." + hname;
                }
            }
        }

        /* Track `if net.is_host() then` guard */
        if (host_guard_depth < 0 && t.find("net.is_host()") != std::string::npos && ci_starts_with(t, "if ")) {
            if (t.find(" end") == std::string::npos) {
                host_guard_depth = block_depth + 1;
            }
        }

        /* Check calls on this line when inside a CLIENT hook and NOT guarded by `net.is_host()` */
        if (client_hook_depth > 0 && host_guard_depth < 0 &&
            t.find("net.is_host()") == std::string::npos && !t.empty()) {
            for (size_t i = 0; i < t.size(); i++) {
                if (t[i] == '(' && i > 0) {
                    size_t ce = i;
                    size_t cs = ce;
                    while (cs > 0 && (ci_is_lua_ident_ch(t[cs - 1]) || t[cs - 1] == '.' || t[cs - 1] == ':')) cs--;
                    std::string callee = t.substr(cs, ce - cs);
                    if (callee.find_first_of(".:") != std::string::npos && !ci_starts_with(callee, "on.")) {
                        std::string prefix_slice = full_txt.substr(0, pos);
                        const CiLuaCallable *resolved = nullptr;
                        std::string cl = ci_lower(callee);
                        auto dit = gs.lua_callable_by_expr_low.find(cl);
                        if (dit != gs.lua_callable_by_expr_low.end()) {
                            resolved = &gs.lua_callables[dit->second];
                        } else {
                            size_t sep = callee.find_first_of(".:");
                            std::string recv = callee.substr(0, sep);
                            std::string mem = ci_lower(callee.substr(sep + 1));
                            std::string rtype = ci_infer_lua_receiver_type(ctx, prefix_slice, prefix_slice.size(), recv, nullptr, callee[sep]);
                            auto find_in = [&](const std::vector<size_t> &vec) -> const CiLuaCallable * {
                                for (size_t ci : vec) {
                                    if (ci_lower(gs.lua_callables[ci].name) == mem) return &gs.lua_callables[ci];
                                }
                                return nullptr;
                            };
                            if (ci_starts_with(rtype, "kind:")) {
                                auto kit = gs.lua_kind_members.find(rtype.substr(5));
                                if (kit != gs.lua_kind_members.end()) resolved = find_in(kit->second);
                            } else if (ci_starts_with(rtype, "kit:")) {
                                auto kit = gs.lua_kit_by_low.find(ci_lower(rtype.substr(4)));
                                if (kit != gs.lua_kit_by_low.end()) resolved = find_in(gs.lua_kits[kit->second].root_callables);
                            } else if (ci_starts_with(rtype, "ns:")) {
                                auto nit = gs.lua_ns_members.find(ci_lower(rtype.substr(3)));
                                if (nit != gs.lua_ns_members.end()) resolved = find_in(nit->second);
                            }
                        }
                        if (resolved && resolved->is_server_only()) {
                            std::string msg = "Host-authoritative `SERVER` API `" + callee +
                                              "` called inside `CLIENT` hook `" + active_client_hook +
                                              "`; guard with `if net.is_host() then ... end` or send an RPC.";
                            std::string wrapped = "if net.is_host() then " + t + " end";
                            df_diag_add_fix(out_diags, 6, DF_SEV_ERROR, "CI_LUA_REALM_MISMATCH",
                                            rel_path.c_str(), line_no, msg.c_str(),
                                            "wrap_host_guard", rel_path.c_str(),
                                            std::to_string(line_no).c_str(), wrapped.c_str(),
                                            "Guard host-only call with `if net.is_host() then ... end`.");
                            break;
                        }
                    }
                }
            }
        }

        /* Check unit-slice asset reference string literals in owns("..."), uses("..."),
         * on.spawn("..."), and entity.spawn("...") against mod + stock DOOM 2016 assets */
        if (!t.empty()) {
            static const char *const k_asset_calls[] = {
                "owns", "uses", "on.spawn", "entity.spawn"
            };
            for (const char * fn : k_asset_calls) {
                size_t fn_len = std::strlen(fn);
                size_t search_from = 0;
                while ((search_from = raw_line.find(fn, search_from)) != std::string::npos) {
                    /* Ensure comment hasn't started before `search_from` */
                    if (search_from >= code.size()) break;
                    bool left_bound = (search_from == 0 ||
                                       (!ci_is_lua_ident_ch(raw_line[search_from - 1]) &&
                                        raw_line[search_from - 1] != '.' &&
                                        raw_line[search_from - 1] != ':'));
                    size_t p_open = search_from + fn_len;
                    while (p_open < code.size() && (code[p_open] == ' ' || code[p_open] == '\t')) p_open++;
                    if (left_bound && p_open < code.size() && (code[p_open] == '(' || code[p_open] == '"' || code[p_open] == '\'')) {
                        size_t arg_p = (code[p_open] == '(') ? (p_open + 1) : p_open;
                        while (arg_p < code.size() && (code[arg_p] == ' ' || code[arg_p] == '\t')) arg_p++;
                        if (arg_p < code.size() && (code[arg_p] == '"' || code[arg_p] == '\'')) {
                            char qc = code[arg_p];
                            size_t q_end = arg_p + 1;
                            bool escaped = false;
                            while (q_end < code.size()) {
                                if (code[q_end] == '\\' && q_end + 1 < code.size()) {
                                    escaped = true;
                                    q_end += 2;
                                    continue;
                                }
                                if (code[q_end] == qc) break;
                                q_end++;
                            }
                            if (q_end < code.size() && code[q_end] == qc && !escaped) {
                                /* Check that the string literal is a constant (not concatenated via `..`) */
                                size_t after_q = q_end + 1;
                                while (after_q < code.size() && (code[after_q] == ' ' || code[after_q] == '\t')) after_q++;
                                bool is_concat = (after_q + 1 < code.size() && code[after_q] == '.' && code[after_q + 1] == '.');
                                std::string lit = code.substr(arg_p + 1, q_end - arg_p - 1);
                                if (!is_concat && !lit.empty() && lit.find('%') == std::string::npos) {
                                    std::string nearest_mod;
                                    bool known = false;
                                    {
                                        std::shared_lock<std::shared_mutex> rlk;
                                        if (ctx) rlk = std::shared_lock<std::shared_mutex>(ctx->mu);
                                        known = ci_is_known_stock_or_mod_asset(ctx, lit, &nearest_mod);
                                    }
                                    if (!known) {
                                        std::string msg = "Asset reference '" + lit + "' in `" + std::string(fn) +
                                                          "(...)` does not match any mod or stock DOOM 2016 asset" +
                                                          (nearest_mod.empty() ? "." : ("; did you mean '" + nearest_mod + "'?"));
                                        if (!nearest_mod.empty()) {
                                            std::string sel = std::to_string(line_no) + ":" +
                                                              std::to_string(arg_p + 2) + ":" +
                                                              std::to_string(q_end + 1);
                                            df_diag_add_fix(out_diags, 4, DF_SEV_WARNING, "CI_LUA_UNKNOWN_ASSET_REF",
                                                            rel_path.c_str(), line_no, msg.c_str(),
                                                            "replace_range", rel_path.c_str(), sel.c_str(), nearest_mod.c_str(),
                                                            ("Replace asset reference with '" + nearest_mod + "'.").c_str());
                                        } else {
                                            df_diag_add(out_diags, 4, DF_SEV_WARNING, "CI_LUA_UNKNOWN_ASSET_REF",
                                                        rel_path.c_str(), line_no, msg.c_str());
                                        }
                                    }
                                }
                            }
                        }
                    }
                    search_from += fn_len;
                }
            }
        }

        block_depth += count_lua_depth_delta(t);
        if (block_depth < 0) block_depth = 0;
        if (host_guard_depth > 0 && block_depth < host_guard_depth) host_guard_depth = -1;
        if (client_hook_depth > 0 && block_depth < client_hook_depth) {
            client_hook_depth = -1;
            active_client_hook.clear();
        }

        if (!nl) break;
        pos = e + 1;
        line_no++;
    }

    if (is_entry_script && !found_api_1) {
        df_diag_add_fix(out_diags, 5, DF_SEV_ERROR, "CI_LUA_MISSING_API_HEADER",
                        rel_path.c_str(), 1,
                        "Entry Lua script under `scripts/` is missing `api = 1` version header.",
                        "prepend_text", rel_path.c_str(), "1", "api = 1\n",
                        "Prepend `api = 1` header.");
    }
}

static void lint_json_fast(const std::string &rel_path, const char *buf, size_t len, df_diag_list_t *out_diags)
{
    char err[256] = {0};
    df_jval_t *root = df_json_parse(buf, len, err, sizeof(err));
    if (!root) {
        int err_line = 1;
        const char *lp = std::strstr(err, "line ");
        if (lp) err_line = std::max(1, std::atoi(lp + 5));
        df_diag_add(out_diags, 1, DF_SEV_ERROR, "CI_JSON_SYNTAX_ERROR",
                    rel_path.c_str(), err_line, err[0] ? err : "Invalid JSON syntax.");
        return;
    }
    df_json_free(root);
}

static void lint_fga_fast(const std::string &rel_path, const char *buf, size_t len, df_diag_list_t *out_diags)
{
    /* Stream tokens (comma or whitespace separated) with 1-based line numbers, skipping # and // comments */
    struct FgaNumTok {
        double val = 0.0;
        bool is_int = false;
        bool valid = false;
        int line = 1;
    };
    std::vector<FgaNumTok> header_toks;
    header_toks.reserve(9);
    size_t vector_float_count = 0;
    int bad_float_line = 0;
    int last_tok_line = 1;

    int line_no = 1;
    size_t i = 0;
    while (i < len) {
        char c = buf[i];
        if (c == '\n') { line_no++; i++; continue; }
        if (c == '\r' || c == ' ' || c == '\t' || c == ',') { i++; continue; }
        if (c == '#' || (c == '/' && i + 1 < len && buf[i + 1] == '/')) {
            while (i < len && buf[i] != '\n') i++;
            continue;
        }
        size_t ts = i;
        while (i < len && buf[i] != ',' && buf[i] != ' ' && buf[i] != '\t' && buf[i] != '\r' && buf[i] != '\n') {
            if (buf[i] == '#' || (buf[i] == '/' && i + 1 < len && buf[i + 1] == '/')) break;
            i++;
        }
        std::string raw(buf + ts, i - ts);
        char *ep = nullptr;
        double dv = std::strtod(raw.c_str(), &ep);
        bool ok_num = (ep && *ep == '\0' && std::isfinite(dv));
        last_tok_line = line_no;

        if (header_toks.size() < 9) {
            FgaNumTok nt;
            nt.val = dv;
            nt.valid = ok_num;
            nt.line = line_no;
            if (ok_num) {
                char *iep = nullptr;
                long lv = std::strtol(raw.c_str(), &iep, 10);
                nt.is_int = (iep && *iep == '\0' && (double)lv == dv);
            }
            header_toks.push_back(nt);
        } else {
            if (!ok_num && bad_float_line == 0) bad_float_line = line_no;
            vector_float_count++;
        }
    }

    if (header_toks.size() < 3 ||
        !header_toks[0].valid || !header_toks[1].valid || !header_toks[2].valid ||
        !header_toks[0].is_int || !header_toks[1].is_int || !header_toks[2].is_int ||
        header_toks[0].val < 1.0 || header_toks[0].val > 128.0 ||
        header_toks[1].val < 1.0 || header_toks[1].val > 128.0 ||
        header_toks[2].val < 1.0 || header_toks[2].val > 128.0) {
        int eln = header_toks.empty() ? 1 : header_toks[0].line;
        df_diag_add(out_diags, 1, DF_SEV_ERROR, "CI_FGA_HEADER_INVALID",
                    rel_path.c_str(), eln,
                    "FGA vector field header requires positive integer grid dimensions resX, resY, resZ in 1..128.");
        return;
    }

    if (header_toks.size() < 9 ||
        !header_toks[3].valid || !header_toks[4].valid || !header_toks[5].valid ||
        !header_toks[6].valid || !header_toks[7].valid || !header_toks[8].valid ||
        !(header_toks[3].val < header_toks[6].val &&
          header_toks[4].val < header_toks[7].val &&
          header_toks[5].val < header_toks[8].val)) {
        int eln = header_toks.size() >= 4 ? header_toks[3].line : 1;
        df_diag_add(out_diags, 1, DF_SEV_ERROR, "CI_FGA_HEADER_INVALID",
                    rel_path.c_str(), eln,
                    "FGA vector field AABB bounds require 6 finite floats with minAABB < maxAABB on X, Y, and Z.");
        return;
    }

    size_t rx = (size_t)header_toks[0].val;
    size_t ry = (size_t)header_toks[1].val;
    size_t rz = (size_t)header_toks[2].val;
    size_t expected_tuples = rx * ry * rz;
    size_t expected_floats = expected_tuples * 3;
    if (bad_float_line != 0 || vector_float_count != expected_floats) {
        char msg[256];
        std::snprintf(msg, sizeof(msg),
                      "FGA vector count mismatch for %zux%zux%zu grid: expected %zu 3-float tuples (%zu floats), found %zu floats.",
                      rx, ry, rz, expected_tuples, expected_floats, vector_float_count);
        df_diag_add(out_diags, 2, DF_SEV_ERROR, "CI_FGA_COUNT_MISMATCH",
                    rel_path.c_str(), bad_float_line ? bad_float_line : last_tok_line, msg);
    }
}

} /* namespace dfci */

/* =========================================================================
 * Public C Entry Points (ResolveDef, RigSymbols, LintFast, ApplyFix)
 * ========================================================================= */

extern "C" char *df_code_intel_rig_symbols_json(df_code_intel_ctx_t *ctx,
                                                const char *rig_or_decl_rel_path)
{
    dfci::RigSymbolSet set;
    bool ok = dfci::ci_extract_rig_symbols(ctx, rig_or_decl_rel_path ? rig_or_decl_rel_path : "", set);

    df_jbuf_t b;
    df_jbuf_init(&b);
    df_jbuf_raw(&b, "{\"ok\":"); df_jbuf_bool(&b, ok ? 1 : 0);
    df_jbuf_raw(&b, ",\"rigPath\":"); df_jbuf_str(&b, set.rig_path.c_str());
    df_jbuf_raw(&b, ",\"meshPath\":"); df_jbuf_str(&b, set.mesh_path.c_str());
    df_jbuf_raw(&b, ",\"skeletonPath\":"); df_jbuf_str(&b, set.skel_path.c_str());
    df_jbuf_printf(&b, ",\"crc\":%u,\"joints\":[", (unsigned)set.crc);
    for (size_t i = 0; i < set.joints.size(); i++) {
        const auto &j = set.joints[i];
        if (i) df_jbuf_raw(&b, ",");
        df_jbuf_raw(&b, "{\"name\":"); df_jbuf_str(&b, j.name.c_str());
        df_jbuf_printf(&b, ",\"index\":%d,\"parent\":%d,\"parentName\":", j.index, j.parent);
        df_jbuf_str(&b, j.parent_name.c_str());
        df_jbuf_raw(&b, "}");
    }
    df_jbuf_raw(&b, "],\"tags\":[");
    for (size_t i = 0; i < set.tags.size(); i++) {
        const auto &t = set.tags[i];
        if (i) df_jbuf_raw(&b, ",");
        df_jbuf_raw(&b, "{\"name\":"); df_jbuf_str(&b, t.name.c_str());
        df_jbuf_raw(&b, ",\"parent\":"); df_jbuf_str(&b, t.parent.c_str());
        df_jbuf_printf(&b, ",\"line\":%d}", t.line);
    }
    df_jbuf_raw(&b, "],\"submeshes\":[");
    for (size_t i = 0; i < set.submeshes.size(); i++) {
        const auto &sm = set.submeshes[i];
        if (i) df_jbuf_raw(&b, ",");
        df_jbuf_raw(&b, "{\"name\":"); df_jbuf_str(&b, sm.name.c_str());
        df_jbuf_raw(&b, ",\"material\":"); df_jbuf_str(&b, sm.material.c_str());
        df_jbuf_printf(&b, ",\"verts\":%u,\"tris\":%u}", sm.verts, sm.tris);
    }
    df_jbuf_raw(&b, "],\"clips\":[");
    for (size_t i = 0; i < set.clips.size(); i++) {
        const auto &cl = set.clips[i];
        if (i) df_jbuf_raw(&b, ",");
        df_jbuf_raw(&b, "{\"alias\":"); df_jbuf_str(&b, cl.alias.c_str());
        df_jbuf_raw(&b, ",\"path\":"); df_jbuf_str(&b, cl.path.c_str());
        df_jbuf_printf(&b, ",\"numFrames\":%d,\"fps\":%d}", cl.num_frames, cl.fps);
    }
    df_jbuf_raw(&b, "]}");
    return b.p ? b.p : dfci::ci_strdup("{\"ok\":false,\"joints\":[],\"tags\":[],\"submeshes\":[],\"clips\":[]}");
}

extern "C" char *df_code_intel_resolve_def_json(df_code_intel_ctx_t *ctx,
                                                const char *rel_path,
                                                const char *buffer_text,
                                                int line_1based,
                                                int col_1based)
{
    const dfci::GlobalSchema &gs = dfci::global_schema();
    std::string rel = rel_path ? dfci::ci_to_forward(rel_path) : "";
    std::string ext = dfci::ci_file_ext_low(rel);
    const char *buf = buffer_text ? buffer_text : "";
    size_t len = std::strlen(buf);

    if (line_1based < 1) line_1based = 1;
    if (col_1based < 1) col_1based = 1;

    /* Locate current line */
    size_t pos = 0;
    int cur_l = 1;
    while (cur_l < line_1based && pos < len) {
        const char *nl = static_cast<const char *>(std::memchr(buf + pos, '\n', len - pos));
        if (!nl) { pos = len; break; }
        pos = (size_t)(nl - buf) + 1;
        cur_l++;
    }
    const char *nl = (pos < len) ? static_cast<const char *>(std::memchr(buf + pos, '\n', len - pos)) : nullptr;
    size_t le = nl ? (size_t)(nl - buf) : len;
    if (le > pos && buf[le - 1] == '\r') le--;
    std::string ln(buf + pos, le - pos);
    size_t col0 = std::min<size_t>((size_t)(col_1based - 1), ln.size());

    auto make_def_json = [](const char *kind, const std::string &rpath, const std::string &spath,
                            const std::string &nid, const std::string &vsk,
                            int target_line, int target_col, bool can_override) -> char * {
        df_jbuf_t b;
        df_jbuf_init(&b);
        df_jbuf_raw(&b, "{\"ok\":true,\"targetKind\":"); df_jbuf_str(&b, kind);
        df_jbuf_raw(&b, ",\"relPath\":"); df_jbuf_str(&b, rpath.c_str());
        df_jbuf_raw(&b, ",\"stockPath\":"); df_jbuf_str(&b, spath.c_str());
        df_jbuf_raw(&b, ",\"nodeId\":"); df_jbuf_str(&b, nid.c_str());
        df_jbuf_raw(&b, ",\"vscriptKind\":"); df_jbuf_str(&b, vsk.c_str());
        df_jbuf_printf(&b, ",\"line\":%d,\"col\":%d,\"canOverride\":", target_line, target_col);
        df_jbuf_bool(&b, can_override ? 1 : 0);
        df_jbuf_raw(&b, "}");
        return b.p;
    };

    /* 1. Visual-Node marker (`-- @df:node <id>`, `// @df:section <id>`, `// @df:brush <id>`) */
    for (const char *marker : { "@df:node ", "@df:section ", "@df:brush " }) {
        size_t mp = ln.find(marker);
        if (mp != std::string::npos) {
            std::string nid = dfci::ci_trim(ln.substr(mp + std::strlen(marker)));
            size_t sp = nid.find_first_of(" \t\r\n");
            if (sp != std::string::npos) nid = nid.substr(0, sp);
            if (!nid.empty()) {
                std::string sidecar_rel;
                std::string vsk = "logic";
                if (ctx) {
                    std::shared_lock<std::shared_mutex> rlk(ctx->mu);
                    std::string rlow = dfci::ci_lower(rel);
                    for (const auto &sm : ctx->sourcemaps) {
                        if (sm.output_rel == rlow || sm.node_ranges.count(nid)) {
                            sidecar_rel = sm.sidecar_rel;
                            vsk = sm.kind;
                            break;
                        }
                    }
                }
                return make_def_json("visual_node", sidecar_rel, "", nid, vsk, line_1based, 1, true);
            }
        }
    }

    /* 2. Quoted asset / decl / `require("...")` path */
    bool in_q = false;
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
                in_q = true;
                quoted = dfci::ci_to_forward(ln.substr(i + 1, j - i - 1));
                break;
            }
            i = j;
        }
    }

    /* Also support unquoted `materials/...` on Valve-220 `.map` brush lines */
    if (!in_q && ext == ".map") {
        size_t ws = col0, we = col0;
        while (ws > 0 && !std::isspace((unsigned char)ln[ws - 1])) ws--;
        while (we < ln.size() && !std::isspace((unsigned char)ln[we])) we++;
        std::string tok = ln.substr(ws, we - ws);
        if (dfci::ci_starts_with_ci(tok, "materials/")) {
            in_q = true;
            quoted = dfci::ci_to_forward(tok);
        }
    }

    if (in_q && !quoted.empty()) {
        if (dfci::ci_starts_with_ci(quoted, "#str_")) {
            std::string klow = dfci::ci_lower(quoted);
            if (ctx) {
                std::shared_lock<std::shared_mutex> rlk(ctx->mu);
                auto sit = ctx->mod_string_by_low.find(klow);
                if (sit != ctx->mod_string_by_low.end() && sit->second < ctx->mod_strings.size()) {
                    const auto &se = ctx->mod_strings[sit->second];
                    return make_def_json("mod_file", se.rel_path, "", "", "", se.line, 1, true);
                }
            }
            if (gs.builtin_snap_string_by_low.count(klow)) {
                return make_def_json("stock_asset", "", "strings/english.lang", "", "", 1, 1, false);
            }
        }

        while (!quoted.empty() && quoted.front() == '/') quoted.erase(0, 1);
        std::string qlow = dfci::ci_lower(quoted);

        /* 2A. Mod-local file or Rule-46 shorthand match (`targetKind: "mod_file"`) */
        if (ctx && !ctx->mod_dir.empty()) {
            std::shared_lock<std::shared_mutex> rlk(ctx->mu);
            std::vector<std::string> cands = {
                qlow,
                qlow + ".decl",
                qlow + ".def",
                qlow + ".m2",
                qlow + ".af",
                qlow + ".aweb",
                qlow + ".md6def",
                qlow + ".prt",
                qlow + ".fx",
                qlow + ".env",
                qlow + ".cloth",
                qlow + ".break",
                qlow + ".skin",
                qlow + ".sndshd",
                qlow + ".vset",
                qlow + ".tdef",
                qlow + ".ebolt",
                qlow + ".flare",
                qlow + ".ribbon",
                qlow + ".vo",
                qlow + ".walkik",
                qlow + ".vmtr",
                qlow + ".md6rig",
                qlow + ".md6.decl",
                qlow + ".lua",
                "scripts/" + qlow + ".lua",
                "scripts/lib/" + qlow + ".lua",
                "entities/" + qlow + ".decl",
                "weapons/" + qlow + ".decl",
                "materials/" + qlow + ".decl",
                "materials/" + qlow + ".m2",
                "meshes/" + qlow + ".md6.decl",
                "meshes/" + qlow + ".md6def",
                "meshes/" + qlow + ".bmd6model",
                "meshes/" + qlow + ".bmodel",
                "sounds/" + qlow + ".decl",
                "effects/" + qlow + ".decl",
                "environments/" + qlow + ".decl",
                "wounds/" + qlow + ".decl",
                "decls/entitydef/" + qlow + ".decl",
                "decls/entitydef/" + qlow + ".def",
                "decls/weapon/" + qlow + ".decl",
                "decls/projectile/" + qlow + ".decl",
                "decls/damage/" + qlow + ".decl",
                "decls/statuseffect/" + qlow + ".decl",
                "decls/propstatuseffect/" + qlow + ".decl",
                "decls/throwable/" + qlow + ".decl",
                "decls/perks/" + qlow + ".decl",
                "decls/perk/" + qlow + ".decl",
                "decls/lootdrop/" + qlow + ".decl",
                "decls/animweb/" + qlow + ".decl",
                "decls/articulatedfigure/" + qlow + ".decl",
                "decls/material2/" + qlow + ".decl",
                "decls/renderparm/" + qlow + ".decl"
            };
            if (dfci::ci_starts_with(qlow, "weapons/")) {
                cands.push_back("decls/weapon/" + qlow.substr(8) + ".decl");
            } else if (dfci::ci_starts_with(qlow, "projectiles/")) {
                cands.push_back("decls/projectile/" + qlow.substr(12) + ".decl");
            } else if (dfci::ci_starts_with(qlow, "materials/")) {
                cands.push_back("decls/material2/" + qlow.substr(10) + ".decl");
            }
            for (const std::string &cand : cands) {
                auto mit = ctx->mod_file_by_low.find(cand);
                if (mit != ctx->mod_file_by_low.end()) {
                    return make_def_json("mod_file", mit->second, "", "", "", 1, 1, true);
                }
            }
        }

        /* 2B. Built-in Lua SDK kit (`require("playable")`) */
        if (ext == ".lua" && gs.lua_kit_by_low.count(qlow)) {
            return make_def_json("stock_asset", "", "sdk/lua/" + qlow + ".lua", "", "", 1, 1, false);
        }

        /* 2C. Stock DOOM 2016 archive match (`targetKind: "stock_asset"`, `canOverride` from core.json policy) */
        const dfci::CiDeclType *dt = dfci::resolve_decl_type_for_path(quoted);
        if (!dt) {
            size_t sl = qlow.find('/');
            if (sl != std::string::npos) dt = dfci::find_decl_type(qlow.substr(0, sl));
            if (!dt && (dfci::ci_starts_with(qlow, "ai/") || dfci::ci_starts_with(qlow, "prop/") ||
                        dfci::ci_starts_with(qlow, "snapmaps/"))) {
                dt = dfci::find_decl_type("entitydef");
            }
        }
        bool can_ovr = dt ? dt->can_override() : true;

        bool stock_hit = false;
        std::string stock_path = quoted;
        if (ctx && ctx->core && ctx->core->initialized && ctx->core->has_doom_install) {
            const std::string probes[] = {
                quoted,
                "generated/decls/entitydef/" + quoted + ".decl",
                "generated/decls/weapon/" + quoted + ".decl",
                "generated/decls/material2/" + quoted + ".decl",
                "generated/decls/projectile/" + quoted + ".decl",
                "generated/decls/damage/" + quoted + ".decl",
                "generated/decls/statuseffect/" + quoted + ".decl",
                "generated/" + quoted
            };
            for (const std::string &pr : probes) {
                if (df_core_stock_exists(ctx->core, pr.c_str())) {
                    stock_hit = true;
                    stock_path = pr;
                    break;
                }
            }
        }
        if (!stock_hit) {
            for (const std::string &bp : gs.builtin_stock_paths) {
                if (_stricmp(bp.c_str(), quoted.c_str()) == 0) {
                    stock_hit = true;
                    stock_path = bp;
                    break;
                }
            }
            /* Standard stock DOOM 2016 decl prefixes (e.g. `decls/accolade/...`, `weapon/player/...`, `prop/coop/...`) */
            if (!stock_hit && dt && (dfci::ci_starts_with(qlow, "decls/") ||
                                     dfci::ci_starts_with(qlow, "weapon/") ||
                                     dfci::ci_starts_with(qlow, "prop/") ||
                                     dfci::ci_starts_with(qlow, "ai/") ||
                                     dfci::ci_starts_with(qlow, "snapmaps/") ||
                                     dfci::ci_starts_with(qlow, "throwable/") ||
                                     dfci::ci_starts_with(qlow, "textures/") ||
                                     dfci::ci_starts_with(qlow, "materials/"))) {
                stock_hit = true;
                stock_path = quoted;
            }
        }

        if (stock_hit) {
            return make_def_json("stock_asset", "", stock_path, "", "", 1, 1, can_ovr);
        }

        /* 2D. Quoted `parm = "<renderParm>"` definition -> stock `generated/decls/renderparm/<low>.decl` */
        if (ext != ".lua" && quoted.find('/') == std::string::npos) {
            size_t q_open = ln.find('"' + quoted + '"');
            if (q_open != std::string::npos) {
                std::string before_q = dfci::ci_trim(ln.substr(0, q_open));
                if (!before_q.empty() && before_q.back() == '=') {
                    before_q.pop_back();
                    before_q = dfci::ci_trim(before_q);
                }
                size_t sp = before_q.find_last_of(" \t{;");
                std::string lhs_k = (sp == std::string::npos) ? before_q : before_q.substr(sp + 1);
                if (_stricmp(lhs_k.c_str(), "parm") == 0) {
                    dfci::CiRenderParm rp_hit;
                    bool ok_rp = false;
                    {
                        std::shared_lock<std::shared_mutex> rlk;
                        if (ctx) rlk = std::shared_lock<std::shared_mutex>(ctx->mu);
                        ok_rp = dfci::ci_lookup_render_parm(ctx, quoted, rp_hit);
                    }
                    if (ok_rp) {
                        return make_def_json("stock_asset", "", "generated/decls/renderparm/" + qlow + ".decl",
                                             "", "", 1, 1, false);
                    }
                }
            }
        }
    }

    /* 3. Lua local / required workspace module symbol definition (`targetKind: "lua_symbol"`) */
    if (ext == ".lua") {
        auto is_lch = [](char c) { return std::isalnum((unsigned char)c) || c == '_'; };
        size_t ws = col0, we = col0;
        while (ws > 0 && is_lch(ln[ws - 1])) ws--;
        while (we < ln.size() && is_lch(ln[we])) we++;
        std::string sym = ln.substr(ws, we - ws);

        if (!sym.empty()) {
            /* Check `<recv>.<sym>` or `<recv>:<sym>` against required workspace Lua module */
            if (ws > 0 && (ln[ws - 1] == '.' || ln[ws - 1] == ':') && ctx) {
                size_t re = ws - 1, rs = re;
                while (rs > 0 && is_lch(ln[rs - 1])) rs--;
                std::string recv = ln.substr(rs, re - rs);
                std::string req_mod;
                std::string full_s(buf, pos + rs);
                std::string rtype = dfci::ci_infer_lua_receiver_type(ctx, full_s, full_s.size(), recv, &req_mod, ln[ws - 1]);
                if (dfci::ci_starts_with(rtype, "modlua:")) {
                    std::shared_lock<std::shared_mutex> rlk(ctx->mu);
                    auto mit = ctx->lua_modules_by_req.find(rtype.substr(7));
                    if (mit != ctx->lua_modules_by_req.end()) {
                        for (const auto &ex : mit->second.exports) {
                            if (ex.name == sym) {
                                return make_def_json("lua_symbol", mit->second.rel_path, "", "", "", ex.line, 1, true);
                            }
                        }
                    }
                }
            }

            /* Scan current file for `local function <sym>`, `function [M.]<sym>`, or `local <sym> =` */
            size_t sp = 0;
            int sl_no = 1;
            while (sp <= len) {
                const char *snl = (sp < len) ? static_cast<const char *>(std::memchr(buf + sp, '\n', len - sp)) : nullptr;
                size_t se = snl ? (size_t)(snl - buf) : len;
                std::string sln = dfci::ci_trim(std::string(buf + sp, se - sp));
                if (dfci::ci_starts_with(sln, "local function " + sym) &&
                    (sln.size() == 15 + sym.size() || !is_lch(sln[15 + sym.size()]))) {
                    return make_def_json("lua_symbol", rel, "", "", "", sl_no, 1, true);
                }
                if (dfci::ci_starts_with(sln, "function ")) {
                    std::string rest = dfci::ci_trim(sln.substr(9));
                    size_t lp = rest.find('(');
                    std::string head = dfci::ci_trim(lp == std::string::npos ? rest : rest.substr(0, lp));
                    size_t sep = head.find_first_of(".:");
                    std::string fn = sep == std::string::npos ? head : head.substr(sep + 1);
                    if (fn == sym) {
                        return make_def_json("lua_symbol", rel, "", "", "", sl_no, 1, true);
                    }
                }
                if (dfci::ci_starts_with(sln, "local " + sym) &&
                    (sln.size() > 6 + sym.size() && (std::isspace((unsigned char)sln[6 + sym.size()]) ||
                                                     sln[6 + sym.size()] == '=' || sln[6 + sym.size()] == ','))) {
                    return make_def_json("lua_symbol", rel, "", "", "", sl_no, 1, true);
                }
                if (!snl) break;
                sp = se + 1;
                sl_no++;
            }
        }
    }

    /* 4. Sourcemap line fallback (`visual_node`) */
    if (ctx && !rel.empty()) {
        std::shared_lock<std::shared_mutex> rlk(ctx->mu);
        std::string rlow = dfci::ci_lower(rel);
        for (const auto &sm : ctx->sourcemaps) {
            if (sm.output_rel == rlow) {
                auto lit = sm.line_to_node.find(line_1based);
                if (lit != sm.line_to_node.end()) {
                    return make_def_json("visual_node", sm.sidecar_rel, "", lit->second, sm.kind, line_1based, 1, true);
                }
            }
        }
    }

    return dfci::ci_strdup("{\"ok\":false,\"targetKind\":\"none\"}");
}

extern "C" int df_code_intel_lint_fast(df_code_intel_ctx_t *ctx,
                                       const char *rel_path,
                                       const char *buffer_text,
                                       df_diag_list_t *out_diags)
{
    if (!out_diags) return 0;
    std::string rel = rel_path ? dfci::ci_to_forward(rel_path) : "untitled.decl";
    const char *buf = buffer_text ? buffer_text : "";
    size_t len = std::strlen(buf);
    std::string ext = dfci::ci_file_ext_low(rel);

    if (ext == ".lua") {
        dfci::lint_lua_fast(ctx, rel, buf, len, out_diags);
    } else if (ext == ".json" || ext == ".md6rig") {
        dfci::lint_json_fast(rel, buf, len, out_diags);
    } else if (ext == ".fga") {
        dfci::lint_fga_fast(rel, buf, len, out_diags);
    } else if (dfci::ci_is_decl_like_ext(ext) || ext.empty()) {
        bool has_structural_err = false;
        dfci::lint_decl_fast(ctx, rel, buf, len, out_diags, &has_structural_err);
        if (!has_structural_err && len > 0 && (ext == ".decl" || ext.empty())) {
            const char *salt = "dfprev01";
            char *req_c = nullptr;
            char *cause_c = nullptr;
            std::string req;
            if (sh_ma_request(salt, rel.c_str(), &req_c, &cause_c) && req_c) {
                req = req_c;
            } else if (dfci::ci_starts_with_ci(rel, "generated/decls/")) {
                req = rel;
            } else if (dfci::ci_starts_with_ci(rel, "weapons/")) {
                req = std::string("generated/decls/weapon/mods/") + salt + "/" + rel.substr(8);
            } else if (dfci::ci_starts_with_ci(rel, "player/")) {
                req = std::string("generated/decls/entitydef/mods/") + salt + "/" + rel.substr(7);
            } else if (dfci::ci_starts_with_ci(rel, "gameplay/")) {
                req = std::string("generated/decls/entitydef/mods/") + salt + "/" + rel.substr(9);
            }
            std::free(req_c);
            std::free(cause_c);

            if (!req.empty() && dfci::ci_starts_with_ci(req, "generated/decls/")) {
                size_t rw_len = 0;
                char *rw = sh_ma_text(salt, buf, len, nullptr, nullptr, &rw_len);
                const char *src = (rw && rw_len != (size_t)-1) ? rw : buf;
                size_t src_len = (rw && rw_len != (size_t)-1) ? rw_len : len;
                char *out_txt = nullptr;
                char *notes = nullptr;
                char *needs = nullptr;
                size_t out_len = 0;
                char why[512] = {0};
                int rc = sh_sdk_compile(req.c_str(), src, src_len, &out_txt, &out_len,
                                        why, sizeof(why), &notes, &needs);
                std::free(rw);
                std::free(out_txt);
                std::free(notes);
                std::free(needs);
                if (rc == SH_LOOK_MISTAKE && std::strstr(why, "'edit' is not a field") == nullptr) {
                    int err_ln = 1;
                    const char *lp = std::strstr(why, "line ");
                    if (lp && std::isdigit((unsigned char)lp[5])) {
                        err_ln = std::max(1, std::atoi(lp + 5));
                    }
                    df_diag_add(out_diags, 2, DF_SEV_ERROR, "CI_FORMAT2_COMPILE_ERR",
                                rel.c_str(), err_ln,
                                why[0] ? why : "Format-2 declaration compile error.");
                }
            }
        }
    }
    return out_diags->error_count == 0 ? 1 : 0;
}

extern "C" char *df_code_intel_apply_fix_json(df_code_intel_ctx_t *ctx,
                                              const char *rel_path,
                                              const char *buffer_text,
                                              const char *fix_json,
                                              df_diag_list_t *diags)
{
    (void)ctx;
    (void)rel_path;
    if (!buffer_text || !fix_json) return nullptr;

    char err[256] = {0};
    df_jval_t *root = df_json_parse(fix_json, std::strlen(fix_json), err, sizeof(err));
    if (!root || root->type != DF_JSON_OBJECT) {
        if (root) df_json_free(root);
        if (diags) df_diag_add(diags, 0, DF_SEV_ERROR, "CI_INVALID_FIX_JSON", "", 0, "Invalid quick-fix JSON.");
        return nullptr;
    }

    const df_jval_t *fobj = root;
    if (const df_jval_t *sub = df_json_get(root, "suggested_fix")) fobj = sub;
    else if (const df_jval_t *sub2 = df_json_get(root, "fix")) fobj = sub2;

    std::string kind = df_json_str(fobj, "kind", "");
    std::string selector = df_json_str(fobj, "selector", "");
    std::string replacement = df_json_str(fobj, "replacement", "");
    int range_line1 = (int)df_json_i64(fobj, "line", 0);
    int range_col1 = (int)df_json_i64(fobj, "startCol", df_json_i64(fobj, "col", 0));
    int range_col2 = (int)df_json_i64(fobj, "endCol", 0);
    df_json_free(root);

    if (kind.empty()) return nullptr;
    std::string src(buffer_text);

    if (kind == "prepend_text") {
        if (dfci::ci_starts_with(src, replacement)) return dfci::ci_strdup(src);
        return dfci::ci_strdup(replacement + src);
    }

    if (kind == "append_text") {
        return dfci::ci_strdup(src + replacement);
    }

    if (kind == "replace_substring" && !selector.empty()) {
        size_t hit = src.find(selector);
        if (hit == std::string::npos) return nullptr;
        src.replace(hit, selector.size(), replacement);
        return dfci::ci_strdup(src);
    }

    /* Line-addressed fixes: split preserving LF/CRLF */
    bool crlf = (src.find("\r\n") != std::string::npos);
    std::vector<std::string> lines;
    bool trailing_nl = (!src.empty() && src.back() == '\n');
    {
        size_t p = 0;
        while (p <= src.size()) {
            size_t e = src.find('\n', p);
            if (e == std::string::npos) {
                if (p < src.size()) lines.push_back(src.substr(p));
                break;
            }
            std::string l = src.substr(p, e - p);
            if (!l.empty() && l.back() == '\r') l.pop_back();
            lines.push_back(std::move(l));
            p = e + 1;
        }
    }

    auto join_lines = [&]() -> char * {
        std::string eol = crlf ? "\r\n" : "\n";
        std::string out;
        out.reserve(src.size() + replacement.size() + 32);
        for (size_t i = 0; i < lines.size(); i++) {
            if (i) out += eol;
            out += lines[i];
        }
        if (trailing_nl) out += eol;
        return dfci::ci_strdup(out);
    };

    if (kind == "replace_range") {
        if (range_line1 <= 0 && !selector.empty()) {
            size_t c1 = selector.find(':');
            size_t c2 = (c1 != std::string::npos) ? selector.find(':', c1 + 1) : std::string::npos;
            if (c1 != std::string::npos && c2 != std::string::npos) {
                range_line1 = std::atoi(selector.substr(0, c1).c_str());
                range_col1 = std::atoi(selector.substr(c1 + 1, c2 - c1 - 1).c_str());
                range_col2 = std::atoi(selector.substr(c2 + 1).c_str());
            }
        }
        if (range_line1 >= 1 && (size_t)range_line1 <= lines.size() &&
            range_col1 >= 1 && range_col2 >= range_col1) {
            std::string &ln = lines[(size_t)(range_line1 - 1)];
            size_t s0 = std::min<size_t>(ln.size(), (size_t)(range_col1 - 1));
            size_t e0 = std::min<size_t>(ln.size(), (size_t)(range_col2 - 1));
            ln.replace(s0, e0 - s0, replacement);
            return join_lines();
        }
        return nullptr;
    }

    if (kind == "delete_line") {
        int ln1 = range_line1 > 0 ? range_line1 : std::atoi(selector.c_str());
        if (ln1 >= 1 && (size_t)ln1 <= lines.size()) {
            lines.erase(lines.begin() + (ln1 - 1));
            return join_lines();
        }
        return nullptr;
    }

    auto insert_num_into_list_open = [&](int open_ln1, const std::string &num_str) -> bool {
        if (open_ln1 < 1 || (size_t)open_ln1 > lines.size()) return false;
        std::string &oln = lines[(size_t)(open_ln1 - 1)];
        bool q = false;
        size_t brace_p = std::string::npos;
        size_t close_p = std::string::npos;
        for (size_t i = 0; i < oln.size(); i++) {
            if (q) {
                if (oln[i] == '\\' && i + 1 < oln.size()) { i++; continue; }
                if (oln[i] == '"') q = false;
                continue;
            }
            if (oln[i] == '/' && i + 1 < oln.size() && oln[i + 1] == '/') break;
            if (oln[i] == '"') { q = true; continue; }
            if (oln[i] == '{' && brace_p == std::string::npos) {
                brace_p = i;
            } else if (oln[i] == '}' && brace_p != std::string::npos) {
                close_p = i;
            }
        }
        if (brace_p == std::string::npos) return false;
        bool has_code_after_brace = false;
        for (size_t i = brace_p + 1; i < oln.size(); i++) {
            if (oln[i] == '/' && i + 1 < oln.size() && oln[i + 1] == '/') break;
            if (!std::isspace((unsigned char)oln[i])) { has_code_after_brace = true; break; }
        }
        if (close_p != std::string::npos || has_code_after_brace) {
            oln.insert(brace_p + 1, " num = " + num_str + ";");
            return true;
        }
        size_t ind_n = 0;
        while (ind_n < oln.size() && (oln[ind_n] == ' ' || oln[ind_n] == '\t')) ind_n++;
        std::string child_indent = oln.substr(0, ind_n) + "    ";
        if ((size_t)open_ln1 < lines.size()) {
            const std::string &next_ln = lines[(size_t)open_ln1];
            std::string nt = dfci::ci_trim(next_ln);
            if (!nt.empty() && nt[0] != '}') {
                size_t ni = 0;
                while (ni < next_ln.size() && (next_ln[ni] == ' ' || next_ln[ni] == '\t')) ni++;
                child_indent = next_ln.substr(0, ni);
            }
        }
        lines.insert(lines.begin() + open_ln1, child_indent + "num = " + num_str + ";");
        return true;
    };

    if (kind == "insert_list_num") {
        int open_ln1 = std::atoi(selector.c_str());
        if (replacement.empty()) return nullptr;
        if (insert_num_into_list_open(open_ln1, replacement)) {
            return join_lines();
        }
        return nullptr;
    }

    if (kind == "reindex_list") {
        size_t c1 = selector.find(':');
        size_t c2 = (c1 != std::string::npos) ? selector.find(':', c1 + 1) : std::string::npos;
        if (c1 == std::string::npos || c2 == std::string::npos) return nullptr;
        int open_ln1 = std::atoi(selector.substr(0, c1).c_str());
        int close_ln1 = std::atoi(selector.substr(c1 + 1, c2 - c1 - 1).c_str());
        int rebase_from = std::max(0, std::atoi(selector.substr(c2 + 1).c_str()));
        if (open_ln1 < 1 || close_ln1 < open_ln1 || (size_t)close_ln1 > lines.size()) return nullptr;

        int rel_depth = 0;
        int next_idx = rebase_from;
        int num_ln_idx = -1;
        size_t num_tok_start = 0;
        size_t num_tok_len = 0;

        for (int li = open_ln1 - 1; li <= close_ln1 - 1; li++) {
            std::string &ln = lines[(size_t)li];
            bool q = false;
            for (size_t i = 0; i < ln.size(); i++) {
                char c = ln[i];
                if (q) {
                    if (c == '\\' && i + 1 < ln.size()) { i++; continue; }
                    if (c == '"') q = false;
                    continue;
                }
                if (c == '/' && i + 1 < ln.size() && ln[i + 1] == '/') break;
                if (c == '"') { q = true; continue; }
                if (c == '{') { rel_depth++; continue; }
                if (c == '}') { if (rel_depth > 0) rel_depth--; continue; }

                if (rel_depth == 1 && (std::isalpha((unsigned char)c) || c == '_')) {
                    size_t ts = i;
                    size_t te = i;
                    while (te < ln.size() && (std::isalnum((unsigned char)ln[te]) || ln[te] == '_' ||
                                              ln[te] == '[' || ln[te] == ']')) {
                        te++;
                    }
                    std::string tok = ln.substr(ts, te - ts);
                    int old_sub = -1;
                    if (dfci::parse_item_subscript_idx(tok, old_sub) && old_sub >= rebase_from) {
                        std::string new_tok = "item[" + std::to_string(next_idx++) + "]";
                        ln.replace(ts, te - ts, new_tok);
                        i = ts + new_tok.size() - 1;
                        continue;
                    }
                    if (_stricmp(tok.c_str(), "num") == 0) {
                        size_t p = te;
                        while (p < ln.size() && (ln[p] == ' ' || ln[p] == '\t')) p++;
                        if (p < ln.size() && ln[p] == '=') {
                            p++;
                            while (p < ln.size() && (ln[p] == ' ' || ln[p] == '\t')) p++;
                            size_t ds = p;
                            while (p < ln.size() && std::isdigit((unsigned char)ln[p])) p++;
                            if (p > ds) {
                                num_ln_idx = li;
                                num_tok_start = ds;
                                num_tok_len = p - ds;
                            }
                        }
                    }
                    i = te - 1;
                }
            }
        }

        std::string final_num = std::to_string(next_idx > rebase_from ? next_idx : std::max(0, std::atoi(replacement.c_str())));
        if (num_ln_idx >= 0) {
            lines[(size_t)num_ln_idx].replace(num_tok_start, num_tok_len, final_num);
        } else {
            insert_num_into_list_open(open_ln1, final_num);
        }
        return join_lines();
    }

    if (kind == "append_line_quote") {
        int ln1 = std::atoi(selector.c_str());
        if (ln1 >= 1 && (size_t)ln1 <= lines.size()) {
            lines[(size_t)(ln1 - 1)] += "\"";
            return join_lines();
        }
        return nullptr;
    }

    if (kind == "wrap_host_guard") {
        int ln1 = std::atoi(selector.c_str());
        if (ln1 >= 1 && (size_t)ln1 <= lines.size()) {
            std::string &ln = lines[(size_t)(ln1 - 1)];
            size_t indent_n = 0;
            while (indent_n < ln.size() && (ln[indent_n] == ' ' || ln[indent_n] == '\t')) indent_n++;
            std::string indent = ln.substr(0, indent_n);
            std::string body = dfci::ci_trim(ln);
            ln = indent + (replacement.empty() ? ("if net.is_host() then " + body + " end") : replacement);
            return join_lines();
        }
        return nullptr;
    }

    if (kind == "replace_line_token" || kind == "fix_list_count" || kind == "clamp_frame_event") {
        size_t col = selector.find(':');
        if (col == std::string::npos) return nullptr;
        int ln1 = std::atoi(selector.substr(0, col).c_str());
        std::string old_tok = selector.substr(col + 1);
        if (old_tok.empty()) return nullptr;

        auto patch_line = [&](std::string &ln) -> bool {
            size_t pos = 0;
            while ((pos = ln.find(old_tok, pos)) != std::string::npos) {
                bool left_ok = (pos == 0 || !std::isalnum((unsigned char)ln[pos - 1]) || ln[pos - 1] == '"');
                size_t after = pos + old_tok.size();
                bool right_ok = (after >= ln.size() || !std::isalnum((unsigned char)ln[after]) || ln[after] == '"');
                if (left_ok && right_ok) {
                    ln.replace(pos, old_tok.size(), replacement);
                    return true;
                }
                pos += old_tok.size();
            }
            return false;
        };

        if (ln1 >= 1 && (size_t)ln1 <= lines.size() && patch_line(lines[(size_t)(ln1 - 1)])) {
            return join_lines();
        }
        for (auto &ln : lines) {
            if (patch_line(ln)) return join_lines();
        }
        return nullptr;
    }

    if (kind == "cst_set" && !selector.empty()) {
        df_cst_doc_t *doc = nullptr;
        if (df_cst_parse(src.c_str(), &doc, diags) && doc) {
            int ok = df_cst_set_value(doc, selector.c_str(), replacement.c_str(), diags);
            char *res = ok ? df_cst_serialize(doc, nullptr) : nullptr;
            df_cst_free(doc);
            return res;
        }
    }

    return nullptr;
}
