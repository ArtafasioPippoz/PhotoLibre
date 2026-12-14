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


if __name__ == "__main__":
    unittest.main()
