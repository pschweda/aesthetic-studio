"""Tests for mapping audio emphasis onto image timeline items."""

from __future__ import annotations

import pytest

from aesthetic_studio.generation.image_motion_sync import (
    ImageMotionCurve,
    ImageMotionPlanningError,
    ImageMotionPoint,
    map_emphasis_to_image_motion,
)
from aesthetic_studio.generation.visual_emphasis import VisualEmphasisPlan, VisualEmphasisPoint
from aesthetic_studio.project.models import AudioTrack, Timeline, TimelineItem, TimelineItemKind


def make_plan(source_path: str = "track.wav") -> VisualEmphasisPlan:
    return VisualEmphasisPlan(
        source_path,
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
            TimelineItem("image-a.jpg", TimelineItemKind.IMAGE, 0.0, 2.0, item_id="image-a"),
            TimelineItem("clip.mp4", TimelineItemKind.VIDEO, 2.0, 1.0, item_id="video"),
            TimelineItem("image-b.jpg", TimelineItemKind.IMAGE, 3.0, 2.0, item_id="image-b"),
            TimelineItem("image-outside.jpg", TimelineItemKind.IMAGE, 6.0, 1.0, item_id="outside"),
        ],
        audio_tracks=[
            AudioTrack("track.wav", start_seconds=1.0, duration_seconds=4.0, source_in_seconds=0.0)
        ],
    )


def test_maps_emphasis_to_overlapping_images_in_clip_relative_time() -> None:
    curves = map_emphasis_to_image_motion(make_timeline(), make_plan())

    assert [curve.item_id for curve in curves] == ["image-a", "image-b"]
    assert curves[0].duration_seconds == 1.0
    assert curves[0].points[0] == ImageMotionPoint(0.0, 0.0)
    assert curves[0].points[-1] == ImageMotionPoint(1.0, 1.0)
    assert curves[1].duration_seconds == 2.0
    assert curves[1].points[0].time_seconds == 0.0
    assert curves[1].points[-1].time_seconds == 2.0


def test_applies_soundtrack_source_in_point_to_mapping() -> None:
    timeline = Timeline(
        items=[TimelineItem("image.jpg", TimelineItemKind.IMAGE, 5.0, 2.0, item_id="image")],
        audio_tracks=[
            AudioTrack("track.wav", start_seconds=4.0, duration_seconds=3.0, source_in_seconds=1.0)
        ],
    )

    curve, = map_emphasis_to_image_motion(timeline, make_plan())

    assert curve.points[0].intensity == 1.0
    assert curve.points[-1].intensity == pytest.approx(0.5)


def test_rejects_missing_or_ambiguous_matching_soundtrack() -> None:
    with pytest.raises(ImageMotionPlanningError, match="exactly one"):
        map_emphasis_to_image_motion(Timeline(), make_plan())

    timeline = Timeline(
        audio_tracks=[
            AudioTrack("track.wav", 0.0, 2.0),
            AudioTrack("track.wav", 2.0, 2.0),
        ]
    )
    with pytest.raises(ImageMotionPlanningError, match="exactly one"):
        map_emphasis_to_image_motion(timeline, make_plan())


def test_rejects_image_coverage_outside_analysis_duration() -> None:
    timeline = Timeline(
        items=[TimelineItem("image.jpg", TimelineItemKind.IMAGE, 0.0, 3.0, item_id="image")],
        audio_tracks=[AudioTrack("track.wav", 0.0, 3.0, source_in_seconds=3.0)],
    )

    with pytest.raises(ImageMotionPlanningError, match="exceeds"):
        map_emphasis_to_image_motion(timeline, make_plan())


def test_curve_validates_order_and_bounds() -> None:
    with pytest.raises(ValueError, match="strictly increasing"):
        ImageMotionCurve("image", 2.0, (ImageMotionPoint(1.0, 0.5), ImageMotionPoint(0.5, 0.2)))
    with pytest.raises(ValueError, match="between 0 and 1"):
        ImageMotionPoint(0.0, 1.1)
