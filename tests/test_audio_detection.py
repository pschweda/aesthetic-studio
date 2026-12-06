"""Tests for the optional librosa beat/onset detector."""

from __future__ import annotations

import sys
from types import SimpleNamespace

import pytest

from aesthetic_studio.audio.analysis import SyncEventType
from aesthetic_studio.audio.detection import (
    AudioAnalysisDependencyError,
    AudioDetectionError,
    analyze_audio_file,
)


def fake_librosa():
    return SimpleNamespace(
        load=lambda path, sr, mono: ([0.0] * 500, 100),
        beat=SimpleNamespace(beat_track=lambda **kwargs: (120.0, [2, 4])),
        onset=SimpleNamespace(
            onset_strength=lambda **kwargs: [0.0, 0.5, 1.0, 0.25, 0.75],
            onset_detect=lambda **kwargs: [1, 3],
        ),
        frames_to_time=lambda frames, sr, hop_length: [
            frame * hop_length / sr for frame in frames
        ],
    )


def test_detector_returns_beats_onsets_and_tempo(tmp_path, monkeypatch) -> None:
    source = tmp_path / "track.wav"
    source.write_bytes(b"fixture")
    monkeypatch.setitem(sys.modules, "librosa", fake_librosa())

    analysis = analyze_audio_file(source, hop_length=10)

    assert analysis.duration_seconds == 5.0
    assert analysis.tempo_bpm == 120.0
    assert analysis.analysis_method == "librosa.beat_track+onset_detect"
    assert [(event.time_seconds, event.event_type) for event in analysis.events] == [
        (0.1, SyncEventType.ONSET),
        (0.2, SyncEventType.BEAT),
        (0.3, SyncEventType.ONSET),
        (0.4, SyncEventType.BEAT),
    ]
    assert all(0.0 <= event.strength <= 1.0 for event in analysis.events)


def test_detection_is_repeatable_for_the_same_source_and_audio(
    tmp_path, monkeypatch
) -> None:
    source = tmp_path / "track.wav"
    source.write_bytes(b"fixture")
    monkeypatch.setitem(sys.modules, "librosa", fake_librosa())

    first = analyze_audio_file(source, hop_length=10)
    second = analyze_audio_file(source, hop_length=10)

    assert [event.event_id for event in first.events] == [
        event.event_id for event in second.events
    ]
    assert first.to_dict()["events"] == second.to_dict()["events"]


def test_detector_rejects_missing_file(tmp_path) -> None:
    with pytest.raises(AudioDetectionError, match="does not exist"):
        analyze_audio_file(tmp_path / "missing.wav")


def test_detector_rejects_invalid_hop_length(tmp_path) -> None:
    source = tmp_path / "track.wav"
    source.write_bytes(b"fixture")

    with pytest.raises(AudioDetectionError, match="positive integer"):
        analyze_audio_file(source, hop_length=0)


def test_detector_reports_missing_optional_dependency(tmp_path, monkeypatch) -> None:
    source = tmp_path / "track.wav"
    source.write_bytes(b"fixture")
    monkeypatch.setitem(sys.modules, "librosa", None)

    with pytest.raises(AudioAnalysisDependencyError, match="audio-analysis"):
        analyze_audio_file(source)


def test_detector_wraps_decoder_errors(tmp_path, monkeypatch) -> None:
    source = tmp_path / "track.wav"
    source.write_bytes(b"fixture")
    broken = fake_librosa()
    broken.load = lambda path, sr, mono: (_ for _ in ()).throw(
        ValueError("decoder failed")
    )
    monkeypatch.setitem(sys.modules, "librosa", broken)

    with pytest.raises(AudioDetectionError, match="decoder failed"):
        analyze_audio_file(source)
