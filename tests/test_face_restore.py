"""Restauro dei volti con GFPGAN in PyTorch: parametri, file e casi senza volto.

    .venv/bin/python -m unittest tests.test_face_restore

I test che richiedono il modello (photolibre/models/GFPGANv1.4.pth) si saltano se manca.
"""
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import torch  # noqa: E402
from PIL import Image  # noqa: E402

from photolibre import face_restore  # noqa: E402


class FaceRestoreTest(unittest.TestCase):
    def test_model_missing_is_reported(self):
        with mock.patch.object(face_restore, "MODEL", Path("/nonexistent/GFPGANv1.4.pth")):
            with self.assertRaises(FileNotFoundError):
                face_restore.restore_faces(Image.new("RGB", (32, 32)))

    def test_model_name_and_url_agree(self):
        self.assertTrue(face_restore.MODEL_URL.endswith(face_restore.MODEL_NAME))

    def test_feather_mask_is_full_inside_and_soft_at_edges(self):
        mask = face_restore._feather_mask(20, 100)
        self.assertEqual(mask.shape, (face_restore.SIZE, face_restore.SIZE))
        self.assertAlmostEqual(float(mask[266, 256]), 1.0, places=3)
        self.assertLess(float(mask[0, 0]), 0.5)

    def test_larger_outline_covers_more(self):
        small = face_restore._feather_mask(4, 60).sum()
        large = face_restore._feather_mask(4, 120).sum()
        self.assertGreater(large, small)

    def test_parameters_are_clamped_to_limits(self):
        self.assertEqual(face_restore._clamped("strength", 500), 100)
        self.assertEqual(face_restore._clamped("softness", -3), 2)
        self.assertEqual(face_restore._clamped("size", 10), 50)

    def test_target_is_next_to_source_and_numbered(self):
        with tempfile.TemporaryDirectory() as folder:
            source = Path(folder) / "IMG_1.jpg"
            source.write_bytes(b"x")
            first = face_restore.target_for(source)
            self.assertEqual(first.name, "IMG_1_restored.jpg")
            first.write_bytes(b"y")
            self.assertEqual(face_restore.target_for(source).name, "IMG_1_restored_2.jpg")

    @unittest.skipUnless(face_restore.available(), "modello GFPGAN non scaricato")
    def test_weights_load_strictly_and_keep_shape(self):
        net = face_restore._load()
        with torch.no_grad():
            out = net(torch.zeros(1, 3, face_restore.SIZE, face_restore.SIZE), randomize_noise=False)
        self.assertEqual(tuple(out.shape), (1, 3, face_restore.SIZE, face_restore.SIZE))

    @unittest.skipUnless(face_restore.available(), "modello GFPGAN non scaricato")
    def test_photo_without_faces_is_returned_unchanged(self):
        photo = Image.new("RGB", (400, 300), (90, 120, 150))
        out = face_restore.restore_faces(photo, strength=30, softness=10, size=80)
        self.assertEqual(out.tobytes(), photo.tobytes())

    @unittest.skipUnless(face_restore.available(), "modello GFPGAN non scaricato")
    def test_restore_file_writes_a_new_jpeg_and_keeps_the_original(self):
        with tempfile.TemporaryDirectory() as folder:
            source = Path(folder) / "foto.png"
            Image.new("RGB", (120, 90), (10, 200, 30)).save(source)
            before = source.read_bytes()
            target = face_restore.restore_file(source)
            self.assertEqual(target.name, "foto_restored.jpg")
            with Image.open(target) as opened:
                self.assertEqual(opened.size, (120, 90))
            self.assertEqual(source.read_bytes(), before)


if __name__ == "__main__":
    unittest.main()
