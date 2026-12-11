"""Tests for the desktop timeline overview and clip editing controls."""

from __future__ import annotations

import os
from pathlib import Path

import pytest

from aesthetic_studio.project.models import (
    TextEffectLayer,
    TextOverlay,
    Timeline,
    TimelineItem,
    TimelineItemKind,
    VisualEffectLayer,
)

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
widgets = pytest.importorskip("PySide6.QtWidgets")
QApplication = widgets.QApplication


@pytest.fixture
def application():
    return QApplication.instance() or QApplication([])


def _timeline(tmp_path: Path) -> Timeline:
    return Timeline(
        name="Timeline editor test",
        items=[
            TimelineItem(
                source_path=str(tmp_path / "first.png"),
                kind=TimelineItemKind.IMAGE,
                start_seconds=0,
                duration_seconds=2,
                item_id="first",
            ),
            TimelineItem(
                source_path=str(tmp_path / "second.mp4"),
                kind=TimelineItemKind.VIDEO,
                start_seconds=2,
                duration_seconds=3,
                item_id="second",
                source_in_seconds=1,
            ),
            TimelineItem(
                source_path=str(tmp_path / "third.png"),
                kind=TimelineItemKind.IMAGE,
                start_seconds=5,
                duration_seconds=4,
                item_id="third",
            ),
        ],
    )


def test_timeline_workspace_uses_resizable_canvas_and_clip_inspector(
    application, tmp_path: Path
) -> None:
    from PySide6.QtCore import Qt

    from aesthetic_studio.gui.timeline_panel import TimelineEditorPanel

    panel = TimelineEditorPanel()
    panel.resize(1100, 760)
    panel.set_timeline(_timeline(tmp_path))
    panel.show()
    application.processEvents()

    assert panel.workspace_splitter.orientation() == Qt.Orientation.Vertical
    assert panel.detail_splitter.orientation() == Qt.Orientation.Horizontal
    assert panel.workspace_splitter.count() == 2
    assert panel.detail_splitter.count() == 2
    assert panel.detail_splitter.widget(0) is panel.table
    assert panel.detail_splitter.widget(1) is panel.inspector_panel
    assert panel.timeline_scroll.parentWidget().objectName() == "timelineCanvasRegion"
    assert panel.table.rowCount() == 3
    assert not panel.apply_button.isEnabled()
    assert panel.inspector_heading.text() == "Clip inspector"

    panel.table.selectRow(1)
    assert panel.apply_button.isEnabled()
    assert panel.selected_label.text() != "Select a clip to inspect it."

    panel.close()


def test_video_effect_editor_keeps_footage_effects_and_saves_composition_stack(
    application, tmp_path: Path, monkeypatch
) -> None:
    from PySide6.QtWidgets import QDialog

    from aesthetic_studio.gui.effects_dialog import EffectStackDialog
    from aesthetic_studio.gui.timeline_panel import TimelineEditorPanel

    timeline = _timeline(tmp_path)
    timeline.visual_effect_layers = [
        VisualEffectLayer("grain", "footage", 0.3, seed=4),
        VisualEffectLayer("vignette", "composition", 0.4),
    ]
    panel = TimelineEditorPanel()
    panel.set_timeline(timeline)

    def accept_effects(dialog):
        dialog.layers = [
            VisualEffectLayer("lens-flare", "composition", 0.55),
            VisualEffectLayer("glitch", "composition", 0.2, seed=9),
        ]
        return QDialog.DialogCode.Accepted

    monkeypatch.setattr(EffectStackDialog, "exec", accept_effects)
    panel.edit_video_effects()

    assert [(layer.effect, layer.scope) for layer in panel.timeline.visual_effect_layers] == [
        ("grain", "footage"),
        ("lens-flare", "composition"),
        ("glitch", "composition"),
    ]
    panel.close()


def test_dense_text_overlay_lanes_are_vertically_scrollable_and_focusable(
    application, tmp_path: Path
) -> None:
    from aesthetic_studio.gui.timeline_panel import TimelineEditorPanel

    timeline = _timeline(tmp_path)
    timeline.text_overlays = [
        TextOverlay(
            text=f"Lyric word {index}",
            start_seconds=1.0,
            duration_seconds=0.25,
            overlay_id=f"word-{index}",
        )
        for index in range(30)
    ]
    panel = TimelineEditorPanel()
    panel.resize(900, 420)
    panel.set_timeline(timeline)
    panel.show()
    application.processEvents()

    canvas = panel.timeline_canvas
    vertical = panel.timeline_scroll.verticalScrollBar()
    assert canvas._text_lane_count() == 30
    assert vertical.maximum() > 0

    assert panel.focus_text_overlay("word-0")
    application.processEvents()
    first_geometry = canvas.text_overlay_geometry("word-0")
    assert first_geometry is not None
    first_viewport_top = vertical.value()
    first_viewport_bottom = (
        first_viewport_top + panel.timeline_scroll.viewport().height()
    )
    assert first_geometry[1] >= first_viewport_top
    assert first_geometry[1] + first_geometry[3] <= first_viewport_bottom

    vertical.setValue(0)
    last_geometry = canvas.text_overlay_geometry("word-29")
    assert last_geometry is not None
    assert (
        last_geometry[1] + last_geometry[3]
        > panel.timeline_scroll.viewport().height()
    )
    assert panel.focus_text_overlay("word-29")
    application.processEvents()

    viewport_top = vertical.value()
    viewport_bottom = viewport_top + panel.timeline_scroll.viewport().height()
    assert last_geometry[1] >= viewport_top
    assert last_geometry[1] + last_geometry[3] <= viewport_bottom
    assert vertical.value() > 0

    audio_top = canvas.AUDIO_TOP
    vertical.setValue(vertical.maximum())
    application.processEvents()
    audio_viewport_top = audio_top - vertical.value()
    assert audio_viewport_top < panel.timeline_scroll.viewport().height()
    assert audio_viewport_top + canvas.AUDIO_HEIGHT > 0

    panel.close()


def test_text_lane_labels_are_one_based_and_stable() -> None:
    from aesthetic_studio.gui.timeline_canvas import TimelineCanvas

    assert TimelineCanvas._text_lane_label(0) == "L1"
    assert TimelineCanvas._text_lane_label(8) == "L9"


def test_timeline_panel_displays_ordered_items_and_ripples_duration(
    application, tmp_path: Path
) -> None:
    from PySide6.QtTest import QSignalSpy

    from aesthetic_studio.gui.timeline_panel import TimelineEditorPanel

    panel = TimelineEditorPanel()
    timeline = _timeline(tmp_path)
    panel.set_timeline(timeline)

    assert panel.table.rowCount() == 3
    assert panel.table.item(0, 2).text() == "first.png"
    assert panel.table.item(1, 1).text() == "Video"
    assert panel.table.item(2, 3).text() == "5.000"

    changed = QSignalSpy(panel.timeline_changed)
    panel.table.selectRow(0)
    panel.duration.setValue(3.5)
    panel.apply_duration()

    assert changed.count() == 1
    updated = changed.at(0)[0]
    assert updated.items[0].duration_seconds == 3.5
    assert updated.items[1].start_seconds == 3.5
    assert updated.items[2].start_seconds == 6.5
    assert updated.items[1].source_in_seconds == 1
    assert updated.audio_tracks == timeline.audio_tracks
    assert panel.table.currentRow() == 0
    assert panel.duration.value() == 3.5

    panel.close()


def test_main_window_tracks_timeline_edits_as_unsaved_changes(
    application, tmp_path: Path
) -> None:
    from aesthetic_studio.gui.main_window import MainWindow

    window = MainWindow()
    window.project = _timeline(tmp_path)
    window._refresh_project_summary()
    window.timeline_panel.table.selectRow(1)
    window.timeline_panel.duration.setValue(4)
    window.timeline_panel.apply_duration()

    assert window.project.items[1].duration_seconds == 4
    assert window.project.items[2].start_seconds == 6
    assert window._dirty is True
    assert window.render_panel.timeline is window.project
    assert window.windowTitle().endswith("* — Aesthetic Studio")

    window._dirty = False
    window.close()


def test_timeline_panel_toggles_selected_clip_lock_without_changing_other_data(
    application, tmp_path: Path
) -> None:
    from PySide6.QtTest import QSignalSpy

    from aesthetic_studio.gui.timeline_panel import TimelineEditorPanel

    panel = TimelineEditorPanel()
    timeline = _timeline(tmp_path)
    panel.set_timeline(timeline)
    changed = QSignalSpy(panel.timeline_changed)

    panel.table.selectRow(1)
    assert panel.lock_button.text() == "Lock clip"
    panel.lock_button.click()

    assert changed.count() == 1
    locked = changed.at(0)[0]
    assert locked.items[1].locked is True
    assert locked.items[1].source_path == timeline.items[1].source_path
    assert locked.items[1].start_seconds == timeline.items[1].start_seconds
    assert locked.items[1].duration_seconds == timeline.items[1].duration_seconds
    assert locked.items[1].source_in_seconds == timeline.items[1].source_in_seconds
    assert locked.items[0] == timeline.items[0]
    assert locked.items[2] == timeline.items[2]
    assert panel.table.item(1, 6).text() == "Yes"
    assert panel.lock_button.text() == "Unlock clip"

    panel.lock_button.click()
    assert changed.count() == 2
    assert changed.at(1)[0].items[1].locked is False
    assert panel.table.item(1, 6).text() == "No"
    assert panel.lock_button.text() == "Lock clip"

    panel.close()


def test_timeline_panel_reorders_unlocked_clips_and_retimes_sequence(
    application, tmp_path: Path
) -> None:
    from PySide6.QtTest import QSignalSpy

    from aesthetic_studio.gui.timeline_panel import TimelineEditorPanel

    panel = TimelineEditorPanel()
    timeline = _timeline(tmp_path)
    panel.set_timeline(timeline)
    changed = QSignalSpy(panel.timeline_changed)

    panel.table.selectRow(1)
    assert panel.move_up_button.isEnabled()
    panel.move_up_button.click()

    assert changed.count() == 1
    updated = changed.at(0)[0]
    assert [item.item_id for item in updated.items] == ["second", "first", "third"]
    assert [item.start_seconds for item in updated.items] == [0, 3, 5]
    assert [item.duration_seconds for item in updated.items] == [3, 2, 4]
    assert updated.items[0].source_in_seconds == 1
    assert panel.table.currentRow() == 0
    assert panel.table.item(0, 2).text() == "second.mp4"
    assert panel.move_up_button.isEnabled() is False
    assert panel.move_down_button.isEnabled()

    panel.close()


def test_timeline_panel_does_not_reorder_across_locked_clips(
    application, tmp_path: Path
) -> None:
    from aesthetic_studio.gui.timeline_panel import TimelineEditorPanel

    panel = TimelineEditorPanel()
    timeline = _timeline(tmp_path)
    timeline.items[1].locked = True
    panel.set_timeline(timeline)

    panel.table.selectRow(0)
    assert panel.move_down_button.isEnabled() is False
    panel.table.selectRow(1)
    assert panel.move_up_button.isEnabled() is False
    assert panel.move_down_button.isEnabled() is False

    panel.close()


def test_timeline_panel_edits_start_by_adjusting_previous_clip(
    application, tmp_path: Path
) -> None:
    from PySide6.QtTest import QSignalSpy

    from aesthetic_studio.gui.timeline_panel import TimelineEditorPanel

    panel = TimelineEditorPanel()
    timeline = _timeline(tmp_path)
    panel.set_timeline(timeline)
    changed = QSignalSpy(panel.timeline_changed)

    panel.table.selectRow(1)
    assert panel.apply_start_button.isEnabled()
    panel.start_time.setValue(2.75)
    panel.apply_start_button.click()

    assert changed.count() == 1
    updated = changed.at(0)[0]
    assert updated.items[0].duration_seconds == 2.75
    assert updated.items[1].start_seconds == 2.75
    assert updated.items[1].duration_seconds == 3
    assert updated.items[2].start_seconds == 5.75
    assert updated.items[0].item_id == "first"
    assert updated.items[1].item_id == "second"
    assert panel.table.currentRow() == 1
    assert panel.start_time.value() == 2.75

    panel.close()


def test_timeline_panel_disables_start_edit_at_locked_boundary(
    application, tmp_path: Path
) -> None:
    from aesthetic_studio.gui.timeline_panel import TimelineEditorPanel

    panel = TimelineEditorPanel()
    timeline = _timeline(tmp_path)
    timeline.items[0].locked = True
    panel.set_timeline(timeline)

    panel.table.selectRow(1)
    assert panel.apply_start_button.isEnabled() is False

    timeline.items[0].locked = False
    timeline.items[1].locked = True
    panel.set_timeline(timeline)
    panel.table.selectRow(1)
    assert panel.apply_start_button.isEnabled() is False

    timeline.items[1].locked = False
    timeline.items[2].locked = True
    panel.set_timeline(timeline)
    panel.table.selectRow(1)
    assert panel.apply_start_button.isEnabled() is False

    panel.close()



def test_timeline_panel_applies_drag_order_and_preserves_clip_data(
    application, tmp_path: Path
) -> None:
    from PySide6.QtTest import QSignalSpy
    from PySide6.QtWidgets import QAbstractItemView

    from aesthetic_studio.gui.timeline_panel import TimelineEditorPanel

    panel = TimelineEditorPanel()
    timeline = _timeline(tmp_path)
    panel.set_timeline(timeline)
    changed = QSignalSpy(panel.timeline_changed)

    assert panel.table.dragDropMode() == QAbstractItemView.DragDropMode.InternalMove
    panel._apply_drag_order(["second", "first", "third"], "second")

    assert changed.count() == 1
    updated = changed.at(0)[0]
    assert [item.item_id for item in updated.items] == ["second", "first", "third"]
    assert [item.start_seconds for item in updated.items] == [0, 3, 5]
    assert updated.items[0].source_in_seconds == 1
    assert updated.items[0].source_path == timeline.items[1].source_path
    assert updated.audio_tracks == timeline.audio_tracks
    assert panel.table.currentRow() == 0

    panel.close()


def test_timeline_panel_rejects_drag_order_across_locked_clip(
    application, tmp_path: Path
) -> None:
    from PySide6.QtTest import QSignalSpy

    from aesthetic_studio.gui.timeline_panel import TimelineEditorPanel

    panel = TimelineEditorPanel()
    timeline = _timeline(tmp_path)
    timeline.items[1].locked = True
    panel.set_timeline(timeline)
    changed = QSignalSpy(panel.timeline_changed)

    panel._apply_drag_order(["third", "second", "first"], "third")

    assert changed.count() == 0
    assert [item.item_id for item in panel.timeline.items] == ["first", "second", "third"]
    assert [panel.table.item(row, 0).text() for row in range(3)] == ["1", "2", "3"]
    assert "locked" in panel.status.text().lower()

    panel.close()


def test_timeline_canvas_displays_timed_text_overlay_track(
    application, tmp_path: Path
) -> None:
    from aesthetic_studio.gui.timeline_canvas import TimelineCanvas
    from aesthetic_studio.project.models import TextOverlay

    timeline = _timeline(tmp_path)
    timeline.text_overlays = [
        TextOverlay(
            text="Opening title",
            start_seconds=1.5,
            duration_seconds=2.0,
            overlay_id="title",
        ),
        TextOverlay(
            text="First lyric",
            start_seconds=4.0,
            duration_seconds=1.25,
            overlay_id="lyric",
        ),
    ]
    canvas = TimelineCanvas()
    canvas.set_timeline(timeline)

    title_rect = canvas.text_overlay_geometry("title")
    lyric_rect = canvas.text_overlay_geometry("lyric")

    assert title_rect is not None
    assert lyric_rect is not None
    assert title_rect[1] == canvas.TEXT_TOP + 3
    assert title_rect[3] == canvas.TEXT_HEIGHT - 6
    assert title_rect[0] == canvas.LEFT_GUTTER + round(1.5 * canvas._scale)
    assert title_rect[2] == round(2.0 * canvas._scale)
    assert lyric_rect[0] == canvas.LEFT_GUTTER + round(4.0 * canvas._scale)
    assert canvas.height() == canvas.AUDIO_TOP + canvas.AUDIO_HEIGHT + canvas.BOTTOM
    assert canvas.TEXT_TOP + canvas.TEXT_HEIGHT < canvas.AUDIO_TOP

    canvas.close()


def test_clicking_timeline_text_overlay_opens_and_selects_text_editor(
    application, tmp_path: Path
) -> None:
    from PySide6.QtCore import QPoint, Qt
    from PySide6.QtTest import QTest

    from aesthetic_studio.gui.main_window import MainWindow
    from aesthetic_studio.project.models import TextOverlay

    timeline = _timeline(tmp_path)
    timeline.text_overlays = [
        TextOverlay(
            text="Opening title",
            start_seconds=1.0,
            duration_seconds=2.0,
            overlay_id="opening-title",
        ),
        TextOverlay(
            text="Second caption",
            start_seconds=3.5,
            duration_seconds=1.0,
            overlay_id="second-caption",
        ),
    ]
    window = MainWindow()
    window.project = timeline
    window._refresh_project_summary()
    window.tabs.setCurrentWidget(window.timeline_panel)

    canvas = window.timeline_panel.timeline_canvas
    geometry = canvas.text_overlay_geometry("second-caption")
    assert geometry is not None
    x, y, width, height = geometry
    QTest.mouseClick(
        canvas,
        Qt.MouseButton.LeftButton,
        pos=QPoint(x + width // 2, y + height // 2),
    )

    assert window.tabs.currentWidget() is window.text_panel
    assert window.text_panel._selected_overlay_id == "second-caption"
    assert window.text_panel.text.text() == "Second caption"
    assert window.text_panel.start.value() == 3.5

    window.close()



def test_clicking_generated_lyric_overlay_opens_and_selects_lyrics_editor(
    application, tmp_path: Path
) -> None:
    from PySide6.QtCore import QPoint, Qt
    from PySide6.QtTest import QTest

    from aesthetic_studio.gui.main_window import MainWindow
    from aesthetic_studio.project.models import TextOverlay
    from aesthetic_studio.text.lyrics import LyricDocument, LyricLine, LyricWord

    timeline = _timeline(tmp_path)
    timeline.lyrics = LyricDocument(
        lines=[
            LyricLine(
                text="Hello world",
                words=[
                    LyricWord(
                        text="Hello",
                        start_seconds=1.0,
                        end_seconds=1.4,
                        word_id="hello-word",
                    ),
                    LyricWord(
                        text="world",
                        start_seconds=1.5,
                        end_seconds=2.0,
                        word_id="world-word",
                    ),
                ],
            )
        ]
    )
    timeline.text_overlays = [
        TextOverlay(
            text="Hello",
            start_seconds=1.0,
            duration_seconds=0.4,
            overlay_id="lyric-word-hello-word",
        )
    ]
    window = MainWindow()
    window.project = timeline
    window._refresh_project_summary()
    window.tabs.setCurrentWidget(window.timeline_panel)

    canvas = window.timeline_panel.timeline_canvas
    geometry = canvas.text_overlay_geometry("lyric-word-hello-word")
    assert geometry is not None
    x, y, width, height = geometry
    QTest.mouseClick(
        canvas,
        Qt.MouseButton.LeftButton,
        pos=QPoint(x + width // 2, y + height // 2),
    )

    assert window.tabs.currentWidget() is window.lyrics_panel
    assert window.lyrics_panel._selected_word == (0, 0)
    assert window.lyrics_panel.word_table.currentRow() == 0
    assert window.lyrics_panel.word_table.item(0, 1).text() == "Hello"
    assert window.lyrics_panel.word_start.text() == "1.000"
    assert window.lyrics_panel.word_end.text() == "1.400"

    window.close()


def test_selecting_text_editor_overlay_focuses_timeline_and_preview(
    application, tmp_path: Path
) -> None:
    from aesthetic_studio.gui.main_window import MainWindow
    from aesthetic_studio.project.models import TextOverlay

    timeline = _timeline(tmp_path)
    timeline.text_overlays = [
        TextOverlay(
            text="Second caption",
            start_seconds=3.5,
            duration_seconds=1.0,
            overlay_id="second-caption",
        )
    ]
    window = MainWindow()
    window.project = timeline
    window._refresh_project_summary()

    assert window.text_panel.select_overlay("second-caption") is True
    assert window.timeline_panel.timeline_canvas.selected_text_overlay_id == "second-caption"
    assert window.timeline_panel.timeline_canvas.playhead_seconds == 3.5

    window.close()


def test_selecting_lyric_word_focuses_its_generated_timeline_overlay(
    application, tmp_path: Path
) -> None:
    from aesthetic_studio.gui.main_window import MainWindow
    from aesthetic_studio.project.models import TextOverlay
    from aesthetic_studio.text.lyrics import LyricDocument, LyricLine, LyricWord

    timeline = _timeline(tmp_path)
    timeline.lyrics = LyricDocument(
        lines=[
            LyricLine(
                text="Hello world",
                words=[
                    LyricWord(
                        text="Hello",
                        start_seconds=1.0,
                        end_seconds=1.4,
                        word_id="hello-word",
                    ),
                    LyricWord(
                        text="world",
                        start_seconds=6.25,
                        end_seconds=6.8,
                        word_id="world-word",
                    ),
                ],
            )
        ]
    )
    timeline.text_overlays = [
        TextOverlay(
            text="world",
            start_seconds=6.25,
            duration_seconds=0.55,
            overlay_id="lyric-word-world-word",
        )
    ]
    window = MainWindow()
    window.project = timeline
    window._refresh_project_summary()

    assert window.lyrics_panel.select_word("world-word") is True
    assert window.timeline_panel.timeline_canvas.selected_text_overlay_id == (
        "lyric-word-world-word"
    )
    assert window.timeline_panel.timeline_canvas.playhead_seconds == 6.25

    window.close()


def test_overlapping_text_overlays_use_separate_timeline_lanes(
    application, tmp_path: Path
) -> None:
    from aesthetic_studio.gui.timeline_canvas import TimelineCanvas
    from aesthetic_studio.project.models import TextOverlay

    timeline = _timeline(tmp_path)
    timeline.text_overlays = [
        TextOverlay(
            text="First line",
            start_seconds=1.0,
            duration_seconds=3.0,
            overlay_id="first",
        ),
        TextOverlay(
            text="Overlapping line",
            start_seconds=2.0,
            duration_seconds=2.0,
            overlay_id="second",
        ),
        TextOverlay(
            text="Third overlapping line",
            start_seconds=2.5,
            duration_seconds=1.0,
            overlay_id="third",
        ),
        TextOverlay(
            text="Later caption",
            start_seconds=4.0,
            duration_seconds=1.0,
            overlay_id="later",
        ),
    ]
    canvas = TimelineCanvas()
    canvas.set_timeline(timeline)

    first = canvas.text_overlay_geometry("first")
    second = canvas.text_overlay_geometry("second")
    third = canvas.text_overlay_geometry("third")
    later = canvas.text_overlay_geometry("later")

    assert first is not None
    assert second is not None
    assert third is not None
    assert later is not None
    assert first[1] < second[1] < third[1]
    assert later[1] == first[1]
    assert canvas.AUDIO_TOP == canvas.AUDIO_TOP_BASE + 2 * (
        canvas.TEXT_HEIGHT + canvas.TEXT_LANE_GAP
    )
    assert canvas.height() == canvas.AUDIO_TOP + canvas.AUDIO_HEIGHT + canvas.BOTTOM

    canvas.close()


def test_non_overlapping_text_overlays_share_a_timeline_lane(
    application, tmp_path: Path
) -> None:
    from aesthetic_studio.gui.timeline_canvas import TimelineCanvas
    from aesthetic_studio.project.models import TextOverlay

    timeline = _timeline(tmp_path)
    timeline.text_overlays = [
        TextOverlay(
            text="First",
            start_seconds=0.5,
            duration_seconds=1.0,
            overlay_id="first",
        ),
        TextOverlay(
            text="Next",
            start_seconds=1.5,
            duration_seconds=1.0,
            overlay_id="next",
        ),
    ]
    canvas = TimelineCanvas()
    canvas.set_timeline(timeline)

    first = canvas.text_overlay_geometry("first")
    next_overlay = canvas.text_overlay_geometry("next")

    assert first is not None
    assert next_overlay is not None
    assert first[1] == next_overlay[1]
    assert canvas.AUDIO_TOP == canvas.AUDIO_TOP_BASE

    canvas.close()


def test_compact_timeline_clips_use_numbered_labels_and_full_hover_details(
    application, tmp_path: Path
) -> None:
    from aesthetic_studio.gui.timeline_canvas import TimelineCanvas

    timeline = _timeline(tmp_path)
    timeline.items[1].locked = True
    canvas = TimelineCanvas()
    canvas.set_timeline(timeline)

    assert canvas._clip_display_label(timeline.items[0], 1, 120) == "first.png"
    assert canvas._clip_display_label(timeline.items[1], 2, 60) == "#2"
    assert canvas._clip_display_label(timeline.items[1], 2, 18) == ""

    tooltip = canvas._clip_tooltip(timeline.items[1], 2)
    assert "Clip 2: second.mp4" in tooltip
    assert "Type: Video" in tooltip
    assert "Start: 2.000 s" in tooltip
    assert "Duration: 3.000 s" in tooltip
    assert "End: 5.000 s" in tooltip
    assert "Status: Locked" in tooltip
    assert "Source in-point: 1.000 s" in tooltip

    canvas.close()


@pytest.mark.parametrize(
    ("mode", "delta_pixels", "expected_label", "expected_value"),
    [
        ("resize-left", 40, "Start", 2.5),
        ("resize-right", 40, "Duration", 3.5),
    ],
)
def test_timeline_canvas_resize_preview_matches_applied_edit(
    application,
    tmp_path: Path,
    mode: str,
    delta_pixels: int,
    expected_label: str,
    expected_value: float,
) -> None:
    from aesthetic_studio.gui.timeline_canvas import TimelineCanvas

    canvas = TimelineCanvas()
    timeline = _timeline(tmp_path)
    canvas.set_timeline(timeline)
    clip = timeline.items[1]
    geometry = canvas.clip_geometry(clip.item_id)
    assert geometry is not None

    canvas._drag_mode = mode
    canvas._drag_item_id = clip.item_id
    canvas._drag_start_x = 0
    canvas._drag_current_x = delta_pixels
    canvas._drag_original_start = clip.start_seconds
    canvas._drag_original_duration = clip.duration_seconds

    preview = canvas._drag_preview_values()
    assert preview is not None
    assert preview[0] == expected_label
    assert preview[1] == pytest.approx(expected_value)

    preview_geometry = canvas._drag_preview_geometry(geometry)
    if mode == "resize-left":
        assert preview_geometry == (
            geometry[0] + delta_pixels,
            geometry[1],
            geometry[2],
            geometry[3],
        )
    else:
        assert preview_geometry == (
            geometry[0],
            geometry[1],
            geometry[2] + delta_pixels,
            geometry[3],
        )

    canvas.close()


def test_timeline_canvas_left_resize_preview_clamps_start_at_zero(
    application, tmp_path: Path
) -> None:
    from aesthetic_studio.gui.timeline_canvas import TimelineCanvas

    canvas = TimelineCanvas()
    timeline = _timeline(tmp_path)
    canvas.set_timeline(timeline)
    clip = timeline.items[0]

    canvas._drag_mode = "resize-left"
    canvas._drag_start_x = 0
    canvas._drag_current_x = -canvas._scale * 5
    canvas._drag_original_start = clip.start_seconds

    assert canvas._drag_preview_values() == ("Start", 0.0)

    canvas.close()


@pytest.mark.parametrize(
    ("locked_index", "target_time", "expected_valid"),
    [
        (None, 8.0, True),
        (1, 1.0, True),
        (1, 8.0, False),
    ],
)
def test_timeline_canvas_reorder_preview_marks_locked_boundary_crossings(
    application,
    tmp_path: Path,
    locked_index: int | None,
    target_time: float,
    expected_valid: bool,
) -> None:
    from aesthetic_studio.gui.timeline_canvas import TimelineCanvas

    canvas = TimelineCanvas()
    timeline = _timeline(tmp_path)
    if locked_index is not None:
        timeline.items[locked_index].locked = True
    canvas.set_timeline(timeline)
    canvas._drag_mode = "move"
    canvas._drag_item_id = "first"
    canvas._drag_current_x = canvas._time_x(target_time)

    preview = canvas._drag_reorder_preview()

    assert preview is not None
    assert preview[1] is expected_valid
    assert 0 <= preview[0] <= len(timeline.items) - 1
    assert preview[2] >= canvas.LEFT_GUTTER

    canvas.close()


def test_timeline_canvas_reorder_preview_is_unavailable_outside_move_drag(
    application, tmp_path: Path
) -> None:
    from aesthetic_studio.gui.timeline_canvas import TimelineCanvas

    canvas = TimelineCanvas()
    canvas.set_timeline(_timeline(tmp_path))
    canvas._drag_mode = "resize-right"
    canvas._drag_item_id = "first"

    assert canvas._drag_reorder_preview() is None

    canvas.close()



def test_timeline_canvas_rejects_locked_boundary_crossing_on_release(
    application, tmp_path: Path
) -> None:
    from PySide6.QtCore import QPoint, Qt
    from PySide6.QtTest import QSignalSpy, QTest

    from aesthetic_studio.gui.timeline_canvas import TimelineCanvas

    timeline = _timeline(tmp_path)
    timeline.items[1].locked = True
    canvas = TimelineCanvas()
    canvas.set_timeline(timeline)
    canvas.show()
    reorder_requested = QSignalSpy(canvas.clips_reorder_requested)

    canvas._drag_mode = "move"
    canvas._drag_item_id = "first"
    canvas._drag_start_x = canvas._time_x(1.0)
    canvas._drag_current_x = canvas._time_x(8.0)

    QTest.mouseRelease(
        canvas,
        Qt.MouseButton.LeftButton,
        pos=QPoint(canvas._time_x(8.0), canvas.VISUAL_TOP + 20),
    )

    assert reorder_requested.count() == 0
    assert "locked boundary" in canvas.toolTip().lower()
    assert [item.item_id for item in canvas.timeline.items] == [
        "first",
        "second",
        "third",
    ]

    canvas.close()



@pytest.mark.parametrize(
    ("mode", "locked_index", "expected_allowed"),
    [
        ("resize-left", None, True),
        ("resize-left", 0, False),
        ("resize-left", 2, False),
        ("resize-right", None, True),
        ("resize-right", 2, False),
    ],
)
def test_timeline_canvas_resize_respects_locked_affected_clips(
    application,
    tmp_path: Path,
    mode: str,
    locked_index: int | None,
    expected_allowed: bool,
) -> None:
    from aesthetic_studio.gui.timeline_canvas import TimelineCanvas

    timeline = _timeline(tmp_path)
    if locked_index is not None:
        timeline.items[locked_index].locked = True
    canvas = TimelineCanvas()
    canvas.set_timeline(timeline)

    assert canvas._resize_is_allowed("second", mode) is expected_allowed

    canvas.close()


@pytest.mark.parametrize(
    ("edge", "locked_index"),
    [("left", 0), ("right", 2)],
)
def test_timeline_canvas_does_not_start_resize_at_locked_boundary(
    application, tmp_path: Path, edge: str, locked_index: int
) -> None:
    from PySide6.QtCore import QPoint, Qt
    from PySide6.QtTest import QTest

    from aesthetic_studio.gui.timeline_canvas import TimelineCanvas

    timeline = _timeline(tmp_path)
    timeline.items[locked_index].locked = True
    canvas = TimelineCanvas()
    canvas.set_timeline(timeline)
    canvas.show()
    geometry = canvas.clip_geometry("second")
    assert geometry is not None
    left, top, width, height = geometry
    x = left + 1 if edge == "left" else left + width - 1
    QTest.mousePress(
        canvas,
        Qt.MouseButton.LeftButton,
        pos=QPoint(x, top + height // 2),
    )

    assert canvas._drag_mode is None
    assert canvas.cursor().shape() == Qt.CursorShape.ForbiddenCursor
    assert "locked" in canvas.toolTip().lower()

    QTest.mouseRelease(
        canvas,
        Qt.MouseButton.LeftButton,
        pos=QPoint(x, top + height // 2),
    )
    canvas.close()



@pytest.mark.parametrize(
    ("edge", "locked_index"),
    [("left", 0), ("right", 2)],
)
def test_timeline_canvas_hover_shows_unavailable_resize_boundary(
    application, tmp_path: Path, edge: str, locked_index: int
) -> None:
    from PySide6.QtCore import QEvent, QPoint, QPointF, Qt
    from PySide6.QtGui import QMouseEvent

    from aesthetic_studio.gui.timeline_canvas import TimelineCanvas

    timeline = _timeline(tmp_path)
    timeline.items[locked_index].locked = True
    canvas = TimelineCanvas()
    canvas.set_timeline(timeline)
    canvas.show()
    application.processEvents()
    geometry = canvas.clip_geometry("second")
    assert geometry is not None
    left, top, width, height = geometry
    x = left + 1 if edge == "left" else left + width - 1

    position = QPoint(x, top + height // 2)
    event = QMouseEvent(
        QEvent.Type.MouseMove,
        QPointF(position),
        QPointF(position),
        QPointF(canvas.mapToGlobal(position)),
        Qt.MouseButton.NoButton,
        Qt.MouseButton.NoButton,
        Qt.KeyboardModifier.NoModifier,
    )
    canvas.mouseMoveEvent(event)

    assert canvas.cursor().shape() == Qt.CursorShape.ForbiddenCursor
    tooltip = canvas.toolTip()
    assert "resize is unavailable" in tooltip.lower()
    explanation = (
        "Left-edge resize is unavailable"
        if edge == "left"
        else "Right-edge resize is unavailable"
    )
    assert f"\n{explanation}" in tooltip
    assert f"\\n{explanation}" not in tooltip

    canvas.close()



def test_timeline_drag_auto_scrolls_at_right_viewport_edge(
    application, tmp_path: Path
) -> None:
    from aesthetic_studio.gui.timeline_panel import TimelineEditorPanel

    panel = TimelineEditorPanel()
    panel.resize(700, 600)
    panel.set_timeline(_timeline(tmp_path))
    panel.show()
    application.processEvents()

    scrollbar = panel.timeline_scroll.horizontalScrollBar()
    assert scrollbar.maximum() > 0
    scrollbar.setValue(20)
    canvas = panel.timeline_canvas
    canvas._drag_mode = "move"
    canvas._drag_item_id = "first"
    canvas._drag_current_x = 500

    pointer_x = scrollbar.value() + panel.timeline_scroll.viewport().width() - 5
    panel._on_canvas_drag_position(pointer_x)
    previous_scroll = scrollbar.value()
    previous_pointer = canvas._drag_current_x
    panel._auto_scroll_timeline()

    assert scrollbar.value() > previous_scroll
    assert canvas._drag_current_x == previous_pointer + scrollbar.value() - previous_scroll

    panel._on_canvas_drag_finished()
    assert not panel._drag_auto_scroll_timer.isActive()
    panel.close()


def test_timeline_drag_auto_scrolls_at_left_viewport_edge(
    application, tmp_path: Path
) -> None:
    from aesthetic_studio.gui.timeline_panel import TimelineEditorPanel

    panel = TimelineEditorPanel()
    panel.resize(700, 600)
    panel.set_timeline(_timeline(tmp_path))
    panel.show()
    application.processEvents()

    scrollbar = panel.timeline_scroll.horizontalScrollBar()
    assert scrollbar.maximum() > 0
    scrollbar.setValue(min(40, scrollbar.maximum()))
    canvas = panel.timeline_canvas
    canvas._drag_mode = "resize-left"
    canvas._drag_item_id = "second"
    canvas._drag_current_x = scrollbar.value() + 5

    panel._on_canvas_drag_position(scrollbar.value() + 5)
    previous_scroll = scrollbar.value()
    previous_pointer = canvas._drag_current_x
    panel._auto_scroll_timeline()

    assert scrollbar.value() < previous_scroll
    assert canvas._drag_current_x == previous_pointer + scrollbar.value() - previous_scroll

    panel._on_canvas_drag_finished()
    panel.close()



def test_timeline_follow_playhead_keeps_playhead_visible_and_can_be_disabled(
    application, tmp_path: Path
) -> None:
    from aesthetic_studio.gui.timeline_panel import TimelineEditorPanel

    panel = TimelineEditorPanel()
    panel.resize(700, 600)
    panel.set_timeline(_timeline(tmp_path))
    panel.timeline_canvas.set_zoom(2.0)
    panel.show()
    application.processEvents()

    scrollbar = panel.timeline_scroll.horizontalScrollBar()
    viewport_width = panel.timeline_scroll.viewport().width()
    assert scrollbar.maximum() > 0
    assert panel.follow_playhead.isChecked()

    panel.set_playhead_seconds(8.5)
    playhead_viewport_x = (
        panel.timeline_canvas.LEFT_GUTTER
        + panel.timeline_canvas.playhead_seconds * panel.timeline_canvas._scale
        - scrollbar.value()
    )
    assert 0 <= playhead_viewport_x <= viewport_width
    assert scrollbar.value() > 0

    panel.follow_playhead.setChecked(False)
    scrollbar.setValue(0)
    panel.set_playhead_seconds(8.5)
    assert scrollbar.value() == 0

    panel.follow_playhead.setChecked(True)
    panel.set_playhead_seconds(0.0)
    playhead_viewport_x = (
        panel.timeline_canvas.LEFT_GUTTER
        - scrollbar.value()
    )
    assert 0 <= playhead_viewport_x <= viewport_width

    panel.close()



def test_timeline_ruler_tick_interval_adapts_to_zoom(
    application, tmp_path: Path
) -> None:
    from aesthetic_studio.gui.timeline_canvas import TimelineCanvas

    canvas = TimelineCanvas()
    canvas.set_timeline(_timeline(tmp_path))

    assert canvas._ruler_tick_interval() == pytest.approx(1.0)

    canvas.set_zoom(0.05)
    assert canvas._ruler_tick_interval() == pytest.approx(20.0)

    canvas.set_zoom(8.0)
    assert canvas._ruler_tick_interval() == pytest.approx(0.2)

    canvas.close()


def test_timeline_ctrl_wheel_zoom_keeps_time_under_pointer_fixed(
    application, tmp_path: Path
) -> None:
    from PySide6.QtCore import QPoint, QPointF, Qt
    from PySide6.QtGui import QWheelEvent

    from aesthetic_studio.gui.timeline_panel import TimelineEditorPanel

    panel = TimelineEditorPanel()
    panel.resize(700, 600)
    panel.set_timeline(_timeline(tmp_path))
    panel.show()
    application.processEvents()

    scrollbar = panel.timeline_scroll.horizontalScrollBar()
    scrollbar.setValue(min(35, scrollbar.maximum()))
    viewport_x = panel.timeline_scroll.viewport().width() * 0.65
    canvas_x = scrollbar.value() + viewport_x
    anchor_before = panel.timeline_canvas._x_to_time(canvas_x)
    zoom_before = panel.timeline_canvas.zoom
    event = QWheelEvent(
        QPointF(canvas_x, 80),
        QPointF(canvas_x, 80),
        QPoint(0, 0),
        QPoint(0, 120),
        Qt.MouseButton.NoButton,
        Qt.KeyboardModifier.ControlModifier,
        Qt.ScrollPhase.NoScrollPhase,
        False,
    )

    panel.timeline_canvas.wheelEvent(event)

    assert panel.timeline_canvas.zoom > zoom_before
    assert panel.zoom_label.text() == f"{round(panel.timeline_canvas.zoom * 100)}%"
    anchor_after = panel.timeline_canvas._x_to_time(
        scrollbar.value() + viewport_x
    )
    assert anchor_after == pytest.approx(anchor_before, abs=0.02)

    panel.close()



def test_dragging_timeline_ruler_scrubs_playhead_continuously(
    application, tmp_path: Path
) -> None:
    from PySide6.QtCore import QEvent, QPoint, QPointF, Qt
    from PySide6.QtGui import QMouseEvent
    from PySide6.QtTest import QSignalSpy, QTest

    from aesthetic_studio.gui.timeline_panel import TimelineEditorPanel

    panel = TimelineEditorPanel()
    panel.resize(700, 600)
    panel.set_timeline(_timeline(tmp_path))
    panel.show()
    application.processEvents()
    seeks = QSignalSpy(panel.preview_seek_requested)
    canvas = panel.timeline_canvas
    start_x = canvas._time_x(1.0)
    end_x = canvas._time_x(5.0)
    ruler_y = canvas.TOP + 10

    QTest.mousePress(
        canvas, Qt.MouseButton.LeftButton, pos=QPoint(start_x, ruler_y)
    )
    assert panel.timeline_canvas.playhead_seconds == pytest.approx(1.0)
    move_position = QPoint(end_x, ruler_y)
    move_event = QMouseEvent(
        QEvent.Type.MouseMove,
        QPointF(move_position),
        QPointF(move_position),
        QPointF(canvas.mapToGlobal(move_position)),
        Qt.MouseButton.NoButton,
        Qt.MouseButton.LeftButton,
        Qt.KeyboardModifier.NoModifier,
    )
    canvas.mouseMoveEvent(move_event)
    assert canvas._drag_current_x == pytest.approx(float(end_x))
    assert seeks.count() == 2
    QTest.mouseRelease(
        canvas, Qt.MouseButton.LeftButton, pos=move_position
    )

    assert panel.timeline_canvas.playhead_seconds == pytest.approx(5.0)
    assert seeks.count() == 2
    assert canvas._drag_mode is None

    panel.close()

def test_selected_clip_asset_sizing_can_be_changed_independently(
    application, tmp_path: Path
) -> None:
    from PySide6.QtTest import QSignalSpy

    from aesthetic_studio.gui.timeline_panel import TimelineEditorPanel

    timeline = _timeline(tmp_path)
    panel = TimelineEditorPanel()
    panel.set_timeline(timeline)
    changed = QSignalSpy(panel.timeline_changed)

    panel.table.selectRow(0)
    panel.fit_mode.setCurrentText("contain")
    panel.apply_fit_mode()

    assert changed.count() == 1
    updated = changed.at(0)[0]
    assert updated.items[0].fit_mode == "contain"
    assert updated.items[1].fit_mode == "cover"
    assert updated.width == timeline.width
    assert updated.height == timeline.height
    panel.close()
