/* cook_audio_wwise_test.c -- End-to-end verification of zero-Wwise DOOM 2016
 * .wem (4-bit IMA ADPCM 0x0002 + 24-byte WAVEFORMATEXTENSIBLE PCM16 0xFFFE + smpl loop)
 * and Wwise v113 (0x71) .bnk (DIDX/DATA 16-byte alignment, STID, FNV-1 event IDs,
 * post-order topological HIRC, and Play -> CAkActorMixer rejection).
 */
#define WIN32_LEAN_AND_MEAN
#include <windows.h>
#include <math.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#include "cook/df_cook.h"
#include "cook/audio/df_audio_ext.h"

static int g_checks = 0;
static int g_failures = 0;

#define CHECK(cond, msg) do { \
    g_checks++; \
    if (!(cond)) { \
        fprintf(stderr, "FAIL [%s:%d]: %s\n", __FILE__, __LINE__, (msg)); \
        g_failures++; \
    } \
} while (0)

static void remove_dir_recursive(const char *dir)
{
    char pattern[MAX_PATH + 32];
    WIN32_FIND_DATAA fd;
    snprintf(pattern, sizeof(pattern), "%s\\*", dir);
    HANDLE h = FindFirstFileA(pattern, &fd);
    if (h != INVALID_HANDLE_VALUE) {
        do {
            if (strcmp(fd.cFileName, ".") == 0 || strcmp(fd.cFileName, "..") == 0) continue;
            char child[MAX_PATH + 64];
            snprintf(child, sizeof(child), "%s\\%s", dir, fd.cFileName);
            if (fd.dwFileAttributes & FILE_ATTRIBUTE_DIRECTORY) remove_dir_recursive(child);
            else DeleteFileA(child);
        } while (FindNextFileA(h, &fd));
        FindClose(h);
    }
    RemoveDirectoryA(dir);
}

static void put_u16le(uint8_t *p, uint16_t v)
{
    p[0] = (uint8_t)(v & 0xFFu);
    p[1] = (uint8_t)((v >> 8) & 0xFFu);
}

static void put_u32le(uint8_t *p, uint32_t v)
{
    p[0] = (uint8_t)(v & 0xFFu);
    p[1] = (uint8_t)((v >> 8) & 0xFFu);
    p[2] = (uint8_t)((v >> 16) & 0xFFu);
    p[3] = (uint8_t)((v >> 24) & 0xFFu);
}

static int write_synth_sine_wav(const char *path, uint32_t sample_rate, uint16_t channels,
                                size_t frames, double freq_hz, int16_t **out_ref)
{
    size_t pcm_bytes = frames * (size_t)channels * 2u;
    size_t total = 44u + pcm_bytes;
    uint8_t *buf = (uint8_t *)malloc(total);
    int16_t *ref = (int16_t *)malloc(frames * (size_t)channels * sizeof(int16_t));
    if (!buf || !ref) { free(buf); free(ref); return 0; }

    memcpy(buf + 0, "RIFF", 4);
    put_u32le(buf + 4, (uint32_t)(36u + pcm_bytes));
    memcpy(buf + 8, "WAVEfmt ", 8);
    put_u32le(buf + 16, 16u);
    put_u16le(buf + 20, 1u);
    put_u16le(buf + 22, channels);
    put_u32le(buf + 24, sample_rate);
    put_u32le(buf + 28, sample_rate * channels * 2u);
    put_u16le(buf + 32, (uint16_t)(channels * 2u));
    put_u16le(buf + 34, 16u);
    memcpy(buf + 36, "data", 4);
    put_u32le(buf + 40, (uint32_t)pcm_bytes);

    for (size_t i = 0; i < frames; i++) {
        double t = (double)i / (double)sample_rate;
        for (uint16_t c = 0; c < channels; c++) {
            double phase = 6.283185307179586 * freq_hz * (1.0 + 0.25 * (double)c) * t;
            int32_t s = (int32_t)floor(sin(phase) * 14000.0 + 0.5);
            ref[i * channels + c] = (int16_t)s;
            put_u16le(buf + 44u + (i * channels + c) * 2u, (uint16_t)(int16_t)s);
        }
    }

    FILE *f = NULL;
    int ok = (fopen_s(&f, path, "wb") == 0 && f && fwrite(buf, 1, total, f) == total);
    if (f) fclose(f);
    free(buf);
    if (!ok) { free(ref); return 0; }
    if (out_ref) *out_ref = ref; else free(ref);
    return 1;
}

static uint8_t *read_file_bytes(const char *path, size_t *out_len)
{
    FILE *f = NULL;
    if (fopen_s(&f, path, "rb") != 0 || !f) return NULL;
    fseek(f, 0, SEEK_END);
    long sz = ftell(f);
    fseek(f, 0, SEEK_SET);
    uint8_t *buf = (uint8_t *)malloc((size_t)sz);
    if (buf && sz > 0) fread(buf, 1, (size_t)sz, f);
    fclose(f);
    *out_len = (size_t)sz;
    return buf;
}

int main(void)
{
    char tmp_base[MAX_PATH];
    char work_dir[MAX_PATH + 48];
    GetTempPathA(sizeof(tmp_base), tmp_base);
    snprintf(work_dir, sizeof(work_dir), "%sdf_audio_test_%lu", tmp_base, (unsigned long)GetCurrentProcessId());
    remove_dir_recursive(work_dir);
    CreateDirectoryA(work_dir, NULL);

    df_diag_list_t diags;
    df_diag_list_init(&diags);

    /* 1. Verify lowercase 32-bit FNV-1 against attested DOOM 2016 Init.bnk bus IDs. */
    CHECK(df_audio_fnv1_32("UI") == 0x5C770DB7u, "FNV-1('UI') matches DOOM 2016 ui bus 0x5C770DB7");
    CHECK(df_audio_fnv1_32("sfx_npc_foley") == 0xD47036EAu, "FNV-1('sfx_npc_foley') matches 0xD47036EA");
    CHECK(df_audio_fnv1_32("Play_SH_PCM_2D") == 0x42E5B47Bu, "FNV-1 lowercases mixed-case event names");

    /* 2. Synthesize stereo 48 kHz WAV and cook to 0x0002 4-bit Wwise IMA ADPCM .wem with smpl loop. */
    char wav_stereo[MAX_PATH + 64], wav_mono[MAX_PATH + 64];
    char wem_ima[MAX_PATH + 64], wem_pcm[MAX_PATH + 64], bnk_path[MAX_PATH + 64];
    snprintf(wav_stereo, sizeof(wav_stereo), "%s\\fire_shot.wav", work_dir);
    snprintf(wav_mono, sizeof(wav_mono), "%s\\impact_hit.wav", work_dir);
    snprintf(wem_ima, sizeof(wem_ima), "%s\\100001.wem", work_dir);
    snprintf(wem_pcm, sizeof(wem_pcm), "%s\\200002.wem", work_dir);
    snprintf(bnk_path, sizeof(bnk_path), "%s\\modtest0_weapons.bnk", work_dir);

    int16_t *ref_stereo = NULL;
    int16_t *ref_mono = NULL;
    CHECK(write_synth_sine_wav(wav_stereo, 48000u, 2u, 1024u, 440.0, &ref_stereo) == 1, "Synthesized stereo WAV");
    CHECK(write_synth_sine_wav(wav_mono, 48000u, 1u, 600u, 330.0, &ref_mono) == 1, "Synthesized mono WAV");

    df_cook_audio_req_t ima_req = { wav_stereo, wem_ima, 0, 1 };
    CHECK(df_cook_wem(&ima_req, &diags) == 1, "df_cook_wem IMA ADPCM succeeded");

    size_t ima_len = 0;
    uint8_t *ima_bytes = read_file_bytes(wem_ima, &ima_len);
    CHECK(ima_bytes != NULL && ima_len > 64u, "IMA ADPCM .wem written to disk");

    df_wem_info_t ima_info;
    CHECK(df_inspect_wem_bytes(ima_bytes, ima_len, &ima_info, &diags) == 1, "Inspected IMA ADPCM .wem");
    CHECK(ima_info.format_tag == 0x0002u, "IMA ADPCM format_tag == 0x0002");
    CHECK(ima_info.channels == 2u && ima_info.sample_rate == 48000u, "IMA ADPCM stereo 48kHz preserved");
    CHECK(ima_info.block_align == 72u && ima_info.bits_per_sample == 4u, "IMA ADPCM block_align == 36*2, bits == 4");
    CHECK(ima_info.cb_size == 6u && ima_info.fmt_chunk_size == 24u, "IMA ADPCM 24-byte fmt chunk with cbSize=6");
    CHECK(ima_info.channel_mask == 0x03u, "IMA ADPCM stereo channel mask == 0x03");
    CHECK((ima_info.data_offset % 16u) == 0u, "IMA ADPCM data payload is 16-byte aligned");
    CHECK(ima_info.has_smpl_loop == 1 && ima_info.loop_end == 1023u, "IMA ADPCM smpl loop chunk present");

    df_audio_pcm_t dec_ima;
    CHECK(df_decode_wem_bytes(ima_bytes, ima_len, &dec_ima, &diags) == 1, "Decoded IMA ADPCM .wem back to PCM16");
    CHECK(dec_ima.frame_count == 1024u && dec_ima.channels == 2u, "Decoded IMA frame count matches 1024");
    double sq_err = 0.0;
    for (size_t i = 0; i < 1024u * 2u; i++) {
        double d = (double)dec_ima.samples[i] - (double)ref_stereo[i];
        sq_err += d * d;
    }
    double rmse = sqrt(sq_err / (double)(1024u * 2u));
    CHECK(rmse < 600.0, "IMA ADPCM 440Hz sine round-trip RMSE is low (< 600 LSB)");
    df_audio_pcm_free(&dec_ima);
    free(ima_bytes);

    /* 3. Cook mono WAV to 24-byte WAVEFORMATEXTENSIBLE PCM16 .wem (per F-701) and verify lossless decode. */
    df_cook_audio_req_t pcm_req = { wav_mono, wem_pcm, 1, 0 };
    CHECK(df_cook_wem(&pcm_req, &diags) == 1, "df_cook_wem PCM16 succeeded");

    size_t pcm_len = 0;
    uint8_t *pcm_bytes = read_file_bytes(wem_pcm, &pcm_len);
    df_wem_info_t pcm_info;
    CHECK(df_inspect_wem_bytes(pcm_bytes, pcm_len, &pcm_info, &diags) == 1, "Inspected PCM16 .wem");
    CHECK(pcm_info.format_tag == 0xFFFEu, "PCM16 uses 0xFFFE WAVEFORMATEXTENSIBLE per F-701");
    CHECK(pcm_info.fmt_chunk_size == 24u && pcm_info.cb_size == 6u, "PCM16 fmt is 24 bytes with cbSize=6");
    CHECK(pcm_info.valid_bits_per_sample == 0u, "PCM16 uValidBitsPerSample == 0 per F-701");
    CHECK((pcm_info.data_offset % 16u) == 0u, "PCM16 data payload is 16-byte aligned");

    df_audio_pcm_t dec_pcm;
    CHECK(df_decode_wem_bytes(pcm_bytes, pcm_len, &dec_pcm, &diags) == 1, "Decoded PCM16 .wem");
    CHECK(dec_pcm.frame_count == 600u && memcmp(dec_pcm.samples, ref_mono, 600u * sizeof(int16_t)) == 0,
          "PCM16 .wem round-trip is bit-exact");
    df_audio_pcm_free(&dec_pcm);
    free(pcm_bytes);
    free(ref_stereo);
    free(ref_mono);

    /* 4. Compile Wwise v113 .bnk with embedded DIDX/DATA, multi-variation event + 3D attenuated event. */
    df_cook_bnk_event_t events[3] = {
        { "Play_ModTest0_Weapon_Fire", wem_ima, 200002u, -1.5f, 2400.0f },
        { "play_modtest0_weapon_fire", wem_pcm, 100001u, -2.0f, 2400.0f },
        { "Play_ModTest0_UI_Confirm",  wem_pcm, 100001u,  0.0f,    0.0f }
    };
    df_cook_bnk_req_t bnk_req = { "ModTest0_Weapons", bnk_path, events, 3u, 1 };
    CHECK(df_cook_soundbank(&bnk_req, &diags) == 1, "df_cook_soundbank v113 succeeded");

    df_bnk_info_t binfo;
    CHECK(df_inspect_soundbank_file(bnk_path, &binfo, &diags) == 1, "df_inspect_soundbank_file passed");
    CHECK(binfo.bkhd_version == 113u, "BKHD version == 113 (0x71)");
    CHECK(binfo.bank_id == df_audio_fnv1_32("modtest0_weapons"), "BKHD bank_id == FNV-1(lowercase(bank_name))");
    CHECK(binfo.has_didx && binfo.didx_count == 2u, "DIDX deduplicated and sorted 2 unique WEM streams");
    CHECK(binfo.has_data && (binfo.data_payload_offset % 16u) == 0u, "DATA payload starts on 16-byte boundary");
    CHECK(binfo.has_stid && strcmp(binfo.stid_name, "modtest0_weapons") == 0, "STID records lowercase bank stem");
    CHECK(binfo.count_attenuation == 2u && binfo.count_sound == 3u &&
          binfo.count_ranseq == 2u && binfo.count_actor_mixer == 1u &&
          binfo.count_action == 2u && binfo.count_event == 2u,
          "HIRC contains expected Attenuation, Sound, RanSeqCntr, ActorMixer, Action, and Event counts");

    /* 5. Verify negative gate: a Play CAkAction targeting a type-7 CAkActorMixer is rejected. */
    uint8_t bad_hirc[64];
    memset(bad_hirc, 0, sizeof(bad_hirc));
    put_u32le(bad_hirc + 0, 2u); /* 2 objects */
    /* Obj 0: CAkActorMixer (type 7) id=0x11111111, minimal 28-byte body (0 children) */
    bad_hirc[4] = 7u;
    put_u32le(bad_hirc + 5, 28u);
    put_u32le(bad_hirc + 9, 0x11111111u);
    bad_hirc[9 + 18] = 0xC0u; /* 2D positioning */
    /* Obj 1: CAkAction Play (type 3, 0x0403) targeting 0x11111111 (ActorMixer!) */
    size_t off2 = 9u + 28u;
    bad_hirc[off2] = 3u;
    put_u32le(bad_hirc + off2 + 1u, 18u);
    put_u32le(bad_hirc + off2 + 5u, 0x22222222u);
    put_u16le(bad_hirc + off2 + 9u, 0x0403u);
    put_u32le(bad_hirc + off2 + 11u, 0x11111111u);
    df_diag_list_t neg_diags;
    df_diag_list_init(&neg_diags);
    CHECK(df_validate_hirc_v113(bad_hirc, off2 + 5u + 18u, NULL, &neg_diags) == 0,
          "Validator rejects Play action targeting type-7 CAkActorMixer");
    CHECK(neg_diags.error_count >= 1u, "Structured error diagnostic emitted for Play -> CAkActorMixer");
    df_diag_list_free(&neg_diags);

    df_diag_list_free(&diags);
    remove_dir_recursive(work_dir);
    printf("cook_audio_wwise_test: %d check(s), %d failure(s)\n", g_checks, g_failures);
    return g_failures ? 1 : 0;
}
