"""Pure planning of visual emphasis from audio energy and sync events."""

from __future__ import annotations

import math
from bisect import bisect_right
from collections.abc import Sequence
from dataclasses import dataclass

from aesthetic_studio.audio.analysis import SyncEvent, SyncEventType
from aesthetic_studio.audio.energy import AudioEnergyEnvelope


@dataclass(frozen=True, slots=True)
class VisualEmphasisPoint:
    """Normalized visual emphasis at one source-audio timestamp."""

    time_seconds: float
    intensity: float
    energy_component: float
    event_component: float

    def __post_init__(self) -> None:
        for name, value in (
            ("time_seconds", self.time_seconds),
            ("intensity", self.intensity),
            ("energy_component", self.energy_component),
            ("event_component", self.event_component),
        ):
            if isinstance(value, bool) or not isinstance(value, (int, float)):
                raise ValueError(f"{name} must be a number.")
            if not math.isfinite(value):
                raise ValueError(f"{name} must be finite.")
        if self.time_seconds < 0:
            raise ValueError("time_seconds must be non-negative.")
        for name in ("intensity", "energy_component", "event_component"):
            if not 0 <= getattr(self, name) <= 1:
                raise ValueError(f"{name} must be between 0 and 1.")


@dataclass(frozen=True, slots=True)
class VisualEmphasisPlan:
    """Track-relative visual emphasis samples for later timeline/render use."""

    source_path: str
    duration_seconds: float
    points: tuple[VisualEmphasisPoint, ...]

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
        if not isinstance(self.points, tuple) or not all(
            isinstance(point, VisualEmphasisPoint) for point in self.points
        ):
            raise ValueError("points must be a tuple of VisualEmphasisPoint instances.")
        previous_time = -1.0
        for point in self.points:
            if point.time_seconds > self.duration_seconds:
                raise ValueError("Emphasis timestamps cannot exceed the audio duration.")
            if point.time_seconds <= previous_time:
                raise ValueError("Emphasis timestamps must be strictly increasing.")
            previous_time = point.time_seconds


def plan_visual_emphasis(
    envelope: AudioEnergyEnvelope,
    events: Sequence[SyncEvent] = (),
    *,
    event_types: Sequence[SyncEventType] | None = None,
    energy_weight: float = 0.7,
    event_weight: float = 0.3,
    event_decay_seconds: float = 0.35,
) -> VisualEmphasisPlan:
    """Combine relative RMS energy and recent sync events into emphasis samples.

    Event influence peaks at its timestamp and decays exponentially afterwards.
    Event strength is used as supplied; it is not interpreted as vocal amplitude.
    The returned samples remain in source-audio time and do not modify a timeline.
    """
    if not isinstance(envelope, AudioEnergyEnvelope):
        raise ValueError("envelope must be an AudioEnergyEnvelope.")
    for name, value in (("energy_weight", energy_weight), ("event_weight", event_weight)):
        if (
            isinstance(value, bool)
            or not isinstance(value, (int, float))
            or not math.isfinite(value)
            or not 0 <= value <= 1
        ):
            raise ValueError(f"{name} must be between 0 and 1.")
    if energy_weight == 0 and event_weight == 0:
        raise ValueError("At least one emphasis weight must be greater than zero.")
    if (
        isinstance(event_decay_seconds, bool)
        or not isinstance(event_decay_seconds, (int, float))
        or not math.isfinite(event_decay_seconds)
        or event_decay_seconds <= 0
    ):
        raise ValueError("event_decay_seconds must be finite and greater than zero.")
    if not isinstance(events, (tuple, list)) or not all(
        isinstance(event, SyncEvent) for event in events
    ):
        raise ValueError("events must be a sequence of SyncEvent instances.")

    selected_types: set[SyncEventType] | None = None
    if event_types is not None:
        if not isinstance(event_types, (tuple, list)) or not event_types:
            raise ValueError("event_types must be a non-empty sequence when supplied.")
        try:
            selected_types = {SyncEventType(event_type) for event_type in event_types}
        except (TypeError, ValueError) as exc:
            raise ValueError("event_types contains an unsupported event type.") from exc

    selected_events = sorted(
        (
            event
            for event in events
            if selected_types is None or event.event_type in selected_types
        ),
        key=lambda event: event.time_seconds,
    )
    if any(event.time_seconds > envelope.duration_seconds for event in selected_events):
        raise ValueError("Sync event timestamps cannot exceed the audio duration.")

    event_times = [event.time_seconds for event in selected_events]
    points: list[VisualEmphasisPoint] = []
    active_window = event_decay_seconds * 6.0

    for sample in envelope.points:
        event_component = 0.0
        if event_weight > 0 and selected_events:
            event_index = bisect_right(event_times, sample.time_seconds)
            for index in range(event_index - 1, -1, -1):
                event = selected_events[index]
                age = sample.time_seconds - event.time_seconds
                if age > active_window:
                    break
                contribution = event.strength * math.exp(-age / event_decay_seconds)
                event_component = max(event_component, contribution)

        intensity = min(
            1.0,
            energy_weight * sample.energy + event_weight * event_component,
        )
        points.append(
            VisualEmphasisPoint(
                time_seconds=sample.time_seconds,
                intensity=intensity,
                energy_component=sample.energy,
                event_component=event_component,
            )
        )

    return VisualEmphasisPlan(
        source_path=envelope.source_path,
        duration_seconds=envelope.duration_seconds,
        points=tuple(points),
    )
