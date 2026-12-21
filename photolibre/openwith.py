"""Apri una foto con un programma esterno ("Apri con").

Su macOS l'elenco è quello che usa il Finder (NSWorkspace, interrogato con osascript:
non servono altre librerie). Su Windows si usa la finestra "Apri con" di sistema.
Il programma esterno riceve il file originale.
"""
from __future__ import annotations

import os
import platform
import subprocess
from collections.abc import Callable
from pathlib import Path

from PySide6.QtCore import QFileInfo
from PySide6.QtWidgets import QFileDialog, QFileIconProvider, QMenu, QWidget
from photolibre.i18n import _
from photolibre import dialogs
from photolibre.logger import applogger

SYSTEM = platform.system()
MANY = 20  # oltre questo numero di file si chiede conferma

_LIST_APPS = """
function run(argv) {
    ObjC.import('AppKit');
    var workspace = $.NSWorkspace.sharedWorkspace;
    var url = $.NSURL.fileURLWithPath(argv[0]);
    var main = workspace.URLForApplicationToOpenURL(url);
    var all = workspace.URLsForApplicationsToOpenURL(url);
    var lines = [main.isNil() ? '' : ObjC.unwrap(main.path)];
    for (var i = 0; i < all.count; i++) lines.push(ObjC.unwrap(all.objectAtIndex(i).path));
    return lines.join('\\n');
}
"""
_cache: dict[str, tuple[str, list[str]]] = {}  # estensione -> (predefinita, tutte)


def applications(path: str) -> tuple[str, list[str]]:
    """(app predefinita, app che possono aprire il file), solo su macOS.

    Di ogni nome si tiene una copia sola, preferendo quella in /Applications.
    """
    if SYSTEM != "Darwin":
        return "", []
    key = Path(path).suffix.lower()
    if key in _cache:
        return _cache[key]
    try:
        out = subprocess.run(
            ["osascript", "-l", "JavaScript", "-e", _LIST_APPS, path],
            capture_output=True, text=True, timeout=15, check=True).stdout
    except (OSError, subprocess.SubprocessError) as exc:
        applogger.warning(_("Application list not available: {0}").format(exc))
        return "", []
    default, *found = out.rstrip("\n").split("\n")
    best: dict[str, str] = {}
    for app in sorted(found, key=lambda a: (a != default, not a.startswith(
            ("/Applications/", "/System/Applications/")), len(a))):
        best.setdefault(Path(app).stem.casefold(), app)
    apps = sorted(best.values(), key=lambda a: (a != default, Path(a).stem.casefold()))
    _cache[key] = (default, apps)
    return _cache[key]


def launch(paths: list[str], app: str | None = None) -> None:
    """Apre i file con `app` (None = il programma predefinito)."""
    if SYSTEM == "Darwin":
        command = ["open", *(["-a", app] if app else []), *paths]
        subprocess.run(command, check=True, capture_output=True, timeout=30)
    elif SYSTEM == "Windows":
        for path in paths:
            if app:
                subprocess.Popen([app, path])
            else:
                os.startfile(path)  # noqa: S606 - il programma scelto da Windows
    else:
        for path in paths:
            subprocess.Popen([app or "xdg-open", path])


def open_files(parent: QWidget, paths: list[str], app: str | None = None) -> bool:
    """Apre i file dopo i controlli: esistono, non sono troppi, non rovinano librerie."""
    missing = [p for p in paths if not Path(p).is_file()]
    if missing:
        dialogs.warn(parent, _("Open with"), _("File not found (disk unplugged?):\n")
                            + "\n".join(missing[:5]))
        return False
    warnings = []
    if len(paths) > MANY:
        warnings.append(_("You are about to open {0} files at once.").format(len(paths)))
    if any(".photoslibrary/" in p.replace("\\", "/") for p in paths):
        warnings.append(_("The file is inside a Photos library: if the program changes it, "
                            "the library may be damaged."))
    if warnings:
        if not dialogs.confirm(parent, _("Open with"), "\n\n".join(warnings)
                               + _("\n\nOpen anyway?"), _("Open")):
            return False
    try:
        launch(paths, app)
    except (OSError, subprocess.SubprocessError) as exc:
        detail = getattr(exc, "stderr", b"")
        if isinstance(detail, bytes):
            detail = detail.decode(errors="replace")
        dialogs.warn(parent, _("Open with"), _("Cannot open:\n{0}").format(detail or exc))
        return False
    return True


def _choose_other(parent: QWidget, paths: list[str]) -> None:
    if SYSTEM == "Windows":  # la finestra di sistema lavora su un file alla volta
        subprocess.Popen(["rundll32.exe", "shell32.dll,OpenAs_RunDLL", paths[0]])
        return
    start = "/Applications" if SYSTEM == "Darwin" else "/usr/bin"
    kind = _("Applications (*.app)") if SYSTEM == "Darwin" else _("Programs (*)")
    app, _unused = QFileDialog.getOpenFileName(parent, _("Choose the application"), start, kind)
    if app:
        open_files(parent, paths, app)


def _runner(parent: QWidget, paths: list[str],
            done: Callable[[str], None] | None) -> Callable[[str | None], None]:
    def run(app: str | None) -> None:
        if open_files(parent, paths, app) and done:
            name = Path(app).stem if app else _("the default program")
            done(_("Opened with {0}: {1}. The program works on the original file.")
                .format(name, len(paths)))
    return run


def fill_menu(menu: QMenu, parent: QWidget, paths: list[str],
              done: Callable[[str], None] | None = None) -> None:
    """Riempie `menu` con i programmi che aprono il primo dei file, e «Altra…»."""
    run = _runner(parent, paths, done)
    default, apps = applications(paths[0])
    icons = QFileIconProvider()
    for app in apps:
        label = Path(app).stem + (_("  (default)") if app == default else "")
        menu.addAction(icons.icon(QFileInfo(app)), label,
                       lambda _unused=False, a=app: run(a))
        if app == default:
            menu.addSeparator()
    if apps:
        menu.addSeparator()
    menu.addAction(_("Other application…"), lambda: _choose_other(parent, paths))


def add_to_menu(menu: QMenu, parent: QWidget, paths: list[str],
                done: Callable[[str], None] | None = None) -> QMenu:
    """Aggiunge a `menu` le voci «Apri» e «Apri con». Ritorna il sottomenu."""
    run = _runner(parent, paths, done)
    many = f" ({len(paths)})" if len(paths) > 1 else ""
    first = menu.addAction(_("Open{0}").format(many), lambda: run(None))
    submenu = menu.addMenu(_("Open with{0}").format(many))
    for widget in (first, submenu.menuAction()):
        widget.setEnabled(bool(paths))

    def fill() -> None:
        if not submenu.actions():
            fill_menu(submenu, parent, paths, done)

    submenu.aboutToShow.connect(fill)
    submenu.fill = fill  # riferimento per riempirlo senza mostrarlo (prove)
    return submenu
