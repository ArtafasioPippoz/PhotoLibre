"""Tutti i disegni SVG di PhotoLibre in un posto, come app/SVG.py di ChartLibre.

Ogni valore è il corpo di un SVG su un quadrato 24 x 24, senza l'elemento <svg>:
`icon()` lo avvolge nel documento standard (solo tratto, spessore 1,8) e lo inchiostra
nel colore del tema. Come in ChartLibre alcune parti hanno un colore fisso (accenti):
blu per le persone e le frecce, ambra per stelle e bacchetta, rosso per cancellare,
verde per i paesaggi. Nei riquadri colorati (`tile()`) gli accenti diventano bianchi.
"""
from __future__ import annotations

from functools import lru_cache

from PySide6.QtCore import QByteArray, QRectF, Qt
from PySide6.QtGui import QIcon, QPainter, QPixmap
from PySide6.QtSvg import QSvgRenderer

# ruff: noqa: E501

BLUE = "#2f6fe0"
AMBER = "#E8930C"
RED = "#D93025"
GREEN = "#2e9e4f"
ACCENTS = (BLUE, AMBER, RED, GREEN)

#: Un riempimento leggero, grigio: si legge sul tema chiaro e su quello scuro.
_FILL = 'fill="#808080" fill-opacity=".25"'

#: La stella del voto Bella e dell'icona Qualità.
_STAR = "M12 2.5l2.8 5.9 6.4.8-4.7 4.4 1.2 6.4L12 16.9 6.3 20l1.2-6.4-4.7-4.4 6.4-.8z"

#: La bacchetta di ChartLibre: tratto ambra, stella piena in punta, una scintilla.
_WAND = (f'<path d="M3.5 20.5l11-11"/><g stroke="{AMBER}" stroke-width="2.6"><path d="M13 11l3-3"/></g>'
         f'<path d="M18.2 1.4l1.1 2.9 3.1.2-2.4 1.9.8 3-2.6-1.7-2.6 1.7.8-3-2.4-1.9 3.1-.2z" fill="{AMBER}" stroke="{AMBER}" stroke-width="1"/>'
         f'<g stroke="{AMBER}" stroke-width="1.5"><path d="M8 3v3M6.5 4.5h3M20.5 13v.01"/></g>')

#: Le voci della barra a sinistra e delle preferenze, per chiave.
ICONS: dict[str, str] = {
    # una cartella con la linguetta, l'interno ambra
    "folder": f'<path d="M3 7.5V18a1.5 1.5 0 0 0 1.5 1.5h15A1.5 1.5 0 0 0 21 18V9a1.5 1.5 0 0 0-1.5-1.5H11L9 5H4.5A1.5 1.5 0 0 0 3 6.5z"/><path d="M3 10h18v8a1.5 1.5 0 0 1-1.5 1.5h-15A1.5 1.5 0 0 1 3 18z" fill="{AMBER}" fill-opacity=".35" stroke="none"/>',
    # una foto: sole ambra, monte verde
    "images": f'<rect x="2.5" y="4" width="19" height="16" rx="2.5"/><path d="M3.5 18l6-6 4 4 2.5-2.5 4.5 4.5" stroke="{GREEN}"/><circle cx="16" cy="8.8" r="1.6" fill="{AMBER}" stroke="{AMBER}"/>',
    # due fogli, una freccia blu che entra: copia nella libreria
    "copy": f'<rect x="8.5" y="8.5" width="13" height="13" rx="2"/><path d="M5.5 15.5H4A1.5 1.5 0 0 1 2.5 14V4A1.5 1.5 0 0 1 4 2.5h10A1.5 1.5 0 0 1 15.5 4v1.5"/><g stroke="{BLUE}" stroke-width="2.2"><path d="M15 11.5v6.5M12 15l3 3 3-3"/></g>',
    # due scintille ambra
    "ai": f'<path d="M9.5 4l1.9 6.1 6.1 1.9-6.1 1.9-1.9 6.1-1.9-6.1L1.5 12l6.1-1.9z" fill="{AMBER}" fill-opacity=".35" stroke="{AMBER}"/><g stroke="{AMBER}" stroke-width="1.6"><path d="M18.5 2.5v5M16 5h5"/></g>',
    # due foto sovrapposte, la copia in blu
    "twins": f'<rect x="8" y="8" width="13.5" height="12" rx="2"/><path d="M5 16.5H4A1.5 1.5 0 0 1 2.5 15V4.5A1.5 1.5 0 0 1 4 3h11.5A1.5 1.5 0 0 1 17 4.5V5" stroke="{BLUE}"/><path d="M9.5 18l3.5-3.5 2.5 2.5 1.5-1.5 3 3" stroke="{GREEN}"/>',
    # testa e spalle, blu
    "people": f'<g stroke="{BLUE}"><circle cx="12" cy="8" r="4"/><path d="M4 21a8 8 0 0 1 16 0"/></g>',
    # freccia circolare con la punta blu
    "rotate": f'<path d="M19.5 12A7.5 7.5 0 1 1 16 5.6"/><g stroke="{BLUE}" stroke-width="2.2"><path d="M15.2 2.2l1.4 3.7-3.8 1.3"/></g>',
    # calendario con la testata rossa
    "calendar": f'<rect x="3" y="4.5" width="18" height="16.5" rx="2"/><path d="M3 9.5h18" stroke="{RED}" stroke-width="2.2"/><path d="M8 2.5v4M16 2.5v4M8 14h2M14 14h2M8 17.5h2"/>',
    # imbuto, l'interno leggero
    "filter": f'<path d="M3 4h18l-7 8.5V19l-4 2v-8.5z" {_FILL}/>',
    # la bacchetta di ChartLibre
    "wand": _WAND,
    # freccia che torna indietro, la punta blu
    "undo": f'<path d="M3.5 9h11a5.5 5.5 0 0 1 0 11H8"/><g stroke="{BLUE}" stroke-width="2.2"><path d="M7.5 5L3.5 9l4 4"/></g>',
    # tre cursori, le manopole blu
    "settings": f'<path d="M3 6h18M3 12h18M3 18h18"/><g fill="{BLUE}" stroke="{BLUE}"><circle cx="15.5" cy="6" r="2.2"/><circle cx="8.5" cy="12" r="2.2"/><circle cx="13" cy="18" r="2.2"/></g>',
    # cerchio mezzo pieno
    "appearance": '<circle cx="12" cy="12" r="8.5"/><path d="M12 3.5a8.5 8.5 0 0 0 0 17z" fill="#808080" fill-opacity=".6"/>',
    # stella ambra
    "quality": f'<path d="{_STAR}" fill="{AMBER}" fill-opacity=".35" stroke="{AMBER}"/>',
    # pattumiera rossa
    "trash": f'<g stroke="{RED}"><path d="M3.5 6.5h17M9 6.5V4h6v2.5M6 6.5l1.2 14h9.6l1.2-14M10 10.5v6.5M14 10.5v6.5"/></g>',
    # scudo con la spunta verde
    "privacy": f'<path d="M12 3l7.5 3v5.5c0 4.5-3.2 8.2-7.5 9.5-4.3-1.3-7.5-5-7.5-9.5V6z"/><path d="M9 12l2.2 2.2L15.5 10" stroke="{GREEN}"/>',
    # matita ambra
    "pen": f'<g stroke="{AMBER}"><path d="M4 20l1.2-4.5L16 4.7l3.3 3.3L8.5 18.8z"/><path d="M13.8 6.9l3.3 3.3"/></g>',
}

#: Le icone dei tre voti: piene, nel colore del voto.
RATINGS: dict[str, str] = {
    "bella": f'<path d="{_STAR}" fill="{{colour}}" stroke="{{colour}}"/>',
    "rivedi": '<g stroke="{colour}" stroke-width="2"><path d="M4 20l1.2-4.5L16 4.7l3.3 3.3L8.5 18.8z"/><path d="M13.8 6.9l3.3 3.3"/></g>',
    "scarta": '<g stroke="{colour}" stroke-width="2"><path d="M3.5 6.5h17M9 6.5V4h6v2.5M6 6.5l1.2 14h9.6l1.2-14M10 10.5v6.5M14 10.5v6.5"/></g>',
}

DOCUMENT = ('<svg xmlns="http://www.w3.org/2000/svg" width="24" height="24" viewBox="0 0 24 24" '
            'fill="none" stroke="{colour}" stroke-width="1.8" stroke-linecap="round" '
            'stroke-linejoin="round">{body}</svg>')

SCALE = 3  # disegnate a 3x: nitide sui display Retina


@lru_cache(maxsize=256)
def pixmap(body: str, colour: str, size: int = 20) -> QPixmap:
    """Il corpo SVG reso in un QPixmap size x size (in punti), nel colore `colour`."""
    renderer = QSvgRenderer(QByteArray(DOCUMENT.format(colour=colour, body=body).encode()))
    result = QPixmap(size * SCALE, size * SCALE)
    result.fill(Qt.GlobalColor.transparent)
    if renderer.isValid():
        painter = QPainter(result)
        renderer.render(painter, QRectF(0, 0, size * SCALE, size * SCALE))
        painter.end()
    result.setDevicePixelRatio(SCALE)
    return result


def monochrome(body: str, colour: str) -> str:
    """Il corpo con gli accenti nel colore dato (per i riquadri colorati)."""
    for accent in ACCENTS:
        body = body.replace(accent, colour)
    return body


def icon(key: str, colour: str, selected: str | None = None, size: int = 20) -> QIcon:
    """Icona della chiave `key`; con `selected`, il tratto di base cambia colore quando
    la voce è scelta (gli accenti restano)."""
    result = QIcon()
    result.addPixmap(pixmap(ICONS[key], colour, size), QIcon.Mode.Normal, QIcon.State.Off)
    if selected:
        result.addPixmap(pixmap(ICONS[key], selected, size), QIcon.Mode.Normal, QIcon.State.On)
    return result


def tile(key: str, background: str, size: int = 24) -> QIcon:
    """L'icona in bianco su un riquadro colorato, come nel navigatore di ChartLibre."""
    body = (f'<rect x="0" y="0" width="24" height="24" rx="6" fill="{background}" stroke="none"/>'
            f'<g transform="translate(3.6 3.6) scale(.7)">{monochrome(ICONS[key], "white")}</g>')
    result = QIcon()
    for mode in (QIcon.Mode.Normal, QIcon.Mode.Selected):  # la selezione non lo ricolora
        result.addPixmap(pixmap(body, "white", size), mode)
    return result


def rating(key: str, colour: str, size: int = 20) -> QIcon:
    result = QIcon()
    for mode in (QIcon.Mode.Normal, QIcon.Mode.Selected):
        result.addPixmap(pixmap(RATINGS[key].format(colour=colour), colour, size), mode)
    return result
