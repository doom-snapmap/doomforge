/* audio_cook.c -- Native zero-Wwise DOOM 2016 (.wem + v113 .bnk) compiler and verifier.
 * Supports 0x0002 4-bit Wwise IMA ADPCM (36-byte blocks/channel, cbSize=6),
 * 0xFFFE/0x0001 24-byte WAVEFORMATEXTENSIBLE PCM16 (per F-701), optional smpl loop,
 * and Wwise v113 (0x71) soundbanks with 16-byte aligned DIDX/DATA, STID, and
 * post-order topologically sorted HIRC (CAkSound -> CAkRanSeqCntr -> CAkActorMixer ->
 * CAkAction -> CAkEvent).
 */
#include "df_audio_ext.h"

#include <math.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#define WWISE_IMA_SAMPLES_PER_BLOCK 64u
#define WWISE_IMA_CHANNEL_BLOCK     36u

static const int k_ima_step_table[89] = {
    7, 8, 9, 10, 11, 12, 13, 14, 16, 17, 19, 21, 23, 25, 28, 31, 34, 37, 41, 45,
    50, 55, 60, 66, 73, 80, 88, 97, 107, 118, 130, 143, 157, 173, 190, 209, 230,
    253, 279, 307, 337, 371, 408, 449, 494, 544, 598, 658, 724, 796, 876, 963,
    1060, 1166, 1282, 1411, 1552, 1707, 1878, 2066, 2272, 2499, 2749, 3024, 3327,
    3660, 4026, 4428, 4871, 5358, 5894, 6484, 7132, 7845, 8630, 9493, 10442,
    11487, 12635, 13899, 15289, 16818, 18500, 20350, 22385, 24623, 27086, 29794,
    32767
};

static const int k_ima_index_table[16] = {
    -1, -1, -1, -1, 2, 4, 6, 8,
    -1, -1, -1, -1, 2, 4, 6, 8
};

typedef struct byte_buf_s {
    uint8_t *data;
    size_t len;
    size_t cap;
    int oom;
} byte_buf_t;

static void bb_init(byte_buf_t *b)
{
    memset(b, 0, sizeof(*b));
}

static void bb_free(byte_buf_t *b)
{
    free(b->data);
    memset(b, 0, sizeof(*b));
}

static int bb_reserve(byte_buf_t *b, size_t extra)
{
    if (b->oom) return 0;
    if (b->len + extra <= b->cap) return 1;
    size_t next = b->cap ? b->cap * 2u : 256u;
    while (next < b->len + extra) next *= 2u;
    uint8_t *p = (uint8_t *)realloc(b->data, next);
    if (!p) {
        b->oom = 1;
        return 0;
    }
    b->data = p;
    b->cap = next;
    return 1;
}

static void bb_put(byte_buf_t *b, const void *src, size_t n)
{
    if (!n || !bb_reserve(b, n)) return;
    memcpy(b->data + b->len, src, n);
    b->len += n;
}

static void bb_zeros(byte_buf_t *b, size_t n)
{
    if (!n || !bb_reserve(b, n)) return;
    memset(b->data + b->len, 0, n);
    b->len += n;
}

static void bb_u8(byte_buf_t *b, uint8_t v)
{
    bb_put(b, &v, 1);
}

static void bb_u16le(byte_buf_t *b, uint16_t v)
{
    uint8_t raw[2];
    raw[0] = (uint8_t)(v & 0xFFu);
    raw[1] = (uint8_t)((v >> 8) & 0xFFu);
    bb_put(b, raw, 2);
}

static void bb_i16le(byte_buf_t *b, int16_t v)
{
    bb_u16le(b, (uint16_t)v);
}

static void bb_u32le(byte_buf_t *b, uint32_t v)
{
    uint8_t raw[4];
    raw[0] = (uint8_t)(v & 0xFFu);
    raw[1] = (uint8_t)((v >> 8) & 0xFFu);
    raw[2] = (uint8_t)((v >> 16) & 0xFFu);
    raw[3] = (uint8_t)((v >> 24) & 0xFFu);
    bb_put(b, raw, 4);
}

static void bb_f32le(byte_buf_t *b, float v)
{
    uint32_t u = 0;
    memcpy(&u, &v, sizeof(u));
    bb_u32le(b, u);
}

static uint16_t rd_u16le(const uint8_t *p)
{
    return (uint16_t)p[0] | (uint16_t)((uint16_t)p[1] << 8);
}

static int16_t rd_i16le(const uint8_t *p)
{
    return (int16_t)rd_u16le(p);
}

static uint32_t rd_u32le(const uint8_t *p)
{
    return (uint32_t)p[0] | ((uint32_t)p[1] << 8) | ((uint32_t)p[2] << 16) | ((uint32_t)p[3] << 24);
}

static int write_binary_file(const char *path, const uint8_t *data, size_t len)
{
    FILE *f = NULL;
    if (!path || !path[0]) return 0;
    if (fopen_s(&f, path, "wb") != 0 || !f) return 0;
    size_t wrote = len ? fwrite(data, 1, len, f) : 0;
    fclose(f);
    return wrote == len;
}

static int read_binary_file(const char *path, uint8_t **out_data, size_t *out_len)
{
    FILE *f = NULL;
    long sz = 0;
    uint8_t *buf = NULL;
    *out_data = NULL;
    *out_len = 0;
    if (!path || !path[0]) return 0;
    if (fopen_s(&f, path, "rb") != 0 || !f) return 0;
    if (fseek(f, 0, SEEK_END) != 0) { fclose(f); return 0; }
    sz = ftell(f);
    if (sz < 0 || fseek(f, 0, SEEK_SET) != 0) { fclose(f); return 0; }
    buf = (uint8_t *)malloc((size_t)sz + 1u);
    if (!buf) { fclose(f); return 0; }
    if (sz > 0 && fread(buf, 1, (size_t)sz, f) != (size_t)sz) {
        free(buf);
        fclose(f);
        return 0;
    }
    buf[sz] = 0;
    fclose(f);
    *out_data = buf;
    *out_len = (size_t)sz;
    return 1;
}

uint32_t df_audio_fnv1_32(const char *name)
{
    uint32_t h = 2166136261u;
    if (!name || !name[0]) return 0;
    while (*name) {
        unsigned char c = (unsigned char)*name++;
        if (c >= 'A' && c <= 'Z') c = (unsigned char)(c + ('a' - 'A'));
        h = (h * 16777619u) ^ (uint32_t)c;
    }
    return h;
}

uint32_t df_audio_default_channel_mask(uint16_t channels)
{
    switch (channels) {
    case 1: return 0x00000004u;
    case 2: return 0x00000003u;
    case 3: return 0x00000007u;
    case 4: return 0x00000033u;
    case 6: return 0x0000003Fu;
    default: return 0u;
    }
}

/* Encode one channel of int16 PCM into 36-byte Wwise 4-bit IMA ADPCM blocks. */
static uint8_t *encode_wwise_ima_channel(const int16_t *interleaved, size_t frames,
                                         uint16_t channels, uint16_t ch_idx,
                                         size_t *out_blocks)
{
    size_t blocks = (frames + WWISE_IMA_SAMPLES_PER_BLOCK - 1u) / WWISE_IMA_SAMPLES_PER_BLOCK;
    if (blocks == 0) blocks = 1;
    uint8_t *buf = (uint8_t *)malloc(blocks * WWISE_IMA_CHANNEL_BLOCK);
    if (!buf) return NULL;

    int index = 0;
    for (size_t b = 0; b < blocks; b++) {
        size_t base = b * WWISE_IMA_SAMPLES_PER_BLOCK;
        int predictor = (base < frames) ? (int)interleaved[base * channels + ch_idx] : 0;
        uint8_t *dst = buf + b * WWISE_IMA_CHANNEL_BLOCK;
        dst[0] = (uint8_t)((uint16_t)(int16_t)predictor & 0xFFu);
        dst[1] = (uint8_t)(((uint16_t)(int16_t)predictor >> 8) & 0xFFu);
        dst[2] = (uint8_t)index;
        dst[3] = 0u;

        uint8_t nibs[WWISE_IMA_SAMPLES_PER_BLOCK];
        memset(nibs, 0, sizeof(nibs));
        for (size_t k = 1; k < WWISE_IMA_SAMPLES_PER_BLOCK; k++) {
            int s = (base + k < frames) ? (int)interleaved[(base + k) * channels + ch_idx] : predictor;
            int step = k_ima_step_table[index];
            int diff = s - predictor;
            int neg = diff < 0;
            int ad = neg ? -diff : diff;
            int m = ((8 * ad) / step) / 2;
            if (m > 7) m = 7;
            int best = m;
            int best_err = abs(ad - (((2 * m + 1) * step) >> 3));
            if (m < 7) {
                int e = abs(ad - (((2 * m + 3) * step) >> 3));
                if (e < best_err) { best = m + 1; best_err = e; }
            }
            if (m > 0) {
                int e = abs(ad - (((2 * m - 1) * step) >> 3));
                if (e < best_err) { best = m - 1; }
            }
            int delta = ((2 * best + 1) * step) >> 3;
            uint8_t nib = (uint8_t)(neg ? (best | 8) : best);
            predictor = neg ? (predictor - delta) : (predictor + delta);
            if (predictor > 32767) predictor = 32767;
            else if (predictor < -32768) predictor = -32768;
            index += k_ima_index_table[nib];
            if (index < 0) index = 0;
            else if (index > 88) index = 88;
            nibs[k - 1u] = nib;
        }
        for (size_t i = 0; i < WWISE_IMA_SAMPLES_PER_BLOCK; i += 2u) {
            dst[4u + (i >> 1)] = (uint8_t)(nibs[i] | (uint8_t)(nibs[i + 1u] << 4));
        }
    }
    *out_blocks = blocks;
    return buf;
}

static void decode_wwise_ima_block(const uint8_t *block, int16_t out64[64])
{
    int predictor = (int)rd_i16le(block);
    int index = (int)block[2];
    if (index < 0) index = 0;
    if (index > 88) index = 88;
    out64[0] = (int16_t)predictor;
    size_t n = 1;
    for (size_t k = 4; k < WWISE_IMA_CHANNEL_BLOCK && n < WWISE_IMA_SAMPLES_PER_BLOCK; k++) {
        uint8_t byte = block[k];
        for (int shift = 0; shift <= 4 && n < WWISE_IMA_SAMPLES_PER_BLOCK; shift += 4) {
            uint8_t nib = (uint8_t)((byte >> shift) & 0x0Fu);
            int step = k_ima_step_table[index];
            int delta = (((int)(nib & 7u) * 2 + 1) * step) >> 3;
            predictor = (nib & 8u) ? (predictor - delta) : (predictor + delta);
            if (predictor > 32767) predictor = 32767;
            else if (predictor < -32768) predictor = -32768;
            index += k_ima_index_table[nib];
            if (index < 0) index = 0;
            else if (index > 88) index = 88;
            out64[n++] = (int16_t)predictor;
        }
    }
}

int df_cook_wem_from_pcm(const df_audio_pcm_t *pcm_in, const df_cook_wem_ext_req_t *req,
                         uint8_t **out_bytes, size_t *out_len, df_diag_list_t *diags)
{
    if (out_bytes) *out_bytes = NULL;
    if (out_len) *out_len = 0;
    if (!pcm_in || !pcm_in->samples || pcm_in->frame_count == 0 || !req) {
        df_diag_add(diags, 3, DF_SEV_ERROR, "AUDIO_WEM_INVALID_INPUT",
                    req && req->input_path ? req->input_path : "", 0,
                    "Invalid PCM input buffer for WEM encoding.");
        return 0;
    }

    uint16_t channels = pcm_in->channels;
    const int16_t *samples = pcm_in->samples;
    int16_t *mono_buf = NULL;
    if (req->force_mono && channels == 2) {
        mono_buf = (int16_t *)malloc(pcm_in->frame_count * sizeof(int16_t));
        if (!mono_buf) return 0;
        for (size_t i = 0; i < pcm_in->frame_count; i++) {
            int32_t avg = ((int32_t)samples[i * 2u] + (int32_t)samples[i * 2u + 1u]) / 2;
            mono_buf[i] = (int16_t)avg;
        }
        samples = mono_buf;
        channels = 1;
    }

    uint32_t ch_mask = req->channel_mask ? req->channel_mask : df_audio_default_channel_mask(channels);
    if (ch_mask == 0) {
        free(mono_buf);
        df_diag_add(diags, 3, DF_SEV_ERROR, "AUDIO_WEM_BAD_CHANNELS",
                    req->input_path ? req->input_path : "", 0,
                    "Unsupported WEM channel count (expected 1, 2, 3, 4, or 6).");
        return 0;
    }

    uint8_t *payload = NULL;
    size_t payload_len = 0;
    uint16_t fmt_tag = DF_WEM_FMT_WWISE_IMA;
    uint16_t block_align = 0;
    uint16_t bits_per_sample = 4;
    uint32_t avg_bytes = 0;

    if (req->use_pcm16) {
        fmt_tag = (req->pcm16_format_tag == DF_WEM_FMT_PCM) ? DF_WEM_FMT_PCM : DF_WEM_FMT_EXTENSIBLE;
        bits_per_sample = 16;
        block_align = (uint16_t)(channels * 2u);
        avg_bytes = pcm_in->sample_rate * (uint32_t)block_align;
        payload_len = pcm_in->frame_count * (size_t)block_align;
        payload = (uint8_t *)malloc(payload_len);
        if (!payload) {
            free(mono_buf);
            return 0;
        }
        for (size_t i = 0; i < pcm_in->frame_count * (size_t)channels; i++) {
            uint16_t u = (uint16_t)samples[i];
            payload[i * 2u + 0u] = (uint8_t)(u & 0xFFu);
            payload[i * 2u + 1u] = (uint8_t)((u >> 8) & 0xFFu);
        }
    } else {
        uint8_t *ch_streams[6] = {0};
        size_t blocks = 0;
        for (uint16_t c = 0; c < channels; c++) {
            ch_streams[c] = encode_wwise_ima_channel(samples, pcm_in->frame_count, channels, c, &blocks);
            if (!ch_streams[c]) {
                for (uint16_t j = 0; j < c; j++) free(ch_streams[j]);
                free(mono_buf);
                return 0;
            }
        }
        block_align = (uint16_t)(WWISE_IMA_CHANNEL_BLOCK * channels);
        avg_bytes = (pcm_in->sample_rate * (uint32_t)block_align) / WWISE_IMA_SAMPLES_PER_BLOCK;
        payload_len = blocks * (size_t)block_align;
        payload = (uint8_t *)malloc(payload_len);
        if (!payload) {
            for (uint16_t c = 0; c < channels; c++) free(ch_streams[c]);
            free(mono_buf);
            return 0;
        }
        for (size_t b = 0; b < blocks; b++) {
            for (uint16_t c = 0; c < channels; c++) {
                memcpy(payload + b * block_align + c * WWISE_IMA_CHANNEL_BLOCK,
                       ch_streams[c] + b * WWISE_IMA_CHANNEL_BLOCK,
                       WWISE_IMA_CHANNEL_BLOCK);
            }
        }
        for (uint16_t c = 0; c < channels; c++) free(ch_streams[c]);
    }
    free(mono_buf);

    /* Build RIFF WAVE container with 24-byte Wwise fmt chunk (cbSize=6, uValidBitsPerSample=0),
     * optional 60-byte smpl loop chunk, and JUNK pad aligning data payload to 16 bytes. */
    int emit_loop = req->loop_enabled || pcm_in->has_loop;
    uint32_t loop_start = req->loop_enabled ? req->loop_start_frame : pcm_in->loop_start;
    uint32_t loop_end = req->loop_enabled ? req->loop_end_frame : pcm_in->loop_end;
    if (loop_end == 0 || loop_end >= pcm_in->frame_count || loop_end < loop_start) {
        loop_end = (uint32_t)(pcm_in->frame_count - 1u);
    }

    size_t pre_junk = 12u + (8u + 24u) + (emit_loop ? (8u + 60u) : 0u);
    size_t junk_len = 0;
    while (((pre_junk + 8u + junk_len + 8u) % 16u) != 0u) {
        junk_len++;
    }

    byte_buf_t out;
    bb_init(&out);
    bb_put(&out, "RIFF", 4);
    bb_u32le(&out, 0); /* patched at end */
    bb_put(&out, "WAVE", 4);

    bb_put(&out, "fmt ", 4);
    bb_u32le(&out, 24u);
    bb_u16le(&out, fmt_tag);
    bb_u16le(&out, channels);
    bb_u32le(&out, pcm_in->sample_rate);
    bb_u32le(&out, avg_bytes);
    bb_u16le(&out, block_align);
    bb_u16le(&out, bits_per_sample);
    bb_u16le(&out, 6u); /* cbSize = 6 (compact Wwise extensible tail, omits 16B GUID) */
    bb_u16le(&out, 0u); /* uValidBitsPerSample = 0 per F-701 */
    bb_u32le(&out, ch_mask);

    if (emit_loop) {
        uint32_t sample_period = pcm_in->sample_rate ? (1000000000u / pcm_in->sample_rate) : 20833u;
        bb_put(&out, "smpl", 4);
        bb_u32le(&out, 60u);
        bb_u32le(&out, 0u);             /* manufacturer */
        bb_u32le(&out, 0u);             /* product */
        bb_u32le(&out, sample_period);  /* sample period (ns) */
        bb_u32le(&out, 60u);            /* MIDI unity note */
        bb_u32le(&out, 0u);             /* MIDI pitch fraction */
        bb_u32le(&out, 0u);             /* SMPTE format */
        bb_u32le(&out, 0u);             /* SMPTE offset */
        bb_u32le(&out, 1u);             /* numSampleLoops */
        bb_u32le(&out, 0u);             /* samplerData */
        bb_u32le(&out, 0u);             /* cuePointId */
        bb_u32le(&out, 0u);             /* type = forward loop */
        bb_u32le(&out, loop_start);
        bb_u32le(&out, loop_end);
        bb_u32le(&out, 0u);             /* fraction */
        bb_u32le(&out, 0u);             /* playCount = infinite */
    }

    bb_put(&out, "JUNK", 4);
    bb_u32le(&out, (uint32_t)junk_len);
    bb_zeros(&out, junk_len);

    bb_put(&out, "data", 4);
    bb_u32le(&out, (uint32_t)payload_len);
    bb_put(&out, payload, payload_len);
    if (payload_len & 1u) bb_u8(&out, 0u);
    free(payload);

    if (out.oom || out.len < 44u) {
        bb_free(&out);
        df_diag_add(diags, 3, DF_SEV_ERROR, "AUDIO_WEM_OOM", "", 0, "Out of memory serializing WEM.");
        return 0;
    }
    uint32_t riff_body = (uint32_t)(out.len - 8u);
    out.data[4] = (uint8_t)(riff_body & 0xFFu);
    out.data[5] = (uint8_t)((riff_body >> 8) & 0xFFu);
    out.data[6] = (uint8_t)((riff_body >> 16) & 0xFFu);
    out.data[7] = (uint8_t)((riff_body >> 24) & 0xFFu);

    if (out_bytes && out_len) {
        *out_bytes = out.data;
        *out_len = out.len;
        return 1;
    }
    bb_free(&out);
    return 1;
}

int df_cook_wem_ex(const df_cook_wem_ext_req_t *req, df_diag_list_t *diags)
{
    if (!req || !req->input_path || !req->out_wem_path) {
        df_diag_add(diags, 3, DF_SEV_ERROR, "AUDIO_WEM_BAD_REQ", "", 0,
                    "df_cook_wem requires non-NULL input_path and out_wem_path.");
        return 0;
    }
    df_audio_pcm_t pcm;
    if (!df_audio_decode_file(req->input_path, &pcm, diags)) return 0;

    uint8_t *wem = NULL;
    size_t wem_len = 0;
    int ok = df_cook_wem_from_pcm(&pcm, req, &wem, &wem_len, diags);
    df_audio_pcm_free(&pcm);
    if (!ok) return 0;

    if (!write_binary_file(req->out_wem_path, wem, wem_len)) {
        free(wem);
        df_diag_add(diags, 3, DF_SEV_ERROR, "AUDIO_WEM_WRITE_FAILED", req->out_wem_path, 0,
                    "Could not write output .wem file.");
        return 0;
    }
    free(wem);
    return 1;
}

int df_cook_wem(const df_cook_audio_req_t *req, df_diag_list_t *diags)
{
    if (!req) {
        df_diag_add(diags, 3, DF_SEV_ERROR, "AUDIO_WEM_NULL_REQ", "", 0, "NULL df_cook_audio_req_t.");
        return 0;
    }
    df_cook_wem_ext_req_t ext;
    memset(&ext, 0, sizeof(ext));
    ext.input_path = req->input_path;
    ext.out_wem_path = req->out_wem_path;
    ext.use_pcm16 = req->use_pcm16;
    ext.pcm16_format_tag = DF_WEM_FMT_EXTENSIBLE; /* 24-byte WAVEFORMATEXTENSIBLE per F-701 */
    ext.loop_enabled = req->loop_enabled;
    return df_cook_wem_ex(&ext, diags);
}

int df_inspect_wem_bytes(const uint8_t *bytes, size_t len, df_wem_info_t *out_info, df_diag_list_t *diags)
{
    df_wem_info_t info;
    memset(&info, 0, sizeof(info));
    if (!bytes || len < 44u || memcmp(bytes, "RIFF", 4) != 0 || memcmp(bytes + 8, "WAVE", 4) != 0) {
        df_diag_add(diags, 3, DF_SEV_ERROR, "AUDIO_WEM_NOT_RIFF", "", 0, "Invalid RIFF/WAVE header in .wem.");
        return 0;
    }
    int saw_fmt = 0, saw_data = 0;
    size_t pos = 12u;
    while (pos + 8u <= len) {
        const uint8_t *tag = bytes + pos;
        uint32_t csz = rd_u32le(bytes + pos + 4u);
        size_t body = pos + 8u;
        if (body + (size_t)csz > len) {
            df_diag_add(diags, 3, DF_SEV_ERROR, "AUDIO_WEM_TRUNCATED_CHUNK", "", 0, "Truncated RIFF chunk in .wem.");
            return 0;
        }
        if (memcmp(tag, "fmt ", 4) == 0) {
            if (csz < 18u) {
                df_diag_add(diags, 3, DF_SEV_ERROR, "AUDIO_WEM_SHORT_FMT", "", 0, "WEM fmt chunk shorter than 18 bytes.");
                return 0;
            }
            info.fmt_chunk_size = csz;
            info.format_tag = rd_u16le(bytes + body + 0u);
            info.channels = rd_u16le(bytes + body + 2u);
            info.sample_rate = rd_u32le(bytes + body + 4u);
            info.avg_bytes_per_sec = rd_u32le(bytes + body + 8u);
            info.block_align = rd_u16le(bytes + body + 12u);
            info.bits_per_sample = rd_u16le(bytes + body + 14u);
            info.cb_size = rd_u16le(bytes + body + 16u);
            if (csz >= 24u) {
                info.valid_bits_per_sample = rd_u16le(bytes + body + 18u);
                info.channel_mask = rd_u32le(bytes + body + 20u);
            }
            saw_fmt = 1;
        } else if (memcmp(tag, "smpl", 4) == 0 && csz >= 60u) {
            uint32_t nloops = rd_u32le(bytes + body + 28u);
            if (nloops >= 1u) {
                info.has_smpl_loop = 1;
                info.loop_start = rd_u32le(bytes + body + 44u);
                info.loop_end = rd_u32le(bytes + body + 48u);
            }
        } else if (memcmp(tag, "data", 4) == 0) {
            info.data_offset = (uint32_t)body;
            info.data_size = csz;
            saw_data = 1;
        }
        pos = body + (size_t)csz + ((size_t)csz & 1u);
    }
    if (!saw_fmt || !saw_data) {
        df_diag_add(diags, 3, DF_SEV_ERROR, "AUDIO_WEM_MISSING_CHUNKS", "", 0, "WEM missing fmt or data chunk.");
        return 0;
    }
    if (out_info) *out_info = info;
    return 1;
}

int df_decode_wem_bytes(const uint8_t *bytes, size_t len, df_audio_pcm_t *out_pcm, df_diag_list_t *diags)
{
    df_wem_info_t info;
    if (!out_pcm) return 0;
    memset(out_pcm, 0, sizeof(*out_pcm));
    if (!df_inspect_wem_bytes(bytes, len, &info, diags)) return 0;
    if (info.channels == 0 || info.sample_rate == 0 || info.data_size == 0) return 0;

    const uint8_t *data = bytes + info.data_offset;
    if (info.format_tag == DF_WEM_FMT_WWISE_IMA) {
        uint32_t align = (uint32_t)WWISE_IMA_CHANNEL_BLOCK * (uint32_t)info.channels;
        if (info.block_align != align || (info.data_size % align) != 0u) {
            df_diag_add(diags, 3, DF_SEV_ERROR, "AUDIO_WEM_BAD_IMA_ALIGN", "", 0,
                        "Wwise IMA ADPCM .wem block_align must equal 36 * channels.");
            return 0;
        }
        size_t blocks = info.data_size / align;
        size_t frames = blocks * WWISE_IMA_SAMPLES_PER_BLOCK;
        int16_t *pcm = (int16_t *)malloc(frames * info.channels * sizeof(int16_t));
        if (!pcm) return 0;
        int16_t ch_buf[64];
        for (size_t b = 0; b < blocks; b++) {
            for (uint16_t c = 0; c < info.channels; c++) {
                decode_wwise_ima_block(data + b * align + c * WWISE_IMA_CHANNEL_BLOCK, ch_buf);
                for (size_t s = 0; s < WWISE_IMA_SAMPLES_PER_BLOCK; s++) {
                    pcm[(b * WWISE_IMA_SAMPLES_PER_BLOCK + s) * info.channels + c] = ch_buf[s];
                }
            }
        }
        out_pcm->samples = pcm;
        out_pcm->frame_count = frames;
        out_pcm->sample_rate = info.sample_rate;
        out_pcm->channels = info.channels;
        out_pcm->has_loop = info.has_smpl_loop;
        out_pcm->loop_start = info.loop_start;
        out_pcm->loop_end = info.loop_end;
        return 1;
    }

    if ((info.format_tag == DF_WEM_FMT_EXTENSIBLE || info.format_tag == DF_WEM_FMT_PCM) &&
        info.bits_per_sample == 16u) {
        uint32_t align = (uint32_t)info.channels * 2u;
        if (info.block_align != align || (info.data_size % align) != 0u) return 0;
        size_t frames = info.data_size / align;
        int16_t *pcm = (int16_t *)malloc(frames * info.channels * sizeof(int16_t));
        if (!pcm) return 0;
        for (size_t i = 0; i < frames * info.channels; i++) {
            pcm[i] = rd_i16le(data + i * 2u);
        }
        out_pcm->samples = pcm;
        out_pcm->frame_count = frames;
        out_pcm->sample_rate = info.sample_rate;
        out_pcm->channels = info.channels;
        out_pcm->has_loop = info.has_smpl_loop;
        out_pcm->loop_start = info.loop_start;
        out_pcm->loop_end = info.loop_end;
        return 1;
    }

    df_diag_add(diags, 3, DF_SEV_ERROR, "AUDIO_WEM_UNSUPPORTED_CODEC", "", 0,
                "Unsupported WEM format tag (expected 0x0002 IMA ADPCM or 0xFFFE/0x0001 PCM16).");
    return 0;
}

/* --------------------------------------------------------------------------
 * Wwise v113 (.bnk) SoundBank Serializer & Post-Order Topological HIRC Builder
 * -------------------------------------------------------------------------- */

static uint32_t derive_hirc_id(uint32_t bank_id, const char *role, const char *event_name, size_t idx)
{
    char key[512];
    snprintf(key, sizeof(key), "__df_v113_%08x_%s_%s_%zu", bank_id, role, event_name ? event_name : "", idx);
    uint32_t id = df_audio_fnv1_32(key);
    return id ? id : 1u;
}

static void write_hirc_record(byte_buf_t *hirc, uint8_t type, const byte_buf_t *body)
{
    bb_u8(hirc, type);
    bb_u32le(hirc, (uint32_t)body->len);
    bb_put(hirc, body->data, body->len);
}

/* Serialize Wwise v113 NodeBaseParams (verified byte-exact against hirc_v113.py). */
static void write_v113_node_base(byte_buf_t *b, uint32_t output_bus_id, uint32_t parent_id,
                                 int has_gain, float gain_db, uint32_t attenuation_id)
{
    /* InitialFxParams: u8 override_parent=0, u8 num_fx=0 (no bypass byte when num_fx==0) */
    bb_u8(b, 0u);
    bb_u8(b, 0u);
    /* override_attachment=0, output_bus_id, direct_parent_id, priority_bits=0 */
    bb_u8(b, 0u);
    bb_u32le(b, output_bus_id);
    bb_u32le(b, parent_id);
    bb_u8(b, 0u);
    /* InitialParams: u8 prop_count, u8 prop_ids[N], u32 prop_vals[N], u8 ranged_count=0 */
    if (has_gain && fabsf(gain_db) > 1e-6f) {
        bb_u8(b, 1u);
        bb_u8(b, 0u); /* AkPropID_Volume = 0 */
        bb_f32le(b, gain_db);
    } else {
        bb_u8(b, 0u);
    }
    bb_u8(b, 0u); /* ranged_count = 0 */
    /* PositioningParams: 2D = 0xC0; 3D attenuated = (0xD9, 0x01, attenuation_id) */
    if (attenuation_id != 0u) {
        bb_u8(b, 0xD9u);
        bb_u8(b, 0x01u);
        bb_u32le(b, attenuation_id);
    } else {
        bb_u8(b, 0xC0u);
    }
    /* AuxParams: u8 bits = 0 (no bus IDs) */
    bb_u8(b, 0u);
    /* AdvSettingsParams: behavior_bits, virtual_queue, u16 max_instances, below_thresh, analysis_bits */
    bb_u8(b, 0u);
    bb_u8(b, 0u);
    bb_u16le(b, 0u);
    bb_u8(b, 0u);
    bb_u8(b, 0u);
    /* StateChunk: u32 num_state_groups = 0 */
    bb_u32le(b, 0u);
    /* InitialRTPC: u16 num_rtpcs = 0 */
    bb_u16le(b, 0u);
}

static void emit_hirc_attenuation(byte_buf_t *hirc, uint32_t att_id, float max_dist)
{
    byte_buf_t body;
    bb_init(&body);
    bb_u32le(&body, att_id);
    bb_u8(&body, 0u); /* cone_enabled = 0 */
    /* 7 curve selectors: (0, 0, 0, 255, 255, 255, 255) */
    bb_u8(&body, 0u); bb_u8(&body, 0u); bb_u8(&body, 0u);
    bb_u8(&body, 255u); bb_u8(&body, 255u); bb_u8(&body, 255u); bb_u8(&body, 255u);
    bb_u8(&body, 1u);   /* num_curves = 1 */
    bb_u8(&body, 2u);   /* scaling = dB (2) */
    bb_u16le(&body, 2u);/* 2 graph points */
    bb_f32le(&body, 0.0f);     bb_f32le(&body, 0.0f);    bb_u32le(&body, 5u);
    bb_f32le(&body, max_dist); bb_f32le(&body, -200.0f); bb_u32le(&body, 4u);
    bb_u16le(&body, 0u);/* rtpc_count = 0 */
    write_hirc_record(hirc, (uint8_t)DF_HIRC_ATTENUATION, &body);
    bb_free(&body);
}

static void emit_hirc_sound(byte_buf_t *hirc, uint32_t sound_id, uint32_t plugin_id,
                            uint8_t stream_type, uint32_t source_id, uint32_t media_size,
                            uint32_t parent_id, float volume_db, uint32_t attenuation_id)
{
    byte_buf_t body;
    bb_init(&body);
    bb_u32le(&body, sound_id);
    bb_u32le(&body, plugin_id);
    bb_u8(&body, stream_type);
    bb_u32le(&body, source_id);
    bb_u32le(&body, media_size);
    bb_u8(&body, 0u); /* source_bits = 0 */
    write_v113_node_base(&body, 0u, parent_id, 1, volume_db, attenuation_id);
    write_hirc_record(hirc, (uint8_t)DF_HIRC_SOUND, &body);
    bb_free(&body);
}

static void emit_hirc_ranseq(byte_buf_t *hirc, uint32_t ranseq_id, uint32_t parent_mixer_id,
                             const uint32_t *children, size_t child_count)
{
    byte_buf_t body;
    bb_init(&body);
    bb_u32le(&body, ranseq_id);
    write_v113_node_base(&body, 0u, parent_mixer_id, 0, 0.0f, 0u);
    bb_i16le(&body, 1);    /* loop_count = 1 (finite play once unless Sound loops) */
    bb_i16le(&body, 0);    /* loop_mod_min */
    bb_i16le(&body, 0);    /* loop_mod_max */
    bb_f32le(&body, 0.0f); /* transition_time */
    bb_f32le(&body, 0.0f); /* transition_time_mod_min */
    bb_f32le(&body, 0.0f); /* transition_time_mod_max */
    bb_u16le(&body, (uint16_t)(child_count > 1 ? 1 : 0)); /* avoid_repeat_count */
    bb_u8(&body, 0u);      /* transition_mode */
    bb_u8(&body, 0u);      /* random_mode = Normal */
    bb_u8(&body, 0u);      /* mode = Random (0) */
    bb_u8(&body, 0x12u);   /* bit_vector */
    bb_u32le(&body, (uint32_t)child_count);
    for (size_t i = 0; i < child_count; i++) {
        bb_u32le(&body, children[i]);
    }
    bb_u16le(&body, (uint16_t)child_count);
    for (size_t i = 0; i < child_count; i++) {
        bb_u32le(&body, children[i]);
        bb_u32le(&body, 50000u); /* default weight */
    }
    write_hirc_record(hirc, (uint8_t)DF_HIRC_RANSEQ_CNTR, &body);
    bb_free(&body);
}

static void emit_hirc_actor_mixer(byte_buf_t *hirc, uint32_t mixer_id, uint32_t output_bus_id,
                                  const uint32_t *children, size_t child_count)
{
    byte_buf_t body;
    bb_init(&body);
    bb_u32le(&body, mixer_id);
    write_v113_node_base(&body, output_bus_id, 0u, 0, 0.0f, 0u);
    bb_u32le(&body, (uint32_t)child_count);
    for (size_t i = 0; i < child_count; i++) {
        bb_u32le(&body, children[i]);
    }
    write_hirc_record(hirc, (uint8_t)DF_HIRC_ACTOR_MIXER, &body);
    bb_free(&body);
}

static void emit_hirc_play_action(byte_buf_t *hirc, uint32_t action_id, uint32_t target_id, uint32_t bank_id)
{
    /* 18-byte minimal Play Action (0x0403): <IHI4BI */
    byte_buf_t body;
    bb_init(&body);
    bb_u32le(&body, action_id);
    bb_u16le(&body, 0x0403u); /* ACTION_PLAY */
    bb_u32le(&body, target_id);
    bb_u8(&body, 0u);         /* is_bus = 0 */
    bb_u8(&body, 0u);         /* prop_count = 0 */
    bb_u8(&body, 0u);         /* ranged_prop_count = 0 */
    bb_u8(&body, 4u);         /* fade_curve = Linear (4) */
    bb_u32le(&body, bank_id);
    write_hirc_record(hirc, (uint8_t)DF_HIRC_ACTION, &body);
    bb_free(&body);
}

static void emit_hirc_event(byte_buf_t *hirc, uint32_t event_id, uint32_t action_id)
{
    byte_buf_t body;
    bb_init(&body);
    bb_u32le(&body, event_id);
    bb_u32le(&body, 1u);
    bb_u32le(&body, action_id);
    write_hirc_record(hirc, (uint8_t)DF_HIRC_EVENT, &body);
    bb_free(&body);
}

typedef struct media_blob_s {
    uint32_t id;
    uint8_t *bytes;
    size_t len;
    uint32_t aligned_offset;
    uint32_t codec_plugin_id;
} media_blob_t;

typedef struct event_group_s {
    const char *event_name;
    uint32_t event_id;
    uint32_t ranseq_id;
    uint32_t action_id;
    uint32_t *sound_ids;
    size_t sound_count;
} event_group_t;

static int ascii_stricmp(const char *a, const char *b)
{
    while (*a && *b) {
        unsigned char ca = (unsigned char)*a++;
        unsigned char cb = (unsigned char)*b++;
        if (ca >= 'A' && ca <= 'Z') ca = (unsigned char)(ca + ('a' - 'A'));
        if (cb >= 'A' && cb <= 'Z') cb = (unsigned char)(cb + ('a' - 'A'));
        if (ca != cb) return (int)ca - (int)cb;
    }
    return (int)(unsigned char)*a - (int)(unsigned char)*b;
}

static int cmp_u32_id_media(const void *lhs, const void *rhs)
{
    uint32_t a = ((const media_blob_t *)lhs)->id;
    uint32_t b = ((const media_blob_t *)rhs)->id;
    return (a > b) - (a < b);
}

int df_cook_soundbank(const df_cook_bnk_req_t *req, df_diag_list_t *diags)
{
    if (!req || !req->bank_name || !req->bank_name[0] || !req->out_bnk_path || !req->out_bnk_path[0]) {
        df_diag_add(diags, 3, DF_SEV_ERROR, "AUDIO_BNK_BAD_REQ", "", 0,
                    "df_cook_soundbank requires non-empty bank_name and out_bnk_path.");
        return 0;
    }
    if (req->event_count > 0 && !req->events) {
        df_diag_add(diags, 3, DF_SEV_ERROR, "AUDIO_BNK_NULL_EVENTS", req->out_bnk_path, 0,
                    "df_cook_soundbank events pointer is NULL with non-zero event_count.");
        return 0;
    }

    uint32_t bank_id = df_audio_fnv1_32(req->bank_name);
    size_t n_ev = req->event_count;

    media_blob_t *media = NULL;
    size_t media_count = 0;
    uint32_t *ev_media_id = (uint32_t *)calloc(n_ev ? n_ev : 1u, sizeof(uint32_t));
    uint32_t *ev_media_sz = (uint32_t *)calloc(n_ev ? n_ev : 1u, sizeof(uint32_t));
    uint32_t *ev_plugin_id = (uint32_t *)calloc(n_ev ? n_ev : 1u, sizeof(uint32_t));
    uint32_t *ev_att_id = (uint32_t *)calloc(n_ev ? n_ev : 1u, sizeof(uint32_t));
    uint32_t *ev_sound_id = (uint32_t *)calloc(n_ev ? n_ev : 1u, sizeof(uint32_t));
    if (!ev_media_id || !ev_media_sz || !ev_plugin_id || !ev_att_id || !ev_sound_id) {
        free(ev_media_id); free(ev_media_sz); free(ev_plugin_id); free(ev_att_id); free(ev_sound_id);
        return 0;
    }
    if (n_ev > 0) {
        media = (media_blob_t *)calloc(n_ev, sizeof(media_blob_t));
        if (!media) {
            free(ev_media_id); free(ev_media_sz); free(ev_plugin_id); free(ev_att_id); free(ev_sound_id);
            return 0;
        }
    }

    for (size_t i = 0; i < n_ev; i++) {
        const df_cook_bnk_event_t *ev = &req->events[i];
        if (!ev->event_name || !ev->event_name[0]) {
            df_diag_add(diags, 3, DF_SEV_ERROR, "AUDIO_BNK_EMPTY_EVENT_NAME", req->out_bnk_path, 0,
                        "Soundbank event entry has empty event_name.");
            goto fail;
        }
        uint32_t mid = ev->wem_short_id ? ev->wem_short_id : df_audio_fnv1_32(ev->event_name);
        uint32_t codec_plugin = 0x00020001u; /* Wwise 4-bit IMA ADPCM default */
        uint8_t *wbytes = NULL;
        size_t wlen = 0;

        if (ev->wem_path && ev->wem_path[0]) {
            if (!read_binary_file(ev->wem_path, &wbytes, &wlen)) {
                df_diag_add(diags, 3, DF_SEV_ERROR, "AUDIO_BNK_WEM_READ_FAILED", ev->wem_path, 0,
                            "Could not read referenced .wem file for soundbank.");
                goto fail;
            }
            df_wem_info_t winfo;
            if (!df_inspect_wem_bytes(wbytes, wlen, &winfo, diags)) {
                free(wbytes);
                goto fail;
            }
            codec_plugin = (winfo.format_tag == DF_WEM_FMT_WWISE_IMA) ? 0x00020001u : 0x00010001u;
        } else if (req->embed_media_didx) {
            df_diag_add(diags, 3, DF_SEV_ERROR, "AUDIO_BNK_MISSING_WEM_PATH", req->out_bnk_path, 0,
                        "embed_media_didx is enabled, but event wem_path is NULL/empty.");
            goto fail;
        }

        ev_media_id[i] = mid;
        ev_media_sz[i] = (uint32_t)wlen;
        ev_plugin_id[i] = codec_plugin;
        ev_sound_id[i] = derive_hirc_id(bank_id, "snd", ev->event_name, i);
        if (ev->attenuation_max_dist > 0.0f && isfinite(ev->attenuation_max_dist)) {
            ev_att_id[i] = derive_hirc_id(bank_id, "att", ev->event_name, i);
        }

        if (req->embed_media_didx && wbytes) {
            int dup = 0;
            for (size_t m = 0; m < media_count; m++) {
                if (media[m].id == mid) { dup = 1; break; }
            }
            if (!dup) {
                media[media_count].id = mid;
                media[media_count].bytes = wbytes;
                media[media_count].len = wlen;
                media[media_count].codec_plugin_id = codec_plugin;
                media_count++;
                wbytes = NULL;
            }
        }
        free(wbytes);
    }

    /* Sort DIDX media records ascending by 32-bit Wwise media ID (binary-searched by AK runtime). */
    if (media_count > 1u) {
        qsort(media, media_count, sizeof(media_blob_t), cmp_u32_id_media);
    }

    /* Group multiple rows sharing the same event_name into one CAkRanSeqCntr + CAkAction + CAkEvent. */
    event_group_t *groups = (event_group_t *)calloc(n_ev ? n_ev : 1u, sizeof(event_group_t));
    size_t group_count = 0;
    if (!groups) goto fail;

    for (size_t i = 0; i < n_ev; i++) {
        const char *ename = req->events[i].event_name;
        size_t g_idx = group_count;
        for (size_t g = 0; g < group_count; g++) {
            if (ascii_stricmp(groups[g].event_name, ename) == 0) {
                g_idx = g;
                break;
            }
        }
        if (g_idx == group_count) {
            groups[g_idx].event_name = ename;
            groups[g_idx].event_id = df_audio_fnv1_32(ename);
            groups[g_idx].ranseq_id = derive_hirc_id(bank_id, "ranseq", ename, g_idx);
            groups[g_idx].action_id = derive_hirc_id(bank_id, "act_play", ename, g_idx);
            groups[g_idx].sound_ids = (uint32_t *)calloc(n_ev, sizeof(uint32_t));
            if (!groups[g_idx].sound_ids) {
                for (size_t k = 0; k < group_count; k++) free(groups[k].sound_ids);
                free(groups);
                goto fail;
            }
            group_count++;
        }
        groups[g_idx].sound_ids[groups[g_idx].sound_count++] = ev_sound_id[i];
    }

    /* Build post-order topologically sorted HIRC payload:
     *   1. CAkAttenuation (14)
     *   2. CAkSound (2)          [parent = ranseq_id]
     *   3. CAkRanSeqCntr (5)     [children = sound_ids, parent = actor_mixer_id]
     *   4. CAkActorMixer (7)     [children = ranseq_ids, bus = World SFX]
     *   5. CAkAction Play (3)    [target = ranseq_id -- NEVER CAkActorMixer!]
     *   6. CAkEvent (4)          [actions = [action_id], id = FNV-1(lowercase(event_name))]
     */
    byte_buf_t hirc_objs;
    bb_init(&hirc_objs);
    uint32_t hirc_count = 0;
    uint32_t mixer_id = derive_hirc_id(bank_id, "actor_mixer_root", req->bank_name, 0);

    for (size_t i = 0; i < n_ev; i++) {
        if (ev_att_id[i] != 0u) {
            emit_hirc_attenuation(&hirc_objs, ev_att_id[i], req->events[i].attenuation_max_dist);
            hirc_count++;
        }
    }
    for (size_t i = 0; i < n_ev; i++) {
        uint32_t parent_ranseq = 0;
        for (size_t g = 0; g < group_count; g++) {
            if (ascii_stricmp(groups[g].event_name, req->events[i].event_name) == 0) {
                parent_ranseq = groups[g].ranseq_id;
                break;
            }
        }
        emit_hirc_sound(&hirc_objs, ev_sound_id[i], ev_plugin_id[i],
                        req->embed_media_didx ? 0u : 2u,
                        ev_media_id[i], ev_media_sz[i],
                        parent_ranseq, req->events[i].volume_db, ev_att_id[i]);
        hirc_count++;
    }
    uint32_t *mixer_children = (uint32_t *)calloc(group_count ? group_count : 1u, sizeof(uint32_t));
    for (size_t g = 0; g < group_count; g++) {
        emit_hirc_ranseq(&hirc_objs, groups[g].ranseq_id, mixer_id,
                         groups[g].sound_ids, groups[g].sound_count);
        mixer_children[g] = groups[g].ranseq_id;
        hirc_count++;
    }
    if (group_count > 0) {
        emit_hirc_actor_mixer(&hirc_objs, mixer_id, DF_WWISE_BUS_WORLD_SFX, mixer_children, group_count);
        hirc_count++;
    }
    free(mixer_children);
    for (size_t g = 0; g < group_count; g++) {
        emit_hirc_play_action(&hirc_objs, groups[g].action_id, groups[g].ranseq_id, bank_id);
        hirc_count++;
    }
    for (size_t g = 0; g < group_count; g++) {
        emit_hirc_event(&hirc_objs, groups[g].event_id, groups[g].action_id);
        hirc_count++;
    }

    for (size_t g = 0; g < group_count; g++) free(groups[g].sound_ids);
    free(groups);

    /* Assemble complete Wwise v113 .bnk file: BKHD -> [DIDX -> DATA] -> HIRC -> STID. */
    byte_buf_t bnk;
    bb_init(&bnk);

    size_t bkhd_pad = 0;
    if (req->embed_media_didx && media_count > 0) {
        /* 8(BKHD hdr) + 32(BKHD base) + pad + 8(DIDX hdr) + 12*N + 8(DATA hdr) must be 16-aligned. */
        size_t data_start_no_pad = 8u + 32u + 8u + 12u * media_count + 8u;
        bkhd_pad = (16u - (data_start_no_pad & 15u)) & 15u;
    }

    bb_put(&bnk, "BKHD", 4);
    bb_u32le(&bnk, (uint32_t)(32u + bkhd_pad));
    bb_u32le(&bnk, DF_WWISE_BANK_VERSION_2016); /* 0x71 = 113 */
    bb_u32le(&bnk, bank_id);
    bb_u32le(&bnk, 0u);                         /* language ID */
    bb_u32le(&bnk, 0u);                         /* feedback */
    bb_u32le(&bnk, DF_WWISE_PROJECT_ID_2016);   /* 0x2C1 */
    bb_u32le(&bnk, 0u);
    bb_u32le(&bnk, 0u);
    bb_u32le(&bnk, 0u);
    bb_zeros(&bnk, bkhd_pad);

    if (req->embed_media_didx && media_count > 0) {
        size_t cur_off = 0;
        for (size_t m = 0; m < media_count; m++) {
            cur_off = (cur_off + 15u) & ~15u;
            media[m].aligned_offset = (uint32_t)cur_off;
            cur_off += media[m].len;
        }
        bb_put(&bnk, "DIDX", 4);
        bb_u32le(&bnk, (uint32_t)(12u * media_count));
        for (size_t m = 0; m < media_count; m++) {
            bb_u32le(&bnk, media[m].id);
            bb_u32le(&bnk, media[m].aligned_offset);
            bb_u32le(&bnk, (uint32_t)media[m].len);
        }

        bb_put(&bnk, "DATA", 4);
        bb_u32le(&bnk, (uint32_t)cur_off);
        size_t written = 0;
        for (size_t m = 0; m < media_count; m++) {
            if ((size_t)media[m].aligned_offset > written) {
                bb_zeros(&bnk, (size_t)media[m].aligned_offset - written);
                written = (size_t)media[m].aligned_offset;
            }
            bb_put(&bnk, media[m].bytes, media[m].len);
            written += media[m].len;
        }
    }

    bb_put(&bnk, "HIRC", 4);
    bb_u32le(&bnk, (uint32_t)(4u + hirc_objs.len));
    bb_u32le(&bnk, hirc_count);
    bb_put(&bnk, hirc_objs.data, hirc_objs.len);
    bb_free(&hirc_objs);

    /* STID chunk: u32 string_type=1, u32 count=1, (u32 bank_id, u8 len, char lowercase_stem[len]). */
    size_t slen = strlen(req->bank_name);
    if (slen > 255u) slen = 255u;
    bb_put(&bnk, "STID", 4);
    bb_u32le(&bnk, (uint32_t)(8u + 5u + slen));
    bb_u32le(&bnk, 1u);
    bb_u32le(&bnk, 1u);
    bb_u32le(&bnk, bank_id);
    bb_u8(&bnk, (uint8_t)slen);
    for (size_t c = 0; c < slen; c++) {
        unsigned char ch = (unsigned char)req->bank_name[c];
        if (ch >= 'A' && ch <= 'Z') ch = (unsigned char)(ch + ('a' - 'A'));
        bb_u8(&bnk, ch);
    }

    for (size_t m = 0; m < media_count; m++) free(media[m].bytes);
    free(media);
    free(ev_media_id); free(ev_media_sz); free(ev_plugin_id); free(ev_att_id); free(ev_sound_id);

    if (bnk.oom) {
        bb_free(&bnk);
        df_diag_add(diags, 3, DF_SEV_ERROR, "AUDIO_BNK_OOM", req->out_bnk_path, 0,
                    "Out of memory serializing Wwise v113 soundbank.");
        return 0;
    }

    /* Self-verify topological HIRC & chunk alignment before writing to disk. */
    df_bnk_info_t check_info;
    if (!df_inspect_soundbank_bytes(bnk.data, bnk.len, &check_info, diags)) {
        bb_free(&bnk);
        return 0;
    }

    int wrote = write_binary_file(req->out_bnk_path, bnk.data, bnk.len);
    bb_free(&bnk);
    if (!wrote) {
        df_diag_add(diags, 3, DF_SEV_ERROR, "AUDIO_BNK_WRITE_FAILED", req->out_bnk_path, 0,
                    "Could not write output .bnk file.");
        return 0;
    }
    return 1;

fail:
    if (media) {
        for (size_t m = 0; m < media_count; m++) free(media[m].bytes);
        free(media);
    }
    free(ev_media_id); free(ev_media_sz); free(ev_plugin_id); free(ev_att_id); free(ev_sound_id);
    return 0;
}

/* --------------------------------------------------------------------------
 * Wwise v113 HIRC & BNK Structural / Topological Verifier
 * -------------------------------------------------------------------------- */

typedef struct hirc_seen_s {
    uint32_t id;
    uint8_t type;
} hirc_seen_t;

static int find_seen_hirc(const hirc_seen_t *seen, size_t count, uint32_t id, uint8_t *out_type)
{
    for (size_t i = 0; i < count; i++) {
        if (seen[i].id == id) {
            if (out_type) *out_type = seen[i].type;
            return 1;
        }
    }
    return 0;
}

/* Advance cursor over a Wwise v113 NodeBaseParams block and extract optional attenuation_id. */
static int skip_v113_node_base(const uint8_t *buf, size_t len, size_t *io_pos, uint32_t *out_att_id)
{
    size_t p = *io_pos;
    if (out_att_id) *out_att_id = 0u;
    if (p + 2u > len) return 0;
    uint8_t fx_count = buf[p + 1u];
    p += 2u;
    if (fx_count > 0) {
        if (p + 1u + (size_t)fx_count * 7u > len) return 0;
        p += 1u + (size_t)fx_count * 7u;
    }
    /* override_attachment(1) + output_bus_id(4) + direct_parent_id(4) + priority_bits(1) = 10 */
    if (p + 10u > len) return 0;
    p += 10u;
    /* properties */
    if (p + 1u > len) return 0;
    uint8_t prop_cnt = buf[p++];
    if (p + (size_t)prop_cnt * 5u + 1u > len) return 0;
    p += (size_t)prop_cnt * 5u;
    uint8_t ranged_cnt = buf[p++];
    if (p + (size_t)ranged_cnt * 9u > len) return 0;
    p += (size_t)ranged_cnt * 9u;
    /* positioning */
    if (p + 1u > len) return 0;
    uint8_t pos_bits = buf[p++];
    if ((pos_bits & 0x01u) && (pos_bits & 0x08u)) {
        if (p + 5u > len) return 0;
        uint8_t bits_3d = buf[p++];
        if ((bits_3d & 0x03u) != 1u) return 0;
        if (out_att_id) *out_att_id = rd_u32le(buf + p);
        p += 4u;
    }
    /* aux */
    if (p + 1u > len) return 0;
    uint8_t aux_bits = buf[p++];
    if (aux_bits & 0x08u) {
        if (p + 16u > len) return 0;
        p += 16u;
    }
    /* advanced (6 bytes) + state_groups */
    if (p + 10u > len) return 0;
    p += 6u;
    uint32_t state_groups = rd_u32le(buf + p);
    p += 4u;
    for (uint32_t g = 0; g < state_groups; g++) {
        if (p + 7u > len) return 0;
        uint16_t sc = rd_u16le(buf + p + 5u);
        p += 7u;
        if (p + (size_t)sc * 8u > len) return 0;
        p += (size_t)sc * 8u;
    }
    /* rtpcs */
    if (p + 2u > len) return 0;
    uint16_t rtpc_cnt = rd_u16le(buf + p);
    p += 2u;
    for (uint16_t r = 0; r < rtpc_cnt; r++) {
        if (p + 14u > len) return 0;
        uint16_t pts = rd_u16le(buf + p + 12u);
        p += 14u;
        if (p + (size_t)pts * 12u > len) return 0;
        p += (size_t)pts * 12u;
    }
    *io_pos = p;
    return 1;
}

int df_validate_hirc_v113(const uint8_t *payload, size_t len, df_bnk_info_t *io_info, df_diag_list_t *diags)
{
    if (!payload || len < 4u) {
        df_diag_add(diags, 3, DF_SEV_ERROR, "AUDIO_HIRC_TRUNCATED", "", 0, "HIRC payload shorter than 4 bytes.");
        return 0;
    }
    uint32_t count = rd_u32le(payload);
    if (io_info) io_info->hirc_count = count;

    hirc_seen_t *seen = (hirc_seen_t *)calloc(count ? count : 1u, sizeof(hirc_seen_t));
    if (!seen) return 0;
    size_t seen_count = 0;
    size_t pos = 4u;

    for (uint32_t i = 0; i < count; i++) {
        if (pos + 5u > len) {
            free(seen);
            df_diag_add(diags, 3, DF_SEV_ERROR, "AUDIO_HIRC_REC_TRUNCATED", "", 0, "Truncated HIRC object header.");
            return 0;
        }
        uint8_t otype = payload[pos];
        uint32_t olen = rd_u32le(payload + pos + 1u);
        const uint8_t *body = payload + pos + 5u;
        if (pos + 5u + (size_t)olen > len || olen < 4u) {
            free(seen);
            df_diag_add(diags, 3, DF_SEV_ERROR, "AUDIO_HIRC_BODY_TRUNCATED", "", 0, "Truncated HIRC object body.");
            return 0;
        }
        uint32_t oid = rd_u32le(body);
        if (find_seen_hirc(seen, seen_count, oid, NULL)) {
            free(seen);
            df_diag_add(diags, 3, DF_SEV_ERROR, "AUDIO_HIRC_DUPLICATE_ID", "", 0, "Duplicate HIRC object ID.");
            return 0;
        }

        if (otype == DF_HIRC_ATTENUATION) {
            if (io_info) io_info->count_attenuation++;
        } else if (otype == DF_HIRC_SOUND) {
            if (io_info) io_info->count_sound++;
            if (olen < 18u) { free(seen); return 0; }
            uint32_t plugin_id = rd_u32le(body + 4u);
            size_t bpos = 18u;
            if ((plugin_id & 0x0Fu) == 2u || (plugin_id & 0x0Fu) == 5u) {
                if (bpos + 4u > olen) { free(seen); return 0; }
                uint32_t ext_len = rd_u32le(body + bpos);
                bpos += 4u + (size_t)ext_len;
            }
            uint32_t att_id = 0u;
            if (!skip_v113_node_base(body, olen, &bpos, &att_id) || bpos != olen) {
                free(seen);
                df_diag_add(diags, 3, DF_SEV_ERROR, "AUDIO_HIRC_BAD_SOUND", "", 0, "Malformed v113 CAkSound record.");
                return 0;
            }
            if (att_id != 0u && !find_seen_hirc(seen, seen_count, att_id, NULL)) {
                free(seen);
                df_diag_add(diags, 3, DF_SEV_ERROR, "AUDIO_HIRC_TOPO_ORDER", "", 0,
                            "CAkSound references CAkAttenuation that has not been defined earlier in HIRC.");
                return 0;
            }
        } else if (otype == DF_HIRC_RANSEQ_CNTR) {
            if (io_info) io_info->count_ranseq++;
            size_t bpos = 4u;
            uint32_t att_id = 0u;
            if (!skip_v113_node_base(body, olen, &bpos, &att_id) || bpos + 24u + 4u > olen) {
                free(seen);
                df_diag_add(diags, 3, DF_SEV_ERROR, "AUDIO_HIRC_BAD_RANSEQ", "", 0, "Malformed v113 CAkRanSeqCntr.");
                return 0;
            }
            bpos += 24u;
            uint32_t nchild = rd_u32le(body + bpos);
            bpos += 4u;
            if (bpos + (size_t)nchild * 4u + 2u > olen) { free(seen); return 0; }
            for (uint32_t c = 0; c < nchild; c++) {
                uint32_t cid = rd_u32le(body + bpos + (size_t)c * 4u);
                uint8_t ctype = 0;
                if (!find_seen_hirc(seen, seen_count, cid, &ctype)) {
                    free(seen);
                    df_diag_add(diags, 3, DF_SEV_ERROR, "AUDIO_HIRC_TOPO_ORDER", "", 0,
                                "CAkRanSeqCntr child precedes its definition in HIRC.");
                    return 0;
                }
                if (ctype == DF_HIRC_ACTOR_MIXER) {
                    free(seen);
                    df_diag_add(diags, 3, DF_SEV_ERROR, "AUDIO_HIRC_PLAY_ACTOR_MIXER", "", 0,
                                "CAkRanSeqCntr cannot target non-playable CAkActorMixer (type 7).");
                    return 0;
                }
            }
        } else if (otype == DF_HIRC_ACTOR_MIXER) {
            if (io_info) io_info->count_actor_mixer++;
            size_t bpos = 4u;
            uint32_t att_id = 0u;
            if (!skip_v113_node_base(body, olen, &bpos, &att_id) || bpos + 4u > olen) {
                free(seen);
                df_diag_add(diags, 3, DF_SEV_ERROR, "AUDIO_HIRC_BAD_ACTOR_MIXER", "", 0, "Malformed v113 CAkActorMixer.");
                return 0;
            }
            uint32_t nchild = rd_u32le(body + bpos);
            bpos += 4u;
            if (bpos + (size_t)nchild * 4u != olen) { free(seen); return 0; }
            for (uint32_t c = 0; c < nchild; c++) {
                uint32_t cid = rd_u32le(body + bpos + (size_t)c * 4u);
                if (!find_seen_hirc(seen, seen_count, cid, NULL)) {
                    free(seen);
                    df_diag_add(diags, 3, DF_SEV_ERROR, "AUDIO_HIRC_TOPO_ORDER", "", 0,
                                "CAkActorMixer child must precede CAkActorMixer in HIRC.");
                    return 0;
                }
            }
        } else if (otype == DF_HIRC_ACTION) {
            if (io_info) io_info->count_action++;
            if (olen < 11u) { free(seen); return 0; }
            uint16_t act_type = rd_u16le(body + 4u);
            uint32_t target_id = rd_u32le(body + 6u);
            uint8_t target_type = 0;
            if (target_id != 0u && !find_seen_hirc(seen, seen_count, target_id, &target_type)) {
                free(seen);
                df_diag_add(diags, 3, DF_SEV_ERROR, "AUDIO_HIRC_TOPO_ORDER", "", 0,
                            "CAkAction target must precede CAkAction in v113 HIRC.");
                return 0;
            }
            if ((act_type & 0xFF00u) == 0x0400u && target_type == DF_HIRC_ACTOR_MIXER) {
                free(seen);
                df_diag_add(diags, 3, DF_SEV_ERROR, "AUDIO_HIRC_PLAY_ACTOR_MIXER", "", 0,
                            "Play CAkAction (0x04xx) must never target type-7 CAkActorMixer.");
                return 0;
            }
        } else if (otype == DF_HIRC_EVENT) {
            if (io_info) io_info->count_event++;
            if (olen < 8u) { free(seen); return 0; }
            uint32_t nact = rd_u32le(body + 4u);
            if (8u + (size_t)nact * 4u != olen) { free(seen); return 0; }
            for (uint32_t a = 0; a < nact; a++) {
                uint32_t aid = rd_u32le(body + 8u + (size_t)a * 4u);
                uint8_t atype = 0;
                if (!find_seen_hirc(seen, seen_count, aid, &atype) || atype != DF_HIRC_ACTION) {
                    free(seen);
                    df_diag_add(diags, 3, DF_SEV_ERROR, "AUDIO_HIRC_TOPO_ORDER", "", 0,
                                "CAkEvent action must precede CAkEvent in v113 HIRC.");
                    return 0;
                }
            }
        }

        seen[seen_count].id = oid;
        seen[seen_count].type = otype;
        seen_count++;
        pos += 5u + (size_t)olen;
    }

    free(seen);
    if (pos != len) {
        df_diag_add(diags, 3, DF_SEV_ERROR, "AUDIO_HIRC_TRAILING_BYTES", "", 0, "Trailing bytes in HIRC chunk.");
        return 0;
    }
    return 1;
}

int df_inspect_soundbank_bytes(const uint8_t *bytes, size_t len, df_bnk_info_t *out_info, df_diag_list_t *diags)
{
    df_bnk_info_t info;
    memset(&info, 0, sizeof(info));
    if (!bytes || len < 28u || memcmp(bytes, "BKHD", 4) != 0) {
        df_diag_add(diags, 3, DF_SEV_ERROR, "AUDIO_BNK_MISSING_BKHD", "", 0,
                    "Wwise soundbank must begin with a BKHD chunk.");
        return 0;
    }

    const uint8_t *didx_ptr = NULL;
    size_t didx_len = 0;
    const uint8_t *data_ptr = NULL;
    size_t data_len = 0;

    size_t pos = 0;
    while (pos + 8u <= len) {
        const uint8_t *tag = bytes + pos;
        uint32_t csz = rd_u32le(bytes + pos + 4u);
        size_t body = pos + 8u;
        if (body + (size_t)csz > len) {
            df_diag_add(diags, 3, DF_SEV_ERROR, "AUDIO_BNK_TRUNCATED_CHUNK", "", 0,
                        "Truncated chunk inside Wwise .bnk.");
            return 0;
        }
        if (memcmp(tag, "BKHD", 4) == 0) {
            if (csz < 20u) return 0;
            info.bkhd_version = rd_u32le(bytes + body + 0u);
            info.bank_id = rd_u32le(bytes + body + 4u);
            info.project_id = rd_u32le(bytes + body + 16u);
            if (info.bkhd_version != DF_WWISE_BANK_VERSION_2016) {
                df_diag_add(diags, 3, DF_SEV_ERROR, "AUDIO_BNK_WRONG_VERSION", "", 0,
                            "DOOM 2016 requires Wwise BKHD version 113 (0x71).");
                return 0;
            }
        } else if (memcmp(tag, "DIDX", 4) == 0) {
            if ((csz % 12u) != 0u) return 0;
            info.has_didx = 1;
            info.didx_count = csz / 12u;
            didx_ptr = bytes + body;
            didx_len = csz;
        } else if (memcmp(tag, "DATA", 4) == 0) {
            info.has_data = 1;
            info.data_payload_offset = (uint32_t)body;
            if ((body & 15u) != 0u) {
                df_diag_add(diags, 3, DF_SEV_ERROR, "AUDIO_BNK_DATA_UNALIGNED", "", 0,
                            "Wwise DATA chunk payload must start on a 16-byte file boundary.");
                return 0;
            }
            data_ptr = bytes + body;
            data_len = csz;
        } else if (memcmp(tag, "HIRC", 4) == 0) {
            info.has_hirc = 1;
            if (!df_validate_hirc_v113(bytes + body, csz, &info, diags)) return 0;
        } else if (memcmp(tag, "STID", 4) == 0) {
            if (csz < 13u) return 0;
            info.has_stid = 1;
            uint8_t nlen = bytes[body + 12u];
            if (13u + (size_t)nlen <= csz) {
                memcpy(info.stid_name, bytes + body + 13u, nlen);
                info.stid_name[nlen] = '\0';
            }
        }
        pos = body + (size_t)csz;
    }

    if (pos != len) return 0;
    if (info.has_didx) {
        if (!info.has_data || !data_ptr) {
            df_diag_add(diags, 3, DF_SEV_ERROR, "AUDIO_BNK_MISSING_DATA", "", 0,
                        "DIDX present without matching DATA chunk.");
            return 0;
        }
        uint32_t prev_id = 0;
        for (size_t i = 0; i + 12u <= didx_len; i += 12u) {
            uint32_t mid = rd_u32le(didx_ptr + i);
            uint32_t moff = rd_u32le(didx_ptr + i + 4u);
            uint32_t msz = rd_u32le(didx_ptr + i + 8u);
            if (i > 0 && mid <= prev_id) {
                df_diag_add(diags, 3, DF_SEV_ERROR, "AUDIO_BNK_DIDX_UNSORTED", "", 0,
                            "DIDX entries must be strictly sorted by ascending media ID.");
                return 0;
            }
            if ((moff & 15u) != 0u || (size_t)moff + (size_t)msz > data_len) {
                df_diag_add(diags, 3, DF_SEV_ERROR, "AUDIO_BNK_DIDX_BOUNDS", "", 0,
                            "DIDX entry offset is not 16-byte aligned or exceeds DATA chunk.");
                return 0;
            }
            if (msz < 12u || memcmp(data_ptr + moff, "RIFF", 4) != 0) {
                df_diag_add(diags, 3, DF_SEV_ERROR, "AUDIO_BNK_DIDX_NOT_RIFF", "", 0,
                            "Embedded DIDX media stream is not a valid RIFF .wem.");
                return 0;
            }
            prev_id = mid;
        }
    }

    if (out_info) *out_info = info;
    return 1;
}

int df_inspect_soundbank_file(const char *bnk_path, df_bnk_info_t *out_info, df_diag_list_t *diags)
{
    uint8_t *raw = NULL;
    size_t len = 0;
    if (!read_binary_file(bnk_path, &raw, &len)) {
        df_diag_add(diags, 3, DF_SEV_ERROR, "AUDIO_BNK_READ_FAILED", bnk_path ? bnk_path : "", 0,
                    "Could not read .bnk file.");
        return 0;
    }
    int ok = df_inspect_soundbank_bytes(raw, len, out_info, diags);
    free(raw);
    return ok;
}
