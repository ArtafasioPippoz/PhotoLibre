"""La ricerca trova le persone anche con un pezzo del nome.

    .venv/bin/python -m unittest tests.test_search_names
"""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from photolibre import search  # noqa: E402

NAMES = ["Mario Rossi", "Mario Bianchi", "Anna Mare", "Lucia"]
ROW = {"year": 2010, "month": 7, "city": None, "persons": None, "quality_note": None,
       "quality": None}


class PartialNameTest(unittest.TestCase):
    def test_first_name_finds_everyone_called_so(self) -> None:
        query = search.parse("mario", [], names=NAMES)
        self.assertEqual(query.text, "")  # non è una ricerca per contenuto
        self.assertTrue(query.matches(ROW, {"mario bianchi"}))
        self.assertTrue(query.matches(ROW, {"mario rossi", "lucia"}))
        self.assertFalse(query.matches(ROW, {"anna mare"}))

    def test_full_name_still_first(self) -> None:
        query = search.parse("Mario Rossi al mare", [], names=NAMES)
        self.assertEqual(query.names, ["Mario Rossi"])
        self.assertEqual(query.partial, [])
        self.assertFalse(query.matches(ROW, {"mario bianchi"}))

    def test_common_word_needs_a_capital(self) -> None:
        # "mare" è anche una parola della ricerca: in minuscolo resta il contenuto.
        self.assertEqual(search.parse("mare estate", [], names=NAMES).partial, [])
        self.assertEqual(search.parse("Mare", [], names=NAMES).partial,
                         [("Mare", ["Anna Mare"])])

    def test_several_people_and_short_pieces(self) -> None:
        query = search.parse("lucia e mario 2010", [], names=NAMES)
        self.assertEqual(query.names, ["Lucia"])
        self.assertTrue(query.matches(ROW, {"lucia", "mario rossi"}))
        self.assertFalse(query.matches(ROW, {"lucia"}))
        self.assertEqual(search.parse("mar", [], names=NAMES).partial, [])


if __name__ == "__main__":
    unittest.main()
