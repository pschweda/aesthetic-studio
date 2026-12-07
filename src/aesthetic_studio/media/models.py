"""Normalized domain models for imported media assets."""

from __future__ import annotations

import math
from dataclasses import asdict, dataclass, field
from enum import StrEnum
from pathlib import Path
from typing import Any


VISUAL_DESCRIPTOR_VERSION = 1
DEFAULT_ASSET_CATEGORY = "Uncategorized"


class MediaKind(StrEnum):
    """Supported media categories understood by the ingestion layer."""

    IMAGE = "image"
    VIDEO = "video"
    AUDIO = "audio"


@dataclass(slots=True)
class MediaAsset:
    """Metadata record for one source file.

    Paths always point to the original source. The ingestion layer never modifies
    imported files; derived thumbnails and proxies are stored separately.
    """

    asset_id: str
    path: str
    kind: MediaKind
    file_size_bytes: int
    duration_seconds: float | None = None
    width: int | None = None
    height: int | None = None
    frame_rate: float | None = None
    video_codec: str | None = None
    audio_codec: str | None = None
    audio_sample_rate: int | None = None
    audio_channels: int | None = None
    format_name: str | None = None
    image_mode: str | None = None
    has_audio: bool = False
    tags: list[str] = field(default_factory=list)
    category: str = DEFAULT_ASSET_CATEGORY
    enabled: bool = True
    selection_weight: float = 1.0
    visual_analysis_version: int | None = None
    visual_brightness: float | None = None
    visual_dominant_colors: list[str] = field(default_factory=list)
    visual_color_distribution: list[float] = field(default_factory=list)

    def __post_init__(self) -> None:
        """Validate the asset category and relative generation selection weight."""
        if not isinstance(self.category, str) or not self.category.strip():
            raise ValueError("category must be a non-empty string.")
        self.category = self.category.strip()
        weight = self.selection_weight
        if (
            isinstance(weight, bool)
            or not isinstance(weight, (int, float))
            or not math.isfinite(weight)
            or weight <= 0
        ):
            raise ValueError("selection_weight must be finite and greater than zero.")

    @property
    def filename(self) -> str:
        """Return the source file name."""
        return Path(self.path).name

    @property
    def aspect_ratio(self) -> float | None:
        """Return width divided by height when visual dimensions are available."""
        if self.width is None or self.height in (None, 0):
            return None
        return self.width / self.height

    def to_dict(self) -> dict[str, Any]:
        """Return a JSON-compatible representation."""
        result = asdict(self)
        result["kind"] = self.kind.value
        return result

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> MediaAsset:
        """Restore an asset from its JSON-compatible representation."""
        values = dict(data)
        values.setdefault("selection_weight", 1.0)
        values.setdefault("category", DEFAULT_ASSET_CATEGORY)
        values["kind"] = MediaKind(values["kind"])
        return cls(**values)
