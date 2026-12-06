"""Tests for optional text slide and scale animations."""

from __future__ import annotations

import pytest

from aesthetic_studio.project.models import TextOverlay, Timeline
from aesthetic_studio.rendering.ffmpeg import _text_overlay_filter


def test_text_animation_defaults_preserve_existing_projects() -> None:
    overlay = TextOverlay(text="Title", start_seconds=1, duration_seconds=0.25)

    assert overlay.animation_in == "none"
    assert overlay.animation_out == "none"
    assert overlay.animation_in_seconds == 0.5
    assert overlay.animation_out_seconds == 0.5
    assert overlay.animation_distance == 120


def test_text_animation_round_trip() -> None:
    timeline = Timeline(
        text_overlays=[
            TextOverlay(
                text="Title", start_seconds=1, duration_seconds=3,
                animation_in="slide-left", animation_out="scale",
                animation_in_seconds=0.4, animation_out_seconds=0.6,
                animation_distance=240,
            )
        ]
    )

    restored = Timeline.from_dict(timeline.to_dict())
    assert restored.text_overlays[0] == timeline.text_overlays[0]


@pytest.mark.parametrize(
    ("field", "value", "mode_field", "mode"),
    [
        ("animation_in", "bounce", "animation_in", "bounce"),
        ("animation_out", "fade", "animation_out", "fade"),
        ("animation_in_seconds", 0, "animation_in", "slide-left"),
        ("animation_out_seconds", -0.1, "animation_out", "scale"),
        ("animation_in_seconds", 4, "animation_in", "slide-left"),
        ("animation_distance", 0, "animation_in", "slide-left"),
        ("animation_distance", 1001, "animation_out", "slide-up"),
    ],
)
def test_invalid_text_animation_settings_are_rejected(field, value, mode_field, mode) -> None:
    with pytest.raises(ValueError):
        TextOverlay(
            text="Title", start_seconds=1, duration_seconds=3,
            **{field: value, mode_field: mode},
        )


def test_ffmpeg_filter_contains_slide_position_animation() -> None:
    overlay = TextOverlay(
        text="Title", start_seconds=1, duration_seconds=3,
        animation_in="slide-left", animation_in_seconds=0.5,
        animation_out="slide-down", animation_out_seconds=0.4,
        animation_distance=180,
    )
    timeline = Timeline(width=1920, height=1080, text_overlays=[overlay])

    result = _text_overlay_filter(overlay, 0, timeline, "v0")

    assert "x=" in result and "if(lt(t,1.5)" in result
    assert "y=" in result and "if(gt(t,3.6)" in result
    assert "180" in result


def test_ffmpeg_filter_contains_scale_font_animation() -> None:
    overlay = TextOverlay(
        text="Title", start_seconds=1, duration_seconds=3,
        animation_in="scale", animation_out="scale",
    )
    timeline = Timeline(text_overlays=[overlay])

    result = _text_overlay_filter(overlay, 0, timeline, "v0")

    assert "fontsize='round(48*(0.65+0.35*" in result
    assert "1-0.35*" in result
