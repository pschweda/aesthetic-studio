"""Validated, JSON-serializable timeline domain models."""

from __future__ import annotations

import json
import math
import os
import tempfile
import uuid
from dataclasses import asdict, dataclass, field
from enum import StrEnum
from pathlib import Path
from typing import Any

from aesthetic_studio.text.lyrics import LyricDocument, LyricImportError

TIMELINE_SCHEMA_VERSION = 2


class TimelineValidationError(ValueError):
    """Raised when a timeline contains invalid or inconsistent data."""


class TimelineFileError(RuntimeError):
    """Raised when a timeline project file cannot be read or written."""


class TimelineItemKind(StrEnum):
    """Visual source types that can be placed on a timeline."""

    IMAGE = "image"
    VIDEO = "video"


def _validate_non_empty_string(value: str, field_name: str) -> None:
    if not isinstance(value, str) or not value.strip():
        raise TimelineValidationError(f"{field_name} must be a non-empty string.")


def _validate_number(
    value: float,
    field_name: str,
    *,
    minimum: float | None = None,
    maximum: float | None = None,
    strict_minimum: bool = False,
) -> None:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise TimelineValidationError(f"{field_name} must be a number.")
    if not math.isfinite(value):
        raise TimelineValidationError(f"{field_name} must be finite.")
    if minimum is not None and (value <= minimum if strict_minimum else value < minimum):
        operator = "greater than" if strict_minimum else "at least"
        raise TimelineValidationError(f"{field_name} must be {operator} {minimum}.")
    if maximum is not None and value > maximum:
        raise TimelineValidationError(f"{field_name} must be at most {maximum}.")


@dataclass(slots=True)
class TimelineItem:
    """One visual source placed at a position on the output timeline.

    The source is referenced, never copied or modified. Video items use
    source_in_seconds to identify the extraction point within the source file.
    """

    source_path: str
    kind: TimelineItemKind
    start_seconds: float
    duration_seconds: float
    asset_id: str | None = None
    source_in_seconds: float = 0.0
    item_id: str = field(default_factory=lambda: str(uuid.uuid4()))
    locked: bool = False
    fit_mode: str = "cover"
    fade_in_seconds: float = 0.0
    fade_out_seconds: float = 0.0
    image_motion: str = "static"

    def __post_init__(self) -> None:
        _validate_non_empty_string(self.source_path, "source_path")
        _validate_non_empty_string(self.item_id, "item_id")
        if self.asset_id is not None:
            _validate_non_empty_string(self.asset_id, "asset_id")
        try:
            self.kind = TimelineItemKind(self.kind)
        except (TypeError, ValueError) as exc:
            raise TimelineValidationError(
                f"Unsupported timeline item kind: {self.kind!r}."
            ) from exc
        _validate_number(self.start_seconds, "start_seconds", minimum=0)
        _validate_number(
            self.duration_seconds, "duration_seconds", minimum=0, strict_minimum=True
        )
        _validate_number(self.source_in_seconds, "source_in_seconds", minimum=0)
        if (
            not isinstance(self.fit_mode, str)
            or self.fit_mode not in {"cover", "contain", "stretch"}
        ):
            raise TimelineValidationError("fit_mode must be cover, contain or stretch.")
        if not isinstance(self.image_motion, str) or self.image_motion not in {
            "static", "zoom-in", "zoom-out",
            "pan-left", "pan-right", "pan-up", "pan-down",
        }:
            raise TimelineValidationError(
                "image_motion must be static, zoom-in, zoom-out, "
                "pan-left, pan-right, pan-up or pan-down."
            )
        if self.kind is TimelineItemKind.VIDEO and self.image_motion != "static":
            raise TimelineValidationError("image_motion can only be used with image items.")
        if self.kind is TimelineItemKind.IMAGE and self.source_in_seconds != 0:
            raise TimelineValidationError("Image timeline items cannot have a source in-point.")
        _validate_number(self.fade_in_seconds, "fade_in_seconds", minimum=0)
        _validate_number(self.fade_out_seconds, "fade_out_seconds", minimum=0)
        if self.fade_in_seconds + self.fade_out_seconds > self.duration_seconds:
            raise TimelineValidationError("Visual fades cannot exceed the item duration.")
        if not isinstance(self.locked, bool):
            raise TimelineValidationError("locked must be a boolean.")

    @property
    def end_seconds(self) -> float:
        """Return the exclusive end position on the output timeline."""
        return self.start_seconds + self.duration_seconds


@dataclass(slots=True)
class AudioTrack:
    """A soundtrack segment placed on the project timeline."""

    source_path: str
    start_seconds: float
    duration_seconds: float
    source_in_seconds: float = 0.0
    track_id: str = field(default_factory=lambda: str(uuid.uuid4()))
    volume: float = 1.0
    fade_in_seconds: float = 0.0
    fade_out_seconds: float = 0.0

    def __post_init__(self) -> None:
        _validate_non_empty_string(self.source_path, "source_path")
        _validate_non_empty_string(self.track_id, "track_id")
        _validate_number(self.start_seconds, "start_seconds", minimum=0)
        _validate_number(self.duration_seconds, "duration_seconds", minimum=0, strict_minimum=True)
        _validate_number(self.source_in_seconds, "source_in_seconds", minimum=0)
        _validate_number(self.volume, "volume", minimum=0, maximum=1)
        _validate_number(self.fade_in_seconds, "fade_in_seconds", minimum=0)
        _validate_number(self.fade_out_seconds, "fade_out_seconds", minimum=0)
        if self.fade_in_seconds + self.fade_out_seconds > self.duration_seconds:
            raise TimelineValidationError("Audio fades cannot exceed the track duration.")

    @property
    def end_seconds(self) -> float:
        """Return the exclusive end position on the output timeline."""
        return self.start_seconds + self.duration_seconds


@dataclass(slots=True)
class TextOverlay:
    """A timed text layer using normalized output-frame coordinates."""

    text: str
    start_seconds: float
    duration_seconds: float
    x: float = 0.5
    y: float = 0.5
    font_family: str | None = None
    font_size: int = 200
    color: str = "#FFFFFF"
    opacity: float = 1.0
    alignment: str = "center"
    overlay_id: str = field(default_factory=lambda: str(uuid.uuid4()))
    outline_width: int = 0
    outline_color: str = "#000000"
    shadow_x: int = 0
    shadow_y: int = 0
    shadow_color: str = "#000000"
    box_enabled: bool = False
    box_color: str = "#000000"
    box_opacity: float = 0.65
    box_padding: int = 12
    background_enabled: bool = False
    background_color: str = "#000000"
    background_opacity: float = 1.0
    fade_in_seconds: float = 0.0
    fade_out_seconds: float = 0.0
    animation_in: str = "none"
    animation_out: str = "none"
    animation_in_seconds: float = 0.5
    animation_out_seconds: float = 0.5
    animation_distance: int = 120
    animation_strength: float = 1.0
    # New presentation fields are appended to preserve positional constructor compatibility.
    dynamic_font_size: bool = False
    margin_left: float = 0.05
    margin_right: float = 0.05
    margin_top: float = 0.05
    margin_bottom: float = 0.05
    vertical_alignment: str = "offset"

    def __post_init__(self) -> None:
        if not isinstance(self.text, str):
            raise TimelineValidationError("text must be a string.")
        _validate_non_empty_string(self.overlay_id, "overlay_id")
        _validate_number(self.start_seconds, "start_seconds", minimum=0)
        _validate_number(self.duration_seconds, "duration_seconds", minimum=0, strict_minimum=True)
        _validate_number(self.x, "x", minimum=0, maximum=1)
        _validate_number(self.y, "y", minimum=0, maximum=1)
        if (
            isinstance(self.font_size, bool)
            or not isinstance(self.font_size, int)
            or self.font_size <= 0
        ):
            raise TimelineValidationError("font_size must be a positive integer.")
        if not isinstance(self.dynamic_font_size, bool):
            raise TimelineValidationError("dynamic_font_size must be a boolean.")
        if not isinstance(self.vertical_alignment, str) or self.vertical_alignment not in {
            "offset", "top", "middle", "bottom"
        }:
            raise TimelineValidationError(
                "vertical_alignment must be offset, top, middle or bottom."
            )
        for field_name in ("margin_left", "margin_right", "margin_top", "margin_bottom"):
            _validate_number(getattr(self, field_name), field_name, minimum=0, maximum=0.45)
        if self.margin_left + self.margin_right >= 0.95:
            raise TimelineValidationError("Left and right text margins must leave usable width.")
        if self.margin_top + self.margin_bottom >= 0.95:
            raise TimelineValidationError("Top and bottom text margins must leave usable height.")
        _validate_non_empty_string(self.color, "color")
        _validate_number(self.opacity, "opacity", minimum=0, maximum=1)
        if self.font_family is not None:
            _validate_non_empty_string(self.font_family, "font_family")
        if not isinstance(self.alignment, str) or self.alignment not in {
            "left", "center", "right", "justify"
        }:
            raise TimelineValidationError(
                "alignment must be 'left', 'center', 'right' or 'justify'."
            )
        for field_name, value, maximum in (
            ("outline_width", self.outline_width, 20),
            ("shadow_x", self.shadow_x, 50),
            ("shadow_y", self.shadow_y, 50),
            ("box_padding", self.box_padding, 100),
        ):
            if (
                isinstance(value, bool)
                or not isinstance(value, int)
                or not 0 <= value <= maximum
            ):
                raise TimelineValidationError(
                    f"{field_name} must be an integer between 0 and {maximum}."
                )
        for field_name, value in (
            ("outline_color", self.outline_color),
            ("shadow_color", self.shadow_color),
            ("box_color", self.box_color),
            ("background_color", self.background_color),
        ):
            if not isinstance(value, str) or not value.strip():
                raise TimelineValidationError(f"{field_name} must be a non-empty string.")
        if not isinstance(self.box_enabled, bool):
            raise TimelineValidationError("box_enabled must be a boolean.")
        if not isinstance(self.background_enabled, bool):
            raise TimelineValidationError("background_enabled must be a boolean.")
        _validate_number(self.box_opacity, "box_opacity", minimum=0, maximum=1)
        _validate_number(self.background_opacity, "background_opacity", minimum=0, maximum=1)
        _validate_number(self.fade_in_seconds, "fade_in_seconds", minimum=0)
        _validate_number(self.fade_out_seconds, "fade_out_seconds", minimum=0)
        if self.fade_in_seconds + self.fade_out_seconds > self.duration_seconds:
            raise TimelineValidationError(
                "Text fade-in and fade-out durations cannot exceed the overlay duration."
            )
        animation_modes = {
            "none", "slide-left", "slide-right", "slide-up", "slide-down", "scale", "typewriter",
            "pop", "slam", "bounce", "drift-up", "drift-down", "focus"
        }
        for field_name, value in (
            ("animation_in", self.animation_in),
            ("animation_out", self.animation_out),
        ):
            if not isinstance(value, str) or value not in animation_modes:
                raise TimelineValidationError(
                    f"{field_name} has an unsupported animation mode."
                )
        _validate_number(self.animation_strength, "animation_strength", minimum=0.1, maximum=2.0)
        _validate_number(
            self.animation_in_seconds,
            "animation_in_seconds",
            minimum=0,
            strict_minimum=True,
        )
        _validate_number(
            self.animation_out_seconds,
            "animation_out_seconds",
            minimum=0,
            strict_minimum=True,
        )
        if (
            (self.animation_in != "none" and self.animation_in_seconds > self.duration_seconds)
            or (self.animation_out != "none" and self.animation_out_seconds > self.duration_seconds)
        ):
            raise TimelineValidationError(
                "Enabled text animation durations cannot exceed the overlay duration."
            )
        if (
            isinstance(self.animation_distance, bool)
            or not isinstance(self.animation_distance, int)
            or not 1 <= self.animation_distance <= 1000
        ):
            raise TimelineValidationError(
                "animation_distance must be an integer between 1 and 1000."
            )
        if self.animation_in == "typewriter" and len(self.text) > 200:
            raise TimelineValidationError(
                "Typewriter animation is limited to 200 characters per text layer."
            )

    def resolved_font_size(self, frame_width: int, frame_height: int) -> int:
        """Return the configured size or a conservative fit within safe margins."""
        if not self.dynamic_font_size:
            return self.font_size
        box_padding = self.box_padding if self.box_enabled else 0
        content_width = max(
            1.0,
            frame_width * (1 - self.margin_left - self.margin_right) - 2 * box_padding,
        )
        content_height = max(
            1.0,
            frame_height * (1 - self.margin_top - self.margin_bottom) - 2 * box_padding,
        )
        lines = self.text.splitlines() or [""]
        longest_line = max((len(line) for line in lines), default=1)
        width_fit = content_width / max(1.0, longest_line * 0.62)
        height_fit = content_height / max(1.0, len(lines) * 1.2)
        return max(1, min(self.font_size, math.floor(min(width_fit, height_fit))))

    @property
    def end_seconds(self) -> float:
        """Return the exclusive end position on the output timeline."""
        return self.start_seconds + self.duration_seconds


@dataclass(slots=True)
class TextEffectLayer:
    """One ordered effect applied to the glyph shapes of every text overlay."""

    effect: str
    intensity: float = 0.35
    enabled: bool = True
    layer_id: str = field(default_factory=lambda: str(uuid.uuid4()))
    radius: float = 12.0

    def __post_init__(self) -> None:
        _validate_non_empty_string(self.layer_id, "layer_id")
        if self.effect not in {
            "soft-blur", "drop-shadow", "invert-colors", "invert-brightness", "wobble"
        }:
            raise TimelineValidationError("Unsupported text effect layer type.")
        _validate_number(self.intensity, "text effect intensity", minimum=0.0, maximum=1.0)
        _validate_number(self.radius, "text effect radius", minimum=0.0, maximum=80.0)
        if not isinstance(self.enabled, bool):
            raise TimelineValidationError("text effect enabled must be a boolean.")


@dataclass(slots=True)
class VisualEffectLayer:
    """One ordered, reusable visual treatment targeting footage or the full composition."""

    effect: str
    scope: str = "composition"
    intensity: float = 0.35
    enabled: bool = True
    seed: int = 0
    layer_id: str = field(default_factory=lambda: str(uuid.uuid4()))

    def __post_init__(self) -> None:
        _validate_non_empty_string(self.layer_id, "layer_id")
        if self.effect not in {
            "grain", "vignette", "scanlines", "chromatic-aberration",
            "lens-flare", "glitch",
        }:
            raise TimelineValidationError("Unsupported visual effect layer type.")
        if self.scope not in {"footage", "composition"}:
            raise TimelineValidationError("Visual effect scope must be footage or composition.")
        _validate_number(self.intensity, "effect intensity", minimum=0.0, maximum=1.0)
        if not isinstance(self.enabled, bool):
            raise TimelineValidationError("effect enabled must be a boolean.")
        if (
            isinstance(self.seed, bool)
            or not isinstance(self.seed, int)
            or not 0 <= self.seed <= 2147483647
        ):
            raise TimelineValidationError(
                "effect seed must be an integer between 0 and 2147483647."
            )


@dataclass(slots=True)
class Timeline:
    """A complete, versioned description of a visual music-video timeline."""

    name: str = "Untitled project"
    width: int = 1920
    height: int = 1080
    frame_rate: float = 30.0
    items: list[TimelineItem] = field(default_factory=list)
    audio_tracks: list[AudioTrack] = field(default_factory=list)
    text_overlays: list[TextOverlay] = field(default_factory=list)
    project_id: str = field(default_factory=lambda: str(uuid.uuid4()))
    schema_version: int = TIMELINE_SCHEMA_VERSION
    lyrics: LyricDocument | None = None
    transition_duration_seconds: float = 0.0
    color_brightness: float = 0.0
    color_contrast: float = 1.0
    color_saturation: float = 1.0
    color_gamma: float = 1.0
    blur_sigma: float = 0.0
    grain_strength: float = 0.0
    audio_reactive_motion: bool = False
    audio_reactive_color: bool = False
    audio_reactive_strength: float = 1.0
    audio_reactive_sensitivity: float = 1.0
    audio_reactive_sync_mode: str = "energy"
    audio_reactive_brightness: float = 0.08
    audio_reactive_saturation: float = 0.20
    visual_effect_layers: list[VisualEffectLayer] = field(default_factory=list)
    text_effect_layers: list[TextEffectLayer] = field(default_factory=list)
    hook_text_effect_layers: list[TextEffectLayer] = field(default_factory=list)

    def __post_init__(self) -> None:
        _validate_non_empty_string(self.name, "name")
        _validate_non_empty_string(self.project_id, "project_id")
        for field_name, value in (("width", self.width), ("height", self.height)):
            if isinstance(value, bool) or not isinstance(value, int) or value <= 0:
                raise TimelineValidationError(f"{field_name} must be a positive integer.")
        _validate_number(self.frame_rate, "frame_rate", minimum=0, strict_minimum=True)
        _validate_number(
            self.transition_duration_seconds,
            "transition_duration_seconds",
            minimum=0,
        )
        for field_name, value, minimum, maximum in (
            ("color_brightness", self.color_brightness, -1.0, 1.0),
            ("color_contrast", self.color_contrast, 0.0, 2.0),
            ("color_saturation", self.color_saturation, 0.0, 3.0),
            ("color_gamma", self.color_gamma, 0.1, 10.0),
            ("blur_sigma", self.blur_sigma, 0.0, 10.0),
            ("grain_strength", self.grain_strength, 0.0, 100.0),
        ):
            _validate_number(
                value, field_name, minimum=minimum, maximum=maximum
            )
        if not isinstance(self.audio_reactive_motion, bool):
            raise TimelineValidationError("audio_reactive_motion must be a boolean.")
        if not isinstance(self.audio_reactive_color, bool):
            raise TimelineValidationError("audio_reactive_color must be a boolean.")
        for field_name, value, minimum, maximum in (
            ("audio_reactive_strength", self.audio_reactive_strength, 0.0, 2.0),
            ("audio_reactive_sensitivity", self.audio_reactive_sensitivity, 0.25, 3.0),
            ("audio_reactive_brightness", self.audio_reactive_brightness, 0.0, 0.2),
            ("audio_reactive_saturation", self.audio_reactive_saturation, 0.0, 1.0),
        ):
            _validate_number(value, field_name, minimum=minimum, maximum=maximum)
        if (
            not isinstance(self.audio_reactive_sync_mode, str)
            or self.audio_reactive_sync_mode not in {"energy", "combined", "events"}
        ):
            raise TimelineValidationError(
                "audio_reactive_sync_mode must be energy, combined or events."
            )
        if (
            isinstance(self.schema_version, bool)
            or not isinstance(self.schema_version, int)
            or self.schema_version != TIMELINE_SCHEMA_VERSION
        ):
            raise TimelineValidationError(
                f"Unsupported timeline schema version: {self.schema_version!r}."
            )
        if not isinstance(self.items, list) or not all(
            isinstance(item, TimelineItem) for item in self.items
        ):
            raise TimelineValidationError("items must be a list of TimelineItem instances.")
        if not isinstance(self.audio_tracks, list) or not all(
            isinstance(track, AudioTrack) for track in self.audio_tracks
        ):
            raise TimelineValidationError("audio_tracks must be a list of AudioTrack instances.")
        if not isinstance(self.text_overlays, list) or not all(
            isinstance(overlay, TextOverlay) for overlay in self.text_overlays
        ):
            raise TimelineValidationError("text_overlays must be a list of TextOverlay instances.")
        if not isinstance(self.visual_effect_layers, list) or not all(
            isinstance(layer, VisualEffectLayer) for layer in self.visual_effect_layers
        ):
            raise TimelineValidationError(
                "visual_effect_layers must be a list of VisualEffectLayer instances."
            )
        effect_ids = [layer.layer_id for layer in self.visual_effect_layers]
        if len(effect_ids) != len(set(effect_ids)):
            raise TimelineValidationError("Visual effect layer IDs must be unique.")
        if not isinstance(self.text_effect_layers, list) or not all(
            isinstance(layer, TextEffectLayer) for layer in self.text_effect_layers
        ):
            raise TimelineValidationError(
                "text_effect_layers must be a list of TextEffectLayer instances."
            )
        text_effect_ids = [layer.layer_id for layer in self.text_effect_layers]
        if len(text_effect_ids) != len(set(text_effect_ids)):
            raise TimelineValidationError("Text effect layer IDs must be unique.")
        if not isinstance(self.hook_text_effect_layers, list) or not all(
            isinstance(layer, TextEffectLayer) for layer in self.hook_text_effect_layers
        ):
            raise TimelineValidationError("Invalid hook text effect layer list.")
        hook_ids = [layer.layer_id for layer in self.hook_text_effect_layers]
        if len(hook_ids) != len(set(hook_ids)):
            raise TimelineValidationError("Hook text effect layer IDs must be unique.")
        if self.lyrics is not None and not isinstance(self.lyrics, LyricDocument):
            raise TimelineValidationError("lyrics must be a LyricDocument instance or None.")
        identifiers = [item.item_id for item in self.items]
        identifiers.extend(track.track_id for track in self.audio_tracks)
        identifiers.extend(overlay.overlay_id for overlay in self.text_overlays)
        if len(identifiers) != len(set(identifiers)):
            raise TimelineValidationError("Timeline element IDs must be unique.")

    @property
    def duration_seconds(self) -> float:
        """Return the latest end time across visual and audio timeline elements."""
        end_times = [item.end_seconds for item in self.items]
        end_times.extend(track.end_seconds for track in self.audio_tracks)
        end_times.extend(overlay.end_seconds for overlay in self.text_overlays)
        return max(end_times, default=0.0)

    def to_dict(self) -> dict[str, Any]:
        """Return a JSON-compatible representation, including its schema version."""
        return {
            "schema_version": self.schema_version,
            "project_id": self.project_id,
            "name": self.name,
            "settings": {
                "width": self.width,
                "height": self.height,
                "frame_rate": self.frame_rate,
                "transition_duration_seconds": self.transition_duration_seconds,
                "color_brightness": self.color_brightness,
                "color_contrast": self.color_contrast,
                "color_saturation": self.color_saturation,
                "color_gamma": self.color_gamma,
                "blur_sigma": self.blur_sigma,
                "grain_strength": self.grain_strength,
                "audio_reactive_motion": self.audio_reactive_motion,
                "audio_reactive_color": self.audio_reactive_color,
                "audio_reactive_strength": self.audio_reactive_strength,
                "audio_reactive_sensitivity": self.audio_reactive_sensitivity,
                "audio_reactive_sync_mode": self.audio_reactive_sync_mode,
                "audio_reactive_brightness": self.audio_reactive_brightness,
                "audio_reactive_saturation": self.audio_reactive_saturation,
            },
            "items": [asdict(item) | {"kind": item.kind.value} for item in self.items],
            "audio_tracks": [asdict(track) for track in self.audio_tracks],
            "text_overlays": [asdict(overlay) for overlay in self.text_overlays],
            "visual_effect_layers": [asdict(layer) for layer in self.visual_effect_layers],
            "text_effect_layers": [asdict(layer) for layer in self.text_effect_layers],
            "hook_text_effect_layers": [asdict(layer) for layer in self.hook_text_effect_layers],
            "lyrics": self.lyrics.to_dict() if self.lyrics is not None else None,
        }

    def save(self, path: str | Path) -> None:
        """Atomically save the project as a UTF-8 JSON file."""
        destination = Path(path).expanduser().resolve()
        temporary_path: str | None = None
        try:
            destination.parent.mkdir(parents=True, exist_ok=True)
            with tempfile.NamedTemporaryFile(
                mode="w",
                encoding="utf-8",
                newline="\n",
                dir=destination.parent,
                prefix=f".{destination.name}.",
                suffix=".tmp",
                delete=False,
            ) as temporary_file:
                temporary_path = temporary_file.name
                json.dump(self.to_dict(), temporary_file, indent=2, ensure_ascii=False)
                temporary_file.write("\n")
                temporary_file.flush()
                os.fsync(temporary_file.fileno())
            os.replace(temporary_path, destination)
        except (OSError, TypeError, ValueError) as exc:
            if temporary_path is not None:
                try:
                    Path(temporary_path).unlink(missing_ok=True)
                except OSError:
                    pass
            raise TimelineFileError(f"Could not save timeline to {destination}: {exc}") from exc

    @classmethod
    def load(cls, path: str | Path) -> Timeline:
        """Load and validate a timeline project from a UTF-8 JSON file."""
        source = Path(path).expanduser()
        try:
            payload = json.loads(source.read_text(encoding="utf-8"))
        except (OSError, UnicodeError, json.JSONDecodeError) as exc:
            raise TimelineFileError(f"Could not load timeline from {source}: {exc}") from exc
        return cls.from_dict(payload)

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> Timeline:
        """Restore and validate a timeline from its JSON-compatible representation."""
        if not isinstance(data, dict):
            raise TimelineValidationError("Timeline data must be a JSON object.")
        version = data.get("schema_version")
        if (
            isinstance(version, bool)
            or not isinstance(version, int)
            or version not in {1, TIMELINE_SCHEMA_VERSION}
        ):
            raise TimelineValidationError(f"Unsupported timeline schema version: {version!r}.")
        settings = data.get("settings", {})
        if not isinstance(settings, dict):
            raise TimelineValidationError("Timeline settings must be a JSON object.")
        try:
            items = [
                TimelineItem(**(dict(item) | {"kind": TimelineItemKind(item["kind"])}))
                for item in data.get("items", [])
            ]
            audio_tracks = [AudioTrack(**dict(track)) for track in data.get("audio_tracks", [])]
            text_overlays = [
                TextOverlay(**dict(overlay)) for overlay in data.get("text_overlays", [])
            ]
            visual_effect_layers = [
                VisualEffectLayer(**dict(layer))
                for layer in data.get("visual_effect_layers", [])
            ]
            text_effect_layers = [
                TextEffectLayer(**dict(layer))
                for layer in data.get("text_effect_layers", [])
            ]
            return cls(
                project_id=data["project_id"],
                name=data.get("name", "Untitled project"),
                schema_version=TIMELINE_SCHEMA_VERSION,
                width=settings.get("width", 1920),
                height=settings.get("height", 1080),
                frame_rate=settings.get("frame_rate", 30.0),
                transition_duration_seconds=settings.get("transition_duration_seconds", 0.0),
                color_brightness=settings.get("color_brightness", 0.0),
                color_contrast=settings.get("color_contrast", 1.0),
                color_saturation=settings.get("color_saturation", 1.0),
                color_gamma=settings.get("color_gamma", 1.0),
                blur_sigma=settings.get("blur_sigma", 0.0),
                grain_strength=settings.get("grain_strength", 0.0),
                audio_reactive_motion=settings.get("audio_reactive_motion", False),
                audio_reactive_color=settings.get("audio_reactive_color", False),
                audio_reactive_strength=settings.get("audio_reactive_strength", 1.0),
                audio_reactive_sensitivity=settings.get("audio_reactive_sensitivity", 1.0),
                audio_reactive_sync_mode=settings.get("audio_reactive_sync_mode", "energy"),
                audio_reactive_brightness=settings.get("audio_reactive_brightness", 0.08),
                audio_reactive_saturation=settings.get("audio_reactive_saturation", 0.20),
                items=items,
                audio_tracks=audio_tracks,
                text_overlays=text_overlays,
                visual_effect_layers=visual_effect_layers,
                text_effect_layers=text_effect_layers,
                hook_text_effect_layers=[
                    TextEffectLayer(**dict(layer))
                    for layer in data.get("hook_text_effect_layers", [])
                ],
                lyrics=(
                    LyricDocument.from_dict(data["lyrics"])
                    if data.get("lyrics") is not None
                    else None
                ),
            )
        except TimelineValidationError:
            raise
        except LyricImportError as exc:
            raise TimelineValidationError(f"Invalid lyric document data: {exc}") from exc
        except (KeyError, TypeError, ValueError) as exc:
            raise TimelineValidationError(f"Invalid timeline data: {exc}") from exc

