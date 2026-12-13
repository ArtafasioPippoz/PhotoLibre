"""Restauro con maschera: i punti indicati vengono ricostruiti, il resto non cambia.

    .venv/bin/python -m unittest tests.test_restore
"""
import os
import sys
import unittest
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from PIL import Image  # noqa: E402

from photolibre import restore  # noqa: E402


class InpaintTest(unittest.TestCase):
    def setUp(self):
        # Sfondo grigio uniforme con una riga di graffio rossa al centro.
        self.photo = Image.new("RGB", (40, 30), (120, 120, 120))
        for x in range(40):
            self.photo.putpixel((x, 15), (255, 0, 0))
        self.mask = Image.new("L", (40, 30), 0)
        for x in range(40):
            self.mask.putpixel((x, 15), 255)

    def test_scratch_is_repaired_towards_background(self):
        out = restore.inpaint(self.photo, self.mask)
        r, g, b = out.getpixel((20, 15))
        self.assertLess(r - g, 40)  # il rosso del graffio è sparito
        self.assertTrue(all(abs(c - 120) < 20 for c in (r, g, b)))

    def test_pixels_outside_mask_are_unchanged(self):
        out = restore.inpaint(self.photo, self.mask)
        self.assertEqual(out.getpixel((5, 2)), (120, 120, 120))

    def test_empty_mask_returns_copy(self):
        empty = Image.new("L", (40, 30), 0)
        out = restore.inpaint(self.photo, empty)
        self.assertEqual(out.tobytes(), self.photo.tobytes())

    def test_size_mismatch_is_refused(self):
        with self.assertRaises(ValueError):
            restore.inpaint(self.photo, Image.new("L", (10, 10), 255))


if __name__ == "__main__":
    unittest.main()
