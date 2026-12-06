"""Tests for optional short-time RMS energy analysis."""

from __future__ import annotations

import sys
from types import SimpleNamespace

import pytest

from aesthetic_studio.audio.energy import (
    AudioEnergyEnvelope,
    AudioEnergyError,
    AudioEnergyPoint,
    analyze_audio_energy,
)


def fake_librosa(values=(0.0, 0.5, 1.0, 0.25)):
    return SimpleNamespace(
        load=lambda path, sr, mono: ([0.0] * 400, 100),
        feature=SimpleNamespace(rms=lambda **kwargs: [list(values)]),
        frames_to_time=lambda frames, sr, hop_length: [
            frame * hop_length / sr for frame in frames
        ],
    )


def test_energy_analysis_returns_normalized_rms_samples(tmp_path, monkeypatch) -> None:
    source = tmp_path / "track.wav"
    source.write_bytes(b"fixture")
    monkeypatch.setitem(sys.modules, "librosa", fake_librosa())

    envelope = analyze_audio_energy(source, hop_length=10, frame_length=20)

    assert envelope.source_path == str(source)
    assert envelope.duration_seconds == 4.0
    assert envelope.hop_length == 10
    assert [point.time_seconds for point in envelope.points] == [0.0, 0.1, 0.2, 0.3]
    assert [point.energy for point in envelope.points] == [0.0, 0.5, 1.0, 0.25]


def test_silence_produces_zero_energy(tmp_path, monkeypatch) -> None:
    source = tmp_path / "silence.wav"
    source.write_bytes(b"fixture")
    monkeypatch.setitem(sys.modules, "librosa", fake_librosa((0.0, 0.0)))

    envelope = analyze_audio_energy(source, hop_length=10, frame_length=20)

    assert [point.energy for point in envelope.points] == [0.0, 0.0]


def test_energy_envelope_rejects_unsorted_or_out_of_range_points() -> None:
    with pytest.raises(ValueError, match="strictly increasing"):
        AudioEnergyEnvelope(
            source_path="track.wav",
            duration_seconds=2.0,
            points=(AudioEnergyPoint(1.0, 0.5), AudioEnergyPoint(0.5, 0.2)),
            hop_length=512,
        )
    with pytest.raises(ValueError, match="cannot exceed"):
        AudioEnergyEnvelope(
            source_path="track.wav",
            duration_seconds=1.0,
            points=(AudioEnergyPoint(1.1, 0.5),),
            hop_length=512,
        )


def test_energy_point_validates_normalized_values() -> None:
    with pytest.raises(ValueError, match="between 0 and 1"):
        AudioEnergyPoint(0.0, 1.1)


def test_energy_analysis_rejects_missing_file(tmp_path) -> None:
    with pytest.raises(AudioEnergyError, match="does not exist"):
        analyze_audio_energy(tmp_path / "missing.wav")


def test_energy_analysis_rejects_invalid_parameters(tmp_path) -> None:
    source = tmp_path / "track.wav"
    source.write_bytes(b"fixture")
    with pytest.raises(AudioEnergyError, match="positive integer"):
        analyze_audio_energy(source, hop_length=0)
    with pytest.raises(AudioEnergyError, match="at least as large"):
        analyze_audio_energy(source, hop_length=20, frame_length=10)


def test_energy_analysis_reports_missing_optional_dependency(tmp_path, monkeypatch) -> None:
    source = tmp_path / "track.wav"
    source.write_bytes(b"fixture")
    monkeypatch.setitem(sys.modules, "librosa", None)

    with pytest.raises(AudioEnergyError, match="audio-analysis"):
        analyze_audio_energy(source)


def test_energy_analysis_wraps_decoder_errors(tmp_path, monkeypatch) -> None:
    source = tmp_path / "track.wav"
    source.write_bytes(b"fixture")
    broken = fake_librosa()
    broken.load = lambda path, sr, mono: (_ for _ in ()).throw(ValueError("decoder failed"))
    monkeypatch.setitem(sys.modules, "librosa", broken)

    with pytest.raises(AudioEnergyError, match="decoder failed"):
        analyze_audio_energy(source)
