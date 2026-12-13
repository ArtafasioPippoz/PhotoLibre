"""Volti con OpenCV: YuNet li trova, SFace ne ricava un vettore per confrontarli.

Tutto in locale. I vettori dei volti sono dati biometrici: restano nel catalogo e si
possono cancellare dall'app.
"""
from __future__ import annotations

from dataclasses import dataclass

import cv2
import numpy as np
from PIL import Image

from photolibre import tagging  # cartella dei modelli e supporto HEIC
from photolibre.i18n import _

DETECTOR = tagging.MODELS / "face_detection_yunet_2026may.onnx"
RECOGNIZER = tagging.MODELS / "face_recognition_sface_2021dec.onnx"
# YuNet trova volti tra circa 10 e 300 pixel: due scale coprono sia i volti piccoli
# di un gruppo sia i primi piani.
SCALES = (1280, 480)
MIN_SCORE = 0.7     # sicurezza minima del rilevatore
MIN_SIDE = 24       # volti più piccoli (nella foto intera) non si confrontano bene
# Lato minimo del volto in percentuale del lato corto della foto: scarta le facce di
# pochi pixel sullo sfondo, qualunque sia la risoluzione della foto.
MIN_PERCENT = 2.0
OVERLAP = 0.4
THUMB = 112

_models: tuple | None = None


@dataclass
class Face:
    box: tuple[float, float, float, float]  # x, y, larghezza, altezza: frazioni della foto
    score: float
    size: float                              # lato minore in pixel della foto intera
    vector: np.ndarray                       # 128 valori, lunghezza 1
    thumb: bytes = b""                       # ritaglio JPEG per la finestra Persone


def _load() -> tuple:
    global _models
    if _models is None:
        missing = [p.name for p in (DETECTOR, RECOGNIZER) if not p.exists()]
        if missing:
            raise FileNotFoundError(_("Face models missing in photolibre/models: ")
                                    + ", ".join(missing))
        detector = cv2.FaceDetectorYN.create(str(DETECTOR), "", (320, 320), MIN_SCORE, 0.3, 500)
        _models = detector, cv2.FaceRecognizerSF.create(str(RECOGNIZER), "")
    return _models


def set_min_score(score: float) -> None:
    """Sicurezza minima del rilevatore: più bassa trova volti piccoli, mossi o di
    profilo, insieme a qualche falso volto."""
    global MIN_SCORE
    MIN_SCORE = score
    if _models is not None:
        _models[0].setScoreThreshold(score)


def set_min_percent(percent: float) -> None:
    """Lato minimo di un volto, in percentuale del lato corto della foto."""
    global MIN_PERCENT
    MIN_PERCENT = percent


def _overlap(a: np.ndarray, b: np.ndarray) -> float:
    """Intersezione sull'area del più piccolo: due riquadri dello stesso volto."""
    x0, y0 = max(a[0], b[0]), max(a[1], b[1])
    x1 = min(a[0] + a[2], b[0] + b[2])
    y1 = min(a[1] + a[3], b[1] + b[3])
    inside = max(0.0, x1 - x0) * max(0.0, y1 - y0)
    return inside / max(1e-6, min(a[2] * a[3], b[2] * b[3]))


def _detect(bgr: np.ndarray) -> list[np.ndarray]:
    """Righe di YuNet (riquadro, 5 punti, sicurezza) in pixel di `bgr`, senza doppioni."""
    detector, _unused = _load()
    found: list[np.ndarray] = []
    longest = max(bgr.shape[:2])
    for side in SCALES:
        scale = min(1.0, side / longest)
        small = bgr if scale == 1.0 else cv2.resize(
            bgr, None, fx=scale, fy=scale, interpolation=cv2.INTER_AREA)
        detector.setInputSize((small.shape[1], small.shape[0]))
        _unused, rows = detector.detect(small)
        for row in rows if rows is not None else []:
            full = row.copy()
            full[:14] /= scale
            found.append(full)
    found.sort(key=lambda r: -r[14])
    kept: list[np.ndarray] = []
    for row in found:
        if all(_overlap(row, other) < OVERLAP for other in kept):
            kept.append(row)
    return kept


def _thumbnail(bgr: np.ndarray, row: np.ndarray) -> bytes:
    """Il volto con un po' di contorno, quadrato, THUMB pixel."""
    height, width = bgr.shape[:2]
    half = 0.65 * max(row[2], row[3])
    cx, cy = row[0] + row[2] / 2, row[1] + row[3] / 2
    x0, y0 = max(0, int(cx - half)), max(0, int(cy - half))
    x1, y1 = min(width, int(cx + half)), min(height, int(cy + half))
    crop = bgr[y0:y1, x0:x1]
    scale = THUMB / max(crop.shape[:2])
    crop = cv2.resize(crop, None, fx=scale, fy=scale, interpolation=cv2.INTER_AREA)
    ok, data = cv2.imencode(".jpg", crop, [cv2.IMWRITE_JPEG_QUALITY, 85])
    return data.tobytes() if ok else b""


def find(image: Image.Image) -> list[Face]:
    """I volti di un'immagine RGB già dritta, grande quanto l'originale."""
    _unused, recognizer = _load()
    bgr = cv2.cvtColor(np.asarray(image.convert("RGB")), cv2.COLOR_RGB2BGR)
    height, width = bgr.shape[:2]
    faces = []
    smallest = max(MIN_SIDE, MIN_PERCENT / 100 * min(width, height))
    for row in _detect(bgr):
        side = float(min(row[2], row[3]))
        if side < smallest:
            continue
        vector = recognizer.feature(recognizer.alignCrop(bgr, row))[0].astype(np.float32)
        norm = float(np.linalg.norm(vector))
        if not norm:
            continue
        x, y = max(0.0, row[0] / width), max(0.0, row[1] / height)
        w = min(1.0 - x, row[2] / width)
        h = min(1.0 - y, row[3] / height)
        faces.append(Face((float(x), float(y), float(w), float(h)), float(row[14]), side,
                          vector / norm, _thumbnail(bgr, row)))
    return faces
