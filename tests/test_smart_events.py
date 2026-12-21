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
            minutes: int = 10, source="EXIF", person=None, country=None) -> list[int]:
        start = dt.datetime.fromisoformat(when)
        ids = []
        for k in range(n):
            photo_id = len(self.rows) + 1
            self.rows.append({
                "id": photo_id, "date_taken": str(start + dt.timedelta(minutes=k * minutes)),
                "date_source": source, "city": city, "country_code": country or ("IT" if city else None),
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
        # sempre con il luogo e l'anno
        self.assertEqual(names, ["Gita a Pisa 2022", "Bormio 2022", "Concert in Brescia 2023",
                                 "Birthday of Alessandro in Agrate 2024"])

    def test_sources_can_be_switched_off(self) -> None:
        p = Photos()
        p.add("2023-07-06 21:00", n=9, city="Brescia", vector=kind("concert"))
        p.add("2022-05-15 10:00", city="Pisa", vector=kind("trip"), folder="2022-05 Gita a Pisa")
        names = [x["name"] for x in p.propose(home=set(), use={"kind"})]
        self.assertEqual(names, ["Trip 2022", "Concert 2023"])  # né luogo né cartella
        names = [x["name"] for x in p.propose(home=set(), use={"folders", "place"})]
        self.assertEqual(names, ["Gita a Pisa 2022", "Brescia 2023"])

    def test_folders_also_without_camera_dates(self) -> None:
        p = Photos()
        a = p.add("2012-05-03 10:00", folder="/x/Gita Pixar 2012")
        a += p.add("2012-05-05 10:00", folder="/x/Gita Pixar 2012")  # stessa cartella
        b = p.add("2020-01-01 10:00", folder="/x/feb2000/compleanno", source="creazione file")
        c = p.add("2019-03-01 10:00", folder="/x/roma/1_giorno", city="Rome", country="IT")
        c += p.add("2019-03-02 10:00", folder="/x/roma/2_giorno", source="creazione file")
        p.add("2019-05-01 10:00", folder="/x/2019-05-01/.picasaoriginals",
              source="creazione file")
        found = p.propose(use={"folders", "place"}, home=set())
        self.assertEqual([(x["name"], sorted(x["ids"])) for x in found],
                         [("Compleanno 2000", b), ("Gita Pixar 2012", a), ("Roma 2019", c)])
        self.assertEqual(p.propose(use={"place"}, home=set()), [])

    def test_year_of_the_event_even_if_the_name_has_another(self) -> None:
        self.assertEqual(se.full_name("The Mix (1991)", None, dt.datetime(2017, 11, 7)),
                         "The Mix (1991) 2017")

    def test_holidays_can_be_switched_off(self) -> None:
        p = Photos()
        p.add("2023-12-25 12:00", city="Agrate", vector=EVERYDAY)
        self.assertEqual(p.propose(home={"Agrate"}, use={"place"}), [])

    def test_place_from_the_photos_that_have_it(self) -> None:
        p = Photos()
        p.add("2023-07-06 21:00", n=2, city="Brescia", vector=kind("concert"))
        p.add("2023-07-06 21:30", n=6, vector=kind("concert"))
        self.assertEqual([x["name"] for x in p.propose(home=set())],
                         ["Concert in Brescia 2023"])

    def test_holidays_from_the_date(self) -> None:
        self.assertEqual([se.easter(y) for y in (2024, 2025, 2026)],
                         [dt.date(2024, 3, 31), dt.date(2025, 4, 20), dt.date(2026, 4, 5)])
        p = Photos()
        p.add("2023-12-25 12:00", city="Agrate", vector=EVERYDAY)  # a casa, niente di speciale
        p.add("2023-12-31 23:30", city="Agrate", vector=kind("party"))  # Capodanno del 2024
        p.add("2024-04-01 12:00", city="Lecco", vector=kind("mountains"))  # Pasquetta
        p.add("2024-08-15 12:00", city="Rimini", vector=kind("sea"))
        p.add("2024-12-25 21:00", city="Milano", vector=kind("concert"))  # resta un concerto
        names = [x["name"] for x in p.propose(home={"Agrate"})]
        self.assertEqual(names, ["Christmas in Agrate 2023", "New Year's Eve in Agrate 2024",
                                 "Easter Monday in Lecco 2024", "Ferragosto in Rimini 2024",
                                 "Concert in Milano 2024"])

    def test_holiday_abroad_joins_the_days(self) -> None:
        p = Photos()
        p.add("2023-01-10 12:00", n=40, city="Agrate")  # casa: l'Italia
        p.add("2024-07-01 10:00", city="Barcelona", country="ES", vector=kind("trip"))
        p.add("2024-07-02 10:00", city="Valencia", country="ES", vector=kind("sea"))
        p.add("2024-07-03 10:00", n=6, city="Barcelona", country="ES", vector=EVERYDAY)
        p.add("2024-07-04 21:00", city="Madrid", country="ES", vector=kind("concert"))
        p.add("2024-09-04 21:00", city="Madrid", country="ES", vector=kind("concert"))
        found = p.propose(home={"Agrate"})
        # i giorni di fila in Spagna sono una vacanza sola, anche in città diverse; un
        # concerto all'estero, da solo, resta un concerto
        self.assertEqual([(x["name"], len(x["ids"])) for x in found],
                         [("Holiday in Barcelona 2024", 18), ("Concert in Madrid 2024", 4)])

    def test_same_name_gets_the_year_and_existing_names_are_kept_apart(self) -> None:
        p = Photos()
        p.add("2022-08-01 10:00", city="Rimini", vector=kind("sea"))
        p.add("2023-08-01 10:00", city="Rimini", vector=kind("sea"))
        p.add("2024-12-25 10:00", vector=kind("christmas"))
        p.add("2024-07-01 10:00", vector=kind("sea"))  # mare senza luogo: il tipo
        names = [x["name"] for x in p.propose(taken_names={"christmas"}, home=set())]
        # al mare il nome è il luogo
        self.assertEqual(names, ["Rimini 2022", "Rimini 2023", "Sea 2024", "Christmas 2024"])
        # un nome già usato con l'anno: si aggiunge la data
        names = [x["name"] for x in p.propose(taken_names={"Rimini 2022"}, home=set())]
        self.assertEqual(names[:2], ["Rimini 2022-08-01", "Rimini 2023"])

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
                              ("Maggiore lago", "Maggiore lago"),
                              ("20090913 Mar Morto", "Mar Morto"), ("feb2000", ""),
                              ("12 mar - Gita", "Gita")):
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

    def test_dialog_merges_and_ticks_selected_rows(self) -> None:
        from PySide6.QtCore import QItemSelectionModel, Qt
        from PySide6.QtWidgets import QApplication
        from photolibre.smart_events_dialog import SmartEventsDialog
        QApplication.instance() or QApplication([])
        p = Photos()
        p.add("2023-07-06 21:00", city="Brescia", vector=kind("concert"))
        p.add("2023-07-08 10:00", city="Rimini", vector=kind("sea"))
        p.add("2023-07-09 10:00", n=6, city="Riccione", vector=kind("sea"))
        found = p.propose(home=set())
        self.assertEqual([f["name"] for f in found], ["Concert in Brescia 2023", "Rimini 2023",
                                                     "Riccione 2023"])
        sea = found[1]["ids"] + found[2]["ids"]
        dialog = SmartEventsDialog(found, {r["id"]: ("", 0) for r in p.rows})
        # Una finestra propria e la selezione azzerata: così il test non dipende da
        # quello che i test precedenti hanno lasciato con il fuoco e le selezioni.
        dialog.show()
        dialog.table.clearSelection()
        dialog.table.item(1, 0).setText("Vacanza al mare")  # nome scritto prima di unire
        dialog.table.item(0, 0).setCheckState(Qt.CheckState.Unchecked)
        model = dialog.table.selectionModel()
        dialog.table.selectRow(1)
        model.select(dialog.table.model().index(2, 0), QItemSelectionModel.SelectionFlag.Select
                     | QItemSelectionModel.SelectionFlag.Rows)
        self.assertTrue(dialog.merge_button.isEnabled())
        self.assertFalse(dialog.rename_button.isEnabled())
        dialog.merge_selected()
        self.assertEqual(dialog.table.rowCount(), 2)
        merged = dialog.proposals[1]
        self.assertEqual(merged["city"], "Riccione")  # il gruppo più grande
        self.assertEqual(dialog.table.item(1, 3).text(),
                         "merged: Vacanza al mare + Riccione 2023")
        self.assertEqual(dialog.chosen(), [("Vacanza al mare", sea)])
        # la spunta tolta prima dell'unione resta tolta; poi si rimette dalla barra
        dialog.table.selectRow(0)
        dialog.toggle_selected()
        self.assertEqual(len(dialog.chosen()), 2)


if __name__ == "__main__":
    unittest.main()
