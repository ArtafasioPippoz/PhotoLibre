"""Le cartelle degli eventi stanno dentro quella dell'anno: 2025/Concerto."""
from __future__ import annotations

import os
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from photolibre import core, repository  # noqa: E402


class EventFolderTest(unittest.TestCase):
    def test_event_goes_inside_the_year(self) -> None:
        self.assertEqual(core.event_folder("2025", "", "Concerto a Brescia"),
                         "2025/Concerto_a_Brescia")
        self.assertEqual(core.event_folder("2025/Concerto_a_Brescia", "Concerto a Brescia",
                                           "Mare"), "2025/Mare")
        self.assertEqual(core.event_folder("2025/Mare", "Mare", ""), "2025")
        # con i mesi il nome si aggiunge al mese, già dentro l'anno
        self.assertEqual(core.event_folder("2025/2025-05", "", "Gita"), "2025/2025-05-Gita")
        self.assertEqual(core.event_folder("2025/2025-05-Gita", "Gita", ""), "2025/2025-05")
        # le cartelle di prima, accanto all'anno, si riconoscono ancora
        self.assertEqual(core.event_folder("2005-Gita", "Gita", "Mare"), "2005/Mare")
        self.assertEqual(core.event_folder("2005-Gita", "Gita", ""), "2005")
        self.assertEqual(core.event_folder("2005/Mare", "MARE", "Lago"), "2005/Lago")
        self.assertEqual(core.nested_event_folder("2005-Gita", "Gita"), "2005/Gita")
        # fuori dalle cartelle degli anni: nell'anno, se si sa, mai accanto agli anni
        self.assertEqual(core.event_folder("Old_photos", "", "Gita", 2005), "2005/Gita")
        self.assertEqual(core.event_folder("", "", "Gita", 2005), "2005/Gita")
        self.assertEqual(core.event_folder("2005-07", "", "Gita", 2005), "2005/Gita")
        self.assertEqual(core.event_folder("Old_photos", "", "Gita"), "Old_photos/Gita")
        self.assertEqual(core.event_folder("", "", "Gita"), f"{core.UNDATED_FOLDER}/Gita")
        self.assertEqual(core.event_year("2005-07-01 10:00:00", "EXIF", "Gita"), 2005)
        self.assertEqual(core.event_year("2024-01-01 10:00:00", "file", "Gita 2005"), 2005)
        self.assertIsNone(core.event_year("2024-01-01 10:00:00", "file", "Gita"))
        self.assertIsNone(core.nested_event_folder("2005/Gita", "Gita"))
        self.assertIsNone(core.nested_event_folder("2005-07", "Gita"))

    def test_old_side_folders_move_inside_the_year(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            library = Path(tmp) / "Libreria"
            catalog = core.Catalog(library / ".photolibre" / "repository.sqlite")
            files = {"2005-Gita_2005/a.jpg": "Gita 2005", "2005-Gita_2005/b.jpg": "Gita 2005",
                     "2006/c.jpg": None}
            for n, (relative, event) in enumerate(files.items()):
                path = library / relative
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_bytes(b"x" * (n + 1))
                catalog.conn.execute(
                    "INSERT INTO photos (src_path, src_dir, file_name, dest_folder, date_taken, "
                    "date_source, event, quality) VALUES (?, ?, ?, ?, '2005-07-01 10:00:00', "
                    "'EXIF', ?, 50)",
                    (str(path), str(library), path.name, path.parent.name, event))
            catalog.conn.commit()
            self.assertEqual(set(repository.side_event_folders(catalog).values()),
                             {"2005/Gita_2005"})
            result = repository.nest_event_folders(catalog)
            self.assertEqual((result["moved"], result["failed"]), (2, 0))
            self.assertTrue((library / "2005" / "Gita_2005" / "a.jpg").is_file())
            self.assertFalse((library / "2005-Gita_2005").exists())  # vuota: tolta
            self.assertEqual(repository.side_event_folders(catalog), {})
            row = catalog.conn.execute(
                "SELECT dest_folder, src_path FROM photos WHERE file_name='b.jpg'").fetchone()
            self.assertEqual(row["dest_folder"], "2005/Gita_2005")
            # un evento nuovo va anch'esso dentro l'anno, e sciolto torna nell'anno
            [c] = [r["id"] for r in catalog.conn.execute(
                "SELECT id FROM photos WHERE file_name='c.jpg'")]
            repository.set_event(catalog, [c], "Mare 2006")
            self.assertTrue((library / "2006" / "Mare_2006" / "c.jpg").is_file())
            repository.set_event(catalog, [c], "")
            self.assertTrue((library / "2006" / "c.jpg").is_file())
            # una foto senza data, nella cartella delle vecchie: l'anno dal nome dell'evento
            old = library / core.UNDATED_FOLDER / "d.jpg"
            old.parent.mkdir(parents=True)
            old.write_bytes(b"old")
            catalog.conn.execute(
                "INSERT INTO photos (src_path, src_dir, file_name, dest_folder, date_taken, "
                "date_source, quality) VALUES (?, ?, 'd.jpg', ?, '2024-03-01 10:00:00', "
                "'file', 50)", (str(old), str(library), core.UNDATED_FOLDER))
            catalog.conn.commit()
            [d] = [r["id"] for r in catalog.conn.execute(
                "SELECT id FROM photos WHERE file_name='d.jpg'")]
            repository.set_event(catalog, [d], "Cerimonia 2000")
            self.assertTrue((library / "2000" / "Cerimonia_2000" / "d.jpg").is_file())
            # nessuna cartella d'evento accanto agli anni, in cima alla libreria
            top = {p.name for p in library.iterdir() if p.is_dir()}
            self.assertFalse([name for name in top if "_" in name or "-" in name], top)
            catalog.conn.close()

    def test_rename_moves_the_folder_and_merges(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            library = Path(tmp) / "Libreria"
            catalog = core.Catalog(library / ".photolibre" / "repository.sqlite")
            for n, name in enumerate(["a.jpg", "b.jpg", "c.jpg"]):
                path = library / "2005" / name
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_bytes(b"x" * (n + 1))
                catalog.conn.execute(
                    "INSERT INTO photos (src_path, src_dir, file_name, dest_folder, date_taken, "
                    "date_source, quality) VALUES (?, ?, ?, '2005', '2005-07-01 10:00:00', "
                    "'EXIF', 50)", (str(path), str(library), name))
            catalog.conn.commit()
            ids = [r[0] for r in catalog.conn.execute("SELECT id FROM photos ORDER BY id")]
            repository.set_event(catalog, ids[:2], "Gita 2005")
            repository.set_event(catalog, ids[2:], "Mare 2005")
            repository.set_event_source(catalog, "Gita 2005", repository.SMART)
            result = repository.rename_event(catalog, "Gita 2005", "Lago di Como 2005")
            self.assertEqual((result["changed"], result["merged"], result["renamed"]),
                             (2, False, True))
            self.assertTrue((library / "2005" / "Lago_di_Como_2005" / "a.jpg").is_file())
            self.assertFalse((library / "2005" / "Gita_2005").exists())
            events = repository.events(catalog)
            self.assertEqual(events, {"Lago di Como 2005": 2, "Mare 2005": 1})
            # rinominato a mano: un ricalcolo degli eventi intelligenti non lo tocca
            self.assertEqual(repository.events_from_source(catalog, repository.SMART), {})
            # solo maiuscole: cambia il nome, non la cartella
            repository.rename_event(catalog, "Mare 2005", "MARE 2005")
            self.assertIn("MARE 2005", repository.events(catalog))
            # col nome di un altro evento: si uniscono
            result = repository.rename_event(catalog, "MARE 2005", "lago di como 2005")
            self.assertTrue(result["merged"])
            self.assertEqual(repository.events(catalog), {"Lago di Como 2005": 3})
            self.assertTrue((library / "2005" / "Lago_di_Como_2005" / "c.jpg").is_file())
            catalog.conn.close()


if __name__ == "__main__":
    unittest.main()
