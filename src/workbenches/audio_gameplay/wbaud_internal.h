/* wbaud_internal.h -- Shared JSON, Base64, SHA-256, filesystem, Rule-46 salt,
 * transactional undo, and 3-way CST helpers for the Audio & Gameplay workbenches.
 */
#ifndef DF_WBAUD_INTERNAL_H
#define DF_WBAUD_INTERNAL_H

#include "../df_workbenches.h"
#include "../../core/df_core.h"
#include "../../core/ipc/df_coedit_bus.h"
#include "../../cook/df_cook.h"
#include "../../cook/audio/df_audio_ext.h"
#include "../../cook/model/df_model_ext.h"

#include <cstddef>
#include <cstdint>
#include <string>
#include <utility>
#include <vector>

namespace wbaud {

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
    bool bval = false;
    double nval = 0.0;
    std::string sval;
    std::vector<JVal> arr;
    std::vector<std::pair<std::string, JVal>> obj;

    bool is_null() const { return type == JType::Null; }
    bool is_obj() const { return type == JType::Object; }
    bool is_arr() const { return type == JType::Array; }
    bool is_str() const { return type == JType::String; }
    bool is_num() const { return type == JType::Number; }

    const JVal *find(const char *key) const;
    std::string str(const char *key, const char *def_val = "") const;
    std::string str(const char *key, const std::string &def_val) const { return str(key, def_val.c_str()); }
    double num(const char *key, double def_val = 0.0) const;
    int integer(const char *key, int def_val = 0) const;
    bool boolean(const char *key, bool def_val = false) const;
};

bool json_parse(const char *text, JVal &out_val, std::string *out_err = nullptr);
std::string json_escape(const std::string &s);

class JOut {
public:
    JOut() { buf_.reserve(512); }

    void begin_obj();
    void end_obj();
    void begin_arr();
    void end_arr();

    void key(const char *k);
    void key_str(const std::string &k);

    void val_null();
    void val_bool(bool v);
    void val_int(int64_t v);
    void val_num(double v);
    void val_str(const std::string &v);
    void val_cstr(const char *v);
    void val_raw_json(const std::string &raw);

    void kv_bool(const char *k, bool v) { key(k); val_bool(v); }
    void kv_int(const char *k, int64_t v) { key(k); val_int(v); }
    void kv_num(const char *k, double v) { key(k); val_num(v); }
    void kv_str(const char *k, const std::string &v) { key(k); val_str(v); }
    void kv_cstr(const char *k, const char *v) { key(k); val_cstr(v); }

    const std::string &str() const { return buf_; }
    char *detach_cstr() const;

private:
    void pre_val();
    std::string buf_;
    struct Scope {
        bool is_obj;
        bool has_items;
        bool awaiting_val;
    };
    std::vector<Scope> stack_;
};

/* Base64 & SHA-256 */
std::string b64_encode(const uint8_t *data, size_t len);
bool b64_decode(const std::string &b64, std::vector<uint8_t> &out_bytes);
std::string sha256_hex(const uint8_t *data, size_t len);

/* String & identifier sanitizers */
std::string to_lower_ascii(const std::string &s);
bool iequals_ascii(const char *a, const char *b);
bool ends_with_ci(const std::string &s, const char *suffix);
bool starts_with_ci(const std::string &s, const char *prefix);
std::string sanitize_ident(const std::string &raw, const char *fallback = "item");
std::string sanitize_bank_stem(const std::string &raw, const char *fallback = "sfx_bank");
std::string strip_play_prefix(const std::string &event_or_stem);
std::string replace_all_str(const std::string &src, const std::string &needle, const std::string &repl);

/* Path & disk IO helpers */
std::string norm_rel_fwd(const std::string &rel);
std::string join_path_win(const std::string &base, const std::string &rel);
bool is_abs_path(const std::string &p);
std::string resolve_input_path(const std::string &mod_dir, const std::string &path_param);
bool ensure_parent_dirs_win(const std::string &full_win_path);
bool file_exists_win(const std::string &full_win_path);
bool read_file_bytes_win(const std::string &full_win_path, std::vector<uint8_t> &out_bytes);
bool read_file_text_win(const std::string &full_win_path, std::string &out_text);
bool write_raw_file_win(const std::string &full_win_path, const void *data, size_t len);
void list_workspace_files_rel(const std::string &mod_dir, bool include_studio_recipes,
                              std::vector<std::string> &out_rels);

/* Rule-46 salt & transactional / 3-way CST commit helpers */
bool ensure_mod_workspace_and_salt(const char *mod_dir, std::string &out_salt, df_diag_list_t *diags);

bool write_bytes_tx(df_coedit_bus_t *bus, const char *mod_dir, const std::string &rel_path,
                    const uint8_t *bytes, size_t len, const char *actor, df_diag_list_t *diags);
bool write_text_tx(df_coedit_bus_t *bus, const char *mod_dir, const std::string &rel_path,
                   const std::string &text, const char *actor, df_diag_list_t *diags);
bool write_cooked_cst_tx(df_coedit_bus_t *bus, const char *mod_dir, const std::string &rel_path,
                         const std::string &cooked_text, const char *actor,
                         int *out_conflicts, df_diag_list_t *diags);

/* Shared PCM DSP & Wwise v113 helpers exposed across audio & lipsync modules */
struct DspNormMetrics {
    uint32_t in_sample_rate = 0;
    uint16_t in_channels = 0;
    size_t in_frames = 0;
    size_t trimmed_lead_frames = 0;
    size_t trimmed_tail_frames = 0;
    uint32_t out_sample_rate = 48000;
    uint16_t out_channels = 1;
    size_t out_frames = 0;
    double before_peak_db = -120.0;
    double before_rms_db = -120.0;
    double after_peak_db = -120.0;
    double after_rms_db = -120.0;
};

struct DspNormOpts {
    bool trim_silence = true;
    double silence_threshold_db = -45.0;
    bool normalize = true;
    bool rms_mode = false; /* false = peak, true = rms */
    double target_db = -1.0;
    uint32_t target_sample_rate = 48000;
    bool force_mono = false;
};

bool dsp_process_pcm(const df_audio_pcm_t &in_pcm, const DspNormOpts &opts,
                     std::vector<int16_t> &out_samples, DspNormMetrics &out_metrics);
void serialize_wav_pcm16(const int16_t *samples, size_t frame_count,
                         uint32_t sample_rate, uint16_t channels,
                         bool has_loop, uint32_t loop_start, uint32_t loop_end,
                         std::vector<uint8_t> &out_wav);

struct V113EventGroupSpec {
    std::string play_event_name;
    std::string stop_event_name; /* optional, e.g. "stop_combat_music" */
    bool sequence_mode = false;  /* false = Random (0), true = Sequence (1) */
    float volume_db = 0.0f;
    float attenuation_max_dist = 0.0f;
    std::vector<std::string> wem_abs_paths;
    std::vector<uint32_t> wem_short_ids;
};

bool compile_v113_soundbank_ex(const std::string &bank_name,
                               const std::vector<V113EventGroupSpec> &groups,
                               const std::string &global_stop_event_name,
                               std::vector<uint8_t> &out_bnk_bytes,
                               df_bnk_info_t *out_info,
                               df_diag_list_t *diags);

std::string format_sound_decl_text(const std::string &bank_name,
                                   const std::string &play_event_name,
                                   float volume_db,
                                   float min_dist,
                                   float max_dist);

/* Workbench action handlers: Audio */
int action_audio_normalize_clip(df_core_ctx_t *core, df_coedit_bus_t *bus, const char *mod_dir,
                                const JVal &params, char **out_json, df_diag_list_t *diags);
int action_audio_cook_soundbank_recipe(df_core_ctx_t *core, df_coedit_bus_t *bus, const char *mod_dir,
                                       const JVal &params, char **out_json, df_diag_list_t *diags);
int action_audio_cook_combat_music(df_core_ctx_t *core, df_coedit_bus_t *bus, const char *mod_dir,
                                   const JVal &params, char **out_json, df_diag_list_t *diags);
int action_audio_bake_lipsync_vo(df_core_ctx_t *core, df_coedit_bus_t *bus, const char *mod_dir,
                                 const JVal &params, char **out_json, df_diag_list_t *diags);
int action_audio_list_recipes(df_core_ctx_t *core, const char *mod_dir,
                              const JVal &params, char **out_json, df_diag_list_t *diags);

/* Workbench action handlers: Gameplay */
int action_gameplay_diff_stock_decl(df_core_ctx_t *core, const char *mod_dir,
                                    const JVal &params, char **out_json, df_diag_list_t *diags);
int action_gameplay_save_decl_override(df_core_ctx_t *core, df_coedit_bus_t *bus, const char *mod_dir,
                                       const JVal &params, char **out_json, df_diag_list_t *diags);
int action_gameplay_cook_companion_scene(df_core_ctx_t *core, df_coedit_bus_t *bus, const char *mod_dir,
                                         const JVal &params, char **out_json, df_diag_list_t *diags);
int action_gameplay_export_prefab_kit(df_core_ctx_t *core, df_coedit_bus_t *bus, const char *mod_dir,
                                      const JVal &params, char **out_json, df_diag_list_t *diags);
int action_gameplay_import_prefab_kit(df_core_ctx_t *core, df_coedit_bus_t *bus, const char *mod_dir,
                                      const JVal &params, char **out_json, df_diag_list_t *diags);
int action_gameplay_list_presets(df_core_ctx_t *core, const char *mod_dir,
                                 const JVal &params, char **out_json, df_diag_list_t *diags);

} /* namespace wbaud */

#endif /* DF_WBAUD_INTERNAL_H */
