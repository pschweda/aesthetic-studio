"""Main window for the Aesthetic Studio desktop application."""

from __future__ import annotations

from pathlib import Path

from PySide6.QtGui import QAction
from PySide6.QtWidgets import (
    QFileDialog,
    QLabel,
    QMainWindow,
    QMessageBox,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from aesthetic_studio.gui.audio_sync_panel import AudioSyncEventEditorPanel
from aesthetic_studio.gui.generation_panel import GenerationSettingsPanel
from aesthetic_studio.gui.lyrics_panel import LyricsEditorPanel
from aesthetic_studio.gui.media_browser import MediaLibraryBrowser
from aesthetic_studio.gui.render_panel import RenderSettingsPanel
from aesthetic_studio.gui.text_overlay_panel import TextOverlayEditorPanel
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

        self.setMinimumSize(900, 640)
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
        container = QWidget(self)
        layout = QVBoxLayout(container)
        layout.setContentsMargins(24, 20, 24, 20)
        layout.setSpacing(12)

        heading = QLabel("Aesthetic Studio", container)
        heading.setObjectName("appHeading")
        heading.setStyleSheet("font-size: 26px; font-weight: 600;")
        layout.addWidget(heading)

        self.project_heading = QLabel(container)
        self.project_heading.setObjectName("projectHeading")
        self.project_heading.setStyleSheet("font-size: 18px; font-weight: 600;")
        layout.addWidget(self.project_heading)

        self.project_summary = QLabel(container)
        self.project_summary.setObjectName("projectSummary")
        self.project_summary.setWordWrap(True)
        layout.addWidget(self.project_summary)

        self.tabs = QTabWidget(container)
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
        self.tabs.addTab(self.media_browser, "Media library")
        self.tabs.addTab(self.generation_panel, "Generate")
        self.tabs.addTab(self.audio_sync_panel, "Audio sync")
        self.tabs.addTab(self.timeline_panel, "Timeline")
        self.tabs.addTab(self.text_panel, "Text")
        self.tabs.addTab(self.lyrics_panel, "Lyrics")
        self.tabs.addTab(self.render_panel, "Render")
        layout.addWidget(self.tabs, 1)

        self.setCentralWidget(container)
        self.statusBar().showMessage("Ready")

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
            self.generation_panel.wait_for_analysis()
            self.audio_sync_panel.wait_for_analysis()
            self.lyrics_panel.wait_for_transcription()
            self.lyrics_panel.wait_for_alignment()
            self.render_panel.wait_for_render()
            self.timeline_panel.wait_for_waveform()
            event.accept()
        else:
            event.ignore()
