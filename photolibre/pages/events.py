"""La pagina Eventi: eventi a mano, intelligenti e dai biglietti, copertine.

Una parte di MainWindow (app.py): i metodi usano la finestra come self."""
from __future__ import annotations

from collections import Counter
from pathlib import Path

from PySide6.QtWidgets import (
    QCheckBox, QDialog, QFileDialog, QGridLayout, QInputDialog, QLineEdit, QWidget,
)

from photolibre import about, dialogs, prefs, repository, sidebar, smart_events, tickets, visual
from photolibre.event_covers import EventCovers
from photolibre.events_dialog import ASSIGN as ASSIGN_EVENT, DELETE as DELETE_EVENT, SetEventDialog
from photolibre.i18n import _
from photolibre.pages.base import WindowPart
from photolibre.place_dialog import PlaceDialog
from photolibre.smart_events_dialog import SmartEventsDialog


class EventsPage(WindowPart):
    """La pagina Eventi: eventi a mano, intelligenti e dai biglietti, copertine."""

    def _events_panel(self) -> sidebar.Panel:
        panel = sidebar.Panel()
        colour = sidebar.NAV_COLOURS["calendar"]
        panel.section(_("Event"), sidebar.tool(
            "calendar", colour, _("Set event…"), _("Assign, remove, create or delete events"),
            self.set_event,
            _("Gives the selected photos an event name and moves them to its folder"),
            primary=True))
        # L'album: una copertina per evento; il clic filtra la vista (event_covers.py).
        # Le spiegazioni stanno nei fumetti (tooltip), per non rubare spazio.
        self.event_covers = EventCovers(self)
        self.event_covers.setToolTip(_(
            "Click a cover to see only that event, click again to see all. Right click: "
            "choose the cover. The posters of the tickets are in the “Event covers” folder "
            "of the library."))
        self.dissolve_button = sidebar.button(
            _("Dissolve events"), self.dissolve_event,
            _("Takes the events chosen in the album (one, or more with ⌘ or Shift) away "
              "from all their photos: they go back to their normal folder, no photo is "
              "deleted"), quiet=True)
        # Gli eventi senza foto non hanno copertina: nell'album non si vedono.
        self.empty_events_button = sidebar.button(
            _("Remove empty events"), self.remove_empty_events,
            _("Takes the events without photos off the list. It also happens when you "
              "quit PhotoLibre"), quiet=True)
        # «Cerca evento»: sopra le copertine, per trovarne una tra tante.
        self.event_search = QLineEdit()
        self.event_search.setPlaceholderText(_("Search event"))
        self.event_search.setClearButtonEnabled(True)
        self.event_search.setToolTip(_("Shows only the events with these words in the name"))
        self.event_search.textChanged.connect(self.event_covers.search)
        panel.section(_("Album"), self.event_search, self.event_covers, self.dissolve_button,
                      self.empty_events_button)
        # Da cosa dedurre gli eventi intelligenti: caselle che restano nelle preferenze.
        window = prefs.load().get("window", {})
        # Si ricordano le caselle tolte: una fonte nuova nasce spuntata.
        off = window.get("event_sources_off")
        if off is None:  # preferenze di prima: l'elenco delle spuntate, senza le festività
            old = window.get("event_sources")
            off = [] if old is None else [k for k in smart_events.SOURCES
                                          if k not in old and k != "holidays"]
        sources = [
            ("folders", _("Folders"),
             _("“2023-08 Holiday in Sardinia” gives the event “Holiday in Sardinia”; dates are "
               "removed, camera and phone folders are skipped")),
            ("kind", _("Content"),
             _("Concert, birthday, sea, mountains… recognized by the AI on this computer "
               "(needs “Analyze and tag”)")),
            ("place", _("Place"), _("The town of the photos (GPS), in the name of the event")),
            ("people", _("People"), _("Who is in the photos: “Birthday of Anna”")),
            ("birthdays", _("Birthdays"),
             _("The birthday of a person in the photos makes the day “Birthday of …”, even "
               "without a cake (People page: birthday field or contacts)")),
            ("holidays", _("Holidays"),
             _("The date gives the name: Christmas, New Year's Eve, Easter, Ferragosto")),
        ]
        self.event_source_checks = {}
        grid = QWidget()
        boxes = QGridLayout(grid)
        boxes.setContentsMargins(4, 6, 4, 6)
        boxes.setHorizontalSpacing(18)
        boxes.setVerticalSpacing(8)
        for n, (key, text, tip) in enumerate(sources):
            box = QCheckBox(text)
            box.setToolTip(tip)
            box.setChecked(key not in off)
            box.toggled.connect(self._save_event_sources)
            self.event_source_checks[key] = box
            boxes.addWidget(box, n // 2, n % 2)
        panel.section(_("Smart events"), sidebar.tool(
            "wand", colour, _("Smart events…"),
            _("By date and folder: concert, birthday, sea… with place and year"),
            lambda: self.smart_events(),
            _("Groups the photos taken together and names each group from what is ticked "
              "below, with the place and the year. With photos selected only those, "
              "otherwise every photo without an event. You see the names before they are "
              "set; works on this computer")), grid,
            sidebar.button(_("Recompute smart events"), self.recompute_smart_events,
                           _("Again on every photo: the smart events made before are made "
                             "again; the ones you set yourself or from tickets stay"),
                           quiet=True))
        panel.section(_("Tickets"), sidebar.tool(
            "download", colour, _("Events from tickets…"),
            _("TicketOne PDF: artist, place and poster"), lambda: self.events_from_tickets(),
            _("Reads PDF tickets (TicketOne, also the “My events” page saved as PDF) and "
              "finds the photos taken that evening. The PDF stays on this computer; the "
              "poster goes to the “Event covers” folder and becomes the cover")),
            sidebar.button(_("Recompute from tickets"), self.recompute_tickets,
                           _("Reads again every ticket chosen so far and makes their events "
                             "again; the other events stay"), quiet=True),
            sidebar.button(_("How to download the PDFs"),
                           lambda: about.open_manual("ticketone"),
                           _("Opens the manual: how to download the PDFs from the TicketOne "
                             "site"), quiet=True))
        panel.section(_("Place"), sidebar.tool(
            "pin", colour, _("Set place…"), _("Town of the selected photos without a place"),
            self.set_place,
            _("Town of the selected photos without a place. For photos without GPS: only "
              "selected photos with no place change, and only to a place that exists")))
        return panel

    def set_event(self) -> None:
        """Gli eventi: assegnarne uno alle foto selezionate, toglierlo, crearne o
        cancellarne. Senza foto selezionate si possono solo creare e cancellare."""
        if self._job_running() or not self._src():
            return
        ids = self.selected_ids()
        dialog = SetEventDialog([self._events.get(row_id, "") for row_id in ids],
                                repository.events(self.catalog), self)
        accepted = dialog.exec() == QDialog.DialogCode.Accepted
        for name in dialog.created:
            repository.add_event(self.catalog, name)
        if not accepted or dialog.action is None:
            if dialog.created:
                self.refresh_table()
                self._select_ids(set(ids))
                self.status.setText(_("Event created: {0}.").format(", ".join(dialog.created)))
            return
        name = dialog.name()
        self._close_viewer()
        total = len(ids) if dialog.action != DELETE_EVENT else dialog.existing.get(name, 0)
        progress, tick = self._progress(_("Moving photos…"), max(1, total), _("Moving"))
        try:
            if dialog.action == DELETE_EVENT:
                result = repository.delete_event(self.catalog, name, tick)
            else:
                result = repository.set_event(
                    self.catalog, ids, name if dialog.action == ASSIGN_EVENT else "", tick)
        except Exception as exc:
            self._finish(progress)
            self.refresh_table()
            dialogs.error(self, _("Events"), str(exc))
            return
        self._finish(progress)
        self.refresh_table()
        self._select_ids(set(ids))
        if dialog.action == DELETE_EVENT:
            message = (_("Event “{0}” deleted, removed from {1} photos.").format(
                name, result["changed"]) if result["deleted"]
                else _("Event “{0}” not deleted: some photos could not be moved.").format(name))
        elif dialog.action == ASSIGN_EVENT:
            # toccato a mano: un ricalcolo non lo rifà più
            repository.set_event_source(self.catalog, name, None)
            message = _("Event “{0}” set on {1} photos.").format(name, result["changed"])
        else:
            message = _("Event removed from {0} photos.").format(result["changed"])
        if result["failed"]:
            message += _(" Errors: {0}.").format(result["failed"])
            dialogs.warn(self, _("Events"), "\n".join(
                [_("{0} photos could not be moved:").format(result["failed"]),
                 *result["errors"]]))
        self.status.setText(message)

    def set_place(self) -> None:
        """Dà un luogo, che esiste, alle foto selezionate che non ne hanno."""
        if self._job_running() or not self._src():
            return
        ids = self.selected_ids()
        if not ids:
            self.status.setText(_("Select the photos in the table first."))
            return
        wanted = set(ids)
        rows = [r for r in self.catalog.rows(self._root()) if r["id"] in wanted]
        empty = [r["id"] for r in rows if not r["city"]]
        if not empty:
            self.status.setText(_("The selected photos already have a place."))
            return
        prefer = Counter(r["country_code"] for r in self.catalog.rows(self._root())
                         if r["country_code"])
        dialog = PlaceDialog(len(empty), len(rows) - len(empty), dict(prefer), self)
        if dialog.exec() != QDialog.DialogCode.Accepted or dialog.chosen() is None:
            return
        place = dialog.chosen()
        changed = repository.set_place(self.catalog, empty, place.name, place.country_code)
        self.refresh_table()
        self._select_ids(wanted)
        self.status.setText(_("Place “{0}” set on {1} photos.").format(place.label(), changed))

    def recompute_smart_events(self) -> None:
        self.smart_events(recompute=True)

    def smart_events(self, recompute: bool = False) -> None:
        """Propone gli eventi dai gruppi di foto scattate insieme (smart_events).
        *recompute*: di nuovo su tutte le foto, anche quelle degli eventi intelligenti già
        fatti (che si rifanno); gli eventi fatti a mano o dai biglietti restano."""
        if self._job_running() or not self._src():
            return
        wanted = set() if recompute else set(self.selected_ids())
        root = self._root()
        old = repository.events_from_source(self.catalog, repository.SMART) if recompute else {}
        use = self.event_sources()

        def work(catalog, tick):
            every = catalog.rows(root, light=True)
            rows = [r for r in every if (r["id"] in wanted if wanted else
                                         not r["event"] or r["event"] in old)]
            tick(1, 3, _("loading the model"))
            vectors = {i: visual.to_vector(b)
                       for i, b in catalog.embeddings([r["id"] for r in rows]).items()}
            if vectors and "kind" in use:  # senza foto analizzate il modello non serve
                smart_events.kind_vectors()
            tick(2, 3, _("recognizing the events"))
            proposals = smart_events.propose(
                rows, vectors, catalog.photo_people(), repository.event_from_folder,
                {n for n, count in repository.events(catalog).items() if count} - set(old),
                smart_events.home_cities(every), catalog.birthdays(), use,
                smart_events.home_country(every))
            return {"proposals": proposals, "analyzed": len(vectors), "rows": len(rows),
                    "photos": {r["id"]: (r["src_path"], r["rotation"] or 0) for r in rows}}

        def finished(result, stopped, error) -> None:
            if error:
                dialogs.error(self, _("Smart events"), str(error))
                return
            if stopped or not result:
                return
            if not result["proposals"]:
                self.status.setText(_("No event found: they need photos with the camera "
                                      "date, at least {0} taken together.").format(
                                          smart_events.MIN_PHOTOS))
                return
            if result["analyzed"] < result["rows"]:
                self.status.setText(_("{0} photos are not analyzed yet: their kind of event "
                                      "is not recognized (run “Analyze and tag”).").format(
                                          result["rows"] - result["analyzed"]))
            dialog = SmartEventsDialog(result["proposals"], result["photos"], self)
            if dialog.exec() == QDialog.DialogCode.Accepted:
                self._apply_events(dialog.chosen(), repository.SMART, old)

        self._start_job(_("Smart events…"), _("Smart events:"), work, finished)

    def _save_event_sources(self) -> None:
        window = prefs.load().get("window", {})
        prefs.update("window", {**window, "event_sources_off": [
            key for key, box in self.event_source_checks.items() if not box.isChecked()]})

    def event_sources(self) -> set[str]:
        return {key for key, box in self.event_source_checks.items() if box.isChecked()}

    def use_as_cover(self) -> None:
        """La foto selezionata diventa la copertina del suo evento."""
        ids = self.selected_ids()
        event = self._events.get(ids[0], "") if len(ids) == 1 else ""
        if not event:
            self.status.setText(_("Select one photo that has an event."))
            return
        repository.set_cover(self.catalog, event, photo_id=ids[0])
        self.event_covers.refresh()
        self.status.setText(_("Cover of “{0}” changed.").format(event))

    def dissolve_event(self, names: list[str] | str | None = None) -> None:
        """Scioglie gli eventi scelti nell'album (uno o più): le foto tornano nella loro
        cartella."""
        if self._job_running() or not self._src():
            return
        if isinstance(names, str):
            names = [names]
        names = names or self.event_covers.chosen_events()
        if not names:
            self.status.setText(_("Click the covers of the events to dissolve first "
                                  "(⌘ or Shift for more than one)."))
            return
        counts = repository.events(self.catalog)
        count = sum(counts.get(name, 0) for name in names)
        question = (_("Dissolve “{0}”? Its {1} photos go back to their normal folder; no "
                      "photo is deleted.").format(names[0], count) if len(names) == 1 else
                    _("Dissolve {0} events ({1})? Their {2} photos go back to their normal "
                      "folder; no photo is deleted.").format(
                        len(names), ", ".join(names[:6]) + ("…" if len(names) > 6 else ""),
                        count))
        if not dialogs.confirm(self, _("Dissolve event"), question, _("Dissolve")):
            return
        self._close_viewer()
        progress, tick = self._progress(_("Moving photos…"), max(1, count), _("Moving"))
        moved, kept = 0, []
        try:
            for name in names:
                result = repository.delete_event(self.catalog, name, tick)
                moved += result["changed"]
                if not result["deleted"]:
                    kept.append(name)
        except Exception as exc:
            dialogs.error(self, _("Events"), str(exc))
            return
        finally:
            self._finish(progress)
            self.event_box.setCurrentIndex(0)
            self.refresh_table()
        message = (_("Event “{0}” dissolved: {1} photos back in their folder.").format(
                       names[0], moved) if len(names) == 1 else
                   _("{0} events dissolved: {1} photos back in their folder.").format(
                       len(names) - len(kept), moved))
        if kept:
            message += " " + _("Not dissolved, some photos could not be moved: {0}.").format(
                ", ".join(kept))
        self.status.setText(message)

    def remove_empty_events(self) -> None:
        """Toglie dall'elenco gli eventi rimasti senza foto."""
        if self._job_running() or not self._src():
            return
        try:
            names = repository.drop_empty_events(self.catalog)
        except Exception as exc:
            dialogs.error(self, _("Events"), str(exc))
            return
        if not names:
            self.status.setText(_("No empty events."))
            return
        self.refresh_table()
        self.status.setText(_("Empty events removed: {0}.").format(
            ", ".join(names[:6]) + ("…" if len(names) > 6 else "")))

    def remove_from_event(self) -> None:
        """Toglie l'evento alle foto selezionate (dal menu del tasto destro): tornano
        nella cartella dell'anno. Un evento rimasto senza foto sparisce dall'album."""
        if self._job_running() or not self._src():
            return
        ids = [i for i in self.selected_ids() if self._events.get(i)]
        if not ids:
            self.status.setText(_("The selected photos have no event."))
            return
        names = {self._events[i] for i in ids}
        self._close_viewer()
        progress, tick = self._progress(_("Moving photos…"), len(ids), _("Moving"))
        try:
            result = repository.set_event(self.catalog, ids, "", tick)
            counts = repository.events(self.catalog)
            for name in names:
                if not counts.get(name):
                    repository.delete_event(self.catalog, name)  # senza più foto
        except Exception as exc:
            dialogs.error(self, _("Events"), str(exc))
            return
        finally:
            self._finish(progress)
            self.refresh_table()
            self.event_covers.refresh()
        self._select_ids(set(ids))
        message = _("{0} photos removed from “{1}”.").format(
            result["changed"], ", ".join(sorted(names)))
        if result["failed"]:
            message += _(" Errors: {0}.").format(result["failed"])
        self.status.setText(message)

    def rename_event(self, name: str | None = None) -> None:
        """Cambia il nome di un evento (dal menu del tasto destro): le foto passano alla
        cartella col nome nuovo; con il nome di un altro evento, i due si uniscono."""
        if self._job_running() or not self._src():
            return
        if not name:
            ids = self.selected_ids()
            names = {self._events.get(i, "") for i in ids} - {""}
            name = names.pop() if len(names) == 1 else self.event_covers.chosen_event()
        if not name:
            self.status.setText(_("Select the photos or the cover of one event first."))
            return
        new, ok = QInputDialog.getText(self, _("Rename event"), _("New name of “{0}”:")
                                       .format(name), QLineEdit.EchoMode.Normal, name)
        new = " ".join(new.split())
        if not ok or not new or new == name:
            return
        counts = repository.events(self.catalog)
        other = next((e for e in counts if e.lower() == new.lower()
                      and e.lower() != name.lower()), None)
        if other and not self._ask(
                _("Rename event"), _("“{0}” already exists: merge “{1}” into it?").format(
                    other, name),
                _("The {0} photos of “{1}” join the {2} of “{3}”. No photo is deleted.")
                .format(counts.get(name, 0), name, counts.get(other, 0), other),
                [_("Merge")]):
            return
        self._close_viewer()
        progress, tick = self._progress(_("Moving photos…"), max(1, counts.get(name, 0)),
                                        _("Moving"))
        try:
            result = repository.rename_event(self.catalog, name, new, tick)
        except Exception as exc:
            dialogs.error(self, _("Rename event"), str(exc))
            return
        finally:
            self._finish(progress)
            self.event_box.setCurrentIndex(0)
            self.refresh_table()
            self.event_covers.refresh()
        if result["failed"]:
            dialogs.warn(self, _("Rename event"), "\n".join(
                [_("{0} photos could not be moved:").format(result["failed"]),
                 *result["errors"]]))
        self.status.setText(
            (_("“{0}” merged into “{1}”.") if result["merged"] else
             _("Event “{0}” renamed “{1}”.")).format(name, other or new))

    def recompute_tickets(self) -> None:
        self.events_from_tickets(recompute=True)

    def events_from_tickets(self, recompute: bool = False) -> None:
        """Gli eventi dai biglietti in PDF (tickets.py): le foto di quella sera prendono
        il nome dell'artista, la locandina diventa la copertina. I biglietti scelti si
        ricordano: *recompute* li rilegge tutti e rifà gli eventi dei biglietti."""
        if self._job_running() or not self._src():
            return
        window = prefs.get("window")
        known = [f for f in window.get("tickets_files", []) if Path(f).exists()]
        if recompute:
            files = known
            if not files:
                self.status.setText(_("No ticket chosen yet: use “Events from tickets…”."))
                return
        else:
            files, _filter = QFileDialog.getOpenFileNames(
                self, _("Choose the tickets"), window.get("tickets_folder", str(Path.home())),
                _("PDF tickets (*.pdf)"))
            if not files:
                return
            prefs.update("window", {**window, "tickets_folder": str(Path(files[0]).parent),
                                    "tickets_files": list(dict.fromkeys(known + files))})
        old = repository.events_from_source(self.catalog, repository.TICKET) if recompute else {}
        root = self._root()

        def work(catalog, tick):
            found, unreadable = [], []
            for n, path in enumerate(files):
                tick(n, len(files) + 1, Path(path).name)
                try:
                    found += tickets.read(Path(path))
                except Exception:
                    unreadable.append(Path(path).name)
            # Le locandine vanno nella cartella «Copertine eventi»: da lì ogni evento di
            # quella sera le prende come copertina, anche uno fatto in un altro modo.
            saved = 0
            for event in found:
                if event.get("poster") is not None:
                    event["poster_file"] = repository.save_poster(
                        catalog, event["start"], event["artist"], event["poster"])
                    saved += 1
            rows = catalog.rows(root, light=True)
            taken = {n for n, count in repository.events(catalog).items() if count}
            proposals = tickets.propose(found, rows, taken - set(old))
            return {"proposals": proposals, "found": len(found), "unreadable": unreadable,
                    "posters": saved,
                    "photos": {r["id"]: (r["src_path"], r["rotation"] or 0) for r in rows}}

        def finished(result, stopped, error) -> None:
            if error:
                dialogs.error(self, _("Tickets"), str(error))
                return
            if stopped or result is None:
                return
            if result["posters"]:
                self.event_covers.refresh()  # eventi già fatti di quelle sere
            if result["unreadable"]:
                dialogs.warn(self, _("Tickets"), "\n".join(
                    [_("These files could not be read:"), *result["unreadable"][:10]]))
            if not result["proposals"]:
                self.status.setText(
                    _("No ticket read in these files.") if not result["found"] else
                    _("{0} tickets read, but no photo with the camera date taken on those "
                      "evenings.").format(result["found"]))
                return
            dialog = SmartEventsDialog(
                result["proposals"], result["photos"], self, _("Events from tickets"),
                _("{0} tickets read; these have photos taken that evening (from an hour "
                  "before the start to three and a half hours after). The poster, when the ticket has "
                  "one, becomes the cover. Double-click a name to change it, untick the "
                  "ones you do not want.").format(result["found"]))
            if dialog.exec() != QDialog.DialogCode.Accepted:
                return
            chosen = dialog.chosen_proposals()
            self._apply_events([(name, p["ids"]) for name, p in chosen], repository.TICKET, old)
            for name, p in chosen:
                if p.get("poster_file") is not None:
                    repository.set_cover(self.catalog, name, file=p["poster_file"])
            self.event_covers.refresh()

        self._start_job(_("Reading the tickets…"), _("Tickets:"), work, finished)

    def _apply_events(self, chosen: list[tuple[str, list[int]]], source: str | None = None,
                      replace: dict[str, list[int]] | None = None) -> None:
        """Dà a ogni gruppo di foto il suo evento (e la cartella), con l'avanzamento.
        *source*: chi li ha fatti (per ricalcolarli); *replace*: gli eventi di prima, da
        ricalcolo, che si sciolgono (le loro foto non scelte tornano senza evento)."""
        replace = replace or {}
        kept = {i for _name, group in chosen for i in group}
        loose = [i for ids in replace.values() for i in ids if i not in kept]
        total = sum(len(group) for _name, group in chosen) + len(loose)
        self._close_viewer()
        progress, tick = self._progress(_("Moving photos…"), max(1, total), _("Moving"))
        changed = failed = 0
        errors: list[str] = []
        try:
            if loose:
                result = repository.set_event(self.catalog, loose, "", tick)
                failed += result["failed"]
                errors += result["errors"]
            for name, group in chosen:
                result = repository.set_event(self.catalog, group, name, tick)
                changed += result["changed"]
                failed += result["failed"]
                errors += result["errors"]
                if source:
                    repository.set_event_source(self.catalog, name, source)
            for name in set(replace) - {name for name, _group in chosen}:
                repository.delete_event(self.catalog, name)  # ormai senza foto: via dall'elenco
            repository.drop_empty_events(self.catalog)
        except Exception as exc:
            dialogs.error(self, _("Set event"), str(exc))
        finally:
            self._finish(progress)
            self.refresh_table()
        message = _("Events set: {0}, on {1} photos.").format(len(chosen), changed)
        if failed:
            message += _(" Errors: {0}.").format(failed)
            dialogs.warn(self, _("Events"), "\n".join(
                [_("{0} photos could not be moved:").format(failed), *errors[:5]]))
        self.status.setText(message)
