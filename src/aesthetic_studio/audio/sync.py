"""Plan visual cut positions against detected audio synchronization events."""

from __future__ import annotations

import math
from collections.abc import Iterable
from dataclasses import dataclass

from aesthetic_studio.audio.analysis import AudioAnalysis, SyncEventType


class SyncPlanningError(ValueError):
    """Raised when audio synchronization cut planning inputs are invalid."""


@dataclass(frozen=True, slots=True)
class SyncCut:
    """One desired visual cut and its selected audio-event position."""

    requested_time_seconds: float
    cut_time_seconds: float
    event_id: str | None = None
    event_type: SyncEventType | None = None
    strength: float = 0.0

    @property
    def is_snapped(self) -> bool:
        """Whether this cut is aligned to a detected audio event."""
        return self.event_id is not None


def plan_sync_cuts(
    analysis: AudioAnalysis,
    *,
    target_duration_seconds: float,
    interval_seconds: float,
    tolerance_seconds: float = 0.15,
    min_gap_seconds: float = 0.25,
    event_types: Iterable[SyncEventType] = (
        SyncEventType.BEAT,
        SyncEventType.ONSET,
    ),
) -> tuple[SyncCut, ...]:
    """Plan regular visual cuts, snapping each to a nearby audio event if possible.

    The requested schedule remains the fallback when no eligible event is found.
    The returned values contain internal cut points only; timeline start and end
    positions are implicit. Event selection is deterministic and does not mutate
    the supplied AudioAnalysis or Timeline.
    """
    if not isinstance(analysis, AudioAnalysis):
        raise SyncPlanningError("analysis must be an AudioAnalysis instance.")

    for name, value, allow_zero in (
        ("target_duration_seconds", target_duration_seconds, False),
        ("interval_seconds", interval_seconds, False),
        ("tolerance_seconds", tolerance_seconds, True),
        ("min_gap_seconds", min_gap_seconds, False),
    ):
        if (
            isinstance(value, bool)
            or not isinstance(value, (int, float))
            or not math.isfinite(value)
            or (value < 0 if allow_zero else value <= 0)
        ):
            qualifier = "non-negative" if allow_zero else "greater than zero"
            raise SyncPlanningError(f"{name} must be finite and {qualifier}.")

    if target_duration_seconds > analysis.duration_seconds:
        raise SyncPlanningError(
            "target_duration_seconds cannot exceed the analyzed audio duration."
        )
    if min_gap_seconds > interval_seconds:
        raise SyncPlanningError("min_gap_seconds cannot exceed interval_seconds.")

    try:
        selected_types = {SyncEventType(event_type) for event_type in event_types}
    except (TypeError, ValueError) as exc:
        raise SyncPlanningError("event_types contains an unsupported event type.") from exc
    if not selected_types:
        raise SyncPlanningError("event_types must contain at least one event type.")

    candidates = sorted(
        (
            event
            for event in analysis.events
            if event.event_type in selected_types
            and 0 < event.time_seconds < target_duration_seconds
        ),
        key=lambda event: (event.time_seconds, event.event_id),
    )

    cuts: list[SyncCut] = []
    used_event_ids: set[str] = set()
    requested_time = interval_seconds
    while requested_time < target_duration_seconds:
        next_requested = requested_time + interval_seconds
        latest_allowed = min(
            requested_time + tolerance_seconds,
            next_requested - min_gap_seconds,
            target_duration_seconds - min_gap_seconds,
        )
        earliest_allowed = max(
            requested_time - tolerance_seconds,
            (cuts[-1].cut_time_seconds + min_gap_seconds) if cuts else min_gap_seconds,
        )
        eligible = [
            event
            for event in candidates
            if event.event_id not in used_event_ids
            and earliest_allowed <= event.time_seconds <= latest_allowed
        ]

        if eligible:
            chosen = min(
                eligible,
                key=lambda event: (
                    abs(event.time_seconds - requested_time),
                    -event.strength,
                    event.time_seconds,
                    event.event_id,
                ),
            )
            cuts.append(
                SyncCut(
                    requested_time_seconds=requested_time,
                    cut_time_seconds=chosen.time_seconds,
                    event_id=chosen.event_id,
                    event_type=chosen.event_type,
                    strength=chosen.strength,
                )
            )
            used_event_ids.add(chosen.event_id)
        else:
            cuts.append(
                SyncCut(
                    requested_time_seconds=requested_time,
                    cut_time_seconds=requested_time,
                )
            )
        requested_time = next_requested

    return tuple(cuts)


def plan_beat_aware_cuts(
    analysis: AudioAnalysis,
    *,
    target_duration_seconds: float,
    min_duration_seconds: float,
    max_duration_seconds: float,
    event_types: Iterable[SyncEventType] = (
        SyncEventType.BEAT,
        SyncEventType.ONSET,
    ),
) -> tuple[SyncCut, ...]:
    """Plan variable clip boundaries near events while respecting duration bounds."""
    if not isinstance(analysis, AudioAnalysis):
        raise SyncPlanningError("analysis must be an AudioAnalysis instance.")
    for name, value in (
        ("target_duration_seconds", target_duration_seconds),
        ("min_duration_seconds", min_duration_seconds),
        ("max_duration_seconds", max_duration_seconds),
    ):
        if (
            isinstance(value, bool) or not isinstance(value, (int, float))
            or not math.isfinite(value) or value <= 0
        ):
            raise SyncPlanningError(f"{name} must be finite and greater than zero.")
    if min_duration_seconds > max_duration_seconds:
        raise SyncPlanningError("min_duration_seconds cannot exceed max_duration_seconds.")
    if target_duration_seconds > analysis.duration_seconds:
        raise SyncPlanningError(
            "target_duration_seconds cannot exceed the analyzed audio duration."
        )
    try:
        selected_types = {SyncEventType(event_type) for event_type in event_types}
    except (TypeError, ValueError) as exc:
        raise SyncPlanningError("event_types contains an unsupported event type.") from exc
    if not selected_types:
        raise SyncPlanningError("event_types must contain at least one event type.")
    candidates = sorted(
        (event for event in analysis.events
         if event.event_type in selected_types
         and 0 < event.time_seconds < target_duration_seconds),
        key=lambda event: (event.time_seconds, event.event_id),
    )
    used: set[str] = set()
    cuts: list[SyncCut] = []
    elapsed = 0.0
    preferred = (min_duration_seconds + max_duration_seconds) / 2
    epsilon = 1e-9
    while target_duration_seconds - elapsed > max_duration_seconds + epsilon:
        earliest = elapsed + min_duration_seconds
        latest = min(elapsed + max_duration_seconds,
                     target_duration_seconds - min_duration_seconds)
        if latest < earliest - epsilon:
            break
        requested = min(max(elapsed + preferred, earliest), latest)
        eligible = [event for event in candidates
                    if event.event_id not in used
                    and earliest - epsilon <= event.time_seconds <= latest + epsilon]
        if eligible:
            chosen = min(eligible, key=lambda event: (
                abs(event.time_seconds - requested), -event.strength,
                event.time_seconds, event.event_id))
            cut = SyncCut(requested, chosen.time_seconds, chosen.event_id,
                          chosen.event_type, chosen.strength)
            used.add(chosen.event_id)
        else:
            cut = SyncCut(requested, requested)
        cuts.append(cut)
        elapsed = cut.cut_time_seconds
    return tuple(cuts)
