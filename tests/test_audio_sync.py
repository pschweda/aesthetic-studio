"""Tests for deterministic audio synchronization cut planning."""

from __future__ import annotations

import pytest

from aesthetic_studio.audio.analysis import AudioAnalysis, SyncEvent, SyncEventType
from aesthetic_studio.audio.sync import SyncPlanningError, plan_sync_cuts


def make_analysis() -> AudioAnalysis:
    return AudioAnalysis(
        source_path="track.mp3",
        duration_seconds=10.0,
        events=[
            SyncEvent(1.04, SyncEventType.BEAT, event_id="beat-1", strength=0.6),
            SyncEvent(1.08, SyncEventType.ONSET, event_id="onset-1", strength=0.9),
            SyncEvent(2.92, SyncEventType.BEAT, event_id="beat-2", strength=0.7),
            SyncEvent(4.5, SyncEventType.ONSET, event_id="onset-2", strength=1.0),
        ],
    )


def test_planner_snaps_requested_cuts_to_nearest_events() -> None:
    cuts = plan_sync_cuts(
        make_analysis(),
        target_duration_seconds=6,
        interval_seconds=1,
        tolerance_seconds=0.15,
        min_gap_seconds=0.25,
    )

    assert [cut.requested_time_seconds for cut in cuts] == [1, 2, 3, 4, 5]
    assert [cut.cut_time_seconds for cut in cuts] == pytest.approx(
        [1.04, 2, 2.92, 4, 5]
    )
    assert [cut.event_id for cut in cuts] == [
        "beat-1", None, "beat-2", None, None
    ]


def test_planner_filters_event_types_and_uses_requested_time_as_fallback() -> None:
    cuts = plan_sync_cuts(
        make_analysis(),
        target_duration_seconds=3,
        interval_seconds=1,
        event_types=(SyncEventType.BEAT,),
    )

    assert [cut.cut_time_seconds for cut in cuts] == pytest.approx([1.04, 2])
    assert cuts[0].event_type is SyncEventType.BEAT
    assert not cuts[1].is_snapped


def test_planner_prefers_stronger_event_when_distances_tie() -> None:
    analysis = AudioAnalysis(
        source_path="track.mp3",
        duration_seconds=4,
        events=[
            SyncEvent(0.95, SyncEventType.BEAT, event_id="weaker", strength=0.2),
            SyncEvent(1.05, SyncEventType.ONSET, event_id="stronger", strength=0.9),
        ],
    )

    cuts = plan_sync_cuts(
        analysis,
        target_duration_seconds=3,
        interval_seconds=1,
        tolerance_seconds=0.1,
    )

    assert cuts[0].event_id == "stronger"


def test_planner_is_deterministic_and_does_not_mutate_analysis() -> None:
    analysis = make_analysis()
    before = analysis.to_dict()

    first = plan_sync_cuts(
        analysis,
        target_duration_seconds=6,
        interval_seconds=1,
    )
    second = plan_sync_cuts(
        analysis,
        target_duration_seconds=6,
        interval_seconds=1,
    )

    assert first == second
    assert analysis.to_dict() == before


@pytest.mark.parametrize(
    ("kwargs", "message"),
    [
        ({"target_duration_seconds": 0}, "target_duration_seconds"),
        ({"target_duration_seconds": 11}, "cannot exceed"),
        ({"interval_seconds": 0}, "interval_seconds"),
        ({"tolerance_seconds": -0.1}, "tolerance_seconds"),
        ({"min_gap_seconds": 0}, "min_gap_seconds"),
        ({"interval_seconds": 1, "min_gap_seconds": 2}, "cannot exceed"),
        ({"event_types": ()}, "at least one"),
        ({"event_types": ("unknown",)}, "unsupported"),
    ],
)
def test_planner_rejects_invalid_inputs(kwargs, message) -> None:
    options = {
        "target_duration_seconds": 5,
        "interval_seconds": 1,
    }
    options.update(kwargs)

    with pytest.raises(SyncPlanningError, match=message):
        plan_sync_cuts(make_analysis(), **options)


def test_planner_keeps_cut_points_separated_by_minimum_gap() -> None:
    analysis = AudioAnalysis(
        source_path="track.mp3",
        duration_seconds=5,
        events=[
            SyncEvent(0.99, SyncEventType.BEAT, event_id="one"),
            SyncEvent(1.01, SyncEventType.BEAT, event_id="two"),
            SyncEvent(1.99, SyncEventType.BEAT, event_id="three"),
        ],
    )

    cuts = plan_sync_cuts(
        analysis,
        target_duration_seconds=4,
        interval_seconds=1,
        tolerance_seconds=0.2,
        min_gap_seconds=0.5,
    )

    assert all(
        right.cut_time_seconds - left.cut_time_seconds >= 0.5
        for left, right in zip(cuts, cuts[1:], strict=False)
    )



def test_beat_aware_cut_planner_respects_min_max_and_uses_events() -> None:
    from aesthetic_studio.audio.sync import plan_beat_aware_cuts
    analysis = AudioAnalysis(
        source_path="track.wav", duration_seconds=12.0,
        events=[SyncEvent(time_seconds=t, event_type=SyncEventType.BEAT, strength=0.8)
                for t in (1.7, 3.8, 5.9, 8.0, 10.1)],
    )
    cuts = plan_beat_aware_cuts(
        analysis, target_duration_seconds=12.0,
        min_duration_seconds=1.5, max_duration_seconds=2.5,
    )
    boundaries = [0.0, *(cut.cut_time_seconds for cut in cuts), 12.0]
    durations = [b-a for a,b in zip(boundaries, boundaries[1:], strict=False)]
    assert all(1.5-1e-9 <= d <= 2.5+1e-9 for d in durations)
    assert any(cut.event_id is not None for cut in cuts)


def test_beat_aware_cut_planner_uses_safe_fallback_without_events() -> None:
    from aesthetic_studio.audio.sync import plan_beat_aware_cuts
    analysis = AudioAnalysis(source_path="track.wav", duration_seconds=10.0)
    cuts = plan_beat_aware_cuts(
        analysis, target_duration_seconds=10.0,
        min_duration_seconds=2.0, max_duration_seconds=3.0,
    )
    boundaries = [0.0, *(cut.cut_time_seconds for cut in cuts), 10.0]
    assert [b-a for a,b in zip(boundaries, boundaries[1:], strict=False)] == pytest.approx([2.5]*4)
