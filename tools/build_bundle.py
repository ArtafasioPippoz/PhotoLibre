"""Costruisce i pacchetti già pronti di PhotoLibre per il sistema su cui gira.

    python tools/build_bundle.py                       # costruisce, prova, impacchetta
    python tools/build_bundle.py --no-package          # costruisce e prova soltanto
    python tools/build_bundle.py --work /Volumes/X/b   # lavora altrove (serve spazio)

Un pacchetto è la cartella di PhotoLibre con il suo Python (.python) che ha già tutte
le librerie: si apre la prima volta senza scaricare niente. I modelli AI si scaricano
ancora al primo uso. È la stessa cartella che i launcher preparano al primo avvio
(tools/make_launcher.py), fatta in anticipo:

1. i file del programma come li tiene git, senza test, documenti per chi sviluppa e
   launcher degli altri sistemi;
2. il Python fissato per questo sistema, controllato con lo SHA-256, in .python;
3. requirements.txt installato da «install.py --runtime» (su Linux torch solo CPU);
4. alleggerito: su macOS solo la metà arm64 delle librerie universali, su macOS e
   Linux i file identici diventano link;
5. PhotoLibre avviato per qualche secondo senza finestra, con una cartella home
   temporanea, per vedere che parte;
6. impacchettato:
   - macOS: PhotoLibre-…-macos-arm64.dmg (installer: trascina in Applicazioni) e
     …-portable.zip;
   - Windows: …-setup.exe (Inno Setup, senza diritti di amministratore) e
     …-portable.zip;
   - Linux: …-installer.run (si estrae in ~/.local/share/PhotoLibre e aggiunge la
     voce al menu) e …-portable.tar.gz.
   Le versioni portable hanno il file PORTABLE: preferenze e cache restano nella loro
   cartella, in `data` (photolibre/prefs.py).

Lo esegue .github/workflows/bundles.yml su ogni sistema. Serve solo la libreria
standard, git e, su macOS, hdiutil.
"""
from __future__ import annotations

import argparse
import hashlib
import os
import platform
import shutil
import ssl
import subprocess
import sys
import tarfile
import tempfile
import time
import urllib.request
import zipfile
from pathlib import Path

# Il Python di python.org su macOS non ha certificati finché non si esegue il suo
# «Install Certificates»; quelli del sistema ci sono sempre.
if (sys.platform == "darwin" and "SSL_CERT_FILE" not in os.environ
        and not os.path.exists(ssl.get_default_verify_paths().cafile or "")):
    os.environ["SSL_CERT_FILE"] = "/etc/ssl/cert.pem"

ROOT = Path(__file__).resolve().parents[1]
DIST = ROOT / "dist"
sys.path.insert(0, str(ROOT / "tools"))
sys.path.insert(0, str(ROOT))

import make_launcher  # noqa: E402  (importa photolibre per la versione: niente Qt)

NAME = "PhotoLibre"

#: I launcher di ciascun sistema; quelli degli altri restano fuori dal suo pacchetto.
LAUNCHERS: dict[str, tuple[str, ...]] = {
    "macos": ("PhotoLibre.app",),
    "windows": ("PhotoLibre.exe", "PhotoLibre.bat"),
    "linux": ("PhotoLibre.sh",),
}
ALL_LAUNCHERS = {name for names in LAUNCHERS.values() for name in names}

#: Dentro tools/ servono al programma solo le icone (menu di Linux, installer).
KEEP_FROM_TOOLS = ("tools/launcher/photolibre.png", "tools/launcher/photolibre.ico")

#: File di git per chi sviluppa, non per chi usa il programma.
LEAVE_OUT = (".gitignore", ".gitattributes", "CONTRIBUTING.md")
LEAVE_OUT_FOLDERS = (".github", ".vscode", ".claude", ".python")
LEAVE_OUT_ANYWHERE = ("__pycache__", ".pytest_cache", "tests")


def platform_key() -> str:
    machine = platform.machine().lower()
    if sys.platform == "darwin":
        return "macos-arm64" if machine == "arm64" else "macos-x86_64"
    if sys.platform == "win32":
        return "windows-x86_64"
    return "linux-aarch64" if machine in ("aarch64", "arm64") else "linux-x86_64"


def system_of(key: str) -> str:
    return key.split("-")[0]


def python_archive(key: str) -> tuple[str, str]:
    names = {"macos-arm64": "macos", "windows-x86_64": "windows",
             "linux-x86_64": "linux_x86_64", "linux-aarch64": "linux_aarch64"}
    if key not in names:
        raise SystemExit(f"No pinned Python for {key}: torch has no wheels for Intel Macs.")
    return make_launcher.archive(names[key])


def wanted_file(path: str, system: str) -> bool:
    """Se il file `path` tracciato da git va nel pacchetto di `system`."""
    parts = path.split("/")
    top = parts[0]
    if path in LEAVE_OUT or top in LEAVE_OUT_FOLDERS:
        return False
    if any(part in LEAVE_OUT_ANYWHERE or part.startswith(".venv") for part in parts[:-1]):
        return False
    if top == "tools":
        return path in KEEP_FROM_TOOLS
    if top in ALL_LAUNCHERS:
        return top in LAUNCHERS[system]
    return True


def copy_application(folder: Path, system: str) -> int:
    listed = subprocess.run(["git", "ls-files", "-z"], cwd=ROOT, capture_output=True,
                            check=True).stdout
    count = 0
    for raw in listed.split(b"\0"):
        path = raw.decode("utf-8")
        if not path or not wanted_file(path, system):
            continue
        source = ROOT / path
        if not source.is_file():
            continue  # cancellato nella cartella di lavoro
        target = folder / path
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(source, target)
        count += 1
    return count


def download_python(key: str, folder: Path) -> Path:
    url, digest = python_archive(key)
    archive = folder.parent / "python-download.tar.gz"
    print(f"Downloading {url}")
    with urllib.request.urlopen(url) as response, archive.open("wb") as out:
        shutil.copyfileobj(response, out)
    got = hashlib.sha256(archive.read_bytes()).hexdigest()
    if got != digest:
        raise SystemExit(f"The Python download is damaged: sha256 {got}, expected {digest}.")
    runtime = folder / ".python"
    with tarfile.open(archive) as tar:
        for member in tar.getmembers():
            parts = Path(member.name).parts
            if len(parts) < 2:
                continue
            member.name = str(Path(*parts[1:]))  # senza la cartella «python/» in cima
            tar.extract(member, runtime, filter="tar")
    archive.unlink()
    return runtime / ("python.exe" if sys.platform == "win32" else "bin/python3")


_FAT_MAGICS = (b"\xca\xfe\xba\xbe", b"\xca\xfe\xba\xbf", b"\xbe\xba\xfe\xca", b"\xbf\xba\xfe\xca")


def thin_universal_binaries(runtime: Path, arch: str) -> int:
    """Tiene solo `arch` nei file Mach-O universali; ritorna i byte risparmiati.
    Ogni file ridotto si firma di nuovo (ad hoc): Apple Silicon rifiuta codice non firmato."""
    subprocess.run(["xattr", "-cr", str(runtime)], check=False)
    saved = 0
    thinned: list[Path] = []
    for path in runtime.rglob("*"):
        if path.is_symlink() or not path.is_file():
            continue
        with path.open("rb") as handle:
            if handle.read(4) not in _FAT_MAGICS:
                continue
        info = subprocess.run(["lipo", "-archs", str(path)], capture_output=True, text=True)
        archs = info.stdout.split()
        if info.returncode != 0 or arch not in archs or len(archs) < 2:
            continue
        before = path.stat().st_size
        thin = path.with_name(path.name + ".thin")
        subprocess.run(["lipo", str(path), "-thin", arch, "-output", str(thin)], check=True)
        mode = path.stat().st_mode
        thin.replace(path)
        path.chmod(mode)
        thinned.append(path)
        saved += before - path.stat().st_size
    subprocess.run(["xattr", "-cr", str(runtime)], check=False)
    for path in sorted(thinned, key=lambda item: len(item.parts), reverse=True):
        result = subprocess.run(["codesign", "--force", "--sign", "-", str(path)],
                                capture_output=True, text=True)
        if result.returncode != 0:
            raise SystemExit(f"codesign failed on {path}:\n{result.stderr}")
    return saved


def link_duplicates(root: Path, minimum: int = 256 * 1024) -> int:
    """I file identici a uno precedente diventano link relativi; ritorna i byte risparmiati."""
    seen: dict[tuple[int, str], Path] = {}
    saved = 0
    for path in sorted(root.rglob("*")):
        if path.is_symlink() or not path.is_file() or path.stat().st_size < minimum:
            continue
        size = path.stat().st_size
        digest = hashlib.sha256(path.read_bytes()).hexdigest()
        original = seen.setdefault((size, digest), path)
        if original is path:
            continue
        path.unlink()
        path.symlink_to(os.path.relpath(original, path.parent))
        saved += size
    return saved


def slim(runtime: Path, key: str) -> None:
    saved = 0
    if system_of(key) == "macos":
        saved += thin_universal_binaries(runtime, "arm64")
    if system_of(key) != "windows":
        saved += link_duplicates(runtime)
    print(f"Slimmed the Python by {saved / 1e6:.0f} MB.")


def smoke_test(python: Path, folder: Path, seconds: float = 25.0) -> None:
    """Avvia PhotoLibre senza finestra, con una home temporanea perché non tocchi le
    preferenze di chi costruisce: dopo `seconds` deve essere ancora in esecuzione."""
    home = Path(tempfile.mkdtemp(prefix="photolibre-home-"))
    env = dict(os.environ, PYTHONDONTWRITEBYTECODE="1", HOME=str(home), USERPROFILE=str(home),
               XDG_CACHE_HOME=str(home / ".cache"), LOCALAPPDATA=str(home / "AppData"))
    command = [str(python), str(folder / "main.py")]
    if sys.platform.startswith("linux") and not os.environ.get("DISPLAY") and shutil.which("xvfb-run"):
        command = ["xvfb-run", "-a", *command]
    else:
        env["QT_QPA_PLATFORM"] = "offscreen"
    log = folder.parent / "smoke.log"
    with log.open("w", encoding="utf-8") as out:
        process = subprocess.Popen(command, cwd=folder, env=env, stdout=out,
                                   stderr=subprocess.STDOUT)
        deadline = time.monotonic() + seconds
        while time.monotonic() < deadline and process.poll() is None:
            time.sleep(0.5)
        exited = process.poll()
        if exited is None:
            process.terminate()
            try:
                process.wait(10)
            except subprocess.TimeoutExpired:
                process.kill()
    text = log.read_text(encoding="utf-8", errors="replace")
    log.unlink()
    shutil.rmtree(home, ignore_errors=True)
    if exited is not None:
        print(text[-6000:])
        raise SystemExit(f"PhotoLibre stopped after start-up (exit code {exited}).")
    print(f"PhotoLibre ran for {seconds:g} s without a window: fine.")


def clean_runtime_state(folder: Path) -> None:
    for path in (folder / "data",):
        shutil.rmtree(path, ignore_errors=True)
    for cache in folder.rglob("__pycache__"):
        if ".python" not in cache.parts:
            shutil.rmtree(cache, ignore_errors=True)


def _zip(folder: Path, archive: Path, system: str, portable: bool) -> None:
    """La cartella in uno zip con PhotoLibre/ in cima; con `portable` anche il file PORTABLE."""
    marker = folder / "PORTABLE"
    if portable:
        marker.write_text("PhotoLibre keeps its settings and cache in the data folder here.\n",
                          encoding="utf-8")
    try:
        archive.unlink(missing_ok=True)
        if system == "macos":  # ditto tiene link, permessi e firme; zipfile no
            subprocess.run(["ditto", "-c", "-k", "--norsrc", "--keepParent", str(folder),
                            str(archive)], check=True)
        else:
            with zipfile.ZipFile(archive, "w", zipfile.ZIP_DEFLATED, compresslevel=6) as out:
                for path in sorted(folder.rglob("*")):
                    out.write(path, Path(NAME) / path.relative_to(folder))
    finally:
        marker.unlink(missing_ok=True)


def _tar(folder: Path, archive: Path, portable: bool) -> None:
    marker = folder / "PORTABLE"
    if portable:
        marker.write_text("PhotoLibre keeps its settings and cache in the data folder here.\n",
                          encoding="utf-8")
    try:
        with tarfile.open(archive, "w:gz") as out:
            out.add(folder, arcname=NAME)
    finally:
        marker.unlink(missing_ok=True)


LINUX_INSTALLER = r"""#!/bin/sh
# Installer di PhotoLibre per Linux (tools/build_bundle.py): estrae PhotoLibre in
# ~/.local/share/PhotoLibre (o nella cartella data come argomento) e lo aggiunge al
# menu delle applicazioni. Non servono i diritti di amministratore.
set -e
TARGET="${1:-$HOME/.local/share/PhotoLibre}"
echo "Installing PhotoLibre @VERSION@ into $TARGET ..."
if [ -d "$TARGET/.python" ]; then rm -rf "$TARGET/.python"; fi
mkdir -p "$TARGET"
LINES=$(awk '/^__ARCHIVE_BELOW__$/ { print NR + 1; exit 0 }' "$0")
tail -n +"$LINES" "$0" | tar -xz -C "$TARGET" --strip-components 1
"$TARGET/.python/bin/python3" "$TARGET/install.py" --menu-only
echo "Done. Start PhotoLibre from the applications menu, or with:"
echo "  $TARGET/PhotoLibre.sh"
echo "To uninstall: rm -rf \"$TARGET\" ~/.local/share/applications/photolibre.desktop"
exit 0
__ARCHIVE_BELOW__
"""


def package(folder: Path, key: str, version: str) -> list[Path]:
    stem = f"{NAME}-{version}-{key}"
    DIST.mkdir(parents=True, exist_ok=True)
    system = system_of(key)
    made: list[Path] = []
    if system == "macos":
        staging = folder.parent
        applications = staging / "Applications"
        if not applications.exists():
            applications.symlink_to("/Applications")
        dmg = DIST / f"{stem}.dmg"
        dmg.unlink(missing_ok=True)
        try:
            subprocess.run(["hdiutil", "create", "-volname", NAME, "-srcfolder", str(staging),
                            "-ov", "-format", "ULMO", str(dmg)], check=True)
        finally:
            applications.unlink()
        made.append(dmg)
        portable = DIST / f"{stem}-portable.zip"
        _zip(folder, portable, system, portable=True)
        made.append(portable)
    elif system == "windows":
        portable = DIST / f"{stem}-portable.zip"
        _zip(folder, portable, system, portable=True)
        made.append(portable)
        iscc = shutil.which("iscc") or next(
            (str(p) for p in (
                Path(os.environ.get("ProgramFiles(x86)", "")) / "Inno Setup 6" / "ISCC.exe",
                Path(os.environ.get("ProgramFiles", "")) / "Inno Setup 6" / "ISCC.exe")
             if p.exists()), None)
        if iscc:
            script = Path(__file__).with_name("installer") / "photolibre.iss"
            subprocess.run([iscc, f"/DAppVersion={version}", f"/DSourceDir={folder}",
                            f"/DIconFile={make_launcher.WINDOWS_ICON}", f"/DOutputDir={DIST}",
                            f"/DOutputName={stem}-setup", str(script)], check=True)
            made.append(DIST / f"{stem}-setup.exe")
        else:
            print("Inno Setup not found: no installer .exe, only the portable .zip.")
    else:
        portable = DIST / f"{stem}-portable.tar.gz"
        _tar(folder, portable, portable=True)
        made.append(portable)
        plain = folder.parent / "installer-payload.tar.gz"
        _tar(folder, plain, portable=False)
        installer = DIST / f"{stem}-installer.run"
        with installer.open("wb") as out:
            out.write(LINUX_INSTALLER.replace("@VERSION@", version).encode("utf-8"))
            with plain.open("rb") as payload:
                shutil.copyfileobj(payload, out)
        plain.unlink()
        installer.chmod(0o755)
        made.append(installer)
    return made


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--no-package", action="store_true", help="build and test, do not pack")
    parser.add_argument("--version", default=make_launcher.__version__,
                        help="the version in the file names")
    parser.add_argument("--work", type=Path, default=DIST,
                        help="where to build (default dist/): it needs a few GB")
    args = parser.parse_args()

    key = platform_key()
    system = system_of(key)
    work = args.work.resolve() / f"bundle-{key}"
    folder = work / NAME
    if work.exists():
        shutil.rmtree(work)
    folder.mkdir(parents=True)

    print(f"Copied {copy_application(folder, system)} files for {system}.")
    python = download_python(key, folder)
    subprocess.run([str(python), str(folder / "install.py"), "--runtime", "--no-menu"],
                   check=True)
    if not (folder / ".python" / "PHOTOLIBRE_READY").exists():
        raise SystemExit("install.py finished without marking the Python ready.")
    slim(folder / ".python", key)
    smoke_test(python, folder)
    clean_runtime_state(folder)
    if args.no_package:
        print(f"Built {folder}")
        return 0
    for made in package(folder, key, args.version):
        print(f"Made {made} ({made.stat().st_size / 1e6:.0f} MB)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
