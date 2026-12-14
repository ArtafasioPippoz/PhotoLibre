"""Dimensione minima dei volti: in percentuale del lato corto della foto."""
import unittest
from unittest import mock

import numpy as np
from PIL import Image

from photolibre import faces


class _Recognizer:
    def alignCrop(self, bgr, row):
        return bgr

    def feature(self, crop):
        return np.ones((1, 128), np.float32)


def _row(x, y, side):
    row = np.zeros(15, np.float32)
    row[:4] = (x, y, side, side)
    row[14] = 0.9
    return row


class FaceSizeTest(unittest.TestCase):
    def found(self, percent, size=(2000, 1000)):
        # Lato corto 1000 px: volti di 30, 50 e 200 pixel.
        rows = [_row(10, 10, 30), _row(300, 10, 50), _row(600, 10, 200)]
        with mock.patch.object(faces, "_load", return_value=(None, _Recognizer())), \
                mock.patch.object(faces, "_detect", return_value=rows), \
                mock.patch.object(faces, "MIN_PERCENT", faces.MIN_PERCENT):
            faces.set_min_percent(percent)
            return sorted(round(f.size) for f in faces.find(Image.new("RGB", size)))

    def test_percent_of_the_shorter_side(self):
        self.assertEqual(self.found(0), [30, 50, 200])     # resta il minimo tecnico di 24 px
        self.assertEqual(self.found(2), [30, 50, 200])     # 20 px
        self.assertEqual(self.found(4), [50, 200])         # 40 px
        self.assertEqual(self.found(10), [200])            # 100 px
        # Stessa soglia, foto più piccola: lo stesso volto conta di più.
        self.assertEqual(self.found(4, (1000, 500)), [30, 50, 200])

    def test_default(self):
        from photolibre import prefs
        self.assertEqual(prefs.DEFAULTS["faces"]["min_size"], 9)
        self.assertEqual(faces.MIN_PERCENT, 9.0)


class HiddenFacesTest(unittest.TestCase):
    """I volti sotto la soglia restano nel catalogo ma non si vedono, non si contano e
    non si raggruppano; abbassando la soglia ricompaiono."""

    def test_small_faces_hidden_not_deleted(self):
        import tempfile
        from pathlib import Path

        from photolibre import core

        saved = core.FACE_MIN_PERCENT
        self.addCleanup(core.set_face_min_percent, saved)
        with tempfile.TemporaryDirectory() as tmp:
            catalog = core.Catalog(Path(tmp) / "c.sqlite")
            self.addCleanup(catalog.close)
            catalog.conn.execute(
                "INSERT INTO photos (src_path, src_dir, file_name, size_bytes, width, height) "
                "VALUES ('/x/a.jpg', '/x', 'a.jpg', 1, 2000, 1000)")
            row = catalog.conn.execute("SELECT * FROM photos").fetchone()
            vector = np.ones(128, np.float32) / np.sqrt(128)
            found = [faces.Face((0.0, 0.0, 0.015, 0.03), 0.9, 30, vector),   # 3 %
                     faces.Face((0.5, 0.0, 0.1, 0.2), 0.9, 200, vector)]     # 20 %
            core.set_face_min_percent(0)
            with catalog.conn:
                catalog.set_faces(row, found)
            person = catalog.add_person("Anna")
            ids = [r["id"] for r in catalog.conn.execute("SELECT id FROM faces ORDER BY side")]
            catalog.move_faces([ids[0]], person)  # solo il volto piccolo ha il nome
            self.assertEqual(len(catalog.faces_of(row["id"])), 2)
            self.assertEqual([p["name"] for p in catalog.people()], ["Anna"])

            core.set_face_min_percent(9)
            catalog.refresh_face_counts()
            self.assertEqual([f["side"] for f in catalog.faces_of(row["id"])], [200])
            self.assertEqual(catalog.people(), [])          # Anna ha solo un volto piccolo
            self.assertEqual(catalog.photo_people(), {})
            self.assertEqual(core.face_counts(catalog), (1, 0))
            self.assertEqual(catalog.row(row["id"])["face_count"], 1)
            count = catalog.conn.execute("SELECT COUNT(*) FROM faces").fetchone()[0]
            self.assertEqual(count, 2)                       # nel catalogo c'è ancora

            core.set_face_min_percent(2)                     # soglia più bassa: ricompare
            catalog.refresh_face_counts()
            self.assertEqual([p["name"] for p in catalog.people()], ["Anna"])
            self.assertEqual(catalog.row(row["id"])["face_count"], 2)


if __name__ == "__main__":
    unittest.main()
