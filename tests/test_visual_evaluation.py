"""Tests for descriptor-based visual sequence evaluation."""

from __future__ import annotations

import math
from pathlib import Path

from aesthetic_studio.generation.visual_evaluation import (
    compare_visual_coherence,
    evaluate_visual_sequence,
)
from aesthetic_studio.media.models import VISUAL_DESCRIPTOR_VERSION, MediaAsset, MediaKind
from aesthetic_studio.project.models import Timeline, TimelineItem, TimelineItemKind


def make_asset(tmp_path: Path, asset_id: str, brightness: float, hue_bin: int) -> MediaAsset:
    path = tmp_path / f"{asset_id}.jpg"
    path.touch()
    distribution = [0.0] * 9
    distribution[hue_bin] = 1.0
    return MediaAsset(
        asset_id=asset_id,
        path=str(path),
        kind=MediaKind.IMAGE,
        file_size_bytes=1,
        visual_analysis_version=VISUAL_DESCRIPTOR_VERSION,
        visual_brightness=brightness,
        visual_color_distribution=distribution,
    )


def make_timeline(*asset_ids: str) -> Timeline:
    return Timeline(items=[
        TimelineItem(
            source_path=f"{asset_id}.jpg",
            asset_id=asset_id,
            kind=TimelineItemKind.IMAGE,
            start_seconds=float(index),
            duration_seconds=1.0,
        )
        for index, asset_id in enumerate(asset_ids)
    ])


def test_evaluation_measures_contiguous_transitions_and_coverage(tmp_path: Path) -> None:
    assets = [
        make_asset(tmp_path, "dark-red", 0.1, 0),
        make_asset(tmp_path, "dark-red-2", 0.12, 0),
        make_asset(tmp_path, "bright-blue", 0.9, 4),
    ]

    metrics = evaluate_visual_sequence(
        make_timeline("dark-red", "dark-red-2", "bright-blue"), assets
    )

    assert metrics.item_count == 3
    assert metrics.possible_transition_count == 2
    assert metrics.measured_transition_count == 2
    assert metrics.descriptor_coverage == 1.0
    assert metrics.mean_distance is not None
    assert metrics.mean_distance > 0
    assert metrics.p95_distance >= metrics.median_distance


def test_comparison_reports_lower_distance_as_improvement(tmp_path: Path) -> None:
    assets = [
        make_asset(tmp_path, "a", 0.1, 0),
        make_asset(tmp_path, "b", 0.9, 4),
        make_asset(tmp_path, "c", 0.12, 0),
    ]

    report = compare_visual_coherence(
        make_timeline("a", "b", "a"),
        make_timeline("a", "c", "a"),
        assets,
    )

    assert report.baseline.mean_distance > report.candidate.mean_distance
    assert report.improvement_percent > 0
    assert report.mean_distance_change < 0
    assert report.to_dict()["candidate"]["descriptor_coverage"] == 1.0


def test_missing_or_stale_descriptors_are_excluded(tmp_path: Path) -> None:
    first = make_asset(tmp_path, "first", 0.2, 1)
    stale = make_asset(tmp_path, "stale", 0.3, 1)
    stale.visual_analysis_version = VISUAL_DESCRIPTOR_VERSION - 1

    metrics = evaluate_visual_sequence(
        make_timeline("first", "stale", "first"), [first, stale]
    )

    assert metrics.possible_transition_count == 2
    assert metrics.measured_transition_count == 0
    assert metrics.descriptor_coverage == 0
    assert metrics.mean_distance is None


def test_gapped_items_are_not_counted_as_transitions(tmp_path: Path) -> None:
    first = make_asset(tmp_path, "first", 0.2, 1)
    second = make_asset(tmp_path, "second", 0.3, 1)
    timeline = Timeline(items=[
        TimelineItem(
            source_path=first.path, asset_id=first.asset_id,
            kind=TimelineItemKind.IMAGE, start_seconds=0, duration_seconds=1,
        ),
        TimelineItem(
            source_path=second.path, asset_id=second.asset_id,
            kind=TimelineItemKind.IMAGE, start_seconds=2, duration_seconds=1,
        ),
    ])

    metrics = evaluate_visual_sequence(timeline, [first, second])

    assert metrics.possible_transition_count == 0
    assert metrics.measured_transition_count == 0
    assert metrics.descriptor_coverage == 0


def test_zero_baseline_distance_has_no_percentage_division(tmp_path: Path) -> None:
    first = make_asset(tmp_path, "first", 0.2, 1)
    second = make_asset(tmp_path, "second", 0.2, 1)
    third = make_asset(tmp_path, "third", 0.8, 6)

    report = compare_visual_coherence(
        make_timeline("first", "second"),
        make_timeline("first", "third"),
        [first, second, third],
    )

    assert report.mean_distance_change is not None
    assert report.improvement_percent is None


def test_no_measurable_transitions_returns_null_statistics(tmp_path: Path) -> None:
    first = make_asset(tmp_path, "first", 0.2, 1)

    metrics = evaluate_visual_sequence(make_timeline("first"), [first])

    assert metrics.possible_transition_count == 0
    assert metrics.measured_transition_count == 0
    assert metrics.mean_distance is None
    assert metrics.descriptor_coverage == 0



def test_evaluation_reports_asset_diversity_and_reuse(tmp_path: Path) -> None:
    assets = [
        make_asset(tmp_path, "a", 0.1, 0),
        make_asset(tmp_path, "b", 0.2, 1),
        make_asset(tmp_path, "c", 0.3, 2),
    ]

    metrics = evaluate_visual_sequence(make_timeline("a", "b", "a", "c"), assets)

    assert metrics.unique_asset_count == 3
    assert metrics.unique_asset_ratio == 0.75
    assert metrics.repeated_item_count == 1
    assert metrics.max_asset_use_count == 2
    expected_entropy = -(0.5 * math.log(0.5) + 2 * 0.25 * math.log(0.25))
    assert math.isclose(
        metrics.normalized_asset_entropy,
        expected_entropy / math.log(3),
    )


def test_asset_entropy_is_zero_for_empty_or_single_asset_sequences(
    tmp_path: Path,
) -> None:
    asset = make_asset(tmp_path, "only", 0.2, 1)

    empty_metrics = evaluate_visual_sequence(Timeline(), [asset])
    repeated_metrics = evaluate_visual_sequence(
        make_timeline("only", "only", "only"), [asset]
    )

    assert empty_metrics.unique_asset_count == 0
    assert empty_metrics.normalized_asset_entropy == 0
    assert repeated_metrics.unique_asset_count == 1
    assert repeated_metrics.unique_asset_ratio == 1 / 3
    assert repeated_metrics.repeated_item_count == 2
    assert repeated_metrics.max_asset_use_count == 3
    assert repeated_metrics.normalized_asset_entropy == 0
