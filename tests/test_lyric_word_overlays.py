"""Tests for converting timed lyric words into renderer-ready text overlays."""

from __future__ import annotations

from pathlib import Path

import pytest

from aesthetic_studio.project.models import (
    AudioTrack,
    TextOverlay,
    Timeline,
    TimelineItem,
    TimelineItemKind,
)
from aesthetic_studio.text.lyric_overlays import (
    GENERATED_LYRIC_OVERLAY_PREFIX,
    LyricOverlayError,
    create_lyric_word_overlays,
)
from aesthetic_studio.text.lyrics import LyricDocument, LyricLine, LyricWord


def _timeline(
    tmp_path: Path,
    *,
    lyrics: LyricDocument | None = None,
    soundtrack: AudioTrack | None = None,
    overlays: list[TextOverlay] | None = None,
) -> Timeline:
    image = tmp_path / "background.jpg"
    image.touch()
    return Timeline(
        items=[
            TimelineItem(
                source_path=str(image),
                kind=TimelineItemKind.IMAGE,
                start_seconds=0,
                duration_seconds=10,
            )
        ],
        audio_tracks=[
            soundtrack or AudioTrack("song.wav", 0, 10)
        ],
        text_overlays=overlays or [],
        lyrics=lyrics,
    )


def _lyrics() -> LyricDocument:
    return LyricDocument(
        lines=[
            LyricLine(
                text="Hello unknown world",
                words=[
                    LyricWord("Hello", 1.0, 1.35, word_id="word-hello"),
                    LyricWord("unknown", word_id="word-unknown"),
                    LyricWord("world", 1.6, 2.0, word_id="word-world"),
                ],
            )
        ]
    )


def test_generates_one_overlay_per_fully_timed_word_and_skips_untimed_words(
    tmp_path: Path,
) -> None:
    timeline = _timeline(tmp_path, lyrics=_lyrics())

    updated = create_lyric_word_overlays(timeline, display_mode="word")

    assert len(updated.text_overlays) == 2
    first, second = updated.text_overlays
    assert (first.text, first.start_seconds, first.duration_seconds) == (
        "Hello", 1.0, pytest.approx(0.35)
    )
    assert (second.text, second.start_seconds, second.duration_seconds) == (
        "world", 1.6, pytest.approx(0.4)
    )
    assert first.overlay_id == f"{GENERATED_LYRIC_OVERLAY_PREFIX}word-hello"
    assert second.overlay_id == f"{GENERATED_LYRIC_OVERLAY_PREFIX}word-world"
    assert first.x == second.x == 0.5
    assert first.y == second.y == 0.5
    assert first.alignment == second.alignment == "center"
    assert first.font_family == second.font_family == "Arial"
    assert timeline.text_overlays == []


def test_translates_source_audio_times_to_project_timeline_time(tmp_path: Path) -> None:
    timeline = _timeline(
        tmp_path,
        lyrics=_lyrics(),
        soundtrack=AudioTrack(
            source_path="song.wav",
            start_seconds=2.0,
            duration_seconds=5.0,
            source_in_seconds=1.0,
        ),
    )

    updated = create_lyric_word_overlays(timeline, display_mode="word")

    assert updated.text_overlays[0].start_seconds == 2.0
    assert updated.text_overlays[1].start_seconds == pytest.approx(2.6)


def test_refresh_replaces_generated_overlays_but_preserves_manual_text(
    tmp_path: Path,
) -> None:
    manual = TextOverlay(
        text="Artist name",
        start_seconds=0,
        duration_seconds=2,
        overlay_id="manual-title",
    )
    stale = TextOverlay(
        text="Old generated word",
        start_seconds=3,
        duration_seconds=0.5,
        overlay_id=f"{GENERATED_LYRIC_OVERLAY_PREFIX}old-word",
    )
    timeline = _timeline(tmp_path, lyrics=_lyrics(), overlays=[manual, stale])

    updated = create_lyric_word_overlays(timeline, display_mode="word")

    assert updated.text_overlays[0] is manual
    assert len(updated.text_overlays) == 3
    assert all(
        overlay.overlay_id != stale.overlay_id for overlay in updated.text_overlays
    )
    assert [overlay.text for overlay in updated.text_overlays[1:]] == [
        "Hello",
        "world",
    ]


def test_uses_requested_style_for_generated_overlays(tmp_path: Path) -> None:
    timeline = _timeline(tmp_path, lyrics=_lyrics())

    updated = create_lyric_word_overlays(
        timeline,
        font_size=72,
        color="#F4F4F4",
        x=0.4,
        y=0.7,
        alignment="left",
    )

    overlay = updated.text_overlays[0]
    assert overlay.font_size == 72
    assert overlay.color == "#F4F4F4"
    assert overlay.x == 0.4
    assert overlay.y == 0.7
    assert overlay.alignment == "left"


def test_rejects_missing_lyrics_or_missing_soundtrack(tmp_path: Path) -> None:
    with pytest.raises(LyricOverlayError, match="Import lyrics"):
        create_lyric_word_overlays(_timeline(tmp_path))

    timeline = _timeline(tmp_path, lyrics=_lyrics())
    timeline.audio_tracks.clear()
    with pytest.raises(LyricOverlayError, match="exactly one soundtrack"):
        create_lyric_word_overlays(timeline, display_mode="word")


def test_skips_words_outside_soundtrack_segment(tmp_path: Path) -> None:
    timeline = _timeline(
        tmp_path,
        lyrics=_lyrics(),
        soundtrack=AudioTrack("song.wav", 0, 1.5),
    )

    updated = create_lyric_word_overlays(timeline, display_mode="word")

    assert [overlay.text for overlay in updated.text_overlays] == ["Hello"]


def test_clips_words_to_the_selected_soundtrack_segment(tmp_path: Path) -> None:
    timeline = _timeline(
        tmp_path,
        lyrics=_lyrics(),
        soundtrack=AudioTrack(
            "song.wav", start_seconds=0.25, duration_seconds=0.5, source_in_seconds=1.2
        ),
    )

    updated = create_lyric_word_overlays(timeline, display_mode="word")

    actual = [
        (item.text, item.start_seconds, item.duration_seconds)
        for item in updated.text_overlays
    ]
    assert actual == [
        ("Hello", pytest.approx(0.25), pytest.approx(0.15)),
        ("world", pytest.approx(0.65), pytest.approx(0.1)),
    ]


def test_clips_words_to_the_visual_timeline_end(tmp_path: Path) -> None:
    lyrics = LyricDocument(
        lines=[LyricLine(text="Late", words=[LyricWord("Late", 9.5, 10.5)])]
    )
    timeline = _timeline(
        tmp_path,
        lyrics=lyrics,
        soundtrack=AudioTrack("song.wav", 0, 12),
    )

    updated = create_lyric_word_overlays(timeline, display_mode="word")

    assert len(updated.text_overlays) == 1
    assert updated.text_overlays[0].start_seconds == pytest.approx(9.5)
    assert updated.text_overlays[0].duration_seconds == pytest.approx(0.5)


def test_skips_words_entirely_outside_the_visual_timeline(tmp_path: Path) -> None:
    lyrics = LyricDocument(
        lines=[LyricLine(text="Too late", words=[LyricWord("Too", 11, 11.2)])]
    )
    timeline = _timeline(
        tmp_path,
        lyrics=lyrics,
        soundtrack=AudioTrack("song.wav", 0, 12),
    )

    with pytest.raises(LyricOverlayError, match="No words have both"):
        create_lyric_word_overlays(timeline, display_mode="word")


def test_requires_at_least_one_fully_timed_word(tmp_path: Path) -> None:
    lyrics = LyricDocument(
        lines=[LyricLine(text="Untimed words", words=[LyricWord("Untimed")])]
    )

    with pytest.raises(LyricOverlayError, match="No words have both"):
        create_lyric_word_overlays(_timeline(tmp_path, lyrics=lyrics))


def test_line_mode_reveals_cumulative_words_at_their_individual_timestamps(
    tmp_path: Path,
) -> None:
    timeline = _timeline(tmp_path, lyrics=_lyrics())

    updated = create_lyric_word_overlays(timeline, display_mode="line")

    assert [overlay.text for overlay in updated.text_overlays] == [
        "Hello",
        "Hello world",
    ]
    assert [overlay.start_seconds for overlay in updated.text_overlays] == [
        pytest.approx(1.0),
        pytest.approx(1.6),
    ]
    assert [overlay.duration_seconds for overlay in updated.text_overlays] == [
        pytest.approx(0.6),
        pytest.approx(0.4),
    ]


def test_line_mode_wraps_long_text_and_supports_justified_alignment(
    tmp_path: Path,
) -> None:
    lyrics = LyricDocument(
        lines=[
            LyricLine(
                text="one two three four five six",
                words=[
                    LyricWord("one", 0.1, 0.2),
                    LyricWord("two", 0.3, 0.4),
                    LyricWord("three", 0.5, 0.6),
                    LyricWord("four", 0.7, 0.8),
                    LyricWord("five", 0.9, 1.0),
                    LyricWord("six", 1.1, 1.2),
                ],
            )
        ]
    )
    timeline = _timeline(tmp_path, lyrics=lyrics)

    updated = create_lyric_word_overlays(
        timeline, font_size=200, alignment="justify", display_mode="line"
    )

    assert updated.text_overlays[-1].alignment == "justify"
    assert updated.text_overlays[-1].x == 0.5
    assert "\n" in updated.text_overlays[-1].text

def test_justify_centers_single_word_lines_and_justifies_every_multiword_line() -> None:
    import re

    from PIL import ImageFont

    from aesthetic_studio.text.lyric_overlays import _fit_lyric_text

    frame_width = 240
    available_width = frame_width * 0.9
    font = ImageFont.load_default(size=20)
    space_width = font.getlength(" ")
    result = _fit_lyric_text(
        "one two three four five six",
        frame_width=frame_width,
        font_size=20,
        margin_left=0.05,
        margin_right=0.05,
        alignment="justify",
    )

    lines = result.splitlines()
    assert len(lines) > 1
    for line in lines:
        words = line.split()
        assert font.getlength(line) <= available_width + 1
        if len(words) == 1:
            left_padding = len(line) - len(line.lstrip(" "))
            left_width = left_padding * space_width
            right_width = available_width - font.getlength(words[0]) - left_width
            assert abs(left_width - right_width) <= space_width
        else:
            space_runs = re.findall(r" +", line.strip())
            assert len(space_runs) == len(words) - 1
            assert len(set(space_runs)) == 1
            remaining_width = available_width - font.getlength(line)
            assert remaining_width < len(words) * space_width


@pytest.mark.skipif(__import__("shutil").which("ffmpeg") is None, reason="FFmpeg is not installed")
@pytest.mark.parametrize(
    ("lyric_text", "expected_alignment"),
    [("hello", "center"), ("one two three", "justify")],
)
def test_justified_lyric_text_renders_inside_safe_area(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    lyric_text: str,
    expected_alignment: str,
) -> None:
    import shutil
    import subprocess

    from PIL import Image

    from aesthetic_studio.project.models import TextOverlay
    from aesthetic_studio.rendering import ffmpeg
    from aesthetic_studio.text.lyric_overlays import _fit_lyric_text

    font_file = Path("/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf")
    if not font_file.is_file():
        pytest.skip("DejaVu Sans test font is not installed")
    monkeypatch.setattr(ffmpeg, "resolve_font_file", lambda _family: str(font_file))

    formatted = _fit_lyric_text(
        lyric_text,
        frame_width=640,
        font_size=32,
        margin_left=0.05,
        margin_right=0.05,
        alignment="justify",
        font_file=str(font_file),
    )
    text_file = tmp_path / "lyric.txt"
    text_file.write_text(formatted, encoding="utf-8")

    timeline = Timeline(width=640, height=240, frame_rate=30)
    overlay = TextOverlay(
        text=formatted,
        start_seconds=0,
        duration_seconds=1,
        x=0.5,
        y=0.5,
        font_family="DejaVu Sans",
        font_size=32,
        alignment="justify",
        margin_left=0.05,
        margin_right=0.05,
    )
    graph = (
        "color=c=black:s=640x240:d=1:r=30[base];"
        + ffmpeg._text_overlay_filter(
            overlay,
            0,
            timeline,
            "base",
            text_file_path=str(text_file),
            output_label="out",
        )
    )
    graph_file = tmp_path / "justify.ffgraph"
    graph_file.write_text(graph, encoding="utf-8")
    output_file = tmp_path / "justify.png"
    result = subprocess.run(
        [
            shutil.which("ffmpeg") or "ffmpeg",
            "-hide_banner",
            "-loglevel",
            "error",
            "-filter_complex_script",
            str(graph_file),
            "-map",
            "[out]",
            "-frames:v",
            "1",
            "-y",
            str(output_file),
        ],
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == 0, result.stderr

    image = Image.open(output_file).convert("RGB")
    pixels = image.load()
    visible = [
        (x, y)
        for y in range(image.height)
        for x in range(image.width)
        if max(pixels[x, y]) > 100
    ]
    assert visible
    left = min(x for x, _ in visible)
    right = max(x for x, _ in visible)

    if expected_alignment == "center":
        assert abs((left + right) / 2 - 320) <= 6
    else:
        assert left <= 38
        assert right >= 590
