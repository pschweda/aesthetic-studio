"""Timeline overview, clip duration editing and lock controls."""

from __future__ import annotations

from dataclasses import replace
from pathlib import Path

from PySide6.QtCore import Qt, QTimer, Signal
from PySide6.QtGui import QDropEvent
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDoubleSpinBox,
    QDialog,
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
        if (
            source_item is None
            or target_item is None
            or source_item.data(Qt.ItemDataRole.UserRole + 1)
            or target_item.data(Qt.ItemDataRole.UserRole + 1)
        ):
            event.ignore()
            return

        lower, upper = sorted((source_row, target_row))
        if any(
            self.item(row, 0).data(Qt.ItemDataRole.UserRole + 1)
            for row in range(lower + 1, upper)
        ):
            event.ignore()
            return

        moved_item_id = source_item.data(Qt.ItemDataRole.UserRole)
        previous_ids = [
            self.item(row, 0).data(Qt.ItemDataRole.UserRole)
            for row in range(self.rowCount())
        ]
        super().dropEvent(event)
        ordered_ids = [
            self.item(row, 0).data(Qt.ItemDataRole.UserRole)
            for row in range(self.rowCount())
        ]
        if ordered_ids != previous_ids:
            self.rows_reordered.emit(ordered_ids, moved_item_id)


class TimelineEditorPanel(QWidget):
    """Show ordered timeline items and allow non-destructive clip adjustments."""

    timeline_changed = Signal(object)
    preview_seek_requested = Signal(float)
    text_overlay_selected = Signal(str)

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.timeline: Timeline | None = None
        self._selected_item_id: str | None = None
        self._waveform_revision = 0
        self._waveform_thread: WaveformAnalysisThread | None = None
        self._waveform_cache: dict[tuple[str, int, int], WaveformData] = {}
        self._drag_auto_scroll_direction = 0
        self._drag_auto_scroll_timer = QTimer(self)
        self._drag_auto_scroll_timer.setInterval(30)
        self._drag_auto_scroll_timer.timeout.connect(self._auto_scroll_timeline)
        self._build_layout()

    def _build_layout(self) -> None:
        outer = QVBoxLayout(self)
        outer.setContentsMargins(12, 12, 12, 12)
        outer.setSpacing(10)
        root = outer
        self.summary = QLabel("No active timeline", self)
        self.summary.setWordWrap(True)
        root.addWidget(self.summary)
        effect_toolbar = QHBoxLayout()
        self.video_effects_button = QPushButton("Video effects…", self)
        self.video_effects_button.clicked.connect(self.edit_video_effects)
        effect_toolbar.addWidget(self.video_effects_button)
        effect_toolbar.addStretch(1)
        root.addLayout(effect_toolbar)

        self.workspace_splitter = QSplitter(Qt.Orientation.Vertical, self)
        self.workspace_splitter.setObjectName("timelineWorkspaceSplitter")
        self.workspace_splitter.setChildrenCollapsible(False)
        root.addWidget(self.workspace_splitter, 1)

        timeline_region = QWidget(self.workspace_splitter)
        timeline_region.setObjectName("timelineCanvasRegion")
        timeline_layout = QVBoxLayout(timeline_region)
        timeline_layout.setContentsMargins(0, 0, 0, 0)
        timeline_layout.setSpacing(8)
        self.timeline_heading = QLabel("Graphical timeline", timeline_region)
        self.timeline_heading.setObjectName("timelineSectionHeading")
        timeline_layout.addWidget(self.timeline_heading)
        zoom_controls = QHBoxLayout()
        self.zoom_out_button = QPushButton("−", self)
        self.zoom_out_button.setToolTip("Zoom out")
        self.zoom_out_button.clicked.connect(lambda: self._change_zoom(0.8))
        zoom_controls.addWidget(self.zoom_out_button)
        self.zoom_in_button = QPushButton("+", self)
        self.zoom_in_button.setToolTip("Zoom in")
        self.zoom_in_button.clicked.connect(lambda: self._change_zoom(1.25))
        zoom_controls.addWidget(self.zoom_in_button)
        self.zoom_fit_button = QPushButton("Fit", self)
        self.zoom_fit_button.setToolTip("Fit the complete timeline in the visible area")
        self.zoom_fit_button.clicked.connect(self.fit_timeline)
        zoom_controls.addWidget(self.zoom_fit_button)
        self.zoom_selection_button = QPushButton("Fit selection", self)
        self.zoom_selection_button.setToolTip("Zoom to the selected clip or text overlay")
        self.zoom_selection_button.setEnabled(False)
        self.zoom_selection_button.clicked.connect(self.fit_selection)
        zoom_controls.addWidget(self.zoom_selection_button)
        self.zoom_label = QLabel("100%", self)
        zoom_controls.addWidget(self.zoom_label)
        self.follow_playhead = QCheckBox("Follow playhead", self)
        self.follow_playhead.setChecked(True)
        self.follow_playhead.setToolTip(
            "Keep the playback position visible while the timeline is playing or seeking."
        )
        zoom_controls.addWidget(self.follow_playhead)
        zoom_controls.addStretch(1)
        timeline_layout.addLayout(zoom_controls)
        self.timeline_scroll = QScrollArea(timeline_region)
        self.timeline_scroll.setWidgetResizable(False)
        self.timeline_scroll.setHorizontalScrollBarPolicy(
            Qt.ScrollBarPolicy.ScrollBarAsNeeded
        )
        self.timeline_scroll.setVerticalScrollBarPolicy(
            Qt.ScrollBarPolicy.ScrollBarAsNeeded
        )
        self.timeline_canvas = TimelineCanvas(self.timeline_scroll)
        self.timeline_canvas.clip_selected.connect(self._select_item)
        self.timeline_canvas.text_overlay_selected.connect(
            self.text_overlay_selected.emit
        )
        self.timeline_canvas.timeline_seek_requested.connect(self._on_canvas_seek_requested)
        self.timeline_canvas.clips_reorder_requested.connect(self._apply_drag_order)
        self.timeline_canvas.clip_duration_requested.connect(
            self._apply_canvas_duration
        )
        self.timeline_canvas.clip_start_requested.connect(self._apply_canvas_start_time)
        self.timeline_canvas.drag_position_changed.connect(
            self._on_canvas_drag_position
        )
        self.timeline_canvas.drag_finished.connect(self._on_canvas_drag_finished)
        self.timeline_canvas.zoom_requested.connect(self._zoom_at_canvas_x)
        self.timeline_canvas.horizontal_scroll_requested.connect(
            self._scroll_timeline_horizontally
        )
        self.timeline_scroll.setWidget(self.timeline_canvas)
        timeline_layout.addWidget(self.timeline_scroll, 1)
        self.waveform_status = QLabel("No soundtrack is assigned to this project.", timeline_region)
        self.waveform_status.setWordWrap(True)
        timeline_layout.addWidget(self.waveform_status)
        self.workspace_splitter.addWidget(timeline_region)

        self.detail_splitter = QSplitter(Qt.Orientation.Horizontal, self.workspace_splitter)
        self.detail_splitter.setObjectName("timelineDetailSplitter")
        self.detail_splitter.setChildrenCollapsible(False)

        self.table = _ReorderableTimelineTable(0, 7, self.detail_splitter)
        self.table.setObjectName("timelineClipTable")
        self.table.setMinimumWidth(280)
        self.table.setHorizontalHeaderLabels(
            ["#", "Type", "Source", "Start (s)", "Duration (s)", "End (s)", "Locked"]
        )
        self.table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        self.table.setSelectionMode(QTableWidget.SelectionMode.SingleSelection)
        self.table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self.table.setDragEnabled(True)
        self.table.setAcceptDrops(True)
        self.table.setDropIndicatorShown(True)
        self.table.setDragDropMode(QTableWidget.DragDropMode.InternalMove)
        self.table.setDefaultDropAction(Qt.DropAction.MoveAction)
        self.table.setDragDropOverwriteMode(False)
        self.table.rows_reordered.connect(self._apply_drag_order)
        self.table.horizontalHeader().setStretchLastSection(True)
        self.table.itemSelectionChanged.connect(self._selection_changed)
        self.detail_splitter.addWidget(self.table)

        self.inspector_panel = QWidget(self.detail_splitter)
        self.inspector_panel.setObjectName("timelineInspector")
        self.inspector_panel.setMinimumWidth(260)
        inspector_layout = QVBoxLayout(self.inspector_panel)
        inspector_layout.setContentsMargins(14, 12, 14, 12)
        inspector_layout.setSpacing(10)
        self.inspector_heading = QLabel("Clip inspector", self.inspector_panel)
        self.inspector_heading.setObjectName("timelineSectionHeading")
        inspector_layout.addWidget(self.inspector_heading)
        inspector = QFormLayout()
        inspector.setFieldGrowthPolicy(QFormLayout.FieldGrowthPolicy.ExpandingFieldsGrow)
        self.selected_label = QLabel("Select a clip to inspect it.", self)
        self.selected_label.setWordWrap(True)
        inspector.addRow("Selected clip", self.selected_label)

        self.duration = QDoubleSpinBox(self)
        self.duration.setRange(0.01, 86400)
        self.duration.setDecimals(3)
        self.duration.setSingleStep(0.25)
        self.duration.setSuffix(" s")
        inspector.addRow("Duration", self.duration)

        self.fit_mode = QComboBox(self)
        self.fit_mode.setObjectName("timelineClipFitMode")
        self.fit_mode.addItems(["cover", "contain", "stretch"])
        self.fit_mode.setToolTip(
            "How this clip is fitted to the project frame: crop to fill, "
            "fit inside, or distort to fill."
        )
        inspector.addRow("Asset sizing", self.fit_mode)
        self.apply_fit_button = QPushButton("Apply sizing", self)
        self.apply_fit_button.setEnabled(False)
        self.apply_fit_button.clicked.connect(self.apply_fit_mode)
        inspector.addRow(self.apply_fit_button)


        self.start_time = QDoubleSpinBox(self)
        self.start_time.setRange(0.0, 86400)
        self.start_time.setDecimals(3)
        self.start_time.setSingleStep(0.25)
        self.start_time.setSuffix(" s")
        inspector.addRow("Start (adjust previous clip)", self.start_time)

        buttons = QHBoxLayout()
        self.apply_start_button = QPushButton("Apply start time", self)
        self.apply_start_button.clicked.connect(self.apply_start_time)
        self.apply_start_button.setEnabled(False)
        buttons.addWidget(self.apply_start_button)
        self.move_up_button = QPushButton("Move up", self)
        self.move_up_button.clicked.connect(self.move_up)
        self.move_up_button.setEnabled(False)
        buttons.addWidget(self.move_up_button)
        self.move_down_button = QPushButton("Move down", self)
        self.move_down_button.clicked.connect(self.move_down)
        self.move_down_button.setEnabled(False)
        buttons.addWidget(self.move_down_button)
        self.apply_button = QPushButton("Apply duration (ripple)", self)
        self.apply_button.clicked.connect(self.apply_duration)
        self.apply_button.setEnabled(False)
        buttons.addWidget(self.apply_button)
        self.lock_button = QPushButton("Lock clip", self)
        self.lock_button.clicked.connect(self.toggle_lock)
        self.lock_button.setEnabled(False)
        buttons.addWidget(self.lock_button)
        buttons.addStretch(1)
        inspector.addRow(buttons)
        inspector_layout.addLayout(inspector)
        inspector_layout.addStretch(1)
        self.detail_splitter.addWidget(self.inspector_panel)
        self.detail_splitter.setStretchFactor(0, 3)
        self.detail_splitter.setStretchFactor(1, 2)
        self.detail_splitter.setSizes([620, 360])
        self.workspace_splitter.addWidget(self.detail_splitter)
        self.workspace_splitter.setStretchFactor(0, 3)
        self.workspace_splitter.setStretchFactor(1, 2)
        self.workspace_splitter.setSizes([420, 260])

        self.status = QLabel(
            "Duration changes ripple subsequent clips. Start-time edits adjust the preceding clip. "
            "Reordering moves unlocked clips within unlocked neighbors; "
            "locked clips are fixed boundaries. "
            "Source files are never modified.",
            self,
        )
        self.status.setWordWrap(True)
        root.addWidget(self.status)

    def _on_canvas_seek_requested(self, seconds: float) -> None:
        self.set_playhead_seconds(seconds)
        self.preview_seek_requested.emit(seconds)

    def _scroll_timeline_horizontally(self, delta: int) -> None:
        """Apply Shift-wheel movement to the timeline's horizontal scrollbar."""
        scrollbar = self.timeline_scroll.horizontalScrollBar()
        scrollbar.setValue(scrollbar.value() + delta)

    def _on_canvas_drag_position(self, canvas_x: float) -> None:
        """Start edge scrolling while a clip is being dragged near the viewport edge."""
        scrollbar = self.timeline_scroll.horizontalScrollBar()
        viewport_x = canvas_x - scrollbar.value()
        viewport_width = self.timeline_scroll.viewport().width()
        edge_margin = 36
        direction = 0
        if (
            viewport_x >= viewport_width - edge_margin
            and scrollbar.value() < scrollbar.maximum()
        ):
            direction = 1
        elif viewport_x <= edge_margin and scrollbar.value() > scrollbar.minimum():
            direction = -1
        self._drag_auto_scroll_direction = direction
        if direction:
            if not self._drag_auto_scroll_timer.isActive():
                self._drag_auto_scroll_timer.start()
        else:
            self._drag_auto_scroll_timer.stop()

    def _auto_scroll_timeline(self) -> None:
        """Scroll in small steps and advance the canvas-space drag pointer equally."""
        if not self._drag_auto_scroll_direction:
            self._drag_auto_scroll_timer.stop()
            return
        scrollbar = self.timeline_scroll.horizontalScrollBar()
        previous_value = scrollbar.value()
        scrollbar.setValue(previous_value + self._drag_auto_scroll_direction * 12)
        delta = scrollbar.value() - previous_value
        if not delta:
            self._on_canvas_drag_finished()
            return
        self.timeline_canvas.shift_drag_pointer(delta)

    def _on_canvas_drag_finished(self) -> None:
        self._drag_auto_scroll_direction = 0
        self._drag_auto_scroll_timer.stop()

    def set_playhead_seconds(self, seconds: float) -> None:
        self.timeline_canvas.set_playhead_seconds(seconds)
        if self.follow_playhead.isChecked():
            self._ensure_playhead_visible()

    def _ensure_clip_visible(self, item_id: str) -> None:
        """Reveal a selected clip without moving clips already inside the viewport."""
        geometry = self.timeline_canvas.clip_geometry(item_id)
        viewport_width = self.timeline_scroll.viewport().width()
        if geometry is None or viewport_width <= 0:
            return
        left, _top, width, _height = geometry
        right = left + width
        scrollbar = self.timeline_scroll.horizontalScrollBar()
        viewport_left = scrollbar.value()
        viewport_right = viewport_left + viewport_width
        margin = min(48, viewport_width // 4)
        if left < viewport_left + margin:
            scrollbar.setValue(round(left - margin))
        elif right > viewport_right - margin:
            scrollbar.setValue(round(right - viewport_width + margin))

    def _ensure_overlay_visible(self, overlay_id: str) -> None:
        """Reveal a selected text overlay on both axes without recentering it."""
        geometry = self.timeline_canvas.text_overlay_geometry(overlay_id)
        viewport_width = self.timeline_scroll.viewport().width()
        if geometry is None or viewport_width <= 0:
            return
        left, top, width, height = geometry
        right = left + width
        horizontal = self.timeline_scroll.horizontalScrollBar()
        viewport_left = horizontal.value()
        viewport_right = viewport_left + viewport_width
        horizontal_margin = min(48, viewport_width // 4)
        if left < viewport_left + horizontal_margin:
            horizontal.setValue(round(left - horizontal_margin))
        elif right > viewport_right - horizontal_margin:
            horizontal.setValue(round(right - viewport_width + horizontal_margin))

        vertical = self.timeline_scroll.verticalScrollBar()
        viewport_height = self.timeline_scroll.viewport().height()
        if viewport_height <= 0:
            return
        viewport_top = vertical.value()
        viewport_bottom = viewport_top + viewport_height
        vertical_margin = min(12, viewport_height // 8)
        if top < viewport_top + vertical_margin:
            vertical.setValue(round(top - vertical_margin))
        elif top + height > viewport_bottom - vertical_margin:
            vertical.setValue(round(top + height - viewport_height + vertical_margin))

    def _ensure_playhead_visible(self) -> None:
        """Scroll only when the playhead approaches a horizontal viewport edge."""
        canvas = self.timeline_canvas
        scrollbar = self.timeline_scroll.horizontalScrollBar()
        viewport_width = self.timeline_scroll.viewport().width()
        if viewport_width <= 0:
            return
        playhead_x = canvas.LEFT_GUTTER + canvas.playhead_seconds * canvas._scale
        viewport_x = playhead_x - scrollbar.value()
        edge_margin = min(48, viewport_width // 4)
        if viewport_x < edge_margin:
            scrollbar.setValue(round(playhead_x - edge_margin))
        elif viewport_x > viewport_width - edge_margin:
            scrollbar.setValue(round(playhead_x - viewport_width + edge_margin))

    def focus_text_overlay(self, overlay_id: str) -> bool:
        """Select an overlay, move the playhead and reveal its lane and timing."""
        if self.timeline is None:
            return False
        overlay = next(
            (
                item for item in self.timeline.text_overlays
                if item.overlay_id == overlay_id
            ),
            None,
        )
        if overlay is None:
            return False
        self.table.clearSelection()
        self.timeline_canvas.set_selected_item(None)
        self.timeline_canvas.set_selected_text_overlay(overlay_id)
        self.zoom_selection_button.setEnabled(True)
        self.set_playhead_seconds(overlay.start_seconds)
        self._ensure_overlay_visible(overlay_id)
        self.preview_seek_requested.emit(overlay.start_seconds)
        return True

    def _change_zoom(self, multiplier: float) -> None:
        canvas = self.timeline_canvas
        scrollbar = self.timeline_scroll.horizontalScrollBar()
        viewport_width = self.timeline_scroll.viewport().width()
        center_x = scrollbar.value() + viewport_width / 2
        center_seconds = max(0.0, (center_x - canvas.LEFT_GUTTER) / canvas._scale)
        canvas.set_zoom(canvas.zoom * multiplier)
        scrollbar.setValue(
            max(0, canvas._time_x(center_seconds) - viewport_width // 2)
        )
        self._update_zoom_label()

    def _zoom_at_canvas_x(self, multiplier: float, canvas_x: float) -> None:
        """Change zoom while keeping the time under the pointer at the same viewport x."""
        canvas = self.timeline_canvas
        scrollbar = self.timeline_scroll.horizontalScrollBar()
        viewport_x = canvas_x - scrollbar.value()
        anchor_seconds = canvas._x_to_time(canvas_x)
        canvas.set_zoom(canvas.zoom * multiplier)
        scrollbar.setValue(round(canvas._time_x(anchor_seconds) - viewport_x))
        self._update_zoom_label()

    def fit_timeline(self) -> None:
        canvas = self.timeline_canvas
        if canvas._timeline_duration <= 0:
            return
        available = max(
            1,
            self.timeline_scroll.viewport().width()
            - canvas.LEFT_GUTTER
            - canvas.RIGHT_GUTTER,
        )
        factor = available / (canvas._timeline_duration * canvas.PIXELS_PER_SECOND)
        canvas.set_zoom(min(canvas.MAX_ZOOM, max(canvas.MIN_ZOOM, factor)))
        self.timeline_scroll.horizontalScrollBar().setValue(0)
        self._update_zoom_label()

    def fit_selection(self) -> None:
        """Zoom to the selected clip or text overlay and center it in the viewport."""
        if self.timeline is None:
            return
        selected_overlay_id = self.timeline_canvas.selected_text_overlay_id
        if selected_overlay_id is not None:
            selected = next(
                (
                    overlay for overlay in self.timeline.text_overlays
                    if overlay.overlay_id == selected_overlay_id
                ),
                None,
            )
        elif self._selected_item_id is not None:
            selected = next(
                (
                    clip for clip in self.timeline.items
                    if clip.item_id == self._selected_item_id
                ),
                None,
            )
        else:
            selected = None
        if selected is None:
            return

        start = selected.start_seconds
        end = selected.end_seconds
        duration = max(0.01, end - start)
        canvas = self.timeline_canvas
        viewport_width = self.timeline_scroll.viewport().width()
        available = max(1, viewport_width - 32)
        factor = available / (duration * canvas.PIXELS_PER_SECOND)
        canvas.set_zoom(min(canvas.MAX_ZOOM, max(canvas.MIN_ZOOM, factor)))
        center_x = canvas._time_x((start + end) / 2)
        self.timeline_scroll.horizontalScrollBar().setValue(
            max(0, round(center_x - viewport_width / 2))
        )
        self._update_zoom_label()

    def _update_zoom_label(self) -> None:
        self.zoom_label.setText(f"{round(self.timeline_canvas.zoom * 100)}%")

    def edit_video_effects(self) -> None:
        """Open the separate top-of-composition video-effect stack editor."""
        if self.timeline is None:
            return
        choices = (
            ("Film grain", "grain"),
            ("Vignette", "vignette"),
            ("Scanlines", "scanlines"),
            ("Chromatic aberration", "chromatic-aberration"),
            ("Lens flare", "lens-flare"),
            ("Glitch", "glitch"),
        )
        footage_layers = [
            layer for layer in self.timeline.visual_effect_layers
            if layer.scope == "footage"
        ]
        composition_layers = [
            layer for layer in self.timeline.visual_effect_layers
            if layer.scope == "composition"
        ]
        dialog = EffectStackDialog(
            "Video effects", VisualEffectLayer, choices,
            composition_layers, self,
        )
        if dialog.exec() == QDialog.DialogCode.Accepted:
            normalized = footage_layers + [
                replace(layer, scope="composition") for layer in dialog.layers
            ]
            self.timeline = replace(self.timeline, visual_effect_layers=normalized)
            self.timeline_changed.emit(self.timeline)
            self.summary.setText(
                f"{self.timeline.name} · {len(normalized)} video effect layer(s) · "
                f"{self.timeline.duration_seconds:.2f} s total"
            )

    def set_timeline(self, timeline: Timeline) -> None:
        """Display a new active timeline."""
        self._on_canvas_drag_finished()
        self.timeline = timeline
        self._selected_item_id = None
        self.timeline_canvas.set_selected_item(None)
        self.timeline_canvas.set_selected_text_overlay(None)
        self.zoom_selection_button.setEnabled(False)
        self.timeline_canvas.set_timeline(timeline)
        self.timeline_canvas.set_playhead_seconds(0.0)
        self._update_zoom_label()
        self._refresh_waveform()
        self._populate()
        self.selected_label.setText("Select a clip to inspect it.")
        self.apply_button.setEnabled(False)
        self.apply_start_button.setEnabled(False)
        self.lock_button.setEnabled(False)
        self.move_up_button.setEnabled(False)
        self.move_down_button.setEnabled(False)

    def _refresh_waveform(self) -> None:
        """Load the first soundtrack waveform asynchronously and cache its envelope."""
        self._waveform_revision += 1
        revision = self._waveform_revision
        previous_worker = self._waveform_thread
        self._waveform_thread = None
        if previous_worker is not None and previous_worker.isRunning():
            previous_worker.cancel()
            previous_worker.wait(5000)
        self.timeline_canvas.set_waveform_data(None)
        if self.timeline is None or not self.timeline.audio_tracks:
            self.waveform_status.setText("No soundtrack is assigned to this project.")
            return

        track = self.timeline.audio_tracks[0]
        source = Path(track.source_path).expanduser()
        try:
            stat = source.stat()
            cache_key = (str(source.resolve()), stat.st_mtime_ns, stat.st_size)
        except OSError:
            cache_key = (str(source), -1, -1)
        self.waveform_status.setText(
            f"{source.name} · starts at {track.start_seconds:.2f} s · "
            f"{track.duration_seconds:.2f} s"
        )
        cached = self._waveform_cache.get(cache_key)
        if cached is not None:
            self.timeline_canvas.set_waveform_data(cached)
            return

        self.waveform_status.setText(
            f"Decoding waveform for {source.name} in the background…"
        )
        worker = WaveformAnalysisThread(str(source), self)
        self._waveform_thread = worker
        worker.waveform_ready.connect(
            lambda data, current=revision, key=cache_key, active_track=track: (
                self._apply_waveform(data, current, key, active_track)
            )
        )
        worker.waveform_failed.connect(
            lambda message, current=revision: self._waveform_failed(message, current)
        )
        worker.finished.connect(self._waveform_thread_finished)
        worker.start()

    def _apply_waveform(
        self,
        data: WaveformData,
        revision: int,
        cache_key: tuple[str, int, int],
        track,
    ) -> None:
        if revision != self._waveform_revision or self.timeline is None:
            return
        self._waveform_cache[cache_key] = data
        self.timeline_canvas.set_waveform_data(data)
        self.waveform_status.setText(
            f"{Path(track.source_path).name} · waveform ready · "
            f"{data.duration_seconds:.1f} s source audio"
        )

    def _waveform_failed(self, message: str, revision: int) -> None:
        if revision == self._waveform_revision:
            self.waveform_status.setText(f"Waveform unavailable: {message}")

    def _waveform_thread_finished(self) -> None:
        """Release a completed waveform worker."""
        worker = self.sender()
        if worker is self._waveform_thread:
            self._waveform_thread = None
        if isinstance(worker, WaveformAnalysisThread):
            worker.deleteLater()

    def wait_for_waveform(self) -> None:
        """Stop an active waveform decoder before the window is destroyed."""
        worker = self._waveform_thread
        if worker is not None:
            worker.cancel()
            worker.wait(5000)
            self._waveform_thread = None

    def closeEvent(self, event) -> None:
        """Stop background waveform decoding before the panel is destroyed."""
        self.wait_for_waveform()
        super().closeEvent(event)

    def _populate(self) -> None:
        self.table.blockSignals(True)
        self.table.setRowCount(0)
        timeline = self.timeline
        if timeline is None:
            self.summary.setText("No active timeline")
            self.table.blockSignals(False)
            return

        self.timeline_canvas.set_timeline(timeline)
        self.summary.setText(
            f"{timeline.name} · {len(timeline.items)} visual clips · "
            f"{timeline.duration_seconds:.2f} s total · "
            f"{timeline.width} × {timeline.height} at {timeline.frame_rate:g} fps"
        )
        for index, clip in enumerate(timeline.items, start=1):
            row = self.table.rowCount()
            self.table.insertRow(row)
            values = (
                str(index),
                clip.kind.value.title(),
                Path(clip.source_path).name,
                f"{clip.start_seconds:.3f}",
                f"{clip.duration_seconds:.3f}",
                f"{clip.end_seconds:.3f}",
                "Yes" if clip.locked else "No",
            )
            for column, value in enumerate(values):
                cell = QTableWidgetItem(value)
                if column == 0:
                    cell.setData(Qt.ItemDataRole.UserRole, clip.item_id)
                    cell.setData(Qt.ItemDataRole.UserRole + 1, clip.locked)
                self.table.setItem(row, column, cell)
            self.table.item(row, 2).setToolTip(clip.source_path)
        self.table.resizeColumnsToContents()
        self.table.blockSignals(False)

    def _selection_changed(self) -> None:
        rows = self.table.selectionModel().selectedRows()
        if not rows or self.timeline is None:
            self._selected_item_id = None
            self.timeline_canvas.set_selected_item(None)
            self.zoom_selection_button.setEnabled(
                self.timeline_canvas.selected_text_overlay_id is not None
            )
            self.selected_label.setText("Select a clip to inspect it.")
            self.apply_button.setEnabled(False)
            self.apply_fit_button.setEnabled(False)
            self.apply_start_button.setEnabled(False)
            self.lock_button.setEnabled(False)
            self.move_up_button.setEnabled(False)
            self.move_down_button.setEnabled(False)
            return
        row = rows[0].row()
        item_id = self.table.item(row, 0).data(Qt.ItemDataRole.UserRole)
        clip = next((item for item in self.timeline.items if item.item_id == item_id), None)
        if clip is None:
            return
        self._selected_item_id = item_id
        self.timeline_canvas.set_selected_item(item_id)
        self.timeline_canvas.set_selected_text_overlay(None)
        self.zoom_selection_button.setEnabled(True)
        self._ensure_clip_visible(item_id)
        self.selected_label.setText(
            f"{clip.kind.value.title()} · {Path(clip.source_path).name}\n"
            f"Start {clip.start_seconds:.3f} s · End {clip.end_seconds:.3f} s · "
            f"{'Locked' if clip.locked else 'Unlocked'}"
        )
        self.duration.setValue(clip.duration_seconds)
        self.fit_mode.setCurrentText(clip.fit_mode)
        self.apply_fit_button.setEnabled(True)
        self.apply_button.setEnabled(True)
        self.lock_button.setEnabled(True)
        self.lock_button.setText("Unlock clip" if clip.locked else "Lock clip")
        self._update_move_buttons()
        self._update_start_time_control()

    def _update_start_time_control(self) -> None:
        """Allow changing a clip boundary only when both adjacent clips are unlocked."""
        if self.timeline is None or self._selected_item_id is None:
            self.apply_start_button.setEnabled(False)
            return
        index = next(
            (
                i
                for i, item in enumerate(self.timeline.items)
                if item.item_id == self._selected_item_id
            ),
            None,
        )
        if index is None or index == 0:
            self.apply_start_button.setEnabled(False)
            return
        previous = self.timeline.items[index - 1]
        selected = self.timeline.items[index]
        self.apply_start_button.setEnabled(
            not previous.locked and all(not item.locked for item in self.timeline.items[index:])
        )
        self.start_time.setRange(previous.start_seconds + 0.001, 86400.0)
        self.start_time.setValue(selected.start_seconds)

    def apply_start_time(self) -> None:
        """Adjust the previous clip's duration to move the selected clip boundary."""
        if self.timeline is None or self._selected_item_id is None:
            return
        index = next(
            (
                i
                for i, item in enumerate(self.timeline.items)
                if item.item_id == self._selected_item_id
            ),
            None,
        )
        if index is None or index == 0:
            return
        previous = self.timeline.items[index - 1]
        selected = self.timeline.items[index]
        if previous.locked or any(item.locked for item in self.timeline.items[index:]):
            self.status.setText("Cannot ripple a start-time change across locked clips.")
            return
        new_start = self.start_time.value()
        new_duration = new_start - previous.start_seconds
        if new_duration <= 0:
            self.status.setText("The preceding clip must retain a positive duration.")
            return
        if previous.fade_in_seconds + previous.fade_out_seconds > new_duration:
            QMessageBox.warning(
                self,
                "Invalid start time",
                "The preceding clip's new duration is shorter than its combined fade durations.",
            )
            return
        updated_items = list(self.timeline.items)
        updated_items[index - 1] = replace(
            previous,
            duration_seconds=new_duration,
        )
        delta = new_start - selected.start_seconds
        for later_index in range(index, len(updated_items)):
            updated_items[later_index] = replace(
                updated_items[later_index],
                start_seconds=updated_items[later_index].start_seconds + delta,
            )
        try:
            updated = Timeline(
                name=self.timeline.name,
                width=self.timeline.width,
                height=self.timeline.height,
                frame_rate=self.timeline.frame_rate,
                items=updated_items,
                audio_tracks=list(self.timeline.audio_tracks),
                text_overlays=list(self.timeline.text_overlays),
                lyrics=self.timeline.lyrics,
                project_id=self.timeline.project_id,
                schema_version=self.timeline.schema_version,
            )
        except (TimelineValidationError, ValueError) as exc:
            self.status.setText(f"Could not apply start time: {exc}")
            return
        selected_item_id = self._selected_item_id
        self.timeline = updated
        self._populate()
        self._selected_item_id = selected_item_id
        self._select_item(selected_item_id)
        self.status.setText(
            f"Moved clip boundary to {new_start:.3f} s by adjusting the preceding clip."
        )
        self.timeline_changed.emit(updated)

    def _apply_canvas_duration(self, item_id: str, duration: float) -> None:
        """Apply a graphical right-edge resize through the existing duration editor."""
        if self.timeline is None:
            return
        self._select_item(item_id)
        self.duration.setValue(duration)
        self.apply_duration()

    def _apply_canvas_start_time(self, item_id: str, start_time: float) -> None:
        """Apply a graphical left-edge resize through the existing boundary editor."""
        if self.timeline is None:
            return
        self._select_item(item_id)
        if not self.apply_start_button.isEnabled():
            self.status.setText(
                "Cannot move this boundary: the preceding or affected clips are locked."
            )
            return
        self.start_time.setValue(start_time)
        self.apply_start_time()

    def _apply_drag_order(self, item_ids: list[str], moved_item_id: str) -> None:
        """Apply a table drag order while keeping locked clips at fixed indices."""
        if self.timeline is None:
            return
        current_items = {item.item_id: item for item in self.timeline.items}
        if len(item_ids) != len(current_items) or set(item_ids) != set(current_items):
            self._populate()
            return
        if any(
            item.locked and item_ids[index] != item.item_id
            for index, item in enumerate(self.timeline.items)
        ):
            self._populate()
            self.status.setText("Locked clips are fixed boundaries and cannot be crossed.")
            return

        original_segments = {}
        segment_index = 0
        for item in self.timeline.items:
            if item.locked:
                segment_index += 1
            else:
                original_segments[item.item_id] = segment_index
        proposed_segment = 0
        for item_id in item_ids:
            item = current_items[item_id]
            if item.locked:
                proposed_segment += 1
            elif original_segments[item_id] != proposed_segment:
                self._populate()
                self.status.setText("Clips cannot be reordered across locked boundaries.")
                return

        cursor = 0.0
        reordered = []
        for item_id in item_ids:
            item = current_items[item_id]
            reordered.append(replace(item, start_seconds=cursor))
            cursor += item.duration_seconds
        try:
            updated = Timeline(
                name=self.timeline.name,
                width=self.timeline.width,
                height=self.timeline.height,
                frame_rate=self.timeline.frame_rate,
                items=reordered,
                audio_tracks=list(self.timeline.audio_tracks),
                text_overlays=list(self.timeline.text_overlays),
                lyrics=self.timeline.lyrics,
                project_id=self.timeline.project_id,
                schema_version=self.timeline.schema_version,
            )
        except (TimelineValidationError, ValueError) as exc:
            self._populate()
            self.status.setText(f"Could not reorder clips: {exc}")
            return

        self.timeline = updated
        self._populate()
        self._selected_item_id = moved_item_id
        self._select_item(moved_item_id)
        self.status.setText(
            "Reordered clip by drag and drop; visual clips were retimed in sequence."
        )
        self.timeline_changed.emit(updated)

    def _update_move_buttons(self) -> None:
        """Enable reordering only within the selected clip's unlocked neighbors."""
        if self.timeline is None or self._selected_item_id is None:
            self.move_up_button.setEnabled(False)
            self.move_down_button.setEnabled(False)
            return
        index = next(
            (
                i
                for i, item in enumerate(self.timeline.items)
                if item.item_id == self._selected_item_id
            ),
            None,
        )
        if index is None:
            self.move_up_button.setEnabled(False)
            self.move_down_button.setEnabled(False)
            return
        selected = self.timeline.items[index]
        self.move_up_button.setEnabled(
            not selected.locked and index > 0 and not self.timeline.items[index - 1].locked
        )
        self.move_down_button.setEnabled(
            not selected.locked
            and index < len(self.timeline.items) - 1
            and not self.timeline.items[index + 1].locked
        )

    def move_up(self) -> None:
        """Move the selected unlocked clip one position earlier."""
        self._move_selected(-1)

    def move_down(self) -> None:
        """Move the selected unlocked clip one position later."""
        self._move_selected(1)

    def _move_selected(self, direction: int) -> None:
        if self.timeline is None or self._selected_item_id is None:
            return
        items = list(self.timeline.items)
        index = next(
            (i for i, item in enumerate(items) if item.item_id == self._selected_item_id),
            None,
        )
        if index is None:
            return
        target = index + direction
        if (
            target < 0
            or target >= len(items)
            or items[index].locked
            or items[target].locked
        ):
            return
        items[index], items[target] = items[target], items[index]
        cursor = 0.0
        reordered = []
        for item in items:
            reordered.append(replace(item, start_seconds=cursor))
            cursor += item.duration_seconds
        try:
            updated = Timeline(
                name=self.timeline.name,
                width=self.timeline.width,
                height=self.timeline.height,
                frame_rate=self.timeline.frame_rate,
                items=reordered,
                audio_tracks=list(self.timeline.audio_tracks),
                text_overlays=list(self.timeline.text_overlays),
                lyrics=self.timeline.lyrics,
                project_id=self.timeline.project_id,
                schema_version=self.timeline.schema_version,
            )
        except (TimelineValidationError, ValueError) as exc:
            self.status.setText(f"Could not reorder clips: {exc}")
            return
        selected_item_id = self._selected_item_id
        self.timeline = updated
        self._populate()
        self._selected_item_id = selected_item_id
        self._select_item(selected_item_id)
        self.status.setText("Reordered clip; all visual clips were retimed in sequence.")
        self.timeline_changed.emit(updated)

    def toggle_lock(self) -> None:
        """Toggle the selected clip lock without changing its timing or source."""
        if self.timeline is None or self._selected_item_id is None:
            return
        updated_items = [
            replace(clip, locked=not clip.locked)
            if clip.item_id == self._selected_item_id
            else clip
            for clip in self.timeline.items
        ]
        updated = Timeline(
            name=self.timeline.name,
            width=self.timeline.width,
            height=self.timeline.height,
            frame_rate=self.timeline.frame_rate,
            items=updated_items,
            audio_tracks=list(self.timeline.audio_tracks),
            text_overlays=list(self.timeline.text_overlays),
            lyrics=self.timeline.lyrics,
            project_id=self.timeline.project_id,
            schema_version=self.timeline.schema_version,
        )
        selected_item_id = self._selected_item_id
        selected = next(item for item in updated.items if item.item_id == selected_item_id)
        self.timeline = updated
        self._populate()
        self._selected_item_id = selected_item_id
        self._select_item(selected_item_id)
        state = "locked" if selected.locked else "unlocked"
        self.status.setText(f"Clip {state}. Its timing and source are unchanged.")
        self.timeline_changed.emit(updated)

    def apply_fit_mode(self) -> None:
        """Change the selected clip's sizing mode without altering other project settings."""
        if self.timeline is None or self._selected_item_id is None:
            return
        selected = self._selected_item_id
        try:
            updated_items = [
                replace(item, fit_mode=self.fit_mode.currentText())
                if item.item_id == selected else item
                for item in self.timeline.items
            ]
            updated = replace(self.timeline, items=updated_items)
        except (TimelineValidationError, ValueError) as exc:
            self.status.setText(f"Could not update asset sizing: {exc}")
            return
        self.timeline = updated
        self._populate()
        self._select_item(selected)
        self.status.setText(
            f"Updated selected clip sizing to '{self.fit_mode.currentText()}'."
        )
        self.timeline_changed.emit(updated)

    def apply_duration(self) -> None:
        """Change one clip duration and ripple the timing of all later clips."""
        if self.timeline is None or self._selected_item_id is None:
            return
        selected_index = next(
            (
                index
                for index, clip in enumerate(self.timeline.items)
                if clip.item_id == self._selected_item_id
            ),
            None,
        )
        if selected_index is None:
            return

        original = self.timeline.items[selected_index]
        if original.locked or any(
            clip.locked for clip in self.timeline.items[selected_index + 1 :]
        ):
            self.status.setText(
                "Cannot ripple a duration change across locked clips."
            )
            return
        new_duration = self.duration.value()
        if original.fade_in_seconds + original.fade_out_seconds > new_duration:
            QMessageBox.warning(
                self,
                "Invalid duration",
                "The new duration is shorter than the clip's combined fade durations.",
            )
            return

        delta = new_duration - original.duration_seconds
        updated_items: list[TimelineItem] = []
        try:
            for index, clip in enumerate(self.timeline.items):
                if index == selected_index:
                    updated_items.append(replace(clip, duration_seconds=new_duration))
                elif index > selected_index:
                    updated_items.append(
                        replace(clip, start_seconds=clip.start_seconds + delta)
                    )
                else:
                    updated_items.append(clip)
            updated = Timeline(
                name=self.timeline.name,
                width=self.timeline.width,
                height=self.timeline.height,
                frame_rate=self.timeline.frame_rate,
                items=updated_items,
                audio_tracks=list(self.timeline.audio_tracks),
                text_overlays=list(self.timeline.text_overlays),
                lyrics=self.timeline.lyrics,
                project_id=self.timeline.project_id,
                schema_version=self.timeline.schema_version,
            )
        except (TimelineValidationError, ValueError) as exc:
            self.status.setText(f"Could not apply duration: {exc}")
            return

        selected_item_id = self._selected_item_id
        self.timeline = updated
        self._populate()
        self._selected_item_id = selected_item_id
        self._select_item(selected_item_id)
        self.status.setText(
            f"Updated clip duration to {new_duration:.3f} s; "
            f"shifted subsequent clips by {delta:+.3f} s."
        )
        self.timeline_changed.emit(updated)

    def _select_item(self, item_id: str) -> None:
        for row in range(self.table.rowCount()):
            if self.table.item(row, 0).data(Qt.ItemDataRole.UserRole) == item_id:
                self.table.selectRow(row)
                item = self.table.item(row, 0)
                if item is not None:
                    self.table.scrollToItem(item)
                return
