"""Dedicated hook library workspace, independent from lyric and text editing."""

from __future__ import annotations

import random
import re
from copy import deepcopy
from dataclasses import replace
from pathlib import Path
from typing import TYPE_CHECKING

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QFontDatabase
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QDoubleSpinBox,
    QFileDialog,
    QFormLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QScrollArea,
    QSpinBox,
    QVBoxLayout,
    QWidget,
)

from aesthetic_studio.text.hooks import (
    DEFAULT_VARIABLE_NAMES,
    MAX_CAPTION_HASHTAGS,
    Hook,
    HookLibrary,
    active_pool_values,
    get_default_hook_library_path,
    normalize_hashtags,
    normalize_variable_name,
    set_default_hook_library_path,
    suggested_caption,
    variable_names,
)

if TYPE_CHECKING:
    from aesthetic_studio.project.models import TextOverlay


class HookVariablesEditor(QDialog):
    """Edit a library's shared pools using individual, explicitly confirmed values."""

    def __init__(self, library: HookLibrary, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.variables = deepcopy(library.variables)
        self.variable_selections = deepcopy(library.variable_selections)
        self.referenced = {name for hook in library.hooks for name in hook.references}
        self.setWindowTitle("Hook variables")
        self.resize(690, 480)
        layout = QVBoxLayout(self)
        hint = QLabel(
            "Check the values to use when rendering. One checked value stays fixed; several "
            "are randomized. Add each new value separately; punctuation is preserved.",
            self,
        )
        hint.setWordWrap(True)
        layout.addWidget(hint)
        columns = QHBoxLayout()
        left = QVBoxLayout()
        left.addWidget(QLabel("Variables", self))
        self.pool_list = QListWidget(self)
        left.addWidget(self.pool_list, 1)
        self.name_input = QLineEdit(self)
        self.name_input.setPlaceholderText("Custom variable name")
        left.addWidget(self.name_input)
        self.add_pool_button = QPushButton("Create variable", self)
        self.add_pool_button.clicked.connect(self._add_pool)
        self.name_input.returnPressed.connect(self._add_pool)
        left.addWidget(self.add_pool_button)
        self.delete_pool_button = QPushButton("Delete custom variable", self)
        self.delete_pool_button.clicked.connect(self._delete_pool)
        left.addWidget(self.delete_pool_button)
        columns.addLayout(left, 1)
        right = QVBoxLayout()
        self.pool_label = QLabel("Confirmed values", self)
        right.addWidget(self.pool_label)
        self.value_list = QListWidget(self)
        self.value_list.itemDoubleClicked.connect(
            lambda item: self.value_input.setText(item.text())
        )
        right.addWidget(self.value_list, 1)
        selection_actions = QHBoxLayout()
        self.select_all_button = QPushButton("Select all", self)
        self.select_all_button.clicked.connect(self._select_all_values)
        selection_actions.addWidget(self.select_all_button)
        self.deselect_all_button = QPushButton("Deselect all", self)
        self.deselect_all_button.clicked.connect(self._deselect_all_values)
        selection_actions.addWidget(self.deselect_all_button)
        self.only_value_button = QPushButton("Only highlighted", self)
        self.only_value_button.setToolTip("Use only the currently highlighted value.")
        self.only_value_button.clicked.connect(self._select_only_value)
        selection_actions.addWidget(self.only_value_button)
        right.addLayout(selection_actions)
        self.value_input = QLineEdit(self)
        self.value_input.setPlaceholderText("One complete value, e.g. Tyler, The Creator")
        self.value_input.returnPressed.connect(self._add_value)
        right.addWidget(self.value_input)
        actions = QHBoxLayout()
        self.add_value_button = QPushButton("Add value", self)
        self.add_value_button.clicked.connect(self._add_value)
        actions.addWidget(self.add_value_button)
        self.replace_value_button = QPushButton("Replace selected", self)
        self.replace_value_button.clicked.connect(self._replace_value)
        actions.addWidget(self.replace_value_button)
        self.remove_value_button = QPushButton("Remove selected", self)
        self.remove_value_button.clicked.connect(self._remove_value)
        actions.addWidget(self.remove_value_button)
        right.addLayout(actions)
        columns.addLayout(right, 2)
        layout.addLayout(columns, 1)
        self.status = QLabel("", self)
        self.status.setWordWrap(True)
        self.status.setTextFormat(Qt.TextFormat.PlainText)
        layout.addWidget(self.status)
        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Save | QDialogButtonBox.StandardButton.Cancel, self
        )
        buttons.accepted.connect(self._save)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)
        for button in self.findChildren(QPushButton):
            button.setAutoDefault(False)
            button.setDefault(False)
        self.pool_list.currentItemChanged.connect(self._pool_changed)
        self.value_list.currentRowChanged.connect(self._update_actions)
        self.value_list.itemChanged.connect(self._toggle_value)
        self._refresh_pools()

    def _active_name(self) -> str | None:
        item = self.pool_list.currentItem()
        return item.data(Qt.ItemDataRole.UserRole) if item else None

    def _refresh_pools(self, selected: str | None = None) -> None:
        selected = selected or self._active_name()
        self.pool_list.blockSignals(True)
        self.pool_list.clear()
        selected_row = 0
        for row, name in enumerate(self.variables):
            item = QListWidgetItem(self._pool_text(name))
            item.setData(Qt.ItemDataRole.UserRole, name)
            self.pool_list.addItem(item)
            if name == selected:
                selected_row = row
        self.pool_list.setCurrentRow(selected_row)
        self.pool_list.blockSignals(False)
        self._show_values()

    def _pool_text(self, name: str) -> str:
        checked = active_pool_values(name, self.variables, self.variable_selections)
        return f"{name} ({len(checked)}/{len(self.variables[name])})"

    def _update_pool_count(self) -> None:
        name = self._active_name()
        if not name:
            self.pool_label.setText("Confirmed values")
            return
        self.pool_list.currentItem().setText(self._pool_text(name))
        count = len(active_pool_values(name, self.variables, self.variable_selections))
        self.pool_label.setText(
            f"[{name}] — {count}/{len(self.variables[name])} checked"
        )

    def _show_values(self, selected_row: int = -1) -> None:
        name = self._active_name()
        self.value_list.blockSignals(True)
        self.value_list.clear()
        if name:
            checked = set(active_pool_values(name, self.variables, self.variable_selections))
            for value in self.variables[name]:
                item = QListWidgetItem(value)
                item.setFlags(item.flags() | Qt.ItemFlag.ItemIsUserCheckable)
                item.setCheckState(
                    Qt.CheckState.Checked if value in checked else Qt.CheckState.Unchecked
                )
                self.value_list.addItem(item)
        self.value_list.setCurrentRow(selected_row)
        self.value_list.blockSignals(False)
        self._update_pool_count()
        self._update_actions()

    def _toggle_value(self, item: QListWidgetItem) -> None:
        name = self._active_name()
        if not name:
            return
        self.variable_selections[name] = [
            self.value_list.item(row).text()
            for row in range(self.value_list.count())
            if self.value_list.item(row).checkState() == Qt.CheckState.Checked
        ]
        self._update_pool_count()

    def _select_all_values(self) -> None:
        name = self._active_name()
        if name:
            # Remove the restriction so future confirmed values can participate too.
            self.variable_selections.pop(name, None)
            self._show_values(self.value_list.currentRow())

    def _deselect_all_values(self) -> None:
        name = self._active_name()
        if name:
            self.variable_selections[name] = []
            self._show_values(self.value_list.currentRow())

    def _select_only_value(self) -> None:
        name = self._active_name()
        row = self.value_list.currentRow()
        if name and row >= 0:
            self.variable_selections[name] = [self.variables[name][row]]
            self._show_values(row)

    def _pool_changed(self, *_args) -> None:
        if self.value_input.text().strip():
            self.status.setText("Unconfirmed text was not added.")
        self.value_input.clear()
        self._show_values()

    def _update_actions(self, *_args) -> None:
        name = self._active_name()
        self.delete_pool_button.setEnabled(
            bool(name and name not in DEFAULT_VARIABLE_NAMES and name not in self.referenced)
        )
        self.add_value_button.setEnabled(name is not None)
        selected = name is not None and self.value_list.currentRow() >= 0
        self.replace_value_button.setEnabled(selected)
        self.remove_value_button.setEnabled(selected)
        self.only_value_button.setEnabled(selected)
        self.select_all_button.setEnabled(bool(name and self.variables[name]))
        self.deselect_all_button.setEnabled(bool(name and self.variables[name]))

    def _add_pool(self) -> None:
        try:
            name = normalize_variable_name(self.name_input.text())
        except ValueError as exc:
            self.status.setText(str(exc))
            return
        if name in self.variables:
            self.status.setText(f"Variable [{name}] already exists.")
            return
        self.variables[name] = []
        self.name_input.clear()
        self.value_input.clear()
        self._refresh_pools(name)
        self.status.setText(f"Created [{name}]. Add its values individually.")

    def _delete_pool(self) -> None:
        name = self._active_name()
        if not name or name in DEFAULT_VARIABLE_NAMES or name in self.referenced:
            return
        answer = QMessageBox.question(self, "Delete variable?", f"Delete [{name}] and its values?")
        if answer != QMessageBox.StandardButton.Yes:
            return
        del self.variables[name]
        self.variable_selections.pop(name, None)
        self.value_input.clear()
        self._refresh_pools()
        self.status.setText(f"Deleted [{name}].")

    def _add_value(self) -> None:
        name = self._active_name()
        value = self.value_input.text().strip()
        if not name or not value:
            self.status.setText("Enter one non-empty value to add.")
            return
        if value in self.variables[name]:
            self.status.setText("That exact value is already confirmed.")
            return
        self.variables[name].append(value)
        self.value_input.clear()
        self._refresh_pools(name)
        self.status.setText(
            "Value added unchecked. Check it to include it in renders."
            if name in self.variable_selections else "Value added and checked."
        )

    def _replace_value(self) -> None:
        name = self._active_name()
        row = self.value_list.currentRow()
        value = self.value_input.text().strip()
        if not name or row < 0 or not value:
            self.status.setText("Select a value and enter its replacement.")
            return
        if value in self.variables[name] and value != self.variables[name][row]:
            self.status.setText("That exact value is already confirmed.")
            return
        old_value = self.variables[name][row]
        self.variables[name][row] = value
        if name in self.variable_selections:
            self.variable_selections[name] = [
                value if candidate == old_value else candidate
                for candidate in self.variable_selections[name]
            ]
        self.value_input.clear()
        self._refresh_pools(name)
        self.status.setText("Value replaced.")

    def _remove_value(self) -> None:
        name = self._active_name()
        row = self.value_list.currentRow()
        if name and row >= 0:
            removed = self.variables[name].pop(row)
            if name in self.variable_selections:
                self.variable_selections[name] = [
                    value for value in self.variable_selections[name] if value != removed
                ]
            self.value_input.clear()
            self._refresh_pools(name)
            self.status.setText("Value removed.")

    def _save(self) -> None:
        if self.value_input.text().strip() or self.name_input.text().strip():
            self.status.setText("Confirm or clear the unadded text before saving.")
            return
        self.accept()


class HookEditor(QDialog):
    def __init__(
        self, hook: Hook | None, parent: QWidget | None,
        variables: dict[str, list[str]] | None = None,
    ) -> None:
        super().__init__(parent)
        self.hook = hook
        self.variables = variables if variables is not None else {}
        self.result_hook: Hook | None = None
        self.setWindowTitle("Edit hook & caption" if hook else "New hook & caption")
        self.resize(600, 600)
        layout = QVBoxLayout(self)
        scroll = QScrollArea(self)
        scroll.setWidgetResizable(True)
        body = QWidget(scroll)
        form = QFormLayout(body)
        scroll.setWidget(body)
        layout.addWidget(scroll)
        self.template = QPlainTextEdit(hook.template if hook else "", body)
        self.template.setPlaceholderText("You might like my music if you like [similar artist]")
        self.template.setMaximumHeight(120)
        form.addRow("Hook text", self.template)
        hint = QLabel(
            "Use [variable name] to reference a shared pool. Add its values in Variables.", body
        )
        hint.setWordWrap(True)
        form.addRow(hint)
        insert_row = QHBoxLayout()
        self.variable_picker = QComboBox(body)
        for name in self.variables:
            self.variable_picker.addItem(f"[{name}]", name)
        insert_row.addWidget(self.variable_picker, 1)
        insert_button = QPushButton("Insert variable", body)
        insert_button.setEnabled(self.variable_picker.count() > 0)
        insert_button.clicked.connect(self._insert_variable)
        insert_row.addWidget(insert_button)
        insert_caption = QPushButton("Insert in caption", body)
        insert_caption.setEnabled(self.variable_picker.count() > 0)
        insert_caption.clicked.connect(self._insert_caption_variable)
        insert_row.addWidget(insert_caption)
        form.addRow(insert_row)
        self.reference_status = QLabel("", body)
        self.reference_status.setWordWrap(True)
        self.reference_status.setTextFormat(Qt.TextFormat.PlainText)
        form.addRow(self.reference_status)
        self.caption = QPlainTextEdit(hook.caption if hook else "", body)
        self.caption.setPlaceholderText("Leave blank for a matching automatic caption.")
        self.caption.setMaximumHeight(120)
        form.addRow("Caption template", self.caption)
        suggest = QPushButton("Suggest caption from hook", body)
        suggest.clicked.connect(lambda: self.caption.setPlainText(
            suggested_caption(self.template.toPlainText().strip(), self.metadata["category"].text())
        ))
        form.addRow(suggest)
        self.hashtags = QLineEdit(hook.hashtags if hook else "", body)
        self.hashtags.setPlaceholderText("#chillrap #newmusic")
        form.addRow("Hook-specific hashtags", self.hashtags)
        self.template.textChanged.connect(self._update_references)
        self.caption.textChanged.connect(self._update_references)
        self._update_references()
        self.metadata = {}
        for name in ("category", "mood", "platform", "tags"):
            control = QLineEdit(getattr(hook, name) if hook else "", body)
            self.metadata[name] = control
            form.addRow(name.title(), control)
        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Save | QDialogButtonBox.StandardButton.Cancel, self
        )
        buttons.accepted.connect(self._save)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

    def _insert_variable(self) -> None:
        name = self.variable_picker.currentData()
        if name:
            self.template.insertPlainText(f"[{name}]")
            self.template.setFocus()

    def _insert_caption_variable(self) -> None:
        name = self.variable_picker.currentData()
        if name:
            self.caption.insertPlainText(f"[{name}]")
            self.caption.setFocus()

    def _update_references(self) -> None:
        names = tuple(dict.fromkeys((
            *variable_names(self.template.toPlainText()),
            *variable_names(self.caption.toPlainText()),
        )))
        summary = [
            f"[{name}]: {len(self.variables.get(name, []))} checked"
            for name in names
        ]
        self.reference_status.setText(" · ".join(summary) if summary else "No variables referenced")

    def _save(self) -> None:
        values = {name: control.text().strip() for name, control in self.metadata.items()}
        try:
            self.result_hook = Hook(
                template=self.template.toPlainText().strip(), **values,
                caption=self.caption.toPlainText().strip(),
                hashtags=" ".join(normalize_hashtags(self.hashtags.text())),
                **({"hook_id": self.hook.hook_id} if self.hook else {}),
            )
        except ValueError as exc:
            QMessageBox.warning(self, "Invalid hook", str(exc))
            return
        self.accept()


class HookStyleEditor(QDialog):
    def __init__(self, style: TextOverlay, parent: QWidget, *, full_video: bool = True) -> None:
        super().__init__(parent)
        self.setWindowTitle("Hook appearance and timing")
        self.style = style
        layout = QFormLayout(self)
        self.numbers = {}
        for key, label, low, high, decimals in (
            ("start_seconds", "Start (seconds)", 0, 3600, 2),
            ("duration_seconds", "Duration (seconds)", 0.01, 3600, 2),
            ("x", "Horizontal position (0–1)", 0, 1, 2),
            ("y", "Vertical position (0–1)", 0, 1, 2),
            ("font_size", "Maximum font size (px)", 1, 1000, 0),
            ("opacity", "Opacity (0–1)", 0, 1, 2),
            ("outline_width", "Outline width (px; 0 = off)", 0, 20, 0),
            ("shadow_x", "Shadow horizontal offset (px)", 0, 50, 0),
            ("shadow_y", "Shadow vertical offset (px)", 0, 50, 0),
        ):
            control = QDoubleSpinBox(self) if decimals else QSpinBox(self)
            if decimals:
                control.setDecimals(decimals)
                control.setSingleStep(0.05)
            control.setRange(low, high)
            control.setValue(getattr(style, key))
            layout.addRow(label, control)
            self.numbers[key] = control
            if key in {"start_seconds", "duration_seconds"} and full_video:
                control.setEnabled(False)
                control.setToolTip("Turn off Full video in Hooks to set custom timing.")
        self.font = QComboBox(self)
        self.font.addItem("System default", None)
        for family in sorted(QFontDatabase.families(), key=str.casefold):
            self.font.addItem(family, family)
        if style.font_family and self.font.findData(style.font_family) < 0:
            self.font.addItem(style.font_family, style.font_family)
        self.font.setCurrentIndex(max(0, self.font.findData(style.font_family)))
        layout.addRow("Font", self.font)
        self.color = QLineEdit(style.color, self)
        layout.addRow("Text color (#RRGGBB)", self.color)
        self.outline = QLineEdit(style.outline_color, self)
        layout.addRow("Outline color (#RRGGBB)", self.outline)
        self.shadow = QLineEdit(style.shadow_color, self)
        layout.addRow("Shadow color (#RRGGBB)", self.shadow)
        self.alignment = QComboBox(self)
        self.alignment.addItems(["left", "center", "right", "justify"])
        self.alignment.setCurrentText(style.alignment)
        layout.addRow("Alignment", self.alignment)
        self.fit = QCheckBox("Fit to frame", self)
        self.fit.setChecked(style.dynamic_font_size)
        layout.addRow(self.fit)
        self.box = QCheckBox("Text background box", self)
        self.box.setChecked(style.box_enabled)
        layout.addRow(self.box)
        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Save | QDialogButtonBox.StandardButton.Cancel, self
        )
        buttons.accepted.connect(self._save)
        buttons.rejected.connect(self.reject)
        layout.addRow(buttons)

    def _save(self) -> None:
        try:
            if not all(re.fullmatch(r"#[0-9a-fA-F]{6}", control.text().strip())
                       for control in (self.color, self.outline, self.shadow)):
                raise ValueError("Colors must use #RRGGBB.")
            self.style = replace(
                self.style, **{key: control.value() for key, control in self.numbers.items()},
                font_family=self.font.currentData(), color=self.color.text().strip(),
                outline_color=self.outline.text().strip(), shadow_color=self.shadow.text().strip(),
                alignment=self.alignment.currentText(),
                dynamic_font_size=self.fit.isChecked(), box_enabled=self.box.isChecked(),
            )
        except ValueError as exc:
            QMessageBox.warning(self, "Invalid hook style", str(exc))
            return
        self.accept()


class HookLibraryPanel(QWidget):
    library_changed = Signal(object)

    def __init__(self, parent: QWidget | None = None,
                 path: str | Path | None = None) -> None:
        super().__init__(parent)
        self.path = (
            Path(path).expanduser() if path is not None else get_default_hook_library_path()
        )
        self.library = HookLibrary()
        self._refreshing = False
        layout = QVBoxLayout(self)
        toolbar = QHBoxLayout()
        for label, slot in (
            ("New hook", self._new), ("Import…", self._import),
            ("Open library…", self._open), ("Save library as…", self._save_as),
        ):
            button = QPushButton(label, self)
            button.clicked.connect(slot)
            if label == "Import…":
                button.setToolTip(
                    "Merge hooks and saved checkmarks into the current library."
                )
            elif label == "Open library…":
                button.setToolTip("Restore a complete library, including saved selections.")
            elif label == "Save library as…":
                button.setToolTip("Save a copy including checked hooks and variable selections.")
            toolbar.addWidget(button)
        self.default_library_button = QPushButton("Set as startup default", self)
        self.default_library_button.clicked.connect(self._set_current_library_as_default)
        toolbar.addWidget(self.default_library_button)
        self.starter_button = QPushButton("Add starter hooks", self)
        self.starter_button.clicked.connect(self._add_starter)
        toolbar.addWidget(self.starter_button)
        layout.addLayout(toolbar)
        self.enabled = QCheckBox("Include selected hooks in previews and renders", self)
        self.enabled.setToolTip(
            "Checked hooks are remembered in this library even when rendering is disabled."
        )
        self.enabled.toggled.connect(self._enable)
        configuration = QHBoxLayout()
        configuration.addWidget(self.enabled, 1)
        self.full_video = QCheckBox("Full video", self)
        self.full_video.setToolTip("Show the selected hook from the first to the last frame.")
        self.full_video.toggled.connect(self._set_full_video)
        configuration.addWidget(self.full_video)
        self.variables_button = QPushButton("Variables…", self)
        self.variables_button.clicked.connect(self._variables)
        configuration.addWidget(self.variables_button)
        self.hashtags_button = QPushButton("General hashtags…", self)
        self.hashtags_button.clicked.connect(self._hashtags)
        configuration.addWidget(self.hashtags_button)
        style_button = QPushButton("Appearance & timing…", self)
        style_button.clicked.connect(self._style)
        configuration.addWidget(style_button)
        layout.addLayout(configuration)
        self.search = QLineEdit(self)
        self.search.setPlaceholderText("Search text, tags, categories or variable values")
        self.search.textChanged.connect(self._populate)
        search_row = QHBoxLayout()
        search_row.addWidget(self.search, 1)
        self.ready_only = QCheckBox("Ready to render only", self)
        self.ready_only.setToolTip("Show only hooks whose variables have checked values.")
        self.ready_only.toggled.connect(self._populate)
        search_row.addWidget(self.ready_only)
        layout.addLayout(search_row)
        filters = QHBoxLayout()
        self.filters = {}
        for name in ("category", "mood", "platform"):
            combo = QComboBox(self)
            combo.currentIndexChanged.connect(self._populate)
            self.filters[name] = combo
            filters.addWidget(QLabel(name.title(), self))
            filters.addWidget(combo, 1)
        self.sort = QComboBox(self)
        self.sort.addItems(["Library order", "Text", "Category", "Mood", "Platform", "Tags"])
        self.sort.currentIndexChanged.connect(self._populate)
        filters.addWidget(QLabel("Sort", self))
        filters.addWidget(self.sort, 1)
        layout.addLayout(filters)
        self.list = QListWidget(self)
        self.list.itemChanged.connect(self._checked)
        self.list.itemDoubleClicked.connect(lambda _item: self._edit())
        layout.addWidget(self.list, 1)
        actions = QHBoxLayout()
        for label, slot in (
            ("Select visible", lambda: self._select_visible(True)),
            ("Deselect visible", lambda: self._select_visible(False)),
            ("Edit", self._edit), ("Delete", self._delete), ("Random sample", self._sample),
        ):
            button = QPushButton(label, self)
            button.clicked.connect(slot)
            actions.addWidget(button)
        layout.addLayout(actions)
        self.sample = QLabel("", self)
        self.sample.setWordWrap(True)
        self.sample.setTextFormat(Qt.TextFormat.PlainText)
        layout.addWidget(self.sample)
        self.status = QLabel("", self)
        self.status.setWordWrap(True)
        self.status.setTextFormat(Qt.TextFormat.PlainText)
        layout.addWidget(self.status)
        load_error = ""
        if self.path.exists():
            try:
                self.library = HookLibrary.load(self.path)
            except (OSError, ValueError, TypeError, KeyError) as exc:
                load_error = f"Could not load {self.path}: {exc}"
                # Do not silently overwrite an unreadable library.
                self.path = self.path.with_name("hook-library-recovery.json")
        else:
            try:
                self.library = HookLibrary.starter()
                self.library.save(self.path)
            except (OSError, ValueError, TypeError, KeyError) as exc:
                load_error = f"Could not initialize starter library: {exc}"
        self._refresh()
        if load_error:
            self._status(load_error)

    def _refresh(self) -> None:
        self._refreshing = True
        self.enabled.setChecked(self.library.enabled)
        self.full_video.setChecked(self.library.full_video)
        for name, combo in self.filters.items():
            previous = combo.currentData()
            combo.clear()
            combo.addItem("All", None)
            for value in sorted({getattr(hook, name) for hook in self.library.hooks},
                                key=str.casefold):
                combo.addItem(value or "Uncategorized", value)
            combo.setCurrentIndex(max(0, combo.findData(previous)))
        self._refreshing = False
        self._populate()
        self._sync_default_button()

    def _populate(self, *_args) -> None:
        if self._refreshing:
            return
        self._refreshing = True
        query = self.search.text().strip().casefold()
        active = self.library.active_variables
        hooks = [
            hook for hook in self.library.hooks
            if (not self.ready_only.isChecked()
                or not hook.missing_variables(active))
            and all(combo.currentData() is None or getattr(hook, key) == combo.currentData()
                   for key, combo in self.filters.items())
            and query in " ".join(
                [hook.template, hook.category, hook.mood, hook.platform, hook.tags]
                + [candidate for name in hook.references
                   for candidate in self.library.variables.get(name, [])]
            ).casefold()
        ]
        sort = self.sort.currentText().lower()
        if sort != "library order":
            key = "template" if sort == "text" else sort
            hooks.sort(key=lambda hook: getattr(hook, key).casefold())
        self.list.clear()
        for hook in hooks:
            metadata = " · ".join(
                filter(None, (hook.category, hook.mood, hook.platform, hook.tags))
            )
            missing = hook.missing_variables(active)
            if missing:
                warning = "Needs values checked: " + ", ".join(f"[{name}]" for name in missing)
                metadata = " · ".join(filter(None, (metadata, warning)))
            item = QListWidgetItem(hook.template + ("\n" + metadata if metadata else ""))
            item.setData(Qt.ItemDataRole.UserRole, hook.hook_id)
            item.setFlags(item.flags() | Qt.ItemFlag.ItemIsUserCheckable)
            item.setCheckState(Qt.CheckState.Checked if hook.hook_id in self.library.selected_ids
                               else Qt.CheckState.Unchecked)
            self.list.addItem(item)
        self._refreshing = False
        self._status()

    def _status(self, message: str = "") -> None:
        active = self.library.active_variables
        missing = dict.fromkeys(
            name for hook in self.library.selected
            for name in hook.missing_variables(active)
        )
        warnings = []
        if missing:
            warnings.append("Needs values checked: " + ", ".join(f"[{name}]" for name in missing))
        if message:
            warnings.append(message)
        if self.library.selected and not self.library.enabled:
            warnings.append("Selected hooks are disabled for rendering")
        self.status.setText(
            f"{len(self.library.hooks)} hooks · {len(self.library.selected)} selected · "
            f"{self.list.count()} visible | {self.path}"
            + (" — " + " · ".join(warnings) if warnings else "")
        )

    def _sync_default_button(self) -> None:
        is_default = self.path.resolve() == get_default_hook_library_path().resolve()
        self.default_library_button.setText(
            "Startup default" if is_default else "Set as startup default"
        )
        self.default_library_button.setEnabled(not is_default and self.path.is_file())

    def _set_current_library_as_default(self) -> None:
        try:
            set_default_hook_library_path(self.path)
        except (OSError, ValueError, TypeError, KeyError) as exc:
            self._status(f"Could not set default hook library: {exc}")
            return
        self._sync_default_button()
        self._status("This hook library will load automatically at startup.")

    def _set_full_video(self, enabled: bool) -> None:
        if not self._refreshing:
            self.library.full_video = enabled
            self._persist()

    def set_hooks_enabled(self, enabled: bool) -> None:
        """Synchronize the master render toggle from the Render workspace."""
        self.enabled.setChecked(enabled)

    def _persist(self) -> None:
        try:
            self.library.save(self.path)
        except (OSError, ValueError) as exc:
            self._status(f"Not saved: {exc}")
        else:
            self._status("Library and selection saved")
        self._sync_default_button()
        self.library_changed.emit(self.library)

    def _enable(self, enabled: bool) -> None:
        if not self._refreshing:
            self.library.enabled = enabled
            self._persist()

    def _checked(self, item: QListWidgetItem) -> None:
        if self._refreshing:
            return
        hook_id = item.data(Qt.ItemDataRole.UserRole)
        selected = set(self.library.selected_ids)
        if item.checkState() == Qt.CheckState.Checked:
            selected.add(hook_id)
        else:
            selected.discard(hook_id)
        self.library.selected_ids = [h.hook_id for h in self.library.hooks if h.hook_id in selected]
        self._persist()

    def _select_visible(self, checked: bool) -> None:
        visible = {self.list.item(i).data(Qt.ItemDataRole.UserRole)
                   for i in range(self.list.count())}
        selected = set(self.library.selected_ids)
        selected = selected | visible if checked else selected - visible
        self.library.selected_ids = [h.hook_id for h in self.library.hooks if h.hook_id in selected]
        self._populate()
        self._persist()

    def _current(self) -> Hook | None:
        item = self.list.currentItem()
        if item is None:
            return None
        hook_id = item.data(Qt.ItemDataRole.UserRole)
        return next((h for h in self.library.hooks if h.hook_id == hook_id), None)

    def _new(self) -> None:
        self._edit_hook(None)

    def _edit(self) -> None:
        hook = self._current()
        if hook is not None:
            self._edit_hook(hook)

    def _edit_hook(self, hook: Hook | None) -> None:
        dialog = HookEditor(hook, self, self.library.active_variables)
        if dialog.exec() != QDialog.DialogCode.Accepted or dialog.result_hook is None:
            return
        if hook is None:
            self.library.hooks.append(dialog.result_hook)
        else:
            self.library.hooks[self.library.hooks.index(hook)] = dialog.result_hook
        self.library.ensure_references()
        self._refresh()
        self._persist()

    def _delete(self) -> None:
        hook = self._current()
        if hook is None:
            return
        answer = QMessageBox.question(self, "Delete hook?", hook.template)
        if answer != QMessageBox.StandardButton.Yes:
            return
        self.library.hooks.remove(hook)
        if hook.hook_id in self.library.selected_ids:
            self.library.selected_ids.remove(hook.hook_id)
        self._refresh()
        self._persist()

    def _add_starter(self) -> None:
        try:
            count = self.library.add_starter_hooks()
        except (OSError, ValueError, TypeError, KeyError) as exc:
            QMessageBox.warning(self, "Could not load starter hooks", str(exc))
            return
        self._refresh()
        self._persist()
        self.sample.setText(f"Added {count} new starter hooks.")

    def _import(self) -> None:
        path, _ = QFileDialog.getOpenFileName(
            self, "Import hooks", "",
            "All hook files (*.json *.csv *.txt);;JSON (*.json);;CSV (*.csv);;Text (*.txt)",
        )
        if not path:
            return
        previous_checks = set(self.library.selected_ids)
        try:
            count = self.library.import_hooks(path)
        except (OSError, ValueError, TypeError, KeyError) as exc:
            QMessageBox.warning(self, "Could not import hooks", str(exc))
            return
        self._refresh()
        self._persist()
        restored = len(set(self.library.selected_ids) - previous_checks)
        self.sample.setText(
            f"Imported {count} new hooks; restored {restored} saved selections."
        )

    def _open(self) -> None:
        path, _ = QFileDialog.getOpenFileName(
            self, "Open hook library", "", "Hook library (*.json)"
        )
        if not path:
            return
        try:
            library = HookLibrary.load(path)
        except (OSError, ValueError, TypeError, KeyError) as exc:
            QMessageBox.warning(self, "Could not open library", str(exc))
            return
        self.path = Path(path)
        self.library = library
        self._refresh()
        self._status(f"Restored {len(self.library.selected)} saved selections")
        self.library_changed.emit(self.library)

    def _save_as(self) -> None:
        path, _ = QFileDialog.getSaveFileName(
            self, "Save hook library", str(self.path), "Hook library (*.json)"
        )
        if not path:
            return
        destination = Path(path)
        try:
            self.library.save(destination)
        except (OSError, ValueError) as exc:
            self._status(f"Not saved: {exc}")
            return
        self.path = destination
        self._sync_default_button()
        self._status("Library and selection saved")
        self.library_changed.emit(self.library)

    def _hashtags(self) -> None:
        dialog = QDialog(self)
        dialog.setWindowTitle("General hashtags")
        form = QFormLayout(dialog)
        suggestions = (
            "#newmusic", "#independentartist", "#musicdiscovery", "#originalmusic",
            "#chillbeats", "#lofi", "#chillrap", "#hiphop", "#instrumental", "#beats",
        )
        saved = normalize_hashtags(self.library.general_hashtags)
        saved_keys = {tag.casefold() for tag in saved}
        choices = QListWidget(dialog)
        for tag in suggestions:
            item = QListWidgetItem(tag)
            item.setFlags(item.flags() | Qt.ItemFlag.ItemIsUserCheckable)
            item.setCheckState(Qt.CheckState.Checked if tag.casefold() in saved_keys
                               else Qt.CheckState.Unchecked)
            choices.addItem(item)
        form.addRow("Choose fitting tags", choices)
        tags = QPlainTextEdit(
            " ".join(tag for tag in saved if tag.casefold() not in suggestions), dialog
        )
        tags.setPlaceholderText("#myartistname #mygenre")
        form.addRow("Additional hashtags", tags)
        limit = QSpinBox(dialog)
        limit.setRange(0, MAX_CAPTION_HASHTAGS)
        limit.setValue(self.library.hashtag_limit)
        form.addRow("Maximum per caption", limit)
        hint = QLabel(
            "Enter fitting tags separated by spaces or new lines. Hook-specific tags "
            "take priority; general tags fill remaining slots randomly. Zero disables tags.",
            dialog,
        )
        hint.setWordWrap(True)
        form.addRow(hint)
        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Save | QDialogButtonBox.StandardButton.Cancel,
            dialog,
        )
        buttons.accepted.connect(dialog.accept)
        buttons.rejected.connect(dialog.reject)
        form.addRow(buttons)
        if dialog.exec() == QDialog.DialogCode.Accepted:
            selected = [
                choices.item(i).text() for i in range(choices.count())
                if choices.item(i).checkState() == Qt.CheckState.Checked
            ]
            self.library.general_hashtags = " ".join(normalize_hashtags(
                " ".join([*selected, tags.toPlainText()])
            ))
            self.library.hashtag_limit = limit.value()
            self._persist()

    def _variables(self) -> None:
        dialog = HookVariablesEditor(self.library, self)
        if dialog.exec() == QDialog.DialogCode.Accepted:
            self.library.variables = dialog.variables
            self.library.variable_selections = dialog.variable_selections
            self.library.ensure_references()
            self._refresh()
            self._persist()

    def set_hook_style(self, style: TextOverlay) -> None:
        self.library.style = style
        self._persist()

    def set_hook_effects(self, layers: list) -> None:
        self.library.text_effect_layers = list(layers)
        self._persist()

    def _style(self) -> None:
        dialog = HookStyleEditor(self.library.style, self, full_video=self.library.full_video)
        if dialog.exec() == QDialog.DialogCode.Accepted:
            self.library.style = dialog.style
            self._persist()

    def _sample(self) -> None:
        pool = self.library.selected
        if not pool:
            self.sample.setText("Select at least one hook to see a random sample.")
            return
        rng = random.Random()
        try:
            post = rng.choice(pool).resolve_post(
                rng, self.library.active_variables,
                self.library.general_hashtags, self.library.hashtag_limit,
            )
            self.sample.setText(f"Hook: {post.text}\nCaption: {post.caption}")
        except ValueError as exc:
            self.sample.setText(str(exc))
