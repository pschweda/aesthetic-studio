"""Tests for deterministic visual media descriptors."""

from __future__ import annotations

import subprocess
from pathlib import Path
from unittest.mock import patch

import pytest
from PIL import Image

from aesthetic_studio.media.models import MediaAsset, MediaKind
from aesthetic_studio.media.visual_analysis import (
    VISUAL_ANALYSIS_VERSION,
    VisualAnalysisError,
    analyze_visual_asset,
)


def _asset(path: Path, kind: MediaKind, *, duration: float | None = None) -> MediaAsset:
    return MediaAsset(
        asset_id=f"asset-{kind.value}",
        path=str(path),
        kind=kind,
        file_size_bytes=path.stat().st_size,
        duration_seconds=duration,
    )


def test_image_analysis_returns_brightness_dominant_colors_and_distribution(
    tmp_path: Path,
) -> None:
    source = tmp_path / "red.png"
    Image.new("RGB", (640, 360), (220, 20, 20)).save(source)

    result = analyze_visual_asset(_asset(source, MediaKind.IMAGE))

    assert result.brightness == pytest.approx(0.314, abs=0.01)
    assert result.dominant_colors[0] == "#DC1414"
    assert len(result.color_distribution) == 9
    assert sum(result.color_distribution) == pytest.approx(1.0)
    assert result.color_distribution[0] == pytest.approx(1.0)


def test_black_and_white_images_are_classified_as_neutral(tmp_path: Path) -> None:
    source = tmp_path / "neutral.png"
    image = Image.new("RGB", (100, 50), "black")
    image.paste("white", (50, 0, 100, 50))
    image.save(source)

    result = analyze_visual_asset(_asset(source, MediaKind.IMAGE))

    assert result.brightness == pytest.approx(0.5, abs=0.01)
    assert result.color_distribution[-1] == pytest.approx(1.0)
    assert set(result.dominant_colors) == {"#000000", "#FFFFFF"}


def test_image_analysis_is_deterministic_and_does_not_modify_source(tmp_path: Path) -> None:
    source = tmp_path / "gradient.png"
    Image.linear_gradient("L").convert("RGB").save(source)
    before = source.read_bytes()
    asset = _asset(source, MediaKind.IMAGE)

    first = analyze_visual_asset(asset)
    second = analyze_visual_asset(asset)

    assert first == second
    assert source.read_bytes() == before
    assert VISUAL_ANALYSIS_VERSION == 1


def test_video_analysis_samples_midpoint_frame_with_ffmpeg(tmp_path: Path) -> None:
    source = tmp_path / "clip.mp4"
    source.write_bytes(b"synthetic-video")
    buffer = tmp_path / "frame.png"
    Image.new("RGB", (80, 40), "blue").save(buffer)

    def fake_run(command, **kwargs):
        assert command[command.index("-ss") + 1] == "5.000"
        return subprocess.CompletedProcess(command, 0, stdout=buffer.read_bytes(), stderr=b"")

    asset = _asset(source, MediaKind.VIDEO, duration=10)
    with patch("aesthetic_studio.media.visual_analysis.shutil.which", return_value="ffmpeg"):
        with patch("aesthetic_studio.media.visual_analysis.subprocess.run", side_effect=fake_run):
            result = analyze_visual_asset(asset)

    assert result.dominant_colors[0] == "#0000FF"


def test_video_analysis_reports_missing_ffmpeg(tmp_path: Path) -> None:
    source = tmp_path / "clip.mp4"
    source.write_bytes(b"video")
    with patch("aesthetic_studio.media.visual_analysis.shutil.which", return_value=None):
        with pytest.raises(VisualAnalysisError, match="FFmpeg was not found"):
            analyze_visual_asset(_asset(source, MediaKind.VIDEO, duration=5))


def test_audio_assets_are_not_visually_analyzed(tmp_path: Path) -> None:
    source = tmp_path / "track.mp3"
    source.write_bytes(b"audio")
    with pytest.raises(VisualAnalysisError, match="not supported"):
        analyze_visual_asset(_asset(source, MediaKind.AUDIO))


def test_analysis_rejects_invalid_parameters(tmp_path: Path) -> None:
    source = tmp_path / "image.png"
    Image.new("RGB", (10, 10)).save(source)
    asset = _asset(source, MediaKind.IMAGE)
    with pytest.raises(ValueError, match="sample_size"):
        analyze_visual_asset(asset, sample_size=(0, 20))
    with pytest.raises(ValueError, match="color_count"):
        analyze_visual_asset(asset, color_count=0)
