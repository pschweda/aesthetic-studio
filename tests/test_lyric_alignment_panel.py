"""Tests for GUI forced lyric alignment controls and worker."""

from __future__ import annotations

import os
from pathlib import Path
from types import SimpleNamespace

import pytest

from aesthetic_studio.project.models import AudioTrack, Timeline
from aesthetic_studio.text.lyrics import LyricDocument, LyricWord, import_lyrics

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")


@pytest.fixture
def gui():
    qt_widgets = pytest.importorskip("PySide6.QtWidgets")
    from aesthetic_studio.gui.lyrics_panel import (
        LyricAlignmentThread,
        LyricsEditorPanel,
    )

    application = qt_widgets.QApplication.instance() or qt_widgets.QApplication([])
    return application, LyricsEditorPanel, LyricAlignmentThread


def _timeline_with_soundtrack(lyrics: LyricDocument) -> Timeline:
    return Timeline(
        lyrics=lyrics,
        audio_tracks=[
            AudioTrack(
                source_path="song.wav",
                start_seconds=0,
                duration_seconds=30,
            )
        ],
    )


def test_alignment_controls_require_lyrics_and_one_soundtrack(gui) -> None:
    application, panel_class, _ = gui
    panel = panel_class()

    panel.set_timeline(Timeline(lyrics=import_lyrics("Hello world")))
    assert not panel.align_button.isEnabled()

    panel.set_timeline(_timeline_with_soundtrack(import_lyrics("Hello world")))
    assert panel.align_button.isEnabled()

    panel.set_timeline(
        Timeline(
            lyrics=import_lyrics("Hello world"),
            audio_tracks=[
                AudioTrack("one.wav", 0, 30),
                AudioTrack("two.wav", 0, 30),
            ],
        )
    )
    assert not panel.align_button.isEnabled()

    panel.close()
    application.processEvents()


def test_alignment_worker_returns_new_aligned_document(gui, monkeypatch) -> None:
    application, _, worker_class = gui
    from aesthetic_studio.gui import lyrics_panel

    original = import_lyrics("Hello world")
    aligned = LyricDocument(
        lines=[
            type(original.lines[0])(
                text="Hello world",
                words=[
                    LyricWord("Hello", 1.0, 1.4),
                    LyricWord("world", 1.5, 1.9),
                ],
                line_id=original.lines[0].line_id,
            )
        ],
        source_format=original.source_format,
        offset_seconds=original.offset_seconds,
        document_id=original.document_id,
    )
    calls = []
    monkeypatch.setattr(
        lyrics_panel,
        "analyze_audio_file",
        lambda path: calls.append(("analyze", path)) or SimpleNamespace(),
    )
    monkeypatch.setattr(
        lyrics_panel,
        "align_lyrics_to_audio",
        lambda lyrics, analysis, *, language_code, device: (
            calls.append(("align", language_code, device)) or aligned
        ),
    )
    worker = worker_class(original, "song.wav", "en", "cpu")
    succeeded = []
    failed = []
    worker.alignment_succeeded.connect(succeeded.append)
    worker.alignment_failed.connect(failed.append)

    worker.run()

    assert not failed
    assert succeeded == [aligned]
    assert calls == [
        ("analyze", "song.wav"),
        ("align", "en", "cpu"),
    ]
    assert all(word.start_seconds is None for word in original.lines[0].words)
    application.processEvents()


def test_alignment_worker_reports_failure_without_returning_partial_document(
    gui, monkeypatch
) -> None:
    application, _, worker_class = gui
    from aesthetic_studio.gui import lyrics_panel

    original = import_lyrics("Keep these words")
    monkeypatch.setattr(
        lyrics_panel,
        "analyze_audio_file",
        lambda path: (_ for _ in ()).throw(RuntimeError("decoder unavailable")),
    )
    worker = worker_class(original, "song.wav", "en", "cpu")
    succeeded = []
    failed = []
    worker.alignment_succeeded.connect(succeeded.append)
    worker.alignment_failed.connect(failed.append)

    worker.run()

    assert not succeeded
    assert failed == ["decoder unavailable"]
    assert all(word.start_seconds is None for word in original.lines[0].words)
    application.processEvents()


def test_panel_applies_alignment_only_after_success(gui) -> None:
    application, panel_class, _ = gui
    original = import_lyrics("Hello world")
    panel = panel_class()
    panel.set_timeline(_timeline_with_soundtrack(original))
    changed = []
    panel.timeline_changed.connect(changed.append)

    aligned = LyricDocument(
        lines=[
            type(original.lines[0])(
                text="Hello world",
                words=[
                    LyricWord("Hello", 1.0, 1.3),
                    LyricWord("world", 1.4, 1.8),
                ],
                line_id=original.lines[0].line_id,
            )
        ],
        source_format=original.source_format,
        document_id=original.document_id,
    )
    panel._on_alignment_succeeded(aligned)

    assert panel.timeline.lyrics is aligned
    assert changed == [panel.timeline]
    assert "2 of 2 word(s)" in panel.status.text()
    assert panel.table.item(0, 2).text() == "2/2"
    assert "Hello: 1.00–1.30s" in panel.table.item(0, 3).text()

    panel.close()
    application.processEvents()


def test_panel_rejects_nonzero_soundtrack_offset(gui) -> None:
    application, panel_class, _ = gui
    panel = panel_class()
    panel.set_timeline(
        Timeline(
            lyrics=import_lyrics("Hello world"),
            audio_tracks=[
                AudioTrack(
                    source_path="song.wav",
                    start_seconds=2,
                    duration_seconds=30,
                )
            ],
        )
    )

    panel.start_alignment()

    assert panel._alignment_thread is None
    assert "starting at zero" in panel.status.text()

    panel.close()
    application.processEvents()
