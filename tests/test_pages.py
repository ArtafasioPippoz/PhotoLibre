"""Le 9 pagine della barra e i comandi al loro posto.

    .venv/bin/python -m unittest tests.test_pages
"""
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from PySide6.QtWidgets import QApplication, QCheckBox, QPushButton  # noqa: E402

from photolibre import core, prefs  # noqa: E402
from photolibre.compare_dialog import CompareDialog  # noqa: E402
from PySide6.QtWidgets import QInputDialog, QLabel  # noqa: E402

APP = QApplication.instance() or QApplication([])

PAGES = ["folder", "copy", "ai", "twins", "people", "calendar", "filter", "wand", "undo"]


class Window:
    """Una finestra con le preferenze in un file temporaneo."""

    def __enter__(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.saved, prefs.PATH = prefs.PATH, Path(self.tmp.name) / "user.json"
        from photolibre import thumbs  # le miniature di prova non vanno nella cache vera
        self.saved_cache, thumbs.disk.folder = thumbs.disk.folder, Path(self.tmp.name) / "cache"
        from photolibre.app import MainWindow
        self.window = MainWindow()
        self.window.resize(1280, 720 - 60)
        self.window.show()
        APP.processEvents()
        return self.window

    def __exit__(self, *exc):
        self.window.close()
        prefs.PATH = self.saved
        from photolibre import thumbs
        thumbs.disk.folder = self.saved_cache
        self.tmp.cleanup()


def page_buttons(window, key: str) -> list[str]:
    page = window.sidebar.pages[key]
    return [b.text() for b in page.findChildren(QPushButton)]


class PagesTest(unittest.TestCase):
    def test_nine_pages_in_order_and_all_on_screen(self) -> None:
        with Window() as window:
            self.assertEqual(list(window.sidebar.buttons), PAGES)
            from photolibre.app import STEPS
            self.assertEqual([step[0] for step in STEPS], PAGES)
            from photolibre.nav_bar import NavigationBar
            self.assertIsInstance(window.sidebar, NavigationBar)  # la barra di ChartLibre
            last = window.sidebar.button("settings")  # Preferenze, in fondo
            bottom = last.mapTo(window, last.rect().bottomLeft()).y()
            self.assertLessEqual(bottom, window.height())

    def test_home_hides_the_panel_and_a_page_brings_it_back(self) -> None:
        with Window() as window:
            bar = window.sidebar
            self.assertTrue(bar.select("home"))  # la casetta, come in ChartLibre
            self.assertFalse(bar.panel_visible)
            self.assertTrue(bar.button("home").isChecked())
            bar.select("calendar")
            self.assertTrue(bar.panel_visible)
            self.assertFalse(bar.button("home").isChecked())

    def test_commands_on_their_page(self) -> None:
        with Window() as window:
            expect = {
                "folder": ["Export…", "Convert selected…"],
                "ai": ["Analyze and tag",
                       "Fix missing photos…", "Find faces",
                       "Re-check unassigned faces…",
                       # la rotazione, in fondo ad Analizza
                       "Check rotations", "Confirm suggestion", "Rotate 90°", "Leave as is"],
                "twins": ["Find duplicates", "Delete marked photos…"],
                "people": ["Discard person", "Review person", "Not this person"],
                "calendar": ["Set event…"],
                "undo": ["Undo last removal", "Restore a removal…"],
            }
            for key, texts in expect.items():
                found = page_buttons(window, key)
                for text in texts:
                    self.assertIn(text, found, key)
            every = [t for key in PAGES for t in page_buttons(window, key)]
            self.assertNotIn("People…", every)  # niente più finestra Persone
            self.assertNotIn("Find faces", page_buttons(window, "people"))  # è in Analizza
            ai = page_buttons(window, "ai")
            self.assertNotIn("Tag with AI", ai)  # unito ad «Analizza ed etichetta»
            self.assertLess(ai.index("Analyze and tag"), ai.index("Find faces"))
            self.assertEqual(ai.index("Re-check unassigned faces…"), ai.index("Find faces") + 1)
            # Pannello Persone semplificato: un campo per nome e unione, niente doppioni.
            people = page_buttons(window, "people")
            for gone in ("Name…", "Merge with…", "Dissolve", "Move to…", "Ignore",
                         "Re-check unassigned faces…"):
                self.assertNotIn(gone, people)
            self.assertTrue(window.sidebar.pages["people"].isAncestorOf(
                window.people_panel.name_box))
            self.assertNotIn("Remove proposed photos…", every)
            self.assertNotIn("Remove WhatsApp photos…", every)
            self.assertNotIn("rotate", window.sidebar.pages)  # niente pagina Rotazione
            self.assertIn(window.review_check, window.sidebar.pages["ai"].findChildren(QCheckBox))

    def test_data_deleting_commands_are_in_privacy(self) -> None:
        from photolibre import tagging
        from photolibre.preferences import PreferencesDialog
        with Window() as window:
            for key in PAGES:
                self.assertNotIn("Clear tags", page_buttons(window, key))
                self.assertNotIn("Delete face data…", page_buttons(window, key))
            current = {"appearance": prefs.get("appearance"), 
                       "guide": True, "quality": prefs.get("quality"),
                       "conversion": prefs.get("conversion"), "ai": tagging.load_settings()}
            dialog = PreferencesDialog(window, current, "privacy")
            asked = []
            dialog.delete_faces.connect(lambda: asked.append("faces"))
            dialog.clear_tags.connect(lambda: asked.append("tags"))
            dialog.clear_birthdays.connect(lambda: asked.append("birthdays"))
            for button in (dialog.delete_faces_btn, dialog.clear_tags_btn,
                           dialog.clear_birthdays_btn):
                self.assertTrue(button.property("danger"))
                button.click()
            self.assertEqual(asked, ["faces", "tags", "birthdays"])

    def test_removing_commands_are_red(self) -> None:
        # «Clear tags» e «Delete face data…» stanno in Preferenze > Privacy.
        # «Rimuovi selezionate» e «Rimuovi foto scartate» restano nella barra sopra le foto.
        red = {"Delete marked photos…"}
        with Window() as window:
            found = {b.text() for key in PAGES
                     for b in window.sidebar.pages[key].findChildren(QPushButton)
                     if b.property("danger")}
            self.assertEqual(found, red)
            from photolibre import themes
            for dark in (False, True):
                sheet = themes.stylesheet("automatic", dark)
                self.assertIn('QPushButton[danger="true"]', sheet)
                self.assertIn("#ff6961" if dark else "#d70015", sheet)


class AnalyzeTest(unittest.TestCase):
    def test_ai_tags_always_queued_after_analysis(self) -> None:
        with Window() as window:
            window._src = lambda: Path("/nowhere")
            window.catalog = object()
            import photolibre.app as app_module
            saved = app_module.core.missing_visual
            saved_outdated = app_module.core.count_outdated_quality
            app_module.core.missing_visual = lambda catalog, src: (5, 5)
            app_module.core.count_outdated_quality = lambda catalog, src: 0
            window._launch_analysis = lambda *args: setattr(window, "_job", object())
            try:
                window.analyze_images()
            finally:
                app_module.core.missing_visual = saved
                app_module.core.count_outdated_quality = saved_outdated
                window._job, window.catalog = None, None
            self.assertEqual([name for name, _start in window._queue], ["Tag with AI"])


class WhatsAppFilterTest(unittest.TestCase):
    def test_only_whatsapp_rows_shown(self) -> None:
        from PIL import Image
        from photolibre import repository
        with Window() as window, tempfile.TemporaryDirectory() as tmp:
            source = Path(tmp) / "camera"
            source.mkdir()
            for name, colour in (("IMG_0001.jpg", "blue"), ("IMG-20230101-WA0001.jpg", "red"),
                                 ("IMG-20230102-WA0002.jpg", "green")):
                Image.new("RGB", (40, 30), colour).save(source / name)
            self.assertTrue(window.open_repository(str(Path(tmp) / "Library"), create=True))
            repository.import_photos(window.catalog, source, "anno", "{n}", "anno")
            window.refresh_table()
            shown = lambda: sum(not window.table.isRowHidden(r)  # noqa: E731
                                for r in range(window.table.rowCount()))
            self.assertEqual(shown(), 3)
            window.whatsapp_check.setChecked(True)
            self.assertEqual(shown(), 2)
            self.assertIn("WhatsApp", window.filter_label.text())
            window.reset_filters()
            self.assertFalse(window.whatsapp_check.isChecked())
            self.assertEqual(shown(), 3)


class DuplicatesPageTest(unittest.TestCase):
    def test_thumbnails_keeper_and_delete(self) -> None:
        from PIL import Image
        from photolibre import repository
        with Window() as window, tempfile.TemporaryDirectory() as tmp:
            source = Path(tmp) / "camera"
            source.mkdir()
            for name, colour in (("A.jpg", "blue"), ("B.jpg", "red"), ("C.jpg", "green"),
                                 ("D.jpg", "white")):
                Image.new("RGB", (60, 40), colour).save(source / name)
            self.assertTrue(window.open_repository(str(Path(tmp) / "Library"), create=True))
            catalog = window.catalog
            repository.import_photos(catalog, source, "anno", "{n}", "anno")
            ids = {Path(r["origin_file"]).stem: r["id"] for r in catalog.conn.execute(
                "SELECT id, origin_file FROM photos")}
            catalog.set_duplicates(list(ids.values()), [
                (ids["A"], 1, "da tenere", True), (ids["B"], 1, "stessa immagine", False),
                (ids["C"], 1, "simile", False)])
            window.rm_similar_check.setChecked(False)
            window.sidebar.select("twins")
            APP.processEvents()
            view = window.dup_view
            self.assertIs(window.content.currentWidget(), view)
            self.assertFalse(window.preview_box.isVisible())  # le miniature bastano
            self.assertEqual(len(view.groups), 1)
            group = view.groups[0]
            self.assertTrue(group.body.isVisibleTo(view))  # i primi gruppi sono aperti
            self.assertEqual(group.header.width(), group.header.height())  # quadratino
            group.header.click()
            self.assertFalse(group.body.isVisibleTo(view))
            group.title.mousePressEvent(None)  # anche il titolo apre e chiude
            self.assertTrue(group.body.isVisibleTo(view))
            view.loader.wait()  # le miniature arrivano da un altro thread
            APP.processEvents()
            self.assertFalse(group.cards[0].image.pixmap().isNull())
            # B è una copia ritoccata, non identica: spuntata lo stesso (vale la casella).
            self.assertEqual(view.checked_ids(), [ids["B"]])
            window.rm_similar_check.setChecked(True)
            self.assertEqual(sorted(view.checked_ids()), sorted([ids["B"], ids["C"]]))
            self.assertIn("2 copies to delete", view.summary.text())

            # Tieni B: A diventa una copia, il catalogo lo sa
            card_b = next(c for c in view.groups[0].cards if c.row_id == ids["B"])
            card_b.keep.click()
            self.assertEqual(catalog.row(ids["B"])["dup_keep"], 1)
            self.assertEqual(catalog.row(ids["A"])["dup_keep"], 0)
            self.assertEqual(catalog.row(ids["C"])["dup_kind"], "simile")
            card_b = next(c for c in view.groups[0].cards if c.row_id == ids["B"])
            self.assertFalse(card_b.delete.isEnabled())
            # A, che era da tenere, ora è una copia come le altre: spuntata «Elimina».
            card_a = next(c for c in view.groups[0].cards if c.row_id == ids["A"])
            self.assertTrue(card_a.delete.isChecked())

            # Elimina solo A, tolta la spunta a C
            for card in view.groups[0].cards:
                card.delete.setChecked(card.row_id == ids["A"])
            window._ask = lambda *args: "Remove"
            window.remove_duplicates()
            left = {r["id"] for r in catalog.conn.execute("SELECT id FROM photos")}
            self.assertNotIn(ids["A"], left)
            self.assertTrue({ids["B"], ids["C"], ids["D"]} <= left)
            # Il gruppo resta con B e C: la spunta tolta a C non torna da sola.
            self.assertEqual([c.row_id for c in view.cards()], [ids["B"], ids["C"]])
            self.assertEqual(view.checked_ids(), [])
            view.mark_all.click()
            self.assertEqual(view.checked_ids(), [ids["C"]])  # mai quella da tenere
            self.assertIn("1", window.dup_note.text())
            view.unmark_all.click()
            self.assertEqual(view.checked_ids(), [])
            view.cards()[1].good = True  # votata Bella: non si spunta
            view.mark_all.click()
            self.assertEqual(view.checked_ids(), [])

            # Nessuna casella spuntata: si dice perché, niente sparisce.
            for card in view.cards():
                card.delete.setChecked(False)
            window.remove_duplicates()
            self.assertIn("ticked", window.status.text())

            window.sidebar.select("filter")
            self.assertIs(window.content.currentWidget(), window.table)
            self.assertTrue(window.preview_box.isVisible())  # con la tabella torna


class PeopleTest(unittest.TestCase):
    def test_threshold_and_recheck_ignored(self) -> None:
        import numpy as np
        from photolibre import core
        with Window() as window, tempfile.TemporaryDirectory() as tmp:
            # Anche nel pannello la soglia si salva subito, come nelle Preferenze.
            window.match_spin.setValue(40)
            self.assertEqual(prefs.get("faces")["match"], 40)
            window.match_spin.setValue(50)
            from photolibre import tagging
            from photolibre.preferences import PreferencesDialog
            before = {"appearance": prefs.get("appearance"), 
                      "guide": True, "quality": prefs.get("quality"),
                      "conversion": prefs.get("conversion"), "ai": tagging.load_settings(),
                      "cache": prefs.get("cache"), "editing": prefs.get("editing"),
                      "faces": dict(window.face_prefs)}
            dialog = PreferencesDialog(window, before, "people")
            self.assertEqual(dialog.match_spin.value(), 50)
            dialog.match_spin.setValue(45)
            dialog.detect_spin.setValue(60)
            self.assertEqual(dialog.min_face_spin.value(), 9)
            dialog.min_face_spin.setValue(5)
            after = dialog.values()
            self.assertEqual(after["faces"], {"match": 45, "detect": 60, "min_size": 5})
            window.apply_preferences(before, after)
            self.assertEqual(prefs.get("faces"), {"match": 45, "detect": 60, "min_size": 5})
            self.assertEqual((window.match_spin.value(), window.detect_spin.value(),
                              window.min_face_spin.value()), (45, 60, 5))
            window.match_spin.setValue(40)  # dal pannello: salvata anche lei
            self.assertEqual(prefs.get("faces")["match"], 40)
            catalog = core.Catalog(Path(tmp) / "c.sqlite")
            rng = np.random.default_rng(1)
            base = rng.normal(size=128).astype(np.float32)
            base /= np.linalg.norm(base)

            def near(amount: float) -> bytes:
                v = base + amount * rng.normal(size=128).astype(np.float32)
                return (v / np.linalg.norm(v)).astype(np.float32).tobytes()

            anna = catalog.add_person("Anna")
            for photo in range(3):
                catalog.conn.execute(
                    "INSERT INTO faces (photo_id, score, side, vector, person_id, confirmed) "
                    "VALUES (?, 0.9, 80, ?, ?, 1)", (photo, near(0.02), anna))
            # un volto difficile (somiglianza circa 0,45) e uno ignorato
            other = rng.normal(size=128).astype(np.float32)
            other -= (other @ base) * base
            other /= np.linalg.norm(other)
            hard = (0.45 * base + np.sqrt(1 - 0.45 ** 2) * other).astype(np.float32).tobytes()
            catalog.conn.execute("INSERT INTO faces (photo_id, score, side, vector) "
                                 "VALUES (10, 0.75, 30, ?)", (hard,))
            catalog.conn.execute("INSERT INTO faces (photo_id, score, side, vector, ignored) "
                                 "VALUES (11, 0.9, 80, ?, 1)", (near(0.02),))
            catalog.conn.commit()
            similarity = float(np.frombuffer(hard, np.float32) @ base)
            self.assertTrue(0.40 < similarity < 0.50, similarity)
            self.assertEqual(core.face_counts(catalog), (1, 1))
            self.assertEqual(core.group_faces(catalog)[0], 0)  # 50 %: non riconosciuto
            self.assertEqual(core.recheck_faces(catalog, 0.40, False)[3], 1)
            self.assertEqual(core.recheck_faces(catalog, 0.40, True)[3], 2)  # più l'ignorato
            self.assertEqual(core.face_counts(catalog), (0, 0))
            catalog.close()


class ReviewPersonTest(unittest.TestCase):
    """«Rivedi persona»: con un nome seleziona chi non somiglia più; senza nome sposta
    i volti trovati e lascia gli altri."""

    def test_named_and_unnamed(self) -> None:
        import numpy as np
        from PIL import Image
        from photolibre import core, repository
        with tempfile.TemporaryDirectory() as tmp:
            source = Path(tmp) / "camera"
            source.mkdir()
            for n in range(1, 10):
                Image.new("RGB", (40, 30), (n * 25, 0, 0)).save(source / f"P{n}.jpg")
            catalog = repository.open_repository(Path(tmp) / "Library")
            repository.import_photos(catalog, source, "anno", "{n}", "anno")
            photo = {int(Path(r["origin_file"]).stem[1:]): r["id"] for r in catalog.conn.execute(
                "SELECT id, origin_file FROM photos")}

            def unit(axis: int) -> bytes:
                vector = np.zeros(128, np.float32)
                vector[axis] = 1
                return vector.tobytes()

            def face(n: int, axis: int, person: int, confirmed: int) -> int:
                return catalog.conn.execute(
                    "INSERT INTO faces (photo_id, score, side, vector, person_id, confirmed) "
                    "VALUES (?, 0.9, 80, ?, ?, ?)", (photo[n], unit(axis), person, confirmed)
                ).lastrowid

            anna, bruno = catalog.add_person("Anna"), catalog.add_person("Bruno")
            for n in (1, 2, 3):
                face(n, 0, anna, 1)
            stray = face(4, 1, anna, 0)          # in Anna, ma non le somiglia
            for n in (5, 6, 7):
                face(n, 2, bruno, 1)
            group = catalog.add_person(None)
            looks_like_anna = face(8, 0, group, 0)
            nobody = face(9, 3, group, 0)
            catalog.conn.commit()

            result = core.review_person(catalog, anna, 0.5)
            self.assertEqual(result["weak"], [stray])
            self.assertEqual(core.review_person(catalog, bruno, 0.5)["weak"], [])

            result = core.review_person(catalog, group, 0.5)
            self.assertEqual(result["moved"], {anna: 1})
            self.assertEqual(result["left"], [nobody])
            owner = {r["id"]: r["person_id"] for r in catalog.conn.execute(
                "SELECT id, person_id FROM faces")}
            self.assertEqual(owner[looks_like_anna], anna)
            self.assertEqual(owner[nobody], group)
            catalog.close()


class RedetectFacesTest(unittest.TestCase):
    """«Ricontrolla i volti» e «Rivedi persona» (gruppo senza nome) cercano di nuovo i volti
    con le impostazioni attuali: un volto ora troppo piccolo sparisce, se non ha un nome."""

    def test_new_minimum_size_applies_and_names_stay(self) -> None:
        import numpy as np
        from PIL import Image
        from photolibre import core, faces, repository
        with tempfile.TemporaryDirectory() as tmp:
            source = Path(tmp) / "camera"
            source.mkdir()
            Image.new("RGB", (100, 100), (90, 0, 0)).save(source / "P1.jpg")
            catalog = repository.open_repository(Path(tmp) / "Library")
            repository.import_photos(catalog, source, "anno", "{n}", "anno")
            row = catalog.conn.execute("SELECT * FROM photos").fetchone()
            state = f"{row['size_bytes']}:{row['rotation'] or 0}"
            catalog.conn.execute("UPDATE photos SET faces_state=? WHERE id=?", (state, row["id"]))
            vector = np.ones(128, np.float32) / np.sqrt(128)
            # tre volti: grande senza persona, piccolo senza persona, piccolo con nome
            boxes = {"big": (0.1, 0.1, 0.3, 0.3), "small": (0.6, 0.1, 0.05, 0.05),
                     "anna": (0.6, 0.6, 0.05, 0.05)}
            anna = catalog.add_person("Anna")
            for key, (x, y, w, h) in boxes.items():
                catalog.conn.execute(
                    "INSERT INTO faces (photo_id, x, y, w, h, score, side, vector, person_id, "
                    "confirmed) VALUES (?,?,?,?,?,0.9,?,?,?,?)",
                    (row["id"], x, y, w, h, w * 100, vector.tobytes(),
                     anna if key == "anna" else None, 1 if key == "anna" else 0))
            catalog.conn.commit()

            def find(image):  # il rilevatore finto: rispetta la dimensione minima di adesso
                return [faces.Face((x, y, w, h), 0.9, w * 100, vector)
                        for x, y, w, h in boxes.values() if w * 100 >= faces.MIN_PERCENT]

            saved = faces.MIN_PERCENT
            try:
                faces.set_min_percent(9)
                with mock.patch.object(faces, "find", find), \
                        mock.patch.object(faces, "_load", lambda: None):
                    done, found, failed, _assigned, _groups = core.recheck_faces(
                        catalog, 0.4, False)
            finally:
                faces.set_min_percent(saved)
            self.assertEqual((done, found, failed), (1, 1, 0))
            left = catalog.conn.execute(
                "SELECT w, person_id FROM faces WHERE photo_id=? ORDER BY w", (row["id"],)
            ).fetchall()
            # il piccolo senza persona è sparito; Anna resta, anche se ora è troppo piccola
            self.assertEqual([(round(r["w"], 2), r["person_id"]) for r in left],
                             [(0.05, anna), (0.3, None)])
            catalog.close()


class PeoplePanelTest(unittest.TestCase):
    def test_list_filters_view_and_corrections(self) -> None:
        import numpy as np
        from photolibre.people_panel import ROLE
        with Window() as window, tempfile.TemporaryDirectory() as tmp:
            from PIL import Image
            from photolibre import repository
            source = Path(tmp) / "camera"
            source.mkdir()
            for n in range(1, 8):
                Image.new("RGB", (40, 30), (n * 30, 0, 0)).save(source / f"P{n}.jpg")
            self.assertTrue(window.open_repository(str(Path(tmp) / "Library"), create=True))
            catalog = window.catalog
            repository.import_photos(catalog, source, "anno", "{n}", "anno")
            photo = {int(Path(r["origin_file"]).stem[1:]): r["id"] for r in catalog.conn.execute(
                "SELECT id, origin_file FROM photos")}
            vector = np.ones(128, np.float32).tobytes()

            def faces(person, photos) -> None:
                for n in photos:
                    catalog.conn.execute(
                        "INSERT INTO faces (photo_id, score, side, vector, person_id) "
                        "VALUES (?, 0.9, 80, ?, ?)", (photo[n], vector, person))

            anna, bruno = catalog.add_person("Anna"), catalog.add_person("Bruno")
            faces(anna, [1, 2])
            faces(bruno, [3, 4, 5])
            unknown = catalog.conn.execute("INSERT INTO people (name) VALUES (NULL)").lastrowid
            faces(unknown, [6, 7])
            catalog.conn.commit()
            covers = catalog.person_covers()
            for person in catalog.people():  # una query: stessi numeri e stesso primo volto
                found = catalog.person_faces(person["id"])
                self.assertEqual(covers[person["id"]], (found[0]["thumb"], person["photos"]))
            self.assertEqual(set(catalog.person_covers([photo[1], photo[6]])), {anna, unknown})
            window.refresh_table()
            window.sidebar.select("people")
            APP.processEvents()
            people = window.people_panel
            self.assertIs(people.people.window(), window)  # nel pannello, non in una finestra
            # Solo l'elenco: la vista mostra tutte le foto finché non si sceglie qualcuno.
            self.assertIsNone(people.current_person())
            self.assertEqual(len(window.visible_ids()), 7)
            people.sort_box.setCurrentIndex(people.sort_box.findData("name"))
            self.assertEqual(prefs.get("window")["people_sort"], "name")
            ids = [people.people.item(i).data(ROLE) for i in range(people.people.count())]
            self.assertEqual(ids, [anna, bruno, unknown])
            people.sort_box.setCurrentIndex(people.sort_box.findData("photos"))
            ids = [people.people.item(i).data(ROLE) for i in range(people.people.count())]
            self.assertEqual(ids, [bruno, anna, unknown])
            self.assertIn("3", people.people.item(0).text())  # il conteggio delle foto
            self.assertNotIn("[", people.people.item(0).text())  # niente numeri a vista
            self.assertEqual([b.text() for b in people.quick], ["Bruno", "Anna"])
            self.assertIn("1", people.quick[0].toolTip())  # il tasto resta nel suggerimento

            # Il focus sull'elenco non sceglie nessuno: Qt rende corrente la prima riga
            # senza evidenziarla, e la vista non deve filtrarsi su di lei.
            people.people.setFocus()
            APP.processEvents()
            self.assertIsNone(people.current_person())
            self.assertEqual(len(window.visible_ids()), 7)
            # Un clic su una persona: tabella, mosaico e foto singola mostrano solo lei,
            # anche passando da una vista all'altra e da una persona all'altra.
            from PySide6.QtCore import Qt
            from PySide6.QtTest import QTest
            from photolibre.gallery import ID

            def click(row: int) -> None:
                rect = people.people.visualItemRect(people.people.item(row))
                QTest.mouseClick(people.people.viewport(), Qt.MouseButton.LeftButton,
                                 pos=rect.center())
                APP.processEvents()

            def shown_in(mode: str) -> set[int]:
                if mode == "mosaic":
                    return {window.mosaic.item(i).data(ID)
                            for i in range(window.mosaic.count())}
                if mode == "single":  # la foto mostrata e quelle a cui si passa
                    first = window.photos.photo_id(window._current_row())
                    return {first, *window.visible_ids()}
                return set(window.visible_ids())

            of_bruno, of_anna = {photo[3], photo[4], photo[5]}, {photo[1], photo[2]}
            for mode in ("table", "mosaic", "single"):
                window.set_view(mode)
                click(0)
                self.assertEqual(people.current_person(), bruno)
                self.assertIs(window.content.currentWidget(),
                              {"table": window.table, "mosaic": window.mosaic,
                               "single": window.single}[mode])
                self.assertEqual(shown_in(mode), of_bruno, mode)
                if mode == "single":
                    self.assertIn(window.single.name.text(), {"003.jpg", "004.jpg", "005.jpg"})
                click(1)
                self.assertEqual(shown_in(mode), of_anna, mode)
                window.sidebar.select("folder")  # uscendo da Persone il filtro si toglie
                APP.processEvents()
                self.assertIsNone(window.person_box.currentData())
                self.assertEqual(len(window.visible_ids()), 7)
                window.sidebar.select("people")
                APP.processEvents()
                self.assertIsNone(people.current_person())
                click(1)
                self.assertEqual(shown_in(mode), of_anna, mode)
                people.all_btn.click()
                self.assertIsNone(window.person_box.currentData())
                self.assertEqual(len(window.visible_ids()), 7)
            click(0)
            for mode in ("mosaic", "single", "table"):  # la persona resta cambiando vista
                window.set_view(mode)
                self.assertEqual(shown_in(mode), of_bruno, mode)
            people.all_btn.click()
            window.set_view("table")
            # Il filtro scelto nella pagina Filtri si vede anche nell'elenco.
            window.person_box.setCurrentIndex(window.person_box.findData(anna))
            self.assertEqual(people.current_person(), anna)
            window.reset_filters()
            self.assertIsNone(people.current_person())

            # Il gruppo senza nome, nessuna foto scelta: si sposta tutto con la barra.
            people.people.setCurrentRow(2)
            self.assertEqual(people.current_person(), unknown)
            window.table.clearSelection()
            people._buttons()
            self.assertTrue(people.quick[1].isEnabled())
            people.quick[1].click()
            self.assertEqual(len(catalog.person_faces(anna)), 4)
            self.assertNotIn(unknown, [p["id"] for p in catalog.people()])
            self.assertIsNone(people.current_person())  # il gruppo non c'è più
            self.assertEqual([b.text() for b in people.quick], ["Anna", "Bruno"])

            # Bruno, con nome: si correggono i volti delle foto scelte nella vista.
            window.person_box.setCurrentIndex(window.person_box.findData(bruno))
            window.table.clearSelection()
            people._buttons()
            self.assertFalse(people.quick[0].isEnabled())
            self.assertFalse(people.reject_btn.isEnabled())
            window.select_photos({photo[3]})
            self.assertEqual(window.selected_ids(), [photo[3]])
            self.assertTrue(people.quick[0].isEnabled())
            self.assertFalse(people.quick[1].isEnabled())  # è lui
            window.table.setFocus()
            people._quick_key(0)
            self.assertEqual(len(catalog.person_faces(bruno)), 2)
            self.assertEqual(len(catalog.person_faces(anna)), 5)
            self.assertEqual(people.current_person(), bruno)  # resta sulla persona
            self.assertEqual(set(window.visible_ids()), {photo[4], photo[5]})
            window.select_photos({photo[4]})
            people.reject_btn.click()  # Non è questa persona
            self.assertEqual([f["photo_id"] for f in catalog.person_faces(bruno)], [photo[5]])
            self.assertEqual(window.visible_ids(), [photo[5]])

            # Scartare e recuperare: le scartate si vedono a parte, e filtrano la vista.
            people.discard_btn.click()  # nessuna domanda
            self.assertNotIn(bruno, [p["id"] for p in catalog.people()])
            people.show_discarded.setChecked(True)
            self.assertEqual(people.people.count(), 1)
            self.assertEqual(people.discard_btn.text(), "Restore person")
            people.people.setCurrentRow(0)
            self.assertEqual(window.visible_ids(), [photo[5]])
            self.assertFalse(people.name_box.isEnabled())
            people.discard_btn.click()
            self.assertIn(bruno, [p["id"] for p in catalog.people()])
            self.assertEqual(len(window.visible_ids()), 7)
            people.show_discarded.setChecked(False)

            # Dare un nome: si scrive nel campo e si preme Invio, la persona resta scelta.
            people.people.setCurrentRow(
                next(i for i in range(people.people.count())
                     if people.people.item(i).data(ROLE) == bruno))
            self.assertEqual(people.name_box.currentText(), "Bruno")
            self.assertEqual([people.name_box.itemText(i)
                              for i in range(people.name_box.count())], ["Anna", "Bruno"])
            people.name_box.setEditText("Bruno Rossi")
            people.name_box.lineEdit().returnPressed.emit()
            self.assertEqual(people.current_person(), bruno)
            self.assertTrue(people.people.currentItem().text().startswith("Bruno Rossi"))
            self.assertEqual(people.name_box.currentText(), "Bruno Rossi")
            # Un nome già usato unisce: Bruno Rossi finisce in Anna.
            people.name_box.setEditText("anna")
            people.name_box.completer().setCompletionPrefix("ann")
            self.assertEqual(people.name_box.completer().currentCompletion(), "Anna")
            people.name_box.setEditText("Anna")
            people.name_box.lineEdit().returnPressed.emit()
            self.assertEqual(people.current_person(), anna)
            self.assertNotIn(bruno, [p["id"] for p in catalog.people()])
            self.assertEqual(len(window.visible_ids()), len(
                {f["photo_id"] for f in catalog.person_faces(anna)}))
            # Un nome lungo non allarga il pannello (campo e pulsanti «Sposta a»).
            people.name_box.setEditText("Anna Maria Giovanna Bellandini Castelfranchi")
            people.name_box.lineEdit().returnPressed.emit()
            APP.processEvents()
            from PySide6.QtWidgets import QScrollArea
            scroll = window.sidebar.pages["people"].findChild(QScrollArea)
            self.assertEqual(scroll.horizontalScrollBar().maximum(), 0)
            self.assertTrue(people.quick[0].text().endswith("…"))
            # Le soglie stanno nel pannello.
            page = window.sidebar.pages["people"]
            self.assertTrue(page.isAncestorOf(window.match_spin))
            self.assertTrue(page.isAncestorOf(window.detect_spin))


    def test_mosaic_marks_the_faces_of_the_chosen_person(self) -> None:
        import numpy as np
        from PIL import Image
        from PySide6.QtGui import QColor, QPixmap
        from PySide6.QtTest import QTest
        from photolibre import repository
        from photolibre.gallery import FACE_COLOUR, ID, INFO
        from photolibre.people_panel import ROLE
        with Window() as window, tempfile.TemporaryDirectory() as tmp:
            source = Path(tmp) / "camera"
            source.mkdir()
            for n in range(1, 4):  # foto grigie: il verde si vede solo dove c'è il riquadro
                Image.new("RGB", (200, 100), (120 + 10 * n,) * 3).save(source / f"P{n}.jpg")
            self.assertTrue(window.open_repository(str(Path(tmp) / "Library"), create=True))
            catalog = window.catalog
            repository.import_photos(catalog, source, "anno", "{n}", "anno")
            photo = {int(Path(r["origin_file"]).stem[1:]): r["id"] for r in catalog.conn.execute(
                "SELECT id, origin_file FROM photos")}
            vector = np.ones(128, np.float32).tobytes()
            anna, bruno = catalog.add_person("Anna"), catalog.add_person("Bruno")
            for n, person, box in ((1, anna, (0.1, 0.2, 0.3, 0.6)),
                                   (1, bruno, (0.6, 0.2, 0.3, 0.6)),
                                   (2, anna, (0.5, 0.1, 0.2, 0.4)),
                                   (3, bruno, (0.1, 0.1, 0.2, 0.4))):
                catalog.conn.execute(
                    "INSERT INTO faces (photo_id, x, y, w, h, score, side, vector, person_id) "
                    "VALUES (?, ?, ?, ?, ?, 0.9, 80, ?, ?)", (photo[n], *box, vector, person))
            catalog.conn.execute("UPDATE photos SET faces_state = size_bytes || ':0'")
            catalog.conn.commit()
            window.refresh_table()
            window.sidebar.select("people")
            window.set_view("mosaic")
            people = window.people_panel
            row = next(i for i in range(people.people.count())
                       if people.people.item(i).data(ROLE) == anna)
            people.people.setCurrentRow(row)
            APP.processEvents()
            cells = {window.mosaic.item(i).data(ID): window.mosaic.item(i).data(INFO)
                     for i in range(window.mosaic.count())}
            # Solo le foto di Anna, e in ognuna solo il riquadro del suo volto.
            self.assertEqual(set(cells), {photo[1], photo[2]})
            self.assertEqual(cells[photo[1]]["faces"], [(0.1, 0.2, 0.3, 0.6)])
            self.assertEqual(cells[photo[2]]["faces"], [(0.5, 0.1, 0.2, 0.4)])
            # Disegnato: verde sul bordo sinistro del riquadro di Anna, non su quello di Bruno.
            item = next(window.mosaic.item(i) for i in range(window.mosaic.count())
                        if window.mosaic.item(i).data(ID) == photo[1])
            for _ in range(100):  # la miniatura arriva in secondo piano
                APP.processEvents()
                if item.icon().cacheKey() != window.mosaic._blank.cacheKey():
                    break
                QTest.qWait(20)
            image = window.mosaic.viewport().grab().toImage()
            cell = window.mosaic.visualItemRect(item)
            ratio = image.devicePixelRatio()

            def greens(x_from: float) -> int:
                """Pixel verdi nella colonna verticale a x_from (frazione della foto)."""
                # la miniatura (2:1) è centrata nel quadrato in alto nella cella
                left = cell.left() + 2 + (cell.width() - 4 - 140) // 2
                top = cell.top() + 2 + 6 - 2 + (140 - 70) // 2
                x = left + round(x_from * 140)
                count = 0
                for y in range(top, top + 70):
                    colour = QColor(image.pixel(round(x * ratio), round(y * ratio)))
                    if colour.green() > 150 and colour.red() < 120:
                        count += 1
                return count

            self.assertGreater(greens(0.1), 10)   # il volto di Anna
            self.assertEqual(greens(0.6), 0)      # quello di Bruno no
            self.assertEqual(FACE_COLOUR.green(), 209)
            # Anche nell'anteprima della tabella e nella foto singola.
            def column_greens(image, x_from: float) -> int:
                x = min(round(x_from * image.width()), image.width() - 1)
                return sum(1 for y in range(image.height())
                           if (c := QColor(image.pixel(x, y))).green() > 150 and c.red() < 120)

            def arrived(get) -> object:
                for _ in range(100):
                    APP.processEvents()
                    pixmap = get()
                    if pixmap is not None and not pixmap.isNull():
                        return pixmap.toImage()
                    QTest.qWait(20)
                self.fail("la foto non è arrivata")

            for mode, get in (("table", lambda: window.preview.pixmap()),
                              ("single", lambda: window.single._pixmap)):
                window.set_view(mode)
                window.select_photos({photo[1]})
                window.preview.setPixmap(QPixmap())
                window.single._pixmap = QPixmap()
                window.show_preview()
                image = arrived(get)
                self.assertGreater(column_greens(image, 0.1), 5, mode)  # Anna
                self.assertEqual(column_greens(image, 0.6), 0, mode)    # Bruno no
            # Il ritaglio sposta il riquadro con la foto: tenuta la metà destra, il volto
            # di Bruno (0.6-0.9) va a 0.2-0.8.
            catalog.conn.execute("UPDATE photos SET edits=? WHERE id=?",
                                 ('{"crop": [0.5, 0, 1, 1]}', photo[1]))
            catalog.conn.commit()
            window.refresh_table()
            window.person_box.setCurrentIndex(window.person_box.findData(bruno))
            window.set_view("single")
            window.select_photos({photo[1]})
            window.single._pixmap = QPixmap()
            window.show_preview()
            image = arrived(lambda: window.single._pixmap)
            self.assertGreater(column_greens(image, 0.2), 5)  # il lato sinistro di Bruno
            self.assertEqual(column_greens(image, 0.9), 0)    # oltre il suo lato destro (0.8)
            window.person_box.setCurrentIndex(window.person_box.findData(anna))
            window.set_view("mosaic")
            # Con una rotazione proposta la miniatura è girata: niente riquadri sbagliati.
            catalog.conn.execute("UPDATE photos SET rot_suggested=90, rot_confidence=0.9 "
                                 "WHERE id=?", (photo[2],))
            catalog.conn.commit()
            window.refresh_table()
            APP.processEvents()
            cells = {window.mosaic.item(i).data(ID): window.mosaic.item(i).data(INFO)
                     for i in range(window.mosaic.count())}
            self.assertNotIn("faces", cells[photo[2]])
            self.assertIn("faces", cells[photo[1]])
            # Senza persona scelta, nessun riquadro.
            people.all_btn.click()
            self.assertFalse(any("faces" in window.mosaic.item(i).data(INFO)
                                 for i in range(window.mosaic.count())))


class EventsTest(unittest.TestCase):
    def test_names_without_dates(self) -> None:
        from photolibre.repository import event_from_folder
        for folder, event in (("2023-08 Vacanze Sardegna", "Vacanze Sardegna"),
                              ("Natale_2021", "Natale"), ("20230812_Matrimonio", "Matrimonio"),
                              ("12.08.2023 - Compleanno", "Compleanno"),
                              ("Gita (2018-05-01)", "Gita"), ("DCIM", ""), ("100APPLE", ""),
                              ("2019", ""), ("WhatsApp Images", "")):
            self.assertEqual(event_from_folder(folder), event, folder)


class EnhanceTest(unittest.TestCase):
    def _library(self, window, tmp: str):
        from PIL import Image
        from photolibre import repository
        source = Path(tmp) / "camera"
        source.mkdir()
        frames = [Image.new("RGB", (50, 40), c) for c in ("red", "green", "blue")]
        frames[0].save(source / "BURST.tif", save_all=True, append_images=frames[1:])
        Image.new("RGB", (50, 40), "white").save(source / "single.jpg")
        self.assertTrue(window.open_repository(str(Path(tmp) / "Library"), create=True))
        repository.import_photos(window.catalog, source, "anno", "{n}", "anno")
        return {Path(r["origin_file"]).stem: r["id"] for r in window.catalog.conn.execute(
            "SELECT id, origin_file FROM photos")}

    def test_extract_multiple_images_into_library(self) -> None:
        from photolibre import repository
        with Window() as window, tempfile.TemporaryDirectory() as tmp:
            ids = self._library(window, tmp)
            catalog = window.catalog
            catalog.conn.execute("UPDATE photos SET event='Gita' WHERE id=?", (ids["BURST"],))
            catalog.conn.commit()
            result = repository.extract_into_library(catalog, list(ids.values()))
            self.assertEqual((result["files"], result["extracted"]), (1, 2))
            rows = catalog.conn.execute(
                "SELECT file_name, event FROM photos WHERE file_name LIKE '%\\_%.jpg' "
                "ESCAPE '\\'").fetchall()
            self.assertEqual(len(rows), 2)
            self.assertTrue(all(r["event"] == "Gita" for r in rows))
            again = repository.extract_into_library(catalog, list(ids.values()))
            self.assertEqual((again["extracted"], again["skipped"]), (0, 1))

    def test_upscale_pipeline_with_a_small_network(self) -> None:
        from PIL import Image
        from photolibre import repository, upscale
        with Window() as window, tempfile.TemporaryDirectory() as tmp:
            ids = self._library(window, tmp)
            saved = upscale._net
            upscale._net = upscale._build()(nf=8, blocks=1).eval()  # pesi a caso: solo il giro
            try:
                result = repository.upscale_into_library(window.catalog, [ids["single"]], 2)
            finally:
                upscale._net = saved
            self.assertEqual(result["done"], 1)
            row = window.catalog.conn.execute(
                "SELECT * FROM photos WHERE file_name LIKE '%_x2.jpg'").fetchone()
            with Image.open(row["src_path"]) as im:
                self.assertEqual(im.size, (100, 80))
            self.assertEqual((row["width"], row["height"]), (100, 80))

    def test_straighten_finds_the_tilt(self) -> None:
        from PIL import Image, ImageDraw
        from photolibre import tools
        image = Image.new("RGB", (800, 600), "white")
        draw = ImageDraw.Draw(image)
        for y in range(100, 600, 100):  # righe orizzontali, poi la foto si inclina
            draw.line((40, y, 760, y), fill="black", width=4)
        tilted = image.rotate(4, resample=Image.Resampling.BICUBIC, fillcolor="white")
        self.assertAlmostEqual(tools.tilt(tilted), 4, delta=0.5)
        self.assertAlmostEqual(tools.tilt(tools.straighten(tilted)) or 0, 0, delta=0.5)
        with self.assertRaises(tools.NothingToDo):
            tools.straighten(image)
        # Anche molto storta: fino a 30 gradi, e il cursore arriva a ±30°.
        steep = image.rotate(-25, resample=Image.Resampling.BICUBIC, fillcolor="white")
        self.assertAlmostEqual(tools.tilt(steep), -25, delta=0.5)
        from photolibre import adjust
        self.assertEqual(adjust.SLIDERS["straighten"][1:], (-300, 300))

    def test_straighten_with_converging_verticals(self) -> None:
        import math
        from PIL import Image, ImageDraw
        from photolibre import tools
        image = Image.new("RGB", (900, 700), "white")
        draw = ImageDraw.Draw(image)
        # Palazzi ai due lati di una strada: ogni verticale pende un po' di più della
        # precedente; la foto in più è storta di 12 gradi.
        for n, x in enumerate(range(120, 800, 130)):
            lean = math.tan(math.radians(12 + (n - 2.5) * 1.6))
            draw.line((x + 200 * lean, 150, x - 200 * lean, 550), fill="black", width=4)
        self.assertAlmostEqual(tools.tilt(image), -12, delta=1)  # pende in senso orario

    def test_perspective_makes_verticals_parallel(self) -> None:
        import cv2
        import numpy as np
        from PIL import Image, ImageDraw
        from photolibre import tools
        width, height = 800, 600
        image = Image.new("RGB", (width, height), "white")
        draw = ImageDraw.Draw(image)
        for x in range(100, 800, 120):  # un palazzo: verticali e qualche piano
            draw.line((x, 20, x, 580), fill="black", width=4)
        # fotografato dal basso: in alto le verticali si stringono (a = 0,8)
        a = 0.8
        src = np.float32([[0, 0], [width, 0], [width, height], [0, height]])
        dst = np.float32([[(1 - a) / 2 * width, 0], [(1 + a) / 2 * width, 0],
                          [width, height], [0, height]])
        matrix = cv2.getPerspectiveTransform(src, dst)
        tilted = Image.fromarray(cv2.warpPerspective(
            np.asarray(image), matrix, (width, height), borderValue=(255, 255, 255)))
        found = tools.keystone(tilted)
        self.assertIsNotNone(found)
        self.assertAlmostEqual(found[0], a, delta=0.03)
        fixed = tools.perspective(tilted)
        again = tools.keystone(fixed)
        self.assertAlmostEqual(again[0], 1, delta=0.03)
        with self.assertRaises(tools.NothingToDo):
            tools.perspective(image)

    def test_geometry_three_axes(self) -> None:
        import cv2
        import numpy as np
        from PIL import Image, ImageDraw
        from photolibre import tools
        width, height = 800, 600
        image = Image.new("RGB", (width, height), "white")
        draw = ImageDraw.Draw(image)
        for x in range(100, 800, 120):
            draw.line((x, 20, x, 580), fill="black", width=4)
        a = 0.8
        src = np.float32([[0, 0], [width, 0], [width, height], [0, height]])
        dst = np.float32([[(1 - a) / 2 * width, 0], [(1 + a) / 2 * width, 0],
                          [width, height], [0, height]])
        tilted = Image.fromarray(cv2.warpPerspective(
            np.asarray(image), cv2.getPerspectiveTransform(src, dst), (width, height),
            borderValue=(255, 255, 255)))
        roll, pitch, yaw = tools.auto_geometry(tilted)
        self.assertNotEqual(pitch, 0)
        fixed = tools.geometry(tilted, roll, pitch, yaw)
        self.assertAlmostEqual(tools.keystone(fixed)[0], 1, delta=0.03)
        self.assertLessEqual(fixed.width, width)
        self.assertAlmostEqual(fixed.width / fixed.height, width / height, delta=0.02)
        self.assertEqual(tools.geometry(image, 5, -10, 12, crop=False).size, (width, height))
        rotated = image.rotate(4, resample=Image.Resampling.BICUBIC, fillcolor="white")
        self.assertAlmostEqual(tools.tilt(tools.geometry(rotated, -4, 0, 0)) or 0, 0,
                               delta=0.5)

    def test_geometry_dialog_saves_new_photos(self) -> None:
        import time
        from unittest import mock
        from PySide6.QtWidgets import QDialog
        from photolibre import geometry_dialog
        with Window() as window, tempfile.TemporaryDirectory() as tmp:
            ids = self._library(window, tmp)
            photos = [(window.catalog.row(i)["src_path"], 0) for i in ids.values()]
            dialog = geometry_dialog.GeometryDialog(photos)
            self.assertFalse(dialog.save.isEnabled())
            self.assertIn("2", dialog.save.text())
            self.assertFalse(dialog.previous.isEnabled())
            dialog.next.click()
            self.assertEqual(dialog.index, 1)
            self.assertFalse(dialog.next.isEnabled())
            dialog.spins["yaw"].setValue(8)
            self.assertEqual(dialog.sliders["yaw"].value(), 80)
            dialog.sliders["roll"].setValue(-25)
            self.assertEqual(dialog.values(), (-2.5, 0.0, 8.0))
            dialog._render()
            self.assertTrue(dialog.save.isEnabled())
            size = dialog.sizeHint()
            self.assertLessEqual(size.width(), 1280)
            self.assertLessEqual(size.height(), 680)
            self.assertIn("Rotate and perspective…", page_buttons(window, "wand"))
            window.refresh_table()
            window._select_ids(set(ids.values()))
            compared = []
            with mock.patch.object(geometry_dialog.GeometryDialog, "exec",
                                   return_value=QDialog.DialogCode.Accepted), \
                    mock.patch.object(geometry_dialog.GeometryDialog, "values",
                                      return_value=(3.0, 0.0, 0.0)), \
                    mock.patch.object(CompareDialog, "exec",
                                      lambda dialog: compared.append(len(dialog.pairs))):
                window.adjust_geometry()
                deadline = time.time() + 20
                while window._job_running() and time.time() < deadline:
                    APP.processEvents()
                    time.sleep(0.01)
                APP.processEvents()
            new = [r["id"] for r in window.catalog.conn.execute(
                "SELECT id FROM photos WHERE file_name LIKE '%_adjusted.jpg'")]
            self.assertEqual(len(new), 2)
            self.assertEqual(compared, [2])
            self.assertEqual(set(window.selected_ids()), set(ids.values()) | set(new))

    def test_geometry_starts_from_current_photo(self) -> None:
        """Ruota e prospettiva mostra per prima la foto corrente, non la prima
        della selezione; sfogliando nel visore, la tabella segue la foto mostrata."""
        from photolibre import geometry_dialog
        from photolibre.pages import enhance
        with Window() as window, tempfile.TemporaryDirectory() as tmp:
            ids = self._library(window, tmp)
            window.refresh_table()
            last = window.photos.photo_id(window.table.rowCount() - 1)
            window._select_ids(set(ids.values()), last)
            shown = []

            class Fake(geometry_dialog.GeometryDialog):
                def exec(self):
                    shown.append(self.photos[self.index][0])
                    return 0
            with mock.patch.object(enhance, "GeometryDialog", Fake):
                window.adjust_geometry()
            self.assertEqual(shown, [window.catalog.row(last)["src_path"]])
            # Il visore: la foto mostrata diventa quella degli strumenti.
            first = window.photos.photo_id(0)
            window.table.selectionModel().clearSelection()
            window.table.selectRow(0)
            window._open_viewer_id(first)
            window.viewer.step(1)
            self.assertEqual(window.selected_ids(), [window.viewer.photo_id])
            self.assertNotEqual(window.viewer.photo_id, first)
            # Con più foto selezionate la selezione resta, cambia la corrente.
            window._select_ids(set(ids.values()))
            window.viewer.step(-1)
            self.assertEqual(set(window.selected_ids()), set(ids.values()))
            self.assertEqual(window._current_id(), first)
            window.viewer.close()

    def test_perspective_ignores_stray_lines(self) -> None:
        """Le verticali di un palazzo puntano a un punto di fuga: un palo lungo e storto
        o qualche ramo non decidono la correzione."""
        import random
        from PIL import Image, ImageDraw
        from photolibre import tools
        width, height = 1200, 900
        image = Image.new("RGB", (width, height), (200, 210, 220))
        draw = ImageDraw.Draw(image)
        for bottom in range(300, 1000, 60):  # finestre corte di un palazzo (a = 0,85)
            top = 600 + (bottom - 600) * 0.85
            for start in (0.45, 0.7):
                y0, y1 = height * start, height * (start + 0.15)
                draw.line((top + (bottom - top) * y0 / height, y0,
                           top + (bottom - top) * y1 / height, y1), fill="black", width=4)
        draw.line((60, 880, 200, 20), fill="black", width=8)  # un pennone storto
        rng = random.Random(3)
        for _ in range(6):  # rami
            x, y = rng.randrange(900, 1150), rng.randrange(0, 500)
            draw.line((x, y, x + rng.randrange(-120, 120), y + 300), fill="black", width=3)
        found = tools.keystone(image)
        self.assertIsNotNone(found)
        self.assertAlmostEqual(found[0], 0.85, delta=0.03)

    def test_corrections_into_library(self) -> None:
        from PIL import Image
        from photolibre import repository
        with Window() as window, tempfile.TemporaryDirectory() as tmp:
            ids = self._library(window, tmp)
            for kind, suffix in (("enhance", "_auto.jpg"), ("denoise", "_clean.jpg")):
                result = repository.correct_into_library(window.catalog, [ids["single"]], kind)
                self.assertEqual(result["done"], 1, kind)
                row = window.catalog.conn.execute(
                    "SELECT * FROM photos WHERE file_name LIKE ?", (f"%{suffix}",)).fetchone()
                with Image.open(row["src_path"]) as im:
                    self.assertEqual(im.size, (50, 40))
            result = repository.correct_into_library(window.catalog, [ids["single"]],
                                                     "straighten")
            self.assertEqual(result["unchanged"], 1)  # una foto bianca non ha linee
            buttons = page_buttons(window, "wand")
            for text in ("Straighten", "Fix perspective", "Auto enhance", "Reduce noise"):
                self.assertIn(text, buttons)

    def test_background_blur_and_cutout(self) -> None:
        import numpy as np
        from PIL import Image
        from photolibre import background, repository

        class FakeNet:  # soggetto al centro, come una maschera di U²-Net
            def setInput(self, blob):  # noqa: N802
                self.shape = blob.shape

            def getUnconnectedOutLayersNames(self):  # noqa: N802
                return ("d0", "d1")

            def forward(self, names):
                out = np.zeros((1, 1, 320, 320), np.float32)
                out[0, 0, 80:240, 80:240] = 1
                return [out, out * 0]

        with Window() as window, tempfile.TemporaryDirectory() as tmp:
            ids = self._library(window, tmp)
            saved = background._nets.copy()
            background._nets["u2netp"] = FakeNet()
            try:
                for mode in ("blur", "remove"):
                    result = repository.background_into_library(
                        window.catalog, [ids["single"]], mode, "u2netp")
                    self.assertEqual(result["done"], 1, mode)
            finally:
                background._nets.clear()
                background._nets.update(saved)
            bokeh = window.catalog.conn.execute(
                "SELECT src_path FROM photos WHERE file_name LIKE '%_bokeh.jpg'").fetchone()
            cut = window.catalog.conn.execute(
                "SELECT src_path FROM photos WHERE file_name LIKE '%_cutout.png'").fetchone()
            self.assertIsNotNone(bokeh)
            with Image.open(cut[0]) as im:
                self.assertEqual(im.mode, "RGBA")
                self.assertEqual(im.getpixel((0, 0))[3], 0)        # sfondo trasparente
                self.assertEqual(im.getpixel((25, 20))[3], 255)    # soggetto pieno
            for text in ("Blur background", "Remove background"):
                self.assertIn(text, page_buttons(window, "wand"))
            self.assertEqual(background.model_path("u2net").name, "u2net.onnx")

    def test_scattered_lines_do_not_straighten(self) -> None:
        from PIL import Image, ImageDraw
        from photolibre import tools
        image = Image.new("RGB", (800, 600), "white")
        draw = ImageDraw.Draw(image)
        for y, slope in ((100, -0.15), (220, 0.12), (340, -0.06), (460, 0.16)):  # archi, prospettiva
            draw.line((40, y, 760, y + slope * 720), fill="black", width=4)
        self.assertIsNone(tools.tilt(image))
        with self.assertRaises(tools.NothingToDo):
            tools.straighten(image)

    def test_no_subject_is_left_alone(self) -> None:
        import numpy as np
        from PIL import Image
        from photolibre import background, tools

        class Landscape:
            def setInput(self, blob):  # noqa: N802
                pass

            def getUnconnectedOutLayersNames(self):  # noqa: N802
                return ("d0",)

            def forward(self, names):
                return [np.full((1, 1, 320, 320), 0.05, np.float32)]

        background._nets["test"] = Landscape()
        try:
            with self.assertRaises(tools.NothingToDo):
                background.mask(Image.new("RGB", (60, 40), "blue"), "test")
        finally:
            del background._nets["test"]

    def test_before_after_keeps_selection_and_discards(self) -> None:
        from photolibre import repository
        with Window() as window, tempfile.TemporaryDirectory() as tmp:
            ids = self._library(window, tmp)
            result = repository.correct_into_library(window.catalog, [ids["single"]], "enhance")
            ((before, after),) = result["pairs"]
            self.assertEqual(before, ids["single"])
            window.refresh_table()
            shown = []

            def run(dialog) -> int:
                shown.append([(b["id"], a["id"]) for b, a in dialog.pairs])
                self.assertFalse(dialog.after.pixmap().isNull())
                dialog._discard()  # il risultato non piace
                return 0

            saved = CompareDialog.exec
            CompareDialog.exec = run
            try:
                window._after_derived("Auto enhance", result["pairs"])
            finally:
                CompareDialog.exec = saved
            self.assertEqual(shown, [[(before, after)]])
            self.assertIsNone(window.catalog.row(after))
            self.assertEqual(set(window.selected_ids()), {before})  # resta selezionata

    def test_transparent_parts_shown_on_a_checkerboard(self) -> None:
        from PIL import Image
        from photolibre import tools
        cut = Image.new("RGBA", (120, 120), (255, 0, 0, 0))  # colori sotto, ma trasparenti
        flat = tools.flatten(cut)
        self.assertNotEqual(flat.getpixel((0, 0)), (255, 0, 0))
        self.assertIn(flat.getpixel((0, 0))[0], (200, 236))

    def test_network_matches_the_published_weights(self) -> None:
        from photolibre import upscale
        net = upscale._build()()
        keys = net.state_dict()
        for key in ("conv_first.weight", "body.22.rdb3.conv5.bias", "conv_body.weight",
                    "conv_up1.weight", "conv_up2.weight", "conv_hr.weight", "conv_last.bias"):
            self.assertIn(key, keys)
        self.assertEqual(sum(p.numel() for p in net.parameters()), 16_697_987)

    def test_too_large_is_skipped(self) -> None:
        from photolibre import upscale
        self.assertTrue(upscale.fits(2000, 1500, 4))
        self.assertFalse(upscale.fits(4032, 3024, 4))
        self.assertTrue(upscale.fits(4000, 3000, 2))


class FaceThresholdTest(unittest.TestCase):
    def test_panel_thresholds_are_saved(self) -> None:
        with Window() as window:
            self.assertEqual(window.min_face_spin.value(), 9)  # il predefinito
            window.min_face_spin.setValue(12)
            window.match_spin.setValue(45)
            saved = prefs.load()["faces"]
            self.assertEqual((saved["min_size"], saved["match"]), (12, 45))
            self.assertEqual(prefs.get("faces")["min_size"], 12)
            self.assertEqual(core.FACE_MIN_PERCENT, 12)  # i volti più piccoli si nascondono

    def test_find_faces_without_new_photos(self) -> None:
        """Tutte le foto già cercate: niente «Solo le nuove (0)», solo «rifai tutte»."""
        with Window() as window, tempfile.TemporaryDirectory() as tmp:
            EnhanceTest._library(self, window, tmp)  # un catalogo aperto
            asked = []
            with mock.patch.object(window, "_src", return_value=Path(tmp)), \
                    mock.patch.object(core, "missing_faces", return_value=(0, 5)), \
                    mock.patch.object(window, "_ask",
                                      side_effect=lambda *a: asked.append(a[3])):
                window.find_faces()
            self.assertEqual([len(choices) for choices in asked], [1])


class TitleCountTest(unittest.TestCase):
    def test_title_shows_how_many_photos(self) -> None:
        with Window() as window, tempfile.TemporaryDirectory() as tmp:
            self.assertEqual(window.windowTitle(), "PhotoLibre")
            ids = EnhanceTest._library(self, window, tmp)
            window.refresh_table()
            self.assertTrue(window.windowTitle().endswith(f"— {len(ids)} photos"),
                            window.windowTitle())


class PeopleMenuTest(unittest.TestCase):
    """Menu del tasto destro: «Mostra persona» e «Assegna persona»."""

    def test_show_and_assign_person(self) -> None:
        import numpy as np
        with Window() as window, tempfile.TemporaryDirectory() as tmp:
            ids = EnhanceTest._library(self, window, tmp)
            catalog = window.catalog
            vector = np.ones(128, np.float32).tobytes()

            def face(photo: int, x: float, person=None) -> int:
                return catalog.conn.execute(
                    "INSERT INTO faces (photo_id, x, y, w, h, score, side, vector, person_id, "
                    "confirmed) VALUES (?, ?, 0.1, 0.3, 0.3, 0.9, 30, ?, ?, ?)",
                    (photo, x, vector, person, int(person is not None))).lastrowid

            anna = catalog.add_person("Anna")
            face(ids["BURST"], 0.1, anna)
            right = face(ids["BURST"], 0.6)          # due volti: si sceglie quale
            only = face(ids["single"], 0.2)          # un volto solo
            catalog.conn.commit()
            window.refresh_table()
            window.people_changed()

            def entries(menu, title):
                sub = next(a.menu() for a in menu.actions() if a.text() == title)
                return [a.text() for a in sub.actions()]

            window._select_ids({ids["BURST"]})
            menu = window.row_menu()
            self.assertEqual(entries(menu, "Show person"), ["Anna"])
            faces = entries(menu, "Assign person")
            self.assertEqual(faces, ["Face 1 from the left: Anna", "Face 2 from the left: Unnamed"])

            asked = mock.patch.object(QInputDialog, "getItem", return_value=("Bruno", True))
            with asked:
                window.assign_person([ids["BURST"]], right)
            bruno = catalog.person_named("Bruno")
            self.assertEqual(catalog.conn.execute(
                "SELECT person_id FROM faces WHERE id=?", (right,)).fetchone()[0], bruno)

            # Più foto: il nome va solo dove c'è un solo volto senza nome.
            with mock.patch.object(QInputDialog, "getItem", return_value=("Carla", True)):
                window.assign_person([ids["BURST"], ids["single"]])
            carla = catalog.person_named("Carla")
            people = {r[0]: r[1] for r in catalog.conn.execute(
                "SELECT id, person_id FROM faces")}
            self.assertEqual(people[only], carla)
            self.assertEqual(people[right], bruno)        # i nomi già dati restano

            window.show_person(carla)
            self.assertEqual(window.visible_ids(), [ids["single"]])


class RenameEventTest(unittest.TestCase):
    def test_rename_from_the_right_click(self) -> None:
        from photolibre import repository
        with Window() as window, tempfile.TemporaryDirectory() as tmp:
            ids = EnhanceTest._library(self, window, tmp)
            catalog = window.catalog
            repository.set_event(catalog, [ids["single"]], "Gita 2024")
            window.refresh_table()
            window._select_ids({ids["single"]})
            texts = [a.text() for a in window.row_menu().actions()]
            self.assertIn("Rename event “Gita 2024”…", texts)
            with mock.patch.object(QInputDialog, "getText",
                                   return_value=("Lago 2024", True)):
                window.rename_event("Gita 2024")
            self.assertEqual(catalog.row(ids["single"])["event"], "Lago 2024")
            self.assertIn("Lago_2024", catalog.row(ids["single"])["src_path"])
            self.assertNotIn("Gita 2024", repository.events(catalog))

    def test_search_event_and_remove_from_event(self) -> None:
        from photolibre import repository
        with Window() as window, tempfile.TemporaryDirectory() as tmp:
            ids = EnhanceTest._library(self, window, tmp)
            catalog = window.catalog
            repository.set_event(catalog, [ids["single"]], "Gita in città 2024")
            repository.set_event(catalog, [ids["BURST"]], "Mare 2024")
            window.refresh_table()
            window.event_covers.refresh()
            covers = window.event_covers
            visible = lambda: [covers.item(r).data(0x0100) for r in range(covers.count())
                               if not covers.item(r).isHidden()]
            window.event_search.setText("CITTA gita")  # maiuscole, accenti, ordine
            self.assertEqual(visible(), ["Gita in città 2024"])
            covers.refresh()  # la ricerca resta dopo un aggiornamento
            self.assertEqual(visible(), ["Gita in città 2024"])
            window.event_search.clear()
            self.assertEqual(len(visible()), 2)
            window._select_ids({ids["single"]})
            texts = [a.text() for a in window.row_menu().actions()]
            self.assertIn("Remove from event “Gita in città 2024”", texts)
            window.remove_from_event()
            self.assertIsNone(catalog.row(ids["single"])["event"])
            self.assertNotIn("Gita in città 2024", repository.events(catalog))  # vuoto: via
            self.assertEqual(visible(), ["Mare 2024"])


class PlaceTest(unittest.TestCase):
    def test_find_only_real_places(self) -> None:
        from photolibre import places
        found = places.find("Roma", {"IT": 3})
        self.assertEqual((found[0].name, found[0].country_code), ("Rome", "IT"))
        self.assertIn("Romania", " ".join(p.label() for p in found))  # c'è anche Roma, RO
        self.assertEqual(places.find("Xqzzyville"), [])
        self.assertTrue(places.exists("San Gimignano", "IT"))
        self.assertFalse(places.exists("Rome", "FR"))

    def test_only_photos_without_place_change(self) -> None:
        from photolibre import places, repository
        from photolibre.place_dialog import PlaceDialog
        with Window() as window, tempfile.TemporaryDirectory() as tmp:
            ids = EnhanceTest._library(self, window, tmp)
            catalog = window.catalog
            catalog.conn.execute("UPDATE photos SET city='Paris', country_code='FR' WHERE id=?",
                                 (ids["single"],))
            catalog.conn.commit()
            with self.assertRaises(ValueError):
                repository.set_place(catalog, [ids["BURST"]], "Atlantis", "XX")
            window.refresh_table()
            window._select_ids(set(ids.values()))

            def run(dialog: PlaceDialog) -> int:
                self.assertIn("1 already have a place", dialog.findChildren(
                    QLabel)[0].text())
                dialog.edit.setText("San Gimign")
                self.assertTrue(dialog.ok_btn.isEnabled())
                return PlaceDialog.DialogCode.Accepted

            saved = PlaceDialog.exec
            PlaceDialog.exec = run
            try:
                window.set_place()
            finally:
                PlaceDialog.exec = saved
            self.assertEqual(catalog.row(ids["BURST"])["city"], "San Gimignano")
            self.assertEqual(catalog.row(ids["single"])["city"], "Paris")  # non toccata
            self.assertEqual(set(window.selected_ids()), set(ids.values()))
            del places


if __name__ == "__main__":
    unittest.main()
