"""Traduttore della ricerca: senza modello resta il dizionario; con il modello la
frase passa a CLIP tradotta per intero.

    .venv/bin/python -m unittest tests.test_translate
"""
import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from photolibre import core, i18n, search, translate  # noqa: E402


class TranslateQueryTest(unittest.TestCase):
    def query(self, text: str):
        return search.parse(text, [], 40, [])

    def test_without_model_keeps_dictionary(self) -> None:
        q = self.query("spiaggia")
        before = q.english
        with mock.patch.object(translate, "available", return_value=False), \
                mock.patch.object(i18n, "language", return_value="it"):
            core._translate_query(q)
        self.assertEqual(q.english, before)

    def test_with_model_translates_whole_sentence(self) -> None:
        q = self.query("vecchia foto in bianco e nero")
        with mock.patch.object(translate, "available", return_value=True), \
                mock.patch.object(translate, "english", return_value="old black and white photo"), \
                mock.patch.object(i18n, "language", return_value="it"):
            core._translate_query(q)
        self.assertEqual(q.english, "old black and white photo")

    def test_english_interface_is_not_translated(self) -> None:
        q = self.query("old boat")
        with mock.patch.object(translate, "available", return_value=True), \
                mock.patch.object(translate, "english") as english, \
                mock.patch.object(i18n, "language", return_value="en"):
            core._translate_query(q)
        english.assert_not_called()

    @unittest.skipUnless(translate.available(), "modello non scaricato")
    def test_real_model(self) -> None:
        self.assertEqual(translate.english("barca").lower(), "boat")


if __name__ == "__main__":
    unittest.main()
