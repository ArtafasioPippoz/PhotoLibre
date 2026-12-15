"""La pagina Filtri e la ricerca: quali foto si vedono.

Una parte di MainWindow (app.py): i metodi usano la finestra come self."""
from __future__ import annotations

from collections import Counter

from PySide6.QtCore import QDate, Qt
from PySide6.QtWidgets import (
    QAbstractSpinBox, QApplication, QCheckBox, QComboBox, QDateEdit, QDoubleSpinBox, QSizePolicy,
    QSpinBox,
)

from photolibre import core, dialogs, i18n, prefs, search, sidebar, toolbar
from photolibre.i18n import _
from photolibre.pages.base import WindowPart
from photolibre.window_shared import (
    DATE_COL, DUP_COL, QUALITY_COL, RANK_COL, SEARCH_SHOWN, rotation_state, styled_label,
)


#: Le dimensioni della barra veloce, in megapixel (larghezza × altezza, in milioni).
SIZE_RANGES = {
    "small": lambda mp: mp < 2,
    "medium": lambda mp: 2 <= mp < 8,
    "large": lambda mp: mp >= 8,
}
#: Come si chiamano nella riga «Mostrando … · filtro: …».
SIZE_NAMES = {"small": _("small photos"), "medium": _("medium photos"), "large": _("large photos")}
QUALITY_NAMES = {"below": _("quality below the red limit"),
                 "above": _("quality above the yellow limit")}


class FiltersPage(WindowPart):
    size_class: str | None = None  # filtro veloce Dimensione: None, small, medium, large
    quality_mode: str | None = None  # filtro veloce Qualità: None, below, above

    """La pagina Filtri e la ricerca: quali foto si vedono."""

    def _filter_panel(self) -> sidebar.Panel:
        panel = sidebar.Panel()
        self.dup_check = QCheckBox(_("Duplicates only"))
        self.dup_check.toggled.connect(lambda on: self._filter_and_sort(on, DUP_COL))
        self.bad_check = QCheckBox(_("Only quality below"))
        self.bad_check.toggled.connect(lambda on: self._filter_and_sort(on, QUALITY_COL))
        self.bad_spin = QSpinBox()
        self.bad_spin.setRange(1, 99)
        self.bad_spin.setValue(self.quality["bad"])
        self.bad_spin.setFixedWidth(70)
        self.bad_spin.setToolTip(_("Also the threshold of the red color"))
        self.bad_spin.valueChanged.connect(lambda v: self._set_quality("bad", v))
        self.whatsapp_check = QCheckBox(_("WhatsApp photos only"))
        self.whatsapp_check.setToolTip(
            _("Photos saved from WhatsApp, recognized by their original name or folder"))
        self.whatsapp_check.toggled.connect(self.apply_filter)
        self.small_check = QCheckBox(_("Only smaller than"))
        self.small_check.setToolTip(
            _("Small, low-resolution photos: thumbnails, screenshots, images from chats"))
        self.small_check.toggled.connect(self.apply_filter)
        self.small_spin = QDoubleSpinBox()
        self.small_spin.setRange(0.1, 50)
        self.small_spin.setSingleStep(0.5)
        self.small_spin.setDecimals(1)
        self.small_spin.setSuffix(" MP")
        self.small_spin.setValue(float(prefs.get("window").get("small_mp", 2.0)))
        self.small_spin.setFixedWidth(80)
        self.small_spin.setToolTip(
            _("Megapixels: width × height in millions of pixels (1920 × 1080 ≈ 2 MP)"))
        self.small_spin.valueChanged.connect(self._small_changed)
        panel.section(_("Show"), self.dup_check, (self.bad_check, self.bad_spin),
                      (self.small_check, self.small_spin), self.whatsapp_check)
        self.year_box = QComboBox()
        self.month_box = QComboBox()
        self.range_check = QCheckBox(_("Only between two dates"))
        self.from_date = QDateEdit()
        self.to_date = QDateEdit()
        for edit in (self.from_date, self.to_date):
            edit.setCalendarPopup(True)
            edit.setDisplayFormat("dd/MM/yyyy")
            edit.setMinimumDate(QDate(1900, 1, 1))
            edit.setButtonSymbols(QAbstractSpinBox.ButtonSymbols.UpDownArrows)
            edit.setEnabled(False)
            edit.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        labels = [styled_label(_("From")), styled_label(_("To"))]
        for label in labels:
            label.setFixedWidth(28)
        for widget in (self.year_box, self.range_check):
            widget.setToolTip(_("Photos without EXIF use the file date."))
        panel.section(_("Date"), styled_label(_("Year")), self.year_box, styled_label(_("Month")), self.month_box,
                      self.range_check, (labels[0], self.from_date),
                      (labels[1], self.to_date))
        self.country_box = QComboBox()
        self.city_box = QComboBox()
        self.city_box.setMaxVisibleItems(20)
        self.person_box = QComboBox()
        self.person_box.setMaxVisibleItems(20)
        self.person_box.currentIndexChanged.connect(self.apply_filter)
        self._make_searchable(self.person_box)
        panel.section(_("Place"), styled_label(_("Country")), self.country_box,
                      styled_label(_("Town")), self.city_box)
        self.event_box = QComboBox()
        self.event_box.setMaxVisibleItems(20)
        self.event_box.currentIndexChanged.connect(self.apply_filter)
        self._make_searchable(self.event_box)
        self.event_order = QComboBox()  # come elencare gli eventi nella casella qui sotto
        for text, value in ((_("By name"), "name"), (_("By photo count"), "count"),
                            (_("By year"), "year")):
            self.event_order.addItem(text, value)
        self.event_order.currentIndexChanged.connect(lambda _index: self._fill_events())
        panel.section(_("Event"), self.event_order, self.event_box)
        self.rating_box = QComboBox()
        for text, value in ((_("All ratings"), None), (_("Good ones"), core.RATE_GOOD),
                            (_("To review"), core.RATE_REVIEW),
                            (_("Discarded"), core.RATE_DISCARD), (_("Unrated"), "")):
            self.rating_box.addItem(text, value)
        self.rating_box.currentIndexChanged.connect(self.apply_filter)
        panel.section(_("Rating"), self.rating_box)
        self.hide_dup_check = QCheckBox(_("Hide duplicates"))
        self.hide_dup_check.setToolTip(
            _("Of each group of duplicates only the photo to keep is shown."))
        self.hide_discarded_check = QCheckBox(_("Hide discarded"))
        self.hide_discarded_check.setToolTip(_("Hides the photos rated “Discard”."))
        for check in (self.hide_dup_check, self.hide_discarded_check):
            check.toggled.connect(self.apply_filter)
        panel.section(_("Hide"), self.hide_dup_check, self.hide_discarded_check)
        panel.section(_("Person"), self.person_box)
        panel.section(_("Filters"), sidebar.button(
            _("Clear all filters"), self.reset_filters, _("Same as the ⓧ in the search field"),
            quiet=True))
        self.range_check.toggled.connect(self.from_date.setEnabled)
        self.range_check.toggled.connect(self.to_date.setEnabled)
        self.range_check.toggled.connect(self.apply_filter)
        for changed in (self.year_box.currentIndexChanged, self.month_box.currentIndexChanged,
                       self.city_box.currentIndexChanged, self.from_date.dateChanged,
                       self.to_date.dateChanged):
            changed.connect(self.apply_filter)
        self.country_box.currentIndexChanged.connect(self._country_changed)
        return panel

    @staticmethod
    def _make_searchable(box: QComboBox) -> None:
        """Scrivendo nella casella si cercano le voci che contengono il testo."""
        box.setEditable(True)
        box.setInsertPolicy(QComboBox.InsertPolicy.NoInsert)
        completer = box.completer()
        completer.setFilterMode(Qt.MatchFlag.MatchContains)
        completer.setCaseSensitivity(Qt.CaseSensitivity.CaseInsensitive)

    def _small_changed(self, value: float) -> None:
        prefs.update("window", {"small_mp": value})
        if self.small_check.isChecked():
            self.apply_filter()

    @staticmethod
    def _fill(box: QComboBox, all_label: str, entries: list[tuple[str, object]]) -> None:
        """Riempie la lista conservando la scelta, se esiste ancora."""
        chosen = box.currentData()
        box.blockSignals(True)
        box.clear()
        box.addItem(all_label, None)
        for text, value in entries:
            box.addItem(text, value)
        index = 0 if chosen is None else box.findData(chosen)
        box.setCurrentIndex(max(index, 0))
        box.blockSignals(False)

    def _fill_filters(self) -> None:
        values = list(self._meta.values())
        years = Counter(v[0] for v in values if v[0])
        months = Counter(v[1] for v in values if v[1])
        countries = Counter(v[4] for v in values)
        self._fill(self.year_box, _("All years"),
                   [(f"{y}  ({n})", y) for y, n in sorted(years.items(), reverse=True)])
        self._fill(self.month_box, _("All months"),
                   [(f"{search.month_name(m).capitalize()}  ({n})", m) for m, n in sorted(months.items())])
        self._fill(self.country_box, _("All countries"),
                   [(f"{c or _('No place')}  ({n})", c) for c, n in sorted(countries.items())])
        self._fill_cities()
        # Senza intervallo attivo le due date seguono la prima e l'ultima foto.
        days = sorted(v[2] for v in values if v[2])
        if days and not self.range_check.isChecked():
            for edit, day in ((self.from_date, days[0]), (self.to_date, days[-1])):
                edit.blockSignals(True)
                edit.setDate(QDate.fromString(day, "yyyy-MM-dd"))
                edit.blockSignals(False)

    def _fill_cities(self) -> None:
        country = self.country_box.currentData()
        cities = Counter(v[3] for v in self._meta.values()
                         if country is None or v[4] == country)
        self._fill(self.city_box, _("All towns"),
                   [(f"{c or _('No place')}  ({n})", c)
                    for c, n in sorted(cities.items(), key=lambda i: i[0].casefold())])

    def _country_changed(self) -> None:
        self._fill_cities()
        self.apply_filter()

    def _fill_events(self) -> None:
        found = Counter(self._events.values())
        # L'anno di un evento: il più antico delle sue foto con data.
        years: dict[str, int] = {}
        for row_id, name in self._events.items():
            year = self._meta.get(row_id, (None,))[0]
            if year and (name not in years or year < years[name]):
                years[name] = year
        order = self.event_order.currentData() if hasattr(self, "event_order") else "name"
        if order == "count":  # più foto prima
            names = sorted(found, key=lambda n: (-found[n], n.casefold()))
        elif order == "year":  # più recenti prima; senza data in fondo
            names = sorted(found, key=lambda n: (-years.get(n, 0), n.casefold()))
        else:
            names = sorted(found, key=str.casefold)
        entries = [(f"{name or _('No event')}  ({found[name]})", name) for name in names]
        self._fill(self.event_box, _("All events"), entries)
        if hasattr(self, "event_covers"):
            self.event_covers.refresh()

    def _fill_people(self) -> None:
        """La lista del filtro per persona: nomi e gruppi presenti in questa sorgente."""
        photos = Counter(person for row_id, found in self._who.items()
                         if row_id in self._meta for person, _unused in found)
        entries = [(f"{p['name'] or _('Unnamed no. {0}').format(p['id'])}  ({photos[p['id']]})",
                    p["id"]) for p in self.catalog.people() if photos[p["id"]]]
        self._fill(self.person_box, _("Everyone"), entries)

    def _place_date_filters(self) -> tuple[list, list[str]]:
        """(controlli da applicare a ogni foto, loro descrizione)."""
        checks, names = [], []
        year, month = self.year_box.currentData(), self.month_box.currentData()
        country, city = self.country_box.currentData(), self.city_box.currentData()
        if year is not None:
            checks.append(lambda v: v[0] == year)
            names.append(_("year {0}").format(year))
        if month is not None:
            checks.append(lambda v: v[1] == month)
            names.append(self.month_box.currentText().split("  ")[0].lower())
        if self.range_check.isChecked():
            first = self.from_date.date().toString("yyyy-MM-dd")
            last = self.to_date.date().toString("yyyy-MM-dd")
            checks.append(lambda v: first <= v[2] <= last)
            names.append(_("from {0} to {1}").format(self.from_date.text(), self.to_date.text()))
        if country is not None:
            checks.append(lambda v: v[4] == country)
            names.append(_("country {0}").format(country) if country else _("no country"))
        if city is not None:
            checks.append(lambda v: v[3] == city)
            names.append(_("town {0}").format(city) if city else _("no town"))
        return checks, names

    def apply_filter(self) -> None:
        """Mostra le righe che passano tutti i filtri attivi."""
        review = self.review_check.isChecked()
        dups = self.dup_check.isChecked()
        whatsapp = self.whatsapp_check.isChecked()
        bad = self.bad_check.isChecked()
        small = self.small_check.isChecked()
        pixels = self.small_spin.value() * 1_000_000
        hide_dups = self.hide_dup_check.isChecked()
        hide_discarded = self.hide_discarded_check.isChecked()
        limit = self.bad_spin.value()
        size = self.size_class
        mode = self.quality_mode
        checks, place_names = self._place_date_filters()
        rating = self.rating_box.currentData()
        if rating is not None:
            place_names.append(self.rating_box.currentText().lower())
        event = self.event_box.currentData()
        if event is not None:
            place_names.append(_("event {0}").format(event) if event else _("no event"))
        person = self.person_box.currentData()
        if person is not None:
            place_names.append(self.person_box.currentText().split("  (")[0])
        discarded_person = self._discarded_person
        if discarded_person is not None:
            place_names.append(_("{0} (discarded)").format(discarded_person[1]))
        if size is not None:
            place_names.append(SIZE_NAMES[size])
        if mode is not None:
            place_names.append(QUALITY_NAMES[mode])
        model = self.photos
        filtering = (self.search_rank is not None or checks or rating is not None
                     or event is not None or person is not None or review or dups
                     or discarded_person is not None
                     or whatsapp or hide_dups or hide_discarded or bad or small
                     or size is not None or mode is not None)
        passing: list[tuple[int, int]] = []  # (posizione nel modello, id)
        for p in (model.positions() if filtering else ()):
            row = model.record_at(p)
            row_id = row["id"]
            keep = self.search_rank is None or row_id in self.search_rank
            if keep and checks:
                keep = all(check(self._meta[row_id]) for check in checks)
            if keep and rating is not None:
                keep = (row["rating"] or "") == rating
            if keep and event is not None:
                keep = self._events.get(row_id, "") == event
            if keep and person is not None:
                keep = any(who == person for who, _unused in self._who.get(row_id, []))
            if keep and discarded_person is not None:
                keep = row_id in discarded_person[2]
            if keep and review:
                keep = rotation_state(row)[2]
            if keep and dups:
                keep = row["dup_group"] is not None
            if keep and whatsapp:
                keep = row_id in self._whatsapp
            if keep and hide_dups:
                keep = row_id not in self._extra_duplicates
            if keep and hide_discarded:
                keep = row["rating"] != core.RATE_DISCARD
            if keep and small:
                # Senza misure (file non letto) non si sa: la foto non passa.
                area = (row["width"] or 0) * (row["height"] or 0)
                keep = 0 < area < pixels
            if keep and bad:
                score = model.cell(p, QUALITY_COL)[1]
                keep = score is not None and score < limit
            if keep and size is not None:  # senza misure la foto non passa
                area = (row["width"] or 0) * (row["height"] or 0)
                keep = area > 0 and SIZE_RANGES[size](area / 1_000_000)
            if keep and mode is not None:
                score = model.cell(p, QUALITY_COL)[1]
                if score is None:
                    keep = False
                elif mode == "below":
                    keep = score < self.quality["bad"]
                else:
                    keep = score > self.quality["fair"]
            if keep:
                passing.append((p, row_id))
        # Cercando per descrizione si tengono le più pertinenti tra quelle filtrate.
        left_out = 0
        if self.search_rank is not None and self.search_limited:
            passing.sort(key=lambda item: self.search_rank[item[1]])
            left_out = max(0, len(passing) - self.search_shown)
            del passing[self.search_shown:]
        self.more_button.setVisible(left_out > 0)
        model.set_filter({p for p, _unused in passing} if filtering else None)
        shown = range(model.rowCount())
        active = [name for name, on in (
            (_("search"), self.search_rank is not None),
            *((name, True) for name in place_names),
            (_("rotation suggestions"), review), (_("duplicates"), dups),
            (_("WhatsApp"), whatsapp),
            (_("quality below {0}").format(limit), bad),
            (_("smaller than {0} MP").format(f"{self.small_spin.value():g}"), small),
            (_("duplicates hidden"), hide_dups), (_("discarded hidden"), hide_discarded),
        ) if on]
        self.filter_label.setVisible(bool(active))
        self.search_edit.set_filtered(bool(active))
        self.filter_label.setText(
            _("Showing {0} of {1}  ·  filter: {2}").format(len(shown), model.total(), ', '.join(active)))
        if self.content.currentWidget() is not self.dup_view:
            self._refresh_view()
            # La stessa foto può restare scelta con un'altra persona: l'anteprima si
            # ridisegna con i riquadri dei volti giusti.
            self.show_preview()

    def _show_more(self) -> None:
        """Il blocco successivo dei risultati della ricerca, meno pertinenti."""
        self.search_shown += SEARCH_SHOWN
        self.apply_filter()

    def _sort_by(self, column: int) -> None:
        # Passare dall'intestazione aggiorna insieme freccia e ordine del modello.
        self.table.horizontalHeader().setSortIndicator(column, Qt.SortOrder.AscendingOrder)

    def _filter_and_sort(self, on: bool, column: int) -> None:
        if on:
            self._sort_by(column)
        self.apply_filter()

    def run_search(self) -> None:
        text = self.search_edit.text().strip()
        if not text:
            self.reset_filters()
            return
        self._models_timer.start()  # la ricerca usa CLIP: il conto riparte
        src = self._src()
        if not src or not self.catalog:
            return
        cities = sorted({r["city"] for r in self.catalog.rows(src) if r["city"]})
        names = [p["name"] for p in self.catalog.people() if p["name"]]
        # L'analisi serve solo se si cerca per contenuto, non per anno, luogo e simili.
        if search.parse(text, cities, names=names).text:
            if self._offer_translator():
                return  # la ricerca riparte da sola a traduttore scaricato
            if self._offer_analysis(src, _("Search"), _("Search only the ready ones")) != "ok":
                return
        QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
        try:
            ids, description, skipped = core.search_photos(
                self.catalog, src, text, bad_quality=self.bad_spin.value())
        except Exception as exc:
            QApplication.restoreOverrideCursor()
            dialogs.error(self, _("Search"), str(exc))
            return
        QApplication.restoreOverrideCursor()
        if not description:
            self.status.setText(_("Type what to look for: a subject, a year, a place…"))
            return
        self.search_rank = {row_id: n for n, row_id in enumerate(ids, 1)}
        self.search_shown = SEARCH_SHOWN
        self.search_limited = bool(search.parse(text, cities, names=names).text)
        # Una ricerca nuova parte da tutta la sorgente: via i filtri rimasti accesi.
        for check in (self.review_check, self.dup_check, self.bad_check, self.whatsapp_check,
                      self.small_check):
            check.setChecked(False)
        self.table.setColumnHidden(RANK_COL, False)
        self.refresh_table()
        self._sort_by(RANK_COL)
        self.apply_filter()
        visible = self.table.rowCount()
        if visible:
            self.table.selectRow(0)
            self.table.scrollToTop()
        message = _("{0} photos  ·  {1}").format(visible, description)
        if skipped:
            message += _("  ·  {0} not analyzed, left out").format(skipped)
        self.status.setText(message)

    def _offer_translator(self) -> bool:
        """In italiano propone, una volta, il traduttore offline per la ricerca.
        True se lo sta scaricando (la ricerca riparte quando ha finito)."""
        from photolibre import translate

        if (i18n.language() != "it" or translate.available() or self._job is not None
                or getattr(self, "_translator_asked", False)
                or prefs.get("search")["translator"] == "no"):
            return False
        self._translator_asked = True
        download, never = _("Download"), _("Don't ask again")
        picked = self._ask(
            _("Search"), _("Understand searches in Italian better?"),
            _("PhotoLibre can download a translator that runs only on this computer (about "
              "{0} MB): the whole sentence you type is translated before comparing it with "
              "the photos. Without it a small dictionary of common words is used.").format(
                translate.MEGABYTES),
            [download, _("Not now"), never])
        if picked == never:
            prefs.update("search", {"translator": "no"})
        if picked != download:
            return False
        self.download_translator(then_search=True)
        return True

    def download_translator(self, then_search: bool = False) -> None:
        from photolibre import translate

        def finished(_result, stopped, error) -> None:
            if error or not translate.available():
                dialogs.warn(self, _("Search"), _("Translator not downloaded: {0}").format(
                    error or _("stopped")))
                return
            self.status.setText(_("Translator ready: searches in Italian are translated in full."))
            if then_search:
                self.run_search()

        if not self.catalog:
            self.status.setText(_("Open a library first, then download the translator."))
            return
        start = lambda: self._start_job(  # noqa: E731
            _("Downloading the translator…"), _("Downloading"),
            lambda _catalog, _tick: translate.download(), finished)
        if not self._enqueue(_("Download the translator"), start):
            start()

    def _clear_search(self) -> None:
        if self.search_rank is None:
            return
        self.search_rank = None
        self.table.setColumnHidden(RANK_COL, True)
        if self.table.horizontalHeader().sortIndicatorSection() == RANK_COL:
            self.table.horizontalHeader().setSortIndicator(DATE_COL, Qt.SortOrder.AscendingOrder)

    def build_quick_filters(self, bar: toolbar.PillBar) -> None:
        """I filtri veloci nella barra sotto le foto: WhatsApp, voto, dimensione, qualità e
        «Mostra tutto». Sono scorciatoie: quel che succede è sempre nel pannello Filtri."""
        self.quick_whatsapp = bar.toggle("chat", _("WhatsApp photos only"),
                                         self.whatsapp_check.setChecked)
        self.whatsapp_check.toggled.connect(self.quick_whatsapp.setChecked)
        self.quick_rating = bar.menu("filter", _("Rating"), [
            (_("All ratings"), None), (_("Good ones"), core.RATE_GOOD),
            (_("To review"), core.RATE_REVIEW), (_("Discarded"), core.RATE_DISCARD),
        ], self._quick_rating)
        self.rating_box.currentIndexChanged.connect(
            lambda _index: toolbar.PillBar.mark(self.quick_rating, self.rating_box.currentData()))
        self.quick_size = bar.menu("size", _("Photo size"), [
            (_("All sizes"), None), (_("Small: under 2 MP"), "small"),
            (_("Medium: 2 to 8 MP"), "medium"), (_("Large: over 8 MP"), "large"),
        ], self._quick_size)
        self.quick_quality = bar.menu("quality", _("Quality"), [
            (_("All"), None), (_("Below the red limit"), "below"),
            (_("Above the yellow limit"), "above"),
        ], self._quick_quality)
        bar.separator()
        bar.button("show_all", _("Show all photos"), self.show_all)

    def _quick_rating(self, value) -> None:
        self.rating_box.setCurrentIndex(0 if value is None else self.rating_box.findData(value))

    def _quick_size(self, value) -> None:
        self.size_class = value
        toolbar.PillBar.mark(self.quick_size, value)
        self.apply_filter()

    def _quick_quality(self, value) -> None:
        self.quality_mode = value
        toolbar.PillBar.mark(self.quick_quality, value)
        self.apply_filter()

    def show_all(self) -> None:
        """Toglie tutti i filtri e la ricerca, ma lascia l'ordine scelto."""
        self.reset_filters(keep_sort=True)

    def reset_filters(self, keep_sort: bool = False) -> None:
        self.search_edit.clear()
        self._clear_search()
        self.range_check.setChecked(False)
        for box in (self.year_box, self.month_box, self.country_box, self.city_box,
                    self.event_box, self.person_box, self.rating_box):
            box.setCurrentIndex(0)
        for check in (self.review_check, self.dup_check, self.bad_check, self.whatsapp_check,
                      self.small_check,
                      self.hide_dup_check, self.hide_discarded_check):
            check.setChecked(False)
        self.size_class = None
        self.quality_mode = None
        if hasattr(self, "quick_size"):
            toolbar.PillBar.mark(self.quick_size, None)
            toolbar.PillBar.mark(self.quick_quality, None)
        self._discarded_person = None
        if self.people_panel is not None:
            self.people_panel.clear_choice()
        if not keep_sort:
            self._sort_by(DATE_COL)
        self.refresh_table()
