"""Lightweight, editable text-overlay preview for the desktop editor."""

from __future__ import annotations

from PySide6.QtCore import QRectF, Qt
from PySide6.QtGui import QColor, QFont, QFontMetricsF, QPainter, QPainterPath, QPainterPathStroker, QPixmap
from PySide6.QtWidgets import QWidget

from aesthetic_studio.project.models import TextOverlay


class TextOverlayPreview(QWidget):
    """Paint a representative timeline frame with a draft text overlay."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setMinimumHeight(220)
        self.setMinimumWidth(280)
        self.setObjectName("textOverlayPreview")
        self.setAutoFillBackground(False)
        self._width = 1920
        self._height = 1080
        self._pixmap = QPixmap()
        self._source_path: str | None = None
        self._source_label = "Select a time to preview the visual sequence"
        self._overlay: TextOverlay | None = None

    @property
    def source_path(self) -> str | None:
        """Return the path represented by the current preview frame."""
        return self._source_path

    def set_scene(
        self,
        *,
        width: int,
        height: int,
        pixmap: QPixmap | None,
        source_path: str | None,
        source_label: str,
        overlay: TextOverlay | None,
    ) -> None:
        """Replace the preview frame and its current draft overlay."""
        self._width = width
        self._height = height
        self._pixmap = pixmap if pixmap is not None else QPixmap()
        self._source_path = source_path
        self._source_label = source_label
        self._overlay = overlay
        self.update()

    def paintEvent(self, event) -> None:
        del event
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        painter.setRenderHint(QPainter.RenderHint.TextAntialiasing)
        painter.fillRect(self.rect(), QColor("#202329"))

        bounds = QRectF(self.rect()).adjusted(8, 8, -8, -8)
        aspect = self._width / self._height
        if bounds.width() / bounds.height() > aspect:
            frame_height = bounds.height()
            frame_width = frame_height * aspect
        else:
            frame_width = bounds.width()
            frame_height = frame_width / aspect
        frame = QRectF(
            bounds.center().x() - frame_width / 2,
            bounds.center().y() - frame_height / 2,
            frame_width,
            frame_height,
        )
        painter.fillRect(frame, QColor("#343a40"))

        if not self._pixmap.isNull():
            scaled = self._pixmap.scaled(
                frame.size().toSize(),
                Qt.AspectRatioMode.KeepAspectRatioByExpanding,
                Qt.TransformationMode.SmoothTransformation,
            )
            source = QRectF(
                (scaled.width() - frame.width()) / 2,
                (scaled.height() - frame.height()) / 2,
                frame.width(),
                frame.height(),
            )
            painter.drawPixmap(frame, scaled, source)
        else:
            painter.setPen(QColor("#c5cbd3"))
            painter.drawText(
                frame,
                Qt.AlignmentFlag.AlignCenter | Qt.TextFlag.TextWordWrap,
                self._source_label,
            )

        if self._overlay is not None:
            painter.save()
            painter.setClipRect(frame)
            painter.translate(frame.topLeft())
            painter.scale(frame.width() / self._width, frame.height() / self._height)
            overlay = self._overlay
            color = QColor(overlay.color)
            if not color.isValid():
                color = QColor("#FFFFFF")
            color.setAlphaF(overlay.opacity)
            font = QFont(overlay.font_family or "")
            font.setPixelSize(overlay.font_size)
            painter.setFont(font)
            painter.setPen(color)
            metrics = QFontMetricsF(font)
            lines = overlay.text.splitlines() or [""]
            text_width = max(
                (metrics.horizontalAdvance(line) for line in lines), default=0.0
            )
            text_height = metrics.lineSpacing() * len(lines)
            anchor_x = overlay.x * self._width
            if overlay.alignment == "center":
                text_x = anchor_x - text_width / 2
            elif overlay.alignment == "right":
                text_x = anchor_x - text_width
            else:
                text_x = anchor_x
            text_y = overlay.y * self._height
            painter.drawText(
                QRectF(text_x, text_y, max(text_width, 1.0), text_height),
                Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignTop,
                overlay.text,
            )
            painter.restore()

        painter.setPen(QColor("#e4e7eb"))
        painter.drawText(
            QRectF(12, 4, self.width() - 24, 20),
            Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
            self._source_label,
        )
