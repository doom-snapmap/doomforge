/* ui_shell.cpp -- Win32/C++20 + WebView2 Desktop IDE Shell host for Doomforge.
 * Dynamically loads WebView2Loader.dll via LoadLibraryW + GetProcAddress (100% /MT safe),
 * serves src/ui/web/*, shared snapmap-plus Studio assets (/shared/*), and raw binary
 * RGBA8 3D viewport frames (/api/viewport.rgba) through https://app.doomforge.local/,
 * synchronizes DWM dark/light window chrome, polls df_coedit_server_poll on WM_TIMER,
 * and drives offscreen zero-focus-steal headless_smoke verification + PNG capture.
 * Pure 7-bit ASCII.
 */
#include "ui_internal.h"

#include <dwmapi.h>
#include <objbase.h>
#include <shlobj.h>
#include <wrl.h>

#include <algorithm>
#include <cstdio>
#include <cstdlib>
#include <cstring>

#include "WebView2.h"
#include "WebView2EnvironmentOptions.h"

using namespace Microsoft::WRL;

namespace {

typedef HRESULT (STDAPICALLTYPE *PFN_CreateCoreWebView2EnvironmentWithOptions)(
    PCWSTR browserExecutableFolder,
    PCWSTR userDataFolder,
    ICoreWebView2EnvironmentOptions *environmentOptions,
    ICoreWebView2CreateCoreWebView2EnvironmentCompletedHandler *environmentCreatedHandler);

static constexpr UINT_PTR kTimerPollId = 1001;
static constexpr UINT_PTR kTimerSmokeWatchdogId = 1002;
static constexpr wchar_t kAppOrigin[] = L"https://app.doomforge.local";
static constexpr wchar_t kAppIndexUrl[] = L"https://app.doomforge.local/index.html";
static constexpr wchar_t kAppWildcard[] = L"https://app.doomforge.local/*";

static void enable_per_monitor_dpi_v2()
{
    HMODULE user32 = GetModuleHandleW(L"user32.dll");
    if (!user32) return;
    typedef BOOL (WINAPI *PFN_SetProcessDpiAwarenessContext)(HANDLE);
    auto fn = reinterpret_cast<PFN_SetProcessDpiAwarenessContext>(
        GetProcAddress(user32, "SetProcessDpiAwarenessContext"));
    if (fn) {
        /* DPI_AWARENESS_CONTEXT_PER_MONITOR_AWARE_V2 = ((HANDLE)-4) */
        fn(reinterpret_cast<HANDLE>((intptr_t)-4));
    }
}

static void remove_dir_tree_wide(const std::wstring &dir)
{
    if (dir.empty() || dir.size() < 8) return;
    std::wstring pat = dir + L"\\*";
    WIN32_FIND_DATAW fd;
    HANDLE h = FindFirstFileW(pat.c_str(), &fd);
    if (h != INVALID_HANDLE_VALUE) {
        do {
            if (wcscmp(fd.cFileName, L".") == 0 || wcscmp(fd.cFileName, L"..") == 0) continue;
            std::wstring child = dir + L"\\" + fd.cFileName;
            if (fd.dwFileAttributes & FILE_ATTRIBUTE_DIRECTORY) {
                remove_dir_tree_wide(child);
            } else {
                SetFileAttributesW(child.c_str(), FILE_ATTRIBUTE_NORMAL);
                DeleteFileW(child.c_str());
            }
        } while (FindNextFileW(h, &fd));
        FindClose(h);
    }
    RemoveDirectoryW(dir.c_str());
}

static std::wstring get_exe_dir_wide()
{
    wchar_t buf[2048] = {0};
    DWORD n = GetModuleFileNameW(nullptr, buf, (DWORD)(sizeof(buf) / sizeof(buf[0])));
    if (n == 0 || n >= sizeof(buf) / sizeof(buf[0])) return L"";
    std::wstring p(buf, n);
    size_t sep = p.find_last_of(L"\\/");
    return (sep == std::wstring::npos) ? L"" : p.substr(0, sep);
}

static std::wstring parent_dir_wide(const std::wstring &d)
{
    if (d.empty()) return L"";
    size_t sep = d.find_last_of(L"\\/");
    if (sep == std::wstring::npos || (sep == 2 && d[1] == L':')) return L"";
    return d.substr(0, sep);
}

/* Locate repository root containing src\ui\web\index.html and
 * third_party\snapmap_format\src\ui\webview\studio.css regardless of working directory. */
static bool resolve_repo_asset_dirs(DfUiApp *app)
{
    std::vector<std::wstring> seeds;
    wchar_t df_root_env[2048] = {0};
    DWORD df_root_n = GetEnvironmentVariableW(L"DOOMFORGE_ROOT", df_root_env, 2048);
    if (df_root_n > 0 && df_root_n < 2048) seeds.push_back(df_root_env);

    std::wstring exe_dir = get_exe_dir_wide();
    if (!exe_dir.empty()) seeds.push_back(exe_dir);

    wchar_t cwd[2048] = {0};
    if (GetCurrentDirectoryW(2048, cwd) > 0) seeds.push_back(cwd);

    for (const std::wstring &seed : seeds) {
        std::wstring cur = seed;
        for (int depth = 0; depth < 7 && !cur.empty(); depth++) {
            std::string root = df_ui_narrow(cur);
            std::string ui_web = df_ui_join_path(root, "src\\ui\\web");
            std::string sp_web = df_ui_join_path(root, "third_party\\snapmap_format\\src\\ui\\webview");
            if (df_ui_file_exists(df_ui_join_path(ui_web, "index.html")) &&
                df_ui_file_exists(df_ui_join_path(sp_web, "studio.css"))) {
                app->repo_root = root;
                app->ui_web_dir = ui_web;
                app->shared_webview_dir = sp_web;
                return true;
            }
            std::string pkg_web = df_ui_join_path(root, "ui\\web");
            std::string pkg_shared = df_ui_join_path(root, "ui\\shared");
            if (df_ui_file_exists(df_ui_join_path(pkg_web, "index.html")) &&
                df_ui_file_exists(df_ui_join_path(pkg_shared, "studio.css"))) {
                app->repo_root = root;
                app->ui_web_dir = pkg_web;
                app->shared_webview_dir = pkg_shared;
                return true;
            }
            cur = parent_dir_wide(cur);
        }
    }
    return false;
}

/* Dynamically load WebView2Loader.dll without static WebView2LoaderStatic.lib CRT coupling. */
static HMODULE load_webview2_loader_dll(const std::string &repo_root, std::string &out_loaded_path)
{
    out_loaded_path.clear();
    std::wstring exe_dir = get_exe_dir_wide();
    std::vector<std::wstring> candidates;

    if (!exe_dir.empty()) {
        candidates.push_back(exe_dir + L"\\WebView2Loader.dll");
        std::wstring p1 = parent_dir_wide(exe_dir);
        std::wstring p2 = parent_dir_wide(p1);
        std::wstring p3 = parent_dir_wide(p2);
        if (!p1.empty()) candidates.push_back(p1 + L"\\build\\WebView2Loader.dll");
        if (!p2.empty()) {
            candidates.push_back(p2 + L"\\build\\WebView2Loader.dll");
            candidates.push_back(p2 + L"\\WebView2Loader.dll");
        }
        if (!p3.empty()) {
            candidates.push_back(p3 + L"\\build\\WebView2Loader.dll");
            candidates.push_back(p3 + L"\\build\\webview2sdk\\build\\native\\x64\\WebView2Loader.dll");
        }
    }
    if (!repo_root.empty()) {
        std::wstring rw = df_ui_widen(repo_root);
        candidates.push_back(rw + L"\\build\\WebView2Loader.dll");
        candidates.push_back(rw + L"\\build\\webview2sdk\\build\\native\\x64\\WebView2Loader.dll");
    }

    for (const std::wstring &cand : candidates) {
        if (GetFileAttributesW(cand.c_str()) != INVALID_FILE_ATTRIBUTES) {
            HMODULE mod = LoadLibraryW(cand.c_str());
            if (mod) {
                out_loaded_path = df_ui_narrow(cand);
                return mod;
            }
        }
    }

    HMODULE fallback = LoadLibraryW(L"WebView2Loader.dll");
    if (fallback) out_loaded_path = "WebView2Loader.dll";
    return fallback;
}

static std::wstring choose_user_data_folder(bool headless_smoke, bool &out_cleanup)
{
    static volatile LONG s_udf_seq = 0;
    LONG seq = InterlockedIncrement(&s_udf_seq);
    DWORD pid = GetCurrentProcessId();

    if (headless_smoke) {
        wchar_t tmp[MAX_PATH] = {0};
        GetTempPathW(MAX_PATH, tmp);
        wchar_t sub[128];
        _snwprintf_s(sub, _countof(sub), _TRUNCATE, L"df_wv2_smoke_%lu_%ld", (unsigned long)pid, (long)seq);
        std::wstring udf = std::wstring(tmp) + sub;
        CreateDirectoryW(udf.c_str(), nullptr);
        out_cleanup = true;
        return udf;
    }

    out_cleanup = false;
    wchar_t local[1024] = {0};
    if (GetEnvironmentVariableW(L"LOCALAPPDATA", local, 1024) == 0 || !local[0]) {
        GetTempPathW(1024, local);
    }
    std::wstring base = std::wstring(local) + L"\\doomforge\\webview-profile";
    wchar_t inst[64];
    _snwprintf_s(inst, _countof(inst), _TRUNCATE, L"\\session_%lu_%ld", (unsigned long)pid, (long)seq);
    std::wstring udf = base + inst;
    df_ui_ensure_dir(df_ui_narrow(udf));
    return udf;
}

/* Populate an ephemeral mod with a clean structure + intentional fixable fault when
 * headless_smoke is invoked without an explicit mod_dir. */
static std::string create_default_smoke_mod()
{
    static volatile LONG s_mod_seq = 0;
    LONG seq = InterlockedIncrement(&s_mod_seq);
    char tmp[MAX_PATH] = {0};
    GetTempPathA(MAX_PATH, tmp);
    char folder[128];
    snprintf(folder, sizeof(folder), "df_ide_smoke_mod_%lu_%ld", (unsigned long)GetCurrentProcessId(), (long)seq);
    std::string dir = std::string(tmp) + folder;

    df_diag_list_t diags;
    df_diag_list_init(&diags);
    df_studio_init_project(dir.c_str(), "smokemd1", "Sentinel Gore Striker", "Doomforge", "enemy", &diags);
    df_diag_list_free(&diags);

    df_ui_ensure_dir(df_ui_join_path(dir, "entities"));
    df_ui_ensure_dir(df_ui_join_path(dir, "materials"));
    df_ui_ensure_dir(df_ui_join_path(dir, "scripts"));
    df_ui_ensure_dir(df_ui_join_path(dir, ".studio\\sources\\models"));

    const char *ent_decl =
        "// Sentinel Gore Striker actor declaration (CST comment preservation check)\n"
        "{\n"
        "    type enemy\n"
        "    name \"Sentinel Gore Striker\"\n"
        "    standin imp\n"
        "    toybox yes\n"
        "}\n";
    df_ui_write_file_atomic(df_ui_join_path(dir, "entities\\sentinel_striker.decl"), ent_decl, strlen(ent_decl));

    const char *mat_decl =
        "{\n"
        "    type layered\n"
        "    alphatest 0.5\n"
        "}\n";
    df_ui_write_file_atomic(df_ui_join_path(dir, "materials\\sentinel_armor.decl"), mat_decl, strlen(mat_decl));

    /* Intentional Layer 1 fixable fault: missing `api = 1` at top of scripts/main.lua */
    const char *bad_lua =
        "on.map_start(function()\n"
        "    if net.is_host() then\n"
        "        net.set_var(\"sentinel_ready\", true)\n"
        "    end\n"
        "end)\n";
    df_ui_write_file_atomic(df_ui_join_path(dir, "scripts\\main.lua"), bad_lua, strlen(bad_lua));
    return dir;
}

static std::wstring guess_content_type(const std::string &path)
{
    auto ends = [&](const char *suf) {
        size_t l = strlen(suf);
        return path.size() >= l && _stricmp(path.c_str() + path.size() - l, suf) == 0;
    };
    if (ends(".html")) return L"text/html; charset=utf-8";
    if (ends(".css")) return L"text/css; charset=utf-8";
    if (ends(".js")) return L"application/javascript; charset=utf-8";
    if (ends(".json")) return L"application/json; charset=utf-8";
    if (ends(".svg")) return L"image/svg+xml";
    if (ends(".png")) return L"image/png";
    return L"application/octet-stream";
}

static std::string query_param(const std::string &qs, const char *key, const char *def_val = "")
{
    size_t klen = strlen(key);
    size_t pos = 0;
    while (pos < qs.size()) {
        size_t amp = qs.find('&', pos);
        if (amp == std::string::npos) amp = qs.size();
        size_t eq = qs.find('=', pos);
        if (eq != std::string::npos && eq < amp && (eq - pos) == klen &&
            strncmp(qs.c_str() + pos, key, klen) == 0) {
            std::string raw = qs.substr(eq + 1, amp - eq - 1);
            std::string dec;
            for (size_t i = 0; i < raw.size(); i++) {
                if (raw[i] == '%' && i + 2 < raw.size()) {
                    char h[3] = {raw[i + 1], raw[i + 2], 0};
                    dec.push_back((char)strtoul(h, nullptr, 16));
                    i += 2;
                } else if (raw[i] == '+') {
                    dec.push_back(' ');
                } else {
                    dec.push_back(raw[i]);
                }
            }
            return dec;
        }
        pos = amp + 1;
    }
    return def_val ? std::string(def_val) : std::string();
}

static HRESULT make_stream_response(ICoreWebView2Environment *env,
                                    const void *bytes, size_t len,
                                    int status_code, const wchar_t *reason,
                                    const std::wstring &headers,
                                    ICoreWebView2WebResourceResponse **out_resp)
{
    if (!env || !out_resp) return E_POINTER;
    HGLOBAL mem = GlobalAlloc(GMEM_MOVEABLE, len ? len : 1);
    if (!mem) return E_OUTOFMEMORY;
    void *dst = GlobalLock(mem);
    if (!dst) {
        GlobalFree(mem);
        return E_OUTOFMEMORY;
    }
    if (len && bytes) memcpy(dst, bytes, len);
    GlobalUnlock(mem);

    ComPtr<IStream> stream;
    HRESULT hr = CreateStreamOnHGlobal(mem, TRUE, stream.GetAddressOf());
    if (FAILED(hr) || !stream) {
        GlobalFree(mem);
        return FAILED(hr) ? hr : E_FAIL;
    }
    ULARGE_INTEGER sz;
    sz.QuadPart = (ULONGLONG)len;
    stream->SetSize(sz);
    LARGE_INTEGER zero = {};
    stream->Seek(zero, STREAM_SEEK_SET, nullptr);

    return env->CreateWebResourceResponse(stream.Get(), status_code, reason, headers.c_str(), out_resp);
}

static HRESULT handle_web_resource_requested(DfUiApp *app, ICoreWebView2WebResourceRequestedEventArgs *args)
{
    if (!app || !args || !app->wv_env) return S_OK;
    ComPtr<ICoreWebView2WebResourceRequest> req;
    if (FAILED(args->get_Request(req.GetAddressOf())) || !req) return S_OK;

    LPWSTR uri_w = nullptr;
    if (FAILED(req->get_Uri(&uri_w)) || !uri_w) return S_OK;
    std::string uri = df_ui_narrow(uri_w);
    CoTaskMemFree(uri_w);

    const std::string prefix = "https://app.doomforge.local/";
    if (_strnicmp(uri.c_str(), prefix.c_str(), prefix.size()) != 0) return S_OK;

    std::string path_and_query = uri.substr(prefix.size());
    std::string rel_url = path_and_query;
    std::string query_str;
    size_t qpos = path_and_query.find('?');
    if (qpos != std::string::npos) {
        rel_url = path_and_query.substr(0, qpos);
        query_str = path_and_query.substr(qpos + 1);
    }
    if (rel_url.empty()) rel_url = "index.html";

    /* 0. Compact binary WebGL2 3D scene packet: /api/viewport.scene?asset=... */
    if (rel_url == "api/viewport.scene") {
        std::string asset = query_param(query_str, "asset", "");
        std::vector<uint8_t> packet;
        std::string source_kind;
        DfViewportStats vstats;
        df_ui_export_viewport_scene(app, asset, packet, source_kind, &vstats);

        wchar_t hdr_buf[640];
        _snwprintf_s(hdr_buf, _countof(hdr_buf), _TRUNCATE,
            L"Content-Type: application/octet-stream\r\n"
            L"Cache-Control: no-store\r\n"
            L"Access-Control-Allow-Origin: https://app.doomforge.local\r\n"
            L"Access-Control-Expose-Headers: X-Viewport-Source, X-Viewport-Tris, X-Viewport-Surfaces\r\n"
            L"X-Viewport-Tris: %d\r\n"
            L"X-Viewport-Surfaces: %d\r\n"
            L"X-Viewport-Source: %ls",
            vstats.tris, vstats.surfaces, df_ui_widen(source_kind).c_str());

        ComPtr<ICoreWebView2WebResourceResponse> resp;
        if (SUCCEEDED(make_stream_response(app->wv_env, packet.data(), packet.size(), 200, L"OK", hdr_buf, resp.GetAddressOf())) && resp) {
            args->put_Response(resp.Get());
        }
        return S_OK;
    }

    /* 1. Raw binary 3D viewport frame fallback endpoint: /api/viewport.rgba?... */
    if (rel_url == "api/viewport.rgba") {
        int w = std::clamp(atoi(query_param(query_str, "w", "800").c_str()), 64, 1920);
        int h = std::clamp(atoi(query_param(query_str, "h", "480").c_str()), 64, 1200);
        df_viewport_camera_t cam = {};
        cam.eye[0] = (float)atof(query_param(query_str, "ex", "110").c_str());
        cam.eye[1] = (float)atof(query_param(query_str, "ey", "-95").c_str());
        cam.eye[2] = (float)atof(query_param(query_str, "ez", "70").c_str());
        cam.target[0] = (float)atof(query_param(query_str, "tx", "0").c_str());
        cam.target[1] = (float)atof(query_param(query_str, "ty", "0").c_str());
        cam.target[2] = (float)atof(query_param(query_str, "tz", "36").c_str());
        cam.fov_y_deg = (float)atof(query_param(query_str, "fov", "50").c_str());
        int shade = std::clamp(atoi(query_param(query_str, "mode", "0").c_str()), 0, 9);
        cam.debug_mode = (df_view_debug_mode_t)(shade <= 5 ? shade : 0);
        cam.time_s = (float)atof(query_param(query_str, "t", "0").c_str());
        std::string asset = query_param(query_str, "asset", "");
        unsigned overlays = 0u;
        if (query_param(query_str, "grid", "1") != "0") overlays |= DF_VP_OVERLAY_GRID;
        if (query_param(query_str, "bounds", "0") == "1") overlays |= DF_VP_OVERLAY_BOUNDS;
        if (query_param(query_str, "wire", "0") == "1") overlays |= DF_VP_OVERLAY_WIRE;
        if (query_param(query_str, "sockets", "0") == "1") overlays |= DF_VP_OVERLAY_SOCKETS;

        std::vector<uint8_t> rgba;
        std::string source_kind;
        DfViewportStats vstats;
        df_ui_render_viewport_frame(app, asset, cam, shade, overlays, w, h, rgba, source_kind, &vstats);

        wchar_t hdr_buf[640];
        _snwprintf_s(hdr_buf, _countof(hdr_buf), _TRUNCATE,
            L"Content-Type: application/octet-stream\r\n"
            L"Cache-Control: no-store\r\n"
            L"Access-Control-Allow-Origin: https://app.doomforge.local\r\n"
            L"Access-Control-Expose-Headers: X-Viewport-Width, X-Viewport-Height, X-Viewport-Source, X-Viewport-Tris, X-Viewport-Surfaces\r\n"
            L"X-Viewport-Width: %d\r\n"
            L"X-Viewport-Height: %d\r\n"
            L"X-Viewport-Tris: %d\r\n"
            L"X-Viewport-Surfaces: %d\r\n"
            L"X-Viewport-Source: %ls",
            w, h, vstats.tris, vstats.surfaces, df_ui_widen(source_kind).c_str());

        ComPtr<ICoreWebView2WebResourceResponse> resp;
        if (SUCCEEDED(make_stream_response(app->wv_env, rgba.data(), rgba.size(), 200, L"OK", hdr_buf, resp.GetAddressOf())) && resp) {
            args->put_Response(resp.Get());
        }
        return S_OK;
    }

    /* 2. Static UI & Shared Studio Assets */
    std::string norm_rel;
    if (!df_ui_normalize_rel_path(rel_url, norm_rel)) {
        ComPtr<ICoreWebView2WebResourceResponse> resp;
        const char *msg = "400 Bad Request";
        if (SUCCEEDED(make_stream_response(app->wv_env, msg, strlen(msg), 400, L"Bad Request",
                                           L"Content-Type: text/plain; charset=utf-8", resp.GetAddressOf())) && resp) {
            args->put_Response(resp.Get());
        }
        return S_OK;
    }

    std::string disk_path;
    if (_strnicmp(norm_rel.c_str(), "shared/", 7) == 0) {
        disk_path = df_ui_join_path(app->shared_webview_dir, norm_rel.substr(7));
    } else {
        disk_path = df_ui_join_path(app->ui_web_dir, norm_rel);
    }

    std::vector<uint8_t> file_bytes;
    if (!df_ui_read_file(disk_path, file_bytes)) {
        ComPtr<ICoreWebView2WebResourceResponse> resp;
        const char *msg = "404 Not Found";
        if (SUCCEEDED(make_stream_response(app->wv_env, msg, strlen(msg), 404, L"Not Found",
                                           L"Content-Type: text/plain; charset=utf-8", resp.GetAddressOf())) && resp) {
            args->put_Response(resp.Get());
        }
        return S_OK;
    }

    /* Seed initial <html class="dark" lang="en"> or <html lang="en"> on index.html */
    if (norm_rel == "index.html") {
        std::string html(reinterpret_cast<const char *>(file_bytes.data()), file_bytes.size());
        const std::string marker = "<html lang=\"en\">";
        size_t pos = html.find(marker);
        if (pos != std::string::npos && app->current_theme == "dark") {
            html.replace(pos, marker.size(), "<html class=\"dark\" lang=\"en\">");
            file_bytes.assign(html.begin(), html.end());
        }
    }

    std::wstring headers = L"Content-Type: " + guess_content_type(norm_rel) +
                           L"\r\nCache-Control: no-store\r\nAccess-Control-Allow-Origin: https://app.doomforge.local";
    ComPtr<ICoreWebView2WebResourceResponse> resp;
    if (SUCCEEDED(make_stream_response(app->wv_env, file_bytes.data(), file_bytes.size(),
                                       200, L"OK", headers, resp.GetAddressOf())) && resp) {
        args->put_Response(resp.Get());
    }
    return S_OK;
}

static LRESULT CALLBACK DfIdeWndProc(HWND hwnd, UINT msg, WPARAM wp, LPARAM lp)
{
    DfUiApp *app = reinterpret_cast<DfUiApp *>(GetWindowLongPtrW(hwnd, GWLP_USERDATA));
    switch (msg) {
    case WM_NCCREATE: {
        CREATESTRUCTW *cs = reinterpret_cast<CREATESTRUCTW *>(lp);
        SetWindowLongPtrW(hwnd, GWLP_USERDATA, reinterpret_cast<LONG_PTR>(cs->lpCreateParams));
        break;
    }
    case WM_NCCALCSIZE:
        if (wp != 0 && app && !app->headless_smoke) {
            if (IsZoomed(hwnd)) {
                NCCALCSIZE_PARAMS *p = reinterpret_cast<NCCALCSIZE_PARAMS *>(lp);
                int fx = GetSystemMetrics(SM_CXFRAME) + GetSystemMetrics(SM_CXPADDEDBORDER);
                int fy = GetSystemMetrics(SM_CYFRAME) + GetSystemMetrics(SM_CXPADDEDBORDER);
                p->rgrc[0].left   += fx;
                p->rgrc[0].right  -= fx;
                p->rgrc[0].top    += fy;
                p->rgrc[0].bottom -= fy;
            }
            return 0;
        }
        break;
    case WM_GETMINMAXINFO:
        if (app && !app->headless_smoke) {
            MINMAXINFO *mmi = reinterpret_cast<MINMAXINFO *>(lp);
            mmi->ptMinTrackSize.x = 760;
            mmi->ptMinTrackSize.y = 480;
            return 0;
        }
        break;
    case WM_SIZE:
        if (app) {
            app->window_maximized = (IsZoomed(hwnd) != FALSE);
            if (app->wv_ctrl) {
                RECT rc = {};
                GetClientRect(hwnd, &rc);
                if (rc.right > rc.left && rc.bottom > rc.top) {
                    app->wv_ctrl->put_Bounds(rc);
                }
            }
            df_ui_post_window_state(app);
        }
        return 0;
    case WM_TIMER:
        if (app) {
            if (wp == kTimerPollId) {
                static unsigned s_tick = 0;
                s_tick++;
                df_ui_poll_background(app, s_tick);
            } else if (wp == kTimerSmokeWatchdogId && app->headless_smoke) {
                if (!app->smoke_finished) {
                    app->smoke_finished = true;
                    app->smoke_passed = false;
                    app->smoke_error = "Headless UI smoke watchdog timeout (45s).";
                }
                DestroyWindow(hwnd);
            }
        }
        return 0;
    case WM_KEYDOWN:
        if (app && app->webview_ready) {
            bool ctrl = (GetKeyState(VK_CONTROL) & 0x8000) != 0;
            bool shift = (GetKeyState(VK_SHIFT) & 0x8000) != 0;
            const char *key_name = nullptr;
            if (ctrl && shift && wp == 'B') key_name = "Ctrl+Shift+B";
            else if (ctrl && wp == 'S') key_name = "Ctrl+S";
            else if (ctrl && wp == 'Z') key_name = "Ctrl+Z";
            else if (ctrl && wp == 'Y') key_name = "Ctrl+Y";
            else if (ctrl && wp == 'B') key_name = "Ctrl+B";
            else if (ctrl && wp == 'J') key_name = "Ctrl+J";
            else if (ctrl && (wp == 'K' || wp == 'P')) key_name = "Ctrl+K";
            else if (!ctrl && wp == VK_F5) key_name = "F5";
            else if (!ctrl && wp == VK_F9) key_name = "F9";
            if (key_name) {
                char buf[96];
                snprintf(buf, sizeof(buf), "{\"kind\":\"hostShortcut\",\"key\":\"%s\"}", key_name);
                df_ui_post_json(app, buf);
                return 0;
            }
        }
        break;
    case WM_CLOSE:
        DestroyWindow(hwnd);
        return 0;
    case WM_DESTROY:
        KillTimer(hwnd, kTimerPollId);
        KillTimer(hwnd, kTimerSmokeWatchdogId);
        PostQuitMessage(0);
        return 0;
    }
    return DefWindowProcW(hwnd, msg, wp, lp);
}

} /* namespace */

/* -------------------------------------------------------------------------
 * Exported Helper Implementations & df_ui_run Entrypoint
 * ------------------------------------------------------------------------- */

void df_ui_apply_dwm_theme(HWND hwnd, bool is_dark)
{
    if (!hwnd) return;
    BOOL val = is_dark ? TRUE : FALSE;
    /* DWMWA_USE_IMMERSIVE_DARK_MODE = 20 (Win10 20H1+ / Win11), fallback 19 */
    if (FAILED(DwmSetWindowAttribute(hwnd, 20, &val, sizeof(val)))) {
        DwmSetWindowAttribute(hwnd, 19, &val, sizeof(val));
    }
}

void df_ui_post_json(DfUiApp *app, const std::string &utf8_json)
{
    if (!app || !app->webview) return;
    std::wstring w = df_ui_widen(utf8_json);
    app->webview->PostWebMessageAsJson(w.c_str());
}

void df_ui_post_window_state(DfUiApp *app)
{
    if (!app) return;
    bool zoomed = (app->hwnd && !app->headless_smoke) ? (IsZoomed(app->hwnd) != FALSE) : app->window_maximized;
    app->window_maximized = zoomed;
    if (!app->webview || !app->webview_ready) return;
    df_ui_post_json(app, zoomed
        ? "{\"kind\":\"windowState\",\"maximized\":true}"
        : "{\"kind\":\"windowState\",\"maximized\":false}");
}

int df_ui_map_nc_hit(const std::string &hit_name)
{
    if (_stricmp(hit_name.c_str(), "caption") == 0)     return HTCAPTION;
    if (_stricmp(hit_name.c_str(), "top") == 0)         return HTTOP;
    if (_stricmp(hit_name.c_str(), "bottom") == 0)      return HTBOTTOM;
    if (_stricmp(hit_name.c_str(), "left") == 0)        return HTLEFT;
    if (_stricmp(hit_name.c_str(), "right") == 0)       return HTRIGHT;
    if (_stricmp(hit_name.c_str(), "topleft") == 0)     return HTTOPLEFT;
    if (_stricmp(hit_name.c_str(), "topright") == 0)    return HTTOPRIGHT;
    if (_stricmp(hit_name.c_str(), "bottomleft") == 0)  return HTBOTTOMLEFT;
    if (_stricmp(hit_name.c_str(), "bottomright") == 0) return HTBOTTOMRIGHT;
    return 0;
}

void df_ui_request_screenshot(DfUiApp *app, const std::string &out_png_path, bool quit_when_done)
{
    if (!app || !app->webview || out_png_path.empty() || app->screenshot_in_flight) {
        if (quit_when_done && app && app->hwnd) PostMessageW(app->hwnd, WM_CLOSE, 0, 0);
        return;
    }

    ComPtr<IStream> mem_stream;
    if (FAILED(CreateStreamOnHGlobal(nullptr, TRUE, mem_stream.GetAddressOf())) || !mem_stream) {
        if (quit_when_done && app->hwnd) PostMessageW(app->hwnd, WM_CLOSE, 0, 0);
        return;
    }

    app->screenshot_in_flight = true;
    if (quit_when_done) app->pending_quit_after_screenshot = true;

    HRESULT hr = app->webview->CapturePreview(
        COREWEBVIEW2_CAPTURE_PREVIEW_IMAGE_FORMAT_PNG,
        mem_stream.Get(),
        Callback<ICoreWebView2CapturePreviewCompletedHandler>(
            [app, mem_stream, out_png_path](HRESULT error_code) -> HRESULT {
                app->screenshot_in_flight = false;
                bool ok = false;
                if (SUCCEEDED(error_code) && mem_stream) {
                    STATSTG st = {};
                    if (SUCCEEDED(mem_stream->Stat(&st, STATFLAG_NONAME)) && st.cbSize.QuadPart > 0) {
                        size_t sz = (size_t)st.cbSize.QuadPart;
                        std::vector<uint8_t> png(sz);
                        LARGE_INTEGER zero = {};
                        mem_stream->Seek(zero, STREAM_SEEK_SET, nullptr);
                        ULONG got = 0;
                        if (SUCCEEDED(mem_stream->Read(png.data(), (ULONG)sz, &got)) && got == (ULONG)sz) {
                            ok = df_ui_write_file_atomic(out_png_path, png.data(), png.size());
                            if (ok) app->screenshot_captured = true;
                        }
                    }
                }
                if (app->pending_quit_after_screenshot && app->hwnd) {
                    PostMessageW(app->hwnd, WM_CLOSE, 0, 0);
                } else {
                    DfJWriter jw;
                    jw.raw("{\"kind\":\"screenshotCaptured\",\"ok\":");
                    jw.boolean(ok);
                    jw.raw(",\"path\":"); jw.str(out_png_path);
                    jw.ch('}');
                    df_ui_post_json(app, jw.buf);
                }
                return S_OK;
            }).Get());

    if (FAILED(hr)) {
        app->screenshot_in_flight = false;
        if (app->pending_quit_after_screenshot && app->hwnd) {
            PostMessageW(app->hwnd, WM_CLOSE, 0, 0);
        }
    }
}

static void maybe_show_startup_error(bool headless_smoke, const char *msg)
{
    if (!headless_smoke && GetConsoleWindow() == nullptr && msg && msg[0]) {
        MessageBoxA(nullptr, msg, "Doomforge", MB_OK | MB_ICONERROR);
    }
}

extern "C" int df_ui_run(const df_ui_opts_t *opts, df_diag_list_t *diags)
{
    enable_per_monitor_dpi_v2();

    DfUiApp app;
    if (opts) app.opts = *opts;
    app.headless_smoke = (app.opts.headless_smoke != 0);
    if (!app.headless_smoke) {
        char smoke_env[16] = {0};
        if (GetEnvironmentVariableA("DOOMFORGE_HEADLESS_SMOKE", smoke_env, sizeof(smoke_env)) > 0 &&
            smoke_env[0] == '1') {
            app.headless_smoke = true;
            app.opts.headless_smoke = 1;
        }
    }
    std::string env_dump_path;
    if (!app.opts.headless_dump_json_path || !app.opts.headless_dump_json_path[0]) {
        char dump_env[1400] = {0};
        if (GetEnvironmentVariableA("DOOMFORGE_HEADLESS_DUMP", dump_env, sizeof(dump_env)) > 0 && dump_env[0]) {
            env_dump_path = dump_env;
            app.opts.headless_dump_json_path = env_dump_path.c_str();
        }
    }
    std::string normalized_mod_dir;
    if (app.opts.mod_dir && app.opts.mod_dir[0]) {
        std::string raw_mod = app.opts.mod_dir;
        size_t sep = raw_mod.find_last_of("\\/");
        std::string leaf = (sep == std::string::npos) ? raw_mod : raw_mod.substr(sep + 1);
        if (_stricmp(leaf.c_str(), "mod.json") == 0 && df_ui_file_exists(raw_mod)) {
            if (sep == std::string::npos) {
                normalized_mod_dir = ".";
            } else if (sep == 2 && raw_mod[1] == ':') {
                normalized_mod_dir = raw_mod.substr(0, 3);
            } else {
                normalized_mod_dir = (sep == 0) ? raw_mod.substr(0, 1) : raw_mod.substr(0, sep);
            }
            app.opts.mod_dir = normalized_mod_dir.c_str();
        }
    }
    if (!app.headless_smoke) {
        HANDLE h_out = GetStdHandle(STD_OUTPUT_HANDLE);
        DWORD con_pids[2] = {0, 0};
        if (h_out && h_out != INVALID_HANDLE_VALUE &&
            GetFileType(h_out) == FILE_TYPE_CHAR &&
            GetConsoleProcessList(con_pids, 2) == 1) {
            HWND con_hwnd = GetConsoleWindow();
            if (con_hwnd) ShowWindow(con_hwnd, SW_HIDE);
            FreeConsole();
        }
    }
    app.current_theme = (app.opts.theme && _stricmp(app.opts.theme, "light") == 0) ? "light" : "dark";
    app.boot_tick_ms = GetTickCount64();

    /* Optional screenshot target env vars (used for zero-focus-steal 1440x900 PNG capture) */
    char shot_env[1400] = {0};
    if (GetEnvironmentVariableA("DOOMFORGE_SCREENSHOT_PATH", shot_env, sizeof(shot_env)) > 0 && shot_env[0]) {
        app.screenshot_target_path = shot_env;
    }
    char shot_dir_env[1400] = {0};
    if (GetEnvironmentVariableA("DOOMFORGE_SCREENSHOT_DIR", shot_dir_env, sizeof(shot_dir_env)) > 0 && shot_dir_env[0]) {
        app.screenshot_dir = shot_dir_env;
    }

    if (!resolve_repo_asset_dirs(&app)) {
        const char *msg = "Could not locate UI assets (src/ui/web/index.html or ui/web/index.html).";
        df_diag_add(diags, 0, DF_SEV_ERROR, "DF_UI_ASSETS_NOT_FOUND", "", 0, msg);
        maybe_show_startup_error(app.headless_smoke, msg);
        return 0;
    }

    std::string loader_path;
    HMODULE wv_loader = load_webview2_loader_dll(app.repo_root, loader_path);
    if (!wv_loader) {
        const char *msg = "Could not load WebView2Loader.dll via LoadLibraryW.";
        df_diag_add(diags, 0, DF_SEV_ERROR, "DF_UI_WEBVIEW2_LOADER_MISSING", "", 0, msg);
        maybe_show_startup_error(app.headless_smoke, msg);
        return 0;
    }

    auto create_env_fn = reinterpret_cast<PFN_CreateCoreWebView2EnvironmentWithOptions>(
        GetProcAddress(wv_loader, "CreateCoreWebView2EnvironmentWithOptions"));
    if (!create_env_fn) {
        const char *msg = "CreateCoreWebView2EnvironmentWithOptions export missing in WebView2Loader.dll.";
        FreeLibrary(wv_loader);
        df_diag_add(diags, 0, DF_SEV_ERROR, "DF_UI_WEBVIEW2_ENTRY_MISSING", loader_path.c_str(), 0, msg);
        maybe_show_startup_error(app.headless_smoke, msg);
        return 0;
    }

    /* If headless_smoke has no explicit mod_dir, synthesize an ephemeral mod unless empty launch was requested */
    char empty_launch_env[16] = {0};
    bool force_empty_launch = (GetEnvironmentVariableA("DOOMFORGE_SMOKE_EMPTY_LAUNCH", empty_launch_env, sizeof(empty_launch_env)) > 0 &&
                               empty_launch_env[0] == '1');
    if (app.headless_smoke && !force_empty_launch && (!app.opts.mod_dir || !app.opts.mod_dir[0])) {
        app.temp_smoke_mod_dir = create_default_smoke_mod();
        app.opts.mod_dir = app.temp_smoke_mod_dir.c_str();
        app.cleanup_smoke_mod_on_exit = true;
    }

    HRESULT hr_com = CoInitializeEx(nullptr, COINIT_APARTMENTTHREADED);
    bool uninit_com = SUCCEEDED(hr_com);

    df_ui_bridge_init(&app, diags);

    const int client_w = (app.opts.width > 160) ? app.opts.width : 1440;
    const int client_h = (app.opts.height > 120) ? app.opts.height : 900;

    static const wchar_t *kClassName = L"DoomforgeDesktopIdeWindow";
    WNDCLASSEXW wc = {};
    wc.cbSize = sizeof(wc);
    wc.lpfnWndProc = DfIdeWndProc;
    wc.hInstance = GetModuleHandleW(nullptr);
    wc.hCursor = LoadCursor(nullptr, IDC_ARROW);
    wc.hbrBackground = reinterpret_cast<HBRUSH>(GetStockObject(BLACK_BRUSH));
    wc.lpszClassName = kClassName;
    RegisterClassExW(&wc);

    DWORD style = app.headless_smoke ? WS_POPUP : (WS_OVERLAPPEDWINDOW | WS_CLIPCHILDREN);
    DWORD ex_style = app.headless_smoke ? (WS_EX_TOOLWINDOW | WS_EX_NOACTIVATE) : 0;
    int win_w = client_w;
    int win_h = client_h;
    if (app.headless_smoke) {
        RECT wr = {0, 0, client_w, client_h};
        AdjustWindowRectEx(&wr, style, FALSE, ex_style);
        win_w = wr.right - wr.left;
        win_h = wr.bottom - wr.top;
    }
    int win_x = app.headless_smoke ? -16000 : CW_USEDEFAULT;
    int win_y = app.headless_smoke ? -16000 : CW_USEDEFAULT;

    app.hwnd = CreateWindowExW(
        ex_style, kClassName, L"Doomforge",
        style, win_x, win_y, win_w, win_h,
        nullptr, nullptr, GetModuleHandleW(nullptr), &app);

    if (!app.hwnd) {
        const char *msg = "CreateWindowExW failed for Doomforge IDE window.";
        df_ui_bridge_shutdown(&app);
        if (uninit_com) CoUninitialize();
        FreeLibrary(wv_loader);
        df_diag_add(diags, 0, DF_SEV_ERROR, "DF_UI_HWND_FAILED", "", 0, msg);
        maybe_show_startup_error(app.headless_smoke, msg);
        return 0;
    }

    if (!app.headless_smoke) {
        MARGINS shadow = {1, 1, 1, 1};
        DwmExtendFrameIntoClientArea(app.hwnd, &shadow);
        SetWindowPos(app.hwnd, nullptr, 0, 0, 0, 0,
                     SWP_FRAMECHANGED | SWP_NOMOVE | SWP_NOSIZE | SWP_NOZORDER | SWP_NOACTIVATE);
    }

    df_ui_apply_dwm_theme(app.hwnd, app.current_theme == "dark");
    ShowWindow(app.hwnd, app.headless_smoke ? SW_SHOWNOACTIVATE : SW_SHOWNORMAL);
    UpdateWindow(app.hwnd);

    SetTimer(app.hwnd, kTimerPollId, 150, nullptr);
    if (app.headless_smoke) {
        SetTimer(app.hwnd, kTimerSmokeWatchdogId, 45000, nullptr);
    }

    app.user_data_folder = choose_user_data_folder(app.headless_smoke, app.cleanup_udf_on_exit);

    auto env_opts = Make<CoreWebView2EnvironmentOptions>();
    if (env_opts) {
        env_opts->put_AdditionalBrowserArguments(
            L"--disable-renderer-backgrounding "
            L"--disable-background-timer-throttling "
            L"--disable-backgrounding-occluded-windows "
            L"--disable-features=CalculateNativeWinOcclusion,IntensiveWakeUpThrottling");
    }

    bool env_init_failed = false;
    std::string env_fail_msg;

    HRESULT hr_env = create_env_fn(
        nullptr,
        app.user_data_folder.c_str(),
        env_opts.Get(),
        Callback<ICoreWebView2CreateCoreWebView2EnvironmentCompletedHandler>(
            [&app, &env_init_failed, &env_fail_msg](HRESULT result, ICoreWebView2Environment *env) -> HRESULT {
                if (FAILED(result) || !env) {
                    env_init_failed = true;
                    char buf[128];
                    snprintf(buf, sizeof(buf), "WebView2 environment creation failed (HRESULT 0x%08lX).", (unsigned long)result);
                    env_fail_msg = buf;
                    if (app.hwnd) PostMessageW(app.hwnd, WM_CLOSE, 0, 0);
                    return S_OK;
                }
                app.wv_env = env;
                app.wv_env->AddRef();

                return env->CreateCoreWebView2Controller(
                    app.hwnd,
                    Callback<ICoreWebView2CreateCoreWebView2ControllerCompletedHandler>(
                        [&app, &env_init_failed, &env_fail_msg](HRESULT c_res, ICoreWebView2Controller *ctrl) -> HRESULT {
                            if (FAILED(c_res) || !ctrl) {
                                env_init_failed = true;
                                char buf[128];
                                snprintf(buf, sizeof(buf), "WebView2 controller creation failed (HRESULT 0x%08lX).", (unsigned long)c_res);
                                env_fail_msg = buf;
                                if (app.hwnd) PostMessageW(app.hwnd, WM_CLOSE, 0, 0);
                                return S_OK;
                            }
                            app.wv_ctrl = ctrl;
                            app.wv_ctrl->AddRef();
                            app.wv_ctrl->get_CoreWebView2(&app.webview);
                            if (!app.webview) {
                                env_init_failed = true;
                                env_fail_msg = "get_CoreWebView2 returned null.";
                                if (app.hwnd) PostMessageW(app.hwnd, WM_CLOSE, 0, 0);
                                return S_OK;
                            }

                            ICoreWebView2Settings *settings = nullptr;
                            if (SUCCEEDED(app.webview->get_Settings(&settings)) && settings) {
                                settings->put_AreDefaultContextMenusEnabled(FALSE);
                                settings->put_IsStatusBarEnabled(FALSE);
                                settings->Release();
                            }

                            RECT rc = {};
                            GetClientRect(app.hwnd, &rc);
                            app.wv_ctrl->put_Bounds(rc);
                            app.wv_ctrl->put_IsVisible(TRUE);

                            EventRegistrationToken tok = {};
                            app.webview->AddWebResourceRequestedFilter(kAppWildcard, COREWEBVIEW2_WEB_RESOURCE_CONTEXT_ALL);
                            app.webview->add_WebResourceRequested(
                                Callback<ICoreWebView2WebResourceRequestedEventHandler>(
                                    [&app](ICoreWebView2 *, ICoreWebView2WebResourceRequestedEventArgs *args) -> HRESULT {
                                        return handle_web_resource_requested(&app, args);
                                    }).Get(), &tok);

                            app.webview->add_NavigationStarting(
                                Callback<ICoreWebView2NavigationStartingEventHandler>(
                                    [](ICoreWebView2 *, ICoreWebView2NavigationStartingEventArgs *args) -> HRESULT {
                                        if (!args) return S_OK;
                                        LPWSTR uri = nullptr;
                                        bool ok = false;
                                        if (SUCCEEDED(args->get_Uri(&uri)) && uri) {
                                            ok = (_wcsnicmp(uri, kAppOrigin, wcslen(kAppOrigin)) == 0);
                                            CoTaskMemFree(uri);
                                        }
                                        if (!ok) args->put_Cancel(TRUE);
                                        return S_OK;
                                    }).Get(), &tok);

                            app.webview->add_NewWindowRequested(
                                Callback<ICoreWebView2NewWindowRequestedEventHandler>(
                                    [](ICoreWebView2 *, ICoreWebView2NewWindowRequestedEventArgs *args) -> HRESULT {
                                        if (args) args->put_Handled(TRUE);
                                        return S_OK;
                                    }).Get(), &tok);

                            app.webview->add_WebMessageReceived(
                                Callback<ICoreWebView2WebMessageReceivedEventHandler>(
                                    [&app](ICoreWebView2 *, ICoreWebView2WebMessageReceivedEventArgs *args) -> HRESULT {
                                        if (!args) return S_OK;
                                        LPWSTR src = nullptr;
                                        bool trusted = SUCCEEDED(args->get_Source(&src)) && src &&
                                                       (_wcsnicmp(src, kAppOrigin, wcslen(kAppOrigin)) == 0);
                                        if (src) CoTaskMemFree(src);
                                        if (!trusted) return S_OK;

                                        LPWSTR json_w = nullptr;
                                        if (SUCCEEDED(args->get_WebMessageAsJson(&json_w)) && json_w) {
                                            std::string utf8 = df_ui_narrow(json_w);
                                            CoTaskMemFree(json_w);
                                            df_ui_handle_web_message(&app, utf8);
                                        }
                                        return S_OK;
                                    }).Get(), &tok);

                            app.webview->add_NavigationCompleted(
                                Callback<ICoreWebView2NavigationCompletedEventHandler>(
                                    [&app, &env_init_failed, &env_fail_msg](ICoreWebView2 *, ICoreWebView2NavigationCompletedEventArgs *args) -> HRESULT {
                                        BOOL nav_ok = FALSE;
                                        if (!args || FAILED(args->get_IsSuccess(&nav_ok)) || !nav_ok) {
                                            env_init_failed = true;
                                            env_fail_msg = "WebView2 NavigationCompleted failed for index.html.";
                                            if (app.hwnd) PostMessageW(app.hwnd, WM_CLOSE, 0, 0);
                                            return S_OK;
                                        }
                                        app.webview_ready = true;
                                        return S_OK;
                                    }).Get(), &tok);

                            app.webview->Navigate(kAppIndexUrl);
                            return S_OK;
                        }).Get());
            }).Get());

    if (FAILED(hr_env)) {
        DestroyWindow(app.hwnd);
        app.hwnd = nullptr;
        df_ui_bridge_shutdown(&app);
        if (uninit_com) CoUninitialize();
        FreeLibrary(wv_loader);
        df_diag_add(diags, 0, DF_SEV_ERROR, "DF_UI_WEBVIEW2_INIT_FAILED", "", 0,
                    "CreateCoreWebView2EnvironmentWithOptions returned failure.");
        return 0;
    }

    MSG msg;
    while (GetMessageW(&msg, nullptr, 0, 0) > 0) {
        TranslateMessage(&msg);
        DispatchMessageW(&msg);
    }

    /* Clean COM & WebView2 teardown BEFORE removing temporary profile directories */
    if (app.wv_ctrl) {
        app.wv_ctrl->Close();
    }
    if (app.webview) {
        app.webview->Release();
        app.webview = nullptr;
    }
    if (app.wv_ctrl) {
        app.wv_ctrl->Release();
        app.wv_ctrl = nullptr;
    }
    if (app.wv_env) {
        app.wv_env->Release();
        app.wv_env = nullptr;
    }

    df_ui_bridge_shutdown(&app);

    if (uninit_com) {
        CoUninitialize();
    }
    FreeLibrary(wv_loader);

    if (app.cleanup_udf_on_exit && !app.user_data_folder.empty()) {
        Sleep(40);
        remove_dir_tree_wide(app.user_data_folder);
    }
    if (app.cleanup_smoke_mod_on_exit && !app.temp_smoke_mod_dir.empty()) {
        remove_dir_tree_wide(df_ui_widen(app.temp_smoke_mod_dir));
    }

    if (env_init_failed) {
        df_diag_add(diags, 0, DF_SEV_ERROR, "DF_UI_WEBVIEW2_RUNTIME_ERROR", "", 0,
                    env_fail_msg.empty() ? "WebView2 runtime failed to initialize." : env_fail_msg.c_str());
        return 0;
    }

    if (app.headless_smoke && (!app.smoke_finished || !app.smoke_passed)) {
        df_diag_add(diags, 0, DF_SEV_ERROR, "DF_UI_HEADLESS_SMOKE_FAILED", "", 0,
                    app.smoke_error.empty() ? "Headless IDE smoke checks failed." : app.smoke_error.c_str());
        return 0;
    }

    return 1;
}
