"""Tests for non-destructive selected-range regeneration."""

from __future__ import annotations

from pathlib import Path

import pytest

from aesthetic_studio.generation import SequenceSettings, regenerate_selected_range
from aesthetic_studio.generation.range import RangeRegenerationError
from aesthetic_studio.media.models import MediaAsset, MediaKind
from aesthetic_studio.project.models import (
    AudioTrack,
    TextOverlay,
    Timeline,
    TimelineItem,
    TimelineItemKind,
)


def image_asset(path: Path, asset_id: str) -> MediaAsset:
    path.touch()
    return MediaAsset(
        asset_id=asset_id,
        path=str(path),
        kind=MediaKind.IMAGE,
        file_size_bytes=100,
        width=640,
        height=360,
    )


def make_timeline(tmp_path: Path) -> Timeline:
    sources = [tmp_path / f"source-{index}.jpg" for index in range(5)]
    for source in sources:
        source.touch()
    return Timeline(
        name="Existing project",
        width=1280,
        height=720,
        frame_rate=25,
        project_id="stable-project",
        items=[
            TimelineItem(
                source_path=str(sources[0]), kind=TimelineItemKind.IMAGE,
                start_seconds=0, duration_seconds=2, item_id="before",
            ),
            TimelineItem(
                source_path=str(sources[1]), kind=TimelineItemKind.IMAGE,
                start_seconds=2, duration_seconds=2, item_id="replace-a",
            ),
            TimelineItem(
                source_path=str(sources[2]), kind=TimelineItemKind.IMAGE,
                start_seconds=4, duration_seconds=2, item_id="anchor", locked=True,
            ),
            TimelineItem(
                source_path=str(sources[3]), kind=TimelineItemKind.IMAGE,
                start_seconds=6, duration_seconds=2, item_id="replace-b",
            ),
            TimelineItem(
                source_path=str(sources[4]), kind=TimelineItemKind.IMAGE,
                start_seconds=8, duration_seconds=2, item_id="after",
            ),
        ],
        audio_tracks=[
            AudioTrack(source_path="song.mp3", start_seconds=0, duration_seconds=10)
        ],
        text_overlays=[
            TextOverlay(text="Title", start_seconds=1, duration_seconds=3)
        ],
    )


def test_regenerates_selected_items_and_keeps_locked_anchor_and_other_project_data(
    tmp_path: Path,
) -> None:
    timeline = make_timeline(tmp_path)
    assets = [
        image_asset(tmp_path / "new-a.jpg", "new-a"),
        image_asset(tmp_path / "new-b.jpg", "new-b"),
    ]
    original = timeline.to_dict()

    updated = regenerate_selected_range(
        timeline,
        assets,
        2,
        4,
        SequenceSettings(
            image_min_seconds=1,
            image_max_seconds=1,
            seed=21,
            width=1280,
            height=720,
            frame_rate=25,
        ),
    )

    assert timeline.to_dict() == original
    assert updated.project_id == timeline.project_id
    assert updated.name == timeline.name
    assert (updated.width, updated.height, updated.frame_rate) == (1280, 720, 25)
    assert updated.audio_tracks == timeline.audio_tracks
    assert updated.text_overlays == timeline.text_overlays
    assert updated.items[0].item_id == "before"
    assert updated.items[-1].item_id == "after"
    locked = next(item for item in updated.items if item.item_id == "anchor")
    assert locked == timeline.items[2]
    assert locked.locked is True
    assert all(
        item.asset_id in {"new-a", "new-b"}
        for item in updated.items[1:-2]
        if item.item_id != "anchor"
    )
    assert updated.items[1].start_seconds == pytest.approx(2)
    assert updated.items[-2].end_seconds == pytest.approx(8)
    assert all(
        current.start_seconds == pytest.approx(previous.end_seconds)
        for previous, current in zip(updated.items, updated.items[1:], strict=False)
    )


def test_selected_range_without_locked_items_is_replaced_at_same_duration(
    tmp_path: Path,
) -> None:
    timeline = make_timeline(tmp_path)
    timeline.items[2].locked = False
    assets = [image_asset(tmp_path / "replacement.jpg", "replacement")]

    updated = regenerate_selected_range(
        timeline,
        assets,
        2,
        4,
        SequenceSettings(
            image_min_seconds=1.5,
            image_max_seconds=1.5,
            seed=5,
            width=1280,
            height=720,
            frame_rate=25,
        ),
    )

    assert updated.items[0] == timeline.items[0]
    assert updated.items[-1] == timeline.items[-1]
    assert updated.items[1].start_seconds == pytest.approx(2)
    assert updated.items[-2].end_seconds == pytest.approx(8)
    assert sum(item.duration_seconds for item in updated.items[1:-1]) == pytest.approx(6)


def test_regeneration_is_deterministic_for_same_seed(tmp_path: Path) -> None:
    timeline = make_timeline(tmp_path)
    assets = [
        image_asset(tmp_path / "det-a.jpg", "det-a"),
        image_asset(tmp_path / "det-b.jpg", "det-b"),
    ]
    settings = SequenceSettings(
        image_min_seconds=1,
        image_max_seconds=1,
        seed=17,
        width=1280,
        height=720,
        frame_rate=25,
    )

    first = regenerate_selected_range(timeline, assets, 2, 4, settings)
    second = regenerate_selected_range(timeline, assets, 2, 4, settings)

    assert first.to_dict() == second.to_dict()


@pytest.mark.parametrize(
    ("start", "end", "message"),
    [
        (0, 1, "start_item"),
        (3, 2, "end_item"),
        (1, 99, "does not exist"),
    ],
)
def test_invalid_item_ranges_are_rejected(
    tmp_path: Path, start: int, end: int, message: str
) -> None:
    with pytest.raises(RangeRegenerationError, match=message):
        regenerate_selected_range(make_timeline(tmp_path), [], start, end)


def test_all_locked_range_is_rejected(tmp_path: Path) -> None:
    timeline = make_timeline(tmp_path)
    timeline.items[1].locked = True
    timeline.items[3].locked = True

    with pytest.raises(RangeRegenerationError, match="no unlocked items"):
        regenerate_selected_range(timeline, [], 2, 4)


def test_selected_range_requires_contiguous_items(tmp_path: Path) -> None:
    timeline = make_timeline(tmp_path)
    timeline.items[2].start_seconds += 0.5

    with pytest.raises(RangeRegenerationError, match="contiguous"):
        regenerate_selected_range(timeline, [], 2, 4)


def test_generation_settings_must_match_project_dimensions(tmp_path: Path) -> None:
    with pytest.raises(RangeRegenerationError, match="must match"):
        regenerate_selected_range(
            make_timeline(tmp_path),
            [image_asset(tmp_path / "asset.jpg", "asset")],
            2,
            4,
            SequenceSettings(width=1920, height=1080),
        )


def test_fades_are_applied_to_generated_items_but_not_locked_items(tmp_path: Path) -> None:
    timeline = make_timeline(tmp_path)
    assets = [image_asset(tmp_path / "fade.jpg", "fade")]

    updated = regenerate_selected_range(
        timeline,
        assets,
        2,
        4,
        SequenceSettings(
            image_min_seconds=1,
            image_max_seconds=1,
            width=1280,
            height=720,
            frame_rate=25,
        ),
        fade_in_seconds=0.1,
        fade_out_seconds=0.2,
    )

    for item in updated.items:
        if item.locked:
            assert item.fade_in_seconds == 0
            assert item.fade_out_seconds == 0
        elif item.asset_id == "fade":
            assert item.fade_in_seconds == 0.1
            assert item.fade_out_seconds == 0.2



def test_range_regeneration_preserves_audio_reactive_project_settings(tmp_path: Path) -> None:
    timeline = make_timeline(tmp_path)
    timeline.audio_reactive_motion = True
    timeline.audio_reactive_color = True
    timeline.audio_reactive_strength = 1.4
    timeline.audio_reactive_sensitivity = 1.5
    timeline.audio_reactive_sync_mode = "combined"
    timeline.audio_reactive_brightness = 0.12
    timeline.audio_reactive_saturation = 0.45
    assets = [image_asset(tmp_path / "replacement.jpg", "replacement")]

    regenerated = regenerate_selected_range(
        timeline,
        assets,
        2,
        2,
        SequenceSettings(
            width=timeline.width,
            height=timeline.height,
            frame_rate=timeline.frame_rate,
            video_ratio=0,
            image_min_seconds=2,
            image_max_seconds=2,
        ),
    )

    assert regenerated.audio_reactive_motion is True
    assert regenerated.audio_reactive_color is True
    assert regenerated.audio_reactive_strength == pytest.approx(1.4)
    assert regenerated.audio_reactive_sensitivity == pytest.approx(1.5)
    assert regenerated.audio_reactive_sync_mode == "combined"
    assert regenerated.audio_reactive_brightness == pytest.approx(0.12)
    assert regenerated.audio_reactive_saturation == pytest.approx(0.45)
