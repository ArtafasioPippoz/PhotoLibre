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
_DATE_WORDS = re.compile(r"Data:\s*(\d{1,2})\s+([^\W\d_]+)\s+(\d{4})(?:\s+Ore:\s*(\d{1,2})[:.](\d{2}))?",
                         re.IGNORECASE)
# «domenica, 18/04/2027, 21:00» (la pagina «I miei eventi» salvata in PDF)
_DATE_NUMBERS = re.compile(r"(\d{1,2})/(\d{1,2})/(\d{4}),?\s+(\d{1,2}):(\d{2})")

#: Le foto di un concerto: da qualche ora prima (la coda, l'attesa) a dopo la fine.
BEFORE = dt.timedelta(hours=2)
AFTER = dt.timedelta(hours=6)


def _when(day: str, month: str, year: str, hour: str | None, minute: str | None):
    number = MONTHS.get(month.casefold())
    if number is None:
        return None
    try:
        return dt.datetime(int(year), number, int(day), int(hour or 20), int(minute or 0))
    except ValueError:
        return None


def _place(line: str) -> tuple[str, str]:
    """«Mediolanum Forum  Assago» -> («Mediolanum Forum», «Assago»): luogo e città sono
    separati da due spazi o più. Una parola sola è la città."""
    parts = [p.strip() for p in re.split(r"\s{2,}", line.strip()) if p.strip()]
    if len(parts) >= 2:
        return " ".join(parts[:-1]), parts[-1]
    return "", parts[0] if parts else ""


def from_text(text: str) -> list[dict]:
    """Gli eventi scritti nel testo del biglietto: [{artist, venue, city, start}]."""
    lines = [line.strip() for line in text.splitlines()]
    found = []
    cancelled: dict[tuple, int] = {}
    for n, line in enumerate(lines):
        match = _DATE_WORDS.search(line)
        if match:
            start = _when(*match.groups())
            above = [x for x in lines[max(0, n - 3):n] if x]
            if start and len(above) >= 2:
                venue, city = _place(above[-1])
                found.append({"artist": above[-2], "venue": venue, "city": city,
                              "start": start})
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
    tiles = []
    for name, (a, b, c, d, e, f) in placed:
        im = images.get(name)
        if im is None or b or c or a < 60 or d < 60 or not 0.4 < a / d < 2.5:
            continue  # piccole, ruotate o strisce
        try:
            picture = im.image.convert("RGB")
        except Exception:
            continue
        if min(picture.size) < 120 or ImageStat.Stat(picture.convert("L")).mean[0] > 215:
            continue  # icone o sfondi chiari (la filigrana del biglietto)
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
    return canvas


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
    for page in reader.pages:
        events = from_text(page.extract_text() or "")
        if not events:
            continue
        picture = None
        for event in events:
            key = (event["artist"].casefold(), event["start"])
            if key in seen:
                continue
            if picture is None and len(events) == 1:
                picture = poster(page)
            event["poster"] = picture if len(events) == 1 else None
            event["file"] = str(path)
            seen[key] = event
    return list(seen.values())


def photos_of(rows, start: dt.datetime) -> list[int]:
    """Le foto scattate quella sera (data della fotocamera), da BEFORE prima a AFTER
    dopo l'inizio."""
    from photolibre.core import looks_like_screenshot

    found = []
    for row in rows:
        if row["date_source"] != "EXIF" or not row["date_taken"] or looks_like_screenshot(row):
            continue
        try:
            taken = dt.datetime.fromisoformat(row["date_taken"])
        except ValueError:
            continue
        if start - BEFORE <= taken <= start + AFTER:
            found.append(row["id"])
    return found


def poster_bytes(picture: Image.Image | None) -> bytes | None:
    if picture is None:
        return None
    data = io.BytesIO()
    picture.save(data, "JPEG", quality=90)
    return data.getvalue()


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
        ids = photos_of(rows, event["start"])
        if not ids or not event["artist"]:
            continue
        times = sorted(dt.datetime.fromisoformat(by_id[i]["date_taken"]) for i in ids)
        place = ", ".join(x for x in (event["venue"], event["city"]) if x)
        proposals.append({
            "name": event["artist"], "ids": ids, "start": times[0], "end": times[-1],
            "kind": "concert", "share": 1.0, "city": event["city"], "country": None,
            "folder": None, "person": None, "from_folder": False,
            "ticket": place, "artist": event["artist"],
            "poster": event.get("poster"), "show": event["start"]})
    smart_events._unique_names(proposals, set(taken_names))
    return proposals
