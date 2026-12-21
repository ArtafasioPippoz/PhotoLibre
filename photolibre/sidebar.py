"""Barra laterale sinistra: le voci e le pagine di opzioni, con i widget di ChartLibre
(nav_bar.NavigationBar e NavPanel, cards.TitledCard), più icone, voti e colori.
"""
from __future__ import annotations

from PySide6.QtCore import QSize, Qt, Signal
from PySide6.QtGui import QColor, QIcon, QPalette
from PySide6.QtWidgets import (
    QAbstractButton, QApplication, QButtonGroup, QFrame, QHBoxLayout, QLabel, QLineEdit,
    QPushButton,
    QSizePolicy, QToolButton, QWidget,
)

from photolibre import SVG
from photolibre.cards import TOOL_PICTURE, CardFrame, ToolCard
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


#: Un colore per voce della barra, come le righe della barra di ChartLibre (stessa tinta
#: per la stessa funzione: cartella arancio, dati blu, analisi verde, ecc.).
NAV_COLOURS: dict[str, str] = {
    # Toni spenti, uno diverso per pagina: si riconoscono senza gridare.
    "folder": "#9A6B45",    # Libreria: marrone cuoio
    "copy": "#3F6AA8",      # Importa: blu acciaio
    "ai": "#3C7F55",        # Analizza: verde bosco
    "twins": "#675A9E",     # Doppioni: viola polvere
    "people": "#A05479",    # Persone: malva
    "calendar": "#4D5C7D",  # Eventi: ardesia
    "filter": "#77783C",    # Filtri: oliva
    "wand": "#B9822E",      # Migliora: ambra, come la bacchetta
    "undo": "#9A5348",      # Annulla: mattone
    "settings": "#6B7280",  # Preferenze: grigio
    "home": "#5B6474",      # Home: grigio ardesia, come lo Spazio di lavoro di ChartLibre
}


def nav_icon(kind: str) -> QIcon:
    """Icona della barra: bianca su un riquadro del colore della voce, come in ChartLibre."""
    return SVG.tile(kind, NAV_COLOURS.get(kind, "#6B7280"), 20)


def tile_icon(kind: str, colour: str, size: int = 24) -> QIcon:
    """L'icona in bianco su un riquadro colorato, come nel navigatore di ChartLibre."""
    return SVG.tile(kind, colour, size)


# voto -> (icona, nome del pulsante, colore sul chiaro, colore sullo scuro, tasto)
RATINGS = {
    "bella": ("quality", _("Good"), "#d99a00", "#ffcc33", "B"),
    "rivedi": ("pen", _("Review"), "#0a63d1", "#64b0ff", "V"),
    "scarta": ("trash", _("Discard"), "#d70015", "#ff6961", "S"),
}


#: Tasti in più oltre a quello di RATINGS: Canc/Del scarta, come S. Sul Mac il tasto
#: «delete» della tastiera è Backspace.
EXTRA_KEYS = {"scarta": ("Delete", "Backspace")}


def rating_keys(rating: str) -> tuple[str, ...]:
    """Tutti i tasti che danno quel voto."""
    return (RATINGS[rating][4], *EXTRA_KEYS.get(rating, ()))


def rating_hint(rating: str) -> str:
    """I tasti del voto, da mostrare in suggerimenti e menu."""
    return RATINGS[rating][4] + (", Del/Canc" if rating in EXTRA_KEYS else "")


def rating_icon(rating: str, dark: bool) -> QIcon:
    """Stella piena, matita o pattumiera nel colore del voto."""
    _kind, _name, light_colour, dark_colour, _key = RATINGS[rating]
    return SVG.rating(rating, dark_colour if dark else light_colour)


class Segmented(QFrame):
    """Un controllo a segmenti, come quelli di macOS: pulsanti affiancati in un binario
    grigio, quello scelto in rilievo. Le regole sono in photolibre.qss (#segmented).

    *exclusive*: uno solo acceso alla volta (la vista); senza, un secondo clic lo spegne
    (il voto, che si può togliere)."""

    def __init__(self, exclusive: bool = True, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("segmented")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Fixed)
        self._row = QHBoxLayout(self)
        self._row.setContentsMargins(3, 3, 3, 3)
        self._row.setSpacing(2)
        self.group: QButtonGroup | None = None
        if exclusive:
            self.group = QButtonGroup(self)

    def add(self, button: QAbstractButton, stretch: int = 0) -> QAbstractButton:
        button.setCheckable(True)
        button.setFocusPolicy(Qt.FocusPolicy.TabFocus)
        button.setCursor(Qt.CursorShape.PointingHandCursor)
        if isinstance(button, QPushButton):
            button.setAutoDefault(False)
        if self.group is not None:
            self.group.addButton(button)
        self._row.addWidget(button, stretch)
        return button


class RatingBar(Segmented):
    """Tre icone separate, Bella, Rivedi e Scarta (il nome è nel suggerimento), accese o
    spente; un secondo clic toglie il voto."""

    chosen = Signal(object)  # il voto, o None

    def __init__(self) -> None:
        super().__init__(exclusive=False)
        self.setObjectName("ratingBar")  # senza il binario grigio dei segmenti
        self.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
        self._row.setContentsMargins(0, 0, 0, 0)
        self.buttons: dict[str, QToolButton] = {}
        for rating, (_unused, name, *_unused) in RATINGS.items():
            btn = QToolButton()
            btn.setObjectName("rating")
            btn.setText(name)
            btn.setAccessibleName(name)
            btn.setToolTip(_("{0}  ({1}); click again to remove the rating").format(name, rating_hint(rating)))
            btn.setIconSize(QSize(18, 18))
            btn.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonIconOnly)
            btn.setFixedSize(28, 28)
            btn.clicked.connect(lambda on, r=rating: self.chosen.emit(r if on else None))
            self.buttons[rating] = btn
            self.add(btn)
            btn.setFocusPolicy(Qt.FocusPolicy.NoFocus)  # i tasti B, V, S (o Canc) bastano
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

#: Il rosso delle schede che tolgono qualcosa.
DANGER_COLOUR = "#D70015"


def _tool_picture(icon: str, colour: str):
    """La figura della scheda; sul tema scuro il colore si schiarisce, o sparirebbe."""
    if _dark():
        colour = QColor(colour).lighter(150).name()
    return SVG.soft_tile(icon, colour, TOOL_PICTURE)


def refresh_tools(root: QWidget) -> None:
    """Dopo un cambio di tema: le figure delle schede prendono i toni nuovi."""
    for card in root.findChildren(ToolCard):
        tile = getattr(card, "tile", None)
        if tile:
            card.picture.setPixmap(_tool_picture(*tile))


def tool(icon: str, colour: str, text: str, hint: str, slot, tooltip: str = "",
         primary: bool = False, danger: bool = False) -> ToolCard:
    """Uno strumento come scheda (ToolCard): l'icona `icon` di SVG.py nel colore `colour`
    su un riquadro tenue, il nome e una riga breve; la spiegazione lunga nel tooltip.
    *primary*: l'azione principale della pagina, con il bordo nel colore d'accento;
    *danger*: toglie qualcosa, figura e nome in rosso."""
    if danger:
        colour = DANGER_COLOUR
    card = ToolCard(_tool_picture(icon, colour), text, hint)
    card.tile = (icon, colour)
    card.setToolTip(tooltip)
    if primary:
        card.setProperty("lead", True)
    if danger:
        card.setProperty("danger", True)
    card.clicked.connect(slot)
    return card


def _paint_glyph(btn: QAbstractButton) -> None:
    """Ridisegna il segno del pulsante nel colore del suo testo: bianco sul principale,
    l'accento sul leggero, grigio quando è spento."""
    key = btn.property("glyph")
    size = btn.iconSize().width() or 14
    if btn.property("primary"):
        colour = "#ffffff"
    elif btn.property("quiet"):
        colour = btn.palette().color(QPalette.ColorRole.Highlight).name()
    else:
        colour = btn.palette().color(QPalette.ColorRole.ButtonText).name()
    off = "#6f6f6f" if _dark() else "#a1a1a6"
    icon = QIcon()
    icon.addPixmap(SVG.glyph(key, colour, size, accents=False), QIcon.Mode.Normal)
    icon.addPixmap(SVG.glyph(key, off, size, accents=False), QIcon.Mode.Disabled)
    btn.setIcon(icon)


def glyph(btn: QAbstractButton, key: str, *, trailing: bool = False,
          size: int = 14) -> QAbstractButton:
    """Mette nel pulsante l'icona `key` di SVG.py al posto di un carattere (◀ ▶ ✕ ↻);
    *trailing*: dopo il testo, come la freccia di «Avanti»."""
    btn.setProperty("glyph", key)
    btn.setIconSize(QSize(size, size))
    if trailing:
        btn.setLayoutDirection(Qt.LayoutDirection.RightToLeft)
    _paint_glyph(btn)
    return btn


def refresh_glyphs(root: QWidget) -> None:
    """Dopo un cambio di tema: i segni prendono i colori nuovi."""
    for btn in root.findChildren(QAbstractButton):
        if btn.property("glyph"):
            _paint_glyph(btn)


class SearchField(QLineEdit):
    """Il campo di ricerca: la lente a sinistra, si cerca con Invio; a destra una X in un
    cerchio che toglie ricerca e filtri (si vede solo quando c'è qualcosa da togliere)."""

    cleared = Signal()

    def __init__(self, placeholder: str = "", clear_tip: str = "", parent: QWidget | None = None):
        super().__init__(parent)
        self.setObjectName("searchField")
        self.setPlaceholderText(placeholder)
        self._lens = self.addAction(QIcon(), QLineEdit.ActionPosition.LeadingPosition)
        self._clear = self.addAction(QIcon(), QLineEdit.ActionPosition.TrailingPosition)
        self._clear.setToolTip(clear_tip)
        self._clear.triggered.connect(self.cleared.emit)
        self._filtered = False
        self.textChanged.connect(self._show_clear)
        self.refresh_icons()
        self._show_clear()

    def refresh_icons(self) -> None:
        colour = self.palette().color(QPalette.ColorRole.PlaceholderText).name()
        self._lens.setIcon(QIcon(SVG.glyph("search", colour, 16)))
        self._clear.setIcon(QIcon(SVG.glyph("clear", colour, 16)))

    def set_filtered(self, on: bool) -> None:
        """Filtri accesi in altre pagine: la X resta anche a campo vuoto."""
        self._filtered = on
        self._show_clear()

    def _show_clear(self, *_args) -> None:
        self._clear.setVisible(bool(self.text()) or self._filtered)


def button(text: str, slot, tooltip: str = "", primary: bool = False,
           danger: bool = False, quiet: bool = False) -> QPushButton:
    """Tre pesi, come nella proposta: primary (uno per pagina, nel colore d'accento),
    il pulsante normale, quiet (senza bordo, per le azioni di contorno); danger toglie o
    cancella qualcosa: testo rosso su un fondo rosato."""
    btn = QPushButton(text)
    btn.setToolTip(tooltip)
    if primary:
        btn.setProperty("primary", True)
    if danger:
        btn.setProperty("danger", True)
    if quiet:
        btn.setProperty("quiet", True)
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
        self._home: dict[str, NavBarItem] = {}
        self._steps: dict[str, NavBarItem] = {}
        self._actions: dict[str, NavBarItem] = {}
        self._slots: dict[str, object] = {}
        self.panel_changed.connect(lambda key, _panel: self.selected.emit(key))
        self.action_clicked.connect(lambda key: self._slots[key]())

    @property
    def current(self) -> str | None:
        return self.selected_key

    def set_badge(self, key: str, text: str = "", tone: str = "todo", tip: str = "") -> None:
        """Il segno di stato a destra della voce: «✓» (tone "done") quando il passo è
        fatto, un numero (tone "todo") quando c'è qualcosa da guardare; vuoto lo toglie."""
        btn = self._buttons.get(key)
        if btn is None:
            return
        badge = btn.findChild(QLabel, "navBadge")
        if badge is None:
            row = QHBoxLayout(btn)
            row.setContentsMargins(0, 0, 8, 0)
            row.addStretch(1)
            badge = QLabel(btn)
            badge.setObjectName("navBadge")
            badge.setAlignment(Qt.AlignmentFlag.AlignCenter)
            badge.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
            row.addWidget(badge, 0, Qt.AlignmentFlag.AlignVCenter)
        badge.setText(text)
        badge.setVisible(bool(text))
        if badge.property("tone") != tone:
            badge.setProperty("tone", tone)
            badge.style().unpolish(badge)
            badge.style().polish(badge)
        btn.setAccessibleDescription(tip)
        base = btn.property("baseTip")
        if base is None:
            base = btn.toolTip()
            btn.setProperty("baseTip", base)
        btn.setToolTip(f"{base}\n{tip}" if tip and base else (tip or base))

    @property
    def buttons(self) -> dict[str, QToolButton]:
        """Le voci delle pagine, nell'ordine della barra."""
        return {key: self._buttons[key] for key in self._steps if key in self._buttons}  # non la casetta

    @property
    def pages(self) -> dict[str, QWidget]:
        return {key: item.panel for key, item in self._steps.items()}

    def add_page(self, key: str, title: str, tooltip: str, page: QWidget) -> None:
        self._steps[key] = NavBarItem(title, nav_icon(key), page, tooltip)
        self._update()
        if self.selected_key is None:
            self.select(key)

    def add_home(self, title: str, tooltip: str) -> None:
        """La casetta in cima, come in ChartLibre: una voce senza pagina che nasconde i
        pannelli e lascia solo le foto; una pagina scelta li fa tornare."""
        self._home = {"home": NavBarItem(title, nav_icon("home"), None, tooltip)}
        self._slots["home"] = lambda: self.set_panel_visible(False)
        self._update()
        self.set_hidden_panels_key("home")

    def add_action(self, kind: str, title: str, tooltip: str, slot) -> None:
        """Una voce senza pagina, in fondo (le Preferenze)."""
        self._actions[kind] = NavBarItem(title, nav_icon(kind), None, tooltip)
        self._slots[kind] = slot
        self._update()

    def _update(self) -> None:
        sections = {"": {**self._home, **self._steps}}
        if self._actions:
            sections[_("Settings")] = self._actions
        self.set_sections(sections)

    def refresh_icons(self) -> None:
        """Le icone si disegnano con i colori del tema: da rifare quando cambia."""
        for items in (self._home, self._steps, self._actions):
            for key, item in items.items():
                items[key] = NavBarItem(item.title, nav_icon(key), item.panel, item.tooltip)
        self._update()
