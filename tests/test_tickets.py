"""Biglietti in PDF e copertine degli eventi.

    .venv/bin/python -m unittest tests.test_tickets
"""
import datetime as dt
import os
import sys
import tempfile
import unittest
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from PIL import Image  # noqa: E402

from photolibre import core, repository, smart_events, tickets  # noqa: E402

# Il testo come lo estrae pypdf da un biglietto stampa@casa (dati inventati).
TICKET = """Il tuo biglietto
Codice stampa@casa:
Numero ordine:
37,95 EUR
Data ordine: 27.05.2025 18:48
I Ladri di Mele
Arena Verde  Brescia
Data: 13 Agosto 2026 Ore: 20:30
Posto Unico
"""

# La pagina «I miei eventi» salvata in PDF: un evento futuro con luogo, uno annullato
# (ripetuto poi tra i passati senza dirlo), due passati, uno dei quali due volte.
MY_EVENTS = """TicketOne
I miei ordini
Gli Aironi
domenica, 18/04/2027, 21:00
1 Biglietto
Metodo di consegna:stampa@casa
Numero d'ordine: 1303605892
Teatro Nuovo
MILANO
tra 126 giorni
Banda Larga
lunedì, 09/05/2022, 21:00
Stato:
 Annullato
Coro Alpino
domenica, 06/07/2025, 21:30
Stato:
 Annullato
Banda Larga
lunedì, 09/05/2022, 21:00
Banda Larga
lunedì, 09/05/2022, 21:00
Coro Alpino
domenica, 06/07/2025, 21:30
Quartetto Blu
martedì, 07/11/2023, 20:30
"""


class TextTest(unittest.TestCase):
    def test_print_at_home_ticket(self) -> None:
        [event] = tickets.from_text(TICKET)
        self.assertEqual((event["artist"], event["venue"], event["city"], event["start"]),
                         ("I Ladri di Mele", "Arena Verde", "Brescia",
                          dt.datetime(2026, 8, 13, 20, 30)))

    def test_artist_after_the_seal(self) -> None:
        """L'artista viene subito dopo il sigillo: non il nome di chi ha comprato, non il
        tour, non «Apertura porte», non l'indirizzo."""
        text = """DATI ORDINE
Codice stampa@casa
Mario Rossi
20 Webshop TktID: 0570209388 Sigillo Fiscale: 2891ee
Mario Rossi
Gli Aironi
Tour d'estate ‘27
Apertura porte ore 18.15
Via Roma 19D
Teatro Nuovo  Lucca
Data: 30 Luglio 2027 Ore: 21:00"""
        [event] = tickets.from_text(text)
        self.assertEqual((event["artist"], event["venue"], event["city"]),
                         ("Gli Aironi", "Teatro Nuovo", "Lucca"))
        # su un biglietto per un'altra persona c'è anche il suo nome: tra le candidate
        other = text.replace("Mario Rossi\nGli Aironi", "Anna Bianchi\nGli Aironi")
        self.assertEqual(tickets.from_text(other)[0]["candidates"][:2],
                         ["Anna Bianchi", "Gli Aironi"])

    def test_other_documents_are_not_tickets(self) -> None:
        """Una ricevuta con data e ora non è un biglietto."""
        receipt = "Ricevuta di pagamento\nMensa scolastica\nlunedì, 09/05/2022, 21:00\nEuro 30"
        self.assertEqual(tickets.from_text(receipt), [])

    def test_my_events_page_without_cancelled(self) -> None:
        found = [(e["artist"], e["venue"], e["city"], e["start"].date().isoformat())
                 for e in tickets.from_text(MY_EVENTS)]
        self.assertEqual(found, [
            ("Gli Aironi", "Teatro Nuovo", "Milano", "2027-04-18"),
            # annullato una volta e comprato due: ne resta uno
            ("Banda Larga", "", "", "2022-05-09"),
            ("Quartetto Blu", "", "", "2023-11-07"),
        ])

    def test_photos_of_the_evening(self) -> None:
        rows = [{"id": i, "date_taken": when, "date_source": source}
                for i, (when, source) in enumerate([
                    ("2026-08-13 10:00:00", "EXIF"),      # la mattina: no
                    ("2026-08-13 19:45:00", "EXIF"),      # la coda
                    ("2026-08-13 22:40:00", "EXIF"),
                    ("2026-08-13 23:55:00", "EXIF"),      # il bis, dopo le tre ore
                    ("2026-08-13 21:00:00", "creazione file"),  # data del file: no
                    ("2026-08-14 00:30:00", "EXIF")], 1)]   # il ritorno a casa: no
        self.assertEqual(tickets.photos_of(rows, dt.datetime(2026, 8, 13, 20, 30)), [2, 3, 4])
        # alle 22: il concerto passa la mezzanotte, la foto delle 00:30 c'è
        self.assertEqual(tickets.photos_of(rows, dt.datetime(2026, 8, 13, 22, 0)), [3, 4, 6])
        # senza l'ora: la sera, non la mattina
        self.assertEqual(tickets.photos_of(rows, dt.datetime(2026, 8, 13, 20), timed=False),
                         [2, 3, 4, 6])
        # una schermata del telefono quella sera non è una foto del concerto
        screenshot = {"id": 9, "date_taken": "2026-08-13 21:10:00", "date_source": "EXIF",
                      "camera_model": None, "file_name": "a.jpg", "width": 1080, "height": 2400}
        photo = {**screenshot, "id": 10, "camera_model": "iPhone 15"}
        self.assertEqual(tickets.photos_of([screenshot, photo],
                                           dt.datetime(2026, 8, 13, 20, 30)), [10])
        poster = Image.new("RGB", (50, 50), "red")
        # lo stesso concerto anche dalla pagina «I miei eventi», senza locandina: uno solo
        [p] = tickets.propose([{"artist": "I Ladri di Mele", "venue": "", "city": "",
                                "start": dt.datetime(2026, 8, 13, 20, 30), "poster": None,
                                "file": "/x/miei.pdf"},
                               {"artist": "I Ladri di Mele", "venue": "Arena Verde",
                                "city": "Brescia", "start": dt.datetime(2026, 8, 13, 20, 30),
                                "poster": poster, "file": "/x/t.pdf"}], rows,
                              {"i ladri di mele"})
        self.assertEqual(p["name"], "I Ladri di Mele in Brescia 2026")  # luogo e anno
        self.assertEqual(p["ids"], [2, 3, 4])
        self.assertIs(p["poster"], poster)
        self.assertEqual(smart_events.why(p), "ticket: Arena Verde, Brescia · 20:30")
        self.assertIn("Ladri+di+Mele+Brescia+13%2F08%2F2026+setlist",
                      smart_events.search_url(p))


class FakePage:
    """Quanto poster() usa di una pagina pypdf: le immagini e dove sono disegnate."""

    class Picture:
        def __init__(self, name, image):
            self.name, self.image = name, image

    def __init__(self, placed):
        self.placed = placed  # (nome, immagine, x, y, larghezza, altezza)
        self.images = [self.Picture(f"{n}.png", im) for n, im, *_rest in placed]

    texts: list = []  # (testo, x, y) per la pagina «I miei eventi»

    def extract_text(self, visitor_operand_before, visitor_text=None):
        for name, _image, x, y, w, h in self.placed:
            visitor_operand_before(b"Do", [f"/{name}"], [w, 0, 0, h, x, y], None)
        for text, x, y in self.texts if visitor_text else ():
            visitor_text(text, [1, 0, 0, 1, 0, 0], [1, 0, 0, 1, x, y], None, 10)
        return ""


class PosterTest(unittest.TestCase):
    def test_cut_titles_of_the_my_events_page(self) -> None:
        cases = {"The Pineapple Thief + Special gu…": "The Pineapple Thief",
                 "Stewart Copeland - The Police D…": "Stewart Copeland",
                 "The Musical Box 'A Genesis Extr…": "The Musical Box",
                 "Andrea Pucci in 30 anni...e non s…": "Andrea Pucci in 30 anni",
                 "Kraftwerk 3-D - The Mix (1991)": "Kraftwerk 3-D - The Mix (1991)"}
        self.assertEqual({t: tickets._uncut(t) for t in cases}, cases)

    def test_pictures_of_the_my_events_cards(self) -> None:
        """Nella pagina «I miei eventi» ogni scheda ha la foto sopra la data; una scheda
        senza foto (non caricata) resta senza, e la foto della vicina non le va."""
        def picture(colour):
            image = Image.new("RGB", (222, 222), colour)
            image.paste((255, 255, 255), (0, 0, 60, 60))
            return image
        banner = Image.new("RGB", (1054, 408), "green")  # largo: sconfina nella scheda a destra
        banner.paste((255, 255, 255), (0, 0, 60, 60))
        page = FakePage([("frame", Image.new("RGB", (334, 296), (60, 60, 60)), 328, 5954, 334, 296),
                         ("blur", Image.effect_noise((1732, 1488), 40).convert("RGB"),
                          -371, 5402, 1732, 1488),  # lo sfondo sfocato, grande come la pagina
                         ("a", picture("red"), 404, 6056, 180, 180),
                         ("c", banner, 845, 6044, 527, 204),
                         ("b", picture("blue"), 1478, 6056, 180, 180)])
        page.texts = [("giovedì, 13/07/2017, 21", 352, 5978),
                      ("martedì, 07/11/2017, 19", 709, 5978),  # senza foto
                      ("venerdì, 04/05/2018, 21", 1067, 5978),  # il banner, tagliato
                      ("sabato, 05/05/2018, 21", 1424, 5978)]
        found = tickets.card_pictures(page)
        self.assertEqual([(key, im.getpixel((100, 100))) for key, im in found],
                         [((2017, 7, 13, 21), (255, 0, 0)), ((2018, 5, 4, 21), (0, 128, 0)),
                          ((2018, 5, 5, 21), (0, 0, 255))])
        self.assertLess(found[1][1].width, 1054)  # solo la parte che si vede nella scheda

    def test_poster_rebuilt_from_tiles(self) -> None:
        """Una locandina divisa in quattro riquadri si rimette insieme; lo sfondo chiaro,
        la striscia del codice a barre e un'immagine lontana restano fuori."""
        def tile(colour):  # un colore con un segno: le tinte unite sono riquadri vuoti
            picture = Image.new("RGB", (200, 200), colour)
            picture.paste((255, 255, 255), (190, 190, 200, 200))
            return picture

        page = FakePage([
            ("bg", Image.new("RGB", (400, 200), (250, 250, 250)), 0, 600, 400, 200),
            ("bar", Image.new("RGB", (600, 90), "black"), 20, 760, 240, 36),
            ("logo", tile("gray"), 0, 355, 187, 187),
            ("a", tile("red"), 275, 234, 150, 150), ("b", tile("green"), 425, 234, 150, 150),
            ("c", tile((60, 60, 255)), 275, 84, 150, 150), ("d", tile("purple"), 425, 84, 150, 150)])
        poster = tickets.poster(page)
        self.assertEqual(poster.size, (400, 400))
        # una locandina chiara (fondo bianco) vale lo stesso, senza i bordi bianchi;
        # lo sfondo che copre la pagina no
        light = Image.new("RGB", (200, 200), "white")
        light.paste((200, 30, 30), (60, 60, 200, 200))
        white = FakePage([
            ("page", Image.new("RGB", (800, 1100), (240, 240, 240)), 0, 0, 595, 842),
            ("a", light, 275, 234, 150, 150), ("b", light.transpose(0), 425, 234, 150, 150)])
        self.assertEqual(tickets.poster(white).size, (280, 140))
        self.assertEqual([poster.getpixel(p) for p in [(100, 100), (300, 100), (100, 300)]],
                         [(255, 0, 0), (0, 128, 0), (60, 60, 255)])


class CoverTest(unittest.TestCase):
    def test_best_photo_chosen_and_ticket_cover(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            catalog = core.Catalog(Path(tmp) / "repository.sqlite")
            ids = []
            for n, (quality, rating) in enumerate([(90, None), (60, None), (95, core.RATE_DISCARD),
                                                   (50, None)]):
                ids.append(catalog.conn.execute(
                    "INSERT INTO photos (src_path, src_dir, file_name, date_taken, event, "
                    "quality, rating) VALUES (?, '/x', ?, ?, 'Festa', ?, ?)",
                    (f"/x/{n}.jpg", f"{n}.jpg", f"2024-05-0{n + 1} 10:00:00", quality,
                     rating)).lastrowid)
            catalog.conn.commit()
            # senza persone vince la qualità (la scartata non conta)
            self.assertEqual(repository.best_photo(catalog, "Festa"), ids[0])
            # due persone conosciute battono 30 punti di qualità; una sconosciuta no
            anna, bruno = catalog.add_person("Anna"), catalog.add_person("Bruno")
            nobody = catalog.conn.execute("INSERT INTO people (name) VALUES (NULL)").lastrowid
            for person in (anna, bruno):
                catalog.conn.execute("INSERT INTO faces (photo_id, score, side, person_id) "
                                     "VALUES (?, 0.9, 80, ?)", (ids[1], person))
            for _n in range(3):
                catalog.conn.execute("INSERT INTO faces (photo_id, score, side, person_id) "
                                     "VALUES (?, 0.9, 80, ?)", (ids[3], nobody))
            catalog.conn.commit()
            covers = repository.event_covers(catalog)
            self.assertEqual(covers["Festa"]["photo"], ids[1])
            self.assertEqual(repository.best_photo(catalog, "Festa"), ids[1])
            # scelta a mano
            repository.set_cover(catalog, "Festa", photo_id=ids[3])
            self.assertEqual(repository.event_covers(catalog)["Festa"]["photo"], ids[3])
            # la locandina vince, e si cancella tornando all'automatica
            repository.set_cover(catalog, "Festa", image=Image.new("RGB", (40, 40), "red"))
            path = repository.event_covers(catalog)["Festa"]["file"]
            self.assertTrue(path.exists())
            repository.set_cover(catalog, "Festa")
            self.assertFalse(path.exists())
            self.assertEqual(repository.event_covers(catalog)["Festa"]["photo"], ids[1])

    def test_ticket_without_town_takes_it_from_the_photos(self) -> None:
        rows = [{"id": n, "date_taken": f"2026-08-13 21:0{n}:00", "date_source": "EXIF",
                 "camera_model": "iPhone", "file_name": "a.jpg", "city": "Brescia",
                 "width": 100, "height": 80} for n in (1, 2, 3)]
        [p] = tickets.propose([{"artist": "Caparezza", "venue": "", "city": "",
                                "start": dt.datetime(2026, 8, 13, 20, 30)}], rows)
        self.assertEqual(p["name"], "Caparezza in Brescia 2026")

    def test_poster_of_that_evening_is_the_cover(self) -> None:
        """Una locandina salvata nella cartella «Copertine eventi» fa da copertina a ogni
        evento di quella sera (anche dopo mezzanotte), e sciogliendo l'evento resta."""
        import datetime as dt
        with tempfile.TemporaryDirectory() as tmp:
            library = Path(tmp) / "Libreria"
            catalog = core.Catalog(library / ".photolibre" / "repository.sqlite")
            for n, (when, event) in enumerate([("2026-08-13 21:30:00", "Concerto a Brescia"),
                                               ("2026-08-14 00:40:00", "Concerto a Brescia"),
                                               ("2026-08-20 12:00:00", "Mare")]):
                catalog.conn.execute(
                    "INSERT INTO photos (src_path, src_dir, file_name, date_taken, date_source, "
                    "event, quality) VALUES (?, '/x', ?, ?, 'EXIF', ?, 50)",
                    (f"/x/{n}.jpg", f"{n}.jpg", when, event))
            catalog.conn.commit()
            poster = repository.save_poster(catalog, dt.datetime(2026, 8, 13, 20, 30),
                                            "Caparezza", Image.new("RGB", (30, 30), "red"))
            self.assertIn(poster.parent.name, core.COVER_FOLDERS)  # secondo la lingua
            self.assertEqual(poster.name, "2026-08-13 Caparezza.jpg")
            covers = repository.event_covers(catalog)
            self.assertEqual(covers["Concerto a Brescia"], {"file": poster})
            self.assertIn("photo", covers["Mare"])
            # una foto scelta a mano vince sulla locandina; tornando all'automatica, la
            # locandina c'è ancora
            repository.set_cover(catalog, "Concerto a Brescia", photo_id=1)
            self.assertIn("photo", repository.event_covers(catalog)["Concerto a Brescia"])
            repository.set_cover(catalog, "Concerto a Brescia", file=poster)
            repository.set_cover(catalog, "Concerto a Brescia")
            self.assertTrue(poster.exists())
            # se è la copertina dell'evento del concerto, la gita di quel giorno non la prende
            catalog.conn.execute(
                "INSERT INTO photos (src_path, src_dir, file_name, date_taken, date_source, "
                "event, quality) VALUES ('/x/9.jpg', '/x', '9.jpg', '2026-08-13 11:00:00', "
                "'EXIF', 'Gita', 50)")
            catalog.conn.commit()
            repository.add_event(catalog, "Gita")
            self.assertIn("file", repository.event_covers(catalog)["Gita"])
            repository.set_cover(catalog, "Concerto a Brescia", file=poster)
            self.assertIn("photo", repository.event_covers(catalog)["Gita"])
            # le immagini della cartella non sono foto da importare
            Image.new("RGB", (30, 30)).save(library / "foto.jpg")
            self.assertEqual([p.name for p in core.find_images(library)], ["foto.jpg"])

    def test_album_in_the_window(self) -> None:
        from PySide6.QtWidgets import QApplication

        from photolibre import prefs, thumbs
        from photolibre.event_covers import EventCovers
        QApplication.instance() or QApplication([])
        with tempfile.TemporaryDirectory() as tmp:
            saved, prefs.PATH = prefs.PATH, Path(tmp) / "user.json"
            cache, thumbs.disk.folder = thumbs.disk.folder, Path(tmp) / "cache"
            try:
                catalog = core.Catalog(Path(tmp) / "repository.sqlite")
                for n, event in enumerate(["Mare", "Mare", "Neve"]):
                    path = Path(tmp) / f"{n}.jpg"
                    Image.new("RGB", (80, 60), "blue").save(path)
                    catalog.conn.execute(
                        "INSERT INTO photos (src_path, src_dir, file_name, event) "
                        "VALUES (?, ?, ?, ?)", (str(path), tmp, path.name, event))
                catalog.conn.commit()
                repository.set_cover(catalog, "Neve", image=Image.new("RGB", (60, 90), "white"))

                from PySide6.QtWidgets import QComboBox

                class Main:  # quanto serve della finestra principale
                    pass
                main = Main()
                main.catalog = catalog
                main.event_box = QComboBox()
                main.event_box.addItem("tutti", None)
                main.event_box.addItem("Mare", "Mare")
                main.event_box.addItem("Neve", "Neve")
                album = EventCovers(main)
                album.refresh()
                self.assertEqual([album.item(r).text().split("\n")[0]
                                  for r in range(album.count())], ["Mare", "Neve"])
                self.assertFalse(album.item(1).icon().isNull())  # la locandina subito
                album._chosen(album.item(0))
                self.assertEqual(main.event_box.currentData(), "Mare")
                album._chosen(album.item(0))  # di nuovo: tutti
                self.assertIsNone(main.event_box.currentData())
            finally:
                prefs.PATH, thumbs.disk.folder = saved, cache


if __name__ == "__main__":
    unittest.main()
