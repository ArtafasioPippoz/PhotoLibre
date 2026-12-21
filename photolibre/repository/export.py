"""Esportazione di una copia del repository o di una selezione."""

from __future__ import annotations
import shutil
import sqlite3
from pathlib import Path
from photolibre import core
from photolibre.i18n import _
from photolibre.logger import applogger
from .common import DATABASE, FOLDER, Progress, database, root_of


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
