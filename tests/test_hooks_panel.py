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
    dialog.caption.setPlainText("Listen if you like ")
    dialog.caption.moveCursor(dialog.caption.textCursor().MoveOperation.End)
    dialog.variable_picker.setCurrentIndex(dialog.variable_picker.findData("similar artist"))
    dialog._insert_caption_variable()
    dialog.hashtags.setText("#newmusic #NewMusic #lofi")
    dialog._save()
    first = dialog.result_hook
    assert first.template == "For fans of [similar artist] and [genre]"
    assert first.references == ("similar artist", "genre")
    assert first.caption == "Listen if you like [similar artist]"
    assert first.hashtags == "#newmusic #lofi"
    second = Hook("Another hook", category="Curiosity")
    path = tmp_path / "hooks.json"
    HookLibrary([first, second], variables=variables).save(path)
    panel = HookLibraryPanel(path=path)
    panel.list.item(0).setCheckState(Qt.CheckState.Checked)
    panel.filters["category"].setCurrentIndex(panel.filters["category"].findData("Curiosity"))
    assert panel.list.count() == 1
    assert "Listen if you like" not in panel.list.item(0).text()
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

    first = Hook("First [similar artist]", caption="First caption for [similar artist]")
    second = Hook("Second [similar artist]", caption="Second caption for [similar artist]")
    library = HookLibrary(
        [first, second], [first.hook_id, second.hook_id], True,
        variables={"similar artist": ["Tyler, The Creator", "Mac Miller"]},
        variable_selections={"similar artist": ["Tyler, The Creator"]},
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
    library.variable_selections["similar artist"] = ["Mac Miller"]
    library.variables["similar artist"].clear()
    worker.run()
    assert len(worker.results) == 2
    assert {texts[1] for texts in observed} == {
        "First Tyler, The Creator", "Second Tyler, The Creator",
    }
    assert all(texts[0] == "Lyric" for texts in observed)
    assert [overlay.text for overlay in project.text_overlays] == ["Lyric"]
    import csv

    with worker.manifest_path.open(encoding="utf-8-sig", newline="") as stream:
        rows = list(csv.DictReader(stream))
    assert [row["filename"] for row in rows] == ["output-001-seed-8.mp4", "output-002-seed-9.mp4"]
    assert [row["hook"] for row in rows] == [texts[1] for texts in observed]
    assert [row["caption"] for row in rows] == [
        texts[1].replace(" Tyler", " caption for Tyler") for texts in observed
    ]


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


def test_variable_checkboxes_single_selection_edits_and_render_readiness(
    application, tmp_path, monkeypatch
):
    from PySide6.QtCore import Qt

    from aesthetic_studio.gui.hooks_panel import HookLibraryPanel, HookVariablesEditor

    hook = Hook("For [similar artist] fans")
    library = HookLibrary(
        [hook], [hook.hook_id], True,
        variables={"similar artist": ["Mac Miller", "Tyler, The Creator", "MF DOOM"]},
    )
    dialog = HookVariablesEditor(library)
    assert all(
        dialog.value_list.item(row).checkState() == Qt.CheckState.Checked
        for row in range(3)
    )
    dialog.value_list.setCurrentRow(1)
    dialog.only_value_button.click()
    assert dialog.variable_selections["similar artist"] == ["Tyler, The Creator"]
    assert dialog.value_list.item(0).checkState() == Qt.CheckState.Unchecked
    assert dialog.value_list.item(1).checkState() == Qt.CheckState.Checked
    assert "1/3" in dialog.pool_label.text()
    dialog.value_list.item(2).setCheckState(Qt.CheckState.Checked)
    assert dialog.variable_selections["similar artist"] == ["Tyler, The Creator", "MF DOOM"]
    dialog.value_list.item(2).setCheckState(Qt.CheckState.Unchecked)
    dialog.value_input.setText("Anderson .Paak")
    dialog._add_value()
    assert dialog.value_list.item(3).checkState() == Qt.CheckState.Unchecked
    dialog.value_list.setCurrentRow(1)
    dialog.value_input.setText("A, B & C")
    dialog._replace_value()
    assert dialog.variable_selections["similar artist"] == ["A, B & C"]
    assert not library.variable_selections  # Uncommitted dialog edits are isolated.
    dialog._save()
    assert dialog.result() == widgets.QDialog.DialogCode.Accepted

    path = tmp_path / "hooks.json"
    library.save(path)
    panel = HookLibraryPanel(path=path)

    def confirm(editor):
        editor.variables = dialog.variables
        editor.variable_selections = dialog.variable_selections
        return widgets.QDialog.DialogCode.Accepted

    monkeypatch.setattr(HookVariablesEditor, "exec", confirm)
    panel.variables_button.click()
    reloaded = HookLibrary.load(path)
    assert reloaded.active_variables["similar artist"] == ["A, B & C"]
    assert set(reloaded.resolve_batch(tuple(range(12)))) == {"For A, B & C fans"}
    # Deselecting every candidate makes the hook unavailable, without deleting values.
    dialog.deselect_all_button.click()
    panel.variables_button.click()
    panel.ready_only.setChecked(True)
    assert panel.list.count() == 0
    assert len(panel.library.variables["similar artist"]) == 4
    dialog.select_all_button.click()
    panel.variables_button.click()
    assert panel.list.count() == 1
    assert len(panel.library.active_variables["similar artist"]) == 4
    panel.close()


def test_variable_checks_follow_value_removal_and_pool_switch(application):
    from PySide6.QtCore import Qt

    from aesthetic_studio.gui.hooks_panel import HookVariablesEditor

    library = HookLibrary(
        variables={"similar artist": ["One", "Two"], "activity": ["Driving", "Studying"]},
        variable_selections={"similar artist": ["One"], "activity": ["Studying"]},
    )
    dialog = HookVariablesEditor(library)
    activity_row = next(
        i for i in range(dialog.pool_list.count())
        if dialog.pool_list.item(i).data(Qt.ItemDataRole.UserRole) == "activity"
    )
    dialog.pool_list.setCurrentRow(activity_row)
    assert dialog.value_list.item(0).checkState() == Qt.CheckState.Unchecked
    assert dialog.value_list.item(1).checkState() == Qt.CheckState.Checked
    dialog.value_list.setCurrentRow(1)
    dialog._remove_value()
    assert dialog.variables["activity"] == ["Driving"]
    assert dialog.variable_selections["activity"] == []
    dialog.pool_list.setCurrentRow(0)
    assert dialog.value_list.item(0).checkState() == Qt.CheckState.Checked
    assert dialog.value_list.item(1).checkState() == Qt.CheckState.Unchecked


def test_saved_hook_selections_restored_by_import_save_as_and_default(
    application, tmp_path, monkeypatch
):
    from PySide6.QtCore import Qt

    from aesthetic_studio.gui.hooks_panel import HookLibraryPanel
    from aesthetic_studio.text import hooks as hooks_model

    monkeypatch.setattr(
        hooks_model, "HOOK_LIBRARY_SETTINGS_PATH", tmp_path / "settings.json"
    )
    local = Hook("Local choice")
    incoming = Hook("Saved choice")
    unselected = Hook("Unchecked choice")
    active = tmp_path / "active.json"
    source = tmp_path / "source.json"
    copy_path = tmp_path / "saved-copy.json"
    HookLibrary([local], [local.hook_id]).save(active)
    HookLibrary([incoming, unselected], [incoming.hook_id]).save(source)
    panel = HookLibraryPanel(path=active)

    monkeypatch.setattr(widgets.QFileDialog, "getOpenFileName", lambda *_: (str(source), ""))
    panel._import()
    assert panel.library.selected_ids == [local.hook_id, incoming.hook_id]
    assert HookLibrary.load(active).selected_ids == panel.library.selected_ids
    assert "restored 1 saved selections" in panel.sample.text()

    monkeypatch.setattr(
        widgets.QFileDialog, "getSaveFileName", lambda *_: (str(copy_path), "")
    )
    panel._save_as()
    panel._set_current_library_as_default()
    panel.close()

    reopened = HookLibraryPanel()
    assert reopened.path == copy_path
    assert reopened.library.selected_ids == [local.hook_id, incoming.hook_id]
    assert [
        reopened.list.item(i).checkState() for i in range(reopened.list.count())
    ] == [Qt.CheckState.Checked, Qt.CheckState.Checked, Qt.CheckState.Unchecked]
    assert not reopened.enabled.isChecked()
    reopened.close()


def test_cancelled_batch_manifest_contains_only_completed_renders(
    application, tmp_path, monkeypatch
):
    from aesthetic_studio.gui import render_panel
    from aesthetic_studio.project.models import Timeline, TimelineItem, TimelineItemKind
    from aesthetic_studio.rendering import FFmpegRenderCancelled, FFmpegRenderResult
    from aesthetic_studio.text.post_export import read_post_manifest

    hook = Hook("A hook", caption="A matching caption")
    library = HookLibrary([hook], [hook.hook_id], True)
    project = Timeline(items=[TimelineItem("image.jpg", TimelineItemKind.IMAGE, 0, 4)])
    monkeypatch.setattr(render_panel.MediaLibrary, "load", lambda _path: type(
        "Library", (), {"assets": {}}
    )())
    monkeypatch.setattr(render_panel, "generate_visual_variants",
                        lambda timeline, _assets, seeds, _settings: [timeline for _ in seeds])
    calls = []

    def fake_render(timeline, output, **_kwargs):
        from pathlib import Path

        calls.append(output)
        if len(calls) == 2:
            raise FFmpegRenderCancelled("Cancelled")
        Path(output).touch()
        return FFmpegRenderResult(output, 4, 100, 640, 360, False, ())

    monkeypatch.setattr(render_panel, "render_timeline", fake_render)
    worker = render_panel.RenderThread(
        project, str(tmp_path / "output.mp4"), overwrite=False,
        timeout_seconds=None, variant_count=3, variant_seeds=(8, 9, 10),
        hook_library=library,
    )
    worker.run()
    assert len(worker.results) == 1
    assert worker.manifest_path is not None
    assert read_post_manifest(worker.manifest_path) == [
        (str(tmp_path / "output-001-seed-8.mp4"), "A matching caption")
    ]


def test_render_track_fields_validate_and_supply_job_snapshot(application, tmp_path, monkeypatch):
    from aesthetic_studio.gui import render_panel
    from aesthetic_studio.project.models import Timeline, TimelineItem, TimelineItemKind
    from aesthetic_studio.rendering import FFmpegRenderResult
    from aesthetic_studio.text.post_export import read_post_manifest

    hook = Hook("Listen to [song title]", caption="[song title] — [artist name]")
    library = HookLibrary(
        [hook], [hook.hook_id], True,
        variables={"song title": ["Old track", "Another track"], "artist name": ["Old artist"]},
    )
    panel = render_panel.RenderSettingsPanel()
    panel.set_project(Timeline(items=[
        TimelineItem("image.jpg", TimelineItemKind.IMAGE, 0, 4)
    ]), None)
    panel.set_hook_library(library)
    assert not panel._hooks_ready()
    assert "Song name" in panel.hook_note.text()
    panel.song_title.setText("Current song")
    assert panel._hooks_ready()  # A single checked artist is used when the field is empty.
    panel.artist_name.setText("Current artist")
    panel.output_directory.setText(str(tmp_path))
    panel.output_name.setText("separate-filename")
    monkeypatch.setattr(render_panel.RenderThread, "start", lambda self: None)
    rendered = []

    def fake_render(timeline, output, **_kwargs):
        from pathlib import Path

        Path(output).touch()
        rendered.append(timeline.text_overlays[-1].text)
        return FFmpegRenderResult(output, 4, 100, 640, 360, False, ())

    monkeypatch.setattr(render_panel, "render_timeline", fake_render)
    panel.start_render()
    worker = panel._thread
    assert worker is not None
    panel.artist_name.setText("Next artist")
    panel.song_title.setText("Next song")
    worker.run()
    assert rendered == ["Listen to Current song"]
    assert read_post_manifest(worker.manifest_path)[0][1] == "Current song — Current artist"
    assert panel.hook_library.active_variables["song title"] == ["Old track", "Another track"]
    panel._on_thread_finished()
    panel.start_preview()
    preview = panel._thread
    assert preview is not None
    assert preview.hook_library.resolve_posts((1,))[0].caption == "Next song — Next artist"
    assert preview.is_preview
    panel._on_thread_finished()
    panel.close()


def test_render_worker_appends_independent_batches_to_folder_manifest(
    application, tmp_path, monkeypatch
):
    import csv
    from pathlib import Path

    from aesthetic_studio.gui import render_panel
    from aesthetic_studio.project.models import Timeline, TimelineItem, TimelineItemKind
    from aesthetic_studio.rendering import FFmpegRenderResult
    from aesthetic_studio.text.post_export import read_post_manifest

    timeline = Timeline(items=[TimelineItem("image.jpg", TimelineItemKind.IMAGE, 0, 4)])
    hook = Hook("A hook", caption="A matching caption #music")
    library = HookLibrary([hook], [hook.hook_id], True)
    monkeypatch.setattr(render_panel.MediaLibrary, "load", lambda _path: type(
        "Library", (), {"assets": {}}
    )())
    monkeypatch.setattr(render_panel, "generate_visual_variants",
                        lambda timeline, _assets, seeds, _settings: [timeline for _ in seeds])

    def fake_render(timeline, output, **_kwargs):
        Path(output).touch()
        return FFmpegRenderResult(output, 4, 100, 640, 360, False, ())

    monkeypatch.setattr(render_panel, "render_timeline", fake_render)
    for name in ("verse", "chorus"):
        worker = render_panel.RenderThread(
            timeline, str(tmp_path / f"{name}.mp4"), overwrite=False,
            timeout_seconds=None, variant_count=7, variant_seeds=tuple(range(1, 8)),
            hook_library=library,
        )
        worker.run()
        assert len(worker.results) == 7
    assert worker.manifest_path == tmp_path / "hooks-captions.csv"
    assert list(tmp_path.glob("*.csv")) == [worker.manifest_path]
    with worker.manifest_path.open(encoding="utf-8-sig", newline="") as stream:
        rows = list(csv.DictReader(stream))
    assert [(row["batch_number"], row["queue_number"]) for row in rows] == [
        (str(batch), str(index)) for batch in (1, 2) for index in range(1, 8)
    ]
    assert len(read_post_manifest(worker.manifest_path)) == 14
