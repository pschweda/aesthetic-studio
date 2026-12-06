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
            SyncEvent(
                time_seconds=1.04,
                event_type=SyncEventType.BEAT,
                event_id="beat-1",
                strength=0.6,
            ),
            SyncEvent(
                time_seconds=1.08,
                event_type=SyncEventType.ONSET,
                event_id="onset-1",
                strength=0.9,
            ),
            SyncEvent(
                time_seconds=2.92,
                event_type=SyncEventType.BEAT,
                event_id="beat-2",
                strength=0.7,
            ),
            SyncEvent(
                time_seconds=4.5,
                event_type=SyncEventType.ONSET,
                event_id="onset-2",
                strength=1.0,
            ),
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
        [1.08, 2.92, 3, 4.5, 5]
    )
    assert [cut.event_id for cut in cuts] == [
        "onset-1",
        "beat-2",
        None,
        "onset-2",
        None,
    ]


def test_planner_filters_event_types_and_uses_requested_time_as_fallback() -> None:
    cuts = plan_sync_cuts(
        make_analysis(),
        target_duration_seconds=3,
        interval_seconds=1,
        event_types=(SyncEventType.BEAT,),
    )

    assert [cut.cut_time_seconds for cut in cuts] == pytest.approx([1.04, 2, 3 - 0])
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
