"""Biglietti in PDF (TicketOne e simili, stampa@casa): l'evento, il luogo, la data e,
se c'è, la locandina; poi le foto scattate quella sera.

Il biglietto si legge sul computer: niente va in rete. Il testo dei biglietti TicketOne
ha sempre, una riga sotto l'altra, l'artista, «luogo  città» e «Data: 13 Agosto 2026
Ore: 20:30». La locandina è spesso divisa in riquadri: si rimettono insieme dalla loro
posizione sulla pagina.
"""
from __future__ import annotations

import datetime as dt
import io
import re
from pathlib import Path

from PIL import Image, ImageStat

MONTHS = {name: n for n, names in enumerate((
    ("gennaio", "january", "jan", "gen"), ("febbraio", "february", "feb"),
    ("marzo", "march", "mar"), ("aprile", "april", "apr"), ("maggio", "may", "mag"),
    ("giugno", "june", "jun", "giu"), ("luglio", "july", "jul", "lug"),
    ("agosto", "august", "aug", "ago"), ("settembre", "september", "sep", "set"),
    ("ottobre", "october", "oct", "ott"), ("novembre", "november", "nov"),
    ("dicembre", "december", "dec", "dic")), 1) for name in names}

# «Data: 13 Agosto 2026 Ore: 20:30» (TicketOne, TicketDirect)
_DATE_WORDS = re.compile(r"Data:\s*(\d{1,2})\s+([^\W\d_]+)\s+(\d{4})(?:\s+Or[ae]:\s*(\d{1,2})[:.](\d{2}))?",
                         re.IGNORECASE)
# Solo i biglietti: il sigillo fiscale, stampa@casa, TicketOne.
_TICKET = re.compile(r"TktID|Sigillo Fiscale|stampa@casa|ticketone", re.IGNORECASE)
# «domenica, 18/04/2027, 21:00» (la pagina «I miei eventi» salvata in PDF)
_DATE_NUMBERS = re.compile(r"(\d{1,2})/(\d{1,2})/(\d{4}),?\s+(\d{1,2}):(\d{2})")

#: La pubblicità di TicketOne (892.101, Gift Voucher) che certi biglietti mettono al
#: posto della locandina: l'impronta (dhash 8×8) dei suoi riquadri.
ADS = (0x3956d3876777175f, 0x395cac9c1898737b, 0x4683938f90980901, 0x50c3cacfccc4230e)
AD_DISTANCE = 6  # bit diversi ammessi: la stessa immagine ricompressa

#: Il gruppo di riquadri più piccolo che fa una locandina (punti PDF²): l'intestazione
#: col logo, in alto a destra, è più piccola.
MIN_POSTER = 15000

#: Le foto di un concerto: un'ora prima (la coda, il gruppo d'apertura) e le 2-3 ore
#: dello spettacolo, col bis. Le ore si contano con la data: un concerto alle 21 arriva
#: alle 00:30 del giorno dopo, mai alle foto della mattina.
BEFORE = dt.timedelta(hours=1)
AFTER = dt.timedelta(hours=3, minutes=30)
#: Senza l'ora sul biglietto: la sera, dalle 18 all'una di notte.
EVENING = (dt.timedelta(hours=18), dt.timedelta(hours=25))


def _when(day: str, month: str, year: str, hour: str | None, minute: str | None):
    number = MONTHS.get(month.casefold())
    if number is None:
        return None
    try:
        return dt.datetime(int(year), number, int(day), int(hour or 20), int(minute or 0))
    except ValueError:
        return None


_NOT_ARTIST = re.compile(r"apertura|porte|ore \d|^(via|viale|piazza|corso|largo)\b|\d{3,}",
                         re.IGNORECASE)


def _artist(lines: list[str], n: int, above: list[str]) -> str:
    """L'artista: la prima riga dopo il sigillo fiscale (TktID) e prima del luogo. Si
    saltano il nome di chi ha comprato (scritto anche nei dati dell'ordine), gli orari
    («Apertura porte ore 18.15») e gli indirizzi; dopo l'artista può venire il tour."""
    start = next((k for k in range(n - 1, max(-1, n - 9), -1)
                  if re.search(r"TktID|Sigillo|CODE:", lines[k])), None)
    return _candidates(lines, n, above)[0]


def _candidates(lines: list[str], n: int, above: list[str]) -> list[str]:
    """Le righe che possono essere l'artista, in ordine (vedi _artist). Su un biglietto
    nominativo c'è anche il nome di chi entra: con più pagine l'artista è quella che
    torna su tutte (read)."""
    start = next((k for k in range(n - 1, max(-1, n - 9), -1)
                  if re.search(r"TktID|Sigillo|CODE:", lines[k])), None)
    if start is None:
        return [above[-2]]
    earlier = set(lines[:start])
    found = [line for line in lines[start + 1:n - 1]
             if line and line not in earlier and not _NOT_ARTIST.search(line)]
    return found or [above[-2]]


def _place(line: str) -> tuple[str, str]:
    """«Mediolanum Forum  Assago» -> («Mediolanum Forum», «Assago»): luogo e città sono
    separati da due spazi o più. Una parola sola è la città."""
    parts = [p.strip() for p in re.split(r"\s{2,}", line.strip()) if p.strip()]
    if len(parts) >= 2:
        return " ".join(parts[:-1]), parts[-1]
    return "", parts[0] if parts else ""


def from_text(text: str) -> list[dict]:
    """Gli eventi scritti nel testo del biglietto: [{artist, venue, city, start}]."""
    if not _TICKET.search(text):
        return []  # una ricevuta, una busta paga, un referto: date sì, biglietti no
    lines = [line.strip() for line in text.splitlines()]
    found = []
    cancelled: dict[tuple, int] = {}
    for n, line in enumerate(lines):
        match = _DATE_WORDS.search(line)
        if match:
            start = _when(*match.groups())
            above = [x for x in lines[max(0, n - 6):n] if x]
            if start and len(above) >= 2:
                venue, city = _place(above[-1])
                found.append({"artist": _artist(lines, n, above),
                              "candidates": _candidates(lines, n, above), "venue": venue,
                              "city": city, "start": start,
                              "timed": match.group(4) is not None})
            continue
        match = _DATE_NUMBERS.search(line)
        if match and n > 0 and not re.search(r"ordin|emiss|order", line, re.IGNORECASE):
            day, month, year, hour, minute = match.groups()
            try:
                start = dt.datetime(int(year), int(month), int(day), int(hour), int(minute))
            except ValueError:
                continue
            # «I miei eventi»: l'artista sopra la data; sotto, fino al prossimo evento,
            # quanti biglietti, la consegna, il numero d'ordine, poi luogo e CITTÀ.
            below = []
            for x in lines[n + 1:n + 9]:
                if _DATE_NUMBERS.search(x):
                    below = below[:-1]  # la riga prima della data è l'artista seguente
                    break
                if x:
                    below.append(x)
            artist = next((x for x in reversed(lines[:n]) if x), "")
            if any(re.search(r"annullat|cancel", x, re.IGNORECASE) for x in below):
                # annullato: la pagina lo ripete poi tra gli eventi passati, senza dirlo
                cancelled[(artist.casefold(), start)] = cancelled.get((artist.casefold(), start), 0) + 1
                continue
            venue = city = ""
            order = next((k for k, x in enumerate(below)
                          if re.search(r"ordine|order", x, re.IGNORECASE)), None)
            if order is not None and order + 1 < len(below):
                venue = below[order + 1]
                if order + 2 < len(below) and not re.search(r"\d", below[order + 2]):
                    city = below[order + 2].title()
            found.append({"artist": artist, "venue": venue, "city": city, "start": start})
    kept = []
    for event in found:  # tante volte annullato, tante ripetizioni tolte
        key = (event["artist"].casefold(), event["start"])
        if cancelled.get(key):
            cancelled[key] -= 1
            continue
        kept.append(event)
    return kept


def poster(page) -> Image.Image | None:
    """La locandina della pagina (pypdf): le immagini grandi, scure o colorate e quasi
    quadrate, rimesse insieme dalla loro posizione. Sfondi chiari, loghi e codici a
    barre (strisce lunghe) non contano."""
    placed = []

    def visit(op, args, cm, _tm):
        if op == b"Do" and args:
            placed.append((str(args[0]).lstrip("/"), [float(v) for v in cm]))

    try:
        page.extract_text(visitor_operand_before=visit)
        images = {Path(im.name).stem: im for im in page.images}
    except Exception:
        return None
    box = getattr(page, "mediabox", None)
    page_area = float(box.width) * float(box.height) if box is not None else 595 * 842
    tiles = []
    for name, (a, b, c, d, e, f) in placed:
        im = images.get(name)
        if im is None or b or c or a < 60 or d < 60 or not 0.4 < a / d < 2.5:
            continue  # piccole, ruotate o strisce
        try:
            picture = im.image.convert("RGB")
        except Exception:
            continue
        if min(picture.size) < 120 or a * d > page_area / 2:
            continue  # icone, o lo sfondo che copre la pagina (la filigrana del biglietto)
        if abs(picture.width / picture.height - a / d) > 0.15 * (a / d):
            continue  # non ha la forma del riquadro: è un'altra immagine con lo stesso nome
        if ImageStat.Stat(picture.convert("L")).stddev[0] < 8 or is_ad(picture) \
                or _two_tone(picture):
            continue  # tinta unita (un riquadro vuoto), pubblicità o codice QR
        tiles.append((e, f, a, d, picture))
    if not tiles:
        return None
    # I riquadri che si toccano formano un gruppo: la locandina è il gruppo più grande.
    groups: list[list] = []
    for tile in tiles:
        near = [g for g in groups if any(_touch(tile, other) for other in g)]
        merged = [tile] + [t for g in near for t in g]
        groups = [g for g in groups if g not in near] + [merged]
    group = max(groups, key=lambda g: sum(t[2] * t[3] for t in g))
    if sum(t[2] * t[3] for t in group) < MIN_POSTER:
        return None
    left = min(t[0] for t in group)
    bottom = min(t[1] for t in group)
    right = max(t[0] + t[2] for t in group)
    top = max(t[1] + t[3] for t in group)
    # Alla risoluzione del riquadro più fitto.
    scale = max(t[4].width / t[2] for t in group)
    canvas = Image.new("RGB", (round((right - left) * scale), round((top - bottom) * scale)),
                       "black")
    for e, f, a, d, picture in group:
        size = (round(a * scale), round(d * scale))
        canvas.paste(picture.resize(size), (round((e - left) * scale),
                                            round((top - f - d) * scale)))
    return _trim(canvas)


_CARD_DATE = re.compile(r"(\d{1,2})/(\d{1,2})/(\d{4}),?\s+(\d{1,2})")


def card_pictures(page) -> list[tuple[tuple, Image.Image]]:
    """Le immagini della pagina «I miei eventi»: ogni evento è una scheda con la foto
    dell'artista sopra la data. [((anno, mese, giorno, ora), immagine)] nell'ordine del
    testo; le schede senza foto (non caricata quando la pagina è stata salvata) mancano."""
    placed, dates = [], []

    def visit(op, args, cm, _tm):
        if op == b"Do" and args:
            placed.append((str(args[0]).lstrip("/"), [float(v) for v in cm]))

    def text(content, cm, tm, _font, _size):
        match = _CARD_DATE.search(content or "")
        if match:
            x = tm[4] * cm[0] + tm[5] * cm[2] + cm[4]
            y = tm[4] * cm[1] + tm[5] * cm[3] + cm[5]
            day, month, year, hour = (int(v) for v in match.groups())
            dates.append(((year, month, day, hour), x, y))

    try:
        page.extract_text(visitor_operand_before=visit, visitor_text=text)
        images = {Path(im.name).stem: im for im in page.images}
    except Exception:
        return []
    found = []
    for key, x, y in dates:
        # la testata della scheda: sopra la data, larga quanto la scheda
        left, bottom, right, top = x - 24, y + 40, x + 310, y + 260
        best = None
        for name, (a, b, c, d, e, f) in placed:
            if b or c or name not in images or a > 700 or d > 260 or a < 60 or d < 60:
                continue  # ruotate, gli sfondi sfocati grandi come la pagina, le cornici
            wide = min(e + a, right) - max(e, left)
            high = min(f + d, top) - max(f, bottom)
            if wide <= 0 or high <= 0 or wide * high < 0.25 * (right - left) * (top - bottom):
                continue
            if not (left <= e + a / 2 <= right and bottom <= f + d / 2 <= top):
                continue  # un banner largo della scheda accanto, che sconfina
            # vince l'ultima disegnata: è quella sopra
            best = (wide * high, name, (a, d, e, f), (max(e, left), max(f, bottom),
                                                      min(e + a, right), min(f + d, top)))
        if best is None:
            continue
        _area, name, (a, d, e, f), (x0, y0, x1, y1) = best
        try:
            picture = images[name].image.convert("RGB")
        except Exception:
            continue
        if min(picture.size) < 120 or ImageStat.Stat(picture.convert("L")).stddev[0] < 8 \
                or is_ad(picture):
            continue
        # Solo la parte che si vede nella scheda (un banner largo è tagliato ai lati).
        sx, sy = picture.width / a, picture.height / d
        picture = picture.crop((round((x0 - e) * sx), round((f + d - y1) * sy),
                                round((x1 - e) * sx), round((f + d - y0) * sy)))
        found.append((key, _trim(picture)))
    return found


def _trim(picture: Image.Image) -> Image.Image:
    """Toglie i bordi bianchi (o del colore dell'angolo) intorno alla locandina."""
    from PIL import ImageChops

    corner = picture.getpixel((0, 0))
    difference = ImageChops.difference(picture, Image.new("RGB", picture.size, corner))
    bbox = difference.convert("L").point(lambda v: 255 if v > 24 else 0).getbbox()
    if not bbox or (bbox[2] - bbox[0]) * (bbox[3] - bbox[1]) < picture.width * picture.height / 4:
        return picture  # quasi tutto bordo: meglio non toccare
    return picture.crop(bbox)


def _dhash(picture: Image.Image) -> int:
    small = picture.convert("L").resize((9, 8))
    pixels = small.tobytes()
    bits = 0
    for y in range(8):
        for x in range(8):
            bits = bits << 1 | (pixels[y * 9 + x + 1] > pixels[y * 9 + x])
    return bits


def _two_tone(picture: Image.Image) -> bool:
    """Solo bianco e nero: un codice QR o a barre."""
    histogram = picture.convert("L").histogram()
    return sum(histogram[:40]) + sum(histogram[216:]) > 0.95 * sum(histogram)


def is_ad(picture: Image.Image) -> bool:
    mark = _dhash(picture)
    return any(bin(mark ^ ad).count("1") <= AD_DISTANCE for ad in ADS)


def _touch(one, other, slack: float = 3.0) -> bool:
    e1, f1, a1, d1, _p = one
    e2, f2, a2, d2, _q = other
    return (e1 <= e2 + a2 + slack and e2 <= e1 + a1 + slack
            and f1 <= f2 + d2 + slack and f2 <= f1 + d1 + slack)


def read(path: Path) -> list[dict]:
    """Gli eventi di un biglietto PDF, uno solo per artista e data (più biglietti per la
    stessa sera sono lo stesso evento), con la locandina se c'è: [{artist, venue, city,
    start, poster, file}]."""
    import logging

    from pypdf import PdfReader

    logging.getLogger("pypdf").setLevel(logging.ERROR)  # PDF con piccoli difetti: si legge lo stesso
    reader = PdfReader(str(path))
    seen: dict[tuple, dict] = {}
    votes: dict[tuple, list[list[str]]] = {}
    for page in reader.pages:
        events = from_text(page.extract_text() or "")
        if not events:
            continue
        picture = poster(page) if len(events) == 1 else None
        cards: dict[tuple, list] = {}
        if len(events) > 1:  # la pagina «I miei eventi»: una foto per scheda
            for key, image in card_pictures(page):
                cards.setdefault(key, []).append(image)
        for event in events:
            if len(events) > 1:
                s = event["start"]
                pictures = cards.get((s.year, s.month, s.day, s.hour))
                picture = pictures.pop(0) if pictures else None
            # più biglietti per la stessa sera sono lo stesso evento
            key = (event["start"], event["venue"].casefold()) if "candidates" in event \
                else (event["artist"].casefold(), event["start"])
            votes.setdefault(key, []).append(event.get("candidates") or [event["artist"]])
            if key in seen:
                if seen[key].get("poster") is None:
                    seen[key]["poster"] = picture
                continue
            event["poster"] = picture
            event["file"] = str(path)
            seen[key] = event
    title = Path(path).stem.casefold()
    for key, event in seen.items():
        pages = votes[key]
        order = list(dict.fromkeys(line for found in pages for line in found))
        named = [line for line in order if line.casefold() in title]
        if named:  # il nome che hai dato al file: «2023 Pink Floyd legend.pdf»
            event["artist"] = named[0]
        elif len(pages) > 1:  # l'artista è la riga che torna su più pagine
            event["artist"] = max(order, key=lambda line: sum(line in found for found in pages))
        event.pop("candidates", None)
    return list(seen.values())


def photos_of(rows, start: dt.datetime, timed: bool = True) -> list[int]:
    """Le foto scattate durante il concerto (data della fotocamera): da BEFORE prima a
    AFTER dopo l'inizio; se il biglietto non dice l'ora, la sera di quel giorno."""
    from photolibre.core import looks_like_screenshot

    if timed:
        first, last = start - BEFORE, start + AFTER
    else:
        day = dt.datetime.combine(start.date(), dt.time())
        first, last = day + EVENING[0], day + EVENING[1]
    found = []
    for row in rows:
        if row["date_source"] != "EXIF" or not row["date_taken"] or looks_like_screenshot(row):
            continue
        try:
            taken = dt.datetime.fromisoformat(row["date_taken"])
        except ValueError:
            continue
        if first <= taken <= last:
            found.append(row["id"])
    return found


def poster_bytes(picture: Image.Image | None) -> bytes | None:
    if picture is None:
        return None
    data = io.BytesIO()
    picture.save(data, "JPEG", quality=90)
    return data.getvalue()


_SMALL_WORDS = {"e", "ed", "and", "di", "de", "del", "of", "the", "in", "a", "con", "with",
                "+", "&", "-", "–"}


def _uncut(title: str) -> str:
    """La pagina «I miei eventi» taglia i titoli lunghi con «…»: «Stewart Copeland - The
    Police D…» diventa «Stewart Copeland», «The Pineapple Thief + Special gu…» diventa
    «The Pineapple Thief»."""
    title = title.strip()
    if not title.endswith(("…", "...")):
        return title
    cut = title.rstrip("…. ")
    for dash in (" - ", " – ", " + ", "..."):
        if dash in cut:
            return cut.split(dash)[0].strip()
    words = cut.split()[:-1]  # l'ultima parola è tagliata
    while words and (words[-1].casefold() in _SMALL_WORDS or words[-1].startswith("'")):
        words.pop()
    if words and words[-1].startswith("'"):
        words.pop()
    text = " ".join(words)
    if text.count("'") % 2:  # una virgoletta aperta: il titolo tra virgolette è tagliato
        text = text[:text.rindex("'")].strip()
    return re.sub(r"[\s+&,.\-–]+$", "", text) or title


def propose(events: list[dict], rows, taken_names=frozenset()) -> list[dict]:
    """Le proposte per la finestra degli eventi (come smart_events.propose): una per
    biglietto con foto quella sera, col nome dell'artista e la locandina."""
    from photolibre import smart_events

    by_id = {row["id"]: row for row in rows}
    # Lo stesso concerto da due file (il biglietto e la pagina «I miei eventi»): uno solo,
    # quello che sa di più (locandina, luogo).
    best: dict[tuple, dict] = {}
    for event in events:
        key = (event["artist"].casefold(), event["start"])
        if key not in best or (event.get("poster") is not None, bool(event["venue"])) > \
                (best[key].get("poster") is not None, bool(best[key]["venue"])):
            best[key] = event
    proposals = []
    for event in sorted(best.values(), key=lambda e: e["start"]):
        ids = photos_of(rows, event["start"], event.get("timed", True))
        if not ids or not event["artist"]:
            continue
        times = sorted(dt.datetime.fromisoformat(by_id[i]["date_taken"]) for i in ids)
        place = ", ".join(x for x in (event["venue"], event["city"]) if x)
        artist = _uncut(event["artist"])
        # «I miei eventi» non dice dove sono stati i concerti passati: lo dicono le foto
        city = event["city"] or smart_events._main_city(
            [by_id[i] for i in ids if "city" in by_id[i].keys()]) or ""
        proposals.append({
            "name": smart_events.full_name(artist, city, event["start"]),
            "ids": ids, "start": times[0], "end": times[-1],
            "kind": "concert", "share": 1.0, "city": city, "country": None,
            "folder": None, "person": None, "from_folder": False,
            "ticket": place, "artist": event["artist"],
            "poster": event.get("poster"), "poster_file": event.get("poster_file"),
            "show": event["start"]})
    smart_events._unique_names(proposals, set(taken_names))
    return proposals
