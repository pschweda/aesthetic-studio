"""Non-destructive trim, confirmation gating, and waveform selection tests."""

from __future__ import annotations

import os
import shutil
import struct
import wave
from pathlib import Path

import pytest

from aesthetic_studio.audio.trim import materialize_trim

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")


def _song(path: Path):
    # Four one-second sections with distinct sample values.
    with wave.open(str(path), "wb") as stream:
        stream.setparams((1, 2, 8000, 0, "NONE", "not compressed"))
        for value in (1000, 2000, 3000, 4000):
            stream.writeframes(struct.pack("<h", value) * 8000)


@pytest.mark.skipif(shutil.which("ffmpeg") is None, reason="FFmpeg unavailable")
def test_trim_preserves_source_and_correct_duration(tmp_path):
    source = tmp_path / "source.wav"
    _song(source)
    original = source.read_bytes()
    target = materialize_trim(source, 1, 2, tmp_path / "cache")
    assert source.read_bytes() == original
    assert target == materialize_trim(source, 1, 2, tmp_path / "cache")
    assert target != materialize_trim(source, 0, 2, tmp_path / "cache")
    # FFmpeg WAV output is 24-bit (WAVE_FORMAT_EXTENSIBLE); decode for inspection.
    import subprocess

    pcm = subprocess.check_output([
        shutil.which("ffmpeg"), "-v", "error", "-i", str(target),
        "-f", "s16le", "-acodec", "pcm_s16le", "pipe:1",
    ])
    assert len(pcm) == 2 * 8000 * 2
    assert struct.unpack_from("<h", pcm, 0)[0] == 2000
    assert struct.unpack_from("<h", pcm, 8000 * 2)[0] == 3000


@pytest.mark.skipif(shutil.which("ffmpeg") is None, reason="FFmpeg unavailable")
def test_music_tab_requires_confirmation_and_propagates_snippet(tmp_path):
    widgets = pytest.importorskip("PySide6.QtWidgets")
    from PySide6.QtTest import QTest

    from aesthetic_studio.audio.music import load_music_asset
    from aesthetic_studio.gui.main_window import MainWindow

    application = widgets.QApplication.instance() or widgets.QApplication([])
    source = tmp_path / "song.wav"
    _song(source)
    window = MainWindow()
    window.audio_sync_panel.trim_panel.cache_dir = tmp_path / "trim-cache"
    panel = window.audio_sync_panel
    trim = panel.trim_panel

    def wait_until(predicate):
        for _ in range(300):
            application.processEvents()
            if predicate():
                return
            QTest.qWait(20)
        pytest.fail("Background music operation did not complete")

    try:
        panel.choose_source_audio(str(source))
        assert window.generation_panel.music_confirmation_required
        assert not panel.analyze_button.isEnabled()
        assert not window.generation_panel.music_path.text()
        wait_until(lambda: trim.data is not None)
        assert trim.length.value() == pytest.approx(4)
        trim.length.setValue(2)
        trim.start.setValue(1)
        assert trim.waveform.start == pytest.approx(1)
        assert trim.waveform.end == pytest.approx(3)
        trim.waveform.selection_changed.emit(1.5, 3.5)
        assert trim.length.value() == pytest.approx(2)
        assert trim.start.value() == pytest.approx(1.5)
        trim.waveform.selection_changed.emit(1.5, 3)
        assert trim.length.value() == pytest.approx(1.5)
        trim.confirm()
        wait_until(lambda: not trim.is_writing)
        effective = window.generation_panel.music_path.text()
        assert effective != str(source)
        assert load_music_asset(effective).duration_seconds == pytest.approx(1.5)
        assert panel.audio_path.text() == str(source)
        assert panel.analyze_button.isEnabled()
        assert not window.generation_panel.music_confirmation_required
        trim.full_button.click()
        assert window.generation_panel.music_confirmation_required
        assert not panel.analyze_button.isEnabled()
        trim.confirm()
        assert window.generation_panel.music_path.text() == str(source)
        assert not window.generation_panel.music_confirmation_required
    finally:
        window.close()


def test_waveform_mouse_window_and_both_handles():
    widgets = pytest.importorskip("PySide6.QtWidgets")
    from PySide6.QtCore import QPoint, Qt
    from PySide6.QtTest import QTest

    from aesthetic_studio.gui.music_trim import TrimWaveform
    from aesthetic_studio.gui.waveform import WaveformData

    application = widgets.QApplication.instance() or widgets.QApplication([])
    widget = TrimWaveform()
    widget.resize(1020, 120)
    widget.data = WaveformData((0.3,) * 100, 10, 10)
    widget.set_selection(2, 5)
    widget.selection_changed.connect(widget.set_selection)
    widget.show()
    application.processEvents()

    def drag(x1, x2):
        QTest.mousePress(widget, Qt.MouseButton.LeftButton, pos=QPoint(x1, 50))
        QTest.mouseMove(widget, QPoint(x2, 50))
        QTest.mouseRelease(widget, Qt.MouseButton.LeftButton, pos=QPoint(x2, 50))

    try:
        drag(310, 410)
        assert (widget.start, widget.end) == pytest.approx((3, 6))
        drag(310, 210)
        assert (widget.start, widget.end) == pytest.approx((2, 6))
        drag(610, 710)
        assert (widget.start, widget.end) == pytest.approx((2, 7))
    finally:
        widget.close()
