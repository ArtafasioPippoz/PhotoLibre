"""Le copertine degli eventi nella pagina Eventi: un riquadro per evento, con la sua
foto migliore (persone conosciute, qualità, voto) o la locandina del biglietto.
Cliccando una copertina la vista mostra solo quell'evento; il menu del tasto destro
cambia la copertina."""
from __future__ import annotations

import unicodedata
from pathlib import Path

from PySide6.QtCore import QSize, Qt
from PySide6.QtGui import QIcon, QImage, QPixmap
from PySide6.QtWidgets import QFileDialog, QListView, QListWidget, QListWidgetItem, QMenu

from photolibre import repository, thumbs
from photolibre.i18n import _

ROLE = Qt.ItemDataRole.UserRole
SIDE = 104  # lato della copertina: due per riga nella barra


def _square(image: QImage) -> QPixmap:
    """Ritaglio quadrato al centro, come le copertine degli album."""
    if image.isNull():
        return QPixmap()
    side = min(image.width(), image.height())
    image = image.copy((image.width() - side) // 2, (image.height() - side) // 2, side, side)
    return QPixmap.fromImage(image.scaled(SIDE, SIDE, Qt.AspectRatioMode.IgnoreAspectRatio,
                                          Qt.TransformationMode.SmoothTransformation))


def _plain(text: str) -> str:
    """Il testo da confrontare: minuscolo e senza accenti («Città» trova «citta»)."""
    text = unicodedata.normalize("NFKD", text or "").casefold()
    return "".join(c for c in text if not unicodedata.combining(c))


class EventCovers(QListWidget):
    """L'album degli eventi. `main` è la finestra principale (catalogo, filtro per
    evento, foto selezionate)."""

    def __init__(self, main) -> None:
        super().__init__()
        self.main = main
        self.setViewMode(QListView.ViewMode.IconMode)
        self.setIconSize(QSize(SIDE, SIDE))
        self.setGridSize(QSize(SIDE + 16, SIDE + 44))
        self.setResizeMode(QListView.ResizeMode.Adjust)
        self.setMovement(QListView.Movement.Static)
        self.setWordWrap(True)
        self.setUniformItemSizes(True)
        self.setMinimumHeight(SIDE * 2 + 100)
        # Più copertine con ⌘ o Maiuscole: per sciogliere più eventi insieme.
        self.setSelectionMode(QListWidget.SelectionMode.ExtendedSelection)
        self.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.customContextMenuRequested.connect(self._menu)
        self.itemClicked.connect(self._chosen)
        self.loader = thumbs.Loader(threads=2, parent=self)
        self.loader.ready.connect(self._ready)
        self._waiting: dict[tuple, list[QListWidgetItem]] = {}
        self._search = ""  # «Cerca evento»: mostra solo le copertine che lo contengono

    # ----------------------------------------------------------------
    def refresh(self) -> None:
        """Rilegge eventi e copertine dal catalogo."""
        catalog = self.main.catalog
        self.loader.drop_pending()
        self._waiting.clear()
        self.blockSignals(True)
        self.clear()
        if catalog is None:
            self.blockSignals(False)
            return
        counts = {name: n for name, n in repository.events(catalog).items() if n}
        covers = repository.event_covers(catalog)
        wanted = self.main.event_box.currentData()
        for name, count in counts.items():
            item = QListWidgetItem(_("{0}\n{1} photos").format(name, count))
            item.setData(ROLE, name)
            item.setToolTip(name)
            item.setSizeHint(QSize(SIDE + 16, SIDE + 44))
            self.addItem(item)
            self._cover(item, covers.get(name))
            if name == wanted:
                item.setSelected(True)
        self.blockSignals(False)
        self.search(self._search)

    def search(self, text: str) -> int:
        """Mostra solo gli eventi col testo nel nome (senza badare a maiuscole e accenti,
        ogni parola in qualunque ordine). Ritorna quanti se ne vedono."""
        self._search = text
        words = _plain(text).split()
        shown = 0
        for row in range(self.count()):
            item = self.item(row)
            name = _plain(item.data(ROLE))
            hidden = not all(word in name for word in words)
            item.setHidden(hidden)
            shown += not hidden
        return shown

    def _cover(self, item: QListWidgetItem, cover: dict | None) -> None:
        if cover is None:
            return
        if "file" in cover:
            item.setIcon(QIcon(_square(QImage(str(cover["file"])))))
            return
        request = (cover["path"], cover["rotation"], None, SIDE * 2, SIDE * 2)
        image = self.loader.request(request)
        if image is not None:
            item.setIcon(QIcon(_square(image)))
        else:
            self._waiting.setdefault(request, []).append(item)

    def _ready(self, request: tuple, image: QImage) -> None:
        for item in self._waiting.pop(request, []):
            item.setIcon(QIcon(_square(image)))

    # ----------------------------------------------------------------
    def _chosen(self, item: QListWidgetItem) -> None:
        """La vista mostra solo l'evento cliccato; un secondo clic li mostra tutti. Con
        più copertine scelte (per sciogliere) il filtro non cambia."""
        if len(self.selectedItems()) > 1:
            return
        box = self.main.event_box
        name = item.data(ROLE)
        index = 0 if box.currentData() == name else box.findData(name)
        box.setCurrentIndex(max(index, 0))
        if index <= 0:
            self.clearSelection()

    def current_event(self) -> str | None:
        """L'evento della copertina scelta, se ce n'è una sola."""
        items = self.selectedItems()
        return items[0].data(ROLE) if len(items) == 1 else None

    def chosen_events(self) -> list[str]:
        """Gli eventi delle copertine scelte, nell'ordine dell'album."""
        return [self.item(r).data(ROLE) for r in range(self.count())
                if self.item(r).isSelected()]

    def _menu(self, point) -> None:
        item = self.itemAt(point)
        if item is None:
            return
        name = item.data(ROLE)
        menu = QMenu(self)
        selected = [i for i in self.main.selected_ids()
                    if self.main._events.get(i) == name]
        use = menu.addAction(_("Use the selected photo as cover"))
        use.setEnabled(len(selected) == 1)
        if len(selected) != 1:
            use.setToolTip(_("Select one photo of this event first"))
        picture = menu.addAction(_("Cover from an image or a ticket…"))
        automatic = menu.addAction(_("Automatic cover"))
        menu.addSeparator()
        rename = menu.addAction(_("Rename event…"))
        many = self.chosen_events() if item.isSelected() else [name]
        dissolve = menu.addAction(_("Dissolve event") if len(many) == 1 else
                                  _("Dissolve {0} events").format(len(many)))
        chosen = menu.exec(self.viewport().mapToGlobal(point))
        if chosen is rename:
            self.main.rename_event(name)
            return
        if chosen is dissolve:
            self.main.dissolve_event(many)
            return
        if chosen is use:
            repository.set_cover(self.main.catalog, name, photo_id=selected[0])
        elif chosen is picture:
            if not self._from_file(name):
                return
        elif chosen is automatic:
            repository.set_cover(self.main.catalog, name)
        else:
            return
        self.refresh()

    def _from_file(self, name: str) -> bool:
        path, _filter = QFileDialog.getOpenFileName(
            self, _("Cover of “{0}”").format(name), str(Path.home()),
            _("Images and tickets (*.jpg *.jpeg *.png *.heic *.webp *.pdf)"))
        if not path:
            return False
        if path.lower().endswith(".pdf"):
            from photolibre import tickets
            found = [e for e in tickets.read(Path(path)) if e.get("poster") is not None]
            if not found:
                self.main.status.setText(_("No picture of the event in this PDF."))
                return False
            image = found[0]["poster"]
        else:
            image = thumbs.base_image(path)
        repository.set_cover(self.main.catalog, name, image=image)
        return True
