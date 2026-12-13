"""Tests for deterministic mixed-media sequence generation."""

from __future__ import annotations

from pathlib import Path

import pytest

from aesthetic_studio.audio.analysis import AudioAnalysis, SyncEvent, SyncEventType
from aesthetic_studio.generation import (
    SequenceGenerationError,
    SequenceSettings,
    generate_sequence,
)
from aesthetic_studio.media.models import MediaAsset, MediaKind
from aesthetic_studio.project.models import TimelineItemKind


def make_asset(
    path: Path,
    *,
    kind: MediaKind,
    asset_id: str,
    duration: float | None = None,
    enabled: bool = True,
) -> MediaAsset:
    path.touch()
    return MediaAsset(
        asset_id=asset_id,
        path=str(path),
        kind=kind,
        file_size_bytes=100,
        duration_seconds=duration,
        width=640,
        height=360,
        enabled=enabled,
    )


def make_assets(tmp_path: Path) -> list[MediaAsset]:
    return [
        make_asset(tmp_path / "image-a.jpg", kind=MediaKind.IMAGE, asset_id="image-a"),
        make_asset(tmp_path / "image-b.jpg", kind=MediaKind.IMAGE, asset_id="image-b"),
        make_asset(tmp_path / "video-a.mp4", kind=MediaKind.VIDEO, asset_id="video-a", duration=20),
        make_asset(tmp_path / "video-b.mp4", kind=MediaKind.VIDEO, asset_id="video-b", duration=30),
    ]


def test_image_motion_defaults_to_static_and_accepts_zoom_modes() -> None:
    from aesthetic_studio.generation.sequence import SequenceSettings

    assert SequenceSettings().image_motion == "static"
    assert SequenceSettings(image_motion="zoom-in").image_motion == "zoom-in"
    assert SequenceSettings(image_motion="zoom-out").image_motion == "zoom-out"


@pytest.mark.parametrize(
    "motion",
    ["random", "zoom-in", "zoom-out", "pan-left", "pan-right", "pan-up", "pan-down"],
)
def test_image_motion_accepts_supported_modes(motion: str) -> None:
    assert SequenceSettings(image_motion=motion).image_motion == motion


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("color_brightness", 1.1),
        ("color_contrast", -0.1),
        ("color_saturation", 3.1),
        ("color_gamma", 0.0),
        ("blur_sigma", 10.1),
        ("grain_strength", float("nan")),
    ],
)
def test_sequence_settings_validate_visual_treatment_ranges(field, value) -> None:
    with pytest.raises(SequenceGenerationError, match=field):
        SequenceSettings(**{field: value})


def test_generation_carries_visual_treatments_into_project_settings(tmp_path: Path) -> None:
    settings = SequenceSettings(
        color_brightness=0.1,
        color_contrast=1.2,
        color_saturation=0.8,
        color_gamma=1.1,
        blur_sigma=2.5,
        grain_strength=24,
    )

    timeline = generate_sequence(make_assets(tmp_path), 8, settings)

    assert timeline.color_brightness == pytest.approx(0.1)
    assert timeline.color_contrast == pytest.approx(1.2)
    assert timeline.color_saturation == pytest.approx(0.8)
    assert timeline.color_gamma == pytest.approx(1.1)
    assert timeline.blur_sigma == pytest.approx(2.5)
    assert timeline.grain_strength == pytest.approx(24)


def test_random_image_motion_is_resolved_per_item_and_reproducible(
    tmp_path: Path,
) -> None:
    assets = [
        make_asset(tmp_path / f"image-{index}.jpg", kind=MediaKind.IMAGE, asset_id=f"image-{index}")
        for index in range(8)
    ]
    settings = SequenceSettings(
        image_min_seconds=1,
        image_max_seconds=1,
        image_motion="random",
        seed=123,
    )

    first = generate_sequence(assets, 40, settings)
    second = generate_sequence(assets, 40, settings)
    motions = {item.image_motion for item in first.items}

    assert first.to_dict() == second.to_dict()
    assert len(motions) > 1
    assert "random" not in motions
    assert motions <= {
        "zoom-in", "zoom-out",
        "pan-left", "pan-right", "pan-up", "pan-down",
    }


def test_image_motion_rejects_unsupported_mode() -> None:
    with pytest.raises(SequenceGenerationError, match="image_motion"):
        SequenceSettings(image_motion="diagonal-spin")


def test_generation_is_deterministic_for_same_seed(tmp_path: Path) -> None:
    assets = make_assets(tmp_path)
    settings = SequenceSettings(seed=42)
    first = generate_sequence(assets, 30, settings)
    second = generate_sequence(assets, 30, settings)

    assert first.to_dict() == second.to_dict()


def test_different_settings_produce_distinct_project_ids(tmp_path: Path) -> None:
    assets = make_assets(tmp_path)
    first = generate_sequence(assets, 30, SequenceSettings(seed=42))
    second = generate_sequence(assets, 30, SequenceSettings(seed=42, video_ratio=0.8))

    assert first.project_id != second.project_id


def test_generation_ends_exactly_at_target_duration(tmp_path: Path) -> None:
    timeline = generate_sequence(make_assets(tmp_path), 17.25, SequenceSettings(seed=8))

    assert timeline.duration_seconds == pytest.approx(17.25)
    assert timeline.items[-1].end_seconds == pytest.approx(17.25)
    assert all(
        item.start_seconds == pytest.approx(
            timeline.items[index - 1].end_seconds if index else 0
        )
        for index, item in enumerate(timeline.items)
    )


def test_video_source_in_points_are_within_valid_range(tmp_path: Path) -> None:
    assets = make_assets(tmp_path)
    timeline = generate_sequence(assets, 60, SequenceSettings(seed=17))

    for item in timeline.items:
        if item.kind is TimelineItemKind.VIDEO:
            source_duration = next(
                asset.duration_seconds for asset in assets if asset.asset_id == item.asset_id
            )
            assert item.source_in_seconds >= 0
            assert item.source_in_seconds + item.duration_seconds <= source_duration + 1e-9


def test_video_ratio_is_approximately_duration_weighted(tmp_path: Path) -> None:
    assets = make_assets(tmp_path)
    settings = SequenceSettings(
        video_min_seconds=1,
        video_max_seconds=1,
        image_min_seconds=1,
        image_max_seconds=1,
        video_ratio=0.7,
        seed=3,
    )
    timeline = generate_sequence(assets, 100, settings)
    video_duration = sum(
        item.duration_seconds for item in timeline.items if item.kind is TimelineItemKind.VIDEO
    )

    assert video_duration / timeline.duration_seconds == pytest.approx(0.7, abs=0.04)


def test_weighted_selection_favors_higher_weight_and_is_reproducible(
    tmp_path: Path,
) -> None:
    common = make_asset(
        tmp_path / "common.jpg", kind=MediaKind.IMAGE, asset_id="common"
    )
    preferred = make_asset(
        tmp_path / "preferred.jpg", kind=MediaKind.IMAGE, asset_id="preferred"
    )
    common.selection_weight = 1.0
    preferred.selection_weight = 9.0
    settings = SequenceSettings(
        image_min_seconds=1,
        image_max_seconds=1,
        video_ratio=0,
        no_repeat_window=0,
        seed=731,
    )

    first = generate_sequence([common, preferred], 500, settings)
    second = generate_sequence([common, preferred], 500, settings)
    preferred_count = sum(item.asset_id == "preferred" for item in first.items)

    assert first.to_dict() == second.to_dict()
    assert preferred_count > 430


def test_equal_selection_weights_preserve_seeded_generation(tmp_path: Path) -> None:
    assets = make_assets(tmp_path)
    first = generate_sequence(assets, 30, SequenceSettings(seed=42))
    second = generate_sequence(assets, 30, SequenceSettings(seed=42))

    assert first.to_dict() == second.to_dict()


def test_no_repeat_window_avoids_reusing_previous_asset(tmp_path: Path) -> None:
    assets = make_assets(tmp_path)
    timeline = generate_sequence(assets, 40, SequenceSettings(seed=2, no_repeat_window=1))

    for index, item in enumerate(timeline.items):
        if index:
            assert item.asset_id != timeline.items[index - 1].asset_id


def test_max_asset_reuses_limits_each_asset_usage(tmp_path: Path) -> None:
    image_a = make_asset(
        tmp_path / "limited-a.jpg", kind=MediaKind.IMAGE, asset_id="limited-a"
    )
    image_b = make_asset(
        tmp_path / "limited-b.jpg", kind=MediaKind.IMAGE, asset_id="limited-b"
    )
    timeline = generate_sequence(
        [image_a, image_b],
        8,
        SequenceSettings(
            image_min_seconds=2,
            image_max_seconds=2,
            max_asset_reuses=2,
            no_repeat_window=0,
            seed=14,
        ),
    )
    counts = {
        asset_id: sum(item.asset_id == asset_id for item in timeline.items)
        for asset_id in ("limited-a", "limited-b")
    }

    assert counts == {"limited-a": 2, "limited-b": 2}


def test_reuse_cap_falls_back_to_other_media_type_when_preferred_pool_is_exhausted(
    tmp_path: Path,
) -> None:
    image = make_asset(
        tmp_path / "fallback.jpg", kind=MediaKind.IMAGE, asset_id="fallback-image"
    )
    video = make_asset(
        tmp_path / "preferred.mp4",
        kind=MediaKind.VIDEO,
        asset_id="preferred-video",
        duration=2,
    )
    timeline = generate_sequence(
        [image, video],
        2,
        SequenceSettings(
            video_min_seconds=1,
            video_max_seconds=1,
            image_min_seconds=1,
            image_max_seconds=1,
            video_ratio=1,
            max_asset_reuses=1,
            no_repeat_window=0,
        ),
    )

    assert [item.kind for item in timeline.items] == [
        TimelineItemKind.VIDEO,
        TimelineItemKind.IMAGE,
    ]


def test_max_asset_reuses_fails_clearly_when_pool_is_exhausted(
    tmp_path: Path,
) -> None:
    image = make_asset(
        tmp_path / "single-limited.jpg", kind=MediaKind.IMAGE, asset_id="single-limited"
    )

    with pytest.raises(SequenceGenerationError, match="max_asset_reuses limit"):
        generate_sequence(
            [image],
            5,
            SequenceSettings(
                image_min_seconds=2,
                image_max_seconds=2,
                max_asset_reuses=1,
            ),
        )


def test_max_asset_reuses_is_reproducible(tmp_path: Path) -> None:
    assets = make_assets(tmp_path)
    settings = SequenceSettings(seed=29, max_asset_reuses=3)
    first = generate_sequence(assets, 20, settings)
    second = generate_sequence(assets, 20, settings)

    assert first.to_dict() == second.to_dict()
    assert all(
        sum(item.asset_id == asset.asset_id for item in first.items) <= 3
        for asset in assets
    )


def test_disabled_and_missing_assets_are_not_selected(tmp_path: Path) -> None:
    assets = make_assets(tmp_path)
    disabled = make_asset(
        tmp_path / "disabled.jpg",
        kind=MediaKind.IMAGE,
        asset_id="disabled",
        enabled=False,
    )
    missing = MediaAsset(
        asset_id="missing",
        path=str(tmp_path / "missing.jpg"),
        kind=MediaKind.IMAGE,
        file_size_bytes=100,
    )
    timeline = generate_sequence([*assets, disabled, missing], 20, SequenceSettings())

    selected = {item.asset_id for item in timeline.items}
    assert "disabled" not in selected
    assert "missing" not in selected


def test_short_video_is_used_without_invalid_in_point(tmp_path: Path) -> None:
    video = make_asset(
        tmp_path / "short.mp4",
        kind=MediaKind.VIDEO,
        asset_id="short",
        duration=0.2,
    )
    timeline = generate_sequence(
        [video],
        0.5,
        SequenceSettings(video_min_seconds=0.5, video_max_seconds=2, video_ratio=1),
    )

    assert timeline.items[0].duration_seconds == pytest.approx(0.2)
    assert timeline.items[0].source_in_seconds == 0


def test_single_asset_can_repeat_when_repeat_window_exceeds_pool(tmp_path: Path) -> None:
    image = make_asset(tmp_path / "only.jpg", kind=MediaKind.IMAGE, asset_id="only")
    timeline = generate_sequence([image], 8, SequenceSettings(no_repeat_window=3))

    assert len(timeline.items) > 1
    assert {item.asset_id for item in timeline.items} == {"only"}


@pytest.mark.parametrize(
    "kwargs",
    [
        {"video_min_seconds": 0},
        {"video_min_seconds": 3, "video_max_seconds": 2},
        {"image_min_seconds": 4, "image_max_seconds": 2},
        {"video_ratio": -0.1},
        {"video_ratio": 1.1},
        {"visual_coherence_weight": -0.1},
        {"visual_coherence_weight": 1.1},
        {"no_repeat_window": -1},
        {"max_asset_reuses": 0},
        {"max_asset_reuses": -1},
        {"max_asset_reuses": 1.5},
        {"seed": 1.5},
        {"width": 0},
    ],
)
def test_settings_reject_invalid_values(kwargs: dict) -> None:
    with pytest.raises(SequenceGenerationError):
        SequenceSettings(**kwargs)


@pytest.mark.parametrize("duration", [0, -1, float("inf"), float("nan")])
def test_generation_rejects_invalid_target_duration(tmp_path: Path, duration: float) -> None:
    with pytest.raises(SequenceGenerationError, match="target_duration_seconds"):
        generate_sequence(make_assets(tmp_path), duration)


def test_generation_requires_at_least_one_usable_visual_asset(tmp_path: Path) -> None:
    with pytest.raises(SequenceGenerationError, match="No enabled"):
        generate_sequence([], 10)


def test_generation_supports_image_only_and_video_only_libraries(tmp_path: Path) -> None:
    image = make_asset(tmp_path / "only.jpg", kind=MediaKind.IMAGE, asset_id="image")
    video = make_asset(tmp_path / "only.mp4", kind=MediaKind.VIDEO, asset_id="video", duration=10)

    image_timeline = generate_sequence([image], 5)
    video_timeline = generate_sequence([video], 5, SequenceSettings(video_ratio=1))

    assert all(item.kind is TimelineItemKind.IMAGE for item in image_timeline.items)
    assert all(item.kind is TimelineItemKind.VIDEO for item in video_timeline.items)


def make_audio_analysis(
    duration: float = 6.0,
    events: list[SyncEvent] | None = None,
) -> AudioAnalysis:
    return AudioAnalysis(
        source_path="track.mp3",
        duration_seconds=duration,
        events=events or [],
        analysis_method="test",
        analysis_id="test-analysis",
    )


def test_lyric_phrase_events_can_drive_generated_cut_boundaries(tmp_path: Path) -> None:
    assets = [
        make_asset(tmp_path / "lyric-a.jpg", kind=MediaKind.IMAGE, asset_id="lyric-a"),
        make_asset(tmp_path / "lyric-b.jpg", kind=MediaKind.IMAGE, asset_id="lyric-b"),
    ]
    analysis = make_audio_analysis(
        events=[
            SyncEvent(
                2.08,
                SyncEventType.LYRIC_PHRASE,
                event_id="phrase-one",
                label="First line",
            ),
            SyncEvent(
                4.06,
                SyncEventType.LYRIC_PHRASE,
                event_id="phrase-two",
                label="Second line",
            ),
            SyncEvent(2.01, SyncEventType.BEAT, event_id="beat-one"),
        ]
    )
    settings = SequenceSettings(
        video_ratio=0,
        sync_interval_seconds=2,
        sync_tolerance_seconds=0.15,
        sync_min_gap_seconds=0.5,
        sync_event_types=(SyncEventType.LYRIC_PHRASE,),
    )

    timeline = generate_sequence(assets, 6, settings, audio_analysis=analysis)

    assert [item.start_seconds for item in timeline.items] == pytest.approx(
        [0, 2.08, 4.06]
    )
    assert [item.duration_seconds for item in timeline.items] == pytest.approx(
        [2.08, 1.98, 1.94]
    )


def test_combined_beat_and_lyric_events_choose_nearest_eligible_event(
    tmp_path: Path,
) -> None:
    image = make_asset(
        tmp_path / "combined-sync.jpg",
        kind=MediaKind.IMAGE,
        asset_id="combined-sync",
    )
    analysis = make_audio_analysis(
        events=[
            SyncEvent(
                1.96,
                SyncEventType.BEAT,
                event_id="beat",
            ),
            SyncEvent(
                2.04,
                SyncEventType.LYRIC_WORD,
                event_id="lyric-word",
                label="hello",
            ),
        ]
    )
    settings = SequenceSettings(
        video_ratio=0,
        sync_interval_seconds=2,
        sync_tolerance_seconds=0.1,
        sync_min_gap_seconds=0.5,
        sync_event_types=(SyncEventType.BEAT, SyncEventType.LYRIC_WORD),
    )

    timeline = generate_sequence([image], 4, settings, audio_analysis=analysis)

    assert timeline.items[1].start_seconds == pytest.approx(1.96)


def test_sync_event_types_reject_empty_unknown_and_duplicate_values() -> None:
    with pytest.raises(SequenceGenerationError, match="at least one"):
        SequenceSettings(sync_event_types=())

    with pytest.raises(SequenceGenerationError, match="unsupported"):
        SequenceSettings(sync_event_types=("not-an-event",))

    with pytest.raises(SequenceGenerationError, match="duplicates"):
        SequenceSettings(
            sync_event_types=(SyncEventType.BEAT, SyncEventType.BEAT)
        )


def test_audio_analysis_snaps_generated_sequence_boundaries(tmp_path: Path) -> None:
    assets = [
        make_asset(tmp_path / "sync-a.jpg", kind=MediaKind.IMAGE, asset_id="sync-a"),
        make_asset(tmp_path / "sync-b.jpg", kind=MediaKind.IMAGE, asset_id="sync-b"),
    ]
    analysis = make_audio_analysis(
        events=[
            SyncEvent(1.9, SyncEventType.BEAT, event_id="beat-one"),
            SyncEvent(4.1, SyncEventType.ONSET, event_id="onset-two"),
        ]
    )
    settings = SequenceSettings(
        video_ratio=0,
        sync_interval_seconds=2,
        sync_tolerance_seconds=0.2,
        sync_min_gap_seconds=0.5,
        seed=7,
    )

    timeline = generate_sequence(assets, 6, settings, audio_analysis=analysis)

    assert [item.duration_seconds for item in timeline.items] == pytest.approx(
        [1.9, 2.2, 1.9]
    )
    assert [item.start_seconds for item in timeline.items] == pytest.approx(
        [0, 1.9, 4.1]
    )
    assert timeline.duration_seconds == pytest.approx(6)


def test_audio_synchronized_video_segments_stay_within_source_bounds(
    tmp_path: Path,
) -> None:
    video = make_asset(
        tmp_path / "sync-video.mp4",
        kind=MediaKind.VIDEO,
        asset_id="sync-video",
        duration=10,
    )
    timeline = generate_sequence(
        [video],
        6,
        SequenceSettings(video_ratio=1, sync_interval_seconds=2, seed=19),
        audio_analysis=make_audio_analysis(),
    )

    assert len(timeline.items) == 3
    for item in timeline.items:
        assert item.kind is TimelineItemKind.VIDEO
        assert item.source_in_seconds >= 0
        assert item.source_in_seconds + item.duration_seconds <= 10 + 1e-9


def test_audio_sync_uses_images_when_no_video_is_long_enough(tmp_path: Path) -> None:
    image = make_asset(tmp_path / "fallback-sync.jpg", kind=MediaKind.IMAGE, asset_id="fallback")
    video = make_asset(
        tmp_path / "too-short-sync.mp4",
        kind=MediaKind.VIDEO,
        asset_id="short-sync",
        duration=1,
    )
    timeline = generate_sequence(
        [image, video],
        4,
        SequenceSettings(video_ratio=1, sync_interval_seconds=2),
        audio_analysis=make_audio_analysis(duration=4),
    )

    assert all(item.kind is TimelineItemKind.IMAGE for item in timeline.items)


def test_audio_sync_fails_when_only_video_sources_are_too_short(tmp_path: Path) -> None:
    video = make_asset(
        tmp_path / "too-short-only.mp4",
        kind=MediaKind.VIDEO,
        asset_id="short-only",
        duration=1,
    )

    with pytest.raises(SequenceGenerationError, match="No video source is long enough"):
        generate_sequence(
            [video],
            4,
            SequenceSettings(video_ratio=1, sync_interval_seconds=2),
            audio_analysis=make_audio_analysis(duration=4),
        )


def test_audio_sync_rejects_target_longer_than_analysis(tmp_path: Path) -> None:
    image = make_asset(tmp_path / "analysis-too-short.jpg", kind=MediaKind.IMAGE, asset_id="img")

    with pytest.raises(SequenceGenerationError, match="audio-synchronized cuts"):
        generate_sequence(
            [image],
            7,
            SequenceSettings(video_ratio=0),
            audio_analysis=make_audio_analysis(duration=6),
        )


def test_audio_synchronized_generation_is_deterministic(tmp_path: Path) -> None:
    assets = make_assets(tmp_path)
    analysis = make_audio_analysis(
        events=[
            SyncEvent(1.95, SyncEventType.BEAT, event_id="beat-a"),
            SyncEvent(4.05, SyncEventType.BEAT, event_id="beat-b"),
        ]
    )
    settings = SequenceSettings(seed=51, sync_interval_seconds=2)

    first = generate_sequence(assets, 6, settings, audio_analysis=analysis)
    second = generate_sequence(assets, 6, settings, audio_analysis=analysis)

    assert first.to_dict() == second.to_dict()



def _set_visual_descriptor(
    asset: MediaAsset, *, brightness: float, hue_bin: int
) -> None:
    distribution = [0.0] * 9
    distribution[hue_bin] = 1.0
    asset.visual_analysis_version = 1
    asset.visual_brightness = brightness
    asset.visual_color_distribution = distribution


def test_visual_coherence_prefers_similar_candidates_reproducibly(
    tmp_path: Path,
) -> None:
    import random

    from aesthetic_studio.generation.sequence import _choose_asset

    previous = make_asset(
        tmp_path / "previous-blue.jpg", kind=MediaKind.IMAGE, asset_id="previous-blue"
    )
    similar = make_asset(
        tmp_path / "similar-blue.jpg", kind=MediaKind.IMAGE, asset_id="similar-blue"
    )
    different = make_asset(
        tmp_path / "different-red.jpg", kind=MediaKind.IMAGE, asset_id="different-red"
    )
    _set_visual_descriptor(previous, brightness=0.5, hue_bin=5)
    _set_visual_descriptor(similar, brightness=0.5, hue_bin=5)
    _set_visual_descriptor(different, brightness=0.5, hue_bin=0)

    rng = random.Random(12)
    selected = [
        _choose_asset(
            [similar, different],
            [],
            {},
            rng,
            0,
            None,
            previous_asset=previous,
            visual_coherence_weight=1.0,
        )
        for _ in range(250)
    ]

    assert sum(asset.asset_id == "similar-blue" for asset in selected) > 210


def test_visual_coherence_increases_adjacent_color_consistency(
    tmp_path: Path,
) -> None:
    from dataclasses import replace

    assets = [
        make_asset(
            tmp_path / f"blue-{index}.jpg",
            kind=MediaKind.IMAGE,
            asset_id=f"blue-{index}",
        )
        for index in range(2)
    ] + [
        make_asset(
            tmp_path / f"red-{index}.jpg",
            kind=MediaKind.IMAGE,
            asset_id=f"red-{index}",
        )
        for index in range(2)
    ]
    for asset in assets:
        _set_visual_descriptor(
            asset,
            brightness=0.5,
            hue_bin=5 if asset.asset_id.startswith("blue") else 0,
        )
    base = SequenceSettings(
        image_min_seconds=1,
        image_max_seconds=1,
        video_ratio=0,
        no_repeat_window=0,
        seed=2026,
    )
    baseline = generate_sequence(assets, 400, base)
    coherent = generate_sequence(
        assets, 400, replace(base, visual_coherence_weight=1.0)
    )

    def same_palette_ratio(timeline) -> float:
        matches = sum(
            timeline.items[index].asset_id.split("-")[0]
            == timeline.items[index - 1].asset_id.split("-")[0]
            for index in range(1, len(timeline.items))
        )
        return matches / (len(timeline.items) - 1)

    assert same_palette_ratio(coherent) > same_palette_ratio(baseline) + 0.25
    assert coherent.to_dict() == generate_sequence(
        assets, 400, replace(base, visual_coherence_weight=1.0)
    ).to_dict()


def test_visual_coherence_falls_back_when_descriptors_are_missing(
    tmp_path: Path,
) -> None:
    assets = make_assets(tmp_path)
    base = SequenceSettings(seed=91)
    disabled = generate_sequence(assets, 30, base)
    enabled_without_analysis = generate_sequence(
        assets, 30, SequenceSettings(seed=91, visual_coherence_weight=1.0)
    )

    assert [item.asset_id for item in enabled_without_analysis.items] == [
        item.asset_id for item in disabled.items
    ]


def test_category_mix_targets_category_share_independent_of_asset_count(
    tmp_path: Path,
) -> None:
    assets = [
        make_asset(
            tmp_path / f"nature-{index}.jpg",
            kind=MediaKind.IMAGE,
            asset_id=f"nature-{index}",
        )
        for index in range(8)
    ] + [
        make_asset(
            tmp_path / f"abstract-{index}.jpg",
            kind=MediaKind.IMAGE,
            asset_id=f"abstract-{index}",
        )
        for index in range(2)
    ]
    for asset in assets[:8]:
        asset.category = "Nature"
    for asset in assets[8:]:
        asset.category = "Abstract"

    settings = SequenceSettings(
        image_min_seconds=1,
        image_max_seconds=1,
        video_ratio=0,
        no_repeat_window=0,
        seed=1402,
        category_weights=(("Nature", 0.7), ("Abstract", 0.3)),
    )
    timeline = generate_sequence(assets, 1000, settings)
    nature_count = sum(item.asset_id.startswith("nature-") for item in timeline.items)

    assert nature_count / len(timeline.items) == pytest.approx(0.7, abs=0.06)
    assert timeline.to_dict() == generate_sequence(assets, 1000, settings).to_dict()


def test_category_mix_is_not_skewed_by_category_asset_count(tmp_path: Path) -> None:
    assets = [
        make_asset(
            tmp_path / f"nature-{index}.jpg",
            kind=MediaKind.IMAGE,
            asset_id=f"nature-{index}",
        )
        for index in range(20)
    ] + [
        make_asset(tmp_path / "abstract.jpg", kind=MediaKind.IMAGE, asset_id="abstract")
    ]
    for asset in assets[:-1]:
        asset.category = "Nature"
    assets[-1].category = "Abstract"

    timeline = generate_sequence(
        assets,
        1000,
        SequenceSettings(
            image_min_seconds=1,
            image_max_seconds=1,
            video_ratio=0,
            no_repeat_window=0,
            seed=91,
            category_weights=(("Nature", 0.5), ("Abstract", 0.5)),
        ),
    )
    nature_count = sum(item.asset_id.startswith("nature-") for item in timeline.items)

    assert nature_count / len(timeline.items) == pytest.approx(0.5, abs=0.06)


@pytest.mark.parametrize(
    "category_weights",
    [
        (("", 1),),
        (("Nature", 0),),
        (("Nature", -1),),
        (("Nature", float("nan")),),
        (("Nature", 1), ("nature", 2)),
        (("Nature", True),),
    ],
)
def test_settings_reject_invalid_category_weights(category_weights) -> None:
    with pytest.raises(SequenceGenerationError, match="(?i)category"):
        SequenceSettings(category_weights=category_weights)


def test_settings_normalize_category_weights_and_accept_json_lists() -> None:
    settings = SequenceSettings(category_weights=[["Nature", 70], ["Abstract", 30]])

    assert settings.category_weights == (("Nature", 0.7), ("Abstract", 0.3))


def test_category_mix_rejects_categories_missing_from_eligible_library(
    tmp_path: Path,
) -> None:
    image = make_asset(tmp_path / "nature.jpg", kind=MediaKind.IMAGE, asset_id="nature")
    image.category = "Nature"

    with pytest.raises(SequenceGenerationError, match="no eligible assets"):
        generate_sequence(
            [image],
            5,
            SequenceSettings(category_weights=(("Abstract", 1),)),
        )



def test_visual_variants_keep_clip_timing_and_text_unchanged(tmp_path: Path) -> None:
    from aesthetic_studio.generation.sequence import generate_visual_variants
    from aesthetic_studio.project.models import TextOverlay
    assets = make_assets(tmp_path)
    template = generate_sequence(
        assets, 12,
        SequenceSettings(video_min_seconds=2, video_max_seconds=2,
                         image_min_seconds=2, image_max_seconds=2, seed=11),
    )
    template.text_overlays.append(
        TextOverlay(text="unchanged", start_seconds=1, duration_seconds=2)
    )
    variants = generate_visual_variants(
        template, assets, (101, 202), SequenceSettings(no_repeat_window=0)
    )
    assert len(variants) == 2
    expected = [(i.start_seconds, i.duration_seconds, i.kind) for i in template.items]
    for variant in variants:
        assert [(i.start_seconds, i.duration_seconds, i.kind) for i in variant.items] == expected
        assert variant.to_dict()["text_overlays"] == template.to_dict()["text_overlays"]
        for item in variant.items:
            if item.kind is TimelineItemKind.VIDEO:
                duration = next(a.duration_seconds for a in assets if a.asset_id == item.asset_id)
                assert item.source_in_seconds + item.duration_seconds <= duration + 1e-9



def test_beat_aware_generation_respects_each_media_type_range(tmp_path: Path) -> None:
    assets = make_assets(tmp_path)
    analysis = AudioAnalysis(
        source_path="track.wav",
        duration_seconds=12.0,
        events=[
            SyncEvent(time_seconds=value, event_type=SyncEventType.BEAT, strength=0.8)
            for value in (1.7, 3.8, 5.9, 8.0, 10.1)
        ],
    )
    timeline = generate_sequence(
        assets,
        12.0,
        SequenceSettings(
            video_min_seconds=0.5,
            video_max_seconds=2.0,
            image_min_seconds=2.0,
            image_max_seconds=5.0,
            beat_aware_durations=True,
            seed=42,
        ),
        audio_analysis=analysis,
    )

    assert len({round(item.duration_seconds, 2) for item in timeline.items}) > 1
    for item in timeline.items:
        if item.kind is TimelineItemKind.VIDEO:
            assert 0.5 <= item.duration_seconds <= 2.0
        else:
            assert 2.0 <= item.duration_seconds <= 5.0


def test_beat_aware_generation_requires_audio_analysis(tmp_path: Path) -> None:
    with pytest.raises(SequenceGenerationError, match="requires analyzed soundtrack"):
        generate_sequence(
            make_assets(tmp_path),
            12.0,
            SequenceSettings(beat_aware_durations=True),
        )


@pytest.mark.parametrize("motion", ["static", "zoom-in", "pan-left"])
def test_bulk_variants_preserve_image_motion(tmp_path: Path, motion: str) -> None:
    from aesthetic_studio.generation.sequence import generate_visual_variants

    assets = make_assets(tmp_path)
    template = generate_sequence(
        assets, 12, SequenceSettings(video_ratio=0, image_motion=motion, seed=11)
    )
    variants = generate_visual_variants(template, assets, (101, 202, 303))

    assert template.items
    for variant in variants:
        assert [item.image_motion for item in variant.items] == [
            item.image_motion for item in template.items
        ]
