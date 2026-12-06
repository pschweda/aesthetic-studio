"""Tests for pure audio-driven visual emphasis planning."""

from __future__ import annotations

import math

import pytest

from aesthetic_studio.audio.analysis import SyncEvent, SyncEventType
from aesthetic_studio.audio.energy import AudioEnergyEnvelope, AudioEnergyPoint
from aesthetic_studio.generation.visual_emphasis import (
    VisualEmphasisPlan,
    VisualEmphasisPoint,
    plan_visual_emphasis,
)


def make_envelope() -> AudioEnergyEnvelope:
    return AudioEnergyEnvelope(
        source_path="track.wav",
        duration_seconds=2.0,
        hop_length=10,
        points=(
            AudioEnergyPoint(0.0, 0.2),
            AudioEnergyPoint(0.1, 0.4),
            AudioEnergyPoint(0.2, 0.6),
            AudioEnergyPoint(0.5, 0.1),
            AudioEnergyPoint(1.0, 0.0),
        ),
    )


def test_energy_only_plan_preserves_energy_component() -> None:
    plan = plan_visual_emphasis(
        make_envelope(),
        energy_weight=1.0,
        event_weight=0.0,
    )

    assert isinstance(plan, VisualEmphasisPlan)
    assert plan.source_path == "track.wav"
    assert [point.intensity for point in plan.points] == [0.2, 0.4, 0.6, 0.1, 0.0]
    assert all(point.event_component == 0.0 for point in plan.points)


def test_sync_events_add_decaying_visual_emphasis() -> None:
    event = SyncEvent(
        time_seconds=0.1,
        event_type=SyncEventType.BEAT,
        strength=1.0,
    )

    plan = plan_visual_emphasis(
        make_envelope(),
        [event],
        energy_weight=0.0,
        event_weight=1.0,
        event_decay_seconds=0.1,
    )

    assert plan.points[0].event_component == 0.0
    assert plan.points[1].event_component == 1.0
    assert plan.points[2].event_component == pytest.approx(math.exp(-1))
    assert plan.points[3].event_component == pytest.approx(math.exp(-4))
    assert plan.points[4].event_component == pytest.approx(math.exp(-9))


def test_event_type_filter_excludes_unselected_lyric_events() -> None:
    events = [
        SyncEvent(0.1, SyncEventType.LYRIC_WORD, label="hello"),
        SyncEvent(0.2, SyncEventType.BEAT),
    ]

    plan = plan_visual_emphasis(
        make_envelope(),
        events,
        energy_weight=0.0,
        event_weight=1.0,
        event_types=(SyncEventType.BEAT,),
    )

    assert plan.points[2].event_component == 1.0


def test_stronger_recent_event_wins_and_output_is_clamped() -> None:
    events = [
        SyncEvent(0.0, SyncEventType.BEAT, strength=0.4),
        SyncEvent(0.1, SyncEventType.ONSET, strength=1.0),
    ]

    plan = plan_visual_emphasis(
        make_envelope(),
        events,
        energy_weight=1.0,
        event_weight=1.0,
        event_decay_seconds=0.5,
    )

    assert plan.points[1].event_component == 1.0
    assert all(point.intensity <= 1.0 for point in plan.points)


@pytest.mark.parametrize(
    ("kwargs", "message"),
    [
        ({"energy_weight": -0.1}, "energy_weight"),
        ({"event_weight": 1.1}, "event_weight"),
        ({"energy_weight": 0.0, "event_weight": 0.0}, "At least one"),
        ({"event_decay_seconds": 0.0}, "event_decay_seconds"),
        ({"event_types": ()}, "event_types"),
    ],
)
def test_invalid_planning_settings_are_rejected(kwargs, message) -> None:
    with pytest.raises(ValueError, match=message):
        plan_visual_emphasis(make_envelope(), **kwargs)


def test_events_beyond_audio_duration_are_rejected() -> None:
    event = SyncEvent(2.1, SyncEventType.BEAT)
    with pytest.raises(ValueError, match="cannot exceed"):
        plan_visual_emphasis(make_envelope(), [event])


def test_plan_validates_timestamp_order_and_range() -> None:
    with pytest.raises(ValueError, match="strictly increasing"):
        VisualEmphasisPlan(
            "track.wav",
            2.0,
            (
                VisualEmphasisPoint(1.0, 0.2, 0.2, 0.0),
                VisualEmphasisPoint(0.5, 0.2, 0.2, 0.0),
            ),
        )
