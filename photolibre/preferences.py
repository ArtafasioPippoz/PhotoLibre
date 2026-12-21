"""Finestra Preferenze, con il navigatore a sinistra.

Ripresa da quella di ChartLibre (app/dialogs/settings_dialog.py): a ogni voce del
navigatore corrisponde una pagina con un'intestazione e un riquadro di campi.
La finestra non salva nulla: restituisce le scelte con values().
"""
from __future__ import annotations

from PySide6.QtCore import QSize, Qt, Signal
from PySide6.QtGui import QPixmap
from PySide6.QtWidgets import (
    QCheckBox, QComboBox, QFormLayout, QHBoxLayout, QLabel,
    QListWidget, QListWidgetItem, QPlainTextEdit, QScrollArea, QSpinBox, QStackedWidget,
    QTabWidget, QVBoxLayout, QWidget,
)

from photolibre import i18n, labels, prefs, sidebar, tagging, themes, thumbs, translate
from photolibre.dialogs import PhotoDialog
from photolibre.i18n import _
from photolibre.window_shared import COLUMNS, NEVER_HIDDEN, TECHNICAL_KEYS

# chiave -> (titolo, icona, colore del riquadro, frase)
PAGES = {
    "appearance": (_("Appearance"), "appearance", "#3b82f6", _("Application style and theme.")),
    "quality": (_("Quality"), "quality", "#e8860c", _("Score colors and duplicate photos.")),
    "copy": (_("Export"), "copy", "#22a06b", _("How converted photos are written.")),
    "editing": (_("Editing"), "wand", "#db2777",
                _("What the tools that change a photo do with the result.")),
    "environment": (_("Environment"), "images", "#8b5cf6",
                    _("The model that recognizes indoor, sea and mountain.")),
    "people": (_("People"), "people", "#c2410c",
               _("The model that counts people and the face recognition thresholds.")),
    "privacy": (_("Privacy"), "privacy", "#475569",
                _("What PhotoLibre keeps about the people in your photos.")),
    "storage": (_("Storage"), "history", "#0e7490",
                _("Space PhotoLibre uses on this computer to show photos faster.")),
}

# Tetti della cache delle miniature, in MB (0 = nessuna).
CACHE_SIZES = (0, 64, 128, 256, 512, 1024, 2048)


# I nomi delle lingue si scrivono ciascuno nella propria.
LANGUAGE_NAMES = {"en": "English", "it": "Italiano"}


def _languages() -> dict[str, str]:
    return {i18n.AUTO_LANGUAGE: _("Automatic"),
            **{code: LANGUAGE_NAMES.get(code, code) for code in i18n.available_languages()}}


def _combo(items: dict) -> QComboBox:
    box = QComboBox()
    for key, text in items.items():
        box.addItem(text, key)
    return box


def _spin(low: int, high: int, suffix: str = "", step: int = 5) -> QSpinBox:
    spin = QSpinBox()
    spin.setRange(low, high)
    spin.setSingleStep(step)
    spin.setSuffix(suffix)
    return spin


def _select(box: QComboBox, value) -> None:
    box.setCurrentIndex(max(box.findData(value), 0))


def _muted(text: str) -> QLabel:
    label = QLabel(text)
    label.setProperty("muted", True)
    label.setWordWrap(True)
    return label


class PreferencesDialog(PhotoDialog):
    show_guide = Signal()  # subito, senza aspettare «Salva»
    delete_faces = Signal()  # idem: cancella i dati dei volti dal catalogo
    clear_tags = Signal()    # idem: cancella scena, ambiente e persone dal catalogo
    clear_birthdays = Signal()  # idem: cancella i compleanni delle persone
    download_translator = Signal()  # idem: scarica il traduttore della ricerca

    def __init__(self, parent: QWidget | None, current: dict, page: str = "appearance") -> None:
        """current: {"appearance", "guide", "quality", "conversion", "ai",
        "cache", "editing", "faces"}."""
        super().__init__(parent, _("Preferences"), size="medium")
        self.check_wanted = False  # «Controlla database»: parte chiuse le preferenze
        self.root_layout.setSpacing(12)
        row = QHBoxLayout()
        row.setSpacing(16)
        self.body.addLayout(row, 1)

        self.navigator = QListWidget()
        self.navigator.setObjectName("settingsSidebar")
        self.navigator.setIconSize(QSize(24, 24))
        self.navigator.setFixedWidth(180)
        self.navigator.setSpacing(2)
        self.navigator.setFrameShape(QListWidget.Shape.NoFrame)
        self.stack = QStackedWidget()
        self.navigator.currentRowChanged.connect(self.stack.setCurrentIndex)
        row.addWidget(self.navigator)
        row.addWidget(self.stack, 1)

        self._build_appearance()
        self.guide_btn.setEnabled(not current.get("guide", True))
        self._build_quality()
        self._build_copy()
        self._build_editing()
        self._build_environment()
        self._build_people()
        self._build_privacy()
        self._build_storage()

        self.add_button(_("Defaults for this page"), self.restore_page, left=True)
        self.add_cancel()
        self.add_ok(_("Save"))

        self._show(current)
        self.navigator.setCurrentRow(list(PAGES).index(page))

    # ---------- pagine ----------
    def _page(self, key: str) -> QFormLayout:
        title, icon, colour, sentence = PAGES[key]
        item = QListWidgetItem(sidebar.tile_icon(icon, colour), title)
        item.setSizeHint(QSize(160, 36))
        self.navigator.addItem(item)

        body = QWidget()
        body.setObjectName("navSectionsBody")
        column = QVBoxLayout(body)
        column.setContentsMargins(0, 0, 10, 0)
        column.setSpacing(12)

        heading = self._card()
        top = QHBoxLayout(heading)
        top.setContentsMargins(14, 12, 14, 12)
        top.setSpacing(12)
        picture = QLabel()
        pixmap: QPixmap = sidebar.tile_icon(icon, colour).pixmap(44, 44)
        picture.setPixmap(pixmap)
        top.addWidget(picture)
        words = QVBoxLayout()
        words.setSpacing(2)
        caption = QLabel(title)
        caption.setProperty("role", "subtitle")
        words.addWidget(caption)
        words.addWidget(_muted(sentence))
        top.addLayout(words, 1)
        column.addWidget(heading)

        box = self._card()
        box.setObjectName("inspectorSectionBody")
        form = QFormLayout(box)
        form.setContentsMargins(14, 12, 14, 12)
        form.setSpacing(8)
        form.setFieldGrowthPolicy(QFormLayout.FieldGrowthPolicy.AllNonFixedFieldsGrow)
        form.setLabelAlignment(Qt.AlignmentFlag.AlignRight)
        column.addWidget(box)
        column.addStretch(1)

        scroll = QScrollArea()
        scroll.setObjectName("navSections")
        scroll.setFrameShape(QScrollArea.Shape.NoFrame)
        scroll.setWidgetResizable(True)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        scroll.setWidget(body)
        self.stack.addWidget(scroll)
        return form

    @staticmethod
    def _card() -> QWidget:
        card = QWidget()
        card.setProperty("card", True)
        card.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        return card

    def _build_appearance(self) -> None:
        form = self._page("appearance")
        self.style_box = _combo(themes.STYLES)
        self.theme_box = _combo(themes.THEMES)
        self.language_box = _combo(_languages())
        form.addRow(_("Language"), self.language_box)
        form.addRow(_muted(_("The language changes the next time PhotoLibre starts.")))
        form.addRow(_("Style"), self.style_box)
        form.addRow(_("Theme"), self.theme_box)
        # Le colonne che si vedono: il nome del file resta sempre.
        self.columns_list = QListWidget()
        self.columns_list.setMaximumHeight(180)
        for key, name in COLUMNS:
            if key in NEVER_HIDDEN or key == "rank":  # la ricerca ha il suo interruttore
                continue
            item = QListWidgetItem(name)
            item.setFlags(item.flags() | Qt.ItemFlag.ItemIsUserCheckable)
            item.setData(Qt.ItemDataRole.UserRole, key)
            self.columns_list.addItem(item)
        form.addRow(_("Columns"), self.columns_list)
        form.addRow(_muted(_("The file name is always shown.")))
        self.guide_btn = sidebar.button(
            _("Show the guide again"), self._ask_guide,
            _("The step-by-step instructions above the table"))
        form.addRow(_("Guide"), self.guide_btn)
        form.addRow(_muted(_("“Automatic” uses the style of this operating system.")))

    def _ask_guide(self) -> None:
        self.guide_btn.setEnabled(False)
        self.show_guide.emit()

    def _build_quality(self) -> None:
        form = self._page("quality")
        self.bad_spin = _spin(1, 99)
        self.fair_spin = _spin(2, 100)
        self.similar_spin = _spin(90, 99, " %", 1)
        form.addRow(_("Bad (red) below"), self.bad_spin)
        form.addRow(_("Fair (orange) below"), self.fair_spin)
        self.legend = QLabel()
        self.legend.setWordWrap(True)
        form.addRow(_("Colors"), self.legend)
        form.addRow(_("Similar shots from"), self.similar_spin)
        form.addRow(_muted(_("The red threshold also applies to the “Only quality below” "
                               "filter, to exclusion from the copy and to the “bad photos” "
                               "search.")))
        # La soglia arancione resta sempre sopra la rossa.
        self.bad_spin.valueChanged.connect(
            lambda v: self.fair_spin.setValue(max(self.fair_spin.value(), v + 1)))
        self.fair_spin.valueChanged.connect(
            lambda v: self.bad_spin.setValue(min(self.bad_spin.value(), v - 1)))
        self.bad_spin.valueChanged.connect(self._show_legend)
        self.fair_spin.valueChanged.connect(self._show_legend)

    def _show_legend(self) -> None:
        dark = self.palette().window().color().lightness() < 128
        bad, fair = self.bad_spin.value(), self.fair_spin.value()
        parts = (("bad", _("bad 0–{0}").format(bad - 1)), ("fair", _("fair {0}–{1}")
            .format(bad, fair - 1)),
                 ("good", _("good {0}–100").format(fair)))
        self.legend.setText("&nbsp;&nbsp; ".join(
            f'<span style="color:{sidebar.quality_colour(level, dark).name()}">●</span> {text}'
            for level, text in parts))

    def _build_copy(self) -> None:
        form = self._page("copy")
        self.jpeg_spin = _spin(50, 100, "", 1)
        self.frames_check = QCheckBox(_("Also extract the other images of multi-image files"))
        form.addRow(_("JPEG quality"), self.jpeg_spin)
        form.addRow(self.frames_check)
        form.addRow(_muted(
            _("Conversion keeps date, GPS and orientation. "
                "Multi-image files (such as burst HEIC) give name_2.jpg, name_3.jpg…")))

    def _build_editing(self) -> None:
        form = self._page("editing")
        self.result_box = _combo({"new": _("Create a new image"),
                                  "replace": _("Modify the current photo")})
        form.addRow(_("Result of the tools"), self.result_box)
        form.addRow(_muted(_(
            "Rotate and perspective, Straighten, Fix perspective, Auto enhance, Reduce noise, "
            "background and AI upscaling. “Create a new image” saves the result next to the "
            "photo and keeps both. “Modify the current photo” puts the result in place of the "
            "photo, with its rating, event and people; the original goes to the trash chosen "
            "in Undo → Removed files, and “Undo last edit” in Enhance brings it back. Extracting the "
            "images of multi-image files always creates new images.")))

    def _build_environment(self) -> None:
        form = self._page("environment")
        self.scene_box = _combo(tagging.SCENE_MODELS)
        self.env_conf = _spin(0, 95, " %")
        self.env_conf.setToolTip(_("Below this probability the environment is marked as uncertain"))
        form.addRow(_("Model"), self.scene_box)
        form.addRow(_("Minimum confidence"), self.env_conf)
        form.addRow(_muted(_("Descriptions for CLIP, one per line. The built-in ones are "
                             "shown in your language, but CLIP reads them in English, the "
                             "only language it understands well: write new ones in English.")))
        self.prompt_tabs = QTabWidget()
        self.prompt_edits: dict[str, QPlainTextEdit] = {}
        for group in tagging.PROMPT_GROUPS:
            edit = QPlainTextEdit()
            edit.setMinimumHeight(150)
            self.prompt_edits[group] = edit
            self.prompt_tabs.addTab(edit, labels.show("scene_group", group).capitalize())
        form.addRow(self.prompt_tabs)
        self.scene_box.currentIndexChanged.connect(self._toggle_prompts)

    def _build_people(self) -> None:
        form = self._page("people")
        self.person_box = _combo(tagging.PERSON_MODELS)
        self.person_conf = _spin(5, 95, " %")
        self.person_conf.setToolTip(_("Lower: finds more people, with more false positives"))
        self.size_box = _combo({n: f"{n} px" for n in tagging.PERSON_SIZES})
        self.size_box.setToolTip(_("Larger: finds small or distant people, but is slower"))
        form.addRow(_("Model"), self.person_box)
        form.addRow(_("Minimum detection confidence"), self.person_conf)
        form.addRow(_("Analysis resolution"), self.size_box)
        form.addRow(_muted(_("Models not present yet are downloaded on first use.")))
        # Le soglie dei volti: qui i valori salvati; nel pannello Persone si cambiano per
        # poco, fino alla chiusura.
        self.match_spin = _spin(30, 80, " %")
        self.match_spin.setToolTip(
            _("How alike a face must be to a named person.\nLower: more faces recognized "
              "in difficult photos, and more mistakes. Default 50 %."))
        self.detect_spin = _spin(40, 95, " %")
        self.detect_spin.setToolTip(
            _("How sure the detector must be that it is a face.\nLower: also small, blurred "
              "or side faces, and some false faces. Default 70 %. Applies when you search "
              "faces again."))
        form.addRow(_("Recognize faces from"), self.match_spin)
        self.min_face_spin = _spin(0, 20, " %", step=1)
        self.min_face_spin.setToolTip(
            _("The smallest face shown, as a share of the photo's shorter side.\nHigher: "
              "hides the small faces in the background, without deleting them. 0 shows "
              "every face the detector finds. Default 9 %."))
        form.addRow(_("Find faces from"), self.detect_spin)
        form.addRow(_("Minimum face size"), self.min_face_spin)
        form.addRow(_muted(_("In the People panel the thresholds can be changed for a while, "
                             "until PhotoLibre is closed.")))

    def _build_privacy(self) -> None:
        form = self._page("privacy")
        self.delete_faces_btn = sidebar.button(
            _("Delete face data…"), self.delete_faces.emit,
            _("Faces, names and crops saved in the catalog"), danger=True)
        form.addRow(_("Faces"), self.delete_faces_btn)
        form.addRow(_muted(_("Face recognition runs only on this computer. This removes the "
                             "faces, the names you gave and the face crops from the catalog; "
                             "the photos are not touched.")))
        self.clear_tags_btn = sidebar.button(
            _("Clear tags"), self.clear_tags.emit,
            _("Deletes Scene, Environment and People from the catalog"), danger=True)
        form.addRow(_("Tags"), self.clear_tags_btn)
        form.addRow(_muted(_("Removes the scene, environment and number of people found by "
                             "the AI; you can tag the photos again.")))
        self.clear_birthdays_btn = sidebar.button(
            _("Delete birthdays…"), self.clear_birthdays.emit,
            _("The birthdays of the people, typed or read from the contacts"), danger=True)
        form.addRow(_("Birthdays"), self.clear_birthdays_btn)
        form.addRow(_muted(_("Removes from the catalog every birthday, typed in the People "
                             "page or read from the contacts; people and photos stay.")))

    def _build_storage(self) -> None:
        form = self._page("storage")
        self.cache_box = _combo({size: (_("Off") if size == 0 else
                                        _("{0} MB").format(size) if size < 1024 else
                                        _("{0} GB").format(size // 1024))
                                 for size in CACHE_SIZES})
        form.addRow(_("Thumbnail cache"), self.cache_box)
        self.cache_warning = _muted("")  # la scelta non sta nello spazio libero
        self.cache_warning.setVisible(False)
        form.addRow("", self.cache_warning)
        self.cache_usage = _muted("")
        form.addRow(_("In use"), self.cache_usage)
        self.cache_free = _muted("")
        form.addRow(_("Free on disk"), self.cache_free)
        self.clear_cache_btn = sidebar.button(
            _("Empty cache"), self._clear_cache,
            _("Deletes the saved thumbnails; they are made again when needed"))
        form.addRow("", self.clear_cache_btn)
        self.clear_on_exit_check = QCheckBox(_("Empty the cache on exit"))
        self.clear_on_exit_check.setToolTip(
            _("Deletes the saved thumbnails every time PhotoLibre closes: no space used "
              "between sessions, but the first previews are slower"))
        form.addRow("", self.clear_on_exit_check)
        form.addRow(_muted(_(
            "Small copies of the photos, kept in the system cache folder of this computer: "
            "table preview and mosaic open at once, even while a scan reads the disk or the "
            "library is on an external drive. When the limit is reached the least used ones "
            "are deleted; the system may also empty it when space runs low. With a small "
            "disk choose 128 MB or less, or Off. The cache always leaves at least 2 GB "
            "(or 5% of the disk) free: sizes that do not fit are greyed out.")))
        self.cache_box.currentIndexChanged.connect(lambda _index: self._check_cache_room())
        self._show_usage()

        self.translator_state = _muted("")
        form.addRow(_("Search translator"), self.translator_state)
        buttons = QHBoxLayout()
        self.translator_get_btn = sidebar.button(
            _("Download"), self._get_translator,
            _("Translates searches in Italian in full, on this computer"))
        self.translator_remove_btn = sidebar.button(
            _("Delete the translator"), self._remove_translator, _("Frees the space; it can be downloaded again"))
        buttons.addWidget(self.translator_get_btn)
        buttons.addWidget(self.translator_remove_btn)
        buttons.addStretch(1)
        form.addRow("", buttons)
        form.addRow(_muted(_(
            "CLIP, the model that compares searches with photos, understands English best. "
            "With the translator (about {0} MB) a sentence typed in Italian is translated in "
            "full; without it only common words are.").format(translate.MEGABYTES)))
        self._show_translator()

        self.check_btn = sidebar.button(
            _("Check database"), self._check_database,
            _("Saves the preferences, closes this window and starts the check"))
        form.addRow(_("Database"), self.check_btn)
        form.addRow(_muted(_(
            "Compacts the database, then compares it with the library folder: moved photos "
            "are found again (ratings, people and events stay), photos added to the folder "
            "enter the database, and you decide about the ones that no longer exist.")))

    def _check_database(self) -> None:
        self.check_wanted = True
        self.accept()

    def _show_translator(self) -> None:
        ready = translate.available()
        self.translator_state.setText(
            _("Installed ({0:.0f} MB)").format(translate.size_bytes() / 1024 / 1024) if ready
            else _("Not installed"))
        self.translator_get_btn.setVisible(not ready)
        self.translator_remove_btn.setVisible(ready)

    def _get_translator(self) -> None:
        self.download_translator.emit()  # lo scarica la finestra principale, in secondo piano
        self.translator_get_btn.setEnabled(False)
        self.translator_state.setText(_("Downloading in the background…"))

    def _remove_translator(self) -> None:
        translate.remove()
        self._show_translator()

    def _show_usage(self) -> None:
        folder = thumbs.cache_folder()
        used = thumbs.disk.usage()
        self.cache_usage.setText(_("{0:.1f} MB in {1}").format(used / 1024 / 1024, folder))
        free, total = thumbs.free_space(folder)
        if total:
            self.cache_free.setText(_("{0:.1f} GB of {1:.0f} GB (kept free: {2:.1f} GB)").format(
                free / 1024 ** 3, total / 1024 ** 3, thumbs.reserve(total) / 1024 ** 3))
        else:
            self.cache_free.setText(_("Unknown"))
        # Le misure che non stanno nello spazio libero meno la riserva non si scelgono.
        self._cache_room = thumbs.room_mb(folder, used) if total else None
        items = self.cache_box.model()
        for index in range(self.cache_box.count()):
            size = self.cache_box.itemData(index)
            fits = self._cache_room is None or size <= self._cache_room
            items.item(index).setEnabled(fits)
        self._check_cache_room()

    def _check_cache_room(self) -> None:
        """Avviso se la misura scelta (magari salvata quando c'era più spazio) non sta."""
        size = self.cache_box.currentData() or 0
        room = getattr(self, "_cache_room", None)
        too_big = room is not None and size > room
        self.cache_warning.setVisible(too_big)
        if too_big:
            self.cache_warning.setText(_(
                "Not enough free space for {0} MB: the cache stops growing before the disk "
                "drops below the space kept free. Choose a smaller size.").format(size))

    def _clear_cache(self) -> None:
        thumbs.disk.clear()
        thumbs.memory.clear()
        self._show_usage()  # lo spazio liberato può riattivare misure più grandi

    def _toggle_prompts(self) -> None:
        self.prompt_tabs.setEnabled(self.scene_box.currentData() in tagging.CLIP_WEIGHTS)

    # ---------- valori ----------
    def _show(self, values: dict, only: str | None = None) -> None:
        if only in (None, "appearance"):
            _select(self.language_box, values["appearance"]["language"])
            _select(self.style_box, values["appearance"]["style"])
            _select(self.theme_box, values["appearance"]["theme"])
            hidden = set(values.get("hidden_columns", []))
            for i in range(self.columns_list.count()):
                item = self.columns_list.item(i)
                item.setCheckState(Qt.CheckState.Unchecked
                                   if item.data(Qt.ItemDataRole.UserRole) in hidden
                                   else Qt.CheckState.Checked)
        if only in (None, "quality"):
            quality = values["quality"]
            # Prima la soglia più alta, così il vincolo tra le due non le altera.
            self.fair_spin.setValue(100)
            self.bad_spin.setValue(quality["bad"])
            self.fair_spin.setValue(quality["fair"])
            self.similar_spin.setValue(quality["similar"])
            self._show_legend()
        if only in (None, "copy"):
            conversion = values["conversion"]
            self.jpeg_spin.setValue(conversion["jpeg_quality"])
            self.frames_check.setChecked(conversion["extract_frames"])
        ai = values["ai"]
        if only in (None, "environment"):
            _select(self.scene_box, ai["scene_model"])
            self.env_conf.setValue(round(ai["env_min_conf"] * 100))
            for group, edit in self.prompt_edits.items():
                edit.setPlainText("\n".join(
                    tagging.prompt_shown(line) for line in ai["clip_prompts"][group]))
            self._toggle_prompts()
        if only in (None, "people"):
            _select(self.person_box, ai["person_model"])
            _select(self.size_box, ai["person_imgsz"])
            self.person_conf.setValue(round(ai["person_conf"] * 100))
            faces = values.get("faces", prefs.DEFAULTS["faces"])
            self.match_spin.setValue(faces["match"])
            self.detect_spin.setValue(faces["detect"])
            self.min_face_spin.setValue(faces.get("min_size", prefs.DEFAULTS["faces"]["min_size"]))
        if only in (None, "editing"):
            _select(self.result_box,
                    values.get("editing", prefs.DEFAULTS["editing"]).get("result", "new"))
        if only in (None, "storage"):
            size = values.get("cache", prefs.DEFAULTS["cache"])["thumbs_mb"]
            # Un valore scritto a mano nel file: si mostra il tetto più vicino.
            _select(self.cache_box, min(CACHE_SIZES, key=lambda option: abs(option - size)))
            self.clear_on_exit_check.setChecked(
                bool(values.get("cache", prefs.DEFAULTS["cache"]).get("clear_on_exit")))

    def restore_page(self) -> None:
        defaults = {
            "appearance": prefs.DEFAULTS["appearance"],
            "hidden_columns": list(TECHNICAL_KEYS),
            "quality": prefs.DEFAULTS["quality"], "conversion": prefs.DEFAULTS["conversion"],
            "ai": tagging.default_settings(), "cache": prefs.DEFAULTS["cache"],
            "editing": prefs.DEFAULTS["editing"], "faces": prefs.DEFAULTS["faces"],
        }
        self._show(defaults, only=list(PAGES)[self.stack.currentIndex()])

    def values(self) -> dict:
        prompts = {}
        for group, edit in self.prompt_edits.items():
            # Le frasi predefinite si vedono tradotte, ma a CLIP vanno in inglese.
            lines = [tagging.prompt_for_clip(x.strip())
                     for x in edit.toPlainText().splitlines() if x.strip()]
            prompts[group] = lines or list(tagging.DEFAULT_PROMPTS[group])
        return {
            "appearance": {"language": self.language_box.currentData(),
                           "style": self.style_box.currentData(),
                           "theme": self.theme_box.currentData()},
            "hidden_columns": [
                self.columns_list.item(i).data(Qt.ItemDataRole.UserRole)
                for i in range(self.columns_list.count())
                if self.columns_list.item(i).checkState() == Qt.CheckState.Unchecked],
            "quality": {"bad": self.bad_spin.value(), "fair": self.fair_spin.value(),
                        "similar": self.similar_spin.value()},
            "conversion": {"jpeg_quality": self.jpeg_spin.value(),
                           "extract_frames": self.frames_check.isChecked()},
            "cache": {"thumbs_mb": self.cache_box.currentData(),
                      "clear_on_exit": self.clear_on_exit_check.isChecked()},
            "editing": {"result": self.result_box.currentData()},
            "faces": {"match": self.match_spin.value(), "detect": self.detect_spin.value(),
                      "min_size": self.min_face_spin.value()},
            "ai": {
                "scene_model": self.scene_box.currentData(),
                "person_model": self.person_box.currentData(),
                "person_imgsz": self.size_box.currentData(),
                "person_conf": self.person_conf.value() / 100,
                "env_min_conf": self.env_conf.value() / 100,
                "clip_prompts": prompts,
            },
        }
