"""Tests for the optional PySide6 desktop interface."""

from __future__ import annotations

import os
from pathlib import Path

import pytest

from aesthetic_studio.project.models import Timeline, TimelineItem, TimelineItemKind

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
qt_widgets = pytest.importorskip("PySide6.QtWidgets")
QApplication = qt_widgets.QApplication
gui_module = pytest.importorskip("aesthetic_studio.gui.main_window")
MainWindow = gui_module.MainWindow


@pytest.fixture
def application():
    """Provide one QApplication instance for the GUI test module."""
    return QApplication.instance() or QApplication([])


def test_main_window_starts_with_an_empty_project(application) -> None:
    window = MainWindow()

    assert window.project.name == "Untitled project"
    assert window.project_path is None
    assert "Aesthetic Studio" in window.windowTitle()
    assert "Visual items: 0" in window.project_summary.text()

    window.close()


def test_main_window_loads_and_saves_timeline_projects(
    application, tmp_path: Path
) -> None:
    source = tmp_path / "source-project.json"
    destination = tmp_path / "saved-project.json"
    project = Timeline(
        name="Integration test project",
        width=1280,
        height=720,
        items=[
            TimelineItem(
                source_path=str(tmp_path / "visual.png"),
                kind=TimelineItemKind.IMAGE,
                start_seconds=0,
                duration_seconds=4,
            )
        ],
    )
    project.save(source)

    window = MainWindow()
    window.load_project(source)

    assert window.project.name == "Integration test project"
    assert window.project_path == source.resolve()
    assert "Visual items: 1" in window.project_summary.text()
    assert window.save_project(destination)
    assert Timeline.load(destination).to_dict() == project.to_dict()

    window.close()
