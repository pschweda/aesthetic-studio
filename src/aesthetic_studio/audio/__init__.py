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
from aesthetic_studio.audio.energy import (
    AudioEnergyEnvelope,
    AudioEnergyError,
    AudioEnergyPoint,
    analyze_audio_energy,
)
from aesthetic_studio.audio.music import (
    MusicIntegrationError,
    create_soundtrack_track,
    load_music_asset,
)
from aesthetic_studio.audio.sync import SyncCut, SyncPlanningError, plan_sync_cuts
from aesthetic_studio.audio.visual import (
    AudioVisualAnalysis,
    AudioVisualAnalysisError,
    analyze_audio_visuals,
)

__all__ = [
    "AUDIO_ANALYSIS_SCHEMA_VERSION",
    "AudioAnalysis",
    "AudioAnalysisDependencyError",
    "AudioAnalysisFileError",
    "AudioAnalysisValidationError",
    "AudioDetectionError",
    "AudioEnergyEnvelope",
    "AudioEnergyError",
    "AudioEnergyPoint",
    "AudioVisualAnalysis",
    "AudioVisualAnalysisError",
    "MusicIntegrationError",
    "SyncCut",
    "SyncEvent",
    "SyncEventSource",
    "SyncEventType",
    "SyncPlanningError",
    "analyze_audio_energy",
    "analyze_audio_file",
    "analyze_audio_visuals",
    "create_soundtrack_track",
    "load_music_asset",
    "plan_sync_cuts",
]
