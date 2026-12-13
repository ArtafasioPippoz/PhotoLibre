"""La finestra «Informazioni su PhotoLibre» e l'apertura del manuale (docs/)."""
from __future__ import annotations

import html
from pathlib import Path

from PySide6.QtCore import QSize, Qt, QUrl
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import QDialog, QHBoxLayout, QLabel, QVBoxLayout, QWidget

from photolibre import __version__, i18n, sidebar
from photolibre.i18n import _

ROOT = Path(__file__).resolve().parent.parent
DOCS = ROOT / "docs"
LICENSE = ROOT / "LICENSE"
#: Il manuale per lingua; le altre lingue leggono quello inglese.
MANUALS = {"it": "manuale.html", "en": "manual.html"}


def manual_path(language: str | None = None) -> Path | None:
    """Il manuale nella lingua dell'app, altrimenti uno qualsiasi che esista."""
    language = (language or i18n.language()).split("_")[0]
    names = [MANUALS.get(language, MANUALS["en"]), *MANUALS.values()]
    return next((DOCS / name for name in names if (DOCS / name).is_file()), None)


def open_manual(section: str = "") -> bool:
    """Apre il manuale nel browser, alla sezione `section` (l'id del titolo) se data.
    False se manca."""
    path = manual_path()
    if path is None:
        return False
    url = QUrl.fromLocalFile(str(path))
    if section:
        url.setFragment(section)
    return QDesktopServices.openUrl(url)


def license_info() -> tuple[str, str]:
    """(nome della licenza, riga del copyright), lette dal file LICENSE."""
    try:
        lines = [line.strip() for line in LICENSE.read_text(encoding="utf-8").splitlines()]
    except OSError:
        return "", ""
    lines = [line for line in lines if line]
    name = lines[0].removesuffix(" License") if lines else ""  # «MIT License» → «MIT»
    copyright_line = next((line for line in lines if line.lower().startswith("copyright")), "")
    return name, copyright_line


class AboutDialog(QDialog):
    """Nome, descrizione, versione, licenza e il pulsante del manuale."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setWindowTitle(_("About PhotoLibre"))
        self.setMinimumWidth(380)
        column = QVBoxLayout(self)
        column.setContentsMargins(24, 22, 24, 18)
        column.setSpacing(10)

        head = QHBoxLayout()
        head.setSpacing(14)
        picture = QLabel()
        picture.setPixmap(sidebar.tile_icon("images", "#0a63d1", 56).pixmap(
            QSize(56, 56), self.devicePixelRatioF()))
        head.addWidget(picture, 0, Qt.AlignmentFlag.AlignTop)
        words = QVBoxLayout()
        words.setSpacing(2)
        title = QLabel("PhotoLibre")
        font = title.font()
        font.setPointSizeF(font.pointSizeF() * 1.6)
        font.setBold(True)
        title.setFont(font)
        self.version_label = QLabel(_("Version {0}").format(__version__))
        self.version_label.setProperty("muted", "true")
        words.addWidget(title)
        words.addWidget(self.version_label)
        head.addLayout(words, 1)
        column.addLayout(head)

        description = QLabel(_(
            "Imports your photos into a library tidied by date and place, finds duplicates, "
            "blurry shots and faces, and helps you rate them and clean up. Everything runs "
            "on this computer: your photos are not sent anywhere."))
        description.setWordWrap(True)
        column.addWidget(description)

        name, copyright_line = license_info()
        if name or copyright_line:
            self.license_label = QLabel("<br>".join(
                html.escape(text) for text in (_("License: {0}").format(name)
                                               if name else "", copyright_line) if text))
            self.license_label.setProperty("muted", "true")
            self.license_label.setWordWrap(True)
            column.addWidget(self.license_label)

        buttons = QHBoxLayout()
        self.manual_btn = sidebar.button(_("Open the manual"), self._open_manual,
                                         _("The easy user manual, in your browser"),
                                         primary=True)
        self.manual_btn.setEnabled(manual_path() is not None)
        buttons.addWidget(self.manual_btn)
        buttons.addStretch(1)
        close = sidebar.button(_("Close"), self.accept)
        close.setDefault(True)
        buttons.addWidget(close)
        column.addSpacing(6)
        column.addLayout(buttons)

    def _open_manual(self) -> None:
        open_manual()
