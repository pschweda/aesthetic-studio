"""Main window for the Aesthetic Studio desktop application."""

from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtGui import QAction
from PySide6.QtWidgets import (
    QAbstractScrollArea,
    QFileDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QListWidget,
    QListWidgetItem,
    QMainWindow,
    QMessageBox,
    QPushButton,
    QScrollArea,
    QStyle,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from aesthetic_studio.gui.audio_sync_panel import AudioSyncEventEditorPanel
from aesthetic_studio.gui.generation_panel import GenerationSettingsPanel
from aesthetic_studio.gui.hooks_panel import HookLibraryPanel
from aesthetic_studio.gui.lyrics_panel import LyricsEditorPanel
from aesthetic_studio.gui.media_browser import MediaLibraryBrowser
from aesthetic_studio.gui.publishing_panel import PublishingPanel
from aesthetic_studio.gui.render_panel import RenderSettingsPanel
from aesthetic_studio.gui.text_overlay_panel import TextOverlayEditorPanel
from aesthetic_studio.gui.theme import APP_STYLESHEET
from aesthetic_studio.gui.timeline_panel import TimelineEditorPanel
from aesthetic_studio.project.models import Timeline, TimelineFileError, TimelineValidationError
from aesthetic_studio.text.lyric_overlays import GENERATED_LYRIC_OVERLAY_PREFIX


class MainWindow(QMainWindow):
    """Desktop workspace for projects, media browsing and sequence generation."""

    def __init__(self) -> None:
        super().__init__()
        self.project = Timeline()
        self.project_path: Path | None = None
        self._dirty = False

        self.setMinimumSize(760, 560)
        self.resize(1280, 820)
        self.setStyleSheet(APP_STYLESHEET)
        self._create_actions()
        self._create_layout()
        self._refresh_project_summary()

    def _create_actions(self) -> None:
        file_menu = self.menuBar().addMenu("&File")

        new_action = QAction("&New project", self)
        new_action.setShortcut("Ctrl+N")
        new_action.triggered.connect(self.new_project)
        file_menu.addAction(new_action)

        open_action = QAction("&Open project…", self)
        open_action.setShortcut("Ctrl+O")
        open_action.triggered.connect(self._open_project_dialog)
        file_menu.addAction(open_action)

        file_menu.addSeparator()

        save_action = QAction("&Save", self)
        save_action.setShortcut("Ctrl+S")
        save_action.triggered.connect(self._save_project)
        file_menu.addAction(save_action)

        save_as_action = QAction("Save &as…", self)
        save_as_action.setShortcut("Ctrl+Shift+S")
        save_as_action.triggered.connect(self._save_project_as)
        file_menu.addAction(save_as_action)

        file_menu.addSeparator()
        exit_action = QAction("E&xit", self)
        exit_action.setShortcut("Alt+F4")
        exit_action.triggered.connect(self.close)
        file_menu.addAction(exit_action)

    def _create_layout(self) -> None:
        """Build the responsive application shell around the existing editor panels."""
        shell = QWidget(self)
        shell.setObjectName("appShell")
        root = QHBoxLayout(shell)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)

        self.sidebar = QFrame(shell)
        self.sidebar.setObjectName("sidebar")
        self.sidebar.setMinimumWidth(168)
        self.sidebar.setMaximumWidth(224)
        sidebar_layout = QVBoxLayout(self.sidebar)
        sidebar_layout.setContentsMargins(16, 22, 12, 18)
        sidebar_layout.setSpacing(16)

        brand_row = QHBoxLayout()
        brand_row.setSpacing(10)
        brand_mark = QLabel("A", self.sidebar)
        brand_mark.setObjectName("brandMark")
        brand_mark.setAlignment(Qt.AlignmentFlag.AlignCenter)
        brand_row.addWidget(brand_mark)
        brand_copy = QVBoxLayout()
        brand_copy.setSpacing(1)
        brand_name = QLabel("Aesthetic Studio", self.sidebar)
        brand_name.setObjectName("brandName")
        brand_copy.addWidget(brand_name)
        brand_subtitle = QLabel("CREATIVE WORKSPACE", self.sidebar)
        brand_subtitle.setObjectName("brandSubtitle")
        brand_copy.addWidget(brand_subtitle)
        brand_row.addLayout(brand_copy, 1)
        sidebar_layout.addLayout(brand_row)

        navigation_label = QLabel("WORKSPACES", self.sidebar)
        navigation_label.setObjectName("navigationLabel")
        sidebar_layout.addWidget(navigation_label)

        self.navigation_list = QListWidget(self.sidebar)
        self.navigation_list.setObjectName("workspaceNavigation")
        self.navigation_list.setSpacing(4)
        self.navigation_list.setUniformItemSizes(True)
        self.navigation_list.setFrameShape(QFrame.Shape.NoFrame)
        sidebar_layout.addWidget(self.navigation_list, 1)

        sidebar_footer = QLabel("DESIGNED FOR THE CREATIVE PROCESS", self.sidebar)
        sidebar_footer.setObjectName("sidebarFooter")
        sidebar_footer.setWordWrap(True)
        sidebar_layout.addWidget(sidebar_footer)

        workspace = QWidget(shell)
        workspace.setObjectName("workspace")
        workspace_layout = QVBoxLayout(workspace)
        workspace_layout.setContentsMargins(24, 20, 24, 18)
        workspace_layout.setSpacing(16)

        project_header = QFrame(workspace)
        project_header.setObjectName("projectHeader")
        header_layout = QVBoxLayout(project_header)
        header_layout.setContentsMargins(0, 0, 0, 14)
        header_layout.setSpacing(7)

        header_top = QHBoxLayout()
        header_top.setSpacing(12)
        self.navigation_toggle = QPushButton("Hide navigation", project_header)
        self.navigation_toggle.setObjectName("navigationToggle")
        self.navigation_toggle.setToolTip(
            "Collapse or restore the workspace navigation sidebar."
        )
        self.navigation_toggle.clicked.connect(self.toggle_navigation)
        header_top.addWidget(self.navigation_toggle, 0, Qt.AlignmentFlag.AlignVCenter)
        project_copy = QVBoxLayout()
        project_copy.setSpacing(3)
        eyebrow = QLabel("CURRENT PROJECT", project_header)
        eyebrow.setObjectName("eyebrow")
        project_copy.addWidget(eyebrow)
        self.project_heading = QLabel(project_header)
        self.project_heading.setObjectName("projectHeading")
        project_copy.addWidget(self.project_heading)
        header_top.addLayout(project_copy, 1)

        self.active_workspace_label = QLabel("MUSIC", project_header)
        self.active_workspace_label.setObjectName("workspaceContext")
        self.active_workspace_label.setAlignment(
            Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter
        )
        header_top.addWidget(self.active_workspace_label, 0, Qt.AlignmentFlag.AlignVCenter)

        self.save_button = QPushButton("Save project", project_header)
        self.save_button.setObjectName("primaryAction")
        self.save_button.clicked.connect(self._save_project)
        header_top.addWidget(self.save_button, 0, Qt.AlignmentFlag.AlignVCenter)
        header_layout.addLayout(header_top)

        self.project_summary = QLabel(project_header)
        self.project_summary.setObjectName("projectSummary")
        self.project_summary.setWordWrap(True)
        header_layout.addWidget(self.project_summary)
        workspace_layout.addWidget(project_header)

        self.tabs = QTabWidget(workspace)
        self.tabs.setObjectName("workspacePages")
        self.tabs.tabBar().hide()
        self.tabs.setDocumentMode(True)

        self.media_browser = MediaLibraryBrowser(parent=self.tabs)
        self.generation_panel = GenerationSettingsPanel(
            library_path=self.media_browser.library_path,
            parent=self.tabs,
        )
        self.audio_sync_panel = AudioSyncEventEditorPanel(parent=self.tabs)
        self.timeline_panel = TimelineEditorPanel(parent=self.tabs)
        self.text_panel = TextOverlayEditorPanel(
            parent=self.tabs,
            thumbnail_dir=self.media_browser.thumbnail_dir,
        )
        self.lyrics_panel = LyricsEditorPanel(parent=self.tabs)
        self.render_panel = RenderSettingsPanel(
            parent=self.tabs,
            library_path=self.media_browser.library_path,
        )
        self.render_panel.project_settings_changed.connect(
            self._on_render_settings_changed
        )
        self.media_browser.library_path_changed.connect(
            self._update_generation_library_path
        )
        self.media_browser.library_path_changed.connect(
            self._update_render_library_path
        )
        self.generation_panel.timeline_generated.connect(self._on_timeline_generated)
        self.generation_panel.soundtrack_changed.connect(
            self.audio_sync_panel.set_source_audio
        )
        self.audio_sync_panel.soundtrack_changed.connect(self.generation_panel.music_path.setText)
        self.audio_sync_panel.trim_pending_changed.connect(
            self.generation_panel.set_music_confirmation_required
        )
        self.audio_sync_panel.selection_confirmed.connect(
            lambda: self.generation_panel.duration.setValue(0)
        )
        self.audio_sync_panel.analysis_saved.connect(
            self.generation_panel.set_analysis_path
        )
        self.audio_sync_panel.set_source_audio(self.generation_panel.music_path.text())
        self.timeline_panel.timeline_changed.connect(self._on_timeline_changed)
        self.timeline_panel.text_overlay_selected.connect(
            self._select_text_overlay_from_timeline
        )
        self.timeline_panel.preview_seek_requested.connect(self.render_panel.seek_preview)
        self.render_panel.preview_position_changed.connect(
            self.timeline_panel.set_playhead_seconds
        )
        self.text_panel.timeline_changed.connect(self._on_timeline_changed)
        self.lyrics_panel.timeline_changed.connect(self._on_timeline_changed)
        self.text_panel.overlay_focus_requested.connect(
            self.timeline_panel.focus_text_overlay
        )
        self.lyrics_panel.overlay_focus_requested.connect(
            self.timeline_panel.focus_text_overlay
        )

        self.hooks_panel = HookLibraryPanel(parent=self.tabs)
        self.hooks_panel.library_changed.connect(self.render_panel.set_hook_library)
        self.render_panel.hooks_enabled_changed.connect(self.hooks_panel.set_hooks_enabled)
        self.hooks_panel.library_changed.connect(self.text_panel.set_hook_library)
        self.text_panel.hook_style_changed.connect(self.hooks_panel.set_hook_style)
        self.text_panel.hook_effects_changed.connect(self.hooks_panel.set_hook_effects)
        self.render_panel.set_hook_library(self.hooks_panel.library)
        self.text_panel.set_hook_library(self.hooks_panel.library)
        self.publishing_panel = PublishingPanel(parent=self.tabs)
        navigation = (
            ("Music", self.audio_sync_panel, QStyle.StandardPixmap.SP_MediaVolume),
            ("Generate", self.generation_panel, QStyle.StandardPixmap.SP_ComputerIcon),
            ("Lyrics", self.lyrics_panel, QStyle.StandardPixmap.SP_FileDialogInfoView),
            ("Hooks", self.hooks_panel, QStyle.StandardPixmap.SP_FileDialogContentsView),
            ("Text", self.text_panel, QStyle.StandardPixmap.SP_FileDialogContentsView),
            ("Timeline", self.timeline_panel, QStyle.StandardPixmap.SP_FileDialogDetailedView),
            ("Render", self.render_panel, QStyle.StandardPixmap.SP_MediaPlay),
            ("Publishing", self.publishing_panel, QStyle.StandardPixmap.SP_FileDialogListView),
        )
        style = self.style()
        for label, panel, icon_name in navigation:
            self.tabs.addTab(panel, label)
            item = QListWidgetItem(style.standardIcon(icon_name), label)
            item.setToolTip(f"Open {label.lower()} workspace")
            self.navigation_list.addItem(item)

        self.media_tab_index = self.tabs.addTab(self.media_browser, "Media library")
        self.media_library_button = QPushButton(
            style.standardIcon(QStyle.StandardPixmap.SP_DirOpenIcon), "Media library", self.sidebar
        )
        self.media_library_button.setCheckable(True)
        self.media_library_button.clicked.connect(self._open_media_library)
        sidebar_layout.insertWidget(sidebar_layout.count() - 1, self.media_library_button)
        self.navigation_list.currentRowChanged.connect(
            lambda row: self.tabs.setCurrentIndex(row) if row >= 0 else None
        )
        self.tabs.currentChanged.connect(self._sync_navigation)
        self.navigation_list.setCurrentRow(0)
        workspace_layout.addWidget(self.tabs, 1)

        root.addWidget(self.sidebar)
        root.addWidget(workspace, 1)
        self.setCentralWidget(shell)
        self.statusBar().showMessage("Ready")

    def primary_scroll_area(self) -> QAbstractScrollArea | None:
        """Return the active workspace's main wheel target, even over its header."""
        current = self.tabs.currentWidget()
        if current is None:
            return None
        outer = current.findChild(
            QScrollArea, options=Qt.FindChildOption.FindDirectChildrenOnly
        )
        if outer is not None:
            return outer
        # These workspaces have a primary list/canvas rather than a wrapping
        # scroll area. Smaller lists and tables still win when hovered.
        if current is self.hooks_panel:
            return self.hooks_panel.list
        if current is self.media_browser:
            return self.media_browser.asset_list
        if current is self.timeline_panel:
            return self.timeline_panel.timeline_scroll
        if current is self.publishing_panel:
            return self.publishing_panel.table
        return None

    def toggle_navigation(self) -> None:
        """Collapse or restore workspace navigation without changing the active page."""
        collapsed = not self.sidebar.isHidden()
        self.sidebar.setHidden(collapsed)
        self.navigation_toggle.setText(
            "Show navigation" if collapsed else "Hide navigation"
        )
        self.navigation_toggle.setToolTip(
            "Restore the workspace navigation sidebar."
            if collapsed
            else "Collapse the workspace navigation sidebar."
        )

    def _open_media_library(self) -> None:
        self.tabs.setCurrentIndex(self.media_tab_index)
        self.media_library_button.setChecked(True)

    def _sync_navigation(self, index: int) -> None:
        """Keep the sidebar selection and workspace context aligned with the page."""
        current = self.tabs.widget(index)
        if (
            getattr(self, "_last_workspace", None) is self.text_panel
            and current is not self.text_panel
        ):
            if not self.text_panel.commit_hook_style():
                self.tabs.setCurrentWidget(self.text_panel)
                return
        self._last_workspace = current
        if 0 <= index < self.tabs.count():
            self.active_workspace_label.setText(self.tabs.tabText(index).upper())
        is_media = index == self.media_tab_index
        self.media_library_button.setChecked(is_media)
        self.navigation_list.blockSignals(True)
        self.navigation_list.setCurrentRow(-1 if is_media else index)
        self.navigation_list.blockSignals(False)

    def _select_text_overlay_from_timeline(self, overlay_id: str) -> None:
        """Open the editor that owns the clicked timeline text or lyric overlay."""
        if overlay_id.startswith(GENERATED_LYRIC_OVERLAY_PREFIX):
            word_id = overlay_id.removeprefix(GENERATED_LYRIC_OVERLAY_PREFIX)
            if self.lyrics_panel.select_word(word_id):
                self.tabs.setCurrentWidget(self.lyrics_panel)
                return
        if self.text_panel.select_overlay(overlay_id):
            self.tabs.setCurrentWidget(self.text_panel)

    def _update_generation_library_path(self, path: str) -> None:
        self.generation_panel.library_path = Path(path)

    def _update_render_library_path(self, path: str) -> None:
        self.render_panel.library_path = Path(path)

    def _on_timeline_generated(self, timeline: Timeline, path: str) -> None:
        self.project = timeline
        self.project_path = Path(path)
        self._dirty = False
        self._refresh_project_summary()
        self.statusBar().showMessage(f"Generated and saved {path}", 8000)

    def _on_render_settings_changed(self, timeline: Timeline) -> None:
        """Mark project render-setting edits as unsaved without resetting the panel."""
        self.project = timeline
        self._dirty = True
        self._update_project_labels()
        self._update_window_title()
        self.statusBar().showMessage(
            "Render settings changed; save the project to keep these edits."
        )

    def _on_timeline_changed(self, timeline: Timeline) -> None:
        self.project = timeline
        self._dirty = True
        self.render_panel.set_project(self.project, self.project_path)
        sender = self.sender()
        if sender is not self.timeline_panel:
            self.timeline_panel.set_timeline(self.project)
        if sender is not self.text_panel:
            self.text_panel.set_timeline(self.project)
        if sender is not self.lyrics_panel:
            self.lyrics_panel.set_timeline(self.project)
        self._update_project_labels()
        self._update_window_title()
        self.statusBar().showMessage("Timeline changed; save the project to keep these edits.")

    def _update_project_labels(self) -> None:
        lyric_count = len(self.project.lyrics.lines) if self.project.lyrics else 0
        self.project_heading.setText(self.project.name)
        self.project_summary.setText(
            f"{self.project.width} × {self.project.height} at "
            f"{self.project.frame_rate:g} fps\n"
            f"Duration: {self.project.duration_seconds:.2f} s  |  "
            f"Visual items: {len(self.project.items)}  |  "
            f"Audio tracks: {len(self.project.audio_tracks)}  |  "
            f"Text overlays: {len(self.project.text_overlays)}  |  "
            f"Lyrics: {lyric_count} line(s)"
        )

    def _refresh_project_summary(self) -> None:
        self.render_panel.set_project(self.project, self.project_path)
        self.timeline_panel.set_timeline(self.project)
        self.text_panel.set_timeline(self.project)
        self.lyrics_panel.set_timeline(self.project)
        self._update_project_labels()
        location = str(self.project_path) if self.project_path else "Not saved"
        self.statusBar().showMessage(f"Project: {location}")
        self._update_window_title()

    def _update_window_title(self) -> None:
        filename = self.project_path.name if self.project_path else "Untitled project"
        marker = " *" if self._dirty else ""
        self.setWindowTitle(f"{filename}{marker} — Aesthetic Studio")

    def new_project(self) -> None:
        if not self._confirm_discard_changes():
            return
        self.project = Timeline()
        self.project_path = None
        self._dirty = False
        self._refresh_project_summary()

    def load_project(self, path: str | Path) -> None:
        """Load a project from disk and make it the active project."""
        source = Path(path).expanduser()
        project = Timeline.load(source)
        self.project = project
        self.project_path = source.resolve()
        self._dirty = False
        self._refresh_project_summary()

    def save_project(self, path: str | Path | None = None) -> bool:
        """Save the active project; return False when the save dialog is cancelled."""
        destination = Path(path) if path is not None else self.project_path
        if destination is None:
            selected, _ = QFileDialog.getSaveFileName(
                self,
                "Save Aesthetic Studio project",
                "project.json",
                "Aesthetic Studio project (*.json)",
            )
            if not selected:
                return False
            destination = Path(selected)
        self.project.save(destination)
        self.project_path = destination.expanduser().resolve()
        self._dirty = False
        self._refresh_project_summary()
        self.statusBar().showMessage(f"Saved {self.project_path}", 5000)
        return True

    def _open_project_dialog(self) -> None:
        if not self._confirm_discard_changes():
            return
        selected, _ = QFileDialog.getOpenFileName(
            self,
            "Open Aesthetic Studio project",
            "",
            "Aesthetic Studio project (*.json);;All files (*)",
        )
        if not selected:
            return
        try:
            self.load_project(selected)
        except (TimelineFileError, TimelineValidationError) as exc:
            QMessageBox.critical(self, "Could not open project", str(exc))

    def _save_project(self) -> None:
        try:
            self.save_project()
        except TimelineFileError as exc:
            QMessageBox.critical(self, "Could not save project", str(exc))

    def _save_project_as(self) -> None:
        selected_path = self._ask_save_as_path()
        if selected_path is None:
            return
        try:
            self.save_project(selected_path)
        except TimelineFileError as exc:
            QMessageBox.critical(self, "Could not save project", str(exc))

    def _ask_save_as_path(self) -> Path | None:
        selected, _ = QFileDialog.getSaveFileName(
            self,
            "Save Aesthetic Studio project as",
            str(self.project_path) if self.project_path else "project.json",
            "Aesthetic Studio project (*.json)",
        )
        return Path(selected) if selected else None

    def _confirm_discard_changes(self) -> bool:
        if not self._dirty:
            return True
        answer = QMessageBox.question(
            self,
            "Unsaved changes",
            "This project has unsaved changes. Continue without saving?",
            QMessageBox.StandardButton.Discard | QMessageBox.StandardButton.Cancel,
            QMessageBox.StandardButton.Cancel,
        )
        return answer == QMessageBox.StandardButton.Discard

    def closeEvent(self, event) -> None:
        if self._confirm_discard_changes():
            self.media_browser.wait_for_scan()
            self.generation_panel.wait_for_analysis()
            self.audio_sync_panel.wait_for_analysis()
            self.lyrics_panel.wait_for_transcription()
            self.lyrics_panel.wait_for_alignment()
            self.render_panel.wait_for_render()
            self.timeline_panel.wait_for_waveform()
            event.accept()
        else:
            event.ignore()

