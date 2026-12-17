"""La pagina Importa: copiare le foto nella libreria.

Una parte di MainWindow (app.py): i metodi usano la finestra come self."""
from __future__ import annotations

import datetime as dt
import os
from pathlib import Path

from PySide6.QtCore import QDate, QLocale, QUrl
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import (
    QAbstractSpinBox, QCheckBox, QComboBox, QDateEdit, QLineEdit, QMessageBox, QSizePolicy,
)

from photolibre import core, dialogs, discarded_dialog, repository, sidebar
from photolibre.discarded_dialog import DiscardedDialog
from photolibre.i18n import _
from photolibre.pages.base import WindowPart
from photolibre.window_shared import (
    NO_ORIGINALS, UNDATED_OPTIONS, import_status, real_path, styled_label,
)


class ImportPage(WindowPart):
    """La pagina Importa: copiare le foto nella libreria."""

    def _import_panel(self) -> sidebar.Panel:
        panel = sidebar.Panel()
        self.src_edit = QLineEdit()
        self.src_edit.setPlaceholderText(_("Folder with the photos"))
        browse = sidebar.button("…", self.pick_src, _("Browse: {0}").format(_("Source").lower()))
        browse.setFixedWidth(34)
        self.since_check = QCheckBox(_("Only after"))
        self.since_date = QDateEdit(QDate.currentDate())
        self.since_date.setCalendarPopup(True)
        self.since_date.setDisplayFormat("dd/MM/yyyy")
        self.since_date.setMinimumDate(QDate(1900, 1, 1))
        self.since_date.setButtonSymbols(QAbstractSpinBox.ButtonSymbols.UpDownArrows)
        self.since_date.setEnabled(False)
        self.since_date.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.since_check.toggled.connect(self.since_date.setEnabled)
        for widget in (self.since_check, self.since_date):
            widget.setToolTip(_("Imports the photos taken from this day on. "
                                "Photos without EXIF use the file date."))
        panel.section(_("Import from"), (self.src_edit, browse),
                      (self.since_check, self.since_date))
        self.template_edit = QLineEdit(core.DEFAULT_TEMPLATE)
        tokens = "  ".join("{" + k + "}" for k in core.TOKENS)
        self.template_edit.setToolTip("\n".join(
            f"{{{k}}}  {v}" for k, v in core.TOKENS.items()))
        hint = styled_label(tokens, muted="true")
        hint.setWordWrap(True)
        hint.setToolTip(self.template_edit.toolTip())
        self.layout_box = QComboBox()
        for key, text in core.LAYOUTS.items():
            self.layout_box.addItem(text, key)
        self.undated_box = QComboBox()
        for key, text in UNDATED_OPTIONS.items():
            self.undated_box.addItem(text, key)
        panel.section(_("Names and folders"),
                      styled_label(_("File name")), self.template_edit, hint,
                      styled_label(_("Folders")), self.layout_box,
                      styled_label(_("Photos without EXIF")), self.undated_box)
        self.import_btn = sidebar.tool(
            "download", sidebar.NAV_COLOURS["copy"], _("Import"),
            _("Copies the photos the library does not have yet"), self.import_photos,
            _("Copies into the library the photos it does not have yet"), primary=True)
        panel.section(_("Import"), self.import_btn)
        return panel

    def import_photos(self) -> None:
        if not self._src():
            return
        text = self.src_edit.text().strip()
        if text and not Path(text).is_dir():
            real = real_path(Path(text))
            if real.is_dir():
                text = str(real)
                self.src_edit.setText(text)
        if not text or not Path(text).is_dir():
            dialogs.warn(self, _("Import"), _("Choose the folder with the photos to import."))
            return
        source = Path(text)
        if not self._readable(source):
            return
        self._save_ui()
        since = None
        if self.since_check.isChecked():
            since = dt.datetime.combine(self.since_date.date().toPython(), dt.time())
        else:
            newest = repository.newest_imported(self.catalog, source)
            if newest:
                answer = self._ask_since(newest)
                if answer is None:
                    return
                if answer:
                    since = newest
        layout = self.layout_box.currentData()
        template = self.template_edit.text().strip() or core.DEFAULT_TEMPLATE
        undated = self.undated_box.currentData()
        then = False  # analisi e doppioni si avviano dal passo 3
        start = lambda: self._launch_import(source, layout, template, undated, then, since)
        if not self._enqueue(_("Import {0}").format(source.name or source), start):
            start()

    def _ask_since(self, newest: dt.datetime) -> bool | None:
        """Cartella già importata: True = solo le foto dall'ultima in poi, False = tutte,
        None = annulla."""
        date = QLocale().toString(QDate(newest.year, newest.month, newest.day),
                                  QLocale.FormatType.LongFormat)
        choice = dialogs.choose(
            self, _("Import"), _("Import only the photos after {0}?").format(date),
            [_("Only after that date"), _("All photos")],
            info=_("The newest photo of the last import from this folder is of that date."),
            default=0, icon=QMessageBox.Icon.Question)
        return None if choice is None else choice == 0

    def _readable(self, source: Path) -> bool:
        """macOS protegge la libreria di Foto (e altre cartelle): senza permesso la cartella
        sembra vuota. Lo si dice subito, con la strada per dare il permesso."""
        library = next((p for p in (source, *source.parents)
                        if p.suffix == ".photoslibrary"), None)
        probe = library / "originals" if library else source
        if library and not probe.exists() and (library / "Masters").exists():
            probe = library / "Masters"  # librerie di iPhoto e delle prime versioni di Foto
        try:
            os.listdir(probe)
            return True
        except PermissionError:
            pass
        except OSError:
            return True  # altri problemi: li dirà l'importazione
        box = QMessageBox(self)
        box.setIcon(QMessageBox.Icon.Warning)
        box.setWindowTitle(_("Import"))
        if library:
            box.setText(_("macOS does not let PhotoLibre read the Photos library."))
            box.setInformativeText(_(
                "Two ways:\n\n"
                "1. Give PhotoLibre “Full Disk Access”: System Settings → Privacy & Security → "
                "Full Disk Access, turn on PhotoLibre (or Terminal, if you start it from there), "
                "then close and reopen PhotoLibre.\n\n"
                "2. Or, more reliable with iCloud Photos: in Photos select the photos, File → "
                "Export → Export Unmodified Originals… into a folder, then import that folder. "
                "Photos also downloads from iCloud the ones that are not on this Mac."))
        else:
            box.setText(_("macOS does not let PhotoLibre read this folder."))
            box.setInformativeText(_(
                "System Settings → Privacy & Security → Full Disk Access: turn on PhotoLibre "
                "(or Terminal, if you start it from there), then close and reopen PhotoLibre."))
        settings = box.addButton(_("Open System Settings"), QMessageBox.ButtonRole.ActionRole)
        box.addButton(QMessageBox.StandardButton.Close)
        box.exec()
        if box.clickedButton() == settings:
            QDesktopServices.openUrl(QUrl(
                "x-apple.systempreferences:com.apple.preference.security?Privacy_AllFiles"))
        return False

    def _launch_import(self, source: Path, layout: str, template: str, undated: str,
                       then: bool, since: dt.datetime | None = None) -> None:
        def finished(result, stopped, error) -> None:
            self.refresh_table()
            if error:
                dialogs.error(self, _("Import"),
                                     _("{0}\n\nThe photos already imported remain.").format(error))
                return
            if not result["found"] and not stopped:
                self.status.setText(NO_ORIGINALS if ".photoslibrary" in str(source)
                                    else _("No image found in the folder."))
                return
            message = _("Imported: {0} of {1}. Already imported: {2}.").format(
                result["imported"], result["found"], result["duplicates"])
            if result["removed"]:
                message += _(" Removed before, not imported again: {0}.").format(result["removed"])
            if result["older"]:
                message += _(" Before the chosen date, not imported: {0}.").format(result["older"])
            found = result.get("discarded") or []
            if found:
                message += _(" Already discarded, not imported: {0}.").format(len(found))
            if result["failed"]:
                message += _(" Errors: {0}.").format(result["failed"])
            if stopped:
                message = _("Stopped. Press “Import” again to continue. {0}").format(message)
            elif result["imported"] and not self._queue and not found:
                self.sidebar.select("ai")
            self.status.setText(message)
            if result["duplicates"] and not stopped:
                dialogs.inform(
                    self, _("Import"),
                    _("{0} photos already imported.").format(result["duplicates"]))
            if found:
                self._ask_discarded(found, layout, template, undated)

        live: dict = {}  # i conteggi, aggiornati mentre si importa
        self._start_job(
            _("Looking for photos…"), _("Importing"),
            lambda catalog, tick: repository.import_photos(
                catalog, source, layout, template, undated, tick, live, since),
            finished, lambda name: import_status(name, live), live=True)
        if then:  # subito dopo questa importazione, prima di quanto era già in coda
            waiting, self._queue = self._queue, []
            self._enqueue(_("Analyze images"), self.analyze_images)
            self._enqueue(_("Find duplicates"), self.find_duplicates)
            self._queue += [item for item in waiting
                            if item[0] not in (_("Analyze images"), _("Find duplicates"))]
            self._show_queue()

    def _ask_discarded(self, found: list[dict], layout: str, template: str,
                       undated: str) -> None:
        """L'importazione ha trovato foto già scartate e non le ha importate: l'utente
        sceglie se lasciarle fuori, metterle in quarantena, segnarle o importarle."""
        dialog = DiscardedDialog(found, repository.QUARANTINE, self)
        dialog.exec()
        choice, files = dialog.choice, dialog.paths
        jobs = []
        if dialog.picked:
            jobs.append(lambda picked=dialog.picked: self._import_discarded(
                picked, layout, template, undated, None))
        if files and choice in (discarded_dialog.REVIEW, discarded_dialog.IMPORT):
            rating = core.RATE_REVIEW if choice == discarded_dialog.REVIEW else None
            jobs.append(lambda: self._import_discarded(files, layout, template, undated, rating))
        elif files and choice == discarded_dialog.ASIDE:
            jobs.append(lambda: self._set_aside(files))
        elif files:
            self.status.setText(_("Already discarded photos left out: {0}.").format(len(files)))
        for start in jobs:  # il primo parte, il secondo si mette in coda
            if not self._enqueue(_("Photos already discarded"), start):
                start()

    def _import_discarded(self, files: list[str], layout: str, template: str, undated: str,
                          rating: str | None) -> None:
        def finished(result, stopped, error) -> None:
            self.refresh_table()
            if error:
                dialogs.error(self, _("Import"),
                                     _("{0}\n\nThe photos already imported remain.").format(error))
                return
            message = (_("Already discarded photos imported as “Review”: {0} of {1}.")
                       if rating else _("Already discarded photos imported: {0} of {1}.")
                       ).format(result["imported"], result["found"])
            if result["duplicates"]:
                message += _(" Already in the library: {0}.").format(result["duplicates"])
            if result["failed"]:
                message += _(" Errors: {0}.").format(result["failed"])
            if stopped:
                message = _("Stopped. {0}").format(message)
            self.status.setText(message)

        self._start_job(
            _("Importing…"), _("Importing"),
            lambda catalog, tick: repository.import_files(
                catalog, files, layout, template, undated, rating, tick),
            finished, live=True)

    def _set_aside(self, files: list[str]) -> None:
        def finished(result, stopped, error) -> None:
            if error:
                dialogs.error(self, _("Import"), str(error))
                return
            message = _("Copied to “{0}”: {1} of {2}. They are not in the catalog.").format(
                result["folder"], result["copied"], len(files))
            if result["failed"]:
                message += _(" Errors: {0}.").format(result["failed"])
            if stopped:
                message = _("Stopped. {0}").format(message)
            self.status.setText(message)

        self._start_job(
            _("Copying…"), _("Copying"),
            lambda catalog, tick: repository.set_aside(catalog, files, tick),
            finished)
