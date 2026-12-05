"""Tests for media metadata extraction and library scanning."""

from __future__ import annotations

import json
import subprocess
from pathlib import Path
from unittest.mock import patch

import pytest
from PIL import Image

from aesthetic_studio.media.models import MediaAsset, MediaKind
from aesthetic_studio.media.probe import MediaProbeError, probe_media
from aesthetic_studio.media.scanner import scan_media


def test_image_metadata_is_extracted(tmp_path: Path) -> None:
    image_path = tmp_path / "landscape.png"
    Image.new("RGB", (1920, 1080), color="black").save(image_path)

    asset = probe_media(image_path)

    assert asset.kind is MediaKind.IMAGE
    assert asset.width == 1920
    assert asset.height == 1080
    assert asset.aspect_ratio == pytest.approx(16 / 9)
    assert asset.image_mode == "RGB"
    assert asset.file_size_bytes == image_path.stat().st_size
    assert asset.filename == "landscape.png"


def test_image_orientation_is_reflected_in_dimensions(tmp_path: Path) -> None:
    image_path = tmp_path / "portrait.jpg"
    image = Image.new("RGB", (600, 900))
    exif = Image.Exif()
    exif[274] = 6
    image.save(image_path, exif=exif)

    asset = probe_media(image_path)

    assert (asset.width, asset.height) == (900, 600)


def test_video_metadata_is_normalized(tmp_path: Path) -> None:
    video_path = tmp_path / "clip.mp4"
    video_path.write_bytes(b"fake video")
    payload = {
        "format": {"duration": "12.5", "format_name": "mov,mp4,m4a"},
        "streams": [
            {
                "codec_type": "video",
                "codec_name": "h264",
                "width": 1920,
                "height": 1080,
                "avg_frame_rate": "30000/1001",
            },
            {"codec_type": "audio", "codec_name": "aac"},
        ],
    }
    completed = subprocess.CompletedProcess(
        args=["ffprobe"], returncode=0, stdout=json.dumps(payload), stderr=""
    )

    with patch("aesthetic_studio.media.probe.shutil.which", return_value="ffprobe"):
        with patch("aesthetic_studio.media.probe.subprocess.run", return_value=completed):
            asset = probe_media(video_path)

    assert asset.kind is MediaKind.VIDEO
    assert asset.duration_seconds == 12.5
    assert (asset.width, asset.height) == (1920, 1080)
    assert asset.frame_rate == pytest.approx(29.97002997)
    assert asset.video_codec == "h264"
    assert asset.audio_codec == "aac"
    assert asset.has_audio is True


def test_audio_metadata_is_extracted(tmp_path: Path) -> None:
    audio_path = tmp_path / "track.mp3"
    audio_path.write_bytes(b"fake audio")
    payload = {
        "format": {"duration": "180.25", "format_name": "mp3"},
        "streams": [
            {
                "codec_type": "audio",
                "codec_name": "mp3",
                "sample_rate": "44100",
                "channels": 2,
            }
        ],
    }
    completed = subprocess.CompletedProcess(
        args=["ffprobe"], returncode=0, stdout=json.dumps(payload), stderr=""
    )

    with patch("aesthetic_studio.media.probe.shutil.which", return_value="ffprobe"):
        with patch("aesthetic_studio.media.probe.subprocess.run", return_value=completed):
            asset = probe_media(audio_path)

    assert asset.kind is MediaKind.AUDIO
    assert asset.duration_seconds == 180.25
    assert asset.audio_codec == "mp3"
    assert asset.audio_sample_rate == 44100
    assert asset.audio_channels == 2
    assert asset.has_audio is True
    assert asset.width is None


def test_probe_fails_clearly_when_ffprobe_is_missing(tmp_path: Path) -> None:
    video_path = tmp_path / "clip.mp4"
    video_path.write_bytes(b"fake video")

    with patch("aesthetic_studio.media.probe.shutil.which", return_value=None):
        with pytest.raises(MediaProbeError, match="FFprobe was not found"):
            probe_media(video_path)


def test_unsupported_file_is_ignored_during_scan(tmp_path: Path) -> None:
    (tmp_path / "notes.txt").write_text("not media", encoding="utf-8")
    Image.new("RGB", (32, 24)).save(tmp_path / "cover.webp")

    result = scan_media(tmp_path)

    assert result.scanned_count == 1
    assert result.assets[0].filename == "cover.webp"
    assert result.errors == []


def test_scan_continues_after_corrupt_image(tmp_path: Path) -> None:
    (tmp_path / "broken.png").write_bytes(b"not an image")
    Image.new("RGB", (20, 20)).save(tmp_path / "valid.png")

    result = scan_media(tmp_path)

    assert result.scanned_count == 1
    assert result.assets[0].filename == "valid.png"
    assert len(result.errors) == 1
    assert "Could not read image" in result.errors[0].message


def test_scan_is_recursive_and_deterministically_ordered(tmp_path: Path) -> None:
    nested = tmp_path / "nested"
    nested.mkdir()
    Image.new("RGB", (10, 10)).save(nested / "b.png")
    Image.new("RGB", (10, 10)).save(tmp_path / "a.png")

    result = scan_media(tmp_path)

    assert [asset.filename for asset in result.assets] == ["a.png", "b.png"]


def test_asset_json_round_trip(tmp_path: Path) -> None:
    image_path = tmp_path / "cover.png"
    Image.new("RGB", (100, 50)).save(image_path)
    asset = probe_media(image_path)

    restored = MediaAsset.from_dict(asset.to_dict())

    assert restored == asset
