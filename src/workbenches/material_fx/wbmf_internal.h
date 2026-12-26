/* wbmf_internal.h -- Internal helpers for Material/VT & FX/Vector-Field Workbenches.
 * Owned by p3-wb-material-fx. Pure 7-bit ASCII.
 */
#ifndef DF_WBMF_INTERNAL_H
#define DF_WBMF_INTERNAL_H

#ifndef _CRT_SECURE_NO_WARNINGS
#define _CRT_SECURE_NO_WARNINGS
#endif
#ifndef WIN32_LEAN_AND_MEAN
#define WIN32_LEAN_AND_MEAN
#endif
#ifndef NOMINMAX
#define NOMINMAX
#endif

#include "../df_workbenches.h"
#include "../../cook/df_cook.h"
#include "../../cook/image/df_image_ext.h"

#include <cstdint>
#include <cstddef>
#include <string>
#include <utility>
#include <vector>

namespace wbmf {

enum JsonKind {
    J_NULL = 0,
    J_BOOL,
    J_NUM,
    J_STR,
    J_ARR,
    J_OBJ
};

struct JsonVal {
    JsonKind kind = J_NULL;
    bool bval = false;
    double nval = 0.0;
    std::string sval;
    std::vector<JsonVal> arr;
    std::vector<std::pair<std::string, JsonVal>> obj;

    static JsonVal make_null() { return JsonVal{}; }
    static JsonVal make_bool(bool b) { JsonVal v; v.kind = J_BOOL; v.bval = b; return v; }
    static JsonVal make_num(double d) { JsonVal v; v.kind = J_NUM; v.nval = d; return v; }
    static JsonVal make_str(const std::string &s) { JsonVal v; v.kind = J_STR; v.sval = s; return v; }
    static JsonVal make_arr() { JsonVal v; v.kind = J_ARR; return v; }
    static JsonVal make_obj() { JsonVal v; v.kind = J_OBJ; return v; }

    const JsonVal *find(const char *key) const;
    JsonVal *find_mut(const char *key);
    bool has(const char *key) const { return find(key) != nullptr; }

    void set(const std::string &key, const JsonVal &val);
    void set(const std::string &key, JsonVal &&val);
    void push(const JsonVal &val) { if (kind == J_ARR) arr.push_back(val); }
    void push(JsonVal &&val) { if (kind == J_ARR) arr.push_back(std::move(val)); }

    std::string str(const char *key, const std::string &def = "") const;
    double num(const char *key, double def = 0.0) const;
    int integer(const char *key, int def = 0) const;
    bool flag(const char *key, bool def = false) const;
};

bool parse_json(const std::string &src, JsonVal &out, std::string *out_err = nullptr);
std::string serialize_json(const JsonVal &v, bool pretty = false, int indent = 0);
int write_json_response(const JsonVal &v, char **out_result_json);
int fail_response(df_diag_list_t *diags, const char *code, const char *file_path,
                  const std::string &msg, char **out_result_json);

/* ASCII string helpers */
std::string to_lower_ascii(const std::string &s);
std::string trim_ascii(const std::string &s);
bool starts_with_ci(const std::string &s, const char *prefix);
bool ends_with_ci(const std::string &s, const char *suffix);
std::string normalize_slashes(const std::string &p);
std::string sanitize_stem(const std::string &raw);
std::string flatten_stem_id(const std::string &stem);
std::string format_float(double v, int precision = 6);

/* UTF-8 Win32 filesystem helpers */
std::wstring utf8_to_wide(const std::string &u8);
std::string wide_to_utf8(const std::wstring &w);
std::string join_path(const std::string &dir, const std::string &rel);
bool ensure_parent_dirs(const std::string &full_path_utf8);
bool file_exists(const std::string &full_path_utf8);
bool delete_file_utf8(const std::string &full_path_utf8);
bool read_file_bytes(const std::string &full_path_utf8, std::vector<uint8_t> &out);
bool read_file_text(const std::string &full_path_utf8, std::string &out);
bool write_file_bytes_atomic(const std::string &full_path_utf8, const void *data, size_t len);
void list_files_recursive(const std::string &base_dir_utf8,
                          const std::string &rel_prefix,
                          const char *ext_ci,
                          std::vector<std::string> &out_rel_paths);

/* Mod metadata & path resolution */
std::string read_mod_salt(const std::string &mod_dir);
std::string resolve_source_path(const std::string &mod_dir, const std::string &src_path);

/* Transactional CST + Undo + Co-Edit Bus writers */
bool write_cooked_decl_transactional(df_coedit_bus_t *bus,
                                     const std::string &mod_dir,
                                     const std::string &rel_path,
                                     const std::string &cooked_text,
                                     const char *actor_label,
                                     size_t *out_conflicts,
                                     df_diag_list_t *diags);

bool write_raw_transactional(df_coedit_bus_t *bus,
                             const std::string &mod_dir,
                             const std::string &rel_path,
                             const void *bytes,
                             size_t len,
                             const char *actor_label,
                             df_diag_list_t *diags);

bool write_sidecar_quiet(df_coedit_bus_t *bus,
                         const std::string &mod_dir,
                         const std::string &rel_path,
                         const void *bytes,
                         size_t len);

/* Sub-workbench dispatchers */
int dispatch_material_workbench(df_core_ctx_t *core,
                                df_coedit_bus_t *bus,
                                const std::string &mod_dir,
                                const std::string &action,
                                const JsonVal &params,
                                char **out_result_json,
                                df_diag_list_t *diags);

int dispatch_fx_workbench(df_core_ctx_t *core,
                          df_coedit_bus_t *bus,
                          const std::string &mod_dir,
                          const std::string &action,
                          const JsonVal &params,
                          char **out_result_json,
                          df_diag_list_t *diags);

} /* namespace wbmf */

#endif /* DF_WBMF_INTERNAL_H */
