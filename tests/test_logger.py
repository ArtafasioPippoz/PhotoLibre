"""Il registro: il chiamante nel messaggio, il rilancio con raise_error, il file."""
import logging
import tempfile
import unittest
from pathlib import Path

import sys
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from photolibre.logger import AppLogger, LoggedError  # noqa: E402


class Worker:
    def run(self, logger):
        logger.warning("dal metodo")


class LoggerTest(unittest.TestCase):
    def setUp(self):
        AppLogger.reset()
        self.dir = tempfile.TemporaryDirectory()
        self.log_dir = Path(self.dir.name)
        self.logger = AppLogger.configure(self.log_dir)

    def tearDown(self):
        AppLogger.reset()
        self.dir.cleanup()

    def text(self):
        for handler in self.logger.handlers:
            handler.flush()
        return (self.log_dir / "photolibre.log").read_text(encoding="utf-8")

    def test_records_the_class_and_method_of_the_caller(self):
        Worker().run(self.logger)
        self.assertIn("| Worker.run | dal metodo", self.text())

    def test_raise_error_writes_the_record_first(self):
        with self.assertRaises(LoggedError):
            self.logger.error("fallito", raise_error=True)
        self.assertIn("fallito", self.text())

    def test_no_raise_by_default(self):
        self.logger.error("solo registro")
        self.assertIn("solo registro", self.text())

    def test_module_loggers_created_before_the_configuration_reach_the_file(self):
        # come i18n, importato prima del registro: un Logger normale, senza `caller`
        logging.setLoggerClass(logging.Logger)
        self.addCleanup(logging.Logger.manager.loggerDict.pop, "photolibre.prova", None)
        logging.getLogger("photolibre.prova").warning("da un modulo")
        self.assertIn("| da un modulo", self.text())


if __name__ == "__main__":
    unittest.main()
