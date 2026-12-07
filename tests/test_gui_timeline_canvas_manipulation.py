"""Tests for direct graphical timeline manipulation."""

from __future__ import annotations

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest

from PySide6.QtWidgets import QApplication

from aesthetic_studio.project.models import Timeline, TimelineItem, TimelineItemKind


@pytest.fixture
def application():
    return QApplication.instance() or QApplication([])


def test_graphical_timeline_drag_emits_reorder_and_resize_requests(application) -> None:
    from PySide6.QtCore import QPoint, Qt
    from PySide6.QtTest import QSignalSpy, QTest

    from aesthetic_studio.gui.timeline_canvas import TimelineCanvas

    timeline = Timeline(
        name="Direct manipulation",
        items=[
            TimelineItem(
                source_path="first.png",
                kind=TimelineItemKind.IMAGE,
                start_seconds=0,
                duration_seconds=2,
            ),
            TimelineItem(
                source_path="second.png",
                kind=TimelineItemKind.IMAGE,
                start_seconds=2,
                duration_seconds=2,
            ),
        ],
    )
    canvas = TimelineCanvas()
    canvas.set_timeline(timeline)
    canvas.show()
    application.processEvents()

    reordered = QSignalSpy(canvas.clips_reorder_requested)
    duration_changed = QSignalSpy(canvas.clip_duration_requested)
    start_changed = QSignalSpy(canvas.clip_start_requested)

    first = canvas.clip_geometry(timeline.items[0].item_id)
    second = canvas.clip_geometry(timeline.items[1].item_id)
    assert first is not None and second is not None

    # Drag the first clip beyond the second clip's midpoint to reorder it.
    start = QPoint(first[0] + first[2] // 2, first[1] + first[3] // 2)
    end = QPoint(second[0] + second[2] // 2 + 20, second[1] + second[3] // 2)
    QTest.mousePress(canvas, Qt.MouseButton.LeftButton, pos=start)
    QTest.mouseMove(canvas, end, 50)
    QTest.mouseRelease(canvas, Qt.MouseButton.LeftButton, pos=end)
    assert reordered.count() == 1
    assert reordered.at(0)[0] == [
        timeline.items[1].item_id,
        timeline.items[0].item_id,
    ]

    # Drag the first clip's right edge by half a second.
    right_edge = QPoint(first[0] + first[2] - 2, first[1] + first[3] // 2)
    wider_edge = QPoint(right_edge.x() + round(canvas._scale * 0.5), right_edge.y())
    QTest.mousePress(canvas, Qt.MouseButton.LeftButton, pos=right_edge)
    QTest.mouseMove(canvas, wider_edge, 50)
    QTest.mouseRelease(canvas, Qt.MouseButton.LeftButton, pos=wider_edge)
    assert duration_changed.count() == 1
    assert duration_changed.at(0) == [timeline.items[0].item_id, 2.5]

    # Drag the second clip's left edge earlier by half a second.
    left_edge = QPoint(second[0] + 2, second[1] + second[3] // 2)
    earlier_edge = QPoint(left_edge.x() - round(canvas._scale * 0.5), left_edge.y())
    QTest.mousePress(canvas, Qt.MouseButton.LeftButton, pos=left_edge)
    QTest.mouseMove(canvas, earlier_edge, 50)
    QTest.mouseRelease(canvas, Qt.MouseButton.LeftButton, pos=earlier_edge)
    assert start_changed.count() == 1
    assert start_changed.at(0) == [timeline.items[1].item_id, 1.5]

    canvas.close()


def test_graphical_timeline_edits_preserve_locked_clip_boundaries(application) -> None:
    from aesthetic_studio.gui.timeline_panel import TimelineEditorPanel

    items = [
        TimelineItem(
            source_path=f"clip-{index}.png",
            kind=TimelineItemKind.IMAGE,
            start_seconds=index * 2,
            duration_seconds=2,
            locked=index == 2,
        )
        for index in range(3)
    ]
    panel = TimelineEditorPanel()
    panel.set_timeline(Timeline(name="Locked boundary", items=items))

    panel._apply_canvas_duration(items[1].item_id, 3.0)
    assert panel.timeline.items[1].duration_seconds == 2
    assert "locked" in panel.status.text().lower()

    panel._apply_canvas_start_time(items[1].item_id, 2.5)
    assert panel.timeline.items[1].start_seconds == 2
    assert "locked" in panel.status.text().lower()

    panel._apply_drag_order(
        [items[1].item_id, items[0].item_id, items[2].item_id],
        items[1].item_id,
    )
    assert [clip.item_id for clip in panel.timeline.items] == [
        items[1].item_id,
        items[0].item_id,
        items[2].item_id,
    ]
    assert panel.timeline.items[2].locked

    panel._apply_drag_order(
        [items[1].item_id, items[2].item_id, items[0].item_id],
        items[0].item_id,
    )
    assert [clip.item_id for clip in panel.timeline.items] == [
        items[1].item_id,
        items[0].item_id,
        items[2].item_id,
    ]
    assert "locked boundaries" in panel.status.text().lower()
    panel.close()
