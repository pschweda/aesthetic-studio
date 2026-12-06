"""Audio integration and synchronization primitives."""

from aesthetic_studio.audio.analysis import (
    AUDIO_ANALYSIS_SCHEMA_VERSION,
    AudioAnalysis,
    AudioAnalysisFileError,
    AudioAnalysisValidationError,
    SyncEvent,
    SyncEventSource,
    SyncEventType,
)
from aesthetic_studio.audio.music import (
    MusicIntegrationError,
    create_soundtrack_track,
    load_music_asset,
)

__all__ = [
    "AUDIO_ANALYSIS_SCHEMA_VERSION",
    "AudioAnalysis",
    "AudioAnalysisFileError",
    "AudioAnalysisValidationError",
    "MusicIntegrationError",
    "SyncEvent",
    "SyncEventSource",
    "SyncEventType",
    "create_soundtrack_track",
    "load_music_asset",
]
