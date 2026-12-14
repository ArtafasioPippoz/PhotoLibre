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
