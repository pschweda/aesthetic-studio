"""Focused tests for precise timeline-ruler hover feedback."""

from __future__ import annotations

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QPoint
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from aesthetic_studio.gui.timeline_canvas import TimelineCanvas
from aesthetic_studio.project.models import Timeline, TimelineItem, TimelineItemKind


def test_timeline_ruler_hover_shows_exact_time(application=None) -> None:
    """The ruler tooltip reports the pointer's timeline position."""
    application = application or QApplication.instance() or QApplication([])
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

    x = canvas.LEFT_GUTTER + round(2.5 * canvas.PIXELS_PER_SECOND)
    y = canvas.TOP + 10
    QTest.mouseMove(canvas, QPoint(x, y))
    application.processEvents()

    assert canvas.toolTip() == (
        "Time: 2.500 s\nClick to seek or drag to scrub."
    )

    canvas.close()


def test_timeline_ruler_hover_time_tracks_zoom_and_clamps_to_duration() -> None:
    """Hover conversion remains accurate at other zoom levels and boundaries."""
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
