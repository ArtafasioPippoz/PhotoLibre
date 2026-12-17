"""Interfaccia PySide6 di PhotoLibre (stile macOS da ChartLibre): la finestra principale.

Le pagine stanno in photolibre/pages, la coda dei lavori in jobs.py, la tabella e ciò
che le pagine condividono in window_shared.py."""
from __future__ import annotations

import signal
import sys

from PySide6.QtCore import QSize, Qt, QTimer
from PySide6.QtGui import QAction, QKeySequence, QShortcut
from PySide6.QtWidgets import (
    QApplication, QDialog, QHBoxLayout, QHeaderView, QLabel, QMainWindow, QProgressBar,
    QProgressDialog, QPushButton, QSizePolicy, QStackedWidget, QTableView, QToolButton, QVBoxLayout,
    QWidget,
)

from photolibre import (
    about, core, dialogs, gallery, i18n, prefs, sidebar, tagging, themes, thumbs, toolbar,
)
from photolibre.cards import StepBar
from photolibre.duplicates_view import DuplicatesView
from photolibre.i18n import _
from photolibre.jobs import MODELS_IDLE_MS, FileCheck, Job, JobQueue
from photolibre.pages.analysis import AnalyzePage
from photolibre.pages.cleanup import CleanupPage
from photolibre.pages.duplicates import DuplicatesPage
from photolibre.pages.enhance import EnhancePage
from photolibre.pages.events import EventsPage
from photolibre.pages.filters import FiltersPage
from photolibre.pages.importing import ImportPage
from photolibre.pages.library import LibraryPage
from photolibre.pages.people import PeoplePage
from photolibre.pages.views import PhotoViews
from photolibre.people_panel import PeoplePanel
from photolibre.preferences import PreferencesDialog
from photolibre.viewer import PhotoViewer
from photolibre.window_shared import (
    COLUMNS, DATE_COL, GUIDE_PICTURE, KEYS, NEVER_HIDDEN, PREVIEW_HEIGHT, PREVIEW_SIDE,
    RANK_COL, SEARCH_SHOWN, SORT_KEYS, STEPS, TECHNICAL_KEYS, PhotoModel, PhotoTable,
    PreviewLabel, styled_label,
)


class MainWindow(LibraryPage, ImportPage, AnalyzePage, DuplicatesPage, PeoplePage, EventsPage,
                 EnhancePage, CleanupPage, FiltersPage, PhotoViews, JobQueue, QMainWindow):
    """La finestra di PhotoLibre. Qui la costruzione, la guida, le preferenze e la
    chiusura; il resto sta nelle pagine (photolibre/pages), una classe per pagina della
    barra laterale, tutte sopra pages.base.WindowPart, e nella coda dei lavori
    (jobs.JobQueue). Le pagine non sono widget: self è sempre questa finestra."""

    def __init__(self) -> None:
        super().__init__()
        self.setWindowTitle("PhotoLibre")
        # Compatta, da portatile; mai più grande dello schermo.
        screen = QApplication.primaryScreen().availableGeometry()
        self.resize(min(1120, screen.width() - 40), min(720, screen.height() - 40))
        self.setMinimumSize(860, 520)
        # Il Mac può passare da chiaro a scuro da solo (aspetto automatico): con il tema
        # «come il sistema» i colori lo seguono. Il segnale arriva più volte di fila,
        # si applica una sola volta, a cambio finito.
        self._scheme_timer = QTimer(self, singleShot=True, interval=150)
        self._scheme_timer.timeout.connect(self._system_scheme_changed)
        QApplication.styleHints().colorSchemeChanged.connect(self._scheme_timer.start)
        self.catalog: core.Catalog | None = None
        self.search_rank: dict[int, int] | None = None  # id -> posizione, se c'è una ricerca
        self.search_limited = False  # per descrizione si mostrano solo le prime
        self.search_shown = SEARCH_SHOWN  # quante, per ora
        self.viewer: PhotoViewer | None = None
        self.people_panel: PeoplePanel | None = None
        # Una persona scartata scelta nel pannello Persone: (id, nome, id delle sue foto).
        # Non sta nel filtro per persona, che mostra solo quelle non scartate.
        self._discarded_person: tuple[int, str, set[int]] | None = None
        # I riquadri dei volti della persona scelta, per il mosaico: (persona, riquadri).
        self._boxes_cache: tuple[int | None, dict] = (None, {})
        self._operation: QProgressDialog | None = None  # il lavoro in corso (con finestra)
        self._extra_duplicates: set[int] = set()  # doppioni oltre a quello da tenere
        self._whatsapp: set[int] = set()  # foto salvate da WhatsApp
        self._job: Job | None = None  # l'analisi AI in corso, in secondo piano
        self._close_requested = False
        self._queue: list[tuple[str, object]] = []  # (nome, funzione che avvia il lavoro)
        self._queued = False  # True mentre parte un lavoro dalla coda: niente domande
        self._who: dict[int, list] = {}  # id foto -> persone riconosciute
        self._meta: dict[int, tuple] = {}  # id -> (anno, mese, giorno, luogo, paese)
        self._rows: dict = {}  # id -> riga del catalogo, come mostrata in tabella
        self._last_id = 0  # la riga più recente del catalogo già in tabella
        self._file_checks = 0  # giri del controllo dei file: vale solo l'ultimo
        self._checks: list[FileCheck] = []
        # Anteprime lette in secondo piano: la finestra non aspetta il disco.
        thumbs.configure(prefs.get("cache").get("thumbs_mb", thumbs.DEFAULT_MB))
        self.preview_loader = thumbs.Loader(threads=2, parent=self)
        self.preview_loader.ready.connect(self._preview_arrived)
        self._preview_request: tuple | None = None
        self._single_request: tuple | None = None
        # I volti della persona scelta da segnare nell'anteprima e nella foto singola.
        self._preview_faces: list[tuple] = []
        self._single_faces: list[tuple] = []
        self._preview_timer = QTimer(self)  # un solo aggiornamento per più segnali di fila
        self._preview_timer.setSingleShot(True)
        self._preview_timer.timeout.connect(self._show_preview_now)
        self._count_timer = QTimer(self)  # i conteggi dopo i voti: uno solo per più voti
        self._count_timer.setSingleShot(True)
        self._count_timer.setInterval(300)
        self._count_timer.timeout.connect(self._show_removal_count)
        # Fermi da un po': i modelli AI escono dalla memoria.
        self._models_timer = QTimer(self, singleShot=True, interval=MODELS_IDLE_MS)
        self._models_timer.timeout.connect(self._release_models)
        self._live_timer = QTimer(self)  # durante un'importazione: le foto nuove in tabella
        self._live_timer.setInterval(4000)
        self._live_timer.timeout.connect(self._append_new_rows)
        self.quality = prefs.get("quality")
        self.face_prefs = prefs.get("faces")
        core.set_face_min_percent(self.face_prefs["min_size"])  # i volti più piccoli non si vedono
        # Soglia dei volti cambiata: colonna Volti e persone si rifanno una volta sola,
        # quando si smette di cliccare le frecce.
        self._face_min_timer = QTimer(self, singleShot=True, interval=600)
        self._face_min_timer.timeout.connect(self._apply_face_min)
        self.conversion = prefs.get("conversion")
        self.removal = prefs.get("removal")
        # L'ultimo lavoro di Migliora, per «Undo last edit»: titolo, lotto degli originali
        # tolti («Modify the current photo») e immagini nuove («Create a new image»).
        self._last_edit: dict | None = None
        self.repository_path = ""

        self._build_ui()

        # Ripristina prima di collegare i segnali, altrimenti ogni valore si risalva.
        self._restore_ui()
        for changed in (self.src_edit.editingFinished, self.template_edit.editingFinished,
                       self.layout_box.currentIndexChanged,
                       self.undated_box.currentIndexChanged):
            changed.connect(lambda *_unused: self._save_ui())
        # Il metodo senza argomenti, non una lambda *args: PySide convertirebbe ogni volta
        # la selezione in Python, e con migliaia di righe selezionate costava 1/4 di secondo.
        self.table.selectionModel().selectionChanged.connect(self.show_preview)
        self.table.selectionModel().currentChanged.connect(self.show_preview)
        self.table.doubleClicked.connect(lambda index: self.open_viewer(index.row()))
        for rating, (*_unused, key) in sidebar.RATINGS.items():
            for view in (self.table, self.mosaic, self.single):
                QShortcut(QKeySequence(key), view,
                          lambda r=rating: self.toggle_rating(r),
                          context=Qt.ShortcutContext.WidgetShortcut)
        # Cmd+Z (Ctrl+Z su Windows e Linux) annulla l'ultimo strumento di Migliora, solo
        # con le foto in primo piano: nei campi di testo resta l'annulla del testo.
        for view in (self.table, self.mosaic, self.single):
            QShortcut(QKeySequence(QKeySequence.StandardKey.Undo), view, self.undo_last_edit,
                      context=Qt.ShortcutContext.WidgetShortcut)
        self.table.horizontalHeader().sortIndicatorChanged.connect(lambda *_unused: self.apply_filter())
        self.table.horizontalHeader().sortIndicatorChanged.connect(self.sort_box.follow)
        header = self.table.horizontalHeader()
        self.sort_box.follow(header.sortIndicatorSection(), header.sortIndicatorOrder())
        for view in (self.table, self.mosaic, self.single):
            QShortcut(QKeySequence("Ctrl+I"), view, self.show_info,
                      context=Qt.ShortcutContext.WidgetShortcut)

        options_menu = self.menuBar().addMenu(_("Options"))
        preferences_action = options_menu.addAction(_("Preferences…"), self.open_preferences)
        preferences_action.setShortcut(QKeySequence(QKeySequence.StandardKey.Preferences))
        options_menu.addAction(_("Model and settings…"), self.open_model_dialog)
        self.technical_action = options_menu.addAction(_("Show technical columns"))
        self.technical_action.setToolTip(_("Coordinates, make, model and size"))
        self.technical_action.setCheckable(True)
        self.technical_action.setChecked(self._technical_saved)
        self._show_technical(self._technical_saved)
        self.technical_action.toggled.connect(self._technical_toggled)
        # Aiuto: il manuale nel browser e le informazioni. Sul Mac «Informazioni su
        # PhotoLibre» va da sé nel menu dell'applicazione (AboutRole).
        help_menu = self.menuBar().addMenu(_("Help"))
        manual_action = help_menu.addAction(_("PhotoLibre manual"), self.open_manual)
        manual_action.setShortcut(QKeySequence(QKeySequence.StandardKey.HelpContents))
        about_action = help_menu.addAction(_("About PhotoLibre"), self.show_about)
        about_action.setMenuRole(QAction.MenuRole.AboutRole)
        # La stessa voce anche con il clic destro sulle intestazioni e sulla tabella,
        # dove sta insieme a «Apri con».
        header = self.table.horizontalHeader()
        header.setContextMenuPolicy(Qt.ContextMenuPolicy.ActionsContextMenu)
        header.addAction(self.technical_action)
        self.table.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.table.customContextMenuRequested.connect(self._table_menu)
        self.preview.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.preview.customContextMenuRequested.connect(self._preview_menu)

        saved = prefs.get("window").get("view", "table")
        if saved in self.view_buttons:
            self.set_view(saved)
        self.open_repository(self.repository_path)
        self.sidebar.select("copy" if self.catalog else "folder")

    def open_manual(self) -> None:
        if not about.open_manual():
            self.status.setText(_("The manual is missing: it should be in the docs folder."))

    def show_about(self) -> None:
        about.AboutDialog(self).exec()

    def _build_ui(self) -> None:
        """Barra e pannello (anteprima, opzioni) a sinistra, come in ChartLibre;
        guida, ricerca e tabella a destra."""
        root = QWidget()
        self.setCentralWidget(root)
        outer = QHBoxLayout(root)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)
        # Le soglie dei filtri servono ad Analizza e i filtri veloci della barra sotto le
        # foto comandano le sue caselle: la pagina Filtri nasce per prima.
        filters = self._filter_panel()
        main = self._build_main()

        self.sidebar = sidebar.SideBar(self._build_preview())
        self.sidebar.selected.connect(self._show_step)
        self.sidebar.selected.connect(self._page_changed)
        self.sidebar.add_home(_("Home"), _("Only the photos: hides the side panel; choose a "
                                           "page to see it again"))
        # I campi dell'importazione nascono per primi; i filtri (bad_spin) prima di Analizza.
        pages = (
            ("folder", _("Library"), STEPS[0][1], self._repository_panel),
            ("copy", _("Import"), STEPS[1][1], self._import_panel),
            ("ai", _("Analyze"), STEPS[2][1], self._analyze_panel),
            ("twins", _("Duplicates"), STEPS[3][1], self._duplicates_panel),
            ("people", _("People"), STEPS[4][1], self._people_panel),
            ("calendar", _("Events"), STEPS[5][1], self._events_panel),
            ("filter", _("Filters"), STEPS[6][1], self._filter_panel),
            ("wand", _("Enhance"), STEPS[7][1], self._enhance_panel),
            ("undo", _("Undo"), STEPS[8][1], self._undo_panel),
        )
        for key, title, tooltip, panel in pages:
            self.sidebar.add_page(key, title, tooltip,
                                  filters if key == "filter" else panel())
        self.sidebar.add_action("settings", _("Preferences"), _("Application preferences"),
                                self.open_preferences)
        outer.addWidget(self.sidebar)
        outer.addWidget(main, 1)

    def _build_main(self) -> QWidget:
        main = QWidget()
        column = QVBoxLayout(main)
        column.setContentsMargins(8, 12, 12, 8)
        column.setSpacing(8)

        self._step = 0
        self.guide = QWidget()
        self.guide.setObjectName("inspectorSectionBody")
        self.guide.setProperty("card", True)
        self.guide.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        # Come il riquadro dell'analisi guidata di ChartLibre: la figura della pagina a
        # sinistra, titolo, testo e la barretta dei passi; Indietro e Avanti a destra.
        guide = QHBoxLayout(self.guide)
        guide.setContentsMargins(12, 10, 8, 10)
        guide.setSpacing(12)
        self.guide_picture = QLabel()
        self.guide_picture.setFixedSize(GUIDE_PICTURE, GUIDE_PICTURE)
        self.guide_steps = StepBar(len(STEPS))
        self.guide_title = styled_label("", sectionTitle=True)
        self.guide_text = styled_label("")
        self.guide_text.setWordWrap(True)
        self.guide_back = sidebar.glyph(
            sidebar.button(_("Back"), lambda: self._move_step(-1)), "chevron_left")
        self.guide_next = sidebar.glyph(
            sidebar.button(_("Next"), lambda: self._move_step(1), primary=True),
            "chevron_right", trailing=True)
        row = QHBoxLayout()
        row.setSpacing(6)
        for button in (self.guide_back, self.guide_next):
            button.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
            row.addWidget(button)
        buttons = QVBoxLayout()  # in basso, accanto alla barretta dei passi
        buttons.addStretch(1)
        buttons.addLayout(row)
        close = QToolButton()
        close.setAutoRaise(True)
        sidebar.glyph(close, "close", size=12)
        close.setToolTip(_("Hide the guide (you can show it again from Preferences)"))
        close.setAccessibleName(_("Hide the guide"))
        close.clicked.connect(lambda: self._set_guide(False))
        self.guide_close = close
        words = QVBoxLayout()
        words.setSpacing(4)
        words.addWidget(self.guide_title)
        words.addWidget(self.guide_text)
        words.addSpacing(2)
        words.addWidget(self.guide_steps)
        words.addStretch(1)
        for label in (self.guide_title, self.guide_text):
            label.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
        guide.addWidget(self.guide_picture, 0, Qt.AlignmentFlag.AlignTop)
        guide.addLayout(words, 1)
        guide.addLayout(buttons)
        guide.addWidget(close, 0, Qt.AlignmentFlag.AlignTop)
        column.addWidget(self.guide)
        self.cloud_label = styled_label("")
        self.cloud_label.setWordWrap(True)
        self.cloud_label.setVisible(False)
        column.addWidget(self.cloud_label)

        # Una riga sola: la ricerca (si cerca con Invio) e, a destra, come vedere le foto.
        search_bar = QHBoxLayout()
        self.search_edit = sidebar.SearchField(
            _("Search: birthday cake 2010, sea summer…"), _("Show all: clears search and filters"))
        self.search_edit.setToolTip(
            _("Subject, year, month or season, place, people.\nE.g. children in the snow  ·  "
                "sea summer at Rimini  ·  blurry photos 2008"))
        self.search_edit.returnPressed.connect(self.run_search)
        self.search_edit.cleared.connect(self.reset_filters)
        search_bar.addWidget(self.search_edit, 1)

        # Tabella, Mosaico, Foto singola: un controllo a segmenti, uno solo acceso.
        self.view_buttons: dict[str, QPushButton] = {}
        self.view_switch = sidebar.Segmented()
        for mode, text in (("table", _("Table")), ("mosaic", _("Mosaic")),
                           ("single", _("Single photo"))):
            button = QPushButton(text)
            button.clicked.connect(lambda _checked=False, m=mode: self.set_view(m))
            self.view_buttons[mode] = self.view_switch.add(button)
        search_bar.addWidget(self.view_switch)
        self.view_mode = "table"
        self.view_buttons["table"].setChecked(True)
        self._syncing = False
        column.addLayout(search_bar)

        # I filtri si accendono in pagine diverse: qui si vede sempre quali sono attivi.
        self.filter_label = styled_label("", muted="true")
        self.filter_label.setVisible(False)
        self.more_button = QPushButton(_("Show more"))
        self.more_button.setVisible(False)
        self.more_button.clicked.connect(self._show_more)
        filter_row = QHBoxLayout()
        filter_row.addWidget(self.filter_label, 1)
        filter_row.addWidget(self.more_button, 0, Qt.AlignmentFlag.AlignRight)
        column.addLayout(filter_row)

        self.photos = PhotoModel(self)
        self.table = PhotoTable(self.photos)
        self.table.setObjectName("dataTable")
        # Una riga abbastanza alta per la miniatura (PREVIEW_SIDE pixel = la metà in punti).
        self.table.verticalHeader().setDefaultSectionSize(PREVIEW_SIDE // 2 + 8)
        self.photos.thumb_request = lambda r: self._row_request(r, PREVIEW_SIDE, PREVIEW_SIDE)
        self.table.setAlternatingRowColors(True)
        self.table.setSelectionBehavior(QTableView.SelectionBehavior.SelectRows)
        self.table.setEditTriggers(QTableView.EditTrigger.NoEditTriggers)
        self.table.verticalHeader().setVisible(False)
        self.table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Interactive)
        self.table.horizontalHeader().setStretchLastSection(True)
        # Un clic sull'intestazione ordina, un secondo clic inverte.
        self.table.horizontalHeader().setSortIndicator(DATE_COL, Qt.SortOrder.AscendingOrder)
        self.table.setSortingEnabled(True)
        self.table.setColumnHidden(RANK_COL, True)
        # Nella pagina Doppioni la tabella lascia il posto ai gruppi di miniature.
        self.dup_view = DuplicatesView()
        self.dup_view.keeper_changed.connect(self._keeper_changed)
        self.dup_view.opened.connect(self._preview_id)
        self.content = QStackedWidget()
        self.content.addWidget(self.table)
        self.content.addWidget(self.dup_view)
        self.mosaic = gallery.Mosaic()
        self.mosaic.itemSelectionChanged.connect(self._mosaic_selected)
        self.mosaic.itemDoubleClicked.connect(lambda _item: self.set_view("single"))
        self.mosaic.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.mosaic.customContextMenuRequested.connect(self._mosaic_menu)
        self.content.addWidget(self.mosaic)
        self.single = gallery.SinglePhoto()
        self.single.step.connect(self._step_photo)
        self.single.opened.connect(self._edit_current)
        self.single.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.single.customContextMenuRequested.connect(
            lambda pos: self.row_menu().exec(self.single.mapToGlobal(pos)))
        self.content.addWidget(self.single)
        column.addWidget(self.content, 1)

        # La barra sotto le foto, come quella dei grafici di ChartLibre: ordine, voto
        # delle foto selezionate, rimozione e informazioni.
        self.sort_bar = toolbar.PillBar()
        self.sort_box = toolbar.SortBox(
            [(KEYS.index(key), name) for key, name in COLUMNS if key in SORT_KEYS],
            self.sort_bar)
        self.sort_box.changed.connect(
            lambda column, order: self.table.horizontalHeader().setSortIndicator(column, order))
        self.sort_bar.add(self.sort_box)
        self.build_quick_filters(self.sort_bar)  # WhatsApp, voto, dimensione, qualità, tutte
        self.photo_bar = toolbar.PillBar()
        self.rating_bar = sidebar.RatingBar()
        self.rating_bar.chosen.connect(self.rate_selected)
        self.photo_bar.add(self.rating_bar)

        def squeeze_rating(compact: bool) -> None:
            # Stretta: solo le icone (il nome resta nel suggerimento).
            style = (Qt.ToolButtonStyle.ToolButtonIconOnly if compact
                     else Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
            for btn in self.rating_bar.buttons.values():
                btn.setToolButtonStyle(style)
            self.rating_bar.setFixedWidth(120 if compact else 300)
        self.photo_bar.separator()
        self.remove_selected_btn = self.photo_bar.button(
            "remove_selected", _("Remove selected…"), self.remove_selected)
        self.photo_bar.button("sweep_discarded", _("Remove discarded photos…"),
                              self.remove_discarded)
        self.photo_bar.separator()
        info_keys = QKeySequence("Ctrl+I")
        self.info_btn = self.photo_bar.button(
            "info", _("Information: EXIF and catalog fields ({0})").format(
                info_keys.toString(QKeySequence.SequenceFormat.NativeText)), self.show_info)
        self.bar_row = toolbar.BarRow([self.sort_bar, self.photo_bar])
        self.bar_row.on_compact(squeeze_rating)
        self.bar_row.on_compact(self.sort_box.compact)
        column.addWidget(self.bar_row)

        self.status = styled_label("", muted="true")
        # Un messaggio lungo va a capo invece di allargare la finestra.
        self.status.setWordWrap(True)
        self.status.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Minimum)
        column.addWidget(self.status)

        # Avanzamento del lavoro in secondo piano: la finestra resta usabile.
        self.job_box = QWidget()
        job_row = QHBoxLayout(self.job_box)
        job_row.setContentsMargins(0, 0, 0, 0)
        self.job_label = styled_label("", muted="true")
        # Un nome lungo non allarga la finestra.
        self.job_label.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self.job_bar = QProgressBar()
        self.job_bar.setFixedWidth(180)
        self.job_stop = sidebar.button(_("Stop"), self._stop_job,
                                       _("Stops after the current photo: what is done is saved"))
        job_row.addWidget(self.job_label, 1)
        job_row.addWidget(self.job_bar)
        job_row.addWidget(self.job_stop)
        self.job_box.setVisible(False)
        column.addWidget(self.job_box)
        self.queue_box = QWidget()
        queue_row = QHBoxLayout(self.queue_box)
        queue_row.setContentsMargins(0, 0, 0, 0)
        self.queue_label = styled_label("", muted="true")
        self.queue_label.setWordWrap(True)
        queue_row.addWidget(self.queue_label, 1)
        queue_row.addWidget(sidebar.button(
            _("Empty queue"), self._empty_queue, _("The job in progress goes on"), quiet=True))
        self.queue_box.setVisible(False)
        column.addWidget(self.queue_box)
        return main

    def _build_preview(self) -> QWidget:
        box = QWidget()
        column = QVBoxLayout(box)
        column.setContentsMargins(0, 0, 0, 0)
        column.setSpacing(4)
        self.preview = PreviewLabel(_("Select a photo\nto preview it"))
        self.preview.double_clicked.connect(self._edit_current)
        self.preview.setObjectName("previewLabel")
        self.preview.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.preview.setFixedHeight(PREVIEW_HEIGHT)
        self.preview.setProperty("card", True)
        self.preview.setProperty("muted", True)
        self.preview_caption = styled_label("", muted="true")
        self.preview_caption.setWordWrap(True)
        self.preview_caption.setVisible(False)
        self.preview.setToolTip(_("Double-click to open the editor"))
        column.addWidget(self.preview)
        column.addWidget(self.preview_caption)
        # In Mosaico e Foto singola la foto si vede già grande: lì l'anteprima non serve.
        self.preview_box = box
        return box

    def _restore_ui(self) -> None:
        saved = prefs.get("window")
        self.repository_path = saved.get("repository", "")
        self.src_edit.setText(saved.get("src", ""))
        self.template_edit.setText(saved.get("template") or core.DEFAULT_TEMPLATE)
        self.guide.setVisible(saved.get("guide") is not False)
        self._technical_saved = saved.get("technical") is True
        self._hidden_columns = list(saved.get("hidden_columns") or [])
        for box, key in ((self.layout_box, "layout"), (self.undated_box, "undated")):
            index = box.findData(saved.get(key))
            if index >= 0:
                box.setCurrentIndex(index)

    def _save_ui(self) -> None:
        data = {
            "repository": self.repository_path,
            "src": self.src_edit.text().strip(),
            "template": self.template_edit.text().strip(),
            "layout": self.layout_box.currentData(),
            "undated": self.undated_box.currentData(),
            "technical": self.technical_action.isChecked(),
            "hidden_columns": self._hidden_columns,
        }
        prefs.update("window", data)

    def _show_technical(self, show: bool) -> None:
        """Le colonne da mostrare: le tecniche con l'interruttore, le altre come scelto
        nelle Preferenze (il nome del file resta sempre)."""
        header = self.table.horizontalHeader()
        hidden = set(self._hidden_columns)
        for key in TECHNICAL_KEYS:
            column = KEYS.index(key)
            self.table.setColumnHidden(column, not show or key in hidden)
            if show and key not in hidden:
                self.table.resizeColumnToContents(column)
        for column, key in enumerate(KEYS):
            if key in NEVER_HIDDEN or key in TECHNICAL_KEYS or key == "rank":
                continue
            self.table.setColumnHidden(column, key in hidden)
        # Niente ordinamento su una colonna che non si vede: si torna alla data.
        if self.table.isColumnHidden(header.sortIndicatorSection()):
            header.setSortIndicator(DATE_COL, Qt.SortOrder.AscendingOrder)

    def _technical_toggled(self, show: bool) -> None:
        self._show_technical(show)
        self._save_ui()

    def _show_step(self, key: str) -> None:
        index = next((i for i, step in enumerate(STEPS) if step[0] == key), None)
        if index is None:  # i filtri non sono un passo: la guida resta dov'è
            return
        self._step = index
        _key, title, text = STEPS[index]
        self.guide_title.setText(title)
        self.guide_text.setText(text)
        colour = sidebar.NAV_COLOURS.get(key, "#6B7280")
        self.guide_picture.setPixmap(
            sidebar.tile_icon(key, colour, GUIDE_PICTURE).pixmap(
                QSize(GUIDE_PICTURE, GUIDE_PICTURE), self.guide_picture.devicePixelRatioF()))
        self.guide_steps.set_current(index, colour)
        self.guide_back.setEnabled(index > 0)
        self.guide_next.setEnabled(index < len(STEPS) - 1
                                   and getattr(self, "catalog", None) is not None)

    def _set_guide(self, show: bool) -> None:
        self.guide.setVisible(show)
        prefs.update("window", {"guide": show})
        if not show:
            self.status.setText(_("Guide hidden: you can show it again from Preferences."))

    def _move_step(self, step: int) -> None:
        self.sidebar.select(STEPS[max(0, min(len(STEPS) - 1, self._step + step))][0])

    def _page_changed(self, key: str) -> None:
        left, self._last_page = getattr(self, "_last_page", None), key
        if left in ("people", "calendar") and key != left:
            # Uscendo da Persone o Eventi la lista torna quella standard, senza filtri.
            self.event_box.setCurrentIndex(0)
            self.person_box.setCurrentIndex(0)
            self.show_discarded_person(None)
            if self.people_panel is not None:
                self.people_panel.clear_choice()
        on = key == "twins"
        self.view_switch.setVisible(not on)
        if on:
            self.content.setCurrentWidget(self.dup_view)
            # Le foto si vedono già nelle miniature dei gruppi: l'anteprima sarebbe un doppione.
            self.preview_box.setVisible(False)
        else:
            self._show_view()
            if self.view_mode == "table":
                self.show_preview()  # i riquadri dei volti solo nella pagina Persone
        if on:
            root = self._root()
            self._fill_duplicates(self.catalog.rows(root) if root else [])

    def open_preferences(self, page: str = "appearance") -> None:
        current = {
            "appearance": prefs.get("appearance"),
            "technical": self.technical_action.isChecked(),
            "hidden_columns": list(self._hidden_columns),
            "guide": not self.guide.isHidden(),
            "quality": dict(self.quality),
            "conversion": dict(self.conversion),
            "ai": tagging.load_settings(),
            "cache": prefs.get("cache"),
            "editing": prefs.get("editing"),
            "faces": dict(self.face_prefs),
        }
        # Dal menu arriva False (il segnale "triggered"), non il nome di una pagina.
        dialog = PreferencesDialog(self, current, page or "appearance")
        dialog.show_guide.connect(lambda: self._set_guide(True))
        dialog.delete_faces.connect(self.delete_faces)
        dialog.clear_tags.connect(self.clear_tags)
        dialog.clear_birthdays.connect(self.clear_birthdays)
        dialog.download_translator.connect(lambda: self.download_translator())
        if dialog.exec() == QDialog.DialogCode.Accepted:
            self.apply_preferences(current, dialog.values())

    def apply_preferences(self, before: dict, after: dict) -> None:
        """Salva e applica subito quello che è cambiato."""
        if after["ai"] != before["ai"]:
            tagging.save_settings(after["ai"])
        if after["appearance"] != before["appearance"]:
            prefs.update("appearance", after["appearance"])
            self._apply_look(after["appearance"])
        self.quality = dict(after["quality"])
        prefs.update("quality", self.quality)
        for spin, key in ((self.bad_spin, "bad"), (self.similar_spin, "similar")):
            spin.setValue(self.quality[key])
        self.bad_spin.valueChanged.emit(self.bad_spin.value())  # testo di «Escludi qualità…»
        self.conversion = {**self.conversion, **after["conversion"]}
        prefs.update("conversion", self.conversion)
        self.frames_check.blockSignals(True)
        self.frames_check.setChecked(self.conversion["extract_frames"])
        self.frames_check.blockSignals(False)
        self.technical_action.setChecked(after["technical"])
        if after.get("hidden_columns") != before.get("hidden_columns"):
            self._hidden_columns = list(after.get("hidden_columns", []))
            self._show_technical(self.technical_action.isChecked())  # applica le colonne
            self._save_ui()
        if after["cache"] != before["cache"]:
            prefs.update("cache", after["cache"])
            thumbs.configure(after["cache"]["thumbs_mb"])  # oltre il tetto: si cancella subito
        if after["editing"] != before["editing"]:
            prefs.update("editing", after["editing"])
        if after["faces"] != before["faces"]:
            # Le soglie salvate prendono il posto di quelle cambiate per poco nel pannello.
            self.face_prefs = dict(after["faces"])
            prefs.update("faces", self.face_prefs)
            self.match_spin.setValue(self.face_prefs["match"])
            self.detect_spin.setValue(self.face_prefs["detect"])
            self.min_face_spin.setValue(self.face_prefs["min_size"])
            self._face_min_changed()
        self.refresh_table()  # ridisegna la tabella con colori e tema nuovi
        message = _("Preferences saved.")
        if after["ai"] != before["ai"]:
            self._set_retag(True)
            message += _(" “Tag with AI” will redo the tags of every photo.")
        self.status.setText(message)
        chosen = after["appearance"].get("language")
        if chosen and chosen != before["appearance"].get("language"):
            dialogs.inform(
                self, _("Language"), _("Close and reopen PhotoLibre to change the language."))

    def _apply_look(self, look: dict) -> None:
        themes.apply(QApplication.instance(), look["style"], look["theme"])
        self.sidebar.refresh_icons()
        self.rating_bar.refresh_icons()
        self.photo_bar.refresh_icons()
        self.sort_bar.refresh_icons()
        sidebar.refresh_glyphs(self)
        self.search_edit.refresh_icons()
        sidebar.refresh_tools(self)
        if self.viewer is not None:
            self.viewer.rating_bar.refresh_icons()
            sidebar.refresh_glyphs(self.viewer)

    def _system_scheme_changed(self, *_args) -> None:
        """Il Mac è passato da chiaro a scuro (o viceversa), magari da solo la sera:
        con il tema «come il sistema» colori e testi devono seguirlo, altrimenti
        il testo resta scuro sui controlli diventati scuri."""
        look = prefs.get("appearance")
        if look["theme"] != "system" or getattr(self, "_following_scheme", False):
            return
        self._following_scheme = True
        try:
            self._apply_look(look)
        finally:
            self._following_scheme = False

    def open_model_dialog(self) -> None:
        self.open_preferences("environment")

    def closeEvent(self, event) -> None:  # noqa: N802
        if self._job is not None:
            # Il lavoro in secondo piano si ferma e salva; poi la finestra si chiude da sola.
            self._close_requested = True
            self._stop_job()
            event.ignore()
            return
        if self._operation is not None:
            # Chiudere il catalogo ora farebbe perdere il lavoro: prima si interrompe
            # e si salva, poi la finestra si chiude da sola.
            self._close_requested = True
            self._operation.cancel()
            event.ignore()
            return
        self._close_viewer()
        self._save_ui()
        self._live_timer.stop()
        self._count_timer.stop()  # il catalogo si chiude: niente conteggi in sospeso
        self._file_checks += 1  # e nessun controllo dei file ancora da avviare
        for check in list(self._checks):  # i controlli dei file si fermano subito
            check.stopped = True
            check.wait()
        for loader in (self.preview_loader, self.mosaic.loader):
            loader.drop_pending()
            loader.wait()
        if prefs.get("cache").get("clear_on_exit"):  # scelto in Preferenze → Spazio su disco
            thumbs.disk.clear()
        if self.catalog:
            self.catalog.close()
        super().closeEvent(event)



def run() -> int:
    app = QApplication(sys.argv)
    i18n.install_qt_translations(app)  # i pulsanti standard: Sì, No, Annulla…
    look = prefs.get("appearance")
    themes.apply(app, look["style"], look["theme"])
    window = MainWindow()
    window.show()
    # Ctrl+C nel terminale, o la richiesta di terminare, chiudono salvando.
    for name in ("SIGINT", "SIGTERM", "SIGHUP"):
        if hasattr(signal, name):
            signal.signal(getattr(signal, name), lambda *_unused: window.close())
    heartbeat = QTimer()  # senza eventi Python non vedrebbe il segnale
    heartbeat.timeout.connect(lambda: None)
    heartbeat.start(200)
    return app.exec()
