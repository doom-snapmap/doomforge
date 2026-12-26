/* lgt_denoiser.cpp -- Dynamic Intel OpenImageDenoise (OIDN 1.x / 2.x C API) loader
 * and deterministic 5-iteration edge-stopping B3-spline Joint Albedo+Normal A-Trous
 * Wavelet (SVGF) HDR denoiser fallback. Pure 7-bit ASCII.
 */
#define _CRT_SECURE_NO_WARNINGS
#define WIN32_LEAN_AND_MEAN
#define NOMINMAX
#include <windows.h>

#include "lgt_internal.h"

#include <algorithm>
#include <cmath>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <string>
#include <vector>

namespace {

using namespace df_lgt;

/* --------------------------------------------------------------------------
 * 1. Clean-Room Apache-2.0 Intel OpenImageDenoise (OIDN 1.x & 2.x) C API ABI
 * -------------------------------------------------------------------------- */

typedef struct OIDNDeviceImpl *OIDNDevice;
typedef struct OIDNBufferImpl *OIDNBuffer;
typedef struct OIDNFilterImpl *OIDNFilter;

enum {
    DF_OIDN_DEVICE_TYPE_DEFAULT = 0,
    DF_OIDN_DEVICE_TYPE_CPU     = 1
};

enum {
    DF_OIDN_FORMAT_FLOAT3 = 3
};

enum {
    DF_OIDN_ACCESS_READ  = 0,
    DF_OIDN_ACCESS_WRITE = 1
};

enum {
    DF_OIDN_ERROR_NONE = 0
};

typedef OIDNDevice (*pfn_oidnNewDevice)(int type);
typedef void       (*pfn_oidnCommitDevice)(OIDNDevice device);
typedef void       (*pfn_oidnReleaseDevice)(OIDNDevice device);
typedef int        (*pfn_oidnGetDeviceError)(OIDNDevice device, const char **outMessage);

typedef OIDNBuffer (*pfn_oidnNewBuffer)(OIDNDevice device, size_t byteSize);
typedef OIDNBuffer (*pfn_oidnNewSharedBuffer)(OIDNDevice device, void *devPtr, size_t byteSize);
typedef void       (*pfn_oidnReleaseBuffer)(OIDNBuffer buffer);
typedef void      *(*pfn_oidnGetBufferData)(OIDNBuffer buffer);
typedef void       (*pfn_oidnReadBuffer)(OIDNBuffer buffer, size_t byteOffset, size_t byteSize, void *dstHostPtr);
typedef void       (*pfn_oidnWriteBuffer)(OIDNBuffer buffer, size_t byteOffset, size_t byteSize, const void *srcHostPtr);
typedef void      *(*pfn_oidnMapBuffer)(OIDNBuffer buffer, int access, size_t byteOffset, size_t byteSize);
typedef void       (*pfn_oidnUnmapBuffer)(OIDNBuffer buffer, void *mappedPtr);

typedef OIDNFilter (*pfn_oidnNewFilter)(OIDNDevice device, const char *type);
typedef void       (*pfn_oidnSetFilterImage)(OIDNFilter filter, const char *name, OIDNBuffer buffer,
                                             int format, size_t width, size_t height,
                                             size_t byteOffset, size_t pixelByteStride, size_t rowByteStride);
typedef void       (*pfn_oidnSetSharedFilterImage)(OIDNFilter filter, const char *name, void *devPtr,
                                                   int format, size_t width, size_t height,
                                                   size_t byteOffset, size_t pixelByteStride, size_t rowByteStride);
typedef void       (*pfn_oidnSetFilter1b)(OIDNFilter filter, const char *name, bool value);
typedef void       (*pfn_oidnCommitFilter)(OIDNFilter filter);
typedef void       (*pfn_oidnExecuteFilter)(OIDNFilter filter);
typedef void       (*pfn_oidnReleaseFilter)(OIDNFilter filter);

struct OidnApi {
    HMODULE dll = nullptr;
    bool available = false;
    wchar_t loaded_path[MAX_PATH * 2] = { 0 };

    pfn_oidnNewDevice            NewDevice = nullptr;
    pfn_oidnCommitDevice         CommitDevice = nullptr;
    pfn_oidnReleaseDevice        ReleaseDevice = nullptr;
    pfn_oidnGetDeviceError       GetDeviceError = nullptr;

    pfn_oidnNewBuffer            NewBuffer = nullptr;
    pfn_oidnNewSharedBuffer      NewSharedBuffer = nullptr;
    pfn_oidnReleaseBuffer        ReleaseBuffer = nullptr;
    pfn_oidnGetBufferData        GetBufferData = nullptr;
    pfn_oidnReadBuffer           ReadBuffer = nullptr;
    pfn_oidnWriteBuffer          WriteBuffer = nullptr;
    pfn_oidnMapBuffer            MapBuffer = nullptr;
    pfn_oidnUnmapBuffer          UnmapBuffer = nullptr;

    pfn_oidnNewFilter            NewFilter = nullptr;
    pfn_oidnSetFilterImage       SetFilterImage = nullptr;
    pfn_oidnSetSharedFilterImage SetSharedFilterImage = nullptr;
    pfn_oidnSetFilter1b          SetFilter1b = nullptr;
    pfn_oidnCommitFilter         CommitFilter = nullptr;
    pfn_oidnExecuteFilter        ExecuteFilter = nullptr;
    pfn_oidnReleaseFilter        ReleaseFilter = nullptr;
};

INIT_ONCE g_oidn_once = INIT_ONCE_STATIC_INIT;
OidnApi g_oidn;

bool file_exists_w(const wchar_t *p) {
    if (!p || !p[0]) return false;
    DWORD attr = GetFileAttributesW(p);
    return attr != INVALID_FILE_ATTRIBUTES && !(attr & FILE_ATTRIBUTE_DIRECTORY);
}

bool read_reg_string_w(HKEY root, const wchar_t *subkey, const wchar_t *val_name, wchar_t *out_buf, DWORD out_chars) {
    out_buf[0] = L'\0';
    HKEY hk = nullptr;
    if (RegOpenKeyExW(root, subkey, 0, KEY_READ, &hk) != ERROR_SUCCESS) return false;
    DWORD type = 0;
    DWORD bytes = (out_chars - 1u) * sizeof(wchar_t);
    LONG rc = RegQueryValueExW(hk, val_name, nullptr, &type, reinterpret_cast<LPBYTE>(out_buf), &bytes);
    RegCloseKey(hk);
    if (rc != ERROR_SUCCESS || (type != REG_SZ && type != REG_EXPAND_SZ)) {
        out_buf[0] = L'\0';
        return false;
    }
    out_buf[bytes / sizeof(wchar_t)] = L'\0';
    for (wchar_t *c = out_buf; *c; ++c) {
        if (*c == L'/') *c = L'\\';
    }
    return out_buf[0] != L'\0';
}

/* Scan Steam libraryfolders.vdf for all library roots to locate DOOMEternal\doomSandBox\OpenImageDenoise.dll. */
void append_steam_oidn_candidates(std::vector<std::wstring> &cands) {
    wchar_t steam_dir[MAX_PATH * 2] = { 0 };
    if (!read_reg_string_w(HKEY_CURRENT_USER, L"Software\\Valve\\Steam", L"SteamPath", steam_dir, MAX_PATH * 2)) {
        read_reg_string_w(HKEY_LOCAL_MACHINE, L"SOFTWARE\\WOW6432Node\\Valve\\Steam", L"InstallPath", steam_dir, MAX_PATH * 2);
    }

    std::vector<std::wstring> lib_roots;
    if (steam_dir[0]) {
        lib_roots.push_back(steam_dir);
        std::wstring vdf_paths[2] = {
            std::wstring(steam_dir) + L"\\steamapps\\libraryfolders.vdf",
            std::wstring(steam_dir) + L"\\config\\libraryfolders.vdf"
        };
        for (const std::wstring &vp : vdf_paths) {
            HANDLE hf = CreateFileW(vp.c_str(), GENERIC_READ, FILE_SHARE_READ | FILE_SHARE_WRITE,
                                    nullptr, OPEN_EXISTING, FILE_ATTRIBUTE_NORMAL, nullptr);
            if (hf == INVALID_HANDLE_VALUE) continue;
            DWORD sz = GetFileSize(hf, nullptr);
            if (sz > 0 && sz < (4u * 1024u * 1024u)) {
                std::string txt(sz, '\0');
                DWORD got = 0;
                if (ReadFile(hf, txt.data(), sz, &got, nullptr) && got > 0) {
                    txt.resize(got);
                    /* Extract all quoted "path" "<dir>" entries in libraryfolders.vdf. */
                    size_t pos = 0;
                    while ((pos = txt.find("\"path\"", pos)) != std::string::npos) {
                        pos += 6;
                        size_t q1 = txt.find('"', pos);
                        if (q1 == std::string::npos) break;
                        size_t q2 = q1 + 1;
                        std::string raw_dir;
                        while (q2 < txt.size() && txt[q2] != '"') {
                            if (txt[q2] == '\\' && q2 + 1 < txt.size()) {
                                ++q2;
                            }
                            raw_dir.push_back(txt[q2]);
                            ++q2;
                        }
                        if (!raw_dir.empty()) {
                            int wlen = MultiByteToWideChar(CP_UTF8, 0, raw_dir.c_str(), -1, nullptr, 0);
                            if (wlen > 1) {
                                std::wstring wdir(static_cast<size_t>(wlen - 1), L'\0');
                                MultiByteToWideChar(CP_UTF8, 0, raw_dir.c_str(), -1, wdir.data(), wlen);
                                for (wchar_t &ch : wdir) {
                                    if (ch == L'/') ch = L'\\';
                                }
                                lib_roots.push_back(wdir);
                            }
                        }
                        pos = (q2 < txt.size()) ? (q2 + 1) : txt.size();
                    }
                }
            }
            CloseHandle(hf);
        }
    }

    /* Standard fallback Steam library folders on developer workstations. */
    lib_roots.push_back(L"D:\\SteamLibrary");
    lib_roots.push_back(L"C:\\Program Files (x86)\\Steam");
    lib_roots.push_back(L"E:\\SteamLibrary");
    lib_roots.push_back(L"F:\\SteamLibrary");

    for (const std::wstring &root : lib_roots) {
        cands.push_back(root + L"\\steamapps\\common\\DOOMEternal\\doomSandBox\\OpenImageDenoise.dll");
    }
}

bool try_bind_oidn_module(HMODULE mod, const wchar_t *label, OidnApi *api) {
    if (!mod) return false;

    auto sym = [mod](const char *name) -> FARPROC {
        return GetProcAddress(mod, name);
    };

    OidnApi tmp;
    tmp.dll                  = mod;
    tmp.NewDevice            = reinterpret_cast<pfn_oidnNewDevice>(sym("oidnNewDevice"));
    tmp.CommitDevice         = reinterpret_cast<pfn_oidnCommitDevice>(sym("oidnCommitDevice"));
    tmp.ReleaseDevice        = reinterpret_cast<pfn_oidnReleaseDevice>(sym("oidnReleaseDevice"));
    tmp.GetDeviceError       = reinterpret_cast<pfn_oidnGetDeviceError>(sym("oidnGetDeviceError"));

    tmp.NewBuffer            = reinterpret_cast<pfn_oidnNewBuffer>(sym("oidnNewBuffer"));
    tmp.NewSharedBuffer      = reinterpret_cast<pfn_oidnNewSharedBuffer>(sym("oidnNewSharedBuffer"));
    tmp.ReleaseBuffer        = reinterpret_cast<pfn_oidnReleaseBuffer>(sym("oidnReleaseBuffer"));
    tmp.GetBufferData        = reinterpret_cast<pfn_oidnGetBufferData>(sym("oidnGetBufferData"));
    tmp.ReadBuffer           = reinterpret_cast<pfn_oidnReadBuffer>(sym("oidnReadBuffer"));
    tmp.WriteBuffer          = reinterpret_cast<pfn_oidnWriteBuffer>(sym("oidnWriteBuffer"));
    tmp.MapBuffer            = reinterpret_cast<pfn_oidnMapBuffer>(sym("oidnMapBuffer"));
    tmp.UnmapBuffer          = reinterpret_cast<pfn_oidnUnmapBuffer>(sym("oidnUnmapBuffer"));

    tmp.NewFilter            = reinterpret_cast<pfn_oidnNewFilter>(sym("oidnNewFilter"));
    tmp.SetFilterImage       = reinterpret_cast<pfn_oidnSetFilterImage>(sym("oidnSetFilterImage"));
    tmp.SetSharedFilterImage = reinterpret_cast<pfn_oidnSetSharedFilterImage>(sym("oidnSetSharedFilterImage"));
    tmp.SetFilter1b          = reinterpret_cast<pfn_oidnSetFilter1b>(sym("oidnSetFilter1b"));
    tmp.CommitFilter         = reinterpret_cast<pfn_oidnCommitFilter>(sym("oidnCommitFilter"));
    tmp.ExecuteFilter        = reinterpret_cast<pfn_oidnExecuteFilter>(sym("oidnExecuteFilter"));
    tmp.ReleaseFilter        = reinterpret_cast<pfn_oidnReleaseFilter>(sym("oidnReleaseFilter"));

    bool has_core = tmp.NewDevice && tmp.CommitDevice && tmp.ReleaseDevice && tmp.GetDeviceError &&
                    tmp.NewFilter && tmp.SetFilter1b && tmp.CommitFilter && tmp.ExecuteFilter && tmp.ReleaseFilter;
    bool has_shared = (tmp.SetSharedFilterImage != nullptr) ||
                      (tmp.NewSharedBuffer != nullptr && tmp.SetFilterImage != nullptr && tmp.ReleaseBuffer != nullptr);
    bool has_owned = (tmp.NewBuffer != nullptr && tmp.ReleaseBuffer != nullptr && tmp.SetFilterImage != nullptr) &&
                     ((tmp.ReadBuffer != nullptr && tmp.WriteBuffer != nullptr) ||
                      (tmp.MapBuffer != nullptr && tmp.UnmapBuffer != nullptr) ||
                      (tmp.GetBufferData != nullptr));

    if (!has_core || (!has_shared && !has_owned)) {
        FreeLibrary(mod);
        return false;
    }

    /* Smoke-probe device creation so missing OIDN_device_cpu.dll in OIDN 2.x fails gracefully here. */
    OIDNDevice dev = tmp.NewDevice(DF_OIDN_DEVICE_TYPE_DEFAULT);
    if (dev) {
        tmp.CommitDevice(dev);
        const char *err_msg = nullptr;
        if (tmp.GetDeviceError(dev, &err_msg) != DF_OIDN_ERROR_NONE) {
            tmp.ReleaseDevice(dev);
            dev = nullptr;
        }
    }
    if (!dev) {
        dev = tmp.NewDevice(DF_OIDN_DEVICE_TYPE_CPU);
        if (dev) {
            tmp.CommitDevice(dev);
            const char *err_msg = nullptr;
            if (tmp.GetDeviceError(dev, &err_msg) != DF_OIDN_ERROR_NONE) {
                tmp.ReleaseDevice(dev);
                dev = nullptr;
            }
        }
    }
    if (!dev) {
        FreeLibrary(mod);
        return false;
    }
    tmp.ReleaseDevice(dev);

    tmp.available = true;
    if (label) {
        wcsncpy_s(tmp.loaded_path, label, _TRUNCATE);
    }
    *api = tmp;
    return true;
}

BOOL CALLBACK init_oidn_once_cb(PINIT_ONCE, PVOID, PVOID *) {
    std::vector<std::wstring> candidates;

    /* 1. OIDN_ROOT\bin\OpenImageDenoise.dll */
    wchar_t oidn_root[MAX_PATH * 2] = { 0 };
    DWORD env_len = GetEnvironmentVariableW(L"OIDN_ROOT", oidn_root, MAX_PATH * 2);
    if (env_len > 0 && env_len < MAX_PATH * 2) {
        std::wstring root(oidn_root);
        while (!root.empty() && (root.back() == L'\\' || root.back() == L'/')) root.pop_back();
        candidates.push_back(root + L"\\bin\\OpenImageDenoise.dll");
        candidates.push_back(root + L"\\OpenImageDenoise.dll");
    }

    /* 2. <exe_dir>\OpenImageDenoise.dll and <repo>\third_party\oidn\bin\OpenImageDenoise.dll */
    wchar_t exe_path[MAX_PATH * 2] = { 0 };
    DWORD exe_len = GetModuleFileNameW(nullptr, exe_path, MAX_PATH * 2);
    if (exe_len > 0 && exe_len < MAX_PATH * 2) {
        std::wstring ep(exe_path);
        size_t slash = ep.find_last_of(L"\\/");
        if (slash != std::wstring::npos) {
            std::wstring exe_dir = ep.substr(0, slash);
            candidates.push_back(exe_dir + L"\\OpenImageDenoise.dll");
            candidates.push_back(exe_dir + L"\\..\\third_party\\oidn\\bin\\OpenImageDenoise.dll");
            candidates.push_back(exe_dir + L"\\..\\..\\..\\third_party\\oidn\\bin\\OpenImageDenoise.dll");
        }
    }

    /* 3. Steam DOOMEternal\doomSandBox\OpenImageDenoise.dll via Steam VDF & local library scan */
    append_steam_oidn_candidates(candidates);

    /* 4. PATH resolution via SearchPathW so LOAD_WITH_ALTERED_SEARCH_PATH gets an absolute path */
    wchar_t path_hit[MAX_PATH * 2] = { 0 };
    DWORD sp = SearchPathW(nullptr, L"OpenImageDenoise.dll", nullptr, MAX_PATH * 2, path_hit, nullptr);
    if (sp > 0 && sp < MAX_PATH * 2) {
        candidates.push_back(path_hit);
    }

    for (const std::wstring &cand : candidates) {
        if (!file_exists_w(cand.c_str())) continue;
        wchar_t full_path[MAX_PATH * 2] = { 0 };
        DWORD fl = GetFullPathNameW(cand.c_str(), MAX_PATH * 2, full_path, nullptr);
        const wchar_t *load_target = (fl > 0 && fl < MAX_PATH * 2) ? full_path : cand.c_str();
        HMODULE mod = LoadLibraryExW(load_target, nullptr, LOAD_WITH_ALTERED_SEARCH_PATH);
        if (mod && try_bind_oidn_module(mod, load_target, &g_oidn)) {
            return TRUE;
        }
    }

    return TRUE;
}

bool oidn_write_buf(const OidnApi &api, OIDNBuffer buf, const void *src, size_t bytes) {
    if (!buf || !src || bytes == 0u) return false;
    if (api.WriteBuffer) {
        api.WriteBuffer(buf, 0u, bytes, src);
        return true;
    }
    if (api.MapBuffer && api.UnmapBuffer) {
        void *dst = api.MapBuffer(buf, DF_OIDN_ACCESS_WRITE, 0u, bytes);
        if (!dst) return false;
        std::memcpy(dst, src, bytes);
        api.UnmapBuffer(buf, dst);
        return true;
    }
    if (api.GetBufferData) {
        void *dst = api.GetBufferData(buf);
        if (!dst) return false;
        std::memcpy(dst, src, bytes);
        return true;
    }
    return false;
}

bool oidn_read_buf(const OidnApi &api, OIDNBuffer buf, void *dst, size_t bytes) {
    if (!buf || !dst || bytes == 0u) return false;
    if (api.ReadBuffer) {
        api.ReadBuffer(buf, 0u, bytes, dst);
        return true;
    }
    if (api.MapBuffer && api.UnmapBuffer) {
        void *src = api.MapBuffer(buf, DF_OIDN_ACCESS_READ, 0u, bytes);
        if (!src) return false;
        std::memcpy(dst, src, bytes);
        api.UnmapBuffer(buf, src);
        return true;
    }
    if (api.GetBufferData) {
        void *src = api.GetBufferData(buf);
        if (!src) return false;
        std::memcpy(dst, src, bytes);
        return true;
    }
    return false;
}

bool run_oidn_filter(int width, int height,
                     std::vector<float> &col_clean,
                     std::vector<float> *alb_clean,
                     std::vector<float> *nrm_clean,
                     float *out_denoised_rgb) {
    InitOnceExecuteOnce(&g_oidn_once, init_oidn_once_cb, nullptr, nullptr);
    if (!g_oidn.available) return false;

    const OidnApi &api = g_oidn;
    OIDNDevice dev = api.NewDevice(DF_OIDN_DEVICE_TYPE_DEFAULT);
    if (dev) {
        api.CommitDevice(dev);
        const char *msg = nullptr;
        if (api.GetDeviceError(dev, &msg) != DF_OIDN_ERROR_NONE) {
            api.ReleaseDevice(dev);
            dev = nullptr;
        }
    }
    if (!dev) {
        dev = api.NewDevice(DF_OIDN_DEVICE_TYPE_CPU);
        if (!dev) return false;
        api.CommitDevice(dev);
        const char *msg = nullptr;
        if (api.GetDeviceError(dev, &msg) != DF_OIDN_ERROR_NONE) {
            api.ReleaseDevice(dev);
            return false;
        }
    }

    const size_t w = static_cast<size_t>(width);
    const size_t h = static_cast<size_t>(height);
    const size_t byte_size = w * h * 3u * sizeof(float);
    bool succeeded = false;

    /* Path A: zero-copy shared buffer / shared filter image (OIDN 2.x NewSharedBuffer or 1.x/2.x SetSharedFilterImage). */
    if (api.SetSharedFilterImage || (api.NewSharedBuffer && api.SetFilterImage && api.ReleaseBuffer)) {
        OIDNFilter flt = api.NewFilter(dev, "RT");
        if (flt) {
            OIDNBuffer sb_col = nullptr, sb_alb = nullptr, sb_nrm = nullptr, sb_out = nullptr;
            if (api.NewSharedBuffer && api.SetFilterImage && api.ReleaseBuffer) {
                sb_col = api.NewSharedBuffer(dev, col_clean.data(), byte_size);
                sb_out = api.NewSharedBuffer(dev, out_denoised_rgb, byte_size);
                if (alb_clean) sb_alb = api.NewSharedBuffer(dev, alb_clean->data(), byte_size);
                if (nrm_clean) sb_nrm = api.NewSharedBuffer(dev, nrm_clean->data(), byte_size);

                if (sb_col && sb_out) {
                    api.SetFilterImage(flt, "color", sb_col, DF_OIDN_FORMAT_FLOAT3, w, h, 0u, 0u, 0u);
                    if (sb_alb) api.SetFilterImage(flt, "albedo", sb_alb, DF_OIDN_FORMAT_FLOAT3, w, h, 0u, 0u, 0u);
                    if (sb_nrm) api.SetFilterImage(flt, "normal", sb_nrm, DF_OIDN_FORMAT_FLOAT3, w, h, 0u, 0u, 0u);
                    api.SetFilterImage(flt, "output", sb_out, DF_OIDN_FORMAT_FLOAT3, w, h, 0u, 0u, 0u);
                }
            } else {
                api.SetSharedFilterImage(flt, "color", col_clean.data(), DF_OIDN_FORMAT_FLOAT3, w, h, 0u, 0u, 0u);
                if (alb_clean) api.SetSharedFilterImage(flt, "albedo", alb_clean->data(), DF_OIDN_FORMAT_FLOAT3, w, h, 0u, 0u, 0u);
                if (nrm_clean) api.SetSharedFilterImage(flt, "normal", nrm_clean->data(), DF_OIDN_FORMAT_FLOAT3, w, h, 0u, 0u, 0u);
                api.SetSharedFilterImage(flt, "output", out_denoised_rgb, DF_OIDN_FORMAT_FLOAT3, w, h, 0u, 0u, 0u);
            }

            api.SetFilter1b(flt, "hdr", true);
            api.CommitFilter(flt);
            const char *err_msg = nullptr;
            if (api.GetDeviceError(dev, &err_msg) == DF_OIDN_ERROR_NONE) {
                api.ExecuteFilter(flt);
                if (api.GetDeviceError(dev, &err_msg) == DF_OIDN_ERROR_NONE) {
                    succeeded = true;
                }
            }

            if (sb_col) api.ReleaseBuffer(sb_col);
            if (sb_alb) api.ReleaseBuffer(sb_alb);
            if (sb_nrm) api.ReleaseBuffer(sb_nrm);
            if (sb_out) api.ReleaseBuffer(sb_out);
            api.ReleaseFilter(flt);
        }
    }

    /* Path B: device-owned OIDNBuffer fallback (required by discrete SYCL/CUDA/HIP GPU OIDN backends). */
    if (!succeeded && api.NewBuffer && api.ReleaseBuffer && api.SetFilterImage) {
        OIDNFilter flt = api.NewFilter(dev, "RT");
        if (flt) {
            OIDNBuffer b_col = api.NewBuffer(dev, byte_size);
            OIDNBuffer b_out = api.NewBuffer(dev, byte_size);
            OIDNBuffer b_alb = alb_clean ? api.NewBuffer(dev, byte_size) : nullptr;
            OIDNBuffer b_nrm = nrm_clean ? api.NewBuffer(dev, byte_size) : nullptr;

            bool copy_ok = b_col && b_out && oidn_write_buf(api, b_col, col_clean.data(), byte_size);
            if (copy_ok && alb_clean) copy_ok = b_alb && oidn_write_buf(api, b_alb, alb_clean->data(), byte_size);
            if (copy_ok && nrm_clean) copy_ok = b_nrm && oidn_write_buf(api, b_nrm, nrm_clean->data(), byte_size);

            if (copy_ok) {
                api.SetFilterImage(flt, "color", b_col, DF_OIDN_FORMAT_FLOAT3, w, h, 0u, 0u, 0u);
                if (b_alb) api.SetFilterImage(flt, "albedo", b_alb, DF_OIDN_FORMAT_FLOAT3, w, h, 0u, 0u, 0u);
                if (b_nrm) api.SetFilterImage(flt, "normal", b_nrm, DF_OIDN_FORMAT_FLOAT3, w, h, 0u, 0u, 0u);
                api.SetFilterImage(flt, "output", b_out, DF_OIDN_FORMAT_FLOAT3, w, h, 0u, 0u, 0u);
                api.SetFilter1b(flt, "hdr", true);
                api.CommitFilter(flt);
                const char *err_msg = nullptr;
                if (api.GetDeviceError(dev, &err_msg) == DF_OIDN_ERROR_NONE) {
                    api.ExecuteFilter(flt);
                    if (api.GetDeviceError(dev, &err_msg) == DF_OIDN_ERROR_NONE &&
                        oidn_read_buf(api, b_out, out_denoised_rgb, byte_size)) {
                        succeeded = true;
                    }
                }
            }

            if (b_col) api.ReleaseBuffer(b_col);
            if (b_alb) api.ReleaseBuffer(b_alb);
            if (b_nrm) api.ReleaseBuffer(b_nrm);
            if (b_out) api.ReleaseBuffer(b_out);
            api.ReleaseFilter(flt);
        }
    }

    api.ReleaseDevice(dev);

    if (succeeded) {
        const size_t n_floats = w * h * 3u;
        for (size_t i = 0; i < n_floats; ++i) {
            if (!std::isfinite(out_denoised_rgb[i])) {
                return false;
            }
            if (out_denoised_rgb[i] < 0.0f) out_denoised_rgb[i] = 0.0f;
        }
    }
    return succeeded;
}

/* --------------------------------------------------------------------------
 * 2. Deterministic 5-Level Edge-Stopping B3-Spline Joint A-Trous Wavelet (SVGF)
 * -------------------------------------------------------------------------- */

float pow32_fast(float x) {
    if (x <= 0.0f) return 0.0f;
    float x2 = x * x;
    float x4 = x2 * x2;
    float x8 = x4 * x4;
    float x16 = x8 * x8;
    return x16 * x16;
}

void run_svgf_atrous_5level(int width, int height,
                            const std::vector<float> &col_in,
                            const std::vector<float> *alb_in,
                            const std::vector<float> *nrm_in,
                            float *out_rgb) {
    const size_t npix = static_cast<size_t>(width) * static_cast<size_t>(height);
    std::vector<float> ping = col_in;
    std::vector<float> pong(npix * 3u, 0.0f);
    std::vector<float> var_ping(npix, 0.0f);
    std::vector<float> var_pong(npix, 0.0f);

    auto guide_weight = [&](int px, int py, int qx, int qy) -> float {
        size_t pi = (static_cast<size_t>(py) * static_cast<size_t>(width) + static_cast<size_t>(px)) * 3u;
        size_t qi = (static_cast<size_t>(qy) * static_cast<size_t>(width) + static_cast<size_t>(qx)) * 3u;
        float w = 1.0f;
        if (nrm_in) {
            const float *np = nrm_in->data() + pi;
            const float *nq = nrm_in->data() + qi;
            float ndot = np[0] * nq[0] + np[1] * nq[1] + np[2] * nq[2];
            w *= pow32_fast(std::max(0.0f, ndot));
            if (w < 1e-8f) return 0.0f;
        }
        if (alb_in) {
            const float *ap = alb_in->data() + pi;
            const float *aq = alb_in->data() + qi;
            float dr = ap[0] - aq[0];
            float dg = ap[1] - aq[1];
            float db = ap[2] - aq[2];
            float d2 = dr * dr + dg * dg + db * db;
            /* Tight sigma_albedo = 0.08 keeps step edges razor-sharp. */
            w *= std::exp(-d2 / (2.0f * 0.08f * 0.08f));
        }
        return w;
    };

    /* Initial guide-aware 3x3 luminance variance estimation. */
    for (int y = 0; y < height; ++y) {
        for (int x = 0; x < width; ++x) {
            float m1 = 0.0f;
            float m2 = 0.0f;
            float wsum = 0.0f;
            for (int dy = -1; dy <= 1; ++dy) {
                int qy = std::clamp(y + dy, 0, height - 1);
                for (int dx = -1; dx <= 1; ++dx) {
                    int qx = std::clamp(x + dx, 0, width - 1);
                    float gw = (dx == 0 && dy == 0) ? 1.0f : guide_weight(x, y, qx, qy);
                    if (gw <= 1e-6f) continue;
                    size_t qi = (static_cast<size_t>(qy) * static_cast<size_t>(width) + static_cast<size_t>(qx)) * 3u;
                    float lum = luminance(Vec3(ping[qi + 0], ping[qi + 1], ping[qi + 2]));
                    m1 += gw * lum;
                    m2 += gw * lum * lum;
                    wsum += gw;
                }
            }
            size_t idx = static_cast<size_t>(y) * static_cast<size_t>(width) + static_cast<size_t>(x);
            if (wsum > 1e-6f) {
                m1 /= wsum;
                m2 /= wsum;
                var_ping[idx] = std::max(0.0f, m2 - m1 * m1);
            }
        }
    }

    /* 5-iteration B3-spline [1/16, 1/4, 3/8, 1/4, 1/16] A-Trous wavelet filter (steps 1, 2, 4, 8, 16). */
    static const float kB3[5] = { 1.0f / 16.0f, 4.0f / 16.0f, 6.0f / 16.0f, 4.0f / 16.0f, 1.0f / 16.0f };
    const bool has_guides = (alb_in != nullptr || nrm_in != nullptr);
    const float sigma_l = has_guides ? 6.0f : 2.5f;

    for (int level = 0; level < 5; ++level) {
        const int step = 1 << level;

        for (int y = 0; y < height; ++y) {
            for (int x = 0; x < width; ++x) {
                const size_t p_pix = static_cast<size_t>(y) * static_cast<size_t>(width) + static_cast<size_t>(x);
                const size_t pi = p_pix * 3u;
                const float lum_p = luminance(Vec3(ping[pi + 0], ping[pi + 1], ping[pi + 2]));

                /* 3x3 smoothed variance pre-filter around p. */
                float gvar = 0.0f;
                float gvw = 0.0f;
                static const float kG3[3] = { 0.25f, 0.50f, 0.25f };
                for (int vy = -1; vy <= 1; ++vy) {
                    int ry = std::clamp(y + vy, 0, height - 1);
                    for (int vx = -1; vx <= 1; ++vx) {
                        int rx = std::clamp(x + vx, 0, width - 1);
                        float kw = kG3[vx + 1] * kG3[vy + 1] * guide_weight(x, y, rx, ry);
                        gvar += kw * var_ping[static_cast<size_t>(ry) * static_cast<size_t>(width) + static_cast<size_t>(rx)];
                        gvw += kw;
                    }
                }
                if (gvw > 1e-6f) gvar /= gvw;

                /* Relative luminance denominator stabilizes HDR darks & highlights uniformly. */
                float rel_scale = std::max(0.05f, lum_p * 0.35f);
                float denom_l = sigma_l * std::sqrt(gvar + 1e-4f) + rel_scale * 0.25f + 1e-4f;

                Vec3 sum_rgb(0.0f, 0.0f, 0.0f);
                float sum_var = 0.0f;
                float sum_w = 0.0f;

                for (int ky = -2; ky <= 2; ++ky) {
                    int qy = std::clamp(y + ky * step, 0, height - 1);
                    float wy = kB3[ky + 2];
                    for (int kx = -2; kx <= 2; ++kx) {
                        int qx = std::clamp(x + kx * step, 0, width - 1);
                        float kernel_w = wy * kB3[kx + 2];

                        const size_t q_pix = static_cast<size_t>(qy) * static_cast<size_t>(width) + static_cast<size_t>(qx);
                        const size_t qi = q_pix * 3u;
                        Vec3 cq(ping[qi + 0], ping[qi + 1], ping[qi + 2]);

                        float w = kernel_w;
                        if (kx != 0 || ky != 0) {
                            float gw = guide_weight(x, y, qx, qy);
                            if (gw <= 1e-8f) continue;
                            float lum_q = luminance(cq);
                            float wl = std::exp(-std::fabs(lum_p - lum_q) / denom_l);
                            w *= gw * wl;
                        }

                        sum_rgb += cq * w;
                        sum_var += (w * w) * var_ping[q_pix];
                        sum_w += w;
                    }
                }

                if (sum_w > 1e-8f) {
                    float inv_w = 1.0f / sum_w;
                    pong[pi + 0] = sum_rgb.x * inv_w;
                    pong[pi + 1] = sum_rgb.y * inv_w;
                    pong[pi + 2] = sum_rgb.z * inv_w;
                    var_pong[p_pix] = sum_var * (inv_w * inv_w);
                } else {
                    pong[pi + 0] = ping[pi + 0];
                    pong[pi + 1] = ping[pi + 1];
                    pong[pi + 2] = ping[pi + 2];
                    var_pong[p_pix] = var_ping[p_pix];
                }
            }
        }

        ping.swap(pong);
        var_ping.swap(var_pong);
    }

    std::memcpy(out_rgb, ping.data(), npix * 3u * sizeof(float));
}

} /* namespace */

extern "C" int df_denoise_hdr_oidn_or_svgf(int width, int height,
                                           const float *noisy_hdr_rgb,
                                           const float *albedo_rgb,
                                           const float *world_norm_xyz,
                                           int prefer_oidn,
                                           float *out_denoised_rgb,
                                           int *out_used_oidn,
                                           df_diag_list_t *diags) {
    if (out_used_oidn) *out_used_oidn = 0;
    if (width <= 0 || height <= 0 || !noisy_hdr_rgb || !out_denoised_rgb) {
        df_diag_add(diags, 0, DF_SEV_ERROR, "LGT_DENOISE_INVALID_ARG", "", 0,
                    "df_denoise_hdr_oidn_or_svgf requires width > 0, height > 0, noisy_hdr_rgb, and out_denoised_rgb.");
        return 0;
    }

    const size_t npix = static_cast<size_t>(width) * static_cast<size_t>(height);
    std::vector<float> col_clean(npix * 3u);
    for (size_t i = 0; i < npix; ++i) {
        Vec3 c = sanitize_hdr(Vec3::from_arr(noisy_hdr_rgb + i * 3u));
        c.to_arr(col_clean.data() + i * 3u);
    }

    std::vector<float> alb_buf;
    std::vector<float> *alb_ptr = nullptr;
    if (albedo_rgb) {
        alb_buf.resize(npix * 3u);
        for (size_t i = 0; i < npix * 3u; ++i) {
            float v = albedo_rgb[i];
            alb_buf[i] = (std::isfinite(v) && v > 0.0f) ? (v < 1.0f ? v : 1.0f) : 0.0f;
        }
        alb_ptr = &alb_buf;
    }

    std::vector<float> nrm_buf;
    std::vector<float> *nrm_ptr = nullptr;
    if (world_norm_xyz) {
        nrm_buf.resize(npix * 3u);
        for (size_t i = 0; i < npix; ++i) {
            Vec3 n = Vec3::from_arr(world_norm_xyz + i * 3u);
            if (!std::isfinite(n.x) || !std::isfinite(n.y) || !std::isfinite(n.z)) {
                n = Vec3(0.0f, 0.0f, 0.0f);
            } else {
                float l2 = length_sq(n);
                if (l2 > 1e-8f) {
                    n = n * (1.0f / std::sqrt(l2));
                } else {
                    n = Vec3(0.0f, 0.0f, 0.0f);
                }
            }
            n.to_arr(nrm_buf.data() + i * 3u);
        }
        nrm_ptr = &nrm_buf;
    }

    if (prefer_oidn != 0) {
        if (run_oidn_filter(width, height, col_clean, alb_ptr, nrm_ptr, out_denoised_rgb)) {
            if (out_used_oidn) *out_used_oidn = 1;
            return 1;
        }
    }

    run_svgf_atrous_5level(width, height, col_clean, alb_ptr, nrm_ptr, out_denoised_rgb);
    return 1;
}
