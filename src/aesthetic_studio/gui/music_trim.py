"""Waveform-based soundtrack trimming and snippet audition."""

from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import QRectF, Qt, QThread, QUrl, Signal
from PySide6.QtGui import QColor, QPainter, QPen
from PySide6.QtMultimedia import QAudioOutput, QMediaPlayer
from PySide6.QtWidgets import (
    QDoubleSpinBox,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from aesthetic_studio.audio.trim import materialize_trim
from aesthetic_studio.gui.waveform import WaveformAnalysisThread, WaveformData


class TrimWaveform(QWidget):
    """Drag the selected region or either edge, in original-song seconds."""

    selection_changed = Signal(float, float)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.data: WaveformData | None = None
        self.start = 0.0
        self.end = 0.0
        self._drag = ""
        self._anchor = 0.0
        self._initial = (0.0, 0.0)
        self.setMinimumHeight(115)
        self.setMouseTracking(True)

    def set_selection(self, start, end):
        self.start, self.end = start, end
        self.update()

    def _time(self, x):
        return min(1.0, max(0.0, (x - 10) / max(1, self.width() - 20))) * (
            self.data.duration_seconds if self.data else 0
        )

    def _x(self, seconds):
        return 10 + seconds / self.data.duration_seconds * (self.width() - 20)

    def paintEvent(self, _event):
        painter = QPainter(self)
        painter.fillRect(self.rect(), self.palette().base())
        if not self.data:
            painter.setPen(self.palette().text().color())
            painter.drawText(self.rect(), Qt.AlignmentFlag.AlignCenter, "Whole-song waveform")
            return
        middle = (self.height() - 22) / 2
        width = max(1, self.width() - 20)
        left, right = self._x(self.start), self._x(self.end)
        painter.fillRect(QRectF(left, 4, right - left, middle * 2 - 8), QColor(67, 140, 230, 65))
        peaks = self.data.peaks
        for pixel in range(width):
            a = pixel * len(peaks) // width
            b = max(a + 1, (pixel + 1) * len(peaks) // width)
            peak = max(peaks[a:b], default=0.0) * (middle - 7)
            painter.setPen(QColor("#70b7ff") if left <= pixel + 10 <= right else
                           self.palette().mid().color())
            painter.drawLine(pixel + 10, int(middle - peak), pixel + 10, int(middle + peak))
        painter.setPen(QPen(QColor("#71b8ff"), 3))
        for x in (left, right):
            painter.drawLine(int(x), 4, int(x), int(middle * 2 - 4))
        painter.setPen(self.palette().text().color())
        painter.drawText(10, self.height() - 5, "0:00")
        seconds = self.data.duration_seconds
        label = f"{int(seconds // 60)}:{seconds % 60:05.2f}"
        painter.drawText(self.width() - 10 - painter.fontMetrics().horizontalAdvance(label),
                         self.height() - 5, label)

    def mousePressEvent(self, event):
        if not self.data or event.button() != Qt.MouseButton.LeftButton:
            return
        x = event.position().x()
        left, right = self._x(self.start), self._x(self.end)
        if min(abs(x - left), abs(x - right)) <= 9:
            self._drag = "left" if abs(x - left) <= abs(x - right) else "right"
        elif left <= x <= right:
            self._drag = "move"
        else:
            length = self.end - self.start
            start = max(0.0, min(self._time(x) - length / 2,
                                 self.data.duration_seconds - length))
            self.selection_changed.emit(start, start + length)
            self._drag = "move"
        self._anchor = self._time(x)
        self._initial = self.start, self.end
        event.accept()

    def mouseMoveEvent(self, event):
        if not self.data:
            return
        x = event.position().x()
        if not self._drag:
            edge = min(abs(x - self._x(self.start)), abs(x - self._x(self.end))) <= 9
            self.setCursor(Qt.CursorShape.SizeHorCursor if edge else Qt.CursorShape.OpenHandCursor)
            return
        start, end = self._initial
        total = self.data.duration_seconds
        minimum = min(0.05, total)
        t = self._time(x)
        if self._drag == "left":
            start = max(0, min(t, end - minimum))
        elif self._drag == "right":
            end = min(total, max(t, start + minimum))
        else:
            length = end - start
            start = max(0, min(start + t - self._anchor, total - length))
            end = start + length
        self.selection_changed.emit(start, end)

    def mouseReleaseEvent(self, _event):
        self._drag = ""


class TrimThread(QThread):
    succeeded = Signal(str)
    failed = Signal(str)

    def __init__(self, source, start, length, cache_dir, parent):
        super().__init__(parent)
        self.args = source, start, length, cache_dir

    def run(self):
        try:
            self.succeeded.emit(str(materialize_trim(*self.args)))
        except Exception as exc:
            self.failed.emit(str(exc))


class MusicTrimPanel(QGroupBox):
    confirmed = Signal(str)
    pending_changed = Signal(bool)
    writing_changed = Signal(bool)

    def __init__(self, parent=None, cache_dir=".local/music-trims"):
        super().__init__("Trim soundtrack", parent)
        self.cache_dir = Path(cache_dir)
        self.source = ""
        self.data = None
        self._decoder = None
        self._writer = None
        self._pending = False
        self._locked = False
        self._previewing = False
        root = QVBoxLayout(self)
        self.waveform = TrimWaveform(self)
        self.waveform.selection_changed.connect(self._set_range)
        root.addWidget(self.waveform)
        controls = QHBoxLayout()
        self.start = QDoubleSpinBox(self)
        self.length = QDoubleSpinBox(self)
        for spin in (self.start, self.length):
            spin.setDecimals(3)
            spin.setSingleStep(0.1)
            spin.setSuffix(" s")
            spin.setRange(0, 0)
        controls.addWidget(QLabel("Start"))
        controls.addWidget(self.start)
        controls.addWidget(QLabel("Length"))
        controls.addWidget(self.length)
        self.end_label = QLabel("End: —")
        controls.addWidget(self.end_label)
        controls.addStretch()
        root.addLayout(controls)
        self.start.valueChanged.connect(self._from_fields)
        self.length.valueChanged.connect(self._from_fields)
        actions = QHBoxLayout()
        self.full_button = QPushButton("Full song")
        self.full_button.clicked.connect(self._full_song)
        self.play_button = QPushButton("Replay snippet")
        self.play_button.clicked.connect(self.replay)
        self.stop_button = QPushButton("Stop")
        self.stop_button.clicked.connect(self.stop)
        self.confirm_button = QPushButton("Confirm music selection")
        self.confirm_button.clicked.connect(self.confirm)
        for button in (self.full_button, self.play_button, self.stop_button, self.confirm_button):
            actions.addWidget(button)
        actions.addStretch()
        root.addLayout(actions)
        self.status = QLabel(
            "Choose a soundtrack to see its waveform. Drag the window or either edge."
        )
        self.status.setWordWrap(True)
        root.addWidget(self.status)
        self.audio_output = QAudioOutput(self)
        self.player = QMediaPlayer(self)
        self.player.setAudioOutput(self.audio_output)
        self.player.positionChanged.connect(self._position_changed)
        self.player.mediaStatusChanged.connect(self._media_status)
        self.player.errorOccurred.connect(self._playback_error)
        self._update_controls()

    def _set_pending(self, pending):
        self._pending = pending
        self.pending_changed.emit(pending)
        self._update_controls()

    @property
    def is_writing(self):
        return self._writer is not None

    def set_locked(self, locked):
        self._locked = locked
        self._update_controls()

    def _update_controls(self):
        usable = self.data is not None and self._writer is None and not self._locked
        for widget in (self.waveform, self.start, self.length, self.full_button, self.play_button):
            widget.setEnabled(usable)
        self.stop_button.setEnabled(usable and self._previewing)
        self.confirm_button.setEnabled(usable and self._pending)

    def load_source(self, path, *, require_confirmation=True):
        self.stop()
        self.player.setSource(QUrl())
        self._stop_decoder()
        self.source = path
        self.data = None
        self.waveform.data = None
        self.waveform.update()
        self._set_pending(bool(path) and require_confirmation)
        if not path:
            self.status.setText("Choose a soundtrack to see its waveform.")
            return
        self.status.setText("Loading whole-song waveform…")
        thread = WaveformAnalysisThread(path, self)
        self._decoder = thread
        thread.waveform_ready.connect(self._waveform_ready)
        thread.waveform_failed.connect(self._waveform_failed)
        thread.start()

    def _stop_decoder(self):
        if self._decoder is not None:
            self._decoder.cancel()
            self._decoder.wait()
            self._decoder.deleteLater()
            self._decoder = None

    def _waveform_ready(self, data):
        if self.sender() is not self._decoder:
            return
        self.data = data
        self.waveform.data = data
        self._set_range(0, data.duration_seconds, edited=False)
        self.status.setText("Drag the window or either edge, enter a length, then confirm.")
        self._update_controls()

    def _waveform_failed(self, message):
        if self.sender() is not self._decoder:
            return
        self.status.setText(f"Could not load waveform: {message}")

    def _set_range(self, start, end, edited=True):
        if not self.data:
            return
        total = self.data.duration_seconds
        minimum = min(0.05, total)
        start = max(0.0, min(round(start, 3), total - minimum))
        end = min(total, max(start + minimum, round(end, 3)))
        for spin in (self.start, self.length):
            spin.blockSignals(True)
        self.start.setRange(0, max(0, total - minimum))
        self.length.setRange(minimum, total)
        self.start.setValue(start)
        self.length.setValue(end - start)
        for spin in (self.start, self.length):
            spin.blockSignals(False)
        self.waveform.set_selection(start, end)
        self.end_label.setText(f"End: {end:.3f} s")
        if edited:
            self.stop()
            self._set_pending(True)
            self.status.setText("Unconfirmed selection. Confirm before continuing.")

    def _from_fields(self):
        if self.data:
            length = min(self.length.value(), self.data.duration_seconds)
            start = min(self.start.value(), self.data.duration_seconds - length)
            self._set_range(start, start + length)

    def _full_song(self):
        if self.data:
            self._set_range(0, self.data.duration_seconds)

    def replay(self):
        if not self.data:
            return
        self.stop()
        self._previewing = True
        url = QUrl.fromLocalFile(str(Path(self.source).expanduser().resolve()))
        if self.player.source() != url:
            self.player.setSource(url)
        else:
            self.player.setPosition(round(self.waveform.start * 1000))
            self.player.play()
        self._update_controls()

    def _media_status(self, status):
        if self._previewing and status == QMediaPlayer.MediaStatus.LoadedMedia:
            self.player.setPosition(round(self.waveform.start * 1000))
            self.player.play()
        elif status == QMediaPlayer.MediaStatus.EndOfMedia:
            self.stop()

    def _position_changed(self, position):
        if self._previewing and position >= round(self.waveform.end * 1000):
            self.stop()

    def _playback_error(self, _error, message):
        self.stop()
        self.status.setText(f"Could not audition soundtrack: {message}")

    def stop(self):
        self._previewing = False
        self.player.stop()
        self._update_controls()

    def confirm(self):
        if not self.data or not self._pending or self._writer is not None:
            return
        self.stop()
        start, end = self.waveform.start, self.waveform.end
        if start == 0 and end == self.data.duration_seconds:
            self._confirmed(self.source)
            return
        self.status.setText("Preparing confirmed lossless snippet…")
        thread = TrimThread(self.source, start, end - start, self.cache_dir, self)
        self._writer = thread
        self.writing_changed.emit(True)
        thread.succeeded.connect(self._confirmed)
        thread.failed.connect(self._confirm_failed)
        thread.finished.connect(self._writer_finished)
        self._update_controls()
        thread.start()

    def _confirmed(self, path):
        self.status.setText(f"Confirmed: {self.waveform.start:.3f}–{self.waveform.end:.3f} s "
                            f"({self.waveform.end - self.waveform.start:.3f} s)")
        self.confirmed.emit(path)
        self._set_pending(False)

    def _confirm_failed(self, message):
        self.status.setText(f"Could not confirm snippet: {message}")

    def _writer_finished(self):
        thread = self._writer
        self._writer = None
        self.writing_changed.emit(False)
        if thread:
            thread.deleteLater()
        self._update_controls()

    def hideEvent(self, event):
        self.stop()
        super().hideEvent(event)

    def wait_for_workers(self):
        self.stop()
        self._stop_decoder()
        if self._writer is not None:
            self._writer.wait()
            self._writer = None
