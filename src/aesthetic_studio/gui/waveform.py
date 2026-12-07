"""Audio waveform decoding and a lightweight timeline display."""

from __future__ import annotations

import array
import math
import shutil
import subprocess
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

from PySide6.QtCore import QThread, Signal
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
    cancel_check: Callable[[], bool] | None = None,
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
        process = subprocess.Popen(
            command,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
        )
    except OSError as exc:
        raise RuntimeError(f"Could not start FFmpeg: {exc}") from exc

    started_at = time.monotonic()
    try:
        while True:
            if cancel_check is not None and cancel_check():
                process.terminate()
                try:
                    process.communicate(timeout=3)
                except subprocess.TimeoutExpired:
                    process.kill()
                    process.communicate()
                raise RuntimeError("Audio waveform decoding was cancelled.")
            if time.monotonic() - started_at >= 180:
                process.kill()
                process.communicate()
                raise RuntimeError("Audio waveform decoding timed out after 180 seconds.")
            try:
                stdout, stderr = process.communicate(timeout=0.1)
                break
            except subprocess.TimeoutExpired:
                continue
    except Exception:
        if process.poll() is None:
            process.kill()
            process.communicate()
        raise

    if process.returncode != 0:
        detail = stderr.decode("utf-8", errors="replace").strip()
        raise RuntimeError(detail or "FFmpeg could not decode the soundtrack.")
    if len(stdout) < 4:
        raise RuntimeError("FFmpeg returned no audio samples.")

    samples = array.array("f")
    samples.frombytes(stdout[: len(stdout) - len(stdout) % 4])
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
        self._cancel_event = threading.Event()

    def cancel(self) -> None:
        """Request a clean stop of the FFmpeg decoder."""
        self._cancel_event.set()

    def run(self) -> None:
        try:
            data = decode_waveform(self.path, cancel_check=self._cancel_event.is_set)
            if not self._cancel_event.is_set():
                self.waveform_ready.emit(data)
        except Exception as exc:
            if not self._cancel_event.is_set():
                self.waveform_failed.emit(str(exc))
