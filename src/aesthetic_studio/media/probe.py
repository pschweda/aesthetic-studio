"""Metadata extraction for image, video and audio files."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import uuid
from pathlib import Path
from typing import Any

from PIL import Image, UnidentifiedImageError

from aesthetic_studio.media.models import MediaAsset, MediaKind

IMAGE_EXTENSIONS = {".bmp", ".jpeg", ".jpg", ".png", ".tif", ".tiff", ".webp"}
VIDEO_EXTENSIONS = {".avi", ".m4v", ".mkv", ".mov", ".mp4", ".mpeg", ".mpg", ".webm"}
AUDIO_EXTENSIONS = {".aac", ".flac", ".m4a", ".mp3", ".ogg", ".opus", ".wav"}

_MEDIA_NAMESPACE = uuid.UUID("61cb5a12-3f3e-4e16-9b58-7f6d4d7a5e1d")


class MediaProbeError(RuntimeError):
    """Raised when a source file cannot be inspected."""


class UnsupportedMediaFormatError(MediaProbeError):
    """Raised when a file extension is outside the supported media formats."""


def identify_media_kind(path: Path) -> MediaKind:
    """Identify a supported media kind from the file extension."""
    suffix = path.suffix.lower()
    if suffix in IMAGE_EXTENSIONS:
        return MediaKind.IMAGE
    if suffix in VIDEO_EXTENSIONS:
        return MediaKind.VIDEO
    if suffix in AUDIO_EXTENSIONS:
        return MediaKind.AUDIO
    raise UnsupportedMediaFormatError(
        f"Unsupported media format: {suffix or '[no extension]'}"
    )


def _asset_id(path: Path) -> str:
    """Create a stable ID for a file at its current absolute path."""
    return str(uuid.uuid5(_MEDIA_NAMESPACE, os.path.normcase(str(path.resolve()))))


def _parse_positive_float(value: Any) -> float | None:
    try:
        parsed = float(value)
    except (TypeError, ValueError):
        return None
    return parsed if parsed > 0 else None


def _parse_positive_int(value: Any) -> int | None:
    try:
        parsed = int(value)
    except (TypeError, ValueError):
        return None
    return parsed if parsed > 0 else None


def _parse_frame_rate(value: Any) -> float | None:
    if not isinstance(value, str) or not value:
        return None
    try:
        numerator, denominator = value.split("/", maxsplit=1)
        denominator_value = float(denominator)
        if denominator_value == 0:
            return None
        result = float(numerator) / denominator_value
    except (ValueError, ZeroDivisionError):
        return None
    return result if result > 0 else None


def _probe_with_ffprobe(path: Path, ffprobe_path: str | None) -> dict[str, Any]:
    executable = ffprobe_path or shutil.which("ffprobe")
    if executable is None:
        raise MediaProbeError(
            "FFprobe was not found. Install FFmpeg and ensure ffprobe is available on PATH."
        )

    command = [
        executable,
        "-v",
        "error",
        "-show_entries",
        (
            "format=duration,size,format_name:"
            "stream=codec_type,codec_name,width,height,avg_frame_rate,"
            "r_frame_rate,duration,sample_rate,channels"
        ),
        "-of",
        "json",
        str(path),
    ]
    try:
        completed = subprocess.run(
            command,
            check=False,
            capture_output=True,
            text=True,
            timeout=30,
        )
    except subprocess.TimeoutExpired as exc:
        raise MediaProbeError(f"FFprobe timed out while inspecting {path.name}.") from exc
    except OSError as exc:
        raise MediaProbeError(f"Could not start FFprobe: {exc}") from exc

    if completed.returncode != 0:
        detail = completed.stderr.strip() or "Unknown FFprobe error."
        raise MediaProbeError(f"FFprobe could not read {path.name}: {detail}")

    try:
        payload = json.loads(completed.stdout)
    except json.JSONDecodeError as exc:
        raise MediaProbeError(f"FFprobe returned invalid metadata for {path.name}.") from exc
    if not isinstance(payload, dict):
        raise MediaProbeError(f"FFprobe returned an unexpected metadata structure for {path.name}.")
    return payload


def _probe_image(path: Path) -> dict[str, Any]:
    try:
        with Image.open(path) as image:
            width, height = image.size
            image_mode = image.mode
            format_name = image.format
            image.verify()

        # Verification may close the underlying file handle, so read EXIF from a
        # fresh image instance rather than accessing it before verify().
        with Image.open(path) as image:
            orientation = image.getexif().get(274)

        if orientation in (5, 6, 7, 8):
            width, height = height, width
        return {
            "width": width,
            "height": height,
            "image_mode": image_mode,
            "format_name": format_name,
        }
    except (OSError, UnidentifiedImageError, ValueError, SyntaxError) as exc:
        raise MediaProbeError(f"Could not read image {path.name}: {exc}") from exc


def probe_media(path: str | Path, ffprobe_path: str | None = None) -> MediaAsset:
    """Extract normalized metadata from one supported media file."""
    source = Path(path).expanduser().resolve()
    if not source.exists() or not source.is_file():
        raise MediaProbeError(f"Media file does not exist or is not a file: {source}")

    kind = identify_media_kind(source)
    file_size = source.stat().st_size
    common: dict[str, Any] = {
        "asset_id": _asset_id(source),
        "path": str(source),
        "kind": kind,
        "file_size_bytes": file_size,
    }

    if kind is MediaKind.IMAGE:
        metadata = _probe_image(source)
        return MediaAsset(**common, **metadata)

    probe_data = _probe_with_ffprobe(source, ffprobe_path)
    streams = probe_data.get("streams", [])
    format_data = probe_data.get("format", {})
    if not isinstance(streams, list) or not all(isinstance(item, dict) for item in streams):
        raise MediaProbeError(f"FFprobe returned invalid stream metadata for {source.name}.")
    if not isinstance(format_data, dict):
        raise MediaProbeError(f"FFprobe returned invalid format metadata for {source.name}.")
    video_streams = [stream for stream in streams if stream.get("codec_type") == "video"]
    audio_streams = [stream for stream in streams if stream.get("codec_type") == "audio"]
    primary_video = video_streams[0] if video_streams else {}
    primary_audio = audio_streams[0] if audio_streams else {}

    duration = _parse_positive_float(format_data.get("duration"))
    if duration is None:
        durations = [
            _parse_positive_float(stream.get("duration"))
            for stream in streams
            if stream.get("codec_type") in {"video", "audio"}
        ]
        duration = max((item for item in durations if item is not None), default=None)

    return MediaAsset(
        **common,
        duration_seconds=duration,
        width=primary_video.get("width"),
        height=primary_video.get("height"),
        frame_rate=_parse_frame_rate(
            primary_video.get("avg_frame_rate") or primary_video.get("r_frame_rate")
        ),
        video_codec=primary_video.get("codec_name"),
        audio_codec=primary_audio.get("codec_name"),
        audio_sample_rate=_parse_positive_int(primary_audio.get("sample_rate")),
        audio_channels=_parse_positive_int(primary_audio.get("channels")),
        format_name=format_data.get("format_name"),
        has_audio=bool(audio_streams),
    )
