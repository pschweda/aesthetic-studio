"""Tests for timeline domain models and JSON serialization."""

from __future__ import annotations

import json

import pytest

from aesthetic_studio.project.models import (
    AudioTrack,
    TextOverlay,
    Timeline,
    TimelineFileError,
    TimelineItem,
    TimelineItemKind,
    TimelineValidationError,
)


def make_timeline() -> Timeline:
    return Timeline(
        name="Night Drive",
        width=1080,
        height=1920,
        frame_rate=29.97,
        items=[
            TimelineItem(
                source_path="media/clip.mp4",
                kind=TimelineItemKind.VIDEO,
                asset_id="asset-video-1",
                start_seconds=0,
                duration_seconds=2.5,
                source_in_seconds=4.25,
                item_id="item-1",
            ),
            TimelineItem(
                source_path="media/still.jpg",
                kind=TimelineItemKind.IMAGE,
                asset_id="asset-image-1",
                start_seconds=2.5,
                duration_seconds=3,
                item_id="item-2",
            ),
        ],
        audio_tracks=[
            AudioTrack(
                source_path="audio/song.wav",
                start_seconds=0,
                duration_seconds=5.5,
                source_in_seconds=12,
                track_id="audio-1",
                volume=0.8,
                fade_in_seconds=0.5,
                fade_out_seconds=1,
            )
        ],
        text_overlays=[
            TextOverlay(
                text="Night Drive",
                start_seconds=0.5,
                duration_seconds=2,
                x=0.5,
                y=0.82,
                font_family="Arial",
                font_size=64,
                color="#F5F1E8",
                opacity=0.9,
                alignment="center",
                overlay_id="text-1",
            )
        ],
        project_id="project-1",
    )


def test_timeline_json_round_trip_preserves_all_fields() -> None:
    timeline = make_timeline()
    restored = Timeline.from_dict(json.loads(json.dumps(timeline.to_dict())))

    assert restored == timeline
    assert restored.duration_seconds == 5.5
    assert restored.items[0].source_in_seconds == 4.25
    assert restored.audio_tracks[0].volume == 0.8
    assert restored.text_overlays[0].font_family == "Arial"


def test_timeline_serialization_is_versioned_and_json_compatible() -> None:
    payload = make_timeline().to_dict()

    assert payload["schema_version"] == 2
    assert payload["settings"] == {
        "width": 1080,
        "height": 1920,
        "frame_rate": 29.97,
        "transition_duration_seconds": 0.0,
        "color_brightness": 0.0,
        "color_contrast": 1.0,
        "color_saturation": 1.0,
        "color_gamma": 1.0,
        "blur_sigma": 0.0,
        "grain_strength": 0.0,
        "audio_reactive_motion": False,
        "audio_reactive_color": False,
        "audio_reactive_strength": 1.0,
        "audio_reactive_sensitivity": 1.0,
        "audio_reactive_sync_mode": "energy",
        "audio_reactive_brightness": 0.08,
        "audio_reactive_saturation": 0.2,
    }
    assert payload["items"][0]["kind"] == "video"
    assert isinstance(json.dumps(payload), str)


@pytest.mark.parametrize(
    ("kwargs", "message"),
    [
        ({"start_seconds": -1}, "start_seconds"),
        ({"duration_seconds": 0}, "duration_seconds"),
        ({"source_in_seconds": -0.1}, "source_in_seconds"),
    ],
)
def test_timeline_item_rejects_invalid_timing(kwargs: dict, message: str) -> None:
    values = {
        "source_path": "clip.mp4",
        "kind": TimelineItemKind.VIDEO,
        "start_seconds": 0,
        "duration_seconds": 1,
        "source_in_seconds": 0,
    }
    values.update(kwargs)

    with pytest.raises(TimelineValidationError, match=message):
        TimelineItem(**values)


@pytest.mark.parametrize(
    ("field", "value", "message"),
    [
        ("color_brightness", 1.1, "color_brightness"),
        ("color_contrast", -0.1, "color_contrast"),
        ("color_saturation", 3.1, "color_saturation"),
        ("color_gamma", 0.0, "color_gamma"),
        ("blur_sigma", 10.1, "blur_sigma"),
        ("grain_strength", float("nan"), "grain_strength"),
    ],
)
def test_timeline_validates_visual_treatment_ranges(field, value, message) -> None:
    with pytest.raises(TimelineValidationError, match=message):
        Timeline(**{field: value})


def test_legacy_timeline_defaults_visual_treatments_to_neutral() -> None:
    payload = make_timeline().to_dict()
    for field in (
        "color_brightness",
        "color_contrast",
        "color_saturation",
        "color_gamma",
        "blur_sigma",
        "grain_strength",
    ):
        payload["settings"].pop(field)

    restored = Timeline.from_dict(payload)

    assert restored.color_brightness == 0.0
    assert restored.color_contrast == 1.0
    assert restored.color_saturation == 1.0
    assert restored.color_gamma == 1.0
    assert restored.blur_sigma == 0.0
    assert restored.grain_strength == 0.0


def test_timeline_item_validates_visual_fades() -> None:
    with pytest.raises(TimelineValidationError, match="Visual fades"):
        TimelineItem(
            source_path="clip.mp4",
            kind=TimelineItemKind.VIDEO,
            start_seconds=0,
            duration_seconds=2,
            fade_in_seconds=1.5,
            fade_out_seconds=1,
        )

    with pytest.raises(TimelineValidationError, match="fade_in_seconds"):
        TimelineItem(
            source_path="clip.mp4",
            kind=TimelineItemKind.VIDEO,
            start_seconds=0,
            duration_seconds=2,
            fade_in_seconds=float("nan"),
        )


def test_older_timeline_items_default_visual_fades_to_zero() -> None:
    payload = make_timeline().to_dict()
    for item in payload["items"]:
        item.pop("fade_in_seconds")
        item.pop("fade_out_seconds")

    restored = Timeline.from_dict(payload)

    assert all(item.fade_in_seconds == 0 for item in restored.items)
    assert all(item.fade_out_seconds == 0 for item in restored.items)


def test_timeline_item_validates_image_motion_kind() -> None:
    with pytest.raises(TimelineValidationError, match="only be used with image"):
        TimelineItem(
            source_path="clip.mp4",
            kind=TimelineItemKind.VIDEO,
            start_seconds=0,
            duration_seconds=1,
            image_motion="zoom-in",
        )

    with pytest.raises(TimelineValidationError, match="image_motion"):
        TimelineItem(
            source_path="still.jpg",
            kind=TimelineItemKind.IMAGE,
            start_seconds=0,
            duration_seconds=1,
            image_motion="rotate",
        )


def test_image_item_rejects_nonzero_source_in_point() -> None:
    with pytest.raises(TimelineValidationError, match="Image timeline items"):
        TimelineItem(
            source_path="still.jpg",
            kind=TimelineItemKind.IMAGE,
            start_seconds=0,
            duration_seconds=2,
            source_in_seconds=1,
        )


def test_audio_track_rejects_fades_longer_than_duration() -> None:
    with pytest.raises(TimelineValidationError, match="Audio fades"):
        AudioTrack(
            source_path="song.wav",
            start_seconds=0,
            duration_seconds=2,
            fade_in_seconds=1.5,
            fade_out_seconds=1,
        )


def test_text_overlay_validates_normalized_position_and_alignment() -> None:
    with pytest.raises(TimelineValidationError, match="x must be at most 1"):
        TextOverlay(text="Title", start_seconds=0, duration_seconds=1, x=1.1)

    with pytest.raises(TimelineValidationError, match="alignment"):
        TextOverlay(text="Title", start_seconds=0, duration_seconds=1, alignment="middle")


def test_timeline_rejects_duplicate_element_ids() -> None:
    first = TimelineItem(
        source_path="a.mp4",
        kind=TimelineItemKind.VIDEO,
        start_seconds=0,
        duration_seconds=1,
        item_id="duplicate",
    )
    second = TimelineItem(
        source_path="b.mp4",
        kind=TimelineItemKind.VIDEO,
        start_seconds=1,
        duration_seconds=1,
        item_id="duplicate",
    )

    with pytest.raises(TimelineValidationError, match="IDs must be unique"):
        Timeline(items=[first, second])


def test_timeline_from_dict_rejects_unknown_schema_version() -> None:
    payload = make_timeline().to_dict()
    payload["schema_version"] = 99

    with pytest.raises(TimelineValidationError, match="Unsupported timeline schema version"):
        Timeline.from_dict(payload)


def test_empty_timeline_has_zero_duration() -> None:
    assert Timeline().duration_seconds == 0


def test_timeline_saves_and_loads_project_file(tmp_path) -> None:
    timeline = make_timeline()
    project_path = tmp_path / "projects" / "night-drive.json"

    timeline.save(project_path)
    restored = Timeline.load(project_path)

    assert restored == timeline
    assert project_path.is_file()
    assert project_path.read_text(encoding="utf-8").endswith("\n")


def test_timeline_load_reports_invalid_json_file(tmp_path) -> None:
    project_path = tmp_path / "broken.json"
    project_path.write_text("{not-json", encoding="utf-8")

    with pytest.raises(TimelineFileError, match="Could not load timeline"):
        Timeline.load(project_path)



def test_text_overlay_style_options_round_trip_and_old_projects_keep_defaults() -> None:
    overlay = TextOverlay(
        text="Styled title",
        start_seconds=0,
        duration_seconds=2,
        outline_width=3,
        outline_color="#112233",
        shadow_x=4,
        shadow_y=6,
        shadow_color="#445566",
        box_enabled=True,
        box_color="#778899",
        box_opacity=0.4,
        box_padding=18,
    )
    timeline = Timeline(text_overlays=[overlay])
    restored = Timeline.from_dict(json.loads(json.dumps(timeline.to_dict())))

    assert restored.text_overlays[0] == overlay

    old_payload = timeline.to_dict()
    old_payload["text_overlays"][0] = {
        key: value
        for key, value in old_payload["text_overlays"][0].items()
        if key in {
            "text", "start_seconds", "duration_seconds", "x", "y",
            "font_family", "font_size", "color", "opacity", "alignment",
            "overlay_id",
        }
    }
    old_overlay = Timeline.from_dict(old_payload).text_overlays[0]
    assert old_overlay.outline_width == 0
    assert old_overlay.shadow_x == 0
    assert old_overlay.shadow_y == 0
    assert old_overlay.box_enabled is False
    assert old_overlay.box_opacity == 0.65
    assert old_overlay.box_padding == 12


@pytest.mark.parametrize(
    ("kwargs", "message"),
    [
        ({"outline_width": 21}, "outline_width"),
        ({"shadow_x": -1}, "shadow_x"),
        ({"shadow_y": 51}, "shadow_y"),
        ({"box_padding": 101}, "box_padding"),
        ({"box_opacity": 1.1}, "box_opacity"),
        ({"box_enabled": 1}, "box_enabled"),
    ],
)
def test_text_overlay_rejects_invalid_style_settings(kwargs: dict, message: str) -> None:
    with pytest.raises(TimelineValidationError, match=message):
        TextOverlay(text="Title", start_seconds=0, duration_seconds=1, **kwargs)


def test_text_overlay_fade_settings_round_trip_and_default_compatibility() -> None:
    overlay = TextOverlay(
        text="Fading title",
        start_seconds=1,
        duration_seconds=4,
        fade_in_seconds=0.75,
        fade_out_seconds=1.25,
    )
    timeline = Timeline(text_overlays=[overlay])
    restored = Timeline.from_dict(json.loads(json.dumps(timeline.to_dict())))
    assert restored.text_overlays[0] == overlay

    payload = timeline.to_dict()
    payload["text_overlays"][0].pop("fade_in_seconds")
    payload["text_overlays"][0].pop("fade_out_seconds")
    legacy = Timeline.from_dict(payload).text_overlays[0]
    assert legacy.fade_in_seconds == 0
    assert legacy.fade_out_seconds == 0


@pytest.mark.parametrize(
    ("kwargs", "message"),
    [
        ({"fade_in_seconds": -0.1}, "fade_in_seconds"),
        ({"fade_out_seconds": -0.1}, "fade_out_seconds"),
        (
            {"fade_in_seconds": 1.5, "fade_out_seconds": 1.0},
            "cannot exceed the overlay duration",
        ),
    ],
)
def test_text_overlay_rejects_invalid_fade_settings(kwargs, message) -> None:
    with pytest.raises(TimelineValidationError, match=message):
        TextOverlay(text="Title", start_seconds=0, duration_seconds=2, **kwargs)



def test_audio_reactive_project_settings_round_trip_and_legacy_defaults() -> None:
    timeline = Timeline(
        audio_reactive_motion=True,
        audio_reactive_color=True,
        audio_reactive_strength=1.35,
        audio_reactive_sensitivity=1.5,
        audio_reactive_sync_mode="combined",
        audio_reactive_brightness=0.12,
        audio_reactive_saturation=0.45,
    )
    restored = Timeline.from_dict(json.loads(json.dumps(timeline.to_dict())))
    assert restored == timeline

    payload = timeline.to_dict()
    for field in (
        "audio_reactive_motion", "audio_reactive_color", "audio_reactive_strength",
        "audio_reactive_sensitivity", "audio_reactive_sync_mode",
        "audio_reactive_brightness", "audio_reactive_saturation",
    ):
        payload["settings"].pop(field)
    legacy = Timeline.from_dict(payload)
    assert legacy.audio_reactive_motion is False
    assert legacy.audio_reactive_color is False
    assert legacy.audio_reactive_strength == 1.0
    assert legacy.audio_reactive_sensitivity == 1.0
    assert legacy.audio_reactive_sync_mode == "energy"
    assert legacy.audio_reactive_brightness == 0.08
    assert legacy.audio_reactive_saturation == 0.20


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("audio_reactive_motion", 1),
        ("audio_reactive_color", "yes"),
        ("audio_reactive_strength", 2.1),
        ("audio_reactive_sensitivity", 0.1),
        ("audio_reactive_sync_mode", "random"),
        ("audio_reactive_brightness", 0.21),
        ("audio_reactive_saturation", -0.1),
    ],
)
def test_timeline_rejects_invalid_audio_reactive_settings(field, value) -> None:
    with pytest.raises(TimelineValidationError, match=field.split("_")[0] if field.startswith("audio_") else field):
        Timeline(**{field: value})
