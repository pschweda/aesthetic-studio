"""Tests for the live text-overlay preview."""

from __future__ import annotations

import os
from pathlib import Path

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
qt_widgets = pytest.importorskip("PySide6.QtWidgets")
QApplication = qt_widgets.QApplication
pytest.importorskip("aesthetic_studio.gui.main_window")

from PIL import Image  # noqa: E402

from aesthetic_studio.gui.text_overlay_panel import TextOverlayEditorPanel  # noqa: E402
from aesthetic_studio.project.models import (  # noqa: E402
    TextOverlay,
    Timeline,
    TimelineItem,
    TimelineItemKind,
)


@pytest.fixture
def application():
    return QApplication.instance() or QApplication([])


def test_preview_tracks_timeline_time_and_live_draft_text(
    application, tmp_path: Path
) -> None:
    first = tmp_path / "first.png"
    second = tmp_path / "second.png"
    Image.new("RGB", (640, 360), "navy").save(first)
    Image.new("RGB", (640, 360), "teal").save(second)
    timeline = Timeline(
        name="Preview test",
        width=1280,
        height=720,
        items=[
            TimelineItem(
                source_path=str(first),
                kind=TimelineItemKind.IMAGE,
                start_seconds=0,
                duration_seconds=2,
            ),
            TimelineItem(
                source_path=str(second),
                kind=TimelineItemKind.IMAGE,
                start_seconds=2,
                duration_seconds=2,
            ),
        ],
    )
    panel = TextOverlayEditorPanel()
    panel.set_timeline(timeline)
    panel.text.setText("Live title")
    panel.start.setValue(0.5)
    panel.duration.setValue(1.0)
    panel.preview_time.setValue(1.0)

    assert panel.preview.source_path == str(first)
    assert panel.preview._overlay is not None
    assert panel.preview._overlay.text == "Live title"
    assert panel.preview._overlay.start_seconds == 0.5

    panel.preview_time.setValue(1.75)
    assert panel.preview._overlay is None

    panel.preview_time.setValue(2.5)
    assert panel.preview.source_path == str(second)
    panel.close()


def test_preview_uses_cached_video_thumbnail_when_available(
    application, tmp_path: Path
) -> None:
    thumbnail_dir = tmp_path / "thumbnails"
    thumbnail_dir.mkdir()
    thumbnail = thumbnail_dir / "video-asset_320x320.jpg"
    Image.new("RGB", (320, 320), "purple").save(thumbnail)
    timeline = Timeline(
        items=[
            TimelineItem(
                source_path="clip.mp4",
                kind=TimelineItemKind.VIDEO,
                start_seconds=0,
                duration_seconds=3,
                asset_id="video-asset",
            )
        ],
    )
    panel = TextOverlayEditorPanel(thumbnail_dir=thumbnail_dir)
    panel.set_timeline(timeline)

    assert panel.preview.source_path == "clip.mp4"
    assert not panel.preview._pixmap.isNull()
    assert "cached video thumbnail" in panel.preview._source_label
    panel.close()


def test_preview_hides_draft_outside_its_timing_window(application, tmp_path) -> None:
    image_path = tmp_path / "background.png"
    Image.new("RGB", (320, 180), "black").save(image_path)
    timeline = Timeline(
        items=[
            TimelineItem(
                source_path=str(image_path),
                kind=TimelineItemKind.IMAGE,
                start_seconds=0,
                duration_seconds=5,
            )
        ],
        text_overlays=[
            TextOverlay(
                text="Existing title",
                start_seconds=1,
                duration_seconds=1,
            )
        ],
    )
    panel = TextOverlayEditorPanel()
    panel.set_timeline(timeline)
    panel.table.selectRow(0)

    panel.preview_time.setValue(2.5)
    assert panel.preview._overlay is None

    panel.preview_time.setValue(1.5)
    assert panel.preview._overlay is not None
    assert panel.preview._overlay.text == "Existing title"
    panel.close()



def test_preview_paints_advanced_text_styles(application, tmp_path: Path) -> None:
    from PySide6.QtGui import QPixmap

    image_path = tmp_path / "styled-background.png"
    Image.new("RGB", (640, 360), "white").save(image_path)
    timeline = Timeline(
        width=1280,
        height=720,
        items=[
            TimelineItem(
                source_path=str(image_path),
                kind=TimelineItemKind.IMAGE,
                start_seconds=0,
                duration_seconds=4,
            )
        ],
        text_overlays=[
            TextOverlay(
                text="Outlined title",
                start_seconds=0,
                duration_seconds=4,
                outline_width=3,
                outline_color="#000000",
                shadow_x=4,
                shadow_y=5,
                box_enabled=True,
                box_color="#222222",
                box_opacity=0.5,
                box_padding=16,
            )
        ],
    )
    panel = TextOverlayEditorPanel()
    panel.set_timeline(timeline)
    panel.table.selectRow(0)
    panel.preview.resize(640, 360)
    panel.preview.show()
    application.processEvents()
    rendered = QPixmap(panel.preview.size())
    panel.preview.render(rendered)

    assert not rendered.isNull()
    assert panel.preview._overlay is not None
    assert panel.preview._overlay.outline_width == 3
    panel.close()


def test_preview_tracks_timestamp_for_text_fade_animation(application, tmp_path: Path) -> None:
    image_path = tmp_path / "fade-background.png"
    Image.new("RGB", (320, 180), "black").save(image_path)
    timeline = Timeline(
        items=[
            TimelineItem(
                source_path=str(image_path),
                kind=TimelineItemKind.IMAGE,
                start_seconds=0,
                duration_seconds=5,
            )
        ],
        text_overlays=[
            TextOverlay(
                text="Fade title",
                start_seconds=1,
                duration_seconds=3,
                fade_in_seconds=1,
                fade_out_seconds=1,
            )
        ],
    )
    panel = TextOverlayEditorPanel()
    panel.set_timeline(timeline)
    panel.table.selectRow(0)

    panel.preview_time.setValue(1.5)
    assert panel.preview._timestamp_seconds == 1.5
    assert panel.preview._overlay is not None

    panel.preview_time.setValue(3.5)
    assert panel.preview._timestamp_seconds == 3.5
    assert panel.preview._overlay is not None
    panel.close()
