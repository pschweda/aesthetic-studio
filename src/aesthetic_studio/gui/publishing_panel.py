"""Weekly publishing workbench: native schedulers and YouTube API hand-off."""

from __future__ import annotations

import sqlite3
from datetime import UTC, date, datetime, time
from pathlib import Path
from threading import Event
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from PySide6.QtCore import QItemSelection, QItemSelectionModel, QThread, QUrl, Signal
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import (
    QAbstractItemView,
    QApplication,
    QCheckBox,
    QComboBox,
    QDialog,
    QFileDialog,
    QFormLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QMessageBox,
    QPlainTextEdit,
    QProgressBar,
    QPushButton,
    QSpinBox,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from aesthetic_studio.publishing import (
    NATIVE_URLS,
    PublicationPost,
    PublicationQueue,
    plan_campaign,
)
from aesthetic_studio.youtube_publishing import (
    connect_youtube,
    schedule_youtube_post,
    validate_youtube_post,
    youtube_title,
)


STATUS_LABELS = {
    "queued": "Local only",
    "manual_review": "Verify in platform",
    "upload_unknown": "Upload outcome unknown",
    "private_uploaded": "Private — not scheduled",
    "scheduled_api": "Scheduled — API verified",
    "scheduled_manual": "Scheduled — user confirmed",
}


class _PublishingTask(QThread):
    message = Signal(str)

    def __init__(self, work, parent=None):
        super().__init__(parent)
        self.work = work
        self.stop = Event()
        self.result = None
        self.error = ""

    def run(self):
        try:
            self.result = self.work(self.message.emit, self.stop)
        except Exception as exc:
            self.error = (
                str(exc) if isinstance(exc, (ValueError, RuntimeError))
                else "Connection or API request failed. Check your account and try again."
            )


class _TaskDialog(QDialog):
    """Keep the parent alive while the worker is transferring a video."""

    def reject(self):
        pass

    def closeEvent(self, event):
        event.ignore()



class PublishingPanel(QWidget):
    """Prepare campaigns and review the local queue."""

    def __init__(self, parent=None, queue_path: Path | None = None) -> None:
        super().__init__(parent)
        self.queue = PublicationQueue(queue_path or Path(".local/publishing.sqlite3"))
        self.pending = []
        self.youtube_connection = None
        self.native_accounts = {}
        layout = QVBoxLayout(self)
        self.summary = QLabel()
        self.summary.setWordWrap(True)
        layout.addWidget(self.summary)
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
        self.captions.setPlaceholderText("One caption variation per line")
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
            ("Clear videos", self.videos.clear),
            ("Preview campaign", self.preview),
            ("Save preview to queue", self.save),
            ("Show saved queue", self.refresh),
            ("Remove selected saved posts", self.remove),
        ):
            button = QPushButton(label)
            button.clicked.connect(callback)
            buttons.addWidget(button)
        layout.addLayout(buttons)
        filters = QHBoxLayout()
        filters.addWidget(QLabel("Campaign"))
        self.campaign_filter = QComboBox()
        self.campaign_filter.addItem("All campaigns", None)
        self.campaign_filter.currentIndexChanged.connect(self.filter_rows)
        filters.addWidget(self.campaign_filter)
        filters.addWidget(QLabel("Platform"))
        self.platform_filter = QComboBox()
        self.platform_filter.addItems(
            ["All", "YouTube", "Instagram", "TikTok", "Native (IG/TikTok)"]
        )
        self.platform_filter.currentIndexChanged.connect(self.filter_rows)
        filters.addWidget(self.platform_filter)
        select_all = QPushButton("Select all visible rows")
        select_all.clicked.connect(self.select_visible)
        filters.addWidget(select_all)
        filters.addStretch()
        layout.addLayout(filters)
        self.table = QTableWidget(0, 8)
        self.table.setHorizontalHeaderLabels(
            ["Campaign", "Video", "Platform", "Scheduled local time", "Caption",
             "Hand-off status", "Account / channel", "Remote reference"]
        )
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self.table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        layout.addWidget(self.table, 1)
        actions = QHBoxLayout()
        for label, callback in (
            ("Connect YouTube…", self.connect_account),
            ("Schedule selected YouTube…", self.schedule_youtube),
            ("Native scheduling guide…", self.guide_native),
            ("Reset unconfirmed…", self.reset_review),
        ):
            button = QPushButton(label)
            button.clicked.connect(callback)
            actions.addWidget(button)
        layout.addLayout(actions)
        self.connected = QLabel("YouTube: not connected (session-only authorization)")
        layout.addWidget(self.connected)
        self.zone.editingFinished.connect(self.refresh_if_saved)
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

    def display_zone(self):
        try:
            return ZoneInfo(self.zone.text())
        except (ValueError, ZoneInfoNotFoundError):
            return UTC

    def refresh_if_saved(self):
        if self.saved_view:
            self.refresh()

    def show_rows(self, rows: list[PublicationPost]) -> None:
        self.rows = rows
        previous = self.campaign_filter.currentData()
        self.campaign_filter.blockSignals(True)
        self.campaign_filter.clear()
        self.campaign_filter.addItem("All campaigns", None)
        for campaign in sorted({post.campaign for post in rows}):
            self.campaign_filter.addItem(campaign, campaign)
        index = self.campaign_filter.findData(previous)
        self.campaign_filter.setCurrentIndex(max(0, index))
        self.campaign_filter.blockSignals(False)
        self.table.setRowCount(len(rows))
        zone = self.display_zone()
        for index, post in enumerate(rows):
            status = STATUS_LABELS.get(post.status, post.status)
            if post.handed_off and post.scheduled_at <= datetime.now(UTC):
                status += " (time passed; check platform)"
            values = (
                post.campaign, post.video, post.platform,
                post.scheduled_at.astimezone(zone).strftime("%Y-%m-%d %H:%M %Z"),
                post.caption, status, post.account, post.remote_id,
            )
            for column, value in enumerate(values):
                item = QTableWidgetItem(str(value))
                if column == 5:
                    item.setToolTip(post.detail)
                self.table.setItem(index, column, item)
        self.table.resizeColumnsToContents()
        self.table.setColumnWidth(1, 200)
        self.table.setColumnWidth(4, 200)
        self.filter_rows()

    def update_summary(self):
        campaign = self.campaign_filter.currentData()
        rows = [post for post in self.rows if campaign is None or post.campaign == campaign]
        count = sum(post.handed_off for post in rows)
        remaining = len(rows) - count
        if not self.saved_view:
            self.summary.setText(f"Preview: {len(rows)} planned posts. Save before scheduling.")
        elif remaining:
            self.summary.setText(
                f"{count}/{len(rows)} handed off · {remaining} still need attention. "
                "Local records do not publish on their own."
            )
        elif rows:
            self.summary.setText(
                f"{count}/{len(rows)} handed off to native schedulers. "
                "No PC/server is needed for release; verify processing in each platform."
            )
        else:
            self.summary.setText("Import rendered videos and plan a campaign.")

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
            )
        except (ValueError, ZoneInfoNotFoundError) as exc:
            self.pending = []
            QMessageBox.warning(self, "Invalid campaign", str(exc))
            return
        self.saved_view = False
        self.show_rows([PublicationPost(*row) for row in self.pending])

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
            self.show_rows(self.queue.posts())
        except (sqlite3.Error, OSError) as exc:
            QMessageBox.warning(self, "Queue error", str(exc))

    def remove(self) -> None:
        if not self.saved_view:
            return
        ids = {self.rows[item.row()].id for item in self.table.selectedItems()}
        if ids and QMessageBox.question(
            self, "Remove posts", f"Remove {len(ids)} local drafts?"
        ) == QMessageBox.StandardButton.Yes:
            try:
                self.queue.remove(list(ids))
            except (ValueError, sqlite3.Error) as exc:
                QMessageBox.warning(self, "Queue", str(exc))
            self.refresh()

    def filter_rows(self):
        if not hasattr(self, "platform_filter") or not hasattr(self, "rows"):
            return
        choice = self.platform_filter.currentText()
        campaign = self.campaign_filter.currentData()
        self.table.clearSelection()
        for index, post in enumerate(self.rows):
            visible = (
                choice == "All" or choice == post.platform
                or (choice == "Native (IG/TikTok)" and post.platform in {"Instagram", "TikTok"})
            )
            self.table.setRowHidden(
                index, not (visible and (campaign is None or campaign == post.campaign))
            )
        self.update_summary()

    def select_visible(self):
        self.table.clearSelection()
        selection = QItemSelection()
        model = self.table.model()
        for row in range(self.table.rowCount()):
            if not self.table.isRowHidden(row):
                selection.select(
                    model.index(row, 0), model.index(row, self.table.columnCount() - 1)
                )
        self.table.selectionModel().select(
            selection,
            QItemSelectionModel.SelectionFlag.Select | QItemSelectionModel.SelectionFlag.Rows,
        )

    def selected_posts(self) -> list[PublicationPost]:
        if not self.saved_view:
            QMessageBox.information(self, "Save campaign", "Save the preview first.")
            return []
        rows = sorted({
            item.row() for item in self.table.selectedItems()
            if not self.table.isRowHidden(item.row())
        })
        return [self.rows[index] for index in rows]

    def _run_task(self, title, work, *, stoppable=False):
        dialog = _TaskDialog(self)
        dialog.setWindowTitle(title)
        layout = QVBoxLayout(dialog)
        message = QLabel("Working…")
        message.setWordWrap(True)
        layout.addWidget(message)
        bar = QProgressBar()
        bar.setRange(0, 0)
        layout.addWidget(bar)
        worker = _PublishingTask(work, dialog)
        if stoppable:
            stop = QPushButton("Stop after current video")
            stop.clicked.connect(worker.stop.set)
            stop.clicked.connect(lambda: stop.setEnabled(False))
            layout.addWidget(stop)
        worker.message.connect(message.setText)
        worker.finished.connect(dialog.accept)
        dialog.resize(500, 140)
        worker.start()
        dialog.exec()
        worker.wait()
        if worker.error:
            QMessageBox.warning(self, title, worker.error)
        return worker.result

    def connect_account(self):
        path, _ = QFileDialog.getOpenFileName(
            self, "Google OAuth Desktop app credentials", "", "Credentials (*.json)"
        )
        if not path:
            return
        self.youtube_connection = None
        self.connected.setText("YouTube: not connected")

        def work(progress, _stop):
            progress(
                "Authorize the desired channel in your browser. This may take up to 3 minutes."
            )
            return connect_youtube(path)

        result = self._run_task("Connect YouTube", work)
        if result is not None:
            self.youtube_connection = result
            _, channel_id, title = result
            self.connected.setText(f"YouTube: {title} ({channel_id}) · session-only")

    def schedule_youtube(self):
        selected = self.selected_posts()
        if not selected:
            return
        if any(post.platform != "YouTube" for post in selected):
            QMessageBox.warning(self, "YouTube", "Select only the YouTube rows to upload.")
            return
        if len({post.campaign for post in selected}) != 1:
            QMessageBox.warning(self, "YouTube", "Select one campaign at a time.")
            return
        posts = [post for post in selected if not post.handed_off]
        if not posts:
            return
        if self.youtube_connection is None:
            QMessageBox.warning(self, "YouTube", "Connect your YouTube channel first.")
            return
        service, channel_id, channel_title = self.youtube_connection
        try:
            for post in posts:
                validate_youtube_post(post)
                if post.account and post.account != channel_id:
                    raise ValueError("A selected post is associated with a different channel.")
        except ValueError as exc:
            QMessageBox.warning(self, "YouTube preflight", str(exc))
            return

        dialog = QDialog(self)
        dialog.setWindowTitle("Confirm YouTube batch")
        layout = QVBoxLayout(dialog)
        summary = QLabel(
            f"{len(posts)} posts for {posts[0].campaign}\n"
            f"Target: {channel_title} ({channel_id})\n"
            "Videos will upload privately, then be scheduled to become public."
        )
        summary.setWordWrap(True)
        layout.addWidget(summary)
        form = QFormLayout()
        prefix = QLineEdit()
        prefix.setPlaceholderText("Optional artist/title prefix")
        audience = QComboBox()
        synthetic = QComboBox()
        paid = QComboBox()
        for combo in (audience, synthetic, paid):
            combo.addItems(["Choose…", "No", "Yes"])
        form.addRow("Title prefix", prefix)
        form.addRow("Made for kids?", audience)
        form.addRow("Realistic altered/synthetic content?", synthetic)
        form.addRow("Paid promotion?", paid)
        layout.addLayout(form)
        titles = QPlainTextEdit()
        titles.setReadOnly(True)

        def update_titles():
            titles.setPlainText("\n".join(
                f"{post.scheduled_at.astimezone(self.display_zone()):%Y-%m-%d %H:%M %Z}"
                f" — {youtube_title(post, prefix.text())}"
                for post in posts
            ))

        prefix.textChanged.connect(update_titles)
        update_titles()
        layout.addWidget(titles)
        consent = QCheckBox(
            "I approve these titles, times, audience settings and the public schedule "
            "on the selected channel."
        )
        layout.addWidget(consent)
        submit = QPushButton("Upload and schedule batch")

        def update_consent():
            submit.setEnabled(
                consent.isChecked() and all(
                    combo.currentIndex() > 0 for combo in (audience, synthetic, paid)
                )
            )

        for combo in (audience, synthetic, paid):
            combo.currentIndexChanged.connect(update_consent)
        consent.toggled.connect(update_consent)
        prefix.textChanged.connect(lambda: consent.setChecked(False))
        submit.clicked.connect(dialog.accept)
        layout.addWidget(submit)
        update_consent()
        dialog.resize(640, 380)
        if not dialog.exec():
            return
        options = {
            "made_for_kids": audience.currentIndex() == 2,
            "synthetic_media": synthetic.currentIndex() == 2,
            "paid_promotion": paid.currentIndex() == 2,
            "title_prefix": prefix.text(),
        }

        def work(progress, stop):
            completed = 0
            failures = []
            for index, post in enumerate(posts, 1):
                if stop.is_set():
                    break
                progress(f"{index}/{len(posts)} · {Path(post.video).name}")
                try:
                    schedule_youtube_post(
                        self.queue, post.id, service, channel_id, progress=progress, **options
                    )
                    completed += 1
                except (ValueError, RuntimeError) as exc:
                    failures.append(f"{Path(post.video).name}: {exc}")
                    # Stop after the first failure so stale credentials or API limits
                    # do not cause repeated uncertain uploads.
                    break
            return completed, failures

        result = self._run_task("Schedule YouTube batch", work, stoppable=True)
        self.refresh()
        if result is not None:
            completed, failures = result
            message = f"{completed}/{len(posts)} schedules confirmed by YouTube."
            if failures:
                message += "\n" + "\n".join(failures)
            QMessageBox.information(self, "YouTube batch", message)

    def guide_native(self):
        selected = self.selected_posts()
        posts = sorted(
            (post for post in selected if not post.handed_off),
            key=lambda post: (post.platform, post.scheduled_at),
        )
        if not posts:
            return
        if len({post.campaign for post in posts}) != 1:
            QMessageBox.warning(self, "Native scheduling", "Select one campaign at a time.")
            return
        for index, post in enumerate(posts, 1):
            try:
                # A previous attempt may already be scheduled remotely. Never
                # encourage a second upload without inspecting the calendar.
                self.queue.start_manual(post.id)
            except ValueError as exc:
                QMessageBox.warning(self, "Native scheduling", str(exc))
                break
            if not self._native_step(post, index, len(posts)):
                break
        self.refresh()

    def _native_step(self, post: PublicationPost, index: int, total: int) -> bool:
        dialog = QDialog(self)
        dialog.setWindowTitle(f"{post.platform} scheduling · {index}/{total}")
        layout = QVBoxLayout(dialog)
        instructions = {
            "Instagram": "In Meta Business Suite choose the Instagram account and Create reel.",
            "TikTok": "In TikTok Studio choose Upload and the Schedule option.",
            "YouTube": "In YouTube Studio inspect Content or choose Create → Upload videos.",
        }
        help_text = QLabel(
            instructions[post.platform] + "\n"
            "First inspect existing drafts/schedules, especially after an interrupted attempt. "
            "Upload the file, paste the caption, choose the exact future time and click "
            "the platform's Schedule control. Verify the resulting entry before confirming here."
        )
        help_text.setWordWrap(True)
        layout.addWidget(help_text)
        if post.remote_id:
            layout.addWidget(QLabel(f"Existing remote reference: {post.remote_id}"))
        local_time = post.scheduled_at.astimezone(self.display_zone())
        form = QFormLayout()
        path = QLineEdit(str(Path(post.video).resolve()))
        path.setReadOnly(True)
        caption = QPlainTextEdit(post.caption)
        caption.setReadOnly(True)
        caption.setMaximumHeight(100)
        scheduled = QLineEdit(local_time.strftime("%Y-%m-%d %H:%M:%S %Z (UTC%z)"))
        scheduled.setReadOnly(True)
        account = QLineEdit()
        account.setPlaceholderText("Account or channel shown in the platform")
        account.setText(self.native_accounts.get((post.campaign, post.platform), ""))
        reference = QLineEdit()
        reference.setPlaceholderText("Optional post ID / calendar reference")

        def copy_row(widget, value):
            row = QHBoxLayout()
            row.addWidget(widget)
            button = QPushButton("Copy")
            button.clicked.connect(lambda: QApplication.clipboard().setText(value))
            row.addWidget(button)
            return row

        form.addRow("Video", copy_row(path, path.text()))
        form.addRow("Caption", copy_row(caption, post.caption))
        form.addRow("Schedule", copy_row(scheduled, scheduled.text()))
        form.addRow("UTC", QLabel(post.scheduled_utc))
        form.addRow("Verified account", account)
        form.addRow("Remote reference", reference)
        layout.addLayout(form)
        open_button = QPushButton(f"Open {post.platform} scheduler")
        open_button.clicked.connect(
            lambda: QDesktopServices.openUrl(QUrl(NATIVE_URLS[post.platform]))
        )
        layout.addWidget(open_button)
        checked = QCheckBox(
            "I checked the account, video, caption and exact date/time in the platform calendar."
        )
        layout.addWidget(checked)
        confirm = QPushButton("Confirm scheduled and continue")
        confirm.setEnabled(False)

        def update():
            confirm.setEnabled(checked.isChecked() and bool(account.text().strip()))

        checked.toggled.connect(update)
        account.textChanged.connect(update)
        confirm.clicked.connect(dialog.accept)
        layout.addWidget(confirm)
        cancel = QPushButton("Stop — leave unconfirmed")
        cancel.clicked.connect(dialog.reject)
        layout.addWidget(cancel)
        dialog.resize(650, 400)
        if not dialog.exec():
            return False
        try:
            self.queue.confirm_manual(post.id, account.text(), reference.text())
            self.native_accounts[(post.campaign, post.platform)] = account.text().strip()
        except (ValueError, sqlite3.Error) as exc:
            QMessageBox.warning(self, "Not confirmed", str(exc))
            return False
        return True

    def reset_review(self):
        selected = self.selected_posts()
        if not selected:
            return
        if any(
            post.status not in {"manual_review", "upload_unknown"} or post.remote_id
            for post in selected
        ):
            QMessageBox.warning(
                self, "Reset", "Only unconfirmed rows without a known remote ID can be reset."
            )
            return
        if QMessageBox.question(
            self, "Confirm inspection",
            "Have you checked every selected platform and account and confirmed that "
            "none of these videos were uploaded or scheduled? Resetting could otherwise "
            "create duplicate posts.",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        ) != QMessageBox.StandardButton.Yes:
            return
        try:
            for post in selected:
                self.queue.reset_review(post.id)
        except (ValueError, sqlite3.Error) as exc:
            QMessageBox.warning(self, "Reset", str(exc))
        self.refresh()
