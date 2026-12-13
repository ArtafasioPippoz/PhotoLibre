"""Informazioni su una foto: i campi del catalogo e i dati EXIF del file."""
from __future__ import annotations

import json
from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QApplication, QDialog, QDialogButtonBox, QHeaderView, QLabel, QLineEdit, QTableWidget,
    QTableWidgetItem, QTabWidget, QVBoxLayout, QWidget,
)

from photolibre.i18n import _

#: Campi lunghi o interni che non dicono niente a chi guarda.
HIDDEN = ("exif_json",)


def _text(value) -> str:
    if value is None:
        return ""
    if isinstance(value, bytes):
        plain = value.rstrip(b"\x00")
        if plain and all(32 <= c < 127 for c in plain):
            return plain.decode("ascii")  # es. ExifVersion «0232»
        return _("{0} bytes of binary data").format(len(value)) if len(value) > 64 else value.hex(" ")
    if isinstance(value, float):
        return f"{value:.6g}"
    if isinstance(value, (tuple, list)):
        return ", ".join(_text(v) for v in value)
    return str(value).strip().replace("\x00", "")


def file_exif(path: Path) -> list[tuple[str, str]]:
    """Tutti i dati EXIF del file (anche GPS e quelli della fotocamera), per nome."""
    from PIL import ExifTags, Image

    found: list[tuple[str, str]] = []
    with Image.open(path) as image:
        exif = image.getexif()
        groups = [(None, exif)]
        for ifd, prefix in ((ExifTags.IFD.Exif, ""), (ExifTags.IFD.GPSInfo, "GPS "),
                            (ExifTags.IFD.Interop, "Interop ")):
            try:
                sub = exif.get_ifd(ifd)
            except Exception:  # file con un blocco rovinato: si mostra il resto
                sub = {}
            if sub:
                groups.append((prefix, sub))
        for prefix, tags in groups:
            names = ExifTags.GPSTAGS if prefix == "GPS " else ExifTags.TAGS
            for tag, value in tags.items():
                if prefix is None and tag in (ExifTags.IFD.Exif, ExifTags.IFD.GPSInfo,
                                              ExifTags.IFD.Interop):
                    continue  # i rimandi ai blocchi, già espansi qui sopra
                if tag == 0x927C:  # MakerNote: dati privati della marca, illeggibili
                    continue
                found.append((f"{prefix or ''}{names.get(tag, hex(tag))}", _text(value)))
    return found


class InfoDialog(QDialog):
    """Due schede: i campi del database della foto e i suoi dati EXIF, con un filtro."""

    def __init__(self, row, path: Path, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setWindowTitle(_("Information: {0}").format(row["file_name"] or path.name))
        self.resize(620, 640)
        layout = QVBoxLayout(self)
        where = QLabel(str(path))
        where.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        where.setWordWrap(True)
        layout.addWidget(where)
        self.search = QLineEdit()
        self.search.setPlaceholderText(_("Filter: type part of a name or value"))
        self.search.setClearButtonEnabled(True)
        self.search.textChanged.connect(self._filter)
        layout.addWidget(self.search)
        self.tabs = QTabWidget()
        database = [(key, _text(row[key])) for key in row.keys() if key not in HIDDEN]
        self.database = self._table(database)
        self.tabs.addTab(self.database, _("Database ({0})").format(len(database)))
        exif, note = [], ""
        try:
            exif = file_exif(path)
        except Exception as exc:  # file mancante o non leggibile: quello salvato nel catalogo
            note = _("The file cannot be read ({0}): data saved in the catalog.").format(exc)
            try:
                saved = json.loads(row["exif_json"] or "{}")
            except (ValueError, IndexError, KeyError):
                saved = {}
            exif = [(str(k), _text(v)) for k, v in saved.items()]
        if not exif and not note:
            note = _("This file has no EXIF data.")
        self.exif = self._table(exif)
        self.tabs.addTab(self.exif, _("EXIF ({0})").format(len(exif)))
        layout.addWidget(self.tabs, 1)
        self.note = QLabel(note)
        self.note.setWordWrap(True)
        self.note.setVisible(bool(note))
        layout.addWidget(self.note)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Close)
        copy = buttons.addButton(_("Copy all"), QDialogButtonBox.ButtonRole.ActionRole)
        copy.clicked.connect(self._copy)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

    def _table(self, pairs: list[tuple[str, str]]) -> QTableWidget:
        table = QTableWidget(len(pairs), 2)
        table.setHorizontalHeaderLabels([_("Field"), _("Value")])
        table.verticalHeader().setVisible(False)
        table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        table.setAlternatingRowColors(True)
        table.setWordWrap(False)
        header = table.horizontalHeader()
        header.setSectionResizeMode(0, QHeaderView.ResizeMode.ResizeToContents)
        header.setStretchLastSection(True)
        for n, (name, value) in enumerate(pairs):
            table.setItem(n, 0, QTableWidgetItem(name))
            item = QTableWidgetItem(value)
            item.setToolTip(value if len(value) > 60 else "")
            table.setItem(n, 1, item)
        return table

    def _filter(self, text: str) -> None:
        wanted = text.casefold().strip()
        for table in (self.database, self.exif):
            for n in range(table.rowCount()):
                shown = not wanted or any(wanted in table.item(n, c).text().casefold()
                                          for c in (0, 1))
                table.setRowHidden(n, not shown)

    def _copy(self) -> None:
        table = self.tabs.currentWidget()
        lines = [f"{table.item(n, 0).text()}\t{table.item(n, 1).text()}"
                 for n in range(table.rowCount()) if not table.isRowHidden(n)]
        QApplication.clipboard().setText("\n".join(lines))
