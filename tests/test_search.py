"""Ricerca smart: "trova documenti" usa il gruppo della classificazione, il resto va a CLIP.

    .venv/bin/python -m unittest tests.test_search
"""
import os
import sys
import unittest
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from photolibre import search  # noqa: E402


class SearchTest(unittest.TestCase):
    def test_find_documents_uses_the_document_group(self):
        for raw in ("trova documenti", "trovami i documenti", "documenti", "find documents",
                    "cerca documenti", "mostra i documenti"):
            with self.subTest(raw=raw):
                query = search.parse(raw, [])
                self.assertEqual(query.group, search.DOCUMENT_GROUP)
                self.assertEqual(query.text, "")  # niente CLIP: solo il gruppo
                self.assertTrue(query.has_filters)

    def test_documents_with_a_place(self):
        query = search.parse("documenti di Roma", ["Roma"])
        self.assertEqual(query.group, search.DOCUMENT_GROUP)
        self.assertEqual(query.city, "Roma")
        self.assertEqual(query.text, "")

    def test_group_filter_matches_only_documents(self):
        query = search.parse("trova documenti", [])
        self.assertTrue(query.matches({"scene_group": "documento"}))
        self.assertFalse(query.matches({"scene_group": "paesaggio"}))
        self.assertFalse(query.matches({"scene_group": None}))

    def test_request_words_are_dropped_from_visual_searches(self):
        query = search.parse("trova la torta", [])
        self.assertEqual(query.text, "torta")
        self.assertEqual(query.english, "cake")
        self.assertIsNone(query.group)

    def test_visual_phrase_is_unchanged(self):
        query = search.parse("torta di compleanno", [])
        self.assertEqual(query.text, "torta di compleanno")
        self.assertEqual(query.english, "birthday cake")
        self.assertIsNone(query.group)

    def test_description_names_documents(self):
        self.assertIn("documents", search.parse("trova documenti", []).describe())


if __name__ == "__main__":
    unittest.main()
