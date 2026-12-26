/* df_audio_ext.h -- Extended Wwise v113 (.wem + .bnk) compiler, decoder, and
 * topological HIRC verifier contracts for DOOM 2016 (build 13954591).
 */
#ifndef DF_AUDIO_EXT_H
#define DF_AUDIO_EXT_H

#include "../df_cook.h"

#ifdef __cplusplus
extern "C" {
#endif

#define DF_WWISE_BANK_VERSION_2016 113u        /* 0x71 */
#define DF_WWISE_PROJECT_ID_2016   0x000002C1u /* DOOM 2016 project ID */
#define DF_WWISE_BUS_WORLD_SFX     0x9B8E862Fu /* Init.bnk World SFX bus */

#define DF_WEM_FMT_PCM             0x0001u
#define DF_WEM_FMT_WWISE_IMA       0x0002u
#define DF_WEM_FMT_EXTENSIBLE      0xFFFEu

#define DF_HIRC_SOUND              2u
#define DF_HIRC_ACTION             3u
#define DF_HIRC_EVENT              4u
#define DF_HIRC_RANSEQ_CNTR        5u
#define DF_HIRC_SWITCH_CNTR        6u
#define DF_HIRC_ACTOR_MIXER        7u
#define DF_HIRC_LAYER_CNTR         9u
#define DF_HIRC_ATTENUATION        14u
#define DF_HIRC_FX_CUSTOM          19u
#define DF_HIRC_ENVELOPE           22u

typedef struct df_audio_pcm_s {
    int16_t *samples;      /* interleaved signed 16-bit PCM */
    size_t frame_count;    /* samples per channel */
    uint32_t sample_rate;  /* Hz, e.g. 48000 or 44100 */
    uint16_t channels;     /* 1..6 */
    int has_loop;          /* 1 if source WAV carried an smpl loop */
    uint32_t loop_start;   /* inclusive frame index */
    uint32_t loop_end;     /* inclusive frame index */
} df_audio_pcm_t;

typedef struct df_cook_wem_ext_req_s {
    const char *input_path;
    const char *out_wem_path;
    int use_pcm16;              /* 0 = 0x0002 4-bit IMA ADPCM, 1 = PCM16 */
    uint16_t pcm16_format_tag;  /* 0 or 0xFFFE = F-701 WAVEFORMATEXTENSIBLE, 0x0001 = PCM */
    uint32_t channel_mask;      /* 0 = automatic Wwise speaker mask */
    int force_mono;             /* 1 = average stereo to mono per F-701 */
    int loop_enabled;
    uint32_t loop_start_frame;
    uint32_t loop_end_frame;    /* 0 = frame_count - 1 */
} df_cook_wem_ext_req_t;

typedef struct df_wem_info_s {
    uint16_t format_tag;
    uint16_t channels;
    uint32_t sample_rate;
    uint32_t avg_bytes_per_sec;
    uint16_t block_align;
    uint16_t bits_per_sample;
    uint16_t cb_size;
    uint16_t valid_bits_per_sample;
    uint32_t channel_mask;
    uint32_t fmt_chunk_size;
    uint32_t data_offset;
    uint32_t data_size;
    int has_smpl_loop;
    uint32_t loop_start;
    uint32_t loop_end;
} df_wem_info_t;

typedef struct df_bnk_info_s {
    uint32_t bkhd_version;
    uint32_t bank_id;
    uint32_t project_id;
    int has_didx;
    int has_data;
    int has_hirc;
    int has_stid;
    uint32_t didx_count;
    uint32_t data_payload_offset;
    uint32_t hirc_count;
    uint32_t count_attenuation;
    uint32_t count_sound;
    uint32_t count_ranseq;
    uint32_t count_actor_mixer;
    uint32_t count_action;
    uint32_t count_event;
    char stid_name[256];
} df_bnk_info_t;

/* Lowercase ASCII 32-bit Wwise FNV-1 hash (offset 2166136261, prime 16777619). */
uint32_t df_audio_fnv1_32(const char *name);

/* Default Wwise v113 speaker bitmask for 1, 2, 3, 4, or 6 channels (0 if unsupported). */
uint32_t df_audio_default_channel_mask(uint16_t channels);

/* Decode .wav, .flac, or .ogg into interleaved 16-bit signed PCM. */
int df_audio_decode_file(const char *path, df_audio_pcm_t *out_pcm, df_diag_list_t *diags);
void df_audio_pcm_free(df_audio_pcm_t *pcm);

/* Encode PCM buffer or audio file into a Wwise .wem stream. */
int df_cook_wem_from_pcm(const df_audio_pcm_t *pcm, const df_cook_wem_ext_req_t *req,
                         uint8_t **out_bytes, size_t *out_len, df_diag_list_t *diags);
int df_cook_wem_ex(const df_cook_wem_ext_req_t *req, df_diag_list_t *diags);

/* Parse and decode a cooked .wem (0x0002 Wwise IMA ADPCM or 0x0001/0xFFFE PCM16). */
int df_inspect_wem_bytes(const uint8_t *bytes, size_t len, df_wem_info_t *out_info, df_diag_list_t *diags);
int df_decode_wem_bytes(const uint8_t *bytes, size_t len, df_audio_pcm_t *out_pcm, df_diag_list_t *diags);

/* Inspect and verify a Wwise v113 .bnk (BKHD v113, 16-byte DIDX/DATA alignment, STID,
 * strict post-order topological HIRC ordering, and zero Play -> CAkActorMixer edges). */
int df_validate_hirc_v113(const uint8_t *payload, size_t len, df_bnk_info_t *io_info, df_diag_list_t *diags);
int df_inspect_soundbank_bytes(const uint8_t *bytes, size_t len, df_bnk_info_t *out_info, df_diag_list_t *diags);
int df_inspect_soundbank_file(const char *bnk_path, df_bnk_info_t *out_info, df_diag_list_t *diags);

#ifdef __cplusplus
}
#endif

#endif /* DF_AUDIO_EXT_H */
