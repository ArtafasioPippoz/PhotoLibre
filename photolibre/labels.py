"""I valori salvati nel catalogo, mostrati nella lingua scelta.

Nel catalogo restano le parole di sempre (in italiano): qui diventano il testo da
leggere. Un valore non previsto si mostra com'è.
"""
from __future__ import annotations

from photolibre.i18n import _


def _words(kind: str) -> dict[str, str]:
    if kind == "excluded":
        return {"doppione": _("duplicate"), "qualità": _("quality"), "a mano": _("by hand")}
    if kind == "dup_kind":
        return {"identica": _("identical"), "stessa immagine": _("same image"),
                "simile": _("similar"), "da tenere": _("to keep")}
    if kind == "rating":
        return {"bella": _("good"), "rivedi": _("review"), "scarta": _("discard")}
    if kind == "scene_group":
        return {"interno": _("indoor"), "mare": _("sea"), "montagna": _("mountain"),
                "esterno": _("outdoor"), "documento": _("document"),
                "incerto": _("uncertain")}
    if kind == "date_source":
        return {"creazione file": _("file creation"), "modifica file": _("file change")}
    if kind == "status":
        return {"analizzata": _("scanned"), "pianificata": _("planned"), "copiata": _("copied"), "importata": _("imported")}
    if kind == "quality_note":
        return {"sfocata": _("blurry"), "scura": _("dark"), "sovraesposta": _("overexposed"),
                "poco contrasto": _("low contrast"), "bassa risoluzione": _("low resolution"),
                "danneggiata": _("damaged file")}
    return {}


def show(kind: str, value: str | None) -> str:
    """Il testo da leggere per il valore `value` della colonna `kind`."""
    if not value:
        return ""
    if kind == "status" and value.startswith("errore: "):
        return _("error: {0}").format(value.removeprefix("errore: "))
    words = _words(kind)
    if kind == "quality_note":  # più difetti, separati da virgole
        return ", ".join(words.get(part, part) for part in value.split(", "))
    return words.get(value, value)
