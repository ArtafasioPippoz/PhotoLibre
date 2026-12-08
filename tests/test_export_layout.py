"""Esportazione della libreria, «Rename as…» e barra a sinistra.

    .venv/bin/python -m unittest tests.test_export_layout
"""
import os
import sys
import tempfile
import unittest
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from PIL import Image  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from photolibre import prefs, repository  # noqa: E402

APP = QApplication.instance() or QApplication([])


class ExportTest(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        base = Path(self.tmp.name)
        source = base / "camera"
        source.mkdir()
        for i, colour in enumerate(("red", "green", "blue")):
            Image.new("RGB", (40, 30), colour).save(source / f"IMG_{i}.jpg")
        self.root = base / "Library"
        self.catalog = repository.open_repository(self.root)
        repository.import_photos(self.catalog, source, "anno", "{n}", "anno")
        self.ids = [r[0] for r in self.catalog.conn.execute("SELECT id FROM photos ORDER BY id")]
        self.out = base / "out"
        self.out.mkdir()

    def tearDown(self) -> None:
        self.catalog.close()
        self.tmp.cleanup()

    def test_name_kept_or_renamed(self) -> None:
        self.assertEqual(repository.export_name(self.root, "Other", True), "Library")
        self.assertEqual(repository.export_name(self.root, " Other ", False), "Other")
        for bad in ("", "..", "a/b"):
            with self.assertRaises(ValueError):
                repository.export_name(self.root, bad, False)

    def test_whole_library_opens_at_its_new_place(self) -> None:
        result = repository.export_library(self.catalog, self.out, "Copy")
        self.assertEqual((result["copied"], result["failed"]), (3, 0))
        copy = repository.open_repository(self.out / "Copy")
        try:
            paths = [Path(r[0]) for r in copy.conn.execute("SELECT src_path FROM photos")]
            self.assertEqual(len(paths), 3)
            self.assertTrue(all(p.is_file() and (self.out / "Copy") in p.parents for p in paths))
        finally:
            copy.close()

    def test_selected_photos_only(self) -> None:
        result = repository.export_library(self.catalog, self.out, "Some", self.ids[:2])
        self.assertEqual(result["copied"], 2)
        files = [p for p in (self.out / "Some").rglob("*") if p.is_file()]
        self.assertEqual(len(files), 2)
        self.assertFalse(repository.database(self.out / "Some").exists())

    def test_refuses_existing_or_inside(self) -> None:
        (self.out / "Taken").mkdir()
        with self.assertRaises(FileExistsError):
            repository.export_library(self.catalog, self.out, "Taken")
        with self.assertRaises(ValueError):
            repository.export_library(self.catalog, self.root, "Inner")

    def test_dialog_keep_original_name(self) -> None:
        from photolibre.export_dialog import ExportDialog
        dialog = ExportDialog(self.root, 0, str(self.out))
        self.assertFalse(dialog.selected_radio.isEnabled())
        dialog.keep_check.setChecked(False)
        dialog.name_edit.setText("Holiday")
        self.assertEqual(dialog.target(), self.out / "Holiday")
        dialog.name_edit.setText("")
        self.assertFalse(dialog.export_btn.isEnabled())
        dialog.keep_check.setChecked(True)
        self.assertFalse(dialog.name_edit.isEnabled())
        self.assertTrue(dialog.export_btn.isEnabled())
        self.assertEqual(dialog.target(), self.out / "Library")


class LayoutTest(unittest.TestCase):
    def test_rail_and_panel_on_the_left_and_fit_a_laptop(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            saved, prefs.PATH = prefs.PATH, Path(tmp) / "user.json"
            try:
                from photolibre.app import MainWindow
                window = MainWindow()
                window.resize(1280, 720 - 60)  # schermo da portatile, meno la barra dei menu
                window.show()
                APP.processEvents()
                bar = window.sidebar
                rail = bar.bar
                self.assertLess(rail.mapTo(window, rail.rect().topLeft()).x(),
                                bar.panels.mapTo(window, bar.panels.rect().topLeft()).x())
                self.assertLess(bar.geometry().right(), window.table.mapTo(
                    window, window.table.rect().topLeft()).x())
                self.assertLessEqual(window.minimumSizeHint().height(), 660)
                self.assertLessEqual(window.minimumSize().width(), 1280)
                self.assertIn("folder", bar.buttons)
                window.sidebar.select("folder")
                self.assertTrue(window.export_btn.isVisibleTo(window))
                from PySide6.QtWidgets import QCheckBox
                texts = [box.text() for box in window.findChildren(QCheckBox)]
                self.assertNotIn("Then analyze and find duplicates", texts)
                window.close()
            finally:
                prefs.PATH = saved


if __name__ == "__main__":
    unittest.main()
