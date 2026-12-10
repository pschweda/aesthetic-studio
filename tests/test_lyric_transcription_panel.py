"""GUI tests for soundtrack transcription and transcript correction."""

from __future__ import annotations

import os

import pytest

from aesthetic_studio.project.models import AudioTrack, Timeline

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")


@pytest.fixture
def gui():
    qt_widgets = pytest.importorskip("PySide6.QtWidgets")
    from aesthetic_studio.gui.lyrics_panel import (
        LyricsEditorPanel,
        LyricTranscriptionThread,
    )

    application = qt_widgets.QApplication.instance() or qt_widgets.QApplication([])
    return application, LyricsEditorPanel, LyricTranscriptionThread


def test_transcription_worker_returns_text_and_reports_errors(gui, monkeypatch) -> None:
    application, _, worker_class = gui
    from aesthetic_studio.gui import lyrics_panel

    calls = []
    monkeypatch.setattr(
        lyrics_panel,
        "transcribe_audio",
        lambda path, **kwargs: calls.append((path, kwargs)) or "line one\nline two",
    )
    worker = worker_class("song.wav", "en", "base", "cpu")
    succeeded = []
    failed = []
    worker.transcription_succeeded.connect(succeeded.append)
    worker.transcription_failed.connect(failed.append)

    worker.run()

    assert succeeded == ["line one\nline two"]
    assert failed == []
    assert calls == [
        ("song.wav", {"language_code": "en", "model_size": "base", "device": "cpu"})
    ]
    application.processEvents()


def test_transcription_panel_keeps_result_editable_until_explicitly_applied(gui) -> None:
    application, panel_class, _ = gui
    timeline = Timeline(
        audio_tracks=[AudioTrack("song.wav", start_seconds=0, duration_seconds=30)]
    )
    panel = panel_class()
    panel.set_timeline(timeline)

    assert panel.transcribe_button.isEnabled()
    assert panel.timeline.lyrics is None

    panel._on_transcription_succeeded("Original words\nsecond line")
    panel.transcript_editor.setPlainText("Corrected words\nsecond line")

    assert panel.timeline.lyrics is None
    assert panel.apply_transcript_button.isEnabled()
    assert panel.apply_transcription()

    assert [line.text for line in panel.timeline.lyrics.lines] == [
        "Corrected words",
        "second line",
    ]
    assert all(
        word.start_seconds is None
        for line in panel.timeline.lyrics.lines
        for word in line.words
    )
    assert "Run word alignment" in panel.status.text()
    panel.close()
    application.processEvents()


def test_transcription_requires_one_zero_offset_soundtrack(gui) -> None:
    application, panel_class, _ = gui
    panel = panel_class()
    panel.set_timeline(Timeline())
    assert not panel.transcribe_button.isEnabled()

    panel.set_timeline(
        Timeline(
            audio_tracks=[
                AudioTrack("song.wav", start_seconds=2, duration_seconds=30)
            ]
        )
    )
    assert not panel.transcribe_button.isEnabled()

    panel.set_timeline(
        Timeline(
            audio_tracks=[
                AudioTrack("one.wav", start_seconds=0, duration_seconds=30),
                AudioTrack("two.wav", start_seconds=0, duration_seconds=30),
            ]
        )
    )
    assert not panel.transcribe_button.isEnabled()
    panel.close()
    application.processEvents()


def test_corrected_transcript_rejects_empty_text_without_project_mutation(gui) -> None:
    application, panel_class, _ = gui
    panel = panel_class()
    timeline = Timeline(
        audio_tracks=[AudioTrack("song.wav", start_seconds=0, duration_seconds=30)]
    )
    panel.set_timeline(timeline)
    panel.transcript_editor.setPlainText("  \n ")
    original = panel.timeline

    assert not panel.apply_transcription()
    assert panel.timeline is original
    assert "Could not use corrected transcript" in panel.status.text()
    panel.close()
    application.processEvents()
