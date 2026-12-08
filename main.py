"""Avvio di PhotoLibre: python main.py"""
import sys

from photolibre import i18n, prefs

# La lingua si sceglie prima di importare l'interfaccia: molti testi nascono all'import.
i18n.set_language(prefs.get("appearance")["language"])

from photolibre.app import run  # noqa: E402

if __name__ == "__main__":
    sys.exit(run())
