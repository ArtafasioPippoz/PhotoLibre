"""Ingrandimento con l'AI (Real-ESRGAN x4plus), tutto su questo computer.

Il modello (circa 64 MB) si scarica la prima volta che serve, dopo una domanda.
La rete RRDBNet è riscritta qui con gli stessi nomi dei pesi originali, così non
servono altre librerie oltre a torch. L'immagine si elabora a riquadri per non
esaurire la memoria; il risultato è un file nuovo, l'originale non si tocca.
"""
from __future__ import annotations

import os
import ssl
import urllib.request
from pathlib import Path
from typing import Callable

from PIL import Image, ImageOps

from photolibre import tagging
from photolibre.i18n import _

MODEL_URL = ("https://github.com/xinntao/Real-ESRGAN/releases/download/v0.1.0/"
             "RealESRGAN_x4plus.pth")
MODEL = tagging.MODELS / "RealESRGAN_x4plus.pth"
MODEL_MB = 64
SCALE = 4            # la rete ingrandisce sempre 4 volte; per x2 si riduce dopo
MAX_SIDE = 8000      # lato massimo del risultato
TILE = 192           # riquadri dell'originale, con un bordo che poi si scarta
PAD = 12

Progress = Callable[[int, int, str], "bool | None"] | None

_net = None


def _ssl_context() -> ssl.SSLContext:
    """Certificati di certifi: il Python di python.org su macOS non usa quelli di sistema."""
    try:
        import certifi
        return ssl.create_default_context(cafile=certifi.where())
    except ImportError:
        return ssl.create_default_context()


def available() -> bool:
    return MODEL.exists()


def fetch(url: str, target: Path, megabytes: int, progress: Progress = None) -> None:
    """Scarica `url` in `target`; se si ferma o fallisce non resta un file a metà."""
    target.parent.mkdir(parents=True, exist_ok=True)
    partial = target.with_suffix(".part")
    try:
        with urllib.request.urlopen(url, timeout=60, context=_ssl_context()) as answer, open(partial, "wb") as out:
            total = int(answer.headers.get("Content-Length") or megabytes * 1_000_000)
            done = 0
            while chunk := answer.read(1 << 16):
                out.write(chunk)
                done += len(chunk)
                if progress and progress(done // 1_000_000, max(1, total // 1_000_000),
                                         _("model")) is False:
                    raise InterruptedError(_("Download stopped"))
        os.replace(partial, target)
    finally:
        partial.unlink(missing_ok=True)


def download(progress: Progress = None) -> None:
    fetch(MODEL_URL, MODEL, MODEL_MB, progress)


def _build():
    import torch
    from torch import nn
    from torch.nn import functional as F

    class DenseBlock(nn.Module):
        def __init__(self, nf: int = 64, gc: int = 32) -> None:
            super().__init__()
            self.conv1 = nn.Conv2d(nf, gc, 3, 1, 1)
            self.conv2 = nn.Conv2d(nf + gc, gc, 3, 1, 1)
            self.conv3 = nn.Conv2d(nf + 2 * gc, gc, 3, 1, 1)
            self.conv4 = nn.Conv2d(nf + 3 * gc, gc, 3, 1, 1)
            self.conv5 = nn.Conv2d(nf + 4 * gc, nf, 3, 1, 1)
            self.lrelu = nn.LeakyReLU(0.2, inplace=True)

        def forward(self, x):
            x1 = self.lrelu(self.conv1(x))
            x2 = self.lrelu(self.conv2(torch.cat((x, x1), 1)))
            x3 = self.lrelu(self.conv3(torch.cat((x, x1, x2), 1)))
            x4 = self.lrelu(self.conv4(torch.cat((x, x1, x2, x3), 1)))
            x5 = self.conv5(torch.cat((x, x1, x2, x3, x4), 1))
            return x5 * 0.2 + x

    class RRDB(nn.Module):
        def __init__(self, nf: int) -> None:
            super().__init__()
            self.rdb1, self.rdb2, self.rdb3 = DenseBlock(nf), DenseBlock(nf), DenseBlock(nf)

        def forward(self, x):
            return self.rdb3(self.rdb2(self.rdb1(x))) * 0.2 + x

    class RRDBNet(nn.Module):
        def __init__(self, nf: int = 64, blocks: int = 23) -> None:
            super().__init__()
            self.conv_first = nn.Conv2d(3, nf, 3, 1, 1)
            self.body = nn.Sequential(*[RRDB(nf) for _unused in range(blocks)])
            self.conv_body = nn.Conv2d(nf, nf, 3, 1, 1)
            self.conv_up1 = nn.Conv2d(nf, nf, 3, 1, 1)
            self.conv_up2 = nn.Conv2d(nf, nf, 3, 1, 1)
            self.conv_hr = nn.Conv2d(nf, nf, 3, 1, 1)
            self.conv_last = nn.Conv2d(nf, 3, 3, 1, 1)
            self.lrelu = nn.LeakyReLU(0.2, inplace=True)

        def forward(self, x):
            feat = self.conv_first(x)
            feat = feat + self.conv_body(self.body(feat))
            feat = self.lrelu(self.conv_up1(F.interpolate(feat, scale_factor=2, mode="nearest")))
            feat = self.lrelu(self.conv_up2(F.interpolate(feat, scale_factor=2, mode="nearest")))
            return self.conv_last(self.lrelu(self.conv_hr(feat)))

    return RRDBNet


def _device():
    import torch
    if torch.backends.mps.is_available():
        return torch.device("mps")
    if torch.cuda.is_available():
        return torch.device("cuda")
    return torch.device("cpu")


def _load():
    global _net
    if _net is None:
        import torch
        if not MODEL.exists():
            raise FileNotFoundError(_("Upscaling model missing: {0}").format(MODEL.name))
        net = _build()()
        state = torch.load(MODEL, map_location="cpu", weights_only=True)
        net.load_state_dict(state.get("params_ema") or state.get("params") or state)
        _net = net.eval().to(_device())
    return _net


def _run(net, image: Image.Image, stop: Callable[[], bool] | None = None) -> Image.Image:
    """Passa l'immagine nella rete a riquadri e ricuce il risultato 4 volte più grande."""
    import numpy as np
    import torch

    device = next(net.parameters()).device
    data = torch.from_numpy(np.asarray(image, np.float32) / 255).permute(2, 0, 1)[None]
    _b, _c, height, width = data.shape
    out = torch.zeros((1, 3, height * SCALE, width * SCALE))
    with torch.no_grad():
        for top in range(0, height, TILE):
            for left in range(0, width, TILE):
                if stop and stop():
                    raise InterruptedError
                y0, x0 = max(0, top - PAD), max(0, left - PAD)
                y1, x1 = min(height, top + TILE + PAD), min(width, left + TILE + PAD)
                result = net(data[:, :, y0:y1, x0:x1].to(device)).cpu()
                inner_h, inner_w = min(TILE, height - top), min(TILE, width - left)
                oy, ox = (top - y0) * SCALE, (left - x0) * SCALE
                out[:, :, top * SCALE:(top + inner_h) * SCALE,
                    left * SCALE:(left + inner_w) * SCALE] = \
                    result[:, :, oy:oy + inner_h * SCALE, ox:ox + inner_w * SCALE]
    pixels = (out[0].clamp(0, 1).permute(1, 2, 0).numpy() * 255).round().astype("uint8")
    return Image.fromarray(pixels, "RGB")


def target_for(source: Path, factor: int) -> Path:
    """IMG_1.heic -> IMG_1_x2.jpg accanto; un numero in più se c'è già."""
    target = source.with_name(f"{source.stem}_x{factor}.jpg")
    number = 2
    while target.exists():
        target = source.with_name(f"{source.stem}_x{factor}_{number}.jpg")
        number += 1
    return target


def fits(width: int, height: int, factor: int) -> bool:
    return max(width, height) * factor <= MAX_SIDE


def upscale(source: Path, factor: int = 2, rotation: int = 0,
            stop: Callable[[], bool] | None = None) -> Path:
    """Scrive la foto ingrandita `factor` volte (2 o 4) accanto all'originale e ne
    ritorna il percorso. Data, GPS e profilo colore restano; l'orientamento diventa
    parte dei pixel."""
    source = Path(source)
    with Image.open(source) as im:
        exif = im.getexif()
        profile = im.info.get("icc_profile")
        upright = ImageOps.exif_transpose(im).convert("RGB")
    if rotation:
        upright = upright.rotate(-rotation, expand=True)
    if not fits(*upright.size, factor):
        raise ValueError(_("too large to enlarge {0} times").format(factor))
    big = _run(_load(), upright, stop)
    if factor != SCALE:
        big = big.resize((upright.width * factor, upright.height * factor),
                         Image.Resampling.LANCZOS)
    exif[0x0112] = 1  # già dritta
    options = {"quality": 95, "exif": exif.tobytes()}
    if profile:
        options["icc_profile"] = profile
    target = target_for(source, factor)
    try:
        big.save(target, "JPEG", **options)
    except BaseException:
        target.unlink(missing_ok=True)
        raise
    stat = source.stat()
    os.utime(target, ns=(stat.st_atime_ns, stat.st_mtime_ns))
    return target
