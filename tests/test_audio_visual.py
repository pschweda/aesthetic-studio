"""Tests for single-decode soundtrack analysis used by visual rendering."""

from __future__ import annotations

import sys
from types import SimpleNamespace

import pytest

from aesthetic_studio.audio.analysis import SyncEventType
from aesthetic_studio.audio.visual import (
    AudioVisualAnalysisError,
    analyze_audio_visuals,
)


def fake_librosa(load_calls):
    def load(path, *, sr, mono):
        load_calls.append((path, sr, mono))
        return [0.0] * 400, 100

    return SimpleNamespace(
        load=load,
        feature=SimpleNamespace(rms=lambda **kwargs: [[0.0, 0.5, 1.0, 0.25]]),
        beat=SimpleNamespace(beat_track=lambda **kwargs: (120.0, [2, 4])),
        onset=SimpleNamespace(
            onset_strength=lambda **kwargs: [0.0, 0.5, 1.0, 0.25, 0.75],
            onset_detect=lambda **kwargs: [1, 3],
        ),
        frames_to_time=lambda frames, sr, hop_length: [
            frame * hop_length / sr for frame in frames
        ],
    )


def test_visual_analysis_decodes_once_and_returns_energy_and_sync_events(
    tmp_path, monkeypatch
) -> None:
    source = tmp_path / "track.wav"
    source.write_bytes(b"fixture")
    load_calls = []
    monkeypatch.setitem(sys.modules, "librosa", fake_librosa(load_calls))

    result = analyze_audio_visuals(source, hop_length=10, frame_length=20)

    assert len(load_calls) == 1
    assert load_calls[0] == (str(source), None, True)
    assert result.energy.source_path == str(source)
    assert result.sync.source_path == str(source)
    assert result.energy.duration_seconds == result.sync.duration_seconds == 4.0
    assert [point.energy for point in result.energy.points] == [0.0, 0.5, 1.0, 0.25]
    assert result.sync.tempo_bpm == 120.0
    assert [event.event_type for event in result.sync.events] == [
        SyncEventType.ONSET,
        SyncEventType.BEAT,
        SyncEventType.ONSET,
        SyncEventType.BEAT,
    ]


def test_visual_analysis_rejects_missing_file(tmp_path) -> None:
    with pytest.raises(AudioVisualAnalysisError, match="does not exist"):
        analyze_audio_visuals(tmp_path / "missing.wav")


def test_visual_analysis_rejects_invalid_parameters(tmp_path) -> None:
    source = tmp_path / "track.wav"
    source.write_bytes(b"fixture")
    with pytest.raises(AudioVisualAnalysisError, match="positive integer"):
        analyze_audio_visuals(source, hop_length=0)
    with pytest.raises(AudioVisualAnalysisError, match="at least as large"):
        analyze_audio_visuals(source, hop_length=20, frame_length=10)


def test_visual_analysis_wraps_decode_errors(tmp_path, monkeypatch) -> None:
    source = tmp_path / "track.wav"
    source.write_bytes(b"fixture")
    broken = fake_librosa([])
    broken.load = lambda path, sr, mono: (_ for _ in ()).throw(
        ValueError("decoder failed")
    )
    monkeypatch.setitem(sys.modules, "librosa", broken)

    with pytest.raises(AudioVisualAnalysisError, match="decoder failed"):
        analyze_audio_visuals(source)
