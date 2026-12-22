"""I gruppi di doppioni come miniature, al posto della tabella nella pagina Doppioni.

Ogni gruppo si apre e si chiude; per ogni copia: la miniatura, «Tieni» (una sola per
gruppo), «Elimina», e sotto dimensione, risoluzione e cartella. In cima il riepilogo
con lo spazio che si recupera e i pulsanti per contrassegnare tutte le copie o nessuna.
Le miniature si leggono in secondo piano: un HEIC costa decimi di secondo, e con un
centinaio di gruppi aperti la finestra restava bloccata.
"""
from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import QSize, Qt, Signal
from PySide6.QtGui import QImage, QPalette, QPixmap
from PySide6.QtWidgets import (
    QButtonGroup, QCheckBox, QFrame, QGridLayout, QHBoxLayout, QLabel, QPushButton,
    QRadioButton, QScrollArea, QToolButton, QVBoxLayout, QWidget,
)

from photolibre import labels
from photolibre.cards import CardFrame, create_section_title, square_toggle_icon
from photolibre import thumbs
from photolibre.i18n import _

THUMB = 150
COLUMNS = 4  # stanno accanto alla barra in 1280 punti
OPEN_AT_START = 3  # i primi gruppi si aprono da soli


def megabytes(size: int) -> str:
    return _("{0:.1f} MB").format(size / 1_000_000)


class Card(QFrame):
    """Una copia: miniatura, Tieni, Elimina e i dati del file."""

    def __init__(self, row, keep_group: QButtonGroup, view: "DuplicatesView") -> None:
        super().__init__()
        self.row_id = row["id"]
        self.path = row["src_path"]
        self.rotation = row["rotation"] or 0
        self.size = row["size_bytes"] or 0
        self.setObjectName("dupCard")
        self.setFixedWidth(THUMB + 16)
        column = QVBoxLayout(self)
        column.setContentsMargins(4, 4, 4, 4)
        column.setSpacing(2)
        self.image = QLabel()
        self.image.setFixedSize(THUMB, THUMB)
        self.image.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.image.setToolTip(self.path)
        self.image.setCursor(Qt.CursorShape.PointingHandCursor)
        self.image.mousePressEvent = lambda _event: view.opened.emit(self.row_id)
        column.addWidget(self.image)
        self.keep = QRadioButton(_("Keep"))
        self.keep.setToolTip(_("The copy that stays: the others are compared with it"))
        keep_group.addButton(self.keep, self.row_id)
        self.delete = QCheckBox(_("Delete"))
        self.delete.toggled.connect(view._recount)
        row_buttons = QHBoxLayout()
        row_buttons.setSpacing(4)
        row_buttons.addWidget(self.keep)
        row_buttons.addWidget(self.delete)
        column.addLayout(row_buttons)
        size = (f"{row['width']}×{row['height']}" if row["width"] and row["height"]
                else _("size unknown"))
        info = QLabel(f"{megabytes(self.size)} · {size}\n{Path(self.path).parent.name}")
        info.setProperty("muted", "true")
        info.setToolTip(str(Path(self.path).parent))
        column.addWidget(info)
        self.good = row["rating"] == "bella"
        if self.good:
            info.setText(info.text() + "\n★ " + _("rated Good"))
        self.set_keeper(bool(row["dup_keep"]))

    def set_keeper(self, keeper: bool) -> None:
        was_keeper = bool(self.property("keeper"))
        self.setProperty("keeper", keeper)  # bordo colorato: è la copia che resta
        self.style().unpolish(self)
        self.style().polish(self)
        self.keep.setChecked(keeper)
        if keeper:
            self.delete.setChecked(False)
        elif was_keeper and not self.good:
            # Era quella da tenere e ora è una copia: come le altre, da eliminare.
            self.delete.setChecked(True)
        self.delete.setEnabled(not keeper)

    @property
    def request(self) -> tuple:
        """La miniatura da chiedere a thumbs.Loader."""
        return (self.path, self.rotation, None, THUMB, THUMB)

    def show_image(self, image: QImage) -> None:
        """La miniatura arrivata; vuota se il file non si legge."""
        if image.isNull():
            self.image.setText(_("Preview not available"))
        else:
            self.image.setPixmap(QPixmap.fromImage(image))


class Group(QWidget):
    """Intestazione che apre e chiude, e sotto le copie in righe da COLUMNS."""

    def __init__(self, number: int, rows: list, view: "DuplicatesView") -> None:
        super().__init__()
        self.number = number
        self.view = view
        column = QVBoxLayout(self)
        column.setContentsMargins(0, 0, 0, 4)
        column.setSpacing(2)
        kinds = sorted({labels.show("dup_kind", r["dup_kind"]) for r in rows
                        if not r["dup_keep"]})
        # Come le schede di ChartLibre: il titolo sopra un riquadro grigio, e un
        # quadratino (più / meno) che apre e chiude.
        head = QHBoxLayout()
        head.setContentsMargins(0, 0, 0, 0)
        head.setSpacing(6)
        self.header = QToolButton()
        self.header.setObjectName("groupToggle")
        self.header.setCheckable(True)
        self.header.setAutoRaise(True)
        self.header.setFixedSize(18, 18)
        self.header.setIconSize(QSize(14, 14))
        self.header.toggled.connect(self._toggled)
        self.title = create_section_title(_("Group {0} · {1} copies · {2}").format(
            number, len(rows), ", ".join(kinds)), self)
        self.title.setCursor(Qt.CursorShape.PointingHandCursor)
        self.title.mousePressEvent = lambda _event: self.header.toggle()
        self.header.setToolTip(self.title.text())
        head.addWidget(self.header, 0, Qt.AlignmentFlag.AlignVCenter)
        head.addWidget(self.title, 0, Qt.AlignmentFlag.AlignVCenter)
        head.addStretch(1)
        column.addLayout(head)
        self.body = CardFrame(self)
        grid = QGridLayout()
        grid.setContentsMargins(0, 0, 0, 0)
        grid.setHorizontalSpacing(6)
        grid.setVerticalSpacing(6)
        grid.setAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignTop)
        self.body.layout().addLayout(grid)
        self.keep_group = QButtonGroup(self)
        self.cards: list[Card] = []
        for i, row in enumerate(rows):
            card = Card(row, self.keep_group, view)
            self.cards.append(card)
            grid.addWidget(card, i // COLUMNS, i % COLUMNS)
        self.keep_group.idClicked.connect(self._keep_clicked)
        self.body.setVisible(False)
        column.addWidget(self.body)
        self._paint_toggle(False)

    def _paint_toggle(self, opened: bool) -> None:
        colour = self.title.palette().color(QPalette.ColorRole.WindowText)
        self.header.setIcon(square_toggle_icon(opened=opened, color=colour))

    def _toggled(self, on: bool) -> None:
        self._paint_toggle(on)
        if on:
            for card in self.cards:
                self.view.load(card)
            self.view.expanded.add(self.number)
        else:
            self.view.expanded.discard(self.number)
        self.body.setVisible(on)

    def _keep_clicked(self, row_id: int) -> None:
        for card in self.cards:
            card.set_keeper(card.row_id == row_id)
        self.view.keeper_changed.emit(self.number, row_id)
        self.view._recount()


class DuplicatesView(QScrollArea):
    keeper_changed = Signal(int, int)  # gruppo, nuova foto da tenere
    opened = Signal(int)  # foto cliccata
    changed = Signal()  # le caselle Elimina sono cambiate

    def __init__(self) -> None:
        super().__init__()
        self.setWidgetResizable(True)
        self.setFrameShape(QFrame.Shape.StyledPanel)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        body = QWidget()
        self._column = QVBoxLayout(body)
        self._column.setContentsMargins(8, 8, 8, 8)
        self._column.setSpacing(4)
        top = QHBoxLayout()
        self.summary = QLabel("")
        self.summary.setProperty("sectionTitle", True)
        self._column.addWidget(self.summary)  # da solo: accanto, i pulsanti uscivano
        self.mark_all = QPushButton(_("Mark all"))
        self.mark_all.setToolTip(_("Ticks “Delete” on every copy, similar shots included. "
                                   "The photo to keep of each group and the ones rated "
                                   "“Good” stay unticked."))
        self.mark_all.clicked.connect(lambda: self._mark(True))
        self.unmark_all = QPushButton(_("Unmark all"))
        self.unmark_all.setToolTip(_("Removes the “Delete” tick from every copy"))
        self.unmark_all.clicked.connect(lambda: self._mark(False))
        top.addWidget(self.mark_all)
        top.addWidget(self.unmark_all)
        top.addStretch(1)
        self.open_all = QPushButton(_("Expand all"))
        self.open_all.clicked.connect(lambda: self._open_all(True))
        self.close_all = QPushButton(_("Collapse all"))
        self.close_all.clicked.connect(lambda: self._open_all(False))
        top.addWidget(self.open_all)
        top.addWidget(self.close_all)
        self._column.addLayout(top)
        self._groups_box = QVBoxLayout()
        self._groups_box.setSpacing(2)
        self._column.addLayout(self._groups_box)
        self._column.addStretch(1)
        self.setWidget(body)
        body.setStyleSheet(
            "QFrame#dupCard { border: 2px solid transparent; border-radius: 6px; }"
            "QFrame#dupCard[keeper=\"true\"] { border-color: palette(highlight); }")
        self.groups: list[Group] = []
        self.expanded: set[int] | None = None  # None: ancora mai riempita
        self._proposed: set[int] = set()  # le copie spuntate dal programma
        self.loader = thumbs.Loader(threads=2, parent=self)
        self.loader.ready.connect(self._arrived)
        self._waiting: dict[tuple, list[Card]] = {}  # richiesta -> copie che la aspettano

    def load(self, card: Card) -> None:
        """Chiede la miniatura di una copia, se non c'è già: arriva appena è pronta."""
        if not card.image.pixmap().isNull():
            return
        image = self.loader.request(card.request)
        if image is not None:
            card.show_image(image)
        else:
            self._waiting.setdefault(card.request, []).append(card)

    def _arrived(self, request: tuple, image: QImage) -> None:
        for card in self._waiting.pop(request, []):
            card.show_image(image)

    def choices(self) -> dict[int, bool]:
        """Le spunte cambiate a mano rispetto alla proposta: id -> spuntata."""
        return {card.row_id: card.delete.isChecked() for card in self.cards()
                if card.delete.isEnabled()
                and card.delete.isChecked() != (card.row_id in self._proposed)}

    def forget_choices(self) -> None:
        """Una ricerca nuova riparte dalla proposta."""
        self._proposed = set(self.checked_ids())

    def set_groups(self, rows: list, proposed: set[int]) -> None:
        """Rifà i gruppi dalle righe del catalogo; spunta «Elimina» sulle proposte, ma le
        spunte messe o tolte a mano restano: una copia da conservare non torna spuntata
        dopo aver eliminato le altre."""
        by_hand = self.choices()
        self._proposed = set(proposed)
        self.loader.drop_pending()
        self._waiting.clear()  # quelle copie stanno per sparire
        for group in self.groups:
            group.setParent(None)
            group.deleteLater()
        self.groups = []
        by_group: dict[int, list] = {}
        for row in rows:
            if row["dup_group"] is not None:
                by_group.setdefault(row["dup_group"], []).append(row)
        first = self.expanded is None
        if first:
            self.expanded = set()
        for number, members in sorted(by_group.items()):
            if len(members) < 2:
                continue
            members.sort(key=lambda r: (0 if r["dup_keep"] else 1, r["file_name"]))
            group = Group(number, members, self)
            for card in group.cards:
                card.delete.blockSignals(True)
                card.delete.setChecked(card.delete.isEnabled() and by_hand.get(
                    card.row_id, card.row_id in proposed))
                card.delete.blockSignals(False)
            self._groups_box.addWidget(group)
            self.groups.append(group)
            if number in self.expanded or (first and len(self.groups) <= OPEN_AT_START):
                group.header.setChecked(True)
        if not self.groups:
            self.summary.setText(_("No duplicates: press “Find duplicates”."))
        for button in (self.mark_all, self.unmark_all, self.open_all, self.close_all):
            button.setEnabled(bool(self.groups))
        self._recount()

    def set_proposed(self, proposed: set[int]) -> None:
        self._proposed = set(proposed)
        self._tick(proposed)

    def _mark(self, on: bool) -> None:
        self._tick({card.row_id for card in self.cards() if on and not card.good})

    def _tick(self, ids: set[int]) -> None:
        """Spunta «Elimina» solo su queste copie (mai su quella da tenere)."""
        for card in self.cards():
            if card.delete.isEnabled():
                card.delete.blockSignals(True)
                card.delete.setChecked(card.row_id in ids)
                card.delete.blockSignals(False)
        self._recount()

    def cards(self) -> list[Card]:
        return [card for group in self.groups for card in group.cards]

    def checked_ids(self) -> list[int]:
        return [card.row_id for card in self.cards() if card.delete.isChecked()]

    def _open_all(self, on: bool) -> None:
        for group in self.groups:
            group.header.setChecked(on)

    def _recount(self) -> None:
        if not self.groups:
            return
        checked = [card for card in self.cards() if card.delete.isChecked()]
        self.summary.setText(_("{0} groups · {1} copies to delete · {2} recoverable").format(
            len(self.groups), len(checked), megabytes(sum(card.size for card in checked))))
        self.changed.emit()
