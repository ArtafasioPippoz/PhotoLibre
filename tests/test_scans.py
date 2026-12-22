"""Le scansioni con i modelli: lettura in anticipo, errori, Stop, vettori riusati."""
from __future__ import annotations

import datetime as dt
import tempfile
import threading
import unittest
from contextlib import closing
from pathlib import Path
from unittest import mock

import numpy as np
from PIL import Image

from photolibre import core, repository, tagging, upscale, visual


class ReadAheadTest(unittest.TestCase):
    ROWS = [{"id": n, "file_name": f"{n}.jpg", "src_path": f"/{n}.jpg"} for n in range(40)]

    def test_order_and_errors(self) -> None:
        def prepare(row):
            if row["id"] == 7:
                raise OSError("rotta")
            return row["id"] * 2

        with closing(core._read_ahead(self.ROWS, prepare)) as ready:
            found = [(row["id"], result) for row, result in ready]
        self.assertEqual([n for n, _result in found], list(range(40)))
        self.assertIsInstance(found.pop(7)[1], OSError)
        self.assertTrue(all(result == n * 2 for n, result in found))

    def test_stop_and_memory_limit(self) -> None:
        read = []
        with closing(core._read_ahead(self.ROWS, lambda row: read.append(row["id"]),
                                      lambda i, n, name: i <= 5, workers=2, ahead=2)) as ready:
            self.assertEqual(len(list(ready)), 5)
        self.assertLessEqual(len(read), 5 + 4)  # mai più di 2 × 2 foto oltre a quelle usate
        self.assertFalse([t for t in threading.enumerate() if t.name.startswith("lettura")])

    def test_five_errors_at_the_start_stop_the_scan(self) -> None:
        def broken(_row, _prepared) -> None:
            raise RuntimeError("modello")

        with self.assertRaises(RuntimeError):
            core._scan(self.ROWS, lambda row: row, broken, "{0}: {1}")

        used = []

        def sometimes(row, _prepared) -> None:
            if row["id"] % 2:
                raise RuntimeError("foto")
            used.append(row["id"])

        self.assertEqual(core._scan(self.ROWS, lambda row: row, sometimes, "{0}: {1}"), (20, 20))


class LibraryScanTest(unittest.TestCase):
    def setUp(self) -> None:
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        source = Path(folder.name) / "camera"
        source.mkdir()
        for n in range(3):
            Image.new("RGB", (64, 48), (n * 80, 20, 20)).save(source / f"{n}.jpg")
        self.catalog = repository.open_repository(Path(folder.name) / "Library")
        self.addCleanup(self.catalog.close)
        repository.import_photos(self.catalog, source, "anno", "{n}", "anno",
                                 since=dt.datetime(1990, 1, 1))
        self.root = repository.root_of(self.catalog)
        self.rows = self.catalog.rows(self.root)
        self.assertEqual(len(self.rows), 3)

    def test_tags_use_the_vector_of_the_analysis(self) -> None:
        """Una foto già analizzata non ripassa da CLIP; una girata dopo l'analisi sì."""
        vector = np.full(4, 0.5, np.float16)
        first, second, _third = self.rows
        scores = {"quality": 50, "quality_note": "", "sharpness": 1, "brightness": 1,
                  "contrast": 1}
        with self.catalog.conn:
            for row in (first, second):
                self.catalog.set_visual(row, scores, "0", "0", vector.tobytes())
            self.catalog.set_rotation(second["id"], 90)
        given = []

        def tag(_img, _settings, known=None) -> dict:
            given.append(None if known is None else known.tolist())
            return {"scene": "x", "scene_group": "esterno", "scene_top": "[]", "persons": 0}

        settings = {**tagging.default_settings(), "scene_model": visual.CLIP_KEY}
        with (mock.patch.object(tagging, "load_settings", lambda: settings),
              mock.patch.object(tagging, "tag", tag)):
            self.assertEqual(core.tag_all(self.catalog, self.root, True), (3, 0))
            self.assertEqual(given, [[0.5] * 4, None, None])
            self.assertEqual(core.tag_all(self.catalog, self.root, True), (0, 0))
            # con un altro modello il vettore salvato non vale
            settings["scene_model"] = "resnet18"
            given.clear()
            core.tag_all(self.catalog, self.root, False)
            self.assertEqual(given, [None] * 3)

    def test_stop_during_an_enlargement(self) -> None:
        """Stop vale anche a metà di una foto, che resta com'era e non è un errore."""
        asked = []

        def progress(i, _n, _name) -> bool:
            asked.append(i)
            return len(asked) < 3

        def big(_source, _factor, _rotation, stop) -> Path:
            while not stop():
                pass
            raise InterruptedError

        with mock.patch.object(upscale, "upscale", big):
            result = repository.upscale_into_library(
                self.catalog, [row["id"] for row in self.rows], 2, progress)
        self.assertEqual((result["done"], result["failed"], result["too_large"]), (0, 0, 0))
        self.assertEqual(asked, [1, 1, 1])


if __name__ == "__main__":
    unittest.main()
