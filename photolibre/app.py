"""Interfaccia PySide6 di PhotoLibre (stile macOS da ChartLibre)."""
from __future__ import annotations

import atexit
import gc
import html
import json
import os
import signal
import sys
import time
import weakref
from collections import Counter
from pathlib import Path

from PySide6.QtCore import (
    QAbstractTableModel, QDate, QItemSelection, QModelIndex, QItemSelectionModel, QRectF, QSize, QThread, Qt, QTimer, QUrl, Signal,
)
from PySide6.QtGui import (
    QAction, QBrush, QDesktopServices, QFont, QFontMetrics, QIcon, QImage, QKeySequence, QPainter,
    QPen, QPixmap, QShortcut,
)
from PySide6.QtWidgets import (
    QPushButton,
    QToolButton,
    QAbstractSpinBox, QApplication, QCheckBox, QComboBox, QDateEdit, QDialog, QFileDialog,
    QHBoxLayout, QHeaderView, QInputDialog, QLabel, QLineEdit, QMainWindow, QMenu, QMessageBox,
    QProgressBar,
    QProgressDialog, QButtonGroup, QRadioButton,
    QSizePolicy, QSpinBox, QDoubleSpinBox, QStackedWidget, QStyle, QTableView, QVBoxLayout, QWidget,
    QGridLayout,
)

from photolibre import (adjust, core, labels, openwith, prefs, search, sidebar,
                         tagging, themes)
from photolibre.cards import StepBar
from photolibre.compare_dialog import CompareDialog
from photolibre.geometry_dialog import GeometryDialog
from photolibre.duplicates_view import DuplicatesView
from photolibre.events_dialog import ASSIGN as ASSIGN_EVENT, DELETE as DELETE_EVENT
from photolibre.events_dialog import SetEventDialog
from photolibre.event_covers import EventCovers
from photolibre.smart_events_dialog import SmartEventsDialog
from photolibre import discarded_dialog, gallery
from photolibre.discarded_dialog import DiscardedDialog
from photolibre.place_dialog import PlaceDialog
from photolibre.export_dialog import ExportDialog
from photolibre.info_dialog import InfoDialog
from photolibre import toolbar
from photolibre.people_panel import PeoplePanel
from photolibre.preferences import PreferencesDialog
from photolibre.viewer import PhotoViewer
from photolibre import about, background, cloud, i18n, repository, upscale
from photolibre import smart_events, thumbs, tickets, tools, visual
from photolibre import priority
from photolibre.i18n import _

NO_ORIGINALS = (_("No originals in this Photos library (thumbnails are skipped): with iCloud "
                  "Photos they may be only in iCloud. In Photos use File → Export → Export "
                  "Unmodified Originals…, then import that folder."))

# Il Finder mostra le cartelle di casa con il nome tradotto, ma sul disco hanno quello
# inglese: chi scrive ~/Immagini intende ~/Pictures.
_HOME_NAMES = {
    "Immagini": "Pictures", "Scrivania": "Desktop", "Documenti": "Documents",
    "Download": "Downloads", "Scaricati": "Downloads", "Filmati": "Movies",
    "Musica": "Music", "Applicazioni": "Applications", "Pubblica": "Public",
}


def _real_path(path: Path) -> Path:
    """Il percorso vero di uno scritto con i nomi del Finder (es. /Users/me/Immagini/…)."""
    home = Path.home()
    try:
        first, *rest = path.expanduser().relative_to(home).parts
    except ValueError:
        return path
    return home.joinpath(_HOME_NAMES.get(first, first), *rest)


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
KEYS = [key for key, _unused in COLUMNS]
# Nascoste finché non si chiedono da Opzioni, per lasciare spazio alle altre.
TECHNICAL_KEYS = ("latitude", "longitude", "camera_make", "camera_model",
                  "width", "height", "size_bytes")
RANK_COL = KEYS.index("rank")
ROTATION_COL = KEYS.index("rotation")
QUALITY_COL = KEYS.index("quality")
DUP_COL = KEYS.index("duplicate")
EDITS_COL = KEYS.index("edits")
RATING_COL = KEYS.index("rating")
DATE_COL = KEYS.index("date_taken")

#: Le colonne di «Ordina per» nella barra sotto le foto.
SORT_KEYS = ("date_taken", "file_name", "rating", "quality", "city", "event", "persons",
             "size_bytes")

PREVIEW_HEIGHT = 190

# La guida: (pagina della barra, titolo, che cosa fare). Le pagine seguono quest'ordine.
#: La figura della pagina nel riquadro della guida, in punti.
GUIDE_PICTURE = 40
#: Cercando per descrizione si mostrano le foto più pertinenti, fino a queste.
SEARCH_SHOWN = 60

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
     _("Press “Find duplicates”, look at the groups, then press “Delete duplicates…”: "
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
        if c == 0:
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
        if c == 0:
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

    def path(self, r: int) -> str:
        return str(self.record(r)["src_path"])

    def rotation(self, r: int) -> tuple[int, bool]:
        """(gradi orari da mostrare, proposta ancora da rivedere)."""
        return rotation_state(self.record(r))[1:]

    def has(self, row_id: int | None) -> bool:
        return row_id in self._at

    def row_of(self, row_id: int | None) -> int | None:
        """La riga mostrata (adesso, con ordine e filtri) di una foto."""
        p = self._at.get(row_id) if row_id is not None else None
        return None if p is None else self._row_map().get(p)

    def order_of(self, row_id: int) -> int:
        """Il posto della foto nell'ordine scelto, contando anche quelle nascoste."""
        return self._order.index(self._at[row_id])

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


def _label(text: str, **props) -> QLabel:
    lab = QLabel(text)
    for key, value in props.items():
        lab.setProperty(key, value)
    return lab


def _import_status(name: str, count: dict) -> str:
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


#: I thread in secondo piano ancora vivi (Job e FileCheck).
_THREADS: weakref.WeakSet = weakref.WeakSet()


@atexit.register
def _stop_threads() -> None:
    """All'uscita di Python ferma e aspetta i thread ancora in corsa. Uno script che
    esce mentre un lavoro gira (la finestra rimanda la chiusura) altrimenti fa
    distruggere a PySide un QThread vivo, e Qt interrompe tutto («QThread: Destroyed
    while thread is still running»). Registrata dopo PySide, gira prima della sua
    pulizia."""
    for thread in list(_THREADS):
        try:
            if not thread.isRunning():
                continue
            thread.cancelled = thread.stopped = True
            thread.wait(30000)
        except RuntimeError:  # l'oggetto C++ è già stato distrutto
            pass


class Job(QThread):
    """Un lavoro lungo (analisi AI) che gira fuori dalla finestra.

    Ha un suo collegamento al catalogo, perché SQLite non si usa da due thread insieme.
    `work(catalog, tick)` fa il lavoro; `tick` aggiorna l'avanzamento e ritorna False
    quando si chiede di fermarsi: quanto fatto fin lì resta salvato.
    """
    progress = Signal(int, int, str)

    def __init__(self, db_path: Path, work, parent=None):
        super().__init__(parent)
        self.db_path = db_path
        self.work = work
        self.cancelled = False
        self.result = None
        self.error: Exception | None = None
        self._last = 0.0
        _THREADS.add(self)

    def tick(self, i: int, n: int, name: str) -> bool:
        # Al massimo 20 aggiornamenti al secondo: con file piccoli ne arriverebbero
        # migliaia, e la finestra passerebbe il tempo a ridisegnare la barra.
        now = time.monotonic()
        if now - self._last >= 0.05 or (n and i >= n):
            self._last = now
            self.progress.emit(i, n, name)
        return not self.cancelled

    def run(self) -> None:
        priority.lower()
        catalog = None
        try:
            catalog = core.Catalog(self.db_path)
            self.result = self.work(catalog, self.tick)
        except Exception as exc:  # il messaggio si mostra nella finestra, a lavoro finito
            self.error = exc
        finally:
            if catalog:
                catalog.close()


class FileCheck(QThread):
    """Conta in secondo piano i file solo nel cloud e quelli mancanti o vuoti: con decine
    di migliaia di foto su un disco esterno (magari occupato da una scansione) sono
    altrettante letture del disco, che non devono fermare la finestra."""
    counted = Signal(int, bool, int, int)  # giro, sincronizzata, solo nel cloud, assenti

    def __init__(self, turn: int, root: Path | None, rows: list[dict], parent=None):
        super().__init__(parent)
        self.turn, self.root, self.rows = turn, root, rows
        self.stopped = False
        _THREADS.add(self)

    def run(self) -> None:
        priority.lower()
        synced = self.root is not None and cloud.is_synced(self.root)
        missing = absent = 0
        for row in self.rows:  # una sola lettura per file, per entrambi i conteggi
            if self.stopped:
                return
            try:
                info = os.stat(row["src_path"])
            except OSError:
                absent += 1
                continue
            missing += bool(getattr(info, "st_flags", 0) & cloud.DATALESS)
            if info.st_size <= 0 or (row["size_bytes"] and info.st_size != row["size_bytes"]):
                absent += 1
        self.counted.emit(self.turn, synced, missing, absent)


class PreviewLabel(QLabel):
    """L'anteprima: il doppio clic apre l'editor."""
    double_clicked = Signal()

    def mouseDoubleClickEvent(self, event) -> None:  # noqa: N802
        if event.button() == Qt.MouseButton.LeftButton:
            self.double_clicked.emit()


class MainWindow(QMainWindow):
    def __init__(self) -> None:
        super().__init__()
        self.setWindowTitle("PhotoLibre")
        # Compatta, da portatile; mai più grande dello schermo.
        screen = QApplication.primaryScreen().availableGeometry()
        self.resize(min(1120, screen.width() - 40), min(720, screen.height() - 40))
        self.setMinimumSize(860, 520)
        # Il Mac può passare da chiaro a scuro da solo (aspetto automatico): con il tema
        # «come il sistema» i colori lo seguono. Il segnale arriva più volte di fila,
        # si applica una sola volta, a cambio finito.
        self._scheme_timer = QTimer(self, singleShot=True, interval=150)
        self._scheme_timer.timeout.connect(self._system_scheme_changed)
        QApplication.styleHints().colorSchemeChanged.connect(self._scheme_timer.start)
        self.catalog: core.Catalog | None = None
        self.search_rank: dict[int, int] | None = None  # id -> posizione, se c'è una ricerca
        self.search_limited = False  # per descrizione si mostrano solo le prime
        self.viewer: PhotoViewer | None = None
        self.people_panel: PeoplePanel | None = None
        # Una persona scartata scelta nel pannello Persone: (id, nome, id delle sue foto).
        # Non sta nel filtro per persona, che mostra solo quelle non scartate.
        self._discarded_person: tuple[int, str, set[int]] | None = None
        # I riquadri dei volti della persona scelta, per il mosaico: (persona, riquadri).
        self._boxes_cache: tuple[int | None, dict] = (None, {})
        self._operation: QProgressDialog | None = None  # il lavoro in corso (con finestra)
        self._extra_duplicates: set[int] = set()  # doppioni oltre a quello da tenere
        self._whatsapp: set[int] = set()  # foto salvate da WhatsApp
        self._job: Job | None = None  # l'analisi AI in corso, in secondo piano
        self._close_requested = False
        self._queue: list[tuple[str, object]] = []  # (nome, funzione che avvia il lavoro)
        self._queued = False  # True mentre parte un lavoro dalla coda: niente domande
        self._who: dict[int, list] = {}  # id foto -> persone riconosciute
        self._meta: dict[int, tuple] = {}  # id -> (anno, mese, giorno, luogo, paese)
        self._rows: dict = {}  # id -> riga del catalogo, come mostrata in tabella
        self._last_id = 0  # la riga più recente del catalogo già in tabella
        self._file_checks = 0  # giri del controllo dei file: vale solo l'ultimo
        self._checks: list[FileCheck] = []
        # Anteprime lette in secondo piano: la finestra non aspetta il disco.
        thumbs.configure(prefs.get("cache").get("thumbs_mb", thumbs.DEFAULT_MB))
        self.preview_loader = thumbs.Loader(threads=2, parent=self)
        self.preview_loader.ready.connect(self._preview_arrived)
        self._preview_request: tuple | None = None
        self._single_request: tuple | None = None
        # I volti della persona scelta da segnare nell'anteprima e nella foto singola.
        self._preview_faces: list[tuple] = []
        self._single_faces: list[tuple] = []
        self._preview_timer = QTimer(self)  # un solo aggiornamento per più segnali di fila
        self._preview_timer.setSingleShot(True)
        self._preview_timer.timeout.connect(self._show_preview_now)
        self._count_timer = QTimer(self)  # i conteggi dopo i voti: uno solo per più voti
        self._count_timer.setSingleShot(True)
        self._count_timer.setInterval(300)
        self._count_timer.timeout.connect(self._show_removal_count)
        self._live_timer = QTimer(self)  # durante un'importazione: le foto nuove in tabella
        self._live_timer.setInterval(4000)
        self._live_timer.timeout.connect(self._append_new_rows)
        self.quality = prefs.get("quality")
        self.face_prefs = prefs.get("faces")
        self.conversion = prefs.get("conversion")
        self.removal = prefs.get("removal")
        # L'ultimo lavoro di Migliora, per «Undo last edit»: titolo, lotto degli originali
        # tolti («Modify the current photo») e immagini nuove («Create a new image»).
        self._last_edit: dict | None = None
        self.repository_path = ""

        self._build_ui()

        # Ripristina prima di collegare i segnali, altrimenti ogni valore si risalva.
        self._restore_ui()
        for changed in (self.src_edit.editingFinished, self.template_edit.editingFinished,
                       self.layout_box.currentIndexChanged,
                       self.undated_box.currentIndexChanged):
            changed.connect(lambda *_unused: self._save_ui())
        # Il metodo senza argomenti, non una lambda *args: PySide convertirebbe ogni volta
        # la selezione in Python, e con migliaia di righe selezionate costava 1/4 di secondo.
        self.table.selectionModel().selectionChanged.connect(self.show_preview)
        self.table.selectionModel().currentChanged.connect(self.show_preview)
        self.table.doubleClicked.connect(lambda index: self.open_viewer(index.row()))
        for rating, (*_unused, key) in sidebar.RATINGS.items():
            for view in (self.table, self.mosaic, self.single):
                QShortcut(QKeySequence(key), view,
                          lambda r=rating: self.toggle_rating(r),
                          context=Qt.ShortcutContext.WidgetShortcut)
        # Cmd+Z (Ctrl+Z su Windows e Linux) annulla l'ultimo strumento di Migliora, solo
        # con le foto in primo piano: nei campi di testo resta l'annulla del testo.
        for view in (self.table, self.mosaic, self.single):
            QShortcut(QKeySequence(QKeySequence.StandardKey.Undo), view, self.undo_last_edit,
                      context=Qt.ShortcutContext.WidgetShortcut)
        self.table.horizontalHeader().sortIndicatorChanged.connect(lambda *_unused: self.apply_filter())
        self.table.horizontalHeader().sortIndicatorChanged.connect(self.sort_box.follow)
        header = self.table.horizontalHeader()
        self.sort_box.follow(header.sortIndicatorSection(), header.sortIndicatorOrder())
        for view in (self.table, self.mosaic, self.single):
            QShortcut(QKeySequence("Ctrl+I"), view, self.show_info,
                      context=Qt.ShortcutContext.WidgetShortcut)

        options_menu = self.menuBar().addMenu(_("Options"))
        preferences_action = options_menu.addAction(_("Preferences…"), self.open_preferences)
        preferences_action.setShortcut(QKeySequence(QKeySequence.StandardKey.Preferences))
        options_menu.addAction(_("Model and settings…"), self.open_model_dialog)
        self.technical_action = options_menu.addAction(_("Show technical columns"))
        self.technical_action.setToolTip(_("Coordinates, make, model and size"))
        self.technical_action.setCheckable(True)
        self.technical_action.setChecked(self._technical_saved)
        self._show_technical(self._technical_saved)
        self.technical_action.toggled.connect(self._technical_toggled)
        # Aiuto: il manuale nel browser e le informazioni. Sul Mac «Informazioni su
        # PhotoLibre» va da sé nel menu dell'applicazione (AboutRole).
        help_menu = self.menuBar().addMenu(_("Help"))
        manual_action = help_menu.addAction(_("PhotoLibre manual"), self.open_manual)
        manual_action.setShortcut(QKeySequence(QKeySequence.StandardKey.HelpContents))
        about_action = help_menu.addAction(_("About PhotoLibre"), self.show_about)
        about_action.setMenuRole(QAction.MenuRole.AboutRole)
        # La stessa voce anche con il clic destro sulle intestazioni e sulla tabella,
        # dove sta insieme a «Apri con».
        header = self.table.horizontalHeader()
        header.setContextMenuPolicy(Qt.ContextMenuPolicy.ActionsContextMenu)
        header.addAction(self.technical_action)
        self.table.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.table.customContextMenuRequested.connect(self._table_menu)
        self.preview.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.preview.customContextMenuRequested.connect(self._preview_menu)

        saved = prefs.get("window").get("view", "table")
        if saved in self.view_buttons:
            self.set_view(saved)
        self.open_repository(self.repository_path)
        self.sidebar.select("copy" if self.catalog else "folder")

    def open_manual(self) -> None:
        if not about.open_manual():
            self.status.setText(_("The manual is missing: it should be in the docs folder."))

    def show_about(self) -> None:
        about.AboutDialog(self).exec()

    # ---------- costruzione della finestra ----------
    def _build_ui(self) -> None:
        """Barra e pannello (anteprima, opzioni) a sinistra, come in ChartLibre;
        guida, ricerca e tabella a destra."""
        root = QWidget()
        self.setCentralWidget(root)
        outer = QHBoxLayout(root)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)
        main = self._build_main()

        self.sidebar = sidebar.SideBar(self._build_preview())
        self.sidebar.selected.connect(self._show_step)
        self.sidebar.selected.connect(self._page_changed)
        self.sidebar.add_home(_("Home"), _("Only the photos: hides the side panel; choose a "
                                           "page to see it again"))
        # I campi dell'importazione nascono per primi; i filtri (bad_spin) prima di Analizza.
        pages = (
            ("folder", _("Library"), STEPS[0][1], self._repository_panel),
            ("copy", _("Import"), STEPS[1][1], self._import_panel),
            ("ai", _("Analyze"), STEPS[2][1], self._analyze_panel),
            ("twins", _("Duplicates"), STEPS[3][1], self._duplicates_panel),
            ("people", _("People"), STEPS[4][1], self._people_panel),
            ("calendar", _("Events"), STEPS[5][1], self._events_panel),
            ("filter", _("Filters"), STEPS[6][1], self._filter_panel),
            ("wand", _("Enhance"), STEPS[7][1], self._enhance_panel),
            ("undo", _("Undo"), STEPS[8][1], self._undo_panel),
        )
        # Le soglie dei filtri servono ad Analizza: la loro pagina nasce prima.
        filters = self._filter_panel()
        for key, title, tooltip, panel in pages:
            self.sidebar.add_page(key, title, tooltip,
                                  filters if key == "filter" else panel())
        self.sidebar.add_action("settings", _("Preferences"), _("Application preferences"),
                                self.open_preferences)
        outer.addWidget(self.sidebar)
        outer.addWidget(main, 1)

    def _build_main(self) -> QWidget:
        main = QWidget()
        column = QVBoxLayout(main)
        column.setContentsMargins(8, 12, 12, 8)
        column.setSpacing(8)

        self._step = 0
        self.guide = QWidget()
        self.guide.setObjectName("inspectorSectionBody")
        self.guide.setProperty("card", True)
        self.guide.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        # Come il riquadro dell'analisi guidata di ChartLibre: la figura della pagina a
        # sinistra, titolo, testo e la barretta dei passi; Indietro e Avanti a destra.
        guide = QHBoxLayout(self.guide)
        guide.setContentsMargins(12, 10, 8, 10)
        guide.setSpacing(12)
        self.guide_picture = QLabel()
        self.guide_picture.setFixedSize(GUIDE_PICTURE, GUIDE_PICTURE)
        self.guide_steps = StepBar(len(STEPS))
        self.guide_title = _label("", sectionTitle=True)
        self.guide_text = _label("")
        self.guide_text.setWordWrap(True)
        self.guide_back = sidebar.glyph(
            sidebar.button(_("Back"), lambda: self._move_step(-1)), "chevron_left")
        self.guide_next = sidebar.glyph(
            sidebar.button(_("Next"), lambda: self._move_step(1), primary=True),
            "chevron_right", trailing=True)
        row = QHBoxLayout()
        row.setSpacing(6)
        for button in (self.guide_back, self.guide_next):
            button.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
            row.addWidget(button)
        buttons = QVBoxLayout()  # in basso, accanto alla barretta dei passi
        buttons.addStretch(1)
        buttons.addLayout(row)
        close = QToolButton()
        close.setAutoRaise(True)
        sidebar.glyph(close, "close", size=12)
        close.setToolTip(_("Hide the guide (you can show it again from Preferences)"))
        close.setAccessibleName(_("Hide the guide"))
        close.clicked.connect(lambda: self._set_guide(False))
        self.guide_close = close
        words = QVBoxLayout()
        words.setSpacing(4)
        words.addWidget(self.guide_title)
        words.addWidget(self.guide_text)
        words.addSpacing(2)
        words.addWidget(self.guide_steps)
        words.addStretch(1)
        for label in (self.guide_title, self.guide_text):
            label.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
        guide.addWidget(self.guide_picture, 0, Qt.AlignmentFlag.AlignTop)
        guide.addLayout(words, 1)
        guide.addLayout(buttons)
        guide.addWidget(close, 0, Qt.AlignmentFlag.AlignTop)
        column.addWidget(self.guide)
        self.cloud_label = _label("")
        self.cloud_label.setWordWrap(True)
        self.cloud_label.setVisible(False)
        column.addWidget(self.cloud_label)

        # Una riga sola: la ricerca (si cerca con Invio) e, a destra, come vedere le foto.
        search_bar = QHBoxLayout()
        self.search_edit = sidebar.SearchField(
            _("Search: birthday cake 2010, sea summer…"), _("Show all: clears search and filters"))
        self.search_edit.setToolTip(
            _("Subject, year, month or season, place, people.\nE.g. children in the snow  ·  "
                "sea summer at Rimini  ·  blurry photos 2008"))
        self.search_edit.returnPressed.connect(self.run_search)
        self.search_edit.cleared.connect(self.reset_filters)
        search_bar.addWidget(self.search_edit, 1)

        # Tabella, Mosaico, Foto singola: un controllo a segmenti, uno solo acceso.
        self.view_buttons: dict[str, QPushButton] = {}
        self.view_switch = sidebar.Segmented()
        for mode, text in (("table", _("Table")), ("mosaic", _("Mosaic")),
                           ("single", _("Single photo"))):
            button = QPushButton(text)
            button.clicked.connect(lambda _checked=False, m=mode: self.set_view(m))
            self.view_buttons[mode] = self.view_switch.add(button)
        search_bar.addWidget(self.view_switch)
        self.view_mode = "table"
        self.view_buttons["table"].setChecked(True)
        self._syncing = False
        column.addLayout(search_bar)

        # I filtri si accendono in pagine diverse: qui si vede sempre quali sono attivi.
        self.filter_label = _label("", muted="true")
        self.filter_label.setVisible(False)
        column.addWidget(self.filter_label)

        self.photos = PhotoModel(self)
        self.table = PhotoTable(self.photos)
        self.table.setObjectName("dataTable")
        self.table.setAlternatingRowColors(True)
        self.table.setSelectionBehavior(QTableView.SelectionBehavior.SelectRows)
        self.table.setEditTriggers(QTableView.EditTrigger.NoEditTriggers)
        self.table.verticalHeader().setVisible(False)
        self.table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Interactive)
        self.table.horizontalHeader().setStretchLastSection(True)
        # Un clic sull'intestazione ordina, un secondo clic inverte.
        self.table.horizontalHeader().setSortIndicator(DATE_COL, Qt.SortOrder.AscendingOrder)
        self.table.setSortingEnabled(True)
        self.table.setColumnHidden(RANK_COL, True)
        # Nella pagina Doppioni la tabella lascia il posto ai gruppi di miniature.
        self.dup_view = DuplicatesView()
        self.dup_view.keeper_changed.connect(self._keeper_changed)
        self.dup_view.opened.connect(self._preview_id)
        self.content = QStackedWidget()
        self.content.addWidget(self.table)
        self.content.addWidget(self.dup_view)
        self.mosaic = gallery.Mosaic()
        self.mosaic.itemSelectionChanged.connect(self._mosaic_selected)
        self.mosaic.itemDoubleClicked.connect(lambda _item: self.set_view("single"))
        self.mosaic.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.mosaic.customContextMenuRequested.connect(self._mosaic_menu)
        self.content.addWidget(self.mosaic)
        self.single = gallery.SinglePhoto()
        self.single.step.connect(self._step_photo)
        self.single.opened.connect(self._edit_current)
        self.single.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.single.customContextMenuRequested.connect(
            lambda pos: self.row_menu().exec(self.single.mapToGlobal(pos)))
        self.content.addWidget(self.single)
        column.addWidget(self.content, 1)

        # La barra sotto le foto, come quella dei grafici di ChartLibre: ordine, voto
        # delle foto selezionate, rimozione e informazioni.
        self.sort_bar = toolbar.PillBar()
        self.sort_box = toolbar.SortBox(
            [(KEYS.index(key), name) for key, name in COLUMNS if key in SORT_KEYS],
            self.sort_bar)
        self.sort_box.changed.connect(
            lambda column, order: self.table.horizontalHeader().setSortIndicator(column, order))
        self.sort_bar.add(self.sort_box)
        self.photo_bar = toolbar.PillBar()
        self.rating_bar = sidebar.RatingBar()
        self.rating_bar.chosen.connect(self.rate_selected)
        self.photo_bar.add(self.rating_bar)

        def squeeze_rating(compact: bool) -> None:
            # Stretta: solo le icone (il nome resta nel suggerimento).
            style = (Qt.ToolButtonStyle.ToolButtonIconOnly if compact
                     else Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
            for btn in self.rating_bar.buttons.values():
                btn.setToolButtonStyle(style)
            self.rating_bar.setFixedWidth(120 if compact else 300)
        self.photo_bar.separator()
        self.remove_selected_btn = self.photo_bar.button(
            "remove_selected", _("Remove selected…"), self.remove_selected)
        self.photo_bar.button("sweep_discarded", _("Remove discarded photos…"),
                              self.remove_discarded)
        self.photo_bar.separator()
        info_keys = QKeySequence("Ctrl+I")
        self.info_btn = self.photo_bar.button(
            "info", _("Information: EXIF and catalog fields ({0})").format(
                info_keys.toString(QKeySequence.SequenceFormat.NativeText)), self.show_info)
        self.bar_row = toolbar.BarRow([self.sort_bar, self.photo_bar])
        self.bar_row.on_compact(squeeze_rating)
        column.addWidget(self.bar_row)

        self.status = _label("", muted="true")
        # Un messaggio lungo va a capo invece di allargare la finestra.
        self.status.setWordWrap(True)
        self.status.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Minimum)
        column.addWidget(self.status)

        # Avanzamento del lavoro in secondo piano: la finestra resta usabile.
        self.job_box = QWidget()
        job_row = QHBoxLayout(self.job_box)
        job_row.setContentsMargins(0, 0, 0, 0)
        self.job_label = _label("", muted="true")
        # Un nome lungo non allarga la finestra.
        self.job_label.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self.job_bar = QProgressBar()
        self.job_bar.setFixedWidth(180)
        self.job_stop = sidebar.button(_("Stop"), self._stop_job,
                                       _("Stops after the current photo: what is done is saved"))
        job_row.addWidget(self.job_label, 1)
        job_row.addWidget(self.job_bar)
        job_row.addWidget(self.job_stop)
        self.job_box.setVisible(False)
        column.addWidget(self.job_box)
        self.queue_box = QWidget()
        queue_row = QHBoxLayout(self.queue_box)
        queue_row.setContentsMargins(0, 0, 0, 0)
        self.queue_label = _label("", muted="true")
        self.queue_label.setWordWrap(True)
        queue_row.addWidget(self.queue_label, 1)
        queue_row.addWidget(sidebar.button(
            _("Empty queue"), self._empty_queue, _("The job in progress goes on"), quiet=True))
        self.queue_box.setVisible(False)
        column.addWidget(self.queue_box)
        return main

    def _build_preview(self) -> QWidget:
        box = QWidget()
        column = QVBoxLayout(box)
        column.setContentsMargins(0, 0, 0, 0)
        column.setSpacing(4)
        self.preview = PreviewLabel(_("Select a photo\nto preview it"))
        self.preview.double_clicked.connect(self._edit_current)
        self.preview.setObjectName("previewLabel")
        self.preview.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.preview.setFixedHeight(PREVIEW_HEIGHT)
        self.preview.setProperty("card", True)
        self.preview.setProperty("muted", True)
        self.preview_caption = _label("", muted="true")
        self.preview_caption.setWordWrap(True)
        self.preview_caption.setVisible(False)
        self.preview.setToolTip(_("Double-click to open the editor"))
        column.addWidget(self.preview)
        column.addWidget(self.preview_caption)
        # In Mosaico e Foto singola la foto si vede già grande: lì l'anteprima non serve.
        self.preview_box = box
        return box

    def _repository_panel(self) -> sidebar.Panel:
        panel = sidebar.Panel()
        colour = sidebar.NAV_COLOURS["folder"]
        self.new_btn = sidebar.tool(
            "folder_add", colour, _("New"), _("A folder for your photos, with its database"),
            self.new_repository,
            _("Create a library: a folder with your photos and its database"), primary=True)
        self.open_btn = sidebar.tool(
            "folder_open", colour, _("Open"), _("A library you already have"),
            self.choose_repository, _("Open a library you already have"))
        note = _label(_("The library in use is shown in the window title."), muted="true")
        note.setWordWrap(True)
        panel.section(_("Library"), self.new_btn, self.open_btn, note)
        self.export_btn = sidebar.tool(
            "export", colour, _("Export…"), _("A copy of the library or of the selection"),
            self.export_library,
            _("Creates a copy of the library, or of the selected photos, in a folder "
              "of your choice"))
        self.frames_check = QCheckBox(_("Extract multiple images"))
        self.frames_check.setToolTip(
            _("From files with several images (burst HEIC) also saves name_2.jpg, name_3.jpg…"))
        self.frames_check.setChecked(self.conversion["extract_frames"])
        self.frames_check.toggled.connect(lambda on: self._set_conversion("extract_frames", on))
        panel.section(_("Export"), self.export_btn, sidebar.tool(
            "convert", colour, _("Convert selected…"), _("Saves them as JPEG"),
            self.convert_selected,
            _("Saves the selected rows as JPEG in a folder of your choice")), self.frames_check)
        return panel

    def _import_panel(self) -> sidebar.Panel:
        panel = sidebar.Panel()
        self.src_edit = QLineEdit()
        self.src_edit.setPlaceholderText(_("Folder with the photos"))
        browse = sidebar.button("…", self.pick_src, _("Browse: {0}").format(_("Source").lower()))
        browse.setFixedWidth(34)
        panel.section(_("Import from"), (self.src_edit, browse))
        self.template_edit = QLineEdit(core.DEFAULT_TEMPLATE)
        tokens = "  ".join("{" + k + "}" for k in core.TOKENS)
        self.template_edit.setToolTip("\n".join(
            f"{{{k}}}  {v}" for k, v in core.TOKENS.items()))
        hint = _label(tokens, muted="true")
        hint.setWordWrap(True)
        hint.setToolTip(self.template_edit.toolTip())
        self.layout_box = QComboBox()
        for key, text in core.LAYOUTS.items():
            self.layout_box.addItem(text, key)
        self.undated_box = QComboBox()
        for key, text in UNDATED_OPTIONS.items():
            self.undated_box.addItem(text, key)
        panel.section(_("Names and folders"),
                      _label(_("File name")), self.template_edit, hint,
                      _label(_("Folders")), self.layout_box,
                      _label(_("Photos without EXIF")), self.undated_box)
        self.import_btn = sidebar.tool(
            "download", sidebar.NAV_COLOURS["copy"], _("Import"),
            _("Copies the photos the library does not have yet"), self.import_photos,
            _("Copies into the library the photos it does not have yet"), primary=True)
        panel.section(_("Import"), self.import_btn)
        return panel

    def _analyze_panel(self) -> sidebar.Panel:
        panel = sidebar.Panel()
        colour = sidebar.NAV_COLOURS["ai"]
        # Un solo comando: l'analisi e poi le etichette AI (ambiente e persone).
        panel.section(_("Analysis"), sidebar.tool(
            "ai", colour, _("Analyze and tag"),
            _("Quality, duplicates, search, environment and people"), self.analyze_images,
            _("Quality, duplicate fingerprints and search data, then the AI tags: environment "
              "and number of people. Needed for quality, similar photos, search and smart "
              "events; all on this computer"), primary=True),
            sidebar.button(_("Model and settings…"), self.open_model_dialog, quiet=True))
        # I volti stanno qui, accanto alle altre analisi; nomi e correzioni in Persone.
        find_faces = sidebar.tool(
            "face_scan", sidebar.NAV_COLOURS["people"], _("Find faces"),
            _("And groups similar ones, on this computer"), self.find_faces,
            _("Finds faces and groups similar ones, all on this computer"))
        self.recheck_note = _label("", muted="true")
        self.recheck_note.setWordWrap(True)
        recheck = sidebar.tool(
            "refresh", sidebar.NAV_COLOURS["people"], _("Re-check unassigned faces…"),
            _("Tries again the faces without a person"), self.recheck_faces,
            _("Tries again the faces without a person, and if you want the ignored ones, "
              "with the recognition threshold of the People page"))
        panel.section(_("Faces"), find_faces, recheck, self.recheck_note)
        self.absent_note = _label("", muted="true")
        self.absent_note.setWordWrap(True)
        panel.section(
            _("Missing photos"),
            sidebar.tool("missing", colour, _("Fix missing photos…"),
                         _("Files missing or empty: copied again or removed"), self.fix_absent,
                         _("Photos whose file is missing or empty: copies them again "
                           "from the original, or removes them")),
            self.absent_note)
        self._rotation_section(panel)  # per ultima, dopo l'etichettatura e i volti
        return panel

    def _option(self, text: str, key: str, tip: str) -> QCheckBox:
        """Una casella che resta nelle preferenze di rimozione."""
        box = QCheckBox(text)
        box.setToolTip(tip)
        box.setChecked(self.removal.get(key, False))
        box.toggled.connect(lambda on: self._set_removal(key, on))
        return box

    def _duplicates_panel(self) -> sidebar.Panel:
        panel = sidebar.Panel()
        self.similar_spin = QSpinBox()
        self.similar_spin.setRange(90, 99)
        self.similar_spin.setValue(self.quality["similar"])
        self.similar_spin.valueChanged.connect(lambda v: self._set_quality("similar", v))
        self.similar_spin.setPrefix(_("similar from "))
        self.similar_spin.setSuffix(" %")
        self.similar_spin.setToolTip(
            _("How alike two shots taken within 10 minutes must be.\nHigher: only "
                "near-identical photos. Press Find duplicates again."))
        colour = sidebar.NAV_COLOURS["twins"]
        panel.section(_("Find"), sidebar.tool(
            "twins", colour, _("Find duplicates"),
            _("Identical photos, resized copies and near-identical shots"), self.find_duplicates,
            _("Identical photos, resized copies and near-identical shots"), primary=True),
            self.similar_spin)
        self.rm_similar_check = self._option(
            _("Also similar shots"), "similar",
            _("Near-identical shots, which may be different photos."))
        self.dup_note = _label("", muted="true")
        self.dup_note.setWordWrap(True)
        note = _label(_("The best photo of each group stays (most pixels, then quality); "
                        "every other copy is ticked “Delete”: untick the ones to keep. A "
                        "photo rated “Good” is never ticked."), muted="true")
        note.setWordWrap(True)
        panel.section(_("Delete"), self.rm_similar_check, sidebar.tool(
            "trash", colour, _("Delete duplicates…"), _("The extra copies of each group"),
            self.remove_duplicates, _("Removes the extra copies of each group"), danger=True),
            self.dup_note, note)
        return panel

    def _people_panel(self) -> sidebar.Panel:
        panel = sidebar.Panel()

        def spin(key: str, low: int, high: int, prefix: str, tip: str) -> QSpinBox:
            box = QSpinBox()
            box.setRange(low, high)
            box.setValue(self.face_prefs[key])
            box.setPrefix(prefix)
            box.setSuffix(" %")
            box.setToolTip(tip)
            # Si salva subito in user.json, come dalle Preferenze.
            box.valueChanged.connect(lambda value, k=key: self._save_face_pref(k, value))
            return box

        self.match_spin = spin(
            "match", 30, 80, _("recognize from "),
            _("How alike a face must be to a named person.\nLower: more faces recognized "
              "in difficult photos, and more mistakes. Default 50 %."))
        self.detect_spin = spin(
            "detect", 40, 95, _("find faces from "),
            _("How sure the detector must be that it is a face.\nLower: also small, blurred "
              "or side faces, and some false faces. Default 70 %. Applies when you search "
              "faces again."))
        self.min_face_spin = spin(
            "min_size", 0, 20, _("faces larger than "),
            _("The smallest face kept, as a share of the photo's shorter side.\nHigher: "
              "ignores small faces in the background. 0 keeps every face the detector "
              "finds. Default 9 %. Applies when you search faces again."))
        # L'elenco delle persone e le correzioni (people_panel.py): la persona scelta
        # filtra la vista principale.
        people = self.people_panel = PeoplePanel(self)
        panel.section(_("People"), people.sort_box, people.people,
                      people.all_btn,
                      people.show_discarded, people.note, people.contacts_btn)
        panel.section(_("Chosen person"), people.name_box, people.birthday_edit,
                      (people.discard_btn, people.review_btn), people.reject_btn,
                      people.quick_title, people.quick_box)
        panel.section(_("Recognition thresholds"), self.match_spin, self.detect_spin,
                      self.min_face_spin, sidebar.button(_("Preferences…"),
                                                lambda: self.open_preferences("people"),
                                                quiet=True))
        return panel

    def _save_face_pref(self, key: str, value: int) -> None:
        """Una soglia dei volti cambiata nel pannello Persone: vale da subito e resta."""
        if self.face_prefs.get(key) != value:
            self.face_prefs[key] = value
            prefs.update("faces", {key: value})

    def _show_face_counts(self) -> None:
        if not self.catalog:
            self.recheck_note.setText("")
            return
        free, ignored = core.face_counts(self.catalog)
        self.recheck_note.setText(_("Without a person: {0}. Ignored: {1}.").format(free, ignored))

    def recheck_faces(self) -> None:
        if self._enqueue(_("Re-check faces"), self.recheck_faces) or not self.catalog:
            return
        free, ignored = core.face_counts(self.catalog)
        if not free and not ignored:
            self.status.setText(_("No face to check again: press “Find faces” first."))
            return
        with_ignored = False
        if not self._queued:
            only = _("Unassigned only ({0})").format(free)
            both = _("Also ignored ones ({0})").format(ignored)
            picked = self._ask(
                _("Re-check faces"),
                _("Try again {0} faces without a person with the threshold {1} %?").format(
                    free, self.match_spin.value()),
                _("Names and faces you confirmed are not touched. Ignored faces, if you "
                  "include them, are no longer ignored."),
                [only, both] if ignored else [only])
            if picked is None:
                return
            with_ignored = picked == both
        threshold = self.match_spin.value() / 100

        def finished(result, stopped, error) -> None:
            self.people_changed()
            if error:
                QMessageBox.critical(self, _("Faces"), str(error))
                return
            assigned, groups = result
            self.status.setText(_("Assigned to named people: {0}. Unnamed groups: {1}.")
                                .format(assigned, groups))

        self._start_job(_("Grouping faces…"), _("Grouping"),
                        lambda catalog, tick: core.recheck_faces(catalog, threshold, with_ignored),
                        finished)

    def _rotation_section(self, panel: sidebar.Panel) -> None:
        """La rotazione, in una sezione sua in fondo alla pagina Analizza."""
        self.review_check = QCheckBox(_("Only suggestions to review"))
        self.review_check.toggled.connect(self.apply_filter)
        panel.section(
            _("Rotation"),
            sidebar.tool("rotate", sidebar.NAV_COLOURS["ai"], _("Check rotations"),
                         _("Looks for rotated photos in this source"), self.check_rotations,
                         _("Looks for rotated photos in this source")),
            self.review_check,
            sidebar.glyph(sidebar.button(_("Confirm suggestion"), self.accept_rotation,
                                         _("Accepts the suggestion")), "check"),
            sidebar.glyph(sidebar.button(_("Rotate 90°"), self.turn_rotation,
                                         _("Rotate by hand")), "rotate"),
            sidebar.glyph(sidebar.button(_("Leave as is"), self.reject_rotation,
                                         _("No rotation")), "close"))

    def _events_panel(self) -> sidebar.Panel:
        panel = sidebar.Panel()
        colour = sidebar.NAV_COLOURS["calendar"]
        panel.section(_("Event"), sidebar.tool(
            "calendar", colour, _("Set event…"), _("Assign, remove, create or delete events"),
            self.set_event,
            _("Gives the selected photos an event name and moves them to its folder"),
            primary=True))
        # L'album: una copertina per evento; il clic filtra la vista (event_covers.py).
        # Le spiegazioni stanno nei fumetti (tooltip), per non rubare spazio.
        self.event_covers = EventCovers(self)
        self.event_covers.setToolTip(_(
            "Click a cover to see only that event, click again to see all. Right click: "
            "choose the cover. The posters of the tickets are in the “Event covers” folder "
            "of the library."))
        self.dissolve_button = sidebar.button(
            _("Dissolve events"), self.dissolve_event,
            _("Takes the events chosen in the album (one, or more with ⌘ or Shift) away "
              "from all their photos: they go back to their normal folder, no photo is "
              "deleted"), quiet=True)
        # «Cerca evento»: sopra le copertine, per trovarne una tra tante.
        self.event_search = QLineEdit()
        self.event_search.setPlaceholderText(_("Search event"))
        self.event_search.setClearButtonEnabled(True)
        self.event_search.setToolTip(_("Shows only the events with these words in the name"))
        self.event_search.textChanged.connect(self.event_covers.search)
        panel.section(_("Album"), self.event_search, self.event_covers, self.dissolve_button)
        # Da cosa dedurre gli eventi intelligenti: caselle che restano nelle preferenze.
        window = prefs.load().get("window", {})
        # Si ricordano le caselle tolte: una fonte nuova nasce spuntata.
        off = window.get("event_sources_off")
        if off is None:  # preferenze di prima: l'elenco delle spuntate, senza le festività
            old = window.get("event_sources")
            off = [] if old is None else [k for k in smart_events.SOURCES
                                          if k not in old and k != "holidays"]
        sources = [
            ("folders", _("Folders"),
             _("“2023-08 Holiday in Sardinia” gives the event “Holiday in Sardinia”; dates are "
               "removed, camera and phone folders are skipped")),
            ("kind", _("Content"),
             _("Concert, birthday, sea, mountains… recognized by the AI on this computer "
               "(needs “Analyze and tag”)")),
            ("place", _("Place"), _("The town of the photos (GPS), in the name of the event")),
            ("people", _("People"), _("Who is in the photos: “Birthday of Anna”")),
            ("birthdays", _("Birthdays"),
             _("The birthday of a person in the photos makes the day “Birthday of …”, even "
               "without a cake (People page: birthday field or contacts)")),
            ("holidays", _("Holidays"),
             _("The date gives the name: Christmas, New Year's Eve, Easter, Ferragosto")),
        ]
        self.event_source_checks = {}
        grid = QWidget()
        boxes = QGridLayout(grid)
        boxes.setContentsMargins(4, 6, 4, 6)
        boxes.setHorizontalSpacing(18)
        boxes.setVerticalSpacing(8)
        for n, (key, text, tip) in enumerate(sources):
            box = QCheckBox(text)
            box.setToolTip(tip)
            box.setChecked(key not in off)
            box.toggled.connect(self._save_event_sources)
            self.event_source_checks[key] = box
            boxes.addWidget(box, n // 2, n % 2)
        panel.section(_("Smart events"), sidebar.tool(
            "wand", colour, _("Smart events…"),
            _("By date and folder: concert, birthday, sea… with place and year"),
            lambda: self.smart_events(),
            _("Groups the photos taken together and names each group from what is ticked "
              "below, with the place and the year. With photos selected only those, "
              "otherwise every photo without an event. You see the names before they are "
              "set; works on this computer")), grid,
            sidebar.button(_("Recompute smart events"), self.recompute_smart_events,
                           _("Again on every photo: the smart events made before are made "
                             "again; the ones you set yourself or from tickets stay"),
                           quiet=True))
        panel.section(_("Tickets"), sidebar.tool(
            "download", colour, _("Events from tickets…"),
            _("TicketOne PDF: artist, place and poster"), lambda: self.events_from_tickets(),
            _("Reads PDF tickets (TicketOne, also the “My events” page saved as PDF) and "
              "finds the photos taken that evening. The PDF stays on this computer; the "
              "poster goes to the “Event covers” folder and becomes the cover")),
            sidebar.button(_("Recompute from tickets"), self.recompute_tickets,
                           _("Reads again every ticket chosen so far and makes their events "
                             "again; the other events stay"), quiet=True),
            sidebar.button(_("How to download the PDFs"),
                           lambda: about.open_manual("ticketone"),
                           _("Opens the manual: how to download the PDFs from the TicketOne "
                             "site"), quiet=True))
        panel.section(_("Place"), sidebar.tool(
            "pin", colour, _("Set place…"), _("Town of the selected photos without a place"),
            self.set_place,
            _("Town of the selected photos without a place. For photos without GPS: only "
              "selected photos with no place change, and only to a place that exists")))
        return panel

    def _enhance_panel(self) -> sidebar.Panel:
        panel = sidebar.Panel()
        colour = sidebar.NAV_COLOURS["wand"]  # tutte le schede nel colore della pagina
        # Gli strumenti come schede, come le domande dell'analisi guidata di ChartLibre:
        # figura, nome e una riga; la spiegazione lunga resta nel tooltip.
        # In cima, così si trova subito dopo aver usato uno strumento.
        self.undo_edit_card = sidebar.tool(
            "undo", sidebar.NAV_COLOURS["undo"], _("Undo last edit"),
            _("The photos go back as they were"), self.undo_last_edit)
        self._show_last_edit()
        note = _label(_("On the selected photos, without AI. The original is not changed: "
                        "a new file is saved next to it."), muted="true")
        note.setWordWrap(True)
        panel.section(_("Undo"), self.undo_edit_card)
        panel.section(
            _("Corrections"),
            sidebar.tool("straighten", colour, _("Straighten"),
                         _("Horizon and verticals level, up to 10°"),
                         lambda: self.correct("straighten"),
                         _("Levels the horizon and the vertical lines (up to 10°) and "
                           "crops the empty corners. Saves name_straight.jpg")),
            sidebar.tool("perspective", colour, _("Fix perspective"),
                         _("Buildings shot from below stand upright"),
                         lambda: self.correct("perspective"),
                         _("Makes the vertical lines of buildings photographed from "
                           "below parallel again. Saves name_upright.jpg")),
            sidebar.tool("geometry", colour, _("Rotate and perspective…"),
                         _("By hand on three axes, with a preview"), self.adjust_geometry,
                         _("Rotates the selected photos by hand on three axes, with a "
                           "preview: rotation, vertical and horizontal perspective. "
                           "The same values apply to all")),
            sidebar.tool("enhance", colour, _("Auto enhance"),
                         _("Removes a colour cast, opens shadows and highlights"),
                         lambda: self.correct("enhance"),
                         _("Corrects a colour cast and brings out detail in shadows and "
                           "highlights. Saves name_auto.jpg")),
            sidebar.tool("denoise", colour, _("Reduce noise"),
                         _("Less grain in photos taken in the dark"),
                         lambda: self.correct("denoise"),
                         _("Less grain in photos taken in the dark or with old phones. "
                           "Saves name_clean.jpg")),
            note)
        self.bg_model_box = QComboBox()
        for name, (_mb, text) in background.MODELS.items():
            self.bg_model_box.addItem(text, name)
        index = self.bg_model_box.findData(self.conversion.get("background_model", "u2net"))
        self.bg_model_box.setCurrentIndex(max(0, index))
        self.bg_model_box.setToolTip(_("The light model is quicker to download and less "
                                       "precise on hair and fine edges"))
        self.bg_model_box.currentIndexChanged.connect(
            lambda _i: self._set_conversion("background_model", self.bg_model_box.currentData()))
        note = _label(_("Finds the subject with U²-Net (the rembg models), on this computer. "
                        "The first time downloads the model."), muted="true")
        note.setWordWrap(True)
        panel.section(
            _("Background"),
            sidebar.tool("blur", colour, _("Blur background"),
                         _("The subject stays sharp"), lambda: self.change_background("blur"),
                         _("The subject stays sharp, the background is blurred. "
                           "Saves name_bokeh.jpg")),
            sidebar.tool("cutout", colour, _("Remove background"),
                         _("The subject on a transparent background"),
                         lambda: self.change_background("remove"),
                         _("The subject on a transparent background, as PNG. "
                           "Saves name_cutout.png")),
            self.bg_model_box, note)
        self.factor_box = QComboBox()
        for factor in (2, 4):
            self.factor_box.addItem(_("Enlarge {0}×").format(factor), factor)
        index = self.factor_box.findData(self.conversion.get("upscale", 2))
        self.factor_box.setCurrentIndex(max(0, index))
        self.factor_box.currentIndexChanged.connect(
            lambda _i: self._set_conversion("upscale", self.factor_box.currentData()))
        note = _label(_("Real-ESRGAN, on this computer: slow without a graphics card. The "
                        "first time downloads the model ({0} MB). A new file is saved next "
                        "to the original, which is not changed.").format(upscale.MODEL_MB),
                      muted="true")
        note.setWordWrap(True)
        panel.section(_("AI upscaling"), sidebar.tool(
            "upscale", colour, _("Upscale selected…"),
            _("Best on small photos: WhatsApp, old cameras, crops"), self.upscale_selected,
            _("Enlarges the selected photos with Real-ESRGAN")), self.factor_box, note)
        note = _label(_("From files with several images (burst HEIC, MPO) saves the others "
                        "as name_2.jpg, name_3.jpg… next to it, in the library."), muted="true")
        note.setWordWrap(True)
        panel.section(
            _("Multiple images"),
            sidebar.tool("frames", colour, _("Extract from selected"),
                         _("The other shots of a burst, as photos"),
                         lambda: self.extract_frames(True),
                         _("Only the rows selected in the table")),
            sidebar.button(_("Extract from all"), lambda: self.extract_frames(False),
                           _("Every photo of the library; files already extracted are "
                             "skipped"), quiet=True),
            note)
        return panel

    def extract_frames(self, selected: bool) -> None:
        if self._job_running() or not self._src():
            return
        ids = self.selected_ids() if selected else [
            row["id"] for row in self.catalog.rows(self._root())]
        if not ids:
            self.status.setText(_("Select one or more rows."))
            return

        def finished(result, stopped, error) -> None:
            self.refresh_table()
            if error:
                QMessageBox.critical(self, _("Multiple images"), str(error))
                return
            message = (_("Files with several images: {0}. Images extracted: {1}.").format(
                result["files"], result["extracted"]) if result["files"]
                else _("No file with several images."))
            if result["skipped"]:
                message += _(" Already extracted: {0}.").format(result["skipped"])
            if result["failed"]:
                message += _(" Errors: {0}.").format(result["failed"])
            if stopped:
                message = _("Stopped. {0}").format(message)
            self.status.setText(message)
            self._after_derived(_("Multiple images"), result["pairs"])

        self._start_job(_("Reading files…"), _("Extracting"),
                        lambda catalog, tick: repository.extract_into_library(catalog, ids, tick),
                        finished)

    def adjust_geometry(self) -> None:
        """Ruota a mano le foto selezionate sui tre assi, con gli stessi valori per
        tutte; salva nome_adjusted.jpg accanto a ciascuna."""
        if self._job_running() or not self._src() or not self.catalog:
            return
        ids = self.selected_ids()
        if not ids:
            self.status.setText(_("Select the photos to rotate in the table first."))
            return
        rows = [row for row in map(self.catalog.row, ids) if row is not None]
        title = _("Rotate and perspective")
        try:
            dialog = GeometryDialog([(row["src_path"], row["rotation"] or 0) for row in rows],
                                    self)
        except Exception as exc:
            QMessageBox.critical(self, title, str(exc))
            return
        # Il dialogo si distrugge subito: figlio della finestra, resterebbe in memoria a
        # ogni uso, e all'uscita PySide ne distruggerebbe i cursori due volte (crash).
        try:
            if dialog.exec() != QDialog.DialogCode.Accepted:
                return
            roll, pitch, yaw = dialog.values()
            crop = dialog.crop_enabled()
        finally:
            dialog.setParent(None)  # ora è di Python: sparisce all'uscita dalla funzione
        if not (roll or pitch or yaw):
            return
        ids = [row["id"] for row in rows]
        replace = self._edit_replace()

        def finished(result, stopped, error) -> None:
            self.refresh_table()
            if error:
                QMessageBox.critical(self, title, str(error))
                return
            message = (self._modified_text(title, result["done"]) if replace else
                       _("{0}: new photos {1}; the originals are unchanged.").format(
                           title, result["done"]))
            if result["failed"]:
                message += _(" Errors: {0}.").format(result["failed"])
            if stopped:
                message = _("Stopped. {0}").format(message)
            self.status.setText(message)
            # con una foto l'anteprima l'ha già vista: niente confronto
            self._after_derived(title, result["pairs"], compare=len(ids) > 1,
                                batch=result["batch"])

        self._start_job(_("Correcting…"), title,
                        lambda catalog, tick: repository.geometry_into_library(
                            catalog, ids, roll, pitch, yaw, crop, tick,
                            replace=replace, forget=thumbs.forget),
                        finished)

    def _after_derived(self, title: str, pairs: list, compare: bool = True,
                       batch: str | None = None) -> None:
        """Dopo Migliora: selezionate restano le foto di prima e le nuove, e un confronto
        prima / dopo permette di eliminare i risultati che non piacciono. «Undo last
        edit» annulla tutto il lavoro (batch: il lotto degli originali sostituiti)."""
        if not pairs or not self.catalog:
            return
        replaced = {before for before, after in pairs if before == after}
        self._last_edit = {"title": title, "batch": batch if replaced else None,
                           "created": [after for before, after in pairs if before != after]}
        self._show_last_edit()
        if replaced:
            # «Modifica la foto corrente»: stessa riga, file nuovo; l'originale è nel
            # cestino e torna con «Annulla». Niente confronto: la foto di prima non c'è.
            for row_id in replaced:
                row = self.catalog.row(row_id)
                if row is not None:
                    self.mosaic.forget(row["src_path"])
            if self.viewer is not None and self.viewer.isVisible():
                self.viewer.reload()
            self.table.clearSelection()
            self._select_ids(replaced)
            self.show_preview()
            return
        self.table.clearSelection()
        self._select_ids({row_id for pair in pairs for row_id in pair})
        if self._close_requested or not compare:
            return
        rows = [(self.catalog.row(before), self.catalog.row(after)) for before, after in pairs]
        rows = [pair for pair in rows if None not in pair]
        discarded: list[int] = []
        dialog = CompareDialog(title, rows, self)
        dialog.discard.connect(lambda row_id: (repository.discard_derived(self.catalog, row_id),
                                               discarded.append(row_id)))
        dialog.exec()
        if discarded:
            self._last_edit["created"] = [i for i in self._last_edit["created"]
                                          if i not in discarded]
            self.refresh_table()
            self._select_ids({row_id for pair in pairs for row_id in pair} - set(discarded))
            self.status.setText(_("Results deleted: {0}; the originals are unchanged.").format(
                len(discarded)))

    def _show_last_edit(self) -> None:
        """La scheda «Undo last edit» dice che cosa annulla."""
        card = getattr(self, "undo_edit_card", None)
        if card is None:
            return
        title = self._last_edit["title"] if self._last_edit else None
        card.setToolTip(_("Undoes “{0}”: the originals come back, the results are "
                          "deleted").format(title) if title else
                        _("Undoes the last tool of this page: the originals come back, "
                          "the results are deleted"))

    def undo_last_edit(self) -> None:
        """Annulla l'ultimo lavoro di Migliora: con «Modify the current photo» tornano gli
        originali (dal cestino), con «Create a new image» si tolgono le immagini nuove.
        Dopo una riapertura vale per l'ultima modifica sul posto ancora nel cestino."""
        if self._job_running() or not self._src():
            return
        edit = self._last_edit or {}
        batch = edit.get("batch") if edit else repository.last_edit_batch(self.catalog)
        created = edit.get("created", [])
        if not batch and not created:
            self.status.setText(_("There is no edit to undo."))
            return
        self._close_viewer()
        try:
            result = repository.undo_edit(self.catalog, batch, created, forget=thumbs.forget)
        except Exception as exc:
            self.refresh_table()
            QMessageBox.critical(self, _("Undo last edit"), str(exc))
            return
        self._last_edit = None
        self._show_last_edit()
        for path in result["changed"]:
            self.mosaic.forget(path)
        self.refresh_table()
        if not (result["restored"] or result["deleted"] or result["failed"]):
            self.status.setText(_("There is no edit to undo."))
            return
        message = _("Edit undone: originals back {0}, new images deleted {1}.").format(
            result["restored"], result["deleted"])
        if result["failed"]:
            message += _(" Not restored: {0} (original missing or changed).").format(
                result["failed"])
        self.status.setText(message)
        self.show_preview()

    def correct(self, kind: str) -> None:
        """Raddrizza, migliora o pulisce le foto selezionate (tools.OPERATIONS)."""
        if self._job_running() or not self._src():
            return
        ids = self.selected_ids()
        if not ids:
            self.status.setText(_("Select the photos to correct in the table first."))
            return
        title = {"straighten": _("Straighten"), "perspective": _("Fix perspective"),
                 "enhance": _("Auto enhance"), "denoise": _("Reduce noise")}[kind]
        replace = self._edit_replace()

        def finished(result, stopped, error) -> None:
            self.refresh_table()
            if error:
                QMessageBox.critical(self, title, str(error))
                return
            message = (self._modified_text(title, result["done"]) if replace else
                       _("{0}: new photos {1}.").format(title, result["done"]))
            if result["unchanged"]:
                message += _(" Already straight, or no clear lines: {0}.").format(
                    result["unchanged"])
            if result["failed"]:
                message += _(" Errors: {0}.").format(result["failed"])
            if stopped:
                message = _("Stopped. {0}").format(message)
            self.status.setText(message)
            self._after_derived(title, result["pairs"], batch=result["batch"])

        self._start_job(_("Correcting…"), title,
                        lambda catalog, tick: repository.correct_into_library(
                            catalog, ids, kind, tick, replace=replace, forget=thumbs.forget),
                        finished)

    def _model_ready(self, title: str, megabytes: int, ready: bool, download) -> bool:
        """Chiede di scaricare un modello che manca e lo scarica. True se c'è."""
        if ready:
            return True
        if not self._ask(title, _("Download the model ({0} MB)?").format(megabytes),
                         _("It is saved in PhotoLibre and used only on this computer: "
                           "your photos are not sent anywhere."), [_("Download")]):
            return False
        progress, tick = self._progress(_("Downloading model…"), megabytes, _("Downloading"))
        try:
            download(tick)
        except Exception as exc:
            self._finish(progress)
            QMessageBox.critical(self, title, _("Download failed:\n{0}").format(exc))
            return False
        self._finish(progress)
        return True

    def change_background(self, mode: str) -> None:
        if self._job_running() or not self._src():
            return
        ids = self.selected_ids()
        if not ids:
            self.status.setText(_("Select the photos in the table first."))
            return
        title = _("Blur background") if mode == "blur" else _("Remove background")
        model = self.bg_model_box.currentData()
        if not self._model_ready(title, background.MODELS[model][0],
                                 background.available(model),
                                 lambda tick: background.download(model, tick)):
            return
        replace = self._edit_replace()

        def finished(result, stopped, error) -> None:
            self.refresh_table()
            if error:
                QMessageBox.critical(self, title, str(error))
                return
            message = (self._modified_text(title, result["done"]) if replace else
                       _("{0}: new photos {1}.").format(title, result["done"]))
            if result["unchanged"]:
                message += _(" No clear subject, left as they are: {0}.").format(
                    result["unchanged"])
            if result["failed"]:
                message += _(" Errors: {0}.").format(result["failed"])
            if stopped:
                message = _("Stopped. {0}").format(message)
            self.status.setText(message)
            self._after_derived(title, result["pairs"], batch=result["batch"])

        self._start_job(_("Loading model…"), title,
                        lambda catalog, tick: repository.background_into_library(
                            catalog, ids, mode, model, tick,
                            replace=replace, forget=thumbs.forget),
                        finished)

    def upscale_selected(self) -> None:
        if self._job_running() or not self._src():
            return
        ids = self.selected_ids()
        if not ids:
            self.status.setText(_("Select the photos to enlarge in the table first."))
            return
        factor = self.factor_box.currentData()
        if not self._model_ready(_("AI upscaling"), upscale.MODEL_MB, upscale.available(),
                                 upscale.download):
            return
        replace = self._edit_replace()

        def finished(result, stopped, error) -> None:
            self.refresh_table()
            if error:
                QMessageBox.critical(self, _("AI upscaling"), str(error))
                return
            message = _("Photos enlarged {0}×: {1}.").format(factor, result["done"])
            if replace and result["done"]:
                message += _(" The originals are in the trash: "
                             "“Undo last edit” brings them back.")
            if result["too_large"]:
                message += _(" Already too large: {0}.").format(result["too_large"])
            if result["failed"]:
                message += _(" Errors: {0}.").format(result["failed"])
            if stopped:
                message = _("Stopped. {0}").format(message)
            self.status.setText(message)
            self._after_derived(_("AI upscaling"), result["pairs"], batch=result["batch"])

        self._start_job(_("Loading model…"), _("Enlarging"),
                        lambda catalog, tick: repository.upscale_into_library(
                            catalog, ids, factor, tick, replace=replace, forget=thumbs.forget),
                        finished)

    def _edit_replace(self) -> str | None:
        """Con «Modify the current photo» nelle Preferenze, il cestino dove va l'originale
        (la modalità di «Removed files»); None = si crea un'immagine nuova."""
        if prefs.get("editing").get("result") != repository.EDIT_REPLACE:
            return None
        self._flush_viewer()  # le regolazioni in corso finiscono con l'originale
        return self._removal_mode()

    @staticmethod
    def _modified_text(title: str, done: int) -> str:
        message = _("{0}: photos modified {1}.").format(title, done)
        if done:
            message += _(" The originals are in the trash: "
                         "“Undo last edit” brings them back.")
        return message

    def _undo_panel(self) -> sidebar.Panel:
        panel = sidebar.Panel()
        panel.section(
            _("Undo"),
            sidebar.tool("undo", sidebar.NAV_COLOURS["undo"], _("Undo last removal"),
                         _("The photos come back where they were"), self.undo_last,
                         primary=True),
            sidebar.tool("history", sidebar.NAV_COLOURS["undo"], _("Restore a removal…"),
                         _("Choose from the earlier ones"), self.choose_undo))
        # Dove vanno i file tolti: una scelta sola, per ogni rimozione.
        self.removal_buttons: dict[str, QRadioButton] = {}
        self.removal_group = QButtonGroup(self)
        current = repository.removal_mode(self.removal.get("mode") or self.removal.get("trash"))
        for mode, text, tip in (
                (repository.REMOVE_LIBRARY, _("Library trash"),
                 _("The files move to a trash folder inside the library.\n"
                   "“Undo” puts them back.")),
                (repository.REMOVE_SYSTEM, _("System trash"),
                 _("The files move to the trash of this computer (Finder).\n"
                   "“Undo” puts them back until the trash is emptied.")),
                (repository.REMOVE_DELETE, _("Delete permanently"),
                 _("The files are deleted, only if the original is still in the folder it "
                   "came from.\n“Undo” copies them again from there."))):
            button = QRadioButton(text)
            button.setToolTip(tip)
            button.setChecked(mode == current)
            button.toggled.connect(lambda on, m=mode: on and self._set_removal_mode(m))
            self.removal_group.addButton(button)
            self.removal_buttons[mode] = button
        note = _label(_("Applies to every removal, on every page."), muted="true")
        note.setWordWrap(True)
        panel.section(_("Removed files"), *self.removal_buttons.values(), note)
        return panel

    def _small_changed(self, value: float) -> None:
        prefs.update("window", {"small_mp": value})
        if self.small_check.isChecked():
            self.apply_filter()

    def _removal_mode(self) -> str:
        return repository.removal_mode(self.removal.get("mode") or self.removal.get("trash"))

    def _set_removal_mode(self, mode: str) -> None:
        self.removal["mode"] = mode
        self.removal["trash"] = mode != repository.REMOVE_DELETE  # per le versioni di prima
        prefs.update("removal", self.removal)

    def _filter_panel(self) -> sidebar.Panel:
        panel = sidebar.Panel()
        self.dup_check = QCheckBox(_("Duplicates only"))
        self.dup_check.toggled.connect(lambda on: self._filter_and_sort(on, DUP_COL))
        self.bad_check = QCheckBox(_("Only quality below"))
        self.bad_check.toggled.connect(lambda on: self._filter_and_sort(on, QUALITY_COL))
        self.bad_spin = QSpinBox()
        self.bad_spin.setRange(1, 99)
        self.bad_spin.setValue(self.quality["bad"])
        self.bad_spin.setFixedWidth(70)
        self.bad_spin.setToolTip(_("Also the threshold of the red color"))
        self.bad_spin.valueChanged.connect(lambda v: self._set_quality("bad", v))
        self.whatsapp_check = QCheckBox(_("WhatsApp photos only"))
        self.whatsapp_check.setToolTip(
            _("Photos saved from WhatsApp, recognized by their original name or folder"))
        self.whatsapp_check.toggled.connect(self.apply_filter)
        self.small_check = QCheckBox(_("Only smaller than"))
        self.small_check.setToolTip(
            _("Small, low-resolution photos: thumbnails, screenshots, images from chats"))
        self.small_check.toggled.connect(self.apply_filter)
        self.small_spin = QDoubleSpinBox()
        self.small_spin.setRange(0.1, 50)
        self.small_spin.setSingleStep(0.5)
        self.small_spin.setDecimals(1)
        self.small_spin.setSuffix(" MP")
        self.small_spin.setValue(float(prefs.get("window").get("small_mp", 2.0)))
        self.small_spin.setFixedWidth(80)
        self.small_spin.setToolTip(
            _("Megapixels: width × height in millions of pixels (1920 × 1080 ≈ 2 MP)"))
        self.small_spin.valueChanged.connect(self._small_changed)
        panel.section(_("Show"), self.dup_check, (self.bad_check, self.bad_spin),
                      (self.small_check, self.small_spin), self.whatsapp_check)
        self.year_box = QComboBox()
        self.month_box = QComboBox()
        self.range_check = QCheckBox(_("Only between two dates"))
        self.from_date = QDateEdit()
        self.to_date = QDateEdit()
        for edit in (self.from_date, self.to_date):
            edit.setCalendarPopup(True)
            edit.setDisplayFormat("dd/MM/yyyy")
            edit.setMinimumDate(QDate(1900, 1, 1))
            edit.setButtonSymbols(QAbstractSpinBox.ButtonSymbols.UpDownArrows)
            edit.setEnabled(False)
            edit.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        labels = [_label(_("From")), _label(_("To"))]
        for label in labels:
            label.setFixedWidth(28)
        for widget in (self.year_box, self.range_check):
            widget.setToolTip(_("Photos without EXIF use the file date."))
        panel.section(_("Date"), _label(_("Year")), self.year_box, _label(_("Month")), self.month_box,
                      self.range_check, (labels[0], self.from_date),
                      (labels[1], self.to_date))
        self.country_box = QComboBox()
        self.city_box = QComboBox()
        self.city_box.setMaxVisibleItems(20)
        self.person_box = QComboBox()
        self.person_box.setMaxVisibleItems(20)
        self.person_box.currentIndexChanged.connect(self.apply_filter)
        panel.section(_("Place"), _label(_("Country")), self.country_box,
                      _label(_("Town")), self.city_box)
        self.event_box = QComboBox()
        self.event_box.setMaxVisibleItems(20)
        self.event_box.currentIndexChanged.connect(self.apply_filter)
        panel.section(_("Event"), self.event_box)
        self.rating_box = QComboBox()
        for text, value in ((_("All ratings"), None), (_("Good ones"), core.RATE_GOOD),
                            (_("To review"), core.RATE_REVIEW),
                            (_("Discarded"), core.RATE_DISCARD), (_("Unrated"), "")):
            self.rating_box.addItem(text, value)
        self.rating_box.currentIndexChanged.connect(self.apply_filter)
        panel.section(_("Rating"), self.rating_box)
        self.hide_dup_check = QCheckBox(_("Hide duplicates"))
        self.hide_dup_check.setToolTip(
            _("Of each group of duplicates only the photo to keep is shown."))
        self.hide_discarded_check = QCheckBox(_("Hide discarded"))
        self.hide_discarded_check.setToolTip(_("Hides the photos rated “Discard”."))
        for check in (self.hide_dup_check, self.hide_discarded_check):
            check.toggled.connect(self.apply_filter)
        panel.section(_("Hide"), self.hide_dup_check, self.hide_discarded_check)
        panel.section(_("Person"), self.person_box)
        panel.section(_("Filters"), sidebar.button(
            _("Clear all filters"), self.reset_filters, _("Same as the ⓧ in the search field"),
            quiet=True))
        self.range_check.toggled.connect(self.from_date.setEnabled)
        self.range_check.toggled.connect(self.to_date.setEnabled)
        self.range_check.toggled.connect(self.apply_filter)
        for changed in (self.year_box.currentIndexChanged, self.month_box.currentIndexChanged,
                       self.city_box.currentIndexChanged, self.from_date.dateChanged,
                       self.to_date.dateChanged):
            changed.connect(self.apply_filter)
        self.country_box.currentIndexChanged.connect(self._country_changed)
        return panel

    # ---------- memoria della finestra ----------
    def _restore_ui(self) -> None:
        saved = prefs.get("window")
        self.repository_path = saved.get("repository", "")
        self.src_edit.setText(saved.get("src", ""))
        self.template_edit.setText(saved.get("template") or core.DEFAULT_TEMPLATE)
        self.guide.setVisible(saved.get("guide") is not False)
        self._technical_saved = saved.get("technical") is True
        for box, key in ((self.layout_box, "layout"), (self.undated_box, "undated")):
            index = box.findData(saved.get(key))
            if index >= 0:
                box.setCurrentIndex(index)

    def _save_ui(self) -> None:
        data = {
            "repository": self.repository_path,
            "src": self.src_edit.text().strip(),
            "template": self.template_edit.text().strip(),
            "layout": self.layout_box.currentData(),
            "undated": self.undated_box.currentData(),
            "technical": self.technical_action.isChecked(),
        }
        prefs.update("window", data)

    def _show_technical(self, show: bool) -> None:
        header = self.table.horizontalHeader()
        for key in TECHNICAL_KEYS:
            column = KEYS.index(key)
            self.table.setColumnHidden(column, not show)
            if show:
                self.table.resizeColumnToContents(column)
        # Niente ordinamento su una colonna che non si vede: si torna alla data.
        if not show and KEYS[header.sortIndicatorSection()] in TECHNICAL_KEYS:
            header.setSortIndicator(DATE_COL, Qt.SortOrder.AscendingOrder)

    def _technical_toggled(self, show: bool) -> None:
        self._show_technical(show)
        self._save_ui()

    # ---------- percorsi ----------
    def _dir(self, title: str, current: str = "") -> str:
        start = current if current and Path(current).is_dir() else str(Path.home())
        return QFileDialog.getExistingDirectory(self, title, start)

    def pick_src(self) -> None:
        path = self._dir(_("Folder with the photos to import"), self.src_edit.text())
        if path:
            self.src_edit.setText(path)
            self._save_ui()

    def _update_title(self) -> None:
        path = self.repository_path if self.catalog else ""
        self.setWindowTitle(f"PhotoLibre — {path}" if path else "PhotoLibre")

    # ---------- guida a passi ----------
    def _show_step(self, key: str) -> None:
        index = next((i for i, step in enumerate(STEPS) if step[0] == key), None)
        if index is None:  # i filtri non sono un passo: la guida resta dov'è
            return
        self._step = index
        _key, title, text = STEPS[index]
        self.guide_title.setText(title)
        self.guide_text.setText(text)
        colour = sidebar.NAV_COLOURS.get(key, "#6B7280")
        self.guide_picture.setPixmap(
            sidebar.tile_icon(key, colour, GUIDE_PICTURE).pixmap(
                QSize(GUIDE_PICTURE, GUIDE_PICTURE), self.guide_picture.devicePixelRatioF()))
        self.guide_steps.set_current(index, colour)
        self.guide_back.setEnabled(index > 0)
        self.guide_next.setEnabled(index < len(STEPS) - 1
                                   and getattr(self, "catalog", None) is not None)

    def _set_guide(self, show: bool) -> None:
        self.guide.setVisible(show)
        prefs.update("window", {"guide": show})
        if not show:
            self.status.setText(_("Guide hidden: you can show it again from Preferences."))

    def _move_step(self, step: int) -> None:
        self.sidebar.select(STEPS[max(0, min(len(STEPS) - 1, self._step + step))][0])

    def choose_repository(self) -> None:
        """Apre un repository già creato."""
        if self._job_running():
            return
        path = self._dir(_("Open a library"), self.repository_path)
        if not path:
            return
        if not repository.database(Path(path)).exists():
            QMessageBox.information(
                self, _("Open"), _("There is no library in {0}. Use “New” to create one.").format(path))
            return
        if self.open_repository(path):
            self.sidebar.select("copy")

    def new_repository(self) -> None:
        """Crea la cartella del repository, se manca, e il suo database."""
        if self._job_running():
            return
        path, _unused = QFileDialog.getSaveFileName(
            self, _("New library"), self.repository_path or str(Path.home()),
            options=QFileDialog.Option.ShowDirsOnly)
        if not path:
            return
        if cloud.is_synced(path) and self._ask(
                _("New library"), _("This folder is synced with iCloud or another cloud service."),
                _("The system may remove photos from the disk and download them again when "
                  "needed: analysis becomes very slow. Better choose an external disk, or a "
                  "folder outside Desktop and Documents."),
                [_("Create it here anyway")]) is None:
            return
        try:
            Path(path).mkdir(parents=True, exist_ok=True)
        except OSError as exc:
            QMessageBox.critical(self, _("New"), _("Cannot create the folder:\n{0}").format(exc))
            return
        if self.open_repository(path, create=True):
            self.sidebar.select("copy")

    def export_library(self) -> None:
        """Copia la libreria (o le foto selezionate) in una cartella scelta."""
        if self._job_running():
            return
        self._flush_viewer()
        root = self._src()
        if not root or not self.catalog:
            return
        ids = self.selected_ids()
        dialog = ExportDialog(root, len(ids), prefs.get("window").get("export", ""), self)
        if dialog.exec() != QDialog.DialogCode.Accepted:
            return
        destination = dialog.dest_edit.text().strip()
        prefs.update("window", {"export": destination})
        only = ids if dialog.only_selected() else None
        progress, tick = self._progress(_("Exporting…"), len(only or []) or 1, _("Export"))
        try:
            result = repository.export_library(
                self.catalog, Path(destination), dialog.folder_name(), only, tick)
        except (OSError, ValueError) as exc:
            self._finish(progress)
            QMessageBox.critical(self, _("Export"), str(exc))
            return
        self._finish(progress)
        message = _("Exported {0} files to {1}.").format(result["copied"], result["target"])
        if result["stopped"]:
            message = _("Stopped, the files already copied remain. {0}").format(message)
        if result["failed"]:
            message += _(" Errors: {0}.").format(result["failed"])
        self.status.setText(message)

    # ---------- catalogo ----------
    def open_repository(self, path: str, create: bool = False) -> bool:
        """Apre il repository della cartella `path`. True se è riuscito."""
        self._close_viewer()
        if self.catalog:
            self.catalog.close()
            self.catalog = None
        self._last_edit = None
        self._clear_search()
        status = ""
        try:
            # Una cartella mancante di solito è un disco non collegato: non la ricreiamo.
            if path and (create or repository.database(Path(path)).exists()):
                self.catalog = repository.open_repository(Path(path))
            elif path:
                status = _("The library {0} is not available.").format(path)
        except Exception as exc:
            QMessageBox.critical(self, _("Library"), _("Cannot open the library:\n{0}").format(exc))
        if self.catalog:
            self.repository_path = str(Path(path))
            self._save_ui()
        self._update_title()
        self.refresh_table()
        self.status.setText(status)
        self._show_step(STEPS[self._step][0])
        return self.catalog is not None

    def _check_files(self) -> None:
        """Avvia il controllo dei file (cloud, mancanti) in secondo piano, appena finito
        di riempire la tabella: prima le toglierebbe tempo. I controlli precedenti non
        valgono più e si fermano."""
        self._file_checks += 1
        for old in self._checks:
            old.stopped = True
        turn = self._file_checks
        QTimer.singleShot(0, self, lambda: self._start_file_check(turn))

    def _start_file_check(self, turn: int) -> None:
        if turn != self._file_checks or self.catalog is None:
            return  # nel frattempo un altro giro, un'altra libreria o la finestra chiusa
        rows = [{"id": r["id"], "src_path": r["src_path"], "size_bytes": r["size_bytes"]}
                for r in self._rows.values()]
        check = FileCheck(turn, self._root(), rows, self)
        check.counted.connect(self._files_checked)
        check.finished.connect(lambda: self._checks.remove(check) if check in self._checks
                               else None)
        check.finished.connect(check.deleteLater)
        self._checks.append(check)
        check.start(QThread.Priority.LowPriority)

    def _files_checked(self, turn: int, synced: bool, missing: int, absent: int) -> None:
        if turn == self._file_checks and self.catalog is not None:
            self._show_files(synced, missing, absent)

    def _show_cloud(self, rows) -> None:
        """Avviso se la libreria sta nel cloud, o ha già foto non più sul disco."""
        root = self._root()
        synced = root is not None and cloud.is_synced(root)
        missing = cloud.count_cloud_only(r["src_path"] for r in rows)
        absent = len(repository.absent_ids(rows))
        self._show_files(synced, missing, absent)

    def _show_files(self, synced: bool, missing: int, absent: int) -> None:
        self.absent_note.setText(
            _("Missing or empty files: {0}.").format(absent) if absent
            else _("Every file is in place."))
        self.cloud_label.setVisible(synced or missing > 0 or absent > 0)
        if not (synced or missing or absent):
            return
        parts = []
        if synced or missing:
            parts.append(_("This library is synced with the cloud: analysis may become very "
                           "slow. Better keep it on an external disk, or outside Desktop and "
                           "Documents."))
        if missing:
            parts.append(_("Photos not on this disk now: {0}.").format(missing))
        if absent:
            parts.append(_("Photos with a missing or empty file: {0}. Fix them in step 3 "
                           "(“Fix missing photos…”).").format(absent))
        text = " ".join(parts)
        dark = self.palette().window().color().lightness() < 128
        colour = sidebar.quality_colour("fair", dark).name()
        self.cloud_label.setText(f'<span style="color:{colour}">⚠</span> {text}')

    def _root(self) -> Path | None:
        return Path(self.repository_path) if self.catalog else None

    def _src(self) -> Path | None:
        """La cartella del repository su cui lavorare; se non c'è, porta al passo 1."""
        root = self._root()
        if root is None:
            self.sidebar.select("folder")
            self.status.setText(_("Create or open a library first (step 1)."))
        return root

    # ---------- azioni ----------
    def import_photos(self) -> None:
        if not self._src():
            return
        text = self.src_edit.text().strip()
        if text and not Path(text).is_dir():
            real = _real_path(Path(text))
            if real.is_dir():
                text = str(real)
                self.src_edit.setText(text)
        if not text or not Path(text).is_dir():
            QMessageBox.warning(self, _("Import"), _("Choose the folder with the photos to import."))
            return
        source = Path(text)
        if not self._readable(source):
            return
        self._save_ui()
        layout = self.layout_box.currentData()
        template = self.template_edit.text().strip() or core.DEFAULT_TEMPLATE
        undated = self.undated_box.currentData()
        then = False  # analisi e doppioni si avviano dal passo 3
        start = lambda: self._launch_import(source, layout, template, undated, then)
        if not self._enqueue(_("Import {0}").format(source.name or source), start):
            start()

    def _readable(self, source: Path) -> bool:
        """macOS protegge la libreria di Foto (e altre cartelle): senza permesso la cartella
        sembra vuota. Lo si dice subito, con la strada per dare il permesso."""
        library = next((p for p in (source, *source.parents)
                        if p.suffix == ".photoslibrary"), None)
        probe = library / "originals" if library else source
        if library and not probe.exists() and (library / "Masters").exists():
            probe = library / "Masters"  # librerie di iPhoto e delle prime versioni di Foto
        try:
            os.listdir(probe)
            return True
        except PermissionError:
            pass
        except OSError:
            return True  # altri problemi: li dirà l'importazione
        box = QMessageBox(self)
        box.setIcon(QMessageBox.Icon.Warning)
        box.setWindowTitle(_("Import"))
        if library:
            box.setText(_("macOS does not let PhotoLibre read the Photos library."))
            box.setInformativeText(_(
                "Two ways:\n\n"
                "1. Give PhotoLibre “Full Disk Access”: System Settings → Privacy & Security → "
                "Full Disk Access, turn on PhotoLibre (or Terminal, if you start it from there), "
                "then close and reopen PhotoLibre.\n\n"
                "2. Or, more reliable with iCloud Photos: in Photos select the photos, File → "
                "Export → Export Unmodified Originals… into a folder, then import that folder. "
                "Photos also downloads from iCloud the ones that are not on this Mac."))
        else:
            box.setText(_("macOS does not let PhotoLibre read this folder."))
            box.setInformativeText(_(
                "System Settings → Privacy & Security → Full Disk Access: turn on PhotoLibre "
                "(or Terminal, if you start it from there), then close and reopen PhotoLibre."))
        settings = box.addButton(_("Open System Settings"), QMessageBox.ButtonRole.ActionRole)
        box.addButton(QMessageBox.StandardButton.Close)
        box.exec()
        if box.clickedButton() == settings:
            QDesktopServices.openUrl(QUrl(
                "x-apple.systempreferences:com.apple.preference.security?Privacy_AllFiles"))
        return False

    def _launch_import(self, source: Path, layout: str, template: str, undated: str,
                       then: bool) -> None:
        def finished(result, stopped, error) -> None:
            self.refresh_table()
            if error:
                QMessageBox.critical(self, _("Import"),
                                     _("{0}\n\nThe photos already imported remain.").format(error))
                return
            if not result["found"] and not stopped:
                self.status.setText(NO_ORIGINALS if ".photoslibrary" in str(source)
                                    else _("No image found in the folder."))
                return
            message = _("Imported: {0} of {1}. Already imported: {2}.").format(
                result["imported"], result["found"], result["duplicates"])
            if result["removed"]:
                message += _(" Removed before, not imported again: {0}.").format(result["removed"])
            found = result.get("discarded") or []
            if found:
                message += _(" Already discarded, not imported: {0}.").format(len(found))
            if result["failed"]:
                message += _(" Errors: {0}.").format(result["failed"])
            if stopped:
                message = _("Stopped. Press “Import” again to continue. {0}").format(message)
            elif result["imported"] and not self._queue and not found:
                self.sidebar.select("ai")
            self.status.setText(message)
            if result["duplicates"] and not stopped:
                QMessageBox.information(
                    self, _("Import"),
                    _("{0} photos already imported.").format(result["duplicates"]))
            if found:
                self._ask_discarded(found, layout, template, undated)

        live: dict = {}  # i conteggi, aggiornati mentre si importa
        self._start_job(
            _("Looking for photos…"), _("Importing"),
            lambda catalog, tick: repository.import_photos(
                catalog, source, layout, template, undated, tick, live),
            finished, lambda name: _import_status(name, live), live=True)
        if then:  # subito dopo questa importazione, prima di quanto era già in coda
            waiting, self._queue = self._queue, []
            self._enqueue(_("Analyze images"), self.analyze_images)
            self._enqueue(_("Find duplicates"), self.find_duplicates)
            self._queue += [item for item in waiting
                            if item[0] not in (_("Analyze images"), _("Find duplicates"))]
            self._show_queue()

    def _ask_discarded(self, found: list[dict], layout: str, template: str,
                       undated: str) -> None:
        """L'importazione ha trovato foto già scartate e non le ha importate: l'utente
        sceglie se lasciarle fuori, metterle in quarantena, segnarle o importarle."""
        dialog = DiscardedDialog(found, repository.QUARANTINE, self)
        dialog.exec()
        choice, files = dialog.choice, dialog.paths
        jobs = []
        if dialog.picked:
            jobs.append(lambda picked=dialog.picked: self._import_discarded(
                picked, layout, template, undated, None))
        if files and choice in (discarded_dialog.REVIEW, discarded_dialog.IMPORT):
            rating = core.RATE_REVIEW if choice == discarded_dialog.REVIEW else None
            jobs.append(lambda: self._import_discarded(files, layout, template, undated, rating))
        elif files and choice == discarded_dialog.ASIDE:
            jobs.append(lambda: self._set_aside(files))
        elif files:
            self.status.setText(_("Already discarded photos left out: {0}.").format(len(files)))
        for start in jobs:  # il primo parte, il secondo si mette in coda
            if not self._enqueue(_("Photos already discarded"), start):
                start()

    def _import_discarded(self, files: list[str], layout: str, template: str, undated: str,
                          rating: str | None) -> None:
        def finished(result, stopped, error) -> None:
            self.refresh_table()
            if error:
                QMessageBox.critical(self, _("Import"),
                                     _("{0}\n\nThe photos already imported remain.").format(error))
                return
            message = (_("Already discarded photos imported as “Review”: {0} of {1}.")
                       if rating else _("Already discarded photos imported: {0} of {1}.")
                       ).format(result["imported"], result["found"])
            if result["duplicates"]:
                message += _(" Already in the library: {0}.").format(result["duplicates"])
            if result["failed"]:
                message += _(" Errors: {0}.").format(result["failed"])
            if stopped:
                message = _("Stopped. {0}").format(message)
            self.status.setText(message)

        self._start_job(
            _("Importing…"), _("Importing"),
            lambda catalog, tick: repository.import_files(
                catalog, files, layout, template, undated, rating, tick),
            finished, live=True)

    def _set_aside(self, files: list[str]) -> None:
        def finished(result, stopped, error) -> None:
            if error:
                QMessageBox.critical(self, _("Import"), str(error))
                return
            message = _("Copied to “{0}”: {1} of {2}. They are not in the catalog.").format(
                result["folder"], result["copied"], len(files))
            if result["failed"]:
                message += _(" Errors: {0}.").format(result["failed"])
            if stopped:
                message = _("Stopped. {0}").format(message)
            self.status.setText(message)

        self._start_job(
            _("Copying…"), _("Copying"),
            lambda catalog, tick: repository.set_aside(catalog, files, tick),
            finished)

    def tag(self) -> None:
        if self._enqueue(_("Tag with AI"), self.tag):
            return
        src = self._src()
        if not src or not self.catalog:
            return
        tagged, total = core.count_tagged(self.catalog, src)
        if total == 0:
            self.status.setText(_("Import some photos first (step 2)."))
            return

        only_missing = self._queued
        if self._queued and tagged == total:
            return
        if tagged > 0 and not self._queued:
            box = QMessageBox(self)
            box.setWindowTitle(_("AI tags"))
            box.setText(_("{0} of {1} photos are already tagged.").format(tagged, total))
            box.setInformativeText(_("Skip those already done, or redo every tag?"))
            skip_btn = box.addButton(_("Skip tagged ones"), QMessageBox.ButtonRole.AcceptRole)
            redo_btn = box.addButton(_("Run AI on all again"), QMessageBox.ButtonRole.ActionRole)
            box.addButton(_("Cancel"), QMessageBox.ButtonRole.RejectRole)
            box.exec()
            clicked = box.clickedButton()
            if clicked == skip_btn:
                only_missing = True
            elif clicked != redo_btn:
                return

        todo = total - tagged if only_missing else total

        def finished(result, stopped, error) -> None:
            self.refresh_table()
            if error:
                QMessageBox.critical(self, _("AI tags"), _("Model error:\n{0}").format(error))
                return
            done, failed = result
            message = _("Photos tagged: {0}. Errors: {1}.").format(done, failed)
            if stopped:
                message = (_("Stopped: tags of {0} of {1} photos saved. “Skip tagged ones” "
                               "resumes with the rest.").format(done, todo))
            self.status.setText(message)

        self._start_job(_("Loading models…"), _("Tagging"),
                        lambda catalog, tick: core.tag_all(catalog, src, only_missing, tick),
                        finished)

    def clear_tags(self) -> None:
        if self._job_running():
            return
        src = self._src()
        if not src:
            return
        everything = [r["id"] for r in self.catalog.rows(src)]
        if not everything:
            self.status.setText(_("No photo in the catalog for this source."))
            return
        selected = self.selected_ids()

        box = QMessageBox(self)
        box.setWindowTitle(_("Clear tags"))
        box.setText(_("Delete Scene, Environment and People?"))
        box.setInformativeText(_("Photos and the other catalog data are not touched."))
        selected_btn = None
        if selected:
            selected_btn = box.addButton(_("Selected only ({0})").format(len(selected)),
                                         QMessageBox.ButtonRole.ActionRole)
        all_btn = box.addButton(_("All ({0})").format(len(everything)),
                                QMessageBox.ButtonRole.DestructiveRole)
        cancel_btn = box.addButton(_("Cancel"), QMessageBox.ButtonRole.RejectRole)
        box.setDefaultButton(cancel_btn)
        box.setEscapeButton(cancel_btn)
        box.exec()
        clicked = box.clickedButton()
        if clicked == all_btn:
            ids = everything
        elif selected_btn is not None and clicked == selected_btn:
            ids = selected
        else:
            return
        self.catalog.clear_tags(ids)
        self.refresh_table()
        self.status.setText(_("Tags deleted for {0} photos.").format(len(ids)))

    # ---------- tabella ----------
    def refresh_table(self) -> None:
        """Rilegge il catalogo. Selezione, foto corrente e punto della tabella restano:
        un lavoro che finisce non sposta chi sta guardando e votando le foto."""
        selected = set(self.selected_ids()) if self.table.rowCount() else set()
        current = self._current_id()
        top = self._top_id()
        # Con decine di migliaia di foto ci vuole un attimo: il cursore lo fa capire.
        QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
        self._syncing = True  # l'anteprima si aggiorna una volta sola, alla fine
        # Si creano decine di migliaia di righe in un colpo: il garbage collector, che
        # scatterebbe più volte a metà, ripassa una volta sola dopo.
        collecting = gc.isenabled()
        gc.disable()
        try:
            self._fill_table()
            if selected or current is not None:
                self._select_ids(selected, current)
            self._scroll_to_id(top)
        finally:
            if collecting:
                gc.enable()
            self._syncing = False
            QApplication.restoreOverrideCursor()
        self.show_preview()

    def _current_id(self) -> int | None:
        r = self.table.currentRow()
        return self.photos.photo_id(r) if 0 <= r < self.table.rowCount() else None

    def _top_id(self) -> int | None:
        """La foto in cima alla parte visibile della tabella."""
        r = self.table.rowAt(0)
        return self.photos.photo_id(r) if r >= 0 else None

    def _scroll_to_id(self, row_id: int | None) -> None:
        r = self._row_of(row_id)
        if r is not None:
            self.table.scrollTo(self.photos.index(r, 0), QTableView.ScrollHint.PositionAtTop)

    def _row_of(self, row_id: int | None) -> int | None:
        """La riga della tabella (adesso, con ordine e filtri) di una foto; None se la
        foto non c'è o i filtri la nascondono."""
        return self.photos.row_of(row_id)

    def _update_badges(self, rows: list) -> None:
        """Lo stato accanto alle voci della barra: ✓ quando il passo è fatto, il numero
        di cose da guardare quando ce ne sono. Le pagine senza un «fatto» non ne hanno."""
        bar = self.sidebar
        opened = getattr(self, "catalog", None) is not None
        bar.set_badge("folder", "✓" if opened else "", "done",
                      _("Library open") if opened else "")
        bar.set_badge("copy", "✓" if rows else "", "done",
                      _("{0} photos in the library").format(len(rows)) if rows else "")
        missing = core.count_missing_visual(self.catalog, rows) if rows else 0
        pending = sum(1 for r in rows if rotation_state(r)[2])
        rescore = len(core.outdated_quality(rows)) if rows else 0
        todo = ([_("{0} photos to analyze").format(missing)] if missing else []) + \
            ([_("{0} quality scores to recalculate").format(rescore)] if rescore else []) + \
            ([_("{0} rotations to review").format(pending)] if pending else [])
        if todo:  # prima le foto da analizzare, poi i punteggi, poi le rotazioni
            bar.set_badge("ai", str(missing or rescore or pending), "todo", "\n".join(todo))
        else:
            bar.set_badge("ai", "✓" if rows else "", "done",
                          _("Every photo is analyzed") if rows else "")
        extra = sum(1 for r in rows if r["dup_group"] is not None and not r["dup_keep"])
        bar.set_badge("twins", str(extra) if extra else "", "todo",
                      _("{0} extra copies to delete").format(extra) if extra else "")

    def _fill_table(self) -> None:
        root = self._root()
        if root is None:
            self._rows, self._last_id = {}, 0
            self.photos.set_rows([], {}, {})
            self._file_checks += 1  # un controllo ancora in corso non vale più
            self._show_cloud([])
            self._show_removal_count()
            self._update_badges([])
            return
        rows = self.catalog.rows(root, light=True)  # senza l'EXIF completo, qui inutile
        self._rows = {r["id"]: r for r in rows}
        self._last_id = max(self._rows, default=0)
        self._check_files()
        rank = self.search_rank or {}
        self._meta, self._events = {}, {}
        self._whatsapp, self._extra_duplicates = set(), set()
        self._remember(rows)
        self._fill_events()
        self._who = self.catalog.photo_people()
        self._boxes_cache = (None, {})
        self._update_badges(rows)
        self._fill_filters()
        self._fill_people()
        header = self.table.horizontalHeader()  # l'ordine scelto nell'intestazione
        self.photos.sort_column = header.sortIndicatorSection()
        self.photos.sort_order = header.sortIndicatorOrder()
        self.photos.set_rows(rows, rank, self._who)
        self._paint_quality()
        # Le note di Elimina doppioni / bassa qualità un attimo dopo, come dopo i voti:
        # con decine di migliaia di foto la tabella si vede prima.
        self._count_timer.start()
        self._show_face_counts()
        if self.content.currentWidget() is self.dup_view:
            self._fill_duplicates(rows)
        self.table.fit_columns()
        if self.table.columnWidth(0) > 320:
            self.table.setColumnWidth(0, 320)
        self.apply_filter()
        if self.people_panel is not None:
            self.people_panel.refresh()
        if rows:
            self.status.setText(_("{0} photos in the library.").format(len(rows)))
        else:
            self.status.setText(_("The library is empty: import some photos (step 2)."))

    def _remember(self, rows) -> None:
        """I dati delle foto che filtri e conteggi leggono senza tornare al catalogo.
        Un solo giro con i nomi a portata di mano: lo si fa per decine di migliaia di foto
        a ogni riempimento della tabella."""
        meta, events = self._meta, self._events
        whatsapp, extra = self._whatsapp, self._extra_duplicates
        is_whatsapp = search.whatsapp
        for row in rows:
            row_id = row["id"]
            meta[row_id] = (row["year"], row["month"], (row["date_taken"] or "")[:10],
                            row["city"] or "", row["country_code"] or "")
            events[row_id] = row["event"] or ""
            if is_whatsapp(row):
                whatsapp.add(row_id)
            if row["dup_group"] is not None and not row["dup_keep"]:
                extra.add(row_id)

    def _append_new_rows(self) -> None:
        """Durante un'importazione: le foto appena arrivate entrano in tabella (e nel
        mosaico) senza rileggere tutto, così si possono già guardare e votare."""
        root = self._root()
        if not self.catalog or root is None or self._operation is not None:
            return
        try:
            rows = self.catalog.rows(root, after=self._last_id, light=True)
        except Exception:  # catalogo occupato: si riprova al prossimo giro
            return
        rows = [row for row in rows if row["id"] not in self._rows]
        if not rows:
            return
        self._last_id = max(self._last_id, max(row["id"] for row in rows))
        for row in rows:
            self._rows[row["id"]] = row
        self._remember(rows)
        self.photos.append(rows)
        self.sidebar.set_badge("copy", "✓", "done",
                               _("{0} photos in the library").format(len(self._rows)))
        self.apply_filter()

    def _paint_quality(self) -> None:
        """Pallino e colore del punteggio secondo le soglie."""
        dark = self.palette().window().color().lightness() < 128
        self.photos.set_style(self.quality, dark)

    def _set_quality(self, key: str, value: int) -> None:
        """Una soglia cambiata nella barra: vale subito e resta nelle preferenze."""
        if self.quality[key] == value:
            return
        self.quality[key] = value
        if key == "bad" and self.quality["fair"] <= value:
            self.quality["fair"] = value + 1
        prefs.update("quality", self.quality)
        if key == "bad":
            self._paint_quality()
            self._show_removal_count()
            self.apply_filter()

    # ---------- voto e foto brutte ----------
    def rate_selected(self, rating: str | None) -> None:
        """Dà (o toglie) il voto alle righe selezionate."""
        ids = self.selected_ids()
        if not self.catalog or not ids:
            self.status.setText(_("Select one or more rows."))
            return
        self.rate(ids, rating)
        name = sidebar.RATINGS[rating][1] if rating else _("unrated")
        self.status.setText(_("Rating “{0}”: {1} photos.").format(name, len(ids)))

    def toggle_rating(self, rating: str) -> None:
        """Dai tasti: se tutte le selezionate hanno già quel voto, lo toglie."""
        rows = self._selected_rows()
        if rows and all(self.photos.record(r)["rating"] == rating for r in rows):
            self.rate_selected(None)
        else:
            self.rate_selected(rating)

    def rate(self, ids: list[int], rating: str | None) -> None:
        self.catalog.set_rating(ids, rating)
        self.update_rows(ids)

    # ---------- eventi ----------
    def set_event(self) -> None:
        """Gli eventi: assegnarne uno alle foto selezionate, toglierlo, crearne o
        cancellarne. Senza foto selezionate si possono solo creare e cancellare."""
        if self._job_running() or not self._src():
            return
        ids = self.selected_ids()
        dialog = SetEventDialog([self._events.get(row_id, "") for row_id in ids],
                                repository.events(self.catalog), self)
        accepted = dialog.exec() == QDialog.DialogCode.Accepted
        for name in dialog.created:
            repository.add_event(self.catalog, name)
        if not accepted or dialog.action is None:
            if dialog.created:
                self.refresh_table()
                self._select_ids(set(ids))
                self.status.setText(_("Event created: {0}.").format(", ".join(dialog.created)))
            return
        name = dialog.name()
        self._close_viewer()
        total = len(ids) if dialog.action != DELETE_EVENT else dialog.existing.get(name, 0)
        progress, tick = self._progress(_("Moving photos…"), max(1, total), _("Moving"))
        try:
            if dialog.action == DELETE_EVENT:
                result = repository.delete_event(self.catalog, name, tick)
            else:
                result = repository.set_event(
                    self.catalog, ids, name if dialog.action == ASSIGN_EVENT else "", tick)
        except Exception as exc:
            self._finish(progress)
            self.refresh_table()
            QMessageBox.critical(self, _("Events"), str(exc))
            return
        self._finish(progress)
        self.refresh_table()
        self._select_ids(set(ids))
        if dialog.action == DELETE_EVENT:
            message = (_("Event “{0}” deleted, removed from {1} photos.").format(
                name, result["changed"]) if result["deleted"]
                else _("Event “{0}” not deleted: some photos could not be moved.").format(name))
        elif dialog.action == ASSIGN_EVENT:
            # toccato a mano: un ricalcolo non lo rifà più
            repository.set_event_source(self.catalog, name, None)
            message = _("Event “{0}” set on {1} photos.").format(name, result["changed"])
        else:
            message = _("Event removed from {0} photos.").format(result["changed"])
        if result["failed"]:
            message += _(" Errors: {0}.").format(result["failed"])
            QMessageBox.warning(self, _("Events"), "\n".join(
                [_("{0} photos could not be moved:").format(result["failed"]),
                 *result["errors"]]))
        self.status.setText(message)

    def set_place(self) -> None:
        """Dà un luogo, che esiste, alle foto selezionate che non ne hanno."""
        if self._job_running() or not self._src():
            return
        ids = self.selected_ids()
        if not ids:
            self.status.setText(_("Select the photos in the table first."))
            return
        wanted = set(ids)
        rows = [r for r in self.catalog.rows(self._root()) if r["id"] in wanted]
        empty = [r["id"] for r in rows if not r["city"]]
        if not empty:
            self.status.setText(_("The selected photos already have a place."))
            return
        prefer = Counter(r["country_code"] for r in self.catalog.rows(self._root())
                         if r["country_code"])
        dialog = PlaceDialog(len(empty), len(rows) - len(empty), dict(prefer), self)
        if dialog.exec() != QDialog.DialogCode.Accepted or dialog.chosen() is None:
            return
        place = dialog.chosen()
        changed = repository.set_place(self.catalog, empty, place.name, place.country_code)
        self.refresh_table()
        self._select_ids(wanted)
        self.status.setText(_("Place “{0}” set on {1} photos.").format(place.label(), changed))

    def recompute_smart_events(self) -> None:
        self.smart_events(recompute=True)

    def smart_events(self, recompute: bool = False) -> None:
        """Propone gli eventi dai gruppi di foto scattate insieme (smart_events).
        *recompute*: di nuovo su tutte le foto, anche quelle degli eventi intelligenti già
        fatti (che si rifanno); gli eventi fatti a mano o dai biglietti restano."""
        if self._job_running() or not self._src():
            return
        wanted = set() if recompute else set(self.selected_ids())
        root = self._root()
        old = repository.events_from_source(self.catalog, repository.SMART) if recompute else {}
        use = self.event_sources()

        def work(catalog, tick):
            every = catalog.rows(root, light=True)
            rows = [r for r in every if (r["id"] in wanted if wanted else
                                         not r["event"] or r["event"] in old)]
            tick(1, 3, _("loading the model"))
            vectors = {i: visual.to_vector(b)
                       for i, b in catalog.embeddings([r["id"] for r in rows]).items()}
            if vectors and "kind" in use:  # senza foto analizzate il modello non serve
                smart_events.kind_vectors()
            tick(2, 3, _("recognizing the events"))
            proposals = smart_events.propose(
                rows, vectors, catalog.photo_people(), repository.event_from_folder,
                {n for n, count in repository.events(catalog).items() if count} - set(old),
                smart_events.home_cities(every), catalog.birthdays(), use,
                smart_events.home_country(every))
            return {"proposals": proposals, "analyzed": len(vectors), "rows": len(rows),
                    "photos": {r["id"]: (r["src_path"], r["rotation"] or 0) for r in rows}}

        def finished(result, stopped, error) -> None:
            if error:
                QMessageBox.critical(self, _("Smart events"), str(error))
                return
            if stopped or not result:
                return
            if not result["proposals"]:
                self.status.setText(_("No event found: they need photos with the camera "
                                      "date, at least {0} taken together.").format(
                                          smart_events.MIN_PHOTOS))
                return
            if result["analyzed"] < result["rows"]:
                self.status.setText(_("{0} photos are not analyzed yet: their kind of event "
                                      "is not recognized (run “Analyze and tag”).").format(
                                          result["rows"] - result["analyzed"]))
            dialog = SmartEventsDialog(result["proposals"], result["photos"], self)
            if dialog.exec() == QDialog.DialogCode.Accepted:
                self._apply_events(dialog.chosen(), repository.SMART, old)

        self._start_job(_("Smart events…"), _("Smart events:"), work, finished)

    def _save_event_sources(self) -> None:
        window = prefs.load().get("window", {})
        prefs.update("window", {**window, "event_sources_off": [
            key for key, box in self.event_source_checks.items() if not box.isChecked()]})

    def event_sources(self) -> set[str]:
        return {key for key, box in self.event_source_checks.items() if box.isChecked()}

    def use_as_cover(self) -> None:
        """La foto selezionata diventa la copertina del suo evento."""
        ids = self.selected_ids()
        event = self._events.get(ids[0], "") if len(ids) == 1 else ""
        if not event:
            self.status.setText(_("Select one photo that has an event."))
            return
        repository.set_cover(self.catalog, event, photo_id=ids[0])
        self.event_covers.refresh()
        self.status.setText(_("Cover of “{0}” changed.").format(event))

    def dissolve_event(self, names: list[str] | str | None = None) -> None:
        """Scioglie gli eventi scelti nell'album (uno o più): le foto tornano nella loro
        cartella."""
        if self._job_running() or not self._src():
            return
        if isinstance(names, str):
            names = [names]
        names = names or self.event_covers.chosen_events()
        if not names:
            self.status.setText(_("Click the covers of the events to dissolve first "
                                  "(⌘ or Shift for more than one)."))
            return
        counts = repository.events(self.catalog)
        count = sum(counts.get(name, 0) for name in names)
        question = (_("Dissolve “{0}”? Its {1} photos go back to their normal folder; no "
                      "photo is deleted.").format(names[0], count) if len(names) == 1 else
                    _("Dissolve {0} events ({1})? Their {2} photos go back to their normal "
                      "folder; no photo is deleted.").format(
                        len(names), ", ".join(names[:6]) + ("…" if len(names) > 6 else ""),
                        count))
        if QMessageBox.question(self, _("Dissolve event"), question) \
                != QMessageBox.StandardButton.Yes:
            return
        self._close_viewer()
        progress, tick = self._progress(_("Moving photos…"), max(1, count), _("Moving"))
        moved, kept = 0, []
        try:
            for name in names:
                result = repository.delete_event(self.catalog, name, tick)
                moved += result["changed"]
                if not result["deleted"]:
                    kept.append(name)
        except Exception as exc:
            QMessageBox.critical(self, _("Events"), str(exc))
            return
        finally:
            self._finish(progress)
            self.event_box.setCurrentIndex(0)
            self.refresh_table()
        message = (_("Event “{0}” dissolved: {1} photos back in their folder.").format(
                       names[0], moved) if len(names) == 1 else
                   _("{0} events dissolved: {1} photos back in their folder.").format(
                       len(names) - len(kept), moved))
        if kept:
            message += " " + _("Not dissolved, some photos could not be moved: {0}.").format(
                ", ".join(kept))
        self.status.setText(message)

    def remove_from_event(self) -> None:
        """Toglie l'evento alle foto selezionate (dal menu del tasto destro): tornano
        nella cartella dell'anno. Un evento rimasto senza foto sparisce dall'album."""
        if self._job_running() or not self._src():
            return
        ids = [i for i in self.selected_ids() if self._events.get(i)]
        if not ids:
            self.status.setText(_("The selected photos have no event."))
            return
        names = {self._events[i] for i in ids}
        self._close_viewer()
        progress, tick = self._progress(_("Moving photos…"), len(ids), _("Moving"))
        try:
            result = repository.set_event(self.catalog, ids, "", tick)
            counts = repository.events(self.catalog)
            for name in names:
                if not counts.get(name):
                    repository.delete_event(self.catalog, name)  # senza più foto
        except Exception as exc:
            QMessageBox.critical(self, _("Events"), str(exc))
            return
        finally:
            self._finish(progress)
            self.refresh_table()
            self.event_covers.refresh()
        self._select_ids(set(ids))
        message = _("{0} photos removed from “{1}”.").format(
            result["changed"], ", ".join(sorted(names)))
        if result["failed"]:
            message += _(" Errors: {0}.").format(result["failed"])
        self.status.setText(message)

    def rename_event(self, name: str | None = None) -> None:
        """Cambia il nome di un evento (dal menu del tasto destro): le foto passano alla
        cartella col nome nuovo; con il nome di un altro evento, i due si uniscono."""
        if self._job_running() or not self._src():
            return
        if not name:
            ids = self.selected_ids()
            names = {self._events.get(i, "") for i in ids} - {""}
            name = names.pop() if len(names) == 1 else self.event_covers.chosen_event()
        if not name:
            self.status.setText(_("Select the photos or the cover of one event first."))
            return
        new, ok = QInputDialog.getText(self, _("Rename event"), _("New name of “{0}”:")
                                       .format(name), QLineEdit.EchoMode.Normal, name)
        new = " ".join(new.split())
        if not ok or not new or new == name:
            return
        counts = repository.events(self.catalog)
        other = next((e for e in counts if e.lower() == new.lower()
                      and e.lower() != name.lower()), None)
        if other and not self._ask(
                _("Rename event"), _("“{0}” already exists: merge “{1}” into it?").format(
                    other, name),
                _("The {0} photos of “{1}” join the {2} of “{3}”. No photo is deleted.")
                .format(counts.get(name, 0), name, counts.get(other, 0), other),
                [_("Merge")]):
            return
        self._close_viewer()
        progress, tick = self._progress(_("Moving photos…"), max(1, counts.get(name, 0)),
                                        _("Moving"))
        try:
            result = repository.rename_event(self.catalog, name, new, tick)
        except Exception as exc:
            QMessageBox.critical(self, _("Rename event"), str(exc))
            return
        finally:
            self._finish(progress)
            self.event_box.setCurrentIndex(0)
            self.refresh_table()
            self.event_covers.refresh()
        if result["failed"]:
            QMessageBox.warning(self, _("Rename event"), "\n".join(
                [_("{0} photos could not be moved:").format(result["failed"]),
                 *result["errors"]]))
        self.status.setText(
            (_("“{0}” merged into “{1}”.") if result["merged"] else
             _("Event “{0}” renamed “{1}”.")).format(name, other or new))

    def recompute_tickets(self) -> None:
        self.events_from_tickets(recompute=True)

    def events_from_tickets(self, recompute: bool = False) -> None:
        """Gli eventi dai biglietti in PDF (tickets.py): le foto di quella sera prendono
        il nome dell'artista, la locandina diventa la copertina. I biglietti scelti si
        ricordano: *recompute* li rilegge tutti e rifà gli eventi dei biglietti."""
        if self._job_running() or not self._src():
            return
        window = prefs.get("window")
        known = [f for f in window.get("tickets_files", []) if Path(f).exists()]
        if recompute:
            files = known
            if not files:
                self.status.setText(_("No ticket chosen yet: use “Events from tickets…”."))
                return
        else:
            files, _filter = QFileDialog.getOpenFileNames(
                self, _("Choose the tickets"), window.get("tickets_folder", str(Path.home())),
                _("PDF tickets (*.pdf)"))
            if not files:
                return
            prefs.update("window", {**window, "tickets_folder": str(Path(files[0]).parent),
                                    "tickets_files": list(dict.fromkeys(known + files))})
        old = repository.events_from_source(self.catalog, repository.TICKET) if recompute else {}
        root = self._root()

        def work(catalog, tick):
            found, unreadable = [], []
            for n, path in enumerate(files):
                tick(n, len(files) + 1, Path(path).name)
                try:
                    found += tickets.read(Path(path))
                except Exception:
                    unreadable.append(Path(path).name)
            # Le locandine vanno nella cartella «Copertine eventi»: da lì ogni evento di
            # quella sera le prende come copertina, anche uno fatto in un altro modo.
            saved = 0
            for event in found:
                if event.get("poster") is not None:
                    event["poster_file"] = repository.save_poster(
                        catalog, event["start"], event["artist"], event["poster"])
                    saved += 1
            rows = catalog.rows(root, light=True)
            taken = {n for n, count in repository.events(catalog).items() if count}
            proposals = tickets.propose(found, rows, taken - set(old))
            return {"proposals": proposals, "found": len(found), "unreadable": unreadable,
                    "posters": saved,
                    "photos": {r["id"]: (r["src_path"], r["rotation"] or 0) for r in rows}}

        def finished(result, stopped, error) -> None:
            if error:
                QMessageBox.critical(self, _("Tickets"), str(error))
                return
            if stopped or result is None:
                return
            if result["posters"]:
                self.event_covers.refresh()  # eventi già fatti di quelle sere
            if result["unreadable"]:
                QMessageBox.warning(self, _("Tickets"), "\n".join(
                    [_("These files could not be read:"), *result["unreadable"][:10]]))
            if not result["proposals"]:
                self.status.setText(
                    _("No ticket read in these files.") if not result["found"] else
                    _("{0} tickets read, but no photo with the camera date taken on those "
                      "evenings.").format(result["found"]))
                return
            dialog = SmartEventsDialog(
                result["proposals"], result["photos"], self, _("Events from tickets"),
                _("{0} tickets read; these have photos taken that evening (from an hour "
                  "before the start to three and a half hours after). The poster, when the ticket has "
                  "one, becomes the cover. Double-click a name to change it, untick the "
                  "ones you do not want.").format(result["found"]))
            if dialog.exec() != QDialog.DialogCode.Accepted:
                return
            chosen = dialog.chosen_proposals()
            self._apply_events([(name, p["ids"]) for name, p in chosen], repository.TICKET, old)
            for name, p in chosen:
                if p.get("poster_file") is not None:
                    repository.set_cover(self.catalog, name, file=p["poster_file"])
            self.event_covers.refresh()

        self._start_job(_("Reading the tickets…"), _("Tickets:"), work, finished)

    def _apply_events(self, chosen: list[tuple[str, list[int]]], source: str | None = None,
                      replace: dict[str, list[int]] | None = None) -> None:
        """Dà a ogni gruppo di foto il suo evento (e la cartella), con l'avanzamento.
        *source*: chi li ha fatti (per ricalcolarli); *replace*: gli eventi di prima, da
        ricalcolo, che si sciolgono (le loro foto non scelte tornano senza evento)."""
        replace = replace or {}
        kept = {i for _name, group in chosen for i in group}
        loose = [i for ids in replace.values() for i in ids if i not in kept]
        total = sum(len(group) for _name, group in chosen) + len(loose)
        self._close_viewer()
        progress, tick = self._progress(_("Moving photos…"), max(1, total), _("Moving"))
        changed = failed = 0
        errors: list[str] = []
        try:
            if loose:
                result = repository.set_event(self.catalog, loose, "", tick)
                failed += result["failed"]
                errors += result["errors"]
            for name, group in chosen:
                result = repository.set_event(self.catalog, group, name, tick)
                changed += result["changed"]
                failed += result["failed"]
                errors += result["errors"]
                if source:
                    repository.set_event_source(self.catalog, name, source)
            for name in set(replace) - {name for name, _group in chosen}:
                repository.delete_event(self.catalog, name)  # ormai senza foto: via dall'elenco
            repository.drop_empty_events(self.catalog)
        except Exception as exc:
            QMessageBox.critical(self, _("Set event"), str(exc))
        finally:
            self._finish(progress)
            self.refresh_table()
        message = _("Events set: {0}, on {1} photos.").format(len(chosen), changed)
        if failed:
            message += _(" Errors: {0}.").format(failed)
            QMessageBox.warning(self, _("Events"), "\n".join(
                [_("{0} photos could not be moved:").format(failed), *errors[:5]]))
        self.status.setText(message)

    # ---------- pulizia e annullamento ----------
    def _set_removal(self, key: str, on: bool) -> None:
        self.removal[key] = on
        prefs.update("removal", self.removal)
        self._show_removal_count()
        if self.catalog and key == "similar":
            self.dup_view.set_proposed(set(self._proposed()))

    # ---------- pagina Doppioni: gruppi di miniature ----------
    def _page_changed(self, key: str) -> None:
        on = key == "twins"
        self.view_switch.setVisible(not on)
        if on:
            self.content.setCurrentWidget(self.dup_view)
            # Le foto si vedono già nelle miniature dei gruppi: l'anteprima sarebbe un doppione.
            self.preview_box.setVisible(False)
        else:
            self._show_view()
            if self.view_mode == "table":
                self.show_preview()  # i riquadri dei volti solo nella pagina Persone
        if on:
            root = self._root()
            self._fill_duplicates(self.catalog.rows(root) if root else [])

    # ---------- tabella, mosaico, foto singola ----------
    def set_view(self, mode: str) -> None:
        self.view_mode = mode
        self.view_buttons[mode].setChecked(True)
        prefs.update("window", {"view": mode})
        if self.content.currentWidget() is not self.dup_view:
            self._show_view()

    def _show_view(self) -> None:
        widget = {"table": self.table, "mosaic": self.mosaic,
                  "single": self.single}[self.view_mode]
        self.content.setCurrentWidget(widget)
        self.preview_box.setVisible(self.view_mode == "table")
        self._refresh_view()
        widget.setFocus()

    def _refresh_view(self) -> None:
        """Mosaico e foto singola seguono righe, filtri e ordine della tabella."""
        if self.view_mode == "mosaic":
            model = self.photos
            photos = [(model.photo_id(r), model.text(r, 0), model.path(r),
                       model.rotation(r)[0] or 0, self._tile_info(r))
                      for r in range(model.rowCount())]
            self.mosaic.set_photos(photos)
            self._select_in_mosaic()
        elif self.view_mode == "single":
            if self.table.rowCount() and not self._selected_rows():
                self.table.selectRow(0)  # chiama show_preview
            else:
                self._show_single()

    def _tile_info(self, r: int) -> dict:
        """Voto, qualità, data e doppione della riga `r`, per la cella del mosaico; con
        una persona scelta anche i riquadri dei suoi volti, per vedere chi è."""
        model = self.photos
        score = model.key(r, QUALITY_COL)
        info = {
            "rating": model.record(r)["rating"],
            "quality": score,
            "level": quality_level(score, self.quality),
            "date": model.text(r, DATE_COL)[:10],
            "duplicate": bool(model.text(r, DUP_COL)),
        }
        found = self._person_boxes().get(model.photo_id(r))
        # I riquadri valgono per la foto girata come quando si sono cercati i volti: con
        # una rotazione proposta e non confermata la miniatura è girata in un altro modo.
        if found is not None and found[0] == (model.rotation(r)[0] or 0):
            info["faces"] = found[1]
        return info

    def _person_boxes(self) -> dict[int, tuple[int, list[tuple]]]:
        """I riquadri dei volti della persona scelta (filtro per persona, o persona
        scartata del pannello Persone), per foto. Solo con la pagina Persone aperta:
        nelle altre pagine la foto si vede pulita."""
        if self.sidebar.current != "people":
            return {}
        person = self.person_box.currentData()
        if person is None and self._discarded_person is not None:
            person = self._discarded_person[0]
        if person is None or not self.catalog:
            return {}
        if self._boxes_cache[0] != person:
            self._boxes_cache = (person, self.catalog.person_boxes(person))
        return self._boxes_cache[1]

    def _current_row(self) -> int | None:
        selected = self._selected_rows()
        if not selected:
            return None
        current = self.table.currentRow()
        return current if current in selected else selected[0]

    def _select_in_mosaic(self) -> None:
        row = self._current_row()
        current = None if row is None else self.photos.photo_id(row)
        self.mosaic.select(set(self.selected_ids()), current)

    def _mosaic_selected(self) -> None:
        ids, current = self.mosaic.selected_ids(), self.mosaic.current_id()
        self._syncing = True
        self.table.clearSelection()
        self._select_ids(ids, current)
        self._syncing = False
        self.show_preview()

    def _mosaic_menu(self, position) -> None:
        self.row_menu().exec(self.mosaic.viewport().mapToGlobal(position))

    def _step_photo(self, step: int) -> None:
        count = self.table.rowCount()
        row = self._current_row()
        if not count:
            return
        at = row + step if row is not None else 0
        self.table.selectRow(max(0, min(count - 1, at)))

    def _show_single(self) -> None:
        row = self._current_row()
        if row is None:
            self._single_request = None
            self.single.show_photo(QPixmap(), "", _("No photo to show"))
            return
        name = self.photos.text(row, 0)
        request = self._row_request(row, 1600, 1200)
        self._single_request = request
        self._single_faces = self._row_faces(row)
        image = self.preview_loader.request(request, priority=2)
        if image is not None:
            self._put_single(image, name)
        else:
            self.single.name.setText(name)  # la foto di prima resta finché arriva questa
        self._prefetch(row, 1600, 1200)

    def _put_single(self, image, name: str) -> None:
        if image.isNull():
            self.single.show_photo(QPixmap(), name, _("Preview not available."))
        else:
            image = mark_faces(image, self._single_faces, self._single_request)
            self.single.show_photo(QPixmap.fromImage(image), name)

    def _row_request(self, r: int, width: int, height: int) -> tuple:
        """La richiesta per thumbs.Loader: la foto della riga `r` come va mostrata."""
        path = self.photos.path(r)
        degrees, pending = self.photos.rotation(r)
        edits = self.photos.record(r)["edits"]
        # Il ritaglio vale sulla rotazione confermata: con una proposta si mostra senza.
        return (path, degrees or 0, edits if edits and not pending else None, width, height)

    def _row_faces(self, r: int) -> list[tuple]:
        """I riquadri dei volti della persona scelta nella foto della riga `r`, se
        valgono per la foto girata come si mostra (una rotazione proposta la gira
        in un altro modo)."""
        found = self._person_boxes().get(self.photos.photo_id(r))
        if found is None or found[0] != (self.photos.rotation(r)[0] or 0):
            return []
        return found[1]

    def _prefetch(self, r: int, width: int, height: int) -> None:
        """Prepara in anticipo le foto accanto, così passare alla prossima è immediato."""
        count = self.table.rowCount()
        ahead = [row for row in (r + 1, r + 2, r - 1) if 0 <= row < count]  # due dopo, una prima
        for near in ahead:
            self.preview_loader.request(self._row_request(near, width, height), priority=0)

    def _preview_arrived(self, request: tuple, image) -> None:
        if request == self._preview_request:
            self._put_preview(image)
        if request == self._single_request:
            row = self._current_row()
            self._put_single(image, self.photos.text(row, 0) if row is not None else "")

    def _put_preview(self, image) -> None:
        if image.isNull():
            self.preview.setPixmap(QPixmap())
            self.preview.setText(_("Preview not available."))
            return
        image = mark_faces(image, self._preview_faces, self._preview_request)
        pixmap = QPixmap.fromImage(image)
        pixmap.setDevicePixelRatio(self.preview.devicePixelRatioF())
        self.preview.setText("")
        self.preview.setPixmap(pixmap)

    def _fill_duplicates(self, rows) -> None:
        QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
        try:
            self.dup_view.set_groups(rows, set(self._proposed(rows)) if self.catalog else set())
        finally:
            QApplication.restoreOverrideCursor()

    def _keeper_changed(self, group: int, row_id: int) -> None:
        if self._job_running() or not self.catalog:
            self._fill_duplicates(self.catalog.rows(self._root()) if self.catalog else [])
            return
        self.catalog.set_keeper(group, row_id)
        self.refresh_table()
        self.status.setText(_("Group {0}: the photo to keep has changed.").format(group))

    def _preview_id(self, row_id: int) -> None:
        """Una miniatura cliccata: la sua foto diventa la selezione (per voto e menu)."""
        self.table.clearSelection()
        self._select_ids({row_id})
        r = self._row_of(row_id)
        if r is not None:
            self.table.setCurrentIndex(self.photos.index(r, 0))

    def _proposed(self, rows=None) -> dict[int, str]:
        """I doppioni che «Elimina doppioni» toglierebbe: id -> motivo. Tutte le copie
        tranne la migliore (le copie ridotte o ritoccate comprese: le caselle delle
        miniature decidono); gli scatti simili solo con «Anche scatti simili». Senza
        `rows` rilegge il catalogo (per togliere davvero si guarda sempre quello)."""
        return repository.candidates(
            self.catalog, False, True, self.removal.get("similar", False), False, 0,
            rows=rows)

    @staticmethod
    def _reasons_text(reasons: dict[int, str]) -> str:
        count = Counter(reasons.values())
        return ", ".join(text.format(count[key]) for key, text in (
            ("scartata", _("bad {0}")), ("doppione", _("duplicates {0}")),
            ("simile", _("similar shots {0}")), ("qualità", _("low quality {0}")),
            ("a mano", _("chosen by hand {0}")), ("whatsapp", _("from WhatsApp {0}")))
            if count[key])

    def _show_removal_count(self) -> None:
        """La nota sotto «Elimina doppioni»."""
        if not self.catalog:
            self.dup_note.setText(_("Nothing to remove with these choices."))
            return
        # Solo un'informazione, aggiornata a ogni voto: basta la tabella, senza rileggere.
        rows = list(self._rows.values())
        found = self._proposed(rows)
        self.dup_note.setText(
            _("Proposed: {0} ({1}).").format(len(found), self._reasons_text(found))
            if found else self._why_nothing(rows))

    def remove_duplicates(self) -> None:
        if self._job_running() or not self._src():
            return
        self._flush_viewer()
        if self.dup_view.groups:  # le caselle «Elimina» delle miniature decidono
            kinds = {row["id"]: row["dup_kind"] for row in self.catalog.rows(self._root())}
            found = {row_id: "simile" if kinds.get(row_id) == "simile" else "doppione"
                     for row_id in self.dup_view.checked_ids()}
            if not found:
                self.status.setText(_("No copy is ticked “Delete”: tick the copies to "
                                      "remove under their thumbnails."))
                return
        else:
            found = self._proposed()
        if not found:
            self.status.setText(self._why_nothing())
            return
        self._remove(found)

    def _why_nothing(self, rows=None) -> str:
        """Perché non si propone nessun doppione: la causa vera, non un'ipotesi."""
        if rows is None:
            rows = self.catalog.rows(self._root())
        missing = core.count_missing_visual(self.catalog, rows)
        if missing:
            return _("{0} photos are not analyzed yet: run step 3 “Analyze and tag”, then "
                     "“Find duplicates”.").format(missing)
        everything = repository.candidates(self.catalog, False, True, True, False, 0,
                                           rows=rows)
        similar = sum(1 for reason in everything.values() if reason == "simile")
        if similar and not self.removal.get("similar"):
            return _("No duplicates left. There are {0} similar shots: tick “Also similar "
                     "shots” to remove them too.").format(similar)
        return _("No duplicates left. After importing new photos run “Find duplicates” "
                 "again.")

    def remove_selected(self) -> None:
        if self._job_running() or not self._src():
            return
        ids = self.selected_ids()
        if not ids:
            self.status.setText(_("Select one or more rows."))
            return
        self._remove({row_id: "a mano" for row_id in ids})

    def remove_discarded(self) -> None:
        if self._job_running() or not self._src():
            return
        self._flush_viewer()  # il voto appena dato nel visore conta
        found = {row["id"]: "scartata" for row in self.catalog.rows(self._src())
                 if row["rating"] == core.RATE_DISCARD}
        if not found:
            self.status.setText(_("No photo is rated “Discard”."))
            return
        self._remove(found)

    def _remove(self, reasons: dict[int, str]) -> None:
        mode = self._removal_mode()
        info = {
            repository.REMOVE_LIBRARY:
                _("The files move to the trash of the library. “Undo” brings them back."),
            repository.REMOVE_SYSTEM:
                _("The files move to the system trash. “Undo” brings them back until the "
                  "trash is emptied; after that it copies them again from the folder they "
                  "came from."),
            repository.REMOVE_DELETE:
                _("The files are DELETED from the library. “Undo” can only copy them again "
                  "from the folder they came from: photos whose original is not available "
                  "now are left where they are."),
        }[mode]
        emptied = core.emptied_groups(self.catalog, self._root(), list(reasons))
        if emptied:
            info += _(" Warning: {0} duplicate groups would be left with no photo.").format(emptied)
        question = (_("Remove {0} photos from the library?").format(len(reasons))
                    + "\n" + self._reasons_text(reasons))
        if not self._ask(_("Remove photos"), question, info, [_("Remove")]):
            return
        self._close_viewer()
        progress, tick = self._progress(_("Removing…"), len(reasons), _("Removing"))
        try:
            result = repository.remove_photos(self.catalog, reasons, mode, tick)
        except Exception as exc:
            self._finish(progress)
            self.refresh_table()
            QMessageBox.critical(self, _("Remove photos"), str(exc))
            return
        self._finish(progress)
        self.refresh_table()
        message = _("Photos removed: {0}.").format(result["removed"])
        if result["no_origin"]:
            message += _(" Kept because the original is not available: {0}.").format(
                result["no_origin"])
        if result.get("no_keeper"):
            message += _(" Kept because the photo to keep of their group is missing or "
                         "changed: {0}.").format(result["no_keeper"])
        if result["failed"]:
            message += _(" Errors: {0}.").format(result["failed"])
        self.status.setText(message)

    def undo_last(self) -> None:
        if self._job_running() or not self._src():
            return
        found = repository.batches(self.catalog)
        if not found:
            self.status.setText(_("There is no removal to undo."))
            return
        self._undo(found[0]["batch"])

    def choose_undo(self) -> None:
        if self._job_running() or not self._src():
            return
        found = repository.batches(self.catalog)
        if not found:
            self.status.setText(_("There is no removal to undo."))
            return
        entries = [f"{n}.  " + _("{0}  ·  {1} photos").format(r["removed_at"], r["photos"])
                   + ("" if r["trashed"] else _("  ·  files deleted"))
                   for n, r in enumerate(found, 1)]
        picked, ok = QInputDialog.getItem(
            self, _("Restore a removal"), _("Removal to restore:"), entries, 0, False)
        if ok:
            self._undo(found[entries.index(picked)]["batch"])

    def fix_absent(self) -> None:
        if self._enqueue(_("Fix missing photos"), self.fix_absent) or not self._src():
            return
        QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
        try:
            ids = repository.absent_ids(self.catalog.rows(self._root()))
        finally:
            QApplication.restoreOverrideCursor()
        if not ids:
            self.status.setText(_("No missing photos: every file is in place."))
            self._show_cloud(self.catalog.rows(self._root()))
            return
        if not self._queued and self._ask(
                _("Missing photos"),
                _("{0} photos have a missing or empty file.").format(len(ids)),
                _("Where the original is still in its folder and unchanged, it is copied again. "
                  "The others are removed from the library: “Undo” tries the original again."),
                [_("Fix")]) is None:
            return

        def finished(result, stopped, error) -> None:
            self.refresh_table()
            if error:
                QMessageBox.critical(self, _("Missing photos"), str(error))
                return
            message = _("Recovered from the original: {0}. Removed: {1}.").format(
                result["recovered"], result["removed"])
            if result["failed"]:
                message += _(" Errors: {0}.").format(result["failed"])
            if stopped:
                message = _("Stopped. {0}").format(message)
            self.status.setText(message)

        self._start_job(_("Checking photos…"), _("Recovering"),
                        lambda catalog, tick: repository.fix_absent(catalog, ids, tick),
                        finished)

    def _undo(self, batch: str) -> None:
        self._close_viewer()
        progress, tick = self._progress(_("Restoring…"), 0, _("Restoring"))
        try:
            result = repository.undo(self.catalog, batch, tick, forget=thumbs.forget)
        except Exception as exc:
            self._finish(progress)
            self.refresh_table()
            QMessageBox.critical(self, _("Undo"), str(exc))
            return
        self._finish(progress)
        for path in result["changed"]:  # originali tornati al posto delle foto modificate
            self.mosaic.forget(path)
        self.refresh_table()
        message = _("Photos restored: {0}.").format(result["restored"])
        if result["failed"]:
            message += _(" Not restored: {0} (original missing or changed).").format(result["failed"])
        self.status.setText(message)

    # ---------- conversione ----------
    def _set_conversion(self, key: str, value) -> None:
        self.conversion[key] = value
        prefs.update("conversion", self.conversion)

    def convert_selected(self) -> None:
        if self._job_running():
            return
        self._flush_viewer()
        src = self._src()
        if not src or not self.catalog:
            return
        ids = self.selected_ids()
        if not ids:
            self.status.setText(_("Select one or more rows to convert."))
            return
        dest = self._dir(_("Folder for the converted photos"))
        if not dest:
            return
        progress, tick = self._progress(_("Converting…"), len(ids), _("Conversion"))
        try:
            result = core.convert_selected(
                self.catalog, src, ids, Path(dest), self.conversion["jpeg_quality"],
                self.frames_check.isChecked(), tick)
        except OSError as exc:
            self._finish(progress)
            QMessageBox.critical(self, _("Conversion"), str(exc))
            return
        stopped = self._finish(progress)
        message = _("Converted to JPEG: {0}, in {1}.").format(result['converted'], dest)
        if stopped:
            message = _("Stopped, the files already converted remain. {0}").format(message)
        if result["extra"]:
            message += _(" Extra images extracted: {0}.").format(result['extra'])
        if result["failed"]:
            message += _(" Errors: {0}.").format(result['failed'])
        self.status.setText(message)

    # ---------- filtri su data e luogo ----------
    @staticmethod
    def _fill(box: QComboBox, all_label: str, entries: list[tuple[str, object]]) -> None:
        """Riempie la lista conservando la scelta, se esiste ancora."""
        chosen = box.currentData()
        box.blockSignals(True)
        box.clear()
        box.addItem(all_label, None)
        for text, value in entries:
            box.addItem(text, value)
        index = 0 if chosen is None else box.findData(chosen)
        box.setCurrentIndex(max(index, 0))
        box.blockSignals(False)

    def _fill_filters(self) -> None:
        values = list(self._meta.values())
        years = Counter(v[0] for v in values if v[0])
        months = Counter(v[1] for v in values if v[1])
        countries = Counter(v[4] for v in values)
        self._fill(self.year_box, _("All years"),
                   [(f"{y}  ({n})", y) for y, n in sorted(years.items(), reverse=True)])
        self._fill(self.month_box, _("All months"),
                   [(f"{search.month_name(m).capitalize()}  ({n})", m) for m, n in sorted(months.items())])
        self._fill(self.country_box, _("All countries"),
                   [(f"{c or _('No place')}  ({n})", c) for c, n in sorted(countries.items())])
        self._fill_cities()
        # Senza intervallo attivo le due date seguono la prima e l'ultima foto.
        days = sorted(v[2] for v in values if v[2])
        if days and not self.range_check.isChecked():
            for edit, day in ((self.from_date, days[0]), (self.to_date, days[-1])):
                edit.blockSignals(True)
                edit.setDate(QDate.fromString(day, "yyyy-MM-dd"))
                edit.blockSignals(False)

    def _fill_cities(self) -> None:
        country = self.country_box.currentData()
        cities = Counter(v[3] for v in self._meta.values()
                         if country is None or v[4] == country)
        self._fill(self.city_box, _("All towns"),
                   [(f"{c or _('No place')}  ({n})", c)
                    for c, n in sorted(cities.items(), key=lambda i: i[0].casefold())])

    def _country_changed(self) -> None:
        self._fill_cities()
        self.apply_filter()

    def _fill_events(self) -> None:
        found = Counter(self._events.values())
        entries = [(f"{name or _('No event')}  ({n})", name)
                   for name, n in sorted(found.items(), key=lambda i: i[0].casefold())]
        self._fill(self.event_box, _("All events"), entries)
        if hasattr(self, "event_covers"):
            self.event_covers.refresh()

    def _fill_people(self) -> None:
        """La lista del filtro per persona: nomi e gruppi presenti in questa sorgente."""
        photos = Counter(person for row_id, found in self._who.items()
                         if row_id in self._meta for person, _unused in found)
        entries = [(f"{p['name'] or _('Unnamed no. {0}').format(p['id'])}  ({photos[p['id']]})",
                    p["id"]) for p in self.catalog.people() if photos[p["id"]]]
        self._fill(self.person_box, _("Everyone"), entries)

    def _place_date_filters(self) -> tuple[list, list[str]]:
        """(controlli da applicare a ogni foto, loro descrizione)."""
        checks, names = [], []
        year, month = self.year_box.currentData(), self.month_box.currentData()
        country, city = self.country_box.currentData(), self.city_box.currentData()
        if year is not None:
            checks.append(lambda v: v[0] == year)
            names.append(_("year {0}").format(year))
        if month is not None:
            checks.append(lambda v: v[1] == month)
            names.append(self.month_box.currentText().split("  ")[0].lower())
        if self.range_check.isChecked():
            first = self.from_date.date().toString("yyyy-MM-dd")
            last = self.to_date.date().toString("yyyy-MM-dd")
            checks.append(lambda v: first <= v[2] <= last)
            names.append(_("from {0} to {1}").format(self.from_date.text(), self.to_date.text()))
        if country is not None:
            checks.append(lambda v: v[4] == country)
            names.append(_("country {0}").format(country) if country else _("no country"))
        if city is not None:
            checks.append(lambda v: v[3] == city)
            names.append(_("town {0}").format(city) if city else _("no town"))
        return checks, names

    # ---------- preferenze ----------
    def open_preferences(self, page: str = "appearance") -> None:
        current = {
            "appearance": prefs.get("appearance"),
            "technical": self.technical_action.isChecked(),
            "guide": not self.guide.isHidden(),
            "quality": dict(self.quality),
            "conversion": dict(self.conversion),
            "ai": tagging.load_settings(),
            "cache": prefs.get("cache"),
            "editing": prefs.get("editing"),
            "faces": dict(self.face_prefs),
        }
        # Dal menu arriva False (il segnale "triggered"), non il nome di una pagina.
        dialog = PreferencesDialog(self, current, page or "appearance")
        dialog.show_guide.connect(lambda: self._set_guide(True))
        dialog.delete_faces.connect(self.delete_faces)
        dialog.clear_tags.connect(self.clear_tags)
        dialog.clear_birthdays.connect(self.clear_birthdays)
        dialog.download_translator.connect(lambda: self.download_translator())
        if dialog.exec() == QDialog.DialogCode.Accepted:
            self.apply_preferences(current, dialog.values())

    def apply_preferences(self, before: dict, after: dict) -> None:
        """Salva e applica subito quello che è cambiato."""
        if after["ai"] != before["ai"]:
            tagging.save_settings(after["ai"])
        if after["appearance"] != before["appearance"]:
            prefs.update("appearance", after["appearance"])
            self._apply_look(after["appearance"])
        self.quality = dict(after["quality"])
        prefs.update("quality", self.quality)
        for spin, key in ((self.bad_spin, "bad"), (self.similar_spin, "similar")):
            spin.setValue(self.quality[key])
        self.bad_spin.valueChanged.emit(self.bad_spin.value())  # testo di «Escludi qualità…»
        self.conversion = {**self.conversion, **after["conversion"]}
        prefs.update("conversion", self.conversion)
        self.frames_check.blockSignals(True)
        self.frames_check.setChecked(self.conversion["extract_frames"])
        self.frames_check.blockSignals(False)
        self.technical_action.setChecked(after["technical"])
        if after["cache"] != before["cache"]:
            prefs.update("cache", after["cache"])
            thumbs.configure(after["cache"]["thumbs_mb"])  # oltre il tetto: si cancella subito
        if after["editing"] != before["editing"]:
            prefs.update("editing", after["editing"])
        if after["faces"] != before["faces"]:
            # Le soglie salvate prendono il posto di quelle cambiate per poco nel pannello.
            self.face_prefs = dict(after["faces"])
            prefs.update("faces", self.face_prefs)
            self.match_spin.setValue(self.face_prefs["match"])
            self.detect_spin.setValue(self.face_prefs["detect"])
            self.min_face_spin.setValue(self.face_prefs["min_size"])
        self.refresh_table()  # ridisegna la tabella con colori e tema nuovi
        message = _("Preferences saved.")
        if after["ai"] != before["ai"]:
            message += (_(" For photos already tagged: Tag with AI → Run AI on all again."))
        self.status.setText(message)
        chosen = after["appearance"].get("language")
        if chosen and chosen != before["appearance"].get("language"):
            QMessageBox.information(
                self, _("Language"), _("Close and reopen PhotoLibre to change the language."))

    def _apply_look(self, look: dict) -> None:
        themes.apply(QApplication.instance(), look["style"], look["theme"])
        self.sidebar.refresh_icons()
        self.rating_bar.refresh_icons()
        self.photo_bar.refresh_icons()
        self.sort_bar.refresh_icons()
        sidebar.refresh_glyphs(self)
        self.search_edit.refresh_icons()
        sidebar.refresh_tools(self)
        if self.viewer is not None:
            self.viewer.rating_bar.refresh_icons()
            sidebar.refresh_glyphs(self.viewer)

    def _system_scheme_changed(self, *_args) -> None:
        """Il Mac è passato da chiaro a scuro (o viceversa), magari da solo la sera:
        con il tema «come il sistema» colori e testi devono seguirlo, altrimenti
        il testo resta scuro sui controlli diventati scuri."""
        look = prefs.get("appearance")
        if look["theme"] != "system" or getattr(self, "_following_scheme", False):
            return
        self._following_scheme = True
        try:
            self._apply_look(look)
        finally:
            self._following_scheme = False

    def open_model_dialog(self) -> None:
        self.open_preferences("environment")

    # ---------- menu contestuali ----------
    def _selected_paths(self) -> list[str]:
        return [self.photos.path(r) for r in self._selected_rows()]

    def show_info(self) -> None:
        """I campi del catalogo e i dati EXIF della foto corrente."""
        row = self._current_row()
        if row is None or not self.catalog:
            self.status.setText(_("Select a photo first."))
            return
        full = self.catalog.row(self.photos.photo_id(row))  # con l'EXIF salvato
        if full is None:
            return
        InfoDialog(full, self.photos.path(row), self).exec()

    def row_menu(self) -> QMenu:
        """Il menu del clic destro sulle righe selezionate."""
        menu = QMenu(self)
        rows = self._selected_rows()
        if rows:
            current = self.table.currentRow()
            row = current if current in rows else rows[0]
            menu.addAction(_("Preview and adjustments"), lambda: self.open_viewer(row))
            menu.addSeparator()
            current_rating = self.photos.record(row)["rating"]
            dark = self.palette().window().color().lightness() < 128
            for rating, (_unused, name, _unused, _unused, key) in sidebar.RATINGS.items():
                action = menu.addAction(
                    sidebar.rating_icon(rating, dark), f"{name}\t{key}",
                    lambda _unused=False, r=rating: self.rate_selected(r))
                action.setCheckable(True)
                action.setChecked(current_rating == rating)
            menu.addAction(_("Remove rating"), lambda: self.rate_selected(None))
            menu.addAction(_("Set event…"), self.set_event)
            events = {self._events.get(self.photos.photo_id(r), "") for r in rows} - {""}
            if len(events) == 1:
                [event_name] = events
                menu.addAction(_("Rename event “{0}”…").format(event_name),
                               lambda: self.rename_event(event_name))
            if events:
                menu.addAction(_("Remove from event “{0}”").format(next(iter(events)))
                               if len(events) == 1 else _("Remove from events"),
                               self.remove_from_event)
            cover = menu.addAction(_("Use as event cover"), self.use_as_cover)
            event = self._events.get(self.photos.photo_id(row), "")
            cover.setEnabled(len(rows) == 1 and bool(event))
            if len(rows) == 1 and event:
                cover.setText(_("Use as cover of “{0}”").format(event))
            menu.addAction(_("Information…"), self.show_info)
            menu.addSeparator()
            undo_keys = QKeySequence(QKeySequence.StandardKey.Undo).toString(
                QKeySequence.SequenceFormat.NativeText)
            menu.addAction(f"{_('Undo last edit')}\t{undo_keys}", self.undo_last_edit)
            menu.addSeparator()
            openwith.add_to_menu(menu, self, self._selected_paths(), self.status.setText)
            menu.addSeparator()
        menu.addAction(self.technical_action)
        return menu

    def _table_menu(self, position) -> None:
        # Clic destro su una riga non selezionata: diventa lei la selezione.
        index = self.table.indexAt(position)
        if index.isValid() and index.row() not in self._selected_rows():
            self.table.selectRow(index.row())
        self.row_menu().exec(self.table.viewport().mapToGlobal(position))

    def _edit_current(self) -> None:
        """Apre l'editor sulla foto che l'anteprima mostra."""
        rows = self._selected_rows()
        if rows:
            current = self.table.currentRow()
            self.open_viewer(current if current in rows else rows[0])

    def _preview_menu(self, position) -> None:
        if self._selected_rows():
            self.row_menu().exec(self.preview.mapToGlobal(position))

    # ---------- finestra di anteprima ----------
    def visible_ids(self) -> list[int]:
        """Le foto mostrate in tabella, nell'ordine in cui si vedono."""
        return self.photos.ids()

    def open_viewer(self, row: int) -> None:
        if not 0 <= row < self.table.rowCount():
            return
        self._open_viewer_id(self.photos.photo_id(row))

    def _open_viewer_id(self, row_id: int) -> None:
        if not self.catalog:
            return
        if self.viewer is None:
            self.viewer = PhotoViewer(self)
        self.viewer.show()
        self.viewer.raise_()
        self.viewer.activateWindow()
        self.viewer.show_photo(row_id, self.visible_ids())

    def _flush_viewer(self) -> None:
        """Le regolazioni appena fatte nell'anteprima finiscono subito nel catalogo."""
        if self.viewer is not None and self.viewer.isVisible():
            self.viewer.save()

    def _close_viewer(self) -> None:
        """Chiude le finestre che lavorano sul catalogo e sulla sorgente attuali."""
        if self.viewer is not None and self.viewer.isVisible():
            self.viewer.close()

    def viewer_closed(self, changed: bool) -> None:
        if not changed or not self.catalog:
            return
        chosen = set(self.selected_ids())
        self.refresh_table()
        self._select_ids(chosen)

    def _select_ids(self, ids: set[int], current: int | None = None) -> None:
        """Aggiunge alla selezione le righe di quelle foto (e, se c'è, la rende corrente)."""
        model = self.table.selectionModel()
        rows = sorted(r for r in map(self._row_of, ids) if r is not None)
        selection = QItemSelection()
        last = self.table.columnCount() - 1
        start = previous = None
        for r in rows + [None]:  # righe consecutive in un solo intervallo
            if start is not None and (r is None or r != previous + 1):
                selection.select(self.photos.index(start, 0), self.photos.index(previous, last))
                start = None
            if r is not None and start is None:
                start = r
            previous = r
        model.select(selection, QItemSelectionModel.SelectionFlag.Select)
        r = self._row_of(current)
        if r is not None:
            model.setCurrentIndex(self.photos.index(r, 0),
                                  QItemSelectionModel.SelectionFlag.NoUpdate)

    def update_row(self, row_id: int) -> None:
        """Aggiorna le celle di una foto che l'anteprima ha cambiato, senza rifare tutto."""
        self.update_rows([row_id])

    def update_rows(self, ids: list[int]) -> None:
        """Rilegge dal catalogo le foto `ids` e ne aggiorna celle, mosaico e conteggi."""
        fresh = self.catalog.rows_by_id(ids)
        for row_id, row in fresh.items():
            if row_id in self._rows:
                self._rows[row_id] = row
        # Le celle si rifanno dalla riga nuova; se cambia la colonna dell'ordine, le righe
        # si riordinano (selezione e riga corrente le seguono).
        shown = self.photos.update(fresh)
        if self.view_mode == "mosaic":
            for row_id in shown:
                r = self._row_of(row_id)
                if r is not None:
                    self.mosaic.update_info(row_id, self._tile_info(r))
        self.mosaic.viewport().update()
        self._count_timer.start()  # tra un attimo: votare di seguito resta immediato
        self.show_preview()

    # ---------- volti e persone ----------
    def find_faces(self) -> None:
        if self._enqueue(_("Find faces"), self.find_faces):
            return
        src = self._src()
        if not src or not self.catalog:
            return
        missing, total = core.missing_faces(self.catalog, src)
        if total == 0:
            self.status.setText(_("Import some photos first (step 2)."))
            return
        only_missing = True
        if self._queued and not missing:
            return
        if missing < total and not self._queued:
            done_before = total - missing
            only_new = _("New ones only ({0})").format(missing)
            picked = self._ask(
                _("Find faces"), _("Faces were already searched in {0} of {1} photos.").format(done_before, total),
                _("Names and corrections are kept in any case."),
                [only_new, _("Search all again")])
            if picked is None:
                return
            only_missing = picked == only_new
        todo = missing if only_missing else total

        detect, match = self.detect_spin.value() / 100, self.match_spin.value() / 100
        min_size = self.min_face_spin.value()

        def work(catalog, tick):
            from photolibre import faces
            faces.set_min_score(detect)
            faces.set_min_percent(min_size)
            done, found, failed = core.find_faces(catalog, src, only_missing, tick)
            assigned, groups = core.group_faces(catalog, match)
            return done, found, failed, assigned, groups

        def finished(result, stopped, error) -> None:
            self.people_changed()
            if error:
                QMessageBox.critical(self, _("Faces"), str(error))
                return
            done, found, failed, assigned, groups = result
            message = (_("Photos searched: {0}, faces: {1}. Assigned to named people: {2}. "
                           "Unnamed groups: {3}.").format(done, found, assigned, groups))
            if failed:
                message += _(" Errors: {0}.").format(failed)
            if stopped:
                message = (_("Stopped after {0} of {1} photos, saved and grouped. “New ones "
                               "only” resumes with the rest. {2}").format(done, todo, message))
            self.status.setText(message)
            if self.catalog.people() and not self._close_requested and not self._queue:
                self.sidebar.select("people")  # l'elenco delle persone trovate

        self._start_job(_("Loading models…"), _("Faces in"), work, finished)

    def show_discarded_person(self, person: int | None) -> None:
        """Mostra nella vista solo le foto di una persona scartata (None: nessuna)."""
        before = self._discarded_person
        self._discarded_person = None
        if person is not None and self.catalog:
            faces = self.catalog.person_faces(person)
            name = next((p["name"] for p in self.catalog.people(True) if p["id"] == person),
                        None)
            self._discarded_person = (person, name or _("Unnamed"),
                                      {f["photo_id"] for f in faces})
        if before is not None or self._discarded_person is not None:
            self.apply_filter()

    def select_photos(self, ids: set[int]) -> None:
        """Seleziona nella vista proprio queste foto (la prima diventa corrente)."""
        self.table.clearSelection()
        first = next((self.photos.photo_id(r) for r in sorted(
            r for r in map(self._row_of, ids) if r is not None)), None)
        self._select_ids(ids, first)

    def people_changed(self) -> None:
        """Nomi o volti cambiati: aggiorna colonne, filtro e anteprima."""
        if not self.catalog:
            return
        self._who = self.catalog.photo_people()
        self._boxes_cache = (None, {})  # volti spostati o tolti: i riquadri si rileggono
        rows = {r["id"]: r for r in self.catalog.rows(self._root())}
        self.photos.set_people(self._who)
        self.photos.update(rows)
        self._fill_people()
        self._show_face_counts()
        self.apply_filter()
        if self.viewer is not None and self.viewer.isVisible():
            self.viewer.show_faces()
        if self.people_panel is not None:
            self.people_panel.refresh()

    def delete_faces(self) -> None:
        if not self.catalog:
            return
        if not self._ask(_("Delete face data"),
                         _("Delete faces, names and crops from the whole catalog?"),
                         _("Photos are not touched. The names you gave are lost."),
                         [_("Delete")]):
            return
        self.catalog.delete_face_data()
        self.people_changed()
        self.status.setText(_("Face data deleted from the catalog."))

    def clear_birthdays(self) -> None:
        if not self.catalog:
            return
        count = len(self.catalog.birthdays())
        if not count:
            self.status.setText(_("No birthday saved."))
            return
        if not self._ask(_("Delete birthdays"),
                         _("Delete the {0} birthdays saved in the catalog?").format(count),
                         _("People and photos are not touched; the events already named "
                           "stay as they are."), [_("Delete")]):
            return
        self.catalog.clear_birthdays()
        if self.people_panel is not None:
            self.people_panel.refresh()
        self.status.setText(_("Birthdays deleted from the catalog."))

    # ---------- rotazione ----------
    def check_rotations(self) -> None:
        if self._enqueue(_("Rotation check"), self.check_rotations):
            return
        src = self._src()
        if not src or not self.catalog:
            return
        rows = self.catalog.rows(src)
        if not rows:
            self.status.setText(_("Import some photos first (step 2)."))
            return
        checked = sum(r["rot_suggested"] is not None for r in rows)
        only_missing = self._queued
        if self._queued and checked == len(rows):
            return
        if checked and not self._queued:
            box = QMessageBox(self)
            box.setWindowTitle(_("Rotation"))
            box.setText(_("{0} of {1} photos are already checked.").format(checked, len(rows)))
            box.setInformativeText(_("The rotations you already decided stay valid."))
            skip_btn = box.addButton(_("Skip checked ones"), QMessageBox.ButtonRole.AcceptRole)
            redo_btn = box.addButton(_("Check all again"), QMessageBox.ButtonRole.ActionRole)
            box.addButton(_("Cancel"), QMessageBox.ButtonRole.RejectRole)
            box.exec()
            if box.clickedButton() == skip_btn:
                only_missing = True
            elif box.clickedButton() != redo_btn:
                return
        todo = len(rows) - checked if only_missing else len(rows)

        def finished(result, stopped, error) -> None:
            self.refresh_table()
            if error:
                QMessageBox.critical(self, _("Rotation"), str(error))
                return
            done, proposed, failed = result
            self.review_check.setChecked(proposed > 0)
            message = _("Photos checked: {0}. Suggestions to review: {1}. Errors: {2}.").format(done, proposed, failed)
            if stopped:
                message = (_("Stopped after {0} of {1} photos, saved: {2} suggestions. “Skip "
                               "checked ones” resumes with the rest.").format(done, todo, proposed))
            self.status.setText(message)

        self._start_job(
            _("Loading model…"), _("Rotation"),
            lambda catalog, tick: core.check_rotations(catalog, src, only_missing, tick), finished)

    def _selected_rows(self) -> list[int]:
        # Dagli intervalli della selezione: selectedRows() chiederebbe al modello ogni
        # cella, e con migliaia di righe selezionate costava secondi.
        rows: set[int] = set()
        for chosen in self.table.selectionModel().selection():
            rows.update(range(chosen.top(), chosen.bottom() + 1))
        return sorted(rows)

    def accept_rotation(self) -> None:
        self._decide(lambda shown, pending: shown if pending else None, advance=True)

    def reject_rotation(self) -> None:
        self._decide(lambda shown, pending: 0, advance=True)

    def turn_rotation(self) -> None:
        # Parte da ciò che l'anteprima mostra: ogni clic aggiunge un quarto di giro.
        self._decide(lambda shown, pending: (shown + 90) % 360, advance=False)

    def _decide(self, choose, advance: bool) -> None:
        """Applica choose(gradi mostrati, da rivedere) alle righe selezionate."""
        rows = self._selected_rows()
        if not self.catalog or not rows:
            self.status.setText(_("Select one or more rows."))
            return
        self._flush_viewer()
        changed: list[int] = []
        last = self.photos.photo_id(rows[-1])
        for r in rows:
            shown, pending = self.photos.rotation(r)
            degrees = choose(shown, pending)
            if degrees is None:
                continue
            row_id = self.photos.photo_id(r)
            self.catalog.set_rotation(row_id, degrees)
            changed.append(row_id)
        self.catalog.commit()
        fresh = self.catalog.rows_by_id(changed)
        for row_id, row in fresh.items():
            if row_id in self._rows:
                self._rows[row_id] = row
        self.photos.update(fresh)
        if self.viewer is not None and self.viewer.isVisible():
            self.viewer.reload()  # il ritaglio segue la rotazione
        self.apply_filter()
        if advance and self.review_check.isChecked():
            # Seleziona la proposta successiva, per rivederle una dopo l'altra.
            following = self.photos.next_shown_after(last)
            if following is not None:
                self.table.selectRow(following)
        self.show_preview()
        self.status.setText(_("Rotation updated for {0} photos.").format(len(changed)))

    def apply_filter(self) -> None:
        """Mostra le righe che passano tutti i filtri attivi."""
        review = self.review_check.isChecked()
        dups = self.dup_check.isChecked()
        whatsapp = self.whatsapp_check.isChecked()
        bad = self.bad_check.isChecked()
        small = self.small_check.isChecked()
        pixels = self.small_spin.value() * 1_000_000
        hide_dups = self.hide_dup_check.isChecked()
        hide_discarded = self.hide_discarded_check.isChecked()
        limit = self.bad_spin.value()
        checks, place_names = self._place_date_filters()
        rating = self.rating_box.currentData()
        if rating is not None:
            place_names.append(self.rating_box.currentText().lower())
        event = self.event_box.currentData()
        if event is not None:
            place_names.append(_("event {0}").format(event) if event else _("no event"))
        person = self.person_box.currentData()
        if person is not None:
            place_names.append(self.person_box.currentText().split("  (")[0])
        discarded_person = self._discarded_person
        if discarded_person is not None:
            place_names.append(_("{0} (discarded)").format(discarded_person[1]))
        model = self.photos
        filtering = (self.search_rank is not None or checks or rating is not None
                     or event is not None or person is not None or review or dups
                     or discarded_person is not None
                     or whatsapp or hide_dups or hide_discarded or bad or small)
        passing: list[tuple[int, int]] = []  # (posizione nel modello, id)
        for p in (model.positions() if filtering else ()):
            row = model.record_at(p)
            row_id = row["id"]
            keep = self.search_rank is None or row_id in self.search_rank
            if keep and checks:
                keep = all(check(self._meta[row_id]) for check in checks)
            if keep and rating is not None:
                keep = (row["rating"] or "") == rating
            if keep and event is not None:
                keep = self._events.get(row_id, "") == event
            if keep and person is not None:
                keep = any(who == person for who, _unused in self._who.get(row_id, []))
            if keep and discarded_person is not None:
                keep = row_id in discarded_person[2]
            if keep and review:
                keep = rotation_state(row)[2]
            if keep and dups:
                keep = row["dup_group"] is not None
            if keep and whatsapp:
                keep = row_id in self._whatsapp
            if keep and hide_dups:
                keep = row_id not in self._extra_duplicates
            if keep and hide_discarded:
                keep = row["rating"] != core.RATE_DISCARD
            if keep and small:
                # Senza misure (file non letto) non si sa: la foto non passa.
                area = (row["width"] or 0) * (row["height"] or 0)
                keep = 0 < area < pixels
            if keep and bad:
                score = model.cell(p, QUALITY_COL)[1]
                keep = score is not None and score < limit
            if keep:
                passing.append((p, row_id))
        # Cercando per descrizione si tengono le più pertinenti tra quelle filtrate.
        if self.search_rank is not None and self.search_limited:
            passing.sort(key=lambda item: self.search_rank[item[1]])
            del passing[SEARCH_SHOWN:]
        model.set_filter({p for p, _unused in passing} if filtering else None)
        shown = range(model.rowCount())
        active = [name for name, on in (
            (_("search"), self.search_rank is not None),
            *((name, True) for name in place_names),
            (_("rotation suggestions"), review), (_("duplicates"), dups),
            (_("WhatsApp"), whatsapp),
            (_("quality below {0}").format(limit), bad),
            (_("smaller than {0} MP").format(f"{self.small_spin.value():g}"), small),
            (_("duplicates hidden"), hide_dups), (_("discarded hidden"), hide_discarded),
        ) if on]
        self.filter_label.setVisible(bool(active))
        self.search_edit.set_filtered(bool(active))
        self.filter_label.setText(
            _("Showing {0} of {1}  ·  filter: {2}").format(len(shown), model.total(), ', '.join(active)))
        if self.content.currentWidget() is not self.dup_view:
            self._refresh_view()
            # La stessa foto può restare scelta con un'altra persona: l'anteprima si
            # ridisegna con i riquadri dei volti giusti.
            self.show_preview()

    def _sort_by(self, column: int) -> None:
        # Passare dall'intestazione aggiorna insieme freccia e ordine del modello.
        self.table.horizontalHeader().setSortIndicator(column, Qt.SortOrder.AscendingOrder)

    def _filter_and_sort(self, on: bool, column: int) -> None:
        if on:
            self._sort_by(column)
        self.apply_filter()

    # ---------- analisi visiva, doppioni, ricerca ----------
    def _job_running(self) -> bool:
        """Mentre un'analisi gira, le altre operazioni sul catalogo aspettano."""
        if self._job is None:
            return False
        self.status.setText(_("A job is running: wait for it or press Stop."))
        return True

    def _enqueue(self, name: str, start) -> bool:
        """Se un lavoro è in corso mette `start` in coda e ritorna True."""
        if self._job is None:
            return False
        if name not in [queued for queued, _start in self._queue]:
            self._queue.append((name, start))
            self._show_queue()
        self.status.setText(_("Queued: {0}. It starts by itself, on the new photos only.")
                            .format(name))
        return True

    def _run_next(self) -> None:
        """Avvia il prossimo lavoro in coda; quelli che non hanno nulla da fare si saltano."""
        while self._job is None and self._queue and not self._close_requested:
            _name, start = self._queue.pop(0)
            self._queued = True
            try:
                start()
            finally:
                self._queued = False
        self._show_queue()

    def _empty_queue(self) -> None:
        self._queue.clear()
        self._show_queue()

    def _show_queue(self) -> None:
        self.queue_box.setVisible(bool(self._queue))
        self.queue_label.setText(_("Next: {0}").format(
            "  →  ".join(name for name, _start in self._queue)))

    def _start_job(self, label: str, verb: str, work, finished, describe=None,
                   live: bool = False) -> None:
        """Avvia `work(catalog, tick)` in secondo piano; a fine lavoro chiama
        `finished(risultato, fermato, errore)` nella finestra. `describe(nome)`, se
        c'è, scrive la riga di avanzamento al posto di quella standard. Con `live` (le
        importazioni) le foto nuove compaiono in tabella mentre il lavoro va avanti."""
        if self._job_running() or not self.catalog:
            return
        self._flush_viewer()
        job = Job(self.catalog.db_path, work, self)
        self._job = job
        self.job_label.setText(label)
        self.job_bar.setRange(0, 0)  # finché i modelli si caricano non c'è un totale
        self.job_stop.setEnabled(True)
        self.job_box.setVisible(True)

        def show(i: int, n: int, name: str) -> None:
            self.job_bar.setRange(0, n)
            self.job_bar.setValue(i - 1)
            count = f"{i}/{n}" if n else str(i)  # n = 0: il totale non si sa ancora
            if job.cancelled:
                text = _("Stopping…")
            elif describe:
                text = describe(name)
            else:
                text = f"{verb} {name} ({count})"
            self.job_label.setText(text)

        def done() -> None:
            self._live_timer.stop()
            stopped = job.cancelled
            self._job = None
            self.job_box.setVisible(False)
            job.deleteLater()
            error = job.error
            # Interrotto o fallito: chi veniva dopo contava su questo lavoro.
            dropped = len(self._queue) if stopped or error else 0
            if stopped or error:
                self._empty_queue()
            finished(job.result, stopped, error)
            if dropped:
                self.status.setText(self.status.text()
                                    + _(" Queue emptied: {0} jobs not started.").format(dropped))
            if self._close_requested:
                QTimer.singleShot(0, self.close)
            else:
                self._run_next()

        job.progress.connect(show)
        job.finished.connect(done)
        job.start()
        if live:
            self._live_timer.start()

    def _stop_job(self) -> None:
        """Ferma il lavoro in corso; la coda si svuota quando si è fermato."""
        if self._job is not None:
            self._job.cancelled = True
            self.job_stop.setEnabled(False)
            self.job_label.setText(_("Stopping…"))

    def _progress(self, label: str, total: int, verb: str):
        """(finestra di avanzamento, funzione da chiamare a ogni foto).

        «Interrompi» ferma il lavoro: quanto fatto fin lì resta salvato.
        """
        progress = QProgressDialog(label, _("Stop"), 0, total, self)
        progress.setWindowModality(Qt.WindowModality.WindowModal)
        progress.setMinimumDuration(0)
        self._operation = progress

        def tick(i: int, n: int, name: str) -> bool:
            progress.setMaximum(n)
            progress.setValue(i - 1)
            progress.setLabelText(f"{verb} {name} ({i}/{n})")
            QApplication.processEvents()
            return not progress.wasCanceled()

        return progress, tick

    def _finish(self, progress: QProgressDialog) -> bool:
        """Chiude l'avanzamento. True se il lavoro è stato interrotto."""
        stopped = progress.wasCanceled()  # va letto prima: la chiusura "annulla"
        progress.close()
        self._operation = None
        if self._close_requested:  # si era chiesto di uscire: ora che è salvato
            QTimer.singleShot(0, self.close)
        return stopped

    def analyze_images(self) -> None:
        if self._enqueue(_("Analyze images"), self.analyze_images):
            return
        src = self._src()
        if not src or not self.catalog:
            return
        missing, total = core.missing_visual(self.catalog, src)
        if total == 0:
            self.status.setText(_("Import some photos first (step 2)."))
            return
        # Punteggi di qualità di una versione precedente: si rifanno da soli, ed è veloce
        # (niente impronte né CLIP). Prima le foto mai analizzate, poi questi.
        if core.count_outdated_quality(self.catalog, src):
            self._enqueue_rescore(src, first=not missing)
        only_missing = True
        if self._queued and not missing:
            self.tag()
            return
        if missing < total and not self._queued:
            box = QMessageBox(self)
            box.setWindowTitle(_("Analyze images"))
            box.setText(_("{0} of {1} photos are already analyzed.").format(total - missing, total))
            box.setInformativeText(_("Skip those already done, or redo everything?"))
            skip_btn = box.addButton(_("Skip analyzed ones"), QMessageBox.ButtonRole.AcceptRole)
            redo_btn = box.addButton(_("Analyze all again"), QMessageBox.ButtonRole.ActionRole)
            box.addButton(_("Cancel"), QMessageBox.ButtonRole.RejectRole)
            box.exec()
            if box.clickedButton() == redo_btn:
                only_missing = False
            elif box.clickedButton() != skip_btn:
                return
            if only_missing and missing == 0:
                self.tag()  # analizzate tutte: restano le etichette
                return
        self._launch_analysis(src, only_missing, missing if only_missing else total)
        self._enqueue(_("Tag with AI"), self.tag)  # poi le etichette AI

    def _enqueue_rescore(self, src: Path, first: bool = False) -> None:
        def finished(result, stopped, error) -> None:
            self.refresh_table()
            if error:
                QMessageBox.critical(self, _("Analyze images"),
                                     _("Error during the analysis:\n{0}").format(error))
                return
            done, failed = result
            self.status.setText(
                (_("Stopped: quality recalculated for {0} photos; the rest is done next time.")
                 if stopped else _("Quality recalculated: {0} photos. Errors: {1}."))
                .format(done, failed))

        start = lambda: self._start_job(  # noqa: E731
            _("Recalculating quality…"), _("Quality"),
            lambda catalog, tick: core.rescore_quality(catalog, src, tick), finished)
        name = _("Recalculate quality")
        if self._job is None and first:
            start()
        elif name not in [queued for queued, _start in self._queue]:
            self._queue.append((name, start))
            self._show_queue()

    def _launch_analysis(self, src: Path, only_missing: bool, todo: int) -> None:
        def finished(result, stopped, error) -> None:
            self.refresh_table()
            if error:
                QMessageBox.critical(self, _("Analyze images"),
                                     _("Error during the analysis:\n{0}").format(error))
                return
            done, failed = result
            message = _("Photos analyzed: {0}. Errors: {1}.").format(done, failed)
            if stopped:
                message = (_("Stopped: {0} of {1} photos saved. “Skip analyzed ones” resumes "
                               "with the rest.").format(done, todo))
            self.status.setText(message)

        self._start_job(_("Loading model…"), _("Analysis"),
                        lambda catalog, tick: core.analyze_images(catalog, src, only_missing, tick),
                        finished)

    def _run_analysis(self, src: Path, only_missing: bool, todo: int) -> bool:
        """True se l'analisi è arrivata in fondo."""
        progress, tick = self._progress(_("Loading model…"), todo, _("Analysis"))
        try:
            done, failed = core.analyze_images(self.catalog, src, only_missing, tick)
        except Exception as exc:
            self._finish(progress)
            self.refresh_table()
            QMessageBox.critical(self, _("Analyze images"), _("Error during the analysis:\n{0}").format(exc))
            return False
        stopped = self._finish(progress)
        self.refresh_table()
        message = _("Photos analyzed: {0}. Errors: {1}.").format(done, failed)
        if stopped:
            message = (_("Stopped: {0} of {1} photos saved. “Skip analyzed ones” resumes "
                           "with the rest.").format(done, todo))
        self.status.setText(message)
        return not stopped

    def _offer_analysis(self, src: Path, title: str, without: str) -> str:
        """Se mancano analisi chiede cosa fare: "ok" (procedi) oppure "stop"."""
        missing, total = core.missing_visual(self.catalog, src)
        if not missing:
            return "ok"
        box = QMessageBox(self)
        box.setWindowTitle(title)
        box.setText(_("{0} of {1} photos are not analyzed yet.").format(missing, total))
        box.setInformativeText(_("It takes about {0} minutes.").format(max(1, round(missing * 0.25 / 60))))
        run_btn = None
        if self._job is None:  # un secondo lavoro insieme non parte
            run_btn = box.addButton(_("Analyze now"), QMessageBox.ButtonRole.AcceptRole)
        skip_btn = box.addButton(without, QMessageBox.ButtonRole.ActionRole)
        box.addButton(_("Cancel"), QMessageBox.ButtonRole.RejectRole)
        box.exec()
        if run_btn is not None and box.clickedButton() == run_btn:
            return "ok" if self._run_analysis(src, True, missing) else "stop"
        return "ok" if box.clickedButton() == skip_btn else "stop"

    def find_duplicates(self) -> None:
        if self._enqueue(_("Find duplicates"), self.find_duplicates):
            return
        src = self._src()
        if not src or not self.catalog:
            return
        if not self.catalog.rows(src):
            self.status.setText(_("Import some photos first (step 2)."))
            return
        missing, total = core.missing_visual(self.catalog, src)
        if missing and not self._queued:
            run = _("Analyze now")
            picked = self._ask(
                _("Find duplicates"),
                _("{0} of {1} photos are not analyzed yet.").format(missing, total),
                _("It takes about {0} minutes.").format(max(1, round(missing * 0.25 / 60))),
                [run, _("Use only the ready ones")])
            if picked is None:
                return
            if picked == run:
                self._launch_analysis(src, True, missing)
                self._enqueue(_("Find duplicates"), self.find_duplicates)
                return
        similar = self.similar_spin.value() / 100

        def finished(result, stopped, error) -> None:
            if error:
                self.refresh_table()
                QMessageBox.critical(self, _("Find duplicates"), str(error))
                return
            groups, extra, unreadable, _restored = result
            self._clear_search()
            self.refresh_table()
            self.dup_check.setChecked(groups > 0)
            if groups:
                self._sort_by(DUP_COL)
            message = (_("Duplicate groups: {0}, extra copies besides the one to keep: {1}. No "
                           "file was touched.").format(groups, extra) if groups
                       else _("No duplicate found."))
            if unreadable:
                message += _(" Unreadable files: {0}.").format(unreadable)
            if stopped:
                message = (_("Reading stopped, partial result: identical files not read yet are "
                               "missing. {0}").format(message))
            self.status.setText(message)

        self._start_job(_("Comparing photos…"), _("Reading"),
                        lambda catalog, tick: core.find_duplicates(catalog, src, tick, similar),
                        finished)

    # ---------- esclusioni dalla copia ----------
    def _ask(self, title: str, text: str, info: str, choices: list[str]) -> str | None:
        """Domanda con un pulsante per scelta; il predefinito è Annulla."""
        box = QMessageBox(self)
        box.setWindowTitle(title)
        box.setText(text)
        box.setInformativeText(info)
        buttons = {box.addButton(c, QMessageBox.ButtonRole.ActionRole): c for c in choices}
        cancel = box.addButton(_("Cancel"), QMessageBox.ButtonRole.RejectRole)
        box.setDefaultButton(cancel)
        box.setEscapeButton(cancel)
        box.exec()
        return buttons.get(box.clickedButton())

    def selected_ids(self) -> list[int]:
        return [self.photos.photo_id(r) for r in self._selected_rows()]

    def run_search(self) -> None:
        text = self.search_edit.text().strip()
        if not text:
            self.reset_filters()
            return
        src = self._src()
        if not src or not self.catalog:
            return
        cities = sorted({r["city"] for r in self.catalog.rows(src) if r["city"]})
        names = [p["name"] for p in self.catalog.people() if p["name"]]
        # L'analisi serve solo se si cerca per contenuto, non per anno, luogo e simili.
        if search.parse(text, cities, names=names).text:
            if self._offer_translator():
                return  # la ricerca riparte da sola a traduttore scaricato
            if self._offer_analysis(src, _("Search"), _("Search only the ready ones")) != "ok":
                return
        QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
        try:
            ids, description, skipped = core.search_photos(
                self.catalog, src, text, bad_quality=self.bad_spin.value())
        except Exception as exc:
            QApplication.restoreOverrideCursor()
            QMessageBox.critical(self, _("Search"), str(exc))
            return
        QApplication.restoreOverrideCursor()
        if not description:
            self.status.setText(_("Type what to look for: a subject, a year, a place…"))
            return
        self.search_rank = {row_id: n for n, row_id in enumerate(ids, 1)}
        self.search_limited = bool(search.parse(text, cities, names=names).text)
        # Una ricerca nuova parte da tutta la sorgente: via i filtri rimasti accesi.
        for check in (self.review_check, self.dup_check, self.bad_check, self.whatsapp_check,
                      self.small_check):
            check.setChecked(False)
        self.table.setColumnHidden(RANK_COL, False)
        self.refresh_table()
        self._sort_by(RANK_COL)
        self.apply_filter()
        visible = self.table.rowCount()
        if visible:
            self.table.selectRow(0)
            self.table.scrollToTop()
        message = _("{0} photos  ·  {1}").format(visible, description)
        if skipped:
            message += _("  ·  {0} not analyzed, left out").format(skipped)
        self.status.setText(message)

    def _offer_translator(self) -> bool:
        """In italiano propone, una volta, il traduttore offline per la ricerca.
        True se lo sta scaricando (la ricerca riparte quando ha finito)."""
        from photolibre import translate

        if (i18n.language() != "it" or translate.available() or self._job is not None
                or getattr(self, "_translator_asked", False)
                or prefs.get("search")["translator"] == "no"):
            return False
        self._translator_asked = True
        download, never = _("Download"), _("Don't ask again")
        picked = self._ask(
            _("Search"), _("Understand searches in Italian better?"),
            _("PhotoLibre can download a translator that runs only on this computer (about "
              "{0} MB): the whole sentence you type is translated before comparing it with "
              "the photos. Without it a small dictionary of common words is used.").format(
                translate.MEGABYTES),
            [download, _("Not now"), never])
        if picked == never:
            prefs.update("search", {"translator": "no"})
        if picked != download:
            return False
        self.download_translator(then_search=True)
        return True

    def download_translator(self, then_search: bool = False) -> None:
        from photolibre import translate

        def finished(_result, stopped, error) -> None:
            if error or not translate.available():
                QMessageBox.warning(self, _("Search"), _("Translator not downloaded: {0}").format(
                    error or _("stopped")))
                return
            self.status.setText(_("Translator ready: searches in Italian are translated in full."))
            if then_search:
                self.run_search()

        if not self.catalog:
            self.status.setText(_("Open a library first, then download the translator."))
            return
        start = lambda: self._start_job(  # noqa: E731
            _("Downloading the translator…"), _("Downloading"),
            lambda _catalog, _tick: translate.download(), finished)
        if not self._enqueue(_("Download the translator"), start):
            start()

    def _clear_search(self) -> None:
        if self.search_rank is None:
            return
        self.search_rank = None
        self.table.setColumnHidden(RANK_COL, True)
        if self.table.horizontalHeader().sortIndicatorSection() == RANK_COL:
            self.table.horizontalHeader().setSortIndicator(DATE_COL, Qt.SortOrder.AscendingOrder)

    def reset_filters(self) -> None:
        self.search_edit.clear()
        self._clear_search()
        self.range_check.setChecked(False)
        for box in (self.year_box, self.month_box, self.country_box, self.city_box,
                    self.event_box, self.person_box, self.rating_box):
            box.setCurrentIndex(0)
        for check in (self.review_check, self.dup_check, self.bad_check, self.whatsapp_check,
                      self.small_check,
                      self.hide_dup_check, self.hide_discarded_check):
            check.setChecked(False)
        self._discarded_person = None
        if self.people_panel is not None:
            self.people_panel.clear_choice()
        self._sort_by(DATE_COL)
        self.refresh_table()

    def show_preview(self) -> None:
        """Aggiorna anteprima, mosaico e foto singola. Più richieste di fila (selezione e
        riga corrente cambiano insieme) diventano un solo aggiornamento."""
        if self._syncing:
            return
        self._preview_timer.start(0)

    def _show_preview_now(self) -> None:
        """Miniatura della riga corrente, come risulterà con la rotazione indicata.

        Usa Pillow, così funziona anche con HEIC; la lettura avviene in secondo piano.
        """
        if self._syncing:
            return
        if self.view_mode == "mosaic" and self.content.currentWidget() is self.mosaic:
            self._select_in_mosaic()
        elif self.view_mode == "single" and self.content.currentWidget() is self.single:
            self._show_single()
        selected = self._selected_rows() if self.table.selectionModel() else []
        self._caption("")
        self.rating_bar.setEnabled(bool(selected))
        self.remove_selected_btn.setEnabled(bool(selected))
        self.info_btn.setEnabled(bool(selected))
        if selected:
            current = self.table.currentRow()
            shown = current if current in selected else selected[0]
            self.rating_bar.set_current(self.photos.record(shown)["rating"])
        else:
            self.rating_bar.set_current(None)
        if not selected:
            self.preview.setPixmap(QPixmap())
            self.preview.setText(_("Select a photo\nto preview it"))
            return
        r = self.table.currentRow() if self.table.currentRow() in selected else selected[0]
        degrees, pending = self.photos.rotation(r)
        if pending:
            self._caption(
                _("Preview with the suggested rotation ({0}° clockwise). If it is "
                    "upright, confirm.").format(degrees))
        elif degrees:
            self._caption(_("Rotated {0}° clockwise (confirmed).").format(degrees))
        if not self.preview_box.isVisible():
            self._preview_request = None
            return
        ratio = self.preview.devicePixelRatioF()
        width = round((sidebar.PANEL_WIDTH - 28) * ratio)
        height = round((PREVIEW_HEIGHT - 8) * ratio)
        request = self._row_request(r, width, height)
        self._preview_request = request
        self._preview_faces = self._row_faces(r)
        image = self.preview_loader.request(request, priority=2)
        if image is not None:
            self._put_preview(image)
        self._prefetch(r, width, height)

    def _caption(self, text: str) -> None:
        self.preview_caption.setText(text)
        self.preview_caption.setVisible(bool(text))

    def closeEvent(self, event) -> None:  # noqa: N802
        if self._job is not None:
            # Il lavoro in secondo piano si ferma e salva; poi la finestra si chiude da sola.
            self._close_requested = True
            self._stop_job()
            event.ignore()
            return
        if self._operation is not None:
            # Chiudere il catalogo ora farebbe perdere il lavoro: prima si interrompe
            # e si salva, poi la finestra si chiude da sola.
            self._close_requested = True
            self._operation.cancel()
            event.ignore()
            return
        self._close_viewer()
        self._save_ui()
        self._live_timer.stop()
        self._count_timer.stop()  # il catalogo si chiude: niente conteggi in sospeso
        self._file_checks += 1  # e nessun controllo dei file ancora da avviare
        for check in list(self._checks):  # i controlli dei file si fermano subito
            check.stopped = True
            check.wait()
        for loader in (self.preview_loader, self.mosaic.loader):
            loader.drop_pending()
            loader.wait()
        if prefs.get("cache").get("clear_on_exit"):  # scelto in Preferenze → Spazio su disco
            thumbs.disk.clear()
        if self.catalog:
            self.catalog.close()
        super().closeEvent(event)


def run() -> int:
    app = QApplication(sys.argv)
    i18n.install_qt_translations(app)  # i pulsanti standard: Sì, No, Annulla…
    look = prefs.get("appearance")
    themes.apply(app, look["style"], look["theme"])
    window = MainWindow()
    window.show()
    # Ctrl+C nel terminale, o la richiesta di terminare, chiudono salvando.
    for name in ("SIGINT", "SIGTERM", "SIGHUP"):
        if hasattr(signal, name):
            signal.signal(getattr(signal, name), lambda *_unused: window.close())
    heartbeat = QTimer()  # senza eventi Python non vedrebbe il segnale
    heartbeat.timeout.connect(lambda: None)
    heartbeat.start(200)
    return app.exec()
