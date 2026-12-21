"""La pagina Annulla e la pulizia: togliere foto e tornare indietro.

Una parte di MainWindow (app.py): i metodi usano la finestra come self."""
from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QApplication, QButtonGroup, QInputDialog, QRadioButton

from photolibre import core, dialogs, prefs, repository, sidebar, thumbs
from photolibre.i18n import _
from photolibre.pages.base import WindowPart
from photolibre.window_shared import styled_label


class CleanupPage(WindowPart):
    """La pagina Annulla e la pulizia: togliere foto e tornare indietro."""

    def _undo_panel(self) -> sidebar.Panel:
        panel = sidebar.Panel()
        panel.section(
            _("Undo"),
            sidebar.tool("undo", sidebar.NAV_COLOURS["undo"], _("Undo last removal"),
                         _("The photos come back where they were"), self.undo_last,
                         primary=True),
            sidebar.tool("history", sidebar.NAV_COLOURS["undo"], _("Restore a removal…"),
                         _("Choose from the earlier ones"), self.choose_undo))
        # Dove vanno i file tolti: una scelta sola, per ogni rimozione.
        self.removal_buttons: dict[str, QRadioButton] = {}
        self.removal_group = QButtonGroup(self)
        current = repository.removal_mode(self.removal.get("mode") or self.removal.get("trash"))
        for mode, text, tip in (
                (repository.REMOVE_LIBRARY, _("Library trash"),
                 _("The files move to a trash folder inside the library.\n"
                   "“Undo” puts them back.")),
                (repository.REMOVE_SYSTEM, _("System trash"),
                 _("The files move to the trash of this computer (Finder).\n"
                   "“Undo” puts them back until the trash is emptied.")),
                (repository.REMOVE_DELETE, _("Delete permanently"),
                 _("The files are deleted, only if the original is still in the folder it "
                   "came from.\n“Undo” copies them again from there."))):
            button = QRadioButton(text)
            button.setToolTip(tip)
            button.setChecked(mode == current)
            button.toggled.connect(lambda on, m=mode: on and self._set_removal_mode(m))
            self.removal_group.addButton(button)
            self.removal_buttons[mode] = button
        note = styled_label(_("Applies to every removal, on every page."), muted="true")
        note.setWordWrap(True)
        panel.section(_("Removed files"), *self.removal_buttons.values(), note)
        return panel

    def _removal_mode(self) -> str:
        return repository.removal_mode(self.removal.get("mode") or self.removal.get("trash"))

    def _set_removal_mode(self, mode: str) -> None:
        self.removal["mode"] = mode
        self.removal["trash"] = mode != repository.REMOVE_DELETE  # per le versioni di prima
        prefs.update("removal", self.removal)

    def _set_removal(self, key: str, on: bool) -> None:
        self.removal[key] = on
        prefs.update("removal", self.removal)
        self._show_removal_count()
        if self.catalog and key == "similar":
            self.dup_view.set_proposed(set(self._proposed()))

    def remove_selected(self) -> None:
        if self._job_running() or not self._src():
            return
        ids = self.selected_ids()
        if not ids:
            self.status.setText(_("Select one or more rows."))
            return
        self._remove({row_id: "a mano" for row_id in ids})

    def remove_discarded(self) -> None:
        if self._job_running() or not self._src():
            return
        self._flush_viewer()  # il voto appena dato nel visore conta
        found = {row["id"]: "scartata" for row in self.catalog.rows(self._src())
                 if row["rating"] == core.RATE_DISCARD}
        if not found:
            self.status.setText(_("No photo is rated “Discard”."))
            return
        self._remove(found)

    def _remove(self, reasons: dict[int, str]) -> None:
        mode = self._removal_mode()
        info = {
            repository.REMOVE_LIBRARY:
                _("The files move to the trash of the library. “Undo” brings them back."),
            repository.REMOVE_SYSTEM:
                _("The files move to the system trash. “Undo” brings them back until the "
                  "trash is emptied; after that it copies them again from the folder they "
                  "came from."),
            repository.REMOVE_DELETE:
                _("The files are DELETED from the library. “Undo” can only copy them again "
                  "from the folder they came from: photos whose original is not available "
                  "now are left where they are."),
        }[mode]
        emptied = core.emptied_groups(self.catalog, self._root(), list(reasons))
        if emptied:
            info += _(" Warning: {0} duplicate groups would be left with no photo.").format(emptied)
        question = (_("Remove {0} photos from the library?").format(len(reasons))
                    + "\n" + self._reasons_text(reasons))
        if not self._ask(_("Remove photos"), question, info, [_("Remove")]):
            return
        self._close_viewer()
        progress, tick = self._progress(_("Removing…"), len(reasons), _("Removing"))
        try:
            result = repository.remove_photos(self.catalog, reasons, mode, tick)
        except Exception as exc:
            self._finish(progress)
            self.refresh_table()
            dialogs.error(self, _("Remove photos"), str(exc))
            return
        self._finish(progress)
        self.refresh_table()
        message = _("Photos removed: {0}.").format(result["removed"])
        if result["no_origin"]:
            message += _(" Kept because the original is not available: {0}.").format(
                result["no_origin"])
        if result.get("no_keeper"):
            message += _(" Kept because the photo to keep of their group is missing or "
                         "changed: {0}.").format(result["no_keeper"])
        if result["failed"]:
            message += _(" Errors: {0}.").format(result["failed"])
        self.status.setText(message)

    def undo_last(self) -> None:
        if self._job_running() or not self._src():
            return
        found = repository.batches(self.catalog)
        if not found:
            self.status.setText(_("There is no removal to undo."))
            return
        self._undo(found[0]["batch"])

    def choose_undo(self) -> None:
        if self._job_running() or not self._src():
            return
        found = repository.batches(self.catalog)
        if not found:
            self.status.setText(_("There is no removal to undo."))
            return
        entries = [f"{n}.  " + _("{0}  ·  {1} photos").format(r["removed_at"], r["photos"])
                   + ("" if r["trashed"] else _("  ·  files deleted"))
                   for n, r in enumerate(found, 1)]
        picked, ok = QInputDialog.getItem(
            self, _("Restore a removal"), _("Removal to restore:"), entries, 0, False)
        if ok:
            self._undo(found[entries.index(picked)]["batch"])

    def fix_absent(self) -> None:
        if self._enqueue(_("Fix missing photos"), self.fix_absent) or not self._src():
            return
        QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
        try:
            ids = repository.absent_ids(self.catalog.rows(self._root()))
        finally:
            QApplication.restoreOverrideCursor()
        if not ids:
            self.status.setText(_("No missing photos: every file is in place."))
            self._show_cloud(self.catalog.rows(self._root()))
            return
        self._fix_missing(ids)

    def _fix_missing(self, ids: list[int]) -> None:
        """Chiede e poi ripara le foto mancanti `ids`."""
        if not self._queued and self._ask(
                _("Missing photos"),
                _("{0} photos have a missing or empty file.").format(len(ids)),
                _("Where the original is still in its folder and unchanged, it is copied again. "
                  "The others are removed from the library: “Undo” tries the original again."),
                [_("Fix")]) is None:
            return

        def finished(result, stopped, error) -> None:
            self.refresh_table()
            if error:
                dialogs.error(self, _("Missing photos"), str(error))
                return
            message = _("Recovered from the original: {0}. Removed: {1}.").format(
                result["recovered"], result["removed"])
            if result["failed"]:
                message += _(" Errors: {0}.").format(result["failed"])
            if stopped:
                message = _("Stopped. {0}").format(message)
            self.status.setText(message)

        self._start_job(_("Checking photos…"), _("Recovering"),
                        lambda catalog, tick: repository.fix_absent(catalog, ids, tick),
                        finished)

    def check_database(self) -> None:
        """Preferenze → Controlla database (repository.check_database)."""
        if self._enqueue(_("Check database"), self.check_database) or not self._src():
            return
        self._close_viewer()

        def finished(result, stopped, error) -> None:
            self.refresh_table()
            if error:
                dialogs.error(self, _("Check database"), str(error))
                return
            if result is None:
                return
            lines = [_("Moved photos found again: {0}.").format(result["moved"]),
                     _("New photos added: {0}.").format(result["added"]),
                     _("Photos that no longer exist: {0}.").format(len(result["missing"]))]
            if result["changed"]:
                lines.append(_("Empty or changed files: {0} (see “Fix missing photos…”).")
                             .format(result["changed"]))
            if result["failed"]:
                lines.append(_("Unreadable files: {0}.").format(result["failed"]))
            lines.append(_("Database compacted: {0:.1f} MB freed.")
                         .format(result["freed"] / 1024 / 1024))
            text = "\n".join(lines)
            if stopped or result["stopped"]:
                text = _("Stopped. {0}").format(text)
            self.status.setText(text.replace("\n", " "))
            dialogs.inform(self, _("Check database"), text)
            if result["missing"] and not (stopped or result["stopped"]):
                self._fix_missing(result["missing"])

        self._start_job(_("Checking the database…"), _("Checking"),
                        repository.check_database, finished)

    def _undo(self, batch: str) -> None:
        self._close_viewer()
        progress, tick = self._progress(_("Restoring…"), 0, _("Restoring"))
        try:
            result = repository.undo(self.catalog, batch, tick, forget=thumbs.forget)
        except Exception as exc:
            self._finish(progress)
            self.refresh_table()
            dialogs.error(self, _("Undo"), str(exc))
            return
        self._finish(progress)
        for path in result["changed"]:  # originali tornati al posto delle foto modificate
            self.mosaic.forget(path)
        self.refresh_table()
        message = _("Photos restored: {0}.").format(result["restored"])
        if result["failed"]:
            message += _(" Not restored: {0} (original missing or changed).").format(result["failed"])
        self.status.setText(message)
