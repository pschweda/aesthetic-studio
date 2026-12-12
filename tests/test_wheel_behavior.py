"""Tests for focus-only mouse-wheel behavior on value controls."""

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

from PySide6.QtCore import QPoint, QPointF, Qt  # noqa: E402
from PySide6.QtGui import QWheelEvent  # noqa: E402

from aesthetic_studio.gui.wheel_behavior import FocusOnlyWheelFilter  # noqa: E402


@pytest.fixture
def application():
    return QApplication.instance() or QApplication([])


def _wheel_event() -> QWheelEvent:
    return QWheelEvent(
        QPointF(5, 5),
        QPointF(5, 5),
        QPoint(0, 0),
        QPoint(0, 120),
        Qt.MouseButton.NoButton,
        Qt.KeyboardModifier.NoModifier,
        Qt.ScrollPhase.NoScrollPhase,
        False,
    )


def test_unfocused_spinbox_ignores_mouse_wheel_but_focused_spinbox_accepts_it(
    application,
) -> None:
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
    assert event_filter.eventFilter(spin, _wheel_event())
    assert spin.value() == 50

    spin.setFocus()
    application.processEvents()
    assert spin.hasFocus()
    assert not event_filter.eventFilter(spin, _wheel_event())
    parent.close()


def test_unfocused_preview_slider_does_not_seek_on_mouse_wheel(application) -> None:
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
    assert event_filter.eventFilter(slider, _wheel_event())
    assert slider.value() == 50
    parent.close()
