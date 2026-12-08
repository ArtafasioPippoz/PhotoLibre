"""Ruota un JPEG senza ricomprimerlo, cambiando solo il tag EXIF Orientation.

Si modifica il minimo indispensabile: se il tag esiste si cambiano 2 byte; se
manca lo si aggiunge lasciando al loro posto tutti gli altri dati EXIF.
"""
from __future__ import annotations

import os
import struct
from pathlib import Path

from photolibre.i18n import _

ORIENTATION = 0x0112
JPEG_EXTS = {".jpg", ".jpeg"}

# Orientation -> (specchiata, gradi orari applicati per mostrarla), e ritorno.
_DECODE = {1: (False, 0), 6: (False, 90), 3: (False, 180), 8: (False, 270),
           2: (True, 0), 7: (True, 90), 4: (True, 180), 5: (True, 270)}
_ENCODE = {value: key for key, value in _DECODE.items()}


def compose(orientation: int, degrees: int) -> int:
    """Il valore Orientation che mostra la foto ruotata di altri `degrees` orari."""
    mirrored, angle = _DECODE.get(orientation, (False, 0))
    return _ENCODE[mirrored, (angle + degrees) % 360]


def _find_exif(data: bytes) -> tuple[int, int] | None:
    """(inizio del segmento APP1 Exif, lunghezza dichiarata), se c'è."""
    pos = 2
    while pos + 4 <= len(data) and data[pos] == 0xFF:
        marker = data[pos + 1]
        if marker in (0xDA, 0xD9):  # inizio dei dati immagine
            break
        length = struct.unpack(">H", data[pos + 2:pos + 4])[0]
        if marker == 0xE1 and data[pos + 4:pos + 10] == b"Exif\x00\x00":
            return pos, length
        pos += 2 + length
    return None


def _app1(tiff: bytes) -> bytes:
    payload = b"Exif\x00\x00" + tiff
    if len(payload) + 2 > 0xFFFF:
        raise ValueError(_("EXIF block too large to add the orientation"))
    return b"\xff\xe1" + struct.pack(">H", len(payload) + 2) + payload


def _rotated(data: bytes, degrees: int, reset: bool = False) -> bytes:
    if data[:2] != b"\xff\xd8":
        raise ValueError(_("not a JPEG file"))
    found = _find_exif(data)
    if found is None:
        # Nessun EXIF: un blocco minimo con il solo Orientation, dopo l'eventuale JFIF.
        tiff = (b"MM\x00\x2a" + struct.pack(">IH", 8, 1)
                + struct.pack(">HHIHH", ORIENTATION, 3, 1, compose(1, degrees), 0)
                + struct.pack(">I", 0))
        at = 2
        if data[2:4] == b"\xff\xe0":
            at = 4 + struct.unpack(">H", data[4:6])[0]
        return data[:at] + _app1(tiff) + data[at:]

    start, length = found
    tiff = bytearray(data[start + 10:start + 2 + length])
    order = {b"II": "<", b"MM": ">"}.get(bytes(tiff[:2]))
    if order is None:
        raise ValueError(_("invalid EXIF"))
    ifd = struct.unpack(order + "I", tiff[4:8])[0]
    count = struct.unpack(order + "H", tiff[ifd:ifd + 2])[0]
    entries = [bytes(tiff[ifd + 2 + 12 * i:ifd + 14 + 12 * i]) for i in range(count)]

    for i, entry in enumerate(entries):
        if struct.unpack(order + "H", entry[:2])[0] == ORIENTATION:
            at = ifd + 2 + 12 * i + 8
            current = struct.unpack(order + "H", tiff[at:at + 2])[0]
            value = 1 if reset else compose(current, degrees)
            tiff[at:at + 2] = struct.pack(order + "H", value)
            break
    else:
        if reset:
            return data  # senza tag è già "normale"
        # Tag assente: nuova tabella in coda con una voce in più. I vecchi dati
        # non si spostano, quindi i riferimenti interni restano validi.
        end = ifd + 2 + 12 * count
        next_ifd = bytes(tiff[end:end + 4])
        entries.append(struct.pack(order + "HHIHH", ORIENTATION, 3, 1, compose(1, degrees), 0))
        entries.sort(key=lambda e: struct.unpack(order + "H", e[:2])[0])
        if len(tiff) % 2:
            tiff.append(0)
        tiff[4:8] = struct.pack(order + "I", len(tiff))
        tiff += struct.pack(order + "H", len(entries)) + b"".join(entries) + next_ifd
    return data[:start] + _app1(bytes(tiff)) + data[start + 2 + length:]


def reset_orientation(path: Path) -> None:
    """Dichiara "normale" l'orientamento di un JPEG i cui pixel sono già dritti."""
    path = Path(path)
    data = path.read_bytes()
    if _find_exif(data) is not None:
        path.write_bytes(_rotated(data, 0, reset=True))


def strip_thumbnail(path: Path) -> None:
    """Toglie la miniatura EXIF di un JPEG i cui pixel sono cambiati.

    La miniatura mostrerebbe la foto di prima, comprese le parti ritagliate via:
    si cancellano i suoi dati e il riferimento, lasciando il resto dell'EXIF.
    """
    path = Path(path)
    data = path.read_bytes()
    found = _find_exif(data)
    if found is None:
        return
    start, length = found
    tiff = bytearray(data[start + 10:start + 2 + length])
    order = {b"II": "<", b"MM": ">"}.get(bytes(tiff[:2]))
    if order is None:
        raise ValueError(_("invalid EXIF"))

    def number(at: int, kind: str) -> int:
        return struct.unpack(order + kind, tiff[at:at + struct.calcsize(kind)])[0]

    ifd0 = number(4, "I")
    link = ifd0 + 2 + 12 * number(ifd0, "H")
    ifd1 = number(link, "I")
    if not ifd1:
        return
    tags = {}
    for i in range(number(ifd1, "H")):
        entry = ifd1 + 2 + 12 * i
        tag = number(entry, "H")
        if tag in (0x0201, 0x0202):  # posizione e lunghezza della miniatura JPEG
            tags[tag] = number(entry + 8, "I")
    offset, size = tags.get(0x0201, 0), tags.get(0x0202, 0)
    if offset and size and offset + size <= len(tiff):
        tiff[offset:offset + size] = bytes(size)
    tiff[link:link + 4] = bytes(4)
    path.write_bytes(data[:start] + _app1(bytes(tiff)) + data[start + 2 + length:])


def rotate_jpeg(path: Path, degrees: int) -> None:
    """Ruota di `degrees` orari il file indicato, conservando le date del file."""
    path = Path(path)
    if path.suffix.lower() not in JPEG_EXTS:
        raise ValueError(_("rotation not supported for {0} files").format(path.suffix))
    stat = path.stat()
    new = _rotated(path.read_bytes(), degrees)
    path.write_bytes(new)
    os.utime(path, ns=(stat.st_atime_ns, stat.st_mtime_ns))
