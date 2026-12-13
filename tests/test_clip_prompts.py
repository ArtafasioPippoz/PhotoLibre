"""Frasi per CLIP: nelle Preferenze quelle predefinite si vedono tradotte, ma si salvano
(e arrivano a CLIP) in inglese.

    .venv/bin/python -m unittest tests.test_clip_prompts
"""
import os
import sys
import tempfile
import unittest
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from PySide6.QtWidgets import QApplication  # noqa: E402

from photolibre import i18n, prefs, tagging  # noqa: E402

APP = QApplication.instance() or QApplication([])


class ClipPromptsTest(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.saved_path, prefs.PATH = prefs.PATH, Path(self.tmp.name) / "user.json"
        self.saved_language = i18n.language()
        i18n.set_language("it")

    def tearDown(self) -> None:
        i18n.set_language(self.saved_language)
        prefs.PATH = self.saved_path
        self.tmp.cleanup()

    def test_every_default_prompt_is_translated(self) -> None:
        for lines in tagging.DEFAULT_PROMPTS.values():
            for line in lines:
                self.assertNotEqual(tagging.prompt_shown(line), line, line)
                self.assertEqual(tagging.prompt_for_clip(tagging.prompt_shown(line)), line)

    def test_own_lines_stay_as_written(self) -> None:
        self.assertEqual(tagging.prompt_shown("a red tractor"), "a red tractor")
        self.assertEqual(tagging.prompt_for_clip("a red tractor"), "a red tractor")

    def test_preferences_show_italian_and_save_english(self) -> None:
        from photolibre.preferences import PreferencesDialog
        settings = tagging.default_settings()
        settings["clip_prompts"]["mare"].append("a lighthouse on a cliff")
        current = {"appearance": prefs.get("appearance"), "technical": False,
                   "guide": True, "quality": prefs.get("quality"),
                   "conversion": prefs.get("conversion"), "ai": settings,
                   "cache": prefs.get("cache")}
        dialog = PreferencesDialog(None, current, "environment")
        shown = dialog.prompt_edits["mare"].toPlainText().splitlines()
        self.assertIn("una spiaggia di sabbia sul mare", shown)
        self.assertIn("a lighthouse on a cliff", shown)
        saved = dialog.values()["ai"]["clip_prompts"]
        self.assertEqual(saved["mare"], settings["clip_prompts"]["mare"])
        self.assertEqual(saved["interno"], tagging.DEFAULT_PROMPTS["interno"])
        dialog.deleteLater()


if __name__ == "__main__":
    unittest.main()
