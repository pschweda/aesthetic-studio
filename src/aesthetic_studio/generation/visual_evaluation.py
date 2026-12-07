"""Evaluate visual continuity in generated timelines using cached media descriptors."""

from __future__ import annotations

import math
from collections import Counter
from collections.abc import Iterable
from dataclasses import asdict, dataclass
from statistics import fmean, median

from aesthetic_studio.media.models import VISUAL_DESCRIPTOR_VERSION, MediaAsset
from aesthetic_studio.project.models import Timeline


class VisualCoherenceEvaluationError(ValueError):
    """Raised when visual-coherence evaluation inputs are invalid."""


@dataclass(frozen=True, slots=True)
class VisualSequenceMetrics:
    """Descriptor coverage and adjacent-clip visual-distance statistics."""

    item_count: int
    possible_transition_count: int
    measured_transition_count: int
    descriptor_coverage: float
    mean_distance: float | None
    median_distance: float | None
    p95_distance: float | None
    max_distance: float | None
    unique_asset_count: int
    unique_asset_ratio: float
    repeated_item_count: int
    max_asset_use_count: int
    normalized_asset_entropy: float

    def to_dict(self) -> dict[str, int | float | None]:
        """Return JSON-compatible metrics."""
        return asdict(self)


@dataclass(frozen=True, slots=True)
class VisualCoherenceEvaluation:
    """Comparison of visual continuity between baseline and candidate timelines."""

    baseline: VisualSequenceMetrics
    candidate: VisualSequenceMetrics
    mean_distance_change: float | None
    improvement_percent: float | None

    def to_dict(self) -> dict:
        """Return a JSON-compatible comparison report."""
        return {
            "baseline": self.baseline.to_dict(),
            "candidate": self.candidate.to_dict(),
            "mean_distance_change": self.mean_distance_change,
            "improvement_percent": self.improvement_percent,
            "interpretation": (
                "positive improvement means the candidate has smaller average "
                "adjacent visual distance"
            ),
        }


def _descriptor(asset: MediaAsset | None) -> tuple[float, tuple[float, ...]] | None:
    if asset is None or asset.visual_analysis_version != VISUAL_DESCRIPTOR_VERSION:
        return None
    brightness = asset.visual_brightness
    distribution = asset.visual_color_distribution
    if (
        isinstance(brightness, bool)
        or not isinstance(brightness, (int, float))
        or not math.isfinite(brightness)
        or not 0 <= brightness <= 1
        or not isinstance(distribution, list)
        or len(distribution) != 9
    ):
        return None
    if any(
        isinstance(value, bool)
        or not isinstance(value, (int, float))
        or not math.isfinite(value)
        or value < 0
        for value in distribution
    ):
        return None
    total = sum(distribution)
    if total <= 0:
        return None
    return float(brightness), tuple(value / total for value in distribution)


def _distance(
    first: tuple[float, tuple[float, ...]],
    second: tuple[float, tuple[float, ...]],
) -> float:
    brightness_distance = abs(first[0] - second[0])
    divergence = 0.0
    for left, right in zip(first[1], second[1], strict=True):
        midpoint = (left + right) / 2
        if left:
            divergence += 0.5 * left * math.log2(left / midpoint)
        if right:
            divergence += 0.5 * right * math.log2(right / midpoint)
    color_distance = math.sqrt(max(0.0, min(1.0, divergence)))
    return 0.5 * brightness_distance + 0.5 * color_distance


def _percentile(values: list[float], percentile: float) -> float:
    ordered = sorted(values)
    position = (len(ordered) - 1) * percentile
    lower = math.floor(position)
    upper = math.ceil(position)
    if lower == upper:
        return ordered[lower]
    fraction = position - lower
    return ordered[lower] * (1 - fraction) + ordered[upper] * fraction


def evaluate_visual_sequence(
    timeline: Timeline,
    assets: Iterable[MediaAsset],
) -> VisualSequenceMetrics:
    """Measure descriptor-based distances across contiguous adjacent timeline items.

    Transitions with missing, stale or invalid descriptors are excluded from the
    distance statistics and reflected in descriptor_coverage.
    """
    if not isinstance(timeline, Timeline):
        raise VisualCoherenceEvaluationError("timeline must be a Timeline instance.")
    asset_by_id: dict[str, MediaAsset] = {}
    asset_by_path: dict[str, MediaAsset] = {}
    for asset in assets:
        asset_by_id[asset.asset_id] = asset
        asset_by_path[asset.path] = asset

    items = sorted(timeline.items, key=lambda item: (item.start_seconds, item.end_seconds))
    distances: list[float] = []
    contiguous_pairs = [
        (previous, current)
        for previous, current in zip(items, items[1:], strict=False)
        if math.isclose(previous.end_seconds, current.start_seconds, abs_tol=1e-6)
    ]
    possible = len(contiguous_pairs)
    for previous, current in contiguous_pairs:
        previous_asset = (
            asset_by_id.get(previous.asset_id) if previous.asset_id else None
        ) or asset_by_path.get(previous.source_path)
        current_asset = (
            asset_by_id.get(current.asset_id) if current.asset_id else None
        ) or asset_by_path.get(current.source_path)
        first = _descriptor(previous_asset)
        second = _descriptor(current_asset)
        if first is not None and second is not None:
            distances.append(_distance(first, second))

    measured = len(distances)
    asset_counts = Counter(item.asset_id or item.source_path for item in items)
    unique_asset_count = len(asset_counts)
    entropy = (
        -sum(
            (count / len(items)) * math.log(count / len(items))
            for count in asset_counts.values()
        )
        if items
        else 0.0
    )
    normalized_entropy = (
        entropy / math.log(unique_asset_count)
        if unique_asset_count > 1
        else 0.0
    )
    return VisualSequenceMetrics(
        item_count=len(items),
        possible_transition_count=possible,
        measured_transition_count=measured,
        descriptor_coverage=measured / possible if possible else 0.0,
        mean_distance=fmean(distances) if distances else None,
        median_distance=median(distances) if distances else None,
        p95_distance=_percentile(distances, 0.95) if distances else None,
        max_distance=max(distances) if distances else None,
        unique_asset_count=unique_asset_count,
        unique_asset_ratio=unique_asset_count / len(items) if items else 0.0,
        repeated_item_count=len(items) - unique_asset_count,
        max_asset_use_count=max(asset_counts.values(), default=0),
        normalized_asset_entropy=normalized_entropy,
    )


def compare_visual_coherence(
    baseline: Timeline,
    candidate: Timeline,
    assets: Iterable[MediaAsset],
) -> VisualCoherenceEvaluation:
    """Compare two timelines against the same media-library descriptors."""
    asset_list = list(assets)
    baseline_metrics = evaluate_visual_sequence(baseline, asset_list)
    candidate_metrics = evaluate_visual_sequence(candidate, asset_list)
    if baseline_metrics.mean_distance is None or candidate_metrics.mean_distance is None:
        change = improvement = None
    else:
        change = candidate_metrics.mean_distance - baseline_metrics.mean_distance
        improvement = (
            (baseline_metrics.mean_distance - candidate_metrics.mean_distance)
            / baseline_metrics.mean_distance * 100
            if baseline_metrics.mean_distance > 0
            else None
        )
    return VisualCoherenceEvaluation(
        baseline=baseline_metrics,
        candidate=candidate_metrics,
        mean_distance_change=change,
        improvement_percent=improvement,
    )
