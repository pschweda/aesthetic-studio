from types import SimpleNamespace

import pytest

from aesthetic_studio.audio import AudioAnalysis
from aesthetic_studio.text.alignment import (
    LyricAlignmentDependencyError,
    LyricAlignmentError,
    align_lyrics_to_audio,
)
from aesthetic_studio.text.lyrics import import_lyrics


def _fake_whisperx(monkeypatch, aligned_words):
    calls = {}

    def load_audio(path):
        calls["audio_path"] = path
        return object()

    def load_align_model(*, language_code, device):
        calls["model_args"] = (language_code, device)
        return "model", {"language": language_code}

    def align(segments, model, metadata, audio, device, **kwargs):
        calls["segments"] = segments
        calls["align_args"] = kwargs
        return {"segments": [{"words": aligned_words}]}

    fake = SimpleNamespace(
        load_audio=load_audio,
        load_align_model=load_align_model,
        align=align,
    )
    monkeypatch.setattr(
        "aesthetic_studio.text.alignment._load_whisperx",
        lambda: fake,
    )
    return calls


def _analysis(path):
    return AudioAnalysis(source_path=str(path), duration_seconds=10.0)


def test_alignment_adds_word_times_and_preserves_ids_and_lines(tmp_path, monkeypatch):
    audio_path = tmp_path / "track.wav"
    audio_path.write_bytes(b"fixture")
    lyrics = import_lyrics("Hello there\nHow are you")
    original_ids = [
        word.word_id for line in lyrics.lines for word in line.words
    ]
    calls = _fake_whisperx(monkeypatch, [
        {"word": "Hello", "start": 1.0, "end": 1.3},
        {"word": "there", "start": 1.3, "end": 1.8},
        {"word": "How", "start": 3.0, "end": 3.2},
        {"word": "are", "start": 3.2, "end": 3.4},
        {"word": "you", "start": 3.4, "end": 3.8},
    ])

    aligned = align_lyrics_to_audio(
        lyrics, _analysis(audio_path), language_code="en"
    )

    assert [word.word_id for line in aligned.lines for word in line.words] == original_ids
    assert [word.start_seconds for line in aligned.lines for word in line.words] == [
        1.0, 1.3, 3.0, 3.2, 3.4
    ]
    assert [line.text for line in aligned.lines] == ["Hello there", "How are you"]
    assert all(
        word.start_seconds is None
        for line in lyrics.lines for word in line.words
    )
    assert calls["model_args"] == ("en", "cpu")
    assert calls["align_args"]["interpolate_method"] == "ignore"


def test_unaligned_words_remain_untimed(tmp_path, monkeypatch):
    audio_path = tmp_path / "track.wav"
    audio_path.write_bytes(b"fixture")
    lyrics = import_lyrics("Hello there")
    _fake_whisperx(monkeypatch, [
        {"word": "Hello", "start": 1.0, "end": 1.3},
        {"word": "there"},
    ])

    aligned = align_lyrics_to_audio(lyrics, _analysis(audio_path), language_code="en")

    assert aligned.lines[0].words[0].start_seconds == 1.0
    assert aligned.lines[0].words[1].start_seconds is None
    assert aligned.lines[0].words[1].end_seconds is None


def test_word_count_mismatch_rejects_all_alignment(tmp_path, monkeypatch):
    audio_path = tmp_path / "track.wav"
    audio_path.write_bytes(b"fixture")
    lyrics = import_lyrics("Hello there")
    _fake_whisperx(monkeypatch, [
        {"word": "Hello", "start": 1.0, "end": 1.3},
    ])

    with pytest.raises(LyricAlignmentError, match="different number of words"):
        align_lyrics_to_audio(lyrics, _analysis(audio_path), language_code="en")


def test_word_sequence_mismatch_rejects_alignment(tmp_path, monkeypatch):
    audio_path = tmp_path / "track.wav"
    audio_path.write_bytes(b"fixture")
    lyrics = import_lyrics("Hello there")
    _fake_whisperx(monkeypatch, [
        {"word": "Hello", "start": 1.0, "end": 1.3},
        {"word": "world", "start": 1.3, "end": 1.8},
    ])

    with pytest.raises(LyricAlignmentError, match="word sequence differs"):
        align_lyrics_to_audio(lyrics, _analysis(audio_path), language_code="en")


def test_out_of_range_timestamp_is_rejected(tmp_path, monkeypatch):
    audio_path = tmp_path / "track.wav"
    audio_path.write_bytes(b"fixture")
    lyrics = import_lyrics("Hello")
    _fake_whisperx(monkeypatch, [
        {"word": "Hello", "start": 10.1, "end": 10.5},
    ])

    with pytest.raises(LyricAlignmentError, match="outside the audio duration"):
        align_lyrics_to_audio(lyrics, _analysis(audio_path), language_code="en")


def test_missing_optional_dependency_is_actionable(tmp_path, monkeypatch):
    audio_path = tmp_path / "track.wav"
    audio_path.write_bytes(b"fixture")
    lyrics = import_lyrics("Hello")

    def missing_dependency():
        raise LyricAlignmentDependencyError("install optional extra")

    monkeypatch.setattr(
        "aesthetic_studio.text.alignment._load_whisperx",
        missing_dependency,
    )

    with pytest.raises(LyricAlignmentDependencyError, match="optional"):
        align_lyrics_to_audio(lyrics, _analysis(audio_path), language_code="en")


def test_missing_audio_file_is_rejected_before_loading_model(monkeypatch):
    lyrics = import_lyrics("Hello")
    analysis = _analysis("missing-track.wav")

    with pytest.raises(LyricAlignmentError, match="does not exist"):
        align_lyrics_to_audio(lyrics, analysis, language_code="en")
