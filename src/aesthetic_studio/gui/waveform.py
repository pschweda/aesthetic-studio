"""Audio waveform decoding and a lightweight timeline display."""

from __future__ import annotations

import array
import math
import shutil
import subprocess
from dataclasses import dataclass
from pathlib import Path

from PySide6.QtCore import QThread, Signal
from PySide6.QtGui import QColor, QPainter, QPen
from PySide6.QtWidgets import QWidget


@dataclass(frozen=True, slots=True)
class WaveformData:
    """Peak amplitudes sampled at a fixed temporal resolution."""

    peaks: tuple[float, ...]
    duration_seconds: float
    samples_per_second: float


def decode_waveform(
    path: str | Path,
    *,
    ffmpeg_path: str | None = None,
    sample_rate: int = 1000,
    samples_per_peak: int = 50,
) -> WaveformData:
    """Decode mono audio to a compact peak envelope using FFmpeg."""
    if sample_rate <= 0 or samples_per_peak <= 0:
        raise ValueError("Waveform sample rate and peak interval must be positive.")
    executable = ffmpeg_path or shutil.which("ffmpeg")
    if executable is None:
        raise RuntimeError("FFmpeg was not found. Install FFmpeg to display audio waveforms.")
    source = Path(path).expanduser()
    if not source.is_file():
        raise RuntimeError(f"Audio file does not exist: {source}")

    command = [
        executable,
        "-nostdin",
        "-v",
        "error",
        "-i",
        str(source),
        "-vn",
        "-ac",
        "1",
        "-ar",
        str(sample_rate),
        "-f",
        "f32le",
        "pipe:1",
    ]
    try:
        completed = subprocess.run(
            command,
            check=False,
            capture_output=True,
            timeout=180,
        )
    except subprocess.TimeoutExpired as exc:
        raise RuntimeError("Audio waveform decoding timed out after 180 seconds.") from exc
    except OSError as exc:
        raise RuntimeError(f"Could not start FFmpeg: {exc}") from exc
    if completed.returncode != 0:
        detail = completed.stderr.decode("utf-8", errors="replace").strip()
        raise RuntimeError(detail or "FFmpeg could not decode the soundtrack.")
    if len(completed.stdout) < 4:
        raise RuntimeError("FFmpeg returned no audio samples.")

    samples = array.array("f")
    samples.frombytes(completed.stdout[: len(completed.stdout) - len(completed.stdout) % 4])
    peaks = []
    for offset in range(0, len(samples), samples_per_peak):
        chunk = samples[offset : offset + samples_per_peak]
        peak = max((abs(value) for value in chunk if math.isfinite(value)), default=0.0)
        peaks.append(min(1.0, peak))
    return WaveformData(
        peaks=tuple(peaks),
        duration_seconds=len(samples) / sample_rate,
        samples_per_second=sample_rate / samples_per_peak,
    )


class WaveformAnalysisThread(QThread):
    """Decode a soundtrack away from the GUI thread."""

    waveform_ready = Signal(object)
    waveform_failed = Signal(str)

    def __init__(self, path: str, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.path = path

    def run(self) -> None:
        try:
            self.waveform_ready.emit(decode_waveform(self.path))
        except Exception as exc:
            self.waveform_failed.emit(str(exc))


class AudioWaveformWidget(QWidget):
    """Draw a soundtrack segment aligned to the project timeline."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setMinimumHeight(76)
        self.setMaximumHeight(110)
        self.setToolTip("Audio waveform aligned to the project timeline")
        self._data: WaveformData | None = None
        self._start_seconds = 0.0
        self._source_in_seconds = 0.0
        self._duration_seconds = 0.0
        self._timeline_duration = 0.0

    def set_track(self, track, timeline_duration: float, data: WaveformData) -> None:
        self._data = data
        self._start_seconds = track.start_seconds
        self._source_in_seconds = track.source_in_seconds
        self._duration_seconds = track.duration_seconds
        self._timeline_duration = max(timeline_duration, track.end_seconds, 0.001)
        self.update()

    def clear(self) -> None:
        self._data = None
        self.update()

    def paintEvent(self, event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, False)
        painter.fillRect(self.rect(), self.palette().base())
        bounds = self.rect().adjusted(8, 8, -8, -8)
        center_y = bounds.center().y()
        painter.setPen(QPen(self.palette().mid().color(), 1))
        painter.drawLine(bounds.left(), center_y, bounds.right(), center_y)
        if self._data is None or not self._data.peaks or self._timeline_duration <= 0:
            return

        left = bounds.left() + round(
            bounds.width() * self._start_seconds / self._timeline_duration
        )
        right = bounds.left() + round(
            bounds.width()
            * (self._start_seconds + self._duration_seconds)
            / self._timeline_duration
        )
        left = max(bounds.left(), min(bounds.right(), left))
        right = max(left, min(bounds.right(), right))
        if right <= left:
            return

        color = self.palette().highlight().color()
        color.setAlpha(210)
        painter.setPen(QPen(color, 1))
        peak_count = len(self._data.peaks)
        for x in range(left, right + 1):
            fraction = (x - left) / max(1, right - left)
            source_time = self._source_in_seconds + fraction * self._duration_seconds
            index = min(
                peak_count - 1,
                max(0, int(source_time * self._data.samples_per_second)),
            )
            amplitude = self._data.peaks[index]
            half_height = max(1, round(amplitude * (bounds.height() / 2)))
            painter.drawLine(x, center_y - half_height, x, center_y + half_height)


class WaveformAnalysisThreadFactory:
    """Small seam to keep thread creation explicit in the timeline panel."""

    @staticmethod
    def create(path: str, parent: QWidget) -> WaveformAnalysisThread:
        return WaveformAnalysisThread(path, parent)
