"""Le barre sotto le foto, come la «pillola» dei grafici di ChartLibre: gruppi dai
bordi molto arrotondati con ordine, voto, rimozione e informazioni della foto; con la
finestra stretta vanno su due righe.
Le regole di stile sono in photolibre.qss (#photoToolbar)."""
from __future__ import annotations

from PySide6.QtCore import QSize, Qt, Signal
from PySide6.QtGui import QActionGroup, QIcon, QPalette
from PySide6.QtWidgets import (
    QApplication, QComboBox, QFrame, QHBoxLayout, QLabel, QLayout, QMenu, QSizePolicy,
    QToolButton, QVBoxLayout, QWidget,
)

from photolibre import SVG
from photolibre.i18n import _

#: Lato dei pulsanti tondi e delle icone, come in ChartLibre.
BUTTON = 28
MENU_EXTRA = 10  # posto per la freccia della tendina
ICON = 18
HEIGHT = 42


def _dark() -> bool:
    return QApplication.palette().color(QPalette.ColorRole.Window).lightness() < 128


class PillBar(QFrame):
    """Un gruppo di controlli in una pillola: widget, separatori e pulsanti tondi."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("photoToolbar")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        # Mai schiacciata: quando lo spazio manca la riga la manda a capo (BarRow).
        self.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
        # Stessa altezza per tutte, e almeno il doppio del raggio del foglio (19 px):
        # sotto, Qt ignora il raggio e la pillola esce con gli angoli squadrati.
        self.setFixedHeight(HEIGHT)
        self._row = QHBoxLayout(self)
        self._row.setContentsMargins(10, 3, 6, 3)
        self._row.setSpacing(4)
        self._icons: dict[QToolButton, str] = {}

    def add(self, widget: QWidget) -> QWidget:
        self._row.addWidget(widget, 0, Qt.AlignmentFlag.AlignVCenter)
        return widget

    def separator(self) -> QFrame:
        line = QFrame(self)
        line.setObjectName("photoToolbarSeparator")
        line.setFixedSize(1, 18)
        self._row.addSpacing(4)
        self._row.addWidget(line, 0, Qt.AlignmentFlag.AlignVCenter)
        self._row.addSpacing(4)
        return line

    def _new(self, key: str, tip: str) -> QToolButton:
        btn = QToolButton(self)
        btn.setObjectName("pillButton")
        btn.setToolTip(tip)
        btn.setAutoRaise(True)
        btn.setIconSize(QSize(ICON, ICON))
        btn.setFixedSize(QSize(BUTTON, BUTTON))
        btn.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._icons[btn] = key
        self._paint(btn)
        return btn

    def button(self, key: str, tip: str, slot) -> QToolButton:
        """Un pulsante tondo con l'icona `key` di SVG.py (gli accenti restano colorati)."""
        btn = self._new(key, tip)
        btn.clicked.connect(lambda _checked=False: slot())
        return self.add(btn)

    def toggle(self, key: str, tip: str, slot) -> QToolButton:
        """Un pulsante che resta premuto (acceso o spento); `slot(on)` riceve lo stato."""
        btn = self._new(key, tip)
        btn.setCheckable(True)
        btn.toggled.connect(slot)
        return self.add(btn)

    def menu(self, key: str, tip: str, choices: list[tuple[str, object]], pick) -> QToolButton:
        """Un pulsante con una tendina: `choices` è (testo, valore); `pick(valore)` quando si sceglie.
        La voce scelta resta segnata (vedi mark)."""
        btn = self._new(key, tip)
        btn.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        # Come i pulsanti a tendina della barra di macOS (e ChartLibre): l'icona e, a
        # destra, una piccola freccia sottile; il pulsante è un po' più largo.
        btn.setProperty("menu", True)
        btn.setFixedSize(QSize(BUTTON + MENU_EXTRA, BUTTON))
        menu = QMenu(btn)
        group = QActionGroup(menu)
        group.setExclusive(True)
        for text, value in choices:
            action = menu.addAction(text)
            action.setCheckable(True)
            action.setData(value)
            group.addAction(action)
            action.triggered.connect(lambda _checked=False, v=value: pick(v))
        btn.setMenu(menu)
        return self.add(btn)

    @staticmethod
    def mark(btn: QToolButton, value: object) -> None:
        """Segna nella tendina la voce di `value` (la scelta attuale)."""
        for action in btn.menu().actions():
            action.setChecked(action.data() == value)

    def _paint(self, btn: QToolButton) -> None:
        key = self._icons[btn]
        ink = "#e5e5e7" if _dark() else "#3a3a3c"
        off = "#6f6f6f" if _dark() else "#b0b0b5"
        icon = QIcon()
        icon.addPixmap(SVG.pixmap(SVG.ICONS[key], ink, ICON), QIcon.Mode.Normal)
        icon.addPixmap(SVG.pixmap(SVG.monochrome(SVG.ICONS[key], off), off, ICON),
                       QIcon.Mode.Disabled)
        btn.setIcon(icon)

    def refresh_icons(self) -> None:
        for btn in self._icons:
            self._paint(btn)


class BarRow(QWidget):
    """Le barre al centro, una accanto all'altra; quando non ci stanno, l'ultima va su
    una seconda riga. Livelli: 0 una riga, 1 due righe, 2 due righe compatte (le parti
    registrate con on_compact si stringono, es. il voto con le sole icone)."""

    GAP = 8

    def __init__(self, bars: list[PillBar], parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.bars = bars
        column = QVBoxLayout(self)
        column.setContentsMargins(0, 0, 0, 0)
        column.setSpacing(6)
        self._rows: list[QHBoxLayout] = []
        for _n in range(2):
            row = QHBoxLayout()
            row.setSpacing(self.GAP)
            row.addStretch(1)
            row.addStretch(1)
            column.addLayout(row)
            self._rows.append(row)
        self._compactors: list = []
        self.level = -1
        self._widths: dict[int, int] = {}
        self._set_level(0)

    def on_compact(self, change) -> None:
        """`change(compact)`: stringe (True) o rimette larga (False) una parte."""
        self._compactors.append(change)
        change(self.level == 2)
        self._widths.clear()

    def _set_level(self, level: int) -> None:
        compact_before = self.level == 2
        self.level = level
        last = self.bars[-1]
        for row in self._rows:
            row.removeWidget(last)
        for bar in self.bars[:-1]:
            self._rows[0].removeWidget(bar)
            self._rows[0].insertWidget(self._rows[0].count() - 1, bar)
        target = self._rows[0] if level == 0 else self._rows[1]
        target.insertWidget(target.count() - 1, last)
        if (level == 2) != compact_before:
            for change in self._compactors:
                change(level == 2)
        # Le misure nuove subito, non al prossimo giro di eventi: fit le confronta adesso.
        for bar in self.bars:
            for layout in bar.findChildren(QLayout):
                layout.invalidate()
                layout.activate()
            bar.adjustSize()
        self.layout().invalidate()
        self.updateGeometry()

    def _width(self, level: int) -> int:
        """Quanto spazio serve al livello `level`."""
        if level not in self._widths:
            before = self.level
            if (level == 2) != (before == 2):
                self._set_level(level)
            widths = [bar.sizeHint().width() for bar in self.bars]
            self._widths[level] = (sum(widths) + self.GAP * (len(widths) - 1) if level == 0
                                   else max(widths))
            if self.level != before:
                self._set_level(before)
        return self._widths[level]

    def fit(self, width: int) -> None:
        level = next((n for n in (0, 1) if self._width(n) <= width), 2)
        if level != self.level:
            self._set_level(level)

    def minimumSizeHint(self):  # noqa: N802
        # Le barre si sistemano da sole: non devono impedire alla finestra di stringersi.
        return QSize(0, super().minimumSizeHint().height())

    def resizeEvent(self, event) -> None:  # noqa: N802
        super().resizeEvent(event)
        self.fit(event.size().width())


class SortBox(QWidget):
    """«Ordina per» con l'elenco delle colonne e il verso (crescente o decrescente)."""

    changed = Signal(int, object)  # colonna, Qt.SortOrder

    def __init__(self, choices: list[tuple[int, str]], bar: PillBar) -> None:
        super().__init__(bar)
        row = QHBoxLayout(self)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(4)
        label = QLabel(_("Sort by"))
        label.setObjectName("photoToolbarLabel")
        self.label = label
        self.combo = QComboBox()
        self.combo.setToolTip(_("The order of the photos in the table, the mosaic and the "
                                "single photo"))
        self.combo.setPlaceholderText(_("Other column"))
        for column, name in choices:
            self.combo.addItem(name, column)
        self.combo.currentIndexChanged.connect(lambda _index: self._emit())
        self.order = Qt.SortOrder.AscendingOrder
        self.direction = bar.button("sort_up", "", self._flip)
        row.addWidget(label)
        row.addWidget(self.combo)
        row.addWidget(self.direction)
        self._bar = bar
        self.combo.setFixedWidth(150)
        self._show_order()

    def compact(self, on: bool) -> None:
        """Stretta (barre su due righe compatte): senza la scritta «Ordina per»."""
        self.label.setVisible(not on)

    def _flip(self) -> None:
        self.order = (Qt.SortOrder.DescendingOrder if self.order == Qt.SortOrder.AscendingOrder
                      else Qt.SortOrder.AscendingOrder)
        self._show_order()
        self._emit()

    def _show_order(self) -> None:
        up = self.order == Qt.SortOrder.AscendingOrder
        self._bar._icons[self.direction] = "sort_up" if up else "sort_down"
        self._bar._paint(self.direction)
        self.direction.setToolTip(_("Ascending: click for descending") if up else
                                  _("Descending: click for ascending"))

    def _emit(self) -> None:
        column = self.combo.currentData()
        if column is not None:
            self.changed.emit(column, self.order)

    def follow(self, column: int, order) -> None:
        """L'ordine cambiato altrove (clic sull'intestazione): la barra lo mostra."""
        self.combo.blockSignals(True)
        self.combo.setCurrentIndex(self.combo.findData(column))
        self.combo.blockSignals(False)
        self.order = order
        self._show_order()
