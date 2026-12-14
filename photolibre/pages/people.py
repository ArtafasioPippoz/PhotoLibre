"""La pagina Persone: trovare i volti e dar loro un nome.

Una parte di MainWindow (app.py): i metodi usano la finestra come self."""
from __future__ import annotations

from PySide6.QtWidgets import QSpinBox

from photolibre import core, dialogs, prefs, sidebar
from photolibre.i18n import _
from photolibre.pages.base import WindowPart
from photolibre.people_panel import PeoplePanel


class PeoplePage(WindowPart):
    """La pagina Persone: trovare i volti e dar loro un nome."""

    def _people_panel(self) -> sidebar.Panel:
        panel = sidebar.Panel()

        def spin(key: str, low: int, high: int, prefix: str, tip: str) -> QSpinBox:
            box = QSpinBox()
            box.setRange(low, high)
            box.setValue(self.face_prefs[key])
            box.setPrefix(prefix)
            box.setSuffix(" %")
            box.setToolTip(tip)
            # Si salva subito in user.json, come dalle Preferenze.
            box.valueChanged.connect(lambda value, k=key: self._save_face_pref(k, value))
            return box

        self.match_spin = spin(
            "match", 30, 80, _("recognize from "),
            _("How alike a face must be to a named person.\nLower: more faces recognized "
              "in difficult photos, and more mistakes. Default 50 %."))
        self.detect_spin = spin(
            "detect", 40, 95, _("find faces from "),
            _("How sure the detector must be that it is a face.\nLower: also small, blurred "
              "or side faces, and some false faces. Default 70 %. Applies when you search "
              "faces again."))
        self.min_face_spin = spin(
            "min_size", 0, 20, _("faces larger than "),
            _("The smallest face kept, as a share of the photo's shorter side.\nHigher: "
              "ignores small faces in the background. 0 keeps every face the detector "
              "finds. Default 9 %. Applies when you search faces again."))
        # L'elenco delle persone e le correzioni (people_panel.py): la persona scelta
        # filtra la vista principale.
        people = self.people_panel = PeoplePanel(self)
        panel.section(_("People"), people.sort_box, people.people,
                      people.all_btn,
                      people.show_discarded, people.note, people.contacts_btn)
        panel.section(_("Chosen person"), people.name_box, people.birthday_edit,
                      (people.discard_btn, people.review_btn), people.reject_btn,
                      people.quick_title, people.quick_box)
        panel.section(_("Recognition thresholds"), self.match_spin, self.detect_spin,
                      self.min_face_spin, sidebar.button(_("Preferences…"),
                                                lambda: self.open_preferences("people"),
                                                quiet=True))
        return panel

    def _save_face_pref(self, key: str, value: int) -> None:
        """Una soglia dei volti cambiata nel pannello Persone: vale da subito e resta."""
        if self.face_prefs.get(key) != value:
            self.face_prefs[key] = value
            prefs.update("faces", {key: value})

    def _show_face_counts(self) -> None:
        if not self.catalog:
            self.recheck_note.setText("")
            return
        free, ignored = core.face_counts(self.catalog)
        self.recheck_note.setText(_("Without a person: {0}. Ignored: {1}.").format(free, ignored))

    def recheck_faces(self) -> None:
        if self._enqueue(_("Re-check faces"), self.recheck_faces) or not self.catalog:
            return
        free, ignored = core.face_counts(self.catalog)
        if not free and not ignored:
            self.status.setText(_("No face to check again: press “Find faces” first."))
            return
        # Si chiede solo se ci sono volti ignorati: altrimenti non c'è niente da scegliere.
        with_ignored = False
        if ignored and not self._queued:
            only = _("Unassigned only ({0})").format(free)
            picked = self._ask(
                _("Re-check faces"),
                _("Also search again the photos with ignored faces?"),
                _("Ignored faces, if you include them, are no longer ignored."),
                [only, _("Also ignored ones ({0})").format(ignored)])
            if picked is None:
                return
            with_ignored = picked != only
        match = self.match_spin.value() / 100
        apply_settings = self._face_settings()

        def work(catalog, tick):
            apply_settings()
            return core.recheck_faces(catalog, match, with_ignored, tick)

        def finished(result, stopped, error) -> None:
            self.people_changed()
            if error:
                dialogs.error(self, _("Faces"), str(error))
                return
            done, found, failed, assigned, groups = result
            message = (_("Photos searched again: {0}, faces: {1}. Assigned to named people: "
                         "{2}. Unnamed groups: {3}.").format(done, found, assigned, groups))
            if failed:
                message += _(" Errors: {0}.").format(failed)
            if stopped:
                message = _("Stopped. {0}").format(message)
            self.status.setText(message)

        self._start_job(_("Loading models…"), _("Faces in"), work, finished)

    def _face_settings(self):
        """Le impostazioni attuali dei volti (sicurezza e dimensione minima), da applicare
        nel lavoro in secondo piano prima di cercare: ogni ricerca usa quelle di adesso."""
        detect, min_size = self.detect_spin.value() / 100, self.min_face_spin.value()

        def apply() -> None:
            from photolibre import faces
            faces.set_min_score(detect)
            faces.set_min_percent(min_size)
        return apply

    def find_faces(self) -> None:
        if self._enqueue(_("Find faces"), self.find_faces):
            return
        src = self._src()
        if not src or not self.catalog:
            return
        missing, total = core.missing_faces(self.catalog, src)
        if total == 0:
            self.status.setText(_("Import some photos first (step 2)."))
            return
        only_missing = True
        if self._queued and not missing:
            return
        if missing < total and not self._queued:
            done_before = total - missing
            only_new = _("New ones only ({0})").format(missing)
            picked = self._ask(
                _("Find faces"), _("Faces were already searched in {0} of {1} photos.").format(done_before, total),
                _("Names and corrections are kept in any case."),
                [only_new, _("Search all again")])
            if picked is None:
                return
            only_missing = picked == only_new
        todo = missing if only_missing else total

        match = self.match_spin.value() / 100
        apply_settings = self._face_settings()

        def work(catalog, tick):
            apply_settings()
            done, found, failed = core.find_faces(catalog, src, only_missing, tick)
            assigned, groups = core.group_faces(catalog, match)
            return done, found, failed, assigned, groups

        def finished(result, stopped, error) -> None:
            self.people_changed()
            if error:
                dialogs.error(self, _("Faces"), str(error))
                return
            done, found, failed, assigned, groups = result
            message = (_("Photos searched: {0}, faces: {1}. Assigned to named people: {2}. "
                           "Unnamed groups: {3}.").format(done, found, assigned, groups))
            if failed:
                message += _(" Errors: {0}.").format(failed)
            if stopped:
                message = (_("Stopped after {0} of {1} photos, saved and grouped. “New ones "
                               "only” resumes with the rest. {2}").format(done, todo, message))
            self.status.setText(message)
            if self.catalog.people() and not self._close_requested and not self._queue:
                self.sidebar.select("people")  # l'elenco delle persone trovate

        self._start_job(_("Loading models…"), _("Faces in"), work, finished)

    def show_discarded_person(self, person: int | None) -> None:
        """Mostra nella vista solo le foto di una persona scartata (None: nessuna)."""
        before = self._discarded_person
        self._discarded_person = None
        if person is not None and self.catalog:
            faces = self.catalog.person_faces(person)
            name = next((p["name"] for p in self.catalog.people(True) if p["id"] == person),
                        None)
            self._discarded_person = (person, name or _("Unnamed"),
                                      {f["photo_id"] for f in faces})
        if before is not None or self._discarded_person is not None:
            self.apply_filter()

    def select_photos(self, ids: set[int]) -> None:
        """Seleziona nella vista proprio queste foto (la prima diventa corrente)."""
        self.table.clearSelection()
        first = next((self.photos.photo_id(r) for r in sorted(
            r for r in map(self._row_of, ids) if r is not None)), None)
        self._select_ids(ids, first)

    def people_changed(self) -> None:
        """Nomi o volti cambiati: aggiorna colonne, filtro e anteprima."""
        if not self.catalog:
            return
        self._who = self.catalog.photo_people()
        self._boxes_cache = (None, {})  # volti spostati o tolti: i riquadri si rileggono
        rows = {r["id"]: r for r in self.catalog.rows(self._root())}
        self.photos.set_people(self._who)
        self.photos.update(rows)
        self._fill_people()
        self._show_face_counts()
        self.apply_filter()
        if self.viewer is not None and self.viewer.isVisible():
            self.viewer.show_faces()
        if self.people_panel is not None:
            self.people_panel.refresh()

    def delete_faces(self) -> None:
        if not self.catalog:
            return
        if not self._ask(_("Delete face data"),
                         _("Delete faces, names and crops from the whole catalog?"),
                         _("Photos are not touched. The names you gave are lost."),
                         [_("Delete")]):
            return
        self.catalog.delete_face_data()
        self.people_changed()
        self.status.setText(_("Face data deleted from the catalog."))

    def clear_birthdays(self) -> None:
        if not self.catalog:
            return
        count = len(self.catalog.birthdays())
        if not count:
            self.status.setText(_("No birthday saved."))
            return
        if not self._ask(_("Delete birthdays"),
                         _("Delete the {0} birthdays saved in the catalog?").format(count),
                         _("People and photos are not touched; the events already named "
                           "stay as they are."), [_("Delete")]):
            return
        self.catalog.clear_birthdays()
        if self.people_panel is not None:
            self.people_panel.refresh()
        self.status.setText(_("Birthdays deleted from the catalog."))
