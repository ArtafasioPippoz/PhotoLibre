"""Preferenze → Spazio su disco: «Svuota la cache all'uscita».

    .venv/bin/python -m unittest tests.test_cache_exit
"""
import os
import sys
import unittest
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from test_pages import APP, Window  # noqa: E402  le preferenze e la cache in una cartella temporanea

from photolibre import prefs, thumbs  # noqa: E402


def fill_cache() -> None:
    thumbs.configure(256)
    thumbs.disk.put("0123456789abcdef0123456789abcdef", b"x" * 1000)


class ClearOnExitTest(unittest.TestCase):
    def test_off_by_default_cache_stays(self) -> None:
        with Window() as window:
            self.assertFalse(prefs.get("cache")["clear_on_exit"])
            fill_cache()
            window.close()
            APP.processEvents()
            self.assertGreater(thumbs.disk.usage(), 0)

    def test_on_cache_emptied_when_closing(self) -> None:
        with Window() as window:
            prefs.update("cache", {"clear_on_exit": True})
            fill_cache()
            self.assertGreater(thumbs.disk.usage(), 0)
            window.close()
            APP.processEvents()
            self.assertEqual(thumbs.disk.usage(), 0)

    def test_checkbox_saved_in_preferences(self) -> None:
        with Window():
            for on in (True, False):
                values = self._dialog_values({"cache": {"thumbs_mb": 256, "clear_on_exit": on}})
                self.assertEqual(values["cache"], {"thumbs_mb": 256, "clear_on_exit": on})

    def _dialog_values(self, cache: dict) -> dict:
        from photolibre import tagging
        from photolibre.preferences import PreferencesDialog
        current = {"appearance": prefs.get("appearance"), "technical": False,
                   "guide": True, "quality": prefs.get("quality"),
                   "conversion": prefs.get("conversion"), "ai": tagging.default_settings(),
                   "editing": prefs.get("editing"), "faces": prefs.get("faces"), **cache}
        dialog = PreferencesDialog(None, current, "storage")
        try:
            return dialog.values()
        finally:
            dialog.deleteLater()
            APP.processEvents()


if __name__ == "__main__":
    unittest.main()
