"""Independent PySide6 interface for URL research and local-image queue preparation."""

from __future__ import annotations

import hashlib
import html
from pathlib import Path

from PySide6.QtCore import QObject, Qt, QThread, Signal
from PySide6.QtGui import QPixmap
from PySide6.QtWidgets import (
    QCheckBox,
    QFileDialog,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMainWindow,
    QMessageBox,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QTabWidget,
    QTextEdit,
    QVBoxLayout,
    QWidget,
)

from aesthetic_studio.source_finder.downloader import download_candidate
from aesthetic_studio.source_finder.folder_queue import (
    FolderQueueError,
    FolderScanReport,
    load_folder_queue,
    save_folder_queue,
    scan_image_folder,
)
from aesthetic_studio.source_finder.folder_research import research_folder_queue
from aesthetic_studio.source_finder.models import AssetCandidate, ResolutionResult
from aesthetic_studio.source_finder.service import resolve_sources


def _set_link_cell(table: QTableWidget, row: int, column: int, label: str, url: str) -> None:
    """Render a URL as a clickable external link in a results table."""
    if not url.startswith(("https://", "http://")):
        table.setItem(row, column, QTableWidgetItem(label))
        return
    link = QLabel(
        f'<a href="{html.escape(url, quote=True)}">{html.escape(label or url)}</a>'
    )
    link.setTextFormat(Qt.TextFormat.RichText)
    link.setTextInteractionFlags(Qt.TextInteractionFlag.TextBrowserInteraction)
    link.setOpenExternalLinks(True)
    link.setToolTip(url)
    # Keep the URL in the backing item for existing selection/download logic.
    table.setItem(row, column, QTableWidgetItem(url))
    table.setCellWidget(row, column, link)


class _ResolveWorker(QObject):
    progress = Signal(int, int, object)
    finished = Signal(object)

    def __init__(self, urls: list[str], pinterest_token: str, serpapi_key: str) -> None:
        super().__init__()
        self.urls = urls
        self.pinterest_token = pinterest_token
        self.serpapi_key = serpapi_key

    def run(self) -> None:
        results = resolve_sources(
            self.urls,
            pinterest_token=self.pinterest_token or None,
            serpapi_key=self.serpapi_key or None,
            progress_callback=self.progress.emit,
        )
        self.finished.emit(results)


class _FolderScanWorker(QObject):
    finished = Signal(object)
    failed = Signal(str)

    def __init__(self, folder: str, recursive: bool) -> None:
        super().__init__()
        self.folder = folder
        self.recursive = recursive

    def run(self) -> None:
        try:
            self.finished.emit(scan_image_folder(self.folder, recursive=self.recursive))
        except Exception as exc:
            self.failed.emit(str(exc))


class _FolderResearchWorker(QObject):
    progress = Signal(int, int, object)
    finished = Signal(object)
    failed = Signal(str)

    def __init__(
        self, report: FolderScanReport, api_key: str, manifest_path: Path, retry_failed: bool
    ) -> None:
        super().__init__()
        self.report = report
        self.api_key = api_key
        self.manifest_path = manifest_path
        self.retry_failed = retry_failed

    def run(self) -> None:
        try:
            result = research_folder_queue(
                self.report,
                serpapi_key=self.api_key,
                manifest_path=self.manifest_path,
                retry_failed=self.retry_failed,
                progress_callback=self.progress.emit,
            )
        except Exception as exc:
            self.failed.emit(f"{type(exc).__name__}: {exc}")
            return
        self.finished.emit(result)


class SourceFinderWindow(QMainWindow):
    """A standalone workspace; it does not open or modify Aesthetic Studio projects."""

    def __init__(
        self,
        *,
        pinterest_token: str = "",
        serpapi_key: str = "",
        initial_tab: str = "url",
    ) -> None:
        super().__init__()
        self.setWindowTitle("Asset Source Finder — Aesthetic Studio")
        self.resize(1180, 800)
        self._results: list[ResolutionResult] = []
        self._folder_report: FolderScanReport | None = None
        self._thread: QThread | None = None
        self._worker: _ResolveWorker | None = None
        self._folder_thread: QThread | None = None
        self._folder_worker: _FolderScanWorker | None = None
        self._research_thread: QThread | None = None
        self._research_worker: _FolderResearchWorker | None = None
        self._build_url_tab(pinterest_token, serpapi_key)
        self._build_folder_tab()

        self.tabs = QTabWidget()
        self.tabs.addTab(self.url_tab, "URL research")
        self.tabs.addTab(self.folder_tab, "Local image folder")
        self.setCentralWidget(self.tabs)
        if initial_tab not in {"url", "folder"}:
            raise ValueError("initial_tab must be either 'url' or 'folder'.")
        self.tabs.setCurrentWidget(self.folder_tab if initial_tab == "folder" else self.url_tab)

    def _build_url_tab(self, pinterest_token: str, serpapi_key: str) -> None:
        self.url_tab = QWidget()
        layout = QVBoxLayout(self.url_tab)
        self.pinterest_token = QLineEdit(pinterest_token)
        self.pinterest_token.setEchoMode(QLineEdit.EchoMode.Password)
        self.serpapi_key = QLineEdit(serpapi_key)
        self.serpapi_key.setEchoMode(QLineEdit.EchoMode.Password)
        self.links = QTextEdit()
        self.links.setPlaceholderText(
            "Paste one Pinterest Pin URL per line. "
            "Direct public image, GIF and video URLs are also accepted."
        )
        self.table = QTableWidget(0, 7)
        self.table.setHorizontalHeaderLabels(
            ["Type", "Source", "Resolution", "Score", "Title", "Media URL", "Source page"]
        )
        self.table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        self.table.setSelectionMode(QTableWidget.SelectionMode.SingleSelection)
        self.table.horizontalHeader().setStretchLastSection(True)
        self.status = QLabel(
            "Ready. Paste multiple inputs to research them sequentially in one run."
        )
        self.search_button = QPushButton("Find exact image sources")
        self.download_button = QPushButton("Download selected candidate")
        self.search_button.clicked.connect(self._start_search)
        self.download_button.clicked.connect(self._download_selected)

        layout.addWidget(QLabel("Pinterest links / direct media URLs"))
        layout.addWidget(self.links, 2)
        credentials = QHBoxLayout()
        credentials.addWidget(QLabel("Pinterest API token"))
        credentials.addWidget(self.pinterest_token, 1)
        credentials.addWidget(QLabel("SerpApi key"))
        credentials.addWidget(self.serpapi_key, 1)
        layout.addLayout(credentials)
        actions = QHBoxLayout()
        actions.addWidget(self.search_button)
        actions.addWidget(self.download_button)
        layout.addLayout(actions)
        layout.addWidget(self.table, 4)
        layout.addWidget(self.status)

    def _build_folder_tab(self) -> None:
        self.folder_tab = QWidget()
        layout = QVBoxLayout(self.folder_tab)
        self.folder_path = QLineEdit()
        self.folder_path.setPlaceholderText("Choose the folder containing your original images")
        self.browse_folder_button = QPushButton("Browse…")
        self.recursive_checkbox = QCheckBox("Include subfolders")
        self.recursive_checkbox.setChecked(True)
        self.scan_folder_button = QPushButton("Scan folder and prepare queue")
        self.load_queue_button = QPushButton("Load saved queue…")
        self.research_folder_button = QPushButton("Find exact image matches with Google Lens")
        self.retry_failed_checkbox = QCheckBox("Retry failed images")
        self.folder_status = QLabel(
            "Select a folder to build a local image queue. "
            "Original files are never moved or changed."
        )
        self.folder_table = QTableWidget(0, 5)
        self.folder_table.setHorizontalHeaderLabels(
            ["Preview", "Relative file path", "Dimensions", "File size", "Queue status"]
        )
        self.folder_table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        self.folder_table.setIconSize(QPixmap(64, 64).size())
        self.folder_table.horizontalHeader().setStretchLastSection(True)
        self.folder_table.verticalHeader().setDefaultSectionSize(72)
        self.folder_results_table = QTableWidget(0, 6)
        self.folder_results_table.setHorizontalHeaderLabels(
            ["Input image", "Title", "Source", "Resolution", "Image URL", "Source page"]
        )
        self.folder_results_table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        self.folder_results_table.horizontalHeader().setStretchLastSection(True)
        self.folder_note = QLabel(
            "When you start research, each selected image is uploaded to SerpApi and searched "
            "with Google Lens exact-match search. Similar-image results are excluded. Google's "
            "exact-match classification is not a pixel-level identity guarantee. Uploads are "
            "limited to 500 KB; oversized or unsupported images are converted/resized in memory. "
            "Original files are never modified. Each Lens search uses your SerpApi account and "
            "consumes a search credit."
        )
        self.folder_note.setWordWrap(True)

        folder_row = QHBoxLayout()
        folder_row.addWidget(self.folder_path, 1)
        folder_row.addWidget(self.browse_folder_button)
        actions = QHBoxLayout()
        actions.addWidget(self.recursive_checkbox)
        actions.addStretch(1)
        actions.addWidget(self.retry_failed_checkbox)
        actions.addWidget(self.load_queue_button)
        actions.addWidget(self.scan_folder_button)
        layout.addWidget(QLabel("Original image folder"))
        layout.addLayout(folder_row)
        layout.addLayout(actions)
        layout.addWidget(self.folder_table, 2)
        layout.addWidget(self.research_folder_button)
        layout.addWidget(QLabel("Exact image matches grouped by original image"))
        layout.addWidget(self.folder_results_table, 2)
        layout.addWidget(self.folder_status)
        layout.addWidget(self.folder_note)
        self.browse_folder_button.clicked.connect(self._browse_folder)
        self.scan_folder_button.clicked.connect(self._start_folder_scan)
        self.load_queue_button.clicked.connect(self._load_saved_queue)
        self.research_folder_button.clicked.connect(self._start_folder_research)

    def _browse_folder(self) -> None:
        folder = QFileDialog.getExistingDirectory(self, "Choose original image folder")
        if folder:
            self.folder_path.setText(folder)

    def _start_folder_scan(self) -> None:
        folder = self.folder_path.text().strip()
        if not folder:
            QMessageBox.information(self, "No folder selected", "Choose an image folder first.")
            return
        self.scan_folder_button.setEnabled(False)
        self.load_queue_button.setEnabled(False)
        self.folder_status.setText("Scanning images and calculating stable file identities…")
        self._folder_thread = QThread(self)
        self._folder_worker = _FolderScanWorker(
            folder, self.recursive_checkbox.isChecked()
        )
        self._folder_worker.moveToThread(self._folder_thread)
        self._folder_thread.started.connect(self._folder_worker.run)
        self._folder_worker.finished.connect(self._save_and_show_folder_report)
        self._folder_worker.failed.connect(self._folder_scan_failed)
        self._folder_worker.finished.connect(self._folder_thread.quit)
        self._folder_worker.failed.connect(self._folder_thread.quit)
        self._folder_thread.finished.connect(self._folder_worker.deleteLater)
        self._folder_thread.finished.connect(self._clear_folder_thread)
        self._folder_thread.finished.connect(self._folder_thread.deleteLater)
        self._folder_thread.start()

    def _save_and_show_folder_report(self, report: FolderScanReport) -> None:
        root_digest = hashlib.sha256(report.root.encode("utf-8")).hexdigest()[:20]
        manifest = (
            Path.home()
            / ".aesthetic-studio"
            / "source-finder"
            / "queues"
            / f"{root_digest}.json"
        )
        try:
            saved_path = save_folder_queue(report, manifest)
        except FolderQueueError as exc:
            self._folder_scan_failed(str(exc))
            return
        self._folder_report = report
        self.folder_path.setText(report.root)
        self._show_folder_report(report)
        self.folder_status.setText(
            f"Queue prepared: {report.total_images} image(s), "
            f"{len(report.skipped)} unreadable/unsupported image(s). Saved to {saved_path}"
        )
        self.scan_folder_button.setEnabled(True)
        self.load_queue_button.setEnabled(True)

    def _clear_url_thread(self) -> None:
        self._thread = None
        self._worker = None

    def _clear_folder_thread(self) -> None:
        self._folder_thread = None
        self._folder_worker = None

    def _clear_research_thread(self) -> None:
        self._research_thread = None
        self._research_worker = None

    def _folder_scan_failed(self, message: str) -> None:
        self.folder_status.setText(f"Folder scan failed: {message}")
        self.scan_folder_button.setEnabled(True)
        self.load_queue_button.setEnabled(True)

    def _load_saved_queue(self) -> None:
        manifest, _ = QFileDialog.getOpenFileName(
            self,
            "Load saved image queue",
            str(Path.home() / ".aesthetic-studio" / "source-finder" / "queues"),
            "Queue manifests (*.json)",
        )
        if not manifest:
            return
        try:
            report = load_folder_queue(manifest)
        except FolderQueueError as exc:
            QMessageBox.warning(self, "Could not load queue", str(exc))
            return
        self._folder_report = report
        self.folder_path.setText(report.root)
        self._show_folder_report(report)
        self.folder_status.setText(
            f"Loaded saved queue: {report.total_images} image(s), "
            f"{sum(item.status == 'completed' for item in report.items)} completed, "
            f"{sum(item.status == 'failed' for item in report.items)} failed. "
            "Select pending images and start exact-image research, "
            "or enable retry for failed items."
        )

    def _show_folder_report(self, report: FolderScanReport) -> None:
        self.folder_table.setRowCount(len(report.items))
        self.folder_results_table.setRowCount(0)
        root = Path(report.root)
        for row, item in enumerate(report.items):
            image_path = root / item.relative_path
            pixmap = QPixmap(str(image_path))
            if not pixmap.isNull():
                pixmap = pixmap.scaled(
                    64, 64, Qt.AspectRatioMode.KeepAspectRatio,
                    Qt.TransformationMode.SmoothTransformation,
                )
                preview = QLabel()
                preview.setPixmap(pixmap)
                preview.setAlignment(Qt.AlignmentFlag.AlignCenter)
                self.folder_table.setCellWidget(row, 0, preview)
            else:
                self.folder_table.setItem(row, 0, QTableWidgetItem("Unavailable"))
            values = [
                item.relative_path,
                f"{item.width} × {item.height} ({item.format})",
                f"{item.size_bytes / 1024:.1f} KB",
                item.status,
            ]
            for column, value in enumerate(values, start=1):
                cell = QTableWidgetItem(value)
                if column == 1:
                    cell.setToolTip(f"SHA-256: {item.sha256}")
                self.folder_table.setItem(row, column, cell)
            self.folder_table.setRowHeight(row, 72)
        result_rows = [
            (item.relative_path, candidate)
            for item in report.items
            for candidate in item.candidates
        ]
        self.folder_results_table.setRowCount(len(result_rows))
        for row, (input_path, candidate) in enumerate(result_rows):
            values = [
                input_path,
                str(candidate.get("title") or "(untitled)"),
                str(candidate.get("source") or "Google Lens"),
                f"{candidate.get('width') or '?'} × {candidate.get('height') or '?'}",
                str(candidate.get("url") or ""),
                str(candidate.get("page_url") or ""),
            ]
            for column, value in enumerate(values):
                if column in {4, 5}:
                    _set_link_cell(self.folder_results_table, row, column, value, value)
                else:
                    self.folder_results_table.setItem(row, column, QTableWidgetItem(value))

    def _start_folder_research(self) -> None:
        if self._folder_report is None:
            QMessageBox.information(self, "No queue", "Scan a folder or load a saved queue first.")
            return
        api_key = self.serpapi_key.text().strip()
        if not api_key:
            QMessageBox.information(
                self, "SerpApi key required",
                "Enter your SerpApi key in the URL research tab before starting local research.",
            )
            return
        pending = sum(item.status == "pending" for item in self._folder_report.items)
        failed = sum(item.status == "failed" for item in self._folder_report.items)
        retry_failed = self.retry_failed_checkbox.isChecked()
        total = pending + (failed if retry_failed else 0)
        if total == 0:
            QMessageBox.information(
                self, "Nothing to research",
                "There are no pending images. Enable Retry failed images to retry failed items.",
            )
            return
        answer = QMessageBox.question(
            self,
            "Upload local images to SerpApi?",
            f"{total} image(s) will be uploaded to SerpApi for Google Lens exact-match search. "
            "SerpApi documents a 500 KB upload limit and charges one search credit per Lens "
            "query. Continue?",
        )
        if answer != QMessageBox.StandardButton.Yes:
            return
        root_digest = hashlib.sha256(self._folder_report.root.encode("utf-8")).hexdigest()[:20]
        manifest = (
            Path.home() / ".aesthetic-studio" / "source-finder" / "queues"
            / f"{root_digest}.json"
        )
        self.research_folder_button.setEnabled(False)
        self.scan_folder_button.setEnabled(False)
        self.load_queue_button.setEnabled(False)
        self.folder_status.setText(
            f"Starting sequential Google Lens research for {total} image(s)…"
        )
        self._research_thread = QThread(self)
        self._research_worker = _FolderResearchWorker(
            self._folder_report, api_key, manifest, retry_failed
        )
        self._research_worker.moveToThread(self._research_thread)
        self._research_thread.started.connect(self._research_worker.run)
        self._research_worker.progress.connect(self._update_folder_research_progress)
        self._research_worker.finished.connect(self._folder_research_finished)
        self._research_worker.failed.connect(self._folder_research_failed)
        self._research_worker.finished.connect(self._research_thread.quit)
        self._research_worker.failed.connect(self._research_thread.quit)
        self._research_thread.finished.connect(self._research_worker.deleteLater)
        self._research_thread.finished.connect(self._clear_research_thread)
        self._research_thread.finished.connect(self._research_thread.deleteLater)
        self._research_thread.start()

    def _update_folder_research_progress(
        self, completed: int, total: int, item: object
    ) -> None:
        outcome = (
            f"{len(item.candidates)} exact match(es)"
            if item.status == "completed"
            else item.error
        )
        self.folder_status.setText(
            f"Exact-image research: {completed}/{total} · {item.relative_path} · {outcome}"
        )
        self._show_folder_report(self._folder_report)

    def _folder_research_finished(self, report: FolderScanReport) -> None:
        self._folder_report = report
        self._show_folder_report(report)
        completed = sum(item.status == "completed" for item in report.items)
        failed = sum(item.status == "failed" for item in report.items)
        matches = sum(len(item.candidates) for item in report.items)
        self.folder_status.setText(
            f"Research finished: {completed} completed, {failed} failed, "
            f"{matches} exact match(es). Similar images are excluded. "
            "Results and statuses were saved after each image."
        )
        self.research_folder_button.setEnabled(True)
        self.scan_folder_button.setEnabled(True)
        self.load_queue_button.setEnabled(True)

    def _folder_research_failed(self, message: str) -> None:
        self.folder_status.setText(f"Folder research stopped: {message}")
        self.research_folder_button.setEnabled(True)
        self.scan_folder_button.setEnabled(True)
        self.load_queue_button.setEnabled(True)

    def _start_search(self) -> None:
        urls = [line.strip() for line in self.links.toPlainText().splitlines() if line.strip()]
        if not urls:
            QMessageBox.information(
                self, "No inputs", "Paste at least one Pinterest or direct media URL."
            )
            return
        self.search_button.setEnabled(False)
        self.status.setText(f"Starting sequential research for {len(urls)} input(s)…")
        self._thread = QThread(self)
        self._worker = _ResolveWorker(
            urls,
            self.pinterest_token.text().strip(),
            self.serpapi_key.text().strip(),
        )
        self._worker.moveToThread(self._thread)
        self._thread.started.connect(self._worker.run)
        self._worker.progress.connect(self._update_progress)
        self._worker.finished.connect(self._show_results)
        self._worker.finished.connect(self._thread.quit)
        self._thread.finished.connect(self._worker.deleteLater)
        self._thread.finished.connect(self._clear_url_thread)
        self._thread.finished.connect(self._thread.deleteLater)
        self._thread.start()

    def _update_progress(
        self, completed: int, total: int, result: ResolutionResult
    ) -> None:
        outcome = "error" if result.errors else f"{len(result.candidates)} candidate(s)"
        self.status.setText(
            f"Researching batch: {completed}/{total} completed · "
            f"{result.input_url} · {outcome}"
        )

    def _show_results(self, results: list[ResolutionResult]) -> None:
        self._results = results
        rows: list[tuple[ResolutionResult, AssetCandidate]] = [
            (result, candidate) for result in results for candidate in result.candidates
        ]
        self.table.setRowCount(len(rows))
        for row, (result, candidate) in enumerate(rows):
            values = [
                candidate.media_type.value,
                candidate.source,
                f"{candidate.width or '?'} × {candidate.height or '?'}",
                f"{candidate.score:.2f}",
                candidate.title or result.title or "(untitled)",
                candidate.url,
                candidate.page_url or result.source_url or result.input_url,
            ]
            for column, value in enumerate(values):
                if column in {5, 6}:
                    _set_link_cell(self.table, row, column, value, value)
                else:
                    self.table.setItem(row, column, QTableWidgetItem(value))
        failed = sum(bool(result.errors) for result in results)
        warnings = sum(bool(result.warnings) for result in results)
        self.status.setText(
            f"Batch complete: {len(results)} input(s), {len(rows)} candidate(s), "
            f"{failed} error(s), {warnings} input(s) with warnings."
        )
        self.search_button.setEnabled(True)

    def _download_selected(self) -> None:
        row = self.table.currentRow()
        if row < 0:
            QMessageBox.information(self, "No selection", "Select a candidate row first.")
            return
        cell = self.table.item(row, 5)
        if cell is None:
            return
        url = cell.text()
        candidate = next(
            (
                candidate
                for result in self._results
                for candidate in result.candidates
                if candidate.url == url
            ),
            None,
        )
        if candidate is None:
            return
        if candidate.is_exact_match and not candidate.is_original:
            QMessageBox.information(
                self,
                "Open the source page",
                "Google Lens returned an exact-match preview, not the full-resolution image. "
                "Use the clickable Source page link in the overview to access the original.",
            )
            return
        try:
            path = download_candidate(candidate)
        except Exception as exc:
            QMessageBox.warning(self, "Download failed", str(exc))
            return
        self.status.setText(f"Downloaded: {path}")

    def closeEvent(self, event) -> None:
        for thread in (self._thread, self._folder_thread, self._research_thread):
            if thread is not None and thread.isRunning():
                thread.quit()
                thread.wait(3000)
        event.accept()
