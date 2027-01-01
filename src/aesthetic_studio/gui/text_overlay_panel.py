"""GUI editor for timed text overlays on the active timeline."""

from __future__ import annotations

import random
import re
from copy import deepcopy
from dataclasses import asdict, replace
from pathlib import Path

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QColor, QFontDatabase, QPixmap
from PySide6.QtWidgets import (
    QCheckBox,
    QColorDialog,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QDoubleSpinBox,
    QFormLayout,
    QGroupBox,
    QHBoxLayout,
    QInputDialog,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QScrollArea,
    QSpinBox,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from aesthetic_studio.gui.effects_dialog import EffectStackDialog, HookEffectStackDialog
from aesthetic_studio.gui.text_preview import TextOverlayPreview
from aesthetic_studio.project.models import (
    TextEffectLayer,
    TextOverlay,
    Timeline,
    TimelineItem,
    TimelineItemKind,
    TimelineValidationError,
)
from aesthetic_studio.text.hooks import HOOK_STYLE_ROW_ID, HookLibrary
from aesthetic_studio.text.style_presets import (
    DEFAULT_STYLE_PRESETS,
    apply_style,
    load_style_presets,
    save_style_presets,
    style_values,
)


class TextOverlayEditorPanel(QWidget):
    """Create, edit and preview timed text layers without changing source media."""

    timeline_changed = Signal(object)
    overlay_focus_requested = Signal(str)
    hook_style_changed = Signal(object)
    hook_effects_changed = Signal(object)

    def __init__(
        self,
        parent: QWidget | None = None,
        thumbnail_dir: str | Path = ".local/thumbnails",
        style_presets_path: str | Path = DEFAULT_STYLE_PRESETS,
    ) -> None:
        super().__init__(parent)
        self.timeline: Timeline | None = None
        self.hook_library: HookLibrary | None = None
        self.thumbnail_dir = Path(thumbnail_dir).expanduser()
        self._selected_overlay_id: str | None = None
        self.style_presets_path = Path(style_presets_path).expanduser()
        self.custom_presets: dict[str, dict] = {}
        self._preset_load_error: str | None = None
        try:
            self.custom_presets = load_style_presets(self.style_presets_path)
        except (OSError, ValueError, TypeError) as exc:
            self._preset_load_error = str(exc)
        self._build_layout()
        if self._preset_load_error:
            self.status.setText(f"Could not load custom presets: {self._preset_load_error}")
        self._connect_preview_inputs()

    def _build_layout(self) -> None:
        outer = QVBoxLayout(self)
        scroll = QScrollArea(self)
        scroll.setObjectName("textOverlayScrollArea")
        scroll.setWidgetResizable(True)
        content = QWidget(self)
        root = QVBoxLayout(content)
        outer.addWidget(scroll)
        scroll.setWidget(content)
        self.summary = QLabel("No active timeline", self)
        self.summary.setWordWrap(True)
        root.addWidget(self.summary)

        preview_toolbar = QHBoxLayout()
        preview_toolbar.addWidget(QLabel("Preview at", self))
        self.preview_time = self._time_spin()
        self.preview_time.setMaximumWidth(140)
        preview_toolbar.addWidget(self.preview_time)
        preview_toolbar.addStretch(1)
        root.addLayout(preview_toolbar)
        self.preview = TextOverlayPreview(self)
        root.addWidget(self.preview)

        self.table = QTableWidget(0, 5, self)
        self.table.setHorizontalHeaderLabels(
            ["Text", "Start (s)", "Duration (s)", "End (s)", "Layer"]
        )
        self.table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        self.table.setSelectionMode(QTableWidget.SelectionMode.SingleSelection)
        self.table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self.table.horizontalHeader().setStretchLastSection(True)
        self.table.itemSelectionChanged.connect(self._selection_changed)
        root.addWidget(self.table, 1)

        preset_row = QHBoxLayout()
        preset_row.addWidget(QLabel("Style preset", self))
        self.preset = QComboBox(self)
        self.preset.addItems(
            [
                "Centered title",
                "Lower third",
                "Top-left label",
                "Soft caption",
                "Brat-inspired",
                "Bold karaoke",
                "TikTok bold captions",
                "Minimal subtitles",
                "Retro monospace",
                "Kinetic word slam",
                "Editorial collage",
                "Dreamy scroll",
                "Depth focus",
            ]
        )
        self.builtin_preset_names = {
            self.preset.itemText(index).casefold() for index in range(self.preset.count())
        }
        for name in self.custom_presets:
            if name.casefold() not in self.builtin_preset_names:
                self.preset.addItem(name)
        preset_row.addWidget(self.preset, 1)
        self.apply_preset_button = QPushButton("Apply preset", self)
        self.apply_preset_button.clicked.connect(self.apply_text_preset)
        preset_row.addWidget(self.apply_preset_button)
        self.save_preset_button = QPushButton("Save as preset…", self)
        self.save_preset_button.setToolTip(
            "Save current formatting, animations and the selected group's effect stack. "
            "Select the Hook row to capture hook effects; otherwise captures animated text effects."
        )
        self.save_preset_button.clicked.connect(self.prompt_save_text_preset)
        preset_row.addWidget(self.save_preset_button)
        self.text_effects_button = QPushButton("Animated text effects…", self)
        self.text_effects_button.clicked.connect(self.edit_text_effects)
        preset_row.addWidget(self.text_effects_button)
        root.addLayout(preset_row)
        self.hook_effects_button = QPushButton("Hook text effects…", self)
        self.hook_effects_button.clicked.connect(self.edit_hook_effects)
        self.hook_effects_button.setEnabled(False)
        self.hook_effects_button.setToolTip(
            "Edit hook-specific effects plus the built-in outline and shadow offsets."
        )
        root.addWidget(self.hook_effects_button)

        form = QFormLayout()
        self.text = QLineEdit(self)
        self.text.setPlaceholderText("Artist name, track title or quote")
        form.addRow("Text", self.text)

        self.start = self._time_spin()
        form.addRow("Start", self.start)

        self.duration = self._time_spin()
        self.duration.setMinimum(0.001)
        form.addRow("Duration", self.duration)
        self.hook_timing_note = QLabel("", self)
        self.hook_timing_note.setWordWrap(True)
        self.hook_timing_note.hide()
        form.addRow(self.hook_timing_note)

        self.x = self._normalized_spin()
        self.x.setValue(0.5)
        form.addRow("Horizontal offset (0.5 = centered)", self.x)

        self.y = self._normalized_spin()
        self.y.setValue(0.5)
        form.addRow("Vertical offset (0.5 = centered)", self.y)
        self.vertical_alignment = QComboBox(self)
        self.vertical_alignment.addItem("Use vertical offset", "offset")
        self.vertical_alignment.addItem("Top of margin box", "top")
        self.vertical_alignment.addItem("Middle of margin box", "middle")
        self.vertical_alignment.addItem("Bottom of margin box", "bottom")
        form.addRow("Vertical alignment", self.vertical_alignment)

        self.font_family = QComboBox(self)
        self.font_family.addItem("System default", None)
        for family in sorted(QFontDatabase.families(), key=str.casefold):
            self.font_family.addItem(family, family)
        self.font_family.setCurrentIndex(0)
        form.addRow("Installed font", self.font_family)

        self.dynamic_font_size = QCheckBox("Fit text to the available area", self)
        form.addRow("Font sizing", self.dynamic_font_size)
        self.font_size = QSpinBox(self)
        self.font_size.setRange(1, 1000)
        self.font_size.setValue(200)
        form.addRow("Font size / maximum size", self.font_size)

        color_row = QHBoxLayout()
        self.color = QLineEdit("#FFFFFF", self)
        color_row.addWidget(self.color, 1)
        self.color_button = QPushButton("Choose…", self)
        self.color_button.clicked.connect(self.choose_color)
        color_row.addWidget(self.color_button)
        form.addRow("Color", color_row)

        self.opacity = self._normalized_spin()
        self.opacity.setValue(1.0)
        form.addRow("Opacity", self.opacity)

        self.fade_in = self._time_spin()
        form.addRow("Fade in", self.fade_in)

        self.fade_out = self._time_spin()
        form.addRow("Fade out", self.fade_out)

        self.animation_in = QComboBox(self)
        self.animation_in.addItems(
            [
                "none", "slide-left", "slide-right", "slide-up", "slide-down",
                "scale", "typewriter", "pop", "slam", "bounce", "drift-up",
                "drift-down", "focus",
            ]
        )
        form.addRow("Entrance animation", self.animation_in)
        self.animation_in_seconds = self._time_spin()
        self.animation_in_seconds.setValue(0.5)
        form.addRow("Entrance duration", self.animation_in_seconds)
        self.animation_out = QComboBox(self)
        self.animation_out.addItems(
            [
                "none", "slide-left", "slide-right", "slide-up", "slide-down",
                "scale", "pop", "slam", "bounce", "drift-up", "drift-down", "focus",
            ]
        )
        form.addRow("Exit animation", self.animation_out)
        self.animation_out_seconds = self._time_spin()
        self.animation_out_seconds.setValue(0.5)
        form.addRow("Exit duration", self.animation_out_seconds)
        self.animation_distance = QSpinBox(self)
        self.animation_distance.setRange(1, 1000)
        self.animation_distance.setValue(120)
        self.animation_distance.setSuffix(" px")
        form.addRow("Slide distance", self.animation_distance)
        self.animation_strength = QDoubleSpinBox(self)
        self.animation_strength.setRange(0.1, 2.0)
        self.animation_strength.setDecimals(2)
        self.animation_strength.setSingleStep(0.1)
        self.animation_strength.setValue(1.0)
        form.addRow("Animation intensity", self.animation_strength)

        self.alignment = QComboBox(self)
        self.alignment.addItems(["left", "center", "right", "justify"])
        self.alignment.setCurrentText("center")
        form.addRow("Alignment", self.alignment)

        margins_group = QGroupBox("Text box margins", self)
        margins_form = QFormLayout(margins_group)
        self.margin_left = self._margin_spin()
        self.margin_right = self._margin_spin()
        self.margin_top = self._margin_spin()
        self.margin_bottom = self._margin_spin()
        for margin in (self.margin_left, self.margin_right, self.margin_top, self.margin_bottom):
            margin.setValue(5.0)
        margins_form.addRow("Left", self.margin_left)
        margins_form.addRow("Right", self.margin_right)
        margins_form.addRow("Top", self.margin_top)
        margins_form.addRow("Bottom", self.margin_bottom)

        advanced_group = QGroupBox("Advanced styling", self)
        advanced_group.setCheckable(True)
        advanced_group.setChecked(False)
        advanced_form = QFormLayout(advanced_group)

        self.advanced_group = advanced_group
        self.outline_width = QSpinBox(self)
        self.outline_width.setRange(0, 20)
        self.outline_width.setSuffix(" px")
        advanced_form.addRow("Outline width (0 = off)", self.outline_width)

        self.outline_color = QLineEdit("#000000", self)
        advanced_form.addRow("Outline color", self.outline_color)

        self.shadow_x = QSpinBox(self)
        self.shadow_x.setRange(0, 50)
        self.shadow_x.setSuffix(" px")
        advanced_form.addRow("Shadow horizontal offset", self.shadow_x)

        self.shadow_y = QSpinBox(self)
        self.shadow_y.setRange(0, 50)
        self.shadow_y.setSuffix(" px")
        advanced_form.addRow("Shadow vertical offset", self.shadow_y)

        self.shadow_color = QLineEdit("#000000", self)
        advanced_form.addRow("Shadow color", self.shadow_color)

        self.box_enabled = QCheckBox("Show background box", self)
        advanced_form.addRow("Background", self.box_enabled)

        self.box_color = QLineEdit("#000000", self)
        advanced_form.addRow("Background color", self.box_color)

        self.box_opacity = self._normalized_spin()
        self.box_opacity.setValue(0.65)
        advanced_form.addRow("Background opacity", self.box_opacity)

        self.box_padding = QSpinBox(self)
        self.box_padding.setRange(0, 100)
        self.box_padding.setSuffix(" px")
        self.box_padding.setValue(12)
        advanced_form.addRow("Text box padding", self.box_padding)

        self.background_enabled = QCheckBox(
            "Use a full-frame background while this text is visible", self
        )
        advanced_form.addRow("Full-frame background", self.background_enabled)
        self.background_color = QLineEdit("#000000", self)
        advanced_form.addRow("Frame background color", self.background_color)
        self.background_opacity = self._normalized_spin()
        self.background_opacity.setValue(1.0)
        advanced_form.addRow("Frame background opacity", self.background_opacity)
        advanced_group.toggled.connect(self._refresh_preview)
        root.addLayout(form)
        root.addWidget(margins_group)
        root.addWidget(advanced_group)

        buttons = QHBoxLayout()
        self.add_button = QPushButton("Add text layer", self)
        self.add_button.clicked.connect(self.add_overlay)
        buttons.addWidget(self.add_button)
        self.update_button = QPushButton("Update selected", self)
        self.update_button.clicked.connect(self.update_overlay)
        self.update_button.setEnabled(False)
        buttons.addWidget(self.update_button)
        self.remove_button = QPushButton("Remove selected", self)
        self.remove_button.clicked.connect(self.remove_overlay)
        self.remove_button.setEnabled(False)
        buttons.addWidget(self.remove_button)
        self.clear_all_button = QPushButton("Remove all text", self)
        self.clear_all_button.clicked.connect(self.remove_all_overlays)
        self.clear_all_button.setEnabled(False)
        buttons.addWidget(self.clear_all_button)
        self.edit_all_button = QPushButton("Edit all text…", self)
        self.edit_all_button.clicked.connect(self.edit_all_texts)
        self.edit_all_button.setEnabled(False)
        buttons.addWidget(self.edit_all_button)
        self.apply_style_all_button = QPushButton("Apply current style to all", self)
        self.apply_style_all_button.clicked.connect(self.apply_current_style_to_all)
        self.apply_style_all_button.setEnabled(False)
        buttons.addWidget(self.apply_style_all_button)
        buttons.addStretch(1)
        root.addLayout(buttons)
        self.include_hook_style = QCheckBox("Include hook in Apply current style to all", self)
        self.include_hook_style.setChecked(False)
        self.include_hook_style.setEnabled(False)
        self.include_hook_style.toggled.connect(self._update_bulk_style_enabled)
        root.addWidget(self.include_hook_style)

        self.status = QLabel(
            "The preview follows the selected time and current form values. "
            "Video clips use cached thumbnails when available; playback is not included.",
            self,
        )
        self.status.setWordWrap(True)
        root.addWidget(self.status)

    @staticmethod
    def _time_spin() -> QDoubleSpinBox:
        spin = QDoubleSpinBox()
        spin.setRange(0, 86400)
        spin.setDecimals(3)
        spin.setSingleStep(0.25)
        spin.setSuffix(" s")
        return spin

    @staticmethod
    def _margin_spin() -> QDoubleSpinBox:
        spin = QDoubleSpinBox()
        spin.setRange(0, 45)
        spin.setDecimals(1)
        spin.setSingleStep(1)
        spin.setSuffix(" %")
        return spin

    @staticmethod
    def _normalized_spin() -> QDoubleSpinBox:
        spin = QDoubleSpinBox()
        spin.setRange(0, 1)
        spin.setDecimals(3)
        spin.setSingleStep(0.05)
        return spin

    def _connect_preview_inputs(self) -> None:
        self.preview_time.valueChanged.connect(self._refresh_preview)
        for widget, signal_name in (
            (self.text, "textChanged"),
            (self.font_family, "currentTextChanged"),
            (self.color, "textChanged"),
            (self.start, "valueChanged"),
            (self.duration, "valueChanged"),
            (self.x, "valueChanged"),
            (self.y, "valueChanged"),
            (self.font_size, "valueChanged"),
            (self.dynamic_font_size, "toggled"),
            (self.margin_left, "valueChanged"),
            (self.margin_right, "valueChanged"),
            (self.margin_top, "valueChanged"),
            (self.margin_bottom, "valueChanged"),
            (self.opacity, "valueChanged"),
            (self.fade_in, "valueChanged"),
            (self.fade_out, "valueChanged"),
            (self.animation_in, "currentTextChanged"),
            (self.animation_in_seconds, "valueChanged"),
            (self.animation_out, "currentTextChanged"),
            (self.animation_out_seconds, "valueChanged"),
            (self.animation_distance, "valueChanged"),
            (self.animation_strength, "valueChanged"),
            (self.alignment, "currentTextChanged"),
            (self.vertical_alignment, "currentIndexChanged"),
            (self.outline_width, "valueChanged"),
            (self.outline_color, "textChanged"),
            (self.shadow_x, "valueChanged"),
            (self.shadow_y, "valueChanged"),
            (self.shadow_color, "textChanged"),
            (self.box_enabled, "toggled"),
            (self.box_color, "textChanged"),
            (self.box_opacity, "valueChanged"),
            (self.box_padding, "valueChanged"),
            (self.background_enabled, "toggled"),
            (self.background_color, "textChanged"),
            (self.background_opacity, "valueChanged"),
        ):
            getattr(widget, signal_name).connect(self._refresh_preview)

    def apply_text_preset(self) -> None:
        """Apply a short-form lyric/caption treatment to the editable form."""
        presets = {
            "Centered title": {
                "x": 0.5, "y": 0.46, "font_size": 72,
                "color": "#FFFFFF", "opacity": 1.0, "alignment": "center",
            },
            "Lower third": {
                "x": 0.5, "y": 0.78, "font_size": 48,
                "color": "#FFFFFF", "opacity": 1.0, "alignment": "left",
            },
            "Top-left label": {
                "x": 0.5, "y": 0.5, "vertical_alignment": "top", "font_size": 36,
                "color": "#F2F2F2", "opacity": 0.95, "alignment": "left",
            },
            "Soft caption": {
                "x": 0.5, "y": 0.9, "font_size": 32,
                "color": "#E6E6E6", "opacity": 0.85, "alignment": "center",
            },
            "Brat-inspired": {
                "x": 0.5, "y": 0.48, "font_size": 64,
                "color": "#111111", "opacity": 1.0, "alignment": "center",
            },
            "Bold karaoke": {
                "x": 0.5, "y": 0.72, "font_size": 66,
                "color": "#FFFFFF", "opacity": 1.0, "alignment": "center",
            },
            "TikTok bold captions": {
                "x": 0.5, "y": 0.76, "font_size": 60,
                "color": "#FFFFFF", "opacity": 1.0, "alignment": "center",
            },
            "Minimal subtitles": {
                "x": 0.5, "y": 0.86, "font_size": 40,
                "color": "#FFFFFF", "opacity": 1.0, "alignment": "center",
            },
            "Retro monospace": {
                "x": 0.5, "y": 0.5, "vertical_alignment": "top", "font_size": 42,
                "color": "#A8FF60", "opacity": 1.0, "alignment": "left",
            },
            "Kinetic word slam": {
                "x": 0.5, "y": 0.48, "font_size": 78,
                "color": "#FFFFFF", "opacity": 1.0, "alignment": "center",
            },
            "Editorial collage": {
                "x": 0.5, "y": 0.5, "vertical_alignment": "top", "font_size": 66,
                "color": "#F7EBD8", "opacity": 1.0, "alignment": "left",
            },
            "Dreamy scroll": {
                "x": 0.5, "y": 0.72, "font_size": 42,
                "color": "#E8E4F0", "opacity": 0.92, "alignment": "center",
            },
            "Depth focus": {
                "x": 0.5, "y": 0.48, "font_size": 68,
                "color": "#FFFFFF", "opacity": 1.0, "alignment": "center",
            },
        }
        name = self.preset.currentText()
        if name in self.custom_presets and name.casefold() not in self.builtin_preset_names:
            self.apply_custom_preset(name)
            return
        values = presets[name]
        self.x.setValue(values["x"])
        self.y.setValue(values["y"])
        self.vertical_alignment.setCurrentIndex(
            max(0, self.vertical_alignment.findData(values.get("vertical_alignment", "offset")))
        )
        self.font_size.setValue(values["font_size"])
        self.color.setText(values["color"])
        self.opacity.setValue(values["opacity"])
        self.alignment.setCurrentText(values["alignment"])

        advanced = name in {
            "Brat-inspired", "Bold karaoke", "TikTok bold captions",
            "Minimal subtitles", "Retro monospace", "Kinetic word slam",
            "Editorial collage", "Dreamy scroll", "Depth focus",
        }
        self.advanced_group.setChecked(advanced)
        self.outline_width.setValue(0)
        self.shadow_x.setValue(0)
        self.shadow_y.setValue(0)
        self.box_enabled.setChecked(False)
        self.box_color.setText("#000000")
        self.box_opacity.setValue(0.65)
        self.box_padding.setValue(14)
        self.background_enabled.setChecked(False)
        self.background_color.setText("#000000")
        self.background_opacity.setValue(1.0)
        self.animation_in.setCurrentText("none")
        self.animation_out.setCurrentText("none")

        font_preferences: tuple[str, ...] = ()
        if name == "Brat-inspired":
            self.text.setText(self.text.text().lower())
            self.background_enabled.setChecked(True)
            self.background_color.setText("#B8F000")
            self.background_opacity.setValue(1.0)
            self.box_enabled.setChecked(False)
            font_preferences = ("Arial", "Helvetica", "Liberation Sans")
        elif name == "Bold karaoke":
            self.outline_width.setValue(4)
            self.outline_color.setText("#000000")
            self.shadow_x.setValue(2)
            self.shadow_y.setValue(3)
            self.animation_in.setCurrentText("scale")
            self.animation_in_seconds.setValue(min(0.3, max(0.001, self.duration.value())))
            font_preferences = ("Impact", "Arial Black", "DejaVu Sans")
        elif name == "TikTok bold captions":
            self.text.setText(self.text.text().upper())
            self.outline_width.setValue(5)
            self.outline_color.setText("#000000")
            self.shadow_x.setValue(2)
            self.shadow_y.setValue(3)
            font_preferences = ("Impact", "Arial Black", "DejaVu Sans")
        elif name == "Minimal subtitles":
            self.box_enabled.setChecked(True)
            self.box_color.setText("#000000")
            self.box_opacity.setValue(0.62)
            self.box_padding.setValue(12)
            font_preferences = ("Arial", "Helvetica", "DejaVu Sans")
        elif name == "Retro monospace":
            self.box_enabled.setChecked(True)
            self.box_color.setText("#050B05")
            self.box_opacity.setValue(0.82)
            self.box_padding.setValue(10)
            font_preferences = ("Consolas", "DejaVu Sans Mono", "Courier New")
        elif name == "Kinetic word slam":
            self.animation_in.setCurrentText("slam")
            self.animation_out.setCurrentText("focus")
            self.animation_strength.setValue(1.25)
            self.outline_width.setValue(2)
            self.outline_color.setText("#171717")
            font_preferences = ("Impact", "Arial Black", "DejaVu Sans")
        elif name == "Editorial collage":
            self.box_enabled.setChecked(True)
            self.box_color.setText("#352D36")
            self.box_opacity.setValue(0.88)
            self.box_padding.setValue(22)
            self.shadow_x.setValue(5)
            self.shadow_y.setValue(6)
            self.shadow_color.setText("#17131A")
            self.animation_in.setCurrentText("pop")
            self.animation_strength.setValue(0.9)
            font_preferences = ("Georgia", "Bodoni 72", "Liberation Serif")
        elif name == "Dreamy scroll":
            self.animation_in.setCurrentText("drift-up")
            self.animation_out.setCurrentText("drift-up")
            self.animation_distance.setValue(90)
            self.animation_strength.setValue(0.65)
            self.fade_in.setValue(min(0.5, self.duration.value() / 2))
            self.fade_out.setValue(min(0.7, self.duration.value() / 2))
            font_preferences = ("Georgia", "Palatino Linotype", "DejaVu Serif")
        elif name == "Depth focus":
            self.animation_in.setCurrentText("focus")
            self.animation_out.setCurrentText("focus")
            self.animation_strength.setValue(0.8)
            self.shadow_y.setValue(8)
            self.shadow_color.setText("#000000")
            font_preferences = ("Arial", "Helvetica", "DejaVu Sans")

        for family in font_preferences:
            if self.font_family.findText(family) >= 0:
                self.font_family.setCurrentText(family)
                break

        self.status.setText(
            "Style preset applied to the form. Add or update the text layer to save it."
        )
        self._refresh_preview()

    def prompt_save_text_preset(self) -> None:
        name, accepted = QInputDialog.getText(self, "Save text preset", "Preset name:")
        if not accepted:
            return
        name = name.strip()
        existing = next(
            (key for key in self.custom_presets if key.casefold() == name.casefold()), None,
        )
        if existing and QMessageBox.question(
            self, "Replace text preset?", f"Replace the existing preset '{existing}'?",
        ) != QMessageBox.StandardButton.Yes:
            return
        self.save_text_preset(name, overwrite=existing is not None)

    def save_text_preset(self, name: str, *, overwrite: bool = False) -> bool:
        name = name.strip()
        if not name or name.casefold() in self.builtin_preset_names:
            self.status.setText("Enter a new name different from the built-in presets.")
            return False
        if self._preset_load_error:
            self.status.setText("Custom preset file could not be read; refusing to overwrite it.")
            return False
        existing = next(
            (key for key in self.custom_presets if key.casefold() == name.casefold()), None,
        )
        if existing and not overwrite:
            self.status.setText("A preset with that name already exists.")
            return False
        draft = self._draft_overlay(style_only=True)
        if draft is None:
            self.status.setText("Enter valid text formatting before saving a preset.")
            return False
        name = existing or name
        is_hook = self._selected_overlay_id == HOOK_STYLE_ROW_ID and self.hook_library is not None
        effects = (
            self.hook_library.text_effect_layers if is_hook
            else self.timeline.text_effect_layers if self.timeline is not None else []
        )
        updated = {
            **self.custom_presets,
            name: {"style": style_values(draft), "effects": [asdict(layer) for layer in effects]},
        }
        try:
            save_style_presets(self.style_presets_path, updated)
        except (OSError, ValueError, TypeError) as exc:
            self.status.setText(f"Could not save text preset: {exc}")
            return False
        self.custom_presets = updated
        if self.preset.findText(name) < 0:
            self.preset.addItem(name)
        self.preset.setCurrentText(name)
        scope = "hook" if is_hook else "animated text"
        self.status.setText(f"Saved '{name}' with {len(effects)} {scope} effect(s).")
        return True

    def apply_custom_preset(self, name: str) -> bool:
        # Validate against the actual layer duration without changing its text or timing.
        duration = self.duration.value()
        if (
            self._selected_overlay_id == HOOK_STYLE_ROW_ID
            and self.hook_library is not None and self.hook_library.full_video
        ):
            duration = self.hook_library.style.duration_seconds
        try:
            target = TextOverlay(self.text.text(), self.start.value(), max(0.001, duration))
            preset = self.custom_presets[name]
            styled = apply_style(target, preset["style"])
            layers = (
                [TextEffectLayer(**effect) for effect in preset["effects"]]
                if preset["effects"] is not None else None
            )
        except (ValueError, TypeError, KeyError) as exc:
            self.status.setText(f"Could not apply text preset: {exc}")
            return False
        is_hook = self._selected_overlay_id == HOOK_STYLE_ROW_ID and self.hook_library is not None
        effect_note = "Legacy preset: existing effects unchanged."
        if layers is not None:
            # Effects are group-wide settings, just as in the effect-stack dialog.
            # Emit before restoring the form because hook-library updates can refresh the row.
            if is_hook:
                self.hook_library.text_effect_layers = layers
                self.hook_effects_changed.emit(layers)
                effect_note = f"Replaced hook effects ({len(layers)} layers)."
            elif self.timeline is not None:
                self.timeline = replace(self.timeline, text_effect_layers=layers)
                self.timeline_changed.emit(self.timeline)
                effect_note = f"Replaced animated text effects ({len(layers)} layers)."
            else:
                effect_note = "No active timeline; effects were not applied."
        self._load_style_into_form(styled)
        self.status.setText(
            f"Applied '{name}'. {effect_note} Update the selected layer or apply to all to save "
            "its formatting."
        )
        self._refresh_preview()
        return True

    def choose_color(self) -> None:
        """Open the native color dialog and update the draft color when accepted."""
        initial = QColor(self.color.text().strip())
        if not initial.isValid():
            initial = QColor("#FFFFFF")
        selected = QColorDialog.getColor(initial, self, "Choose text color")
        if selected.isValid():
            self.color.setText(selected.name().upper())

    def edit_text_effects(self) -> None:
        """Open the independent ordered text-effect stack editor."""
        if self.timeline is None:
            return
        choices = (
            ("Gaussian blur / glow", "soft-blur"),
            ("Drop shadow", "drop-shadow"),
            ("Invert colours from footage", "invert-colors"),
            ("Invert brightness from footage", "invert-brightness"),
            ("Wobble", "wobble"),
        )
        dialog = EffectStackDialog(
            "Text effects", TextEffectLayer, choices,
            self.timeline.text_effect_layers, self, radius_field="radius",
        )
        if dialog.exec() == QDialog.DialogCode.Accepted:
            self.timeline = replace(self.timeline, text_effect_layers=dialog.layers)
            self.timeline_changed.emit(self.timeline)
            self.status.setText(
                f"Saved {len(dialog.layers)} text effect layer(s). "
                "Effects apply only to animated/ordinary text, not hooks."
            )
            self._refresh_preview()

    def edit_hook_effects(self) -> None:
        if self.hook_library is None:
            return
        choices = (
            ("Gaussian blur / glow", "soft-blur"),
            ("Drop shadow", "drop-shadow"),
            ("Invert colours from footage", "invert-colors"),
            ("Invert brightness from footage", "invert-brightness"),
            ("Wobble", "wobble"),
        )
        style = self.hook_library.style
        if self._selected_overlay_id == HOOK_STYLE_ROW_ID:
            draft = self._draft_overlay()
            if draft is None:
                self.status.setText("Enter valid hook styling before editing effects.")
                return
            style = replace(draft, text="", overlay_id=style.overlay_id)
        dialog = HookEffectStackDialog(
            "Hook text effects", TextEffectLayer, choices,
            self.hook_library.text_effect_layers, style, self,
        )
        if dialog.exec() == QDialog.DialogCode.Accepted:
            updated_style = dialog.style
            if updated_style != self.hook_library.style:
                self.hook_library.style = updated_style
                self.hook_style_changed.emit(updated_style)
            self.hook_library.text_effect_layers = dialog.layers
            self.hook_effects_changed.emit(dialog.layers)
            if self._selected_overlay_id == HOOK_STYLE_ROW_ID:
                self._load_style_into_form(updated_style)
            self.status.setText("Saved hook outline, shadow and effects separately from lyrics.")
            self._refresh_preview()

    def set_hook_library(self, library: HookLibrary) -> None:
        selected = self._selected_overlay_id
        self.hook_library = deepcopy(library)
        self.hook_effects_button.setEnabled(True)
        self.include_hook_style.setEnabled(bool(library.selected))
        if not library.selected:
            self.include_hook_style.setChecked(False)
        if self.timeline is not None:
            self._populate()
            if selected and self.select_overlay(selected):
                return
            self._selection_changed()

    def _hook_overlay(self, *, effective: bool = False) -> TextOverlay | None:
        """One representative editor row for the shared hook style, never a project layer."""
        if self.hook_library is None or not self.hook_library.selected:
            return None
        hook = self.hook_library.selected[0]
        try:
            sample = self.hook_library.resolve_hook(hook, random.Random(0))
        except ValueError:
            sample = hook.template
        # A long resolved hook must not prevent the editor from opening so the
        # user can change its animation. The renderer still validates full text.
        if self.hook_library.style.animation_in == "typewriter" and len(sample) > 200:
            sample = sample[:199] + "…"
        overlay = replace(self.hook_library.style, text=sample, overlay_id=HOOK_STYLE_ROW_ID)
        if effective:
            return self.hook_library.effective_overlay(overlay, self._visual_duration()) or overlay
        return overlay

    def _update_bulk_style_enabled(self, *_args) -> None:
        self.apply_style_all_button.setEnabled(bool(
            self.timeline and self.timeline.text_overlays
            or self.include_hook_style.isChecked() and self._hook_overlay() is not None
        ))

    def set_timeline(self, timeline: Timeline) -> None:
        """Attach a project and refresh the list of text layers."""
        self.timeline = timeline
        self._selected_overlay_id = None
        self._populate()
        self._selection_changed()
        has_visuals = bool(timeline.items)
        self.add_button.setEnabled(has_visuals)
        self.edit_all_button.setEnabled(bool(timeline.text_overlays))
        self._update_bulk_style_enabled()
        self.clear_all_button.setEnabled(bool(timeline.text_overlays))
        self.preview_time.setMaximum(self._visual_duration())
        if has_visuals:
            self.duration.setValue(min(3.0, self._visual_duration()))
            self.status.setText(
                "The preview follows the selected time and current form values. "
                "Video clips use cached thumbnails when available; playback is not included."
            )
        else:
            self.status.setText("Generate or open a project with visual clips to add text.")
        self._refresh_preview()

    def _visual_duration(self) -> float:
        if self.timeline is None:
            return 0.0
        return max((item.end_seconds for item in self.timeline.items), default=0.0)

    def _populate(self) -> None:
        self.table.blockSignals(True)
        self.table.setRowCount(0)
        if self.timeline is None:
            self.summary.setText("No active timeline")
        else:
            self.summary.setText(
                f"{self.timeline.name} · {len(self.timeline.text_overlays)} text layer(s) · "
                f"{self._visual_duration():.2f} s visual duration"
            )
            hook_overlay = self._hook_overlay(effective=True)
            overlays = [*self.timeline.text_overlays]
            if hook_overlay is not None:
                overlays.append(hook_overlay)
            for overlay in overlays:
                is_hook = overlay.overlay_id == HOOK_STYLE_ROW_ID
                row = self.table.rowCount()
                self.table.insertRow(row)
                values = (
                    overlay.text.replace("\n", " ↵ "),
                    f"{overlay.start_seconds:.3f}",
                    f"{overlay.duration_seconds:.3f}",
                    f"{overlay.end_seconds:.3f}",
                    ("Hook (shared style)" if is_hook else "Animated text"),
                )
                for column, value in enumerate(values):
                    cell = QTableWidgetItem(value)
                    if column == 0:
                        cell.setData(Qt.ItemDataRole.UserRole, overlay.overlay_id)
                    if is_hook:
                        font = cell.font()
                        font.setBold(True)
                        cell.setFont(font)
                        cell.setToolTip("Representative hook sample; edit hook templates in Hooks.")
                    self.table.setItem(row, column, cell)
        self.table.resizeColumnsToContents()
        self.table.blockSignals(False)
        has_overlays = bool(self.timeline and self.timeline.text_overlays)
        self.edit_all_button.setEnabled(has_overlays)
        self._update_bulk_style_enabled()
        self.clear_all_button.setEnabled(has_overlays)

    def edit_all_texts(self) -> None:
        """Open a table editor for changing every overlay's text in one pass."""
        if self.timeline is None or not self.timeline.text_overlays:
            self.status.setText("There are no text layers to edit.")
            return

        dialog = QDialog(self)
        dialog.setWindowTitle("Edit all text layers")
        dialog.resize(760, 560)
        layout = QVBoxLayout(dialog)
        instructions = QLabel(
            "Edit the text column for each layer. Timing, position, style and animation "
            "remain unchanged. Changes are applied together when you choose Apply.",
            dialog,
        )
        instructions.setWordWrap(True)
        layout.addWidget(instructions)

        editor = QTableWidget(len(self.timeline.text_overlays), 2, dialog)
        editor.setHorizontalHeaderLabels(["Timing", "Text"])
        editor.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        editor.horizontalHeader().setStretchLastSection(True)
        for row, overlay in enumerate(self.timeline.text_overlays):
            timing = QTableWidgetItem(
                f"{overlay.start_seconds:.3f}–{overlay.end_seconds:.3f} s"
            )
            timing.setFlags(timing.flags() & ~Qt.ItemFlag.ItemIsEditable)
            editor.setItem(row, 0, timing)
            text_item = QTableWidgetItem(overlay.text)
            text_item.setData(Qt.ItemDataRole.UserRole, overlay.overlay_id)
            editor.setItem(row, 1, text_item)
        editor.setColumnWidth(0, 170)
        editor.resizeRowsToContents()
        layout.addWidget(editor, 1)

        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Cancel
            | QDialogButtonBox.StandardButton.Apply,
            parent=dialog,
        )
        apply_button = buttons.button(QDialogButtonBox.StandardButton.Apply)
        if apply_button is not None:
            apply_button.clicked.connect(dialog.accept)
        buttons.rejected.connect(dialog.reject)
        layout.addWidget(buttons)

        if dialog.exec() != QDialog.DialogCode.Accepted:
            return

        texts = [editor.item(row, 1).text() for row in range(editor.rowCount())]
        self.apply_bulk_texts(texts)

    def apply_current_style_to_all(self) -> bool:
        """Apply the current editor formatting to every overlay, preserving text and timing."""
        include_hook = self.include_hook_style.isChecked() and self._hook_overlay() is not None
        if self.timeline is None or (not self.timeline.text_overlays and not include_hook):
            self.status.setText("There are no text layers to update.")
            return False
        draft = self._draft_overlay()
        if draft is None:
            self.status.setText("Enter valid text and timing before applying the style.")
            return False

        values = style_values(draft)
        selected_id = self._selected_overlay_id
        try:
            updated_overlays = [
                apply_style(overlay, values) for overlay in self.timeline.text_overlays
            ]
            hook_style = apply_style(self.hook_library.style, values) if include_hook else None
            updated = self._with_overlays(updated_overlays)
        except (TimelineValidationError, ValueError) as exc:
            self.status.setText(f"Could not apply style to all text layers: {exc}")
            return False

        self.timeline = updated
        self._populate()
        if selected_id is not None:
            self._select_overlay(selected_id)
        self.status.setText(
            f"Applied the current font, layout and styling to all "
            f"{len(updated_overlays)} text layer(s). Text and timing were preserved."
        )
        self.timeline_changed.emit(updated)
        if hook_style is not None:
            self.hook_library.style = hook_style
            self.hook_style_changed.emit(hook_style)
            self.status.setText("Applied style to animated text and the shared hook style.")
        return True

    def apply_bulk_texts(self, texts: list[str]) -> bool:
        """Apply one replacement string per overlay, preserving all other properties."""
        if self.timeline is None:
            return False
        overlays = self.timeline.text_overlays
        if len(texts) != len(overlays):
            self.status.setText(
                f"Expected {len(overlays)} text entries; received {len(texts)}."
            )
            return False
        if any(not text.strip() for text in texts):
            self.status.setText("Text entries cannot be empty.")
            return False

        selected_id = self._selected_overlay_id
        updated_overlays = [
            replace(overlay, text=text)
            for overlay, text in zip(overlays, texts, strict=True)
        ]
        try:
            updated = self._with_overlays(updated_overlays)
        except TimelineValidationError as exc:
            self.status.setText(f"Could not update text layers: {exc}")
            return False

        self.timeline = updated
        self._populate()
        if selected_id is not None:
            self._select_overlay(selected_id)
        self.status.setText(
            f"Updated text for all {len(updated_overlays)} layer(s). "
            "Timing and styling were preserved; save the project to keep the changes."
        )
        self.timeline_changed.emit(updated)
        return True

    def _selection_changed(self) -> None:
        rows = self.table.selectionModel().selectedRows()
        if not rows or self.timeline is None:
            self._selected_overlay_id = None
            self.text.setReadOnly(False)
            self.start.setEnabled(True)
            self.duration.setEnabled(True)
            self.hook_timing_note.hide()
            self.add_button.setEnabled(bool(self.timeline and self.timeline.items))
            self.update_button.setEnabled(False)
            self.update_button.setText("Update selected")
            self.remove_button.setEnabled(False)
            self._refresh_preview()
            return
        row = rows[0].row()
        overlay_id = self.table.item(row, 0).data(Qt.ItemDataRole.UserRole)
        is_hook = overlay_id == HOOK_STYLE_ROW_ID
        overlay = self._hook_overlay() if is_hook else next(
            (item for item in self.timeline.text_overlays if item.overlay_id == overlay_id),
            None,
        )
        if overlay is None:
            return
        self._selected_overlay_id = overlay_id
        if not is_hook:
            self.overlay_focus_requested.emit(overlay_id)
        self.text.setReadOnly(is_hook)
        full_hook = is_hook and self.hook_library is not None and self.hook_library.full_video
        self.start.setEnabled(not full_hook)
        self.duration.setEnabled(not full_hook)
        self.hook_timing_note.setVisible(is_hook)
        if full_hook:
            self.hook_timing_note.setText(
                f"Full video: 0–{self._visual_duration():.3f} s. "
                "For custom timing, uncheck Full video in Hooks."
            )
        elif is_hook:
            self.hook_timing_note.setText("Custom hook timing (configured in Hooks).")
        if is_hook and self.hook_library is not None and not self.hook_library.enabled:
            self.hook_timing_note.setText(
                self.hook_timing_note.text()
                + " Hooks are disabled for rendering; enable them in Hooks or Render."
            )
        self.add_button.setEnabled(not is_hook and bool(self.timeline.items))
        self.text.setText(overlay.text)
        self.start.setValue(0 if full_hook else overlay.start_seconds)
        self.duration.setValue(self._visual_duration() if full_hook else overlay.duration_seconds)
        self._load_style_into_form(overlay)
        self.preview_time.setValue(0 if full_hook else overlay.start_seconds)
        self.update_button.setText("Save hook style" if is_hook else "Update selected")
        self.update_button.setEnabled(True)
        self.remove_button.setEnabled(not is_hook)
        self._refresh_preview()

    def _load_style_into_form(self, overlay: TextOverlay) -> None:
        """Load formatting only; content, layer selection and timing stay untouched."""
        self.x.setValue(overlay.x)
        self.y.setValue(overlay.y)
        font_index = self.font_family.findText(overlay.font_family or "System default")
        if font_index < 0 and overlay.font_family:
            self.font_family.addItem(overlay.font_family, overlay.font_family)
            font_index = self.font_family.findText(overlay.font_family)
        self.font_family.setCurrentIndex(max(0, font_index))
        self.font_size.setValue(overlay.font_size)
        self.dynamic_font_size.setChecked(overlay.dynamic_font_size)
        self.margin_left.setValue(overlay.margin_left * 100)
        self.margin_right.setValue(overlay.margin_right * 100)
        self.margin_top.setValue(overlay.margin_top * 100)
        self.margin_bottom.setValue(overlay.margin_bottom * 100)
        self.color.setText(overlay.color)
        self.opacity.setValue(overlay.opacity)
        self.fade_in.setValue(overlay.fade_in_seconds)
        self.fade_out.setValue(overlay.fade_out_seconds)
        self.animation_in.setCurrentText(overlay.animation_in)
        self.animation_in_seconds.setValue(overlay.animation_in_seconds)
        self.animation_out.setCurrentText(overlay.animation_out)
        self.animation_out_seconds.setValue(overlay.animation_out_seconds)
        self.animation_distance.setValue(overlay.animation_distance)
        self.animation_strength.setValue(overlay.animation_strength)
        self.alignment.setCurrentText(overlay.alignment)
        vertical_index = self.vertical_alignment.findData(overlay.vertical_alignment)
        self.vertical_alignment.setCurrentIndex(max(0, vertical_index))
        self.advanced_group.setChecked(
            bool(
                overlay.outline_width
                or overlay.shadow_x
                or overlay.shadow_y
                or overlay.shadow_color.upper() != "#000000"
                or overlay.outline_color.upper() != "#000000"
                or overlay.box_enabled
                or overlay.background_enabled
            )
        )
        self.outline_width.setValue(overlay.outline_width)
        self.outline_color.setText(overlay.outline_color)
        self.shadow_x.setValue(overlay.shadow_x)
        self.shadow_y.setValue(overlay.shadow_y)
        self.shadow_color.setText(overlay.shadow_color)
        self.box_enabled.setChecked(overlay.box_enabled)
        self.box_color.setText(overlay.box_color)
        self.box_opacity.setValue(overlay.box_opacity)
        self.box_padding.setValue(overlay.box_padding)
        self.background_enabled.setChecked(overlay.background_enabled)
        self.background_color.setText(overlay.background_color)
        self.background_opacity.setValue(overlay.background_opacity)

    def _style_values(self) -> dict[str, object]:
        """Return optional style settings, or neutral defaults when disabled."""
        if not self.advanced_group.isChecked():
            return {}
        return {
            "outline_width": self.outline_width.value(),
            "outline_color": self.outline_color.text().strip(),
            "shadow_x": self.shadow_x.value(),
            "shadow_y": self.shadow_y.value(),
            "shadow_color": self.shadow_color.text().strip(),
            "box_enabled": self.box_enabled.isChecked(),
            "box_color": self.box_color.text().strip(),
            "box_opacity": self.box_opacity.value(),
            "box_padding": self.box_padding.value(),
            "background_enabled": self.background_enabled.isChecked(),
            "background_color": self.background_color.text().strip(),
            "background_opacity": self.background_opacity.value(),
        }

    def _draft_overlay(self, *, style_only: bool = False) -> TextOverlay | None:
        if not style_only and (not self.text.text().strip() or self.duration.value() <= 0):
            return None
        # Full-video mode displays the effective timing but retains the saved
        # custom duration/start for when the user switches back.
        full_hook = (
            self._selected_overlay_id == HOOK_STYLE_ROW_ID
            and self.hook_library is not None
            and self.hook_library.full_video
        )
        start = self.hook_library.style.start_seconds if full_hook else self.start.value()
        duration = self.hook_library.style.duration_seconds if full_hook else self.duration.value()
        if style_only:
            duration = max(
                1.0, self.fade_in.value() + self.fade_out.value(),
                self.animation_in_seconds.value(), self.animation_out_seconds.value(),
            )
        try:
            return TextOverlay(
                text="" if style_only else self.text.text(),
                **({"overlay_id": HOOK_STYLE_ROW_ID}
                   if self._selected_overlay_id == HOOK_STYLE_ROW_ID else {}),
                start_seconds=start,
                duration_seconds=duration,
                x=self.x.value(),
                y=self.y.value(),
                font_family=self.font_family.currentData(),
                font_size=self.font_size.value(),
                dynamic_font_size=self.dynamic_font_size.isChecked(),
                margin_left=self.margin_left.value() / 100,
                margin_right=self.margin_right.value() / 100,
                margin_top=self.margin_top.value() / 100,
                margin_bottom=self.margin_bottom.value() / 100,
                color=self.color.text().strip() or "#FFFFFF",
                opacity=self.opacity.value(),
                fade_in_seconds=self.fade_in.value(),
                fade_out_seconds=self.fade_out.value(),
                animation_in=self.animation_in.currentText(),
                animation_out=self.animation_out.currentText(),
                animation_in_seconds=self.animation_in_seconds.value(),
                animation_out_seconds=self.animation_out_seconds.value(),
                animation_distance=self.animation_distance.value(),
                animation_strength=self.animation_strength.value(),
                alignment=self.alignment.currentText(),
                vertical_alignment=self.vertical_alignment.currentData(),
                **self._style_values(),
            )
        except (TimelineValidationError, ValueError):
            return None

    def _preview_frame(self, item: TimelineItem) -> tuple[QPixmap, str]:
        source = Path(item.source_path).expanduser()
        if item.kind is TimelineItemKind.IMAGE:
            pixmap = QPixmap(str(source))
            return pixmap, source.name if not pixmap.isNull() else "Image preview unavailable"
        if item.asset_id:
            safe_id = re.sub(r"[^A-Za-z0-9._-]", "_", item.asset_id)
            thumbnail = self.thumbnail_dir / f"{safe_id}_320x320.jpg"
            pixmap = QPixmap(str(thumbnail))
            if not pixmap.isNull():
                return pixmap, f"{source.name} · cached video thumbnail"
        return QPixmap(), f"{source.name} · video thumbnail unavailable"

    def _refresh_preview(self, *_args: object) -> None:
        if self.timeline is None or not self.timeline.items:
            self.preview.set_scene(
                width=1920,
                height=1080,
                pixmap=None,
                source_path=None,
                source_label="No visual timeline loaded",
                overlay=None,
            )
            return
        timestamp = self.preview_time.value()
        item = next(
            (
                clip
                for clip in self.timeline.items
                if clip.start_seconds <= timestamp < clip.end_seconds
            ),
            self.timeline.items[-1],
        )
        pixmap, label = self._preview_frame(item)
        overlay = self._draft_overlay()
        if (
            overlay is not None
            and self._selected_overlay_id == HOOK_STYLE_ROW_ID
            and self.hook_library is not None
        ):
            overlay = self.hook_library.effective_overlay(overlay, self._visual_duration())
        if overlay is not None and not (
            overlay.start_seconds <= timestamp < overlay.end_seconds
        ):
            overlay = None
        self.preview.set_scene(
            width=self.timeline.width,
            height=self.timeline.height,
            pixmap=pixmap,
            source_path=item.source_path,
            source_label=label,
            overlay=overlay,
            timestamp_seconds=timestamp,
        )

    def _read_overlay(self, *, overlay_id: str | None = None) -> TextOverlay:
        text = self.text.text()
        if not text.strip():
            raise TimelineValidationError("Text content cannot be empty.")
        overlay = TextOverlay(
            text=text,
            start_seconds=self.start.value(),
            duration_seconds=self.duration.value(),
            x=self.x.value(),
            y=self.y.value(),
            font_family=self.font_family.currentData(),
            font_size=self.font_size.value(),
            dynamic_font_size=self.dynamic_font_size.isChecked(),
            margin_left=self.margin_left.value() / 100,
            margin_right=self.margin_right.value() / 100,
            margin_top=self.margin_top.value() / 100,
            margin_bottom=self.margin_bottom.value() / 100,
            color=self.color.text().strip(),
            opacity=self.opacity.value(),
            fade_in_seconds=self.fade_in.value(),
            fade_out_seconds=self.fade_out.value(),
            animation_in=self.animation_in.currentText(),
            animation_out=self.animation_out.currentText(),
            animation_in_seconds=self.animation_in_seconds.value(),
            animation_out_seconds=self.animation_out_seconds.value(),
            animation_distance=self.animation_distance.value(),
            animation_strength=self.animation_strength.value(),
            alignment=self.alignment.currentText(),
            vertical_alignment=self.vertical_alignment.currentData(),
            **self._style_values(),
            **({"overlay_id": overlay_id} if overlay_id else {}),
        )
        if overlay.end_seconds > self._visual_duration() + 1e-6:
            raise TimelineValidationError(
                "Text layer must end within the visual clip duration."
            )
        return overlay

    def _with_overlays(self, overlays: list[TextOverlay]) -> Timeline:
        if self.timeline is None:
            raise TimelineValidationError("No active timeline is loaded.")
        return replace(self.timeline, text_overlays=overlays)

    def add_overlay(self) -> None:
        """Append a new text layer from the current form values."""
        if self.timeline is None or not self.timeline.items:
            return
        try:
            overlay = self._read_overlay()
            updated = self._with_overlays([*self.timeline.text_overlays, overlay])
        except (TimelineValidationError, ValueError) as exc:
            self.status.setText(f"Could not add text layer: {exc}")
            return
        self.timeline = updated
        self._populate()
        self._select_overlay(overlay.overlay_id)
        self.status.setText("Text layer added. Save the project to keep this change.")
        self.timeline_changed.emit(updated)

    def commit_hook_style(self) -> bool:
        """Save the displayed hook draft before leaving the Text workspace."""
        if self._selected_overlay_id != HOOK_STYLE_ROW_ID:
            return True
        draft = self._draft_overlay()
        if draft is None or self.hook_library is None:
            self.status.setText("Enter valid hook timing and styling before leaving Text.")
            return False
        style = replace(draft, text="", overlay_id=self.hook_library.style.overlay_id)
        if style != self.hook_library.style:
            self.hook_library.style = style
            self.hook_style_changed.emit(style)
        self.status.setText("Saved shared hook style. Hook text is managed in Hooks.")
        return True

    def update_overlay(self) -> None:
        """Update the selected layer while preserving its stable identifier."""
        if self.timeline is None or self._selected_overlay_id is None:
            return
        if self._selected_overlay_id == HOOK_STYLE_ROW_ID:
            self.commit_hook_style()
            return
        try:
            overlay = self._read_overlay(overlay_id=self._selected_overlay_id)
            updated_overlays = [
                overlay if item.overlay_id == self._selected_overlay_id else item
                for item in self.timeline.text_overlays
            ]
            updated = self._with_overlays(updated_overlays)
        except (TimelineValidationError, ValueError) as exc:
            self.status.setText(f"Could not update text layer: {exc}")
            return
        self.timeline = updated
        self._populate()
        self._select_overlay(overlay.overlay_id)
        self.status.setText("Text layer updated. Save the project to keep this change.")
        self.timeline_changed.emit(updated)

    def remove_overlay(self) -> None:
        """Remove the selected text layer from the project."""
        if (self.timeline is None or self._selected_overlay_id is None
                or self._selected_overlay_id == HOOK_STYLE_ROW_ID):
            return
        updated_overlays = [
            item
            for item in self.timeline.text_overlays
            if item.overlay_id != self._selected_overlay_id
        ]
        updated = self._with_overlays(updated_overlays)
        self.timeline = updated
        self._selected_overlay_id = None
        self._populate()
        self._selection_changed()
        self.status.setText("Text layer removed. Save the project to keep this change.")
        self.timeline_changed.emit(updated)

    def remove_all_overlays(self) -> None:
        """Remove every text layer after explicit confirmation."""
        if self.timeline is None or not self.timeline.text_overlays:
            return

        answer = QMessageBox.question(
            self,
            "Remove all text layers?",
            (
                f"This will permanently remove all {len(self.timeline.text_overlays)} "
                "text layers from the current project. Footage, audio, timing and "
                "visual effects will remain unchanged. Continue?"
            ),
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if answer != QMessageBox.StandardButton.Yes:
            return

        updated = self._with_overlays([])
        self.timeline = updated
        self._selected_overlay_id = None
        self._populate()
        self.text.clear()
        self._selection_changed()
        self.status.setText(
            "All text layers removed. Save the project to keep this change."
        )
        self.timeline_changed.emit(updated)

    def select_overlay(self, overlay_id: str) -> bool:
        """Select an overlay by its stable ID, returning whether it was found."""
        for row in range(self.table.rowCount()):
            if self.table.item(row, 0).data(Qt.ItemDataRole.UserRole) == overlay_id:
                self.table.selectRow(row)
                self.table.scrollToItem(self.table.item(row, 0))
                return True
        return False

    def _select_overlay(self, overlay_id: str) -> None:
        for row in range(self.table.rowCount()):
            if self.table.item(row, 0).data(Qt.ItemDataRole.UserRole) == overlay_id:
                self.table.selectRow(row)
                return

