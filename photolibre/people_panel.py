"""Pannello Persone della barra laterale: l'elenco delle persone riconosciute, i nomi e
le correzioni. Scegliendo una persona la vista principale (tabella, mosaico o foto
singola) mostra solo le sue foto, con il filtro per persona della finestra principale;
le correzioni sui volti valgono per le foto scelte nella vista."""
from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import QSize, Qt
from PySide6.QtGui import QIcon, QKeySequence, QPixmap, QShortcut
from PySide6.QtWidgets import (
    QApplication, QCheckBox, QComboBox, QCompleter, QFileDialog, QGridLayout, QLabel,
    QLineEdit, QListWidget, QListWidgetItem, QSizePolicy, QToolButton, QWidget,
)

from photolibre import birthdays, core, prefs, sidebar
from photolibre.i18n import _
from photolibre import dialogs

ROLE = Qt.ItemDataRole.UserRole
QUICK = 10        # persone con nome nella barra "Sposta a", con i tasti 1…9, 0
QUICK_COLUMNS = 2  # il pannello è stretto
QUICK_TEXT = 100   # pixel per il nome su ogni pulsante


def face_icon(thumb: bytes | None) -> QIcon:
    pixmap = QPixmap()
    pixmap.loadFromData(thumb or b"")
    return QIcon(pixmap)


def sidebar_label(text: str = "") -> QLabel:
    """Una nota in grigio che va a capo, come le altre del pannello."""
    label = QLabel(text)
    label.setProperty("muted", "true")
    label.setWordWrap(True)
    return label


class PeoplePanel:
    """Gli widget e le azioni del pannello; `app._people_panel` li mette nelle schede."""

    def __init__(self, main) -> None:
        self.main = main
        self.sort_box = QComboBox()
        self.sort_box.addItem(_("Sort by number of photos"), "photos")
        self.sort_box.addItem(_("Sort by name"), "name")
        index = self.sort_box.findData(prefs.get("window").get("people_sort", "photos"))
        self.sort_box.setCurrentIndex(max(0, index))
        self.sort_box.currentIndexChanged.connect(self._sort_changed)
        self.show_discarded = QCheckBox(_("Show discarded people"))
        self.show_discarded.toggled.connect(self._discarded_toggled)
        self.people = QListWidget()
        self.people.setIconSize(QSize(40, 40))
        self.people.setMinimumHeight(200)
        # Conta la riga selezionata, non quella corrente: Qt rende corrente la prima riga
        # appena l'elenco prende il focus, senza evidenziarla, e la vista si sarebbe
        # filtrata su una persona che nell'elenco non risulta scelta.
        self.people.setSelectionMode(QListWidget.SelectionMode.SingleSelection)
        self.people.itemSelectionChanged.connect(self._person_chosen)
        self.all_btn = sidebar.button(_("Show everyone"), self.show_everyone,
                                      _("Removes the person filter from the view"), quiet=True)
        self.note = sidebar_label()

        # Un solo campo per dare il nome e per unire: un nome già usato unisce le due
        # persone. Suggerisce i nomi mentre si scrive.
        self.name_box = QComboBox()
        self.name_box.setEditable(True)
        self.name_box.setInsertPolicy(QComboBox.InsertPolicy.NoInsert)
        self.name_box.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        # La larghezza non segue il nome più lungo: il pannello ha una larghezza fissa.
        self.name_box.setSizeAdjustPolicy(
            QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        self.name_box.setMinimumContentsLength(8)
        self.name_box.lineEdit().setPlaceholderText(_("Who is it?"))
        self.name_box.setToolTip(
            _("Type a name and press Return: it applies to every face of the person. A name "
              "already used merges the two people."))
        completer = QCompleter(self.name_box.model(), self.name_box)
        completer.setCaseSensitivity(Qt.CaseSensitivity.CaseInsensitive)
        completer.setFilterMode(Qt.MatchFlag.MatchContains)
        completer.setCompletionMode(QCompleter.CompletionMode.PopupCompletion)
        self.name_box.setCompleter(completer)
        completer.activated.connect(self._name_completed)
        self.name_box.lineEdit().returnPressed.connect(self.apply_name)
        self.name_box.activated.connect(lambda _index: self.apply_name())
        # Il compleanno: dalla rubrica, o scritto qui. Serve agli eventi intelligenti.
        self.birthday_edit = QLineEdit()
        self.birthday_edit.setPlaceholderText(_("Birthday: 6/12/1966 or 6/12"))
        self.birthday_edit.setClearButtonEnabled(True)
        self.birthday_edit.setToolTip(
            _("Day and month, the year if you know it. Smart events then recognize the "
              "birthday from the date, even without a cake"))
        self.birthday_edit.editingFinished.connect(self.apply_birthday)
        self.contacts_btn = sidebar.button(
            _("Birthdays from contacts…"), self.import_contacts,
            _("Reads a contacts file and gives the birthdays to the people with the same "
              "name: vCard (.vcf), Contacts archive of the Mac (.abbu), Outlook or Google "
              "CSV, Windows contacts (.contact). The file is read on this computer"),
            quiet=True)
        self.discard_btn = sidebar.button(
            _("Discard person"), self.discard,
            _("Unknown or not interesting: hidden, and similar faces found later go with "
              "it. It can be restored."))
        self.review_btn = sidebar.button(
            _("Review person"), self.review_person,
            _("Checks this person again with the recognition threshold. Named: selects the "
              "photos whose faces are no longer recognized. Unnamed: searches its faces again "
              "with the current settings (smallest size, detection), moves the faces found "
              "to the right person and selects the photos of the others."))
        self.reject_btn = sidebar.button(
            _("Not this person"), self.reject,
            _("Removes this person's faces from the photos selected in the view; they will "
              "not be given back to it"))
        self.quick_title = sidebar_label(_("Move to:"))
        self.quick_box = QWidget()
        self.quick_grid = QGridLayout(self.quick_box)
        self.quick_grid.setContentsMargins(0, 0, 0, 0)
        self.quick_grid.setHorizontalSpacing(6)
        self.quick_grid.setVerticalSpacing(6)
        self.quick: list[QToolButton] = []
        # I tasti 1…9, 0 valgono nella vista principale, solo con la pagina Persone aperta.
        for view in (main.table, main.mosaic, main.single):
            for key in range(QUICK):
                QShortcut(QKeySequence(str((key + 1) % 10)), view,
                          lambda k=key: self._quick_key(k),
                          context=Qt.ShortcutContext.WidgetShortcut)
        main.person_box.currentIndexChanged.connect(lambda _unused: self._follow_filter())
        main.table.selectionModel().selectionChanged.connect(lambda *_unused: self._buttons())
        self._discarded_person: int | None = None
        self._buttons()

    # ---------- contenuto ----------
    def _chosen_item(self) -> QListWidgetItem | None:
        items = self.people.selectedItems()
        return items[0] if items else None

    def current_person(self) -> int | None:
        item = self._chosen_item()
        return None if item is None else item.data(ROLE)

    def _current_name(self) -> str | None:
        item = self._chosen_item()
        return None if item is None else item.data(ROLE + 1)

    def _choose_row(self, row: int) -> None:
        """Sceglie la riga (-1: nessuna) senza i segnali: chi chiama aggiorna il resto."""
        self.people.blockSignals(True)
        self.people.clearSelection()
        if row >= 0:
            self.people.setCurrentRow(row)
            self.people.item(row).setSelected(True)
        self.people.blockSignals(False)

    def _source_ids(self) -> list[int]:
        """Le foto della sorgente mostrata: l'elenco conta solo quelle."""
        return list(self.main._meta)

    def refresh(self, select: int | None = None) -> None:
        """Rilegge le persone, restando su quella scelta (o su `select`)."""
        catalog = self.main.catalog
        discarded = self.show_discarded.isChecked()
        if select is not None:
            wanted = select
        elif discarded:
            wanted = self.current_person()
        else:
            wanted = self.main.person_box.currentData()  # il filtro della vista comanda
        self.people.blockSignals(True)
        self.people.clear()
        everyone = catalog.people(discarded) if catalog else []
        covers = catalog.person_covers(self._source_ids()) if catalog else {}
        people = [(p, *covers[p["id"]]) for p in everyone if p["id"] in covers]
        if self.sort_box.currentData() == "photos":
            people.sort(key=lambda e: (-e[2], e[0]["name"] is None,
                                       (e[0]["name"] or "").casefold(), e[0]["id"]))
        for person, thumb, count in people:
            label = person["name"] or _("Unnamed")
            item = QListWidgetItem(face_icon(thumb), _("{0}\n{1} photos").format(label, count))
            item.setData(ROLE, person["id"])
            item.setData(ROLE + 1, person["name"])
            self.people.addItem(item)
            if person["id"] == wanted:
                self.people.setCurrentItem(item)
                item.setSelected(True)
        self.people.blockSignals(False)
        shown = catalog.people() if catalog and discarded else everyone
        self._fill_quick(shown)
        self._fill_names(shown)
        if discarded:
            self.main.show_discarded_person(self.current_person())  # foto rilette
        elif self.current_person() != self.main.person_box.currentData():
            self._person_chosen()
        self._note()
        self._buttons()

    def _note(self) -> None:
        if not self.main.catalog:
            text = ""
        elif not self.people.count() and self.show_discarded.isChecked():
            text = _("No discarded person.")
        elif not self.people.count():
            text = _("No face grouped: use “Find faces” in the Analyze page. At least "
                     "three similar faces are needed to form a group.")
        elif self.current_person() is None:
            text = _("Choose a person to see only their photos.")
        else:
            text = ""
        self.note.setText(text)

    def _person_chosen(self) -> None:
        """La persona scelta nell'elenco filtra la vista principale."""
        person = self.current_person()
        if self.show_discarded.isChecked():
            self.main.show_discarded_person(person)
        else:
            self.main.show_discarded_person(None)
            box = self.main.person_box
            index = 0 if person is None else box.findData(person)
            if index >= 0 and index != box.currentIndex():
                box.setCurrentIndex(index)  # chiama apply_filter
        self._note()
        self._buttons()

    def _follow_filter(self) -> None:
        """Il filtro per persona cambiato altrove (pagina Filtri, «Togli i filtri»):
        l'elenco lo segue."""
        if self.show_discarded.isChecked():
            return
        person = self.main.person_box.currentData()
        if person == self.current_person():
            return
        self._choose_row(next((i for i in range(self.people.count())
                               if self.people.item(i).data(ROLE) == person), -1))
        self._note()
        self._buttons()

    def clear_choice(self) -> None:
        """Nessuna persona scelta, senza toccare i filtri (li ha già tolti chi chiama)."""
        self._choose_row(-1)
        self._note()
        self._buttons()

    def show_everyone(self) -> None:
        self._choose_row(-1)
        self._person_chosen()

    def _discarded_toggled(self, _on: bool) -> None:
        self._choose_row(-1)
        self.main.person_box.setCurrentIndex(0)
        self.main.show_discarded_person(None)
        self.refresh()

    def _sort_changed(self) -> None:
        prefs.update("window", {"people_sort": self.sort_box.currentData()})
        self.refresh()

    def _buttons(self) -> None:
        person = self.current_person() is not None
        discarded = self.show_discarded.isChecked()
        self.discard_btn.setText(_("Restore person") if discarded else _("Discard person"))
        self.discard_btn.setEnabled(person)
        for widget in (self.name_box, self.review_btn):
            widget.setEnabled(person and not discarded)
        if not self.name_box.hasFocus():  # non cancella quello che si sta scrivendo
            self.name_box.setEditText(self._current_name() or "")
        named = person and not discarded and bool(self._current_name())
        self.birthday_edit.setEnabled(named)
        if not self.birthday_edit.hasFocus():
            day = (self.main.catalog.birthdays().get(self.current_person())
                   if named and self.main.catalog else None)
            self.birthday_edit.setText(birthdays.shown(day))
        self.contacts_btn.setEnabled(bool(self.main.catalog))
        self.all_btn.setEnabled(person)
        self.reject_btn.setEnabled(person and not discarded and bool(self.selected_faces()))
        movable = person and not discarded and bool(self._quick_faces())
        current = self.current_person()
        for button in self.quick:
            button.setEnabled(movable and button.property("person") != current)

    # ---------- volti nelle foto scelte ----------
    def selected_faces(self) -> list[int]:
        """I volti della persona scelta nelle foto selezionate nella vista."""
        person = self.current_person()
        if person is None or not self.main.catalog:
            return []
        chosen = set(self.main.selected_ids())
        return [f["id"] for f in self.main.catalog.person_faces(person)
                if f["photo_id"] in chosen]

    def _quick_faces(self) -> list[int]:
        """I volti da spostare: quelli delle foto scelte; in un gruppo senza nome, tutti
        se nessuna foto è scelta."""
        person = self.current_person()
        if person is None or not self.main.catalog:
            return []
        if self.main.selected_ids():
            return self.selected_faces()
        if self._current_name():
            return []
        return [f["id"] for f in self.main.catalog.person_faces(person)]

    def _fill_quick(self, everyone) -> None:
        """I pulsanti delle persone con nome che hanno più foto (in tutta la libreria)."""
        for button in self.quick:
            self.quick_grid.removeWidget(button)
            button.deleteLater()
        self.quick = []
        named = sorted((p for p in everyone if p["name"]),
                       key=lambda p: (-p["photos"], p["name"].casefold()))[:QUICK]
        for i, person in enumerate(named):
            key = (i + 1) % 10
            button = QToolButton()
            button.setObjectName("quickPerson")
            # Il tasto 1…9, 0 resta nel suggerimento; i nomi lunghi finiscono con «…»
            # per non allargare il pannello.
            button.setText(button.fontMetrics().elidedText(
                person["name"], Qt.TextElideMode.ElideRight, QUICK_TEXT))
            button.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
            button.setProperty("person", person["id"])
            button.setProperty("key", key)
            button.setToolTip(_("Moves the faces of the selected photos (all of them, in an "
                                "unnamed group) to {0} · key {1}").format(person["name"], key))
            button.clicked.connect(lambda _c=False, p=person["id"]: self.move_to(p))
            self.quick_grid.addWidget(button, i // QUICK_COLUMNS, i % QUICK_COLUMNS)
            self.quick.append(button)
        self.quick_title.setVisible(bool(self.quick))
        self.quick_box.setVisible(bool(self.quick))

    def _quick_key(self, index: int) -> None:
        if (self.main.sidebar.current == "people" and index < len(self.quick)
                and self.quick[index].isEnabled()):
            self.quick[index].click()

    def move_to(self, person: int) -> None:
        faces = self._quick_faces()
        if not faces or person == self.current_person() or self.show_discarded.isChecked():
            return
        self.main.catalog.move_faces(faces, person)
        self._changed()

    # ---------- azioni ----------
    def _fill_names(self, everyone) -> None:
        """I nomi già usati, per il campo del nome."""
        names = sorted((p["name"] for p in everyone if p["name"]), key=str.casefold)
        self.name_box.blockSignals(True)
        self.name_box.clear()
        self.name_box.addItems(names)
        self.name_box.setCurrentIndex(-1)
        self.name_box.blockSignals(False)
        self.name_box.setEditText(self._current_name() or "")

    def _changed(self, select: int | None = None) -> None:
        """Dopo una correzione: tabella, filtro ed elenco si aggiornano; `select` resta
        la persona scelta (anche nel filtro della vista)."""
        self.main.people_changed()
        if select is not None and not self.show_discarded.isChecked():
            index = self.main.person_box.findData(select)
            if index >= 0:
                self.main.person_box.setCurrentIndex(index)  # l'elenco segue

    def _name_completed(self, name: str) -> None:
        """Un nome scelto tra i suggerimenti vale come scritto e confermato."""
        self.name_box.setEditText(name)
        self.apply_name()

    def apply_name(self) -> None:
        """Il nome scritto o scelto: un nome nuovo rinomina, uno già usato unisce."""
        person = self.current_person()
        name = " ".join(self.name_box.currentText().split())
        current = self._current_name() or ""
        if person is None or self.show_discarded.isChecked() or not name or name == current:
            return
        self.name_box.clearFocus()
        self._changed(self.main.catalog.name_person(person, name))

    def apply_birthday(self) -> None:
        """Il compleanno scritto per la persona scelta (vuoto lo toglie)."""
        person = self.current_person()
        if person is None or not self._current_name() or not self.main.catalog:
            return
        day = birthdays.parse_typed(self.birthday_edit.text())
        if day is False:
            self.main.status.setText(_("Birthday not understood: write it like 6/12/1966 "
                                       "or 6/12."))
            return
        if day != self.main.catalog.birthdays().get(person):
            self.main.catalog.set_birthday(person, day)
            self.main.status.setText(
                _("Birthday of {0}: {1}.").format(self._current_name(), birthdays.shown(day))
                if day else _("Birthday of {0} removed.").format(self._current_name()))
        self.birthday_edit.setText(birthdays.shown(day))

    def import_contacts(self) -> None:
        """I compleanni dalla rubrica (.vcf): valgono per le persone con lo stesso nome
        e prendono il posto di quelli scritti a mano."""
        catalog = self.main.catalog
        if not catalog:
            return
        path, _filter = QFileDialog.getOpenFileName(
            self.people, _("Choose the contacts file"), str(Path.home()),
            _("Contacts ({0})").format(birthdays.FILE_TYPES))
        if not path:
            return
        try:
            contacts = birthdays.read_file(Path(path))
        except OSError as exc:
            dialogs.warn(self.people, _("Birthdays from contacts"), str(exc))
            return
        named = {p["id"]: p["name"] for p in catalog.people() if p["name"]}
        found = birthdays.match(contacts, named)
        for person_id, (_contact, day) in found.items():
            catalog.set_birthday(person_id, day)
        missing = sorted((n for i, n in named.items()
                          if i not in found and i not in catalog.birthdays()), key=str.casefold)
        lines = [_("{0} birthdays in the contacts; given to {1} people.").format(
            len(contacts), len(found))]
        lines += [f"• {named[i]}: {birthdays.shown(day)}" for i, (_c, day) in
                  sorted(found.items(), key=lambda e: named[e[0]].casefold())][:15]
        if missing:
            lines += ["", _("Still without a birthday (write it in the field under the "
                            "name): {0}").format(", ".join(missing[:20]))]
        dialogs.inform(self.people, _("Birthdays from contacts"), "\n".join(lines))
        self._buttons()

    def discard(self) -> None:
        """Scarta la persona scelta (o la recupera, se si stanno guardando le scartate)."""
        person = self.current_person()
        if person is None:
            return
        if self.show_discarded.isChecked():
            self.main.catalog.restore_person(person)
        else:
            self.main.catalog.discard_person(person)
        self._changed()

    def reject(self) -> None:
        faces = self.selected_faces()
        if faces:
            self.main.catalog.reject_faces(faces)
            self._changed(self.current_person())

    def review_person(self) -> None:
        """Rivede la persona scelta con la soglia di riconoscimento; nella vista restano
        selezionate le foto da controllare. Un gruppo senza nome si rifà da capo: prima i
        volti delle sue foto si cercano di nuovo con le impostazioni attuali (dimensione
        minima, sicurezza), poi si rivede."""
        person = self.current_person()
        if person is None or self.show_discarded.isChecked():
            return
        main = self.main
        named = any(p["id"] == person and p["name"] for p in main.catalog.people())
        if named or main._job_running():
            self._review(person)
            return
        apply_settings = main._face_settings()

        def work(catalog, tick):
            apply_settings()
            return core.redetect_person(catalog, person, tick)

        def finished(_result, _stopped, error) -> None:
            if error:
                dialogs.error(main, _("Faces"), str(error))
                return
            if any(p["id"] == person for p in main.catalog.people()):
                self._changed(person)
                self._review(person)
            else:
                main.people_changed()
                self.note.setText(_("No face of this group is left with the current "
                                    "settings."))

        main._start_job(_("Loading models…"), _("Faces in"), work, finished)

    def _review(self, person: int) -> None:
        catalog = self.main.catalog
        names = {p["id"]: p["name"] for p in catalog.people()}
        before = names.get(person)
        QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
        try:
            result = core.review_person(catalog, person, self.main.match_spin.value() / 100)
        finally:
            QApplication.restoreOverrideCursor()
        wanted = set(result["weak"] if result["named"] else result["left"])
        photos = {f["photo_id"] for f in catalog.person_faces(person) if f["id"] in wanted}
        self._changed(person)
        self.main.select_photos(photos)
        if result["named"]:
            text = (_("{0} faces are no longer recognized as {1}: their photos are selected.")
                    .format(len(wanted), before) if wanted else
                    _("Every face is still recognized as {0}.").format(before))
        else:
            moved = ", ".join(f"{names.get(p) or '?'} ({n})" for p, n in
                              sorted(result["moved"].items(), key=lambda e: -e[1]))
            text = (_("Moved: {0}.").format(moved) + " " if moved else "")
            text += (_("The photos of {0} faces without a person are selected: remove the "
                       "faces you do not want.").format(len(wanted)) if wanted
                     else _("No face is left without a person."))
        self.note.setText(text)

