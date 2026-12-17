"""La pagina Migliora: correzioni, sfondo, ingrandimento, conversione.

Una parte di MainWindow (app.py): i metodi usano la finestra come self."""
from __future__ import annotations

from pathlib import Path

from PySide6.QtWidgets import QComboBox, QDialog

from photolibre import background, core, dialogs, prefs, repository, sidebar, thumbs, upscale
from photolibre.compare_dialog import CompareDialog
from photolibre.geometry_dialog import GeometryDialog
from photolibre.i18n import _
from photolibre.pages.base import WindowPart
from photolibre.window_shared import styled_label


class EnhancePage(WindowPart):
    """La pagina Migliora: correzioni, sfondo, ingrandimento, conversione."""

    def _enhance_panel(self) -> sidebar.Panel:
        panel = sidebar.Panel()
        colour = sidebar.NAV_COLOURS["wand"]  # tutte le schede nel colore della pagina
        # Gli strumenti come schede, come le domande dell'analisi guidata di ChartLibre:
        # figura, nome e una riga; la spiegazione lunga resta nel tooltip.
        # In cima, così si trova subito dopo aver usato uno strumento.
        self.undo_edit_card = sidebar.tool(
            "undo", sidebar.NAV_COLOURS["undo"], _("Undo last edit"),
            _("The photos go back as they were"), self.undo_last_edit)
        self._show_last_edit()
        note = styled_label(_("On the selected photos, without AI. The original is not changed: "
                        "a new file is saved next to it."), muted="true")
        note.setWordWrap(True)
        panel.section(_("Undo"), self.undo_edit_card)
        panel.section(
            _("Corrections"),
            sidebar.tool("straighten", colour, _("Straighten"),
                         _("Horizon and verticals level, up to 10°"),
                         lambda: self.correct("straighten"),
                         _("Levels the horizon and the vertical lines (up to 10°) and "
                           "crops the empty corners. Saves name_straight.jpg")),
            sidebar.tool("perspective", colour, _("Fix perspective"),
                         _("Buildings shot from below stand upright"),
                         lambda: self.correct("perspective"),
                         _("Makes the vertical lines of buildings photographed from "
                           "below parallel again. Saves name_upright.jpg")),
            sidebar.tool("geometry", colour, _("Rotate and perspective…"),
                         _("By hand on three axes, with a preview"), self.adjust_geometry,
                         _("Rotates the selected photos by hand on three axes, with a "
                           "preview: rotation, vertical and horizontal perspective. "
                           "The same values apply to all")),
            sidebar.tool("enhance", colour, _("Auto enhance"),
                         _("Removes a colour cast, opens shadows and highlights"),
                         lambda: self.correct("enhance"),
                         _("Corrects a colour cast and brings out detail in shadows and "
                           "highlights. Saves name_auto.jpg")),
            sidebar.tool("denoise", colour, _("Reduce noise"),
                         _("Less grain in photos taken in the dark"),
                         lambda: self.correct("denoise"),
                         _("Less grain in photos taken in the dark or with old phones. "
                           "Saves name_clean.jpg")),
            note)
        self.bg_model_box = QComboBox()
        for name, (_mb, text) in background.MODELS.items():
            self.bg_model_box.addItem(text, name)
        index = self.bg_model_box.findData(self.conversion.get("background_model", "u2net"))
        self.bg_model_box.setCurrentIndex(max(0, index))
        self.bg_model_box.setToolTip(_("The light model is quicker to download and less "
                                       "precise on hair and fine edges"))
        self.bg_model_box.currentIndexChanged.connect(
            lambda _i: self._set_conversion("background_model", self.bg_model_box.currentData()))
        note = styled_label(_("Finds the subject with U²-Net (the rembg models), on this computer. "
                        "The first time downloads the model."), muted="true")
        note.setWordWrap(True)
        panel.section(
            _("Background"),
            sidebar.tool("blur", colour, _("Blur background"),
                         _("The subject stays sharp"), lambda: self.change_background("blur"),
                         _("The subject stays sharp, the background is blurred. "
                           "Saves name_bokeh.jpg")),
            sidebar.tool("cutout", colour, _("Remove background"),
                         _("The subject on a transparent background"),
                         lambda: self.change_background("remove"),
                         _("The subject on a transparent background, as PNG. "
                           "Saves name_cutout.png")),
            self.bg_model_box, note)
        self.factor_box = QComboBox()
        for factor in (2, 4):
            self.factor_box.addItem(_("Enlarge {0}×").format(factor), factor)
        index = self.factor_box.findData(self.conversion.get("upscale", 2))
        self.factor_box.setCurrentIndex(max(0, index))
        self.factor_box.currentIndexChanged.connect(
            lambda _i: self._set_conversion("upscale", self.factor_box.currentData()))
        note = styled_label(_("Real-ESRGAN, on this computer: slow without a graphics card. The "
                        "first time downloads the model ({0} MB). A new file is saved next "
                        "to the original, which is not changed.").format(upscale.MODEL_MB),
                      muted="true")
        note.setWordWrap(True)
        panel.section(_("AI upscaling"), sidebar.tool(
            "upscale", colour, _("Upscale selected…"),
            _("Best on small photos: WhatsApp, old cameras, crops"), self.upscale_selected,
            _("Enlarges the selected photos with Real-ESRGAN")), self.factor_box, note)
        note = styled_label(_("From files with several images (burst HEIC, MPO) saves the others "
                        "as name_2.jpg, name_3.jpg… next to it, in the library."), muted="true")
        note.setWordWrap(True)
        panel.section(
            _("Multiple images"),
            sidebar.tool("frames", colour, _("Extract from selected"),
                         _("The other shots of a burst, as photos"),
                         lambda: self.extract_frames(True),
                         _("Only the rows selected in the table")),
            sidebar.button(_("Extract from all"), lambda: self.extract_frames(False),
                           _("Every photo of the library; files already extracted are "
                             "skipped"), quiet=True),
            note)
        return panel

    def extract_frames(self, selected: bool) -> None:
        if self._job_running() or not self._src():
            return
        ids = self.selected_ids() if selected else [
            row["id"] for row in self.catalog.rows(self._root())]
        if not ids:
            self.status.setText(_("Select one or more rows."))
            return

        def finished(result, stopped, error) -> None:
            self.refresh_table()
            if error:
                dialogs.error(self, _("Multiple images"), str(error))
                return
            message = (_("Files with several images: {0}. Images extracted: {1}.").format(
                result["files"], result["extracted"]) if result["files"]
                else _("No file with several images."))
            if result["skipped"]:
                message += _(" Already extracted: {0}.").format(result["skipped"])
            if result["failed"]:
                message += _(" Errors: {0}.").format(result["failed"])
            if stopped:
                message = _("Stopped. {0}").format(message)
            self.status.setText(message)
            self._after_derived(_("Multiple images"), result["pairs"])

        self._start_job(_("Reading files…"), _("Extracting"),
                        lambda catalog, tick: repository.extract_into_library(catalog, ids, tick),
                        finished)

    def adjust_geometry(self) -> None:
        """Ruota a mano le foto selezionate sui tre assi, con gli stessi valori per
        tutte; salva nome_adjusted.jpg accanto a ciascuna."""
        if self._job_running() or not self._src() or not self.catalog:
            return
        ids = self.selected_ids()
        if not ids:
            self.status.setText(_("Select the photos to rotate in the table first."))
            return
        rows = [row for row in map(self.catalog.row, ids) if row is not None]
        title = _("Rotate and perspective")
        current = self._current_id()
        start = next((n for n, row in enumerate(rows) if row["id"] == current), 0)
        try:
            dialog = GeometryDialog([(row["src_path"], row["rotation"] or 0) for row in rows],
                                    self, start)
        except Exception as exc:
            dialogs.error(self, title, str(exc))
            return
        # Il dialogo si distrugge subito: figlio della finestra, resterebbe in memoria a
        # ogni uso, e all'uscita PySide ne distruggerebbe i cursori due volte (crash).
        try:
            if dialog.exec() != QDialog.DialogCode.Accepted:
                return
            roll, pitch, yaw = dialog.values()
            crop = dialog.crop_enabled()
        finally:
            dialog.setParent(None)  # ora è di Python: sparisce all'uscita dalla funzione
        if not (roll or pitch or yaw):
            return
        ids = [row["id"] for row in rows]
        replace = self._edit_replace()

        def finished(result, stopped, error) -> None:
            self.refresh_table()
            if error:
                dialogs.error(self, title, str(error))
                return
            message = (self._modified_text(title, result["done"]) if replace else
                       _("{0}: new photos {1}; the originals are unchanged.").format(
                           title, result["done"]))
            if result["failed"]:
                message += _(" Errors: {0}.").format(result["failed"])
            if stopped:
                message = _("Stopped. {0}").format(message)
            self.status.setText(message)
            # con una foto l'anteprima l'ha già vista: niente confronto
            self._after_derived(title, result["pairs"], compare=len(ids) > 1,
                                batch=result["batch"])

        self._start_job(_("Correcting…"), title,
                        lambda catalog, tick: repository.geometry_into_library(
                            catalog, ids, roll, pitch, yaw, crop, tick,
                            replace=replace, forget=thumbs.forget),
                        finished)

    def _after_derived(self, title: str, pairs: list, compare: bool = True,
                       batch: str | None = None) -> None:
        """Dopo Migliora: selezionate restano le foto di prima e le nuove, e un confronto
        prima / dopo permette di eliminare i risultati che non piacciono. «Undo last
        edit» annulla tutto il lavoro (batch: il lotto degli originali sostituiti)."""
        if not pairs or not self.catalog:
            return
        replaced = {before for before, after in pairs if before == after}
        self._last_edit = {"title": title, "batch": batch if replaced else None,
                           "created": [after for before, after in pairs if before != after]}
        self._show_last_edit()
        if replaced:
            # «Modifica la foto corrente»: stessa riga, file nuovo; l'originale è nel
            # cestino e torna con «Annulla». Niente confronto: la foto di prima non c'è.
            for row_id in replaced:
                row = self.catalog.row(row_id)
                if row is not None:
                    self.mosaic.forget(row["src_path"])
            if self.viewer is not None and self.viewer.isVisible():
                self.viewer.reload()
            self.table.clearSelection()
            self._select_ids(replaced)
            self.show_preview()
            return
        self.table.clearSelection()
        self._select_ids({row_id for pair in pairs for row_id in pair})
        if self._close_requested or not compare:
            return
        rows = [(self.catalog.row(before), self.catalog.row(after)) for before, after in pairs]
        rows = [pair for pair in rows if None not in pair]
        discarded: list[int] = []
        dialog = CompareDialog(title, rows, self)
        dialog.discard.connect(lambda row_id: (repository.discard_derived(self.catalog, row_id),
                                               discarded.append(row_id)))
        dialog.exec()
        if discarded:
            self._last_edit["created"] = [i for i in self._last_edit["created"]
                                          if i not in discarded]
            self.refresh_table()
            self._select_ids({row_id for pair in pairs for row_id in pair} - set(discarded))
            self.status.setText(_("Results deleted: {0}; the originals are unchanged.").format(
                len(discarded)))

    def _show_last_edit(self) -> None:
        """La scheda «Undo last edit» dice che cosa annulla."""
        card = getattr(self, "undo_edit_card", None)
        if card is None:
            return
        title = self._last_edit["title"] if self._last_edit else None
        card.setToolTip(_("Undoes “{0}”: the originals come back, the results are "
                          "deleted").format(title) if title else
                        _("Undoes the last tool of this page: the originals come back, "
                          "the results are deleted"))

    def undo_last_edit(self) -> None:
        """Annulla l'ultimo lavoro di Migliora: con «Modify the current photo» tornano gli
        originali (dal cestino), con «Create a new image» si tolgono le immagini nuove.
        Dopo una riapertura vale per l'ultima modifica sul posto ancora nel cestino."""
        if self._job_running() or not self._src():
            return
        edit = self._last_edit or {}
        batch = edit.get("batch") if edit else repository.last_edit_batch(self.catalog)
        created = edit.get("created", [])
        if not batch and not created:
            self.status.setText(_("There is no edit to undo."))
            return
        self._close_viewer()
        try:
            result = repository.undo_edit(self.catalog, batch, created, forget=thumbs.forget)
        except Exception as exc:
            self.refresh_table()
            dialogs.error(self, _("Undo last edit"), str(exc))
            return
        self._last_edit = None
        self._show_last_edit()
        for path in result["changed"]:
            self.mosaic.forget(path)
        self.refresh_table()
        if not (result["restored"] or result["deleted"] or result["failed"]):
            self.status.setText(_("There is no edit to undo."))
            return
        message = _("Edit undone: originals back {0}, new images deleted {1}.").format(
            result["restored"], result["deleted"])
        if result["failed"]:
            message += _(" Not restored: {0} (original missing or changed).").format(
                result["failed"])
        self.status.setText(message)
        self.show_preview()

    def correct(self, kind: str) -> None:
        """Raddrizza, migliora o pulisce le foto selezionate (tools.OPERATIONS)."""
        if self._job_running() or not self._src():
            return
        ids = self.selected_ids()
        if not ids:
            self.status.setText(_("Select the photos to correct in the table first."))
            return
        title = {"straighten": _("Straighten"), "perspective": _("Fix perspective"),
                 "enhance": _("Auto enhance"), "denoise": _("Reduce noise")}[kind]
        replace = self._edit_replace()

        def finished(result, stopped, error) -> None:
            self.refresh_table()
            if error:
                dialogs.error(self, title, str(error))
                return
            message = (self._modified_text(title, result["done"]) if replace else
                       _("{0}: new photos {1}.").format(title, result["done"]))
            if result["unchanged"]:
                message += _(" Already straight, or no clear lines: {0}.").format(
                    result["unchanged"])
            if result["failed"]:
                message += _(" Errors: {0}.").format(result["failed"])
            if stopped:
                message = _("Stopped. {0}").format(message)
            self.status.setText(message)
            self._after_derived(title, result["pairs"], batch=result["batch"])

        self._start_job(_("Correcting…"), title,
                        lambda catalog, tick: repository.correct_into_library(
                            catalog, ids, kind, tick, replace=replace, forget=thumbs.forget),
                        finished)

    def _model_ready(self, title: str, megabytes: int, ready: bool, download) -> bool:
        """Chiede di scaricare un modello che manca e lo scarica. True se c'è."""
        if ready:
            return True
        if not self._ask(title, _("Download the model ({0} MB)?").format(megabytes),
                         _("It is saved in PhotoLibre and used only on this computer: "
                           "your photos are not sent anywhere."), [_("Download")]):
            return False
        progress, tick = self._progress(_("Downloading model…"), megabytes, _("Downloading"))
        try:
            download(tick)
        except Exception as exc:
            self._finish(progress)
            dialogs.error(self, title, _("Download failed:\n{0}").format(exc))
            return False
        self._finish(progress)
        return True

    def change_background(self, mode: str) -> None:
        if self._job_running() or not self._src():
            return
        ids = self.selected_ids()
        if not ids:
            self.status.setText(_("Select the photos in the table first."))
            return
        title = _("Blur background") if mode == "blur" else _("Remove background")
        model = self.bg_model_box.currentData()
        if not self._model_ready(title, background.MODELS[model][0],
                                 background.available(model),
                                 lambda tick: background.download(model, tick)):
            return
        replace = self._edit_replace()

        def finished(result, stopped, error) -> None:
            self.refresh_table()
            if error:
                dialogs.error(self, title, str(error))
                return
            message = (self._modified_text(title, result["done"]) if replace else
                       _("{0}: new photos {1}.").format(title, result["done"]))
            if result["unchanged"]:
                message += _(" No clear subject, left as they are: {0}.").format(
                    result["unchanged"])
            if result["failed"]:
                message += _(" Errors: {0}.").format(result["failed"])
            if stopped:
                message = _("Stopped. {0}").format(message)
            self.status.setText(message)
            self._after_derived(title, result["pairs"], batch=result["batch"])

        self._start_job(_("Loading model…"), title,
                        lambda catalog, tick: repository.background_into_library(
                            catalog, ids, mode, model, tick,
                            replace=replace, forget=thumbs.forget),
                        finished)

    def upscale_selected(self) -> None:
        if self._job_running() or not self._src():
            return
        ids = self.selected_ids()
        if not ids:
            self.status.setText(_("Select the photos to enlarge in the table first."))
            return
        factor = self.factor_box.currentData()
        if not self._model_ready(_("AI upscaling"), upscale.MODEL_MB, upscale.available(),
                                 upscale.download):
            return
        replace = self._edit_replace()

        def finished(result, stopped, error) -> None:
            self.refresh_table()
            if error:
                dialogs.error(self, _("AI upscaling"), str(error))
                return
            message = _("Photos enlarged {0}×: {1}.").format(factor, result["done"])
            if replace and result["done"]:
                message += _(" The originals are in the trash: "
                             "“Undo last edit” brings them back.")
            if result["too_large"]:
                message += _(" Already too large: {0}.").format(result["too_large"])
            if result["failed"]:
                message += _(" Errors: {0}.").format(result["failed"])
            if stopped:
                message = _("Stopped. {0}").format(message)
            self.status.setText(message)
            self._after_derived(_("AI upscaling"), result["pairs"], batch=result["batch"])

        self._start_job(_("Loading model…"), _("Enlarging"),
                        lambda catalog, tick: repository.upscale_into_library(
                            catalog, ids, factor, tick, replace=replace, forget=thumbs.forget),
                        finished)

    def _edit_replace(self) -> str | None:
        """Con «Modify the current photo» nelle Preferenze, il cestino dove va l'originale
        (la modalità di «Removed files»); None = si crea un'immagine nuova."""
        if prefs.get("editing").get("result") != repository.EDIT_REPLACE:
            return None
        self._flush_viewer()  # le regolazioni in corso finiscono con l'originale
        return self._removal_mode()

    @staticmethod
    def _modified_text(title: str, done: int) -> str:
        message = _("{0}: photos modified {1}.").format(title, done)
        if done:
            message += _(" The originals are in the trash: "
                         "“Undo last edit” brings them back.")
        return message

    def _set_conversion(self, key: str, value) -> None:
        self.conversion[key] = value
        prefs.update("conversion", self.conversion)

    def convert_selected(self) -> None:
        if self._job_running():
            return
        self._flush_viewer()
        src = self._src()
        if not src or not self.catalog:
            return
        ids = self.selected_ids()
        if not ids:
            self.status.setText(_("Select one or more rows to convert."))
            return
        dest = self._dir(_("Folder for the converted photos"))
        if not dest:
            return
        progress, tick = self._progress(_("Converting…"), len(ids), _("Conversion"))
        try:
            result = core.convert_selected(
                self.catalog, src, ids, Path(dest), self.conversion["jpeg_quality"],
                self.frames_check.isChecked(), tick)
        except OSError as exc:
            self._finish(progress)
            dialogs.error(self, _("Conversion"), str(exc))
            return
        stopped = self._finish(progress)
        message = _("Converted to JPEG: {0}, in {1}.").format(result['converted'], dest)
        if stopped:
            message = _("Stopped, the files already converted remain. {0}").format(message)
        if result["extra"]:
            message += _(" Extra images extracted: {0}.").format(result['extra'])
        if result["failed"]:
            message += _(" Errors: {0}.").format(result['failed'])
        self.status.setText(message)
