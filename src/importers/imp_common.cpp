/* imp_common.cpp -- Shared filesystem, JSON, 3-way CST + undo.journal writer,
 * glTF 2.0 (.glb) emitter, MD6 rig/anim cooker, Wwise soundbank helper, and
 * child-local-Y idDeclAF ragdoll builder for clean-room cross-game importers.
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
#include <cstdarg>
#include <cstdio>
#include <cstdlib>
#include <cstring>

/* ---------------- String Builder ---------------- */

void imp_strbuf_t::puts_raw(const char *s)
{
    if (s && s[0]) buf.append(s);
}

void imp_strbuf_t::put_json_str(const char *s)
{
    buf.push_back('"');
    if (s) {
        for (const unsigned char *p = (const unsigned char *)s; *p; ++p) {
            unsigned char c = *p;
            if (c == '"') buf.append("\\\"");
            else if (c == '\\') buf.append("\\\\");
            else if (c == '\b') buf.append("\\b");
            else if (c == '\f') buf.append("\\f");
            else if (c == '\n') buf.append("\\n");
            else if (c == '\r') buf.append("\\r");
            else if (c == '\t') buf.append("\\t");
            else if (c < 0x20u) {
                char esc[8];
                snprintf(esc, sizeof(esc), "\\u%04x", (unsigned)c);
                buf.append(esc);
            } else {
                buf.push_back((char)c);
            }
        }
    }
    buf.push_back('"');
}

void imp_strbuf_t::appendf(const char *fmt, ...)
{
    char stack_buf[1024];
    va_list ap;
    va_start(ap, fmt);
    int n = vsnprintf(stack_buf, sizeof(stack_buf), fmt, ap);
    va_end(ap);
    if (n < 0) return;
    if ((size_t)n < sizeof(stack_buf)) {
        buf.append(stack_buf, (size_t)n);
        return;
    }
    std::vector<char> dyn((size_t)n + 1u);
    va_start(ap, fmt);
    vsnprintf(dyn.data(), dyn.size(), fmt, ap);
    va_end(ap);
    buf.append(dyn.data(), (size_t)n);
}

char *imp_strbuf_t::detach_malloc() const
{
    char *out = (char *)malloc(buf.size() + 1u);
    if (!out) return NULL;
    memcpy(out, buf.data(), buf.size());
    out[buf.size()] = '\0';
    return out;
}

/* ---------------- String & Path Helpers ---------------- */

std::string imp_norm_slashes(const std::string &s)
{
    std::string r = s;
    for (size_t i = 0; i < r.size(); ++i) {
        if (r[i] == '\\') r[i] = '/';
    }
    while (r.size() > 1u && r.back() == '/' && r[r.size() - 2u] != ':') {
        r.pop_back();
    }
    return r;
}

std::string imp_win_slashes(const std::string &s)
{
    std::string r = s;
    for (size_t i = 0; i < r.size(); ++i) {
        if (r[i] == '/') r[i] = '\\';
    }
    while (r.size() > 1u && r.back() == '\\' && r[r.size() - 2u] != ':') {
        r.pop_back();
    }
    return r;
}

std::string imp_to_lower(const std::string &s)
{
    std::string r = s;
    for (size_t i = 0; i < r.size(); ++i) {
        r[i] = (char)tolower((unsigned char)r[i]);
    }
    return r;
}

std::string imp_join_path(const std::string &a, const std::string &b)
{
    if (a.empty()) return imp_win_slashes(b);
    if (b.empty()) return imp_win_slashes(a);
    std::string wa = imp_win_slashes(a);
    std::string wb = imp_win_slashes(b);
    while (!wb.empty() && wb.front() == '\\') wb.erase(wb.begin());
    if (!wa.empty() && wa.back() == '\\') return wa + wb;
    return wa + "\\" + wb;
}

std::string imp_filename_stem(const std::string &path)
{
    std::string norm = imp_norm_slashes(path);
    size_t sl = norm.find_last_of('/');
    std::string base = (sl == std::string::npos) ? norm : norm.substr(sl + 1u);
    /* Strip compound .md6.decl / .import.json or single extension */
    if (imp_ends_with_ci(base, ".md6.decl")) {
        return base.substr(0, base.size() - 9u);
    }
    if (imp_ends_with_ci(base, ".import.json")) {
        return base.substr(0, base.size() - 12u);
    }
    size_t dot = base.find_last_of('.');
    if (dot != std::string::npos && dot > 0u) {
        return base.substr(0, dot);
    }
    return base;
}

std::string imp_filename_ext_lower(const std::string &path)
{
    std::string norm = imp_norm_slashes(path);
    size_t sl = norm.find_last_of('/');
    std::string base = (sl == std::string::npos) ? norm : norm.substr(sl + 1u);
    size_t dot = base.find_last_of('.');
    if (dot == std::string::npos) return "";
    return imp_to_lower(base.substr(dot));
}

std::string imp_parent_dir(const std::string &path)
{
    std::string norm = imp_norm_slashes(path);
    size_t sl = norm.find_last_of('/');
    if (sl == std::string::npos) return "";
    return norm.substr(0, sl);
}

std::string imp_sanitize_ident(const char *raw, const char *fallback)
{
    std::string out;
    if (raw) {
        std::string stem = imp_filename_stem(raw);
        for (size_t i = 0; i < stem.size(); ++i) {
            unsigned char c = (unsigned char)stem[i];
            if (isalnum(c)) {
                out.push_back((char)tolower(c));
            } else if (c == '_' || c == '-' || c == ' ' || c == '.') {
                if (!out.empty() && out.back() != '_') out.push_back('_');
            }
        }
    }
    while (!out.empty() && out.back() == '_') out.pop_back();
    while (!out.empty() && out.front() == '_') out.erase(out.begin());
    if (!out.empty() && isdigit((unsigned char)out.front())) {
        out.insert(out.begin(), 'a');
    }
    if (out.empty()) out = (fallback && fallback[0]) ? fallback : "imported_asset";
    if (out.size() > 40u) out.resize(40u);
    return out;
}

bool imp_ci_contains(const std::string &hay, const char *needle)
{
    if (!needle || !needle[0]) return true;
    size_t nl = strlen(needle);
    if (nl > hay.size()) return false;
    for (size_t i = 0; i + nl <= hay.size(); ++i) {
        if (_strnicmp(hay.c_str() + i, needle, nl) == 0) return true;
    }
    return false;
}

bool imp_ends_with_ci(const std::string &s, const char *suffix)
{
    if (!suffix) return false;
    size_t sl = strlen(suffix);
    if (sl > s.size()) return false;
    return _strnicmp(s.c_str() + (s.size() - sl), suffix, sl) == 0;
}

bool imp_starts_with_ci(const std::string &s, const char *prefix)
{
    if (!prefix) return false;
    size_t pl = strlen(prefix);
    if (pl > s.size()) return false;
    return _strnicmp(s.c_str(), prefix, pl) == 0;
}

/* ---------------- Filesystem Helpers ---------------- */

bool imp_file_exists(const std::string &path)
{
    if (path.empty()) return false;
    std::string wp = imp_win_slashes(path);
    DWORD attr = GetFileAttributesA(wp.c_str());
    return (attr != INVALID_FILE_ATTRIBUTES) && ((attr & FILE_ATTRIBUTE_DIRECTORY) == 0);
}

bool imp_dir_exists(const std::string &path)
{
    if (path.empty()) return false;
    std::string wp = imp_win_slashes(path);
    DWORD attr = GetFileAttributesA(wp.c_str());
    return (attr != INVALID_FILE_ATTRIBUTES) && ((attr & FILE_ATTRIBUTE_DIRECTORY) != 0);
}

bool imp_ensure_dir(const std::string &dir_path)
{
    if (dir_path.empty()) return false;
    std::string wp = imp_win_slashes(dir_path);
    for (size_t i = 1; i < wp.size(); ++i) {
        if (wp[i] == '\\') {
            if (i == 2 && wp[1] == ':') continue;
            std::string sub = wp.substr(0, i);
            CreateDirectoryA(sub.c_str(), NULL);
        }
    }
    CreateDirectoryA(wp.c_str(), NULL);
    return imp_dir_exists(wp);
}

bool imp_ensure_parent_dir(const std::string &file_path)
{
    std::string wp = imp_win_slashes(file_path);
    size_t sl = wp.find_last_of('\\');
    if (sl == std::string::npos) return true;
    if (sl == 2 && wp[1] == ':') return true;
    return imp_ensure_dir(wp.substr(0, sl));
}

bool imp_read_file_bytes(const std::string &path, std::vector<uint8_t> *out)
{
    if (!out) return false;
    out->clear();
    std::string wp = imp_win_slashes(path);
    FILE *f = fopen(wp.c_str(), "rb");
    if (!f) return false;
    if (fseek(f, 0, SEEK_END) != 0) { fclose(f); return false; }
    long sz = ftell(f);
    if (sz < 0) { fclose(f); return false; }
    if (fseek(f, 0, SEEK_SET) != 0) { fclose(f); return false; }
    out->resize((size_t)sz);
    size_t got = sz > 0 ? fread(out->data(), 1, (size_t)sz, f) : 0;
    fclose(f);
    return got == (size_t)sz;
}

bool imp_read_file_text(const std::string &path, std::string *out)
{
    if (!out) return false;
    std::vector<uint8_t> raw;
    if (!imp_read_file_bytes(path, &raw)) return false;
    out->assign((const char *)raw.data(), raw.size());
    return true;
}

bool imp_write_raw_bytes(const std::string &path, const void *data, size_t len)
{
    if (path.empty() || (!data && len > 0)) return false;
    imp_ensure_parent_dir(path);
    std::string wp = imp_win_slashes(path);
    FILE *f = fopen(wp.c_str(), "wb");
    if (!f) return false;
    size_t put = len > 0 ? fwrite(data, 1, len, f) : 0;
    fclose(f);
    return put == len;
}

static void walk_dir_rec(const std::string &root_win, const std::string &rel_prefix,
                         std::vector<std::string> *out)
{
    std::string pat = rel_prefix.empty()
        ? (root_win + "\\*")
        : (root_win + "\\" + imp_win_slashes(rel_prefix) + "\\*");
    WIN32_FIND_DATAA fd;
    HANDLE h = FindFirstFileExA(pat.c_str(), FindExInfoBasic, &fd, FindExSearchNameMatch, NULL, 0);
    if (h == INVALID_HANDLE_VALUE) return;
    do {
        if (strcmp(fd.cFileName, ".") == 0 || strcmp(fd.cFileName, "..") == 0) continue;
        std::string child_rel = rel_prefix.empty()
            ? std::string(fd.cFileName)
            : (rel_prefix + "/" + fd.cFileName);
        if (fd.dwFileAttributes & FILE_ATTRIBUTE_DIRECTORY) {
            walk_dir_rec(root_win, child_rel, out);
        } else {
            out->push_back(imp_norm_slashes(child_rel));
        }
    } while (FindNextFileA(h, &fd));
    FindClose(h);
}

void imp_walk_files_recursive(const std::string &root_dir, std::vector<std::string> *out_rel_paths)
{
    if (!out_rel_paths) return;
    out_rel_paths->clear();
    if (!imp_dir_exists(root_dir)) return;
    walk_dir_rec(imp_win_slashes(root_dir), "", out_rel_paths);
    std::sort(out_rel_paths->begin(), out_rel_paths->end());
}

/* ---------------- Lightweight JSON Field Extractors ---------------- */

bool imp_json_extract_str(const std::string &json, const char *key, std::string *out_val)
{
    if (!key || !out_val) return false;
    std::string needle = std::string("\"") + key + "\"";
    size_t pos = 0;
    while ((pos = json.find(needle, pos)) != std::string::npos) {
        size_t p = pos + needle.size();
        while (p < json.size() && isspace((unsigned char)json[p])) ++p;
        if (p < json.size() && json[p] == ':') {
            ++p;
            while (p < json.size() && isspace((unsigned char)json[p])) ++p;
            if (p < json.size() && json[p] == '"') {
                ++p;
                std::string res;
                while (p < json.size()) {
                    char c = json[p++];
                    if (c == '"') {
                        *out_val = res;
                        return true;
                    }
                    if (c == '\\' && p < json.size()) {
                        char e = json[p++];
                        if (e == 'n') res.push_back('\n');
                        else if (e == 'r') res.push_back('\r');
                        else if (e == 't') res.push_back('\t');
                        else res.push_back(e);
                    } else {
                        res.push_back(c);
                    }
                }
            }
        }
        pos += needle.size();
    }
    return false;
}

bool imp_json_extract_int(const std::string &json, const char *key, int *out_val)
{
    if (!key || !out_val) return false;
    std::string needle = std::string("\"") + key + "\"";
    size_t pos = 0;
    while ((pos = json.find(needle, pos)) != std::string::npos) {
        size_t p = pos + needle.size();
        while (p < json.size() && isspace((unsigned char)json[p])) ++p;
        if (p < json.size() && json[p] == ':') {
            ++p;
            while (p < json.size() && isspace((unsigned char)json[p])) ++p;
            if (p < json.size() && (isdigit((unsigned char)json[p]) || json[p] == '-')) {
                *out_val = atoi(json.c_str() + p);
                return true;
            }
        }
        pos += needle.size();
    }
    return false;
}

/* ---------------- Rule-46 Salt & Non-Clobbering 3-Way CST Writers ---------------- */

static bool is_valid_rule46_salt(const std::string &s)
{
    if (s.size() != 8u) return false;
    if (s == "stock000") return false;
    if (!(s[0] >= 'a' && s[0] <= 'z')) return false;
    for (size_t i = 1; i < 8u; ++i) {
        char c = s[i];
        if (!((c >= 'a' && c <= 'z') || (c >= '0' && c <= '9'))) return false;
    }
    return true;
}

static std::string mint_deterministic_salt(const char *mod_dir, const char *target_name)
{
    std::string seed = std::string(mod_dir ? mod_dir : "") + "|" + (target_name ? target_name : "mod");
    uint32_t h1 = 2166136261u;
    uint32_t h2 = 0x9E3779B9u;
    for (size_t i = 0; i < seed.size(); ++i) {
        unsigned char c = (unsigned char)tolower((unsigned char)seed[i]);
        h1 ^= c;
        h1 *= 16777619u;
        h2 = (h2 ^ c) * 2246822519u + (uint32_t)i;
    }
    static const char k_alpha[] = "abcdefghijklmnopqrstuvwxyz";
    static const char k_alnum[] = "abcdefghijklmnopqrstuvwxyz0123456789";
    char salt[9];
    salt[0] = k_alpha[h1 % 26u];
    uint64_t mix = ((uint64_t)h1 << 32) | (uint64_t)h2;
    for (int i = 1; i < 8; ++i) {
        salt[i] = k_alnum[mix % 36ull];
        mix = mix * 6364136223846793005ull + 1442695040888963407ull;
    }
    salt[8] = '\0';
    if (strcmp(salt, "stock") == 0) salt[0] = 'x';
    return std::string(salt);
}

bool imp_write_cst_file(const char *mod_dir, const char *rel_path,
                        const std::string &new_cooked_text,
                        df_import_report_t *report, df_diag_list_t *diags)
{
    if (!mod_dir || !mod_dir[0] || !rel_path || !rel_path[0]) return false;
    std::string rel_norm = imp_norm_slashes(rel_path);
    std::string full_path = imp_join_path(mod_dir, rel_norm);

    if (!imp_file_exists(full_path)) {
        if (!df_undo_record_write(mod_dir, rel_norm.c_str(),
                                  (const unsigned char *)new_cooked_text.data(),
                                  new_cooked_text.size(), "importer", diags)) {
            return false;
        }
        if (!df_ledger_record_cooked_text(mod_dir, rel_norm.c_str(), new_cooked_text.c_str(), diags)) {
            return false;
        }
        if (report) report->files_written++;
        return true;
    }

    /* Existing file on disk: run non-clobbering 3-way CST merge preserving author keys & // comments,
     * then record transactional undo against the pre-import on-disk file, and update ledger baseline! */
    std::string ours_text;
    if (!imp_read_file_text(full_path, &ours_text)) {
        df_diag_add(diags, 0, DF_SEV_ERROR, "DF_IMPORT_READ_OURS_FAILED", rel_norm.c_str(), 0,
                    "Failed to read existing target file before 3-way CST merge.");
        return false;
    }

    char *base_raw = NULL;
    char base_sha[65] = { 0 };
    const char *base_for_merge = new_cooked_text.c_str();
    if (df_ledger_get_base_text(mod_dir, rel_norm.c_str(), &base_raw, base_sha, NULL) && base_raw) {
        base_for_merge = base_raw;
    }

    char *merged_text = NULL;
    int conflicts = 0;
    int merge_ok = df_cst_merge_3way(base_for_merge, new_cooked_text.c_str(), ours_text.c_str(),
                                     &merged_text, &conflicts, diags);
    if (base_raw) free(base_raw);
    if (!merge_ok || !merged_text) {
        if (merged_text) free(merged_text);
        return false;
    }

    if (report) {
        report->cst_merges_performed++;
        report->cst_conflicts_preserved += conflicts;
    }

    size_t merged_len = strlen(merged_text);
    int undo_ok = df_undo_record_write(mod_dir, rel_norm.c_str(),
                                       (const unsigned char *)merged_text, merged_len,
                                       "importer", diags);
    free(merged_text);
    if (!undo_ok) return false;

    if (!df_ledger_record_cooked_text(mod_dir, rel_norm.c_str(), new_cooked_text.c_str(), diags)) {
        return false;
    }
    if (report) report->files_written++;
    return true;
}

bool imp_prepare_mod_workspace(const char *mod_dir, const char *target_name,
                               const char *title_hint, const char *template_kind,
                               std::string *out_salt, df_import_report_t *report,
                               df_diag_list_t *diags)
{
    if (!mod_dir || !mod_dir[0] || !out_salt) return false;
    if (!df_studio_ensure_layout(mod_dir, diags)) return false;

    std::string mod_json_path = imp_join_path(mod_dir, "mod.json");
    std::string existing_json;
    std::string salt;

    if (imp_file_exists(mod_json_path) && imp_read_file_text(mod_json_path, &existing_json)) {
        std::string found_salt;
        if (imp_json_extract_str(existing_json, "salt", &found_salt) && is_valid_rule46_salt(found_salt)) {
            salt = found_salt;
        }
    }
    if (!is_valid_rule46_salt(salt)) {
        salt = mint_deterministic_salt(mod_dir, target_name);
    }
    *out_salt = salt;

    std::string mod_id = imp_sanitize_ident(target_name, "imported_mod");
    std::string title = (title_hint && title_hint[0]) ? std::string(title_hint) : mod_id;
    std::string existing_name;
    if (!existing_json.empty() && imp_json_extract_str(existing_json, "name", &existing_name) && !existing_name.empty()) {
        title = existing_name;
    }

    imp_strbuf_t sb;
    sb.puts_raw("{\n");
    sb.puts_raw("  \"name\": "); sb.put_json_str(title.c_str()); sb.puts_raw(",\n");
    sb.puts_raw("  \"author\": \"Doomforge Importer\",\n");
    sb.puts_raw("  \"version\": \"1.0.0\",\n");
    (void)template_kind;
    sb.puts_raw("  \"snapmap-plus\": {\n");
    sb.puts_raw("    \"format\": 2,\n");
    sb.appendf("    \"salt\": \"%s\"\n", salt.c_str());
    sb.puts_raw("  }\n");
    sb.puts_raw("}\n");

    return imp_write_cst_file(mod_dir, "mod.json", sb.buf, report, diags);
}

bool imp_write_binary_with_undo(const char *mod_dir, const char *rel_path,
                                const void *bytes, size_t len,
                                df_import_report_t *report, df_diag_list_t *diags)
{
    if (!mod_dir || !rel_path) return false;
    std::string rel_norm = imp_norm_slashes(rel_path);
    if (!df_undo_record_write(mod_dir, rel_norm.c_str(),
                              (const unsigned char *)bytes, len,
                              "importer", diags)) {
        return false;
    }
    if (report) report->files_written++;
    return true;
}

bool imp_stage_source_bytes(const char *mod_dir, const std::string &rel_stage_path,
                            const void *bytes, size_t len,
                            df_import_report_t *report)
{
    std::string full = imp_join_path(mod_dir, rel_stage_path);
    if (!imp_write_raw_bytes(full, bytes, len)) return false;
    if (report) report->files_written++;
    return true;
}

static bool commit_temp_cooked_file(const char *mod_dir, const std::string &temp_abs_path,
                                    const std::string &target_rel_path,
                                    df_import_report_t *report, df_diag_list_t *diags)
{
    std::vector<uint8_t> cooked;
    bool ok = imp_read_file_bytes(temp_abs_path, &cooked);
    DeleteFileA(imp_win_slashes(temp_abs_path).c_str());
    if (!ok) {
        df_diag_add(diags, 0, DF_SEV_ERROR, "DF_IMPORT_COOK_OUTPUT_MISSING",
                    target_rel_path.c_str(), 0, "Cooker did not produce expected output binary.");
        return false;
    }
    return imp_write_binary_with_undo(mod_dir, target_rel_path.c_str(),
                                      cooked.data(), cooked.size(), report, diags);
}

/* ---------------- Alpha Cutout & .bimage Cooking ---------------- */

bool imp_rgba_is_alpha_cutout(const uint8_t *rgba, int w, int h)
{
    if (!rgba || w <= 0 || h <= 0) return false;
    uint64_t total = (uint64_t)w * (uint64_t)h;
    uint64_t near_zero = 0;
    uint64_t opaque_px = 0;
    for (uint64_t i = 0; i < total; ++i) {
        unsigned a = rgba[i * 4ull + 3ull];
        if (a < 16u) near_zero++;
        else if (a > 240u) opaque_px++;
    }
    return (near_zero * 100ull >= total * 5ull) && (opaque_px * 100ull >= total * 10ull);
}

bool imp_cook_rgba_to_bimage(const char *mod_dir, const std::string &stage_png_rel,
                             const std::string &out_bimage_rel,
                             const uint8_t *rgba, int w, int h,
                             df_bimage_usage_t usage, bool *out_is_cutout,
                             df_import_report_t *report, df_diag_list_t *diags)
{
    bool cutout = imp_rgba_is_alpha_cutout(rgba, w, h);
    if (out_is_cutout) *out_is_cutout = cutout;

    std::string png_abs = imp_join_path(mod_dir, stage_png_rel);
    imp_ensure_parent_dir(png_abs);
    if (!df_image_write_png(png_abs.c_str(), w, h, rgba)) {
        df_diag_add(diags, 0, DF_SEV_ERROR, "DF_IMPORT_STAGE_PNG_FAILED",
                    stage_png_rel.c_str(), 0, "Failed to write staged RGBA8 PNG texture.");
        return false;
    }
    if (report) report->files_written++;

    std::string tmp_bim = imp_join_path(mod_dir, ".studio/local/_tmp_cook.bimage");
    imp_ensure_parent_dir(tmp_bim);

    df_cook_image_req_t ireq;
    memset(&ireq, 0, sizeof(ireq));
    ireq.usage = usage;
    ireq.input_path = png_abs.c_str();
    ireq.output_path = tmp_bim.c_str();
    ireq.generate_mips = 1;
    ireq.preserve_alpha_coverage = cutout ? 1 : 0;
    if (!df_cook_image(&ireq, diags)) {
        DeleteFileA(tmp_bim.c_str());
        return false;
    }
    return commit_temp_cooked_file(mod_dir, tmp_bim, out_bimage_rel, report, diags);
}

bool imp_cook_image_file_to_bimage(const char *mod_dir, const std::string &src_img_abs,
                                   const std::string &out_bimage_rel,
                                   df_bimage_usage_t usage, bool *out_is_cutout,
                                   df_import_report_t *report, df_diag_list_t *diags)
{
    uint8_t *rgba = NULL;
    int w = 0, h = 0;
    if (!df_image_load_rgba8(src_img_abs.c_str(), &rgba, &w, &h, diags) || !rgba) {
        return false;
    }
    bool cutout = imp_rgba_is_alpha_cutout(rgba, w, h);
    free(rgba);
    if (out_is_cutout) *out_is_cutout = cutout;

    std::string tmp_bim = imp_join_path(mod_dir, ".studio/local/_tmp_cook.bimage");
    imp_ensure_parent_dir(tmp_bim);

    df_cook_image_req_t ireq;
    memset(&ireq, 0, sizeof(ireq));
    ireq.usage = usage;
    ireq.input_path = src_img_abs.c_str();
    ireq.output_path = tmp_bim.c_str();
    ireq.generate_mips = 1;
    ireq.preserve_alpha_coverage = cutout ? 1 : 0;
    if (!df_cook_image(&ireq, diags)) {
        DeleteFileA(tmp_bim.c_str());
        return false;
    }
    return commit_temp_cooked_file(mod_dir, tmp_bim, out_bimage_rel, report, diags);
}

/* ---------------- Audio (.wav -> Wwise v113 .wem + .bnk) ---------------- */

static void put_le16(std::vector<uint8_t> &b, uint16_t v)
{
    b.push_back((uint8_t)(v & 0xFFu));
    b.push_back((uint8_t)((v >> 8) & 0xFFu));
}

static void put_le32(std::vector<uint8_t> &b, uint32_t v)
{
    b.push_back((uint8_t)(v & 0xFFu));
    b.push_back((uint8_t)((v >> 8) & 0xFFu));
    b.push_back((uint8_t)((v >> 16) & 0xFFu));
    b.push_back((uint8_t)((v >> 24) & 0xFFu));
}

void imp_make_synth_pcm_wav(std::vector<uint8_t> *out_wav, int sample_rate, int num_samples, float freq_hz)
{
    if (!out_wav) return;
    out_wav->clear();
    if (sample_rate <= 0) sample_rate = 22050;
    if (num_samples <= 0) num_samples = 2205;
    uint32_t data_bytes = (uint32_t)num_samples * 2u;
    uint32_t riff_size = 36u + data_bytes;

    out_wav->insert(out_wav->end(), { 'R', 'I', 'F', 'F' });
    put_le32(*out_wav, riff_size);
    out_wav->insert(out_wav->end(), { 'W', 'A', 'V', 'E', 'f', 'm', 't', ' ' });
    put_le32(*out_wav, 16u);
    put_le16(*out_wav, 1u); /* PCM */
    put_le16(*out_wav, 1u); /* mono */
    put_le32(*out_wav, (uint32_t)sample_rate);
    put_le32(*out_wav, (uint32_t)sample_rate * 2u);
    put_le16(*out_wav, 2u);
    put_le16(*out_wav, 16u);
    out_wav->insert(out_wav->end(), { 'd', 'a', 't', 'a' });
    put_le32(*out_wav, data_bytes);

    for (int i = 0; i < num_samples; ++i) {
        float t = (float)i / (float)sample_rate;
        float env = 1.0f - ((float)i / (float)num_samples);
        float s = sinf(2.0f * 3.14159265f * freq_hz * t) * env * 12000.0f;
        int16_t pcm = (int16_t)s;
        put_le16(*out_wav, (uint16_t)pcm);
    }
}

static uint32_t fnv1_32_lower(const char *s)
{
    uint32_t h = 2166136261u;
    for (const unsigned char *p = (const unsigned char *)s; *p; ++p) {
        h *= 16777619u;
        h ^= (uint32_t)tolower(*p);
    }
    return h ? h : 1u;
}

bool imp_cook_wavs_to_bnk(const char *mod_dir, const char *bank_name,
                          const std::string &out_bnk_rel,
                          const std::vector<imp_audio_clip_in_t> &clips,
                          df_import_report_t *report, df_diag_list_t *diags)
{
    if (clips.empty()) return true;
    std::string wem_dir = imp_join_path(mod_dir, ".studio/local/wem_cache");
    imp_ensure_dir(wem_dir);

    std::vector<std::string> wem_paths(clips.size());
    std::vector<df_cook_bnk_event_t> events(clips.size());

    for (size_t i = 0; i < clips.size(); ++i) {
        uint32_t sid = fnv1_32_lower(clips[i].event_name.c_str()) & 0x7FFFFFFFu;
        if (sid == 0u) sid = (uint32_t)(1000u + i);
        char wem_name[64];
        snprintf(wem_name, sizeof(wem_name), "%u.wem", sid);
        wem_paths[i] = imp_join_path(wem_dir, wem_name);

        df_cook_audio_req_t areq;
        memset(&areq, 0, sizeof(areq));
        areq.input_path = clips[i].stage_wav_abs.c_str();
        areq.out_wem_path = wem_paths[i].c_str();
        areq.use_pcm16 = 1;
        areq.loop_enabled = 0;
        if (!df_cook_wem(&areq, diags)) return false;

        memset(&events[i], 0, sizeof(events[i]));
        events[i].event_name = clips[i].event_name.c_str();
        events[i].wem_path = wem_paths[i].c_str();
        events[i].wem_short_id = sid;
        events[i].volume_db = 0.0f;
        events[i].attenuation_max_dist = 2500.0f;
    }

    std::string tmp_bnk = imp_join_path(mod_dir, ".studio/local/_tmp_cook.bnk");
    df_cook_bnk_req_t breq;
    memset(&breq, 0, sizeof(breq));
    breq.bank_name = bank_name;
    breq.out_bnk_path = tmp_bnk.c_str();
    breq.events = events.data();
    breq.event_count = events.size();
    breq.embed_media_didx = 1;
    if (!df_cook_soundbank(&breq, diags)) {
        DeleteFileA(tmp_bnk.c_str());
        return false;
    }
    return commit_temp_cooked_file(mod_dir, tmp_bnk, out_bnk_rel, report, diags);
}

/* ---------------- Skeletal Rig, glTF 2.0 (.glb), MD6 & idDeclAF Helpers ---------------- */

static void quat_mul(const float a[4], const float b[4], float out[4])
{
    float x = a[3] * b[0] + a[0] * b[3] + a[1] * b[2] - a[2] * b[1];
    float y = a[3] * b[1] - a[0] * b[2] + a[1] * b[3] + a[2] * b[0];
    float z = a[3] * b[2] + a[0] * b[1] - a[1] * b[0] + a[2] * b[3];
    float w = a[3] * b[3] - a[0] * b[0] - a[1] * b[1] - a[2] * b[2];
    float len = sqrtf(x * x + y * y + z * z + w * w);
    if (len > 1e-8f) { x /= len; y /= len; z /= len; w /= len; }
    else { x = y = z = 0.0f; w = 1.0f; }
    out[0] = x; out[1] = y; out[2] = z; out[3] = w;
}

void imp_rig_compute_world_mats(imp_rig_scene_t *rig)
{
    if (!rig) return;
    const float s1[3] = { 1.0f, 1.0f, 1.0f };
    for (size_t i = 0; i < rig->joints.size(); ++i) {
        imp_rig_joint_t &j = rig->joints[i];
        float loc[16];
        df_mat4_from_trs(j.local_pos, j.local_quat, s1, loc);
        if (j.parent >= 0 && (size_t)j.parent < i) {
            df_mat4_mul(rig->joints[(size_t)j.parent].world_mat, loc, j.world_mat);
        } else {
            memcpy(j.world_mat, loc, sizeof(loc));
        }
    }
}

void imp_make_default_humanoid_rig(const char *mat_logical, int joint_count,
                                   bool add_axe_socket, imp_rig_scene_t *out_rig)
{
    if (!out_rig) return;
    *out_rig = imp_rig_scene_t();
    if (joint_count < 6) joint_count = 12; /* e.g. 12 tests 8 < nj < 24 -> 24 SIMD padding! */

    static const char *const k_names[] = {
        "origin", "pelvis", "spine_01", "spine_02", "neck", "head",
        "clavicle_l", "arm_l", "elbow_l", "hand_l",
        "clavicle_r", "arm_r", "elbow_r", "hand_r",
        "thigh_l", "calf_l", "foot_l",
        "thigh_r", "calf_r", "foot_r"
    };
    static const int k_parents[] = {
        -1, 0, 1, 2, 3, 4,
         3, 6, 7, 8,
         3, 10, 11, 12,
         1, 14, 15,
         1, 17, 18
    };

    out_rig->joints.resize((size_t)joint_count);
    for (int i = 0; i < joint_count; ++i) {
        imp_rig_joint_t &j = out_rig->joints[(size_t)i];
        if (i < 20) {
            j.name = k_names[i];
            j.parent = (k_parents[i] < joint_count) ? k_parents[i] : 0;
        } else {
            char extra[32];
            snprintf(extra, sizeof(extra), "helper_j%02d", i);
            j.name = extra;
            j.parent = 1;
        }
        j.local_pos[0] = (i % 2 == 0) ? 0.0f : 4.0f;
        j.local_pos[1] = 0.0f;
        j.local_pos[2] = (i == 0) ? 0.0f : 6.0f;
        j.local_quat[0] = 0.0f;
        j.local_quat[1] = 0.0f;
        j.local_quat[2] = 0.0f;
        j.local_quat[3] = 1.0f;
    }
    imp_rig_compute_world_mats(out_rig);

    /* Build a clean closed box/prism mesh weighted across the skeleton joints */
    imp_rig_surf_t surf;
    surf.name = "body_mesh";
    surf.material = (mat_logical && mat_logical[0]) ? mat_logical : "colors/white";

    const float bx = 14.0f, by = 10.0f, bz0 = 0.0f, bz1 = 68.0f;
    const float corners[8][3] = {
        { -bx, -by, bz0 }, {  bx, -by, bz0 }, {  bx,  by, bz0 }, { -bx,  by, bz0 },
        { -bx, -by, bz1 }, {  bx, -by, bz1 }, {  bx,  by, bz1 }, { -bx,  by, bz1 }
    };
    static const int faces[6][4] = {
        { 0, 1, 5, 4 }, { 1, 2, 6, 5 }, { 2, 3, 7, 6 },
        { 3, 0, 4, 7 }, { 4, 5, 6, 7 }, { 3, 2, 1, 0 }
    };
    static const float fnorms[6][3] = {
        { 0, -1, 0 }, { 1, 0, 0 }, { 0, 1, 0 },
        { -1, 0, 0 }, { 0, 0, 1 }, { 0, 0, -1 }
    };
    static const float fuvs[4][2] = {
        { 0.0f, 1.0f }, { 1.0f, 1.0f }, { 1.0f, 0.0f }, { 0.0f, 0.0f }
    };

    for (int f = 0; f < 6; ++f) {
        uint32_t base_v = (uint32_t)surf.verts.size();
        for (int k = 0; k < 4; ++k) {
            imp_rig_vert_t v;
            int ci = faces[f][k];
            v.pos[0] = corners[ci][0];
            v.pos[1] = corners[ci][1];
            v.pos[2] = corners[ci][2];
            v.norm[0] = fnorms[f][0];
            v.norm[1] = fnorms[f][1];
            v.norm[2] = fnorms[f][2];
            v.uv[0] = fuvs[k][0];
            v.uv[1] = fuvs[k][1];
            uint16_t j0 = (ci >= 4 && joint_count > 3) ? 3u : 1u;
            uint16_t j1 = (uint16_t)((ci + 1) % joint_count);
            v.joints[0] = j0;
            v.joints[1] = j1;
            v.weights[0] = 0.75f;
            v.weights[1] = 0.25f;
            surf.verts.push_back(v);
        }
        surf.indices.push_back(base_v + 0u);
        surf.indices.push_back(base_v + 1u);
        surf.indices.push_back(base_v + 2u);
        surf.indices.push_back(base_v + 0u);
        surf.indices.push_back(base_v + 2u);
        surf.indices.push_back(base_v + 3u);
    }
    out_rig->surfs.push_back(surf);

    /* Build a 16-frame idle breathing animation clip */
    imp_rig_anim_t clip;
    clip.name = "idle";
    clip.fps = 30.0f;
    clip.frames.resize(16u);
    for (size_t f = 0; f < 16u; ++f) {
        imp_rig_anim_frame_t &fr = clip.frames[f];
        fr.local_pos.resize((size_t)joint_count * 3u);
        fr.local_quat.resize((size_t)joint_count * 4u);
        float phase = sinf((float)f * (2.0f * 3.14159265f / 15.0f)) * 0.06f;
        for (int j = 0; j < joint_count; ++j) {
            fr.local_pos[(size_t)j * 3u + 0u] = out_rig->joints[(size_t)j].local_pos[0];
            fr.local_pos[(size_t)j * 3u + 1u] = out_rig->joints[(size_t)j].local_pos[1];
            fr.local_pos[(size_t)j * 3u + 2u] = out_rig->joints[(size_t)j].local_pos[2] + ((j == 1) ? phase * 8.0f : 0.0f);
            float ha = (j > 1) ? (phase * 0.5f) : 0.0f;
            fr.local_quat[(size_t)j * 4u + 0u] = sinf(ha);
            fr.local_quat[(size_t)j * 4u + 1u] = 0.0f;
            fr.local_quat[(size_t)j * 4u + 2u] = 0.0f;
            fr.local_quat[(size_t)j * 4u + 3u] = cosf(ha);
        }
    }
    out_rig->anims.push_back(clip);

    if (add_axe_socket) {
        imp_rig_socket_t s1;
        s1.tag_name = "axe_fx";
        s1.parent_joint = (joint_count > 11) ? out_rig->joints[11].name : out_rig->joints.back().name;
        out_rig->sockets.push_back(s1);
    }
    imp_rig_socket_t s_chest;
    s_chest.tag_name = "chest_fx";
    s_chest.parent_joint = (joint_count > 2) ? out_rig->joints[2].name : out_rig->joints[0].name;
    out_rig->sockets.push_back(s_chest);
}

static void append_aligned4(std::vector<uint8_t> &bin, const void *src, size_t len,
                            size_t *out_off, size_t *out_len)
{
    while ((bin.size() & 3u) != 0u) bin.push_back(0u);
    *out_off = bin.size();
    *out_len = len;
    const uint8_t *p = (const uint8_t *)src;
    if (len > 0) bin.insert(bin.end(), p, p + len);
    while ((bin.size() & 3u) != 0u) bin.push_back(0u);
}

/* Emit a binary glTF 2.0 (.glb) file for the rig + selected animation clip.
 * Converts root DOOM Z-up coordinates to glTF Y-up (B = -90 deg X) so standard
 * glTF tools see an upright Y-up model and Doomforge's df_cook_model (opts.z_up = 0)
 * restores exact DOOM Z-up coordinates without drift. */
bool imp_write_skinned_glb(const std::string &glb_abs_path, const imp_rig_scene_t &rig_in, int clip_index)
{
    if (rig_in.joints.empty() || rig_in.surfs.empty()) return false;
    imp_rig_scene_t rig = rig_in;
    imp_rig_compute_world_mats(&rig);

    /* B: (xd, yd, zd) -> (xd, zd, -yd), q_B = (-sqrt(0.5), 0, 0, sqrt(0.5)) */
    const float q_B[4] = { -0.70710678f, 0.0f, 0.0f, 0.70710678f };
    const size_t nj = rig.joints.size();

    std::vector<uint8_t> bin;
    struct bv_acc_t {
        size_t byte_offset;
        size_t byte_length;
        size_t count;
        int comp_type; /* 5126=FLOAT, 5123=UNSIGNED_SHORT, 5125=UNSIGNED_INT */
        const char *type_str;
        bool has_minmax;
        float minv[3];
        float maxv[3];
        int target; /* 0, 34962, 34963 */
    };
    std::vector<bv_acc_t> accs;
    auto add_acc = [&](const void *data, size_t bytes, size_t count, int comp_type,
                       const char *type_str, int target,
                       const float *min3, const float *max3) -> int {
        bv_acc_t a;
        memset(&a, 0, sizeof(a));
        append_aligned4(bin, data, bytes, &a.byte_offset, &a.byte_length);
        a.count = count;
        a.comp_type = comp_type;
        a.type_str = type_str;
        a.target = target;
        if (min3 && max3) {
            a.has_minmax = true;
            memcpy(a.minv, min3, 12u);
            memcpy(a.maxv, max3, 12u);
        }
        int idx = (int)accs.size();
        accs.push_back(a);
        return idx;
    };

    /* Inverse bind matrices in glTF column-major 4x4:
     * In glTF space, joint world bind is B * W_doom, and mesh vertices are B * v_doom.
     * Therefore IBM_gltf = (B * W_doom)^-1 * B = W_doom^-1 * B^-1 * B = W_doom^-1 * B^T!
     * Wait: let's verify: (IBM_gltf) * v_gltf = (W_doom^-1 * B^T) * (B * v_doom) = W_doom^-1 * v_doom!
     * And when skinned by W_gltf = B * W_doom: W_gltf * IBM_gltf * v_gltf = B * v_doom = v_gltf!
     * Exact identity in bind pose! */
    float BT[16] = {
        1.0f, 0.0f,  0.0f, 0.0f,
        0.0f, 0.0f, -1.0f, 0.0f,
        0.0f, 1.0f,  0.0f, 0.0f,
        0.0f, 0.0f,  0.0f, 1.0f
    };
    std::vector<float> ibms_col(nj * 16u, 0.0f);
    for (size_t j = 0; j < nj; ++j) {
        float inv_w[16];
        if (!df_mat4_invert(rig.joints[j].world_mat, inv_w)) {
            df_mat4_identity(inv_w);
        }
        float ibm_row[16];
        df_mat4_mul(inv_w, BT, ibm_row);
        for (int r = 0; r < 4; ++r) {
            for (int c = 0; c < 4; ++c) {
                ibms_col[j * 16u + (size_t)(c * 4 + r)] = ibm_row[r * 4 + c];
            }
        }
    }
    int ibm_acc = add_acc(ibms_col.data(), ibms_col.size() * sizeof(float), nj, 5126, "MAT4", 0, NULL, NULL);

    struct prim_acc_ids_t {
        int pos, nrm, uv, jnt, wgt, idx, mat;
    };
    std::vector<prim_acc_ids_t> prim_ids;
    std::vector<std::string> mat_names;

    for (size_t si = 0; si < rig.surfs.size(); ++si) {
        const imp_rig_surf_t &sf = rig.surfs[si];
        if (sf.verts.empty() || sf.indices.size() < 3u) continue;
        size_t vc = sf.verts.size();
        std::vector<float> pos(vc * 3u), nrm(vc * 3u), uv(vc * 2u), wgt(vc * 4u);
        std::vector<uint16_t> jnt(vc * 4u);
        float pmin[3] = { 1e30f, 1e30f, 1e30f }, pmax[3] = { -1e30f, -1e30f, -1e30f };

        for (size_t v = 0; v < vc; ++v) {
            const imp_rig_vert_t &sv = sf.verts[v];
            /* B * v_doom = (x, z, -y) */
            float gx = sv.pos[0], gy = sv.pos[2], gz = -sv.pos[1];
            pos[v * 3u + 0u] = gx;
            pos[v * 3u + 1u] = gy;
            pos[v * 3u + 2u] = gz;
            if (gx < pmin[0]) pmin[0] = gx;
            if (gy < pmin[1]) pmin[1] = gy;
            if (gz < pmin[2]) pmin[2] = gz;
            if (gx > pmax[0]) pmax[0] = gx;
            if (gy > pmax[1]) pmax[1] = gy;
            if (gz > pmax[2]) pmax[2] = gz;

            nrm[v * 3u + 0u] = sv.norm[0];
            nrm[v * 3u + 1u] = sv.norm[2];
            nrm[v * 3u + 2u] = -sv.norm[1];

            uv[v * 2u + 0u] = sv.uv[0];
            uv[v * 2u + 1u] = sv.uv[1];

            float wsum = 0.0f;
            for (int k = 0; k < 4; ++k) {
                jnt[v * 4u + (size_t)k] = (sv.joints[k] < nj) ? sv.joints[k] : 0u;
                wgt[v * 4u + (size_t)k] = sv.weights[k] > 0.0f ? sv.weights[k] : 0.0f;
                wsum += wgt[v * 4u + (size_t)k];
            }
            if (wsum > 1e-6f) {
                for (int k = 0; k < 4; ++k) wgt[v * 4u + (size_t)k] /= wsum;
            } else {
                wgt[v * 4u + 0u] = 1.0f;
            }
        }

        prim_acc_ids_t pids;
        pids.pos = add_acc(pos.data(), pos.size() * 4u, vc, 5126, "VEC3", 34962, pmin, pmax);
        pids.nrm = add_acc(nrm.data(), nrm.size() * 4u, vc, 5126, "VEC3", 34962, NULL, NULL);
        pids.uv  = add_acc(uv.data(),  uv.size()  * 4u, vc, 5126, "VEC2", 34962, NULL, NULL);
        pids.jnt = add_acc(jnt.data(), jnt.size() * 2u, vc, 5123, "VEC4", 34962, NULL, NULL);
        pids.wgt = add_acc(wgt.data(), wgt.size() * 4u, vc, 5126, "VEC4", 34962, NULL, NULL);
        pids.idx = add_acc(sf.indices.data(), sf.indices.size() * 4u, sf.indices.size(), 5125, "SCALAR", 34963, NULL, NULL);
        pids.mat = (int)mat_names.size();
        mat_names.push_back(sf.material.empty() ? "colors/white" : sf.material);
        prim_ids.push_back(pids);
    }
    if (prim_ids.empty()) return false;

    /* Optional animation clip accessors */
    int time_acc = -1;
    std::vector<int> anim_pos_acc(nj, -1);
    std::vector<int> anim_rot_acc(nj, -1);
    const imp_rig_anim_t *clip = NULL;
    if (clip_index >= 0 && (size_t)clip_index < rig.anims.size() && rig.anims[(size_t)clip_index].frames.size() >= 2u) {
        clip = &rig.anims[(size_t)clip_index];
    } else if (clip_index < 0 && !rig.anims.empty() && rig.anims[0].frames.size() >= 2u) {
        clip = &rig.anims[0];
    }

    if (clip) {
        size_t nf = clip->frames.size();
        float fps = clip->fps > 0.0f ? clip->fps : 30.0f;
        std::vector<float> times(nf);
        for (size_t f = 0; f < nf; ++f) times[f] = (float)f / fps;
        float tmin[3] = { times.front(), 0.0f, 0.0f };
        float tmax[3] = { times.back(),  0.0f, 0.0f };
        time_acc = add_acc(times.data(), times.size() * 4u, nf, 5126, "SCALAR", 0, tmin, tmax);

        for (size_t j = 0; j < nj; ++j) {
            bool is_root = (rig.joints[j].parent < 0);
            std::vector<float> jpos(nf * 3u), jrot(nf * 4u);
            for (size_t f = 0; f < nf; ++f) {
                const imp_rig_anim_frame_t &fr = clip->frames[f];
                float px = (j * 3u + 2u < fr.local_pos.size()) ? fr.local_pos[j * 3u + 0u] : rig.joints[j].local_pos[0];
                float py = (j * 3u + 2u < fr.local_pos.size()) ? fr.local_pos[j * 3u + 1u] : rig.joints[j].local_pos[1];
                float pz = (j * 3u + 2u < fr.local_pos.size()) ? fr.local_pos[j * 3u + 2u] : rig.joints[j].local_pos[2];
                float qd[4] = {
                    (j * 4u + 3u < fr.local_quat.size()) ? fr.local_quat[j * 4u + 0u] : rig.joints[j].local_quat[0],
                    (j * 4u + 3u < fr.local_quat.size()) ? fr.local_quat[j * 4u + 1u] : rig.joints[j].local_quat[1],
                    (j * 4u + 3u < fr.local_quat.size()) ? fr.local_quat[j * 4u + 2u] : rig.joints[j].local_quat[2],
                    (j * 4u + 3u < fr.local_quat.size()) ? fr.local_quat[j * 4u + 3u] : rig.joints[j].local_quat[3]
                };
                if (is_root) {
                    jpos[f * 3u + 0u] = px;
                    jpos[f * 3u + 1u] = pz;
                    jpos[f * 3u + 2u] = -py;
                    float qg[4];
                    quat_mul(q_B, qd, qg);
                    memcpy(&jrot[f * 4u], qg, 16u);
                } else {
                    jpos[f * 3u + 0u] = px;
                    jpos[f * 3u + 1u] = py;
                    jpos[f * 3u + 2u] = pz;
                    df_quat_normalize(qd);
                    memcpy(&jrot[f * 4u], qd, 16u);
                }
            }
            anim_pos_acc[j] = add_acc(jpos.data(), jpos.size() * 4u, nf, 5126, "VEC3", 0, NULL, NULL);
            anim_rot_acc[j] = add_acc(jrot.data(), jrot.size() * 4u, nf, 5126, "VEC4", 0, NULL, NULL);
        }
    }

    /* Serialize glTF JSON chunk:
     * Node 0 = skinned mesh node; Nodes 1..nj = skeleton joints 0..nj-1 */
    imp_strbuf_t js;
    js.puts_raw("{\"asset\":{\"version\":\"2.0\",\"generator\":\"Doomforge Clean-Room Importer\"},");
    js.puts_raw("\"scene\":0,\"scenes\":[{\"nodes\":[0");
    for (size_t j = 0; j < nj; ++j) {
        if (rig.joints[j].parent < 0) js.appendf(",%u", (unsigned)(1u + j));
    }
    js.puts_raw("]}],");

    /* Nodes */
    js.puts_raw("\"nodes\":[{\"name\":\"skinned_mesh\",\"mesh\":0,\"skin\":0}");
    for (size_t j = 0; j < nj; ++j) {
        const imp_rig_joint_t &jt = rig.joints[j];
        bool is_root = (jt.parent < 0);
        float tx = jt.local_pos[0], ty = jt.local_pos[1], tz = jt.local_pos[2];
        float q[4] = { jt.local_quat[0], jt.local_quat[1], jt.local_quat[2], jt.local_quat[3] };
        df_quat_normalize(q);
        if (is_root) {
            float rx = tx, ry = tz, rz = -ty;
            tx = rx; ty = ry; tz = rz;
            float qg[4];
            quat_mul(q_B, q, qg);
            memcpy(q, qg, 16u);
        }
        js.puts_raw(",{\"name\":");
        js.put_json_str(jt.name.c_str());
        js.appendf(",\"translation\":[%.7g,%.7g,%.7g],\"rotation\":[%.7g,%.7g,%.7g,%.7g]",
                   tx, ty, tz, q[0], q[1], q[2], q[3]);
        std::vector<unsigned> kids;
        for (size_t c = 0; c < nj; ++c) {
            if (rig.joints[c].parent == (int)j) kids.push_back((unsigned)(1u + c));
        }
        if (!kids.empty()) {
            js.puts_raw(",\"children\":[");
            for (size_t k = 0; k < kids.size(); ++k) {
                if (k > 0) js.putc_raw(',');
                js.appendf("%u", kids[k]);
            }
            js.putc_raw(']');
        }
        js.putc_raw('}');
    }
    js.puts_raw("],");

    /* Skin */
    js.appendf("\"skins\":[{\"inverseBindMatrices\":%d,\"skeleton\":1,\"joints\":[", ibm_acc);
    for (size_t j = 0; j < nj; ++j) {
        if (j > 0) js.putc_raw(',');
        js.appendf("%u", (unsigned)(1u + j));
    }
    js.puts_raw("]}],");

    /* Materials */
    js.puts_raw("\"materials\":[");
    for (size_t m = 0; m < mat_names.size(); ++m) {
        if (m > 0) js.putc_raw(',');
        js.puts_raw("{\"name\":");
        js.put_json_str(mat_names[m].c_str());
        js.putc_raw('}');
    }
    js.puts_raw("],");

    /* Meshes */
    js.puts_raw("\"meshes\":[{\"name\":\"actor_mesh\",\"primitives\":[");
    for (size_t p = 0; p < prim_ids.size(); ++p) {
        if (p > 0) js.putc_raw(',');
        const prim_acc_ids_t &pr = prim_ids[p];
        js.appendf("{\"attributes\":{\"POSITION\":%d,\"NORMAL\":%d,\"TEXCOORD_0\":%d,\"JOINTS_0\":%d,\"WEIGHTS_0\":%d},\"indices\":%d,\"material\":%d}",
                   pr.pos, pr.nrm, pr.uv, pr.jnt, pr.wgt, pr.idx, pr.mat);
    }
    js.puts_raw("]}],");

    /* Animations */
    if (clip && time_acc >= 0) {
        js.puts_raw("\"animations\":[{\"name\":");
        js.put_json_str(clip->name.c_str());
        js.puts_raw(",\"samplers\":[");
        for (size_t j = 0; j < nj; ++j) {
            if (j > 0) js.putc_raw(',');
            js.appendf("{\"input\":%d,\"interpolation\":\"LINEAR\",\"output\":%d},", time_acc, anim_pos_acc[j]);
            js.appendf("{\"input\":%d,\"interpolation\":\"LINEAR\",\"output\":%d}", time_acc, anim_rot_acc[j]);
        }
        js.puts_raw("],\"channels\":[");
        for (size_t j = 0; j < nj; ++j) {
            if (j > 0) js.putc_raw(',');
            unsigned node_id = (unsigned)(1u + j);
            js.appendf("{\"sampler\":%u,\"target\":{\"node\":%u,\"path\":\"translation\"}},",
                       (unsigned)(j * 2u), node_id);
            js.appendf("{\"sampler\":%u,\"target\":{\"node\":%u,\"path\":\"rotation\"}}",
                       (unsigned)(j * 2u + 1u), node_id);
        }
        js.puts_raw("]}],");
    }

    /* Buffers, BufferViews, Accessors */
    js.appendf("\"buffers\":[{\"byteLength\":%u}],\"bufferViews\":[", (unsigned)bin.size());
    for (size_t i = 0; i < accs.size(); ++i) {
        if (i > 0) js.putc_raw(',');
        js.appendf("{\"buffer\":0,\"byteOffset\":%u,\"byteLength\":%u",
                   (unsigned)accs[i].byte_offset, (unsigned)accs[i].byte_length);
        if (accs[i].target != 0) js.appendf(",\"target\":%d", accs[i].target);
        js.putc_raw('}');
    }
    js.puts_raw("],\"accessors\":[");
    for (size_t i = 0; i < accs.size(); ++i) {
        if (i > 0) js.putc_raw(',');
        const bv_acc_t &a = accs[i];
        js.appendf("{\"bufferView\":%u,\"componentType\":%d,\"count\":%u,\"type\":\"%s\"",
                   (unsigned)i, a.comp_type, (unsigned)a.count, a.type_str);
        if (a.has_minmax) {
            if (strcmp(a.type_str, "SCALAR") == 0) {
                js.appendf(",\"min\":[%.7g],\"max\":[%.7g]", a.minv[0], a.maxv[0]);
            } else {
                js.appendf(",\"min\":[%.7g,%.7g,%.7g],\"max\":[%.7g,%.7g,%.7g]",
                           a.minv[0], a.minv[1], a.minv[2], a.maxv[0], a.maxv[1], a.maxv[2]);
            }
        }
        js.putc_raw('}');
    }
    js.puts_raw("]}");

    while ((js.buf.size() & 3u) != 0u) js.buf.push_back(' ');
    while ((bin.size() & 3u) != 0u) bin.push_back(0u);

    uint32_t total_len = (uint32_t)(12u + 8u + js.buf.size() + 8u + bin.size());
    std::vector<uint8_t> glb;
    glb.reserve(total_len);
    put_le32(glb, 0x46546C67u); /* "glTF" */
    put_le32(glb, 2u);
    put_le32(glb, total_len);
    put_le32(glb, (uint32_t)js.buf.size());
    put_le32(glb, 0x4E4F534Au); /* "JSON" */
    glb.insert(glb.end(), (const uint8_t *)js.buf.data(), (const uint8_t *)js.buf.data() + js.buf.size());
    put_le32(glb, (uint32_t)bin.size());
    put_le32(glb, 0x004E4942u); /* "BIN\0" */
    glb.insert(glb.end(), bin.begin(), bin.end());

    return imp_write_raw_bytes(glb_abs_path, glb.data(), glb.size());
}

bool imp_cook_rig_to_md6(const char *mod_dir, const char *game_kind,
                         const char *actor_name, const std::string &salt,
                         const imp_rig_scene_t &rig,
                         df_import_report_t *report, df_diag_list_t *diags)
{
    (void)salt;
    std::string stage_glb_rel = std::string(".studio/sources/") + game_kind + "/" + actor_name + "/" + actor_name + ".glb";
    std::string stage_glb_abs = imp_join_path(mod_dir, stage_glb_rel);
    if (!imp_write_skinned_glb(stage_glb_abs, rig, 0)) {
        df_diag_add(diags, 0, DF_SEV_ERROR, "DF_IMPORT_GLB_WRITE_FAILED",
                    stage_glb_rel.c_str(), 0, "Failed to write staged glTF 2.0 (.glb) rig.");
        return false;
    }
    if (report) report->files_written++;

    /* Cook .bmd6model + .bmd6skl into .studio/local/ temp dir, then commit via undo.journal */
    std::string tmp_dir = imp_join_path(mod_dir, ".studio/local/_tmp_md6");
    imp_ensure_dir(tmp_dir);
    std::string tmp_mesh = imp_join_path(tmp_dir, std::string(actor_name) + ".bmd6model");
    std::string tmp_skl  = imp_join_path(tmp_dir, std::string(actor_name) + ".bmd6skl");

    df_cook_model_req_t mreq;
    memset(&mreq, 0, sizeof(mreq));
    mreq.kind = DF_MODEL_SKELETAL_MD6;
    mreq.input_path = stage_glb_abs.c_str();
    mreq.output_path = tmp_mesh.c_str();
    mreq.skeleton_path = tmp_skl.c_str();
    mreq.material_path = NULL;
    mreq.scale = 1.0f;

    if (!df_cook_model(&mreq, diags)) {
        DeleteFileA(tmp_mesh.c_str());
        DeleteFileA(tmp_skl.c_str());
        return false;
    }

    std::string rel_mesh = std::string("meshes/") + actor_name + ".bmd6model";
    std::string rel_skl  = std::string("meshes/") + actor_name + ".bmd6skl";
    if (!commit_temp_cooked_file(mod_dir, tmp_mesh, rel_mesh, report, diags)) return false;
    if (!commit_temp_cooked_file(mod_dir, tmp_skl,  rel_skl,  report, diags)) return false;

    std::string final_skl_abs = imp_join_path(mod_dir, rel_skl);

    /* Cook every animation clip into animations/<actor>_<clip>.bmd6anim */
    struct cooked_clip_meta_t {
        std::string alias;
        std::string anim_decl_ref;
        int num_frames;
    };
    std::vector<cooked_clip_meta_t> cooked_clips;

    size_t clip_total = rig.anims.empty() ? 0u : rig.anims.size();
    for (size_t ci = 0; ci < clip_total; ++ci) {
        const imp_rig_anim_t &cl = rig.anims[ci];
        if (cl.frames.size() < 2u) continue;
        std::string clip_slug = imp_sanitize_ident(cl.name.c_str(), "idle");
        std::string clip_glb_abs = stage_glb_abs;
        if (ci > 0u) {
            std::string c_rel = std::string(".studio/sources/") + game_kind + "/" + actor_name + "/" + actor_name + "_" + clip_slug + ".glb";
            clip_glb_abs = imp_join_path(mod_dir, c_rel);
            if (!imp_write_skinned_glb(clip_glb_abs, rig, (int)ci)) return false;
            if (report) report->files_written++;
        }
        std::string tmp_anim = imp_join_path(tmp_dir, std::string(actor_name) + "_" + clip_slug + ".bmd6anim");
        df_cook_model_req_t areq;
        memset(&areq, 0, sizeof(areq));
        areq.kind = DF_MODEL_ANIM_MD6;
        areq.input_path = clip_glb_abs.c_str();
        areq.output_path = tmp_anim.c_str();
        areq.skeleton_path = final_skl_abs.c_str();
        areq.scale = 1.0f;
        if (!df_cook_model(&areq, diags)) {
            DeleteFileA(tmp_anim.c_str());
            return false;
        }

        /* Read num_frames from cooked .bmd6anim for strict last_row_frame event clamping */
        std::vector<uint8_t> anim_bytes;
        int num_frames = (int)cl.frames.size();
        if (imp_read_file_bytes(tmp_anim, &anim_bytes)) {
            df_md6anim_info_t ainfo;
            if (df_md6anim_inspect(anim_bytes.data(), anim_bytes.size(), &ainfo, NULL) && ainfo.num_frames >= 2u) {
                num_frames = (int)ainfo.num_frames;
            }
        }

        std::string rel_anim = std::string("animations/") + actor_name + "_" + clip_slug + ".bmd6anim";
        if (!commit_temp_cooked_file(mod_dir, tmp_anim, rel_anim, report, diags)) return false;

        cooked_clip_meta_t cm;
        cm.alias = clip_slug;
        cm.anim_decl_ref = std::string("animations/") + actor_name + "_" + clip_slug + ".md6anim";
        cm.num_frames = num_frames;
        cooked_clips.push_back(cm);
    }

    /* Read back cooked .bmd6skl to verify socket parent joints exist in the compiled skeleton */
    std::vector<uint8_t> skl_bytes;
    df_md6skl_parsed_t parsed_skl;
    memset(&parsed_skl, 0, sizeof(parsed_skl));
    bool have_skl = imp_read_file_bytes(final_skl_abs, &skl_bytes) &&
                    (df_md6skl_parse(skl_bytes.data(), skl_bytes.size(), &parsed_skl, NULL) != 0);
    std::string fallback_joint = (have_skl && parsed_skl.num_joints > 0)
        ? std::string(parsed_skl.joints[0].name)
        : std::string("origin");

    auto resolve_valid_joint = [&](const std::string &want) -> std::string {
        if (!have_skl || parsed_skl.num_joints == 0) return want.empty() ? fallback_joint : want;
        for (uint16_t j = 0; j < parsed_skl.num_joints; ++j) {
            if (_stricmp(parsed_skl.joints[j].name, want.c_str()) == 0) {
                return std::string(parsed_skl.joints[j].name);
            }
        }
        return fallback_joint;
    };

    /* Emit gameplay meshes/<actor>.md6.decl AND mirrored meshes/<actor>_snapeditor.md6.decl
     * via 3-way CST merge (guaranteeing 100% socket tag parity across both rigs!). */
    imp_strbuf_t props_blk;
    if (!rig.sockets.empty()) {
        props_blk.puts_raw("\tprops {\n\t\tprop \"_info\" {\n");
        for (size_t si = 0; si < rig.sockets.size(); ++si) {
            std::string tag = rig.sockets[si].tag_name.empty() ? "fx_origin" : rig.sockets[si].tag_name;
            std::string par = resolve_valid_joint(rig.sockets[si].parent_joint);
            props_blk.appendf("\t\t\ttag \"%s\" {\n\t\t\t\tparent \"%s\"\n\t\t\t}\n",
                              tag.c_str(), par.c_str());
        }
        props_blk.puts_raw("\t\t}\n\t}\n");
    }
    if (have_skl) df_md6skl_free(&parsed_skl);

    imp_strbuf_t md6_play, md6_ed;
    md6_play.appendf("{\n\tinit {\n\t\tmesh \"meshes/%s.md6mesh\"\n\t}\n", actor_name);
    md6_play.puts_raw(props_blk.buf.c_str());
    if (!cooked_clips.empty()) {
        md6_play.puts_raw("\tanims {\n");
        for (size_t ci = 0; ci < cooked_clips.size(); ++ci) {
            md6_play.appendf("\t\t%s \"%s\"\n",
                             cooked_clips[ci].alias.c_str(),
                             cooked_clips[ci].anim_decl_ref.c_str());
        }
        md6_play.puts_raw("\t}\n");
        if (cooked_clips[0].num_frames >= 3) {
            int safe_frame = df_md6_clamp_event_frame(1, cooked_clips[0].num_frames);
            md6_play.appendf("\tevents {\n\t\tanim \"%s\" {\n\t\t\tevent \"ae_footstep\" {\n\t\t\t\tframe %d\n\t\t\t\trow 0\n\t\t\t}\n\t\t}\n\t}\n",
                             cooked_clips[0].anim_decl_ref.c_str(), safe_frame);
        }
    }
    md6_play.puts_raw("}\n");

    md6_ed.appendf("{\n\tinit {\n\t\tmesh \"meshes/%s.md6mesh\"\n\t}\n", actor_name);
    md6_ed.puts_raw(props_blk.buf.c_str());
    if (!cooked_clips.empty()) {
        md6_ed.puts_raw("\tanims {\n");
        for (size_t ci = 0; ci < cooked_clips.size(); ++ci) {
            md6_ed.appendf("\t\t%s \"%s\"\n",
                           cooked_clips[ci].alias.c_str(),
                           cooked_clips[ci].anim_decl_ref.c_str());
        }
        md6_ed.puts_raw("\t}\n");
    }
    md6_ed.puts_raw("}\n");

    std::string play_rel = std::string("meshes/") + actor_name + ".md6.decl";
    std::string ed_rel   = std::string("meshes/") + actor_name + "_snapeditor.md6.decl";
    if (!imp_write_cst_file(mod_dir, play_rel.c_str(), md6_play.buf, report, diags)) return false;
    if (!imp_write_cst_file(mod_dir, ed_rel.c_str(),   md6_ed.buf,   report, diags)) return false;
    return true;
}

/* Build a child-local-Y aligned DOOM 2016 idDeclAF ragdoll directly from the cooked .bmd6skl:
 * - Never uses forbidden body names "origin" or "world"
 * - Never emits Eternal settings token doOverrideJointMods
 * - Aligns every hinge axis with child body1's exact bind-pose local Y (|cos| == 1.0 >= 0.99)
 * - Anchors every hinge at joint("<child>") (anchor distance == 0.0 <= 25.1 u) */
bool imp_emit_af_decl_from_cooked_skl(const char *mod_dir, const char *actor_name,
                                      const std::string &salt,
                                      const std::string &skl_rel_path,
                                      const std::string &af_rel_path,
                                      df_import_report_t *report, df_diag_list_t *diags)
{
    std::vector<uint8_t> skl_bytes;
    if (!imp_read_file_bytes(imp_join_path(mod_dir, skl_rel_path), &skl_bytes)) {
        df_diag_add(diags, 0, DF_SEV_ERROR, "DF_IMPORT_AF_SKL_READ_FAILED",
                    skl_rel_path.c_str(), 0, "Could not read cooked .bmd6skl for idDeclAF generation.");
        return false;
    }
    df_md6skl_parsed_t sk;
    if (!df_md6skl_parse(skl_bytes.data(), skl_bytes.size(), &sk, diags)) return false;

    /* Reconstruct 4x4 bind-pose world matrices matching audit_layer3_rig_img.c */
    std::vector<float> world_mats((size_t)sk.num_joints * 16u, 0.0f);
    for (uint16_t j = 0; j < sk.num_joints; ++j) {
        float loc[16];
        df_mat4_from_trs(sk.joints[j].local_trans, sk.joints[j].local_quat, sk.joints[j].local_scale, loc);
        int p = sk.joints[j].parent;
        if (p >= 0 && p < (int)j) {
            df_mat4_mul(&world_mats[(size_t)p * 16u], loc, &world_mats[(size_t)j * 16u]);
        } else {
            memcpy(&world_mats[(size_t)j * 16u], loc, sizeof(loc));
        }
    }

    /* Pick non-pad, non-origin joints for articulated bodies */
    std::vector<int> body_joints;
    for (uint16_t j = 0; j < sk.num_joints && body_joints.size() < 8u; ++j) {
        const char *jn = sk.joints[j].name;
        if (!jn[0]) continue;
        if (_stricmp(jn, "origin") == 0 || _stricmp(jn, "world") == 0) continue;
        if (_strnicmp(jn, "_df_pad", 7) == 0 || _strnicmp(jn, "helper_j", 8) == 0) continue;
        body_joints.push_back((int)j);
    }
    if (body_joints.size() < 2u && sk.num_joints >= 2u) {
        body_joints.clear();
        body_joints.push_back(0);
        body_joints.push_back(1);
    }

    imp_strbuf_t af;
    af.puts_raw("{\nsettings {\n");
    af.appendf("\tmodel \"mods/%s/%s.md6\"\n", salt.c_str(), actor_name);
    af.puts_raw("}\n");

    std::vector<std::string> body_names(sk.num_joints);
    for (size_t bi = 0; bi < body_joints.size(); ++bi) {
        int j = body_joints[bi];
        std::string clean = imp_sanitize_ident(sk.joints[j].name, "limb");
        if (clean == "origin" || clean == "world") clean = "pelvis_core";
        char bname[96];
        snprintf(bname, sizeof(bname), "af_body_%u_%s", (unsigned)bi, clean.c_str());
        body_names[(size_t)j] = bname;

        const float *wm = &world_mats[(size_t)j * 16u];
        af.appendf("body \"%s\" {\n", bname);
        af.appendf("\tjoint \"%s\"\n", sk.joints[j].name);
        af.puts_raw("\tmod orientation\n");
        af.appendf("\torigin ( %.4f, %.4f, %.4f )\n", wm[3], wm[7], wm[11]);
        af.puts_raw("}\n");
    }

    /* Connect every child body to its nearest ancestor body via a child-local-Y aligned hinge */
    unsigned hinge_idx = 0;
    for (size_t bi = 1; bi < body_joints.size(); ++bi) {
        int cj = body_joints[bi];
        int pj = sk.joints[cj].parent;
        while (pj >= 0 && body_names[(size_t)pj].empty()) {
            pj = sk.joints[pj].parent;
        }
        if (pj < 0) pj = body_joints[0];
        if (pj == cj) continue;

        const float *cwm = &world_mats[(size_t)cj * 16u];
        float yx = cwm[1], yy = cwm[5], yz = cwm[9];
        float yl = sqrtf(yx * yx + yy * yy + yz * yz);
        if (yl > 1e-6f) { yx /= yl; yy /= yl; yz /= yl; }
        else { yx = 0.0f; yy = 1.0f; yz = 0.0f; }

        af.appendf("hinge \"hinge_%u\" {\n", hinge_idx++);
        af.appendf("\tbody1 \"%s\"\n", body_names[(size_t)cj].c_str());
        af.appendf("\tbody2 \"%s\"\n", body_names[(size_t)pj].c_str());
        af.appendf("\tanchor joint( \"%s\" )\n", sk.joints[cj].name);
        af.appendf("\taxis ( %.6f, %.6f, %.6f )\n", yx, yy, yz);
        af.puts_raw("}\n");
    }
    af.puts_raw("}\n");

    df_md6skl_free(&sk);
    return imp_write_cst_file(mod_dir, af_rel_path.c_str(), af.buf, report, diags);
}

bool imp_emit_coop_main_lua(const char *mod_dir, const char *helper_req_name,
                            df_import_report_t *report, df_diag_list_t *diags)
{
    imp_strbuf_t lua;
    lua.puts_raw("api = 1\n");
    if (helper_req_name && helper_req_name[0]) {
        lua.appendf("local behavior = require(\"%s\")\n", helper_req_name);
    }
    lua.puts_raw(
        "\n"
        "on.map_start(function()\n"
        "    if net.is_host() then\n"
        "        net.set_var(\"mod_ready\", true)\n"
        "        net.set_var(\"wave_ticks\", 0)\n"
        "    end\n");
    if (helper_req_name && helper_req_name[0]) {
        lua.puts_raw("    if behavior and behavior.on_map_start then behavior.on_map_start() end\n");
    }
    lua.puts_raw(
        "end)\n"
        "\n"
        "on.tick(function(dt)\n"
        "    if net.is_host() then\n"
        "        local t = net.get_var(\"wave_ticks\") or 0\n"
        "        net.set_var(\"wave_ticks\", t + 1)\n"
        "    end\n");
    if (helper_req_name && helper_req_name[0]) {
        lua.puts_raw("    if behavior and behavior.on_tick then behavior.on_tick(dt) end\n");
    }
    lua.puts_raw("end)\n");

    /* Lua scripts are code files; write with undo journal if unchanged or first import,
     * preserving hand-edited scripts/main.lua on re-import if already present and valid! */
    std::string main_full = imp_join_path(mod_dir, "scripts/main.lua");
    if (imp_file_exists(main_full)) {
        std::string cur;
        if (imp_read_file_text(main_full, &cur) && imp_ci_contains(cur, "api = 1")) {
            return true;
        }
    }
    return imp_write_binary_with_undo(mod_dir, "scripts/main.lua",
                                      lua.buf.data(), lua.buf.size(), report, diags);
}
