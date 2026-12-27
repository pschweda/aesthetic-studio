"""Qt widget for browsing and organizing the local media library."""

from __future__ import annotations

import re
from pathlib import Path

from PySide6.QtCore import QSize, Qt, QThread, Signal, Slot
from PySide6.QtGui import QIcon, QPixmap
from PySide6.QtWidgets import (
    QComboBox,
    QDoubleSpinBox,
    QFileDialog,
    QHBoxLayout,
    QInputDialog,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMessageBox,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from aesthetic_studio.media.library import (
    MEDIA_LIBRARY_DIRECTORY,
    MediaLibrary,
    MediaLibraryError,
    get_default_media_library_path,
    set_default_media_library_path,
)
from aesthetic_studio.media.models import MediaAsset, MediaKind
from aesthetic_studio.media.scanner import ScanResult, scan_media
from aesthetic_studio.media.thumbnails import create_thumbnail


class MediaScanThread(QThread):
    """Scan a media folder without blocking the browser."""

    completed = Signal(object)
    failed = Signal(str)

    def __init__(self, source: str | Path, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.source = Path(source)

    def run(self) -> None:
        try:
            result = scan_media(self.source)
        except Exception as exc:
            self.failed.emit(str(exc))
        else:
            self.completed.emit(result)




class ThumbnailThread(QThread):
    """Populate missing cover images without blocking the browser."""

    ready = Signal(str, str)
    progress = Signal(int, int, int)

    def __init__(self, assets, thumbnail_dir, parent=None):
        super().__init__(parent)
        self.assets = assets
        self.thumbnail_dir = thumbnail_dir

    def run(self):
        failed = 0
        total = len(self.assets)
        for index, asset in enumerate(self.assets, 1):
            if self.isInterruptionRequested():
                return
            try:
                path = create_thumbnail(asset, self.thumbnail_dir)
            except Exception:
                failed += 1
            else:
                self.ready.emit(asset.asset_id, str(path))
            self.progress.emit(index, total, failed)


class MediaLibraryBrowser(QWidget):
    """Display, search and organize image and video assets."""

    library_path_changed = Signal(str)

    def __init__(
        self,
        library_path: str | Path | None = None,
        thumbnail_dir: str | Path = ".local/thumbnails",
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.library_path = Path(
            library_path if library_path is not None else get_default_media_library_path()
        ).expanduser()
        self.thumbnail_dir = Path(thumbnail_dir).expanduser()
        self._assets: list[MediaAsset] = []
        self._collections: dict[str, str] = {}
        self._scan_thread: MediaScanThread | None = None
        self._thumbnail_thread: ThumbnailThread | None = None
        self._thumbnail_rescan = False
        self._build_layout()
        self.reload_library()

    def _build_layout(self) -> None:
        layout = QVBoxLayout(self)
        toolbar = QHBoxLayout()

        heading = QLabel("Media library", self)
        heading.setStyleSheet("font-size: 17px; font-weight: 600;")
        toolbar.addWidget(heading)

        self.filter_combo = QComboBox(self)
        self.filter_combo.addItem("All visual media", "all")
        self.filter_combo.addItem("Images", MediaKind.IMAGE.value)
        self.filter_combo.addItem("Videos", MediaKind.VIDEO.value)
        toolbar.addWidget(self.filter_combo)
        self.filter_combo.currentIndexChanged.connect(self._populate_assets)

        self.collection_combo = QComboBox(self)
        self.collection_combo.setMinimumWidth(150)
        self.collection_combo.currentIndexChanged.connect(self._populate_assets)
        toolbar.addWidget(self.collection_combo)

        self.search_input = QLineEdit(self)
        self.search_input.setPlaceholderText(
            "Search filename, path, tags, codec, format, dimensions, duration…"
        )
        self.search_input.textChanged.connect(self._populate_assets)
        toolbar.addWidget(self.search_input, 1)

        self.library_button = QPushButton("Choose library…", self)
        self.library_button.clicked.connect(self._choose_library)
        toolbar.addWidget(self.library_button)

        self.save_library_button = QPushButton("Save library…", self)
        self.save_library_button.setToolTip(
            "Save a named copy in .local/libraries and make it the default library."
        )
        self.save_library_button.clicked.connect(self._save_library_copy)
        toolbar.addWidget(self.save_library_button)

        self.default_library_button = QPushButton("Set as startup default", self)
        self.default_library_button.clicked.connect(self._set_current_library_as_default)

        self.import_button = QPushButton("Import folder…", self)
        self.import_button.setToolTip(
            "Scan a folder recursively and add only media files not already in this library."
        )
        self.import_button.clicked.connect(self._choose_import_folder)
        toolbar.addWidget(self.import_button)

        self.refresh_button = QPushButton("Refresh", self)
        self.refresh_button.clicked.connect(self.reload_library)
        toolbar.addWidget(self.refresh_button)
        layout.addLayout(toolbar)

        metadata_filters = QHBoxLayout()
        metadata_filters.addWidget(QLabel("Category", self))
        self.category_filter_combo = QComboBox(self)
        self.category_filter_combo.addItem("All categories", "all")
        self.category_filter_combo.currentIndexChanged.connect(self._populate_assets)
        metadata_filters.addWidget(self.category_filter_combo)
        metadata_filters.addWidget(QLabel("Collection match", self))
        self.collection_match_mode = QComboBox(self)
        self.collection_match_mode.setObjectName("mediaCollectionMatchMode")
        self.collection_match_mode.addItem("Any", "any")
        self.collection_match_mode.addItem("All", "all")
        self.collection_match_mode.currentIndexChanged.connect(self._populate_assets)
        metadata_filters.addWidget(self.collection_match_mode)

        metadata_filters.addWidget(QLabel("Availability", self))
        self.availability_filter_combo = QComboBox(self)
        self.availability_filter_combo.addItem("Any status", "all")
        self.availability_filter_combo.addItem("Enabled only", "enabled")
        self.availability_filter_combo.addItem("Disabled only", "disabled")
        self.availability_filter_combo.currentIndexChanged.connect(
            self._populate_assets
        )
        metadata_filters.addWidget(self.availability_filter_combo)
        metadata_filters.addStretch(1)
        layout.addLayout(metadata_filters)

        self.collection_filter_list = QListWidget(self)
        self.collection_filter_list.setObjectName("mediaCollectionFilterList")
        self.collection_filter_list.setMaximumHeight(72)
        self.collection_filter_list.itemChanged.connect(self._populate_assets)
        layout.addWidget(self.collection_filter_list)

        collection_layout = QHBoxLayout()
        self.create_collection_button = QPushButton("New collection", self)
        self.create_collection_button.clicked.connect(self._create_collection)
        collection_layout.addWidget(self.create_collection_button)

        self.rename_collection_button = QPushButton("Rename", self)
        self.rename_collection_button.clicked.connect(self._rename_collection)
        collection_layout.addWidget(self.rename_collection_button)

        self.delete_collection_button = QPushButton("Delete", self)
        self.delete_collection_button.clicked.connect(self._delete_collection)
        collection_layout.addWidget(self.delete_collection_button)

        self.add_to_collection_button = QPushButton("Add selected", self)
        self.add_to_collection_button.clicked.connect(self._add_selected_to_collection)
        collection_layout.addWidget(self.add_to_collection_button)

        self.remove_from_collection_button = QPushButton("Remove selected", self)
        self.remove_from_collection_button.clicked.connect(
            self._remove_selected_from_collection
        )
        collection_layout.addWidget(self.remove_from_collection_button)
        layout.addLayout(collection_layout)

        self.library_label = QLabel(self)
        self.library_label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self.library_label.setStyleSheet("color: palette(mid);")
        self.library_label.setWordWrap(True)
        library_row = QHBoxLayout()
        library_row.addWidget(self.library_label, 1)
        library_row.addWidget(self.default_library_button)
        layout.addLayout(library_row)

        self.asset_list = QListWidget(self)
        self.asset_list.setViewMode(QListWidget.ViewMode.IconMode)
        self.asset_list.setResizeMode(QListWidget.ResizeMode.Adjust)
        self.asset_list.setMovement(QListWidget.Movement.Static)
        self.asset_list.setWrapping(True)
        self.asset_list.setWordWrap(True)
        self.asset_list.setIconSize(QSize(144, 108))
        self.asset_list.setGridSize(QSize(190, 178))
        self.asset_list.setSpacing(8)
        self.asset_list.setSelectionMode(QListWidget.SelectionMode.ExtendedSelection)
        layout.addWidget(self.asset_list, 1)
        self.asset_list.currentItemChanged.connect(self._selection_changed)
        self.asset_list.itemSelectionChanged.connect(self._update_weight_selection_controls)
        self.asset_list.itemSelectionChanged.connect(self._update_category_selection_controls)

        category_layout = QHBoxLayout()
        self.category_input = QLineEdit(self)
        self.category_input.setPlaceholderText("Category (e.g. Nature, Abstract, Anime)")
        self.category_input.setEnabled(False)
        category_layout.addWidget(self.category_input, 1)
        self.save_category_button = QPushButton("Save category", self)
        self.save_category_button.setEnabled(False)
        self.save_category_button.clicked.connect(self._save_selected_category)
        category_layout.addWidget(self.save_category_button)
        self.apply_category_button = QPushButton("Apply to selected", self)
        self.apply_category_button.setEnabled(False)
        self.apply_category_button.setToolTip(
            "Assign this category to every selected media asset."
        )
        self.apply_category_button.clicked.connect(self._apply_category_to_selected)
        category_layout.addWidget(self.apply_category_button)
        layout.addLayout(category_layout)

        tag_layout = QHBoxLayout()
        self.tag_input = QLineEdit(self)
        self.tag_input.setPlaceholderText("Tags, separated by commas")
        self.tag_input.setEnabled(False)
        tag_layout.addWidget(self.tag_input, 1)
        self.save_tags_button = QPushButton("Save tags", self)
        self.save_tags_button.setEnabled(False)
        self.save_tags_button.clicked.connect(self._save_selected_tags)
        tag_layout.addWidget(self.save_tags_button)
        layout.addLayout(tag_layout)

        weight_layout = QHBoxLayout()
        weight_layout.addWidget(QLabel("Generation selection weight", self))
        self.selection_weight_spin = QDoubleSpinBox(self)
        self.selection_weight_spin.setRange(0.01, 100.0)
        self.selection_weight_spin.setDecimals(2)
        self.selection_weight_spin.setSingleStep(0.25)
        self.selection_weight_spin.setValue(1.0)
        self.selection_weight_spin.setToolTip(
            "Relative selection probability within the same media type. "
            "1.0 is the default; 2.0 is twice as likely as 1.0."
        )
        self.selection_weight_spin.setEnabled(False)
        weight_layout.addWidget(self.selection_weight_spin)
        self.save_weight_button = QPushButton("Save weight", self)
        self.save_weight_button.setEnabled(False)
        self.save_weight_button.clicked.connect(self._save_selected_weight)
        weight_layout.addWidget(self.save_weight_button)
        self.apply_weight_button = QPushButton("Apply to selected", self)
        self.apply_weight_button.setEnabled(False)
        self.apply_weight_button.setToolTip(
            "Apply the weight above to every selected media asset."
        )
        self.apply_weight_button.clicked.connect(self._apply_weight_to_selected)
        weight_layout.addWidget(self.apply_weight_button)
        weight_layout.addStretch(1)
        layout.addLayout(weight_layout)

        self.status_label = QLabel(self)
        self.status_label.setStyleSheet("color: palette(mid);")
        layout.addWidget(self.status_label)
        self.thumbnail_status = QLabel(self)
        self.thumbnail_status.setWordWrap(True)
        layout.addWidget(self.thumbnail_status)
        self._update_collection_controls()

    def _choose_import_folder(self) -> None:
        """Choose a media root and start a non-destructive background scan."""
        if self._scan_thread is not None:
            return
        source = QFileDialog.getExistingDirectory(
            self,
            "Import media folder",
            str(Path.home()),
        )
        if not source:
            return
        self.import_button.setEnabled(False)
        self.status_label.setText(f"Scanning {source}… Existing library entries will be preserved.")
        thread = MediaScanThread(source, self)
        self._scan_thread = thread
        thread.completed.connect(self._on_scan_completed)
        thread.failed.connect(self._on_scan_failed)
        thread.finished.connect(self._on_scan_finished)
        thread.start()

    @Slot(object)
    def _on_scan_completed(self, result: ScanResult) -> None:
        """Append newly discovered assets while leaving every existing record intact."""
        try:
            library = MediaLibrary.load(self.library_path)
            added = library.add_new_assets(result.assets)
            library.save(self.library_path)
        except (MediaLibraryError, OSError) as exc:
            self.status_label.setText(f"Could not update media library: {exc}")
            return
        self.reload_library()
        message = (
            f"Imported {added} new asset(s); {len(result.assets) - added} already existed. "
            f"Library now contains {len(library.assets)} asset(s)."
        )
        if result.errors:
            message += f" {len(result.errors)} file(s) could not be scanned; first: "
            message += f"{result.errors[0].path}: {result.errors[0].message}"
        self.status_label.setText(message)

    @Slot(str)
    def _on_scan_failed(self, message: str) -> None:
        self.status_label.setText(f"Media scan failed: {message}")

    @Slot()
    def _on_scan_finished(self) -> None:
        thread = self._scan_thread
        self._scan_thread = None
        self.import_button.setEnabled(True)
        if thread is not None:
            thread.deleteLater()

    def wait_for_scan(self) -> None:
        """Wait for an active scan before the widget is destroyed."""
        thread = self._scan_thread
        if thread is not None and thread.isRunning():
            thread.wait()
        self._scan_thread = None
        if self._thumbnail_thread is not None:
            self._thumbnail_rescan = False
            self._thumbnail_thread.requestInterruption()
            self._thumbnail_thread.wait()
            self._thumbnail_thread = None

    def closeEvent(self, event) -> None:
        self.wait_for_scan()
        super().closeEvent(event)

    def reload_library(self) -> None:
        """Reload assets and collections from the selected JSON library."""
        previous_collection = self.collection_combo.currentData()
        selected_filter_collections = self._selected_filter_collections()
        try:
            library = MediaLibrary.load(self.library_path)
        except MediaLibraryError as exc:
            self._assets = []
            self._collections = {}
            self._populate_collections()
            self._populate_collection_filter_list()
            self._populate_categories()
            self._populate_assets()
            self.status_label.setText(f"Could not load media library: {exc}")
            self.default_library_button.setEnabled(False)
            return

        self._assets = sorted(
            (
                asset
                for asset in library.assets.values()
                if asset.kind in (MediaKind.IMAGE, MediaKind.VIDEO)
            ),
            key=lambda asset: asset.filename.casefold(),
        )
        self._collections = {
            collection.collection_id: collection.name
            for collection in sorted(
                library.collections.values(), key=lambda item: item.name.casefold()
            )
        }
        self.library_label.setText(f"Library: {self.library_path}")
        try:
            is_default = self.library_path.resolve() == get_default_media_library_path().resolve()
        except OSError:
            is_default = False
        self.default_library_button.setText(
            "Startup default" if is_default else "Set as startup default"
        )
        self.default_library_button.setEnabled(not is_default and self.library_path.is_file())
        self._populate_collections(previous_collection)
        self._populate_collection_filter_list(selected_filter_collections)
        self._populate_categories()
        self._populate_assets()
        self._schedule_thumbnails()

    def _schedule_thumbnails(self):
        if self._thumbnail_thread is not None:
            self._thumbnail_rescan = True
            return
        missing = [
            asset for asset in self._assets
            if (not self._thumbnail_path(asset).is_file()
                or self._thumbnail_path(asset).stat().st_size == 0)
            and Path(asset.path).expanduser().is_file()
        ]
        if not missing:
            return
        self.thumbnail_status.setText(f"Generating {len(missing)} missing cover images…")
        thread = ThumbnailThread(missing, self.thumbnail_dir, self)
        self._thumbnail_thread = thread
        thread.ready.connect(self._thumbnail_ready)
        thread.progress.connect(self._thumbnail_progress)
        thread.finished.connect(self._thumbnail_finished)
        thread.start()

    @Slot(str, str)
    def _thumbnail_ready(self, asset_id, path):
        pixmap = QPixmap(path)
        if pixmap.isNull():
            return
        for row in range(self.asset_list.count()):
            item = self.asset_list.item(row)
            if item.data(Qt.ItemDataRole.UserRole) == asset_id:
                item.setIcon(QIcon(pixmap))
                break

    @Slot(int, int, int)
    def _thumbnail_progress(self, done, total, failed):
        self.thumbnail_status.setText(
            f"Cover images: {done}/{total} processed"
            + (f" · {failed} failed (check source files and FFmpeg; Refresh retries)" if failed
               else "")
        )

    @Slot()
    def _thumbnail_finished(self):
        thread = self._thumbnail_thread
        self._thumbnail_thread = None
        if thread is not None:
            thread.deleteLater()
        if self._thumbnail_rescan:
            self._thumbnail_rescan = False
            self._schedule_thumbnails()

    def _populate_categories(self) -> None:
        """Refresh category filter options while preserving the active choice."""
        selected_category = self.category_filter_combo.currentData()
        categories = sorted(
            {asset.category for asset in self._assets},
            key=str.casefold,
        )
        self.category_filter_combo.blockSignals(True)
        self.category_filter_combo.clear()
        self.category_filter_combo.addItem("All categories", "all")
        for category in categories:
            self.category_filter_combo.addItem(category, category)
        index = self.category_filter_combo.findData(selected_category)
        self.category_filter_combo.setCurrentIndex(index if index >= 0 else 0)
        self.category_filter_combo.blockSignals(False)

    def _selected_filter_collections(self) -> tuple[str, ...]:
        """Return checked collection IDs used by the multi-collection browser filter."""
        return tuple(
            self.collection_filter_list.item(index).data(Qt.ItemDataRole.UserRole)
            for index in range(self.collection_filter_list.count())
            if self.collection_filter_list.item(index).checkState() == Qt.CheckState.Checked
        )

    def _populate_collection_filter_list(
        self, selected_ids: tuple[str, ...] = ()
    ) -> None:
        """Refresh checkable collection filters while preserving valid selections."""
        self.collection_filter_list.blockSignals(True)
        self.collection_filter_list.clear()
        selected = set(selected_ids)
        for collection_id, name in self._collections.items():
            item = QListWidgetItem(name, self.collection_filter_list)
            item.setData(Qt.ItemDataRole.UserRole, collection_id)
            item.setFlags(item.flags() | Qt.ItemFlag.ItemIsUserCheckable)
            item.setCheckState(
                Qt.CheckState.Checked if collection_id in selected
                else Qt.CheckState.Unchecked
            )
        self.collection_filter_list.blockSignals(False)

    def _populate_collections(self, selected_id: str | None = None) -> None:
        self.collection_combo.blockSignals(True)
        self.collection_combo.clear()
        self.collection_combo.addItem("All collections", "all")
        for collection_id, name in self._collections.items():
            self.collection_combo.addItem(name, collection_id)
        index = self.collection_combo.findData(selected_id)
        self.collection_combo.setCurrentIndex(index if index >= 0 else 0)
        self.collection_combo.blockSignals(False)
        self._update_collection_controls()

    def _populate_assets(self, *_args: object) -> None:
        self.asset_list.clear()
        selected_kind = self.filter_combo.currentData()
        selected_collection = self.collection_combo.currentData()
        selected_filter_collections = self._selected_filter_collections()
        selected_category = self.category_filter_combo.currentData()
        selected_availability = self.availability_filter_combo.currentData()
        query_terms = self.search_input.text().casefold().split()
        selected_collection_ids = tuple(
            value for value in (selected_collection, *selected_filter_collections)
            if value and value != "all"
        )
        collection_asset_sets: list[set[str]] = []
        if selected_collection_ids:
            try:
                library = MediaLibrary.load(self.library_path)
                for collection_id in dict.fromkeys(selected_collection_ids):
                    collection = library.collections.get(collection_id)
                    collection_asset_sets.append(
                        set(collection.asset_ids) if collection else set()
                    )
            except MediaLibraryError:
                collection_asset_sets = [set()]

        visible_assets = [
            asset
            for asset in self._assets
            if (selected_kind == "all" or asset.kind.value == selected_kind)
            and (
                not collection_asset_sets
                or (
                    all(asset.asset_id in ids for ids in collection_asset_sets)
                    if self.collection_match_mode.currentData() == "all"
                    else any(asset.asset_id in ids for ids in collection_asset_sets)
                )
            )
            and (selected_category == "all" or asset.category == selected_category)
            and (
                selected_availability == "all"
                or (selected_availability == "enabled" and asset.enabled)
                or (selected_availability == "disabled" and not asset.enabled)
            )
            and all(
                term in self._asset_search_text(asset)
                for term in query_terms
            )
        ]

        for asset in visible_assets:
            item = QListWidgetItem(self._asset_label(asset))
            item.setData(Qt.ItemDataRole.UserRole, asset.asset_id)
            thumbnail = self._thumbnail_path(asset)
            if thumbnail.is_file():
                pixmap = QPixmap(str(thumbnail))
                if not pixmap.isNull():
                    item.setIcon(QIcon(pixmap))
            item.setToolTip(asset.path)
            self.asset_list.addItem(item)

        self.status_label.setText(
            f"{len(visible_assets)} of {len(self._assets)} visual asset(s)"
        )
        self._update_collection_controls()

    @staticmethod
    def _asset_search_text(asset: MediaAsset) -> str:
        """Return normalized searchable text from the asset's stored metadata."""
        values = [
            asset.filename,
            asset.path,
            asset.kind.value,
            asset.category,
            *asset.tags,
            asset.video_codec or "",
            asset.audio_codec or "",
            asset.format_name or "",
            asset.image_mode or "",
            str(asset.width or ""),
            str(asset.height or ""),
            f"{asset.width or ''}x{asset.height or ''}",
            str(asset.frame_rate or ""),
            str(asset.duration_seconds or ""),
            str(asset.file_size_bytes),
            str(asset.audio_sample_rate or ""),
            str(asset.audio_channels or ""),
            "audio" if asset.has_audio else "no-audio",
            "enabled" if asset.enabled else "disabled",
            str(asset.selection_weight),
        ]
        return " ".join(values).casefold()

    @staticmethod
    def _asset_label(asset: MediaAsset) -> str:
        dimensions = (
            f"{asset.width} × {asset.height}"
            if asset.width is not None and asset.height is not None
            else "Dimensions unavailable"
        )
        duration = (
            f"{asset.duration_seconds:.1f} s"
            if asset.duration_seconds is not None
            else "Still image"
        )
        size_mb = asset.file_size_bytes / (1024 * 1024)
        enabled = "Enabled" if asset.enabled else "Disabled"
        return (
            f"{asset.filename}\n"
            f"{asset.kind.value.title()} · {dimensions}\n"
            f"{duration} · {size_mb:.1f} MB · {enabled} · Weight {asset.selection_weight:g}"
            + f"\nCategory: {asset.category}"
            + (f"\nTags: {', '.join(asset.tags)}" if asset.tags else "")
        )

    def _thumbnail_path(self, asset: MediaAsset) -> Path:
        safe_id = re.sub(r"[^A-Za-z0-9._-]", "_", asset.asset_id)
        return self.thumbnail_dir / f"{safe_id}_320x320.jpg"

    def _selected_asset_ids(self) -> list[str]:
        return [
            item.data(Qt.ItemDataRole.UserRole)
            for item in self.asset_list.selectedItems()
        ]

    def _selected_collection_id(self) -> str | None:
        collection_id = self.collection_combo.currentData()
        return collection_id if collection_id != "all" else None

    def _update_collection_controls(self) -> None:
        if not hasattr(self, "rename_collection_button"):
            return
        collection_id = self._selected_collection_id()
        has_selection = bool(self.asset_list.selectedItems())
        has_collection = collection_id is not None
        self.rename_collection_button.setEnabled(has_collection)
        self.delete_collection_button.setEnabled(has_collection)
        self.add_to_collection_button.setEnabled(
            has_selection and bool(self._collections)
        )
        self.remove_from_collection_button.setEnabled(
            has_selection and has_collection
        )

    def _save_library(self, library: MediaLibrary, success_message: str) -> None:
        try:
            library.save(self.library_path)
        except MediaLibraryError as exc:
            self.status_label.setText(f"Could not save media library: {exc}")
            return
        self.reload_library()
        self.status_label.setText(success_message)

    def _create_collection(self) -> None:
        name, accepted = QInputDialog.getText(self, "New collection", "Collection name:")
        if not accepted:
            return
        try:
            library = MediaLibrary.load(self.library_path)
            collection = library.create_collection(name)
        except MediaLibraryError as exc:
            self.status_label.setText(str(exc))
            return
        self._save_library(library, f"Created collection '{collection.name}'.")
        self.collection_combo.setCurrentIndex(
            self.collection_combo.findData(collection.collection_id)
        )

    def _rename_collection(self) -> None:
        collection_id = self._selected_collection_id()
        if collection_id is None:
            return
        current_name = self._collections.get(collection_id, "")
        name, accepted = QInputDialog.getText(
            self, "Rename collection", "Collection name:", text=current_name
        )
        if not accepted:
            return
        try:
            library = MediaLibrary.load(self.library_path)
            collection = library.rename_collection(collection_id, name)
        except MediaLibraryError as exc:
            self.status_label.setText(str(exc))
            return
        self._save_library(library, f"Renamed collection to '{collection.name}'.")

    def _delete_collection(self) -> None:
        collection_id = self._selected_collection_id()
        if collection_id is None:
            return
        name = self._collections.get(collection_id, "collection")
        answer = QMessageBox.question(
            self,
            "Delete collection",
            f"Delete '{name}'? Media files will remain in the library.",
        )
        if answer != QMessageBox.StandardButton.Yes:
            return
        library = MediaLibrary.load(self.library_path)
        library.delete_collection(collection_id)
        self._save_library(library, f"Deleted collection '{name}'.")

    def _add_selected_to_collection(self) -> None:
        asset_ids = self._selected_asset_ids()
        if not asset_ids:
            return
        collection_id = self._selected_collection_id()
        if collection_id is None:
            names = list(self._collections.values())
            name, accepted = QInputDialog.getItem(
                self, "Add to collection", "Choose collection:", names, 0, False
            )
            if not accepted:
                return
            collection_id = next(
                (key for key, value in self._collections.items() if value == name),
                None,
            )
        if collection_id is None:
            self.status_label.setText("Create a collection before adding media.")
            return
        try:
            library = MediaLibrary.load(self.library_path)
            added = library.add_assets_to_collection(collection_id, asset_ids)
        except MediaLibraryError as exc:
            self.status_label.setText(str(exc))
            return
        self._save_library(library, f"Added {added} asset(s) to the collection.")

    def _remove_selected_from_collection(self) -> None:
        collection_id = self._selected_collection_id()
        asset_ids = self._selected_asset_ids()
        if collection_id is None or not asset_ids:
            return
        try:
            library = MediaLibrary.load(self.library_path)
            removed = library.remove_assets_from_collection(collection_id, asset_ids)
        except MediaLibraryError as exc:
            self.status_label.setText(str(exc))
            return
        self._save_library(library, f"Removed {removed} asset(s) from the collection.")

    def _selection_changed(
        self, current: QListWidgetItem | None, _previous: QListWidgetItem | None
    ) -> None:
        """Load the current asset's tags into the editor."""
        asset_id = current.data(Qt.ItemDataRole.UserRole) if current else None
        asset = next((item for item in self._assets if item.asset_id == asset_id), None)
        self.category_input.setEnabled(asset is not None)
        self.save_category_button.setEnabled(asset is not None)
        self.category_input.setText(asset.category if asset else "Uncategorized")
        self.tag_input.setEnabled(asset is not None)
        self.save_tags_button.setEnabled(asset is not None)
        self.tag_input.setText(", ".join(asset.tags) if asset else "")
        self.selection_weight_spin.setEnabled(asset is not None)
        self.save_weight_button.setEnabled(asset is not None)
        self.selection_weight_spin.setValue(asset.selection_weight if asset else 1.0)
        self._update_category_selection_controls()
        self._update_weight_selection_controls()
        self._update_collection_controls()

    def _update_category_selection_controls(self) -> None:
        """Enable batch category editing whenever at least one asset is selected."""
        if hasattr(self, "apply_category_button"):
            self.apply_category_button.setEnabled(bool(self.asset_list.selectedItems()))

    def _save_selected_category(self) -> None:
        """Persist the current asset's primary visual category."""
        current = self.asset_list.currentItem()
        if current is None:
            return
        asset_id = current.data(Qt.ItemDataRole.UserRole)
        category = self.category_input.text().strip() or "Uncategorized"
        try:
            library = MediaLibrary.load(self.library_path)
            library.assets[asset_id].category = category
            library.save(self.library_path)
        except (MediaLibraryError, KeyError, ValueError) as exc:
            self.status_label.setText(f"Could not save category: {exc}")
            return
        self.reload_library()
        for row in range(self.asset_list.count()):
            item = self.asset_list.item(row)
            if item.data(Qt.ItemDataRole.UserRole) == asset_id:
                self.asset_list.setCurrentItem(item)
                break
        self.status_label.setText(f"Saved category '{category}'.")

    def _apply_category_to_selected(self) -> None:
        """Apply the current category to every selected asset."""
        asset_ids = self._selected_asset_ids()
        if not asset_ids:
            return
        category = self.category_input.text().strip() or "Uncategorized"
        try:
            library = MediaLibrary.load(self.library_path)
            for asset_id in asset_ids:
                library.assets[asset_id].category = category
            library.save(self.library_path)
        except (MediaLibraryError, KeyError, ValueError) as exc:
            self.status_label.setText(f"Could not apply category: {exc}")
            return
        self.reload_library()
        self.status_label.setText(
            f"Applied category '{category}' to {len(asset_ids)} selected asset(s)."
        )

    def _update_weight_selection_controls(self) -> None:
        """Enable batch weight editing whenever at least one asset is selected."""
        if hasattr(self, "apply_weight_button"):
            self.apply_weight_button.setEnabled(bool(self.asset_list.selectedItems()))

    def _save_selected_weight(self) -> None:
        """Persist the current asset's relative generation selection weight."""
        current = self.asset_list.currentItem()
        if current is None:
            return
        asset_id = current.data(Qt.ItemDataRole.UserRole)
        try:
            library = MediaLibrary.load(self.library_path)
            asset = library.assets[asset_id]
            asset.selection_weight = self.selection_weight_spin.value()
            library.save(self.library_path)
        except (MediaLibraryError, KeyError) as exc:
            self.status_label.setText(f"Could not save selection weight: {exc}")
            return
        self.reload_library()
        for row in range(self.asset_list.count()):
            item = self.asset_list.item(row)
            if item.data(Qt.ItemDataRole.UserRole) == asset_id:
                self.asset_list.setCurrentItem(item)
                break
        self.status_label.setText(
            f"Saved selection weight {asset.selection_weight:g} for {asset.filename}."
        )

    def _apply_weight_to_selected(self) -> None:
        """Apply the editor's weight to every selected media asset."""
        asset_ids = self._selected_asset_ids()
        if not asset_ids:
            return
        weight = self.selection_weight_spin.value()
        try:
            library = MediaLibrary.load(self.library_path)
            for asset_id in asset_ids:
                library.assets[asset_id].selection_weight = weight
            library.save(self.library_path)
        except (MediaLibraryError, KeyError) as exc:
            self.status_label.setText(f"Could not apply selection weight: {exc}")
            return
        self.reload_library()
        self.status_label.setText(
            f"Applied selection weight {weight:g} to {len(asset_ids)} selected asset(s)."
        )

    def _save_selected_tags(self) -> None:
        """Persist normalized comma-separated tags for the current asset."""
        current = self.asset_list.currentItem()
        if current is None:
            return
        asset_id = current.data(Qt.ItemDataRole.UserRole)
        asset = next((item for item in self._assets if item.asset_id == asset_id), None)
        if asset is None:
            return
        tags: list[str] = []
        seen: set[str] = set()
        for raw_tag in self.tag_input.text().split(","):
            tag = raw_tag.strip()
            key = tag.casefold()
            if tag and key not in seen:
                tags.append(tag)
                seen.add(key)
        try:
            library = MediaLibrary.load(self.library_path)
            library.assets[asset.asset_id].tags = tags
            library.save(self.library_path)
        except (MediaLibraryError, KeyError) as exc:
            self.status_label.setText(f"Could not save tags: {exc}")
            return
        self.reload_library()
        for row in range(self.asset_list.count()):
            item = self.asset_list.item(row)
            if item.data(Qt.ItemDataRole.UserRole) == asset_id:
                self.asset_list.setCurrentItem(item)
                break
        self.status_label.setText(f"Saved {len(tags)} tag(s) for {asset.filename}.")

    def _save_library_copy(self) -> None:
        """Save the current library under a named JSON file in the libraries folder."""
        name, accepted = QInputDialog.getText(
            self, "Save media library", "Library name:"
        )
        if not accepted:
            return
        normalized = name.strip()
        if not normalized:
            self.status_label.setText("Enter a name for the media library.")
            return
        filename = re.sub(r"[^a-z0-9]+", "-", normalized.casefold()).strip("-")
        if not filename:
            self.status_label.setText("The library name must contain a letter or number.")
            return
        destination = MEDIA_LIBRARY_DIRECTORY / f"{filename}.json"
        if destination.exists():
            answer = QMessageBox.question(
                self,
                "Replace saved library?",
                f"'{destination.name}' already exists. Replace it?",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.No,
            )
            if answer != QMessageBox.StandardButton.Yes:
                return
        try:
            library = MediaLibrary.load(self.library_path)
            library.save(destination)
            set_default_media_library_path(destination)
        except (MediaLibraryError, OSError) as exc:
            self.status_label.setText(f"Could not save media library: {exc}")
            return
        self.library_path = destination
        self.reload_library()
        self.library_path_changed.emit(str(self.library_path))
        self.status_label.setText(
            f"Saved '{normalized}' to {destination} and set it as the default library."
        )

    def _set_current_library_as_default(self) -> None:
        """Persist the currently selected JSON library as the startup default."""
        try:
            set_default_media_library_path(self.library_path)
        except MediaLibraryError as exc:
            self.status_label.setText(f"Could not set default library: {exc}")
            return
        self.default_library_button.setText("Startup default")
        self.default_library_button.setEnabled(False)
        self.status_label.setText(
            f"'{self.library_path.name}' will load automatically on startup."
        )

    def _choose_library(self) -> None:
        selected, _ = QFileDialog.getOpenFileName(
            self,
            "Choose media library",
            str(self.library_path),
            "Media library (*.json);;All files (*)",
        )
        if not selected:
            return
        self.library_path = Path(selected).expanduser()
        self.reload_library()
        self.library_path_changed.emit(str(self.library_path))

