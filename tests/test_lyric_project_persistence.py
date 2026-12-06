"""Tests for persisting lyric documents inside timeline projects."""

from __future__ import annotations

import json
from dataclasses import replace

import pytest

from aesthetic_studio.project.models import Timeline, TimelineValidationError
from aesthetic_studio.text.lyrics import import_lyrics


def make_timed_lyrics():
    lyrics = import_lyrics("[00:01.20]Hello world\n[00:02.30]Again")
    first_line = replace(
        lyrics.lines[0],
        words=[
            replace(lyrics.lines[0].words[0], start_seconds=1.2, end_seconds=1.45),
            replace(lyrics.lines[0].words[1], start_seconds=1.46, end_seconds=1.9),
        ],
    )
    return replace(lyrics, lines=[first_line, lyrics.lines[1]])


def test_timeline_round_trip_preserves_imported_and_word_level_lyrics(tmp_path):
    lyrics = make_timed_lyrics()
    timeline = Timeline(lyrics=lyrics)

    payload = json.loads(json.dumps(timeline.to_dict()))
    assert Timeline.from_dict(payload) == timeline
    project_path = tmp_path / "lyrics-project.json"
    timeline.save(project_path)
    restored = Timeline.load(project_path)

    assert restored.lyrics == lyrics
    assert restored.lyrics.document_id == lyrics.document_id
    assert restored.lyrics.lines[0].line_id == lyrics.lines[0].line_id
    assert restored.lyrics.lines[0].words[0].word_id == lyrics.lines[0].words[0].word_id
    assert restored.lyrics.lines[0].words[0].start_seconds == 1.2
    event_types = {event.event_type.value for event in restored.lyrics.to_sync_events()}
    assert {"lyric_phrase", "lyric_word"} <= event_types


def test_legacy_schema_one_projects_load_and_upgrade_without_lyrics():
    payload = Timeline(name="Legacy project").to_dict()
    payload["schema_version"] = 1
    payload.pop("lyrics")

    restored = Timeline.from_dict(payload)

    assert restored.schema_version == 2
    assert restored.lyrics is None
    assert restored.to_dict()["schema_version"] == 2


def test_timeline_rejects_malformed_persisted_lyrics():
    payload = Timeline().to_dict()
    payload["lyrics"] = {
        "document_id": "lyrics-1",
        "source_format": "plain",
        "offset_seconds": 0.0,
        "lines": [
            {
                "line_id": "line-1",
                "text": "Broken timing",
                "words": [
                    {
                        "word_id": "word-1",
                        "text": "Broken",
                        "start_seconds": 2.0,
                        "end_seconds": 1.0,
                    }
                ],
            }
        ],
    }

    with pytest.raises(TimelineValidationError, match="Invalid lyric document data"):
        Timeline.from_dict(payload)
