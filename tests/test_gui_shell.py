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



def test_leaving_text_saves_hook_style_to_render_library(application, tmp_path, monkeypatch):
    from aesthetic_studio.gui.main_window import MainWindow
    from aesthetic_studio.gui.text_overlay_panel import HOOK_STYLE_ROW_ID
    from aesthetic_studio.project.models import Timeline, TimelineItem, TimelineItemKind
    from aesthetic_studio.text.hooks import Hook, HookLibrary

    monkeypatch.chdir(tmp_path)
    window = MainWindow()
    window.project = Timeline(
        items=[TimelineItem("clip.png", TimelineItemKind.IMAGE, 0, 4)]
    )
    window._refresh_project_summary()
    hook = Hook("A hook with enough words to wrap")
    window.hooks_panel.library = HookLibrary([hook], [hook.hook_id], True)
    window.hooks_panel._persist()
    window.tabs.setCurrentWidget(window.text_panel)
    panel = window.text_panel
    assert panel.select_overlay(HOOK_STYLE_ROW_ID)
    panel.vertical_alignment.setCurrentIndex(panel.vertical_alignment.findData("top"))
    panel.margin_top.setValue(15)
    assert panel.preview._overlay.vertical_alignment == "top"

    # No explicit Save hook style click.
    window.tabs.setCurrentWidget(window.render_panel)
    assert window.tabs.currentWidget() is window.render_panel
    style = window.render_panel.hook_library.style
    assert style.vertical_alignment == "top"
    assert style.margin_top == 0.15
    assert HookLibrary.load(window.hooks_panel.path).style == style
    window.close()


def test_full_video_and_default_libraries_survive_restart(application, tmp_path, monkeypatch):
    from aesthetic_studio.gui.main_window import MainWindow
    from aesthetic_studio.gui.text_overlay_panel import HOOK_STYLE_ROW_ID
    from aesthetic_studio.media.library import MediaLibrary
    from aesthetic_studio.project.models import Timeline, TimelineItem, TimelineItemKind
    from aesthetic_studio.text.hooks import Hook, HookLibrary

    monkeypatch.chdir(tmp_path)
    media_path = tmp_path / "custom-media.json"
    MediaLibrary().save(media_path)
    hook_path = tmp_path / "custom-hooks.json"
    hook = Hook("A hook for the entire video")
    HookLibrary([hook], [hook.hook_id], False).save(hook_path)
    window = MainWindow()
    window.media_browser.library_path = media_path
    window.media_browser.reload_library()
    window.media_browser._set_current_library_as_default()
    window.hooks_panel.path = hook_path
    window.hooks_panel.library = HookLibrary.load(hook_path)
    window.hooks_panel._refresh()
    window.hooks_panel.library_changed.emit(window.hooks_panel.library)
    window.hooks_panel._set_current_library_as_default()
    assert window.hooks_panel.default_library_button.text() == "Startup default"
    assert window.media_browser.default_library_button.text() == "Startup default"
    assert "disabled" in window.render_panel.hook_note.text()
    window.render_panel.include_hooks.setChecked(True)
    assert window.hooks_panel.enabled.isChecked()
    assert HookLibrary.load(hook_path).enabled
    assert "full video" in window.render_panel.hook_note.text()
    window.close()

    restarted = MainWindow()
    assert restarted.media_browser.library_path == media_path
    assert restarted.generation_panel.library_path == media_path
    assert restarted.render_panel.library_path == media_path
    assert restarted.hooks_panel.path == hook_path
    assert restarted.render_panel.hook_library.enabled
    restarted.project = Timeline(
        items=[TimelineItem("clip.png", TimelineItemKind.IMAGE, 0, 15)]
    )
    restarted._refresh_project_summary()
    restarted.tabs.setCurrentWidget(restarted.text_panel)
    panel = restarted.text_panel
    assert panel.select_overlay(HOOK_STYLE_ROW_ID)
    assert not panel.duration.isEnabled()
    panel.preview_time.setValue(12)
    assert panel.preview._overlay is not None
    assert panel.preview._overlay.end_seconds == 15
    restarted.tabs.setCurrentWidget(restarted.hooks_panel)
    restarted.hooks_panel.full_video.setChecked(False)
    assert HookLibrary.load(hook_path).full_video is False
    restarted.tabs.setCurrentWidget(panel)
    assert panel.select_overlay(HOOK_STYLE_ROW_ID)
    assert panel.duration.isEnabled()
    panel.preview_time.setValue(12)
    assert panel.preview._overlay is None
    restarted.close()


def test_publishing_filters_and_confirmation_summary(application, tmp_path):
    from datetime import UTC, datetime, timedelta

    from aesthetic_studio.gui.publishing_panel import PublishingPanel

    panel = PublishingPanel(queue_path=tmp_path / "publishing.sqlite3")
    release = (datetime.now(UTC) + timedelta(days=2)).isoformat()
    video = tmp_path / "video.mp4"
    video.touch()
    panel.queue.add([
        ("ig", "Release", str(video), "Instagram", release, "Caption"),
        ("yt", "Release", str(video), "YouTube", release, "Caption"),
        ("tt", "Release", str(video), "TikTok", release, "Caption"),
    ])
    panel.refresh()
    assert "0/3" in panel.summary.text()
    panel.platform_filter.setCurrentText("Native (IG/TikTok)")
    panel.select_visible()
    assert {post.platform for post in panel.selected_posts()} == {"Instagram", "TikTok"}
    panel.queue.start_manual("ig")
    panel.queue.confirm_manual("ig", "nuv.paul")
    panel.refresh()
    assert "1/3" in panel.summary.text()
    assert not panel.queue.get("tt").handed_off
    panel.close()
