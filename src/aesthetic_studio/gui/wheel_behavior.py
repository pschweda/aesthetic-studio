"""Prevent accidental wheel changes on value controls during navigation."""

from __future__ import annotations

from PySide6.QtCore import QEvent, QObject
from PySide6.QtWidgets import QAbstractSlider, QAbstractSpinBox, QComboBox


class FocusOnlyWheelFilter(QObject):
    """Block wheel-driven value changes; scrolling should remain navigation only."""

    def eventFilter(self, watched: QObject, event: QEvent) -> bool:
        if (
            event.type() == QEvent.Type.Wheel
            and isinstance(watched, (QAbstractSpinBox, QComboBox, QAbstractSlider))
        ):
            event.ignore()
            return True
        return super().eventFilter(watched, event)
