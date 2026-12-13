"""Crea i launcher di PhotoLibre nella cartella del progetto (come quelli di ChartLibre).

    .venv/bin/python tools/make_launcher.py

PhotoLibre.app (macOS, Apple Silicon), PhotoLibre.exe e PhotoLibre.bat (Windows),
PhotoLibre.sh (Linux) trovano la cartella in cui si trovano. Se c'è già l'ambiente (.venv) avviano subito il
programma; altrimenti, con il consenso dell'utente, scaricano un Python autonomo in
.python, ne controllano lo SHA-256 e vi installano requirements.txt.

Per l'app serve clang (xcode-select --install), per l'exe serve zig.
"""
from __future__ import annotations

import os
import shutil
import subprocess
import sys
import tempfile
from io import BytesIO
from pathlib import Path

PROJECT = Path(__file__).resolve().parents[1]
SOURCES = PROJECT / "tools" / "launcher"
sys.path.insert(0, str(PROJECT))

from photolibre import __version__  # noqa: E402

NAME = "PhotoLibre"

# Il Python scaricato al primo avvio: build di python-build-standalone fissata a una
# versione, con lo SHA-256 di ogni archivio (gli stessi usati da ChartLibre).
RELEASE = "20261013"
PYTHON = "3.15.0"
BASE_URL = f"https://github.com/astral-sh/python-build-standalone/releases/download/{RELEASE}"
ARCHIVES = {
    "macos": (f"cpython-{PYTHON}+{RELEASE}-aarch64-apple-darwin-install_only.tar.gz",
              "f5d1d82e2f5660d4decae5d2b7470631850bcd7bd39595d9c3cca3c5ee54eae7"),
    "windows": (f"cpython-{PYTHON}+{RELEASE}-x86_64-pc-windows-msvc-install_only.tar.gz",
                "0d9950ba8c6399203e60ed6a2452fc4e8def35c83fb6da00ec815784b7887483"),
    "linux_x86_64": (f"cpython-{PYTHON}+{RELEASE}-x86_64-unknown-linux-gnu-install_only.tar.gz",
                     "e02a368dd5dc76ffe0599e5109ad6c1ee84e597910758b0e006bab25372a8921"),
    "linux_aarch64": (f"cpython-{PYTHON}+{RELEASE}-aarch64-unknown-linux-gnu-install_only.tar.gz",
                      "26a54e8fbde81bcc39ba35ad855a6a573295c023793c20fff1670a560649bcd7"),
}
#: Le icone che non stanno dentro un launcher: il menu di Linux e l'installer di Windows.
LINUX_ICON = SOURCES / "photolibre.png"
WINDOWS_ICON = SOURCES / "photolibre.ico"


def archive(key: str) -> tuple[str, str]:
    """(URL, SHA-256) del Python per «macos», «windows», «linux_x86_64», «linux_aarch64»."""
    name, digest = ARCHIVES[key]
    return f"{BASE_URL}/{name}", digest


def _fill(template: str) -> str:
    for key, (name, digest) in ARCHIVES.items():
        template = template.replace(f"@{key.upper()}_URL@", f"{BASE_URL}/{name}")
        template = template.replace(f"@{key.upper()}_SHA@", digest)
    return template.replace("@PYTHON_VERSION@", PYTHON)


MACOS_SCRIPT = _fill(r"""#!/bin/bash
# Launcher di PhotoLibre (tools/make_launcher.py).
HERE="$(cd "$(dirname "$0")/../../.." && pwd)"

warn() {  # warn "messaggio"
  osascript -e "display dialog \"$1\" buttons {\"OK\"} with title \"PhotoLibre\" with icon caution" >/dev/null 2>&1
}

if [ ! -f "$HERE/main.py" ]; then
  warn "PhotoLibre.app must stay in the PhotoLibre folder.\n\nTo keep it handy, drag it to the Dock without moving it."
  exit 1
fi
cd "$HERE" || exit 1
RUNTIME="$HERE/.python"
DATA="$HOME/PhotoLibre"  # chi viene dal nome di prima tiene la sua cartella
[ ! -d "$DATA" ] && [ -d "$HOME/PhotoSorter" ] && DATA="$HOME/PhotoSorter"
LOG="$DATA/avvio.log"
mkdir -p "$DATA"

start_app() {  # i messaggi del programma finiscono in $LOG
  native="$HERE/PhotoLibre.app/Contents/MacOS/PhotoLibreNative"
  [ -x "$native" ] && exec "$native" "$@" >"$LOG" 2>&1
  if [ -f "$RUNTIME/PHOTOLIBRE_READY" ]; then
    exec "$RUNTIME/bin/python3" "$HERE/main.py" "$@" >"$LOG" 2>&1
  fi
  exec "$HERE/.venv/bin/python3" "$HERE/main.py" "$@" >"$LOG" 2>&1
}

[ -f "$RUNTIME/PHOTOLIBRE_READY" ] && start_app "$@"
[ -x "$HERE/.venv/bin/python3" ] && start_app "$@"

if [ "$(uname -m)" != "arm64" ]; then
  warn "This Mac has an Intel processor: the torch library is no longer built for these Macs, so PhotoLibre cannot be installed."
  exit 1
fi
answer=$(osascript -e 'button returned of (display dialog "First start: PhotoLibre downloads Python and its libraries into its own folder (about 2.5 GB on disk). AI models are downloaded on first use.\n\nAn internet connection is needed and it takes a few minutes. The program opens by itself at the end." buttons {"Cancel", "Install"} default button 2 with title "PhotoLibre")' 2>/dev/null)
[ "$answer" = "Install" ] || exit 0
osascript -e 'display notification "Installing..." with title "PhotoLibre"' >/dev/null 2>&1

get_python() {
  [ -x "$RUNTIME/bin/python3" ] && return 0
  archive="$HERE/.python-download.tar.gz"
  echo "Downloading @MACOS_URL@"
  curl -fL --retry 3 -o "$archive" "@MACOS_URL@" || return 1
  echo "@MACOS_SHA@  $archive" | shasum -a 256 -c - || { rm -f "$archive"; echo "The downloaded file is damaged."; return 1; }
  mkdir -p "$RUNTIME" || return 1
  tar -xzf "$archive" -C "$RUNTIME" --strip-components 1 || return 1
  rm -f "$archive"
}

if ! { get_python && "$RUNTIME/bin/python3" "$HERE/install.py" --runtime; } >"$LOG" 2>&1; then
  warn "The installation failed. Details are in:\n$LOG\n\nCheck the connection and open PhotoLibre again."
  exit 1
fi
start_app "$@"
""")

WINDOWS_SCRIPT = _fill(r"""@echo off
rem Launcher di PhotoLibre (tools/make_launcher.py).
chcp 65001 >nul
setlocal
cd /d "%~dp0"
if exist ".python\PHOTOLIBRE_READY" goto runtime
if exist ".venv\Scripts\pythonw.exe" goto venv

echo First start: PhotoLibre downloads Python and its libraries into this
echo folder (a few GB). AI models are downloaded on first use.
echo An internet connection is needed and it takes a few minutes.
echo.
echo Press a key to install, or close this window to cancel.
pause >nul
if not exist ".python\python.exe" call :getpython || goto failed
".python\python.exe" install.py --runtime || goto failed

:runtime
start "" ".python\pythonw.exe" "%~dp0main.py" %*
exit /b 0

:venv
start "" ".venv\Scripts\pythonw.exe" "%~dp0main.py" %*
exit /b 0

:getpython
set "ARCHIVE=.python-download.tar.gz"
echo Downloading Python @PYTHON_VERSION@ ...
curl.exe -fL --retry 3 -o "%ARCHIVE%" "@WINDOWS_URL@" || exit /b 1
set "GOT="
for /f "skip=1 delims=" %%h in ('certutil -hashfile "%ARCHIVE%" SHA256') do if not defined GOT set "GOT=%%h"
set "GOT=%GOT: =%"
if /i not "%GOT%"=="@WINDOWS_SHA@" (
  echo The downloaded file is damaged.
  del "%ARCHIVE%"
  exit /b 1
)
if not exist .python mkdir .python
tar -xzf "%ARCHIVE%" -C .python --strip-components 1 || exit /b 1
del "%ARCHIVE%"
exit /b 0

:failed
echo.
echo The installation failed: the messages above say why.
echo Check the connection and open PhotoLibre again.
pause
exit /b 1
""")


LINUX_SCRIPT = _fill(r"""#!/bin/sh
# Launcher di PhotoLibre per Linux (tools/make_launcher.py). Funziona da dove sta la
# cartella di PhotoLibre. Il primo avvio scarica Python e le librerie in .python (un
# pacchetto già pronto le ha già); install.py aggiunge PhotoLibre al menu delle app.
cd "$(dirname "$0")" || exit 1

get_python() {  # scarica Python @PYTHON_VERSION@ in .python, una volta sola
  [ -x .python/bin/python3 ] && return 0
  case "$(uname -m)" in
    x86_64|amd64)  url="@LINUX_X86_64_URL@"; sum="@LINUX_X86_64_SHA@" ;;
    aarch64|arm64) url="@LINUX_AARCH64_URL@"; sum="@LINUX_AARCH64_SHA@" ;;
    *) echo "PhotoLibre has no Python for this processor ($(uname -m))."; return 1 ;;
  esac
  archive=.python-download.tar.gz
  echo "Downloading Python @PYTHON_VERSION@ ..."
  if command -v curl >/dev/null 2>&1; then
    curl -fL --retry 3 -o "$archive" "$url" || return 1
  else
    wget -O "$archive" "$url" || return 1
  fi
  echo "$sum  $archive" | sha256sum -c - || { rm -f "$archive"; echo "The download is damaged."; return 1; }
  rm -rf .python && mkdir -p .python || return 1
  tar -xzf "$archive" -C .python --strip-components 1 || { rm -rf .python; return 1; }
  rm -f "$archive"
}

if [ -f .python/PHOTOLIBRE_READY ]; then
  # Un pacchetto già pronto: la prima volta che parte da qui aggiunge la voce del menu.
  [ -f "$HOME/.local/share/applications/photolibre.desktop" ] || .python/bin/python3 install.py --menu-only
  exec .python/bin/python3 main.py "$@"
fi
if [ -x .venv/bin/python3 ]; then
  exec .venv/bin/python3 main.py "$@"
fi

echo "First start: PhotoLibre downloads Python and its libraries into this folder"
echo "(about 2 GB on disk). AI models are downloaded on first use."
echo "An internet connection is needed and it takes a few minutes."
get_python || exit 1
.python/bin/python3 install.py --runtime || exit 1
exec .python/bin/python3 main.py "$@"
""")


def icon_png(size: int) -> bytes:
    """L'icona: una foto bianca (sole e monti) su un riquadro arancione, come le app di macOS."""
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from PySide6.QtCore import QBuffer, QIODevice, QPointF, QRectF, Qt
    from PySide6.QtGui import QColor, QGuiApplication, QImage, QLinearGradient, QPainter, QPen

    QGuiApplication.instance() or QGuiApplication([])
    image = QImage(size, size, QImage.Format.Format_ARGB32)
    image.fill(Qt.GlobalColor.transparent)
    painter = QPainter(image)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    painter.scale(size / 1024, size / 1024)
    body = QRectF(100, 100, 824, 824)  # la griglia delle icone Apple
    gradient = QLinearGradient(body.topLeft(), body.bottomLeft())
    # Arancione, per non confonderla con ChartLibre (blu).
    gradient.setColorAt(0.0, QColor("#FFA23E"))
    gradient.setColorAt(1.0, QColor("#E4570B"))
    painter.setPen(Qt.PenStyle.NoPen)
    painter.setBrush(gradient)
    painter.drawRoundedRect(body, 185, 185)
    pen = QPen(QColor("white"), 46)
    pen.setCapStyle(Qt.PenCapStyle.RoundCap)
    pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
    painter.setPen(pen)
    painter.setBrush(Qt.BrushStyle.NoBrush)
    painter.drawRoundedRect(QRectF(262, 290, 500, 444), 64, 64)
    painter.drawPolyline([QPointF(*p) for p in
                          ((290, 668), (440, 512), (548, 616), (616, 548), (734, 668))])
    painter.setBrush(QColor("white"))
    painter.setPen(Qt.PenStyle.NoPen)
    painter.drawEllipse(QPointF(628, 410), 44, 44)
    painter.end()
    buffer = QBuffer()
    buffer.open(QIODevice.OpenModeFlag.WriteOnly)
    image.save(buffer, "PNG")
    return bytes(buffer.data().data())


def write_ico(target: Path) -> None:
    from PIL import Image

    Image.open(BytesIO(icon_png(256))).save(
        target, sizes=[(s, s) for s in (16, 24, 32, 48, 64, 128, 256)])


def make_macos_app() -> Path | None:
    clang, iconutil = shutil.which("clang"), shutil.which("iconutil")
    if sys.platform != "darwin" or not clang or not iconutil:
        print("macOS and clang are needed: PhotoLibre.app not rebuilt.")
        return None
    app = PROJECT / f"{NAME}.app"
    macos = app / "Contents" / "MacOS"
    resources = app / "Contents" / "Resources"
    macos.mkdir(parents=True, exist_ok=True)
    resources.mkdir(parents=True, exist_ok=True)
    script = macos / NAME
    script.write_text(MACOS_SCRIPT, encoding="utf-8")
    script.chmod(0o755)
    subprocess.run([clang, "-Os", "-arch", "arm64", "-mmacosx-version-min=12.0", "-o",
                    str(macos / f"{NAME}Native"),
                    str(SOURCES / "photolibre_mac_launcher.c")], check=True)
    with tempfile.TemporaryDirectory() as work:
        iconset = Path(work) / f"{NAME}.iconset"
        iconset.mkdir()
        for size in (16, 32, 128, 256, 512):
            (iconset / f"icon_{size}x{size}.png").write_bytes(icon_png(size))
            (iconset / f"icon_{size}x{size}@2x.png").write_bytes(icon_png(size * 2))
        subprocess.run([iconutil, "-c", "icns", str(iconset), "-o",
                        str(resources / f"{NAME}.icns")], check=True)
    why = "PhotoLibre reads the photos in the folders you choose and creates sorted copies in them."
    access = "".join(
        f"  <key>NS{place}UsageDescription</key><string>{why}</string>\n"
        for place in ("DesktopFolder", "DocumentsFolder", "DownloadsFolder",
                      "RemovableVolumes", "NetworkVolumes", "PhotoLibrary"))
    (app / "Contents" / "Info.plist").write_text(f"""<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
  <key>CFBundleName</key><string>{NAME}</string>
  <key>CFBundleDisplayName</key><string>{NAME}</string>
  <key>CFBundleIdentifier</key><string>org.photolibre.launcher</string>
  <key>CFBundleVersion</key><string>{__version__}</string>
  <key>CFBundleShortVersionString</key><string>{__version__}</string>
  <key>CFBundleExecutable</key><string>{NAME}</string>
  <key>CFBundleIconFile</key><string>{NAME}</string>
  <key>CFBundlePackageType</key><string>APPL</string>
  <key>LSMinimumSystemVersion</key><string>12.0</string>
  <key>NSHighResolutionCapable</key><true/>
{access}</dict>
</plist>
""", encoding="utf-8")
    os.utime(app)  # il Finder rilegge l'icona
    return app


def make_windows_bat() -> Path:
    target = PROJECT / f"{NAME}.bat"
    # CRLF: con il solo LF cmd.exe sbaglia etichette e goto.
    target.write_bytes(WINDOWS_SCRIPT.replace("\n", "\r\n").encode("utf-8"))
    return target


def make_windows_exe() -> Path | None:
    zig = os.environ.get("ZIG") or shutil.which("zig")
    if not zig:
        print("zig not found: PhotoLibre.exe not rebuilt (the .bat is there).")
        return None
    target = PROJECT / f"{NAME}.exe"
    with tempfile.TemporaryDirectory() as work:
        build = Path(work)
        write_ico(build / f"{NAME}.ico")
        for name in ("photolibre_launcher.c", "photolibre_launcher.rc"):
            shutil.copy(SOURCES / name, build / name)
        subprocess.run(
            [zig, "cc", "-target", "x86_64-windows-gnu", "-Os", "-s", "-municode",
             "-Wl,--subsystem,windows", "photolibre_launcher.c", "photolibre_launcher.rc",
             "-o", str(target)], cwd=build, check=True)
    for leftover in PROJECT.glob(f"{NAME}.pdb"):
        leftover.unlink()
    return target


def make_linux_script() -> Path:
    target = PROJECT / f"{NAME}.sh"
    target.write_text(LINUX_SCRIPT, encoding="utf-8", newline="\n")
    target.chmod(0o755)
    return target


def make_icons() -> tuple[Path, Path]:
    LINUX_ICON.write_bytes(icon_png(256))
    write_ico(WINDOWS_ICON)
    return LINUX_ICON, WINDOWS_ICON


def main() -> None:
    for made in (make_macos_app(), make_windows_bat(), make_windows_exe(),
                 make_linux_script(), *make_icons()):
        if made:
            print(made)


if __name__ == "__main__":
    main()
