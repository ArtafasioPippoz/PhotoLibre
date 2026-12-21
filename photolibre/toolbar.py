"""La barra sopra le foto, come la «pillola» dei grafici di ChartLibre: un solo gruppo
dai bordi molto arrotondati con ordine, filtri veloci, voto, rimozione e informazioni
della foto. Con la finestra stretta i gruppi vanno su più righe (BarArea).
Le regole di stile sono in photolibre.qss (#photoToolbar)."""
from __future__ import annotations

from PySide6.QtCore import QEvent, QObject, QSize, Qt, Signal
from PySide6.QtGui import QActionGroup, QIcon, QPalette
from PySide6.QtWidgets import (
    QApplication, QFrame, QHBoxLayout, QMenu, QSizePolicy,
    QToolButton, QVBoxLayout, QWidget,
)

from photolibre import SVG
from photolibre.i18n import _

#: Lato dei pulsanti tondi e delle icone, come in ChartLibre.
BUTTON = 28
MENU_EXTRA = 10  # posto per la freccia della tendina
ICON = 18
HEIGHT = 42
ROW = 36  # altezza di ogni riga dentro la pillola
MARGIN_LEFT, MARGIN_RIGHT = 10, 6
SEPARATOR = 13  # la linea tra due gruppi, con l'aria ai lati


def _dark() -> bool:
    return QApplication.palette().color(QPalette.ColorRole.Window).lightness() < 128


class PillBar(QFrame):
    """I controlli in una pillola: gruppi separati da una linea, su una riga o, quando
    lo spazio manca, su più righe (un gruppo non si spezza mai)."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("photoToolbar")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        # Mai schiacciata: la misura la decide fit().
        self.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
        self._column = QVBoxLayout(self)
        self._column.setContentsMargins(MARGIN_LEFT, 3, MARGIN_RIGHT, 3)
        self._column.setSpacing(0)
        self._groups: list[QWidget] = []
        self._lines: list[QFrame] = []
        self.rows: list[list[QWidget]] = []
        self._icons: dict[QToolButton, str] = {}
        self.separator()

    def add(self, widget: QWidget) -> QWidget:
        self._groups[-1].layout().addWidget(widget, 0, Qt.AlignmentFlag.AlignVCenter)
        return widget

    def separator(self) -> None:
        """Chiude il gruppo: i prossimi controlli possono andare a capo da soli."""
        group = QWidget(self)
        row = QHBoxLayout(group)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(4)
        group.setFixedHeight(ROW)
        self._groups.append(group)

    def _widths(self) -> list[int]:
        return [group.layout().sizeHint().width() for group in self._groups]

    def widest_group(self) -> int:
        """La larghezza minima della pillola: il gruppo più largo da solo."""
        return max(self._widths()) + MARGIN_LEFT + MARGIN_RIGHT + 2

    def one_row_width(self) -> int:
        widths = self._widths()
        return (sum(widths) + SEPARATOR * (len(widths) - 1)
                + MARGIN_LEFT + MARGIN_RIGHT + 2)

    def fit(self, width: int) -> None:
        """Dispone i gruppi nelle righe che stanno in `width`."""
        room = width - MARGIN_LEFT - MARGIN_RIGHT - 2  # 2: il bordo
        rows: list[list[QWidget]] = []
        sizes: list[int] = []
        for group, size in zip(self._groups, self._widths()):
            if rows and sizes[-1] + SEPARATOR + size <= room:
                rows[-1].append(group)
                sizes[-1] += SEPARATOR + size
            else:
                rows.append([group])
                sizes.append(size)
        if rows != self.rows:
            self._arrange(rows)
        self.setFixedSize(max(sizes) + MARGIN_LEFT + MARGIN_RIGHT + 2,
                          HEIGHT + ROW * (len(rows) - 1))

    def _arrange(self, rows: list[list[QWidget]]) -> None:
        self.rows = rows
        while self._column.count():
            old = self._column.takeAt(0).layout()
            while old.count():
                old.takeAt(0)
            old.deleteLater()
        for line in self._lines:
            line.hide()
        used = 0
        for groups in rows:
            row = QHBoxLayout()
            row.setSpacing(0)
            row.addStretch(1)
            for n, group in enumerate(groups):
                if n:
                    if used == len(self._lines):
                        line = QFrame(self)
                        line.setObjectName("photoToolbarSeparator")
                        line.setFixedSize(1, 18)
                        self._lines.append(line)
                    row.addSpacing(SEPARATOR // 2)
                    row.addWidget(self._lines[used], 0, Qt.AlignmentFlag.AlignVCenter)
                    row.addSpacing(SEPARATOR // 2)
                    self._lines[used].show()
                    used += 1
                row.addWidget(group)
            row.addStretch(1)
            self._column.addLayout(row)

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
        icon.addPixmap(SVG.glyph(key, ink, ICON), QIcon.Mode.Normal)
        icon.addPixmap(SVG.glyph(key, off, ICON, accents=False), QIcon.Mode.Disabled)
        btn.setIcon(icon)

    def refresh_icons(self) -> None:
        for btn in self._icons:
            self._paint(btn)


class BarArea(QWidget):
    """La fascia sopra le foto: tiene la pillola al centro e la manda su più righe
    quando la finestra è stretta."""

    def __init__(self, bar: PillBar, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.bar = bar
        bar.setParent(self)
        self.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Fixed)
        self._fit()

    def _fit(self) -> None:
        self.bar.fit(self.width() if self.testAttribute(Qt.WidgetAttribute.WA_Resized)
                     else self.bar.one_row_width())
        if self.height() != self.bar.height():
            self.setFixedHeight(self.bar.height())
        self.bar.move(max(0, (self.width() - self.bar.width()) // 2), 0)

    def sizeHint(self) -> QSize:  # noqa: N802
        return QSize(self.bar.one_row_width(), self.bar.height())

    def minimumSizeHint(self) -> QSize:  # noqa: N802
        return QSize(self.bar.widest_group(), self.bar.height())

    def resizeEvent(self, event) -> None:  # noqa: N802
        super().resizeEvent(event)
        self._fit()

    def event(self, event) -> bool:
        done = super().event(event)
        # Un cambio di stile o di carattere cambia le misure dei gruppi.
        if event.type() in (QEvent.Type.LayoutRequest, QEvent.Type.Show):
            self._fit()
        return done


class SortBox(QObject):
    """L'ordine delle foto: un pulsante con la freccia del verso e, nella tendina, le
    colonne e «Crescente» / «Decrescente»."""

    changed = Signal(int, object)  # colonna, Qt.SortOrder

    def __init__(self, choices: list[tuple[int, str]], bar: PillBar) -> None:
        super().__init__(bar)
        self._bar = bar
        self.column: int | None = None
        self.order = Qt.SortOrder.AscendingOrder
        self.button = bar.menu("sort_up", "", [(name, column) for column, name in choices],
                               self._pick)
        menu = self.button.menu()
        self.columns = list(menu.actions())
        menu.addSeparator()
        directions = QActionGroup(menu)
        self.directions: dict = {}
        for order, text in ((Qt.SortOrder.AscendingOrder, _("Ascending")),
                            (Qt.SortOrder.DescendingOrder, _("Descending"))):
            action = menu.addAction(text)
            action.setCheckable(True)
            directions.addAction(action)
            action.triggered.connect(lambda _checked=False, o=order: self._turn(o))
            self.directions[order] = action
        self._show()

    def _pick(self, column: int) -> None:
        self.column = column
        self._show()
        self.changed.emit(column, self.order)

    def _turn(self, order) -> None:
        self.order = order
        self._show()
        if self.column is not None:
            self.changed.emit(self.column, order)

    def _show(self) -> None:
        up = self.order == Qt.SortOrder.AscendingOrder
        self._bar._icons[self.button] = "sort_up" if up else "sort_down"
        self._bar._paint(self.button)
        name = _("Other column")
        for action in self.columns:
            action.setChecked(action.data() == self.column)
            if action.isChecked():
                name = action.text()
        direction = self.directions[self.order]
        direction.setChecked(True)
        self.button.setToolTip(f"{_('Sort by')}: {name} ({direction.text().lower()})")

    def follow(self, column: int, order) -> None:
        """L'ordine cambiato altrove (clic sull'intestazione): la barra lo mostra."""
        self.column = column if any(a.data() == column for a in self.columns) else None
        self.order = order
        self._show()
