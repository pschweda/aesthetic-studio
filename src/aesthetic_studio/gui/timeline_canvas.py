"""A compact, time-scaled graphical overview of visual and audio tracks."""

from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QColor, QFont, QPainter, QPen
from PySide6.QtWidgets import QSizePolicy, QWidget

from aesthetic_studio.gui.waveform import WaveformData
from aesthetic_studio.project.models import Timeline


class TimelineCanvas(QWidget):
    """Paint a shared time ruler, visual clips and soundtrack waveform."""

    clip_selected = Signal(str)

    LEFT_GUTTER = 92
    RIGHT_GUTTER = 24
    TOP = 12
    RULER_HEIGHT = 28
    VISUAL_TOP = 48
    VISUAL_HEIGHT = 46
    AUDIO_TOP = 112
    AUDIO_HEIGHT = 54
    BOTTOM = 12
    MINIMUM_WIDTH = 900
    PIXELS_PER_SECOND = 80

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.timeline: Timeline | None = None
        self.waveform_data: WaveformData | None = None
        self.selected_item_id: str | None = None
        self._timeline_duration = 1.0
        self._scale = 1.0
        self.setMinimumHeight(180)
        self.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
        self.setToolTip("Click a visual clip to select it in the timeline inspector")

    def set_timeline(self, timeline: Timeline | None) -> None:
        self.timeline = timeline
        self._update_geometry()
        self.update()

    def set_waveform_data(self, data: WaveformData | None) -> None:
        self.waveform_data = data
        self.update()

    def set_selected_item(self, item_id: str | None) -> None:
        self.selected_item_id = item_id
        self.update()

    def _update_geometry(self) -> None:
        timeline = self.timeline
        if timeline is None:
            self._timeline_duration = 1.0
            self._scale = 1.0
            self.setFixedSize(self.MINIMUM_WIDTH, 180)
            return
        audio_end = max(
            (track.end_seconds for track in timeline.audio_tracks),
            default=0.0,
        )
        self._timeline_duration = max(timeline.duration_seconds, audio_end, 0.1)
        desired_width = max(
            self.MINIMUM_WIDTH,
            self.LEFT_GUTTER
            + self._timeline_duration * self.PIXELS_PER_SECOND
            + self.RIGHT_GUTTER,
        )
        self._scale = (
            desired_width - self.LEFT_GUTTER - self.RIGHT_GUTTER
        ) / self._timeline_duration
        self.setFixedSize(desired_width, 180)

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
        interval = 1 if duration <= 20 else 5 if duration <= 100 else 10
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

        for clip in timeline.items:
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
            label = painter.fontMetrics().elidedText(
                Path(clip.source_path).name,
                Qt.TextElideMode.ElideRight,
                max(0, width - 10),
            )
            painter.setPen(QColor("#ffffff"))
            painter.drawText(x + 5, y + 28, label)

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

    def mousePressEvent(self, event) -> None:
        if event.button() != Qt.MouseButton.LeftButton or self.timeline is None:
            super().mousePressEvent(event)
            return
        x = event.position().x()
        y = event.position().y()
        if self.VISUAL_TOP <= y <= self.VISUAL_TOP + self.VISUAL_HEIGHT:
            for clip in self.timeline.items:
                geometry = self.clip_geometry(clip.item_id)
                if geometry is None:
                    continue
                left, top, width, height = geometry
                if left <= x <= left + width and top <= y <= top + height:
                    self.clip_selected.emit(clip.item_id)
                    return
        super().mousePressEvent(event)
