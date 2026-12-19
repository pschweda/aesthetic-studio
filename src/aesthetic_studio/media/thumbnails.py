"""Thumbnail generation for image and video media assets."""

from __future__ import annotations

import re
import shutil
import subprocess
from pathlib import Path

from PIL import Image, ImageOps, UnidentifiedImageError

from aesthetic_studio.media.models import MediaAsset, MediaKind


class ThumbnailError(RuntimeError):
    """Raised when a preview thumbnail cannot be generated."""


def _safe_asset_name(asset_id: str) -> str:
    """Return a filesystem-safe name for a derived asset."""
    return re.sub(r"[^A-Za-z0-9._-]", "_", asset_id)


def create_thumbnail(
    asset: MediaAsset,
    output_dir: str | Path = ".local/thumbnails",
    *,
    size: tuple[int, int] = (320, 320),
    ffmpeg_path: str | None = None,
    force: bool = False,
) -> Path:
    """Create or reuse a JPEG thumbnail without modifying the source asset."""
    if len(size) != 2 or any(not isinstance(value, int) or value <= 0 for value in size):
        raise ValueError("Thumbnail size must contain two positive integers.")

    destination_dir = Path(output_dir).expanduser()
    width, height = size
    destination = destination_dir / f"{_safe_asset_name(asset.asset_id)}_{width}x{height}.jpg"
    if destination.exists() and destination.stat().st_size > 0 and not force:
        return destination

    source = Path(asset.path).expanduser()
    if not source.is_file():
        raise ThumbnailError(f"Source file is missing or inaccessible: {source}")

    destination_dir.mkdir(parents=True, exist_ok=True)

    if asset.kind is MediaKind.IMAGE:
        try:
            with Image.open(source) as image:
                preview = ImageOps.exif_transpose(image)
                preview.thumbnail(size, Image.Resampling.LANCZOS)
                if preview.mode not in ("RGB", "L"):
                    preview = preview.convert("RGB")
                elif preview.mode == "L":
                    preview = preview.convert("RGB")
                preview.save(destination, format="JPEG", quality=88, optimize=True)
        except (OSError, UnidentifiedImageError, ValueError) as exc:
            destination.unlink(missing_ok=True)
            raise ThumbnailError(
                f"Could not create image thumbnail for {source.name}: {exc}"
            ) from exc
        return destination

    if asset.kind is not MediaKind.VIDEO:
        raise ThumbnailError(f"Thumbnails are not supported for {asset.kind.value} assets.")

    executable = ffmpeg_path or shutil.which("ffmpeg")
    if executable is None:
        raise ThumbnailError(
            "FFmpeg was not found. Install FFmpeg and ensure ffmpeg is available on PATH."
        )

    timestamp = max((asset.duration_seconds or 0.0) / 2, 0.0)
    command = [
        executable,
        "-hide_banner",
        "-loglevel",
        "error",
        "-ss",
        f"{timestamp:.3f}",
        "-i",
        str(source),
        "-frames:v",
        "1",
        "-vf",
        f"scale={width}:{height}:force_original_aspect_ratio=decrease",
        "-q:v",
        "3",
        "-y",
        str(destination),
    ]
    try:
        completed = subprocess.run(
            command,
            check=False,
            capture_output=True,
            text=True,
            timeout=60,
        )
    except subprocess.TimeoutExpired as exc:
        destination.unlink(missing_ok=True)
        raise ThumbnailError(
            f"FFmpeg timed out while creating a thumbnail for {source.name}."
        ) from exc
    except OSError as exc:
        destination.unlink(missing_ok=True)
        raise ThumbnailError(f"Could not start FFmpeg: {exc}") from exc

    if completed.returncode != 0 or not destination.is_file() or destination.stat().st_size == 0:
        destination.unlink(missing_ok=True)
        detail = completed.stderr.strip() or "FFmpeg did not produce an output image."
        raise ThumbnailError(f"Could not create video thumbnail for {source.name}: {detail}")

    return destination

