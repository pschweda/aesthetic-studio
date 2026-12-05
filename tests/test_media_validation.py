"""Tests for media-library source validation."""

from __future__ import annotations

from pathlib import Path

from aesthetic_studio.media.models import MediaAsset, MediaKind
from aesthetic_studio.media.validation import validate_asset, validate_assets


def _asset(path: Path, *, size: int | None = None) -> MediaAsset:
    return MediaAsset(
        asset_id="asset-1",
        path=str(path),
        kind=MediaKind.VIDEO,
        file_size_bytes=path.stat().st_size if size is None else size,
        duration_seconds=8.0,
        width=720,
        height=1280,
    )


def test_validation_accepts_unchanged_source(tmp_path: Path) -> None:
    source = tmp_path / "clip.mp4"
    source.write_bytes(b"video")

    assert validate_asset(_asset(source)) == []


def test_validation_reports_missing_source(tmp_path: Path) -> None:
    source = tmp_path / "missing.mp4"
    asset = MediaAsset(
        asset_id="missing",
        path=str(source),
        kind=MediaKind.VIDEO,
        file_size_bytes=10,
    )

    issues = validate_asset(asset)

    assert [issue.code for issue in issues] == ["missing_file"]
    assert issues[0].severity == "error"


def test_validation_reports_changed_file_size(tmp_path: Path) -> None:
    source = tmp_path / "clip.mp4"
    source.write_bytes(b"new content")

    issues = validate_asset(_asset(source, size=5))

    assert [issue.code for issue in issues] == ["file_size_changed"]
    assert issues[0].severity == "warning"


def test_validation_reports_empty_file_and_missing_metadata(tmp_path: Path) -> None:
    source = tmp_path / "empty.mp4"
    source.write_bytes(b"")
    asset = MediaAsset(
        asset_id="empty",
        path=str(source),
        kind=MediaKind.VIDEO,
        file_size_bytes=0,
    )

    issues = validate_asset(asset)

    assert {issue.code for issue in issues} == {
        "empty_file",
        "missing_dimensions",
        "missing_duration",
    }


def test_validate_assets_collects_findings_for_all_assets(tmp_path: Path) -> None:
    missing = MediaAsset(
        asset_id="missing",
        path=str(tmp_path / "missing.png"),
        kind=MediaKind.IMAGE,
        file_size_bytes=10,
    )
    source = tmp_path / "empty.mp3"
    source.write_bytes(b"")
    empty = MediaAsset(
        asset_id="empty",
        path=str(source),
        kind=MediaKind.AUDIO,
        file_size_bytes=0,
    )

    issues = validate_assets([missing, empty])

    assert {issue.asset_id for issue in issues} == {"missing", "empty"}
