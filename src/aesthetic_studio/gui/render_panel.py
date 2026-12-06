"""Desktop controls for rendering the active timeline to MP4."""

from __future__ import annotations

import re
from pathlib import Path

from PySide6.QtCore import QObject, QThread, Signal, Slot
from PySide6.QtWidgets import (
    QCheckBox,
    QFileDialog,
    QFormLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QProgressBar,
    QPushButton,
    QSpinBox,
    QVBoxLayout,
    QWidget,
)

from aesthetic_studio.project.models import Timeline
from aesthetic_studio.rendering import FFmpegRenderResult, render_timeline


class RenderWorker(QObject):
    """Run the synchronous renderer away from the GUI thread."""

    finished = Signal(object)
    failed = Signal(str)

    def __init__(
        self,
        timeline: Timeline,
        output_path: str,
        *,
        overwrite: bool,
        timeout_seconds: float | None,
    ) -> None:
        super().__init__()
        self.timeline = timeline
        self.output_path = output_path
        self.overwrite = overwrite
        self.timeout_seconds = timeout_seconds

    @Slot()
    def run(self) -> None:
        try:
            result = render_timeline(
                self.timeline,
                self.output_path,
                overwrite=self.overwrite,
                timeout_seconds=self.timeout_seconds,
            )
        except Exception as exc:
            self.failed.emit(str(exc))
        else:
            self.finished.emit(result)


class RenderSettingsPanel(QWidget):
    """Render the active project and report verified output metadata."""

    render_completed = Signal(object)
    render_failed = Signal(str)

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.timeline: Timeline | None = None
        self.project_path: Path | None = None
        self._output_customized = False
        self._thread: QThread | None = None
        self._worker: RenderWorker | None = None
        self._build_layout()

    def _build_layout(self) -> None:
        root = QVBoxLayout(self)
        form = QFormLayout()

        output_row = QHBoxLayout()
        self.output_path = QLineEdit(".local/renders/untitled-project.mp4", self)
        self.output_path.textEdited.connect(self._mark_output_customized)
        output_row.addWidget(self.output_path, 1)
        browse = QPushButton("Browse…", self)
        browse.clicked.connect(self._choose_output)
        output_row.addWidget(browse)
        form.addRow("MP4 output", output_row)

        self.overwrite = QCheckBox("Replace an existing output file", self)
        form.addRow("Overwrite", self.overwrite)

        self.timeout = QSpinBox(self)
        self.timeout.setRange(0, 86400)
        self.timeout.setValue(0)
        self.timeout.setSpecialValueText("No time limit")
        self.timeout.setSuffix(" s")
        form.addRow("Render timeout", self.timeout)

        root.addLayout(form)
        self.project_label = QLabel("No active project", self)
        self.project_label.setWordWrap(True)
        root.addWidget(self.project_label)

        self.render_button = QPushButton("Render MP4", self)
        self.render_button.clicked.connect(self.start_render)
        root.addWidget(self.render_button)

        self.progress = QProgressBar(self)
        self.progress.setRange(0, 0)
        self.progress.setTextVisible(False)
        self.progress.hide()
        root.addWidget(self.progress)

        self.status_label = QLabel(
            "Rendering runs in the background. The indicator shows activity, "
            "not a percentage estimate.",
            self,
        )
        self.status_label.setWordWrap(True)
        root.addWidget(self.status_label)
        root.addStretch(1)

    def set_project(self, timeline: Timeline, path: str | Path | None) -> None:
        """Set the project that the next render action will use."""
        self.timeline = timeline
        self.project_path = Path(path) if path is not None else None
        self.project_label.setText(
            f"{timeline.name}: {len(timeline.items)} visual item(s), "
            f"{timeline.duration_seconds:.2f} seconds, "
            f"{timeline.width} × {timeline.height} at {timeline.frame_rate:g} fps"
        )
        if not self._output_customized:
            if self.project_path is not None:
                stem = self.project_path.stem
            else:
                stem = re.sub(r"[^A-Za-z0-9._-]+", "-", timeline.name).strip("-")
                stem = stem or "untitled-project"
            self.output_path.setText(f".local/renders/{stem}.mp4")

    def _mark_output_customized(self, _text: str) -> None:
        self._output_customized = True

    def _choose_output(self) -> None:
        selected, _ = QFileDialog.getSaveFileName(
            self,
            "Choose MP4 output",
            self.output_path.text(),
            "MP4 video (*.mp4)",
        )
        if selected:
            self.output_path.setText(selected)
            self._output_customized = True

    def start_render(self) -> None:
        """Start a background render for the currently selected project."""
        if self._thread is not None:
            return
        if self.timeline is None:
            self.status_label.setText("There is no active project to render.")
            return

        output = self.output_path.text().strip()
        if not output:
            self.status_label.setText("Choose an output path before rendering.")
            return
        timeout = self.timeout.value() or None

        self.render_button.setEnabled(False)
        self.progress.show()
        self.status_label.setText("Rendering MP4… This may take a while.")
        self._thread = QThread(self)
        self._worker = RenderWorker(
            self.timeline,
            output,
            overwrite=self.overwrite.isChecked(),
            timeout_seconds=timeout,
        )
        self._worker.moveToThread(self._thread)
        self._thread.started.connect(self._worker.run)
        self._worker.finished.connect(self._on_render_succeeded)
        self._worker.failed.connect(self._on_render_failed)
        self._worker.finished.connect(self._thread.quit)
        self._worker.failed.connect(self._thread.quit)
        self._thread.finished.connect(self._worker.deleteLater)
        self._thread.finished.connect(self._on_thread_finished)
        self._thread.start()

    @Slot(object)
    def _on_render_succeeded(self, result: FFmpegRenderResult) -> None:
        size_mib = result.file_size_bytes / (1024 * 1024)
        soundtrack = "with soundtrack" if result.has_audio else "without soundtrack"
        self.status_label.setText(
            f"Render complete: {result.output_path}\n"
            f"{result.duration_seconds:.2f} s · {result.width} × {result.height} · "
            f"{size_mib:.1f} MiB · {soundtrack}"
        )
        self.render_completed.emit(result)

    @Slot(str)
    def _on_render_failed(self, message: str) -> None:
        self.status_label.setText(f"Render failed: {message}")
        self.render_failed.emit(message)

    @Slot()
    def _on_thread_finished(self) -> None:
        self._thread = None
        self._worker = None
        self.progress.hide()
        self.render_button.setEnabled(True)
