"""Tests for protected value controls and scroll-area wheel propagation."""

from __future__ import annotations

import os

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
qt_widgets = pytest.importorskip("PySide6.QtWidgets")
QApplication = qt_widgets.QApplication
QSpinBox = qt_widgets.QSpinBox
QSlider = qt_widgets.QSlider
QWidget = qt_widgets.QWidget
QLineEdit = qt_widgets.QLineEdit
QScrollArea = qt_widgets.QScrollArea

from PySide6.QtCore import QPoint, QPointF, Qt  # noqa: E402
from PySide6.QtGui import QWheelEvent  # noqa: E402

from aesthetic_studio.gui.wheel_behavior import FocusOnlyWheelFilter  # noqa: E402


@pytest.fixture
def application():
    return QApplication.instance() or QApplication([])


def _wheel_event(target: QWidget) -> QWheelEvent:
    local = QPointF(target.width() / 2, target.height() / 2)
    global_position = QPointF(target.mapToGlobal(local.toPoint()))
    return QWheelEvent(
        local,
        global_position,
        QPoint(0, 0),
        QPoint(0, 120),
        Qt.MouseButton.NoButton,
        Qt.KeyboardModifier.NoModifier,
        Qt.ScrollPhase.NoScrollPhase,
        False,
    )


def test_spinbox_ignores_mouse_wheel_even_when_focused(application) -> None:
    parent = QWidget()
    spin = QSpinBox(parent)
    spin.setRange(0, 100)
    spin.setValue(50)
    other = QLineEdit(parent)
    parent.show()
    other.setFocus()
    application.processEvents()
    event_filter = FocusOnlyWheelFilter(application)

    assert not spin.hasFocus()
    assert event_filter.eventFilter(spin, _wheel_event(spin))
    assert spin.value() == 50

    spin.setFocus()
    application.processEvents()
    assert spin.hasFocus()
    assert event_filter.eventFilter(spin, _wheel_event(spin))
    assert spin.value() == 50
    parent.close()


def test_preview_slider_does_not_seek_on_mouse_wheel(application) -> None:
    parent = QWidget()
    slider = QSlider(Qt.Orientation.Horizontal, parent)
    slider.setRange(0, 100)
    slider.setValue(50)
    other = QLineEdit(parent)
    parent.show()
    other.setFocus()
    application.processEvents()
    event_filter = FocusOnlyWheelFilter(application)

    assert not slider.hasFocus()
    assert event_filter.eventFilter(slider, _wheel_event(slider))
    assert slider.value() == 50
    parent.close()


def test_wheel_over_spinbox_scrolls_parent_without_changing_value(application) -> None:
    area = QScrollArea()
    content = QWidget()
    content.setMinimumSize(260, 600)
    spin = QSpinBox(content)
    spin.move(20, 320)
    spin.setRange(0, 100)
    spin.setValue(50)
    area.setWidget(content)
    area.resize(220, 140)
    area.show()
    application.processEvents()
    area.verticalScrollBar().setValue(200)
    application.processEvents()

    event_filter = FocusOnlyWheelFilter(application)
    before_scroll = area.verticalScrollBar().value()
    event_filter.eventFilter(spin, _wheel_event(spin))
    application.processEvents()

    assert spin.value() == 50
    assert area.verticalScrollBar().value() < before_scroll
    area.close()
