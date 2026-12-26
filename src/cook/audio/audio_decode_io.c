/* audio_decode_io.c -- Zero-Wwise WAV/FLAC/OGG PCM16 decoding front-end.
 * Owns DR_WAV_IMPLEMENTATION and DR_FLAC_IMPLEMENTATION exclusively.
 */
#include "df_audio_ext.h"

#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#ifdef _MSC_VER
#pragma warning(push)
#pragma warning(disable: 4100 4127 4244 4267 4456 4457 4505 4701 4702 4996)
#endif

#define DR_WAV_IMPLEMENTATION
#include "dr_libs/dr_wav.h"

#define DR_FLAC_IMPLEMENTATION
#include "dr_libs/dr_flac.h"

#define STB_VORBIS_HEADER_ONLY
#include "stb/stb_vorbis.c"

#ifdef _MSC_VER
#pragma warning(pop)
#endif

static uint32_t rd_u32le_io(const uint8_t *p)
{
    return (uint32_t)p[0] | ((uint32_t)p[1] << 8) | ((uint32_t)p[2] << 16) | ((uint32_t)p[3] << 24);
}

static int read_entire_file_io(const char *path, uint8_t **out_buf, size_t *out_len)
{
    FILE *f = NULL;
    long sz = 0;
    uint8_t *buf = NULL;
    *out_buf = NULL;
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
    *out_buf = buf;
    *out_len = (size_t)sz;
    return 1;
}

static void scan_wav_smpl_loop(const uint8_t *bytes, size_t len, df_audio_pcm_t *pcm)
{
    size_t pos = 12;
    if (len < 12 || memcmp(bytes, "RIFF", 4) != 0 || memcmp(bytes + 8, "WAVE", 4) != 0) return;
    while (pos + 8 <= len) {
        uint32_t csz = rd_u32le_io(bytes + pos + 4);
        size_t body = pos + 8;
        if (body + (size_t)csz > len) break;
        if (memcmp(bytes + pos, "smpl", 4) == 0 && csz >= 60u) {
            uint32_t num_loops = rd_u32le_io(bytes + body + 28);
            if (num_loops >= 1u) {
                uint32_t start = rd_u32le_io(bytes + body + 36 + 8);
                uint32_t end = rd_u32le_io(bytes + body + 36 + 12);
                if (pcm->frame_count > 0) {
                    if (start >= pcm->frame_count) start = 0;
                    if (end >= pcm->frame_count || end < start) end = (uint32_t)(pcm->frame_count - 1u);
                }
                pcm->has_loop = 1;
                pcm->loop_start = start;
                pcm->loop_end = end;
            }
            return;
        }
        pos = body + (size_t)csz + ((size_t)csz & 1u);
    }
}

static int has_ext_ci(const char *path, const char *ext)
{
    size_t plen = path ? strlen(path) : 0;
    size_t elen = ext ? strlen(ext) : 0;
    if (plen < elen || elen == 0) return 0;
    const char *tail = path + (plen - elen);
    for (size_t i = 0; i < elen; i++) {
        char a = tail[i];
        char b = ext[i];
        if (a >= 'A' && a <= 'Z') a = (char)(a + ('a' - 'A'));
        if (b >= 'A' && b <= 'Z') b = (char)(b + ('a' - 'A'));
        if (a != b) return 0;
    }
    return 1;
}

static int normalize_decoded_channels(df_audio_pcm_t *pcm)
{
    if (!pcm || !pcm->samples || pcm->frame_count == 0 || pcm->channels == 0) return 0;
    if (pcm->channels == 1 || pcm->channels == 2 || pcm->channels == 3 ||
        pcm->channels == 4 || pcm->channels == 6) {
        return 1;
    }
    /* Downmix unsupported 5/7/8-channel layouts to stereo (L, R). */
    int16_t *stereo = (int16_t *)malloc(pcm->frame_count * 2u * sizeof(int16_t));
    if (!stereo) return 0;
    for (size_t i = 0; i < pcm->frame_count; i++) {
        const int16_t *row = pcm->samples + i * pcm->channels;
        stereo[i * 2u + 0u] = row[0];
        stereo[i * 2u + 1u] = row[pcm->channels > 1 ? 1 : 0];
    }
    free(pcm->samples);
    pcm->samples = stereo;
    pcm->channels = 2;
    return 1;
}

void df_audio_pcm_free(df_audio_pcm_t *pcm)
{
    if (!pcm) return;
    free(pcm->samples);
    memset(pcm, 0, sizeof(*pcm));
}

int df_audio_decode_file(const char *path, df_audio_pcm_t *out_pcm, df_diag_list_t *diags)
{
    uint8_t *raw = NULL;
    size_t raw_len = 0;
    if (!out_pcm) return 0;
    memset(out_pcm, 0, sizeof(*out_pcm));

    if (!path || !path[0]) {
        df_diag_add(diags, 3, DF_SEV_ERROR, "AUDIO_INPUT_EMPTY", "", 0,
                    "Audio input path is NULL or empty.");
        return 0;
    }
    if (!read_entire_file_io(path, &raw, &raw_len) || raw_len < 4) {
        free(raw);
        df_diag_add(diags, 3, DF_SEV_ERROR, "AUDIO_READ_FAILED", path, 0,
                    "Could not open or read input audio file.");
        return 0;
    }

    if ((raw_len >= 12 && memcmp(raw, "RIFF", 4) == 0 && memcmp(raw + 8, "WAVE", 4) == 0) ||
        has_ext_ci(path, ".wav")) {
        drwav wav;
        if (!drwav_init_memory(&wav, raw, raw_len, NULL)) {
            free(raw);
            df_diag_add(diags, 3, DF_SEV_ERROR, "AUDIO_WAV_INVALID", path, 0,
                        "Input RIFF WAVE stream could not be initialized by dr_wav.");
            return 0;
        }
        if (wav.totalPCMFrameCount == 0 || wav.channels == 0 || wav.sampleRate == 0) {
            drwav_uninit(&wav);
            free(raw);
            df_diag_add(diags, 3, DF_SEV_ERROR, "AUDIO_WAV_EMPTY", path, 0,
                        "Input WAV contains zero PCM frames or invalid format parameters.");
            return 0;
        }
        size_t total_samples = (size_t)wav.totalPCMFrameCount * (size_t)wav.channels;
        int16_t *pcm = (int16_t *)malloc(total_samples * sizeof(int16_t));
        if (!pcm) {
            drwav_uninit(&wav);
            free(raw);
            df_diag_add(diags, 3, DF_SEV_ERROR, "AUDIO_OOM", path, 0, "Out of memory decoding WAV.");
            return 0;
        }
        drwav_uint64 got = drwav_read_pcm_frames_s16(&wav, wav.totalPCMFrameCount, pcm);
        out_pcm->samples = pcm;
        out_pcm->frame_count = (size_t)got;
        out_pcm->sample_rate = wav.sampleRate;
        out_pcm->channels = (uint16_t)wav.channels;
        drwav_uninit(&wav);
        scan_wav_smpl_loop(raw, raw_len, out_pcm);
        free(raw);
        if (out_pcm->frame_count == 0 || !normalize_decoded_channels(out_pcm)) {
            df_audio_pcm_free(out_pcm);
            df_diag_add(diags, 3, DF_SEV_ERROR, "AUDIO_WAV_DECODE_FAILED", path, 0,
                        "WAV frame decoding produced zero usable PCM frames.");
            return 0;
        }
        return 1;
    }

    if ((raw_len >= 4 && memcmp(raw, "fLaC", 4) == 0) || has_ext_ci(path, ".flac")) {
        unsigned int ch = 0;
        unsigned int rate = 0;
        drflac_uint64 frames = 0;
        drflac_int16 *decoded = drflac_open_memory_and_read_pcm_frames_s16(raw, raw_len, &ch, &rate, &frames, NULL);
        free(raw);
        if (!decoded || frames == 0 || ch == 0 || rate == 0) {
            if (decoded) drflac_free(decoded, NULL);
            df_diag_add(diags, 3, DF_SEV_ERROR, "AUDIO_FLAC_INVALID", path, 0,
                        "Could not decode FLAC stream.");
            return 0;
        }
        size_t bytes_pcm = (size_t)frames * (size_t)ch * sizeof(int16_t);
        int16_t *copy = (int16_t *)malloc(bytes_pcm);
        if (!copy) {
            drflac_free(decoded, NULL);
            df_diag_add(diags, 3, DF_SEV_ERROR, "AUDIO_OOM", path, 0, "Out of memory copying FLAC PCM.");
            return 0;
        }
        memcpy(copy, decoded, bytes_pcm);
        drflac_free(decoded, NULL);
        out_pcm->samples = copy;
        out_pcm->frame_count = (size_t)frames;
        out_pcm->sample_rate = (uint32_t)rate;
        out_pcm->channels = (uint16_t)ch;
        if (!normalize_decoded_channels(out_pcm)) {
            df_audio_pcm_free(out_pcm);
            df_diag_add(diags, 3, DF_SEV_ERROR, "AUDIO_FLAC_CHANNELS", path, 0,
                        "Could not normalize FLAC channel layout.");
            return 0;
        }
        return 1;
    }

    if ((raw_len >= 4 && memcmp(raw, "OggS", 4) == 0) || has_ext_ci(path, ".ogg")) {
        int ch = 0;
        int rate = 0;
        short *decoded = NULL;
        int frames = stb_vorbis_decode_memory(raw, (int)raw_len, &ch, &rate, &decoded);
        free(raw);
        if (frames <= 0 || ch <= 0 || rate <= 0 || !decoded) {
            free(decoded);
            df_diag_add(diags, 3, DF_SEV_ERROR, "AUDIO_OGG_INVALID", path, 0,
                        "Could not decode Ogg Vorbis stream.");
            return 0;
        }
        out_pcm->samples = (int16_t *)decoded;
        out_pcm->frame_count = (size_t)frames;
        out_pcm->sample_rate = (uint32_t)rate;
        out_pcm->channels = (uint16_t)ch;
        if (!normalize_decoded_channels(out_pcm)) {
            df_audio_pcm_free(out_pcm);
            df_diag_add(diags, 3, DF_SEV_ERROR, "AUDIO_OGG_CHANNELS", path, 0,
                        "Could not normalize Ogg Vorbis channel layout.");
            return 0;
        }
        return 1;
    }

    free(raw);
    df_diag_add(diags, 3, DF_SEV_ERROR, "AUDIO_UNSUPPORTED_CONTAINER", path, 0,
                "Unsupported audio container (expected RIFF WAVE, FLAC, or Ogg Vorbis).");
    return 0;
}
