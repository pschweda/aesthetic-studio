"""Tests for JSON-backed media library persistence."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from PIL import Image

from aesthetic_studio.media.library import MediaLibrary, MediaLibraryError
from aesthetic_studio.media.probe import probe_media


def _make_asset(tmp_path: Path, filename: str = "cover.png"):
    image_path = tmp_path / filename
    Image.new("RGB", (80, 45)).save(image_path)
    return probe_media(image_path)


def test_library_saves_and_loads_assets(tmp_path: Path) -> None:
    asset = _make_asset(tmp_path)
    library = MediaLibrary()
    assert library.add_assets([asset]) == 1

    library_path = tmp_path / "library" / "assets.json"
    library.save(library_path)
    restored = MediaLibrary.load(library_path)

    assert restored.assets == {asset.asset_id: asset}
    assert restored.collections == {}
    assert library_path.exists()


def test_library_upserts_existing_asset(tmp_path: Path) -> None:
    asset = _make_asset(tmp_path)
    library = MediaLibrary()

    assert library.add_assets([asset]) == 1
    assert library.add_assets([asset]) == 0
    assert len(library.assets) == 1


def test_missing_library_loads_as_empty(tmp_path: Path) -> None:
    library = MediaLibrary.load(tmp_path / "not-created.json")

    assert library.assets == {}
    assert library.collections == {}


def test_library_rejects_unknown_schema_version(tmp_path: Path) -> None:
    path = tmp_path / "library.json"
    path.write_text('{"schema_version": 99, "assets": []}', encoding="utf-8")

    with pytest.raises(MediaLibraryError, match="Unsupported media library schema version"):
        MediaLibrary.load(path)


def test_schema_v1_library_migrates_without_losing_assets(tmp_path: Path) -> None:
    asset = _make_asset(tmp_path)
    path = tmp_path / "legacy-library.json"
    legacy_record = asset.to_dict()
    legacy_record.pop("category")
    path.write_text(
        json.dumps({"schema_version": 1, "assets": [legacy_record]}),
        encoding="utf-8",
    )

    library = MediaLibrary.load(path)

    assert library.assets == {asset.asset_id: asset}
    assert library.collections == {}
    library.save(path)
    saved = json.loads(path.read_text(encoding="utf-8"))
    assert saved["schema_version"] == 3
    assert saved["collections"] == []
    assert library.assets[asset.asset_id].category == "Uncategorized"


def test_create_rename_and_delete_collection(tmp_path: Path) -> None:
    library = MediaLibrary()
    collection = library.create_collection("  Night scenes  ", collection_id="night")

    assert collection.name == "Night scenes"
    assert library.rename_collection("night", "Ambient scenes").name == "Ambient scenes"
    assert library.delete_collection("night") is True
    assert library.delete_collection("night") is False


@pytest.mark.parametrize("name", ["", " ", chr(9)])
def test_collection_rejects_empty_name(name: str) -> None:
    with pytest.raises(MediaLibraryError, match="must not be empty"):
        MediaLibrary().create_collection(name)


def test_collection_names_are_unique_case_insensitively() -> None:
    library = MediaLibrary()
    library.create_collection("Night")

    with pytest.raises(MediaLibraryError, match="already exists"):
        library.create_collection("night")


def test_rename_rejects_duplicate_name_and_preserves_original() -> None:
    library = MediaLibrary()
    first = library.create_collection("Night", collection_id="first")
    library.create_collection("Day", collection_id="second")

    with pytest.raises(MediaLibraryError, match="already exists"):
        library.rename_collection("first", "DAY")

    assert first.name == "Night"


def test_collection_membership_is_deduplicated_and_validated(tmp_path: Path) -> None:
    asset = _make_asset(tmp_path)
    library = MediaLibrary()
    library.add_assets([asset])
    collection = library.create_collection("Night", collection_id="night")

    assert library.add_assets_to_collection("night", [asset.asset_id, asset.asset_id]) == 1
    assert collection.asset_ids == [asset.asset_id]
    assert library.remove_assets_from_collection("night", [asset.asset_id]) == 1
    assert collection.asset_ids == []

    with pytest.raises(MediaLibraryError, match="unknown media asset"):
        library.add_assets_to_collection("night", ["missing"])


def test_removing_asset_cleans_up_collection_membership(tmp_path: Path) -> None:
    asset = _make_asset(tmp_path)
    library = MediaLibrary()
    library.add_assets([asset])
    collection = library.create_collection("Night", collection_id="night")
    library.add_assets_to_collection("night", [asset.asset_id])

    assert library.remove_asset(asset.asset_id) is True
    assert collection.asset_ids == []


def test_collections_persist_with_stable_membership(tmp_path: Path) -> None:
    first = _make_asset(tmp_path, "first.png")
    second = _make_asset(tmp_path, "second.png")
    library = MediaLibrary()
    library.add_assets([first, second])
    library.create_collection("Night", collection_id="night")
    library.add_assets_to_collection("night", [second.asset_id, first.asset_id])
    path = tmp_path / "library.json"

    library.save(path)
    restored = MediaLibrary.load(path)

    assert restored.collections["night"].name == "Night"
    assert restored.collections["night"].asset_ids == [second.asset_id, first.asset_id]


def test_legacy_asset_records_default_selection_weight_to_one(tmp_path: Path) -> None:
    asset = _make_asset(tmp_path)
    record = asset.to_dict()
    record.pop("selection_weight")
    path = tmp_path / "legacy-asset.json"
    path.write_text(
        json.dumps({"schema_version": 2, "assets": [record], "collections": []}),
        encoding="utf-8",
    )

    restored = MediaLibrary.load(path)

    assert restored.assets[asset.asset_id].selection_weight == 1.0


@pytest.mark.parametrize("weight", [0, -1, float("nan"), float("inf"), True, "2"])
def test_media_asset_rejects_invalid_selection_weight(tmp_path: Path, weight) -> None:
    asset = _make_asset(tmp_path)
    with pytest.raises(ValueError, match="selection_weight"):
        type(asset)(
            asset_id=asset.asset_id,
            path=asset.path,
            kind=asset.kind,
            file_size_bytes=asset.file_size_bytes,
            selection_weight=weight,
        )


def test_add_new_assets_leaves_existing_records_completely_untouched(
    tmp_path: Path,
) -> None:
    from dataclasses import replace

    existing = _make_asset(tmp_path, "existing.png")
    existing.category = "Night"
    existing.tags = ["ambient"]
    existing.enabled = False
    existing.selection_weight = 3.5
    library = MediaLibrary()
    library.add_assets([existing])
    original_record = library.assets[existing.asset_id].to_dict()

    refreshed = replace(
        existing,
        category="Changed by rescan",
        tags=["new tag"],
        enabled=True,
        selection_weight=1.0,
    )
    new_asset = _make_asset(tmp_path, "new.png")

    assert library.add_new_assets([refreshed, new_asset]) == 1
    assert library.assets[existing.asset_id].to_dict() == original_record
    assert new_asset.asset_id in library.assets


def test_rescan_preserves_user_tags_and_enabled_state(tmp_path: Path) -> None:
    scanned = _make_asset(tmp_path)
    library = MediaLibrary()
    library.add_assets([scanned])
    library.assets[scanned.asset_id].tags = ["night", "ambient"]
    library.assets[scanned.asset_id].enabled = False
    library.assets[scanned.asset_id].selection_weight = 3.5

    refreshed = _make_asset(tmp_path)
    assert library.add_assets([refreshed]) == 0

    preserved = library.assets[scanned.asset_id]
    assert preserved.tags == ["night", "ambient"]
    assert preserved.enabled is False
    assert preserved.selection_weight == 3.5


def test_rescan_merges_new_tags_without_duplicates(tmp_path: Path) -> None:
    scanned = _make_asset(tmp_path)
    library = MediaLibrary()
    library.add_assets([scanned])
    library.assets[scanned.asset_id].tags = ["night", "ambient"]

    refreshed = _make_asset(tmp_path)
    refreshed.tags = ["ambient", "dreamy"]
    library.add_assets([refreshed])

    assert library.assets[scanned.asset_id].tags == ["night", "ambient", "dreamy"]


def test_schema_v2_library_migrates_category_and_preserves_collections(
    tmp_path: Path,
) -> None:
    asset = _make_asset(tmp_path)
    path = tmp_path / "schema-v2-library.json"
    collection = {
        "collection_id": "night",
        "name": "Night scenes",
        "asset_ids": [asset.asset_id],
    }
    legacy_record = asset.to_dict()
    legacy_record.pop("category")
    path.write_text(
        json.dumps({
            "schema_version": 2,
            "assets": [legacy_record],
            "collections": [collection],
        }),
        encoding="utf-8",
    )

    library = MediaLibrary.load(path)

    assert library.assets[asset.asset_id].category == "Uncategorized"
    assert library.collections["night"].asset_ids == [asset.asset_id]
    library.save(path)
    saved = json.loads(path.read_text(encoding="utf-8"))
    assert saved["schema_version"] == 3
    assert saved["collections"] == [collection]


def test_asset_category_round_trips_and_is_normalized(tmp_path: Path) -> None:
    asset = _make_asset(tmp_path)
    asset.category = "  Nature  "
    restored = type(asset).from_dict(asset.to_dict())

    assert restored.category == "Nature"


@pytest.mark.parametrize("category", ["", " ", None, 42])
def test_media_asset_rejects_empty_or_invalid_category(tmp_path: Path, category) -> None:
    asset = _make_asset(tmp_path)
    with pytest.raises(ValueError, match="category"):
        type(asset)(
            asset_id=asset.asset_id,
            path=asset.path,
            kind=asset.kind,
            file_size_bytes=asset.file_size_bytes,
            category=category,
        )


def test_rescan_preserves_user_category(tmp_path: Path) -> None:
    scanned = _make_asset(tmp_path)
    library = MediaLibrary()
    library.add_assets([scanned])
    library.assets[scanned.asset_id].category = "Nature"

    refreshed = _make_asset(tmp_path)
    library.add_assets([refreshed])

    assert library.assets[scanned.asset_id].category == "Nature"
