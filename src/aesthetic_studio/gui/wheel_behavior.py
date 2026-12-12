"""Prevent accidental wheel changes while preserving scroll navigation."""

from __future__ import annotations

from PySide6.QtCore import QEvent, QObject, QPointF
from PySide6.QtGui import QWheelEvent
from PySide6.QtWidgets import (
    QApplication,
    QAbstractScrollArea,
    QAbstractSlider,
    QAbstractSpinBox,
    QComboBox,
)


class FocusOnlyWheelFilter(QObject):
    """Keep wheel input off value controls and forward it to their scroll area."""

    def eventFilter(self, watched: QObject, event: QEvent) -> bool:
        if (
            event.type() != QEvent.Type.Wheel
            or not isinstance(watched, (QAbstractSpinBox, QComboBox, QAbstractSlider))
        ):
            return super().eventFilter(watched, event)

        # When a combo's popup is open, the wheel should scroll its option list.
        if isinstance(watched, QComboBox) and watched.view().isVisible():
            return False

        parent = watched.parentWidget()
        while parent is not None and not isinstance(parent, QAbstractScrollArea):
            parent = parent.parentWidget()

        if isinstance(parent, QAbstractScrollArea):
            wheel = event
            global_position = wheel.globalPosition()
            local_position = QPointF(parent.mapFromGlobal(global_position.toPoint()))
            forwarded = QWheelEvent(
                local_position,
                global_position,
                wheel.pixelDelta(),
                wheel.angleDelta(),
                wheel.buttons(),
                wheel.modifiers(),
                wheel.phase(),
                wheel.inverted(),
                wheel.source(),
            )
            QApplication.sendEvent(parent, forwarded)

        # Consume the original event so the control itself never changes value.
        return True
