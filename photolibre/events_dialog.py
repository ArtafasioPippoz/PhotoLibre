"""Finestre degli eventi: assegnarne uno alle foto scelte, e proporli dai nomi delle
cartelle d'origine con un'anteprima modificabile."""
from __future__ import annotations

from collections import Counter
from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QDialog, QDialogButtonBox, QHBoxLayout, QHeaderView, QLabel, QLineEdit, QMessageBox,
    QPushButton, QTableWidget, QTableWidgetItem, QVBoxLayout,
)

from photolibre.i18n import _


ASSIGN, REMOVE, DELETE = "assign", "remove", "delete"


class SetEventDialog(QDialog):
    """Gli eventi della libreria e che cosa farne con le foto scelte.

    Si sceglie un evento dall'elenco o se ne scrive uno nuovo, poi: «Assegna» lo dà alle
    foto scelte, «Rimuovi evento» lo toglie a quelle foto, «Cancella evento» lo toglie
    da tutte le foto e dall'elenco. `action` e `name()` dicono che cosa si è scelto."""

    def __init__(self, current: list[str], existing: dict[str, int], parent=None) -> None:
        """current: l'evento di ogni foto scelta ("" se non ne ha; vuota se nessuna foto
        è scelta); existing: nome -> quante foto della libreria lo hanno."""
        super().__init__(parent)
        self.setWindowTitle(_("Events"))
        self.resize(520, 480)
        self.count = len(current)
        self.had_event = any(current)
        self.existing = existing
        self.action: str | None = None
        self.created: list[str] = []  # creati con «Crea»: restano anche annullando
        column = QVBoxLayout(self)

        now = Counter(current)
        if not current:
            text = _("No photo selected: you can create or delete events.")
        elif len(now) == 1:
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

        column.addWidget(QLabel(_("New event:")))
        line = QHBoxLayout()
        self.name_edit = QLineEdit()
        self.name_edit.setPlaceholderText(_("Name, e.g. concert, birthday…"))
        self.name_edit.setClearButtonEnabled(True)
        line.addWidget(self.name_edit, 1)
        self.create_button = QPushButton(_("Create"))
        self.create_button.setToolTip(_("Adds the event to the list, without photos"))
        self.create_button.setAutoDefault(False)
        self.create_button.clicked.connect(self._create)
        line.addWidget(self.create_button)
        column.addLayout(line)

        self.list_label = QLabel()
        column.addWidget(self.list_label)
        table = self.table = QTableWidget(0, 2)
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
        column.addWidget(table, 1)
        self._fill_table()

        row = QHBoxLayout()
        self.delete_button = QPushButton(_("Delete event"))
        self.delete_button.setToolTip(_("Removes the event from all its photos and from the list"))
        self.delete_button.setProperty("danger", True)
        self.delete_button.clicked.connect(self._delete)
        row.addWidget(self.delete_button)
        row.addStretch(1)
        self.remove_button = QPushButton(_("Remove event"))
        self.remove_button.setToolTip(_("Takes the event away from the selected photos"))
        self.remove_button.clicked.connect(lambda: self._finish(REMOVE))
        row.addWidget(self.remove_button)
        cancel = QPushButton(_("Cancel"))
        cancel.clicked.connect(self.reject)
        row.addWidget(cancel)
        self.assign_button = QPushButton(_("Assign"))
        self.assign_button.setProperty("primary", True)
        self.assign_button.clicked.connect(lambda: self._finish(ASSIGN))
        row.addWidget(self.assign_button)
        for button in (self.delete_button, self.remove_button, cancel, self.create_button):
            button.setAutoDefault(False)
        self.assign_button.setDefault(True)
        column.addLayout(row)

        table.itemSelectionChanged.connect(self._picked)
        table.cellDoubleClicked.connect(lambda _r, _c: self._finish(ASSIGN))
        self.name_edit.textChanged.connect(self._typed)
        if len(now) == 1 and current[0]:
            self._select(current[0])
        self._update()
        self.name_edit.setFocus()

    # ----------------------------------------------------------------
    def name(self) -> str:
        """L'evento scelto: quello scritto, altrimenti la riga selezionata."""
        typed = " ".join(self.name_edit.text().split())
        if typed:
            return next((n for n in self.existing if n.casefold() == typed.casefold()), typed)
        rows = self.table.selectionModel().selectedRows()
        return self.table.item(rows[0].row(), 0).text() if rows else ""

    def _fill_table(self) -> None:
        self.table.setRowCount(len(self.existing))
        for r, (name, number) in enumerate(self.existing.items()):
            self.table.setItem(r, 0, QTableWidgetItem(name))
            count = QTableWidgetItem(str(number))
            count.setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
            self.table.setItem(r, 1, count)
        self.list_label.setText(_("Events in the library:") if self.existing
                                else _("No event in the library yet."))

    def _select(self, name: str) -> None:
        for r in range(self.table.rowCount()):
            if self.table.item(r, 0).text().casefold() == name.casefold():
                self.table.selectRow(r)
                self.table.scrollToItem(self.table.item(r, 0))
                return

    def _create(self) -> None:
        name = self.name()
        if not name:
            return
        if name not in self.existing:
            self.existing = dict(sorted({**self.existing, name: 0}.items(),
                                        key=lambda item: item[0].casefold()))
            self.created.append(name)
            self._fill_table()
        self.name_edit.clear()
        self._select(name)
        self._update()

    def _typed(self, _text: str) -> None:
        if self.name_edit.text().strip():
            self.table.blockSignals(True)
            self.table.clearSelection()
            self.table.blockSignals(False)
        self._update()

    def _picked(self) -> None:
        if self.table.selectionModel().selectedRows():
            self.name_edit.blockSignals(True)
            self.name_edit.clear()
            self.name_edit.blockSignals(False)
        self._update()

    def _update(self) -> None:
        name = self.name()
        typed = bool(self.name_edit.text().strip())
        self.assign_button.setToolTip(_("Assign “{0}”").format(name) if name else "")
        self.assign_button.setEnabled(bool(name) and self.count > 0)
        self.remove_button.setEnabled(self.had_event)
        self.create_button.setEnabled(typed and name not in self.existing)
        self.delete_button.setEnabled(bool(name) and not typed and name in self.existing)

    def _finish(self, action: str) -> None:
        if action == ASSIGN and not (self.name() and self.count):
            return
        self.action = action
        self.accept()

    def _delete(self) -> None:
        name = self.name()
        photos = self.existing.get(name, 0)
        box = QMessageBox(self)
        box.setIcon(QMessageBox.Icon.Warning)
        box.setWindowTitle(_("Delete event"))
        box.setText(_("Delete the event “{0}”?").format(name))
        box.setInformativeText(
            _("{0} photos lose the event and go back to their folder without it. "
              "The photos are not deleted.").format(photos) if photos
            else _("No photo has this event."))
        yes = box.addButton(_("Delete event"), QMessageBox.ButtonRole.DestructiveRole)
        yes.setProperty("danger", True)
        no = box.addButton(_("Cancel"), QMessageBox.ButtonRole.RejectRole)
        box.setDefaultButton(no)
        box.setEscapeButton(no)
        box.exec()
        if box.clickedButton() is yes:
            self._finish(DELETE)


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
