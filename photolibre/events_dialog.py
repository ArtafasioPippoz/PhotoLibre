"""La finestra degli eventi: assegnarne uno alle foto scelte, crearlo o cancellarlo."""
from __future__ import annotations

from collections import Counter

from PySide6.QtCore import QSize, Qt
from PySide6.QtWidgets import (
    QHBoxLayout, QLabel, QLineEdit, QPushButton, QTableWidgetItem,
)

from photolibre import dialogs
from photolibre.dialogs import PhotoDialog
from photolibre.i18n import _


ASSIGN, REMOVE, DELETE = "assign", "remove", "delete"


class SetEventDialog(PhotoDialog):
    """Gli eventi della libreria e che cosa farne con le foto scelte.

    Si sceglie un evento dall'elenco o se ne scrive uno nuovo, poi: «Assegna» lo dà alle
    foto scelte, «Rimuovi evento» lo toglie a quelle foto, «Cancella evento» lo toglie
    da tutte le foto e dall'elenco. `action` e `name()` dicono che cosa si è scelto."""

    def __init__(self, current: list[str], existing: dict[str, int], parent=None) -> None:
        """current: l'evento di ogni foto scelta ("" se non ne ha; vuota se nessuna foto
        è scelta); existing: nome -> quante foto della libreria lo hanno."""
        super().__init__(parent, _("Events"), size=QSize(520, 480))
        self.count = len(current)
        self.had_event = any(current)
        self.existing = existing
        self.action: str | None = None
        self.created: list[str] = []  # creati con «Crea»: restano anche annullando

        now = Counter(current)
        if not current:
            text = _("No photo selected: you can create or delete events.")
        elif len(now) == 1:
            text = (_("Current event: “{0}”").format(current[0]) if current[0]
                    else _("No event yet"))
        else:
            text = _("Current events: {0}").format(", ".join(
                f"{name or _('no event')} ({number})" for name, number in now.most_common()))
        selection = self.add_card(_("{0} photos selected").format(self.count)).layout()
        self.current_label = QLabel(text)
        self.current_label.setWordWrap(True)
        selection.addWidget(self.current_label)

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
        self.add_card(_("New event")).layout().addLayout(line)

        library = self.add_card(_("Events in the library"), stretch=1).layout()
        self.list_label = QLabel()
        self.list_label.setProperty("muted", True)
        library.addWidget(self.list_label)
        table = self.table = dialogs.data_table([_("Event"), _("Photos")])
        library.addWidget(table, 1)
        self._fill_table()

        self.delete_button = self.add_button(
            _("Delete event"), self._delete, danger=True, left=True,
            tooltip=_("Removes the event from all its photos and from the list"))
        self.remove_button = self.add_button(
            _("Remove event"), lambda: self._finish(REMOVE),
            tooltip=_("Takes the event away from the selected photos"))
        self.add_cancel()
        self.assign_button = self.add_button(_("Assign"), lambda: self._finish(ASSIGN),
                                             primary=True)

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
        self.list_label.setText("" if self.existing else _("No event in the library yet."))
        self.list_label.setVisible(not self.existing)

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
        if dialogs.confirm(
                self, _("Delete event"), _("Delete the event “{0}”?").format(name),
                _("Delete event"),
                _("{0} photos lose the event and go back to their folder without it. "
                  "The photos are not deleted.").format(photos) if photos
                else _("No photo has this event."), destructive=True):
            self._finish(DELETE)

