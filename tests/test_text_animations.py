"""Tests for optional text slide and scale animations."""

from __future__ import annotations

from pathlib import Path

import pytest

from aesthetic_studio.gui.text_preview import visible_text_at_time
from aesthetic_studio.project.models import (
    TextOverlay,
    Timeline,
    TimelineItem,
    TimelineItemKind,
)
from aesthetic_studio.rendering.ffmpeg import (
    _text_overlay_filter,
    build_ffmpeg_command,
)


def test_text_animation_defaults_preserve_existing_projects() -> None:
    overlay = TextOverlay(text="Title", start_seconds=1, duration_seconds=0.25)

    assert overlay.animation_in == "none"
    assert overlay.animation_out == "none"
    assert overlay.animation_in_seconds == 0.5
    assert overlay.animation_out_seconds == 0.5
    assert overlay.animation_distance == 120
    assert overlay.background_enabled is False
    assert overlay.background_color == "#000000"
    assert overlay.background_opacity == 1.0


def test_text_animation_round_trip() -> None:
    timeline = Timeline(
        text_overlays=[
            TextOverlay(
                text="Title", start_seconds=1, duration_seconds=3,
                animation_in="slide-left", animation_out="scale",
                animation_in_seconds=0.4, animation_out_seconds=0.6,
                animation_distance=240,
                background_enabled=True,
                background_color="#B8F000",
                background_opacity=0.9,
            )
        ]
    )

    restored = Timeline.from_dict(timeline.to_dict())
    assert restored.text_overlays[0] == timeline.text_overlays[0]


@pytest.mark.parametrize(
    ("field", "value", "mode_field", "mode"),
    [
        ("animation_in", "elastic", "animation_in", "elastic"),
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


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("background_enabled", 1),
        ("background_color", ""),
        ("background_opacity", -0.1),
        ("background_opacity", 1.1),
    ],
)
def test_invalid_text_background_settings_are_rejected(field, value) -> None:
    with pytest.raises(ValueError):
        TextOverlay(
            text="Title",
            start_seconds=1,
            duration_seconds=3,
            **{field: value},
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

    assert "fontsize='round(200*(0.65+0.35*" in result
    assert "1-0.35*" in result


def test_typewriter_reveals_text_progressively_in_preview() -> None:
    overlay = TextOverlay(
        text="Hello", start_seconds=2, duration_seconds=4,
        animation_in="typewriter", animation_in_seconds=1,
    )

    assert visible_text_at_time(overlay, 1.9) == ""
    assert visible_text_at_time(overlay, 2.0) == "H"
    assert visible_text_at_time(overlay, 2.4) == "He"
    assert visible_text_at_time(overlay, 2.8) == "Hell"
    assert visible_text_at_time(overlay, 3.0) == "Hello"


def test_typewriter_rejects_excessively_long_text() -> None:
    with pytest.raises(ValueError, match="200 characters"):
        TextOverlay(
            text="x" * 201, start_seconds=0, duration_seconds=5,
            animation_in="typewriter", animation_in_seconds=2,
        )


def test_typewriter_builds_sequential_prefix_layers(tmp_path) -> None:
    source = tmp_path / "source.png"
    source.write_bytes(b"fixture")
    timeline = Timeline(
        width=320,
        height=180,
        frame_rate=10,
        items=[
            TimelineItem(
                source_path=str(source),
                kind=TimelineItemKind.IMAGE,
                start_seconds=0,
                duration_seconds=3,
            )
        ],
        text_overlays=[
            TextOverlay(
                text="Hey", start_seconds=0.5, duration_seconds=2,
                animation_in="typewriter", animation_in_seconds=0.6,
            )
        ],
    )

    command = build_ffmpeg_command(timeline, tmp_path / "out.mp4", ffmpeg_path="ffmpeg")

    assert command.filter_complex.count("color=c=black@0.0") == 3
    assert "text=H" in command.filter_complex
    assert "text=He" in command.filter_complex
    assert "text=Hey" in command.filter_complex
    assert command.filter_complex.count("overlay=eof_action=pass:shortest=1") == 3


def test_typewriter_uses_distinct_text_files_for_each_revealed_prefix(tmp_path) -> None:
    from aesthetic_studio.rendering.ffmpeg import _create_text_overlay_files

    overlay = TextOverlay(
        text="don't",
        start_seconds=0.5,
        duration_seconds=2,
        animation_in="typewriter",
        animation_in_seconds=0.6,
    )
    source_path = tmp_path / "source.png"
    source_path.touch()
    timeline = Timeline(
        width=320,
        height=180,
        frame_rate=10,
        items=[
            TimelineItem(
                source_path=str(source_path),
                kind=TimelineItemKind.IMAGE,
                start_seconds=0,
                duration_seconds=3,
            )
        ],
        text_overlays=[overlay],
    )
    text_directory = tmp_path / "overlay-text"
    text_directory.mkdir()
    text_paths = _create_text_overlay_files(timeline, text_directory)

    command = build_ffmpeg_command(
        timeline,
        tmp_path / "out.mp4",
        ffmpeg_path="ffmpeg",
        text_file_paths=text_paths,
    )

    assert len(text_paths) == len("don't")
    assert "textfile=" in command.filter_complex
    assert "drawtext=text=" not in command.filter_complex
    prefixes = [
        Path(text_paths[(0, index)]).read_text(encoding="utf-8")
        for index in range(len("don't"))
    ]
    assert prefixes == ["d", "do", "don", "don'", "don't"]
    assert command.filter_complex.count("textfile=") == len("don't")


def test_kinetic_animation_modes_compile_with_adjustable_strength():
    for mode in ("pop", "slam", "bounce", "focus"):
        overlay = TextOverlay(
            text="Word", start_seconds=1, duration_seconds=3,
            animation_in=mode, animation_in_seconds=0.5, animation_strength=1.2,
        )
        result = _text_overlay_filter(overlay, 0, Timeline(text_overlays=[overlay]), "v0")
        assert "fontsize=" in result
        assert "round(200*" in result


def test_drift_animation_moves_text_position():
    overlay = TextOverlay(
        text="Drifting lyric", start_seconds=1, duration_seconds=3,
        animation_in="drift-up", animation_in_seconds=1.0,
        animation_distance=80, animation_strength=0.7,
    )
    result = _text_overlay_filter(overlay, 0, Timeline(text_overlays=[overlay]), "v0")
    assert "y=" in result
    assert "80*0.7" in result
