"""Finestre degli eventi: assegnarne uno alle foto scelte, e proporli dai nomi delle
cartelle d'origine con un'anteprima modificabile."""
from __future__ import annotations

from collections import Counter
from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QDialog, QDialogButtonBox, QHeaderView, QLabel, QLineEdit, QTableWidget,
    QTableWidgetItem, QVBoxLayout,
)

from photolibre.i18n import _


class SetEventDialog(QDialog):
    """Dice che evento hanno ora le foto scelte ed elenca quelli che ci sono già:
    se ne sceglie uno, se ne scrive uno nuovo, o si lascia vuoto per toglierlo."""

    def __init__(self, current: list[str], existing: dict[str, int], parent=None) -> None:
        """current: l'evento di ogni foto scelta ("" se non ne ha);
        existing: nome -> quante foto della libreria lo hanno."""
        super().__init__(parent)
        self.setWindowTitle(_("Set event"))
        self.resize(480, 420)
        self.count = len(current)
        self.had_event = any(current)
        column = QVBoxLayout(self)

        now = Counter(current)
        if len(now) == 1:
            text = (_("Current event: “{0}”").format(current[0]) if current[0]
                    else _("No event yet"))
        else:
            text = _("Current events: {0}").format(", ".join(
                f"{name or _('no event')} ({number})" for name, number in now.most_common()))
        title = QLabel(_("{0} photos selected").format(self.count))
        font = title.font()
        font.setBold(True)
        title.setFont(font)
        column.addWidget(title)
        self.current_label = QLabel(text)
        self.current_label.setWordWrap(True)
        column.addWidget(self.current_label)

        column.addWidget(QLabel(_("Event to set:")))
        self.name_edit = QLineEdit(current[0] if len(now) == 1 else "")
        self.name_edit.setPlaceholderText(_("New name, e.g. concert, birthday…"))
        column.addWidget(self.name_edit)

        column.addWidget(QLabel(_("Existing events:") if existing
                                else _("No event in the library yet.")))
        table = self.table = QTableWidget(len(existing), 2)
        table.setObjectName("dataTable")
        table.setAlternatingRowColors(True)
        table.setHorizontalHeaderLabels([_("Event"), _("Photos")])
        table.verticalHeader().setVisible(False)
        table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        table.setSelectionMode(QTableWidget.SelectionMode.SingleSelection)
        header = table.horizontalHeader()
        header.setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        header.setSectionResizeMode(1, QHeaderView.ResizeMode.ResizeToContents)
        for r, (name, number) in enumerate(existing.items()):
            table.setItem(r, 0, QTableWidgetItem(name))
            table.setItem(r, 1, QTableWidgetItem(str(number)))
        table.setVisible(bool(existing))
        column.addWidget(table, 1)
        if not existing:
            column.addStretch(1)

        self.buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        self.buttons.accepted.connect(self.accept)
        self.buttons.rejected.connect(self.reject)
        column.addWidget(self.buttons)

        table.cellClicked.connect(lambda r, _c: self.name_edit.setText(table.item(r, 0).text()))
        table.cellDoubleClicked.connect(lambda _r, _c: self.accept())
        self.name_edit.textChanged.connect(lambda _text: self._update())
        self._update()
        self.name_edit.setFocus()

    def name(self) -> str:
        return self.name_edit.text().strip()

    def _update(self) -> None:
        name = self.name()
        ok = self.buttons.button(QDialogButtonBox.StandardButton.Ok)
        ok.setText(_("Set “{0}”").format(name) if name else _("Remove event"))
        ok.setEnabled(bool(name) or self.had_event)


class EventsDialog(QDialog):
    """Una riga per cartella: si applica se spuntata, con il nome scritto nella cella."""

    def __init__(self, proposals: list[dict], parent=None) -> None:
        super().__init__(parent)
        self.setWindowTitle(_("Events from folder names"))
        self.resize(760, 460)  # sta in un portatile da 1280x720
        self.proposals = proposals
        column = QVBoxLayout(self)
        note = QLabel(_("Dates are removed from the folder names. Change a name by "
                        "double-clicking it, untick the folders you do not want."))
        note.setWordWrap(True)
        column.addWidget(note)
        self.table = QTableWidget(len(proposals), 3)
        self.table.setHorizontalHeaderLabels([_("Event"), _("Photos"), _("Original folder")])
        self.table.verticalHeader().setVisible(False)
        header = self.table.horizontalHeader()
        header.setSectionResizeMode(0, QHeaderView.ResizeMode.Interactive)
        header.setSectionResizeMode(1, QHeaderView.ResizeMode.ResizeToContents)
        header.setStretchLastSection(True)
        for r, entry in enumerate(proposals):
            name = QTableWidgetItem(entry["event"])
            name.setFlags(name.flags() | Qt.ItemFlag.ItemIsUserCheckable
                          | Qt.ItemFlag.ItemIsEditable)
            name.setCheckState(Qt.CheckState.Checked)
            self.table.setItem(r, 0, name)
            for c, text in ((1, str(len(entry["ids"]))), (2, entry["folder"])):
                item = QTableWidgetItem(text)
                item.setFlags(item.flags() & ~Qt.ItemFlag.ItemIsEditable)
                if c == 2:
                    item.setToolTip(entry["folder"])
                    item.setText(Path(entry["folder"]).name)
                self.table.setItem(r, c, item)
        self.table.setColumnWidth(0, 300)
        self.table.itemChanged.connect(lambda _item: self._update())
        column.addWidget(self.table, 1)
        self.buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        self.buttons.accepted.connect(self.accept)
        self.buttons.rejected.connect(self.reject)
        column.addWidget(self.buttons)
        self._update()

    def chosen(self) -> list[tuple[str, list[int]]]:
        """(evento, foto) delle righe spuntate con un nome."""
        result = []
        for r, entry in enumerate(self.proposals):
            item = self.table.item(r, 0)
            name = item.text().strip()
            if item.checkState() == Qt.CheckState.Checked and name:
                result.append((name, entry["ids"]))
        return result

    def _update(self) -> None:
        photos = sum(len(ids) for _name, ids in self.chosen())
        ok = self.buttons.button(QDialogButtonBox.StandardButton.Ok)
        ok.setText(_("Set event on {0} photos").format(photos))
        ok.setEnabled(photos > 0)
