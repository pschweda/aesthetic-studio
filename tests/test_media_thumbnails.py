"""Tests for image and video thumbnail generation."""

from __future__ import annotations

import subprocess
from pathlib import Path
from unittest.mock import patch

import pytest
from PIL import Image

from aesthetic_studio.media.models import MediaAsset, MediaKind
from aesthetic_studio.media.thumbnails import ThumbnailError, create_thumbnail


def _image_asset(path: Path) -> MediaAsset:
    return MediaAsset(
        asset_id="image-asset-1",
        path=str(path),
        kind=MediaKind.IMAGE,
        file_size_bytes=path.stat().st_size,
        width=640,
        height=480,
    )


def _video_asset(path: Path) -> MediaAsset:
    return MediaAsset(
        asset_id="video-asset-1",
        path=str(path),
        kind=MediaKind.VIDEO,
        file_size_bytes=path.stat().st_size,
        duration_seconds=12.0,
        width=1280,
        height=720,
    )


def test_image_thumbnail_is_created_and_fits_requested_size(tmp_path: Path) -> None:
    source = tmp_path / "source.png"
    Image.new("RGBA", (1200, 800), color=(20, 40, 60, 128)).save(source)

    output = create_thumbnail(
        _image_asset(source),
        tmp_path / "thumbnails",
        size=(320, 240),
    )

    with Image.open(output) as thumbnail:
        assert thumbnail.format == "JPEG"
        assert thumbnail.mode == "RGB"
        assert thumbnail.size == (320, 213)


def test_existing_thumbnail_is_reused_unless_forced(tmp_path: Path) -> None:
    source = tmp_path / "source.png"
    Image.new("RGB", (100, 100)).save(source)
    output_dir = tmp_path / "thumbnails"
    output_dir.mkdir()
    existing = output_dir / "image-asset-1_320x320.jpg"
    existing.write_bytes(b"existing")

    output = create_thumbnail(_image_asset(source), output_dir)

    assert output.read_bytes() == b"existing"


def test_video_thumbnail_uses_ffmpeg_and_midpoint(tmp_path: Path) -> None:
    source = tmp_path / "clip.mp4"
    source.write_bytes(b"video")
    output_dir = tmp_path / "thumbnails"

    def fake_run(command, **kwargs):
        output = Path(command[-1])
        Image.new("RGB", (320, 180)).save(output, format="JPEG")
        return subprocess.CompletedProcess(command, 0, stdout="", stderr="")

    with patch("aesthetic_studio.media.thumbnails.shutil.which", return_value="ffmpeg"):
        with patch("aesthetic_studio.media.thumbnails.subprocess.run", side_effect=fake_run) as run:
            output = create_thumbnail(_video_asset(source), output_dir, size=(320, 180))

    command = run.call_args.args[0]
    assert command[command.index("-ss") + 1] == "6.000"
    assert output.is_file()


def test_video_thumbnail_reports_missing_ffmpeg(tmp_path: Path) -> None:
    source = tmp_path / "clip.mp4"
    source.write_bytes(b"video")

    with patch("aesthetic_studio.media.thumbnails.shutil.which", return_value=None):
        with pytest.raises(ThumbnailError, match="FFmpeg was not found"):
            create_thumbnail(_video_asset(source), tmp_path / "thumbnails")


def test_thumbnail_rejects_audio_assets(tmp_path: Path) -> None:
    source = tmp_path / "track.mp3"
    source.write_bytes(b"audio")
    asset = MediaAsset(
        asset_id="audio-asset",
        path=str(source),
        kind=MediaKind.AUDIO,
        file_size_bytes=5,
        duration_seconds=30.0,
    )

    with pytest.raises(ThumbnailError, match="not supported"):
        create_thumbnail(asset, tmp_path / "thumbnails")


def test_thumbnail_rejects_invalid_size(tmp_path: Path) -> None:
    source = tmp_path / "source.png"
    Image.new("RGB", (20, 20)).save(source)

    with pytest.raises(ValueError, match="positive integers"):
        create_thumbnail(_image_asset(source), tmp_path / "thumbnails", size=(0, 100))
