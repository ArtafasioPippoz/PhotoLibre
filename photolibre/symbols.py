"""Le icone di macOS (SF Symbols), come in ChartLibre.

Su macOS le icone si chiedono al sistema mentre l'app gira (AppKit, tramite pyobjc) e
si colorano qui; i simboli non si copiano mai nel progetto: la licenza di Apple ne
permette l'uso solo così, sui sistemi Apple. Altrove, o se un simbolo non si può
disegnare, restano le icone SVG di SVG.py.
"""
from __future__ import annotations

import sys
from functools import lru_cache

from PySide6.QtCore import QRectF, Qt
from PySide6.QtGui import QColor, QImage, QPainter, QPixmap
from photolibre.logger import applogger

#: La chiave di SVG.ICONS -> il nome del simbolo di macOS. Mancano apposta «whatsapp»
#: (il suo marchio verde) e le frecce dell'ordine (con le righe e la freccia blu).
NAMES = {
    "ai": "sparkles",
    "appearance": "paintpalette",
    "blur": "aqi.medium",
    "calendar": "calendar",
    "check": "checkmark",
    "chevron_left": "chevron.left",
    "chevron_right": "chevron.right",
    "clear": "xmark.circle.fill",
    "close": "xmark",
    "convert": "arrow.triangle.2.circlepath",
    "copy": "square.and.arrow.down.on.square",
    "cutout": "scissors",
    "denoise": "aqi.low",
    "download": "arrow.down.circle",
    "enhance": "wand.and.stars.inverse",
    "export": "square.and.arrow.up",
    "face_scan": "faceid",
    "filter": "line.3.horizontal.decrease.circle",
    "folder": "folder",
    "folder_add": "folder.badge.plus",
    "folder_open": "folder",
    "frames": "rectangle.on.rectangle",
    "geometry": "crop",
    "history": "clock.arrow.circlepath",
    "home": "house",
    "images": "photo.on.rectangle",
    "info": "info.circle",
    "missing": "questionmark.square.dashed",
    "pen": "pencil",
    "people": "person.2",
    "perspective": "perspective",
    "pin": "mappin.and.ellipse",
    "privacy": "hand.raised",
    "quality": "star",
    "refresh": "arrow.clockwise",
    "remove_selected": "minus.circle",
    "rotate": "rotate.right",
    "search": "magnifyingglass",
    "settings": "gearshape",
    "show_all": "square.grid.2x2",
    "size": "arrow.up.left.and.arrow.down.right",
    "straighten": "level",
    "sweep_discarded": "xmark.bin",
    "tag": "tag",
    "trash": "trash",
    "twins": "square.on.square",
    "undo": "arrow.uturn.backward",
    "upscale": "plus.magnifyingglass",
    "wand": "wand.and.stars",
}

#: Il voto ha le sue icone, piene come quelle di Foto.
RATING_NAMES = {"bella": "star.fill", "rivedi": "pencil", "scarta": "trash"}

#: Si può spegnere (per esempio nei test, per avere sempre le stesse icone).
enabled = sys.platform == "darwin"


@lru_cache(maxsize=1)
def _appkit():
    try:
        import AppKit  # type: ignore[import-not-found]
    except ImportError:
        applogger.info("SF Symbols: pyobjc manca, restano le icone SVG "
              "(pip install pyobjc-framework-Cocoa)")
        return None
    return AppKit


@lru_cache(maxsize=256)
def _mask(name: str, pixels: int, bold: bool = False) -> QImage | None:
    """Il simbolo `name` disegnato dal sistema, alto circa `pixels`, in bianco e nero."""
    appkit = _appkit()
    if appkit is None:
        return None
    try:
        image = appkit.NSImage.imageWithSystemSymbolName_accessibilityDescription_(name, None)
        if image is None:
            applogger.info(f"SF Symbols: simbolo sconosciuto {name!r}, resta l'icona SVG")
            return None
        config = appkit.NSImageSymbolConfiguration.configurationWithPointSize_weight_scale_(
            float(pixels), appkit.NSFontWeightSemibold if bold else appkit.NSFontWeightRegular,
            2)  # 2 = scala media
        image = image.imageWithSymbolConfiguration_(config) or image
        rep = appkit.NSBitmapImageRep.imageRepWithData_(image.TIFFRepresentation())
        png = rep.representationUsingType_properties_(appkit.NSBitmapImageFileTypePNG, {})
        result = QImage.fromData(bytes(png))
        return None if result.isNull() else result
    except Exception as exc:  # un simbolo che non si disegna non deve fermare l'app
        applogger.info(f"SF Symbols: {name!r} non disegnato ({exc}), resta l'icona SVG")
        return None


def pixmap(name: str, colour: str, size: int, scale: int,
           bold: bool = False) -> QPixmap | None:
    """Il simbolo `name` nel colore `colour`, in un quadrato di `size` punti (a `scale`
    pixel per punto), centrato. `bold`: tratto più pieno, per i simboli piccoli sui
    riquadri colorati. None se non si può: si usa l'SVG."""
    if not enabled or not name:  # senza nome: la chiave ha solo il suo SVG
        return None
    side = size * scale
    # Il simbolo occupa circa l'80 % del quadrato, come le icone SVG accanto.
    mask = _mask(name, round(side * 0.8), bold)
    if mask is None:
        return None
    glyph = mask.scaled(round(side * 0.84), round(side * 0.84),
                        Qt.AspectRatioMode.KeepAspectRatio,
                        Qt.TransformationMode.SmoothTransformation)
    result = QImage(side, side, QImage.Format.Format_ARGB32_Premultiplied)
    result.fill(Qt.GlobalColor.transparent)
    painter = QPainter(result)
    painter.drawImage(QRectF((side - glyph.width()) / 2, (side - glyph.height()) / 2,
                             glyph.width(), glyph.height()), glyph)
    painter.setCompositionMode(QPainter.CompositionMode.CompositionMode_SourceIn)
    painter.fillRect(result.rect(), QColor(colour))
    painter.end()
    out = QPixmap.fromImage(result)
    out.setDevicePixelRatio(scale)
    return out
