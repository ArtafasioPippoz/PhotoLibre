"""Tutti i disegni SVG di PhotoLibre in un posto, come app/SVG.py di ChartLibre.

Ogni valore è il corpo di un SVG su un quadrato 24 x 24, senza l'elemento <svg>:
`icon()` lo avvolge nel documento standard (solo tratto, spessore 1,8) e lo inchiostra
nel colore del tema. Come in ChartLibre alcune parti hanno un colore fisso (accenti):
blu per le persone e le frecce, ambra per stelle e bacchetta, rosso per cancellare,
verde per i paesaggi. Nei riquadri colorati (`tile()`) gli accenti diventano bianchi.

Su macOS al posto dei disegni si usano i simboli del sistema (SF Symbols, vedi
symbols.py), in un colore solo come nelle app di Apple: `glyph()` sceglie.
"""
from __future__ import annotations

from functools import lru_cache

from PySide6.QtCore import QByteArray, QRectF, Qt
from PySide6.QtGui import QColor, QIcon, QPainter, QPixmap
from PySide6.QtSvg import QSvgRenderer

from photolibre import symbols

# ruff: noqa: E501

BLUE = "#2f6fe0"
AMBER = "#E8930C"
RED = "#D93025"
GREEN = "#2e9e4f"
ACCENTS = (BLUE, AMBER, RED, GREEN)
WHATSAPP = "#35bd69"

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
    # la casetta: solo le foto, senza pannelli
    "home": f'<path d="M3 11.5 12 4l9 7.5"/><path d="M5.5 10v10h13V10" {_FILL}/><path d="M10 20v-5.5h4V20"/>',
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
    # --- i segni dentro i pulsanti, al posto di ◀ ▶ ✕ (sidebar.glyph) ---
    "chevron_left": '<path d="M15 5l-7 7 7 7" stroke-width="2.4"/>',
    "chevron_right": '<path d="M9 5l7 7-7 7" stroke-width="2.4"/>',
    "close": '<path d="M6.5 6.5l11 11M17.5 6.5l-11 11" stroke-width="2.2"/>',
    "search": '<circle cx="10.5" cy="10.5" r="6.5" stroke-width="2.2"/><path d="M15.5 15.5l5 5" stroke-width="2.4"/>',
    "clear": '<circle cx="12" cy="12" r="10" fill="#8e8e93" stroke="none"/><path d="M8.5 8.5l7 7M15.5 8.5l-7 7" stroke="#ffffff" stroke-width="2.2"/>',
    # --- gli strumenti di Migliora, disegnati per le schede (ToolCard) ---
    # foto inclinata e la linea dell'orizzonte in bolla
    "straighten": f'<rect x="4" y="5" width="16" height="13" rx="2" transform="rotate(-8 12 11.5)"/><path d="M2 20.5h20" stroke="{BLUE}" stroke-width="2.2"/>',
    # un edificio che si stringe in alto, l'asse dritto
    "perspective": f'<path d="M6 20.5L8.5 3.5h7L18 20.5z"/><path d="M12 2v20" stroke="{BLUE}" stroke-dasharray="2 2"/>',
    # sole: luci e ombre
    "enhance": f'<circle cx="12" cy="12" r="4" fill="{AMBER}" fill-opacity=".35" stroke="{AMBER}"/><path d="M12 2.5v2.5M12 19v2.5M2.5 12H5M19 12h2.5M5.3 5.3l1.8 1.8M16.9 16.9l1.8 1.8M5.3 18.7l1.8-1.8M16.9 7.1l1.8-1.8"/>',
    # grana: puntini che si diradano
    "denoise": f'<rect x="3" y="3" width="18" height="18" rx="3"/><g stroke-width="2.4"><path d="M7 7v.01M11 7v.01M7 11v.01M9 9v.01M13 9v.01M7 15v.01"/></g><path d="M12.5 17.5l5-5" stroke="{GREEN}" stroke-width="2"/>',
    # un riquadro che ruota su tre assi
    "geometry": f'<path d="M5 7.5L12 4l7 3.5v9L12 20l-7-3.5z"/><path d="M5 7.5L12 11l7-3.5M12 11v9" stroke="{BLUE}"/>',
    # soggetto nitido, sfondo a puntini
    "blur": f'<circle cx="12" cy="9" r="3.2"/><path d="M6 20a6 6 0 0 1 12 0"/><g stroke="{BLUE}" stroke-width="2.4"><path d="M3.5 4v.01M3.5 9v.01M3.5 14v.01M20.5 4v.01M20.5 9v.01M20.5 14v.01"/></g>',
    # soggetto su sfondo a scacchi (trasparente)
    "cutout": f'<path d="M3 3h4v4H3zM11 3h4v4h-4zM7 7h4v4H7zM15 7h4v4h-4zM3 11h4v4H3z" {_FILL} stroke="none"/><circle cx="14" cy="13" r="3"/><path d="M8.5 21.5a5.5 5.5 0 0 1 11 0" stroke="{BLUE}"/>',
    # tre fotogrammi uno dietro l'altro, la freccia che li separa
    "frames": f'<rect x="8" y="8" width="13" height="11" rx="2"/><path d="M5.5 16.5V7A1.5 1.5 0 0 1 7 5.5h9.5M3 14V4.5A1.5 1.5 0 0 1 4.5 3H14"/><path d="M12 13.5h5M15 11.5l2 2-2 2" stroke="{BLUE}"/>',
    # le schede dei pannelli
    "folder_add": f'<path d="M3 7.5V18a1.5 1.5 0 0 0 1.5 1.5h15A1.5 1.5 0 0 0 21 18V9a1.5 1.5 0 0 0-1.5-1.5H11L9 5H4.5A1.5 1.5 0 0 0 3 6.5z"/><path d="M12 10.5v6M9 13.5h6" stroke="{BLUE}" stroke-width="2.2"/>',
    "folder_open": f'<path d="M3 18V6.5A1.5 1.5 0 0 1 4.5 5H9l2 2.5h7.5A1.5 1.5 0 0 1 20 9v1.5"/><path d="M3 18l2.6-6.6a1.5 1.5 0 0 1 1.4-.9h14l-3 8H4.5" stroke="{BLUE}"/>',
    "export": f'<path d="M8 9H6.5A1.5 1.5 0 0 0 5 10.5v9A1.5 1.5 0 0 0 6.5 21h11a1.5 1.5 0 0 0 1.5-1.5v-9A1.5 1.5 0 0 0 17.5 9H16"/><g stroke="{BLUE}" stroke-width="2.2"><path d="M12 15V2.5M8.5 6L12 2.5 15.5 6"/></g>',
    "convert": f'<rect x="3" y="3" width="11" height="13" rx="2"/><path d="M10 21h9.5a1.5 1.5 0 0 0 1.5-1.5V10" stroke="{BLUE}"/><path d="M17.5 13.5L21 10l3.5 3.5" stroke="{BLUE}" transform="translate(-3.5 0)"/>',
    "download": f'<path d="M4 15v3.5A1.5 1.5 0 0 0 5.5 20h13a1.5 1.5 0 0 0 1.5-1.5V15"/><g stroke="{BLUE}" stroke-width="2.2"><path d="M12 3.5V15M7.5 10.5L12 15l4.5-4.5"/></g>',
    "tag": f'<path d="M3 3h8l10 10-8 8L3 11z"/><circle cx="7.5" cy="7.5" r="1.6" fill="{AMBER}" stroke="{AMBER}"/>',
    "missing": f'<path d="M14 2.5H6.5A1.5 1.5 0 0 0 5 4v16a1.5 1.5 0 0 0 1.5 1.5h11A1.5 1.5 0 0 0 19 20V7.5z"/><path d="M14 2.5v5h5"/><path d="M10 12.5a2 2 0 1 1 2.8 1.8c-.5.3-.8.7-.8 1.2v.5M12 18.5v.01" stroke="{AMBER}" stroke-width="2"/>',
    "face_scan": f'<path d="M3 8V5a2 2 0 0 1 2-2h3M16 3h3a2 2 0 0 1 2 2v3M21 16v3a2 2 0 0 1-2 2h-3M8 21H5a2 2 0 0 1-2-2v-3"/><g stroke="{BLUE}"><circle cx="12" cy="10" r="3"/><path d="M7 18a5 5 0 0 1 10 0"/></g>',
    "refresh": f'<path d="M20 12a8 8 0 0 1-14.3 4.9M4 12a8 8 0 0 1 14.3-4.9"/><g stroke="{BLUE}" stroke-width="2.2"><path d="M18.5 2.5v4.6h-4.6M5.5 21.5v-4.6h4.6"/></g>',
    "check": f'<path d="M4.5 12.5l5 5 10-11" stroke="{GREEN}" stroke-width="2.6"/>',
    "pin": f'<path d="M12 21.5s-7-6.1-7-11.5a7 7 0 0 1 14 0c0 5.4-7 11.5-7 11.5z"/><circle cx="12" cy="10" r="2.6" fill="{RED}" stroke="{RED}"/>',
    # il fumetto verde di WhatsApp con la cornetta (colore fisso: si riconosce da quello)
    "whatsapp": f'<path d="M3 21l1.4-4.8a9.2 9.2 0 1 1 3.4 3.4z" stroke="{WHATSAPP}" stroke-width="2"/><path d="M8.7 7.4c.4-.4 1.2-.5 1.4.1l.9 2.1c.1.3 0 .6-.7 1.3.9 1.7 2.1 2.9 3.8 3.7.7-.8.9-1.1 1.3-.9l2 1c.4.2.4.9 0 1.6-.6 1-2 1.3-3.2 1-3.1-.9-5.5-3.4-6.4-6.1-.4-1.400.1-3 .9-3.800z" fill="{WHATSAPP}" stroke="none"/>',
    "history": f'<path d="M3.5 12a8.5 8.5 0 1 0 2.5-6"/><path d="M3 3.5v4.5h4.5" stroke="{BLUE}" stroke-width="2.2"/><path d="M12 7.5V12l3 2" stroke="{BLUE}"/>',
    # un riquadro piccolo che diventa grande
    "info": '<circle cx="12" cy="12" r="9"/><path d="M12 10.5v6.5" stroke-width="2.2"/><path d="M12 7.2v.1" stroke-width="2.8"/>',
    "remove_selected": f'<rect x="2.5" y="3.5" width="12.5" height="10.5" rx="2"/><path d="M2.5 11.5l3.5-3.5 3 3 1.8-1.8 2.7 2.7"/><circle cx="18" cy="18" r="4.3" stroke="{RED}"/><path d="M16.2 18h3.6" stroke="{RED}" stroke-width="2"/>',
    "sweep_discarded": f'<g stroke="{RED}"><path d="M20.5 3.5l-7 7" stroke-width="2.2"/><path d="M10 9l5 5-2.2 6.5C9.4 20 6 17.6 3.5 14.2z" fill="{RED}" fill-opacity=".18"/><path d="M7.2 16.6l2.4-2.4M10.2 19.2l2-2.2"/></g>',
    "sort_up": f'<path d="M7 20V5M3.5 8.5L7 5l3.5 3.5" stroke="{BLUE}" stroke-width="2"/><path d="M13 7h4M13 12h6M13 17h8"/>',
    "sort_down": f'<path d="M7 4v15M3.5 15.5L7 19l3.5-3.5" stroke="{BLUE}" stroke-width="2"/><path d="M13 7h8M13 12h6M13 17h4"/>',
    "show_all": f'<rect x="3" y="3" width="7.5" height="7.5" rx="1.5"/><rect x="13.5" y="3" width="7.5" height="7.5" rx="1.5"/><rect x="3" y="13.5" width="7.5" height="7.5" rx="1.5"/><rect x="13.5" y="13.5" width="7.5" height="7.5" rx="1.5" stroke="{BLUE}"/>',
    "size": f'<rect x="3" y="3" width="18" height="18" rx="2.5"/><path d="M8 16l8-8M11 8h5v5" stroke="{BLUE}" stroke-width="2"/>',
    "upscale": f'<rect x="3" y="13" width="8" height="8" rx="1.5"/><path d="M3 9V4.5A1.5 1.5 0 0 1 4.5 3h15A1.5 1.5 0 0 1 21 4.5v15a1.5 1.5 0 0 1-1.5 1.5H15"/><path d="M13 11l5-5M14 6h4v4" stroke="{BLUE}" stroke-width="2"/>',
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


def glyph(key: str, colour: str, size: int = 20, accents: bool = True) -> QPixmap:
    """L'icona `key`: su macOS il simbolo del sistema nel colore `colour`, altrimenti il
    disegno SVG (con i suoi accenti colorati, se `accents`)."""
    found = symbols.pixmap(symbols.NAMES.get(key, ""), colour, size, SCALE)
    if found is not None:
        return found
    body = ICONS[key] if accents else monochrome(ICONS[key], colour)
    return pixmap(body, colour, size)


def _on_square(key: str, colour: str, fill: str, opacity: float, share: float,
               size: int, bold: bool = False) -> QPixmap | None:
    """Il simbolo di macOS su un riquadro arrotondato (None se non c'è: si usa l'SVG)."""
    inner = max(1, round(size * share))
    symbol = symbols.pixmap(symbols.NAMES.get(key, ""), colour, inner, SCALE, bold)
    if symbol is None:
        return None
    result = QPixmap(size * SCALE, size * SCALE)
    result.fill(Qt.GlobalColor.transparent)
    painter = QPainter(result)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    painter.setPen(Qt.PenStyle.NoPen)
    background = QColor(fill)
    background.setAlphaF(opacity)
    painter.setBrush(background)
    side = size * SCALE
    painter.drawRoundedRect(QRectF(0, 0, side, side), side * 0.26, side * 0.26)
    offset = (side - inner * SCALE) / 2  # il simbolo è a SCALE: va disegnato in pixel
    painter.drawPixmap(QRectF(offset, offset, inner * SCALE, inner * SCALE), symbol,
                       QRectF(symbol.rect()))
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
    result.addPixmap(glyph(key, colour, size), QIcon.Mode.Normal, QIcon.State.Off)
    if selected:
        result.addPixmap(glyph(key, selected, size), QIcon.Mode.Normal, QIcon.State.On)
    return result


def tile(key: str, background: str, size: int = 24) -> QIcon:
    """L'icona in bianco su un riquadro colorato, come nel navigatore di ChartLibre."""
    square = _on_square(key, "white", background, 1.0, 0.8, size, bold=True)
    if square is not None:
        result = QIcon()
        for mode in (QIcon.Mode.Normal, QIcon.Mode.Selected):
            result.addPixmap(square, mode)
        return result
    body = (f'<rect x="0" y="0" width="24" height="24" rx="6" fill="{background}" stroke="none"/>'
            f'<g transform="translate(3.6 3.6) scale(.7)">{monochrome(ICONS[key], "white")}</g>')
    result = QIcon()
    for mode in (QIcon.Mode.Normal, QIcon.Mode.Selected):  # la selezione non lo ricolora
        result.addPixmap(pixmap(body, "white", size), mode)
    return result


def soft_tile(key: str, colour: str, size: int = 36) -> QPixmap:
    """L'icona nel colore `colour` su un riquadro dello stesso colore, tenue: la figura
    delle schede degli strumenti, come le domande dell'analisi guidata di ChartLibre."""
    square = _on_square(key, colour, colour, 0.14, 0.6, size)
    if square is not None:
        return square
    body = (f'<rect x="0" y="0" width="24" height="24" rx="6.5" fill="{colour}" fill-opacity=".14" '
            f'stroke="none"/><g transform="translate(5 5) scale(.5833)" stroke-width="2.6">'
            f'{monochrome(ICONS[key], colour)}</g>')
    return pixmap(body, colour, size)


def rating(key: str, colour: str, size: int = 20) -> QIcon:
    result = QIcon()
    picture = (symbols.pixmap(symbols.RATING_NAMES[key], colour, size, SCALE)
               or pixmap(RATINGS[key].format(colour=colour), colour, size))
    for mode in (QIcon.Mode.Normal, QIcon.Mode.Selected):
        result.addPixmap(picture, mode)
    return result
