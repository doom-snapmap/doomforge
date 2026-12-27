"""Strict DOOM Eternal v23/v135 audio graph recovery."""

from mounts.doom_eternal.eternal.read.audio.graph import ACTION_PLAY, ACTION_STOP, ACTION_STOP_GAME_OBJECT, HIRC_ACTOR_MIXER, HIRC_ACTION, HIRC_EVENT, HIRC_RANDOM_SEQUENCE, HIRC_SOUND, HIRC_SWITCH, METADATA_VERSION, SILENCE_SOURCE_PLUGIN, SINE_SOURCE_PLUGIN, WWISE_BANK_VERSION, EmbeddedBank, EmbeddedBanks, EternalAudioError, HircObject, MetadataEvent, SndMedia, SndRecordOccurrence, SoundMetadata, parse_embedded_hirc_v135, parse_soundmetadata_v23, recover_audio_graph, recover_audio_graph_from_authorities, resolve_snd_media

__all__ = [
    "ACTION_PLAY",
    "ACTION_STOP",
    "ACTION_STOP_GAME_OBJECT",
    "HIRC_ACTOR_MIXER",
    "HIRC_ACTION",
    "HIRC_EVENT",
    "HIRC_RANDOM_SEQUENCE",
    "HIRC_SOUND",
    "HIRC_SWITCH",
    "METADATA_VERSION",
    "SILENCE_SOURCE_PLUGIN",
    "SINE_SOURCE_PLUGIN",
    "WWISE_BANK_VERSION",
    "EmbeddedBank",
    "EmbeddedBanks",
    "EternalAudioError",
    "HircObject",
    "MetadataEvent",
    "SndMedia",
    "SndRecordOccurrence",
    "SoundMetadata",
    "parse_embedded_hirc_v135",
    "parse_soundmetadata_v23",
    "recover_audio_graph",
    "recover_audio_graph_from_authorities",
    "resolve_snd_media",
]
