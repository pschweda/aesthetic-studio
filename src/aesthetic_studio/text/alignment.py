"""Optional forced alignment of supplied lyrics with WhisperX."""

from __future__ import annotations

import importlib
import math
import re
from dataclasses import replace
from pathlib import Path
from typing import Any

from aesthetic_studio.audio.analysis import AudioAnalysis
from aesthetic_studio.text.lyrics import LyricDocument, LyricLine, LyricWord


class LyricAlignmentDependencyError(RuntimeError):
    """Raised when the optional WhisperX dependency is unavailable."""


class LyricAlignmentError(RuntimeError):
    """Raised when supplied lyrics cannot be aligned safely."""


def _load_whisperx() -> Any:
    try:
        return importlib.import_module("whisperx")
    except ImportError as exc:
        raise LyricAlignmentDependencyError(
            "Word-level lyric alignment requires the optional WhisperX dependency. "
            'Install it with: python -m pip install -e ".[lyric-alignment]"'
        ) from exc


def _normalized_token(value: str) -> str:
    return "".join(character.casefold() for character in value if character.isalnum())


def _flatten_aligned_words(result: Any) -> list[dict[str, Any]]:
    if not isinstance(result, dict) or not isinstance(result.get("segments"), list):
        raise LyricAlignmentError("The aligner returned an invalid result structure.")
    words: list[dict[str, Any]] = []
    for segment in result["segments"]:
        if not isinstance(segment, dict):
            raise LyricAlignmentError("The aligner returned an invalid segment.")
        segment_words = segment.get("words", [])
        if not isinstance(segment_words, list):
            raise LyricAlignmentError("The aligner returned invalid word data.")
        for word in segment_words:
            if not isinstance(word, dict) or not isinstance(word.get("word"), str):
                raise LyricAlignmentError("The aligner returned an invalid word entry.")
            words.append(word)
    return words


def _aligned_time(value: Any, field_name: str, duration: float) -> float | None:
    if value is None:
        return None
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise LyricAlignmentError(f"The aligner returned an invalid {field_name} timestamp.")
    timestamp = float(value)
    if not math.isfinite(timestamp) or timestamp < 0 or timestamp > duration:
        raise LyricAlignmentError(
            f"The aligner returned a {field_name} timestamp outside the audio duration."
        )
    return timestamp


def align_lyrics_to_audio(
    lyrics: LyricDocument,
    analysis: AudioAnalysis,
    *,
    language_code: str,
    device: str = "cpu",
) -> LyricDocument:
    """Return a copy of lyrics with WhisperX word timestamps where available.

    This performs forced alignment of user-supplied text; it does not transcribe
    vocals or verify that the supplied words were actually sung or spoken.
    Unaligned words remain untimed. Existing line timings and stable IDs are
    preserved. The input lyric document and audio analysis are not mutated.
    """
    if not isinstance(lyrics, LyricDocument):
        raise LyricAlignmentError("lyrics must be a LyricDocument.")
    if not isinstance(analysis, AudioAnalysis):
        raise LyricAlignmentError("analysis must be an AudioAnalysis.")
    if not isinstance(language_code, str) or not language_code.strip():
        raise LyricAlignmentError("language_code must be a non-empty language code.")
    if not isinstance(device, str) or not device.strip():
        raise LyricAlignmentError("device must be a non-empty device name.")

    original_words = [word for line in lyrics.lines for word in line.words]
    if not original_words:
        raise LyricAlignmentError("The lyric document contains no words to align.")

    source = Path(analysis.source_path).expanduser()
    if not source.is_file():
        raise LyricAlignmentError(
            f"Audio file does not exist or is not a file: {source}"
        )

    whisperx = _load_whisperx()
    transcript = " ".join(word.text for word in original_words)

    try:
        audio = whisperx.load_audio(str(source))
        model, metadata = whisperx.load_align_model(
            language_code=language_code.strip(),
            device=device.strip(),
        )
        result = whisperx.align(
            [{"start": 0.0, "end": analysis.duration_seconds, "text": transcript}],
            model,
            metadata,
            audio,
            device.strip(),
            interpolate_method="ignore",
            return_char_alignments=False,
        )
    except LyricAlignmentError:
        raise
    except Exception as exc:
        raise LyricAlignmentError(f"WhisperX could not align the supplied lyrics: {exc}") from exc

    aligned_words = _flatten_aligned_words(result)
    if len(aligned_words) != len(original_words):
        raise LyricAlignmentError(
            "The aligner returned a different number of words than supplied "
            f"({len(aligned_words)} vs. {len(original_words)}). "
            "No timestamps were applied."
        )

    aligned_by_id: dict[str, LyricWord] = {}
    for original, aligned in zip(original_words, aligned_words, strict=True):
        if _normalized_token(original.text) != _normalized_token(aligned["word"]):
            raise LyricAlignmentError(
                "The aligner's word sequence differs from the supplied lyrics "
                f"near {original.text!r}. No timestamps were applied."
            )
        start = _aligned_time(aligned.get("start"), "start", analysis.duration_seconds)
        end = _aligned_time(aligned.get("end"), "end", analysis.duration_seconds)
        if start is not None and end is not None and end <= start:
            raise LyricAlignmentError("The aligner returned a non-positive word interval.")
        aligned_by_id[original.word_id] = replace(
            original,
            start_seconds=start,
            end_seconds=end,
        )

    lines = [
        replace(
            line,
            words=[aligned_by_id[word.word_id] for word in line.words],
        )
        for line in lyrics.lines
    ]
    return replace(lyrics, lines=lines)
