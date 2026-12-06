"""Map audio emphasis onto all visual timeline items for render effects."""

from __future__ import annotations

import math
import os
from bisect import bisect_right
from dataclasses import dataclass
from pathlib import Path

from aesthetic_studio.generation.visual_emphasis import (
    VisualEmphasisPlan,
    VisualEmphasisPoint,
)
from aesthetic_studio.project.models import Timeline


class VisualEffectPlanningError(ValueError):
    """Raised when an emphasis plan cannot be mapped to a visual timeline."""


@dataclass(frozen=True, slots=True)
class VisualEffectPoint:
    """Normalized effect intensity at a clip-relative timestamp."""

    time_seconds: float
    intensity: float

    def __post_init__(self) -> None:
        for name, value in (("time_seconds", self.time_seconds), ("intensity", self.intensity)):
            if isinstance(value, bool) or not isinstance(value, (int, float)):
                raise ValueError(f"{name} must be a number.")
            if not math.isfinite(value):
                raise ValueError(f"{name} must be finite.")
        if self.time_seconds < 0:
            raise ValueError("time_seconds must be non-negative.")
        if not 0 <= self.intensity <= 1:
            raise ValueError("intensity must be between 0 and 1.")


@dataclass(frozen=True, slots=True)
class VisualEffectCurve:
    """Audio-driven effect samples mapped to one visual timeline item."""

    item_id: str
    duration_seconds: float
    points: tuple[VisualEffectPoint, ...]

    def __post_init__(self) -> None:
        if not isinstance(self.item_id, str) or not self.item_id.strip():
            raise ValueError("item_id must be a non-empty string.")
        if (
            isinstance(self.duration_seconds, bool)
            or not isinstance(self.duration_seconds, (int, float))
            or not math.isfinite(self.duration_seconds)
            or self.duration_seconds <= 0
        ):
            raise ValueError("duration_seconds must be finite and greater than zero.")
        if not isinstance(self.points, tuple) or not self.points:
            raise ValueError("points must be a non-empty tuple.")
        previous = -1.0
        for point in self.points:
            if not isinstance(point, VisualEffectPoint):
                raise ValueError("points must contain VisualEffectPoint instances.")
            if point.time_seconds > self.duration_seconds:
                raise ValueError("Effect points cannot exceed the item duration.")
            if point.time_seconds <= previous:
                raise ValueError("Effect point timestamps must be strictly increasing.")
            previous = point.time_seconds


def _normalized_path(path: str) -> str:
    return os.path.normcase(str(Path(path).expanduser().resolve()))


def _interpolate(points: tuple[VisualEmphasisPoint, ...], timestamp: float) -> float:
    times = [point.time_seconds for point in points]
    right = bisect_right(times, timestamp)
    if right == 0:
        return points[0].intensity
    if right >= len(points):
        return points[-1].intensity
    left_point, right_point = points[right - 1], points[right]
    fraction = (timestamp - left_point.time_seconds) / (
        right_point.time_seconds - left_point.time_seconds
    )
    return left_point.intensity + fraction * (right_point.intensity - left_point.intensity)


def map_emphasis_to_visual_effects(
    timeline: Timeline,
    plan: VisualEmphasisPlan,
) -> tuple[VisualEffectCurve, ...]:
    """Map audio emphasis to image and video clips covered by its soundtrack."""
    if not isinstance(timeline, Timeline):
        raise VisualEffectPlanningError("timeline must be a Timeline.")
    if not isinstance(plan, VisualEmphasisPlan):
        raise VisualEffectPlanningError("plan must be a VisualEmphasisPlan.")

    matching_tracks = [
        track for track in timeline.audio_tracks
        if _normalized_path(track.source_path) == _normalized_path(plan.source_path)
    ]
    if len(matching_tracks) != 1:
        raise VisualEffectPlanningError(
            "The emphasis source must match exactly one soundtrack in the timeline."
        )
    track = matching_tracks[0]
    audio_start, audio_end = track.start_seconds, track.end_seconds
    curves: list[VisualEffectCurve] = []

    for item in timeline.items:
        overlap_start = max(item.start_seconds, audio_start)
        overlap_end = min(item.end_seconds, audio_end)
        if overlap_end <= overlap_start:
            continue
        if (
            not math.isclose(overlap_start, item.start_seconds, abs_tol=1e-6)
            or not math.isclose(overlap_end, item.end_seconds, abs_tol=1e-6)
        ):
            continue

        first_time = overlap_start - audio_start + track.source_in_seconds
        last_time = overlap_end - audio_start + track.source_in_seconds
        if first_time < 0 or last_time > plan.duration_seconds:
            raise VisualEffectPlanningError(
                f"Soundtrack coverage for visual item {item.item_id!r} exceeds the emphasis plan."
            )

        sample_times = {first_time, last_time}
        sample_times.update(
            point.time_seconds
            for point in plan.points
            if first_time < point.time_seconds < last_time
        )
        mapped = tuple(
            VisualEffectPoint(
                time_seconds=timestamp - first_time,
                intensity=_interpolate(plan.points, timestamp),
            )
            for timestamp in sorted(sample_times)
        )
        curves.append(
            VisualEffectCurve(
                item_id=item.item_id,
                duration_seconds=overlap_end - overlap_start,
                points=mapped,
            )
        )
    return tuple(curves)
