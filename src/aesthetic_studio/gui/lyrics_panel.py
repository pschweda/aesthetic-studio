"""GUI workflow for importing, aligning and reviewing project lyrics."""

from __future__ import annotations

import math
from dataclasses import replace
from pathlib import Path

from PySide6.QtCore import QThread, Signal, Slot
from PySide6.QtWidgets import (
    QComboBox,
    QFileDialog,
    QFormLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPlainTextEdit,
    QPushButton,
    QScrollArea,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from aesthetic_studio.audio.detection import analyze_audio_file
from aesthetic_studio.project.models import Timeline
from aesthetic_studio.text.alignment import align_lyrics_to_audio
from aesthetic_studio.text.lyric_overlays import (
    GENERATED_LYRIC_LINE_PREFIX,
    GENERATED_LYRIC_OVERLAY_PREFIX,
    LyricOverlayError,
    create_lyric_word_overlays,
)
from aesthetic_studio.text.lyrics import (
    LyricDocument,
    LyricImportError,
    LyricWord,
    import_lyrics,
)
from aesthetic_studio.text.transcription import WHISPER_MODELS, transcribe_audio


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


class LyricTranscriptionThread(QThread):
    """Run local speech-to-text inference away from the GUI thread."""

    transcription_succeeded = Signal(str)
    transcription_failed = Signal(str)

    def __init__(
        self,
        audio_path: str,
        language_code: str,
        model_size: str,
        device: str,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.audio_path = audio_path
        self.language_code = language_code
        self.model_size = model_size
        self.device = device

    def run(self) -> None:
        try:
            transcript = transcribe_audio(
                self.audio_path,
                language_code=self.language_code,
                model_size=self.model_size,
                device=self.device,
            )
        except Exception as exc:
            self.transcription_failed.emit(str(exc))
        else:
            self.transcription_succeeded.emit(transcript)


class LyricsEditorPanel(QWidget):
    """Import, align, correct and convert lyric words to timed text overlays."""

    timeline_changed = Signal(object)
    overlay_focus_requested = Signal(str)

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.timeline: Timeline | None = None
        self._alignment_thread: LyricAlignmentThread | None = None
        self._transcription_thread: LyricTranscriptionThread | None = None
        self._word_rows: list[tuple[int, int]] = []
        self._selected_word: tuple[int, int] | None = None
        self._build_layout()

    def _build_layout(self) -> None:
        outer = QVBoxLayout(self)
        scroll = QScrollArea(self)
        scroll.setWidgetResizable(True)
        content = QWidget(self)
        root = QVBoxLayout(content)
        outer.addWidget(scroll)
        scroll.setWidget(content)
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

        root.addWidget(QLabel("Automatic soundtrack transcription", self))
        transcription_form = QFormLayout()
        self.transcription_model = QComboBox(self)
        model_labels = {
            "tiny": "Tiny · fastest",
            "base": "Base",
            "small": "Small",
            "medium": "Medium",
            "large-v1": "Large v1",
            "large-v2": "Large v2",
            "large-v3": "Large v3 · highest capacity",
            "large-v3-turbo": "Large v3 Turbo · faster large model",
        }
        for model in WHISPER_MODELS:
            self.transcription_model.addItem(model_labels[model], model)
        self.transcription_model.setCurrentIndex(self.transcription_model.findData("base"))
        self.transcription_model.setToolTip(
            "Larger models can take longer and require more memory. "
            "Large v3 Turbo is an optimized large model. Model weights are "
            "downloaded on first use and cached locally."
        )
        transcription_form.addRow("Whisper model", self.transcription_model)
        root.addLayout(transcription_form)
        transcription_actions = QHBoxLayout()
        self.transcribe_button = QPushButton("Transcribe soundtrack", self)
        self.transcribe_button.clicked.connect(self.start_transcription)
        self.transcribe_button.setEnabled(False)
        transcription_actions.addWidget(self.transcribe_button)
        self.apply_transcript_button = QPushButton("Use corrected transcript", self)
        self.apply_transcript_button.clicked.connect(self.apply_transcription)
        self.apply_transcript_button.setEnabled(False)
        transcription_actions.addWidget(self.apply_transcript_button)
        transcription_actions.addStretch(1)
        root.addLayout(transcription_actions)
        self.transcript_editor = QPlainTextEdit(self)
        self.transcript_editor.setPlaceholderText(
            "The automatic transcript will appear here. Correct names, wording and "
            "line breaks, then use it as the lyric document before word alignment."
        )
        self.transcript_editor.setMinimumHeight(120)
        self.transcript_editor.textChanged.connect(self._update_transcript_apply_availability)
        root.addWidget(self.transcript_editor)

        alignment_form = QFormLayout()
        self.language_code = QLineEdit("en", self)
        self.language_code.setPlaceholderText("e.g. en, de, fr")
        alignment_form.addRow("Language code (transcription / alignment)", self.language_code)
        self.device = QLineEdit("cpu", self)
        self.device.setPlaceholderText("cpu or cuda")
        alignment_form.addRow("Inference device (Whisper / WhisperX)", self.device)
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

        root.addWidget(QLabel("Manual word timing correction", self))
        self.word_table = QTableWidget(0, 4, self)
        self.word_table.setHorizontalHeaderLabels(["Line", "Word", "Start (s)", "End (s)"])
        self.word_table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self.word_table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        self.word_table.horizontalHeader().setStretchLastSection(True)
        self.word_table.currentCellChanged.connect(self._select_word)
        root.addWidget(self.word_table, 1)

        timing_form = QFormLayout()
        self.word_start = QLineEdit(self)
        self.word_start.setPlaceholderText("Seconds, e.g. 12.350")
        timing_form.addRow("Word start (s)", self.word_start)
        self.word_end = QLineEdit(self)
        self.word_end.setPlaceholderText("Seconds, e.g. 12.720")
        timing_form.addRow("Word end (s)", self.word_end)
        root.addLayout(timing_form)

        timing_actions = QHBoxLayout()
        self.apply_timing_button = QPushButton("Apply word timing", self)
        self.apply_timing_button.clicked.connect(self.apply_word_timing)
        self.apply_timing_button.setEnabled(False)
        timing_actions.addWidget(self.apply_timing_button)
        self.clear_timing_button = QPushButton("Clear word timing", self)
        self.clear_timing_button.clicked.connect(self.clear_word_timing)
        self.clear_timing_button.setEnabled(False)
        timing_actions.addWidget(self.clear_timing_button)
        timing_actions.addStretch(1)
        root.addLayout(timing_actions)

        display_form = QFormLayout()
        self.lyric_display_mode = QComboBox(self)
        self.lyric_display_mode.addItem(
            "Line text boxes (group words by lyric line)", "line"
        )
        self.lyric_display_mode.addItem(
            "Word-for-word (one timed word at a time)", "word"
        )
        display_form.addRow("Lyric display mode", self.lyric_display_mode)
        root.addLayout(display_form)
        self.generate_overlays_button = QPushButton("Create lyric text overlays", self)
        self.generate_overlays_button.clicked.connect(self.generate_word_overlays)
        self.generate_overlays_button.setEnabled(False)
        root.addWidget(self.generate_overlays_button)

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
        self.word_table.blockSignals(True)
        self.word_table.setRowCount(0)
        self._word_rows = []
        self._selected_word = None
        self.word_start.clear()
        self.word_end.clear()
        if document is None:
            self.summary.setText("No lyrics imported")
            self.remove_button.setEnabled(False)
            self.align_button.setEnabled(False)
            self.generate_overlays_button.setEnabled(False)
            self._update_transcription_availability()
            self._update_transcript_apply_availability()
            self._update_word_controls()
            self.word_table.blockSignals(False)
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
        for line_index, line in enumerate(document.lines):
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

            for word_index, word in enumerate(line.words):
                word_row = self.word_table.rowCount()
                self.word_table.insertRow(word_row)
                self._word_rows.append((line_index, word_index))
                values = (
                    str(line_index + 1),
                    word.text,
                    f"{word.start_seconds:.3f}" if word.start_seconds is not None else "—",
                    f"{word.end_seconds:.3f}" if word.end_seconds is not None else "—",
                )
                for column, value in enumerate(values):
                    self.word_table.setItem(word_row, column, QTableWidgetItem(value))

        self.table.resizeColumnsToContents()
        self.word_table.resizeColumnsToContents()
        self.remove_button.setEnabled(
            self._alignment_thread is None and self._transcription_thread is None
        )
        self._update_alignment_availability()
        self._update_transcription_availability()
        self.apply_transcript_button.setEnabled(
            bool(self.transcript_editor.toPlainText().strip())
            and self._transcription_thread is None
            and self._alignment_thread is None
        )
        self.generate_overlays_button.setEnabled(
            len(self.timeline.audio_tracks) == 1
            and self._alignment_thread is None
            and self._transcription_thread is None
        )
        self.word_table.blockSignals(False)
        self._update_word_controls()

    def _update_alignment_availability(self) -> None:
        has_lyrics = self.timeline is not None and self.timeline.lyrics is not None
        has_soundtrack = self.timeline is not None and len(self.timeline.audio_tracks) == 1
        self.align_button.setEnabled(
            bool(
                has_lyrics and has_soundtrack
                and self._alignment_thread is None
                and self._transcription_thread is None
            )
        )

    def _update_transcript_apply_availability(self) -> None:
        self.apply_transcript_button.setEnabled(
            bool(
                self.timeline is not None
                and self.transcript_editor.toPlainText().strip()
                and self._transcription_thread is None
                and self._alignment_thread is None
            )
        )

    def _update_transcription_availability(self) -> None:
        soundtrack_ok = (
            self.timeline is not None
            and len(self.timeline.audio_tracks) == 1
            and self.timeline.audio_tracks[0].start_seconds == 0
            and self.timeline.audio_tracks[0].source_in_seconds == 0
        )
        self.transcribe_button.setEnabled(
            bool(
                soundtrack_ok
                and self._transcription_thread is None
                and self._alignment_thread is None
            )
        )

    def _update_word_controls(self) -> None:
        enabled = (
            self._selected_word is not None
            and self.timeline is not None
            and self.timeline.lyrics is not None
            and self._alignment_thread is None
            and self._transcription_thread is None
        )
        self.word_start.setEnabled(enabled)
        self.word_end.setEnabled(enabled)
        self.apply_timing_button.setEnabled(enabled)
        self.clear_timing_button.setEnabled(enabled)

    def _select_word(
        self,
        current_row: int,
        _current_column: int,
        _previous_row: int,
        _previous_column: int,
    ) -> None:
        if not 0 <= current_row < len(self._word_rows):
            self._selected_word = None
            self.word_start.clear()
            self.word_end.clear()
            self._update_word_controls()
            return
        self._selected_word = self._word_rows[current_row]
        line_index, word_index = self._selected_word
        word = self.timeline.lyrics.lines[line_index].words[word_index]
        line_overlay_prefix = f"{GENERATED_LYRIC_LINE_PREFIX}{line_index}-"
        word_overlay_id = f"{GENERATED_LYRIC_OVERLAY_PREFIX}{word.word_id}"
        available_overlay_ids = {
            overlay.overlay_id for overlay in self.timeline.text_overlays
        }
        line_overlay_id = next(
            (
                overlay_id for overlay_id in available_overlay_ids
                if overlay_id.startswith(line_overlay_prefix)
            ),
            None,
        )
        if line_overlay_id is not None:
            self.overlay_focus_requested.emit(line_overlay_id)
        elif word_overlay_id in available_overlay_ids:
            self.overlay_focus_requested.emit(word_overlay_id)
        self.word_start.setText(
            f"{word.start_seconds:.3f}" if word.start_seconds is not None else ""
        )
        self.word_end.setText(
            f"{word.end_seconds:.3f}" if word.end_seconds is not None else ""
        )
        self._update_word_controls()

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
        if self._alignment_thread is not None or self._transcription_thread is not None:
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

    def start_transcription(self) -> None:
        """Transcribe the project's single soundtrack into an editable draft."""
        if self._transcription_thread is not None or self._alignment_thread is not None:
            return
        if self.timeline is None or len(self.timeline.audio_tracks) != 1:
            self.status.setText("Automatic transcription requires exactly one soundtrack.")
            return
        soundtrack = self.timeline.audio_tracks[0]
        if soundtrack.start_seconds != 0 or soundtrack.source_in_seconds != 0:
            self.status.setText(
                "Automatic transcription currently requires a soundtrack starting at "
                "zero with no source in-point."
            )
            return
        language = self.language_code.text().strip()
        device = self.device.text().strip()
        if device not in {"cpu", "cuda"}:
            self.status.setText("Whisper device must be 'cpu' or 'cuda'.")
            return

        self.import_button.setEnabled(False)
        self.remove_button.setEnabled(False)
        self.align_button.setEnabled(False)
        self.transcribe_button.setEnabled(False)
        self.apply_transcript_button.setEnabled(False)
        self.transcription_model.setEnabled(False)
        self.language_code.setEnabled(False)
        self.device.setEnabled(False)
        self.progress_label.setText(
            "Transcribing the soundtrack locally in the background. The first run may "
            "download the selected Whisper model; larger models take longer."
        )
        self.status.setText(
            "Transcription is running. Existing project lyrics will not be changed "
            "until you review and apply the transcript."
        )
        thread = LyricTranscriptionThread(
            soundtrack.source_path,
            language,
            self.transcription_model.currentData(),
            device,
            self,
        )
        self._transcription_thread = thread
        thread.transcription_succeeded.connect(self._on_transcription_succeeded)
        thread.transcription_failed.connect(self._on_transcription_failed)
        thread.finished.connect(self._on_transcription_finished)
        thread.start()

    @Slot(str)
    def _on_transcription_succeeded(self, transcript: str) -> None:
        self.transcript_editor.setPlainText(transcript)
        self.status.setText(
            "Transcription complete. Correct the text and line breaks below, then "
            "choose 'Use corrected transcript' to load it into the lyric editor."
        )

    @Slot(str)
    def _on_transcription_failed(self, message: str) -> None:
        self.status.setText(
            f"Transcription failed; existing project lyrics were kept: {message}"
        )

    @Slot()
    def _on_transcription_finished(self) -> None:
        thread = self._transcription_thread
        self._transcription_thread = None
        if thread is not None:
            thread.deleteLater()
        self.import_button.setEnabled(True)
        self.transcription_model.setEnabled(True)
        self.language_code.setEnabled(True)
        self.device.setEnabled(True)
        self._populate()
        self.progress_label.setText(
            "Review the transcript before applying it. Then run word alignment to "
            "estimate word timings; automatic transcription does not create word timing."
        )

    def apply_transcription(self) -> bool:
        """Import the user's corrected transcript without changing it implicitly."""
        if (
            self.timeline is None
            or self._transcription_thread is not None
            or self._alignment_thread is not None
        ):
            return False
        try:
            document = import_lyrics(self.transcript_editor.toPlainText())
        except LyricImportError as exc:
            self.status.setText(f"Could not use corrected transcript: {exc}")
            return False
        self._apply_document(document)
        self.status.setText(
            f"Applied corrected transcript with {len(document.lines)} lyric line(s). "
            "Run word alignment when the wording is final."
        )
        return True

    def apply_word_timing(self) -> bool:
        """Apply a manually entered source-audio interval to the selected word."""
        if (
            self._selected_word is None
            or self.timeline is None
            or self.timeline.lyrics is None
            or self._alignment_thread is not None
        ):
            return False
        try:
            start = float(self.word_start.text().strip())
            end = float(self.word_end.text().strip())
            if not math.isfinite(start) or not math.isfinite(end):
                raise ValueError("Times must be finite numbers.")
            if len(self.timeline.audio_tracks) == 1:
                duration = self.timeline.audio_tracks[0].duration_seconds
                if start > duration or end > duration:
                    raise ValueError(
                        f"Word timings must fall within the soundtrack duration ({duration:.3f} s)."
                    )
            line_index, word_index = self._selected_word
            lines = list(self.timeline.lyrics.lines)
            line = lines[line_index]
            words = list(line.words)
            current = words[word_index]
            words[word_index] = LyricWord(
                text=current.text,
                start_seconds=start,
                end_seconds=end,
                word_id=current.word_id,
            )
            lines[line_index] = replace(line, words=words)
            document = replace(self.timeline.lyrics, lines=lines)
        except (ValueError, LyricImportError) as exc:
            self.status.setText(f"Invalid word timing: {exc}")
            return False

        selected = self._selected_word
        self._apply_document(document)
        self._restore_word_selection(selected)
        self.status.setText("Word timing updated. Save the project to keep this correction.")
        return True

    def clear_word_timing(self) -> bool:
        """Remove both timestamps from the selected word without changing its identity."""
        if (
            self._selected_word is None
            or self.timeline is None
            or self.timeline.lyrics is None
            or self._alignment_thread is not None
        ):
            return False
        selected = self._selected_word
        line_index, word_index = selected
        lines = list(self.timeline.lyrics.lines)
        line = lines[line_index]
        words = list(line.words)
        current = words[word_index]
        words[word_index] = LyricWord(text=current.text, word_id=current.word_id)
        lines[line_index] = replace(line, words=words)
        document = replace(self.timeline.lyrics, lines=lines)
        self._apply_document(document)
        self._restore_word_selection(selected)
        self.status.setText("Word timing cleared. Save the project to keep this change.")
        return True

    def generate_word_overlays(self) -> bool:
        """Create or refresh renderer-ready overlays from timed lyric words."""
        if (
            self.timeline is None
            or self._alignment_thread is not None
            or self._transcription_thread is not None
        ):
            return False
        try:
            updated = create_lyric_word_overlays(
                self.timeline,
                display_mode=self.lyric_display_mode.currentData(),
            )
        except LyricOverlayError as exc:
            self.status.setText(f"Could not create lyric overlays: {exc}")
            return False
        self.timeline = updated
        self._populate()
        self.timeline_changed.emit(updated)
        generated_prefix = (
            GENERATED_LYRIC_LINE_PREFIX
            if self.lyric_display_mode.currentData() == "line"
            else GENERATED_LYRIC_OVERLAY_PREFIX
        )
        count = sum(
            overlay.overlay_id.startswith(generated_prefix)
            for overlay in updated.text_overlays
        )
        description = (
            "lyric-line text box(es)" if generated_prefix == GENERATED_LYRIC_LINE_PREFIX
            else "word-synchronized text overlay(s)"
        )
        self.status.setText(
            f"Created {count} {description}. Review the appearance in the Text tab "
            "and save the project."
        )
        return True

    def select_word(self, word_id: str) -> bool:
        """Select a lyric word by its stable ID, returning whether it was found."""
        document = self.timeline.lyrics if self.timeline is not None else None
        if document is None:
            return False
        for line_index, line in enumerate(document.lines):
            for word_index, word in enumerate(line.words):
                if word.word_id == word_id:
                    try:
                        row = self._word_rows.index((line_index, word_index))
                    except ValueError:
                        return False
                    self.word_table.setCurrentCell(row, 0)
                    self.word_table.scrollToItem(self.word_table.item(row, 0))
                    return True
        return False

    def _restore_word_selection(self, selected: tuple[int, int]) -> None:
        try:
            row = self._word_rows.index(selected)
        except ValueError:
            return
        self.word_table.setCurrentCell(row, 0)

    def start_alignment(self) -> None:
        """Align the active lyric document against its single soundtrack."""
        if self._alignment_thread is not None or self._transcription_thread is not None:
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
        self.transcribe_button.setEnabled(False)
        self.apply_transcript_button.setEnabled(False)
        self.align_button.setEnabled(False)
        self.generate_overlays_button.setEnabled(False)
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
        self._update_word_controls()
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
        if self._alignment_thread is not None or self._transcription_thread is not None:
            return
        if self.timeline is None or self.timeline.lyrics is None:
            return
        updated = replace(self.timeline, lyrics=None)
        self.timeline = updated
        self._populate()
        self.status.setText("Lyrics removed from the project.")
        self.timeline_changed.emit(updated)

    def wait_for_transcription(self) -> None:
        """Wait for active local transcription before the owning window closes."""
        thread = self._transcription_thread
        if thread is not None and thread.isRunning():
            self.status.setText("Waiting for lyric transcription to finish before closing…")
            thread.wait()
            self._transcription_thread = None
            thread.deleteLater()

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
