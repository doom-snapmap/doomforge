// Decode BC6H_UF16 with Windows' software Direct3D 11 device. Transfer linear
// binary16 values back to the caller before any colour conversion or tone map.
#include <d3d11.h>
#include <d3dcompiler.h>
#include <wrl/client.h>
#include <cstdint>

using Microsoft::WRL::ComPtr;

extern "C" __declspec(dllexport) HRESULT decode_bc6hu(
    const unsigned char* blocks, unsigned width, unsigned height, uint16_t* rgb, const char** failure) {
    #define CHECK(operation) do { HRESULT hr = (operation); if (FAILED(hr)) { *failure = #operation; return hr; } } while (0)
    ComPtr<ID3D11Device> device;
    ComPtr<ID3D11DeviceContext> context;
    D3D_FEATURE_LEVEL level = D3D_FEATURE_LEVEL_11_0;
    CHECK(D3D11CreateDevice(nullptr, D3D_DRIVER_TYPE_WARP, nullptr, 0, &level, 1, D3D11_SDK_VERSION,
                            &device, nullptr, &context));

    // A top-level block-compressed texture has a multiple of four texels on each
    // axis. Small or partial edge blocks already occupy 16 bytes in the source.
    D3D11_TEXTURE2D_DESC desc = {};
    desc.Width = (width + 3) & ~3u;
    desc.Height = (height + 3) & ~3u;
    desc.MipLevels = desc.ArraySize = desc.SampleDesc.Count = 1;
    desc.Format = DXGI_FORMAT_BC6H_UF16;
    desc.Usage = D3D11_USAGE_IMMUTABLE;
    desc.BindFlags = D3D11_BIND_SHADER_RESOURCE;
    D3D11_SUBRESOURCE_DATA pixels = {blocks, 16 * (desc.Width / 4), 0};
    ComPtr<ID3D11Texture2D> source, target, staging;
    ComPtr<ID3D11ShaderResourceView> input;
    ComPtr<ID3D11UnorderedAccessView> output;
    CHECK(device->CreateTexture2D(&desc, &pixels, &source));
    CHECK(device->CreateShaderResourceView(source.Get(), nullptr, &input));
    desc.Usage = D3D11_USAGE_DEFAULT;
    desc.Format = DXGI_FORMAT_R16G16B16A16_FLOAT;
    desc.BindFlags = D3D11_BIND_UNORDERED_ACCESS;
    CHECK(device->CreateTexture2D(&desc, nullptr, &target));
    CHECK(device->CreateUnorderedAccessView(target.Get(), nullptr, &output));
    desc.Usage = D3D11_USAGE_STAGING;
    desc.BindFlags = 0;
    desc.CPUAccessFlags = D3D11_CPU_ACCESS_READ;
    CHECK(device->CreateTexture2D(&desc, nullptr, &staging));

    static const char code[] =
        "Texture2D<float4> src : register(t0); RWTexture2D<float4> dst : register(u0);"
        "[numthreads(8,8,1)] void main(uint3 p : SV_DispatchThreadID) {"
        "uint w,h; dst.GetDimensions(w,h); if (p.x<w && p.y<h) dst[p.xy]=src.Load(int3(p.xy,0)); }";
    ComPtr<ID3DBlob> blob;
    ComPtr<ID3D11ComputeShader> shader;
    CHECK(D3DCompile(code, sizeof(code)-1, nullptr, nullptr, nullptr, "main", "cs_5_0", 0, 0, &blob, nullptr));
    CHECK(device->CreateComputeShader(blob->GetBufferPointer(), blob->GetBufferSize(), nullptr, &shader));
    context->CSSetShader(shader.Get(), nullptr, 0);
    context->CSSetShaderResources(0, 1, input.GetAddressOf());
    context->CSSetUnorderedAccessViews(0, 1, output.GetAddressOf(), nullptr);
    context->Dispatch((width + 7) / 8, (height + 7) / 8, 1);
    context->CopyResource(staging.Get(), target.Get());

    D3D11_MAPPED_SUBRESOURCE mapped;
    CHECK(context->Map(staging.Get(), 0, D3D11_MAP_READ, 0, &mapped));
    for (unsigned y = 0; y < height; ++y) {
        const auto* row = reinterpret_cast<const uint16_t*>(
            static_cast<const uint8_t*>(mapped.pData) + size_t(y) * mapped.RowPitch);
        for (unsigned x = 0; x < width; ++x) {
            *rgb++ = row[x*4];
            *rgb++ = row[x*4+1];
            *rgb++ = row[x*4+2];
        }
    }
    context->Unmap(staging.Get(), 0);
    return S_OK;
}
