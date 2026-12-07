"""Tests for compact audio waveform decoding."""

from __future__ import annotations

import math
import struct
import subprocess

import pytest

from aesthetic_studio.gui.waveform import decode_waveform


def test_decode_waveform_builds_normalized_peak_envelope(tmp_path, monkeypatch) -> None:
    source = tmp_path / "track.wav"
    source.touch()
    samples = [0.25] * 25 + [-0.5] * 25 + [0.75] * 25 + [0.1] * 25
    payload = struct.pack("<100f", *samples)

    class FakeProcess:
        returncode = 0

        def communicate(self, timeout=None):
            return payload, b""

        def poll(self):
            return 0

    monkeypatch.setattr(subprocess, "Popen", lambda *args, **kwargs: FakeProcess())

    waveform = decode_waveform(
        source,
        ffmpeg_path="ffmpeg",
        sample_rate=1000,
        samples_per_peak=25,
    )

    assert waveform.peaks == pytest.approx((0.25, 0.5, 0.75, 0.1))
    assert waveform.duration_seconds == pytest.approx(0.1)
    assert waveform.samples_per_second == pytest.approx(40)


def test_decode_waveform_rejects_empty_audio_output(tmp_path, monkeypatch) -> None:
    source = tmp_path / "silent-container.wav"
    source.touch()

    class FakeProcess:
        returncode = 0

        def communicate(self, timeout=None):
            return b"", b""

        def poll(self):
            return 0

    monkeypatch.setattr(subprocess, "Popen", lambda *args, **kwargs: FakeProcess())

    with pytest.raises(RuntimeError, match="no audio samples"):
        decode_waveform(source, ffmpeg_path="ffmpeg")


def test_decode_waveform_reports_ffmpeg_diagnostics(tmp_path, monkeypatch) -> None:
    source = tmp_path / "broken.wav"
    source.touch()

    class FakeProcess:
        returncode = 1

        def communicate(self, timeout=None):
            return b"", b"invalid audio stream"

        def poll(self):
            return 1

    monkeypatch.setattr(subprocess, "Popen", lambda *args, **kwargs: FakeProcess())

    with pytest.raises(RuntimeError, match="invalid audio stream"):
        decode_waveform(source, ffmpeg_path="ffmpeg")


def test_decode_waveform_rejects_invalid_peak_configuration(tmp_path) -> None:
    source = tmp_path / "track.wav"
    source.touch()

    with pytest.raises(ValueError, match="must be positive"):
        decode_waveform(source, sample_rate=0)
