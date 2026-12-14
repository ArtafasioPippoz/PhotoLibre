"""Prima e dopo: l'originale accanto al file nuovo di Migliora, uno alla volta.

«Elimina questo risultato» toglie il file nuovo e la sua riga; l'originale non si
tocca mai. Le parti trasparenti (sfondo tolto) si vedono su una scacchiera.
"""
from __future__ import annotations

from PIL import Image, ImageOps
from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QImage, QPixmap
from PySide6.QtWidgets import (
    QHBoxLayout, QLabel, QSizePolicy, QVBoxLayout,
)

from photolibre import sidebar, tools
from photolibre.dialogs import PhotoDialog
from photolibre.i18n import _

SIDE = (460, 440)  # ognuna delle due immagini: il dialogo sta in 1280x720


def picture(path: str, rotation: int = 0) -> QPixmap:
    try:
        with Image.open(path) as im:
            im.draft("RGB", (SIDE[0] * 2, SIDE[1] * 2))
            im = tools.flatten(ImageOps.exif_transpose(im))
        if rotation:
            im = im.rotate(-rotation, expand=True)
        im.thumbnail(SIDE)
        qimg = QImage(im.tobytes(), im.width, im.height, im.width * 3,
                      QImage.Format.Format_RGB888).copy()
        return QPixmap.fromImage(qimg)
    except Exception:
        return QPixmap()


class CompareDialog(PhotoDialog):
    """pairs: [(riga originale, riga nuova)] del catalogo."""

    discard = Signal(int)  # id della riga nuova da togliere

    def __init__(self, title: str, pairs: list, parent=None) -> None:
        super().__init__(parent, _("{0}: before and after").format(title), size=None)
        self.pairs = list(pairs)
        self.index = 0
        column = self.body
        images = QHBoxLayout()
        self.before, self.after = QLabel(), QLabel()
        self.before_caption, self.after_caption = QLabel(), QLabel()
        for label, caption, heading in ((self.before, self.before_caption, _("Before")),
                                        (self.after, self.after_caption, _("After"))):
            side = QVBoxLayout()
            name = QLabel(heading)
            name.setProperty("sectionTitle", True)
            side.addWidget(name)
            label.setFixedSize(*SIDE)
            label.setAlignment(Qt.AlignmentFlag.AlignCenter)
            label.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
            side.addWidget(label)
            caption.setProperty("muted", True)
            side.addWidget(caption)
            images.addLayout(side)
        column.addLayout(images)
        self.back = sidebar.glyph(self.add_button(_("Previous"), left=True), "chevron_left")
        self.back.clicked.connect(lambda: self.show_pair(self.index - 1))
        self.position = self.add_left(QLabel())
        self.forward = sidebar.glyph(self.add_button(_("Next"), left=True), "chevron_right",
                                     trailing=True)
        self.forward.clicked.connect(lambda: self.show_pair(self.index + 1))
        self.discard_btn = self.add_button(_("Delete this result"), self._discard, danger=True,
                                           tooltip=_("Deletes the new file; the original stays"))
        self.add_ok(_("Keep and close"))
        self.show_pair(0)

    def show_pair(self, index: int) -> None:
        if not self.pairs:
            self.accept()
            return
        self.index = max(0, min(index, len(self.pairs) - 1))
        before, after = self.pairs[self.index]
        for label, caption, row in ((self.before, self.before_caption, before),
                                    (self.after, self.after_caption, after)):
            pixmap = picture(row["src_path"], row["rotation"] or 0 if row is before else 0)
            label.setPixmap(pixmap)
            if pixmap.isNull():
                label.setText(_("Preview not available"))
            caption.setText(row["file_name"])
        self.position.setText(_("{0} of {1}").format(self.index + 1, len(self.pairs)))
        self.back.setEnabled(self.index > 0)
        self.forward.setEnabled(self.index < len(self.pairs) - 1)

    def _discard(self) -> None:
        _before, after = self.pairs.pop(self.index)
        self.discard.emit(after["id"])
        self.show_pair(self.index)
