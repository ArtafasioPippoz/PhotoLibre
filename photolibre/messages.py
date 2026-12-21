"""Le finestre di messaggio di PhotoLibre, con il registro sempre aggiornato.

Chi segnala un problema lo scrive nel registro e, se serve, lo mostra all'utente:

    show_message(parent, "warning", _("Import"), _("Some photos were not imported."))
    if ask(parent, _("Delete"), _("Delete the event?")):
        ...
    report_error(parent, exc, _("The photo could not be analysed."))

Il registro riceve il testo così com'è; l'utente vede la stessa frase in finestra.
"""
from __future__ import annotations

from typing import Literal

from PySide6.QtWidgets import QMessageBox, QWidget

from photolibre.i18n import _
from photolibre.logger import applogger

Level = Literal["info", "warning", "error"]

_ICONS: dict[str, QMessageBox.Icon] = {
    "info": QMessageBox.Icon.Information,
    "warning": QMessageBox.Icon.Warning,
    "error": QMessageBox.Icon.Critical,
}


def show_message(parent: QWidget | None, level: Level, title: str, text: str) -> None:
    """Mostra un messaggio; ``warning`` ed ``error`` finiscono anche nel registro."""
    if level == "error":
        applogger.error("%s: %s", title, text)
    elif level == "warning":
        applogger.warning("%s: %s", title, text)
    box = QMessageBox(parent)
    box.setIcon(_ICONS.get(level, QMessageBox.Icon.Information))
    box.setWindowTitle(title)
    box.setText(text)
    box.setStandardButtons(QMessageBox.StandardButton.Ok)
    box.exec()


def ask(parent: QWidget | None, title: str, text: str) -> bool:
    """Domanda Sì/No; restituisce True se l'utente sceglie Sì."""
    box = QMessageBox(parent)
    box.setIcon(QMessageBox.Icon.Question)
    box.setWindowTitle(title)
    box.setText(text)
    box.setStandardButtons(QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No)
    box.setDefaultButton(QMessageBox.StandardButton.No)
    return box.exec() == QMessageBox.StandardButton.Yes


def report_error(parent: QWidget | None, exc: BaseException, text: str) -> None:
    """Registra l'errore con la sua traccia e mostra ``text`` all'utente."""
    applogger.exception("%s", text, exc_info=exc)
    box = QMessageBox(parent)
    box.setIcon(QMessageBox.Icon.Critical)
    box.setWindowTitle(_("PhotoLibre"))
    box.setText(f"{text}\n\n{exc}")
    box.setStandardButtons(QMessageBox.StandardButton.Ok)
    box.exec()
