"""Preferenze → Controlla database: foto spostate, nuove e mancanti; vacuum.

    .venv/bin/python -m unittest tests.test_check_database
"""
import sys
import tempfile
import unittest
from pathlib import Path

from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from photolibre import repository  # noqa: E402


def picture(path: Path, colour: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    Image.new("RGB", (60, 40), colour).save(path)


class CheckDatabaseTest(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name) / "Library"
        self.catalog = repository.open_repository(self.root)
        self.addCleanup(self.catalog.close)

    def rows(self) -> dict:
        return {Path(r["src_path"]).relative_to(self.root).as_posix(): r for r in
                self.catalog.conn.execute("SELECT * FROM photos")}

    def test_added_moved_missing(self) -> None:
        for name, colour in (("2025/a.jpg", "red"), ("2025/b.jpg", "green"),
                             ("2025/c.jpg", "blue")):
            picture(self.root / name, colour)
        for folder in (".photolibre/trash", "Quarantena", "Copertine eventi"):
            picture(self.root / folder / "x.jpg", "white")
        first = repository.check_database(self.catalog)
        self.assertEqual((first["added"], first["moved"], first["missing"]), (3, 0, []))
        rows = self.rows()
        self.catalog.set_rating([rows["2025/a.jpg"]["id"]], "bella")
        # a: spostata e rinominata; b: cancellata; c: senza impronta, solo spostata
        (self.root / "Gita").mkdir()
        (self.root / "2025/a.jpg").rename(self.root / "Gita/z.jpg")
        (self.root / "2025/b.jpg").unlink()
        self.catalog.conn.execute("UPDATE photos SET sha256=NULL WHERE id=?",
                                  (rows["2025/c.jpg"]["id"],))
        (self.root / "2025/c.jpg").rename(self.root / "Gita/c.jpg")

        result = repository.check_database(self.catalog)

        self.assertEqual((result["added"], result["moved"]), (0, 2))
        self.assertEqual(result["missing"], [rows["2025/b.jpg"]["id"]])
        after = self.rows()
        self.assertEqual(after["Gita/z.jpg"]["id"], rows["2025/a.jpg"]["id"])
        self.assertEqual(after["Gita/z.jpg"]["rating"], "bella")
        self.assertEqual(after["Gita/z.jpg"]["dest_folder"], "Gita")
        self.assertEqual(after["Gita/c.jpg"]["id"], rows["2025/c.jpg"]["id"])

    def test_vacuum_on_close_only_when_worth_it(self) -> None:
        conn = self.catalog.conn
        conn.execute("CREATE TABLE filler (data BLOB)")
        conn.executemany("INSERT INTO filler VALUES (zeroblob(4000))", [()] * 500)
        self.catalog.commit()
        self.assertFalse(repository.worth_vacuum(self.catalog))
        conn.execute("DELETE FROM filler")
        self.catalog.commit()
        self.assertTrue(repository.worth_vacuum(self.catalog))
        repository.vacuum(self.catalog)
        self.assertFalse(repository.worth_vacuum(self.catalog))

    def test_stopped_scan_changes_nothing(self) -> None:
        picture(self.root / "a.jpg", "red")
        result = repository.check_database(self.catalog, lambda *_args: False)
        self.assertTrue(result["stopped"])
        self.assertEqual(self.rows(), {})


if __name__ == "__main__":
    unittest.main()
