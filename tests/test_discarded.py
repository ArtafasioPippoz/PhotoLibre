"""Foto scartate: si ricordano e, se tornano in un'importazione, non entrano da sole.

    .venv/bin/python -m unittest tests.test_discarded
"""
import os
import shutil
import sys
import tempfile
import unittest
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from PIL import Image  # noqa: E402

from photolibre import core, repository  # noqa: E402


def shot(path: Path, colour: str, when: str, quality: int = 90) -> None:
    exif = Image.Exif()
    exif[271], exif[272] = "Maker", "Cam 1"
    exif.get_ifd(core.EXIF_IFD)[36867] = when
    Image.new("RGB", (40, 30), colour).save(path, exif=exif, quality=quality)


def flipped(path: Path) -> bytes:
    """Lo stesso file con un byte dei dati dell'immagine cambiato: altro contenuto."""
    data = bytearray(path.read_bytes())
    data[-10] ^= 0xFF
    return bytes(data)


class DiscardedTest(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.base = Path(self.tmp.name)
        source = self.base / "camera"
        source.mkdir()
        shot(source / "IMG_1.jpg", "red", "2024:05:01 10:00:00")
        shot(source / "IMG_2.jpg", "green", "2024:05:01 11:00:00")
        self.root = self.base / "Library"
        self.catalog = repository.open_repository(self.root)
        repository.import_photos(self.catalog, source, "anno", "{n}", "anno")
        first = self.catalog.conn.execute(
            "SELECT id FROM photos WHERE origin_file='IMG_1.jpg'").fetchone()[0]
        result = repository.remove_photos(self.catalog, {first: "qualità"}, True)
        self.assertEqual(result["removed"], 1)

    def tearDown(self) -> None:
        self.catalog.close()
        self.tmp.cleanup()

    def import_new(self, files: dict[str, callable]) -> dict:
        folder = self.base / "new"
        shutil.rmtree(folder, ignore_errors=True)
        folder.mkdir()
        for name, make in files.items():
            make(folder / name)
        return repository.import_photos(self.catalog, folder, "anno", "{n}", "anno")

    def test_removal_is_remembered(self) -> None:
        row = self.catalog.conn.execute("SELECT * FROM discarded").fetchone()
        self.assertEqual(row["origin_file"], "IMG_1.jpg")
        self.assertEqual(row["camera_model"], "Cam 1")
        self.assertTrue(row["sha256"] and row["size_bytes"] and row["rel_path"])

    def test_matches_are_not_imported(self) -> None:
        original = self.base / "camera" / "IMG_1.jpg"
        result = self.import_new({
            "renamed.jpg": lambda p: shutil.copy2(original, p),          # stesso contenuto
            "IMG_1.jpg": lambda p: p.write_bytes(flipped(original)),    # nome e dimensione
            "export.jpg": lambda p: shot(p, "red", "2024:05:01 10:00:00", 40),  # EXIF
            "other.jpg": lambda p: shot(p, "blue", "2024:06:01 10:00:00"),
        })
        how = {Path(item["path"]).name: item["match"] for item in result["discarded"]}
        self.assertEqual(how, {"renamed.jpg": "content", "IMG_1.jpg": "name_size",
                               "export.jpg": "exif"})
        self.assertEqual(result["imported"], 1)

    def test_choices(self) -> None:
        original = self.base / "camera" / "IMG_1.jpg"
        found = self.import_new({"again.jpg": lambda p: shutil.copy2(original, p)})["discarded"]
        files = [item["path"] for item in found]
        aside = repository.set_aside(self.catalog, files)
        self.assertEqual(aside["copied"], 1)
        self.assertTrue((self.root / repository.QUARANTINE / "again.jpg").is_file())
        result = repository.import_files(self.catalog, files, "anno", "{n}", "anno",
                                         core.RATE_REVIEW)
        self.assertEqual(result["imported"], 1)
        rating = self.catalog.conn.execute(
            "SELECT rating FROM photos WHERE origin_file='again.jpg'").fetchone()[0]
        self.assertEqual(rating, core.RATE_REVIEW)

    def test_undo_forgets_the_discard(self) -> None:
        batch = repository.batches(self.catalog)[0]["batch"]
        repository.undo(self.catalog, batch)
        self.assertEqual(self.catalog.conn.execute("SELECT COUNT(*) FROM discarded").fetchone()[0], 0)

    def test_old_removals_are_filled_in(self) -> None:
        with self.catalog.conn:
            self.catalog.conn.execute("DELETE FROM discarded")
            self.catalog.conn.execute("DELETE FROM meta WHERE key='discarded_filled'")
        self.catalog.close()
        self.catalog = repository.open_repository(self.root)
        row = self.catalog.conn.execute("SELECT * FROM discarded").fetchone()
        self.assertEqual(row["origin_file"], "IMG_1.jpg")
        self.assertIsNotNone(row["removed_id"])


if __name__ == "__main__":
    unittest.main()
