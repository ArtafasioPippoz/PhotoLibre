"""La base comune delle parti di MainWindow: ciò che tutte le pagine usano."""
from __future__ import annotations

from pathlib import Path

from PySide6.QtWidgets import QFileDialog

from photolibre import dialogs
from photolibre.i18n import _


class WindowPart:
    """La base di ogni pagina della finestra (LibraryPage, ImportPage…). Non è un widget:
    MainWindow eredita da tutte, quindi self è sempre la finestra, con il catalogo
    (catalog), la barra di stato (status), la barra laterale (sidebar) e la tabella
    (photos, table). Qui stanno gli aiuti che servono a più pagine."""

    def _root(self) -> Path | None:
        return Path(self.repository_path) if self.catalog else None

    def _src(self) -> Path | None:
        """La cartella del repository su cui lavorare; se non c'è, porta al passo 1."""
        root = self._root()
        if root is None:
            self.sidebar.select("folder")
            self.status.setText(_("Create or open a library first (step 1)."))
        return root

    def _dir(self, title: str, current: str = "") -> str:
        start = current if current and Path(current).is_dir() else str(Path.home())
        return QFileDialog.getExistingDirectory(self, title, start)

    def _ask(self, title: str, text: str, info: str, choices: list[str]) -> str | None:
        """Domanda con un pulsante per scelta; il predefinito è Annulla."""
        picked = dialogs.choose(self, title, text, choices, info)
        return None if picked is None else choices[picked]

    def _chosen_photos(self, hint: str) -> list[int]:
        """Le foto selezionate su cui lavorare; vuoto se un lavoro è in corso, se non c'è
        una libreria o (e lo dice con `hint`) se non se ne è scelta nessuna."""
        if self._job_running() or not self._src():
            return []
        ids = self.selected_ids()
        if not ids:
            self.status.setText(hint)
        return ids

    def _job_failed(self, title: str, error, text: str = "{0}") -> bool:
        """A lavoro finito: rilegge la tabella e, se c'è un errore, lo mostra."""
        self.refresh_table()
        if error:
            dialogs.error(self, title, text.format(error))
        return bool(error)

    def _tell_result(self, message: str, failed: int = 0, stopped: bool = False) -> None:
        """Il risultato di un lavoro nella barra di stato, con errori e interruzione."""
        if failed:
            message += _(" Errors: {0}.").format(failed)
        if stopped:
            message = _("Stopped. {0}").format(message)
        self.status.setText(message)
