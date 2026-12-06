"""Optional beat and onset detection backed by librosa."""

from __future__ import annotations

import importlib
import math
import uuid
from pathlib import Path
from typing import Any

from aesthetic_studio.audio.analysis import (
    AudioAnalysis,
    SyncEvent,
    SyncEventType,
)

_EVENT_NAMESPACE = uuid.UUID("0db90b3c-c2f1-4b2d-9e90-0c857f3d9b21")


class AudioAnalysisDependencyError(RuntimeError):
    """Raised when the optional audio-analysis dependency is unavailable."""


class AudioDetectionError(RuntimeError):
    """Raised when an audio file cannot be analyzed."""


def _load_librosa() -> Any:
    try:
        return importlib.import_module("librosa")
    except ImportError as exc:
        raise AudioAnalysisDependencyError(
            "Beat and onset detection requires the optional audio-analysis "
            'dependencies. Install them with: python -m pip install -e ".[audio-analysis]"'
        ) from exc


def _as_scalar(value: Any) -> float:
    """Convert scalar-like library values, including one-element arrays."""
    if hasattr(value, "item"):
        value = value.item()
    return float(value)


def _event_id(source_path: str, event_type: SyncEventType, time_seconds: float) -> str:
    identity = f"{source_path}|{event_type.value}|{time_seconds:.9f}"
    return str(uuid.uuid5(_EVENT_NAMESPACE, identity))


def analyze_audio_file(
    path: str | Path,
    *,
    hop_length: int = 512,
) -> AudioAnalysis:
    """Detect beat positions and percussive onsets in an audio file.

    Beat and onset timestamps are returned as editable SyncEvent records. This
    first detector does not infer downbeats or calibrated confidence scores.
    """
    if isinstance(hop_length, bool) or not isinstance(hop_length, int) or hop_length <= 0:
        raise AudioDetectionError("hop_length must be a positive integer.")

    source = Path(path).expanduser()
    if not source.is_file():
        raise AudioDetectionError(f"Audio file does not exist or is not a file: {source}")

    librosa = _load_librosa()
    try:
        waveform, sample_rate = librosa.load(str(source), sr=None, mono=True)
        if not isinstance(sample_rate, int) or sample_rate <= 0:
            raise AudioDetectionError("The audio decoder returned an invalid sample rate.")
        sample_count = len(waveform)
        if sample_count <= 0:
            raise AudioDetectionError("The audio file contains no decodable samples.")

        duration = sample_count / sample_rate
        tempo, beat_frames = librosa.beat.beat_track(
            y=waveform,
            sr=sample_rate,
            hop_length=hop_length,
            trim=False,
        )
        onset_envelope = librosa.onset.onset_strength(
            y=waveform,
            sr=sample_rate,
            hop_length=hop_length,
        )
        onset_frames = librosa.onset.onset_detect(
            onset_envelope=onset_envelope,
            sr=sample_rate,
            hop_length=hop_length,
            backtrack=False,
        )
        beat_times = librosa.frames_to_time(
            beat_frames,
            sr=sample_rate,
            hop_length=hop_length,
        )
        onset_times = librosa.frames_to_time(
            onset_frames,
            sr=sample_rate,
            hop_length=hop_length,
        )
        tempo_bpm = _as_scalar(tempo)
    except AudioDetectionError:
        raise
    except Exception as exc:
        raise AudioDetectionError(f"Could not analyze audio file {source}: {exc}") from exc

    envelope_values = list(onset_envelope)
    peak_strength = max((float(value) for value in envelope_values), default=0.0)

    def strength_at(time_seconds: float) -> float:
        if not envelope_values or peak_strength <= 0:
            return 0.0
        frame = round(time_seconds * sample_rate / hop_length)
        frame = min(max(frame, 0), len(envelope_values) - 1)
        value = max(0.0, float(envelope_values[frame]))
        return min(1.0, value / peak_strength)

    source_path = str(source)
    events: list[SyncEvent] = []
    for event_type, timestamps in (
        (SyncEventType.BEAT, beat_times),
        (SyncEventType.ONSET, onset_times),
    ):
        for timestamp in timestamps:
            time_seconds = float(timestamp)
            if not math.isfinite(time_seconds) or time_seconds < 0 or time_seconds > duration:
                continue
            events.append(
                SyncEvent(
                    time_seconds=time_seconds,
                    event_type=event_type,
                    event_id=_event_id(source_path, event_type, time_seconds),
                    strength=strength_at(time_seconds),
                )
            )

    events.sort(key=lambda event: (event.time_seconds, event.event_type.value))
    return AudioAnalysis(
        source_path=source_path,
        duration_seconds=duration,
        events=events,
        tempo_bpm=tempo_bpm if math.isfinite(tempo_bpm) and tempo_bpm > 0 else None,
        analysis_method="librosa.beat_track+onset_detect",
    )
