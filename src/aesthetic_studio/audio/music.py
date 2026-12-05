"""Music-file validation and deterministic soundtrack-track construction."""

from __future__ import annotations

import math
import uuid
from pathlib import Path

from aesthetic_studio.media.models import MediaAsset, MediaKind
from aesthetic_studio.media.probe import MediaProbeError, probe_media
from aesthetic_studio.project.models import AudioTrack

_AUDIO_TRACK_NAMESPACE = uuid.UUID("da6a0a9d-cbe0-4b6c-a5c6-bb62e1e2bb14")


class MusicIntegrationError(ValueError):
    """Raised when a soundtrack cannot be used for a timeline."""


def load_music_asset(path: str | Path) -> MediaAsset:
    """Probe a source file and ensure it is a usable audio asset."""
    try:
        asset = probe_media(path)
    except MediaProbeError as exc:
        raise MusicIntegrationError(str(exc)) from exc

    if asset.kind is not MediaKind.AUDIO:
        raise MusicIntegrationError(
            f"Soundtrack must be an audio file, not {asset.kind.value}: {asset.path}"
        )
    duration = asset.duration_seconds
    if (
        isinstance(duration, bool)
        or not isinstance(duration, (int, float))
        or not math.isfinite(duration)
        or duration <= 0
    ):
        raise MusicIntegrationError(
            f"Could not determine a valid duration for soundtrack: {asset.path}"
        )
    return asset


def create_soundtrack_track(
    asset: MediaAsset,
    *,
    duration_seconds: float | None = None,
    volume: float = 1.0,
    fade_in_seconds: float = 0.0,
    fade_out_seconds: float = 0.0,
) -> AudioTrack:
    """Create a deterministic timeline audio track from a validated music asset.

    The requested timeline duration may trim the source track, but cannot exceed
    its probed duration because looping is not part of this milestone.
    """
    if asset.kind is not MediaKind.AUDIO:
        raise MusicIntegrationError("The soundtrack asset must have audio media kind.")
    source_duration = asset.duration_seconds
    if (
        isinstance(source_duration, bool)
        or not isinstance(source_duration, (int, float))
        or not math.isfinite(source_duration)
        or source_duration <= 0
    ):
        raise MusicIntegrationError("The soundtrack must have a finite positive duration.")

    duration = source_duration if duration_seconds is None else duration_seconds
    if (
        isinstance(duration, bool)
        or not isinstance(duration, (int, float))
        or not math.isfinite(duration)
        or duration <= 0
    ):
        raise MusicIntegrationError("Soundtrack duration must be finite and greater than zero.")
    if duration > source_duration:
        raise MusicIntegrationError(
            "Target duration exceeds the soundtrack duration; audio looping is not supported yet."
        )

    for name, value in (
        ("volume", volume),
        ("fade_in_seconds", fade_in_seconds),
        ("fade_out_seconds", fade_out_seconds),
    ):
        if (
            isinstance(value, bool)
            or not isinstance(value, (int, float))
            or not math.isfinite(value)
        ):
            raise MusicIntegrationError(f"{name} must be a finite number.")
    if not 0 <= volume <= 1:
        raise MusicIntegrationError("volume must be between 0 and 1.")
    if fade_in_seconds < 0 or fade_out_seconds < 0:
        raise MusicIntegrationError("Audio fade durations cannot be negative.")
    if fade_in_seconds + fade_out_seconds > duration:
        raise MusicIntegrationError("Audio fades cannot exceed the soundtrack timeline duration.")

    identity = (
        f"{asset.asset_id}:{duration:.12g}:{volume:.12g}:"
        f"{fade_in_seconds:.12g}:{fade_out_seconds:.12g}"
    )
    track_id = str(uuid.uuid5(_AUDIO_TRACK_NAMESPACE, identity))
    return AudioTrack(
        source_path=asset.path,
        start_seconds=0.0,
        duration_seconds=duration,
        source_in_seconds=0.0,
        track_id=track_id,
        volume=float(volume),
        fade_in_seconds=float(fade_in_seconds),
        fade_out_seconds=float(fade_out_seconds),
    )
