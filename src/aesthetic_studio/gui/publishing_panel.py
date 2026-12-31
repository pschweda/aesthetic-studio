"""Local publishing campaign planner."""

from __future__ import annotations

import sqlite3
from datetime import date, time
from pathlib import Path
from zoneinfo import ZoneInfoNotFoundError

from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QFileDialog,
    QFormLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QSpinBox,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from aesthetic_studio.publishing import PublicationQueue, plan_campaign
from aesthetic_studio.text.post_export import read_post_manifest


class PublishingPanel(QWidget):
    """Prepare campaigns and review the local queue."""

    def __init__(self, parent=None, queue_path: Path | None = None) -> None:
        super().__init__(parent)
        self.queue = PublicationQueue(queue_path or Path(".local/publishing.sqlite3"))
        self.pending = []
        self.video_captions: dict[str, str] = {}
        layout = QVBoxLayout(self)
        layout.addWidget(QLabel("Publishing planner — local drafts, not live posts"))
        form = QFormLayout()
        self.name = QLineEdit()
        self.start = QLineEdit(date.today().isoformat())
        self.days = QSpinBox()
        self.days.setRange(1, 366)
        self.days.setValue(7)
        self.times = QLineEdit("12:00, 18:00")
        self.zone = QLineEdit("Europe/Berlin")
        self.strategy = QComboBox()
        self.strategy.addItems(["Balanced", "Random", "Sequential"])
        self.captions = QPlainTextEdit()
        self.captions.setPlaceholderText("Manual fallback captions (one variation per line)")
        self.captions.setMaximumHeight(90)
        for label, field in (
            ("Campaign", self.name),
            ("Start date (YYYY-MM-DD)", self.start),
            ("Duration (days)", self.days),
            ("Posting times", self.times),
            ("Time zone (IANA)", self.zone),
            ("Caption strategy", self.strategy),
            ("Captions", self.captions),
        ):
            form.addRow(label, field)
        self.weekdays = [
            QCheckBox(day) for day in ("Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun")
        ]
        day_row = QHBoxLayout()
        for checkbox in self.weekdays:
            checkbox.setChecked(True)
            day_row.addWidget(checkbox)
        form.addRow("Weekdays", day_row)
        self.platforms = [QCheckBox(p) for p in ("Instagram", "TikTok", "YouTube")]
        platform_row = QHBoxLayout()
        for checkbox in self.platforms:
            checkbox.setChecked(True)
            platform_row.addWidget(checkbox)
        form.addRow("Platforms", platform_row)
        layout.addLayout(form)
        self.videos = QListWidget()
        self.videos.setMaximumHeight(100)
        layout.addWidget(self.videos)
        buttons = QHBoxLayout()
        for label, callback in (
            ("Import videos", self.import_videos),
            ("Import hooks & captions", self.import_manifest),
            ("Clear videos", self.clear_videos),
            ("Preview campaign", self.preview),
            ("Save preview to queue", self.save),
            ("Show saved queue", self.refresh),
            ("Remove selected saved posts", self.remove),
        ):
            button = QPushButton(label)
            button.clicked.connect(callback)
            buttons.addWidget(button)
        layout.addLayout(buttons)
        self.table = QTableWidget(0, 5)
        self.table.setHorizontalHeaderLabels(
            ["Campaign", "Video", "Platform", "Scheduled UTC", "Caption"]
        )
        self.table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        layout.addWidget(self.table, 1)
        self.saved_view = True
        self.refresh()

    def import_videos(self) -> None:
        paths, _ = QFileDialog.getOpenFileNames(
            self, "Import rendered videos", "", "Video (*.mp4 *.mov)"
        )
        existing = {self.videos.item(i).text() for i in range(self.videos.count())}
        for path in paths:
            if path not in existing:
                self.videos.addItem(path)
                existing.add(path)

    def clear_videos(self) -> None:
        self.videos.clear()
        self.video_captions.clear()

    def import_manifest(self) -> None:
        path, _ = QFileDialog.getOpenFileName(
            self, "Import render hooks & captions", "", "Render manifest (*.csv)"
        )
        if not path:
            return
        try:
            rows = read_post_manifest(Path(path))
        except (OSError, ValueError) as exc:
            QMessageBox.warning(self, "Invalid manifest", str(exc))
            return
        existing = {self.videos.item(i).text() for i in range(self.videos.count())}
        for video, caption in rows:
            if video not in existing:
                self.videos.addItem(video)
                existing.add(video)
            self.video_captions[video] = caption

    def show_rows(self, rows: list[tuple]) -> None:
        self.rows = rows
        self.table.setRowCount(len(rows))
        for index, row in enumerate(rows):
            for column, value in enumerate(row[1:]):
                self.table.setItem(index, column, QTableWidgetItem(str(value)))

    def preview(self) -> None:
        try:
            self.pending = plan_campaign(
                self.name.text(),
                [self.videos.item(i).text() for i in range(self.videos.count())],
                [p.text() for p in self.platforms if p.isChecked()],
                date.fromisoformat(self.start.text()),
                self.days.value(),
                {i for i, day in enumerate(self.weekdays) if day.isChecked()},
                [time.fromisoformat(t.strip()) for t in self.times.text().split(",")],
                [c.strip() for c in self.captions.toPlainText().splitlines() if c.strip()],
                self.strategy.currentText(),
                self.zone.text(),
                video_captions=self.video_captions,
            )
        except (ValueError, ZoneInfoNotFoundError) as exc:
            self.pending = []
            QMessageBox.warning(self, "Invalid campaign", str(exc))
            return
        self.saved_view = False
        self.show_rows(self.pending)

    def save(self) -> None:
        if not self.pending or self.saved_view:
            return
        try:
            self.queue.add(self.pending)
        except sqlite3.Error as exc:
            QMessageBox.warning(self, "Queue error", str(exc))
            return
        self.pending = []
        self.refresh()

    def refresh(self) -> None:
        self.saved_view = True
        try:
            self.show_rows(self.queue.list())
        except (sqlite3.Error, OSError) as exc:
            QMessageBox.warning(self, "Queue error", str(exc))

    def remove(self) -> None:
        if not self.saved_view:
            return
        ids = {self.rows[item.row()][0] for item in self.table.selectedItems()}
        if ids and QMessageBox.question(
            self, "Remove posts", f"Remove {len(ids)} local drafts?"
        ) == QMessageBox.StandardButton.Yes:
            self.queue.remove(list(ids))
            self.refresh()
