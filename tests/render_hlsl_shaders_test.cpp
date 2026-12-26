/* render_hlsl_shaders_test.cpp -- Compiles all 96 (family x debug_mode x skinned)
 * DOOM 2016 .rp HLSL SM5 permutations via real D3DCompile (with zero warnings),
 * benchmarks the thread-safe bytecode cache (< 0.05 ms), and executes headless
 * D3D_DRIVER_TYPE_WARP D3D11 draw calls verifying lit GGX PBR, 4-bone GPU skinning,
 * skybox DeGamma, 20-sphere + 3-ellipsoid living wounds, flipbooks, and diagnostic views.
 */
#define WIN32_LEAN_AND_MEAN
#include <windows.h>
#include <d3d11.h>

#include <math.h>
#include <stddef.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#include "render/df_shaders.h"
#include "render/shaders/rp_hlsl_internal.h"

static int g_checks = 0;
static int g_failures = 0;

#define CHECK(cond, msg) do { \
    g_checks++; \
    if (!(cond)) { \
        fprintf(stderr, "FAIL [%s:%d]: %s\n", __FILE__, __LINE__, (msg)); \
        g_failures++; \
    } \
} while (0)

namespace {

struct SkinCBData {
    float joint_mats[256][16];
};

static void mat4_identity(float m[16])
{
    memset(m, 0, 16 * sizeof(float));
    m[0] = m[5] = m[10] = m[15] = 1.0f;
}

static void mat4_translation(float m[16], float tx, float ty, float tz)
{
    mat4_identity(m);
    m[3] = tx;
    m[7] = ty;
    m[11] = tz;
}

static int is_pure_ascii(const char *s)
{
    if (!s) return 0;
    for (const unsigned char *p = (const unsigned char *)s; *p; ++p) {
        unsigned char c = *p;
        if (c == '\t' || c == '\n' || c == '\r') continue;
        if (c < 0x20u || c > 0x7Eu) return 0;
    }
    return 1;
}

struct ThreadStressCtx {
    volatile LONG errors;
};

struct ParallelCompileCtx {
    volatile LONG next_idx;
    volatile LONG ascii_ok;
    volatile LONG warn_free;
    volatile LONG cached_ok;
    volatile LONG diag_errors;
    df_compiled_shader_t (*perms)[RP_DEBUG_MODE_COUNT][2];
};

static DWORD WINAPI parallel_compile_worker(LPVOID param)
{
    ParallelCompileCtx *pctx = (ParallelCompileCtx *)param;
    df_diag_list_t tdiags;
    df_diag_list_init(&tdiags);

    for (;;) {
        LONG idx = InterlockedIncrement(&pctx->next_idx) - 1;
        if (idx >= 96) break;
        int fam = (int)(idx / (RP_DEBUG_MODE_COUNT * 2));
        int rem = (int)(idx % (RP_DEBUG_MODE_COUNT * 2));
        int dbg = rem / 2;
        int sk  = rem % 2;

        char *hlsl = NULL;
        int built = df_shader_build_hlsl((df_prog_family_t)fam,
                                         (df_view_debug_mode_t)dbg,
                                         sk, &hlsl, &tdiags);
        if (built && hlsl && is_pure_ascii(hlsl) &&
            strstr(hlsl, "cbuffer FrameCB : register(b0)") != NULL &&
            strstr(hlsl, "cbuffer SurfaceCB : register(b1)") != NULL &&
            strstr(hlsl, "cbuffer SkinCB : register(b2)") != NULL &&
            strstr(hlsl, "TextureCube  tex_env_cube   : register(t5);") != NULL) {
            InterlockedIncrement(&pctx->ascii_ok);
        }

        df_compiled_shader_t strict_sh;
        if (hlsl && rp_hlsl_compile_raw_source("strict_check.hlsl", hlsl, 1, &strict_sh, &tdiags)) {
            InterlockedIncrement(&pctx->warn_free);
        }
        df_compiled_shader_free(&strict_sh);
        free(hlsl);

        df_compiled_shader_t &slot = pctx->perms[fam][dbg][sk];
        if (df_shader_compile_sm5((df_prog_family_t)fam,
                                  (df_view_debug_mode_t)dbg,
                                  sk, &slot, &tdiags) &&
            slot.vs_bytecode && slot.vs_len >= 4u &&
            memcmp(slot.vs_bytecode, "DXBC", 4) == 0 &&
            slot.ps_bytecode && slot.ps_len >= 4u &&
            memcmp(slot.ps_bytecode, "DXBC", 4) == 0 &&
            rp_hlsl_is_cached((df_prog_family_t)fam, (df_view_debug_mode_t)dbg, sk)) {
            InterlockedIncrement(&pctx->cached_ok);
        }
    }

    if (tdiags.error_count > 0) {
        InterlockedAdd(&pctx->diag_errors, (LONG)tdiags.error_count);
    }
    df_diag_list_free(&tdiags);
    return 0;
}

static DWORD WINAPI cache_stress_thread(LPVOID param)
{
    ThreadStressCtx *ctx = (ThreadStressCtx *)param;
    df_diag_list_t diags;
    df_diag_list_init(&diags);
    for (int pass = 0; pass < 3; ++pass) {
        for (int fam = 0; fam < (int)DF_PROG_FAMILY_COUNT; ++fam) {
            for (int dbg = 0; dbg < RP_DEBUG_MODE_COUNT; ++dbg) {
                for (int sk = 0; sk < 2; ++sk) {
                    df_compiled_shader_t sh;
                    if (!df_shader_compile_sm5((df_prog_family_t)fam,
                                               (df_view_debug_mode_t)dbg,
                                               sk, &sh, &diags) ||
                        !sh.vs_bytecode || sh.vs_len < 32 ||
                        !sh.ps_bytecode || sh.ps_len < 32) {
                        InterlockedIncrement(&ctx->errors);
                    }
                    df_compiled_shader_free(&sh);
                }
            }
        }
    }
    df_diag_list_free(&diags);
    return 0;
}

struct WarpTestHarness {
    static const int kW = 64;
    static const int kH = 64;

    ID3D11Device            *dev = NULL;
    ID3D11DeviceContext     *ctx = NULL;
    ID3D11Texture2D         *rt_tex = NULL;
    ID3D11RenderTargetView  *rtv = NULL;
    ID3D11Texture2D         *staging_tex = NULL;
    ID3D11Texture2D         *ds_tex = NULL;
    ID3D11DepthStencilView  *dsv = NULL;
    ID3D11RasterizerState   *rs_nocull = NULL;
    ID3D11SamplerState      *samp = NULL;
    ID3D11InputLayout       *input_layout = NULL;
    ID3D11Buffer            *cb_frame = NULL;
    ID3D11Buffer            *cb_surf = NULL;
    ID3D11Buffer            *cb_skin = NULL;
    ID3D11Buffer            *vb_quad = NULL;

    ID3D11ShaderResourceView *srv_white = NULL;
    ID3D11ShaderResourceView *srv_tan_skin = NULL;
    ID3D11ShaderResourceView *srv_flat_norm = NULL;
    ID3D11ShaderResourceView *srv_spec_04 = NULL;
    ID3D11ShaderResourceView *srv_smooth_65 = NULL;
    ID3D11ShaderResourceView *srv_black = NULL;
    ID3D11ShaderResourceView *srv_emissive_orange = NULL;
    ID3D11ShaderResourceView *srv_alpha_hazard = NULL;
    ID3D11ShaderResourceView *srv_flipbook_rg = NULL;
    ID3D11ShaderResourceView *srv_env_cube = NULL;

    ID3D11ShaderResourceView * create_tex2d_rgba(int w, int h, const uint8_t *rgba)
    {
        D3D11_TEXTURE2D_DESC td;
        memset(&td, 0, sizeof(td));
        td.Width = (UINT)w;
        td.Height = (UINT)h;
        td.MipLevels = 1;
        td.ArraySize = 1;
        td.Format = DXGI_FORMAT_R8G8B8A8_UNORM;
        td.SampleDesc.Count = 1;
        td.Usage = D3D11_USAGE_IMMUTABLE;
        td.BindFlags = D3D11_BIND_SHADER_RESOURCE;

        D3D11_SUBRESOURCE_DATA sd;
        memset(&sd, 0, sizeof(sd));
        sd.pSysMem = rgba;
        sd.SysMemPitch = (UINT)(w * 4);

        ID3D11Texture2D *tex = NULL;
        if (FAILED(dev->CreateTexture2D(&td, &sd, &tex)) || !tex) return NULL;
        ID3D11ShaderResourceView *srv = NULL;
        dev->CreateShaderResourceView(tex, NULL, &srv);
        tex->Release();
        return srv;
    }

    ID3D11ShaderResourceView * create_solid_tex2d(uint8_t r, uint8_t g, uint8_t b, uint8_t a)
    {
        uint8_t px[16];
        for (int i = 0; i < 4; ++i) {
            px[i * 4 + 0] = r;
            px[i * 4 + 1] = g;
            px[i * 4 + 2] = b;
            px[i * 4 + 3] = a;
        }
        return create_tex2d_rgba(2, 2, px);
    }

    ID3D11ShaderResourceView * create_env_cubemap(uint8_t r, uint8_t g, uint8_t b)
    {
        uint8_t face[4 * 4 * 4];
        for (int i = 0; i < 16; ++i) {
            face[i * 4 + 0] = r;
            face[i * 4 + 1] = g;
            face[i * 4 + 2] = b;
            face[i * 4 + 3] = 255;
        }
        D3D11_TEXTURE2D_DESC td;
        memset(&td, 0, sizeof(td));
        td.Width = 4;
        td.Height = 4;
        td.MipLevels = 1;
        td.ArraySize = 6;
        td.Format = DXGI_FORMAT_R8G8B8A8_UNORM;
        td.SampleDesc.Count = 1;
        td.Usage = D3D11_USAGE_IMMUTABLE;
        td.BindFlags = D3D11_BIND_SHADER_RESOURCE;
        td.MiscFlags = D3D11_RESOURCE_MISC_TEXTURECUBE;

        D3D11_SUBRESOURCE_DATA sds[6];
        for (int f = 0; f < 6; ++f) {
            memset(&sds[f], 0, sizeof(sds[f]));
            sds[f].pSysMem = face;
            sds[f].SysMemPitch = 4 * 4;
        }
        ID3D11Texture2D *cube = NULL;
        if (FAILED(dev->CreateTexture2D(&td, sds, &cube)) || !cube) return NULL;

        D3D11_SHADER_RESOURCE_VIEW_DESC srvd;
        memset(&srvd, 0, sizeof(srvd));
        srvd.Format = td.Format;
        srvd.ViewDimension = D3D11_SRV_DIMENSION_TEXTURECUBE;
        srvd.TextureCube.MipLevels = 1;
        srvd.TextureCube.MostDetailedMip = 0;

        ID3D11ShaderResourceView *srv = NULL;
        dev->CreateShaderResourceView(cube, &srvd, &srv);
        cube->Release();
        return srv;
    }

    int init(const df_compiled_shader_t &any_vs)
    {
        D3D_FEATURE_LEVEL fl_req = D3D_FEATURE_LEVEL_11_0;
        D3D_FEATURE_LEVEL fl_out = D3D_FEATURE_LEVEL_11_0;
        HRESULT hr = D3D11CreateDevice(NULL, D3D_DRIVER_TYPE_WARP, NULL, 0,
                                       &fl_req, 1, D3D11_SDK_VERSION,
                                       &dev, &fl_out, &ctx);
        if (FAILED(hr) || !dev || !ctx) return 0;

        D3D11_TEXTURE2D_DESC rtd;
        memset(&rtd, 0, sizeof(rtd));
        rtd.Width = kW;
        rtd.Height = kH;
        rtd.MipLevels = 1;
        rtd.ArraySize = 1;
        rtd.Format = DXGI_FORMAT_R8G8B8A8_UNORM;
        rtd.SampleDesc.Count = 1;
        rtd.Usage = D3D11_USAGE_DEFAULT;
        rtd.BindFlags = D3D11_BIND_RENDER_TARGET;
        if (FAILED(dev->CreateTexture2D(&rtd, NULL, &rt_tex))) return 0;
        if (FAILED(dev->CreateRenderTargetView(rt_tex, NULL, &rtv))) return 0;

        rtd.Usage = D3D11_USAGE_STAGING;
        rtd.BindFlags = 0;
        rtd.CPUAccessFlags = D3D11_CPU_ACCESS_READ;
        if (FAILED(dev->CreateTexture2D(&rtd, NULL, &staging_tex))) return 0;

        D3D11_TEXTURE2D_DESC dsd;
        memset(&dsd, 0, sizeof(dsd));
        dsd.Width = kW;
        dsd.Height = kH;
        dsd.MipLevels = 1;
        dsd.ArraySize = 1;
        dsd.Format = DXGI_FORMAT_D24_UNORM_S8_UINT;
        dsd.SampleDesc.Count = 1;
        dsd.Usage = D3D11_USAGE_DEFAULT;
        dsd.BindFlags = D3D11_BIND_DEPTH_STENCIL;
        if (FAILED(dev->CreateTexture2D(&dsd, NULL, &ds_tex))) return 0;
        if (FAILED(dev->CreateDepthStencilView(ds_tex, NULL, &dsv))) return 0;

        D3D11_RASTERIZER_DESC rsd;
        memset(&rsd, 0, sizeof(rsd));
        rsd.FillMode = D3D11_FILL_SOLID;
        rsd.CullMode = D3D11_CULL_NONE;
        rsd.FrontCounterClockwise = FALSE;
        rsd.DepthClipEnable = TRUE;
        if (FAILED(dev->CreateRasterizerState(&rsd, &rs_nocull))) return 0;

        D3D11_SAMPLER_DESC smd;
        memset(&smd, 0, sizeof(smd));
        smd.Filter = D3D11_FILTER_MIN_MAG_MIP_LINEAR;
        smd.AddressU = D3D11_TEXTURE_ADDRESS_WRAP;
        smd.AddressV = D3D11_TEXTURE_ADDRESS_WRAP;
        smd.AddressW = D3D11_TEXTURE_ADDRESS_WRAP;
        smd.MaxLOD = D3D11_FLOAT32_MAX;
        if (FAILED(dev->CreateSamplerState(&smd, &samp))) return 0;

        /* Exact 68-byte df_render_vertex_t input layout shared with p2-render-sheet */
        static const D3D11_INPUT_ELEMENT_DESC k_elems[8] = {
            { "POSITION",     0, DXGI_FORMAT_R32G32B32_FLOAT,    0,  0, D3D11_INPUT_PER_VERTEX_DATA, 0 },
            { "NORMAL",       0, DXGI_FORMAT_R32G32B32_FLOAT,    0, 12, D3D11_INPUT_PER_VERTEX_DATA, 0 },
            { "TANGENT",      0, DXGI_FORMAT_R32G32B32A32_FLOAT, 0, 24, D3D11_INPUT_PER_VERTEX_DATA, 0 },
            { "TEXCOORD",     0, DXGI_FORMAT_R32G32_FLOAT,       0, 40, D3D11_INPUT_PER_VERTEX_DATA, 0 },
            { "TEXCOORD",     1, DXGI_FORMAT_R32G32_FLOAT,       0, 48, D3D11_INPUT_PER_VERTEX_DATA, 0 },
            { "COLOR",        0, DXGI_FORMAT_R8G8B8A8_UNORM,     0, 56, D3D11_INPUT_PER_VERTEX_DATA, 0 },
            { "BLENDINDICES", 0, DXGI_FORMAT_R8G8B8A8_UINT,      0, 60, D3D11_INPUT_PER_VERTEX_DATA, 0 },
            { "BLENDWEIGHT",  0, DXGI_FORMAT_R8G8B8A8_UNORM,     0, 64, D3D11_INPUT_PER_VERTEX_DATA, 0 }
        };
        if (FAILED(dev->CreateInputLayout(k_elems, 8, any_vs.vs_bytecode, any_vs.vs_len, &input_layout))) {
            return 0;
        }

        auto make_cb = [&](UINT byte_width, ID3D11Buffer **out_buf) -> int {
            D3D11_BUFFER_DESC bd;
            memset(&bd, 0, sizeof(bd));
            bd.ByteWidth = byte_width;
            bd.Usage = D3D11_USAGE_DEFAULT;
            bd.BindFlags = D3D11_BIND_CONSTANT_BUFFER;
            return SUCCEEDED(dev->CreateBuffer(&bd, NULL, out_buf)) ? 1 : 0;
        };
        if (!make_cb((UINT)sizeof(df_hlsl_frame_cb_t), &cb_frame)) return 0;
        if (!make_cb((UINT)sizeof(df_hlsl_surface_cb_t), &cb_surf)) return 0;
        if (!make_cb((UINT)sizeof(SkinCBData), &cb_skin)) return 0;

        D3D11_BUFFER_DESC vbd;
        memset(&vbd, 0, sizeof(vbd));
        vbd.ByteWidth = (UINT)(6 * sizeof(df_render_vertex_t));
        vbd.Usage = D3D11_USAGE_DEFAULT;
        vbd.BindFlags = D3D11_BIND_VERTEX_BUFFER;
        if (FAILED(dev->CreateBuffer(&vbd, NULL, &vb_quad))) return 0;

        srv_white          = create_solid_tex2d(255, 255, 255, 255);
        srv_tan_skin       = create_solid_tex2d(210, 198, 190, 255);
        srv_flat_norm      = create_solid_tex2d(128, 128, 255, 255);
        srv_spec_04        = create_solid_tex2d(56, 56, 56, 255);
        srv_smooth_65      = create_solid_tex2d(166, 166, 166, 255);
        srv_black          = create_solid_tex2d(0, 0, 0, 255);
        srv_emissive_orange= create_solid_tex2d(255, 140, 30, 255);
        srv_env_cube       = create_env_cubemap(140, 155, 195);

        /* Left half zero-alpha hazard (a = 0), right half opaque (a = 255) */
        {
            uint8_t haz[8 * 8 * 4];
            for (int y = 0; y < 8; ++y) {
                for (int x = 0; x < 8; ++x) {
                    int idx = (y * 8 + x) * 4;
                    bool left_zero = (x < 4);
                    haz[idx + 0] = left_zero ? 0   : 220;
                    haz[idx + 1] = left_zero ? 0   : 200;
                    haz[idx + 2] = left_zero ? 0   : 180;
                    haz[idx + 3] = left_zero ? 0   : 255;
                }
            }
            srv_alpha_hazard = create_tex2d_rgba(8, 8, haz);
        }

        /* 2x1 flipbook: cell 0 (left) = pure red, cell 1 (right) = pure green */
        {
            uint8_t fb[8 * 4 * 4];
            for (int y = 0; y < 4; ++y) {
                for (int x = 0; x < 8; ++x) {
                    int idx = (y * 8 + x) * 4;
                    bool cell0 = (x < 4);
                    fb[idx + 0] = cell0 ? 255 : 10;
                    fb[idx + 1] = cell0 ? 10  : 255;
                    fb[idx + 2] = 10;
                    fb[idx + 3] = 255;
                }
            }
            srv_flipbook_rg = create_tex2d_rgba(8, 4, fb);
        }

        return (srv_white && srv_tan_skin && srv_flat_norm && srv_spec_04 &&
                srv_smooth_65 && srv_black && srv_emissive_orange &&
                srv_alpha_hazard && srv_flipbook_rg && srv_env_cube) ? 1 : 0;
    }

    void set_quad(float cx_offset, float z_val, int ccw_winding)
    {
        df_render_vertex_t q[4];
        memset(q, 0, sizeof(q));
        const float coords[4][4] = {
            { -1.0f + cx_offset, -1.0f, 0.0f, 1.0f },
            { -1.0f + cx_offset,  1.0f, 0.0f, 0.0f },
            {  1.0f + cx_offset,  1.0f, 1.0f, 0.0f },
            {  1.0f + cx_offset, -1.0f, 1.0f, 1.0f }
        };
        for (int i = 0; i < 4; ++i) {
            q[i].pos[0] = coords[i][0];
            q[i].pos[1] = coords[i][1];
            q[i].pos[2] = z_val;
            q[i].normal[0] = 0.0f;
            q[i].normal[1] = 0.0f;
            q[i].normal[2] = 1.0f;
            q[i].tangent[0] = 1.0f;
            q[i].tangent[1] = 0.0f;
            q[i].tangent[2] = 0.0f;
            q[i].tangent[3] = 1.0f;
            q[i].uv0[0] = coords[i][2];
            q[i].uv0[1] = coords[i][3];
            q[i].uv1[0] = coords[i][2] * 0.5f;
            q[i].uv1[1] = coords[i][3] * 0.5f;
            q[i].color[0] = 255;
            q[i].color[1] = 255;
            q[i].color[2] = 255;
            q[i].color[3] = 255;
            q[i].joints[0] = 3;
            q[i].joints[1] = 7;
            q[i].joints[2] = 0;
            q[i].joints[3] = 0;
            q[i].weights[0] = 128;
            q[i].weights[1] = 127;
            q[i].weights[2] = 0;
            q[i].weights[3] = 0;
        }
        /* D3D11 default FrontCounterClockwise=FALSE means clockwise screen-space is front-facing. */
        df_render_vertex_t tris[6];
        if (!ccw_winding) {
            /* Clockwise in NDC (+X right, +Y up): (0 -> 1 -> 2), (0 -> 2 -> 3) */
            tris[0] = q[0]; tris[1] = q[1]; tris[2] = q[2];
            tris[3] = q[0]; tris[4] = q[2]; tris[5] = q[3];
        } else {
            /* Counter-clockwise (back-facing when FrontCounterClockwise == FALSE) */
            tris[0] = q[0]; tris[1] = q[2]; tris[2] = q[1];
            tris[3] = q[0]; tris[4] = q[3]; tris[5] = q[2];
        }
        ctx->UpdateSubresource(vb_quad, 0, NULL, tris, 0, 0);
    }

    int draw_and_read(const df_compiled_shader_t &sh,
                      const df_hlsl_frame_cb_t &fcb,
                      const df_hlsl_surface_cb_t &scb,
                      const SkinCBData *skin,
                      ID3D11ShaderResourceView *t0_albedo,
                      ID3D11ShaderResourceView *t4_emissive,
                      uint8_t out_pixels[kW * kH * 4])
    {
        ID3D11VertexShader *vs = NULL;
        ID3D11PixelShader  *ps = NULL;
        if (FAILED(dev->CreateVertexShader(sh.vs_bytecode, sh.vs_len, NULL, &vs)) || !vs) return 0;
        if (FAILED(dev->CreatePixelShader(sh.ps_bytecode, sh.ps_len, NULL, &ps)) || !ps) {
            vs->Release();
            return 0;
        }

        const float clear_rgba[4] = { 0.0f, 0.0f, 0.0f, 0.0f };
        ctx->ClearRenderTargetView(rtv, clear_rgba);
        ctx->ClearDepthStencilView(dsv, D3D11_CLEAR_DEPTH | D3D11_CLEAR_STENCIL, 1.0f, 0);

        D3D11_VIEWPORT vp;
        vp.TopLeftX = 0.0f;
        vp.TopLeftY = 0.0f;
        vp.Width    = (float)kW;
        vp.Height   = (float)kH;
        vp.MinDepth = 0.0f;
        vp.MaxDepth = 1.0f;
        ctx->RSSetViewports(1, &vp);
        ctx->RSSetState(rs_nocull);
        ctx->OMSetRenderTargets(1, &rtv, dsv);

        ctx->UpdateSubresource(cb_frame, 0, NULL, &fcb, 0, 0);
        ctx->UpdateSubresource(cb_surf, 0, NULL, &scb, 0, 0);
        if (skin) {
            ctx->UpdateSubresource(cb_skin, 0, NULL, skin, 0, 0);
        }

        ID3D11Buffer *cbs[3] = { cb_frame, cb_surf, cb_skin };
        ctx->VSSetConstantBuffers(0, 3, cbs);
        ctx->PSSetConstantBuffers(0, 3, cbs);

        ID3D11ShaderResourceView *srvs[6] = {
            t0_albedo ? t0_albedo : srv_tan_skin,
            srv_flat_norm,
            srv_spec_04,
            srv_smooth_65,
            t4_emissive ? t4_emissive : srv_black,
            srv_env_cube
        };
        ctx->PSSetShaderResources(0, 6, srvs);
        ctx->PSSetSamplers(0, 1, &samp);

        UINT stride = (UINT)sizeof(df_render_vertex_t);
        UINT offset = 0;
        ctx->IASetInputLayout(input_layout);
        ctx->IASetPrimitiveTopology(D3D11_PRIMITIVE_TOPOLOGY_TRIANGLELIST);
        ctx->IASetVertexBuffers(0, 1, &vb_quad, &stride, &offset);

        ctx->VSSetShader(vs, NULL, 0);
        ctx->PSSetShader(ps, NULL, 0);
        ctx->Draw(6, 0);

        ctx->CopyResource(staging_tex, rt_tex);
        D3D11_MAPPED_SUBRESOURCE mapped;
        memset(&mapped, 0, sizeof(mapped));
        int ok = 0;
        if (SUCCEEDED(ctx->Map(staging_tex, 0, D3D11_MAP_READ, 0, &mapped))) {
            for (int y = 0; y < kH; ++y) {
                const uint8_t *row = (const uint8_t *)mapped.pData + (size_t)y * mapped.RowPitch;
                memcpy(out_pixels + (size_t)y * (size_t)kW * 4u, row, (size_t)kW * 4u);
            }
            ctx->Unmap(staging_tex, 0);
            ok = 1;
        }

        ps->Release();
        vs->Release();
        return ok;
    }

    static const uint8_t * pixel_at(const uint8_t *buf, int x, int y)
    {
        return buf + ((size_t)y * (size_t)kW + (size_t)x) * 4u;
    }

    void shutdown()
    {
        auto rel = [](IUnknown *p) { if (p) p->Release(); };
        rel(srv_env_cube);
        rel(srv_flipbook_rg);
        rel(srv_alpha_hazard);
        rel(srv_emissive_orange);
        rel(srv_black);
        rel(srv_smooth_65);
        rel(srv_spec_04);
        rel(srv_flat_norm);
        rel(srv_tan_skin);
        rel(srv_white);
        rel(vb_quad);
        rel(cb_skin);
        rel(cb_surf);
        rel(cb_frame);
        rel(input_layout);
        rel(samp);
        rel(rs_nocull);
        rel(dsv);
        rel(ds_tex);
        rel(staging_tex);
        rel(rtv);
        rel(rt_tex);
        rel(ctx);
        rel(dev);
    }
};

static void init_default_cbs(df_hlsl_frame_cb_t *fcb, df_hlsl_surface_cb_t *scb)
{
    memset(fcb, 0, sizeof(*fcb));
    mat4_identity(fcb->view_proj);
    mat4_identity(fcb->view_mat);
    mat4_identity(fcb->inv_view_proj);
    fcb->camera_pos_time[0] = 0.0f;
    fcb->camera_pos_time[1] = 0.0f;
    fcb->camera_pos_time[2] = 4.0f;
    fcb->camera_pos_time[3] = 0.25f;
    fcb->sun_dir_intensity[0] = 0.25f;
    fcb->sun_dir_intensity[1] = 0.20f;
    fcb->sun_dir_intensity[2] = 0.947f;
    fcb->sun_dir_intensity[3] = 2.4f;
    fcb->sun_color_ambient[0] = 1.0f;
    fcb->sun_color_ambient[1] = 0.96f;
    fcb->sun_color_ambient[2] = 0.90f;
    fcb->sun_color_ambient[3] = 0.45f;
    fcb->debug_params[0] = 0.0f;
    fcb->debug_params[1] = 1.0f;
    fcb->debug_params[2] = 0.0f;
    fcb->debug_params[3] = 0.0f;

    memset(scb, 0, sizeof(*scb));
    mat4_identity(scb->model_mat);
    scb->base_color_tint[0] = 1.0f;
    scb->base_color_tint[1] = 1.0f;
    scb->base_color_tint[2] = 1.0f;
    scb->base_color_tint[3] = 1.0f;
    scb->emissive_color2[0] = 1.0f;
    scb->emissive_color2[1] = 1.0f;
    scb->emissive_color2[2] = 1.0f;
    scb->emissive_color2[3] = 1.0f;
    scb->pbr_params[0] = 1.0f; /* smoothness_scale */
    scb->pbr_params[1] = 1.0f; /* spec_scale */
    scb->pbr_params[2] = 0.5f; /* alphatest_ref */
    scb->pbr_params[3] = 0.0f; /* alpha_mode = opaque */
    scb->surface_flags[0] = 0.0f;
    scb->surface_flags[1] = 0.0f;
    scb->surface_flags[2] = 1.0f;
    scb->surface_flags[3] = 0.0f;
    scb->flipbook_refract[0] = 1.0f;
    scb->flipbook_refract[1] = 1.0f;
    scb->flipbook_refract[2] = 0.0f;
    scb->flipbook_refract[3] = 1.5f;
    /* Initialize all 20 wound spheres to DOOM 2016's idGoreComponent inactive sentinel (0, -999, 0, 1) */
    for (int i = 0; i < 20; ++i) {
        scb->wound_spheres[i][0] = 0.0f;
        scb->wound_spheres[i][1] = -999.0f;
        scb->wound_spheres[i][2] = 0.0f;
        scb->wound_spheres[i][3] = 1.0f;
    }
}

} /* namespace */

int main(void)
{
    /* 1. Exact C/HLSL ABI struct sizes and offsets */
    CHECK(sizeof(df_render_vertex_t) == 68u, "df_render_vertex_t is 68 bytes");
    CHECK(offsetof(df_render_vertex_t, pos) == 0u, "pos at offset 0");
    CHECK(offsetof(df_render_vertex_t, normal) == 12u, "normal at offset 12");
    CHECK(offsetof(df_render_vertex_t, tangent) == 24u, "tangent at offset 24");
    CHECK(offsetof(df_render_vertex_t, uv0) == 40u, "uv0 at offset 40");
    CHECK(offsetof(df_render_vertex_t, uv1) == 48u, "uv1 at offset 48");
    CHECK(offsetof(df_render_vertex_t, color) == 56u, "color at offset 56");
    CHECK(offsetof(df_render_vertex_t, joints) == 60u, "joints at offset 60");
    CHECK(offsetof(df_render_vertex_t, weights) == 64u, "weights at offset 64");
    CHECK(sizeof(df_hlsl_frame_cb_t) == 256u, "df_hlsl_frame_cb_t is 256 bytes (16-byte aligned)");
    CHECK(sizeof(df_hlsl_surface_cb_t) == 512u, "df_hlsl_surface_cb_t is 512 bytes (16-byte aligned)");

    /* 2. Family names & negative/error-reporting tests */
    CHECK(strcmp(df_shader_family_name(DF_PROG_LAYERED), "layered") == 0, "layered family name");
    CHECK(strcmp(df_shader_family_name(DF_PROG_SKYBOX_DEGAMMA), "skybox_degamma") == 0, "skybox_degamma family name");
    CHECK(strcmp(df_shader_family_name((df_prog_family_t)99), "unknown") == 0, "out-of-range family name");

    {
        df_diag_list_t err_diags;
        df_diag_list_init(&err_diags);
        char *bad_src = NULL;
        CHECK(df_shader_build_hlsl((df_prog_family_t)-1, DF_VIEW_LIT_PBR, 0, &bad_src, &err_diags) == 0,
              "reject negative family");
        CHECK(df_shader_build_hlsl(DF_PROG_LAYERED, (df_view_debug_mode_t)99, 0, &bad_src, &err_diags) == 0,
              "reject invalid debug mode");
        df_compiled_shader_t bad_sh;
        CHECK(rp_hlsl_compile_raw_source("broken_test.hlsl",
                                         "float4 VSMain() : SV_POSITION { syntax_error_here }\n",
                                         0, &bad_sh, &err_diags) == 0,
              "malformed HLSL fails cleanly");
        CHECK(err_diags.error_count == 3u, "three structured error diagnostics recorded");
        int saw_compile_code = 0;
        for (size_t i = 0; i < err_diags.count; ++i) {
            if (strcmp(err_diags.items[i].code, "DF_HLSL_COMPILE_ERROR") == 0 &&
                is_pure_ascii(err_diags.items[i].message)) {
                saw_compile_code = 1;
            }
        }
        CHECK(saw_compile_code == 1, "DF_HLSL_COMPILE_ERROR reported with pure-ASCII diagnostic text");
        df_diag_list_free(&err_diags);
    }

    /* 3. Generate and D3DCompile all 96 (8 x 6 x 2) permutations with WARNINGS_ARE_ERRORS */
    df_diag_list_t diags;
    df_diag_list_init(&diags);

    df_compiled_shader_t all_perms[DF_PROG_FAMILY_COUNT][RP_DEBUG_MODE_COUNT][2];
    memset(all_perms, 0, sizeof(all_perms));

    SYSTEM_INFO sys_info;
    GetSystemInfo(&sys_info);
    int num_workers = (int)sys_info.dwNumberOfProcessors;
    if (num_workers < 2) num_workers = 2;
    if (num_workers > 16) num_workers = 16;

    ParallelCompileCtx pctx;
    memset(&pctx, 0, sizeof(pctx));
    pctx.perms = all_perms;

    HANDLE compile_threads[16];
    for (int ti = 0; ti < num_workers; ++ti) {
        compile_threads[ti] = CreateThread(NULL, 0, parallel_compile_worker, &pctx, 0, NULL);
    }
    WaitForMultipleObjects((DWORD)num_workers, compile_threads, TRUE, INFINITE);
    for (int ti = 0; ti < num_workers; ++ti) {
        if (compile_threads[ti]) CloseHandle(compile_threads[ti]);
    }

    CHECK(pctx.ascii_ok == 96, "all 96 HLSL SM5 sources are pure 7-bit ASCII with exact register contract");
    CHECK(pctx.warn_free == 96, "all 96 permutations compiled with 0 FXC warnings (WARNINGS_ARE_ERRORS)");
    CHECK(pctx.cached_ok == 96, "all 96 permutations compiled to DXBC and populated cache concurrently");
    CHECK(pctx.diag_errors == 0, "zero errors during parallel 96-permutation compilation");

    /* 4. Benchmark cached lookup speed (< 0.05 ms per lookup) + 4-thread concurrency */
    {
        LARGE_INTEGER freq, t0, t1;
        QueryPerformanceFrequency(&freq);
        QueryPerformanceCounter(&t0);
        const int kPasses = 10;
        int total_lookups = 0;
        for (int p = 0; p < kPasses; ++p) {
            for (int fam = 0; fam < (int)DF_PROG_FAMILY_COUNT; ++fam) {
                for (int dbg = 0; dbg < RP_DEBUG_MODE_COUNT; ++dbg) {
                    for (int sk = 0; sk < 2; ++sk) {
                        df_compiled_shader_t cached;
                        if (df_shader_compile_sm5((df_prog_family_t)fam,
                                                  (df_view_debug_mode_t)dbg,
                                                  sk, &cached, &diags)) {
                            total_lookups++;
                        }
                        df_compiled_shader_free(&cached);
                    }
                }
            }
        }
        QueryPerformanceCounter(&t1);
        double total_ms = (double)(t1.QuadPart - t0.QuadPart) * 1000.0 / (double)freq.QuadPart;
        double avg_ms = total_ms / (double)total_lookups;
        printf("  [bench] %d cached SM5 lookups in %.3f ms (avg %.5f ms/lookup)\n",
               total_lookups, total_ms, avg_ms);
        CHECK(total_lookups == 96 * kPasses, "all 960 cached lookups succeeded");
        CHECK(avg_ms < 0.05, "cached df_shader_compile_sm5 lookup < 0.05 ms");

        ThreadStressCtx tctx = { 0 };
        HANDLE threads[4] = { NULL, NULL, NULL, NULL };
        for (int ti = 0; ti < 4; ++ti) {
            threads[ti] = CreateThread(NULL, 0, cache_stress_thread, &tctx, 0, NULL);
        }
        WaitForMultipleObjects(4, threads, TRUE, INFINITE);
        for (int ti = 0; ti < 4; ++ti) {
            if (threads[ti]) CloseHandle(threads[ti]);
        }
        CHECK(tctx.errors == 0, "4-thread concurrent SM5 cache stress test had 0 errors");
    }

    /* 5. Real Headless D3D_DRIVER_TYPE_WARP D3D11 Draw & Pixel Verification */
    WarpTestHarness warp;
    CHECK(warp.init(all_perms[DF_PROG_LAYERED][DF_VIEW_LIT_PBR][0]) == 1,
          "initialized headless D3D_DRIVER_TYPE_WARP D3D11 device + 68-byte input layout");

    if (warp.dev && warp.ctx) {
        /* 5a. Instantiate D3D11 VS + PS objects on WARP across all 96 permutations */
        int d3d_created_count = 0;
        for (int fam = 0; fam < (int)DF_PROG_FAMILY_COUNT; ++fam) {
            for (int dbg = 0; dbg < RP_DEBUG_MODE_COUNT; ++dbg) {
                for (int sk = 0; sk < 2; ++sk) {
                    const df_compiled_shader_t &sh = all_perms[fam][dbg][sk];
                    ID3D11VertexShader *vs = NULL;
                    ID3D11PixelShader  *ps = NULL;
                    if (SUCCEEDED(warp.dev->CreateVertexShader(sh.vs_bytecode, sh.vs_len, NULL, &vs)) &&
                        SUCCEEDED(warp.dev->CreatePixelShader(sh.ps_bytecode, sh.ps_len, NULL, &ps))) {
                        d3d_created_count++;
                    }
                    if (vs) vs->Release();
                    if (ps) ps->Release();
                }
            }
        }
        CHECK(d3d_created_count == 96, "WARP D3D11 device created VS+PS for all 96 permutations");

        uint8_t pixels_a[WarpTestHarness::kW * WarpTestHarness::kH * 4];
        uint8_t pixels_b[WarpTestHarness::kW * WarpTestHarness::kH * 4];
        df_hlsl_frame_cb_t fcb;
        df_hlsl_surface_cb_t scb;

        /* 5b. Lit GGX PBR + row-major translation ABI check (model_mat tx=+5, view_mat tx=-5 -> centered!) */
        init_default_cbs(&fcb, &scb);
        mat4_translation(scb.model_mat, 5.0f, 0.0f, 0.0f);
        mat4_translation(fcb.view_proj, -5.0f, 0.0f, 0.0f);
        warp.set_quad(0.0f, 0.5f, 0);
        CHECK(warp.draw_and_read(all_perms[DF_PROG_LAYERED][DF_VIEW_LIT_PBR][0],
                                 fcb, scb, NULL, warp.srv_tan_skin, warp.srv_black, pixels_a) == 1,
              "WARP draw DF_PROG_LAYERED lit PBR");
        const uint8_t *lit_px = WarpTestHarness::pixel_at(pixels_a, 32, 32);
        CHECK(lit_px[0] > 80 && lit_px[1] > 70 && lit_px[2] > 65 && lit_px[3] == 255,
              "DF_PROG_LAYERED lit PBR center pixel is non-black physically lit sRGB (row-major mul verified)");

        /* Boost emissive_color2 and verify pixel brightens */
        scb.emissive_color2[0] = 2.0f;
        scb.emissive_color2[1] = 1.0f;
        scb.emissive_color2[2] = 0.2f;
        scb.emissive_color2[3] = 3.0f;
        CHECK(warp.draw_and_read(all_perms[DF_PROG_LAYERED][DF_VIEW_LIT_PBR][0],
                                 fcb, scb, NULL, warp.srv_tan_skin, warp.srv_emissive_orange, pixels_b) == 1,
              "WARP draw DF_PROG_LAYERED with HDR emissive_color2");
        const uint8_t *em_lit_px = WarpTestHarness::pixel_at(pixels_b, 32, 32);
        CHECK(em_lit_px[0] > lit_px[0] + 15, "HDR emissive_color2 boosts lit red channel");

        /* 5c. GPU 4-Bone Skeletal Skinning (quad at x = -10 moved to x = 0 via joints 3 and 7 in SkinCB) */
        init_default_cbs(&fcb, &scb);
        SkinCBData skin_cb;
        memset(&skin_cb, 0, sizeof(skin_cb));
        for (int j = 0; j < 256; ++j) mat4_identity(skin_cb.joint_mats[j]);
        mat4_translation(skin_cb.joint_mats[3], 10.0f, 0.0f, 0.0f);
        mat4_translation(skin_cb.joint_mats[7], 10.0f, 0.0f, 0.0f);
        warp.set_quad(-10.0f, 0.5f, 0);
        /* Unskinned draw of offscreen x=-10 quad must leave center pixel clear (0,0,0,0) */
        CHECK(warp.draw_and_read(all_perms[DF_PROG_LAYERED][DF_VIEW_LIT_PBR][0],
                                 fcb, scb, &skin_cb, warp.srv_tan_skin, warp.srv_black, pixels_a) == 1,
              "WARP draw offscreen unskinned quad");
        CHECK(WarpTestHarness::pixel_at(pixels_a, 32, 32)[3] == 0,
              "offscreen quad stays offscreen when skinned=0");
        /* Skinned draw brings x=-10 quad into viewport center via 2-bone blend! */
        CHECK(warp.draw_and_read(all_perms[DF_PROG_LAYERED][DF_VIEW_LIT_PBR][1],
                                 fcb, scb, &skin_cb, warp.srv_tan_skin, warp.srv_black, pixels_b) == 1,
              "WARP draw 4-bone GPU skinned quad");
        const uint8_t *skin_px = WarpTestHarness::pixel_at(pixels_b, 32, 32);
        CHECK(skin_px[0] > 80 && skin_px[3] == 255,
              "4-bone GPU skinning transforms offscreen mesh into viewport center");

        /* 5d. Skybox DeGamma (surface_flags.w = 0 vs 1 pow(c, 2.2) parity) */
        init_default_cbs(&fcb, &scb);
        fcb.camera_pos_time[0] = 0.0f;
        fcb.camera_pos_time[1] = 0.0f;
        fcb.camera_pos_time[2] = 0.0f;
        warp.set_quad(0.0f, 1.0f, 0);
        scb.surface_flags[3] = 0.0f; /* DeGamma OFF */
        CHECK(warp.draw_and_read(all_perms[DF_PROG_SKYBOX_DEGAMMA][DF_VIEW_LIT_PBR][0],
                                 fcb, scb, NULL, warp.srv_white, warp.srv_black, pixels_a) == 1,
              "WARP draw skybox without DeGamma");
        scb.surface_flags[3] = 1.0f; /* DeGamma ON (pow 2.2) */
        CHECK(warp.draw_and_read(all_perms[DF_PROG_SKYBOX_DEGAMMA][DF_VIEW_LIT_PBR][0],
                                 fcb, scb, NULL, warp.srv_white, warp.srv_black, pixels_b) == 1,
              "WARP draw skybox with DeGamma");
        const uint8_t *sky_raw = WarpTestHarness::pixel_at(pixels_a, 32, 32);
        const uint8_t *sky_deg = WarpTestHarness::pixel_at(pixels_b, 32, 32);
        /* Mid-tone channel R=140/255=0.549 drops via pow(0.549, 2.2)=0.268 -> sRGB ~210 vs ~158 */
        CHECK(sky_raw[0] > 180 && sky_deg[0] > 120 && sky_deg[0] + 35 < sky_raw[0] &&
              sky_deg[1] + 25 < sky_raw[1] && sky_deg[2] < sky_raw[2],
              "DF_PROG_SKYBOX_DEGAMMA samples cubemap at infinity depth and applies pow(c, 2.2) DeGamma");

        /* 5e. 20-Sphere wound3PosA..T + 3-Ellipsoid Living-Wound Gore Shading */
        init_default_cbs(&fcb, &scb);
        warp.set_quad(0.0f, 0.0f, 0);
        fcb.debug_params[2] = 1.0f; /* show_wounds = 1 */
        /* Activate sphere slot 14 (wound3PosO) at center (0, 0, 0) with radius 0.45 */
        scb.wound_spheres[14][0] = 0.0f;
        scb.wound_spheres[14][1] = 0.0f;
        scb.wound_spheres[14][2] = 0.0f;
        scb.wound_spheres[14][3] = 0.45f;
        CHECK(warp.draw_and_read(all_perms[DF_PROG_LAYERED][DF_VIEW_LIT_PBR][0],
                                 fcb, scb, NULL, warp.srv_tan_skin, warp.srv_black, pixels_a) == 1,
              "WARP draw 20-sphere living wound");
        const uint8_t *wound_center = WarpTestHarness::pixel_at(pixels_a, 32, 32);
        const uint8_t *wound_corner = WarpTestHarness::pixel_at(pixels_a, 4, 4);
        CHECK(wound_center[0] > 45 && wound_center[0] > (int)wound_center[1] * 2 &&
              wound_center[0] > (int)wound_center[2] * 2,
              "20-sphere living wound shades center cavity/rim in crimson gore");
        CHECK(abs((int)wound_corner[0] - (int)wound_corner[1]) < 25 && wound_corner[1] > 70,
              "pixels outside wound sphere radius remain clean neutral skin (inactive -999 spheres ignored)");

        /* Also test ellipsoid slot 1 when all 20 spheres are inactive (-999) */
        scb.wound_spheres[14][1] = -999.0f;
        scb.wound_ellipsoids[1][0] = 3.0f;
        scb.wound_ellipsoids[1][1] = 3.0f;
        scb.wound_ellipsoids[1][2] = 3.0f;
        scb.wound_ellipsoids[1][3] = 1.0f;
        CHECK(warp.draw_and_read(all_perms[DF_PROG_LAYERED][DF_VIEW_LIT_PBR][0],
                                 fcb, scb, NULL, warp.srv_tan_skin, warp.srv_black, pixels_b) == 1,
              "WARP draw 3-ellipsoid living wound");
        const uint8_t *ellip_center = WarpTestHarness::pixel_at(pixels_b, 32, 32);
        CHECK(ellip_center[0] > (int)ellip_center[1] * 2 && ellip_center[0] > (int)ellip_center[2] * 2,
              "3-ellipsoid living wound shades center in crimson gore");

        /* 5f. Remaining Program Families (PARTICLE flipbook, HAIR, RIBBON, MODELFRAMES, SOFTSURFACE, REFRACTION) */
        init_default_cbs(&fcb, &scb);
        warp.set_quad(0.0f, 0.5f, 0);
        scb.pbr_params[3] = 2.0f; /* alpha blend */
        scb.flipbook_refract[0] = 2.0f; /* 2 cols */
        scb.flipbook_refract[1] = 1.0f; /* 1 row */
        scb.flipbook_refract[2] = 0.0f; /* frame 0 = red */
        CHECK(warp.draw_and_read(all_perms[DF_PROG_PARTICLE][DF_VIEW_LIT_PBR][0],
                                 fcb, scb, NULL, warp.srv_flipbook_rg, warp.srv_black, pixels_a) == 1,
              "WARP draw DF_PROG_PARTICLE flipbook frame 0");
        scb.flipbook_refract[2] = 1.0f; /* frame 1 = green */
        CHECK(warp.draw_and_read(all_perms[DF_PROG_PARTICLE][DF_VIEW_LIT_PBR][0],
                                 fcb, scb, NULL, warp.srv_flipbook_rg, warp.srv_black, pixels_b) == 1,
              "WARP draw DF_PROG_PARTICLE flipbook frame 1");
        const uint8_t *fb0 = WarpTestHarness::pixel_at(pixels_a, 32, 32);
        const uint8_t *fb1 = WarpTestHarness::pixel_at(pixels_b, 32, 32);
        CHECK(fb0[0] > 180 && fb0[1] < 80 && fb1[1] > 180 && fb1[0] < 80,
              "DF_PROG_PARTICLE flipbook sub-frame UV selects red cell 0 vs green cell 1");

        init_default_cbs(&fcb, &scb);
        CHECK(warp.draw_and_read(all_perms[DF_PROG_HAIR][DF_VIEW_LIT_PBR][0],
                                 fcb, scb, NULL, warp.srv_tan_skin, warp.srv_black, pixels_a) == 1 &&
              WarpTestHarness::pixel_at(pixels_a, 32, 32)[0] > 70,
              "DF_PROG_HAIR Kajiya-Kay dual-lobe hair renders lit output");

        scb.pbr_params[3] = 2.0f;
        CHECK(warp.draw_and_read(all_perms[DF_PROG_RIBBON][DF_VIEW_LIT_PBR][0],
                                 fcb, scb, NULL, warp.srv_emissive_orange, warp.srv_emissive_orange, pixels_a) == 1,
              "WARP draw DF_PROG_RIBBON");
        const uint8_t *rib_mid  = WarpTestHarness::pixel_at(pixels_a, 32, 32);
        const uint8_t *rib_edge = WarpTestHarness::pixel_at(pixels_a, 32, 0);
        CHECK(rib_mid[0] > 150 && rib_mid[3] > rib_edge[3] + 40,
              "DF_PROG_RIBBON renders bright beam core with lateral V-edge alpha falloff");

        init_default_cbs(&fcb, &scb);
        CHECK(warp.draw_and_read(all_perms[DF_PROG_MODELFRAMES][DF_VIEW_LIT_PBR][0],
                                 fcb, scb, NULL, warp.srv_tan_skin, warp.srv_emissive_orange, pixels_a) == 1 &&
              WarpTestHarness::pixel_at(pixels_a, 32, 32)[0] > 120,
              "DF_PROG_MODELFRAMES renders animated frame + pulsed emissive output");

        /* Softsurface: grazed/back-lit sun still produces warm subsurface wrap illumination */
        init_default_cbs(&fcb, &scb);
        fcb.sun_dir_intensity[0] = 0.0f;
        fcb.sun_dir_intensity[1] = 0.0f;
        fcb.sun_dir_intensity[2] = -0.15f; /* slightly behind surface: NdotL = -0.15, wrap = (+0.30/1.45) > 0 */
        fcb.sun_color_ambient[3] = 0.05f;
        CHECK(warp.draw_and_read(all_perms[DF_PROG_SOFTSURFACE][DF_VIEW_LIT_PBR][0],
                                 fcb, scb, NULL, warp.srv_tan_skin, warp.srv_black, pixels_a) == 1 &&
              warp.draw_and_read(all_perms[DF_PROG_LAYERED][DF_VIEW_LIT_PBR][0],
                                 fcb, scb, NULL, warp.srv_tan_skin, warp.srv_black, pixels_b) == 1,
              "WARP draw DF_PROG_SOFTSURFACE vs DF_PROG_LAYERED under back-grazing light");
        CHECK(WarpTestHarness::pixel_at(pixels_a, 32, 32)[0] >
              WarpTestHarness::pixel_at(pixels_b, 32, 32)[0] + 20,
              "DF_PROG_SOFTSURFACE wrap diffuse + warm SSS illuminates past NdotL <= 0 terminator");

        init_default_cbs(&fcb, &scb);
        scb.flipbook_refract[3] = 1.52f;
        CHECK(warp.draw_and_read(all_perms[DF_PROG_REFRACTION][DF_VIEW_LIT_PBR][0],
                                 fcb, scb, NULL, warp.srv_white, warp.srv_black, pixels_a) == 1 &&
              WarpTestHarness::pixel_at(pixels_a, 32, 32)[2] > 100,
              "DF_PROG_REFRACTION samples IOR-refracted environment cubemap + Fresnel blend");

        /* 5g. All Diagnostic Passes (ALPHA_BACKFACE_HAZARD magenta/cyan/amber, EMISSIVE_HDR, BCM8, AAS2, UV) */
        init_default_cbs(&fcb, &scb);
        warp.set_quad(0.0f, 0.5f, 0); /* front-facing */
        scb.pbr_params[3] = 0.0f;     /* opaque pass */
        CHECK(warp.draw_and_read(all_perms[DF_PROG_LAYERED][DF_VIEW_ALPHA_BACKFACE_HAZARD][0],
                                 fcb, scb, NULL, warp.srv_alpha_hazard, warp.srv_black, pixels_a) == 1,
              "WARP draw DF_VIEW_ALPHA_BACKFACE_HAZARD opaque pass");
        const uint8_t *haz_left  = WarpTestHarness::pixel_at(pixels_a, 8, 32);
        const uint8_t *haz_right = WarpTestHarness::pixel_at(pixels_a, 56, 32);
        CHECK(haz_left[0] == 255 && haz_left[1] == 0 && haz_left[2] == 255 && haz_left[3] == 255,
              "DF_VIEW_ALPHA_BACKFACE_HAZARD flags zero-alpha opaque card in bright magenta (255, 0, 255, 255)");
        CHECK(abs((int)haz_right[0] - (int)haz_right[1]) < 20 && haz_right[1] > 40,
              "DF_VIEW_ALPHA_BACKFACE_HAZARD renders opaque front-face region in neutral grey");

        /* Cutout pass -> low-alpha region renders bright cyan (0, 255, 255, 255) */
        scb.pbr_params[3] = 1.0f;
        CHECK(warp.draw_and_read(all_perms[DF_PROG_LAYERED][DF_VIEW_ALPHA_BACKFACE_HAZARD][0],
                                 fcb, scb, NULL, warp.srv_alpha_hazard, warp.srv_black, pixels_a) == 1,
              "WARP draw DF_VIEW_ALPHA_BACKFACE_HAZARD cutout pass");
        const uint8_t *cut_left = WarpTestHarness::pixel_at(pixels_a, 8, 32);
        CHECK(cut_left[0] == 0 && cut_left[1] == 255 && cut_left[2] == 255 && cut_left[3] == 255,
              "DF_VIEW_ALPHA_BACKFACE_HAZARD visualizes cutout alpha border in cyan (0, 255, 255, 255)");

        /* Unflagged backface (!is_front_face && surface_flags.x == 0) -> amber stripe */
        scb.pbr_params[3] = 0.0f;
        scb.surface_flags[0] = 0.0f; /* single-sided */
        warp.set_quad(0.0f, 0.5f, 1); /* back-facing winding */
        CHECK(warp.draw_and_read(all_perms[DF_PROG_LAYERED][DF_VIEW_ALPHA_BACKFACE_HAZARD][0],
                                 fcb, scb, NULL, warp.srv_tan_skin, warp.srv_black, pixels_a) == 1,
              "WARP draw DF_VIEW_ALPHA_BACKFACE_HAZARD unflagged backface");
        const uint8_t *bf_px = WarpTestHarness::pixel_at(pixels_a, 32, 32);
        CHECK(bf_px[0] > 100 && bf_px[1] > 50 && bf_px[2] == 0,
              "DF_VIEW_ALPHA_BACKFACE_HAZARD highlights unflagged backface in amber stripe");

        /* Flagged twosided backface (!is_front_face && surface_flags.x == 1) -> no amber hazard + SV_IsFrontFace normal flip */
        scb.surface_flags[0] = 1.0f; /* twosided */
        CHECK(warp.draw_and_read(all_perms[DF_PROG_LAYERED][DF_VIEW_ALPHA_BACKFACE_HAZARD][0],
                                 fcb, scb, NULL, warp.srv_tan_skin, warp.srv_black, pixels_b) == 1,
              "WARP draw DF_VIEW_ALPHA_BACKFACE_HAZARD flagged twosided backface");
        const uint8_t *bf_twosided = WarpTestHarness::pixel_at(pixels_b, 32, 32);
        CHECK(bf_twosided[2] > 35 && abs((int)bf_twosided[0] - (int)bf_twosided[1]) < 20,
              "twosided flag suppresses backface hazard stripe and flips normal via SV_IsFrontFace");

        /* Alpha cutout clip(alpha - pbr_params.z) when pbr_params.w == 1 in DF_VIEW_LIT_PBR */
        init_default_cbs(&fcb, &scb);
        warp.set_quad(0.0f, 0.5f, 0);
        scb.pbr_params[2] = 0.5f; /* alphatest_ref */
        scb.pbr_params[3] = 1.0f; /* cutout */
        CHECK(warp.draw_and_read(all_perms[DF_PROG_LAYERED][DF_VIEW_LIT_PBR][0],
                                 fcb, scb, NULL, warp.srv_alpha_hazard, warp.srv_black, pixels_a) == 1,
              "WARP draw DF_PROG_LAYERED alpha cutout");
        CHECK(WarpTestHarness::pixel_at(pixels_a, 8, 32)[3] == 0 &&
              WarpTestHarness::pixel_at(pixels_a, 56, 32)[3] == 255,
              "DF_PROG_LAYERED cutout pass discards alpha < alphatest_ref and keeps opaque half");

        /* Dynamic FrameCB debug_params.x override on DF_VIEW_LIT_PBR (0) permutation + slot 19 (wound3PosT) */
        init_default_cbs(&fcb, &scb);
        fcb.debug_params[0] = (float)DF_VIEW_ALPHA_BACKFACE_HAZARD;
        CHECK(warp.draw_and_read(all_perms[DF_PROG_LAYERED][DF_VIEW_LIT_PBR][0],
                                 fcb, scb, NULL, warp.srv_alpha_hazard, warp.srv_black, pixels_a) == 1 &&
              WarpTestHarness::pixel_at(pixels_a, 8, 32)[0] == 255 &&
              WarpTestHarness::pixel_at(pixels_a, 8, 32)[1] == 0 &&
              WarpTestHarness::pixel_at(pixels_a, 8, 32)[2] == 255,
              "FrameCB debug_params.x dynamically activates hazard view on base permutation");

        init_default_cbs(&fcb, &scb);
        warp.set_quad(0.0f, 0.0f, 0);
        fcb.debug_params[2] = 1.0f;
        scb.wound_spheres[19][0] = 0.0f;
        scb.wound_spheres[19][1] = 0.0f;
        scb.wound_spheres[19][2] = 0.0f;
        scb.wound_spheres[19][3] = 0.45f;
        CHECK(warp.draw_and_read(all_perms[DF_PROG_LAYERED][DF_VIEW_LIT_PBR][0],
                                 fcb, scb, NULL, warp.srv_tan_skin, warp.srv_black, pixels_a) == 1 &&
              WarpTestHarness::pixel_at(pixels_a, 32, 32)[0] >
              (int)WarpTestHarness::pixel_at(pixels_a, 32, 32)[1] * 2,
              "20th sphere slot [19] (wound3PosT) shades gore cavity accurately");

        /* Dead 0 0 0 color2 emissive surface -> dark-red warning checkerboard in DF_VIEW_EMISSIVE_HDR */
        init_default_cbs(&fcb, &scb);
        warp.set_quad(0.0f, 0.5f, 0);
        scb.emissive_color2[0] = 0.0f;
        scb.emissive_color2[1] = 0.0f;
        scb.emissive_color2[2] = 0.0f;
        scb.emissive_color2[3] = 1.0f;
        CHECK(warp.draw_and_read(all_perms[DF_PROG_LAYERED][DF_VIEW_EMISSIVE_HDR][0],
                                 fcb, scb, NULL, warp.srv_tan_skin, warp.srv_emissive_orange, pixels_a) == 1,
              "WARP draw DF_VIEW_EMISSIVE_HDR dead zero color2");
        const uint8_t *dead_em = WarpTestHarness::pixel_at(pixels_a, 32, 32);
        CHECK(dead_em[0] > 50 && dead_em[1] < 20 && dead_em[2] < 20,
              "DF_VIEW_EMISSIVE_HDR flags zeroed color2 emissive texture in dark-red checkerboard");

        /* BCM8 collision masks: 0x01 solid brick-red, 0x18 shoot-through emerald-cyan, 0x4000 flight sky-blue */
        init_default_cbs(&fcb, &scb);
        scb.surface_flags[2] = (float)0x01;
        CHECK(warp.draw_and_read(all_perms[DF_PROG_LAYERED][DF_VIEW_COLLISION_BCM8][0],
                                 fcb, scb, NULL, warp.srv_white, warp.srv_black, pixels_a) == 1 &&
              WarpTestHarness::pixel_at(pixels_a, 32, 32)[0] > 180 &&
              WarpTestHarness::pixel_at(pixels_a, 32, 32)[2] < 60,
              "DF_VIEW_COLLISION_BCM8 renders 0x01 solid world in brick red/orange");

        scb.surface_flags[2] = (float)0x18;
        CHECK(warp.draw_and_read(all_perms[DF_PROG_LAYERED][DF_VIEW_COLLISION_BCM8][0],
                                 fcb, scb, NULL, warp.srv_white, warp.srv_black, pixels_a) == 1 &&
              WarpTestHarness::pixel_at(pixels_a, 32, 32)[1] > 160 &&
              WarpTestHarness::pixel_at(pixels_a, 32, 32)[0] < 70,
              "DF_VIEW_COLLISION_BCM8 renders 0x18 shoot-through clip in translucent emerald/cyan");

        scb.surface_flags[2] = (float)0x4000;
        CHECK(warp.draw_and_read(all_perms[DF_PROG_LAYERED][DF_VIEW_COLLISION_BCM8][0],
                                 fcb, scb, NULL, warp.srv_white, warp.srv_black, pixels_a) == 1 &&
              WarpTestHarness::pixel_at(pixels_a, 32, 32)[2] > 200 &&
              WarpTestHarness::pixel_at(pixels_a, 32, 32)[0] < 90,
              "DF_VIEW_COLLISION_BCM8 renders 0x4000 flight volume in sky blue");

        /* AAS2 walkable normal + Wireframe UV checker */
        init_default_cbs(&fcb, &scb);
        CHECK(warp.draw_and_read(all_perms[DF_PROG_LAYERED][DF_VIEW_NAV_AAS2][0],
                                 fcb, scb, NULL, warp.srv_white, warp.srv_black, pixels_a) == 1 &&
              WarpTestHarness::pixel_at(pixels_a, 20, 20)[1] > 150,
              "DF_VIEW_NAV_AAS2 highlights +Z walkable navmesh area");

        CHECK(warp.draw_and_read(all_perms[DF_PROG_LAYERED][DF_VIEW_WIREFRAME_UV][0],
                                 fcb, scb, NULL, warp.srv_white, warp.srv_black, pixels_a) == 1 &&
              WarpTestHarness::pixel_at(pixels_a, 20, 20)[2] > 80,
              "DF_VIEW_WIREFRAME_UV renders UV0 checker + tangent/normal tint");
    }

    warp.shutdown();

    for (int fam = 0; fam < (int)DF_PROG_FAMILY_COUNT; ++fam) {
        for (int dbg = 0; dbg < RP_DEBUG_MODE_COUNT; ++dbg) {
            for (int sk = 0; sk < 2; ++sk) {
                df_compiled_shader_free(&all_perms[fam][dbg][sk]);
            }
        }
    }
    df_diag_list_free(&diags);

    printf("render_hlsl_shaders_test: %d check(s), %d failure(s)\n", g_checks, g_failures);
    return g_failures ? 1 : 0;
}
