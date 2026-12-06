"""Single-decode analysis for soundtrack-reactive visual rendering."""

from __future__ import annotations

import math
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from aesthetic_studio.audio.analysis import AudioAnalysis, SyncEvent, SyncEventType
from aesthetic_studio.audio.detection import (
    AudioAnalysisDependencyError,
    _as_scalar,
    _event_id,
    _load_librosa,
)
from aesthetic_studio.audio.energy import (
    AudioEnergyEnvelope,
    AudioEnergyPoint,
)


class AudioVisualAnalysisError(RuntimeError):
    """Raised when combined soundtrack energy and event analysis fails."""


@dataclass(frozen=True, slots=True)
class AudioVisualAnalysis:
    """RMS energy and beat/onset events derived from one decoded waveform."""

    energy: AudioEnergyEnvelope
    sync: AudioAnalysis

    def __post_init__(self) -> None:
        if not isinstance(self.energy, AudioEnergyEnvelope):
            raise ValueError("energy must be an AudioEnergyEnvelope.")
        if not isinstance(self.sync, AudioAnalysis):
            raise ValueError("sync must be an AudioAnalysis.")
        if self.energy.source_path != self.sync.source_path:
            raise ValueError("Energy and synchronization analysis must use the same source.")
        if not math.isclose(
            self.energy.duration_seconds, self.sync.duration_seconds, abs_tol=1e-9
        ):
            raise ValueError("Energy and synchronization analysis durations must match.")


def analyze_audio_visuals(
    path: str | Path,
    *,
    hop_length: int = 512,
    frame_length: int = 2048,
) -> AudioVisualAnalysis:
    """Compute relative RMS energy and beat/onset events with one audio decode."""
    if isinstance(hop_length, bool) or not isinstance(hop_length, int) or hop_length <= 0:
        raise AudioVisualAnalysisError("hop_length must be a positive integer.")
    if (
        isinstance(frame_length, bool)
        or not isinstance(frame_length, int)
        or frame_length < hop_length
    ):
        raise AudioVisualAnalysisError(
            "frame_length must be an integer at least as large as hop_length."
        )

    source = Path(path).expanduser()
    if not source.is_file():
        raise AudioVisualAnalysisError(
            f"Audio file does not exist or is not a file: {source}"
        )

    librosa = _load_librosa()
    try:
        waveform, sample_rate = librosa.load(str(source), sr=None, mono=True)
        if (
            isinstance(sample_rate, bool)
            or not isinstance(sample_rate, int)
            or sample_rate <= 0
        ):
            raise AudioVisualAnalysisError(
                "The audio decoder returned an invalid sample rate."
            )
        sample_count = len(waveform)
        if sample_count <= 0:
            raise AudioVisualAnalysisError(
                "The audio file contains no decodable samples."
            )
        duration = sample_count / sample_rate

        rms_result = librosa.feature.rms(
            y=waveform,
            frame_length=frame_length,
            hop_length=hop_length,
            center=True,
        )
        rms_values = [float(value) for value in rms_result[0]]
        if not rms_values or any(
            not math.isfinite(value) or value < 0 for value in rms_values
        ):
            raise AudioVisualAnalysisError(
                "The audio decoder returned invalid RMS energy values."
            )
        rms_peak = max(rms_values, default=0.0)
        rms_times = librosa.frames_to_time(
            range(len(rms_values)), sr=sample_rate, hop_length=hop_length
        )
        energy_points = tuple(
            AudioEnergyPoint(
                time_seconds=float(timestamp),
                energy=value / rms_peak if rms_peak > 0 else 0.0,
            )
            for timestamp, value in zip(rms_times, rms_values, strict=True)
            if math.isfinite(float(timestamp)) and 0 <= float(timestamp) <= duration
        )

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
            beat_frames, sr=sample_rate, hop_length=hop_length
        )
        onset_times = librosa.frames_to_time(
            onset_frames, sr=sample_rate, hop_length=hop_length
        )
        tempo_bpm = _as_scalar(tempo)
    except AudioVisualAnalysisError:
        raise
    except Exception as exc:
        raise AudioVisualAnalysisError(
            f"Could not analyze soundtrack for visual response {source}: {exc}"
        ) from exc

    envelope_values = [float(value) for value in onset_envelope]
    if any(not math.isfinite(value) or value < 0 for value in envelope_values):
        raise AudioVisualAnalysisError("The detector returned invalid onset strengths.")
    onset_peak = max(envelope_values, default=0.0)

    def event_strength(timestamp: float) -> float:
        if not envelope_values or onset_peak <= 0:
            return 0.0
        frame = round(timestamp * sample_rate / hop_length)
        frame = min(max(frame, 0), len(envelope_values) - 1)
        return min(1.0, max(0.0, envelope_values[frame]) / onset_peak)

    source_path = str(source)
    events: list[SyncEvent] = []
    for event_type, timestamps in (
        (SyncEventType.BEAT, beat_times),
        (SyncEventType.ONSET, onset_times),
    ):
        for timestamp in timestamps:
            time_seconds = float(timestamp)
            if (
                not math.isfinite(time_seconds)
                or time_seconds < 0
                or time_seconds > duration
            ):
                continue
            events.append(
                SyncEvent(
                    time_seconds=time_seconds,
                    event_type=event_type,
                    event_id=_event_id(source_path, event_type, time_seconds),
                    strength=event_strength(time_seconds),
                )
            )
    events.sort(key=lambda event: (event.time_seconds, event.event_type.value))

    return AudioVisualAnalysis(
        energy=AudioEnergyEnvelope(
            source_path=source_path,
            duration_seconds=duration,
            points=energy_points,
            hop_length=hop_length,
        ),
        sync=AudioAnalysis(
            source_path=source_path,
            duration_seconds=duration,
            events=events,
            tempo_bpm=(
                tempo_bpm
                if math.isfinite(tempo_bpm) and tempo_bpm > 0
                else None
            ),
            analysis_method="librosa.rms+beat_track+onset_detect",
        ),
    )
