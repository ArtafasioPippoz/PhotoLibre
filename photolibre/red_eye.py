"""Rimozione degli occhi rossi del flash, tutto su questo computer.

I punti degli occhi vengono dal rilevatore YuNet già usato per i volti (`faces`). Attorno a
ciascun occhio c'è un cerchio, proporzionato alla larghezza del volto: dentro, il rosso che
supera verde e blu viene abbassato, con un bordo sfumato. Il file corretto è nuovo accanto
all'originale, che non si tocca.
"""
from __future__ import annotations

import os
from pathlib import Path
from typing import Callable

import cv2
import numpy as np
from PIL import Image, ImageOps

from photolibre import faces, tools
from photolibre.i18n import _

DEFAULTS = {"strength": 80}  # %
LIMITS = {"strength": (0, 100)}
EYE_RADIUS = 0.12  # raggio del cerchio attorno all'occhio, in percentuale della larghezza del volto
MIN_EXCESS = 60  # di quanto il rosso supera verde e blu (su 255) per contare come occhio rosso
Progress = Callable[[int, int, str], "bool | None"] | None


def _clamped(value) -> float:
    low, high = LIMITS["strength"]
    return min(max(float(value), low), high)


def _correct_eye(out: np.ndarray, x: float, y: float, radius: float, amount: float) -> bool:
    """Abbassa il rosso attorno al punto (x, y) di `out` (BGR float). True se ha toccato pixel."""
    if radius < 2 or amount <= 0:
        return False
    height, width = out.shape[:2]
    reach = int(np.ceil(radius * 1.4)) + 1
    x0, y0 = max(0, int(x) - reach), max(0, int(y) - reach)
    x1, y1 = min(width, int(x) + reach + 1), min(height, int(y) + reach + 1)
    if x1 <= x0 or y1 <= y0:
        return False
    patch = out[y0:y1, x0:x1]
    blue, green, red = patch[..., 0], patch[..., 1], patch[..., 2]
    others = np.maximum(green, blue)
    excess = red - others
    # Il rosso dell'occhio è forte e saturo; la pelle, anche arrossata, ha un rapporto basso.
    strong = np.clip((excess - MIN_EXCESS) / MIN_EXCESS, 0, 1)
    saturated = np.clip((red / np.maximum(others, 1) - 1.8) / 1.0, 0, 1)
    redness = strong * saturated * (red > 60)
    ys, xs = np.mgrid[y0:y1, x0:x1]
    dist = np.hypot(xs - x, ys - y)
    disc = np.clip((radius * 1.4 - dist) / (radius * 0.4), 0, 1)
    if (redness * disc).max() <= 0.25:  # sotto, è pelle o iride, non un occhio rosso
        return False
    weight = redness * disc * amount
    patch[..., 2] = red - excess * weight
    return True


def fix(image: Image.Image, strength: float = DEFAULTS["strength"],
        progress: Progress = None) -> tuple[Image.Image, int]:
    """Ritorna la foto con gli occhi corretti e il numero di occhi toccati.
    Senza volti, o senza rosso, ritorna la foto invariata e 0."""
    bgr = cv2.cvtColor(np.asarray(image.convert("RGB")), cv2.COLOR_RGB2BGR)
    rows = faces._detect(bgr)
    amount = _clamped(strength) / 100
    out = bgr.astype(np.float32)
    fixed = 0
    for number, row in enumerate(rows, start=1):
        if progress and progress(number - 1, len(rows), _("faces")) is False:
            raise InterruptedError(_("Red-eye removal stopped"))
        radius = EYE_RADIUS * row[2]  # row[2] è la larghezza del riquadro del volto
        for x, y in (row[4:6], row[6:8]):  # i due occhi, dai punti di YuNet
            if _correct_eye(out, float(x), float(y), radius, amount):
                fixed += 1
    if progress:
        progress(len(rows), len(rows), _("faces"))
    if not fixed:
        return image.convert("RGB"), 0
    result = np.clip(out, 0, 255).round().astype(np.uint8)
    return Image.fromarray(cv2.cvtColor(result, cv2.COLOR_BGR2RGB)), fixed


def target_for(source: Path) -> Path:
    """IMG_1.heic -> IMG_1_eyes.jpg accanto; un numero in più se c'è già."""
    target = source.with_name(f"{source.stem}_eyes.jpg")
    number = 2
    while target.exists():
        target = source.with_name(f"{source.stem}_eyes_{number}.jpg")
        number += 1
    return target


def fix_file(source: Path, rotation: int = 0, strength: float = DEFAULTS["strength"]) -> Path:
    """Scrive la foto con gli occhi corretti accanto all'originale e ne ritorna il percorso.
    Se non c'è rosso da togliere lancia tools.NothingToDo e non scrive nulla.
    Data, GPS e profilo colore restano; l'orientamento diventa parte dei pixel."""
    source = Path(source)
    with Image.open(source) as im:
        exif = im.getexif()
        profile = im.info.get("icc_profile")
        upright = ImageOps.exif_transpose(im).convert("RGB")
    if rotation:
        upright = upright.rotate(-rotation, expand=True)
    fixed, count = fix(upright, strength)
    if not count:
        raise tools.NothingToDo()
    exif[0x0112] = 1  # già dritta
    options = {"quality": 95, "exif": exif.tobytes()}
    if profile:
        options["icc_profile"] = profile
    target = target_for(source)
    try:
        fixed.save(target, "JPEG", **options)
    except BaseException:
        target.unlink(missing_ok=True)
        raise
    stat = source.stat()
    os.utime(target, ns=(stat.st_atime_ns, stat.st_mtime_ns))
    return target
