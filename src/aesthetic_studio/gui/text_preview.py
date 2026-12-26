"""Lightweight, editable text-overlay preview for the desktop editor."""

from __future__ import annotations

import math

from PySide6.QtCore import QRectF, Qt
from PySide6.QtGui import (
    QColor,
    QFont,
    QFontMetricsF,
    QPainter,
    QPainterPath,
    QPainterPathStroker,
    QPixmap,
)
from PySide6.QtWidgets import QWidget

from aesthetic_studio.project.models import TextOverlay
from aesthetic_studio.text.hook_layout import hook_text_layout, is_hook_overlay


def visible_text_at_time(overlay: TextOverlay, timestamp_seconds: float) -> str:
    """Return the portion of a typewriter overlay visible at a given timestamp."""
    if overlay.animation_in != "typewriter" or not overlay.text:
        return overlay.text
    elapsed = timestamp_seconds - overlay.start_seconds
    if elapsed < 0:
        return ""
    if elapsed >= overlay.animation_in_seconds:
        return overlay.text
    visible_count = max(
        1,
        min(
            len(overlay.text),
            math.ceil(len(overlay.text) * elapsed / overlay.animation_in_seconds),
        ),
    )
    return overlay.text[:visible_count]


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
        timestamp_seconds: float = 0.0,
    ) -> None:
        """Replace the preview frame and its current draft overlay."""
        self._width = width
        self._height = height
        self._pixmap = pixmap if pixmap is not None else QPixmap()
        self._source_path = source_path
        self._source_label = source_label
        self._overlay = overlay
        self._timestamp_seconds = timestamp_seconds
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

        if self._overlay is not None and self._overlay.background_enabled:
            background_color = QColor(self._overlay.background_color)
            if background_color.isValid():
                background_color.setAlphaF(self._overlay.background_opacity)
                painter.fillRect(frame, background_color)

        if self._overlay is not None:
            painter.save()
            painter.setClipRect(frame)
            painter.translate(frame.topLeft())
            painter.scale(frame.width() / self._width, frame.height() / self._height)
            overlay = self._overlay
            timestamp = self._timestamp_seconds
            animation_alpha = 1.0
            if overlay.fade_in_seconds:
                animation_alpha = min(
                    animation_alpha,
                    max(
                        0.0,
                        (timestamp - overlay.start_seconds) / overlay.fade_in_seconds,
                    ),
                )
            if overlay.fade_out_seconds:
                animation_alpha = min(
                    animation_alpha,
                    max(
                        0.0,
                        (overlay.end_seconds - timestamp) / overlay.fade_out_seconds,
                    ),
                )
            painter.setOpacity(animation_alpha)
            color = QColor(overlay.color)
            if not color.isValid():
                color = QColor("#FFFFFF")
            color.setAlphaF(overlay.opacity)
            scale = 1.0
            elapsed = timestamp - overlay.start_seconds
            remaining = overlay.end_seconds - timestamp
            if (
                overlay.animation_in in {"scale", "pop", "slam", "bounce", "focus"}
                and elapsed < overlay.animation_in_seconds
            ):
                progress = max(0.0, min(1.0, elapsed / overlay.animation_in_seconds))
                strength = overlay.animation_strength
                if overlay.animation_in == "pop":
                    scale = min(1.0, 0.55 + 0.45 * progress * strength)
                elif overlay.animation_in == "slam":
                    scale = min(
                        1.0,
                        0.25 + 0.75 * (1.0 - (1.0 - progress) ** 3) * strength,
                    )
                elif overlay.animation_in == "bounce":
                    scale = (
                        1.0
                        + 0.22 * strength * math.sin(progress * math.pi * 3) * (1.0 - progress)
                    )
                elif overlay.animation_in == "focus":
                    scale = 1.0 + 0.35 * strength * (1.0 - progress)
                else:
                    scale = 0.65 + 0.35 * progress
            if (
                overlay.animation_out in {"scale", "pop", "slam", "bounce", "focus"}
                and remaining < overlay.animation_out_seconds
            ):
                progress = max(
                    0.0,
                    min(1.0, 1.0 - remaining / overlay.animation_out_seconds),
                )
                if overlay.animation_out == "pop":
                    scale *= max(0.1, 1.0 - 0.45 * progress * overlay.animation_strength)
                elif overlay.animation_out == "slam":
                    scale *= max(0.1, 1.0 - 0.65 * progress * overlay.animation_strength)
                elif overlay.animation_out == "bounce":
                    scale *= (
                        1.0
                        + 0.18 * overlay.animation_strength * math.sin(progress * math.pi * 2)
                    )
                elif overlay.animation_out == "focus":
                    scale *= 1.0 + 0.25 * overlay.animation_strength * progress
                else:
                    scale *= 1.0 - 0.35 * progress
            font = QFont(overlay.font_family or "")
            display_text = visible_text_at_time(overlay, timestamp)
            if is_hook_overlay(overlay):
                base_font_size, display_text = hook_text_layout(
                    overlay, self._width, self._height, text=display_text,
                )
            else:
                base_font_size = overlay.resolved_font_size(self._width, self._height)
            font.setPixelSize(max(1, round(base_font_size * scale)))
            painter.setFont(font)
            metrics = QFontMetricsF(font)
            if (
                not is_hook_overlay(overlay)
                and overlay.alignment == "justify"
                and display_text.strip()
            ):
                try:
                    from aesthetic_studio.rendering.fonts import resolve_font_file
                    from aesthetic_studio.text.lyric_overlays import _fit_lyric_text

                    display_text = _fit_lyric_text(
                        display_text,
                        frame_width=self._width,
                        font_size=base_font_size,
                        margin_left=overlay.margin_left,
                        margin_right=overlay.margin_right,
                        alignment="justify",
                        font_file=resolve_font_file(overlay.font_family),
                    )
                except (OSError, ValueError):
                    pass
            lines = display_text.split("\n")
            text_width = max(
                (metrics.horizontalAdvance(line) for line in lines), default=0.0
            )
            text_height = metrics.lineSpacing() * len(lines)
            content_left = overlay.margin_left * self._width
            content_top = overlay.margin_top * self._height
            content_width = self._width * (1 - overlay.margin_left - overlay.margin_right)
            content_height = self._height * (1 - overlay.margin_top - overlay.margin_bottom)
            box_left = content_left + (overlay.x - 0.5) * content_width
            box_top = (
                content_top + (overlay.y - 0.5) * content_height
                if overlay.vertical_alignment == "offset"
                else content_top
            )
            if overlay.vertical_alignment == "top":
                text_y = box_top
            elif overlay.vertical_alignment == "bottom":
                text_y = box_top + content_height - text_height
            else:
                text_y = box_top + (content_height - text_height) / 2
            line_positions = []
            for line in lines:
                line_width = metrics.horizontalAdvance(line)
                if overlay.alignment == "center":
                    line_x = box_left + (content_width - line_width) / 2
                elif overlay.alignment == "right":
                    line_x = box_left + content_width - line_width
                else:
                    line_x = box_left
                line_positions.append(line_x)
            text_x = box_left + (
                (content_width - text_width) / 2 if overlay.alignment == "center"
                else content_width - text_width if overlay.alignment == "right"
                else 0
            )
            base_text_x = text_x
            if overlay.animation_in in {"drift-up", "drift-down"}:
                progress = max(0.0, min(1.0, elapsed / max(overlay.animation_in_seconds, 0.001)))
                direction = -1 if overlay.animation_in == "drift-up" else 1
                text_y += (
                    direction * overlay.animation_distance * overlay.animation_strength
                    * (1.0 - progress)
                )
            if (
                overlay.animation_out in {"drift-up", "drift-down"}
                and remaining < overlay.animation_out_seconds
            ):
                progress = max(
                    0.0,
                    min(1.0, 1.0 - remaining / max(overlay.animation_out_seconds, 0.001)),
                )
                direction = -1 if overlay.animation_out == "drift-up" else 1
                text_y += (
                    direction * overlay.animation_distance * overlay.animation_strength
                    * progress
                )
            if (
                overlay.animation_in.startswith("slide-")
                and elapsed < overlay.animation_in_seconds
            ):
                progress = max(0.0, min(1.0, elapsed / overlay.animation_in_seconds))
                offset = overlay.animation_distance * (1.0 - progress)
                direction = overlay.animation_in.removeprefix("slide-")
                if direction == "left":
                    text_x += offset
                elif direction == "right":
                    text_x -= offset
                elif direction == "up":
                    text_y += offset
                elif direction == "down":
                    text_y -= offset
            if (
                overlay.animation_out.startswith("slide-")
                and remaining < overlay.animation_out_seconds
            ):
                progress = max(
                    0.0,
                    min(1.0, 1.0 - remaining / overlay.animation_out_seconds),
                )
                offset = overlay.animation_distance * progress
                direction = overlay.animation_out.removeprefix("slide-")
                if direction == "left":
                    text_x -= offset
                elif direction == "right":
                    text_x += offset
                elif direction == "up":
                    text_y -= offset
                elif direction == "down":
                    text_y += offset
            line_positions = [position + text_x - base_text_x for position in line_positions]
            text_rect = QRectF(text_x, text_y, max(text_width, 1.0), text_height)

            if overlay.box_enabled:
                box_color = QColor(overlay.box_color)
                if box_color.isValid():
                    box_color.setAlphaF(overlay.box_opacity)
                    padding = overlay.box_padding
                    painter.fillRect(
                        text_rect.adjusted(-padding, -padding, padding, padding),
                        box_color,
                    )

            text_path = QPainterPath()
            for line_index, line in enumerate(lines):
                text_path.addText(
                    line_positions[line_index],
                    text_y + metrics.ascent() + line_index * metrics.lineSpacing(),
                    font,
                    line,
                )

            if overlay.shadow_x or overlay.shadow_y:
                shadow = QPainterPath(text_path)
                shadow.translate(overlay.shadow_x, overlay.shadow_y)
                shadow_color = QColor(overlay.shadow_color)
                if shadow_color.isValid():
                    shadow_color.setAlphaF(overlay.opacity)
                    painter.fillPath(shadow, shadow_color)

            if overlay.outline_width:
                outline_color = QColor(overlay.outline_color)
                if outline_color.isValid():
                    outline_color.setAlphaF(overlay.opacity)
                    stroker = QPainterPathStroker()
                    stroker.setWidth(overlay.outline_width * 2)
                    painter.fillPath(stroker.createStroke(text_path), outline_color)

            painter.fillPath(text_path, color)
            painter.restore()

        painter.setPen(QColor("#e4e7eb"))
        painter.drawText(
            QRectF(12, 4, self.width() - 24, 20),
            Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
            self._source_label,
        )
