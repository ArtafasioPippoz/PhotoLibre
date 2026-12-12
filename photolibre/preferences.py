"""Finestra Preferenze, con il navigatore a sinistra.

Ripresa da quella di ChartLibre (app/dialogs/settings_dialog.py): a ogni voce del
navigatore corrisponde una pagina con un'intestazione e un riquadro di campi.
La finestra non salva nulla: restituisce le scelte con values().
"""
from __future__ import annotations

from PySide6.QtCore import QSize, Qt, Signal
from PySide6.QtGui import QPixmap
from PySide6.QtWidgets import (
    QCheckBox, QComboBox, QDialog, QDialogButtonBox, QFormLayout, QHBoxLayout, QLabel,
    QListWidget, QListWidgetItem, QPlainTextEdit, QScrollArea, QSpinBox, QStackedWidget,
    QTabWidget, QVBoxLayout, QWidget,
)

from photolibre import i18n, labels, prefs, sidebar, tagging, themes, thumbs
from photolibre.i18n import _

# chiave -> (titolo, icona, colore del riquadro, frase)
PAGES = {
    "appearance": (_("Appearance"), "appearance", "#3b82f6", _("Application style and theme.")),
    "quality": (_("Quality"), "quality", "#e8860c", _("Score colors and duplicate photos.")),
    "copy": (_("Export"), "copy", "#22a06b", _("How converted photos are written.")),
    "environment": (_("Environment"), "images", "#8b5cf6",
                    _("The model that recognizes indoor, sea and mountain.")),
    "people": (_("People"), "people", "#c2410c", _("The model that counts people.")),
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


class PreferencesDialog(QDialog):
    show_guide = Signal()  # subito, senza aspettare «Salva»
    delete_faces = Signal()  # idem: cancella i dati dei volti dal catalogo
    clear_tags = Signal()    # idem: cancella scena, ambiente e persone dal catalogo

    def __init__(self, parent: QWidget | None, current: dict, page: str = "appearance") -> None:
        """current: {"appearance", "technical", "guide", "quality", "conversion", "ai"}."""
        super().__init__(parent)
        self.setWindowTitle(_("Preferences"))
        self.resize(760, 560)

        outer = QVBoxLayout(self)
        outer.setContentsMargins(16, 16, 16, 16)
        outer.setSpacing(12)
        row = QHBoxLayout()
        row.setSpacing(16)
        outer.addLayout(row, 1)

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
        self._build_environment()
        self._build_people()
        self._build_privacy()
        self._build_storage()

        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Save
            | QDialogButtonBox.StandardButton.Cancel
            | QDialogButtonBox.StandardButton.RestoreDefaults)
        for kind, text in ((QDialogButtonBox.StandardButton.Save, _("Save")),
                           (QDialogButtonBox.StandardButton.Cancel, _("Cancel")),
                           (QDialogButtonBox.StandardButton.RestoreDefaults,
                            _("Defaults for this page"))):
            buttons.button(kind).setText(text)
        buttons.button(QDialogButtonBox.StandardButton.Save).setProperty("primary", True)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        buttons.button(QDialogButtonBox.StandardButton.RestoreDefaults).clicked.connect(
            self.restore_page)
        outer.addWidget(buttons)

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
        self.technical_check = QCheckBox(_("Show the technical columns"))
        self.technical_check.setToolTip(_("Coordinates, make, model and size"))
        self.language_box = _combo(_languages())
        form.addRow(_("Language"), self.language_box)
        form.addRow(_muted(_("The language changes the next time PhotoLibre starts.")))
        form.addRow(_("Style"), self.style_box)
        form.addRow(_("Theme"), self.theme_box)
        form.addRow(_("Table"), self.technical_check)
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

    def _build_environment(self) -> None:
        form = self._page("environment")
        self.scene_box = _combo(tagging.SCENE_MODELS)
        self.env_conf = _spin(0, 95, " %")
        self.env_conf.setToolTip(_("Below this probability the environment is marked as uncertain"))
        form.addRow(_("Model"), self.scene_box)
        form.addRow(_("Minimum confidence"), self.env_conf)
        form.addRow(_muted(_("Descriptions for CLIP, in English, one per line:")))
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

    def _build_storage(self) -> None:
        form = self._page("storage")
        self.cache_box = _combo({size: (_("Off") if size == 0 else
                                        _("{0} MB").format(size) if size < 1024 else
                                        _("{0} GB").format(size // 1024))
                                 for size in CACHE_SIZES})
        form.addRow(_("Thumbnail cache"), self.cache_box)
        self.cache_usage = _muted("")
        form.addRow(_("In use"), self.cache_usage)
        self.clear_cache_btn = sidebar.button(
            _("Empty cache"), self._clear_cache,
            _("Deletes the saved thumbnails; they are made again when needed"))
        form.addRow("", self.clear_cache_btn)
        form.addRow(_muted(_(
            "Small copies of the photos, kept in the system cache folder of this computer: "
            "table preview and mosaic open at once, even while a scan reads the disk or the "
            "library is on an external drive. When the limit is reached the least used ones "
            "are deleted; the system may also empty it when space runs low. With a small "
            "disk choose 128 MB or less, or Off.")))
        self._show_usage()

    def _show_usage(self) -> None:
        used = thumbs.disk.usage()
        self.cache_usage.setText(_("{0:.1f} MB in {1}").format(used / 1024 / 1024,
                                                               thumbs.cache_folder()))

    def _clear_cache(self) -> None:
        thumbs.disk.clear()
        thumbs.memory.clear()
        self._show_usage()

    def _toggle_prompts(self) -> None:
        self.prompt_tabs.setEnabled(self.scene_box.currentData() in tagging.CLIP_WEIGHTS)

    # ---------- valori ----------
    def _show(self, values: dict, only: str | None = None) -> None:
        if only in (None, "appearance"):
            _select(self.language_box, values["appearance"]["language"])
            _select(self.style_box, values["appearance"]["style"])
            _select(self.theme_box, values["appearance"]["theme"])
            self.technical_check.setChecked(values["technical"])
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
                edit.setPlainText("\n".join(ai["clip_prompts"][group]))
            self._toggle_prompts()
        if only in (None, "people"):
            _select(self.person_box, ai["person_model"])
            _select(self.size_box, ai["person_imgsz"])
            self.person_conf.setValue(round(ai["person_conf"] * 100))
        if only in (None, "storage"):
            size = values.get("cache", prefs.DEFAULTS["cache"])["thumbs_mb"]
            # Un valore scritto a mano nel file: si mostra il tetto più vicino.
            _select(self.cache_box, min(CACHE_SIZES, key=lambda option: abs(option - size)))

    def restore_page(self) -> None:
        defaults = {
            "appearance": prefs.DEFAULTS["appearance"], "technical": False,
            "quality": prefs.DEFAULTS["quality"], "conversion": prefs.DEFAULTS["conversion"],
            "ai": tagging.default_settings(), "cache": prefs.DEFAULTS["cache"],
        }
        self._show(defaults, only=list(PAGES)[self.stack.currentIndex()])

    def values(self) -> dict:
        prompts = {}
        for group, edit in self.prompt_edits.items():
            lines = [x.strip() for x in edit.toPlainText().splitlines() if x.strip()]
            prompts[group] = lines or list(tagging.DEFAULT_PROMPTS[group])
        return {
            "appearance": {"language": self.language_box.currentData(),
                           "style": self.style_box.currentData(),
                           "theme": self.theme_box.currentData()},
            "technical": self.technical_check.isChecked(),
            "quality": {"bad": self.bad_spin.value(), "fair": self.fair_spin.value(),
                        "similar": self.similar_spin.value()},
            "conversion": {"jpeg_quality": self.jpeg_spin.value(),
                           "extract_frames": self.frames_check.isChecked()},
            "cache": {"thumbs_mb": self.cache_box.currentData()},
            "ai": {
                "scene_model": self.scene_box.currentData(),
                "person_model": self.person_box.currentData(),
                "person_imgsz": self.size_box.currentData(),
                "person_conf": self.person_conf.value() / 100,
                "env_min_conf": self.env_conf.value() / 100,
                "clip_prompts": prompts,
            },
        }
