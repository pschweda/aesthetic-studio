"""GUI workflow for importing and reviewing project lyrics."""

from __future__ import annotations

from dataclasses import replace
from pathlib import Path

from PySide6.QtCore import Signal\nfrom PySide6.QtWidgets import (
    QFileDialog,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from aesthetic_studio.project.models import Timeline
from aesthetic_studio.text.lyrics import LyricDocument, LyricImportError, import_lyrics


class LyricsEditorPanel(QWidget):
    """Import plain-text or LRC lyrics and persist them with the active project."""

    timeline_changed = Signal(object)

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.timeline: Timeline | None = None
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

        self.table = QTableWidget(0, 3, self)
        self.table.setHorizontalHeaderLabels(["Start time", "Lyric line", "Words"])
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
            return

        timed_lines = sum(line.start_seconds is not None for line in document.lines)
        timed_words = sum(
            word.start_seconds is not None
            for line in document.lines
            for word in line.words
        )
        self.summary.setText(
            f"{len(document.lines)} lyric line(s) · {document.source_format.upper()} · "
            f"{timed_lines} line timestamp(s) · {timed_words} word timestamp(s)"
        )
        for line in document.lines:
            row = self.table.rowCount()
            self.table.insertRow(row)
            start = (
                f"{line.start_seconds:.3f} s"
                if line.start_seconds is not None
                else "—"
            )
            values = (start, line.text, str(len(line.words)))
            for column, value in enumerate(values):
                self.table.setItem(row, column, QTableWidgetItem(value))
        self.table.resizeColumnsToContents()
        self.remove_button.setEnabled(True)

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

    def remove_lyrics(self) -> None:
        """Remove the lyric document from the active project."""
        if self.timeline is None or self.timeline.lyrics is None:
            return
        updated = replace(self.timeline, lyrics=None)
        self.timeline = updated
        self._populate()
        self.status.setText("Lyrics removed from the project.")
        self.timeline_changed.emit(updated)
