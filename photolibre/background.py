"""Sfondo: sfocarlo o toglierlo, con i modelli U²-Net di rembg fatti girare da OpenCV.

Gli stessi modelli e la stessa preparazione dell'immagine di rembg (danielgatis/rembg,
MIT; U²-Net, Apache-2.0), senza il pacchetto rembg: OpenCV c'è già. Il modello si
scarica la prima volta che serve, dopo una domanda. Tutto resta su questo computer.
"""
from __future__ import annotations

from pathlib import Path

import cv2
import numpy as np
from PIL import Image, ImageOps

from photolibre import tagging, tools, upscale
from photolibre.i18n import _

_RELEASES = "https://github.com/danielgatis/rembg/releases/download/v0.0.0/"
# nome -> (megabyte, descrizione)
MODELS = {
    "u2net": (176, _("Precise model (176 MB)")),
    "u2netp": (5, _("Light model (5 MB)")),
}
SIDE = 320  # il lato dell'immagine che la rete si aspetta
MEAN = np.float32([0.485, 0.456, 0.406])
STD = np.float32([0.229, 0.224, 0.225])
SUFFIX = {"blur": "bokeh", "remove": "cutout"}
MIN_CONFIDENCE = 0.3          # il punto più sicuro della maschera, prima di riscalarla
MIN_SHARE, MAX_SHARE = 0.02, 0.95  # quanta parte della foto è soggetto

_nets: dict[str, cv2.dnn.Net] = {}


def model_path(name: str) -> Path:
    return tagging.MODELS / f"{name}.onnx"


def available(name: str) -> bool:
    return model_path(name).exists()


def download(name: str, progress=None) -> None:
    upscale.fetch(_RELEASES + f"{name}.onnx", model_path(name), MODELS[name][0], progress)


def _net(name: str) -> cv2.dnn.Net:
    if name not in _nets:
        path = model_path(name)
        if not path.exists():
            raise FileNotFoundError(_("Background model missing: {0}").format(path.name))
        _nets[name] = cv2.dnn.readNetFromONNX(str(path))
    return _nets[name]


def mask(image: Image.Image, name: str = "u2net") -> np.ndarray:
    """Quanto ogni pixel è soggetto, da 0 (sfondo) a 1, grande come la foto."""
    small = np.asarray(image.convert("RGB").resize((SIDE, SIDE), Image.Resampling.LANCZOS),
                       np.float32)
    small = (small / max(float(small.max()), 1e-6) - MEAN) / STD  # come rembg
    blob = small.transpose(2, 0, 1)[None].astype(np.float32)
    net = _net(name)
    net.setInput(blob)
    # La prima uscita del grafo è la maschera finale (d0), le altre sono intermedie.
    prediction = net.forward(net.getUnconnectedOutLayersNames())[0][0, 0]
    low, high = float(prediction.min()), float(prediction.max())
    if high < MIN_CONFIDENCE:  # la rete non vede un soggetto: la scala lo inventerebbe
        raise tools.NothingToDo(_("no clear subject"))
    prediction = (prediction - low) / max(high - low, 1e-6)
    share = float((prediction > 0.5).mean())
    if not MIN_SHARE <= share <= MAX_SHARE:  # un paesaggio: niente o tutto è soggetto
        raise tools.NothingToDo(_("no clear subject"))
    return cv2.resize(prediction, image.size, interpolation=cv2.INTER_LINEAR).clip(0, 1)


def blur(image: Image.Image, alpha: np.ndarray) -> Image.Image:
    """Lo sfondo sfocato come con un obiettivo luminoso; il soggetto resta nitido."""
    rgb = np.asarray(image.convert("RGB"), np.float32)
    sigma = max(image.size) / 120
    blurred = cv2.GaussianBlur(rgb, (0, 0), sigma)
    # Bordo appena morbido, così il passaggio non si vede.
    soft = cv2.GaussianBlur(alpha, (0, 0), max(1.0, sigma / 8))[..., None]
    return Image.fromarray((rgb * soft + blurred * (1 - soft)).round().astype(np.uint8))


def cutout(image: Image.Image, alpha: np.ndarray) -> Image.Image:
    """Il soggetto su fondo trasparente (PNG)."""
    result = image.convert("RGBA")
    result.putalpha(Image.fromarray((alpha * 255).round().astype(np.uint8)))
    return result


def target_for(source: Path, mode: str) -> Path:
    extension = ".png" if mode == "remove" else ".jpg"
    stem = f"{source.stem}_{SUFFIX[mode]}"
    target = source.with_name(stem + extension)
    number = 2
    while target.exists():
        target = source.with_name(f"{stem}_{number}{extension}")
        number += 1
    return target


def apply(source: Path, mode: str, name: str = "u2net", rotation: int = 0) -> Path:
    """mode "blur": nome_bokeh.jpg; "remove": nome_cutout.png. Ritorna il file nuovo."""
    source = Path(source)
    with Image.open(source) as im:
        exif = im.getexif()
        profile = im.info.get("icc_profile")
        upright = ImageOps.exif_transpose(im).convert("RGB")
    if rotation:
        upright = upright.rotate(-rotation, expand=True)
    alpha = mask(upright, name)
    target = target_for(source, mode)
    if mode == "blur":
        tools.save_derived(source, blur(upright, alpha), target, exif, profile)
        return target
    exif[0x0112] = 1
    try:
        cutout(upright, alpha).save(target, "PNG", exif=exif.tobytes(),
                                    **({"icc_profile": profile} if profile else {}))
    except BaseException:
        target.unlink(missing_ok=True)
        raise
    return target
