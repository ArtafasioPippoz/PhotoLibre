"""Foto già scartate trovate importando: che cosa farne (Non importare, Da valutare,
Rivedi, Importa lo stesso)."""
from __future__ import annotations

from pathlib import Path

from PySide6.QtWidgets import (
    QDialog, QHBoxLayout, QHeaderView, QLabel, QPushButton, QTableWidget, QTableWidgetItem,
    QVBoxLayout,
)

from photolibre.i18n import _

SKIP, ASIDE, REVIEW, IMPORT = "skip", "aside", "review", "import"

MATCHES = {"content": _("same content"), "name_size": _("same name and size"),
           "exif": _("same shot (EXIF date, camera and size)")}


class DiscardedDialog(QDialog):
    """Un QDialog e non un QMessageBox: su macOS quello taglia i testi lunghi quando i
    pulsanti sono molti. `choice` dice il pulsante premuto (SKIP se si chiude)."""

    def __init__(self, found: list[dict], folder: str, already: int = 0,
                 parent=None) -> None:
        super().__init__(parent)
        self.setWindowTitle(_("Photos already discarded"))
        self.resize(820, 440)  # sta in un portatile da 1280x720
        self.choice = SKIP
        column = QVBoxLayout(self)
        title = QLabel(_("{0} photos to import had already been discarded from this library: "
                         "they were not imported.").format(len(found)))
        title.setWordWrap(True)
        font = title.font()
        font.setBold(True)
        title.setFont(font)
        column.addWidget(title)
        if already:
            column.addWidget(QLabel(_("Also, {0} photos were already in the library: they were "
                                      "not imported again.").format(already)))
        note = QLabel(_(
            "What to do with them?\n\n"
            "• Don't import: leave them out (the files in the source folder are not touched).\n"
            "• Save to “{0}”: copy them into the library folder “{0}”, outside the "
            "catalog, to look at them calmly.\n"
            "• Import as “Review”: import them with the rating “Review”.\n"
            "• Import anyway: import them like the others.").format(folder))
        note.setWordWrap(True)
        column.addWidget(note)

        table = QTableWidget(len(found), 4)
        table.setHorizontalHeaderLabels(
            [_("File"), _("Why"), _("Discarded on"), _("Name in the library")])
        table.verticalHeader().setVisible(False)
        table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        header = table.horizontalHeader()
        for i in range(3):
            header.setSectionResizeMode(i, QHeaderView.ResizeMode.ResizeToContents)
        header.setStretchLastSection(True)
        for r, item in enumerate(found):
            name = item["file_name"]
            if item.get("reason"):
                name += _(" (reason: {0})").format(item["reason"])
            for c, text in enumerate((Path(item["path"]).name,
                                      MATCHES.get(item["match"], item["match"]),
                                      item["discarded_at"] or "?", name)):
                cell = QTableWidgetItem(text)
                cell.setToolTip(item["path"] if c == 0 else text)
                table.setItem(r, c, cell)
        column.addWidget(table, 1)

        row = QHBoxLayout()
        for choice, text in ((SKIP, _("Don't import")),
                             (ASIDE, _("Save to “{0}”").format(folder)),
                             (REVIEW, _("Import as “Review”")),
                             (IMPORT, _("Import anyway"))):
            button = QPushButton(text)
            button.clicked.connect(lambda _checked=False, c=choice: self._choose(c))
            row.addWidget(button)
            if choice == SKIP:
                button.setDefault(True)
                row.addStretch(1)
        column.addLayout(row)

    def _choose(self, choice: str) -> None:
        self.choice = choice
        self.accept()
