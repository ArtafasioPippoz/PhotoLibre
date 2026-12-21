"""La barra sopra le foto (ordine, voto, rimozione, informazioni) e la finestra Info.

    .venv/bin/python -m unittest tests.test_toolbar
"""
import os
import sys
import tempfile
import unittest
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from PIL import Image  # noqa: E402
from PySide6.QtCore import Qt  # noqa: E402

from tests.test_pages import APP, Window  # noqa: E402,F401


class ToolbarTest(unittest.TestCase):
    def test_sort_box_and_header_follow_each_other(self) -> None:
        from photolibre.app import KEYS
        with Window() as window:
            header = window.table.horizontalHeader()
            self.assertEqual(window.sort_box.column, header.sortIndicatorSection())
            # Dalla barra: la tabella si ordina per quella colonna.
            box = window.sort_box
            column = {action.data(): action for action in box.columns}
            quality = KEYS.index("quality")
            column[quality].trigger()
            self.assertEqual(header.sortIndicatorSection(), quality)
            box.directions[Qt.SortOrder.DescendingOrder].trigger()
            self.assertEqual(header.sortIndicatorOrder(), Qt.SortOrder.DescendingOrder)
            # Dall'intestazione: la barra lo mostra; una colonna fuori elenco non segna voci.
            header.setSortIndicator(KEYS.index("file_name"), Qt.SortOrder.AscendingOrder)
            self.assertTrue(column[KEYS.index("file_name")].isChecked())
            self.assertEqual(box.order, Qt.SortOrder.AscendingOrder)
            header.setSortIndicator(KEYS.index("scene"), Qt.SortOrder.AscendingOrder)
            self.assertFalse(any(action.isChecked() for action in box.columns))

    def test_place_and_event_menus_drive_the_filter_boxes(self) -> None:
        with Window() as window:
            for button, box in ((window.quick_place, window.city_box),
                                (window.quick_event, window.event_box)):
                box.addItem("Rimini & dintorni", "Rimini")
                button.menu().aboutToShow.emit()
                actions = button.menu().actions()
                self.assertEqual(len(actions), box.count())
                actions[-1].trigger()
                self.assertEqual(box.currentData(), "Rimini")

    def test_one_bar_above_the_photos_with_icon_only_rating(self) -> None:
        with Window() as window:
            window.show()
            APP.processEvents()
            bar = window.photo_bar
            for widget in (window.sort_box.button, window.rating_bar, window.info_btn):
                self.assertTrue(bar.isAncestorOf(widget))
            self.assertLess(bar.geometry().bottom(), window.content.geometry().top())
            for button in window.rating_bar.buttons.values():
                self.assertEqual(button.toolButtonStyle(), Qt.ToolButtonStyle.ToolButtonIconOnly)
                self.assertTrue(button.accessibleName())

    def test_narrow_bar_wraps_instead_of_overlapping(self) -> None:
        with Window() as window:
            bar = window.photo_bar
            for width, one_row in ((bar.one_row_width() + 20, True), (360, False),
                                   (bar.widest_group(), False), (2000, True)):
                bar.fit(width)
                bar.layout().activate()  # senza eventi: la finestra la rimisurerebbe
                self.assertEqual(len(bar.rows) == 1, one_row)
                self.assertLessEqual(bar.width(), width)
                for row in bar.rows:  # nessun gruppo sopra un altro
                    for left, right in zip(row, row[1:]):
                        self.assertLess(left.geometry().right(), right.geometry().left())

    def test_buttons_need_a_selection(self) -> None:
        with Window() as window:
            window.show_preview()
            self.assertFalse(window.info_btn.isEnabled())
            self.assertFalse(window.share_btn.isEnabled())
            self.assertFalse(window.remove_selected_btn.isEnabled())

    def test_info_dialog_shows_exif_and_fields(self) -> None:
        from photolibre.info_dialog import InfoDialog
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "foto.jpg"
            exif = Image.Exif()
            exif[0x010F] = "Fotocamera"   # Make
            exif[0x0110] = "Modello X"    # Model
            Image.new("RGB", (40, 30), "red").save(path, exif=exif)
            row = {"id": 7, "file_name": "foto.jpg", "width": 40, "height": 30,
                   "exif_json": "{}"}
            dialog = InfoDialog(row, path)
            fields = {dialog.database.item(n, 0).text() for n in range(dialog.database.rowCount())}
            self.assertEqual(fields, {"id", "file_name", "width", "height"})  # niente exif_json
            exif_rows = {dialog.exif.item(n, 0).text(): dialog.exif.item(n, 1).text()
                         for n in range(dialog.exif.rowCount())}
            self.assertEqual(exif_rows["Make"], "Fotocamera")
            dialog.search.setText("model")
            shown = [n for n in range(dialog.exif.rowCount()) if not dialog.exif.isRowHidden(n)]
            self.assertEqual([dialog.exif.item(n, 1).text() for n in shown], ["Modello X"])
            # Il file sparito: si mostra l'EXIF salvato nel catalogo.
            path.unlink()
            row["exif_json"] = '{"Make": "Salvata"}'
            dialog = InfoDialog(row, path)
            self.assertEqual(dialog.exif.item(0, 1).text(), "Salvata")
            self.assertTrue(dialog.note.text())


if __name__ == "__main__":
    unittest.main()
