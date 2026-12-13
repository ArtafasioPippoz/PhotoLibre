"""Regolazioni delle foto con OpenCV. Non distruttive: nel catalogo si salvano solo i
valori, e si applicano alla copia o alla conversione.

Un insieme di regolazioni è un dizionario con le sole voci diverse da zero, per esempio
{"exposure": 20, "auto_wb": True, "crop": [0.1, 0.0, 0.9, 1.0]}.
"""
from __future__ import annotations

import json
import math

import cv2
import numpy as np
from PIL import Image
from photolibre.i18n import _

# chiave -> (nome, minimo, massimo). Zero significa "nessuna modifica".
SLIDERS = {
    "exposure": (_("Exposure"), -100, 100),
    "brightness": (_("Brightness"), -100, 100),
    "contrast": (_("Contrast"), -100, 100),
    "gamma": (_("Gamma (midtones)"), -100, 100),
    "shadows": (_("Shadows"), -100, 100),
    "highlights": (_("Highlights"), -100, 100),
    "clahe": (_("Local contrast"), 0, 100),
    "temperature": (_("Temperature"), -100, 100),
    "tint": (_("Tint (green / magenta)"), -100, 100),
    "saturation": (_("Saturation"), -100, 100),
    "hue": (_("Hue"), -180, 180),
    "sharpness": (_("Sharpness"), 0, 100),
    "denoise": (_("Noise reduction"), 0, 100),
    "straighten": (_("Straighten (tenths of a degree)"), -300, 300),  # ±30°
}
SWITCHES = {
    "auto_levels": _("Auto contrast"),
    "auto_wb": _("Auto white balance"),
    "flip": _("Mirror"),
}
EFFECTS = {
    "": _("None"),
    "bn": _("Black and white"),
    "disegno": _("Pencil drawing"),
    "stile": _("Stylized"),
    "dettagli": _("Enhanced detail"),
}
GEOMETRY = ("flip", "straighten", "crop")  # proprie di ogni foto: non si copiano ad altre
REFERENCE = 1600  # lato lungo a cui sono tarati i raggi dei filtri


# ----------------------------------------------------------------------
# Valori
# ----------------------------------------------------------------------

def clean(params: dict | None) -> dict:
    """Solo le voci riconosciute, nei limiti e diverse da "nessuna modifica"."""
    result: dict = {}
    for key, value in (params or {}).items():
        if key in SLIDERS and isinstance(value, (int, float)):
            _unused, low, high = SLIDERS[key]
            value = int(round(min(max(value, low), high)))
            if value:
                result[key] = value
        elif key in SWITCHES and value:
            result[key] = True
        elif key == "effect" and value in EFFECTS and value:
            result[key] = value
        elif key == "crop" and isinstance(value, (list, tuple)) and len(value) == 4:
            x0, y0, x1, y1 = (min(max(float(v), 0.0), 1.0) for v in value)
            if x1 - x0 >= 0.02 and y1 - y0 >= 0.02 and (x0, y0, x1, y1) != (0, 0, 1, 1):
                result[key] = [round(v, 5) for v in (x0, y0, x1, y1)]
    return result


def dumps(params: dict | None) -> str | None:
    """Testo da salvare nel catalogo; None se non c'è nessuna modifica."""
    params = clean(params)
    return json.dumps(params, sort_keys=True) if params else None


def loads(text: str | None) -> dict:
    try:
        data = json.loads(text) if text else {}
    except ValueError:
        return {}
    return clean(data) if isinstance(data, dict) else {}


def describe(params: dict) -> str:
    names = []
    for key, value in clean(params).items():
        if key in SLIDERS:
            names.append(f"{SLIDERS[key][0].split(' (')[0].lower()} {value:+d}")
        elif key in SWITCHES:
            names.append(SWITCHES[key].lower())
        elif key == "effect":
            names.append(EFFECTS[value].lower())
        else:
            names.append(_("crop"))
    return ", ".join(names)


def with_look_of(target: dict, source: dict) -> dict:
    """Luce, colore, dettaglio ed effetto di `source`; la geometria resta di `target`."""
    kept = {k: v for k, v in clean(target).items() if k in GEOMETRY}
    look = {k: v for k, v in clean(source).items() if k not in GEOMETRY}
    return {**look, **kept}


def rotate_crop(params: dict, degrees: int) -> dict:
    """Aggiorna il ritaglio quando la foto di base ruota di `degrees` gradi orari."""
    params = clean(params)
    if "crop" not in params:
        return params
    # Il ritaglio è sulla foto già specchiata: lì la rotazione appare al contrario.
    turns = ((-degrees if params.get("flip") else degrees) // 90) % 4
    x0, y0, x1, y1 = params["crop"]
    for _unused in range(turns):
        x0, y0, x1, y1 = 1 - y1, x0, 1 - y0, x1
    return clean({**params, "crop": [x0, y0, x1, y1]})


# ----------------------------------------------------------------------
# Passi
# ----------------------------------------------------------------------

def _geometry(img: np.ndarray, p: dict) -> np.ndarray:
    if p.get("flip"):
        img = cv2.flip(img, 1)
    if "straighten" in p:
        angle = p["straighten"] / 10
        h, w = img.shape[:2]
        matrix = cv2.getRotationMatrix2D((w / 2, h / 2), -angle, 1.0)
        turned = cv2.warpAffine(img, matrix, (w, h), flags=cv2.INTER_CUBIC,
                                borderMode=cv2.BORDER_REPLICATE)
        # Il più grande rettangolo con le stesse proporzioni senza angoli vuoti.
        a = math.radians(abs(angle))
        scale = 1 / (math.cos(a) + math.sin(a) * max(w / h, h / w))
        nw, nh = max(1, int(w * scale)), max(1, int(h * scale))
        x, y = (w - nw) // 2, (h - nh) // 2
        img = turned[y:y + nh, x:x + nw]
    if "crop" in p:
        h, w = img.shape[:2]
        x0, y0, x1, y1 = p["crop"]
        left, top = int(round(x0 * w)), int(round(y0 * h))
        img = img[top:max(top + 1, int(round(y1 * h))),
                  left:max(left + 1, int(round(x1 * w)))]
    return np.ascontiguousarray(img)


def _sample(img: np.ndarray) -> np.ndarray:
    """Pochi pixel regolari: le statistiche vengono uguali su anteprima e originale."""
    step = max(1, max(img.shape[:2]) // 500)
    return img[::step, ::step]


def _balance(img: np.ndarray, p: dict) -> np.ndarray:
    gains = np.ones(3)
    if p.get("auto_wb"):  # ipotesi del "mondo grigio": in media i tre colori si pareggiano
        means = _sample(img).reshape(-1, 3).mean(axis=0)
        gains *= np.clip(means.mean() / np.maximum(means, 1), 0.6, 1.6)
    temperature, tint = p.get("temperature", 0) / 100, p.get("tint", 0) / 100
    gains *= (1 + 0.3 * temperature, 1 - 0.2 * tint, 1 - 0.3 * temperature)
    if np.allclose(gains, 1):
        return img
    table = np.clip(np.outer(np.arange(256), gains), 0, 255).astype(np.uint8)
    return cv2.LUT(img, table.reshape(256, 1, 3))


def _levels(img: np.ndarray) -> np.ndarray:
    gray = cv2.cvtColor(_sample(img).copy(), cv2.COLOR_RGB2GRAY)
    low, high = np.percentile(gray, (0.5, 99.5))
    if high - low < 10:  # foto quasi uniforme: allargarla farebbe solo rumore
        return img
    table = np.clip((np.arange(256) - low) * 255 / (high - low), 0, 255).astype(np.uint8)
    return cv2.LUT(img, table)


def tone_curve(p: dict) -> np.ndarray:
    """La curva (256 valori) di esposizione, ombre, luci, gamma, contrasto e luminosità."""
    x = np.arange(256) / 255
    if "exposure" in p:  # fino a +/- 2 stop, calcolati sulla luce lineare
        x = np.clip(x ** 2.2 * 2 ** (p["exposure"] / 50), 0, 1) ** (1 / 2.2)
    if "shadows" in p:  # agisce sui toni scuri lasciando fermi il nero e il bianco
        x = x + 0.9 * p["shadows"] / 100 * x * (1 - x) ** 3
    if "highlights" in p:
        x = x + 0.9 * p["highlights"] / 100 * (1 - x) * x ** 3
    if "gamma" in p:
        x = np.clip(x, 0, 1) ** (2 ** (-p["gamma"] / 100))
    if "contrast" in p:
        x = (x - 0.5) * 2 ** (p["contrast"] / 100) + 0.5
    x = x + p.get("brightness", 0) / 255
    return np.clip(np.round(x * 255), 0, 255).astype(np.uint8)


def _colour(img: np.ndarray, p: dict) -> np.ndarray:
    if "hue" not in p and "saturation" not in p:
        return img
    h, s, v = cv2.split(cv2.cvtColor(img, cv2.COLOR_RGB2HSV))
    if "hue" in p:  # in OpenCV la tonalità va da 0 a 179
        h = ((h.astype(np.int16) + round(p["hue"] / 2)) % 180).astype(np.uint8)
    if "saturation" in p:
        s = cv2.convertScaleAbs(s, alpha=1 + p["saturation"] / 100)
    return cv2.cvtColor(cv2.merge((h, s, v)), cv2.COLOR_HSV2RGB)


def _effect(img: np.ndarray, name: str, scale: float) -> np.ndarray:
    if name == "bn":
        return cv2.cvtColor(cv2.cvtColor(img, cv2.COLOR_RGB2GRAY), cv2.COLOR_GRAY2RGB)
    bgr = cv2.cvtColor(img, cv2.COLOR_RGB2BGR)
    if name == "disegno":
        gray, _unused = cv2.pencilSketch(bgr, sigma_s=min(200, 60 * scale), sigma_r=0.07,
                                   shade_factor=0.05)
        return cv2.cvtColor(gray, cv2.COLOR_GRAY2RGB)
    if name == "stile":
        out = cv2.stylization(bgr, sigma_s=min(200, 60 * scale), sigma_r=0.45)
    else:
        out = cv2.detailEnhance(bgr, sigma_s=min(200, 10 * scale), sigma_r=0.15)
    return cv2.cvtColor(out, cv2.COLOR_BGR2RGB)


def apply_array(img: np.ndarray, params: dict, scale: float | None = None) -> np.ndarray:
    """Applica le regolazioni a un'immagine RGB a 8 bit; non modifica l'originale.

    scale: lato lungo della foto intera diviso REFERENCE, se `img` ne è già un ritaglio.
    """
    p = clean(params)
    if not p:
        return img
    if scale is None:
        scale = max(img.shape[:2]) / REFERENCE
    img = _geometry(img, p)
    if "denoise" in p:
        strength = p["denoise"] / 100 * 12
        img = cv2.fastNlMeansDenoisingColored(img, None, strength, strength, 7, 21)
    img = _balance(img, p)
    if p.get("auto_levels"):
        img = _levels(img)
    if any(k in p for k in ("exposure", "shadows", "highlights", "gamma", "contrast",
                            "brightness")):
        img = cv2.LUT(img, tone_curve(p))
    if "clahe" in p:  # solo sulla luminosità, per non alterare i colori
        light, a, b = cv2.split(cv2.cvtColor(img, cv2.COLOR_RGB2LAB))
        light = cv2.createCLAHE(0.5 + 3.5 * p["clahe"] / 100, (8, 8)).apply(light)
        img = cv2.cvtColor(cv2.merge((light, a, b)), cv2.COLOR_LAB2RGB)
    img = _colour(img, p)
    if "sharpness" in p:  # maschera di contrasto
        amount = 1.5 * p["sharpness"] / 100
        soft = cv2.GaussianBlur(img, (0, 0), max(0.6, 1.2 * scale))
        img = cv2.addWeighted(img, 1 + amount, soft, -amount, 0)
    if "effect" in p:
        img = _effect(img, p["effect"], scale)
    return img


def apply(image: Image.Image, params: dict) -> Image.Image:
    if not clean(params):
        return image
    return Image.fromarray(apply_array(np.asarray(image.convert("RGB")), params))


def map_box(box: tuple, params: dict, size: tuple[int, int]) -> tuple:
    """Dove finisce un riquadro (x, y, w, h in frazioni della foto di base, grande
    `size`) dopo specchiatura, raddrizzamento e ritaglio. Può uscire da 0-1."""
    p = clean(params)
    x, y, w, h = box
    if p.get("flip"):
        x = 1 - x - w
    cx, cy = x + w / 2, y + h / 2
    if "straighten" in p:
        width, height = size
        a = math.radians(p["straighten"] / 10)
        scale = 1 / (math.cos(abs(a)) + math.sin(abs(a)) * max(width / height, height / width))
        dx, dy = (cx - 0.5) * width, (cy - 0.5) * height
        cx = 0.5 + (dx * math.cos(a) - dy * math.sin(a)) / (width * scale)
        cy = 0.5 + (dx * math.sin(a) + dy * math.cos(a)) / (height * scale)
        w, h = w / scale, h / scale
    if "crop" in p:
        x0, y0, x1, y1 = p["crop"]
        cx, cy = (cx - x0) / (x1 - x0), (cy - y0) / (y1 - y0)
        w, h = w / (x1 - x0), h / (y1 - y0)
    return cx - w / 2, cy - h / 2, w, h


def histogram(img: np.ndarray) -> np.ndarray:
    """(3, 256): quanti pixel per ogni valore di rosso, verde e blu."""
    return np.stack([np.bincount(img[..., c].ravel(), minlength=256) for c in range(3)])
