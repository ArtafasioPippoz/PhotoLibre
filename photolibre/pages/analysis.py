"""La pagina Analizza: qualità, impronte, etichette AI e rotazioni.

Una parte di MainWindow (app.py): i metodi usano la finestra come self."""
from __future__ import annotations

from pathlib import Path

from PySide6.QtWidgets import QCheckBox

from photolibre import core, dialogs, sidebar
from photolibre.i18n import _
from photolibre.pages.base import WindowPart
from photolibre.window_shared import styled_label


class AnalyzePage(WindowPart):
    """La pagina Analizza: qualità, impronte, etichette AI e rotazioni."""

    def _analyze_panel(self) -> sidebar.Panel:
        panel = sidebar.Panel()
        colour = sidebar.NAV_COLOURS["ai"]
        # Un solo comando: l'analisi e poi le etichette AI (ambiente e persone).
        panel.section(_("Analysis"), sidebar.tool(
            "ai", colour, _("Analyze and tag"),
            _("Quality, duplicates, search, environment and people"), self.analyze_images,
            _("Quality, duplicate fingerprints and search data, then the AI tags: environment "
              "and number of people. Needed for quality, similar photos, search and smart "
              "events; all on this computer"), primary=True),
            sidebar.button(_("Model and settings…"), self.open_model_dialog, quiet=True))
        # I volti stanno qui, accanto alle altre analisi; nomi e correzioni in Persone.
        find_faces = sidebar.tool(
            "face_scan", sidebar.NAV_COLOURS["people"], _("Find faces"),
            _("And groups similar ones, on this computer"), self.find_faces,
            _("Finds faces and groups similar ones, all on this computer"))
        self.recheck_note = styled_label("", muted="true")
        self.recheck_note.setWordWrap(True)
        recheck = sidebar.tool(
            "refresh", sidebar.NAV_COLOURS["people"], _("Re-check unassigned faces…"),
            _("Searches again the photos with faces without a person"), self.recheck_faces,
            _("Searches the faces again, from scratch, in the photos that have faces without "
              "a person (and if you want with ignored ones), with the current smallest size, "
              "detection and recognition thresholds. Names and confirmed faces stay"))
        panel.section(_("Faces"), find_faces, recheck, self.recheck_note)
        self.absent_note = styled_label("", muted="true")
        self.absent_note.setWordWrap(True)
        panel.section(
            _("Missing photos"),
            sidebar.tool("missing", colour, _("Fix missing photos…"),
                         _("Files missing or empty: copied again or removed"), self.fix_absent,
                         _("Photos whose file is missing or empty: copies them again "
                           "from the original, or removes them")),
            self.absent_note)
        self._rotation_section(panel)  # per ultima, dopo l'etichettatura e i volti
        return panel

    def _option(self, text: str, key: str, tip: str) -> QCheckBox:
        """Una casella che resta nelle preferenze di rimozione."""
        box = QCheckBox(text)
        box.setToolTip(tip)
        box.setChecked(self.removal.get(key, False))
        box.toggled.connect(lambda on: self._set_removal(key, on))
        return box

    def tag(self) -> None:
        if self._enqueue(_("Tag with AI"), self.tag):
            return
        src = self._src()
        if not src or not self.catalog:
            return
        tagged, total = core.count_tagged(self.catalog, src)
        if total == 0:
            self.status.setText(_("Import some photos first (step 2)."))
            return

        # Nessuna domanda: le foto già etichettate si saltano, si fa il resto. Dopo un
        # cambio delle impostazioni AI (RETAG_KEY) si rifanno invece tutte, una volta.
        only_missing = not self._retag_pending()
        if only_missing and tagged == total:
            if not self._queued:
                self.status.setText(_("All {0} photos already have AI tags.").format(total))
            return

        todo = total - tagged if only_missing else total

        def finished(result, stopped, error) -> None:
            self.refresh_table()
            if error:
                dialogs.error(self, _("AI tags"), _("Model error:\n{0}").format(error))
                return
            done, failed = result
            if not only_missing and not stopped:
                self._set_retag(False)  # rifatte tutte con le impostazioni nuove
            message = _("Photos tagged: {0}. Errors: {1}.").format(done, failed)
            if stopped:
                message = (_("Stopped: tags of {0} of {1} photos saved. “Tag with AI” "
                               "resumes with the rest.").format(done, todo))
            self.status.setText(message)

        self._start_job(_("Loading models…"), _("Tagging"),
                        lambda catalog, tick: core.tag_all(catalog, src, only_missing, tick),
                        finished)

    RETAG_KEY = "retag_all"  # nel catalogo: le impostazioni AI sono cambiate

    def _retag_pending(self) -> bool:
        return bool(self.catalog and self.catalog.conn.execute(
            "SELECT 1 FROM meta WHERE key = ?", (self.RETAG_KEY,)).fetchone())

    def _set_retag(self, pending: bool) -> None:
        if not self.catalog:
            return
        with self.catalog.conn:
            if pending:
                self.catalog.conn.execute("INSERT OR REPLACE INTO meta (key, value) "
                                          "VALUES (?, '1')", (self.RETAG_KEY,))
            else:
                self.catalog.conn.execute("DELETE FROM meta WHERE key = ?", (self.RETAG_KEY,))

    def clear_tags(self) -> None:
        if self._job_running():
            return
        src = self._src()
        if not src:
            return
        everything = [r["id"] for r in self.catalog.rows(src)]
        if not everything:
            self.status.setText(_("No photo in the catalog for this source."))
            return
        selected = self.selected_ids()

        choices = ([_("Selected only ({0})").format(len(selected))] if selected else []) + \
            [_("All ({0})").format(len(everything))]
        picked = dialogs.choose(self, _("Clear tags"), _("Delete Scene, Environment and People?"),
                                choices, _("Photos and the other catalog data are not touched."),
                                destructive=len(choices) - 1)
        if picked is None:
            return
        ids = everything if picked == len(choices) - 1 else selected
        self.catalog.clear_tags(ids)
        self.refresh_table()
        self.status.setText(_("Tags deleted for {0} photos.").format(len(ids)))

    def analyze_images(self) -> None:
        if self._enqueue(_("Analyze images"), self.analyze_images):
            return
        src = self._src()
        if not src or not self.catalog:
            return
        missing, total = core.missing_visual(self.catalog, src)
        if total == 0:
            self.status.setText(_("Import some photos first (step 2)."))
            return
        # Punteggi di qualità di una versione precedente: si rifanno da soli, ed è veloce
        # (niente impronte né CLIP). Prima le foto mai analizzate, poi questi.
        if core.count_outdated_quality(self.catalog, src):
            self._enqueue_rescore(src, first=not missing)
        # Nessuna domanda: le foto già analizzate si saltano, si va avanti con il resto.
        if not missing:
            self.tag()  # analizzate tutte: restano le etichette
            return
        self._launch_analysis(src, True, missing)
        self._enqueue(_("Tag with AI"), self.tag)  # poi le etichette AI

    def _enqueue_rescore(self, src: Path, first: bool = False) -> None:
        def finished(result, stopped, error) -> None:
            self.refresh_table()
            if error:
                dialogs.error(self, _("Analyze images"),
                                     _("Error during the analysis:\n{0}").format(error))
                return
            done, failed = result
            self.status.setText(
                (_("Stopped: quality recalculated for {0} photos; the rest is done next time.")
                 if stopped else _("Quality recalculated: {0} photos. Errors: {1}."))
                .format(done, failed))

        start = lambda: self._start_job(  # noqa: E731
            _("Recalculating quality…"), _("Quality"),
            lambda catalog, tick: core.rescore_quality(catalog, src, tick), finished)
        name = _("Recalculate quality")
        if self._job is None and first:
            start()
        elif name not in [queued for queued, _start in self._queue]:
            self._queue.append((name, start))
            self._show_queue()

    def _launch_analysis(self, src: Path, only_missing: bool, todo: int) -> None:
        def finished(result, stopped, error) -> None:
            self.refresh_table()
            if error:
                dialogs.error(self, _("Analyze images"),
                                     _("Error during the analysis:\n{0}").format(error))
                return
            done, failed = result
            message = _("Photos analyzed: {0}. Errors: {1}.").format(done, failed)
            if stopped:
                message = (_("Stopped: {0} of {1} photos saved. “Analyze images” resumes "
                               "with the rest.").format(done, todo))
            self.status.setText(message)

        self._start_job(_("Loading model…"), _("Analysis"),
                        lambda catalog, tick: core.analyze_images(catalog, src, only_missing, tick),
                        finished)

    def _run_analysis(self, src: Path, only_missing: bool, todo: int) -> bool:
        """True se l'analisi è arrivata in fondo."""
        progress, tick = self._progress(_("Loading model…"), todo, _("Analysis"))
        try:
            done, failed = core.analyze_images(self.catalog, src, only_missing, tick)
        except Exception as exc:
            self._finish(progress)
            self.refresh_table()
            dialogs.error(self, _("Analyze images"), _("Error during the analysis:\n{0}").format(exc))
            return False
        stopped = self._finish(progress)
        self.refresh_table()
        message = _("Photos analyzed: {0}. Errors: {1}.").format(done, failed)
        if stopped:
            message = (_("Stopped: {0} of {1} photos saved. “Analyze images” resumes "
                           "with the rest.").format(done, todo))
        self.status.setText(message)
        return not stopped

    def _offer_analysis(self, src: Path, title: str, without: str) -> str:
        """Se mancano analisi chiede cosa fare: "ok" (procedi) oppure "stop"."""
        missing, total = core.missing_visual(self.catalog, src)
        if not missing:
            return "ok"
        can_run = self._job is None  # un secondo lavoro insieme non parte
        picked = dialogs.choose(
            self, title, _("{0} of {1} photos are not analyzed yet.").format(missing, total),
            ([_("Analyze now")] if can_run else []) + [without],
            _("It takes about {0} minutes.").format(max(1, round(missing * 0.25 / 60))),
            default=0)
        if picked is None:
            return "stop"
        if can_run and picked == 0:
            return "ok" if self._run_analysis(src, True, missing) else "stop"
        return "ok"

    def _rotation_section(self, panel: sidebar.Panel) -> None:
        """La rotazione, in una sezione sua in fondo alla pagina Analizza."""
        self.review_check = QCheckBox(_("Only suggestions to review"))
        self.review_check.toggled.connect(self.apply_filter)
        panel.section(
            _("Rotation"),
            sidebar.tool("rotate", sidebar.NAV_COLOURS["ai"], _("Check rotations"),
                         _("Looks for rotated photos in this source"), self.check_rotations,
                         _("Looks for rotated photos in this source")),
            self.review_check,
            sidebar.glyph(sidebar.button(_("Confirm suggestion"), self.accept_rotation,
                                         _("Accepts the suggestion")), "check"),
            sidebar.glyph(sidebar.button(_("Rotate 90°"), self.turn_rotation,
                                         _("Rotate by hand")), "rotate"),
            sidebar.glyph(sidebar.button(_("Leave as is"), self.reject_rotation,
                                         _("No rotation")), "close"))

    def check_rotations(self) -> None:
        if self._enqueue(_("Rotation check"), self.check_rotations):
            return
        src = self._src()
        if not src or not self.catalog:
            return
        rows = self.catalog.rows(src)
        if not rows:
            self.status.setText(_("Import some photos first (step 2)."))
            return
        checked = sum(r["rot_suggested"] is not None for r in rows)
        # Nessuna domanda: le foto già controllate si saltano.
        if checked == len(rows):
            if not self._queued:
                self.status.setText(_("All {0} photos are already checked.").format(len(rows)))
            return
        only_missing = True
        todo = len(rows) - checked

        def finished(result, stopped, error) -> None:
            self.refresh_table()
            if error:
                dialogs.error(self, _("Rotation"), str(error))
                return
            done, proposed, failed = result
            self.review_check.setChecked(proposed > 0)
            message = _("Photos checked: {0}. Suggestions to review: {1}. Errors: {2}.").format(done, proposed, failed)
            if stopped:
                message = (_("Stopped after {0} of {1} photos, saved: {2} suggestions. “Check "
                               "rotations” resumes with the rest.").format(done, todo, proposed))
            self.status.setText(message)

        self._start_job(
            _("Loading model…"), _("Rotation"),
            lambda catalog, tick: core.check_rotations(catalog, src, only_missing, tick), finished)

    def accept_rotation(self) -> None:
        self._decide(lambda shown, pending: shown if pending else None, advance=True)

    def reject_rotation(self) -> None:
        self._decide(lambda shown, pending: 0, advance=True)

    def turn_rotation(self) -> None:
        # Parte da ciò che l'anteprima mostra: ogni clic aggiunge un quarto di giro.
        self._decide(lambda shown, pending: (shown + 90) % 360, advance=False)

    def _decide(self, choose, advance: bool) -> None:
        """Applica choose(gradi mostrati, da rivedere) alle righe selezionate."""
        rows = self._selected_rows()
        if not self.catalog or not rows:
            self.status.setText(_("Select one or more rows."))
            return
        self._flush_viewer()
        changed: list[int] = []
        last = self.photos.photo_id(rows[-1])
        for r in rows:
            shown, pending = self.photos.rotation(r)
            degrees = choose(shown, pending)
            if degrees is None:
                continue
            row_id = self.photos.photo_id(r)
            self.catalog.set_rotation(row_id, degrees)
            changed.append(row_id)
        self.catalog.commit()
        fresh = self.catalog.rows_by_id(changed)
        for row_id, row in fresh.items():
            if row_id in self._rows:
                self._rows[row_id] = row
        self.photos.update(fresh)
        if self.viewer is not None and self.viewer.isVisible():
            self.viewer.reload()  # il ritaglio segue la rotazione
        self.apply_filter()
        if advance and self.review_check.isChecked():
            # Seleziona la proposta successiva, per rivederle una dopo l'altra.
            following = self.photos.next_shown_after(last)
            if following is not None:
                self.table.selectRow(following)
        self.show_preview()
        self.status.setText(_("Rotation updated for {0} photos.").format(len(changed)))
