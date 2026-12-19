"""Dedicated hook library workspace, independent from lyric and text editing."""

from __future__ import annotations

import random
import re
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

from aesthetic_studio.text.hooks import DEFAULT_HOOK_LIBRARY, Hook, HookLibrary, slot_names

if TYPE_CHECKING:
    from aesthetic_studio.project.models import TextOverlay


class HookEditor(QDialog):
    def __init__(self, hook: Hook | None, parent: QWidget) -> None:
        super().__init__(parent)
        self.hook = hook
        self.result_hook: Hook | None = None
        self.setWindowTitle("Edit hook" if hook else "New hook")
        self.resize(560, 500)
        layout = QVBoxLayout(self)
        scroll = QScrollArea(self)
        scroll.setWidgetResizable(True)
        body = QWidget(scroll)
        form = QFormLayout(body)
        scroll.setWidget(body)
        layout.addWidget(scroll)
        self.template = QPlainTextEdit(hook.template if hook else "", body)
        self.template.setPlaceholderText("You might like my music if you like {artist}")
        self.template.setMaximumHeight(100)
        form.addRow("Hook text", self.template)
        hint = QLabel("Use {slot_name} for a random value. Enter one candidate per line.", body)
        hint.setWordWrap(True)
        form.addRow(hint)
        self.metadata = {}
        for name in ("category", "mood", "platform", "tags"):
            control = QLineEdit(getattr(hook, name) if hook else "", body)
            self.metadata[name] = control
            form.addRow(name.title(), control)
        self.slots_form = QFormLayout()
        form.addRow(self.slots_form)
        self.slot_fields: dict[str, QPlainTextEdit] = {}
        self.slot_cache = {
            name: "\n".join(values) for name, values in (hook.slots if hook else {}).items()
        }
        self.template.textChanged.connect(self._sync_slots)
        self._sync_slots()
        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Save | QDialogButtonBox.StandardButton.Cancel, self
        )
        buttons.accepted.connect(self._save)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

    def _sync_slots(self) -> None:
        names = slot_names(self.template.toPlainText())
        if tuple(self.slot_fields) == names:
            return
        self.slot_cache.update(
            {name: field.toPlainText() for name, field in self.slot_fields.items()}
        )
        while self.slots_form.rowCount():
            self.slots_form.removeRow(0)
        self.slot_fields.clear()
        for name in names:
            field = QPlainTextEdit(self.slot_cache.get(name, ""), self)
            field.setPlaceholderText("One possible value per line")
            field.setMaximumHeight(100)
            self.slots_form.addRow("{" + name + "}", field)
            self.slot_fields[name] = field

    def _save(self) -> None:
        values = {name: control.text().strip() for name, control in self.metadata.items()}
        slots = {
            name: [line.strip() for line in control.toPlainText().splitlines() if line.strip()]
            for name, control in self.slot_fields.items()
        }
        try:
            self.result_hook = Hook(
                template=self.template.toPlainText().strip(), slots=slots, **values,
                **({"hook_id": self.hook.hook_id} if self.hook else {}),
            )
        except ValueError as exc:
            QMessageBox.warning(self, "Invalid hook", str(exc))
            return
        self.accept()


class HookStyleEditor(QDialog):
    def __init__(self, style: TextOverlay, parent: QWidget) -> None:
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
            ("outline_width", "Outline width (px)", 0, 20, 0),
        ):
            control = QDoubleSpinBox(self) if decimals else QSpinBox(self)
            if decimals:
                control.setDecimals(decimals)
                control.setSingleStep(0.05)
            control.setRange(low, high)
            control.setValue(getattr(style, key))
            layout.addRow(label, control)
            self.numbers[key] = control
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
                       for control in (self.color, self.outline)):
                raise ValueError("Colors must use #RRGGBB.")
            self.style = replace(
                self.style, **{key: control.value() for key, control in self.numbers.items()},
                font_family=self.font.currentData(), color=self.color.text().strip(),
                outline_color=self.outline.text().strip(), alignment=self.alignment.currentText(),
                dynamic_font_size=self.fit.isChecked(), box_enabled=self.box.isChecked(),
            )
        except ValueError as exc:
            QMessageBox.warning(self, "Invalid hook style", str(exc))
            return
        self.accept()


class HookLibraryPanel(QWidget):
    library_changed = Signal(object)

    def __init__(self, parent: QWidget | None = None,
                 path: str | Path = DEFAULT_HOOK_LIBRARY) -> None:
        super().__init__(parent)
        self.path = Path(path)
        self.library = HookLibrary()
        self._refreshing = False
        layout = QVBoxLayout(self)
        toolbar = QHBoxLayout()
        for label, slot in (
            ("New hook", self._new), ("Import…", self._import),
            ("Open library…", self._open), ("Save library as…", self._save_as),
            ("Appearance & timing…", self._style),
        ):
            button = QPushButton(label, self)
            button.clicked.connect(slot)
            toolbar.addWidget(button)
        layout.addLayout(toolbar)
        self.enabled = QCheckBox("Include selected hooks in previews and renders", self)
        self.enabled.toggled.connect(self._enable)
        layout.addWidget(self.enabled)
        self.search = QLineEdit(self)
        self.search.setPlaceholderText("Search text, tags, categories or slot values")
        self.search.textChanged.connect(self._populate)
        layout.addWidget(self.search)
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
        layout.addWidget(self.status)
        load_error = ""
        if self.path.exists():
            try:
                self.library = HookLibrary.load(self.path)
            except (OSError, ValueError, TypeError, KeyError) as exc:
                load_error = f"Could not load {self.path}: {exc}"
                # Do not silently overwrite an unreadable library.
                self.path = self.path.with_name("hook-library-recovery.json")
        self._refresh()
        if load_error:
            self._status(load_error)

    def _refresh(self) -> None:
        self._refreshing = True
        self.enabled.setChecked(self.library.enabled)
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

    def _populate(self, *_args) -> None:
        if self._refreshing:
            return
        self._refreshing = True
        query = self.search.text().strip().casefold()
        hooks = [
            hook for hook in self.library.hooks
            if all(combo.currentData() is None or getattr(hook, key) == combo.currentData()
                   for key, combo in self.filters.items())
            and query in " ".join(
                [hook.template, hook.category, hook.mood, hook.platform, hook.tags]
                + [candidate for values in hook.slots.values() for candidate in values]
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
            item = QListWidgetItem(hook.template + ("\n" + metadata if metadata else ""))
            item.setData(Qt.ItemDataRole.UserRole, hook.hook_id)
            item.setFlags(item.flags() | Qt.ItemFlag.ItemIsUserCheckable)
            item.setCheckState(Qt.CheckState.Checked if hook.hook_id in self.library.selected_ids
                               else Qt.CheckState.Unchecked)
            self.list.addItem(item)
        self._refreshing = False
        self._status()

    def _status(self, message: str = "") -> None:
        self.status.setText(
            f"{len(self.library.hooks)} hooks · {len(self.library.selected)} selected · "
            f"{self.list.count()} visible | {self.path}" + (f" — {message}" if message else "")
        )

    def _persist(self) -> None:
        try:
            self.library.save(self.path)
        except (OSError, ValueError) as exc:
            self._status(f"Not saved: {exc}")
        else:
            self._status("Saved")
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
        dialog = HookEditor(hook, self)
        if dialog.exec() != QDialog.DialogCode.Accepted or dialog.result_hook is None:
            return
        if hook is None:
            self.library.hooks.append(dialog.result_hook)
        else:
            self.library.hooks[self.library.hooks.index(hook)] = dialog.result_hook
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

    def _import(self) -> None:
        path, _ = QFileDialog.getOpenFileName(self, "Import hooks", "", "Hooks (*.txt *.json)")
        if not path:
            return
        try:
            count = self.library.import_hooks(path)
        except (OSError, ValueError, TypeError, KeyError) as exc:
            QMessageBox.warning(self, "Could not import hooks", str(exc))
            return
        self._refresh()
        self._persist()
        self.sample.setText(f"Imported {count} new hooks.")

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
        self.library_changed.emit(self.library)

    def _save_as(self) -> None:
        path, _ = QFileDialog.getSaveFileName(
            self, "Save hook library", str(self.path), "Hook library (*.json)"
        )
        if path:
            self.path = Path(path)
            self._persist()

    def _style(self) -> None:
        dialog = HookStyleEditor(self.library.style, self)
        if dialog.exec() == QDialog.DialogCode.Accepted:
            self.library.style = dialog.style
            self._persist()

    def _sample(self) -> None:
        pool = self.library.selected
        if not pool:
            self.sample.setText("Select at least one hook to see a random sample.")
            return
        rng = random.Random()
        self.sample.setText(rng.choice(pool).resolve(rng))
