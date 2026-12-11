"""Timeline overview, clip duration editing and lock controls."""

from __future__ import annotations

from dataclasses import replace
from pathlib import Path

from PySide6.QtCore import Qt, QTimer, Signal
from PySide6.QtGui import QDropEvent
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDialog,
    QDoubleSpinBox,
    QFormLayout,
    QHBoxLayout,
    QLabel,
    QMessageBox,
    QPushButton,
    QScrollArea,
    QSplitter,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from aesthetic_studio.gui.effects_dialog import EffectStackDialog
from aesthetic_studio.gui.timeline_canvas import TimelineCanvas
from aesthetic_studio.gui.waveform import WaveformAnalysisThread, WaveformData
from aesthetic_studio.project.models import (
    Timeline,
    TimelineItem,
    TimelineValidationError,
    VisualEffectLayer,
)


class _ReorderableTimelineTable(QTableWidget):
    """Table that supports internal row moves without crossing locked clips."""

    rows_reordered = Signal(object, str)

    def dropEvent(self, event: QDropEvent) -> None:
        selected_rows = self.selectionModel().selectedRows()
        if len(selected_rows) != 1:
            event.ignore()
            return
        source_row = selected_rows[0].row()
        target_row = self.indexAt(event.position().toPoint()).row()
        if target_row < 0:
            target_row = self.rowCount() - 1
        if source_row == target_row:
            event.ignore()
            return

        source_item = self.item(source_row, 0)
        target_item = self.item(target_row, 0)
      