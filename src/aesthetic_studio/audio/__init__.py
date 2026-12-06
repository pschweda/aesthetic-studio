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
from aesthetic_studio.audio.energy import (\n    AudioEnergyEnvelope,\n    AudioEnergyError,\n    AudioEnergyPoint,\n    analyze_audio_energy,\n)\nfrom aesthetic_studio.audio.detection import (
    AudioAnalysisDependencyError,
    AudioDetectionError,
    analyze_audio_file,
)
from aesthetic_studio.audio.music import (
    MusicIntegrationError,
    create_soundtrack_track,
    load_music_asset,
)
from aesthetic_studio.audio.sync import SyncCut, SyncPlanningError, plan_sync_cuts

__all__ = [
    "AUDIO_ANALYSIS_SCHEMA_VERSION",
    "AudioAnalysis",
    "AudioAnalysisDependencyError",
    "AudioAnalysisFileError",
    "AudioAnalysisValidationError",
    "AudioDetectionError",\n    "AudioEnergyEnvelope",\n    "AudioEnergyError",\n    "AudioEnergyPoint",
    "MusicIntegrationError",
    "SyncCut",
    "SyncEvent",
    "SyncEventSource",
    "SyncEventType",
    "SyncPlanningError",
    "analyze_audio_energy",\n    "analyze_audio_file",
    "create_soundtrack_track",
    "load_music_asset",
    "plan_sync_cuts",
]
