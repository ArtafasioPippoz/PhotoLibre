"""Occhi rossi: il rosso si abbassa dentro al cerchio dell'occhio, il resto non cambia.

    .venv/bin/python -m unittest tests.test_red_eye
"""
import os
import sys
import tempfile
import unittest
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import numpy as np  # noqa: E402
from PIL import Image  # noqa: E402

from photolibre import red_eye, tools  # noqa: E402


def _canvas(colour) -> np.ndarray:
    """Una tela BGR float 100x100 di un solo colore."""
    return np.full((100, 100, 3), colour, dtype=np.float32)


class RedEyeTest(unittest.TestCase):
    def test_red_is_lowered_inside_the_eye(self):
        out = _canvas((100, 100, 100))  # grigio
        out[45:56, 45:56] = (40, 40, 200)  # pupilla rossa, BGR
        self.assertTrue(red_eye._correct_eye(out, 50, 50, 12, 1.0))
        centre = out[50, 50]
        self.assertLess(centre[2], 60)  # il rosso è sceso verso verde e blu
        self.assertEqual(centre[0], 40)  # blu e verde restano

    def test_pixels_far_from_the_eye_are_untouched(self):
        out = _canvas((100, 100, 100))
        out[45:56, 45:56] = (40, 40, 200)
        far = out[0, 0].copy()
        red_eye._correct_eye(out, 50, 50, 12, 1.0)
        np.testing.assert_array_equal(out[0, 0], far)

    def test_grey_eye_is_not_changed(self):
        out = _canvas((90, 90, 90))
        before = out.copy()
        self.assertFalse(red_eye._correct_eye(out, 50, 50, 12, 1.0))
        np.testing.assert_array_equal(out, before)

    def test_zero_strength_changes_nothing(self):
        out = _canvas((100, 100, 100))
        out[45:56, 45:56] = (40, 40, 200)
        before = out.copy()
        self.assertFalse(red_eye._correct_eye(out, 50, 50, 12, 0.0))
        np.testing.assert_array_equal(out, before)

    def test_strength_is_clamped(self):
        self.assertEqual(red_eye._clamped(500), 100)
        self.assertEqual(red_eye._clamped(-5), 0)

    def test_photo_without_faces_is_unchanged(self):
        image = Image.new("RGB", (120, 120), (80, 120, 200))
        fixed, count = red_eye.fix(image)
        self.assertEqual(count, 0)
        self.assertEqual(fixed.tobytes(), image.tobytes())

    def test_target_is_numbered_when_taken(self):
        with tempfile.TemporaryDirectory() as folder:
            source = Path(folder) / "IMG_1.jpg"
            self.assertEqual(red_eye.target_for(source).name, "IMG_1_eyes.jpg")
            (Path(folder) / "IMG_1_eyes.jpg").write_bytes(b"x")
            self.assertEqual(red_eye.target_for(source).name, "IMG_1_eyes_2.jpg")

    def test_file_without_red_eyes_writes_nothing(self):
        with tempfile.TemporaryDirectory() as folder:
            source = Path(folder) / "plain.jpg"
            Image.new("RGB", (120, 120), (80, 120, 200)).save(source, "JPEG")
            with self.assertRaises(tools.NothingToDo):
                red_eye.fix_file(source)
            self.assertFalse((Path(folder) / "plain_eyes.jpg").exists())


if __name__ == "__main__":
    unittest.main()
