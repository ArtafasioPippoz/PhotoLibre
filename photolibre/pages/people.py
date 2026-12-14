"""La pagina Persone: trovare i volti e dar loro un nome.

Una parte di MainWindow (app.py): i metodi usano la finestra come self."""
from __future__ import annotations

from PySide6.QtWidgets import QInputDialog, QMenu, QSpinBox

from photolibre import core, dialogs, prefs, sidebar
from photolibre.i18n import _
from photolibre.pages.base import WindowPart
from photolibre.people_panel import PeoplePanel, face_icon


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
            _("The smallest face shown, as a share of the photo's shorter side.\nHigher: "
              "hides the small faces in the background, without deleting them. 0 shows "
              "every face the detector finds. Default 9 %."))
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

    # ---------- menu del tasto destro sulle foto ----------
    def add_people_menu(self, menu: QMenu, rows: list[int]) -> None:
        """«Mostra persona» (le persone delle foto scelte: filtra la vista su una) e
        «Assegna persona»: con una foto sola e più volti si sceglie il volto; con più
        foto il nome va dove c'è un solo volto senza nome."""
        if not self.catalog:
            return
        ids = [self.photos.photo_id(r) for r in rows]
        present: dict[int, str | None] = {}
        for photo in ids:
            for person, name in self._who.get(photo, []):
                present.setdefault(person, name)
        show = menu.addMenu(_("Show person"))
        show.setEnabled(bool(present))
        covers = self.catalog.person_covers(ids) if present else {}
        order = sorted(present.items(), key=lambda p: (p[1] is None, (p[1] or "").casefold(), p[0]))
        for person, name in order:
            show.addAction(face_icon(covers.get(person, (None,))[0]), name or _("Unnamed"),
                           lambda _c=False, p=person: self.show_person(p))
        if len(ids) > 1:
            menu.addAction(_("Assign person…"), lambda: self.assign_person(ids))
            return
        found = self.catalog.faces_of(ids[0])
        if len(found) <= 1:
            action = menu.addAction(_("Assign person…"), lambda: self.assign_person(ids))
            action.setEnabled(bool(found))
            if not found:
                action.setText(_("Assign person (no face found)"))
            return
        assign = menu.addMenu(_("Assign person"))
        for number, face in enumerate(found, 1):  # in ordine da sinistra
            assign.addAction(
                face_icon(face["thumb"]),
                _("Face {0} from the left: {1}").format(number, face["name"] or _("Unnamed")),
                lambda _c=False, f=face["id"]: self.assign_person(ids, f))

    def show_person(self, person: int) -> None:
        """Mostra nella vista solo le foto di quella persona (il filtro Persona)."""
        index = self.person_box.findData(person)
        if index < 0:
            self.status.setText(_("This person is not among the photos shown."))
            return
        self.person_box.setCurrentIndex(index)

    def _ask_person(self) -> int | None:
        """Chiede un nome (uno già usato o nuovo) e ne dà la persona."""
        names = sorted((p["name"] for p in self.catalog.people() if p["name"]), key=str.casefold)
        name, ok = QInputDialog.getItem(self, _("Assign person"), _("Who is it?"),
                                        ["", *names], 0, True)
        name = " ".join(name.split())
        if not ok or not name:
            return None
        person = self.catalog.person_named(name)
        return self.catalog.add_person(name) if person is None else person

    def assign_person(self, ids: list[int], face: int | None = None) -> None:
        """Dà un nome ai volti delle foto `ids`: il volto `face` se scelto; altrimenti in
        ogni foto il solo volto (o il solo senza nome). Le foto con più volti senza nome
        restano: lì bisogna scegliere il volto, una foto alla volta."""
        if not self.catalog or self._job_running():
            return
        person = self._ask_person()
        if person is None:
            return
        chosen, crowded, empty = [], 0, 0
        for photo in ids:
            found = self.catalog.faces_of(photo)
            if face is not None:
                chosen += [f["id"] for f in found if f["id"] == face]
                continue
            if any(f["person_id"] == person for f in found):
                continue  # c'è già
            # Una foto sola con un volto solo: si può anche correggere un nome. Con più
            # foto solo i volti senza nome, per non cambiare per sbaglio quelli già dati.
            single = len(ids) == 1 and len(found) == 1
            free = found if single else [f for f in found if not f["name"]]
            if len(free) == 1:
                chosen.append(free[0]["id"])
            elif free:
                crowded += 1
            else:
                empty += not found
        if chosen:
            self.catalog.move_faces(chosen, person)
        name = next((p["name"] for p in self.catalog.people() if p["id"] == person), "")
        message = _("{0} assigned in {1} photos.").format(name, len(chosen))
        if crowded:
            message += _(" {0} photos have several faces without a name: right-click one "
                         "photo at a time to choose the face.").format(crowded)
        if empty:
            message += _(" {0} photos have no face found.").format(empty)
        self.status.setText(message)
        selected = set(self.selected_ids())
        self.people_changed()
        self._select_ids(selected)

    def _save_face_pref(self, key: str, value: int) -> None:
        """Una soglia dei volti cambiata nel pannello Persone: vale da subito e resta."""
        if self.face_prefs.get(key) != value:
            self.face_prefs[key] = value
            prefs.update("faces", {key: value})
        if key == "min_size":
            self._face_min_changed()

    def _face_min_changed(self) -> None:
        """Dimensione minima cambiata: i volti più piccoli si nascondono (non si cancellano),
        quelli tornati sopra la soglia ricompaiono."""
        if core.FACE_MIN_PERCENT != self.face_prefs["min_size"]:
            core.set_face_min_percent(self.face_prefs["min_size"])
            self._face_min_timer.start()

    def _apply_face_min(self) -> None:
        if not self.catalog:
            return
        if self._job_running():  # il lavoro scrive: si riprova dopo
            self._face_min_timer.start()
            return
        self.catalog.refresh_face_counts()
        self.people_changed()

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
            # Tutte già cercate: «solo le nuove» non farebbe niente, resta solo da rifare.
            choices = [only_new, _("Search all again")] if missing else [_("Search all again")]
            picked = self._ask(
                _("Find faces"), _("Faces were already searched in {0} of {1} photos.").format(done_before, total),
                _("Names and corrections are kept in any case."), choices)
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
