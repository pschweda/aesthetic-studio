"""Tests for shared generation source collection and tag filtering."""

from __future__ import annotations

from pathlib import Path

import pytest
from PIL import Image

from aesthetic_studio.generation.source_filter import filter_source_assets
from aesthetic_studio.media.library import MediaLibrary
from aesthetic_studio.media.probe import probe_media


def make_library(tmp_path: Path) -> MediaLibrary:
    media_dir = tmp_path / "media"
    media_dir.mkdir()
    assets = []
    for filename in ("one.png", "two.png", "both.png"):
        path = media_dir / filename
        Image.new("RGB", (16, 16)).save(path)
        assets.append(probe_media(path))
    library = MediaLibrary()
    library.add_assets(assets)
    first, second, both = assets
    library.create_collection("First", collection_id="first")
    library.create_collection("Second", collection_id="second")
    library.add_assets_to_collection("first", [first.asset_id, both.asset_id])
    library.add_assets_to_collection("second", [second.asset_id, both.asset_id])
    return library


def test_multiple_collections_match_any_or_all_membership(tmp_path: Path) -> None:
    library = make_library(tmp_path)

    any_matches = filter_source_assets(
        library, collections=("first", "second"), collection_mode="any"
    )
    all_matches = filter_source_assets(
        library, collections=("first", "second"), collection_mode="all"
    )

    assert {asset.filename for asset in any_matches} == {"one.png", "two.png", "both.png"}
    assert {asset.filename for asset in all_matches} == {"both.png"}


def test_primary_and_additional_collections_intersect_with_tags(tmp_path: Path) -> None:
    library = make_library(tmp_path)
    both = next(asset for asset in library.assets.values() if asset.filename == "both.png")
    both.tags = ["night"]

    selected = filter_source_assets(
        library,
        collection="first",
        collections=("second",),
        collection_mode="all",
        tags=("night",),
    )

    assert [asset.filename for asset in selected] == ["both.png"]


def test_single_collection_argument_remains_compatible(tmp_path: Path) -> None:
    library = make_library(tmp_path)

    selected = filter_source_assets(library, collection="first")

    assert {asset.filename for asset in selected} == {"one.png", "both.png"}


@pytest.mark.parametrize("mode", ["invalid", "", None])
def test_invalid_collection_match_mode_is_rejected(tmp_path: Path, mode) -> None:
    library = make_library(tmp_path)

    with pytest.raises(ValueError, match="collection_mode"):
        filter_source_assets(library, collections=("first",), collection_mode=mode)
