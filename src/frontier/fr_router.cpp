/* fr_router.cpp -- Conflict-free router across Frontier Studios Group A (Lane 3) and Group B (Lane 4).
 * Pure 7-bit ASCII.
 */
#ifndef WIN32_LEAN_AND_MEAN
#define WIN32_LEAN_AND_MEAN
#endif
#include <windows.h>

#include "df_frontier.h"
#include "../cli/cli_internal.h"
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <string>
#include <vector>

namespace {

static char *fr_dup(const std::string &s)
{
    char *p = static_cast<char *>(std::malloc(s.size() + 1));
    if (p) std::memcpy(p, s.c_str(), s.size() + 1);
    return p;
}

static bool is_group_a(const char *studio)
{
    if (!studio) return false;
    return _stricmp(studio, "playable") == 0 ||
           _stricmp(studio, "items") == 0 ||
           _stricmp(studio, "director") == 0;
}

static bool is_group_b(const char *studio)
{
    if (!studio) return false;
    return _stricmp(studio, "kiosk") == 0 ||
           _stricmp(studio, "narrative") == 0 ||
           _stricmp(studio, "atmosphere") == 0;
}

static const char *infer_studio_from_sidecar(const char *rel)
{
    if (!rel) return "";
    if (std::strstr(rel, "/playable/") || std::strstr(rel, "\\playable\\") ||
        std::strstr(rel, ".playable.json") || std::strstr(rel, ".vehicle.json") ||
        std::strstr(rel, ".turret.json")) return "playable";
    if (std::strstr(rel, "/items/") || std::strstr(rel, "\\items\\") ||
        std::strstr(rel, ".equipment.json") || std::strstr(rel, ".powerup.json") ||
        std::strstr(rel, ".perk.json") || std::strstr(rel, ".loot.json")) return "items";
    if (std::strstr(rel, "/director/") || std::strstr(rel, "\\director\\") ||
        std::strstr(rel, ".squadmate.json") || std::strstr(rel, ".wave_director.json")) return "director";
    if (std::strstr(rel, "/kiosk/") || std::strstr(rel, "\\kiosk\\") ||
        std::strstr(rel, "/kiosks/") || std::strstr(rel, "\\kiosks\\") ||
        std::strstr(rel, "/kits/") || std::strstr(rel, "\\kits\\") ||
        std::strstr(rel, ".kiosk.json") || std::strstr(rel, ".prefab_kit.json")) return "kiosk";
    if (std::strstr(rel, "/narrative/") || std::strstr(rel, "\\narrative\\") ||
        std::strstr(rel, ".music.json") || std::strstr(rel, ".dialogue.json") ||
        std::strstr(rel, ".codex.json")) return "narrative";
    if (std::strstr(rel, "/atmosphere/") || std::strstr(rel, "\\atmosphere\\") ||
        std::strstr(rel, ".atmosphere.json")) return "atmosphere";
    return "";
}

static void scan_studio_dir(const std::string &mod_dir, const std::string &sub_rel,
                            const std::string &studio_tag, std::vector<std::pair<std::string, std::string>> &out)
{
    std::string pat = mod_dir + "\\" + sub_rel + "\\*.json";
    for (char &c : pat) if (c == '/') c = '\\';
    WIN32_FIND_DATAA fd;
    HANDLE h = FindFirstFileA(pat.c_str(), &fd);
    if (h == INVALID_HANDLE_VALUE) return;
    do {
        if ((fd.dwFileAttributes & FILE_ATTRIBUTE_DIRECTORY) != 0) continue;
        std::string fn = fd.cFileName;
        if (fn.size() >= 15 && fn.compare(fn.size() - 15, 15, ".sourcemap.json") == 0) continue;
        std::string rel = sub_rel + "/" + fn;
        for (char &c : rel) if (c == '\\') c = '/';
        out.push_back({ studio_tag, rel });
    } while (FindNextFileA(h, &fd));
    FindClose(h);
}

static void json_escape_append(std::string &out, const std::string &s)
{
    out.push_back('"');
    for (unsigned char c : s) {
        if (c == '"') out += "\\\"";
        else if (c == '\\') out += "\\\\";
        else if (c == '\n') out += "\\n";
        else if (c == '\r') out += "\\r";
        else if (c == '\t') out += "\\t";
        else if (c >= 0x20 && c < 0x7F) out.push_back(static_cast<char>(c));
    }
    out.push_back('"');
}

} /* namespace */

extern "C" char *df_frontier_list_json(const char *mod_dir, const char *studio_opt, df_diag_list_t *diags)
{
    (void)diags;
    if (!mod_dir || !mod_dir[0]) return fr_dup("{\"ok\":true,\"items\":[]}");
    static const struct { const char *studio; const char *dir; } kDirs[] = {
        { "playable",   ".studio/frontier/playable" },
        { "items",      ".studio/frontier/items" },
        { "kiosk",      ".studio/frontier/kiosk" },
        { "kiosk",      ".studio/frontier/kiosks" },
        { "kiosk",      ".studio/frontier/kits" },
        { "narrative",  ".studio/frontier/narrative" },
        { "atmosphere", ".studio/frontier/atmosphere" },
        { "director",   ".studio/frontier/director" }
    };
    std::vector<std::pair<std::string, std::string>> found;
    for (size_t i = 0; i < sizeof(kDirs) / sizeof(kDirs[0]); ++i) {
        if (studio_opt && studio_opt[0] && _stricmp(studio_opt, kDirs[i].studio) != 0) continue;
        scan_studio_dir(mod_dir, kDirs[i].dir, kDirs[i].studio, found);
    }
    std::string js = "{\"ok\":true,\"items\":[";
    for (size_t i = 0; i < found.size(); ++i) {
        if (i) js.push_back(',');
        js += "{\"studio\":";
        json_escape_append(js, found[i].first);
        js += ",\"sidecar_path\":";
        json_escape_append(js, found[i].second);
        js.push_back('}');
    }
    js += "]}";
    return fr_dup(js);
}

extern "C" int df_frontier_init_doc(df_core_ctx_t *core_opt, const char *mod_dir, const char *studio,
                                    const char *subkind, const char *slug, const char *template_id,
                                    char *out_sidecar_rel, size_t out_cap, df_diag_list_t *diags)
{
    if (out_sidecar_rel && out_cap > 0) out_sidecar_rel[0] = '\0';
    if (is_group_a(studio)) {
        return df_frontier_group_a_init(core_opt, mod_dir, studio, subkind, slug, template_id,
                                        out_sidecar_rel, out_cap, diags);
    }
    if (is_group_b(studio)) {
        return df_frontier_group_b_init(core_opt, mod_dir, studio, subkind, slug, template_id,
                                        out_sidecar_rel, out_cap, diags);
    }
    df_diag_add(diags, 0, DF_SEV_ERROR, "DF_FRONTIER_UNKNOWN_STUDIO", studio ? studio : "", 0,
                "Unknown frontier studio (expected playable, items, kiosk, narrative, atmosphere, or director).");
    return 0;
}

extern "C" char *df_frontier_preview_json(df_core_ctx_t *core_opt, const char *mod_dir_opt,
                                          const char *studio, const char *doc_json_text, df_diag_list_t *diags)
{
    if (is_group_a(studio)) {
        return df_frontier_group_a_preview(core_opt, mod_dir_opt, studio, doc_json_text, diags);
    }
    if (is_group_b(studio)) {
        return df_frontier_group_b_preview(core_opt, mod_dir_opt, studio, doc_json_text, diags);
    }
    df_diag_add(diags, 0, DF_SEV_ERROR, "DF_FRONTIER_UNKNOWN_STUDIO", studio ? studio : "", 0,
                "Unknown frontier studio for preview.");
    return fr_dup("{\"ok\":false,\"error\":\"Unknown frontier studio.\"}");
}

extern "C" int df_frontier_compile_doc(df_core_ctx_t *core_opt, const char *mod_dir,
                                       const char *sidecar_rel_path, df_frontier_report_t *out_rep,
                                       df_diag_list_t *diags)
{
    const char *st = infer_studio_from_sidecar(sidecar_rel_path);
    if (is_group_a(st)) {
        return df_frontier_group_a_compile(core_opt, mod_dir, st, sidecar_rel_path, out_rep, diags);
    }
    if (is_group_b(st)) {
        return df_frontier_group_b_compile(core_opt, mod_dir, st, sidecar_rel_path, out_rep, diags);
    }
    df_diag_add(diags, 0, DF_SEV_ERROR, "DF_FRONTIER_UNKNOWN_SIDECAR",
                sidecar_rel_path ? sidecar_rel_path : "", 0,
                "Could not infer frontier studio from sidecar path.");
    return 0;
}

extern "C" char *df_frontier_dispatch_json(df_core_ctx_t *core_opt, const char *mod_dir,
                                           const char *studio, const char *action,
                                           const char *payload_json, df_diag_list_t *diags)
{
    const char *act = (action && action[0]) ? action : "list";
    df_jval_t *args = (payload_json && payload_json[0])
                    ? df_json_parse(payload_json, std::strlen(payload_json), nullptr, 0)
                    : nullptr;
    const char *eff_studio = (studio && studio[0]) ? studio : df_json_str(args, "studio", "");

    if (_stricmp(act, "list") == 0) {
        char *res = df_frontier_list_json(mod_dir, eff_studio, diags);
        df_json_free(args);
        return res;
    }
    if (_stricmp(act, "init") == 0) {
        char out_rel[1024] = "";
        const char *subkind = df_json_str(args, "subkind", "");
        const char *slug = df_json_str(args, "slug", df_json_str(args, "name", "new_frontier"));
        const char *tpl = df_json_str(args, "template_id", df_json_str(args, "template", ""));
        int ok = df_frontier_init_doc(core_opt, mod_dir, eff_studio, subkind, slug, tpl,
                                      out_rel, sizeof(out_rel), diags);
        df_json_free(args);
        std::string js = std::string("{\"ok\":") + (ok ? "true" : "false") + ",\"sidecar_path\":";
        json_escape_append(js, out_rel);
        js.push_back('}');
        return fr_dup(js);
    }
    if (_stricmp(act, "preview") == 0) {
        const char *doc_txt = df_json_str(args, "doc_json", "");
        std::string owned_doc;
        if (doc_txt && doc_txt[0]) {
            owned_doc = doc_txt;
        } else if (payload_json && payload_json[0]) {
            owned_doc = payload_json;
        }
        std::string st_copy = eff_studio ? eff_studio : "";
        df_json_free(args);
        return df_frontier_preview_json(core_opt, mod_dir, st_copy.c_str(), owned_doc.c_str(), diags);
    }
    if (_stricmp(act, "compile") == 0) {
        const char *sc = df_json_str(args, "sidecar_path", df_json_str(args, "rel_path", ""));
        std::string sc_copy = sc ? sc : "";
        df_json_free(args);
        df_frontier_report_t rep;
        std::memset(&rep, 0, sizeof(rep));
        int ok = df_frontier_compile_doc(core_opt, mod_dir, sc_copy.c_str(), &rep, diags);
        std::string js = std::string("{\"ok\":") + (ok ? "true" : "false") + ",\"studio\":";
        json_escape_append(js, rep.studio);
        js += ",\"subkind\":"; json_escape_append(js, rep.subkind);
        js += ",\"slug\":"; json_escape_append(js, rep.slug);
        js += ",\"sidecar_path\":"; json_escape_append(js, rep.sidecar_path);
        js += ",\"primary_decl_path\":"; json_escape_append(js, rep.primary_decl_path);
        js += ",\"script_path\":"; json_escape_append(js, rep.script_path);
        js += ",\"artifact_path\":"; json_escape_append(js, rep.artifact_path);
        char nbuf[96];
        std::snprintf(nbuf, sizeof(nbuf), ",\"files_written\":%d,\"elapsed_ms\":%.2f}",
                      rep.files_written, rep.elapsed_ms);
        js += nbuf;
        return fr_dup(js);
    }
    df_json_free(args);
    df_diag_add(diags, 0, DF_SEV_ERROR, "DF_FRONTIER_BAD_ACTION", act, 0,
                "Expected list, init, preview, or compile.");
    return fr_dup("{\"ok\":false,\"error\":\"Unsupported frontier action.\"}");
}
