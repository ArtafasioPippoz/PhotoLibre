"""Compleanni delle persone: dalla rubrica (file vCard .vcf, esportato da Contatti del
Mac, da Google Contatti, dal telefono) o scritti a mano nella pagina Persone.

Un compleanno si salva come "1966-12-06", o "--12-06" quando l'anno non si sa. La
rubrica si legge sul computer: non va in rete niente.
"""
from __future__ import annotations

import datetime as dt
import re
import unicodedata

from photolibre.tickets import MONTHS

NO_YEAR = "--"


def _date(year: int | None, month: int, day: int) -> str | None:
    try:
        dt.date(year or 2000, month, day)  # 2000: bisestile, il 29 febbraio vale
    except ValueError:
        return None
    return f"{year:04d}-{month:02d}-{day:02d}" if year else f"{NO_YEAR}{month:02d}-{day:02d}"


def parse_vcard_date(value: str) -> str | None:
    """BDAY di una vCard: 1966-12-06, 19661206, --1206, --12-06, 1966-12-06T00:00:00Z.
    Contatti del Mac scrive l'anno 1604 quando non c'è (X-APPLE-OMIT-YEAR)."""
    value = value.strip()
    match = re.match(r"^(\d{4}|--)-?(\d{2})-?(\d{2})", value)
    if not match:
        return None
    year = None if match[1] == "--" or match[1] == "1604" else int(match[1])
    return _date(year, int(match[2]), int(match[3]))


def parse_typed(text: str) -> str | None | bool:
    """La data scritta a mano: «6/12/1966», «06.12», «6 dicembre», «6 dic 1966»,
    «1966-12-06». Ritorna la data, None se il campo è vuoto, False se non si capisce."""
    text = " ".join(text.split()).casefold()
    if not text:
        return None
    match = re.fullmatch(r"(\d{4})-(\d{1,2})-(\d{1,2})", text)
    if match:
        return _date(int(match[1]), int(match[2]), int(match[3])) or False
    match = re.fullmatch(r"(\d{1,2})\s*[/.\-]\s*(\d{1,2})(?:\s*[/.\-]\s*(\d{2}|\d{4}))?", text)
    if not match:
        match = re.fullmatch(r"(\d{1,2})\s+([^\W\d_]+)\.?(?:\s+(\d{4}))?", text)
        if not match or match[2] not in MONTHS:
            return False
        month = MONTHS[match[2]]
    else:
        month = int(match[2])
    year = match[3]
    if year and len(year) == 2:  # «66» -> 1966, «12» -> 2012
        year = ("20" if int(year) <= dt.date.today().year % 100 else "19") + year
    return _date(int(year) if year else None, month, int(match[1])) or False


def shown(birthday: str | None) -> str:
    """Come si mostra: «06/12/1966», «06/12»."""
    if not birthday:
        return ""
    month, day = birthday.split("-")[-2:]
    return f"{day}/{month}" if birthday.startswith(NO_YEAR) else f"{day}/{month}/{birthday[:4]}"


def month_day(birthday: str) -> tuple[int, int]:
    month, day = birthday.split("-")[-2:]  # "1966-12-06" e "--12-06"
    return int(month), int(day)


def read_vcf(text: str) -> dict[str, str]:
    """Nome -> compleanno, per i contatti della rubrica che ce l'hanno. Il nome è FN
    (come si mostra), o N (cognome;nome) se FN manca."""
    text = re.sub(r"\r?\n[ \t]", "", text)  # righe lunghe spezzate (RFC 6350)
    found: dict[str, str] = {}
    for card in re.split(r"(?im)^BEGIN:VCARD\s*$", text):
        name = birthday = None
        for line in card.splitlines():
            key, _sep, value = line.partition(":")
            field = key.split(";")[0].split(".")[-1].upper()  # «item1.BDAY» di Apple
            if field == "FN" and value.strip():
                name = _unescape(value)
            elif field == "N" and not name:
                parts = [_unescape(p) for p in value.split(";")]
                name = " ".join(p for p in (parts[1:2] + parts[:1]) if p) or None
            elif field == "BDAY":
                birthday = parse_vcard_date(value)
        if name and birthday:
            found[name] = birthday
    return found


def _unescape(value: str) -> str:
    return " ".join(value.replace("\\,", ",").replace("\\;", ";").replace("\\n", " ").split())


def _key(name: str) -> str:
    """Il nome per il confronto: senza accenti e maiuscole, parole in ordine."""
    plain = unicodedata.normalize("NFKD", name).encode("ascii", "ignore").decode().casefold()
    return " ".join(sorted(re.findall(r"\w+", plain)))


def match(contacts: dict[str, str], people: dict[int, str]) -> dict[int, tuple[str, str]]:
    """Le persone (id -> nome) che si trovano nella rubrica: id -> (nome in rubrica,
    compleanno). Vale lo stesso nome anche con l'ordine invertito e senza accenti
    («Rossi Mario», «Mário Rossi»); un nome solo («Anna») vale se in rubrica c'è un solo
    contatto con quel nome di battesimo."""
    by_key = {_key(name): (name, day) for name, day in contacts.items()}
    by_first: dict[str, list] = {}
    for name, day in contacts.items():
        words = _key(name.split()[0]) if name.split() else ""
        by_first.setdefault(words, []).append((name, day))
    found = {}
    for person_id, name in people.items():
        if not name:
            continue
        hit = by_key.get(_key(name))
        if hit is None and len(name.split()) == 1:
            same = by_first.get(_key(name), [])
            hit = same[0] if len(same) == 1 else None
        if hit:
            found[person_id] = hit
    return found


def on_day(birthdays: dict[int, str], day: dt.date, slack: int = 0) -> list[int]:
    """Le persone che compiono gli anni quel giorno (o entro `slack` giorni: la festa
    il sabato dopo)."""
    found = []
    for person_id, birthday in birthdays.items():
        month, d = month_day(birthday)
        for year in (day.year - 1, day.year, day.year + 1):
            try:
                party = dt.date(year, month, d)
            except ValueError:  # 29 febbraio in un anno normale: il 28
                party = dt.date(year, month, 28)
            if abs((day - party).days) <= slack:
                found.append(person_id)
                break
    return found
