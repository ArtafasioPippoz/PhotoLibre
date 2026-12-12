"""Foto già scartate trovate importando: che cosa farne (Non importare, Quarantena,
Importa con segno, Aggiungi alla libreria)."""
from __future__ import annotations

from pathlib import Path

from PIL import Image, ImageOps
from PySide6.QtCore import Qt
from PySide6.QtGui import QImage, QPixmap
from PySide6.QtWidgets import (
    QDialog, QHBoxLayout, QHeaderView, QLabel, QMessageBox, QPushButton, QTableWidget,
    QTableWidgetItem, QVBoxLayout,
)

from photolibre.i18n import _

SKIP, ASIDE, REVIEW, IMPORT = "skip", "aside", "review", "import"


class DiscardedDialog(QDialog):
    """Un QDialog e non un QMessageBox: su macOS quello taglia i testi lunghi quando i
    pulsanti sono molti. `picked` sono le foto da importare scelte una a una (tolte
    dalla tabella); `choice` dice che fare delle altre (SKIP se si chiude)."""

    def __init__(self, found: list[dict], folder: str, parent=None) -> None:
        super().__init__(parent)
        self.setWindowTitle(_("Photos already discarded"))
        self.resize(720, 420)  # sta in un portatile da 1280x720
        self.choice = SKIP
        self.picked: list[str] = []
        self.paths = [item["path"] for item in found]  # quelle ancora in tabella
        column = QVBoxLayout(self)
        title = QLabel(_("{0} photos to import had already been discarded. "
                         "What to do with them?").format(len(found)))
        title.setWordWrap(True)
        font = title.font()
        font.setBold(True)
        title.setFont(font)
        column.addWidget(title)

        table = self.table = QTableWidget(len(found), 3)
        table.setObjectName("dataTable")  # a righe alternate, come l'elenco principale
        table.setAlternatingRowColors(True)
        table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        table.setHorizontalHeaderLabels(
            [_("File"), _("Discarded on"), _("Name in the library")])
        table.verticalHeader().setVisible(False)
        table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        header = table.horizontalHeader()
        for i in range(2):
            header.setSectionResizeMode(i, QHeaderView.ResizeMode.ResizeToContents)
        header.setStretchLastSection(True)
        for r, item in enumerate(found):
            for c, text in enumerate((Path(item["path"]).name,
                                      item["discarded_at"] or "?", item["file_name"])):
                cell = QTableWidgetItem(text)
                cell.setToolTip(item["path"] if c == 0 else text)
                table.setItem(r, c, cell)
        column.addWidget(table, 1)

        under = QHBoxLayout()
        self.view_button = QPushButton(_("View"))
        self.view_button.setToolTip(_("Shows the selected photo"))
        self.view_button.clicked.connect(self._view)
        self.pick_button = QPushButton(_("Import this photo"))
        self.pick_button.setToolTip(_("Imports only the selected photos"))
        self.pick_button.clicked.connect(self._pick)
        for button in (self.view_button, self.pick_button):
            button.setAutoDefault(False)
            under.addWidget(button)
        under.addStretch(1)
        column.addLayout(under)
        table.itemSelectionChanged.connect(self._selection_changed)
        table.cellDoubleClicked.connect(lambda _row, _col: self._view())
        table.selectRow(0)
        self._selection_changed()

        row = QHBoxLayout()
        self.buttons: dict[str, QPushButton] = {}
        for choice, text, tip in (
                (IMPORT, _("Add to library"), _("Import them like the others")),
                (REVIEW, _("Import and flag"), _("Import them with the rating “Review”")),
                (ASIDE, _("Move to quarantine"),
                 _("Copy them into the library folder “{0}”, outside the catalog").format(folder)),
                (SKIP, _("Don't import"),
                 _("Leave them out: the files in the source folder are not touched"))):
            button = QPushButton(text)
            button.setToolTip(tip)
            button.setAutoDefault(False)
            button.clicked.connect(lambda _checked=False, c=choice: self._choose(c))
            self.buttons[choice] = button
            row.addWidget(button)
            if choice == IMPORT:  # il pericoloso sta da solo, lontano dagli altri
                button.setProperty("destructive", True)
                row.addStretch(1)
        self.buttons[SKIP].setProperty("primary", True)
        self.buttons[SKIP].setAutoDefault(True)
        self.buttons[SKIP].setDefault(True)
        column.addLayout(row)

    def _selected_rows(self) -> list[int]:
        return sorted(index.row() for index in self.table.selectionModel().selectedRows())

    def _selection_changed(self) -> None:
        chosen = len(self._selected_rows())
        self.view_button.setEnabled(bool(chosen))
        self.pick_button.setEnabled(bool(chosen))
        self.pick_button.setText(_("Import these {0} photos").format(chosen) if chosen > 1
                                 else _("Import this photo"))

    def _view(self) -> None:
        rows = self._selected_rows()
        if not rows:
            return
        path = Path(self.paths[rows[0]])
        try:
            with Image.open(path) as source:
                image = ImageOps.exif_transpose(source).convert("RGBA")
        except (OSError, ValueError) as exc:
            QMessageBox.warning(self, _("View"), str(exc))
            return
        image.thumbnail((900, 600))
        pixels = QImage(image.tobytes(), image.width, image.height, 4 * image.width,
                        QImage.Format.Format_RGBA8888)
        window = QDialog(self)
        window.setWindowTitle(path.name)
        label = QLabel()
        label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        label.setPixmap(QPixmap.fromImage(pixels))  # copia i pixel
        QVBoxLayout(window).addWidget(label)
        window.exec()
        window.deleteLater()

    def _pick(self) -> None:
        rows = self._selected_rows()
        if not rows or not self._confirm_import():
            return
        for row in reversed(rows):
            self.picked.append(self.paths.pop(row))
            self.table.removeRow(row)
        if not self.paths:  # non resta niente da decidere
            self.accept()

    def _choose(self, choice: str) -> None:
        if choice == IMPORT and not self._confirm_import():
            return
        self.choice = choice
        self.accept()

    def _confirm_import(self) -> bool:
        box = QMessageBox(self)
        box.setIcon(QMessageBox.Icon.Warning)
        box.setWindowTitle(_("Import discarded photos"))
        box.setText(_("Really import photos you had discarded?"))
        yes = box.addButton(_("Yes, import them"), QMessageBox.ButtonRole.DestructiveRole)
        yes.setProperty("destructive", True)
        no = box.addButton(_("Cancel"), QMessageBox.ButtonRole.RejectRole)
        no.setProperty("primary", True)
        box.setDefaultButton(no)
        box.setEscapeButton(no)
        box.exec()
        return box.clickedButton() is yes
