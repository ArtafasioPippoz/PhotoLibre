"""Conversione in JPEG (HEIC e file con più immagini). Gli originali non si toccano.

Nella copia convertita restano data, GPS e gli altri dati EXIF, il profilo
colore e le date del file; l'orientamento diventa parte dei pixel.
"""
from __future__ import annotations

import os
import struct
from pathlib import Path

import pillow_heif
from PIL import Image, ImageOps

from photolibre import adjust, exif_rotate
from photolibre.i18n import _

pillow_heif.register_heif_opener()

HEIC_EXTS = {".heic", ".heif"}
JPEG_EXTS = {".jpg", ".jpeg"}
# Cosa convertire in JPEG durante la copia.
COPY_FORMATS = {
    "originale": _("Same as the original"),
    "heic": _("HEIC to JPEG"),
    "jpeg": _("Everything to JPEG"),
}


def converts(extension: str, copy_format: str) -> bool:
    """Se un file con questa estensione va convertito con il formato scelto."""
    extension = extension.lower()
    if copy_format == "heic":
        return extension in HEIC_EXTS
    if copy_format == "jpeg":
        return extension not in JPEG_EXTS
    return False


def frame_count(path: Path) -> int:
    """Quante immagini contiene il file (HEIC a raffica, MPO, TIFF a più pagine)."""
    with Image.open(path) as im:
        return getattr(im, "n_frames", 1)


def _save_jpeg(frame: Image.Image, target: Path, quality: int, rotation: int,
               edits: dict | None = None) -> None:
    exif = frame.info.get("exif")
    profile = frame.info.get("icc_profile")
    upright = ImageOps.exif_transpose(frame)
    if rotation:
        upright = upright.rotate(-rotation, expand=True)
    if upright.mode in ("RGBA", "LA", "P"):
        # Il JPEG non ha la trasparenza: fondo bianco.
        rgba = upright.convert("RGBA")
        upright = Image.new("RGB", rgba.size, "white")
        upright.paste(rgba, mask=rgba.getchannel("A"))
    elif upright.mode != "RGB":
        upright = upright.convert("RGB")
        profile = None  # il profilo era per un altro spazio colore
    upright = adjust.apply(upright, edits or {})
    options = {"quality": quality}
    if profile:
        options["icc_profile"] = profile
    if exif:
        if not exif.startswith(b"Exif\x00\x00"):
            exif = b"Exif\x00\x00" + exif
        if len(exif) <= 0xFFFD:  # limite del blocco EXIF in un JPEG
            options["exif"] = exif
    upright.save(target, "JPEG", **options)
    if "exif" in options:
        # I pixel sono già dritti: l'orientamento dichiarato deve diventare "normale".
        exif_rotate.reset_orientation(target)
        try:
            exif_rotate.strip_thumbnail(target)
        except (ValueError, IndexError, struct.error) as exc:
            print(_("EXIF thumbnail not removed from {0}: {1}").format(target, exc))


def to_jpeg(source: Path, target: Path, quality: int = 92, rotation: int = 0,
            frame: int | None = None, edits: dict | None = None) -> None:
    """Scrive in JPEG l'immagine numero `frame` di `source` (None = la principale),
    ruotata di `rotation` gradi orari e con le regolazioni `edits`."""
    source, target = Path(source), Path(target)
    if target.resolve() == source.resolve():
        raise ValueError(_("conversion cannot overwrite the original"))
    stat = source.stat()
    with Image.open(source) as im:  # si apre sull'immagine principale
        if frame is not None and getattr(im, "n_frames", 1) > 1:
            im.seek(frame)
        try:
            _save_jpeg(im, target, quality, rotation, edits)
        except BaseException:
            target.unlink(missing_ok=True)  # niente file a metà
            raise
    os.utime(target, ns=(stat.st_atime_ns, stat.st_mtime_ns))


def extract_frames(source: Path, main: Path, quality: int = 92, rotation: int = 0,
                   edits: dict | None = None) -> int:
    """Salva le immagini oltre alla principale accanto a `main` (nome_2.jpg, ...).

    Ritorna quante ne ha scritte.
    """
    source, main = Path(source), Path(main)
    with Image.open(source) as im:
        count = getattr(im, "n_frames", 1)
        primary = im.tell()
    written = 0
    number = 2
    for frame in range(count):
        if frame == primary:
            continue
        while (target := main.with_name(f"{main.stem}_{number}.jpg")).exists():
            number += 1
        to_jpeg(source, target, quality, rotation, frame, edits)
        written += 1
        number += 1
    return written
