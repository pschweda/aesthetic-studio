from __future__ import annotations

import os

import pytest

from aesthetic_studio.source_finder.app import parse_launch_arguments


def test_local_folder_launch_flag_is_removed_before_qt_receives_arguments() -> None:
    local_folder, qt_arguments = parse_launch_arguments(
        ["asset-source-finder", "--local-folder", "--platform", "offscreen"]
    )

    assert local_folder is True
    assert qt_arguments == ["asset-source-finder", "--platform", "offscreen"]


def test_default_launch_keeps_url_tab_and_qt_arguments() -> None:
    local_folder, qt_arguments = parse_launch_arguments(
        ["asset-source-finder", "--platform", "offscreen"]
    )

    assert local_folder is False
    assert qt_arguments == ["asset-source-finder", "--platform", "offscreen"]


def test_source_finder_window_opens_requested_tab() -> None:
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    qt_widgets = pytest.importorskip("PySide6.QtWidgets")
    from aesthetic_studio.source_finder.window import SourceFinderWindow

    application = qt_widgets.QApplication.instance() or qt_widgets.QApplication([])
    window = SourceFinderWindow(initial_tab="folder")

    assert window.tabs.currentWidget() is window.folder_tab

    window.close()
    application.processEvents()


def test_source_finder_window_rejects_unknown_initial_tab() -> None:
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    qt_widgets = pytest.importorskip("PySide6.QtWidgets")
    from aesthetic_studio.source_finder.window import SourceFinderWindow

    application = qt_widgets.QApplication.instance() or qt_widgets.QApplication([])
    with pytest.raises(ValueError, match="initial_tab"):
        SourceFinderWindow(initial_tab="unknown")
    application.processEvents()
