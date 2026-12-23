"""Dove vanno le foto tolte: cestino della libreria, Cestino di sistema, cancellate.
E lo spazio che la cache delle miniature lascia libero sul disco.

    .venv/bin/python -m unittest tests.test_removal

La prova del Cestino di sistema usa quello vero (QFile.moveToTrash): ogni file che ci
finisce si riprende con «Annulla» o si cancella alla fine, così non resta nulla.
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
from PySide6.QtWidgets import QApplication  # noqa: E402

from photolibre import core, prefs, repository, thumbs  # noqa: E402

from system_trash import needs_system_trash

APP = QApplication.instance() or QApplication([])
GB = 1024 ** 3


def shot(path: Path, colour: str, when: str) -> None:
    exif = Image.Exif()
    exif.get_ifd(core.EXIF_IFD)[36867] = when
    Image.new("RGB", (40, 30), colour).save(path, exif=exif)


class RemovalModesTest(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        base = Path(self.tmp.name)
        self.source = base / "camera"
        self.source.mkdir()
        shot(self.source / "IMG_1.jpg", "red", "2024:05:01 10:00:00")
        shot(self.source / "IMG_2.jpg", "green", "2024:05:01 11:00:00")
        self.root = base / "Library"
        self.catalog = repository.open_repository(self.root)
        repository.import_photos(self.catalog, self.source, "anno", "{n}", "anno")
        self.photo = self.catalog.conn.execute(
            "SELECT * FROM photos WHERE origin_file='IMG_1.jpg'").fetchone()

    def tearDown(self) -> None:
        # Nessun file di prova resta nel Cestino dell'utente, anche se un test fallisce.
        for (trash,) in self.catalog.conn.execute(
                "SELECT trash_path FROM removed WHERE trash_path IS NOT NULL"):
            if os.path.isabs(trash):
                Path(trash).unlink(missing_ok=True)
        self.catalog.close()
        self.tmp.cleanup()

    def remove(self, mode) -> dict:
        return repository.remove_photos(self.catalog, {self.photo["id"]: "qualità"}, mode)

    def trash_path(self) -> str | None:
        return self.catalog.conn.execute("SELECT trash_path FROM removed").fetchone()[0]

    def undo(self) -> dict:
        batch = repository.batches(self.catalog)[0]["batch"]
        return repository.undo(self.catalog, batch)

    def test_library_trash(self) -> None:
        path = Path(self.photo["src_path"])
        self.assertEqual(self.remove(repository.REMOVE_LIBRARY)["removed"], 1)
        self.assertFalse(path.exists())
        kept = self.root / self.trash_path()
        self.assertTrue(kept.is_file())
        self.assertIn(repository.TRASH, kept.parts)
        self.assertEqual(self.undo()["restored"], 1)
        self.assertTrue(path.is_file())
        self.assertFalse(kept.exists())

    def test_old_yes_no_choice_still_works(self) -> None:
        self.assertEqual(self.remove(True)["removed"], 1)
        self.assertIn(repository.TRASH, Path(self.trash_path()).parts)

    @needs_system_trash
    def test_system_trash_and_undo(self) -> None:
        path = Path(self.photo["src_path"])
        self.assertEqual(self.remove(repository.REMOVE_SYSTEM)["removed"], 1)
        self.assertFalse(path.exists())
        kept = Path(self.trash_path())
        self.assertTrue(kept.is_absolute())
        self.assertTrue(kept.is_file())  # nel Cestino, non nella libreria
        self.assertNotIn(str(self.root), str(kept))
        self.assertEqual(self.undo()["restored"], 1)
        self.assertTrue(path.is_file())
        self.assertFalse(kept.exists())  # ripreso dal Cestino

    @needs_system_trash
    def test_system_trash_emptied_copies_from_origin(self) -> None:
        self.remove(repository.REMOVE_SYSTEM)
        Path(self.trash_path()).unlink()  # come se il Cestino fosse stato svuotato
        self.assertEqual(self.undo()["restored"], 1)
        self.assertEqual(self.catalog.conn.execute("SELECT COUNT(*) FROM photos").fetchone()[0],
                         2)

    def test_delete_needs_the_original(self) -> None:
        path = Path(self.photo["src_path"])
        (self.source / "IMG_1.jpg").rename(self.source / "elsewhere.jpg")
        result = self.remove(repository.REMOVE_DELETE)
        self.assertEqual((result["removed"], result["no_origin"]), (0, 1))
        self.assertTrue(path.is_file())  # senza originale non si cancella
        (self.source / "elsewhere.jpg").rename(self.source / "IMG_1.jpg")
        self.assertEqual(self.remove(repository.REMOVE_DELETE)["removed"], 1)
        self.assertFalse(path.exists())
        self.assertIsNone(self.trash_path())
        self.assertEqual(self.undo()["restored"], 1)  # ricopiata dall'origine
        self.assertTrue(path.is_file())

    def test_mode_from_preferences(self) -> None:
        self.assertEqual(repository.removal_mode("system"), repository.REMOVE_SYSTEM)
        self.assertEqual(repository.removal_mode(True), repository.REMOVE_LIBRARY)
        self.assertEqual(repository.removal_mode(False), repository.REMOVE_DELETE)
        self.assertEqual(repository.removal_mode(""), repository.REMOVE_DELETE)
        self.assertEqual(repository.removal_mode(None), repository.REMOVE_LIBRARY)


class CacheSpaceTest(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.folder = Path(self.tmp.name) / "not" / "yet" / "there"

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def test_free_space_of_a_folder_still_to_create(self) -> None:
        free, total = thumbs.free_space(self.folder)
        self.assertGreater(total, 0)
        self.assertLessEqual(free, total)

    def test_reserve_and_room(self) -> None:
        self.assertEqual(thumbs.reserve(10 * GB), 2 * GB)  # disco piccolo: 2 GB
        self.assertEqual(thumbs.reserve(1000 * GB), 50 * GB)  # disco grande: il 5%
        with mock.patch.object(thumbs, "free_space", return_value=(3 * GB, 10 * GB)):
            self.assertEqual(thumbs.room_mb(self.folder), 1024)
            self.assertEqual(thumbs.room_mb(self.folder, used=GB), 2048)  # la sua parte
        with mock.patch.object(thumbs, "free_space", return_value=(GB, 10 * GB)):
            self.assertEqual(thumbs.room_mb(self.folder), 0)

    def test_full_disk_stops_writing(self) -> None:
        cache = thumbs.DiskCache(Path(self.tmp.name) / "cache", limit_mb=64)
        with mock.patch.object(thumbs, "free_space", return_value=(GB, 100 * GB)):
            cache.put("a" * 40, b"x" * 1000)
        self.assertEqual(cache.usage(), 0)  # sotto la riserva: nessuna miniatura
        cache._space_checked = 0.0  # il prossimo controllo non aspetta
        with mock.patch.object(thumbs, "free_space", return_value=(50 * GB, 100 * GB)):
            cache.put("b" * 40, b"x" * 1000)
        self.assertEqual(cache.usage(), 1000)

    def test_preferences_grey_out_sizes_that_do_not_fit(self) -> None:
        from photolibre import tagging
        from photolibre.preferences import PreferencesDialog
        saved, prefs.PATH = prefs.PATH, Path(self.tmp.name) / "user.json"
        try:
            current = {"appearance": prefs.get("appearance"), 
                       "guide": True, "quality": prefs.get("quality"),
                       "conversion": prefs.get("conversion"),
                       "ai": tagging.default_settings(), "cache": {"thumbs_mb": 1024}}
            # 2,5 GB liberi su 10: restano 512 MB per la cache (più quanto usa già).
            with mock.patch.object(thumbs, "free_space", return_value=(2.5 * GB, 10 * GB)), \
                    mock.patch.object(thumbs.disk, "usage", return_value=0):
                dialog = PreferencesDialog(None, current, "storage")
            box = dialog.cache_box
            enabled = {box.itemData(i): box.model().item(i).isEnabled()
                       for i in range(box.count())}
            self.assertTrue(enabled[0] and enabled[512])
            self.assertFalse(enabled[1024] or enabled[2048])
            self.assertEqual(box.currentData(), 1024)  # la scelta salvata resta...
            self.assertFalse(dialog.cache_warning.isHidden())  # ...con l'avviso
            box.setCurrentIndex(box.findData(256))
            self.assertTrue(dialog.cache_warning.isHidden())
            self.assertIn("GB", dialog.cache_free.text())
            dialog.deleteLater()
        finally:
            prefs.PATH = saved


if __name__ == "__main__":
    unittest.main()
