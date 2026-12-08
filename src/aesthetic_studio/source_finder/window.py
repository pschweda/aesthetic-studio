"""Independent PySide6 interface for resolving and downloading media sources."""

from __future__ import annotations

from PySide6.QtCore import QObject, QThread, Signal
from PySide6.QtWidgets import (
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMainWindow,
    QMessageBox,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QTextEdit,
    QVBoxLayout,
    QWidget,
)

from aesthetic_studio.source_finder.downloader import download_candidate
from aesthetic_studio.source_finder.models import AssetCandidate, ResolutionResult
from aesthetic_studio.source_finder.service import resolve_sources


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


class SourceFinderWindow(QMainWindow):
    """A standalone workspace; it does not open or modify Aesthetic Studio projects."""

    def __init__(self, *, pinterest_token: str = "", serpapi_key: str = "") -> None:
        super().__init__()
        self.setWindowTitle("Asset Source Finder — Aesthetic Studio")
        self.resize(1120, 760)
        self._results: list[ResolutionResult] = []
        self._thread: QThread | None = None
        self._worker: _ResolveWorker | None = None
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
        self.search_button = QPushButton("Find higher-quality sources")
        self.download_button = QPushButton("Download selected candidate")
        self.search_button.clicked.connect(self._start_search)
        self.download_button.clicked.connect(self._download_selected)

        central = QWidget(self)
        layout = QVBoxLayout(central)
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
        self.setCentralWidget(central)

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
        try:
            path = download_candidate(candidate)
        except Exception as exc:
            QMessageBox.warning(self, "Download failed", str(exc))
            return
        self.status.setText(f"Downloaded: {path}")

    def closeEvent(self, event) -> None:
        if self._thread is not None and self._thread.isRunning():
            self._thread.quit()
            self._thread.wait(3000)
        event.accept()
