"""Tests for JSON-backed media library persistence."""

from __future__ import annotations

from pathlib import Path

from PIL import Image

from aesthetic_studio.media.library import MediaLibrary, MediaLibraryError
from aesthetic_studio.media.probe import probe_media


def test_library_saves_and_loads_assets(tmp_path: Path) -> None:
    image_path = tmp_path / "cover.png"
    Image.new("RGB", (80, 45)).save(image_path)
    asset = probe_media(image_path)
    library = MediaLibrary()
    assert library.add_assets([asset]) == 1

    library_path = tmp_path / "library" / "assets.json"
    library.save(library_path)
    restored = MediaLibrary.load(library_path)

    assert restored.assets == {asset.asset_id: asset}
    assert library_path.exists()


def test_library_upserts_existing_asset(tmp_path: Path) -> None:
    image_path = tmp_path / "cover.png"
    Image.new("RGB", (80, 45)).save(image_path)
    asset = probe_media(image_path)
    library = MediaLibrary()

    assert library.add_assets([asset]) == 1
    assert library.add_assets([asset]) == 0
    assert len(library.assets) == 1


def test_missing_library_loads_as_empty(tmp_path: Path) -> None:
    library = MediaLibrary.load(tmp_path / "not-created.json")

    assert library.assets == {}


def test_library_rejects_unknown_schema_version(tmp_path: Path) -> None:
    path = tmp_path / "library.json"
    path.write_text('{"schema_version": 99, "assets": []}', encoding="utf-8")

    try:
        MediaLibrary.load(path)
    except MediaLibraryError as exc:
        assert "Unsupported media library schema version" in str(exc)
    else:
        raise AssertionError("Expected unsupported schema version to fail.")



def test_rescan_preserves_user_tags_and_enabled_state(tmp_path: Path) -> None:
    image_path = tmp_path / "cover.png"
    Image.new("RGB", (80, 45)).save(image_path)
    scanned = probe_media(image_path)
    library = MediaLibrary()
    library.add_assets([scanned])
    library.assets[scanned.asset_id].tags = ["night", "ambient"]
    library.assets[scanned.asset_id].enabled = False

    refreshed = probe_media(image_path)
    assert library.add_assets([refreshed]) == 0

    preserved = library.assets[scanned.asset_id]
    assert preserved.tags == ["night", "ambient"]
    assert preserved.enabled is False


def test_rescan_merges_new_tags_without_duplicates(tmp_path: Path) -> None:
    image_path = tmp_path / "cover.png"
    Image.new("RGB", (80, 45)).save(image_path)
    scanned = probe_media(image_path)
    library = MediaLibrary()
    library.add_assets([scanned])
    library.assets[scanned.asset_id].tags = ["night", "ambient"]

    refreshed = probe_media(image_path)
    refreshed.tags = ["ambient", "dreamy"]
    library.add_assets([refreshed])

    assert library.assets[scanned.asset_id].tags == ["night", "ambient", "dreamy"]
