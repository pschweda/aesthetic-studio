"""Focused tests for precise timeline-ruler hover feedback."""

from __future__ import annotations

import os

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

qt_core = pytest.importorskip("PySide6.QtCore")
qt_test = pytest.importorskip("PySide6.QtTest")
qt_widgets = pytest.importorskip("PySide6.QtWidgets")
QPoint = qt_core.QPoint
QTest = qt_test.QTest
QApplication = qt_widgets.QApplication


def _application():
    return QApplication.instance() or QApplication([])


def _timeline_types():
    from aesthetic_studio.project.models import Timeline, TimelineItem, TimelineItemKind

    return Timeline, TimelineItem, TimelineItemKind


def test_timeline_ruler_hover_shows_exact_time() -> None:
    """The ruler tooltip reports the pointer's timeline position."""
    application = _application()
    from aesthetic_studio.gui.timeline_canvas import TimelineCanvas

    Timeline, TimelineItem, TimelineItemKind = _timeline_types()
    canvas = TimelineCanvas()
    canvas.set_timeline(
        Timeline(
            name="Ruler hover",
            items=[
                TimelineItem(
                    source_path="clip.png",
                    kind=TimelineItemKind.IMAGE,
                    start_seconds=0,
                    duration_seconds=10,
                )
            ],
        )
    )
    canvas.show()
    application.processEvents()

    x = canvas.LEFT_GUTTER + round(2.5 * canvas.PIXELS_PER_SECOND)
    y = canvas.TOP + 10
    # Move away first so an identical global cursor position still emits hover.
    QTest.mouseMove(canvas, QPoint(0, 0))
    application.processEvents()
    QTest.mouseMove(canvas, QPoint(x, y))
    application.processEvents()

    assert canvas.toolTip() == (
        "Time: 2.500 s\nClick to seek or drag to scrub."
    )

    canvas.close()


def test_timeline_ruler_hover_time_tracks_zoom_and_clamps_to_duration() -> None:
    """Hover conversion remains accurate at other zoom levels and boundaries."""
    _application()
    from aesthetic_studio.gui.timeline_canvas import TimelineCanvas

    Timeline, TimelineItem, TimelineItemKind = _timeline_types()
    canvas = TimelineCanvas()
    canvas.set_timeline(
        Timeline(
            name="Ruler hover",
            items=[
                TimelineItem(
                    source_path="clip.png",
                    kind=TimelineItemKind.IMAGE,
                    start_seconds=0,
                    duration_seconds=10,
                )
            ],
        )
    )
    canvas.set_zoom(2.0)

    x = canvas.LEFT_GUTTER + round(2.5 * canvas.PIXELS_PER_SECOND * 2.0)
    assert canvas._ruler_hover_tooltip(x).startswith("Time: 2.500 s")
    assert canvas._ruler_hover_tooltip(canvas.width()).startswith("Time: 10.000 s")

    canvas.close()
