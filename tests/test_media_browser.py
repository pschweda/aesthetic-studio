"""Tests for desktop media-library tag management and search."""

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
    library_path = tmp_path / "library.json"
    library = MediaLibrary()
    library.add_assets(assets)
    library.save(library_path)
    return library_path, tmp_path / "thumbnails"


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
    assert "night-sky.png" in browser.asset_list.item(0).text()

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
