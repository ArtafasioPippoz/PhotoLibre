"""Gli strumenti che cambiano una foto: immagine nuova accanto, oppure la foto stessa
con l'originale nel cestino (e «Annulla» che lo rimette).

    QT_QPA_PLATFORM=offscreen .venv/bin/python -m unittest tests.test_edit_replace

Preferenze e cache delle miniature puntano a una cartella temporanea. La prova del
Cestino di sistema usa quello vero: ogni file che ci finisce si riprende con «Annulla»
o si cancella alla fine.
"""
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from PIL import Image  # noqa: E402
from PySide6.QtGui import QKeySequence  # noqa: E402
from PySide6.QtTest import QTest  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from photolibre import core, prefs, repository, thumbs  # noqa: E402
from photolibre.compare_dialog import CompareDialog  # noqa: E402

from system_trash import needs_system_trash

APP = QApplication.instance() or QApplication([])


def shot(path: Path, when: str) -> None:
    """Una foto con un po' di dettaglio, così «Migliora» ha qualcosa da cambiare."""
    exif = Image.Exif()
    exif.get_ifd(core.EXIF_IFD)[36867] = when
    image = Image.new("RGB", (64, 48), (90, 100, 110))
    for x in range(0, 64, 8):
        for y in range(48):
            image.putpixel((x, y), (200, 40, 40))
    image.save(path, exif=exif)


class EditReplaceTest(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        base = Path(self.tmp.name)
        self._prefs, prefs.PATH = prefs.PATH, base / "user.json"
        self._cache = thumbs.disk.folder
        thumbs.disk.folder = base / "cache"
        self.source = base / "camera"
        self.source.mkdir()
        shot(self.source / "IMG_1.jpg", "2024:05:01 10:00:00")
        self.root = base / "Library"
        self.catalog = repository.open_repository(self.root)
        repository.import_photos(self.catalog, self.source, "anno", "{n}", "anno")
        self.photo = self.catalog.conn.execute("SELECT * FROM photos").fetchone()
        self.id = self.photo["id"]
        with self.catalog.conn:
            self.catalog.conn.execute(
                "UPDATE photos SET rating=?, event='Gita' WHERE id=?",
                (core.RATE_GOOD, self.id))
            self.catalog.conn.execute("INSERT INTO people (name) VALUES ('Anna')")
            self.catalog.conn.execute(
                "INSERT INTO faces (photo_id, x, y, w, h, person_id, confirmed) "
                "VALUES (?, 0.1, 0.1, 0.2, 0.2, 1, 1)", (self.id,))
        self.photo = self.catalog.row(self.id)
        self.forgotten: list[str] = []

    def tearDown(self) -> None:
        for (trash,) in self.catalog.conn.execute(
                "SELECT trash_path FROM removed WHERE trash_path IS NOT NULL"):
            if os.path.isabs(trash):
                Path(trash).unlink(missing_ok=True)
        self.catalog.close()
        prefs.PATH = self._prefs
        thumbs.disk.folder = self._cache
        self.tmp.cleanup()

    def enhance(self, replace=None) -> dict:
        return repository.correct_into_library(self.catalog, [self.id], "enhance",
                                               replace=replace, forget=self.forgotten.append)

    def undo(self) -> dict:
        batch = repository.batches(self.catalog)[0]["batch"]
        return repository.undo(self.catalog, batch, forget=self.forgotten.append)

    def photos(self) -> int:
        return self.catalog.conn.execute("SELECT COUNT(*) FROM photos").fetchone()[0]

    def test_default_creates_a_new_image(self) -> None:
        self.assertEqual(prefs.get("editing")["result"], repository.EDIT_NEW)
        result = self.enhance()
        self.assertEqual(result["done"], 1)
        before, after = result["pairs"][0]
        self.assertEqual(before, self.id)
        self.assertNotEqual(after, self.id)
        self.assertEqual(self.photos(), 2)
        self.assertEqual(self.catalog.row(self.id)["sha256"], self.photo["sha256"])
        self.assertEqual(repository.batches(self.catalog), [])

    def check_replaced(self) -> Path:
        """La riga è la stessa foto con il file nuovo; ritorna il file nuovo."""
        self.assertEqual(self.photos(), 1)
        row = self.catalog.row(self.id)
        self.assertNotEqual(row["sha256"], self.photo["sha256"])
        self.assertEqual(row["sha256"], repository.file_hash(Path(row["src_path"])))
        self.assertEqual(row["rating"], core.RATE_GOOD)
        self.assertEqual(row["event"], "Gita")
        face = self.catalog.conn.execute(
            "SELECT person_id FROM faces WHERE photo_id=?", (self.id,)).fetchone()
        self.assertEqual(face[0], 1)
        self.assertIn(self.photo["src_path"], self.forgotten)
        self.assertEqual(self.catalog.conn.execute(
            "SELECT reason FROM removed").fetchone()[0], repository.REPLACED)
        # Non è una foto scartata: se torna in un'importazione nessuno lo dice.
        self.assertEqual(self.catalog.conn.execute(
            "SELECT COUNT(*) FROM discarded").fetchone()[0], 0)
        return Path(row["src_path"])

    def check_undone(self, edited: Path) -> None:
        self.assertEqual(self.undo()["restored"], 1)
        self.assertEqual(self.photos(), 1)
        row = self.catalog.row(self.id)
        self.assertEqual(row["sha256"], self.photo["sha256"])
        self.assertEqual(row["src_path"], self.photo["src_path"])
        self.assertEqual(repository.file_hash(Path(row["src_path"])), self.photo["sha256"])
        self.assertEqual(row["rating"], core.RATE_GOOD)
        self.assertEqual(self.catalog.conn.execute(
            "SELECT COUNT(*) FROM faces WHERE photo_id=?", (self.id,)).fetchone()[0], 1)
        if edited != Path(row["src_path"]):
            self.assertFalse(edited.exists())
        self.assertEqual(repository.batches(self.catalog), [])

    def test_replace_with_library_trash(self) -> None:
        result = self.enhance(repository.REMOVE_LIBRARY)
        self.assertEqual(result["pairs"], [(self.id, self.id)])
        edited = self.check_replaced()
        # stesso nome (anche l'estensione è .jpg): l'originale è nel cestino della libreria
        self.assertEqual(str(edited), self.photo["src_path"])
        trash = self.catalog.conn.execute("SELECT trash_path FROM removed").fetchone()[0]
        kept = self.root / trash
        self.assertIn(repository.TRASH, kept.parts)
        self.assertEqual(repository.file_hash(kept), self.photo["sha256"])
        self.check_undone(edited)
        self.assertFalse(kept.exists())

    @needs_system_trash
    def test_replace_with_system_trash(self) -> None:
        self.enhance(repository.REMOVE_SYSTEM)
        edited = self.check_replaced()
        trash = self.catalog.conn.execute("SELECT trash_path FROM removed").fetchone()[0]
        self.assertTrue(os.path.isabs(trash) and Path(trash).is_file())
        self.check_undone(edited)
        self.assertFalse(Path(trash).exists())

    def test_replace_with_delete_copies_back_from_origin(self) -> None:
        self.enhance(repository.REMOVE_DELETE)
        edited = self.check_replaced()
        self.assertIsNone(self.catalog.conn.execute(
            "SELECT trash_path FROM removed").fetchone()[0])
        self.assertFalse((self.root / repository.FOLDER / repository.TRASH).exists())
        self.check_undone(edited)

    def test_delete_without_origin_keeps_it_in_library_trash(self) -> None:
        (self.source / "IMG_1.jpg").unlink()
        self.enhance(repository.REMOVE_DELETE)
        edited = self.check_replaced()
        trash = self.catalog.conn.execute("SELECT trash_path FROM removed").fetchone()[0]
        self.assertTrue((self.root / trash).is_file())
        self.check_undone(edited)

    def test_geometry_replace(self) -> None:
        result = repository.geometry_into_library(
            self.catalog, [self.id], 5.0, 0.0, 0.0, True, replace=repository.REMOVE_LIBRARY,
            forget=self.forgotten.append)
        self.assertEqual(result["done"], 1)
        self.check_undone(self.check_replaced())

    def test_other_tools_and_other_format(self) -> None:
        """Ingrandimento e sfondo (qui senza modelli): un PNG prende il nome della foto."""
        def png(source, *args, **kwargs):
            target = Path(source).with_name(Path(source).stem + "_cutout.png")
            Image.new("RGBA", (64, 48), (0, 0, 0, 0)).save(target)
            return target

        with mock.patch("photolibre.background.apply", png):
            repository.background_into_library(
                self.catalog, [self.id], "remove", "x", replace=repository.REMOVE_LIBRARY,
                forget=self.forgotten.append)
        edited = self.check_replaced()
        self.assertEqual(edited, Path(self.photo["src_path"]).with_suffix(".png"))
        self.check_undone(edited)

        def big(source, factor, rotation, stop):
            target = Path(source).with_name(Path(source).stem + "_x2.jpg")
            Image.new("RGB", (128, 96), "blue").save(target)
            return target

        with mock.patch("photolibre.upscale.upscale", big):
            result = repository.upscale_into_library(
                self.catalog, [self.id], 2, replace=repository.REMOVE_LIBRARY,
                forget=self.forgotten.append)
        self.assertEqual(result["done"], 1)
        self.assertEqual(self.catalog.row(self.id)["width"], 128)
        self.check_undone(self.check_replaced())

    def test_undo_edit_puts_the_original_back(self) -> None:
        # Una rimozione qualsiasi non è una modifica: «Annulla l'ultima modifica» la ignora.
        self.assertIsNone(repository.last_edit_batch(self.catalog))
        result = self.enhance(repository.REMOVE_LIBRARY)
        self.assertEqual(repository.last_edit_batch(self.catalog), result["batch"])
        edited = self.check_replaced()
        undone = repository.undo_edit(self.catalog, result["batch"],
                                      forget=self.forgotten.append)
        self.assertEqual((undone["restored"], undone["deleted"]), (1, 0))
        self.assertEqual(self.catalog.row(self.id)["sha256"], self.photo["sha256"])
        self.assertIn(str(edited), undone["changed"])
        self.assertIsNone(repository.last_edit_batch(self.catalog))
        # Una seconda volta non c'è più niente da annullare.
        again = repository.undo_edit(self.catalog, result["batch"])
        self.assertEqual((again["restored"], again["deleted"]), (0, 0))

    def test_undo_edit_deletes_the_new_image(self) -> None:
        result = self.enhance()
        created = [after for _before, after in result["pairs"]]
        path = Path(self.catalog.row(created[0])["src_path"])
        self.assertTrue(path.is_file())
        undone = repository.undo_edit(self.catalog, result["batch"], created)
        self.assertEqual((undone["restored"], undone["deleted"]), (0, 1))
        self.assertFalse(path.exists())
        self.assertEqual(self.photos(), 1)
        self.assertEqual(self.catalog.row(self.id)["sha256"], self.photo["sha256"])

    def test_undo_last_edit_in_the_window(self) -> None:
        """Il comando di Migliora, nei due modi della preferenza."""
        from photolibre import app as app_module
        self.catalog.close()
        window = app_module.MainWindow()
        try:
            self.assertTrue(window.open_repository(str(self.root)))
            window.show()
            window.activateWindow()
            QTest.qWaitForWindowActive(window)
            self.catalog = window.catalog
            for result in (repository.EDIT_REPLACE, repository.EDIT_NEW):
                prefs.update("editing", {"result": result})
                window.table.selectAll()
                with mock.patch.object(CompareDialog, "exec", return_value=0):
                    window.correct("enhance")
                    while window._job is not None:
                        APP.processEvents()
                    APP.processEvents()
                self.assertNotEqual(window.catalog.conn.execute(
                    "SELECT GROUP_CONCAT(sha256) FROM photos").fetchone()[0],
                    self.photo["sha256"])
                # Cmd+Z (Ctrl+Z altrove) con la tabella, poi il mosaico, in primo piano
                view = window.table if result == repository.EDIT_REPLACE else window.mosaic
                if view is window.mosaic:
                    window.set_view("mosaic")
                view.setFocus()
                APP.processEvents()
                QTest.keySequence(view, QKeySequence(QKeySequence.StandardKey.Undo))
                APP.processEvents()
                self.assertEqual(self.photos(), 1)
                self.assertEqual(window.catalog.row(self.id)["sha256"], self.photo["sha256"])
                self.assertIn("1", window.status.text())
                window.undo_last_edit()
                self.assertEqual(window.status.text(), "There is no edit to undo.")
            # Nel campo di ricerca Cmd+Z resta l'annulla del testo.
            field = window.search_edit
            field.setFocus()
            QTest.keyClicks(field, "mare")
            with mock.patch.object(window, "undo_last_edit") as undo:
                QTest.keySequence(field, QKeySequence(QKeySequence.StandardKey.Undo))
                APP.processEvents()
            undo.assert_not_called()
            self.assertNotEqual(field.text(), "mare")
        finally:
            window.close()
            self.catalog = repository.open_repository(self.root)

    def test_forget_drops_cached_thumbnails(self) -> None:
        path = self.photo["src_path"]
        key = thumbs.disk.key(path)
        thumbs.disk.put(key, b"jpeg")
        self.assertIsNotNone(thumbs.disk.get(key))
        thumbs.forget(path)
        self.assertIsNone(thumbs.disk.get(key))

    def test_preferences_page(self) -> None:
        from photolibre import tagging
        from photolibre.preferences import PreferencesDialog
        current = {"appearance": prefs.get("appearance"), 
                   "guide": True, "quality": prefs.get("quality"),
                   "conversion": prefs.get("conversion"), "ai": tagging.default_settings(),
                   "cache": prefs.get("cache"), "editing": {"result": "replace"}}
        dialog = PreferencesDialog(None, current, "editing")
        self.assertEqual(dialog.values()["editing"], {"result": "replace"})
        dialog.restore_page()
        self.assertEqual(dialog.values()["editing"], {"result": "new"})
        dialog.deleteLater()


if __name__ == "__main__":
    unittest.main()
