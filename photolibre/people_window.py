"""Finestra Persone: i gruppi di volti simili, i nomi e le correzioni."""
from __future__ import annotations

from PySide6.QtCore import QSize, Qt
from PySide6.QtGui import QIcon, QKeySequence, QPixmap, QShortcut
from PySide6.QtWidgets import (
    QApplication, QCheckBox, QComboBox, QGridLayout, QHBoxLayout, QInputDialog, QLabel,
    QListView, QListWidget, QListWidgetItem, QMessageBox, QSizePolicy, QToolButton,
    QVBoxLayout, QWidget,
)

from photolibre import core, prefs, sidebar
from photolibre.i18n import _

ROLE = Qt.ItemDataRole.UserRole
QUICK = 10        # persone con nome nella barra "Sposta a", con i tasti 1…9, 0
QUICK_COLUMNS = 5


def face_icon(thumb: bytes | None) -> QIcon:
    pixmap = QPixmap()
    pixmap.loadFromData(thumb or b"")
    return QIcon(pixmap)


class PeopleWindow(QWidget):
    def __init__(self, main) -> None:
        super().__init__(main, Qt.WindowType.Window)
        self.main = main
        self.setWindowTitle(_("People"))
        screen = QApplication.primaryScreen().availableGeometry()
        self.resize(min(1000, screen.width() - 80), min(700, screen.height() - 80))
        self.setMinimumSize(760, 480)

        outer = QHBoxLayout(self)
        outer.setContentsMargins(10, 10, 10, 8)
        outer.setSpacing(10)

        left = QVBoxLayout()
        self.sort_box = QComboBox()
        self.sort_box.addItem(_("Sort by number of photos"), "photos")
        self.sort_box.addItem(_("Sort by name"), "name")
        index = self.sort_box.findData(prefs.get("window").get("people_sort", "photos"))
        self.sort_box.setCurrentIndex(max(0, index))
        self.sort_box.currentIndexChanged.connect(self._sort_changed)
        left.addWidget(self.sort_box)
        self.people = QListWidget()
        self.people.setIconSize(QSize(44, 44))
        self.people.setFixedWidth(230)
        self.people.currentItemChanged.connect(lambda *_unused: self.show_faces())
        left.addWidget(self.people, 1)
        self.name_btn = sidebar.button(_("Name…"), self.rename,
                                       _("The name applies to every face of the group"),
                                       primary=True)
        self.merge_btn = sidebar.button(_("Merge with…"), self.merge,
                                        _("They are the same person"))
        self.forget_btn = sidebar.button(_("Dissolve"), self.forget,
                                         _("Removes name and faces from this person"))
        self.discard_btn = sidebar.button(
            _("Discard person"), self.discard,
            _("Unknown or not interesting: hidden and not proposed again"))
        self.show_discarded = QCheckBox(_("Show discarded people"))
        self.show_discarded.toggled.connect(lambda _unused: self.refresh())
        for widget in (self.name_btn, self.merge_btn, self.forget_btn, self.discard_btn,
                       self.show_discarded):
            left.addWidget(widget)
        outer.addLayout(left)

        right = QVBoxLayout()
        self.photo_ids: set[int] | None = None
        self.scope = QLabel("")
        self.show_all = sidebar.button(_("Show all"), lambda: (self.set_photos(None),
                                                               self.refresh()))
        scope_row = QHBoxLayout()
        scope_row.addWidget(self.scope)
        scope_row.addStretch(1)  # il pulsante resta a destra anche senza la frase
        scope_row.addWidget(self.show_all)
        right.addLayout(scope_row)
        self.title = QLabel("")
        self.title.setProperty("role", "subtitle")
        right.addWidget(self.title)
        self.quick_title = QLabel(_("Move to:"))
        self.quick_title.setProperty("muted", True)
        self.quick_grid = QGridLayout()
        self.quick_grid.setHorizontalSpacing(6)
        self.quick_grid.setVerticalSpacing(6)
        self.quick: list[QToolButton] = []
        quick_row = QHBoxLayout()
        quick_row.addWidget(self.quick_title, 0, Qt.AlignmentFlag.AlignTop)
        quick_row.addLayout(self.quick_grid, 1)
        right.addLayout(quick_row)
        for key in range(QUICK):
            shortcut = QShortcut(QKeySequence(str((key + 1) % 10)), self)
            shortcut.activated.connect(lambda k=key: self._quick_key(k))
        self.faces = QListWidget()
        self.faces.setViewMode(QListView.ViewMode.IconMode)
        self.faces.setIconSize(QSize(112, 112))
        self.faces.setGridSize(QSize(122, 140))
        self.faces.setResizeMode(QListView.ResizeMode.Adjust)
        self.faces.setMovement(QListView.Movement.Static)
        self.faces.setSelectionMode(QListWidget.SelectionMode.ExtendedSelection)
        self.faces.itemDoubleClicked.connect(lambda _unused: self.show_photo())
        self.faces.itemSelectionChanged.connect(self._buttons)
        right.addWidget(self.faces, 1)
        row = QHBoxLayout()
        self.face_buttons = [
            sidebar.button(_("Not this person"), self.reject,
                           _("Removes the selected faces; they will not be given back")),
            sidebar.button(_("Move to…"), self.move, _("To another person, also a new one")),
            sidebar.button(_("Ignore"), self.ignore, _("Not a face, or not interesting")),
            sidebar.button(_("Show photo"), self.show_photo, _("Also with a double click")),
        ]
        for widget in self.face_buttons:
            row.addWidget(widget)
        self.review_btn = sidebar.button(
            _("Review person"), self.review_person,
            _("Checks this person again with the thresholds below. Named: selects the faces "
              "no longer recognized. Unnamed: moves the faces found to the right person and "
              "leaves the others selected."))
        row.addWidget(self.review_btn)
        row.addStretch(1)
        right.addLayout(row)
        # Le soglie del riconoscimento: gli widget sono della finestra principale, che ne
        # legge i valori quando cerca e riconosce i volti.
        thresholds = QHBoxLayout()
        thresholds.addWidget(QLabel(_("Recognition thresholds:")))
        thresholds.addWidget(main.match_spin)
        thresholds.addWidget(main.detect_spin)
        thresholds.addStretch(1)
        right.addLayout(thresholds)
        hint = QLabel(_("Lower values help with difficult photos, but allow more mistakes. "
                        "“Recognize” applies when you name or re-check faces."))
        hint.setProperty("muted", True)
        hint.setWordWrap(True)
        right.addWidget(hint)
        self.note = QLabel("")
        self.note.setProperty("muted", True)
        self.note.setWordWrap(True)
        right.addWidget(self.note)
        outer.addLayout(right, 1)
        self.set_photos(None)

    # ---------- contenuto ----------
    def set_photos(self, photo_ids: list[int] | None) -> None:
        """Solo le persone e i volti di queste foto (None: tutte)."""
        self.photo_ids = None if photo_ids is None else set(photo_ids)
        self.scope.setText("" if photo_ids is None else
                           _("Only the {0} selected photos").format(len(self.photo_ids)))
        self.scope.setVisible(photo_ids is not None)
        self.show_all.setVisible(photo_ids is not None)

    def review_person(self) -> None:
        """Rivede la persona scelta con le soglie impostate qui sotto."""
        person = self.current_person()
        if person is None or self.show_discarded.isChecked():
            return
        names = {p["id"]: p["name"] for p in self.main.catalog.people()}
        before = names.get(person)
        QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
        try:
            result = core.review_person(self.main.catalog, person,
                                        self.main.match_spin.value() / 100)
        finally:
            QApplication.restoreOverrideCursor()
        self._changed(person)
        wanted = set(result["weak"] if result["named"] else result["left"])
        first = None
        for i in range(self.faces.count()):
            item = self.faces.item(i)
            if item.data(ROLE) in wanted:
                item.setSelected(True)
                first = first or item
        if first is not None:
            self.faces.scrollToItem(first)
        if result["named"]:
            text = (_("{0} faces are no longer recognized as {1}: they are selected.")
                    .format(len(wanted), before) if wanted else
                    _("Every face is still recognized as {0}.").format(before))
        else:
            moved = ", ".join(f"{names.get(p) or '?'} ({n})" for p, n in
                              sorted(result["moved"].items(), key=lambda e: -e[1]))
            text = (_("Moved: {0}.").format(moved) + " " if moved else "")
            text += (_("{0} faces without a person are selected: delete them by hand if you "
                       "do not want them.").format(len(wanted)) if wanted
                     else _("No face is left without a person."))
        self.note.setText(text)

    def _faces_of(self, person: int) -> list:
        rows = self.main.catalog.person_faces(person)
        if self.photo_ids is None:
            return rows
        return [f for f in rows if f["photo_id"] in self.photo_ids]

    def current_person(self) -> int | None:
        item = self.people.currentItem()
        return None if item is None else item.data(ROLE)

    def selected_faces(self) -> list[int]:
        return [i.data(ROLE) for i in self.faces.selectedItems()]

    def refresh(self, select: int | None = None) -> None:
        """Rilegge persone e volti, restando sulla persona scelta."""
        wanted = select if select is not None else self.current_person()
        row_before = self.people.currentRow()
        self.people.blockSignals(True)
        self.people.clear()
        discarded = self.show_discarded.isChecked()
        everyone = self.main.catalog.people(discarded)
        covers = self.main.catalog.person_covers(
            None if self.photo_ids is None else sorted(self.photo_ids))
        people = [(p, *covers[p["id"]]) for p in everyone if p["id"] in covers]
        if self.sort_box.currentData() == "photos":
            people.sort(key=lambda e: (-e[2], e[0]["name"] is None,
                                       (e[0]["name"] or "").casefold(), e[0]["id"]))
        for person, thumb, count in people:
            label = person["name"] or _("Unnamed")
            item = QListWidgetItem(face_icon(thumb),
                                   _("{0}\n{1} photos").format(label, count))
            item.setData(ROLE, person["id"])
            item.setData(ROLE + 1, person["name"])
            self.people.addItem(item)
            if person["id"] == wanted:
                self.people.setCurrentItem(item)
        if self.people.currentItem() is None and self.people.count():
            self.people.setCurrentRow(min(max(row_before, 0), self.people.count() - 1))
        self.people.blockSignals(False)
        self._fill_quick(everyone if not discarded else self.main.catalog.people())
        self.show_faces()
        if not self.people.count() and self.photo_ids is not None:
            self.note.setText(_("No face found in the selected photos."))
        elif not self.people.count() and discarded:
            self.note.setText(_("No discarded person."))
        elif not self.people.count():
            self.note.setText(_("No face grouped: use “Find faces” in the AI page. At least "
                                  "three similar faces are needed to form a group."))

    def show_faces(self) -> None:
        self.faces.clear()
        person = self.current_person()
        item = self.people.currentItem()
        name = None if item is None else item.data(ROLE + 1)
        rows = [] if person is None else self._faces_of(person)
        for face in rows:
            entry = QListWidgetItem(face_icon(face["thumb"]),
                                    (face["date_taken"] or "")[:10])
            entry.setData(ROLE, face["id"])
            entry.setData(ROLE + 1, face["photo_id"])
            entry.setToolTip(face["src_path"])
            self.faces.addItem(entry)
        self.title.setText("" if person is None else
                           _("{0}  ·  {1} faces").format(name or _("Unnamed"), len(rows)))
        self.note.setText("" if person is None else
                          _("Check the faces before naming: naming confirms all of them.") if name is None else
                          _("Faces added automatically can be removed with “Not this person”."))
        self._buttons()

    def _buttons(self) -> None:
        person = self.current_person() is not None
        discarded = self.show_discarded.isChecked()
        self.discard_btn.setText(_("Restore person") if discarded else _("Discard person"))
        self.discard_btn.setEnabled(person)
        for widget in (self.name_btn, self.merge_btn, self.forget_btn):
            widget.setEnabled(person and not discarded)
        item = self.people.currentItem()
        self.name_btn.setText(_("Rename…") if item is not None and item.data(ROLE + 1)
                              else _("Name…"))
        self.review_btn.setEnabled(person and not discarded)
        chosen = bool(self.faces.selectedItems()) and not discarded
        for widget in self.face_buttons:
            widget.setEnabled(chosen)
        movable = bool(self._quick_faces()) and not discarded
        current = self.current_person()
        for button in self.quick:
            button.setEnabled(movable and button.property("person") != current)

    # ---------- barra "Sposta a" ----------
    def _sort_changed(self) -> None:
        prefs.update("window", {"people_sort": self.sort_box.currentData()})
        self.refresh()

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
            button.setText(person["name"])  # il tasto 1…9, 0 resta nel suggerimento
            button.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
            button.setProperty("person", person["id"])
            button.setProperty("key", key)
            button.setToolTip(_("Moves the selected faces (all of them, in an unnamed "
                                "group) to {0} · key {1}").format(person["name"], key))
            button.setMinimumWidth(80)
            button.clicked.connect(lambda _c=False, p=person["id"]: self.move_to(p))
            self.quick_grid.addWidget(button, i // QUICK_COLUMNS, i % QUICK_COLUMNS)
            self.quick.append(button)
        self.quick_title.setVisible(bool(self.quick))

    def _quick_faces(self) -> list[int]:
        """I volti da spostare: quelli scelti; in un gruppo senza nome, tutti se non se ne
        è scelto nessuno."""
        chosen = self.selected_faces()
        if chosen:
            return chosen
        item = self.people.currentItem()
        if item is None or item.data(ROLE + 1):
            return []
        return [self.faces.item(i).data(ROLE) for i in range(self.faces.count())]

    def _quick_key(self, index: int) -> None:
        if index < len(self.quick) and self.quick[index].isEnabled():
            self.quick[index].click()

    def move_to(self, person: int) -> None:
        faces = self._quick_faces()
        if not faces or person == self.current_person() or self.show_discarded.isChecked():
            return
        self.main.catalog.move_faces(faces, person)
        self._changed()

    # ---------- azioni ----------
    def _names(self) -> list[str]:
        return [p["name"] for p in self.main.catalog.people() if p["name"]]

    def _ask_name(self, title: str, label: str, current: str = "") -> str | None:
        """Un nome nuovo o uno già usato (lista con campo libero)."""
        names = self._names()
        if current and current not in names:
            names.insert(0, current)
        index = names.index(current) if current in names else 0
        items = names if current or not names else ["", *names]
        name, ok = QInputDialog.getItem(self, title, label, items,
                                        index if current else 0, True)
        name = " ".join(name.split())
        return name if ok and name else None

    def _changed(self, select: int | None = None) -> None:
        self.refresh(select)
        self.main.people_changed()

    def rename(self) -> None:
        person = self.current_person()
        if person is None:
            return
        current = self.people.currentItem().data(ROLE + 1) or ""
        name = self._ask_name(_("Name"), _("Who is it?"), current)
        if name is None or name == current:
            return
        other = self.main.catalog.person_named(name)
        if other is not None and other != person and not self._confirm(
                _("“{0}” already exists: merge the two groups?").format(name)):
            return
        self._changed(self.main.catalog.name_person(person, name))

    def merge(self) -> None:
        person = self.current_person()
        others = [p for p in self.main.catalog.people() if p["id"] != person]
        if person is None or not others:
            return
        labels = [_("{0}  ·  {1} photos  (no. {2})")
            .format(p['name'] or _("Unnamed"), p['photos'], p['id'])
                  for p in others]
        label, ok = QInputDialog.getItem(self, _("Merge"), _("Merge this person with:"),
                                         labels, 0, False)
        if not ok:
            return
        other = others[labels.index(label)]
        mine = self.people.currentItem().data(ROLE + 1)
        # Resta quella con il nome; tra due nomi, quella scelta nell'elenco.
        keep, gone = (other["id"], person)
        if mine and not other["name"]:
            keep, gone = person, other["id"]
        faces = [f["id"] for f in self.main.catalog.person_faces(gone)]
        self.main.catalog.move_faces(faces, keep)
        self._changed(keep)

    def forget(self) -> None:
        person = self.current_person()
        if person is None or not self._confirm(
                _("Dissolve this person? Photos do not change; the faces become free at the "
                    "next grouping.")):
            return
        self.main.catalog.forget_person(person)
        self._changed()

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
            self._changed()

    def ignore(self) -> None:
        faces = self.selected_faces()
        if faces:
            self.main.catalog.ignore_faces(faces)
            self._changed()

    def move(self) -> None:
        faces = self.selected_faces()
        if not faces:
            return
        name = self._ask_name(_("Move"), _("Who do the {0} selected faces belong to?")
            .format(len(faces)))
        if name is None:
            return
        target = self.main.catalog.person_named(name)
        if target is None:
            target = self.main.catalog.add_person(name)
        self.main.catalog.move_faces(faces, target)
        self._changed()

    def show_photo(self) -> None:
        item = self.faces.currentItem()
        if item is not None:
            self.main.show_photo_by_id(item.data(ROLE + 1))

    def _confirm(self, text: str) -> bool:
        return QMessageBox.question(self, _("People"), text) == QMessageBox.StandardButton.Yes
