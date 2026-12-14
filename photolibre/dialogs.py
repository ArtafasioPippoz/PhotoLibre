"""La base comune dei dialoghi e i messaggi, come in ChartLibre.

`PhotoDialog` viene da ChartLibre (app/dialogs/two_panels_dialog_base.py, PanelDialog,
e app/styles/widgets.py, apply_dialog_shell): margini e spaziature uguali per tutti,
schede con titolo una sotto l'altra (add_card), una riga di pulsanti in fondo con il
principale nel colore d'accento e la finestra che resta sempre dentro lo schermo.

I messaggi (inform, warn, error, confirm, choose) sostituiscono le QMessageBox scritte a
mano: stesso aspetto ovunque, Annulla predefinito nelle domande, il pulsante che cancella
in rosso.
"""
from __future__ import annotations

from typing import Callable

from PySide6.QtCore import QEvent, QObject, QSize, QTimer
from PySide6.QtGui import QGuiApplication
from PySide6.QtWidgets import (
    QDialog, QHBoxLayout, QHeaderView, QMessageBox, QPushButton, QTableWidget, QVBoxLayout, QWidget,
)

from photolibre.cards import CardFrame, TitledCard
from photolibre.i18n import _

MARGIN_DIALOG = (12, 12, 12, 12)   # come ChartLibre (app/styles/metrics.py)
SPACING_DEFAULT = 8

#: Le misure dei dialoghi, come in ChartLibre: si sceglie per nome.
SIZES = {"small": QSize(560, 360), "medium": QSize(760, 560), "large": QSize(900, 620)}


def fit_to_screen(window: QWidget) -> None:
    """Rimpicciolisce e sposta la finestra perché stia tutta nello schermo dove si apre
    (da ChartLibre, app/utils/screen_fit.py): su un portatile i pulsanti in fondo restano
    visibili."""
    if window.isFullScreen() or window.isMaximized():
        return
    screen = window.screen() or QGuiApplication.primaryScreen()
    if screen is None:
        return
    area = screen.availableGeometry()
    frame = window.frameGeometry()
    extra_w = max(0, frame.width() - window.width())
    extra_h = max(0, frame.height() - window.height()) or 28
    width = min(window.width(), max(window.minimumWidth(), area.width() - extra_w))
    height = min(window.height(), max(window.minimumHeight(), area.height() - extra_h))
    if (width, height) != (window.width(), window.height()):
        window.resize(width, height)
    frame = window.frameGeometry()
    x = min(max(frame.x(), area.left()), max(area.left(), area.right() + 1 - frame.width()))
    y = min(max(frame.y(), area.top()), max(area.top(), area.bottom() + 1 - frame.height()))
    if (x, y) != (frame.x(), frame.y()):
        window.move(x, y)


class _FitOnShow(QObject):
    def eventFilter(self, watched: QObject, event: QEvent) -> bool:  # noqa: N802 - Qt
        if event.type() == QEvent.Type.Show and isinstance(watched, QWidget):
            QTimer.singleShot(0, lambda: fit_to_screen(watched))
        return False


class PhotoDialog(QDialog):
    """Un dialogo di PhotoLibre: un titolo, il corpo (body), i pulsanti in fondo.

    Nel corpo vanno schede con titolo (add_card) o qualsiasi widget e layout; in fondo
    add_button mette i pulsanti a destra, il primo `primary` nel colore d'accento.
    """

    def __init__(self, parent: QWidget | None, title: str, size: str | QSize | None = "small",
                 minimum_width: int = 0) -> None:
        super().__init__(parent)
        self.setWindowTitle(title)
        self.root_layout = QVBoxLayout(self)
        self.root_layout.setContentsMargins(*MARGIN_DIALOG)
        self.root_layout.setSpacing(SPACING_DEFAULT)
        #: Dove va il contenuto: add_card, oppure widget e layout qualsiasi.
        self.body = QVBoxLayout()
        self.body.setContentsMargins(0, 0, 0, 0)
        self.body.setSpacing(SPACING_DEFAULT)
        self.root_layout.addLayout(self.body, 1)
        self.buttons_row = QHBoxLayout()
        self.buttons_row.setSpacing(SPACING_DEFAULT)
        self.buttons_row.addStretch(1)
        self._lefts = 0  # quanti widget stanno a sinistra della molla
        self.root_layout.addLayout(self.buttons_row)
        if minimum_width:
            self.setMinimumWidth(minimum_width)
        if size is not None:
            self.resize(SIZES[size] if isinstance(size, str) else size)
        self._fit = _FitOnShow(self)
        self.installEventFilter(self._fit)

    def add_card(self, title: str, stretch: int = 0, collapsible: bool = False) -> CardFrame:
        """Una scheda con il titolo sopra; ritorna il riquadro, da riempire."""
        titled = TitledCard(self, title, collapsible=collapsible)
        self.body.addWidget(titled, stretch)
        if stretch:
            titled.layout().setStretchFactor(titled.card, 1)
        return titled.card

    def add_button(self, text: str, slot: Callable | None = None, primary: bool = False,
                   destructive: bool = False, danger: bool = False, left: bool = False,
                   tooltip: str = "") -> QPushButton:
        """Un pulsante in fondo: a destra, oppure a sinistra (left) per le azioni di
        contorno. Il principale (primary) è anche quello di Invio.

        Due rossi, come nei pannelli: `danger` (testo rosso su fondo rosato) per un
        pulsante che porta a togliere qualcosa e chiede conferma; `destructive` (rosso
        pieno, da ChartLibre) per quello che toglie davvero."""
        button = QPushButton(text, self)
        button.setAutoDefault(False)
        if tooltip:
            button.setToolTip(tooltip)
        if primary:
            button.setProperty("primary", True)
            button.setDefault(True)
        if destructive:
            button.setProperty("destructive", True)
        if danger:
            button.setProperty("danger", True)
        if slot is not None:
            button.clicked.connect(slot)
        if left:  # a sinistra, nell'ordine in cui si aggiungono
            self.add_left(button)
        else:
            self.buttons_row.addWidget(button)
        return button

    def add_left(self, widget: QWidget) -> QWidget:
        """Un widget qualsiasi nella riga in fondo, a sinistra (dopo quelli già messi)."""
        self.buttons_row.insertWidget(self._lefts, widget)
        self._lefts += 1
        return widget

    def add_cancel(self, text: str | None = None) -> QPushButton:
        return self.add_button(text or _("Cancel"), self.reject)

    def add_close(self) -> QPushButton:
        return self.add_button(_("Close"), self.reject, primary=True)

    def add_ok(self, text: str | None = None, destructive: bool = False) -> QPushButton:
        return self.add_button(text or _("OK"), self.accept, primary=not destructive,
                               destructive=destructive)


def data_table(headers: list[str], stretch: int = 0, rows: int = 0,
               single: bool = True) -> QTableWidget:
    """Una tabella in sola lettura come l'elenco principale: righe alternate, righe
    intere selezionate, la colonna `stretch` che prende lo spazio, le altre larghe quanto
    il contenuto."""
    table = QTableWidget(rows, len(headers))
    table.setObjectName("dataTable")
    table.setAlternatingRowColors(True)
    table.setHorizontalHeaderLabels(headers)
    table.verticalHeader().setVisible(False)
    table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
    table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
    table.setSelectionMode(QTableWidget.SelectionMode.SingleSelection if single
                           else QTableWidget.SelectionMode.ExtendedSelection)
    header = table.horizontalHeader()
    for n in range(len(headers)):
        header.setSectionResizeMode(n, QHeaderView.ResizeMode.Stretch if n == stretch
                                    else QHeaderView.ResizeMode.ResizeToContents)
    return table


# ----------------------------------------------------------------------
# Messaggi
# ----------------------------------------------------------------------

def _box(parent: QWidget | None, icon: QMessageBox.Icon, title: str, text: str,
         info: str = "") -> QMessageBox:
    box = QMessageBox(parent)
    box.setIcon(icon)
    box.setWindowTitle(title)
    box.setText(text)
    if info:
        box.setInformativeText(info)
    return box


def inform(parent: QWidget | None, title: str, text: str, info: str = "") -> None:
    _box(parent, QMessageBox.Icon.Information, title, text, info).exec()


def warn(parent: QWidget | None, title: str, text: str, info: str = "") -> None:
    _box(parent, QMessageBox.Icon.Warning, title, text, info).exec()


def error(parent: QWidget | None, title: str, text: str, info: str = "") -> None:
    _box(parent, QMessageBox.Icon.Critical, title, text, info).exec()


def choose(parent: QWidget | None, title: str, text: str, choices: list[str],
           info: str = "", destructive: int | None = None, default: int | None = None,
           icon: QMessageBox.Icon = QMessageBox.Icon.NoIcon) -> int | None:
    """Una domanda con un pulsante per scelta e Annulla: l'indice della scelta, oppure
    None. Annulla è predefinito se non si dice `default`; la scelta `destructive` è in
    rosso."""
    box = _box(parent, icon, title, text, info)
    buttons = []
    for n, label in enumerate(choices):
        role = (QMessageBox.ButtonRole.DestructiveRole if n == destructive
                else QMessageBox.ButtonRole.AcceptRole if n == 0
                else QMessageBox.ButtonRole.ActionRole)
        button = box.addButton(label, role)
        if n == destructive:
            button.setProperty("destructive", True)
        buttons.append(button)
    cancel = box.addButton(_("Cancel"), QMessageBox.ButtonRole.RejectRole)
    box.setDefaultButton(buttons[default] if default is not None else cancel)
    box.setEscapeButton(cancel)
    box.exec()
    clicked = box.clickedButton()
    return buttons.index(clicked) if clicked in buttons else None


def confirm(parent: QWidget | None, title: str, text: str, yes: str | None = None,
            info: str = "", destructive: bool = False) -> bool:
    """Sì o Annulla. Con `destructive` il pulsante è rosso e Annulla resta predefinito."""
    return choose(parent, title, text, [yes or _("OK")], info,
                  destructive=0 if destructive else None,
                  default=None if destructive else 0,
                  icon=QMessageBox.Icon.Warning if destructive
                  else QMessageBox.Icon.Question) == 0
