"""Le altre due viste della schermata principale: il mosaico di miniature (come i volti
nella finestra Persone) e la foto singola. Selezione, filtri e ordine restano quelli
della tabella: qui si mostrano soltanto.
"""
from __future__ import annotations

from PySide6.QtCore import QSize, Qt, QTimer, Signal
from PySide6.QtGui import QIcon, QPixmap
from PySide6.QtWidgets import (
    QHBoxLayout, QLabel, QListView, QListWidget, QListWidgetItem, QSizePolicy, QVBoxLayout,
    QWidget,
)

from photolibre import sidebar
from photolibre.duplicates_view import thumbnail
from photolibre.i18n import _

SIZE = 140  # lato delle miniature
PER_TICK = 4  # miniature lette a ogni giro: la finestra resta pronta

ID = Qt.ItemDataRole.UserRole
SOURCE = Qt.ItemDataRole.UserRole + 1  # (percorso, rotazione)


class Mosaic(QListWidget):
    """Miniature in griglia; si leggono solo quelle che si vedono."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setViewMode(QListView.ViewMode.IconMode)
        self.setIconSize(QSize(SIZE, SIZE))
        self.setGridSize(QSize(SIZE + 12, SIZE + 30))
        self.setResizeMode(QListView.ResizeMode.Adjust)
        self.setMovement(QListView.Movement.Static)
        self.setUniformItemSizes(True)
        self.setSelectionMode(QListWidget.SelectionMode.ExtendedSelection)
        self.setVerticalScrollMode(QListView.ScrollMode.ScrollPerPixel)
        blank = QPixmap(SIZE, SIZE)
        blank.fill(Qt.GlobalColor.transparent)
        self._blank = QIcon(blank)
        self._shown: list[tuple] = []
        self._loaded: set[int] = set()
        self._icons: dict[tuple, QIcon] = {}
        self._timer = QTimer(self)
        self._timer.timeout.connect(self._load_some)
        self.verticalScrollBar().valueChanged.connect(lambda _unused: self._timer.start(0))

    def set_photos(self, photos: list[tuple[int, str, str, int]]) -> None:
        """photos: (id, nome, percorso, rotazione), nell'ordine in cui mostrarle."""
        if photos == self._shown:
            return
        self._shown = photos
        self._loaded = set()
        self.blockSignals(True)
        self.clear()
        for row_id, name, path, rotation in photos:
            item = QListWidgetItem(self._icons.get((path, rotation), self._blank), name)
            item.setData(ID, row_id)
            item.setData(SOURCE, (path, rotation))
            item.setToolTip(path)
            self.addItem(item)
        self.blockSignals(False)
        self._timer.start(0)

    def selected_ids(self) -> set[int]:
        return {item.data(ID) for item in self.selectedItems()}

    def current_id(self) -> int | None:
        item = self.currentItem()
        return item.data(ID) if item else None

    def select(self, ids: set[int], current: int | None) -> None:
        self.blockSignals(True)
        for i in range(self.count()):
            item = self.item(i)
            if item.data(ID) == current:
                self.setCurrentItem(item)
        for i in range(self.count()):
            item = self.item(i)
            item.setSelected(item.data(ID) in ids)
        self.blockSignals(False)
        self.viewport().update()
        if self.currentItem() is not None:
            self.scrollToItem(self.currentItem())

    def _load_some(self) -> None:
        if not self.isVisible():
            self._timer.stop()
            return
        area = self.viewport().rect()
        done = 0
        for i in range(self.count()):
            if i in self._loaded or not self.visualItemRect(self.item(i)).intersects(area):
                continue
            source = self.item(i).data(SOURCE)
            if source not in self._icons:
                pixmap = thumbnail(*source)
                self._icons[source] = QIcon(pixmap) if not pixmap.isNull() else self._blank
                done += 1
            self.item(i).setIcon(self._icons[source])
            self._loaded.add(i)
            if done >= PER_TICK:
                return
        self._timer.stop()

    def showEvent(self, event) -> None:  # noqa: N802
        super().showEvent(event)
        self._timer.start(0)

    def resizeEvent(self, event) -> None:  # noqa: N802
        super().resizeEvent(event)
        self._timer.start(0)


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
