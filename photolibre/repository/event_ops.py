"""Eventi: nomi, copertine, locandine, eventi da cartelle e assegnazione delle foto."""

from __future__ import annotations
import datetime as dt
import re
import shutil
from pathlib import Path
from photolibre import core, i18n
from photolibre.i18n import _
from photolibre.logger import applogger
from .common import Progress, root_of


# ----------------------------------------------------------------------
# Eventi
# ----------------------------------------------------------------------

_EVENTS_TABLE = ("CREATE TABLE IF NOT EXISTS events ("
                 "name TEXT PRIMARY KEY COLLATE NOCASE, created_at TEXT)")


def _event_table(catalog: core.Catalog) -> None:
    """La tabella degli eventi: un nome per riga, unico senza badare alle maiuscole.
    Un evento esiste anche senza foto. Gli eventi già scritti nelle foto vi entrano."""
    with catalog.conn:
        catalog.conn.execute(_EVENTS_TABLE)
        # La copertina: una foto scelta a mano, o un'immagine (la locandina di un biglietto).
        known = {r[1] for r in catalog.conn.execute("PRAGMA table_info(events)")}
        # source: chi l'ha fatto ("smart", "ticket"; vuoto = a mano), per ricalcolare
        # solo i suoi.
        for column, kind in (("cover_id", "INTEGER"), ("cover_file", "TEXT"),
                             ("source", "TEXT")):
            if column not in known:
                catalog.conn.execute(f"ALTER TABLE events ADD COLUMN {column} {kind}")
        # Le copertine leggono le foto per evento e chi c'è: senza indici sono secondi.
        catalog.conn.execute("CREATE INDEX IF NOT EXISTS photos_event ON photos(event)")
        catalog.conn.execute("CREATE INDEX IF NOT EXISTS faces_cover "
                             "ON faces(person_id, photo_id, ignored)")
        # I conteggi all'avvio leggono i dati visivi senza le impronte CLIP: l'indice basta.
        catalog.conn.execute(core.VISUAL_LIGHT_INDEX)
        catalog.conn.execute(
            "INSERT OR IGNORE INTO events (name, created_at) "
            "SELECT DISTINCT event, datetime('now') FROM photos WHERE event <> ''")


def events(catalog: core.Catalog) -> dict[str, int]:
    """Gli eventi della libreria, in ordine di nome: nome -> quante foto lo hanno."""
    _event_table(catalog)
    return {r[0]: r[1] for r in catalog.conn.execute(
        "SELECT e.name, (SELECT COUNT(*) FROM photos p WHERE p.event = e.name) "
        "FROM events e ORDER BY e.name COLLATE NOCASE")}


def add_event(catalog: core.Catalog, name: str) -> str:
    """Crea l'evento, se non c'è già. Ritorna il nome com'è salvato: «concerto» trova
    «Concerto» se esiste."""
    name = " ".join(name.split())
    if not name:
        raise ValueError(_("The event needs a name."))
    _event_table(catalog)
    with catalog.conn:
        catalog.conn.execute("INSERT OR IGNORE INTO events (name, created_at) "
                             "VALUES (?, datetime('now'))", (name,))
    return catalog.conn.execute("SELECT name FROM events WHERE name = ?", (name,)).fetchone()[0]


# Il punteggio della copertina: la qualità, più chi conosci, più il voto.
COVER_KNOWN = 20   # per ogni persona con un nome (fino a 3)
COVER_GOOD = 30    # voto «Bella»


COVER_SCREENSHOT = 100  # una schermata del telefono non fa da copertina


def _cover_points(row, known: int) -> int:
    return ((row["quality"] if row["quality"] is not None else 50)
            + COVER_KNOWN * min(known, 3)
            + (COVER_GOOD if row["rating"] == core.RATE_GOOD else 0)
            - (COVER_SCREENSHOT if core.looks_like_screenshot(row) else 0))


def _known_faces(catalog: core.Catalog) -> dict[int, int]:
    """Foto -> quante persone con un nome ci sono."""
    # Prima le persone, poi i loro volti dall'indice faces_cover: così non si leggono le
    # righe dei volti (con le impronte), che a disco freddo costano secondi.
    return {r[0]: r[1] for r in catalog.conn.execute(
        """SELECT f.photo_id, COUNT(DISTINCT f.person_id) FROM people pe
           CROSS JOIN shown_faces f ON f.person_id = pe.id
           WHERE f.ignored = 0 AND pe.discarded = 0 AND pe.name IS NOT NULL AND pe.name <> ''
           GROUP BY f.photo_id""")}


def event_covers(catalog: core.Catalog) -> dict[str, dict]:
    """La copertina di ogni evento con foto, in una lettura sola: nome -> {"file":
    percorso} per un'immagine salvata (la locandina), oppure {"photo": id, "path",
    "rotation"}: la foto scelta a mano, se ha ancora l'evento, altrimenti la migliore."""
    _event_table(catalog)
    chosen = {r["name"].casefold(): (r["cover_id"], r["cover_file"]) for r in
              catalog.conn.execute("SELECT name, cover_id, cover_file FROM events")}
    known = _known_faces(catalog)
    best: dict[str, tuple] = {}
    picked: dict[str, dict] = {}
    days: dict[str, set[str]] = {}
    for row in catalog.conn.execute(
            "SELECT id, event, quality, rating, src_path, rotation, camera_model, file_name, "
            "width, height, date_taken, date_source FROM photos WHERE event <> '' "
            "ORDER BY date_taken, id"):
        name = row["event"]
        if row["date_source"] == "EXIF" and row["date_taken"]:
            taken = dt.datetime.fromisoformat(row["date_taken"])
            # dopo mezzanotte è ancora la sera prima (il bis, il ritorno)
            days.setdefault(name, set()).add(
                str((taken - dt.timedelta(hours=6)).date()))
        photo = {"photo": row["id"], "path": row["src_path"], "rotation": row["rotation"] or 0}
        cover_id, _file = chosen.get(name.casefold(), (None, None))
        if cover_id == row["id"]:
            picked[name] = photo
        if row["rating"] == core.RATE_DISCARD:
            continue
        points = _cover_points(row, known.get(row["id"], 0))
        if name not in best or points > best[name][0]:
            best[name] = (points, photo)
    on_day = posters(catalog)
    folder = cover_folder(catalog)
    # La locandina che è già la copertina di un evento non va anche a un altro della
    # stessa sera (la gita del pomeriggio non prende il concerto).
    taken = {cover_file for name, (_id, cover_file) in chosen.items()
             if cover_file and any(n.casefold() == name for n in best)}
    on_day = {day: [(a, path) for a, path in found if path.name not in taken]
              for day, found in on_day.items()}
    covers = {}
    for name in set(best) | set(picked):
        _id, cover_file = chosen.get(name.casefold(), (None, None))
        path = folder / cover_file if cover_file else None
        if path is not None and path.exists():
            covers[name] = {"file": path}
        elif name in picked:
            covers[name] = picked[name]
        elif poster := _poster_for(name, days.get(name, set()), on_day):
            covers[name] = {"file": poster}
        else:
            covers[name] = best[name][1]
    return covers


def _poster_for(name: str, days: set[str], on_day: dict) -> Path | None:
    """La locandina di quella sera: dello stesso giorno, meglio se dello stesso artista
    («Caparezza 2026» e «Caparezza»)."""
    found = [(artist, path) for day in sorted(days) for artist, path in on_day.get(day, [])]
    if not found:
        return None
    wanted = name.casefold()
    return next((path for artist, path in found if artist.casefold() in wanted
                 or wanted.startswith(artist.casefold())), found[0][1])


_POSTER = re.compile(r"^(\d{4}-\d{2}-\d{2}) (.+)\.jpg$", re.IGNORECASE)


def cover_folder(catalog: core.Catalog, create: bool = False) -> Path:
    """La cartella «Copertine eventi» della libreria: le locandine dei biglietti
    («2026-08-13 Caparezza.jpg») e le immagini scelte come copertina. Si vede nel Finder:
    ci si possono mettere locandine a mano, col giorno davanti al nome."""
    root = root_of(catalog)
    folder = next((root / name for name in core.COVER_FOLDERS if (root / name).is_dir()),
                  root / (core.COVER_FOLDERS[0] if i18n.language().startswith("it")
                          else core.COVER_FOLDERS[1]))
    old = Path(catalog.db_path).parent / "covers"  # dove stavano prima
    if create or old.is_dir():
        folder.mkdir(parents=True, exist_ok=True)
    if old.is_dir():
        for file in old.iterdir():
            if not (folder / file.name).exists():
                shutil.move(str(file), folder / file.name)
        shutil.rmtree(old, ignore_errors=True)
    return folder


def posters(catalog: core.Catalog) -> dict[str, list[tuple[str, Path]]]:
    """Le locandine della cartella delle copertine: giorno ("2026-08-13") -> [(nome,
    percorso)]."""
    folder = cover_folder(catalog)
    found: dict[str, list] = {}
    if folder.is_dir():
        for file in sorted(folder.iterdir()):
            match = _POSTER.match(file.name)
            if match:
                found.setdefault(match[1], []).append((match[2], file))
    return found


def save_poster(catalog: core.Catalog, day, artist: str, image) -> Path:
    """Salva la locandina di un biglietto nella cartella delle copertine (una sola
    volta per sera e artista) e ne ritorna il percorso."""
    folder = cover_folder(catalog, create=True)
    name = re.sub(r'[\\/:*?"<>|]+', " ", artist).strip()[:80] or "evento"
    target = folder / f"{day:%Y-%m-%d} {name}.jpg"
    if not target.exists():
        image.convert("RGB").save(target, quality=92)
    return target


def set_cover(catalog: core.Catalog, name: str, photo_id: int | None = None,
              image=None, file: Path | None = None) -> None:
    """La copertina dell'evento: una sua foto, un file della cartella delle copertine
    (una locandina), oppure un'immagine (PIL) che vi si salva. Senza niente si torna
    alla scelta automatica."""
    name = add_event(catalog, name)
    cover_file = Path(file).name if file is not None else None
    if image is not None:
        folder = cover_folder(catalog, create=True)
        target = folder / f"{core._safe(name) or 'evento'}.jpg"
        image.convert("RGB").save(target, quality=92)
        cover_file = target.name
    with catalog.conn:
        old = catalog.conn.execute("SELECT cover_file FROM events WHERE name = ?",
                                   (name,)).fetchone()[0]
        if old and old != cover_file and not _POSTER.match(old):
            (cover_folder(catalog) / old).unlink(missing_ok=True)  # le locandine restano
        catalog.conn.execute("UPDATE events SET cover_id = ?, cover_file = ? WHERE name = ?",
                             (photo_id, cover_file, name))


SMART, TICKET = "smart", "ticket"


def set_event_source(catalog: core.Catalog, name: str, source: str | None) -> None:
    """Ricorda chi ha fatto l'evento (SMART, TICKET; None = a mano)."""
    name = add_event(catalog, name)
    with catalog.conn:
        catalog.conn.execute("UPDATE events SET source = ? WHERE name = ?", (source, name))


def events_from_source(catalog: core.Catalog, source: str) -> dict[str, list[int]]:
    """Gli eventi fatti da `source`: nome -> le sue foto."""
    _event_table(catalog)
    found: dict[str, list[int]] = {}
    for name, in catalog.conn.execute("SELECT name FROM events WHERE source = ?", (source,)):
        found[name] = [r[0] for r in catalog.conn.execute(
            "SELECT id FROM photos WHERE event = ?", (name,))]
    return found


def delete_event(catalog: core.Catalog, name: str, progress: Progress = None) -> dict:
    """Toglie l'evento da tutte le sue foto (tornano nella cartella senza evento) e lo
    cancella dall'elenco. Se qualche foto non si sposta, l'evento resta."""
    _event_table(catalog)
    ids = [r[0] for r in catalog.conn.execute("SELECT id FROM photos WHERE event = ?", (name,))]
    count = set_event(catalog, ids, "", progress)
    left = catalog.conn.execute("SELECT COUNT(*) FROM photos WHERE event = ?",
                                (name,)).fetchone()[0]
    if not left:
        cover = catalog.conn.execute("SELECT cover_file FROM events WHERE name = ?",
                                     (name,)).fetchone()
        if cover and cover[0] and not _POSTER.match(cover[0]):  # le locandine restano
            (cover_folder(catalog) / cover[0]).unlink(missing_ok=True)
        with catalog.conn:
            catalog.conn.execute("DELETE FROM events WHERE name = ?", (name,))
    count["deleted"] = not left
    return count


def rename_event(catalog: core.Catalog, old: str, new: str,
                 progress: Progress = None) -> dict:
    """Cambia il nome dell'evento: le foto passano alla cartella col nome nuovo, dentro
    l'anno; la copertina resta. Se il nome è già di un altro evento, i due si uniscono.
    Rinominato a mano, un ricalcolo non lo rifà più (source vuoto).
    Ritorna i conteggi di set_event, più merged e renamed (il vecchio nome è sparito)."""
    _event_table(catalog)
    new = " ".join(new.split())
    if not new:
        raise ValueError(_("The event needs a name."))
    count = {"changed": 0, "failed": 0, "errors": [], "merged": False, "renamed": False}
    if new == old:
        return count
    ids = [r[0] for r in catalog.conn.execute("SELECT id FROM photos WHERE event = ?", (old,))]
    existing = catalog.conn.execute("SELECT name FROM events WHERE name = ?",
                                    (new,)).fetchone()
    if existing and existing[0].lower() == old.lower():
        # solo maiuscole: le cartelle (su Mac le stesse) restano, cambia il nome
        with catalog.conn:
            catalog.conn.execute("UPDATE events SET name = ?, source = NULL WHERE name = ?",
                                 (new, old))
            catalog.conn.execute("UPDATE photos SET event = ? WHERE event = ?", (new, old))
        count.update(changed=len(ids), renamed=True)
        return count
    merged = existing is not None
    if not merged:
        with catalog.conn:  # il nuovo prende copertina e data del vecchio
            catalog.conn.execute(
                "INSERT INTO events (name, created_at, cover_id, cover_file, source) "
                "SELECT ?, created_at, cover_id, cover_file, NULL FROM events WHERE name = ?",
                (new, old))
    result = set_event(catalog, ids, new, progress)
    count.update(result, merged=merged)
    left = catalog.conn.execute("SELECT COUNT(*) FROM photos WHERE event = ?",
                                (old,)).fetchone()[0]
    if not left:
        cover = catalog.conn.execute("SELECT cover_file FROM events WHERE name = ?",
                                     (old,)).fetchone()
        if merged and cover and cover[0] and not _POSTER.match(cover[0]):
            (cover_folder(catalog) / cover[0]).unlink(missing_ok=True)  # non serve più
        with catalog.conn:
            catalog.conn.execute("DELETE FROM events WHERE name = ?", (old,))
        count["renamed"] = True
    return count


def drop_empty_events(catalog: core.Catalog) -> list[str]:
    """Cancella dall'elenco gli eventi rimasti senza foto (dopo un ricalcolo, uno
    spostamento): occupano il nome e costringono il nuovo evento ad aggiungere la data."""
    _event_table(catalog)
    empty = [r[0] for r in catalog.conn.execute(
        "SELECT name FROM events e WHERE NOT EXISTS "
        "(SELECT 1 FROM photos p WHERE p.event = e.name)")]
    for name in empty:
        delete_event(catalog, name)
    return empty


# Date nei nomi delle cartelle: 2023-08-12, 2023_08, 20230812, 12.08.2023, 2023…
_FOLDER_DATE = re.compile(
    r"(?<!\d)(?:(?:19|20)\d{2}[-_. ]?[01]\d(?:[-_. ]?[0-3]\d)?"
    r"|[0-3]?\d[-_.][01]?\d[-_.](?:19|20)?\d{2}"
    r"|(?:19|20)\d{2})(?!\d)")
# Date in parole: «5 luglio», «agosto», «12 March», «Sept».
_MONTHS = (r"gennaio|febbraio|marzo|aprile|maggio|giugno|luglio|agosto|settembre|ottobre|"
           r"novembre|dicembre|january|february|march|april|may|june|july|august|"
           r"september|october|november|december")
# Le abbreviazioni sono anche parole («Mar Morto»): sono date solo vicino a un numero.
_SHORT = r"gen|feb|mar|apr|mag|giu|lug|ago|set|ott|nov|dic|jan|jun|jul|aug|sep|sept|oct|dec"
_WORD_DATE = re.compile(
    rf"(?<![^\W\d_])(?:(?:(?<!\d)[0-3]?\d\s*)?(?:{_MONTHS})"
    rf"|(?<!\d)[0-3]?\d\s*(?:{_SHORT})|(?:{_SHORT})(?=\s*(?:19|20)?\d\d))(?![^\W\d_])",
    re.IGNORECASE)
# Cartelle di fotocamere, telefoni e programmi: non dicono niente dell'evento.
_GENERIC_FOLDER = re.compile(
    r"^(?:dcim|\d{3}[a-z_]*|camera|camera roll|rullino|foto|photos?|pictures?|immagini|"
    r"images?|img|download[s]?|screenshots?|desktop|documents?|whatsapp.*|"
    r"telegram.*|new folder|nuova cartella|untitled.*|senza titolo.*|misc|varie|"
    r"iphone.*|ipad.*|android|phone|telefono|cellulare|camera uploads|caricamenti.*|"
    r"google (?:photos|foto)|icloud.*|\..*|img ?\d+|internal storage|cartella senza nome|"
    r"facebook|chatgpt|wallpaper|pins?|files|originals?|originali|restored|scartate|fatte|"
    r"[a-z0-9]|onedrive|dropbox|takeout|backup.*|export.*|"
    r"nuovo album|[@#].*|recycle.*|foto ?cell.*|cell(?:ulare)? .*|"
    r"\d+)$", re.IGNORECASE)


def event_from_folder(name: str) -> str:
    """Il nome dell'evento da quello di una cartella, senza date e separatori:
    «2023-08 Vacanze Sardegna» -> «Vacanze Sardegna». Vuoto se non dice niente."""
    text = _FOLDER_DATE.sub(" ", _WORD_DATE.sub(" ", name or ""))
    text = re.sub(r"[_]+", " ", text)
    text = re.sub(r"\s+", " ", text).strip(" -–—_.,;:()[]")
    text = text.strip()
    if not text or _GENERIC_FOLDER.match(text) or not re.search(r"[^\W\d_]", text):
        return ""
    return text


def set_event(catalog: core.Catalog, ids: list[int], event: str,
              progress: Progress = None) -> dict:
    """Assegna l'evento (vuoto: lo toglie) alle foto indicate e le sposta nella cartella
    corrispondente: 2025/2025-07-15… passa da 2025 a 2025/Concerto.

    Ritorna i conteggi changed, failed, e in `errors` i motivi dei primi errori.
    """
    root = root_of(catalog)
    event = add_event(catalog, event) if event.strip() else ""
    count = {"changed": 0, "failed": 0, "errors": []}
    for i, row_id in enumerate(ids, 1):
        row = catalog.row(row_id)
        if row is None or (row["event"] or "") == event:
            continue
        if progress and progress(i, len(ids), row["file_name"]) is False:
            break
        try:
            old = Path(row["src_path"]).parent.relative_to(root).as_posix()
            year = core.event_year(row["date_taken"], row["date_source"], event)
            _move_photo(catalog, root, row,
                        core.event_folder(old, row["event"] or "", event, year), event)
            count["changed"] += 1
        except Exception as exc:
            count["failed"] += 1
            if len(count["errors"]) < 5:
                count["errors"].append(f"{row['file_name']}: {exc}")
            applogger.warning(_("Event not set for {0}: {1}").format(row["src_path"], exc))
    return count


def _move_photo(catalog: core.Catalog, root: Path, row, folder: str, event: str) -> None:
    """Sposta la foto nella cartella (relativa alla libreria) e segna evento e percorso;
    se il catalogo non si aggiorna, il file torna dov'era."""
    path = Path(row["src_path"])
    target = path
    if folder != path.parent.relative_to(root).as_posix():
        (root / folder).mkdir(parents=True, exist_ok=True)
        target = core.unique_path(root / folder / path.name)
        shutil.move(path, target)
    try:
        with catalog.conn:
            catalog.conn.execute(
                "UPDATE photos SET event=?, dest_folder=?, src_path=?, file_name=? WHERE id=?",
                (event or None, folder, str(target), target.name, row["id"]))
    except BaseException:
        if target != path:
            shutil.move(target, path)
        raise
    if target != path:
        try:
            path.parent.rmdir()  # solo se è rimasta vuota
        except OSError:
            pass
