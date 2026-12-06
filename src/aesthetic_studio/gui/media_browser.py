"""Qt widget for browsing the local media library."""

from __future__ import annotations

import re
from pathlib import Path

from PySide6.QtCore import QSize, Qt, Signal
from PySide6.QtGui import QIcon, QPixmap
from PySide6.QtWidgets import (
    QComboBox,
    QFileDialog,
    QHBoxLayout,
    QLabel,
    QListWidget,
    QListWidgetItem,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from aesthetic_studio.media.library import MediaLibrary, MediaLibraryError
from aesthetic_studio.media.models import MediaAsset, MediaKind


class MediaLibraryBrowser(QWidget):
    """Display image and video assets from a JSON media library."""

    library_path_changed = Signal(str)

    def __init__(
        self,
        library_path: str | Path = ".local/media-library.json",
        thumbnail_dir: str | Path = ".local/thumbnails",
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.library_path = Path(library_path).expanduser()
        self.thumbnail_dir = Path(thumbnail_dir).expanduser()
        self._assets: list[MediaAsset] = []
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

        self.library_button = QPushButton("Choose library…", self)
        self.library_button.clicked.connect(self._choose_library)
        toolbar.addWidget(self.library_button)

        self.refresh_button = QPushButton("Refresh", self)
        self.refresh_button.clicked.connect(self.reload_library)
        toolbar.addWidget(self.refresh_button)
        layout.addLayout(toolbar)

        self.library_label = QLabel(self)
        self.library_label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self.library_label.setStyleSheet("color: palette(mid);")
        layout.addWidget(self.library_label)

        self.asset_list = QListWidget(self)
        self.asset_list.setViewMode(QListWidget.ViewMode.IconMode)
        self.asset_list.setResizeMode(QListWidget.ResizeMode.Adjust)
        self.asset_list.setMovement(QListWidget.Movement.Static)
        self.asset_list.setWrapping(True)
        self.asset_list.setWordWrap(True)
        self.asset_list.setIconSize(QSize(144, 108))
        self.asset_list.setGridSize(QSize(190, 178))
        self.asset_list.setSpacing(8)
        self.asset_list.setSelectionMode(QListWidget.SelectionMode.SingleSelection)
        layout.addWidget(self.asset_list, 1)

        self.status_label = QLabel(self)
        self.status_label.setStyleSheet("color: palette(mid);")
        layout.addWidget(self.status_label)

    def reload_library(self) -> None:
        """Reload asset records from the selected JSON library."""
        try:
            library = MediaLibrary.load(self.library_path)
        except MediaLibraryError as exc:
            self._assets = []
            self._populate_assets()
            self.status_label.setText(f"Could not load media library: {exc}")
            return

        self._assets = sorted(
            (
                asset
                for asset in library.assets.values()
                if asset.kind in (MediaKind.IMAGE, MediaKind.VIDEO)
            ),
            key=lambda asset: asset.filename.casefold(),
        )
        self.library_label.setText(f"Library: {self.library_path}")
        self._populate_assets()

    def _populate_assets(self, *_args: object) -> None:
        self.asset_list.clear()
        selected_kind = self.filter_combo.currentData()
        visible_assets = [
            asset
            for asset in self._assets
            if selected_kind == "all" or asset.kind.value == selected_kind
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
            f"{duration} · {size_mb:.1f} MB · {enabled}"
        )

    def _thumbnail_path(self, asset: MediaAsset) -> Path:
        safe_id = re.sub(r"[^A-Za-z0-9._-]", "_", asset.asset_id)
        return self.thumbnail_dir / f"{safe_id}_320x320.jpg"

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
