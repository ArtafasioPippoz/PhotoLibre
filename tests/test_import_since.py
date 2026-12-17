"""Importa «Solo dopo»: la data più recente di ogni cartella si ricorda.

    .venv/bin/python -m unittest tests.test_import_since
"""
import datetime as dt
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from PIL import Image  # noqa: E402

from photolibre import repository  # noqa: E402
from tests.test_discarded import shot  # noqa: E402


class SinceTest(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        base = Path(self.tmp.name)
        self.source = base / "camera"
        self.source.mkdir()
        shot(self.source / "IMG_1.jpg", "red", "2024:05:01 10:00:00")
        shot(self.source / "IMG_2.jpg", "green", "2024:06:01 11:00:00")
        self.catalog = repository.open_repository(base / "Library")

    def tearDown(self) -> None:
        self.catalog.close()
        self.tmp.cleanup()

    def run_import(self, **kwargs) -> dict:
        return repository.import_photos(self.catalog, self.source, "anno", "{n}", "anno",
                                        **kwargs)

    def newest(self):
        return repository.newest_imported(self.catalog, self.source)

    def test_remembers_newest(self) -> None:
        self.assertIsNone(self.newest())
        self.run_import()
        self.assertEqual(self.newest(), dt.datetime(2024, 6, 1, 11))

    def test_only_after(self) -> None:
        result = self.run_import(since=dt.datetime(2024, 5, 15))
        self.assertEqual((result["imported"], result["older"]), (1, 1))

    def test_file_date_and_future_do_not_move_it(self) -> None:
        Image.new("RGB", (40, 30), "blue").save(self.source / "no_exif.jpg")
        shot(self.source / "future.jpg", "white", "2090:01:01 00:00:00")
        self.run_import()
        self.assertEqual(self.newest(), dt.datetime(2024, 6, 1, 11))

    def test_stopped_is_not_remembered(self) -> None:
        self.run_import(progress=lambda done, total, name: False)
        self.assertIsNone(self.newest())

    def test_duplicates_keep_the_date(self) -> None:
        self.run_import()
        self.assertEqual(self.run_import()["duplicates"], 2)
        self.assertEqual(self.newest(), dt.datetime(2024, 6, 1, 11))


if __name__ == "__main__":
    unittest.main()
