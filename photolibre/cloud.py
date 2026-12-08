"""Cartelle sincronizzate col cloud (macOS).

Con «Ottimizza archiviazione» il sistema toglie dal disco i file delle cartelle
sincronizzate e li riscarica quando si leggono: una libreria lì dentro diventa
lentissima da analizzare.
"""
from __future__ import annotations

import os
import stat
import sys
from pathlib import Path

# st_flags di un file presente solo nel cloud (SF_DATALESS di macOS).
DATALESS = getattr(stat, "SF_DATALESS", 0x40000000)


def is_synced(path: str | Path) -> bool:
    """True se la cartella (anche ancora da creare) sta in un'area sincronizzata."""
    if sys.platform != "darwin":
        return False
    target = Path(path).expanduser().resolve()
    home = Path.home().resolve()
    mobile = home / "Library" / "Mobile Documents"
    areas = [mobile, home / "Library" / "CloudStorage"]
    # Con «Scrivania e Documenti» in iCloud, iCloud Drive contiene un collegamento
    # a ciascuna delle due cartelle.
    for name in ("Desktop", "Documents"):
        link = mobile / "com~apple~CloudDocs" / name
        if link.exists() and link.resolve() == (home / name).resolve():
            areas.append((home / name).resolve())
    return any(target.is_relative_to(area) for area in areas)


def count_cloud_only(paths) -> int:
    """Quanti file adesso non sono sul disco. Guardarli non li fa scaricare."""
    if sys.platform != "darwin":
        return 0
    count = 0
    for path in paths:
        try:
            count += bool(os.stat(path).st_flags & DATALESS)
        except OSError:
            pass
    return count
