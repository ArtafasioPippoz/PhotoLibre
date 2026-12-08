"""La finestra «Esporta»: dove mettere la copia della libreria e con che nome."""
from __future__ import annotations

from pathlib import Path

from PySide6.QtWidgets import (QCheckBox, QDialog, QDialogButtonBox, QFileDialog,
                               QFormLayout, QHBoxLayout, QLineEdit, QPushButton,
                               QRadioButton, QVBoxLayout)

from photolibre import repository
from photolibre.i18n import _


class ExportDialog(QDialog):
    """Cosa copiare (tutta la libreria o le foto selezionate), dove e con che nome.

    Il nome della cartella nuova è quello della libreria («Keep original name»),
    oppure quello scritto in «Rename as».
    """

    def __init__(self, root: Path, selected: int, destination: str = "",
                 parent=None) -> None:
        super().__init__(parent)
        self.setWindowTitle(_("Export"))
        self.root = Path(root)
        layout = QVBoxLayout(self)

        self.all_radio = QRadioButton(_("Whole library, with its database"))
        self.selected_radio = QRadioButton(
            _("Selected photos only ({0})").format(selected))
        self.selected_radio.setEnabled(selected > 0)
        self.all_radio.setChecked(True)
        layout.addWidget(self.all_radio)
        layout.addWidget(self.selected_radio)

        form = QFormLayout()
        self.dest_edit = QLineEdit(destination)
        self.dest_edit.setPlaceholderText(_("Folder where the copy goes"))
        browse = QPushButton("…")
        browse.setFixedWidth(34)
        browse.setToolTip(_("Browse: {0}").format(_("Destination").lower()))
        browse.clicked.connect(self._browse)
        row = QHBoxLayout()
        row.addWidget(self.dest_edit, 1)
        row.addWidget(browse)
        form.addRow(_("Destination"), row)

        self.name_edit = QLineEdit(_("{0} copy").format(self.root.name))
        self.keep_check = QCheckBox(_("Keep original name"))
        self.keep_check.setToolTip(_("The copy is called “{0}”, like the library").format(
            self.root.name))
        self.keep_check.toggled.connect(self._keep_toggled)
        form.addRow(_("Rename as…"), self.name_edit)
        form.addRow("", self.keep_check)
        layout.addLayout(form)

        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Cancel)
        self.export_btn = buttons.addButton(_("Export"),
                                            QDialogButtonBox.ButtonRole.AcceptRole)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)
        for edit in (self.dest_edit, self.name_edit):
            edit.textChanged.connect(self._update)
        self._update()
        self.setMinimumWidth(460)

    def _browse(self) -> None:
        start = self.dest_edit.text() if Path(self.dest_edit.text()).is_dir() else str(Path.home())
        path = QFileDialog.getExistingDirectory(self, _("Export to"), start)
        if path:
            self.dest_edit.setText(path)

    def _keep_toggled(self, keep: bool) -> None:
        self.name_edit.setEnabled(not keep)
        self._update()

    def folder_name(self) -> str:
        """Il nome della copia; ValueError se quello scritto non va bene."""
        return repository.export_name(self.root, self.name_edit.text(),
                                      self.keep_check.isChecked())

    def target(self) -> Path:
        return Path(self.dest_edit.text().strip()) / self.folder_name()

    def only_selected(self) -> bool:
        return self.selected_radio.isChecked()

    def _update(self) -> None:
        try:
            self.folder_name()
            ok = bool(self.dest_edit.text().strip())
        except ValueError:
            ok = False
        self.export_btn.setEnabled(ok)
