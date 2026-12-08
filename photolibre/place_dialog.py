"""Scegliere il luogo delle foto senza GPS: solo località che esistono."""
from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QDialog, QDialogButtonBox, QLabel, QLineEdit, QListWidget, QListWidgetItem, QVBoxLayout,
)

from photolibre import places
from photolibre.i18n import _


class PlaceDialog(QDialog):
    """Si scrive il nome, si sceglie la località giusta nell'elenco (con regione e paese)."""

    def __init__(self, count: int, skipped: int, prefer: dict[str, int], parent=None) -> None:
        super().__init__(parent)
        self.setWindowTitle(_("Set place"))
        self.resize(520, 440)
        self.prefer = prefer
        column = QVBoxLayout(self)
        text = _("Place of the {0} selected photos without one.").format(count)
        if skipped:
            text += " " + _("{0} already have a place and are not changed.").format(skipped)
        note = QLabel(text)
        note.setWordWrap(True)
        column.addWidget(note)
        self.edit = QLineEdit()
        self.edit.setPlaceholderText(_("Town, e.g. Rome or San Gimignano"))
        self.edit.textChanged.connect(self._search)
        column.addWidget(self.edit)
        self.matches = QListWidget()
        self.matches.itemSelectionChanged.connect(self._update)
        self.matches.itemDoubleClicked.connect(lambda _item: self.accept())
        column.addWidget(self.matches, 1)
        self.hint = QLabel("")
        self.hint.setProperty("muted", True)
        self.hint.setWordWrap(True)
        column.addWidget(self.hint)
        self.buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        self.buttons.accepted.connect(self.accept)
        self.buttons.rejected.connect(self.reject)
        column.addWidget(self.buttons)
        self._update()

    def _search(self, text: str) -> None:
        self.matches.clear()
        found = places.find(text, self.prefer)
        for place in found:
            item = QListWidgetItem(place.label())
            item.setData(Qt.ItemDataRole.UserRole, place)
            self.matches.addItem(item)
        if found:
            self.matches.setCurrentRow(0)
            self.hint.setText(_("Pick the right one: places with the same name are in "
                                "different regions."))
        else:
            self.hint.setText(_("No place with this name. Names are often in English "
                                "(Rome, Florence); towns under 1000 people are missing.")
                              if len(text.strip()) >= 2 else "")
        self._update()

    def chosen(self) -> places.Place | None:
        item = self.matches.currentItem()
        return item.data(Qt.ItemDataRole.UserRole) if item and item.isSelected() else None

    def _update(self) -> None:
        self.buttons.button(QDialogButtonBox.StandardButton.Ok).setEnabled(
            self.chosen() is not None)
