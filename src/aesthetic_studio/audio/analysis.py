"""Serializable, editable timing events produced by audio analysis."""

from __future__ import annotations

import json
import math
import os
import tempfile
import uuid
from dataclasses import asdict, dataclass, field
from enum import StrEnum
from pathlib import Path
from typing import Any

AUDIO_ANALYSIS_SCHEMA_VERSION = 1


class AudioAnalysisValidationError(ValueError):
    """Raised when audio-analysis metadata or sync events are invalid."""


class AudioAnalysisFileError(RuntimeError):
    """Raised when an audio-analysis document cannot be read or written."""


class SyncEventType(StrEnum):
    """Musical or lyric event categories that can drive visual synchronization."""

    BEAT = "beat"
    DOWNBEAT = "downbeat"
    ONSET = "onset"
    LYRIC_WORD = "lyric_word"
    LYRIC_PHRASE = "lyric_phrase"


class SyncEventSource(StrEnum):
    """Origin of a timing event."""

    DETECTED = "detected"
    IMPORTED = "imported"
    MANUAL = "manual"


def _validate_text(value: str, field_name: str) -> None:
    if not isinstance(value, str) or not value.strip():
        raise AudioAnalysisValidationError(f"{field_name} must be a non-empty string.")


def _validate_finite_number(
    value: float,
    field_name: str,
    *,
    minimum: float = 0.0,
    strict_minimum: bool = False,
    maximum: float | None = None,
) -> None:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise AudioAnalysisValidationError(f"{field_name} must be a number.")
    if not math.isfinite(value):
        raise AudioAnalysisValidationError(f"{field_name} must be finite.")
    invalid_minimum = value <= minimum if strict_minimum else value < minimum
    if invalid_minimum:
        comparison = "greater than" if strict_minimum else "at least"
        raise AudioAnalysisValidationError(
            f"{field_name} must be {comparison} {minimum}."
        )
    if maximum is not None and value > maximum:
        raise AudioAnalysisValidationError(f"{field_name} must be at most {maximum}.")


@dataclass(slots=True)
class SyncEvent:
    """One timestamped musical or lyric event."""

    time_seconds: float
    event_type: SyncEventType
    event_id: str = field(default_factory=lambda: str(uuid.uuid4()))
    source: SyncEventSource = SyncEventSource.DETECTED
    strength: float = 1.0
    confidence: float | None = None
    label: str | None = None

    def __post_init__(self) -> None:
        _validate_finite_number(self.time_seconds, "time_seconds")
        _validate_text(self.event_id, "event_id")
        try:
            self.event_type = SyncEventType(self.event_type)
        except (TypeError, ValueError) as exc:
            raise AudioAnalysisValidationError(
                f"Unsupported sync event type: {self.event_type!r}."
            ) from exc
        try:
            self.source = SyncEventSource(self.source)
        except (TypeError, ValueError) as exc:
            raise AudioAnalysisValidationError(
                f"Unsupported sync event source: {self.source!r}."
            ) from exc
        _validate_finite_number(self.strength, "strength", maximum=1.0)
        if self.confidence is not None:
            _validate_finite_number(self.confidence, "confidence", maximum=1.0)
        if self.label is not None and not isinstance(self.label, str):
            raise AudioAnalysisValidationError("label must be a string or None.")
        if self.event_type in {SyncEventType.LYRIC_WORD, SyncEventType.LYRIC_PHRASE}:
            _validate_text(self.label, "label")


@dataclass(slots=True)
class AudioAnalysis:
    """Reusable timing analysis for one source audio file.

    This document is intentionally separate from the visual project timeline.
    Detected events can therefore be reviewed and corrected without changing a
    project or requiring the audio-analysis step to run again.
    """

    source_path: str
    duration_seconds: float
    events: list[SyncEvent] = field(default_factory=list)
    tempo_bpm: float | None = None
    analysis_method: str = "manual"
    analysis_id: str = field(default_factory=lambda: str(uuid.uuid4()))
    schema_version: int = AUDIO_ANALYSIS_SCHEMA_VERSION

    def __post_init__(self) -> None:
        _validate_text(self.source_path, "source_path")
        _validate_text(self.analysis_id, "analysis_id")
        _validate_text(self.analysis_method, "analysis_method")
        _validate_finite_number(
            self.duration_seconds, "duration_seconds", strict_minimum=True
        )
        if self.tempo_bpm is not None:
            _validate_finite_number(
                self.tempo_bpm, "tempo_bpm", strict_minimum=True
            )
        if (
            isinstance(self.schema_version, bool)
            or not isinstance(self.schema_version, int)
            or self.schema_version != AUDIO_ANALYSIS_SCHEMA_VERSION
        ):
            raise AudioAnalysisValidationError(
                f"Unsupported audio-analysis schema version: {self.schema_version!r}."
            )
        if not isinstance(self.events, list) or not all(
            isinstance(event, SyncEvent) for event in self.events
        ):
            raise AudioAnalysisValidationError(
                "events must be a list of SyncEvent instances."
            )
        event_ids = [event.event_id for event in self.events]
        if len(event_ids) != len(set(event_ids)):
            raise AudioAnalysisValidationError("Sync event IDs must be unique.")
        for event in self.events:
            if event.time_seconds > self.duration_seconds:
                raise AudioAnalysisValidationError(
                    "Sync event timestamps cannot exceed the source audio duration."
                )

    def to_dict(self) -> dict[str, Any]:
        """Return a JSON-compatible representation."""
        return {
            "schema_version": self.schema_version,
            "analysis_id": self.analysis_id,
            "source_path": self.source_path,
            "duration_seconds": self.duration_seconds,
            "tempo_bpm": self.tempo_bpm,
            "analysis_method": self.analysis_method,
            "events": [
                {
                    **asdict(event),
                    "event_type": event.event_type.value,
                    "source": event.source.value,
                }
                for event in self.events
            ],
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> AudioAnalysis:
        """Build a validated analysis document from decoded JSON data."""
        if not isinstance(data, dict):
            raise AudioAnalysisValidationError(
                "Audio-analysis document root must be an object."
            )
        try:
            event_data = data["events"]
            if not isinstance(event_data, list):
                raise AudioAnalysisValidationError("events must be a JSON array.")
            return cls(
                source_path=data["source_path"],
                duration_seconds=data["duration_seconds"],
                tempo_bpm=data.get("tempo_bpm"),
                analysis_method=data.get("analysis_method", "manual"),
                analysis_id=data["analysis_id"],
                schema_version=data["schema_version"],
                events=[SyncEvent(**event) for event in event_data],
            )
        except AudioAnalysisValidationError:
            raise
        except (KeyError, TypeError, ValueError) as exc:
            raise AudioAnalysisValidationError(
                f"Invalid audio-analysis document: {exc}"
            ) from exc

    def save(self, path: str | Path) -> Path:
        """Atomically save the analysis document as UTF-8 JSON."""
        destination = Path(path)
        temporary_path: str | None = None
        try:
            destination.parent.mkdir(parents=True, exist_ok=True)
            with tempfile.NamedTemporaryFile(
                mode="w",
                encoding="utf-8",
                newline="\n",
                dir=destination.parent,
                prefix=f".{destination.name}.",
                suffix=".tmp",
                delete=False,
            ) as handle:
                temporary_path = handle.name
                json.dump(self.to_dict(), handle, ensure_ascii=False, indent=2)
                handle.write("\n")
            os.replace(temporary_path, destination)
        except (OSError, TypeError, ValueError) as exc:
            if temporary_path is not None:
                try:
                    os.unlink(temporary_path)
                except OSError:
                    pass
            raise AudioAnalysisFileError(
                f"Could not save audio analysis to {destination}: {exc}"
            ) from exc
        return destination

    @classmethod
    def load(cls, path: str | Path) -> AudioAnalysis:
        """Load and validate an audio-analysis JSON document."""
        source = Path(path)
        try:
            with source.open("r", encoding="utf-8") as handle:
                data = json.load(handle)
        except (OSError, json.JSONDecodeError) as exc:
            raise AudioAnalysisFileError(
                f"Could not load audio analysis from {source}: {exc}"
            ) from exc
        try:
            return cls.from_dict(data)
        except AudioAnalysisValidationError as exc:
            raise AudioAnalysisFileError(
                f"Invalid audio analysis in {source}: {exc}"
            ) from exc
