"""Miglioramenti che creano una nuova immagine nel repository: estrazione, scala, correzioni, sfondo, luogo."""

from __future__ import annotations
from pathlib import Path
from photolibre import core
from photolibre.i18n import _
from photolibre.logger import applogger
from .common import Progress, new_batch
from .library import _derived, add_derived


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
