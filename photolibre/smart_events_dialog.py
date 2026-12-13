"""La finestra degli eventi intelligenti: una riga per gruppo di foto, con il nome
proposto (modificabile), quando, quante foto, perché quel nome e, per concerti ed
eventi pubblici, «Cerca sul web». Sotto, le miniature del gruppo scelto. La barra e il
menu del tasto destro uniscono più righe in un evento e rinominano."""
from __future__ import annotations

from PySide6.QtCore import QUrl, Qt
from PySide6.QtGui import QDesktopServices, QPixmap
from PySide6.QtWidgets import (
    QDialog, QDialogButtonBox, QHBoxLayout, QHeaderView, QLabel, QMenu, QPushButton,
    QScrollArea,
    QTableWidget, QTableWidgetItem, QVBoxLayout, QWidget,
)

from photolibre import smart_events, thumbs
from photolibre.i18n import _

THUMB = 96
SHOWN = 10  # miniature del gruppo scelto


def _when(p: dict) -> str:
    start, end = p["start"], p["end"]
    if start is None:  # da una cartella di foto senza data della fotocamera
        return str(p.get("year") or "—")
    if start.date() == end.date():
        return f"{start:%Y-%m-%d}"
    if start.year == end.year:
        return f"{start:%Y-%m-%d} → {end:%m-%d}"
    return f"{start:%Y-%m-%d} → {end:%Y-%m-%d}"


class SmartEventsDialog(QDialog):
    """`proposals` da smart_events.propose; `photos`: id -> (percorso, rotazione)."""

    def __init__(self, proposals: list[dict], photos: dict[int, tuple[str, int]],
                 parent=None, title: str = "", text: str = "") -> None:
        super().__init__(parent)
        self.setWindowTitle(title or _("Smart events"))
        self.resize(900, 620)
        self.proposals = proposals
        self.photos = photos
        column = QVBoxLayout(self)
        note = QLabel(text or _(
            "Photos taken together (the same day, or several days in the same "
            "place away from home) are one event. The name comes from what "
            "the photos show, the place, the original folder and, for a "
            "birthday, who is there. With “Folders” ticked, a folder with a "
            "meaningful name is an event even without camera dates. Double-click a name to change it, untick "
            "the ones you do not want."))
        note.setWordWrap(True)
        column.addWidget(note)
        # Barra: unire più proposte (lo stesso evento diviso in due giorni) o rinominare.
        bar = QHBoxLayout()
        self.merge_button = QPushButton(_("Merge"))
        self.merge_button.setToolTip(_("Makes one event of the selected rows (select them "
                                       "with ⌘ or Shift), with the name of the first one"))
        self.merge_button.clicked.connect(self.merge_selected)
        self.rename_button = QPushButton(_("Rename"))
        self.rename_button.setToolTip(_("Changes the name of the selected event"))
        self.rename_button.clicked.connect(self.rename_selected)
        self.tick_button = QPushButton(_("Tick / untick"))
        self.tick_button.setToolTip(_("Ticks the selected rows, or unticks them if they are "
                                      "all ticked"))
        self.tick_button.clicked.connect(self.toggle_selected)
        for button in (self.merge_button, self.rename_button, self.tick_button):
            button.setAutoDefault(False)
            bar.addWidget(button)
        bar.addStretch(1)
        column.addLayout(bar)

        self.table = QTableWidget(0, 5)
        self.table.setHorizontalHeaderLabels(
            [_("Event"), _("When"), _("Photos"), _("Why this name"), ""])
        self.table.verticalHeader().setVisible(False)
        self.table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        self.table.setSelectionMode(QTableWidget.SelectionMode.ExtendedSelection)
        self.table.setEditTriggers(QTableWidget.EditTrigger.DoubleClicked
                                   | QTableWidget.EditTrigger.EditKeyPressed)
        header = self.table.horizontalHeader()
        header.setSectionResizeMode(0, QHeaderView.ResizeMode.Interactive)
        for c in (1, 2, 4):
            header.setSectionResizeMode(c, QHeaderView.ResizeMode.ResizeToContents)
        header.setSectionResizeMode(3, QHeaderView.ResizeMode.Stretch)
        self.table.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.table.customContextMenuRequested.connect(self._menu)
        self._fill()
        self.table.setColumnWidth(0, 280)
        self.table.itemChanged.connect(lambda _item: self._update())
        self.table.currentCellChanged.connect(lambda row, *_unused: self._show(row))
        self.table.itemSelectionChanged.connect(self._buttons)
        column.addWidget(self.table, 1)

        # Le miniature del gruppo scelto: per capire al volo se il nome è giusto.
        self.strip = QWidget()
        self.strip_row = QHBoxLayout(self.strip)
        self.strip_row.setContentsMargins(0, 0, 0, 0)
        self.strip_row.setSpacing(4)
        scroll = QScrollArea()
        scroll.setWidget(self.strip)
        scroll.setWidgetResizable(True)
        scroll.setFixedHeight(THUMB + 22)
        scroll.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        column.addWidget(scroll)

        self.buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        self.buttons.accepted.connect(self.accept)
        self.buttons.rejected.connect(self.reject)
        column.addWidget(self.buttons)
        self._update()
        self._buttons()
        if proposals:
            self.table.selectRow(0)

    def _fill(self) -> None:
        """Le righe dalle proposte (di nuovo dopo un'unione)."""
        self.table.blockSignals(True)
        self.table.setRowCount(len(self.proposals))
        for r, p in enumerate(self.proposals):
            name = QTableWidgetItem(p["name"])
            name.setFlags(name.flags() | Qt.ItemFlag.ItemIsUserCheckable
                          | Qt.ItemFlag.ItemIsEditable)
            name.setCheckState(Qt.CheckState.Checked if p.get("checked", True)
                               else Qt.CheckState.Unchecked)
            self.table.setItem(r, 0, name)
            for c, text in ((1, _when(p)), (2, str(len(p["ids"]))), (3, smart_events.why(p))):
                item = QTableWidgetItem(text)
                item.setFlags(item.flags() & ~Qt.ItemFlag.ItemIsEditable)
                if c == 3:
                    item.setToolTip(text)
                self.table.setItem(r, c, item)
            self.table.removeCellWidget(r, 4)
            url = smart_events.search_url(p)
            if url:
                search = QPushButton(_("Search the web"))
                search.setToolTip(_("Opens a search in your browser with the kind of event, "
                                    "the town and the day: who played, which match it was. "
                                    "Nothing is sent until you press it."))
                search.clicked.connect(
                    lambda _checked=False, u=url: QDesktopServices.openUrl(QUrl(u)))
                self.table.setCellWidget(r, 4, search)
        self.table.blockSignals(False)

    def _selected_rows(self) -> list[int]:
        return sorted({index.row() for index in self.table.selectionModel().selectedRows()})

    def _keep_edits(self) -> None:
        """Nomi e spunte scritti nella tabella tornano nelle proposte."""
        for r, p in enumerate(self.proposals):
            item = self.table.item(r, 0)
            p["name"] = item.text().strip() or p["name"]
            p["checked"] = item.checkState() == Qt.CheckState.Checked

    def _buttons(self) -> None:
        rows = self._selected_rows()
        self.merge_button.setEnabled(len(rows) >= 2)
        self.rename_button.setEnabled(len(rows) == 1)
        self.tick_button.setEnabled(bool(rows))

    def _menu(self, point) -> None:
        row = self.table.rowAt(point.y())
        if row < 0:
            return
        if row not in self._selected_rows():
            self.table.selectRow(row)
        rows = self._selected_rows()
        menu = QMenu(self)
        merge = menu.addAction(_("Merge {0} events").format(len(rows)))
        merge.setEnabled(len(rows) >= 2)
        rename = menu.addAction(_("Rename"))
        rename.setEnabled(len(rows) == 1)
        tick = menu.addAction(_("Tick / untick"))
        chosen = menu.exec(self.table.viewport().mapToGlobal(point))
        if chosen is merge:
            self.merge_selected()
        elif chosen is rename:
            self.rename_selected()
        elif chosen is tick:
            self.toggle_selected()

    def merge_selected(self) -> None:
        """Un evento solo dalle righe scelte: le foto insieme, dal primo all'ultimo giorno,
        col nome della prima riga."""
        rows = self._selected_rows()
        if len(rows) < 2:
            return
        self._keep_edits()
        parts = [self.proposals[r] for r in rows]
        merged = dict(max(parts, key=lambda p: len(p["ids"])))  # tipo e luogo del più grande
        merged.update({
            "name": parts[0]["name"], "checked": True,
            "ids": [i for p in parts for i in p["ids"]],
            "start": min((p["start"] for p in parts if p["start"]), default=None),
            "end": max((p["end"] for p in parts if p["end"]), default=None),
            "poster": next((p["poster"] for p in parts if p.get("poster") is not None), None),
            "poster_file": next((p["poster_file"] for p in parts if p.get("poster_file")), None),
            "merged": [p["name"] for p in parts]})
        self.proposals[rows[0]] = merged
        for r in reversed(rows[1:]):
            del self.proposals[r]
        self._fill()
        self.table.selectRow(rows[0])
        self._show(rows[0])
        self._update()

    def rename_selected(self) -> None:
        rows = self._selected_rows()
        if len(rows) == 1:
            self.table.setCurrentCell(rows[0], 0)
            self.table.editItem(self.table.item(rows[0], 0))

    def toggle_selected(self) -> None:
        rows = self._selected_rows()
        items = [self.table.item(r, 0) for r in rows]
        on = not all(i.checkState() == Qt.CheckState.Checked for i in items)
        for item in items:
            item.setCheckState(Qt.CheckState.Checked if on else Qt.CheckState.Unchecked)

    def _show(self, row: int) -> None:
        while self.strip_row.count():
            item = self.strip_row.takeAt(0)
            if item.widget():  # via subito: con deleteLater resterebbe sotto le nuove
                item.widget().setParent(None)
        if not 0 <= row < len(self.proposals):
            return
        poster = self.proposals[row].get("poster")
        if poster is not None:  # la locandina del biglietto: sarà la copertina
            label = QLabel()
            label.setFixedSize(THUMB, THUMB)
            label.setAlignment(Qt.AlignmentFlag.AlignCenter)
            label.setToolTip(_("Cover from the ticket"))
            label.setPixmap(QPixmap.fromImage(thumbs.to_qimage(poster.copy())).scaled(
                THUMB, THUMB, Qt.AspectRatioMode.KeepAspectRatio,
                Qt.TransformationMode.SmoothTransformation))
            label.setStyleSheet("border: 2px solid palette(highlight);")
            self.strip_row.addWidget(label)
        ids = self.proposals[row]["ids"]
        step = max(1, len(ids) // SHOWN)
        for photo_id in ids[::step][:SHOWN]:
            path, rotation = self.photos.get(photo_id, ("", 0))
            label = QLabel()
            label.setFixedSize(THUMB, THUMB)
            label.setAlignment(Qt.AlignmentFlag.AlignCenter)
            label.setToolTip(path)
            key = (path, rotation, None, THUMB, THUMB)
            try:
                image = thumbs.cached(key)
                if image is None:
                    image = thumbs.render(path, rotation, None, THUMB, THUMB)
                    thumbs.memory.put(key, image)
                label.setPixmap(QPixmap.fromImage(image))
            except Exception:
                label.setText("—")
            self.strip_row.addWidget(label)
        self.strip_row.addStretch(1)

    def chosen(self) -> list[tuple[str, list[int]]]:
        """(evento, foto) delle righe spuntate con un nome."""
        return [(name, p["ids"]) for name, p in self.chosen_proposals()]

    def chosen_proposals(self) -> list[tuple[str, dict]]:
        """(evento, proposta) delle righe spuntate con un nome."""
        result = []
        for r, p in enumerate(self.proposals):
            item = self.table.item(r, 0)
            name = item.text().strip()
            if item.checkState() == Qt.CheckState.Checked and name:
                result.append((name, p))
        return result

    def _update(self) -> None:
        chosen = self.chosen()
        photos = sum(len(ids) for _name, ids in chosen)
        ok = self.buttons.button(QDialogButtonBox.StandardButton.Ok)
        ok.setText(_("Set {0} events on {1} photos").format(len(chosen), photos))
        ok.setEnabled(photos > 0)
