"""Lightweight, deterministic brightness and color analysis for visual media."""

from __future__ import annotations

import io
import shutil
import subprocess
from dataclasses import dataclass
from pathlib import Path

from PIL import Image, ImageOps, ImageStat, UnidentifiedImageError

from aesthetic_studio.media.models import (
    VISUAL_DESCRIPTOR_VERSION,
    MediaAsset,
    MediaKind,
)

VISUAL_ANALYSIS_VERSION = VISUAL_DESCRIPTOR_VERSION
_DEFAULT_SAMPLE_SIZE = (256, 256)
_HUE_BINS = 8
_NEUTRAL_SATURATION_THRESHOLD = 38


class VisualAnalysisError(RuntimeError):
    """Raised when a visual asset cannot be decoded or analyzed."""


@dataclass(frozen=True, slots=True)
class VisualDescriptor:
    """Compact, comparable visual measurements for one representative frame."""

    brightness: float
    dominant_colors: tuple[str, ...]
    color_distribution: tuple[float, ...]


def _load_video_frame(
    asset: MediaAsset,
    *,
    ffmpeg_path: str | None,
    sample_seconds: float | None,
    sample_size: tuple[int, int],
) -> Image.Image:
    executable = ffmpeg_path or shutil.which("ffmpeg")
    if executable is None:
        raise VisualAnalysisError(
            "FFmpeg was not found. Install FFmpeg and ensure ffmpeg is available on PATH."
        )
    timestamp = sample_seconds
    if timestamp is None:
        timestamp = max((asset.duration_seconds or 0.0) / 2.0, 0.0)
    if timestamp < 0 or (
        asset.duration_seconds is not None and timestamp >= asset.duration_seconds
    ):
        raise ValueError("Video sample time must be within the source duration.")
    width, height = sample_size
    command = [
        executable,
        "-hide_banner",
        "-loglevel",
        "error",
        "-ss",
        f"{timestamp:.3f}",
        "-i",
        asset.path,
        "-frames:v",
        "1",
        "-vf",
        f"scale={width}:{height}:force_original_aspect_ratio=decrease",
        "-f",
        "image2pipe",
        "-vcodec",
        "png",
        "pipe:1",
    ]
    try:
        completed = subprocess.run(
            command, check=False, capture_output=True, timeout=60
        )
    except subprocess.TimeoutExpired as exc:
        raise VisualAnalysisError(
            f"FFmpeg timed out while sampling {Path(asset.path).name}."
        ) from exc
    except OSError as exc:
        raise VisualAnalysisError(f"Could not start FFmpeg: {exc}") from exc
    if completed.returncode != 0 or not completed.stdout:
        detail = completed.stderr.decode("utf-8", errors="replace").strip()
        raise VisualAnalysisError(
            f"Could not sample video {Path(asset.path).name}: "
            f"{detail or 'FFmpeg returned no frame.'}"
        )
    try:
        with Image.open(io.BytesIO(completed.stdout)) as frame:
            return frame.copy()
    except (OSError, UnidentifiedImageError, ValueError) as exc:
        raise VisualAnalysisError(f"FFmpeg returned an invalid frame for {asset.path}.") from exc


def _color_hex(rgb: tuple[int, ...]) -> str:
    return "#{:02X}{:02X}{:02X}".format(*rgb[:3])


def _describe_image(
    image: Image.Image,
    *,
    sample_size: tuple[int, int],
    color_count: int,
) -> VisualDescriptor:
    sample = ImageOps.exif_transpose(image).convert("RGB")
    sample.thumbnail(sample_size, Image.Resampling.LANCZOS)
    if sample.width == 0 or sample.height == 0:
        raise VisualAnalysisError("The decoded visual frame is empty.")

    brightness = ImageStat.Stat(sample.convert("L")).mean[0] / 255.0
    quantized = sample.quantize(colors=color_count, method=Image.Quantize.MEDIANCUT)
    palette = quantized.getpalette() or []
    color_counts = quantized.getcolors(maxcolors=sample.width * sample.height) or []
    color_counts.sort(key=lambda item: (-item[0], item[1]))
    dominant = tuple(
        _color_hex(tuple(palette[index * 3 : index * 3 + 3]))
        for _, index in color_counts[:color_count]
        if len(palette[index * 3 : index * 3 + 3]) >= 3
    )

    distribution = [0] * (_HUE_BINS + 1)
    hsv_pixels = sample.convert("HSV").tobytes()
    for offset in range(0, len(hsv_pixels), 3):
        hue, saturation = hsv_pixels[offset], hsv_pixels[offset + 1]
        if saturation < _NEUTRAL_SATURATION_THRESHOLD:
            distribution[-1] += 1
        else:
            distribution[min(hue * _HUE_BINS // 256, _HUE_BINS - 1)] += 1
    total = sum(distribution)
    normalized = tuple(count / total for count in distribution)
    return VisualDescriptor(
        brightness=round(brightness, 6),
        dominant_colors=dominant,
        color_distribution=tuple(round(value, 6) for value in normalized),
    )


def analyze_visual_asset(
    asset: MediaAsset,
    *,
    ffmpeg_path: str | None = None,
    sample_seconds: float | None = None,
    sample_size: tuple[int, int] = _DEFAULT_SAMPLE_SIZE,
    color_count: int = 5,
) -> VisualDescriptor:
    """Analyze one image or a representative midpoint frame from one video.

    The image is downscaled before analysis. The color distribution contains
    eight hue buckets followed by one low-saturation/neutral bucket; values
    are normalized to sum to one. No source file is modified.
    """
    if (
        len(sample_size) != 2
        or any(not isinstance(value, int) or value <= 0 for value in sample_size)
    ):
        raise ValueError("sample_size must contain two positive integers.")
    if (
        not isinstance(color_count, int)
        or isinstance(color_count, bool)
        or not 1 <= color_count <= 16
    ):
        raise ValueError("color_count must be an integer between 1 and 16.")
    if asset.kind is MediaKind.AUDIO:
        raise VisualAnalysisError("Visual analysis is not supported for audio assets.")
    source = Path(asset.path).expanduser()
    if not source.is_file():
        raise VisualAnalysisError(f"Source file is missing or inaccessible: {source}")

    try:
        if asset.kind is MediaKind.IMAGE:
            with Image.open(source) as image:
                return _describe_image(
                    image, sample_size=sample_size, color_count=color_count
                )
        if asset.kind is MediaKind.VIDEO:
            frame = _load_video_frame(
                asset,
                ffmpeg_path=ffmpeg_path,
                sample_seconds=sample_seconds,
                sample_size=sample_size,
            )
            return _describe_image(
                frame, sample_size=sample_size, color_count=color_count
            )
    except (OSError, UnidentifiedImageError, ValueError) as exc:
        if isinstance(exc, ValueError):
            raise
        raise VisualAnalysisError(f"Could not analyze visual asset {source.name}: {exc}") from exc
    raise VisualAnalysisError(f"Unsupported visual media kind: {asset.kind!r}")

