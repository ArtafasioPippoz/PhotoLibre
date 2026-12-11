"""Schede con titolo, come in ChartLibre: un titolo sopra un riquadro grigio arrotondato.

Copiate da ChartLibre (app/styles/widgets.py: create_section_title, CardFrame,
chevron_icon, TitledCard) con le sue misure (app/styles/metrics.py), così valgono
le stesse regole del foglio di stile. In più square_toggle_icon, il quadratino che
apre e chiude i gruppi di doppioni.
"""
from __future__ import annotations

from typing import cast

from PySide6 import QtCore, QtGui, QtWidgets
from PySide6.QtCore import QRectF, QSize, Qt
from PySide6.QtGui import QIcon, QPixmap
from PySide6.QtWidgets import QBoxLayout, QFrame, QHBoxLayout, QSizePolicy, QVBoxLayout, QWidget

SPACING_DEFAULT = 8
MARGIN_CARD: tuple[int, int, int, int] = (10, 10, 10, 10)


def create_section_title(text: str, parent: QWidget | None = None) -> QtWidgets.QLabel:
    """Create a standard section title label styled through QSS."""
    label = QtWidgets.QLabel(text, parent)
    label.setProperty("sectionTitle", True)
    label.setContentsMargins(0, 0, 0, 0)
    return label


class CardFrame(QFrame):
    """A rounded ``[card="true"]`` surface with its own layout pre-margined.

    What used to take two separate calls - the QSS side (the "card" property, no frame shape, an
    expanding size policy) and the layout side (margins, spacing) - always
    had to travel together, and a call site that built its own layout with
    ``stdSizeAndlayout`` instead of the card's own by mistake got a
    card with its content flush against the rounded border: cramped, not
    wrong enough to fail a review, and it happened more than once (axis
    kwargs, series properties, an operation dialog's model selector, all
    independently). Baking the layout into construction makes that specific
    mistake impossible rather than something to remember not to make.

    ``self.layout()`` is ready to use immediately - add widgets to it, or
    nest another layout inside one of them. Pass ``orientation`` for a
    card whose top-level content reads left-to-right instead of stacked.
    """

    def __init__(
        self,
        parent: QWidget | None = None,
        object_name: str | None = None,
        *,
        orientation: Qt.Orientation = Qt.Orientation.Vertical,
        margins: tuple[int, int, int, int] = MARGIN_CARD,
        spacing: int = SPACING_DEFAULT,
    ) -> None:
        super().__init__(parent)
        if object_name:
            self.setObjectName(object_name)
        self.setProperty("card", True)
        self.setFrameShape(QFrame.Shape.NoFrame)
        self.setMinimumWidth(0)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)

        layout_cls = (
            QVBoxLayout if orientation == Qt.Orientation.Vertical else QHBoxLayout
        )
        layout = layout_cls(self)
        layout.setContentsMargins(*margins)
        layout.setSpacing(spacing)
        self._box_layout: QBoxLayout = layout

    def layout(self) -> QBoxLayout:
        """The card's own box layout, typed as one so addLayout/addStretch resolve."""
        return self._box_layout


def chevron_icon(*, down: bool, color: QtGui.QColor) -> QIcon:
    """A thin chevron, right or down, 10 px: the platforms' own arrows were heavy and of every size."""
    pixmap = QPixmap(40, 40)
    pixmap.fill(Qt.GlobalColor.transparent)
    painter = QtGui.QPainter(pixmap)
    try:
        painter.setRenderHint(QtGui.QPainter.RenderHint.Antialiasing)
        pen = QtGui.QPen(color)
        pen.setWidthF(4.5)
        pen.setCapStyle(Qt.PenCapStyle.RoundCap)
        pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
        painter.setPen(pen)
        points = ((10, 15), (20, 26), (30, 15)) if down else ((15, 10), (26, 20), (15, 30))
        painter.drawPolyline([QtCore.QPointF(x, y) for x, y in points])
    finally:
        painter.end()
    return QIcon(pixmap)


class TitledCard(QWidget):
    """A section title *above* a CardFrame, never inside its own border.

    Impostazioni di Sistema puts "macOS" / "Schermi" outside the grouped
    box beneath them, not as a title baked into its frame the way
    QGroupBox - and this app's own cards, before this - do. Drop-in
    replacement for the old ``card = CardFrame(parent, name); card_layout
    = card.layout(); card_layout.addWidget(create_section_title(...))``
    idiom: construct this instead, then use ``self.card`` exactly like
    that ``card`` variable - ``self.card.layout()`` is ready the same way.
    Add *this* widget to your layout, not ``self.card`` - the title has to
    travel with its card as one block. ``self.title_label`` is the title
    QLabel itself, for the rare card whose title changes at runtime
    (series_properties.py's own count-in-the-title, for one).

    *collapsible*: an arrow before the title shows or hides the box - a
    click on the title too - for the options most people leave alone
    ("More options"); *collapsed* is how it starts.
    """

    def __init__(
        self,
        parent: QWidget | None = None,
        title: str = "",
        object_name: str | None = None,
        *,
        orientation: Qt.Orientation = Qt.Orientation.Vertical,
        margins: tuple[int, int, int, int] = MARGIN_CARD,
        spacing: int = SPACING_DEFAULT,
        collapsible: bool = False,
        collapsed: bool = False,
    ) -> None:
        super().__init__(parent)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(4)
        self.title_label = create_section_title(title, self)
        self.disclosure: QtWidgets.QToolButton | None = None
        if collapsible:
            header = QHBoxLayout()
            header.setContentsMargins(0, 0, 0, 0)
            header.setSpacing(2)
            self.disclosure = QtWidgets.QToolButton(self)
            self.disclosure.setObjectName("cardDisclosure")
            self.disclosure.setAutoRaise(True)
            self.disclosure.setCheckable(True)
            self.disclosure.setFixedSize(14, 14)
            self.disclosure.setIconSize(QSize(10, 10))
            self.disclosure.setToolTip(title)
            self.disclosure.toggled.connect(lambda shown: self.set_collapsed(not shown))
            self.title_label.setCursor(Qt.CursorShape.PointingHandCursor)
            self.title_label.installEventFilter(self)
            header.addWidget(self.disclosure, 0, Qt.AlignmentFlag.AlignVCenter)
            header.addWidget(self.title_label, 0, Qt.AlignmentFlag.AlignVCenter)
            header.addStretch(1)
            layout.addLayout(header)
        else:
            layout.addWidget(self.title_label)

        self.card = CardFrame(
            self, object_name, orientation=orientation, margins=margins, spacing=spacing,
        )
        layout.addWidget(self.card)
        if collapsible:
            self.set_collapsed(collapsed)

    @property
    def collapsed(self) -> bool:
        return self.disclosure is not None and not self.card.isVisibleTo(self)

    def set_collapsed(self, collapsed: bool) -> None:
        """Hide the box (the title stays, its arrow pointing right) or show it again."""
        if self.disclosure is None:
            return
        self.card.setVisible(not collapsed)
        self.disclosure.blockSignals(True)
        self.disclosure.setChecked(not collapsed)
        self.disclosure.blockSignals(False)
        self.disclosure.setIcon(chevron_icon(down=not collapsed, color=self.title_label.palette().color(
            QtGui.QPalette.ColorRole.WindowText)))

    def eventFilter(self, watched: QtCore.QObject, event: QtCore.QEvent) -> bool:
        if (
            watched is self.title_label
            and self.disclosure is not None
            and event.type() == QtCore.QEvent.Type.MouseButtonRelease
        ):
            self.disclosure.toggle()
            return True
        return super().eventFilter(watched, event)

    def add_header_widget(self, widget: QWidget) -> None:
        """Put *widget* at the right end of the title's row - small buttons that act on the box below."""
        layout = self.layout()
        header = getattr(self, "_header", None)
        if header is None:
            header = self._header = QHBoxLayout()
            header.setContentsMargins(0, 0, 0, 0)
            header.setSpacing(2)
            index = layout.indexOf(self.title_label)
            if index >= 0:
                layout.removeWidget(self.title_label)
                header.addWidget(self.title_label, 0, Qt.AlignmentFlag.AlignVCenter)
                header.addStretch(1)
                layout.insertLayout(index, header)
            else:  # a collapsible card: its header is the first item
                header = self._header = cast(QHBoxLayout, layout.itemAt(0).layout())
        header.addWidget(widget, 0, Qt.AlignmentFlag.AlignVCenter)


def square_toggle_icon(*, opened: bool, color: QtGui.QColor) -> QIcon:
    """Un quadratino con il segno meno (aperto) o più (chiuso), 12 px."""
    pixmap = QPixmap(48, 48)
    pixmap.fill(Qt.GlobalColor.transparent)
    painter = QtGui.QPainter(pixmap)
    try:
        painter.setRenderHint(QtGui.QPainter.RenderHint.Antialiasing)
        pen = QtGui.QPen(color)
        pen.setWidthF(3.5)
        painter.setPen(pen)
        painter.drawRoundedRect(QRectF(3, 3, 42, 42), 6, 6)
        pen.setWidthF(4.5)
        pen.setCapStyle(Qt.PenCapStyle.RoundCap)
        painter.setPen(pen)
        painter.drawLine(QtCore.QPointF(14, 24), QtCore.QPointF(34, 24))
        if not opened:
            painter.drawLine(QtCore.QPointF(24, 14), QtCore.QPointF(24, 34))
    finally:
        painter.end()
    return QIcon(pixmap)


#: La figura di una scheda strumento, in punti.
TOOL_PICTURE = 36


class ToolCard(QtWidgets.QPushButton):
    """Uno strumento come scheda: figura, nome e una riga su cosa fa.

    Copiata dalle domande dell'analisi guidata di ChartLibre (QuestionCard in
    app/widgets/guided_panel.py): sotto è un pulsante, quindi prende il fuoco e si
    clicca come uno; il suo testo resta vuoto e le etichette dentro disegnano le parole,
    a capo nella larghezza del pannello. ``text()`` dà comunque il nome, come un pulsante.
    """

    def __init__(self, picture: QPixmap, title: str, hint: str = "",
                 parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._title = title
        self.setObjectName("toolCard")
        self.setAccessibleName(title)
        if hint:
            self.setAccessibleDescription(hint)
        # macOS dispone un pulsante in un rettangolo più piccolo (lo spazio per l'anello
        # del fuoco): le schede impilate si sovrapporrebbero.
        self.setAttribute(Qt.WidgetAttribute.WA_LayoutUsesWidgetRect)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setAutoDefault(False)
        self.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Minimum)
        row = QHBoxLayout(self)
        row.setContentsMargins(10, 8, 10, 8)
        row.setSpacing(10)
        self.picture = QtWidgets.QLabel(self)
        self.picture.setPixmap(picture)
        self.picture.setFixedSize(TOOL_PICTURE, TOOL_PICTURE)
        row.addWidget(self.picture, 0, Qt.AlignmentFlag.AlignVCenter)
        words = QVBoxLayout()
        words.setSpacing(1)
        self.title_label = QtWidgets.QLabel(title, self)
        self.title_label.setObjectName("toolCardTitle")
        self.title_label.setWordWrap(True)
        words.addWidget(self.title_label)
        self.hint_label: QtWidgets.QLabel | None = None
        if hint:
            self.hint_label = QtWidgets.QLabel(hint, self)
            self.hint_label.setWordWrap(True)
            self.hint_label.setProperty("muted", True)
            self.hint_label.setObjectName("toolCardHint")
            words.addWidget(self.hint_label)
        row.addLayout(words, 1)
        for label in self.findChildren(QtWidgets.QLabel):
            label.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)

    def text(self) -> str:  # type: ignore[override]
        return self._title

    def hasHeightForWidth(self) -> bool:
        return True

    def heightForWidth(self, width: int) -> int:
        layout = self.layout()
        return layout.heightForWidth(width) if layout is not None else super().heightForWidth(width)

    def sizeHint(self) -> QSize:
        layout = self.layout()
        return layout.sizeHint() if layout is not None else super().sizeHint()

    def minimumSizeHint(self) -> QSize:
        layout = self.layout()
        return layout.minimumSize() if layout is not None else super().minimumSizeHint()


class StepBar(QWidget):
    """La barretta dei passi della guida: un trattino per passo, quelli fatti nel colore
    d'accento, quello attuale nel colore della sua pagina, gli altri grigi.
    Dice dove sei senza scrivere il numero."""

    SEGMENT = 18
    GAP = 4
    HEIGHT = 4

    def __init__(self, count: int, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._count = count
        self._current = 0
        self._colour = QtGui.QColor("#2f6fe4")
        self.setFixedSize(count * self.SEGMENT + (count - 1) * self.GAP, self.HEIGHT + 2)

    def set_current(self, index: int, colour: str) -> None:
        self._current = index
        self._colour = QtGui.QColor(colour)
        self.setAccessibleName(f"{index + 1} / {self._count}")
        self.update()

    def paintEvent(self, _event: QtGui.QPaintEvent) -> None:
        painter = QtGui.QPainter(self)
        painter.setRenderHint(QtGui.QPainter.RenderHint.Antialiasing)
        painter.setPen(Qt.PenStyle.NoPen)
        palette = self.palette()
        accent = palette.color(QtGui.QPalette.ColorRole.Highlight)
        rest = QtGui.QColor(palette.color(QtGui.QPalette.ColorRole.WindowText))
        rest.setAlphaF(0.15)
        for index in range(self._count):
            if index < self._current:
                painter.setBrush(accent)
            elif index == self._current:
                painter.setBrush(self._colour)
            else:
                painter.setBrush(rest)
            x = index * (self.SEGMENT + self.GAP)
            painter.drawRoundedRect(QRectF(x, 1, self.SEGMENT, self.HEIGHT), 2, 2)
        painter.end()
