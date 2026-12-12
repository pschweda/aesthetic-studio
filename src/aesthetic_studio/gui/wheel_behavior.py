"""Prevent accidental wheel changes while preserving scroll navigation."""

from __future__ import annotations

from PySide6.QtCore import QEvent, QObject, Qt
from PySide6.QtWidgets import (
    QAbstractScrollArea,
    QAbstractSlider,
    QAbstractSpinBox,
    QComboBox,
)


class FocusOnlyWheelFilter(QObject):
    """Keep wheel input off value controls and scroll their containing panel."""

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
            horizontal = bool(
                wheel.modifiers() & Qt.KeyboardModifier.ShiftModifier
            ) or wheel.angleDelta().x() != 0
            horizontal_bar = parent.horizontalScrollBar()
            vertical_bar = parent.verticalScrollBar()
            scroll_bar = (
                horizontal_bar
                if horizontal and horizontal_bar.maximum() > 0
                else vertical_bar
            )
            if scroll_bar.maximum() == 0 and horizontal_bar.maximum() > 0:
                scroll_bar = horizontal_bar

            pixel_delta = wheel.pixelDelta()
            if scroll_bar is horizontal_bar:
                distance = pixel_delta.x()
                angle = wheel.angleDelta().x() or wheel.angleDelta().y()
            else:
                distance = pixel_delta.y()
                angle = wheel.angleDelta().y()
            scroll_amount = (
                distance
                if distance
                else round(angle / 120 * scroll_bar.singleStep() * 3)
            )
            scroll_bar.setValue(scroll_bar.value() - scroll_amount)

        # Consume the original event so the control itself never changes value.
        return True
