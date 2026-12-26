/* ui_internal.h -- Internal C++20 state, JSON helpers, and subsystem interfaces
 * for the Doomforge Win32 + WebView2 Desktop IDE Shell.
 * Pure 7-bit ASCII.
 */
#ifndef DF_UI_INTERNAL_H
#define DF_UI_INTERNAL_H

#ifndef WIN32_LEAN_AND_MEAN
#define WIN32_LEAN_AND_MEAN
#endif
#ifndef NOMINMAX
#define NOMINMAX
#endif
#include <windows.h>

#include <cstdint>
#include <map>
#include <string>
#include <vector>

#include "df_ui.h"
#include "../core/df_core.h"
#include "../core/ipc/df_coedit_bus.h"
#include "../audit/df_audit.h"
#include "../sim/df_sim.h"
#include "../render/df_render.h"

struct ICoreWebView2;
struct ICoreWebView2Controller;
struct ICoreWebView2Environment;

/* Minimal RFC 8259 JSON DOM value used exclusively inside src/ui/ */
enum class DfJType {
    Null = 0,
    Bool,
    Number,
    String,
    Array,
    Object
};

struct DfJVal {
    DfJType type = DfJType::Null;
    bool bval = false;
    double nval = 0.0;
    std::string sval;
    std::vector<DfJVal> arr;
    std::vector<std::pair<std::string, DfJVal>> obj;

    const DfJVal *get(const char *key) const;
    std::string str(const char *key, const char *def_val = "") const;
    int integer(const char *key, int def_val = 0) const;
    double number(const char *key, double def_val = 0.0) const;
    bool boolean(const char *key, bool def_val = false) const;
};

bool df_ui_json_parse(const std::string &text, DfJVal &out_root);

class DfJWriter {
public:
    std::string buf;

    DfJWriter() { buf.reserve(1024); }
    void raw(const char *s) { if (s) buf += s; }
    void raw_n(const char *s, size_t n) { if (s && n) buf.append(s, n); }
    void ch(char c) { buf.push_back(c); }
    void boolean(bool v) { buf += (v ? "true" : "false"); }
    void i64(long long v);
    void u64(unsigned long long v);
    void f64(double v);
    void str(const std::string &s);
    void str_c(const char *s) { str(s ? std::string(s) : std::string()); }
    void key(const char *k) { str_c(k); buf.push_back(':'); }
};

/* UTF-8 <-> UTF-16 and filesystem helpers */
std::wstring df_ui_widen(const std::string &utf8);
std::string df_ui_narrow(const std::wstring &wide);
bool df_ui_read_file(const std::string &abs_path, std::vector<uint8_t> &out_bytes);
bool df_ui_read_text_file(const std::string &abs_path, std::string &out_text);
bool df_ui_write_file_atomic(const std::string &abs_path, const void *data, size_t len);
bool df_ui_file_exists(const std::string &abs_path);
bool df_ui_dir_exists(const std::string &abs_path);
bool df_ui_ensure_dir(const std::string &abs_dir);
bool df_ui_normalize_rel_path(const std::string &in_rel, std::string &out_rel_slash);
std::string df_ui_join_path(const std::string &base, const std::string &rel);

struct DfUiApp {
    df_ui_opts_t opts = {};
    HWND hwnd = nullptr;
    ICoreWebView2Environment *wv_env = nullptr;
    ICoreWebView2Controller *wv_ctrl = nullptr;
    ICoreWebView2 *webview = nullptr;
    bool webview_ready = false;

    std::string repo_root;
    std::string shared_webview_dir;
    std::string ui_web_dir;
    std::wstring user_data_folder;
    bool cleanup_udf_on_exit = false;

    std::string temp_smoke_mod_dir;
    bool cleanup_smoke_mod_on_exit = false;

    df_core_ctx_t core = {};
    df_render_ctx_t render_ctx = {};
    df_coedit_bus_t *bus = nullptr;

    std::string current_theme = "dark";
    std::string active_mod_dir;
    std::string open_rel_path;

    bool livelink_online = false;
    std::string livelink_pipe;
    std::string last_proposals_sig;

    /* Non-blocking \\.\pipe\doomforge-studio listener for Snapmap+ "Open in Doomforge" */
    HANDLE studio_pipes[2] = { INVALID_HANDLE_VALUE, INVALID_HANDLE_VALUE };
    bool studio_pipe_listening = false;

    /* Cached 7-layer verification state & cold/warm timings */
    bool has_last_audit = false;
    df_audit_report_t last_audit_report = {};
    df_diag_list_t last_audit_diags = {};
    df_sim_report_t last_sim_report = {};
    double cold_audit_ms = 0.0;
    double warm_audit_ms = 0.0;
    int audit_pass_count = 0;

    /* Pending bus events queued during df_coedit_server_poll */
    struct BusEvent {
        std::string kind;
        std::string rel_path;
        std::string payload_json;
    };
    std::vector<BusEvent> pending_bus_events;

    /* Headless smoke & screenshot state */
    bool headless_smoke = false;
    bool smoke_finished = false;
    bool smoke_passed = false;
    std::string smoke_receipt_json;
    std::string smoke_error;
    std::string screenshot_target_path;
    std::string screenshot_dir;
    bool screenshot_captured = false;
    bool screenshot_in_flight = false;
    bool pending_quit_after_screenshot = false;
    ULONGLONG boot_tick_ms = 0;
};

/* ui_shell.cpp exports to bridge */
void df_ui_apply_dwm_theme(HWND hwnd, bool is_dark);
void df_ui_post_json(DfUiApp *app, const std::string &utf8_json);
void df_ui_request_screenshot(DfUiApp *app, const std::string &out_png_path, bool quit_when_done);

/* ui_bridge.cpp */
void df_ui_bridge_init(DfUiApp *app, df_diag_list_t *boot_diags);
void df_ui_bridge_shutdown(DfUiApp *app);
void df_ui_handle_web_message(DfUiApp *app, const std::string &utf8_json);
void df_ui_on_bus_event(void *user_data, const char *event_kind,
                        const char *rel_path, const char *payload_json);
void df_ui_poll_background(DfUiApp *app, unsigned tick);

/* ui_viewport.cpp -- shading passes 0..5 match df_view_debug_mode_t; 6..9 are studio-only:
 * 6 Base Color, 7 Normals, 8 Roughness, 9 Hit Zones. */
enum DfViewportOverlay : unsigned {
    DF_VP_OVERLAY_GRID = 1u,
    DF_VP_OVERLAY_BOUNDS = 2u,
    DF_VP_OVERLAY_WIRE = 4u,
    DF_VP_OVERLAY_SOCKETS = 8u
};

struct DfViewportStats {
    int tris = 0;
    int surfaces = 0;
};

bool df_ui_render_viewport_frame(DfUiApp *app,
                                 const std::string &target_asset,
                                 const df_viewport_camera_t &cam,
                                 int shade_mode,
                                 unsigned overlay_flags,
                                 int width, int height,
                                 std::vector<uint8_t> &out_rgba,
                                 std::string &out_source,
                                 DfViewportStats *out_stats);

#endif /* DF_UI_INTERNAL_H */
