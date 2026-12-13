"""La finestra degli eventi intelligenti: una riga per gruppo di foto, con il nome
proposto (modificabile), quando, quante foto, perché quel nome e, per concerti ed
eventi pubblici, «Cerca sul web». Sotto, le miniature del gruppo scelto."""
from __future__ import annotations

from PySide6.QtCore import QUrl, Qt
from PySide6.QtGui import QDesktopServices, QPixmap
from PySide6.QtWidgets import (
    QDialog, QDialogButtonBox, QHBoxLayout, QHeaderView, QLabel, QPushButton, QScrollArea,
    QTableWidget, QTableWidgetItem, QVBoxLayout, QWidget,
)

from photolibre import smart_events, thumbs
from photolibre.i18n import _

THUMB = 96
SHOWN = 10  # miniature del gruppo scelto


def _when(p: dict) -> str:
    start, end = p["start"], p["end"]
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
            "birthday, who is there. Double-click a name to change it, untick "
            "the ones you do not want."))
        note.setWordWrap(True)
        column.addWidget(note)
        self.table = QTableWidget(len(proposals), 5)
        self.table.setHorizontalHeaderLabels(
            [_("Event"), _("When"), _("Photos"), _("Why this name"), ""])
        self.table.verticalHeader().setVisible(False)
        self.table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        self.table.setSelectionMode(QTableWidget.SelectionMode.SingleSelection)
        header = self.table.horizontalHeader()
        header.setSectionResizeMode(0, QHeaderView.ResizeMode.Interactive)
        for c in (1, 2, 4):
            header.setSectionResizeMode(c, QHeaderView.ResizeMode.ResizeToContents)
        header.setSectionResizeMode(3, QHeaderView.ResizeMode.Stretch)
        for r, p in enumerate(proposals):
            name = QTableWidgetItem(p["name"])
            name.setFlags(name.flags() | Qt.ItemFlag.ItemIsUserCheckable
                          | Qt.ItemFlag.ItemIsEditable)
            name.setCheckState(Qt.CheckState.Checked)
            self.table.setItem(r, 0, name)
            for c, text in ((1, _when(p)), (2, str(len(p["ids"]))), (3, smart_events.why(p))):
                item = QTableWidgetItem(text)
                item.setFlags(item.flags() & ~Qt.ItemFlag.ItemIsEditable)
                if c == 3:
                    item.setToolTip(text)
                self.table.setItem(r, c, item)
            url = smart_events.search_url(p)
            if url:
                search = QPushButton(_("Search the web"))
                search.setToolTip(_("Opens a search in your browser with the kind of event, "
                                    "the town and the day: who played, which match it was. "
                                    "Nothing is sent until you press it."))
                search.clicked.connect(
                    lambda _checked=False, u=url: QDesktopServices.openUrl(QUrl(u)))
                self.table.setCellWidget(r, 4, search)
        self.table.setColumnWidth(0, 280)
        self.table.itemChanged.connect(lambda _item: self._update())
        self.table.currentCellChanged.connect(lambda row, *_unused: self._show(row))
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
        if proposals:
            self.table.selectRow(0)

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
