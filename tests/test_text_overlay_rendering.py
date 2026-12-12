"""Tests for rendering timed text overlays through FFmpeg drawtext."""

from __future__ import annotations

from pathlib import Path

import pytest

from aesthetic_studio.project.models import TextOverlay, Timeline
from aesthetic_studio.rendering import FFmpegRenderError, build_ffmpeg_command


def _timeline(tmp_path: Path, overlays: list[TextOverlay]) -> Timeline:
    image = tmp_path / "background.jpg"
    image.touch()
    from aesthetic_studio.project.models import TimelineItem, TimelineItemKind

    item = TimelineItem(
        source_path=str(image),
        kind=TimelineItemKind.IMAGE,
        start_seconds=0,
        duration_seconds=8,
    )
    return Timeline(
        width=1280,
        height=720,
        frame_rate=30,
        items=[item],
        text_overlays=overlays,
    )


def test_builds_timed_drawtext_filter_with_typography_and_position(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr("aesthetic_studio.rendering.ffmpeg.shutil.which", lambda _: "ffmpeg")
    font_file = tmp_path / "Arial.ttf"
    monkeypatch.setattr(
        "aesthetic_studio.rendering.ffmpeg.resolve_font_file",
        lambda _family: str(font_file),
    )
    overlay = TextOverlay(
        text="Snowy Days",
        start_seconds=1.5,
        duration_seconds=3,
        x=0.5,
        y=0.8,
        font_family="Arial",
        font_size=64,
        color="#F4F4F4",
        opacity=0.75,
        alignment="center",
    )

    command = build_ffmpeg_command(
        _timeline(tmp_path, [overlay]), tmp_path / "render.mp4"
    )

    assert "[vout]drawtext=" in command.filter_complex
    assert "text=Snowy Days:expansion=none" in command.filter_complex
    assert "fontsize=64" in command.filter_complex
    assert "fontcolor=#F4F4F4@0.75" in command.filter_complex
    assert "x=64" in command.filter_complex
    assert "boxw=1152" in command.filter_complex
    assert "boxh=648" in command.filter_complex
    assert "text_align=M+C" in command.filter_complex
    assert "y=230.4" in command.filter_complex
    assert f"fontfile={font_file}" in command.filter_complex
    assert "enable='between(t,1.5,4.5)'" in command.filter_complex
    assert "-map" in command.arguments
    assert "[vtext0]" in command.arguments


def test_dynamic_font_size_fits_text_to_safe_margins_and_static_size_is_preserved(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr("aesthetic_studio.rendering.ffmpeg.shutil.which", lambda _: "ffmpeg")
    static = TextOverlay(
        text="A fairly long lyric line", start_seconds=0, duration_seconds=2,
        font_size=200, dynamic_font_size=False,
    )
    dynamic = TextOverlay(
        text="A fairly long lyric line", start_seconds=0, duration_seconds=2,
        font_size=200, dynamic_font_size=True,
        margin_left=0.1, margin_right=0.1, margin_top=0.05, margin_bottom=0.05,
    )

    assert static.resolved_font_size(1280, 720) == 200
    assert 1 < dynamic.resolved_font_size(1280, 720) < 200
    command = build_ffmpeg_command(
        _timeline(tmp_path, [dynamic]), tmp_path / "dynamic.mp4"
    )
    assert f"fontsize={dynamic.resolved_font_size(1280, 720)}" in command.filter_complex
    assert "x=128" in command.filter_complex
    assert "y=36" in command.filter_complex
    assert "text_align=M+C" in command.filter_complex


def test_drawtext_escapes_filter_special_characters(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr("aesthetic_studio.rendering.ffmpeg.shutil.which", lambda _: "ffmpeg")
    overlay = TextOverlay(
        text="It's 100%: calm, dreamy; [night]",
        start_seconds=0,
        duration_seconds=2,
    )

    command = build_ffmpeg_command(
        _timeline(tmp_path, [overlay]), tmp_path / "render.mp4"
    )

    assert r"It\'s 100\%\: calm\, dreamy\; \[night\]" in command.filter_complex


def test_multiple_text_overlays_are_chained_in_order(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr("aesthetic_studio.rendering.ffmpeg.shutil.which", lambda _: "ffmpeg")
    overlays = [
        TextOverlay(text="Artist", start_seconds=0, duration_seconds=8, y=0.1),
        TextOverlay(text="Track title", start_seconds=2, duration_seconds=4, y=0.8),
    ]

    command = build_ffmpeg_command(
        _timeline(tmp_path, overlays), tmp_path / "render.mp4"
    )

    assert "[vout]drawtext=" in command.filter_complex
    assert "[vtext0]drawtext=" in command.filter_complex
    assert command.arguments[command.arguments.index("-map") + 1] == "[vtext1]"


def test_rejects_text_overlay_that_extends_past_visual_timeline(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr("aesthetic_studio.rendering.ffmpeg.shutil.which", lambda _: "ffmpeg")
    overlay = TextOverlay(text="Too long", start_seconds=7, duration_seconds=2)

    with pytest.raises(FFmpegRenderError, match="within the visual timeline duration"):
        build_ffmpeg_command(
            _timeline(tmp_path, [overlay]), tmp_path / "render.mp4"
        )


def test_empty_text_overlay_does_not_add_drawtext_filter(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr("aesthetic_studio.rendering.ffmpeg.shutil.which", lambda _: "ffmpeg")
    overlay = TextOverlay(text="", start_seconds=0, duration_seconds=2)

    command = build_ffmpeg_command(
        _timeline(tmp_path, [overlay]), tmp_path / "render.mp4"
    )

    assert "drawtext=" not in command.filter_complex
    assert command.arguments[command.arguments.index("-map") + 1] == "[vout]"



def test_drawtext_renders_outline_shadow_and_background_options(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr("aesthetic_studio.rendering.ffmpeg.shutil.which", lambda _: "ffmpeg")
    overlay = TextOverlay(
        text="Styled title",
        start_seconds=0.5,
        duration_seconds=3,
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

    command = build_ffmpeg_command(
        _timeline(tmp_path, [overlay]), tmp_path / "styled.mp4"
    )

    assert "borderw=3" in command.filter_complex
    assert "bordercolor=#112233" in command.filter_complex
    assert "shadowx=4" in command.filter_complex
    assert "shadowy=6" in command.filter_complex
    assert "shadowcolor=#445566" in command.filter_complex
    assert "box=1" in command.filter_complex
    assert "boxcolor=#778899@0.4" in command.filter_complex
    assert "boxborderw=18" in command.filter_complex


def test_default_text_overlay_does_not_emit_optional_style_filters(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr("aesthetic_studio.rendering.ffmpeg.shutil.which", lambda _: "ffmpeg")
    command = build_ffmpeg_command(
        _timeline(tmp_path, [TextOverlay(text="Plain", start_seconds=0, duration_seconds=2)]),
        tmp_path / "plain.mp4",
    )

    for option in ("borderw=", "shadowx=", "box=1"):
        assert option not in command.filter_complex


@pytest.mark.parametrize(
    ("fade_in", "fade_out", "expected"),
    [
        (
            0.5,
            0.75,
            (
                "alpha='if(lt(t,1.5+0.5),max(0,(t-1.5)/0.5),"
                "if(gt(t,4.5-0.75),max(0,(4.5-t)/0.75),1))'"
            ),
        ),
        (0.5, 0.0, "alpha='if(lt(t,1.5+0.5),max(0,(t-1.5)/0.5),1)'"),
        (0.0, 0.75, "alpha='if(gt(t,4.5-0.75),max(0,(4.5-t)/0.75),1)'"),
    ],
)
def test_drawtext_renders_text_fade_animations(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    fade_in: float,
    fade_out: float,
    expected: str,
) -> None:
    monkeypatch.setattr("aesthetic_studio.rendering.ffmpeg.shutil.which", lambda _: "ffmpeg")
    overlay = TextOverlay(
        text="Fading title",
        start_seconds=1.5,
        duration_seconds=3,
        fade_in_seconds=fade_in,
        fade_out_seconds=fade_out,
    )
    command = build_ffmpeg_command(
        _timeline(tmp_path, [overlay]), tmp_path / "fading.mp4"
    )
    assert expected in command.filter_complex


def test_default_text_overlay_has_no_animation_alpha_filter(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr("aesthetic_studio.rendering.ffmpeg.shutil.which", lambda _: "ffmpeg")
    command = build_ffmpeg_command(
        _timeline(tmp_path, [TextOverlay(text="Static", start_seconds=0, duration_seconds=2)]),
        tmp_path / "static.mp4",
    )
    assert "alpha=" not in command.filter_complex


@pytest.mark.parametrize(
    ("alignment", "expected_x"),
    [
        ("left", "text_align=M+L"),
        ("center", "text_align=M+C"),
        ("right", "text_align=M+R"),
        ("justify", "text_align=M+L"),
    ],
)
def test_horizontal_alignment_is_applied_inside_the_margin_box(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    alignment: str,
    expected_x: str,
) -> None:
    monkeypatch.setattr("aesthetic_studio.rendering.ffmpeg.shutil.which", lambda _: "ffmpeg")
    overlay = TextOverlay(
        text="Safe area", start_seconds=0, duration_seconds=2,
        alignment=alignment, x=0.5, margin_left=0.05, margin_right=0.05,
    )

    graph = build_ffmpeg_command(
        _timeline(tmp_path, [overlay]), tmp_path / f"{alignment}.mp4"
    ).filter_complex

    assert expected_x in graph
    assert "boxw=1152" in graph
    assert "boxh=648" in graph


def test_horizontal_offset_moves_text_relative_to_its_alignment_anchor(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr("aesthetic_studio.rendering.ffmpeg.shutil.which", lambda _: "ffmpeg")
    overlay = TextOverlay(
        text="Offset", start_seconds=0, duration_seconds=2,
        alignment="left", x=0.6, margin_left=0.1, margin_right=0.1,
    )

    graph = build_ffmpeg_command(
        _timeline(tmp_path, [overlay]), tmp_path / "offset.mp4"
    ).filter_complex

    assert "x=230.4" in graph


@pytest.mark.parametrize(
    ("vertical_alignment", "expected"),
    [
        ("offset", "text_align=M+C"),
        ("top", "text_align=T+C"),
        ("middle", "text_align=M+C"),
        ("bottom", "text_align=B+C"),
    ],
)
def test_vertical_alignment_modes_control_margin_box_placement(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    vertical_alignment: str,
    expected: str,
) -> None:
    monkeypatch.setattr("aesthetic_studio.rendering.ffmpeg.shutil.which", lambda _: "ffmpeg")
    overlay = TextOverlay(
        text="Vertical", start_seconds=0, duration_seconds=2,
        vertical_alignment=vertical_alignment, y=0.8,
    )
    graph = build_ffmpeg_command(
        _timeline(tmp_path, [overlay]), tmp_path / f"vertical-{vertical_alignment}.mp4"
    ).filter_complex
    assert expected in graph
    if vertical_alignment == "offset":
        assert "y=230.4" in graph
    else:
        assert "y=36" in graph
