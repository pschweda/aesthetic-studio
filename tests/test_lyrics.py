import pytest

from aesthetic_studio.audio import AudioAnalysis, SyncEvent, SyncEventType
from aesthetic_studio.text.lyrics import LyricImportError, LyricWord, import_lyrics


def test_import_plain_text_creates_untimed_words():
    document = import_lyrics("First line here\nSecond line")

    assert document.source_format == "plain"
    assert [line.text for line in document.lines] == ["First line here", "Second line"]
    assert [word.text for word in document.lines[0].words] == ["First", "line", "here"]
    assert all(word.start_seconds is None for line in document.lines for word in line.words)
    assert document.to_sync_events() == []


def test_import_lrc_assigns_line_times_but_not_word_times():
    document = import_lyrics("[00:01.25]First line\n[00:03.50][00:04.00]Second line")

    assert document.source_format == "lrc"
    assert [line.start_seconds for line in document.lines] == [1.25, 3.5, 4.0]
    assert [line.text for line in document.lines] == [
        "First line", "Second line", "Second line"
    ]
    events = document.to_sync_events()
    assert [event.event_type for event in events] == [
        SyncEventType.LYRIC_PHRASE,
        SyncEventType.LYRIC_PHRASE,
        SyncEventType.LYRIC_PHRASE,
    ]
    assert [event.time_seconds for event in events] == [1.25, 3.5, 4.0]


def test_import_lrc_metadata_and_offset():
    document = import_lyrics("[ar:Artist]\n[ti:Title]\n[00:10.00]Line", offset_seconds=0.5)

    assert len(document.lines) == 1
    assert document.lines[0].start_seconds == 10.5


def test_invalid_lrc_seconds_are_rejected():
    with pytest.raises(LyricImportError, match="seconds field"):
        import_lyrics("[00:60.00]Invalid")


def test_offset_cannot_create_negative_timestamp():
    with pytest.raises(LyricImportError, match="below zero"):
        import_lyrics("[00:01.00]Line", offset_seconds=-2)


def test_word_timing_is_exported_to_sync_event():
    document = import_lyrics("hello")
    document.lines[0].words[0] = LyricWord("hello", start_seconds=1.0, end_seconds=1.4)

    events = document.to_sync_events()

    assert len(events) == 1
    assert events[0].event_type is SyncEventType.LYRIC_WORD
    assert events[0].label == "hello"
    assert events[0].time_seconds == 1.0


def test_add_to_analysis_preserves_existing_events():
    analysis = AudioAnalysis(
        source_path="track.mp3",
        duration_seconds=20,
        events=[SyncEvent(time_seconds=0.5, event_type=SyncEventType.BEAT)],
        tempo_bpm=120,
    )
    document = import_lyrics("[00:02.00]Hello")

    updated = document.add_to_analysis(analysis)

    assert len(analysis.events) == 1
    assert len(updated.events) == 2
    assert updated.tempo_bpm == 120
    assert updated.source_path == "track.mp3"


def test_invalid_word_interval_is_rejected():
    with pytest.raises(LyricImportError, match="later than its start"):
        LyricWord("bad", start_seconds=2, end_seconds=1)



def test_lrc_millisecond_precision_is_preserved():
    document = import_lyrics("[00:01.125]Precise timestamp")

    assert document.lines[0].start_seconds == 1.125


def test_negative_offset_is_allowed_when_result_stays_nonnegative():
    document = import_lyrics("[00:05.00]Line", offset_seconds=-1)

    assert document.lines[0].start_seconds == 4.0
