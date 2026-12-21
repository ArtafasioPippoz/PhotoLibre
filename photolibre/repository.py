"""Il repository: una cartella con le foto, ordinate per data, e il suo database.

Si importa da una cartella esterna (i file identici non entrano due volte), tutte le
analisi lavorano sulle copie del repository, e la pulizia toglie foto dal database
lasciando nella tabella `removed` quanto serve per annullare.
"""
from __future__ import annotations

import base64
import datetime as dt
import hashlib
import json
import os
import re
import shutil
import sqlite3
import unicodedata
from pathlib import Path
from typing import Callable

from photolibre import core, i18n
from photolibre.i18n import _
from photolibre.logger import applogger

FOLDER = ".photolibre"
DATABASE = "repository.sqlite"
TRASH = "trash"
# Dove vanno i file tolti (preferenza «removal» → «mode»).
REMOVE_LIBRARY = "library"  # nel cestino della libreria (FOLDER/TRASH/<rimozione>/…)
REMOVE_SYSTEM = "system"    # nel Cestino del sistema (Finder, Cestino di Windows…)
REMOVE_DELETE = "delete"    # cancellati: solo se l'originale c'è ancora, identico
REMOVE_MODES = (REMOVE_LIBRARY, REMOVE_SYSTEM, REMOVE_DELETE)


def removal_mode(value) -> str:
    """La modalità da una preferenza: anche il vecchio sì/no «trash» (True = cestino
    della libreria, False = cancella)."""
    if value in REMOVE_MODES:
        return value
    return REMOVE_LIBRARY if value in (True, None) else REMOVE_DELETE


def to_system_trash(path: Path) -> Path:
    """Sposta il file nel Cestino del sistema e ritorna dove è finito."""
    from PySide6.QtCore import QFile  # solo qui: il resto del modulo non dipende da Qt
    moved = QFile(str(path))
    if not moved.moveToTrash():
        raise OSError(_("cannot move {0} to the system trash").format(path))
    return Path(moved.fileName())
BATCH = 25  # foto lette prima di copiarle: piccolo, così le importate salgono presto

Progress = Callable[[int, int, str], "bool | None"] | None


def database(root: Path) -> Path:
    return Path(root) / FOLDER / DATABASE


def root_of(catalog: core.Catalog) -> Path:
    return catalog.db_path.parent.parent


def open_repository(root: Path) -> core.Catalog:
    """Apre (o crea) il database della cartella. Se la cartella è stata spostata o
    rinominata, i percorsi salvati la seguono."""
    catalog = core.Catalog(database(root))
    _follow_folder(catalog, Path(root))
    _fill_discarded(catalog)
    _event_table(catalog)
    return catalog


def _follow_folder(catalog: core.Catalog, root: Path) -> None:
    found = catalog.conn.execute("SELECT value FROM meta WHERE key='root'").fetchone()
    old = found[0] if found else None
    if old == str(root):
        return  # niente da scrivere: a ogni avvio un salvataggio sul disco esterno costa secondi
    with catalog.conn:
        if old:
            prefix = old.rstrip(os.sep) + os.sep
            catalog.conn.execute(
                "UPDATE photos SET src_path = ? || substr(src_path, ?), src_dir = ? "
                "WHERE substr(src_path, 1, ?) = ?",
                (str(root).rstrip(os.sep) + os.sep, len(prefix) + 1, str(root),
                 len(prefix), prefix))
        catalog.conn.execute("INSERT OR REPLACE INTO meta (key, value) VALUES ('root', ?)",
                             (str(root),))


def file_hash(path: Path) -> str:
    digest = hashlib.sha256()
    with open(path, "rb") as stream:
        while chunk := stream.read(1 << 20):
            digest.update(chunk)
    return digest.hexdigest()


# ----------------------------------------------------------------------
# Importazione
# ----------------------------------------------------------------------

def import_photos(catalog: core.Catalog, source: Path, layout: str, template: str,
                  undated_mode: str, progress: Progress = None,
                  count: dict | None = None, since: dt.datetime | None = None) -> dict:
    """Copia nel repository le foto di `source` che non ci sono già.

    I file identici (stesso contenuto) non entrano due volte. Quelli che somigliano a
    una foto scartata in precedenza (vedi `discarded_match`) non si importano: sono in
    `discarded`, e l'utente sceglie poi che cosa farne. Le copie sono byte per byte;
    la sorgente non si tocca. Se progress ritorna False si ferma, e quanto copiato resta.

    Con `since` le foto scattate prima di quel momento restano fuori (contate in
    `older`). Se l'importazione arriva in fondo, la data della foto più recente della
    cartella si ricorda (vedi `newest_imported`).

    Ritorna i conteggi found, imported, duplicates, removed, failed, older, e in `discarded`
    l'elenco delle foto già scartate trovate (vedi `discarded_match`). Se si passa
    `count`, i conteggi si aggiornano lì mentre si importa.
    """
    root = root_of(catalog)  # com'è scritto: i percorsi salvati devono cominciare così
    files = core.find_images(Path(source), progress, skip=root)  # mai il repository in sé
    count = _import_files(catalog, files, layout, template, undated_mode, progress,
                          count=count, since=since)
    # Se interrotta non si ricorda: le foto più vecchie non ancora copiate resterebbero fuori.
    if count["newest"] and not count["stopped"]:
        _remember_newest(catalog, Path(source), count["newest"])
    return count


def newest_imported(catalog: core.Catalog, source: Path) -> dt.datetime | None:
    """La data della foto più recente vista importando da `source`, se già fatto."""
    found = catalog.conn.execute("SELECT value FROM meta WHERE key=?",
                                 (f"newest:{source}",)).fetchone()
    return dt.datetime.fromisoformat(found[0]) if found else None


def _remember_newest(catalog: core.Catalog, source: Path, newest: dt.datetime) -> None:
    newest = max(newest, newest_imported(catalog, source) or newest)
    with catalog.conn:
        catalog.conn.execute("INSERT OR REPLACE INTO meta (key, value) VALUES (?, ?)",
                             (f"newest:{source}", newest.isoformat()))


def import_files(catalog: core.Catalog, files: list[Path], layout: str, template: str,
                 undated_mode: str, rating: str | None = None,
                 progress: Progress = None) -> dict:
    """Importa proprio questi file, anche se erano stati scartati (scelta dell'utente);
    i doppioni esatti di foto già nella libreria restano fuori. `rating` è il voto da
    dare alle foto importate (per esempio «rivedi»)."""
    return _import_files(catalog, [Path(f) for f in files], layout, template,
                         undated_mode, progress, check_discarded=False, rating=rating)


def _import_files(catalog: core.Catalog, files: list[Path], layout: str, template: str,
                  undated_mode: str, progress: Progress = None,
                  check_discarded: bool = True, rating: str | None = None,
                  count: dict | None = None, since: dt.datetime | None = None) -> dict:
    root = root_of(catalog)
    count = {} if count is None else count
    count.update(found=len(files), imported=0, duplicates=0, removed=0, failed=0,
                 older=0, waiting=0, discarded=[], newest=None, stopped=False)
    # sha -> data di scatto (solo se letta dall'EXIF) delle foto già nella libreria
    present = {r[0]: r[1] if r[2] == "EXIF" else None for r in catalog.conn.execute(
        "SELECT sha256, date_taken, date_source FROM photos WHERE sha256 IS NOT NULL")}
    now = dt.datetime.now()
    failed_date: dt.datetime | None = None  # la più vecchia tra le foto non copiate

    def seen(taken, from_exif: bool = True) -> None:
        """La più recente: solo date EXIF e non future (la data di un file copiato oggi
        lascerebbe fuori, la volta dopo, foto mai importate)."""
        if not taken or not from_exif:
            return
        if isinstance(taken, str):
            taken = dt.datetime.fromisoformat(taken)
        if taken <= now and (count["newest"] is None or taken > count["newest"]):
            count["newest"] = taken
    # Tolte senza che l'utente le scartasse (file mancanti): non tornano da sole.
    removed = {r[0] for r in catalog.conn.execute(
        "SELECT sha256 FROM removed WHERE sha256 IS NOT NULL")} if check_discarded else set()
    known = DiscardedIndex(catalog) if check_discarded else None
    counters: dict[str, int] = {}
    pending: list[tuple[core.Photo, str]] = []
    read = 0  # file della sorgente già letti
    stopped = False

    def go_on(name: str) -> bool:
        nonlocal stopped
        if not stopped and progress and progress(read, len(files), name) is False:
            stopped = True
        return not stopped

    def flush() -> None:
        nonlocal failed_date
        core.geocode([photo for photo, _sha in pending])
        pending.sort(key=lambda item: (item[0].date_taken, item[0].file_name))
        for photo, sha in pending:
            if stopped:  # il resto si importa la prossima volta
                break
            count["waiting"] -= 1
            try:
                _store(catalog, root, photo, sha, layout, template, undated_mode,
                       counters, len(files), rating)
                count["imported"] += 1
            except Exception as exc:  # disco pieno, file illeggibile
                present.pop(sha, None)
                failed_date = min(failed_date or photo.date_taken, photo.date_taken)
                count["failed"] += 1
                applogger.warning(_("Not imported {0}: {1}").format(photo.src_path, exc))
            go_on(photo.file_name)  # dopo il conteggio, così la riga lo mostra già
        pending.clear()

    try:
        for read, path in enumerate(files, 1):
            if stopped:
                break
            try:
                photo = core.read_photo(path) if since else None
                if photo and photo.date_taken < since:  # nemmeno si legge il contenuto
                    count["older"] += 1
                    go_on(path.name)
                    continue
                sha = file_hash(path)
                if sha in present:
                    count["duplicates"] += 1
                    seen(present[sha])
                else:
                    photo = photo or core.read_photo(path)
                    seen(photo.date_taken, photo.date_source == "EXIF")
                    found = known.match(photo, sha) if known else None
                    if found:
                        count["discarded"].append(found)
                    elif sha in removed:
                        count["removed"] += 1
                    else:
                        pending.append((photo, sha))
                        count["waiting"] += 1
                        present[sha] = None
            except Exception as exc:
                count["failed"] += 1
                applogger.warning(_("Skipped {0}: {1}").format(path, exc))
            go_on(path.name)  # dopo aver deciso del file: i conteggi sono già aggiornati
            if len(pending) >= BATCH:
                flush()
    finally:
        flush()
    # Una foto non copiata si deve poter riprendere: la data ricordata non la supera.
    if failed_date and count["newest"]:
        count["newest"] = min(count["newest"], failed_date)
    count["stopped"] = stopped
    return count


def _store(catalog: core.Catalog, root: Path, photo: core.Photo, sha: str, layout: str,
           template: str, undated_mode: str, counters: dict[str, int],
           total: int, rating: str | None = None) -> None:
    origin = photo.src_path
    undated = photo.date_source != "EXIF"

    def plan(counter: int) -> tuple[str, str]:
        return core.plan_destination(
            photo.date_taken, origin.suffix, photo.city, layout, template, counter,
            total, origin.stem, undated, undated_mode)

    folder = plan(0)[0]
    if folder not in counters:
        counters[folder] = catalog.conn.execute(
            "SELECT COUNT(*) FROM photos WHERE dest_folder=?", (folder,)).fetchone()[0]
    counters[folder] += 1
    name = plan(counters[folder])[1]
    (root / folder).mkdir(parents=True, exist_ok=True)
    target = core.unique_path(root / folder / name)
    try:
        shutil.copy2(origin, target)
        photo.src_path, photo.file_name = target, target.name
        with catalog.conn:
            catalog.save_photo(photo, root)
            catalog.conn.execute(
                "UPDATE photos SET origin_dir=?, origin_file=?, sha256=?, dest_folder=?, "
                "status='importata', processed_at=?, rating=? WHERE src_path=?",
                (str(origin.parent), origin.name, sha, folder,
                 dt.datetime.now().isoformat(timespec="seconds"), rating, str(target)))
    except BaseException:
        target.unlink(missing_ok=True)  # il nome era libero: è la nostra copia
        raise
    finally:
        photo.src_path = origin


# ----------------------------------------------------------------------
# Foto già scartate
# ----------------------------------------------------------------------

QUARANTINE = _("Quarantine")  # cartella della libreria per le scartate messe da parte


def exif_id(exif: dict | None) -> str | None:
    """Ciò che distingue uno scatto dagli altri dello stesso secondo: ImageUniqueID, o le
    frazioni di secondo. None se la foto non ne ha."""
    exif = exif or {}
    unique = str(exif.get("ImageUniqueID") or "").strip("\x00 ")
    if unique:
        return "uid:" + unique
    subsec = str(exif.get("SubsecTimeOriginal") or "").strip("\x00 ")
    return "sub:" + subsec if subsec else None


def _exif_key(date_taken, date_source, make, model, width, height) -> tuple | None:
    """Data dello scatto (solo se viene dall'EXIF), fotocamera e misure (in qualunque
    verso): una copia ricompressa o rinominata della stessa foto le ha uguali."""
    if date_source != "EXIF" or not date_taken or not (make or model) or not width:
        return None
    if isinstance(date_taken, dt.datetime):
        date_taken = date_taken.isoformat(sep=" ")
    return (str(date_taken), (make or "").strip().lower(), (model or "").strip().lower(),
            tuple(sorted((int(width), int(height or 0)))))


class DiscardedIndex:
    """Le foto scartate, pronte per il confronto con quelle da importare.

    Una foto è già stata scartata se ha: lo stesso contenuto (sha256); oppure lo stesso
    nome e la stessa dimensione del file; oppure la stessa data di scatto EXIF, la stessa
    fotocamera e le stesse misure (e, se entrambe lo hanno, lo stesso ImageUniqueID o le
    stesse frazioni di secondo).
    """

    def __init__(self, catalog: core.Catalog):
        self.by_sha: dict[str, sqlite3.Row] = {}
        self.by_name: dict[tuple[str, int], sqlite3.Row] = {}
        self.by_exif: dict[tuple, list[sqlite3.Row]] = {}
        for row in catalog.conn.execute("SELECT * FROM discarded ORDER BY id"):
            if row["sha256"]:
                self.by_sha[row["sha256"]] = row
            if row["size_bytes"]:
                for name in {row["origin_file"], row["file_name"]} - {None, ""}:
                    self.by_name[(name.lower(), row["size_bytes"])] = row
            key = _exif_key(row["date_taken"], row["date_source"], row["camera_make"],
                            row["camera_model"], row["width"], row["height"])
            if key:
                self.by_exif.setdefault(key, []).append(row)

    def __bool__(self) -> bool:
        return bool(self.by_sha or self.by_name or self.by_exif)

    def match(self, photo: core.Photo, sha: str | None) -> dict | None:
        """La foto scartata a cui somiglia `photo`, come dizionario per l'interfaccia:
        path, match ("content", "name_size", "exif"), file_name, discarded_at, reason,
        origin. None se non ne somiglia nessuna."""
        found, how = None, None
        if sha and sha in self.by_sha:
            found, how = self.by_sha[sha], "content"
        if found is None:
            found = self.by_name.get((photo.file_name.lower(), photo.size_bytes))
            how = "name_size" if found is not None else None
        if found is None:
            key = _exif_key(photo.date_taken, photo.date_source, photo.camera_make,
                            photo.camera_model, photo.width, photo.height)
            mine = exif_id(photo.exif)
            for row in self.by_exif.get(key, []) if key else []:
                if mine is None or row["exif_id"] is None or row["exif_id"] == mine:
                    found, how = row, "exif"
                    break
        if found is None:
            return None
        origin = Path(found["origin_dir"] or "") / (found["origin_file"] or "")
        return {"path": str(photo.src_path), "match": how, "file_name": found["file_name"],
                "discarded_at": found["discarded_at"], "reason": found["reason"],
                "origin": str(origin) if found["origin_file"] else None}


def _discard(catalog: core.Catalog, row, batch: str, reason: str, relative: str,
             removed_id: int | None, when: str | None = None) -> None:
    """Segna la foto `row` (riga di photos) tra quelle scartate."""
    try:
        exif = json.loads(row["exif_json"] or "{}")
    except (TypeError, ValueError):
        exif = {}
    _insert(catalog, "discarded", {
        "removed_id": removed_id, "batch": batch,
        "discarded_at": when or dt.datetime.now().isoformat(sep=" ", timespec="seconds"),
        "reason": reason, "file_name": row["file_name"], "rel_path": relative,
        "origin_dir": row["origin_dir"], "origin_file": row["origin_file"],
        "size_bytes": row["size_bytes"], "sha256": row["sha256"],
        "width": row["width"], "height": row["height"], "date_taken": row["date_taken"],
        "date_source": row["date_source"], "camera_make": row["camera_make"],
        "camera_model": row["camera_model"], "exif_id": exif_id(exif)})


def _fill_discarded(catalog: core.Catalog) -> None:
    """Una volta sola: le foto tolte prima che esistesse la tabella `discarded` (quelle
    ancora annullabili) entrano anche lì."""
    if catalog.conn.execute("SELECT 1 FROM meta WHERE key='discarded_filled'").fetchone():
        return
    with catalog.conn:
        for record in catalog.conn.execute(
                "SELECT * FROM removed "
                "WHERE COALESCE(reason, '') NOT IN ('assente', 'sostituita') AND id NOT IN "
                "(SELECT removed_id FROM discarded WHERE removed_id IS NOT NULL)").fetchall():
            try:
                photo = _decode(json.loads(record["data"])["photo"])
            except (TypeError, ValueError, KeyError):
                continue
            photo.update(origin_dir=record["origin_dir"], origin_file=record["origin_file"],
                         sha256=record["sha256"])
            photo.setdefault("file_name", Path(record["rel_path"]).name)
            _discard(catalog, _Row(photo), record["batch"], record["reason"],
                     record["rel_path"], record["id"], record["removed_at"])
        catalog.conn.execute(
            "INSERT OR REPLACE INTO meta (key, value) VALUES ('discarded_filled', '1')")


class _Row(dict):
    """Un dizionario che si legge come una riga: le colonne mancanti valgono None."""

    def __getitem__(self, key):
        return self.get(key)


def set_aside(catalog: core.Catalog, files: list[str | Path],
              progress: Progress = None) -> dict:
    """Copia i file nella cartella di quarantena della libreria, senza metterli nel
    catalogo: l'utente li guarda con calma. La sorgente non si tocca.

    Ritorna: folder, copied, failed.
    """
    folder = root_of(catalog) / QUARANTINE
    count = {"folder": str(folder), "copied": 0, "failed": 0}
    for i, name in enumerate(files, 1):
        path = Path(name)
        if progress and progress(i, len(files), path.name) is False:
            break
        try:
            folder.mkdir(parents=True, exist_ok=True)
            target = core.unique_path(folder / path.name)
            shutil.copy2(path, target)
            count["copied"] += 1
        except OSError as exc:
            count["failed"] += 1
            applogger.warning(_("Not copied {0}: {1}").format(path, exc))
    return count


# ----------------------------------------------------------------------
# Foto assenti
# ----------------------------------------------------------------------

def absent_ids(rows) -> list[int]:
    """Le foto il cui file manca, è vuoto o ha un'altra dimensione: di solito una copia
    non riuscita (per esempio file che erano solo su iCloud)."""
    found = []
    for row in rows:
        try:
            size = os.stat(row["src_path"]).st_size
        except OSError:
            size = -1
        if size <= 0 or (row["size_bytes"] and size != row["size_bytes"]):
            found.append(row["id"])
    return found


def fix_absent(catalog: core.Catalog, ids: list[int], progress: Progress = None) -> dict:
    """Ricopia ogni foto assente dalla cartella di provenienza, se l'originale c'è ed è
    identico; le altre si tolgono dalla libreria (con «Annulla» si riprova dall'originale).

    Ritorna i conteggi: recovered, removed, failed.
    """
    root = root_of(catalog)
    batch = dt.datetime.now().strftime("%Y%m%d-%H%M%S-%f")
    count = {"recovered": 0, "removed": 0, "failed": 0}
    groups: set[int] = set()
    for i, row_id in enumerate(ids, 1):
        row = catalog.row(row_id)
        if row is None:
            continue
        if progress and progress(i, len(ids), row["file_name"]) is False:
            break
        path = Path(row["src_path"])
        origin = Path(row["origin_dir"] or "") / (row["origin_file"] or "")
        try:
            if row["origin_file"] and origin.is_file():
                path.parent.mkdir(parents=True, exist_ok=True)
                partial = path.with_name("." + path.name + ".copia")
                shutil.copy2(origin, partial)
                if file_hash(partial) == row["sha256"]:
                    os.replace(partial, path)  # il posto e i dati restano quelli di prima
                    count["recovered"] += 1
                    continue
                partial.unlink(missing_ok=True)
            with catalog.conn:
                _record(catalog, row, batch, "assente", str(path.relative_to(root)), None)
            path.unlink(missing_ok=True)
            if row["dup_group"] is not None:
                groups.add(row["dup_group"])
            count["removed"] += 1
        except Exception as exc:
            count["failed"] += 1
            applogger.warning(_("Not repaired {0}: {1}").format(path, exc))
    _repair_groups(catalog, groups)
    return count


# ----------------------------------------------------------------------
# Controllo del database
# ----------------------------------------------------------------------

def vacuum(catalog: core.Catalog) -> int:
    """Compatta il database (VACUUM) e svuota il WAL. Ritorna i byte liberati."""
    def size() -> int:
        files = (catalog.db_path, Path(f"{catalog.db_path}-wal"))
        return sum(f.stat().st_size for f in files if f.exists())

    catalog.commit()
    before = size()
    catalog.conn.execute("VACUUM")
    catalog.conn.execute("PRAGMA wal_checkpoint(TRUNCATE)").fetchall()
    return max(0, before - size())


def _same_name(name: str) -> str:
    """Un nome di file o un percorso da confrontare: il Mac scrive gli accenti in due
    modi diversi."""
    return unicodedata.normalize("NFC", name)


def _unlisted_images(catalog: core.Catalog, root: Path, rows: list,
                     progress: Progress) -> list[Path] | None:
    """Le immagini nella cartella della libreria che il catalogo non ha; None se fermata.
    Restano fuori le cartelle nascoste (con il cestino) e la quarantena."""
    files = core.find_images(root, progress)
    if progress and progress(0, 0, "") is False:
        return None
    listed = {_same_name(r["src_path"]) for r in rows}
    aside = {"Quarantine", "Quarantena", QUARANTINE}
    found = []
    for path in files:
        parts = path.relative_to(root).parts
        if (_same_name(str(path)) not in listed and parts[0] not in aside
                and not any(part.startswith(".") for part in parts)):
            found.append(path)
    if found:  # lo stesso file scritto in altro modo (maiuscole) non è nuovo
        on_disk = {_same_name(str(p)) for p in files}
        known = set()
        for row in rows:
            if _same_name(row["src_path"]) not in on_disk:
                try:
                    info = os.stat(row["src_path"])
                    known.add((info.st_dev, info.st_ino))
                except OSError:
                    pass
        if known:
            found = [p for p in found
                     if (p.stat().st_dev, p.stat().st_ino) not in known]
    return found


def _match_moved(catalog: core.Catalog, missing: list, new: list[Path],
                 progress: Progress) -> dict[int, Path]:
    """Quali foto mancanti sono tra i file nuovi (spostate o rinominate): id -> file.
    Prima per contenuto (sha256); per le foto senza impronta, per nome e dimensione o,
    se ce n'è una sola, per data di scatto, fotocamera e misure."""
    by_size: dict[int, list[Path]] = {}
    for path in new:
        by_size.setdefault(path.stat().st_size, []).append(path)
    shas = {r[0]: r[1] for r in catalog.conn.execute(
        "SELECT p.id, v.sha256 FROM photos p JOIN visual v ON v.photo_id = p.id "
        "WHERE v.sha256 IS NOT NULL AND v.sha_size = p.size_bytes")}
    hashes: dict[Path, str] = {}
    matched: dict[int, Path] = {}
    taken: set[Path] = set()

    def free(row) -> list[Path]:
        return [p for p in by_size.get(row["size_bytes"] or -1, []) if p not in taken]

    def same_file_name(row, path: Path) -> bool:
        return _same_name(path.name).casefold() == _same_name(row["file_name"]).casefold()

    def take(row, path: Path) -> None:
        matched[row["id"]] = path
        taken.add(path)

    unsigned = []
    for i, row in enumerate(missing, 1):
        if progress and progress(i, len(missing), row["file_name"]) is False:
            return matched
        sha = row["sha256"] or shas.get(row["id"])
        if not sha:
            unsigned.append(row)
            continue
        for path in sorted(free(row), key=lambda p: not same_file_name(row, p)):
            try:
                if path not in hashes:
                    hashes[path] = file_hash(path)
            except OSError:
                continue
            if hashes[path] == sha:
                take(row, path)
                break
    for row in unsigned:
        likely = []
        for path in free(row):
            try:
                photo = core.read_photo(path)
            except Exception:
                continue
            exif = row["date_source"] == "EXIF"
            same_shot = (exif and photo.date_source == "EXIF"
                         and photo.date_taken.isoformat(sep=" ") == row["date_taken"]
                         and photo.camera_model == row["camera_model"]
                         and (photo.width, photo.height) == (row["width"], row["height"]))
            if same_file_name(row, path) and (same_shot or not exif):
                likely = [path]
                break
            if same_shot:
                likely.append(path)
        if len(likely) == 1:
            take(row, likely[0])
    return matched


def check_database(catalog: core.Catalog, progress: Progress = None) -> dict:
    """Compatta il database e lo confronta con la cartella della libreria: le foto
    spostate cambiano percorso (voti, volti ed eventi restano), quelle nuove entrano
    dove sono. Nessun file viene toccato.

    Ritorna: freed (byte), moved, added, failed, missing (id delle foto il cui file non
    c'è più: restano nel catalogo, decide l'utente), changed (file vuoti o di altra
    dimensione), stopped.
    """
    root = root_of(catalog)
    count = {"freed": 0, "moved": 0, "added": 0, "failed": 0, "missing": [],
             "changed": 0, "stopped": False}
    try:
        count["freed"] = vacuum(catalog)
    except sqlite3.OperationalError as exc:  # catalogo occupato: il resto si fa lo stesso
        applogger.warning(exc)
    rows = catalog.conn.execute(
        "SELECT id, src_path, file_name, size_bytes, width, height, date_taken, "
        "date_source, camera_model, sha256 FROM photos").fetchall()
    missing = []
    for row in rows:
        try:
            size = os.stat(row["src_path"]).st_size
        except (FileNotFoundError, NotADirectoryError):
            path = Path(row["src_path"])
            if not path.with_name(f".{path.name}.icloud").exists():  # solo nel cloud
                missing.append(row)
            continue
        except OSError:
            continue  # non leggibile ora: non vuol dire che non ci sia più
        if size <= 0 or (row["size_bytes"] and size != row["size_bytes"]):
            count["changed"] += 1
    new = _unlisted_images(catalog, root, rows, progress)
    if new is None:
        count["stopped"] = True
        return count
    moved = _match_moved(catalog, missing, new, progress)
    for row_id, path in moved.items():
        with catalog.conn:
            catalog.conn.execute(
                "UPDATE photos SET src_path=?, src_dir=?, file_name=?, dest_folder=? "
                "WHERE id=?", (str(path), str(root), path.name,
                               path.parent.relative_to(root).as_posix(), row_id))
        count["moved"] += 1
    count["missing"] = [r["id"] for r in missing if r["id"] not in moved]
    taken = set(moved.values())
    new = [p for p in new if p not in taken]
    for start in range(0, len(new), BATCH):
        photos = []
        for i, path in enumerate(new[start:start + BATCH], start + 1):
            if progress and progress(i, len(new), path.name) is False:
                count["stopped"] = True
                break
            try:
                photos.append((core.read_photo(path), file_hash(path)))
            except Exception as exc:
                count["failed"] += 1
                applogger.warning(_("Skipped {0}: {1}").format(path, exc))
        core.geocode([photo for photo, _sha in photos])
        with catalog.conn:
            for photo, sha in photos:
                catalog.save_photo(photo, root)
                catalog.conn.execute(
                    "UPDATE photos SET sha256=?, dest_folder=?, status='importata', "
                    "processed_at=? WHERE src_path=?",
                    (sha, photo.src_path.parent.relative_to(root).as_posix(),
                     dt.datetime.now().isoformat(timespec="seconds"), str(photo.src_path)))
                count["added"] += 1
        if count["stopped"]:
            break
    return count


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


# ----------------------------------------------------------------------
# Rimozione e annullamento
# ----------------------------------------------------------------------

def candidates(catalog: core.Catalog, bad: bool, duplicates: bool, similar: bool,
               low: bool, limit: int, exact: bool = False, rows=None) -> dict[int, str]:
    """Le foto che le caselle scelte toglierebbero: id -> motivo.

    exact: tra i doppioni solo i file identici al 100% (stessi byte), non le copie
    ridotte o ritoccate. Una foto con voto «bella» non si propone mai per doppioni o qualità.
    `rows`: le righe già lette (quelle della libreria), per non rileggerle.
    """
    include = core.Include(not bad, not duplicates, not low, limit, not similar)
    found = {}
    for row in catalog.rows(root_of(catalog)) if rows is None else rows:
        reason = core.left_reason(row, include)
        if exact and reason == "doppione" and row["dup_kind"] != "identica":
            continue
        if reason and reason != "escluse":
            found[row["id"]] = reason
    return found


def _encode(row) -> dict | None:
    if row is None:
        return None
    return {key: {"b64": base64.b64encode(value).decode()} if isinstance(value, bytes)
            else value for key, value in dict(row).items()}


def _decode(data: dict) -> dict:
    return {key: base64.b64decode(value["b64"]) if isinstance(value, dict) else value
            for key, value in data.items()}


_IDENTIFIER = re.compile(r"[A-Za-z_][A-Za-z0-9_]*\Z")


def _identifier(name: str) -> str:
    """Un nome di tabella o colonna da mettere in una SQL: solo lettere, cifre e _."""
    if not _IDENTIFIER.match(name):
        raise ValueError(f"nome non valido nel database: {name!r}")
    return name


def _assignments(values: dict) -> str:
    """'colonna=?, ...' per una UPDATE, con i nomi di colonna controllati."""
    return ", ".join(f"{_identifier(key)}=?" for key in values)


def _insert(catalog: core.Catalog, table: str, values: dict) -> int:
    table = _identifier(table)
    known = {r[1] for r in catalog.conn.execute(f"PRAGMA table_info({table})")}
    values = {key: value for key, value in values.items() if key in known}
    columns = ", ".join(_identifier(key) for key in values)
    return catalog.conn.execute(
        f"INSERT INTO {table} ({columns}) VALUES ({', '.join('?' * len(values))})",
        list(values.values())).lastrowid


def remove_photos(catalog: core.Catalog, reasons: dict[int, str], mode: str | bool,
                  progress: Progress = None) -> dict:
    """Toglie le foto dal database, segnandole in `removed` per poterle recuperare.

    mode (vedi REMOVE_MODES; True/False come la vecchia scelta «cestino»):
      - REMOVE_LIBRARY: il file va nel cestino del repository;
      - REMOVE_SYSTEM: il file va nel Cestino del sistema; in `removed` resta il percorso
        lì dentro, così «Annulla» lo riprende finché il Cestino non si svuota;
      - REMOVE_DELETE: il file si cancella, ma solo se l'originale nella cartella di
        provenienza c'è ancora ed è identico: senza, la foto resta dov'è (sarebbe persa
        per sempre).

    Un doppione (o scatto simile) si toglie solo se la foto da tenere del suo gruppo
    c'è ancora, intera, e non sta per essere tolta anche lei; per i file identici si
    controlla anche che abbia ancora gli stessi byte. Altrimenti resta (no_keeper).

    Ritorna i conteggi: removed, no_origin, no_keeper, failed.
    """
    mode = removal_mode(mode)
    root = root_of(catalog)
    batch = dt.datetime.now().strftime("%Y%m%d-%H%M%S-%f")
    count = {"removed": 0, "no_origin": 0, "no_keeper": 0, "failed": 0}
    groups: set[int] = set()
    keepers: dict[int, tuple] = {}  # gruppo -> (riga da tenere o None, sha letto o None)

    def keeper_ok(row) -> bool:
        group = row["dup_group"]
        if group not in keepers:
            keep = catalog.conn.execute(
                "SELECT * FROM photos WHERE dup_group=? AND dup_keep=1", (group,)).fetchone()
            keepers[group] = (keep, None)
        keep, sha = keepers[group]
        if keep is None or keep["id"] in reasons:
            return False
        path = Path(keep["src_path"])
        try:
            size = path.stat().st_size
        except OSError:
            return False
        if not size or size != keep["size_bytes"]:
            return False
        if row["dup_kind"] == "identica":
            if sha is None:
                sha = file_hash(path)
                keepers[group] = (keep, sha)
            return sha == row["sha256"]
        return True

    for i, (row_id, reason) in enumerate(reasons.items(), 1):
        row = catalog.row(row_id)
        if row is None:
            continue
        if progress and progress(i, len(reasons), row["file_name"]) is False:
            break
        try:
            if (reason in ("doppione", "simile") and row["dup_group"] is not None
                    and not row["dup_keep"] and not keeper_ok(row)):
                count["no_keeper"] += 1
                continue
            path = Path(row["src_path"])
            relative = str(path.relative_to(root))
            trash = None  # dove resta il file, rispetto alla libreria (o assoluto)
            if mode == REMOVE_DELETE:
                origin = Path(row["origin_dir"] or "") / (row["origin_file"] or "")
                if not (row["origin_file"] and origin.is_file()
                        and file_hash(origin) == row["sha256"]):
                    count["no_origin"] += 1
                    continue
            elif path.exists() and mode == REMOVE_SYSTEM:
                trash = str(to_system_trash(path))  # assoluto: root / trash lo ritrova
            elif path.exists():
                kept = root / FOLDER / TRASH / batch / relative
                kept.parent.mkdir(parents=True, exist_ok=True)
                shutil.move(path, kept)
                trash = str(kept.relative_to(root))
            try:
                with catalog.conn:
                    _record(catalog, row, batch, reason, relative, trash, discard=True)
            except BaseException:
                if trash:  # il catalogo non è cambiato: il file torna al suo posto
                    shutil.move(root / trash, path)
                raise
            if mode == REMOVE_DELETE:
                path.unlink(missing_ok=True)
            if row["dup_group"] is not None:
                groups.add(row["dup_group"])
            count["removed"] += 1
        except Exception as exc:
            count["failed"] += 1
            applogger.warning(_("Not removed {0}: {1}").format(row["src_path"], exc))
    _repair_groups(catalog, groups)
    return count


def _record(catalog: core.Catalog, row, batch: str, reason: str, relative: str,
            trash: str | None, discard: bool = False) -> None:
    """Toglie la foto dal database, tenendo in `removed` quanto serve per rimetterla.
    discard: l'ha scartata l'utente, e se torna in un'importazione lo si avvisa."""
    visual = catalog.conn.execute("SELECT * FROM visual WHERE photo_id=?",
                                  (row["id"],)).fetchone()
    faces = catalog.conn.execute("SELECT * FROM faces WHERE photo_id=?",
                                 (row["id"],)).fetchall()
    data = {"photo": _encode(row), "visual": _encode(visual),
            "faces": [_encode(face) for face in faces]}
    removed_id = _insert(catalog, "removed", {
        "batch": batch, "removed_at": dt.datetime.now().isoformat(sep=" ", timespec="seconds"),
        "reason": reason, "rel_path": relative, "trash_path": trash,
        "origin_dir": row["origin_dir"], "origin_file": row["origin_file"],
        "sha256": row["sha256"], "data": json.dumps(data, ensure_ascii=False)})
    if discard:
        _discard(catalog, row, batch, reason, relative, removed_id)
    for table, column in (("faces", "photo_id"), ("visual", "photo_id"), ("photos", "id")):
        catalog.conn.execute(f"DELETE FROM {table} WHERE {column}=?", (row["id"],))


def _repair_groups(catalog: core.Catalog, groups: set[int]) -> None:
    """Un gruppo di doppioni rimasto senza la foto da tenere ne sceglie un'altra; uno
    rimasto con una foto sola si scioglie."""
    with catalog.conn:
        for group in groups:
            members = catalog.conn.execute(
                "SELECT id, dup_keep FROM photos WHERE dup_group=? "
                "ORDER BY rating = ? DESC, quality DESC, size_bytes DESC",
                (group, core.RATE_GOOD)).fetchall()
            if len(members) == 1:
                catalog.conn.execute(
                    "UPDATE photos SET dup_group=NULL, dup_kind=NULL, dup_keep=NULL "
                    "WHERE id=?", (members[0]["id"],))
            elif members and not any(m["dup_keep"] for m in members):
                catalog.conn.execute(
                    "UPDATE photos SET dup_keep=1, dup_kind='da tenere' WHERE id=?",
                    (members[0]["id"],))


def batches(catalog: core.Catalog) -> list:
    """Le rimozioni annullabili, dalla più recente: batch, removed_at, photos, trashed."""
    return catalog.conn.execute(
        "SELECT batch, MIN(removed_at) AS removed_at, COUNT(*) AS photos, "
        "COUNT(trash_path) AS trashed FROM removed GROUP BY batch ORDER BY batch DESC"
    ).fetchall()


def undo(catalog: core.Catalog, batch: str, progress: Progress = None,
         forget: Callable[[str], None] | None = None) -> dict:
    """Rimette nel repository le foto di una rimozione: dal cestino (della libreria o del
    sistema, se non è stato svuotato), oppure ricopiandole dalla cartella di
    provenienza. Quelle non recuperabili restano in elenco.

    Gli originali di una modifica («Modify the current photo») tornano nella loro
    riga al posto del file modificato, che si cancella; `forget` toglie le miniature.

    Ritorna i conteggi: restored, failed; changed: i file con miniature da rifare.
    """
    root = root_of(catalog)
    records = catalog.conn.execute("SELECT * FROM removed WHERE batch=?", (batch,)).fetchall()
    count = {"restored": 0, "failed": 0, "changed": []}
    for i, record in enumerate(records, 1):
        if progress and progress(i, len(records), Path(record["rel_path"]).name) is False:
            break
        try:
            if record["reason"] == REPLACED and _undo_replace(
                    catalog, record, root, count["changed"], forget):
                count["restored"] += 1
                continue
            target = root / record["rel_path"]
            target.parent.mkdir(parents=True, exist_ok=True)
            target = core.unique_path(target)
            kept = root / record["trash_path"] if record["trash_path"] else None
            if kept and kept.is_file():
                shutil.move(kept, target)
            else:
                kept = None
                origin = Path(record["origin_dir"] or "") / (record["origin_file"] or "")
                if not origin.is_file() or file_hash(origin) != record["sha256"]:
                    raise OSError(_("the original {0} is missing or has changed").format(origin))
                shutil.copy2(origin, target)
            try:
                with catalog.conn:
                    _restore(catalog, record, root, target)
            except BaseException:
                if kept:
                    shutil.move(target, kept)
                else:
                    target.unlink(missing_ok=True)
                raise
            count["restored"] += 1
        except Exception as exc:
            count["failed"] += 1
            applogger.warning(_("Not restored {0}: {1}").format(record["rel_path"], exc))
    _drop_empty_folders(root / FOLDER / TRASH)
    return count


def _restore(catalog: core.Catalog, record, root: Path, target: Path) -> None:
    data = json.loads(record["data"])
    photo = _decode(data["photo"])
    old = photo["id"]
    if catalog.row(old) is not None:  # il numero è stato ridato a un'altra foto
        del photo["id"]
    # I gruppi di doppioni sono cambiati nel frattempo: si rifanno con «Trova doppioni».
    photo.update(src_path=str(target), src_dir=str(root), file_name=target.name,
                 dup_group=None, dup_kind=None, dup_keep=None)
    new = _insert(catalog, "photos", photo)
    if data["visual"]:
        catalog.conn.execute("DELETE FROM visual WHERE photo_id=?", (new,))
        _insert(catalog, "visual", {**_decode(data["visual"]), "photo_id": new})
    people = {r[0] for r in catalog.conn.execute("SELECT id FROM people")}
    for face in map(_decode, data["faces"]):
        del face["id"]
        face["photo_id"] = new
        if face["person_id"] not in people:
            face.update(person_id=None, confirmed=0)
        _insert(catalog, "faces", face)
    catalog.conn.execute("DELETE FROM removed WHERE id=?", (record["id"],))
    catalog.conn.execute("DELETE FROM discarded WHERE removed_id=?", (record["id"],))


def _drop_empty_folders(top: Path) -> None:
    for folder, _dirs, _files in os.walk(top, topdown=False):
        try:
            os.rmdir(folder)
        except OSError:
            pass  # non è vuota


# ----------------------------------------------------------------------
# Esportazione: una copia della libreria, o delle foto scelte
# ----------------------------------------------------------------------

def export_name(root: Path, rename_as: str, keep_original: bool) -> str:
    """Il nome della cartella della copia: quello della libreria, o quello scelto."""
    name = Path(root).name if keep_original else rename_as.strip()
    # Solo un nome, mai un percorso: «..» o una barra porterebbero altrove.
    if not name or name in (".", "..") or "/" in name or "\\" in name:
        raise ValueError(_("“{0}” is not a valid folder name.").format(name))
    return name


def export_library(catalog: core.Catalog, destination: Path, name: str,
                   ids: list[int] | None = None, progress: Progress = None) -> dict:
    """Copia la libreria nella cartella `destination`/`name`, che non deve esistere.

    Senza `ids` la copia è una libreria intera, con il suo database: si apre con
    «Apri». Con `ids` si copiano solo quelle foto, nelle stesse sottocartelle.
    La libreria di partenza non si tocca. Se progress ritorna False si ferma.

    Ritorna: target, copied, failed, stopped.
    """
    root = root_of(catalog).resolve()
    target = (Path(destination) / name).resolve()
    if target == root or root in target.parents:
        raise ValueError(_("The copy cannot go inside the library itself."))
    if target.exists():
        raise FileExistsError(_("{0} already exists: choose another name.").format(target))
    if ids is None:
        files = [p for p in root.rglob("*") if p.is_file()
                 and not (p.parent == root / FOLDER and p.name.startswith(DATABASE))]
    else:
        files = []
        for start in range(0, len(ids), 500):
            chunk = ids[start:start + 500]
            files += [Path(r[0]) for r in catalog.conn.execute(
                f"SELECT src_path FROM photos WHERE id IN ({','.join('?' * len(chunk))})",
                chunk)]
    count = {"target": target, "copied": 0, "failed": 0, "stopped": False}
    target.mkdir(parents=True)
    for i, path in enumerate(files, 1):
        if progress and progress(i, len(files), path.name) is False:
            count["stopped"] = True
            break
        try:
            relative = path.resolve().relative_to(root)
            (target / relative).parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(path, target / relative)
            count["copied"] += 1
        except (OSError, ValueError) as exc:  # file mancante, fuori dalla libreria
            count["failed"] += 1
            applogger.warning(_("Not exported {0}: {1}").format(path, exc))
    if ids is None and not count["stopped"]:
        # Il database si copia con sqlite, non come file: è aperto e può avere
        # scritture in sospeso. I percorsi seguono la nuova cartella all'apertura.
        (target / FOLDER).mkdir(exist_ok=True)
        copy = sqlite3.connect(database(target))
        try:
            catalog.conn.backup(copy)
        finally:
            copy.close()
    return count


# ----------------------------------------------------------------------
# Immagini nuove tratte da una foto (Migliora)
# ----------------------------------------------------------------------

def add_derived(catalog: core.Catalog, row, path: Path) -> int:
    """Mette nel catalogo un file creato accanto alla foto `row` (stessa cartella,
    evento e data). Non ha un originale esterno: senza cestino non si cancella."""
    photo = core.read_photo(path)
    if row["date_taken"]:
        try:
            photo.date_taken = dt.datetime.fromisoformat(row["date_taken"])
            photo.date_source = row["date_source"] or photo.date_source
        except (ValueError, IndexError):
            pass
    with catalog.conn:
        catalog.save_photo(photo, root_of(catalog))
        catalog.conn.execute(
            "UPDATE photos SET sha256=?, dest_folder=?, event=?, status='importata', "
            "processed_at=? WHERE src_path=?",
            (file_hash(path), row["dest_folder"], row["event"],
             dt.datetime.now().isoformat(timespec="seconds"), str(path)))
    return catalog.conn.execute("SELECT id FROM photos WHERE src_path=?",
                                (str(path),)).fetchone()[0]


def discard_derived(catalog: core.Catalog, row_id: int) -> None:
    """Toglie un file creato da Migliora che non piace: il file e la sua riga."""
    row = catalog.row(row_id)
    if row is None:
        return
    with catalog.conn:
        catalog.conn.execute("DELETE FROM faces WHERE photo_id=?", (row_id,))
        catalog.conn.execute("DELETE FROM photos WHERE id=?", (row_id,))
    Path(row["src_path"]).unlink(missing_ok=True)


# Che cosa fanno gli strumenti che cambiano una foto (preferenza «editing» → «result»).
EDIT_NEW = "new"          # un'immagine nuova accanto alla foto, che resta com'è
EDIT_REPLACE = "replace"  # il risultato prende il posto della foto; l'originale va nel cestino
REPLACED = "sostituita"   # motivo in `removed` dell'originale tolto da una modifica
# Colonne che dipendono dal file: cambiano con la modifica e tornano con «Annulla».
# Voto, evento, data, luogo e persone restano quelli della foto.
FILE_COLUMNS = ("src_path", "src_dir", "file_name", "size_bytes", "width", "height",
                "exif_json", "sha256", "rotation", "rot_suggested", "rot_confidence",
                "edits", "quality", "quality_note", "quality_v", "sharpness", "brightness",
                "contrast", "faces_state", "dup_group", "dup_kind", "dup_keep")


def new_batch() -> str:
    return dt.datetime.now().strftime("%Y%m%d-%H%M%S-%f")


def replace_photo(catalog: core.Catalog, row, new: Path, mode: str | bool, batch: str,
                  forget: Callable[[str], None] | None = None) -> int:
    """Mette il file `new` (appena creato da uno strumento) al posto della foto `row`.

    La riga resta la stessa (numero, voto, evento, persone); cambiano le colonne del
    file. L'originale va dove dice `mode` (REMOVE_MODES) e in `removed` (motivo
    REPLACED, lotto `batch`), così «Annulla» lo rimette. Con REMOVE_DELETE si cancella
    solo se l'originale esterno c'è ancora identico; altrimenti va nel cestino della
    libreria, per non perderlo. Il file nuovo prende il nome della foto (con la sua
    estensione) se è libero. `forget(percorso)` toglie le miniature dalla cache.
    Ritorna il numero della riga."""
    mode = removal_mode(mode)
    root = root_of(catalog)
    old = Path(row["src_path"])
    relative = str(old.relative_to(root))
    delete = mode == REMOVE_DELETE
    if delete:
        origin = Path(row["origin_dir"] or "") / (row["origin_file"] or "")
        delete = bool(row["origin_file"] and origin.is_file()
                      and file_hash(origin) == row["sha256"])
    if forget:
        forget(str(old))
    # Prima l'originale si sposta (anche quello da cancellare: si cancella solo quando
    # il catalogo è salvato), poi il nuovo prende il suo nome.
    trash = None  # dove resta l'originale, rispetto alla libreria (o assoluto)
    if old.exists() and mode == REMOVE_SYSTEM:
        trash = str(to_system_trash(old))
    elif old.exists():
        kept = root / FOLDER / TRASH / batch / relative
        kept.parent.mkdir(parents=True, exist_ok=True)
        shutil.move(old, kept)
        trash = str(kept.relative_to(root))
    final = new
    try:
        wanted = old.with_suffix(new.suffix)
        if wanted != new and not wanted.exists():
            shutil.move(new, wanted)
            final = wanted
        # Un istante dopo: la chiave delle miniature cambia anche con lo stesso nome.
        stat = final.stat()
        os.utime(final, ns=(stat.st_atime_ns, stat.st_mtime_ns + 1_000_000_000))
        photo = core.read_photo(final)
        state = f"{row['size_bytes']}:{row['rotation'] or 0}"
        values = {
            "src_path": str(final), "src_dir": str(root), "file_name": final.name,
            "size_bytes": final.stat().st_size, "width": photo.width,
            "height": photo.height,
            "exif_json": json.dumps(photo.exif, ensure_ascii=False),
            "sha256": file_hash(final), "rotation": 0, "rot_suggested": None,
            "rot_confidence": None, "edits": None, "quality": None, "quality_note": None,
            "quality_v": None,
            "sharpness": None, "brightness": None, "contrast": None,
            # i riquadri dei volti sono frazioni della foto dritta: restano validi
            "faces_state": (f"{final.stat().st_size}:0" if row["faces_state"] == state
                            else row["faces_state"]),
            "dup_group": None, "dup_kind": None, "dup_keep": None}
        visual = catalog.conn.execute("SELECT * FROM visual WHERE photo_id=?",
                                      (row["id"],)).fetchone()
        faces = catalog.conn.execute("SELECT * FROM faces WHERE photo_id=?",
                                     (row["id"],)).fetchall()
        data = {"photo": _encode(row), "visual": _encode(visual),
                "faces": [_encode(face) for face in faces]}
        with catalog.conn:
            removed_id = _insert(catalog, "removed", {
                "batch": batch,
                "removed_at": dt.datetime.now().isoformat(sep=" ", timespec="seconds"),
                "reason": REPLACED, "rel_path": relative, "trash_path": trash,
                "origin_dir": row["origin_dir"], "origin_file": row["origin_file"],
                "sha256": row["sha256"], "data": json.dumps(data, ensure_ascii=False)})
            catalog.conn.execute(
                f"UPDATE photos SET {_assignments(values)} WHERE id=?",
                [*values.values(), row["id"]])
            catalog.conn.execute("DELETE FROM visual WHERE photo_id=?", (row["id"],))
    except BaseException:
        # Il catalogo non è cambiato: l'originale torna al suo posto, il nuovo si toglie.
        if final != new and final.exists():
            shutil.move(final, new)
        if trash:
            shutil.move(root / trash, old)
        new.unlink(missing_ok=True)
        raise
    if delete and trash:  # «Annulla» lo ricopierà dalla cartella di provenienza
        (root / trash).unlink(missing_ok=True)
        with catalog.conn:
            catalog.conn.execute("UPDATE removed SET trash_path=NULL WHERE id=?",
                                 (removed_id,))
        _drop_empty_folders(root / FOLDER / TRASH)
    if row["dup_group"] is not None:
        _repair_groups(catalog, {row["dup_group"]})
    if forget:
        forget(str(final))
    return row["id"]


def _derived(catalog: core.Catalog, row, path: Path, replace, batch: str, forget) -> tuple:
    """La coppia (prima, dopo) per un file creato da uno strumento: una foto nuova, o con
    `replace` (la modalità del cestino) la stessa foto con il file nuovo."""
    if replace:
        return row["id"], replace_photo(catalog, row, path, replace, batch, forget)
    return row["id"], add_derived(catalog, row, path)


def last_edit_batch(catalog: core.Catalog) -> str | None:
    """Il lotto più recente fatto solo di originali tolti da una modifica, se c'è."""
    found = catalog.conn.execute(
        "SELECT batch FROM removed GROUP BY batch HAVING MIN(reason = ?) = 1 "
        "ORDER BY batch DESC LIMIT 1", (REPLACED,)).fetchone()
    return found[0] if found else None


def undo_edit(catalog: core.Catalog, batch: str | None = None, created=(),
              forget: Callable[[str], None] | None = None) -> dict:
    """«Annulla l'ultima modifica»: con «Modify the current photo» rimette gli originali
    del lotto `batch` (il file modificato si cancella); con «Create a new image» toglie
    le immagini nuove `created` (numeri di riga), file compreso.

    Ritorna: restored, deleted, failed, changed (file con miniature da rifare)."""
    count = {"restored": 0, "deleted": 0, "failed": 0, "changed": []}
    if batch and catalog.conn.execute("SELECT 1 FROM removed WHERE batch=?",
                                      (batch,)).fetchone():
        result = undo(catalog, batch, forget=forget)
        count.update(restored=result["restored"], failed=result["failed"],
                     changed=result["changed"])
    for row_id in created:
        row = catalog.row(row_id)
        if row is None:
            continue
        if forget:
            forget(row["src_path"])
        discard_derived(catalog, row_id)
        count["deleted"] += 1
        count["changed"].append(row["src_path"])
    return count


def _undo_replace(catalog: core.Catalog, record, root: Path, changed: list,
                  forget: Callable[[str], None] | None = None) -> bool:
    """Rimette l'originale di una modifica al posto del file modificato, nella stessa
    riga; il file modificato si cancella. In `changed` i percorsi le cui miniature non
    valgono più. False se la foto non c'è più (allora si rimette come una foto tolta)."""
    data = json.loads(record["data"])
    photo = _decode(data["photo"])
    current = catalog.row(photo["id"])
    if current is None:
        return False
    edited = Path(current["src_path"])
    if forget:
        forget(str(edited))
    aside = edited.with_name(f".{edited.name}.undo") if edited.exists() else None
    if aside:
        shutil.move(edited, aside)
    target = core.unique_path(root / record["rel_path"])
    target.parent.mkdir(parents=True, exist_ok=True)
    kept = root / record["trash_path"] if record["trash_path"] else None
    try:
        if kept and kept.is_file():
            shutil.move(kept, target)
        else:
            kept = None
            origin = Path(record["origin_dir"] or "") / (record["origin_file"] or "")
            if not origin.is_file() or file_hash(origin) != record["sha256"]:
                raise OSError(_("the original {0} is missing or has changed").format(origin))
            shutil.copy2(origin, target)
        try:
            values = {key: photo.get(key) for key in FILE_COLUMNS}
            values.update(src_path=str(target), src_dir=str(root), file_name=target.name,
                          dup_group=None, dup_kind=None, dup_keep=None)
            with catalog.conn:
                catalog.conn.execute(
                    f"UPDATE photos SET {_assignments(values)} WHERE id=?",
                    [*values.values(), photo["id"]])
                catalog.conn.execute("DELETE FROM visual WHERE photo_id=?", (photo["id"],))
                if data["visual"]:
                    _insert(catalog, "visual", {**_decode(data["visual"]),
                                                "photo_id": photo["id"]})
                catalog.conn.execute("DELETE FROM removed WHERE id=?", (record["id"],))
        except BaseException:
            if kept:
                shutil.move(target, kept)
            else:
                target.unlink(missing_ok=True)
            raise
    except BaseException:
        if aside:
            shutil.move(aside, edited)
        raise
    if aside:
        aside.unlink(missing_ok=True)
    if forget:
        forget(str(target))
    changed += [str(edited), str(target)]
    if current["dup_group"] is not None:
        _repair_groups(catalog, {current["dup_group"]})
    return True


def extract_into_library(catalog: core.Catalog, ids: list[int],
                         progress: Progress = None) -> dict:
    """Dai file con più immagini (HEIC a raffica, MPO…) salva le altre accanto alla
    principale, nome_2.jpg, nome_3.jpg…, e le aggiunge alla libreria. Un file già
    estratto si salta. Ritorna: files (con più immagini), extracted, skipped, failed."""
    from photolibre import convert

    count = {"files": 0, "extracted": 0, "skipped": 0, "failed": 0, "pairs": []}
    known = {r[0] for r in catalog.conn.execute("SELECT src_path FROM photos")}
    for i, row_id in enumerate(ids, 1):
        row = catalog.row(row_id)
        if row is None:
            continue
        if progress and progress(i, len(ids), row["file_name"]) is False:
            break
        path = Path(row["src_path"])
        try:
            if convert.frame_count(path) < 2:
                continue
            count["files"] += 1
            if str(path.with_name(f"{path.stem}_2.jpg")) in known:
                count["skipped"] += 1
                continue
            before = set(path.parent.glob(f"{path.stem}_*.jpg"))
            convert.extract_frames(path, path, rotation=row["rotation"] or 0)
            for new in sorted(set(path.parent.glob(f"{path.stem}_*.jpg")) - before):
                count["pairs"].append((row_id, add_derived(catalog, row, new)))
                count["extracted"] += 1
        except Exception as exc:
            count["failed"] += 1
            applogger.warning(_("Not extracted {0}: {1}").format(path, exc))
    return count


def upscale_into_library(catalog: core.Catalog, ids: list[int], factor: int,
                         progress: Progress = None, replace=None, forget=None) -> dict:
    """Ingrandisce con l'AI le foto indicate: un file nuovo accanto a ciascuna, nella
    libreria. Ritorna: done, too_large, failed, pairs (prima, dopo).
    Con `replace` (la modalità del cestino, REMOVE_MODES) il risultato prende il posto
    della foto e l'originale va nel cestino (replace_photo); `forget` toglie le miniature."""
    batch = new_batch()
    from photolibre import upscale

    count = {"done": 0, "too_large": 0, "failed": 0, "pairs": [], "batch": batch}
    stopped = False

    def stop() -> bool:
        return stopped

    for i, row_id in enumerate(ids, 1):
        row = catalog.row(row_id)
        if row is None:
            continue
        if progress and progress(i, len(ids), row["file_name"]) is False:
            stopped = True
            break
        width, height = row["width"] or 0, row["height"] or 0
        if width and height and not upscale.fits(width, height, factor):
            count["too_large"] += 1
            continue
        try:
            target = upscale.upscale(Path(row["src_path"]), factor, row["rotation"] or 0, stop)
            count["pairs"].append(_derived(catalog, row, target, replace, batch, forget))
            count["done"] += 1
        except ValueError:
            count["too_large"] += 1
        except Exception as exc:
            count["failed"] += 1
            applogger.warning(_("Not enlarged {0}: {1}").format(row["src_path"], exc))
    return count


def correct_into_library(catalog: core.Catalog, ids: list[int], kind: str,
                         progress: Progress = None, replace=None, forget=None) -> dict:
    """Raddrizza, migliora o pulisce (tools.OPERATIONS) le foto indicate: un file nuovo
    accanto a ciascuna, nella libreria. Ritorna: done, unchanged, failed, pairs.
    Con `replace` (la modalità del cestino, REMOVE_MODES) il risultato prende il posto
    della foto e l'originale va nel cestino (replace_photo); `forget` toglie le miniature."""
    batch = new_batch()
    from photolibre import tools

    count = {"done": 0, "unchanged": 0, "failed": 0, "pairs": [], "batch": batch}
    for i, row_id in enumerate(ids, 1):
        row = catalog.row(row_id)
        if row is None:
            continue
        if progress and progress(i, len(ids), row["file_name"]) is False:
            break
        try:
            target = tools.apply(Path(row["src_path"]), kind, row["rotation"] or 0)
            count["pairs"].append(_derived(catalog, row, target, replace, batch, forget))
            count["done"] += 1
        except tools.NothingToDo:
            count["unchanged"] += 1
        except Exception as exc:
            count["failed"] += 1
            applogger.warning(_("Not corrected {0}: {1}").format(row["src_path"], exc))
    return count


def geometry_into_library(catalog: core.Catalog, ids: list[int], roll: float, pitch: float,
                          yaw: float, crop: bool = True, progress: Progress = None,
                          replace=None, forget=None) -> dict:
    """Stessa rotazione sui tre assi per tutte le foto indicate: nome_adjusted.jpg
    accanto a ciascuna, nella libreria. Ritorna: done, failed, pairs.
    Con `replace` (la modalità del cestino, REMOVE_MODES) il risultato prende il posto
    della foto e l'originale va nel cestino (replace_photo); `forget` toglie le miniature."""
    batch = new_batch()
    from photolibre import tools

    count = {"done": 0, "failed": 0, "pairs": [], "batch": batch}
    for i, row_id in enumerate(ids, 1):
        row = catalog.row(row_id)
        if row is None:
            continue
        if progress and progress(i, len(ids), row["file_name"]) is False:
            break
        try:
            target = tools.apply_geometry(Path(row["src_path"]), roll, pitch, yaw, crop,
                                          row["rotation"] or 0)
            count["pairs"].append(_derived(catalog, row, target, replace, batch, forget))
            count["done"] += 1
        except Exception as exc:
            count["failed"] += 1
            applogger.warning(_("Not corrected {0}: {1}").format(row["src_path"], exc))
    return count


def background_into_library(catalog: core.Catalog, ids: list[int], mode: str, model: str,
                            progress: Progress = None, replace=None, forget=None) -> dict:
    """Sfoca ("blur") o toglie ("remove") lo sfondo delle foto indicate: un file nuovo
    accanto a ciascuna, nella libreria. Ritorna: done, unchanged (nessun soggetto chiaro),
    failed, pairs (originale, nuova).
    Con `replace` (la modalità del cestino, REMOVE_MODES) il risultato prende il posto
    della foto e l'originale va nel cestino (replace_photo); `forget` toglie le miniature."""
    batch = new_batch()
    from photolibre import background, tools

    count = {"done": 0, "unchanged": 0, "failed": 0, "pairs": [], "batch": batch}
    for i, row_id in enumerate(ids, 1):
        row = catalog.row(row_id)
        if row is None:
            continue
        if progress and progress(i, len(ids), row["file_name"]) is False:
            break
        try:
            target = background.apply(Path(row["src_path"]), mode, model, row["rotation"] or 0)
            count["pairs"].append(_derived(catalog, row, target, replace, batch, forget))
            count["done"] += 1
        except tools.NothingToDo:
            count["unchanged"] += 1
        except Exception as exc:
            count["failed"] += 1
            applogger.warning(_("Background not changed {0}: {1}").format(row["src_path"], exc))
    return count


def set_place(catalog: core.Catalog, ids: list[int], city: str, country_code: str) -> int:
    """Dà il luogo alle foto indicate che non ne hanno (niente GPS): quelle con un luogo
    restano come sono. Il luogo deve esistere (places.exists). Ritorna quante cambiano."""
    from photolibre import places

    if not places.exists(city, country_code):
        raise ValueError(_("Unknown place: {0} ({1})").format(city, country_code))
    with catalog.conn:
        return sum(catalog.conn.execute(
            "UPDATE photos SET city=?, country_code=? WHERE id=? AND (city IS NULL OR city='')",
            (city, country_code, row_id)).rowcount for row_id in ids)
