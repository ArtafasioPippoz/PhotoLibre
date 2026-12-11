"""Finestra di anteprima: foto grande, zoom, frecce e regolazioni.

I calcoli si fanno in un secondo thread: prima su una copia ridotta, poi, se si
ingrandisce oltre la sua risoluzione, sulla foto intera. Le regolazioni si salvano
nel catalogo; il file originale non viene mai scritto.
"""
from __future__ import annotations

import numpy as np
from PIL import Image, ImageOps
from PySide6.QtCore import (
    QEvent, QObject, QPointF, QRect, QRectF, QRunnable, Qt, QThreadPool, QTimer, Signal,
)
from PySide6.QtGui import (
    QBrush, QColor, QCursor, QImage, QKeySequence, QPainter, QPen, QPixmap, QPolygonF,
    QShortcut,
)
from PySide6.QtWidgets import (
    QApplication, QCheckBox, QComboBox, QGraphicsItem, QGraphicsPixmapItem, QGraphicsRectItem,
    QGraphicsScene, QGraphicsSimpleTextItem, QGraphicsView, QInputDialog,
    QHBoxLayout, QLabel, QMenu, QMessageBox, QRubberBand, QSlider, QVBoxLayout, QWidget,
)

from photolibre import adjust, labels, openwith, sidebar
from photolibre import tools
from photolibre.i18n import _

PREVIEW_SIDE = 1600
PANEL_WIDTH = 300


def to_qimage(rgb: np.ndarray) -> QImage:
    h, w = rgb.shape[:2]
    return QImage(rgb.data, w, h, 3 * w, QImage.Format.Format_RGB888).copy()


class Histogram(QWidget):
    """Quanti pixel per ogni livello di rosso, verde e blu."""

    def __init__(self) -> None:
        super().__init__()
        self.counts: np.ndarray | None = None
        self.setFixedHeight(72)

    def set_counts(self, counts: np.ndarray | None) -> None:
        self.counts = counts
        self.update()

    def paintEvent(self, _event) -> None:  # noqa: N802
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(127, 127, 127, 30))
        painter.drawRoundedRect(self.rect(), 8, 8)
        if self.counts is None:
            return
        # I picchi di nero o bianco puro non devono schiacciare tutto il resto.
        top = max(1.0, float(np.percentile(self.counts[:, 1:255], 99)))
        w, h = self.width() - 8, self.height() - 8
        for channel, colour in enumerate(((255, 69, 58), (48, 209, 88), (10, 132, 255))):
            points = [QPointF(4, h + 4)]
            points += [QPointF(4 + w * i / 255, h + 4 - h * min(1.0, v / top))
                       for i, v in enumerate(self.counts[channel])]
            points.append(QPointF(w + 4, h + 4))
            painter.setBrush(QColor(*colour, 100))
            painter.drawPolygon(QPolygonF(points))


class ImageView(QGraphicsView):
    """La foto, con zoom (rotella o pizzico), trascinamento e selezione del ritaglio.

    La scena è sempre in pixel della foto intera, qualunque copia si stia mostrando.
    """

    zoomed = Signal()
    cropped = Signal(float, float, float, float)  # frazioni della foto mostrata
    face_clicked = Signal(int)

    def __init__(self) -> None:
        super().__init__()
        self.setScene(QGraphicsScene(self))
        self.item = QGraphicsPixmapItem()
        self.item.setTransformationMode(Qt.TransformationMode.SmoothTransformation)
        self.scene().addItem(self.item)
        self.setDragMode(QGraphicsView.DragMode.ScrollHandDrag)
        self.setTransformationAnchor(QGraphicsView.ViewportAnchor.AnchorUnderMouse)
        self.setResizeAnchor(QGraphicsView.ViewportAnchor.AnchorViewCenter)
        self.setBackgroundBrush(QColor(28, 28, 30))
        self.setFrameShape(QGraphicsView.Shape.NoFrame)
        self.fitted = True
        self.cropping = False
        self._band = QRubberBand(QRubberBand.Shape.Rectangle, self.viewport())
        self._origin = None
        self._faces: list[tuple[int, tuple, str]] = []  # (id, riquadro in frazioni, nome)
        self._face_items: list[QGraphicsItem] = []

    def set_faces(self, found: list[tuple[int, tuple, str]]) -> None:
        self._faces = found
        self._draw_faces()

    def _draw_faces(self) -> None:
        for item in self._face_items:
            self.scene().removeItem(item)
        self._face_items = []
        whole = self.scene().sceneRect()
        if whole.isEmpty() or self.item.pixmap().isNull():
            return
        pen = QPen(QColor(48, 209, 88), 2)
        pen.setCosmetic(True)  # stesso spessore a qualunque ingrandimento
        for face_id, (x, y, w, h), name in self._faces:
            if x + w <= 0 or y + h <= 0 or x >= 1 or y >= 1:
                continue  # ritagliato via
            box = QGraphicsRectItem(x * whole.width(), y * whole.height(),
                                    w * whole.width(), h * whole.height())
            box.setPen(pen)
            box.setData(0, face_id)
            box.setToolTip((name or _("Unnamed")) + _(" — click to change"))
            self.scene().addItem(box)
            self._face_items.append(box)
            if name:
                label = QGraphicsSimpleTextItem(name)
                label.setFlag(QGraphicsItem.GraphicsItemFlag.ItemIgnoresTransformations)
                label.setBrush(QBrush(QColor("white")))
                label.setPen(QPen(QColor(0, 0, 0, 160), 0.6))
                font = label.font()
                font.setBold(True)
                font.setPointSize(13)
                label.setFont(font)
                label.setPos(x * whole.width(), (y + h) * whole.height())
                self.scene().addItem(label)
                self._face_items.append(label)

    def face_at(self, position) -> int | None:
        """Il volto sotto un punto della vista; tra riquadri sovrapposti il più piccolo."""
        point = self.mapToScene(position)
        hits = [i for i in self._face_items
                if isinstance(i, QGraphicsRectItem) and i.rect().contains(point)]
        if not hits:
            return None
        return min(hits, key=lambda i: i.rect().width() * i.rect().height()).data(0)

    def set_image(self, image: QImage, full_width: float) -> None:
        """Mostra `image` grande quanto la foto intera (larga `full_width` pixel)."""
        scale = full_width / max(1, image.width())
        before = self.scene().sceneRect()
        self.item.setPixmap(QPixmap.fromImage(image))
        self.item.setScale(scale)
        rect = QRectF(0, 0, image.width() * scale, image.height() * scale)
        self.scene().setSceneRect(rect)
        self._draw_faces()
        # Cambiano le proporzioni (ritaglio, raddrizzamento): si riadatta. Piccole
        # differenze sono solo arrotondamenti tra copia ridotta e foto intera.
        if self.fitted or abs(before.width() - rect.width()) > rect.width() * 0.01 \
                or abs(before.height() - rect.height()) > rect.height() * 0.01:
            self.fit()

    def clear(self) -> None:
        self.item.setPixmap(QPixmap())
        self.set_faces([])

    def zoom_level(self) -> float:
        """Punti dello schermo per pixel della foto intera."""
        return self.transform().m11()

    def fit(self) -> None:
        self.fitted = True
        if not self.scene().sceneRect().isEmpty():
            self.fitInView(self.scene().sceneRect(), Qt.AspectRatioMode.KeepAspectRatio)
        self.zoomed.emit()

    def actual(self) -> None:
        """Un pixel della foto per ogni pixel dello schermo."""
        self.fitted = False
        scale = 1 / self.devicePixelRatioF()
        self.resetTransform()
        self.scale(scale, scale)
        self.zoomed.emit()

    def zoom(self, factor: float) -> None:
        target = self.zoom_level() * factor
        if 0.02 <= target <= 8:
            self.fitted = False
            self.scale(factor, factor)
            self.zoomed.emit()

    def wheelEvent(self, event) -> None:  # noqa: N802
        trackpad = not event.pixelDelta().isNull()
        if trackpad and not event.modifiers() & Qt.KeyboardModifier.ControlModifier:
            super().wheelEvent(event)  # due dita: scorre
            return
        if event.angleDelta().y():
            self.zoom(1.0015 ** event.angleDelta().y())
        event.accept()

    def viewportEvent(self, event) -> bool:  # noqa: N802
        if (event.type() == QEvent.Type.NativeGesture
                and event.gestureType() == Qt.NativeGestureType.ZoomNativeGesture):
            self.zoom(1 + event.value())
            return True
        return super().viewportEvent(event)

    def mouseDoubleClickEvent(self, event) -> None:  # noqa: N802
        if not self.cropping:
            self.actual() if self.fitted else self.fit()

    def resizeEvent(self, event) -> None:  # noqa: N802
        super().resizeEvent(event)
        if self.fitted:
            self.fit()

    # ---------- ritaglio ----------
    def set_cropping(self, on: bool) -> None:
        self.cropping = on
        self.setDragMode(QGraphicsView.DragMode.NoDrag if on
                         else QGraphicsView.DragMode.ScrollHandDrag)
        self.viewport().setCursor(Qt.CursorShape.CrossCursor if on
                                  else Qt.CursorShape.OpenHandCursor)
        self._band.hide()
        self._origin = None

    def mousePressEvent(self, event) -> None:  # noqa: N802
        if self.cropping and event.button() == Qt.MouseButton.LeftButton:
            self._origin = event.position().toPoint()
            self._band.setGeometry(self._origin.x(), self._origin.y(), 1, 1)
            self._band.show()
            return
        if event.button() == Qt.MouseButton.LeftButton:
            face = self.face_at(event.position().toPoint())
            if face is not None:
                self.face_clicked.emit(face)
                return
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event) -> None:  # noqa: N802
        if self.cropping and self._origin is not None:
            self._band.setGeometry(
                QRect(self._origin, event.position().toPoint()).normalized())
            return
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event) -> None:  # noqa: N802
        if self.cropping and self._origin is not None:
            area = self.mapToScene(self._band.geometry()).boundingRect()
            self._origin = None
            self._band.hide()
            whole = self.scene().sceneRect()
            area = area.intersected(whole)
            # Un semplice clic non ritaglia.
            if area.width() > whole.width() * 0.03 and area.height() > whole.height() * 0.03:
                self.cropped.emit(area.left() / whole.width(), area.top() / whole.height(),
                                  area.right() / whole.width(), area.bottom() / whole.height())
            return
        super().mouseReleaseEvent(event)


class _Signals(QObject):
    done = Signal(object, object, object, float)  # richiesta, immagine, istogramma, larghezza


class _Render(QRunnable):
    def __init__(self, request: tuple, source: Image.Image, params: dict,
                 full_width: int, signals: _Signals) -> None:
        super().__init__()
        self.args = (request, source, params, full_width, signals)

    def run(self) -> None:
        request, source, params, full_width, signals = self.args
        try:
            result = adjust.apply_array(np.asarray(source), params)
            counts = adjust.histogram(result[::2, ::2])
            # Quanto sarebbe larga la foto intera dopo ritaglio e raddrizzamento.
            width = result.shape[1] * full_width / source.width
            signals.done.emit(request, to_qimage(np.ascontiguousarray(result)), counts, width)
        except Exception as exc:  # per esempio memoria insufficiente
            print(_("Adjustment failed: {0}").format(exc))
            signals.done.emit(request, None, None, 0.0)


class _Label(QLabel):
    """Un'etichetta su cui si può fare doppio clic."""

    double_clicked = Signal()

    def mouseDoubleClickEvent(self, event) -> None:  # noqa: N802
        self.double_clicked.emit()


class PhotoViewer(QWidget):
    def __init__(self, main) -> None:
        super().__init__(main, Qt.WindowType.Window)
        self.main = main
        screen = QApplication.primaryScreen().availableGeometry()
        self.resize(min(1200, screen.width() - 60), min(800, screen.height() - 60))
        self.setMinimumSize(900, 520)

        self.photo_id: int | None = None
        self.sequence: list[int] = []
        self.params: dict = {}
        self.full: Image.Image | None = None  # la foto intera, dritta
        self.small: Image.Image | None = None
        self.before = False
        self.changed_plan = False  # chiudendo, la tabella ricalcola i nuovi nomi
        self._version = 0          # cresce a ogni cambiamento da ridisegnare
        self._drawn = {"small": -1, "full": -1}
        self._busy = False
        self.pool = QThreadPool(self)
        self.pool.setMaxThreadCount(1)
        self.signals = _Signals()
        self.signals.done.connect(self._rendered, Qt.ConnectionType.QueuedConnection)
        self._save_timer = QTimer(self)
        self._save_timer.setSingleShot(True)
        self._save_timer.setInterval(500)
        self._save_timer.timeout.connect(self.save)

        self._build()
        for keys, slot in (
            ("Left", lambda: self.step(-1)), ("Right", lambda: self.step(1)),
            ("Escape", self._escape), ("0", self.view.fit), ("1", self.view.actual),
            ("+", lambda: self.view.zoom(1.25)), ("=", lambda: self.view.zoom(1.25)),
            ("-", lambda: self.view.zoom(0.8)), ("R", self.rotate),
            *((key, lambda r=name: self.toggle_rating(r))
              for name, (*_unused, key) in sidebar.RATINGS.items()),
        ):
            QShortcut(QKeySequence(keys), self, activated=slot)

    # ---------- costruzione ----------
    def _build(self) -> None:
        outer = QHBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)

        left = QVBoxLayout()
        left.setContentsMargins(10, 10, 6, 8)
        left.setSpacing(8)
        self.view = ImageView()
        self.view.zoomed.connect(self._zoomed)
        self.view.cropped.connect(self._crop_chosen)
        self.view.face_clicked.connect(self.face_menu)
        self.view.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.view.customContextMenuRequested.connect(lambda _unused: self.show_open_menu())
        left.addWidget(self.view, 1)

        bar = QHBoxLayout()
        self.previous_btn = sidebar.glyph(
            sidebar.button("", lambda: self.step(-1), _("Previous (←)")), "chevron_left")
        self.previous_btn.setAccessibleName(_("Previous"))
        self.next_btn = sidebar.glyph(
            sidebar.button("", lambda: self.step(1), _("Next (→)")), "chevron_right")
        self.next_btn.setAccessibleName(_("Next"))
        self.position = QLabel("")
        self.rotate_btn = sidebar.glyph(
            sidebar.button(_("Rotate 90°"), self.rotate, _("Rotate (R)")), "rotate")
        for widget in (self.previous_btn, self.position, self.next_btn):
            bar.addWidget(widget)
        bar.addStretch(1)
        bar.addWidget(sidebar.button(_("Fit"), self.view.fit, _("Whole photo (0)")))
        bar.addWidget(sidebar.button("100%", self.view.actual, _("Actual size (1)")))
        bar.addSpacing(12)
        bar.addWidget(sidebar.button(_("Open with…"), self.show_open_menu,
                                     _("Opens the original file in another program")))
        bar.addWidget(self.rotate_btn)
        left.addLayout(bar)

        self.info = QLabel("")
        self.info.setProperty("muted", True)
        self.info.setWordWrap(True)
        left.addWidget(self.info)
        outer.addLayout(left, 1)

        column = QWidget()
        column.setFixedWidth(PANEL_WIDTH)
        right = QVBoxLayout(column)
        right.setContentsMargins(4, 10, 4, 8)
        right.setSpacing(8)
        self.histogram = Histogram()
        top = QVBoxLayout()
        top.setContentsMargins(0, 0, 10, 0)
        top.addWidget(self.histogram)
        self.rating_bar = sidebar.RatingBar()
        self.rating_bar.chosen.connect(self.rate)
        top.addWidget(self.rating_bar)
        right.addLayout(top)
        right.addWidget(self._controls(), 1)

        buttons = QHBoxLayout()
        buttons.setContentsMargins(0, 0, 10, 0)
        self.before_btn = sidebar.button(_("Before"), lambda: None,
                                         _("Hold to see the photo without adjustments"))
        self.before_btn.pressed.connect(lambda: self.set_before(True))
        self.before_btn.released.connect(lambda: self.set_before(False))
        buttons.addWidget(self.before_btn)
        buttons.addWidget(sidebar.button(_("Reset"), self.reset, _("Removes every adjustment")))
        right.addLayout(buttons)
        apply_row = QVBoxLayout()
        apply_row.setContentsMargins(0, 0, 10, 0)
        apply_row.addWidget(sidebar.button(
            _("Apply to selected"), self.apply_to_selected,
            _("Copies light, color, detail and effect to the rows selected in the table")))
        right.addLayout(apply_row)
        outer.addWidget(column)

    def _controls(self) -> sidebar.Panel:
        panel = sidebar.Panel()
        self.sliders: dict[str, QSlider] = {}
        self.values: dict[str, QLabel] = {}
        self.switches: dict[str, QCheckBox] = {}

        def slider(key: str) -> list:
            name, low, high = adjust.SLIDERS[key]
            title = _Label(name.split(" (")[0] if key == "straighten" else name)
            title.setToolTip(_("Double-click to reset"))
            value = _Label("0")
            value.setAlignment(Qt.AlignmentFlag.AlignRight)
            value.setFixedWidth(48)
            bar = QSlider(Qt.Orientation.Horizontal)
            bar.setRange(low, high)
            bar.setFocusPolicy(Qt.FocusPolicy.NoFocus)  # le frecce cambiano foto
            if key == "denoise":  # lento: si calcola al rilascio
                bar.setTracking(False)
            bar.valueChanged.connect(lambda v, k=key: self._set(k, v))
            for label in (title, value):
                label.double_clicked.connect(lambda b=bar: b.setValue(0))
            self.sliders[key], self.values[key] = bar, value
            return [(title, value), bar]

        def switch(key: str) -> QCheckBox:
            check = QCheckBox(adjust.SWITCHES[key])
            check.toggled.connect(lambda on, k=key: self._set(k, on))
            self.switches[key] = check
            return check

        # In cima, perché si accende e si spegne spesso.
        self.faces_check = QCheckBox(_("Show faces"))
        self.faces_check.setToolTip(_("Boxes and names; click a box to correct it"))
        self.faces_check.toggled.connect(lambda _unused: self.show_faces())
        panel.section(_("Faces"), self.faces_check)

        panel.section(_("Light and tone"), switch("auto_levels"), *(
            item for key in ("exposure", "brightness", "contrast", "gamma", "shadows",
                             "highlights", "clahe") for item in slider(key)))
        panel.section(_("Color"), switch("auto_wb"), *(
            item for key in ("temperature", "tint", "saturation", "hue")
            for item in slider(key)))
        denoise_note = QLabel(_("Judge noise at 100%."))
        denoise_note.setProperty("muted", True)
        panel.section(_("Detail"), *slider("sharpness"), *slider("denoise"), denoise_note)
        self.crop_btn = sidebar.button(_("Crop…"), self.start_crop,
                                       _("Drag a rectangle on the photo"))
        self.uncrop_btn = sidebar.button(_("Remove crop"), self.remove_crop)
        panel.section(_("Geometry"), *slider("straighten"), switch("flip"),
                      self.crop_btn, self.uncrop_btn)
        self.effect_box = QComboBox()
        for key, text in adjust.EFFECTS.items():
            self.effect_box.addItem(text, key)
        self.effect_box.setFocusPolicy(Qt.FocusPolicy.ClickFocus)
        self.effect_box.currentIndexChanged.connect(
            lambda: self._set("effect", self.effect_box.currentData()))
        panel.section(_("Effect"), self.effect_box)
        return panel

    # ---------- foto ----------
    def show_photo(self, photo_id: int, sequence: list[int] | None = None) -> None:
        self.save()
        if sequence is not None:
            self.sequence = sequence
        row = self.main.catalog.row(photo_id)
        if row is None:
            return
        self.photo_id = photo_id
        self.params = adjust.loads(row["edits"])
        self._stop_crop()
        self._load(row)
        self._show_controls()
        self._show_info()
        self.view.fitted = True
        self.show_faces()
        self._redraw()

    def _load(self, row) -> None:
        """Legge la foto intera, raddrizzata e con la rotazione confermata."""
        QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
        try:
            with Image.open(row["src_path"]) as im:
                full = tools.flatten(ImageOps.exif_transpose(im))
            if row["rotation"]:
                full = full.rotate(-row["rotation"], expand=True)
            small = full.copy()
            small.thumbnail((PREVIEW_SIDE, PREVIEW_SIDE), Image.Resampling.LANCZOS)
            self.full, self.small = full, small
        except Exception as exc:
            self.full = self.small = None
            self.view.clear()
            self.histogram.set_counts(None)
            self._load_error = _("Unreadable photo: {0}").format(exc)
        else:
            self._load_error = ""
        finally:
            QApplication.restoreOverrideCursor()

    def step(self, offset: int) -> None:
        # I filtri possono essere cambiati: se la foto è ancora in vista si usa l'ordine nuovo.
        visible = self.main.visible_ids()
        if self.photo_id in visible:
            self.sequence = visible
        if self.photo_id not in self.sequence:
            return
        index = self.sequence.index(self.photo_id) + offset
        if 0 <= index < len(self.sequence):
            self.show_photo(self.sequence[index])

    def _show_info(self) -> None:
        row = self.main.catalog.row(self.photo_id)
        self.setWindowTitle(row["file_name"])
        index = self.sequence.index(self.photo_id) if self.photo_id in self.sequence else -1
        self.position.setText(_("{0} of {1}")
            .format(index + 1, len(self.sequence)) if index >= 0 else "")
        self.previous_btn.setEnabled(index > 0)
        self.next_btn.setEnabled(0 <= index < len(self.sequence) - 1)
        self.rating_bar.set_current(row["rating"])
        parts = [row["file_name"], (row["date_taken"] or "")[:16]]
        if row["city"]:
            parts.append(row["city"])
        if self.full is not None:
            parts.append(f"{self.full.width}×{self.full.height}")
        if row["quality"] is not None:
            parts.append(_("quality {0}").format(row['quality'])
                         + (f" ({labels.show('quality_note', row['quality_note'])})"
                            if row["quality_note"] else ""))
        if row["persons"] is not None:
            parts.append(_("people {0}").format(row['persons']))
        if row["rotation"] is None and row["rot_suggested"]:
            parts.append(_("suggested rotation {0}°, not confirmed yet")
                .format(row['rot_suggested']))
        if self._load_error:
            parts = [self._load_error]
        self.info.setText("  ·  ".join(parts))

    def rotate(self) -> None:
        if self.photo_id is None:
            return
        self.save()
        row = self.main.catalog.row(self.photo_id)
        # Sulla foto specchiata il giro orario che si vede è l'opposto di quello di base.
        turn = -90 if self.params.get("flip") else 90
        self.main.catalog.set_rotation(self.photo_id, ((row["rotation"] or 0) + turn) % 360)
        self.main.catalog.commit()
        self.main.update_row(self.photo_id)
        self.reload()

    def reload(self) -> None:
        """Rilegge la foto dal catalogo, senza salvare quello che c'è sullo schermo
        (serve quando il catalogo è appena cambiato, per esempio dopo una rotazione)."""
        photo_id, self.photo_id = self.photo_id, None
        if photo_id is not None:
            self.show_photo(photo_id)

    def open_menu(self) -> QMenu | None:
        """Le voci «Apri» e «Apri con» per la foto mostrata."""
        if self.photo_id is None:
            return None
        row = self.main.catalog.row(self.photo_id)
        menu = QMenu(self)

        def done(text: str) -> None:
            note = _(" PhotoLibre adjustments are not included.") if self.params else ""
            self.info.setText(text + note)

        openwith.add_to_menu(menu, self, [row["src_path"]], done)
        return menu

    def show_open_menu(self) -> None:
        menu = self.open_menu()
        if menu is not None:
            menu.exec(QCursor.pos())

    def rate(self, rating: str | None) -> None:
        if self.photo_id is None:
            return
        self.main.rate([self.photo_id], rating)
        self._show_info()

    def toggle_rating(self, rating: str) -> None:
        if self.photo_id is not None:
            current = self.main.catalog.row(self.photo_id)["rating"]
            self.rate(None if current == rating else rating)

    # ---------- regolazioni ----------
    def _show_controls(self) -> None:
        widgets = [*self.sliders.values(), *self.switches.values(), self.effect_box]
        for widget in widgets:
            widget.blockSignals(True)
        for key, bar in self.sliders.items():
            bar.setValue(self.params.get(key, 0))
            self._show_value(key)
        for key, check in self.switches.items():
            check.setChecked(bool(self.params.get(key)))
        self.effect_box.setCurrentIndex(self.effect_box.findData(self.params.get("effect", "")))
        for widget in widgets:
            widget.blockSignals(False)
        self.uncrop_btn.setEnabled("crop" in self.params)

    def _show_value(self, key: str) -> None:
        value = self.params.get(key, 0)
        if key == "straighten":
            self.values[key].setText(f"{value / 10:+.1f}°" if value else "0°")
        else:
            self.values[key].setText(f"{value:+d}" if value else "0")

    def _set(self, key: str, value) -> None:
        if self.photo_id is None:
            return
        if key == "flip" and "crop" in self.params:  # il ritaglio si specchia con la foto
            x0, y0, x1, y1 = self.params["crop"]
            self.params["crop"] = [1 - x1, y0, 1 - x0, y1]
        self.params = adjust.clean({**self.params, key: value})
        if key in self.values:
            self._show_value(key)
        self._edited()

    def _edited(self) -> None:
        self.uncrop_btn.setEnabled("crop" in self.params)
        self.show_faces()
        self._save_timer.start()
        self._redraw()

    def reset(self) -> None:
        if self.photo_id is None:
            return
        self._stop_crop()
        self.params = {}
        self._show_controls()
        self._edited()

    def save(self) -> None:
        """Scrive nel catalogo le regolazioni della foto corrente, se sono cambiate."""
        self._save_timer.stop()
        if self.photo_id is None or self.main.catalog is None:
            return
        row = self.main.catalog.row(self.photo_id)
        if row is None or row["edits"] == adjust.dumps(self.params):
            return
        self.main.catalog.set_edits(self.photo_id, self.params)
        self.main.catalog.commit()
        self.changed_plan = True
        self.main.update_row(self.photo_id)

    def apply_to_selected(self) -> None:
        self.save()
        ids = [i for i in self.main.selected_ids() if i != self.photo_id]
        if not ids:
            QMessageBox.information(
                self, _("Apply to selected"),
                _("Select in the table the photos to copy the adjustments to."))
            return
        box = QMessageBox(self)
        box.setWindowTitle(_("Apply to selected"))
        box.setText(_("Copy these adjustments to {0} photos?").format(len(ids)))
        box.setInformativeText(
            _("They replace light, color, detail and effect of those photos. Each one keeps "
                "its crop, straightening and mirroring."))
        go = box.addButton(_("Apply"), QMessageBox.ButtonRole.AcceptRole)
        cancel = box.addButton(_("Cancel"), QMessageBox.ButtonRole.RejectRole)
        box.setDefaultButton(cancel)
        box.exec()
        if box.clickedButton() != go:
            return
        for row_id in ids:
            row = self.main.catalog.row(row_id)
            self.main.catalog.set_edits(
                row_id, adjust.with_look_of(adjust.loads(row["edits"]), self.params))
        self.main.catalog.commit()
        self.changed_plan = True
        for row_id in ids:
            self.main.update_row(row_id)
        self.info.setText(_("Adjustments copied to {0} photos.").format(len(ids)))

    # ---------- volti ----------
    def show_faces(self) -> None:
        """Riquadri dei volti, spostati come la foto da ritaglio e raddrizzamento."""
        if (not self.faces_check.isChecked() or self.photo_id is None or self.full is None
                or self.view.cropping):
            self.view.set_faces([])
            return
        row = self.main.catalog.row(self.photo_id)
        if row["faces_state"] != f"{row['size_bytes']}:{row['rotation'] or 0}":
            self.view.set_faces([])
            self.info.setText(_("Faces not searched in this photo yet: AI page → Find faces."))
            return
        self.view.set_faces([
            (f["id"], adjust.map_box((f["x"], f["y"], f["w"], f["h"]), self.params,
                                     self.full.size), f["name"] or "")
            for f in self.main.catalog.faces_of(self.photo_id)])

    def face_menu(self, face_id: int) -> None:
        menu = self.build_face_menu(face_id)
        if menu is not None:
            menu.exec(QCursor.pos())

    def build_face_menu(self, face_id: int) -> QMenu | None:
        face = next((f for f in self.main.catalog.faces_of(self.photo_id)
                     if f["id"] == face_id), None)
        if face is None:
            return None
        menu = QMenu(self)
        menu.addAction(_("This is…") if not face["name"] else _("It is someone else…"),
                       lambda: self.assign_face(face_id))
        if face["name"]:
            menu.addAction(_("Not {0}").format(face['name']), lambda: self._correct(
                self.main.catalog.reject_faces, face_id))
        menu.addAction(_("Discard person (unknown)"), lambda: self._after_discard(face_id))
        menu.addAction(_("Ignore (not a face)"), lambda: self._correct(
            self.main.catalog.ignore_faces, face_id))
        return menu

    def assign_face(self, face_id: int) -> None:
        names = [p["name"] for p in self.main.catalog.people() if p["name"]]
        name, ok = QInputDialog.getItem(self, _("Face"), _("Who is it?"), ["", *names], 0, True)
        name = " ".join(name.split())
        if not ok or not name:
            return
        catalog = self.main.catalog
        person = catalog.person_named(name)
        if person is None:
            person = catalog.add_person(name)
        catalog.move_faces([face_id], person)
        self._after_faces()

    def _after_discard(self, face_id: int) -> None:
        self.main.catalog.discard_face(face_id)
        self._after_faces()

    def _correct(self, action, face_id: int) -> None:
        action([face_id])
        self._after_faces()

    def _after_faces(self) -> None:
        self.main.people_changed()  # aggiorna tabella e riquadri
        window = self.main.people_window
        if window is not None and window.isVisible():
            window.refresh()

    # ---------- ritaglio ----------
    def start_crop(self) -> None:
        if self.view.cropping:
            self._stop_crop()
            self.show_faces()
            self._redraw()
            return
        self.view.set_cropping(True)
        self.view.set_faces([])
        self.crop_btn.setText(_("Cancel crop"))
        self.info.setText(_("Drag on the photo the rectangle to keep (Esc to cancel)."))
        self.view.fitted = True
        self._redraw()  # intanto si rivede la foto non ritagliata

    def _stop_crop(self) -> None:
        self.view.set_cropping(False)
        self.crop_btn.setText(_("Crop…"))

    def remove_crop(self) -> None:
        self.params.pop("crop", None)
        self.view.fitted = True
        self._edited()

    def _crop_chosen(self, x0: float, y0: float, x1: float, y1: float) -> None:
        self.params = adjust.clean({**self.params, "crop": [x0, y0, x1, y1]})
        self._stop_crop()
        self._show_info()
        self.view.fitted = True
        self._edited()

    def _escape(self) -> None:
        if self.view.cropping:
            self._stop_crop()
            self._show_info()
            self.show_faces()
            self._redraw()
        else:
            self.close()

    # ---------- disegno ----------
    def set_before(self, before: bool) -> None:
        self.before = before
        self._redraw()

    def _shown_params(self) -> dict:
        params = self.params
        if self.before:  # stessa inquadratura, senza ritocchi
            params = {k: v for k, v in params.items() if k in adjust.GEOMETRY}
        if self.view.cropping:
            params = {k: v for k, v in params.items() if k != "crop"}
        return dict(params)

    def _redraw(self) -> None:
        self._version += 1
        self._next_render()

    def _zoomed(self) -> None:
        self._next_render()

    def _needs_full(self) -> bool:
        """La copia ridotta non basta più per lo zoom attuale."""
        if self.full is None or self.small.width == self.full.width:
            return False
        sharp = self.small.width / self.full.width  # pixel ridotti per pixel interi
        return self.view.zoom_level() * self.view.devicePixelRatioF() > sharp * 1.15

    def _next_render(self) -> None:
        if self._busy or self.small is None or self.photo_id is None:
            return
        if self._drawn["small"] < self._version:
            kind = "small"
        elif self._drawn["full"] < self._version and self._needs_full():
            kind = "full"
        else:
            return
        self._busy = True
        source = self.small if kind == "small" else self.full
        request = (self._version, kind, self.photo_id)
        self.pool.start(_Render(request, source, self._shown_params(), self.full.width,
                                self.signals))

    def _rendered(self, request: tuple, image, counts, full_width: float) -> None:
        version, kind, photo_id = request
        self._busy = False
        if photo_id == self.photo_id:
            self._drawn[kind] = version
            # Un risultato superato si mostra lo stesso: lo slider risponde subito.
            if image is not None:
                self.view.set_image(image, full_width)
                self.histogram.set_counts(counts)
        self._next_render()

    def wait_render(self) -> None:
        """Aspetta che il disegno sia aggiornato (usata dalle prove)."""
        while self._busy:
            self.pool.waitForDone(50)
            QApplication.processEvents()

    def closeEvent(self, event) -> None:  # noqa: N802
        self.save()
        self._stop_crop()
        self.photo_id = None
        self.pool.waitForDone()
        changed, self.changed_plan = self.changed_plan, False
        super().closeEvent(event)
        self.main.viewer_closed(changed)
