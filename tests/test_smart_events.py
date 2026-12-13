"""Eventi intelligenti: gruppi per data, viaggi, nomi da tipo, luogo, cartella, persona.

CLIP qui non si carica: le descrizioni dei tipi sono vettori finti, uno per asse, e
una foto «di concerto» ha il vettore del concerto.

    .venv/bin/python -m unittest tests.test_smart_events
"""
import datetime as dt
import os
import sys
import unittest
from pathlib import Path

import numpy as np

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from photolibre import repository, smart_events as se  # noqa: E402

KEYS = [key for key, *_unused in se.KINDS]
SIZE = len(se.KINDS) + len(se.EVERYDAY)


def axis(n: int) -> np.ndarray:
    v = np.zeros(SIZE, np.float32)
    v[n] = 1
    return v


def kind(key: str) -> np.ndarray:
    return axis(KEYS.index(key))


EVERYDAY = axis(len(se.KINDS))  # «una foto qualsiasi a casa»


class Photos:
    """Righe finte come quelle del catalogo, con un numero crescente."""

    def __init__(self) -> None:
        self.rows, self.vectors, self.people = [], {}, {}

    def add(self, when: str, n: int = 4, city=None, folder="/x/DCIM", vector=None,
            minutes: int = 10, source="EXIF", person=None) -> list[int]:
        start = dt.datetime.fromisoformat(when)
        ids = []
        for k in range(n):
            photo_id = len(self.rows) + 1
            self.rows.append({
                "id": photo_id, "date_taken": str(start + dt.timedelta(minutes=k * minutes)),
                "date_source": source, "city": city, "country_code": "IT" if city else None,
                "origin_dir": folder, "event": None})
            if vector is not None:
                self.vectors[photo_id] = vector
            if person:
                self.people[photo_id] = [(1, person)]
            ids.append(photo_id)
        return ids

    def propose(self, **kw):
        return se.propose(self.rows, self.vectors, self.people,
                          repository.event_from_folder, **kw)


class SmartEventsTest(unittest.TestCase):
    def setUp(self) -> None:
        se._text_vectors = np.eye(SIZE, dtype=np.float32)

    def tearDown(self) -> None:
        se._text_vectors = None

    def test_groups_split_on_long_pauses_and_skip_file_dates(self) -> None:
        p = Photos()
        a = p.add("2023-05-01 10:00")
        b = p.add("2023-05-01 18:00")  # 8 ore dopo: un'altra uscita
        p.add("2023-05-02 10:00", source="creazione file")  # data del file: non vale
        p.add("2023-06-01 10:00", n=2)  # troppo poche
        groups = se.groups(p.rows)
        self.assertEqual([[r["id"] for r in g] for g in groups], [a, b])

    def test_days_in_the_same_place_away_from_home_are_one_trip(self) -> None:
        p = Photos()
        sea = p.add("2023-08-01 10:00", city="Rimini") + p.add("2023-08-02 11:00", city="Rimini")
        home = p.add("2023-08-10 10:00", city="Milano") + p.add("2023-08-11 10:00", city="Milano")
        groups = [[r["id"] for r in g] for g in se.groups(p.rows, {"Milano"})]
        self.assertIn(sea, groups)
        self.assertNotIn(home, groups)  # a casa ogni giornata è per conto suo
        self.assertEqual(len(groups), 3)

    def test_names_from_kind_place_person_and_folder(self) -> None:
        p = Photos()
        p.add("2023-07-06 21:00", city="Brescia", vector=kind("concert"))
        p.add("2024-04-09 16:00", city="Agrate", vector=kind("birthday"),
              person="Alessandro Rossi")
        p.add("2022-05-15 10:00", city="Pisa", vector=kind("trip"),
              folder="/x/2022-05 Gita a Pisa")
        p.add("2022-09-15 10:00", city="Agrate", vector=EVERYDAY)  # giornata qualsiasi
        p.add("2022-10-15 10:00", n=9, city="Bormio", vector=EVERYDAY)  # fuori casa
        p.add("2022-11-15 10:00", n=3, city="Lecco", vector=EVERYDAY)  # fuori, ma poche
        names = [x["name"] for x in p.propose(home={"Agrate"})]
        self.assertEqual(names, ["Gita a Pisa", "Bormio", "Concert in Brescia",
                                 "Birthday of Alessandro in Agrate"])

    def test_same_name_gets_the_year_and_existing_names_are_kept_apart(self) -> None:
        p = Photos()
        p.add("2022-08-01 10:00", city="Rimini", vector=kind("sea"))
        p.add("2023-08-01 10:00", city="Rimini", vector=kind("sea"))
        p.add("2024-12-25 10:00", vector=kind("christmas"))
        names = [x["name"] for x in p.propose(taken_names={"christmas"}, home=set())]
        self.assertEqual(names, ["Sea in Rimini 2022", "Sea in Rimini 2023", "Christmas 2024"])

    def test_web_search_only_for_public_events_with_a_town(self) -> None:
        p = Photos()
        p.add("2023-07-06 21:00", city="Brescia", vector=kind("concert"))
        p.add("2023-08-06 21:00", vector=kind("concert"))
        p.add("2023-09-06 12:00", city="Rimini", vector=kind("sea"))
        found = p.propose(home=set())
        url = se.search_url(found[0])
        self.assertIn("duckduckgo.com", url)
        self.assertIn("Brescia", url)
        self.assertIn("06%2F07%2F2023", url)
        self.assertIsNone(se.search_url(found[1]))  # senza città non trova niente
        self.assertIsNone(se.search_url(found[2]))  # il mare non si cerca

    def test_folder_names_without_dates_in_words_and_phone_folders(self) -> None:
        for folder, event in (("5 luglio 2025", ""), ("Mare agosto 2019", "Mare"),
                              ("iPhone", ""), ("Camera Uploads", ""), ("Google Foto", ""),
                              ("@Recycle", ""), ("Cena da Agostino", "Cena da Agostino"),
                              ("Maggiore lago", "Maggiore lago")):
            self.assertEqual(repository.event_from_folder(folder), event, folder)

    def test_dialog_sets_only_ticked_rows_with_their_names(self) -> None:
        from PySide6.QtCore import Qt
        from PySide6.QtWidgets import QApplication
        from photolibre.smart_events_dialog import SmartEventsDialog
        QApplication.instance() or QApplication([])
        p = Photos()
        p.add("2023-07-06 21:00", city="Brescia", vector=kind("concert"))
        p.add("2023-09-06 12:00", city="Rimini", vector=kind("sea"))
        found = p.propose(home=set())
        dialog = SmartEventsDialog(found, {r["id"]: ("", 0) for r in p.rows})
        self.assertIsNotNone(dialog.table.cellWidget(0, 4))  # «Cerca sul web» sul concerto
        self.assertIsNone(dialog.table.cellWidget(1, 4))
        dialog.table.item(0, 0).setText("Vasco a Brescia")
        dialog.table.item(1, 0).setCheckState(Qt.CheckState.Unchecked)
        self.assertEqual(dialog.chosen(), [("Vasco a Brescia", found[0]["ids"])])


if __name__ == "__main__":
    unittest.main()
