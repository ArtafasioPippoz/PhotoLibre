"""Rotazione a mano sui tre assi: ruota (nel piano), inclina (prospettiva verticale),
gira (prospettiva orizzontale). L'anteprima si ricalcola su una copia piccola, con una
griglia per allineare; si salva un file nuovo accanto all'originale. Con più foto
selezionate si sfogliano nell'anteprima e gli stessi valori valgono per tutte.
"""
from __future__ import annotations

from PIL import Image, ImageOps
from PySide6.QtCore import Qt, QTimer
from PySide6.QtGui import QColor, QImage, QPainter, QPen, QPixmap
from PySide6.QtWidgets import (
    QCheckBox, QDoubleSpinBox, QGridLayout, QHBoxLayout, QLabel,
    QPushButton, QSlider, QVBoxLayout,
)

from photolibre import sidebar, tools
from photolibre.cards import TitledCard
from photolibre.dialogs import PhotoDialog
from photolibre.i18n import _

PREVIEW = (640, 460)  # il dialogo sta in 1280x720
WORK = 900            # lato massimo della copia su cui si calcola l'anteprima
GRID = 6              # linee della griglia per lato
AXES = (  # chiave, massimo in gradi
    ("roll", 45.0),
    ("pitch", 30.0),
    ("yaw", 30.0),
)


def load(path: str, rotation: int = 0) -> Image.Image:
    with Image.open(path) as im:
        im.draft("RGB", (WORK, WORK))
        im = ImageOps.exif_transpose(im).convert("RGB")
    if rotation:
        im = im.rotate(-rotation, expand=True)
    im.thumbnail((WORK, WORK))
    return im


class GeometryDialog(PhotoDialog):
    def __init__(self, photos: list[tuple[str, int]], parent=None, start: int = 0) -> None:
        """photos: [(percorso, rotazione)], almeno una; start: la foto da mostrare
        per prima (quella corrente)."""
        super().__init__(parent, _("Rotate and perspective"), size=None)
        self.photos = list(photos)
        self.index = max(0, min(len(self.photos) - 1, start))
        self.image = load(*self.photos[self.index])
        self.sliders: dict[str, QSlider] = {}
        self.spins: dict[str, QDoubleSpinBox] = {}
        self.timer = QTimer(self, singleShot=True, interval=30)
        self.timer.timeout.connect(self._render)

        row = QHBoxLayout()
        self.body.addLayout(row)
        left = QVBoxLayout()
        self.preview = QLabel()
        self.preview.setFixedSize(*PREVIEW)
        self.preview.setAlignment(Qt.AlignmentFlag.AlignCenter)
        left.addWidget(self.preview)
        browse = QHBoxLayout()
        self.previous = sidebar.glyph(QPushButton(_("Previous")), "chevron_left")
        self.previous.clicked.connect(lambda: self.show_photo(self.index - 1))
        self.next = sidebar.glyph(QPushButton(_("Next")), "chevron_right", trailing=True)
        self.next.clicked.connect(lambda: self.show_photo(self.index + 1))
        self.counter = QLabel()
        self.counter.setProperty("muted", True)
        browse.addWidget(self.previous)
        browse.addWidget(self.counter, 1, Qt.AlignmentFlag.AlignCenter)
        browse.addWidget(self.next)
        if len(self.photos) > 1:
            left.addLayout(browse)
        row.addLayout(left)

        side = QVBoxLayout()
        card = TitledCard(self, _("Correction"))
        side.addWidget(card)
        controls = card.card.layout()
        grid = QGridLayout()
        names = {"roll": (_("Rotate"), _("Turns the photo in its plane (the horizon)")),
                 "pitch": (_("Tilt"), _("Vertical perspective: buildings photographed "
                                        "from below or above")),
                 "yaw": (_("Turn"), _("Horizontal perspective: a wall photographed "
                                      "from the side"))}
        for line, (key, limit) in enumerate(AXES):
            text, tip = names[key]
            label = QLabel(text)
            label.setToolTip(tip)
            # Con il genitore subito: aggiunto alla griglia ancora senza finestra,
            # PySide lo crederebbe suo e all'uscita lo distruggerebbe una seconda volta.
            slider = QSlider(Qt.Orientation.Horizontal, self)
            slider.setRange(int(-limit * 10), int(limit * 10))
            slider.setToolTip(tip)
            spin = QDoubleSpinBox(self)
            spin.setRange(-limit, limit)
            spin.setDecimals(1)
            spin.setSingleStep(0.1)
            spin.setSuffix("°")
            slider.valueChanged.connect(lambda v, s=spin: self._sync(s, v / 10))
            spin.valueChanged.connect(lambda v, s=slider: self._sync(s, round(v * 10)))
            grid.addWidget(label, line * 2, 0)
            grid.addWidget(spin, line * 2, 1)
            grid.addWidget(slider, line * 2 + 1, 0, 1, 2)
            self.sliders[key], self.spins[key] = slider, spin
        controls.addLayout(grid)

        self.crop = QCheckBox(_("Crop the empty corners"))
        self.crop.setChecked(True)
        self.crop.toggled.connect(self.timer.start)
        self.show_grid = QCheckBox(_("Show grid"))
        self.show_grid.setChecked(True)
        self.show_grid.toggled.connect(self.timer.start)
        controls.addWidget(self.crop)
        controls.addWidget(self.show_grid)

        buttons = QHBoxLayout()
        auto = QPushButton(_("Automatic"))
        auto.setToolTip(_("Proposes rotation and tilt from the horizon and the vertical "
                          "lines"))
        auto.clicked.connect(self.automatic)
        reset = QPushButton(_("Reset"))
        reset.clicked.connect(lambda: self.set_values(0, 0, 0))
        buttons.addWidget(auto)
        buttons.addWidget(reset)
        controls.addLayout(buttons)
        self.note = QLabel()
        self.note.setProperty("muted", True)
        self.note.setWordWrap(True)
        side.addWidget(self.note)
        side.addStretch(1)
        row.addLayout(side)

        self.add_cancel()
        self.save = self.add_ok(_("Apply") if len(self.photos) == 1 else
                                _("Apply to {0} photos").format(len(self.photos)))
        self.show_photo(self.index)

    def show_photo(self, index: int) -> None:
        """Mostra nell'anteprima un'altra delle foto selezionate (i valori restano)."""
        index = max(0, min(len(self.photos) - 1, index))
        if index != self.index:
            self.image = load(*self.photos[index])
            self.index = index
        self.previous.setEnabled(index > 0)
        self.next.setEnabled(index < len(self.photos) - 1)
        self.counter.setText(_("Photo {0} of {1}: the same values apply to all").format(
            index + 1, len(self.photos)))
        self._render()

    def _sync(self, other, value) -> None:
        other.blockSignals(True)
        other.setValue(value)
        other.blockSignals(False)
        self.timer.start()

    def values(self) -> tuple[float, float, float]:
        return tuple(round(self.spins[key].value(), 1) for key, _limit in AXES)

    def set_values(self, roll: float, pitch: float, yaw: float) -> None:
        for (key, limit), value in zip(AXES, (roll, pitch, yaw)):
            self.spins[key].setValue(max(-limit, min(limit, value)))

    def automatic(self) -> None:
        roll, pitch, yaw = tools.auto_geometry(self.image)
        self.set_values(roll, pitch, yaw)
        if not (roll or pitch):
            self.note.setText(_("No clear horizon or vertical lines: adjust by hand."))
        elif len(self.photos) > 1:
            self.note.setText(_("Measured on the photo shown; for each photo on its own "
                                "use Straighten or Fix perspective."))
        else:
            self.note.setText("")

    def _render(self) -> None:
        roll, pitch, yaw = self.values()
        self.save.setEnabled(bool(roll or pitch or yaw))
        result = tools.geometry(self.image, roll, pitch, yaw, self.crop.isChecked())
        result.thumbnail(PREVIEW)
        qimg = QImage(result.tobytes(), result.width, result.height, result.width * 3,
                      QImage.Format.Format_RGB888).copy()
        pixmap = QPixmap.fromImage(qimg)
        if self.show_grid.isChecked():
            painter = QPainter(pixmap)
            painter.setPen(QPen(QColor(255, 255, 255, 150), 1))
            for i in range(1, GRID):
                x, y = pixmap.width() * i // GRID, pixmap.height() * i // GRID
                painter.drawLine(x, 0, x, pixmap.height())
                painter.drawLine(0, y, pixmap.width(), y)
            painter.end()
        self.preview.setPixmap(pixmap)

    def crop_enabled(self) -> bool:
        return self.crop.isChecked()
