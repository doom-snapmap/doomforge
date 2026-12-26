/* wbhud_internal.h -- Internal C++20 contracts, lightweight JSON DOM, transactional
 * CST/undo file helpers, stb_truetype idf+ SDF font baker, 9-anchor Praetor 3D visor-tilt
 * HUD solver, and BSW v23 diegetic 3D idGuiEntity terminal compiler.
 * Owned by Phase 4 Lane 3 (p4-wb-hud-bswfc). Pure 7-bit ASCII.
 */
#ifndef DF_WBHUD_INTERNAL_H
#define DF_WBHUD_INTERNAL_H

#include "../df_workbenches.h"
#include "../../cook/df_cook.h"
#include "../../cook/swf/df_swf_ext.h"

#include <cstddef>
#include <cstdint>
#include <string>
#include <utility>
#include <vector>

namespace wbhud {

enum class JType {
    Null = 0,
    Bool,
    Number,
    String,
    Array,
    Object
};

struct JVal {
    JType type = JType::Null;
    bool b = false;
    bool is_int = false;
    int64_t i64 = 0;
    double num = 0.0;
    std::string str;
    std::vector<JVal> arr;
    std::vector<std::pair<std::string, JVal>> obj;

    static JVal make_null() { return JVal{}; }
    static JVal make_bool(bool v) { JVal j; j.type = JType::Bool; j.b = v; return j; }
    static JVal make_int(int64_t v) {
        JVal j;
        j.type = JType::Number;
        j.is_int = true;
        j.i64 = v;
        j.num = static_cast<double>(v);
        return j;
    }
    static JVal make_num(double v) {
        JVal j;
        j.type = JType::Number;
        j.is_int = false;
        j.num = v;
        j.i64 = static_cast<int64_t>(v);
        return j;
    }
    static JVal make_str(const std::string &s) { JVal j; j.type = JType::String; j.str = s; return j; }
    static JVal make_cstr(const char *s) { JVal j; j.type = JType::String; j.str = s ? s : ""; return j; }
    static JVal make_arr() { JVal j; j.type = JType::Array; return j; }
    static JVal make_obj() { JVal j; j.type = JType::Object; return j; }

    bool is_null() const { return type == JType::Null; }
    bool is_bool() const { return type == JType::Bool; }
    bool is_num() const { return type == JType::Number; }
    bool is_str() const { return type == JType::String; }
    bool is_arr() const { return type == JType::Array; }
    bool is_obj() const { return type == JType::Object; }

    const JVal *get(const char *key) const {
        if (type != JType::Object || !key) return nullptr;
        for (const auto &kv : obj) {
            if (kv.first == key) return &kv.second;
        }
        return nullptr;
    }

    JVal *get_mut(const char *key) {
        if (type != JType::Object || !key) return nullptr;
        for (auto &kv : obj) {
            if (kv.first == key) return &kv.second;
        }
        return nullptr;
    }

    bool has(const char *key) const { return get(key) != nullptr; }

    void set(const std::string &key, JVal val) {
        if (type != JType::Object) {
            type = JType::Object;
            obj.clear();
        }
        for (auto &kv : obj) {
            if (kv.first == key) {
                kv.second = std::move(val);
                return;
            }
        }
        obj.emplace_back(key, std::move(val));
    }

    void push(JVal val) {
        if (type != JType::Array) {
            type = JType::Array;
            arr.clear();
        }
        arr.push_back(std::move(val));
    }

    std::string str_or(const char *key, const char *def_val = "") const {
        const JVal *v = get(key);
        if (v && v->type == JType::String) return v->str;
        return def_val ? std::string(def_val) : std::string();
    }

    std::string str_or(const char *key, const std::string &def_val) const {
        const JVal *v = get(key);
        if (v && v->type == JType::String) return v->str;
        return def_val;
    }

    double num_or(const char *key, double def_val = 0.0) const {
        const JVal *v = get(key);
        if (v && v->type == JType::Number) return v->num;
        return def_val;
    }

    int64_t int_or(const char *key, int64_t def_val = 0) const {
        const JVal *v = get(key);
        if (v && v->type == JType::Number) return v->is_int ? v->i64 : static_cast<int64_t>(v->num);
        return def_val;
    }

    bool bool_or(const char *key, bool def_val = false) const {
        const JVal *v = get(key);
        if (v && v->type == JType::Bool) return v->b;
        if (v && v->type == JType::Number) return v->num != 0.0;
        return def_val;
    }
};

bool json_parse(const char *text, JVal &out_val, std::string *out_err = nullptr);
std::string json_dump(const JVal &val, bool pretty = false);
char *json_to_malloc(const JVal &val, bool pretty = false);

/* Slug, path, and filesystem helpers */
std::string sanitize_slug(const std::string &raw, const char *fallback = "visor");
std::string sanitize_font_stem(const std::string &raw, const char *fallback = "custom_font");
std::string escape_decl_str(const std::string &raw);
std::string normalize_rel_path(const std::string &rel);
bool is_abs_win_path(const std::string &p);
std::string join_win_path(const std::string &dir, const std::string &rel);
void ensure_parent_dirs_abs(const std::string &abs_file);

bool file_exists_abs(const std::string &abs_path);
bool file_exists_rel(const char *mod_dir, const std::string &rel);
bool read_file_bytes_abs(const std::string &abs_path, std::vector<uint8_t> &out);
bool read_file_bytes_rel(const char *mod_dir, const std::string &rel, std::vector<uint8_t> &out);
bool read_file_text_abs(const std::string &abs_path, std::string &out);
bool read_file_text_rel(const char *mod_dir, const std::string &rel, std::string &out);
bool write_raw_bytes_abs(const std::string &abs_file, const void *data, size_t len);

void list_dir_files_rel(const char *mod_dir, const char *rel_dir, const char *suffix_ci,
                        std::vector<std::string> &out_rels);
void list_subdirs_rel(const char *mod_dir, const char *rel_dir, std::vector<std::string> &out_names);

/* Rule-46 mod.json + .studio/ layout initializer & transactional CST/undo writers */
std::string ensure_mod_and_studio(const char *mod_dir, df_diag_list_t *diags);

bool write_bytes_transactional(df_coedit_bus_t *bus, const char *mod_dir,
                               const std::string &rel_path,
                               const void *data, size_t len,
                               const char *actor, df_diag_list_t *diags);

bool write_text_transactional(df_coedit_bus_t *bus, const char *mod_dir,
                              const std::string &rel_path,
                              const std::string &text,
                              const char *actor, df_diag_list_t *diags);

bool write_recipe_transactional(df_coedit_bus_t *bus, const char *mod_dir,
                                const std::string &rel_path,
                                const JVal &recipe_obj,
                                const char *actor, df_diag_list_t *diags);

bool write_cooked_merged_transactional(df_coedit_bus_t *bus, const char *mod_dir,
                                       const std::string &rel_path,
                                       const std::string &cooked_text,
                                       const char *actor,
                                       int *out_conflicts,
                                       df_diag_list_t *diags);

/* Uncompressed 32-bit BGRA top-left origin TGA encoder & reader */
bool encode_tga_rgba8_bytes(const uint8_t *rgba, uint32_t w, uint32_t h, std::vector<uint8_t> &out_tga);
bool inspect_tga_dimensions(const uint8_t *bytes, size_t len, uint32_t &out_w, uint32_t &out_h);

/* 1. stb_truetype DOOM 2016 "idf+" Distance-Field Font Baker & Inspector (wbhud_font_idf.cpp) */
int action_list_idf_fonts(const char *mod_dir, const JVal &params, JVal &out_res, df_diag_list_t *diags);
int action_bake_idf_font(df_core_ctx_t *core, df_coedit_bus_t *bus, const char *mod_dir,
                         const JVal &params, JVal &out_res, df_diag_list_t *diags);
int action_inspect_idf_font(const char *mod_dir, const JVal &params, JVal &out_res, df_diag_list_t *diags);

/* 2. WYSIWYG 16:9 / 16:10 / 21:9 Praetor Visor HUD & Reticle Pipeline (wbhud_visor_hud.cpp) */
int action_list_huds(const char *mod_dir, const JVal &params, JVal &out_res, df_diag_list_t *diags);
int action_inspect_hud(const char *mod_dir, const JVal &params, JVal &out_res, df_diag_list_t *diags);
int action_save_hud_recipe(df_coedit_bus_t *bus, const char *mod_dir,
                           const JVal &params, JVal &out_res, df_diag_list_t *diags);
int action_evaluate_hud_layout(const char *mod_dir, const JVal &params, JVal &out_res, df_diag_list_t *diags);
int action_cook_hud(df_core_ctx_t *core, df_coedit_bus_t *bus, const char *mod_dir,
                    const JVal &params, JVal &out_res, df_diag_list_t *diags);

/* 3. bswfc (BSW v23) Diegetic 3D idGuiEntity Terminal & Arcade GUI Pipeline (wbhud_gui_bswfc.cpp) */
int action_list_guis(const char *mod_dir, const JVal &params, JVal &out_res, df_diag_list_t *diags);
int action_inspect_gui(const char *mod_dir, const JVal &params, JVal &out_res, df_diag_list_t *diags);
int action_save_gui_recipe(df_coedit_bus_t *bus, const char *mod_dir,
                           const JVal &params, JVal &out_res, df_diag_list_t *diags);
int action_cook_gui_terminal(df_core_ctx_t *core, df_coedit_bus_t *bus, const char *mod_dir,
                             const JVal &params, JVal &out_res, df_diag_list_t *diags);
int action_decompile_bswf(df_coedit_bus_t *bus, const char *mod_dir,
                          const JVal &params, JVal &out_res, df_diag_list_t *diags);

/* 4. Route 2 (DOOM 2016 Native Default HUD Bindings) & Route 3 (Cross-Game Imported UI Browser) (wbhud_routes.cpp) */
int action_list_native_bindings(const char *mod_dir, const JVal &params, JVal &out_res, df_diag_list_t *diags);
int action_inspect_native_binding(const char *mod_dir, const JVal &params, JVal &out_res, df_diag_list_t *diags);
int action_save_native_binding(df_coedit_bus_t *bus, const char *mod_dir,
                               const JVal &params, JVal &out_res, df_diag_list_t *diags);
int action_cook_native_hud(df_core_ctx_t *core, df_coedit_bus_t *bus, const char *mod_dir,
                           const JVal &params, JVal &out_res, df_diag_list_t *diags);

int action_detect_ui_sources(const JVal &params, JVal &out_res, df_diag_list_t *diags);
int action_browse_imported_ui(df_core_ctx_t *core, const JVal &params, JVal &out_res, df_diag_list_t *diags);
int action_import_ui_element(df_core_ctx_t *core, const char *mod_dir,
                             const JVal &params, JVal &out_res, df_diag_list_t *diags);
int action_list_mod_ui_elements(const char *mod_dir, const JVal &params, JVal &out_res, df_diag_list_t *diags);

} /* namespace wbhud */

#endif /* DF_WBHUD_INTERNAL_H */
