"""Tests for the GUI text-overlay editor."""

from __future__ import annotations

import os

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
qt_widgets = pytest.importorskip("PySide6.QtWidgets")
QApplication = qt_widgets.QApplication
pytest.importorskip("aesthetic_studio.gui.main_window")

from PySide6.QtTest import QSignalSpy  # noqa: E402

from aesthetic_studio.gui.effects_dialog import EffectStackDialog  # noqa: E402
from aesthetic_studio.gui.text_overlay_panel import TextOverlayEditorPanel  # noqa: E402
from aesthetic_studio.project.models import (  # noqa: E402
    TextEffectLayer,
    Timeline,
    TimelineItem,
    TimelineItemKind,
)


@pytest.fixture
def application():
    return QApplication.instance() or QApplication([])


def _timeline() -> Timeline:
    return Timeline(
        name="Text editor test",
        width=1280,
        height=720,
        items=[
            TimelineItem(
                source_path="background.jpg",
                kind=TimelineItemKind.IMAGE,
                start_seconds=0,
                duration_seconds=8,
            )
        ],
    )


def test_text_panel_adds_updates_and_removes_overlay_without_losing_project_data(
    application,
) -> None:
    timeline = _timeline()
    panel = TextOverlayEditorPanel()
    panel.set_timeline(timeline)
    changed = QSignalSpy(panel.timeline_changed)

    panel.text.setText("Track title")
    panel.start.setValue(1.25)
    panel.duration.setValue(3)
    panel.x.setValue(0.5)
    panel.y.setValue(0.82)
    assert panel.font_family.count() > 1
    panel.font_family.setCurrentIndex(1)
    selected_font = panel.font_family.currentData()
    panel.font_size.setValue(64)
    panel.color.setText("#F4F4F4")
    panel.opacity.setValue(0.75)
    panel.alignment.setCurrentText("center")
    panel.add_overlay()

    assert changed.count() == 1
    added = changed.at(0)[0]
    assert len(added.text_overlays) == 1
    overlay = added.text_overlays[0]
    assert overlay.text == "Track title"
    assert overlay.start_seconds == 1.25
    assert overlay.duration_seconds == 3
    assert overlay.font_family == selected_font
    assert overlay.font_size == 64
    assert overlay.color == "#F4F4F4"
    assert overlay.opacity == 0.75
    assert overlay.alignment == "center"
    assert added.items == timeline.items
    assert added.project_id == timeline.project_id

    panel.text.setText("Updated title")
    panel.start.setValue(2)
    panel.update_overlay()

    assert changed.count() == 2
    updated = changed.at(1)[0]
    assert updated.text_overlays[0].overlay_id == overlay.overlay_id
    assert updated.text_overlays[0].text == "Updated title"
    assert updated.text_overlays[0].start_seconds == 2

    panel.remove_overlay()

    assert changed.count() == 3
    removed = changed.at(2)[0]
    assert removed.text_overlays == []
    assert removed.items == timeline.items
    assert removed.project_id == timeline.project_id
    panel.close()


def test_text_effect_editor_saves_ordered_stack_for_all_text(application, monkeypatch) -> None:
    from PySide6.QtWidgets import QDialog

    panel = TextOverlayEditorPanel()
    timeline = _timeline()
    panel.set_timeline(timeline)

    def accept_effects(dialog):
        dialog.layers = [
            TextEffectLayer("soft-blur", 0.25),
            TextEffectLayer("drop-shadow", 0.7),
            TextEffectLayer("invert-colors", 0.4),
        ]
        return QDialog.DialogCode.Accepted

    monkeypatch.setattr(EffectStackDialog, "exec", accept_effects)
    changed = QSignalSpy(panel.timeline_changed)
    panel.edit_text_effects()

    assert changed.count() == 1
    assert [layer.effect for layer in panel.timeline.text_effect_layers] == [
        "soft-blur", "drop-shadow", "invert-colors"
    ]
    assert panel.timeline.items == timeline.items
    panel.close()


def test_text_panel_defaults_to_centered_200px_and_persists_dynamic_margins(application) -> None:
    panel = TextOverlayEditorPanel()
    panel.set_timeline(_timeline())

    assert panel.x.value() == 0.5
    assert panel.y.value() == 0.5
    assert panel.font_size.value() == 200
    assert not panel.dynamic_font_size.isChecked()
    assert panel.dynamic_font_size.isEnabled()

    panel.text.setText("A lyric line")
    panel.duration.setValue(2)
    panel.dynamic_font_size.setChecked(True)
    panel.margin_left.setValue(8)
    panel.margin_right.setValue(12)
    panel.margin_top.setValue(6)
    panel.margin_bottom.setValue(10)
    panel.add_overlay()

    saved = panel.timeline.text_overlays[0]
    assert saved.dynamic_font_size is True
    assert saved.font_size == 200
    assert (saved.margin_left, saved.margin_right, saved.margin_top, saved.margin_bottom) == (
        0.08, 0.12, 0.06, 0.10
    )
    panel.table.selectRow(0)
    assert panel.dynamic_font_size.isChecked()
    assert panel.margin_left.value() == 8
    assert panel.margin_right.value() == 12
    panel.close()


def test_text_panel_rejects_overlay_outside_visual_duration(application) -> None:
    panel = TextOverlayEditorPanel()
    panel.set_timeline(_timeline())
    changed = QSignalSpy(panel.timeline_changed)
    panel.text.setText("Too late")
    panel.start.setValue(7)
    panel.duration.setValue(2)

    panel.add_overlay()

    assert changed.count() == 0
    assert "within the visual clip duration" in panel.status.text()
    assert panel.table.rowCount() == 0
    panel.close()


def test_text_panel_disables_adding_when_project_has_no_visual_clips(application) -> None:
    panel = TextOverlayEditorPanel()
    panel.set_timeline(Timeline())

    assert not panel.add_button.isEnabled()
    assert panel.table.rowCount() == 0
    panel.close()


def test_main_window_receives_text_overlay_edits_and_marks_project_dirty(
    application,
) -> None:
    from aesthetic_studio.gui.main_window import MainWindow

    window = MainWindow()
    window.project = _timeline()
    window._refresh_project_summary()
    window._dirty = False

    window.text_panel.text.setText("Artist")
    window.text_panel.duration.setValue(2)
    window.text_panel.add_overlay()

    assert window._dirty
    assert len(window.project.text_overlays) == 1
    assert window.timeline_panel.timeline is window.project
    assert window.render_panel.timeline is window.project
    assert "*" in window.windowTitle()
    window._dirty = False
    window.close()



def test_text_presets_update_draft_style_without_changing_text_or_timing(application) -> None:
    panel = TextOverlayEditorPanel()
    panel.set_timeline(_timeline())
    panel.text.setText("My track")
    panel.start.setValue(1.5)
    panel.duration.setValue(2.5)
    panel.preset.setCurrentText("Lower third")

    panel.apply_text_preset()

    assert panel.text.text() == "My track"
    assert panel.start.value() == 1.5
    assert panel.duration.value() == 2.5
    assert panel.x.value() == 0.5
    assert panel.y.value() == 0.78
    assert panel.font_size.value() == 48
    assert panel.color.text() == "#FFFFFF"
    assert panel.opacity.value() == 1.0
    assert panel.alignment.currentText() == "left"
    assert panel.timeline.text_overlays == []
    assert "Add or update" in panel.status.text()
    panel.close()


def test_color_picker_updates_draft_color_when_user_accepts(application, monkeypatch) -> None:
    from PySide6.QtGui import QColor
    from PySide6.QtWidgets import QColorDialog

    panel = TextOverlayEditorPanel()
    panel.set_timeline(_timeline())
    monkeypatch.setattr(
        QColorDialog,
        "getColor",
        lambda *_args, **_kwargs: QColor("#aabbcc"),
    )

    panel.choose_color()

    assert panel.color.text() == "#AABBCC"
    panel.close()


def test_color_picker_cancel_keeps_existing_draft_color(application, monkeypatch) -> None:
    from PySide6.QtGui import QColor
    from PySide6.QtWidgets import QColorDialog

    panel = TextOverlayEditorPanel()
    panel.set_timeline(_timeline())
    panel.color.setText("#123456")
    monkeypatch.setattr(
        QColorDialog,
        "getColor",
        lambda *_args, **_kwargs: QColor(),
    )

    panel.choose_color()

    assert panel.color.text() == "#123456"
    panel.close()



def test_text_panel_persists_advanced_style_controls_and_preview(application) -> None:
    panel = TextOverlayEditorPanel()
    panel.set_timeline(_timeline())
    panel.text.setText("Readable title")
    panel.duration.setValue(2)
    panel.advanced_group.setChecked(True)
    panel.outline_width.setValue(3)
    panel.outline_color.setText("#112233")
    panel.shadow_x.setValue(4)
    panel.shadow_y.setValue(6)
    panel.shadow_color.setText("#445566")
    panel.box_enabled.setChecked(True)
    panel.box_color.setText("#778899")
    panel.box_opacity.setValue(0.4)
    panel.box_padding.setValue(18)
    panel.background_enabled.setChecked(True)
    panel.background_color.setText("#ABCDEF")
    panel.background_opacity.setValue(0.8)

    panel._refresh_preview()
    draft = panel.preview._overlay
    assert draft is not None
    assert draft.outline_width == 3
    assert draft.shadow_x == 4
    assert draft.shadow_y == 6
    assert draft.box_enabled is True
    assert draft.box_opacity == 0.4
    assert draft.box_padding == 18
    assert draft.background_enabled is True
    assert draft.background_color == "#ABCDEF"
    assert draft.background_opacity == 0.8

    panel.add_overlay()
    saved = panel.timeline.text_overlays[0]
    assert saved.outline_color == "#112233"
    assert saved.shadow_color == "#445566"
    assert saved.box_color == "#778899"
    assert saved.box_enabled is True
    assert saved.background_enabled is True
    assert saved.background_color == "#ABCDEF"
    assert saved.background_opacity == 0.8
    panel.close()


def test_text_panel_loads_advanced_styles_from_selected_overlay(application) -> None:
    from aesthetic_studio.project.models import TextOverlay

    timeline = _timeline()
    timeline.text_overlays = [
        TextOverlay(
            text="Existing styled title",
            start_seconds=1,
            duration_seconds=2,
            outline_width=2,
            shadow_x=3,
            shadow_y=4,
            box_enabled=True,
            box_opacity=0.5,
            box_padding=20,
            background_enabled=True,
            background_color="#B8F000",
            background_opacity=0.9,
        )
    ]
    panel = TextOverlayEditorPanel()
    panel.set_timeline(timeline)
    panel.table.selectRow(0)

    assert panel.outline_width.value() == 2
    assert panel.shadow_x.value() == 3
    assert panel.shadow_y.value() == 4
    assert panel.box_enabled.isChecked()
    assert panel.box_opacity.value() == 0.5
    assert panel.box_padding.value() == 20
    assert panel.background_enabled.isChecked()
    assert panel.background_color.text() == "#B8F000"
    assert panel.background_opacity.value() == 0.9
    panel.close()


def test_disabling_advanced_styling_removes_optional_effects_from_draft(application) -> None:
    panel = TextOverlayEditorPanel()
    panel.set_timeline(_timeline())
    panel.text.setText("Plain title")
    panel.duration.setValue(2)
    panel.advanced_group.setChecked(True)
    panel.outline_width.setValue(4)
    panel.box_enabled.setChecked(True)

    panel.advanced_group.setChecked(False)
    draft = panel._draft_overlay()

    assert draft is not None
    assert draft.outline_width == 0
    assert draft.box_enabled is False
    panel.close()


def test_text_panel_persists_fade_settings_and_loads_them(application) -> None:
    from aesthetic_studio.project.models import TextOverlay

    panel = TextOverlayEditorPanel()
    timeline = _timeline()
    timeline.text_overlays = [
        TextOverlay(
            text="Animated title",
            start_seconds=1,
            duration_seconds=4,
            fade_in_seconds=0.5,
            fade_out_seconds=1.0,
        )
    ]
    panel.set_timeline(timeline)
    panel.table.selectRow(0)
    assert panel.fade_in.value() == 0.5
    assert panel.fade_out.value() == 1.0

    panel.fade_in.setValue(0.75)
    panel.fade_out.setValue(1.25)
    panel.update_overlay()
    saved = panel.timeline.text_overlays[0]
    assert saved.fade_in_seconds == 0.75
    assert saved.fade_out_seconds == 1.25
    panel.close()


def test_text_panel_rejects_fade_durations_longer_than_overlay(application) -> None:
    panel = TextOverlayEditorPanel()
    panel.set_timeline(_timeline())
    panel.text.setText("Invalid fades")
    panel.duration.setValue(2)
    panel.fade_in.setValue(1.5)
    panel.fade_out.setValue(1.0)

    panel.add_overlay()

    assert panel.table.rowCount() == 0
    assert "cannot exceed the overlay duration" in panel.status.text()
    panel.close()

def test_text_panel_scrolls_when_all_editor_controls_do_not_fit(application) -> None:
    from PySide6.QtWidgets import QScrollArea

    panel = TextOverlayEditorPanel()
    panel.resize(700, 500)
    panel.set_timeline(_timeline())
    panel.show()
    application.processEvents()

    scroll = panel.findChild(QScrollArea, "textOverlayScrollArea")
    assert scroll is not None
    assert scroll.verticalScrollBar().maximum() > 0
    scroll.verticalScrollBar().setValue(scroll.verticalScrollBar().maximum())
    assert scroll.verticalScrollBar().value() > 0
    panel.close()


def test_font_dropdown_contains_installed_fonts_and_system_default(application) -> None:
    panel = TextOverlayEditorPanel()
    panel.set_timeline(_timeline())

    assert panel.font_family.itemText(0) == "System default"
    assert panel.font_family.currentData() is None
    assert panel.font_family.count() > 1
    panel.close()


def test_brat_inspired_preset_applies_lime_card_style(application) -> None:
    panel = TextOverlayEditorPanel()
    panel.set_timeline(_timeline())
    panel.text.setText("Good luck babe")
    panel.preset.setCurrentText("Brat-inspired")

    panel.apply_text_preset()
    draft = panel._draft_overlay()

    assert draft is not None
    assert draft.text == "good luck babe"
    assert draft.color == "#111111"
    assert draft.box_enabled is False
    assert draft.background_enabled is True
    assert draft.background_color == "#B8F000"
    assert draft.background_opacity == 1.0
    assert draft.alignment == "center"
    panel.close()


def test_tiktok_caption_preset_uses_high_contrast_all_caps_style(application) -> None:
    panel = TextOverlayEditorPanel()
    panel.set_timeline(_timeline())
    panel.text.setText("wait for it")
    panel.preset.setCurrentText("TikTok bold captions")

    panel.apply_text_preset()
    draft = panel._draft_overlay()

    assert draft is not None
    assert draft.text == "WAIT FOR IT"
    assert draft.outline_width == 5
    assert draft.outline_color == "#000000"
    assert draft.font_size == 60
    assert draft.y == 0.76
    panel.close()


def test_new_lyric_presets_configure_distinct_animation_behaviours(application):
    for preset, expected in (
        ("Kinetic word slam", "slam"),
        ("Editorial collage", "pop"),
        ("Dreamy scroll", "drift-up"),
        ("Depth focus", "focus"),
    ):
        panel = TextOverlayEditorPanel()
        panel.set_timeline(_timeline())
        panel.text.setText("A lyric line")
        panel.preset.setCurrentText(preset)
        panel.apply_text_preset()
        draft = panel._draft_overlay()
        assert draft is not None
        assert draft.animation_in == expected
        assert draft.animation_strength > 0
        panel.close()



def test_bulk_text_edit_updates_every_overlay_and_preserves_properties(application) -> None:
    from aesthetic_studio.project.models import TextOverlay

    timeline = _timeline()
    timeline.text_overlays = [
        TextOverlay(
            text="First",
            start_seconds=0.5,
            duration_seconds=1.0,
            font_size=64,
            color="#AABBCC",
        ),
        TextOverlay(
            text="Second",
            start_seconds=2.0,
            duration_seconds=1.5,
            animation_in="pop",
            opacity=0.7,
        ),
    ]
    panel = TextOverlayEditorPanel()
    panel.set_timeline(timeline)
    panel.table.selectRow(1)
    selected_id = panel._selected_overlay_id
    changed = QSignalSpy(panel.timeline_changed)

    assert panel.edit_all_button.isEnabled()
    assert panel.apply_bulk_texts(["Opening line", "Updated lyric"])

    assert changed.count() == 1
    updated = changed.at(0)[0]
    assert [item.text for item in updated.text_overlays] == [
        "Opening line",
        "Updated lyric",
    ]
    assert [item.overlay_id for item in updated.text_overlays] == [
        item.overlay_id for item in timeline.text_overlays
    ]
    assert updated.text_overlays[0].start_seconds == 0.5
    assert updated.text_overlays[0].duration_seconds == 1.0
    assert updated.text_overlays[0].font_size == 64
    assert updated.text_overlays[0].color == "#AABBCC"
    assert updated.text_overlays[1].animation_in == "pop"
    assert updated.text_overlays[1].opacity == 0.7
    assert updated.items == timeline.items
    assert panel._selected_overlay_id == selected_id
    panel.close()


def test_bulk_text_edit_rejects_empty_or_wrong_count_without_partial_changes(
    application,
) -> None:
    from aesthetic_studio.project.models import TextOverlay

    timeline = _timeline()
    timeline.text_overlays = [
        TextOverlay(text="First", start_seconds=0, duration_seconds=1),
        TextOverlay(text="Second", start_seconds=1, duration_seconds=1),
    ]
    panel = TextOverlayEditorPanel()
    panel.set_timeline(timeline)
    changed = QSignalSpy(panel.timeline_changed)

    assert not panel.apply_bulk_texts(["Only one"])
    assert "Expected 2 text entries" in panel.status.text()
    assert not panel.apply_bulk_texts(["Replacement", "  "])
    assert "cannot be empty" in panel.status.text()
    assert [item.text for item in panel.timeline.text_overlays] == ["First", "Second"]
    assert changed.count() == 0
    panel.close()


def test_apply_current_style_to_all_preserves_each_overlay_text_and_timing(application) -> None:
    from aesthetic_studio.project.models import TextOverlay

    timeline = _timeline()
    timeline.text_overlays = [
        TextOverlay(text="First lyric", start_seconds=0.5, duration_seconds=1.0),
        TextOverlay(text="Second lyric", start_seconds=2.0, duration_seconds=1.5),
    ]
    panel = TextOverlayEditorPanel()
    panel.set_timeline(timeline)
    panel.text.setText("Style source")
    panel.font_family.setCurrentIndex(1)
    selected_font = panel.font_family.currentData()
    panel.font_size.setValue(72)
    panel.color.setText("#AABBCC")
    panel.x.setValue(0.42)
    panel.y.setValue(0.76)
    changed = QSignalSpy(panel.timeline_changed)

    assert panel.apply_current_style_to_all()
    assert changed.count() == 1
    updated = panel.timeline.text_overlays
    assert [item.text for item in updated] == ["First lyric", "Second lyric"]
    assert [(item.start_seconds, item.duration_seconds) for item in updated] == [
        (0.5, 1.0), (2.0, 1.5)
    ]
    assert all(item.font_family == selected_font for item in updated)
    assert all(item.font_size == 72 for item in updated)
    assert all(item.color == "#AABBCC" for item in updated)
    assert all(item.x == 0.42 and item.y == 0.76 for item in updated)
    panel.close()


def test_remove_all_text_layers_requires_confirmation_and_preserves_non_text_timeline(
    application, monkeypatch
) -> None:
    from PySide6.QtWidgets import QMessageBox

    from aesthetic_studio.project.models import TextOverlay

    timeline = _timeline()
    timeline.text_overlays = [
        TextOverlay(text="First lyric", start_seconds=0.5, duration_seconds=1.0),
        TextOverlay(text="Second lyric", start_seconds=2.0, duration_seconds=1.5),
    ]
    panel = TextOverlayEditorPanel()
    panel.set_timeline(timeline)
    panel.table.selectRow(0)
    changed = QSignalSpy(panel.timeline_changed)
    assert panel.clear_all_button.isEnabled()

    monkeypatch.setattr(
        QMessageBox,
        "question",
        lambda *_args, **_kwargs: QMessageBox.StandardButton.Yes,
    )
    panel.clear_all_button.click()

    assert changed.count() == 1
    updated = changed.at(0)[0]
    assert updated.text_overlays == []
    assert updated.items == timeline.items
    assert updated.project_id == timeline.project_id
    assert panel.table.rowCount() == 0
    assert panel.text.text() == ""
    assert not panel.clear_all_button.isEnabled()
    assert not panel.edit_all_button.isEnabled()
    assert not panel.apply_style_all_button.isEnabled()
    assert "All text layers removed" in panel.status.text()
    panel.close()


def test_remove_all_text_layers_cancel_keeps_everything_unchanged(
    application, monkeypatch
) -> None:
    from PySide6.QtWidgets import QMessageBox

    from aesthetic_studio.project.models import TextOverlay

    timeline = _timeline()
    timeline.text_overlays = [
        TextOverlay(text="Keep this lyric", start_seconds=0.5, duration_seconds=1.0),
    ]
    panel = TextOverlayEditorPanel()
    panel.set_timeline(timeline)
    changed = QSignalSpy(panel.timeline_changed)

    monkeypatch.setattr(
        QMessageBox,
        "question",
        lambda *_args, **_kwargs: QMessageBox.StandardButton.No,
    )
    panel.clear_all_button.click()

    assert changed.count() == 0
    assert [item.text for item in panel.timeline.text_overlays] == [
        "Keep this lyric"
    ]
    assert panel.table.rowCount() == 1
    assert panel.clear_all_button.isEnabled()
    panel.close()


def test_text_effect_dialog_exposes_adjustable_gaussian_blur_radius(application) -> None:
    dialog = EffectStackDialog(
        "Text effects",
        TextEffectLayer,
        (("Gaussian blur / glow", "soft-blur"),),
        [TextEffectLayer("soft-blur", 0.35, radius=18.0)],
        radius_field="radius",
    )

    assert dialog.radius is not None
    assert dialog.radius.isEnabled()
    assert dialog.radius.value() == 18.0

    dialog.radius.setValue(27.5)

    assert dialog.layers[0].radius == 27.5
    dialog.close()


def test_vertical_alignment_mode_is_saved_and_loaded(application) -> None:
    panel = TextOverlayEditorPanel()
    panel.set_timeline(_timeline())
    panel.text.setText("Aligned lyric")
    panel.duration.setValue(2)
    panel.vertical_alignment.setCurrentIndex(
        panel.vertical_alignment.findData("bottom")
    )
    panel.add_overlay()

    saved = panel.timeline.text_overlays[0]
    assert saved.vertical_alignment == "bottom"

    panel.table.selectRow(0)
    assert panel.vertical_alignment.currentData() == "bottom"
    panel.close()


def test_effect_radius_is_enabled_only_for_glow_and_drop_shadow(application) -> None:
    from aesthetic_studio.gui.effects_dialog import EffectStackDialog

    layers = [
        TextEffectLayer("soft-blur", 0.5, radius=8.0),
        TextEffectLayer("drop-shadow", 0.6, radius=16.0),
        TextEffectLayer("invert-brightness", 0.7),
    ]
    dialog = EffectStackDialog(
        "Text effects",
        TextEffectLayer,
        (("Glow", "soft-blur"), ("Shadow", "drop-shadow"), ("Invert", "invert-brightness")),
        layers,
        radius_field="radius",
    )

    dialog.list.setCurrentRow(0)
    assert dialog.radius.isEnabled()
    assert dialog.radius.value() == 8.0
    dialog.list.setCurrentRow(1)
    assert dialog.radius.isEnabled()
    assert dialog.radius.value() == 16.0
    dialog.list.setCurrentRow(2)
    assert not dialog.radius.isEnabled()
    assert not dialog.radius_label.isEnabled()
    dialog.close()



def test_hook_row_has_independent_style_and_effects(application, monkeypatch) -> None:
    from PySide6.QtWidgets import QDialog

    from aesthetic_studio.project.models import TextOverlay
    from aesthetic_studio.text.hooks import Hook, HookLibrary

    timeline = _timeline()
    timeline.text_overlays = [TextOverlay("Lyric", 0, 2)]
    hook = Hook("A hook")
    library = HookLibrary([hook], [hook.hook_id], True)
    panel = TextOverlayEditorPanel()
    panel.set_timeline(timeline)
    panel.set_hook_library(library)
    assert panel.table.rowCount() == 2
    assert panel.table.item(0, 4).text() == "Animated text"
    assert panel.table.item(1, 4).text() == "Hook (shared style)"

    panel.table.selectRow(0)
    panel.font_size.setValue(72)
    assert panel.apply_current_style_to_all()
    assert panel.hook_library.style == library.style
    assert panel.timeline.text_overlays[0].font_size == 72

    panel.include_hook_style.setChecked(True)
    panel.font_size.setValue(80)
    hook_changes = QSignalSpy(panel.hook_style_changed)
    assert panel.apply_current_style_to_all()
    assert hook_changes.count() == 1
    assert panel.hook_library.style.font_size == 80
    assert panel.hook_library.style.duration_seconds == library.style.duration_seconds

    panel.table.selectRow(1)
    assert panel.text.isReadOnly()
    assert panel.text.text() == hook.template
    assert not panel.remove_button.isEnabled()
    panel.font_size.setValue(96)
    panel.update_overlay()
    assert hook_changes.count() == 2
    assert panel.hook_library.style.font_size == 96
    assert panel.timeline.text_overlays[0].font_size == 80
    assert len(panel.timeline.text_overlays) == 1

    def accept_effects(dialog):
        dialog.layers = [TextEffectLayer("drop-shadow", 0.7)]
        return QDialog.DialogCode.Accepted

    monkeypatch.setattr(EffectStackDialog, "exec", accept_effects)
    hook_effect_changes = QSignalSpy(panel.hook_effects_changed)
    panel.edit_hook_effects()
    assert hook_effect_changes.count() == 1
    assert panel.hook_library.text_effect_layers[0].effect == "drop-shadow"
    assert not panel.timeline.text_effect_layers
    panel.close()


def test_custom_preset_persists_and_preserves_layer_content_and_timing(application, tmp_path):
    path = tmp_path / "text-style-presets.json"
    panel = TextOverlayEditorPanel(style_presets_path=path)
    panel.set_timeline(_timeline())
    panel.font_size.setValue(87)
    panel.color.setText("#AABBDD")
    panel.margin_top.setValue(17)
    panel.vertical_alignment.setCurrentIndex(panel.vertical_alignment.findData("top"))
    panel.animation_in.setCurrentText("scale")
    panel.animation_in_seconds.setValue(0.9)
    panel.advanced_group.setChecked(True)
    panel.outline_width.setValue(3)
    assert panel.save_text_preset("nuv. style")
    assert not panel.save_text_preset("NUV. STYLE")
    assert not panel.save_text_preset("Centered title")
    restarted = TextOverlayEditorPanel(style_presets_path=path)
    restarted.set_timeline(_timeline())
    restarted.text.setText("Different lyric")
    restarted.start.setValue(2)
    restarted.duration.setValue(0.5)
    restarted.preset.setCurrentText("nuv. style")
    restarted.apply_text_preset()
    assert restarted.text.text() == "Different lyric"
    assert restarted.start.value() == 2
    assert restarted.duration.value() == 0.5
    assert restarted.font_size.value() == 87
    assert restarted.color.text() == "#AABBDD"
    assert restarted.margin_top.value() == 17
    assert restarted.vertical_alignment.currentData() == "top"
    assert restarted.animation_in.currentText() == "scale"
    assert restarted.animation_in_seconds.value() == 0.5
    assert restarted.outline_width.value() == 3
    assert restarted._draft_overlay() is not None
    assert restarted.timeline.text_overlays == []


def test_corrupt_preset_file_is_not_overwritten(application, tmp_path):
    path = tmp_path / "text-style-presets.json"
    path.write_text("invalid json", encoding="utf-8")
    panel = TextOverlayEditorPanel(style_presets_path=path)
    assert not panel.save_text_preset("new style")
    assert path.read_text(encoding="utf-8") == "invalid json"


def test_presets_restore_effects_for_selected_group_only(application, tmp_path):
    from aesthetic_studio.project.models import TextOverlay
    from aesthetic_studio.text.hooks import Hook, HookLibrary

    path = tmp_path / "presets.json"
    hook = Hook("A hook")
    hook_effects = [
        TextEffectLayer("wobble", 0.2, enabled=False, radius=8),
        TextEffectLayer("soft-blur", 0.9, radius=14),
        TextEffectLayer("invert-brightness", 0.5),
    ]
    lyric_effects = [TextEffectLayer("drop-shadow", 0.4, radius=9)]
    library = HookLibrary([hook], [hook.hook_id], True, text_effect_layers=hook_effects)
    timeline = _timeline()
    timeline.text_overlays = [TextOverlay("Lyric", 1, 2)]
    timeline.text_effect_layers = lyric_effects
    panel = TextOverlayEditorPanel(style_presets_path=path)
    panel.set_timeline(timeline)
    panel.set_hook_library(library)
    panel.table.selectRow(1)
    panel.font_size.setValue(88)
    assert panel.save_text_preset("hook look")
    panel.table.selectRow(0)
    assert panel.save_text_preset("lyric look")

    restarted = TextOverlayEditorPanel(style_presets_path=path)
    restarted.set_timeline(_timeline())
    restarted.set_hook_library(HookLibrary([hook], [hook.hook_id], True))
    restarted.table.selectRow(0)
    changes = QSignalSpy(restarted.hook_effects_changed)
    # Simulate the synchronous library refresh in MainWindow.
    restarted.hook_effects_changed.connect(
        lambda layers: restarted.set_hook_library(restarted.hook_library)
    )
    assert restarted.apply_custom_preset("hook look")
    assert restarted.hook_library.text_effect_layers == hook_effects
    assert restarted.timeline.text_effect_layers == []
    assert restarted.font_size.value() == 88
    assert restarted.text.text() == hook.template
    assert restarted.hook_library.full_video
    assert changes.count() == 1

    # A preset can also be reused on the other group, with no side effect on hooks.
    restarted.table.clearSelection()
    restarted.text.setText("New lyric")
    assert restarted.apply_custom_preset("lyric look")
    assert restarted.timeline.text_effect_layers == lyric_effects
    assert restarted.hook_library.text_effect_layers == hook_effects
    assert restarted.text.text() == "New lyric"


def test_legacy_style_preset_leaves_existing_effects_unchanged(application, tmp_path):
    import json

    from aesthetic_studio.project.models import TextOverlay
    from aesthetic_studio.text.style_presets import style_values

    path = tmp_path / "presets.json"
    path.write_text(json.dumps({
        "version": 1, "presets": {"old": style_values(TextOverlay("", 0, 1, font_size=77))},
    }), encoding="utf-8")
    timeline = _timeline()
    timeline.text_effect_layers = [TextEffectLayer("soft-blur", 0.5)]
    panel = TextOverlayEditorPanel(style_presets_path=path)
    panel.set_timeline(timeline)
    assert panel.apply_custom_preset("old")
    assert panel.font_size.value() == 77
    assert panel.timeline.text_effect_layers == timeline.text_effect_layers
    assert panel.save_text_preset("new")
    assert json.loads(path.read_text(encoding="utf-8"))["version"] == 2
    assert json.loads(path.read_text(encoding="utf-8"))["presets"]["old"]["effects"] is None


def test_hook_effects_clear_outline_and_all_shadows_and_save_library(
    application, tmp_path, monkeypatch
):
    from dataclasses import replace

    from PySide6.QtWidgets import QDialog

    from aesthetic_studio.gui.hooks_panel import HookLibraryPanel
    from aesthetic_studio.project.models import TextOverlay
    from aesthetic_studio.text.hooks import Hook, HookLibrary

    hook = Hook("A hook")
    library = HookLibrary([hook], [hook.hook_id], True)
    library.style = replace(
        library.style, shadow_x=3, shadow_y=7, shadow_color="#112233"
    )
    library.text_effect_layers = [
        TextEffectLayer("drop-shadow", 0.6, radius=8),
        TextEffectLayer("soft-blur", 0.4),
        TextEffectLayer("drop-shadow", 0.2, radius=0),
    ]
    path = tmp_path / "hooks.json"
    library.save(path)
    hooks = HookLibraryPanel(path=path)
    panel = TextOverlayEditorPanel()
    timeline = _timeline()
    lyric = TextOverlay("Lyric", 0, 2, shadow_x=4, outline_width=3)
    timeline.text_overlays = [lyric]
    timeline.text_effect_layers = [TextEffectLayer("drop-shadow", 0.5)]
    panel.set_timeline(timeline)
    panel.set_hook_library(hooks.library)
    hooks.library_changed.connect(panel.set_hook_library)
    panel.hook_style_changed.connect(hooks.set_hook_style)
    panel.hook_effects_changed.connect(hooks.set_hook_effects)
    panel.table.selectRow(1)
    panel.font_size.setValue(111)  # Keep the draft when saving effects.

    def accept_effects(dialog):
        assert dialog.outline_width.value() == 2  # Existing default is visible.
        assert (dialog.shadow_x.value(), dialog.shadow_y.value()) == (3, 7)
        dialog.clear_shadow_button.click()
        assert dialog.style.outline_width == dialog.style.shadow_x == dialog.style.shadow_y == 0
        assert [layer.enabled for layer in dialog.layers] == [False, True, False]
        return QDialog.DialogCode.Accepted

    monkeypatch.setattr(EffectStackDialog, "exec", accept_effects)
    panel.edit_hook_effects()
    saved = HookLibrary.load(path)
    assert saved.style.outline_width == saved.style.shadow_x == saved.style.shadow_y == 0
    assert saved.style.shadow_color == "#112233"
    assert saved.style.font_size == 111
    assert [layer.enabled for layer in saved.text_effect_layers] == [False, True, False]
    assert panel.outline_width.value() == panel.shadow_x.value() == panel.shadow_y.value() == 0
    assert panel.commit_hook_style()
    assert HookLibrary.load(path).style == saved.style
    assert panel.timeline.text_overlays == [lyric]
    assert panel.timeline.text_effect_layers == timeline.text_effect_layers
    hooks.close()
    panel.close()


def test_hook_effects_cancel_leaves_outline_and_shadows_untouched(application, monkeypatch):
    from PySide6.QtWidgets import QDialog

    from aesthetic_studio.text.hooks import Hook, HookLibrary

    hook = Hook("A hook")
    library = HookLibrary([hook], [hook.hook_id], True)
    panel = TextOverlayEditorPanel()
    panel.set_timeline(_timeline())
    panel.set_hook_library(library)
    changes = QSignalSpy(panel.hook_style_changed)
    effects = QSignalSpy(panel.hook_effects_changed)

    def cancel(dialog):
        dialog.clear_shadow_button.click()
        return QDialog.DialogCode.Rejected

    monkeypatch.setattr(EffectStackDialog, "exec", cancel)
    panel.edit_hook_effects()
    assert panel.hook_library.style == library.style
    assert changes.count() == effects.count() == 0
    panel.close()
