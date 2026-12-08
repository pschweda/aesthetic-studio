"""Deterministic generation of mixed image/video timeline sequences."""

from __future__ import annotations

import json
import math
import random
import uuid
from collections.abc import Iterable
from dataclasses import asdict, dataclass, replace
from pathlib import Path

from aesthetic_studio.audio.analysis import AudioAnalysis, SyncEventType
from aesthetic_studio.audio.sync import SyncPlanningError, plan_beat_aware_cuts, plan_sync_cuts
from aesthetic_studio.media.models import (
    VISUAL_DESCRIPTOR_VERSION,
    MediaAsset,
    MediaKind,
)
from aesthetic_studio.project.models import Timeline, TimelineItem, TimelineItemKind


class SequenceGenerationError(ValueError):
    """Raised when a sequence cannot be generated from the supplied inputs."""


@dataclass(frozen=True, slots=True)
class SequenceSettings:
    """Validated controls for generating a mixed-media visual sequence.

    video_ratio is the target share of timeline duration occupied by video.
    A seed of zero is a valid, reproducible seed; use another integer to create
    a different deterministic sequence.
    """

    video_min_seconds: float = 0.5
    video_max_seconds: float = 2.0
    image_min_seconds: float = 2.0
    image_max_seconds: float = 5.0
    video_ratio: float = 0.5
    no_repeat_window: int = 1
    max_asset_reuses: int | None = None
    seed: int = 0
    width: int = 1920
    height: int = 1080
    frame_rate: float = 30.0
    fit_mode: str = "cover"
    image_motion: str = "static"
    sync_interval_seconds: float = 1.5
    beat_aware_durations: bool = False
    sync_tolerance_seconds: float = 0.15
    sync_min_gap_seconds: float = 0.25
    visual_coherence_weight: float = 0.0
    category_weights: tuple[tuple[str, float], ...] = ()
    sync_event_types: tuple[SyncEventType, ...] = (
        SyncEventType.BEAT,
        SyncEventType.ONSET,
    )
    project_name: str = "Generated sequence"
    transition_duration_seconds: float = 0.0
    color_brightness: float = 0.0
    color_contrast: float = 1.0
    color_saturation: float = 1.0
    color_gamma: float = 1.0
    blur_sigma: float = 0.0
    grain_strength: float = 0.0
    audio_reactive_motion: bool = False
    audio_reactive_color: bool = False
    audio_reactive_strength: float = 1.0
    audio_reactive_sensitivity: float = 1.0
    audio_reactive_sync_mode: str = "energy"
    audio_reactive_brightness: float = 0.08
    audio_reactive_saturation: float = 0.20

    def __post_init__(self) -> None:
        for name in (
            "video_min_seconds",
            "video_max_seconds",
            "image_min_seconds",
            "image_max_seconds",
            "frame_rate",
            "sync_interval_seconds",
            "sync_min_gap_seconds",
        ):
            value = getattr(self, name)
            if isinstance(value, bool) or not isinstance(value, (int, float)):
                raise SequenceGenerationError(f"{name} must be a number.")
            if not math.isfinite(value) or value <= 0:
                raise SequenceGenerationError(f"{name} must be finite and greater than zero.")
        if (
            isinstance(self.transition_duration_seconds, bool)
            or not isinstance(self.transition_duration_seconds, (int, float))
            or not math.isfinite(self.transition_duration_seconds)
            or self.transition_duration_seconds < 0
        ):
            raise SequenceGenerationError(
                "transition_duration_seconds must be finite and non-negative."
            )
        for name, value, minimum, maximum in (
            ("color_brightness", self.color_brightness, -1.0, 1.0),
            ("color_contrast", self.color_contrast, 0.0, 2.0),
            ("color_saturation", self.color_saturation, 0.0, 3.0),
            ("color_gamma", self.color_gamma, 0.1, 10.0),
            ("blur_sigma", self.blur_sigma, 0.0, 10.0),
            ("grain_strength", self.grain_strength, 0.0, 100.0),
        ):
            if (
                isinstance(value, bool)
                or not isinstance(value, (int, float))
                or not math.isfinite(value)
                or not minimum <= value <= maximum
            ):
                raise SequenceGenerationError(
                    f"{name} must be finite and between {minimum:g} and {maximum:g}."
                )
        if not isinstance(self.beat_aware_durations, bool):
            raise SequenceGenerationError("beat_aware_durations must be a boolean.")
        if not isinstance(self.audio_reactive_motion, bool) or not isinstance(
            self.audio_reactive_color, bool
        ):
            raise SequenceGenerationError("Audio-reactive enable flags must be booleans.")
        for name, value, minimum, maximum in (
            ("audio_reactive_strength", self.audio_reactive_strength, 0.0, 2.0),
            ("audio_reactive_sensitivity", self.audio_reactive_sensitivity, 0.25, 3.0),
            ("audio_reactive_brightness", self.audio_reactive_brightness, 0.0, 0.2),
            ("audio_reactive_saturation", self.audio_reactive_saturation, 0.0, 1.0),
        ):
            if (
                isinstance(value, bool) or not isinstance(value, (int, float))
                or not math.isfinite(value) or not minimum <= value <= maximum
            ):
                raise SequenceGenerationError(
                    f"{name} must be finite and between {minimum:g} and {maximum:g}."
                )
        if (
            not isinstance(self.audio_reactive_sync_mode, str)
            or self.audio_reactive_sync_mode not in {"energy", "combined", "events"}
        ):
            raise SequenceGenerationError(
                "audio_reactive_sync_mode must be energy, combined or events."
            )
        if (
            isinstance(self.visual_coherence_weight, bool)
            or not isinstance(self.visual_coherence_weight, (int, float))
            or not math.isfinite(self.visual_coherence_weight)
            or not 0 <= self.visual_coherence_weight <= 1
        ):
            raise SequenceGenerationError(
                "visual_coherence_weight must be between 0 and 1."
            )
        if not isinstance(self.category_weights, (tuple, list)):
            raise SequenceGenerationError(
                "category_weights must be a sequence of (category, weight) pairs."
            )
        normalized_category_weights: list[tuple[str, float]] = []
        seen_categories: set[str] = set()
        for entry in self.category_weights:
            if not isinstance(entry, (tuple, list)) or len(entry) != 2:
                raise SequenceGenerationError(
                    "Each category_weights entry must contain a category and weight."
                )
            category, weight = entry
            if not isinstance(category, str) or not category.strip():
                raise SequenceGenerationError("Category names must be non-empty strings.")
            if (
                isinstance(weight, bool)
                or not isinstance(weight, (int, float))
                or not math.isfinite(weight)
                or weight <= 0
            ):
                raise SequenceGenerationError(
                    f"Category weight for '{category}' must be finite and greater than zero."
                )
            key = category.strip().casefold()
            if key in seen_categories:
                raise SequenceGenerationError(
                    "category_weights cannot contain duplicate categories."
                )
            seen_categories.add(key)
            normalized_category_weights.append((category.strip(), float(weight)))
        if normalized_category_weights:
            total_weight = sum(weight for _, weight in normalized_category_weights)
            normalized_category_weights = [
                (category, weight / total_weight)
                for category, weight in normalized_category_weights
            ]
        object.__setattr__(self, "category_weights", tuple(normalized_category_weights))
        if (
            isinstance(self.sync_tolerance_seconds, bool)
            or not isinstance(self.sync_tolerance_seconds, (int, float))
            or not math.isfinite(self.sync_tolerance_seconds)
            or self.sync_tolerance_seconds < 0
        ):
            raise SequenceGenerationError(
                "sync_tolerance_seconds must be finite and non-negative."
            )
        if self.sync_min_gap_seconds > self.sync_interval_seconds:
            raise SequenceGenerationError(
                "sync_min_gap_seconds cannot exceed sync_interval_seconds."
            )
        if not isinstance(self.sync_event_types, (tuple, list)):
            raise SequenceGenerationError("sync_event_types must be a non-empty sequence.")
        try:
            selected_event_types = tuple(
                SyncEventType(event_type) for event_type in self.sync_event_types
            )
        except (TypeError, ValueError) as exc:
            raise SequenceGenerationError(
                "sync_event_types contains an unsupported event type."
            ) from exc
        if not selected_event_types:
            raise SequenceGenerationError("sync_event_types must contain at least one event type.")
        if len(selected_event_types) != len(set(selected_event_types)):
            raise SequenceGenerationError("sync_event_types cannot contain duplicates.")
        object.__setattr__(self, "sync_event_types", selected_event_types)
        if self.video_min_seconds > self.video_max_seconds:
            raise SequenceGenerationError("video_min_seconds cannot exceed video_max_seconds.")
        if self.image_min_seconds > self.image_max_seconds:
            raise SequenceGenerationError("image_min_seconds cannot exceed image_max_seconds.")
        if (
            isinstance(self.video_ratio, bool)
            or not isinstance(self.video_ratio, (int, float))
            or not math.isfinite(self.video_ratio)
            or not 0 <= self.video_ratio <= 1
        ):
            raise SequenceGenerationError("video_ratio must be between 0 and 1.")
        if (
            isinstance(self.no_repeat_window, bool)
            or not isinstance(self.no_repeat_window, int)
            or self.no_repeat_window < 0
        ):
            raise SequenceGenerationError("no_repeat_window must be a non-negative integer.")
        if self.max_asset_reuses is not None and (
            isinstance(self.max_asset_reuses, bool)
            or not isinstance(self.max_asset_reuses, int)
            or self.max_asset_reuses < 1
        ):
            raise SequenceGenerationError(
                "max_asset_reuses must be a positive integer or None."
            )
        if isinstance(self.seed, bool) or not isinstance(self.seed, int):
            raise SequenceGenerationError("seed must be an integer.")
        for name in ("width", "height"):
            value = getattr(self, name)
            if isinstance(value, bool) or not isinstance(value, int) or value <= 0:
                raise SequenceGenerationError(f"{name} must be a positive integer.")
        if not isinstance(self.fit_mode, str) or self.fit_mode not in {
            "cover",
            "contain",
            "stretch",
        }:
            raise SequenceGenerationError("fit_mode must be cover, contain or stretch.")
        if self.image_motion not in {
            "static", "random", "zoom-in", "zoom-out",
            "pan-left", "pan-right", "pan-up", "pan-down",
        }:
            raise SequenceGenerationError(
                "image_motion must be static, random, zoom-in, zoom-out, "
                "pan-left, pan-right, pan-up or pan-down."
            )
        if not isinstance(self.project_name, str) or not self.project_name.strip():
            raise SequenceGenerationError("project_name must be a non-empty string.")


def _usable_assets(assets: Iterable[MediaAsset]) -> tuple[list[MediaAsset], list[MediaAsset]]:
    images: list[MediaAsset] = []
    videos: list[MediaAsset] = []
    for asset in assets:
        if not asset.enabled or not Path(asset.path).is_file():
            continue
        if asset.kind is MediaKind.IMAGE:
            images.append(asset)
        elif asset.kind is MediaKind.VIDEO:
            duration = asset.duration_seconds
            if (
                isinstance(duration, (int, float))
                and not isinstance(duration, bool)
                and math.isfinite(duration)
                and duration > 0
            ):
                videos.append(asset)
    return images, videos


def _visual_descriptor(asset: MediaAsset) -> tuple[float, tuple[float, ...]] | None:
    """Return a validated current-version descriptor, or None when unavailable."""
    brightness = asset.visual_brightness
    distribution = asset.visual_color_distribution
    if asset.visual_analysis_version != VISUAL_DESCRIPTOR_VERSION:
        return None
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
    normalized = tuple(value / total for value in distribution)
    return float(brightness), normalized


def _visual_distance(
    first: tuple[float, tuple[float, ...]],
    second: tuple[float, tuple[float, ...]],
) -> float:
    """Return a 0-1 distance combining luminance and hue-distribution change."""
    brightness_distance = abs(first[0] - second[0])
    divergence = 0.0
    for left, right in zip(first[1], second[1], strict=True):
        midpoint = (left + right) / 2
        if left > 0:
            divergence += 0.5 * left * math.log2(left / midpoint)
        if right > 0:
            divergence += 0.5 * right * math.log2(right / midpoint)
    color_distance = math.sqrt(max(0.0, min(1.0, divergence)))
    return 0.5 * brightness_distance + 0.5 * color_distance


def _choose_asset(
    candidates: list[MediaAsset],
    recent_ids: list[str],
    usage_counts: dict[str, int],
    rng: random.Random,
    repeat_window: int,
    max_reuses: int | None,
    previous_asset: MediaAsset | None = None,
    visual_coherence_weight: float = 0.0,
    category_weights: tuple[tuple[str, float], ...] = (),
) -> MediaAsset:
    available = candidates
    if max_reuses is not None:
        available = [
            asset for asset in available
            if usage_counts.get(asset.asset_id, 0) < max_reuses
        ]
        if not available:
            raise SequenceGenerationError(
                "The max_asset_reuses limit has been reached for every eligible "
                "asset of the required media type. Add more assets or increase the limit."
            )
    if repeat_window:
        excluded = set(recent_ids[-repeat_window:])
        filtered = [asset for asset in available if asset.asset_id not in excluded]
        if filtered:
            available = filtered
    if category_weights:
        targets = {category.casefold(): weight for category, weight in category_weights}
        category_pools: dict[str, list[MediaAsset]] = {}
        for asset in available:
            key = asset.category.casefold()
            if key in targets:
                category_pools.setdefault(key, []).append(asset)
        if category_pools:
            categories = list(category_pools)
            selected_category = rng.choices(
                categories, weights=[targets[key] for key in categories], k=1
            )[0]
            available = category_pools[selected_category]
    previous_descriptor = (
        _visual_descriptor(previous_asset) if previous_asset is not None else None
    )
    weights = []
    for asset in available:
        weight = asset.selection_weight
        candidate_descriptor = _visual_descriptor(asset)
        if previous_descriptor is not None and candidate_descriptor is not None:
            distance = _visual_distance(previous_descriptor, candidate_descriptor)
            weight *= math.exp(-4.0 * visual_coherence_weight * distance)
        weights.append(weight)
    return rng.choices(available, weights=weights, k=1)[0]


def _has_remaining_assets(
    candidates: list[MediaAsset],
    usage_counts: dict[str, int],
    max_reuses: int | None,
) -> bool:
    """Return whether a media pool still contains an asset below its reuse cap."""
    return max_reuses is None or any(
        usage_counts.get(asset.asset_id, 0) < max_reuses for asset in candidates
    )


def generate_sequence(
    assets: Iterable[MediaAsset],
    target_duration_seconds: float,
    settings: SequenceSettings | None = None,
    *,
    audio_analysis: AudioAnalysis | None = None,
) -> Timeline:
    """Create a reproducible timeline from enabled, existing image/video assets.

    The target video ratio is measured by timeline duration, not item count.
    The final item is shortened when needed so the visual sequence ends exactly
    at the requested target duration. Video source in-points are always selected
    from the valid range for the chosen segment.
    """
    settings = settings or SequenceSettings()
    if (
        isinstance(target_duration_seconds, bool)
        or not isinstance(target_duration_seconds, (int, float))
        or not math.isfinite(target_duration_seconds)
        or target_duration_seconds <= 0
    ):
        raise SequenceGenerationError(
            "target_duration_seconds must be finite and greater than zero."
        )

    if audio_analysis is not None and not isinstance(audio_analysis, AudioAnalysis):
        raise SequenceGenerationError("audio_analysis must be an AudioAnalysis instance or None.")
    if settings.beat_aware_durations and audio_analysis is None:
        raise SequenceGenerationError("beat_aware_durations requires analyzed soundtrack events.")

    images, videos = _usable_assets(assets)
    if not images and not videos:
        raise SequenceGenerationError(
            "No enabled, existing image or usable video assets were found."
        )
    if settings.category_weights:
        available_categories = {
            asset.category.casefold() for asset in (*images, *videos)
        }
        missing_categories = [
            category for category, _ in settings.category_weights
            if category.casefold() not in available_categories
        ]
        if missing_categories:
            raise SequenceGenerationError(
                "Configured category mix contains categories with no eligible assets: "
                + ", ".join(missing_categories)
            )

    rng = random.Random(settings.seed)
    items: list[TimelineItem] = []
    recent_ids: list[str] = []
    usage_counts: dict[str, int] = {}
    previous_asset: MediaAsset | None = None
    elapsed = 0.0
    video_elapsed = 0.0
    identity_payload = {
        "seed": settings.seed,
        "target_duration_seconds": target_duration_seconds,
        "settings": asdict(settings),
        "audio_analysis": audio_analysis.to_dict() if audio_analysis is not None else None,
        "assets": sorted(
            (
                asset.asset_id,
                asset.path,
                asset.kind.value,
                asset.duration_seconds,
                asset.selection_weight,
                asset.category,
                asset.visual_analysis_version,
                asset.visual_brightness,
                tuple(asset.visual_dominant_colors),
                tuple(asset.visual_color_distribution),
            )
            for asset in (*images, *videos)
        ),
    }
    identity = json.dumps(identity_payload, sort_keys=True, separators=(",", ":"))
    project_id = str(uuid.uuid5(uuid.NAMESPACE_URL, f"aesthetic-studio:{identity}"))

    sync_boundaries: list[float] = []
    if audio_analysis is not None:
        try:
            if settings.beat_aware_durations:
                sync_cuts = plan_beat_aware_cuts(
                    audio_analysis,
                    target_duration_seconds=target_duration_seconds,
                    min_duration_seconds=min(
                        settings.image_min_seconds, settings.video_min_seconds
                    ),
                    max_duration_seconds=max(
                        settings.image_max_seconds, settings.video_max_seconds
                    ),
                    event_types=settings.sync_event_types,
                )
            else:
                sync_cuts = plan_sync_cuts(
                    audio_analysis,
                    target_duration_seconds=target_duration_seconds,
                    interval_seconds=settings.sync_interval_seconds,
                    tolerance_seconds=settings.sync_tolerance_seconds,
                    min_gap_seconds=settings.sync_min_gap_seconds,
                    event_types=settings.sync_event_types,
                )
        except SyncPlanningError as exc:
            raise SequenceGenerationError(f"Could not plan audio-synchronized cuts: {exc}") from exc
        sync_boundaries = [
            0.0,
            *(cut.cut_time_seconds for cut in sync_cuts),
            target_duration_seconds,
        ]

    sync_segment_index = 0
    while elapsed < target_duration_seconds:
        remaining = target_duration_seconds - elapsed
        segment_duration_target = remaining
        eligible_videos = videos
        if audio_analysis is not None:
            segment_duration_target = sync_boundaries[sync_segment_index + 1] - elapsed
            eligible_videos = [
                asset for asset in videos
                if float(asset.duration_seconds) >= segment_duration_target
            ]

        if settings.beat_aware_durations:
            eligible_videos = videos
        if not images:
            if audio_analysis is not None and not eligible_videos:
                raise SequenceGenerationError(
                    "No video source is long enough for an audio-synchronized segment. "
                    "Add images or use a shorter sync interval."
                )
            kind = MediaKind.VIDEO
        elif not eligible_videos:
            kind = MediaKind.IMAGE
        elif settings.video_ratio <= 0:
            kind = MediaKind.IMAGE
        elif settings.video_ratio >= 1:
            kind = MediaKind.VIDEO
        else:
            current_ratio = video_elapsed / elapsed if elapsed else settings.video_ratio
            kind = MediaKind.VIDEO if current_ratio < settings.video_ratio else MediaKind.IMAGE

        if settings.beat_aware_durations:
            if kind is MediaKind.VIDEO and not (
                settings.video_min_seconds <= segment_duration_target <= settings.video_max_seconds
            ):
                if images and (
                    settings.image_min_seconds
                    <= segment_duration_target
                    <= settings.image_max_seconds
                ):
                    kind = MediaKind.IMAGE
                else:
                    raise SequenceGenerationError(
                        "Beat-aware timing selected a duration outside the configured "
                        "video and image ranges. Adjust the duration limits."
                    )
            elif kind is MediaKind.IMAGE and not (
                settings.image_min_seconds <= segment_duration_target <= settings.image_max_seconds
            ):
                if videos and (
                    settings.video_min_seconds
                    <= segment_duration_target
                    <= settings.video_max_seconds
                ):
                    kind = MediaKind.VIDEO
                    eligible_videos = [
                        asset for asset in videos
                        if float(asset.duration_seconds) >= segment_duration_target
                    ]
                else:
                    raise SequenceGenerationError(
                        "Beat-aware timing selected a duration outside the configured "
                        "image and video ranges. Adjust the duration limits."
                    )
        if settings.max_asset_reuses is not None:
            preferred_assets = eligible_videos if kind is MediaKind.VIDEO else images
            alternative_assets = images if kind is MediaKind.VIDEO else eligible_videos
            if not _has_remaining_assets(
                preferred_assets, usage_counts, settings.max_asset_reuses
            ) and _has_remaining_assets(
                alternative_assets, usage_counts, settings.max_asset_reuses
            ):
                kind = (
                    MediaKind.IMAGE
                    if kind is MediaKind.VIDEO
                    else MediaKind.VIDEO
                )

        if settings.beat_aware_durations:
            valid_for_kind = (
                (
                    settings.video_min_seconds
                    <= segment_duration_target
                    <= settings.video_max_seconds
                )
                if kind is MediaKind.VIDEO
                else (
                    settings.image_min_seconds
                    <= segment_duration_target
                    <= settings.image_max_seconds
                )
            )
            if not valid_for_kind:
                raise SequenceGenerationError(
                    "The selected media type cannot satisfy this beat-aware clip duration. "
                    "Adjust the media-type duration ranges or video share."
                )
        if kind is MediaKind.VIDEO:
            asset = _choose_asset(
                eligible_videos, recent_ids, usage_counts, rng,
                settings.no_repeat_window, settings.max_asset_reuses,
                previous_asset, settings.visual_coherence_weight,
                settings.category_weights,
            )
            source_duration = float(asset.duration_seconds)
            if audio_analysis is not None:
                segment_duration = segment_duration_target
            else:
                upper = min(settings.video_max_seconds, source_duration)
                lower = min(settings.video_min_seconds, upper)
                segment_duration = min(rng.uniform(lower, upper), remaining)
            max_in_point = max(0.0, source_duration - segment_duration)
            source_in = rng.uniform(0.0, max_in_point) if max_in_point else 0.0
            item_kind = TimelineItemKind.VIDEO
        else:
            asset = _choose_asset(
                images, recent_ids, usage_counts, rng,
                settings.no_repeat_window, settings.max_asset_reuses,
                previous_asset, settings.visual_coherence_weight,
                settings.category_weights,
            )
            if audio_analysis is not None:
                segment_duration = segment_duration_target
            else:
                segment_duration = min(
                    rng.uniform(settings.image_min_seconds, settings.image_max_seconds),
                    remaining,
                )
            source_in = 0.0
            item_kind = TimelineItemKind.IMAGE

        image_motion = "static"
        if item_kind is TimelineItemKind.IMAGE:
            image_motion = settings.image_motion
            if image_motion == "random":
                image_motion = rng.choice(
                    (
                        "zoom-in",
                        "zoom-out",
                        "pan-left",
                        "pan-right",
                        "pan-up",
                        "pan-down",
                    )
                )

        item_id = str(
            uuid.uuid5(
                uuid.NAMESPACE_URL,
                f"{project_id}:item:{len(items)}:{asset.asset_id}",
            )
        )
        items.append(
            TimelineItem(
                source_path=asset.path,
                kind=item_kind,
                asset_id=asset.asset_id,
                start_seconds=elapsed,
                duration_seconds=segment_duration,
                source_in_seconds=source_in,
                item_id=item_id,
                fit_mode=settings.fit_mode,
                image_motion=image_motion,
            )
        )
        recent_ids.append(asset.asset_id)
        previous_asset = asset
        usage_counts[asset.asset_id] = usage_counts.get(asset.asset_id, 0) + 1
        elapsed += segment_duration
        if item_kind is TimelineItemKind.VIDEO:
            video_elapsed += segment_duration
        if audio_analysis is not None:
            sync_segment_index += 1

    return Timeline(
        name=settings.project_name,
        width=settings.width,
        height=settings.height,
        frame_rate=settings.frame_rate,
        transition_duration_seconds=settings.transition_duration_seconds,
        color_brightness=settings.color_brightness,
        color_contrast=settings.color_contrast,
        color_saturation=settings.color_saturation,
        color_gamma=settings.color_gamma,
        blur_sigma=settings.blur_sigma,
        grain_strength=settings.grain_strength,
        audio_reactive_motion=settings.audio_reactive_motion,
        audio_reactive_color=settings.audio_reactive_color,
        audio_reactive_strength=settings.audio_reactive_strength,
        audio_reactive_sensitivity=settings.audio_reactive_sensitivity,
        audio_reactive_sync_mode=settings.audio_reactive_sync_mode,
        audio_reactive_brightness=settings.audio_reactive_brightness,
        audio_reactive_saturation=settings.audio_reactive_saturation,
        items=items,
        project_id=project_id,
    )


def generate_visual_variants(
    template: Timeline,
    assets: Iterable[MediaAsset],
    seeds: Iterable[int],
    settings: SequenceSettings | None = None,
) -> tuple[Timeline, ...]:
    """Create seed-specific visuals while preserving all template timing and overlays."""
    if not isinstance(template, Timeline):
        raise SequenceGenerationError("template must be a Timeline instance.")
    seed_values = tuple(seeds)
    if not seed_values:
        raise SequenceGenerationError("At least one variant seed is required.")
    if any(isinstance(seed, bool) or not isinstance(seed, int) for seed in seed_values):
        raise SequenceGenerationError("Every variant seed must be an integer.")
    if len(seed_values) != len(set(seed_values)):
        raise SequenceGenerationError("Variant seeds cannot contain duplicates.")
    settings = settings or SequenceSettings()
    images, videos = _usable_assets(assets)
    variants: list[Timeline] = []
    motions = ("zoom-in", "zoom-out", "pan-left", "pan-right", "pan-up", "pan-down")
    for seed in seed_values:
        rng = random.Random(seed)
        usage: dict[str, int] = {}
        recent: list[str] = []
        previous: MediaAsset | None = None
        new_items: list[TimelineItem] = []
        for index, item in enumerate(template.items):
            if item.locked:
                new_items.append(replace(item))
                continue
            candidates = images if item.kind is TimelineItemKind.IMAGE else [
                asset for asset in videos
                if float(asset.duration_seconds) >= item.duration_seconds
            ]
            if not candidates:
                raise SequenceGenerationError(
                    f"No eligible source can fill template clip {index + 1}."
                )
            asset = _choose_asset(
                candidates, recent, usage, rng, settings.no_repeat_window,
                settings.max_asset_reuses, previous, settings.visual_coherence_weight,
                settings.category_weights,
            )
            source_duration = float(asset.duration_seconds or 0)
            max_in = max(0.0, source_duration - item.duration_seconds)
            source_in = rng.uniform(0.0, max_in) if max_in else 0.0
            motion = rng.choice(motions) if item.kind is TimelineItemKind.IMAGE else "static"
            item_id = str(uuid.uuid5(
                uuid.NAMESPACE_URL,
                f"aesthetic-studio:variant:{template.project_id}:{seed}:{index}:{asset.asset_id}",
            ))
            new_items.append(replace(
                item, source_path=asset.path, asset_id=asset.asset_id,
                source_in_seconds=source_in, image_motion=motion, item_id=item_id,
            ))
            recent.append(asset.asset_id)
            usage[asset.asset_id] = usage.get(asset.asset_id, 0) + 1
            previous = asset
        variants.append(replace(
            template, name=f"{template.name} (seed {seed})", items=new_items,
            project_id=str(uuid.uuid5(
                uuid.NAMESPACE_URL,
                f"aesthetic-studio:variant-project:{template.project_id}:{seed}",
            )),
        ))
    return tuple(variants)
