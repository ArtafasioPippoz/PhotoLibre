"""Installa le librerie di PhotoLibre nella sua cartella.

    python3 install.py              # crea .venv e vi installa requirements.txt
    python3 install.py --runtime    # installa nel Python che lo esegue (.python)

I launcher (PhotoLibre.app, PhotoLibre.exe/.bat) eseguono la seconda forma al primo
avvio, con il Python che scaricano in .python. Usa solo la libreria standard.
"""
from __future__ import annotations

import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
MINIMUM_PYTHON = (3, 14)
# Un'importazione per ogni libreria: un'installazione rotta si scopre subito.
CHECKS = ("PySide6.QtWidgets", "PIL", "pillow_heif", "reverse_geocoder", "numpy", "scipy",
          "cv2", "torch", "torchvision", "open_clip", "ultralytics")
MARKER = "PHOTOLIBRE_READY"


def venv_python(venv: Path) -> Path:
    return venv / ("Scripts/python.exe" if sys.platform == "win32" else "bin/python3")


def install(python: Path) -> None:
    pip = [str(python), "-m", "pip", "install"]
    subprocess.run([*pip, "--upgrade", "pip"], check=True)
    subprocess.run([*pip, "-r", str(HERE / "requirements.txt")], check=True)
    print("Checking the libraries ...")
    code = "; ".join(f"import {name}" for name in CHECKS)
    subprocess.run([str(python), "-c", code], check=True)


def main(arguments: list[str]) -> int:
    if sys.version_info[:2] < MINIMUM_PYTHON:
        print("PhotoLibre needs Python {}.{} or later.".format(*MINIMUM_PYTHON))
        return 1
    runtime = "--runtime" in arguments
    try:
        if runtime:
            install(Path(sys.executable))
            (Path(sys.prefix) / MARKER).write_text("ok\n", encoding="utf-8")
        else:
            venv = HERE / ".venv"
            if not venv_python(venv).exists():
                subprocess.run([sys.executable, "-m", "venv", str(venv)], check=True)
            install(venv_python(venv))
    except (subprocess.CalledProcessError, OSError) as exc:
        print(f"Installation failed: {exc}")
        return 1
    print("Installation complete.")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
