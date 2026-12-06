"""Optional, normalized short-time RMS energy analysis for audio tracks."""

from __future__ import annotations

import importlib
import math
from dataclasses import dataclass
from pathlib import Path
from typing import Any


class AudioEnergyError(RuntimeError):
    """Raised when an audio energy envelope cannot be computed."""


@dataclass(frozen=True, slots=True)
class AudioEnergyPoint:
    """Relative RMS energy at a timestamp in the source audio."""

    time_seconds: float
    energy: float

    def __post_init__(self) -> None:
        for name, value in (("time_seconds", self.time_seconds), ("energy", self.energy)):
            if isinstance(value, bool) or not isinstance(value, (int, float)):
                raise ValueError(f"{name} must be a number.")
            if not math.isfinite(value):
                raise ValueError(f"{name} must be finite.")
        if self.time_seconds < 0:
            raise ValueError("time_seconds must be non-negative.")
        if not 0 <= self.energy <= 1:
            raise ValueError("energy must be between 0 and 1.")


@dataclass(frozen=True, slots=True)
class AudioEnergyEnvelope:
    """Track-relative RMS energy samples, independent of the visual timeline."""

    source_path: str
    duration_seconds: float
    points: tuple[AudioEnergyPoint, ...]
    hop_length: int

    def __post_init__(self) -> None:
        if not isinstance(self.source_path, str) or not self.source_path.strip():
            raise ValueError("source_path must be a non-empty string.")
        if (
            isinstance(self.duration_seconds, bool)
            or not isinstance(self.duration_seconds, (int, float))
            or not math.isfinite(self.duration_seconds)
            or self.duration_seconds <= 0
        ):
            raise ValueError("duration_seconds must be finite and greater than zero.")
        if (
            isinstance(self.hop_length, bool)
            or not isinstance(self.hop_length, int)
            or self.hop_length <= 0
        ):
            raise ValueError("hop_length must be a positive integer.")
        if not isinstance(self.points, tuple) or not all(
            isinstance(point, AudioEnergyPoint) for point in self.points
        ):
            raise ValueError("points must be a tuple of AudioEnergyPoint instances.")
        previous_time = -1.0
        for point in self.points:
            if point.time_seconds > self.duration_seconds:
                raise ValueError("Energy timestamps cannot exceed the audio duration.")
            if point.time_seconds <= previous_time:
                raise ValueError("Energy timestamps must be strictly increasing.")
            previous_time = point.time_seconds


def _load_librosa() -> Any:
    try:
        return importlib.import_module("librosa")
    except ImportError as exc:
        raise AudioEnergyError(
            "Audio energy analysis requires the optional audio-analysis dependency. "
            'Install it with: python -m pip install -e ".[audio-analysis]"'
        ) from exc


def analyze_audio_energy(
    path: str | Path,
    *,
    hop_length: int = 512,
    frame_length: int = 2048,
) -> AudioEnergyEnvelope:
    """Compute a track-relative RMS energy envelope using librosa.

    Energy is normalized to the strongest RMS frame in this track. It is useful
    for relative visual emphasis, not calibrated loudness or cross-track comparison.
    """
    if (
        isinstance(hop_length, bool)
        or not isinstance(hop_length, int)
        or hop_length <= 0
    ):
        raise AudioEnergyError("hop_length must be a positive integer.")
    if (
        isinstance(frame_length, bool)
        or not isinstance(frame_length, int)
        or frame_length <= 0
        or frame_length < hop_length
    ):
        raise AudioEnergyError(
            "frame_length must be an integer at least as large as hop_length."
        )

    source = Path(path).expanduser()
    if not source.is_file():
        raise AudioEnergyError(f"Audio file does not exist or is not a file: {source}")

    librosa = _load_librosa()
    try:
        waveform, sample_rate = librosa.load(str(source), sr=None, mono=True)
        if (
            isinstance(sample_rate, bool)
            or not isinstance(sample_rate, int)
            or sample_rate <= 0
        ):
            raise AudioEnergyError("The audio decoder returned an invalid sample rate.")
        sample_count = len(waveform)
        if sample_count <= 0:
            raise AudioEnergyError("The audio file contains no decodable samples.")
        duration = sample_count / sample_rate
        rms_result = librosa.feature.rms(
            y=waveform,
            frame_length=frame_length,
            hop_length=hop_length,
            center=True,
        )
        values = [float(value) for value in rms_result[0]]
        if not values or any(not math.isfinite(value) or value < 0 for value in values):
            raise AudioEnergyError("The audio decoder returned invalid RMS energy values.")
        peak = max(values, default=0.0)
        times = librosa.frames_to_time(
            range(len(values)),
            sr=sample_rate,
            hop_length=hop_length,
        )
        points = tuple(
            AudioEnergyPoint(
                time_seconds=float(timestamp),
                energy=(value / peak if peak > 0 else 0.0),
            )
            for timestamp, value in zip(times, values, strict=True)
            if math.isfinite(float(timestamp)) and 0 <= float(timestamp) <= duration
        )
    except AudioEnergyError:
        raise
    except Exception as exc:
        raise AudioEnergyError(f"Could not analyze audio energy for {source}: {exc}") from exc

    return AudioEnergyEnvelope(
        source_path=str(source),
        duration_seconds=duration,
        points=points,
        hop_length=hop_length,
    )
