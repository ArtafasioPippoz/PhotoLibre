"""Restauro dei volti con GFPGAN v1.4, tutto su questo computer, in PyTorch.

Trova i volti con il rilevatore YuNet già usato per le persone, allinea ciascun volto
a un modello standard di 512 px, lo restaura con la rete di `gfpgan_arch` e lo
reinserisce nella foto con un bordo sfumato. Il modello (`GFPGANv1.4.pth`, circa
350 MB) è in `photolibre/models`. Il file restaurato è nuovo accanto all'originale,
che non si tocca.
"""
from __future__ import annotations

import os
from pathlib import Path
from typing import Callable

import cv2
import numpy as np
import torch
from PIL import Image, ImageOps

from photolibre import faces, tagging, upscale
from photolibre.i18n import _

MODEL_NAME = "GFPGANv1.4.pth"
MODEL_URL = ("https://github.com/TencentARC/GFPGAN/releases/download/v1.3.0/"
             "GFPGANv1.4.pth")
MODEL = tagging.MODELS / MODEL_NAME
MODEL_MB = 350

SIZE = 512  # lato del volto allineato, come nel modello
# Cinque punti standard (occhi, naso, angoli della bocca) per un volto di 512 px, FFHQ.
TEMPLATE = np.array([[192.98138, 239.94708], [318.90277, 240.1936], [256.63416, 314.01935],
                     [201.26117, 371.41043], [313.08905, 371.15118]], dtype=np.float32)
# Valori predefiniti e limiti dei cursori della GUI.
DEFAULTS = {"strength": 75, "softness": 20, "size": 100}  # %, px, %
LIMITS = {"strength": (0, 100), "softness": (2, 60), "size": (50, 120)}
Progress = Callable[[int, int, str], "bool | None"] | None

_net = None


def available() -> bool:
    """True se il modello è già sul computer."""
    return MODEL.exists()


def download(progress: Progress = None) -> None:
    upscale.fetch(MODEL_URL, MODEL, MODEL_MB, progress)


def _load():
    """Carica la rete una volta sola; errore se il file dei pesi non combacia."""
    global _net
    if _net is None:
        from photolibre.gfpgan_arch import GFPGANv1Clean
        net = GFPGANv1Clean(out_size=SIZE, num_style_feat=512, channel_multiplier=2, num_mlp=8,
                            input_is_latent=True, different_w=True, narrow=1, sft_half=True)
        state = torch.load(MODEL, map_location="cpu", weights_only=True)["params_ema"]
        net.load_state_dict(state, strict=True)
        _net = net.eval()
    return _net


def _clamped(name: str, value) -> float:
    low, high = LIMITS[name]
    return min(high, max(low, float(value)))


def _restore_face(net, face_bgr: np.ndarray) -> np.ndarray:
    """Un volto allineato di 512 px (BGR) restaurato, sempre 512 px BGR."""
    rgb = cv2.cvtColor(face_bgr, cv2.COLOR_BGR2RGB)
    tensor = torch.from_numpy(rgb).permute(2, 0, 1).float().div(255).sub(0.5).div(0.5).unsqueeze(0)
    with torch.no_grad():
        out = net(tensor, randomize_noise=False)[0]
    out = out.clamp(-1, 1).add(1).mul(127.5).round().byte().permute(1, 2, 0).numpy()
    return cv2.cvtColor(out, cv2.COLOR_RGB2BGR)


def _feather_mask(softness: int, size: int) -> np.ndarray:
    """Maschera 512 px a ovale, sull'ovale del volto: piena dentro, sfumata verso l'esterno.
    `size` (%) allarga o stringe l'ovale; `softness` (px) è la sfumatura del bordo."""
    mask = np.zeros((SIZE, SIZE), np.float32)
    scale = size / 100
    cv2.ellipse(mask, (SIZE // 2, int(SIZE * 0.52)),
                (int(SIZE * 0.24 * scale), int(SIZE * 0.32 * scale)), 0, 0, 360, 1.0, -1)
    kernel = 2 * int(softness) + 1
    return cv2.GaussianBlur(mask, (kernel, kernel), 0)


def restore_faces(image: Image.Image, strength: float = DEFAULTS["strength"],
                  softness: float = DEFAULTS["softness"], size: float = DEFAULTS["size"],
                  progress: Progress = None) -> Image.Image:
    """Restaura tutti i volti trovati in `image`; senza volti restituisce la foto invariata.

    strength: quanto del volto restaurato entra nel risultato (0 = niente, 100 = tutto).
    softness: sfumatura del bordo in pixel del volto allineato.
    size: grandezza dell'ovale su cui si applica il restauro, in percentuale.
    """
    if not available():
        raise FileNotFoundError(_("Face model not downloaded yet: ") + str(MODEL))
    bgr = cv2.cvtColor(np.asarray(image.convert("RGB")), cv2.COLOR_RGB2BGR)
    rows = faces._detect(bgr)
    if not rows:
        return image.convert("RGB")

    mix = _clamped("strength", strength) / 100
    mask = _feather_mask(int(_clamped("softness", softness)), int(_clamped("size", size)))
    net = _load()
    height, width = bgr.shape[:2]
    result = bgr.astype(np.float32)
    for number, row in enumerate(rows, start=1):
        if progress and progress(number - 1, len(rows), _("faces")) is False:
            raise InterruptedError(_("Restoration stopped"))
        points = row[4:14].reshape(5, 2).astype(np.float32)
        matrix, _inliers = cv2.estimateAffinePartial2D(points, TEMPLATE, method=cv2.LMEDS)
        if matrix is None:
            continue
        aligned = cv2.warpAffine(bgr, matrix, (SIZE, SIZE), flags=cv2.INTER_CUBIC,
                                 borderMode=cv2.BORDER_REFLECT)
        restored = _restore_face(net, aligned).astype(np.float32)
        blended = restored * mix + aligned.astype(np.float32) * (1 - mix)
        back = cv2.invertAffineTransform(matrix)
        pasted = cv2.warpAffine(blended, back, (width, height), flags=cv2.INTER_CUBIC)
        weight = cv2.warpAffine(mask, back, (width, height))[..., None]
        result = pasted * weight + result * (1 - weight)
    if progress:
        progress(len(rows), len(rows), _("faces"))
    out = np.clip(result, 0, 255).round().astype(np.uint8)
    return Image.fromarray(cv2.cvtColor(out, cv2.COLOR_BGR2RGB))


def target_for(source: Path) -> Path:
    """IMG_1.heic -> IMG_1_restored.jpg accanto; un numero in più se c'è già."""
    target = source.with_name(f"{source.stem}_restored.jpg")
    number = 2
    while target.exists():
        target = source.with_name(f"{source.stem}_restored_{number}.jpg")
        number += 1
    return target


def restore_file(source: Path, rotation: int = 0, strength: float = DEFAULTS["strength"],
                 softness: float = DEFAULTS["softness"], size: float = DEFAULTS["size"]) -> Path:
    """Scrive la foto con i volti restaurati accanto all'originale e ne ritorna il percorso.
    Data, GPS e profilo colore restano; l'orientamento diventa parte dei pixel."""
    source = Path(source)
    with Image.open(source) as im:
        exif = im.getexif()
        profile = im.info.get("icc_profile")
        upright = ImageOps.exif_transpose(im).convert("RGB")
    if rotation:
        upright = upright.rotate(-rotation, expand=True)
    fixed = restore_faces(upright, strength, softness, size)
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
