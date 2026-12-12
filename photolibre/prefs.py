"""Preferenze e ultime scelte, tutte in user.json nella cartella dei dati.

Il file è diviso in sezioni (come user.json di ChartLibre). Si rilegge e si
riscrive una sezione alla volta, così le altre restano come sono. Al primo avvio
riprende le scelte salvate nei vecchi ui.json e settings.json, che restano dove sono.
"""
from __future__ import annotations

import copy
import json
import os
from pathlib import Path

def data_folder(home: Path | None = None) -> Path:
    """La cartella di catalogo e preferenze: ~/PhotoLibre, oppure ~/PhotoSorter per chi
    ha usato il programma col nome di prima (i dati non si spostano)."""
    home = home or Path.home()
    new, old = home / "PhotoLibre", home / "PhotoSorter"
    return old if old.is_dir() and not new.is_dir() else new


def default_catalog() -> Path:
    folder = data_folder()
    old = folder / "photosorter.sqlite"
    return old if old.exists() else folder / "photolibre.sqlite"


PATH = data_folder() / "user.json"

# Sezioni con i loro valori predefiniti. "window" e "ai" li gestiscono app e tagging.
DEFAULTS: dict[str, dict] = {
    "window": {},
    "ai": {},
    # "language": "auto" segue quella del sistema; altrimenti "en" o "it".
    "appearance": {"style": "automatic", "theme": "system", "language": "auto"},
    # Sotto "bad" la foto è brutta (rosso), sotto "fair" bruttina (arancione), poi bella (blu).
    "quality": {"bad": 40, "fair": 70, "similar": 94},
    "conversion": {"jpeg_quality": 92, "extract_frames": False},
    # Volti, in percentuale: "match" per riconoscere una persona, "detect" per trovare un volto.
    "faces": {"match": 50, "detect": 70},
    # Che cosa propone la pulizia, e se i file tolti vanno nel cestino del repository.
    "removal": {"bad": True, "duplicates": True, "exact": False, "similar": False, "low": False,
                "trash": True},
    # Megabyte per le miniature sul disco interno (0 = nessuna cache): poche, per i Mac
    # con SSD piccolo; il sistema può comunque svuotarla.
    "cache": {"thumbs_mb": 256},
}
_LEGACY = {"window": "ui.json", "ai": "settings.json"}


def _read(path: Path) -> dict:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def _write(data: dict) -> None:
    """Scrive in un file a parte e poi lo scambia: un arresto non lascia mezzo file."""
    PATH.parent.mkdir(parents=True, exist_ok=True)
    temporary = PATH.with_name(PATH.name + ".tmp")
    temporary.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")
    os.replace(temporary, PATH)


def load() -> dict:
    """Tutto il documento; se non esiste ancora lo crea dai file vecchi."""
    if PATH.exists():
        return _read(PATH)
    data = {}
    for section, name in _LEGACY.items():
        old = _read(PATH.with_name(name))
        if old:
            data[section] = old
    if data:
        try:
            _write(data)
        except OSError as exc:
            print(f"Cannot create {PATH}: {exc}")
    return data


def get(section: str) -> dict:
    """La sezione, con i predefiniti al posto delle voci mancanti o di tipo sbagliato."""
    result = copy.deepcopy(DEFAULTS.get(section, {}))
    saved = load().get(section)
    if isinstance(saved, dict):
        for key, value in saved.items():
            if key not in result or type(value) is type(result[key]):
                result[key] = value
    return result


def update(section: str, values: dict) -> None:
    """Aggiorna le voci indicate di una sezione, lasciando il resto."""
    if PATH.exists() and not _read(PATH) and PATH.stat().st_size:
        # File illeggibile (modificato a mano?): se ne tiene una copia prima di riscriverlo.
        os.replace(PATH, PATH.with_name(PATH.name + ".illeggibile"))
    data = load()
    old = data.get(section)
    data[section] = {**(old if isinstance(old, dict) else {}), **values}
    try:
        _write(data)
    except OSError as exc:
        print(f"Cannot save {PATH}: {exc}")
