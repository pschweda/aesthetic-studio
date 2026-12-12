"""Tests for the GUI lyric import and word-overlay workflow."""

from __future__ import annotations

import os
from pathlib import Path

import pytest

from aesthetic_studio.project.models import (
    AudioTrack,
    Timeline,
    TimelineItem,
    TimelineItemKind,
)
from aesthetic_studio.text.lyrics import LyricDocument, LyricLine, LyricWord, import_lyrics

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")


@pytest.fixture
def gui():
    qt_widgets = pytest.importorskip("PySide6.QtWidgets")
    from aesthetic_studio.gui.lyrics_panel import LyricsEditorPanel

    application = qt_widgets.QApplication.instance() or qt_widgets.QApplication([])
    return application, LyricsEditorPanel


def test_import_plain_text_lyrics_updates_project_and_table(
    gui, tmp_path: Path
) -> None:
    application, panel_class = gui
    source = tmp_path / "song.txt"
    source.write_text("First line\nSecond line", encoding="utf-8")
    panel = panel_class()
    panel.set_timeline(Timeline(name="Test project"))

    changed = []
    panel.timeline_changed.connect(changed.append)

    assert panel.import_file(source)
    assert panel.timeline is changed[0]
    assert [line.text for line in panel.timeline.lyrics.lines] == [
        "First line",
        "Second line",
    ]
    assert panel.table.rowCount() == 2
    assert panel.table.item(0, 0).text() == "—"
    assert panel.table.item(0, 1).text() == "First line"
    assert "PLAIN" in panel.summary.text()

    panel.close()
    application.processEvents()


def test_import_lrc_preserves_line_timestamps_without_word_timing(
    gui, tmp_path: Path
) -> None:
    application, panel_class = gui
    source = tmp_path / "song.lrc"
    source.write_text("[00:01.20]First line\n[00:03.50]Second line", encoding="utf-8")
    panel = panel_class()
    panel.set_timeline(Timeline())

    assert panel.import_file(source)
    document = panel.timeline.lyrics

    assert document.source_format == "lrc"
    assert [line.start_seconds for line in document.lines] == [1.2, 3.5]
    assert all(word.start_seconds is None for line in document.lines for word in line.words)
    assert panel.table.item(0, 0).text() == "1.200 s"
    assert "2 line timestamp(s)" in panel.summary.text()

    panel.close()
    application.processEvents()


def test_failed_import_does_not_replace_existing_lyrics(
    gui, tmp_path: Path
) -> None:
    application, panel_class = gui
    existing = import_lyrics("Existing lyric")
    panel = panel_class()
    panel.set_timeline(Timeline(lyrics=existing))
    original = panel.timeline

    missing = tmp_path / "missing.lrc"
    assert not panel.import_file(missing)

    assert panel.timeline is original
    assert panel.timeline.lyrics.document_id == existing.document_id
    assert "Could not import lyrics" in panel.status.text()

    panel.close()
    application.processEvents()


def test_remove_lyrics_emits_updated_project(gui) -> None:
    application, panel_class = gui
    panel = panel_class()
    panel.set_timeline(Timeline(lyrics=import_lyrics("Remove me")))
    changed = []
    panel.timeline_changed.connect(changed.append)

    panel.remove_lyrics()

    assert panel.timeline.lyrics is None
    assert changed == [panel.timeline]
    assert panel.table.rowCount() == 0
    assert not panel.remove_button.isEnabled()

    panel.close()
    application.processEvents()


def test_generate_word_overlays_updates_project_and_emits_change(
    gui, tmp_path: Path
) -> None:
    application, panel_class = gui
    image = tmp_path / "background.jpg"
    image.touch()
    lyrics = LyricDocument(
        lines=[
            LyricLine(
                text="Hello world",
                words=[
                    LyricWord("Hello", 1.0, 1.4),
                    LyricWord("world", 1.5, 2.0),
                ],
            )
        ]
    )
    timeline = Timeline(
        items=[
            TimelineItem(
                source_path=str(image),
                kind=TimelineItemKind.IMAGE,
                start_seconds=0,
                duration_seconds=10,
            )
        ],
        audio_tracks=[AudioTrack("song.wav", 0, 10)],
        lyrics=lyrics,
    )
    panel = panel_class()
    panel.set_timeline(timeline)
    changed = []
    panel.timeline_changed.connect(changed.append)

    assert panel.generate_word_overlays()

    assert [overlay.text for overlay in panel.timeline.text_overlays] == [
        "Hello",
        "Hello world",
    ]
    assert [overlay.start_seconds for overlay in panel.timeline.text_overlays] == [
        1.0,
        1.5,
    ]
    assert [overlay.end_seconds for overlay in panel.timeline.text_overlays] == [
        1.5,
        2.0,
    ]
    assert panel.timeline.text_overlays[0].dynamic_font_size is True
    assert changed == [panel.timeline]
    assert "Created 2 lyric-line text box(es)." in panel.status.text()

    panel.close()
    application.processEvents()


def test_lyrics_panel_can_generate_word_for_word_overlays(gui, tmp_path: Path) -> None:
    application, panel_class = gui
    image = tmp_path / "background.jpg"
    image.touch()
    lyrics = LyricDocument(
        lines=[LyricLine(text="Hello world", words=[
            LyricWord("Hello", 1.0, 1.4), LyricWord("world", 1.5, 2.0)
        ])]
    )
    timeline = Timeline(
        items=[TimelineItem(source_path=str(image), kind=TimelineItemKind.IMAGE,
                            start_seconds=0, duration_seconds=10)],
        audio_tracks=[AudioTrack("song.wav", 0, 10)], lyrics=lyrics,
    )
    panel = panel_class()
    panel.set_timeline(timeline)
    panel.lyric_display_mode.setCurrentIndex(panel.lyric_display_mode.findData("word"))

    assert panel.generate_word_overlays()
    assert [overlay.text for overlay in panel.timeline.text_overlays] == ["Hello", "world"]
    assert [overlay.start_seconds for overlay in panel.timeline.text_overlays] == [1.0, 1.5]
    assert "2 word-synchronized" in panel.status.text()
    panel.close()
    application.processEvents()


def test_generate_word_overlays_reports_missing_word_timings(
    gui, tmp_path: Path
) -> None:
    application, panel_class = gui
    image = tmp_path / "background.jpg"
    image.touch()
    timeline = Timeline(
        items=[
            TimelineItem(
                source_path=str(image),
                kind=TimelineItemKind.IMAGE,
                start_seconds=0,
                duration_seconds=10,
            )
        ],
        audio_tracks=[AudioTrack("song.wav", 0, 10)],
        lyrics=import_lyrics("No timings yet"),
    )
    panel = panel_class()
    panel.set_timeline(timeline)

    assert not panel.generate_word_overlays()
    assert panel.timeline.text_overlays == []
    assert "No words have both" in panel.status.text()

    panel.close()
    application.processEvents()
