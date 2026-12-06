"""Tests for reusable audio synchronization event data."""

import json

import pytest

from aesthetic_studio.audio.analysis import (
    AUDIO_ANALYSIS_SCHEMA_VERSION,
    AudioAnalysis,
    AudioAnalysisFileError,
    AudioAnalysisValidationError,
    SyncEvent,
    SyncEventSource,
    SyncEventType,
)


def make_analysis() -> AudioAnalysis:
    return AudioAnalysis(
        source_path="E:/Aesthetic/music/demo.mp3",
        duration_seconds=12.0,
        tempo_bpm=120.0,
        analysis_method="test-detector",
        analysis_id="analysis-1",
        events=[
            SyncEvent(
                time_seconds=0.5,
                event_type=SyncEventType.DOWNBEAT,
                event_id="event-1",
                strength=0.9,
                confidence=0.95,
            ),
            SyncEvent(
                time_seconds=1.0,
                event_type=SyncEventType.LYRIC_WORD,
                event_id="event-2",
                source=SyncEventSource.IMPORTED,
                label="hello",
                confidence=0.8,
            ),
            SyncEvent(
                time_seconds=2.0,
                event_type=SyncEventType.ONSET,
                event_id="event-3",
                source=SyncEventSource.MANUAL,
                strength=0.6,
            ),
        ],
    )


def test_analysis_serializes_and_restores_events() -> None:
    analysis = make_analysis()
    restored = AudioAnalysis.from_dict(analysis.to_dict())

    assert restored.to_dict() == analysis.to_dict()
    assert restored.events[1].event_type is SyncEventType.LYRIC_WORD
    assert restored.events[1].source is SyncEventSource.IMPORTED


def test_analysis_schema_version_is_explicit() -> None:
    assert make_analysis().to_dict()["schema_version"] == AUDIO_ANALYSIS_SCHEMA_VERSION


def test_analysis_saves_and_loads_json(tmp_path) -> None:
    analysis = make_analysis()
    destination = tmp_path / "nested" / "analysis.json"

    saved_path = analysis.save(destination)
    restored = AudioAnalysis.load(saved_path)

    assert saved_path == destination
    assert restored.to_dict() == analysis.to_dict()
    assert json.loads(destination.read_text(encoding="utf-8"))["analysis_id"] == "analysis-1"


@pytest.mark.parametrize(
    ("kwargs", "message"),
    [
        ({"time_seconds": -0.1}, "time_seconds"),
        ({"time_seconds": float("nan")}, "finite"),
        ({"strength": 1.1}, "strength"),
        ({"confidence": -0.1}, "confidence"),
        ({"event_type": "unknown"}, "event type"),
        ({"source": "automatic-ish"}, "event source"),
        ({"event_type": SyncEventType.LYRIC_WORD, "label": None}, "label"),
    ],
)
def test_sync_event_rejects_invalid_values(kwargs, message) -> None:
    values = {"time_seconds": 1.0, "event_type": SyncEventType.BEAT}
    values.update(kwargs)

    with pytest.raises(AudioAnalysisValidationError, match=message):
        SyncEvent(**values)


def test_analysis_rejects_event_beyond_audio_duration() -> None:
    with pytest.raises(AudioAnalysisValidationError, match="cannot exceed"):
        AudioAnalysis(
            source_path="song.mp3",
            duration_seconds=3.0,
            events=[SyncEvent(time_seconds=3.01, event_type=SyncEventType.BEAT)],
        )


def test_analysis_rejects_duplicate_event_ids() -> None:
    event_a = SyncEvent(
        time_seconds=1.0, event_type=SyncEventType.BEAT, event_id="duplicate"
    )
    event_b = SyncEvent(
        time_seconds=2.0, event_type=SyncEventType.ONSET, event_id="duplicate"
    )

    with pytest.raises(AudioAnalysisValidationError, match="unique"):
        AudioAnalysis(
            source_path="song.mp3",
            duration_seconds=3.0,
            events=[event_a, event_b],
        )


def test_analysis_rejects_invalid_tempo_and_duration() -> None:
    with pytest.raises(AudioAnalysisValidationError, match="duration_seconds"):
        AudioAnalysis(source_path="song.mp3", duration_seconds=0)
    with pytest.raises(AudioAnalysisValidationError, match="tempo_bpm"):
        AudioAnalysis(source_path="song.mp3", duration_seconds=3, tempo_bpm=0)


def test_from_dict_rejects_unknown_schema_version() -> None:
    data = make_analysis().to_dict()
    data["schema_version"] = 99

    with pytest.raises(AudioAnalysisValidationError, match="Unsupported"):
        AudioAnalysis.from_dict(data)


def test_load_reports_malformed_json(tmp_path) -> None:
    source = tmp_path / "broken.json"
    source.write_text("{invalid", encoding="utf-8")

    with pytest.raises(AudioAnalysisFileError, match="Could not load"):
        AudioAnalysis.load(source)


def test_load_reports_invalid_analysis_document(tmp_path) -> None:
    source = tmp_path / "invalid.json"
    source.write_text(
        json.dumps({"schema_version": 1, "events": []}),
        encoding="utf-8",
    )

    with pytest.raises(AudioAnalysisFileError, match="Invalid audio analysis"):
        AudioAnalysis.load(source)
