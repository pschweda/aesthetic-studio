"""Tests for mapping audio emphasis onto all visual item types."""

from __future__ import annotations

import pytest

from aesthetic_studio.generation.visual_effect_sync import (
    VisualEffectCurve,
    VisualEffectPlanningError,
    VisualEffectPoint,
    map_emphasis_to_visual_effects,
)
from aesthetic_studio.generation.visual_emphasis import VisualEmphasisPlan, VisualEmphasisPoint
from aesthetic_studio.project.models import AudioTrack, Timeline, TimelineItem, TimelineItemKind


def make_plan() -> VisualEmphasisPlan:
    return VisualEmphasisPlan(
        "track.wav",
        4.0,
        (
            VisualEmphasisPoint(0.0, 0.0, 0.0, 0.0),
            VisualEmphasisPoint(1.0, 1.0, 1.0, 0.0),
            VisualEmphasisPoint(2.0, 0.5, 0.5, 0.0),
            VisualEmphasisPoint(4.0, 0.0, 0.0, 0.0),
        ),
    )


def make_timeline() -> Timeline:
    return Timeline(
        items=[
            TimelineItem("still.jpg", TimelineItemKind.IMAGE, 0.0, 2.0, item_id="image"),
            TimelineItem("clip.mp4", TimelineItemKind.VIDEO, 2.0, 2.0, item_id="video"),
        ],
        audio_tracks=[AudioTrack("track.wav", 0.0, 4.0)],
    )


def test_maps_emphasis_to_images_and_videos_in_clip_relative_time() -> None:
    curves = map_emphasis_to_visual_effects(make_timeline(), make_plan())

    assert [curve.item_id for curve in curves] == ["image", "video"]
    assert curves[0].duration_seconds == 2.0
    assert curves[0].points[0] == VisualEffectPoint(0.0, 0.0)
    assert curves[0].points[1] == VisualEffectPoint(1.0, 1.0)
    assert curves[1].duration_seconds == 2.0
    assert curves[1].points[0] == VisualEffectPoint(0.0, 0.5)
    assert curves[1].points[-1] == VisualEffectPoint(2.0, 0.0)


def test_maps_source_in_point_when_soundtrack_covers_full_visual_clip() -> None:
    timeline = Timeline(
        items=[TimelineItem("clip.mp4", TimelineItemKind.VIDEO, 5.0, 2.0, item_id="clip")],
        audio_tracks=[AudioTrack("track.wav", 4.0, 3.0, source_in_seconds=1.0)],
    )

    (curve,) = map_emphasis_to_visual_effects(timeline, make_plan())

    assert curve.points[0].intensity == pytest.approx(0.5)
    assert curve.points[-1].intensity == pytest.approx(0.25)


def test_rejects_missing_or_ambiguous_matching_soundtrack() -> None:
    with pytest.raises(VisualEffectPlanningError, match="exactly one"):
        map_emphasis_to_visual_effects(Timeline(), make_plan())
    timeline = Timeline(
        audio_tracks=[AudioTrack("track.wav", 0.0, 2.0), AudioTrack("track.wav", 2.0, 2.0)]
    )
    with pytest.raises(VisualEffectPlanningError, match="exactly one"):
        map_emphasis_to_visual_effects(timeline, make_plan())
