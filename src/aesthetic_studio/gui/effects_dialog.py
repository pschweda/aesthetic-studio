"""Reusable ordered effect-stack editor dialogs."""
from __future__ import annotations

from dataclasses import replace

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QDoubleSpinBox,
    QHBoxLayout,
    QLabel,
    QListWidget,
    QListWidgetItem,
    QPushButton,
    QVBoxLayout,
    QWidget,
)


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
