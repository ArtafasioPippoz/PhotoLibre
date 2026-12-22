"""La pagina Doppioni: trovarli, scegliere quale tenere, toglierli.

Una parte di MainWindow (app.py): i metodi usano la finestra come self."""
from __future__ import annotations

from collections import Counter

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QApplication, QSpinBox

from photolibre import core, dialogs, repository, sidebar
from photolibre.i18n import _
from photolibre.pages.base import WindowPart
from photolibre.window_shared import DUP_COL, styled_label


class DuplicatesPage(WindowPart):
    """La pagina Doppioni: trovarli, scegliere quale tenere, toglierli."""

    def _duplicates_panel(self) -> sidebar.Panel:
        panel = sidebar.Panel()
        self.similar_spin = QSpinBox()
        self.similar_spin.setRange(90, 99)
        self.similar_spin.setValue(self.quality["similar"])
        self.similar_spin.valueChanged.connect(lambda v: self._set_quality("similar", v))
        self.similar_spin.setPrefix(_("similar from "))
        self.similar_spin.setSuffix(" %")
        self.similar_spin.setToolTip(
            _("How alike two shots taken within 10 minutes must be.\nHigher: only "
                "near-identical photos. Press Find duplicates again."))
        colour = sidebar.NAV_COLOURS["twins"]
        panel.section(_("Find"), sidebar.tool(
            "twins", colour, _("Find duplicates"),
            _("Identical photos, resized copies and near-identical shots"), self.find_duplicates,
            _("Identical photos, resized copies and near-identical shots"), primary=True),
            self.similar_spin)
        self.rm_similar_check = self._option(
            _("Also similar shots"), "similar",
            _("Near-identical shots, which may be different photos."))
        self.dup_note = styled_label("", muted="true")
        self.dup_note.setWordWrap(True)
        note = styled_label(_("The best photo of each group stays (most pixels, then quality); "
                        "every other copy is ticked “Delete”: untick the ones to keep. A "
                        "photo rated “Good” is never ticked."), muted="true")
        note.setWordWrap(True)
        panel.section(_("Delete"), self.rm_similar_check, sidebar.tool(
            "trash", colour, _("Delete marked photos…"), _("The copies ticked “Delete”"),
            self.remove_duplicates, _("Removes only the copies ticked “Delete” under their thumbnails"), danger=True),
            self.dup_note, note)
        return panel

    def find_duplicates(self) -> None:
        if self._enqueue(_("Find duplicates"), self.find_duplicates):
            return
        src = self._src()
        if not src or not self.catalog:
            return
        if not self._rows:
            self.status.setText(_("Import some photos first (step 2)."))
            return
        missing, total = core.missing_visual(self.catalog, src)
        if missing and not self._queued:
            run = _("Analyze now")
            picked = self._ask(
                _("Find duplicates"),
                _("{0} of {1} photos are not analyzed yet.").format(missing, total),
                _("It takes about {0} minutes.").format(max(1, round(missing * 0.25 / 60))),
                [run, _("Use only the ready ones")])
            if picked is None:
                return
            if picked == run:
                self._launch_analysis(src, True, missing)
                self._enqueue(_("Find duplicates"), self.find_duplicates)
                return
        similar = self.similar_spin.value() / 100

        def finished(result, stopped, error) -> None:
            if error:
                self.refresh_table()
                dialogs.error(self, _("Find duplicates"), str(error))
                return
            groups, extra, unreadable, _restored = result
            self._clear_search()
            self.dup_view.forget_choices()
            self.refresh_table()
            self.dup_check.setChecked(groups > 0)
            if groups:
                self._sort_by(DUP_COL)
            message = (_("Duplicate groups: {0}, extra copies besides the one to keep: {1}. No "
                           "file was touched.").format(groups, extra) if groups
                       else _("No duplicate found."))
            if unreadable:
                message += _(" Unreadable files: {0}.").format(unreadable)
            if stopped:
                message = (_("Reading stopped, partial result: identical files not read yet are "
                               "missing. {0}").format(message))
            self.status.setText(message)

        self._start_job(_("Comparing photos…"), _("Reading"),
                        lambda catalog, tick: core.find_duplicates(catalog, src, tick, similar),
                        finished)

    def _fill_duplicates(self, rows) -> None:
        QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
        try:
            self.dup_view.set_groups(rows, set(self._proposed(rows)) if self.catalog else set())
        finally:
            QApplication.restoreOverrideCursor()

    def _keeper_changed(self, group: int, row_id: int) -> None:
        if self._job_running() or not self.catalog:
            self._fill_duplicates(self.catalog.rows(self._root(), light=True) if self.catalog else [])
            return
        self.catalog.set_keeper(group, row_id)
        self.refresh_table()
        self.status.setText(_("Group {0}: the photo to keep has changed.").format(group))

    def _preview_id(self, row_id: int) -> None:
        """Una miniatura cliccata: la sua foto diventa la selezione (per voto e menu)."""
        self.table.clearSelection()
        self._select_ids({row_id})
        r = self._row_of(row_id)
        if r is not None:
            self.table.setCurrentIndex(self.photos.index(r, 0))

    def _proposed(self, rows=None) -> dict[int, str]:
        """I doppioni che «Elimina foto contrassegnate» toglierebbe: id -> motivo. Tutte le copie
        tranne la migliore (le copie ridotte o ritoccate comprese: le caselle delle
        miniature decidono); gli scatti simili solo con «Anche scatti simili». Senza
        `rows` rilegge il catalogo (per togliere davvero si guarda sempre quello)."""
        return repository.candidates(
            self.catalog, False, True, self.removal.get("similar", False), False, 0,
            rows=rows)

    @staticmethod
    def _reasons_text(reasons: dict[int, str]) -> str:
        count = Counter(reasons.values())
        return ", ".join(text.format(count[key]) for key, text in (
            ("scartata", _("bad {0}")), ("doppione", _("duplicates {0}")),
            ("simile", _("similar shots {0}")), ("qualità", _("low quality {0}")),
            ("a mano", _("chosen by hand {0}")), ("whatsapp", _("from WhatsApp {0}")))
            if count[key])

    def _show_removal_count(self) -> None:
        """La nota sotto «Elimina foto contrassegnate»."""
        if not self.catalog:
            self.dup_note.setText(_("Nothing to remove with these choices."))
            return
        if self.dup_view.groups:  # si toglie ciò che è spuntato, non ciò che è proposto
            self.dup_note.setText(_("Marked photos: {0}.").format(
                len(self.dup_view.checked_ids())))
            return
        # Solo un'informazione, aggiornata a ogni voto: basta la tabella, senza rileggere.
        rows = list(self._rows.values())
        found = self._proposed(rows)
        self.dup_note.setText(
            _("Proposed: {0} ({1}).").format(len(found), self._reasons_text(found))
            if found else self._why_nothing(rows))

    def remove_duplicates(self) -> None:
        if self._job_running() or not self._src():
            return
        self._flush_viewer()
        if self.dup_view.groups:  # le caselle «Elimina» delle miniature decidono
            kinds = {row["id"]: row["dup_kind"] for row in self.catalog.rows(self._root(), light=True)}
            found = {row_id: "simile" if kinds.get(row_id) == "simile" else "doppione"
                     for row_id in self.dup_view.checked_ids()}
            if not found:
                self.status.setText(_("No copy is ticked “Delete”: tick the copies to "
                                      "remove under their thumbnails."))
                return
        else:
            found = self._proposed()
        if not found:
            self.status.setText(self._why_nothing())
            return
        self._remove(found)

    def _why_nothing(self, rows=None) -> str:
        """Perché non si propone nessun doppione: la causa vera, non un'ipotesi."""
        if rows is None:
            rows = self.catalog.rows(self._root(), light=True)
        missing = core.count_missing_visual(self.catalog, rows)
        if missing:
            return _("{0} photos are not analyzed yet: run step 3 “Analyze and tag”, then "
                     "“Find duplicates”.").format(missing)
        everything = repository.candidates(self.catalog, False, True, True, False, 0,
                                           rows=rows)
        similar = sum(1 for reason in everything.values() if reason == "simile")
        if similar and not self.removal.get("similar"):
            return _("No duplicates left. There are {0} similar shots: tick “Also similar "
                     "shots” to remove them too.").format(similar)
        return _("No duplicates left. After importing new photos run “Find duplicates” "
                 "again.")
