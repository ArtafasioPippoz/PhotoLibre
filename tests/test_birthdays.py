"""Compleanni: rubrica .vcf, date scritte a mano, eventi riconosciuti dalla data.

    .venv/bin/python -m unittest tests.test_birthdays
"""
import datetime as dt
import os
import sys
import tempfile
import unittest
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from photolibre import birthdays, core  # noqa: E402
import numpy as np  # noqa: E402

from photolibre import smart_events as se  # noqa: E402
from tests.test_smart_events import EVERYDAY, SIZE, Photos, kind  # noqa: E402

VCF = """BEGIN:VCARD\r
VERSION:3.0\r
N:Rossi;Mario;;;\r
FN:Mario Rossi\r
BDAY:1966-12-06\r
END:VCARD\r
BEGIN:VCARD\r
FN:Anna Bianchi\r
item1.BDAY;X-APPLE-OMIT-YEAR=1604:1604-03-01\r
END:VCARD\r
BEGIN:VCARD\r
N:Verdi;Luca\r
BDAY;VALUE=date:--0229\r
END:VCARD\r
BEGIN:VCARD\r
FN:Senza Data\r
END:VCARD\r
"""


class ContactsTest(unittest.TestCase):
    def test_vcf_and_names(self) -> None:
        contacts = birthdays.read_vcf(VCF)
        self.assertEqual(contacts, {"Mario Rossi": "1966-12-06", "Anna Bianchi": "--03-01",
                                    "Luca Verdi": "--02-29"})
        # ordine invertito, accenti, nome di battesimo unico
        found = birthdays.match(contacts, {1: "Rossi Mario", 2: "Anna", 3: "Lùca Verdi",
                                           4: "Paolo"})
        self.assertEqual({k: v[1] for k, v in found.items()},
                         {1: "1966-12-06", 2: "--03-01", 3: "--02-29"})

    def test_typed_dates(self) -> None:
        cases = {"6/12/1966": "1966-12-06", "06.12": "--12-06", "6 dicembre": "--12-06",
                 "6 dic 1966": "1966-12-06", "6/12/66": "1966-12-06", "1966-12-06": "1966-12-06",
                 "": None, "31/2": False, "boh": False}
        self.assertEqual({t: birthdays.parse_typed(t) for t in cases}, cases)
        self.assertEqual((birthdays.shown("--02-29"), birthdays.shown("1966-12-06")),
                         ("29/02", "06/12/1966"))

    def test_on_day(self) -> None:
        days = {1: "1966-12-06", 2: "--02-29"}
        self.assertEqual(birthdays.on_day(days, dt.date(2023, 2, 28)), [2])  # anno normale
        self.assertEqual(birthdays.on_day(days, dt.date(2023, 12, 9)), [])
        self.assertEqual(birthdays.on_day(days, dt.date(2023, 12, 9), 3), [1])
        self.assertEqual(birthdays.on_day(days, dt.date(2024, 1, 2), 30), [1])  # a cavallo d'anno

    def test_catalog_keeps_birthday_when_people_merge(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            catalog = core.Catalog(Path(tmp) / "c.sqlite")
            anna = catalog.add_person("Anna")
            group = catalog.add_person(None)
            catalog.set_birthday(group, "--03-01")
            catalog.conn.execute("INSERT INTO faces (photo_id, score, side, person_id) "
                                 "VALUES (1, 0.9, 80, ?)", (group,))
            self.assertEqual(catalog.name_person(group, "Anna"), anna)
            self.assertEqual(catalog.birthdays(), {anna: "--03-01"})
            self.assertEqual(catalog.clear_birthdays(), 1)  # Preferenze > Privacy
            self.assertEqual(catalog.birthdays(), {})


class OtherFormatsTest(unittest.TestCase):
    def test_outlook_and_google_csv(self) -> None:
        # Outlook in inglese: mese/giorno; 0/0/00 quando manca
        outlook = ("First Name,Middle Name,Last Name,Birthday\r\n"
                   "Mario,,Rossi,12/6/1966\r\nAnna,,Bianchi,0/0/00\r\n"
                   "Luca,,Verdi,4/9/2010\r\n")
        self.assertEqual(birthdays.read_csv(outlook),
                         {"Mario Rossi": "1966-12-06", "Luca Verdi": "2010-04-09"})
        # Outlook in italiano, con il punto e virgola: giorno/mese
        italian = "Nome;Cognome;Compleanno\nMario;Rossi;6/12/1966\n"
        self.assertEqual(birthdays.read_csv(italian), {"Mario Rossi": "1966-12-06"})
        # Google Contatti: data ISO, o senza anno
        google = ("Name,Given Name,Family Name,Nickname,Birthday\n"
                  "Mario Rossi,Mario,Rossi,Pippo,1966-12-06\n,Anna,Bianchi,,--03-01\n")
        self.assertEqual(birthdays.read_csv(google),
                         {"Mario Rossi": "1966-12-06", "Pippo": "1966-12-06",
                          "Anna Bianchi": "--03-01"})
        self.assertEqual(birthdays.read_csv("Nome,Cognome\nMario,Rossi\n"), {})

    def test_windows_contact(self) -> None:
        xml = ('<?xml version="1.0"?><c:contact xmlns:c="http://schemas.microsoft.com/Contact">'
               '<c:NameCollection><c:Name><c:FormattedName>Mario Rossi</c:FormattedName>'
               '<c:GivenName>Mario</c:GivenName><c:FamilyName>Rossi</c:FamilyName></c:Name>'
               '</c:NameCollection><c:DateCollection><c:Date c:ElementID="x">'
               '<c:Value>1966-12-06</c:Value><c:LabelCollection><c:Label>wab:Birthday'
               '</c:Label></c:LabelCollection></c:Date></c:DateCollection></c:contact>')
        self.assertEqual(birthdays.read_contact(xml), {"Mario Rossi": "1966-12-06"})
        with tempfile.TemporaryDirectory() as tmp:  # la cartella Contatti di Windows
            (Path(tmp) / "Mario Rossi.contact").write_text(xml, encoding="utf-16")
            (Path(tmp) / "Anna.contact").write_text(xml.replace("Mario Rossi", "Anna B")
                                                    .replace("1966-12-06", "1970-03-01"))
            both = {"Mario Rossi": "1966-12-06", "Anna B": "1970-03-01"}
            self.assertEqual(birthdays.read_file(Path(tmp)), both)
            self.assertEqual(birthdays.read_file(Path(tmp) / "Anna.contact"), both)

    def test_mac_contacts_archive(self) -> None:
        import sqlite3
        with tempfile.TemporaryDirectory() as tmp:
            archive = Path(tmp) / "Contatti.abbu"
            source = archive / "Sources" / "ABC"
            source.mkdir(parents=True)
            con = sqlite3.connect(source / "AddressBook-v22.abcddb")
            con.execute("CREATE TABLE ZABCDRECORD (ZFIRSTNAME, ZMIDDLENAME, ZLASTNAME, "
                        "ZNICKNAME, ZBIRTHDAY, ZBIRTHDAYYEARLESS, ZBIRTHDAYYEAR)")
            con.executemany("INSERT INTO ZABCDRECORD VALUES (?,?,?,?,?,?,?)", [
                ("Mario", None, "Rossi", None, -1075204800, 29332800.0, 1966),  # 6/12/1966
                ("Anna", None, None, "Annina", None, 5140800.0, None),  # 1/3, senza anno
                ("Senza", None, "Data", None, None, None, None)])
            con.commit()
            con.close()
            self.assertEqual(birthdays.read_file(archive),
                             {"Mario Rossi": "1966-12-06", "Anna": "--03-01",
                              "Annina": "--03-01"})


class SmartBirthdayTest(unittest.TestCase):
    def setUp(self) -> None:
        se._text_vectors = np.eye(SIZE, dtype=np.float32)  # niente CLIP vero

    def tearDown(self) -> None:
        se._text_vectors = None

    def test_birthday_from_the_date(self) -> None:
        p = Photos()
        # a casa, nessuna torta: il giorno del compleanno di Alessandro, che è nelle foto
        p.add("2024-04-09 18:00", city="Agrate", vector=EVERYDAY, person="Alessandro Rossi")
        # lo stesso giorno l'anno dopo, ma lui non c'è: niente
        p.add("2025-04-09 18:00", city="Agrate", vector=EVERYDAY, person="Bruno Neri")
        # una torta il sabato dopo il compleanno di Bruno: è il suo
        p.add("2025-06-14 18:00", city="Agrate", vector=kind("birthday"), person="Bruno Neri")
        # un concerto il giorno del compleanno resta un concerto
        p.add("2023-04-09 21:00", city="Brescia", vector=kind("concert"),
              person="Alessandro Rossi")
        p.people = {i: [(1 if name == "Alessandro Rossi" else 2, name)
                        for _pid, name in faces] for i, faces in p.people.items()}
        days = {1: "2010-04-09", 2: "--06-10"}
        found = [(x["name"], x["by_date"]) for x in p.propose(home={"Agrate"}, birthdays=days)]
        self.assertEqual(found, [("Concert in Brescia 2023", False),
                                 ("Birthday of Alessandro (14 years) in Agrate 2024", True),
                                 ("Birthday of Bruno in Agrate 2025", False)])


if __name__ == "__main__":
    unittest.main()
