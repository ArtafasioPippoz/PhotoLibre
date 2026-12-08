"""Eventi dal nome delle cartelle d'origine: anteprima modificabile prima di applicare."""
from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QDialog, QDialogButtonBox, QHeaderView, QLabel, QTableWidget, QTableWidgetItem,
    QVBoxLayout,
)

from photolibre.i18n import _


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
