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


def _wheel_event(target: QWidget, *, hovered=None, horizontal=False) -> QWheelEvent:
    hovered = hovered or target
    hover_center = QPoint(hovered.width() // 2, hovered.height() // 2)
    global_position = QPointF(hovered.mapToGlobal(hover_center))
    local = QPointF(target.mapFromGlobal(global_position.toPoint()))
    return QWheelEvent(
        local,
        global_position,
        QPoint(0, 0),
        QPoint(120, 0) if horizontal else QPoint(0, 120),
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
    # Keep the entire spin box inside the viewport after scrolling to 200.
    spin.move(20, 280)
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


def _nested_window(application):
    window = QWidget()
    layout = qt_widgets.QVBoxLayout(window)
    header = qt_widgets.QLabel("Workspace header", window)
    layout.addWidget(header)
    outer = QScrollArea(window)
    content = QWidget()
    content.setMinimumSize(250, 800)
    nested = QScrollArea(content)
    nested.setGeometry(10, 300, 180, 90)
    nested_content = QWidget()
    nested_content.setMinimumSize(140, 500)
    nested.setWidget(nested_content)
    spin = QSpinBox(content)
    spin.move(10, 420)
    spin.setRange(0, 100)
    spin.setValue(50)
    outer.setWidget(content)
    layout.addWidget(outer)
    window.resize(320, 260)
    window.show()
    application.processEvents()
    outer.verticalScrollBar().setValue(250)
    nested.verticalScrollBar().setValue(100)
    application.processEvents()
    return window, header, outer, nested, spin


def test_wheel_over_workspace_header_scrolls_primary_area(application, monkeypatch):
    window, header, outer, nested, spin = _nested_window(application)
    monkeypatch.setattr(QApplication, "widgetAt", lambda _position: header)
    wheel_filter = FocusOnlyWheelFilter(application)
    outer_before = outer.verticalScrollBar().value()
    inner_before = nested.verticalScrollBar().value()
    # Simulate Qt forwarding the event to a previously focused inner control.
    assert wheel_filter.eventFilter(
        nested.viewport(), _wheel_event(nested.viewport(), hovered=header)
    )
    assert outer.verticalScrollBar().value() < outer_before
    assert nested.verticalScrollBar().value() == inner_before
    assert spin.value() == 50
    window.close()


def test_hovered_nested_area_wins_regardless_of_focused_control(application, monkeypatch):
    window, header, outer, nested, spin = _nested_window(application)
    monkeypatch.setattr(QApplication, "widgetAt", lambda _position: nested.viewport())
    spin.setFocus()
    wheel_filter = FocusOnlyWheelFilter(application)
    outer_before = outer.verticalScrollBar().value()
    inner_before = nested.verticalScrollBar().value()

    assert wheel_filter.eventFilter(spin, _wheel_event(spin, hovered=nested.viewport()))
    assert nested.verticalScrollBar().value() < inner_before
    assert outer.verticalScrollBar().value() == outer_before
    assert spin.value() == 50

    # A nested scroll area with overflow keeps ownership even at its boundary.
    nested.verticalScrollBar().setValue(0)
    assert wheel_filter.eventFilter(spin, _wheel_event(spin, hovered=nested.viewport()))
    assert outer.verticalScrollBar().value() == outer_before

    # If the nested view cannot scroll at all, route to the surrounding page.
    nested.widget().setMinimumSize(100, 30)
    nested.widget().resize(100, 30)
    application.processEvents()
    assert nested.verticalScrollBar().maximum() == 0
    assert wheel_filter.eventFilter(spin, _wheel_event(spin, hovered=nested.viewport()))
    assert outer.verticalScrollBar().value() < outer_before
    window.close()


def test_pointer_outside_window_does_not_scroll_previously_focused_view(application, monkeypatch):
    window, header, outer, nested, spin = _nested_window(application)
    monkeypatch.setattr(QApplication, "widgetAt", lambda _position: None)
    wheel_filter = FocusOnlyWheelFilter(application)
    before = outer.verticalScrollBar().value()
    assert wheel_filter.eventFilter(spin, _wheel_event(spin))
    assert spin.value() == 50
    assert outer.verticalScrollBar().value() == before
    window.close()


def test_active_workspace_primary_target_changes_with_tab(application, monkeypatch):
    from aesthetic_studio.gui.main_window import MainWindow

    window = MainWindow()
    window.resize(1000, 650)
    window.show()
    application.processEvents()
    wheel_filter = FocusOnlyWheelFilter(application)
    monkeypatch.setattr(QApplication, "widgetAt", lambda _position: window.project_heading)
    window.tabs.setCurrentWidget(window.generation_panel)
    application.processEvents()
    first = window.primary_scroll_area()
    assert isinstance(first, QScrollArea)
    first.verticalScrollBar().setValue(first.verticalScrollBar().maximum())
    first_before = first.verticalScrollBar().value()
    assert first_before > 0
    assert wheel_filter.eventFilter(window.project_heading, _wheel_event(window.project_heading))
    assert first.verticalScrollBar().value() < first_before

    window.tabs.setCurrentWidget(window.render_panel)
    application.processEvents()
    second = window.primary_scroll_area()
    assert isinstance(second, QScrollArea)
    assert second is not first
    second.verticalScrollBar().setValue(second.verticalScrollBar().maximum())
    second_before = second.verticalScrollBar().value()
    assert second_before > 0
    first_before = first.verticalScrollBar().value()
    assert wheel_filter.eventFilter(window.project_heading, _wheel_event(window.project_heading))
    assert second.verticalScrollBar().value() < second_before
    assert first.verticalScrollBar().value() == first_before
    window.close()


def test_timeline_shortcuts_remain_pointer_specific(application, monkeypatch):
    from aesthetic_studio.gui.timeline_canvas import TimelineCanvas

    window = QWidget()
    layout = qt_widgets.QVBoxLayout(window)
    canvas = TimelineCanvas(window)
    layout.addWidget(canvas)
    spin = QSpinBox(window)
    layout.addWidget(spin)
    window.show()
    application.processEvents()
    monkeypatch.setattr(QApplication, "widgetAt", lambda _position: canvas)
    hovered_position = QPointF(canvas.mapToGlobal(QPoint(50, 20)))
    event = QWheelEvent(
        QPointF(spin.mapFromGlobal(hovered_position.toPoint())), hovered_position,
        QPoint(), QPoint(0, 120), Qt.MouseButton.NoButton,
        Qt.KeyboardModifier.ControlModifier, Qt.ScrollPhase.NoScrollPhase, False,
    )
    zooms = []
    canvas.zoom_requested.connect(lambda multiplier, x: zooms.append((multiplier, x)))
    wheel_filter = FocusOnlyWheelFilter(application)
    assert wheel_filter.eventFilter(spin, event)
    assert len(zooms) == 1
    assert zooms[0][0] > 1
    assert zooms[0][1] == pytest.approx(50)
    window.close()
