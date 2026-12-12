"""Tests for optional local lyric transcription."""

from __future__ import annotations

import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

from aesthetic_studio.text.transcription import (
    LyricTranscriptionError,
    _load_whisper_model,
    transcribe_audio,
)


def test_transcription_returns_whisper_segments_as_editable_lines(
    tmp_path: Path, monkeypatch
) -> None:
    _load_whisper_model.cache_clear()
    audio = tmp_path / "song.wav"
    audio.touch()
    calls = []

    class Model:
        def transcribe(self, path, **kwargs):
            calls.append((path, kwargs))
            return {
                "segments": [
                    {"text": " first phrase "},
                    {"text": ""},
                    {"text": "second phrase"},
                ]
            }

    monkeypatch.setitem(
        sys.modules,
        "whisper",
        SimpleNamespace(
            load_model=lambda model, device: (
                calls.append((model, device)) or Model()
            )
        ),
    )

    result = transcribe_audio(
        audio, language_code="en", model_size="small", device="cpu"
    )

    assert result == "first phrase\nsecond phrase"
    assert calls[0] == ("small", "cpu")
    assert calls[1][0] == str(audio)
    assert calls[1][1] == {
        "task": "transcribe",
        "language": "en",
        "fp16": False,
        "verbose": False,
    }


@pytest.mark.parametrize("model_size", ["large-v3", "large-v3-turbo"])
def test_transcription_accepts_advanced_whisper_models(
    tmp_path: Path, monkeypatch, model_size: str
) -> None:
    _load_whisper_model.cache_clear()
    audio = tmp_path / "song.wav"
    audio.touch()
    loaded = []

    class Model:
        def transcribe(self, *_args, **_kwargs):
            return {"text": "advanced model transcript"}

    monkeypatch.setitem(
        sys.modules,
        "whisper",
        SimpleNamespace(
            load_model=lambda model, device: (loaded.append((model, device)) or Model())
        ),
    )

    assert transcribe_audio(audio, model_size=model_size) == "advanced model transcript"
    assert loaded == [(model_size, "cpu")]


def test_transcription_reuses_loaded_model_for_multiple_audio_files(
    tmp_path: Path, monkeypatch
) -> None:
    _load_whisper_model.cache_clear()
    first_audio = tmp_path / "first.wav"
    second_audio = tmp_path / "second.wav"
    first_audio.touch()
    second_audio.touch()
    loads = []
    transcriptions = []

    class Model:
        def transcribe(self, path, **_kwargs):
            transcriptions.append(path)
            return {"text": "reusable transcript"}

    monkeypatch.setitem(
        sys.modules,
        "whisper",
        SimpleNamespace(
            load_model=lambda model, device: (
                loads.append((model, device)) or Model()
            )
        ),
    )

    assert transcribe_audio(first_audio) == "reusable transcript"
    assert transcribe_audio(second_audio) == "reusable transcript"

    assert loads == [("base", "cpu")]
    assert transcriptions == [str(first_audio), str(second_audio)]


def test_transcription_uses_text_fallback_when_segments_are_missing(
    tmp_path: Path, monkeypatch
) -> None:
    _load_whisper_model.cache_clear()
    audio = tmp_path / "song.wav"
    audio.touch()

    class Model:
        def transcribe(self, *_args, **_kwargs):
            return {"text": "first line\nsecond line"}

    monkeypatch.setitem(
        sys.modules,
        "whisper",
        SimpleNamespace(load_model=lambda *_args, **_kwargs: Model()),
    )

    assert transcribe_audio(audio) == "first line\nsecond line"


def test_transcription_rejects_missing_audio_and_invalid_model(tmp_path: Path) -> None:
    with pytest.raises(LyricTranscriptionError, match="does not exist"):
        transcribe_audio(tmp_path / "missing.wav")
    audio = tmp_path / "song.wav"
    audio.touch()
    with pytest.raises(LyricTranscriptionError, match="Choose a Whisper model"):
        transcribe_audio(audio, model_size="large")


def test_transcription_reports_optional_dependency_installation(
    tmp_path: Path, monkeypatch
) -> None:
    _load_whisper_model.cache_clear()
    audio = tmp_path / "song.wav"
    audio.touch()
    monkeypatch.setitem(sys.modules, "whisper", None)

    with pytest.raises(LyricTranscriptionError, match="transcription"):
        transcribe_audio(audio)
