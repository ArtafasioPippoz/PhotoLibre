"""Le viste delle foto: tabella, mosaico, foto singola, anteprima, voti e menu.

Una parte di MainWindow (app.py): i metodi usano la finestra come self."""
from __future__ import annotations

import datetime as dt
import gc
import re

from PySide6.QtCore import QItemSelection, QItemSelectionModel, Qt
from PySide6.QtGui import QKeySequence, QPixmap
from PySide6.QtWidgets import QApplication, QInputDialog, QMenu, QTableView

from photolibre import core, dialogs, openwith, prefs, search, sidebar
from photolibre.i18n import _
from photolibre.info_dialog import InfoDialog
from photolibre.pages.base import WindowPart
from photolibre.viewer import PhotoViewer
from photolibre.window_shared import (
    DATE_COL, DUP_COL, FILE_COL, PREVIEW_COL, PREVIEW_HEIGHT, PREVIEW_SIDE, QUALITY_COL,
    mark_faces, quality_level, rotation_state,
)


class PhotoViews(WindowPart):
    """Le viste delle foto: tabella, mosaico, foto singola, anteprima, voti e menu."""

    def refresh_table(self) -> None:
        """Rilegge il catalogo. Selezione, foto corrente e punto della tabella restano:
        un lavoro che finisce non sposta chi sta guardando e votando le foto."""
        selected = set(self.selected_ids()) if self.table.rowCount() else set()
        current = self._current_id()
        top = self._top_id()
        # Con decine di migliaia di foto ci vuole un attimo: il cursore lo fa capire.
        QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
        self._syncing = True  # l'anteprima si aggiorna una volta sola, alla fine
        # Si creano decine di migliaia di righe in un colpo: il garbage collector, che
        # scatterebbe più volte a metà, ripassa una volta sola dopo.
        collecting = gc.isenabled()
        gc.disable()
        try:
            self._fill_table()
            if selected or current is not None:
                self._select_ids(selected, current)
            self._scroll_to_id(top)
        finally:
            if collecting:
                gc.enable()
            self._syncing = False
            QApplication.restoreOverrideCursor()
        self.show_preview()

    def _current_id(self) -> int | None:
        r = self.table.currentRow()
        return self.photos.photo_id(r) if 0 <= r < self.table.rowCount() else None

    def _top_id(self) -> int | None:
        """La foto in cima alla parte visibile della tabella."""
        r = self.table.rowAt(0)
        return self.photos.photo_id(r) if r >= 0 else None

    def _scroll_to_id(self, row_id: int | None) -> None:
        r = self._row_of(row_id)
        if r is not None:
            self.table.scrollTo(self.photos.index(r, 0), QTableView.ScrollHint.PositionAtTop)

    def _row_of(self, row_id: int | None) -> int | None:
        """La riga della tabella (adesso, con ordine e filtri) di una foto; None se la
        foto non c'è o i filtri la nascondono."""
        return self.photos.row_of(row_id)

    def _update_badges(self, rows: list) -> None:
        """Lo stato accanto alle voci della barra: ✓ quando il passo è fatto, il numero
        di cose da guardare quando ce ne sono. Le pagine senza un «fatto» non ne hanno."""
        bar = self.sidebar
        opened = getattr(self, "catalog", None) is not None
        bar.set_badge("folder", "✓" if opened else "", "done",
                      _("Library open") if opened else "")
        bar.set_badge("copy", "✓" if rows else "", "done",
                      _("{0} photos in the library").format(len(rows)) if rows else "")
        missing = core.count_missing_visual(self.catalog, rows) if rows else 0
        pending = sum(1 for r in rows if rotation_state(r)[2])
        rescore = len(core.outdated_quality(rows)) if rows else 0
        todo = ([_("{0} photos to analyze").format(missing)] if missing else []) + \
            ([_("{0} quality scores to recalculate").format(rescore)] if rescore else []) + \
            ([_("{0} rotations to review").format(pending)] if pending else [])
        if todo:  # prima le foto da analizzare, poi i punteggi, poi le rotazioni
            bar.set_badge("ai", str(missing or rescore or pending), "todo", "\n".join(todo))
        else:
            bar.set_badge("ai", "✓" if rows else "", "done",
                          _("Every photo is analyzed") if rows else "")
        extra = sum(1 for r in rows if r["dup_group"] is not None and not r["dup_keep"])
        bar.set_badge("twins", str(extra) if extra else "", "todo",
                      _("{0} extra copies to delete").format(extra) if extra else "")

    def _fill_table(self) -> None:
        root = self._root()
        if root is None:
            self._rows, self._last_id = {}, 0
            self.photos.set_rows([], {}, {})
            self._file_checks += 1  # un controllo ancora in corso non vale più
            self._show_cloud([])
            self._show_removal_count()
            self._update_badges([])
            self._update_title()
            return
        rows = self.catalog.rows(root, light=True)  # senza l'EXIF completo, qui inutile
        self._rows = {r["id"]: r for r in rows}
        self._last_id = max(self._rows, default=0)
        self._check_files()
        rank = self.search_rank or {}
        self._meta, self._events = {}, {}
        self._whatsapp, self._extra_duplicates = set(), set()
        self._remember(rows)
        self._fill_events()
        self._who = self.catalog.photo_people()
        self._boxes_cache = (None, {})
        self._update_badges(rows)
        self._update_title()
        self._fill_filters()
        self._fill_people()
        header = self.table.horizontalHeader()  # l'ordine scelto nell'intestazione
        self.photos.sort_column = header.sortIndicatorSection()
        self.photos.sort_order = header.sortIndicatorOrder()
        self.photos.set_rows(rows, rank, self._who)
        self._paint_quality()
        # Le note di Elimina foto contrassegnate / bassa qualità un attimo dopo, come dopo i voti:
        # con decine di migliaia di foto la tabella si vede prima.
        self._count_timer.start()
        self._show_face_counts()
        if self.content.currentWidget() is self.dup_view:
            self._fill_duplicates(rows)
        self.table.fit_columns()
        if self.table.columnWidth(FILE_COL) > 320:
            self.table.setColumnWidth(FILE_COL, 320)
        self.table.setColumnWidth(PREVIEW_COL, PREVIEW_SIDE // 2 + 8)
        self.apply_filter()
        if self.people_panel is not None:
            self.people_panel.refresh()
        if rows:
            self.status.setText(_("{0} photos in the library.").format(len(rows)))
        else:
            self.status.setText(_("The library is empty: import some photos (step 2)."))

    def _remember(self, rows) -> None:
        """I dati delle foto che filtri e conteggi leggono senza tornare al catalogo.
        Un solo giro con i nomi a portata di mano: lo si fa per decine di migliaia di foto
        a ogni riempimento della tabella."""
        meta, events = self._meta, self._events
        whatsapp, extra = self._whatsapp, self._extra_duplicates
        is_whatsapp = search.whatsapp
        for row in rows:
            row_id = row["id"]
            meta[row_id] = (row["year"], row["month"], (row["date_taken"] or "")[:10],
                            row["city"] or "", row["country_code"] or "")
            events[row_id] = row["event"] or ""
            if is_whatsapp(row):
                whatsapp.add(row_id)
            if row["dup_group"] is not None and not row["dup_keep"]:
                extra.add(row_id)

    def _append_new_rows(self) -> None:
        """Durante un'importazione: le foto appena arrivate entrano in tabella (e nel
        mosaico) senza rileggere tutto, così si possono già guardare e votare."""
        root = self._root()
        if not self.catalog or root is None or self._operation is not None:
            return
        try:
            rows = self.catalog.rows(root, after=self._last_id, light=True)
        except Exception:  # catalogo occupato: si riprova al prossimo giro
            return
        rows = [row for row in rows if row["id"] not in self._rows]
        if not rows:
            return
        self._last_id = max(self._last_id, max(row["id"] for row in rows))
        for row in rows:
            self._rows[row["id"]] = row
        self._remember(rows)
        self.photos.append(rows)
        self.sidebar.set_badge("copy", "✓", "done",
                               _("{0} photos in the library").format(len(self._rows)))
        self._update_title()
        self.apply_filter()

    def _paint_quality(self) -> None:
        """Pallino e colore del punteggio secondo le soglie."""
        dark = self.palette().window().color().lightness() < 128
        self.photos.set_style(self.quality, dark)

    def _set_quality(self, key: str, value: int) -> None:
        """Una soglia cambiata nella barra: vale subito e resta nelle preferenze."""
        if self.quality[key] == value:
            return
        self.quality[key] = value
        if key == "bad" and self.quality["fair"] <= value:
            self.quality["fair"] = value + 1
        prefs.update("quality", self.quality)
        if key == "bad":
            self._paint_quality()
            self._show_removal_count()
            self.apply_filter()

    def rate_selected(self, rating: str | None) -> None:
        """Dà (o toglie) il voto alle righe selezionate."""
        ids = self.selected_ids()
        if not self.catalog or not ids:
            self.status.setText(_("Select one or more rows."))
            return
        self.rate(ids, rating)
        name = sidebar.RATINGS[rating][1] if rating else _("unrated")
        self.status.setText(_("Rating “{0}”: {1} photos.").format(name, len(ids)))

    def toggle_rating(self, rating: str) -> None:
        """Dai tasti: se tutte le selezionate hanno già quel voto, lo toglie."""
        rows = self._selected_rows()
        if rows and all(self.photos.record(r)["rating"] == rating for r in rows):
            self.rate_selected(None)
        else:
            self.rate_selected(rating)

    def rate(self, ids: list[int], rating: str | None) -> None:
        self.catalog.set_rating(ids, rating)
        self.update_rows(ids)

    def set_view(self, mode: str) -> None:
        self.view_mode = mode
        self.view_buttons[mode].setChecked(True)
        prefs.update("window", {"view": mode})
        if self.content.currentWidget() is not self.dup_view:
            self._show_view()

    def _show_view(self) -> None:
        widget = {"table": self.table, "mosaic": self.mosaic,
                  "single": self.single}[self.view_mode]
        self.content.setCurrentWidget(widget)
        self.preview_box.setVisible(self.view_mode == "table")
        self._refresh_view()
        widget.setFocus()

    def _refresh_view(self) -> None:
        """Mosaico e foto singola seguono righe, filtri e ordine della tabella."""
        if self.view_mode == "mosaic":
            model = self.photos
            photos = [(model.photo_id(r), model.file_name(r), model.path(r),
                       model.rotation(r)[0] or 0, self._tile_info(r))
                      for r in range(model.rowCount())]
            self.mosaic.set_photos(photos)
            self._select_in_mosaic()
        elif self.view_mode == "single":
            if self.table.rowCount() and not self._selected_rows():
                self.table.selectRow(0)  # chiama show_preview
            else:
                self._show_single()

    def _tile_info(self, r: int) -> dict:
        """Voto, qualità, data e doppione della riga `r`, per la cella del mosaico; con
        una persona scelta anche i riquadri dei suoi volti, per vedere chi è."""
        model = self.photos
        score = model.key(r, QUALITY_COL)
        info = {
            "rating": model.record(r)["rating"],
            "quality": score,
            "level": quality_level(score, self.quality),
            "date": model.text(r, DATE_COL)[:10],
            "duplicate": bool(model.text(r, DUP_COL)),
        }
        found = self._person_boxes().get(model.photo_id(r))
        # I riquadri valgono per la foto girata come quando si sono cercati i volti: con
        # una rotazione proposta e non confermata la miniatura è girata in un altro modo.
        if found is not None and found[0] == (model.rotation(r)[0] or 0):
            info["faces"] = found[1]
        return info

    def _person_boxes(self) -> dict[int, tuple[int, list[tuple]]]:
        """I riquadri dei volti della persona scelta (filtro per persona, o persona
        scartata del pannello Persone), per foto. Solo con la pagina Persone aperta:
        nelle altre pagine la foto si vede pulita.

        Con «Evidenzia persone» del menu contestuale, i volti di tutti, in ogni pagina."""
        if self.people_action.isChecked() and self.catalog:
            if self._boxes_cache[0] != "all":
                self._boxes_cache = ("all", self.catalog.person_boxes(None))
            return self._boxes_cache[1]
        if self.sidebar.current != "people":
            return {}
        person = self.person_box.currentData()
        if person is None and self._discarded_person is not None:
            person = self._discarded_person[0]
        if person is None or not self.catalog:
            return {}
        if self._boxes_cache[0] != person:
            self._boxes_cache = (person, self.catalog.person_boxes(person))
        return self._boxes_cache[1]

    def _highlight_toggled(self, on: bool) -> None:
        prefs.update("window", {"highlight_people": on})
        self._refresh_view()
        self.show_preview()

    def _fill_share_menu(self) -> None:
        """La tendina del pulsante di condivisione: i programmi per le foto scelte."""
        menu = self.share_btn.menu()
        menu.clear()
        paths = self._selected_paths()
        if paths:
            openwith.fill_menu(menu, self, paths, self.status.setText)

    def _current_row(self) -> int | None:
        selected = self._selected_rows()
        if not selected:
            return None
        current = self.table.currentRow()
        return current if current in selected else selected[0]

    def _select_in_mosaic(self) -> None:
        row = self._current_row()
        current = None if row is None else self.photos.photo_id(row)
        self.mosaic.select(set(self.selected_ids()), current)

    def _mosaic_selected(self) -> None:
        ids, current = self.mosaic.selected_ids(), self.mosaic.current_id()
        self._syncing = True
        self.table.clearSelection()
        self._select_ids(ids, current)
        self._syncing = False
        self.show_preview()

    def _mosaic_menu(self, position) -> None:
        self.row_menu().exec(self.mosaic.viewport().mapToGlobal(position))

    def _step_photo(self, step: int) -> None:
        count = self.table.rowCount()
        row = self._current_row()
        if not count:
            return
        at = row + step if row is not None else 0
        self.table.selectRow(max(0, min(count - 1, at)))

    def _show_single(self) -> None:
        row = self._current_row()
        if row is None:
            self._single_request = None
            self.single.show_photo(QPixmap(), "", _("No photo to show"))
            return
        name = self.photos.file_name(row)
        request = self._row_request(row, 1600, 1200)
        self._single_request = request
        self._single_faces = self._row_faces(row)
        image = self.preview_loader.request(request, priority=2)
        if image is not None:
            self._put_single(image, name)
        else:
            self.single.name.setText(name)  # la foto di prima resta finché arriva questa
        self._prefetch(row, 1600, 1200)

    def _put_single(self, image, name: str) -> None:
        if image.isNull():
            self.single.show_photo(QPixmap(), name, _("Preview not available."))
        else:
            image = mark_faces(image, self._single_faces, self._single_request)
            self.single.show_photo(QPixmap.fromImage(image), name)

    def _row_request(self, r: int, width: int, height: int) -> tuple:
        """La richiesta per thumbs.Loader: la foto della riga `r` come va mostrata."""
        path = self.photos.path(r)
        degrees, pending = self.photos.rotation(r)
        edits = self.photos.record(r)["edits"]
        # Il ritaglio vale sulla rotazione confermata: con una proposta si mostra senza.
        return (path, degrees or 0, edits if edits and not pending else None, width, height)

    def _row_faces(self, r: int) -> list[tuple]:
        """I riquadri dei volti della persona scelta nella foto della riga `r`, se
        valgono per la foto girata come si mostra (una rotazione proposta la gira
        in un altro modo)."""
        found = self._person_boxes().get(self.photos.photo_id(r))
        if found is None or found[0] != (self.photos.rotation(r)[0] or 0):
            return []
        return found[1]

    def _prefetch(self, r: int, width: int, height: int) -> None:
        """Prepara in anticipo le foto accanto, così passare alla prossima è immediato."""
        count = self.table.rowCount()
        ahead = [row for row in (r + 1, r + 2, r - 1) if 0 <= row < count]  # due dopo, una prima
        for near in ahead:
            self.preview_loader.request(self._row_request(near, width, height), priority=0)

    def _preview_arrived(self, request: tuple, image) -> None:
        if request == self._preview_request:
            self._put_preview(image)
        if request == self._single_request:
            row = self._current_row()
            self._put_single(image, self.photos.file_name(row) if row is not None else "")

    def _put_preview(self, image) -> None:
        if image.isNull():
            self.preview.setPixmap(QPixmap())
            self.preview.setText(_("Preview not available."))
            return
        image = mark_faces(image, self._preview_faces, self._preview_request)
        pixmap = QPixmap.fromImage(image)
        pixmap.setDevicePixelRatio(self.preview.devicePixelRatioF())
        self.preview.setText("")
        self.preview.setPixmap(pixmap)

    def _selected_paths(self) -> list[str]:
        return [self.photos.path(r) for r in self._selected_rows()]

    def show_info(self) -> None:
        """I campi del catalogo e i dati EXIF della foto corrente."""
        row = self._current_row()
        if row is None or not self.catalog:
            self.status.setText(_("Select a photo first."))
            return
        full = self.catalog.row(self.photos.photo_id(row))  # con l'EXIF salvato
        if full is None:
            return
        InfoDialog(full, self.photos.path(row), self).exec()

    def row_menu(self) -> QMenu:
        """Il menu del clic destro sulle righe selezionate."""
        menu = QMenu(self)
        rows = self._selected_rows()
        if rows:
            current = self.table.currentRow()
            row = current if current in rows else rows[0]
            menu.addAction(_("Preview and adjustments"), lambda: self.open_viewer(row))
            menu.addSeparator()
            menu.addAction(_("Set event…"), self.set_event)
            menu.addAction(_("Change date…"), self.change_date)
            events = {self._events.get(self.photos.photo_id(r), "") for r in rows} - {""}
            if len(events) == 1:
                [event_name] = events
                menu.addAction(_("Rename event “{0}”…").format(event_name),
                               lambda: self.rename_event(event_name))
            if events:
                menu.addAction(_("Remove from event “{0}”").format(next(iter(events)))
                               if len(events) == 1 else _("Remove from events"),
                               self.remove_from_event)
            cover = menu.addAction(_("Use as event cover"), self.use_as_cover)
            event = self._events.get(self.photos.photo_id(row), "")
            cover.setEnabled(len(rows) == 1 and bool(event))
            if len(rows) == 1 and event:
                cover.setText(_("Use as cover of “{0}”").format(event))
            self.add_people_menu(menu, rows)
            menu.addAction(self.people_action)
            menu.addAction(_("Information…"), self.show_info)
            menu.addSeparator()
            undo_keys = QKeySequence(QKeySequence.StandardKey.Undo).toString(
                QKeySequence.SequenceFormat.NativeText)
            menu.addAction(f"{_('Undo last edit')}\t{undo_keys}", self.undo_last_edit)
        return menu

    def _table_menu(self, position) -> None:
        # Clic destro su una riga non selezionata: diventa lei la selezione.
        index = self.table.indexAt(position)
        if index.isValid() and index.row() not in self._selected_rows():
            self.table.selectRow(index.row())
        self.row_menu().exec(self.table.viewport().mapToGlobal(position))

    def change_date(self) -> None:
        """Cambia a mano l'anno o la data delle foto selezionate (nel catalogo)."""
        ids = self.selected_ids()
        if not ids:
            return
        text, ok = QInputDialog.getText(
            self, _("Change date"), _("Year (2019) or date (2019-07-14) of the {0} photos:")
            .format(len(ids)))
        if not ok or not text.strip():
            return
        value = text.strip()
        try:
            if re.fullmatch(r"\d{4}", value):
                day = dt.date(int(value), 1, 1)
            else:
                day = dt.date.fromisoformat(value)
        except ValueError:
            dialogs.warn(self, _("Change date"), _("Write the year (2019) or the date (2019-07-14)."))
            return
        self.catalog.set_date(ids, f"{day.isoformat()} 12:00:00")  # a mezzogiorno: nessun fuso
        self.refresh_table()

    def _edit_current(self) -> None:
        """Apre l'editor sulla foto che l'anteprima mostra."""
        rows = self._selected_rows()
        if rows:
            current = self.table.currentRow()
            self.open_viewer(current if current in rows else rows[0])

    def _preview_menu(self, position) -> None:
        if self._selected_rows():
            self.row_menu().exec(self.preview.mapToGlobal(position))

    def visible_ids(self) -> list[int]:
        """Le foto mostrate in tabella, nell'ordine in cui si vedono."""
        return self.photos.ids()

    def open_viewer(self, row: int) -> None:
        if not 0 <= row < self.table.rowCount():
            return
        self._open_viewer_id(self.photos.photo_id(row))

    def _open_viewer_id(self, row_id: int) -> None:
        if not self.catalog:
            return
        if self.viewer is None:
            self.viewer = PhotoViewer(self)
        self.viewer.show()
        self.viewer.raise_()
        self.viewer.activateWindow()
        self.viewer.show_photo(row_id, self.visible_ids())

    def follow_viewer(self, row_id: int) -> None:
        """La tabella segue la foto del visore: gli strumenti (Ruota, Correggi
        prospettiva…) lavorano sulla foto che si sta guardando. Se è già tra le
        selezionate, la selezione resta e cambia solo la foto corrente."""
        r = self._row_of(row_id)
        if r is None:
            return
        index = self.photos.index(r, 0)
        model = self.table.selectionModel()
        flag = QItemSelectionModel.SelectionFlag
        if r in self._selected_rows():
            model.setCurrentIndex(index, flag.NoUpdate)
        else:  # selectRow aggiungerebbe con un tasto Maiuscole o Comando premuto
            model.setCurrentIndex(index, flag.ClearAndSelect | flag.Rows)
        self.table.scrollTo(index)

    def _flush_viewer(self) -> None:
        """Le regolazioni appena fatte nell'anteprima finiscono subito nel catalogo."""
        if self.viewer is not None and self.viewer.isVisible():
            self.viewer.save()

    def _close_viewer(self) -> None:
        """Chiude le finestre che lavorano sul catalogo e sulla sorgente attuali."""
        if self.viewer is not None and self.viewer.isVisible():
            self.viewer.close()

    def viewer_closed(self, changed: bool) -> None:
        if not changed or not self.catalog:
            return
        chosen = set(self.selected_ids())
        self.refresh_table()
        self._select_ids(chosen)

    def _select_ids(self, ids: set[int], current: int | None = None) -> None:
        """Aggiunge alla selezione le righe di quelle foto (e, se c'è, la rende corrente)."""
        model = self.table.selectionModel()
        rows = sorted(r for r in map(self._row_of, ids) if r is not None)
        selection = QItemSelection()
        last = self.table.columnCount() - 1
        start = previous = None
        for r in rows + [None]:  # righe consecutive in un solo intervallo
            if start is not None and (r is None or r != previous + 1):
                selection.select(self.photos.index(start, 0), self.photos.index(previous, last))
                start = None
            if r is not None and start is None:
                start = r
            previous = r
        model.select(selection, QItemSelectionModel.SelectionFlag.Select)
        r = self._row_of(current)
        if r is not None:
            model.setCurrentIndex(self.photos.index(r, 0),
                                  QItemSelectionModel.SelectionFlag.NoUpdate)

    def update_row(self, row_id: int) -> None:
        """Aggiorna le celle di una foto che l'anteprima ha cambiato, senza rifare tutto."""
        self.update_rows([row_id])

    def update_rows(self, ids: list[int]) -> None:
        """Rilegge dal catalogo le foto `ids` e ne aggiorna celle, mosaico e conteggi."""
        fresh = self.catalog.rows_by_id(ids)
        for row_id, row in fresh.items():
            if row_id in self._rows:
                self._rows[row_id] = row
        # Le celle si rifanno dalla riga nuova; se cambia la colonna dell'ordine, le righe
        # si riordinano (selezione e riga corrente le seguono).
        shown = self.photos.update(fresh)
        if self.view_mode == "mosaic":
            for row_id in shown:
                r = self._row_of(row_id)
                if r is not None:
                    self.mosaic.update_info(row_id, self._tile_info(r))
        self.mosaic.viewport().update()
        self._count_timer.start()  # tra un attimo: votare di seguito resta immediato
        self.show_preview()

    def _selected_rows(self) -> list[int]:
        # Dagli intervalli della selezione: selectedRows() chiederebbe al modello ogni
        # cella, e con migliaia di righe selezionate costava secondi.
        rows: set[int] = set()
        for chosen in self.table.selectionModel().selection():
            rows.update(range(chosen.top(), chosen.bottom() + 1))
        return sorted(rows)

    def selected_ids(self) -> list[int]:
        return [self.photos.photo_id(r) for r in self._selected_rows()]

    def show_preview(self) -> None:
        """Aggiorna anteprima, mosaico e foto singola. Più richieste di fila (selezione e
        riga corrente cambiano insieme) diventano un solo aggiornamento."""
        if self._syncing:
            return
        self._preview_timer.start(0)

    def _show_preview_now(self) -> None:
        """Miniatura della riga corrente, come risulterà con la rotazione indicata.

        Usa Pillow, così funziona anche con HEIC; la lettura avviene in secondo piano.
        """
        if self._syncing:
            return
        if self.view_mode == "mosaic" and self.content.currentWidget() is self.mosaic:
            self._select_in_mosaic()
        elif self.view_mode == "single" and self.content.currentWidget() is self.single:
            self._show_single()
        selected = self._selected_rows() if self.table.selectionModel() else []
        self._caption("")
        self.rating_bar.setEnabled(bool(selected))
        self.remove_selected_btn.setEnabled(bool(selected))
        self.info_btn.setEnabled(bool(selected))
        self.share_btn.setEnabled(bool(selected))
        if selected:
            current = self.table.currentRow()
            shown = current if current in selected else selected[0]
            self.rating_bar.set_current(self.photos.record(shown)["rating"])
        else:
            self.rating_bar.set_current(None)
        if not selected:
            self.preview.setPixmap(QPixmap())
            self.preview.setText(_("Select a photo\nto preview it"))
            return
        r = self.table.currentRow() if self.table.currentRow() in selected else selected[0]
        degrees, pending = self.photos.rotation(r)
        if pending:
            self._caption(
                _("Preview with the suggested rotation ({0}° clockwise). If it is "
                    "upright, confirm.").format(degrees))
        elif degrees:
            self._caption(_("Rotated {0}° clockwise (confirmed).").format(degrees))
        if not self.preview_box.isVisible():
            self._preview_request = None
            return
        ratio = self.preview.devicePixelRatioF()
        width = round((sidebar.PANEL_WIDTH - 28) * ratio)
        height = round((PREVIEW_HEIGHT - 8) * ratio)
        request = self._row_request(r, width, height)
        self._preview_request = request
        self._preview_faces = self._row_faces(r)
        image = self.preview_loader.request(request, priority=2)
        if image is not None:
            self._put_preview(image)
        self._prefetch(r, width, height)

    def _caption(self, text: str) -> None:
        self.preview_caption.setText(text)
        self.preview_caption.setVisible(bool(text))
