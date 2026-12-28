"""Route wheel navigation by pointer location, never by keyboard focus."""

from __future__ import annotations

from PySide6.QtCore import QEvent, QObject, QPointF, Qt
from PySide6.QtGui import QWheelEvent
from PySide6.QtWidgets import (
    QAbstractScrollArea,
    QApplication,
    QScrollArea,
    QScrollBar,
    QWidget,
)


def _ancestors(widget: QWidget):
    """Walk only within the hovered window (never into a dialog's parent)."""
    while widget is not None:
        yield widget
        if widget.isWindow():
            break
        widget = widget.parentWidget()


def _has_range(bar: QScrollBar) -> bool:
    return bar.isEnabled() and bar.maximum() > bar.minimum()


def _scrollbar(area: QAbstractScrollArea, horizontal: bool) -> QScrollBar | None:
    if horizontal:
        bar = area.horizontalScrollBar()
        policy = area.horizontalScrollBarPolicy()
    else:
        bar = area.verticalScrollBar()
        policy = area.verticalScrollBarPolicy()
    if policy == Qt.ScrollBarPolicy.ScrollBarAlwaysOff or not _has_range(bar):
        return None
    return bar


def _primary_area(window: QWidget) -> QAbstractScrollArea | None:
    """The active page's main scroller, or a dialog's outer scroll area."""
    provider = getattr(window, "primary_scroll_area", None)
    if callable(provider):
        return provider()
    # Dialogs such as the hook editor have a single outer scroll area. Do not
    # guess between several unrelated lists, and never reach behind a dialog.
    areas = [
        area for area in window.findChildren(
            QScrollArea, options=Qt.FindChildOption.FindDirectChildrenOnly
        )
        if area.isVisible()
    ]
    return areas[0] if len(areas) == 1 else None


class FocusOnlyWheelFilter(QObject):
    """Keep the legacy filter name; route all wheel input to the hovered area."""

    def eventFilter(self, watched: QObject, event: QEvent) -> bool:
        if event.type() != QEvent.Type.Wheel or not isinstance(watched, QWidget):
            return super().eventFilter(watched, event)

        # Qt can deliver an ignored wheel event to a previously focused input.
        # Resolve the real mouse position instead of trusting the receiver.
        wheel = event
        position = wheel.globalPosition().toPoint()
        hovered = QApplication.widgetAt(position)
        if hovered is None:
            event.accept()
            return True

        # Menus and combo popups must keep their native option-list behavior.
        # A wheel outside an open popup must not change the focused selection.
        popup = QApplication.activePopupWidget()
        if popup is not None:
            if hovered.window() is popup:
                return False
            event.accept()
            return True

        window = hovered.window()
        modal = QApplication.activeModalWidget()
        if modal is not None and window is not modal.window():
            event.accept()
            return True

        # Preserve the graphical timeline's intentional Ctrl/Shift shortcuts,
        # only when the pointer really is on the canvas.
        modifiers = wheel.modifiers()
        if modifiers & (
            Qt.KeyboardModifier.ControlModifier | Qt.KeyboardModifier.ShiftModifier
        ):
            from aesthetic_studio.gui.timeline_canvas import TimelineCanvas

            if isinstance(hovered, TimelineCanvas) and (
                wheel.angleDelta().y() or wheel.pixelDelta().y()
            ):
                if watched is hovered:
                    return False
                routed = QWheelEvent(
                    QPointF(hovered.mapFromGlobal(position)), wheel.globalPosition(),
                    wheel.pixelDelta(), wheel.angleDelta(), wheel.buttons(), modifiers,
                    wheel.phase(), wheel.inverted(),
                )
                hovered.wheelEvent(routed)
                event.accept()
                return True

        horizontal = bool(modifiers & Qt.KeyboardModifier.ShiftModifier) or (
            wheel.pixelDelta().x() != 0 or wheel.angleDelta().x() != 0
        )
        bar = None
        areas = [
            widget for widget in _ancestors(hovered)
            if isinstance(widget, QAbstractScrollArea)
        ]

        # A wheel on a scrollbar should move that scrollbar's own axis.
        if isinstance(hovered, QScrollBar) and _has_range(hovered):
            bar = hovered
        else:
            for area in areas:
                bar = _scrollbar(area, horizontal)
                if bar is not None:
                    break

        if bar is None:
            primary = _primary_area(window)
            if primary is not None and primary.isVisible() and primary.window() is window:
                bar = _scrollbar(primary, horizontal)
                # A horizontally scrollable timeline is still navigable with
                # an ordinary wheel if it has no vertical overflow.
                if bar is None and not horizontal:
                    bar = _scrollbar(primary, True)
            if bar is None and not horizontal:
                # A horizontal-only area can be used if nothing vertical can scroll.
                for area in areas:
                    bar = _scrollbar(area, True)
                    if bar is not None:
                        break

        if bar is not None:
            pixel = wheel.pixelDelta()
            angle = wheel.angleDelta()
            if bar.orientation() == Qt.Orientation.Horizontal:
                distance = pixel.x() or pixel.y()
                delta = angle.x() or angle.y()
            else:
                distance = pixel.y()
                delta = angle.y()
            amount = distance or round(
                delta / 120 * bar.singleStep() * QApplication.wheelScrollLines()
            )
            bar.setValue(bar.value() - amount)

        # Stop wheel-driven value edits and prevent ignored events from
        # propagating to a focused list or scrolling a second area at its edge.
        event.accept()
        return True
