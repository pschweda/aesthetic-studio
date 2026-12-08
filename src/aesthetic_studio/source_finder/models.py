"""Typed records used by the standalone asset source finder."""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import StrEnum


class MediaType(StrEnum):
    IMAGE = "image"
    VIDEO = "video"
    GIF = "gif"
    UNKNOWN = "unknown"


@dataclass(slots=True)
class AssetCandidate:
    """One possible source for the media referenced by a Pinterest pin."""

    url: str
    page_url: str | None = None
    title: str = ""
    source: str = ""
    media_type: MediaType = MediaType.UNKNOWN
    width: int | None = None
    height: int | None = None
    file_size_bytes: int | None = None
    duration_seconds: float | None = None
    is_original: bool = False
    is_exact_match: bool = False
    notes: list[str] = field(default_factory=list)
    score: float = 0.0

    @property
    def pixels(self) -> int:
        return (self.width or 0) * (self.height or 0)


@dataclass(slots=True)
class ResolutionResult:
    """Resolution outcome for one supplied URL, including actionable diagnostics."""

    input_url: str
    pin_id: str | None = None
    title: str = ""
    description: str = ""
    source_url: str | None = None
    media_type: MediaType = MediaType.UNKNOWN
    candidates: list[AssetCandidate] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)

    def sort_candidates(self) -> None:
        self.candidates.sort(key=lambda item: (item.score, item.pixels), reverse=True)
