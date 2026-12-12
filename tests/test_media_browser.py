"""Tests for desktop media-library search, tags and collections."""

from __future__ import annotations

import os
from pathlib import Path

import pytest
from PIL import Image

from aesthetic_studio.media.library import MediaLibrary
from aesthetic_studio.media.probe import probe_media

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
widgets = pytest.importorskip("PySide6.QtWidgets")
QApplication = widgets.QApplication


@pytest.fixture
def application():
    return QApplication.instance() or QApplication([])


def _make_library(tmp_path: Path) -> tuple[Path, Path]:
    media_dir = tmp_path / "media"
    media_dir.mkdir()
    assets = []
    for filename in ("night-sky.png", "daylight.png"):
        path = media_dir / filename
        Image.new("RGB", (80, 45)).save(path)
        assets.append(probe_media(path))
    assets[0].tags = ["night", "ambient"]
    assets[0].category = "Nature"
    library_path = tmp_path / "library.json"
    library = MediaLibrary()
    library.add_assets(assets)
    library.create_collection("Night scenes", collection_id="night")
    library.add_assets_to_collection("night", [assets[0].asset_id])
    library.save(library_path)
    return library_path, tmp_path / "thumbnails"


def test_media_browser_combines_category_and_availability_filters(
    application, tmp_path: Path
) -> None:
    from aesthetic_studio.gui.media_browser import MediaLibraryBrowser

    library_path, thumbnails = _make_library(tmp_path)
    library = MediaLibrary.load(library_path)
    nature_asset = next(
        asset for asset in library.assets.values() if asset.category == "Nature"
    )
    nature_asset.enabled = False
    library.save(library_path)

    browser = MediaLibraryBrowser(library_path, thumbnails)
    browser.category_filter_combo.setCurrentIndex(
        browser.category_filter_combo.findData("Nature")
    )
    browser.availability_filter_combo.setCurrentIndex(
        browser.availability_filter_combo.findData("disabled")
    )

    assert browser.asset_list.count() == 1
    assert "night-sky.png" in browser.asset_list.item(0).text()

    browser.availability_filter_combo.setCurrentIndex(
        browser.availability_filter_combo.findData("enabled")
    )
    assert browser.asset_list.count() == 0
    browser.close()


def test_media_browser_filters_multiple_collections_with_any_or_all_matching(
    application, tmp_path: Path
) -> None:
    from aesthetic_studio.gui.media_browser import MediaLibraryBrowser

    library_path, thumbnails = _make_library(tmp_path)
    library = MediaLibrary.load(library_path)
    daylight = next(
        asset for asset in library.assets.values() if asset.filename == "daylight.png"
    )
    library.create_collection("Day scenes", collection_id="day")
    library.add_assets_to_collection("day", [daylight.asset_id])
    library.save(library_path)

    browser = MediaLibraryBrowser(library_path, thumbnails)
    for index in range(browser.collection_filter_list.count()):
        item = browser.collection_filter_list.item(index)
        item.setCheckState(
            __import__("PySide6.QtCore", fromlist=["Qt"]).Qt.CheckState.Checked
        )
    browser.collection_match_mode.setCurrentIndex(
        browser.collection_match_mode.findData("any")
    )
    assert browser.asset_list.count() == 2

    browser.collection_match_mode.setCurrentIndex(
        browser.collection_match_mode.findData("all")
    )
    assert browser.asset_list.count() == 0
    browser.close()


def test_media_browser_searches_combined_asset_metadata(application, tmp_path: Path) -> None:
    from aesthetic_studio.gui.media_browser import MediaLibraryBrowser

    library_path, thumbnails = _make_library(tmp_path)
    library = MediaLibrary.load(library_path)
    nature_asset = next(
        asset for asset in library.assets.values() if asset.category == "Nature"
    )
    nature_asset.image_mode = "RGB"
    library.save(library_path)
    browser = MediaLibraryBrowser(library_path, thumbnails)

    browser.search_input.setText("night-sky.png nature ambient 80 rgb")
    assert browser.asset_list.count() == 1
    assert "night-sky.png" in browser.asset_list.item(0).text()

    browser.search_input.setText("night-sky.png 1920 h264")
    assert browser.asset_list.count() == 0
    browser.close()


def test_media_browser_filters_by_filename_and_tag(application, tmp_path: Path) -> None:
    from aesthetic_studio.gui.media_browser import MediaLibraryBrowser

    library_path, thumbnails = _make_library(tmp_path)
    browser = MediaLibraryBrowser(library_path, thumbnails)

    assert browser.asset_list.count() == 2
    browser.search_input.setText("NIGHT")
    assert browser.asset_list.count() == 1
    assert "night-sky.png" in browser.asset_list.item(0).text()

    browser.search_input.clear()
    browser.search_input.setText("ambient")
    assert browser.asset_list.count() == 1
    browser.search_input.setText("nature")
    assert browser.asset_list.count() == 1
    browser.close()


def test_media_browser_saves_normalized_tags_for_selected_asset(
    application, tmp_path: Path
) -> None:
    from aesthetic_studio.gui.media_browser import MediaLibraryBrowser

    library_path, thumbnails = _make_library(tmp_path)
    browser = MediaLibraryBrowser(library_path, thumbnails)

    selected = next(
        browser.asset_list.item(row)
        for row in range(browser.asset_list.count())
        if "night-sky.png" in browser.asset_list.item(row).text()
    )
    browser.asset_list.setCurrentItem(selected)
    assert browser.tag_input.isEnabled()
    assert browser.tag_input.text() == "night, ambient"

    browser.tag_input.setText(" Dreamy, night, DREAMY, , cinematic ")
    browser.save_tags_button.click()

    restored = MediaLibrary.load(library_path)
    asset = next(
        asset for asset in restored.assets.values()
        if asset.filename == "night-sky.png"
    )
    assert asset.tags == ["Dreamy", "night", "cinematic"]
    assert "Tags: Dreamy, night, cinematic" in next(
        browser.asset_list.item(row).text()
        for row in range(browser.asset_list.count())
        if "night-sky.png" in browser.asset_list.item(row).text()
    )
    browser.close()


def test_media_browser_edits_and_persists_selection_weight(
    application, tmp_path: Path
) -> None:
    from aesthetic_studio.gui.media_browser import MediaLibraryBrowser

    library_path, thumbnails = _make_library(tmp_path)
    browser = MediaLibraryBrowser(library_path, thumbnails)
    selected = next(
        browser.asset_list.item(row)
        for row in range(browser.asset_list.count())
        if "night-sky.png" in browser.asset_list.item(row).text()
    )
    browser.asset_list.setCurrentItem(selected)

    assert browser.selection_weight_spin.isEnabled()
    assert browser.selection_weight_spin.value() == 1.0
    browser.selection_weight_spin.setValue(2.75)
    browser.save_weight_button.click()

    restored = MediaLibrary.load(library_path)
    asset = next(
        item for item in restored.assets.values()
        if item.filename == "night-sky.png"
    )
    assert asset.selection_weight == pytest.approx(2.75)
    assert "Weight 2.75" in next(
        browser.asset_list.item(row).text()
        for row in range(browser.asset_list.count())
        if "night-sky.png" in browser.asset_list.item(row).text()
    )
    browser.close()


def test_media_browser_applies_weight_to_multiple_selected_assets(
    application, tmp_path: Path
) -> None:
    from aesthetic_studio.gui.media_browser import MediaLibraryBrowser

    library_path, thumbnails = _make_library(tmp_path)
    library = MediaLibrary.load(library_path)
    third_path = tmp_path / "media" / "sunset.png"
    Image.new("RGB", (80, 45)).save(third_path)
    third_asset = probe_media(third_path)
    library.add_assets([third_asset])
    library.save(library_path)

    browser = MediaLibraryBrowser(library_path, thumbnails)
    items = {
        browser.asset_list.item(row).text().splitlines()[0]: browser.asset_list.item(row)
        for row in range(browser.asset_list.count())
    }
    first = items["night-sky.png"]
    second = items["daylight.png"]
    browser.asset_list.setCurrentItem(first)
    second.setSelected(True)

    assert browser.apply_weight_button.isEnabled()
    browser.selection_weight_spin.setValue(4.5)
    browser.apply_weight_button.click()

    restored = MediaLibrary.load(library_path)
    weights = {asset.filename: asset.selection_weight for asset in restored.assets.values()}
    assert weights["night-sky.png"] == pytest.approx(4.5)
    assert weights["daylight.png"] == pytest.approx(4.5)
    assert weights["sunset.png"] == pytest.approx(1.0)
    assert "2 selected asset(s)" in browser.status_label.text()
    browser.close()


def test_collection_filter_and_membership_actions(application, tmp_path: Path, monkeypatch) -> None:
    from aesthetic_studio.gui.media_browser import MediaLibraryBrowser

    library_path, thumbnails = _make_library(tmp_path)
    browser = MediaLibraryBrowser(library_path, thumbnails)

    assert browser.collection_combo.count() == 2
    browser.collection_combo.setCurrentIndex(
        browser.collection_combo.findData("night")
    )
    assert browser.asset_list.count() == 1
    assert "night-sky.png" in browser.asset_list.item(0).text()

    browser.collection_combo.setCurrentIndex(0)
    from PySide6.QtWidgets import QInputDialog
    monkeypatch.setattr(QInputDialog, "getItem", lambda *args, **kwargs: ("Night scenes", True))
    browser.asset_list.setCurrentItem(browser.asset_list.item(0))
    browser.add_to_collection_button.click()

    restored = MediaLibrary.load(library_path)
    collection = restored.collections["night"]
    assert len(collection.asset_ids) == 2

    browser.collection_combo.setCurrentIndex(browser.collection_combo.findData("night"))
    target = next(
        browser.asset_list.item(row)
        for row in range(browser.asset_list.count())
        if "daylight.png" in browser.asset_list.item(row).text()
    )
    browser.asset_list.setCurrentItem(target)
    browser.remove_from_collection_button.click()

    restored = MediaLibrary.load(library_path)
    assert len(restored.collections["night"].asset_ids) == 1
    browser.close()


def test_collection_management_actions_persist(application, tmp_path: Path, monkeypatch) -> None:
    from PySide6.QtWidgets import QInputDialog

    from aesthetic_studio.gui.media_browser import MediaLibraryBrowser

    library_path, thumbnails = _make_library(tmp_path)
    browser = MediaLibraryBrowser(library_path, thumbnails)

    monkeypatch.setattr(
        QInputDialog,
        "getText",
        lambda *args, **kwargs: ("Dreamy", True),
    )
    browser.create_collection_button.click()
    restored = MediaLibrary.load(library_path)
    assert any(item.name == "Dreamy" for item in restored.collections.values())

    browser.collection_combo.setCurrentIndex(browser.collection_combo.findData("night"))
    monkeypatch.setattr(
        QInputDialog,
        "getText",
        lambda *args, **kwargs: ("Nocturnal", True),
    )
    browser.rename_collection_button.click()
    restored = MediaLibrary.load(library_path)
    assert restored.collections["night"].name == "Nocturnal"
    browser.close()


def test_media_browser_edits_and_persists_asset_category(application, tmp_path: Path) -> None:
    from aesthetic_studio.gui.media_browser import MediaLibraryBrowser

    library_path, thumbnails = _make_library(tmp_path)
    browser = MediaLibraryBrowser(library_path, thumbnails)
    selected = next(
        browser.asset_list.item(row)
        for row in range(browser.asset_list.count())
        if "night-sky.png" in browser.asset_list.item(row).text()
    )
    browser.asset_list.setCurrentItem(selected)

    assert browser.category_input.isEnabled()
    assert browser.category_input.text() == "Nature"
    browser.category_input.setText("  Dreamy Nature  ")
    browser.save_category_button.click()

    restored = MediaLibrary.load(library_path)
    asset = next(item for item in restored.assets.values() if item.filename == "night-sky.png")
    assert asset.category == "Dreamy Nature"
    assert "Category: Dreamy Nature" in next(
        browser.asset_list.item(row).text()
        for row in range(browser.asset_list.count())
        if "night-sky.png" in browser.asset_list.item(row).text()
    )
    browser.close()


def test_media_browser_applies_category_to_multiple_selected_assets(
    application, tmp_path: Path
) -> None:
    from aesthetic_studio.gui.media_browser import MediaLibraryBrowser

    library_path, thumbnails = _make_library(tmp_path)
    browser = MediaLibraryBrowser(library_path, thumbnails)
    items = {
        browser.asset_list.item(row).text().splitlines()[0]: browser.asset_list.item(row)
        for row in range(browser.asset_list.count())
    }
    browser.asset_list.setCurrentItem(items["night-sky.png"])
    items["daylight.png"].setSelected(True)

    assert browser.apply_category_button.isEnabled()
    browser.category_input.setText("Atmospheric")
    browser.apply_category_button.click()

    restored = MediaLibrary.load(library_path)
    assert {asset.category for asset in restored.assets.values()} == {"Atmospheric"}
    assert "2 selected asset(s)" in browser.status_label.text()
    browser.close()


def test_save_library_copy_uses_dedicated_folder_and_sets_default(
    application, tmp_path: Path, monkeypatch
) -> None:
    from PySide6.QtWidgets import QInputDialog

    from aesthetic_studio.gui import media_browser as media_browser_module
    from aesthetic_studio.gui.media_browser import MediaLibraryBrowser
    from aesthetic_studio.media import library as library_module

    library_path, thumbnails = _make_library(tmp_path)
    monkeypatch.setattr(
        media_browser_module, "MEDIA_LIBRARY_DIRECTORY", tmp_path / "libraries"
    )
    monkeypatch.setattr(
        library_module, "MEDIA_LIBRARY_SETTINGS_PATH", tmp_path / "settings.json"
    )
    monkeypatch.setattr(
        QInputDialog, "getText", lambda *args, **kwargs: ("Dreamy Scenes", True)
    )
    browser = MediaLibraryBrowser(library_path, thumbnails)

    browser._save_library_copy()

    saved = tmp_path / "libraries" / "dreamy-scenes.json"
    assert saved.is_file()
    assert len(MediaLibrary.load(saved).assets) == 2
    assert browser.library_path == saved
    assert library_module.get_default_media_library_path() == saved
    browser.close()


def test_set_current_library_as_default_persists_selection(
    application, tmp_path: Path, monkeypatch
) -> None:
    from aesthetic_studio.gui.media_browser import MediaLibraryBrowser
    from aesthetic_studio.media import library as library_module

    library_path, thumbnails = _make_library(tmp_path)
    settings_path = tmp_path / "settings.json"
    monkeypatch.setattr(library_module, "MEDIA_LIBRARY_SETTINGS_PATH", settings_path)
    browser = MediaLibraryBrowser(library_path, thumbnails)

    browser._set_current_library_as_default()

    assert library_module.get_default_media_library_path() == library_path
    browser.close()
