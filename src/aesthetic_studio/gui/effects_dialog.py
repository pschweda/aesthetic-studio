"""Reusable ordered effect-stack editor dialogs."""
from __future__ import annotations

from dataclasses import replace

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QDoubleSpinBox,
    QFormLayout,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMessageBox,
    QPushButton,
    QSpinBox,
    QVBoxLayout,
    QWidget,
)

from aesthetic_studio.project.models import TextOverlay


class EffectStackDialog(QDialog):
    """Edit an ordered list of effect layers; duplicate effect types are allowed."""

    def __init__(
        self,
        title: str,
        effect_model: type,
        effect_choices: tuple[tuple[str, str], ...],
        layers: list,
        parent: QWidget | None = None,
        radius_field: str | None = None,
    ) -> None:
        super().__init__(parent)
        self.setWindowTitle(title)
        self.resize(560, 440)
        self.effect_model = effect_model
        self.layers = list(layers)
        self.radius_field = radius_field
        root = QVBoxLayout(self)
        root.addWidget(QLabel(
            "Add multiple effects, adjust their strength, disable individual layers, "
            "and use the arrows to change processing order.",
            self,
        ))
        self.list = QListWidget(self)
        self.list.currentRowChanged.connect(self._selection_changed)
        self.list.itemChanged.connect(self._item_changed)
        root.addWidget(self.list, 1)
        add_row = QHBoxLayout()
        self.effect_choice = QComboBox(self)
        for label, effect in effect_choices:
            self.effect_choice.addItem(label, effect)
        add_row.addWidget(self.effect_choice, 1)
        self.add_button = QPushButton("Add effect", self)
        self.add_button.clicked.connect(self._add_effect)
        add_row.addWidget(self.add_button)
        root.addLayout(add_row)
        controls = QHBoxLayout()
        self.strength = QDoubleSpinBox(self)
        self.strength.setRange(0, 100)
        self.strength.setDecimals(0)
        self.strength.setSuffix(" %")
        self.strength.valueChanged.connect(self._update_strength)
        controls.addWidget(QLabel("Intensity", self))
        controls.addWidget(self.strength)
        self.radius = None
        self.radius_label = None
        if radius_field is not None:
            self.radius = QDoubleSpinBox(self)
            self.radius.setRange(0, 80)
            self.radius.setDecimals(1)
            self.radius.setSingleStep(1)
            self.radius.setSuffix(" px")
            self.radius.valueChanged.connect(self._update_radius)
            self.radius_label = QLabel("Glow / shadow radius", self)
            controls.addWidget(self.radius_label)
            controls.addWidget(self.radius)
        self.remove_button = QPushButton("Remove", self)
        self.remove_button.clicked.connect(self._remove_effect)
        controls.addWidget(self.remove_button)
        self.up_button = QPushButton("Move up", self)
        self.up_button.clicked.connect(lambda: self._move(-1))
        controls.addWidget(self.up_button)
        self.down_button = QPushButton("Move down", self)
        self.down_button.clicked.connect(lambda: self._move(1))
        controls.addWidget(self.down_button)
        root.addLayout(controls)
        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Cancel | QDialogButtonBox.StandardButton.Save,
            parent=self,
        )
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        root.addWidget(buttons)
        self._refresh()

    def _refresh(self, selected: int | None = None) -> None:
        self.list.blockSignals(True)
        self.list.clear()
        for layer in self.layers:
            label = f"{layer.effect.replace('-', ' ').title()} · {round(layer.intensity * 100)}%"
            if self.radius_field and layer.effect in {"soft-blur", "drop-shadow"}:
                label += f" · {getattr(layer, self.radius_field):g}px"
            item = QListWidgetItem(label)
            item.setFlags(item.flags() | Qt.ItemFlag.ItemIsUserCheckable)
            item.setCheckState(
                Qt.CheckState.Checked if layer.enabled else Qt.CheckState.Unchecked
            )
            self.list.addItem(item)
        self.list.blockSignals(False)
        if self.layers:
            self.list.setCurrentRow(
                min(selected if selected is not None else 0, len(self.layers) - 1)
            )
        else:
            self._selection_changed(-1)

    def _selection_changed(self, row: int) -> None:
        valid = 0 <= row < len(self.layers)
        self.strength.blockSignals(True)
        self.strength.setEnabled(valid)
        if valid:
            self.strength.setValue(round(self.layers[row].intensity * 100))
        self.strength.blockSignals(False)
        if self.radius is not None:
            supports_radius = (
                valid
                and self.layers[row].effect in {"soft-blur", "drop-shadow"}
                and hasattr(self.layers[row], self.radius_field)
            )
            self.radius.blockSignals(True)
            self.radius.setEnabled(supports_radius)
            if self.radius_label is not None:
                self.radius_label.setEnabled(supports_radius)
            if supports_radius:
                self.radius.setValue(getattr(self.layers[row], self.radius_field))
            self.radius.blockSignals(False)
        self.remove_button.setEnabled(valid)
        self.up_button.setEnabled(valid and row > 0)
        self.down_button.setEnabled(valid and row < len(self.layers) - 1)

    def _item_changed(self, item: QListWidgetItem) -> None:
        row = self.list.row(item)
        if 0 <= row < len(self.layers):
            self.layers[row] = replace(
                self.layers[row], enabled=item.checkState() == Qt.CheckState.Checked
            )

    def _update_strength(self, value: float) -> None:
        row = self.list.currentRow()
        if not 0 <= row < len(self.layers):
            return
        self.layers[row] = replace(self.layers[row], intensity=value / 100)
        self._refresh(row)

    def _update_radius(self, value: float) -> None:
        row = self.list.currentRow()
        if (
            self.radius_field is None
            or not 0 <= row < len(self.layers)
            or not hasattr(self.layers[row], self.radius_field)
        ):
            return
        self.layers[row] = replace(self.layers[row], **{self.radius_field: value})
        self._refresh(row)

    def _add_effect(self) -> None:
        self.layers.append(self.effect_model(effect=self.effect_choice.currentData()))
        self._refresh(len(self.layers) - 1)

    def _remove_effect(self) -> None:
        row = self.list.currentRow()
        if 0 <= row < len(self.layers):
            self.layers.pop(row)
            self._refresh(min(row, len(self.layers) - 1) if self.layers else None)

    def _move(self, direction: int) -> None:
        row = self.list.currentRow()
        target = row + direction
        if not 0 <= row < len(self.layers) or not 0 <= target < len(self.layers):
            return
        self.layers[row], self.layers[target] = self.layers[target], self.layers[row]
        self._refresh(target)


class HookEffectStackDialog(EffectStackDialog):
    """Expose native hook outline/offsets alongside its ordered effect layers."""

    def __init__(
        self, title: str, effect_model: type, effect_choices: tuple[tuple[str, str], ...],
        layers: list, style: TextOverlay, parent: QWidget | None = None,
    ) -> None:
        super().__init__(title, effect_model, effect_choices, layers, parent, radius_field="radius")
        self.base_style = style
        self.resize(600, 630)
        styling = QGroupBox("Built-in hook outline and shadow", self)
        form = QFormLayout(styling)
        hint = QLabel(
            "These settings are part of the text style, not the effect stack. "
            "An outline can look like a shadow. Set widths and offsets to zero to disable them.",
            styling,
        )
        hint.setWordWrap(True)
        form.addRow(hint)
        self.outline_width = QSpinBox(styling)
        self.outline_width.setRange(0, 20)
        self.outline_width.setSuffix(" px")
        self.outline_width.setValue(style.outline_width)
        form.addRow("Outline width (0 = off)", self.outline_width)
        self.outline_color = QLineEdit(style.outline_color, styling)
        form.addRow("Outline color", self.outline_color)
        self.shadow_x = QSpinBox(styling)
        self.shadow_y = QSpinBox(styling)
        for label, control, value in (
            ("Shadow horizontal offset", self.shadow_x, style.shadow_x),
            ("Shadow vertical offset", self.shadow_y, style.shadow_y),
        ):
            control.setRange(0, 50)
            control.setSuffix(" px")
            control.setValue(value)
            form.addRow(label, control)
        self.shadow_color = QLineEdit(style.shadow_color, styling)
        form.addRow("Shadow color (also used by Drop shadow layers)", self.shadow_color)
        self.clear_shadow_button = QPushButton("Turn off outline and shadow", styling)
        self.clear_shadow_button.setToolTip(
            "Set outline and both offsets to zero and disable all Drop shadow layers. "
            "Other effects are unchanged."
        )
        self.clear_shadow_button.clicked.connect(self._clear_outline_and_shadow)
        form.addRow(self.clear_shadow_button)
        self.layout().insertWidget(0, styling)

    @property
    def style(self) -> TextOverlay:
        return replace(
            self.base_style,
            outline_width=self.outline_width.value(),
            outline_color=self.outline_color.text().strip(),
            shadow_x=self.shadow_x.value(), shadow_y=self.shadow_y.value(),
            shadow_color=self.shadow_color.text().strip(),
        )

    def _clear_outline_and_shadow(self) -> None:
        self.outline_width.setValue(0)
        self.shadow_x.setValue(0)
        self.shadow_y.setValue(0)
        selected = self.list.currentRow()
        self.layers = [
            replace(layer, enabled=False) if layer.effect == "drop-shadow" else layer
            for layer in self.layers
        ]
        self._refresh(selected)

    def accept(self) -> None:
        try:
            _ = self.style
        except ValueError as exc:
            QMessageBox.warning(self, "Invalid hook style", str(exc))
            return
        super().accept()
