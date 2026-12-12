"""Cache delle miniature: tetto rispettato, file cambiati riletti, cache spenta.

    .venv/bin/python -m unittest tests.test_thumbs
"""
import os
import sys
import tempfile
import time
import unittest
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from PIL import Image  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from photolibre import thumbs  # noqa: E402

APP = QApplication.instance() or QApplication([])


class DiskCacheTest(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.folder = Path(self.tmp.name)

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def test_limit_deletes_least_used(self) -> None:
        cache = thumbs.DiskCache(self.folder / "cache", limit_mb=1)
        blob = b"x" * 15000  # sotto 1/50 del tetto: si salva
        for i in range(120):  # ~1,8 MB: oltre il tetto
            cache.put(f"{i:040x}", blob)
            if i == 0:
                old = time.time() - 3600  # la prima è la meno usata
                os.utime(cache._file(f"{0:040x}"), (old, old))
        cache.trim()
        self.assertLessEqual(cache.usage(), cache.limit)
        self.assertIsNone(cache.get(f"{0:040x}"))
        self.assertEqual(cache.get(f"{119:040x}"), blob)

    def test_key_follows_file_and_off_clears(self) -> None:
        photo = self.folder / "a.jpg"
        Image.new("RGB", (800, 600), "red").save(photo)
        key = thumbs.DiskCache.key(str(photo))
        time.sleep(0.01)
        Image.new("RGB", (800, 600), "blue").save(photo)
        os.utime(photo, None)
        self.assertNotEqual(thumbs.DiskCache.key(str(photo)), key)
        cache = thumbs.DiskCache(self.folder / "cache", limit_mb=8)
        cache.put("ab" * 20, b"data")
        cache.set_limit(0)
        self.assertEqual(cache.usage(), 0)
        cache.put("cd" * 20, b"data")  # spenta: non salva nulla
        self.assertEqual(cache.usage(), 0)

    def test_render_uses_and_fills_cache(self) -> None:
        saved = thumbs.disk
        thumbs.disk = thumbs.DiskCache(self.folder / "cache", limit_mb=8)
        try:
            photo = self.folder / "b.jpg"
            Image.new("RGB", (2000, 1000), "green").save(photo)
            image = thumbs.render(str(photo), 90, None, 140, 140)
            self.assertEqual((image.width(), image.height()), (70, 140))  # ruotata
            self.assertGreater(thumbs.disk.usage(), 0)
            big = thumbs.render(str(photo), 0, None, 1600, 1200)
            self.assertEqual(big.width(), 1600)
        finally:
            thumbs.disk = saved


if __name__ == "__main__":
    unittest.main()
