"""GUI workflow for importing, aligning and reviewing project lyrics."""

from __future__ import annotations

from dataclasses import replace
from pathlib import Path

from PySide6.QtCore import QThread, Signal, Slot
from PySide6.QtWidgets import (
    QFileDialog,
    QFormLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from aesthetic_studio.audio.detection import analyze_audio_file
from aesthetic_studio.project.models import Timeline
from aesthetic_studio.text.alignment import align_lyrics_to_audio
from aesthetic_studio.text.lyrics import LyricDocument, LyricImportError, import_lyrics


class LyricAlignmentThread(QThread):
    """Run soundtrack analysis and forced lyric alignment away from the GUI thread."""

    alignment_succeeded = Signal(object)
    alignment_failed = Signal(str)

    def __init__(
        self,
        lyrics: LyricDocument,
        audio_path: str,
        language_code: str,
        device: str,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.lyrics = lyrics
        self.audio_path = audio_path
        self.language_code = language_code
        self.device = device

    def run(self) -> None:
        try:
            analysis = analyze_audio_file(self.audio_path)
            aligned = align_lyrics_to_audio(
                self.lyrics,
                analysis,
                language_code=self.language_code,
                device=self.device,
            )
        except Exception as exc:
            self.alignment_failed.emit(str(exc))
        else:
            self.alignment_succeeded.emit(aligned)


class LyricsEditorPanel(QWidget):
    """Import plain-text or LRC lyrics and persist them with the active project."""

    timeline_changed = Signal(object)

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.timeline: Timeline | None = None
        self._alignment_thread: LyricAlignmentThread | None = None
        self._build_layout()

    def _build_layout(self) -> None:
        root = QVBoxLayout(self)
        self.summary = QLabel("No active project", self)
        self.summary.setWordWrap(True)
        root.addWidget(self.summary)

        actions = QHBoxLayout()
        self.import_button = QPushButton("Import lyrics…", self)
        self.import_button.clicked.connect(self._open_import_dialog)
        actions.addWidget(self.import_button)
        self.remove_button = QPushButton("Remove lyrics", self)
        self.remove_button.clicked.connect(self.remove_lyrics)
        self.remove_button.setEnabled(False)
        actions.addWidget(self.remove_button)
        actions.addStretch(1)
        root.addLayout(actions)

        alignment_form = QFormLayout()
        self.language_code = QLineEdit("en", self)
        self.language_code.setPlaceholderText("e.g. en, de, fr")
        alignment_form.addRow("Alignment language code", self.language_code)
        self.device = QLineEdit("cpu", self)
        self.device.setPlaceholderText("cpu or cuda")
        alignment_form.addRow("WhisperX device", self.device)
        root.addLayout(alignment_form)

        self.align_button = QPushButton("Align words to soundtrack", self)
        self.align_button.clicked.connect(self.start_alignment)
        self.align_button.setEnabled(False)
        root.addWidget(self.align_button)

        self.progress_label = QLabel(
            "Forced alignment uses the supplied lyrics and the project's soundtrack. "
            "It does not transcribe or verify the words.",
            self,
        )
        self.progress_label.setWordWrap(True)
        root.addWidget(self.progress_label)

        self.table = QTableWidget(0, 4, self)
        self.table.setHorizontalHeaderLabels(
            ["Line start", "Lyric line", "Timed words", "Word timings"]
        )
        self.table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self.table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        self.table.horizontalHeader().setStretchLastSection(True)
        root.addWidget(self.table, 1)

        self.status = QLabel(
            "Import a .txt lyric sheet or a timestamped .lrc file. "
            "Plain-text and LRC line imports do not create word-level timings.",
            self,
        )
        self.status.setWordWrap(True)
        root.addWidget(self.status)

    def set_timeline(self, timeline: Timeline) -> None:
        """Display lyrics belonging to the supplied active project."""
        self.timeline = timeline
        self._populate()

    def _populate(self) -> None:
        document = self.timeline.lyrics if self.timeline is not None else None
        self.table.setRowCount(0)
        if document is None:
            self.summary.setText("No lyrics imported")
            self.remove_button.setEnabled(False)
            self.align_button.setEnabled(False)
            return

        timed_lines = sum(line.start_seconds is not None for line in document.lines)
        words = [word for line in document.lines for word in line.words]
        timed_words = sum(
            word.start_seconds is not None and word.end_seconds is not None
            for word in words
        )
        self.summary.setText(
            f"{len(document.lines)} lyric line(s) · {document.source_format.upper()} · "
            f"{timed_lines} line timestamp(s) · {timed_words}/{len(words)} "
            "fully timed word(s)"
        )
        for line in document.lines:
            row = self.table.rowCount()
            self.table.insertRow(row)
            start = (
                f"{line.start_seconds:.3f} s"
                if line.start_seconds is not None
                else "—"
            )
            timed = sum(
                word.start_seconds is not None and word.end_seconds is not None
                for word in line.words
            )
            word_times = ", ".join(
                f"{word.text}: {word.start_seconds:.2f}–{word.end_seconds:.2f}s"
                for word in line.words
                if word.start_seconds is not None and word.end_seconds is not None
            )
            values = (start, line.text, f"{timed}/{len(line.words)}", word_times)
            for column, value in enumerate(values):
                self.table.setItem(row, column, QTableWidgetItem(value))
        self.table.resizeColumnsToContents()
        self.remove_button.setEnabled(True)
        self._update_alignment_availability()

    def _update_alignment_availability(self) -> None:
        has_lyrics = self.timeline is not None and self.timeline.lyrics is not None
        has_soundtrack = self.timeline is not None and len(self.timeline.audio_tracks) == 1
        self.align_button.setEnabled(
            bool(has_lyrics and has_soundtrack and self._alignment_thread is None)
        )

    def _open_import_dialog(self) -> None:
        selected, _ = QFileDialog.getOpenFileName(
            self,
            "Import lyrics",
            "",
            "Lyrics (*.txt *.lrc);;Text files (*.txt);;LRC files (*.lrc);;All files (*)",
        )
        if selected:
            self.import_file(selected)

    def import_file(self, path: str | Path) -> bool:
        """Read and import a UTF-8 lyric file; leave the project unchanged on failure."""
        if self.timeline is None:
            self.status.setText("Open or generate a project before importing lyrics.")
            return False
        source = Path(path).expanduser()
        try:
            content = source.read_text(encoding="utf-8-sig")
            document = import_lyrics(content)
        except (OSError, UnicodeError, LyricImportError) as exc:
            self.status.setText(f"Could not import lyrics: {exc}")
            return False

        self._apply_document(document)
        self.status.setText(f"Imported {len(document.lines)} lyric line(s) from {source.name}.")
        return True

    def _apply_document(self, document: LyricDocument) -> None:
        if self.timeline is None:
            return
        updated = replace(self.timeline, lyrics=document)
        self.timeline = updated
        self._populate()
        self.timeline_changed.emit(updated)

    def start_alignment(self) -> None:
        """Align the active lyric document against its single soundtrack."""
        if self._alignment_thread is not None:
            return
        if self.timeline is None or self.timeline.lyrics is None:
            self.status.setText("Import lyrics before starting word alignment.")
            return
        if len(self.timeline.audio_tracks) != 1:
            self.status.setText(
                "Word alignment requires exactly one soundtrack on the active project."
            )
            return
        language = self.language_code.text().strip()
        device = self.device.text().strip()
        if not language or not device:
            self.status.setText("Enter a language code and WhisperX device.")
            return

        soundtrack = self.timeline.audio_tracks[0]
        if soundtrack.start_seconds != 0 or soundtrack.source_in_seconds != 0:
            self.status.setText(
                "Word alignment currently requires a soundtrack starting at zero "
                "with no source in-point."
            )
            return

        self.import_button.setEnabled(False)
        self.remove_button.setEnabled(False)
        self.align_button.setEnabled(False)
        self.language_code.setEnabled(False)
        self.device.setEnabled(False)
        self.progress_label.setText(
            "Analyzing the soundtrack and aligning lyric words in the background. "
            "The first WhisperX run may download an alignment model."
        )
        self.status.setText("Word alignment is running; the original lyrics are unchanged.")
        thread = LyricAlignmentThread(
            self.timeline.lyrics,
            soundtrack.source_path,
            language,
            device,
            self,
        )
        self._alignment_thread = thread
        thread.alignment_succeeded.connect(self._on_alignment_succeeded)
        thread.alignment_failed.connect(self._on_alignment_failed)
        thread.finished.connect(self._on_alignment_finished)
        thread.start()

    @Slot(object)
    def _on_alignment_succeeded(self, document: LyricDocument) -> None:
        self._apply_document(document)
        words = [word for line in document.lines for word in line.words]
        timed = sum(
            word.start_seconds is not None and word.end_seconds is not None
            for word in words
        )
        self.status.setText(
            f"Alignment finished: {timed} of {len(words)} word(s) received timestamps. "
            "Review the result before rendering and save the project to keep it."
        )

    @Slot(str)
    def _on_alignment_failed(self, message: str) -> None:
        self.status.setText(f"Word alignment failed; existing lyrics were kept: {message}")

    @Slot()
    def _on_alignment_finished(self) -> None:
        thread = self._alignment_thread
        self._alignment_thread = None
        if thread is not None:
            thread.deleteLater()
        self.import_button.setEnabled(True)
        self.language_code.setEnabled(True)
        self.device.setEnabled(True)
        self._populate()
        self.progress_label.setText(
            "Forced alignment estimates where supplied words occur. It does not "
            "transcribe the track or verify lyric correctness."
        )

    def remove_lyrics(self) -> None:
        """Remove the lyric document from the active project."""
        if self._alignment_thread is not None:
            return
        if self.timeline is None or self.timeline.lyrics is None:
            return
        updated = replace(self.timeline, lyrics=None)
        self.timeline = updated
        self._populate()
        self.status.setText("Lyrics removed from the project.")
        self.timeline_changed.emit(updated)

    def wait_for_alignment(self) -> None:
        """Wait for an active alignment before the owning window is destroyed."""
        thread = self._alignment_thread
        if thread is not None and thread.isRunning():
            self.status.setText("Waiting for lyric alignment to finish before closing…")
            thread.wait()
            self._alignment_thread = None
            thread.deleteLater()
            self.import_button.setEnabled(True)
            self.language_code.setEnabled(True)
            self.device.setEnabled(True)
            self._populate()
