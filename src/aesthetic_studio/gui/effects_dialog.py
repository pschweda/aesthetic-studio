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
    ) -> None:
        super().__init__(parent)
        self.setWindowTitle(title)
        self.resize(540, 420)
        self.effect_model = effect_model
        self.layers = list(layers)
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
            item = QListWidgetItem(
                f"{layer.effect.replace('-', ' ').title()} · {round(layer.intensity * 100)}%"
            )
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
        self.list.item(row).setText(
            f"{self.layers[row].effect.replace('-', ' ').title()} · {round(value)}%"
        )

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
