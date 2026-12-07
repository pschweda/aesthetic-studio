"""A compact, time-scaled graphical overview of visual and audio tracks."""

from __future__ import annotations

from math import floor, log10
from pathlib import Path

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QColor, QFont, QPainter, QPen
from PySide6.QtWidgets import QSizePolicy, QWidget

from aesthetic_studio.gui.waveform import WaveformData
from aesthetic_studio.project.models import Timeline


class TimelineCanvas(QWidget):
    """Paint a shared time ruler, visual clips and soundtrack waveform."""

    clip_selected = Signal(str)
    text_overlay_selected = Signal(str)
    clips_reorder_requested = Signal(object, str)
    clip_duration_requested = Signal(str, float)
    clip_start_requested = Signal(str, float)
    timeline_seek_requested = Signal(float)
    drag_position_changed = Signal(float)
    drag_finished = Signal()
    zoom_requested = Signal(float, float)
    horizontal_scroll_requested = Signal(int)

    LEFT_GUTTER = 92
    RIGHT_GUTTER = 24
    TOP = 12
    RULER_HEIGHT = 28
    VISUAL_TOP = 48
    VISUAL_HEIGHT = 46
    TEXT_TOP = 104
    TEXT_HEIGHT = 28
    TEXT_LANE_GAP = 2
    AUDIO_TOP_BASE = 144
    AUDIO_HEIGHT = 54
    BOTTOM = 12
    MINIMUM_WIDTH = 900
    PIXELS_PER_SECOND = 80
    MIN_ZOOM = 0.05
    MAX_ZOOM = 8.0

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.timeline: Timeline | None = None
        self.waveform_data: WaveformData | None = None
        self.selected_item_id: str | None = None
        self.selected_text_overlay_id: str | None = None
        self._timeline_duration = 1.0
        self._scale = float(self.PIXELS_PER_SECOND)
        self._zoom = 1.0
        self.playhead_seconds = 0.0
        self._drag_mode: str | None = None
        self._drag_item_id: str | None = None
        self._drag_start_x = 0.0
        self._drag_current_x = 0.0
        self._drag_original_start = 0.0
        self._drag_original_duration = 0.0
        self.setMouseTracking(True)
        self.setMinimumHeight(180)
        self.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
        self.setToolTip("Click a visual clip to select it in the timeline inspector")

    def set_timeline(self, timeline: Timeline | None) -> None:
        self.timeline = timeline
        self._update_geometry()
        self.update()

    @property
    def AUDIO_TOP(self) -> int:
        """Place the soundtrack below all automatically packed text lanes."""
        return self.AUDIO_TOP_BASE + (self._text_lane_count() - 1) * (
            self.TEXT_HEIGHT + self.TEXT_LANE_GAP
        )

    def _text_overlay_lanes(self) -> dict[str, int]:
        """Pack overlapping overlays into separate lanes using start-time order."""
        if self.timeline is None:
            return {}
        lane_end_times: list[float] = []
        assignments: dict[str, int] = {}
        overlays = sorted(
            self.timeline.text_overlays,
            key=lambda item: (item.start_seconds, item.end_seconds, item.overlay_id),
        )
        for overlay in overlays:
            lane = next(
                (
                    index
                    for index, lane_end in enumerate(lane_end_times)
                    if overlay.start_seconds >= lane_end
                ),
                len(lane_end_times),
            )
            if lane == len(lane_end_times):
                lane_end_times.append(overlay.end_seconds)
            else:
                lane_end_times[lane] = overlay.end_seconds
            assignments[overlay.overlay_id] = lane
        return assignments

    def _text_lane_count(self) -> int:
        return max(self._text_overlay_lanes().values(), default=0) + 1

    @staticmethod
    def _text_lane_label(lane: int) -> str:
        """Return the one-based visual label for a packed text lane."""
        return f"L{lane + 1}"

    def set_waveform_data(self, data: WaveformData | None) -> None:
        self.waveform_data = data
        self.update()

    def set_selected_item(self, item_id: str | None) -> None:
        self.selected_item_id = item_id
        self.update()

    def set_selected_text_overlay(self, overlay_id: str | None) -> None:
        """Highlight one text or lyric overlay on the timeline."""
        self.selected_text_overlay_id = overlay_id
        self.update()

    @property
    def zoom(self) -> float:
        return self._zoom

    def set_zoom(self, factor: float) -> None:
        self._zoom = min(self.MAX_ZOOM, max(self.MIN_ZOOM, float(factor)))
        self._update_geometry()
        self.update()

    def set_playhead_seconds(self, seconds: float) -> None:
        self.playhead_seconds = min(self._timeline_duration, max(0.0, float(seconds)))
        self.update()

    def shift_drag_pointer(self, delta_x: int) -> None:
        """Keep the drag pointer aligned when its scrollable canvas moves."""
        if self._drag_mode is None:
            return
        self._drag_current_x += delta_x
        self.update()

    def _ruler_tick_interval(self) -> float:
        """Choose a readable time interval based on the current horizontal scale."""
        target_interval = 72.0 / max(self._scale, 0.001)
        magnitude = 10 ** floor(log10(target_interval))
        normalized = target_interval / magnitude
        if normalized <= 1:
            multiplier = 1
        elif normalized <= 2:
            multiplier = 2
        elif normalized <= 5:
            multiplier = 5
        else:
            multiplier = 10
        return multiplier * magnitude

    def _x_to_time(self, x: float) -> float:
        return min(
            self._timeline_duration,
            max(0.0, (x - self.LEFT_GUTTER) / max(self._scale, 0.001)),
        )

    def _ruler_hover_tooltip(self, x: float) -> str:
        """Show the exact timeline position represented by a ruler pointer."""
        return (
            f"Time: {self._x_to_time(x):.3f} s\n"
            "Click to seek or drag to scrub."
        )

    def _update_geometry(self) -> None:
        timeline = self.timeline
        if timeline is None:
            self._timeline_duration = 1.0
            self._scale = self.PIXELS_PER_SECOND * self._zoom
            self.playhead_seconds = 0.0
            self.setFixedSize(self.MINIMUM_WIDTH, self.AUDIO_TOP + self.AUDIO_HEIGHT + self.BOTTOM)
            return
        audio_end = max(
            (track.end_seconds for track in timeline.audio_tracks),
            default=0.0,
        )
        self._timeline_duration = max(timeline.duration_seconds, audio_end, 0.1)
        self.playhead_seconds = min(self.playhead_seconds, self._timeline_duration)
        self._scale = self.PIXELS_PER_SECOND * self._zoom
        desired_width = max(
            self.LEFT_GUTTER + self.RIGHT_GUTTER + 1,
            self.LEFT_GUTTER
            + self._timeline_duration * self._scale
            + self.RIGHT_GUTTER,
        )
        self.setFixedSize(
            desired_width, self.AUDIO_TOP + self.AUDIO_HEIGHT + self.BOTTOM
        )

    def clip_geometry(self, item_id: str):
        """Return the painted rectangle for a clip, useful for hit testing."""
        if self.timeline is None:
            return None
        clip = next(
            (item for item in self.timeline.items if item.item_id == item_id),
            None,
        )
        if clip is None:
            return None
        left = self.LEFT_GUTTER + round(clip.start_seconds * self._scale)
        right = self.LEFT_GUTTER + round(clip.end_seconds * self._scale)
        return left, self.VISUAL_TOP, max(3, right - left), self.VISUAL_HEIGHT

    def _time_x(self, seconds: float) -> int:
        return self.LEFT_GUTTER + round(seconds * self._scale)

    @staticmethod
    def _clip_display_label(clip, clip_index: int, width: int) -> str:
        """Use a stable clip number when a filename cannot fit at compact zoom."""
        number_label = f"#{clip_index}"
        minimum_number_width = 18 + len(str(clip_index)) * 8
        if width < minimum_number_width:
            return ""
        if width < 92:
            return number_label
        return Path(clip.source_path).name

    @staticmethod
    def _text_overlay_tooltip(overlay) -> str:
        """Show complete overlay content and timing when its block is hovered."""
        content = overlay.text if overlay.text else "(empty text layer)"
        return (
            f"Text / lyric: {content}\n"
            f"Start: {overlay.start_seconds:.3f} s\n"
            f"Duration: {overlay.duration_seconds:.3f} s\n"
            f"End: {overlay.end_seconds:.3f} s"
        )

    @staticmethod
    def _clip_tooltip(clip, clip_index: int) -> str:
        """Describe a clip fully when its on-canvas label is abbreviated."""
        details = [
            f"Clip {clip_index}: {Path(clip.source_path).name}",
            f"Type: {clip.kind.value.title()}",
            f"Start: {clip.start_seconds:.3f} s",
            f"Duration: {clip.duration_seconds:.3f} s",
            f"End: {clip.end_seconds:.3f} s",
            f"Status: {'Locked' if clip.locked else 'Unlocked'}",
        ]
        if clip.kind.value == "video":
            details.append(f"Source in-point: {clip.source_in_seconds:.3f} s")
        return "\n".join(details)


    def _resize_is_allowed(self, item_id: str, mode: str) -> bool:
        """Check whether resizing can ripple without moving any locked clip."""
        if self.timeline is None or mode not in {"resize-left", "resize-right"}:
            return False
        index = next(
            (
                position
                for position, clip in enumerate(self.timeline.items)
                if clip.item_id == item_id
            ),
            None,
        )
        if index is None:
            return False
        first_affected = index - 1 if mode == "resize-left" else index
        return first_affected >= 0 and all(
            not clip.locked for clip in self.timeline.items[first_affected:]
        )

    def _drag_reorder_preview(self) -> tuple[int, bool, int] | None:
        """Return insertion index, lock-boundary validity and marker position."""
        if (
            self.timeline is None
            or self._drag_mode != "move"
            or self._drag_item_id is None
        ):
            return None
        remaining = [
            clip for clip in self.timeline.items
            if clip.item_id != self._drag_item_id
        ]
        target_index = sum(
            1
            for clip in remaining
            if self._time_x(clip.start_seconds + clip.duration_seconds / 2)
            < self._drag_current_x
        )
        proposed_ids = [clip.item_id for clip in remaining]
        proposed_ids.insert(target_index, self._drag_item_id)
        valid = all(
            not clip.locked or proposed_ids[index] == clip.item_id
            for index, clip in enumerate(self.timeline.items)
        )
        if target_index < len(remaining):
            marker_x = self._time_x(remaining[target_index].start_seconds)
        elif remaining:
            last = remaining[-1]
            marker_x = self._time_x(last.start_seconds + last.duration_seconds)
        else:
            marker_x = self.LEFT_GUTTER
        return target_index, valid, marker_x

    def _drag_preview_values(self) -> tuple[str, float] | None:
        """Return the exact start or duration value that a resize will apply."""
        if self._drag_mode not in {"resize-left", "resize-right"}:
            return None
        delta_seconds = (
            self._drag_current_x - self._drag_start_x
        ) / max(self._scale, 0.001)
        if self._drag_mode == "resize-left":
            return "Start", max(0.0, self._drag_original_start + delta_seconds)
        return "Duration", max(0.01, self._drag_original_duration + delta_seconds)

    def _drag_preview_geometry(self, geometry: tuple[int, int, int, int]):
        """Preview the same geometry change that the corresponding edit applies."""
        if self._drag_mode not in {"resize-left", "resize-right"}:
            return geometry
        x, y, width, height = geometry
        delta = round(self._drag_current_x - self._drag_start_x)
        if self._drag_mode == "resize-left":
            # A left-edge edit moves the selected clip boundary and ripples the
            # sequence; the selected clip itself retains its duration.
            return x + delta, y, width, height
        return x, y, max(1, width + delta), height


    def wheelEvent(self, event) -> None:
        """Use Shift to scroll horizontally and Ctrl to zoom around the pointer."""
        modifiers = event.modifiers()
        if modifiers & Qt.KeyboardModifier.ControlModifier:
            delta = event.angleDelta().y()
            if not delta:
                super().wheelEvent(event)
                return
            multiplier = 1.15 ** (delta / 120)
            self.zoom_requested.emit(multiplier, event.position().x())
            event.accept()
            return
        if modifiers & Qt.KeyboardModifier.ShiftModifier:
            pixel_delta = event.pixelDelta().y()
            angle_delta = event.angleDelta().y()
            if pixel_delta:
                scroll_delta = -pixel_delta
            elif angle_delta:
                scroll_delta = -round(angle_delta / 120 * 60)
            else:
                super().wheelEvent(event)
                return
            self.horizontal_scroll_requested.emit(scroll_delta)
            event.accept()
            return
        super().wheelEvent(event)

    def paintEvent(self, event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        painter.fillRect(self.rect(), self.palette().base())
        painter.setFont(QFont(self.font().family(), 8))
        muted = self.palette().mid().color()
        text_color = self.palette().text().color()
        painter.setPen(text_color)
        painter.drawText(8, self.TOP + 18, "TIME")
        painter.drawText(8, self.VISUAL_TOP + 26, "VISUAL")
        painter.drawText(8, self.TEXT_TOP + 19, "TEXT")
        painter.drawText(8, self.AUDIO_TOP + 30, "AUDIO")

        timeline = self.timeline
        if timeline is None:
            painter.setPen(muted)
            painter.drawText(
                self.LEFT_GUTTER,
                self.VISUAL_TOP + 25,
                "Generate a sequence or open a project to see its timeline.",
            )
            return

        duration = self._timeline_duration
        interval = self._ruler_tick_interval()
        painter.setPen(QPen(muted, 1))
        painter.drawLine(
            self.LEFT_GUTTER,
            self.TOP + self.RULER_HEIGHT,
            self.width() - self.RIGHT_GUTTER,
            self.TOP + self.RULER_HEIGHT,
        )
        tick = 0
        while tick <= duration:
            x = self._time_x(tick)
            painter.drawLine(x, self.TOP + 22, x, self.AUDIO_TOP + self.AUDIO_HEIGHT)
            painter.drawText(x + 3, self.TOP + 10, f"{tick:g}s")
            tick += interval
        if tick - interval < duration:
            x = self._time_x(duration)
            painter.drawText(x - 30, self.TOP + 10, f"{duration:.1f}s")

        for clip_index, clip in enumerate(timeline.items, start=1):
            geometry = self.clip_geometry(clip.item_id)
            if geometry is None:
                continue
            x, y, width, height = geometry
            if clip.kind.value == "image":
                fill = QColor("#477da8")
            else:
                fill = QColor("#39866e")
            if clip.item_id == self.selected_item_id:
                painter.setPen(QPen(self.palette().highlight().color(), 3))
            else:
                painter.setPen(QPen(fill.darker(125), 1))
            painter.setBrush(fill)
            painter.drawRoundedRect(x, y, width, height, 4, 4)
            label = self._clip_display_label(clip, clip_index, width)
            if label:
                painter.setPen(QColor("#ffffff"))
                if label.startswith("#"):
                    label_width = painter.fontMetrics().horizontalAdvance(label)
                    painter.drawText(
                        x + max(2, (width - label_width) // 2), y + 28, label
                    )
                else:
                    label = painter.fontMetrics().elidedText(
                        label,
                        Qt.TextElideMode.ElideRight,
                        max(0, width - 10),
                    )
                    painter.drawText(x + 5, y + 28, label)

        if self._drag_mode is not None and self._drag_item_id is not None:
            geometry = self.clip_geometry(self._drag_item_id)
            if geometry is not None:
                x, y, width, height = geometry
                if self._drag_mode == "move":
                    x += round(self._drag_current_x - self._drag_start_x)
                else:
                    x, y, width, height = self._drag_preview_geometry(geometry)
                reorder_preview = self._drag_reorder_preview()
                preview_color = self.palette().highlight().color()
                if reorder_preview is not None and not reorder_preview[1]:
                    preview_color = QColor("#d94b4b")
                if width > 0:
                    painter.setPen(
                        QPen(preview_color, 2, Qt.PenStyle.DashLine)
                    )
                    painter.setBrush(Qt.BrushStyle.NoBrush)
                    painter.drawRoundedRect(x, y, width, height, 4, 4)
                if reorder_preview is not None:
                    _target_index, valid, marker_x = reorder_preview
                    marker_color = (
                        self.palette().highlight().color()
                        if valid
                        else QColor("#d94b4b")
                    )
                    painter.setPen(QPen(marker_color, 3))
                    painter.drawLine(
                        marker_x,
                        self.VISUAL_TOP - 3,
                        marker_x,
                        self.VISUAL_TOP + self.VISUAL_HEIGHT + 3,
                    )
                preview = self._drag_preview_values()
                if preview is not None:
                    label, value = preview
                    text = f"{label}: {value:.3f} s"
                    metrics = painter.fontMetrics()
                    label_width = metrics.horizontalAdvance(text) + 12
                    label_rect = painter.fontMetrics().boundingRect(text)
                    label_height = label_rect.height() + 8
                    label_x = min(
                        max(4, x),
                        max(4, self.width() - label_width - 4),
                    )
                    label_y = max(4, y - label_height - 4)
                    painter.fillRect(
                        label_x, label_y, label_width, label_height,
                        self.palette().highlight(),
                    )
                    painter.setPen(self.palette().highlightedText().color())
                    painter.drawText(
                        label_x + 6,
                        label_y + label_height - 4,
                        text,
                    )

        self._paint_text_overlays(painter, timeline)
        self._paint_playhead(painter)

        audio_track = timeline.audio_tracks[0] if timeline.audio_tracks else None
        audio_rect_x = self.LEFT_GUTTER
        audio_rect_width = self.width() - self.LEFT_GUTTER - self.RIGHT_GUTTER
        painter.setPen(QPen(muted, 1))
        painter.setBrush(self.palette().alternateBase())
        painter.drawRoundedRect(
            audio_rect_x,
            self.AUDIO_TOP,
            audio_rect_width,
            self.AUDIO_HEIGHT,
            4,
            4,
        )
        if audio_track is None:
            painter.setPen(muted)
            painter.drawText(
                audio_rect_x + 10,
                self.AUDIO_TOP + 31,
                "No soundtrack assigned",
            )
            return
        if self.waveform_data is None or not self.waveform_data.peaks:
            painter.setPen(muted)
            painter.drawText(
                audio_rect_x + 10,
                self.AUDIO_TOP + 31,
                Path(audio_track.source_path).name + " · waveform loading…",
            )
            return

        center_y = self.AUDIO_TOP + self.AUDIO_HEIGHT // 2
        left = max(audio_rect_x, self._time_x(audio_track.start_seconds))
        right = min(
            audio_rect_x + audio_rect_width,
            self._time_x(audio_track.end_seconds),
        )
        if right <= left:
            return
        color = self.palette().highlight().color()
        color.setAlpha(220)
        painter.setPen(QPen(color, 1))
        peaks = self.waveform_data.peaks
        for x in range(left, right + 1):
            fraction = (x - left) / max(1, right - left)
            source_time = audio_track.source_in_seconds + (
                fraction * audio_track.duration_seconds
            )
            index = min(
                len(peaks) - 1,
                max(0, int(source_time * self.waveform_data.samples_per_second)),
            )
            amplitude = peaks[index]
            half_height = max(1, round(amplitude * (self.AUDIO_HEIGHT / 2 - 5)))
            painter.drawLine(x, center_y - half_height, x, center_y + half_height)

    def _text_overlay_at(self, x: float, y: float):
        """Find the topmost timed overlay under a canvas point."""
        if self.timeline is None:
            return None
        lanes = self._text_overlay_lanes()
        for overlay in reversed(self.timeline.text_overlays):
            geometry = self.text_overlay_geometry(
                overlay.overlay_id, lane=lanes.get(overlay.overlay_id, 0)
            )
            if geometry is None:
                continue
            left, top, width, height = geometry
            if left <= x <= left + width and top <= y <= top + height:
                return overlay
        return None

    def text_overlay_geometry(self, overlay_id: str, lane: int | None = None):
        """Return the painted rectangle for a timed text overlay, if present."""
        if self.timeline is None:
            return None
        overlay = next(
            (
                item for item in self.timeline.text_overlays
                if item.overlay_id == overlay_id
            ),
            None,
        )
        if overlay is None:
            return None
        left = max(self.LEFT_GUTTER, self._time_x(overlay.start_seconds))
        right = min(
            self.width() - self.RIGHT_GUTTER,
            self._time_x(overlay.end_seconds),
        )
        if right <= left:
            return None
        if lane is None:
            lane = self._text_overlay_lanes().get(overlay_id, 0)
        top = self.TEXT_TOP + lane * (self.TEXT_HEIGHT + self.TEXT_LANE_GAP) + 3
        return left, top, max(3, right - left), self.TEXT_HEIGHT - 6

    def _paint_text_overlays(self, painter: QPainter, timeline: Timeline) -> None:
        """Draw timed text and lyric overlays as compact blocks on their own track."""
        track_left = self.LEFT_GUTTER
        track_right = self.width() - self.RIGHT_GUTTER
        painter.setPen(QPen(self.palette().mid().color(), 1))
        painter.setBrush(self.palette().alternateBase())
        lane_count = self._text_lane_count()
        track_height = lane_count * self.TEXT_HEIGHT + (
            lane_count - 1
        ) * self.TEXT_LANE_GAP
        painter.drawRoundedRect(
            track_left,
            self.TEXT_TOP,
            track_right - track_left,
            track_height,
            4,
            4,
        )
        for lane in range(lane_count):
            lane_top = self.TEXT_TOP + lane * (
                self.TEXT_HEIGHT + self.TEXT_LANE_GAP
            )
            if lane:
                painter.setPen(QPen(self.palette().mid().color(), 1))
                painter.drawLine(
                    track_left + 1,
                    lane_top - 1,
                    track_right - 1,
                    lane_top - 1,
                )
            painter.setPen(self.palette().mid().color())
            painter.drawText(62, lane_top + 19, self._text_lane_label(lane))
        lanes = self._text_overlay_lanes()
        for overlay in timeline.text_overlays:
            geometry = self.text_overlay_geometry(
                overlay.overlay_id, lane=lanes.get(overlay.overlay_id, 0)
            )
            if geometry is None:
                continue
            left, top, block_width, block_height = geometry
            fill = QColor("#8b6bb1")
            if overlay.overlay_id == self.selected_text_overlay_id:
                painter.setPen(QPen(self.palette().highlight().color(), 3))
            else:
                painter.setPen(QPen(fill.darker(130), 1))
            painter.setBrush(fill)
            painter.drawRoundedRect(
                left, top, block_width, block_height, 3, 3
            )
            label = painter.fontMetrics().elidedText(
                overlay.text.replace("\n", " "),
                Qt.TextElideMode.ElideRight,
                max(0, block_width - 8),
            )
            painter.setPen(QColor("#ffffff"))
            if block_width >= 18:
                painter.drawText(left + 4, top + block_height - 6, label)

    def _paint_playhead(self, painter: QPainter) -> None:
        x = self._time_x(self.playhead_seconds)
        painter.setPen(QPen(QColor("#e05252"), 2))
        painter.drawLine(x, self.TOP, x, self.AUDIO_TOP + self.AUDIO_HEIGHT)
        painter.setBrush(QColor("#e05252"))
        painter.drawEllipse(x - 4, self.TOP - 2, 8, 8)

    def _clip_at(self, x: float, y: float):
        if self.timeline is None:
            return None
        if not self.VISUAL_TOP <= y <= self.VISUAL_TOP + self.VISUAL_HEIGHT:
            return None
        for clip in self.timeline.items:
            geometry = self.clip_geometry(clip.item_id)
            if geometry is None:
                continue
            left, top, width, height = geometry
            if left <= x <= left + width and top <= y <= top + height:
                return clip, geometry
        return None

    def mousePressEvent(self, event) -> None:
        if event.button() != Qt.MouseButton.LeftButton or self.timeline is None:
            super().mousePressEvent(event)
            return
        x = event.position().x()
        y = event.position().y()
        overlay_hit = self._text_overlay_at(x, y)
        if overlay_hit is not None:
            self.text_overlay_selected.emit(overlay_hit.overlay_id)
            self.timeline_seek_requested.emit(self._x_to_time(x))
            event.accept()
            return
        hit = self._clip_at(x, y)
        if hit is None:
            if (
                self.LEFT_GUTTER <= x <= self.width() - self.RIGHT_GUTTER
                and self.TOP <= y <= self.TOP + self.RULER_HEIGHT
            ):
                self._drag_mode = "scrub"
                self._drag_current_x = x
                self.setCursor(Qt.CursorShape.SizeHorCursor)
                self.setToolTip("Drag along the time ruler to scrub the playhead.")
                self.timeline_seek_requested.emit(self._x_to_time(x))
                event.accept()
                return
            if (
                self.LEFT_GUTTER <= x <= self.width() - self.RIGHT_GUTTER
                and self.TOP <= y <= self.AUDIO_TOP + self.AUDIO_HEIGHT
            ):
                self.timeline_seek_requested.emit(self._x_to_time(x))
                event.accept()
                return
            super().mousePressEvent(event)
            return
        clip, (left, _top, width, _height) = hit
        self.clip_selected.emit(clip.item_id)
        if clip.locked:
            self._drag_mode = None
            self.setToolTip("This clip is locked. Unlock it before moving or resizing.")
            self.timeline_seek_requested.emit(self._x_to_time(x))
            event.accept()
            return
        edge_tolerance = min(9, max(4, width // 4))
        if x - left <= edge_tolerance:
            if not self._resize_is_allowed(clip.item_id, "resize-left"):
                self._drag_mode = None
                self.setCursor(Qt.CursorShape.ForbiddenCursor)
                self.setToolTip(
                    "Cannot resize this boundary: the preceding or affected clips are locked."
                )
                self.timeline_seek_requested.emit(self._x_to_time(x))
                event.accept()
                return
            self._drag_mode = "resize-left"
            self.setCursor(Qt.CursorShape.SizeHorCursor)
        elif left + width - x <= edge_tolerance:
            if not self._resize_is_allowed(clip.item_id, "resize-right"):
                self._drag_mode = None
                self.setCursor(Qt.CursorShape.ForbiddenCursor)
                self.setToolTip(
                    "Cannot resize this clip: it or a later affected clip is locked."
                )
                self.timeline_seek_requested.emit(self._x_to_time(x))
                event.accept()
                return
            self._drag_mode = "resize-right"
            self.setCursor(Qt.CursorShape.SizeHorCursor)
        else:
            self._drag_mode = "move"
            self.setCursor(Qt.CursorShape.ClosedHandCursor)
        self._drag_item_id = clip.item_id
        self._drag_start_x = x
        self._drag_current_x = x
        self._drag_original_start = clip.start_seconds
        self._drag_original_duration = clip.duration_seconds
        event.accept()

    def mouseMoveEvent(self, event) -> None:
        x = event.position().x()
        if self._drag_mode == "scrub":
            self._drag_current_x = x
            self.setToolTip(self._ruler_hover_tooltip(x))
            self.timeline_seek_requested.emit(self._x_to_time(x))
            event.accept()
            return
        if self._drag_mode is not None:
            self._drag_current_x = x
            self.drag_position_changed.emit(x)
            reorder_preview = self._drag_reorder_preview()
            if reorder_preview is not None and not reorder_preview[1]:
                self.setToolTip(
                    "Cannot move a clip across a locked boundary."
                )
            elif self._drag_mode == "move":
                self.setToolTip("Release to move the clip to the marked position.")
            self.update()
            event.accept()
            return
        y = event.position().y()
        if (
            self.timeline is not None
            and self.LEFT_GUTTER <= x <= self.width() - self.RIGHT_GUTTER
            and self.TOP <= y <= self.TOP + self.RULER_HEIGHT
        ):
            self.setToolTip(self._ruler_hover_tooltip(x))
            self.setCursor(Qt.CursorShape.SizeHorCursor)
            super().mouseMoveEvent(event)
            return
        overlay_hit = self._text_overlay_at(x, y)
        if overlay_hit is not None:
            self.setToolTip(self._text_overlay_tooltip(overlay_hit))
            self.setCursor(Qt.CursorShape.PointingHandCursor)
            super().mouseMoveEvent(event)
            return
        hit = self._clip_at(x, event.position().y())
        if hit is not None:
            clip, (left, _top, width, _height) = hit
            clip_index = next(
                index
                for index, item in enumerate(self.timeline.items, start=1)
                if item.item_id == clip.item_id
            )
            self.setToolTip(self._clip_tooltip(clip, clip_index))
            edge_tolerance = min(9, max(4, width // 4))
            if clip.locked:
                self.setCursor(Qt.CursorShape.ForbiddenCursor)
            elif x - left <= edge_tolerance:
                if self._resize_is_allowed(clip.item_id, "resize-left"):
                    self.setCursor(Qt.CursorShape.SizeHorCursor)
                else:
                    self.setCursor(Qt.CursorShape.ForbiddenCursor)
                    self.setToolTip(
                        self._clip_tooltip(clip, clip_index)
                        + "\nLeft-edge resize is unavailable because an affected clip is locked."
                    )
            elif left + width - x <= edge_tolerance:
                if self._resize_is_allowed(clip.item_id, "resize-right"):
                    self.setCursor(Qt.CursorShape.SizeHorCursor)
                else:
                    self.setCursor(Qt.CursorShape.ForbiddenCursor)
                    self.setToolTip(
                        self._clip_tooltip(clip, clip_index)
                        + "\nRight-edge resize is unavailable because an affected clip is locked."
                    )
            else:
                self.setCursor(Qt.CursorShape.OpenHandCursor)
        else:
            self.setToolTip(
                "Click a visual clip to select it in the timeline inspector"
            )
            self.setCursor(Qt.CursorShape.ArrowCursor)
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event) -> None:
        if event.button() == Qt.MouseButton.LeftButton and self._drag_mode == "scrub":
            release_x = event.position().x()
            moved_since_last_seek = abs(release_x - self._drag_current_x) > 0.5
            self._drag_mode = None
            self._drag_current_x = release_x
            self.setCursor(Qt.CursorShape.ArrowCursor)
            if moved_since_last_seek:
                self.timeline_seek_requested.emit(self._x_to_time(release_x))
            event.accept()
            return
        if (
            event.button() != Qt.MouseButton.LeftButton
            or self._drag_mode is None
            or self._drag_item_id is None
            or self.timeline is None
        ):
            super().mouseReleaseEvent(event)
            return
        mode = self._drag_mode
        item_id = self._drag_item_id
        release_x = event.position().x()
        self._drag_current_x = release_x
        reorder_preview = self._drag_reorder_preview() if mode == "move" else None
        delta_seconds = (release_x - self._drag_start_x) / self._scale
        self._drag_mode = None
        self._drag_item_id = None
        self.drag_finished.emit()
        self.setCursor(Qt.CursorShape.ArrowCursor)
        self.update()
        if mode == "move" and reorder_preview is not None and not reorder_preview[1]:
            self.setToolTip("Cannot move a clip across a locked boundary.")
            event.accept()
            return
        if abs(delta_seconds) < 0.01:
            self.timeline_seek_requested.emit(self._x_to_time(event.position().x()))
            event.accept()
            return
        if mode == "resize-left":
            self.clip_start_requested.emit(
                item_id, max(0.0, self._drag_original_start + delta_seconds)
            )
        elif mode == "resize-right":
            self.clip_duration_requested.emit(
                item_id, max(0.01, self._drag_original_duration + delta_seconds)
            )
        else:
            target_x = event.position().x()
            target_index = sum(
                1
                for clip in self.timeline.items
                if clip.item_id != item_id
                and self._time_x(clip.start_seconds + clip.duration_seconds / 2)
                < target_x
            )
            ordered_ids = [
                clip.item_id for clip in self.timeline.items if clip.item_id != item_id
            ]
            ordered_ids.insert(target_index, item_id)
            current_ids = [clip.item_id for clip in self.timeline.items]
            if ordered_ids != current_ids:
                self.clips_reorder_requested.emit(ordered_ids, item_id)
        event.accept()