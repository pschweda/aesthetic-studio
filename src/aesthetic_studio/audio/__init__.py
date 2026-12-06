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
from aesthetic_studio.audio.detection import (
    AudioAnalysisDependencyError,
    AudioDetectionError,
    analyze_audio_file,
)
from aesthetic_studio.audio.music import (
    MusicIntegrationError,
    create_soundtrack_track,
    load_music_asset,
)

__all__ = [
    "AUDIO_ANALYSIS_SCHEMA_VERSION",
    "AudioAnalysis",
    "AudioAnalysisDependencyError",
    "AudioAnalysisFileError",
    "AudioAnalysisValidationError",
    "AudioDetectionError",
    "MusicIntegrationError",
    "SyncEvent",
    "SyncEventSource",
    "SyncEventType",
    "analyze_audio_file",
    "create_soundtrack_track",
    "load_music_asset",
]
