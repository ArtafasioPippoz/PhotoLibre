"""La pagina Libreria: aprire, creare ed esportare la libreria, il controllo dei file.

Una parte di MainWindow (app.py): i metodi usano la finestra come self."""
from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import QLocale, QThread, QTimer
from PySide6.QtWidgets import QCheckBox, QDialog, QFileDialog

from photolibre import cloud, dialogs, prefs, repository, sidebar
from photolibre.export_dialog import ExportDialog
from photolibre.i18n import _
from photolibre.jobs import FileCheck
from photolibre.pages.base import WindowPart
from photolibre.window_shared import STEPS, styled_label


class LibraryPage(WindowPart):
    """La pagina Libreria: aprire, creare ed esportare la libreria, il controllo dei file."""

    def _repository_panel(self) -> sidebar.Panel:
        panel = sidebar.Panel()
        colour = sidebar.NAV_COLOURS["folder"]
        self.new_btn = sidebar.tool(
            "folder_add", colour, _("New"), _("A folder for your photos, with its database"),
            self.new_repository,
            _("Create a library: a folder with your photos and its database"), primary=True)
        self.open_btn = sidebar.tool(
            "folder_open", colour, _("Open"), _("A library you already have"),
            self.choose_repository, _("Open a library you already have"))
        note = styled_label(_("The library in use is shown in the window title."), muted="true")
        note.setWordWrap(True)
        panel.section(_("Library"), self.new_btn, self.open_btn, note)
        self.export_btn = sidebar.tool(
            "export", colour, _("Export…"), _("A copy of the library or of the selection"),
            self.export_library,
            _("Creates a copy of the library, or of the selected photos, in a folder "
              "of your choice"))
        self.frames_check = QCheckBox(_("Extract multiple images"))
        self.frames_check.setToolTip(
            _("From files with several images (burst HEIC) also saves name_2.jpg, name_3.jpg…"))
        self.frames_check.setChecked(self.conversion["extract_frames"])
        self.frames_check.toggled.connect(lambda on: self._set_conversion("extract_frames", on))
        panel.section(_("Export"), self.export_btn, sidebar.tool(
            "convert", colour, _("Convert selected…"), _("Saves them as JPEG"),
            self.convert_selected,
            _("Saves the selected rows as JPEG in a folder of your choice")), self.frames_check)
        return panel

    def choose_repository(self) -> None:
        """Apre un repository già creato."""
        if self._job_running():
            return
        path = self._dir(_("Open a library"), self.repository_path)
        if not path:
            return
        if not repository.database(Path(path)).exists():
            dialogs.inform(
                self, _("Open"), _("There is no library in {0}. Use “New” to create one.").format(path))
            return
        if self.open_repository(path):
            self.sidebar.select("copy")

    def new_repository(self) -> None:
        """Crea la cartella del repository, se manca, e il suo database."""
        if self._job_running():
            return
        path, _unused = QFileDialog.getSaveFileName(
            self, _("New library"), self.repository_path or str(Path.home()),
            options=QFileDialog.Option.ShowDirsOnly)
        if not path:
            return
        if cloud.is_synced(path) and self._ask(
                _("New library"), _("This folder is synced with iCloud or another cloud service."),
                _("The system may remove photos from the disk and download them again when "
                  "needed: analysis becomes very slow. Better choose an external disk, or a "
                  "folder outside Desktop and Documents."),
                [_("Create it here anyway")]) is None:
            return
        try:
            Path(path).mkdir(parents=True, exist_ok=True)
        except OSError as exc:
            dialogs.error(self, _("New"), _("Cannot create the folder:\n{0}").format(exc))
            return
        if self.open_repository(path, create=True):
            self.sidebar.select("copy")

    def export_library(self) -> None:
        """Copia la libreria (o le foto selezionate) in una cartella scelta."""
        if self._job_running():
            return
        self._flush_viewer()
        root = self._src()
        if not root or not self.catalog:
            return
        ids = self.selected_ids()
        dialog = ExportDialog(root, len(ids), prefs.get("window").get("export", ""), self)
        if dialog.exec() != QDialog.DialogCode.Accepted:
            return
        destination = dialog.dest_edit.text().strip()
        prefs.update("window", {"export": destination})
        only = ids if dialog.only_selected() else None
        progress, tick = self._progress(_("Exporting…"), len(only or []) or 1, _("Export"))
        try:
            result = repository.export_library(
                self.catalog, Path(destination), dialog.folder_name(), only, tick)
        except (OSError, ValueError) as exc:
            self._finish(progress)
            dialogs.error(self, _("Export"), str(exc))
            return
        self._finish(progress)
        message = _("Exported {0} files to {1}.").format(result["copied"], result["target"])
        if result["stopped"]:
            message = _("Stopped, the files already copied remain. {0}").format(message)
        if result["failed"]:
            message += _(" Errors: {0}.").format(result["failed"])
        self.status.setText(message)

    def open_repository(self, path: str, create: bool = False) -> bool:
        """Apre il repository della cartella `path`. True se è riuscito."""
        self._close_viewer()
        if self.catalog:
            self.catalog.close()
            self.catalog = None
        self._last_edit = None
        self._clear_search()
        status = ""
        try:
            # Una cartella mancante di solito è un disco non collegato: non la ricreiamo.
            if path and (create or repository.database(Path(path)).exists()):
                self.catalog = repository.open_repository(Path(path))
            elif path:
                status = _("The library {0} is not available.").format(path)
        except Exception as exc:
            dialogs.error(self, _("Library"), _("Cannot open the library:\n{0}").format(exc))
        if self.catalog:
            self.repository_path = str(Path(path))
            self._save_ui()
        self._update_title()
        self.refresh_table()
        self.status.setText(status)
        self._show_step(STEPS[self._step][0])
        return self.catalog is not None

    def _check_files(self) -> None:
        """Avvia il controllo dei file (cloud, mancanti) in secondo piano, appena finito
        di riempire la tabella: prima le toglierebbe tempo. I controlli precedenti non
        valgono più e si fermano."""
        self._file_checks += 1
        for old in self._checks:
            old.stopped = True
        turn = self._file_checks
        QTimer.singleShot(0, self, lambda: self._start_file_check(turn))

    def _start_file_check(self, turn: int) -> None:
        if turn != self._file_checks or self.catalog is None:
            return  # nel frattempo un altro giro, un'altra libreria o la finestra chiusa
        rows = [{"id": r["id"], "src_path": r["src_path"], "size_bytes": r["size_bytes"]}
                for r in self._rows.values()]
        check = FileCheck(turn, self._root(), rows, self)
        check.counted.connect(self._files_checked)
        check.finished.connect(lambda: self._checks.remove(check) if check in self._checks
                               else None)
        check.finished.connect(check.deleteLater)
        self._checks.append(check)
        check.start(QThread.Priority.LowPriority)

    def _files_checked(self, turn: int, synced: bool, missing: int, absent: int) -> None:
        if turn == self._file_checks and self.catalog is not None:
            self._show_files(synced, missing, absent)

    def _show_cloud(self, rows) -> None:
        """Avviso se la libreria sta nel cloud, o ha già foto non più sul disco."""
        root = self._root()
        synced = root is not None and cloud.is_synced(root)
        missing = cloud.count_cloud_only(r["src_path"] for r in rows)
        absent = len(repository.absent_ids(rows))
        self._show_files(synced, missing, absent)

    def _show_files(self, synced: bool, missing: int, absent: int) -> None:
        self.absent_note.setText(
            _("Missing or empty files: {0}.").format(absent) if absent
            else _("Every file is in place."))
        self.cloud_label.setVisible(synced or missing > 0 or absent > 0)
        if not (synced or missing or absent):
            return
        parts = []
        if synced or missing:
            parts.append(_("This library is synced with the cloud: analysis may become very "
                           "slow. Better keep it on an external disk, or outside Desktop and "
                           "Documents."))
        if missing:
            parts.append(_("Photos not on this disk now: {0}.").format(missing))
        if absent:
            parts.append(_("Photos with a missing or empty file: {0}. Fix them in step 3 "
                           "(“Fix missing photos…”).").format(absent))
        text = " ".join(parts)
        dark = self.palette().window().color().lightness() < 128
        colour = sidebar.quality_colour("fair", dark).name()
        self.cloud_label.setText(f'<span style="color:{colour}">⚠</span> {text}')

    def pick_src(self) -> None:
        path = self._dir(_("Folder with the photos to import"), self.src_edit.text())
        if path:
            self.src_edit.setText(path)
            self._save_ui()

    def _update_title(self) -> None:
        """Nel titolo la libreria aperta e quante foto ha, sempre in vista."""
        path = self.repository_path if self.catalog else ""
        if not path:
            self.setWindowTitle("PhotoLibre")
            return
        count = _("{0} photos").format(QLocale().toString(len(getattr(self, "_rows", {}))))
        self.setWindowTitle(f"PhotoLibre — {path} — {count}")
