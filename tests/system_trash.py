"""Il Cestino di sistema vero, per i test che lo usano."""
from __future__ import annotations

import functools
import tempfile
import unittest
from pathlib import Path

from photolibre import repository


@functools.cache
def _works() -> bool:
    with tempfile.TemporaryDirectory() as folder:
        probe = Path(folder) / "photolibre-test.txt"
        probe.write_text("prova")
        try:
            repository.to_system_trash(probe).unlink()
        except OSError:
            return False
    return True


def needs_system_trash(test):
    """Salta il test dove il Cestino non c'è (certi server Linux, alcuni dischi): lì il
    programma lascia la foto al suo posto, e non c'è niente da ripristinare."""
    @functools.wraps(test)
    def run(self):
        if not _works():
            raise unittest.SkipTest("il Cestino di sistema qui non funziona")
        return test(self)
    return run
