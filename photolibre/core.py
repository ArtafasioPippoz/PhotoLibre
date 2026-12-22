"""Logica di PhotoLibre: lettura EXIF/GPS, piano di rinomina, copia e catalogo SQLite."""
from __future__ import annotations

import datetime as dt
import json
import os
from collections import deque
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
import re
import sqlite3
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, NamedTuple

from PIL import Image
import pillow_heif

from photolibre import adjust, convert, priority
from photolibre.i18n import _
from photolibre.logger import applogger

pillow_heif.register_heif_opener()

IMAGE_EXTS = {".jpg", ".jpeg", ".png", ".heic", ".heif", ".tif", ".tiff", ".webp"}
EXIF_IFD = 0x8769
GPS_IFD = 0x8825
DATE_TAGS = (36867, 36868, 306)  # DateTimeOriginal, DateTimeDigitized, DateTime
MAKE_TAG, MODEL_TAG = 271, 272

# Voto dato dall'utente a una foto (colonna rating; NULL = senza voto).
RATE_GOOD = "bella"
RATE_REVIEW = "rivedi"
RATE_DISCARD = "scarta"
RATINGS = (RATE_GOOD, RATE_REVIEW, RATE_DISCARD)

# Motivi di esclusione dalla copia.
EXCLUDE_DUPLICATE = "doppione"
EXCLUDE_MANUAL = "a mano"

LAYOUTS = {
    "anno": _("Year  (2024/)"),
    "anno_mese": _("Year / Month  (2024/2024-07/)"),
}

SCHEMA = """
CREATE TABLE IF NOT EXISTS photos (
    id            INTEGER PRIMARY KEY,
    src_path      TEXT UNIQUE NOT NULL,
    src_dir       TEXT NOT NULL,
    file_name     TEXT NOT NULL,
    size_bytes    INTEGER,
    width         INTEGER,
    height        INTEGER,
    date_taken    TEXT,
    date_source   TEXT,
    year          INTEGER,
    month         INTEGER,
    latitude      REAL,
    longitude     REAL,
    city          TEXT,
    country_code  TEXT,
    camera_make   TEXT,
    camera_model  TEXT,
    exif_json     TEXT,
    dest_folder   TEXT,
    new_name      TEXT,
    dest_path     TEXT,
    status        TEXT,
    processed_at  TEXT
);
-- Dati pesanti dell'analisi visiva, separati per non rallentare la tabella principale.
CREATE TABLE IF NOT EXISTS visual (
    photo_id   INTEGER PRIMARY KEY,
    size_bytes INTEGER,  -- dimensione e rotazione al momento dell'analisi:
    rotation   INTEGER,  -- se cambiano, la foto va rianalizzata
    phash      TEXT,
    dhash      TEXT,
    embedding  BLOB,     -- CLIP ViT-L/14, float16
    sha256     TEXT,
    sha_size   INTEGER
);
-- Volti (dati biometrici): riquadro sulla foto dritta e vettore per il confronto.
CREATE TABLE IF NOT EXISTS faces (
    id        INTEGER PRIMARY KEY,
    photo_id  INTEGER NOT NULL,
    x REAL, y REAL, w REAL, h REAL,     -- frazioni della foto
    score     REAL,
    side      REAL,                     -- lato minore in pixel
    vector    BLOB,                     -- 128 float32
    person_id INTEGER,
    confirmed INTEGER NOT NULL DEFAULT 0,  -- assegnato dall'utente
    ignored   INTEGER NOT NULL DEFAULT 0,  -- non è un volto, o non interessa
    rejected  TEXT,                     -- persone che "non è", es. "3,7"
    thumb     BLOB                      -- ritaglio JPEG del volto
);
CREATE INDEX IF NOT EXISTS faces_photo ON faces (photo_id);
CREATE INDEX IF NOT EXISTS faces_person ON faces (person_id);
CREATE TABLE IF NOT EXISTS people (
    id        INTEGER PRIMARY KEY,
    name      TEXT,                      -- NULL = gruppo ancora senza nome
    discarded INTEGER NOT NULL DEFAULT 0 -- sconosciuta o che non interessa: nascosta
);
-- Foto tolte dal repository: quanto serve per rimetterle (vedi repository.py).
CREATE TABLE IF NOT EXISTS removed (
    id          INTEGER PRIMARY KEY,
    batch       TEXT NOT NULL,       -- le foto tolte insieme
    removed_at  TEXT NOT NULL,
    reason      TEXT,
    rel_path    TEXT NOT NULL,       -- dove stava, dentro il repository
    trash_path  TEXT,                -- NULL = file cancellato, si ricopia dall'origine
    origin_dir  TEXT,                -- cartella di provenienza
    origin_file TEXT,
    sha256      TEXT,
    data        TEXT NOT NULL        -- JSON: foto, dati visivi e volti
);
-- Foto scartate dall'utente (tolte con la pulizia): chi prova a reimportarle viene
-- avvisato. Resta anche quando il cestino si svuota; se ne va solo con «Annulla».
CREATE TABLE IF NOT EXISTS discarded (
    id           INTEGER PRIMARY KEY,
    removed_id   INTEGER,           -- la riga di `removed` che la rimette (Annulla)
    batch        TEXT,
    discarded_at TEXT NOT NULL,
    reason       TEXT,
    file_name    TEXT NOT NULL,     -- nome che aveva nella libreria
    rel_path     TEXT,              -- dove stava, dentro la libreria
    origin_dir   TEXT,              -- cartella di provenienza
    origin_file  TEXT,              -- nome originale
    size_bytes   INTEGER,
    sha256       TEXT,
    width        INTEGER,
    height       INTEGER,
    date_taken   TEXT,
    date_source  TEXT,
    camera_make  TEXT,
    camera_model TEXT,
    exif_id      TEXT               -- ImageUniqueID, o frazioni di secondo dello scatto
);
CREATE INDEX IF NOT EXISTS discarded_sha ON discarded (sha256);
CREATE INDEX IF NOT EXISTS discarded_removed ON discarded (removed_id);
CREATE TABLE IF NOT EXISTS meta (key TEXT PRIMARY KEY, value TEXT);
"""


@dataclass
class Photo:
    src_path: Path
    file_name: str
    size_bytes: int
    width: int | None = None
    height: int | None = None
    date_taken: dt.datetime | None = None
    date_source: str | None = None
    latitude: float | None = None
    longitude: float | None = None
    city: str | None = None
    country_code: str | None = None
    camera_make: str | None = None
    camera_model: str | None = None
    exif: dict[str, str] = field(default_factory=dict)


# ----------------------------------------------------------------------
# EXIF / GPS
# ----------------------------------------------------------------------

def _jsonable(value) -> str:
    if isinstance(value, bytes):
        return _("<{0} bytes>").format(len(value))
    text = str(value)
    return text if len(text) <= 300 else text[:300] + "..."


def _dms_to_degrees(dms, ref: str) -> float:
    d, m, s = (float(x) for x in dms)
    degrees = d + m / 60 + s / 3600
    return -degrees if ref in ("S", "W") else degrees


def _parse_exif_date(text: str) -> dt.datetime | None:
    try:
        return dt.datetime.strptime(text.strip().rstrip("\x00"), "%Y:%m:%d %H:%M:%S")
    except ValueError:
        return None


def read_photo(path: Path) -> Photo:
    """Legge metadati e data. Se mancano i tag EXIF usa la data di modifica del file."""
    stat = path.stat()
    photo = Photo(src_path=path, file_name=path.name, size_bytes=stat.st_size)
    with Image.open(path) as im:
        photo.width, photo.height = im.size
        exif = im.getexif()
        merged = {**dict(exif), **exif.get_ifd(EXIF_IFD)}
        gps = exif.get_ifd(GPS_IFD)

    photo.exif = {str(ExifTagsName(k)): _jsonable(v) for k, v in merged.items()}
    photo.camera_make = _jsonable(merged[MAKE_TAG]).strip() if MAKE_TAG in merged else None
    photo.camera_model = _jsonable(merged[MODEL_TAG]).strip() if MODEL_TAG in merged else None

    for tag in DATE_TAGS:
        if tag in merged:
            parsed = _parse_exif_date(str(merged[tag]))
            if parsed:
                photo.date_taken = parsed
                photo.date_source = "EXIF"
                break
    if photo.date_taken is None:
        # Niente EXIF: data di creazione del file (macOS/BSD), altrimenti di modifica.
        created = getattr(stat, "st_birthtime", None)
        if created:
            photo.date_taken = dt.datetime.fromtimestamp(created)
            photo.date_source = "creazione file"
        else:
            photo.date_taken = dt.datetime.fromtimestamp(stat.st_mtime)
            photo.date_source = "modifica file"

    if 2 in gps and 4 in gps:
        try:
            photo.latitude = _dms_to_degrees(gps[2], str(gps.get(1, "N")))
            photo.longitude = _dms_to_degrees(gps[4], str(gps.get(3, "E")))
        except (TypeError, ValueError, ZeroDivisionError):
            photo.latitude = photo.longitude = None
    return photo


def ExifTagsName(tag: int) -> str:
    from PIL import ExifTags
    return ExifTags.TAGS.get(tag, f"tag_{tag}")


def geocode(photos: list[Photo]) -> None:
    """Riempie city e country_code per le foto con GPS, offline (reverse_geocoder)."""
    located = [p for p in photos if p.latitude is not None and p.longitude is not None]
    if not located:
        return
    import reverse_geocoder as rg  # porta con sé scipy: solo quando serve

    results = rg.search([(p.latitude, p.longitude) for p in located], mode=1)
    for photo, res in zip(located, results):
        photo.city = res.get("name") or None
        photo.country_code = res.get("cc") or None


# ----------------------------------------------------------------------
# Piano di destinazione
# ----------------------------------------------------------------------

def looks_like_screenshot(row) -> bool:
    """Una schermata del telefono: senza fotocamera nei dati EXIF, e PNG o lunga e
    stretta come uno schermo (1080×2400). Non è una foto dell'evento."""
    keys = row.keys() if hasattr(row, "keys") else row
    if "camera_model" not in keys or row["camera_model"]:
        return False
    if str(row["file_name"] if "file_name" in keys else "").lower().endswith(".png"):
        return True
    width = row["width"] if "width" in keys else None
    height = row["height"] if "height" in keys else None
    return bool(width and height and max(width, height) / min(width, height) >= 1.9)


def _safe(text: str) -> str:
    return re.sub(r"[^\w\-]+", "_", text, flags=re.UNICODE).strip("_")


UNDATED_FOLDER = _("Old_photos")

TOKENS = {
    _("date"): _("Date (2024-07-15)"),
    _("time"): _("Time (183005)"),
    _("year"): _("Year (2024)"),
    _("month"): _("Month (07)"),
    _("day"): _("Day (15)"),
    _("place"): _("Place (Rome)"),
    "n": _("Counter (001)"),
    _("name"): _("Original name"),
}
DEFAULT_TEMPLATE = "{" + _("date") + "}-{" + _("place") + "}-{n}"
# I campi valgono in inglese e in italiano: un modello salvato funziona in ogni lingua.
TOKEN_NAMES = (("date", "data"), ("time", "ora"), ("year", "anno"), ("month", "mese"),
               ("day", "giorno"), ("place", "luogo"), ("name", "nome"))


def render_name(template: str, date: dt.datetime, city: str | None, counter: int,
                total: int, stem: str) -> str:
    """Sostituisce i token. Se manca il luogo, rimuove il separatore vuoto."""
    width = max(3, len(str(total)))
    values = {
        "data": date.strftime("%Y-%m-%d"),
        "ora": date.strftime("%H%M%S"),
        "anno": f"{date.year}",
        "mese": f"{date.month:02d}",
        "giorno": f"{date.day:02d}",
        "luogo": _safe(city) if city else "",
        "n": f"{counter:0{width}d}",
        "nome": _safe(stem),
    }
    values.update({english: values[italian] for english, italian in TOKEN_NAMES})
    text = template
    for key, value in values.items():
        text = text.replace("{" + key + "}", value)
    # Token vuoti (es. luogo assente): elimina i separatori doppi o finali.
    text = re.sub(r"[-_]{2,}", "-", text)
    return text.strip("-_ ") or _("photo")


def event_folder(folder: str, old: str, new: str, year: int | None = None) -> str:
    """La cartella di una foto che passa dall'evento `old` a `new` (vuoto: nessuno).
    L'evento sta sempre dentro l'anno: 2025 -> 2025/Concerto; con i mesi si aggiunge alla
    cartella del mese: 2025/2025-05 -> 2025/2025-05-Concerto. Una foto fuori dalle
    cartelle degli anni (senza data, nella radice) va nell'anno `year`, se si sa;
    altrimenti l'evento sta dentro la sua cartella (Old_photos/Gita), mai accanto agli
    anni. Le cartelle fatte prima accanto all'anno (2025-Concerto) si riconoscono ancora."""
    old, new = _safe(old), _safe(new)
    if old:
        for suffix in (f"/{old}", f"-{old}"):
            # senza badare alle maiuscole: un evento rinominato «Mare» -> «MARE» tiene
            # la sua cartella
            if folder.lower().endswith(suffix.lower()) and len(folder) > len(suffix):
                folder = folder[:-len(suffix)]
                break
    if not new:
        return folder
    if re.fullmatch(r"\d{4}", folder):
        return f"{folder}/{new}"
    if re.match(r"\d{4}/", folder):
        return f"{folder}-{new}"  # la cartella del mese, già dentro l'anno
    if year:
        return f"{year:04d}/{new}"
    return f"{folder or UNDATED_FOLDER}/{new}"


def event_year(date_taken: str | None, date_source: str | None, event: str) -> int | None:
    """L'anno in cui mettere la cartella dell'evento di una foto fuori dalle cartelle
    degli anni: quello della data di scatto, se vera, altrimenti quello nel nome."""
    if date_taken and date_source == "EXIF" and re.match(r"\d{4}", date_taken):
        return int(date_taken[:4])
    match = re.search(r"\b(1[89]\d\d|20\d\d)\b", event or "")
    return int(match.group(1)) if match else None


def plan_destination(date: dt.datetime, ext: str, city: str | None, layout: str,
                     template: str, counter: int, total: int, stem: str,
                     undated: bool, undated_mode: str) -> tuple[str, str]:
    """Ritorna (cartella relativa, nuovo nome file)."""
    if undated and undated_mode == "vecchie":
        folder = UNDATED_FOLDER
    elif layout == "anno_mese":
        folder = f"{date.year}/{date.year}-{date.month:02d}"
    else:
        folder = f"{date.year}"
    name = render_name(template, date, city, counter, total, stem)
    return folder, name + ext.lower()


def unique_path(path: Path) -> Path:
    """Evita di sovrascrivere: aggiunge _2, _3... se il nome esiste già."""
    if not path.exists():
        return path
    n = 2
    while True:
        candidate = path.with_name(f"{path.stem}_{n}{path.suffix}")
        if not candidate.exists():
            return candidate
        n += 1


# Le sole cartelle di una libreria Foto che contengono le foto vere ("Masters" nelle
# librerie vecchie). Il resto sono miniature, anteprime e file di servizio.
LIBRARY_ORIGINALS = ("originals", "Masters")


#: La cartella delle copertine degli eventi, nella libreria (repository.cover_folder):
#: le sue immagini non sono foto da importare.
COVER_FOLDERS = ("Copertine eventi", "Event covers")
COVER_FOLDERS_SET = set(COVER_FOLDERS)


def is_library_derivative(path: str | Path) -> bool:
    """True per un file dentro una .photoslibrary che non è un originale."""
    # Anche con le barre di Windows (una libreria copiata su un disco esterno).
    _unused, inside, rest = str(path).replace("\\", "/").partition(".photoslibrary/")
    return bool(inside) and rest.split("/", 1)[0] not in LIBRARY_ORIGINALS


# ----------------------------------------------------------------------
# Catalogo SQLite
# ----------------------------------------------------------------------

# Versione del calcolo della qualità (visual.quality): i punteggi salvati con una
# versione precedente si possono ricalcolare senza rifare impronte ed embedding.
QUALITY_VERSION = 2


# Lato minimo dei volti da mostrare, in percentuale del lato corto della foto: i volti
# più piccoli restano nel catalogo ma non si vedono (vista shown_faces). Si cambia con
# set_face_min_percent; vale per tutti i collegamenti, anche dei lavori in secondo piano.
FACE_MIN_PERCENT = 0.0


def set_face_min_percent(percent: float) -> None:
    global FACE_MIN_PERCENT
    FACE_MIN_PERCENT = float(percent)


class Catalog:
    def __init__(self, db_path: Path):
        self.db_path = Path(db_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        # Un lavoro in secondo piano scrive con un altro collegamento: se il catalogo è
        # occupato si aspetta invece di fallire subito.
        self.conn = sqlite3.connect(self.db_path, timeout=30)
        self.conn.row_factory = sqlite3.Row
        # WAL: chi legge non aspetta chi scrive (la finestra resta pronta, e i voti si
        # salvano, mentre un'importazione o un'analisi scrivono). Con NORMAL un commit
        # non aspetta il disco ogni volta: un arresto improvviso perde al massimo gli
        # ultimi, mai il catalogo. Su dischi che non reggono WAL resta il giornale classico.
        try:
            self.conn.execute("PRAGMA journal_mode=WAL")
        except sqlite3.DatabaseError:
            pass
        self.conn.execute("PRAGMA synchronous=NORMAL")
        self.conn.execute("PRAGMA cache_size=-16000")  # 16 MB di pagine in memoria
        self.conn.execute("PRAGMA temp_store=MEMORY")
        self.conn.executescript(SCHEMA)
        # Colonne aggiunte dopo: le aggiunge anche a catalogo già esistente.
        for column, kind in (("scene", "TEXT"), ("scene_group", "TEXT"), ("persons", "INTEGER"),
                             ("scene_top", "TEXT"),
                             # gradi orari: proposti dal rilevatore e confermati dall'utente
                             ("rot_suggested", "INTEGER"), ("rot_confidence", "REAL"),
                             ("rotation", "INTEGER"),
                             # qualità tecnica 0-100 (difetti in quality_note) e misure
                             ("quality", "INTEGER"), ("quality_note", "TEXT"),
                             ("quality_v", "INTEGER"),  # QUALITY_VERSION del punteggio
                             ("sharpness", "REAL"), ("brightness", "REAL"), ("contrast", "REAL"),
                             # doppioni: numero del gruppo, tipo, 1 = la migliore del gruppo
                             ("dup_group", "INTEGER"), ("dup_kind", "TEXT"),
                             ("dup_keep", "INTEGER"),
                             # perché non va copiata (EXCLUDE_*); NULL = si copia
                             ("excluded", "TEXT"),
                             # regolazioni (JSON di adjust), applicate alle copie
                             ("edits", "TEXT"),
                             # voto dell'utente (RATINGS)
                             ("rating", "TEXT"),
                             # volti trovati; faces_state = "dimensione:rotazione" analizzate
                             ("face_count", "INTEGER"), ("faces_state", "TEXT"),
                             # importazione: da dove viene il file e il suo contenuto
                             ("origin_dir", "TEXT"), ("origin_file", "TEXT"),
                             ("sha256", "TEXT"),
                             # evento scelto dall'utente, foto per foto
                             ("event", "TEXT")):
            try:
                self.conn.execute(f"ALTER TABLE photos ADD COLUMN {column} {kind}")
            except sqlite3.OperationalError:
                pass  # già presente
        for column in ("discarded INTEGER NOT NULL DEFAULT 0",
                       # compleanno: "1966-12-06", o "--12-06" senza l'anno
                       "birthday TEXT"):
            try:
                self.conn.execute(f"ALTER TABLE people ADD COLUMN {column}")
            except sqlite3.OperationalError:
                pass
        self.conn.commit()
        # I volti grandi almeno quanto la soglia: quelli che si mostrano, si contano e si
        # raggruppano. Una foto senza misure mostra tutti i suoi volti.
        self.conn.create_function("face_min_percent", 0, lambda: FACE_MIN_PERCENT)
        self.conn.execute(
            """CREATE TEMP VIEW IF NOT EXISTS shown_faces AS
               SELECT f.* FROM main.faces f LEFT JOIN main.photos ph ON ph.id = f.photo_id
               WHERE COALESCE(MIN(ph.width, ph.height), 0) <= 0
                  OR f.side * 100 >= face_min_percent() * MIN(ph.width, ph.height)""")

    def refresh_face_counts(self) -> None:
        """Rifà la colonna Volti dopo un cambio della soglia: conta i volti visibili."""
        with self.conn:
            self.conn.execute(
                """UPDATE photos SET face_count = (
                       SELECT COUNT(*) FROM shown_faces s WHERE s.photo_id = photos.id)
                   WHERE face_count IS NOT NULL""")

    def close(self) -> None:
        self.conn.close()

    def save_photo(self, photo: Photo, src_dir: Path) -> None:
        d = photo.date_taken
        self.conn.execute(
            """INSERT INTO photos (src_path, src_dir, file_name, size_bytes, width, height,
                   date_taken, date_source, year, month, latitude, longitude, city,
                   country_code, camera_make, camera_model, exif_json, status)
               VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)
               ON CONFLICT(src_path) DO UPDATE SET
                   size_bytes=excluded.size_bytes, width=excluded.width, height=excluded.height,
                   date_taken=excluded.date_taken, date_source=excluded.date_source,
                   year=excluded.year, month=excluded.month, latitude=excluded.latitude,
                   longitude=excluded.longitude, city=excluded.city,
                   country_code=excluded.country_code, camera_make=excluded.camera_make,
                   camera_model=excluded.camera_model, exif_json=excluded.exif_json,
                   status=CASE WHEN photos.status='copiata' THEN photos.status ELSE 'analizzata' END""",
            (str(photo.src_path), str(src_dir), photo.file_name, photo.size_bytes,
             photo.width, photo.height, d.isoformat(sep=" "), photo.date_source,
             d.year, d.month, photo.latitude, photo.longitude, photo.city,
             photo.country_code, photo.camera_make, photo.camera_model,
             json.dumps(photo.exif, ensure_ascii=False), "analizzata"),
        )

    # Colonne che la tabella della finestra non legge: l'EXIF completo (di gran lunga la
    # più pesante) e quelle che il programma non legge mai per nome.
    LIGHT_SKIP = ("exif_json", "src_dir", "new_name", "dest_path", "processed_at")

    def rows(self, src_dir: Path, after: int | None = None,
             light: bool = False) -> list[sqlite3.Row]:
        """Le foto sotto la cartella, anche se analizzate partendo da una cartella superiore.
        Con `after` solo quelle aggiunte dopo la riga con quel numero.

        `light`: senza le colonne di LIGHT_SKIP, per riempire la tabella (con decine di
        migliaia di foto leggere l'EXIF di tutte costava quasi metà del tempo). Righe così
        non vanno passate a chi salva la foto intera (rimozione, annullamento)."""
        prefix = str(src_dir).rstrip(os.sep) + os.sep  # "/" oppure "\\" su Windows
        upper = prefix[:-1] + chr(ord(os.sep) + 1)  # primo testo dopo tutti i "prefix..."
        columns = self._light_columns() if light else "*"
        found = self.conn.execute(
            f"SELECT {columns} FROM photos WHERE src_path >= ? AND src_path < ? AND id > ? "
            "ORDER BY date_taken, file_name",
            (prefix, upper, after or 0),
        ).fetchall()
        # Miniature catalogate in passato: restano nel database ma non si usano. Il
        # controllo completo serve solo ai percorsi dentro una libreria di Foto.
        return [r for r in found if ".photoslibrary" not in r["src_path"]
                or not is_library_derivative(r["src_path"])]

    def _light_columns(self) -> str:
        names = [row[1] for row in self.conn.execute("PRAGMA table_info(photos)")]
        return ", ".join(name for name in names if name not in self.LIGHT_SKIP)

    def clear_tags(self, row_ids: list[int]) -> None:
        """Cancella Scena, Ambiente e Persone; il resto del catalogo non cambia."""
        self.conn.executemany(
            "UPDATE photos SET scene=NULL, scene_group=NULL, persons=NULL, scene_top=NULL "
            "WHERE id=?",
            [(row_id,) for row_id in row_ids],
        )
        self.conn.commit()

    def set_tags(self, row_id: int, t: dict) -> None:
        self.conn.execute(
            "UPDATE photos SET scene=?, scene_group=?, persons=?, scene_top=? WHERE id=?",
            (t["scene"], t["scene_group"], t["persons"], t["scene_top"], row_id),
        )

    def set_suggestion(self, row_id: int, degrees: int, confidence: float) -> None:
        self.conn.execute("UPDATE photos SET rot_suggested=?, rot_confidence=? WHERE id=?",
                          (degrees, confidence, row_id))

    def set_rotation(self, row_id: int, degrees: int | None) -> None:
        """Rotazione decisa dall'utente (0 = lasciala così, None = nessuna decisione)."""
        old = self.row(row_id)
        if old is not None and old["edits"]:  # il ritaglio segue la foto che ruota
            edits = adjust.rotate_crop(adjust.loads(old["edits"]),
                                       (degrees or 0) - (old["rotation"] or 0))
            self.set_edits(row_id, edits)
        self.conn.execute("UPDATE photos SET rotation=? WHERE id=?", (degrees, row_id))

    def set_rating(self, row_ids: list[int], rating: str | None) -> None:
        if rating is not None and rating not in RATINGS:
            raise ValueError(_("unknown rating: {0}").format(rating))
        self.conn.executemany("UPDATE photos SET rating=? WHERE id=?",
                              [(rating, row_id) for row_id in row_ids])
        self.conn.commit()

    def set_date(self, row_ids: list[int], date_taken: str) -> None:
        """Una data scelta a mano («AAAA-MM-GG hh:mm:ss») per queste foto: nel catalogo,
        il file non si tocca. Resta segnata come «manuale», come le altre date non EXIF."""
        self.conn.executemany(
            "UPDATE photos SET date_taken=?, date_source='manuale', year=?, month=? WHERE id=?",
            [(date_taken, int(date_taken[:4]), int(date_taken[5:7]), row_id)
             for row_id in row_ids])
        self.conn.commit()

    def rows_by_id(self, row_ids) -> dict[int, sqlite3.Row]:
        """Le righe con quei numeri, lette a blocchi."""
        ids, found = list(row_ids), {}
        for start in range(0, len(ids), 500):
            part = ids[start:start + 500]
            marks = ",".join("?" * len(part))
            for row in self.conn.execute(f"SELECT * FROM photos WHERE id IN ({marks})", part):
                found[row["id"]] = row
        return found

    def row(self, row_id: int) -> sqlite3.Row | None:
        return self.conn.execute("SELECT * FROM photos WHERE id=?", (row_id,)).fetchone()

    def set_edits(self, row_id: int, edits: dict | None) -> None:
        """Salva le regolazioni di una foto (nessuna: la voce si svuota)."""
        self.conn.execute("UPDATE photos SET edits=? WHERE id=?",
                          (adjust.dumps(edits), row_id))

    def visual(self) -> dict[int, sqlite3.Row]:
        """Dati visivi per id (senza embedding: si leggono con embeddings()). Si leggono
        dall'indice VISUAL_LIGHT_INDEX, senza toccare le righe con le impronte."""
        return {r["photo_id"]: r for r in self.conn.execute(
            "SELECT photo_id, size_bytes, rotation, phash, dhash, sha256, sha_size, "
            "(embedding IS NOT NULL) AS analyzed FROM visual")}

    def embeddings(self, row_ids: list[int]) -> dict[int, bytes]:
        found: dict[int, bytes] = {}
        for start in range(0, len(row_ids), 500):
            chunk = row_ids[start:start + 500]
            marks = ",".join("?" * len(chunk))
            found.update(self.conn.execute(
                f"SELECT photo_id, embedding FROM visual "
                f"WHERE embedding IS NOT NULL AND photo_id IN ({marks})", chunk))
        return found

    def set_visual(self, row, quality: dict, phash: str, dhash: str, embedding: bytes) -> None:
        self.conn.execute(
            """INSERT INTO visual (photo_id, size_bytes, rotation, phash, dhash, embedding)
               VALUES (?,?,?,?,?,?)
               ON CONFLICT(photo_id) DO UPDATE SET size_bytes=excluded.size_bytes,
                   rotation=excluded.rotation, phash=excluded.phash, dhash=excluded.dhash,
                   embedding=excluded.embedding""",
            (row["id"], row["size_bytes"], row["rotation"] or 0, phash, dhash, embedding))
        self.set_quality(row["id"], quality)

    def set_quality(self, row_id: int, quality: dict) -> None:
        self.conn.execute(
            "UPDATE photos SET quality=?, quality_note=?, sharpness=?, brightness=?, contrast=?, "
            "quality_v=? WHERE id=?",
            (quality["quality"], quality["quality_note"], quality["sharpness"],
             quality["brightness"], quality["contrast"], quality.get("version"), row_id))

    def set_sha(self, row, digest: str) -> None:
        self.conn.execute(
            """INSERT INTO visual (photo_id, sha256, sha_size) VALUES (?,?,?)
               ON CONFLICT(photo_id) DO UPDATE SET sha256=excluded.sha256,
                   sha_size=excluded.sha_size""",
            (row["id"], digest, row["size_bytes"]))

    def set_duplicates(self, row_ids: list[int],
                       found: list[tuple[int, int, str, bool]]) -> int:
        """Sostituisce i gruppi di doppioni delle foto indicate. Ritorna quante foto
        escluse come doppioni tornano incluse perché ora non lo sono più."""
        with self.conn:
            return self._replace_duplicates(row_ids, found)

    def _replace_duplicates(self, row_ids: list[int],
                            found: list[tuple[int, int, str, bool]]) -> int:
        self.conn.executemany(
            "UPDATE photos SET dup_group=NULL, dup_kind=NULL, dup_keep=NULL WHERE id=?",
            [(row_id,) for row_id in row_ids])
        # Numeri dopo quelli di altre sorgenti, così guardandole insieme non si mescolano.
        offset = self.conn.execute("SELECT COALESCE(MAX(dup_group), 0) FROM photos").fetchone()[0]
        self.conn.executemany(
            "UPDATE photos SET dup_group=?, dup_kind=?, dup_keep=? WHERE id=?",
            [(offset + group, kind, int(keep), row_id) for row_id, group, kind, keep in found])
        # Un'esclusione per doppione vale finché la foto resta la copia di un'altra:
        # altrimenti si perderebbe una foto che non ha più un sostituto.
        restored = self.conn.executemany(
            "UPDATE photos SET excluded=NULL WHERE id=? AND excluded=? "
            "AND (dup_group IS NULL OR dup_keep=1)",
            [(row_id, EXCLUDE_DUPLICATE) for row_id in row_ids]).rowcount
        return max(restored, 0)

    def set_keeper(self, group: int, row_id: int) -> None:
        """Cambia la foto da tenere di un gruppo di doppioni.

        Il tipo di ogni altra copia si riferisce alla nuova: identica se ha gli stessi
        byte, simile se una delle due lo era, altrimenti stessa immagine.
        """
        members = self.conn.execute(
            "SELECT id, dup_kind, dup_keep, sha256 FROM photos WHERE dup_group=?",
            (group,)).fetchall()
        new = next((m for m in members if m["id"] == row_id), None)
        if new is None or new["dup_keep"]:
            return
        updates = []
        for m in members:
            if m["id"] == row_id:
                updates.append(("da tenere", 1, m["id"]))
                continue
            kind = m["dup_kind"] if not m["dup_keep"] else new["dup_kind"]
            if new["sha256"] and m["sha256"] == new["sha256"]:
                kind = "identica"
            elif "simile" in (kind, new["dup_kind"]):
                kind = "simile"
            else:
                kind = "stessa immagine"
            updates.append((kind, 0, m["id"]))
        with self.conn:
            self.conn.executemany("UPDATE photos SET dup_kind=?, dup_keep=? WHERE id=?", updates)

    # ---------- volti e persone ----------
    def set_faces(self, row, found: list, keep_named: bool = False) -> None:
        """Sostituisce i volti di una foto. Un volto ritrovato nello stesso punto
        conserva persona e correzioni. Con `keep_named` restano anche i volti di una
        persona con nome o confermati che la ricerca nuova non trova più (per esempio
        perché ora sono sotto la dimensione minima): ciò che l'utente ha deciso resta."""
        old = self.conn.execute(
            "SELECT f.*, p.name FROM faces f LEFT JOIN people p ON p.id=f.person_id "
            "WHERE f.photo_id=?", (row["id"],)).fetchall()
        same_rotation = (row["faces_state"] or "").endswith(f":{row['rotation'] or 0}")
        self.conn.execute("DELETE FROM faces WHERE photo_id=?", (row["id"],))
        used: set[int] = set()
        for face in found:
            x, y, w, h = face.box
            keep = None
            if same_rotation:
                keep = next((o for o in old if o["id"] not in used
                             and abs(o["x"] + o["w"] / 2 - x - w / 2) < w / 4
                             and abs(o["y"] + o["h"] / 2 - y - h / 2) < h / 4), None)
            if keep is not None:
                used.add(keep["id"])
            self.conn.execute(
                """INSERT INTO faces (photo_id, x, y, w, h, score, side, vector, thumb,
                       person_id, confirmed, ignored, rejected)
                   VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                (row["id"], x, y, w, h, face.score, face.size, face.vector.tobytes(),
                 face.thumb,
                 keep["person_id"] if keep else None, keep["confirmed"] if keep else 0,
                 keep["ignored"] if keep else 0, keep["rejected"] if keep else None))
        kept = [o for o in old if keep_named and same_rotation and o["id"] not in used
                and (o["confirmed"] or o["name"])]
        for o in kept:
            self.conn.execute(
                """INSERT INTO faces (photo_id, x, y, w, h, score, side, vector, thumb,
                       person_id, confirmed, ignored, rejected)
                   VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                (row["id"], o["x"], o["y"], o["w"], o["h"], o["score"], o["side"], o["vector"],
                 o["thumb"], o["person_id"], o["confirmed"], o["ignored"], o["rejected"]))
        self.conn.execute(
            "UPDATE photos SET face_count=(SELECT COUNT(*) FROM shown_faces WHERE photo_id=?), "
            "faces_state=? WHERE id=?",
            (row["id"], f"{row['size_bytes']}:{row['rotation'] or 0}", row["id"]))

    def faces_of(self, photo_id: int) -> list[sqlite3.Row]:
        return self.conn.execute(
            "SELECT f.*, p.name FROM shown_faces f LEFT JOIN people p ON p.id = f.person_id "
            "WHERE f.photo_id=? AND f.ignored=0 AND COALESCE(p.discarded, 0)=0 "
            "ORDER BY f.x", (photo_id,)).fetchall()

    def person_faces(self, person_id: int) -> list[sqlite3.Row]:
        return self.conn.execute(
            "SELECT f.*, p.src_path, p.rotation, p.date_taken FROM shown_faces f "
            "JOIN photos p ON p.id = f.photo_id "
            "WHERE f.person_id=? AND f.ignored=0 ORDER BY f.confirmed DESC, p.date_taken, f.id",
            (person_id,)).fetchall()

    def person_boxes(self, person_id: int | None) -> dict[int, tuple[int, list[tuple]]]:
        """Per ogni foto della persona (rotazione, [(x, y, w, h)]): i riquadri dei suoi
        volti, in frazioni della foto girata di quella rotazione. Solo le foto con i volti
        ancora validi (stesso file, stessa rotazione). Con None i volti di tutti."""
        found: dict[int, tuple[int, list[tuple]]] = {}
        for r in self.conn.execute(
                "SELECT f.photo_id, f.x, f.y, f.w, f.h, p.faces_state, p.size_bytes, "
                "p.rotation FROM shown_faces f JOIN photos p ON p.id = f.photo_id "
                "WHERE (? IS NULL OR f.person_id=?) AND f.ignored=0 AND f.x IS NOT NULL",
                (person_id, person_id)):
            rotation = r["rotation"] or 0
            if r["faces_state"] != f"{r['size_bytes']}:{rotation}":
                continue
            found.setdefault(r["photo_id"], (rotation, []))[1].append(
                (r["x"], r["y"], r["w"], r["h"]))
        return found

    def person_covers(self, photo_ids: list[int] | None = None) -> dict[int, tuple]:
        """Per ogni persona (thumb del primo volto, foto): in una sola query, come
        person_faces ma senza leggere tutti i ritagli. Con photo_ids, solo quelle foto."""
        where, args = "", ()
        if photo_ids is not None:
            where, args = " AND f.photo_id IN (SELECT value FROM json_each(?))", (
                json.dumps(list(photo_ids)),)
        rows = self.conn.execute(
            f"""WITH chosen AS (
                    SELECT f.person_id, f.photo_id, f.id, f.confirmed, p.date_taken
                    FROM shown_faces f JOIN photos p ON p.id = f.photo_id
                    WHERE f.person_id IS NOT NULL AND f.ignored=0{where}),
                first AS (
                    SELECT person_id, id, ROW_NUMBER() OVER (
                        PARTITION BY person_id ORDER BY confirmed DESC, date_taken, id) AS n
                    FROM chosen)
                SELECT c.person_id, c.photos, f.thumb
                FROM (SELECT person_id, COUNT(DISTINCT photo_id) AS photos
                      FROM chosen GROUP BY person_id) c
                JOIN first ON first.person_id = c.person_id AND first.n = 1
                JOIN faces f ON f.id = first.id""", args).fetchall()
        return {r["person_id"]: (r["thumb"], r["photos"]) for r in rows}

    def people(self, discarded: bool = False) -> list[sqlite3.Row]:
        """Persone e gruppi con almeno un volto: prima i nomi, poi i gruppi più grandi.
        discarded=True dà solo quelle scartate."""
        return self.conn.execute(
            """SELECT p.id, p.name, COUNT(f.id) AS faces,
                      COUNT(DISTINCT f.photo_id) AS photos
               FROM people p JOIN shown_faces f ON f.person_id = p.id AND f.ignored=0
               WHERE p.discarded=?
               GROUP BY p.id
               ORDER BY p.name IS NULL, p.name COLLATE NOCASE, faces DESC, p.id""",
            (int(discarded),)).fetchall()

    def discard_person(self, person_id: int) -> None:
        """Sconosciuta o che non interessa: sparisce, e i volti simili trovati in
        seguito finiscono lì in silenzio. Si può recuperare."""
        with self.conn:
            self.conn.execute("UPDATE people SET discarded=1 WHERE id=?", (person_id,))
            self.conn.execute("UPDATE faces SET confirmed=1 WHERE person_id=?", (person_id,))

    def discard_face(self, face_id: int) -> None:
        """Scarta la persona di un volto; se non ne ha ancora una, la crea."""
        row = self.conn.execute("SELECT person_id FROM faces WHERE id=?", (face_id,)).fetchone()
        if row is None:
            return
        person = row["person_id"]
        if person is None:
            person = self.add_person(None)
            self.move_faces([face_id], person)
        self.discard_person(person)

    def restore_person(self, person_id: int) -> None:
        with self.conn:
            self.conn.execute("UPDATE people SET discarded=0 WHERE id=?", (person_id,))

    def photo_people(self) -> dict[int, list[tuple[int, str | None]]]:
        """Per ogni foto le persone presenti: (id, nome)."""
        found: dict[int, list[tuple[int, str | None]]] = {}
        for photo, person, name in self.conn.execute(
                """SELECT DISTINCT f.photo_id, p.id, p.name FROM shown_faces f
                   JOIN people p ON p.id = f.person_id
                   WHERE f.ignored=0 AND p.discarded=0
                   ORDER BY p.name COLLATE NOCASE, p.id"""):
            found.setdefault(photo, []).append((person, name))
        return found

    def birthdays(self) -> dict[int, str]:
        """Persona -> compleanno ("1966-12-06" o "--12-06")."""
        return {r[0]: r[1] for r in self.conn.execute(
            "SELECT id, birthday FROM people WHERE birthday IS NOT NULL AND birthday <> ''")}

    def set_birthday(self, person_id: int, birthday: str | None) -> None:
        self.conn.execute("UPDATE people SET birthday=? WHERE id=?", (birthday or None, person_id))
        self.conn.commit()

    def clear_birthdays(self) -> int:
        """Toglie tutti i compleanni salvati (Preferenze > Privacy); ritorna quanti erano."""
        count = self.conn.execute("UPDATE people SET birthday=NULL WHERE birthday IS NOT NULL "
                                  "AND birthday <> ''").rowcount
        self.conn.commit()
        return count

    def add_person(self, name: str | None) -> int:
        return self.conn.execute("INSERT INTO people (name) VALUES (?)", (name,)).lastrowid

    def person_named(self, name: str) -> int | None:
        wanted = name.strip().casefold()
        return next((r["id"] for r in self.conn.execute(
            "SELECT id, name FROM people WHERE name IS NOT NULL AND discarded=0")
            if r["name"].casefold() == wanted), None)

    def name_person(self, person_id: int, name: str) -> int:
        """Dà un nome a una persona o gruppo e ne conferma i volti. Se il nome esiste
        già le due si uniscono. Ritorna l'id che resta."""
        name = " ".join(name.split())
        if not name:
            raise ValueError(_("the name is empty"))
        other = self.person_named(name)
        if other is not None and other != person_id:
            self.conn.execute("UPDATE faces SET person_id=?, confirmed=1 WHERE person_id=?",
                              (other, person_id))
            self.conn.execute(  # il compleanno non si perde unendo
                "UPDATE people SET birthday=(SELECT birthday FROM people WHERE id=?) "
                "WHERE id=? AND (birthday IS NULL OR birthday='')", (person_id, other))
            self.conn.execute("DELETE FROM people WHERE id=?", (person_id,))
            person_id = other
        else:
            self.conn.execute("UPDATE people SET name=? WHERE id=?", (name, person_id))
            self.conn.execute("UPDATE faces SET confirmed=1 WHERE person_id=?", (person_id,))
        self.conn.commit()
        return person_id

    def move_faces(self, face_ids: list[int], person_id: int) -> None:
        """Assegna (confermando) i volti a una persona."""
        self.conn.executemany(
            "UPDATE faces SET person_id=?, confirmed=1, ignored=0 WHERE id=?",
            [(person_id, i) for i in face_ids])
        self._drop_empty_people()
        self.conn.commit()

    def reject_faces(self, face_ids: list[int]) -> None:
        """"Non è questa persona": il volto torna libero e non le verrà ridato."""
        for face_id in face_ids:
            row = self.conn.execute("SELECT person_id, rejected FROM faces WHERE id=?",
                                    (face_id,)).fetchone()
            if row is None or row["person_id"] is None:
                continue
            refused = {x for x in (row["rejected"] or "").split(",") if x}
            refused.add(str(row["person_id"]))
            self.conn.execute(
                "UPDATE faces SET person_id=NULL, confirmed=0, rejected=? WHERE id=?",
                (",".join(sorted(refused)), face_id))
        self._drop_empty_people()
        self.conn.commit()

    def ignore_faces(self, face_ids: list[int]) -> None:
        self.conn.executemany(
            "UPDATE faces SET ignored=1, person_id=NULL, confirmed=0 WHERE id=?",
            [(i,) for i in face_ids])
        self._drop_empty_people()
        self.conn.commit()

    def _drop_empty_people(self) -> None:
        self.conn.execute(
            "DELETE FROM people WHERE id NOT IN "
            "(SELECT person_id FROM faces WHERE person_id IS NOT NULL)")

    def delete_face_data(self) -> None:
        """Cancella volti, nomi e vettori da tutto il catalogo, senza lasciare tracce."""
        self.conn.execute("DELETE FROM faces")
        self.conn.execute("DELETE FROM people")
        self.conn.execute("UPDATE photos SET face_count=NULL, faces_state=NULL")
        # Anche i volti conservati per annullare le rimozioni.
        for row_id, text in self.conn.execute("SELECT id, data FROM removed").fetchall():
            data = json.loads(text)
            data["faces"] = []
            data["photo"].update(face_count=None, faces_state=None)
            self.conn.execute("UPDATE removed SET data=? WHERE id=?",
                              (json.dumps(data, ensure_ascii=False), row_id))
        self.conn.commit()
        self.conn.execute("VACUUM")  # i dati cancellati non restano nel file
        self.conn.execute("PRAGMA wal_checkpoint(TRUNCATE)")  # né nel giornale WAL

    def commit(self) -> None:
        self.conn.commit()


# ----------------------------------------------------------------------
# Operazioni
# ----------------------------------------------------------------------

def find_images(src: Path, progress: Callable[[int, int, str], bool | None] | None = None,
                skip: Path | None = None) -> list[Path]:
    """Le immagini sotto src, esclusa la cartella `skip`. Con un disco grande la ricerca
    dura a lungo: progress(trovate, 0, nome) la segue e, ritornando False, la ferma
    (il risultato allora è vuoto)."""
    own = skip.resolve() if skip else None
    found = []
    for n, p in enumerate(src.rglob("*")):
        if progress and n % 25 == 0 and progress(len(found), 0, p.name) is False:
            return []
        if (p.suffix.lower() in IMAGE_EXTS and not p.name.startswith("._")
                and not is_library_derivative(p) and p.is_file()
                and not COVER_FOLDERS_SET.intersection(p.parts)
                and not (own and p.resolve().is_relative_to(own))):
            found.append(p)
    return sorted(found)


class Include(NamedTuple):
    """Quali foto "da non copiare" si copiano lo stesso (le caselle della pagina Copy)."""
    discarded: bool = False       # quelle con il voto «scarta»
    duplicates: bool = False      # i doppioni: i membri di un gruppo che non è quello da tenere
    low_quality: bool = False     # quelle sotto la soglia di qualità
    quality_limit: int = 40       # la soglia
    similar: bool = True          # gli scatti solo simili (possono essere foto diverse)


def left_reason(row, include: Include) -> str | None:
    """Perché la foto resta indietro: "escluse", "scartata", "doppione", "simile",
    "qualità" o None.

    Un'esclusione a mano vale sempre. Le vecchie esclusioni automatiche per doppioni e
    qualità, rimaste nel catalogo, non contano: decidono le caselle. Una foto con voto
    «bella» non si lascia mai indietro per i doppioni o per la qualità.
    """
    if row["excluded"] == EXCLUDE_MANUAL:
        return "escluse"
    if row["rating"] == RATE_DISCARD:
        return None if include.discarded else "scartata"
    if row["rating"] == RATE_GOOD:
        return None
    if row["dup_group"] is not None and not row["dup_keep"]:
        if row["dup_kind"] == "simile":
            if not include.similar:
                return "simile"
        elif not include.duplicates:
            return "doppione"
    if (not include.low_quality and row["quality"] is not None
            and row["quality"] < include.quality_limit):
        return "qualità"
    return None


def _worth(rows: list) -> list:
    """Le foto su cui vale la pena lavorare: quelle scartate non si analizzano e non
    passano dall'AI (tempo sprecato per foto destinate a sparire)."""
    return [r for r in rows if r["rating"] != RATE_DISCARD]


def _read_ahead(rows: list, prepare: Callable, progress=None, workers: int = 0,
                ahead: int = 3):
    """Per ogni foto (riga, prepare(riga)), nell'ordine delle righe: qualche thread legge
    e prepara le foto successive mentre chi chiama fa lavorare il modello su quella pronta.
    Al posto del risultato c'è l'eccezione, se `prepare` è fallita. Quando progress
    ritorna False finisce lì. Da usare con contextlib.closing: alla chiusura le letture
    non ancora partite si annullano e si aspettano le altre.

    `workers`: non tutti i core, ne restano per il modello e per la finestra; `ahead`:
    quante foto per thread possono stare in memoria."""
    def safely(row):
        try:
            return prepare(row)
        except Exception as exc:
            return exc

    workers = workers or max(2, min(4, (os.cpu_count() or 4) // 2))
    waiting: deque = deque()
    left = iter(rows)
    pool = ThreadPoolExecutor(max_workers=workers, thread_name_prefix="lettura",
                              initializer=priority.lower)

    def fill() -> None:
        while len(waiting) < workers * ahead:
            row = next(left, None)
            if row is None:
                return
            waiting.append((row, pool.submit(safely, row)))

    try:
        fill()
        i = 0
        while waiting:
            row, future = waiting.popleft()
            i += 1
            if progress and progress(i, len(rows), row["file_name"]) is False:
                future.cancel()
                return
            fill()
            yield row, future.result()
    finally:
        for _row, future in waiting:
            future.cancel()
        pool.shutdown(wait=True)


def _scan(rows: list, prepare: Callable, use: Callable, message: str, progress=None,
          **reading) -> tuple[int, int]:
    """Il giro comune delle scansioni con un modello: legge in anticipo (_read_ahead) e per
    ogni foto chiama `use(riga, preparato)`, che calcola e salva subito, così un lavoro
    fermato riprende da lì. Gli errori si scrivono nel registro con `message`; cinque
    all'inizio, senza nessuna riuscita, vogliono dire che è il modello. Ritorna (fatte,
    errori)."""
    done = failed = 0
    with closing(_read_ahead(rows, prepare, progress, **reading)) as ready:
        for row, prepared in ready:
            try:
                if isinstance(prepared, Exception):
                    raise prepared
                use(row, prepared)
                done += 1
            except Exception as exc:
                failed += 1
                applogger.warning(message.format(row["src_path"], exc))
                if done == 0 and failed >= 5:
                    raise
    return done, failed


def tag_all(catalog: Catalog, src: Path, only_missing: bool,
            progress: Callable[[int, int, str], bool | None] | None = None) -> tuple[int, int]:
    """Etichetta con i modelli AI le foto della sorgente. Ritorna (fatte, errori).

    Se progress ritorna False si ferma. Ogni foto si salva subito, così "Salta già
    etichettate" riprende da dove si era interrotto.
    """
    from photolibre import tagging, visual  # import pesante: solo quando serve

    settings = tagging.load_settings()
    rows = [r for r in _worth(catalog.rows(src, light=True))
            if not (only_missing and r["persons"] is not None)]
    # «Analizza immagini» ha già passato la foto dallo stesso CLIP: il suo vettore è nel
    # catalogo, e rifarlo era più di metà del tempo.
    known = catalog.visual() if settings["scene_model"] == visual.CLIP_KEY else {}

    def use(row, img) -> None:
        vector = None
        if not _needs_visual(row, known.get(row["id"])):
            blob = catalog.embeddings([row["id"]]).get(row["id"])
            vector = visual.to_vector(blob) if blob else None
        with catalog.conn:
            catalog.set_tags(row["id"], tagging.tag(img, settings, vector))

    return _scan(rows, lambda row: tagging.open_photo(
        Path(row["src_path"]), settings, row["rotation"] or 0), use,
        _("Tagging failed for {0}: {1}"), progress, workers=2, ahead=2)


def check_rotations(catalog: Catalog, src: Path, only_missing: bool,
                    progress: Callable[[int, int, str], bool | None] | None = None
                    ) -> tuple[int, int, int]:
    """Cerca le foto ruotate e salva la proposta. Ritorna (controllate, proposte, errori)."""
    from photolibre import rotation

    rotation.load_head()  # se manca il classificatore, meglio saperlo subito
    rotation.load_model()  # qui e non nei thread che preparano le foto
    rows = [r for r in _worth(catalog.rows(src, light=True))
            if not (only_missing and r["rot_suggested"] is not None)]
    proposed = 0

    def use(row, versions) -> None:
        nonlocal proposed
        degrees, confidence = rotation.detect(versions)
        with catalog.conn:
            catalog.set_suggestion(row["id"], degrees, confidence)
        proposed += bool(degrees)

    done, failed = _scan(rows, lambda row: rotation.open_versions(Path(row["src_path"])), use,
                         _("Rotation check failed for {0}: {1}"), progress)
    return done, proposed, failed


# Tutte le colonne che legge Catalog.visual(): l'indice basta alla lettura.
VISUAL_LIGHT_INDEX = ("CREATE INDEX IF NOT EXISTS visual_light ON visual(photo_id, size_bytes, "
                      "rotation, phash, dhash, sha256, sha_size, (embedding IS NOT NULL))")


def _needs_visual(row, data) -> bool:
    return (data is None or not data["analyzed"] or data["size_bytes"] != row["size_bytes"]
            or data["rotation"] != (row["rotation"] or 0))


def count_missing_visual(catalog: Catalog, rows: list) -> int:
    """Quante delle foto `rows` (già lette) sono ancora da analizzare."""
    known = catalog.visual()
    return sum(_needs_visual(r, known.get(r["id"])) for r in _worth(rows))


def missing_visual(catalog: Catalog, src: Path) -> tuple[int, int]:
    """Ritorna (foto ancora da analizzare, foto totali) per questa sorgente."""
    known = catalog.visual()
    rows = _worth(catalog.rows(src, light=True))
    return sum(_needs_visual(r, known.get(r["id"])) for r in rows), len(rows)


def analyze_images(catalog: Catalog, src: Path, only_missing: bool,
                   progress: Callable[[int, int, str], bool | None] | None = None
                   ) -> tuple[int, int]:
    """Qualità, impronte ed embedding di ogni foto. Ritorna (analizzate, errori)."""
    from photolibre import visual  # import pesante: solo quando serve

    known = catalog.visual()
    rows = [r for r in _worth(catalog.rows(src, light=True))
            if not only_missing or _needs_visual(r, known.get(r["id"]))]
    done = failed = absent = 0
    pending: list[tuple] = []

    def flush() -> None:
        nonlocal done
        if not pending:
            return
        vectors = visual.embed_images([item[1] for item in pending])
        with catalog.conn:
            for (row, _unused, scores, phash, dhash), vector in zip(pending, vectors):
                catalog.set_visual(row, scores, phash, dhash, vector.tobytes())
        done += len(pending)
        pending.clear()

    def prepare(row) -> tuple | None:
        """Lettura e misure di una foto, in un thread; None se il file non c'è o è vuoto."""
        try:
            if not os.path.getsize(row["src_path"]):  # copia non riuscita: si salta
                return None
        except OSError:
            return None
        img, pixels = visual.open_image(Path(row["src_path"]), row["rotation"] or 0)
        return row, img, visual.quality(img, pixels), visual.phash(img), visual.dhash(img)

    try:
        with closing(_read_ahead(rows, prepare, progress)) as ready:
            for row, prepared in ready:
                if prepared is None:
                    failed += 1
                    absent += 1
                    continue
                if isinstance(prepared, Exception):
                    failed += 1
                    applogger.warning(_("Analysis failed for {0}: {1}").format(
                        row["src_path"], prepared))
                    # Cinque errori veri di fila all'inizio: il problema è altrove (modello…).
                    if done == 0 and not pending and failed - absent >= 5:
                        raise prepared
                    continue
                pending.append(prepared)
                if len(pending) >= 16:
                    flush()
    finally:
        flush()
    return done, failed


def outdated_quality(rows) -> list:
    """Le foto con un punteggio di qualità calcolato con un metodo precedente."""
    return [r for r in _worth(rows)
            if r["quality"] is not None and (r["quality_v"] or 0) < QUALITY_VERSION]


def count_outdated_quality(catalog: Catalog, src: Path) -> int:
    return len(outdated_quality(catalog.rows(src, light=True)))


def rescore_quality(catalog: Catalog, src: Path,
                    progress: Callable[[int, int, str], bool | None] | None = None
                    ) -> tuple[int, int]:
    """Ricalcola solo il punteggio di qualità delle foto con un punteggio vecchio (niente
    impronte né CLIP: molto più veloce dell'analisi). Ritorna (fatte, errori); se
    progress ritorna False si ferma e quanto fatto resta salvato."""
    from photolibre import visual

    rows = outdated_quality(catalog.rows(src, light=True))
    done = failed = 0
    pending: list[tuple[int, dict]] = []

    def prepare(row) -> dict:
        img, pixels = visual.open_image(Path(row["src_path"]), row["rotation"] or 0)
        return visual.quality(img, pixels)

    def flush() -> None:
        with catalog.conn:
            for row_id, scores in pending:
                catalog.set_quality(row_id, scores)
        pending.clear()

    try:
        with closing(_read_ahead(rows, prepare, progress)) as ready:
            for row, scores in ready:
                if isinstance(scores, Exception):
                    failed += 1
                    applogger.warning(_("Analysis failed for {0}: {1}").format(
                        row["src_path"], scores))
                    continue
                pending.append((row["id"], scores))
                done += 1
                if len(pending) >= 50:
                    flush()
    finally:
        flush()
    return done, failed


def find_duplicates(catalog: Catalog, src: Path,
                    progress: Callable[[int, int, str], bool | None] | None = None,
                    similar: float | None = None) -> tuple[int, int, int, int]:
    """Raggruppa i doppioni della sorgente e li salva nel catalogo.

    similar: somiglianza minima (0-1) tra scatti ravvicinati per dirli "simili".
    Ritorna (gruppi, copie in più, file non leggibili, foto di nuovo incluse). Se
    progress ritorna False smette di leggere e raggruppa con quanto ha.
    I file identici si trovano anche senza analisi visiva; i simili la richiedono.
    """
    from photolibre import visual

    rows = catalog.rows(src, light=True)
    known = catalog.visual()
    # L'impronta del contenuto serve solo ai file che hanno la stessa dimensione di un altro.
    sizes: dict[int, int] = {}
    for row in rows:
        sizes[row["size_bytes"]] = sizes.get(row["size_bytes"], 0) + 1
    digests: dict[int, str] = {}
    to_read = []
    for row in rows:
        if sizes[row["size_bytes"]] < 2:
            continue
        data = known.get(row["id"])
        if data is not None and data["sha256"] and data["sha_size"] == row["size_bytes"]:
            digests[row["id"]] = data["sha256"]
        else:
            to_read.append(row)
    unreadable = 0
    try:
        for i, row in enumerate(to_read, 1):
            if progress and progress(i, len(to_read), row["file_name"]) is False:
                break
            try:
                digests[row["id"]] = visual.file_sha256(Path(row["src_path"]))
                catalog.set_sha(row, digests[row["id"]])
                catalog.commit()
            except OSError as exc:
                unreadable += 1
                applogger.warning(_("Unreadable {0}: {1}").format(row['src_path'], exc))
    finally:
        catalog.commit()

    blobs = catalog.embeddings([r["id"] for r in rows])
    items = []
    for row in rows:
        data = known.get(row["id"])
        fresh = not _needs_visual(row, data)
        taken = None
        if row["date_source"] == "EXIF":  # le date dei file copiati non dicono nulla
            taken = dt.datetime.fromisoformat(row["date_taken"]).timestamp()
        items.append({
            "id": row["id"], "path": row["src_path"], "size": row["size_bytes"],
            "pixels": (row["width"] or 0) * (row["height"] or 0), "quality": row["quality"],
            "time": taken, "sha": digests.get(row["id"]),
            "phash": data["phash"] if fresh else None,
            "dhash": data["dhash"] if fresh else None,
            "vector": visual.to_vector(blobs[row["id"]]) if fresh else None,
        })
    found = visual.group_duplicates(items, similar or visual.SIMILAR_CLIP)
    restored = catalog.set_duplicates([r["id"] for r in rows], found)
    groups = sum(keep for *_unused, keep in found)
    return groups, len(found) - groups, unreadable, restored


def search_photos(catalog: Catalog, src: Path, raw: str, limit: int | None = None,
                  bad_quality: int | None = None) -> tuple[list[int], str, int]:
    """Ricerca smart. Ritorna (id in ordine di pertinenza, come è stata interpretata,
    foto escluse perché non ancora analizzate)."""
    from photolibre import search

    rows = catalog.rows(src, light=True)
    people = {p: {name.casefold() for _unused, name in found if name}
              for p, found in catalog.photo_people().items()}
    query = search.parse(raw, sorted({r["city"] for r in rows if r["city"]}),
                         bad_quality or search.BAD_QUALITY,
                         [r["name"] for r in catalog.people() if r["name"]])
    if not query.has_filters and not query.text:
        return [], "", 0
    if query.text:
        _translate_query(query)
    matching = [r for r in rows if query.matches(r, people.get(r["id"], set()))]
    if not query.text:
        return [r["id"] for r in matching], query.describe(), 0

    import numpy as np

    from photolibre import visual

    known = catalog.visual()
    ready = [r["id"] for r in matching if not _needs_visual(r, known.get(r["id"]))]
    skipped = len(matching) - len(ready)
    if not ready:
        return [], query.describe(), skipped
    blobs = catalog.embeddings(ready)
    vectors = np.stack([visual.to_vector(blobs[i]) for i in ready])
    scores = vectors @ visual.embed_text(query.english or query.text)
    best = np.argsort(-scores, kind="stable")[:limit]
    return [ready[i] for i in best], query.describe(), skipped


def _translate_query(query) -> None:
    """In italiano, con il traduttore offline scaricato, la frase cercata passa a CLIP
    tradotta per intero (il dizionario conosce solo le parole più comuni)."""
    from photolibre import i18n, translate

    if i18n.language() != "it" or not translate.available():
        return
    try:
        english = translate.english(query.text)
    except Exception as exc:  # modello rovinato: resta il dizionario
        applogger.warning(_("Translation failed: {0}").format(exc))
        return
    if english and english.casefold() != query.text.casefold():
        query.english = english


def emptied_groups(catalog: Catalog, src: Path, row_ids: list[int]) -> int:
    """Quanti gruppi di doppioni resterebbero senza nessuna foto escludendo queste."""
    leaving = set(row_ids)
    touched, surviving = set(), set()
    for r in catalog.rows(src, light=True):
        if r["dup_group"] is None:
            continue
        if r["id"] in leaving:
            touched.add(r["dup_group"])
        elif not r["excluded"]:
            surviving.add(r["dup_group"])
    return len(touched - surviving)


def _needs_faces(row) -> bool:
    return row["faces_state"] != f"{row['size_bytes']}:{row['rotation'] or 0}"


def missing_faces(catalog: Catalog, src: Path) -> tuple[int, int]:
    """Ritorna (foto ancora senza ricerca dei volti, foto totali)."""
    rows = _worth(catalog.rows(src, light=True))
    return sum(map(_needs_faces, rows)), len(rows)


def find_faces(catalog: Catalog, src: Path, only_missing: bool,
               progress: Callable[[int, int, str], bool | None] | None = None
               ) -> tuple[int, int, int]:
    """Cerca i volti nelle foto della sorgente. Ritorna (foto, volti, errori)."""
    from photolibre import faces  # import pesante: solo quando serve

    faces._load()  # senza modelli meglio saperlo subito
    rows = [r for r in _worth(catalog.rows(src, light=True)) if not only_missing or _needs_faces(r)]
    # «Nomi e correzioni restano comunque»: anche un volto con nome ora sotto la dimensione
    # minima (se la foto non è cambiata).
    return _detect_faces(catalog, rows, progress, keep_named=True)


def _detect_faces(catalog: Catalog, rows: list, progress=None,
                  keep_named: bool = False) -> tuple[int, int, int]:
    """Cerca i volti nelle foto `rows`, con le impostazioni attuali di faces (dimensione
    minima e sicurezza). Ritorna (foto, volti, errori)."""
    from photolibre import faces, tools

    found = 0

    def use(row, image) -> None:
        nonlocal found
        result = faces.find(image)
        with catalog.conn:  # ogni foto salvata subito, per intero
            catalog.set_faces(row, result, keep_named)
        found += len(result)

    # Qui le foto restano intere (i volti si ritagliano dall'originale): poche per volta
    # in memoria, e due thread bastano a non far aspettare il modello.
    done, failed = _scan(
        rows, lambda row: tools.open_upright(Path(row["src_path"]), row["rotation"] or 0)[0],
        use, _("Face search failed for {0}: {1}"), progress, workers=2, ahead=2)
    return done, found, failed


def group_faces(catalog: Catalog, threshold: float | None = None) -> tuple[int, int]:
    """Assegna i volti liberi alle persone con nome, poi raggruppa i restanti.

    Lavora su tutto il catalogo e non tocca ciò che l'utente ha confermato. I gruppi
    senza nome si rifanno ogni volta. threshold: somiglianza per riconoscere una persona
    con nome (people.MATCH se manca). Ritorna (volti assegnati a nomi, gruppi).
    """
    with catalog.conn:  # se qualcosa va storto resta il raggruppamento di prima
        return _group_faces(catalog, threshold)


def face_counts(catalog: Catalog) -> tuple[int, int]:
    """(volti senza persona o in gruppi senza nome non confermati, volti ignorati)."""
    free = catalog.conn.execute(
        "SELECT COUNT(*) FROM shown_faces f LEFT JOIN people p ON p.id=f.person_id "
        "WHERE f.ignored=0 AND (f.person_id IS NULL OR (p.name IS NULL AND p.discarded=0 "
        "AND f.confirmed=0))").fetchone()[0]
    ignored = catalog.conn.execute(
        "SELECT COUNT(*) FROM shown_faces WHERE ignored=1").fetchone()[0]
    return free, ignored


def _free_face_photos(catalog: Catalog, with_ignored: bool = False,
                      person_id: int | None = None) -> list:
    """Le foto (righe) con volti ancora da decidere: senza persona o in un gruppo senza
    nome non confermati; con `with_ignored` anche quelle con volti ignorati; con
    `person_id` solo le foto di quella persona."""
    if person_id is not None:
        where, args = "f.person_id = ? AND f.ignored = 0", (person_id,)
    else:
        where = ("(f.ignored = 0 AND (f.person_id IS NULL OR (p.name IS NULL AND "
                 "p.discarded = 0 AND f.confirmed = 0)))")
        if with_ignored:
            where += " OR f.ignored = 1"
        args = ()
    ids = [r[0] for r in catalog.conn.execute(
        f"SELECT DISTINCT f.photo_id FROM shown_faces f LEFT JOIN people p ON p.id = f.person_id "
        f"WHERE {where}", args)]
    rows = catalog.rows_by_id(ids)
    return [rows[i] for i in ids if i in rows and Path(rows[i]["src_path"]).exists()]


def recheck_faces(catalog: Catalog, threshold: float, with_ignored: bool,
                  progress=None) -> tuple[int, int, int, int, int]:
    """Cerca di nuovo, da capo e con le impostazioni attuali (dimensione minima,
    sicurezza), i volti delle foto che ne hanno di ancora da decidere (e, se richiesto,
    di ignorati, che smettono di esserlo); poi li raggruppa con la soglia data. I volti
    con un nome o confermati restano. Ritorna (foto, volti, errori, assegnati, gruppi)."""
    from photolibre import faces

    rows = _free_face_photos(catalog, with_ignored)
    if rows:
        faces._load()  # senza modelli meglio saperlo subito
    if with_ignored:
        with catalog.conn:
            catalog.conn.execute("UPDATE faces SET ignored=0 WHERE ignored=1")
    done, found, failed = _detect_faces(catalog, rows, progress, keep_named=True)
    assigned, groups = group_faces(catalog, threshold)
    return done, found, failed, assigned, groups


def redetect_person(catalog: Catalog, person_id: int, progress=None) -> tuple[int, int, int]:
    """Cerca di nuovo i volti nelle foto di una persona, con le impostazioni attuali.
    Ritorna (foto, volti, errori)."""
    from photolibre import faces

    rows = _free_face_photos(catalog, person_id=person_id)
    if rows:
        faces._load()
    result = _detect_faces(catalog, rows, progress, keep_named=True)
    with catalog.conn:
        catalog._drop_empty_people()  # un gruppo i cui volti ora sono troppo piccoli
    return result


def review_person(catalog: Catalog, person_id: int, threshold: float) -> dict:
    """Rivede una persona con la soglia data, senza togliere niente.

    Con un nome: i volti che non somigliano più agli altri volti confermati (non cambia
    nulla: lo si lascia decidere). Gruppo senza nome: ogni volto che somiglia a una
    persona con nome va a quella (non confermato, come in group_faces); gli altri restano.
    Ritorna {"named": bool, "weak": [volti], "moved": {persona: quanti}, "left": [volti]}.
    """
    import numpy as np

    from photolibre import people

    conn = catalog.conn
    me = conn.execute("SELECT name FROM people WHERE id=?", (person_id,)).fetchone()
    faces = conn.execute(
        "SELECT id, photo_id, vector, confirmed, rejected FROM shown_faces "
        "WHERE person_id=? AND ignored=0 ORDER BY id", (person_id,)).fetchall()
    result = {"named": bool(me and me["name"]), "weak": [], "moved": {}, "left": []}
    if not faces:
        return result
    vectors = np.stack([np.frombuffer(f["vector"], np.float32) for f in faces])
    if result["named"]:
        confirmed = [i for i, f in enumerate(faces) if f["confirmed"]]
        for i, face in enumerate(faces):
            others = [j for j in confirmed if j != i]
            if not people.recognised(vectors[i] @ vectors[others].T, threshold):
                result["weak"].append(face["id"])
        return result
    references: dict[int, list] = {}
    for person, blob in conn.execute(
            "SELECT f.person_id, f.vector FROM shown_faces f JOIN people p ON p.id=f.person_id "
            "WHERE p.name IS NOT NULL AND p.discarded=0 AND f.confirmed=1 AND f.ignored=0"):
        references.setdefault(person, []).append(np.frombuffer(blob, np.float32))
    refused = [{int(x) for x in (f["rejected"] or "").split(",") if x} for f in faces]
    found = people.match_named(vectors, {p: np.stack(v) for p, v in references.items()},
                               refused, threshold)
    # Nella stessa foto una persona compare una volta sola.
    taken = {(r[0], r[1]) for r in conn.execute(
        "SELECT photo_id, person_id FROM shown_faces WHERE person_id IS NOT NULL")}
    with conn:
        for face, person in zip(faces, found):
            if person is None or (face["photo_id"], person) in taken:
                result["left"].append(face["id"])
                continue
            conn.execute("UPDATE faces SET person_id=? WHERE id=?", (person, face["id"]))
            taken.add((face["photo_id"], person))
            result["moved"][person] = result["moved"].get(person, 0) + 1
        catalog._drop_empty_people()
    return result


def _group_faces(catalog: Catalog, threshold: float | None = None) -> tuple[int, int]:
    import numpy as np

    from photolibre import people

    conn = catalog.conn
    # I gruppi senza nome si sciolgono, salvo i volti spostati lì dall'utente.
    conn.execute("UPDATE faces SET person_id=NULL WHERE confirmed=0")
    catalog._drop_empty_people()
    free = conn.execute(
        "SELECT * FROM shown_faces WHERE person_id IS NULL AND ignored=0").fetchall()
    references: dict[int, list] = {}
    for person, blob in conn.execute(
            "SELECT f.person_id, f.vector FROM shown_faces f JOIN people p ON p.id=f.person_id "
            # Anche le persone scartate: i loro volti nuovi non vanno riproposti.
            "WHERE (p.name IS NOT NULL OR p.discarded=1) AND f.confirmed=1"):
        references.setdefault(person, []).append(np.frombuffer(blob, np.float32))
    vectors = (np.stack([np.frombuffer(f["vector"], np.float32) for f in free])
               if free else np.zeros((0, 128), np.float32))
    refused = [{int(x) for x in (f["rejected"] or "").split(",") if x} for f in free]
    named = people.match_named(vectors, {p: np.stack(v) for p, v in references.items()},
                               refused, people.MATCH if threshold is None else threshold)
    # Nella stessa foto una persona compare una volta sola.
    taken = {(r[0], r[1]) for r in conn.execute(
        "SELECT photo_id, person_id FROM shown_faces WHERE person_id IS NOT NULL")}
    assigned = 0
    rest = []
    order = sorted(range(len(free)), key=lambda i: -free[i]["side"])
    for i in order:
        person = named[i]
        if person is not None and (free[i]["photo_id"], person) not in taken:
            conn.execute("UPDATE faces SET person_id=? WHERE id=?", (person, free[i]["id"]))
            taken.add((free[i]["photo_id"], person))
            assigned += 1
        else:
            rest.append(i)
    labels = people.cluster(
        vectors[rest], np.array([free[i]["side"] for i in rest]),
        np.array([free[i]["score"] for i in rest]), [free[i]["photo_id"] for i in rest])
    ids: dict[int, int] = {}
    for i, label in zip(rest, labels):
        if label < 0:
            continue
        if label not in ids:
            ids[label] = catalog.add_person(None)
        conn.execute("UPDATE faces SET person_id=? WHERE id=?", (ids[label], free[i]["id"]))
    return assigned, len(ids)


def count_tagged(catalog: Catalog, src: Path) -> tuple[int, int]:
    """Ritorna (foto già etichettate, foto totali) per questa sorgente."""
    rows = _worth(catalog.rows(src, light=True))
    return sum(1 for r in rows if r["persons"] is not None), len(rows)


def convert_selected(catalog: Catalog, src: Path, row_ids: list[int], dest: Path,
                     quality: int = 92, extract_frames: bool = False,
                     progress: Callable[[int, int, str], bool | None] | None = None) -> dict:
    """Converte in JPEG le foto indicate nella cartella `dest`, con il nome originale.

    Non cambia il catalogo e non sovrascrive file. Ritorna converted, extra, failed.
    """
    wanted = set(row_ids)
    rows = [r for r in catalog.rows(src, light=True) if r["id"] in wanted]
    dest.mkdir(parents=True, exist_ok=True)
    count = {"converted": 0, "extra": 0, "failed": 0}
    for i, row in enumerate(rows, 1):
        if progress and progress(i, len(rows), row["file_name"]) is False:
            break
        source = Path(row["src_path"])
        try:
            target = unique_path(dest / f"{source.stem}.jpg")
            edits = adjust.loads(row["edits"])
            convert.to_jpeg(source, target, quality, row["rotation"] or 0, edits=edits)
            count["converted"] += 1
            if extract_frames:
                count["extra"] += convert.extract_frames(source, target, quality,
                                                         row["rotation"] or 0, edits)
        except Exception as exc:
            count["failed"] += 1
            applogger.warning(_("Conversion failed for {0}: {1}").format(source, exc))
    return count
