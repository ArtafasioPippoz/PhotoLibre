"""Luoghi che esistono: le località del file di reverse_geocoder (GeoNames, oltre
1000 abitanti), le stesse da cui vengono i luoghi trovati con il GPS.

I nomi sono quelli di GeoNames, spesso in inglese («Rome»): i nomi italiani delle
città più note si riconoscono comunque.
"""
from __future__ import annotations

import csv
import unicodedata
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

from PySide6.QtCore import QLocale

# Nome italiano -> nome in GeoNames, per le città che si scrivono diverse.
ALIASES = {
    "roma": "rome", "milano": "milan", "firenze": "florence", "venezia": "venice",
    "napoli": "naples", "torino": "turin", "genova": "genoa", "padova": "padua",
    "mantova": "mantua", "siracusa": "syracuse", "parigi": "paris", "londra": "london",
    "monaco di baviera": "munich", "vienna": "vienna", "praga": "prague",
    "lisbona": "lisbon", "atene": "athens", "mosca": "moscow", "varsavia": "warsaw",
    "bruxelles": "brussels", "ginevra": "geneva", "zurigo": "zurich",
    "barcellona": "barcelona", "siviglia": "sevilla", "nuova york": "new york city",
    "new york": "new york city", "pechino": "beijing", "il cairo": "cairo",
    "colonia": "cologne", "copenaghen": "copenhagen", "edimburgo": "edinburgh",
    "francoforte": "frankfurt am main", "salisburgo": "salzburg", "lione": "lyon",
    "gerusalemme": "jerusalem", "marsiglia": "marseille", "nizza": "nice", "dublino": "dublin",
}


@dataclass(frozen=True)
class Place:
    name: str
    region: str
    country_code: str

    def label(self) -> str:
        """«Rome — Latium, Italia»: il paese nella lingua del sistema."""
        country = country_name(self.country_code)
        return f"{self.name} — {', '.join(part for part in (self.region, country) if part)}"


def fold(text: str) -> str:
    """Per confrontare: senza accenti, maiuscole e spazi doppi."""
    plain = unicodedata.normalize("NFKD", text or "")
    plain = "".join(c for c in plain if not unicodedata.combining(c))
    return " ".join(plain.casefold().split())


def country_name(code: str) -> str:
    """Il nome del paese in inglese (come Qt lo conosce), o il codice se è sconosciuto."""
    territory = QLocale.codeToTerritory(code or "")
    name = QLocale.territoryToString(territory) if getattr(territory, "value", 0) else ""
    return name or code or ""


def _data_file() -> Path:
    import reverse_geocoder
    return Path(reverse_geocoder.__file__).parent / "rg_cities1000.csv"


@lru_cache(maxsize=1)
def _all() -> tuple[tuple[str, Place], ...]:
    with open(_data_file(), encoding="utf-8", newline="") as handle:
        rows = [(fold(r["name"]), Place(r["name"], r["admin1"], r["cc"]))
                for r in csv.DictReader(handle)]
    return tuple(rows)


def find(text: str, prefer: dict[str, int] | None = None, limit: int = 40) -> list[Place]:
    """Le località che si chiamano `text` (prima) o che cominciano così.

    prefer: paese -> quante foto ne ha già la libreria; quei paesi vengono prima.
    """
    wanted = fold(text)
    if len(wanted) < 2:
        return []
    names = {wanted, ALIASES.get(wanted, wanted)}  # «Roma»: Rome in Italia, ma anche Roma
    prefer = prefer or {}
    exact, starting = [], []
    seen: set[Place] = set()
    for key, place in _all():
        if place in seen:
            continue
        if key in names:
            exact.append(place)
        elif any(key.startswith(name) for name in names):
            starting.append(place)
        else:
            continue
        seen.add(place)

    def order(place: Place) -> tuple:
        return (-prefer.get(place.country_code, 0), place.name, place.region)

    return (sorted(exact, key=order) + sorted(starting, key=order))[:limit]


def exists(name: str, country_code: str) -> bool:
    key = fold(name)
    return any(k == key and p.country_code == country_code for k, p in _all())
