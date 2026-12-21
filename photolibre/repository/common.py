"""Costanti, helper e tipi condivisi dal repository."""

from __future__ import annotations
import base64
import datetime as dt
import hashlib
import re
from pathlib import Path
from typing import Callable
from photolibre import core
from photolibre.i18n import _


FOLDER = ".photolibre"
DATABASE = "repository.sqlite"
TRASH = "trash"
# Dove vanno i file tolti (preferenza «removal» → «mode»).
REMOVE_LIBRARY = "library"  # nel cestino della libreria (FOLDER/TRASH/<rimozione>/…)
REMOVE_SYSTEM = "system"    # nel Cestino del sistema (Finder, Cestino di Windows…)
REMOVE_DELETE = "delete"    # cancellati: solo se l'originale c'è ancora, identico
REMOVE_MODES = (REMOVE_LIBRARY, REMOVE_SYSTEM, REMOVE_DELETE)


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


def file_hash(path: Path) -> str:
    digest = hashlib.sha256()
    with open(path, "rb") as stream:
        while chunk := stream.read(1 << 20):
            digest.update(chunk)
    return digest.hexdigest()


# ----------------------------------------------------------------------
# Foto già scartate
# ----------------------------------------------------------------------

QUARANTINE = _("Quarantine")  # cartella della libreria per le scartate messe da parte


class _Row(dict):
    """Un dizionario che si legge come una riga: le colonne mancanti valgono None."""

    def __getitem__(self, key):
        return self.get(key)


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
