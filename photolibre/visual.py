"""Analisi visiva: qualità tecnica, impronte per i doppioni ed embedding per la ricerca.

Una sola lettura di ogni foto produce tutto. Le foto non vengono modificate.
"""
from __future__ import annotations

import hashlib
import threading
from pathlib import Path

import cv2
import numpy as np
from PIL import Image, ImageFile, ImageOps

from photolibre import tagging  # registra anche pillow-heif
from photolibre.core import QUALITY_VERSION

CLIP_KEY = "clip-l14"
SIZE = 1024  # lato lungo per impronte, embedding, esposizione e contrasto
DETAIL = 2048  # lato lungo a cui si misura la nitidezza: a 1024 una foto morbida sembra nitida

# Doppioni. "Stessa immagine": copie ridimensionate o ricompresse.
SAME_PHASH = 6
SAME_DHASH = 10
SAME_CLIP = 0.93
# Impronte quasi uguali: è la stessa foto anche ritoccata (scritte, disegni, colori,
# ridotta, PNG), che per CLIP cambia di più. Con impronte appena più lontane no:
# foto al buio e schermate del telefono si somigliano senza essere la stessa.
EDITED_PHASH = 2
EDITED_DHASH = 3
EDITED_CLIP = 0.75
# "Simile": scatti ravvicinati dello stesso soggetto.
SIMILAR_CLIP = 0.94
SIMILAR_SECONDS = 600


# ----------------------------------------------------------------------
# Lettura, impronte, qualità
# ----------------------------------------------------------------------

class _Truncated:
    """L'opzione di Pillow per i file troncati vale per tutti i thread: mentre è accesa
    nessun'altra lettura deve essere in corso, se no un file rotto passerebbe per buono."""

    def __init__(self) -> None:
        self._cond = threading.Condition()
        self._readers = 0
        self._on = False

    def read(self, path: Path) -> tuple[Image.Image, int]:
        with self._cond:
            self._cond.wait_for(lambda: not self._on)
            self._readers += 1
        try:
            return _read(path)
        finally:
            with self._cond:
                self._readers -= 1
                self._cond.notify_all()

    def read_damaged(self, path: Path) -> tuple[Image.Image, int]:
        with self._cond:
            self._cond.wait_for(lambda: not self._on and self._readers == 0)
            self._on = True
        try:
            ImageFile.LOAD_TRUNCATED_IMAGES = True
            return _read(path)
        finally:
            ImageFile.LOAD_TRUNCATED_IMAGES = False
            with self._cond:
                self._on = False
                self._cond.notify_all()


def _read(path: Path) -> tuple[Image.Image, int]:
    with Image.open(path) as im:
        pixels = im.size[0] * im.size[1]
        im.draft("RGB", (DETAIL, DETAIL))  # i JPEG si decodificano già ridotti
        return ImageOps.exif_transpose(im).convert("RGB"), pixels


_TRUNCATED = _Truncated()


def open_image(path: Path, rotation: int = 0) -> tuple[Image.Image, int]:
    """(immagine ridotta e dritta, pixel dell'originale). In info["detail"] c'è la
    stessa foto in grigio fino a DETAIL pixel, per misurare la nitidezza.

    Un file troncato (copia interrotta) si legge lo stesso: la parte che manca resta
    grigia e l'immagine porta info["damaged"], così diventa una foto di qualità bassa
    invece di un errore che si ripresenta a ogni analisi.
    """
    damaged = False
    try:
        img, pixels = _TRUNCATED.read(path)
    except OSError as exc:
        if "truncated" not in str(exc):
            raise
        img, pixels = _TRUNCATED.read_damaged(path)
        damaged = True
    img.thumbnail((DETAIL, DETAIL))
    if rotation:
        img = img.rotate(-rotation, expand=True)
    detail = np.asarray(img.convert("L"))
    img = img.copy()
    img.thumbnail((SIZE, SIZE))
    img.info["detail"] = detail
    if damaged:
        img.info["damaged"] = True
    return img, pixels


def file_sha256(path: Path) -> str:
    with open(path, "rb") as handle:
        return hashlib.file_digest(handle, "sha256").hexdigest()


def _hex(bits: np.ndarray) -> str:
    return np.packbits(bits).tobytes().hex()


def phash(img: Image.Image) -> str:
    """Impronta a 64 bit dalle basse frequenze: resiste a ridimensionamento e ricompressione."""
    small = np.asarray(img.convert("L").resize((32, 32), Image.Resampling.LANCZOS), np.float32)
    low = cv2.dct(small)[:8, :8].flatten()
    return _hex(low > np.median(low[1:]))


def dhash(img: Image.Image) -> str:
    """Seconda impronta (differenze tra pixel vicini), per scartare i falsi positivi."""
    small = np.asarray(img.convert("L").resize((9, 8), Image.Resampling.LANCZOS), np.int16)
    return _hex((small[:, 1:] > small[:, :-1]).flatten())


def blur_amount(gray: np.ndarray) -> float:
    """Sfocatura di Crete-Roffet: circa 0,25 per una foto nitida, oltre 0,5 sfocata.

    Si sfoca ancora la foto e si misura quanto dettaglio si perde: una foto già
    sfocata ne perde poco.
    """
    f = gray.astype(np.float32)
    again = cv2.blur(f, (9, 9))
    ratios = []
    for axis in (0, 1):
        before = np.abs(np.diff(f, axis=axis))
        after = np.abs(np.diff(again, axis=axis))
        total = float(before.sum())
        lost = float(np.maximum(0, before - after).sum())
        ratios.append((total - lost) / total if total else 1.0)
    return max(ratios)


def _ramp(value: float, bad: float, good: float) -> float:
    """0 in `bad`, 1 in `good`, lineare in mezzo (vale anche con bad > good)."""
    return float(np.clip((value - bad) / (good - bad), 0.0, 1.0))


def focus_blur(gray: np.ndarray, grid: int = 4) -> float:
    """Sfocatura dove la foto ha più struttura, cioè di solito il soggetto.

    La foto si divide in grid x grid riquadri, ordinati per contorni ben visibili anche
    a foto ridotta (così la grana del sensore o un cielo non contano); si misura la
    sfocatura nei due riquadri migliori e vale la più bassa. Uno sfondo sfocato di
    proposito non abbassa il punteggio, un soggetto mosso o fuori fuoco sì.
    """
    h, w = gray.shape
    if min(h, w) < 4 * grid:
        return blur_amount(gray)
    tiles = []
    for i in range(grid):
        for j in range(grid):
            tile = gray[i * h // grid:(i + 1) * h // grid, j * w // grid:(j + 1) * w // grid]
            small = cv2.resize(tile, None, fx=.25, fy=.25,
                               interpolation=cv2.INTER_AREA).astype(np.float32)
            edges = float(np.mean(np.abs(cv2.Sobel(small, cv2.CV_32F, 1, 0))
                                  + np.abs(cv2.Sobel(small, cv2.CV_32F, 0, 1))))
            tiles.append((edges, tile))
    tiles.sort(key=lambda item: -item[0])
    return min(blur_amount(tile) for _edges, tile in tiles[:2])


def quality(img: Image.Image, pixels: int) -> dict:
    """Punteggio tecnico 0-100.

    Misura nitidezza del soggetto, esposizione, contrasto e risoluzione; non giudica
    se la foto è bella o se il soggetto ha gli occhi chiusi. Ogni misura vale da 0 a 1
    e arriva a 1 solo se è davvero buona (soglie tarate su una libreria vera, in modo
    che 100 resti raro). Il punteggio mescola il difetto peggiore e la media di tutti:
    un difetto grave basta a far scendere la foto, più difetti piccoli si sommano.
    """
    gray = np.asarray(img.convert("L"))
    detail = img.info.get("detail")
    blur = focus_blur(detail if detail is not None else gray)
    mean, std = float(gray.mean()), float(gray.std())
    low, high = np.percentile(gray, (1, 99))
    clipped = max(float((gray < 8).mean()), float((gray > 247).mean()))

    exposure = min(_ramp(mean, 20, 95) if mean < 95 else _ramp(mean, 235, 150),
                   _ramp(clipped, 0.60, 0.10))  # un cielo bianco non basta a bocciarla
    factors = [
        ("sfocata", _ramp(blur, 0.60, 0.20)),
        ("scura" if mean < 128 else "sovraesposta", exposure),
        ("poco contrasto", min(_ramp(float(high - low), 60, 200), _ramp(std, 10, 45))),
        ("bassa risoluzione",
         0.35 + 0.65 * _ramp(np.log2(max(pixels, 1) / 1e6), np.log2(0.3), np.log2(8))),
    ]
    if img.info.get("damaged"):  # file troncato: manca un pezzo della foto
        factors.append(("danneggiata", 0.1))
    # Mai sotto 0,05: anche la foto peggiore resta distinguibile da un'altra peggiore.
    values = [max(0.05, value) for _, value in factors]
    worst = min(values)
    average = float(np.exp(np.mean(np.log(np.maximum(values, 1e-3)))))
    defects = [name for name, value in sorted(factors, key=lambda f: f[1]) if value < 0.6]
    return {
        "quality": round(100 * np.sqrt(worst * average)),
        "quality_note": ", ".join(defects),
        "sharpness": round(blur, 4),
        "brightness": round(mean, 1),
        "contrast": round(std, 1),
        "version": QUALITY_VERSION,
    }


# ----------------------------------------------------------------------
# Embedding CLIP
# ----------------------------------------------------------------------

def embed_images(images: list[Image.Image]) -> np.ndarray:
    """Un vettore normalizzato per foto (float16, per occupare poco nel catalogo)."""
    import torch

    model, preprocess, device = tagging.load_clip_model(CLIP_KEY)
    with torch.no_grad():
        batch = torch.stack([preprocess(img) for img in images]).to(device)
        emb = model.encode_image(batch)
        emb = emb / emb.norm(dim=-1, keepdim=True)
    return emb.float().cpu().numpy().astype(np.float16)


def embed_text(text: str) -> np.ndarray:
    import open_clip
    import torch

    model, _, device = tagging.load_clip_model(CLIP_KEY)
    tokenizer = open_clip.get_tokenizer(tagging.CLIP_WEIGHTS[CLIP_KEY][0])
    with torch.no_grad():
        emb = model.encode_text(tokenizer([f"a photo of {text}"]).to(device))
        emb = emb / emb.norm(dim=-1, keepdim=True)
    return emb.float().cpu().numpy()[0]


def to_vector(blob: bytes) -> np.ndarray:
    return np.frombuffer(blob, np.float16).astype(np.float32)


# ----------------------------------------------------------------------
# Raggruppamento dei doppioni
# ----------------------------------------------------------------------

def group_duplicates(items: list[dict], similar: float = SIMILAR_CLIP
                     ) -> list[tuple[int, int, str, bool]]:
    """Ritorna (id, gruppo, tipo, da tenere) per le foto che hanno almeno un doppione.

    Chiavi di ogni elemento: id, path, pixels, quality, size, time (secondi, solo se
    la data viene dall'EXIF), sha, phash, dhash, vector (le ultime possono essere None).

    Ogni gruppo ha un capofila, la foto migliore (più pixel, poi più qualità, poi più
    byte), e solo foto che assomigliano a lui: niente catene A~B~C con A diversa da C.
    """
    order = sorted(items, key=lambda i: (-(i["pixels"] or 0), -(i["quality"] or 0),
                                         -(i["size"] or 0), i["path"]))
    n = len(order)
    by_sha: dict[str, list[int]] = {}
    for k, item in enumerate(order):
        if item["sha"]:
            by_sha.setdefault(item["sha"], []).append(k)

    hashed = np.array([bool(i["phash"]) for i in order], bool)
    hashes = np.array([int(i["phash"] or "0", 16) for i in order], np.uint64)
    timed = sorted((i["time"], k) for k, i in enumerate(order)
                   if i["time"] is not None and i["vector"] is not None)
    times = np.array([t for t, _ in timed], np.float64)

    used = [False] * n
    result: list[tuple[int, int, str, bool]] = []
    group = 0
    for k, leader in enumerate(order):
        if used[k]:
            continue
        found: dict[int, str] = {}
        for other in by_sha.get(leader["sha"] or "", []):
            found[other] = "identica"

        vector = leader["vector"]
        if leader["phash"] and vector is not None:
            distance = np.bitwise_count(hashes ^ hashes[k])
            for other in np.flatnonzero((distance <= SAME_PHASH) & hashed):
                item = order[other]
                if item["vector"] is None:
                    continue
                apart = (int(item["dhash"], 16) ^ int(leader["dhash"], 16)).bit_count()
                alike = float(item["vector"] @ vector)
                if ((apart <= SAME_DHASH and alike >= SAME_CLIP)
                        or (distance[other] <= EDITED_PHASH and apart <= EDITED_DHASH
                            and alike >= EDITED_CLIP)):
                    found.setdefault(int(other), "stessa immagine")
        if leader["time"] is not None and vector is not None:
            low = np.searchsorted(times, leader["time"] - SIMILAR_SECONDS, "left")
            high = np.searchsorted(times, leader["time"] + SIMILAR_SECONDS, "right")
            for _, other in timed[low:high]:
                if float(order[other]["vector"] @ vector) >= similar:
                    found.setdefault(other, "simile")

        members = [(m, kind) for m, kind in found.items() if m != k and not used[m]]
        if not members:
            continue
        group += 1
        used[k] = True
        result.append((leader["id"], group, "da tenere", True))
        for m, kind in members:
            used[m] = True
            result.append((order[m]["id"], group, kind, False))
    return result
