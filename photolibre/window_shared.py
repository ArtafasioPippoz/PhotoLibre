"""Ciò che la finestra principale e le sue pagine condividono: colonne della tabella,
il modello delle foto, i passi della guida e qualche aiuto per le etichette."""
from __future__ import annotations

import html
import json
import sys
from pathlib import Path

from PySide6.QtCore import (
    QAbstractTableModel, QItemSelectionModel, QModelIndex, QRectF, Qt, QTimer, Signal,
)
from PySide6.QtGui import QBrush, QFont, QFontMetrics, QIcon, QImage, QPainter, QPen, QPixmap
from PySide6.QtWidgets import QApplication, QLabel, QStyle, QTableView

from photolibre import adjust, core, gallery, labels, search, sidebar, thumbs
from photolibre.i18n import _

NO_ORIGINALS = (_("No originals in this Photos library (thumbnails are skipped): with iCloud "
                  "Photos they may be only in iCloud. In Photos use File → Export → Export "
                  "Unmodified Originals…, then import that folder."))


# Il Finder mostra le cartelle di casa con il nome tradotto, ma sul disco hanno quello
# inglese: chi scrive ~/Immagini intende ~/Pictures.
HOME_NAMES = {
    "Immagini": "Pictures", "Scrivania": "Desktop", "Documenti": "Documents",
    "Download": "Downloads", "Scaricati": "Downloads", "Filmati": "Movies",
    "Musica": "Music", "Applicazioni": "Applications", "Pubblica": "Public",
}


def real_path(path: Path) -> Path:
    """Il percorso vero di uno scritto con i nomi del Finder (es. /Users/me/Immagini/…)."""
    home = Path.home()
    try:
        first, *rest = path.expanduser().relative_to(home).parts
    except ValueError:
        return path
    return home.joinpath(HOME_NAMES.get(first, first), *rest)


COLUMNS = [
    ("file_name", _("File")),
    ("date_taken", _("Date")),
    ("date_source", _("Date source")),
    ("city", _("Place")),
    ("country_code", _("Country")),
    ("latitude", "Lat"),
    ("longitude", "Lon"),
    ("scene", _("Scene")),
    ("scene_group", _("Environment")),
    ("persons", _("People")),
    ("face_count", _("Faces")),
    ("who", _("Who")),
    ("camera_make", _("Make")),
    ("camera_model", _("Model")),
    ("width", _("Width")),
    ("height", _("Height")),
    ("size_bytes", _("Bytes")),
    ("dest_folder", _("Folder")),
    ("source", _("Origin")),
    ("origin_dir", _("Original folder")),
    ("origin_file", _("Original name")),
]


# Subito dopo il nome, perché si controllano riga per riga guardando l'anteprima.
COLUMNS[1:1] = [
    ("rating", _("Rating")),
    ("event", _("Event")),
    ("rank", _("Search")),
    ("rotation", _("Rotation")),
    ("quality", _("Quality")),
    ("quality_note", _("Defects")),
    ("duplicate", _("Duplicate")),
    ("edits", _("Adjustments")),
]


# La miniatura in testa; il nome del file sempre visibile, l'estensione a parte.
COLUMNS.insert(0, ("preview", _("Photo")))
COLUMNS.insert(2, ("extension", _("Extension")))


KEYS = [key for key, _unused in COLUMNS]

#: La colonna che non si può nascondere.
NEVER_HIDDEN = ("file_name",)

#: Lato, in pixel, della miniatura in tabella (sullo schermo è la metà, con due pixel per punto).
PREVIEW_SIDE = 96


# Nascoste finché non si chiedono da Opzioni, per lasciare spazio alle altre.
TECHNICAL_KEYS = ("latitude", "longitude", "camera_make", "camera_model",
                  "width", "height", "size_bytes")


RANK_COL = KEYS.index("rank")


ROTATION_COL = KEYS.index("rotation")


QUALITY_COL = KEYS.index("quality")


DUP_COL = KEYS.index("duplicate")


EDITS_COL = KEYS.index("edits")


RATING_COL = KEYS.index("rating")


PREVIEW_COL = KEYS.index("preview")


FILE_COL = KEYS.index("file_name")


DATE_COL = KEYS.index("date_taken")


#: Le colonne di «Ordina per» nella barra sotto le foto.
SORT_KEYS = ("date_taken", "file_name", "rating", "quality", "city", "event", "persons",
             "size_bytes")


PREVIEW_HEIGHT = 190


# La guida: (pagina della barra, titolo, che cosa fare). Le pagine seguono quest'ordine.
#: La figura della pagina nel riquadro della guida, in punti.
GUIDE_PICTURE = 40


#: Cercando per descrizione si mostrano le foto più pertinenti, a blocchi di queste
#: («Mostra altre» ne aggiunge un blocco).
SEARCH_SHOWN = 200


STEPS = (
    ("folder", _("Create or open your photo library"),
     _("The library is a folder where PhotoLibre keeps your photos, tidied by date.\n"
       "First time? Press “New” and choose a name, for example “My photos”. Next times "
       "press “Open” and pick that folder.")),
    ("copy", _("Import your photos"),
     _("Press “…” and choose the folder, card or disk with the photos, then press "
       "“Import”.\nPhotos are copied: your originals are not touched. Identical files are "
       "imported only once.")),
    ("ai", _("Let PhotoLibre look at the photos"),
     _("Press “Analyze and tag”: quality, fingerprints, search data and AI tags. You need "
       "not wait, jobs queue up.\nHere you also find faces and straighten rotated ones "
       "(“Check rotations”).")),
    ("twins", _("Find duplicates"),
     _("Press “Find duplicates”, look at the groups, then press “Delete marked photos…”: "
       "you see how many before confirming.")),
    ("people", _("Recognize people"),
     _("Press “Find faces” in Analyze, then choose a group in the list to see its photos "
       "and give it a name. Everything stays on this computer.")),
    ("calendar", _("Name the events"),
     _("Select the photos of an event (Shift or {0} for several), then press "
       "“Set event…”.").format("⌘" if sys.platform == "darwin" else "Ctrl")),
    ("filter", _("Filter the photos"),
     _("Show only duplicates, low-quality photos, a year, a place, a person…\n"
       "Mark the photos “Good” or “Discard” as you go.")),
    ("wand", _("Enhance"),
     _("Tools that create new images from your photos.")),
    ("undo", _("Undo"),
     _("Changed your mind? Press “Undo last removal”, or pick an older one.")),
)


UNDATED_OPTIONS = {
    "file": _("Use the file creation date"),
    "vecchie": _("Put in the Old_photos folder"),
}


def rotation_state(row) -> tuple[str, int, bool]:
    """(testo della colonna, gradi orari da mostrare, proposta ancora da rivedere)."""
    chosen, proposed = row["rotation"], row["rot_suggested"]
    if chosen is not None:
        return (_("confirmed {0}° ↻").format(chosen) if chosen else _("left as is")), chosen, False
    if proposed:
        return _("suggested {0}° ↻ ({1:.0%})").format(proposed, row['rot_confidence']), proposed, True
    return ("ok" if proposed == 0 else ""), 0, False


def mark_faces(image: QImage, boxes: list[tuple], request: tuple | None) -> QImage:
    """Una copia dell'immagine con i riquadri dei volti (x, y, w, h in frazioni della
    foto girata), spostati come la foto da specchiatura, raddrizzamento e ritaglio
    (le modifiche della richiesta a thumbs.Loader)."""
    if not boxes or image.isNull():
        return image
    edits = request[2] if request else None
    params = adjust.loads(edits) if edits else {}
    x0, y0, x1, y1 = params.get("crop", (0, 0, 1, 1))
    # La foto di base, prima del ritaglio: per il raddrizzamento conta la sua forma.
    size = (image.width() / (x1 - x0), image.height() / (y1 - y0))
    image = image.copy()
    painter = QPainter(image)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    painter.setPen(QPen(gallery.FACE_COLOUR, max(2, round(min(image.width(), image.height()) / 150))))
    whole = QRectF(0, 0, image.width(), image.height())
    for box in boxes:
        x, y, w, h = adjust.map_box(box, params, size)
        rect = QRectF(x * image.width(), y * image.height(),
                      w * image.width(), h * image.height()).intersected(whole)
        if not rect.isEmpty():
            painter.drawRoundedRect(rect, 4, 4)
    painter.end()
    return image


def quality_level(score: int | None, limits: dict) -> str | None:
    """"bad", "fair" o "good" secondo le soglie delle preferenze."""
    if score is None:
        return None
    return "bad" if score < limits["bad"] else "fair" if score < limits["fair"] else "good"


def dot_icon(colour) -> QIcon:
    pixmap = QPixmap(32, 32)
    pixmap.fill(Qt.GlobalColor.transparent)
    painter = QPainter(pixmap)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    painter.setPen(Qt.PenStyle.NoPen)
    painter.setBrush(colour)
    painter.drawEllipse(6, 6, 20, 20)
    painter.end()
    icon = QIcon()
    for mode in (QIcon.Mode.Normal, QIcon.Mode.Selected):
        icon.addPixmap(pixmap, mode)
    return icon


def who_text(found: list[tuple[int, str | None]]) -> str:
    """I nomi delle persone riconosciute in una foto (i gruppi senza nome no)."""
    return ", ".join(name for _unused, name in found if name)


def cell_value(row, key: str, rank: dict[int, int], who: str = "") -> tuple[str, object]:
    """(testo mostrato, chiave di ordinamento) di una cella."""
    if key == "who":
        return who, who.casefold() or None
    if key == "preview":
        return "", None
    if key == "file_name":  # senza estensione: quella ha la sua colonna
        stem = Path(row["file_name"] or "").stem
        return stem, stem.casefold() or None
    if key == "extension":
        ext = Path(row["file_name"] or "").suffix.lstrip(".").upper()
        return ext, ext.casefold() or None
    if key == "source":
        return ("WhatsApp", "WhatsApp") if search.whatsapp(row) else ("", None)
    if key == "rank":
        position = rank.get(row["id"])
        return ("" if position is None else str(position)), position
    if key == "rotation":
        text = rotation_state(row)[0]
        return text, text or None
    if key == "duplicate":
        if row["dup_group"] is None:
            return "", None
        # Ordinando per questa colonna i gruppi restano uniti, con la foto da tenere in testa.
        return (f"G{row['dup_group']:04d} · {labels.show('dup_kind', row['dup_kind'])}",
                (row["dup_group"], 0 if row["dup_keep"] else 1, row["dup_kind"]))
    if key == "edits":
        return (_("adjusted"), "regolata") if row["edits"] else ("", None)
    if key == "rating":  # ordinando: belle, da rivedere, scartate, poi senza voto
        rating = row["rating"]
        return labels.show("rating", rating), (core.RATINGS.index(rating) if rating in core.RATINGS else None)
    value = row[key]
    if value is None or value == "":
        return "", None
    if key == "date_taken":
        return value.replace("T", " "), value
    if key in ("latitude", "longitude"):
        return f"{value:.5f}", value
    return labels.show(key, str(value)), value.casefold() if isinstance(value, str) else value


class PhotoModel(QAbstractTableModel):
    """Le foto della tabella principale.

    Tiene tutte le foto della sorgente e mostra quelle che passano i filtri, nell'ordine
    dell'intestazione, con le celle vuote sempre in fondo. Le celle si calcolano solo
    quando servono (mostrarle, ordinarle) e restano in memoria: con decine di migliaia
    di foto, crearle tutte in anticipo costava secondi.

    Le foto si contano in due modi: la *posizione* (p) è il numero della foto nel
    modello, che non cambia finché non si rilegge il catalogo; la *riga* (r) è dove si
    vede adesso nella tabella, e cambia con ordine e filtri.
    """

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.headers = [h for _unused, h in COLUMNS]
        self.rank: dict[int, int] = {}  # id -> posizione nella ricerca
        self.people: dict[int, list] = {}  # id -> persone riconosciute
        self.quality = {"bad": 0, "fair": 0}  # soglie per pallino e colore
        self._dots: dict[str, QIcon] = {}
        self._brushes: dict[str, QBrush] = {}
        self._bold = QFont()
        self._bold.setBold(True)
        self._rating_icons: dict[tuple, QIcon] = {}
        self._rows: list = []  # posizione -> riga del catalogo
        self._at: dict[int, int] = {}  # id -> posizione
        self._cells: list[list] = [[] for _unused in KEYS]  # colonna -> (testo, chiave)
        self._order: list[int] = []  # tutte le posizioni, nell'ordine scelto
        self._keep: set[int] | None = None  # le posizioni che passano i filtri (None: tutte)
        self._shown: list[int] = []  # riga -> posizione
        self._row: dict[int, int] | None = None  # posizione -> riga (calcolato quando serve)
        self.sort_column, self.sort_order = DATE_COL, Qt.SortOrder.AscendingOrder
        # Le miniature della colonna Foto: lette in secondo piano; `thumb_request(r)` dà la
        # richiesta della riga r (la impostano le viste, che sanno come si ruota e ritaglia).
        self.thumb_request = None
        self.thumbs = thumbs.Loader(threads=2, parent=self)
        self.thumbs.ready.connect(self._thumb_arrived)
        self._thumb_timer = QTimer(self)
        self._thumb_timer.setSingleShot(True)
        self._thumb_timer.setInterval(40)  # le miniature che arrivano insieme, un solo ridisegno
        self._thumb_timer.timeout.connect(self._repaint_thumbs)

    def _thumb(self, r: int) -> QPixmap | None:
        if self.thumb_request is None:
            return None
        image = self.thumbs.request(self.thumb_request(r))
        if image is None or image.isNull():
            return None
        pixmap = QPixmap.fromImage(image)
        pixmap.setDevicePixelRatio(2)  # generata a PREVIEW_SIDE, mostrata a metà
        return pixmap

    def _thumb_arrived(self, _request, _image) -> None:
        self._thumb_timer.start()

    def _repaint_thumbs(self) -> None:
        if self._shown:
            last = len(self._shown) - 1
            self.dataChanged.emit(self.index(0, PREVIEW_COL), self.index(last, PREVIEW_COL),
                                  [Qt.ItemDataRole.DecorationRole])

    # ----- Qt -----
    def rowCount(self, parent=QModelIndex()) -> int:  # noqa: N802
        return 0 if parent.isValid() else len(self._shown)

    def columnCount(self, parent=QModelIndex()) -> int:  # noqa: N802
        return 0 if parent.isValid() else len(KEYS)

    def headerData(self, section, orientation, role=Qt.ItemDataRole.DisplayRole):  # noqa: N802
        if orientation == Qt.Orientation.Horizontal and role == Qt.ItemDataRole.DisplayRole:
            return self.headers[section]
        return None

    def data(self, index, role=Qt.ItemDataRole.DisplayRole):
        p, c = self._shown[index.row()], index.column()
        if role == Qt.ItemDataRole.DisplayRole:
            return self.cell(p, c)[0]
        if role == Qt.ItemDataRole.DecorationRole:
            if c == PREVIEW_COL:
                return self._thumb(index.row())
            if c == RATING_COL:
                return self._rating_icon(self._rows[p]["rating"])
            if c == QUALITY_COL:
                return self._dots.get(self._level(p))
        elif role == Qt.ItemDataRole.ForegroundRole:
            if c == QUALITY_COL:
                return self._brushes.get(self._level(p))
        elif role == Qt.ItemDataRole.FontRole:
            if c == QUALITY_COL and self._level(p):
                return self._bold
        elif role == Qt.ItemDataRole.ToolTipRole:
            return self._tooltip(p, c)
        elif role == Qt.ItemDataRole.UserRole:
            return self._user_data(p, c)
        return None

    def sort(self, column: int, order=Qt.SortOrder.AscendingOrder) -> None:
        self.sort_column, self.sort_order = column, order
        if self._rows:
            self._sort()
            self._publish()

    # ----- celle -----
    def cell(self, p: int, c: int) -> tuple[str, object]:
        """(testo, chiave di ordinamento) della colonna `c` della foto `p`."""
        column = self._cells[c]
        value = column[p]
        if value is None:
            row, key = self._rows[p], KEYS[c]
            who = who_text(self.people.get(row["id"], [])) if key == "who" else ""
            value = column[p] = cell_value(row, key, self.rank, who)
        return value

    def _level(self, p: int) -> str | None:
        return quality_level(self.cell(p, QUALITY_COL)[1], self.quality)

    def _rating_icon(self, rating: str | None):
        if not rating:
            return None
        dark = QApplication.palette().window().color().lightness() < 128
        icon = self._rating_icons.get((rating, dark))
        if icon is None:
            icon = self._rating_icons[rating, dark] = sidebar.rating_icon(rating, dark)
        return icon

    def _tooltip(self, p: int, c: int) -> str | None:
        """Il percorso sul nome; scene e regolazioni nelle loro celle."""
        row = self._rows[p]
        path = str(row["src_path"])
        if c in (FILE_COL, PREVIEW_COL):
            return path
        if KEYS[c] == "scene" and row["scene_top"]:
            top = json.loads(row["scene_top"])
            return path + _("\n\nTop 5 scenes:\n") + "\n".join(
                f"  {name}: {share:.0%}" for name, share in top)
        if c == EDITS_COL and row["edits"]:
            return path + "\n\n" + adjust.describe(adjust.loads(row["edits"]))
        return None

    def _user_data(self, p: int, c: int):
        row = self._rows[p]
        if c == FILE_COL:
            return row["id"]
        if c == ROTATION_COL:
            return rotation_state(row)[1:]
        if c == EDITS_COL:
            return row["edits"]
        if c == RATING_COL:
            return row["rating"]
        return None

    def set_style(self, quality: dict, dark: bool) -> None:
        """Soglie e colori del punteggio (cambiano con le preferenze e con il tema)."""
        self.quality = quality
        colours = {level: sidebar.quality_colour(level, dark)
                   for level in sidebar.QUALITY_COLOURS}
        self._dots = {level: dot_icon(colour) for level, colour in colours.items()}
        self._brushes = {level: QBrush(colour) for level, colour in colours.items()}
        self._rating_icons = {}
        if self._shown:
            self.dataChanged.emit(self.index(0, 0),
                                  self.index(len(self._shown) - 1, len(KEYS) - 1))

    # ----- le foto -----
    def set_rows(self, rows: list, rank: dict, people: dict) -> None:
        """Tutte le foto da capo, ordinate secondo l'intestazione e senza filtri."""
        self.beginResetModel()
        self.rank, self.people = rank, people
        self._rows = list(rows)
        self._at = {row["id"]: p for p, row in enumerate(self._rows)}
        self._cells = [[None] * len(self._rows) for _unused in KEYS]
        self._order = list(range(len(self._rows)))
        self._keep = None
        self._sort()
        self._shown, self._row = list(self._order), None
        self.endResetModel()

    def append(self, rows: list) -> None:
        """Foto nuove (durante un'importazione): vanno al loro posto nell'ordine. Restano
        nascoste dai filtri finché non si riapplicano."""
        first = len(self._rows)
        for row in rows:
            self._at[row["id"]] = len(self._rows)
            self._rows.append(row)
        for column in self._cells:
            column.extend([None] * len(rows))
        self._order.extend(range(first, len(self._rows)))
        self._sort()
        self._publish()

    def update(self, fresh: dict) -> set[int]:
        """Le foto (id -> riga del catalogo) rilette dopo una modifica. Ritorna gli id
        mostrati in tabella. Se cambia la colonna dell'ordine, le righe si riordinano
        come nella tabella di prima."""
        shown: set[int] = set()
        rows = self._row_map()
        low = high = None
        moved = False
        for row_id, row in fresh.items():
            p = self._at.get(row_id)
            if p is None:
                continue
            before = self.cell(p, self.sort_column)[1]
            self._rows[p] = row
            for column in self._cells:
                column[p] = None
            moved = moved or self.cell(p, self.sort_column)[1] != before
            r = rows.get(p)
            if r is not None:
                shown.add(row_id)
                low = r if low is None else min(low, r)
                high = r if high is None else max(high, r)
        if low is not None:
            self.dataChanged.emit(self.index(low, 0), self.index(high, len(KEYS) - 1))
        if moved:
            self._sort()
            self._publish()
        return shown

    def set_people(self, people: dict) -> None:
        """Le persone riconosciute cambiate: la colonna «Chi» si rifà (e si riordina, se
        è quella dell'ordine)."""
        self.people = people
        column = KEYS.index("who")
        self._cells[column] = [None] * len(self._rows)
        if self._shown:
            self.dataChanged.emit(self.index(0, column),
                                  self.index(len(self._shown) - 1, column))
        if self.sort_column == column and self._rows:
            self._sort()
            self._publish()

    def set_filter(self, keep: set[int] | None) -> None:
        """Le posizioni da mostrare (None: tutte)."""
        if keep is None and self._keep is None and len(self._shown) == len(self._rows):
            return
        self._keep = keep
        self._publish()

    # ----- ordine -----
    def _sort(self) -> None:
        """Ordina tutte le posizioni (partendo dall'ordine attuale, come un ordinamento
        stabile): le chiavi vuote vanno in fondo in entrambi i versi."""
        c = self.sort_column
        keys = [self.cell(p, c)[1] for p in range(len(self._rows))]
        full = [p for p in self._order if keys[p] is not None]
        empty = [p for p in self._order if keys[p] is None]
        descending = self.sort_order == Qt.SortOrder.DescendingOrder
        try:
            full.sort(key=keys.__getitem__, reverse=descending)
        except TypeError:  # tipi diversi nella stessa colonna: si confrontano come testo
            full.sort(key=lambda p: (type(keys[p]).__name__, str(keys[p])), reverse=descending)
        self._order = full + empty

    def _publish(self) -> None:
        """Mostra le foto che passano i filtri nell'ordine scelto. Selezione e riga
        corrente seguono le loro foto; quelle che spariscono escono dalla selezione."""
        keep = self._keep
        shown = self._order if keep is None else [p for p in self._order if p in keep]
        if shown == self._shown:
            return
        self.layoutAboutToBeChanged.emit()
        old = self.persistentIndexList()
        saved = [(self._shown[i.row()], i.column()) for i in old]
        self._shown, self._row = list(shown), None
        rows = self._row_map()
        self.changePersistentIndexList(old, [
            self.index(rows[p], c) if p in rows else QModelIndex() for p, c in saved])
        self.layoutChanged.emit()

    def _row_map(self) -> dict[int, int]:
        if self._row is None:
            self._row = {p: r for r, p in enumerate(self._shown)}
        return self._row

    # ----- lettura -----
    def total(self) -> int:
        return len(self._rows)

    def positions(self) -> range:
        return range(len(self._rows))

    def position(self, r: int) -> int:
        return self._shown[r]

    def record(self, r: int):
        """La riga del catalogo della foto alla riga `r` della tabella."""
        return self._rows[self._shown[r]]

    def record_at(self, p: int):
        return self._rows[p]

    def photo_id(self, r: int) -> int:
        return self._rows[self._shown[r]]["id"]

    def ids(self) -> list[int]:
        """Gli id mostrati, nell'ordine della tabella."""
        return [self._rows[p]["id"] for p in self._shown]

    def text(self, r: int, c: int) -> str:
        return self.cell(self._shown[r], c)[0]

    def key(self, r: int, c: int):
        return self.cell(self._shown[r], c)[1]

    def file_name(self, r: int) -> str:
        """Il nome del file con l'estensione (in tabella sono due colonne)."""
        return self._rows[self._shown[r]]["file_name"] or ""

    def path(self, r: int) -> str:
        return str(self.record(r)["src_path"])

    def rotation(self, r: int) -> tuple[int, bool]:
        """(gradi orari da mostrare, proposta ancora da rivedere)."""
        return rotation_state(self.record(r))[1:]

    def row_of(self, row_id: int | None) -> int | None:
        """La riga mostrata (adesso, con ordine e filtri) di una foto."""
        p = self._at.get(row_id) if row_id is not None else None
        return None if p is None else self._row_map().get(p)

    def next_shown_after(self, row_id: int) -> int | None:
        """La prima riga mostrata che nell'ordine viene dopo la foto `row_id` (anche se
        nascosta); se non c'è, la prima riga."""
        if not self._shown:
            return None
        rank = {p: n for n, p in enumerate(self._order)}
        limit = rank[self._at[row_id]]
        return next((r for r, p in enumerate(self._shown) if rank[p] > limit), 0)


class PhotoTable(QTableView):
    """La tabella delle foto: una vista sul PhotoModel, con i nomi di QTableWidget che
    il resto della finestra usa."""

    def __init__(self, model: PhotoModel, parent=None) -> None:
        super().__init__(parent)
        self.setModel(model)
        self.photos = model
        # Le intestazioni, a ogni ridisegno, chiedono se le loro colonne sono tutte
        # selezionate: con migliaia di righe selezionate sono centinaia di migliaia di
        # chiamate al modello (in Python), un quarto di secondo per ogni clic. Con una
        # selezione loro, sempre vuota, non chiedono nulla; la selezione vera resta
        # quella della tabella.
        for header in (self.horizontalHeader(), self.verticalHeader()):
            header.setSelectionModel(QItemSelectionModel(model, self))

    def rowCount(self) -> int:  # noqa: N802
        return self.photos.rowCount()

    def columnCount(self) -> int:  # noqa: N802
        return self.photos.columnCount()

    def currentRow(self) -> int:  # noqa: N802
        return self.currentIndex().row()

    def fit_columns(self, sample: int = 200) -> None:
        """Colonne larghe quanto il contenuto, misurato su un campione di righe (contare
        tutte le celle di decine di migliaia di foto costava quasi un secondo)."""
        model, header = self.photos, self.horizontalHeader()
        count = model.rowCount()
        step = max(1, count // sample)
        rows = range(0, count, step)
        metrics = self.fontMetrics()
        bold = QFont(self.font())
        bold.setBold(True)
        bold_metrics = QFontMetrics(bold)
        icon = self.iconSize().width() if self.iconSize().isValid() else 16
        margin = 2 * (self.style().pixelMetric(QStyle.PixelMetric.PM_FocusFrameHMargin, None,
                                               self) + 1) + 1
        for c in range(len(KEYS)):
            if self.isColumnHidden(c):
                continue
            measure = bold_metrics if c == QUALITY_COL else metrics
            widest = max((measure.horizontalAdvance(model.text(r, c)) for r in rows), default=0)
            if c in (RATING_COL, QUALITY_COL):
                widest += max(icon, 16) + 7
            header.resizeSection(c, max(widest + margin, header.sectionSizeHint(c)))


def styled_label(text: str, **props) -> QLabel:
    lab = QLabel(text)
    for key, value in props.items():
        lab.setProperty(key, value)
    return lab


def import_status(name: str, count: dict) -> str:
    """La riga di avanzamento dell'importazione: nome del file e conteggi colorati.
    Le voci sommate fanno i file già letti («letti N di totali»); quelle a zero che
    capitano di rado (da copiare, rimosse prima, errori) non si mostrano."""
    parts = [f"<b>{html.escape(name)}</b>"]
    entries = (
        (_("imported: {0}"), count.get("imported", 0), "#007aff", True),
        (_("to copy: {0}"), count.get("waiting", 0), "#8e8e93", False),
        (_("discarded: {0}"), len(count.get("discarded", ())), "#b8860b", True),
        (_("duplicates: {0}"), count.get("duplicates", 0), "#e0342a", True),
        (_("removed before: {0}"), count.get("removed", 0), "#8e8e93", False),
        (_("errors: {0}"), count.get("failed", 0), "#e0342a", False))
    for text, number, colour, always in entries:
        if always or number:
            parts.append(f'<span style="color:{colour}">{text.format(number)}</span>')
    read = sum(number for _text, number, _colour, _always in entries)
    parts.append(_("read {0} of {1}").format(read, count.get("found", 0)))
    return " · ".join(parts)


class PreviewLabel(QLabel):
    """L'anteprima: il doppio clic apre l'editor."""
    double_clicked = Signal()

    def mouseDoubleClickEvent(self, event) -> None:  # noqa: N802
        if event.button() == Qt.MouseButton.LeftButton:
            self.double_clicked.emit()
