"""Le altre due viste della schermata principale: il mosaico di miniature (come i volti
nella finestra Persone) e la foto singola. Selezione, filtri e ordine restano quelli
della tabella: qui si mostrano soltanto.
"""
from __future__ import annotations

from PySide6.QtCore import QItemSelectionModel, QPoint, QRect, QRectF, QSize, Qt, QTimer, Signal
from PySide6.QtGui import (
    QColor, QFont, QFontMetrics, QIcon, QImage, QPainter, QPalette, QPen, QPixmap,
)
from PySide6.QtWidgets import (
    QApplication, QHBoxLayout, QLabel, QListView, QListWidget, QListWidgetItem, QSizePolicy,
    QStyle, QStyledItemDelegate, QStyleOptionViewItem, QVBoxLayout, QWidget,
)

from photolibre import SVG, sidebar, thumbs
from photolibre.i18n import _

SIZE = 140  # lato delle miniature

ID = Qt.ItemDataRole.UserRole
SOURCE = Qt.ItemDataRole.UserRole + 1  # (percorso, rotazione)
INFO = Qt.ItemDataRole.UserRole + 2  # dict: rating, quality, level, date, duplicate, faces
FACE_COLOUR = QColor(48, 209, 88)  # il verde dei riquadri dei volti, come nell'anteprima

TEXT_LINES = 2  # sotto la miniatura: il nome, poi voto · qualità · data
LINE = 17
PAD = 6


def _dark() -> bool:
    return QApplication.palette().window().color().lightness() < 128


class Tile(QStyledItemDelegate):
    """Una cella del mosaico: la miniatura, il nome e una riga di informazioni
    (il voto con la sua icona, la qualità con il pallino colorato, la data); in alto a
    destra un segno se la foto ha doppioni."""

    def sizeHint(self, option, index) -> QSize:  # noqa: N802
        return QSize(SIZE + 2 * PAD, SIZE + 2 * PAD + TEXT_LINES * LINE)

    def paint(self, painter: QPainter, option: QStyleOptionViewItem, index) -> None:
        painter.save()
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        palette = option.palette
        rect = option.rect.adjusted(2, 2, -2, -2)
        selected = bool(option.state & QStyle.StateFlag.State_Selected)
        if selected:
            colour = QColor(palette.color(QPalette.ColorRole.Highlight))
            colour.setAlphaF(.22)
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(colour)
            painter.drawRoundedRect(QRectF(rect), 8, 8)
        elif option.state & QStyle.StateFlag.State_MouseOver:
            colour = QColor(palette.color(QPalette.ColorRole.WindowText))
            colour.setAlphaF(.06)
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(colour)
            painter.drawRoundedRect(QRectF(rect), 8, 8)

        # la miniatura, centrata nel suo quadrato
        square = QRect(rect.left() + (rect.width() - SIZE) // 2, rect.top() + PAD - 2, SIZE, SIZE)
        icon = index.data(Qt.ItemDataRole.DecorationRole)
        picture = square
        if isinstance(icon, QIcon) and not icon.isNull():
            icon.paint(painter, square, Qt.AlignmentFlag.AlignCenter)
            real = icon.actualSize(square.size())
            picture = QRect(square.left() + (SIZE - real.width()) // 2,
                            square.top() + (SIZE - real.height()) // 2, real.width(), real.height())
        info = index.data(INFO) or {}
        dark = _dark()

        # i volti della persona scelta nel pannello Persone, quando la miniatura c'è
        mosaic = self.parent()
        loaded = (isinstance(icon, QIcon) and not icon.isNull()
                  and icon.cacheKey() != getattr(mosaic, "_blank", QIcon()).cacheKey())
        if info.get("faces") and loaded:
            pen = QPen(FACE_COLOUR, 2)
            painter.setPen(pen)
            painter.setBrush(Qt.BrushStyle.NoBrush)
            for x, y, w, h in info["faces"]:
                box = QRectF(picture.left() + x * picture.width(),
                             picture.top() + y * picture.height(),
                             w * picture.width(), h * picture.height())
                painter.drawRoundedRect(box.intersected(QRectF(picture)), 3, 3)

        if info.get("duplicate"):
            badge = QRect(picture.right() - 22, picture.top() + 4, 18, 18)
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor(0, 0, 0, 120))
            painter.drawRoundedRect(QRectF(badge), 5, 5)
            painter.drawPixmap(badge.adjusted(3, 3, -3, -3),
                               SVG.pixmap(SVG.monochrome(SVG.ICONS["twins"], "#ffffff"),
                                          "#ffffff", 12))

        text = palette.color(QPalette.ColorRole.Text)
        muted = QColor(text)
        muted.setAlphaF(.6)
        top = square.bottom() + 4
        width = rect.width() - 2 * PAD
        left = rect.left() + PAD

        font = QFont(option.font)
        font.setPointSizeF(font.pointSizeF() - 1)
        painter.setFont(font)
        metrics = QFontMetrics(font)
        painter.setPen(text)
        name = metrics.elidedText(index.data(Qt.ItemDataRole.DisplayRole) or "",
                                  Qt.TextElideMode.ElideMiddle, width)
        painter.drawText(QRect(left, top, width, LINE), Qt.AlignmentFlag.AlignCenter, name)

        # seconda riga: [voto] [● qualità] data, centrata
        small = QFont(font)
        small.setPointSizeF(font.pointSizeF() - 1)
        painter.setFont(small)
        metrics = QFontMetrics(small)
        parts: list[tuple[str, object]] = []  # ("icon", QIcon) | ("dot", (colore, testo)) | ("text", str)
        if info.get("rating"):
            parts.append(("icon", sidebar.rating_icon(info["rating"], dark)))
        if info.get("quality") is not None:
            level = info.get("level")
            colour = sidebar.quality_colour(level, dark) if level else muted
            parts.append(("dot", (colour, str(round(info["quality"])))))
        if info.get("date"):
            parts.append(("text", info["date"]))
        gap, icon_size, dot = 6, 13, 7

        def part_width(kind, value) -> int:
            if kind == "icon":
                return icon_size
            if kind == "dot":
                return dot + 3 + metrics.horizontalAdvance(value[1])
            return metrics.horizontalAdvance(value)

        total = sum(part_width(*part) for part in parts) + gap * max(len(parts) - 1, 0)
        if total > width and parts and parts[-1][0] == "text":
            parts.pop()  # la data non ci sta: meglio voto e qualità interi
            total = sum(part_width(*part) for part in parts) + gap * max(len(parts) - 1, 0)
        x = left + max((width - total) // 2, 0)
        line = QRect(left, top + LINE, width, LINE)
        middle = line.center().y()
        for kind, value in parts:
            if kind == "icon":
                value.paint(painter, QRect(x, middle - icon_size // 2, icon_size, icon_size))
            elif kind == "dot":
                colour, label = value
                painter.setPen(Qt.PenStyle.NoPen)
                painter.setBrush(colour)
                painter.drawEllipse(QRectF(x, middle - dot / 2 + .5, dot, dot))
                bold = QFont(small)
                bold.setBold(True)
                painter.setFont(bold)
                painter.setPen(colour)
                painter.drawText(QRect(x + dot + 3, line.top(), 60, LINE),
                                 Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft, label)
                painter.setFont(small)
            else:
                painter.setPen(muted)
                painter.drawText(QRect(x, line.top(), width, LINE),
                                 Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft, value)
            x += part_width(kind, value) + gap
        painter.restore()


class Mosaic(QListWidget):
    """Miniature in griglia. Si leggono in secondo piano, solo quelle che si vedono (più
    una riga sopra e sotto): scorrere resta fluido anche durante un'analisi."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setViewMode(QListView.ViewMode.IconMode)
        self.setIconSize(QSize(SIZE, SIZE))
        self.setGridSize(QSize(SIZE + 2 * PAD + 4, SIZE + 2 * PAD + TEXT_LINES * LINE + 4))
        self.setItemDelegate(Tile(self))
        self.setMouseTracking(True)
        self.setResizeMode(QListView.ResizeMode.Adjust)
        self.setMovement(QListView.Movement.Static)
        self.setUniformItemSizes(True)
        self.setLayoutMode(QListView.LayoutMode.Batched)  # migliaia di celle senza attese
        self.setBatchSize(2000)
        self.setSelectionMode(QListWidget.SelectionMode.ExtendedSelection)
        self.setVerticalScrollMode(QListView.ScrollMode.ScrollPerPixel)
        blank = QPixmap(SIZE, SIZE)
        blank.fill(Qt.GlobalColor.transparent)
        self._blank = QIcon(blank)
        self._shown: list[tuple] = []
        self._items: dict[int, QListWidgetItem] = {}  # id -> cella
        self._position: dict[int, int] = {}  # id -> posto in _shown
        self._waiting: dict[tuple, set[int]] = {}  # richiesta -> id delle celle
        self._icons: dict[tuple, QIcon] = {}
        self.loader = thumbs.Loader(threads=2, parent=self)
        self.loader.ready.connect(self._arrived)
        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.setInterval(30)
        self._timer.timeout.connect(self._load_visible)
        self.verticalScrollBar().valueChanged.connect(lambda _unused: self._timer.start())

    def _request(self, source: tuple) -> tuple:
        side = round(SIZE * self.devicePixelRatioF())
        path, rotation = source
        return (path, rotation, None, side, side)

    def set_photos(self, photos: list[tuple[int, str, str, int, dict]]) -> None:
        """photos: (id, nome, percorso, rotazione, info), nell'ordine in cui mostrarle;
        info: rating, quality, level, date, duplicate (vedi Tile)."""
        if photos == self._shown:
            return
        old = self._shown
        self._shown = photos
        same_start = len(photos) > len(old) and photos[:len(old)] == old
        self.blockSignals(True)
        if same_start:  # foto aggiunte in fondo (importazione in corso): solo quelle
            for photo in photos[len(old):]:
                self._add(*photo)
        else:
            position = self.verticalScrollBar().value()
            self.clear()
            self._items = {}
            self._position = {}
            self._waiting = {}
            self.loader.drop_pending()
            for photo in photos:
                self._add(*photo)
            self.verticalScrollBar().setValue(position)
        self.blockSignals(False)
        self._timer.start()

    def _add(self, row_id: int, name: str, path: str, rotation: int, info: dict) -> None:
        item = QListWidgetItem(self._icons.get((path, rotation), self._blank), name)
        item.setData(ID, row_id)
        item.setData(INFO, info)
        item.setData(SOURCE, (path, rotation))
        item.setToolTip(path)
        self.addItem(item)
        self._items[row_id] = item
        self._position[row_id] = self.count() - 1

    def update_info(self, row_id: int, info: dict) -> None:
        """Voto e altri dati di una cella cambiati, senza rifare la griglia."""
        item = self._items.get(row_id)
        if item is None:
            return
        item.setData(INFO, info)
        i = self._position.get(row_id)
        if i is not None and i < len(self._shown):
            self._shown[i] = (*self._shown[i][:4], info)

    def selected_ids(self) -> set[int]:
        return {item.data(ID) for item in self.selectedItems()}

    def current_id(self) -> int | None:
        item = self.currentItem()
        return item.data(ID) if item else None

    def select(self, ids: set[int], current: int | None) -> None:
        self.blockSignals(True)
        item = self._items.get(current) if current is not None else None
        if item is not None:
            self.setCurrentItem(item, QItemSelectionModel.SelectionFlag.NoUpdate)
        if self.selected_ids() != ids:
            self.clearSelection()
            for row_id in ids:
                chosen = self._items.get(row_id)
                if chosen is not None:
                    chosen.setSelected(True)
        self.blockSignals(False)
        self.viewport().update()
        if self.currentItem() is not None:
            self.scrollToItem(self.currentItem())

    def _visible_range(self) -> range:
        """Le celle che si vedono, più una fila sopra e una sotto."""
        if not self.count():
            return range(0)
        area = self.viewport().rect()
        grid = self.gridSize()
        columns = max(1, area.width() // max(1, grid.width()))
        first = self.indexAt(area.topLeft() + QPoint(PAD, PAD)).row()
        if first < 0:  # tra due celle: si cerca la prima riga che si vede
            first = max(0, (self.verticalScrollBar().value() // max(1, grid.height())) * columns)
        rows = area.height() // max(1, grid.height()) + 3
        first = max(0, first - columns)
        return range(first, min(self.count(), first + rows * columns))

    def _load_visible(self) -> None:
        if not self.isVisible():
            return
        self.loader.drop_pending()  # quelle non più in vista non servono adesso
        for i in self._visible_range():
            item = self.item(i)
            source = item.data(SOURCE)
            icon = self._icons.get(source)
            if icon is not None:
                if item.icon().cacheKey() != icon.cacheKey():
                    item.setIcon(icon)
                continue
            request = self._request(source)
            image = self.loader.request(request)
            if image is not None:
                self._store(source, image)
                item.setIcon(self._icons[source])
            else:
                self._waiting.setdefault(request, set()).add(item.data(ID))

    def _store(self, source: tuple, image: QImage) -> None:
        if image.isNull():
            self._icons[source] = self._blank
            return
        pixmap = QPixmap.fromImage(image)
        pixmap.setDevicePixelRatio(self.devicePixelRatioF())
        self._icons[source] = QIcon(pixmap)
        if len(self._icons) > 6000:  # le più vecchie: si rileggono dalla cache se servono
            for key in list(self._icons)[:1000]:
                del self._icons[key]

    def _arrived(self, request: tuple, image: QImage) -> None:
        source = (request[0], request[1])
        self._store(source, image)
        for row_id in self._waiting.pop(request, []):
            item = self._items.get(row_id)
            if item is not None:
                item.setIcon(self._icons[source])

    def forget(self, path: str) -> None:
        """La foto è cambiata (ruotata, regolata): la miniatura si rilegge."""
        for key in [k for k in self._icons if k[0] == path]:
            del self._icons[key]
        thumbs.memory.forget(path)
        self._timer.start()

    def showEvent(self, event) -> None:  # noqa: N802
        super().showEvent(event)
        self._timer.start()

    def resizeEvent(self, event) -> None:  # noqa: N802
        super().resizeEvent(event)
        self._timer.start()


class SinglePhoto(QWidget):
    """Una foto grande, con precedente e successiva (anche con le frecce)."""

    step = Signal(int)  # -1 la precedente, +1 la successiva
    opened = Signal()   # doppio clic: l'editor

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        column = QVBoxLayout(self)
        column.setContentsMargins(0, 0, 0, 0)
        self.image = QLabel()
        self.image.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.image.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Ignored)
        column.addWidget(self.image, 1)
        row = QHBoxLayout()
        self.previous = sidebar.button("‹", lambda: self.step.emit(-1), _("Previous photo"))
        self.following = sidebar.button("›", lambda: self.step.emit(1), _("Next photo"))
        self.name = QLabel()
        self.name.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.name.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        row.addWidget(self.previous)
        row.addWidget(self.name, 1)
        row.addWidget(self.following)
        column.addLayout(row)
        self._pixmap = QPixmap()

    def show_photo(self, pixmap: QPixmap, name: str, message: str = "") -> None:
        self._pixmap = pixmap
        self.name.setText(name)
        if pixmap.isNull():
            self.image.setPixmap(QPixmap())
            self.image.setText(message)
        else:
            self._fit()

    def _fit(self) -> None:
        if self._pixmap.isNull():
            return
        size = self.image.size()
        if size.width() < self._pixmap.width() or size.height() < self._pixmap.height():
            self.image.setPixmap(self._pixmap.scaled(
                size, Qt.AspectRatioMode.KeepAspectRatio,
                Qt.TransformationMode.SmoothTransformation))
        else:
            self.image.setPixmap(self._pixmap)

    def resizeEvent(self, event) -> None:  # noqa: N802
        super().resizeEvent(event)
        self._fit()

    def keyPressEvent(self, event) -> None:  # noqa: N802
        if event.key() in (Qt.Key.Key_Left, Qt.Key.Key_Up):
            self.step.emit(-1)
        elif event.key() in (Qt.Key.Key_Right, Qt.Key.Key_Down):
            self.step.emit(1)
        else:
            super().keyPressEvent(event)

    def mouseDoubleClickEvent(self, event) -> None:  # noqa: N802
        self.opened.emit()
