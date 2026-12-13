"""Miniature e anteprime senza bloccare la finestra.

Tre livelli:
  1. memoria: le immagini già pronte (QImage), con un tetto in megabyte;
  2. disco: una miniatura JPEG piccola (lato lungo BASE) per foto, nella cartella delle
     cache del sistema. Ha un tetto rigido (preferenza «cache», in MB; 0 = spenta):
     superato, si cancellano le meno usate. Pensata per i Mac con SSD piccolo: con il
     tetto predefinito tiene alcune migliaia di foto, e il sistema può svuotarla;
  3. il file originale, letto già ridotto quando il formato lo permette (JPEG).

La lettura avviene in thread a parte (Loader); la finestra riceve l'immagine pronta.
"""
from __future__ import annotations

import hashlib
import io
import os
import shutil
import sys
import threading
import time
from collections import OrderedDict
from pathlib import Path

from PIL import Image, ImageOps
from PySide6.QtCore import QObject, QRunnable, QThreadPool, Signal
from PySide6.QtGui import QImage

from photolibre import adjust, tools

BASE = 512          # lato lungo della miniatura salvata su disco
QUALITY = 80        # qualità JPEG della miniatura: ~25-40 KB l'una
DEFAULT_MB = 256    # tetto predefinito della cache su disco
MEMORY_MB = 160     # tetto delle immagini tenute in memoria
RESERVE_MB = 2048   # spazio che la cache lascia sempre libero sul disco...
RESERVE_SHARE = 20  # ...o 1/20 (5%) del disco, se è di più
SPACE_EVERY = 5.0   # secondi tra due controlli dello spazio libero mentre si scrive


def free_space(folder: Path) -> tuple[int, int]:
    """(byte liberi, byte totali) del disco su cui sta (o starà) `folder`: se la
    cartella non c'è ancora si guarda il primo genitore che esiste. (0, 0) se non si
    riesce a saperlo."""
    folder = Path(folder)
    for candidate in (folder, *folder.parents):
        if candidate.exists():
            try:
                usage = shutil.disk_usage(candidate)
            except OSError:
                return 0, 0
            return usage.free, usage.total
    return 0, 0


def reserve(total: int) -> int:
    """I byte da lasciare sempre liberi su un disco di `total` byte."""
    return max(RESERVE_MB * 1024 * 1024, total // RESERVE_SHARE)


def room_mb(folder: Path, used: int = 0) -> int:
    """Quanti MB può occupare al massimo la cache in `folder` senza intaccare la
    riserva, contando anche i `used` byte che occupa già."""
    free, total = free_space(folder)
    if not total:
        return 0
    return max(0, (free + used - reserve(total)) // (1024 * 1024))


def cache_folder() -> Path:
    """La cartella delle cache del sistema: il Mac la può svuotare quando manca spazio.
    Nella versione portable la cache sta con i suoi dati."""
    from photolibre import prefs
    if portable := prefs.portable_folder():
        return portable / "cache" / "thumbs"
    if sys.platform == "darwin":
        base = Path.home() / "Library" / "Caches"
    elif sys.platform.startswith("win"):
        base = Path(os.environ.get("LOCALAPPDATA") or Path.home() / "AppData" / "Local")
    else:
        base = Path(os.environ.get("XDG_CACHE_HOME") or Path.home() / ".cache")
    return base / "PhotoLibre" / "thumbs"


class DiskCache:
    """Miniature JPEG con un tetto in byte; si cancellano prima le meno usate."""

    def __init__(self, folder: Path, limit_mb: int = DEFAULT_MB) -> None:
        self.folder = Path(folder)
        self.limit = max(0, int(limit_mb)) * 1024 * 1024
        self._lock = threading.Lock()
        self._added = 0  # byte scritti dall'ultimo controllo del tetto
        self._touched: set[str] = set()
        self._space_checked = 0.0  # quando si è guardato lo spazio libero l'ultima volta
        self._space_ok = True

    def has_room(self) -> bool:
        """C'è spazio sul disco oltre la riserva? Lo si chiede al sistema al massimo
        ogni SPACE_EVERY secondi, non a ogni miniatura."""
        now = time.monotonic()
        if now - self._space_checked >= SPACE_EVERY:
            self._space_checked = now
            free, total = free_space(self.folder)
            self._space_ok = total == 0 or free > reserve(total)
        return self._space_ok

    @property
    def enabled(self) -> bool:
        return self.limit > 0

    def set_limit(self, limit_mb: int) -> None:
        self.limit = max(0, int(limit_mb)) * 1024 * 1024
        if self.limit == 0:
            self.clear()
        else:
            self.trim()

    @staticmethod
    def key(path: str) -> str | None:
        """Cambia se il file cambia (dimensione o data): la miniatura vecchia non vale più."""
        try:
            st = os.stat(path)
        except OSError:
            return None
        text = f"{path}\0{st.st_size}\0{st.st_mtime_ns}"
        return hashlib.sha1(text.encode("utf-8", "surrogatepass")).hexdigest()

    def _file(self, key: str) -> Path:
        return self.folder / key[:2] / f"{key}.jpg"

    def get(self, key: str) -> bytes | None:
        if not self.enabled:
            return None
        target = self._file(key)
        try:
            data = target.read_bytes()
        except OSError:
            return None
        if key not in self._touched:  # usata: va in fondo alla fila delle cancellabili
            self._touched.add(key)
            try:
                os.utime(target)
            except OSError:
                pass
        return data

    def put(self, key: str, data: bytes) -> None:
        if not self.enabled or len(data) > self.limit // 50:
            return
        if not self.has_room():
            return  # disco quasi pieno: la riserva resta libera, si fa senza cache
        target = self._file(key)
        try:
            target.parent.mkdir(parents=True, exist_ok=True)
            temporary = target.with_name(f"{target.name}.{threading.get_ident()}.tmp")
            temporary.write_bytes(data)
            os.replace(temporary, target)
        except OSError:
            return  # disco pieno o cartella non scrivibile: si fa senza
        self._touched.add(key)
        with self._lock:
            self._added += len(data)
            check = self._added > max(self.limit // 20, 1 << 20)
        if check:
            self.trim()

    def _entries(self) -> list[tuple[float, int, Path]]:
        found = []
        try:
            folders = list(os.scandir(self.folder))
        except OSError:
            return found
        for folder in folders:
            if not folder.is_dir():
                continue
            try:
                for entry in os.scandir(folder.path):
                    try:
                        st = entry.stat()
                    except OSError:
                        continue
                    found.append((st.st_mtime, st.st_size, Path(entry.path)))
            except OSError:
                continue
        return found

    def usage(self) -> int:
        """Byte occupati adesso."""
        return sum(size for _time, size, _path in self._entries())

    def trim(self) -> None:
        """Sopra il tetto cancella le meno usate fino al 90%."""
        with self._lock:
            self._added = 0
            entries = self._entries()
            total = sum(size for _time, size, _path in entries)
            if total <= self.limit:
                return
            goal = self.limit * 9 // 10
            for _time, size, path in sorted(entries):
                try:
                    path.unlink()
                except OSError:
                    continue
                total -= size
                if total <= goal:
                    break

    def clear(self) -> None:
        with self._lock:
            for _time, _size, path in self._entries():
                try:
                    path.unlink()
                except OSError:
                    pass
            self._touched.clear()
            self._added = 0


class MemoryCache:
    """Le immagini pronte, le più recenti; condivisa tra i thread."""

    def __init__(self, limit_mb: int = MEMORY_MB) -> None:
        self.limit = limit_mb * 1024 * 1024
        self._items: OrderedDict = OrderedDict()
        self._bytes = 0
        self._lock = threading.Lock()

    def get(self, key) -> QImage | None:
        with self._lock:
            image = self._items.get(key)
            if image is not None:
                self._items.move_to_end(key)
            return image

    def put(self, key, image: QImage) -> None:
        size = image.sizeInBytes()
        with self._lock:
            old = self._items.pop(key, None)
            if old is not None:
                self._bytes -= old.sizeInBytes()
            self._items[key] = image
            self._bytes += size
            while self._bytes > self.limit and len(self._items) > 1:
                _key, dropped = self._items.popitem(last=False)
                self._bytes -= dropped.sizeInBytes()

    def forget(self, path: str) -> None:
        """Toglie le immagini di un file (per esempio dopo una modifica)."""
        with self._lock:
            for key in [k for k in self._items if k[0] == path]:
                self._bytes -= self._items.pop(key).sizeInBytes()

    def clear(self) -> None:
        with self._lock:
            self._items.clear()
            self._bytes = 0


disk = DiskCache(cache_folder())
memory = MemoryCache()


def forget(path: str) -> None:
    """Il file sta per cambiare (o è appena cambiato): via le sue immagini dalla memoria
    e dal disco. Si può chiamare da qualunque thread."""
    memory.forget(str(path))
    key = DiskCache.key(str(path))
    if key is not None:
        try:
            disk._file(key).unlink(missing_ok=True)
        except OSError:
            pass


def configure(limit_mb: int) -> None:
    """Il tetto della cache su disco scelto nelle preferenze (0 = spenta)."""
    disk.set_limit(limit_mb)


def _open_reduced(path: str, side: int) -> Image.Image:
    """La foto raddrizzata (EXIF), in RGB, con il lato lungo circa `side` o più.

    Con i JPEG la decodifica avviene già ridotta (draft): molto più veloce e leggera.
    """
    with Image.open(path) as im:
        im.draft("RGB", (side, side))
        im = tools.flatten(ImageOps.exif_transpose(im))
    return im


def base_image(path: str) -> Image.Image:
    """La miniatura della foto (lato lungo BASE), dalla cache su disco se c'è."""
    key = disk.key(path) if disk.enabled else None
    if key:
        data = disk.get(key)
        if data:
            try:
                with Image.open(io.BytesIO(data)) as im:
                    return im.convert("RGB")
            except Exception:
                pass  # file rovinato: si rifà
    im = _open_reduced(path, BASE)
    im.thumbnail((BASE, BASE), Image.Resampling.BILINEAR, reducing_gap=2.0)
    if key:
        buffer = io.BytesIO()
        im.save(buffer, "JPEG", quality=QUALITY, optimize=False)
        disk.put(key, buffer.getvalue())
    return im


def to_qimage(im: Image.Image) -> QImage:
    if im.mode != "RGB":
        im = im.convert("RGB")
    return QImage(im.tobytes(), im.width, im.height, im.width * 3,
                  QImage.Format.Format_RGB888).copy()


def render(path: str, rotation: int, edits: str | None, width: int, height: int) -> QImage:
    """La foto entro width x height, ruotata e (se ci sono) con le regolazioni.

    Le piccole (miniature, anteprima) partono dalla miniatura in cache; le grandi
    dall'originale letto già ridotto. Solleva un'eccezione se il file non si legge.
    """
    params = adjust.loads(edits) if edits else None
    if params:
        side = max(800, width, height)
        im = _open_reduced(path, side)
        if rotation:
            im = im.rotate(-rotation, expand=True)
        im.thumbnail((max(800, width), max(800, height)))  # il ritaglio va su questa
        im = adjust.apply(im, params)
    elif max(width, height) <= BASE * 1.15:
        im = base_image(path)
        if rotation:
            im = im.rotate(-rotation, expand=True)
    else:
        im = _open_reduced(path, max(width, height))
        if rotation:
            im = im.rotate(-rotation, expand=True)
    im.thumbnail((width, height), Image.Resampling.LANCZOS)
    return to_qimage(im)


def cached(request: tuple) -> QImage | None:
    """L'immagine già pronta in memoria per questa richiesta (vedi Loader.request)."""
    return memory.get(request)


class _Signals(QObject):
    done = Signal(object, object)  # richiesta, QImage (nulla se il file non si legge)


class _Job(QRunnable):
    def __init__(self, loader: "Loader", request: tuple) -> None:
        super().__init__()
        self.loader = loader
        self.request = request
        self.setAutoDelete(True)

    def run(self) -> None:
        image = memory.get(self.request)
        if image is None:
            try:
                image = render(*self.request)
            except Exception:
                image = QImage()
            if not image.isNull():
                memory.put(self.request, image)
        self.loader._finished(self.request, image)


class Loader(QObject):
    """Legge le immagini in secondo piano. `ready(richiesta, QImage)` arriva nella finestra.

    Una richiesta è (percorso, rotazione, regolazioni JSON o None, larghezza, altezza).
    Quelle già in coda non si ripetono; `drop_pending` toglie dalla coda quelle non
    ancora iniziate (per esempio scorrendo veloce).
    """
    ready = Signal(object, object)

    def __init__(self, threads: int = 2, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self.pool = QThreadPool(self)
        self.pool.setMaxThreadCount(threads)
        self._signals = _Signals()
        self._signals.done.connect(self._deliver)
        self._pending: set[tuple] = set()
        self._lock = threading.Lock()

    def request(self, request: tuple, priority: int = 0) -> QImage | None:
        """L'immagine se è già pronta; altrimenti la mette in coda e ritorna None."""
        image = memory.get(request)
        if image is not None:
            return image
        with self._lock:
            if request in self._pending:
                return None
            self._pending.add(request)
        self.pool.start(_Job(self, request), priority)
        return None

    def drop_pending(self) -> None:
        self.pool.clear()
        with self._lock:
            self._pending.clear()

    def _finished(self, request: tuple, image: QImage) -> None:
        self._signals.done.emit(request, image)

    def _deliver(self, request: tuple, image: QImage) -> None:
        with self._lock:
            self._pending.discard(request)
        self.ready.emit(request, image)

    def wait(self) -> None:
        self.pool.waitForDone()
