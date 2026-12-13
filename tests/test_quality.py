"""Punteggio di qualità: 100 solo per foto davvero buone; i punteggi vecchi si
ricalcolano senza rifare l'analisi.

    .venv/bin/python -m unittest tests.test_quality
"""
import sys
import tempfile
import unittest
from pathlib import Path

import numpy as np
from PIL import Image, ImageFilter

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from photolibre import core, visual  # noqa: E402


def scene(side: int = 2400) -> Image.Image:
    """Foto finta con dettaglio fine, contrasto pieno ed esposizione media."""
    rng = np.random.default_rng(1)
    base = rng.integers(0, 256, (side // 8, side // 8, 3), dtype=np.uint8)
    img = Image.fromarray(base).resize((side, side * 3 // 4), Image.Resampling.NEAREST)
    return img


class QualityTest(unittest.TestCase):
    def score(self, img: Image.Image, path: Path) -> dict:
        img.save(path, quality=92)
        opened, pixels = visual.open_image(path)
        return visual.quality(opened, pixels)

    def test_blurred_scores_lower_than_sharp(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            sharp = self.score(scene(), Path(tmp, "a.jpg"))
            soft = self.score(scene().filter(ImageFilter.GaussianBlur(4)), Path(tmp, "b.jpg"))
        self.assertGreater(sharp["quality"], soft["quality"] + 20)
        self.assertIn("sfocata", soft["quality_note"])
        self.assertEqual(sharp["version"], core.QUALITY_VERSION)

    def test_small_photo_is_never_perfect(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            small = self.score(scene(640), Path(tmp, "c.jpg"))
        self.assertLess(small["quality"], 90)

    def test_outdated_rows(self) -> None:
        rows = [{"quality": 100, "quality_v": None, "rating": None},
                {"quality": 80, "quality_v": core.QUALITY_VERSION, "rating": None},
                {"quality": None, "quality_v": None, "rating": None},
                {"quality": 100, "quality_v": 1, "rating": core.RATE_DISCARD}]
        self.assertEqual(core.outdated_quality(rows), [rows[0]])


if __name__ == "__main__":
    unittest.main()
