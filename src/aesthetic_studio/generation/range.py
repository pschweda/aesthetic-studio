"""Non-destructive regeneration of selected visual timeline ranges."""

from __future__ import annotations

import math
from collections.abc import Iterable
from dataclasses import replace

from aesthetic_studio.generation.sequence import (
    SequenceGenerationError,
    SequenceSettings,
    generate_sequence,
)
from aesthetic_studio.media.models import MediaAsset
from aesthetic_studio.project.models import Timeline, TimelineItem


class RangeRegenerationError(ValueError):
    """Raised when a selected timeline range cannot be regenerated."""


def regenerate_selected_range(
    timeline: Timeline,
    assets: Iterable[MediaAsset],
    start_item: int,
    end_item: int,
    settings: SequenceSettings | None = None,
    *,
    fade_in_seconds: float = 0.0,
    fade_out_seconds: float = 0.0,
) -> Timeline:
    """Regenerate an inclusive, one-based item range while retaining locked items.

    The selected range keeps its original start and end times. Locked items inside
    it are retained as fixed anchors; each unlocked gap between anchors is generated
    independently. The reuse cap and no-repeat history apply independently within
    each unlocked gap. Audio tracks, text overlays, project identity and project
    settings are copied unchanged. The input timeline is never mutated.
    """
    if isinstance(start_item, bool) or not isinstance(start_item, int) or start_item < 1:
        raise RangeRegenerationError("start_item must be a one-based positive item number.")
    if isinstance(end_item, bool) or not isinstance(end_item, int) or end_item < start_item:
        raise RangeRegenerationError(
            "end_item must be an integer greater than or equal to start_item."
        )
    if end_item > len(timeline.items):
        raise RangeRegenerationError(
            f"Selected item {end_item} does not exist; project contains "
            f"{len(timeline.items)} item(s)."
        )
    for name, value in (
        ("fade_in_seconds", fade_in_seconds),
        ("fade_out_seconds", fade_out_seconds),
    ):
        if (
            isinstance(value, bool)
            or not isinstance(value, (int, float))
            or not math.isfinite(value)
            or value < 0
        ):
            raise RangeRegenerationError(f"{name} must be a finite non-negative number.")

    selected = timeline.items[start_item - 1 : end_item]
    range_start = selected[0].start_seconds
    range_end = selected[-1].end_seconds
    if range_end <= range_start:
        raise RangeRegenerationError("The selected range must have a positive duration.")

    for previous, current in zip(selected, selected[1:], strict=False):
        if not math.isclose(previous.end_seconds, current.start_seconds, abs_tol=1e-7):
            raise RangeRegenerationError(
                "Selected timeline items must be contiguous; gaps or overlaps are not supported."
            )

    if all(item.locked for item in selected):
        raise RangeRegenerationError(
            "The selected range contains no unlocked items to regenerate."
        )

    generation_settings = settings or SequenceSettings(
        width=timeline.width,
        height=timeline.height,
        frame_rate=timeline.frame_rate,
    )
    if (
        generation_settings.width != timeline.width
        or generation_settings.height != timeline.height
        or not math.isclose(generation_settings.frame_rate, timeline.frame_rate)
    ):
        raise RangeRegenerationError(
            "Generation width, height and frame rate must match the existing project."
        )

    asset_list = list(assets)
    regenerated: list[TimelineItem] = []
    cursor = range_start
    gap_index = 0

    def append_generated_gap(gap_start: float, gap_end: float) -> None:
        nonlocal gap_index
        gap_duration = gap_end - gap_start
        if gap_duration <= 1e-7:
            return
        gap_settings = replace(generation_settings, seed=generation_settings.seed + gap_index)
        try:
            generated = generate_sequence(asset_list, gap_duration, gap_settings)
        except SequenceGenerationError as exc:
            raise RangeRegenerationError(str(exc)) from exc
        for generated_item in generated.items:
            regenerated.append(
                replace(
                    generated_item,
                    start_seconds=generated_item.start_seconds + gap_start,
                    fade_in_seconds=fade_in_seconds,
                    fade_out_seconds=fade_out_seconds,
                )
            )
        gap_index += 1

    for item in selected:
        if not item.locked:
            continue
        append_generated_gap(cursor, item.start_seconds)
        regenerated.append(item)
        cursor = item.end_seconds

    append_generated_gap(cursor, range_end)
    if not regenerated:
        raise RangeRegenerationError("The selected range did not produce any timeline items.")

    updated_items = [
        *timeline.items[: start_item - 1],
        *regenerated,
        *timeline.items[end_item:],
    ]
    try:
        return Timeline(
            name=timeline.name,
            width=timeline.width,
            height=timeline.height,
            frame_rate=timeline.frame_rate,
            transition_duration_seconds=timeline.transition_duration_seconds,
            color_brightness=timeline.color_brightness,
            color_contrast=timeline.color_contrast,
            color_saturation=timeline.color_saturation,
            color_gamma=timeline.color_gamma,
            blur_sigma=timeline.blur_sigma,
            grain_strength=timeline.grain_strength,
            audio_reactive_motion=timeline.audio_reactive_motion,
            audio_reactive_color=timeline.audio_reactive_color,
            audio_reactive_strength=timeline.audio_reactive_strength,
            audio_reactive_sensitivity=timeline.audio_reactive_sensitivity,
            audio_reactive_sync_mode=timeline.audio_reactive_sync_mode,
            audio_reactive_brightness=timeline.audio_reactive_brightness,
            audio_reactive_saturation=timeline.audio_reactive_saturation,
            items=updated_items,
            audio_tracks=list(timeline.audio_tracks),
            text_overlays=list(timeline.text_overlays),
            lyrics=timeline.lyrics,
            project_id=timeline.project_id,
            schema_version=timeline.schema_version,
        )
    except (TypeError, ValueError) as exc:
        raise RangeRegenerationError(f"Regenerated timeline is invalid: {exc}") from exc
