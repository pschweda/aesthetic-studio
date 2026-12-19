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


def test_hook_editor_shared_variables_and_library_selection(application, tmp_path):
    from PySide6.QtCore import Qt

    from aesthetic_studio.gui.hooks_panel import HookEditor, HookLibraryPanel

    variables = {"similar artist": ["Mac Miller", "Isaiah Rashad"], "genre": ["Chill rap"]}
    dialog = HookEditor(None, None, variables)
    dialog.template.setPlainText("For fans of [similar artist] and ")
    dialog.template.moveCursor(dialog.template.textCursor().MoveOperation.End)
    dialog.variable_picker.setCurrentIndex(dialog.variable_picker.findData("genre"))
    dialog._insert_variable()
    dialog.metadata["category"].setText("Discovery")
    dialog._save()
    first = dialog.result_hook
    assert first.template == "For fans of [similar artist] and [genre]"
    assert first.references == ("similar artist", "genre")
    second = Hook("Another hook", category="Curiosity")
    path = tmp_path / "hooks.json"
    HookLibrary([first, second], variables=variables).save(path)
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
    assert reloaded.variables["similar artist"] == variables["similar artist"]
    panel.close()


def test_variable_editor_confirms_each_value_without_splitting(application):
    from PySide6.QtCore import Qt
    from PySide6.QtTest import QTest

    from aesthetic_studio.gui.hooks_panel import HookVariablesEditor

    library = HookLibrary()
    dialog = HookVariablesEditor(library)
    dialog.value_input.setText("Tyler, The Creator")
    assert dialog.variables["similar artist"] == []
    dialog._save()
    assert dialog.result() == 0  # Unconfirmed draft does not close or get saved.
    assert "Confirm" in dialog.status.text()
    QTest.keyClick(dialog.value_input, Qt.Key.Key_Return)
    assert dialog.variables["similar artist"] == ["Tyler, The Creator"]
    dialog.value_input.setText("Earth, Wind & Fire")
    dialog._add_value()
    assert dialog.value_list.count() == 2
    assert dialog.variables["similar artist"] == ["Tyler, The Creator", "Earth, Wind & Fire"]
    dialog.value_list.setCurrentRow(1)
    dialog.value_input.setText("AC/DC; feat. X & Y")
    dialog._replace_value()
    assert dialog.variables["similar artist"][1] == "AC/DC; feat. X & Y"
    dialog.name_input.setText("Listening context")
    dialog._add_pool()
    assert dialog._active_name() == "listening context"
    dialog.value_input.setText("Driving, windows down")
    dialog._add_value()
    assert dialog.variables["listening context"] == ["Driving, windows down"]
    assert library.variables["similar artist"] == []  # Cancel would preserve original library.
    dialog._save()
    assert dialog.result() == widgets.QDialog.DialogCode.Accepted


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

    first, second = Hook("First [similar artist]"), Hook("Second [similar artist]")
    library = HookLibrary(
        [first, second], [first.hook_id, second.hook_id], True,
        variables={"similar artist": ["Tyler, The Creator"]},
    )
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
    library.variables["similar artist"].clear()
    worker.run()
    assert len(worker.results) == 2
    assert {texts[1] for texts in observed} == {
        "First Tyler, The Creator", "Second Tyler, The Creator",
    }
    assert all(texts[0] == "Lyric" for texts in observed)
    assert [overlay.text for overlay in project.text_overlays] == ["Lyric"]


def test_saved_shared_variables_refresh_library_and_render_validation(
    application, tmp_path, monkeypatch
):
    from aesthetic_studio.gui.hooks_panel import HookLibraryPanel, HookVariablesEditor
    from aesthetic_studio.gui.render_panel import RenderSettingsPanel
    from aesthetic_studio.project.models import Timeline, TimelineItem, TimelineItemKind

    path = tmp_path / "hooks.json"
    hook = Hook("Music for [activity]")
    HookLibrary([hook], [hook.hook_id], True).save(path)
    panel = HookLibraryPanel(path=path)
    render = RenderSettingsPanel()
    render.set_project(
        Timeline(items=[TimelineItem("image.jpg", TimelineItemKind.IMAGE, 0, 4)]), None
    )
    panel.library_changed.connect(render.set_hook_library)
    render.set_hook_library(panel.library)
    render.start_preview()
    assert render._thread is None
    assert "[activity]" in render.status_label.text()

    def confirm(dialog):
        dialog.variables["activity"] = ["Studying, late at night"]
        return widgets.QDialog.DialogCode.Accepted

    monkeypatch.setattr(HookVariablesEditor, "exec", confirm)
    panel.variables_button.click()
    assert HookLibrary.load(path).variables["activity"] == ["Studying, late at night"]
    assert render._hooks_ready()
    assert "Needs values" not in panel.list.item(0).text()
    panel.close()
    render.close()


def test_starter_library_initialization_ready_filter_and_csv_import(
    application, tmp_path, monkeypatch
):
    from aesthetic_studio.gui.hooks_panel import HookLibraryPanel

    path = tmp_path / "hooks.json"
    panel = HookLibraryPanel(path=path)
    assert path.is_file()
    assert panel.list.count() == 48
    assert not panel.library.selected
    panel.ready_only.setChecked(True)
    assert panel.list.count() == 24
    panel._select_visible(True)
    assert len(panel.library.selected) == 24
    csv_path = tmp_path / "import.csv"
    csv_path.write_text('template,category\n"One more, please",Discovery\n', encoding="utf-8")
    monkeypatch.setattr(widgets.QFileDialog, "getOpenFileName", lambda *_args: (str(csv_path), ""))
    panel._import()
    assert len(panel.library.hooks) == 49
    assert len(panel.library.selected) == 24
    assert panel.list.count() == 25
    panel.starter_button.click()
    assert len(panel.library.hooks) == 49
    panel.close()


def test_explicit_saved_empty_library_is_not_reseeded(application, tmp_path):
    from aesthetic_studio.gui.hooks_panel import HookLibraryPanel

    path = tmp_path / "empty.json"
    HookLibrary().save(path)
    panel = HookLibraryPanel(path=path)
    assert not panel.library.hooks
    panel.starter_button.click()
    assert len(panel.library.hooks) == 48
    assert not panel.library.selected
    assert len(HookLibrary.load(path).hooks) == 48
    panel.close()
