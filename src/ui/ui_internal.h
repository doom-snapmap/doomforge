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

/* ui_viewport.cpp -- interactive spatial gizmo handles (sockets, wound spheres, editor
 * bounds, weapon sights, room anchors) shown and dragged in the studio 3D viewport. */
enum DfVpHandle : int {
    DF_VP_HANDLE_NONE = 0,
    DF_VP_HANDLE_AXIS_X = 1,
    DF_VP_HANDLE_AXIS_Y = 2,
    DF_VP_HANDLE_AXIS_Z = 3,
    DF_VP_HANDLE_RADIUS = 4,
    DF_VP_HANDLE_BOUNDS_MIN = 5,
    DF_VP_HANDLE_BOUNDS_MAX = 6,
    DF_VP_HANDLE_CENTER = 7
};

struct DfVpGizmo {
    std::string kind;            /* "socket", "wound_sphere", "editor_bounds", "weapon_sight", "room_anchor" */
    std::string item_id;         /* "muzzle", "head_weakpoint", "bounds", ... */
    std::string target_rel_path; /* authored source (decl / recipe); empty for preview defaults */
    float pos[3] = {0.0f, 0.0f, 0.0f};  /* origin, or mins for editor_bounds */
    float ext[3] = {0.0f, 0.0f, 0.0f};  /* maxs for editor_bounds, otherwise optional extents */
    float radius = 0.0f;                /* wound_sphere radius */
    bool authored = false;              /* came from df_vscript_list_gizmos_json / gizmoApply */
};

struct DfVpRay {
    float origin[3] = {0.0f, 0.0f, 0.0f};
    float dir[3] = {0.0f, 0.0f, 1.0f};
};

struct DfVpPick {
    int gizmo = -1;
    int handle = DF_VP_HANDLE_NONE;
    float screen_dist = 1.0e9f;
};

struct DfVpDrag {
    bool active = false;
    int gizmo = -1;
    int handle = DF_VP_HANDLE_NONE;
    float start_pos[3] = {0.0f, 0.0f, 0.0f};
    float start_ext[3] = {0.0f, 0.0f, 0.0f};
    float start_radius = 0.0f;
    float axis_t0 = 0.0f;                      /* axis parameter under the cursor at grab */
    int plane_axis = 2;                         /* world axis held fixed by plane drags */
    float grab_offset[3] = {0.0f, 0.0f, 0.0f}; /* handle minus cursor hit at grab */
    float radius_offset = 0.0f;
    bool moved = false;
};

struct DfVpPose {
    float phase = 0.0f;         /* 0..1 across the scrubbed timeline */
    float bob = 0.0f;           /* body vertical bob in game units */
    float arm_swing = 0.0f;     /* right arm forward/back swing (left arm mirrors) */
    float recoil = 0.0f;        /* weapon kick-back along -X */
    float emissive_gain = 1.0f; /* emissive pulse multiplier */
};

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

    /* Interactive 3D viewport spatial gizmos and timeline frame-scrub pose */
    std::vector<DfVpGizmo> vp_gizmos;
    std::string vp_gizmo_asset;
    bool vp_gizmos_ready = false;
    int vp_selected = -1;
    int vp_hover_gizmo = -1;
    int vp_hover_handle = DF_VP_HANDLE_NONE;
    DfVpDrag vp_drag;
    int vp_frame = 0;
    int vp_total_frames = 0; /* 0 = idle time-driven preview */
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

/* Camera math shared by rendering and picking (screen pixels, origin top-left). */
bool df_ui_viewport_unproject(const df_viewport_camera_t &cam, int width, int height,
                              float sx, float sy, DfVpRay &out_ray);
bool df_ui_viewport_project(const df_viewport_camera_t &cam, int width, int height,
                            const float p[3], float out_xy[2]);
float df_ui_viewport_handle_len(const df_viewport_camera_t &cam, int height, const float origin[3], bool selected);

/* Gizmo set management */
void df_ui_viewport_default_gizmos(const std::string &target_asset, std::vector<DfVpGizmo> &out);
bool df_ui_viewport_gizmo_visible(const DfVpGizmo &g, unsigned overlay_flags, int shade_mode);
void df_ui_viewport_ensure_gizmos(DfUiApp *app, const std::string &target_asset);
int df_ui_viewport_merge_gizmos_json(DfUiApp *app, const std::string &target_asset, const std::string &list_json);
int df_ui_viewport_find_gizmo(const std::vector<DfVpGizmo> &gizmos, const std::string &kind, const std::string &item_id);
std::string df_ui_viewport_gizmo_label(const DfVpGizmo &g, int handle);
const char *df_ui_viewport_handle_name(int handle);

/* Deterministic ray picking and axis / plane / radius constrained dragging */
DfVpPick df_ui_viewport_pick_gizmo(const std::vector<DfVpGizmo> &gizmos, int selected,
                                   unsigned overlay_flags, int shade_mode,
                                   const df_viewport_camera_t &cam, int width, int height,
                                   float sx, float sy);
bool df_ui_viewport_begin_drag(DfVpDrag &drag, const std::vector<DfVpGizmo> &gizmos, const DfVpPick &pick,
                               const df_viewport_camera_t &cam, int width, int height, float sx, float sy);
bool df_ui_viewport_drag_gizmo(DfVpDrag &drag, std::vector<DfVpGizmo> &gizmos,
                               const df_viewport_camera_t &cam, int width, int height, float sx, float sy);
void df_ui_viewport_cancel_drag(DfVpDrag &drag, std::vector<DfVpGizmo> &gizmos);

/* Timeline frame-scrub pose articulation */
float df_ui_viewport_frame_phase(int frame, int total_frames);
DfVpPose df_ui_viewport_pose_at(float phase, bool weapon, bool timeline_driven);
void df_ui_viewport_set_frame(DfUiApp *app, int frame, int total_frames);

#endif /* DF_UI_INTERNAL_H */
