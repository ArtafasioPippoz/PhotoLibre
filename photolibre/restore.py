"""Restauro: riempie graffi e piccoli difetti indicati da una maschera (OpenCV, senza modelli).

La maschera è un'immagine in scala di grigi della stessa misura della foto: il bianco
indica i punti da ricostruire, il nero resta invariato. Il risultato è una nuova immagine
RGB; l'originale non si tocca.
"""
from __future__ import annotations

import cv2
import numpy as np
from PIL import Image

from photolibre.i18n import _

RADIUS = 3  # raggio di campionamento attorno a ogni punto, in pixel


def inpaint(image: Image.Image, mask: Image.Image, radius: int = RADIUS) -> Image.Image:
    """Ricostruisce in `image` le zone bianche di `mask` con il metodo di Telea."""
    if mask.size != image.size:
        raise ValueError(_("The mask must have the same size as the photo"))
    rgb = np.asarray(image.convert("RGB"))
    # Un pixel è da riparare se la maschera è chiara (>127), così i grigi sfumati non contano.
    binary = (np.asarray(mask.convert("L")) > 127).astype(np.uint8) * 255
    if not binary.any():
        return image.convert("RGB")
    bgr = cv2.cvtColor(rgb, cv2.COLOR_RGB2BGR)
    repaired = cv2.inpaint(bgr, binary, radius, cv2.INPAINT_TELEA)
    return Image.fromarray(cv2.cvtColor(repaired, cv2.COLOR_BGR2RGB))
