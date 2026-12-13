"""Installa le librerie di PhotoLibre nella sua cartella.

    python3 install.py              # crea .venv e vi installa requirements.txt
    python3 install.py --runtime    # installa nel Python che lo esegue (.python)
    python3 install.py --menu-only  # Linux: aggiunge solo la voce nel menu delle app

I launcher (PhotoLibre.app, PhotoLibre.exe/.bat, PhotoLibre.sh) eseguono la seconda
forma al primo avvio, con il Python che scaricano in .python; tools/build_bundle.py la
esegue prima, per i pacchetti già pronti. Usa solo la libreria standard.

Su Linux torch e torchvision vengono dall'indice «cpu» di PyTorch: quelli di PyPI si
portano dietro le librerie CUDA di NVIDIA, alcuni GB che PhotoLibre non usa.
"""
from __future__ import annotations

import re
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
MINIMUM_PYTHON = (3, 14)
# Un'importazione per ogni libreria: un'installazione rotta si scopre subito.
CHECKS = ("PySide6.QtWidgets", "PIL", "pillow_heif", "reverse_geocoder", "numpy", "scipy",
          "cv2", "torch", "torchvision", "open_clip", "ultralytics", "certifi")
MARKER = "PHOTOLIBRE_READY"
TORCH_CPU_INDEX = "https://download.pytorch.org/whl/cpu"
CPU_ONLY = ("torch", "torchvision")


def venv_python(venv: Path) -> Path:
    return venv / ("Scripts/python.exe" if sys.platform == "win32" else "bin/python3")


def pinned(requirements: Path, names: tuple[str, ...]) -> list[str]:
    """Le righe di requirements.txt per queste librerie («torch==2.15.0»)."""
    found = []
    for line in requirements.read_text(encoding="utf-8").splitlines():
        line = line.split("#", 1)[0].strip()
        name = re.split(r"[<>=!~\[ ;]", line, maxsplit=1)[0].lower()
        if name in names:
            found.append(line)
    return found


def install(python: Path) -> None:
    requirements = HERE / "requirements.txt"
    pip = [str(python), "-m", "pip", "install", "--disable-pip-version-check"]
    subprocess.run([*pip, "--upgrade", "pip"], check=True)
    if sys.platform.startswith("linux"):
        subprocess.run([*pip, "--index-url", TORCH_CPU_INDEX,
                        *pinned(requirements, CPU_ONLY)], check=True)
    subprocess.run([*pip, "-r", str(requirements)], check=True)
    print("Checking the libraries ...")
    code = "; ".join(f"import {name}" for name in CHECKS)
    subprocess.run([str(python), "-c", code], check=True)


def linux_menu_entry(folder: Path) -> str:
    """La voce freedesktop (GNOME, KDE, Xfce…) che avvia PhotoLibre da `folder`."""
    return "\n".join((
        "[Desktop Entry]",
        "Type=Application",
        "Name=PhotoLibre",
        "Comment=Put your photos in order",
        f'Exec="{folder / "PhotoLibre.sh"}" %F',
        f"Icon={folder / 'tools' / 'launcher' / 'photolibre.png'}",
        "Terminal=false",
        "Categories=Graphics;Photography;",
        "",
    ))


def write_linux_menu_entry(folder: Path, home: Path | None = None) -> Path:
    applications = (home or Path.home()) / ".local" / "share" / "applications"
    applications.mkdir(parents=True, exist_ok=True)
    entry = applications / "photolibre.desktop"
    entry.write_text(linux_menu_entry(folder), encoding="utf-8")
    entry.chmod(0o755)
    return entry


def main(arguments: list[str]) -> int:
    if "--menu-only" in arguments:
        if sys.platform.startswith("linux"):
            print(f"Menu entry: {write_linux_menu_entry(HERE)}")
        return 0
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
        if sys.platform.startswith("linux") and "--no-menu" not in arguments:
            print(f"PhotoLibre is in the applications menu: {write_linux_menu_entry(HERE)}")
    except (subprocess.CalledProcessError, OSError) as exc:
        print(f"Installation failed: {exc}")
        return 1
    print("Installation complete.")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
