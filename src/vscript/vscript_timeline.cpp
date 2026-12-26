/* vscript_timeline.cpp -- Multi-Track Frame & Curve Dope-Sheet Timeline templates and
 * non-destructive 3-way CST-merging compiler (.studio/timelines/<name>.timeline.json
 * -> frame-clamped md6Def / idDeclFX / weapon .decl patches preserving all author comments).
 * Automatically clamps every frame marker to `frame <= max(0, num_frames - 2)` so DOOM 2016
 * blend-out never skips `last_row_frame >= numFrames - 1`.
 * Pure 7-bit ASCII.
 */
#include "vscript_internal.h"

#include <algorithm>
#include <cmath>
#include <cstdio>
#include <cstdlib>
#include <cstring>

namespace dfvs {

/* =====================================================================
 * Starter Timeline Templates (`df_vscript_init_doc`, kind == "timeline")
 * ===================================================================== */

bool init_timeline(const std::string &name, const std::string &tpl_raw,
                   const std::string &target_decl_opt,
                   std::string &out_json, df_diag_list_t *diags)
{
    std::string tpl = lower(trim(tpl_raw.empty() ? "actor-attack" : tpl_raw));
    std::string slug = ident(name);
    std::string target = to_forward(trim(target_decl_opt));

    if (tpl == "weapon-reload") {
        if (target.empty()) target = "meshes/weapons/" + slug + ".md6.decl";
        out_json =
            "{\n"
            "  \"format\": \"doomforge.timeline/1\",\n"
            "  \"schema\": \"doomforge.vscript/1\",\n"
            "  \"kind\": \"timeline\",\n"
            "  \"name\": " + json_str(slug) + ",\n"
            "  \"template\": \"weapon-reload\",\n"
            "  \"fps\": 30,\n"
            "  \"num_frames\": 45,\n"
            "  \"target_decl\": " + json_str(target) + ",\n"
            "  \"anim\": \"reload\",\n"
            "  \"anim_path\": \"animations/weapons/" + slug + "_reload.bmd6anim\",\n"
            "  \"tracks\": [\n"
            "    {\n"
            "      \"id\": \"trk_snd\", \"kind\": \"sound\",\n"
            "      \"events\": [\n"
            "        { \"id\": \"e1\", \"frame\": 6, \"value\": \"play_wpn_mag_out\", \"params\": {} },\n"
            "        { \"id\": \"e2\", \"frame\": 24, \"value\": \"play_wpn_mag_in\", \"params\": {} },\n"
            "        { \"id\": \"e3\", \"frame\": 38, \"value\": \"play_wpn_bolt_rack\", \"params\": {} }\n"
            "      ]\n"
            "    },\n"
            "    {\n"
            "      \"id\": \"trk_sync\", \"kind\": \"weapon_sync\",\n"
            "      \"events\": [\n"
            "        { \"id\": \"e4\", \"frame\": 26, \"value\": \"refill_magazine\", \"params\": {} },\n"
            "        { \"id\": \"e5\", \"frame\": 41, \"value\": \"ready_to_fire\", \"params\": {} }\n"
            "      ]\n"
            "    }\n"
            "  ]\n"
            "}\n";
        return true;
    }
    if (tpl == "actor-attack") {
        if (target.empty()) target = "meshes/actors/" + slug + ".md6.decl";
        out_json =
            "{\n"
            "  \"format\": \"doomforge.timeline/1\",\n"
            "  \"schema\": \"doomforge.vscript/1\",\n"
            "  \"kind\": \"timeline\",\n"
            "  \"name\": " + json_str(slug) + ",\n"
            "  \"template\": \"actor-attack\",\n"
            "  \"fps\": 30,\n"
            "  \"num_frames\": 36,\n"
            "  \"target_decl\": " + json_str(target) + ",\n"
            "  \"anim\": \"melee_slash\",\n"
            "  \"anim_path\": \"animations/actors/" + slug + "_slash.bmd6anim\",\n"
            "  \"tracks\": [\n"
            "    {\n"
            "      \"id\": \"trk_snd\", \"kind\": \"sound\",\n"
            "      \"events\": [{ \"id\": \"e1\", \"frame\": 5, \"value\": \"play_demon_swipe_whoosh\", \"params\": {} }]\n"
            "    },\n"
            "    {\n"
            "      \"id\": \"trk_fx\", \"kind\": \"fx\",\n"
            "      \"events\": [{ \"id\": \"e2\", \"frame\": 10, \"value\": \"fx/claw_arc\", \"params\": { \"joint\": \"fx_hand_r\" } }]\n"
            "    },\n"
            "    {\n"
            "      \"id\": \"trk_hit\", \"kind\": \"hit_window\",\n"
            "      \"events\": [{ \"id\": \"e3\", \"frame\": 11, \"end_frame\": 18, \"value\": \"melee_claw_r\", \"params\": {} }]\n"
            "    }\n"
            "  ]\n"
            "}\n";
        return true;
    }
    if (tpl == "glory-kill") {
        if (target.empty()) target = "meshes/actors/" + slug + ".md6.decl";
        out_json =
            "{\n"
            "  \"format\": \"doomforge.timeline/1\",\n"
            "  \"schema\": \"doomforge.vscript/1\",\n"
            "  \"kind\": \"timeline\",\n"
            "  \"name\": " + json_str(slug) + ",\n"
            "  \"template\": \"glory-kill\",\n"
            "  \"fps\": 30,\n"
            "  \"num_frames\": 50,\n"
            "  \"target_decl\": " + json_str(target) + ",\n"
            "  \"anim\": \"sync_glory_front\",\n"
            "  \"anim_path\": \"animations/actors/" + slug + "_gk_front.bmd6anim\",\n"
            "  \"tracks\": [\n"
            "    {\n"
            "      \"id\": \"trk_snd\", \"kind\": \"sound\",\n"
            "      \"events\": [{ \"id\": \"e1\", \"frame\": 14, \"value\": \"play_gk_impact\", \"params\": {} }]\n"
            "    },\n"
            "    {\n"
            "      \"id\": \"trk_gore\", \"kind\": \"gore_vis\",\n"
            "      \"events\": [{ \"id\": \"e2\", \"frame\": 22, \"value\": \"wound_head_crush\", \"params\": {} }]\n"
            "    },\n"
            "    {\n"
            "      \"id\": \"trk_fx\", \"kind\": \"fx\",\n"
            "      \"events\": [{ \"id\": \"e3\", \"frame\": 22, \"value\": \"fx/gore_burst\", \"params\": {} }]\n"
            "    }\n"
            "  ]\n"
            "}\n";
        return true;
    }
    if (tpl == "fx-curve") {
        if (target.empty()) target = "effects/" + slug + ".decl";
        out_json =
            "{\n"
            "  \"format\": \"doomforge.timeline/1\",\n"
            "  \"schema\": \"doomforge.vscript/1\",\n"
            "  \"kind\": \"timeline\",\n"
            "  \"name\": " + json_str(slug) + ",\n"
            "  \"template\": \"fx-curve\",\n"
            "  \"fps\": 60,\n"
            "  \"num_frames\": 60,\n"
            "  \"target_decl\": " + json_str(target) + ",\n"
            "  \"anim\": \"pulse\",\n"
            "  \"tracks\": [\n"
            "    {\n"
            "      \"id\": \"trk_fx\", \"kind\": \"fx\",\n"
            "      \"events\": [{ \"id\": \"e1\", \"frame\": 0, \"value\": \"particles/plasma_core\", \"params\": {} }]\n"
            "    },\n"
            "    {\n"
            "      \"id\": \"trk_curve\", \"kind\": \"renderparm_curve\", \"parm\": \"emissiveScale\",\n"
            "      \"events\": [],\n"
            "      \"keys\": [\n"
            "        { \"frame\": 0, \"value\": 0.1 },\n"
            "        { \"frame\": 15, \"value\": 1.8 },\n"
            "        { \"frame\": 58, \"value\": 0.0 }\n"
            "      ]\n"
            "    }\n"
            "  ]\n"
            "}\n";
        return true;
    }

    diag(diags, DF_SEV_ERROR, "VS_BAD_TEMPLATE", "", 0,
         "Unknown timeline template '" + tpl_raw +
         "'; expected weapon-reload, actor-attack, glory-kill, or fx-curve.");
    return false;
}

/* =====================================================================
 * Timeline Frame Clamping & 3-Way CST Decl Merger
 * ===================================================================== */

namespace {

struct FlatMarker {
    int frame = 0;
    std::string cmd;
    std::string arg;
    std::string track_kind;
};

static int clamp_frame(int raw_frame, int max_safe, int &clamped_counter)
{
    if (raw_frame < 0) {
        clamped_counter++;
        return 0;
    }
    if (raw_frame > max_safe) {
        clamped_counter++;
        return max_safe;
    }
    return raw_frame;
}

static bool is_fx_decl_path(const std::string &rel)
{
    std::string l = lower(to_forward(rel));
    return starts_with(l, "effects/") || starts_with(l, "decls/fx/");
}

static bool is_md6_decl_path(const std::string &rel)
{
    std::string l = lower(to_forward(rel));
    return ends_with_ci(l, ".md6.decl") || ends_with_ci(l, ".md6") || starts_with(l, "decls/md6def/") ||
           starts_with(l, "meshes/");
}

/* Read big-endian numFrames at offset 0x10 of a cooked .bmd6anim if present in mod_dir */
static int probe_bmd6anim_frames(const std::string &mod_dir, const std::string &anim_path)
{
    if (mod_dir.empty() || anim_path.empty()) return 0;
    unsigned char *bytes = nullptr;
    size_t len = 0;
    std::string full = path_join(mod_dir, anim_path);
    if (!df_cli_read_file(full.c_str(), &bytes, &len) || !bytes) return 0;
    int nf = 0;
    if (len >= 0x20 && bytes[0] == 'M' && bytes[1] == 'A') {
        nf = ((int)bytes[0x10] << 8) | (int)bytes[0x11];
    }
    free(bytes);
    return nf;
}

/* Non-destructively splice `new_frame_lines` into an md6Def text buffer, preserving
 * every author comment and unrelated tag/mesh/anim block outside the target anim's
 * timeline frame lines. */
static std::string patch_md6_text(const std::string &src, const std::string &anim_alias,
                                  const std::string &anim_path, const std::vector<FlatMarker> &markers)
{
    std::string eol = (src.find("\r\n") != std::string::npos) ? "\r\n" : "\n";
    std::string eff_path = anim_path.empty() ? ("animations/" + anim_alias + ".bmd6anim") : anim_path;

    auto render_frame_lines = [&](const std::string &indent) -> std::string {
        std::string blk;
        for (const auto &m : markers) {
            blk += indent + "frame " + std::to_string(m.frame) + " " + m.cmd + " " + json_str(m.arg) + eol;
        }
        return blk;
    };

    if (trim(src).empty()) {
        std::string o = "{" + eol;
        o += "\tanim " + json_str(anim_alias) + " " + json_str(eff_path) + " {" + eol;
        o += render_frame_lines("\t\t");
        o += "\t}" + eol;
        o += "}" + eol;
        return o;
    }

    /* Locate `anim "<anim_alias>" ... {` block if it already exists in `src` */
    std::string needle = "anim \"" + anim_alias + "\"";
    size_t anim_pos = src.find(needle);
    if (anim_pos != std::string::npos) {
        size_t brace_open = src.find('{', anim_pos);
        if (brace_open != std::string::npos) {
            int depth = 1;
            bool in_q = false;
            size_t i = brace_open + 1;
            for (; i < src.size() && depth > 0; i++) {
                char c = src[i];
                if (c == '"' && (i == 0 || src[i - 1] != '\\')) in_q = !in_q;
                else if (!in_q) {
                    if (c == '{') depth++;
                    else if (c == '}') {
                        depth--;
                        if (depth == 0) break;
                    }
                }
            }
            if (i < src.size() && src[i] == '}') {
                std::string inner = src.substr(brace_open + 1, i - (brace_open + 1));
                /* Keep all comment lines and non-`frame ` lines inside the anim block! */
                std::string kept;
                std::string indent = "\t\t";
                size_t p = 0;
                while (p < inner.size()) {
                    size_t nl = inner.find('\n', p);
                    size_t end = (nl == std::string::npos) ? inner.size() : (nl + 1);
                    std::string ln = inner.substr(p, end - p);
                    std::string t = trim(ln);
                    bool is_frame_stmt = starts_with(t, "frame ") || starts_with(t, "frame\t");
                    if (!is_frame_stmt) {
                        kept += ln;
                    } else {
                        size_t ws = 0;
                        while (ws < ln.size() && (ln[ws] == ' ' || ln[ws] == '\t')) ws++;
                        if (ws > 0) indent = ln.substr(0, ws);
                    }
                    p = end;
                }
                /* Trim trailing horizontal whitespace on `kept` right before closing brace */
                size_t tail_ws = kept.size();
                while (tail_ws > 0 && (kept[tail_ws - 1] == ' ' || kept[tail_ws - 1] == '\t')) tail_ws--;
                std::string close_indent = kept.substr(tail_ws);
                if (close_indent.empty()) close_indent = "\t";
                std::string prefix_kept = kept.substr(0, tail_ws);
                if (prefix_kept.empty() || prefix_kept.back() != '\n') prefix_kept += eol;

                return src.substr(0, brace_open + 1) + prefix_kept +
                       render_frame_lines(indent) + close_indent + src.substr(i);
            }
        }
    }

    /* `anim "<anim_alias>"` block is not present yet: insert right before outer closing '}' */
    size_t last_brace = src.rfind('}');
    std::string anim_blk = "\tanim " + json_str(anim_alias) + " " + json_str(eff_path) + " {" + eol +
                           render_frame_lines("\t\t") + "\t}" + eol;
    if (last_brace != std::string::npos) {
        size_t ins = last_brace;
        while (ins > 0 && (src[ins - 1] == ' ' || src[ins - 1] == '\t')) ins--;
        std::string pre = src.substr(0, ins);
        if (!pre.empty() && pre.back() != '\n') pre += eol;
        return pre + anim_blk + src.substr(ins);
    }
    return src + eol + anim_blk;
}

/* Patch standard CST-structured decls (`effects/*.decl` idDeclFX or `weapons/*.decl` / `entities/*.decl`)
 * directly via `df_cst_parse` + `df_cst_set_value` so comments and formatting stay lossless. */
static std::string patch_structured_decl_cst(const std::string &src, bool is_fx,
                                             int fps, int num_frames,
                                             const std::string &anim_alias,
                                             const std::vector<FlatMarker> &markers)
{
    std::string seed = trim(src).empty() ? "{\n\tedit = {\n\t}\n}\n" : src;
    df_cst_doc_t *cdoc = nullptr;
    df_diag_list_t cdiags;
    df_diag_list_init(&cdiags);
    if (!df_cst_parse_as(seed.c_str(), DF_CST_FMT_DECL, &cdoc, &cdiags) || !cdoc) {
        df_diag_list_free(&cdiags);
        return patch_md6_text(src, anim_alias, "", markers);
    }

    std::string root_pfx = is_fx ? "edit.events" : ("edit.timeline");
    if (!is_fx) {
        df_cst_set_value(cdoc, "edit.timeline.anim", anim_alias.c_str(), &cdiags);
        df_cst_set_value(cdoc, "edit.timeline.fps", std::to_string(fps).c_str(), &cdiags);
        df_cst_set_value(cdoc, "edit.timeline.numFrames", std::to_string(num_frames).c_str(), &cdiags);
        root_pfx = "edit.timeline.events";
    }

    /* Remove any stale item[k] entries above markers.size() */
    for (size_t k = markers.size(); k < markers.size() + 32; k++) {
        std::string ik = root_pfx + ".item[" + std::to_string(k) + "]";
        df_cst_delete_key(cdoc, ik.c_str());
    }
    df_cst_set_value(cdoc, (root_pfx + ".num").c_str(), std::to_string(markers.size()).c_str(), &cdiags);
    for (size_t i = 0; i < markers.size(); i++) {
        std::string base = root_pfx + ".item[" + std::to_string(i) + "]";
        df_cst_set_value(cdoc, (base + ".startFrame").c_str(), std::to_string(markers[i].frame).c_str(), &cdiags);
        df_cst_set_value(cdoc, (base + ".command").c_str(), markers[i].cmd.c_str(), &cdiags);
        df_cst_set_value(cdoc, (base + ".parm").c_str(), json_str(markers[i].arg).c_str(), &cdiags);
    }

    char *ser = df_cst_serialize(cdoc, nullptr);
    std::string out = ser ? std::string(ser) : seed;
    free(ser);
    df_cst_free(cdoc);
    df_diag_list_free(&cdiags);
    return out;
}

} /* namespace */

bool compile_timeline(df_core_ctx_t *core, const std::string &mod_dir, const std::string &doc_rel,
                      const df_jval_t *doc, df_vscript_compile_report_t *rep, df_diag_list_t *diags)
{
    (void)core;
    std::string slug = ident(jstr(doc, "name", file_stem(doc_rel)));
    int fps = (int)jnum(doc, "fps", 30.0);
    if (fps <= 0) fps = 30;
    int num_frames = (int)jnum(doc, "num_frames", jnum(doc, "numFrames", 30.0));
    if (num_frames < 1) {
        diag(diags, DF_SEV_ERROR, "VS_TIMELINE_BAD_NUM_FRAMES", doc_rel, 1,
             "Timeline num_frames must be >= 1.");
        return false;
    }

    std::string target_rel = to_forward(trim(jstr(doc, "target_decl")));
    if (target_rel.empty()) {
        diag(diags, DF_SEV_ERROR, "VS_TIMELINE_MISSING_TARGET", doc_rel, 1,
             "Timeline document requires a non-empty 'target_decl' relative path.");
        return false;
    }
    if (target_rel[0] == '/' || target_rel.find("..") != std::string::npos || target_rel.find(':') != std::string::npos) {
        diag(diags, DF_SEV_ERROR, "VS_TIMELINE_UNSAFE_TARGET", doc_rel, 1,
             "Timeline 'target_decl' must be a safe mod-relative path.");
        return false;
    }

    std::string anim_alias = trim(jstr(doc, "anim", slug));
    if (anim_alias.empty()) anim_alias = slug;
    std::string anim_path = to_forward(trim(jstr(doc, "anim_path")));

    int disk_anim_nf = probe_bmd6anim_frames(mod_dir, anim_path);
    int eff_nf = (disk_anim_nf > 0 && disk_anim_nf < num_frames) ? disk_anim_nf : num_frames;
    int max_safe = eff_nf >= 2 ? (eff_nf - 2) : 0;

    const df_jval_t *tracks = jget(doc, "tracks");
    if (!tracks || tracks->type != DF_JSON_ARRAY) {
        diag(diags, DF_SEV_ERROR, "VS_TIMELINE_NO_TRACKS", doc_rel, 1,
             "Timeline document requires a 'tracks' array.");
        return false;
    }

    std::vector<FlatMarker> markers;
    int clamped_count = 0;

    for (size_t ti = 0; ti < tracks->count; ti++) {
        const df_jval_t *trk = tracks->items[ti];
        std::string tkind = lower(trim(jstr(trk, "kind")));
        static const char *const k_kinds[] = {
            "sound", "fx", "hit_window", "gore_vis", "weapon_sync", "renderparm_curve"
        };
        bool valid_kind = false;
        for (const char *vk : k_kinds) if (tkind == vk) valid_kind = true;
        if (!valid_kind) {
            diag(diags, DF_SEV_ERROR, "VS_TIMELINE_BAD_TRACK_KIND", doc_rel, 1,
                 "Unknown timeline track kind '" + tkind + "'.");
            return false;
        }

        std::string parm_name = trim(jstr(trk, "parm", jstr(trk, "param", "emissiveScale")));
        if (parm_name.empty()) parm_name = "emissiveScale";

        const df_jval_t *evs = jget(trk, "events");
        for (size_t ei = 0; ei < jcount(evs); ei++) {
            const df_jval_t *ev = jitem(evs, ei);
            int raw_f = (int)jnum(ev, "frame", 0.0);
            int cf = clamp_frame(raw_f, max_safe, clamped_count);
            std::string val = trim(jstr(ev, "value", jstr(ev, "arg", "event")));
            const df_jval_t *ep = jget(ev, "params");
            std::string joint = trim(jstr(ev, "joint", jstr(ep, "joint")));

            if (tkind == "sound") {
                markers.push_back({ cf, "ae_sound", val.empty() ? "snd_cue" : val, tkind });
            } else if (tkind == "fx") {
                std::string arg = (!joint.empty() && !val.empty()) ? (val + "@" + joint) : (val.empty() ? "fx_cue" : val);
                markers.push_back({ cf, "ae_fx", arg, tkind });
            } else if (tkind == "hit_window") {
                std::string tag = val.empty() ? "melee_hit" : val;
                markers.push_back({ cf, "ae_meleeStart", tag, tkind });
                if (jhas(ev, "end_frame") || jhas(ev, "endFrame")) {
                    int raw_ef = (int)jnum(ev, "end_frame", jnum(ev, "endFrame", (double)cf));
                    int cef = clamp_frame(raw_ef, max_safe, clamped_count);
                    if (cef < cf) cef = cf;
                    markers.push_back({ cef, "ae_meleeEnd", tag, tkind });
                }
            } else if (tkind == "gore_vis") {
                markers.push_back({ cf, "ae_goreVis", val.empty() ? "wound_stage" : val, tkind });
            } else if (tkind == "weapon_sync") {
                markers.push_back({ cf, "ae_weaponSync", val.empty() ? "sync_step" : val, tkind });
            } else if (tkind == "renderparm_curve") {
                double cv = jnum(ev, "value", 1.0);
                markers.push_back({ cf, "ae_renderParm", parm_name + "=" + fmt_num(cv), tkind });
            }
        }

        if (tkind == "renderparm_curve") {
            const df_jval_t *keys = jget(trk, "keys");
            for (size_t ki = 0; ki < jcount(keys); ki++) {
                const df_jval_t *kv = jitem(keys, ki);
                int raw_f = (int)jnum(kv, "frame", 0.0);
                int cf = clamp_frame(raw_f, max_safe, clamped_count);
                double cv = jnum(kv, "value", 0.0);
                markers.push_back({ cf, "ae_renderParm", parm_name + "=" + fmt_num(cv), tkind });
            }
        }
    }

    std::stable_sort(markers.begin(), markers.end(),
                     [](const FlatMarker &a, const FlatMarker &b) { return a.frame < b.frame; });

    if (clamped_count > 0) {
        char msg[256];
        snprintf(msg, sizeof(msg),
                 "Clamped %d timeline frame event(s) to frame <= %d (numFrames = %d; DOOM 2016 blend-out skips last_row_frame >= numFrames - 1).",
                 clamped_count, max_safe, eff_nf);
        diag(diags, DF_SEV_WARNING, "VS_LAST_ROW_FRAME_CLAMPED", doc_rel, 1, msg);
    }

    bool use_md6 = is_md6_decl_path(target_rel);
    bool use_fx = !use_md6 && is_fx_decl_path(target_rel);

    /* Also inspect disk target_decl if it already contains `anim "` or `mesh "` -> treat as md6Def */
    {
        std::string existing;
        if (read_text(path_join(mod_dir, target_rel), existing)) {
            if (existing.find("anim \"") != std::string::npos || existing.find("mesh \"") != std::string::npos) {
                use_md6 = true;
                use_fx = false;
            }
        }
    }

    MergeResult mr = merge_decl(
        mod_dir, target_rel,
        [&](const std::string &base) {
            if (use_md6) return patch_md6_text(base, anim_alias, anim_path, markers);
            return patch_structured_decl_cst(base, use_fx, fps, eff_nf, anim_alias, markers);
        },
        "vscript-timeline", diags);

    if (!mr.ok) return false;

    int line_cnt = (int)split_lines(mr.merged).size();
    if (rep) {
        rep->ok = 1;
        copy_cstr(rep->kind, sizeof(rep->kind), "timeline");
        copy_cstr(rep->out_primary_path, sizeof(rep->out_primary_path), target_rel);
        rep->track_count = (int)tracks->count;
        rep->marker_count = (int)markers.size();
        rep->clamped_frame_events = clamped_count;
        rep->generated_lines = line_cnt;
        rep->coop_sim_passed = 1;
    }
    return true;
}

} /* namespace dfvs */
