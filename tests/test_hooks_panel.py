"""Hook workspace selection survives filtering and is consumed by batch rendering."""

from __future__ import annotations

import os

import pytest

from aesthetic_studio.text.hooks import Hook, HookLibrary

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
widgets = pytest.importorskip("PySide6.QtWidgets")
QApplication = widgets.QApplication


@pytest.fixture
def application():
    return QApplication.instance() or QApplication([])


def test_hook_editor_named_slots_and_library_selection(application, tmp_path):
    from PySide6.QtCore import Qt

    from aesthetic_studio.gui.hooks_panel import HookEditor, HookLibraryPanel

    dialog = HookEditor(None, None)
    dialog.template.setPlainText("For fans of {artist} and {genre}")
    dialog.slot_fields["artist"].setPlainText("Mac Miller\nIsaiah Rashad")
    dialog.slot_fields["genre"].setPlainText("Chill rap")
    dialog.metadata["category"].setText("Discovery")
    dialog._save()
    first = dialog.result_hook
    assert first.slots["artist"] == ["Mac Miller", "Isaiah Rashad"]
    second = Hook("Another hook", category="Curiosity")
    path = tmp_path / "hooks.json"
    HookLibrary([first, second]).save(path)
    panel = HookLibraryPanel(path=path)
    panel.list.item(0).setCheckState(Qt.CheckState.Checked)
    panel.filters["category"].setCurrentIndex(panel.filters["category"].findData("Curiosity"))
    assert panel.list.count() == 1
    panel._select_visible(True)
    assert set(panel.library.selected_ids) == {first.hook_id, second.hook_id}
    panel._select_visible(False)
    assert panel.library.selected_ids == [first.hook_id]
    panel.enabled.setChecked(True)
    reloaded = HookLibrary.load(path)
    assert reloaded.enabled
    assert reloaded.selected_ids == [first.hook_id]
    panel.close()


def test_render_thread_resolves_hooks_per_variant_without_mutating_project(
    application, tmp_path, monkeypatch
):
    from aesthetic_studio.gui import render_panel
    from aesthetic_studio.project.models import (
        TextOverlay,
        Timeline,
        TimelineItem,
        TimelineItemKind,
    )
    from aesthetic_studio.rendering import FFmpegRenderResult

    first, second = Hook("First"), Hook("Second")
    library = HookLibrary([first, second], [first.hook_id, second.hook_id], True)
    project = Timeline(
        items=[TimelineItem("image.jpg", TimelineItemKind.IMAGE, 0, 4)],
        text_overlays=[TextOverlay("Lyric", 0, 1)],
    )
    observed = []

    def fake_render(timeline, output, **_kwargs):
        observed.append([overlay.text for overlay in timeline.text_overlays])
        return FFmpegRenderResult(output, 4, 100, 640, 360, False, ())

    monkeypatch.setattr(render_panel.MediaLibrary, "load", lambda _path: type(
        "Library", (), {"assets": {}}
    )())
    monkeypatch.setattr(render_panel, "generate_visual_variants",
                        lambda timeline, _assets, seeds, _settings: [timeline for _ in seeds])
    monkeypatch.setattr(render_panel, "render_timeline", fake_render)
    worker = render_panel.RenderThread(
        project, str(tmp_path / "output.mp4"), overwrite=False,
        timeout_seconds=None, variant_count=2, variant_seeds=(8, 9), hook_library=library,
    )
    library.selected_ids.clear()  # Running jobs use the snapshot of the selection.
    worker.run()
    assert len(worker.results) == 2
    assert {texts[1] for texts in observed} == {"First", "Second"}
    assert all(texts[0] == "Lyric" for texts in observed)
    assert [overlay.text for overlay in project.text_overlays] == ["Lyric"]
