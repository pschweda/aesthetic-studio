"""Regression tests for the responsive desktop application shell."""

from __future__ import annotations

import os

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
widgets = pytest.importorskip("PySide6.QtWidgets")
QApplication = widgets.QApplication



@pytest.fixture
def application():
    return QApplication.instance() or QApplication([])


def test_main_window_uses_sidebar_navigation_for_existing_workspaces(application) -> None:
    from aesthetic_studio.gui.main_window import MainWindow

    window = MainWindow()

    assert window.navigation_list.count() == 8
    assert window.tabs.count() == 9
    assert window.tabs.tabBar().isHidden()
    assert window.navigation_list.currentRow() == 0
    assert window.tabs.currentWidget() is window.audio_sync_panel
    assert window.active_workspace_label.text() == "MUSIC"

    window.navigation_list.setCurrentRow(5)
    assert window.tabs.currentWidget() is window.timeline_panel
    assert window.active_workspace_label.text() == "TIMELINE"

    window.tabs.setCurrentWidget(window.lyrics_panel)
    assert window.navigation_list.currentRow() == 2
    assert window.active_workspace_label.text() == "LYRICS"

    window.toggle_navigation()
    assert window.sidebar.isHidden()
    assert window.navigation_toggle.text() == "Show navigation"
    assert window.tabs.currentWidget() is window.lyrics_panel

    window.toggle_navigation()
    assert not window.sidebar.isHidden()
    assert window.navigation_toggle.text() == "Hide navigation"

    window.navigation_list.setCurrentRow(7)
    assert window.tabs.currentWidget() is window.publishing_panel
    assert window.active_workspace_label.text() == "PUBLISHING"

    window.navigation_list.setCurrentRow(3)
    assert window.tabs.currentWidget() is window.hooks_panel
    assert window.active_workspace_label.text() == "HOOKS"
    assert [window.navigation_list.item(i).text() for i in range(8)] == [
        "Music", "Generate", "Lyrics", "Hooks", "Text", "Timeline", "Render", "Publishing",
    ]
    window.media_library_button.click()
    assert window.tabs.currentWidget() is window.media_browser
    assert window.navigation_list.currentRow() == -1
    assert window.media_library_button.isChecked()

    window.close()


def test_shell_uses_responsive_layout_and_centralized_theme(application) -> None:
    from aesthetic_studio.gui.main_window import MainWindow
    from aesthetic_studio.gui.theme import APP_STYLESHEET

    window = MainWindow()

    assert window.minimumWidth() < 900
    assert window.minimumHeight() < 640
    assert "QFrame#sidebar" in APP_STYLESHEET
    assert "QListWidget#workspaceNavigation" in APP_STYLESHEET
    assert "QLabel#workspaceContext" in APP_STYLESHEET
    assert "QPushButton#navigationToggle" in APP_STYLESHEET
    assert window.save_button.isEnabled()

    window.close()

