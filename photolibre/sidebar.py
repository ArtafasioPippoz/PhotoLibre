"""Barra laterale sinistra: le voci e le pagine di opzioni, con i widget di ChartLibre
(nav_bar.NavigationBar e NavPanel, cards.TitledCard), più icone, voti e colori.
"""
from __future__ import annotations

from PySide6.QtCore import QSize, Qt, Signal
from PySide6.QtGui import QColor, QIcon, QPalette
from PySide6.QtWidgets import (
    QApplication, QHBoxLayout, QPushButton, QSizePolicy, QToolButton, QWidget,
)

from photolibre import SVG
from photolibre.cards import CardFrame
from photolibre.i18n import _
from photolibre.nav_bar import NavBarItem, NavigationBar, NavPanel

PANEL_WIDTH = 300
RAIL_WIDTH = 176  # icona e nome accanto, come in ChartLibre
RAIL_BUTTON_HEIGHT = 34  # 10 pagine e le preferenze stanno in 720 punti


# ----------------------------------------------------------------------
# Icone: i disegni sono in SVG.py, come in ChartLibre
# ----------------------------------------------------------------------

def _dark() -> bool:
    return QApplication.palette().color(QPalette.ColorRole.Window).lightness() < 128


def line_icon(kind: str) -> QIcon:
    """Icona per la barra: tratto nel colore del testo, accenti colorati; il tratto
    diventa del colore di evidenziazione quando la voce è scelta."""
    palette = QApplication.palette()
    text = palette.color(QPalette.ColorRole.WindowText)
    window = palette.color(QPalette.ColorRole.Window)
    # il testo un po' attenuato verso lo sfondo (in SVG un colore semplice, senza alfa)
    normal = QColor(*(round(t * 0.8 + w * 0.2) for t, w in (
        (text.red(), window.red()), (text.green(), window.green()),
        (text.blue(), window.blue()))))
    return SVG.icon(kind, normal.name(), "#0a84ff" if _dark() else "#007aff")


def tile_icon(kind: str, colour: str, size: int = 24) -> QIcon:
    """L'icona in bianco su un riquadro colorato, come nel navigatore di ChartLibre."""
    return SVG.tile(kind, colour, size)


# voto -> (icona, nome del pulsante, colore sul chiaro, colore sullo scuro, tasto)
RATINGS = {
    "bella": ("quality", _("Good"), "#d99a00", "#ffcc33", "B"),
    "rivedi": ("pen", _("Review"), "#0a63d1", "#64b0ff", "V"),
    "scarta": ("trash", _("Discard"), "#d70015", "#ff6961", "S"),
}


def rating_icon(rating: str, dark: bool) -> QIcon:
    """Stella piena, matita o pattumiera nel colore del voto."""
    _kind, _name, light_colour, dark_colour, _key = RATINGS[rating]
    return SVG.rating(rating, dark_colour if dark else light_colour)


class RatingBar(QWidget):
    """Tre pulsanti, Bella, Rivedi e Scarta; un secondo clic toglie il voto."""

    chosen = Signal(object)  # il voto, o None

    def __init__(self) -> None:
        super().__init__()
        row = QHBoxLayout(self)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(4)
        self.buttons: dict[str, QToolButton] = {}
        for rating, (_unused, name, _unused, _unused, key) in RATINGS.items():
            btn = QToolButton()
            btn.setObjectName("rating")
            btn.setText(name)
            btn.setToolTip(_("{0}  ({1}); click again to remove the rating").format(name, key))
            btn.setCheckable(True)
            btn.setIconSize(QSize(16, 16))
            btn.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
            btn.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
            btn.setFocusPolicy(Qt.FocusPolicy.NoFocus)
            btn.clicked.connect(lambda on, r=rating: self.chosen.emit(r if on else None))
            self.buttons[rating] = btn
            row.addWidget(btn)
        self.refresh_icons()

    def refresh_icons(self) -> None:
        dark = QApplication.palette().color(QPalette.ColorRole.Window).lightness() < 128
        for rating, btn in self.buttons.items():
            btn.setIcon(rating_icon(rating, dark))

    def set_current(self, rating: str | None) -> None:
        for name, btn in self.buttons.items():
            btn.setChecked(name == rating)


# livello -> (colore sul chiaro, colore sullo scuro)
QUALITY_COLOURS = {"bad": ("#d70015", "#ff6961"), "fair": ("#c65f00", "#ffa733"),
                   "good": ("#0a63d1", "#64b0ff")}


def quality_colour(level: str, dark: bool) -> QColor:
    return QColor(QUALITY_COLOURS[level][1 if dark else 0])


# ----------------------------------------------------------------------
# Pagine di opzioni
# ----------------------------------------------------------------------

def button(text: str, slot, tooltip: str = "", primary: bool = False,
           danger: bool = False) -> QPushButton:
    """danger: toglie o cancella qualcosa, il testo è rosso."""
    btn = QPushButton(text)
    btn.setToolTip(tooltip)
    if primary:
        btn.setProperty("primary", True)
    if danger:
        btn.setProperty("danger", True)
    btn.clicked.connect(slot)
    return btn


class Panel(NavPanel):
    """Una pagina della barra: schede con titolo una sotto l'altra, come in ChartLibre
    (NavPanel), che scorrono se non ci stanno."""

    def section(self, title: str, *items) -> CardFrame:
        """Aggiunge una scheda; ogni elemento è un widget o una riga (tupla di widget)."""
        card = self.add_frame(title)
        inner = card.layout()
        for item in items:
            if isinstance(item, tuple):
                row = QHBoxLayout()
                row.setSpacing(6)
                for widget in item:
                    # Il campo di testo prende lo spazio libero della riga.
                    row.addWidget(widget, 1 if widget.sizePolicy().horizontalPolicy()
                                  == QSizePolicy.Policy.Expanding else 0)
                inner.addLayout(row)
            else:
                inner.addWidget(item)
        return card


class SideBar(NavigationBar):
    """La barra di ChartLibre (NavigationBar): le voci a sinistra, icona e nome, e
    accanto la pagina scelta con l'anteprima in cima."""

    selected = Signal(str)  # la pagina scelta

    def __init__(self, header: QWidget, parent: QWidget | None = None) -> None:
        super().__init__({}, parent, bar_width=RAIL_WIDTH, row_height=RAIL_BUTTON_HEIGHT,
                         panel_margins=(8, 12, 8, 8), panel_min_width=PANEL_WIDTH,
                         panel_header=header)
        self.panels.setFixedWidth(PANEL_WIDTH)
        self._steps: dict[str, NavBarItem] = {}
        self._actions: dict[str, NavBarItem] = {}
        self._slots: dict[str, object] = {}
        self.panel_changed.connect(lambda key, _panel: self.selected.emit(key))
        self.action_clicked.connect(lambda key: self._slots[key]())

    @property
    def current(self) -> str | None:
        return self.selected_key

    @property
    def buttons(self) -> dict[str, QToolButton]:
        """Le voci delle pagine, nell'ordine della barra."""
        return {key: self._buttons[key] for key in self._steps if key in self._buttons}

    @property
    def pages(self) -> dict[str, QWidget]:
        return {key: item.panel for key, item in self._steps.items()}

    def add_page(self, key: str, title: str, tooltip: str, page: QWidget) -> None:
        self._steps[key] = NavBarItem(title, line_icon(key), page, tooltip)
        self._update()
        if self.selected_key is None:
            self.select(key)

    def add_action(self, kind: str, title: str, tooltip: str, slot) -> None:
        """Una voce senza pagina, in fondo (le Preferenze)."""
        self._actions[kind] = NavBarItem(title, line_icon(kind), None, tooltip)
        self._slots[kind] = slot
        self._update()

    def _update(self) -> None:
        sections = {"": self._steps}
        if self._actions:
            sections[_("Settings")] = self._actions
        self.set_sections(sections)

    def refresh_icons(self) -> None:
        """Le icone si disegnano con i colori del tema: da rifare quando cambia."""
        for items in (self._steps, self._actions):
            for key, item in items.items():
                items[key] = NavBarItem(item.title, line_icon(key), item.panel, item.tooltip)
        self._update()
