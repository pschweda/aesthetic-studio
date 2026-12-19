"""Review and correct reusable audio synchronization events."""

from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import QThread, Signal, Slot
from PySide6.QtWidgets import (
    QComboBox,
    QDoubleSpinBox,
    QFileDialog,
    QFormLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QScrollArea,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from aesthetic_studio.audio import (
    AudioAnalysis,
    AudioAnalysisFileError,
    AudioAnalysisValidationError,
    SyncEvent,
    SyncEventSource,
    SyncEventType,
    analyze_audio_file,
)
from aesthetic_studio.gui.music_trim import MusicTrimPanel


class AudioSyncAnalysisThread(QThread):
    """Analyze a soundtrack without blocking the GUI event loop."""

    succeeded = Signal(object)
    failed = Signal(str)

    def __init__(self, audio_path: str, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.audio_path = audio_path

    def run(self) -> None:
        try:
            analysis = analyze_audio_file(self.audio_path)
        except Exception as exc:
            self.failed.emit(str(exc))
        else:
            self.succeeded.emit(analysis)


class AudioSyncEventEditorPanel(QWidget):
    """Analyze, inspect, correct and save a standalone audio-analysis document."""

    analysis_saved = Signal(str)
    soundtrack_changed = Signal(str)
    trim_pending_changed = Signal(bool)
    selection_confirmed = Signal()

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.analysis: AudioAnalysis | None = None
        self.analysis_path: Path | None = None
        self._analysis_thread: AudioSyncAnalysisThread | None = None
        self._effective_audio = ""
        self._trim_pending = False
        self._build_layout()

    def _build_layout(self) -> None:
        outer = QVBoxLayout(self)
        scroll = QScrollArea(self)
        scroll.setWidgetResizable(True)
        content = QWidget(self)
        root = QVBoxLayout(content)
        outer.addWidget(scroll)
        scroll.setWidget(content)
        root.addWidget(QLabel(
            "Choose your soundtrack here. It is reused in Generate. "
            "Analyze it or open an existing analysis document, correct event timestamps, "
            "then save the analysis for automatic reuse during sequence generation.",
            self,
        ))

        audio_row = QHBoxLayout()
        self.audio_path = QLineEdit(self)
        self.audio_path.setPlaceholderText("Choose soundtrack (MP3, WAV, …)")
        self.audio_path.setReadOnly(True)
        audio_row.addWidget(self.audio_path, 1)
        self.browse_music_button = QPushButton("Browse…", self)
        self.browse_music_button.clicked.connect(self._choose_music)
        audio_row.addWidget(self.browse_music_button)
        self.clear_music_button = QPushButton("Clear", self)
        self.clear_music_button.clicked.connect(lambda: self.choose_source_audio(""))
        audio_row.addWidget(self.clear_music_button)
        root.addLayout(audio_row)
        self.trim_panel = MusicTrimPanel(self)
        self.trim_panel.confirmed.connect(self._confirm_trim)
        self.trim_panel.pending_changed.connect(self._pending_trim)
        self.trim_panel.writing_changed.connect(self._trim_writing)
        root.addWidget(self.trim_panel)
        root.addWidget(QLabel("Beat synchronization", self))

        actions = QHBoxLayout()
        self.analyze_button = QPushButton("Analyze soundtrack", self)
        self.analyze_button.clicked.connect(self.analyze)
        actions.addWidget(self.analyze_button)
        self.open_button = QPushButton("Open analysis…", self)
        self.open_button.clicked.connect(self.open_analysis)
        actions.addWidget(self.open_button)
        self.save_button = QPushButton("Save analysis…", self)
        self.save_button.clicked.connect(self.save_analysis)
        self.save_button.setEnabled(False)
        actions.addWidget(self.save_button)
        actions.addStretch(1)
        root.addLayout(actions)

        self.summary = QLabel("No audio analysis loaded", self)
        root.addWidget(self.summary)

        self.table = QTableWidget(0, 6, self)
        self.table.setHorizontalHeaderLabels(
            ["Time (s)", "Event type", "Source", "Strength", "Confidence", "Label"]
        )
        self.table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self.table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        self.table.setSelectionMode(QTableWidget.SelectionMode.SingleSelection)
        self.table.horizontalHeader().setStretchLastSection(True)
        self.table.currentCellChanged.connect(self._select_event)
        root.addWidget(self.table, 1)

        form = QFormLayout()
        self.event_time = self._spin(0.0, 0.0, 86400.0, 0.01, 3)
        form.addRow("Timestamp (s)", self.event_time)
        self.event_type = QComboBox(self)
        for event_type in SyncEventType:
            self.event_type.addItem(event_type.value.replace("_", " ").title(), event_type)
        form.addRow("Event type", self.event_type)
        self.event_strength = self._spin(1.0, 0.0, 1.0, 0.05, 2)
        form.addRow("Strength", self.event_strength)
        self.event_confidence = self._spin(1.0, 0.0, 1.0, 0.05, 2)
        form.addRow("Confidence", self.event_confidence)
        self.event_label = QLineEdit(self)
        self.event_label.setPlaceholderText("Optional label; required for lyric events")
        form.addRow("Label", self.event_label)
        root.addLayout(form)

        edit_actions = QHBoxLayout()
        self.add_button = QPushButton("Add manual event", self)
        self.add_button.clicked.connect(self.add_manual_event)
        edit_actions.addWidget(self.add_button)
        self.apply_button = QPushButton("Apply correction", self)
        self.apply_button.clicked.connect(self.apply_correction)
        self.apply_button.setEnabled(False)
        edit_actions.addWidget(self.apply_button)
        self.delete_button = QPushButton("Delete selected", self)
        self.delete_button.clicked.connect(self.delete_selected)
        self.delete_button.setEnabled(False)
        edit_actions.addWidget(self.delete_button)
        edit_actions.addStretch(1)
        root.addLayout(edit_actions)

        self.status = QLabel(
            "Manual events are marked with manual provenance. Corrections retain "
            "the original event ID and source.",
            self,
        )
        self.status.setWordWrap(True)
        root.addWidget(self.status)
        self._set_busy(False)

    @staticmethod
    def _spin(value: float, minimum: float, maximum: float, step: float, decimals: int):
        widget = QDoubleSpinBox()
        widget.setRange(minimum, maximum)
        widget.setSingleStep(step)
        widget.setDecimals(decimals)
        widget.setValue(value)
        return widget

    def _choose_music(self) -> None:
        current = self.audio_path.text().strip()
        start = Path(current).expanduser() if current else Path(r"E:\Aesthetic\music")
        selected, _ = QFileDialog.getOpenFileName(
            self, "Choose soundtrack", str(start),
            "Audio files (*.mp3 *.wav *.m4a *.aac *.flac *.ogg);;All files (*)",
        )
        if selected:
            self.choose_source_audio(selected)

    def _set_effective_audio(self, path: str) -> None:
        if path == self._effective_audio:
            return
        self._effective_audio = path
        self.analysis = None
        self.analysis_path = None
        self._populate()
        self.analysis_saved.emit("")
        self.soundtrack_changed.emit(path)
        self._set_busy(False)

    def choose_source_audio(self, path: str) -> None:
        """A new user choice is a draft until the trim is confirmed."""
        if self.trim_panel.is_writing or self._analysis_thread is not None:
            return
        self.audio_path.setText(path)
        self.trim_panel.load_source(path)
        self._set_effective_audio("")

    def set_source_audio(self, path: str) -> None:
        """Accept a programmatic soundtrack selection or the shared-path feedback."""
        path = path.strip()
        if path == self._effective_audio:
            return
        if self.trim_panel.is_writing or self._analysis_thread is not None:
            return
        self.audio_path.setText(path)
        self.trim_panel.load_source(path, require_confirmation=False)
        self._set_effective_audio(path)

    def _confirm_trim(self, path: str):
        self._set_effective_audio(path)
        self.selection_confirmed.emit()

    def _trim_writing(self, writing: bool):
        self.browse_music_button.setEnabled(not writing)
        self.clear_music_button.setEnabled(not writing)

    def _pending_trim(self, pending: bool):
        self._trim_pending = pending
        self.trim_pending_changed.emit(pending)
        self._set_busy(self._analysis_thread is not None)

    def analyze(self) -> None:
        if self._analysis_thread is not None:
            return
        path = self._effective_audio
        if self._trim_pending:
            return
        if not path:
            QMessageBox.warning(self, "Choose soundtrack", "Select an audio file first.")
            return
        self._set_busy(True)
        thread = AudioSyncAnalysisThread(path, self)
        self._analysis_thread = thread
        thread.succeeded.connect(self._on_analysis_succeeded)
        thread.failed.connect(self._on_analysis_failed)
        thread.finished.connect(self._on_analysis_finished)
        thread.start()

    @Slot(object)
    def _on_analysis_succeeded(self, analysis: AudioAnalysis) -> None:
        self.analysis = analysis
        self.analysis_path = None
        self._populate()
        self.status.setText("Analysis complete. Review or correct events, then save the document.")

    @Slot(str)
    def _on_analysis_failed(self, message: str) -> None:
        self.status.setText(f"Analysis failed: {message}")
        QMessageBox.critical(self, "Audio analysis failed", message)

    @Slot()
    def _on_analysis_finished(self) -> None:
        thread = self._analysis_thread
        self._analysis_thread = None
        self._set_busy(False)
        if thread is not None:
            thread.deleteLater()

    def _set_busy(self, busy: bool) -> None:
        self.trim_panel.set_locked(busy)
        self.browse_music_button.setEnabled(not busy and not self.trim_panel.is_writing)
        self.clear_music_button.setEnabled(not busy and not self.trim_panel.is_writing)
        self.analyze_button.setEnabled(
            not busy and not self._trim_pending and bool(self._effective_audio)
        )
        self.open_button.setEnabled(not busy and not self._trim_pending)
        editable = not busy and not self._trim_pending and self.analysis is not None
        self.save_button.setEnabled(editable)
        self._set_editor_enabled(editable)
        self.table.setEnabled(not busy and not self._trim_pending)
        self.apply_button.setEnabled(editable and self.table.currentRow() >= 0)
        self.delete_button.setEnabled(editable and self.table.currentRow() >= 0)

    def _set_editor_enabled(self, enabled: bool) -> None:
        self.event_time.setEnabled(enabled)
        self.event_type.setEnabled(enabled)
        self.event_strength.setEnabled(enabled)
        self.event_confidence.setEnabled(enabled)
        self.event_label.setEnabled(enabled)
        self.add_button.setEnabled(enabled)

    def _populate(self, selected_event_id: str | None = None) -> None:
        self.table.blockSignals(True)
        self.table.setRowCount(0)
        if self.analysis is None:
            self.summary.setText("No audio analysis loaded")
            self.save_button.setEnabled(False)
            self._set_editor_enabled(False)
            self.table.blockSignals(False)
            return
        events = sorted(
            self.analysis.events,
            key=lambda event: (event.time_seconds, event.event_id),
        )
        self.analysis.events = events
        for event in events:
            row = self.table.rowCount()
            self.table.insertRow(row)
            values = (
                f"{event.time_seconds:.3f}",
                event.event_type.value,
                event.source.value,
                f"{event.strength:.2f}",
                f"{event.confidence:.2f}" if event.confidence is not None else "—",
                event.label or "",
            )
            for column, value in enumerate(values):
                item = QTableWidgetItem(value)
                if column == 0:
                    item.setData(256, event.event_id)
                self.table.setItem(row, column, item)
        self.table.resizeColumnsToContents()
        self.summary.setText(
            f"{len(events)} event(s) · {self.analysis.duration_seconds:.2f} s · "
            f"{self.analysis.tempo_bpm:.1f} BPM"
            if self.analysis.tempo_bpm is not None
            else f"{len(events)} event(s) · {self.analysis.duration_seconds:.2f} s · tempo unknown"
        )
        self.save_button.setEnabled(True)
        self._set_editor_enabled(True)
        self.table.blockSignals(False)
        if selected_event_id is not None:
            for row, event in enumerate(events):
                if event.event_id == selected_event_id:
                    self.table.selectRow(row)
                    break
        if self.table.currentRow() < 0:
            self.apply_button.setEnabled(False)
            self.delete_button.setEnabled(False)

    def _selected_event(self) -> SyncEvent | None:
        if self.analysis is None or self.table.currentRow() < 0:
            return None
        item = self.table.item(self.table.currentRow(), 0)
        event_id = item.data(256) if item is not None else None
        return next(
            (event for event in self.analysis.events if event.event_id == event_id),
            None,
        )

    def _select_event(
        self, row: int, _column: int, _previous_row: int, _previous_column: int
    ) -> None:
        event = self._selected_event() if row >= 0 else None
        enabled = event is not None and self._analysis_thread is None and not self._trim_pending
        self.apply_button.setEnabled(enabled)
        self.delete_button.setEnabled(enabled)
        if event is None:
            return
        self.event_time.setValue(event.time_seconds)
        self.event_type.setCurrentIndex(self.event_type.findData(event.event_type))
        self.event_strength.setValue(event.strength)
        self.event_confidence.setValue(event.confidence if event.confidence is not None else 1.0)
        self.event_label.setText(event.label or "")

    def _replace_analysis_events(self, events: list[SyncEvent]) -> None:
        current = self.analysis
        if current is None:
            return
        self.analysis = AudioAnalysis(
            source_path=current.source_path,
            duration_seconds=current.duration_seconds,
            events=events,
            tempo_bpm=current.tempo_bpm,
            analysis_method=current.analysis_method,
            analysis_id=current.analysis_id,
        )

    def add_manual_event(self) -> None:
        if self.analysis is None:
            return
        try:
            event = SyncEvent(
                time_seconds=self.event_time.value(),
                event_type=self.event_type.currentData(),
                source=SyncEventSource.MANUAL,
                strength=self.event_strength.value(),
                confidence=self.event_confidence.value(),
                label=self.event_label.text().strip() or None,
            )
            self._replace_analysis_events([*self.analysis.events, event])
        except AudioAnalysisValidationError as exc:
            QMessageBox.warning(self, "Invalid event", str(exc))
            return
        self._populate(event.event_id)
        self.status.setText("Added a manual synchronization event.")

    def apply_correction(self) -> None:
        selected = self._selected_event()
        if selected is None or self.analysis is None:
            return
        try:
            updated = SyncEvent(
                time_seconds=self.event_time.value(),
                event_type=self.event_type.currentData(),
                event_id=selected.event_id,
                source=selected.source,
                strength=self.event_strength.value(),
                confidence=self.event_confidence.value(),
                label=self.event_label.text().strip() or None,
            )
            events = [
                updated if event.event_id == selected.event_id else event
                for event in self.analysis.events
            ]
            self._replace_analysis_events(events)
        except AudioAnalysisValidationError as exc:
            QMessageBox.warning(self, "Invalid correction", str(exc))
            return
        self._populate(updated.event_id)
        self.status.setText("Updated the selected event; its ID and provenance were retained.")

    def delete_selected(self) -> None:
        selected = self._selected_event()
        if selected is None or self.analysis is None:
            return
        self._replace_analysis_events(
            [event for event in self.analysis.events if event.event_id != selected.event_id]
        )
        self._populate()
        self.status.setText("Deleted the selected synchronization event.")

    def open_analysis(self) -> None:
        selected, _ = QFileDialog.getOpenFileName(
            self,
            "Open audio analysis",
            str(self.analysis_path.parent) if self.analysis_path else "",
            "Audio analysis (*.json);;All files (*)",
        )
        if not selected:
            return
        try:
            self.analysis = AudioAnalysis.load(selected)
        except AudioAnalysisFileError as exc:
            QMessageBox.critical(self, "Could not open analysis", str(exc))
            return
        self.analysis_path = Path(selected).expanduser().resolve()
        self._populate()
        selected_audio = self._effective_audio
        if selected_audio and Path(selected_audio).expanduser().resolve() != Path(
            self.analysis.source_path
        ).expanduser().resolve():
            self.status.setText(
                f"Loaded analysis from {self.analysis_path}, but it belongs to a different "
                "soundtrack than the confirmed selection in Music."
            )
        else:
            self.status.setText(f"Loaded analysis from {self.analysis_path}")

    def save_analysis(self) -> None:
        if self.analysis is None:
            return
        suggested = (
            str(self.analysis_path)
            if self.analysis_path is not None
            else str(Path(self.analysis.source_path).with_suffix(".audio-analysis.json"))
        )
        selected, _ = QFileDialog.getSaveFileName(
            self,
            "Save audio analysis",
            suggested,
            "Audio analysis (*.json);;All files (*)",
        )
        if not selected:
            return
        try:
            destination = self.analysis.save(selected)
        except AudioAnalysisFileError as exc:
            QMessageBox.critical(self, "Could not save analysis", str(exc))
            return
        self.analysis_path = destination.resolve()
        self.analysis_saved.emit(str(self.analysis_path))
        self.status.setText(f"Saved {len(self.analysis.events)} event(s) to {destination}")

    def closeEvent(self, event):
        self.wait_for_analysis()
        super().closeEvent(event)

    def wait_for_analysis(self) -> None:
        self.trim_panel.wait_for_workers()
        thread = self._analysis_thread
        if thread is not None and thread.isRunning():
            thread.wait()
            self._analysis_thread = None
            thread.deleteLater()
        self._set_busy(False)

