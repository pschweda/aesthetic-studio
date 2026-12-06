"""Importable, editable lyric documents with optional word-level timing."""

from __future__ import annotations

import math
import re
import uuid
from dataclasses import asdict, dataclass, field

from aesthetic_studio.audio.analysis import (
    AudioAnalysis,
    SyncEvent,
    SyncEventSource,
    SyncEventType,
)

_TIMESTAMP = re.compile(r"\[(\d{1,2}):(\d{2})(?:[.:](\d{1,3}))?\]")
_METADATA = re.compile(r"^\[(?:ar|al|ti|au|by|re|ve|length|kana|la|id):.*\]$", re.I)


class LyricImportError(ValueError):
    """Raised when lyric text cannot be parsed or validated."""


def _validate_time(value: float | None, field_name: str) -> None:
    if value is not None and (
        isinstance(value, bool) or not isinstance(value, (int, float))
        or not math.isfinite(value) or value < 0
    ):
        raise LyricImportError(f"{field_name} must be a finite non-negative number or None.")


@dataclass(slots=True)
class LyricWord:
    """One lyric token; timing is optional until aligned or manually entered."""

    text: str
    start_seconds: float | None = None
    end_seconds: float | None = None
    word_id: str = field(default_factory=lambda: str(uuid.uuid4()))

    def __post_init__(self) -> None:
        if not isinstance(self.text, str) or not self.text.strip():
            raise LyricImportError("Word text must be non-empty.")
        _validate_time(self.start_seconds, "start_seconds")
        _validate_time(self.end_seconds, "end_seconds")
        if self.start_seconds is not None and self.end_seconds is not None:
            if self.end_seconds <= self.start_seconds:
                raise LyricImportError("Word end must be later than its start.")
        if not isinstance(self.word_id, str) or not self.word_id.strip():
            raise LyricImportError("word_id must be non-empty.")


@dataclass(slots=True)
class LyricLine:
    """A lyric phrase with optional line timing and ordered word tokens."""

    text: str
    words: list[LyricWord] = field(default_factory=list)
    start_seconds: float | None = None
    end_seconds: float | None = None
    line_id: str = field(default_factory=lambda: str(uuid.uuid4()))

    def __post_init__(self) -> None:
        if not isinstance(self.text, str) or not self.text.strip():
            raise LyricImportError("Line text must be non-empty.")
        _validate_time(self.start_seconds, "start_seconds")
        _validate_time(self.end_seconds, "end_seconds")
        if self.start_seconds is not None and self.end_seconds is not None:
            if self.end_seconds <= self.start_seconds:
                raise LyricImportError("Line end must be later than its start.")
        if not isinstance(self.words, list) or not all(
            isinstance(word, LyricWord) for word in self.words
        ):
            raise LyricImportError("words must contain LyricWord instances.")
        if not isinstance(self.line_id, str) or not self.line_id.strip():
            raise LyricImportError("line_id must be non-empty.")


@dataclass(slots=True)
class LyricDocument:
    """Lyrics in source order, independent of any visual timeline."""

    lines: list[LyricLine]
    source_format: str = "plain"
    offset_seconds: float = 0.0
    document_id: str = field(default_factory=lambda: str(uuid.uuid4()))

    def __post_init__(self) -> None:
        if not self.lines or not all(isinstance(line, LyricLine) for line in self.lines):
            raise LyricImportError("A lyric document must contain at least one lyric line.")
        if self.source_format not in {"plain", "lrc"}:
            raise LyricImportError("source_format must be 'plain' or 'lrc'.")
        if (
            isinstance(self.offset_seconds, bool)
            or not isinstance(self.offset_seconds, (int, float))
            or not math.isfinite(self.offset_seconds)
        ):
            raise LyricImportError("offset_seconds must be a finite number.")
        ids = [line.line_id for line in self.lines]
        word_ids = [word.word_id for line in self.lines for word in line.words]
        if len(ids) != len(set(ids)) or len(word_ids) != len(set(word_ids)):
            raise LyricImportError("Lyric line and word IDs must be unique.")

    def to_dict(self) -> dict[str, object]:
        """Return a JSON-compatible representation with stable lyric IDs."""
        return {
            "document_id": self.document_id,
            "source_format": self.source_format,
            "offset_seconds": self.offset_seconds,
            "lines": [
                {
                    "line_id": line.line_id,
                    "text": line.text,
                    "start_seconds": line.start_seconds,
                    "end_seconds": line.end_seconds,
                    "words": [asdict(word) for word in line.words],
                }
                for line in self.lines
            ],
        }

    @classmethod
    def from_dict(cls, data: dict[str, object]) -> LyricDocument:
        """Restore and validate a lyric document from JSON-compatible data."""
        if not isinstance(data, dict):
            raise LyricImportError("Lyric document data must be a JSON object.")
        raw_lines = data.get("lines")
        if not isinstance(raw_lines, list):
            raise LyricImportError("Lyric document lines must be a list.")
        try:
            lines = []
            for raw_line in raw_lines:
                if not isinstance(raw_line, dict):
                    raise LyricImportError("Each lyric line must be a JSON object.")
                raw_words = raw_line.get("words", [])
                if not isinstance(raw_words, list):
                    raise LyricImportError("Lyric line words must be a list.")
                words = []
                for raw_word in raw_words:
                    if not isinstance(raw_word, dict):
                        raise LyricImportError("Each lyric word must be a JSON object.")
                    words.append(LyricWord(**raw_word))
                lines.append(
                    LyricLine(
                        text=raw_line["text"],
                        words=words,
                        start_seconds=raw_line.get("start_seconds"),
                        end_seconds=raw_line.get("end_seconds"),
                        line_id=raw_line.get("line_id", str(uuid.uuid4())),
                    )
                )
            return cls(
                lines=lines,
                source_format=data.get("source_format", "plain"),
                offset_seconds=data.get("offset_seconds", 0.0),
                document_id=data.get("document_id", str(uuid.uuid4())),
            )
        except LyricImportError:
            raise
        except (KeyError, TypeError, ValueError) as exc:
            raise LyricImportError(f"Invalid lyric document data: {exc}") from exc

    def to_sync_events(self) -> list[SyncEvent]:
        """Convert only known timings; never invent word timestamps."""
        events: list[SyncEvent] = []
        for line in self.lines:
            if line.start_seconds is not None:
                events.append(SyncEvent(
                    time_seconds=line.start_seconds,
                    event_type=SyncEventType.LYRIC_PHRASE,
                    source=SyncEventSource.IMPORTED,
                    label=line.text,
                    event_id=f"lyric-line-{line.line_id}",
                ))
            for word in line.words:
                if word.start_seconds is not None:
                    events.append(SyncEvent(
                        time_seconds=word.start_seconds,
                        event_type=SyncEventType.LYRIC_WORD,
                        source=SyncEventSource.IMPORTED,
                        label=word.text,
                        event_id=f"lyric-word-{word.word_id}",
                    ))
        return sorted(events, key=lambda event: (event.time_seconds, event.event_id))

    def add_to_analysis(self, analysis: AudioAnalysis) -> AudioAnalysis:
        """Return a new analysis with imported lyric events, preserving its metadata."""
        return AudioAnalysis(
            source_path=analysis.source_path,
            duration_seconds=analysis.duration_seconds,
            events=[*analysis.events, *self.to_sync_events()],
            tempo_bpm=analysis.tempo_bpm,
            analysis_method=analysis.analysis_method,
        )


def _words(text: str) -> list[LyricWord]:
    return [LyricWord(token) for token in re.findall(r"\S+", text)]


def _lrc_time(match: re.Match[str]) -> float:
    minutes = int(match.group(1))
    seconds = int(match.group(2))
    fraction = (match.group(3) or "0")
    if seconds >= 60:
        raise LyricImportError("LRC seconds field must be below 60.")
    fractional_seconds = float(f"0.{fraction}") if match.group(3) else 0.0
    return minutes * 60 + seconds + fractional_seconds


def import_lyrics(text: str, *, offset_seconds: float = 0.0) -> LyricDocument:
    """Import plain text or LRC; LRC line timestamps do not imply word timing."""
    if not isinstance(text, str) or not text.strip():
        raise LyricImportError("Lyric input must not be empty.")
    if (
        isinstance(offset_seconds, bool)
        or not isinstance(offset_seconds, (int, float))
        or not math.isfinite(offset_seconds)
    ):
        raise LyricImportError("offset_seconds must be a finite number.")
    raw_lines = [line.strip() for line in text.replace("\ufeff", "").splitlines()]
    lrc = any(_TIMESTAMP.search(line) for line in raw_lines)
    lines: list[LyricLine] = []
    for raw in raw_lines:
        if not raw or _METADATA.match(raw):
            continue
        if lrc:
            matches = list(_TIMESTAMP.finditer(raw))
            if not matches:
                continue
            lyric_text = _TIMESTAMP.sub("", raw).strip()
            if not lyric_text:
                continue
            for match in matches:
                start = _lrc_time(match) + offset_seconds
                if start < 0:
                    raise LyricImportError("Offset moves an LRC timestamp below zero.")
                lines.append(LyricLine(
                    text=lyric_text, words=_words(lyric_text), start_seconds=start
                ))
        else:
            lines.append(LyricLine(text=raw, words=_words(raw)))
    if not lines:
        raise LyricImportError("No lyric lines were found in the supplied text.")
    lines.sort(key=lambda line: (
        line.start_seconds is None,
        line.start_seconds if line.start_seconds is not None else 0.0,
    ))
    return LyricDocument(
        lines=lines,
        source_format="lrc" if lrc else "plain",
        offset_seconds=offset_seconds,
    )
